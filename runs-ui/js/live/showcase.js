// Simulated projects for the public demo (`?demo=1`). Nothing here is real.
//
// Histories are deterministic (seeded per run and row), so every visitor sees
// the same curves. Times are anchored to the moment the page loads: "live"
// runs keep logging a row every few seconds while the page is open, and the
// simulated scheduler reports them COMPLETED once they reach their last step.
// The object returned has the same interface as the real data layer.
const S = 1000, MIN = 60 * S, H = 60 * MIN;
const MEDIA = 'fixtures/showcase';

function unit(seed, i) {
  let t = (Math.imul(seed, 0x9E3779B1) ^ Math.imul(i + 1, 0x85EBCA77)) >>> 0;
  t = Math.imul(t ^ (t >>> 15), t | 1);
  t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}
function gauss(seed, i) { return Math.sqrt(-2 * Math.log(Math.max(unit(seed, 2 * i), 1e-12))) * Math.cos(2 * Math.PI * unit(seed, 2 * i + 1)); }
const decay = (frac, from, to, rate) => to + (from - to) * Math.exp(-rate * frac);
const cosine = (frac, peak, warm = .04) => (frac < warm ? peak * frac / warm : peak * (.02 + .98 * .5 * (1 + Math.cos(Math.PI * (frac - warm) / (1 - warm)))));
const round = (value, digits = 5) => Number(value.toPrecision(digits));
const level = (frac, count) => Math.min(count - 1, Math.floor(frac * count));

