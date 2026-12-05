"""Regression tests for kart selection. Run with python webclone/rl/test_panel_kart.py."""
import threading
import tempfile
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import newmap
import panel


class KartImageHttpTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "1587.webp").write_bytes(b"native-kart-card")
        self.enterContext(patch.object(panel, "KART_IMG", self.root))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), panel.Handler)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.enterContext(patch.object(panel, "OWN_ORIGINS", {self.base}))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_native_kart_card_route(self):
        with urllib.request.urlopen(self.base + "/kart-img/1587.webp", timeout=3) as response:
            self.assertEqual(response.read(), b"native-kart-card")
            self.assertEqual(response.headers["Content-Type"], "image/webp")
        for path in ("/kart-img/404.webp", "/kart-img/%2e%2e/1587.webp", "/kart-img/1587.png"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(self.base + path, timeout=3)
            self.assertEqual(caught.exception.code, 404)


class PanelKartTest(unittest.TestCase):
    track = "village_R01"
    kart = 1430
    row = {"track": track, "name": "测试赛道", "laps": 3, "gameType": "speed"}

    def assert_seeded_call(self, run, expected):
        run.assert_called_once()
        args = run.call_args.args
        self.assertEqual(args[:-2], expected)
        self.assertEqual(args[-2], "--seed")
        self.assertTrue(args[-1].isdigit())
        self.assertLessEqual(int(args[-1]), 999_999)

    def setUp(self):
        self.enterContext(patch.object(panel.farm, "LOCAL_ONLY", False))
        for name, value in [
            ("tracks", [self.row]),
            ("hub_data", {"jobs": {}, "workers": {"worker": {}}}),
            ("karts", [{"id": 0, "name": "练习车"}, {"id": self.kart, "name": "测试车"}]),
            ("borrowable", [{"id": 0}]),
        ]:
            self.enterContext(patch.object(panel, name, return_value=value))

    def test_equal_replay_times_do_not_mix(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(newmap, "GHOSTS", Path(folder)):
            legacy = f"{self.track}_AI_123456.ksv"
            other = f"{self.track}_AI-k{self.kart}_123456.ksv"
            for name in (legacy, other, f"{self.track}_AI_bad.ksv"):
                (Path(folder) / name).touch()
            with patch.object(panel, "own_recording", return_value=("none", None, None)), \
                    patch.object(newmap, "game_recording", return_value=(None, [])):
                self.assertEqual([r["file"] for r in panel.detail(self.track)["replays"]], [legacy])
                self.assertEqual([r["file"] for r in panel.detail(self.track, self.kart)["replays"]], [other])
                self.assertEqual(panel.detail(self.track, 42)["replays"], [])
            self.assertIsNone(panel.trace(self.track, legacy, self.kart))
            self.assertIsNone(panel.trace(self.track, other))

    def test_actions_use_selected_kart_and_allow_donor_zero(self):
        with patch.object(panel, "run") as run:
            panel.act({"action": "install", "track": self.track, "kart": self.kart})
            run.assert_called_once_with("install", self.track, "--kart", str(self.kart))
            run.reset_mock()
            body = {"action": "next", "track": self.track, "machine": "worker", "kart": self.kart, "hours": 2}
            panel.act({**body, "borrow": 0})
            self.assert_seeded_call(run, ("next", self.track, "worker", "2", "--kart", str(self.kart), "--borrow-kart", "0"))
            run.reset_mock()
            panel.act({**body, "borrow": None})
            self.assert_seeded_call(run, ("next", self.track, "worker", "2", "--kart", str(self.kart)))

    def test_map_training_filters_union_all_karts_without_mixing_scores(self):
        names = [self.track, "other_map", "unfinished_map", "replay_map", "driver_map", "untouched_map"]
        maps = [{**self.row, "track": name, "trainable": True, "blockers": []} for name in names]
        jobs = [
            {"name": "own", "map": self.track, "kart": 0, "machine": "worker", "best": 100,
             "hours": 1, "active": False, "oldRules": False},
            {"name": "other", "map": "OTHER_MAP", "kart": self.kart, "machine": "worker", "best": 90,
             "hours": 1, "active": True, "oldRules": False},
            {"name": "unfinished", "map": "unfinished_map", "kart": self.kart, "machine": "worker", "best": None,
             "hours": 1, "active": False, "oldRules": False},
        ]
        for name, value in [("jobs", jobs), ("race_tracks", maps), ("own_records", {}),
                            ("hub_data", {"jobs": {}, "workers": {}}), ("saved_driver_maps", {"driver_map"}),
                            ("verified_drivers", {}), ("live_status", None), ("listening", False), ("lan_address", "127.0.0.1")]:
            self.enterContext(patch.object(panel, name, return_value=value))
        self.enterContext(patch.object(newmap, "maps", return_value=maps))
        self.enterContext(patch.object(newmap, "replays",
                                       side_effect=lambda kart=0, *args, **kwargs:
                                       [(Path("replay.ksv"), "replay_map", 80000)] if kart is None else []))
        for kart in (0, self.kart, 999):
            cards = {row["track"]: row for row in panel.overview(kart)["maps"]}
            self.assertEqual({name for name, row in cards.items() if row["trainedAny"]}, set(names[:-1]))
            self.assertEqual({name for name, row in cards.items() if row["activeAny"]}, {"other_map"})
            self.assertEqual(cards[self.track]["best"], 100 if kart == 0 else None)
            self.assertEqual(cards["other_map"]["best"], 90 if kart == self.kart else None)
            self.assertEqual(cards["other_map"]["active"], kart == self.kart)

    def test_replay_union_includes_all_karts_and_excludes_diagnostic_and_malformed_files(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(newmap, "GHOSTS", Path(folder)):
            names = [f"{self.track}_AI_100000.ksv", f"{self.track}_AI-k{self.kart}_90000.ksv",
                     "item_map_AI-k1636_80000.ksv", "item_map_AI-probe-k1636_70000.ksv", "item_map_AI_bad.ksv"]
            for name in names:
                (Path(folder) / name).touch()
            self.assertEqual({path.name for path, _, _ in newmap.replays(None, race=None)}, set(names[:3]))
            self.assertEqual([path.name for path, _, _ in newmap.replays(0)], names[:1])
            self.assertEqual([path.name for path, _, _ in newmap.replays(self.kart)], names[1:2])

    def test_next_can_select_latest_first_run(self):
        with patch.object(panel.newmap, "latest_first_job", return_value="r01-s1-new"), \
                patch.object(panel, "run") as run:
            body = {"action": "next", "track": self.track, "machine": "worker", "kart": self.kart,
                    "hours": 2, "fromFirst": "r01-s1-new"}
            panel.act(body)
            self.assert_seeded_call(run, ("next", self.track, "worker", "2", "--kart", str(self.kart),
                                          "--from-first", "r01-s1-new"))

    def test_reject_stale_latest_first_selection(self):
        with patch.object(panel.newmap, "latest_first_job", return_value="r01-s1-new"), \
                patch.object(panel, "run") as run:
            body = {"action": "next", "track": self.track, "machine": "worker", "kart": self.kart,
                    "hours": 2, "fromFirst": "r01-s1-old"}
            result = panel.act(body)
            self.assertFalse(result["ok"])
            run.assert_not_called()


class KartGenerationMetadataTest(unittest.TestCase):
    def test_kart_payload_carries_catalog_engine_grade(self):
        rows = {row["name"]: row for row in panel.karts()}
        self.assertEqual(rows["练习用卡丁车 V1"]["grade"], 8)
        self.assertIsNone(rows["练习用卡丁车 V1"]["rarity"])
        self.assertEqual(rows["疾影 迅"]["grade"], 9)
        self.assertEqual(rows["尖锋 SR-R"]["grade"], 2)
        self.assertEqual(rows["尖锋 SR-R"]["rarity"], 2)
        self.assertEqual(rows["尖锋 SR-R"]["type"], 2)
        self.assertEqual(rows["博特 Z7+"]["grade"], 3)


if __name__ == "__main__":
    unittest.main()
