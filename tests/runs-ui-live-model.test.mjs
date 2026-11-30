// Pure helpers of the live view (runs-ui/js/live/model.js); no browser needed.
// Each check is evaluated in order, as written, and reported as its own test.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as m from '../runs-ui/js/live/model.js';

const check = (name, ok) => test(name, () => assert.ok(ok));
const now = Date.parse('2026-11-11T12:00:00Z'), iso = (msAgo) => new Date(now - msAgo).toISOString();
const run = (extra) => ({ id: 'a', name: 'rusty-77-exp', config: { runs_slurm: { cluster: 'rusty', job_id: '77' } }, rows: 100, firstAt: iso(3600e3), lastAt: iso(20e3), ...extra });
check('name strips cluster-job prefix', m.displayName(run()) === 'exp');
check('name kept without metadata', m.displayName({ name: 'plain', config: {} }) === 'plain');
check('ages', m.ageShort(iso(12e3), now) === '12s' && m.ageShort(iso(5 * 60e3), now) === '5m' && m.ageShort(iso(3 * 3600e3 + 5 * 60e3), now) === '3h05m' && m.ageShort(iso(2 * 86400e3), now) === '2d');
check('fresh data is live', m.runStatus(run(), now).state === 'run');
check('replayed old data is stale by producer time', m.runStatus(run({ firstProducedAt: now - 7_200_000, lastProducedAt: now - 3_600_000 }), now).state === 'quiet');
const silent = m.runStatus(run({ lastAt: iso(2 * 86400e3) }), now);
check('silence is quiet, never failure', silent.state === 'quiet' && !silent.live && silent.code === '');
const sched = (state, ageMs = 60e3) => ({ row: { 'job/77/state': state }, observedAt: now - ageMs });
check('scheduler failure is authoritative', m.runStatus(run(), now, sched(5)).code === 'TIMEOUT' && m.runStatus(run(), now, sched(5)).state === 'fail');
check('scheduler completion', m.runStatus(run({ lastAt: iso(86400e3) }), now, sched(3, 86400e3)).state === 'done');
check('running without data is stale', m.runStatus(run({ lastAt: iso(3 * 3600e3) }), now, sched(2)).state === 'stale');
check('old running observation is ignored', m.runStatus(run({ lastAt: iso(3 * 3600e3) }), now, sched(2, 3600e3)).state === 'quiet');
check('pending is queued', m.runStatus(run({ lastAt: null, rows: 0 }), now, sched(1)).state === 'queue');
test('fresh metrics after a queue observation make the run live until a later requeue', () => {
  for (const state of [1, 11]) {
    const status = m.runStatus(run(), now, sched(state));
    assert.equal(status.state, 'run');
    assert.equal(status.live, true);
    assert.equal(status.code, 'LIVE');
    assert.equal(m.runStatus(run(), now, sched(state, 10e3)).state, 'queue');
  }
});
const said = (r, s) => m.statusText(m.runStatus(r, now, s), r, now);
check('stale is explained with its age', said(run({ lastAt: iso(2 * 3600e3) }), sched(2)) === 'Slurm says this job is running, but no data has arrived for 2h.');
check('endings are explained in words', said(run(), sched(6)) === 'Slurm ended this job: out of memory.');
check('silence is explained, not judged', said(run({ lastAt: iso(3 * 86400e3) })) === 'No new data for 3d, and no Slurm report on how it ended.');
const reported = new Map();
m.mergeAggregate(reported, [{ run_id: 'r', n: 2, last_id: 5, last_ts: iso(1), first_ts: iso(9) }, { run_id: 'q', n: 1, last_id: 6, last_ts: iso(1), first_ts: iso(9), outcome: null }]);
m.mergeAggregate(reported, [{ run_id: 'r', n: 1, last_id: 7, last_ts: iso(1), first_ts: iso(1), outcome: 1 }]);
check('a reported ending is kept from the run list query', reported.get('r').outcome === 1 && reported.get('q').outcome === undefined);
check('the run\'s own ending shows even with fresh data and no Slurm', m.runStatus(run({ outcome: 1 }), now).code === 'DONE' && !m.runStatus(run({ outcome: 1 }), now).live);
check('the run\'s own ending wins over a reused Slurm job id', m.runStatus(run({ outcome: 2 }), now, sched(3)).code === 'FAILED' && m.runStatus(run({ outcome: 3 }), now, sched(2)).code === 'STOPPED');
check('an unknown outcome says nothing', m.runStatus(run({ outcome: 4 }), now).state === 'run');
check('reported endings are explained', said(run({ outcome: 1 })) === 'The training script reported it completed.' && said(run({ outcome: 2 })) === 'The training script stopped on an error.');
const data = m.newRunData();
m.ingestRows(data, [
  { id: 1, step: 10, timestamp: iso(50e3), metrics: JSON.stringify({ 'train/loss': 1, '_event/attempt': 1, 'monitor/produced_unix': 5, 'eval/final': 3 }) },
  { id: 2, step: 20, timestamp: iso(40e3), metrics: '{"train/loss": NaN, "lr": 0.1}' },
  { id: 3, step: 20, timestamp: iso(30e3), metrics: { 'train/loss': 0.5, 'plots/state': { _type: 'trackio.image', file_path: 'p/r/20/a.png', caption: 'c' } } },
  { id: 4, step: 10, timestamp: iso(20e3), metrics: { 'train/loss': 0.9 } },
]);
const loss = m.seriesPoints(data.series.get('train/loss'));
check('resume keeps the newest value per step, in step order', JSON.stringify(loss.map((p) => [p.step, p.value])) === '[[10,0.9],[20,0.5]]');
check('internal and non-finite values are skipped', !data.series.has('_event/attempt') && !data.series.has('monitor/produced_unix') && data.series.get('lr').points.length === 1);
const lossRevision = data.series.get('train/loss').revision;
m.ingestRows(data, [{ id: 5, step: 10, timestamp: iso(15e3), metrics: { 'train/loss': 0.8 } }]);
check('older corrections bump the series revision and keep the latest step', data.series.get('train/loss').revision > lossRevision
  && m.seriesPoints(data.series.get('train/loss')).at(-1).value === 0.5);
