"""Multi-KSV upload, merge publication, and download routes."""
import base64
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import panel
import spectate


def sample_race(player_count=16):
    return {
        "format": "kart-race",
        "version": 1,
        "metadata": {
            "track": {"id": "china_R11", "name": "龙行华夏 武当山道之韵", "asset": "track_/china_R11/track.1s"},
            "laps": 1, "tickMs": 100, "ticks": 895, "presentationOffsetMs": 10480,
            "kart": {"id": 1493, "name": "车型 1493", "chargeBoostBySpeed": 350},
            "rules": {"collisions": False, "slipstream": {"enabled": False, "chargeMs": 2500, "cooldownMs": 3000}},
        },
        "participants": [{"slot": slot, "id": f"ksv-{slot + 1}", "name": f"车手 {slot + 1}"}
                         for slot in range(player_count)],
        "standings": [{"slot": slot, "rank": slot + 1, "outcome": "finished",
                       "raceMs": 86141 + slot * 100} for slot in range(player_count)],
    }


class SpectateInputTest(unittest.TestCase):
    def test_rejects_missing_or_invalid_files(self):
        with self.assertRaisesRegex(ValueError, "KSV"):
            spectate._file(None, "一")
        with self.assertRaisesRegex(ValueError, "内容不完整"):
            spectate._file({"name": "bad.ksv", "data": "%%%"}, "一")
        with self.assertRaisesRegex(ValueError, "为空"):
            spectate._file({"name": "empty.ksv", "data": ""}, "一")

    def test_rejects_unknown_payload_shape(self):
        with self.assertRaisesRegex(ValueError, "请求内容无效"):
            spectate.merge_payload([])
        with self.assertRaisesRegex(ValueError, "至少上传一份"):
            spectate.merge_payload({"files": []})

    def test_rejects_invalid_kart_override(self):
        with self.assertRaisesRegex(ValueError, "车型编号"):
            spectate.merge_payload({"files": [{"name": "a.ksv",
                                               "data": base64.b64encode(b"a").decode()}], "kart": -1})


