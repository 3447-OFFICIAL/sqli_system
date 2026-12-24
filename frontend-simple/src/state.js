// What the UI may claim, kept free of React so `node --test src/` can check it.

export function assessment(scan) {
  if (scan.phase === 'loading') return { tone: 'idle', label: 'Analysing…', probability: null };
  if (scan.phase === 'error') return { tone: 'error', label: 'No verdict', probability: null, detail: scan.message };
  if (scan.phase !== 'result') return { tone: 'idle', label: 'Nothing scanned yet', probability: null };
  const { prediction, confidence } = scan.result;
  return {
    tone: prediction === 1 ? 'attack' : 'safe',
    label: prediction === 1 ? 'Judged an attack' : 'No attack found',
    // confidence belongs to the verdict given, so a safe verdict's attack probability is its complement
    probability: prediction === 1 ? confidence : 1 - confidence,
  };
}

export function errorMessage(error) {
  const status = error?.response?.status;
  if (!status) return 'Cannot reach the API. Nothing was checked.';
  if (status === 401) return 'Your session ended. Please sign in again.';
  if (status === 413) return 'That statement is too long for the API (2048 characters by default).';
  if (status === 429) return 'Too many requests. Wait a second and try again.';
  if (status === 503) return 'The detector is unavailable. Nothing was checked.';
  return `The API answered with error ${status}. Nothing was checked.`;
}

export function loginError(error) {
  const status = error?.response?.status;
  if (status === 401) return 'Wrong user name or password.';
  if (status === 429) return 'Too many failed sign-ins. Wait a minute, then try again.';
  if (!status) return 'Cannot reach the API. Check that it is running.';
  return `Sign-in failed: the API answered with error ${status}.`;
}

/** Why the proxy refused without judging. Keep in step with Guard.decide in semantiguard/proxy.py. */
export const REFUSALS = ['busy', 'too large', 'size limit', 'model unavailable', 'unknown shape'];

/** allowed | would-block | blocked | would-refuse | refused | api-attack | api-clean */
export function kind(row) {
  if (row.source === 'api') return row.verdict === 1 ? 'api-attack' : 'api-clean'; // judged, never stopped
  if (row.verdict !== 1) return 'allowed';
  if (REFUSALS.includes(row.decided_by)) return row.blocked ? 'refused' : 'would-refuse';
  return row.blocked ? 'blocked' : 'would-block';
}

const OUTCOMES = {
  'api-attack': ['attack', 'Judged an attack'],
  'api-clean': ['safe', 'No attack found'],
  allowed: ['safe', 'Allowed'],
  'would-block': ['attack', 'Would block'],
  blocked: ['attack', 'Blocked'],
  'would-refuse': ['warn', 'Would refuse'],
  refused: ['warn', 'Refused'],
};

export function outcome(row) {
  const name = kind(row);
  const [tone, label] = OUTCOMES[name];
  return { tone, label: tone === 'warn' ? `${label}: ${row.decided_by}` : label };
}

/** Counts over the rows that are loaded, never over the whole log. */
export function tally(rows) {
  const counts = Object.fromEntries(Object.keys(OUTCOMES).map((name) => [name, 0]));
  for (const row of rows) counts[kind(row)] += 1;
  return Object.entries(OUTCOMES).map(([name, [tone, label]]) => ({ name, tone, label, count: counts[name] }));
}

export function matches(row, { verdict, source }) {
  return (verdict === '' || String(row.verdict) === verdict) && (source === '' || row.source === source);
}

export function search(rows, text) {
  const needle = text.trim().toLowerCase();
  if (!needle) return rows;
  return rows.filter((row) => [row.query, row.endpoint, row.decided_by, row.attack_type]
    .some((value) => value?.toLowerCase().includes(needle)));
}

export function mergeRows(rows, incoming, cap = 100) {
  const byId = new Map(rows.map((row) => [row.id, row]));
  for (const row of incoming) byId.set(row.id, row);
  return [...byId.values()].sort((a, b) => b.id - a.id).slice(0, cap);
}

export const latestProxy = (rows) => rows.filter((row) => row.source === 'proxy')
  .reduce((newest, row) => (!newest || row.id > newest.id ? row : newest), null);

export const proxyMode = (rows) => rows.find((row) => row.source === 'proxy')?.mode ?? null;

/** What GET /healthz told us: pass the body on success, the error otherwise. */
export function healthState(body, error) {
  if (error) return error.response ? 'unavailable' : 'unreachable';
  if (body?.status === 'ok') return 'healthy';
  return body && typeof body === 'object' ? 'unavailable' : 'unreachable'; // HTML or nothing is not the API
}

/** Only a path inside this app's dashboard may be a post-sign-in destination. */
export function safeReturn(next, origin) {
  if (!next?.startsWith('/')) return '/dashboard';
  try {
    const url = new URL(next, origin);
    const inside = url.pathname === '/dashboard' || url.pathname.startsWith('/dashboard/');
    return url.origin === origin && inside ? url.pathname + url.search : '/dashboard';
  } catch {
    return '/dashboard';
  }
}

export const percent = (value) => (value == null ? '—' : `${(100 * value).toFixed(1)}%`);

export const when = (timestamp) => new Date(timestamp).toLocaleString(undefined, {
  month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit',
});

export const sourceName = (source) => (source === 'api' ? 'Statement check' : 'Proxy');
