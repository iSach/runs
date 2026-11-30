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

    def do_GET(self):
        try:
            super().do_GET()
        except (BrokenPipeError, ConnectionResetError):
            pass  # Browsers cancel image transfers when navigating away.


def main():
    server = ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(ROOT/'runs-ui')))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(CHROME) if CHROME.exists() else None,headless=True,args=['--no-sandbox'])
            for width in (390,1440):
                theme = 'light' if width == 390 else 'dark'
                page = browser.new_page(viewport={'width':width,'height':900},has_touch=width==390,is_mobile=width==390,color_scheme=theme)
                errors = []
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{server.server_port}/classic.html?demo=1',wait_until='networkidle')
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
                page.screenshot(path=str(ROOT/f'docs/runs-ui/conformance/research-workspace-{width}-{theme}.png'),full_page=True)
                sheet.get_by_label('Close views and metrics').click()
                page.get_by_label('Search runs').fill('other')
                page.reload(wait_until='networkidle')
                if width == 390:
                    page.get_by_role('button',name='MORE',exact=True).click()
                page.locator('[data-open-workspace]:visible').click()
                sheet.get_by_role('link',name='My validation view').click()
                page.wait_for_function("() => document.getElementById('search').value === 'training-seed-01'")
                assert page.locator('.run-link').count() == 1
                page.goto(f'http://127.0.0.1:{server.server_port}/classic.html?demo=1#/run/fno-navier-stokes/training-seed-01?id=demo-01',wait_until='networkidle')
                assert not page.locator('.preview-image').count()
                assert 'val/loss' in page.locator('.chart-readout').inner_text()
                assert 'train/loss' in page.locator('.chart-readout').inner_text()
                page.get_by_text('SCIENTIFIC PREVIEWS',exact=True).click()
                page.locator('.preview-image').first.wait_for()
                assert page.locator('.preview-image').count() == 3
                page.locator('.preview-image').first.scroll_into_view_if_needed()
                page.wait_for_function('() => [...document.querySelectorAll(".preview-image img")].every(img => img.complete && img.naturalWidth > 0)')
                page.screenshot(path=str(ROOT/f'docs/runs-ui/conformance/research-previews-{width}-{theme}.png'),full_page=True)
                page.locator('.preview-image').first.click()
                page.get_by_label('Close scientific preview').wait_for()
                page.get_by_label('Close scientific preview').click()
                page.locator('#preview-frame').select_option(index=1)
                assert 'previewFrame=' in page.url
                picks = [{'key':'["fno-navier-stokes","demo-01"]','slot':0},{'key':'["fno-navier-stokes","demo-04"]','slot':1}]
                page.evaluate('(picks) => localStorage.setItem("runs.compare.demo",JSON.stringify(picks))',picks)
                page.reload(wait_until='networkidle')
                page.goto(f'http://127.0.0.1:{server.server_port}/classic.html?demo=1#/compare',wait_until='networkidle')
                page.locator('.baseline-table').wait_for()
                page.get_by_label('Baseline run').select_option('["fno-navier-stokes","demo-04"]')
                page.wait_for_function('() => document.querySelector(".baseline-row th").textContent.includes("training-seed-04")')
                assert 'baseline=' in page.url
                page.locator('.chart-plot').click(position={'x':100,'y':40})
                assert 'SELECTED STEP' in page.locator('.baseline-heading').inner_text()
                page.get_by_label('Baseline run').dispatch_event('pointerdown',{'pointerType':'touch'})
                assert 'SELECTED STEP' in page.locator('.baseline-heading').inner_text()
                if width == 390:
                    page.get_by_role('button',name='MORE',exact=True).click()
                page.locator('[data-open-workspace]:visible').click()
                sheet.locator('input[name="name"]').fill('Pinned baseline')
                sheet.get_by_role('button',name='SAVE CURRENT VIEW').click()
                assert page.evaluate('() => JSON.parse(localStorage.getItem("runs.workspace.demo.v1.views")).find(view => view.name === "Pinned baseline").hash.includes("step=")')
                sheet.get_by_label('Close views and metrics').click()
                before = page.locator('.baseline-table').inner_text()
                page.get_by_role('button',name='SMOOTH',exact=False).click()
                assert page.locator('.baseline-table').inner_text() == before
                page.reload(wait_until='networkidle')
                assert page.get_by_label('Baseline run').input_value() == '["fno-navier-stokes","demo-04"]'
                assert page.evaluate('() => document.documentElement.scrollWidth <= innerWidth'), 'page overflow'
                assert not errors, errors
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
    print('PASS: phone/desktop views, metrics, lazy previews, baseline URL persistence, raw deltas and no page overflow')


if __name__ == '__main__':
    main()
