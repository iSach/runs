#!/usr/bin/env python3
"""Check durable scheduler replay against the pinned disposable Trackio server."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from agent.runs_observer_service import ObserverStore

with tempfile.TemporaryDirectory(prefix='runs-observer-probe-') as tmp:
    base = Path(tmp)
    token = 'disposable-observer-token'
    token_file = base / 'token'
    token_file.write_text(token)
    token_file.chmod(0o600)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    env = os.environ.copy()
    env.update(TRACKIO_DIR=str(base/'server'),TRACKIO_TOKEN_FILE=str(token_file),TRACKIO_PORT=str(port))
    server = subprocess.Popen([sys.executable,str(ROOT/'server/launch.py')],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    store = ObserverStore(base/'observer',server=url,cluster='probe',user='test')
    try:
        with httpx.Client(timeout=5,trust_env=False) as client:
            for _ in range(150):
                try:
                    if client.get(url+'/version').is_success:
                        break
                except httpx.HTTPError:
                    pass
                if server.poll() is not None:
                    raise RuntimeError('test server exited')
                time.sleep(.1)
            else:
                raise RuntimeError('test server did not start')
            now = time.time()
            store.enqueue({'agent/heartbeat':1,'agent/observed_unix':now,'job/7/state':2})
            try:
                store.flush(client,token,after_send=lambda: (_ for _ in ()).throw(RuntimeError('lost response')))
            except RuntimeError as exc:
                assert str(exc) == 'lost response'
            else:
                raise RuntimeError('fault injection did not run')
            assert store.flush(client,token) == 1
            assert store.flush(client,token) == 0
            store.enqueue({'agent/heartbeat':1,'agent/observed_unix':now+1,'job/7/state':3})
            assert store.flush(client,token) == 1
            response = client.post(url+'/api/get_logs',json={'project':'_runs_sched','run_id':store.run_id})
            response.raise_for_status()
            rows = response.json()['data']
            assert len(rows) == 2, len(rows)
            assert [row['job/7/state'] for row in rows] == [2,3]
        print('PASS: scheduler observations and configuration confirmed; lost-response replay produced no duplicate')
    finally:
        store.close()
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
