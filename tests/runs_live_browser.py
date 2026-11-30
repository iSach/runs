#!/usr/bin/env python3
"""Browser checks for the live Runs view, using the simulated demo (`?demo=1`).

Drives the page at desktop and phone sizes. The pure helpers in
runs-ui/js/live/model.js are checked without a browser by
tests/runs-ui-live-model.test.mjs (`node --test`).
"""
import functools
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ENGINE = os.environ.get('RUNS_BROWSER', 'chromium')
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def main():
    server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(QuietHandler, directory=str(ROOT / 'runs-ui')))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}/?demo=1'
    try:
        with sync_playwright() as playwright:
            # RUNS_BROWSER=webkit runs the same checks in WebKit (Safari's engine).
            if ENGINE == 'webkit':
                browser = playwright.webkit.launch(headless=True)
            else:
                browser = playwright.chromium.launch(executable_path=str(CHROME) if CHROME.exists() else None, headless=True, args=['--no-sandbox', '--disable-background-networking'])
            errors = []

            def open_page(width, height, hash='', me=None):
                context = browser.new_context(viewport={'width': width, 'height': height}, is_mobile=width < 600, has_touch=width < 600)
                page = context.new_page()
                if me:  # stand in for the sign-in service's /auth/me
                    page.route('**/auth/me', lambda route: route.fulfill(json=me))
                page.on('pageerror', lambda error: errors.append(str(error)))
                # A fake clock that still flows: page.clock.run_for(ms) skips ahead instead of waiting.
                page.clock.install()
                page.goto(base + hash, wait_until='networkidle')
                page.get_by_text('DEMO · SIMULATED DATA').wait_for()
                return page

            # Desktop: list beside the detail, following the newest live run.
            page = open_page(1440, 900)
            assert page.locator('#project').input_value() == 'navier-stokes-fno', 'the featured project opens first'
            assert page.locator('.row').count() == 5
            titles = page.locator('.group-title').all_text_contents()
            assert titles[:2] == ['LIVE · 02', 'QUEUED · 01'] and sum(int(t.split('·')[-1]) for t in titles[2:]) == 2, titles
            assert all(t.split(' · ')[0] in ('TODAY', 'YESTERDAY') or t.split(' · ')[0].count(' ') == 2 for t in titles[2:]), 'ended runs are grouped by day'
            # Progress toward total_steps and the project's primary metric in every row.
            assert page.locator('.list-metric').text_content() == 'rel_l2' and page.locator('.row-prog').count() == 4
            assert 'PROGRESS' in page.locator('.d-stats').text_content() and 'VAL/REL_L2' in page.locator('.d-stats').text_content()
            page.wait_for_function("() => document.querySelector('.d-stats').textContent.includes('ETA')", timeout=15000)
            assert page.locator('.row .chip').all_text_contents() == ['QUEUED', 'TIMEOUT', 'DONE']
            # Every known state has a coloured edge mark; every chip explains itself on hover.
            assert page.locator('.row .tx-bar:not(.tx-quiet)').count() == 5
            assert page.locator('.row .chip-queue').evaluate("el => getComputedStyle(el).backgroundColor") != page.locator('.row .chip-done').evaluate("el => getComputedStyle(el).backgroundColor")
            assert page.locator('.row .chip-fail').get_attribute('title') == 'Slurm ended this job: time limit reached.'
            assert page.get_by_text('FOLLOWING THE LATEST RUN').count() == 1
            # The theme button names the active mode: AUTO (system) → LIGHT → DARK → AUTO.
            labels = [page.locator('#theme').text_content()]
            for _ in range(3):
                page.locator('#theme').click(); labels.append(page.locator('#theme').text_content())
            assert labels == ['AUTO', 'LIGHT', 'DARK', 'AUTO'], labels
            assert page.evaluate("document.documentElement.dataset.theme === undefined")
            # No sign-in service here (or on the public demo): no account menu.
            assert page.locator('#account').is_hidden()
            page.locator('.tile-plot').first.wait_for()
            # A small SYSTEM panel: one line per GPU, then CPU and RAM.
            page.locator('[data-group="@system"] .sys-row').nth(2).wait_for()
            assert [n.strip() for n in page.locator('[data-group="@system"] .sys-name').all_text_contents()] == ['GPU0', 'CPU', 'RAM']
            assert 'SAMPLED' in page.locator('[data-group="@system"] .group-meta').text_content()
            # Simulated media loads, and the followed run keeps logging while the page is open.
            page.locator('[data-group="@media"]').scroll_into_view_if_needed()
            page.wait_for_function("() => { const imgs = [...document.querySelectorAll('.media-item img')]; return imgs.length >= 2 && imgs.every((img) => img.complete && img.naturalWidth > 0); }")
            step = page.locator('.d-stats dd').first.text_content()
            page.clock.run_for(20_000)
            page.wait_for_function(f"() => document.querySelector('.d-stats dd').textContent !== {step!r}", timeout=15000)
            # The other projects show the remaining scheduler endings.
            page.locator('#project').select_option('diffusion-cifar10')
            page.wait_for_function("() => [...document.querySelectorAll('.row .chip')].map((c) => c.textContent).join() === 'STALE,OOM,DONE'")
            # The hung run still holds its GPUs at ~0 %: the panel says IDLE.
            page.locator('.row-link', has_text='ddpm-unet-base-ema-off').click()
            page.locator('[data-group="@system"] .chip-idle').wait_for()
            assert page.locator('[data-group="@system"] .sys-name', has_text='GPU1').count() == 1
            # Runs older than the shown week fold into OLDER until asked for.
            page.locator('#project').select_option('ppo-cartpole')
            page.locator('[data-action="older"]').wait_for()
            assert page.locator('.row-name', has_text='ppo-first-try').count() == 0
            page.locator('[data-action="older"]').click()
            page.locator('.row-name', has_text='ppo-first-try').wait_for()
            page.locator('#project').select_option('navier-stokes-fno')
            page.locator('.row').nth(4).wait_for()
            assert page.locator('.tile').count() >= 5
            page.locator('[data-group="train"]').scroll_into_view_if_needed()
            page.wait_for_function("() => document.querySelector('[data-key] .tile-readout')?.textContent.includes('LATEST')")
            box = page.locator('[data-key] .tile-plot').first.bounding_box()
            page.mouse.move(box['x'] + box['width'] / 2, box['y'] + 30)
            assert page.locator('[data-key] .tile-readout .chip-sel').count() >= 4, 'hover is shared by every visible step chart'
            assert page.locator('[data-curve] .tile-readout .chip-sel').count() == 0, 'a curve keeps its own x'
            page.mouse.move(5, 5)
            assert page.locator('.tile-readout .chip-sel').count() == 0
            # Choosing a run pins it; the CMP box adds a second one with its own dash and marker.
            page.locator('.row-link').nth(1).click()
            name = page.locator('.row-name').nth(1).text_content()
            page.locator('h1', has_text=name).wait_for()
            assert page.get_by_text('FOLLOWING THE LATEST RUN').count() == 0
            page.locator('.row-pick').nth(3).click()  # the TIMEOUT run; nth(2) is queued and has no data
            page.locator('.leg').nth(1).wait_for()
            assert page.locator('.leg').count() == 2 and page.locator('.row-sel').count() == 2
            page.wait_for_function("() => document.querySelector('.tile-readout')?.querySelectorAll('.ro').length === 2")
            assert page.locator('.tile-plot path.ls-0').count() and page.locator('.tile-plot path.ls-1').count()
            page.wait_for_function("() => document.querySelectorAll('[data-group=\"@system\"] .sys-row:not(.sys-head)').length === 2")
            assert 'ago' in page.locator('[data-group="@system"] .sys-old').text_content(), 'the TIMEOUT run shows its last sample with its age'
            page.evaluate("history.replaceState(null, '', location.pathname + location.search + '#/navier-stokes-fno')")
            page.reload(wait_until='networkidle')
            page.locator('.leg').nth(1).wait_for()
            assert page.locator('.leg').count() == 2, 'the last choice in a project is reopened'
            page.get_by_text('CONFIG', exact=True).click()
            assert 'KEYS DIFFER' in page.locator('[data-group="@config"] .group-meta').text_content()
            tiles = page.locator('.tile').count()
            page.get_by_label('Filter metrics').fill('val')
            page.wait_for_function(f"() => document.querySelectorAll('.tile').length < {tiles} && document.querySelectorAll('.tile').length > 0")
            page.locator('.tile-zoom').first.click()
            page.locator('#zoom[open] .tile-plot').wait_for()
            page.locator('#zoom [data-close]').click()
            # More than four runs can be compared; the fifth gets its own dash and marker.
            for i in (0, 2, 4):
                page.locator('.row-pick').nth(i).click()
            page.locator('.leg').nth(4).wait_for()
            assert page.locator('.row-pick[disabled]').count() == 0
            assert page.locator('.tile-plot path.ls-4').count(), 'the fifth run is drawn in slot 4'
            page.context.close()

            # Logged curves and media both have a step bar; dragging to the end follows the latest.
            page = open_page(1440, 900)
            spectrum = page.locator('[data-curve="spectra/energy"]')
            spectrum.locator('.tile-plot svg path.line').first.wait_for()
            spectrum.scroll_into_view_if_needed()
            assert 'LATEST' in spectrum.locator('.stepper-label').text_content() and 'LOG X' in spectrum.locator('.tile-tag').text_content()
            latest_line = spectrum.locator('path.line').first.get_attribute('d')
            spectrum.locator('.stepper input').focus(); page.keyboard.press('Home')
            page.wait_for_function("() => !document.querySelector('[data-curve=\"spectra/energy\"] .stepper-label').textContent.includes('LATEST')")
            label = spectrum.locator('.stepper-label').text_content(); assert label.startswith('STEP 1.3k · 1/'), label
            assert spectrum.locator('path.line').first.get_attribute('d') != latest_line, 'the chart shows the chosen step'
            box = spectrum.locator('.tile-plot').bounding_box()
            page.mouse.move(box['x'] + box['width'] * .3, box['y'] + 40)
            assert spectrum.locator('.tile-readout .chip-sel').text_content().startswith('k '), 'hover reads the curve x'
            page.keyboard.press('End')
            page.wait_for_function("() => document.querySelector('[data-curve=\"spectra/energy\"] .stepper-label').textContent.includes('LATEST')")
            field = page.locator('[data-field="fields/vorticity"]')
            field.scroll_into_view_if_needed()
            newest = field.locator('img').first.get_attribute('src')
            field.locator('.stepper input').focus(); page.keyboard.press('Home')
            page.wait_for_function("() => document.querySelector('[data-field=\"fields/vorticity\"] figcaption').textContent.includes('STEP 3k')")
            assert field.locator('img').first.get_attribute('src') != newest or newest.endswith('-0.png')
            field.locator('[data-step-by="1"]').click()
            assert 'STEP 6k' in field.locator('figcaption').text_content()
            # Pinning and moving charts: saved per project, kept after a reload, undone by RESET LAYOUT.
            page.locator('[data-pin="train/loss"]').click()
            assert page.locator('#g-metrics > details').first.get_attribute('data-group') == '@pinned'
            assert page.locator('[data-list="@pinned"] [data-sort]').evaluate_all('n => n.map((x) => x.dataset.sort)') == ['train/loss']
            order = lambda: page.locator('[data-list="train"] > [data-sort]').evaluate_all('n => n.map((x) => x.dataset.sort)')
            before = order()
            page.locator(f'[data-move="{before[1]}"]').focus(); page.keyboard.press('ArrowUp')
            assert order() == [before[1], before[0], *before[2:]], 'arrow keys move a chart'
            a = page.locator(f'[data-move="{before[0]}"]').bounding_box(); b = page.locator(f'[data-sort="{before[2]}"]').bounding_box()
            page.mouse.move(a['x'] + 4, a['y'] + 4); page.mouse.down()
            page.mouse.move(b['x'] + b['width'] / 2, b['y'] + b['height'] / 2, steps=8); page.mouse.up()
            moved = order()
            assert moved.index(before[0]) > moved.index(before[2]), f'dragging moves a chart: {moved}'
            page.reload(wait_until='networkidle')
            page.locator('[data-list="@pinned"]').wait_for()
            page.wait_for_function(f"() => [...document.querySelectorAll('[data-list=\"train\"] > [data-sort]')].map((x) => x.dataset.sort).join() === {','.join(moved)!r}")
            page.locator('#reset-layout').click()
            assert page.locator('[data-list="@pinned"]').count() == 0 and order() == sorted(order()) and page.locator('#reset-layout').is_hidden()
            page.context.close()

            # Fluid desktop use: media/curves follow the chart cursor, drag to zoom, keys, a foldable list.
            page = open_page(1440, 900)
            page.locator('[data-field="fields/vorticity"] img').first.wait_for()
            page.locator('[data-group="train"]').scroll_into_view_if_needed()
            plot = page.locator('[data-key="train/loss"] .tile-plot'); box = plot.bounding_box()
            page.wait_for_function("() => document.querySelector('[data-key=\"train/loss\"] .tile-readout')?.textContent.includes('LATEST')")
            page.mouse.move(box['x'] + box['width'] * .12, box['y'] + 40)
            page.wait_for_function("() => document.querySelector('[data-field=\"fields/vorticity\"] .stepper-label').textContent.includes('AT CURSOR')")
            assert 'AT CURSOR' in page.locator('[data-curve="spectra/energy"] .stepper-label').text_content()
            early = page.locator('[data-field="fields/vorticity"] figcaption').text_content()
            page.mouse.move(5, 5)
            page.wait_for_function("() => document.querySelector('[data-field=\"fields/vorticity\"] .stepper-label').textContent.includes('LATEST')")
            assert page.locator('[data-field="fields/vorticity"] figcaption').text_content() != early, 'media go back to the chosen step'
            page.mouse.move(box['x'] + box['width'] * .3, box['y'] + 40); page.mouse.down()
            page.mouse.move(box['x'] + box['width'] * .6, box['y'] + 40, steps=6); page.mouse.up()
            assert page.locator('#zoom-chip').is_visible() and page.locator('#zoom-chip').text_content().startswith('STEPS ')
            assert page.locator('[data-key] .tile-tag', has_text='ZOOMED').count() >= 4, 'every step chart shares the zoom'
            plot.dblclick()
            assert page.locator('#zoom-chip').is_hidden() and page.locator('[data-key] .tile-tag', has_text='ZOOMED').count() == 0
            page.mouse.move(5, 5)
            page.evaluate('document.activeElement.blur()')
            page.keyboard.press('ArrowDown')
            first = page.evaluate("document.activeElement.dataset.run")
            page.keyboard.press('ArrowDown')
            second = page.evaluate("document.activeElement.dataset.run")
            assert first and second and first != second, 'arrows walk the run list'
            page.clock.run_for(1200)  # the list redraws every second; focus stays on the same run
            assert page.evaluate("document.activeElement.dataset.run") == second
            page.keyboard.press('x')
            page.locator('.leg').nth(1).wait_for()
            page.keyboard.press('Escape')
            page.get_by_text('FOLLOWING THE LATEST RUN').wait_for()
            page.locator('.side-hide').click()
            assert page.locator('.side-show').is_visible() and not page.locator('#list').is_visible()
            page.reload(wait_until='networkidle'); page.locator('.side-show').wait_for()
            page.keyboard.press('[')
            page.locator('#list .row').first.wait_for()
            page.context.close()

            # Signed in: the header names the account; its menu leads to settings, People (admins) and sign out.
            for me, items in (({'username': 'sach', 'display_name': 'Sacha', 'is_admin': True}, ['ACCOUNT', 'ADMIN', 'SIGN OUT']),
                              ({'username': 'alice', 'display_name': 'Alice', 'is_admin': False}, ['ACCOUNT', 'SIGN OUT'])):
                signed = open_page(390, 844, me=me)
                summary = signed.locator('#account summary')
                summary.wait_for()
                assert summary.text_content() == me['username'].upper()
                summary.click()
                assert [t.strip() for t in signed.locator('.account-menu :is(a, button):visible').all_text_contents()] == items
                assert signed.locator('.account-menu form').get_attribute('action') == '/auth/logout'
                box = signed.locator('.account-menu').bounding_box()
                assert box['x'] >= 0 and box['x'] + box['width'] <= 390, box
                signed.keyboard.press('Escape')
                assert not signed.locator('#account').evaluate('el => el.open')
                signed.context.close()

            # Phone: the list first, one tap to a run, a way back, and nothing wider than the screen.
            page = open_page(390, 844)
            assert page.locator('.side').is_visible() and not page.locator('.detail').is_visible()
            assert page.locator('.row').first.bounding_box()['height'] >= 40
            page.locator('.row-link').first.tap()
            page.locator('.tile-plot').first.wait_for()
            assert page.locator('.detail').is_visible() and not page.locator('.side').is_visible()
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
            # Chart options fold into one button on phones.
            assert page.locator('#tb-toggle').is_visible() and not page.locator('#tb-opts').is_visible()
            page.locator('#tb-toggle').tap()
            assert page.locator('#tb-opts').is_visible()
            page.get_by_text('‹ RUNS').tap()
            page.locator('.row').first.wait_for()
            page.locator('.row-pick').first.tap()
            page.locator('.pickbar a').wait_for()
            page.context.close()
            assert not errors, errors
            browser.close()
        print(f'PASS ({ENGINE}): live view desktop follow/select/compare/filter/zoom and phone navigation')
    finally:
        server.shutdown()


if __name__ == '__main__':
    main()
