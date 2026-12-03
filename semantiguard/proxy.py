"""Inline MySQL proxy: scores every COM_QUERY / COM_STMT_PREPARE and answers attacks with a MySQL error.

    python -m semantiguard.proxy --listen 127.0.0.1:3307 --server 127.0.0.1:3306 [--redis redis://127.0.0.1:6379/0]

A database-port proxy sees SQL only. For endpoint and session features the application must PREPEND a tag:
    /*sg endpoint=lookup session=abc auth=1 verb=GET agent=Mozilla*/ SELECT ...
Only a tag at the very start is read, so text injected later in a statement cannot forge one. Untagged
queries use the all-traffic profile.

Limits: TLS and compression are switched off between client and proxy (run it next to the application), and a
statement of 16 MB or more is refused. If the model is slow or failing, the circuit breaker falls back to
signature rules instead of letting everything through.
"""
import argparse
import asyncio
import json
import logging
import re
import struct
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from model.validation import StructuralIntegrityCheck

from .context import ContextTracker
from .evaluate import MODEL_DIR, signature_scores

log = logging.getLogger("semantiguard.proxy")
SSL, COMPRESS, ZSTD, QUERY_ATTRIBUTES = 0x0800, 0x20, 1 << 26, 1 << 27
INSPECTED = (0x03, 0x16)  # COM_QUERY, COM_STMT_PREPARE
MAX_PACKET = 0xFFFFFF
TAG = re.compile(r"^\s*/\*sg\s+(.*?)\*/\s*", re.DOTALL)


def read_tag(query):
    match = TAG.match(query)
    if not match:
        return {}, query
    return dict(p.split("=", 1) for p in match.group(1).split() if "=" in p), query[match.end():]


def restrict_greeting(payload: bytes) -> bytes:
    """Remove from the server greeting the capabilities the proxy cannot read through."""
    if payload[:1] != b"\x0a":
        return payload
    low = payload.index(b"\x00", 1) + 1 + 4 + 8 + 1
    high = low + 2 + 1 + 2
    flags = struct.unpack_from("<H", payload, low)[0] | struct.unpack_from("<H", payload, high)[0] << 16
    flags &= ~(SSL | COMPRESS | ZSTD | QUERY_ATTRIBUTES)
    out = bytearray(payload)
    struct.pack_into("<H", out, low, flags & 0xFFFF)
    struct.pack_into("<H", out, high, flags >> 16)
    return bytes(out)


def error_packet(sequence, message):
    body = b"\xff" + struct.pack("<H", 1148) + b"#42000" + message.encode()
    return len(body).to_bytes(3, "little") + bytes([sequence]) + body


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


class Guard:
    def __init__(self, detector, sessions=None, timeout=0.5, threshold=0.5):
        self.detector, self.timeout, self.threshold = detector, timeout, threshold
        self.tracker = ContextTracker(detector.length_stats if detector else None, sessions=sessions)
        self.breaker = CircuitBreaker()
        self.worker = ThreadPoolExecutor(1)  # one inference at a time

    def probability(self, text):
        tag, query = read_tag(text)
        endpoint = tag.get("endpoint", "unknown")
        features = self.tracker.features({
            "session": tag.get("session", "anonymous"), "time": time.time(), "endpoint": endpoint,
            "agent": tag.get("agent", "Mozilla"), "query": query, "authenticated": tag.get("auth") == "1",
            "params": tag.get("params", "").split(","), "verb": tag.get("verb", "GET"), "size": len(query)})
        score = self.detector.score([query], [endpoint], np.array([features], dtype=np.float32))
        return float(score[0]), tag

    async def blocks(self, text):
        """(blocked, who decided)"""
        if self.breaker.allows():
            try:
                loop = asyncio.get_running_loop()
                p, tag = await asyncio.wait_for(loop.run_in_executor(self.worker, self.probability, text), self.timeout)
                self.breaker.success()
                if p > self.threshold:
                    try:
                        self.tracker.record_violation(tag.get("session", "anonymous"))
                    except Exception:
                        log.warning("session store unavailable, violation not recorded", exc_info=True)
                return p > self.threshold, "model"
            except Exception:
                self.breaker.failure()
                log.warning("model unavailable, using rules", exc_info=True)
        return rules_verdict(read_tag(text)[1]), "rules"


async def read_packet(reader):
    header = await reader.readexactly(4)
    return header, await reader.readexactly(int.from_bytes(header[:3], "little"))


async def serve(guard, listen, server):
    async def handle(client_reader, client_writer):
        server_writer = None
        try:
            server_reader, server_writer = await asyncio.open_connection(*server)
            header, greeting = await read_packet(server_reader)
            client_writer.write(header + restrict_greeting(greeting))

            async def to_client():
                while data := await server_reader.read(65536):
                    client_writer.write(data)
                    await client_writer.drain()

            async def to_server():
                while True:
                    header, body = await read_packet(client_reader)
                    if len(body) == MAX_PACKET:
                        client_writer.write(error_packet(header[3] + 1, "SemantiGuard: statement too large"))
                        return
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

    detector = Detector.load(args.model)
    sessions = RedisSessions(args.redis) if args.redis else None
    guard = Guard(detector, sessions, args.timeout)
    guard.probability("select 1")  # warm up before accepting traffic
    server = await serve(guard, address(args.listen), address(args.server))
    log.info("listening on %s, forwarding to %s", args.listen, args.server)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", default="127.0.0.1:3307")
    parser.add_argument("--server", default="127.0.0.1:3306")
    parser.add_argument("--redis")
    parser.add_argument("--model", default=MODEL_DIR)
    parser.add_argument("--timeout", type=float, default=0.5)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(main(parser.parse_args()))
