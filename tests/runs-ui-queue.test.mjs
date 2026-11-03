import test from 'node:test';
import assert from 'node:assert/strict';
import { observedJobs, timeLimitProjection } from '../runs-ui/js/queue.js';

test('time-limit projection warns before timeout without changing run state', () => {
  const run = {jobId:'9',derived:{schedulerFresh:true,progressFresh:true,schedulerState:'RUNNING',lastStep:20,state:'run'},schedulerRows:{'job/9/elapsed_s':3000,'job/9/limit_s':4000},config:{runs_meta:{total_steps:100}},history:{current:{loss:[{step:10,timestamp:'2026-01-01T00:00:00Z',attemptIndex:0},{step:20,timestamp:'2026-01-01T00:10:00Z',attemptIndex:0}]}}};
  const result = timeLimitProjection(run);
  assert.equal(result.risk,true);
  assert.equal(run.derived.state,'run');
  assert.equal(timeLimitProjection({...run,derived:{...run.derived,schedulerFresh:false}}),null);
  assert.equal(timeLimitProjection({...run,schedulerRows:{}}),null);
});
test('queue includes unmatched jobs but never uses an expired scheduler snapshot', () => {
  const now = Date.parse('2026-01-01T00:00:00Z');
  const store = {demo:true,offline:false,config:{},data:{snapshotAt:now,scheduler:{cluster:{observedAt:now,row:{'job/123/state':1,'job/123/est_start_s':3600}}}}};
  assert.equal(observedJobs(store,[])[0].estimatedStart,now+3600000);
  store.data.scheduler.cluster.observedAt = now-16*60000;
  assert.deepEqual(observedJobs(store,[]),[]);
});