// ---------- projects ----------
// Each run: when it started (ms before page load), how often it logs, how far it
// goes, and how it ends. `end` is what the scheduler finally reports.
const PROJECTS = [
  {
    name: 'navier-stokes-fno', cluster: 'orion', featured: true, primary: 'val/rel_l2',
    base: { model: 'FNO-2d', dataset: 'synthetic-ns-2d (Re=1000)', resolution: '128x128', modes: 16, optimizer: 'adamw', weight_decay: 1e-4, batch_size: 32, rollout_horizon: 20 },
    runs: [
      { job: 81234, exp: 'fno-width64', started: 70 * MIN, interval: 4 * S, every: 25, total: 60000, end: 'COMPLETED', seed: 1, cfg: { width: 64, learning_rate: 1e-3, seed: 1 }, quality: 1 },
      { job: 81235, exp: 'fno-width128', started: 125 * MIN, interval: 6 * S, every: 25, total: 60000, end: 'COMPLETED', seed: 2, cfg: { width: 128, learning_rate: 1e-3, seed: 1 }, quality: 1.25, gpus: 4 },
      { job: 81240, exp: 'fno-width64-seed2', queued: 9 * MIN, seed: 3, cfg: { width: 64, learning_rate: 1e-3, seed: 2 } },
      { job: 81102, exp: 'fno-width64-lr3e-3', started: 9 * H, interval: 8 * S, every: 25, total: 60000, stopAt: .62, end: 'TIMEOUT', seed: 4, cfg: { width: 64, learning_rate: 3e-3, seed: 1 }, quality: .55, spiky: true },
      { job: 81050, exp: 'fno-baseline', started: 30 * H, interval: 8 * S, every: 25, total: 60000, end: 'COMPLETED', seed: 5, cfg: { width: 32, learning_rate: 1e-3, seed: 1 }, quality: .75 },
    ],
    metrics(run, step, frac, i) {
      const q = run.quality, n = (k) => gauss(run.seed * 31 + k, i);
      const spike = run.spiky && frac > .3 ? Math.max(0, n(9)) ** 3 * .08 * frac : 0;
      const row = {
        'train/loss': round(decay(frac, .9, .012 / q, 5.5 / Math.sqrt(q)) * Math.exp(.12 * n(1)) + spike),
        'train/lr': round(cosine(frac, run.cfg.learning_rate)),
        'train/grad_norm': round(decay(frac, 2.4, .35, 4) * Math.exp(.25 * n(2)) + spike * 20),
        'train/samples_per_sec': round((run.cfg.width === 128 ? 610 : 1180) * (1 + .03 * n(3)), 4),
      };
      if (i % 10 === 9) {
        row['val/loss'] = round(decay(frac, .95, .02 / q, 4.6 / Math.sqrt(q)) * Math.exp(.05 * n(4)) + spike * .6);
        row['val/rel_l2'] = round(decay(frac, .82, .045 / q, 4.2) * Math.exp(.04 * n(5)));
        row['val/rollout_rel_l2'] = round(decay(frac, 1.4, .11 / q, 3.6) * Math.exp(.05 * n(6)));
        const base = decay(frac, .82, .045 / q, 4.2);
        row['rollout/error_by_horizon'] = curve(range(20, (h) => h + 1), range(20, (h) => base * (1 + .16 * h + .012 * h * h) * Math.exp(.03 * gauss(run.seed * 7 + h, i))), { x_label: 'horizon', y_label: 'rel. L2' });
      }
      if (i % 50 === 49) {
        // Predicted energy spectrum: the high-k tail converges to k^-5/3 as training goes on.
        const off = (1 - Math.min(1, frac * q * 1.4)) * .9;
        row['spectra/energy'] = curve(range(64, (k) => k + 1), range(64, (k) => (k + 1) ** (-5 / 3) * Math.exp(-(((k + 1) / 48) ** 2)) * (1 + off * ((k + 1) / 64) ** 1.5 * 6) * Math.exp(.06 * gauss(run.seed * 11 + k, i))), { x_label: 'k', y_label: 'E(k)', x_scale: 'log', y_scale: 'log' });
      }
      if (i === 0) Object.assign(row, { 'system/gpu_mem_gib': run.cfg.width === 128 ? 31.4 : run.cfg.width === 64 ? 17.8 : 9.6, 'data/train_trajectories': 1000, 'data/val_trajectories': 100, 'model/params_millions': run.cfg.width === 128 ? 9.4 : run.cfg.width === 64 ? 2.4 : .6 });
      if (i % 120 === 119) row['fields/vorticity'] = image(`${MEDIA}/fluid/vorticity-${level(frac * Math.min(1, q), 6)}.png`, `Vorticity at t=1.0 s · step ${step}`);
      if (i % 400 === 399) row['rollout/vorticity'] = video(`${MEDIA}/fluid/rollout-${frac * q > .45 ? 1 : 0}.gif`, `20-step autoregressive rollout · step ${step}`);
      return row;
    },
  },
  {
    name: 'diffusion-cifar10', cluster: 'vega', primary: 'eval/fid',
    base: { model: 'DDPM U-Net', dataset: 'CIFAR-10 32x32', diffusion_steps: 1000, schedule: 'cosine', optimizer: 'adam', ema_decay: .9999 },
    runs: [
      { job: 4410, exp: 'ddpm-unet-base', started: 95 * MIN, interval: 5 * S, every: 100, total: 250000, end: 'COMPLETED', seed: 11, cfg: { channels: 128, batch_size: 128, learning_rate: 2e-4, seed: 0 }, quality: 1, gpus: 2 },
      { job: 4411, exp: 'ddpm-unet-base-ema-off', started: 4 * H, interval: 5 * S, every: 100, total: 250000, stopAt: .58, hang: true, end: 'RUNNING', seed: 12, cfg: { channels: 128, batch_size: 128, learning_rate: 2e-4, seed: 0, ema_decay: 0 }, quality: .85, gpus: 2 },
      { job: 4415, exp: 'ddpm-unet-large', started: 7 * H, interval: 9 * S, every: 100, total: 250000, stopAt: .07, end: 'OUT_OF_MEMORY', seed: 13, cfg: { channels: 256, batch_size: 256, learning_rate: 2e-4, seed: 0 }, quality: 1.2, gpus: 4 },
      { job: 4402, exp: 'ddpm-unet-small', started: 28 * H, interval: 4 * S, every: 100, total: 250000, end: 'COMPLETED', seed: 14, cfg: { channels: 64, batch_size: 128, learning_rate: 2e-4, seed: 0 }, quality: .7 },
    ],
    metrics(run, step, frac, i) {
      const q = run.quality, n = (k) => gauss(run.seed * 31 + k, i);
      const row = {
        'train/loss': round(decay(frac, .11, .031 - .004 * q, 9) * Math.exp(.05 * n(1))),
        'train/lr': round(frac < .02 ? run.cfg.learning_rate * frac / .02 : run.cfg.learning_rate),
        'train/grad_norm': round(decay(frac, 1.6, .45, 6) * Math.exp(.18 * n(2))),
        'train/images_per_sec': round(run.cfg.channels * 7.1 * (1 + .02 * n(3)), 4),
      };
      if (i % 25 === 24) {
        row['eval/fid'] = round(decay(frac, 310, 3.2 + 6 / q, 6 * Math.sqrt(q)) * Math.exp(.03 * n(4)), 4);
        row['eval/inception_score'] = round(9.6 - decay(frac, 8.2, (1.6 / q), 5.5) + .04 * n(5), 4);
        const fid = decay(frac, 310, 3.2 + 6 / q, 6 * Math.sqrt(q)), stepsList = [10, 20, 50, 100, 250, 500, 1000];
        row['eval/fid_by_sampling_steps'] = curve(stepsList, stepsList.map((t, j) => fid * (1 + 2.4 * Math.exp(-t / 60)) * Math.exp(.02 * gauss(run.seed * 13 + j, i))), { x_label: 'sampling steps', y_label: 'FID', x_scale: 'log' });
      }
      if (i === 0) Object.assign(row, { 'model/params_millions': run.cfg.channels === 256 ? 142 : run.cfg.channels === 128 ? 35.7 : 9.1 });
      if (i % 100 === 99) row['samples/grid'] = image(`${MEDIA}/diffusion/samples-${level(frac * Math.min(1, q), 6)}.png`, `16 samples, 1000 sampling steps · step ${step}`);
      return row;
    },
  },
  {
    name: 'ppo-cartpole', cluster: 'lyra', primary: 'episode/return',
    base: { algorithm: 'PPO', env: 'CartPole-v1', num_envs: 16, gamma: .99, clip_range: .2, epochs: 4 },
    runs: [
      { job: 993, exp: 'ppo-baseline', started: 18 * MIN, interval: 8 * S, every: 2048, total: 1_000_000, end: 'COMPLETED', seed: 21, cfg: { gae_lambda: .95, learning_rate: 3e-4, minibatch: 256, seed: 0 }, quality: 1 },
      { job: 990, exp: 'ppo-no-gae', started: 6 * H, interval: 3 * S, every: 2048, total: 1_000_000, end: 'COMPLETED', seed: 22, cfg: { gae_lambda: 1, learning_rate: 3e-4, minibatch: 256, seed: 0 }, quality: .55 },
      { job: 940, exp: 'ppo-first-try', started: 10 * 24 * H, interval: 3 * S, every: 2048, total: 1_000_000, end: 'COMPLETED', seed: 24, cfg: { gae_lambda: .95, learning_rate: 1e-3, minibatch: 256, seed: 0 }, quality: .4 },
      { job: 991, exp: 'ppo-large-batch', started: 5 * H, interval: 3 * S, every: 2048, total: 1_000_000, end: 'COMPLETED', seed: 23, cfg: { gae_lambda: .95, learning_rate: 3e-4, minibatch: 1024, seed: 0 }, quality: .8 },
    ],
    metrics(run, step, frac, i) {
      const q = run.quality, n = (k) => gauss(run.seed * 31 + k, i);
      const learned = 1 / (1 + Math.exp(-(frac * 10 * q - 3.2)));
      const ret = Math.max(9, Math.min(500, 9 + 491 * learned * (q < 1 ? .55 + .4 * q : 1) + 30 * n(1) * (1 - learned * .7)));
      const row = {
        'episode/return': round(ret, 4),
        'episode/length': round(Math.round(ret), 4),
        'policy/entropy': round(decay(frac, .69, .12 + .1 * (1 - q), 4) + .01 * n(2), 4),
        'policy/approx_kl': round(Math.abs(.012 * Math.exp(.6 * n(3))), 3),
        'policy/clip_fraction': round(Math.max(0, .08 + .03 * n(4)) * decay(frac, 1.4, .6, 3), 3),
        'value/loss': round(decay(frac, 40, 3, 3) * (1 + .6 * Math.sin(frac * 18)) * Math.exp(.3 * n(5)), 4),
        'train/lr': round(run.cfg.learning_rate * (1 - frac)),
      };
      if (i % 60 === 59) {
        const length = Math.max(20, Math.round(ret));
        row['eval/value_over_episode'] = curve(range(length), range(length, (t) => (1 - .99 ** (length - t)) / .01 * (.6 + .4 * learned) + 3 * gauss(run.seed * 17 + t, i) * (1 - learned * .6)), { x_label: 'timestep', y_label: 'V(s)' });
      }
      if (i % 60 === 59) row['eval/rollout'] = video(`${MEDIA}/rl/cartpole-${learned * q > .8 ? 2 : learned > .35 ? 1 : 0}.gif`, `Greedy policy, one episode · step ${step}`);
      return row;
    },
  },
];
const image = (file_path, caption) => ({ _type: 'trackio.image', file_path, caption });
// A logged 1-D curve, as TrainingRun.curve() sends it.
const curve = (x, y, extra = {}) => ({ _type: 'runs.curve', v: 1, x, y: y.map((v) => (Number.isFinite(v) ? round(v, 5) : null)), ...extra });
const range = (n, f = (i) => i) => Array.from({ length: n }, (_, i) => f(i));
const video = (file_path, caption) => ({ _type: 'trackio.video', file_path, caption });
const SCHED = { PENDING: 1, RUNNING: 2, COMPLETED: 3, TIMEOUT: 5, OUT_OF_MEMORY: 6 };

