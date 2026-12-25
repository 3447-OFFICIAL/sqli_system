import { useCallback, useEffect, useRef, useState } from 'react';
import { connectAlerts, getHealth, getLogs } from './api';
import { createFeed } from './feed';
import { healthState, latestProxy } from './state';

export function usePage(title, description) {
  useEffect(() => {
    document.title = title === 'Aegis Sentinel' ? title : `${title} · Aegis Sentinel`;
    if (description) document.querySelector('meta[name="description"]')?.setAttribute('content', description);
  }, [title, description]);
}

/** GET /healthz now, every 10 s, and on demand. `lastOk` survives failures. */
export function useHealth() {
  const [health, setHealth] = useState({ state: 'checking', body: null, lastOk: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let stopped = false;
    const check = async () => {
      let body = null;
      let failure = null;
      try {
        body = await getHealth();
      } catch (error) {
        failure = error;
      }
      if (stopped) return;
      const state = healthState(body, failure);
      setHealth((previous) => (state === 'healthy'
        ? { state, body, lastOk: Date.now() }
        : { state, body: null, lastOk: previous.lastOk }));
    };
    check();
    const timer = setInterval(check, 10000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [attempt]);

  const retry = useCallback(() => {
    setHealth((previous) => ({ ...previous, state: 'checking' }));
    setAttempt((n) => n + 1);
  }, []);
  return { ...health, retry };
}

const EMPTY = { rows: [], loading: true, error: null, connection: 'connecting', updatedAt: null };

/** The live decision log for one set of server-side filters. A new filter is a new feed, so old answers are dropped. */
export function useFeed({ verdict = '', source = '' } = {}, limit = 200) {
  const key = `${verdict}|${source}|${limit}`;
  const [state, setState] = useState(EMPTY);
  const feed = useRef(null);

  useEffect(() => {
    const current = createFeed({
      load: () => getLogs({ verdict, source, limit }),
      connect: connectAlerts,
      onChange: (next) => setState({ ...next, key }),
      filters: { verdict, source },
      cap: limit,
    });
    feed.current = current;
    current.start();
    return () => current.stop();
  }, [verdict, source, limit, key]);

  const refresh = useCallback(() => feed.current?.refresh(), []);
  return { ...(state.key === key ? state : EMPTY), refresh };
}

/** The newest proxy decision, asked for on its own so that filters or many API rows cannot hide it. */
export function useProxyEvidence(rows, connection) {
  const [fetched, setFetched] = useState({ state: 'loading', row: null });
  const [attempt, setAttempt] = useState(0);
  const live = connection === 'live';
  useEffect(() => {
    let stopped = false;
    getLogs({ source: 'proxy', limit: 1 })
      .then(([row]) => { if (!stopped) setFetched({ state: 'ready', row: row ?? null }); })
      .catch(() => { if (!stopped) setFetched({ state: 'failed', row: null }); });
    return () => { stopped = true; };
  }, [attempt, live]);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  return { state: fetched.state, row: latestProxy([...rows, ...(fetched.row ? [fetched.row] : [])]), retry };
}
