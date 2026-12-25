// The live decision feed: a REST snapshot plus socket events, merged by id. No React, no axios: it takes
// `load` (GET /logs) and `connect` (the socket) as arguments, so `node --test` can drive it.
import { matches, mergeRows } from './state.js';

export function createFeed({ load, connect, onChange, filters = { verdict: '', source: '' }, cap = 200,
  delay = 3000, timer = { set: (run, ms) => setTimeout(run, ms), clear: (id) => clearTimeout(id) } }) {
  let state = { rows: [], loading: true, error: null, connection: 'connecting', updatedAt: null };
  let socket, retry, stopped = false;

  const emit = (patch) => {
    state = { ...state, ...patch };
    onChange(state);
  };
  const add = (incoming) => mergeRows(state.rows, incoming, cap);

  const refresh = async () => {
    try {
      const latest = await load();
      if (!stopped) emit({ rows: add(latest), loading: false, error: null, updatedAt: Date.now() });
      return true;
    } catch (error) {
      if (!stopped) emit({ loading: false, error });
      return false;
    }
  };

  const open = () => {
    if (stopped) return;
    socket = connect({
      onopen: () => {
        if (stopped) return;
        emit({ connection: 'live' });
        refresh(); // whatever was written while we were away
      },
      onmessage: (row) => {
        if (!stopped && matches(row, filters)) emit({ rows: add([row]), updatedAt: Date.now() });
      },
      onclose: () => {
        if (stopped) return;
        emit({ connection: 'reconnecting' });
        retry = timer.set(start, delay);
      },
    });
  };

  // The socket is opened only after an authenticated read succeeds. A refused socket makes the browser log its
  // URL, token and all; and the server drops an expired token like any other close, while the read's 401 ends
  // the session, which stops this feed.
  const start = async () => {
    if (stopped) return;
    const reached = await refresh();
    if (stopped) return;
    if (reached) {
      open();
      return;
    }
    emit({ connection: 'reconnecting' });
    retry = timer.set(start, delay);
  };

  return {
    start,
    stop() {
      stopped = true;
      timer.clear(retry);
      socket?.close();
    },
    refresh,
  };
}
