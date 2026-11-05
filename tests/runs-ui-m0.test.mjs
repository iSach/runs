import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createApi } from '../runs-ui/js/api.js';

const fixture = JSON.parse(await readFile(new URL('../runs-ui/fixtures/demo.json', import.meta.url)));
const fakeFixture = async () => ({ ok: true, json: async () => fixture });

test('demo exposes sixteen runs and representative scheduler states', async () => {
  const api = createApi({ demo: true, fetchImpl: fakeFixture });
  const projects = (await api.getAllProjects()).filter((name) => !name.startsWith('_'));
  const lists = await Promise.all(projects.map((name) => api.getRunsForProject(name)));
  assert.equal(lists.flat().length, 16);
  const sched = await api.getLogs('_runs_sched', 'della');
  assert.equal(sched[0]['agent/heartbeat'], 1);
  assert.ok(sched.some((row) => Object.keys(row).some((key) => key.startsWith('job/'))));
  assert.deepEqual(await api.getAlerts(projects[0]), []);
});

test('demo metadata, metrics and run summary agree', async () => {
  const api = createApi({ demo: true, fetchImpl: fakeFixture });
  const [run] = await api.getRunsForProject('fno-navier-stokes');
  const configs = await api.getRunConfigs('fno-navier-stokes');
  const summary = await api.getRunSummary('fno-navier-stokes', run.name, run.id);
  const values = await api.getMetricValues('fno-navier-stokes', run.name, 'train/loss', run.id);
  const limited = await api.getMetricValues('fno-navier-stokes', run.name, 'train/loss', run.id, 2);
  assert.equal(summary.config.runs_slurm.job_id, configs[run.id].runs_slurm.job_id);
  assert.equal(summary.last_step, values.at(-1).step);
  assert.deepEqual(limited, [values[0], values.at(-1)]);
  assert.ok((await api.getMetricsForRun('fno-navier-stokes', run.name, run.id)).includes('train/loss'));
});

test('live client posts the Trackio request shape and surfaces errors', async () => {
  let request;
  const api = createApi({ fetchImpl: async (...args) => { request = args; return { ok: true, json: async () => ({ data: ['p'] }) }; } });
  assert.deepEqual(await api.getAllProjects(), ['p']);
  assert.equal(request[0], './api/get_all_projects');
  assert.equal(request[1].method, 'POST');
  assert.deepEqual(JSON.parse(request[1].body), {});
  const preview = createApi({ apiBase:'/api/', fetchImpl: async (...args) => { request = args; return {ok:true,json:async () => ({data:[]})}; } });
  await preview.getAllProjects();
  assert.equal(request[0], '/api/get_all_projects');
  const broken = createApi({ fetchImpl: async () => ({ ok: true, json: async () => ({ error: 'broken' }) }) });
  await assert.rejects(broken.getAllProjects(), /broken/);
  await assert.rejects(api.call('bulk_log', {}), /Unsupported/);
});
