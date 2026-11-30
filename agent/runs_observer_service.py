#!/usr/bin/env python3
"""One durable, non-overlapping scheduler tick; suitable for a user cron job."""
import argparse
import fcntl
import getpass
import json
import os
from pathlib import Path
import sqlite3
import time
from urllib.parse import urlsplit
import uuid

import httpx

try:
    from .runs_slurm_agent import observe, STATES
except ImportError:
    from runs_slurm_agent import observe, STATES

TERMINAL = {STATES[name] for name in ('COMPLETED', 'FAILED', 'TIMEOUT', 'OUT_OF_MEMORY', 'CANCELLED', 'NODE_FAIL', 'PREEMPTED')}


class PendingCapacityError(RuntimeError):
    pass


class ObserverStore:
    def __init__(self, directory, *, server, cluster, user):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(directory, 0o700)
        self.db = sqlite3.connect(directory / 'observer.sqlite3', timeout=2)
        os.chmod(directory / 'observer.sqlite3', 0o600)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS pending (id TEXT PRIMARY KEY, observed REAL NOT NULL, metrics TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, seen REAL NOT NULL, fields TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS jobs_seen ON jobs(seen);
        ''')
        self.identity = {'server':server, 'cluster':cluster, 'user':user}
        saved = self.get('identity')
        if saved is not None and saved != self.identity:
            self.db.close()
            raise RuntimeError('observer state belongs to another destination, user or cluster')
        if saved is None:
            self.set('identity', self.identity)
        self.run_id = uuid.uuid5(uuid.NAMESPACE_URL, 'runs-observer-v2/' + json.dumps(self.identity, sort_keys=True)).hex
        self.config = {'runs_observer': {'version':2, 'cluster':cluster, 'user':user}}
        self.db.commit()

    def get(self, key, default=None):
        row = self.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key,json.dumps(value,allow_nan=False)))

    def enqueue(self, observation, *, history_days=90, max_pending_bytes=32*1024*1024):
        row = dict(observation)
        now = row['agent/observed_unix']
        if not row.get('agent/error'):
            jobs = {}
            for key, value in row.items():
                parts = key.split('/')
                if len(parts) == 3 and parts[0] == 'job':
                    jobs.setdefault(parts[1], {})[parts[2]] = value
            for job, fields in jobs.items():
                self.db.execute('INSERT OR REPLACE INTO jobs VALUES (?,?,?)', (job,now,json.dumps(fields)))
            self.db.execute('DELETE FROM jobs WHERE seen < ?', (now-history_days*86400,))
            # Repeated terminal facts remain readable after sacct's seven-day
            # query window and do not require a browser-local terminal cache.
            terminal = ','.join('?' for _ in TERMINAL)
            for job, seen, data in self.db.execute(
                f"SELECT id,seen,fields FROM jobs WHERE json_extract(fields, '$.state') IN ({terminal})", tuple(TERMINAL)
            ):
                fields = json.loads(data)
                if job not in jobs:
                    row.update({f'job/{job}/{key}':value for key,value in fields.items()})
                    row[f'job/{job}/observed_unix'] = seen
        data = json.dumps(row, separators=(',',':'), allow_nan=False)
        size = self.db.execute('SELECT COALESCE(SUM(length(metrics)),0) FROM pending').fetchone()[0]
        if size + len(data.encode()) > max_pending_bytes:
            self.db.commit()  # Retain authoritative job facts even at capacity.
            raise PendingCapacityError('observer pending storage limit reached')
        identifier = uuid.uuid4().hex
        self.db.execute('INSERT INTO pending VALUES (?,?,?)', (identifier,now,data))
        self.db.commit()  # Durable local record precedes every network request.
        return identifier

    def flush(self, client, token, *, after_send=None):
        batch = self.db.execute('SELECT id,observed,metrics FROM pending ORDER BY observed DESC,id LIMIT 50').fetchall()
        batch.sort(key=lambda row:(row[1],row[0]))
        if not batch:
            return 0
        server = self.identity['server']
        def api(name, **params):
            response = client.post(server + '/api/' + name, headers={'X-Trackio-Write-Token':token}, json=params)
            response.raise_for_status()
            body = response.json()
            if body.get('error') or 'data' not in body:
                raise RuntimeError('observer API rejected the request')
            return body['data']
        version = client.get(server + '/version', headers={'X-Trackio-Write-Token':token})
        version.raise_for_status()
        if version.json().get('version') != '0.44.0':
            raise RuntimeError('unsupported Trackio server version')
        project = '_runs_sched'
        existing = api('get_run_configs', project=project).get(self.run_id)
        if existing is not None and existing != self.config:
            raise RuntimeError('conflicting observer configuration on server')
        entries = [{'project':project, 'run':self.identity['cluster'], 'run_id':self.run_id,
                    'log_id':identifier, 'step':int(at), 'metrics':json.loads(data), 'config':self.config}
                   for identifier,at,data in batch]
        api('bulk_log', logs=entries, hf_token=None)
        if after_send:
            after_send()
        identifiers = ','.join("'" + entry['log_id'] + "'" for entry in entries)
        query = 'SELECT log_id, run_id, step, metrics FROM metrics WHERE log_id IN (' + identifiers + ')'
        expected = {entry['log_id']:(entry['run_id'],entry['step'],entry['metrics']) for entry in entries}
        deadline = time.monotonic()+10
        while True:
            result = api('query_project', project=project, query=query)
            actual = {row['log_id']:(row['run_id'],row['step'],json.loads(row['metrics'])) for row in result['rows']}
            if actual == expected:
                break
            if time.monotonic() >= deadline:
                raise RuntimeError('observer upload not confirmed')
            time.sleep(.2)
        if api('get_run_configs', project=project).get(self.run_id) != self.config:
            raise RuntimeError('observer configuration not confirmed')
        self.db.executemany('DELETE FROM pending WHERE id=?', [(entry['log_id'],) for entry in entries])
        self.db.commit()
        return len(entries)

    def close(self):
        self.db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cluster', required=True)
    parser.add_argument('--user', default=getpass.getuser())
    parser.add_argument('--server', required=True)
    parser.add_argument('--token-file', type=Path, required=True)
    parser.add_argument('--state-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    origin = urlsplit(args.server)
    if origin.scheme != 'https' or not origin.hostname or origin.username or origin.password or origin.path not in ('','/') or origin.query or origin.fragment:
        parser.error('server must be a bare HTTPS origin')
    if args.token_file.stat().st_mode & 0o077:
        parser.error('token file permissions are too broad')
    token = args.token_file.read_text().strip()
    if not token:
        parser.error('empty token file')
    args.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.umask(0o077)
    with (args.state_dir / 'observer.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        store = ObserverStore(args.state_dir,server=args.server.rstrip('/'),cluster=args.cluster,user=args.user)
        failed = False
        try:
            now = time.time()
            if now >= store.get('next_observation', 0):
                # The daily wider sweep catches corrections and restores a
                # complete window after an outage. Routine ticks overlap a day.
                full_sweep = now - store.get('last_full_accounting', 0) >= 86400
                row = observe(args.user, now=now, accounting_days=7 if full_sweep else 1)
                try:
                    store.enqueue(row)
                except PendingCapacityError:
                    # Capacity must not prevent replay of the existing queue.
                    store.set('last_collection_error','pending storage limit')
                    print('Observer snapshot deferred: pending storage limit')
                    failed = True
                failures = store.get('observation_failures',0)+1 if row.get('agent/error') else 0
                if full_sweep and not failures:
                    store.set('last_full_accounting', now)
                store.set('observation_failures', failures)
                store.set('last_observation',now)
                store.set('next_observation',now + min(900,60*2**min(failures,4)) if failures else now+50)
                failed |= bool(failures)
            if now >= store.get('next_upload',0):
                try:
                    with httpx.Client(timeout=httpx.Timeout(5,connect=3),trust_env=False) as client:
                        delivered = store.flush(client,token)
                    store.set('upload_failures',0)
                    if delivered:
                        store.set('last_upload',time.time())
                    store.set('next_upload',0)
                    print(f'Observer confirmed {delivered} observations')
                except (httpx.HTTPError, RuntimeError, ValueError) as exc:
                    failures = store.get('upload_failures',0)+1
                    store.set('upload_failures',failures)
                    store.set('next_upload',now + min(900,60*2**min(failures-1,4)))
                    store.set('last_upload_error',type(exc).__name__)
                    print('Observer upload deferred: ' + type(exc).__name__)
                    failed = True
            store.db.commit()
        finally:
            store.close()
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
