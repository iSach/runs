// Pure helpers for the live view: naming, status, row ingestion, grouping.
// Nothing here touches the DOM or the network.
import { previewRecords } from '../previews.js';
import { schedulerState } from '../derive.js';
import { formatValue } from '../format.js';

const TERMINAL = new Set(['COMPLETED', 'FAILED', 'TIMEOUT', 'OUT_OF_MEMORY', 'CANCELLED', 'NODE_FAIL', 'PREEMPTED']);
const CODE = { OUT_OF_MEMORY: 'OOM', NODE_FAIL: 'NODE FAIL', COMPLETED: 'DONE' };
// The training script's own account of how it ended (`_event/outcome`, see client/upload_journal.py).
// 4 (unknown) is deliberately absent: it says nothing.
const OUTCOME = { 1: ['done', 'DONE', 'completed'], 2: ['fail', 'FAILED', 'failed'], 3: ['fail', 'STOPPED', 'interrupted'] };

export const time = (value) => {
  if (value == null || value === '') return null;
  const parsed = typeof value === 'number' ? value : Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
};
export const hiddenKey = (key) => key.startsWith('_') || key.startsWith('monitor/');
export const slurmOf = (config) => config?.runs_slurm || config?._slurm || {};
export const activityAt = (run) => run.lastProducedAt ?? run.lastAt;

/** Runs are named `<cluster>-<job>-<experiment>`; the shared prefix hides the useful part. */
export function displayName(run) {
  const { cluster, job_id: job } = slurmOf(run.config);
  for (const prefix of [cluster && job ? `${cluster}-${job}-` : null, job ? `${job}-` : null]) {
    if (prefix && run.name.startsWith(prefix) && run.name.length > prefix.length) return run.name.slice(prefix.length);
  }
  return run.name;
}

