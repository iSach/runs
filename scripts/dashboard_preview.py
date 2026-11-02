#!/usr/bin/env python3
"""Capture the unmodified Trackio dashboard with synthetic local data."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'

def main():
    if not CHROME.exists():
        raise SystemExit('A local Chromium headless shell is required; adjust CHROME for this machine.')
    prefix = os.environ.get('TRACKIO_PREVIEW_PREFIX', 'default-dashboard')
    if not prefix.replace('-', '').isalnum():
        raise ValueError('preview prefix must be alphanumeric or hyphens')
    output = ROOT / 'docs' / f'{prefix}.png'
    with tempfile.TemporaryDirectory(prefix='trackio-preview-') as tmp:
        env = os.environ.copy()
        for key in ('TRACKIO_SPACE_ID', 'TRACKIO_SERVER_URL', 'TRACKIO_WRITE_TOKEN'):
            env.pop(key, None)
        env.update(TRACKIO_DIR=str(Path(tmp) / 'data'), TRACKIO_WRITE_TOKEN='disposable-preview-token')
        producer = '''import math, trackio
for run in range(8):
 trackio.init(project='synthetic-physics', name=f'training-seed-{run:02}', config={'seed':run,'model':'synthetic','learning_rate':0.001},auto_log_cpu=False,auto_log_gpu=False)
 for step in range(120):
  trackio.log({'train/loss':math.exp(-step/28)+0.02+run*0.006,'val/loss':math.exp(-step/34)+0.05+run*0.008}, step=step)
 trackio.finish()
'''
        subprocess.run([sys.executable, '-c', producer], env=env, check=True, stdout=subprocess.DEVNULL, timeout=120)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        launcher = "import sys,trackio; trackio.show(host='127.0.0.1',server_port=int(sys.argv[1]),open_browser=False,share=False,block_thread=True,mcp_server=False)"
        server = subprocess.Popen([sys.executable, '-c', launcher, str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError('server exited')
                try:
                    if httpx.get(url + '/version', timeout=.5).is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError('server startup timeout')
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=str(CHROME), headless=True, args=['--no-sandbox', '--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
                page = browser.new_page(viewport={'width': 1440, 'height': 1000})
                requests = set()
                page.on('request', lambda req: requests.add((req.method, urlsplit(req.url).path)))
                page.goto(url, wait_until='domcontentloaded', timeout=30000)
                page.get_by_text('training-seed-07', exact=False).first.wait_for(timeout=30000)
                page.wait_for_timeout(1000)
                page.screenshot(path=str(output))
                phone = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
                phone.goto(url, wait_until='domcontentloaded', timeout=30000)
                phone.get_by_text('Metrics', exact=True).first.wait_for(timeout=30000)
                phone.wait_for_timeout(3000)
                phone.screenshot(path=str(ROOT / 'docs' / f'{prefix}-phone.png'))
                browser.close()
                print('Desktop initial-view request methods and paths:')
                for method, path in sorted(requests):
                    print(method, path)
            print(f'Synthetic dashboard screenshots: {output} and docs/{prefix}-phone.png')
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()

if __name__ == '__main__':
    main()
