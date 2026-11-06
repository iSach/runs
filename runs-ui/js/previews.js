import {escapeHtml as e} from './ui/helpers.js';
import {formatStep, formatValue} from './format.js';

export function previewRecords(result) {
  const records = [];
  for (const row of result?.rows || []) {
    try {
      const metrics = typeof row.metrics === 'string' ? JSON.parse(row.metrics) : row.metrics;
      const meta = metrics?._runs_preview;
      if (meta && typeof meta.field === 'string' && Number.isFinite(row.step) && meta.images && typeof meta.id === 'string') records.push({...meta,step:row.step,timestamp:row.timestamp});
    } catch { /* Skip a malformed event without hiding valid previews. */ }
  }
  return records.sort((a,b) => b.step-a.step || String(b.timestamp).localeCompare(String(a.timestamp)));
}
export function safeMediaUrl(image, {demo = false, mediaDir = '', fileBase = './file'} = {}) {
  const path = image?.file_path;
  if (image?._type !== 'trackio.image' || typeof path !== 'string' || !/\.(png|jpe?g|webp)$/i.test(path)) return null;
  if (!/^[A-Za-z0-9_./-]+$/.test(path) || path.startsWith('/') || path.split('/').some((part) => !part || part === '..' || part === '.')) return null;
  if (demo) return path.startsWith('fixtures/previews/') ? `./${path}` : null;
  if (typeof mediaDir !== 'string' || !mediaDir.startsWith('/') || /[%?#\u0000-\u001f]/.test(mediaDir)) return null;
  return `${fileBase}?path=${encodeURIComponent(`${mediaDir.replace(/\/$/,'')}/${path}`)}`;
}
export function scaleLabel(frame, role) {
  const limits = role === 'error' ? frame.error_limits : frame.limits;
  const valid = Array.isArray(limits) && limits.length === 2 && limits.every(Number.isFinite) && limits[1] > limits[0];
  return `${role === 'error' ? 'SIGNED ERROR · PRED − REF · ' : ''}${valid ? `${formatValue(limits[0])}…${formatValue(limits[1])}` : 'SCALE NOT RECORDED'} · ${frame.unit || 'UNIT UNKNOWN'}`;
}
export function previewImages(frame, media, prefix = '') {
  return `<div class="preview-images">${['reference','prediction','error'].filter((role) => frame.images[role]).map((role) => {
    const url = safeMediaUrl(frame.images[role],media);
    return `<figure><figcaption>${e(prefix)}${role.toUpperCase()}</figcaption>${url ? `<button class="preview-image" data-preview-image="${e(role)}" aria-label="Enlarge ${e(prefix+role)} at step ${formatStep(frame.step)}"><img src="${e(url)}" alt="${e(frame.field)} · ${e(prefix+role)} · step ${formatStep(frame.step)}" loading="lazy" decoding="async"></button>` : '<p>Image path unavailable.</p>'}<small>${e(scaleLabel(frame,role))}</small></figure>`;
  }).join('')}</div>`;
}

export function mountPreviews({root, api, demo, setParams, currentRun}) {
  const cache = new Map();
  const media = {demo,fileBase:location.pathname.startsWith('/preview/') ? '/file' : './file'};
  let settings;
  const viewer = document.createElement('dialog');
  viewer.className = 'preview-dialog';
  viewer.setAttribute('aria-label','Scientific preview');
  document.body.append(viewer);
  viewer.addEventListener('click',(event) => { if (event.target.closest('[data-close-preview]')) viewer.close(); });
  function render(run,params) {
    const host = root.querySelector('[data-preview-host]');
    if (!host || host.dataset.previewHost !== run.key) return;
    const entry = cache.get(run.key);
    if (!entry) return;
    if (entry.loading) { host.innerHTML = '<p>Loading previews…</p>'; return; }
    if (entry.error) { host.innerHTML = '<p>Previews unavailable. <button data-preview-retry>RETRY</button></p>'; return; }
    if (!entry.records.length) { host.innerHTML = '<p>No previews recorded for this run.</p>'; return; }
    const fields = [...new Set(entry.records.map((frame) => frame.field))];
    const field = fields.includes(params.get('previewField')) ? params.get('previewField') : fields[0];
    const frames = entry.records.filter((frame) => frame.field === field);
    const frame = frames.find((item) => item.id === params.get('previewFrame')) || frames[0];
    host.innerHTML = `<div class="preview-controls"><label>FIELD <select id="preview-field">${fields.map((f) => `<option ${f === field ? 'selected' : ''}>${e(f)}</option>`).join('')}</select></label><label>STEP <select id="preview-frame">${frames.map((f) => `<option value="${e(f.id)}" ${f.id === frame.id ? 'selected' : ''}>${formatStep(f.step)}${f.context?.frame !== undefined ? ` · frame ${e(f.context.frame)}` : ''}</option>`).join('')}</select></label><button data-preview-refresh>REFRESH</button></div>${previewImages(frame,media)}<p class="preview-caption">${e(Object.entries(frame.context || {}).map(([key,value]) => `${key}: ${typeof value === 'object' ? JSON.stringify(value) : value}`).join(' · '))}</p><small>Latest ${entry.records.length} preview events${entry.records.length === 200 ? ' · older previews omitted' : ''}. Reference and prediction use the recorded shared scale; unrecorded scales cannot be compared quantitatively.</small>`;
    host.querySelector('#preview-field').onchange = (event) => { setParams({previewField:event.target.value,previewFrame:null},false); render(run,new URLSearchParams(location.hash.split('?')[1])); };
    host.querySelector('#preview-frame').onchange = (event) => { setParams({previewFrame:event.target.value},false); render(run,new URLSearchParams(location.hash.split('?')[1])); };
    for (const button of host.querySelectorAll('[data-preview-image]')) button.onclick = () => {
      const role = button.dataset.previewImage, url = safeMediaUrl(frame.images[role],media);
      viewer.innerHTML = `<div class="more-head"><strong>${e(frame.field)} · ${role.toUpperCase()} · STEP ${formatStep(frame.step)}</strong><button data-close-preview aria-label="Close scientific preview">CLOSE ×</button></div><img src="${e(url)}" alt="${e(frame.field)} ${role}"><p>${e(scaleLabel(frame,role))}</p>`;
      viewer.showModal();
    };
  }
  async function load(run,params,refresh = false) {
    if (!cache.has(run.key) || refresh) {
      const entry = {loading:true}; cache.set(run.key,entry);
      render(run,params);
      try {
        settings ||= api.getSettings().catch((error) => { settings = null; throw error; });
        const [result, server] = await Promise.all([api.getPreviews(run.project,run.name,run.id),settings]);
        media.mediaDir = server.media_dir;
        Object.assign(entry,{loading:false,records:previewRecords(result)});
      } catch { entry.loading = false; entry.error = true; }
    }
    render(run,new URLSearchParams(location.hash.split('?')[1]));
  }
  root.addEventListener('toggle',(event) => {
    if (event.target.dataset.panel !== 'previews') return;
    const run = currentRun();
    if (run) { setParams({preview:event.target.open ? '1' : null},false); if (event.target.open) load(run,new URLSearchParams(location.hash.split('?')[1])); }
  },true);
  root.addEventListener('click',(event) => { if (event.target.closest('[data-preview-retry], [data-preview-refresh]')) { const run = currentRun(); if (run) load(run,new URLSearchParams(location.hash.split('?')[1]),true); } });
  return {render(run,params) { if (root.querySelector('[data-panel="previews"]')?.open) load(run,params); }};
}
