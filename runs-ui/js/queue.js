import { schedulerState, timestamp } from './derive.js';
import { runMeta } from './lineage.js';

export const queueReasons = {1:'Priority',2:'Resources',3:'Dependency',4:'QOSMaxJobsPerUserLimit',5:'ReqNodeNotAvail',99:'Other'};
export function durationLabel(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '—';
  const minutes = Math.floor(seconds/60);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes/60), remainder = minutes%60;
  return `${hours}h${remainder ? `${remainder}m` : ''}`;
}
export function queueDetails(run) {
  if (!run.derived.schedulerFresh || !run.jobId) return null;
  const row = run.schedulerRows || {}, prefix = `job/${run.jobId}/`;
  const estimate = row[prefix+'est_start_s'];
  return {reason:queueReasons[row[prefix+'reason']] || null,
    position:Number.isFinite(row[prefix+'queue_pos']) && row[prefix+'queue_pos'] > 0 ? row[prefix+'queue_pos'] : null,
    fairshare:Number.isFinite(row['cluster/fairshare']) ? row['cluster/fairshare'] : null,
    eta:Number.isFinite(estimate) && estimate >= 0 && run.derived.schedulerAt !== null ? Math.max(0,(run.derived.schedulerAt + estimate*1000 - run.now)/1000) : null};
}

/** Estimate a limit crossing from sampled metric-receipt times, not a prediction of failure. */
export function timeLimitProjection(run) {
  if (!run?.derived?.schedulerFresh || !run.derived.progressFresh || !['RUNNING','COMPLETING'].includes(run.derived.schedulerState)) return null;
  const row = run.schedulerRows || {}, prefix = `job/${run.jobId}/`;
  const elapsed = row[prefix+'elapsed_s'], limit = row[prefix+'limit_s'], total = Number(runMeta(run).total_steps);
  if (![elapsed,limit,total,run.derived.lastStep].every(Number.isFinite) || elapsed < 0 || limit <= 0 || total <= 0) return null;
  const metric = runMeta(run).primary_metric;
  let points = run.history?.current?.[metric] || run.history?.current?.['train/loss'] || run.history?.current?.loss || [];
  if (points.length < 2) return null;
  const latestAttempt = Math.max(...points.map((p) => p.attemptIndex ?? 0));
  points = points.filter((p) => (p.attemptIndex ?? 0) === latestAttempt && timestamp(p.timestamp) !== null).slice().sort((a,b) => timestamp(a.timestamp)-timestamp(b.timestamp)).slice(-20);
  if (points.length < 2) return null;
  const first = points[0], last = points.at(-1), delta = (timestamp(last.timestamp)-timestamp(first.timestamp))/1000;
  if (delta < 60 || last.step <= first.step) return null;
  const rate = (last.step-first.step)/delta, remaining = Math.max(0,total-run.derived.lastStep)/rate, projected = elapsed+remaining;
  return {rate,remainingSeconds:remaining,projectedSeconds:projected,limitSeconds:limit,shortfallSeconds:Math.max(0,projected-limit),risk:projected-limit > 900};
}

export function observedJobs(store, runs) {
  if (!store.data) return [];
  const now = store.offline || store.demo ? store.data.snapshotAt : Date.now(), maxAge = (store.config.thresholds?.syncLostMin ?? 15)*60000;
  const jobs = [];
  for (const [cluster, observation] of Object.entries(store.data.scheduler || {})) {
    const observedAt = timestamp(observation.observedAt);
    if (observation.error || observedAt === null || observedAt > now+60000 || now-observedAt > maxAge) continue;
    for (const [key,state] of Object.entries(observation.row || {})) {
      const match = /^job\/(.+)\/state$/.exec(key);
      if (!match || !Number.isFinite(state)) continue;
      const id = match[1], prefix = `job/${id}/`, row = observation.row;
      const run = runs.find((item) => item.cluster === cluster && String(item.jobId) === id) || null;
      const value = (name) => Number.isFinite(row[prefix+name]) && row[prefix+name] >= 0 ? row[prefix+name] : null;
      const estimate = value('est_start_s');
      jobs.push({id,cluster,state:schedulerState(state),run,observedAt,reason:queueReasons[value('reason')] || null,
        elapsed:value('elapsed_s'),limit:value('limit_s'),requestedGpus:value('req_gpus'),queuePos:value('queue_pos'),
        queued:value('queued_s'),start:value('start_ts'),estimatedStart:estimate === null ? null : observedAt + estimate*1000,
        requeueOf:value('requeue_of'),fairshare:Number.isFinite(row['cluster/fairshare']) ? row['cluster/fairshare'] : null,
        projection:run ? timeLimitProjection(run) : null});
    }
  }
  return jobs;
}
