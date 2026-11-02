#!/usr/bin/env python3
"""Install validated staging routes in Caddy, reverting on failed checks."""
import hashlib
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path('/home/sach/track')
TARGET = Path('/etc/caddy/Caddyfile')
BEGIN = '# BEGIN TRACKIO SYNTHETIC STAGING'
END = '# END TRACKIO SYNTHETIC STAGING'


def status(url, headers=None):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, response_headers, newurl):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with opener.open(request, timeout=5) as response:
            return response.status, response.read(4096)
    except urllib.error.HTTPError as error:
        return error.code, error.read(4096)


def main():
    if os.geteuid() != 0:
        raise SystemExit('This operation must be run with sudo')
    current = TARGET.read_bytes()
    if BEGIN.encode() in current or END.encode() in current:
        raise SystemExit('Staging markers already exist; inspect the existing configuration')
    before, _ = status('https://isach.be/')
    if before >= 500:
        raise SystemExit('The existing website is not healthy enough to establish a baseline')
    addition = (ROOT / 'auth/Caddyfile.staging').read_bytes()
    candidate = current.rstrip() + b'\n\n' + BEGIN.encode() + b'\n' + addition + b'\n' + END.encode() + b'\n'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = TARGET.with_name('Caddyfile.before-trackio-' + stamp)
    fd, filename = tempfile.mkstemp(prefix='.trackio-', dir=TARGET.parent)
    temp = Path(filename)
    installed = False
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(candidate)
        shutil.copystat(TARGET, temp)
        os.chown(temp, TARGET.stat().st_uid, TARGET.stat().st_gid)
        subprocess.run(['caddy', 'validate', '--config', str(temp), '--adapter', 'caddyfile'], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        if hashlib.sha256(TARGET.read_bytes()).digest() != hashlib.sha256(current).digest():
            raise RuntimeError('Existing Caddy configuration changed during preparation')
        shutil.copy2(TARGET, backup)
        os.replace(temp, TARGET)
        installed = True
        subprocess.run(['systemctl', 'reload', 'caddy'], check=True, timeout=30)
        for _ in range(24):
            try:
                browser, body = status('https://runs.isach.be/')
                machine, machine_body = status('https://ingest.runs.isach.be/version', {'X-Trackio-Write-Token': 'incorrect-staging-probe'})
                if browser in (301, 302, 303, 401, 403) and machine == 403 and b'synthetic-staging' not in body + machine_body:
                    break
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(2)
        else:
            raise RuntimeError('Public privacy or certificate checks did not pass')
        after, _ = status('https://isach.be/')
        if after >= 500:
            raise RuntimeError('Existing website failed after the reload')
        print(f'PASS: staging routes installed; anonymous browser HTTP {browser}, wrong machine token HTTP {machine}, existing site HTTP {after}; backup {backup}')
    except Exception:
        if installed:
            shutil.copy2(backup, TARGET)
            subprocess.run(['systemctl', 'reload', 'caddy'], check=True, timeout=30)
            print('Restored previous Caddy configuration after a failed check')
        raise
    finally:
        temp.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
