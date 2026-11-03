// Deterministic fictional fixture; does not access Trackio or a cluster.
import { writeFile } from 'node:fs/promises';

const snapshot = Date.parse('2026-11-02T16:00:00Z');
const projects = ['fno-navier-stokes', 'mace-qm9', 'era5-downscale'];
const primary = ['val/rel_l2', 'val/force_mae', 'val/crps'];
const clusters = ['della', 'perlmutter', 'narval'];
const states = [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 1, 1, 5, 6, 3, 3];
const data = { generated_at: new Date(snapshot).toISOString(), projects: Object.fromEntries([...projects, '_runs_sched'].map((p) => [p, []])) };
const scheduler = Object.fromEntries(clusters.map((name) => [name, { 'agent/heartbeat': 1, 'agent/version': 1 }]));

for (let i = 0; i < 16; i++) {
  const p = i % projects.length;
  // One lost cluster and one deliberately stale run, plus 2 queued, 2 failed, 2 completed.
  const cluster = i === 9 ? 'narval' : clusters[i % 2];
  const jobId = String(5318800 + i);
  const state = states[i];
  const updated = snapshot - (i === 8 ? 47 : i === 9 ? 210 : state === 3 || state >= 5 ? 60 : 2) * 60000;
  const count = state === 1 ? 0 : 40;
  const logs = Array.from({ length: count }, (_, n) => {
    const step = (n + 1) * 1000;
    const loss = Math.exp(-n / 13) * (0.8 + i * .02) + .025 + i * .001;
    return {
      step, timestamp: new Date(updated - (count - n - 1) * 180000).toISOString(),
      'train/loss': Number(loss.toFixed(6)), 'val/loss': Number((loss * 1.14 + .02).toFixed(6)),
      [primary[p]]: Number((loss * .42).toFixed(6)), lr: Number((.001 * (1 - n / 50)).toFixed(7)),
      grad_norm: Number((.12 + loss * .25).toFixed(5)),
    };
  });
  if (i === 0) {
    // A fictional resumed attempt re-logs the final ten steps. Preserve the
    // older points so ghost rendering and newest-write semantics are testable.
    for (const row of logs) row.timestamp = new Date(Date.parse(row.timestamp) - 33 * 60000).toISOString();
    const firstAt = Date.parse(logs[0].timestamp) - 1000;
    const resumedAt = Date.parse(logs.at(-1).timestamp) + 1000;
    const resumed = logs.slice(-10).map((row,n) => ({...row, timestamp:new Date(resumedAt + (n + 1) * 180000).toISOString(), 'train/loss':Number((row['train/loss'] * .92).toFixed(6)), 'val/loss':Number((row['val/loss'] * .92).toFixed(6))}));
    logs.unshift({step:0,timestamp:new Date(firstAt).toISOString(),'_event/attempt':1,'_attempt/job_id':5318799,'_attempt/resume_step':0});
    logs.push({step:30000,timestamp:new Date(resumedAt).toISOString(),'_event/attempt':1,'_attempt/job_id':5318800,'_attempt/resume_step':30000}, ...resumed);
    for (const step of [10000,20000,30000]) {
      const source = logs.find((row) => row.step === step && Number.isFinite(row['train/loss']));
      logs.push({step,timestamp:new Date(Date.parse(source.timestamp)+1000).toISOString(),'_event/ckpt':1,'_ckpt/bytes':1048576});
    }
    logs.sort((a,b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
  }
  if (i === 3) for (const row of logs) row.step += 30000;
  const config = {
    seed: i + 1, model: ['FNO', 'MACE', 'Downscaler'][p], learning_rate: .001,
    runs_slurm: { cluster, job_id: jobId, node: `node-${String(i + 1).padStart(2, '0')}`, partition: 'gpu', gpus: i === 0 ? '4' : '1' },
    runs_meta: { total_steps: 100000, primary_metric: primary[p], primary_unit: ['%', 'meV/Å', 'K'][p] },
  };
  if (i === 0) Object.assign(config.runs_meta, {ckpt_dir:'/synthetic/checkpoints',ckpt_path_template:'/synthetic/checkpoints/step-{step}.pt',resume_cmd:'train --resume {ckpt} --step {step}'});
  if (i === 3) config.runs_meta.parent = {project:projects[0],run:'training-seed-01',id:'demo-01',step:30000};
  const systemLogs = i < 4 ? Array.from({length:121},(_,n) => {
    const row = {timestamp:new Date(snapshot - 20000 - (120-n)*10000).toISOString(), 'cpu/utilization':i === 2 ? 92 : 38, 'memory/used':12, 'memory/total':64, 'network/recv_mb_per_sec':1.2};
    const gpuCount = i === 0 ? 4 : 1;
    for (let gpu=0;gpu<gpuCount;gpu++) {
      const util = i === 1 ? 5 : i === 2 ? 42 : 78 + gpu;
      Object.assign(row,{[`gpu/${gpu}/utilization`]:util,[`gpu/${gpu}/allocated_memory`]:8,[`gpu/${gpu}/total_memory`]:40,[`gpu/${gpu}/temp`]:i === 3 ? 82 : 65,[`gpu/${gpu}/power`]:160,[`gpu/${gpu}/power_limit`]:250,[`gpu/${gpu}/throttle_thermal`]:i === 3 ? 1 : 0});
    }
    row['gpu/mean_utilization'] = i === 1 ? 5 : i === 2 ? 42 : 79;
    row['gpu/total_power'] = gpuCount * 160;
    return row;
  }) : [];
  data.projects[projects[p]].push({ id: `demo-${String(i + 1).padStart(2, '0')}`, name: `training-seed-${String(i + 1).padStart(2, '0')}`, created_at: new Date(snapshot - 86400000).toISOString(), config, logs, systemLogs });
  scheduler[cluster][`job/${jobId}/state`] = state;
  scheduler[cluster][`job/${jobId}/reason`] = state === 1 ? 2 : 0;
  scheduler[cluster][`job/${jobId}/elapsed_s`] = state === 1 ? 0 : i === 0 ? 2040 : [3,4,5,6,7,8,9].includes(state) ? 3600 : 7200;
  scheduler[cluster][`job/${jobId}/limit_s`] = i === 0 ? 10800 : 86400;
  scheduler[cluster][`job/${jobId}/req_time_s`] = i === 0 ? 10800 : 86400;
  scheduler[cluster][`job/${jobId}/req_gpus`] = i === 0 ? 4 : 1;
  if (state !== 1) scheduler[cluster][`job/${jobId}/alloc_gpus`] = i === 0 ? 4 : 1;
  if (state !== 1) scheduler[cluster][`job/${jobId}/start_ts`] = Math.floor((snapshot - (i === 0 ? 2040000 : 7200000)) / 1000);
  if ([3,4,5,6,7,8,9].includes(state)) scheduler[cluster][`job/${jobId}/end_ts`] = Math.floor((snapshot - 3600000) / 1000);
  scheduler[cluster][`job/${jobId}/exit`] = state === 5 || state === 6 ? 1 : 0;
  if (state === 1) { scheduler[cluster][`job/${jobId}/queued_s`] = 900; scheduler[cluster][`job/${jobId}/est_start_s`] = 9360; scheduler[cluster][`job/${jobId}/queue_pos`] = i - 9; }
}
scheduler.della['job/599999/state'] = 1;
scheduler.della['job/599999/reason'] = 1;
scheduler.della['job/599999/queued_s'] = 3600;
scheduler.della['job/599999/est_start_s'] = 7200;
scheduler.della['job/599999/req_gpus'] = 1;
scheduler.della['job/599999/req_time_s'] = 14400;
scheduler.della['job/5318799/state'] = 5;
scheduler.della['job/5318799/elapsed_s'] = 7200;
scheduler.della['job/5318799/alloc_gpus'] = 4;
scheduler.della['job/5318799/start_ts'] = Math.floor((snapshot - 9240000)/1000);
scheduler.della['job/5318799/end_ts'] = Math.floor((snapshot - 2040000)/1000);
for (const cluster of clusters) {
  const timestamp = new Date(snapshot - (cluster === 'narval' ? 180 : 1) * 60000).toISOString();
  scheduler[cluster]['agent/observed_unix'] = Date.parse(timestamp)/1000;
  scheduler[cluster]['cluster/fairshare'] = .83;
  scheduler[cluster]['cluster/alloc_used_h'] = cluster === 'della' ? 600 : 300;
  scheduler[cluster]['cluster/alloc_total_h'] = 1000;
  scheduler[cluster]['cluster/alloc_reset_ts'] = Math.floor((snapshot + 10*86400000)/1000);
  const prior = new Date(Date.parse(timestamp)-86400000).toISOString();
  data.projects._runs_sched.push({ id: `scheduler-${cluster}`, name: cluster, created_at: prior, config: {}, logs: [{step:0,timestamp:prior,'agent/heartbeat':1,'agent/observed_unix':Date.parse(prior)/1000,'cluster/alloc_used_h':cluster === 'della' ? 400 : 250}, { step: 1, timestamp, ...scheduler[cluster] }] });
}
const output = new URL('../fixtures/demo.json', import.meta.url);
await writeFile(output, `${JSON.stringify(data, null, 2)}\n`);
console.log(`Wrote 16 deterministic synthetic runs to ${output.pathname}`);
