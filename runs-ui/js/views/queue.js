import { durationLabel, observedJobs } from '../queue.js';
import { escapeHtml as e } from '../ui/helpers.js';
import { formatValue } from '../format.js';
import { hrefRun } from '../router.js';

export function queueView(runs,store) {
  const now = store.offline || store.demo ? store.data.snapshotAt : Date.now();
  const jobs = observedJobs(store,runs).filter((job) => ['PENDING','CONFIGURING','RUNNING','COMPLETING'].includes(job.state));
  const running = jobs.filter((job) => ['RUNNING','COMPLETING'].includes(job.state));
  const pending = jobs.filter((job) => ['PENDING','CONFIGURING'].includes(job.state));
  const atRisk = running.filter((job) => job.projection?.risk).length;
  const gpuCount = (list) => list.every((job) => Number.isFinite(job.requestedGpus)) ? list.reduce((sum,job) => sum+job.requestedGpus,0) : null;
  const next = pending.map((job) => job.estimatedStart).filter(Number.isFinite).sort((a,b)=>a-b)[0];
  const shares = [...new Map(jobs.filter((job) => Number.isFinite(job.fairshare)).map((job) => [job.cluster,job.fairshare])).entries()].map(([name,value]) => `${name} ${formatValue(value)}`).join(' · ') || '—';
  const gpus = (list) => { const value = gpuCount(list); return value === null ? '— GPU' : `${value} GPU`; };
  const kpis = [['RUNNING',`${running.length} jobs · ${gpus(running)}`],['QUEUED',`${pending.length} jobs · ${gpus(pending)}${next ? ` · next +${durationLabel(Math.max(0,(next-now)/1000))}` : ''}`],['AT RISK',String(atRisk)],['FAIR-SHARE',shares]];
  const startWindow = now - 6*3600000, endWindow = now + 24*3600000, span = endWindow-startWindow;
  const pos = (time) => Math.max(0,Math.min(100,100*(time-startWindow)/span));
  const segment = (start,end,kind,label) => {
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start || end < startWindow || start > endWindow) return '';
    const left = pos(start), width = Math.max(.15,pos(end)-left);
    return `<i class="queue-segment ${kind}" style="left:${left}%;width:${width}%" title="${e(label)}" aria-label="${e(label)}"></i>`;
  };
  return `<header class="detail-bar"><a href="#/">‹ RUNS</a><strong>QUEUE</strong><span>−6H … +24H</span></header><div class="fleet-kpis">${kpis.map(([label,value]) => `<div><span class="t-label">${label}</span><strong>${e(value)}</strong></div>`).join('')}</div><p class="queue-note">Estimates are approximate. Unmatched jobs have no experiment metadata; missing scheduler fields are shown as unknown.</p><div class="queue-timeline">${jobs.map((job) => {
    const active = ['RUNNING','COMPLETING'].includes(job.state);
    const start = job.start !== null ? job.start*1000 : active && job.elapsed !== null ? job.observedAt-job.elapsed*1000 : null;
    const since = job.queued !== null ? job.observedAt-job.queued*1000 : null;
    const limitAt = start !== null && job.limit !== null ? start+job.limit*1000 : null;
    const projected = job.projection ? now+job.projection.remainingSeconds*1000 : null;
    let bars = '';
    if (active && start !== null) {
      bars += segment(start,now,'ran','Observed running time');
      if (projected !== null) bars += segment(now,limitAt === null ? projected : Math.min(projected,limitAt),'projected','Estimated remaining time');
      if (projected !== null && limitAt !== null && projected > limitAt) bars += segment(Math.max(now,limitAt),projected,'risk tx-fail','Beyond time limit');
    } else if (!active) {
      bars += segment(since,now,'waiting','Observed queue time');
      if (job.estimatedStart !== null && job.limit !== null) bars += segment(job.estimatedStart,job.estimatedStart+job.limit*1000,'scheduled','Estimated start and requested time');
    }
    const tick = limitAt !== null && limitAt >= startWindow && limitAt <= endWindow ? `<i class="limit-tick" style="left:${pos(limitAt)}%" title="Time limit"></i>` : '';
    const label = `${job.run?.name || `JOB ${job.id}`} · ${job.cluster} · ${job.state}${job.reason ? ` · ${job.reason}` : ''}`;
    return `<div class="queue-row"><div>${job.run ? `<a href="${hrefRun(job.run)}">${e(label)}</a>` : e(label)} ${job.projection?.risk ? `<span class="chip chip-stale">TIMEOUT RISK · +${durationLabel(job.projection.shortfallSeconds)}</span>` : ''}</div><div class="queue-track" aria-label="${e(label)}"><i class="queue-now" title="Now"></i>${bars}${tick}</div><small>${job.estimatedStart !== null ? `estimated start +${durationLabel(Math.max(0,(job.estimatedStart-now)/1000))}` : active && start !== null ? 'Start from scheduler observation' : 'Start unavailable'}${job.requeueOf ? ` · requeue of ${e(job.requeueOf)}` : ''}</small></div>`;
  }).join('') || '<div class="empty">No active or queued jobs in fresh scheduler observations.</div>'}</div>`;
}
