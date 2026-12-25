"""One bad input must not slow, crash or degrade the service for everyone else."""
import asyncio
import os
import struct
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np

from semantiguard import proxy
from semantiguard.skeleton import _strip_single_quoted, is_safe_for_allowlist


class Picky:
    """Cannot score any statement containing "poison"."""

    length_stats = {}

    def score(self, queries, endpoints, context):
        if any("poison" in q for q in queries):
            raise RuntimeError("cannot score this one")
        return np.array([0.1] * len(queries))


class BrokenSessions(dict):
    def get(self, key, default=None):
        raise OSError("session store down")


def run(guard, *texts):
    async def go():
        return [await guard.judge(t) for t in texts]

    return asyncio.run(go())


class Breaker(unittest.TestCase):
    def test_one_unscorable_statement_does_not_stop_everyone_else(self):
        guard = proxy.Guard(Picky())
        with self.assertLogs("semantiguard.proxy", "ERROR"):
            out = run(guard, *["select 'poison'"] * 3, "select 1")
        self.assertEqual([v[:2] for v in out], [(True, "model unavailable")] * 3 + [(False, "model")])

    def test_an_unscorable_statement_never_falls_back_to_the_weaker_rules(self):
        guard = proxy.Guard(Picky(), on_failure="rules")
        with self.assertLogs("semantiguard.proxy", "ERROR"):
            out = run(guard, "select 'poison'", "select 1")
        self.assertEqual([v[:2] for v in out], [(True, "model unavailable"), (False, "model")])

    def test_a_session_store_outage_does_not_stop_untagged_statements(self):
        guard = proxy.Guard(Picky(), sessions=BrokenSessions())
        with self.assertLogs("semantiguard.proxy", "ERROR"):
            out = run(guard, *["/*sg session=a*/ select 1"] * 3, "select 1")
        self.assertEqual([v[:2] for v in out], [(True, "model unavailable")] * 3 + [(False, "model")])

    def test_a_violation_is_stored_off_the_event_loop(self):
        class Attack(Picky):
            def score(self, queries, endpoints, context):
                return np.array([0.9] * len(queries))

        guard, threads = proxy.Guard(Attack()), []
        guard.tracker.record_violation = lambda key: threads.append(threading.current_thread())
        run(guard, "/*sg session=a*/ select 1")
        guard.worker.shutdown()
        self.assertEqual(len(threads), 1)
        self.assertIsNot(threads[0], threading.main_thread())


class SlowInputs(unittest.TestCase):
    def assertQuick(self, call, text):
        start = time.perf_counter()
        call(text)
        self.assertLess(time.perf_counter() - start, 1.0)

    def test_an_unclosed_tag_is_read_quickly(self):
        self.assertQuick(proxy.read_tag, "/*sg" + " " * 65000)

    def test_a_run_of_unclosed_quotes_is_checked_quickly(self):
        self.assertQuick(is_safe_for_allowlist, "'\\" * 32000)

    def test_tags_and_quoted_values_read_as_before(self):
        self.assertEqual(proxy.read_tag("  /*sg   endpoint=x  auth=1 */  select 1"),
                         ({"endpoint": "x", "auth": "1"}, "select 1"))
        self.assertEqual(_strip_single_quoted(r"a='x\'y' and b='' and c='open"), r"a='' and b='' and c='open")


def packet(body, sequence=0):
    return len(body).to_bytes(3, "little") + bytes([sequence]) + body