class SpectateEvolutionTest(unittest.TestCase):
    def test_lists_record_breaking_ksv_and_merges_them(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            run = root / "job-a" / "records"
            run.mkdir(parents=True)
            (run / "00020-61.500s.ksv").write_bytes(b"first")
            (run / "00040-60.900s.ksv").write_bytes(b"second")
            (run / ".pending-60.ksv").write_bytes(b"writing")
            (run / "00020-61.500s.json").write_text('{"round": 20, "seconds": 61.5}', encoding="utf-8")
            (run / "00040-60.900s.json").write_text('{"round": 40, "seconds": 60.9}', encoding="utf-8")
            self.enterContext(patch.object(spectate.config, "FARM_RUNS", root))
            self.assertEqual([path.name for path in spectate.evolution_files("job-a")],
                             ["00020-61.500s.ksv", "00040-60.900s.ksv"])
            data = {"jobs": {"job-a": {"args": ["--map", "china_R11"]}}}
            with patch.object(spectate, "merge_payload", return_value={"ok": True}) as merge:
                self.assertEqual(spectate.merge_evolution("job-a", data), {"ok": True})
            files = merge.call_args.args[0]["files"]
            # The newest record comes first: it is the kart the player watches when the race opens.
            self.assertEqual([item["name"] for item in files],
                             ["00040-60.900s.ksv", "00020-61.500s.ksv"])
            self.assertEqual(base64.b64decode(files[1]["data"]), b"first")
            self.assertEqual(merge.call_args.args[0]["players"], ["G1-R40 · 60.90s", "G1-R20 · 61.50s"])
            self.assertEqual(merge.call_args.args[0]["kart"], 0)
            self.assertEqual(merge.call_args.args[0]["kartName"], "练习用卡丁车 V1")

    def test_empty_or_invalid_job_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            self.enterContext(patch.object(spectate.config, "FARM_RUNS", Path(folder)))
            data = {"jobs": {"job-a": {"args": []}}}
            with self.assertRaisesRegex(ValueError, "还没有破纪录"):
                spectate.merge_evolution("job-a", data)
            with self.assertRaisesRegex(ValueError, "任务名无效"):
                spectate.evolution_files("../job")

    def test_lineage_merges_only_same_map_kart_mode_and_speed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            records = {
                "job-a": [("00020-61.500s", 20, 61.5), ("00040-60.900s", 40, 60.9)],
                "job-b": [("00020-62.000s", 20, 62.0)],
                "job-c": [("00020-59.000s", 20, 59.0)],
                "job-d": [("00020-58.000s", 20, 58.0)],
            }
            configs = {"job-a": "", "job-b": "job-a.pt", "job-c": "job-b.pt", "job-d": "job-c.pt"}
            for name, entries in records.items():
                run = root / name
                run.mkdir()
                (run / "config.json").write_text(json.dumps({"init": configs[name]}), encoding="utf-8")
                folder = run / "records"
                folder.mkdir()
                for stem, round_number, seconds in entries:
                    (folder / f"{stem}.ksv").write_bytes(stem.encode())
                    race = "个人 · 国服 · S1" if name == "job-d" else "个人 · 国服 · 标准"
                    (folder / f"{stem}.json").write_text(json.dumps({
                        "round": round_number, "seconds": seconds, "track": "sword_R02-track.1s",
                        "kart": 1587, "race": race}), encoding="utf-8")
            jobs = {
                "job-a": {"args": ["--map", "sword_R02", "--kart", "1587"]},
                "job-b": {"args": ["--map", "sword_R02", "--kart", "1587", "--init", "job-a.pt"]},
                "job-c": {"args": ["--map", "sword_R02", "--kart", "1587", "--init", "job-b.pt"]},
                "job-d": {"args": ["--map", "sword_R02", "--kart", "1587", "--speed-tier", "S1",
                                   "--init", "job-c.pt"]},
            }
            data = {"jobs": jobs}
            self.enterContext(patch.object(spectate.config, "FARM_RUNS", root))
            self.assertEqual(spectate.evolution_chain("job-c", data), ["job-a", "job-b", "job-c"])
            self.assertEqual(spectate.evolution_count("job-c", data), 4)
            self.assertEqual(spectate.evolution_chain("job-d", data), ["job-d"])
            self.assertEqual(spectate.evolution_count("job-d", data), 1)
            with patch.object(spectate, "merge_payload", return_value={"ok": True}) as merge:
                self.assertEqual(spectate.merge_evolution("job-c", data), {"ok": True})
            self.assertEqual([item["name"] for item in merge.call_args.args[0]["files"]], [
                "00020-59.000s.ksv", "00020-62.000s.ksv", "00040-60.900s.ksv", "00020-61.500s.ksv"])
            self.assertEqual(merge.call_args.args[0]["kart"], 1587)
            self.assertTrue(merge.call_args.args[0]["kartName"])
            self.assertEqual(merge.call_args.args[0]["players"], [
                "G3-R20 · 59.00s", "G2-R20 · 62.00s", "G1-R40 · 60.90s", "G1-R20 · 61.50s"])
            # The newest one alone, across the generations of the chain.
            with patch.object(spectate, "merge_payload", return_value={"ok": True}) as merge:
                spectate.merge_evolution("job-c", data, 1)
            self.assertEqual(merge.call_args.args[0]["players"], ["G3-R20 · 59.00s"])
            with patch.object(spectate, "merge_payload", return_value={"ok": True}) as merge:
                spectate.merge_evolution("job-c", data, 2)
            self.assertEqual(merge.call_args.args[0]["players"], ["G3-R20 · 59.00s", "G2-R20 · 62.00s"])
            summary = spectate.evolution_summary("job-c", data)
            self.assertEqual((summary["total"], summary["limit"]), (4, 8))
            self.assertEqual([(row["job"], row["generation"], row["round"], row["seconds"]) for row in summary["recent"]],
                             [("job-c", 3, 20, 59.0), ("job-b", 2, 20, 62.0), ("job-a", 1, 40, 60.9), ("job-a", 1, 20, 61.5)])
            self.assertNotIn("path", summary["recent"][0], "the page gets no folder paths")

    def test_one_race_holds_at_most_the_eight_newest_records(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            run = root / "job-a" / "records"
            run.mkdir(parents=True)
            for index in range(1, 12):  # eleven record-breaking races, each a little faster
                stem = f"{index * 20:05d}-{70 - index:.3f}s"
                (run / f"{stem}.ksv").write_bytes(stem.encode())
                (run / f"{stem}.json").write_text(json.dumps({"round": index * 20, "seconds": 70 - index}), encoding="utf-8")
            self.enterContext(patch.object(spectate.config, "FARM_RUNS", root))
            data = {"jobs": {"job-a": {"args": ["--map", "china_R11"]}}}
            self.assertEqual(spectate.evolution_count("job-a", data), 11, "the button still counts every record")
            with patch.object(spectate, "merge_payload", return_value={"ok": True}) as merge:
                spectate.merge_evolution("job-a", data)
            players = merge.call_args.args[0]["players"]
            self.assertEqual(len(players), 8)
            self.assertEqual((players[0], players[-1]), ("G1-R220 · 59.00s", "G1-R80 · 66.00s"))
            with patch.object(spectate, "merge_payload", return_value={"ok": True}) as merge:
                spectate.merge_evolution("job-a", data, 1)
            self.assertEqual(merge.call_args.args[0]["players"], ["G1-R220 · 59.00s"])
            self.assertEqual(base64.b64decode(merge.call_args.args[0]["files"][0]["data"]), b"00220-59.000s")
            summary = spectate.evolution_summary("job-a", data)
            self.assertEqual((summary["total"], len(summary["recent"])), (11, 8))
            # Never more than eight karts in one race, whatever is asked for.
            for count in (0, 9, 11, -1, 2.0, "8", True, None):
                with self.subTest(count=count), patch.object(spectate, "merge_payload") as merge:
                    with self.assertRaisesRegex(ValueError, "最多同时观看 8 场"):
                        spectate.merge_evolution("job-a", data, count)
                    merge.assert_not_called()

    def test_evolution_rejects_record_from_another_kart(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            run = root / "job-a" / "records"
            run.mkdir(parents=True)
            (run / "00020-61.500s.ksv").write_bytes(b"first")
            (run / "00020-61.500s.json").write_text(json.dumps({
                "round": 20, "seconds": 61.5, "track": "sword_R02", "kart": 999,
                "race": "个人 · 国服 · 标准"}), encoding="utf-8")
            data = {"jobs": {"job-a": {"args": ["--map", "sword_R02", "--kart", "1587"]}}}
            self.enterContext(patch.object(spectate.config, "FARM_RUNS", root))
            with self.assertRaisesRegex(ValueError, "车型"):
                spectate.merge_evolution("job-a", data)


class SpectateMergeTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.spectate_dir = self.root / "spectate"
        self.replays_dir = self.root / "replays"
        self.enterContext(patch.object(spectate, "SPECTATE", self.spectate_dir))
        self.enterContext(patch.object(spectate, "REPLAYS", self.replays_dir))
        self.enterContext(patch.dict(spectate.MERGED, clear=True))
        self.enterContext(patch.object(spectate, "_node", return_value="node"))
        self.enterContext(patch.object(spectate, "bundle", return_value=Path("ksv-merge.mjs")))
        self.enterContext(patch.object(spectate, "inspect_bytes", return_value={"trackName": "china_R11"}))
        self.enterContext(patch.object(spectate, "_map",
                                       return_value={"track": "china_R11", "name": "龙行华夏 武当山道之韵", "laps": 1}))

    def test_merge_writes_ksv_replay_and_download(self):
        race = sample_race(17)

        def fake(command, cwd, timeout, label):
            self.assertEqual(command.count("--input"), 3)
            self.assertEqual(command[command.index("--kart") + 1], "0")
            self.assertEqual(command[command.index("--kart-name") + 1], "练习用卡丁车 V1")
            merged = Path(command[command.index("--ksv") + 1])
            output = Path(command[command.index("--race") + 1])
            summary = Path(command[command.index("--summary") + 1])
            merged.write_bytes(b"merged-ksv")
            output.write_text(json.dumps(race), encoding="utf-8")
            data = {"ok": True, "trackName": "china_R11", "displayName": "龙行华夏 武当山道之韵",
                    "laps": 1, "bestTimeMs": 86141, "durationMs": 89500,
                    "inputs": [
                        {"playerName": "A1", "playerCount": 8,
                         "participants": [{"name": f"A{i + 1}"} for i in range(8)]},
                        {"playerName": "B1", "playerCount": 8,
                         "participants": [{"name": f"B{i + 1}"} for i in range(8)]},
                        {"playerName": "C1", "playerCount": 1,
                         "participants": [{"name": "C1"}]},
                    ],
                    "output": {"players": 17}}
            summary.write_text(json.dumps(data), encoding="utf-8")
            return data

        self.enterContext(patch.object(spectate, "_node_json", side_effect=fake))
        result = spectate.merge_payload({
            "files": [
                {"name": "a.ksv", "data": base64.b64encode(b"first").decode()},
                {"name": "b.ksv", "data": base64.b64encode(b"second").decode()},
                {"name": "c.ksv", "data": base64.b64encode(b"third").decode()},
            ],
            "kart": 0, "kartName": "练习用卡丁车 V1",
        })
        self.assertTrue(result["ok"])
        self.assertEqual(result["replay"]["source"], "dual-ksv")
        self.assertEqual(result["replay"]["participants"], 17)
        self.assertEqual(result["summary"]["displayName"], "龙行华夏 武当山道之韵")
        self.assertEqual(result["summary"]["output"]["players"], 17)
        ksv = self.spectate_dir / result["ksv"]["name"]
        replay = self.replays_dir / f'{result["replay"]["name"]}.json'
        self.assertEqual(ksv.read_bytes(), b"merged-ksv")
        saved = json.loads(replay.read_text("utf-8"))
        self.assertEqual(saved["metadata"]["replay"]["source"], "dual-ksv")
        self.assertEqual(saved["metadata"]["replay"]["mergedKsv"], result["ksv"]["name"])
        path, name = spectate.download(result["ksv"]["id"])
        self.assertEqual((path, name), (ksv, result["ksv"]["name"]))

    def test_same_track_is_checked_by_the_merge_program(self):
        self.enterContext(patch.object(spectate, "inspect_bytes", return_value={"trackName": "china_R11"}))
        self.enterContext(patch.object(spectate, "_node_json",
                                       side_effect=ValueError("两张地图不同：china_R11 / village_R01。")))
        with self.assertRaisesRegex(ValueError, "地图不同"):
            spectate.merge_payload({
                "files": [
                    {"name": "a.ksv", "data": base64.b64encode(b"first").decode()},
                    {"name": "b.ksv", "data": base64.b64encode(b"second").decode()},
                ],
            })

    def test_single_file_is_viewable_without_merging(self):
        race = sample_race(1)

        def fake(command, cwd, timeout, label):
            self.assertEqual(command.count("--input"), 1)
            merged = Path(command[command.index("--ksv") + 1])
            output = Path(command[command.index("--race") + 1])
            summary = Path(command[command.index("--summary") + 1])
            merged.write_bytes(b"single-ksv")
            output.write_text(json.dumps(race), encoding="utf-8")
            data = {"ok": True, "trackName": "china_R11", "displayName": "龙行华夏 武当山道之韵",
                    "laps": 1, "bestTimeMs": 86141, "durationMs": 89500,
                    "inputs": [{"playerName": "A1", "playerCount": 1,
                                "participants": [{"name": "A1"}]}],
                    "output": {"players": 1}}
            summary.write_text(json.dumps(data), encoding="utf-8")
            return data

        self.enterContext(patch.object(spectate, "_node_json", side_effect=fake))
        result = spectate.merge_payload({
            "files": [{"name": "solo.ksv", "data": base64.b64encode(b"solo").decode()}],
        })
        self.assertTrue(result["ok"])
        self.assertEqual(result["replay"]["participants"], 1)
        self.assertTrue(result["replay"]["name"].startswith("KSV回放-"))
        saved = json.loads((self.replays_dir / f'{result["replay"]["name"]}.json').read_text("utf-8"))
        self.assertEqual(saved["metadata"]["replay"]["inputs"], ["solo.ksv"])
        self.assertEqual(saved["metadata"]["replay"]["mergedKsv"], result["ksv"]["name"])


class SpectateHttpTest(unittest.TestCase):
    def setUp(self):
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

    def test_merge_route_returns_replay_and_ksv_link(self):
        result = {"ok": True, "summary": {"displayName": "测试"}, "replay": {"id": "a" * 20},
                  "ksv": {"id": "b" * 20, "name": "merged.ksv", "download": "/api/spectate-ksv?id=" + "b" * 20}}
        request = urllib.request.Request(self.base + "/api/ksv-merge",
                                         data=json.dumps({"files": [{}, {}]}).encode(),
                                         headers={"Content-Type": "application/json"})
        with patch.object(panel.spectate, "merge_payload", return_value=result) as merge:
            with urllib.request.urlopen(request, timeout=3) as response:
                self.assertEqual(json.load(response)["replay"]["id"], "a" * 20)
        merge.assert_called_once()

    def test_merge_route_rejects_foreign_origin_and_busy_lock(self):
        request = urllib.request.Request(self.base + "/api/ksv-merge",
                                         data=b"{}", headers={"Content-Type": "application/json",
                                                              "Origin": "http://evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=3)
        self.assertEqual(caught.exception.code, 403)
        request = urllib.request.Request(self.base + "/api/ksv-merge",
                                         data=b"{}", headers={"Content-Type": "application/json"})
        with panel.SPECTATE_LOCK, self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=3)
        self.assertEqual(caught.exception.code, 409)

    def test_ksv_download_route(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "merged.ksv"
            path.write_bytes(b"merged-ksv")
            with patch.object(panel.spectate, "download", return_value=(path, path.name)):
                with urllib.request.urlopen(self.base + "/api/spectate-ksv?id=" + "c" * 20, timeout=3) as response:
                    self.assertEqual(response.read(), b"merged-ksv")
                    self.assertEqual(response.headers["Content-Disposition"], 'attachment; filename="merged.ksv"')

    def test_evolution_merge_route_uses_the_job_records(self):
        result = {"ok": True, "summary": {"output": {"players": 2}}, "replay": {"id": "d" * 20},
                  "ksv": {"id": "e" * 20, "name": "evolved.ksv"}}
        request = urllib.request.Request(self.base + "/api/evolution-merge",
                                         data=json.dumps({"job": "job-a"}).encode(),
                                         headers={"Content-Type": "application/json"})
        data = {"jobs": {"job-a": {"args": []}}}
        with patch.object(panel, "hub_data", return_value=data), \
                patch.object(panel.spectate, "merge_evolution", return_value=result) as merge:
            with urllib.request.urlopen(request, timeout=3) as response:
                self.assertEqual(json.load(response)["replay"]["id"], "d" * 20)
        merge.assert_called_once_with("job-a", data, 8)  # the newest eight unless the page asks for fewer

    def test_evolution_routes_take_the_number_of_races_to_watch(self):
        data = {"jobs": {"job-a": {"args": []}}}
        request = urllib.request.Request(self.base + "/api/evolution-merge",
                                         data=json.dumps({"job": "job-a", "count": 1}).encode(),
                                         headers={"Content-Type": "application/json"})
        with patch.object(panel, "hub_data", return_value=data), \
                patch.object(panel.spectate, "merge_evolution", return_value={"ok": True}) as merge:
            with urllib.request.urlopen(request, timeout=3) as response:
                self.assertTrue(json.load(response)["ok"])
        merge.assert_called_once_with("job-a", data, 1)
        summary = {"ok": True, "job": "job-a", "total": 11, "limit": 8, "recent": []}
        with patch.object(panel, "hub_data", return_value=data), \
                patch.object(panel.spectate, "evolution_summary", return_value=summary) as listed:
            with urllib.request.urlopen(self.base + "/api/evolution?job=job-a", timeout=3) as response:
                self.assertEqual(json.load(response), summary)
        listed.assert_called_once_with("job-a", data)
        with patch.object(panel, "hub_data", return_value=data), \
                patch.object(panel.spectate, "evolution_summary", side_effect=ValueError("面板不认识这个训练任务。")):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(self.base + "/api/evolution?job=nobody", timeout=3)
            self.assertEqual(caught.exception.code, 400)
            caught.exception.close()

    def test_ksv_library_routes_scan_merge_and_upload(self):
        library = {"ok": True, "folder": "C:/library", "entries": [], "groups": [],
                   "stats": {"files": 0, "valid": 0, "errors": 0, "players": 0, "maps": 0}}
        with patch.object(panel.ksv_library, "scan", return_value=library) as scan:
            with urllib.request.urlopen(self.base + "/api/ksv-library?force=1", timeout=3) as response:
                self.assertEqual(json.load(response)["folder"], "C:/library")
        scan.assert_called_once_with(force=True)

        merge_result = {"ok": True, "summary": {"output": {"players": 2}}, "replay": {"id": "f" * 20},
                        "ksv": {"id": "a" * 20, "name": "library.ksv"}}
        request = urllib.request.Request(self.base + "/api/ksv-library-merge",
                                         data=json.dumps({"track": "beach_R04"}).encode(),
                                         headers={"Content-Type": "application/json"})
        with patch.object(panel.ksv_library, "merge", return_value=merge_result) as merge:
            with urllib.request.urlopen(request, timeout=3) as response:
                self.assertEqual(json.load(response)["replay"]["id"], "f" * 20)
        merge.assert_called_once_with(paths=None, track="beach_R04")

        upload = {"ok": True, "added": 1, "duplicates": 0, "results": []}
        request = urllib.request.Request(self.base + "/api/ksv-library-upload",
                                         data=json.dumps({"files": []}).encode(),
                                         headers={"Content-Type": "application/json"})
        with patch.object(panel.ksv_library, "upload_many", return_value=upload) as upload_many:
            with urllib.request.urlopen(request, timeout=3) as response:
                self.assertEqual(json.load(response)["added"], 1)
        upload_many.assert_called_once_with({"files": []})


class SpectateMarkupTest(unittest.TestCase):
    def test_panel_has_spectate_tab_and_upload_controls(self):
        page = panel.PAGE.read_text("utf-8")
        self.assertIn('data-view="spectate"', page)
        self.assertIn(">赛事观看</button>", page)
        self.assertIn('id="spectatePage"', page)
        self.assertIn('id="spectateFiles"', page)
        self.assertIn('id="spectateFilesInput"', page)
        self.assertIn("一份或多份 KSV", page)
        self.assertIn("合并并观看", page)
        self.assertIn("单份直接观看", page)
        self.assertIn("每份 1–8 位车手", page)
        self.assertIn("合计最多 256 位", page)
        self.assertIn('id="ksvLibrary"', page)
        self.assertIn("KSV 文件库", page)
        self.assertIn('id="ksvLibraryUpload"', page)
        self.assertIn('id="ksvLibraryDedupe"', page)
        self.assertIn('id="ksvMapSort"', page)
        self.assertIn('class="ksvMapList"', page)
        self.assertIn("同名车手在不同录像里分别计数", page)
        self.assertIn("合并本图全部", panel.PAGE_SPECTATE.read_text("utf-8"))
        self.assertIn('<script src="/panel-spectate.js"></script>', page)
        script = panel.PAGE_SPECTATE.read_text("utf-8")
        self.assertIn('"/api/ksv-merge"', script)
        self.assertIn("loadSpectateReplays(true)", script)
        self.assertIn("openReplay(item.id)", script)


if __name__ == "__main__":
    unittest.main()