export function ageShort(then, now = Date.now()) {
  const at = time(then);
  if (at === null) return '—';
  const seconds = Math.max(0, Math.floor((now - at) / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h${minutes % 60 ? `${String(minutes % 60).padStart(2, '0')}m` : ''}`;
  return `${Math.floor(minutes / 1440)}d`;
}
export function duration(ms) {
  if (!Number.isFinite(ms) || ms < 0) return '—';
  const minutes = Math.floor(ms / 60000);
  if (minutes < 1) return `${Math.floor(ms / 1000)}s`;
  if (minutes < 60) return `${minutes}m`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h${String(minutes % 60).padStart(2, '0')}m`;
  return `${Math.floor(minutes / 1440)}d${Math.floor((minutes % 1440) / 60)}h`;
}

/**
 * A run is live while data keeps arriving. Only the scheduler may say a run
 * failed or completed; silence is shown as silence (its age), never as failure.
 */
export function runStatus(run, now = Date.now(), sched = null, options = {}) {
  const floor = (options.liveMinutes ?? 5) * 60000, cap = (options.liveMaxMinutes ?? 45) * 60000;
  const lastAt = time(activityAt(run)), firstAt = time(run.firstProducedAt ?? run.firstAt);
  const gap = lastAt !== null && firstAt !== null && run.rows > 1 ? (lastAt - firstAt) / (run.rows - 1) : 0;
  const fresh = lastAt !== null && now - lastAt <= Math.min(cap, Math.max(floor, 3 * gap));
  const job = slurmOf(run.config).job_id;
  const raw = job && sched?.row ? sched.row[`job/${job}/state`] : undefined;
  const observed = typeof raw === 'number' ? schedulerState(raw) : raw || null;
  const schedFresh = sched?.observedAt != null && now - sched.observedAt <= (options.schedulerMinutes ?? 15) * 60000;
  // The run's own report wins: it is about exactly this attempt, while a requeued Slurm job can reuse its id.
  if (OUTCOME[run.outcome]) {
    const [state, code, outcome] = OUTCOME[run.outcome];
    return { state, code, live: false, scheduler: observed, source: 'script', outcome };
  }
  if (observed && TERMINAL.has(observed)) return { state: observed === 'COMPLETED' ? 'done' : 'fail', code: CODE[observed] || observed, live: false, scheduler: observed };
  if (observed && schedFresh) {
    if (observed === 'PENDING' || observed === 'CONFIGURING') {
      if (fresh && lastAt > sched.observedAt) return { state: 'run', code: 'LIVE', live: true, scheduler: observed };
      return { state: 'queue', code: 'QUEUED', live: false, scheduler: observed };
    }
    if (observed === 'RUNNING' || observed === 'COMPLETING') return fresh ? { state: 'run', code: 'LIVE', live: true, scheduler: observed } : { state: 'stale', code: 'STALE', live: true, scheduler: observed };
  }
  if (fresh) return { state: 'run', code: 'LIVE', live: true, scheduler: null };
  return { state: 'quiet', code: lastAt === null ? 'NO DATA' : '', live: false, scheduler: null };
}

const ENDING = { FAILED: 'it failed', TIMEOUT: 'time limit reached', OUT_OF_MEMORY: 'out of memory', CANCELLED: 'cancelled', NODE_FAIL: 'node failure', PREEMPTED: 'preempted' };
/** One plain sentence saying what a run's status means (hover text and the detail view). */
export function statusText(status, run, now = Date.now()) {
  const age = time(activityAt(run)) === null ? null : ageShort(activityAt(run), now);
  if (status.source === 'script') {
    return { completed: 'The training script reported it completed.', failed: 'The training script stopped on an error.',
      interrupted: 'The training script was interrupted (Ctrl-C or an exit call).' }[status.outcome];
  }
  switch (status.state) {
    case 'run': return `Running: new data ${age} ago.`;
    case 'stale': return age ? `Slurm says this job is running, but no data has arrived for ${age}.` : 'Slurm says this job is running, but no data has arrived yet.';
    case 'fail': return `Slurm ended this job: ${ENDING[status.scheduler] || status.scheduler.toLowerCase().replaceAll('_', ' ')}.`;
    case 'done': return 'Slurm reports this job completed.';
    case 'queue': return 'Waiting in the Slurm queue.';
    default: return age ? `No new data for ${age}, and no Slurm report on how it ended.` : 'No data received yet.';
  }
}

/** Merge an incremental per-run aggregate (rows with id > cursor) into the run list. */
export function mergeAggregate(runs, rows) {
  let cursor = 0;
  for (const row of rows) {
    cursor = Math.max(cursor, row.last_id || 0);
    let run = runs.get(row.run_id);
    // A run can report data before it appears in the run list; never drop it.
    if (!run) runs.set(row.run_id, run = { id: row.run_id, name: row.run_name || row.run_id, created_at: row.first_ts || null, config: {}, pendingConfig: true });
    run.rows = (run.rows || 0) + (row.n || 0);
    run.lastId = Math.max(run.lastId || 0, row.last_id || 0);
    if (Number.isFinite(row.last_step)) run.lastStep = Math.max(run.lastStep ?? -Infinity, row.last_step);
    // Distinct steps seen in one batch: exact on the first load, a lower bound after.
    if (Number.isFinite(row.steps)) run.steps = Math.max(run.steps || 0, row.steps);
    if (row.last_ts && (!run.lastAt || row.last_ts > run.lastAt)) run.lastAt = row.last_ts;
    if (row.first_ts && (!run.firstAt || row.first_ts < run.firstAt)) run.firstAt = row.first_ts;
    if (Number.isFinite(row.last_produced) && row.last_produced > 0) run.lastProducedAt = Math.max(run.lastProducedAt ?? 0, row.last_produced * 1000);
    if (Number.isFinite(row.first_produced) && row.first_produced > 0) run.firstProducedAt = Math.min(run.firstProducedAt ?? Infinity, row.first_produced * 1000);
    if (Number.isFinite(row.outcome)) run.outcome = row.outcome;
  }
  return cursor;
}

export function newRunData() { return { lastId: 0, rows: 0, marks: [], curves: new Map(), series: new Map(), media: [], mediaIds: new Set(), version: 0, stride: 1, loaded: false, error: null }; }

function parseMetrics(value) {
  if (typeof value !== 'string') return value || {};
  try { return JSON.parse(value); }
  catch { try { return JSON.parse(value.replace(/([:,[]\s*)-?(?:NaN|Infinity)(?=\s*[,}\]])/g, '$1null')); } catch { return {}; } }
}

/** Append raw metric rows ({id, step, timestamp, metrics}) to a run's series and media. */
export function ingestRows(data, rows) {
  for (const row of rows) {
    const metrics = parseMetrics(row.metrics);
    data.lastId = Math.max(data.lastId, row.id || 0); data.rows++;
    // Recent (step, time) pairs for the step rate behind the ETA.
    const produced = metrics['monitor/produced_unix'];
    const at = Number.isFinite(produced) && produced > 0 ? produced * 1000 : time(row.timestamp);
    if (at !== null && Number.isFinite(row.step) && (!data.marks.length || at >= data.marks.at(-1).at)) { data.marks.push({ step: row.step, at }); if (data.marks.length > 600) data.marks.splice(0, data.marks.length - 400); }
    let hasMedia = false;
    for (const [key, value] of Object.entries(metrics)) {
      // A logged 1-D curve (`TrainingRun.curve`): one record per step, scrubbed with a slider.
      if (isCurve(value)) {
        if (hiddenKey(key) || !Number.isFinite(row.step)) continue;
        if (!data.curves.has(key)) data.curves.set(key, []);
        const list = data.curves.get(key), record = curveRecord(value, row);
        const same = list.findIndex((item) => item.step === record.step);
        if (same >= 0) list[same] = record; else list.push(record);
        if (same < 0 && list.length > 1 && list.at(-2).step > record.step) list.sort((a, b) => a.step - b.step);
        continue;
      }
      if (value && typeof value === 'object') { hasMedia = true; continue; }
      if (hiddenKey(key) || typeof value !== 'number' || !Number.isFinite(value) || !Number.isFinite(row.step)) continue;
      let series = data.series.get(key);
      if (!series) data.series.set(key, series = { points: [], ordered: true, clean: null });
      const last = series.points.at(-1);
      if (last && row.step <= last.step) series.ordered = false;
      series.points.push({ step: row.step, value, t: row.timestamp });
      series.clean = null;
      series.revision = (series.revision || 0) + 1;
    }
    if (hasMedia) for (const record of previewRecords({ rows: [{ ...row, metrics }] })) {
      const id = record.id || `${row.id}:${record.field}`;
      if (data.mediaIds.has(id)) continue;
      data.mediaIds.add(id); data.media.push({ ...record, id });
    }
  }
  if (rows.length) data.version++;
  return data;
}

export const isCurve = (value) => Boolean(value) && typeof value === 'object' && value._type === 'runs.curve' && Array.isArray(value.y);
function curveRecord(value, row) {
  const n = value.y.length, xs = Array.isArray(value.x) && value.x.length === n ? value.x : null;
  const points = value.y.map((y, i) => ({ step: xs ? Number(xs[i]) : i, value: typeof y === 'number' && Number.isFinite(y) ? y : null }));
  const scale = (v) => (v === 'log' || v === 'linear' ? v : null);
  return { step: row.step, id: row.id, points, xLabel: typeof value.x_label === 'string' ? value.x_label : (xs ? null : 'index'), yLabel: typeof value.y_label === 'string' ? value.y_label : null, xScale: scale(value.x_scale), yScale: scale(value.y_scale), caption: typeof value.caption === 'string' ? value.caption : null };
}
/** The record shown for a chosen step: the latest at or before it, else the first. */
export function recordAt(records, step) {
  if (!records?.length) return null;
  if (step === null || step === undefined) return records.at(-1);
  let lo = 0, hi = records.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (records[mid].step <= step) lo = mid + 1; else hi = mid;
  }
  return records[Math.max(0, lo - 1)];
}

