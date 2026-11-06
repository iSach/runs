import { baselineRun, baselineTable } from './baseline.js';
import { metricDefinition } from './metrics.js';
import { mountWorkspace } from './ui/workspace.js';
import { mountPreviews } from './previews.js';
import { createApi } from './api.js';
import { Store } from './store.js';
import { overview } from './views/overview.js';
import { runView, metricChoices, selectedRunMetric } from './views/run.js';
import { compareView, compareMetric, activeCompareMetric } from './views/compare.js';
import { fleetView } from './views/fleet.js';
import { queueView } from './views/queue.js';
import { costView } from './views/cost.js';
import { mountChart, ema } from './ui/chart.js';
import { reconcileMetric } from './derive.js';
import { checkpoints, childrenOf, lineageOf, parentOf, runMeta } from './lineage.js';
import { metricRows, escapeHtml as e } from './ui/helpers.js';
import { route } from './router.js';
import { formatValue } from './format.js';

const demo = new URLSearchParams(location.search).get('demo') === '1';
// The authenticated preview is mounted beneath /preview/, while the existing
// browser-only Trackio read endpoints remain at /api/ on the same origin.
const api = createApi({ demo, apiBase: location.pathname.startsWith('/preview/') ? '/api/' : './api/' });
let config = {};
try { const response = await fetch('./runs.config.json'); if (response.ok) config = await response.json(); } catch { /* defaults */ }
const store = new Store(api, { demo, config });
const root = document.getElementById('app');
const workspace = mountWorkspace({preferences:store.preferences,store,onChange:() => render(),currentHash:() => location.hash || '#/'});
const previews = mountPreviews({root,api,demo,setParams,currentRun:() => { const r = route(); return r.parts[0] === 'run' ? store.models().find((run) => run.project === r.parts[1] && (r.params.has('id') ? run.id === r.params.get('id') : run.name === r.parts[2])) : null; }});
for (const button of document.querySelectorAll('[data-open-workspace]')) button.addEventListener('click',() => { document.getElementById('more-sheet').close(); workspace.open(state.project); });
const seriesCache = new Map();
const panels = new Map();
let chartPointerActive = false, renderDeferred = false;
let sidebarScroll = 0;
try { sidebarScroll = Number(sessionStorage.getItem('runs.sidebarScroll')) || 0; } catch { /* optional restoration */ }
const compareKey = demo ? 'runs.compare.demo' : 'runs.compare';
function getCompare() { try { const saved = JSON.parse(localStorage.getItem(compareKey)); return Array.isArray(saved) ? saved : []; } catch { return []; } }
function saved(key, fallback) { try { return localStorage.getItem(key) || fallback; } catch { return fallback; } }
const initial = route().parts.length ? new URLSearchParams() : route().params;
const state = { status: initial.get('status') || '', project: initial.get('project') || '', query: initial.get('q') || '', value: initial.get('value') || 'project', selecting: false, compare: getCompare(), theme: saved('runs.theme','system'), density: saved('runs.density','compact') };
function applyPreferences() { if (state.theme === 'system') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = state.theme; document.documentElement.dataset.density = state.density; }
applyPreferences();
function saveCompare() { try { localStorage.setItem(compareKey, JSON.stringify(state.compare)); } catch { /* optional persistence */ } }
function toggleCompare(key) {
  const existing = state.compare.findIndex((r) => r.key === key);
  if (existing >= 0) state.compare.splice(existing, 1);
  else if (state.compare.length < 4 && store.models().some((r) => r.key === key)) state.compare.push({ key, slot: [0,1,2,3].find((n) => !state.compare.some((r) => r.slot === n)) });
  saveCompare();
  if (route().parts[0] === 'compare') setParams({ runs: compareLink() }, false);
}
function compareLink() { return state.compare.map(({key,slot}) => { const [project,id] = JSON.parse(key); return `${encodeURIComponent(project)}:${encodeURIComponent(id)}:${slot}`; }).join(','); }
function loadCompareLink(params) {
  if (!params.has('runs')) return;
  const entries = params.get('runs').split(',').filter(Boolean).slice(0, 4);
  try { state.compare = entries.map((entry, index) => { const [project,id,slot] = entry.split(':').map(decodeURIComponent); const n = Number(slot); return {key:JSON.stringify([project,id]), slot:Number.isInteger(n) && n >= 0 && n < 4 ? n : index}; }); saveCompare(); } catch { /* retain local selection */ }
}
function setParams(changes, redraw = true) {
  const { parts, params } = route();
  for (const [key, value] of Object.entries(changes)) { if (value === null || value === undefined || value === '') params.delete(key); else params.set(key, String(value)); }
  history.replaceState(null, '', `${location.pathname}${location.search}#/${parts.map(encodeURIComponent).join('/')}${params.size ? `?${params}` : ''}`);
  if (redraw) render();
}
function saveOverviewParams() { if (!route().parts.length) setParams({status:state.status,project:state.project,q:state.query,value:state.value === 'project' ? null : state.value},false); }
function requestSeries(run, metric) {
  const key = JSON.stringify([run.project, run.id, metric]);
  if (!seriesCache.has(key)) {
    const entry = { points: metricRows(run, metric), superseded:run.history?.superseded?.[metric] || [], loading: true }; seriesCache.set(key, entry);
    api.getMetricValues(run.project, run.name, metric, run.id).then((points) => { const result = reconcileMetric(points, run.logs.filter((row) => row['_event/attempt'])); Object.assign(entry,result); entry.loading = false; if (seriesCache.get(key) === entry) render(); }).catch(() => { entry.loading = false; entry.error = true; if (seriesCache.get(key) === entry) render(); });
  }
  return seriesCache.get(key);
}
function chartSeries(entries, params) {
  const hidden = new Set((params.get('hidden') || '').split(',').filter(Boolean).map(Number));
  return entries.filter((item) => !hidden.has(item.slot)).map(({ run, key, label, slot, entry }) => ({
    name: label || run?.name || key, metric: key, unit: run ? metricDefinition(run,key).unit || '' : '', direction:run ? metricDefinition(run,key).direction : null, slot, superseded:entry.superseded || [],
    points: params.get('smooth') === '1' && /(^train\/|^loss$)/i.test(key) ? ema(entry.points) : entry.points,
  }));
}
function showSeriesSettings(entries, params) {
  const settings = root.querySelector('.settings');
  if (!settings) return;
  const hidden = new Set((params.get('hidden') || '').split(',').filter(Boolean).map(Number));
  settings.insertAdjacentHTML('beforeend', `<div>SHOW ${entries.map(({run,key,slot}) => `<button data-series="${slot}" aria-pressed="${!hidden.has(slot)}">${hidden.has(slot) ? '□' : '■'} ${e(run?.name || key)}</button>`).join('')}</div>`);
}
function drawRunChart(run, params, allRuns) {
  const selected = selectedRunMetric(run,params.get('m'));
  const useLineage = params.get('lineage') === '1';
  const family = useLineage ? lineageOf(run,allRuns) : [];
  const root = family[0], forkSteps = family.slice(1).map((item) => runMeta(item).parent?.step).filter(Number.isFinite);
  const forkStep = parentOf(run,allRuns) ? runMeta(run).parent?.step : childrenOf(run,allRuns)[0] ? runMeta(childrenOf(run,allRuns)[0]).parent?.step : null;
  const keys = selected.id === 'loss' ? [...new Set([selected.key, run.logs.some((row) => Number.isFinite(row['train/loss'])) ? 'train/loss' : null].filter(Boolean))] : [selected.key];
  const entries = useLineage ? family.map((member,slot) => { const key = (metricChoices(member).find((item) => item.id === selected.id) || metricChoices(member)[0]).key; return {run:member,key,slot,entry:requestSeries(member,key)}; }) : keys.map((key, i) => ({ run, key, label:key, slot: i, entry: requestSeries(run, key) }));
  const host = document.getElementById('chart-host');
  if (!host) return;
  const notice = document.getElementById('chart-notice');
  if (notice) notice.textContent = entries.some((x) => x.entry.error) ? 'Full history unavailable · showing cached samples' : entries.some((x) => x.entry.loading) ? 'Loading full history…' : entries.some((x) => x.entry.uncertain && x.entry.superseded?.length) ? 'Overwritten values use server receipt order; equal timestamps can be ambiguous.' : '';
  const chosen = params.get('step');
  showSeriesSettings(entries, params);
  const summary = host.closest('.chart-card')?.querySelector('.metric-summary');
  const selectedEntry = entries.find((item) => item.key === selected.key && (!item.run || item.run.key === run.key))?.entry;
  if (summary && selectedEntry) {
    const points = selectedEntry.points, direction = summary.dataset.bestDirection;
    const best = points.length && direction ? points.reduce((value,point) => direction === 'max' ? Math.max(value,point.value) : Math.min(value,point.value),points[0].value) : null;
    summary.innerHTML = `<span>LATEST <strong>${formatValue(points.at(-1)?.value)}</strong></span>${best !== null ? `<span>${selectedEntry.loading || selectedEntry.error ? 'SAMPLED ' : ''}${e(direction.toUpperCase())} <strong>${formatValue(best)}</strong></span>` : ''}`;
  }
  const showSuperseded = params.get('ghost') === '1' || (params.get('ghost') === null && matchMedia('(min-width: 1024px)').matches);
  const series = chartSeries(entries, params).map((item) => useLineage && root && item.slot === 0 && forkSteps.length ? {...item,points:item.points.filter((p) => p.step <= Math.max(...forkSteps))} : item);
  mountChart(host, { series, selectedStep: chosen === null ? null : Number(chosen), scale: params.get('y') || 'auto', range: Number(params.get('range') || 1), showSuperseded, checkpointSteps:checkpoints(run.logs).points.map((p) => p.step), resumedSteps:(run.history?.attempts || []).map((a) => a.resumeStep).filter(Number.isFinite), forkStep:useLineage ? forkStep : null, onSelect: (step) => setParams({step}, false) });
}
function drawCompareChart(runs, params) {
  const selected = activeCompareMetric(runs,params);
  const entries = runs.map((run) => ({ run, key: compareMetric(run, selected), slot: state.compare.find((p) => p.key === run.key)?.slot ?? 0 })).map((item) => ({...item, entry:requestSeries(item.run,item.key)}));
  const host = document.getElementById('chart-host');
  if (!host) return;
  const notice = document.getElementById('chart-notice');
  if (notice) notice.textContent = entries.some((x) => x.entry.error) ? 'Full history unavailable · showing cached samples' : entries.some((x) => x.entry.loading) ? 'Loading full history…' : '';
  const units = new Set(entries.map((item) => metricDefinition(item.run,item.key).unit));
  if (notice && !entries.some((x) => x.entry.error || x.entry.loading) && (units.has(null) || units.size > 1)) notice.textContent = 'Raw overlay · units unknown or different. Check the baseline assessment below.';
  const chosen = params.get('step');
  showSeriesSettings(entries, params);
  mountChart(host, { series: chartSeries(entries, params), selectedStep: chosen === null ? null : Number(chosen), scale:params.get('y') || 'auto', range:Number(params.get('range') || 1), onSelect:(step) => { setParams({step},false); updateBaseline(route().params); } });
  function updateBaseline(currentParams) { const table = document.getElementById('baseline-host'); if (table) table.innerHTML = baselineTable(entries,baselineRun(runs,currentParams.get('baseline'),state.compare),currentParams,state.compare); }
  updateBaseline(params);
}
function desktopLayout(runs) {
  const content = root.innerHTML;
  root.innerHTML = `<div class="desktop-layout"><aside class="desktop-sidebar">${overview(runs,state,store)}</aside><div class="desktop-content">${content}</div></div>`;
}
function addOfflineBanner() {
  if (store.offline) root.insertAdjacentHTML('afterbegin', `<div class="offline hatch">OFFLINE · snapshot ${e(new Date(store.data.snapshotAt).toLocaleTimeString())} · ages as of snapshot <button data-action="retry">RETRY</button></div>`);
}
function render() {
  if (chartPointerActive) { renderDeferred = true; return; }
  renderDeferred = false;
  const r = route(), runs = store.models();
  const sidebar = root.querySelector('.desktop-sidebar');
  if (sidebar) sidebarScroll = sidebar.scrollTop;
  state.activeKey = r.parts[0] === 'run' ? runs.find((run) => run.project === r.parts[1] && (r.params.get('id') ? run.id === r.params.get('id') : run.name === r.parts[2]))?.key : null;
  const oldPage = root.dataset.pageKey;
  if (oldPage) for (const panel of root.querySelectorAll('details[data-panel]')) panels.set(`${oldPage}:${panel.dataset.panel}`,panel.open);
  const pageKey = JSON.stringify([r.parts,r.params.get('id')]);
  root.dataset.pageKey = pageKey;
  document.body.classList.toggle('selecting',state.selecting);
  const currentPage = ['compare','fleet','queue','cost'].includes(r.parts[0]) ? r.parts[0] : '';
  for (const link of document.querySelectorAll('.bottom-nav a, .more-sheet a')) { if (link.getAttribute('href') === `#/${currentPage}`) link.setAttribute('aria-current','page'); else link.removeAttribute('aria-current'); }
  const more = document.getElementById('more-button');
  if (['fleet','queue','cost'].includes(currentPage)) more.setAttribute('aria-current','page'); else more.removeAttribute('aria-current');
  const focused = document.activeElement?.id === 'search', position = focused ? document.activeElement.selectionStart : null;
  const chartFocused = document.activeElement?.classList?.contains('chart-plot');
  const focusedControl = ['run-metric','compare-metric','baseline-run','chart-range','chart-scale'].includes(document.activeElement?.id) ? document.activeElement.id : null;
  if (store.loading) root.innerHTML = '<div class="loading">SYNCING EXPERIMENTS…</div>';
  else if (!store.data) root.innerHTML = '<div class="empty">Unable to load data. <button data-action="retry">RETRY</button></div>';
  else if (!r.parts.length) {
    if (matchMedia('(min-width: 1024px)').matches) { root.innerHTML = '<div class="empty detail-placeholder hatch">Select a run</div>'; desktopLayout(runs); }
    else root.innerHTML = overview(runs, state, store);
  }
  else if (r.parts[0] === 'run') {
    const run = runs.find((item) => item.project === r.parts[1] && (r.params.get('id') ? item.id === r.params.get('id') : item.name === r.parts[2]));
    if (!run) root.innerHTML = '<div class="empty"><a href="#/">‹ RUNS</a><p>Run not found in the current snapshot.</p></div>';
    else {
      root.innerHTML = runView(run, r.params, state.compare.some((item) => item.key === run.key), runs);
      addOfflineBanner();
      desktopLayout(runs);
      root.querySelector('.chart-card').insertAdjacentHTML('beforeend', '<div id="chart-notice" class="t-label"></div>');
      if (r.params.get('x') === '1') {
        const card = root.querySelector('.chart-card');
        card.classList.add('chart-expanded');
        card.insertAdjacentHTML('afterbegin', `<div class="expanded-head"><strong>${e(run.name)}</strong><button data-action="expand">CLOSE ×</button></div>`);
        if (!card.querySelector('.settings')) card.insertAdjacentHTML('beforeend', `<div class="settings"><label>RANGE <select id="chart-range"><option value="1">ALL</option><option value="0.5" ${r.params.get('range') === '0.5' ? 'selected' : ''}>LAST 50%</option><option value="0.2" ${r.params.get('range') === '0.2' ? 'selected' : ''}>LAST 20%</option></select></label><label>Y AXIS <select id="chart-scale"><option value="auto">AUTO</option><option value="lin" ${r.params.get('y') === 'lin' ? 'selected' : ''}>LINEAR</option><option value="log" ${r.params.get('y') === 'log' ? 'selected' : ''}>LOG</option></select></label></div>`);
      }
      for (const panel of root.querySelectorAll('details[data-panel]')) { const key = `${pageKey}:${panel.dataset.panel}`; if (panels.has(key)) panel.open = panels.get(key); }
      drawRunChart(run, r.params, runs);
      previews.render(run,r.params);
    }
  } else if (r.parts[0] === 'cost') {
    root.innerHTML = costView(runs,store,r.params);
    addOfflineBanner(); desktopLayout(runs);
  } else if (r.parts[0] === 'queue') {
    root.innerHTML = queueView(runs,store);
    addOfflineBanner(); desktopLayout(runs);
  } else if (r.parts[0] === 'fleet') {
    root.innerHTML = fleetView(runs);
    addOfflineBanner(); desktopLayout(runs);
  } else if (r.parts[0] === 'compare') {
    const selectedRuns = state.compare.map((pick) => runs.find((run) => run.key === pick.key)).filter(Boolean);
    if (!r.params.has('runs')) setParams({runs:compareLink()},false);
    const baseline = baselineRun(selectedRuns,r.params.get('baseline'),state.compare);
    if (baseline && r.params.get('baseline') !== baseline.key) { r.params.set('baseline',baseline.key); setParams({baseline:baseline.key},false); }
    root.innerHTML = compareView(selectedRuns, r.params, state.compare);
    addOfflineBanner();
    desktopLayout(runs);
    if (r.params.get('x') === '1') {
      const card = root.querySelector('.chart-card'); card.classList.add('chart-expanded');
      card.insertAdjacentHTML('afterbegin', `<div class="expanded-head"><strong>COMPARE · ${selectedRuns.length} RUNS</strong><button data-action="expand">CLOSE ×</button></div>`);
      card.insertAdjacentHTML('beforeend', `<div class="settings"><label>RANGE <select id="chart-range"><option value="1">ALL</option><option value="0.5" ${r.params.get('range') === '0.5' ? 'selected' : ''}>LAST 50%</option><option value="0.2" ${r.params.get('range') === '0.2' ? 'selected' : ''}>LAST 20%</option></select></label><label>Y AXIS <select id="chart-scale"><option value="auto">AUTO</option><option value="lin" ${r.params.get('y') === 'lin' ? 'selected' : ''}>LINEAR</option><option value="log" ${r.params.get('y') === 'log' ? 'selected' : ''}>LOG</option></select></label></div>`);
    }
    drawCompareChart(selectedRuns, r.params);
  } else root.innerHTML = '<div class="empty"><a href="#/">‹ RUNS</a><p>Page not found.</p></div>';
  if (focused) { const input = document.getElementById('search'); input?.focus(); if (position !== null) input?.setSelectionRange(position, position); }
  if (chartFocused) root.querySelector('.chart-plot')?.focus({preventScroll:true});
  if (focusedControl) document.getElementById(focusedControl)?.focus({preventScroll:true});
  const newSidebar = root.querySelector('.desktop-sidebar');
  if (newSidebar) newSidebar.scrollTop = sidebarScroll;
  document.getElementById('compare-count').textContent = state.compare.length ? ` ${state.compare.length}` : '';
}
root.addEventListener('click', (event) => {
  if (event.target.closest('.run-link')) { try { sessionStorage.setItem('runs.overviewScroll',String(window.scrollY)); } catch {} }
  const filter = event.target.closest('[data-filter]');
  if (filter) { state.status = state.status === filter.dataset.filter ? '' : filter.dataset.filter; saveOverviewParams(); render(); }
  const pick = event.target.closest('[data-pick]');
  if (pick) { toggleCompare(pick.dataset.pick); render(); }
  const metric = event.target.closest('[data-metric]');
  if (metric) setParams({ m: metric.dataset.metric });
  const action = event.target.closest('[data-action]')?.dataset.action;
  if (action === 'select') { state.selecting = !state.selecting; render(); }
  if (action === 'retry') store.refresh();
  if (action === 'clear') { state.query = ''; state.status = ''; state.project = ''; saveOverviewParams(); render(); }
  if (action === 'expand') setParams({ x: route().params.get('x') === '1' ? null : '1' });
  if (action === 'toggle-scale') { const current = route().params.get('y'); setParams({ y: current === 'lin' ? 'log' : current === 'log' ? null : 'lin' }); }
  if (action === 'toggle-config') setParams({ config: route().params.get('config') === 'all' ? null : 'all' });
  if (action === 'smooth') setParams({ smooth: route().params.get('smooth') === '1' ? null : '1' });
  if (action === 'superseded') { const current = route().params.get('ghost'); const shown = current === '1' || (current === null && matchMedia('(min-width: 1024px)').matches); setParams({ ghost:shown ? '0' : '1' }); }
  if (action === 'lineage') setParams({lineage:route().params.get('lineage') === '1' ? null : '1'});
  if (action === 'lineage-compare') {
    const r = route(), runs = store.models(), current = runs.find((item) => item.project === r.parts[1] && item.id === r.params.get('id'));
    if (current) { state.compare = lineageOf(current,runs).map((item,slot) => ({key:item.key,slot})); saveCompare(); const p = new URLSearchParams({runs:compareLink()}); if (r.params.has('step')) p.set('step',r.params.get('step')); if (r.params.has('m')) p.set('m',r.params.get('m')); location.hash = `#/compare?${p}`; }
  }
  if (action === 'copy-resume') { const button = event.target.closest('[data-command]'), status = document.getElementById('copy-status'); if (!navigator.clipboard) { if (status) status.textContent = ' Copy unavailable'; } else navigator.clipboard.writeText(button.dataset.command).then(() => { if (status) status.textContent = ' Copied'; }).catch(() => { if (status) status.textContent = ' Copy unavailable'; }); }
  const seriesToggle = event.target.closest('[data-series]');
  if (seriesToggle) { const hidden = new Set((route().params.get('hidden') || '').split(',').filter(Boolean)); const slot = seriesToggle.dataset.series; if (hidden.has(slot)) hidden.delete(slot); else hidden.add(slot); setParams({hidden:[...hidden].join(',') || null}); }
  const costPeriod = event.target.closest('[data-cost-period]');
  if (costPeriod) setParams({period:costPeriod.dataset.costPeriod});
  if (action === 'identical') setParams({ identical: route().params.get('identical') === '1' ? null : '1' });
  if (action === 'edit-compare') { state.selecting = true; location.hash = '#/'; }
  if (action === 'theme') { state.theme = state.theme === 'system' ? 'light' : state.theme === 'light' ? 'dark' : 'system'; try { localStorage.setItem('runs.theme',state.theme); } catch {} applyPreferences(); render(); }
  if (action === 'density') { state.density = state.density === 'compact' ? 'comfy' : 'compact'; try { localStorage.setItem('runs.density',state.density); } catch {} applyPreferences(); render(); }
});
root.addEventListener('pointerdown', (event) => { if (event.target.closest('.chart-plot')) chartPointerActive = true; });
for (const name of ['pointerup','pointercancel']) document.addEventListener(name, () => { if (chartPointerActive) { chartPointerActive = false; if (renderDeferred) requestAnimationFrame(render); } });
root.addEventListener('scroll', (event) => { if (event.target.classList?.contains('desktop-sidebar')) { sidebarScroll = event.target.scrollTop; try { sessionStorage.setItem('runs.sidebarScroll',String(sidebarScroll)); } catch {} } },true);
root.addEventListener('input', (event) => { if (event.target.id === 'search') { state.query = event.target.value; saveOverviewParams(); render(); } });
document.addEventListener('pointerdown', (event) => { if (!event.target.closest('.chart-card, .baseline-panel, .workspace-sheet, #more-sheet, #more-button, [data-open-workspace]')) document.getElementById('chart-host')?.dispatchEvent(new Event('chart-clear')); });
const moreSheet = document.getElementById('more-sheet');
document.getElementById('more-button').addEventListener('click', () => moreSheet.showModal());
document.getElementById('more-close').addEventListener('click', () => moreSheet.close());
moreSheet.addEventListener('click', (event) => { if (event.target.closest('a') || event.target === moreSheet) moreSheet.close(); });
matchMedia('(min-width: 1024px)').addEventListener('change', () => { if (moreSheet.open) moreSheet.close(); render(); });
root.addEventListener('change', (event) => {
  if (event.target.id === 'baseline-run') setParams({baseline:event.target.value});
  if (event.target.id === 'compare-metric') setParams({m:event.target.value});
  if (event.target.id === 'run-metric') setParams({m:event.target.value});
  if (event.target.id === 'project') { state.project = event.target.value; saveOverviewParams(); render(); }
  if (event.target.id === 'value') { state.value = event.target.value; saveOverviewParams(); render(); }
  if (event.target.id === 'chart-range') setParams({ range: event.target.value });
  if (event.target.id === 'chart-scale') setParams({ y: event.target.value });
});
window.addEventListener('hashchange', () => {
  const current = route();
  if (current.parts[0] === 'compare') { state.selecting = false; loadCompareLink(current.params); }
  if (!current.parts.length && current.params.size) { state.status = current.params.get('status') || ''; state.project = current.params.get('project') || ''; state.query = current.params.get('q') || ''; state.value = current.params.get('value') || 'project'; }
  render();
  if (current.parts.length) window.scrollTo(0,0);
  if (!current.parts.length) { try { requestAnimationFrame(() => window.scrollTo(0,Number(sessionStorage.getItem('runs.overviewScroll')) || 0)); } catch {} }
});
if (route().parts[0] === 'compare') loadCompareLink(route().params);
store.subscribe(() => { seriesCache.clear(); render(); });
store.start();
