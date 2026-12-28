"""Serving the site. Run: python -m unittest tests.test_pages"""
import asyncio
import json
import os
import re
import tempfile
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

from api.main import Console, Dashboard, app
from semantiguard import manifest

HTML = "text/html,application/xhtml+xml,*/*;q=0.8"


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        os.mkdir(os.path.join(cls.folder.name, "assets"))
        for name, text in (("index.html", "<!doctype html>app"), ("assets/a.js", "js"),
                           ("api-docs.html", "docs"), ("not-found.html", "nf"), ("privacy-policy.html", "p"), ("terms-of-service.html", "t")):
            with open(os.path.join(cls.folder.name, name), "w") as handle:
                handle.write(text)
        cls.app = FastAPI()

        @cls.app.post("/predict")
        def predict():
            return {}

        cls.app.mount("/app", Console(directory=cls.folder.name, html=True))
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
        self.sent = sent
        return sent[0]["status"], dict(sent[0]["headers"]).get(b"content-type", b"").decode().split(";")[0]

    def body(self, path):
        """What a GET sends back, for a page served from a file."""
        client = TestClient(self.app)
        return client.get(path, headers={"accept": HTML}).content

    def test_every_page_answers_with_and_without_its_extension(self):
        for path in ("/", "/api-docs", "/api-docs.html", "/privacy-policy", "/privacy-policy.html",
                     "/terms-of-service", "/terms-of-service.html"):
            self.assertEqual(self.get(path), (200, "text/html"), path)

    def test_a_trailing_slash_redirects_so_relative_links_keep_working(self):
        for path in ("/api-docs/", "/api-docs.html/", "/privacy-policy/", "/terms-of-service//"):
            self.assertEqual(self.get(path)[0], 307, path)

    def test_an_unknown_page_gets_the_home_page_but_still_says_404(self):
        for path in ("/nope", "/product", "/demo", "/dashboard/decisions/42"):
            self.assertEqual(self.get(path), (404, "text/html"), path)

    def test_an_unknown_address_shows_the_not_found_page_not_the_home_page(self):
        with open(os.path.join(SITE, "not-found.html"), encoding="utf-8") as handle:
            self.assertIn("Page not found", handle.read())
        self.assertTrue(os.path.isfile(os.path.join(SITE, "robots.txt")))
        self.assertEqual(self.body("/nope"), b"nf")

    def test_missing_files_and_api_paths_are_never_answered_with_a_page(self):
        for path in ("/assets/gone.js", "/assets/gone", "/gone.png", "/predict", "/token", "/logs/x", "/healthz/x",
                     "/ws/x", "/docs/x"):
            status, kind = self.get(path)
            self.assertEqual(status, 404, path)
            self.assertNotEqual(kind, "text/html", path)
        self.assertEqual(self.get("/nope", accept="application/json")[0], 404)

    def test_every_console_page_survives_a_refresh_but_missing_files_do_not_become_pages(self):
        for path in ("/app/", "/app/login", "/app/dashboard/decisions/42"):
            self.assertEqual(self.get(path), (200, "text/html"), path)
        self.assertEqual(self.get("/app/assets/a.js", accept="*/*")[0], 200)
        self.assertEqual(self.get("/app/assets/gone.js")[0], 404)
        self.assertEqual(self.get("/app/login", accept="application/json")[0], 404)

    def test_real_files_are_served(self):
        self.assertEqual(self.get("/assets/a.js", accept="*/*")[0], 200)


SITE = os.path.join(manifest.ROOT, "sentinel-aegis")


@unittest.skipUnless(os.path.isfile(os.path.join(SITE, "api-docs.html")), "the site is not in this checkout")
class ApiDocs(unittest.TestCase):
    def test_the_page_is_routed_and_names_every_endpoint(self):
        client = TestClient(app)  # no `with`: startup, and so the model, is not needed
        page = client.get("/api-docs", headers={"accept": HTML})
        self.assertEqual(page.status_code, 200)
        for path in [*app.openapi()["paths"], "/ws/alerts"]:
            self.assertIn(path, page.text)


