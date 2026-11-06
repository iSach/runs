import { escapeHtml as e, seriesMarker } from './helpers.js';
import { formatStep, formatValue } from '../format.js';

export function nearestIndex(points, step) {
  if (!points.length) return -1;
  let lo = 0, hi = points.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (points[mid].step < step) lo = mid + 1; else hi = mid; }
  if (lo === 0) return 0;
  if (lo === points.length) return points.length - 1;
  return step - points[lo - 1].step <= points[lo].step - step ? lo - 1 : lo;
}

export function ema(points, alpha = .85) {
  let average;
  return points.map((point) => {
    average = average === undefined ? point.value : alpha * average + (1 - alpha) * point.value;
    return { ...point, value: average };
  });
}

export function lttb(data, limit = 400) {
  if (limit >= data.length || limit <= 0) return data.slice();
  if (limit < 3) return limit === 1 ? [data.at(-1)] : [data[0], data.at(-1)];
  const result = [data[0]], bucket = (data.length - 2) / (limit - 2);
  let a = 0;
  for (let i = 0; i < limit - 2; i++) {
    const avgStart = Math.floor((i + 1) * bucket) + 1, avgEnd = Math.min(Math.floor((i + 2) * bucket) + 1, data.length);
    let avgX = 0, avgY = 0;
    for (let j = avgStart; j < avgEnd; j++) { avgX += data[j].step; avgY += data[j].value; }
    const count = Math.max(1, avgEnd - avgStart); avgX /= count; avgY /= count;
    const start = Math.floor(i * bucket) + 1, end = Math.min(Math.floor((i + 1) * bucket) + 1, data.length - 1);
    let max = -1, next = start;
    for (let j = start; j < end; j++) {
      const area = Math.abs((data[a].step - avgX) * (data[j].value - data[a].value) - (data[a].step - data[j].step) * (avgY - data[a].value));
      if (area > max) { max = area; next = j; }
    }
    result.push(data[next]); a = next;
  }
  result.push(data.at(-1)); return result;
}

export function niceTicks(min, max, log = false) {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [];
  if (log) {
    if (min <= 0 || max <= 0) return [];
    const out = [];
    for (let power = Math.floor(Math.log10(min)); power <= Math.ceil(Math.log10(max)); power++) for (const n of [1, 2, 5]) { const value = n * 10 ** power; if (value >= min && value <= max) out.push(value); }
    return out;
  }
  if (min === max) return [min];
  const raw = (max - min) / 4, power = 10 ** Math.floor(Math.log10(raw)), unit = raw / power;
  const interval = (unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 5 ? 5 : 10) * power;
  const out = [];
  for (let i = Math.ceil(min / interval); i <= Math.floor(max / interval) && out.length < 100; i++) out.push(Number((i * interval).toPrecision(12)));
  return out;
}

function htmlMarker(slot, x, y) { return `<span class="plot-marker plot-marker-${slot}" style="left:${x / 10}%;top:${y / 10}%" aria-hidden="true"></span>`; }

