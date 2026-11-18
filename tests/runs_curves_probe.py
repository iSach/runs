"""Send 1-D curves through TrainingRun to a disposable local Trackio server and verify them exactly."""
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.runs_curves import upload_curves, value_of
from agent.runs_training import TrainingRun
from agent.runs_training_upload import drain, pending
from client.replay import api


def main():
    with tempfile.TemporaryDirectory(prefix='runs-curves-probe-') as tmp:
        base = Path(tmp)
        token_file = base/'token'; token_file.write_text('disposable-curves-token'); token_file.chmod(0o600)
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
            k = np.arange(1, 65)
            with TrainingRun(project='curves-probe', name='spectra', directory=base/'journal', config={'synthetic': True},
                             destination=url, upload=False, total_steps=300, primary_metric='train/loss') as run:
                for step in (100, 200, 300):
                    assert run.log({'train/loss': 1/step}, step=step)
                    spectrum = k.astype(np.float64)**(-5/3) * math.exp(-step/300)
                    assert run.curve('spectra/energy', spectrum, x=k, step=step, x_label='k', y_label='E(k)', x_scale='log', y_scale='log')
                    profile = [math.sin(i/5)*step for i in range(200)]
                    profile[50] = float('nan')  # a gap
                    assert run.curve('profile/velocity', profile, step=step)
            records = [json.loads(line) for line in (run.directory/'curves.jsonl').read_text().splitlines()]
            assert len(records) == 6 and records[1]['y'][50] is None and records[1]['x'] is None
            # Scalars establish the run first; then a lost acknowledgement is replayed without duplicates.
            assert drain(run.directory, token_file) >= 3
            try:
                upload_curves(run.directory, url, token, after_send=lambda: (_ for _ in ()).throw(RuntimeError('lost ack')))
            except RuntimeError as exc:
                assert str(exc) in ('lost ack',), exc
            deadline = time.monotonic()+60
            while pending(run.directory):
                drain(run.directory, token_file)
                if time.monotonic() > deadline:
                    raise RuntimeError('curves were not confirmed')
            with httpx.Client(timeout=30, trust_env=False) as client:
                rows = api(client, url, token, 'query_project', 'curves-probe',
                           "SELECT log_id, step, metrics FROM metrics WHERE json_type(metrics, '$.\"spectra/energy\"') = 'object' OR json_type(metrics, '$.\"profile/velocity\"') = 'object' ORDER BY id")['rows']
                assert len(rows) == 6, f'expected 6 curve rows without duplicates, got {len(rows)}'
                by_id = {row['log_id']: row for row in rows}
                for record in records:
                    row = by_id[record['id']]
                    assert row['step'] == record['step'] and json.loads(row['metrics']) == {record['name']: value_of(record)}
                logs = api(client, url, token, 'get_logs', 'curves-probe', run_id=run.identity['id'])
                assert sum('train/loss' in row for row in logs) == 3
            print('PASS: curves recorded locally, uploaded after scalars, verified exactly, gaps kept, lost-ack replay without duplicates')
        finally:
            server.terminate(); server.wait(timeout=10)


if __name__ == '__main__':
    main()
