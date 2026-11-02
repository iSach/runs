#!/usr/bin/env python3
"""Exercise an isolated Authelia+Caddy browser login using test-only accounts."""
import os
import re
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import httpx
import yaml
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'
IMAGE = 'authelia/authelia:4.39.28'


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def main():
    with tempfile.TemporaryDirectory(prefix='passkey-browser-trial-') as tmp:
        directory = Path(tmp)
        auth_port, proxy_port, redis_port = free_port(), free_port(), free_port()
        config = yaml.safe_load((ROOT / 'auth/configuration.test.yml').read_text())
        config['server']['address'] = f'tcp://127.0.0.1:{auth_port}/'
        cookie = config['session']['cookies'][0]
        cookie['authelia_url'] = f'https://auth.runs.isach.be:{proxy_port}'
        cookie['default_redirection_url'] = f'https://runs.isach.be:{proxy_port}'
        config['session']['redis']['host'] = '127.0.0.1'
        config['session']['redis']['port'] = redis_port
        (directory / 'configuration.yml').write_text(yaml.safe_dump(config))
        digest = subprocess.check_output(['sudo', '-n', 'docker', 'run', '--rm', '--network', 'none', IMAGE, 'authelia', 'crypto', 'hash', 'generate', 'argon2', '--password', 'temporary-test-password', '--no-confirm'], text=True).strip().split('Digest: ', 1)[1]
        (directory / 'users.yml').write_text(yaml.safe_dump({'users': {'sach': {'displayname': 'Fixture User', 'password': digest, 'email': 'fixture@example.invalid', 'groups': []}}}))
        caddyfile = directory / 'Caddyfile'
        caddyfile.write_text(f'''{{
  admin off
  auto_https disable_redirects
  skip_install_trust
}}
https://auth.runs.isach.be:{proxy_port} {{
  bind 127.0.0.1
  tls internal
  reverse_proxy 127.0.0.1:{auth_port}
}}
https://runs.isach.be:{proxy_port} {{
  bind 127.0.0.1
  tls internal
  route {{
    forward_auth 127.0.0.1:{auth_port} {{
      uri /api/authz/forward-auth
    }}
    respond "synthetic protected page" 200
  }}
}}
''')
        name = 'trackio-passkey-trial-' + secrets.token_hex(6)
        redis_name = 'trackio-redis-trial-' + secrets.token_hex(6)
        redis_dir = directory / 'redis'
        redis_dir.mkdir()
        redis = subprocess.Popen(['sudo', '-n', 'docker', 'run', '--rm', '--name', redis_name, '--user', f'{os.getuid()}:{os.getgid()}', '--network', 'host', '-v', f'{redis_dir}:/data', 'redis:8.2.11-alpine', 'redis-server', '--bind', '127.0.0.1', '--port', str(redis_port), '--appendonly', 'yes', '--save', ''], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if redis.poll() is not None:
                raise RuntimeError('Redis exited during startup')
            try:
                with socket.create_connection(('127.0.0.1', redis_port), timeout=.2):
                    break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError('Redis startup timed out')
        command = ['sudo', '-n', 'docker', 'run', '--rm', '--name', name, '--user', f'{os.getuid()}:{os.getgid()}', '--network', 'host', '-v', f'{directory}:/config', IMAGE, 'authelia', '--config', '/config/configuration.yml']
        authelia = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        caddy = None
        try:
            for _ in range(150):
                if authelia.poll() is not None:
                    raise RuntimeError('Authelia exited during startup')
                try:
                    httpx.get(f'http://127.0.0.1:{auth_port}/', timeout=.5)
                    break
                except httpx.HTTPError:
                    time.sleep(.1)
            else:
                raise RuntimeError('Authelia startup timed out')
            env = os.environ.copy()
            env.update(XDG_DATA_HOME=str(directory / 'xdg-data'), XDG_CONFIG_HOME=str(directory / 'xdg-config'))
            log = (directory / 'caddy.log').open('w+')
            caddy = subprocess.Popen(['caddy', 'run', '--config', str(caddyfile), '--adapter', 'caddyfile'], env=env, stdout=subprocess.DEVNULL, stderr=log)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=str(CHROME), headless=True, args=['--no-sandbox', '--no-proxy-server', '--host-resolver-rules=MAP runs.isach.be 127.0.0.1, MAP auth.runs.isach.be 127.0.0.1'])
                page = browser.new_page(ignore_https_errors=True)
                cdp = page.context.new_cdp_session(page)
                cdp.send('WebAuthn.enable')
                cdp.send('WebAuthn.addVirtualAuthenticator', {'options': {'protocol': 'ctap2', 'transport': 'internal', 'hasResidentKey': True, 'hasUserVerification': True, 'isUserVerified': True, 'automaticPresenceSimulation': True}})
                target = f'https://runs.isach.be:{proxy_port}/'
                for _ in range(20):
                    if caddy.poll() is not None:
                        raise RuntimeError('Caddy exited during startup')
                    try:
                        page.goto(target, wait_until='domcontentloaded', timeout=2000)
                        break
                    except Exception as exc:
                        last_error = str(exc).splitlines()[0]
                        time.sleep(.1)
                else:
                    log.flush()
                    raise RuntimeError(f'Caddy startup timed out: {last_error}; log: {(directory / "caddy.log").read_text()[-1800:]}')
                page.wait_for_timeout(2000)
                print('Login page:', page.url.split('?')[0])
                print('Visible labels:', page.locator('body').inner_text()[:1000])
                print('Input placeholders:', page.locator('input').evaluate_all('(els) => els.map(e => ({placeholder: e.placeholder, type: e.type}))'))
                page.get_by_placeholder('Username *').fill('sach')
                page.get_by_placeholder('Password *').fill('temporary-test-password')
                page.locator('button[type=submit]').click(timeout=5000)
                page.wait_for_timeout(2500)
                print('After sign-in:', page.url.split('?')[0])
                print('Post-login text:', page.locator('body').inner_text()[:1000])
                page.goto(f'https://auth.runs.isach.be:{proxy_port}/', wait_until='domcontentloaded')
                page.wait_for_timeout(2000)
                print('Account portal:', page.locator('body').inner_text()[:1200])
                page.get_by_role('button', name=re.compile('methods', re.I)).click(timeout=5000)
                print('Available methods:', page.locator('body').inner_text()[:1200])
                page.get_by_text(re.compile('Security Key - WebAuthn', re.I)).click(timeout=5000)
                page.get_by_role('button', name=re.compile('register device', re.I)).click(timeout=5000)
                page.wait_for_timeout(1000)
                print('Enrollment prompt:', page.locator('body').inner_text()[:1200])
                print('Notification created:', (directory / 'notifications.txt').exists())
                print('Enrollment buttons:', page.locator('button').evaluate_all('(els) => els.map(e => ({text:e.innerText, label:e.getAttribute("aria-label")}))'))
                page.get_by_role('button', name=re.compile('add', re.I)).nth(1).click(timeout=5000)
                page.wait_for_timeout(1000)
                print('Enrollment dialog:', page.locator('body').inner_text()[:1600])
                notification = (directory / 'notifications.txt').read_text()
                code = re.search(r'-{20,}\s+([A-Z0-9]{8})\s+-{20,}', notification)
                if not code:
                    raise RuntimeError('unable to identify the temporary verification code')
                print('Dialog inputs:', page.locator('input').evaluate_all('(els) => els.map(e => ({placeholder:e.placeholder, name:e.name, type:e.type}))'))
                page.locator('input').last.fill(code.group(1))
                page.get_by_role('button', name=re.compile('verify', re.I)).click(timeout=5000)
                page.wait_for_timeout(4000)
                print('Post-verification dialog:', page.locator('body').inner_text()[:1600])
                print('After verification buttons:', page.locator('button').evaluate_all('(els) => els.map(e => ({text:e.innerText, label:e.getAttribute("aria-label")}))'))
                page.get_by_label('Description', exact=True).fill('Test passkey')
                page.get_by_role('button', name=re.compile('next', re.I)).click(timeout=5000)
                page.wait_for_timeout(3000)
                print('Passkey registration:', page.locator('body').inner_text()[:1600])
                print('Registration buttons:', page.locator('button').evaluate_all('(els) => els.map(e => e.innerText)'))
                if not page.get_by_text('Test passkey', exact=True).is_visible():
                    raise RuntimeError('virtual passkey registration failed')
                page.context.clear_cookies()
                page.goto(target, wait_until='domcontentloaded')
                page.get_by_role('button', name=re.compile('sign in with a passkey', re.I)).click(timeout=10000)
                page.get_by_text('synthetic protected page', exact=True).wait_for(timeout=15000)
                print('PASS: a new session signed in using the registered virtual passkey')
                subprocess.run(['sudo', '-n', 'docker', 'restart', '-t', '2', name], check=True, stdout=subprocess.DEVNULL, timeout=30)
                for _ in range(100):
                    try:
                        httpx.get(f'http://127.0.0.1:{auth_port}/', timeout=.5)
                        break
                    except httpx.HTTPError:
                        time.sleep(.1)
                page.goto(target, wait_until='domcontentloaded')
                page.get_by_text('synthetic protected page', exact=True).wait_for(timeout=10000)
                print('PASS: the remembered session survived an Authelia restart')
                browser.close()
        finally:
            if caddy is not None:
                caddy.terminate()
                try:
                    caddy.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    caddy.kill()
                    caddy.wait()
            subprocess.run(['sudo', '-n', 'docker', 'stop', '-t', '2', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
            try:
                authelia.wait(timeout=10)
            except subprocess.TimeoutExpired:
                authelia.kill()
                authelia.wait()
            subprocess.run(['sudo', '-n', 'docker', 'stop', '-t', '2', redis_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
            try:
                redis.wait(timeout=10)
            except subprocess.TimeoutExpired:
                redis.kill()
                redis.wait()


if __name__ == '__main__':
    main()