/** Points in step order; a step logged twice (resume) keeps the most recently received value. */
export function seriesPoints(series) {
  if (!series) return [];
  if (series.clean) return series.clean;
  if (series.ordered) return series.clean = series.points;
  const byStep = new Map();
  for (const point of series.points) byStep.set(point.step, point);
  return series.clean = [...byStep.values()].sort((a, b) => a.step - b.step);
}

export const groupOf = (key) => (key.includes('/') ? key.slice(0, key.indexOf('/')) : 'general');
export const shortKey = (key) => (key.includes('/') ? key.slice(key.indexOf('/') + 1) : key);

/**
 * Metric keys of the selected runs, grouped by prefix. A metric that never has
 * more than one point is a single value, not a curve: it goes into a table.
 */
export function metricGroups(datas, filter = '') {
  const counts = new Map();
  for (const data of datas) for (const [key, series] of data.series) counts.set(key, Math.max(counts.get(key) || 0, seriesPoints(series).length));
  let match = () => true;
  if (filter.trim()) {
    try { const pattern = new RegExp(filter.trim(), 'i'); match = (key) => pattern.test(key); }
    catch { const needle = filter.trim().toLowerCase(); match = (key) => key.toLowerCase().includes(needle); }
  }
  const groups = new Map(), curves = new Set(datas.flatMap((data) => [...(data.curves?.keys() || [])]));
  const groupFor = (key) => { const name = groupOf(key); if (!groups.has(name)) groups.set(name, { name, charts: [], values: [] }); return groups.get(name); };
  for (const key of [...counts.keys()].sort((a, b) => a.localeCompare(b, 'en', { numeric: true }))) {
    if (!match(key) || curves.has(key)) continue;
    groupFor(key)[counts.get(key) > 1 ? 'charts' : 'values'].push(key);
  }
  // Logged curves are tiles like charts (they carry their own step slider).
  for (const key of [...curves].sort((a, b) => a.localeCompare(b, 'en', { numeric: true }))) if (match(key)) groupFor(key).charts.push(key);
  // Groups with tiles first: groups that only hold single values sink below.
  return [...groups.values()].sort((a, b) => Number(!a.charts.length) - Number(!b.charts.length) || a.name.localeCompare(b.name));
}

