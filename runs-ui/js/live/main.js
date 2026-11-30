// Runs — live view. A run list on the left, every metric of the selected
// run(s) on the right, refreshed incrementally while the tab is visible.
import { createApi } from '../api.js';
import { safeMediaUrl } from '../previews.js';
import { escapeHtml as e } from '../ui/helpers.js';
import { formatStep, formatValue } from '../format.js';
import { createData } from './data.js';
import { mountTile } from './chart.js';
import { dropSnapshot, readSnapshot, writeSnapshot } from './cache.js';
import { activityAt, ageShort, configText, displayName, duration, flattenConfig, ingestRows, formatMetric, ingestSystem, latestScheduler, mergeAggregate, metricGroups, newRunData, newSystemData, runStatus, statusText, seriesPoints, shortKey, slurmOf, systemSummary, SYSTEM_BUCKETS, SYSTEM_FRESH_MS, time, valueLayout, dayLabel, openSince, primaryMetric, progressOf, recordAt } from './model.js';

// One compare style (dash + marker + color, see tokens.css .ls-* and live.css .mk-*) per picked run.
const MAX_PICKS = 8;
const demo = new URLSearchParams(location.search).get('demo') === '1';
const nested = location.pathname.startsWith('/preview/');
const api = createApi({ demo, apiBase: nested ? '/api/' : './api/' });
const data = createData({ api, demo });
const media = { demo, mediaDir: '', fileBase: nested ? '/file' : './file' };
const now = () => Date.now();
const wide = matchMedia('(min-width: 900px)');
const $ = (id) => document.getElementById(id);
const el = { sync: $('sync'), project: $('project'), search: $('search'), list: $('list'), pickbar: $('pickbar'), detail: $('detail'), head: $('head'), toolbar: $('toolbar'), filter: $('filter'), groups: $('groups'), zoom: $('zoom'), zoomTitle: $('zoom-title'), zoomTile: $('zoom-tile'), viewer: $('viewer'), viewerTitle: $('viewer-title'), viewerImg: $('viewer-img'), listMetric: $('list-metric'), tbToggle: $('tb-toggle') };
el.groups.innerHTML = '<div id="g-note"></div><div id="g-system"></div><div id="g-metrics"></div><div id="g-media"></div><div id="g-values"></div><div id="g-config"></div>';
// Groups with curves come first, then media, then groups that only hold single values.
const part = { note: $('g-note'), system: $('g-system'), metrics: $('g-metrics'), media: $('g-media'), values: $('g-values'), config: $('g-config') };
const VALUES_SHOWN = 12;
// The runs last chosen in each project, so returning to a project reopens them.
const PICKS_KEY = `runs.live.picks${demo ? '.demo' : ''}`;
// Chart order, group order and pins, per project (see arrange()).
const LAYOUT_KEY = `runs.live.layout${demo ? '.demo' : ''}`;

function load(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } }
function save(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode */ } }

let options = {};
const state = {
  projects: [], projectsAt: 0, project: null, runs: new Map(), cursor: 0, loadedRuns: false,
  generation: '', revision: 0, loadingProject: null, listLimit: 200, exact: new Map(),
  sched: new Map(), schedAt: 0, datas: new Map(), systems: new Map(), slots: new Map(),
  fromCache: 0, checkedCache: true, savedAt: 0, xRange: null, sideCollapsed: load('runs.live.side', false), expanded: new Set(), stepPick: new Map(), layout: null, dragging: false, showOlder: false, primary: new Map(), restore: true, toolbarOpen: false, query: '', filter: '', scale: load('runs.live.scale', 'auto'), smooth: load('runs.live.smooth', 0), diffOnly: true,
  closed: new Set(load('runs.live.closed', ['@config'])), theme: load('runs.live.theme', 'system'),
  syncedAt: 0, error: null, hover: null, sig: {},
};
let view = { ids: [], sorted: [], following: false, route: {} };
let pointerDown = false, timer = null, ticking = false, zoomChart = null, projectList = null;
let alertProject = null, previousAlerts = new Map(), runAlert = null;
const charts = new Map(), curveCharts = new Map(), chartByEl = new WeakMap();
const visibleAges = new Set();
function updateAge(node, clock) {
  const label = ageShort(Number(node.dataset.at), clock);
  if (node.textContent !== label) node.textContent = label;
}
const ageObserver = new IntersectionObserver((entries) => {
  const clock = now();
  for (const { target, isIntersecting } of entries) {
    if (isIntersecting && target.isConnected) { visibleAges.add(target); updateAge(target, clock); }
    else visibleAges.delete(target);
  }
}, { rootMargin: '100px' });
const observer = new IntersectionObserver((entries) => {
  for (const entry of entries) {
    const chart = chartByEl.get(entry.target);
    if (!chart) continue;
    chart.visible = entry.isIntersecting;
    chart.setVisible(chart.visible);
    if (chart.visible && charts.get(chart.key) === chart) loadExact(chart.key);
  }
}, { rootMargin: '300px' });

// ---------- routing ----------
function route() {
  const [path, query = ''] = location.hash.slice(1).split('?');
  const parts = path.split('/').filter(Boolean).map((piece) => { try { return decodeURIComponent(piece); } catch { return piece; } });
  const split = (value) => (value || '').split(',').filter(Boolean).slice(0, MAX_PICKS);
  return { project: parts[0] || null, ids: split(parts[1]), sel: split(new URLSearchParams(query).get('sel')), detail: Boolean(parts[1]) };
}
function link(project, ids = [], detail = true) {
  const list = ids.map(encodeURIComponent).join(',');
  return `#/${encodeURIComponent(project)}${!list ? '' : detail ? `/${list}` : `?sel=${list}`}`;
}

