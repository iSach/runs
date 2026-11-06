import test from 'node:test';
import assert from 'node:assert/strict';
import {alignedComparison, baselineRun, comparisonIssues} from '../runs-ui/js/baseline.js';
import {compareMetric} from '../runs-ui/js/views/compare.js';

function run(id, values, metadata = {}) {
  return {id,key:`p/${id}`,config:{dataset:'field',dataset_version:'v1',resolution:'64x64',horizon:32,evaluation_protocol:'rmse-v1',runs_meta:{metrics:{rmse:{unit:'K',direction:'min',...metadata}}}},logs:values.map(([step,rmse]) => ({step,rmse}))};
}
const entry = (run) => ({run,key:'rmse'});
test('baseline aligns at the latest exact shared step and deltas use raw values', () => {
  const a = run('a',[[1,10],[2,8],[4,6]]), b = run('b',[[1,9],[2,6],[3,5]]);
  const result = alignedComparison([entry(a),entry(b)],a.key);
  assert.equal(result.step,2); assert.equal(result.rows[1].delta,-2); assert.equal(result.rows[1].percent,-25);
  assert.equal(result.rows[1].result,'BETTER');
  const pinned = alignedComparison([entry(a),entry(b)],a.key,4);
  assert.equal(pinned.rows[1].delta,null);
  assert.match(pinned.rows[1].issues[0],/No exact sample/);
});
test('scientific mismatches and missing context suppress quantitative deltas', () => {
  const a = run('a',[[1,10]]), b = run('b',[[1,9]],{unit:'m'});
  assert.match(comparisonIssues(a,b,'rmse','rmse').join(),/Units differ/);
  b.config.runs_meta.metrics.rmse.unit = 'K'; b.config.horizon = 64;
  assert.equal(alignedComparison([entry(a),entry(b)],a.key).rows[1].delta,null);
  delete b.config.dataset_version;
  assert.match(comparisonIssues(a,b,'rmse','rmse').join(),/Context unverified: dataset version/);
  assert.match(comparisonIssues(a,b,'rmse','other').join(),/Metric keys differ/);
  a.config.eval_max_sims = 10; b.config.eval_max_sims = 5;
  assert.match(comparisonIssues(a,b,'rmse','rmse').join(),/evaluation subset differs/);
  assert.equal(compareMetric(a,'metric:absent'),'absent');
});
test('zero baseline has no percentage and maximum goals reverse the assessment', () => {
  const a = run('a',[[1,0]],{direction:'max'}), b = run('b',[[1,1]],{direction:'max'});
  const row = alignedComparison([entry(a),entry(b)],a.key).rows[1];
  assert.equal(row.delta,1); assert.equal(row.percent,null); assert.equal(row.result,'BETTER');
});
test('baseline identity survives array order and defaults to its stable series slot', () => {
  const a = run('a',[]), b = run('b',[]), picks = [{key:a.key,slot:2},{key:b.key,slot:0}];
  assert.equal(baselineRun([a,b],null,picks).key,b.key);
  assert.equal(baselineRun([b,a],a.key,picks).key,a.key);
  assert.equal(baselineRun([b,a],'missing',picks).key,b.key);
});
