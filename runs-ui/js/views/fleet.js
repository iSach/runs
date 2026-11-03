import { gpuIndices, sampleBuckets } from '../derive.js';
import { latestSystem, meanGpu, verdictChip } from '../ui/system.js';
import { escapeHtml as e } from '../ui/helpers.js';
import { formatValue } from '../format.js';
import { hrefRun } from '../router.js';
import { runCost } from '../cost.js';

export function fleetView(runs) {
  const active = runs.filter((run) => ['run','stale'].includes(run.derived.state));
  const rows = active.slice().sort((a,b) => Number(b.system?.code !== 'OK')-Number(a.system?.code !== 'OK'));
  const available = active.map(latestSystem).filter(Boolean);
  const gpuCount = available.reduce((count,row) => count + gpuIndices([row]).length,0);
  const means = available.map(meanGpu).filter(Number.isFinite);
  const mean = means.length ? means.reduce((a,b) => a+b,0)/means.length : null;
  const power = available.map((row) => row['gpu/total_power']).filter(Number.isFinite);
  const idle = active.filter((r) => r.system?.code === 'IDLE').reduce((count,run) => count + gpuIndices(run.systemLogs).length,0);
  const costs = runs.filter((run) => run.jobId).map((run) => runCost(run,run.monitoringConfig || {},{days:7}));
  const knownJobs = new Map(costs.flatMap((cost) => cost.jobs).map((job) => [job.key,job.hours]));
  const partial = costs.some((cost) => cost.partial || cost.estimated);
  const hours = knownJobs.size ? `${partial ? '~' : ''}${formatValue([...knownJobs.values()].reduce((a,b)=>a+b,0))}${partial ? ' partial' : ''}` : '—';
  const values = [['GPUS REPORTING',available.length ? gpuCount : '—'],['MEAN UTIL',Number.isFinite(mean) ? `${formatValue(mean)}%` : '—'],['IDLE GPUS',available.length ? `≥${idle}` : '—'],['POWER REPORTED',power.length ? `${formatValue(power.reduce((a,b)=>a+b,0)/1000)} kW` : '—'],['TRACKED GPU·H 7D',hours]];
  return `<header class="detail-bar"><a href="#/">‹ RUNS</a><strong>FLEET</strong><span>6H</span></header><div class="fleet-kpis">${values.map(([label,value]) => `<div><span class="t-label">${label}</span><strong>${e(value)}</strong></div>`).join('')}</div><div class="fleet-list">${rows.map((run) => {
    const samples = (run.systemLogs || []).map((row) => ({...row,mean:meanGpu(row)}));
    const cells = sampleBuckets(samples,'mean',run.now,72).map((v) => Number.isFinite(v) ? `<i class="fleet-cell mag${v < 10 ? ' util-idle' : ''}" style="--p:${Math.max(0,Math.min(100,v))}" title="${formatValue(v)}%"></i>` : '<i class="fleet-cell tx-unk" title="No sample"></i>').join('');
    const latest = meanGpu(latestSystem(run));
    const cost = runCost(run,run.monitoringConfig || {});
    return `<a class="fleet-row" href="${hrefRun(run)}"><span><i class="state-icon tx-${run.derived.state}" aria-hidden="true"></i> ${e(run.name)} · ${e(run.derived.code)} ${verdictChip(run)}</span><span class="fleet-heat" aria-label="Six-hour GPU utilization history">${cells}</span><strong>${Number.isFinite(latest) ? `${formatValue(latest)}%` : '—'}</strong><span>GPU·h ${Number.isFinite(cost.gpuHours) ? `${cost.partial || cost.estimated ? '~' : ''}${formatValue(cost.gpuHours)}` : '—'} · kWh ${Number.isFinite(cost.energyKwh) ? `~${formatValue(cost.energyKwh)}` : '—'}</span></a>`;
  }).join('') || '<div class="empty">No active runs with scheduler evidence.</div>'}</div>`;
}
