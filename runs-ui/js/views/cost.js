import { allocationProjection, runCost } from '../cost.js';
import { timestamp } from '../derive.js';
import { formatValue } from '../format.js';
import { escapeHtml as e } from '../ui/helpers.js';

export function aggregateProjects(runs, config, days = 7) {
  const groups = new Map();
  for (const run of runs) {
    if (!run.jobId) continue;
    const group = groups.get(run.project) || {project:run.project,jobs:new Map(),energy:0,wasted:0,energySeen:false,wastedSeen:false,partial:false};
    const cost = runCost(run,config,{days});
    group.partial ||= cost.partial || cost.estimated || cost.wastedPartial || cost.energyMethod === 'fallback estimate';
    const duplicate = cost.jobs.some((job) => group.jobs.has(job.key));
    for (const job of cost.jobs) if (!group.jobs.has(job.key)) group.jobs.set(job.key,job.hours);
    if (duplicate) group.partial = true;
    else {
      if (Number.isFinite(cost.energyKwh)) { group.energy += cost.energyKwh; group.energySeen = true; } else group.partial=true;
      if (Number.isFinite(cost.wastedGpuHours)) { group.wasted += cost.wastedGpuHours; group.wastedSeen = true; } else group.partial=true;
    }
    groups.set(run.project,group);
  }
  return [...groups.values()].map((group) => ({...group,gpuHours:group.jobs.size ? [...group.jobs.values()].reduce((a,b)=>a+b,0) : null,energy:group.energySeen ? group.energy : null,wasted:group.wastedSeen ? group.wasted : null}));
}

export function costView(runs,store,params) {
  const now = store.offline || store.demo ? store.data.snapshotAt : Date.now();
  const period = params.get('period') === '30' ? 30 : 7;
  const names = [...new Set([...Object.keys(store.config.clusters || {}),...Object.keys(store.data.scheduler || {})])];
  const allocations = names.map((name) => {
    const obs = store.data.scheduler?.[name], at = timestamp(obs?.observedAt), fresh = obs && !obs.error && at !== null && at <= now+60000 && now-at <= (store.config.thresholds?.syncLostMin ?? 15)*60000;
    const value = allocationProjection(fresh ? obs : null,store.config.clusters?.[name],now);
    const pct = value.used !== null && value.total ? Math.min(100,100*value.used/value.total) : null;
    const projectedPct = value.projected !== null && value.total ? Math.min(100,100*value.projected/value.total) : null;
    const over = value.used !== null && value.total !== null && value.used > value.total || value.projected !== null && value.total !== null && value.projected > value.total;
    const reset = value.reset ? new Date(value.reset).toLocaleDateString() : 'unknown';
    const overAt = value.exceedAt ? new Date(value.exceedAt).toLocaleDateString() : null;
    return `<div class="allocation"><div><strong>${e(name)}</strong> · ${fresh ? 'CURRENT' : 'NO DATA'} · ${value.used === null ? '—' : formatValue(value.used)} / ${value.total === null ? '—' : formatValue(value.total)} GPU·h · reset ${e(reset)}${over ? ` <span class="chip chip-stale">OVER BUDGET${overAt ? ` ≈ ${e(overAt)}` : ''}</span>` : ''}</div><div class="allocation-bar">${pct === null ? '<span class="allocation-unknown tx-unk"></span>' : `<span class="allocation-used" style="width:${pct}%"></span>${projectedPct !== null && projectedPct > pct ? `<span class="allocation-projected${over ? ' tx-stale' : ' hatch'}" style="left:${pct}%;width:${projectedPct-pct}%"></span>` : ''}`}</div><small>${value.projected === null ? 'Projection unavailable' : `Projected ${formatValue(value.projected)} GPU·h · based on observed seven-day burn`}</small></div>`;
  }).join('');
  const projects = period === 7 ? aggregateProjects(runs,store.config,7) : [];
  const summary = (value, partial) => Number.isFinite(value) ? `${partial ? '~' : ''}${formatValue(value)}${partial ? ' partial' : ''}` : '—';
  const table = projects.map((group) => `<tr><th>${e(group.project)}</th><td>${summary(group.gpuHours,group.partial)}</td><td>${summary(group.energy,group.partial)}</td><td>${summary(group.wasted,group.partial)}${Number.isFinite(group.wasted) && group.gpuHours > 0 ? ` · ${formatValue(100*group.wasted/group.gpuHours)}%` : ''}</td></tr>`).join('');
  return `<header class="detail-bar"><a href="#/">‹ RUNS</a><strong>COST</strong><span>OBSERVED / ESTIMATED</span></header><section class="config-table"><h2>ALLOCATION BURN</h2>${allocations || '<p>No allocation data configured.</p>'}</section><section class="config-table"><h2>TRACKED PROJECTS</h2><div class="cost-period"><button data-cost-period="7" aria-pressed="${period === 7}">7 DAYS</button><button data-cost-period="30" aria-pressed="${period === 30}">30 DAYS</button></div>${period === 30 ? '<p>30-day accounting is unavailable: the observer currently collects seven days.</p>' : `<div class="diff-scroll"><table class="diff-table"><thead><tr><th>PROJECT</th><th>GPU·H</th><th>kWh</th><th>WASTED GPU·H</th></tr></thead><tbody>${table || '<tr><td colspan="4">No observed cost data.</td></tr>'}</tbody></table></div>`}<small>Estimates can be partial; job allocation, checkpoint times and sampled telemetry limit accuracy. Shared jobs may contribute to more than one project.</small></section>`;
}
