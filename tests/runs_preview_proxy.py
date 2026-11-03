#!/usr/bin/env python3
"""Verify the proposed static preview path against disposable local Caddy/auth."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'


class Auth(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.headers.get('Cookie') == 'preview-test=allowed' else 401)
        self.end_headers()

    def log_message(self, *_):
        pass


auth = ThreadingHTTPServer(('127.0.0.1', 0), Auth)
thread = threading.Thread(target=auth.serve_forever, daemon=True)
thread.start()
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
fragment = (ROOT / 'docs/runs-ui/Caddy-preview.fragment').read_text()
configuration = f'''{{
  auto_https off
  admin off
}}
http://127.0.0.1:{port} {{
  route {{
    forward_auth 127.0.0.1:{auth.server_port} {{
      uri /verify
    }}
{fragment}
    respond 404
  }}
}}
'''
with tempfile.TemporaryDirectory(prefix='runs-preview-test-') as tmp:
    path = Path(tmp) / 'Caddyfile'
    path.write_text(configuration)
    subprocess.run(['caddy', 'validate', '--adapter', 'caddyfile', '--config', str(path)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
    process = subprocess.Popen(['caddy', 'run', '--adapter', 'caddyfile', '--config', str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(base_url=f'http://127.0.0.1:{port}', follow_redirects=False, timeout=2, trust_env=False) as client:
            for _ in range(100):
                try:
                    response = client.get('/preview/?demo=1')
                    break
                except httpx.HTTPError:
                    if process.poll() is not None:
                        raise RuntimeError('Caddy exited')
                    time.sleep(.1)
            else:
                raise RuntimeError('Caddy did not start')
            assert response.status_code == 401
            headers = {'Cookie': 'preview-test=allowed'}
            assert client.get('/preview', headers=headers).status_code == 308
            assert '<title>Runs' in client.get('/preview/?demo=1', headers=headers).text
            assert client.get('/preview/fixtures/demo.json', headers=headers).json()['generated_at']
            assert client.get('/preview/js/api.js', headers=headers).status_code == 200
            assert client.post('/preview/api/get_all_projects', headers=headers, json={}).status_code != 200
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(CHROME), headless=True, args=['--no-sandbox', '--disable-background-networking'])
            context = browser.new_context(viewport={'width':390,'height':844}, is_mobile=True, has_touch=True)
            context.add_cookies([{'name':'preview-test','value':'allowed','url':f'http://127.0.0.1:{port}'}])
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{port}/preview/?demo=1', wait_until='networkidle')
            page.get_by_text('DEMO · SYNTHETIC').wait_for()
            assert page.locator('.run-link').count() == 16
            assert not errors, errors
            browser.close()
        print('PASS: unauthenticated preview denied; authenticated synthetic frontend and assets served; preview API not exposed')
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        auth.shutdown()
        auth.server_close()
