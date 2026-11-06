import { escapeHtml as e, metricRows } from '../ui/helpers.js';
import { formatAge, formatStep, formatValue } from '../format.js';
import { schedulerState } from '../derive.js';
import { checkpoints, childrenOf, parentOf, resumeCommand, runMeta } from '../lineage.js';
import { hrefRun } from '../router.js';
import { systemCard } from '../ui/system.js';
import { durationLabel, queueDetails, timeLimitProjection } from '../queue.js';

export function metricChoices(run) {
  const keys = new Set(run.logs.flatMap((row) => Object.keys(row)));
  const train = keys.has('train/loss') ? 'train/loss' : keys.has('loss') ? 'loss' : 'train/loss';
  const val = keys.has('val/loss') ? 'val/loss' : keys.has('eval/loss') ? 'eval/loss' : train;
  return [{ id:'loss', label:'LOSS', key:val }, { id:'primary', label:'PRIMARY', key:(run.config?.runs_meta || run.config?._runs)?.primary_metric || val }, { id:'lr', label:'LR', key:'lr' }, { id:'grad', label:'GRAD', key:'grad_norm' }];
}
export function runView(run, params, selected, allRuns = []) {
  const d = run.derived, choices = metricChoices(run);
  const active = choices.find((m) => m.id === params.get('m')) || choices[0];
  const last = (key) => metricRows(run, key).at(-1)?.value;
  const total = Number((run.config?.runs_meta || run.config?._runs)?.total_steps), percentage = total > 0 && Number.isFinite(d.lastStep) ? Math.min(100, Math.max(0, 100*d.lastStep/total)) : null;
  const config = Object.entries(run.config || {}).filter(([key]) => !key.startsWith('_') && !['runs_meta','runs_slurm'].includes(key));
  const visibleConfig = params.get('config') === 'all' ? config : config.slice(0, 10);
  const ckpt = checkpoints(run.logs,d.lastStep), parent = parentOf(run,allRuns), children = childrenOf(run,allRuns), parentInfo = runMeta(run).parent;
  const resume = resumeCommand(run);
  const queue = d.state === 'queue' ? queueDetails(run) : null, projection = timeLimitProjection(run);
  const attempts = run.history?.attempts || [];
  const jobs = attempts.map((attempt,index) => {
    const job = attempt.jobId ?? (index === attempts.length - 1 ? run.jobId : null);
    const status = job && d.schedulerFresh ? schedulerState(run.schedulerRows?.[`job/${job}/state`]) : null;
    const texture = status === 'COMPLETED' ? 'done' : ['FAILED','TIMEOUT','OUT_OF_MEMORY','CANCELLED','NODE_FAIL','PREEMPTED'].includes(status) ? 'fail' : ['RUNNING','COMPLETING'].includes(status) ? 'run' : ['PENDING','CONFIGURING'].includes(status) ? 'queue' : 'unk';
    const span = attempt.startAt !== null && attempt.endAt !== null ? formatAge(attempt.startAt,attempt.endAt) : '—';
    return `<div class="attempt-row"><span class="state-icon tx-${texture}" aria-hidden="true"></span> JOB ${e(job ?? '—')} · ${e(status || 'UNKNOWN')} · ${formatStep(attempt.firstStep)}–${formatStep(attempt.lastStep)} · observed ${span}</div>`;
  }).join('');
  const schedulerTexture = !d.schedulerFresh ? 'unk' : ['PENDING','CONFIGURING'].includes(d.schedulerState) ? 'queue' : ['RUNNING','COMPLETING'].includes(d.schedulerState) ? 'run' : d.schedulerState === 'COMPLETED' ? 'done' : ['FAILED','TIMEOUT','OUT_OF_MEMORY','CANCELLED','NODE_FAIL','PREEMPTED'].includes(d.schedulerState) ? 'fail' : 'unk';
  const historicalState = d.schedulerStateAt && d.schedulerAt-d.schedulerStateAt > 60000 ? ` · last observed ${formatAge(d.schedulerStateAt,run.now)} ago` : '';
  const signals = [
    ['SCHED', d.schedulerFresh ? `${d.schedulerState || 'NO JOB'}${historicalState}` : d.terminal ? `Last known ${d.terminal} · cluster unavailable` : run.jobId ? 'Unknown · cluster unavailable' : 'Local run', schedulerTexture],
    ['PROG', d.lastLogAt ? `Last metric data received ${formatAge(d.lastLogAt,run.now)} ago` : 'No progress recorded', d.progressFresh ? 'run' : d.schedulerFresh ? 'stale' : 'unk'],
    ['SYNC', d.schedulerAt ? `Cluster observation ${formatAge(d.schedulerAt,run.now)} ago${d.schedulerFresh ? '' : ' · stale'}` : 'No cluster observation', d.schedulerFresh ? 'run' : 'unk'],
    ['CKPT', ckpt.last ? `last @${formatStep(ckpt.last.step)} · received ${formatAge(ckpt.last.timestamp,run.now)} ago · ${ckpt.points.length} observed${ckpt.cadence ? ` · every ${formatStep(ckpt.cadence)}` : ''}` : 'No checkpoint recorded', null],
    ['STEP', `${formatStep(d.lastStep)} / ${Number.isFinite(total) && total > 0 ? formatStep(total) : '—'}${percentage === null ? '' : ` · ${percentage.toFixed(1)}%`}`, null],
  ];
  return `<header class="detail-bar"><a href="#/">‹ RUNS</a><span>JOB ${e(run.jobId || '—')}</span><button data-action="toggle-compare" data-pick="${e(run.key)}">${selected ? '■ IN CMP' : '□ COMPARE'}</button></header>
    <section class="detail-title"><span class="t-label">${e(run.project)} / ${e(run.cluster || 'LOCAL')}</span><h1>${e(run.name)}</h1><span class="state-icon tx-${d.state}" aria-hidden="true"></span> <span class="chip chip-${d.state}">${e(d.code)}${d.state === 'stale' && d.lastLogAt ? ` ${e(formatAge(d.lastLogAt,run.now))}` : ''}</span> <span>${d.state === 'stale' ? 'No new metric data received — job still running' : d.state === 'unk' ? 'Current state is unknown' : d.state === 'run' ? 'Recent metric data received' : e(d.code)}</span></section>
    ${projection?.risk ? `<section class="attempts"><span class="state-icon tx-stale" aria-hidden="true"></span> <span class="chip chip-stale">TIMEOUT RISK</span> Estimated shortfall ${durationLabel(projection.shortfallSeconds)}. <small>Projection uses sampled metric receipt times; Slurm still reports ${e(d.schedulerState)}.</small></section>` : ''}
    ${d.state === 'fail' ? `<section class="attempts"><span class="t-label">CHECKPOINT</span><div>${ckpt.last ? `Last observed at step ${formatStep(ckpt.last.step)}${Number.isFinite(d.lastStep) && d.lastStep > ckpt.last.step ? ` · ${formatStep(d.lastStep-ckpt.last.step)} subsequent steps` : ''}.` : 'No checkpoint was recorded.'}</div>${resume ? `<button data-action="copy-resume" data-command="${e(resume)}">COPY RESUME CMD</button><span id="copy-status" aria-live="polite"></span>` : ckpt.last ? '<small>No checkpoint path template recorded; resume command unavailable.</small>' : ''}</section>` : ''}
    <section class="metric-tiles">${[[choices[0],'VAL / LOSS'],[choices[1],'PRIMARY'],[{id:'train', key:choices[0].key === 'loss' ? 'loss' : 'train/loss'},'TRAIN / LOSS'],[choices[2],'LR']].map(([m,label]) => `<button data-metric="${e(m.id === 'train' ? 'loss' : m.id)}" class="${m.id === active.id ? 'active' : ''}"><small>${label}</small><strong>${formatValue(last(m.key))}</strong></button>`).join('')}</section>
    <section class="chart-card"><div class="chart-tabs">${choices.map((m) => `<button data-metric="${m.id}" aria-pressed="${m.id === active.id}">${m.label}</button>`).join('')}</div><div id="chart-host"></div><div class="chart-controls">${parent || children.length ? `<button data-action="lineage">${params.get('lineage') === '1' ? '■' : '□'} LINEAGE</button>` : ''}<button data-action="superseded">${params.get('ghost') === '1' || (params.get('ghost') === null && globalThis.matchMedia?.('(min-width: 1024px)').matches) ? '■' : '□'} SUPERSEDED</button><button data-action="smooth">${params.get('smooth') === '1' ? '■' : '□'} SMOOTH</button><button data-action="toggle-scale">Y: ${params.get('y') === 'log' ? 'LOG' : params.get('y') === 'lin' ? 'LIN' : 'AUTO'}</button><button data-action="expand">EXPAND ⤢</button></div></section>
    <section class="signals">${signals.map(([name,value,texture]) => `<div><b>${name}</b><span class="state-icon ${texture ? `tx-${texture}` : ''}" aria-hidden="true"></span><span>${e(value)}${name === 'STEP' && percentage !== null ? `<span class="progress-ticks" aria-label="${percentage.toFixed(1)} percent complete">${Array.from({length:10},(_,i) => `<i class="${percentage >= (i + 1) * 10 ? `filled ${['stale','unk','fail'].includes(d.state) ? `tx-${d.state}` : ''}` : ''}" aria-hidden="true"></i>`).join('')}</span>` : ''}</span></div>`).join('')}</section>
    ${queue ? `<section class="attempts"><span class="t-label">QUEUE</span><div>Reason ${e(queue.reason || 'unknown')} · position ${queue.position ?? '—'} · estimated start ${queue.eta === null ? 'unavailable' : `+${durationLabel(queue.eta)}`} · fair-share ${queue.fairshare === null ? '—' : formatValue(queue.fairshare)}</div><small>Position covers the user's observed jobs in this partition.</small></section>` : ''}
    <details class="attempts collapsible" ${globalThis.matchMedia?.('(min-width: 1024px)').matches ? 'open' : ''}><summary class="t-label">JOBS · ${attempts.length} OBSERVED ATTEMPTS</summary>${jobs || '<div>No attempt information recorded.</div>'}<small>Attempt history uses sampled rows and server receipt timestamps.</small></details>
    ${(parent || children.length || parentInfo) ? `<section class="attempts"><span class="t-label">LINEAGE</span><div>${parent ? `Parent <a href="${hrefRun(parent)}">${e(parent.name)}</a> @${formatStep(parentInfo.step)}` : parentInfo ? 'Parent unavailable or ambiguous' : 'Root run'} · ${children.length} children</div><button data-action="lineage-compare">COMPARE LINEAGE</button></section>` : ''}
    <details class="collapsible system-wrapper" ${globalThis.matchMedia?.('(min-width: 1024px)').matches ? 'open' : ''}><summary>SYSTEM · ${e(run.system?.code || 'UNKNOWN')} · ${e(run.system?.reason || 'No samples')}</summary>${systemCard(run)}</details>
    <section class="config-table"><h2>CONFIG</h2>${visibleConfig.length ? visibleConfig.map(([key,value]) => `<div><span>${e(key)}</span><strong>${e(typeof value === 'object' ? JSON.stringify(value) : value)}</strong></div>`).join('') : '<p>No configuration recorded.</p>'}${config.length > 10 ? `<button data-action="toggle-config">${params.get('config') === 'all' ? 'SHOW LESS' : `SHOW ALL ${config.length} KEYS`}</button>` : ''}</section>`;
}
