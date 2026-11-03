import { escapeHtml as e, metricRows } from '../ui/helpers.js';
import { formatAge, formatStep, formatValue } from '../format.js';

export function metricChoices(run) {
  const keys = new Set(run.logs.flatMap((row) => Object.keys(row)));
  const train = keys.has('train/loss') ? 'train/loss' : keys.has('loss') ? 'loss' : 'train/loss';
  const val = keys.has('val/loss') ? 'val/loss' : keys.has('eval/loss') ? 'eval/loss' : train;
  return [{ id:'loss', label:'LOSS', key:val }, { id:'primary', label:'PRIMARY', key:(run.config?.runs_meta || run.config?._runs)?.primary_metric || val }, { id:'lr', label:'LR', key:'lr' }, { id:'grad', label:'GRAD', key:'grad_norm' }];
}
export function runView(run, params, selected) {
  const d = run.derived, choices = metricChoices(run);
  const active = choices.find((m) => m.id === params.get('m')) || choices[0];
  const last = (key) => metricRows(run, key).at(-1)?.value;
  const total = Number((run.config?.runs_meta || run.config?._runs)?.total_steps), percentage = total > 0 && Number.isFinite(d.lastStep) ? Math.min(100, Math.max(0, 100*d.lastStep/total)) : null;
  const config = Object.entries(run.config || {}).filter(([key]) => !key.startsWith('_') && !['runs_meta','runs_slurm'].includes(key));
  const visibleConfig = params.get('config') === 'all' ? config : config.slice(0, 10);
  return `<header class="detail-bar"><a href="#/">‹ RUNS</a><span>JOB ${e(run.jobId || '—')}</span><button data-action="toggle-compare" data-pick="${e(run.key)}">${selected ? '■ IN CMP' : '□ COMPARE'}</button></header>
    <section class="detail-title"><span class="t-label">${e(run.project)} / ${e(run.cluster || 'LOCAL')}</span><h1>${e(run.name)}</h1><span class="state-icon tx-${d.state}" aria-hidden="true"></span> <span class="chip chip-${d.state}">${e(d.code)}</span> <span>${d.state === 'stale' ? 'No new metric data received — job still running' : d.state === 'unk' ? 'Current state is unknown' : d.state === 'run' ? 'Recent metric data received' : e(d.code)}</span></section>
    <section class="signals">${[['SCHED',d.schedulerFresh ? d.schedulerState || 'NO JOB' : run.jobId ? 'Unknown · cluster unavailable' : 'Local run'],['PROG',d.lastLogAt ? `Last metric data received ${formatAge(d.lastLogAt,run.now)} ago` : 'No progress recorded'],['SYNC',d.schedulerAt ? `Cluster observation ${formatAge(d.schedulerAt,run.now)} ago${d.schedulerFresh ? '' : ' · stale'}` : 'No cluster observation'],['STEP',`${formatStep(d.lastStep)} / ${Number.isFinite(total) && total > 0 ? formatStep(total) : '—'}${percentage === null ? '' : ` · ${percentage.toFixed(1)}%`}`]].map(([name,value]) => `<div><b>${name}</b><span class="state-icon tx-${d.state}" aria-hidden="true"></span><span>${e(value)}</span></div>`).join('')}</section>
    <section class="metric-tiles">${[[choices[0],'VAL / LOSS'],[choices[1],'PRIMARY'],[{id:'train', key:choices[0].key === 'loss' ? 'loss' : 'train/loss'},'TRAIN / LOSS'],[choices[2],'LR']].map(([m,label]) => `<button data-metric="${e(m.id === 'train' ? 'loss' : m.id)}" class="${m.id === active.id ? 'active' : ''}"><small>${label}</small><strong>${formatValue(last(m.key))}</strong></button>`).join('')}</section>
    <section class="chart-card"><div class="chart-tabs">${choices.map((m) => `<button data-metric="${m.id}" aria-pressed="${m.id === active.id}">${m.label}</button>`).join('')}</div><div id="chart-host"></div><div class="chart-controls"><button data-action="toggle-scale">${params.get('y') === 'log' ? '■' : '□'} LOG Y</button><button data-action="expand">EXPAND ⤢</button></div></section>
    <section class="config-table"><h2>CONFIG</h2>${visibleConfig.length ? visibleConfig.map(([key,value]) => `<div><span>${e(key)}</span><strong>${e(typeof value === 'object' ? JSON.stringify(value) : value)}</strong></div>`).join('') : '<p>No configuration recorded.</p>'}${config.length > 10 ? `<button data-action="toggle-config">${params.get('config') === 'all' ? 'SHOW LESS' : `SHOW ALL ${config.length} KEYS`}</button>` : ''}</section>`;
}
