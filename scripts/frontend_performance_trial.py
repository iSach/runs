#!/usr/bin/env python3
"""Compare stock and adjusted UIs using an online copy of synthetic staging."""
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'


def run_trial(browser, data_dir, frontend):
    env = os.environ.copy()
    for key in ('TRACKIO_SPACE_ID', 'TRACKIO_SERVER_URL', 'TRACKIO_FRONTEND_DIR'):
        env.pop(key, None)
    env.update(TRACKIO_DIR=str(data_dir), TRACKIO_WRITE_TOKEN='disposable-test-token')
    if frontend:
        env['TRACKIO_FRONTEND_DIR'] = str(frontend)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    launcher = "import sys,trackio; trackio.show(host='127.0.0.1',server_port=int(sys.argv[1]),open_browser=False,share=False,block_thread=True,mcp_server=False)"
    server = subprocess.Popen([sys.executable, '-c', launcher, str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        url = f'http://127.0.0.1:{port}'
        for _ in range(150):
            if server.poll() is not None:
                raise RuntimeError('trial server exited')
            try:
                if httpx.get(url + '/version', timeout=.5).is_success:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(.1)
        else:
            raise RuntimeError('trial server timed out')
        page = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
        responses = []
        errors = []
        page.on('response', lambda response: responses.append(response) if '/api/get_logs_batch' in response.url else None)
        page.on('pageerror', lambda error: errors.append(str(error)))
        start = time.monotonic()
        page.goto(url + '/?project=synthetic-staging', wait_until='domcontentloaded', timeout=30000)
        page.get_by_text('train', exact=False).first.wait_for(timeout=30000)
        first = time.monotonic() - start
        page.wait_for_timeout(3000)
        sizes = []
        for response in responses:
            try:
                sizes.append(len(response.body()))
            except Exception:
                pass
        label = 'adjusted' if frontend else 'stock'
        page.screenshot(path=str(ROOT / 'docs' / f'performance-{label}-phone.png'))
        print(f'{label}: first chart container {first:.2f}s; {len(sizes)} chart calls; {sum(sizes)} decoded bytes')
        if errors:
            raise RuntimeError(f'{label} browser error: {errors[0]}')
        if frontend:
            page.get_by_title('Expand sidebar').click(timeout=5000)
            select_all = page.locator('input.select-all-cb')
            select_all.click(timeout=5000)
            if not select_all.is_checked():
                raise RuntimeError('the user could not select all runs')
            print('PASS: the adjusted dashboard still allows selecting all runs')
        page.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


def main():
    source = ROOT / 'data/staging/server/synthetic-staging.db'
    with tempfile.TemporaryDirectory(prefix='trackio-ui-perf-') as tmp:
        data_dir = Path(tmp)
        with sqlite3.connect(f'file:{source}?mode=ro', uri=True) as original:
            with sqlite3.connect(data_dir / source.name) as copy:
                original.backup(copy)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(CHROME), headless=True, args=['--no-sandbox', '--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
            try:
                run_trial(browser, data_dir, None)
                run_trial(browser, data_dir, ROOT / 'frontend/trackio-0.44.0/dist')
            finally:
                browser.close()


if __name__ == '__main__':
    main()
