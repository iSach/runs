#!/usr/bin/env python3
"""Create a private, synthetic-only staging dataset and credential once."""
import os
import secrets
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/staging'
SERVER = DATA / 'server'
SECRET = DATA / 'secrets'


def main():
    for path in (DATA, SERVER, SECRET):
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.chmod(0o700)
    token_file = SECRET / 'write-token'
    try:
        fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if stat.S_IMODE(token_file.stat().st_mode) & 0o077:
            raise RuntimeError('existing token file has unsafe permissions')
    else:
        with os.fdopen(fd, 'w') as token:
            token.write(secrets.token_urlsafe(48) + '\n')
    if (SERVER / 'synthetic-staging.db').exists():
        print('Existing synthetic staging dataset retained')
        return
    env = os.environ.copy()
    for key in ('TRACKIO_SPACE_ID', 'TRACKIO_SERVER_URL', 'TRACKIO_WRITE_TOKEN'):
        env.pop(key, None)
    env['TRACKIO_DIR'] = str(SERVER)
    producer = '''from trackio.sqlite_storage import SQLiteStorage as S
project='synthetic-staging'
for i in range(100):
 name=f'run-{i:03d}'
 S.bulk_log(project,name,[{'train/loss':1/(1+j/10),'val/loss':1/(1+j/15)} for j in range(40)],steps=list(range(40)),run_id=name,config={'seed':i,'dataset':'synthetic'})
for begin in range(40,100000,5000):
 steps=list(range(begin,min(begin+5000,100000)))
 S.bulk_log(project,'run-000',[{'train/loss':1/(1+j/10),'val/loss':1/(1+j/15)} for j in steps],steps=steps,run_id='run-000')
'''
    subprocess.run([sys.executable, '-c', producer], env=env, check=True, timeout=120)
    print('Created 100 synthetic runs, including a 100,000-point history')


if __name__ == '__main__':
    main()
