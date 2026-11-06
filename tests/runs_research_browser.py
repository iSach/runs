"""Browser regression for device-local views and scientific workflow controls."""
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home()/'.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def main():
    server = ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(ROOT/'runs-ui')))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(CHROME),headless=True,args=['--no-sandbox'])
            for width in (390,1440):
                page = browser.new_page(viewport={'width':width,'height':900},has_touch=width==390,is_mobile=width==390)
                errors = []
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{server.server_port}/?demo=1',wait_until='networkidle')
                page.get_by_label('Search runs').fill('training-seed-01')
                if width == 390:
                    page.get_by_role('button',name='MORE',exact=True).click()
                page.locator('[data-open-workspace]:visible').click()
                sheet = page.locator('.workspace-sheet')
                sheet.locator('input[name="name"]').fill('My validation view')
                sheet.get_by_role('button',name='SAVE CURRENT VIEW').click()
                sheet.get_by_label('Pin val/loss',exact=True).check()
                sheet.locator('[name="defaultMetric"]').select_option('val/loss')
                sheet.get_by_role('button',name='SAVE METRIC DEFAULTS').click()
                sheet.get_by_text('Metric defaults saved.',exact=True).wait_for()
                sheet.get_by_label('Close views and metrics').click()
                page.get_by_label('Search runs').fill('other')
                page.reload(wait_until='networkidle')
                if width == 390:
                    page.get_by_role('button',name='MORE',exact=True).click()
                page.locator('[data-open-workspace]:visible').click()
                sheet.get_by_role('link',name='My validation view').click()
                page.wait_for_function("() => document.getElementById('search').value === 'training-seed-01'")
                assert page.locator('.run-link').count() == 1
                page.goto(f'http://127.0.0.1:{server.server_port}/?demo=1#/run/fno-navier-stokes/training-seed-01?id=demo-01',wait_until='networkidle')
                assert not page.locator('.preview-image').count()
                page.get_by_text('SCIENTIFIC PREVIEWS',exact=True).click()
                page.locator('.preview-image').first.wait_for()
                assert page.locator('.preview-image').count() == 3
                page.locator('.preview-image').first.click()
                page.get_by_label('Close scientific preview').wait_for()
                page.get_by_label('Close scientific preview').click()
                page.locator('#preview-frame').select_option(index=1)
                assert 'previewFrame=' in page.url
                picks = [{'key':'["fno-navier-stokes","demo-01"]','slot':0},{'key':'["fno-navier-stokes","demo-04"]','slot':1}]
                page.evaluate('(picks) => localStorage.setItem("runs.compare.demo",JSON.stringify(picks))',picks)
                page.reload(wait_until='networkidle')
                page.goto(f'http://127.0.0.1:{server.server_port}/?demo=1#/compare',wait_until='networkidle')
                page.locator('.baseline-table').wait_for()
                page.get_by_label('Baseline run').select_option('["fno-navier-stokes","demo-04"]')
                page.wait_for_function('() => document.querySelector(".baseline-row th").textContent.includes("training-seed-04")')
                assert 'baseline=' in page.url
                page.locator('.chart-plot').click(position={'x':100,'y':40})
                assert 'SELECTED STEP' in page.locator('.baseline-heading').inner_text()
                before = page.locator('.baseline-table').inner_text()
                page.get_by_role('button',name='SMOOTH',exact=False).click()
                assert page.locator('.baseline-table').inner_text() == before
                page.reload(wait_until='networkidle')
                assert page.get_by_label('Baseline run').input_value() == '["fno-navier-stokes","demo-04"]'
                assert not errors, errors
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
    print('PASS: phone and desktop saved-view persistence, project pins and defaults')


if __name__ == '__main__':
    main()
