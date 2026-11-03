import { gpuIndices, sampleBuckets, timestamp } from '../derive.js';
import { escapeHtml as e } from './helpers.js';
import { formatAge, formatValue } from '../format.js';
import { runCost } from '../cost.js';

export function latestSystem(run) {
  const rows = (run.systemLogs || []).filter((row) => timestamp(row.timestamp) !== null && timestamp(row.timestamp) <= run.now + 60000).slice().sort((a,b) => timestamp(a.timestamp)-timestamp(b.timestamp));
  const latest = rows.at(-1);
  return latest && run.now - timestamp(latest.timestamp) <= 60000 ? latest : null;
}
export function meanGpu(row) {
  if (!row) return null;
  const values = gpuIndices([row]).map((i) => row[`gpu/${i}/utilization`]).filter(Number.isFinite);
  return values.length ? values.reduce((a,b) => a+b,0)/values.length : null;
}
function cell(value, extra = '') {
  if (!Number.isFinite(value)) return '<span class="system-cell tx-unk" title="No sample" aria-label="No sample"></span>';
  const pct = Math.max(0,Math.min(100,value));
  return `<span class="system-cell mag ${pct < 10 ? 'util-idle' : ''} ${extra}" style="--p:${pct}" title="${formatValue(pct)}%" aria-label="${formatValue(pct)} percent"></span>`;
}
export function gpuBars(run) {
  const latest = latestSystem(run), indices = gpuIndices(run.systemLogs || []);
  if (!indices.length) return '<span class="gpu-bars" aria-label="GPU samples unavailable">—</span>';
  return `<span class="gpu-bars" aria-label="GPU utilization">${indices.map((i) => { const value = latest?.[`gpu/${i}/utilization`]; return Number.isFinite(value) ? `<i class="gpu-bar" style="--p:${Math.max(0,Math.min(100,value))}%" title="GPU ${i}: ${formatValue(value)}%"></i>` : '<i class="gpu-bar tx-unk" title="No sample"></i>'; }).join('')}</span>`;
}
export function utilStrip(run, count = 12) {
  const samples = (run.systemLogs || []).map((row) => ({...row, '_mean':meanGpu(row)}));
  return `<span class="util-strip" aria-label="GPU utilization over ${count * 5} minutes">${sampleBuckets(samples,'_mean',run.now,count).map((value) => cell(value)).join('')}</span>`;
}
export function verdictChip(run) {
  const verdict = run.system?.code;
  if (!['IDLE','INPUT','HOT'].includes(verdict)) return '';
  const texture = verdict === 'IDLE' ? 'util-idle' : verdict === 'HOT' ? 'tx-stale' : 'tx-queue';
  return `<span class="chip chip-fork"><i class="state-icon ${texture}" aria-hidden="true"></i> ${verdict}</span>`;
}
export function clusterStrip(runs, store) {
  const clusters = [...new Set([...Object.keys(store.data?.scheduler || {}), ...runs.map((r) => r.cluster).filter(Boolean)])];
  if (!clusters.length) return '';
  return `<div class="cluster-system">${clusters.map((name) => {
    const clusterRuns = runs.filter((r) => r.cluster === name && (['run','stale'].includes(r.derived.state) || (!r.derived.schedulerFresh && r.jobId)));
    const observed = store.data?.scheduler?.[name];
    const at = observed ? timestamp(observed.observedAt) : null;
    const now = store.offline || store.demo ? store.data.snapshotAt : Date.now();
    const lost = !observed || observed.error || at === null || now-at > (store.config.thresholds?.syncLostMin ?? 15)*60000;
    const cells = clusterRuns.flatMap((run) => { const row = lost ? null : latestSystem(run); return gpuIndices(run.systemLogs || []).map((i) => cell(row?.[`gpu/${i}/utilization`])); });
    const samples = clusterRuns.map((run) => lost ? null : latestSystem(run)).filter(Boolean);
    const means = samples.map(meanGpu).filter(Number.isFinite);
    const power = samples.map((row) => row['gpu/total_power']).filter(Number.isFinite);
    const memory = samples.flatMap((row) => gpuIndices([row]).map((i) => { const used=row[`gpu/${i}/allocated_memory`], total=row[`gpu/${i}/total_memory`]; return Number.isFinite(used) && Number.isFinite(total) && total > 0 ? 100*used/total : null; })).filter(Number.isFinite);
    const avg = (values) => values.length ? values.reduce((a,b)=>a+b,0)/values.length : null;
    return `<div><span>${lost ? `<i class="state-icon tx-unk" aria-hidden="true"></i> ${e(name)} NO DATA` : e(name)}</span><span class="cluster-cells">${cells.join('') || '<span class="system-cell tx-unk" title="No GPU data"></span>'}</span><span>${means.length ? `${formatValue(avg(means))}%` : '—'} · ${memory.length ? `${formatValue(avg(memory))}% mem` : '— mem'} · ${power.length ? `${formatValue(power.reduce((a,b)=>a+b,0)/1000)} kW` : '— kW'}</span></div>`;
  }).join('')}</div>`;
}
export function systemCard(run) {
  const samples = run.systemLogs || [], latest = latestSystem(run), indices = gpuIndices(samples), verdict = run.system || {code:'UNKNOWN',reason:'No samples'};
  const rows = indices.map((i) => {
    const util = latest?.[`gpu/${i}/utilization`], used = latest?.[`gpu/${i}/allocated_memory`], total = latest?.[`gpu/${i}/total_memory`], temp = latest?.[`gpu/${i}/temp`], power = latest?.[`gpu/${i}/power`], limit = latest?.[`gpu/${i}/power_limit`];
    const throttle = latest && Object.entries(latest).some(([key,value]) => key.startsWith(`gpu/${i}/throttle_`) && Number.isFinite(value) && value > 0);
    const strip = sampleBuckets(samples,`gpu/${i}/utilization`,run.now,12).map((value) => cell(value,throttle ? 'throttle' : '')).join('');
    return `<div class="gpu-detail"><strong>GPU${i}</strong><span>${Number.isFinite(util) ? `${formatValue(util)}%` : '—'} <span class="util-strip">${strip}</span></span><span>MEM ${Number.isFinite(used) && Number.isFinite(total) ? `${formatValue(used)}/${formatValue(total)} GiB` : '—'}</span><span>${Number.isFinite(temp) ? `${formatValue(temp)} °C` : '—'}</span><span>${Number.isFinite(power) ? `${formatValue(power)} W${Number.isFinite(limit) ? ` / ${formatValue(limit)} W` : ''}` : '—'}</span></div>`;
  }).join('');
  const age = latest ? formatAge(latest.timestamp,run.now) : 'no fresh samples';
  const cpu = latest?.['cpu/utilization'], usedRam = latest?.['memory/used'], totalRam = latest?.['memory/total'], ram = Number.isFinite(latest?.['memory/percent']) ? latest['memory/percent'] : Number.isFinite(usedRam) && Number.isFinite(totalRam) && totalRam > 0 ? 100*usedRam/totalRam : null, net = latest?.['network/recv_mb_per_sec'];
  const wait = [...run.logs].reverse().find((row) => Number.isFinite(row['sys/data_wait_frac']))?.['sys/data_wait_frac'];
  const cost = runCost(run,run.monitoringConfig || {}), fork = run.config?.runs_meta?.parent;
  const steps = Number.isFinite(run.derived.lastStep) ? Math.max(0,run.derived.lastStep - (Number.isFinite(fork?.step) ? fork.step : 0)) : null;
  const rate = cost.gpuHours > 0 && steps !== null ? steps/cost.gpuHours : null;
  const gpu = Number.isFinite(cost.gpuHours) ? `${cost.estimated || cost.partial ? '~' : ''}${formatValue(cost.gpuHours)}${cost.partial ? ' partial' : ''}` : '—';
  const energy = Number.isFinite(cost.energyKwh) ? `${formatValue(cost.energyKwh)} (${cost.energyMethod})${cost.partial ? ' partial' : ''}` : '—';
  const wasted = Number.isFinite(cost.wastedGpuHours) ? `${formatValue(cost.wastedGpuHours)}${cost.wastedPartial ? ' partial estimate' : ' estimate'}` : '—';
  const money = cost.currency ? ` · ${e(cost.currency.code)} ${formatValue(cost.currency.amount)}${cost.partial || cost.estimated ? ' estimate' : ''}` : '';
  return `<section class="system-card"><div class="system-head"><strong>SYSTEM</strong><span>${indices.length ? `${indices.length} GPU${indices.length === 1 ? '' : 'S'} · ` : ''}${e(run.config?.runs_slurm?.node || 'node unknown')} · ${e(age)}</span></div><div class="system-verdict"><span class="state-icon ${verdict.code === 'HOT' ? 'tx-stale' : verdict.code === 'UNKNOWN' ? 'tx-unk' : verdict.code === 'IDLE' ? 'util-idle' : verdict.code === 'INPUT' ? 'tx-queue' : 'tx-run'}" aria-hidden="true"></span> <b>${e(verdict.code)}</b> · ${e(verdict.reason)}</div>${rows || '<p>No GPU samples recorded.</p>'}<div class="system-host"><span>CPU ${Number.isFinite(cpu) ? `${formatValue(cpu)}%` : '—'}</span><span>RAM ${Number.isFinite(ram) ? `${formatValue(ram)}%` : '—'}</span><span>DATA WAIT ${Number.isFinite(wait) ? `${formatValue(wait*100)}%` : '—'}</span><span>NET IN ${Number.isFinite(net) ? `${formatValue(net)} MB/s` : '—'}</span></div><div class="cost-totals"><span>GPU·H ${gpu}${money}</span><span>ENERGY ${energy} kWh</span><span>STEPS / GPU·H ${Number.isFinite(rate) ? `~${formatValue(rate)}` : '—'}</span><span>WASTED GPU·H ${wasted}</span></div><small>Cost estimates use observed scheduler jobs and sampled system metrics.</small></section>`;
}
