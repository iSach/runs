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
  const last = logs.reduce((latest, row) => timestamp(row.timestamp) !== null && (!latest || timestamp(row.timestamp) >= timestamp(latest.timestamp)) ? row : latest, null);
  const lastAt = timestamp(last?.timestamp);
  const cadence = cadenceMs(logs);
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