/**
 * Single values of one group, split by their remaining path: `goop/postimpact/x`
 * and `goop/postimpact/y` share a "goop/postimpact" heading and show x, y.
 */
export function valueSections(keys) {
  const sections = new Map();
  for (const key of keys) {
    const rest = shortKey(key), cut = rest.lastIndexOf('/'), path = groupOf(key) === 'general' || cut < 0 ? '' : rest.slice(0, cut);
    if (!sections.has(path)) sections.set(path, []);
    // `goop/postimpact/postimpact_x` already sits under POSTIMPACT: show `x`.
    let leaf = cut < 0 ? rest : rest.slice(cut + 1);
    const last = path.slice(path.lastIndexOf('/') + 1);
    if (last && leaf.startsWith(`${last}_`) && leaf.length > last.length + 1) leaf = leaf.slice(last.length + 1);
    sections.get(path).push({ key, leaf });
  }
  // Keys without a deeper path stay on top.
  return [...sections].sort((a, b) => Number(Boolean(a[0])) - Number(Boolean(b[0])) || a[0].localeCompare(b[0], 'en', { numeric: true })).map(([path, items]) => ({ path, items }));
}

/**
 * How a values group is laid out. Sections whose paths differ only in their
 * first part (goop/postimpact, sand/postimpact, water/postimpact) and share
 * most leaf names become one table: a row per leaf, a column per first part.
 * Everything else stays a list under its path heading.
 */
