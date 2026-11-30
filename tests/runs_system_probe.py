"""Send CPU/RAM/GPU samples through TrainingRun to a disposable local Trackio server and verify them exactly."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.runs_system import upload_system
from agent.runs_training import TrainingRun
from agent.runs_training_upload import drain, pending
from client.replay import api


def main():
    with tempfile.TemporaryDirectory(prefix='runs-system-probe-') as tmp:
        base = Path(tmp)
        token_file = base/'token'; token_file.write_text('disposable-system-token'); token_file.chmod(0o600)
        token = token_file.read_text()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        env = dict(os.environ, TRACKIO_DIR=str(base/'server'), TRACKIO_TOKEN_FILE=str(token_file), TRACKIO_PORT=str(port))
        server = subprocess.Popen([sys.executable, str(ROOT/'server/launch.py')], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(150):
                try:
                    if httpx.get(url+'/version', trust_env=False, timeout=.5).is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError('disposable server did not start')
            with TrainingRun(project='system-probe', name='sampled', directory=base/'journal', config={'synthetic': True},
                             destination=url, upload=False, system_interval=.2) as run:
                for step in range(1, 6):
                    assert run.log({'train/loss': 1/step}, step=step)
                    time.sleep(.3)
            records = [json.loads(line) for line in (run.directory/'system.jsonl').read_text().splitlines()]
            assert len(records) >= 5, len(records)
            # Scalars establish the run; a lost acknowledgement is then replayed without duplicates.
            assert drain(run.directory, token_file) >= 5
            try:
                upload_system(run.directory, url, token, after_send=lambda: (_ for _ in ()).throw(RuntimeError('lost ack')))
            except RuntimeError as exc:
                assert str(exc) == 'lost ack', exc
            deadline = time.monotonic()+60
            while pending(run.directory):
                drain(run.directory, token_file)
                if time.monotonic() > deadline:
                    raise RuntimeError('system samples were not confirmed')
            run_id = run.identity['id']
            with httpx.Client(timeout=30, trust_env=False) as client:
                # The exact query the live viewer runs (runs-ui/js/live/data.js).
                rows = api(client, url, token, 'query_project', 'system-probe',
                           f"SELECT id, timestamp, metrics FROM system_metrics WHERE run_id = '{run_id}' ORDER BY id DESC LIMIT 1000")['rows']
                assert len(rows) == len(records), f'expected {len(records)} rows without duplicates, got {len(rows)}'
                by_metrics = sorted(json.dumps(json.loads(row['metrics']), sort_keys=True) for row in rows)
                assert by_metrics == sorted(json.dumps(r['metrics'], sort_keys=True) for r in records)
                latest = json.loads(rows[0]['metrics'])
                assert 'cpu/utilization' in latest and 'memory/percent' in latest, latest
                logs = api(client, url, token, 'get_system_logs', 'system-probe', run_id=run_id)
                assert len(logs) == len(records)
            print(f'PASS: {len(records)} system samples recorded locally, uploaded after scalars, verified exactly, '
                  f'lost-ack replay without duplicates; latest keys: {sorted(latest)}')
        finally:
            server.terminate(); server.wait(timeout=10)


if __name__ == '__main__':
    main()
