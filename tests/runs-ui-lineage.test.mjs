import test from 'node:test';
import assert from 'node:assert/strict';
import { checkpoints, lineageOf, parentOf, resumeCommand } from '../runs-ui/js/lineage.js';

test('checkpoint cadence ignores rollback and requires real checkpoint evidence', () => {
  const rows = [10,20,30].map((step,i)=>({step,timestamp:`2026-01-01T00:00:0${i}Z`,'_event/ckpt':1}));
  assert.equal(checkpoints(rows,65).cadence,10);
  assert.equal(checkpoints(rows,65).old,true);
  assert.equal(checkpoints([],65).last,null);
});
test('fork parent must be unambiguous and lineage is capped at four', () => {
  const parent = {project:'p',name:'root',id:'1',key:'a',config:{}};
  const child = (i) => ({project:'p',name:`child${i}`,id:String(i+1),key:String(i),config:{runs_meta:{parent:{project:'p',run:'root',step:10}}}});
  const runs = [parent,...Array.from({length:5},(_,i)=>child(i))];
  assert.equal(parentOf(runs[1],runs),parent);
  assert.equal(lineageOf(runs[1],runs).length,4);
  assert.equal(parentOf(runs[1],[...runs,{...parent,id:'different',key:'duplicate'}]),null);
});
test('resume command requires an explicit checkpoint path template', () => {
  const run = {logs:[{step:10,timestamp:'2026-01-01T00:00:00Z','_event/ckpt':1}],config:{runs_meta:{resume_cmd:'train --from {ckpt} --step {step}'}}};
  assert.equal(resumeCommand(run),null);
  run.config.runs_meta.ckpt_path_template = '/tmp/step-{step}.pt';
  assert.equal(resumeCommand(run),'train --from /tmp/step-10.pt --step 10');
});