// ---------- system samples ----------
// What each run's hardware looks like: GPUs per node, memory per GPU (GiB),
// typical utilisation, CPU load. A hung run keeps sampling at ~0 % with its
// memory still allocated; an OOM run's memory climbs to the limit.
const NODE = { orion: { gpuTotal: 79.6, limit: 700, ram: 503 }, vega: { gpuTotal: 39.4, limit: 400, ram: 251 }, lyra: { gpuTotal: 22.5, limit: 72, ram: 125 } };
const HW = {
  'fno-width64': { util: 93, mem: 17.8, cpu: 22, ramUsed: 38 },
  'fno-width128': { util: 89, mem: 31.4, cpu: 41, ramUsed: 96 },
  'fno-width64-lr3e-3': { util: 92, mem: 17.9, cpu: 23, ramUsed: 38 },
  'fno-baseline': { util: 78, mem: 9.6, cpu: 19, ramUsed: 31 },
  'ddpm-unet-base': { util: 97, mem: 30.5, cpu: 34, ramUsed: 71 },
  'ddpm-unet-base-ema-off': { util: 97, mem: 30.2, cpu: 34, ramUsed: 70 },
  'ddpm-unet-large': { util: 98, mem: 36, cpu: 38, ramUsed: 120, oom: true },
  'ddpm-unet-small': { util: 95, mem: 11.8, cpu: 27, ramUsed: 44 },
  'ppo-baseline': { util: 23, mem: 3.1, cpu: 87, ramUsed: 18 },
  'ppo-no-gae': { util: 24, mem: 3.1, cpu: 86, ramUsed: 18 },
  'ppo-first-try': { util: 22, mem: 3.1, cpu: 88, ramUsed: 18 },
  'ppo-large-batch': { util: 41, mem: 4.6, cpu: 79, ramUsed: 21 },
};
const SAMPLE = 10 * S;

