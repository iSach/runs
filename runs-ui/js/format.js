const integer = new Intl.NumberFormat('en-US');

export function formatStep(value) {
  if (!Number.isFinite(value)) return '—';
  const magnitude = Math.abs(value);
  if (magnitude < 1000) return integer.format(value);
  const scale = magnitude >= 1e6 ? 1e6 : 1e3;
  return `${Number((value / scale).toFixed(1))}${scale === 1e6 ? 'M' : 'k'}`;
}

export function formatValue(value) {
  if (!Number.isFinite(value)) return '—';
  const n = Math.abs(value);
  if (n >= 1000) return Math.round(value).toLocaleString('en-US');
  if (n >= 100) return value.toFixed(1);
  if (n >= 10) return value.toFixed(2);
  if (n >= 1) return value.toFixed(3);
  if (n >= .001 || n === 0) return Number(value.toPrecision(4)).toString();
  return value.toExponential(2).replace('e-0', 'e-').replace('e+0', 'e+');
}

export function formatAge(then, now = Date.now()) {
  const time = typeof then === 'number' ? then : Date.parse(then);
  if (!Number.isFinite(time)) return '—';
  const minutes = Math.max(0, Math.floor((now - time) / 60000));
  if (minutes < 60) return `${minutes}m`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h${minutes % 60 ? `${minutes % 60}m` : ''}`;
  return `${Math.floor(minutes / 1440)}d`;
}