@unittest.skipUnless(os.path.isfile(os.path.join(SITE, "index.html")), "the site is not in this checkout")
class PublishedSite(unittest.TestCase):
    """What the public pages may not do: collect input, call other hosts, or link nowhere."""

    def pages(self):
        for name in ("index.html", "api-docs.html", "privacy-policy.html", "terms-of-service.html"):
            with open(os.path.join(SITE, name), encoding="utf-8") as handle:
                yield name, handle.read()

    def test_no_form_no_third_party_fonts_no_dead_links_one_effective_date(self):
        for name, page in self.pages():
            with self.subTest(name):
                self.assertNotIn("<form", page)
                self.assertNotIn("fonts.googleapis.com", page)
                self.assertNotIn("fonts.gstatic.com", page)
                self.assertNotIn('href="#"', page)
                self.assertNotIn('href="https://discord.com/"', page)
                self.assertNotIn("website-files.com\"", page)
                self.assertLessEqual(len(re.findall(r"effective date", page, re.I)), 1)

    def test_pages_name_their_language_and_their_icon_links(self):
        for name, page in self.pages():
            with self.subTest(name):
                self.assertRegex(page, r"<html[^>]* lang=")
                for link in re.findall(r'<a\b[^>]*(?:discord\.gg|scroll-to-top)[^>]*>', page):
                    self.assertIn("aria-label=", link)
                for call in re.findall(r"new SplitText\([^;]*;", page):
                    self.assertIn("aria: 'none'", call.replace('"', "'"))

    def test_both_3d_scenes_build_the_inspection_stack_instead_of_loading_a_device(self):
        def read(name):
            with open(os.path.join(SITE, "assets", "js", name), encoding="utf-8", errors="replace") as handle:
                return handle.read()

        for name in ("explodeModel.js", "heroScript.js"):
            script = read(name)
            self.assertIn("buildInspectionStack(", script, name)
            self.assertNotRegex(script, r"\.glb|sentinel-terminal", name)
        for layer in ("console", "modes", "proxy", "model", "allowlist", "log"):
            self.assertIn(f'layer("{layer}"', read("inspectionStack.js"))

    def test_the_home_page_describes_software_with_the_measured_figures(self):
        page = dict(self.pages())["index.html"]
        with open(os.path.join(SITE, "assets", "js", "explodeModel.js"), encoding="utf-8") as handle:
            script = handle.read()
        labels = script[script.index("const layerNameMap"):]
        labels = labels[:labels.index("};")]
        for device in ("joystick", "antennas", "gpio", "touch display", "m.2 slot", "cyber device", "about the device",
                       "wireless signals", "infiltrat"):
            self.assertNotIn(device, page.lower())
        for device in ("Joystick", "SMA Antennas", "GPIO", "Touch", "M.2", "Capacity"):
            self.assertNotIn(device, labels)
        with open(os.path.join(manifest.ROOT, "results", "allowlist_eval.json"), encoding="utf-8") as handle:
            measured = json.load(handle)
        for app_name in ("wordpress", "redmine"):
            # one decimal: the file's 0.03125 is written 3.13 on the page
            self.assertIn(f'to {100 * measured[app_name]["allowlist_plus_frozen"]["benign_fpr"]:.1f}', page)
        quoted = r"""'([^']*)'|"([^"]*)\""""
        shown = [" ".join(one or two for one, two in re.findall(quoted, lines))
                 for lines in re.findall(r"\[([^\]]*)\]", labels)]
        for compared in re.findall(r'layer\.displayName === "([^"]*)"', script):
            self.assertIn(compared, shown)  # a renamed label must not lose its position offset
        for invented in ("aggregateRating", "PreOrder", '"@type": "Product"'):
            self.assertNotIn(invented, page)
        for old in ("0.35% FP", "2.07%", "0 / 94"):
            self.assertNotIn(old, page)


if __name__ == "__main__":
    unittest.main()
