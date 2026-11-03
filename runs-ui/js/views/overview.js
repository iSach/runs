import { escapeHtml as e, metricRows, selectedMetric, sparkline } from '../ui/helpers.js';
import { formatAge, formatStep, formatValue } from '../format.js';
import { hrefRun } from '../router.js';
import { checkpoints, parentOf, runMeta } from '../lineage.js';
import { clusterStrip, gpuBars, latestSystem, meanGpu, utilStrip, verdictChip } from '../ui/system.js';
import { durationLabel, queueDetails } from '../queue.js';

const filters = [['run', 'RUN'], ['stale', 'STALE'], ['unk', 'NO DATA'], ['fail', 'ENDED'], ['queue', 'QUEUE'], ['done', 'DONE']];
const order = { fail: 0, stale: 1, unk: 2, run: 3, queue: 4, done: 5 };

export function overview(runs, state, store) {
  const counts = Object.fromEntries(filters.map(([key]) => [key, runs.filter((r) => r.derived.state === key).length]));
  const matched = runs.filter((run) => (!state.status || run.derived.state === state.status) && (!state.project || run.project === state.project) && `${run.name} ${run.project} ${run.cluster || ''}`.toLowerCase().includes(state.query.toLowerCase()));
  const included = new Map(matched.map((r) => [r.key,r]));
  if (state.query) for (const run of matched) {
    const visited = new Set([run.key]); let parent = parentOf(run,runs);
    while (parent && !visited.has(parent.key)) { visited.add(parent.key); included.set(parent.key,parent); parent = parentOf(parent,runs); }
  }
  const group = (r) => ['fail','stale','unk'].includes(r.derived.state) ? 0 : r.derived.state === 'run' ? 1 : 2;
  const sorted = [...included.values()].sort((a,b) => order[a.derived.state] - order[b.derived.state] || (b.derived.lastLogAt ?? 0) - (a.derived.lastLogAt ?? 0));
  const found = [], visited = new Set();
  function walk(run) { if (visited.has(run.key)) return; visited.add(run.key); found.push(run); for (const child of sorted) if (group(child) === group(run) && parentOf(child,runs)?.key === run.key) walk(child); }
  for (const run of sorted) { const parent = parentOf(run,runs); if (!parent || !included.has(parent.key) || group(parent) !== group(run)) walk(run); }
  for (const run of sorted) walk(run);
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
    const metric = selectedMetric(run, state.value), vals = metricRows(run, metric), latest = state.value === 'gpu' ? meanGpu(latestSystem(run)) : vals.at(-1)?.value;
    const picked = state.compare.some((r) => r.key === run.key);
    const label = `${run.name}, ${run.derived.code}, step ${run.derived.lastStep ?? 'unknown'}`;
    const parent = parentOf(run,runs), fork = parent ? runMeta(run).parent : null;
    const step = fork && Number.isFinite(run.derived.lastStep) && Number.isFinite(fork.step) ? (run.derived.lastStep >= fork.step ? `+${formatStep(run.derived.lastStep-fork.step)}` : '—') : formatStep(run.derived.lastStep);
    const oldCheckpoint = s === 'run' && checkpoints(run.logs,run.derived.lastStep).old;
    const queued = s === 'queue' ? queueDetails(run) : null;
    const last = queued ? (queued.eta === null ? 'est —' : `est +${durationLabel(queued.eta)}`) : formatAge(run.derived.lastLogAt,run.now);
    return `${header}<div class="ledger-row row-${s}${state.selecting ? ' selecting' : ''}${state.query && !matched.some((r) => r.key === run.key) ? ' row-context' : ''}"><span class="row-texture tx tx-bar tx-${s}" aria-hidden="true"></span>${state.selecting ? `<button class="pick" data-pick="${e(run.key)}" aria-label="${picked ? 'Remove' : 'Select'} ${e(run.name)}" aria-pressed="${picked}">${picked ? '■' : '□'}</button>` : ''}<a class="run-link" href="${hrefRun(run)}" aria-label="${e(label)}"><span class="run-name">${parent ? '<span class="fork-branch" aria-hidden="true">├─</span>' : ''}<span class="run-title">${e(run.name)}</span><span class="chip chip-${s}">${e(run.derived.code)}</span>${verdictChip(run)}${fork ? `<span class="chip chip-fork">@${formatStep(fork.step)}</span>` : ''}${oldCheckpoint ? '<span class="chip chip-fork">CKPT OLD</span>' : ''}</span><span>${step}</span><span>${e(last)}</span><strong>${formatValue(latest)}${state.value === 'gpu' && Number.isFinite(latest) ? '%' : ''}</strong>${gpuBars(run)}${state.value === 'gpu' ? utilStrip(run) : sparkline(vals, s)}</a></div>`;
  }).join('');
  return `<header class="top"><div class="top-line"><strong>RUNS</strong><span>${store.demo ? 'DEMO · SYNTHETIC' : store.offline ? 'OFFLINE SNAPSHOT' : 'EXPERIMENT MONITOR'}</span><button data-action="theme" aria-label="Change theme">◐</button><button data-action="density" aria-label="Change row density">${state.density === 'comfy' ? 'COMFY' : 'COMPACT'}</button><button data-action="select">${state.selecting ? 'CANCEL' : 'SELECT'}</button></div><div class="cluster-line">${clusterLine}</div><div class="fleet" aria-label="${filters.map(([s, label]) => `${label} ${counts[s]}`).join(', ')}">${filters.map(([s]) => counts[s] ? `<div class="tx-${s}" style="flex:${counts[s]}" aria-hidden="true"></div>` : '').join('')}</div>${clusterStrip(runs,store)}</header>
  ${store.offline ? `<div class="offline hatch">OFFLINE · snapshot ${e(new Date(store.data?.snapshotAt || Date.now()).toLocaleTimeString())} · ages as of snapshot <button data-action="retry">RETRY</button></div>` : ''}
  <section class="controls"><label class="search">/ <input id="search" type="search" placeholder="Search runs" value="${e(state.query)}" aria-label="Search runs"></label><div class="filters">${filters.map(([s, label]) => `<button data-filter="${s}" aria-pressed="${state.status === s}" class="${state.status === s ? 'active' : ''}"><span class="filter-top"><i class="tx-${s}" aria-hidden="true"></i>${counts[s]}</span><small>${label}</small></button>`).join('')}</div><div class="control-row"><label>PROJECT <select id="project"><option value="">ALL</option>${(store.data?.projects || []).map((p) => `<option value="${e(p)}" ${state.project === p ? 'selected' : ''}>${e(p)}</option>`).join('')}</select></label><label>VALUE <select id="value"><option value="val" ${state.value === 'val' ? 'selected' : ''}>VAL</option><option value="train" ${state.value === 'train' ? 'selected' : ''}>TRAIN</option><option value="primary" ${state.value === 'primary' ? 'selected' : ''}>PRIMARY</option><option value="gpu" ${state.value === 'gpu' ? 'selected' : ''}>GPU UTIL</option></select></label></div><div class="result-label">${found.length} RUNS</div></section>
  <section aria-label="Run ledger"><div class="ledger-head"><span>RUN</span><span>STEP</span><span>LAST</span><span>VALUE</span><span>GPU</span><span>${state.value === 'gpu' ? 'UTIL 1H' : 'TREND'}</span></div>${rows || `<div class="empty"><strong>0 RESULTS</strong><p>No runs match the current search and filters.</p><button data-action="clear">CLEAR SEARCH + FILTERS</button></div>`}</section>
  ${state.selecting ? `<div class="selection-bar">${state.compare.length} SELECTED · PICK 2–4 <a href="#/compare">COMPARE →</a></div>` : ''}`;
}
