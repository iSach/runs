// Pure state derivation. Timestamps are milliseconds or ISO strings.
const STATE = { 1: 'PENDING', 2: 'RUNNING', 3: 'COMPLETED', 4: 'FAILED', 5: 'TIMEOUT', 6: 'OUT_OF_MEMORY', 7: 'CANCELLED', 8: 'NODE_FAIL', 9: 'PREEMPTED', 10: 'SUSPENDED', 11: 'CONFIGURING', 12: 'COMPLETING' };
const TERMINAL = new Set(['COMPLETED', 'FAILED', 'TIMEOUT', 'OUT_OF_MEMORY', 'CANCELLED', 'NODE_FAIL', 'PREEMPTED']);
const LABEL = { OUT_OF_MEMORY: 'OOM', NODE_FAIL: 'NODE FAIL', COMPLETED: 'DONE' };

export function timestamp(value) {
  if (value == null || value === '') return null;
  const parsed = typeof value === 'number' ? value : Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function cadenceMs(logs = []) {
  const times = logs.map((row) => timestamp(row.timestamp)).filter((time) => time !== null).sort((a, b) => a - b).slice(-20);
  const gaps = times.slice(1).map((time, i) => time - times[i]).filter((gap) => gap > 0).sort((a, b) => a - b);
  if (!gaps.length) return 5000;
  const middle = Math.floor(gaps.length / 2);
  return Math.max(5000, gaps.length % 2 ? gaps[middle] : (gaps[middle - 1] + gaps[middle]) / 2);
}

/** Scheduler observations passed here must carry their producer time, not upload time. */
export function deriveRun({ jobId = null, scheduler = null, previousTerminal = null, logs = [], now = Date.now(), thresholds = {} } = {}) {
  const syncLost = (thresholds.syncLostMin ?? 15) * 60000;
  const staleFloor = (thresholds.staleMinFloorMin ?? 15) * 60000;
  const staleFactor = thresholds.staleCadenceFactor ?? 3;
  const progressLogs = logs.filter((row) => Object.entries(row).some(([key,value]) => key !== 'step' && key !== 'timestamp' && !key.startsWith('_') && !key.startsWith('sys/') && !key.startsWith('monitor/') && Number.isFinite(value)));
  const last = progressLogs.reduce((latest, row) => timestamp(row.timestamp) !== null && (!latest || timestamp(row.timestamp) >= timestamp(latest.timestamp)) ? row : latest, null);
  const lastAt = timestamp(last?.timestamp);
  const cadence = cadenceMs(progressLogs);
  const progressFresh = lastAt !== null && now - lastAt <= Math.max(staleFloor, staleFactor * cadence) && lastAt <= now + 60000;
  const schedulerAt = timestamp(scheduler?.observedAt);
  const schedulerFresh = schedulerAt !== null && schedulerAt <= now + 60000 && now - schedulerAt <= syncLost && scheduler?.error !== true;
  const raw = scheduler?.state;
  const observed = typeof raw === 'number' ? STATE[raw] : raw;
  const terminal = TERMINAL.has(observed) && schedulerFresh ? observed : ((!schedulerFresh || !observed) && TERMINAL.has(previousTerminal) ? previousTerminal : null);
  const schedulerStateAt = timestamp(scheduler?.stateObservedAt) ?? schedulerAt;
  const result = { lastStep: last?.step ?? null, lastLogAt: lastAt, cadence, progressFresh, schedulerFresh, schedulerAt, schedulerStateAt, schedulerState: observed ?? null, terminal };
  if (terminal) return { ...result, state: terminal === 'COMPLETED' ? 'done' : 'fail', code: LABEL[terminal] || terminal };
  // Local jobs have no cluster signal; do not let a missing heartbeat hide them.
  if (!jobId) return { ...result, state: progressFresh ? 'run' : 'unk', code: progressFresh ? 'RUN' : 'QUIET' };
  if (!schedulerFresh) return { ...result, state: 'unk', code: 'NO DATA' };
  if (observed === 'PENDING' || observed === 'CONFIGURING') {
    if (progressFresh && lastAt > schedulerStateAt) return { ...result, state: 'run', code: 'RUN' };
    return { ...result, state: 'queue', code: 'QUEUE' };
  }
  if (observed === 'RUNNING' || observed === 'COMPLETING') return { ...result, state: progressFresh ? 'run' : 'stale', code: progressFresh ? 'RUN' : 'STALE' };
  if (!observed) return { ...result, state: 'unk', code: 'NO JOB' };
  return { ...result, state: 'unk', code: observed.replaceAll('_', ' ') };
}

export function schedulerState(code) { return STATE[code] || null; }

/**
 * Reconcile the supplied rows by receipt timestamp, preserving overwritten
 * values. Trackio 0.44.0 may replace producer time with upload time; callers
 * must not present this ordering as guaranteed producer order after outages.
 */
export function reconcileLogs(rows = []) {
  const ordered = rows.map((row, order) => ({row, order, time:timestamp(row.timestamp)}))
    .sort((a,b) => (a.time ?? -Infinity) - (b.time ?? -Infinity) || a.order - b.order);
  const attempts = [], current = {}, superseded = {}, events = [];
  let attempt = null, previousStep = null;
  const startAttempt = (row, time, explicit) => {
    attempt = {index:attempts.length, jobId:row['_attempt/job_id'] ?? null,
      resumeStep:row['_attempt/resume_step'] ?? (explicit ? row.step : null),
      startAt:time, endAt:time, firstStep:null, lastStep:null, explicit};
    attempts.push(attempt);
  };
  for (const {row,time} of ordered) {
    if (!Object.entries(row).some(([key,value]) => !['step','timestamp'].includes(key) && !key.startsWith('monitor/') && Number.isFinite(value))) continue;
    const step = Number.isFinite(row.step) ? row.step : null;
    const explicit = Boolean(row['_event/attempt']);
    if (!attempt || explicit || (step !== null && previousStep !== null && step < previousStep)) startAttempt(row, time, explicit);
    if (time !== null) attempt.endAt = time;
    if (step !== null) {
      if (attempt.firstStep === null) attempt.firstStep = step;
      attempt.lastStep = step;
      previousStep = step;
    }
    if (row['_event/ckpt']) events.push({type:'checkpoint',step,timestamp:row.timestamp,attemptIndex:attempt.index});
    for (const [key,value] of Object.entries(row)) {
      if (key === 'step' || key === 'timestamp' || key.startsWith('_') || !Number.isFinite(value) || step === null) continue;
      const point = {step, value, timestamp:row.timestamp, attemptIndex:attempt.index};
      const byStep = current[key] || (current[key] = new Map());
      if (byStep.has(step)) (superseded[key] ||= []).push(byStep.get(step));
      byStep.set(step, point);
    }
  }
  const uncertain = ordered.some((item, index) => item.time === null || (index > 0 && item.time === ordered[index-1].time));
  return { attempts, current:Object.fromEntries(Object.entries(current).map(([metric,points]) => [metric,[...points.values()].sort((a,b) => a.step-b.step)])), superseded, events, uncertain };
}

/** Reconcile one full metric series returned by get_metric_values. */
export function reconcileMetric(points = [], events = []) {
  const rows = [...events, ...points.map((point) => ({step:point.step, timestamp:point.timestamp, metric:point.value}))];
  const result = reconcileLogs(rows);
  return { points:result.current.metric || [], superseded:result.superseded.metric || [], attempts:result.attempts, uncertain:result.uncertain };
}

export function gpuIndices(samples = []) {
  return [...new Set(samples.flatMap((row) => Object.keys(row).map((key) => /^gpu\/(\d+)\//.exec(key)?.[1]).filter((n) => n !== undefined)))].map(Number).sort((a,b) => a-b);
}

/** Five-minute mean buckets; missing periods remain null, never zero. */
export function sampleBuckets(samples, key, now, count = 12, bucketMs = 300000) {
  const start = now - count * bucketMs, sums = Array(count).fill(0), counts = Array(count).fill(0);
  for (const sample of samples || []) {
    const at = timestamp(sample.timestamp), value = sample[key];
    if (at === null || !Number.isFinite(value) || at < start || at > now) continue;
    const i = Math.min(count - 1,Math.floor((at-start) / bucketMs)); sums[i] += value; counts[i]++;
  }
  return sums.map((sum,i) => counts[i] ? sum/counts[i] : null);
}

/** Verdicts use only fresh, sufficiently continuous samples; unknown is not OK. */
export function systemVerdict(samples = [], now = Date.now(), options = {}, trainingLogs = []) {
  const cfg = {idleUtilPct:10,idleMinutes:10,inputUtilPct:60,inputCpuPct:85,throttleMinutes:10,...options};
  const rows = samples.map((row) => ({...row, _at:timestamp(row.timestamp)})).filter((row) => row._at !== null && row._at <= now + 60000).sort((a,b) => a._at-b._at);
  const indices = gpuIndices(rows), latest = rows.at(-1);
  if (!latest || !indices.length || now - latest._at > 60000) return {code:'UNKNOWN',reason:'No fresh GPU samples'};
  function window(minutes,predicate) {
    const start = now - minutes * 60000;
    const relevant = rows.filter((row) => row._at >= start && row._at <= now);
    if (!relevant.length || relevant[0]._at > start + 10000 || now - relevant.at(-1)._at > 60000) return false;
    if (relevant.some((row,i) => i && row._at - relevant[i-1]._at > 60000)) return false;
    return relevant.every(predicate);
  }
  const values = (row) => indices.map((i) => row[`gpu/${i}/utilization`]);
  const idle = window(cfg.idleMinutes, (row) => values(row).every((v) => Number.isFinite(v) && v < cfg.idleUtilPct) && indices.every((i) => Number.isFinite(row[`gpu/${i}/allocated_memory`]) && row[`gpu/${i}/allocated_memory`] > 0));
  if (idle) return {code:'IDLE',reason:'Low utilization with memory allocated; job may be stalled'};
  const waits = trainingLogs.filter((entry) => Number.isFinite(entry['sys/data_wait_frac']) && timestamp(entry.timestamp) !== null).slice().sort((a,b) => timestamp(a.timestamp)-timestamp(b.timestamp));
  const waiting = (row) => {
    let lo=0, hi=waits.length;
    while (lo < hi) { const mid=(lo+hi)>>1; if (timestamp(waits[mid].timestamp) <= row._at) lo=mid+1; else hi=mid; }
    const nearby = lo && row._at-timestamp(waits[lo-1].timestamp) <= 300000 ? waits[lo-1] : null;
    return Number.isFinite(row['sys/data_wait_frac']) ? row['sys/data_wait_frac'] : nearby?.['sys/data_wait_frac'];
  };
  const input = window(15, (row) => { const util = values(row); return util.every(Number.isFinite) && util.reduce((a,b) => a+b,0)/util.length < cfg.inputUtilPct && ((Number.isFinite(row['cpu/utilization']) && row['cpu/utilization'] > cfg.inputCpuPct) || waiting(row) > .3); });
  if (input) return {code:'INPUT',reason:'Low GPU utilization with high CPU or data-loader wait'};
  const hot = rows.some((row) => row._at >= now - cfg.throttleMinutes*60000 && Object.entries(row).some(([key,value]) => /^gpu\/\d+\/throttle_/.test(key) && Number.isFinite(value) && value > 0));
  if (hot) return {code:'HOT',reason:'A GPU reported throttling recently'};
  if (!window(15, (row) => values(row).every(Number.isFinite))) return {code:'UNKNOWN',reason:'Insufficient continuous samples'};
  return {code:'OK',reason:'No utilization warning detected'};
}