class Wire(unittest.TestCase):
    """The proxy between a real client socket and a stand-in MySQL server."""

    login = packet(struct.pack("<I", 0x0200) + bytes(28), 1)

    def talk(self, mode, send, expect_reply=True):
        async def go():
            received = bytearray()

            async def mysql(reader, writer):
                writer.write(packet(b"\x0a8.0\x00" + bytes(13) + b"\xff\xff\x21\x02\x00\xff\xff" + bytes(20)))
                while data := await reader.read(65536):
                    received.extend(data)

            server = await asyncio.start_server(mysql, "127.0.0.1", 0)
            guard = proxy.Guard(Picky(), mode=mode)
            front = await proxy.serve(guard, ("127.0.0.1", 0), server.sockets[0].getsockname()[:2])
            reader, writer = await asyncio.open_connection(*front.sockets[0].getsockname()[:2])
            await proxy.read_packet(reader)
            writer.write(send)
            reply = b""
            if expect_reply:
                reply = (await asyncio.wait_for(proxy.read_packet(reader), 5))[1]
            else:
                for _ in range(200):
                    if len(received) >= len(send):
                        break
                    await asyncio.sleep(0.02)
            writer.close()
            front.close()
            server.close()
            return reply, bytes(received)

        return asyncio.run(go())

    def test_an_oversized_login_is_refused_without_waiting_for_its_body(self):
        # 16 MB is announced but only 100 KB sent: the refusal must not depend on holding the whole packet
        reply, received = self.talk("block", (16_000_000).to_bytes(3, "little") + b"\x01" + bytes(100_000))
        self.assertIn(b"too large", reply)
        self.assertEqual(received, b"")

    def test_an_oversized_statement_is_refused(self):
        reply, received = self.talk("block", self.login + packet(b"\x03" + b"a" * 200_000))
        self.assertIn(b"statement too large", reply)
        self.assertLess(len(received), 100)

    def test_observe_mode_forwards_an_oversized_statement_unchanged(self):
        sent = self.login + packet(b"\x03" + os.urandom(300_000)) + packet(b"\x03select 1")
        _, received = self.talk("observe", sent, expect_reply=False)
        self.assertEqual(received[-300_014:], sent[-300_014:])


class Api(unittest.TestCase):
    def test_a_long_password_is_refused_not_a_crash(self):
        from api import auth

        self.assertFalse(auth.authenticate_user(auth._admin_user, "x" * 100))

    def test_passwords_differing_after_72_bytes_are_different(self):
        from api import auth

        hashed = auth._hash_password("p" * 80)
        self.assertTrue(auth._verify_password("p" * 80, hashed))
        self.assertFalse(auth._verify_password("p" * 79 + "q", hashed))

    def test_request_labels_are_bounded(self):
        from pydantic import ValidationError

        from api import main

        for field in ("endpoint", "source_ip"):
            with self.assertRaises(ValidationError):
                main.QueryRequest(query="select 1", **{field: "x" * 1000})

    def test_a_stalled_dashboard_does_not_hold_up_the_others(self):
        from api import main

        got = []

        class Stalled:
            async def send_text(self, message):
                await asyncio.sleep(60)

            async def close(self):
                pass

        class Fine(Stalled):
            async def send_text(self, message):
                got.append(message)

        manager = main.ConnectionManager()
        with patch.object(main, "SEND_TIMEOUT", 0.05):  # raises if the module does not define it
            manager.connect(Stalled())
            manager.connect(Fine())
            asyncio.run(asyncio.wait_for(manager.broadcast("row"), 2))
        self.assertEqual(got, ["row"])
        self.assertEqual(len(manager.active_connections), 1)

    def test_a_healthy_dashboard_gets_the_row_with_the_real_settings(self):
        from api import main

        got = []

        class Fine:
            async def send_text(self, message):
                got.append(message)

        manager = main.ConnectionManager()
        manager.connect(Fine())
        asyncio.run(manager.broadcast("row"))
        self.assertEqual((got, len(manager.active_connections)), (["row"], 1))

    def test_a_socket_is_forgotten_however_it_ends(self):
        from api import auth, main

        class Binary:
            async def accept(self):
                self.sent = [auth.create_access_token({"sub": auth._admin_user})]

            async def receive_text(self):
                if self.sent:
                    return self.sent.pop()
                raise KeyError("text")  # what starlette raises for a binary frame

        with self.assertRaises(KeyError):
            asyncio.run(main.websocket_endpoint(Binary()))
        self.assertEqual(main.manager.active_connections, [])


if __name__ == "__main__":
    unittest.main()
