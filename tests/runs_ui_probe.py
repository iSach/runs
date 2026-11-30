#!/usr/bin/env python3
"""Probe the installed Trackio API through its CLI using disposable data."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path.home() / '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux-arm64/chrome-headless-shell'

with tempfile.TemporaryDirectory(prefix='runs-m0-probe-') as tmp:
    env = os.environ.copy()
    for key in ('TRACKIO_SPACE_ID', 'TRACKIO_FRONTEND_DIR', 'TRACKIO_SERVER_URL', 'TRACKIO_WRITE_TOKEN', 'TRACKIO_WEBHOOK_URL'):
        env.pop(key, None)
    env.update(TRACKIO_DIR=tmp, BROWSER='/bin/true', TRACKIO_WRITE_TOKEN='synthetic-local-test-token')
    producer = """import trackio
for n in (1, 2):
 trackio.init(project='m0-fixture',name='same-name',config={'synthetic':True,'seed':n},auto_log_cpu=False,auto_log_gpu=False)
 trackio.log({'train/loss':n,'val/loss':n+.1},step=n)
 if n == 1: trackio.alert('Synthetic warning','Probe only')
 trackio.finish()
import os
from agent.runs_init import runs_init
os.environ.update(RUNS_CLUSTER='demo-cluster',SLURM_JOB_ID='741')
run = runs_init(project='m0-fixture',name='agent-smoke',config={},total_steps=100,primary_metric='train/loss',auto_log_cpu=False,auto_log_gpu=False)
run.log_system({'gpu/0/utilization':42.0,'gpu/0/allocated_memory':3.0,'gpu/0/total_memory':8.0,'cpu/utilization':55.0})
trackio.log({'train/loss':0.5},step=1)
trackio.finish()
"""
    subprocess.run([sys.executable, '-c', producer], cwd=ROOT, env=env, check=True, stdout=subprocess.DEVNULL, timeout=30)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    env['GRADIO_SERVER_PORT'] = str(port)
    url = f'http://127.0.0.1:{port}'
    server = subprocess.Popen([str(ROOT / '.venv/bin/trackio'), 'show', '--frontend', './runs-ui', '--host', '127.0.0.1'], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(150):
            try:
                if httpx.get(url + '/', timeout=.5, trust_env=False).is_success:
                    break
            except httpx.HTTPError:
                pass
            if server.poll() is not None:
                raise RuntimeError('Trackio CLI exited before serving the frontend')
            time.sleep(.1)
        else:
            raise RuntimeError('Trackio did not start')
        fake_bin = Path(tmp) / 'fake-bin'
        fake_bin.mkdir()
        for name, body in [('squeue', "printf '741|RUNNING|None|00:01|1:00:00|2026-11-02T12:00:00\\n'"), ('sacct', ':')]:
            path = fake_bin / name
            path.write_text('#!/bin/sh\n' + body + '\n')
            path.chmod(0o700)
        agent_env = env.copy()
        agent_env.update(PATH=str(fake_bin) + os.pathsep + env['PATH'], TRACKIO_DIR=str(Path(tmp) / 'agent-client'), TRACKIO_SERVER_URL=url, RUNS_CLUSTER='demo-cluster')
        subprocess.run([sys.executable, str(ROOT / 'agent/runs_slurm_agent.py')], cwd=ROOT, env=agent_env, check=True, stdout=subprocess.DEVNULL, timeout=45)
        with httpx.Client(base_url=url, timeout=5, trust_env=False) as client:
            observed = client.post('/api/get_logs', json={'project':'_runs_sched','run':'demo-cluster'}).json()['data']
            assert observed and observed[-1]['job/741/state'] == 2 and observed[-1]['agent/observed_unix'] > 0
            training = client.post('/api/get_logs', json={'project':'m0-fixture','run':'agent-smoke'}).json()['data']
            assert any(row.get('_event/attempt') == 1 and row.get('_attempt/job_id') == 741 for row in training)
            systems = client.post('/api/get_system_logs', json={'project':'m0-fixture','run':'agent-smoke'}).json()['data']
            assert any(row.get('gpu/0/utilization') == 42.0 for row in systems)
            print('Verified Trackio system log row keys:', sorted(systems[-1]))
        for name, payload in [
            ('get_all_projects', {}), ('get_runs_for_project', {'project': 'm0-fixture'}),
            ('get_run_summary', {'project': 'm0-fixture', 'run': 'same-name'}),
            ('get_run_configs', {'project': 'm0-fixture'}),
            ('get_metrics_for_run', {'project': 'm0-fixture', 'run': 'same-name'}),
            ('get_metric_values', {'project': 'm0-fixture', 'run': 'same-name', 'metric_name': 'train/loss'}),
            ('get_logs', {'project': 'm0-fixture', 'run': 'same-name'}),
            ('get_alerts', {'project': 'm0-fixture'}),
        ]:
            response = subprocess.check_output(['curl', '--fail', '--silent', '--show-error', '--max-time', '5', '-H', 'Content-Type: application/json', '-d', json.dumps(payload), url + '/api/' + name], text=True, timeout=8)
            data = json.loads(response)['data']
            if name == 'get_runs_for_project':
                duplicate = [r for r in data if r['name'] == 'same-name']
                assert len(duplicate) == 2 and len({r['id'] for r in duplicate}) == 2
            print(json.dumps({'endpoint': name, 'request': payload, 'data': data}, separators=(',', ':')))
        if not CHROME.exists():
            raise RuntimeError('Local Chromium is unavailable for the browser test')
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(CHROME) if CHROME.exists() else None, headless=True, args=['--no-sandbox', '--disable-background-networking'])
            page = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(url + '/classic.html?demo=1', wait_until='networkidle')
            page.get_by_text('DEMO · SYNTHETIC').wait_for()
            assert page.locator('.run-link').count() == 16
            if os.environ.get('RUNS_TEST_SCREENSHOTS'):
                page.screenshot(path=str(Path(os.environ['RUNS_TEST_SCREENSHOTS']) / 'overview-phone.png'), full_page=True)
            page.get_by_label('Change theme').click()
            page.get_by_label('Change theme').click()
            assert page.locator('html').get_attribute('data-theme') == 'dark'
            if os.environ.get('RUNS_TEST_SCREENSHOTS'):
                folder = Path(os.environ['RUNS_TEST_SCREENSHOTS'])
                page.screenshot(path=str(folder / 'overview-phone-dark.png'), full_page=True)
                gray = page.add_style_tag(content='html { filter: grayscale(1) !important; }')
                page.screenshot(path=str(folder / 'overview-phone-grayscale.png'), full_page=True)
                gray.evaluate('(element) => element.remove()')
            page.get_by_label('Change row density').click()
            assert page.locator('html').get_attribute('data-density') == 'comfy'
            page.get_by_role('button', name='STALE').click()
            assert page.locator('.run-link').count() == 1
            page.get_by_role('button', name='STALE').click()
            page.get_by_label('Search runs').fill('training-seed-01')
            assert page.locator('.run-link').count() == 1
            page.get_by_label('Search runs').fill('')
            page.get_by_role('button', name='SELECT', exact=True).click()
            page.get_by_label('Select training-seed-01').click()
            assert page.get_by_text('1 SELECTED · PICK 2–4').is_visible()
            page.get_by_label('Select training-seed-02').click()
            page.get_by_role('link', name='COMPARE →').click()
            page.get_by_text('COMPARE · 2 RUNS').wait_for(timeout=5000)
            assert page.locator('.compare-list > div').count() == 2
            if os.environ.get('RUNS_TEST_SCREENSHOTS'):
                page.screenshot(path=str(Path(os.environ['RUNS_TEST_SCREENSHOTS']) / 'compare-phone.png'), full_page=True)
            compare_url = page.url
            page.reload(wait_until='networkidle')
            assert page.url == compare_url and page.locator('.compare-list > div').count() == 2
            page.get_by_role('link', name='‹ RUNS').click()
            page.locator('.run-link').first.click()
            page.locator('.chart-plot').wait_for()
            if os.environ.get('RUNS_TEST_SCREENSHOTS'):
                page.screenshot(path=str(Path(os.environ['RUNS_TEST_SCREENSHOTS']) / 'run-phone.png'), full_page=True)
            page.locator('.chart-plot').scroll_into_view_if_needed()
            box = page.locator('.chart-plot').bounding_box()
            page.touchscreen.tap(box['x'] + box['width'] * .55, box['y'] + box['height'] * .5)
            assert 'step=' in page.url
            page.touchscreen.tap(box['x'] + box['width'] * .55, box['y'] + box['height'] * .5)
            assert 'step=' in page.url
            page.get_by_role('button', name='CLEAR ×').click()
            assert 'step=' not in page.url
            cdp = page.context.new_cdp_session(page)
            start_x, start_y = box['x'] + box['width'] * .3, box['y'] + box['height'] * .5
            cdp.send('Input.dispatchTouchEvent', {'type':'touchStart','touchPoints':[{'x':start_x,'y':start_y}]})
            cdp.send('Input.dispatchTouchEvent', {'type':'touchMove','touchPoints':[{'x':start_x + 45,'y':start_y + 1}]})
            cdp.send('Input.dispatchTouchEvent', {'type':'touchEnd','touchPoints':[]})
            assert 'step=' in page.url
            page.get_by_role('button', name='CLEAR ×').click()
            page.evaluate("() => { const spacer=document.createElement('div'); spacer.style.height='800px'; document.body.append(spacer); }")
            box = page.locator('.chart-plot').bounding_box()
            before_scroll = page.evaluate('window.scrollY')
            start_x, start_y = box['x'] + box['width'] * .5, box['y'] + box['height'] * .7
            cdp.send('Input.dispatchTouchEvent', {'type':'touchStart','touchPoints':[{'x':start_x,'y':start_y}]})
            cdp.send('Input.dispatchTouchEvent', {'type':'touchMove','touchPoints':[{'x':start_x + 1,'y':start_y - 70}]})
            cdp.send('Input.dispatchTouchEvent', {'type':'touchEnd','touchPoints':[]})
            page.wait_for_timeout(400)
            assert 'step=' not in page.url
            assert page.evaluate('window.scrollY') > before_scroll
            page.locator('.chart-plot').focus()
            page.keyboard.press('ArrowRight')
            assert 'step=' in page.url
            page.keyboard.press('Escape')
            assert 'step=' not in page.url
            page.locator('.chart-options > summary').click()
            page.get_by_role('button', name='EXPAND ⤢').click()
            assert page.locator('.chart-expanded').is_visible()
            page.get_by_role('button', name='CLOSE ×').click()
            page.set_viewport_size({'width': 1440, 'height': 900})
            assert page.locator('.desktop-sidebar').is_visible()
            if os.environ.get('RUNS_TEST_SCREENSHOTS'):
                page.screenshot(path=str(Path(os.environ['RUNS_TEST_SCREENSHOTS']) / 'run-desktop.png'), full_page=True)
            page.goto(url + '/classic.html', wait_until='networkidle')
            page.get_by_text('EXPERIMENT MONITOR').wait_for()
            assert page.locator('.run-link').count() == 3
            assert page.locator('.run-link[aria-label*="agent-smoke, RUN"]').count() == 1
            page.route('**/api/**', lambda route: route.abort())
            page.reload(wait_until='networkidle')
            page.get_by_text('OFFLINE SNAPSHOT').wait_for(timeout=5000)
            assert page.locator('.run-link').count() == 3
            page.unroute('**/api/**')
            result = page.evaluate('''async () => {
                const {mountChart} = await import('/js/ui/chart.js');
                const points = Array.from({length: 100000}, (_,step) => ({step,value:Math.sin(step/1000)+2}));
                const host=document.createElement('div'); document.body.append(host);
                const start = performance.now();
                mountChart(host,{series:[{name:'a',metric:'loss',slot:0,points},{name:'b',metric:'loss',slot:1,points}]});
                const mounted = performance.now();
                const plot=host.querySelector('.chart-plot');
                for (let i=0;i<20;i++) plot.dispatchEvent(new PointerEvent('pointermove',{pointerType:'mouse',clientX:100+i}));
                const paths=host.querySelectorAll('.chart-line').length;
                const result={paths, mountMs:Math.round(mounted-start), twentyMovesMs:Math.round(performance.now()-mounted)};
                host.remove(); return result;
            }''')
            assert result['paths'] >= 2
            print('Synthetic 2 x 100k chart browser measurement:', result)
            overview_time = page.evaluate('''async () => {
                const {overview}=await import('/js/views/overview.js');
                const fixture=await (await fetch('/fixtures/demo.json')).json();
                const base=Object.entries(fixture.projects).filter(([name])=>!name.startsWith('_')).flatMap(([project,rows])=>rows.map(r=>({...r,project,cluster:r.config.runs_slurm.cluster,jobId:r.config.runs_slurm.job_id,now:Date.parse(fixture.generated_at),derived:{state:'run',code:'RUN',lastStep:r.logs.at(-1)?.step??null,lastLogAt:Date.parse(r.logs.at(-1)?.timestamp)||null}})));
                const runs=Array.from({length:50},(_,i)=>({...base[i%base.length],id:String(i),key:String(i)}));
                const state={status:'',project:'',query:'',value:'val',selecting:false,compare:[],density:'compact'};
                const store={demo:true,offline:false,config:{},data:{projects:Object.keys(fixture.projects),scheduler:{},snapshotAt:Date.parse(fixture.generated_at)}};
                const start=performance.now(), html=overview(runs,state,store), host=document.createElement('div');
                host.innerHTML=html; document.body.append(host); const elapsed=performance.now()-start; host.remove(); return Math.round(elapsed);
            }''')
            print('Synthetic 50-run overview browser measurement:', overview_time, 'ms')
            assert not errors, errors
            browser.close()
        print('PASS: CLI serves the frontend; phone-sized demo and live API probe render without page errors')
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
