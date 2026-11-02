#!/usr/bin/env python3
"""Provision staging authentication secrets without printing credentials."""
import os
import secrets
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/staging'
AUTH = DATA / 'authelia'
SECRETS = DATA / 'secrets'
REDIS = DATA / 'redis'


def write_new(path, content):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(content)


def main():
    for path in (DATA, AUTH, SECRETS, REDIS):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.chmod(0o700)
    paths = [AUTH / 'configuration.yml', AUTH / 'users.yml', SECRETS / 'browser-bootstrap']
    existing = [p.exists() for p in paths]
    if all(existing):
        print('Existing staging authentication configuration retained')
        return
    if any(existing):
        raise RuntimeError('partial staging authentication configuration exists; inspect it before continuing')
    output = subprocess.check_output(['sudo', '-n', 'docker', 'run', '--rm', '--network', 'none', 'authelia/authelia@sha256:bd97cff4fcbf715b5ff1f9ae286afbe6033afce385302520b0368122d43a6f54', 'authelia', 'crypto', 'hash', 'generate', 'argon2', '--random', '--random.length', '40'], text=True)
    values = dict(line.split(': ', 1) for line in output.splitlines() if ': ' in line)
    if not values.get('Random Password') or not values.get('Digest', '').startswith('$argon2id$'):
        raise RuntimeError('could not generate the staging account')
    config = yaml.safe_load((ROOT / 'auth/configuration.test.yml').read_text())
    config['server']['address'] = 'tcp://0.0.0.0:9091/'
    config['identity_validation']['reset_password']['jwt_secret'] = secrets.token_urlsafe(48)
    config['session']['secret'] = secrets.token_urlsafe(48)
    config['storage']['encryption_key'] = secrets.token_urlsafe(48)
    users = {'users': {'sach': {'displayname': 'Sacha', 'password': values['Digest'], 'email': 'owner@localhost.invalid', 'groups': []}}}
    write_new(paths[1], yaml.safe_dump(users, sort_keys=False))
    write_new(paths[0], yaml.safe_dump(config, sort_keys=False))
    write_new(paths[2], 'Username: sach\nPassword: ' + values['Random Password'] + '\n')
    print('Created a staging-only account; bootstrap credentials are in the restricted staging secrets directory')


if __name__ == '__main__':
    main()
