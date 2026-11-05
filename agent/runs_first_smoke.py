#!/usr/bin/env python3
"""Disposable Slurm CPU run for checking staging journal delivery on one cluster.

This is a validation job, not a training integration. The producer appends
locally; a separate process uploads without blocking its metric loop. Journals
are retained even when the server is unavailable or an upload is interrupted.
"""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client-root', required=True, type=Path)
    parser.add_argument('--cluster', required=True)
    parser.add_argument('--steps', type=int, default=32)
    parser.add_argument('--interval', type=float, default=2)
    args = parser.parse_args()
    if not 1 <= args.steps <= 1000 or not 0 < args.interval <= 60:
        parser.error('invalid smoke duration')
    job = os.environ.get('SLURM_JOB_ID', '')
    if not job.isdigit():
        parser.error('run this disposable test inside a Slurm job')
    root = args.client_root.resolve()
    sys.path.insert(0, str(root))
    from client.journal import ScalarJournal

    destination = 'https://ingest.runs.isach.be'
    token_file = root / 'write-token'
    journal = root / 'journals' / f'first-smoke-{args.cluster}-{job}'
    config = {
        'synthetic': True,
        'purpose': 'disposable first-run validation',
        'runs_slurm': {'cluster': args.cluster, 'job_id': job,
                       'node': os.environ.get('SLURMD_NODENAME'),
                       'partition': os.environ.get('SLURM_JOB_PARTITION')},
        'runs_meta': {'total_steps': args.steps - 1, 'primary_metric': 'val/loss', 'primary_unit': ''},
    }
    writer = ScalarJournal(journal, project='runs-first-smoke', name=f'{args.cluster}-{job}',
                           config=config, destination=destination)
    print(f'Synthetic run: {args.cluster}-{job}; journal retained at {journal}', flush=True)
    process = None
    last_upload = 0.0

    def start_upload():
        return subprocess.Popen([sys.executable, '-m', 'client.upload_journal', str(journal),
                                 '--url', destination, '--token-file', str(token_file)],
                                cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    try:
        for step in range(args.steps):
            metric = {'train/loss': 0.8 * math.exp(-step / 18) + 0.05,
                      'val/loss': 0.9 * math.exp(-step / 20) + 0.08}
            if step == 0:
                metric.update({'_event/attempt': 1, '_attempt/job_id': int(job), '_attempt/resume_step': 0})
            if not writer.log(metric, step=step):
                raise RuntimeError('local journal append failed: ' + str(writer.error))
            now = time.monotonic()
            if (process is None or process.poll() is not None) and now - last_upload >= 6:
                process = start_upload()
                last_upload = now
            if step + 1 < args.steps:
                time.sleep(args.interval)
        if not writer.finish():
            raise RuntimeError('could not record the synthetic outcome')
        if process is not None:
            try:
                process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)
        # A final bounded attempt can deliver records appended during the last upload.
        process = start_upload()
        try:
            result = process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=5)
            result = 1
        checkpoint = journal / 'upload-checkpoint.json'
        try:
            confirmed = json.loads(checkpoint.read_text())['offset'] == (journal / 'events.jsonl').stat().st_size
        except (OSError, KeyError, ValueError, TypeError):
            confirmed = False
        if result or not confirmed:
            raise RuntimeError('final upload was not confirmed; the local journal is retained')
        print(f'PASS: wrote {args.steps} synthetic steps and confirmed the final upload', flush=True)
    finally:
        writer.close()


if __name__ == '__main__':
    main()