check('media is collected once', data.media.length === 1 && data.media[0].field === 'plots/state' && data.lastId === 5);
m.ingestRows(data, [{ id: 3, step: 20, timestamp: iso(30e3), metrics: { 'plots/state': { _type: 'trackio.image', file_path: 'p/r/20/a.png' } } }]);
const groups = m.metricGroups([data]);
check('single values are tabled, curves charted', JSON.stringify(groups.map((g) => [g.name, g.charts, g.values])) === '[["train",["train/loss"],[]],["eval",[],["eval/final"]],["general",[],["lr"]]]');
check('metric filter', m.metricGroups([data], 'LOSS').length === 1);
const runs = new Map([['a', { id: 'a', name: 'a', config: {} }]]);
const cursor = m.mergeAggregate(runs, [{ run_id: 'a', n: 3, last_id: 7, last_step: 30, last_ts: iso(1), first_ts: iso(9) }, { run_id: 'new', run_name: 'fresh', n: 1, last_id: 9, last_step: 1, last_ts: iso(1), first_ts: iso(1) }]);
check('aggregate merges and never drops an unseen run', cursor === 9 && runs.get('a').rows === 3 && runs.get('a').lastStep === 30 && runs.get('new').name === 'fresh' && runs.get('new').pendingConfig);
const sys = m.newSystemData();
m.ingestSystem(sys, [
  { id: 1, timestamp: iso(30e3), metrics: JSON.stringify({ 'gpu/0/utilization': 80, 'gpu/0/allocated_memory': 10, 'gpu/0/total_memory': 40 }) },
  { id: 2, timestamp: iso(29e3), metrics: { 'cpu/utilization': 30, 'memory/used': 16, 'memory/total': 64 } },
]);
const s = m.systemSummary(sys, now);
check('GPU and CPU rows merge', s.fresh && s.gpus.length === 1 && s.gpus[0].util === 80 && s.cpu === 30 && s.ram === 25 && s.gpus[0].history.at(-1) === 80 && s.gpus[0].history[0] === null && sys.lastId === 2);
check('old samples are not fresh', !m.systemSummary(sys, now + 3600e3).fresh);
const idle = m.newSystemData();
m.ingestSystem(idle, Array.from({ length: 70 }, (_, i) => ({ id: i + 1, timestamp: iso((70 - i) * 10e3), metrics: { 'gpu/0/utilization': 1, 'gpu/0/allocated_memory': 30 } })));
check('ten idle minutes with memory held is IDLE', m.systemSummary(idle, now).idle && !m.systemSummary(sys, now).idle);
check('no samples, no panel', m.systemSummary(m.newSystemData(), now) === null);
const units = [['rollout/peak_cuda_allocated_bytes', 45039104, '43.0 MiB'], ['rollout/vram_headroom_fraction', 0.992, '99.2 %'], ['rollout/wall_seconds', 3.644, '3.644 s'],
  ['speed/x/model_only_ms_per_call', 3.992, '3.992 ms'], ['speed/x/native_frames_per_second', 274.4, '274.4/s'], ['speed/x/sim_seconds_per_wall_second', 0.6861, '0.6861×'],
  ['validation/goop/a/stretch_rms_percent_mean', 35.56, '35.56 %'], ['rollout/batch_size', 1, '1'], ['eval/scene_count', 1924, '1,924'], ['rollout/render_fps', 60, '60 fps'],
  ['train/total_seconds', 7380, '2h03m'], ['train/loss', 0.069, '0.069'], ['train/step_seconds', 0.25, '250.0 ms']];
