#!/usr/bin/env python3
"""Exercise an experimental local journal with outages and process interruption."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path('/home/sach/track')
sys.path.insert(0, str(ROOT))


def main():
    from client.journal import ScalarJournal
    from client.upload_journal import upload_once

    with tempfile.TemporaryDirectory(prefix='trackio-journal-') as tmp:
        root = Path(tmp)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        disabled = ScalarJournal(root / 'rank1', project='journal', name='run', config={}, destination=url, rank=1)
        assert not disabled.log({'loss': 1}, step=0) and not (root / 'rank1').exists()
        budget = ScalarJournal(root / 'budget', project='journal', name='run', config={}, destination=url, max_bytes=1024)
        step = 0
        while budget.log({'loss': float(step)}, step=step):
            step += 1
        assert budget.error == 'journal size budget reached' and (root / 'budget/events.jsonl').stat().st_size <= 1024
        budget.close()
        token = 'disposable-journal-token'
        token_file = root / 'token'
        token_file.write_text(token)
        token_file.chmod(0o600)
        journal = root / 'attempt-one'
        env = os.environ.copy()
        env['JOURNAL_DIR'] = str(journal)
        env['JOURNAL_DESTINATION'] = url
        producer = '''import os,time
from client.journal import ScalarJournal
j=ScalarJournal(os.environ['JOURNAL_DIR'],project='journal',name='synthetic',config={'seed':7},destination=os.environ['JOURNAL_DESTINATION'],logical_run_id='shared-logical-run')
for i in range(3):
 t=time.monotonic(); assert j.log({'loss':float('nan') if i==1 else 1/(i+1)},step=i); print(round((time.monotonic()-t)*1000,2),flush=True)
os._exit(17)
'''
        result = subprocess.run([sys.executable, '-c', producer], cwd=ROOT, env=env, capture_output=True, text=True, timeout=20)
        if result.returncode != 17:
            raise RuntimeError('could not simulate interrupted producer')
        times = [float(line) for line in result.stdout.splitlines()]
        before = (journal / 'events.jsonl').read_bytes()
        try:
            upload_once(journal, 'http://127.0.0.1:1', token)
        except RuntimeError as exc:
            if 'destination' not in str(exc):
                raise
        else:
            raise RuntimeError('journal accepted a different destination')
        try:
            upload_once(journal, url, token)
        except httpx.HTTPError:
            pass
        else:
            raise RuntimeError('offline upload unexpectedly succeeded')
        if (journal / 'upload-checkpoint.json').exists() or (journal / 'events.jsonl').read_bytes() != before:
            raise RuntimeError('offline upload changed the journal or checkpoint')
        server_env = os.environ.copy()
        server_env.update(TRACKIO_DIR=str(root / 'server'), TRACKIO_TOKEN_FILE=str(token_file), TRACKIO_PORT=str(port))
        server_env.pop('TRACKIO_FRONTEND_DIR', None)
        server = subprocess.Popen([sys.executable, str(ROOT / 'server/launch.py')], env=server_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError('journal-test server exited')
                try:
                    if httpx.get(url + '/version', timeout=.5).is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError('journal-test server timed out')
            try:
                upload_once(journal, url, token, after_send=lambda: (_ for _ in ()).throw(RuntimeError('simulated lost response')))
            except RuntimeError as exc:
                if str(exc) != 'simulated lost response':
                    raise
            else:
                raise RuntimeError('could not simulate interruption')
            if (journal / 'upload-checkpoint.json').exists():
                raise RuntimeError('records were acknowledged before verification')
            if upload_once(journal, url, token) != 3 or upload_once(journal, url, token) != 0:
                raise RuntimeError('journal replay count was incorrect')
            header = json.loads(before.splitlines()[0])
            second = ScalarJournal(root / 'attempt-two', project='journal', name='synthetic', config={'seed':7}, destination=url, logical_run_id='shared-logical-run')
            assert second.attempt_id != header['attempt_id'] and second.log({'loss':0.25}, step=0) and second.finish()
            assert upload_once(root / 'attempt-two', url, token) == 1
            checkpoint = (journal / 'upload-checkpoint.json').read_bytes()
            with (journal / 'events.jsonl').open('ab') as file:
                file.write(b'{"type":')
            if upload_once(journal, url, token) != 0 or (journal / 'upload-checkpoint.json').read_bytes() != checkpoint:
                raise RuntimeError('an incomplete tail was incorrectly acknowledged')
            with httpx.Client(timeout=10, trust_env=False) as client:
                def metric(name):
                    response = client.post(url + '/api/get_metric_values', json={'args': ['journal', None, name], 'kwargs': {'run_id': header['attempt_id']}})
                    response.raise_for_status()
                    return response.json()['data']
                if len(metric('loss')) != 2 or len(metric('monitor/nonfinite/loss')) != 1 or len(metric('monitor/produced_unix')) != 3:
                    raise RuntimeError('journal metrics or non-finite indication were lost or duplicated')
                configs = client.post(url + '/api/get_run_configs', json={'args': ['journal'], 'kwargs': {}}).json()['data']
                if configs[header['attempt_id']]['trackio_monitor']['logical_run_id'] != 'shared-logical-run':
                    raise RuntimeError('logical run identity was lost')
                if configs[second.attempt_id]['trackio_monitor']['logical_run_id'] != 'shared-logical-run':
                    raise RuntimeError('resumed attempt identity was lost')
            print('PASS: rank filtering and disk budget behaved as expected')
            print('PASS: interrupted producer records survived offline upload and replayed once after simulated response loss')
            print('PASS: destination isolation, incomplete-tail handling, non-finite indication, production times and two attempt identities')
            print(f'Local durable append maximum: {max(times):.2f} ms for three synthetic scalar records')
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == '__main__':
    main()
