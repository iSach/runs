export function route() {
  const [path, query = ''] = (location.hash.slice(1) || '/').split('?');
  return { parts: path.split('/').filter(Boolean).map((x) => decodeURIComponent(x)), params: new URLSearchParams(query) };
}
export function hrefRun(run, params = '') { return `#/run/${encodeURIComponent(run.project)}/${encodeURIComponent(run.name)}?id=${encodeURIComponent(run.id)}${params ? `&${params}` : ''}`; }
export function go(hash) { location.hash = hash; }
