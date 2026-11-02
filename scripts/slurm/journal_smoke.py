#!/usr/bin/env python3
"""Synthetic single-process test of the experimental local-first journal."""
import os
import statistics
import time
from pathlib import Path

from client.journal import ScalarJournal

job = os.environ['SLURM_JOB_ID']
cluster = os.environ['TRACKIO_STAGING_CLUSTER']
base = Path.home() / '.local/share/trackio-staging'
journal = base / 'journals' / (cluster + '-' + job)
writer = ScalarJournal(journal, project='slurm-journal-smoke', name=cluster + '-' + job, config={'synthetic': True, 'cluster': cluster, 'slurm_job_id': job}, destination='https://ingest.runs.isach.be', logical_run_id='synthetic-' + cluster + '-' + job)
times = []
for step in range(5):
    start = time.monotonic()
    if not writer.log({'loss': 1 / (step + 1)}, step=step):
        raise RuntimeError('synthetic local journal failed: ' + str(writer.error))
    times.append((time.monotonic() - start) * 1000)
if not writer.finish():
    raise RuntimeError('synthetic journal did not record its outcome')
print(f'Local durable writes: median {statistics.median(times):.2f} ms, maximum {max(times):.2f} ms; count {len(times)}')
if os.environ.get('TRACKIO_JOURNAL_TEST_LOCAL_ONLY') == '1':
    print('PASS: local-only journal test; no upload was attempted')
else:
    from client.upload_journal import upload_once
    token = (base / 'write-token').read_text().strip()
    delivered = upload_once(journal, 'https://ingest.runs.isach.be', token)
    if delivered != 5 or upload_once(journal, 'https://ingest.runs.isach.be', token) != 0:
        raise RuntimeError('journal upload or duplicate handling failed')
    print(f'PASS: {cluster} synthetic job {job} confirmed five durable scalar records over HTTPS')
