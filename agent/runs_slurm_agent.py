#!/usr/bin/env python3
"""One-shot Slurm observation for Runs; schedule only after site approval.

The observation timestamp is included explicitly because buffered metrics can
reach Trackio much later than they were captured. This is not an offline spool.
"""
import argparse
import datetime as dt
import getpass
import json
import math
import os
import re
import shlex
import subprocess
import sys
import time

STATES = {'PENDING': 1, 'RUNNING': 2, 'COMPLETED': 3, 'FAILED': 4, 'TIMEOUT': 5,
          'OUT_OF_MEMORY': 6, 'CANCELLED': 7, 'NODE_FAIL': 8, 'PREEMPTED': 9,
          'SUSPENDED': 10, 'CONFIGURING': 11, 'COMPLETING': 12}
REASONS = {'Priority': 1, 'Resources': 2, 'Dependency': 3, 'QOSMaxJobsPerUserLimit': 4, 'ReqNodeNotAvail': 5}
JOB_ID = re.compile(r'^[0-9]+(?:_[0-9]+|_\[[0-9,%-]+\])?$')


def duration(value):
    value = value.strip()
    if value in ('', 'Unknown', 'UNLIMITED', 'N/A', 'NOT_SET'):
        return -1
    days = 0
    if '-' in value:
        day, value = value.split('-', 1)
        days = int(day)
    fields = [int(part) for part in value.split(':')]
    if len(fields) > 3:
        raise ValueError('invalid Slurm duration')
    result = 0
    for part in fields:
        result = result * 60 + part
    return days * 86400 + result


def submit_age(value, now):
    if value in ('', 'Unknown', 'N/A', 'None'):
        return -1
    try:
        # Naive Slurm timestamps are in the cluster's local timezone.
        return max(0, int(now - dt.datetime.fromisoformat(value).timestamp()))
    except ValueError:
        return -1


def epoch(value):
    if value in ('', 'Unknown', 'N/A', 'None'):
        return None
    try:
        return int(dt.datetime.fromisoformat(value).timestamp())
    except ValueError:
        return None


def requested_gpus(tres):
    total = re.search(r'(?:^|,)gres/gpu=(\d+)(?=,|$)', tres)
    if total:
        return int(total.group(1))
    matches = re.findall(r'(?:^|,)gres/gpu:[^=,]+=(\d+)(?=,|$)', tres)
    return sum(int(value) for value in matches) if matches else None


def normal_state(value):
    return value.strip().split(' ', 1)[0].rstrip('+')


def parse_sacct(text, now):
    jobs = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.split('|')
        if len(fields) < 9:
            raise ValueError('unexpected sacct row format')
        job, state, exit_code, elapsed, limit, reason, submit, start, end = fields[:9]
        state = normal_state(state)
        if not JOB_ID.fullmatch(job) or state not in STATES:
            continue
        jobs[job] = {'state': STATES[state], 'reason': REASONS.get(reason, 99 if reason and reason not in ('None', 'Unknown') else 0),
                     'elapsed_s': duration(elapsed), 'limit_s': duration(limit),
                     'exit': int(exit_code.split(':', 1)[0]) if exit_code and exit_code.split(':', 1)[0].isdigit() else -1}
        if jobs[job]['limit_s'] >= 0:
            jobs[job]['req_time_s'] = jobs[job]['limit_s']
        started = epoch(start)
        if started is not None and state != 'PENDING':
            jobs[job]['start_ts'] = started
        if len(fields) > 9:
            gpus = requested_gpus(fields[9])
            if gpus is not None:
                jobs[job]['req_gpus'] = gpus
        if len(fields) > 10:
            gpus = requested_gpus(fields[10])
            if gpus is not None:
                jobs[job]['alloc_gpus'] = gpus
        ended = epoch(end)
        if ended is not None and state in ('COMPLETED','FAILED','TIMEOUT','OUT_OF_MEMORY','CANCELLED','NODE_FAIL','PREEMPTED'):
            jobs[job]['end_ts'] = ended
        if '_' in job:
            jobs[job]['array_parent'] = int(job.split('_',1)[0])
        if state == 'PENDING':
            jobs[job]['queued_s'] = submit_age(submit, now)
    return jobs


def parse_estimates(text, jobs, now):
    positions = {}
    for line in text.splitlines():
        fields = line.split('|')
        if len(fields) != 3:
            continue
        job, partition, start = fields
        if job not in jobs or jobs[job]['state'] != STATES['PENDING']:
            continue
        positions[partition] = positions.get(partition,0) + 1
        jobs[job]['queue_pos'] = positions[partition]
        estimate = epoch(start)
        if estimate is not None and estimate >= now:
            jobs[job]['est_start_s'] = int(estimate-now)


def parse_fairshare(text, user):
    for line in text.splitlines():
        fields = line.split('|')
        if len(fields) < 2 or fields[0].strip() != user:
            continue
        try:
            value = float(fields[1])
            if 0 <= value <= 1:
                return value
        except ValueError:
            continue
    return None


