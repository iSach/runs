#!/usr/bin/env python3
"""Verify the UX brief's measurements and chart/navigation behaviour."""
import functools
import json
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
            for width, height in ((390, 844), (1440, 900)):
                page = browser.new_page(viewport={'width': width, 'height': height}, is_mobile=width == 390, has_touch=width == 390)
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                base = f'http://127.0.0.1:{server.server_port}/?demo=1'
                page.goto(base, wait_until='networkidle')
                first_row = page.locator('.ledger-row').first.bounding_box()['y']
                names = page.locator('.run-title').evaluate_all('''items => items.map(el => {
                    const rect = el.getBoundingClientRect(), text = el.firstChild;
                    if (el.scrollWidth <= el.clientWidth) return text.length;
                    const range = document.createRange(); let visible = 0;
                    for (let i = 1; i <= text.length; i++) {
                      range.setStart(text, 0); range.setEnd(text, i);
                      if (range.getBoundingClientRect().right <= rect.right - 6) visible = i;
                    }
                    return visible;
                })''')
                if width == 390:
                    assert first_row <= 230, first_row
                    assert min(names) >= 15, names
                    assert page.locator('.ledger-row.row-run .chip-run').count() == 0
                    assert page.locator('.chip-verdict [class*="tx-"]').count() == 0
                    assert page.locator('.ledger-row.selecting').count() == 0
                assert page.locator('.bottom-nav a[href="#/"]').get_attribute('aria-current') == 'page'
                page.goto(base + '#/run/fno-navier-stokes/training-seed-01?id=demo-01', wait_until='networkidle')
                plot = page.locator('.chart-plot')
                plot.wait_for()
                box = plot.bounding_box()
                top_before = box['y']
                assert top_before < height, top_before
                if width == 390:
                    page.touchscreen.tap(box['x'] + box['width'] * .6, box['y'] + box['height'] * .5)
                else:
                    page.mouse.click(box['x'] + box['width'] * .6, box['y'] + box['height'] * .5)
                top_after = plot.bounding_box()['y']
                assert abs(top_before - top_after) < .1, (top_before, top_after)
                assert 'step=' in page.url
                page.get_by_role('button', name='CLEAR ×').click()
                assert 'step=' not in page.url
                page.get_by_role('button', name='Previous sample').click()
                assert 'step=' in page.url
                page.get_by_role('button', name='LATEST', exact=True).click()
                assert 'step=' not in page.url
                page.locator('.chart-options > summary').click()
                scale = page.locator('[data-action="toggle-scale"]')
                assert 'AUTO·' in scale.inner_text()
                scale.click(); assert scale.inner_text() == 'Y: LIN'
                scale.click(); assert scale.inner_text() == 'Y: LOG'
                scale.click(); assert 'AUTO·' in scale.inner_text()
                assert not errors, errors
                print(json.dumps({'width':width,'height':height,'first_row_y':first_row,'shortest_visible_name':min(names),'plot_top':top_before,'plot_top_after_tap':top_after}))
                page.close()
        finally:
            browser.close()
finally:
    server.shutdown()
    server.server_close()
