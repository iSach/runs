#!/usr/bin/env python3
"""Check deploy/Caddyfile against a local Caddy, the real upload token check and
fixtures for Trackio and browser sign-in.

The fixtures listen on a random 127.x.y.z address at the fixed ports that the
Caddyfile expects, so the test does not collide with a server on 127.0.0.1.
"""
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
import datetime
import json
import os
from pathlib import Path
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from auth.machine_auth import AuthServer  # noqa: E402

CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'
BACKEND = f'127.{random.randint(1, 254)}.{random.randint(1, 254)}.{random.randint(2, 254)}'
TOKEN = 'deploy-test-token'


class BrowserAuth(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith('/auth/verify'):
            self.send_response(200 if self.headers.get('Cookie') == 'deploy-test=allowed' else 401)
        else:
            self.send_response(200 if self.path.startswith('/auth/login') else 404)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def log_message(self, *_):
        pass


class Trackio(SimpleHTTPRequestHandler):
    """Serves runs-ui/ like Trackio does, and answers the read API with one run."""
    received = []

    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length', 0)))
        self.received.append((self.path, self.headers.get('Cookie'), self.headers.get('Authorization'), self.headers.get('X-Trackio-Write-Token')))
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        data = {
            '/api/get_all_projects': ['deploy-test'],
            '/api/get_runs_for_project': [{'id': 'first-run-id', 'name': 'deploy-test-run', 'created_at': now}],
            '/api/get_run_configs': {'first-run-id': {'runs_slurm': {'cluster': 'mycluster', 'job_id': '42'}}},
            '/api/get_system_logs_batch': [],
            '/api/get_logs': [{'step': 1, 'timestamp': now, 'val/loss': 0.5}],
        }.get(self.path, [])
        content = json.dumps({'data': data}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_):
        pass


def start(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
site = f'http://127.0.0.1:{port}'

with tempfile.TemporaryDirectory(prefix='runs-deploy-test-') as tmp:
    token_file = Path(tmp) / 'write-token'
    token_file.write_text(TOKEN + '\n')
    servers = [start(ThreadingHTTPServer((BACKEND, 19093), BrowserAuth)),
               start(AuthServer((BACKEND, 19092), token_file)),
               start(ThreadingHTTPServer((BACKEND, 17860), partial(Trackio, directory=str(ROOT / 'runs-ui'))))]
    path = Path(tmp) / 'Caddyfile'
    path.write_text('{\n\tauto_https off\n\tadmin off\n}\n' + (ROOT / 'deploy/Caddyfile').read_text())
    env = dict(os.environ, RUNS_DOMAIN=site, RUNS_BACKEND=BACKEND)
    subprocess.run(['caddy', 'validate', '--adapter', 'caddyfile', '--config', str(path)], env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
    process = subprocess.Popen(['caddy', 'run', '--adapter', 'caddyfile', '--config', str(path)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(base_url=site, follow_redirects=False, timeout=2, trust_env=False) as client:
            for _ in range(100):
                try:
                    response = client.get('/')
                    break
                except httpx.HTTPError:
                    if process.poll() is not None:
                        raise RuntimeError('Caddy exited')
                    time.sleep(.1)
            else:
                raise RuntimeError('Caddy did not start')
            # Signed out: only the sign-in pages answer.
            assert response.status_code == 401, response.status_code
            assert client.post('/api/get_all_projects', json={}).status_code == 401
            assert client.get('/api/runs/v1/project').status_code == 401
            assert client.get('/auth/login').status_code == 200
            # Signed in: reads work without credentials reaching Trackio; writes are refused.
            signed_in = {'Cookie': 'deploy-test=allowed', 'Authorization': 'Bearer x'}
            assert '<title>Runs' in client.get('/?demo=1', headers=signed_in).text
            assert client.get('/js/api.js', headers=signed_in).status_code == 200
            assert client.post('/api/get_all_projects', headers=signed_in, json={}).json()['data'] == ['deploy-test']
            assert client.post('/api/bulk_log', headers=signed_in, json={}).status_code == 403
            assert client.post('/api/runs/v1/scalars', headers=signed_in, json={}).status_code == 403
            assert all(not any(row[1:]) for row in Trackio.received), Trackio.received
            # Uploads: only the exact token reaches Trackio, and it can write.
            Trackio.received.clear()
            for bad in ('', 'wrong', TOKEN + 'x'):
                assert client.post('/api/bulk_log', headers={'X-Trackio-Write-Token': bad}, json={}).status_code == 403
            assert not Trackio.received
            assert client.post('/api/bulk_log', headers={'X-Trackio-Write-Token': TOKEN}, json={}).status_code == 200
            assert Trackio.received[-1][0] == '/api/bulk_log' and Trackio.received[-1][3] == TOKEN
            assert client.get('/', headers={'X-Trackio-Write-Token': TOKEN, 'Accept-Encoding': 'gzip'}).headers.get('content-encoding') == 'gzip'
            Trackio.received.clear()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(CHROME) if CHROME.exists() else None, headless=True, args=['--no-sandbox', '--disable-background-networking'])
            context = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
            context.add_cookies([{'name': 'deploy-test', 'value': 'allowed', 'url': site}])
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'{site}/classic.html?demo=1', wait_until='networkidle')
            page.get_by_text('DEMO · SYNTHETIC').wait_for()
            assert page.locator('.run-link').count() == 16
            page.goto(f'{site}/classic.html', wait_until='networkidle')
            page.get_by_text('EXPERIMENT MONITOR').wait_for()
            page.get_by_text('deploy-test-run').wait_for()
            assert any(row[0] == '/api/get_logs' for row in Trackio.received)
            assert all(not any(row[1:]) for row in Trackio.received)
            assert not errors, errors
            browser.close()
        print('PASS: deploy/Caddyfile refuses signed-out and bad-token requests, keeps signed-in people read-only, strips credentials, and passes uploads with the exact token')
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        for server in servers:
            server.shutdown()
            server.server_close()
