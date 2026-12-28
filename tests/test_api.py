"""The API's routes, called directly (no HTTP client needed). Run: python -m unittest tests.test_api"""
import asyncio
import datetime
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from fastapi import HTTPException

from api import auth, main
from semantiguard import events, manifest


class Fake:
    name, version = "semantiguard", "abc123"

    def predict(self, query, endpoint="unknown"):
        return {"prediction": 1, "confidence": 0.9, "risk_level": "High", "individual_probabilities": {},
                "attack_type": "Union Injection", "keywords": [], "consensus_data": {}}


class Routes(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        url = "sqlite:///" + os.path.join(self.folder.name, "api.db").replace("\\", "/")
        main.store, main.predictor = events.Store(url), Fake()
        main.request_history.clear()

    def tearDown(self):
        main.store.close()
        self.folder.cleanup()

    def ask(self, query="1 union select 2"):
        request = SimpleNamespace(client=SimpleNamespace(host="1.2.3.4"))
        return main.predict(main.QueryRequest(query=query, endpoint="lookup"), request, {"username": "admin"})

    def test_a_prediction_is_logged_once_with_who_decided_and_which_model(self):
        out = self.ask()
        self.assertEqual((out["decided_by"], out["model_version"]), ("model", "abc123"))
        rows = main.get_logs(limit=10, verdict=None, source=None, current_user={})
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["source"], rows[0]["prediction"], rows[0]["endpoint"]), ("api", 1, "lookup"))

    def test_the_log_records_the_caller_when_no_source_address_is_given(self):
        self.ask()
        self.assertEqual(main.store.latest()[0]["source_ip"], "1.2.3.4")

    def test_review_marks_a_row_and_rejects_unknown_rows(self):
        row = self.ask()["id"]
        main.review_decision(id=row, mark="false_positive", current_user={})
        self.assertEqual(main.store.latest()[0]["review"], "false_positive")
        with self.assertRaises(HTTPException):
            main.review_decision(id=999, mark="false_positive", current_user={})

    def test_health_names_the_detector_and_model(self):
        health = main.healthz()
        self.assertEqual((health["status"], health["detector"], health["model_version"]),
                         ("ok", "semantiguard", "abc123"))

    def test_startup_refuses_to_run_without_the_model(self):
        with patch.object(manifest, "MODEL_DIR", os.path.join(self.folder.name, "missing")):
            with self.assertRaises(RuntimeError):
                main.load_predictor("semantiguard")


class Manifest(unittest.TestCase):
    def test_a_changed_file_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "weights.bin")
            with open(path, "w") as handle:
                handle.write("a")
            version = manifest.write(folder)["version"]
            self.assertEqual(manifest.verify(folder), version)
            with open(path, "w") as handle:
                handle.write("b")
            with self.assertRaises(ValueError):
                manifest.verify(folder)


class Tokens(unittest.TestCase):
    name = next(iter(auth.FAKE_USERS_DB))

    def test_only_an_unexpired_token_signed_with_our_key_is_accepted(self):
        good = auth.create_access_token({"sub": self.name})
        self.assertIsNotNone(auth.verify_token(good))
        header, body, signature = good.split(".")
        bad = {
            "expired": auth.create_access_token({"sub": self.name}, datetime.timedelta(seconds=-1)),
            "tampered": f"{header}.{body}.{signature[::-1]}",
            "other key": jwt.encode({"sub": self.name}, "x" * 32, algorithm="HS256"),
            "unsigned": jwt.encode({"sub": self.name}, None, algorithm="none"),
            "garbage": "not.a.token",
        }
        for what, token in bad.items():
            with self.subTest(what):
                self.assertIsNone(auth.verify_token(token))

    def test_an_unknown_user_costs_a_password_check_too(self):
        with patch.object(auth, "_verify_password", return_value=True) as check:
            self.assertFalse(auth.authenticate_user("nobody", "guess"))
        check.assert_called_once()

    def test_the_live_feed_closes_when_its_token_expires(self):
        token = auth.create_access_token({"sub": self.name}, datetime.timedelta(seconds=2))
        closed = []

        class Socket:
            sent = False

            async def accept(self):
                pass

            async def receive_text(self):
                if not self.sent:
                    self.sent = True
                    return token
                await asyncio.sleep(60)

            async def close(self, code):
                closed.append(code)

        asyncio.run(asyncio.wait_for(main.websocket_endpoint(Socket()), 5))
        self.assertEqual(closed, [1008])
        self.assertEqual(main.manager.active_connections, [])


class Headers(unittest.TestCase):
    def test_every_response_carries_the_security_headers(self):
        async def call_next(request):
            return SimpleNamespace(headers={})

        def headers(path):
            request = SimpleNamespace(url=SimpleNamespace(path=path))
            return asyncio.run(main.security_headers(request, call_next)).headers

        self.assertEqual(headers("/"), {**main.SECURITY_HEADERS, "Content-Security-Policy": main.SCRIPT_POLICY})
        self.assertEqual(headers("/docs"), main.SECURITY_HEADERS)
        with patch.object(main, "API_DOCS", False):  # production: no exception left
            self.assertIn("Content-Security-Policy", headers("/docs"))
        console = headers("/app/login")["Content-Security-Policy"]
        self.assertIn("script-src 'self';", console)  # the built console has no inline script
        directives = dict(part.split(None, 1) for part in main.SCRIPT_POLICY.split("; "))
        self.assertEqual(directives["script-src"], "'self' 'unsafe-inline' 'wasm-unsafe-eval'")


if __name__ == "__main__":
    unittest.main()
