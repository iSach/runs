/**
 * Trackio 0.44.0 contract, probed against a disposable local project.
 * All live calls are POST /api/<method> with a JSON object body. The response
 * is {data: result}; HTTP failures and {error: message} must be handled.
 *
 * get_all_projects {} -> [projectName, ...]
 * get_runs_for_project {project} -> [{id, name, created_at}, ...]
 * get_run_configs {project} -> { [runId]: configObject, ... }
 * get_run_summary {project, run?, run_id?} -> {project, run, run_id,
 *   num_logs, metrics: string[], config: object|null, last_step: number|null}
 * get_metrics_for_run {project, run?, run_id?} -> [metricName, ...]
 * get_metric_values {project, run, run_id?, metric_name, max_points?} ->
 *   [{step, timestamp, value}, ...]; max_points is supported by 0.44.0.
 * get_logs {project, run?, run_id?, scalar_only?} ->
 *   [{step, timestamp, [metricName]: value, ...}, ...]; server caps at 3000,
 *   and exposes no page or caller-selected limit for this endpoint.
 * get_alerts {project, run?, run_id?, level?, since?} ->
 *   [{timestamp, run, title, text, level, step}, ...] (or []).
 * get_project_summary {project} -> {project, num_runs, runs, last_activity};
 *   last_activity is the maximum step, not a timestamp.
 * get_system_logs {project, run?, run_id?} -> [{timestamp, 'gpu/0/utilization': n, ...}]
 * get_system_logs_batch {project, runs: [{run,run_id}], max_points?} ->
 *   [{run,run_id,logs:[{timestamp, ...systemMetrics}]}]; server may sample.
 * get_settings {} -> {media_dir: absoluteServerPath, ...}.
 * query_project {project, query} -> {columns: [...], rows: [{...}]}.
 *   Scientific previews query JSON _runs_preview metadata for an exact run ID,
 *   ordered by insertion ID, with LIMIT 200. Images use authenticated GET
 *   /file?path=<media_dir/relative_path>; browser writes remain forbidden.
 *
 * Run IDs matter: names can be duplicated. In live calls pass run_id when
 * available. Configs may include sensitive _Command and other metadata; they
 * are not safe to forward to third parties or include in diagnostic logs.
 */

const allowed = new Set([
  'get_all_projects', 'get_runs_for_project', 'get_run_configs',
  'get_run_summary', 'get_metrics_for_run', 'get_metric_values',
  'get_logs', 'get_logs_batch', 'get_alerts', 'get_project_summary', 'get_system_logs', 'get_system_logs_batch', 'get_system_metrics_for_run', 'get_settings', 'query_project',
]);

export function createApi({ demo = false, fetchImpl = globalThis.fetch, fixtureUrl = './fixtures/demo.json', apiBase = './api/' } = {}) {
  let fixturePromise;
  async function fixture() {
    if (!fixturePromise) {
      fixturePromise = fetchImpl(fixtureUrl).then((response) => {
        if (!response.ok) throw new Error(`Demo fixture request failed (${response.status})`);
        return response.json();
      }).catch((error) => { fixturePromise = undefined; throw error; });
    }
    return fixturePromise;
  }

  async function call(name, params = {}) {
    if (!allowed.has(name)) throw new Error(`Unsupported read endpoint: ${name}`);
    if (demo) return demoCall(await fixture(), name, params);
    const response = await fetchImpl(`${apiBase}${name}`, {
      method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(params),
    });
    if (!response.ok) throw new Error(`${name} request failed (${response.status})`);
    const result = await response.json();
    if (result.error) throw new Error(`${name}: ${result.error}`);
    if (!Object.hasOwn(result, 'data')) throw new Error(`${name}: missing data`);
    return result.data;
  }
  return {
    call,
    getAllProjects: () => call('get_all_projects'),
    getRunsForProject: (project) => call('get_runs_for_project', { project }),
    getRunConfigs: (project) => call('get_run_configs', { project }),
    getRunSummary: (project, run, run_id) => call('get_run_summary', { project, run, run_id }),
    getMetricsForRun: (project, run, run_id) => call('get_metrics_for_run', { project, run, run_id }),
    getMetricValues: (project, run, metric_name, run_id, max_points) =>
      call('get_metric_values', { project, run, metric_name, run_id, max_points }),
    getLogs: (project, run, run_id, scalar_only = false) => call('get_logs', { project, run, run_id, scalar_only }),
    getLogsBatch: (project, runs) => call('get_logs_batch', { project, runs: runs.map((r) => ({ run: r.name, run_id: r.id })), scalar_only: true }),
    getSettings: () => call('get_settings'),
    // Sparse previews can disappear from get_logs' 3000-point sample. Query
    // only their metadata, bounded to the newest 200 events for this exact ID.
    getPreviews: (project, run, run_id) => call('query_project', {project, query:`SELECT log_id, step, timestamp, metrics FROM metrics WHERE run_id = '${String(run_id).replaceAll("'","''")}' AND (json_type(metrics, '$._runs_preview') = 'object' OR json_type(metrics, '$._runs_media') = 'object' OR EXISTS (SELECT 1 FROM json_each(metrics) AS item WHERE CASE WHEN item.type = 'object' THEN json_extract(item.value, '$._type') END IN ('trackio.image','trackio.video'))) ORDER BY id DESC LIMIT 200`, preview_run_id:demo ? run_id : undefined}),
    getAlerts: (project, run, run_id) => call('get_alerts', { project, run, run_id }),
    getProjectSummary: (project) => call('get_project_summary', { project }),
    getSystemLogs: (project, run, run_id) => call('get_system_logs', { project, run, run_id }),
    getSystemLogsBatch: (project, runs, max_points = 720) => call('get_system_logs_batch', {project, runs:runs.map((r) => ({run:r.name,run_id:r.id})), max_points}),
  };
}