export function valueLayout(keys, { matrix = true } = {}) {
  const sections = valueSections(keys), blocks = [], used = new Set();
  if (matrix) {
    const bySuffix = new Map();
    for (const section of sections) {
      const cut = section.path.indexOf('/');
      if (cut < 0) continue;
      const suffix = section.path.slice(cut + 1);
      if (!bySuffix.has(suffix)) bySuffix.set(suffix, []);
      bySuffix.get(suffix).push({ column: section.path.slice(0, cut), section });
    }
    for (const [suffix, members] of bySuffix) {
      if (members.length < 2) continue;
      const leaves = members.map(({ section }) => new Set(section.items.map((item) => item.leaf)));
      const all = new Set(leaves.flatMap((set) => [...set])), shared = [...all].filter((leaf) => leaves.every((set) => set.has(leaf)));
      if (shared.length < all.size / 2) continue;
      const columns = members.map((member) => member.column).sort((a, b) => a.localeCompare(b, 'en', { numeric: true }));
      const rows = [...all].sort((a, b) => a.localeCompare(b, 'en', { numeric: true })).map((leaf) => ({
        leaf, cells: Object.fromEntries(members.map(({ column, section }) => [column, section.items.find((item) => item.leaf === leaf)?.key ?? null])),
      }));
      blocks.push({ type: 'matrix', path: suffix, columns, rows, at: Math.min(...members.map(({ section }) => sections.indexOf(section))) });
      for (const { section } of members) used.add(section);
    }
  }
  for (const section of sections) if (!used.has(section)) blocks.push({ type: 'list', path: section.path, items: section.items, at: sections.indexOf(section) });
  return blocks.sort((a, b) => a.at - b.at || a.path.localeCompare(b.path));
}

