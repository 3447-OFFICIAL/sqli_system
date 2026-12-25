// Run: node --test src/
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  assessment, errorMessage, healthState, loginError, matches, mergeRows, outcome, proxyMode, safeReturn, tally,
} from './state.js';

test('nothing scanned, scanning and failed are never shown as safe', () => {
  for (const scan of [{ phase: 'idle' }, { phase: 'loading' }, { phase: 'error', message: 'x' }]) {
    const view = assessment(scan);
    assert.equal(view.probability, null);
    assert.notEqual(view.tone, 'safe');
  }
});

test('a result reports the probability of attack, whichever way the verdict went', () => {
  const safe = assessment({ phase: 'result', result: { prediction: 0, confidence: 0.9 } });
  assert.equal(safe.tone, 'safe');
  assert.ok(Math.abs(safe.probability - 0.1) < 1e-9);
  assert.equal(assessment({ phase: 'result', result: { prediction: 1, confidence: 0.8 } }).probability, 0.8);
});

test('errors say what happened', () => {
  assert.match(errorMessage({}), /reach the API/);
  assert.match(errorMessage({ response: { status: 429 } }), /Too many/);
  assert.match(errorMessage({ response: { status: 401 } }), /sign in/i);
  assert.match(errorMessage({ response: { status: 413 } }), /too long/);
  assert.match(errorMessage({ response: { status: 500 } }), /500/);
});

test('a row says what was done, and a refusal for load is not called an attack', () => {
  assert.equal(outcome({ verdict: 1, blocked: true, decided_by: 'model' }).label, 'Blocked');
  assert.equal(outcome({ verdict: 1, blocked: false, decided_by: 'model' }).label, 'Would block');
  assert.equal(outcome({ verdict: 1, blocked: true, decided_by: 'busy' }).label, 'Refused: busy');
  assert.equal(outcome({ verdict: 1, blocked: false, decided_by: 'too large' }).label, 'Would refuse: too large');
  assert.equal(outcome({ verdict: 0, blocked: false, decided_by: 'allowlist' }).label, 'Allowed');
  // a statement typed into the checker was judged, not stopped
  assert.equal(outcome({ verdict: 1, blocked: true, decided_by: 'model', source: 'api' }).label, 'Judged an attack');
});

test('streamed rows are merged once, newest first, within the cap and the filters', () => {
  const rows = mergeRows([{ id: 2 }, { id: 1 }], [{ id: 3 }, { id: 2, review: 'false_positive' }], 2);
  assert.deepEqual(rows, [{ id: 3 }, { id: 2, review: 'false_positive' }]);
  assert.ok(matches({ verdict: 1, source: 'proxy' }, { verdict: '', source: '' }));
  assert.ok(!matches({ verdict: 0, source: 'api' }, { verdict: '1', source: '' }));
  assert.ok(!matches({ verdict: 1, source: 'api' }, { verdict: '1', source: 'proxy' }));
});

test('the proxy mode comes from its newest row, or is unknown', () => {
  assert.equal(proxyMode([{ source: 'api', mode: 'block' }]), null);
  assert.equal(proxyMode([{ source: 'api' }, { source: 'proxy', mode: 'observe' }, { source: 'proxy', mode: 'block' }]),
    'observe');
});

test('health is healthy only when the API says so', () => {
  assert.equal(healthState({ status: 'ok' }), 'healthy');
  assert.equal(healthState('<!doctype html>'), 'unreachable');
  assert.equal(healthState({ status: 'degraded' }), 'unavailable');
  assert.equal(healthState(null, { response: { status: 503 } }), 'unavailable');
  assert.equal(healthState(null, {}), 'unreachable');
});

test('sign-in only returns to a dashboard path on this origin', () => {
  const here = 'http://app.test';
  assert.equal(safeReturn('/dashboard/decisions/4?source=proxy', here), '/dashboard/decisions/4?source=proxy');
  for (const bad of [null, '//evil.test/dashboard', 'https://evil.test/dashboard', '/\\evil.test/dashboard',
    '/dashboardx', '/dashboard/../login', 'dashboard']) {
    assert.equal(safeReturn(bad, here), '/dashboard', String(bad));
  }
});

test('tallies and sign-in errors keep refusals, API judgements and failures apart', () => {
  const counts = Object.fromEntries(tally([
    { source: 'proxy', verdict: 1, blocked: true, decided_by: 'busy' },
    { source: 'proxy', verdict: 1, blocked: false, decided_by: 'rules' },
    { source: 'api', verdict: 1, blocked: true, decided_by: 'model' },
    { source: 'proxy', verdict: 0, blocked: false, decided_by: 'cache' },
  ]).map((entry) => [entry.name, entry.count]));
  assert.deepEqual([counts.refused, counts['would-block'], counts['api-attack'], counts.allowed, counts.blocked],
    [1, 1, 1, 1, 0]);
  assert.match(loginError({ response: { status: 429 } }), /Wait a minute/);
  assert.match(loginError({ response: { status: 401 } }), /Wrong/);
});
