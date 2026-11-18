// Network layer for the live view. Uses the read-only SQL endpoint so a poll
// only transfers rows received since the previous poll, never whole histories.
const PAGE = 4000;        // rows per request (server limit is 10 000)
const FULL_ROWS = 20000;  // above this a run's history is first loaded thinned
import { createShowcase } from './showcase.js';

const quote = (value) => `'${String(value).replaceAll("'", "''")}'`;

export function createData({ api, demo = false }) {
  const sql = async (project, query) => (await api.call('query_project', { project, query })).rows || [];
  // The demo is fully simulated in the browser; it never calls a server.
  if (demo) return createShowcase();
  let hasScheduler = false;
  return {
    async projects() {
      const all = await api.getAllProjects(), names = all.filter((name) => !name.startsWith('_'));
      hasScheduler = all.includes('_runs_sched');
      return Promise.all(names.map(async (name) => {
        try { const [row] = await sql(name, 'SELECT MAX(timestamp) AS last_ts, COUNT(DISTINCT run_id) AS runs FROM metrics'); return { name, lastAt: row?.last_ts || null, runs: row?.runs || 0 }; }
        catch { return { name, lastAt: null, runs: 0 }; }
      }));
    },
    runRecords: (project) => api.getRunsForProject(project),
    async configs(project) {
      const configs = await api.getRunConfigs(project);
      // The launch command may carry secrets; never keep it in the page.
      for (const config of Object.values(configs)) if (config && typeof config === 'object') delete config._Command;
      return configs;
    },
    /** Per-run totals over rows with id > cursor, and the run's own reported ending if it arrived. */
    aggregate: (project, cursor = 0) => sql(project, `SELECT run_id, MAX(run_name) AS run_name, MAX(step) AS last_step, COUNT(DISTINCT step) AS steps, MAX(timestamp) AS last_ts, MIN(timestamp) AS first_ts, COUNT(*) AS n, MAX(id) AS last_id, MAX(CASE WHEN instr(metrics, '"_event/outcome"') > 0 AND json_valid(metrics) THEN json_extract(metrics, '$."_event/outcome"') END) AS outcome FROM metrics WHERE id > ${Number(cursor) || 0} GROUP BY run_id`),
    /**
     * Rows of one run after `afterId`. A very long history is thinned on the
     * first load (every k-th row plus the newest 2000); later polls are exact.
     */
    async rows(project, runId, afterId = 0, total = 0) {
      const stride = afterId === 0 && total > FULL_ROWS ? Math.ceil(total / (FULL_ROWS / 2)) : 1;
      const out = [];
      let cursor = Number(afterId) || 0, tail = 0;
      if (stride > 1) { const [row] = await sql(project, `SELECT id FROM metrics WHERE run_id = ${quote(runId)} ORDER BY id DESC LIMIT 1 OFFSET 2000`); tail = row?.id || 0; }
      for (;;) {
        const thin = stride > 1 ? ` AND (id % ${stride} = 0 OR id > ${tail})` : '';
        const page = await sql(project, `SELECT id, step, timestamp, log_id, metrics FROM metrics WHERE run_id = ${quote(runId)} AND id > ${cursor}${thin} ORDER BY id LIMIT ${PAGE}`);
        out.push(...page);
        if (page.length < PAGE) break;
        cursor = page.at(-1).id;
      }
      return { rows: out, stride };
    },
    /**
     * Newest value of one metric for every run that logged it after `cursor`
     * (one row per run). Rows that are not valid JSON (NaN) are skipped.
     */
    primary(project, key, cursor = 0) {
      const path = quote(`$."${key}"`), value = `CASE WHEN json_valid(metrics) THEN json_extract(metrics, ${path}) END`;
      return sql(project, `SELECT run_id, step, id, ${value} AS value FROM metrics WHERE id IN (SELECT MAX(id) FROM metrics WHERE id > ${Number(cursor) || 0} AND ${value} IS NOT NULL GROUP BY run_id)`);
    },
    /**
     * CPU/GPU samples of one run (Trackio's system_metrics table). The first
     * load takes the newest 1000 rows (about 80 minutes); later polls only new ones.
     */
    async system(project, runId, afterId = 0) {
      const rows = afterId ? await sql(project, `SELECT id, timestamp, metrics FROM system_metrics WHERE run_id = ${quote(runId)} AND id > ${Number(afterId) || 0} ORDER BY id LIMIT ${PAGE}`)
        : await sql(project, `SELECT id, timestamp, metrics FROM system_metrics WHERE run_id = ${quote(runId)} ORDER BY id DESC LIMIT 1000`);
      return afterId ? rows : rows.reverse();
    },
    /** Latest scheduler observation rows for one cluster (tiny; newest first). */
    async scheduler(cluster) {
      if (!hasScheduler) return [];
      try { return await sql('_runs_sched', `SELECT timestamp, metrics FROM metrics WHERE run_name = ${quote(cluster)} ORDER BY id DESC LIMIT 4`); }
      catch { return []; }
    },
    async mediaDir() { return (await api.getSettings()).media_dir; },
    /** Largest row id: a saved copy newer than the server (e.g. after a restore) is discarded. */
    async maxId(project) { const [row] = await sql(project, 'SELECT MAX(id) AS m FROM metrics'); return row?.m || 0; },
  };
}
