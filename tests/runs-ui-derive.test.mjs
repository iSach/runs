import test from 'node:test';
import assert from 'node:assert/strict';
import { cadenceMs, deriveRun } from '../runs-ui/js/derive.js';
import { formatAge, formatStep, formatValue } from '../runs-ui/js/format.js';

const now = Date.parse('2026-11-02T16:00:00Z');
const log = (age, step = 10) => ({ step, loss:1, timestamp: new Date(now - age * 60000).toISOString() });
const run = (state, age = 1, logs = [log(1)], extra = {}) => deriveRun({ now, jobId: '1', scheduler: { state, observedAt: now - age * 60000 }, logs, ...extra });

test('scheduler states, stale and silence are honest', () => {
  for (const [state, expected] of [[3, 'done'], [4, 'fail'], [5, 'fail'], [6, 'fail'], [7, 'fail'], [8, 'fail'], [9, 'fail'], [1, 'queue'], [11, 'queue'], [2, 'run'], [12, 'run'], [10, 'unk']]) assert.equal(run(state).state, expected);
  assert.equal(run(2, 1, [log(40)]).state, 'stale');
  assert.equal(run(2, 20, [log(40)]).code, 'NO DATA');
  assert.equal(run(null).code, 'NO JOB');
  assert.equal(run(2, 1, [], { scheduler: { state: 2, observedAt: now, error: true } }).code, 'NO DATA');
});

test('fresh progress after a pending or configuring observation shows the run as running', () => {
  for (const state of [1, 11]) {
    assert.equal(run(state, 2, [log(1)]).state, 'run');
    assert.equal(run(state, 1, [log(2)]).state, 'queue');
  }
});

test('terminal observations stay sticky, but old unconfirmed data cannot invent failure', () => {
  assert.equal(run(2, 20, [], { previousTerminal: 'TIMEOUT' }).code, 'TIMEOUT');
  assert.equal(run(4, 20).state, 'unk');
  assert.equal(run(2, 1, [log(1)], {previousTerminal:'TIMEOUT'}).state, 'run');
  assert.equal(run(1, 1, [log(1)], {previousTerminal:'COMPLETED'}).state, 'queue');
  assert.equal(deriveRun({ now, logs: [log(1)] }).state, 'run');
  assert.equal(deriveRun({ now, logs: [log(40)] }).code, 'QUIET');
});

test('cadence uses recent timestamp gaps and enforces a five-second minimum', () => {
  const rows = [0, 10, 30, 60].map((n) => ({ timestamp: new Date(now - n * 1000).toISOString() }));
  assert.equal(cadenceMs(rows), 20000);
  assert.equal(cadenceMs([]), 5000);
});

test('formatting uses render or snapshot time explicitly', () => {
  assert.equal(formatStep(48210), '48.2k');
  assert.equal(formatStep(131000), '131k');
  assert.equal(formatValue(.000161), '1.61e-4');
  assert.equal(formatValue(12.345), '12.35');
  assert.equal(formatAge(now - 192 * 60000, now), '3h12m');
});
