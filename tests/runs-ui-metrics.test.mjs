import test from 'node:test';
import assert from 'node:assert/strict';
import { metricChoices, runView, selectedRunMetric } from '../runs-ui/js/views/run.js';
import { formatValue } from '../runs-ui/js/format.js';

const run = {name:'classifier',project:'p',key:'p/r',now:Date.now(),config:{runs_meta:{primary_metric:'eval/accuracy',primary_direction:'max'}},logs:[{step:0,'eval/accuracy':.4,'_event/attempt':1,'monitor/produced_unix':1},{step:1,'eval/accuracy':.8,'field/error':.2}],derived:{state:'run',code:'RUN',lastStep:1,schedulerFresh:false}};

test('metric picker exposes actual scalar names and preserves legacy metric aliases', () => {
  const choices = metricChoices(run);
  for (const id of ['loss','primary','lr','grad','train','metric:field/error']) assert.ok(choices.some((choice) => choice.id === id));
  assert.ok(!choices.some((choice) => choice.key.startsWith('_') || choice.key.startsWith('monitor/')));
  assert.equal(selectedRunMetric(run,null).key,'eval/accuracy');
  assert.equal(selectedRunMetric(run,'lr').key,'lr');
});

test('best summary honours maximized metrics and does not invent a direction for arbitrary scalars', () => {
  const primary = runView(run,new URLSearchParams({m:'primary'}),false);
  assert.ok(primary.includes('data-best-direction="max"'));
  assert.ok(primary.includes(`MAX <strong>${formatValue(.8)}</strong>`));
  const arbitrary = runView(run,new URLSearchParams({m:'metric:field/error'}),false);
  assert.ok(arbitrary.includes('data-best-direction=""'));
});
