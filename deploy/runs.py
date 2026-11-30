#!/usr/bin/env python3
"""Start and manage a Runs server: Trackio with the Runs interface, browser
sign-in, and the upload token check.

    runs.py serve              start all three services (the container's command)
    runs.py add-admin NAME     create an admin account (asks for a password)
    runs.py write-token        print the upload token for training jobs

Settings come from the environment:

    RUNS_DOMAIN     host name of the site, for example runs.example.org (required)
    RUNS_ORIGIN     full site address; default https://RUNS_DOMAIN
    RUNS_DATA_DIR   where projects, accounts and the token are kept; default /data
    RUNS_BIND       address the services listen on; default 0.0.0.0
    RUNS_SMTP_*     optional email settings for invitations (see .env.example)
"""
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get('RUNS_DATA_DIR', '/data'))
TOKEN = DATA / 'secrets' / 'write-token'
AUTH_DB = DATA / 'auth' / 'auth.sqlite3'
PORTS = {'trackio': 17860, 'machine': 19092, 'auth': 19093}


def origin():
    if os.environ.get('RUNS_ORIGIN'):
        return os.environ['RUNS_ORIGIN'].rstrip('/')
    domain = os.environ.get('RUNS_DOMAIN', '').strip()
    if not domain:
        sys.exit('Set RUNS_DOMAIN (for example in .env) to the host name of your site.')
    return f'https://{domain}'


def prepare():
    os.umask(0o077)
    for name in ('trackio', 'auth', 'secrets'):
        (DATA / name).mkdir(parents=True, exist_ok=True, mode=0o700)
    if not TOKEN.exists() or not TOKEN.read_text().strip():
        TOKEN.write_text(secrets.token_urlsafe(32) + '\n')
    TOKEN.chmod(0o600)


def serve():
    site = origin()
    prepare()
    bind = os.environ.get('RUNS_BIND', '0.0.0.0')
    py = sys.executable
    trackio_env = dict(os.environ, TRACKIO_DIR=str(DATA / 'trackio'), TRACKIO_TOKEN_FILE=str(TOKEN),
                       TRACKIO_HOST=bind, TRACKIO_PORT=str(PORTS['trackio']),
                       TRACKIO_FRONTEND_DIR=str(ROOT / 'runs-ui'))
    commands = [
        ([py, str(ROOT / 'server/launch.py')], trackio_env),
        ([py, str(ROOT / 'auth/runs_auth.py'), 'serve', '--db', str(AUTH_DB), '--origin', site,
          '--host', bind, '--port', str(PORTS['auth'])], None),
        ([py, str(ROOT / 'auth/machine_auth.py'), '--token-file', str(TOKEN),
          '--host', bind, '--port', str(PORTS['machine'])], None),
    ]
    children = [subprocess.Popen(cmd, cwd=ROOT, env=env) for cmd, env in commands]
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True
        for child in children:
            if child.poll() is None:
                child.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f'Runs is starting for {site}', flush=True)
    # If one service stops, stop the others, so the container restarts as a whole.
    while all(child.poll() is None for child in children) and not stopping:
        time.sleep(1)
    stop()
    for child in children:
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
    return 0 if stopping else 1


def main(argv):
    command = argv[0] if argv else 'serve'
    if command == 'serve':
        return serve()
    if command == 'write-token':
        prepare()
        print(TOKEN.read_text().strip())
        return 0
    if command == 'add-admin' and len(argv) >= 2:
        prepare()
        return subprocess.call([sys.executable, str(ROOT / 'auth/runs_auth.py'), 'add-admin', '--db', str(AUTH_DB), *argv[1:]])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
