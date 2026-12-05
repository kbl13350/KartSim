import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from serve import LEGACY_TRACKS, byte_range, make_handler, section_payload, runtime_section_payload


class RangeTests(unittest.TestCase):
    def test_regular_open_and_suffix_ranges(self):
        self.assertEqual(byte_range(None, 10), (0, 9, False))
        self.assertEqual(byte_range("bytes=2-4", 10), (2, 4, True))
        self.assertEqual(byte_range("bytes=8-99", 10), (8, 9, True))
        self.assertEqual(byte_range("bytes=8-", 10), (8, 9, True))
        self.assertEqual(byte_range("bytes=-3", 10), (7, 9, True))

    def test_reject_invalid_or_multiple_ranges(self):
        for header in ("bytes=", "bytes=-", "bytes=-0", "bytes=12-", "bytes=5-3", "bytes=0-2,5-7"):
            with self.subTest(header=header), self.assertRaises(ValueError):
                byte_range(header, 10)


class ServerTests(unittest.TestCase):
    def test_only_generated_javascript_chunks_are_served(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bundle = root / "build" / "viewer.js"
            chunks = bundle.parent / "chunks"
            chunks.mkdir(parents=True)
            (chunks / "viewer-resources-ABC123.js").write_bytes(b"export const ready = true;")
            (chunks / "private.txt").write_bytes(b"not a browser chunk")
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(root, bundle, {}))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(base + "/chunks/viewer-resources-ABC123.js") as response:
                    self.assertEqual(response.read(), b"export const ready = true;")
                    self.assertIn("javascript", response.headers["Content-Type"])
                for route in ("/chunks/private.txt", "/chunks/%2e%2e/viewer.js", "/chunks/missing.js"):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(base + route)
                    self.assertEqual(error.exception.code, 404)
            finally:
                server.shutdown(); server.server_close(); thread.join()

    def test_picker_previews_are_read_only_with_reverse_fallback_and_placeholder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            images = root / "webclone" / "rl" / "track-img"
            images.mkdir(parents=True)
            preview = images / "beach_R04.png"
            preview.write_bytes(b"original-preview")
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(root, root / "bundle.js", {}))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                for track in ("beach_R04", "BEACH_R04_rvs"):
                    with urlopen(base + f"/img/{track}") as response:
                        self.assertEqual(response.headers["Content-Type"], "image/png")
                        self.assertEqual(response.read(), b"original-preview")
                with urlopen(base + "/img/no_preview_R01") as response:
                    self.assertEqual(response.headers["Content-Type"], "image/svg+xml")
                    self.assertIn(b"No preview", response.read())
                with urlopen(Request(base + "/img/no_preview_R01", method="HEAD")) as response:
                    self.assertEqual(response.read(), b"")
                    self.assertGreater(int(response.headers["Content-Length"]), 0)
                for route in ("/img/%2e%2e/serve.py", "/img/beach_R04.png", "/img/a%2Fb"):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(base + route)
                    self.assertEqual(error.exception.code, 404)
                self.assertEqual(list(images.iterdir()), [preview])
                self.assertEqual(preview.read_bytes(), b"original-preview")
            finally:
                server.shutdown(); server.server_close(); thread.join()

    def test_virtual_wall_api_saves_lists_and_reloads(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(root, root / "bundle.js", {}))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            body = json.dumps({"track": "village_I04", "name": "short cut",
                               "walls": [{"id": "w1", "a": [1, 2, 3], "b": [1, 2, 8],
                                          "height": 1.5, "thickness": 0.2}]}).encode()
            try:
                with urlopen(Request(base + "/api/virtual-walls?track=village_I04", data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")) as response:
                    saved = json.loads(response.read())
                self.assertEqual(saved["mapId"], "village_I04-vw-short-cut")
                self.assertEqual(saved["count"], 1)
                path = root / "webclone" / "rl" / "virtual-walls" / "village_I04-vw-short-cut.json"
                self.assertEqual(json.loads(path.read_text("utf-8"))["name"], "short cut")

                with urlopen(base + "/api/virtual-walls?track=village_I04") as response:
                    listing = json.loads(response.read())
                self.assertEqual([entry["id"] for entry in listing["maps"]], ["village_I04-vw-short-cut"])
                self.assertEqual(listing["maps"][0]["count"], 1)

                with urlopen(base + "/api/virtual-walls?track=village_I04&id=village_I04-vw-short-cut") as response:
                    document = json.loads(response.read())
                self.assertEqual(document["walls"][0]["height"], 1.5)

                chinese = json.dumps({"track": "village_I04", "name": "近道",
                                      "walls": [{"a": [1, 2, 3], "b": [1, 2, 8]}]}).encode()
                with urlopen(Request(base + "/api/virtual-walls?track=village_I04", data=chinese,
                                     headers={"Content-Type": "application/json"}, method="POST")) as response:
                    saved = json.loads(response.read())
                self.assertRegex(saved["mapId"], r"^village_I04-vw-w[0-9a-z]+$")
                for suffix in ("?track=village_I04&id=..%2Fsecret",
                               "?track=village_I04&id=mine_R01-vw-other"):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(base + "/api/virtual-walls" + suffix)
                    self.assertEqual(error.exception.code, 404)
            finally:
                server.shutdown(); server.server_close(); thread.join()

    def test_runtime_source_does_not_need_or_rewrite_a_base_export(self):
        for track in ("ice_I01", "village_R03", "arbitrary_R999", "village_R03_rvs"):
            with self.subTest(track=track):
                self.assertEqual(json.loads(runtime_section_payload(track)),
                                 {"track": track, "source": "runtime"})
        with self.assertRaises(ValueError):
            runtime_section_payload("../unsupported")

    def test_range_reads_path_boundaries_and_post_rejection(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            site = root / "webclone" / "site" / "p3553"
            site.mkdir(parents=True)
            resource = site / "sample.rho"
            resource.write_bytes(b"0123456789")
            secret = root / "webclone" / "site" / "secret.txt"
            secret.write_text("outside allowed routes", encoding="utf-8")
            sections = {track: json.dumps({"track": track, "segments": []}).encode()
                        for track in LEGACY_TRACKS}
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(root, root / "bundle.js", sections))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(Request(base + "/p3553/sample.rho", headers={"Range": "bytes=2-5"})) as response:
                    self.assertEqual(response.status, 206)
                    self.assertEqual(response.headers["Content-Range"], "bytes 2-5/10")
                    self.assertEqual(response.read(), b"2345")
                with urlopen(base + "/api/sections") as response:
                    self.assertEqual(response.read(), sections["beach_R04"])
                for track in LEGACY_TRACKS:
                    with urlopen(base + f"/api/sections?track={track}") as response:
                        self.assertEqual(response.read(), sections[track])
                with urlopen(base + "/api/tracks") as response:
                    catalog = json.load(response)
                    self.assertEqual(catalog["defaultTrack"], "beach_R04")
                    self.assertEqual(catalog["discovery"], "native-resource-library")
                    self.assertEqual(catalog["referenceTracks"], list(LEGACY_TRACKS))
                with urlopen(base + "/api/sections?track=other_R01") as response:
                    self.assertEqual(json.load(response), {"track": "other_R01", "source": "runtime"})
                for route, status in (("/p3553/%2e%2e/secret.txt", 404), ("/serve.py", 404),
                                      ("/api/sections?track=bad%2Ftrack", 404),
                                      ("/api/sections?track=../../secret", 404)):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(base + route)
                    self.assertEqual(error.exception.code, status)
                with self.assertRaises(HTTPError) as error:
                    urlopen(Request(base + "/api/sections", data=b"change", method="POST"))
                self.assertEqual(error.exception.code, 501)
                self.assertEqual(resource.read_bytes(), b"0123456789")
            finally:
                server.shutdown()
                server.server_close()
                thread.join()

    def test_reject_invalid_exports_without_generating_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "other.json"
            path.write_text(json.dumps({"track": "../other_R01", "status": "ok"}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "valid track"):
                section_payload(path)
            self.assertEqual([p.name for p in Path(folder).iterdir()], ["other.json"])

    def test_supported_exports_and_override_map_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sections.json"
            for track in (*LEGACY_TRACKS, "arbitrary_R999"):
                path.write_text(json.dumps({"track": track, "status": "ok", "startSegment": "S001",
                                           "segments": [{}], "surfacePartition": {"patches": [{}]},
                                           "edges": [], "audit": {}}), encoding="utf-8")
                self.assertEqual(json.loads(section_payload(path, track))["track"], track)
                with self.assertRaises(ValueError):
                    section_payload(path, "other_R01")


if __name__ == "__main__":
    unittest.main()
