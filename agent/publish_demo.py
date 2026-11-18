#!/usr/bin/env python3
"""Install or update the public demo site (auth/Caddyfile.demo) in /etc/caddy/Caddyfile.

Run as root: sudo /home/sach/track/.venv/bin/python /home/sach/track/agent/publish_demo.py
The block is kept between markers, so rerunning replaces it. The candidate is
validated before it is installed; the previous file is backed up, and restored
if the reload or the public checks fail.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone

ROOT = Path('/home/sach/track')
TARGET = Path('/etc/caddy/Caddyfile')
BEGIN, END = '# BEGIN RUNS PUBLIC DEMO', '# END RUNS PUBLIC DEMO'


def main():
    if os.geteuid() != 0:
        raise SystemExit('Run as root')
    text = TARGET.read_text()
    block = f"{BEGIN}\n{(ROOT / 'auth/Caddyfile.demo').read_text().strip()}\n{END}\n"
    if text.count(BEGIN) != text.count(END) or text.count(BEGIN) > 1:
        raise RuntimeError('Demo markers are unbalanced; no changes made')
    if BEGIN in text:
        before, rest = text.split(BEGIN, 1)
        candidate = before + block + rest.split(END, 1)[1].lstrip('\n')
    else:
        candidate = text.rstrip('\n') + '\n\n' + block
    if candidate == text:
        print('Demo block already up to date')
        return
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = TARGET.with_name(f'Caddyfile.before-runs-demo-{stamp}')
    fd, name = tempfile.mkstemp(prefix='.runs-demo-', dir=TARGET.parent)
    temp, installed = Path(name), False
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(candidate)
        shutil.copystat(TARGET, temp)
        os.chown(temp, TARGET.stat().st_uid, TARGET.stat().st_gid)
        subprocess.run(['caddy', 'validate', '--config', str(temp), '--adapter', 'caddyfile'], check=True, capture_output=True, timeout=30)
        shutil.copy2(TARGET, backup)
        os.replace(temp, TARGET)
        installed = True
        subprocess.run(['systemctl', 'reload', 'caddy'], check=True, timeout=30)
        check = subprocess.run(['runuser', '-u', 'sach', '--', str(ROOT / '.venv/bin/python'), str(ROOT / 'tests/runs_demo_public.py')], capture_output=True, text=True, timeout=180)
        if check.returncode:
            raise RuntimeError('Public demo checks failed:\n' + check.stdout + check.stderr)
        print(check.stdout.strip())
        print(f'Demo installed; previous configuration saved to {backup}')
    except Exception:
        if installed:
            shutil.copy2(backup, TARGET)
            subprocess.run(['systemctl', 'reload', 'caddy'], check=True, timeout=30)
            print('Restored the previous proxy configuration')
        raise
    finally:
        temp.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
