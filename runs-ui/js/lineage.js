import { timestamp } from './derive.js';

export function runMeta(run) { return run.config?.runs_meta || run.config?._runs || {}; }
export function parentOf(run, runs) {
  const parent = runMeta(run).parent;
  if (!parent || !parent.project || !parent.run) return null;
  const matches = runs.filter((r) => r.project === parent.project && r.name === parent.run && (!parent.id || r.id === parent.id));
  return matches.length === 1 && matches[0].key !== run.key ? matches[0] : null;
}
export function childrenOf(run, runs) { return runs.filter((candidate) => parentOf(candidate,runs)?.key === run.key); }
export function lineageOf(run, runs) {
  const parent = parentOf(run,runs);
  const root = parent || run;
  return [root, ...childrenOf(root,runs)].slice(0,4);
}
export function checkpoints(logs = [], currentStep = null) {
  const points = logs.filter((row) => row['_event/ckpt'] && Number.isFinite(row.step)).slice().sort((a,b) => (timestamp(a.timestamp) ?? -Infinity) - (timestamp(b.timestamp) ?? -Infinity));
  const gaps = points.slice(1).map((row,i) => row.step - points[i].step).filter((gap) => gap > 0).sort((a,b) => a-b);
  const m = Math.floor(gaps.length/2), cadence = gaps.length ? (gaps.length % 2 ? gaps[m] : (gaps[m-1] + gaps[m]) / 2) : null;
  const last = points.at(-1) || null;
  return {points,last,cadence,old:Boolean(last && cadence && Number.isFinite(currentStep) && currentStep - last.step > 3*cadence)};
}
export function resumeCommand(run) {
  const meta = runMeta(run), last = checkpoints(run.logs,run.derived?.lastStep).last;
  if (!last || typeof meta.resume_cmd !== 'string' || typeof meta.ckpt_path_template !== 'string') return null;
  const path = meta.ckpt_path_template.replaceAll('{step}', String(last.step));
  return meta.resume_cmd.replaceAll('{ckpt}',path).replaceAll('{step}',String(last.step));
}
