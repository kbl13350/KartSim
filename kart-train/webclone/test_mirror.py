import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import mirror

GAME = """<!doctype html>
<html><head><title>KartSim</title><script type="module" crossorigin src="/assets/main-1.js"></script></head>
<body><main id="app" aria-label="KartSim"></main></body></html>
"""
OFFICIAL = """<!doctype html>
<html><head><title>KartSim</title><script defer src="/site/site.js"></script></head>
<body><main id="top"><a href="/play/">Play</a></main></body></html>
"""
FILES = {"/assets/main-1.js": 'a("/assets/b.json"); c(`/ui/${d}.json`)', "/assets/b.json": "1", "/sw.js": "1", mirror.RESOURCE_INDEX: json.dumps({"files": []}),
         mirror.ARCHIVE_INDEX: zlib.compress(b"index")}


class GamePageTest(unittest.TestCase):
    """The official site has taken over / of the live site; the mirror needs the game's page, before and after that."""

    def sync(self, pages, fallback=None, stored=None):
        """Runs a sync against a site with these pages: (exit code, the stored index.html, the addresses asked for)."""
        asked = []

        class Site(BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                body = {**FILES, **pages}.get(self.path, fallback)
                self.send_response(200 if body is not None else 404)
                body = (body or "").encode() if not isinstance(body, bytes) else body
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "site" / "index.html"
            page.parent.mkdir()
            if stored is not None:
                page.write_text(stored, "utf-8")
                (Path(folder) / "state.json").write_text(json.dumps(
                    {"refs": [], "done": {"/": {"bytes": len(stored)}}, "failed": {}, "sizes": {}}), "utf-8")
            with patch.object(mirror, "BASE", f"http://127.0.0.1:{server.server_port}"), \
                    patch.object(mirror, "SITE", str(page.parent)), patch.object(mirror, "STATE", os.path.join(folder, "state.json")), \
                    patch.dict(os.environ, {"NO_PROXY": "*", "no_proxy": "*"}), contextlib.redirect_stdout(io.StringIO()):
                code = mirror.discover(2)
            self.assertFalse(page.with_name("index.html.part").exists())
            return code, page.read_text("utf-8") if page.exists() else None, asked

    def test_takes_the_page_at_play(self):
        code, page, asked = self.sync({"/": OFFICIAL, "/play/": GAME})
        self.assertEqual((code, page), (0, GAME))
        self.assertNotIn("/", asked)
        self.assertIn("/assets/b.json", asked, "the page's files are followed as before")
        self.assertEqual(self.sync({"/": OFFICIAL, "/play/index.html": GAME}, fallback=OFFICIAL)[:2], (0, GAME))

    def test_takes_the_page_at_the_root_of_a_site_from_before(self):
        self.assertEqual(self.sync({"/": GAME})[:2], (0, GAME))
        self.assertEqual(self.sync({"/": GAME}, fallback=GAME)[:2], (0, GAME), "an unknown address answers with the game")

    def test_the_official_site_is_not_taken_for_the_game(self):
        self.assertEqual(self.sync({"/": OFFICIAL}, fallback=OFFICIAL)[:2], (1, None))

    def test_a_mirror_that_has_the_games_page_keeps_it_and_one_that_has_the_official_site_gets_it(self):
        older = GAME.replace("main-1", "main-0")
        code, page, asked = self.sync({"/": OFFICIAL, "/play/": GAME}, stored=older)
        self.assertEqual((code, page), (0, older))
        self.assertNotIn("/play/", asked)
        self.assertEqual(self.sync({"/": OFFICIAL, "/play/": GAME}, stored=OFFICIAL)[:2], (0, GAME))


if __name__ == "__main__":
    unittest.main()
