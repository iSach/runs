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
        browser = playwright.chromium.launch(executable_path=str(CHROME) if CHROME.exists() else None, headless=True, args=['--no-sandbox', '--disable-background-networking'])
        try:
            page = browser.new_page(viewport={'width':390,'height':844}, is_mobile=True, has_touch=True)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/classic.html?demo=1#/run/fno-navier-stokes/training-seed-01?id=demo-01', wait_until='networkidle')
            page.get_by_text('JOBS · 2 OBSERVED ATTEMPTS').wait_for()
            page.get_by_text('TIMEOUT RISK', exact=True).wait_for()
            page.locator('.system-wrapper > summary').click()
            page.get_by_text('GPU·H', exact=False).first.wait_for()
            page.locator('.chart-plot').wait_for()
            assert page.locator('.checkpoint-marker').count() == 3
            page.get_by_text('last @30k', exact=False).wait_for()
            page.locator('.chart-options > summary').click()
            page.get_by_role('button', name='□ SUPERSEDED').click()
            page.locator('.chart-ghost').first.wait_for()
            plot = page.locator('.chart-plot')
            plot.scroll_into_view_if_needed()
            box = plot.bounding_box()
            page.touchscreen.tap(box['x'] + box['width'] * .8, box['y'] + box['height'] * .5)
            page.locator('.superseded-inline[title="attempt 1 · superseded"]').first.wait_for()
            page.get_by_role('button', name='EXPAND ⤢').click()
            page.locator('.chart-expanded .chart-ghost').first.wait_for()
            page.get_by_role('button', name='CLOSE ×').click()
            page.get_by_role('button', name='□ LINEAGE').click()
            page.locator('.chart-fork').wait_for(state='attached')
            page.get_by_role('button', name='COMPARE LINEAGE').click()
            page.get_by_text('COMPARE · 2 RUNS').wait_for()
            page.locator('.chart-value .chip-inv').first.wait_for()
            page.goto(f'http://127.0.0.1:{server.server_port}/classic.html?demo=1#/', wait_until='networkidle')
            page.get_by_label('Search runs').fill('training-seed-04')
            assert page.locator('.run-link').count() == 2
            assert page.locator('.row-context').count() == 1
            for project, name, ident, code in [('mace-qm9','training-seed-02','demo-02','IDLE'),('era5-downscale','training-seed-03','demo-03','INPUT'),('fno-navier-stokes','training-seed-04','demo-04','HOT')]:
                page.goto(f'http://127.0.0.1:{server.server_port}/classic.html?demo=1#/run/{project}/{name}?id={ident}', wait_until='networkidle')
                page.get_by_role('heading', name=name).wait_for()
                page.locator('.system-wrapper > summary').click()
                page.locator('.system-verdict').get_by_text(code, exact=True).wait_for()
                assert page.locator('.gpu-detail .system-cell').count() == 12
            page.goto(f'http://127.0.0.1:{server.server_port}/classic.html?demo=1#/', wait_until='networkidle')
            page.evaluate("localStorage.removeItem('runs.compare.demo')")
            page.reload(wait_until='networkidle')
            page.get_by_role('button', name='SELECT', exact=True).click()
            for _ in range(4):
                page.locator('.select-row[aria-pressed="false"]:not([disabled])').first.click()
            assert page.locator('.select-row[aria-pressed="true"] .compare-symbol').count() == 4
            assert page.locator('.select-row[aria-pressed="false"][disabled]').count() == 12
            page.get_by_text('4/4 · REMOVE ONE').wait_for()
            page.get_by_role('button', name='CANCEL', exact=True).click()
            page.get_by_role('button', name='MORE', exact=True).click()
            page.locator('#more-sheet').get_by_role('link', name='FLEET', exact=True).click()
            page.get_by_text('GPUS REPORTING').wait_for()
            assert page.get_by_role('button', name='MORE', exact=True).get_attribute('aria-current') == 'page'
            page.set_viewport_size({'width':1440,'height':900})
            page.get_by_role('link', name='FLEET', exact=True).click()
            page.get_by_text('GPUS REPORTING').wait_for()
            assert page.locator('.fleet-row').count() > 0
            page.get_by_role('link', name='QUEUE', exact=True).click()
            page.get_by_text('−6H … +24H').wait_for()
            page.get_by_text('JOB 599999', exact=False).wait_for()
            assert page.locator('.queue-now').count() > 0
            page.get_by_role('link', name='COST', exact=True).click()
            page.get_by_text('ALLOCATION BURN').wait_for()
            page.get_by_text('OVER BUDGET', exact=False).first.wait_for()
            page.get_by_role('button', name='30 DAYS').click()
            page.get_by_text('30-day accounting is unavailable', exact=False).wait_for()
            assert not errors, errors
        finally:
            browser.close()
    print('PASS: attempts, checkpoints, lineage, GPU verdicts, fleet, queue and cost views')
finally:
    server.shutdown()
    server.server_close()
