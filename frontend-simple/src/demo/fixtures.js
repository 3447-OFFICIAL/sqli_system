// Simulated decisions, in the shape GET /logs returns. Literals are already redacted and nothing here is a payload.
const row = (fields) => ({
  source: 'proxy', endpoint: 'lookup', timestamp: '2026-01-15T10:30:00Z', review: null, probability: null, ...fields,
});

export const SCENARIOS = [
  {
    id: 'allowed',
    name: 'Allowed query',
    summary: 'An ordinary lookup by id.',
    stage: 'forwarded',
    row: row({ id: 1, query: 'SELECT name, email FROM customers WHERE id = ?', verdict: 0, blocked: false,
      decided_by: 'model', mode: 'block', probability: 0.02, latency_ms: 14 }),
    explanation: 'The model scored the statement well under the threshold, so the proxy forwarded it to MySQL.',
    next: 'Nothing to do. The row stays in the log until retention removes it.',
  },
  {
    id: 'would-block',
    name: 'Would block in observe mode',
    summary: 'A login filter whose condition is always true, seen while observing.',
    stage: 'recorded',
    row: row({ id: 2, query: 'SELECT * FROM users WHERE name = ? OR ? = ?', verdict: 1, blocked: false,
      decided_by: 'model', mode: 'observe', probability: 0.97, endpoint: 'login', latency_ms: 16 }),
    explanation: 'The model judged this an attack. In observe mode the proxy still forwards it and records that block mode would have stopped it.',
    next: 'Review rows like this before switching to block mode. A legitimate one can be marked as a false positive.',
  },
  {
    id: 'blocked',
    name: 'Blocked by the proxy',
    summary: 'A second query appended to a product search, with blocking on.',
    stage: 'stopped',
    row: row({ id: 3, query: 'SELECT title FROM products WHERE id = ? UNION SELECT secret FROM accounts', verdict: 1,
      blocked: true, decided_by: 'model', mode: 'block', probability: 0.99, endpoint: 'search', latency_ms: 18 }),
    explanation: 'The model judged this an attack. In block mode the proxy returned an error to the application and MySQL never received the statement.',
    next: 'Check the application code that built the query. The mark for false positives records feedback but does not unblock it.',
  },
  {
    id: 'refused',
    name: 'Refused because the detector is unavailable',
    summary: 'The model cannot answer, and the proxy is set to refuse in that case.',
    stage: 'stopped',
    row: row({ id: 4, query: 'UPDATE carts SET quantity = ? WHERE id = ?', verdict: 1, blocked: true,
      decided_by: 'model unavailable', mode: 'block', endpoint: 'cart' }),
    explanation: 'No verdict was reached. By default the proxy refuses what it cannot judge. This is an operational refusal, not a finding that the statement is an attack.',
    next: 'Check the proxy log and the model. With --on-failure rules, signature rules decide instead of refusing.',
  },
];
