#!/usr/bin/env python3
"""Interrupt a disposable server during a live synthetic SDK run."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path('/home/sach/track')


def main():
    with tempfile.TemporaryDirectory(prefix='trackio-midrun-') as tmp:
        root = Path(tmp)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        token = root / 'token'
        token.write_text('disposable-outage-token')
        token.chmod(0o600)
        env = os.environ.copy()
        for key in ('TRACKIO_SPACE_ID', 'TRACKIO_FRONTEND_DIR', 'TRACKIO_SERVER_URL'):
            env.pop(key, None)
        env.update(TRACKIO_DIR=str(root / 'server'), TRACKIO_TOKEN_FILE=str(token), TRACKIO_PORT=str(port))
        server = None
        producer = None
        def start_server():
            nonlocal server
            server = subprocess.Popen([sys.executable, str(ROOT / 'server/launch.py')], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError('outage-test server exited')
                try:
                    if httpx.get(url + '/version', timeout=.5).is_success:
                        return
                except httpx.HTTPError:
                    pass
                time.sleep(.1)
            raise RuntimeError('outage-test server did not start')
        def wait_marker(name, timeout=30):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if (root / name).exists():
                    return
                if producer.poll() is not None:
                    _, error = producer.communicate()
                    raise RuntimeError('synthetic producer exited early: ' + error[-1000:])
                time.sleep(.1)
            raise RuntimeError(f'timed out waiting for {name}')
        try:
            start_server()
            client_env = env.copy()
            client_env.update(TRACKIO_DIR=str(root / 'client'), TRACKIO_SERVER_URL=url, TRACKIO_WRITE_TOKEN='disposable-outage-token', TEST_ROOT=str(root))
            script = '''import json,os,time
from pathlib import Path
import trackio
from trackio.sqlite_storage import SQLiteStorage
root=Path(os.environ['TEST_ROOT']); durations={}
def wait(name):
 deadline=time.monotonic()+45
 while not (root/name).exists():
  if time.monotonic()>deadline: raise RuntimeError('signal timeout')
  time.sleep(.05)
def log_range(phase, start, stop):
 vals=[]
 for step in range(start,stop):
  t=time.monotonic(); trackio.log({'loss':1/(step+1)},step=step); vals.append(time.monotonic()-t); time.sleep(.2)
 durations[phase]=vals
trackio.init(project='midrun',name='outage',config={'synthetic':True},auto_log_cpu=False,auto_log_gpu=False)
log_range('healthy',0,3); time.sleep(1); (root/'ready').touch()
wait('offline'); log_range('offline',3,8); time.sleep(2); (root/'offline_written').touch()
wait('online'); log_range('recovered',8,13); trackio.finish()
print(json.dumps({'pending':SQLiteStorage.has_pending_data('midrun'),'max_ms':{k:round(max(v)*1000,2) for k,v in durations.items()}}),flush=True)
'''
            producer = subprocess.Popen([sys.executable, '-c', script], env=client_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            wait_marker('ready')
            server.terminate()
            server.wait(timeout=10)
            (root / 'offline').touch()
            wait_marker('offline_written')
            start_server()
            (root / 'online').touch()
            try:
                output, error = producer.communicate(timeout=70)
            except subprocess.TimeoutExpired:
                producer.kill()
                producer.communicate()
                raise RuntimeError('synthetic producer exceeded the 70-second shutdown budget')
            if producer.returncode:
                raise RuntimeError('synthetic producer failed: ' + error[-1000:])
            response = httpx.post(url + '/api/get_metric_values', json={'args': ['midrun', 'outage', 'loss'], 'kwargs': {}}, timeout=10)
            response.raise_for_status()
            values = response.json().get('data') or []
            steps = [point['step'] for point in values]
            if sorted(steps) != list(range(13)):
                raise RuntimeError(f'expected 13 unique steps, observed {steps}')
            print('PASS: all 13 synthetic steps appeared once after mid-run outage')
            print('Producer timing:', output.splitlines()[-1])
        finally:
            if producer is not None and producer.poll() is None:
                producer.kill()
                producer.wait()
            if server is not None and server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__ == '__main__':
    main()
