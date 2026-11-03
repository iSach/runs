import { escapeHtml as e, metricRows, selectedMetric, sparkline } from '../ui/helpers.js';
import { formatAge, formatStep, formatValue } from '../format.js';
import { hrefRun } from '../router.js';

const filters = [['run', 'RUN'], ['stale', 'STALE'], ['unk', 'NO DATA'], ['fail', 'ENDED'], ['queue', 'QUEUE'], ['done', 'DONE']];
const order = { fail: 0, stale: 1, unk: 2, run: 3, queue: 4, done: 5 };

export function overview(runs, state, store) {
  const counts = Object.fromEntries(filters.map(([key]) => [key, runs.filter((r) => r.derived.state === key).length]));
  const found = runs.filter((run) => (!state.status || run.derived.state === state.status) && (!state.project || run.project === state.project) && `${run.name} ${run.project} ${run.cluster || ''}`.toLowerCase().includes(state.query.toLowerCase()));
  found.sort((a, b) => order[a.derived.state] - order[b.derived.state] || (b.derived.lastLogAt ?? 0) - (a.derived.lastLogAt ?? 0));
  const clusterNames = Object.keys(store.data?.scheduler || {});
  const clusterLine = clusterNames.length ? clusterNames.map((name) => {
    const info = store.data.scheduler[name], at = info.observedAt ? new Date(info.observedAt).getTime() : null;
    const age = at == null ? 'unknown' : formatAge(at, store.offline || store.demo ? store.data.snapshotAt : Date.now());
    const lost = at === null || (store.offline || store.demo ? store.data.snapshotAt : Date.now()) - at > (store.config.thresholds?.syncLostMin ?? 15) * 60000 || info.error;
    return lost ? `<span><i class="state-icon tx-unk" aria-hidden="true"></i> ${e(name)} NO DATA ${e(age)}</span>` : `${e(name)} ${e(age)}`;
  }).join(' · ') : 'Scheduler unavailable';
  let lastGroup = '';
  const rows = found.map((run) => {
    const s = run.derived.state, group = ['fail', 'stale', 'unk'].includes(s) ? 'NEEDS A LOOK' : s === 'run' ? 'RUNNING' : 'QUEUED · DONE';
    const header = group !== lastGroup ? `<div class="group-title">${group}</div>` : ''; lastGroup = group;
    const metric = selectedMetric(run, state.value), vals = metricRows(run, metric), latest = vals.at(-1)?.value;
    const picked = state.compare.some((r) => r.key === run.key);
    const label = `${run.name}, ${run.derived.code}, step ${run.derived.lastStep ?? 'unknown'}`;
    return `${header}<div class="ledger-row row-${s}${state.selecting ? ' selecting' : ''}"><span class="row-texture tx tx-bar tx-${s}" aria-hidden="true"></span>${state.selecting ? `<button class="pick" data-pick="${e(run.key)}" aria-label="${picked ? 'Remove' : 'Select'} ${e(run.name)}" aria-pressed="${picked}">${picked ? '■' : '□'}</button>` : ''}<a class="run-link" href="${hrefRun(run)}" aria-label="${e(label)}"><span class="run-name"><span class="run-title">${e(run.name)}</span><span class="chip chip-${s}">${e(run.derived.code)}</span></span><span>${formatStep(run.derived.lastStep)}</span><span>${formatAge(run.derived.lastLogAt, run.now)}</span><strong>${formatValue(latest)}</strong>${sparkline(vals, s)}</a></div>`;
  }).join('');
  return `<header class="top"><div class="top-line"><strong>RUNS</strong><span>${store.demo ? 'DEMO · SYNTHETIC' : store.offline ? 'OFFLINE SNAPSHOT' : 'EXPERIMENT MONITOR'}</span><button data-action="theme" aria-label="Change theme">◐</button><button data-action="density" aria-label="Change row density">${state.density === 'comfy' ? 'COMFY' : 'COMPACT'}</button><button data-action="select">${state.selecting ? 'CANCEL' : 'SELECT'}</button></div><div class="cluster-line">${clusterLine}</div><div class="fleet" aria-label="${filters.map(([s, label]) => `${label} ${counts[s]}`).join(', ')}">${filters.map(([s]) => counts[s] ? `<div class="tx-${s}" style="flex:${counts[s]}" aria-hidden="true"></div>` : '').join('')}</div></header>
  ${store.offline ? `<div class="offline hatch">OFFLINE · snapshot ${e(new Date(store.data?.snapshotAt || Date.now()).toLocaleTimeString())} · ages as of snapshot <button data-action="retry">RETRY</button></div>` : ''}
  <section class="controls"><label class="search">/ <input id="search" type="search" placeholder="Search runs" value="${e(state.query)}" aria-label="Search runs"></label><div class="filters">${filters.map(([s, label]) => `<button data-filter="${s}" aria-pressed="${state.status === s}" class="${state.status === s ? 'active' : ''}"><span class="filter-top"><i class="tx-${s}" aria-hidden="true"></i>${counts[s]}</span><small>${label}</small></button>`).join('')}</div><div class="control-row"><label>PROJECT <select id="project"><option value="">ALL</option>${(store.data?.projects || []).map((p) => `<option value="${e(p)}" ${state.project === p ? 'selected' : ''}>${e(p)}</option>`).join('')}</select></label><label>VALUE <select id="value"><option value="val" ${state.value === 'val' ? 'selected' : ''}>VAL</option><option value="train" ${state.value === 'train' ? 'selected' : ''}>TRAIN</option><option value="primary" ${state.value === 'primary' ? 'selected' : ''}>PRIMARY</option></select></label></div><div class="result-label">${found.length} RUNS</div></section>
  <section aria-label="Run ledger"><div class="ledger-head"><span>RUN</span><span>STEP</span><span>LAST</span><span>VALUE</span><span>TREND</span></div>${rows || `<div class="empty"><strong>0 RESULTS</strong><p>No runs match the current search and filters.</p><button data-action="clear">CLEAR SEARCH + FILTERS</button></div>`}</section>
  ${state.selecting ? `<div class="selection-bar">${state.compare.length} SELECTED · PICK 2–4 <a href="#/compare">COMPARE →</a></div>` : ''}`;
}