export function createShowcase({ clock = () => Date.now() } = {}) {
  const t0 = clock();
  const iso = (ms) => new Date(ms).toISOString();
  const projects = new Map(PROJECTS.map((project) => [project.name, {
    ...project,
    runs: project.runs.map((spec, index) => {
      const id = `${project.name}-${spec.job}`, name = `${project.cluster}-${spec.job}-${spec.exp}`;
      const start = spec.started ? t0 - spec.started : null;
      const planned = spec.started ? Math.floor(spec.total * (spec.stopAt ?? 1) / spec.every) : 0;
      const config = { ...project.base, ...spec.cfg, runs_slurm: { cluster: project.cluster, job_id: String(spec.job), partition: 'gpu', node: `${project.cluster}-g${String(10 + index * 7).padStart(3, '0')}`, gpus: spec.gpus || 1 }, runs_meta: { total_steps: spec.total || 0, primary_metric: project.primary } };
      return { ...spec, index, id, name, start, planned, config, created_at: iso(start ?? t0 - spec.queued) };
    }),
  }]));

  // Row i of a run is received at start + i*interval; ids grow with time
  // across a project, like the server's autoincrement.
  const timeOf = (run, i) => run.start + i * run.interval;
  const idOf = (run, i) => timeOf(run, i) * 8 + run.index;
  const visible = (run, now) => (run.start === null ? 0 : Math.max(0, Math.min(run.planned, Math.floor((now - run.start) / run.interval) + 1)));
  const firstAfter = (run, cursor) => Math.max(0, Math.floor(((cursor - run.index) / 8 - run.start) / run.interval) - 1);
  function rowsOf(project, run, cursor, now) {
    const rows = [];
    for (let i = run.start === null ? 0 : firstAfter(run, cursor), end = visible(run, now); i < end; i++) {
      if (idOf(run, i) <= cursor) continue;
      const step = (i + 1) * run.every;
      rows.push({ id: idOf(run, i), step, timestamp: iso(timeOf(run, i)), log_id: `${run.id}-${i}`, metrics: project.metrics(run, step, step / run.total, i) });
    }
    return rows;
  }
  // Two rows per sample, as Trackio's GPU and CPU monitors write separately.
  const lastRowAt = (run) => timeOf(run, run.planned - 1);
  const samplesBy = (run, now) => (run.start === null ? 0 : Math.max(0, Math.floor((Math.min(now, run.hang ? now : lastRowAt(run) + 5 * S) - run.start) / SAMPLE) + 1));
  function systemRows(project, run, k) {
    const hw = HW[run.exp], node = NODE[project.cluster], t = run.start + k * SAMPLE, rows = [];
    const n = (salt) => gauss(run.seed * 97 + salt, k);
    const hung = run.hang && t > lastRowAt(run) + 30 * S, frac = Math.min(1, (t - run.start) / (lastRowAt(run) - run.start || 1));
    const gpu = {};
    let sum = 0;
    for (let g = 0; g < (run.gpus || 1); g++) {
      const util = hung ? Math.max(0, 1 + n(g * 7)) : Math.max(0, Math.min(100, hw.util + 3 * n(g * 7) - (unit(run.seed + g, k) < .04 ? 35 : 0)));
      const mem = hw.oom ? Math.min(node.gpuTotal - .05, hw.mem + (node.gpuTotal - hw.mem) * frac ** 3) : hw.mem + .15 * Math.abs(n(g * 7 + 1));
      sum += util;
      Object.assign(gpu, {
        [`gpu/${g}/utilization`]: Math.round(util), [`gpu/${g}/allocated_memory`]: round(mem, 4), [`gpu/${g}/total_memory`]: node.gpuTotal,
        [`gpu/${g}/temp`]: Math.round(34 + .38 * util + 1.5 * n(g * 7 + 2) + g), [`gpu/${g}/power`]: Math.round(node.limit * (.12 + .78 * util / 100) * (1 + .03 * n(g * 7 + 3))),
        [`gpu/${g}/power_limit`]: node.limit, [`gpu/${g}/throttle_thermal`]: 0,
      });
    }
    gpu['gpu/mean_utilization'] = round(sum / (run.gpus || 1), 4);
    const cpu = hung ? 3 + Math.abs(n(90)) : hw.cpu + 4 * n(90), used = hw.ramUsed + 1.5 * Math.abs(n(91));
    rows.push({ id: t * 8 + run.index, timestamp: iso(t), metrics: gpu });
    rows.push({ id: (t + S) * 8 + run.index, timestamp: iso(t + S), metrics: { 'cpu/utilization': round(Math.max(0, Math.min(100, cpu)), 3), 'memory/used': round(used, 4), 'memory/total': node.ram, 'memory/percent': round(100 * used / node.ram, 3) } });
    return rows;
  }
  function schedulerState(run, now) {
    if (run.start === null) return 'PENDING';
    if (run.hang) return 'RUNNING';
    return visible(run, now) < run.planned ? 'RUNNING' : run.end;
  }

  return {
    demo: true,
    async projects() {
      const now = clock();
      return [...projects.values()].map((project) => {
        const last = Math.max(...project.runs.filter((run) => run.start !== null).map((run) => timeOf(run, visible(run, now) - 1)));
        // The featured project opens first.
        return { name: project.name, runs: project.runs.length, lastAt: iso(project.featured ? now : last) };
      });
    },
    async runRecords(name) { return (projects.get(name)?.runs || []).map(({ id, name: runName, created_at }) => ({ id, name: runName, created_at })); },
    async configs(name) { return Object.fromEntries((projects.get(name)?.runs || []).map((run) => [run.id, structuredClone(run.config)])); },
    async aggregate(name, cursor = 0) {
      const now = clock(), out = [];
      for (const run of projects.get(name)?.runs || []) {
        const end = visible(run, now);
        if (!end) continue;
        let first = run.start === null ? 0 : firstAfter(run, cursor);
        while (first < end && idOf(run, first) <= cursor) first++;
        if (first >= end) continue;
        out.push({ run_id: run.id, run_name: run.name, n: end - first, last_id: idOf(run, end - 1), last_step: end * run.every, steps: end - first, last_ts: iso(timeOf(run, end - 1)), first_ts: iso(timeOf(run, first)) });
      }
      return out;
    },
    async rows(name, runId, afterId = 0) {
      const project = projects.get(name), run = project?.runs.find((item) => item.id === runId);
      return { rows: run ? rowsOf(project, run, afterId, clock()) : [], stride: 1 };
    },
    async system(name, runId, afterId = 0) {
      const project = projects.get(name), run = project?.runs.find((item) => item.id === runId);
      if (!run || !HW[run.exp]) return [];
      const count = samplesBy(run, clock());
      // First load: the newest 500 samples. Later: samples whose rows are newer than afterId.
      const from = afterId ? Math.max(0, Math.floor(((afterId - run.index) / 8 - run.start) / SAMPLE) - 1) : Math.max(0, count - 500);
      const rows = [];
      for (let k = from; k < count; k++) for (const row of systemRows(project, run, k)) if (row.id > afterId) rows.push(row);
      return rows;
    },
    async primary(name, key, cursor = 0) {
      const project = projects.get(name), now = clock(), out = [];
      for (const run of project?.runs || []) {
        if (run.config.runs_meta.primary_metric !== key) continue;
        for (let i = visible(run, now) - 1, stop = Math.max(0, i - 200); i >= stop; i--) {
          if (idOf(run, i) <= cursor) break;
          const step = (i + 1) * run.every, value = project.metrics(run, step, step / run.total, i)[key];
          if (typeof value === 'number') { out.push({ run_id: run.id, step, id: idOf(run, i), value }); break; }
        }
      }
      return out;
    },
    async scheduler(cluster) {
      const now = clock(), project = [...projects.values()].find((item) => item.cluster === cluster);
      if (!project) return [];
      const metrics = { 'agent/observed_unix': (now - 20 * S) / 1000 };
      for (const run of project.runs) metrics[`job/${run.job}/state`] = SCHED[schedulerState(run, now)];
      return [{ timestamp: iso(now - 20 * S), metrics }];
    },
    async mediaDir() { return ''; },
  };
}
