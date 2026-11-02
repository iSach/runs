#!/usr/bin/env python3
"""Disposable Slurm SDK smoke: not suitable for valuable training runs."""
import os
import socket
import tempfile
import time
from pathlib import Path

# Node-local temporary storage is deliberate for this disposable test. It is
# not an outage-safe location for a valuable run's pending records.
job = os.environ['SLURM_JOB_ID']
cluster = os.environ.get('TRACKIO_STAGING_CLUSTER', 'flatiron-rusty')
prefix = cluster if cluster in ('alan', 'lucia') else 'flatiron'
run = f'{prefix}-{job}'
token_file = Path.home() / '.local/share/trackio-staging/write-token'
token = token_file.read_text().strip()
local = tempfile.mkdtemp(prefix='trackio-synthetic-')
os.environ.pop('TRACKIO_SPACE_ID', None)
os.environ.update(TRACKIO_DIR=local, TRACKIO_STORAGE_MODE='sqlite', TRACKIO_SERVER_URL='https://ingest.runs.isach.be', TRACKIO_WRITE_TOKEN=token)

import httpx
from PIL import Image
import trackio

if trackio.__version__ != '0.44.0':
    raise RuntimeError('unexpected Trackio client version')
trackio.init(project='slurm-smoke', name=run, config={'synthetic': True, 'cluster': cluster, 'slurm_job_id': job, 'compute_host': socket.gethostname()}, auto_log_cpu=False, auto_log_gpu=False)
for step in range(5):
    metrics = {'loss': 1 / (step + 1)}
    if step == 0:
        metrics['preview'] = trackio.Image(Image.new('RGB', (16, 16), 'orange'))
    trackio.log(metrics, step=step)
    time.sleep(1)
trackio.finish()

with httpx.Client(timeout=15, trust_env=False) as client:
    response = client.post('https://ingest.runs.isach.be/api/get_metric_values', headers={'X-Trackio-Write-Token': token}, json={'args': ['slurm-smoke', run, 'loss'], 'kwargs': {}})
    response.raise_for_status()
    values = response.json().get('data') or []
    if len(values) != 5:
        raise RuntimeError(f'expected 5 recorded scalar steps, found {len(values)}')
    image = client.post('https://ingest.runs.isach.be/api/get_metric_values', headers={'X-Trackio-Write-Token': token}, json={'args': ['slurm-smoke', run, 'preview'], 'kwargs': {}})
    image.raise_for_status()
    if not image.json().get('data'):
        raise RuntimeError('image metadata missing from server')
print(f'PASS: synthetic Slurm job {job} delivered 5 scalar steps and image metadata')
