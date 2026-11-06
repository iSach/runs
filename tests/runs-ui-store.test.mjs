import test from 'node:test';
import assert from 'node:assert/strict';
import { Store } from '../runs-ui/js/store.js';

test('duplicate scheduler names use producer time and current Slurm facts replace cached terminal state', async () => {
  const now = Date.now();
  const api = {
    getAllProjects:async () => ['p','_runs_sched'],
    getRunsForProject:async (p) => p === '_runs_sched' ? [{id:'new',name:'alan'},{id:'old',name:'alan'}] : [{id:'r',name:'run'}],
    getRunConfigs:async () => ({r:{runs_slurm:{cluster:'alan',job_id:'7'}}}),
    getSystemLogsBatch:async () => [],
    getLogs:async (project, name, id) => project === '_runs_sched' ? [{'agent/observed_unix':(now-(id === 'old' ? 86400000 : 1000))/1000,'job/7/state':id === 'old' ? 3 : 2}] : [{step:2,loss:1,timestamp:new Date(now).toISOString()}],
  };
  const store = new Store(api);
  store.terminal['["p","r"]'] = 'COMPLETED';
  await store.load();
  assert.equal(store.models()[0].derived.code,'RUN');
  assert.equal(store.data.scheduler.alan.row['job/7/state'],2);
  assert.equal(store.terminal['["p","r"]'],undefined);
});
