#!/usr/bin/env python3
"""Start a disposable loopback Authelia and check its authorization policy."""
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
IMAGE = 'authelia/authelia:4.39.28'

with tempfile.TemporaryDirectory(prefix='trackio-authelia-') as tmp:
    directory = Path(tmp)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    config = yaml.safe_load((ROOT / 'auth/configuration.test.yml').read_text())
    config['server']['address'] = f'tcp://127.0.0.1:{port}/'
    # This test exercises denial, not remembered-session persistence.
    del config['session']['redis']
    (directory / 'configuration.yml').write_text(yaml.safe_dump(config))
    digest = subprocess.check_output(['sudo', '-n', 'docker', 'run', '--rm', '--network', 'none', IMAGE, 'authelia', 'crypto', 'hash', 'generate', 'argon2', '--password', 'temporary-test-password', '--no-confirm'], text=True).strip().split('Digest: ', 1)[1]
    (directory / 'users.yml').write_text(yaml.safe_dump({'users': {'sach': {'displayname': 'Fixture User', 'password': digest, 'email': 'fixture@example.invalid', 'groups': []}}}))
    name = 'trackio-authelia-trial-' + secrets.token_hex(6)
    command = ['sudo', '-n', 'docker', 'run', '--rm', '--name', name, '--network', 'host', '-v', f'{directory}:/config', IMAGE, 'authelia', '--config', '/config/configuration.yml']
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        headers = {'X-Forwarded-Proto': 'https', 'X-Forwarded-Host': 'runs.isach.be', 'X-Forwarded-Uri': '/', 'X-Forwarded-Method': 'GET', 'X-Forwarded-For': '127.0.0.1'}
        for _ in range(150):
            if process.poll() is not None:
                raise RuntimeError('Authelia exited during startup')
            try:
                response = httpx.get(f'http://127.0.0.1:{port}/api/authz/forward-auth', headers=headers, timeout=.5, follow_redirects=False)
                break
            except httpx.HTTPError:
                time.sleep(.1)
        else:
            raise RuntimeError('Authelia startup timed out')
        assert response.status_code in (302, 303, 401), f'unexpected anonymous authorization status: {response.status_code}'
        assert 'auth.runs.isach.be' in response.headers.get('location', ''), 'anonymous browser was not sent to the expected login host'
        print(f'PASS: disposable Authelia rejected anonymous browser access (HTTP {response.status_code}) and directed it to the login host')
    finally:
        subprocess.run(['sudo', '-n', 'docker', 'stop', '-t', '2', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
