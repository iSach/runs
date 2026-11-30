import { preferenceStore } from './preferences.js';
import { deriveRun, reconcileLogs, systemVerdict, timestamp } from './derive.js';

const SNAPSHOT_KEY = 'runs.snapshot';
const TERMINAL_KEY = 'runs.terminal';
function read(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } }
function write(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode or quota */ } }
export const keyFor = (project, id) => JSON.stringify([project, id]);

async function batchRuns(records, size, read) {
  const result = [];
  for (let start = 0; start < records.length; start += size) {
    result.push(...await read(records.slice(start, start + size)));
  }
  return result;
}

export class Store {
  constructor(api, { demo = false, config = {} } = {}) {
    this.preferences = preferenceStore({demo});
    this.api = api; this.demo = demo; this.config = config; this.listeners = new Set();
    this.data = null; this.offline = false; this.loading = true; this.terminal = demo ? {} : read(TERMINAL_KEY, {});
    this.timer = null; this.pending = null;
  }
  subscribe(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  notify() { for (const fn of this.listeners) fn(); }
  async refresh() {
    if (this.pending) return this.pending;
    this.pending = this.load().finally(() => { this.pending = null; });
    return this.pending;
  }
  async load() {
    try {
      const all = await this.api.getAllProjects();
      const projects = all.filter((p) => !p.startsWith('_'));
      const schedRecords = all.includes('_runs_sched') ? await this.api.getRunsForProject('_runs_sched') : [];
      const scheduler = {};
      const observedNow = this.demo ? Date.parse('2026-11-02T16:00:00Z') : Date.now();
      await Promise.all(schedRecords.map(async (record) => {
        const logs = await this.api.getLogs('_runs_sched', record.name, record.id);
        // Buffered uploads can arrive out of order. Prefer the agent's own
        // observation time, never the time at which Trackio received a row.
        const latest = logs.reduce((best, row) => {
          const observed = Number(row['agent/observed_unix']) || (this.demo ? Date.parse(row.timestamp) / 1000 : 0);
          if (!Number.isFinite(observed) || observed <= 0 || observed*1000 > observedNow+60000) return best;
          const previous = best ? Number(best['agent/observed_unix']) || (this.demo ? Date.parse(best.timestamp) / 1000 : 0) : -1;
          return observed > previous ? row : best;
        }, null);
        if (!latest) return;
        const observedAt = latest['agent/observed_unix'] ? latest['agent/observed_unix'] * 1000 : (this.demo ? latest.timestamp : null);
        // Native/manual collectors can leave several records with the same
        // cluster name. Network completion order must not choose the winner.
        const existing = scheduler[record.name];
        if (!existing || timestamp(observedAt) > timestamp(existing.observedAt)) scheduler[record.name] = { row: latest, logs, observedAt, error: latest['agent/error'] === 1 };
      }));
      const runsByProject = await Promise.all(projects.map(async (project) => {
        const [records, configs] = await Promise.all([this.api.getRunsForProject(project), this.api.getRunConfigs(project)]);
        const [systems, logs] = await Promise.all([
          batchRuns(records, 64, (chunk) => this.api.getSystemLogsBatch(project, chunk, 720)).catch(() => null),
          batchRuns(records, 8, async (chunk) => {
            if (this.api.getLogsBatch) {
              const rows = await this.api.getLogsBatch(project, chunk).catch(() => null);
              if (rows?.length === chunk.length) return rows;
            }
            return Promise.all(chunk.map(async (record) => ({ run_id: record.id,
              logs: await this.api.getLogs(project, record.name, record.id, true) })));
          }),
        ]);
        const systemError = !systems;
        const systemById = new Map((systems || []).map((item) => [item.run_id,item.logs]));
        const logsById = new Map(logs.map((item) => [item.run_id, item.logs]));
        return records.map((record) => {
          const config = { ...(configs[record.id] ?? {}) };
          // Trackio includes the launch command in configs, which may contain
          // secrets; do not retain it in the browser's offline snapshot.
          delete config._Command;
          return { project, ...record, config, logs: logsById.get(record.id) || [], systemLogs:systemById.get(record.id) || [], systemError };
        });
      }));
      const snapshotAt = this.demo ? Date.parse('2026-11-02T16:00:00Z') : Date.now();
      this.data = { projects, scheduler, runs: runsByProject.flat(), snapshotAt };
      this.offline = false;
      // Keep a bounded recent subset for the browser's offline cache. Charts
      // label this as cached data when a full history cannot be fetched.
      if (!this.demo) write(SNAPSHOT_KEY, { ...this.data, scheduler:Object.fromEntries(Object.entries(this.data.scheduler).map(([key,value]) => [key,{...value,logs:value.logs.slice(-20)}])), runs: this.data.runs.map((run) => ({ ...run, logs: run.logs.slice(-20), systemLogs:run.systemLogs.slice(-20) })) });
    } catch (error) {
      this.error = error.message;
      this.data = this.data || (!this.demo && read(SNAPSHOT_KEY, null));
      this.offline = true;
    }
    this.loading = false; this.notify();
  }
  models() {
    if (!this.data) return [];
    const now = this.offline || this.demo ? this.data.snapshotAt : Date.now();
    let terminalChanged = false;
    const runs = this.data.runs.map((r) => {
      const slurm = r.config?.runs_slurm || r.config?._slurm || {};
      const cluster = slurm.cluster || r.config?.cluster || null;
      const jobId = slurm.job_id || r.config?.slurm_job_id || null;
      const sched = this.data.scheduler[cluster];
      const state = sched?.row?.[`job/${jobId}/state`];
      const id = keyFor(r.project, r.id);
      const derived = deriveRun({ jobId, logs: r.logs, now, thresholds: this.config.thresholds,
        scheduler: sched ? { observedAt: sched.observedAt, state, stateObservedAt:sched.row?.[`job/${jobId}/observed_unix`]*1000, error: sched.error } : null,
        previousTerminal: this.terminal[id] });
      if (derived.terminal && this.terminal[id] !== derived.terminal) { this.terminal[id] = derived.terminal; terminalChanged = true; }
      else if (!derived.terminal && derived.schedulerFresh && derived.schedulerState && this.terminal[id]) { delete this.terminal[id]; terminalChanged = true; }
      return { ...r, cluster, jobId, derived, system:systemVerdict(r.systemLogs,now,this.config.system,r.logs), history:reconcileLogs(r.logs), schedulerRows:sched?.row || {}, monitoringConfig:this.config, projectSettings:this.preferences.project(r.project,this.config.projects?.[r.project]), now, key: id };
    });
    if (terminalChanged && !this.demo) write(TERMINAL_KEY, this.terminal);
    return runs;
  }
  start() {
    let last = Date.now();
    const tick = () => {
      const seconds = location.hash.startsWith('#/run/') || location.hash.startsWith('#/compare') ? (this.config.pollSeconds?.run ?? 15) : (this.config.pollSeconds?.overview ?? 30);
      if (!document.hidden && Date.now() - last >= seconds * 1000) { last = Date.now(); this.refresh(); }
    };
    this.visibilityHandler = () => { if (!document.hidden) this.refresh(); };
    document.addEventListener('visibilitychange', this.visibilityHandler);
    this.timer = setInterval(tick, 5000);
    this.refresh();
  }
  stop() { clearInterval(this.timer); document.removeEventListener('visibilitychange', this.visibilityHandler); }
}
