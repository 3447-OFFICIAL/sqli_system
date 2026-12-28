"""Inline MySQL proxy: scores every COM_QUERY / COM_STMT_PREPARE and answers attacks with a MySQL error.

    python -m semantiguard.proxy --listen 127.0.0.1:3307 --server 127.0.0.1:3306 [--redis redis://127.0.0.1:6379/0]

A database-port proxy sees SQL only. For endpoint and session features the application must PREPEND a tag:
    /*sg endpoint=lookup session=abc auth=1 verb=GET agent=Mozilla*/ SELECT ...
Only a tag at the very start is read, so text injected later in a statement cannot forge one. Untagged
queries use the all-traffic profile.

Limits: TLS and compression are not supported between client and proxy (run it next to the application); a
client that asks for them anyway is disconnected. Multi-statements are switched off (--allow-multi-statements
turns them on; the model does not reliably catch stacked queries). Statements over 64 KB, or needing more than
--max-windows SQL-BERT windows, are refused, and so is anything that has to wait longer than --queue-timeout.
If the model is slow or failing, statements are REFUSED: load must not be able to push traffic onto a weaker
check. With --on-failure rules the circuit breaker falls back to signature rules when the MODEL fails, trading
safety for availability; "too large" and "busy" are always refused, and so is a statement that fails on its own
while the model works (a lost session store does that to tagged statements).
"""
import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import struct
import time
from collections import Counter, OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np

from model.validation import StructuralIntegrityCheck

from .context import ContextTracker
from .manifest import MODEL_DIR, ROOT, verify
from .rules import signature_scores

log = logging.getLogger("semantiguard.proxy")
DEFAULT_DB = "sqlite:///" + os.path.join(ROOT, "sqli_logs.db").replace(os.sep, "/")
SSL, COMPRESS, ZSTD, QUERY_ATTRIBUTES = 0x0800, 0x20, 1 << 26, 1 << 27
MULTI_STATEMENTS, SET_OPTION = 1 << 16, 0x1B
INSPECTED = (0x03, 0x16)  # COM_QUERY, COM_STMT_PREPARE
MAX_STATEMENT = 64 * 1024
UNREADABLE = SSL | COMPRESS | ZSTD
HIDDEN = UNREADABLE | QUERY_ATTRIBUTES  # not offered to clients
# one \s only: "\s+(.*?)" retries every split of a long run of spaces before giving up on an unclosed tag
TAG = re.compile(r"^\s*/\*sg\s(.*?)\*/\s*", re.DOTALL)


def read_tag(query):
    match = TAG.match(query)
    if not match:
        return {}, query
    return dict(p.split("=", 1) for p in match.group(1).split() if "=" in p), query[match.end():]


NOON = 43200.0  # the clock a statement without a session is judged at


class Bounded(OrderedDict):
    """A dict that forgets the entry used longest ago."""

    def __init__(self, size):
        super().__init__()
        self.size = size

    def get(self, key, default=None):
        if key not in self:
            return default
        self.move_to_end(key)
        return self[key]

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self.move_to_end(key)
        if len(self) > self.size:
            self.popitem(last=False)


def context_features(tracker, tag, query, endpoint):
    """The 12 context features. A statement with no session tag is judged on its text alone: one shared
    "anonymous" history would let other people's traffic and attacks change its verdict."""
    known = "session" in tag
    if not known:
        tracker = ContextTracker(tracker.length_stats)
    return tracker.features({
        "session": tag.get("session", "anonymous"), "time": time.time() if known else NOON, "endpoint": endpoint,
        "agent": tag.get("agent", "Mozilla"), "query": query, "authenticated": tag.get("auth") == "1",
        "params": tag.get("params", "").split(","), "verb": tag.get("verb", "GET"), "size": len(query)})


class TooLarge(Exception):
    pass


class Busy(Exception):
    pass


class Unscorable(Exception):
    """This statement cannot be scored although the model works: a failure of its own, not of the model."""


