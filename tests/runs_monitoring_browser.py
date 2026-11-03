#!/usr/bin/env python3
"""Exercise synthetic monitoring interactions without touching the live site."""
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(ROOT / 'runs-ui')))
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(CHROME), headless=True, args=['--no-sandbox', '--disable-background-networking'])
        try:
            page = browser.new_page(viewport={'width':390,'height':844}, is_mobile=True, has_touch=True)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/?demo=1#/run/fno-navier-stokes/training-seed-01?id=demo-01', wait_until='networkidle')
            page.get_by_text('JOBS · 2 OBSERVED ATTEMPTS').wait_for()
            page.locator('.chart-plot').wait_for()
            assert page.locator('.checkpoint-marker').count() == 3
            page.get_by_text('last @30k', exact=False).wait_for()
            page.get_by_role('button', name='□ SUPERSEDED').click()
            page.locator('.chart-ghost').first.wait_for()
            plot = page.locator('.chart-plot')
            plot.scroll_into_view_if_needed()
            box = plot.bounding_box()
            page.touchscreen.tap(box['x'] + box['width'] * .8, box['y'] + box['height'] * .5)
            page.get_by_text('attempt 1 · superseded', exact=False).first.wait_for()
            page.get_by_role('button', name='EXPAND ⤢').click()
            page.locator('.chart-expanded .chart-ghost').first.wait_for()
            page.get_by_role('button', name='CLOSE ×').click()
            page.get_by_role('button', name='□ LINEAGE').click()
            page.locator('.chart-fork').wait_for(state='attached')
            page.get_by_role('button', name='COMPARE LINEAGE').click()
            page.get_by_text('COMPARE · 2 RUNS').wait_for()
            page.goto(f'http://127.0.0.1:{server.server_port}/?demo=1#/', wait_until='networkidle')
            page.get_by_label('Search runs').fill('training-seed-04')
            assert page.locator('.run-link').count() == 2
            assert page.locator('.row-context').count() == 1
            assert not errors, errors
        finally:
            browser.close()
    print('PASS: attempts, ghost curves, checkpoints, lineage comparison and ancestor-aware search')
finally:
    server.shutdown()
    server.server_close()