function demoCall(data, name, params) {
  const records = data.projects[params.project] || [];
  const record = params.run_id ? records.find((r) => r.id === params.run_id) : records.find((r) => r.name === params.run);
  const logs = record?.logs || [];
  const metricNames = [...new Set(logs.flatMap((row) => Object.keys(row).filter((key) => key !== 'step' && key !== 'timestamp')))];
  const runs = records.map(({ id, name, created_at }) => ({ id, name, created_at }));
  switch (name) {
    case 'get_all_projects': return Object.keys(data.projects);
    case 'get_runs_for_project': return runs;
    case 'get_run_configs': return Object.fromEntries(records.map((r) => [r.id, r.config]));
    case 'get_metrics_for_run': return metricNames;
    case 'get_logs': return params.scalar_only ? logs.map((row) => Object.fromEntries(Object.entries(row).filter(([key,value]) => ['step','timestamp'].includes(key) || Number.isFinite(value)))) : logs;
    case 'get_logs_batch': return params.runs.map((run) => ({ ...run, logs: demoCall(data, 'get_logs', { ...run, project: params.project, scalar_only: true }) }));
    case 'get_settings': return {media_dir:'/demo/media'};
    case 'query_project': return {rows:records.filter((r) => r.id === params.preview_run_id).flatMap((r) => r.logs).filter((row) => row._runs_preview || row._runs_media || Object.values(row).some((v) => ['trackio.image','trackio.video'].includes(v?._type))).map(({step,timestamp,...metrics}) => ({step,timestamp,metrics:JSON.stringify(metrics)})).reverse().slice(0,200)};
    case 'get_alerts': return [];
    case 'get_system_logs': return record?.systemLogs || [];
    case 'get_system_metrics_for_run': return [...new Set((record?.systemLogs || []).flatMap((row) => Object.keys(row).filter((key) => key !== 'timestamp')))];
    case 'get_system_logs_batch': return (params.runs || []).map((item) => {
      const match = item.run_id ? records.find((r) => r.id === item.run_id) : records.find((r) => r.name === item.run);
      const logs = match?.systemLogs || [], max = params.max_points;
      const sampled = max === 1 && logs.length ? logs.slice(-1) : Number.isInteger(max) && max > 1 && logs.length > max ? Array.from({length:max},(_,i) => logs[Math.round(i*(logs.length-1)/(max-1))]) : logs;
      return {run:item.run,run_id:item.run_id,logs:sampled};
    });
    case 'get_metric_values': {
      const points = logs.filter((row) => Object.hasOwn(row, params.metric_name)).map((row) => ({ step: row.step, timestamp: row.timestamp, value: row[params.metric_name] }));
      const max = params.max_points;
      if (!Number.isInteger(max) || max < 1 || points.length <= max) return points;
      if (max === 1) return points.slice(-1);
      // Python's round uses ties-to-even; match Trackio's evenly spaced indices.
      const roundEven = (x) => {
        const floor = Math.floor(x);
        return x - floor === 0.5 ? floor + (floor % 2) : Math.round(x);
      };
      return [...new Set(Array.from({ length: max }, (_, i) => roundEven(i * (points.length - 1) / (max - 1))))].map((i) => points[i]);
    }
    case 'get_run_summary': return { project: params.project, run: record?.name ?? params.run ?? null, run_id: params.run_id ?? null, num_logs: logs.length, metrics: metricNames, config: logs.length ? record.config : null, last_step: logs.length ? logs.at(-1).step : null };
    case 'get_project_summary': {
      const steps = records.flatMap((r) => r.logs.map((row) => row.step).filter(Number.isFinite));
      return { project: params.project, num_runs: runs.length, runs, last_activity: steps.length ? Math.max(...steps) : null };
    }
    default: throw new Error(`Unsupported demo endpoint: ${name}`);
  }
}