// ---------- data ----------
async function loadProjects() {
  projectList ||= data.projects().then((items) => {
    state.projects = items.sort((a, b) => (time(b.lastAt) ?? 0) - (time(a.lastAt) ?? 0));
    state.projectsAt = Date.now();
  }).finally(() => { projectList = null; });
  return projectList;
}
function openProject(name) {
  if (state.project === name) return;
  state.loadingProject?.abort();
  Object.assign(state, { fromCache: 0, checkedCache: true, xRange: null, project: name, runs: new Map(), cursor: 0, loadedRuns: false, sched: new Map(), schedAt: 0, datas: new Map(), systems: new Map(), slots: new Map(), stepPick: new Map(), layout: null, primary: new Map(), showOlder: false, restore: true, sig: {}, hover: null, generation: '', revision: 0, loadingProject: new AbortController(), listLimit: 200, exact: new Map(), savedAt: 0, recordsAt: 0 });
  if (!demo) save('runs.live.project', name);
}
/** Open the project named in the address, else the last one used, else the most recently active. */
function chooseProject() {
  if (state.project) return;
  const wanted = route().project, saved = demo ? null : load('runs.live.project', null);
  const known = (name) => state.projects.some((p) => p.name === name);
  const initial = known(wanted) ? wanted : known(saved) ? saved : state.projects[0]?.name || null;
  if (!initial) return;
  openProject(initial);
  if (wanted !== initial) history.replaceState(null, '', `${location.pathname}${location.search}${link(initial)}`);
}
function remember(ids) {
  if (!state.project) return;
  const all = load(PICKS_KEY, {});
  if (ids.length) all[state.project] = ids.slice(0, MAX_PICKS); else delete all[state.project];
  save(PICKS_KEY, all);
}
/** Any runs named in the address are the current choice. */
function noteSelection() {
  const r = route();
  if (r.project && r.project !== state.project) return;
  const ids = r.detail ? r.ids : r.sel;
  if (ids.length) remember(ids);
}
/** Once per project opening: an address without runs reopens the last choice. */
function restoreSelection() {
  if (!state.restore || !state.loadedRuns) return;
  state.restore = false;
  const r = route();
  if ((r.project && r.project !== state.project) || r.ids.length || r.sel.length) return;
  const saved = (load(PICKS_KEY, {})[state.project] || []).filter((id) => state.runs.has(id)).slice(0, MAX_PICKS);
  if (saved.length) history.replaceState(null, '', `${location.pathname}${location.search}${link(state.project, saved, wide.matches)}`);
}
/** Newest value of each run's primary metric (from `runs_meta`), fetched incrementally. */
async function refreshPrimary(project) {
  if (!data.primary) return;
  const byKey = new Map();
  for (const run of state.runs.values()) { const key = primaryMetric(run); if (key) byKey.set(key, (byKey.get(key) || 0) + 1); }
  await Promise.all([...byKey].map(async ([key, count]) => {
    let seen = state.primary.get(key);
    // A run that joins later needs its older values: start this metric over.
    if (!seen || seen.count !== count) state.primary.set(key, seen = { cursor: 0, count });
    if (seen.cursor >= state.cursor) return;
    const upTo = state.cursor;
    try {
      const rows = await data.primary(project, key, seen.cursor);
      if (project !== state.project) return;
      for (const row of rows) { const run = state.runs.get(row.run_id); if (run && primaryMetric(run) === key && typeof row.value === 'number') run.primary = { key, value: row.value, step: row.step }; }
      seen.cursor = upTo;
    } catch { /* the column is optional */ }
  }));
}
// ---------- saved copy ----------
const snapshotKey = (project) => `${location.pathname}|${project}`;
async function restoreSnapshot(project) {
  if (demo || !project) return false;
  const snap = await readSnapshot(snapshotKey(project));
  if (!snap || snap.v !== 2 || state.project) return false;
  state.projects = snap.projects || [];
  openProject(project);
  Object.assign(state, { runs: new Map(snap.runs.map((run) => [run.id, run])), cursor: snap.cursor, generation: snap.generation || '', revision: snap.revision || 0, loadedRuns: true, sched: new Map(snap.sched || []), primary: new Map(snap.primary || []), fromCache: snap.savedAt, checkedCache: false });
  for (const [id, entry] of snap.datas || []) state.datas.set(id, { ...entry, loading: false, usedAt: Date.now() });
  return true;
}
function saveSnapshot(force = false) {
  if (demo || !state.project || !state.loadedRuns || !state.checkedCache || (!force && Date.now() - state.savedAt < 20000)) return;
  const signature = JSON.stringify([state.generation, state.revision, state.cursor, state.schedAt,
    view.ids.map((id) => [id, state.datas.get(id)?.lastId])]);
  if (state.sig.saved === signature) return;
  state.sig.saved = signature;
  state.savedAt = Date.now();
  const strip = ({ loading, usedAt, ...entry }) => entry;
  let historyBudget = 24_000;
  const datas = [];
  for (const id of view.ids) {
    const entry = state.datas.get(id);
    if (!entry?.loaded) continue;
    const weight = [...entry.series.values()].reduce((n, s) => n + s.points.length, 0)
      + [...entry.curves.values()].flat().reduce((n, row) => n + row.points.length, 0) + entry.media.length * 60;
    if (weight > historyBudget) continue;
    historyBudget -= weight;
    datas.push([id, strip(entry)]);
  }
  // Large lists are fetched afresh. A partial list paired with a complete
  // cursor would permanently hide the entries that did not fit in the cache.
  if (state.runs.size > 2000) return;
  writeSnapshot(snapshotKey(state.project), {
    v: 2, savedAt: Date.now(), cursor: state.cursor, generation: state.generation, revision: state.revision,
    projects: state.projects, runs: [...state.runs.values()], sched: [...state.sched], primary: [...state.primary], datas,
  });
}
/** A saved copy is only trusted while the server has at least everything it had. */
async function checkSnapshot(project) {
  if (state.checkedCache) return;
  const max = await data.maxId(project);
  if (project !== state.project) return;
  state.checkedCache = true;
  if (max < state.cursor) {
    dropSnapshot(snapshotKey(project));
    const name = state.project; state.project = null; openProject(name);
  }
}
async function refreshRuns() {
  const project = state.project, signal = state.loadingProject?.signal;
  if (!project) return false;
  const page = await data.poll?.(project, state.generation, state.revision, signal);
  if (signal?.aborted) return false;
  if (page?.missing) {
    await loadProjects();
    if (signal?.aborted) return false;
    openProject(null); chooseProject(); noteSelection(); render();
    return false;
  }
  if (page) {
    const changed = page.reset || page.runs.length > 0 || page.removed.length > 0 || !state.loadedRuns;
    if (page.reset) {
      state.runs.clear(); state.datas.clear(); state.systems.clear(); state.exact.clear();
    }
    for (const id of page.removed) { state.runs.delete(id); state.datas.delete(id); state.systems.delete(id); }
    for (const run of page.runs) {
      if (state.runs.get(run.id)?.historyRevision !== run.historyRevision) state.datas.delete(run.id);
      state.runs.set(run.id, run);
    }
    Object.assign(state, { generation: page.generation, revision: page.revision, cursor: page.high,
      checkedCache: true, loadedRuns: true });
    return changed;
  }
  // A local Trackio CLI server without the Runs routes still works.
  if (state.generation) {
    state.generation = ''; state.revision = 0; state.cursor = 0;
    state.runs.clear(); state.datas.clear(); state.systems.clear(); state.primary.clear();
  }
  await checkSnapshot(project);
  if (project !== state.project) return false;
  const rows = await data.aggregate(project, state.cursor);
  if (project !== state.project) return false;
  if (state.loadedRuns && !rows.length && ![...state.runs.values()].some((run) => run.pendingConfig)
      && Date.now() - state.recordsAt < 300000) return false;
  const records = await data.runRecords(project);
  if (project !== state.project) return false;
  state.recordsAt = Date.now();
  let needConfigs = false;
  for (const record of records) {
    const run = state.runs.get(record.id);
    if (run) Object.assign(run, { name: record.name, created_at: record.created_at });
    else { state.runs.set(record.id, { ...record, config: {}, pendingConfig: true }); needConfigs = true; }
  }
  state.cursor = Math.max(state.cursor, mergeAggregate(state.runs, rows));
  const pending = [...state.runs.values()].filter((run) => run.pendingConfig);
  if (needConfigs || pending.length) {
    const configs = await data.configs(project);
    if (project !== state.project) return;
    for (const run of state.runs.values()) if (configs[run.id]) run.config = configs[run.id];
    for (const run of pending) delete run.pendingConfig;
  }
  await refreshPrimary(project);
  state.loadedRuns = true;
  return true;
}
async function refreshScheduler(project) {
  if (project && Date.now() - state.schedAt > 60000) {
    state.schedAt = Date.now();
    const clusters = [...new Set([...state.runs.values()].map((run) => slurmOf(run.config).cluster).filter(Boolean))];
    await Promise.all(clusters.map(async (cluster) => { const best = latestScheduler(await data.scheduler(cluster), now()); if (best && project === state.project) state.sched.set(cluster, best); }));
    return clusters.length > 0;
  }
  return false;
}
async function loadRun(id) {
  const run = state.runs.get(id), project = state.project, signal = state.loadingProject?.signal;
  if (!run) return;
  let entry = state.datas.get(id);
  if (!entry) state.datas.set(id, entry = newRunData());
  entry.usedAt = Date.now();
  if (entry.loading || (entry.loaded && !(run.lastId > entry.lastId))) return;
  entry.loading = true;
  try {
    const rebase = Boolean(state.generation && entry.loaded && (entry.deltaRows || 0) >= 1000);
    const { rows, stride, sampled, cursor, replace } = await data.rows(project, id, rebase ? 0 : entry.lastId, run.rows || 0, signal);
    if (signal?.aborted || state.datas.get(id) !== entry) return;
    const changed = !entry.loaded || rows.length > 0;
    if (rebase || replace) {
      Object.assign(entry, newRunData(), { overviewRevision: (entry.overviewRevision || 0) + 1, deltaRows: 0 });
    } else if (entry.loaded) entry.deltaRows = (entry.deltaRows || 0) + rows.length;
    if (!entry.loaded) Object.assign(entry, { stride, sampled });
    ingestRows(entry, rows);
    entry.lastId = cursor ?? entry.lastId;
    entry.loaded = true; entry.error = null;
    return changed;
  } catch (error) { entry.error = error.message || String(error); throw error; }
  finally { entry.loading = false; }
}
/** CPU/GPU samples: loaded once, then polled while the run is live or still sampling. */
async function loadSystem(id) {
  const project = state.project;
  let entry = state.systems.get(id);
  if (!entry) state.systems.set(id, entry = newSystemData());
  entry.usedAt = Date.now();
  const sampling = entry.samples.length && now() - entry.samples.at(-1).at <= SYSTEM_FRESH_MS;
  if (entry.loading || entry.unsupported || (entry.loaded && !view.status.get(id)?.live && !sampling)) return;
  entry.loading = true;
  try {
    const rows = await data.system(project, id, entry.lastId);
    if (project !== state.project) return;
    ingestSystem(entry, rows); entry.loaded = true;
    return rows.length > 0;
  } catch (error) {
    // A server without the table shows no panel; anything else is retried on the next poll.
    if (/no such table/i.test(error.message || '')) entry.unsupported = true;
  } finally { entry.loading = false; }
}
async function loadSelected() {
  const changes = await Promise.all([...view.ids.map(loadRun), ...view.ids.map(loadSystem)]);
  // Keep a few recently viewed histories; drop the rest.
  for (const store of [state.datas, state.systems]) {
    const spare = [...store].filter(([id]) => !view.ids.includes(id)).sort((a, b) => (b[1].usedAt || 0) - (a[1].usedAt || 0));
    for (const [id] of spare.slice(6)) store.delete(id);
  }
  return changes.some(Boolean);
}
async function tick() {
  clearTimeout(timer);
  if (ticking) return;
  ticking = true;
  let signal = state.loadingProject?.signal;
  try {
    if (!state.project) { await loadProjects(); chooseProject(); signal = state.loadingProject?.signal; }
    else if (Date.now() - state.projectsAt > 300000) loadProjects().then(renderProjects).catch(() => {});
    const changed = await refreshRuns();
    if (signal?.aborted) return;
    restoreSelection();
    if (changed) render();
    const [historyChanged, systemChanged] = await Promise.all([loadSelected(), refreshScheduler(state.project)]);
    if (signal?.aborted) return;
    const recovered = state.error || state.fromCache;
    state.error = null; state.syncedAt = Date.now(); state.fromCache = 0;
    if (changed || historyChanged || systemChanged || recovered) render(); else renderClock();
    saveSnapshot();
  } catch (error) {
    if (!signal?.aborted) { state.error = error.message || String(error); render(); }
  } finally {
    ticking = false;
    if (signal?.aborted) tick();
    else schedule();
  }
}
function schedule() {
  clearTimeout(timer);
  if (document.hidden) return;
  const anyLive = view.sorted.some(({ status }) => status.live);
  timer = setTimeout(tick, (anyLive ? options.pollSeconds ?? 5 : options.idlePollSeconds ?? 15) * 1000);
}

