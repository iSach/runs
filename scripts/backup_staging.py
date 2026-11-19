#!/usr/bin/env python3
"""Make a private stop-and-copy backup of synthetic staging and its login state."""
import os
import re
import subprocess
import tarfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path('/home/sach/track')
SOURCE = ROOT / 'data/staging'
BACKUPS = ROOT / 'data/staging-backups'
COMPOSE = ROOT / 'auth/compose.staging.yml'


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True, timeout=60, stdout=subprocess.DEVNULL)


def include_source(info):
    if any(part in ('node_modules', '__pycache__') for part in Path(info.name).parts):
        return None
    return info


def main():
    os.umask(0o077)
    BACKUPS.mkdir(parents=True, exist_ok=True, mode=0o700)
    BACKUPS.chmod(0o700)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = BACKUPS / f'staging-{stamp}.tar.gz'
    partial = BACKUPS / f'.staging-{stamp}.partial'
    if backup.exists():
        raise RuntimeError('backup destination already exists')
    if subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'trackio-staging.service']).returncode:
        raise RuntimeError('staging dashboard is not running; refusing to alter its state')
    running = subprocess.check_output(['sudo', '-n', 'docker', 'compose', '-f', str(COMPOSE), 'ps', '--status', 'running', '--services'], cwd=ROOT, text=True, timeout=30).splitlines()
    if not {'authelia', 'redis'}.issubset(running):
        raise RuntimeError('staging authentication is not fully running; refusing to alter its state')
    signin_active = not subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'runs-auth-staging.service']).returncode
    stopped_auth = False
    stopped_tracker = False
    stopped_signin = False
    try:
        if signin_active:
            stopped_signin = True
            run('systemctl', '--user', 'stop', 'runs-auth-staging.service')
        stopped_auth = True
        run('sudo', '-n', 'docker', 'compose', '-f', str(COMPOSE), 'stop', 'authelia', 'redis')
        stopped_tracker = True
        run('systemctl', '--user', 'stop', 'trackio-staging.service')
        with tarfile.open(partial, 'x:gz') as archive:
            archive.add(SOURCE, arcname='staging', recursive=True)
            for relative in ('auth', 'server', 'client', 'scripts', 'tests', 'docs', 'frontend', 'requirements-evaluation.txt', 'README.md'):
                archive.add(ROOT / relative, arcname='deployment/' + relative, recursive=True, filter=include_source)
        partial.chmod(0o600)
        os.replace(partial, backup)
    finally:
        # Always bring both services back, even if backup creation failed.
        try:
            if stopped_tracker:
                run('systemctl', '--user', 'start', 'trackio-staging.service')
        finally:
            try:
                if stopped_auth:
                    run('sudo', '-n', 'docker', 'compose', '-f', str(COMPOSE), 'start', 'redis', 'authelia')
            finally:
                if stopped_signin:
                    run('systemctl', '--user', 'start', 'runs-auth-staging.service')
    # Keep seven newest copies plus one older copy per week for four weeks.
    pattern = re.compile(r'^staging-(\d{8})T\d{6}Z\.tar\.gz$')
    archives = sorted((p for p in BACKUPS.iterdir() if p.is_file() and not p.is_symlink() and pattern.fullmatch(p.name)), reverse=True)
    keep = set(archives[:7])
    weeks = set()
    for path in archives[7:]:
        date = datetime.strptime(pattern.fullmatch(path.name).group(1), '%Y%m%d').date()
        week = date.isocalendar()[:2]
        if week not in weeks and len(weeks) < 4:
            weeks.add(week)
            keep.add(path)
    for path in archives:
        if path not in keep:
            path.unlink()
    print(f'Created private staging backup: {backup}')


if __name__ == '__main__':
    main()
