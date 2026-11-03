import test from 'node:test';
import assert from 'node:assert/strict';
import { ema, lttb, nearestIndex, niceTicks } from '../runs-ui/js/ui/chart.js';

test('nearest sample uses sorted full resolution data', () => {
  const points = [{step: 0}, {step: 3}, {step: 10}];
  assert.equal(nearestIndex(points, -1), 0);
  assert.equal(nearestIndex(points, 6), 1);
  assert.equal(nearestIndex(points, 9), 2);
  assert.equal(nearestIndex([], 9), -1);
});
test('LTTB bounds plotted points while preserving endpoints', () => {
  const points = Array.from({length: 1000}, (_, step) => ({step, value: Math.sin(step / 20)}));
  const sampled = lttb(points, 100);
  assert.equal(sampled.length, 100);
  assert.equal(sampled[0], points[0]); assert.equal(sampled.at(-1), points.at(-1));
});
test('linear and log ticks use readable intervals', () => {
  assert.deepEqual(niceTicks(0, 10), [0, 5, 10]);
  assert.deepEqual(niceTicks(1, 10, true), [1, 2, 5, 10]);
});
test('EMA preserves steps and follows the configured smoothing factor', () => {
  const result = ema([{step:1,value:0},{step:2,value:10}], .85);
  assert.equal(result[1].step, 2);
  assert.ok(Math.abs(result[1].value - 1.5) < 1e-10);
});
