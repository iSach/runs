#!/usr/bin/env python3
"""Measure local Trackio read behavior on a disposable long-history fixture."""
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx


def main():
    with tempfile.TemporaryDirectory(prefix='trackio-perf-') as tmp:
        env = os.environ.copy()
        for key in ('TRACKIO_SPACE_ID', 'TRACKIO_SERVER_URL', 'TRACKIO_WRITE_TOKEN'):
            env.pop(key, None)
        env.update(TRACKIO_DIR=str(Path(tmp) / 'data'), TRACKIO_WRITE_TOKEN='disposable-performance-token')
        producer = '''from trackio.sqlite_storage import SQLiteStorage as S
project='performance-fixture'
for i in range(100):
 name=f'run-{i:03d}'
 S.bulk_log(project,name,[{'loss':1/(1+j/10),'val':1/(1+j/15)} for j in range(40)],steps=list(range(40)),run_id=name,config={'seed':i})
for begin in range(40,100000,5000):
 steps=list(range(begin,min(begin+5000,100000)))
 S.bulk_log(project,'run-000',[{'loss':1/(1+j/10),'val':1/(1+j/15)} for j in steps],steps=steps,run_id='run-000')
'''
        t0 = time.monotonic()
        subprocess.run([sys.executable, '-c', producer], env=env, check=True, timeout=120)
        print(f'fixture: 100 runs, one with 100000 points, created in {time.monotonic()-t0:.2f}s')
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
                raise RuntimeError('server startup timed out')
            requests = {
                'run list': ('get_runs_for_project', ['performance-fixture'], {}),
                'one run 3000 points': ('get_logs_batch', ['performance-fixture', [{'run': 'run-000', 'run_id': 'run-000'}]], {'max_points': 3000, 'scalar_only': True}),
                'one run 1000 points': ('get_logs_batch', ['performance-fixture', [{'run': 'run-000', 'run_id': 'run-000'}]], {'max_points': 1000, 'scalar_only': True}),
                '64 runs 3000 points': ('get_logs_batch', ['performance-fixture', [{'run': f'run-{i:03d}', 'run_id': f'run-{i:03d}'} for i in range(64)]], {'max_points': 3000, 'scalar_only': True}),
            }
            with httpx.Client(timeout=60, trust_env=False) as client:
                for label, (endpoint, args, kwargs) in requests.items():
                    samples = []
                    for _ in range(3):
                        start = time.monotonic()
                        response = client.post(f'{url}/api/{endpoint}', json={'args': args, 'kwargs': kwargs})
                        samples.append(time.monotonic() - start)
                        response.raise_for_status()
                        if response.json().get('error'):
                            raise RuntimeError(f'{label}: {response.json()["error"]}')
                    print(f'{label}: median {statistics.median(samples)*1000:.0f} ms, {len(response.content)} bytes (uncompressed)')
                response = client.post(f'{url}/api/get_logs_batch', json={'args': ['performance-fixture', [{'run': f'run-{i:03d}'} for i in range(100)]], 'kwargs': {}})
                print(f'100-run batch: HTTP {response.status_code} (upstream limit is 64 runs per request)')
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == '__main__':
    main()
