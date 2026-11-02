#!/usr/bin/env python3
"""Restore a staging archive into disposable local services and verify it."""
import argparse
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import httpx
import yaml
from playwright.sync_api import sync_playwright

ROOT = Path('/home/sach/track')
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'
AUTH_IMAGE = 'authelia/authelia@sha256:bd97cff4fcbf715b5ff1f9ae286afbe6033afce385302520b0368122d43a6f54'
REDIS_IMAGE = 'redis@sha256:489a769e0a54dc245896132a15c72d2bc7296719954da99398f43a3877e5f8eb'


def free_ports(count):
    sockets = [socket.socket() for _ in range(count)]
    try:
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        return [sock.getsockname()[1] for sock in sockets]
    finally:
        for sock in sockets:
            sock.close()


def wait_port(port, processes):
    for _ in range(150):
        if any(proc.poll() is not None for proc in processes):
            raise RuntimeError('a restored service exited during startup')
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=.2):
                return
        except OSError:
            time.sleep(.1)
    raise RuntimeError('restored service startup timed out')


def tree_sha(directory):
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob('*') if p.is_file()):
        digest.update(path.relative_to(directory).as_posix().encode() + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='trackio-full-restore-') as tmp:
        directory = Path(tmp)
        with tarfile.open(args.archive, 'r:gz') as archive:
            for member in archive.getmembers():
                path = Path(member.name)
                if path.is_absolute() or '..' in path.parts or not (member.isfile() or member.isdir()):
                    raise RuntimeError('archive has an unsafe or unsupported member')
            archive.extractall(directory)
        data = directory / 'staging'
        auth_dir = data / 'authelia'
        redis_dir = data / 'redis'
        port_trackio, port_auth, port_redis, port_web = free_ports(4)
        config_file = auth_dir / 'configuration.yml'
        config = yaml.safe_load(config_file.read_text())
        config['server']['address'] = f'tcp://127.0.0.1:{port_auth}/'
        config['session']['redis'].update(host='127.0.0.1', port=port_redis)
        cookie = config['session']['cookies'][0]
        cookie['authelia_url'] = f'https://auth.runs.isach.be:{port_web}'
        cookie['default_redirection_url'] = f'https://runs.isach.be:{port_web}'
        config_file.write_text(yaml.safe_dump(config, sort_keys=False))
        config_file.chmod(0o600)
        password = dict(line.split(': ', 1) for line in (data / 'secrets/browser-bootstrap').read_text().splitlines())['Password']
        env = os.environ.copy()
        env.update(TRACKIO_DIR=str(data / 'server'), TRACKIO_TOKEN_FILE=str(data / 'secrets/write-token'), TRACKIO_PORT=str(port_trackio), XDG_DATA_HOME=str(directory / 'xdg-data'), XDG_CONFIG_HOME=str(directory / 'xdg-config'))
        frontend = directory / 'deployment/frontend/trackio-0.44.0/dist'
        if not (frontend / 'index.html').is_file():
            raise RuntimeError('backup does not contain the adjusted dashboard build')
        manifest = json.loads((data / 'deployment-manifest.json').read_text())
        if tree_sha(frontend) != manifest['frontend_tree_sha256']:
            raise RuntimeError('restored frontend does not match the deployment manifest')
        env['TRACKIO_FRONTEND_DIR'] = str(frontend)
        names = ['trackio-restore-redis-' + secrets.token_hex(5), 'trackio-restore-auth-' + secrets.token_hex(5)]
        processes = []
        def start(command):
            process = subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            processes.append(process)
            return process
        try:
            start(['sudo', '-n', 'docker', 'run', '--rm', '--name', names[0], '--user', f'{os.getuid()}:{os.getgid()}', '--network', 'host', '-v', f'{redis_dir}:/data', REDIS_IMAGE, 'redis-server', '--bind', '127.0.0.1', '--port', str(port_redis), '--appendonly', 'yes', '--save', ''])
            wait_port(port_redis, processes)
            start(['sudo', '-n', 'docker', 'run', '--rm', '--name', names[1], '--user', f'{os.getuid()}:{os.getgid()}', '--network', 'host', '-v', f'{auth_dir}:/config', AUTH_IMAGE, 'authelia', '--config', '/config/configuration.yml'])
            start([sys.executable, str(directory / 'deployment/server/launch.py')])
            wait_port(port_auth, processes)
            wait_port(port_trackio, processes)
            caddy = directory / 'Caddyfile'
            caddy.write_text(f'''{{
  admin off
  auto_https disable_redirects
  skip_install_trust
}}
https://auth.runs.isach.be:{port_web} {{
  bind 127.0.0.1
  tls internal
  reverse_proxy 127.0.0.1:{port_auth}
}}
https://runs.isach.be:{port_web} {{
  bind 127.0.0.1
  tls internal
  route {{
    forward_auth 127.0.0.1:{port_auth} {{
      uri /api/authz/forward-auth
    }}
    reverse_proxy 127.0.0.1:{port_trackio} {{
      header_up -Cookie
      header_up -X-Trackio-Write-Token
    }}
  }}
}}
''')
            start(['caddy', 'run', '--config', str(caddy), '--adapter', 'caddyfile'])
            wait_port(port_web, processes)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=str(CHROME), headless=True, args=['--no-sandbox', '--no-proxy-server', '--host-resolver-rules=MAP runs.isach.be 127.0.0.1, MAP auth.runs.isach.be 127.0.0.1'])
                page = browser.new_page(ignore_https_errors=True)
                page.goto(f'https://runs.isach.be:{port_web}/?project=slurm-smoke', wait_until='domcontentloaded', timeout=30000)
                page.get_by_placeholder('Username *').fill('sach')
                page.get_by_placeholder('Password *').fill(password)
                page.locator('button[type=submit]').click(timeout=10000)
                page.get_by_text('Metrics', exact=True).first.wait_for(timeout=30000)
                result = page.evaluate('''async ({mediaDir}) => {
                  async function api(name, args) {
                    const response = await fetch('/api/' + name, {method: 'POST', headers: {'content-type':'application/json'}, body: JSON.stringify({args, kwargs:{}})});
                    if (!response.ok) throw new Error('API request failed: ' + name);
                    return (await response.json()).data;
                  }
                  const configs = await api('get_run_configs', ['slurm-smoke']);
                  const points = await api('get_metric_values', ['slurm-smoke', 'flatiron-7392281', 'preview']);
                  const losses = await api('get_metric_values', ['slurm-smoke', 'flatiron-7392281', 'loss']);
                  const image = await fetch('/file?path=' + encodeURIComponent(mediaDir + '/' + points[0].value.file_path));
                  return {hasConfig: Object.values(configs).some(c => c.slurm_job_id === '7392281'), count: losses.length, imageStatus: image.status, imageType: image.headers.get('content-type')};
                }''', {'mediaDir': str(data / 'server/media')})
                if not result['hasConfig'] or result['count'] != 5 or result['imageStatus'] != 200 or result['imageType'] != 'image/png':
                    raise RuntimeError('restored data, configuration, or media failed verification')
                browser.close()
            print(f'PASS: restored authentication, Flatiron run, configuration, five metrics and image from archive in {time.monotonic()-started:.1f}s')
        finally:
            for name in reversed(names):
                subprocess.run(['sudo', '-n', 'docker', 'stop', '-t', '2', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
            for process in reversed(processes):
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == '__main__':
    main()
