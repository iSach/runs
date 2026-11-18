// One small chart tile. Many are shown at once, so a tile only draws while it
// is on screen and all tiles share one hovered step.
import { ema, lttb, nearestIndex, niceTicks } from '../ui/chart.js';
import { formatStep } from '../format.js';
import { formatMetric } from './model.js';
import { escapeHtml as e } from '../ui/helpers.js';

const LOSS_LIKE = /(loss|mse|mae|rmse|error|nll|(^|[/_])lr$|learning_rate)/i;
export function autoLog(key, min, max) { return LOSS_LIKE.test(key) && min > 0 && max / min >= 20; }

function tickLabel(value) {
  const n = Math.abs(value);
  if (n !== 0 && (n < 1e-3 || n >= 1e5)) return Number(value.toPrecision(2)).toExponential().replace('e+', 'e');
  return Number(value.toPrecision(4)).toLocaleString('en-US', { maximumSignificantDigits: 4 });
}

/**
 * `curve: true` draws one logged 1-D curve per run (x need not be a step): the
 * x axis may be log, null values break the line, and hover stays inside the
 * tile. Otherwise x is the training step and hover is shared through onHover.
 */
export function mountTile(el, { key, title = key, onHover = () => {}, onZoom = null, onRange = () => {}, curve = false, extra = '' } = {}) {
  el.classList.add('tile');
  el.innerHTML = `<div class="tile-head"><span class="tile-name" title="${e(key)}">${e(title)}</span><span class="tile-tag"></span>${extra}${onZoom ? `<button type="button" class="tile-zoom" aria-label="Enlarge ${e(key)}">⤢</button>` : ''}</div>
    <div class="tile-readout"></div>
    <div class="tile-body"><div class="tile-y" aria-hidden="true"></div><div class="tile-plot"><svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true"></svg><div class="tile-marks" aria-hidden="true"></div><div class="tile-cross" hidden></div><div class="tile-brush" hidden></div></div></div>
    <div class="tile-x" aria-hidden="true"></div>`;
  const plot = el.querySelector('.tile-plot'), svg = plot.querySelector('svg'), marks = plot.querySelector('.tile-marks'), cross = plot.querySelector('.tile-cross');
  const brush = plot.querySelector('.tile-brush');
  let localRange = null, brushFrom = null;
  const readout = el.querySelector('.tile-readout'), yAxis = el.querySelector('.tile-y'), xAxis = el.querySelector('.tile-x'), tag = el.querySelector('.tile-tag');
  let model = { series: [], scale: 'auto', smooth: 0 }, geometry = null, dirty = true, visible = false, hoverStep = null;
  if (curve) el.classList.add('tile-curve');

  function draw() {
    dirty = false;
    const range = curve ? localRange : model.xRange || null;
    const inRange = (p) => !range || (p.step >= range[0] && p.step <= range[1]);
    const sets = model.series.map((s) => {
      const raw = s.points.filter((p) => Number.isFinite(p.step) && (Number.isFinite(p.value) || (curve && p.value === null)) && inRange(p));
      const solid = raw.filter((p) => p.value !== null);
      return { ...s, raw, solid, shown: model.smooth && !curve ? ema(raw, model.smooth) : raw };
    }).filter((s) => s.solid.length);
    if (!sets.length) { geometry = null; svg.innerHTML = ''; marks.innerHTML = ''; yAxis.innerHTML = ''; xAxis.innerHTML = ''; tag.textContent = ''; plot.classList.add('hatch'); readout.innerHTML = '<span class="ro-label">NO VALUES</span>'; return; }
    plot.classList.remove('hatch');
    let x0 = Infinity, x1 = -Infinity, lo = Infinity, hi = -Infinity, positive = Infinity;
    const xlog = curve && model.xScale === 'log' && sets.every((s) => s.raw.every((p) => p.step > 0));
    for (const s of sets) for (const p of s.shown) {
      if (p.step < x0) x0 = p.step; if (p.step > x1) x1 = p.step;
      if (p.value === null) continue;
      if (p.value < lo) lo = p.value; if (p.value > hi) hi = p.value;
      if (p.value > 0 && p.value < positive) positive = p.value;
    }
    if (range) { x0 = range[0]; x1 = range[1]; }
    if (x0 === x1) { x0 -= 1; x1 += 1; }
    // A curve's own scale hint wins over the toolbar; the toolbar wins over the guess.
    const wanted = model.yScale || model.scale;
    const log = Number.isFinite(positive) && (wanted === 'log' || (wanted === 'auto' && autoLog(key, lo, hi)));
    if (log) lo = positive;
    const t = log ? (v) => Math.log10(v) : (v) => v;
    let y0 = t(lo), y1 = t(hi);
    if (y0 === y1) { const pad = Math.abs(y0) * .05 || .5; y0 -= pad; y1 += pad; }
    else { const pad = (y1 - y0) * .06; y0 -= pad; y1 += pad; }
    const tx = xlog ? Math.log10 : (v) => v;
    const X = (step) => (tx(step) - tx(x0)) / (tx(x1) - tx(x0)) * 1000;
    const Y = (value) => (log && !(value > 0) ? 1000 : 1000 - (t(value) - y0) / (y1 - y0) * 1000);
    geometry = { sets, x0, x1, X, Y, xlog };
    let ticks = niceTicks(log ? 10 ** y0 : y0, log ? 10 ** y1 : y1, log);
    if (log && ticks.length > 5) { const decades = ticks.filter((v) => Math.abs(Math.log10(v) - Math.round(Math.log10(v))) < 1e-9); if (decades.length >= 2) ticks = decades; }
    while (ticks.length > 6) ticks = ticks.filter((_, i) => i % 2 === 0);
    // Null values (curve gaps) split the line into separate segments.
    const path = (points) => {
      const runs = [[]];
      for (const p of points) { if (p.value === null) { if (runs.at(-1).length) runs.push([]); } else runs.at(-1).push(p); }
      return runs.filter((run) => run.length).map((run) => (curve ? run : lttb(run, 400)).map((p, i) => `${i ? 'L' : 'M'}${X(p.step).toFixed(1)} ${Y(p.value).toFixed(1)}`).join('')).join('');
    };
    svg.innerHTML = ticks.map((v) => `<path class="grid" d="M0 ${Y(v).toFixed(1)}H1000"/>`).join('')
      + (model.smooth && sets.length === 1 ? `<path class="line-raw" d="${path(sets[0].raw)}"/>` : '')
      + sets.map((s) => `<path class="line ls-${s.slot}" d="${path(s.shown)}"/>`).join('');
    yAxis.innerHTML = ticks.map((v) => `<span style="top:${(Y(v) / 10).toFixed(2)}%">${tickLabel(v)}</span>`).join('');
    if (curve) {
      const mid = xlog ? 10 ** ((Math.log10(x0) + Math.log10(x1)) / 2) : (x0 + x1) / 2;
      xAxis.innerHTML = `<span>${tickLabel(x0)}</span><span>${e(model.xLabel ? `${tickLabel(mid)} · ${model.xLabel}` : tickLabel(mid))}</span><span>${tickLabel(x1)}</span>`;
      tag.textContent = [range ? 'ZOOMED' : '', xlog ? 'LOG X' : '', log ? 'LOG Y' : ''].filter(Boolean).join(' · ');
    } else {
      xAxis.innerHTML = `<span>${formatStep(x0)}</span><span>${formatStep(Math.round((x0 + x1) / 2))}</span><span>${formatStep(x1)}</span>`;
      tag.textContent = [range ? 'ZOOMED' : '', log ? 'LOG' : '', model.smooth ? 'EMA' : ''].filter(Boolean).join(' · ');
    }
    showHover();
  }

  function showHover() {
    if (!geometry) return;
    if (curve) { showCurveHover(); return; }
    const { sets, X, Y, x0, x1 } = geometry;
    const pinned = hoverStep !== null && hoverStep >= x0 && hoverStep <= x1;
    const picks = sets.map((s) => ({ s, p: pinned ? s.shown[nearestIndex(s.shown, hoverStep)] : s.shown.at(-1) }));
    const step = pinned ? picks.reduce((best, { p }) => (Math.abs(p.step - hoverStep) < Math.abs(best - hoverStep) ? p.step : best), picks[0].p.step) : Math.max(...picks.map(({ p }) => p.step));
    cross.hidden = !pinned;
    if (pinned) cross.style.left = `${X(step) / 10}%`;
    marks.innerHTML = picks.map(({ s, p }) => `<i class="mk mk-${s.slot}" style="left:${(X(p.step) / 10).toFixed(2)}%;top:${(Y(p.value) / 10).toFixed(2)}%"></i>`).join('');
    readout.innerHTML = `<span class="${pinned ? 'chip chip-sel' : 'ro-label'}">${pinned ? 'STEP' : 'LATEST'} ${formatStep(step)}</span>`
      + picks.map(({ s, p }) => `<span class="ro" title="${e(s.name)}">${sets.length > 1 ? `<i class="mk mk-${s.slot}"></i>` : ''}<b>${e(formatMetric(key, p.value))}</b></span>`).join('');
  }

  // Curves: the nearest point of each run to the hovered x; with no hover, the
  // label says which step is shown (and each run's own step when they differ).
  function showCurveHover() {
    const { sets, X, Y, x0, x1 } = geometry;
    const pinned = hoverStep !== null && hoverStep >= x0 && hoverStep <= x1;
    if (!pinned) {
      cross.hidden = true; marks.innerHTML = '';
      readout.innerHTML = `<span class="ro-label">${e(model.label || '')}</span>${sets.length > 1 ? sets.map((s) => `<span class="ro" title="${e(s.name)}"><i class="mk mk-${s.slot}"></i><span class="ro-label">STEP ${formatStep(s.step)}</span></span>`).join('') : ''}`;
      return;
    }
    const near = (s) => s.solid.reduce((best, p) => (Math.abs(X(p.step) - X(hoverStep)) < Math.abs(X(best.step) - X(hoverStep)) ? p : best), s.solid[0]);
    const picks = sets.map((s) => ({ s, p: near(s) }));
    cross.hidden = false; cross.style.left = `${(X(picks[0].p.step) / 10).toFixed(2)}%`;
    marks.innerHTML = picks.map(({ s, p }) => `<i class="mk mk-${s.slot}" style="left:${(X(p.step) / 10).toFixed(2)}%;top:${(Y(p.value) / 10).toFixed(2)}%"></i>`).join('');
    readout.innerHTML = `<span class="chip chip-sel">${e(model.xLabel || 'X')} ${tickLabel(picks[0].p.step)}</span>`
      + picks.map(({ s, p }) => `<span class="ro" title="${e(s.name)}">${sets.length > 1 ? `<i class="mk mk-${s.slot}"></i>` : ''}<b>${e(formatMetric(key, p.value))}</b></span>`).join('');
  }

  const stepAt = (event) => {
    if (!geometry) return null;
    const box = plot.getBoundingClientRect();
    const f = Math.max(0, Math.min(1, (event.clientX - box.left) / box.width));
    if (geometry.xlog) return 10 ** (Math.log10(geometry.x0) + f * (Math.log10(geometry.x1) - Math.log10(geometry.x0)));
    return geometry.x0 + f * (geometry.x1 - geometry.x0);
  };
  // A curve's x is not a training step: its hover never leaves the tile.
  if (curve) onHover = (x) => { hoverStep = x; if (visible && !dirty) showHover(); };
  // Mouse: drag across the plot to zoom to that x range, double-click to reset.
  // Touch keeps drag-to-scrub; the range then comes from a mouse or the reset button.
  const fraction = (event) => { const box = plot.getBoundingClientRect(); return Math.max(0, Math.min(1, (event.clientX - box.left) / box.width)); };
  plot.addEventListener('pointermove', (event) => {
    if (brushFrom !== null && event.buttons & 1) {
      const a = brushFrom.f, b = fraction(event);
      if (Math.abs(b - a) * plot.getBoundingClientRect().width > 6) { brush.hidden = false; brush.style.left = `${Math.min(a, b) * 100}%`; brush.style.width = `${Math.abs(b - a) * 100}%`; }
    }
    // Before the first draw there is no x to read; ignore the move.
    if (geometry && (event.pointerType === 'mouse' || event.buttons)) onHover(stepAt(event));
  });
  plot.addEventListener('pointerdown', (event) => {
    if (event.pointerType === 'mouse' && event.button === 0 && geometry) { brushFrom = { f: fraction(event), step: stepAt(event) }; plot.setPointerCapture?.(event.pointerId); }
    onHover(stepAt(event));
  });
  const setRange = (range) => { if (curve) { localRange = range; dirty = true; if (visible) draw(); } else onRange(range); };
  plot.addEventListener('pointerup', (event) => {
    if (brushFrom === null) return;
    const from = brushFrom; brushFrom = null;
    if (plot.hasPointerCapture?.(event.pointerId)) plot.releasePointerCapture(event.pointerId);
    if (brush.hidden) return;
    brush.hidden = true;
    const to = stepAt(event);
    if (Number.isFinite(from.step) && Number.isFinite(to) && from.step !== to) setRange([Math.min(from.step, to), Math.max(from.step, to)]);
  });
  plot.addEventListener('pointercancel', () => { brushFrom = null; brush.hidden = true; });
  plot.addEventListener('dblclick', () => setRange(null));
  plot.addEventListener('pointerleave', (event) => { if (event.pointerType === 'mouse') onHover(null); });
  el.querySelector('.tile-zoom')?.addEventListener('click', () => onZoom(key));

  return {
    key, el,
    update(next) { model = next; dirty = true; if (visible) draw(); },
    setVisible(value) { visible = value; if (visible && dirty) draw(); },
    hover(step) { hoverStep = step; if (visible && !dirty) showHover(); },
  };
}
