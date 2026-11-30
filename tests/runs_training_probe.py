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
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.runs_training import TrainingRun
from agent.runs_training_upload import drain, pending
from client.upload_journal import upload_once
from agent.runs_previews import upload_previews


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
        image = base/'prediction.png'
        Image.new('L',(16,16),128).save(image)
        with TrainingRun(project='adapter-probe', name='same-name', directory=directory,
                config={'seed': 7}, destination=url, upload=False) as run:
            for step in range(120):
                run.log({'train/mse': 1/(step+1)}, step=step)
            assert run.preview(images={'prediction':image},field='scalar-field',step=119,unit='K',limits=[0,10])
        Image.new('L',(16,16),255).save(image)
        assert pending(directory)
        env = dict(os.environ, TRACKIO_DIR=str(base/'server'), TRACKIO_TOKEN_FILE=str(token_file),
                   TRACKIO_FRONTEND_DIR=str(ROOT/'runs-ui'), TRACKIO_PORT=url.rsplit(':', 1)[1])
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
                frontend = client.get(url+'/')
                assert '<title>Runs</title>' in frontend.text and 'frontend_version' not in frontend.text
                assert client.get(url+'/', headers={'If-None-Match': frontend.headers['ETag']}).status_code == 304
                try:
                    upload_once(directory, url, token, after_send=lambda: (_ for _ in ()).throw(RuntimeError('response lost')))
                except RuntimeError as exc:
                    assert str(exc) == 'response lost'
                else:
                    raise RuntimeError('replay fault did not run')
                while upload_once(directory,url,token):
                    pass
                try:
                    upload_previews(directory,url,token,after_send=lambda: (_ for _ in ()).throw(RuntimeError('media response lost')))
                except RuntimeError as exc:
                    assert str(exc) == 'media response lost'
                else:
                    raise RuntimeError('media fault did not run')
                while pending(directory):
                    drain(directory, token_file)
                assert drain(directory, token_file) == 0
                rows = client.post(url+'/api/get_logs', json={'project': 'adapter-probe', 'run_id': run.identity['id']}).json()['data']
                assert len(rows) == 123
                attempt = run.identity['id']
                assert client.post(url+'/api/runs/v1/scalars', json={}).status_code == 403
                project = client.get(url+'/api/runs/v1/project', params={'project': 'adapter-probe'})
                project.raise_for_status()
                opened = project.json()
                assert [(item['id'], item['rows'], item['outcome']) for item in opened['runs']] == [(attempt, 123, 1)]
                unchanged = client.get(url+'/api/runs/v1/project', params={'project': 'adapter-probe',
                    'generation': opened['generation'], 'since': opened['revision']}).json()
                assert unchanged['runs'] == [] and not unchanged['reset']
                csv = client.get(url+'/api/runs/v1/export', params={'project': 'adapter-probe', 'run': attempt,
                    'metric': 'train/mse', 'lower': 118, 'upper': 119})
                assert csv.text.splitlines() == ['step,value', f'118,{1/119}', f'119,{1/120}']
                # The run's own ending arrives once, at its last step, in the form the live view's run list reads.
                ending = "SELECT step, json_extract(metrics, '$.\"_event/outcome\"') AS outcome FROM metrics WHERE run_id = '"+run.identity['id']+"' AND instr(metrics, '\"_event/outcome\"') > 0 AND json_valid(metrics)"
                assert client.post(url+'/api/query_project',json={'project':'adapter-probe','query':ending}).json()['data']['rows'] == [{'step': 119, 'outcome': 1}]
                preview = next(row['_runs_preview'] for row in rows if '_runs_preview' in row)
                assert preview['unit'] == 'K' and preview['limits'] == [0,10]
                query = "SELECT step, timestamp, metrics FROM metrics WHERE run_id = '"+run.identity['id']+"' AND json_type(metrics, '$._runs_preview') = 'object' ORDER BY id DESC LIMIT 200"
                metadata = client.post(url+'/api/query_project',json={'project':'adapter-probe','query':query}).json()['data']
                assert len(metadata['rows']) == 1
                settings = client.post(url+'/api/get_settings',json={}).json()['data']
                response = client.get(url+'/file',params={'path':settings['media_dir']+'/'+preview['images']['prediction']['file_path']})
                import io
                with Image.open(io.BytesIO(response.content)) as actual:
                    assert actual.getpixel((0,0)) == 128
                assert len([r for r in rows if 'train/mse' in r]) == 120
                assert next(row['train/mse'] for row in reversed(rows) if 'train/mse' in row) == 1/120
            print('PASS: offline producer, 120 metrics, transactional recovery, no duplicates, protected ingestion, incremental run list, exact CSV, immutable image bytes')
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == '__main__':
    main()