def parse_squeue(text, now):
    jobs = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.split('|')
        if len(fields) != 6:
            raise ValueError('unexpected squeue row format')
        job, state, reason, elapsed, limit, submit = fields
        state = normal_state(state)
        if not JOB_ID.fullmatch(job) or state not in STATES:
            continue
        jobs[job] = {'state': STATES[state], 'reason': REASONS.get(reason, 99 if reason and reason not in ('None', 'Unknown') else 0),
                     'elapsed_s': duration(elapsed), 'limit_s': duration(limit), 'exit': -1}
        if jobs[job]['limit_s'] >= 0:
            jobs[job]['req_time_s'] = jobs[job]['limit_s']
        if '_' in job:
            jobs[job]['array_parent'] = int(job.split('_',1)[0])
        if state == 'PENDING':
            jobs[job]['queued_s'] = submit_age(submit, now)
    return jobs


def observe(user, now=None, runner=subprocess.run, *, accounting_days=7):
    now = time.time() if now is None else now
    row = {'agent/heartbeat': 1, 'agent/version': 1, 'agent/observed_unix': now}
    queries = [
        ['squeue', '-u', user, '-h', '-o', '%i|%T|%r|%M|%l|%V'],
        ['sacct', '-u', user, '-S', f'now-{accounting_days}days', '-n', '-P', '-X', '-o', 'JobIDRaw,State,ExitCode,Elapsed,Timelimit,Reason,Submit,Start,End,ReqTRES,AllocTRES'],
    ]
    try:
        current = runner(queries[0], capture_output=True, text=True, timeout=8, check=True).stdout
        history = runner(queries[1], capture_output=True, text=True, timeout=8, check=True).stdout
        jobs = parse_sacct(history, now)
        for job, values in parse_squeue(current, now).items():
            jobs[job] = {**jobs.get(job,{}), **values}
        if any(job['state'] == STATES['PENDING'] for job in jobs.values()):
            try:
                estimates = runner(['squeue','--start','-u',user,'-h','-o','%i|%P|%S'], capture_output=True,text=True,timeout=8,check=True).stdout
                parse_estimates(estimates,jobs,now)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass  # Optional, site-dependent estimate.
        try:
            shares = runner(['sshare','-u',user,'-h','-P','-o','User,FairShare'], capture_output=True,text=True,timeout=8,check=True).stdout
            fairshare = parse_fairshare(shares,user)
            if fairshare is not None:
                row['cluster/fairshare'] = fairshare
        except (OSError, ValueError, subprocess.SubprocessError):
            pass  # Optional, site-dependent fair-share.
        for job, values in jobs.items():
            for key, value in values.items():
                row[f'job/{job}/{key}'] = value
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        # Do not publish a partial job list as an authoritative observation.
        print(f'Slurm collection failed: {type(exc).__name__}', file=sys.stderr)
        row['agent/error'] = 1
    return row


def allocation_metrics(data):
    """Validate optional site-provided allocation facts; omit missing values."""
    if not isinstance(data,dict):
        raise ValueError('allocation source must return an object')
    result = {}
    for source, target in (('used_h','cluster/alloc_used_h'),('total_h','cluster/alloc_total_h')):
        value = data.get(source)
        if isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value >= 0 and (source != 'total_h' or value > 0):
            result[target] = value
    reset = data.get('reset_ts')
    if isinstance(reset,(int,float)) and not isinstance(reset,bool) and math.isfinite(reset) and reset > 0:
        result['cluster/alloc_reset_ts'] = int(reset)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cluster', default=os.environ.get('RUNS_CLUSTER') or os.environ.get('SLURM_CLUSTER_NAME'))
    parser.add_argument('--user', default=getpass.getuser())
    parser.add_argument('--dry-run', action='store_true', help='Print the observation without importing Trackio or sending data')
    allocation = parser.add_mutually_exclusive_group()
    allocation.add_argument('--allocation-file', default=os.environ.get('RUNS_ALLOCATION_FILE'), help='Optional owner-supplied JSON allocation facts')
    allocation.add_argument('--allocation-command', default=os.environ.get('RUNS_ALLOCATION_COMMAND'), help='Optional site command returning JSON allocation facts; executed without a shell')
    args = parser.parse_args(argv)
    if not args.cluster:
        parser.error('set RUNS_CLUSTER or pass --cluster')
    row = observe(args.user)
    try:
        if args.allocation_file:
            with open(args.allocation_file, encoding='utf-8') as file:
                row.update(allocation_metrics(json.load(file)))
        elif args.allocation_command:
            command = shlex.split(args.allocation_command)
            if not command:
                raise ValueError('allocation command is empty')
            result = subprocess.run(command, capture_output=True, text=True, timeout=8, check=True)
            if len(result.stdout) > 65536:
                raise ValueError('allocation output too large')
            row.update(allocation_metrics(json.loads(result.stdout)))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f'Allocation data unavailable: {type(exc).__name__}', file=sys.stderr)
    if args.dry_run:
        print(json.dumps({'cluster': args.cluster, 'metrics': row}, sort_keys=True))
    else:
        server = os.environ.get('TRACKIO_SERVER_URL')
        if not server:
            parser.error('TRACKIO_SERVER_URL is required for upload')
        os.environ.pop('TRACKIO_SPACE_ID', None)
        import trackio
        trackio.init(project='_runs_sched', name=args.cluster, resume='allow', server_url=server,
                     auto_log_cpu=False, auto_log_gpu=False)
        try:
            trackio.log(row, step=int(row['agent/observed_unix']))
        finally:
            trackio.finish()
    return 1 if row.get('agent/error') else 0


if __name__ == '__main__':
    raise SystemExit(main())
