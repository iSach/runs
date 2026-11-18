#!/usr/bin/env python3
"""Check a named staging run through an isolated loopback preview proxy."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'


class Auth(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.headers.get('Cookie') == 'local-test=allowed' else 401)
        self.end_headers()

    def log_message(self, *_):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('--previews', action='store_true', help='Also verify the selected run has three protected scientific images')
    parser.add_argument('--media',action='store_true',help='Verify all named media fields load')
    args = parser.parse_args()
    auth = ThreadingHTTPServer(('127.0.0.1', 0), Auth)
    threading.Thread(target=auth.serve_forever, daemon=True).start()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    fragment = (ROOT / 'docs/runs-ui/Caddy-preview.fragment').read_text()
    config = f'''{{
  auto_https off
  admin off
}}
http://127.0.0.1:{port} {{
  route {{
    forward_auth 127.0.0.1:{auth.server_port} {{
      uri /verify
    }}
{fragment}
    @read_api {{
      method POST
      path /api/get_* /api/query_project
    }}
    handle @read_api {{
      reverse_proxy 127.0.0.1:17860 {{
        header_up -Cookie
        header_up -Authorization
        header_up -X-Trackio-Write-Token
      }}
    }}
    @media {{
      method GET HEAD
      path /file
    }}
    handle @media {{
      reverse_proxy 127.0.0.1:17860 {{
        header_up -Cookie
        header_up -Authorization
        header_up -X-Trackio-Write-Token
      }}
    }}
    respond 403
  }}
}}
'''
    try:
        with tempfile.TemporaryDirectory(prefix='runs-live-test-') as tmp:
            path = Path(tmp) / 'Caddyfile'
            path.write_text(config)
            subprocess.run(['caddy', 'validate', '--adapter', 'caddyfile', '--config', str(path)], check=True, capture_output=True, timeout=20)
            proxy = subprocess.Popen(['caddy', 'run', '--adapter', 'caddyfile', '--config', str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                url = f'http://127.0.0.1:{port}'
                for _ in range(100):
                    try:
                        if httpx.get(url + '/preview/', timeout=.2, trust_env=False).status_code == 401:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(.1)
                else:
                    raise RuntimeError('local proxy did not start')
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=str(CHROME), headless=True, args=['--no-sandbox', '--disable-background-networking'])
                    try:
                        context = browser.new_context(viewport={'width':390,'height':844}, is_mobile=True, has_touch=True)
                        context.add_cookies([{'name':'local-test','value':'allowed','url':url}])
                        page = context.new_page()
                        errors = []
                        page.on('pageerror', lambda error: errors.append(str(error)))
                        page.goto(url + '/preview/classic.html', wait_until='networkidle')
                        page.get_by_text('EXPERIMENT MONITOR · STAGING').wait_for()
                        page.get_by_label('Search runs').fill(args.run)
                        run = page.locator('.run-link').filter(has_text=args.run).first
                        run.wait_for()
                        code = run.get_attribute('aria-label')
                        run.click()
                        page.locator('.chart-plot').wait_for()
                        if args.previews:
                            page.get_by_text('SCIENTIFIC PREVIEWS',exact=True).click()
                            page.locator('.preview-image').first.wait_for()
                            assert page.locator('.preview-image').count() == 3
                            page.locator('.preview-image').first.scroll_into_view_if_needed()
                            page.wait_for_function('() => [...document.querySelectorAll(".preview-image img")].every(img => img.complete && img.naturalWidth > 0)')
                            page.locator('.preview-image').first.click()
                            page.get_by_label('Close scientific preview').wait_for()
                            page.get_by_label('Close scientific preview').click()
                        if args.media:
                            page.get_by_text('SCIENTIFIC PREVIEWS',exact=True).click()
                            page.locator('#preview-field').wait_for()
                            fields = page.locator('#preview-field option').all_text_contents()
                            assert fields
                            for field in fields:
                                page.locator('#preview-field').select_option(label=field)
                                if page.locator('.preview-video').count():
                                    assert page.locator('.preview-video').get_attribute('src').startswith('/file?path=')
                                    page.locator('.preview-video').scroll_into_view_if_needed()
                                    page.wait_for_function('() => document.querySelector(".preview-video").readyState >= 1',timeout=12000)
                                else:
                                    page.locator('.preview-image').first.scroll_into_view_if_needed()
                                    page.wait_for_function('() => [...document.querySelectorAll(".preview-image img")].every(img => img.complete && img.naturalWidth > 0)')
                            print('Protected named media fields:', fields)
                        assert not errors, errors
                        print('PASS: authenticated loopback preview displays staging run and chart:', code)
                    finally:
                        browser.close()
            finally:
                proxy.terminate()
                try:
                    proxy.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proxy.kill()
                    proxy.wait()
    finally:
        auth.shutdown()
        auth.server_close()


if __name__ == '__main__':
    main()
