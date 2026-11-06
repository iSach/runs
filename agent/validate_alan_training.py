"""Stage an immutable adapter checkout and submit one disposable Alan CPU job."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REMOTE = r'''
import json,os,pathlib,shlex,subprocess,sys,time
os.umask(0o077)
payload=json.load(sys.stdin)
base=pathlib.Path.home()/'.local/share/runs-training'
release=base/'releases'/payload['revision']
release.mkdir(parents=True,exist_ok=True)
for name,source in payload['files'].items():
 path=release/name
 path.parent.mkdir(parents=True,exist_ok=True)
 if path.exists() and path.read_text()!=source: raise RuntimeError('immutable release conflict')
 path.write_text(source)
if payload.get('install_only'):
 config=pathlib.Path.home()/'.config/runs/neuralmpm.json'
 config.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
 if config.exists():
  backup=config.with_name('neuralmpm.before-'+str(time.time_ns())+'.json')
  backup.write_bytes(config.read_bytes()); backup.chmod(0o600)
 settings={'agent_root':str(release),'uploader_python':sys.executable,'destination':'https://ingest.runs.isach.be','token_file':str(pathlib.Path.home()/'.local/share/trackio-staging/write-token'),'cluster':'alan'}
 config.write_text(json.dumps(settings,indent=2)+'\n'); config.chmod(0o600)
 print(json.dumps({'release':str(release),'config':str(config)}))
 raise SystemExit(0)
directory=base/'journals'/('validation-'+str(time.time_ns()))
output=base/('validation-'+str(time.time_ns())+'.out')
command=[sys.executable,'-m','agent.runs_train_example','--directory',str(directory),'--token-file',str(pathlib.Path.home()/'.local/share/trackio-staging/write-token'),'--steps','45','--interval','1']
wrap='cd '+shlex.quote(str(release))+' && exec '+shlex.join(command)
result=subprocess.run(['sbatch','--parsable','--job-name=runs-training-check','--partition=cpu-big','--cpus-per-task=1','--mem=1G','--time=00:03:00','--output='+str(output),'--wrap='+wrap],capture_output=True,text=True,timeout=15,check=True)
print(json.dumps({'job_id':result.stdout.strip(),'directory':str(directory),'output':str(output),'release':str(release)}))
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install-only', action='store_true', help='Install adapter and owner config without submitting a job')
    args = parser.parse_args()
    names = ['agent/runs_training.py', 'agent/runs_training_upload.py', 'agent/runs_train_example.py',
             'client/journal.py', 'client/upload_journal.py', 'client/replay.py']
    # Include media support when present, so the example remains reproducible.
    if (ROOT/'agent/runs_previews.py').exists():
        names.append('agent/runs_previews.py')
    files = {name: (ROOT/name).read_text() for name in names}
    revision = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:16]
    command = shlex.join(['/home/sach/.local/share/trackio-staging/venv/bin/python', '-c', REMOTE])
    result = subprocess.run(['ssh', '-F', str(ROOT/'scripts/slurm/alan-ssh.conf'), 'trackio-alan', command],
        input=json.dumps({'revision': revision, 'files': files, 'install_only':args.install_only}), text=True, capture_output=True, timeout=45, check=True)
    print(result.stdout.strip())


if __name__ == '__main__':
    main()
