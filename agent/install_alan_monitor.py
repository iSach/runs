#!/usr/bin/env python3
"""Install the owner's one-minute Alan observer through the verified SSH route.

Uses Alan's existing staging Python and credential file. No secret is copied.
Other crontab entries are preserved, and the original crontab is backed up.
"""
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]

REMOTE_INSTALL = r'''
import fcntl,hashlib,json,os,pathlib,shlex,shutil,subprocess,sys,time
payload=json.load(sys.stdin)
os.umask(0o077)
home=pathlib.Path.home()
base=home/'.local/share/runs-agent'
base.mkdir(parents=True,exist_ok=True,mode=0o700)
os.chmod(base,0o700)
with (base/'install.lock').open('a') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX)
 token=home/'.local/share/trackio-staging/write-token'
 if token.stat().st_mode & 0o077 or token.stat().st_uid != os.getuid():
  raise RuntimeError('existing credential file must be owner-only')
 if not shutil.which('crontab') or not shutil.which('timeout'):
  raise RuntimeError('user scheduling tools are unavailable')
 for command in ('squeue','sacct'):
  if not shutil.which(command): raise RuntimeError('Slurm command unavailable: '+command)
 env=dict(os.environ,LC_ALL='C')
 def read_cron():
  result=subprocess.run(['crontab','-l'],capture_output=True,text=True,env=env,timeout=10)
  if result.returncode == 0: return result.stdout
  if result.returncode == 1 and 'no crontab' in result.stderr.lower(): return ''
  raise RuntimeError('could not read the current user crontab')
 original=read_cron()
 release=base/'releases'/payload['revision']
 release.mkdir(parents=True,exist_ok=True,mode=0o700)
 for name,source in payload['files'].items():
  if name not in ('runs_observer_service.py','runs_slurm_agent.py'): raise RuntimeError('unexpected source filename')
  path=release/name
  if path.exists() and path.read_text() != source: raise RuntimeError('release content changed unexpectedly')
  path.write_text(source); path.chmod(0o600)
 backup=base/('crontab.before-'+str(time.time_ns()))
 backup.write_text(original); backup.chmod(0o600)
 current=base/'current'
 previous=os.readlink(current) if current.is_symlink() else None
 if current.exists() and previous is None: raise RuntimeError('current release path is not a managed link')
 pending=base/('.current-'+str(time.time_ns()))
 pending.symlink_to(release)
 os.replace(pending,current)
 paths=list(dict.fromkeys([str(pathlib.Path(shutil.which(c)).parent) for c in ('squeue','sacct','sshare') if shutil.which(c)]+['/usr/bin','/bin']))
 command=[shutil.which('timeout'),'55',sys.executable,str(current/'runs_observer_service.py'),'--cluster','alan','--server','https://ingest.runs.isach.be','--token-file',str(token),'--state-dir',str(base/'state')]
 launcher=base/'run'
 launcher.write_text('#!/bin/sh\nset -eu\numask 077\nexport PATH='+shlex.quote(':'.join(paths))+'\nexec '+shlex.join(command)+'\n')
 launcher.chmod(0o700)
 marker='# runs-agent:alan'
 kept=[line for line in original.splitlines() if marker not in line]
 desired='\n'.join(kept+['* * * * * '+shlex.quote(str(launcher))+' >/dev/null 2>&1 '+marker])+'\n'
 if read_cron() != original: raise RuntimeError('crontab changed during installation; retry after inspection')
 result=subprocess.run(['crontab','-'],input=desired,text=True,capture_output=True,env=env,timeout=10)
 if result.returncode:
  if previous:
   pending.symlink_to(previous); os.replace(pending,current)
  else: current.unlink()
  raise RuntimeError('user scheduler rejected the installation')
 tick=subprocess.run([str(launcher)],capture_output=True,text=True,timeout=60)
 record={'release':str(release),'crontab_backup':str(backup),'other_entries':sum(bool(line.strip()) and not line.lstrip().startswith('#') for line in kept),'initial_tick_exit':tick.returncode}
 (base/'installation.json').write_text(json.dumps(record,indent=2))
 print(json.dumps(record))
'''


def main():
    files = {name:(ROOT/'agent'/name).read_text() for name in ('runs_observer_service.py','runs_slurm_agent.py')}
    revision = hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()[:16]
    command = shlex.join(['/home/sach/.local/share/trackio-staging/venv/bin/python','-c',REMOTE_INSTALL])
    result = subprocess.run(['ssh','-F',str(ROOT/'scripts/slurm/alan-ssh.conf'),'trackio-alan',command],
                            input=json.dumps({'revision':revision,'files':files}),text=True,capture_output=True,timeout=90,check=True)
    print(result.stdout.strip())


if __name__ == '__main__':
    main()
