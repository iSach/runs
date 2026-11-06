// Recorded metadata wins over project defaults; no implicit unit conversion.
export function scalarKeys(run) {
  return [...new Set((run.logs || []).flatMap((row) => Object.entries(row)
    .filter(([key,value]) => !['step','timestamp'].includes(key) && !key.startsWith('_') && !key.startsWith('monitor/') && Number.isFinite(value)).map(([key]) => key)))].sort();
}
export function metricDefinition(run, key) {
  const meta = run.config?.runs_meta || run.config?._runs || {};
  const defaults = run.projectSettings?.metrics?.[key] || {};
  const recorded = meta.metrics?.[key] || {};
  const primary = key === meta.primary_metric ? {
    ...(Object.hasOwn(meta,'primary_unit') ? {unit:meta.primary_unit || '1'} : {}),
    ...(Object.hasOwn(meta,'primary_direction') ? {direction:meta.primary_direction} : {}),
  } : {};
  const definition = {...defaults, ...primary, ...recorded};
  return {key, label:definition.label || key,
    unit:typeof definition.unit === 'string' && definition.unit.trim() ? definition.unit.trim() : null,
    direction:['min','max'].includes(definition.direction) ? definition.direction : Object.hasOwn(definition,'direction') ? null : /(^|\/)loss$/i.test(key) ? 'min' : null,
    pinned:defaults.pinned === true,
    recorded: {...primary,...recorded},
  };
}
export function metricChoices(run) {
  const keys = new Set(scalarKeys(run));
  const train = keys.has('train/loss') ? 'train/loss' : keys.has('loss') ? 'loss' : 'train/loss';
  const val = keys.has('val/loss') ? 'val/loss' : keys.has('eval/loss') ? 'eval/loss' : train;
  const choices = [{id:'loss',label:'LOSS',key:val},
    {id:'primary',label:'PRIMARY',key:(run.config?.runs_meta || run.config?._runs)?.primary_metric || val},
    {id:'lr',label:'LR',key:'lr'}, {id:'grad',label:'GRAD',key:'grad_norm'}, {id:'train',label:'TRAIN / LOSS',key:train}];
  const known = new Set(choices.map((choice) => choice.key));
  return [...choices, ...[...keys].filter((key) => !known.has(key)).map((key) => ({id:`metric:${key}`,label:metricDefinition(run,key).label,key}))]
    .map((choice,index) => ({...choice,index,pinned:metricDefinition(run,choice.key).pinned}))
    .sort((a,b) => Number(b.pinned)-Number(a.pinned) || a.index-b.index);
}
export function selectedRunMetric(run, requested) {
  const choices = metricChoices(run), keys = new Set(scalarKeys(run));
  const defaultKey = run.projectSettings?.defaultMetric || (run.config?.runs_meta || run.config?._runs)?.primary_metric;
  return choices.find((choice) => choice.id === requested)
    || (!requested && choices.find((choice) => choice.key === defaultKey && keys.has(choice.key)))
    || choices.find((choice) => keys.has(choice.key)) || choices[0];
}