def limits(device, max_windows=None, timeout=None):
    """(windows allowed, seconds to score them): a CPU is about fifteen times slower than the GPU."""
    cap, seconds = (300, 0.5) if str(device).startswith("cuda") else (64, 2.0)
    return max_windows or cap, timeout or seconds


def restrict_greeting(payload: bytes, multi=False) -> bytes:
    """Remove from the server greeting the capabilities the proxy cannot read through."""
    if payload[:1] != b"\x0a":
        return payload
    low = payload.index(b"\x00", 1) + 1 + 4 + 8 + 1
    high = low + 2 + 1 + 2
    flags = struct.unpack_from("<H", payload, low)[0] | struct.unpack_from("<H", payload, high)[0] << 16
    flags &= ~(HIDDEN if multi else HIDDEN | MULTI_STATEMENTS)
    out = bytearray(payload)
    struct.pack_into("<H", out, low, flags & 0xFFFF)
    struct.pack_into("<H", out, high, flags >> 16)
    return bytes(out)


def client_acceptable(payload: bytes) -> bool:
    """The client's handshake response (or SSLRequest) must not switch on anything the proxy cannot read."""
    return len(payload) >= 4 and not struct.unpack_from("<I", payload)[0] & UNREADABLE


def restrict_client(payload: bytes, multi=False) -> bytes:
    """MySQL 8 clients claim query attributes even when not offered, yet send plain queries then. Clearing the
    claim makes the server read each packet exactly as the proxy inspected it."""
    withdrawn = QUERY_ATTRIBUTES if multi else QUERY_ATTRIBUTES | MULTI_STATEMENTS
    flags = struct.unpack_from("<I", payload)[0] & ~withdrawn
    return struct.pack("<I", flags) + payload[4:]


def error_packet(sequence, message):
    body = b"\xff" + struct.pack("<H", 1148) + b"#42000" + message.encode()
    return len(body).to_bytes(3, "little") + bytes([sequence]) + body


def batching(device):
    """(statements, characters) scored together. A batch must finish well inside the timeout, and a CPU takes
    2-3 s for 32 statements. A batch also stays within the window budget of one statement (Guard.drain)."""
    return (32, 8000) if str(device).startswith("cuda") else (8, 2000)


class CircuitBreaker:
    def __init__(self, failures=3, cooldown=30.0, clock=time.monotonic):
        self.limit, self.cooldown, self.clock = failures, cooldown, clock
        self.count, self.opened = 0, None

    def allows(self):
        return self.opened is None or self.clock() - self.opened >= self.cooldown

    def success(self):
        self.count, self.opened = 0, None

    def failure(self):
        self.count += 1
        if self.count >= self.limit:
            self.opened = self.clock()


class RedisSessions:
    def __init__(self, url, ttl=3600):
        import redis

        self.client, self.ttl = redis.Redis.from_url(url, socket_timeout=0.2), ttl

    def get(self, key):
        value = self.client.get(f"sg:session:{key}")
        return json.loads(value) if value else None

    def __setitem__(self, key, state):
        self.client.setex(f"sg:session:{key}", self.ttl, json.dumps(state))


def rules_verdict(query):
    return bool(signature_scores([query])[0]) or StructuralIntegrityCheck.validate(query)["is_high_risk"]


# Statements drivers send on their own, which the models flag. Matched whole, so nothing can be appended to one.
# Only character sets this proxy reads the way MySQL does: under gbk or sjis a quote can hide inside a character.
SESSION_STATEMENT = re.compile(
    r"""\s*(?:begin|start\s+transaction|commit|rollback
    |set\s+names\s+(['"]?)(?:utf8mb4|utf8mb3|utf8|ascii)\1(?:\s+collate\s+(['"]?)(?:utf8|ascii)\w*\2)?
    |set\s+(?:@@session\.)?autocommit\s*=\s*(?:0|1|on|off)
    |select\s+@@(?:version(?:_comment)?(?:\s+limit\s+1)?|sql_mode|lower_case_table_names|transaction_isolation))
    \s*(?:;\s*)?""", re.IGNORECASE | re.ASCII | re.VERBOSE)


def session_statement(query):
    return SESSION_STATEMENT.fullmatch(query) if len(query) <= 200 else None


