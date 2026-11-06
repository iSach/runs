import { selectedRunMetric } from '../metrics.js';
export function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]); }
export function seriesMarker(slot, x, y, size = 9) {
  const half = size / 2;
  if (slot === 1) return `<circle cx="${x}" cy="${y}" r="${half}" class="marker ls-${slot}"/>`;
  if (slot === 2) return `<path d="M${x} ${y-half} L${x+half} ${y} L${x} ${y+half} L${x-half} ${y}Z" class="marker ls-${slot}"/>`;
  return `<rect x="${x-half}" y="${y-half}" width="${size}" height="${size}" class="marker ls-${slot}${slot === 3 ? ' hollow' : ''}"/>`;
}
export function seriesSwatch(slot) {
  slot = Number.isInteger(slot) && slot >= 0 && slot <= 3 ? slot : 0;
  return `<svg class="compare-symbol slot-${slot}" viewBox="0 0 30 12" aria-hidden="true"><path d="M0 6H30" class="chart-line ls-${slot}"/>${seriesMarker(slot,15,6,6)}</svg>`;
}
export function metricRows(run, name) { return run.history?.current?.[name] || run.logs.filter((row) => Number.isFinite(row[name])).map((row) => ({ step: row.step, value: row[name], timestamp: row.timestamp })); }
export function selectedMetric(run, choice = 'val') {
  if (choice?.startsWith('metric:')) return choice.slice(7);
  if (choice === 'project') return selectedRunMetric(run).key;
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
