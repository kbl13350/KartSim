"""Replay catalog and race payload routes served by the training panel."""
import gzip
import json
import threading
import unittest
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import panel
from replay_library import ReplayLibrary


def sample_replay():
    columns = ("x,y,z,rightX,rightY,rightZ,upX,upY,upZ,forwardX,forwardY,forwardZ,"
        "kmh,distance,lap,wall,boost,vx,vy,vz,steering,motorcyclePresentation,wheel0,wheel1,wheel2,wheel3,"
        "rawSteer,tireTransient,boosterState,forwardSpeed,instantAccelerationActive,landingSequence,"
        "collisionSequence,collisionStrength,visualScaleMode,dualMode,scaleX,scaleY,scaleZ,"
        "draftCharging,draftCharge,draftBurst,draftMultiplier,draftCount,draftCooldownMs,"
        "drifting,dualBoosterState,landingShockStrength").split(",")
    return {"format": "kart-race", "version": 1,
        "metadata": {"track": {"id": "village_R01", "name": "Test", "asset": "track_/village_R01/track.1s"},
            "laps": 2, "tickMs": 16, "ticks": 2, "presentationOffsetMs": 0,
            "kart": {"id": 1587, "name": "K1587", "chargeBoostBySpeed": 350},
            "rules": {"collisions": False, "slipstream": {"enabled": False, "chargeMs": 2500, "cooldownMs": 3000}}},
        "participants": [{"slot": 0, "id": "one", "name": "Driver"}],
        "state": {"columns": columns},
        "frames": [{"tick": n, "cars": [[0] * 48]} for n in (0, 2)],
        "standings": [{"slot": 0, "rank": 1, "outcome": "finished", "raceMs": 32}], "events": []}


class PanelReplayRouteTest(unittest.TestCase):
    def setUp(self):
        node = panel.replay_node()
        if not node:
            self.skipTest("Node.js is required to validate replay files")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        library_dir = root / "replays"
        library_dir.mkdir()
        (library_dir / "sample.json").write_text(json.dumps(sample_replay()), encoding="utf-8")
        (root / "private.json").write_text(json.dumps(sample_replay()), encoding="utf-8")
        self.replay = sample_replay()
        self.library = ReplayLibrary(library_dir, node)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), panel.Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.shutdown)
        origins = panel.OWN_ORIGINS
        panel.OWN_ORIGINS = {f"http://127.0.0.1:{self.port}"}
        self.addCleanup(setattr, panel, "OWN_ORIGINS", origins)
        patcher = patch.object(panel, "replay_library", return_value=self.library)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_catalog_lists_replays_without_exposing_paths(self):
        with urlopen(f"http://127.0.0.1:{self.port}/api/replays") as response:
            data = json.load(response)
        self.assertEqual(len(data["replays"]), 1)
        item = data["replays"][0]
        self.assertEqual(item["name"], "sample")
        self.assertEqual(item["kart"]["id"], 1587)
        self.assertNotIn(self.temp.name, json.dumps(data))

    def test_catalog_keeps_unfinished_solo_results(self):
        partial = sample_replay()
        partial["standings"] = [{"slot": 0, "rank": 1, "outcome": "timeout", "raceMs": None,
                                 "distance": 1234.5, "lap": 1}]
        (self.library.directory / "partial.json").write_text(json.dumps(partial), encoding="utf-8")
        self.assertEqual(len(self.library.catalog()), 2)
        item = next(row for row in self.library.catalog() if row["name"] == "partial")
        self.assertFalse(item["finished"])
        self.assertEqual(item["outcome"], "timeout")
        self.assertEqual(item["distance"], 1234.5)
        self.assertEqual(item["lap"], 1)

    def test_race_route_returns_the_checked_replay_and_rejects_unknown_ids(self):
        ident = next(iter(self.library.files()))
        request = Request(f"http://127.0.0.1:{self.port}/api/race?id={ident}",
                          headers={"Accept-Encoding": "gzip"})
        with urlopen(request) as response:
            self.assertEqual(json.loads(gzip.decompress(response.read())), self.replay)
        with self.assertRaises(HTTPError) as raised:
            urlopen(f"http://127.0.0.1:{self.port}/api/race?id=../private")
        self.assertEqual(raised.exception.code, 404)

    def test_delete_route_removes_replay_and_its_merged_ksv(self):
        replay_path = self.library.directory / "sample.json"
        replay = sample_replay()
        merged_name = "KSV合成-test-merged.ksv"
        replay["metadata"]["replay"] = {"source": "dual-ksv", "mergedKsv": merged_name}
        replay_path.write_text(json.dumps(replay), encoding="utf-8")
        ident = next(iter(self.library.files()))
        with tempfile.TemporaryDirectory() as folder:
            merged_dir = Path(folder)
            merged_path = merged_dir / merged_name
            merged_path.write_bytes(b"merged-ksv")
            with patch.object(panel.spectate, "SPECTATE", merged_dir):
                request = Request(f"http://127.0.0.1:{self.port}/api/replay-delete",
                                  data=json.dumps({"id": ident}).encode(),
                                  headers={"Content-Type": "application/json"})
                with urlopen(request) as response:
                    result = json.load(response)
            self.assertTrue(result["ok"])
            self.assertTrue(result["mergedKsvDeleted"])
        self.assertFalse(replay_path.exists())
        self.assertFalse(merged_path.exists())
        with self.assertRaises(HTTPError) as raised:
            request = Request(f"http://127.0.0.1:{self.port}/api/replay-delete",
                              data=json.dumps({"id": ident}).encode(),
                              headers={"Content-Type": "application/json"})
            urlopen(request)
        self.assertEqual(raised.exception.code, 404)

    def test_panel_serves_the_player_shell_and_stylesheet(self):
        with urlopen(f"http://127.0.0.1:{self.port}/race/") as response:
            self.assertEqual(response.status, 200)
            self.assertIn("AI 比赛观战", response.read().decode("utf-8"))
        with urlopen(f"http://127.0.0.1:{self.port}/race/style.css") as response:
            self.assertEqual(response.status, 200)
            self.assertIn("body.embed-mode", response.read().decode("utf-8"))

    def test_panel_proxies_shared_game_resources_and_the_map_viewer(self):
        for path in ("/__p3553/resources", "/p3553/aaa.pk"):
            with urlopen(f"http://127.0.0.1:{self.port}{path}") as response:
                self.assertEqual(response.status, 200)
                self.assertTrue(response.read(1))
        with urlopen(f"http://127.0.0.1:{self.port}/maps/") as response:
            self.assertEqual(response.status, 200)
            self.assertIn("赛道分段查看器", response.read().decode("utf-8"))
        with urlopen(f"http://127.0.0.1:{self.port}/maps/style.css") as response:
            self.assertEqual(response.status, 200)
            self.assertIn("map-picker", response.read().decode("utf-8"))
        with urlopen(f"http://127.0.0.1:{self.port}/maps/api/sections?track=village_R01") as response:
            self.assertEqual(json.load(response), {"track": "village_R01", "source": "runtime"})
        with urlopen(f"http://127.0.0.1:{self.port}/maps/img/village_R01") as response:
            self.assertEqual(response.headers["Content-Type"], "image/png")
            self.assertTrue(response.read(1))


