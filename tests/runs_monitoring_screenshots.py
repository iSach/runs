#!/usr/bin/env python3
"""Capture the synthetic monitoring views in greyscale for accessibility review."""
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'
OUTPUT = ROOT / 'docs/runs-ui/monitoring'


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


OUTPUT.mkdir(parents=True, exist_ok=True)
server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(ROOT / 'runs-ui')))
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(CHROME) if CHROME.exists() else None, headless=True, args=['--no-sandbox', '--disable-background-networking'])
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            for name, route, selector in [('overview', '#/', '.run-link'), ('detail', '#/run/fno-navier-stokes/training-seed-01?id=demo-01', '.system-verdict'), ('fleet', '#/fleet', '.fleet-row'), ('queue', '#/queue', '.queue-now'), ('cost', '#/cost', '.allocation-bar')]:
                page.goto(f'http://127.0.0.1:{server.server_port}/classic.html?demo=1{route}', wait_until='networkidle')
                page.locator(selector).first.wait_for()
                page.add_style_tag(content='html { filter: grayscale(1) !important; }')
                page.screenshot(path=str(OUTPUT / f'{name}-greyscale.png'), full_page=True)
        finally:
            browser.close()
finally:
    server.shutdown()
    server.server_close()
print('PASS: five synthetic monitoring views captured in greyscale')
