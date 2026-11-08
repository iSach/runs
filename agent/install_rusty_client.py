"""Install an immutable receiving client on Rusty using its existing credential.

No training checkout, shell startup file, cron entry or credential is changed.
Optionally submit a single disposable three-minute CPU receiver check.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ['agent/runs_training.py','agent/runs_training_upload.py','agent/runs_previews.py',
           'agent/runs_media.py','client/journal.py','client/upload_journal.py','client/replay.py',
           'tests/runs_media_probe.py','tests/fixtures/ingest/image.png',
           'tests/fixtures/ingest/animation.gif','tests/fixtures/ingest/rollout.mp4']
REMOTE = r'''
import base64,fcntl,json,os,pathlib,shlex,subprocess,sys,time
payload=json.load(sys.stdin)
os.umask(0o077)
home=pathlib.Path.home()
base=home/'.local/share/runs-training'
base.mkdir(parents=True,exist_ok=True,mode=0o700)
token=home/'.local/share/trackio-staging/write-token'
if token.stat().st_uid!=os.getuid() or token.stat().st_mode & 0o077:
 raise RuntimeError('existing credential must be owner-only')
with (base/'install.lock').open('a') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX)
 release=base/'releases'/payload['revision']
 release.mkdir(parents=True,exist_ok=True,mode=0o700)
 for name,encoded in payload['files'].items():
  parts=pathlib.PurePosixPath(name)
  if parts.is_absolute() or '..' in parts.parts: raise RuntimeError('invalid release path')
  path=release/name
  path.parent.mkdir(parents=True,exist_ok=True)
  content=base64.b64decode(encoded)
  if path.exists() and path.read_bytes()!=content: raise RuntimeError('immutable release conflict')
  path.write_bytes(content);path.chmod(0o600)
 check=subprocess.run([sys.executable,'-c','from agent.runs_training import TrainingRun; from agent.runs_media import FORMATS; import httpx; assert hasattr(TrainingRun,"media") and ".mp4" in FORMATS'],cwd=release,capture_output=True,timeout=15)
 if check.returncode: raise RuntimeError('installed client import check failed')
 current=base/'current'
 if current.exists() and not current.is_symlink(): raise RuntimeError('current must be a managed symlink')
 previous=os.readlink(current) if current.is_symlink() else None
 pending=base/('.current-'+str(time.time_ns()))
 pending.symlink_to(release);os.replace(pending,current)
 env=base/'env.sh'
 values={'RUNS_ROOT':str(current),'RUNS_UPLOAD_PY':sys.executable,'RUNS_TOKEN_FILE':str(token),'RUNS_SERVER_URL':'https://ingest.runs.isach.be','RUNS_CLUSTER':'flatiron-rusty'}
 env.write_text(''.join('export '+key+'='+shlex.quote(value)+'\n' for key,value in values.items())+'export PYTHONPATH="$RUNS_ROOT${PYTHONPATH:+:$PYTHONPATH}"\n')
 env.chmod(0o600)
 result={'release':str(release),'previous':previous,'environment':str(env),'cluster':'flatiron-rusty','uploader_python':sys.executable,'credential_reused':True}
 if payload.get('smoke'):
  output=base/('receiver-validation-'+str(time.time_ns())+'.out')
  command=[sys.executable,str(release/'tests/runs_media_probe.py'),'--url','https://ingest.runs.isach.be','--token-file',str(token),'--cluster','flatiron-rusty']
  wrap='cd '+shlex.quote(str(release))+' && exec '+shlex.join(command)
  submitted=subprocess.run(['sbatch','--parsable','--account=other','--partition=genx','--cpus-per-task=1','--mem=512M','--time=00:03:00','--job-name=runs-receiver-check','--output='+str(output),'--wrap='+wrap],capture_output=True,text=True,timeout=20,check=True)
  result.update(job_id=submitted.stdout.strip(),output=str(output))
 (base/'client-installation.json').write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps(result))
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smoke',action='store_true')
    args = parser.parse_args()
    files = {name:base64.b64encode((ROOT/name).read_bytes()).decode() for name in SOURCES}
    revision = hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()[:16]
    command = shlex.join(['.local/share/trackio-staging/venv/bin/python','-c',REMOTE])
    result = subprocess.run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=12','rusty',command],
        input=json.dumps({'revision':revision,'files':files,'smoke':args.smoke}),text=True,
        capture_output=True,timeout=75,check=True)
    print(result.stdout.strip())


if __name__ == '__main__':
    main()
