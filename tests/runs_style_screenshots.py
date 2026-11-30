#!/usr/bin/env python3
"""Capture synthetic Runs screens at the requested sizes and themes."""
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from urllib.parse import quote

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'
OUTPUT = ROOT / 'docs/runs-ui/conformance'


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    handler = functools.partial(QuietHandler, directory=str(ROOT / 'runs-ui'))
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{server.server_port}/classic.html?demo=1'
    fixture = json.loads((ROOT / 'runs-ui/fixtures/demo.json').read_text())
    project, records = next((p, rs) for p, rs in fixture['projects'].items() if not p.startswith('_'))
    picks = [{'key': json.dumps([project, item['id']], separators=(',', ':')), 'slot': i} for i, item in enumerate(records[:2])]
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(CHROME) if CHROME.exists() else None, headless=True, args=['--no-sandbox', '--disable-background-networking'])
            try:
                for width in (390, 1440):
                    for theme in ('light', 'dark'):
                        context = browser.new_context(viewport={'width': width, 'height': 900}, color_scheme=theme, is_mobile=width == 390, has_touch=width == 390)
                        page = context.new_page()
                        errors = []
                        page.on('pageerror', lambda error: errors.append(str(error)))
                        page.goto(base, wait_until='networkidle')
                        page.get_by_text('DEMO · SYNTHETIC').wait_for()
                        assert page.locator('.run-link').count() == 16
                        assert page.locator('.filters button').first.bounding_box()['height'] >= 40
                        assert page.locator('#project').bounding_box()['height'] >= 40
                        page.get_by_label('Search runs').focus()
                        assert page.get_by_label('Search runs').evaluate('(el) => getComputedStyle(el).outlineStyle') != 'none'
                        page.get_by_label('Search runs').blur()
                        page.screenshot(path=str(OUTPUT / f'overview-{width}-{theme}.png'), full_page=True)
                        if width == 390 and theme == 'light':
                            gray = page.add_style_tag(content='html { filter: grayscale(1) !important; }')
                            page.screenshot(path=str(OUTPUT / 'overview-390-greyscale.png'), full_page=True)
                            gray.evaluate('(element) => element.remove()')
                        first = records[0]
                        run_url = f'{base}#/run/{quote(project, safe="")}/{quote(first["name"], safe="")}?id={quote(first["id"], safe="")}'
                        page.goto(run_url, wait_until='networkidle')
                        page.locator('.chart-plot').wait_for()
                        page.wait_for_function("() => !document.getElementById('chart-notice')?.textContent")
                        page.screenshot(path=str(OUTPUT / f'run-{width}-{theme}.png'), full_page=True)
                        stale_project, stale = next((p, item) for p, rs in fixture['projects'].items() for item in rs if item['name'] == 'training-seed-09')
                        stale_url = f'{base}#/run/{quote(stale_project, safe="")}/{quote(stale["name"], safe="")}?id={quote(stale["id"], safe="")}'
                        page.goto(stale_url, wait_until='networkidle')
                        page.get_by_role('heading', name=stale['name']).wait_for()
                        page.locator('.signals > div').first.locator('.tx-run').wait_for()
                        page.evaluate('(picks) => localStorage.setItem("runs.compare.demo", JSON.stringify(picks))', picks)
                        page.reload(wait_until='networkidle')
                        page.goto(base + '#/compare', wait_until='networkidle')
                        page.get_by_text('COMPARE · 2 RUNS').wait_for()
                        page.wait_for_function("() => !document.getElementById('chart-notice')?.textContent")
                        assert page.locator('.chart-value .chip-inv').count() >= 1
                        assert page.locator('.compare-list svg.compare-symbol').count() == 2
                        page.screenshot(path=str(OUTPUT / f'compare-{width}-{theme}.png'), full_page=True)
                        if errors:
                            raise RuntimeError('Browser page errors occurred: ' + '; '.join(errors))
                        context.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
    print('PASS: 12 synthetic screenshots plus one greyscale overview saved to docs/runs-ui/conformance')


if __name__ == '__main__':
    main()
