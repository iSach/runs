export function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]); }
export function metricRows(run, name) { return run.logs.filter((row) => Number.isFinite(row[name])).map((row) => ({ step: row.step, value: row[name], timestamp: row.timestamp })); }
export function selectedMetric(run, choice = 'val') {
  const meta = run.config?.runs_meta || run.config?._runs;
  const candidates = choice === 'train' ? ['train/loss', 'loss'] : choice === 'primary' ? [meta?.primary_metric, 'val/loss', 'loss'] : ['val/loss', 'eval/loss', 'loss'];
  return candidates.find((key) => key && run.logs.some((row) => Number.isFinite(row[key]))) || candidates.find(Boolean);
}
export function sparkline(rows, state) {
  const points = rows.slice(Math.floor(rows.length * .3)).slice(-100);
  if (!points.length) return '<svg class="spark" viewBox="0 0 50 14" aria-hidden="true"><path d="M0 7H49" stroke="var(--mute)" stroke-dasharray="2 2"/></svg>';
  const values = points.map((p) => p.value), lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || 1;
  const line = points.map((p, i) => `${i ? 'L' : 'M'}${(i * 40 / Math.max(points.length - 1, 1)).toFixed(2)} ${(12 - (p.value - lo) / span * 10).toFixed(2)}`).join(' ');
  const endY = (12 - (points.at(-1).value - lo) / span * 10).toFixed(2);
  const tail = state === 'stale' ? `<path d="M40 ${endY}h9" stroke="var(--ink)" stroke-dasharray="2 1.5"/>` : state === 'unk' ? `<path d="M40 ${endY}h9" stroke="var(--unk)" stroke-linecap="round" stroke-dasharray=".1 2.5"/>` : state === 'fail' ? `<path d="M42 ${endY - 2.5}l5 5m0 -5l-5 5" stroke="var(--fail)"/>` : `<rect x="42" y="${endY - 1.5}" width="3" height="3" stroke="var(--spark)" fill="${state === 'done' ? 'var(--hollow)' : 'var(--spark)'}"/>`;
  return `<svg class="spark" viewBox="0 0 50 14" aria-hidden="true"><path d="${line}" fill="none" stroke="var(--spark)" stroke-width="1.1"/>${tail}</svg>`;
}
