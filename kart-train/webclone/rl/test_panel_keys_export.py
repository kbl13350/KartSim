"""The best model's fingering export: one faithful race, sent as the live page's per-tick key file."""
import hashlib
import json
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import panel

KEYS = {"up": True, "down": False, "left": False, "right": False, "drift": False, "boost": False, "exceed": False}


def trajectory(state="finished", track="village_R01", repeat=2):
    ticks = [{"tick": i, "timeMs": i * 16, "action": 3, "keys": dict(KEYS),
              "edges": [] if i else [{"action": 2, "down": True}], "state": [0.5] * 10 + [3]} for i in range(4)]
    return {"format": "kart-ai-live-trajectory-v1", "source": "training-model", "exportedAt": "2026-12-04T00:00:00.000Z",
            "conversion": {"sourceConfiguration": {"track": track, "kart": 1587, "region": "国服", "speed": 7,
                                                   "resourceVersion": "p3553", "personalNitro": True, "startSlot": 0}},
            "model": {"job": "probe", "trainingSeconds": 0, "driverSha256": "d" * 64, "finished": state == "finished"},
            "environment": {"tuning": {"mass": 100}, "rules": {}},
            "race": {"trackId": track, "trackName": "城镇 高速公路", "kart": {"itemId": 1587, "name": "车型 1587"},
                     "flyingPet": {"equipped": False, "itemId": None}, "laps": 2, "repeat": repeat, "mode": "个人",
                     "speedVersion": "国服", "speedTier": "标准", "raceMs": 95616, "ticks": len(ticks), "state": state,
                     "notes": []},
            "timing": {"tickMs": 16, "repeat": repeat, "actionGranularity": "per-physics-tick"},
            "start": [0.25] * 11, "ticks": ticks}


class KeysExportTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runs = self.root / "runs"
        self.job = "village_R01-x-k1587-13"
        folder = self.runs / self.job
        folder.mkdir(parents=True)
        self.model = b"best checkpoint\x00\xff"
        (folder / "best.pt").write_bytes(self.model)
        (folder / "log.txt").write_text("RACE round=20 hours=0.1 finished 95.62 s | best=95.621\n", "utf-8")
        self.row = {"name": self.job, "map": "village_R01", "kart": 1587, "mode": "个人", "speedVersion": "国服",
                    "speedTier": "标准"}
        self.result, self.commands, self.drivers = trajectory(), [], []
        self.enterContext(patch.object(panel.farm, "RUNS", self.runs))
        self.enterContext(patch.object(panel.config, "LOCAL", self.root / "local"))
        self.enterContext(patch.object(panel, "hub_data", return_value={"jobs": {self.job: {
            "args": ["--map", "village_R01", "--kart", "1587"]}}}))
        self.enterContext(patch.object(panel, "jobs", side_effect=lambda data: [self.row]))
        self.enterContext(patch.object(panel, "job_best_seconds", return_value=95.621))
        self.enterContext(patch.object(panel.newmap, "find_map", return_value={"laps": 2}))
        self.enterContext(patch.object(panel.newmap, "maps", return_value=[{"track": "village_R01", "name": "城镇 高速公路"}]))
        self.enterContext(patch.object(panel, "export_task_driver", side_effect=self.export_driver))
        self.enterContext(patch.object(panel.subprocess, "run", side_effect=self.probe))

    def export_driver(self, model, out, track, name, laps, kart, source, seconds, race):
        self.drivers.append({"model": Path(model).read_bytes(), "track": track, "name": name, "laps": laps,
                             "kart": kart, "source": source, "seconds": seconds, "race": race})
        Path(out).write_text("{}", "utf-8")

    def probe(self, command, **options):
        self.commands.append(command)
        if self.result is not None:
            Path(command[command.index("--trajectory") + 1]).write_text(json.dumps(self.result), "utf-8")
        return subprocess.CompletedProcess(command, 0 if self.result is not None else 1, "", "probe failed")

    def test_best_model_is_driven_once_and_returned_in_the_live_format(self):
        data, filename = panel.keys_export(self.job)
        exported = json.loads(data)
        self.assertEqual(filename, "village_R01_k1587_NoFly_95.616.json")
        self.assertEqual(exported["format"], "kart-ai-live-trajectory-v1")
        self.assertEqual(exported["ticks"], self.result["ticks"])
        self.assertEqual(exported["start"], self.result["start"])
        self.assertEqual(exported["model"]["job"], self.job)
        self.assertEqual(exported["model"]["checkpoint"], "best.pt")
        self.assertEqual(exported["model"]["checkpointSha256"], hashlib.sha256(self.model).hexdigest())
        self.assertEqual(exported["model"]["trainingSeconds"], 95.621)
        self.assertIn("城镇 高速公路", data.decode("utf-8"), "Chinese names stay readable, not \\u escapes")
        # The same faithful single-kart race as the best-score replay, on a copy of the checkpoint.
        command = self.commands[0]
        for flag in ("--faithful", "--no-collisions", "--no-slipstream", "--no-catchup", "--trajectory"):
            self.assertIn(flag, command)
        self.assertEqual(command[command.index("--racers") + 1], "1")
        self.assertEqual(self.drivers[0]["model"], self.model)
        self.assertEqual((self.drivers[0]["track"], self.drivers[0]["kart"], self.drivers[0]["source"],
                          self.drivers[0]["laps"]), ("village_R01", 1587, self.job, 2))
        self.assertEqual(list((self.root / "local").iterdir()), [], "the scratch folder is removed")

    def test_nondefault_frequency_is_marked_in_the_filename(self):
        self.result = trajectory(repeat=4)
        self.assertEqual(panel.keys_export(self.job)[1], "village_R01_k1587_NoFly_95.616_rpt4.json")

    def test_unfinished_or_foreign_races_are_not_handed_out(self):
        self.result = trajectory(state="stuck")
        with self.assertRaisesRegex(ValueError, "没有跑完"):
            panel.keys_export(self.job)
        self.result = trajectory(track="forest_I01")
        with self.assertRaisesRegex(RuntimeError, "格式不对"):
            panel.keys_export(self.job)
        self.result = None
        with self.assertRaisesRegex(RuntimeError, "没有生成成功"):
            panel.keys_export(self.job)

    def test_every_exported_file_is_a_standard_file(self):
        exported = json.loads(panel.keys_export(self.job)[0])
        self.assertEqual(panel.fingering.standard_problems(exported), [])
        self.assertEqual(panel.fingering.ranking_problems(exported), [], "ready for the game's AI 榜 as it is")
        # A probe that wrote something else (an older bundle, say) is not passed on as if it were one.
        for broken in ("conversion", "edges"):
            self.result = trajectory()
            if broken == "conversion":
                del self.result["conversion"]
            else:
                del self.result["ticks"][2]["edges"]
            with self.assertRaisesRegex(RuntimeError, "不符合指法标准"):
                panel.keys_export(self.job)

    def test_a_virtual_training_map_is_exported_as_its_base_track(self):
        # Air walls exist only in training: the file names the track the game has, and the training map beside it.
        virtual = "village_R01-vw-inner"
        self.row["map"] = virtual
        self.result = trajectory(track="village_R01")
        self.result["race"]["trainingMap"] = virtual
        exported = json.loads(panel.keys_export(self.job)[0])
        self.assertEqual((exported["race"]["trackId"], exported["race"]["trainingMap"]), ("village_R01", virtual))
        self.result = trajectory(track="forest_I01")
        with self.assertRaisesRegex(RuntimeError, "格式不对"):
            panel.keys_export(self.job)

    def test_unknown_jobs_and_missing_best_models_are_rejected_before_any_race(self):
        with self.assertRaises(FileNotFoundError):
            panel.keys_export("no-such-job")
        (self.runs / self.job / "best.pt").unlink()
        with self.assertRaises(FileNotFoundError):
            panel.keys_export(self.job)
        with self.assertRaises(ValueError):
            panel.keys_export(None)
        self.assertEqual(self.commands, [])

    def test_only_one_export_runs_at_a_time(self):
        self.assertTrue(panel.KEYS_LOCK.acquire(blocking=False))
        try:
            with self.assertRaises(panel.KeysExportBusy):
                panel.keys_export(self.job)
        finally:
            panel.KEYS_LOCK.release()
        self.assertEqual(self.commands, [])
        panel.keys_export(self.job)  # the lock is free again afterwards

    def test_http_download_and_error_statuses(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), panel.Handler)
        base = f"http://127.0.0.1:{server.server_port}"
        self.enterContext(patch.object(panel, "OWN_ORIGINS", {base}))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join()))
        with urllib.request.urlopen(f"{base}/api/keys-export?job={self.job}", timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Content-Type"], "application/json; charset=utf-8")
            self.assertEqual(response.headers["Content-Disposition"],
                             'attachment; filename="village_R01_k1587_NoFly_95.616.json"')
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            body = response.read()
            self.assertEqual(response.headers["Content-Length"], str(len(body)))
            self.assertEqual(json.loads(body)["race"]["state"], "finished")
        for query, status in (("job=no-such-job", 404), ("", 404)):
            with self.subTest(query=query), self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(f"{base}/api/keys-export?{query}", timeout=5)
            self.assertEqual(caught.exception.code, status)
            caught.exception.close()
        self.result = trajectory(state="fell")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(f"{base}/api/keys-export?job={self.job}", timeout=5)
        self.assertEqual(caught.exception.code, 400)
        self.assertIn("没有跑完", json.loads(caught.exception.read())["error"])
        caught.exception.close()
        self.assertTrue(panel.KEYS_LOCK.acquire(blocking=False))
        try:
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(f"{base}/api/keys-export?job={self.job}", timeout=5)
            self.assertEqual(caught.exception.code, 409)
            caught.exception.close()
        finally:
            panel.KEYS_LOCK.release()



class FingeringFileTest(unittest.TestCase):
    """The panel's 指法 tab: what a chosen file is, and the standard / slimmed file made from it."""

    def legacy(self):
        data = trajectory()
        del data["conversion"]
        for tick in data["ticks"]:
            del tick["edges"]
        return data

    def test_reports_a_standard_file_and_the_size_of_its_core(self):
        payload = json.dumps(trajectory(), ensure_ascii=False).encode("utf-8")
        report, filename, note = panel.fingering_file(payload, "check")
        self.assertIsNone(filename)
        self.assertIsNone(note)
        self.assertEqual((report["standard"], report["ranked"], report["ticks"], report["events"]), (True, True, 4, 1))
        self.assertLess(report["coreBytes"], len(payload))
        self.assertTrue(report["dualBoostAuto"], "an export without race.dualBoostAuto counts on the automatic dual booster")

    def test_upgrades_an_older_export_into_a_download(self):
        payload = json.dumps(self.legacy(), ensure_ascii=False).encode("utf-8")
        report, _, _ = panel.fingering_file(payload, "check")
        self.assertEqual((report["standard"], report["upgradable"]), (False, True))
        with patch.object(panel.fingering_sim, "dual_boost_taps", side_effect=self.taps):
            data, filename, note = panel.fingering_file(payload, "standard")
            core, core_name, _ = panel.fingering_file(payload, "core")
        self.assertEqual(filename, "village_R01_k1587_NoFly_95.616-标准.json")
        upgraded = json.loads(data)
        # Recorded with the automatic dual booster: the download has the booster-key taps, and the panel says so.
        self.assertEqual(len(self.tapped), 2)
        self.assertEqual(panel.fingering.standard_problems(self.tapped[0]), [], "the converter is handed the upgraded file")
        self.assertRegex(note, "补了 1 次氮气键点按.*95.616 秒")
        self.assertIs(upgraded["race"]["dualBoostAuto"], False)
        self.assertEqual(upgraded["ticks"][1]["edges"], [{"action": 5, "down": True}, {"action": 5, "down": False}])
        self.assertEqual(panel.fingering.ranking_problems(upgraded, len(data)), [])
        self.assertEqual(upgraded["ticks"][0]["edges"], [{"action": 2, "down": True}])
        self.assertEqual(upgraded["start"], trajectory()["start"], "the diagnostic extensions stay")
        self.assertEqual(core_name, "village_R01_k1587_NoFly_95.616-精简.json")
        self.assertEqual(list(json.loads(core)), ["format", "physicsVersion", "timing", "conversion", "race", "ticks"])
        self.assertEqual(json.loads(core)["ticks"][1]["edges"], upgraded["ticks"][1]["edges"], "the slimmed file has the taps too")

    def taps(self, data):
        """Stands in for the replay in the training environment (fingering_sim.dual_boost_taps)."""
        self.tapped = [*getattr(self, "tapped", []), data]
        ticks = [dict(tick) for tick in data["ticks"]]
        ticks[1]["edges"] = [{"action": 5, "down": True}, {"action": 5, "down": False}, *ticks[1]["edges"]]
        return ({**data, "race": {**data["race"], "dualBoostAuto": False, "dualBoostTaps": 1}, "ticks": ticks},
                {"taps": 1, "ticks": len(ticks), "state": "finished", "raceMs": 95616, "strayedAtTick": -1})

    def test_a_file_under_the_ranking_rule_is_handed_out_as_it_is(self):
        source = trajectory()
        source["race"]["dualBoostAuto"] = False
        payload = json.dumps(source, ensure_ascii=False).encode("utf-8")
        with patch.object(panel.fingering_sim, "dual_boost_taps", side_effect=AssertionError("nothing to replay")):
            data, _, note = panel.fingering_file(payload, "core")
        self.assertEqual(note, "")
        self.assertEqual(json.loads(data)["ticks"][0]["edges"], [{"action": 2, "down": True}])

    def test_says_why_when_the_taps_cannot_be_written(self):
        payload = json.dumps(trajectory(), ensure_ascii=False).encode("utf-8")
        for error in (ValueError("第 12 帧（0.18 秒）起，补上按键后的走线和原来不一样"), RuntimeError("找不到 Node.js。")):
            with patch.object(panel.fingering_sim, "dual_boost_taps", side_effect=error):
                with self.assertRaisesRegex(ValueError, str(error)[:8]):
                    panel.fingering_file(payload, "standard")

    def test_refuses_what_is_not_a_fingering_file(self):
        self.assertEqual(panel.fingering_file(b'{"format":"kart-ai-actions-v1"}', "check")[0]["fingering"], False)
        for payload, message in ((b"", "为空"), (b"\xff\xfe", "UTF-8"), (b'{"format":"kart-ai-actions-v1"}', "请选择指法")):
            with self.assertRaisesRegex(ValueError, message):
                panel.fingering_file(payload, "standard")


if __name__ == "__main__":
    unittest.main()
