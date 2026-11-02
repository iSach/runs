#!/usr/bin/env python3
"""Write and verify synthetic scalar and image data in local staging."""
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/staging/server'
TOKEN = ROOT / 'data/staging/secrets/write-token'
URL = 'http://127.0.0.1:17860'


def main():
    token = TOKEN.read_text().strip()
    run = 'smoke-' + secrets.token_hex(4)
    with tempfile.TemporaryDirectory(prefix='trackio-staging-client-') as tmp:
        env = os.environ.copy()
        env.pop('TRACKIO_SPACE_ID', None)
        env.update(TRACKIO_DIR=tmp, TRACKIO_SERVER_URL=URL, TRACKIO_WRITE_TOKEN=token, STAGING_RUN=run)
        producer = "from PIL import Image; import os,trackio; trackio.init(project='staging-validation',name=os.environ['STAGING_RUN'],config={'synthetic':True},auto_log_cpu=False,auto_log_gpu=False); trackio.log({'loss':0.25,'preview':trackio.Image(Image.new('RGB',(8,8),'blue'))},step=0); trackio.finish()"
        result = subprocess.run([sys.executable, '-c', producer], env=env, capture_output=True, text=True, timeout=90)
        if result.returncode:
            raise RuntimeError('synthetic SDK producer failed')
    headers = {'X-Trackio-Write-Token': token}
    with httpx.Client(timeout=10, trust_env=False) as client:
        response = client.post(URL + '/api/get_metric_values', headers=headers, json={'args': ['staging-validation', run, 'preview'], 'kwargs': {}})
        response.raise_for_status()
        points = response.json()['data']
        if not points:
            raise RuntimeError('synthetic image metric is missing')
        image_path = DATA / 'media' / points[0]['value']['file_path']
        image = client.get(URL + '/file', headers=headers, params={'path': str(image_path)})
        if image.status_code != 200 or not image.content.startswith(b'\x89PNG\r\n\x1a\n'):
            raise RuntimeError('synthetic image was not readable')
    print(f'PASS: synthetic run {run} and its image were written and read back')


if __name__ == '__main__':
    main()
