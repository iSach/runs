#!/usr/bin/env python3
"""Verify the real staging HTTPS machine and browser paths with synthetic data."""
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'
INGEST = 'https://ingest.runs.isach.be'
BROWSER = 'https://runs.isach.be'
TOKEN = ROOT / 'data/staging/secrets/write-token'
BOOTSTRAP = ROOT / 'data/staging/secrets/browser-bootstrap'


def main():
    token = TOKEN.read_text().strip()
    password = dict(line.split(': ', 1) for line in BOOTSTRAP.read_text().splitlines())['Password']
    name = 'https-smoke-' + secrets.token_hex(4)
    with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
        for path in ('/', '/version', '/api/get_all_projects', '/file?path=anything'):
            response = client.get(INGEST + path)
            if response.status_code != 403:
                raise RuntimeError(f'anonymous machine path {path} returned {response.status_code}')
        response = client.get(INGEST + '/version', headers={'X-Trackio-Write-Token': 'wrong'})
        if response.status_code != 403:
            raise RuntimeError('incorrect machine token was not rejected')
        response = client.get(INGEST + '/version', headers={'X-Trackio-Write-Token': token})
        response.raise_for_status()
    with tempfile.TemporaryDirectory(prefix='trackio-https-client-') as tmp:
        env = os.environ.copy()
        env.pop('TRACKIO_SPACE_ID', None)
        env.update(TRACKIO_DIR=tmp, TRACKIO_SERVER_URL=INGEST, TRACKIO_WRITE_TOKEN=token, STAGING_RUN=name)
        producer = "from PIL import Image; import os,trackio; trackio.init(project='staging-validation',name=os.environ['STAGING_RUN'],config={'synthetic':True},auto_log_cpu=False,auto_log_gpu=False); trackio.log({'loss':0.125,'preview':trackio.Image(Image.new('RGB',(8,8),'green'))},step=0); trackio.finish()"
        result = subprocess.run([sys.executable, '-c', producer], env=env, capture_output=True, text=True, timeout=90)
        if result.returncode:
            raise RuntimeError('HTTPS synthetic producer failed')
    with httpx.Client(timeout=15, trust_env=False) as client:
        headers = {'X-Trackio-Write-Token': token}
        response = client.post(INGEST + '/api/get_metric_values', headers=headers, json={'args': ['staging-validation', name, 'preview'], 'kwargs': {}})
        response.raise_for_status()
        points = response.json().get('data')
        if not points:
            raise RuntimeError('HTTPS SDK image was not recorded')
        media = ROOT / 'data/staging/server/media' / points[0]['value']['file_path']
        response = client.get(INGEST + '/file', headers=headers, params={'path': str(media)})
        if response.status_code != 200 or not response.content.startswith(b'\x89PNG\r\n\x1a\n'):
            raise RuntimeError('HTTPS synthetic media could not be read')
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(CHROME), headless=True, args=['--no-sandbox', '--no-proxy-server'])
        page = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
        responses = []
        page.on('response', lambda response: responses.append(response) if '/api/' in response.url else None)
        start = time.monotonic()
        page.goto(BROWSER + '/?project=synthetic-staging', wait_until='domcontentloaded', timeout=30000)
        page.get_by_placeholder('Username *').fill('sach')
        page.get_by_placeholder('Password *').fill(password)
        page.locator('button[type=submit]').click(timeout=10000)
        page.get_by_text('Metrics', exact=True).first.wait_for(timeout=30000)
        page.get_by_text('train', exact=False).first.wait_for(timeout=30000)
        elapsed = time.monotonic() - start
        page.wait_for_timeout(3000)
        sizes = []
        for response in responses:
            if '/api/get_logs_batch' in response.url:
                try:
                    sizes.append(len(response.body()))
                except Exception:
                    pass
        outcome = page.evaluate("""async () => {
          const r = await fetch('/api/delete_run', {method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({args:[],kwargs:{}})});
          return r.status;
        }""")
        if outcome != 403:
            raise RuntimeError(f'browser mutation route unexpectedly returned {outcome}')
        page.screenshot(path=str(ROOT / 'docs/staging-phone.png'))
        browser.close()
    print(f'PASS: public HTTPS authenticated synthetic SDK/image, rejected anonymous and incorrect machine access, and blocked a browser mutation; phone browser sign-in and first useful chart took {elapsed:.1f}s')
    print(f'Initial long-history chart calls: {len(sizes)}, decoded response bytes: {sum(sizes)}')


if __name__ == '__main__':
    main()
