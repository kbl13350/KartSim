import importlib.util
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import appearance
from serve import offline_mock_payload


class AppearanceTest(unittest.TestCase):
    def test_persists_across_readers_and_default_clears_choices(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "local" / "appearance.json"
            self.assertEqual(appearance.load(path), dict(appearance.DEFAULTS))
            chosen = {"character": 3, "paint": 1, "dye": 9}
            appearance.save(chosen, path)
            self.assertEqual(appearance.load(path), {**appearance.DEFAULTS, **chosen})
            appearance.save(dict.fromkeys(appearance.CATEGORIES), path)
            self.assertEqual(appearance.load(path), dict(appearance.DEFAULTS))
            self.assertFalse(list(path.parent.glob("*.tmp")))

    def test_legacy_settings_gain_identity_defaults_and_custom_values_stick(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "appearance.json"
            path.write_text(json.dumps({"character": 2, "paint": None, "dye": None}), "utf-8")
            self.assertEqual(appearance.load(path), {**appearance.DEFAULTS, "character": 2})
            chosen = {"character": 2, "paint": None, "dye": None,
                      "driverName": "  小蓝  ", "keyStyle": "compact"}
            self.assertEqual(appearance.save(chosen, path), {**chosen, "driverName": "小蓝"})
            self.assertEqual(appearance.load(path)["driverName"], "小蓝")
            self.assertEqual(appearance.load(path)["keyStyle"], "compact")

    def test_invalid_choices_never_overwrite_saved_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "appearance.json"
            original = {"character": 2, "paint": None, "dye": None}
            appearance.save(original, path)
            for value in ({}, [], {**original, "character": True}, {**original, "paint": "1"},
                          {**original, "dye": 999999}, {**original, "extra": 1},
                          {**original, "driverName": ""}, {**original, "driverName": "x" * 21},
                          {**original, "driverName": "a\nb"}, {**original, "driverName": 3},
                          {**original, "keyStyle": "neon"}):
                with self.assertRaises(ValueError):
                    appearance.save(value, path)
                self.assertEqual(appearance.load(path), {**appearance.DEFAULTS, **original})

    def test_offline_unlock_is_complete_idempotent_and_preserves_other_items(self):
        original = {"items": [{"category": 3, "itemId": 0, "systemKey": "practiceKart", "quantity": 1},
                              {"category": 1, "itemId": 2, "quantity": 1, "expiresAt": None},
                              {"category": 2, "itemId": 1, "quantity": 1, "expiresAt": 123}]}
        output = json.loads(offline_mock_payload("/api/inventory", json.dumps(original).encode()))
        self.assertEqual(output["items"][:3], original["items"])
        owned = {(row["category"], row["itemId"]) for row in output["items"] if row.get("expiresAt") is None}
        for key, rows in appearance.catalog().items():
            self.assertTrue(all((appearance.CATEGORIES[key], row["id"]) in owned for row in rows))
        count = len(output["items"])
        appearance.unlock_inventory(output)
        self.assertEqual(len(output["items"]), count)
        unchanged = json.loads(offline_mock_payload("/api/account/profile", b'{"equipment":{"itemIds":{"1":2}}}'))
        self.assertEqual(unchanged, {"equipment": {"itemIds": {"1": 2}}})

    def test_panel_write_is_shared_with_independent_game_handler(self):
        import sys
        root = Path(__file__).resolve().parent
        sys.path.insert(0, str(root / "rl"))
        import panel
        spec = importlib.util.spec_from_file_location("appearance_live_server", root / "live" / "serve-live.py")
        live = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(live)
        with tempfile.TemporaryDirectory() as folder, patch.object(appearance, "SETTINGS", Path(folder) / "appearance.json"):
            servers = [ThreadingHTTPServer(("127.0.0.1", 0), handler) for handler in (panel.Handler, live.Handler)]
            for server in servers:
                threading.Thread(target=server.serve_forever, daemon=True).start()
            base, game = [f"http://127.0.0.1:{server.server_port}" for server in servers]
            self.enterContext(patch.object(panel, "OWN_ORIGINS", {base}))
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            def request(url, value=None, origin=None):
                headers = {"Content-Type": "application/json"}
                if origin:
                    headers["Origin"] = origin
                req = urllib.request.Request(url, data=json.dumps(value).encode() if value is not None else None, headers=headers)
                with opener.open(req) as response:
                    return json.load(response)
            try:
                self.assertGreater(len(request(base + "/api/appearance")["catalog"]["character"]), 100)
                choices = {"character": 3, "paint": 1, "dye": 9}
                expected = {**appearance.DEFAULTS, **choices}
                self.assertEqual(request(base + "/api/appearance", choices)["settings"], expected)
                self.assertEqual(request(game + "/ai/appearance")["settings"], expected)
                with self.assertRaises(urllib.error.HTTPError) as error:
                    request(base + "/api/appearance", choices, "https://untrusted.invalid")
                self.assertEqual(error.exception.code, 403)
                with self.assertRaises(urllib.error.HTTPError) as error:
                    request(base + "/api/appearance", {**choices, "paint": -1})
                self.assertEqual(error.exception.code, 400)
                self.assertEqual(request(game + "/ai/appearance")["settings"], expected)
            finally:
                for server in servers:
                    server.shutdown()
                    server.server_close()


if __name__ == "__main__":
    unittest.main()
