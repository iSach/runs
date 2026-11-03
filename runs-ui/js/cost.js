import { gpuIndices, schedulerState, timestamp } from './derive.js';

export function integratePower(samples = [], now = Infinity) {
  const points = samples.map((row) => ({at:timestamp(row.timestamp),power:row['gpu/total_power']})).filter((p) => p.at !== null && p.at <= now && Number.isFinite(p.power) && p.power >= 0).sort((a,b) => a.at-b.at);
  let kwh = 0, seconds = 0;
  for (let i=1;i<points.length;i++) {
    const dt = (points[i].at-points[i-1].at)/1000;
    if (dt > 0 && dt <= 60) { seconds += dt; kwh += (points[i].power+points[i-1].power)/2 * dt / 3600000; }
  }
  return {kwh,seconds};
}

export function idleIntervals(samples = [], {idleUtilPct=10,idleMinutes=10} = {}) {
  const rows = samples.map((row) => ({...row,at:timestamp(row.timestamp)})).filter((row) => row.at !== null).sort((a,b) => a.at-b.at);
  const intervals = []; let start = null, end = null;
  function finish() { if (start !== null && end-start >= idleMinutes*60000) intervals.push([start,end]); start = end = null; }
  for (const row of rows) {
    const indices = gpuIndices([row]);
    const idle = indices.length && indices.every((i) => Number.isFinite(row[`gpu/${i}/utilization`]) && row[`gpu/${i}/utilization`] < idleUtilPct && Number.isFinite(row[`gpu/${i}/allocated_memory`]) && row[`gpu/${i}/allocated_memory`] > 0);
    if (!idle || (end !== null && row.at-end > 60000)) finish();
    if (idle) { if (start === null) start = row.at; end = row.at; }
  }
  finish(); return intervals;
}

function unionSeconds(intervals) {
  const sorted = intervals.filter(([a,b]) => Number.isFinite(a) && Number.isFinite(b) && b > a).sort((a,b)=>a[0]-b[0]);
  let total=0, start=null, end=null;
  for (const [a,b] of sorted) { if (start === null) {start=a;end=b;} else if (a<=end) end=Math.max(end,b); else {total+=end-start;start=a;end=b;} }
  if (start !== null) total+=end-start;
  return total/1000;
}

