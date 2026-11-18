#!/usr/bin/env python3
"""Browser checks for the live Runs view, using the simulated demo (`?demo=1`).

Node is not required: the pure helpers in runs-ui/js/live/model.js are imported
and asserted inside headless Chromium, then the page itself is driven at
desktop and phone sizes.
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

MODEL_CHECKS = """async () => {
  const m = await import('./js/live/model.js');
  const fail = [], check = (name, ok) => { if (!ok) fail.push(name); };
  const now = Date.parse('2026-11-11T12:00:00Z'), iso = (msAgo) => new Date(now - msAgo).toISOString();
  const run = (extra) => ({ id: 'a', name: 'rusty-77-exp', config: { runs_slurm: { cluster: 'rusty', job_id: '77' } }, rows: 100, firstAt: iso(3600e3), lastAt: iso(20e3), ...extra });
  check('name strips cluster-job prefix', m.displayName(run()) === 'exp');
  check('name kept without metadata', m.displayName({ name: 'plain', config: {} }) === 'plain');
  check('ages', m.ageShort(iso(12e3), now) === '12s' && m.ageShort(iso(5 * 60e3), now) === '5m' && m.ageShort(iso(3 * 3600e3 + 5 * 60e3), now) === '3h05m' && m.ageShort(iso(2 * 86400e3), now) === '2d');
  check('fresh data is live', m.runStatus(run(), now).state === 'run');
  const silent = m.runStatus(run({ lastAt: iso(2 * 86400e3) }), now);
  check('silence is quiet, never failure', silent.state === 'quiet' && !silent.live && silent.code === '');
  const sched = (state, ageMs = 60e3) => ({ row: { 'job/77/state': state }, observedAt: now - ageMs });
  check('scheduler failure is authoritative', m.runStatus(run(), now, sched(5)).code === 'TIMEOUT' && m.runStatus(run(), now, sched(5)).state === 'fail');
  check('scheduler completion', m.runStatus(run({ lastAt: iso(86400e3) }), now, sched(3, 86400e3)).state === 'done');
  check('running without data is stale', m.runStatus(run({ lastAt: iso(3 * 3600e3) }), now, sched(2)).state === 'stale');
  check('old running observation is ignored', m.runStatus(run({ lastAt: iso(3 * 3600e3) }), now, sched(2, 3600e3)).state === 'quiet');
  check('pending is queued', m.runStatus(run({ lastAt: null, rows: 0 }), now, sched(1)).state === 'queue');
  const said = (r, s) => m.statusText(m.runStatus(r, now, s), r, now);
  check('stale is explained with its age', said(run({ lastAt: iso(2 * 3600e3) }), sched(2)) === 'Slurm says this job is running, but no data has arrived for 2h.');
  check('endings are explained in words', said(run(), sched(6)) === 'Slurm ended this job: out of memory.');
  check('silence is explained, not judged', said(run({ lastAt: iso(3 * 86400e3) })) === 'No new data for 3d, and no Slurm report on how it ended.');
  const reported = new Map();
  m.mergeAggregate(reported, [{ run_id: 'r', n: 2, last_id: 5, last_ts: iso(1), first_ts: iso(9) }, { run_id: 'q', n: 1, last_id: 6, last_ts: iso(1), first_ts: iso(9), outcome: null }]);
  m.mergeAggregate(reported, [{ run_id: 'r', n: 1, last_id: 7, last_ts: iso(1), first_ts: iso(1), outcome: 1 }]);
  check('a reported ending is kept from the run list query', reported.get('r').outcome === 1 && reported.get('q').outcome === undefined);
  check('the run\\'s own ending shows even with fresh data and no Slurm', m.runStatus(run({ outcome: 1 }), now).code === 'DONE' && !m.runStatus(run({ outcome: 1 }), now).live);
  check('the run\\'s own ending wins over a reused Slurm job id', m.runStatus(run({ outcome: 2 }), now, sched(3)).code === 'FAILED' && m.runStatus(run({ outcome: 3 }), now, sched(2)).code === 'STOPPED');
  check('an unknown outcome says nothing', m.runStatus(run({ outcome: 4 }), now).state === 'run');
  check('reported endings are explained', said(run({ outcome: 1 })) === 'The training script reported it completed.' && said(run({ outcome: 2 })) === 'The training script stopped on an error.');
  const data = m.newRunData();
  m.ingestRows(data, [
    { id: 1, step: 10, timestamp: iso(50e3), metrics: JSON.stringify({ 'train/loss': 1, '_event/attempt': 1, 'monitor/produced_unix': 5, 'eval/final': 3 }) },
    { id: 2, step: 20, timestamp: iso(40e3), metrics: '{"train/loss": NaN, "lr": 0.1}' },
    { id: 3, step: 20, timestamp: iso(30e3), metrics: { 'train/loss': 0.5, 'plots/state': { _type: 'trackio.image', file_path: 'p/r/20/a.png', caption: 'c' } } },
    { id: 4, step: 10, timestamp: iso(20e3), metrics: { 'train/loss': 0.9 } },
  ]);
  const loss = m.seriesPoints(data.series.get('train/loss'));
  check('resume keeps the newest value per step, in step order', JSON.stringify(loss.map((p) => [p.step, p.value])) === '[[10,0.9],[20,0.5]]');
  check('internal and non-finite values are skipped', !data.series.has('_event/attempt') && !data.series.has('monitor/produced_unix') && data.series.get('lr').points.length === 1);
  check('media is collected once', data.media.length === 1 && data.media[0].field === 'plots/state' && data.lastId === 4);
  m.ingestRows(data, [{ id: 3, step: 20, timestamp: iso(30e3), metrics: { 'plots/state': { _type: 'trackio.image', file_path: 'p/r/20/a.png' } } }]);
  const groups = m.metricGroups([data]);
  check('single values are tabled, curves charted', JSON.stringify(groups.map((g) => [g.name, g.charts, g.values])) === '[["train",["train/loss"],[]],["eval",[],["eval/final"]],["general",[],["lr"]]]');
  check('metric filter', m.metricGroups([data], 'LOSS').length === 1);
  const runs = new Map([['a', { id: 'a', name: 'a', config: {} }]]);
  const cursor = m.mergeAggregate(runs, [{ run_id: 'a', n: 3, last_id: 7, last_step: 30, last_ts: iso(1), first_ts: iso(9) }, { run_id: 'new', run_name: 'fresh', n: 1, last_id: 9, last_step: 1, last_ts: iso(1), first_ts: iso(1) }]);
  check('aggregate merges and never drops an unseen run', cursor === 9 && runs.get('a').rows === 3 && runs.get('a').lastStep === 30 && runs.get('new').name === 'fresh' && runs.get('new').pendingConfig);
  const sys = m.newSystemData();
  m.ingestSystem(sys, [
    { id: 1, timestamp: iso(30e3), metrics: JSON.stringify({ 'gpu/0/utilization': 80, 'gpu/0/allocated_memory': 10, 'gpu/0/total_memory': 40 }) },
    { id: 2, timestamp: iso(29e3), metrics: { 'cpu/utilization': 30, 'memory/used': 16, 'memory/total': 64 } },
  ]);
  const s = m.systemSummary(sys, now);
  check('GPU and CPU rows merge', s.fresh && s.gpus.length === 1 && s.gpus[0].util === 80 && s.cpu === 30 && s.ram === 25 && s.gpus[0].history.at(-1) === 80 && s.gpus[0].history[0] === null && sys.lastId === 2);
  check('old samples are not fresh', !m.systemSummary(sys, now + 3600e3).fresh);
  const idle = m.newSystemData();
  m.ingestSystem(idle, Array.from({ length: 70 }, (_, i) => ({ id: i + 1, timestamp: iso((70 - i) * 10e3), metrics: { 'gpu/0/utilization': 1, 'gpu/0/allocated_memory': 30 } })));
  check('ten idle minutes with memory held is IDLE', m.systemSummary(idle, now).idle && !m.systemSummary(sys, now).idle);
  check('no samples, no panel', m.systemSummary(m.newSystemData(), now) === null);
  const units = [['rollout/peak_cuda_allocated_bytes', 45039104, '43.0 MiB'], ['rollout/vram_headroom_fraction', 0.992, '99.2 %'], ['rollout/wall_seconds', 3.644, '3.644 s'],
    ['speed/x/model_only_ms_per_call', 3.992, '3.992 ms'], ['speed/x/native_frames_per_second', 274.4, '274.4/s'], ['speed/x/sim_seconds_per_wall_second', 0.6861, '0.6861×'],
    ['validation/goop/a/stretch_rms_percent_mean', 35.56, '35.56 %'], ['rollout/batch_size', 1, '1'], ['eval/scene_count', 1924, '1,924'], ['rollout/render_fps', 60, '60 fps'],
    ['train/total_seconds', 7380, '2h03m'], ['train/loss', 0.069, '0.069'], ['train/step_seconds', 0.25, '250.0 ms']];
  for (const [key, value, want] of units) check(`unit ${key} → ${want} (got ${m.formatMetric(key, value)})`, m.formatMetric(key, value) === want);
  const sections = m.valueSections(['validation/goop/post/post_max', 'validation/goop/post/min', 'validation/count', 'validation/sand/post/max']);
  check('values split by repeated path, plain keys first', JSON.stringify(sections.map((s) => [s.path, s.items.map((i) => i.leaf)])) === '[["",["count"]],["goop/post",["max","min"]],["sand/post",["max"]]]');
  const counted = new Map();
  m.mergeAggregate(counted, [{ run_id: 'e', n: 5, last_id: 3, last_step: 1, steps: 2 }]);
  m.mergeAggregate(counted, [{ run_id: 'e', n: 1, last_id: 4, last_step: 1, steps: 1 }]);
  check('distinct steps never shrink', counted.get('e').steps === 2);
  const grid = m.valueLayout(['v/goop/post/post_a', 'v/goop/post/post_b', 'v/sand/post/post_a', 'v/sand/post/post_b', 'v/count', 'v/x/only/z']);
  check('sections differing only in their first part become a table', JSON.stringify(grid.map((b) => [b.type, b.path, b.columns || b.items.map((i) => i.leaf)])) === '[["list","",["count"]],["matrix","post",["goop","sand"]],["list","x/only",["z"]]]' && grid[1].rows.map((r) => r.leaf).join() === 'a,b');
  check('no tables when comparing', m.valueLayout(['v/goop/post/a', 'v/sand/post/a'], { matrix: false }).every((b) => b.type === 'list'));
  const prog = m.progressOf({ lastStep: 500, config: { runs_meta: { total_steps: 1000 } } }, { marks: [{ step: 400, at: now - 100e3 }, { step: 500, at: now }] }, now, true);
  check('progress and ETA from the recent step rate', prog.fraction === 0.5 && Math.round(prog.eta.ms) === 500e3);
  check('no progress without total_steps', m.progressOf({ lastStep: 5, config: {} }, null, now) === null);
  check('day labels', m.dayLabel(now, now) === 'TODAY' && m.dayLabel(now - 86400e3, now) === 'YESTERDAY');
  check('an idle week opens the week before the newest run', m.openSince([now - 20 * 86400e3], now) < now - 20 * 86400e3 && m.openSince([now - 3600e3], now) > now - 8 * 86400e3);
  const cd = m.newRunData();
  m.ingestRows(cd, [
    { id: 1, step: 100, timestamp: iso(30e3), metrics: { 'spectra/energy': { _type: 'runs.curve', v: 1, x: [1, 2, 4], y: [1, null, .1], x_label: 'k', x_scale: 'log' } } },
    { id: 2, step: 300, timestamp: iso(20e3), metrics: { 'spectra/energy': { _type: 'runs.curve', v: 1, y: [3, 2] } } },
    { id: 3, step: 200, timestamp: iso(10e3), metrics: { 'spectra/energy': { _type: 'runs.curve', v: 1, y: [5] } } },
  ]);
  const recs = cd.curves.get('spectra/energy');
  check('curves are kept per step in order, not as media or scalars', recs.map((r) => r.step).join() === '100,200,300' && !cd.media.length && !cd.series.has('spectra/energy'));
  check('curve points keep gaps and default x', recs[0].points[1].value === null && recs[0].xScale === 'log' && recs[2].points[1].step === 1 && recs[2].xLabel === 'index');
  check('a chosen step shows the record at or before it', m.recordAt(recs, 250).step === 200 && m.recordAt(recs, 50).step === 100 && m.recordAt(recs, null).step === 300);
  check('curves become tiles in their group', JSON.stringify(m.metricGroups([cd])) === '[{"name":"spectra","charts":["spectra/energy"],"values":[]}]');
  check('config flattening hides internals', JSON.stringify(m.flattenConfig({ seed: 1, _Command: 'x', runs_meta: {}, runs_slurm: { job_id: '7' } })) === '{"seed":1,"runs_slurm.job_id":"7"}');
  return fail;
}"""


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
                browser = playwright.chromium.launch(executable_path=str(CHROME), headless=True, args=['--no-sandbox', '--disable-background-networking'])
            errors = []

            def open_page(width, height, hash=''):
                context = browser.new_context(viewport={'width': width, 'height': height}, is_mobile=width < 600, has_touch=width < 600)
                page = context.new_page()
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(base + hash, wait_until='networkidle')
                page.get_by_text('DEMO · SIMULATED DATA').wait_for()
                return page

            # Desktop: list beside the detail, following the newest live run.
            page = open_page(1440, 900)
            failed = page.evaluate(MODEL_CHECKS)
            assert not failed, failed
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
            page.locator('.tile-plot').first.wait_for()
            # A small SYSTEM panel: one line per GPU, then CPU and RAM.
            page.locator('[data-group="@system"] .sys-row').nth(2).wait_for()
            assert [n.strip() for n in page.locator('[data-group="@system"] .sys-name').all_text_contents()] == ['GPU0', 'CPU', 'RAM']
            assert 'SAMPLED' in page.locator('[data-group="@system"] .group-meta').text_content()
            # Simulated media loads, and the followed run keeps logging while the page is open.
            page.locator('[data-group="@media"]').scroll_into_view_if_needed()
            page.wait_for_function("() => { const imgs = [...document.querySelectorAll('.media-item img')]; return imgs.length >= 2 && imgs.every((img) => img.complete && img.naturalWidth > 0); }")
            step = page.locator('.d-stats dd').first.text_content()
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
            page.wait_for_timeout(1200)  # the list redraws every second; focus stays on the same run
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
        print(f'PASS ({ENGINE}): live view model, desktop follow/select/compare/filter/zoom and phone navigation')
    finally:
        server.shutdown()


if __name__ == '__main__':
    main()