class PanelReplayMarkupTest(unittest.TestCase):
    def test_panel_keeps_replay_playback_as_a_task_dialog_only(self):
        page = panel.PAGE.read_text(encoding="utf-8")
        self.assertIn('data-view="new"', page)
        self.assertIn('data-view="current"', page)
        self.assertIn('data-view="history"', page)
        self.assertNotIn('data-view="replays"', page)
        self.assertNotIn('id="replaysPage"', page)
        self.assertIn('id="replayDialog"', page)
        self.assertIn('id="replayFrame"', page)
        self.assertIn('data-act="maps-open"', page)
        self.assertIn('<script src="/panel-replays.js"></script>', page)
        source = panel.PAGE_REPLAYS.read_text(encoding="utf-8")
        self.assertIn("&embed=1", source)
        self.assertIn("完赛 ${raceTime(finish / 1000)}", source)
        self.assertIn("未完赛", source)
        self.assertIn("最远", source)
        self.assertIn('data-act="replay-delete"', source)
        self.assertIn("/api/replay-delete", source)
        self.assertIn("if (!confirm(", source)
        self.assertIn('closeReplay()', source)
        self.assertIn('window.open("/maps/", "_blank", "noopener")', source)
        viewer = (panel.config.RACE_VIEWER / "viewer.js").read_text(encoding="utf-8")
        self.assertIn("get('embed') === '1'", viewer)
        self.assertIn("let soundWanted = embedded", viewer)
        self.assertIn("void requestSound()", viewer)
        self.assertIn("未完赛 · 最远", viewer)
        style = panel.RACE_STYLE.read_text(encoding="utf-8")
        self.assertIn("body.embed-mode", style)
        self.assertIn("grid-template-areas:\"play camera sound timeline speed\"", style)
        self.assertIn("body.embed-mode #camera-play", style)
        self.assertIn("body.embed-mode #sound", style)


if __name__ == "__main__":
    unittest.main()
