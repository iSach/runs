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
  const progressLogs = logs.filter((row) => Object.entries(row).some(([key,value]) => key !== 'step' && key !== 'timestamp' && !key.startsWith('_') && !key.startsWith('sys/') && Number.isFinite(value)));
  const last = progressLogs.reduce((latest, row) => timestamp(row.timestamp) !== null && (!latest || timestamp(row.timestamp) >= timestamp(latest.timestamp)) ? row : latest, null);
  const lastAt = timestamp(last?.timestamp);
  const cadence = cadenceMs(progressLogs);
  const progressFresh = lastAt !== null && now - lastAt <= Math.max(staleFloor, staleFactor * cadence) && lastAt <= now + 60000;
  const schedulerAt = timestamp(scheduler?.observedAt);
  const schedulerFresh = schedulerAt !== null && schedulerAt <= now + 60000 && now - schedulerAt <= syncLost && scheduler?.error !== true;
  const raw = scheduler?.state;
  const observed = typeof raw === 'number' ? STATE[raw] : raw;
  const terminal = TERMINAL.has(observed) && schedulerFresh ? observed : (TERMINAL.has(previousTerminal) ? previousTerminal : null);
  const result = { lastStep: last?.step ?? null, lastLogAt: lastAt, cadence, progressFresh, schedulerFresh, schedulerAt, schedulerState: observed ?? null, terminal };
  if (terminal) return { ...result, state: terminal === 'COMPLETED' ? 'done' : 'fail', code: LABEL[terminal] || terminal };
  // Local jobs have no cluster signal; do not let a missing heartbeat hide them.
  if (!jobId) return { ...result, state: progressFresh ? 'run' : 'unk', code: progressFresh ? 'RUN' : 'QUIET' };
  if (!schedulerFresh) return { ...result, state: 'unk', code: 'NO DATA' };
  if (observed === 'PENDING' || observed === 'CONFIGURING') return { ...result, state: 'queue', code: 'QUEUE' };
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
  const attempts = [], current = {}, superseded = {};
  let attempt = null, previousStep = null;
  const startAttempt = (row, time, explicit) => {
    attempt = {index:attempts.length, jobId:row['_attempt/job_id'] ?? null,
      resumeStep:row['_attempt/resume_step'] ?? (explicit ? row.step : null),
      startAt:time, endAt:time, firstStep:null, lastStep:null, explicit};
    attempts.push(attempt);
  };
  for (const {row,time} of ordered) {
    const step = Number.isFinite(row.step) ? row.step : null;
    const explicit = Boolean(row['_event/attempt']);
    if (!attempt || explicit || (step !== null && previousStep !== null && step < previousStep)) startAttempt(row, time, explicit);
    if (time !== null) attempt.endAt = time;
    if (step !== null) {
      if (attempt.firstStep === null) attempt.firstStep = step;
      attempt.lastStep = step;
      previousStep = step;
    }
    for (const [key,value] of Object.entries(row)) {
      if (key === 'step' || key === 'timestamp' || key.startsWith('_') || !Number.isFinite(value) || step === null) continue;
      const point = {step, value, timestamp:row.timestamp, attemptIndex:attempt.index};
      const byStep = current[key] || (current[key] = new Map());
      if (byStep.has(step)) (superseded[key] ||= []).push(byStep.get(step));
      byStep.set(step, point);
    }
  }
  const uncertain = ordered.some((item, index) => item.time === null || (index > 0 && item.time === ordered[index-1].time));
  return { attempts, current:Object.fromEntries(Object.entries(current).map(([metric,points]) => [metric,[...points.values()].sort((a,b) => a.step-b.step)])), superseded, uncertain };
}

/** Reconcile one full metric series returned by get_metric_values. */
export function reconcileMetric(points = [], events = []) {
  const rows = [...events, ...points.map((point) => ({step:point.step, timestamp:point.timestamp, metric:point.value}))];
  const result = reconcileLogs(rows);
  return { points:result.current.metric || [], superseded:result.superseded.metric || [], attempts:result.attempts, uncertain:result.uncertain };
}
