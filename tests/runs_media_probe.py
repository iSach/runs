"""Verify named metrics and PNG/GIF/MP4 bytes against Trackio, locally or from Slurm."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import uuid

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from agent.runs_media import upload_media
from agent.runs_training import TrainingRun
from agent.runs_training_upload import drain, pending
from client.replay import api, verify_url


def exercise(base, url, token_file, cluster, *, faults=False):
    token = token_file.read_text().strip()
    name = 'receive-'+(os.environ.get('SLURM_JOB_ID') or uuid.uuid4().hex[:12])
    project = 'runs-ingest-validation'
    directory = base/'journal'
    fixture = ROOT/'tests/fixtures/ingest'
    # Valid trailing ISO-BMFF free box exercises streaming beyond the former
    # 5 MiB image limit, without needing ffmpeg in the training environment.
    movie = base/'large-rollout.mp4'
    with movie.open('wb') as file:
        file.write((fixture/'rollout.mp4').read_bytes())
        file.write(struct.pack('>I4s',6*1024*1024+8,b'free'))
        file.write(b'\0'*(6*1024*1024))
    with TrainingRun(project=project,name=name,directory=directory,config={'synthetic':True,'purpose':'disposable receiver validation'},
            destination=url,cluster=cluster,upload=False) as run:
        for step in range(1,4):
            assert run.log({'custom/score':step/3,'eval/rollout-position-error':1/(step+1)},step=step)
        for step, key, path in [(1,'figures/state',fixture/'image.png'),(2,'rollout/animation',fixture/'animation.gif'),(3,'rollout/video',movie)]:
            assert run.media(key,path,step=step,caption='Synthetic '+key,
                             metadata={'sample':'receiver-check','frames':3 if step > 1 else 1})
    records = [json.loads(line) for line in (directory/'media.jsonl').read_text().splitlines()]
    if faults:
        asset = directory/'media-assets'/records[0]['asset']
        original = asset.read_bytes()
        asset.write_bytes(b'broken file')
        assert drain(directory,token_file) >= 4  # Scalars reach the server even though media cannot.
        try:
            drain(directory,token_file)
        except RuntimeError as exc:
            assert 'local media changed' in str(exc)
        else:
            raise AssertionError('corrupt media was accepted')
        asset.write_bytes(original)
        try:
            upload_media(directory,url,token,after_send=lambda: (_ for _ in ()).throw(RuntimeError('lost media acknowledgement')))
        except RuntimeError as exc:
            assert str(exc) == 'lost media acknowledgement'
        else:
            raise AssertionError('fault injection did not run')
    deadline = time.monotonic()+180
    while pending(directory):
        drain(directory,token_file)
        if time.monotonic() > deadline:
            raise RuntimeError('receiver confirmation timed out; local files retained')
    assert drain(directory,token_file) == 0
    with httpx.Client(timeout=30,trust_env=False) as client:
        rows = api(client,url,token,'get_logs',project,run_id=run.identity['id'])
        media = [row for row in rows if '_runs_media' in row]
        scalars = [row for row in rows if 'custom/score' in row]
        # 3 media + 3 scalars + the attempt event + the run's own outcome.
        assert len(media) == 3 and len(scalars) == 3 and len(rows) == 8, len(rows)
        assert [row['_event/outcome'] for row in rows if '_event/outcome' in row] == [1]
        assert [row['custom/score'] for row in scalars] == [1/3,2/3,1]
        assert {row['_runs_media']['kind'] for row in media} == {'image','animation','video'}
        settings = api(client,url,token,'get_settings')
        headers = {'X-Trackio-Write-Token':token}
        for row in media:
            info = row['_runs_media']
            assert info['name'] in row
            assert info['caption'] == 'Synthetic '+info['name']
            assert info['metadata']['sample'] == 'receiver-check'
            params = {'path':settings['media_dir']+'/'+info['file']['file_path']}
            response = client.get(url+'/file',params=params,headers=headers)
            response.raise_for_status()
            assert len(response.content) == info['size_bytes']
            assert hashlib.sha256(response.content).hexdigest() == info['sha256']
            assert response.headers['content-type'].split(';')[0] == info['content_type']
            if info['kind'] == 'video':
                partial = client.get(url+'/file',params=params,headers={**headers,'Range':'bytes=0-15'})
                assert partial.status_code == 206 and partial.content == response.content[:16]
            if url.startswith('https://'):
                assert client.get(url+'/file',params=params).status_code == 403
        query = "SELECT log_id FROM metrics WHERE run_id = '"+run.identity['id']+"' AND json_type(metrics, '$._runs_media') = 'object'"
        assert len(api(client,url,token,'query_project',project,query)['rows']) == 3
    return {'project':project,'name':name,'run_id':run.identity['id'],'cluster':cluster,
            'scalar_steps':3,'media_files':3,'largest_bytes':movie.stat().st_size,
            'confirmed':True,'journal':str(directory),'range_request':206}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url')
    parser.add_argument('--token-file',type=Path)
    parser.add_argument('--cluster',default='local-test')
    args = parser.parse_args()
    if args.url:
        url = verify_url(args.url)
        token_file = args.token_file.expanduser()
        if token_file.stat().st_mode & 0o077 or token_file.stat().st_uid != os.getuid():
            raise SystemExit('credential file must be owner-only')
        base = Path.home()/'.local/share/runs-training/validation'/('receiver-'+str(time.time_ns()))
        base.mkdir(parents=True,mode=0o700)
        print(json.dumps(exercise(base,url,token_file,args.cluster)),flush=True)
        return
    with tempfile.TemporaryDirectory(prefix='runs-media-probe-') as tmp:
        base = Path(tmp)
        token_file = base/'token'; token_file.write_text('disposable-media-token'); token_file.chmod(0o600)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0)); port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        env = dict(os.environ,TRACKIO_DIR=str(base/'server'),TRACKIO_TOKEN_FILE=str(token_file),TRACKIO_PORT=str(port))
        server = subprocess.Popen([sys.executable,str(ROOT/'server/launch.py')],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(150):
                try:
                    if httpx.get(url+'/version',trust_env=False,timeout=.5).is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError('disposable server did not start')
            print(json.dumps(exercise(base,url,token_file,args.cluster,faults=True)))
            crashed = TrainingRun(project='runs-ingest-validation',name='killed-producer',directory=base/'killed',
                                  config={},destination=url,upload=False)
            crashed.log({'custom/retained':1},step=0)
            crashed.writer.close()  # No terminal marker, as after SIGKILL.
            flushed = subprocess.run([sys.executable,'-m','agent.runs_training_upload',str(crashed.directory),
                '--token-file',str(token_file),'--drain','--drain-seconds','5'],cwd=ROOT,
                capture_output=True,text=True,timeout=20,check=True)
            assert 'Upload confirmed' in flushed.stdout and not pending(crashed.directory)
            print('PASS: custom scalars, PNG, animated GIF, streamed MP4, exact bytes, range reads, corruption isolation and lost-ack replay')
        finally:
            server.terminate(); server.wait(timeout=10)


if __name__ == '__main__':
    main()
