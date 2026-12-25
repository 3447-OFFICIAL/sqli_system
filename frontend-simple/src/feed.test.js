import test from 'node:test';
import assert from 'node:assert/strict';
import { createFeed } from './feed.js';

const tickOver = () => new Promise((resolve) => setTimeout(resolve, 0));

function harness(extra = {}) {
  const pending = [], sockets = [], timers = [];
  let state;
  const feed = createFeed({
    load: () => new Promise((resolve, reject) => pending.push({ resolve, reject })),
    connect: (handlers) => {
      const socket = { ...handlers, closed: false, close() { this.closed = true; } };
      sockets.push(socket);
      return socket;
    },
    onChange: (next) => { state = next; },
    timer: { set: (run) => timers.push(run), clear: () => { timers.length = 0; } },
    ...extra,
  });
  /** Start and answer the first read, so that the socket exists. */
  const open = async () => {
    feed.start();
    pending[0].resolve([]);
    await tickOver();
  };
  return { feed, open, pending, sockets, timers, rows: () => state.rows, state: () => state };
}

test('a late snapshot keeps socket rows and merges by id', async () => {
  const h = harness();
  await h.open();
  h.sockets[0].onopen();
  h.sockets[0].onmessage({ id: 3, source: 'proxy', verdict: 0 });
  h.pending[1].resolve([{ id: 2, source: 'api', verdict: 0 }, { id: 3, source: 'proxy', verdict: 0 }]);
  await tickOver();
  assert.deepEqual(h.rows().map((row) => row.id), [3, 2]);
});

test('while the API cannot be read no socket is opened', async () => {
  const h = harness();
  h.feed.start();
  h.pending[0].reject(new Error('down'));
  await tickOver();
  assert.equal(h.sockets.length, 0);
  assert.equal(h.state().connection, 'reconnecting');
  assert.ok(h.state().error);
  h.timers.shift()();
  h.pending[1].resolve([]);
  await tickOver();
  assert.equal(h.sockets.length, 1);
});

test('a dropped socket reads before it reconnects, and reads again on open', async () => {
  const h = harness();
  await h.open();
  h.sockets[0].onopen();
  h.sockets[0].onclose();
  assert.equal(h.state().connection, 'reconnecting');
  h.timers.shift()();
  assert.equal(h.sockets.length, 1); // still waiting for the read
  h.pending[2].resolve([]);
  await tickOver();
  h.sockets[1].onopen();
  assert.equal(h.state().connection, 'live');
  assert.equal(h.pending.length, 4);
});

test('a stopped feed closes the socket, sets no timer and ignores late answers', async () => {
  const h = harness();
  await h.open();
  h.sockets[0].onopen(); // a read is in flight when the page goes away
  h.feed.stop();
  h.sockets[0].onclose();
  h.pending[1].resolve([{ id: 9 }]);
  await tickOver();
  assert.equal(h.sockets[0].closed, true);
  assert.equal(h.timers.length, 0);
  assert.equal(h.rows().length, 0);
});

test('socket rows outside the filters are left out', async () => {
  const h = harness({ filters: { verdict: '1', source: 'proxy' } });
  await h.open();
  h.sockets[0].onmessage({ id: 1, verdict: 0, source: 'proxy' });
  h.sockets[0].onmessage({ id: 2, verdict: 1, source: 'api' });
  h.sockets[0].onmessage({ id: 3, verdict: 1, source: 'proxy' });
  assert.deepEqual(h.rows().map((row) => row.id), [3]);
});

test('a failed load keeps what is already shown and says so', async () => {
  const h = harness();
  await h.open();
  h.sockets[0].onmessage({ id: 1, source: 'api', verdict: 0 });
  h.feed.refresh();
  h.pending[1].reject(new Error('down'));
  await tickOver();
  assert.equal(h.rows().length, 1);
  assert.ok(h.state().error);
});