// ---------- view model ----------
const statusOf = (run, at) => runStatus(run, at, state.sched.get(slurmOf(run.config).cluster), options);
function sortedRuns() {
  const rank = (status) => (status.live ? 0 : status.state === 'queue' ? 1 : 2);
  // Live runs keep a stable order (newest start first); their last-data times leapfrog each other.
  const clock = now();
  return [...state.runs.values()].map((run) => {
    const status = statusOf(run, clock);
    return { run, status, at: time(status.live ? run.firstAt : activityAt(run)) ?? time(run.created_at) ?? 0 };
  }).sort((a, b) => rank(a.status) - rank(b.status) || b.at - a.at);
}
function computeView() {
  const r = route(), sorted = sortedRuns();
  let ids = (r.detail ? r.ids : r.sel).filter((id) => state.runs.has(id)), following = false;
  // With room for both panes and nothing chosen: follow the newest live run; with
  // nothing live, show the most recent run that has curves (not a one-step eval).
  if (!ids.length && wide.matches && sorted.length && state.loadedRuns) {
    const curves = sorted.find(({ run }) => (run.steps || 0) >= 3), pick = sorted[0].status.live ? sorted[0] : curves || sorted[0];
    ids = [pick.run.id]; following = pick.status.live ? 'live' : pick === curves ? 'curves' : 'latest';
  }
  for (const id of [...state.slots.keys()]) if (!ids.includes(id)) state.slots.delete(id);
  for (const id of ids) if (!state.slots.has(id)) state.slots.set(id, Array.from({ length: MAX_PICKS }, (_, n) => n).find((n) => ![...state.slots.values()].includes(n)) ?? 0);
  return { route: r, sorted, ids, following, multi: ids.length > 1, status: new Map(sorted.map(({ run, status }) => [run.id, status])) };
}
const latestData = () => {
  let latest = 0;
  for (const run of state.runs.values()) latest = Math.max(latest, time(run.lastAt) || 0);
  return latest || null;
};
const marker = (slot) => `<i class="mk mk-${slot}" aria-hidden="true"></i>`;
const swatch = (slot) => `<span class="sw" aria-hidden="true"><svg viewBox="0 0 26 8" preserveAspectRatio="none"><path class="ls-${slot}" d="M0 4H26"/></svg><i class="mk mk-${slot}"></i></span>`;
// Every chip explains itself on hover. LIVE is only spelled out where no LIVE group header says it.
function chip(status, run, live = false) {
  const title = `title="${e(statusText(status, run, now()))}"`;
  if (status.state === 'run') return live ? `<span class="chip chip-live" ${title}>LIVE</span>` : '';
  if (!status.code) return '';
  return `<span class="chip chip-${status.state}" ${title}>${e(status.code)}</span>`;
}
const rendered = new WeakMap();
function setHtml(target, html, timed = false) {
  if (rendered.get(target) === html) return false;
  // A timed refresh must not replace a control that is being pressed.
  if (timed && pointerDown) return false;
  target.innerHTML = html; rendered.set(target, html);
  return true;
}

