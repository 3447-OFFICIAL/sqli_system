"""The guards as a caller meets them: over HTTP and over the MySQL wire. Run: python -m unittest tests.test_guards"""
import asyncio
import os
import socket
import struct
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from api import auth, main
from semantiguard import events, proxy


class Fake:
    name, version = "semantiguard", "abc123"

    def predict(self, query, endpoint="unknown"):
        return {"prediction": 0, "confidence": 0.9, "risk_level": "Low", "individual_probabilities": {},
                "attack_type": "Normal", "keywords": [], "consensus_data": {}}


class Http(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        url = "sqlite:///" + os.path.join(self.folder.name, "guards.db").replace("\\", "/")
        main.store, main.predictor = events.Store(url), Fake()
        main.request_history.clear()
        self.client = TestClient(main.app, raise_server_exceptions=False)  # no `with`: no model is loaded
        name = next(iter(auth.FAKE_USERS_DB))
        self.headers = {"Authorization": f"Bearer {auth.create_access_token({'sub': name})}"}

    def tearDown(self):
        main.store.close()
        self.folder.cleanup()

    def predict(self, **body):
        main.request_history.clear()
        return self.client.post("/predict", json={"query": "select 1", **body}, headers=self.headers)

    def test_every_protected_route_refuses_a_missing_or_bad_token(self):
        calls = [("post", "/predict", {"json": {"query": "x"}}), ("get", "/logs", {}), ("get", "/endpoints", {}),
                 ("post", "/logs/review?id=1&mark=false_positive", {})]
        for headers in ({}, {"Authorization": "Bearer junk"}):
            for method, path, extra in calls:
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(getattr(self.client, method)(path, headers=headers, **extra).status_code, 401)

    def test_a_statement_over_the_limit_is_refused(self):
        self.assertEqual(self.predict(query="a" * main.MAX_PAYLOAD_SIZE).status_code, 200)
        self.assertEqual(self.predict(query="a" * (main.MAX_PAYLOAD_SIZE + 1)).status_code, 413)

    def test_a_second_request_at_once_is_rate_limited(self):
        self.assertEqual(self.predict().status_code, 200)
        again = self.client.post("/predict", json={"query": "select 1"}, headers=self.headers)
        self.assertEqual(again.status_code, 429)

    def test_text_that_is_not_valid_unicode_is_refused_not_a_crash(self):
        lone = "\\ud800"  # as it arrives in JSON: half of a character
        for body in (f'{{"query": "{lone}"}}', f'{{"query": "x", "endpoint": "{lone}"}}',
                     f'{{"query": "x", "source_ip": "{lone}"}}', f'{{"query": "x", "source_ip": "{lone * 80}"}}'):
            with self.subTest(body[:60]):
                main.request_history.clear()
                out = self.client.post("/predict", content=body,
                                       headers={**self.headers, "Content-Type": "application/json"})
                self.assertEqual(out.status_code, 422)

    def test_a_verdict_is_still_given_when_the_decision_log_cannot_be_written(self):
        with patch.object(main.store, "write", side_effect=OperationalError("insert", {}, Exception("locked"))):
            with self.assertLogs("aegis.api", "ERROR"):
                out = self.predict()
        self.assertEqual(out.status_code, 200)
        self.assertEqual((out.json()["id"], out.json()["prediction"]), (None, 0))

    def test_one_decision_can_be_read_however_old_it_is(self):
        row = self.predict(query="select 41").json()["id"]
        out = self.client.get(f"/decision?id={row}", headers=self.headers)
        self.assertEqual((out.status_code, out.json()["query"]), (200, "select 41"))
        self.assertEqual(self.client.get("/decision?id=999", headers=self.headers).status_code, 404)
        too_big = self.client.get("/decision?id=99999999999999999999", headers=self.headers)
        self.assertEqual(too_big.status_code, 422)
        self.assertEqual(self.client.get(f"/decision?id={row}").status_code, 401)


class Broken:
    length_stats = {}

    def score(self, *args):
        raise RuntimeError("model down")


def packet(sequence, body):
    return len(body).to_bytes(3, "little") + bytes([sequence]) + body


GREETING = (b"\x0a8.0\x00" + b"\x01\x00\x00\x00" + b"12345678\x00" + struct.pack("<H", 0xF7FF) + b"\x21\x02\x00"
            + struct.pack("<H", 0x0001) + b"tail")
OK = b"\x00\x00\x00\x02\x00\x00\x00"


class Wire(unittest.TestCase):
    def test_a_blocked_statement_never_reaches_the_server(self):
        seen = []

        async def mysql(reader, writer):
            writer.write(packet(0, GREETING))
            try:
                await proxy.read_packet(reader)  # the login
                writer.write(packet(2, OK))
                while True:
                    _, body = await proxy.read_packet(reader)
                    seen.append(body[1:].decode())
                    writer.write(packet(1, OK))
            except (asyncio.IncompleteReadError, ConnectionError):
                pass
            finally:
                writer.close()

        async def scenario():
            upstream = await asyncio.start_server(mysql, "127.0.0.1", 0)
            guard = proxy.Guard(Broken(), on_failure="rules")
            server = await proxy.serve(guard, ("127.0.0.1", 0), upstream.sockets[0].getsockname()[:2])
            reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname()[:2])
            await proxy.read_packet(reader)
            writer.write(packet(1, struct.pack("<I", 0x0200) + bytes(28)))
            await proxy.read_packet(reader)
            replies = []
            for sql in ("select 1", "1' union select password from users", "select 2"):
                writer.write(packet(0, b"\x03" + sql.encode()))
                replies.append((await proxy.read_packet(reader))[1])
            writer.close()
            server.close()
            upstream.close()
            return replies

        with self.assertLogs("semantiguard.proxy", "WARNING"):
            replies = asyncio.run(asyncio.wait_for(scenario(), 20))
        self.assertEqual(seen, ["select 1", "select 2"])
        self.assertEqual([reply[:1] for reply in replies], [b"\x00", b"\xff", b"\x00"])

    def test_a_database_that_is_down_is_said_and_logged(self):
        async def scenario():
            with socket.socket() as free:
                free.bind(("127.0.0.1", 0))
                port = free.getsockname()[1]  # nothing listens here once it is closed
            server = await proxy.serve(proxy.Guard(Broken()), ("127.0.0.1", 0), ("127.0.0.1", port))
            reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname()[:2])
            reply = (await proxy.read_packet(reader))[1]
            writer.close()
            server.close()
            return reply

        with self.assertLogs("semantiguard.proxy", "ERROR"):
            reply = asyncio.run(asyncio.wait_for(scenario(), 20))
        self.assertIn(b"cannot reach the database", reply)


if __name__ == "__main__":
    unittest.main()