// ---------- progress ----------
/** Steps planned for a run, from `runs_init` metadata (absent for most adapters). */
export const totalSteps = (run) => { const total = Number(run?.config?.runs_meta?.total_steps); return Number.isFinite(total) && total > 0 ? total : null; };
export const primaryMetric = (run) => { const key = run?.config?.runs_meta?.primary_metric; return typeof key === 'string' && key && !/["']/.test(key) ? key : null; };
/**
 * Fraction done and, for a live run, an ETA from the step rate over the last
 * 15 minutes of received rows (falls back to the whole history if shorter).
 */
export function progressOf(run, data, now = Date.now(), live = false) {
  const total = totalSteps(run), step = run?.lastStep;
  if (total === null || !Number.isFinite(step)) return null;
  const fraction = Math.max(0, Math.min(1, step / total));
  let eta = null;
  const marks = data?.marks || [];
  if (live && marks.length > 1 && step < total) {
    const last = marks.at(-1), first = marks.find((mark) => mark.at >= last.at - 15 * 60000) || marks[0];
    const rate = last.at > first.at ? (last.step - first.step) / (last.at - first.at) : 0;
    if (rate > 0) eta = { ms: (total - step) / rate, at: now + (total - step) / rate };
  }
  return { total, step, fraction, eta };
}

// ---------- run list days ----------
const DAY = 86400000;
const dayFormat = { weekday: 'short', day: '2-digit', month: 'short' };
const shortDay = new Intl.DateTimeFormat('en-GB', dayFormat);
const extendedDay = new Intl.DateTimeFormat('en-GB', { ...dayFormat, year: 'numeric' });
const dayStart = (ms) => { const d = new Date(ms); d.setHours(0, 0, 0, 0); return d.getTime(); };
/** TODAY, YESTERDAY, or e.g. "SUN 09 NOV", in the viewer's time zone. */
export function dayLabel(ms, now = Date.now()) {
  const days = Math.round((dayStart(now) - dayStart(ms)) / DAY);
  if (days === 0) return 'TODAY';
  if (days === 1) return 'YESTERDAY';
  const format = new Date(ms).getFullYear() === new Date(now).getFullYear() ? shortDay : extendedDay;
  return format.format(ms).replaceAll(',', '').toUpperCase();
}
/**
 * The week of days shown open: the seven days ending today, or, when nothing
 * happened this week, the seven days ending on the newest run's day.
 */
export function openSince(times, now = Date.now()) {
  const newest = Math.min(now, times.reduce((last, at) => Number.isFinite(at) ? Math.max(last, at) : last, -Infinity));
  const anchor = Number.isFinite(newest) && dayStart(newest) < dayStart(now) - 6 * DAY ? newest : now;
  return dayStart(anchor) - 6 * DAY;
}

// Units read from the metric name; a trailing statistic (`_mean`, `_max`…) is ignored.
const STAT = /_(mean|median|min|max|std|avg|sum|p\d{1,2})$/;
export function metricUnit(key) {
  const leaf = key.slice(key.lastIndexOf('/') + 1).toLowerCase().replace(STAT, '');
  if (/(^|_)bytes$/.test(leaf)) return 'bytes';
  if (/seconds?_per_wall_second$/.test(leaf)) return '×';
  if (/_per_(second|sec)$/.test(leaf)) return '/s';
  if (/(^|_)fps$/.test(leaf)) return 'fps';
  if (/(^|_)ms(_per_\w+)?$/.test(leaf)) return 'ms';
  if (/(^|_)(seconds|secs|sec)$/.test(leaf)) return 's';
  if (/(^|_)(fraction|frac)$/.test(leaf)) return 'fraction';
  if (/(^|_)(percent|pct)$/.test(leaf)) return '%';
  if (/(^|_)gib$/.test(leaf)) return 'GiB';
  if (/(^|_)mib$/.test(leaf)) return 'MiB';
  if (/(^|_)mm$/.test(leaf)) return 'mm';
  return '';
}
const plain = (value) => (Number.isInteger(value) && Math.abs(value) < 1e15 ? value.toLocaleString('en-US') : formatValue(value));
/** A value with the unit its name implies: 45039104 bytes → "43.0 MiB", 0.992 fraction → "99.2 %". */
export function formatMetric(key, value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const unit = metricUnit(key), size = Math.abs(value);
  if (unit === 'bytes') {
    const names = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'];
    let scaled = value, i = 0;
    while (Math.abs(scaled) >= 1024 && i < names.length - 1) { scaled /= 1024; i++; }
    return `${i ? scaled.toFixed(Math.abs(scaled) >= 100 ? 0 : 1) : plain(scaled)} ${names[i]}`;
  }
  if (unit === 's') {
    if (size < 1 && size > 0) return `${formatValue(value * 1000)} ms`;
    if (size < 120) return `${formatValue(value)} s`;
    return duration(size * 1000);
  }
  if (unit === 'fraction') return size <= 1.5 ? `${Number((value * 100).toPrecision(4))} %` : plain(value);
  if (unit === '×') return `${formatValue(value)}×`;
  if (unit === '/s') return `${plain(value)}/s`;
  return unit ? `${plain(value)} ${unit}` : plain(value);
}

export function latestScheduler(rows, now = Date.now()) {
  let best = null;
  for (const row of rows) {
    const metrics = parseMetrics(row.metrics), observed = Number(metrics['agent/observed_unix']) * 1000 || time(row.timestamp);
    if (!Number.isFinite(observed) || observed > now + 60000 || metrics['agent/error'] === 1) continue;
    if (!best || observed > best.observedAt) best = { row: metrics, observedAt: observed };
  }
  return best;
}

export function flattenConfig(config) {
  const out = {};
  for (const [key, value] of Object.entries(config || {})) {
    if (key.startsWith('_') || key === 'runs_meta') continue;
    if (value && typeof value === 'object' && !Array.isArray(value)) for (const [inner, v] of Object.entries(value)) out[`${key}.${inner}`] = v;
    else out[key] = value;
  }
  return out;
}
// ---------- system samples ----------
// Trackio stores CPU/GPU samples in their own table, every ~10 s, with the GPU
// and CPU monitors writing separate rows. Only the recent window is kept.
const SYSTEM_KEEP_MS = 2 * 3600000;
export const SYSTEM_FRESH_MS = 2 * 60000;
export const SYSTEM_BUCKETS = 30;   // one cell per minute in the strip
export function newSystemData() { return { lastId: 0, samples: [], loaded: false, error: null }; }
export function ingestSystem(data, rows) {
  for (const row of rows) {
    const at = time(row.timestamp);
    data.lastId = Math.max(data.lastId, row.id || 0);
    if (at !== null) data.samples.push({ at, m: parseMetrics(row.metrics) });
  }
  data.samples.sort((a, b) => a.at - b.at);
  const cut = (data.samples.at(-1)?.at ?? 0) - SYSTEM_KEEP_MS;
  if (data.samples[0]?.at < cut) data.samples = data.samples.filter((sample) => sample.at >= cut);
  return data;
}
const num = (value) => (typeof value === 'number' && Number.isFinite(value) ? value : null);
const mean = (values) => { const ok = values.filter((v) => v !== null); return ok.length ? ok.reduce((a, b) => a + b, 0) / ok.length : null; };
/**
 * What the panel shows: the newest value of every key (GPU and CPU rows are
 * merged), per-GPU and host readings, and a per-minute utilisation history
 * ending at the newest sample (or now, while samples are fresh).
 */
export function systemSummary(data, now = Date.now()) {
  const samples = data?.samples || [];
  if (!samples.length) return null;
  const at = samples.at(-1).at, fresh = now - at <= SYSTEM_FRESH_MS, latest = {};
  for (let i = samples.length - 1; i >= 0 && at - samples[i].at <= SYSTEM_FRESH_MS; i--) {
    for (const [key, value] of Object.entries(samples[i].m)) if (!(key in latest) && num(value) !== null) latest[key] = value;
  }
  const indices = [...new Set(samples.flatMap((s) => Object.keys(s.m).map((key) => /^gpu\/(\d+)\//.exec(key)?.[1]).filter(Boolean)))].map(Number).sort((a, b) => a - b);
  const end = fresh ? now : at, width = 60000, start = end - SYSTEM_BUCKETS * width;
  const slots = Array.from({ length: SYSTEM_BUCKETS }, () => []);
  for (const s of samples) if (s.at > start && s.at <= end) slots[Math.min(SYSTEM_BUCKETS - 1, Math.floor((s.at - start - 1) / width))].push(s);
  const buckets = (pick) => slots.map((slot) => mean(slot.map(pick)));
  const gpus = indices.map((i) => {
    const g = (name) => num(latest[`gpu/${i}/${name}`]);
    return {
      index: i, util: g('utilization'), memUsed: g('allocated_memory'), memTotal: g('total_memory'), temp: g('temp'), power: g('power'), powerLimit: g('power_limit'),
      throttled: Object.entries(latest).some(([key, value]) => key.startsWith(`gpu/${i}/throttle_`) && value > 0),
      history: buckets((s) => num(s.m[`gpu/${i}/utilization`])),
    };
  });
  const memUsed = num(latest['memory/used']), memTotal = num(latest['memory/total']);
  const ram = num(latest['memory/percent']) ?? (memUsed !== null && memTotal ? 100 * memUsed / memTotal : null);
  // IDLE: fresh samples say every GPU sat below 10 % for 10 minutes with memory still held.
  const recent = gpus.flatMap((gpu) => gpu.history.slice(-10));
  const idle = fresh && gpus.length > 0 && recent.every((v) => v !== null && v < 10) && gpus.every((gpu) => gpu.memUsed > 0);
  return {
    at, fresh, gpus, idle, cpu: num(latest['cpu/utilization']), ram, memUsed, memTotal,
    gpuUtil: mean(gpus.map((gpu) => gpu.util)), gpuHistory: Array.from({ length: SYSTEM_BUCKETS }, (_, b) => mean(gpus.map((gpu) => gpu.history[b]))),
    gpuMemUsed: gpus.some((gpu) => gpu.memUsed !== null) ? gpus.reduce((sum, gpu) => sum + (gpu.memUsed || 0), 0) : null,
    gpuMemTotal: gpus.some((gpu) => gpu.memTotal !== null) ? gpus.reduce((sum, gpu) => sum + (gpu.memTotal || 0), 0) : null,
    cpuHistory: buckets((s) => num(s.m['cpu/utilization'])),
  };
}

export const configText = (value) => (value === undefined ? '—' : value === null ? 'null' : typeof value === 'object' ? JSON.stringify(value) : String(value));
