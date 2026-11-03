import test from 'node:test';
import assert from 'node:assert/strict';
import { sampleBuckets, systemVerdict } from '../runs-ui/js/derive.js';

const now = Date.parse('2026-11-02T16:00:00Z');
const samples = (minutes, util, extra = {}) => Array.from({length:minutes*6+1},(_,i)=>({timestamp:new Date(now-i*10000).toISOString(),'gpu/0/utilization':util,'gpu/0/allocated_memory':2,'cpu/utilization':20,...extra}));

test('verdicts require continuous evidence and never use missing samples as zero', () => {
  assert.equal(systemVerdict([],now).code,'UNKNOWN');
  assert.equal(systemVerdict(samples(10,5),now).code,'IDLE');
  assert.equal(systemVerdict(samples(15,40,{'cpu/utilization':90}),now).code,'INPUT');
  assert.equal(systemVerdict(samples(2,80,{'gpu/0/throttle_thermal':1}),now).code,'HOT');
  assert.equal(systemVerdict(samples(16,80),now).code,'OK');
  assert.equal(systemVerdict(samples(1,80),now).code,'UNKNOWN');
  assert.equal(systemVerdict(samples(16,5).filter((_,i)=>i%8===0),now).code,'UNKNOWN');
});
test('bucket means preserve empty intervals', () => {
  const rows = [{timestamp:new Date(now-10000).toISOString(),v:20},{timestamp:new Date(now-20000).toISOString(),v:40}];
  assert.deepEqual(sampleBuckets(rows,'v',now,2,300000),[null,30]);
});