# The models let LOAD_FILE through, and an application has no reason to use the database server's own files.
# The words are refused wherever they appear, strings and comments included: working out where MySQL thinks a
# comment or string ends is how this check would be got round.
SERVER_FILES = re.compile(r"(?<![a-z_$])(?:load_file|outfile|dumpfile)(?![a-z0-9_$])", re.IGNORECASE)


def touches_server_files(query):
    return bool(SERVER_FILES.search(query))


class Guard:
    def __init__(self, detector, sessions=None, timeout=0.5, threshold=0.5, on_failure="block", allowlist=None,
                 max_windows=300, queue_timeout=2.0, queue_limit=100, multi_statements=False, mode="block",
                 strict=False, log=None, version=None, cache_size=20000, batch=32, batch_chars=8000):
        if strict and allowlist is None:
            raise ValueError("strict mode needs an allow-list")
        self.mode, self.strict, self.log, self.version = mode, strict, log, version
        self.detector, self.timeout, self.threshold = detector, timeout, threshold
        self.on_failure = on_failure
        self.allowlist = allowlist
        self.tracker = ContextTracker(detector.length_stats if detector else None,
                                      sessions=Bounded(10000) if sessions is None else sessions)
        self.verdicts = Bounded(cache_size) if cache_size else None  # exact statement -> model probability
        self.counts = Counter()  # who decided
        self.breaker = CircuitBreaker()
        self.worker = ThreadPoolExecutor(1)  # one inference at a time, of as many statements as are waiting
        self.max_windows, self.queue_timeout, self.queue_limit = max_windows, queue_timeout, queue_limit
        self.multi_statements = multi_statements or mode == "observe"  # observing changes nothing
        self.pending, self.batcher = deque(), None
        self.batch, self.batch_chars = batch, batch_chars

    def probability(self, text):
        result = self.probabilities([text])[0]
        if isinstance(result, Exception):
            raise result
        return result

    def probabilities(self, texts):
        """One (probability, tag) or one exception per statement: a bad statement must not fail its neighbours."""
        out, ready = [None] * len(texts), []
        windows = getattr(self.detector, "windows", None)
        for i, text in enumerate(texts):
            try:
                tag, query = read_tag(text)
                endpoint = tag.get("endpoint", "unknown")
                if windows and windows(query) > self.max_windows:
                    raise TooLarge
                ready.append((i, query, endpoint, context_features(self.tracker, tag, query, endpoint), tag))
            except TooLarge as error:
                out[i] = error
            except Exception as error:  # nothing has reached the model yet: a bad tag or a lost session store
                out[i] = Unscorable(repr(error))

        def score(rows):
            scores = self.detector.score([r[1] for r in rows], [r[2] for r in rows],
                                         np.array([r[3] for r in rows], dtype=np.float32))
            for row, p in zip(rows, scores, strict=True):
                out[row[0]] = float(p), row[4]

        healthy = []

        def model_works():  # asked once a batch, and only when a statement has failed alone
            if any(isinstance(result, tuple) for result in out):
                return True  # it has just scored another statement of this batch
            if not healthy:
                try:
                    self.detector.score(["select 1"], ["unknown"], np.zeros((1, 12), dtype=np.float32))
                    healthy.append(True)
                except Exception:
                    healthy.append(False)
            return healthy[0]

        def split(rows):  # halving finds a breaking statement in about ten calls, not thirty-two
            try:
                score(rows)
            except Exception as error:
                if len(rows) == 1:
                    out[rows[0][0]] = Unscorable(repr(error)) if model_works() else error
                else:
                    split(rows[:len(rows) // 2])
                    split(rows[len(rows) // 2:])

        if ready:
            split(ready)
        return out

    def measure(self, texts):
        """Windows each statement costs the model; 0 for one that is refused or fails before the model runs."""
        count, out = getattr(self.detector, "windows", None), []
        for text in texts:
            try:
                windows = count(read_tag(text)[1]) if count else 0
            except Exception:
                windows = 0  # probabilities() reports it against this statement
            out.append(windows if windows <= self.max_windows else 0)
        return out

    async def blocks(self, text):
        """(blocked, who decided), and one line in the decision log."""
        start = time.perf_counter()
        attack, by, probability = await self.judge(text)
        blocked = attack and self.mode == "block"
        self.record(text, attack, blocked, by, probability, 1000 * (time.perf_counter() - start))
        return blocked, by

    def record(self, text, attack, blocked, by, probability=None, latency=None):
        if self.log is None:
            return
        try:
            tag, query = read_tag(text)
            self.log.record(query=query, verdict=int(attack), blocked=blocked, decided_by=by, mode=self.mode,
                            probability=probability, endpoint=tag.get("endpoint", "unknown"), latency_ms=latency,
                            model_version=self.version)
        except Exception:
            log.warning("decision not recorded", exc_info=True)

    async def judge(self, text):
        """(is it an attack, who decided, probability if the model did)"""
        verdict = await self.decide(text)
        self.counts[verdict[1]] += 1
        return verdict

    async def decide(self, text):
        if len(text) > MAX_STATEMENT:
            return True, "size limit", None
        if self.allowlist is not None:
            tag, query = read_tag(text)
            if self.allowlist.allow(query, tag.get("endpoint", "unknown")):
                return False, "allowlist", None
        if self.strict:
            return True, "unknown shape", None
        if session_statement(read_tag(text)[1]):
            return False, "session statement", None
        if touches_server_files(read_tag(text)[1]):
            return True, "file access", None
        key = None
        if self.verdicts is not None and not read_tag(text)[0]:  # a tag changes the context the model sees
            key = hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()
            p = self.verdicts.get(key)
            if p is not None:
                return p > self.threshold, "cache", p
        if self.breaker.allows():
            try:
                p, tag = await self.scored(text)
                self.breaker.success()
                if key is not None:
                    self.verdicts[key] = p
                if p > self.threshold and "session" in tag:  # on the worker: the store blocks, features() uses it
                    self.worker.submit(self.violated, tag["session"])
                return p > self.threshold, "model", p
            except Busy:
                return True, "busy", None
            except TooLarge:
                return True, "too large", None
            except Unscorable:  # the model works, so this is never a reason to use a weaker check
                log.error("statement cannot be scored", exc_info=True)
                return True, "model unavailable", None
            except Exception:
                log.error("model unavailable", exc_info=True)
        if self.on_failure == "rules":
            return rules_verdict(read_tag(text)[1]), "rules", None
        return True, "model unavailable", None

    def violated(self, session):
        try:
            self.tracker.record_violation(session)
        except Exception:
            log.warning("session store unavailable, violation not recorded", exc_info=True)

    async def scored(self, text):
        """Queue for the model. Waiting is load, not a model failure, so it never counts against the breaker."""
        if len(self.pending) >= self.queue_limit:
            raise Busy
        loop = asyncio.get_running_loop()
        job = SimpleNamespace(text=text, windows=None, started=loop.create_future(), done=loop.create_future())
        job.done.add_done_callback(lambda f: f.exception())  # retrieved even when the caller has given up
        self.pending.append(job)
        if self.batcher is None or self.batcher.done():
            self.batcher = loop.create_task(self.drain())
        try:
            await asyncio.wait_for(asyncio.shield(job.started), self.queue_timeout)
        except asyncio.TimeoutError:
            if not job.started.done():
                self.pending.remove(job)
                raise Busy from None
        try:
            return await asyncio.wait_for(asyncio.shield(job.done), self.timeout)
        except (TooLarge, Unscorable):
            raise
        except Exception:
            if not job.group.failed:  # one failure for the batch: its statements did not fail separately
                job.group.failed = True
                self.breaker.failure()
            raise

    async def drain(self):
        """Score whatever is waiting, together, until nothing is."""
        loop = asyncio.get_running_loop()
        while self.pending:
            unmeasured = [job for job in list(self.pending)[:self.batch] if job.windows is None]
            if unmeasured:  # on the worker, which owns the tokeniser, and before the scoring clock starts
                costs = await loop.run_in_executor(self.worker, self.measure, [job.text for job in unmeasured])
                for job, cost in zip(unmeasured, costs):
                    job.windows = cost
                continue
            batch = [self.pending.popleft()]
            size, windows = len(batch[0].text), batch[0].windows
            while (self.pending and len(batch) < self.batch and self.pending[0].windows is not None
                   and size + len(self.pending[0].text) <= self.batch_chars
                   and windows + self.pending[0].windows <= self.max_windows):
                batch.append(self.pending.popleft())
                size += len(batch[-1].text)
                windows += batch[-1].windows
            group = SimpleNamespace(failed=False)
            for job in batch:
                job.group = group
                job.started.set_result(None)
            results = await loop.run_in_executor(self.worker, self.probabilities, [job.text for job in batch])
            for job, result in zip(batch, results):
                if isinstance(result, Exception):
                    job.done.set_exception(result)
                else:
                    job.done.set_result(result)


async def report(guard, every=60):
    """What happened since the start, whenever it changed: refusals and lost log rows must not be silent."""
    last = None
    while True:
        await asyncio.sleep(every)
        now = (dict(guard.counts), guard.log.dropped if guard.log else 0, guard.breaker.allows())
        if now != last:
            log.info("decided by %s, decision rows dropped %d, breaker %s", now[0], now[1],
                     "closed" if now[2] else "open")
            last = now


async def read_header(reader):
    header = await reader.readexactly(4)
    return header, int.from_bytes(header[:3], "little")


async def read_packet(reader):
    header, length = await read_header(reader)
    return header, await reader.readexactly(length)


async def relay(reader, writer, length):
    """Pass `length` bytes on (writer None: drop them) a chunk at a time, so they are never all in memory."""
    while length:
        chunk = await reader.readexactly(min(length, 65536))
        length -= len(chunk)
        if writer:
            writer.write(chunk)
            await writer.drain()


async def serve(guard, listen, server):
    async def handle(client_reader, client_writer):
        server_writer = None
        try:
            try:
                server_reader, server_writer = await asyncio.open_connection(*server)
            except OSError as error:  # refused, unresolved or timed out: say so on both sides
                log.error("cannot reach the database at %s:%s: %s", *server, error)
                client_writer.write(error_packet(0, "SemantiGuard: cannot reach the database"))
                await client_writer.drain()
                return
            header, greeting = await read_packet(server_reader)
            client_writer.write(header + restrict_greeting(greeting, guard.multi_statements))

            async def to_client():
                while data := await server_reader.read(65536):
                    client_writer.write(data)
                    await client_writer.drain()

            async def to_server():
                header, length = await read_header(client_reader)
                if length > MAX_STATEMENT:  # not signed in yet: the announced size must not cost memory
                    client_writer.write(error_packet(header[3] + 1, "SemantiGuard: login packet too large"))
                    await client_writer.drain()
                    await relay(client_reader, None, length)  # closing on unread data can lose the message
                    return
                body = await client_reader.readexactly(length)
                if not client_acceptable(body):
                    client_writer.write(error_packet(header[3] + 1, "SemantiGuard: disable TLS and compression"))
                    await client_writer.drain()
                    return
                server_writer.write(header + restrict_client(body, guard.multi_statements))
                while True:
                    header, length = await read_header(client_reader)
                    if length > MAX_STATEMENT:  # never buffer or forward what will not be inspected
                        if guard.mode == "observe":
                            body = await client_reader.readexactly(MAX_STATEMENT)
                            # anything but a statement is file or parameter data, which redaction cannot clean
                            text = (body[1:].decode("utf-8", "replace")
                                    if header[3] == 0 and body[0] in INSPECTED else "(oversized data, not logged)")
                            guard.record(text, True, False, "size limit")
                            server_writer.write(header + body)
                            await relay(client_reader, server_writer, length - MAX_STATEMENT)
                            continue
                        client_writer.write(error_packet(1, "SemantiGuard: statement too large"))
                        await client_writer.drain()
                        await relay(client_reader, None, length)
                        return
                    body = await client_reader.readexactly(length)
                    if header[3] == 0 and body[:1] == bytes([SET_OPTION]) and not guard.multi_statements:
                        client_writer.write(error_packet(1, "SemantiGuard: multi-statements are disabled"))
                        await client_writer.drain()
                        continue
                    if header[3] == 0 and body[:1] and body[0] in INSPECTED:
                        blocked, by = await guard.blocks(body[1:].decode("utf-8", "replace"))
                        if blocked:
                            log.warning("blocked by %s", by)
                            client_writer.write(error_packet(1, f"SemantiGuard: query blocked ({by})"))
                            await client_writer.drain()
                            continue
                    server_writer.write(header + body)
                    await server_writer.drain()

            done, pending = await asyncio.wait(
                [asyncio.create_task(to_client()), asyncio.create_task(to_server())],
                return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                task.result()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass  # either side hung up
        finally:
            client_writer.close()
            if server_writer:
                server_writer.close()

    return await asyncio.start_server(handle, *listen)


def address(text):
    host, port = text.rsplit(":", 1)
    return host, int(port)


async def main(args):
    from .detector import Detector
    from .events import DecisionLog, Store
    from .skeleton import SkeletonAllowList

    version = verify(args.model)
    detector = Detector.load(args.model)
    device = next(detector.model.parameters()).device
    max_windows, timeout = limits(device, args.max_windows, args.timeout)
    batch, batch_chars = batching(device)
    decisions = DecisionLog(Store(args.events, args.retention_days), args.log_raw) if args.events else None
    sessions = RedisSessions(args.redis) if args.redis else None
    allowlist = SkeletonAllowList.load(args.allowlist) if args.allowlist else None
    guard = Guard(detector, sessions, timeout, on_failure=args.on_failure, allowlist=allowlist,
                  max_windows=max_windows, queue_timeout=args.queue_timeout,
                  multi_statements=args.allow_multi_statements, mode=args.mode, strict=args.strict, log=decisions,
                  version=version, cache_size=args.cache_size, batch=batch, batch_chars=batch_chars)
    guard.probability("select 1")  # warm up before accepting traffic
    server = await serve(guard, address(args.listen), address(args.server))
    if args.mode == "observe":
        log.warning("observe mode: NOTHING IS BLOCKED, and multi-statements are on. Use --mode block to enforce.")
    log.info("listening on %s, forwarding to %s, mode %s, model %s", args.listen, args.server, args.mode, version)
    async with server:
        await asyncio.gather(server.serve_forever(), report(guard))


def build_parser():
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", default="127.0.0.1:3307")
    parser.add_argument("--server", default="127.0.0.1:3306")
    parser.add_argument("--redis")
    parser.add_argument("--allowlist", help="Optional JSON query-skeleton allow-list path")
    parser.add_argument("--model", default=MODEL_DIR)
    parser.add_argument("--timeout", type=float, help="Default 0.5 s on a GPU, 2 s on a CPU")
    parser.add_argument("--on-failure", choices=["block", "rules"], default="block")
    parser.add_argument("--max-windows", type=int, help="Refuse statements needing more (default 300 GPU, 64 CPU)")
    parser.add_argument("--queue-timeout", type=float, default=2.0)
    parser.add_argument("--cache-size", type=int, default=20000,
                        help="Exact statements whose model verdict is remembered (0: off)")
    parser.add_argument("--allow-multi-statements", action="store_true")
    parser.add_argument("--mode", choices=["block", "observe"], default="observe",
                        help="observe (default): forward everything and record what block mode would refuse")
    parser.add_argument("--strict", action="store_true", help="Refuse statement shapes not in --allowlist")
    parser.add_argument("--events", default=os.getenv("DATABASE_URL", DEFAULT_DB),
                        help="Decision log database (empty to turn off)")
    parser.add_argument("--log-raw", action="store_true", help="Store statements with their literals")
    parser.add_argument("--retention-days", type=int, default=30)
    return parser


def check(parser, args):
    if args.strict and args.mode != "block":
        parser.error("--strict refuses nothing in observe mode: add --mode block")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = build_parser()
    args = parser.parse_args()
    check(parser, args)
    asyncio.run(main(args))
