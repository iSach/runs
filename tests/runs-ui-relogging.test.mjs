import test from 'node:test';
import assert from 'node:assert/strict';
import { deriveRun, reconcileLogs, reconcileMetric } from '../runs-ui/js/derive.js';

const row = (second, step, extra = {}) => ({timestamp:`2026-11-02T12:00:${String(second).padStart(2,'0')}Z`,step,...extra});

test('explicit resume keeps newest value and retains old attempts', () => {
  const rows = [row(0,0,{'_event/attempt':1,'_attempt/job_id':10}),row(1,10,{loss:4}),row(2,20,{loss:3}),row(3,10,{'_event/attempt':1,'_attempt/job_id':11,'_attempt/resume_step':10}),row(4,10,{loss:2}),row(5,20,{loss:1})];
  const result = reconcileLogs(rows);
  assert.equal(result.attempts.length,2);
  assert.equal(result.attempts[1].jobId,11);
  assert.deepEqual(result.current.loss.map((p) => p.value),[2,1]);
  assert.deepEqual(result.superseded.loss.map((p) => p.value),[4,3]);
  assert.ok(result.superseded.loss.every((p) => p.attemptIndex === 0));
});

test('step rollback without an event starts a new attempt', () => {
  const result = reconcileLogs([row(0,10,{loss:4}),row(1,20,{loss:3}),row(2,10,{loss:2})]);
  assert.equal(result.attempts.length,2);
  assert.equal(result.attempts[1].explicit,false);
  assert.equal(result.current.loss[0].value,2);
});

test('out of order receipt timestamps and ties have deterministic newest wins', () => {
  const result = reconcileMetric([{step:1,value:3,timestamp:'2026-01-01T00:00:03Z'},{step:1,value:1,timestamp:'2026-01-01T00:00:01Z'},{step:1,value:4,timestamp:'2026-01-01T00:00:03Z'}]);
  assert.equal(result.points[0].value,4);
  assert.deepEqual(result.superseded.map((p) => p.value),[1,3]);
  assert.equal(result.uncertain,true);
});

test('an attempt event or system sample alone does not count as training progress', () => {
  const now = Date.parse('2026-11-02T12:00:01Z');
  const result = deriveRun({now,jobId:'42',scheduler:{state:2,observedAt:now},logs:[row(1,0,{'_event/attempt':1,'sys/data_wait_frac':.8})]});
  assert.equal(result.progressFresh,false);
  assert.equal(result.state,'stale');
});


test('delivery bookkeeping and delayed media rows cannot manufacture progress or attempts', () => {
  const logs = [{step:10,timestamp:'2026-11-02T12:00:00Z',loss:.1},
    {step:1,timestamp:'2026-11-02T12:01:00Z'},
    {step:0,timestamp:'2026-11-02T12:02:00Z','monitor/produced_unix':1}];
  const history = reconcileLogs(logs);
  assert.equal(history.attempts.length,1);
  assert.equal(history.attempts[0].lastStep,10);
  const d = deriveRun({logs,now:Date.parse('2026-11-02T12:03:00Z')});
  assert.equal(d.lastStep,10);
  assert.equal(d.lastLogAt,Date.parse('2026-11-02T12:00:00Z'));
});
