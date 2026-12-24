"""Serving the built UI. Run: python -m unittest tests.test_pages"""
import asyncio
import os
import tempfile
import unittest

from fastapi import FastAPI
from starlette.exceptions import HTTPException

from api.main import Dashboard

HTML = "text/html,application/xhtml+xml,*/*;q=0.8"


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        os.mkdir(os.path.join(cls.folder.name, "assets"))
        for name, text in (("index.html", "<!doctype html>app"), ("assets/a.js", "js")):
            with open(os.path.join(cls.folder.name, name), "w") as handle:
                handle.write(text)
        cls.app = FastAPI()

        @cls.app.post("/predict")
        def predict():
            return {}

        cls.app.mount("/", Dashboard(directory=cls.folder.name, html=True))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def get(self, path, accept=HTML):
        """One GET through the ASGI app: (status, content type)."""
        sent = []
        scope = {"type": "http", "method": "GET", "path": path, "raw_path": path.encode(), "query_string": b"",
                 "root_path": "", "scheme": "http", "server": ("test", 80), "client": ("1.2.3.4", 1),
                 "http_version": "1.1", "headers": [(b"accept", accept.encode())]}

        messages = iter([{"type": "http.request", "body": b""}])

        async def receive():  # one request, then the client is gone: anything that waits for more must stop
            return next(messages, {"type": "http.disconnect"})

        async def send(message):
            sent.append(message)

        async def call():
            try:
                await self.app(scope, receive, send)
            except HTTPException as error:
                sent.append({"type": "http.response.start", "status": error.status_code, "headers": []})

        asyncio.run(call())
        return sent[0]["status"], dict(sent[0]["headers"]).get(b"content-type", b"").decode().split(";")[0]

    def test_every_browser_route_survives_a_refresh(self):
        for path in ("/", "/product", "/demo", "/guides", "/guides/quickstart", "/guides/operating-modes",
                     "/guides/decision-log", "/benchmarks", "/status", "/login", "/dashboard", "/dashboard/check",
                     "/dashboard/system", "/dashboard/decisions", "/dashboard/decisions/42", "/demo/"):
            self.assertEqual(self.get(path), (200, "text/html"), path)

    def test_an_unknown_page_gets_the_app_but_still_says_404(self):
        for path in ("/nope", "/guides/nope", "/dashboard/decisions/abc"):
            self.assertEqual(self.get(path), (404, "text/html"), path)

    def test_missing_files_and_api_paths_are_never_answered_with_a_page(self):
        for path in ("/assets/gone.js", "/assets/gone", "/gone.png", "/predict", "/token", "/logs/x", "/healthz/x",
                     "/ws/x", "/docs/x"):
            status, kind = self.get(path)
            self.assertEqual(status, 404, path)
            self.assertNotEqual(kind, "text/html", path)
        self.assertEqual(self.get("/demo", accept="application/json")[0], 404)

    def test_real_files_are_served(self):
        self.assertEqual(self.get("/assets/a.js", accept="*/*")[0], 200)


if __name__ == "__main__":
    unittest.main()