// ---------- rendering ----------
function renderProjects() {
  // The open project is counted from what is on screen; the others from the last project scan.
  const current = state.loadedRuns ? { runs: state.runs.size, lastAt: latestData() } : null;
  const html = state.projects.map((p) => {
    const info = p.name === state.project && current ? current : p;
    const age = !info.lastAt ? 'empty' : now() - time(info.lastAt) < 300000 ? 'active' : ageShort(info.lastAt, now());
    const count = info.runs == null ? '' : ` · ${info.runs} run${info.runs === 1 ? '' : 's'}`;
    return `<option value="${e(p.name)}" ${p.name === state.project ? 'selected' : ''}>${e(p.name)}${count} · ${age}</option>`;
  }).join('');
  // Never rebuild the menu while it is open.
  if (document.activeElement !== el.project) setHtml(el.project, html);
  if (el.project.value !== state.project && state.project) el.project.value = state.project;
}
function renderSync() {
  el.sync.className = `sync${state.error ? ' sync-off' : ''}`;
  el.sync.textContent = state.error ? `OFFLINE · ${state.syncedAt ? `LAST SYNC ${ageShort(state.syncedAt)} AGO` : state.fromCache ? `SAVED COPY FROM ${ageShort(state.fromCache)} AGO` : 'NO DATA YET'}`
    : !state.syncedAt ? (state.fromCache ? `SAVED COPY FROM ${ageShort(state.fromCache)} AGO · UPDATING…` : 'SYNCING…') : demo ? 'DEMO · SIMULATED DATA' : `UPDATED ${ageShort(state.syncedAt)} AGO`;
  el.sync.title = state.error || '';
}
function renderList(timed) {
  const clock = now();
  const terms = state.query.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = view.sorted.filter(({ run }) => { const hay = `${run.name} ${run.config?.name || ''}`.toLowerCase(); return terms.every((term) => hay.includes(term)); });
  // Live and queued first, then one group per day of last data; days before the
  // shown week fold into OLDER (always open while searching).
  const ended = (item) => !item.status.live && item.status.state !== 'queue';
  const since = openSince(view.sorted.filter(ended).map(({ at }) => at), clock);
  const days = new Map(), counts = new Map();
  for (const item of rows) {
    let group = item.status.live ? 'LIVE' : item.status.state === 'queue' ? 'QUEUED' : item.at < since ? 'OLDER' : days.get(item.at);
    if (!group) {
      group = dayLabel(item.at, clock);
      days.set(item.at, group);
    }
    item.group = group;
    counts.set(group, (counts.get(group) || 0) + 1);
  }
  const older = state.showOlder || terms.length > 0;
  // A metric column appears when runs declare a primary metric; it is titled by the most common one.
  const keys = {};
  for (const run of state.runs.values()) { const key = primaryMetric(run); if (key) keys[key] = (keys[key] || 0) + 1; }
  const metricKey = Object.entries(keys).sort((a, b) => b[1] - a[1])[0]?.[0] || null;
  document.body.classList.toggle('with-metric', Boolean(metricKey));
  if (metricKey) { el.listMetric.textContent = shortKey(metricKey); el.listMetric.title = metricKey; }
  const full = view.ids.length >= MAX_PICKS;
  let last = '', shown = 0;
  let html = rows.map((item) => {
    const { run, status, group } = item;
    if (shown >= state.listLimit) return '';
    let header = '';
    if (group !== last) header = group === 'OLDER'
      ? `<button type="button" class="group-title group-toggle" data-action="older" aria-expanded="${older}">${older ? '▾' : '▸'} OLDER · ${String(counts.get(group)).padStart(2, '0')}${terms.length ? '' : older ? '' : ' · SHOW'}</button>`
      : `<div class="group-title">${group} · ${String(counts.get(group)).padStart(2, '0')}</div>`;
    last = group;
    if (group === 'OLDER' && !older) return header;
    shown++;
    const selected = view.ids.includes(run.id), name = displayName(run), prog = progressOf(run, null, clock);
    const metric = metricKey ? `<span class="row-num row-metric"${run.primary ? ` title="${e(`${run.primary.key} at step ${formatStep(run.primary.step)}`)}"` : ''}>${run.primary ? e(formatMetric(run.primary.key, run.primary.value)) : '—'}</span>` : '';
    const tip = [run.name, statusText(status, run, now()), prog ? `${Math.floor(prog.fraction * 100)}% of ${formatStep(prog.total)} steps` : null].filter(Boolean).join('\n');
    return `${header}<div class="row row-${status.state}${selected ? ' row-sel' : ''}"><span class="tx tx-bar tx-${status.state}" aria-hidden="true"></span>`
      + `<a class="row-link" data-run="${e(run.id)}" href="${link(state.project, [run.id])}" title="${e(tip)}"${selected && !view.multi ? ' aria-current="true"' : ''}><span class="row-main"><span class="row-name">${e(name)}</span>${chip(status, run)}</span>${metric}<span class="row-num">${formatStep(run.lastStep)}</span><span class="row-num row-age" data-at="${time(activityAt(run)) ?? ''}">${ageShort(activityAt(run), clock)}</span>${prog ? `<i class="row-prog" style="width:${(prog.fraction * 100).toFixed(1)}%" aria-hidden="true"></i>` : ''}</a>`
      + `<button type="button" class="row-pick" data-pick="${e(run.id)}" aria-pressed="${selected}" aria-label="${selected ? 'Remove' : 'Add'} ${e(name)} ${selected ? 'from' : 'to'} the comparison"${!selected && full ? ' disabled' : ''}>${selected ? swatch(state.slots.get(run.id)) : '□'}</button></div>`;
  }).join('');
  const remaining = rows.length - shown - (older ? 0 : counts.get('OLDER') || 0);
  if (remaining > 0) html += `<button class="group-title group-toggle" type="button" data-action="more-runs">SHOW ${Math.min(200, remaining)} MORE RUNS</button>`;
  if (!rows.length) html = !state.loadedRuns ? `<div class="loading tx-loading">${state.error ? 'CANNOT REACH THE SERVER' : 'SYNCING…'}</div>`
    : state.runs.size ? `<div class="empty"><strong>0 RESULTS</strong><p>No run name contains “${e(state.query)}”.</p><button type="button" data-action="clear-search">CLEAR SEARCH</button></div>`
      : '<div class="empty"><strong>NO RUNS</strong><p>This project has not received any run yet.</p></div>';
  // Keep keyboard focus on the same run when the list is redrawn.
  const focused = el.list.contains(document.activeElement) ? document.activeElement.closest('[data-run]')?.dataset.run : null;
  if (setHtml(el.list, html, timed)) {
    ageObserver.disconnect(); visibleAges.clear();
    for (const node of el.list.querySelectorAll('.row-age[data-at]:not([data-at=""])')) ageObserver.observe(node);
    if (focused) el.list.querySelector(`[data-run="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  }
  const picking = !wide.matches && !view.route.detail && view.ids.length > 0;
  el.pickbar.hidden = !picking;
  if (picking) setHtml(el.pickbar, `<span>${view.ids.length} OF ${MAX_PICKS} SELECTED</span><button type="button" data-action="clear-picks">CLEAR</button><a href="${link(state.project, view.ids)}">VIEW ${view.ids.length > 1 ? 'TOGETHER' : 'RUN'} →</a>`);
}
function renderHead(timed) {
  const back = `<a class="back" href="${link(state.project, view.multi ? view.ids : [], false)}">‹ RUNS</a>`;
  if (!view.ids.length) {
    const missing = view.route.detail && state.loadedRuns;
    setHtml(el.head, `${back}${missing ? '<div class="empty"><strong>RUN NOT FOUND</strong><p>It is not in this project (it may have been renamed or removed).</p></div>' : ''}`, timed);
    return;
  }
  const at = (value) => { const t = time(value); return t === null ? '—' : new Date(t).toLocaleString('en-GB', { month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit' }); };
  let html = back;
  if (!view.multi) {
    const run = state.runs.get(view.ids[0]), status = view.status.get(run.id), slurm = slurmOf(run.config), entry = state.datas.get(run.id), prog = progressOf(run, entry, now(), status.live);
    const stats = [
      ['STEP', formatStep(run.lastStep)],
      prog ? ['PROGRESS', `${Math.floor(prog.fraction * 100)}% OF ${formatStep(prog.total)}`] : null,
      prog?.eta ? ['ETA', `${duration(prog.eta.ms)} · ${new Date(prog.eta.at).toLocaleString('en-GB', prog.eta.ms > 20 * 3600000 ? { weekday: 'short', hour: '2-digit', minute: '2-digit' } : { hour: '2-digit', minute: '2-digit' })}`] : null,
      run.primary ? [run.primary.key.toUpperCase(), formatMetric(run.primary.key, run.primary.value)] : null,
      ['LAST DATA', activityAt(run) ? `${ageShort(activityAt(run), now())} ago` : 'none yet'],
      ['STARTED', at(run.firstAt || run.created_at)],
      ['LOGGED FOR', duration(time(run.lastAt) - time(run.firstAt))],
      slurm.job_id ? ['JOB', `${slurm.job_id}${slurm.cluster ? ` · ${slurm.cluster}` : ''}${slurm.node ? ` · ${slurm.node}` : ''}`] : null,
      status.scheduler ? ['SCHEDULER', status.scheduler.replaceAll('_', ' ')] : null,
      ['ROWS', `${(run.rows || 0).toLocaleString('en-US')}${entry?.sampled ? ' · overview sampled' : entry?.stride > 1 ? ` · history thinned 1/${entry.stride}` : ''}`],
    ].filter(Boolean);
    html += `<div class="d-title">${status.state === 'quiet' ? '' : `<span class="tx tx-${status.state}" aria-hidden="true"></span>`}<h1>${e(displayName(run))}</h1>${chip(status, run, true)}${view.following === 'live' ? '<span class="t-label">FOLLOWING THE LATEST RUN</span>' : view.following ? `<span class="t-label">NOTHING RUNNING · LAST DATA ${e(ageShort(latestData(), now()))} AGO · ${view.following === 'curves' ? 'LATEST RUN WITH CURVES' : 'LATEST RUN'}</span>` : ''}</div>`
      + `${status.state === 'run' ? '' : `<p class="d-why">${e(statusText(status, run, now()))}</p>`}<div class="d-sub">${e(state.project)} / ${e(run.name)}</div><dl class="d-stats">${stats.map(([label, value]) => `<div><dt>${label}</dt><dd>${e(value)}</dd></div>`).join('')}</dl>`;
  } else {
    html += `<div class="d-title"><h1>${view.ids.length} RUNS</h1><span class="t-label">${e(state.project)}</span></div><div class="legend">${view.ids.map((id) => {
      const run = state.runs.get(id), status = view.status.get(id);
      return `<div class="leg">${swatch(state.slots.get(id))}<span class="leg-main"><a class="leg-name" href="${link(state.project, [id])}" title="${e(run.name)}">${e(displayName(run))}</a>${chip(status, run, true)}</span><span class="leg-num leg-step">STEP ${formatStep(run.lastStep)}${progressOf(run, null) ? ` · ${Math.floor(progressOf(run, null).fraction * 100)}%` : ''}</span><span class="leg-num">${ageShort(run.lastAt, now())}</span><button type="button" data-pick="${e(id)}" aria-label="Remove ${e(displayName(run))} from the comparison">×</button></div>`;
    }).join('')}</div>`;
  }
  setHtml(el.head, html, timed);
}
function tileModel(key) {
  const exact = state.exact.get(key);
  const exactPoints = exact?.signature === exactSignature() ? exact?.points : null;
  const series = view.ids.map((id) => {
    const entry = state.datas.get(id), found = entry?.loaded && entry.series.get(key);
    if (!found) return null;
    const match = exactPoints?.get(id);
    return { slot: state.slots.get(id), name: displayName(state.runs.get(id)),
      points: match || seriesPoints(found), revision: found.revision, overview: entry.overviewRevision, exact: Boolean(match), id };
  }).filter(Boolean);
  return { series, scale: state.scale, smooth: Number(state.smooth) || 0, xRange: state.xRange,
    sig: JSON.stringify([state.scale, state.smooth, state.xRange, series.map((s) => [s.id, s.slot, s.name, s.revision, s.overview, s.exact, s.points.length])]) };
}
function exactSignature() {
  return JSON.stringify([state.xRange, view.ids.map((id) => [id, state.runs.get(id)?.lastId, state.runs.get(id)?.historyRevision])]);
}
async function loadExact(key) {
  if (!state.generation || !state.xRange || !data.exact) return;
  const signature = exactSignature(), previous = state.exact.get(key);
  if (previous?.signature === signature) return;
  const runs = view.ids.filter((id) => state.datas.get(id)?.series.has(key));
  if (!runs.length) return;
  const entry = { signature, points: new Map() }, signal = state.loadingProject.signal;
  state.exact.set(key, entry);
  const range = state.xRange, project = state.project;
  try {
    const results = await Promise.all(runs.map((id) => data.exact(project, id, key, range, signal)));
    if (signal.aborted || state.exact.get(key) !== entry || signature !== exactSignature()) return;
    for (const [i, result] of results.entries()) {
      if (result && !result.overflow) entry.points.set(runs[i], result.points);
    }
    for (const chart of [charts.get(key), zoomChart?.key === key ? zoomChart : null]) {
      if (!chart) continue;
      const model = tileModel(key);
      if (chart.sig !== model.sig) { chart.sig = model.sig; chart.update(model); chart.hover(state.hover); }
    }
  } catch {
    if (state.exact.get(key) === entry) state.exact.delete(key);
  }
}

// ---------- stepped things: logged curves and media ----------
const isCurveKey = (key) => view.ids.some((id) => state.datas.get(id)?.curves?.has(key));
/** Every step at which any selected run logged this curve or media field. */
function stepsFor(key) {
  const steps = new Set();
  for (const id of view.ids) {
    const entry = state.datas.get(id);
    if (!entry?.loaded) continue;
    for (const record of entry.curves.get(key) || []) steps.add(record.step);
    for (const record of entry.media) if (record.field === key) steps.add(record.step);
  }
  return [...steps].sort((a, b) => a - b);
}
const chosenStep = (key) => (state.stepPick.has(key) ? state.stepPick.get(key) : null);
// While the cursor is on a step chart, curves and media show that step.
const shownStep = (key) => (state.hover !== null ? state.hover : chosenStep(key));
function curveModel(key) {
  const chosen = shownStep(key);
  const series = view.ids.map((id) => {
    const record = recordAt(state.datas.get(id)?.curves?.get(key), chosen);
    return record ? { slot: state.slots.get(id), name: displayName(state.runs.get(id)), points: record.points, step: record.step, record } : null;
  }).filter(Boolean);
  const first = series[0]?.record;
  const steps = new Set(series.map((s) => s.step));
  return { series, scale: state.scale, smooth: 0, xLabel: first?.xLabel, yScale: first?.yScale, xScale: first?.xScale,
    label: series.length ? `STEP ${formatStep(steps.size === 1 ? series[0].step : Math.max(...steps))}${state.hover !== null ? ' · AT CURSOR' : chosen === null ? ' · LATEST' : ''}${first?.caption ? ` · ${first.caption}` : ''}` : '',
    sig: `c|${state.scale}|${chosen}|${series.map((s) => `${s.slot}:${s.record.id}`).join(',')}` };
}
/** A W&B-style step bar: drag, arrow keys, or ‹ › to move through logged steps. */
function stepperHtml(key) {
  return `<div class="stepper" data-stepper="${e(key)}"><button type="button" data-step-by="-1" aria-label="Previous logged step of ${e(key)}">‹</button><input type="range" min="0" max="0" value="0" step="1" aria-label="Logged step of ${e(key)}"><button type="button" data-step-by="1" aria-label="Next logged step of ${e(key)}">›</button><span class="stepper-label"></span></div>`;
}
function syncStepper(node) {
  const key = node.dataset.stepper, steps = stepsFor(key), chosen = shownStep(key), input = node.querySelector('input');
  const index = chosen === null ? steps.length - 1 : Math.max(0, steps.reduce((best, step, i) => (step <= chosen ? i : best), 0));
  node.classList.toggle('stepper-single', steps.length < 2);
  input.max = String(Math.max(0, steps.length - 1));
  if (document.activeElement !== input || state.dragging !== 'stepper') input.value = String(index);
  input.setAttribute('aria-valuetext', steps.length ? `step ${steps[index]}, ${index + 1} of ${steps.length}` : 'no steps');
  const label = steps.length ? `<b>STEP ${formatStep(steps[index])}</b>${steps.length > 1 ? ` · ${index + 1}/${steps.length}` : ''}${state.hover !== null ? ' · AT CURSOR' : chosen === null && steps.length > 1 ? ' · LATEST' : ''}` : '';
  const span = node.querySelector('.stepper-label');
  if (span.innerHTML !== label) span.innerHTML = label;
}
/** Pick a logged step for a curve or media field; the last one means "follow the latest". */
function pickStep(key, index) {
  const steps = stepsFor(key);
  if (!steps.length) return;
  const i = Math.max(0, Math.min(steps.length - 1, index));
  if (i === steps.length - 1) state.stepPick.delete(key); else state.stepPick.set(key, steps[i]);
  refreshStepped(key);
}
function refreshStepped(key) {
  for (const node of document.querySelectorAll(`[data-stepper="${CSS.escape(key)}"]`)) syncStepper(node);
  for (const chart of [curveCharts.get(key), zoomChart?.key === key ? zoomChart : null]) {
    if (!chart) continue;
    const model = curveModel(key);
    if (model.sig !== chart.sig) { chart.sig = model.sig; chart.update(model); }
  }
  renderMediaField(key);
}

// ---------- layout: order, groups and pins per project ----------
function layout() {
  if (state.layout?.project !== state.project) {
    const saved = load(LAYOUT_KEY, {})[state.project] || {};
    state.layout = { project: state.project, groups: Array.isArray(saved.groups) ? saved.groups : [], order: saved.order && typeof saved.order === 'object' ? saved.order : {}, pinned: Array.isArray(saved.pinned) ? saved.pinned : [] };
  }
  return state.layout;
}
function saveLayout() {
  const { project, ...value } = layout(), all = load(LAYOUT_KEY, {});
  if (!value.groups.length && !value.pinned.length && !Object.values(value.order).some((keys) => keys.length)) delete all[project]; else all[project] = value;
  save(LAYOUT_KEY, all);
}
const customLayout = () => { const l = layout(); return Boolean(l.groups.length || l.pinned.length || Object.values(l.order).some((keys) => keys.length)); };
/** Saved positions first, in their saved order; anything not placed yet keeps its default order after them. */
const bySaved = (order) => (a, b) => { const i = order.indexOf(a), j = order.indexOf(b); return (i < 0) - (j < 0) || (i < 0 ? 0 : i - j); };
/**
 * The layout is stored per project as lists of metric names, so it applies to
 * every run there: a run without some metric simply skips it, and a metric no
 * layout mentions yet appears after the placed ones in its group.
 */
function arrange(groups) {
  const l = layout(), present = new Set(groups.flatMap((group) => group.charts));
  const pinned = l.pinned.filter((key) => present.has(key));
  const placed = groups.map((group) => ({ ...group, charts: group.charts.filter((key) => !pinned.includes(key)).sort(bySaved(l.order[group.name] || [])) }))
    .filter((group) => group.charts.length || group.values.length);
  const tiles = placed.filter((group) => group.charts.length), values = placed.filter((group) => !group.charts.length);
  tiles.sort((a, b) => bySaved(l.groups)(a.name, b.name));
  values.sort((a, b) => bySaved(l.groups)(a.name, b.name));
  return { pinned, tiles, values };
}

function renderMetrics() {
  const entries = view.ids.map((id) => state.datas.get(id)), loaded = entries.filter((entry) => entry?.loaded);
  const failed = entries.find((entry) => entry?.error && !entry.loaded);
  setHtml(part.note, !view.ids.length ? (wide.matches && state.loadedRuns && !view.route.detail ? '<div class="empty"><strong>NO RUNS YET</strong><p>Runs appear here as soon as they send their first values.</p></div>' : '')
    : failed ? `<div class="empty"><strong>HISTORY UNAVAILABLE</strong><p>${e(failed.error)}</p><button type="button" data-action="retry">RETRY</button></div>`
      : loaded.length < view.ids.length ? '<div class="loading tx-loading">LOADING HISTORY…</div>' : '');
  const groups = loaded.length ? metricGroups(loaded, state.filter) : [];
  const { pinned, tiles, values } = arrange(groups);
  const sig = JSON.stringify([view.ids.map((id) => [id, state.slots.get(id)]), loaded.length, pinned, tiles, values]);
  // Never rebuild under a drag in progress.
  if (sig !== state.sig.metrics && !state.dragging) {
    state.sig.metrics = sig;
    observer.disconnect(); charts.clear(); curveCharts.clear();
    const count = (group) => [group.charts.length ? `${group.charts.length} CHART${group.charts.length > 1 ? 'S' : ''}` : '', group.values.length ? `${group.values.length} VALUE${group.values.length > 1 ? 'S' : ''}` : ''].filter(Boolean).join(' · ');
    const tileHtml = (key) => `<div data-sort="${e(key)}" ${isCurveKey(key) ? 'data-curve' : 'data-key'}="${e(key)}"></div>`;
    const html = (group, movable = true) => `<details class="group" data-group="${e(group.name)}"${movable ? ` data-sort="${e(group.name)}"` : ''}${state.closed.has(group.name) ? '' : ' open'}><summary>${movable ? `<button type="button" class="group-move" data-move="${e(group.name)}" aria-label="Move group ${e(group.name)}; drag, or use the arrow keys">⠿</button>` : ''}<span class="group-name">${e(group.label || group.name)}</span><span class="group-meta">${count(group)}</span></summary>`
      + `${group.charts.length ? `<div class="tiles" data-list="${e(group.name)}">${group.charts.map(tileHtml).join('')}</div>` : ''}${group.values.length ? `<div class="values" data-values="${e(group.name)}"></div>` : ''}</details>`;
    part.metrics.innerHTML = (pinned.length ? html({ name: '@pinned', label: '★ PINNED', charts: pinned, values: [] }, false) : '') + tiles.map((group) => html(group)).join('')
      || (loaded.length === view.ids.length && view.ids.length && !groups.length ? `<div class="empty"><strong>${state.filter ? '0 METRICS MATCH' : 'NO METRICS YET'}</strong><p>${state.filter ? `Nothing matches “${e(state.filter)}”.` : 'This run has not logged any numeric value.'}</p>${state.filter ? '<button type="button" data-action="clear-filter">CLEAR FILTER</button>' : ''}</div>` : '');
    part.values.innerHTML = values.map((group) => html(group)).join('');
    const pins = new Set(layout().pinned);
    const extra = (key) => `<button type="button" class="tile-move" data-move="${e(key)}" aria-label="Move ${e(key)}; drag, or use the arrow keys">⠿</button><button type="button" class="tile-pin" data-pin="${e(key)}" aria-pressed="${pins.has(key)}" aria-label="${pins.has(key) ? 'Unpin' : 'Pin'} ${e(key)}">${pins.has(key) ? '★' : '☆'}</button>`;
    for (const host of part.metrics.querySelectorAll('[data-key]')) {
      const chart = mountTile(host, { key: host.dataset.key, title: shortKey(host.dataset.key), onHover: setHover, onZoom: openZoom, onRange: setRange, extra: extra(host.dataset.key) });
      charts.set(chart.key, chart); chartByEl.set(host, chart); observer.observe(host);
    }
    for (const host of part.metrics.querySelectorAll('[data-curve]')) {
      const key = host.dataset.curve, chart = mountTile(host, { key, title: shortKey(key), curve: true, onZoom: openZoom, extra: extra(key) });
      host.insertAdjacentHTML('beforeend', stepperHtml(key));
      curveCharts.set(key, chart); chartByEl.set(host, chart); observer.observe(host);
    }
  }
  for (const [key, chart] of charts) {
    const model = tileModel(key);
    if (model.sig !== chart.sig) { chart.sig = model.sig; chart.update(model); chart.hover(state.hover); }
    if (chart.visible) loadExact(key);
  }
  for (const [key, chart] of curveCharts) { const model = curveModel(key); if (model.sig !== chart.sig) { chart.sig = model.sig; chart.update(model); } }
  if (zoomChart) { const model = zoomChart.curve ? curveModel(zoomChart.key) : tileModel(zoomChart.key); if (model.sig !== zoomChart.sig) { zoomChart.sig = model.sig; zoomChart.update(model); } if (!zoomChart.curve) loadExact(zoomChart.key); }
  for (const node of document.querySelectorAll('[data-stepper]')) syncStepper(node);
  $('reset-layout').hidden = !customLayout();
  for (const host of el.groups.querySelectorAll('[data-values]')) {
    const name = host.dataset.values, keys = groups.find((group) => group.name === name)?.values || [];
    // Repeated key paths become headings; sections that differ only in their first
    // part become one table (one column each). Long groups show their first rows.
    const blocks = valueLayout(keys, { matrix: !view.multi }), latest = (key, id) => { const entry = state.datas.get(id); return entry?.loaded ? seriesPoints(entry.series.get(key)).at(-1) : null; };
    const units = blocks.reduce((sum, block) => sum + (block.type === 'list' ? block.items.length : block.rows.length), 0);
    const open = state.expanded.has(name) || units <= VALUES_SHOWN + 3;
    let shown = 0;
    const heading = (path) => (path ? `<div class="val-sec">${e(path.replaceAll('/', ' / '))}</div>` : '');
    const body = blocks.map((block) => {
      if (block.type === 'matrix') {
        const rows = block.rows.filter(() => open || shown++ < VALUES_SHOWN);
        if (!rows.length) return '';
        return `${heading(block.path)}<div class="vt-wrap"><table class="vt"><thead><tr><th></th>${block.columns.map((column) => `<th>${e(column)}</th>`).join('')}</tr></thead><tbody>${rows.map((row) => `<tr><th title="${e(row.leaf)}">${e(row.leaf)}</th>${block.columns.map((column) => {
          const key = row.cells[column], point = key ? latest(key, view.ids[0]) : null;
          return `<td${key ? ` title="${e(`${key}${point ? ` = ${point.value}` : ''}`)}"` : ''}>${key ? e(formatMetric(key, point?.value)) : ''}</td>`;
        }).join('')}</tr>`).join('')}</tbody></table></div>`;
      }
      const rows = block.items.filter(() => open || shown++ < VALUES_SHOWN);
      if (!rows.length) return '';
      return `${heading(block.path)}${rows.map(({ key, leaf }) => `<div class="val"><span class="val-key" title="${e(key)}">${e(leaf).replaceAll('_', '_<wbr>')}</span><span class="val-nums">${view.ids.map((id) => {
        const point = latest(key, id);
        return `<span>${view.multi ? marker(state.slots.get(id)) : ''}<b title="${e(point ? String(point.value) : '')}">${e(formatMetric(key, point?.value))}</b></span>`;
      }).join('')}</span></div>`).join('')}`;
    }).join('');
    const more = units > VALUES_SHOWN + 3 ? `<button type="button" class="val-more" data-expand="${e(name)}" aria-expanded="${open}">${open ? 'SHOW FEWER' : `SHOW ${units - VALUES_SHOWN} MORE ROWS`}</button>` : '';
    host.classList.toggle('multi', view.multi);
    host.style.setProperty('--runs', view.multi ? view.ids.length : 1);
    setHtml(host, body + more);
  }
}
// Utilisation as ink lightness (never hue); a missing minute keeps the no-data stipple.
const pct = (value) => (value === null ? '—' : `${Math.round(value)}%`);
const gib = (used, total) => (used === null ? null : `${used.toFixed(1)}${total ? ` / ${total.toFixed(0)}` : ''} GiB`);
function meter(value) {
  const p = value === null ? 0 : Math.max(0, Math.min(100, value));
  return `<span class="sys-bar${value !== null && value < 10 ? ' hatch' : ''}${value === null ? ' tx-unk' : ''}" aria-hidden="true"><i style="width:${p}%"></i></span><b class="sys-pct">${pct(value)}</b>`;
}
// Each cell carries its reading in data-tip, shown by CSS on hover with no delay (a title waits ~1 s).
function cellWhen(b, fresh) {
  const n = SYSTEM_BUCKETS - 1 - b;
  if (fresh) return n === 0 ? 'this minute' : `${n} min ago`;
  return n === 0 ? 'last sampled minute' : `${n} min before last sample`;
}
function strip(values, what, fresh = true) {
  if (!values) return '<span class="sys-strip"></span>';
  return `<span class="sys-strip" role="img" aria-label="${what}, one cell per minute over the last ${SYSTEM_BUCKETS} minutes">${values.map((v, b) => (v === null ? `<i class="tx-unk" data-tip="no data · ${cellWhen(b, fresh)}"></i>` : `<i style="--p:${Math.round(Math.max(0, Math.min(100, v)))}" data-tip="${pct(v)} · ${cellWhen(b, fresh)}"></i>`)).join('')}</span>`;
}
// Single-run rows end in three table columns (memory, temperature, power); multi-run rows in one summary cell.
const sysCols = (cols) => `<span class="sys-cols">${cols.map((c) => `<span class="sys-more">${c || ''}</span>`).join('')}</span>`;
const sysRow = (name, value, history, what, fresh, cols = ['', '', '']) => `<div class="sys-row"><span class="sys-name">${name}</span>${meter(value)}${strip(history, what, fresh)}${sysCols(cols)}</div>`;
function renderSystem() {
  const items = view.ids.map((id) => ({ id, run: state.runs.get(id), sum: systemSummary(state.systems.get(id), now()) }));
  const shown = items.filter((item) => item.sum);
  if (!shown.length) { setHtml(part.system, ''); return shown; }
  const latest = Math.max(...shown.map((item) => item.sum.at)), fresh = shown.some((item) => item.sum.fresh);
  const head = (cols) => `<div class="sys-row sys-head t-label" aria-hidden="true"><span></span><span>${fresh ? 'NOW' : 'LAST'}</span><span></span><span>LAST ${SYSTEM_BUCKETS} MIN</span>${sysCols(cols)}</div>`;
  const chips = (sum) => `${sum.idle ? '<span class="chip chip-idle">IDLE</span>' : ''}${sum.gpus.some((gpu) => gpu.throttled) && sum.fresh ? '<span class="chip chip-stale">THROTTLED</span>' : ''}`;
  let meta, body;
  if (!view.multi) {
    const { sum, run } = shown[0], node = slurmOf(run.config).node;
    meta = [sum.gpus.length ? `${sum.gpus.length} GPU${sum.gpus.length > 1 ? 'S' : ''}` : 'NO GPU', node, fresh ? `SAMPLED ${ageShort(latest, now())} AGO` : `LAST SAMPLE ${ageShort(latest, now())} AGO`].filter(Boolean).map(e).join(' · ');
    body = sum.gpus.map((gpu) => sysRow(`GPU${gpu.index}`, gpu.util, gpu.history, `GPU ${gpu.index} utilisation`, sum.fresh, [gib(gpu.memUsed, gpu.memTotal), gpu.temp === null ? null : `${Math.round(gpu.temp)} °C`, gpu.power === null ? null : `${Math.round(gpu.power)}${gpu.powerLimit ? ` / ${Math.round(gpu.powerLimit)}` : ''} W`])).join('')
      + sysRow('CPU', sum.cpu, sum.cpuHistory, 'CPU utilisation', sum.fresh)
      + sysRow('RAM', sum.ram, null, '', sum.fresh, [gib(sum.memUsed, sum.memTotal)]);
    body = `<div class="sys sys-single${sum.fresh ? '' : ' sys-old'}">${chips(sum) ? `<div class="sys-flags">${chips(sum)}</div>` : ''}${head(['MEMORY', 'TEMP', 'POWER'])}${body}</div>`;
  } else {
    meta = `${shown.length} OF ${items.length} RUNS SAMPLED · GPU MEAN`;
    body = `<div class="sys sys-multi">${head(['GPUS · GPU MEMORY · HOST'])}${items.map(({ id, run, sum }) => {
      const name = `${marker(state.slots.get(id))}<span class="sys-run" title="${e(run.name)}">${e(displayName(run))}</span>`;
      if (!sum) return `<div class="sys-row sys-none"><span class="sys-name">${name}</span><span class="sys-more">No system samples.</span></div>`;
      const more = [sum.gpus.length ? `${sum.gpus.length}× GPU` : 'NO GPU', gib(sum.gpuMemUsed, sum.gpuMemTotal), `CPU ${pct(sum.cpu)}`, `RAM ${pct(sum.ram)}`, sum.fresh ? null : `${ageShort(sum.at, now())} ago`].filter(Boolean).join(' · ');
      return `<div class="sys-row${sum.fresh ? '' : ' sys-old'}"><span class="sys-name">${name}${chips(sum)}</span>${meter(sum.gpuUtil)}${strip(sum.gpuHistory, e(`${displayName(run)} mean GPU utilisation`), sum.fresh)}${sysCols([e(more)])}</div>`;
    }).join('')}</div>`;
  }
  setHtml(part.system, `<details class="group" data-group="@system"${state.closed.has('@system') ? '' : ' open'}><summary><span class="group-name">SYSTEM</span><span class="group-meta">${meta}</span></summary>${body}</details>`);
  return shown;
}
function renderAlert(systems = []) {
  const host = $('run-alert');
  if (state.project !== alertProject) {
    alertProject = state.project;
    previousAlerts = new Map(); runAlert = null;
  }
  const idleById = new Map(systems.map(({ id, sum }) => [id, sum.idle]));
  const seen = new Map();
  for (const { run, status } of view.sorted) {
    const before = previousAlerts.get(run.id);
    const idle = idleById.get(run.id);
    seen.set(run.id, { code: status.code, idle: idle ?? before?.idle });
    if (!before) continue;
    const transition = before.code !== status.code && ['fail', 'stale'].includes(status.state) ? status.code : '';
    const code = transition || (idle && before.idle === false ? 'IDLE' : '');
    if (code) runAlert = { id: run.id, code, name: displayName(run) };
  }
  previousAlerts = seen;
  if (runAlert && !state.runs.has(runAlert.id)) runAlert = null;
  host.hidden = !runAlert;
  setHtml(host, runAlert ? `<a href="${link(state.project, [runAlert.id])}">${e(runAlert.code)} · ${e(runAlert.name)}</a><button type="button" data-action="dismiss-alert" aria-label="Dismiss run alert">×</button>` : '');
}
function mediaFields() {
  const fields = new Map();
  for (const id of view.ids) {
    const entry = state.datas.get(id);
    if (!entry?.loaded) continue;
    for (const record of entry.media) {
      if (!fields.has(record.field)) fields.set(record.field, new Map());
      const perRun = fields.get(record.field);
      if (!perRun.has(id)) perRun.set(id, []);
      perRun.get(id).push(record);
    }
  }
  for (const perRun of fields.values()) for (const records of perRun.values()) records.sort((a, b) => a.step - b.step || String(a.timestamp).localeCompare(String(b.timestamp)));
  return fields;
}
// Media are grouped by name; one step bar per name moves every selected run to
// its record at (or just before) that step, like W&B's media panels.
function renderMedia() {
  const fields = mediaFields(), names = [...fields.keys()].sort((a, b) => a.localeCompare(b));
  const sig = JSON.stringify([view.ids.map((id) => state.slots.get(id)), names]);
  if (sig !== state.sig.media) {
    state.sig.media = sig;
    part.media.innerHTML = names.length ? `<details class="group" data-group="@media"${state.closed.has('@media') ? '' : ' open'}><summary><span class="group-name">MEDIA</span><span class="group-meta">${names.length} NAMED</span></summary><div class="media">${names.map((field) => `<section class="media-field" data-field="${e(field)}"><h3>${e(field)}</h3><div class="media-runs"></div>${stepperHtml(field)}</section>`).join('')}</div></details>` : '';
  }
  for (const field of names) renderMediaField(field, fields);
}
function renderMediaField(field, fields = null) {
  const section = part.media.querySelector(`[data-field="${CSS.escape(field)}"]`);
  if (!section) return;
  const perRun = (fields || mediaFields()).get(field) || new Map(), chosen = shownStep(field);
  const figure = (id, records) => {
    const shown = recordAt(records, chosen), run = state.runs.get(id), label = `${field} · step ${formatStep(shown.step)}`;
    const pieces = Object.entries(shown.images || {}).filter(([, image]) => image).map(([role, image]) => {
      const url = safeMediaUrl(image, media), tag = role === 'media' ? '' : `<span class="t-label">${e(role)}</span>`;
      if (!url) return `${tag}<p class="media-missing hatch">Media file unavailable.</p>`;
      if (/\.(mp4|webm)$/i.test(image.file_path || '')) return `${tag}<video controls playsinline preload="none" src="${e(url)}" aria-label="${e(label)}"></video>`;
      return `${tag}<button type="button" class="media-img" data-view="${e(url)}" data-title="${e(label)}" aria-label="Enlarge ${e(label)}"><img src="${e(url)}" alt="${e(label)}" loading="lazy" decoding="async"></button>`;
    }).join('');
    const firstUrl = safeMediaUrl(Object.values(shown.images || {})[0], media);
    const frame = shown.context?.frame !== undefined ? ` · frame ${e(shown.context.frame)}` : '';
    return `<figure class="media-item"><figcaption>${view.multi ? `${marker(state.slots.get(id))}<span class="media-run" title="${e(run.name)}">${e(displayName(run))}</span>` : ''}<span class="t-label">STEP ${formatStep(shown.step)}${frame}</span>${shown.generic && firstUrl ? `<a class="media-dl" href="${e(firstUrl)}" download="${e(shown.filename || '')}">DOWNLOAD</a>` : ''}</figcaption>${pieces}${shown.caption ? `<small>${e(shown.caption)}</small>` : ''}</figure>`;
  };
  setHtml(section.querySelector('.media-runs'), [...perRun].map(([id, records]) => figure(id, records)).join(''));
  syncStepper(section.querySelector('[data-stepper]'));
}
function renderConfig() {
  const runs = view.ids.map((id) => state.runs.get(id)), flats = runs.map((run) => flattenConfig(run.config));
  const keys = [...new Set(flats.flatMap((flat) => Object.keys(flat)))].sort();
  const sig = JSON.stringify([view.ids.map((id) => state.slots.get(id)), state.diffOnly, flats]);
  if (sig === state.sig.config) return;
  state.sig.config = sig;
  if (!keys.length) { part.config.innerHTML = ''; return; }
  let body, meta = `${keys.length} KEYS`;
  if (!view.multi) body = `<div class="values">${keys.map((key) => `<div class="val"><span class="val-key">${e(key)}</span><span class="val-nums"><b>${e(configText(flats[0][key]))}</b></span></div>`).join('')}</div>`;
  else {
    const differs = (key) => new Set(flats.map((flat) => configText(flat[key]))).size > 1;
    const changed = keys.filter(differs), shown = state.diffOnly ? changed : [...changed, ...keys.filter((key) => !changed.includes(key))];
    meta = `${changed.length} OF ${keys.length} KEYS DIFFER`;
    body = `<div class="cfg-tools"><button type="button" data-action="diff" aria-pressed="${state.diffOnly}">${state.diffOnly ? '■' : '□'} ONLY DIFFERENCES</button></div><div class="cfg-scroll"><table class="cfg"><thead><tr><th>KEY</th>${runs.map((run) => `<th>${marker(state.slots.get(run.id))} ${e(displayName(run))}</th>`).join('')}</tr></thead><tbody>`
      + `${shown.map((key) => `<tr${changed.includes(key) ? ' class="diff"' : ''}><td>${changed.includes(key) ? '≠ ' : ''}${e(key)}</td>${flats.map((flat) => `<td>${e(configText(flat[key]))}</td>`).join('')}</tr>`).join('') || `<tr><td colspan="${runs.length + 1}">These runs share the same configuration.</td></tr>`}</tbody></table></div>`;
  }
  part.config.innerHTML = `<details class="group" data-group="@config"${state.closed.has('@config') ? '' : ' open'}><summary><span class="group-name">CONFIG</span><span class="group-meta">${meta}</span></summary>${body}</details>`;
}
function renderToolbar() {
  el.toolbar.hidden = !view.ids.length;
  el.toolbar.classList.toggle('opts-open', state.toolbarOpen);
  el.tbToggle.setAttribute('aria-expanded', String(state.toolbarOpen));
  const zoomChip = $('zoom-chip');
  zoomChip.hidden = !state.xRange;
  if (state.xRange) zoomChip.textContent = `STEPS ${formatStep(Math.round(state.xRange[0]))}–${formatStep(Math.round(state.xRange[1]))} ×`;
  el.tbToggle.textContent = `Y ${state.scale.toUpperCase()} · SMOOTH ${{ 0: 'OFF', 0.6: 'LOW', 0.9: 'HIGH' }[Number(state.smooth)] || 'OFF'} ${state.toolbarOpen ? '▴' : '▾'}`;
  for (const button of el.toolbar.querySelectorAll('[data-scale]')) button.setAttribute('aria-pressed', String(button.dataset.scale === state.scale));
  for (const button of el.toolbar.querySelectorAll('[data-smooth]')) button.setAttribute('aria-pressed', String(Number(button.dataset.smooth) === Number(state.smooth)));
}
function renderClock() {
  const clock = now();
  renderSync();
  // An age update keeps existing nodes, focus and scroll position.
  for (const node of visibleAges) updateAge(node, clock);
  const changed = view.sorted.some(({ run, status }) => {
    const next = statusOf(run, clock);
    return next.state !== status.state || next.code !== status.code || next.scheduler !== status.scheduler;
  });
  if (changed && !pointerDown) {
    render();
    loadSelected().then((loaded) => { if (loaded) render(); }).catch(() => {});
  } else if (view.ids.length) {
    renderHead(true);
    const minute = Math.floor(clock / 60_000);
    if (state.sig.systemMinute !== minute) {
      state.sig.systemMinute = minute;
      renderAlert(renderSystem());
    }
  }
}
function render() {
  view = computeView();
  document.body.classList.toggle('show-detail', view.route.detail);
  renderProjects(); renderSync(); renderList(false); renderHead(false);
  renderToolbar(); renderAlert(renderSystem()); renderMetrics();
  renderExports();
  if (view.ids.length) { renderMedia(); renderConfig(); } else { part.media.innerHTML = ''; part.config.innerHTML = ''; state.sig.media = state.sig.config = null; }
  const first = view.ids.length === 1 ? state.runs.get(view.ids[0]) : null;
  document.title = `${first ? `${view.status.get(first.id)?.live ? '▶ ' : ''}${displayName(first)} · ` : view.multi ? `${view.ids.length} runs · ` : ''}Runs`;
}

// ---------- interaction ----------
/** Zoom every step chart to the same step range (null: all steps). */
function setRange(range) { state.xRange = range; state.exact.clear(); render(); }
let followFrame = 0;
function setHover(step) {
  const changed = state.hover !== step;
  state.hover = step;
  for (const chart of charts.values()) chart.hover(step);
  // Curves and media follow the cursor (once per frame).
  if (changed && !followFrame) followFrame = requestAnimationFrame(() => {
    followFrame = 0;
    const fields = mediaFields();
    for (const node of document.querySelectorAll('[data-stepper]')) syncStepper(node);
    for (const [key, chart] of curveCharts) { const model = curveModel(key); if (model.sig !== chart.sig) { chart.sig = model.sig; chart.update(model); } }
    if (zoomChart?.curve) { const model = curveModel(zoomChart.key); if (model.sig !== zoomChart.sig) { zoomChart.sig = model.sig; zoomChart.update(model); } }
    for (const field of fields.keys()) renderMediaField(field, fields);
  });
  if (!zoomChart?.curve) zoomChart?.hover(step);
}
function openZoom(key) {
  el.zoomTitle.textContent = key;
  const curve = isCurveKey(key);
  zoomChart = mountTile(el.zoomTile, { key, title: key, onHover: setHover, onRange: setRange, curve });
  zoomChart.curve = curve;
  if (curve) el.zoomTile.insertAdjacentHTML('beforeend', stepperHtml(key));
  zoomChart.setVisible(true);
  const model = curve ? curveModel(key) : tileModel(key);
  for (const node of el.zoomTile.querySelectorAll('[data-stepper]')) syncStepper(node);
  zoomChart.sig = model.sig; zoomChart.update(model);
  el.zoom.showModal();
  renderExports();
  if (!curve) loadExact(key);
}
function renderExports() {
  const key = zoomChart?.key;
  const files = state.generation && key && !zoomChart.curve ? view.ids.filter((id) => state.datas.get(id)?.series.has(key)) : [];
  setHtml($('zoom-exports'), files.map((id) => {
    const url = data.exportUrl(state.project, id, key, state.xRange);
    const label = files.length > 1 ? `CSV · ${displayName(state.runs.get(id))}` : 'EXPORT CSV';
    return `<a href="${e(url)}" download>${e(label)}</a>`;
  }).join(''));
}
function togglePick(id) {
  let ids = view.following ? (view.ids.includes(id) ? [id] : [...view.ids, id]) : view.ids.includes(id) ? view.ids.filter((other) => other !== id) : [...view.ids, id];
  ids = ids.slice(0, MAX_PICKS);
  if (!ids.length) remember([]);
  location.hash = link(state.project, ids, wide.matches || view.route.detail ? ids.length > 0 : false);
}
// One button cycles AUTO (follow the system) → LIGHT → DARK, and says which is active.
const THEMES = { system: 'AUTO', light: 'LIGHT', dark: 'DARK' };
function toggleSide() {
  state.sideCollapsed = !state.sideCollapsed;
  save('runs.live.side', state.sideCollapsed);
  document.body.classList.toggle('side-collapsed', state.sideCollapsed);
}
// ---------- keyboard ----------
// ↑/↓ (or j/k) walk the run list, Enter opens, x adds or removes the focused
// run from the comparison, Esc clears the selection (back to following), [ folds the list.
function typing(target) { return Boolean(target.closest?.('input, select, textarea, [contenteditable], dialog[open]')) || Boolean(target.closest?.('[data-move]')); }
document.addEventListener('keydown', (event) => {
  if (event.metaKey || event.ctrlKey || event.altKey || typing(event.target)) return;
  const rows = [...el.list.querySelectorAll('.row-link')];
  const current = event.target.closest?.('[data-run]');
  const step = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[event.key];
  if (step && rows.length && (current || event.target === document.body || el.list.contains(event.target))) {
    event.preventDefault();
    // From outside the list, start on the open run (or the first row).
    const from = current ? rows.indexOf(current) + step : Math.max(0, rows.findIndex((row) => view.ids.includes(row.dataset.run)));
    rows[Math.max(0, Math.min(rows.length - 1, from))].focus();
    return;
  }
  if (event.key === 'x' && current) { event.preventDefault(); togglePick(current.dataset.run); return; }
  if (event.key === '[' && wide.matches) { event.preventDefault(); toggleSide(); return; }
  if (event.key === 'Escape' && state.hover === null && view.ids.length && !view.following) { remember([]); location.hash = link(state.project); }
});
function applyTheme() {
  if (state.theme === 'system') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = state.theme;
  const next = { system: 'light', light: 'dark', dark: 'system' }[state.theme] || 'light', button = $('theme');
  button.textContent = THEMES[state.theme] || 'AUTO';
  button.title = state.theme === 'system' ? 'Theme follows the system. Click for light.' : `Theme: ${state.theme}. Click for ${next === 'system' ? 'automatic (follow the system)' : next}.`;
  button.setAttribute('aria-label', `Theme: ${state.theme === 'system' ? 'automatic, follows the system' : state.theme}. Change theme.`);
}
async function selectionChanged() {
  render();
  try { await loadSelected(); } catch (error) { state.error = error.message || String(error); }
  render();
}

document.addEventListener('pointerdown', (event) => { pointerDown = true; if (state.hover !== null && !event.target.closest('.tile-plot')) setHover(null); });
// A mouse that moved off the charts clears the cursor (WebKit may skip pointerleave after a drag).
document.addEventListener('pointermove', (event) => { if (event.pointerType === 'mouse' && !event.buttons && state.hover !== null && !event.target.closest?.('.tile-plot')) setHover(null); });

// ---------- step bars ----------
document.addEventListener('input', (event) => {
  const node = event.target.closest('[data-stepper]');
  if (node && event.target.type === 'range') pickStep(node.dataset.stepper, Number(event.target.value));
});
document.addEventListener('pointerdown', (event) => { if (event.target.closest('[data-stepper] input')) state.dragging = 'stepper'; });

// ---------- moving charts and groups ----------
// Drag a ⠿ handle (mouse, pen or touch) within its list; or focus it and use
// the arrow keys. The new order is saved per project.
let move = null;
function commitOrder(list) {
  const l = layout(), keys = [...list.children].map((child) => child.dataset.sort).filter(Boolean);
  if (list.dataset.list === '@pinned') l.pinned = keys;
  else if (list.dataset.list) l.order[list.dataset.list] = keys;
  else l.groups = [...part.metrics.children, ...part.values.children].map((child) => child.dataset.sort).filter(Boolean);
  saveLayout();
}
function moveItem(item, delta) {
  const list = item.parentElement, items = [...list.children].filter((child) => child.dataset.sort), index = items.indexOf(item), target = items[index + delta];
  if (!target) return false;
  list.insertBefore(item, delta > 0 ? target.nextSibling : target);
  commitOrder(list);
  return true;
}
document.addEventListener('pointerdown', (event) => {
  const handle = event.target.closest('[data-move]'), item = handle?.closest('[data-sort]');
  if (!item || event.button > 0) return;
  event.preventDefault();
  move = { handle, item, list: item.parentElement, id: event.pointerId, x: event.clientX, y: event.clientY, moved: false };
  handle.setPointerCapture?.(event.pointerId);
});
document.addEventListener('pointermove', (event) => {
  if (!move || event.pointerId !== move.id) return;
  if (!move.moved && Math.hypot(event.clientX - move.x, event.clientY - move.y) < 5) return;
  if (!move.moved) { move.moved = true; state.dragging = 'layout'; move.item.classList.add('is-moving'); document.body.classList.add('moving'); }
  const scroller = wide.matches ? el.detail : document.scrollingElement;
  if (event.clientY < 70) scroller.scrollBy(0, -18); else if (event.clientY > innerHeight - 70) scroller.scrollBy(0, 18);
  const under = document.elementFromPoint(event.clientX, event.clientY)?.closest('[data-sort]');
  const target = under && under !== move.item && under.parentElement === move.list ? under : null;
  if (!target) return;
  const items = [...move.list.children];
  move.list.insertBefore(move.item, items.indexOf(target) > items.indexOf(move.item) ? target.nextSibling : target);
});
function endMove(event) {
  if (!move || (event && event.pointerId !== move.id)) return;
  const done = move;
  move = null;
  done.item.classList.remove('is-moving'); document.body.classList.remove('moving');
  if (done.moved) { commitOrder(done.list); state.dragging = false; render(); }
}
document.addEventListener('pointerup', (event) => { endMove(event); if (state.dragging === 'stepper') { state.dragging = false; render(); } });
document.addEventListener('pointercancel', endMove);
document.addEventListener('keydown', (event) => {
  const handle = event.target.closest?.('[data-move]');
  if (!handle) return;
  const delta = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[event.key];
  if (!delta) return;
  event.preventDefault();
  const key = handle.dataset.move;
  if (moveItem(handle.closest('[data-sort]'), delta)) { render(); document.querySelector(`[data-move="${CSS.escape(key)}"]`)?.focus(); }
});
for (const name of ['pointerup', 'pointercancel']) document.addEventListener(name, () => { pointerDown = false; });
document.addEventListener('click', (event) => {
  const pick = event.target.closest('[data-pick]');
  if (pick) { togglePick(pick.dataset.pick); return; }
  // A move handle inside a group heading must not fold the group.
  if (event.target.closest('[data-move]')) { event.preventDefault(); return; }
  const by = event.target.closest('[data-step-by]');
  if (by) { const node = by.closest('[data-stepper]'); pickStep(node.dataset.stepper, Number(node.querySelector('input').value) + Number(by.dataset.stepBy)); return; }
  const pin = event.target.closest('[data-pin]')?.dataset.pin;
  if (pin !== undefined) { const l = layout(); l.pinned = l.pinned.includes(pin) ? l.pinned.filter((key) => key !== pin) : [...l.pinned, pin]; saveLayout(); render(); return; }
  const action = event.target.closest('[data-action]')?.dataset.action;
  if (action === 'clear-search') { state.query = el.search.value = ''; state.listLimit = 200; render(); }
  if (action === 'clear-filter') { state.filter = el.filter.value = ''; render(); }
  if (action === 'clear-picks') { remember([]); location.hash = link(state.project); }
  if (action === 'older') { state.showOlder = !state.showOlder; render(); }
  if (action === 'more-runs') { state.listLimit += 200; render(); }
  if (action === 'dismiss-alert') { runAlert = null; renderAlert(); }
  if (action === 'reset-layout') { const all = load(LAYOUT_KEY, {}); delete all[state.project]; save(LAYOUT_KEY, all); state.layout = null; render(); }
  if (action === 'side') toggleSide();
  if (action === 'unzoom') setRange(null);
  if (action === 'toolbar') { state.toolbarOpen = !state.toolbarOpen; render(); }
  if (action === 'retry') { for (const entry of state.datas.values()) entry.error = null; tick(); }
  if (action === 'diff') { state.diffOnly = !state.diffOnly; render(); }
  const expand = event.target.closest('[data-expand]')?.dataset.expand;
  if (expand !== undefined) { if (state.expanded.has(expand)) state.expanded.delete(expand); else state.expanded.add(expand); render(); }
  const scale = event.target.closest('[data-scale]');
  if (scale) { state.scale = scale.dataset.scale; save('runs.live.scale', state.scale); render(); }
  const smooth = event.target.closest('[data-smooth]');
  if (smooth) { state.smooth = Number(smooth.dataset.smooth); save('runs.live.smooth', state.smooth); render(); }
  const shown = event.target.closest('[data-view]');
  if (shown) { el.viewerTitle.textContent = shown.dataset.title; el.viewerImg.src = shown.dataset.view; el.viewerImg.alt = shown.dataset.title; el.viewer.showModal(); }
  if (event.target.closest('[data-close]') || event.target === el.zoom || event.target === el.viewer) event.target.closest('dialog').close();
});
el.zoom.addEventListener('close', () => { zoomChart = null; el.zoomTile.replaceChildren(); });
el.viewer.addEventListener('close', () => { el.viewerImg.removeAttribute('src'); });
$('theme').addEventListener('click', () => { state.theme = { system: 'light', light: 'dark', dark: 'system' }[state.theme] || 'system'; save('runs.live.theme', state.theme); applyTheme(); });
el.project.addEventListener('change', () => { location.hash = link(el.project.value); });
el.search.addEventListener('input', () => { state.query = el.search.value; state.listLimit = 200; render(); });
el.filter.addEventListener('input', () => { state.filter = el.filter.value; render(); });
el.groups.addEventListener('change', (event) => {
  // (Media steps are chosen with the step bar; see the input handler.)
});
el.groups.addEventListener('toggle', (event) => {
  const name = event.target.dataset?.group;
  if (!name) return;
  if (event.target.open) state.closed.delete(name); else state.closed.add(name);
  save('runs.live.closed', [...state.closed]);
}, true);
document.addEventListener('keydown', (event) => {
  if (event.key === '/' && !event.target.closest('input, select, textarea') && !event.metaKey && !event.ctrlKey) { event.preventDefault(); (document.body.classList.contains('show-detail') && !wide.matches ? el.filter : el.search).focus(); }
  if (event.key === 'Escape' && state.hover !== null) setHover(null);
});
window.addEventListener('hashchange', () => {
  const r = route();
  if (r.project && r.project !== state.project && state.projects.some((p) => p.name === r.project)) { openProject(r.project); noteSelection(); render(); tick(); }
  else { noteSelection(); selectionChanged(); }
  // A new project or selection starts at the top of the page.
  if (!wide.matches) window.scrollTo(0, 0);
  else el.detail.scrollTo(0, 0);
});
wide.addEventListener('change', () => selectionChanged());
document.addEventListener('visibilitychange', () => { if (document.hidden) { clearTimeout(timer); saveSnapshot(true); } else tick(); });
window.addEventListener('pagehide', () => saveSnapshot(true));
// Desktop: start loading a run's history while the pointer rests on its row.
let prefetch = null;
el.list.addEventListener('pointerover', (event) => {
  const row = event.target.closest('[data-run]');
  if (event.pointerType !== 'mouse' || !row || prefetch?.id === row.dataset.run) return;
  clearTimeout(prefetch?.timer);
  const id = row.dataset.run;
  prefetch = { id, timer: setTimeout(() => { if (!view.ids.includes(id)) loadRun(id).catch(() => {}); }, 120) };
});
el.list.addEventListener('pointerleave', () => { clearTimeout(prefetch?.timer); prefetch = null; });
setInterval(() => { if (!document.hidden) renderClock(); }, 1000);

new ResizeObserver(() => document.documentElement.style.setProperty('--toolbar-h', `${el.toolbar.hidden ? 0 : el.toolbar.offsetHeight}px`)).observe(el.toolbar);

// ---------- boot ----------
applyTheme();
document.body.classList.toggle('side-collapsed', state.sideCollapsed);
const loadOptions = fetch('./runs.config.json').then(async (response) => {
  if (response.ok) options = (await response.json()).live || {};
}).catch(() => {});
// Draw from the saved copy (if any) before the first network round trip.
const initialProject = route().project || (demo ? null : load('runs.live.project', null));
if (await restoreSnapshot(initialProject)) { noteSelection(); render(); }
const firstProjects = loadProjects().then(() => {
  if (state.project && !state.loadedRuns && !state.projects.some((item) => item.name === state.project)) {
    openProject(null); chooseProject(); noteSelection(); render(); tick();
  } else renderProjects();
}).catch((error) => { state.error = error.message || String(error); });
data.mediaDir().then((dir) => { media.mediaDir = dir; render(); }).catch(() => {});
await loadOptions;
if (!demo && route().project && !state.project && !state.projectsAt) openProject(route().project);
if (!state.project) await firstProjects;
chooseProject();
noteSelection();
render();
tick();