/** Cost is derived only from observed scheduler allocations and system samples. */
export function runCost(run, config = {}, {days = null} = {}) {
  const unknown = {gpuHours:null,energyKwh:null,energyMethod:null,wastedGpuHours:null,currency:null,costToMinGpuHours:null,partial:true,jobs:[]};
  if (!run?.derived?.schedulerFresh || !run.jobId) return unknown;
  const attempts = run.history?.attempts?.length ? run.history.attempts : [{index:0,jobId:run.jobId}];
  const seen = new Set(), jobs = []; let partial=false, estimated=false, elapsedTotal=0;
  const cutoff = days === null ? -Infinity : run.now-days*86400000;
  for (let index=0;index<attempts.length;index++) {
    const attempt = attempts[index], id = attempt.jobId ?? (index === attempts.length-1 ? run.jobId : null);
    if (id === null || id === undefined) {partial=true;continue;}
    const job = String(id), unique = `${run.cluster || ''}/${job}`;
    if (seen.has(unique)) {partial=true;continue;}
    seen.add(unique);
    const row = run.schedulerRows || {}, prefix = `job/${job}/`, elapsed = row[prefix+'elapsed_s'];
    const allocated = row[prefix+'alloc_gpus'], requested = row[prefix+'req_gpus'];
    const gpus = Number.isFinite(allocated) && allocated >= 0 ? allocated : Number.isFinite(requested) && requested >= 0 ? requested : null;
    const start = Number.isFinite(row[prefix+'start_ts']) ? row[prefix+'start_ts']*1000 : null;
    const state = schedulerState(row[prefix+'state']);
    const end = Number.isFinite(row[prefix+'end_ts']) ? row[prefix+'end_ts']*1000 : ['RUNNING','COMPLETING'].includes(state) ? run.derived.schedulerAt : null;
    if (end !== null && end < cutoff) continue;
    if (!Number.isFinite(elapsed) || elapsed < 0 || gpus === null || (days !== null && (start === null || start < cutoff))) {partial=true;continue;}
    if (!Number.isFinite(allocated)) estimated=true;
    elapsedTotal += elapsed;
    jobs.push({id:job,key:unique,attemptIndex:attempt.index,gpus,elapsed,start,end,state,hours:elapsed*gpus/3600});
  }
  if (!jobs.length) return {...unknown,partial:true};
  const gpuHours = jobs.reduce((sum,job)=>sum+job.hours,0);
  const samplesInJobs = (run.systemLogs || []).filter((row) => { const at=timestamp(row.timestamp); return at !== null && jobs.some((job) => job.start !== null && job.end !== null && at >= job.start && at <= job.end); });
  const power = integratePower(samplesInJobs,run.now);
  const measured = !partial && jobs.every((job) => job.start !== null && job.end !== null) && elapsedTotal > 0 && power.seconds >= Math.max(0,elapsedTotal-60) && power.seconds <= elapsedTotal+60;
  const factor = config.cost?.kwhPerGpuHourFallback;
  const energyKwh = measured ? power.kwh : Number.isFinite(factor) && factor >= 0 ? gpuHours*factor : null;
  const energyMethod = measured ? 'observed' : energyKwh === null ? null : 'fallback estimate';
  const completeSamples = samplesInJobs.filter((row) => { const at=timestamp(row.timestamp), indices=gpuIndices([row]); const job=jobs.find((item) => item.start !== null && item.end !== null && at >= item.start && at <= item.end); return job && indices.length >= job.gpus && indices.every((i) => Number.isFinite(row[`gpu/${i}/utilization`]) && Number.isFinite(row[`gpu/${i}/allocated_memory`])); });
  const idle = idleIntervals(completeSamples,config.system || {});
  const utilizationCoverage = completeSamples.map((row) => ({at:timestamp(row.timestamp)})).sort((a,b)=>a.at-b.at);
  let covered = 0;
  for (let i=1;i<utilizationCoverage.length;i++) { const seconds=(utilizationCoverage[i].at-utilizationCoverage[i-1].at)/1000; if (seconds > 0 && seconds <= 60) covered += seconds; }
  let wasted = 0, wastedPartial = covered < Math.max(0,elapsedTotal-60);
  for (const job of jobs) {
    if (job.start === null || job.end === null || job.end < job.start) {wastedPartial=true;continue;}
    const intervals = idle.map(([a,b]) => [Math.max(a,job.start),Math.min(b,job.end)]);
    if (['FAILED','OUT_OF_MEMORY','TIMEOUT'].includes(job.state)) {
      const checkpoint = (run.history?.events || []).filter((event) => event.type === 'checkpoint' && event.attemptIndex === job.attemptIndex).map((event) => timestamp(event.timestamp)).filter((at) => at !== null && at >= job.start && at <= job.end).sort((a,b)=>a-b).at(-1);
      if (checkpoint === undefined) wastedPartial=true;
      else intervals.push([checkpoint,job.end]);
    }
    wasted += Math.min(job.elapsed,unionSeconds(intervals))*job.gpus/3600;
  }
  const points = run.history?.current?.['val/loss'] || [];
  const best = points.reduce((a,b) => !a || b.value<a.value ? b : a,null);
  let costToMinGpuHours = null;
  if (best) {
    const index = jobs.findIndex((job) => job.attemptIndex === best.attemptIndex), at = timestamp(best.timestamp), job = jobs[index];
    if (index >= 0 && at !== null && job.start !== null && at >= job.start && (job.end === null || at <= job.end)) costToMinGpuHours = jobs.slice(0,index).reduce((sum,j) => sum+j.hours,0)+(at-job.start)/3600000*job.gpus;
  }
  const rates = config.cost?.ratePerGpuHour || {}, rate = rates[run.cluster];
  const currency = config.cost?.currency && Number.isFinite(rate) && rate >= 0 ? {amount:gpuHours*rate,code:config.cost.currency} : null;
  wastedPartial ||= partial;
  return {gpuHours,estimated,partial,energyKwh,energyMethod,wastedGpuHours:wastedPartial && wasted === 0 ? null : wasted,wastedPartial,currency,costToMinGpuHours,jobs};
}

export function allocationProjection(observation, configured, now) {
  const row = observation?.row || {}, allocation = configured?.allocation || {};
  const used = Number.isFinite(row['cluster/alloc_used_h']) && row['cluster/alloc_used_h'] >= 0 ? row['cluster/alloc_used_h'] : null;
  const total = Number.isFinite(row['cluster/alloc_total_h']) && row['cluster/alloc_total_h'] > 0 ? row['cluster/alloc_total_h'] : Number.isFinite(allocation.gpuHours) && allocation.gpuHours > 0 ? allocation.gpuHours : null;
  const configuredReset = timestamp(allocation.resets);
  const reset = Number.isFinite(row['cluster/alloc_reset_ts']) && row['cluster/alloc_reset_ts'] > 0 ? row['cluster/alloc_reset_ts']*1000 : configuredReset;
  const entries = (observation?.logs || []).filter((item) => Number.isFinite(item['cluster/alloc_used_h']) && Number.isFinite(item['agent/observed_unix'])).map((item) => ({at:item['agent/observed_unix']*1000,used:item['cluster/alloc_used_h']})).filter((item) => item.at <= now && item.at >= now-7*86400000).sort((a,b)=>a.at-b.at);
  let rate=null, projected=null, exceedAt=null;
  if (used !== null && total !== null && reset !== null && reset > now && entries.length >= 2) {
    const first=entries[0], last=entries.at(-1), deltaHours=(last.at-first.at)/3600000;
    if (deltaHours >= 1 && last.used >= first.used) {
      rate=(last.used-first.used)/deltaHours;
      projected=used+rate*(reset-now)/3600000;
      if (rate > 0 && projected > total) exceedAt=now+Math.max(0,total-used)/rate*3600000;
    }
  }
  return {used,total,reset,rate,projected,exceedAt};
}
