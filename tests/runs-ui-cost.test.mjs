import test from 'node:test';
import assert from 'node:assert/strict';
import { allocationProjection, idleIntervals, integratePower, runCost } from '../runs-ui/js/cost.js';
import { aggregateProjects } from '../runs-ui/js/views/cost.js';

const start = Date.parse('2026-01-01T00:00:00Z'), now = start + 3600000;
const samples = Array.from({length:361},(_,i)=>({timestamp:new Date(start+i*10000).toISOString(),'gpu/total_power':100,'gpu/0/utilization':i <= 120 ? 5 : 80,'gpu/0/allocated_memory':2,'gpu/1/utilization':i <= 120 ? 5 : 80,'gpu/1/allocated_memory':2}));
const run = {now,cluster:'c',jobId:'9',derived:{schedulerFresh:true,schedulerAt:now},schedulerRows:{'job/9/state':4,'job/9/elapsed_s':3600,'job/9/alloc_gpus':2,'job/9/start_ts':start/1000,'job/9/end_ts':now/1000},systemLogs:samples,history:{attempts:[{index:0,jobId:9}],events:[{type:'checkpoint',attemptIndex:0,timestamp:new Date(start+600000).toISOString()}],current:{'val/loss':[{step:5,value:.2,timestamp:new Date(start+1800000).toISOString(),attemptIndex:0}]}},config:{runs_meta:{}}};

test('power integration has correct units and excludes long gaps', () => {
  assert.ok(Math.abs(integratePower(samples).kwh-.1)<1e-10);
  assert.equal(integratePower([samples[0],samples.at(-1)]).seconds,0);
  assert.equal(idleIntervals(samples).length,1);
});
test('cost unions idle and post-checkpoint waste without double-counting', () => {
  const result = runCost(run,{cost:{kwhPerGpuHourFallback:.31}});
  assert.equal(result.gpuHours,2);
  assert.ok(Math.abs(result.energyKwh-.1)<1e-10);
  assert.equal(result.energyMethod,'observed');
  assert.equal(result.wastedGpuHours,2);
  assert.equal(result.costToMinGpuHours,1);
});
test('missing allocations stay unknown and missing power uses a labelled fallback', () => {
  const missing = runCost({...run,schedulerRows:{'job/9/state':2,'job/9/elapsed_s':3600}},{});
  assert.equal(missing.gpuHours,null);
  const fallback = runCost({...run,systemLogs:[]},{cost:{kwhPerGpuHourFallback:.31}});
  assert.equal(fallback.energyKwh,.62);
  assert.equal(fallback.energyMethod,'fallback estimate');
  assert.equal(fallback.wastedPartial,true);
});
test('allocation projection requires observed usage and a meaningful history', () => {
  const obs={row:{'cluster/alloc_used_h':200,'cluster/alloc_total_h':1000,'cluster/alloc_reset_ts':(now+10*86400000)/1000},logs:[{'agent/observed_unix':(now-86400000)/1000,'cluster/alloc_used_h':100},{'agent/observed_unix':now/1000,'cluster/alloc_used_h':200}]};
  assert.ok(allocationProjection(obs,{},now).exceedAt > now);
  assert.equal(allocationProjection({row:{}},{allocation:{gpuHours:1000}},now).used,null);
});
test('project totals do not double-count the same Slurm job', () => {
  const shared = {...run,project:'p'};
  const [total] = aggregateProjects([shared,shared],{cost:{kwhPerGpuHourFallback:.31}},7);
  assert.equal(total.gpuHours,2);
  assert.equal(total.partial,true);
});
