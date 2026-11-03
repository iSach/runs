import { createApi } from './api.js';
import { Store } from './store.js';
import { overview } from './views/overview.js';
import { route } from './router.js';

const demo = new URLSearchParams(location.search).get('demo') === '1';
const api = createApi({ demo });
let config = {};
try { const response = await fetch('./runs.config.json'); if (response.ok) config = await response.json(); } catch { /* defaults */ }
const store = new Store(api, { demo, config });
const root = document.getElementById('app');
function getCompare() { try { return JSON.parse(localStorage.getItem('runs.compare')) || []; } catch { return []; } }
const state = { status: '', project: '', query: '', value: 'val', selecting: false, compare: getCompare() };
function saveCompare() { try { localStorage.setItem('runs.compare', JSON.stringify(state.compare)); } catch { /* optional persistence */ } }

function render() {
  const r = route(), runs = store.models();
  const focused = document.activeElement?.id === 'search', position = focused ? document.activeElement.selectionStart : null;
  if (store.loading) root.innerHTML = '<div class="loading">SYNCING EXPERIMENTS…</div>';
  else if (!store.data) root.innerHTML = '<div class="empty">Unable to load data. <button data-action="retry">RETRY</button></div>';
  else if (!r.parts.length) root.innerHTML = overview(runs, state, store);
  else root.innerHTML = '<div class="empty"><a href="#/">‹ RUNS</a><p>This view is coming in a later milestone.</p></div>';
  if (focused) { const input = document.getElementById('search'); input?.focus(); if (position !== null) input?.setSelectionRange(position, position); }
  document.getElementById('compare-count').textContent = state.compare.length ? ` ${state.compare.length}` : '';
}
root.addEventListener('click', (event) => {
  const filter = event.target.closest('[data-filter]');
  if (filter) { state.status = state.status === filter.dataset.filter ? '' : filter.dataset.filter; render(); }
  const pick = event.target.closest('[data-pick]');
  if (pick) {
    const key = pick.dataset.pick, existing = state.compare.findIndex((r) => r.key === key);
    if (existing >= 0) state.compare.splice(existing, 1);
    else if (state.compare.length < 4) { const run = store.models().find((r) => r.key === key); if (run) state.compare.push({ key, slot: [0,1,2,3].find((n) => !state.compare.some((r) => r.slot === n)) }); }
    saveCompare(); render();
  }
  const action = event.target.closest('[data-action]')?.dataset.action;
  if (action === 'select') { state.selecting = !state.selecting; render(); }
  if (action === 'retry') store.refresh();
  if (action === 'clear') { state.query = ''; state.status = ''; state.project = ''; render(); }
});
root.addEventListener('input', (event) => { if (event.target.id === 'search') { state.query = event.target.value; render(); } });
root.addEventListener('change', (event) => { if (event.target.id === 'project') state.project = event.target.value; if (event.target.id === 'value') state.value = event.target.value; render(); });
window.addEventListener('hashchange', render);
store.subscribe(render);
store.start();
