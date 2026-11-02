#!/usr/bin/env python3
"""Stop-and-copy staging, restart it, then read a restored disposable copy."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/staging/server'
TOKEN = ROOT / 'data/staging/secrets/write-token'


def main():
    start_time = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='trackio-restore-') as tmp:
        copy = Path(tmp) / 'server'
        subprocess.run(['systemctl', '--user', 'stop', 'trackio-staging.service'], check=True, timeout=20)
        try:
            shutil.copytree(DATA, copy)
        finally:
            subprocess.run(['systemctl', '--user', 'start', 'trackio-staging.service'], check=True, timeout=20)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        env = os.environ.copy()
        env.update(TRACKIO_DIR=str(copy), TRACKIO_TOKEN_FILE=str(TOKEN), TRACKIO_PORT=str(port))
        server = subprocess.Popen([sys.executable, str(ROOT / 'server/launch.py')], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        url = f'http://127.0.0.1:{port}'
        try:
            with httpx.Client(timeout=5, trust_env=False) as client:
                for _ in range(150):
                    if server.poll() is not None:
                        raise RuntimeError('restored service exited')
                    try:
                        if client.get(url + '/version').is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(.1)
                else:
                    raise RuntimeError('restored service did not start')
                headers = {'X-Trackio-Write-Token': TOKEN.read_text().strip()}
                def api(endpoint, args):
                    response = client.post(url + '/api/' + endpoint, headers=headers, json={'args': args, 'kwargs': {}})
                    response.raise_for_status()
                    return response.json()['data']
                runs = api('get_runs_for_project', ['staging-validation'])
                if not runs:
                    raise RuntimeError('no validation runs restored')
                run = runs[0]['name']
                configs = api('get_run_configs', ['staging-validation'])
                if not any(config.get('synthetic') is True for config in configs.values()):
                    raise RuntimeError('synthetic configuration missing from restore')
                points = api('get_metric_values', ['staging-validation', run, 'preview'])
                loss = api('get_metric_values', ['staging-validation', run, 'loss'])
                if not points or not loss:
                    raise RuntimeError('restored metric or image reference missing')
                media = copy / 'media' / points[0]['value']['file_path']
                response = client.get(url + '/file', headers=headers, params={'path': str(media)})
                if response.status_code != 200 or not response.content.startswith(b'\x89PNG\r\n\x1a\n'):
                    raise RuntimeError('restored media missing')
            print(f'PASS: isolated stop-and-copy restore read run, scalar, configuration and media in {time.monotonic()-start_time:.1f}s')
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == '__main__':
    main()
