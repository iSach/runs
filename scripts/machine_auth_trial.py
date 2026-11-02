#!/usr/bin/env python3
"""Exercise Caddy, the machine checker, and Trackio on disposable loopback ports."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_http(url, processes):
    for _ in range(150):
        if any(p.poll() is not None for p in processes):
            raise RuntimeError('a trial service exited unexpectedly')
        try:
            return httpx.get(url, timeout=.5)
        except httpx.HTTPError:
            time.sleep(.1)
    raise RuntimeError('trial service did not start')


def main():
    with tempfile.TemporaryDirectory(prefix='trackio-auth-trial-') as temp:
        base = Path(temp)
        token = 'temporary-machine-trial-token'
        token_file = base / 'token'
        token_file.write_text(token)
        token_file.chmod(0o600)
        trackio_port, auth_port, proxy_port = port(), port(), port()
        env = os.environ.copy()
        for key in ('TRACKIO_SPACE_ID', 'TRACKIO_SERVER_URL', 'TRACKIO_DIR'):
            env.pop(key, None)
        env.update(TRACKIO_DIR=str(base / 'server'), TRACKIO_WRITE_TOKEN=token, XDG_DATA_HOME=str(base / 'xdg'), XDG_CONFIG_HOME=str(base / 'xdg'))
        launcher = "import sys,trackio; trackio.show(host='127.0.0.1',server_port=int(sys.argv[1]),open_browser=False,share=False,block_thread=True,mcp_server=False)"
        caddyfile = base / 'Caddyfile'
        caddyfile.write_text(f'''{{
    admin off
    auto_https off
}}
http://127.0.0.1:{proxy_port} {{
    forward_auth 127.0.0.1:{auth_port} {{
        uri /verify
    }}
    reverse_proxy 127.0.0.1:{trackio_port}
}}
''')
        processes = []
        def start(cmd):
            proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            processes.append(proc)
            return proc
        try:
            start([sys.executable, '-c', launcher, str(trackio_port)])
            start([sys.executable, str(ROOT / 'auth/machine_auth.py'), '--token-file', str(token_file), '--port', str(auth_port)])
            wait_http(f'http://127.0.0.1:{trackio_port}/version', processes)
            start(['caddy', 'run', '--config', str(caddyfile), '--adapter', 'caddyfile'])
            base_url = f'http://127.0.0.1:{proxy_port}'
            anonymous = wait_http(base_url + '/version', processes)
            assert anonymous.status_code == 403, f'anonymous request returned {anonymous.status_code}'
            wrong = httpx.get(base_url + '/version', headers={'X-Trackio-Write-Token': 'wrong'}, timeout=5)
            assert wrong.status_code == 403, f'wrong token returned {wrong.status_code}'
            valid = httpx.get(base_url + '/version', headers={'X-Trackio-Write-Token': token}, timeout=5)
            assert valid.status_code == 200, f'valid token returned {valid.status_code}'
            client_env = env.copy()
            client_env.update(TRACKIO_DIR=str(base / 'client'), TRACKIO_SERVER_URL=base_url)
            producer = "from PIL import Image; import trackio; trackio.init(project='auth-trial',name='smoke',auto_log_cpu=False,auto_log_gpu=False); trackio.log({'loss':0.1,'preview':trackio.Image(Image.new('RGB',(8,8),'red'))},step=0); trackio.finish()"
            result = subprocess.run([sys.executable, '-c', producer], env=client_env, capture_output=True, text=True, timeout=90)
            if result.returncode:
                raise RuntimeError(f'SDK failed: {result.stderr[-1000:]}')
            response = httpx.post(base_url + '/api/get_all_projects', headers={'X-Trackio-Write-Token': token}, json={'args': [], 'kwargs': {}}, timeout=10)
            response.raise_for_status()
            assert 'auth-trial' in response.json()['data'], 'SDK run did not reach server'
            metric = httpx.post(base_url + '/api/get_metric_values', headers={'X-Trackio-Write-Token': token}, json={'args': ['auth-trial', 'smoke', 'preview'], 'kwargs': {}}, timeout=10)
            metric.raise_for_status()
            assert metric.json().get('data'), 'SDK image metric did not reach server'
            media = base / 'server' / 'media' / metric.json()['data'][0]['value']['file_path']
            file_args = {'params': {'path': str(media)}, 'timeout': 5}
            assert httpx.get(base_url + '/file', **file_args).status_code == 403, 'anonymous media request was not blocked'
            image = httpx.get(base_url + '/file', headers={'X-Trackio-Write-Token': token}, **file_args)
            assert image.status_code == 200 and image.content.startswith(b'\x89PNG\r\n\x1a\n'), f'uploaded image could not be fetched (HTTP {image.status_code}); media files: {[str(p.relative_to(base)) for p in (base / "server").rglob("*.png")]}'
            processes[1].terminate()
            processes[1].wait(timeout=5)
            failed_closed = httpx.get(base_url + '/version', headers={'X-Trackio-Write-Token': token}, timeout=5)
            assert failed_closed.status_code >= 500, f'checker outage unexpectedly returned {failed_closed.status_code}'
            print('PASS: Caddy rejected missing/wrong tokens, accepted a real SDK run with an image, and failed closed when the checker stopped')
        finally:
            for proc in reversed(processes):
                if proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


if __name__ == '__main__':
    main()
