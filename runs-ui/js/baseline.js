import {metricDefinition} from './metrics.js';
import {escapeHtml as e, metricRows, seriesSwatch} from './ui/helpers.js';
import {formatStep, formatValue} from './format.js';

export function baselineRun(runs, requested, picks = []) {
  return runs.find((run) => run.key === requested || run.id === requested)
    || runs.slice().sort((a,b) => (picks.find((p) => p.key === a.key)?.slot ?? 0)-(picks.find((p) => p.key === b.key)?.slot ?? 0))[0];
}
export function evaluationContext(run) {
  const config = run.config || {}, meta = config.runs_meta || config._runs || {};
  return {dataset:meta.dataset ?? config.dataset,
    'dataset version':meta.dataset_version ?? config.dataset_version,
    resolution:meta.resolution ?? config.resolution ?? config.grid_size,
    horizon:meta.horizon ?? config.horizon ?? config.eval_max_frames,
    protocol:meta.evaluation_protocol ?? config.evaluation_protocol};
}
const known = (value) => value !== null && value !== undefined && value !== '';
const pointIndexes = new WeakMap();
function pointIndex(entry) {
  const points = entry.entry?.points || metricRows(entry.run,entry.key);
  let index = pointIndexes.get(points);
  if (!index) {
    index = new Map(points.filter((p) => Number.isFinite(p.step) && Number.isFinite(p.value)).map((p) => [p.step,p.value]));
    pointIndexes.set(points,index);
  }
  return index;
}
export function comparisonIssues(base, run, baseKey, key) {
  const issues = [];
  if (baseKey !== key) issues.push('Metric keys differ');
  const a = metricDefinition(base,baseKey), b = metricDefinition(run,key);
  if (!a.unit || !b.unit) issues.push('Unit unknown');
  else if (a.unit !== b.unit) issues.push(`Units differ (${a.unit} / ${b.unit})`);
  const ac = evaluationContext(base), bc = evaluationContext(run), missing = [];
  for (const field of Object.keys(ac)) {
    if (!known(ac[field]) || !known(bc[field])) missing.push(field);
    else if (JSON.stringify(ac[field]) !== JSON.stringify(bc[field])) issues.push(`${field} differs`);
  }
  if (missing.length) issues.push(`Context unverified: ${missing.join(', ')}`);
  for (const [label, key] of [['evaluation subset','eval_max_sims'],['split','eval_split'],['timestep','dt'],['normalization','normalization']]) {
    const left = base.config?.runs_meta?.[key] ?? base.config?.[key], right = run.config?.runs_meta?.[key] ?? run.config?.[key];
    if (known(left) || known(right)) {
      if (!known(left) || !known(right)) issues.push(`${label} unverified`);
      else if (JSON.stringify(left) !== JSON.stringify(right)) issues.push(`${label} differs`);
    }
  }
  return issues;
}
export function alignedComparison(entries, baseKey, requestedStep = null) {
  const base = entries.find((entry) => entry.run.key === baseKey);
  if (!base) return {step:null,rows:[]};
  // Index immutable full histories once, not on every phone drag event.
  const maps = new Map(entries.map((entry) => [entry.run.key,pointIndex(entry)]));
  const points = maps.get(baseKey), available = [...maps.values()].filter((values) => values.size);
  const step = requestedStep !== null && Number.isFinite(requestedStep) ? requestedStep : [...points.keys()].filter((step) => available.every((values) => values.has(step))).reduce((last,step) => last === null ? step : Math.max(last,step),null);
  const baseValue = step === null ? null : points.get(step);
  const baseDefinition = metricDefinition(base.run,base.key);
  return {step,rows:entries.map((entry) => {
    const value = step === null ? null : maps.get(entry.run.key).get(step), definition = metricDefinition(entry.run,entry.key);
    const issues = entry.run.key === baseKey ? [] : comparisonIssues(base.run,entry.run,base.key,entry.key);
    if (!Number.isFinite(value) || !Number.isFinite(baseValue)) issues.unshift(step === null ? 'No shared observed step' : 'No exact sample at this step');
    const delta = !issues.length && Number.isFinite(value) && Number.isFinite(baseValue) ? value-baseValue : null;
    const percent = delta !== null && baseValue !== 0 ? delta/Math.abs(baseValue)*100 : null;
    const direction = definition.direction === baseDefinition.direction ? definition.direction : null;
    const result = delta === null ? '' : delta === 0 ? 'SAME' : !direction ? 'GOAL UNKNOWN' : (delta > 0) === (direction === 'max') ? 'BETTER' : 'WORSE';
    return {...entry,value,unit:definition.unit,delta,percent,result,issues};
  })};
}
function signed(value, suffix = '') { return Number.isFinite(value) ? `${value > 0 ? '+' : ''}${formatValue(value)}${suffix}` : '—'; }
export function baselineTable(entries, baseline, params, picks) {
  if (!baseline || entries.length < 2) return '';
  const raw = params.has('step') ? Number(params.get('step')) : null;
  const requested = Number.isFinite(raw) && raw >= 0 ? raw : null;
  const result = alignedComparison(entries,baseline.key,requested);
  const incomplete = entries.some((entry) => entry.entry?.loading || entry.entry?.error);
  const blocked = result.rows.filter((row) => row.run.key !== baseline.key && row.issues.length);
  return `<div class="baseline-heading"><h2>BASELINE DELTAS</h2><span>${result.step === null ? 'NO SHARED OBSERVED STEP' : `${requested === null ? 'LATEST SHARED OBSERVED' : 'SELECTED'} STEP ${formatStep(result.step)}`}${incomplete ? ' · CACHED / LOADING' : ''}</span></div>${blocked.map((row) => `<p class="baseline-note">${e(row.run.name)}: ${e(row.issues.join(' · '))}</p>`).join('')}<div class="diff-scroll"><table class="diff-table baseline-table"><thead><tr><th>RUN</th><th>VALUE</th><th>Δ BASE</th><th>% OF |BASE|</th><th>ASSESSMENT</th></tr></thead><tbody>${result.rows.map((row) => `<tr ${row.run.key === baseline.key ? 'class="baseline-row"' : ''}><th>${seriesSwatch(picks.find((p) => p.key === row.run.key)?.slot ?? 0)} ${e(row.run.name)}${row.run.key === baseline.key ? '<span class="chip chip-fork">BASELINE</span>' : ''}</th><td>${formatValue(row.value)} <small>${e(row.unit || 'UNIT UNKNOWN')}</small></td><td>${signed(row.delta)}</td><td>${signed(row.percent,'%')}</td><td>${e(row.issues.join(' · ') || (row.run.key === baseline.key ? 'REFERENCE' : row.result))}${row.delta !== null && row.percent === null ? ' · percentage undefined at zero baseline' : ''}</td></tr>`).join('')}</tbody></table></div><p class="baseline-note">Raw, unsmoothed values at exactly the same observed step. No interpolation or unit conversion. Deltas require matching metric, units, dataset/version, resolution, horizon and protocol. Missing context stays unverified.</p>`;
}
