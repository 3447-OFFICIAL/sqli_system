"""The API's routes, called directly (no HTTP client needed). Run: python -m unittest tests.test_api"""
import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from api import main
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


if __name__ == "__main__":
    unittest.main()
