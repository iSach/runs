"""Exercise the training adapter and idempotent recovery against real Trackio."""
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
from agent.runs_training import TrainingRun
from agent.runs_training_upload import drain, pending
from client.upload_journal import upload_once


def main():
    with tempfile.TemporaryDirectory(prefix='runs-training-probe-') as tmp:
        base = Path(tmp)
        token = 'disposable-training-token'
        token_file = base/'token'
        token_file.write_text(token)
        token_file.chmod(0o600)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            url = f'http://127.0.0.1:{sock.getsockname()[1]}'
        directory = base/'journal'
        # The training process finishes while the destination is offline.
        with TrainingRun(project='adapter-probe', name='same-name', directory=directory,
                config={'seed': 7}, destination=url, upload=False) as run:
            for step in range(120):
                run.log({'train/mse': 1/(step+1)}, step=step)
        assert pending(directory)
        env = dict(os.environ, TRACKIO_DIR=str(base/'server'), TRACKIO_TOKEN_FILE=str(token_file), TRACKIO_PORT=url.rsplit(':', 1)[1])
        server = subprocess.Popen([sys.executable, str(ROOT/'server/launch.py')], cwd=ROOT,
                                  env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(timeout=5, trust_env=False) as client:
                for _ in range(150):
                    try:
                        if client.get(url+'/version').is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(.1)
                else:
                    raise RuntimeError('test server did not start')
                try:
                    upload_once(directory, url, token, after_send=lambda: (_ for _ in ()).throw(RuntimeError('response lost')))
                except RuntimeError as exc:
                    assert str(exc) == 'response lost'
                else:
                    raise RuntimeError('replay fault did not run')
                while pending(directory):
                    drain(directory, token_file)
                assert drain(directory, token_file) == 0
                rows = client.post(url+'/api/get_logs', json={'project': 'adapter-probe', 'run_id': run.identity['id']}).json()['data']
                assert len(rows) == 121
                assert len([r for r in rows if 'train/mse' in r]) == 120
                assert rows[-1]['train/mse'] == 1/120
            print('PASS: offline producer, 120 metrics, batch recovery, response-loss replay with no duplicates')
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == '__main__':
    main()
