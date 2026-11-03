import { createApi } from './api.js';
import { Store } from './store.js';
import { overview } from './views/overview.js';
import { runView, metricChoices } from './views/run.js';
import { mountChart } from './ui/chart.js';
import { metricRows, escapeHtml as e } from './ui/helpers.js';
import { route } from './router.js';

const demo = new URLSearchParams(location.search).get('demo') === '1';
const api = createApi({ demo });
let config = {};
try { const response = await fetch('./runs.config.json'); if (response.ok) config = await response.json(); } catch { /* defaults */ }
const store = new Store(api, { demo, config });
const root = document.getElementById('app');
const seriesCache = new Map();
function getCompare() { try { const saved = JSON.parse(localStorage.getItem('runs.compare')); return Array.isArray(saved) ? saved : []; } catch { return []; } }
const state = { status: '', project: '', query: '', value: 'val', selecting: false, compare: getCompare() };
function saveCompare() { try { localStorage.setItem('runs.compare', JSON.stringify(state.compare)); } catch { /* optional persistence */ } }
function toggleCompare(key) {
  const existing = state.compare.findIndex((r) => r.key === key);
  if (existing >= 0) state.compare.splice(existing, 1);
  else if (state.compare.length < 4 && store.models().some((r) => r.key === key)) state.compare.push({ key, slot: [0,1,2,3].find((n) => !state.compare.some((r) => r.slot === n)) });
  saveCompare();
}
function setParams(changes, redraw = true) {
  const { parts, params } = route();
  for (const [key, value] of Object.entries(changes)) { if (value === null || value === undefined || value === '') params.delete(key); else params.set(key, String(value)); }
  history.replaceState(null, '', `${location.pathname}${location.search}#/${parts.map(encodeURIComponent).join('/')}${params.size ? `?${params}` : ''}`);
  if (redraw) render();
}
function requestSeries(run, metric) {
  const key = JSON.stringify([run.project, run.id, metric]);
  if (!seriesCache.has(key)) {
    const entry = { points: metricRows(run, metric), loading: true }; seriesCache.set(key, entry);
    api.getMetricValues(run.project, run.name, metric, run.id).then((points) => { entry.points = points; entry.loading = false; if (seriesCache.get(key) === entry) render(); }).catch(() => { entry.loading = false; entry.error = true; if (seriesCache.get(key) === entry) render(); });
  }
  return seriesCache.get(key);
}
function drawRunChart(run, params) {
  const choices = metricChoices(run), selected = choices.find((m) => m.id === params.get('m')) || choices[0];
  const keys = selected.id === 'loss' ? [...new Set([selected.key, run.logs.some((row) => Number.isFinite(row['train/loss'])) ? 'train/loss' : null].filter(Boolean))] : [selected.key];
  const entries = keys.map((key, i) => ({ key, slot: i, entry: requestSeries(run, key) }));
  const host = document.getElementById('chart-host');
  if (!host) return;
  const notice = document.getElementById('chart-notice');
  if (notice) notice.textContent = entries.some((x) => x.entry.error) ? 'Full history unavailable · showing cached samples' : entries.some((x) => x.entry.loading) ? 'Loading full history…' : '';
  const chosen = params.get('step');
  mountChart(host, { series: entries.map(({ key, slot, entry }) => ({ name: key, metric: key, slot, points: entry.points })), selectedStep: chosen === null ? null : Number(chosen), scale: params.get('y') || 'auto', range: Number(params.get('range') || 1), onSelect: (step) => setParams({step}, false) });
}
function render() {
  const r = route(), runs = store.models();
  const focused = document.activeElement?.id === 'search', position = focused ? document.activeElement.selectionStart : null;
  if (store.loading) root.innerHTML = '<div class="loading">SYNCING EXPERIMENTS…</div>';
  else if (!store.data) root.innerHTML = '<div class="empty">Unable to load data. <button data-action="retry">RETRY</button></div>';
  else if (!r.parts.length) root.innerHTML = overview(runs, state, store);
  else if (r.parts[0] === 'run') {
    const run = runs.find((item) => item.project === r.parts[1] && (r.params.get('id') ? item.id === r.params.get('id') : item.name === r.parts[2]));
    if (!run) root.innerHTML = '<div class="empty"><a href="#/">‹ RUNS</a><p>Run not found in the current snapshot.</p></div>';
    else {
      root.innerHTML = runView(run, r.params, state.compare.some((item) => item.key === run.key));
      root.querySelector('.chart-card').insertAdjacentHTML('afterbegin', '<div id="chart-notice" class="t-label"></div>');
      if (r.params.get('x') === '1') {
        const card = root.querySelector('.chart-card');
        card.classList.add('chart-expanded');
        card.insertAdjacentHTML('afterbegin', `<div class="expanded-head"><strong>${e(run.name)}</strong><button data-action="expand">CLOSE ×</button></div>`);
        card.insertAdjacentHTML('beforeend', `<div class="settings"><label>RANGE <select id="chart-range"><option value="1">ALL</option><option value="0.5" ${r.params.get('range') === '0.5' ? 'selected' : ''}>LAST 50%</option><option value="0.2" ${r.params.get('range') === '0.2' ? 'selected' : ''}>LAST 20%</option></select></label><label>Y AXIS <select id="chart-scale"><option value="auto">AUTO</option><option value="lin" ${r.params.get('y') === 'lin' ? 'selected' : ''}>LINEAR</option><option value="log" ${r.params.get('y') === 'log' ? 'selected' : ''}>LOG</option></select></label></div>`);
      }
      drawRunChart(run, r.params);
    }
  } else root.innerHTML = '<div class="empty"><a href="#/">‹ RUNS</a><p>Comparison is coming in the next milestone.</p></div>';
  if (focused) { const input = document.getElementById('search'); input?.focus(); if (position !== null) input?.setSelectionRange(position, position); }
  document.getElementById('compare-count').textContent = state.compare.length ? ` ${state.compare.length}` : '';
}
root.addEventListener('click', (event) => {
  const filter = event.target.closest('[data-filter]');
  if (filter) { state.status = state.status === filter.dataset.filter ? '' : filter.dataset.filter; render(); }
  const pick = event.target.closest('[data-pick]');
  if (pick) { toggleCompare(pick.dataset.pick); render(); }
  const metric = event.target.closest('[data-metric]');
  if (metric) setParams({ m: metric.dataset.metric });
  const action = event.target.closest('[data-action]')?.dataset.action;
  if (action === 'select') { state.selecting = !state.selecting; render(); }
  if (action === 'retry') store.refresh();
  if (action === 'clear') { state.query = ''; state.status = ''; state.project = ''; render(); }
  if (action === 'expand') setParams({ x: route().params.get('x') === '1' ? null : '1' });
  if (action === 'toggle-scale') setParams({ y: route().params.get('y') === 'log' ? 'lin' : 'log' });
  if (action === 'toggle-config') setParams({ config: route().params.get('config') === 'all' ? null : 'all' });
});
root.addEventListener('input', (event) => { if (event.target.id === 'search') { state.query = event.target.value; render(); } });
root.addEventListener('change', (event) => {
  if (event.target.id === 'project') { state.project = event.target.value; render(); }
  if (event.target.id === 'value') { state.value = event.target.value; render(); }
  if (event.target.id === 'chart-range') setParams({ range: event.target.value });
  if (event.target.id === 'chart-scale') setParams({ y: event.target.value });
});
window.addEventListener('hashchange', render);
store.subscribe(() => { seriesCache.clear(); render(); });
store.start();
