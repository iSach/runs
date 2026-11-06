import { escapeHtml as e, metricRows, seriesSwatch } from '../ui/helpers.js';
import { formatStep, formatValue } from '../format.js';
import { hrefRun } from '../router.js';
import { metricChoices, metricDefinition, selectedRunMetric } from '../metrics.js';
import { baselineRun, baselineTable } from '../baseline.js';
import { runCost } from '../cost.js';

export function compareMetric(run, selected) {
  if (selected?.startsWith('metric:')) return selected.slice(7);
  const choices = metricChoices(run);
  if (selected === 'train') return run.logs.some((r) => Number.isFinite(r['train/loss'])) ? 'train/loss' : 'loss';
  return (choices.find((m) => m.id === selected) || choices[0]).key;
}
export function activeCompareMetric(runs, params) { return params.get('m') || (runs[0] ? selectedRunMetric(runs[0]).id : 'loss'); }
export function compareView(runs, params, picks) {
  const active = activeCompareMetric(runs,params);
  const baseline = baselineRun(runs,params.get('baseline'),picks);
  const choices = [...new Map(runs.flatMap(metricChoices).map((choice) => [choice.id,choice])).values()];
  const entries = runs.map((run) => ({run,key:compareMetric(run,active)}));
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
  const diff = keys.length ? `<div class="diff-scroll"><table class="diff-table"><thead><tr><th>KEY</th>${runs.map((run) => `<th>${seriesSwatch(picks.find((p) => p.key === run.key)?.slot ?? 0)} ${e(run.name)}</th>`).join('')}</tr></thead><tbody>${keys.map((key) => `<tr><th>${e(key)}</th>${runs.map((run) => { const value = run.config?.[key]; const differs = run.key !== baseline?.key && JSON.stringify(value) !== JSON.stringify(baseline?.config?.[key]); return `<td>${differs ? '<strong>' : ''}${e(typeof value === 'object' ? JSON.stringify(value) : value ?? '—')}${differs ? '</strong>' : ''}</td>`; }).join('')}</tr>`).join('')}</tbody></table></div>` : '<p>No differences recorded.</p>';
  return `<header class="detail-bar"><a href="#/">‹ RUNS</a><strong>COMPARE · ${runs.length} RUNS</strong><button data-action="edit-compare">EDIT</button></header>
    ${mixed ? '<p class="mixed-note">MIXED PROJECTS · Check units before comparing.</p>' : ''}
    <div class="compare-list">${runs.map((run) => { const slot = picks.find((p) => p.key === run.key)?.slot ?? 0; const values = metricRows(run, compareMetric(run, active)); const definition = metricDefinition(run,compareMetric(run,active)); const best = values.length && definition.direction ? values.reduce((value,row) => definition.direction === 'max' ? Math.max(value,row.value) : Math.min(value,row.value),values[0].value) : null; const cost = runCost(run,run.monitoringConfig || {}); return `<div><span class="row-texture tx tx-bar tx-${run.derived.state}" aria-hidden="true"></span>${seriesSwatch(slot)}<a href="${hrefRun(run,params.get('step') ? `step=${encodeURIComponent(params.get('step'))}` : '')}"><strong>${e(run.name)}</strong><small>${e(run.derived.code)} · ${formatStep(run.derived.lastStep)} · ${definition.direction ? `SAMPLED ${definition.direction.toUpperCase()}` : 'LATEST'} ${formatValue(best ?? values.at(-1)?.value)} ${e(definition.unit || 'UNIT UNKNOWN')} · GPU·h ${Number.isFinite(cost.gpuHours) ? `~${formatValue(cost.gpuHours)}` : '—'}</small></a><button data-pick="${e(run.key)}" aria-label="Remove ${e(run.name)}">×</button></div>`; }).join('')}</div>
    ${runs.length < 2 ? '<div class="empty">Select two to four runs to compare. <button data-action="edit-compare">SELECT RUNS</button></div>' : ''}
    <section class="chart-card"><div class="chart-tabs">${[['loss','VAL'],['train','TRAIN'],['primary','PRIMARY'],['lr','LR']].map(([id,label]) => `<button data-metric="${id}" aria-pressed="${active === id}">${label}</button>`).join('')}</div><label class="compare-metric">METRIC <select id="compare-metric" aria-label="Comparison metric">${choices.map((choice) => `<option value="${e(choice.id)}" ${active === choice.id ? 'selected' : ''}>${e(choice.label)} · ${e(choice.key)}</option>`).join('')}</select></label><div id="chart-host"></div><div class="chart-controls"><button data-action="smooth">${params.get('smooth') === '1' ? '■' : '□'} SMOOTH</button><button data-action="toggle-scale">Y: ${params.get('y') === 'log' ? 'LOG' : params.get('y') === 'lin' ? 'LIN' : 'AUTO'}</button><button data-action="expand">EXPAND ⤢</button></div><div id="chart-notice" class="t-label"></div></section>
    ${runs.length > 1 ? `<section class="baseline-panel"><label>BASELINE <select id="baseline-run" aria-label="Baseline run">${runs.map((run) => `<option value="${e(run.key)}" ${run.key === baseline?.key ? 'selected' : ''}>${e(run.name)}</option>`).join('')}</select></label><div id="baseline-host">${baselineTable(entries,baseline,params,picks)}</div></section>` : ''}
    <section class="config-table"><h2>CONFIG DIFF</h2>${diff}${same.length ? `<button data-action="identical">${params.get('identical') === '1' ? 'HIDE' : 'SHOW'} ${same.length} IDENTICAL</button>` : ''}</section>`;
}
