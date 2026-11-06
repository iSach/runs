import {escapeHtml as e} from './helpers.js';
import {metricDefinition, scalarKeys} from '../metrics.js';

export function mountWorkspace({preferences, store, onChange, currentHash}) {
  const dialog = document.createElement('dialog');
  dialog.className = 'workspace-sheet';
  dialog.setAttribute('aria-labelledby','workspace-title');
  document.body.append(dialog);
  let project = '', hash = '#/';
  function paint() {
    const runs = store.models(), projects = store.data?.projects || [];
    if (!projects.includes(project)) project = projects[0] || '';
    const members = runs.filter((r) => r.project === project);
    const settings = preferences.project(project,store.config.projects?.[project]);
    const keys = [...new Set(members.flatMap(scalarKeys))].sort();
    dialog.innerHTML = `<div class="more-head"><strong id="workspace-title">VIEWS & METRICS</strong><button data-workspace="close" aria-label="Close views and metrics">CLOSE ×</button></div>
      <p class="workspace-note">Saved on this device. Copy a view link to share its filters and chart settings. Metric defaults stay on this device; recorded run metadata takes priority.</p>
      <section><h2>SAVED VIEWS</h2><form id="save-view"><label>NAME <input name="name" maxlength="80" required placeholder="e.g. Alan validation"></label><button type="submit">SAVE CURRENT VIEW</button></form><div class="saved-views">${preferences.views().map((view,i) => `<div><a href="${e(view.hash)}" data-view-load>${e(view.name)}</a><button data-view-copy="${i}" aria-label="Copy link to ${e(view.name)}">COPY LINK</button><button data-view-delete="${i}" aria-label="Delete ${e(view.name)}">DELETE</button></div>`).join('') || '<p>No saved views.</p>'}</div></section>
      <section><h2>PROJECT METRICS</h2><label>PROJECT <select id="metrics-project">${projects.map((p) => `<option ${project === p ? 'selected' : ''}>${e(p)}</option>`).join('')}</select></label>${keys.length ? `<form id="project-metrics"><label>DEFAULT METRIC <select name="defaultMetric"><option value="">AUTOMATIC</option>${keys.map((key) => `<option value="${e(key)}" ${settings.defaultMetric === key ? 'selected' : ''}>${e(key)}</option>`).join('')}</select></label><p class="workspace-note">Pin up to four metrics. Enter a known unit (1 = dimensionless); leave blank when unknown. Direction controls MIN / MAX summaries.</p><small class="mobile-only workspace-note">SWIPE TABLE → UNIT / GOAL DEFAULTS</small><div class="diff-scroll"><table class="diff-table metric-preferences"><thead><tr><th>PIN</th><th>METRIC</th><th>UNIT DEFAULT</th><th>GOAL DEFAULT</th></tr></thead><tbody>${keys.map((key,i) => {
        const definition = settings.metrics?.[key] || {}, recorded = members.map((r) => metricDefinition(r,key).recorded).filter((r) => Object.keys(r).length);
        return `<tr><td><label class="pin-control"><input type="checkbox" name="pin-${i}" ${definition.pinned ? 'checked' : ''} aria-label="Pin ${e(key)}"></label></td><th>${e(key)}${recorded.length ? '<small>Recorded metadata takes priority</small>' : ''}</th><td><input name="unit-${i}" maxlength="40" value="${e(definition.unit || '')}" aria-label="Unit default for ${e(key)}"></td><td><select name="direction-${i}" aria-label="Goal default for ${e(key)}"><option value="">UNKNOWN</option><option value="min" ${definition.direction === 'min' ? 'selected' : ''}>MIN</option><option value="max" ${definition.direction === 'max' ? 'selected' : ''}>MAX</option></select></td></tr>`;
      }).join('')}</tbody></table></div><button type="submit">SAVE METRIC DEFAULTS</button></form>` : '<p>No scalar metrics recorded for this project.</p>'}</section><p id="workspace-status" role="status"></p>`;
    dialog.querySelector('#save-view').onsubmit = (event) => { event.preventDefault(); attempt(() => { preferences.saveView(new FormData(event.target).get('name'),hash); paint(); status('View saved.'); }); };
    dialog.querySelector('#metrics-project').onchange = (event) => { project = event.target.value; paint(); };
    const form = dialog.querySelector('#project-metrics');
    if (form) form.onsubmit = (event) => {
      event.preventDefault(); attempt(() => {
        const data = new FormData(form), pins = keys.filter((_,i) => data.has(`pin-${i}`));
        if (pins.length > 4) throw new Error('Choose up to four pinned metrics.');
        const metrics = {...settings.metrics};
        keys.forEach((key,i) => { const unit = data.get(`unit-${i}`).trim(), direction = data.get(`direction-${i}`); metrics[key] = {...metrics[key], pinned:pins.includes(key),unit:unit || null,direction:direction || null}; });
        preferences.saveProject(project,{defaultMetric:data.get('defaultMetric') || null, metrics});
        onChange(); status('Metric defaults saved.');
      });
    };
  }
  function status(message) { dialog.querySelector('#workspace-status').textContent = message; }
  function attempt(fn) { try { fn(); } catch (error) { status(error.name === 'QuotaExceededError' || error.name === 'SecurityError' ? 'Device storage unavailable; settings were not saved.' : error.message); } }
  dialog.addEventListener('click',(event) => {
    if (event.target.closest('[data-workspace="close"], [data-view-load]')) dialog.close();
    const views = preferences.views(), copy = event.target.closest('[data-view-copy]'), remove = event.target.closest('[data-view-delete]');
    if (copy) {
      const url = new URL(location.href); url.hash = views[Number(copy.dataset.viewCopy)].hash;
      if (!navigator.clipboard) status('Copy unavailable in this browser.');
      else navigator.clipboard.writeText(url.href).then(() => status('View link copied.')).catch(() => status('Copy unavailable in this browser.'));
    }
    if (remove) attempt(() => { preferences.deleteView(views[Number(remove.dataset.viewDelete)].name); paint(); status('View deleted.'); });
  });
  return {open(selectedProject) { project = selectedProject || project; hash = currentHash(); paint(); dialog.showModal(); }};
}