/** Create one chart. Calling destroy removes its event listeners and DOM. */
export function mountChart(host, { series = [], selectedStep = null, onSelect = () => {}, scale = 'auto', range = 1, showSuperseded = false, checkpointSteps = [], resumedSteps = [], forkStep = null } = {}) {
  if (![1, .5, .2].includes(range)) range = 1;
  const clean = series.map((s, i) => ({ ...s, slot: s.slot ?? i, points: s.points.filter((p) => Number.isFinite(p.step) && Number.isFinite(p.value)).slice().sort((a,b) => a.step-b.step) }));
  let pin = Number.isFinite(selectedStep) ? selectedStep : null, hover = null, gesture = null;
  host.innerHTML = '<div class="chart-readout"></div><div class="sr-only chart-announcement" aria-live="polite"></div><div class="chart-body"><div class="chart-y"></div><div class="chart-plot" tabindex="0" role="application" aria-label="Interactive chart. Use left and right arrows to select a sample, Escape to clear."><svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true"></svg><div class="chart-markers" aria-hidden="true"></div></div></div><div class="chart-x"></div><div class="chart-step-controls"><button type="button" data-previous-sample aria-label="Previous sample">‹ PREV</button><button type="button" data-next-sample aria-label="Next sample">NEXT ›</button><button type="button" data-latest-sample>LATEST</button></div>';
  const plot = host.querySelector('.chart-plot'), svg = plot.querySelector('svg'), markers = plot.querySelector('.chart-markers'), readout = host.querySelector('.chart-readout'), yAxis = host.querySelector('.chart-y'), xAxis = host.querySelector('.chart-x');
  const all = clean.flatMap((s) => s.points);
  const maxStep = all.length ? all.reduce((v,p) => Math.max(v,p.step), -Infinity) : 1;
  const minAll = all.length ? all.reduce((v,p) => Math.min(v,p.step), Infinity) : 0;
  const minStep = minAll + (maxStep - minAll) * (1 - range);
  const visible = clean.map((s) => ({ ...s, points: s.points.filter((p) => p.step >= minStep && p.step <= maxStep) }));
  const ghosts = showSuperseded ? clean.flatMap((s) => (s.superseded || []).filter((p) => Number.isFinite(p.step) && Number.isFinite(p.value) && p.step >= minStep && p.step <= maxStep)) : [];
  const values = [...visible.flatMap((s) => s.points.map((p) => p.value)), ...ghosts.map((p) => p.value)];
  const log = scale === 'log' || (scale === 'auto' && values.length > 0 && values.every((v) => v > 0) && series.some((s) => /loss|grad/i.test(s.metric || s.name)));
  const scaleButton = host.closest('.chart-card')?.querySelector('[data-action="toggle-scale"]');
  if (scaleButton) scaleButton.textContent = `Y: ${scale === 'auto' ? `AUTO·${log ? 'LOG' : 'LIN'}` : scale.toUpperCase()}`;
  const valid = values.filter((v) => !log || v > 0);
  const yMin = valid.length ? valid.reduce((a,b) => Math.min(a,b), Infinity) : 0, yMax = valid.length ? valid.reduce((a,b) => Math.max(a,b), -Infinity) : 1;
  const y0 = log ? Math.log10(yMin) : yMin, y1 = log ? Math.log10(yMax) : yMax;
  const x = (step) => 1000 * (step - minStep) / (maxStep - minStep || 1);
  const y = (value) => 960 - 920 * ((log ? Math.log10(value) : value) - y0) / (y1 - y0 || 1);
  const densest = visible.reduce((best, item) => item.points.length > best.points.length ? item : best, { points: [] }).points;
  const ticks = niceTicks(yMin, yMax, log);
  yAxis.innerHTML = (log ? '<b class="axis-scale">LOG</b>' : '') + ticks.map((value) => `<span style="top:${y(value)/10}%">${e(formatValue(value))}</span>`).join('');
  const grid = ticks.map((value) => `<path d="M0 ${y(value)}H1000" class="chart-grid"/>`).join('');
  let endMarkers = '';
  const paths = visible.map((s) => {
    const pts = lttb(s.points.filter((p) => !log || p.value > 0));
    if (!pts.length) return '';
    const path = pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.step).toFixed(2)} ${y(p.value).toFixed(2)}`).join(' ');
    endMarkers += htmlMarker(s.slot, x(pts.at(-1).step), y(pts.at(-1).value));
    return `<path d="${path}" class="chart-line ls-${s.slot}"/>`;
  }).join('');
  const nonempty = visible.filter((s) => s.points.length);
  const shortest = nonempty.length > 1 ? nonempty.reduce((min,s) => Math.min(min,s.points.at(-1).step), Infinity) : maxStep;
  const hatch = shortest < maxStep ? `<defs><pattern id="chart-hatch" patternUnits="userSpaceOnUse" width="24" height="24"><path d="M0 24L24 0" class="chart-grid"/></pattern></defs><rect x="${x(shortest)}" y="0" width="${1000-x(shortest)}" height="1000" fill="url(#chart-hatch)"/>` : '';
  const ghostSteps = ghosts.map((p) => p.step);
  const ghostStart = ghostSteps.length ? ghostSteps.reduce((a,b) => Math.min(a,b),Infinity) : null;
  const ghostEnd = ghostSteps.length ? ghostSteps.reduce((a,b) => Math.max(a,b),-Infinity) : null;
  const ghostBand = ghostStart === null ? '' : `<defs><pattern id="chart-resume-hatch" patternUnits="userSpaceOnUse" width="24" height="24"><path d="M0 24L24 0" class="chart-grid"/></pattern></defs><rect x="${x(ghostStart)}" y="0" width="${Math.max(0,x(ghostEnd)-x(ghostStart))}" height="1000" fill="url(#chart-resume-hatch)"/>`;
  const ghostPaths = showSuperseded ? clean.map((s) => {
    const groups = new Map();
    for (const point of s.superseded || []) {
      if (!Number.isFinite(point.step) || !Number.isFinite(point.value) || point.step < minStep || point.step > maxStep || (log && point.value <= 0)) continue;
      const group = groups.get(point.attemptIndex) || []; group.push(point); groups.set(point.attemptIndex,group);
    }
    return [...groups.values()].map((group) => `<path d="${lttb(group.sort((a,b) => a.step-b.step)).map((p,i) => `${i ? 'L' : 'M'}${x(p.step).toFixed(2)} ${y(p.value).toFixed(2)}`).join(' ')}" class="chart-ghost"/>`).join('');
  }).join('') : '';
  const checkpointMarkers = checkpointSteps.filter((step) => Number.isFinite(step) && step >= minStep && step <= maxStep).map((step) => `<span class="checkpoint-marker${resumedSteps.includes(step) ? ' resumed' : ''}" style="left:${x(step)/10}%" aria-label="Checkpoint at step ${e(formatStep(step))}">▼</span>`).join('');
  const forkLine = Number.isFinite(forkStep) && forkStep >= minStep && forkStep <= maxStep ? `<path d="M${x(forkStep)} 0V1000" class="chart-fork"/>` : '';
  plot.classList.toggle('hatch', !all.length);
  xAxis.innerHTML = !all.length ? 'NO STEPS YET' : log && !valid.length ? 'NO POSITIVE VALUES FOR LOG SCALE' : [minStep,(minStep+maxStep)/2,maxStep].map((step,i) => `<span class="x-tick x-tick-${i}" style="left:${x(step)/10}%">${e(formatStep(step))}</span>`).join('');
  function draw() {
    const selected = hover ?? pin;
    const selection = selected == null || selected < minStep || selected > maxStep ? '' : `<path d="M${x(selected)} 0V1000" class="chart-selection"/>`;
    const selectionMarkers = selected == null ? '' : visible.map((s) => { const idx = nearestIndex(s.points, selected); const p = s.points[idx]; return p && selected >= s.points[0].step && selected <= s.points.at(-1).step && (!log || p.value > 0) ? htmlMarker(s.slot, x(p.step), y(p.value)) : ''; }).join('');
    svg.innerHTML = hatch + ghostBand + grid + ghostPaths + paths + forkLine + selection;
    markers.innerHTML = endMarkers + selectionMarkers + checkpointMarkers + (forkLine ? `<span class="fork-label" style="left:${x(forkStep)/10}%">FORK @${e(formatStep(forkStep))}</span>` : '');
    const comparable = clean.length > 1 && clean[0].unit && clean.every((s) => s.metric === clean[0].metric && s.unit === clean[0].unit) && !/^(lr|learning.rate)$/i.test(clean[0].metric || '');
    const candidateValues = comparable ? clean.map((s) => { const idx = selected == null ? s.points.length - 1 : nearestIndex(s.points, selected); return selected != null && s.points.length && (selected > s.points.at(-1).step || selected < s.points[0].step) ? null : s.points[idx]?.value; }).filter(Number.isFinite) : [];
    const maximum = clean.every((s) => s.direction === 'max');
    const minimum = candidateValues.length > 1 ? (maximum ? Math.max(...candidateValues) : Math.min(...candidateValues)) : null;
    const rows = clean.map((s) => {
      const idx = selected == null ? s.points.length - 1 : nearestIndex(s.points, selected);
      const point = s.points[idx];
      const beyond = selected != null && s.points.length && (selected > s.points.at(-1).step || selected < s.points[0].step);
      const label = beyond ? (selected > s.points.at(-1).step ? `ends ${formatStep(s.points.at(-1).step)}` : `starts ${formatStep(s.points[0].step)}`) : point && ((selected != null && point.step !== selected) || (selected == null && point.step !== maxStep)) ? `@${formatStep(point.step)}` : '';
      const old = showSuperseded && selected !== null ? (s.superseded || []).filter((p) => p.step === selected).map((p) => `<small class="superseded-inline" title="attempt ${Number(p.attemptIndex) + 1} · superseded"> · was ${formatValue(p.value)}</small>`).join('') : '';
      return `<div class="chart-value"><svg viewBox="0 0 30 12" aria-hidden="true"><path d="M0 6H30" class="chart-line ls-${s.slot}"/>${seriesMarker(s.slot,15,6,6)}</svg><span>${e(s.name)} <small>${e(label)}</small></span><strong>${beyond ? '—' : formatValue(point?.value)}${old}${!beyond && minimum !== null && point?.value === minimum ? ` <span class="chip chip-inv" title="${maximum ? 'Highest' : 'Lowest'} displayed value">${maximum ? 'MAX' : 'MIN'}</span>` : ''}</strong></div>`;
    }).join('');
    readout.innerHTML = `<div class="readout-head">${!all.length ? 'NO STEPS YET' : selected == null ? `LATEST · STEP ${formatStep(maxStep)}` : `<span><span class="chip chip-sel">STEP ${formatStep(selected)}</span>${pin !== null && hover === null ? ' · PINNED' : ''}</span>`} <button data-clear type="button" ${selected == null ? 'disabled' : ''}>CLEAR ×</button></div>${showSuperseded ? `<div class="superseded-note">${ghostStart === null ? '' : `RESUMED @${formatStep(ghostStart)} · earlier values shaded`}</div>` : ''}${rows}`;
    const index = pin === null ? densest.length-1 : nearestIndex(densest,pin);
    host.querySelector('[data-previous-sample]').disabled = index <= 0;
    host.querySelector('[data-next-sample]').disabled = !densest.length || index >= densest.length-1;
  }
  function stepAt(clientX) { const rect = plot.getBoundingClientRect(); const t = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width)); const target = minStep + t * (maxStep - minStep); return densest[nearestIndex(densest, target)]?.step ?? null; }
  function select(step, announce = true) { pin = step; hover = null; onSelect(step); draw(); if (announce) host.querySelector('.chart-announcement').textContent = step === null ? 'Selection cleared' : `Pinned step ${formatStep(step)}`; }
  plot.addEventListener('pointerdown', (ev) => { gesture = { x: ev.clientX, y: ev.clientY, horizontal: false }; });
  plot.addEventListener('pointermove', (ev) => {
    if (ev.pointerType === 'mouse' && !gesture) { hover = stepAt(ev.clientX); draw(); return; }
    if (!gesture) return;
    const dx = ev.clientX - gesture.x, dy = ev.clientY - gesture.y;
    if (!gesture.horizontal && Math.abs(dx) > 6 && Math.abs(dx) > Math.abs(dy)) { gesture.horizontal = true; plot.setPointerCapture(ev.pointerId); }
    if (gesture.horizontal) select(stepAt(ev.clientX), false);
  });
  plot.addEventListener('pointerup', (ev) => {
    if (!gesture) return;
    const dx = ev.clientX - gesture.x, dy = ev.clientY - gesture.y;
    if (!gesture.horizontal && Math.hypot(dx,dy) < 10) select(stepAt(ev.clientX));
    else if (gesture.horizontal) select(stepAt(ev.clientX));
    gesture = null;
  });
  plot.addEventListener('pointercancel', () => { gesture = null; });
  plot.addEventListener('pointerleave', () => { if (!gesture) { hover = null; draw(); } });
  plot.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') { ev.preventDefault(); select(null); }
    if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') { ev.preventDefault(); const index = pin === null ? (ev.key === 'ArrowLeft' ? densest.length : -1) : nearestIndex(densest, pin); const next = Math.max(0, Math.min(densest.length - 1, index + (ev.key === 'ArrowRight' ? 1 : -1))); if (densest[next]) select(densest[next].step); }
  });
  readout.addEventListener('click', (ev) => { if (ev.target.closest('[data-clear]')) select(null); });
  host.querySelector('[data-previous-sample]').addEventListener('click', () => { const index = pin === null ? densest.length-1 : nearestIndex(densest,pin); if (index > 0) select(densest[index-1].step); });
  host.querySelector('[data-next-sample]').addEventListener('click', () => { const index = pin === null ? densest.length-1 : nearestIndex(densest,pin); if (index+1 < densest.length) select(densest[index+1].step); });
  host.querySelector('[data-latest-sample]').addEventListener('click', () => select(null));
  host.addEventListener('chart-clear', () => { if (pin !== null) select(null); });
  draw();
  return { destroy() { host.replaceChildren(); } };
}
