#!/usr/bin/env python3
"""Install the approved private demo route, restoring the proxy on failure."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone

ROOT = Path('/home/sach/track')
TARGET = Path('/etc/caddy/Caddyfile')
BEGIN = '# BEGIN TRACKIO SYNTHETIC STAGING'
END = '# END TRACKIO SYNTHETIC STAGING'


def main():
    if os.geteuid() != 0:
        raise SystemExit('Run as root using the approved deployment command')
    current = TARGET.read_bytes()
    text = current.decode('utf-8')
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        raise RuntimeError('Expected staging route markers are missing or ambiguous')
    before, tail = text.split(BEGIN, 1)
    block, after = tail.split(END, 1)
    expected = (ROOT / 'auth/Caddyfile.staging').read_text().strip()
    if block.strip() != expected:
        raise RuntimeError('The active staging block differs from its reviewed template; no changes made')
    needle = '\t\t@read_api {'
    if block.count(needle) != 1:
        raise RuntimeError('The preview insertion point is ambiguous')
    fragment = (ROOT / 'docs/runs-ui/Caddy-preview.fragment').read_text()
    insertion = '\n'.join('\t\t' + line for line in fragment.splitlines()) + '\n'
    candidate = (before + BEGIN + block.replace(needle, insertion + needle, 1) + END + after).encode()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = TARGET.with_name('Caddyfile.before-runs-preview-' + stamp)
    if backup.exists():
        raise RuntimeError('The selected backup path already exists')
    fd, filename = tempfile.mkstemp(prefix='.runs-preview-', dir=TARGET.parent)
    temp = Path(filename)
    installed = False
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(candidate)
            stream.flush()
            os.fsync(stream.fileno())
        shutil.copystat(TARGET, temp)
        os.chown(temp, TARGET.stat().st_uid, TARGET.stat().st_gid)
        subprocess.run(['caddy', 'validate', '--config', str(temp), '--adapter', 'caddyfile'], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        if hashlib.sha256(TARGET.read_bytes()).digest() != hashlib.sha256(current).digest():
            raise RuntimeError('The proxy configuration changed during preparation')
        shutil.copy2(TARGET, backup)
        os.replace(temp, TARGET)
        installed = True
        subprocess.run(['systemctl', 'reload', 'caddy'], check=True, timeout=30)
        subprocess.run(['runuser', '-u', 'caddy', '--', 'test', '-r', str(ROOT / 'runs-ui/index.html')], check=True, timeout=10)
        check = subprocess.run(['runuser', '-u', 'sach', '--', str(ROOT / '.venv/bin/python'), str(ROOT / 'tests/runs_preview_public.py')], capture_output=True, text=True, timeout=90)
        if check.returncode:
            raise RuntimeError('Public privacy, preview file access, or existing-site verification failed')
        print(check.stdout.strip())
        print(f'Preview installed; previous proxy configuration saved to {backup}')
    except Exception:
        if installed:
            shutil.copy2(backup, TARGET)
            subprocess.run(['systemctl', 'reload', 'caddy'], check=True, timeout=30)
            print('Restored the previous proxy configuration after the check failed')
        raise
    finally:
        temp.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