for (const [key, value, want] of units) check(`unit ${key} → ${want} (got ${m.formatMetric(key, value)})`, m.formatMetric(key, value) === want);
const sections = m.valueSections(['validation/goop/post/post_max', 'validation/goop/post/min', 'validation/count', 'validation/sand/post/max']);
check('values split by repeated path, plain keys first', JSON.stringify(sections.map((s) => [s.path, s.items.map((i) => i.leaf)])) === '[["",["count"]],["goop/post",["max","min"]],["sand/post",["max"]]]');
const counted = new Map();
m.mergeAggregate(counted, [{ run_id: 'e', n: 5, last_id: 3, last_step: 1, steps: 2 }]);
m.mergeAggregate(counted, [{ run_id: 'e', n: 1, last_id: 4, last_step: 1, steps: 1 }]);
check('distinct steps never shrink', counted.get('e').steps === 2);
const grid = m.valueLayout(['v/goop/post/post_a', 'v/goop/post/post_b', 'v/sand/post/post_a', 'v/sand/post/post_b', 'v/count', 'v/x/only/z']);
check('sections differing only in their first part become a table', JSON.stringify(grid.map((b) => [b.type, b.path, b.columns || b.items.map((i) => i.leaf)])) === '[["list","",["count"]],["matrix","post",["goop","sand"]],["list","x/only",["z"]]]' && grid[1].rows.map((r) => r.leaf).join() === 'a,b');
check('no tables when comparing', m.valueLayout(['v/goop/post/a', 'v/sand/post/a'], { matrix: false }).every((b) => b.type === 'list'));
const prog = m.progressOf({ lastStep: 500, config: { runs_meta: { total_steps: 1000 } } }, { marks: [{ step: 400, at: now - 100e3 }, { step: 500, at: now }] }, now, true);
check('progress and ETA from the recent step rate', prog.fraction === 0.5 && Math.round(prog.eta.ms) === 500e3);
check('no progress without total_steps', m.progressOf({ lastStep: 5, config: {} }, null, now) === null);
check('day labels', m.dayLabel(now, now) === 'TODAY' && m.dayLabel(now - 86400e3, now) === 'YESTERDAY');
check('an idle week opens the week before the newest run', m.openSince([now - 20 * 86400e3], now) < now - 20 * 86400e3 && m.openSince([now - 3600e3], now) > now - 8 * 86400e3);
const cd = m.newRunData();
m.ingestRows(cd, [
  { id: 1, step: 100, timestamp: iso(30e3), metrics: { 'spectra/energy': { _type: 'runs.curve', v: 1, x: [1, 2, 4], y: [1, null, .1], x_label: 'k', x_scale: 'log' } } },
  { id: 2, step: 300, timestamp: iso(20e3), metrics: { 'spectra/energy': { _type: 'runs.curve', v: 1, y: [3, 2] } } },
  { id: 3, step: 200, timestamp: iso(10e3), metrics: { 'spectra/energy': { _type: 'runs.curve', v: 1, y: [5] } } },
]);
const recs = cd.curves.get('spectra/energy');
check('curves are kept per step in order, not as media or scalars', recs.map((r) => r.step).join() === '100,200,300' && !cd.media.length && !cd.series.has('spectra/energy'));
check('curve points keep gaps and default x', recs[0].points[1].value === null && recs[0].xScale === 'log' && recs[2].points[1].step === 1 && recs[2].xLabel === 'index');
check('a chosen step shows the record at or before it', m.recordAt(recs, 250).step === 200 && m.recordAt(recs, 50).step === 100 && m.recordAt(recs, null).step === 300);
check('curves become tiles in their group', JSON.stringify(m.metricGroups([cd])) === '[{"name":"spectra","charts":["spectra/energy"],"values":[]}]');
check('config flattening hides internals', JSON.stringify(m.flattenConfig({ seed: 1, _Command: 'x', runs_meta: {}, runs_slurm: { job_id: '7' } })) === '{"seed":1,"runs_slurm.job_id":"7"}');
