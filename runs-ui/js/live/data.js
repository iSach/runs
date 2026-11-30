// Network layer for the live view. Uses the read-only SQL endpoint so a poll
// only transfers rows received since the previous poll, never whole histories.
const PAGE = 4000;        // rows per request (server limit is 10 000)
const FULL_ROWS = 20000;  // above this a run's history is first loaded thinned
import { createShowcase } from './showcase.js';

const quote = (value) => `'${String(value).replaceAll("'", "''")}'`;

export function createData({ api, demo = false, runsBase = '/api/runs/v1/', fetchImpl = globalThis.fetch }) {
  const sql = async (project, query) => (await api.call('query_project', { project, query })).rows || [];
  // The demo is fully simulated in the browser; it never calls a server.
  if (demo) return createShowcase();
  let hasScheduler = false, available;
  async function native(path, params, signal) {
    if (available === false) return null;
    const response = await fetchImpl(runsBase + path + '?' + new URLSearchParams(params), { signal, credentials: 'same-origin' });
    const isJson = response.headers.get('content-type')?.includes('application/json');
    if (path === 'project' && response.status === 404 && isJson && available === true) return { missing: true };
    if (response.status === 405 || (response.status === 404 && available !== true) || (response.ok && !isJson)) {
      available = false;
      return null;
    }
    if (response.status === 409) return null; // Older Trackio project schema.
    if (!response.ok) throw new Error(`Runs ${path} request failed (${response.status})`);
    available = true;
    return response.json();
  }
  return {
    async projects() {
      const result = await native('projects', {});
      if (result) {
        hasScheduler = result.hasScheduler;
        return result.projects;
      }
      const all = await api.getAllProjects(), names = all.filter((name) => !name.startsWith('_'));
      hasScheduler = all.includes('_runs_sched');
      return Promise.all(names.map(async (name) => {
        try { const [row] = await sql(name, 'SELECT MAX(timestamp) AS last_ts, COUNT(DISTINCT run_id) AS runs FROM metrics'); return { name, lastAt: row?.last_ts || null, runs: row?.runs || 0 }; }
        catch { return { name, lastAt: null, runs: 0 }; }
      }));
    },
    async poll(project, generation, revision, signal) {
      const first = await native('project', { project, generation, since: revision }, signal);
      if (!first || first.missing) return first;
      let next = first.next;
      while (next) {
        const page = await native('project', { project, generation: first.generation, since: first.reset ? 0 : revision,
          upto: first.revision, after_revision: next[0], after_run: next[1] }, signal);
        if (!page || page.missing) return page;
        if (page.reset) return this.poll(project, '', 0, signal);
        first.runs.push(...page.runs);
        first.removed.push(...page.removed);
        next = page.next;
      }
      return first;
    },
    runRecords: (project) => api.getRunsForProject(project),
    async configs(project) {
      const configs = await api.getRunConfigs(project);
      // The launch command may carry secrets; never keep it in the page.
      for (const config of Object.values(configs)) if (config && typeof config === 'object') delete config._Command;
      return configs;
    },
    /** Per-run totals over rows with id > cursor, and the run's own reported ending if it arrived. */
    async aggregate(project, cursor = 0) {
      const rows = [];
      const [bound] = await sql(project, 'SELECT MAX(id) AS id FROM metrics');
      if (!(bound?.id > cursor)) return rows;
      const range = `id > ${Number(cursor) || 0} AND id <= ${Number(bound.id)}`;
      const scan = cursor ? 'NOT INDEXED' : '';
      let after = '';
      for (;;) {
        const page = await sql(project, `SELECT run_id, MAX(run_name) AS run_name, MAX(step) AS last_step, COUNT(DISTINCT step) AS steps, MAX(timestamp) AS last_ts, MIN(timestamp) AS first_ts, COUNT(*) AS n, MAX(id) AS last_id, MAX(CASE WHEN instr(metrics, '"_event/outcome"') > 0 AND json_valid(metrics) THEN json_extract(metrics, '$."_event/outcome"') END) AS outcome, MAX(CASE WHEN instr(metrics, '"monitor/produced_unix"') > 0 AND json_valid(metrics) THEN json_extract(metrics, '$."monitor/produced_unix"') END) AS last_produced, MIN(CASE WHEN instr(metrics, '"monitor/produced_unix"') > 0 AND json_valid(metrics) THEN json_extract(metrics, '$."monitor/produced_unix"') END) AS first_produced FROM metrics ${scan} WHERE ${range}${after} GROUP BY run_id ORDER BY run_id LIMIT ${PAGE}`);
        rows.push(...page);
        if (page.length < PAGE) return rows;
        after = ` AND run_id > ${quote(page.at(-1).run_id)}`;
      }
    },
    /**
     * Rows of one run after `afterId`. A very long history is thinned on the
     * first load (every k-th row plus the newest 2000); later polls are exact.
     */
    async rows(project, runId, afterId = 0, total = 0, signal) {
      const params = { project, run: runId };
      if (afterId) params.after = afterId;
      const first = await native('history', params, signal);
      if (first) {
        const { cursor, more } = first;
        // After a long disconnect, refreshing the overview is cheaper than
        // accumulating every raw point that arrived while away.
        if (more) {
          const overview = await native('history', { project, run: runId }, signal);
          return { rows: overview.rows, cursor: overview.cursor, sampled: overview.sampled, replace: true };
        }
        return { rows: first.rows, stride: first.sampled ? 2 : 1, sampled: first.sampled, cursor };
      }
      const stride = afterId === 0 && total > FULL_ROWS ? Math.ceil(total / (FULL_ROWS / 2)) : 1;
      const out = [];
      let cursor = Number(afterId) || 0, numbered = '', thin = '';
      if (stride > 1) {
        // Rank within this run. Database IDs can follow a predictable pattern
        // when several jobs write in rotation.
        numbered = `WITH ranked AS (SELECT id, ROW_NUMBER() OVER (ORDER BY id DESC) AS position FROM metrics WHERE run_id = ${quote(runId)})`;
        thin = ` AND (id IN (SELECT id FROM ranked WHERE position <= 2000 OR position % ${stride} = 0) OR instr(metrics, '"_type"') > 0 OR instr(metrics, '"_runs_preview"') > 0 OR instr(metrics, '"_runs_media"') > 0)`;
      }
      for (;;) {
        const page = await sql(project, `${numbered} SELECT id, step, timestamp, log_id, metrics FROM metrics WHERE run_id = ${quote(runId)} AND id > ${cursor}${thin} ORDER BY id LIMIT ${PAGE}`);
        out.push(...page);
        if (page.length < PAGE) break;
        cursor = page.at(-1).id;
      }
      return { rows: out, stride };
    },
    exact(project, run, metric, range, signal) {
      return native('history', { project, run, metric, lower: Math.ceil(range[0]), upper: Math.floor(range[1]) }, signal);
    },
    exportUrl(project, run, metric, range) {
      const bounds = range ? { lower: Math.ceil(range[0]), upper: Math.floor(range[1]) } : {};
      return runsBase + 'export?' + new URLSearchParams({ project, run, metric, ...bounds });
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
