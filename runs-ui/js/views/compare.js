import { escapeHtml as e, metricRows, seriesSwatch } from '../ui/helpers.js';
import { formatStep, formatValue } from '../format.js';
import { hrefRun } from '../router.js';
import { metricChoices } from './run.js';
import { runCost } from '../cost.js';

export function compareMetric(run, selected) {
  const choices = metricChoices(run);
  if (selected === 'train') return run.logs.some((r) => Number.isFinite(r['train/loss'])) ? 'train/loss' : 'loss';
  return (choices.find((m) => m.id === selected) || choices[0]).key;
}
export function compareView(runs, params, picks) {
  const active = params.get('m') || 'loss';
  const mixed = new Set(runs.map((r) => r.project)).size > 1;
  const allKeys = [...new Set(runs.flatMap((r) => Object.keys(r.config || {}).filter((key) => !key.startsWith('_') && !['runs_meta','runs_slurm'].includes(key))))];
  const sorted = allKeys.sort((a,b) => {
    const order = ['model','optim','sched','diff','loss','ema','data','precision','seed','git'];
    const rank = (s) => { const i = order.findIndex((key) => s.toLowerCase().includes(key)); return i < 0 ? 99 : i; };
    return rank(a) - rank(b) || a.localeCompare(b);
  });
  const different = sorted.filter((key) => new Set(runs.map((run) => JSON.stringify(run.config?.[key]))).size > 1);
  const same = sorted.filter((key) => !different.includes(key));
  const keys = params.get('identical') === '1' ? sorted : different;
  const diff = keys.length ? `<div class="diff-scroll"><table class="diff-table"><thead><tr><th>KEY</th>${runs.map((run) => `<th>${seriesSwatch(picks.find((p) => p.key === run.key)?.slot ?? 0)} ${e(run.name)}</th>`).join('')}</tr></thead><tbody>${keys.map((key) => `<tr><th>${e(key)}</th>${runs.map((run,i) => { const value = run.config?.[key]; const differs = i > 0 && JSON.stringify(value) !== JSON.stringify(runs[0].config?.[key]); return `<td>${differs ? '<strong>' : ''}${e(typeof value === 'object' ? JSON.stringify(value) : value ?? '—')}${differs ? '</strong>' : ''}</td>`; }).join('')}</tr>`).join('')}</tbody></table></div>` : '<p>No differences recorded.</p>';
  return `<header class="detail-bar"><a href="#/">‹ RUNS</a><strong>COMPARE · ${runs.length} RUNS</strong><button data-action="edit-compare">EDIT</button></header>
    ${mixed ? '<p class="mixed-note">MIXED PROJECTS · Check units before comparing.</p>' : ''}
    <div class="compare-list">${runs.map((run) => { const slot = picks.find((p) => p.key === run.key)?.slot ?? 0; const values = metricRows(run, compareMetric(run, active)); const best = values.length ? Math.min(...values.map((row) => row.value)) : null; const cost = runCost(run,run.monitoringConfig || {}); return `<div><span class="row-texture tx tx-bar tx-${run.derived.state}" aria-hidden="true"></span>${seriesSwatch(slot)}<a href="${hrefRun(run,params.get('step') ? `step=${encodeURIComponent(params.get('step'))}` : '')}"><strong>${e(run.name)}</strong><small>${e(run.derived.code)} · ${formatStep(run.derived.lastStep)} · min ${formatValue(best)} · COST TO MIN ${Number.isFinite(cost.costToMinGpuHours) ? `~${formatValue(cost.costToMinGpuHours)} GPU·h` : '—'}</small></a><button data-pick="${e(run.key)}" aria-label="Remove ${e(run.name)}">×</button></div>`; }).join('')}</div>
    ${runs.length < 2 ? '<div class="empty">Select two to four runs to compare. <button data-action="edit-compare">SELECT RUNS</button></div>' : ''}
    <section class="chart-card"><div class="chart-tabs">${[['loss','VAL'],['train','TRAIN'],['primary','PRIMARY'],['lr','LR']].map(([id,label]) => `<button data-metric="${id}" aria-pressed="${active === id}">${label}</button>`).join('')}</div><div id="chart-notice" class="t-label"></div><div id="chart-host"></div><div class="chart-controls"><button data-action="smooth">${params.get('smooth') === '1' ? '■' : '□'} SMOOTH</button><button data-action="toggle-scale">Y: ${params.get('y') === 'log' ? 'LOG' : params.get('y') === 'lin' ? 'LIN' : 'AUTO'}</button><button data-action="expand">EXPAND ⤢</button></div></section>
    <section class="config-table"><h2>CONFIG DIFF</h2>${diff}${same.length ? `<button data-action="identical">${params.get('identical') === '1' ? 'HIDE' : 'SHOW'} ${same.length} IDENTICAL</button>` : ''}</section>`;
}
