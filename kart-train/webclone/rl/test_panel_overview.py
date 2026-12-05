"""Tests for overview's non-blocking service probes and static panel assets."""
import json
import hashlib
import os
import subprocess
import threading
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

import panel


class Future:
    def __init__(self):
        self.callback = None
        self.value = False

    def result(self):
        return self.value

    def add_done_callback(self, callback):
        self.callback = callback

    def finish(self, value):
        self.value = value
        self.callback(self)


class ProbeExecutor:
    def __init__(self):
        self.futures = []

    def submit(self, function, *args):
        future = Future()
        self.futures.append((args, future))
        return future

    def finish_all(self, value):
        for _, future in self.futures:
            future.finish(value)
        self.futures.clear()


class OverviewProbeTest(unittest.TestCase):
    def setUp(self):
        panel.PORT_STATUS.clear()
        with panel.LIVE_STATUS_LOCK:
            panel.LIVE_STATUS.update(value={"available": False}, checked=0.0, future=None)
        self.addCleanup(panel.PORT_STATUS.clear)
        self.addCleanup(self._reset_live_status)
        self.executor = ProbeExecutor()
        self.patches = [
            patch.object(panel, "PROBES", self.executor),
            patch.object(panel, "hub_data", return_value={"workers": {}, "jobs": {}}),
            patch.object(panel, "jobs", return_value=[]),
            patch.object(panel, "saved_driver_maps", return_value=set()),
            patch.object(panel, "verified_drivers", return_value={}),
            patch.object(panel, "own_records", return_value={}),
            patch.object(panel, "cached_driver_inventory", return_value=[]),
            patch.object(panel, "driver_statuses", side_effect=lambda inventory, tasks: inventory),
            patch.object(panel, "live_status", return_value={"available": False}),
            patch.object(panel, "lan_address", return_value="127.0.0.1"),
            patch.object(panel, "static_version", return_value="test"),
            patch.object(panel, "karts", return_value=[]),
            patch.object(panel.newmap, "replays", return_value=[]),
            patch.object(panel.newmap, "maps", return_value=[]),
            patch.object(panel.newmap, "trains_here", return_value=False),
            patch.object(panel, "race_tracks", return_value=[]),
        ]
        for item in self.patches:
            item.start()
        self.addCleanup(self._stop_patches)

    def _stop_patches(self):
        for item in reversed(self.patches):
            item.stop()

    def _reset_live_status(self):
        with panel.LIVE_STATUS_LOCK:
            panel.LIVE_STATUS.update(value={"available": False}, checked=0.0, future=None)

    def test_overview_reuses_probe_within_ttl_and_refreshes_after_expiry(self):
        first = panel.overview()
        self.assertFalse(first["hub"])
        self.assertFalse(first["live"])
        self.assertEqual(len(self.executor.futures), 2)

        self.executor.finish_all(True)
        second = panel.overview()
        self.assertTrue(second["hub"])
        self.assertTrue(second["live"])
        self.assertEqual(len(self.executor.futures), 1)
        self.executor.finish_all({"available": True})

        for port in panel.PORT_STATUS:
            panel.PORT_STATUS[port]["checked"] -= panel.PORT_PROBE_TTL + 1
        third = panel.overview()
        self.assertTrue(third["hub"])
        self.assertTrue(third["live"])
        self.assertEqual(len(self.executor.futures), 2)

        self.executor.finish_all(False)
        fourth = panel.overview()
        self.assertFalse(fourth["hub"])
        self.assertFalse(fourth["live"])

    def test_overview_sends_only_compact_driver_inventory_fields(self):
        rows = [{"name": "active", "machine": "worker", "kart": 7, "status": "running",
                 "active": True, "map": "village_R01", "best": 50, "hours": 1}]
        inventory = [{"track": "village_R01", "kart": 7, "repeat": 2, "state": "missing", "reason": "还没有",
                      "source": "large-source-name", "trained": 50, "profileDigest": "large-digest",
                      "builderDigest": "large-builder-digest", "driverVersion": 3}]
        with patch.object(panel, "jobs", return_value=rows), \
                patch.object(panel, "cached_driver_inventory", return_value=inventory):
            result = panel.overview()
        self.assertEqual(set(result["driverInventory"][0]), {"track", "kart", "repeat", "state", "reason"})
        self.assertEqual(set(result["activeJobs"][0]["driver"]), {"track", "kart", "repeat", "state", "reason"})

    def test_global_overview_returns_driver_inventory_for_the_update_button(self):
        inventory = [{"track": "village_R01", "kart": 7, "repeat": 2, "state": "outdated", "reason": "不是用现在最好的模型做的",
                      "source": "large-source-name", "trained": 50, "profileDigest": "large-digest"}]
        with patch.object(panel, "cached_driver_inventory", return_value=inventory):
            result = panel.overview(global_only=True)
        self.assertEqual(result["driverInventory"],
                         [{"track": "village_R01", "kart": 7, "repeat": 2, "state": "outdated",
                           "reason": "不是用现在最好的模型做的"}])

    def test_overview_scores_are_isolated_by_mode_and_speed(self):
        base = {"name": "a", "machine": "worker", "kart": 7, "status": "done", "active": False,
                "map": "village_R01", "repeat": 2, "oldRules": False, "planned": 1, "hours": 1}
        rows = [{**base, "mode": "个人", "speedVersion": "国服", "speedTier": "标准", "best": 50.0},
                {**base, "name": "b", "mode": "组队", "speedVersion": "国服", "speedTier": "S3", "best": 45.0}]
        with patch.object(panel, "jobs", return_value=rows), \
                patch.object(panel, "race_tracks", return_value=[{"track": "village_R01", "name": "城镇"}]), \
                patch.object(panel, "own_records", return_value={}), \
                patch.object(panel, "karts", return_value=[{"id": 7, "name": "车"}]):
            default = panel.overview(7, race=("个人", "国服", "标准"))
            team = panel.overview(7, race=("组队", "国服", "S3"))
        self.assertEqual(default["maps"][0]["best"], 50.0)
        self.assertEqual(team["maps"][0]["best"], 45.0)

    def test_overview_names_legacy_recordings_missing_from_map_catalog(self):
        with patch.object(panel, "own_records", return_value={"beach_diy01": ("beach_DIY01", 123.4)}):
            result = panel.overview()
        row = next(item for item in result["maps"] if item["track"] == "beach_DIY01")
        self.assertEqual(row["name"], "beach_DIY01")

    def test_global_overview_returns_tasks_without_kart_specific_data(self):
        row = {"name": "history-one", "map": "village_R01", "kart": 7, "machine": "worker",
               "status": "done", "statusText": "已结束", "active": False, "planned": 1,
               "hours": 1, "best": 95.2, "seed": 42, "started": 1, "stage": "next"}
        with patch.object(panel, "jobs", return_value=[row]), \
                patch.object(panel, "cached_driver_inventory", return_value=[]), \
                patch.object(panel, "own_records", side_effect=AssertionError("global view must not read map scores")):
            result = panel.overview(global_only=True)
        self.assertEqual([job["name"] for job in result["jobs"]], ["history-one"])
        self.assertEqual(result["jobs"][0]["seed"], 42)
        self.assertEqual(result["maps"], [])

    def test_local_only_overview_hides_remote_workers_and_join_command(self):
        now = panel.time.time()
        workers = {
            "local-pc": {"approved": True, "address": "127.0.0.1", "local_worker": True,
                         "seen": now, "info": {"cpus": 8, "worker_version": 7}},
            "remote-pc": {"approved": True, "address": "192.0.2.1",
                          "seen": now, "info": {"cpus": 16, "worker_version": 7}},
        }
        with patch.object(panel, "hub_data", return_value={"workers": workers, "jobs": {}}), \
                patch.object(panel.farm, "LOCAL_ONLY", True), \
                patch.object(panel.farm.socket, "gethostname", return_value="local-pc"):
            result = panel.overview(global_only=True)
        self.assertTrue(result["localOnly"])
        self.assertEqual([row["name"] for row in result["machines"]], ["local-pc"])
        self.assertTrue(result["machines"][0]["localWorker"])
        self.assertEqual(result["join"], "")

    def test_global_overview_keeps_running_jobs_for_the_current_task_page(self):
        row = {"name": "live-one", "map": "village_R01", "kart": 7, "machine": "worker",
               "status": "running", "statusText": "训练中", "active": True, "planned": 2,
               "hours": 0.1, "best": None}
        with patch.object(panel, "jobs", return_value=[row]), \
                patch.object(panel, "karts", return_value=[{"id": 7, "name": "Test Kart"}]), \
                patch.object(panel.newmap, "maps", return_value=[{"track": "village_R01", "name": "Village"}]), \
                patch.object(panel, "cached_driver_inventory", return_value=[]), \
                patch.object(panel, "own_records", side_effect=AssertionError("global view must not read map scores")):
            result = panel.overview(global_only=True)
        self.assertEqual([job["name"] for job in result["activeJobs"]], ["live-one"])
        self.assertEqual(result["activeJobs"][0]["kartName"], "Test Kart")
        self.assertEqual(result["activeJobs"][0]["mapName"], "Village")
        self.assertEqual(result["activeJobs"][0]["driver"]["state"], "untrained")
        self.assertEqual(result["maps"], [])

    def test_global_overview_carries_running_task_details_and_its_parent(self):
        parent = {"name": "parent-one", "map": "village_R01", "kart": 7, "machine": "worker",
                  "status": "done", "statusText": "已跑完", "active": False, "planned": 2,
                  "hours": 2, "best": 94.5, "started": 1}
        row = {"name": "live-one", "map": "village_R01", "kart": 7, "machine": "worker",
               "status": "running", "statusText": "训练中", "active": True, "planned": 2,
               "hours": 0.4, "best": 94.9, "seed": 7, "started": 10, "stage": 2,
               "extras": ["学习率 0.0002"], "finishMode": {"enabled": True, "source": "config"},
               "pace": {"speedup": 12, "driven": 0.3, "nextRace": 30, "updated": 20},
               "recent": {"median": 95.1, "finished": 8, "races": 10},
               "collisions": {"best": 1, "last": 2}, "oldRules": False,
               "init": "parent-one-best.pt", "start": ("parent-one", "best"),
               "last": True, "model": True, "lastUpdate": 20,
               "races": [[0.2, "finished", 95.2], [0.4, "finished", 95.0]]}
        with patch.object(panel, "jobs", return_value=[parent, row]), \
                patch.object(panel, "karts", return_value=[{"id": 7, "name": "Test Kart"}]), \
                patch.object(panel.newmap, "maps", return_value=[{"track": "village_R01", "name": "Village"}]):
            result = panel.overview(global_only=True)
        self.assertEqual([job["name"] for job in result["activeJobs"]], ["live-one"])
        active = result["activeJobs"][0]
        self.assertEqual(active["seed"], 7)
        self.assertEqual(active["extras"], ["学习率 0.0002"])
        self.assertEqual(active["pace"]["speedup"], 12)
        self.assertEqual(active["recent"]["median"], 95.1)
        self.assertEqual(active["collisions"]["last"], 2)
        self.assertEqual(active["lastRace"], [0.4, "finished", 95.0])
        self.assertEqual(active["recentTimes"], [95.2, 95.0])
        self.assertEqual(active["races"], row["races"])
        self.assertEqual(active["parent"]["name"], "parent-one")
        self.assertEqual(active["parent"]["best"], 94.5)
        self.assertEqual(active["parent"]["which"], "best")
        self.assertEqual(result["recentWindow"], 10)

    def test_job_detail_returns_best_and_recent_races(self):
        row = {"name": "finished-one", "map": "village_R01", "kart": 7, "machine": "worker",
               "status": "done", "statusText": "已结束", "active": False, "planned": 2,
               "hours": 2, "best": 94.8, "seed": 7, "started": 10, "stage": 2,
               "recent": {"median": 95.1, "finished": 3, "races": 4},
               "collisions": {"best": 1, "last": 2},
               "resources": {"best": {"end_nitro": 2}, "last": {"end_nitro": 1}},
               "races": [[0.4, "unfinished", 0], [0.8, "finished", 95.4],
                         [1.2, "finished", 94.8], [1.6, "finished", 95.0]]}
        with patch.object(panel, "hub_data", return_value={"workers": {}, "jobs": {"finished-one": {}}}), \
                patch.object(panel, "jobs", return_value=[row]), \
                patch.object(panel, "karts", return_value=[{"id": 7, "name": "Test Kart"}]), \
                patch.object(panel.newmap, "maps", return_value=[{"track": "village_R01", "name": "Village"}]):
            result = panel.job_detail("finished-one")
        self.assertEqual(result["mapName"], "Village")
        self.assertEqual(result["kartName"], "Test Kart")
        self.assertEqual(result["bestRace"], [1.2, "finished", 94.8])
        self.assertEqual(result["recentTimes"], [95.4, 94.8, 95.0])
        self.assertEqual(result["races"], row["races"])
        self.assertEqual(result["recentRaces"][-1], [1.6, "finished", 95.0])
        self.assertIsNone(panel.job_detail("missing"))

    def test_job_replay_cache_reuses_a_score_after_the_model_changes(self):
        row = {"name": "finished-one", "map": "village_R01", "kart": 7,
               "races": [[1, "finished", 95.2]]}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runs, local = root / "runs", root / "local"
            model = runs / row["name"] / "best.pt"
            model.parent.mkdir(parents=True)
            model.write_bytes(b"model-v1")
            with patch.object(panel.farm, "RUNS", runs), \
                    patch.object(panel.config, "LOCAL", local):
                first = panel.job_replay_path(row, model, 95.2)
                first.parent.mkdir(parents=True)
                first.write_text('{"inputs": {}}', "utf-8")
                cached = panel.cached_job_replay(row, model)
                model.write_bytes(b"model-v2")
                second = panel.job_replay_path(row, model, 95.2)
                cached_after = panel.cached_job_replay(row, model)
        self.assertNotEqual(first, second)
        self.assertEqual(first.stem, f"finished-one-solo-95200-{hashlib.sha256(b'model-v1').hexdigest()[:12]}")
        self.assertEqual(cached["id"], hashlib.sha256(first.name.encode()).hexdigest()[:20])
        self.assertTrue(cached["cached"])
        self.assertFalse(cached["stale"])
        self.assertEqual(cached["seconds"], 95.2)
        self.assertEqual(cached_after["name"], first.stem)
        self.assertFalse(cached_after["stale"])

    def test_cached_job_replay_keeps_an_older_replay_after_the_best_time_improves(self):
        row = {"name": "finished-one", "map": "village_R01", "kart": 7,
               "races": [[1, "finished", 95.2]]}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            local = root / "local"
            path = local / "replays" / "finished-one-solo-96000-abcdef123456.json"
            path.parent.mkdir(parents=True)
            path.write_text("{}", "utf-8")
            with patch.object(panel.config, "LOCAL", local):
                cached = panel.cached_job_replay(row, seconds=95.2)
        self.assertTrue(cached["stale"])
        self.assertEqual(cached["seconds"], 96.0)
        self.assertEqual(cached["current"], 95.2)

    def test_build_job_replay_exports_and_caches_a_validated_race(self):
        row = {"name": "finished-one", "map": "village_R01", "kart": 7,
               "races": [[1, "finished", 95.2]]}
        task = {}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runs, local, bench = root / "runs", root / "local", root / "bench"
            model = runs / row["name"] / "best.pt"
            model.parent.mkdir(parents=True)
            model.write_bytes(b"model-v1")
            bench.mkdir()
            calls = []

            def fake_export(model_path, out, track, name, laps, kart, source, seconds, race):
                calls.append((Path(model_path).read_bytes(), track, name, laps, kart, source, seconds))
                Path(out).write_text('{"format": 1}', "utf-8")

            def fake_run(args, **kwargs):
                out = Path(args[args.index("--out") + 1])
                out.write_text(json.dumps({
                    "format": "kart-race",
                    "metadata": {"track": {"id": "village_R01"}, "ticks": 100, "tickMs": 16},
                    "participants": [{"slot": 0, "id": "ai-1", "name": "AI 1"}],
                    "frames": [{"tick": 0}],
                    "inputs": {"keys": [], "slots": [{"changes": []}]},
                }), "utf-8")
                return subprocess.CompletedProcess(args, 0, "ok", "")

            with patch.object(panel, "export_task_driver", side_effect=fake_export), \
                    patch.object(panel.subprocess, "run", side_effect=fake_run) as run, \
                    patch.object(panel.newmap, "find_map", return_value={"laps": 2}), \
                    patch.object(panel.newmap, "maps", return_value=[{"track": "village_R01", "name": "Village"}]), \
                    patch.object(panel.farm, "RUNS", runs), \
                    patch.object(panel.config, "LOCAL", local), \
                    patch.object(panel.config, "BENCH", bench):
                result = panel.build_job_replay(task, row, model, 95.2)
                replay_path = local / "replays" / f"{row['name']}-solo-95200-{hashlib.sha256(b'model-v1').hexdigest()[:12]}.json"
                self.assertTrue(replay_path.is_file())
                self.assertEqual(task["replay"]["name"], replay_path.stem)
                self.assertEqual(task["replay"]["id"],
                                 hashlib.sha256(replay_path.name.encode()).hexdigest()[:20])
                self.assertIn("单车计时回放已生成", result["text"])
                self.assertTrue(task["replay"]["keys"])
                panel.build_job_replay(task, row, model, 95.2)
                self.assertEqual(run.call_count, 1, "a replay with keys is reused")
                # The same file as an older build wrote it: no key record, so it is rebuilt in place.
                saved = json.loads(replay_path.read_text("utf-8"))
                del saved["inputs"]
                replay_path.write_text(json.dumps(saved), "utf-8")
                os.utime(replay_path, ns=(1, 1))
                panel.build_job_replay(task, row, model, 95.2)
                self.assertEqual(run.call_count, 2, "a current replay without keys is generated again")
                self.assertIn("inputs", json.loads(replay_path.read_text("utf-8")))
                self.assertEqual(len(list((local / "replays").glob("*.json"))), 1)
        self.assertEqual(calls[0][0], b"model-v1")
        self.assertEqual(calls[0][1:], ("village_R01", "Village", 2, 7, "finished-one", 95.2))
        command = run.call_args.args[0]
        self.assertIn("race_probe.py", str(command))
        self.assertEqual(command[command.index("--racers") + 1], "1")
        for flag in ("--no-collisions", "--no-slipstream", "--no-catchup"):
            self.assertIn(flag, command)

    def test_start_job_replay_reuses_the_cached_race_without_a_background_task(self):
        row = {"name": "finished-one", "map": "village_R01", "kart": 7,
               "races": [[1, "finished", 95.2]]}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runs, local = root / "runs", root / "local"
            model = runs / row["name"] / "best.pt"
            model.parent.mkdir(parents=True)
            model.write_bytes(b"model-v1")
            with patch.object(panel.farm, "RUNS", runs), \
                    patch.object(panel.config, "LOCAL", local), \
                    patch.object(panel, "jobs", return_value=[row]), \
                    patch.object(panel, "background", side_effect=AssertionError("cached replay starts no worker")):
                path = panel.job_replay_path(row, model, 95.2)
                path.parent.mkdir(parents=True)
                path.write_text('{"inputs": {}}', "utf-8")
                result = panel.start_job_replay(row["name"], {"workers": {}, "jobs": {}})
        self.assertTrue(result["ok"])
        self.assertTrue(result["replay"]["cached"])
        self.assertFalse(result["replay"]["stale"])
        self.assertTrue(result["replay"]["keys"])
        self.assertIn("历史缓存", result["text"])

    def test_a_current_replay_without_keys_is_rebuilt_instead_of_reopened(self):
        row = {"name": "finished-one", "map": "village_R01", "kart": 7,
               "races": [[1, "finished", 95.2]]}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runs, local = root / "runs", root / "local"
            model = runs / row["name"] / "best.pt"
            model.parent.mkdir(parents=True)
            model.write_bytes(b"model-v1")
            with patch.object(panel.farm, "RUNS", runs), \
                    patch.object(panel.config, "LOCAL", local), \
                    patch.object(panel, "jobs", return_value=[row]), \
                    patch.object(panel, "background", return_value={"ok": True, "task": "task-one"}) as start:
                path = panel.job_replay_path(row, model, 95.2)
                path.parent.mkdir(parents=True)
                path.write_text('{"frames": []}', "utf-8")
                cached = panel.cached_job_replay(row, model)
                result = panel.start_job_replay(row["name"], {"workers": {}, "jobs": {}})
        self.assertFalse(cached["keys"])
        self.assertTrue(panel.replay_lacks_keys(cached))
        self.assertEqual(result["task"], "task-one")
        start.assert_called_once()

    def test_an_outdated_replay_without_keys_stays_watchable(self):
        row = {"name": "finished-one", "map": "village_R01", "kart": 7,
               "races": [[1, "finished", 95.2]]}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runs, local = root / "runs", root / "local"
            model = runs / row["name"] / "best.pt"
            model.parent.mkdir(parents=True)
            model.write_bytes(b"model-v1")
            path = local / "replays" / "finished-one-solo-96000-abcdef123456.json"
            path.parent.mkdir(parents=True)
            path.write_text('{"frames": []}', "utf-8")
            with patch.object(panel.farm, "RUNS", runs), \
                    patch.object(panel.config, "LOCAL", local), \
                    patch.object(panel, "jobs", return_value=[row]), \
                    patch.object(panel, "background", side_effect=AssertionError("history is not rebuilt")):
                result = panel.start_job_replay(row["name"], {"workers": {}, "jobs": {}})
        self.assertTrue(result["replay"]["stale"])
        self.assertFalse(result["replay"]["keys"])
        self.assertFalse(panel.replay_lacks_keys(result["replay"]))

    def test_force_job_replay_skips_the_cached_race(self):
        row = {"name": "finished-one", "map": "village_R01", "kart": 7,
               "races": [[1, "finished", 95.2]]}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runs, local = root / "runs", root / "local"
            model = runs / row["name"] / "best.pt"
            model.parent.mkdir(parents=True)
            model.write_bytes(b"model-v1")
            path = local / "replays" / "finished-one-solo-95200-abcdef123456.json"
            path.parent.mkdir(parents=True)
            path.write_text("{}", "utf-8")
            with patch.object(panel.farm, "RUNS", runs), \
                    patch.object(panel.config, "LOCAL", local), \
                    patch.object(panel, "jobs", return_value=[row]), \
                    patch.object(panel, "background", return_value={"ok": True, "task": "task-one"}) as start:
                result = panel.start_job_replay(row["name"], {"workers": {}, "jobs": {}}, force=True)
        self.assertEqual(result["task"], "task-one")
        start.assert_called_once()

    def test_act_routes_replay_generation_to_the_task_scoped_helper(self):
        data = {"workers": {}, "jobs": {"finished-one": {}}}
        with patch.object(panel, "hub_data", return_value=data), \
                patch.object(panel, "start_job_replay", return_value={"ok": True, "task": "task-one"}) as start:
            result = panel.act({"action": "job-replay", "job": "finished-one"})
        self.assertEqual(result["task"], "task-one")
        start.assert_called_once_with("finished-one", data, False)

    def test_act_forwards_force_to_replay_generation(self):
        data = {"workers": {}, "jobs": {"finished-one": {}}}
        with patch.object(panel, "hub_data", return_value=data), \
                patch.object(panel, "start_job_replay", return_value={"ok": True, "task": "task-one"}) as start:
            panel.act({"action": "job-replay", "job": "finished-one", "force": True})
        start.assert_called_once_with("finished-one", data, True)


class PanelAssetsTest(unittest.TestCase):
    def test_page_loads_styles_and_script_from_external_files(self):
        page = panel.PAGE.read_text(encoding="utf-8")
        self.assertIn('<link rel="stylesheet" href="/panel.css">', page)
        self.assertIn('<script src="/panel-core.js"></script>', page)
        self.assertIn('<script src="/panel-api.js"></script>', page)
        self.assertIn('<script src="/panel-appearance.js"></script>', page)
        self.assertIn('<script src="/panel-updates.js"></script>', page)
        self.assertIn('<script src="/panel-notes.js"></script>', page)
        self.assertIn('<script src="/panel-catalog.js"></script>', page)
        self.assertIn('<script src="/panel-task-setup.js"></script>', page)
        self.assertIn('<script src="/panel-novice.js"></script>', page)
        self.assertIn('<script src="/panel-coach.js"></script>', page)
        self.assertIn('<script src="/panel-replays.js"></script>', page)
        self.assertIn('<script src="/panel.js"></script>', page)
        self.assertIn('data-appearance-text="driverName"', page)
        self.assertIn('data-appearance-text="keyStyle"', page)
        self.assertNotIn("<style>", page)
        self.assertNotIn("<script>", page)
        self.assertTrue(panel.PAGE_CSS.is_file())
        self.assertIn(":root {", panel.PAGE_CSS.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_CORE.is_file())
        self.assertIn("const S = {", panel.PAGE_CORE.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_API.is_file())
        self.assertIn("async function postJson", panel.PAGE_API.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_APPEARANCE.is_file())
        self.assertIn("async function loadAppearance", panel.PAGE_APPEARANCE.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_UPDATES.is_file())
        self.assertIn("async function loadUpdateStatus", panel.PAGE_UPDATES.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_NOTES.is_file())
        self.assertIn("function note", panel.PAGE_NOTES.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_CATALOG.is_file())
        self.assertIn("function kartGeneration", panel.PAGE_CATALOG.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_TASK_SETUP.is_file())
        self.assertIn("function renderTaskPickers", panel.PAGE_TASK_SETUP.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_NOVICE.is_file())
        self.assertIn("function renderNovice", panel.PAGE_NOVICE.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_COACH.is_file())
        self.assertIn("function openContinue", panel.PAGE_COACH.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_REPLAYS.is_file())
        self.assertIn("function renderReplayList", panel.PAGE_REPLAYS.read_text(encoding="utf-8"))
        self.assertTrue(panel.PAGE_JS.is_file())
        self.assertIn("function renderTrain", panel.PAGE_JS.read_text(encoding="utf-8"))


class PanelAssetRouteTest(unittest.TestCase):
    def setUp(self):
        from http.server import ThreadingHTTPServer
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

    def test_page_assets_are_served_by_the_running_handler(self):
        for path, kind in (("/panel.css", "text/css"), ("/panel-core.js", "text/javascript"),
                           ("/panel-api.js", "text/javascript"), ("/panel-appearance.js", "text/javascript"),
                           ("/panel-updates.js", "text/javascript"), ("/panel-notes.js", "text/javascript"),
                           ("/panel-catalog.js", "text/javascript"),
                           ("/panel-task-setup.js", "text/javascript"),
                           ("/panel-novice.js", "text/javascript"),
                           ("/panel-coach.js", "text/javascript"),
                           ("/panel-replays.js", "text/javascript"),
                           ("/panel.js", "text/javascript")):
            with urlopen(f"http://127.0.0.1:{self.port}{path}") as response:
                self.assertEqual(response.status, 200)
                self.assertIn(kind, response.headers["Content-Type"])
                self.assertTrue(response.read())
        self.assertTrue(panel.panel_assets_ready(self.port))
        with urlopen(f"http://127.0.0.1:{self.port}/api/panel-health") as response:
            health = json.load(response)
        self.assertEqual(health["application"], panel.config.PANEL_APPLICATION)
        self.assertEqual(health["contract"], panel.config.PANEL_CONTRACT)
        self.assertEqual(health["pid"], os.getpid())
        self.assertEqual(panel.running_panel_state(self.port), "ready")

    def test_old_panel_without_asset_routes_is_detected(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class OldPanel(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == "/" else 404)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), OldPanel)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        self.assertFalse(panel.panel_assets_ready(server.server_port))
        self.assertEqual(panel.running_panel_state(server.server_port), "legacy")

    def test_job_detail_endpoint_returns_one_task_or_404(self):
        with patch.object(panel, "job_detail", return_value={"name": "finished-one", "bestRace": [1, "finished", 94.2]}):
            with urlopen(f"http://127.0.0.1:{self.port}/api/job?name=finished-one") as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(json.load(response)["name"], "finished-one")
        with patch.object(panel, "job_detail", return_value=None):
            with self.assertRaises(HTTPError) as caught:
                urlopen(f"http://127.0.0.1:{self.port}/api/job?name=missing")
        self.assertEqual(caught.exception.code, 404)

    def test_background_task_endpoint_returns_progress(self):
        task = {"id": "task-one", "key": ["job-replay", "finished-one"], "title": "生成比赛回放",
                "state": "running", "text": "正在生成八车比赛回放…", "started": 1}
        with patch.dict(panel.TASKS, {"task-one": task}, clear=False):
            with urlopen(f"http://127.0.0.1:{self.port}/api/task?id=task-one") as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(json.load(response)["text"], "正在生成八车比赛回放…")
        with self.assertRaises(HTTPError) as caught:
            urlopen(f"http://127.0.0.1:{self.port}/api/task?id=missing")
        self.assertEqual(caught.exception.code, 404)

    def test_only_this_checkout_panel_is_restartable(self):
        command = f'"python" "{panel.HERE / "panel.py"}" --port 8890 --no-browser'
        relative = '"python" webclone\\rl\\panel.py --port 8890 --no-browser'
        self.assertTrue(panel._command_matches_panel(command, 8890))
        self.assertTrue(panel._command_matches_panel(relative, 8890))
        self.assertFalse(panel._command_matches_panel(command, 8891))
        self.assertFalse(panel._command_matches_panel(relative, 8891))
        self.assertFalse(panel._command_matches_panel(command.replace("panel.py", "other.py"), 8890))
        self.assertFalse(panel._command_matches_panel(relative.replace("panel.py", "other.py"), 8890))
        self.assertFalse(panel._command_matches_panel("python other-app.py --port 8890", 8890))

    def test_a_panel_started_by_the_launchers_is_restartable_on_the_default_port(self):
        # start.bat / start.command pass no --port: an outdated panel must still make way for the new one
        launcher = '"python" webclone/rl/panel.py --start-services'
        self.assertTrue(panel._command_matches_panel(launcher, panel.DEFAULT_PORT))
        self.assertFalse(panel._command_matches_panel(launcher, panel.DEFAULT_PORT + 1))
        self.assertFalse(panel._command_matches_panel(launcher.replace("panel.py", "other.py"), panel.DEFAULT_PORT))


class LiveControlTest(unittest.TestCase):
    def test_only_this_checkout_live_page_is_stoppable(self):
        server = f'"python" "{panel.config.LIVE / "serve-live.py"}" --port 8895'
        page = f'"python" "{panel.config.LIVE / "live.py"}" page --no-open --port 8895'
        for line in (server, page):
            self.assertTrue(panel._command_matches_live(line, 8895))
        self.assertFalse(panel._command_matches_live(server, 8896))
        self.assertFalse(panel._command_matches_live(server.replace("serve-live.py", "other.py"), 8895))
        self.assertFalse(panel._command_matches_live(server.replace(str(panel.config.LIVE), "elsewhere"), 8895))
        self.assertFalse(panel._command_matches_live("python other-app.py --port 8895", 8895))

    def test_stop_live_refuses_to_kill_a_foreign_listener(self):
        process = {"pid": 123, "parent": 1, "command": '"python" other-app.py --port 8895'}
        with patch.object(panel, "_listener_processes", return_value=[process]), \
                patch.object(panel, "listening", return_value=True), \
                patch.object(panel.subprocess, "run") as run:
            result = panel.stop_live()
        self.assertFalse(result["ok"])
        run.assert_not_called()

    def test_live_restart_stops_before_launching(self):
        with patch.object(panel, "stop_live", return_value={"ok": True, "text": "closed"}) as stop, \
                patch.object(panel, "launch", return_value={"ok": True, "text": "started"}) as launch:
            result = panel.live_control("live-restart")
        stop.assert_called_once_with()
        launch.assert_called_once_with("live")
        self.assertTrue(result["ok"])
        self.assertIn("最新 AI 司机", result["text"])


class DriverInventoryCacheTest(unittest.TestCase):
    def setUp(self):
        with panel.DRIVER_INVENTORY_LOCK:
            panel.DRIVER_INVENTORY.update(version=None, value=[], future=None)
        self.addCleanup(self._reset_cache)

    def _reset_cache(self):
        with panel.DRIVER_INVENTORY_LOCK:
            panel.DRIVER_INVENTORY.update(version=None, value=[], future=None)

    def test_ignores_worker_heartbeats_and_log_updates(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = {"workers": {"worker": {"seen": 1}}, "jobs": {
                "sample": {"args": ["--map", "village_R01"], "status": "running"}}}
            panel.CACHE.pop("driver-inventory", None)
            with patch.object(panel.farm, "RUNS", root), \
                    patch.object(panel.newmap, "CLIENT", root), \
                    patch.object(panel.live_tools, "DRIVERS", root), \
                    patch.object(panel, "stamp", return_value=None), \
                    patch.object(panel.live_tools, "driver_builder_digest", return_value="builder"), \
                    patch.object(panel.live_tools, "driver_inventory", return_value=[{"state": "missing"}]) as build:
                first = panel.driver_inventory(data)
                data["workers"]["worker"]["seen"] = 2
                data["jobs"]["sample"]["status"] = "done"
                second = panel.driver_inventory(data)
                self.assertIs(first, second)
                build.assert_called_once()
            panel.CACHE.pop("driver-inventory", None)

    def test_releases_completed_future_when_version_changed(self):
        executor = ProbeExecutor()
        data = {"workers": {}, "jobs": {"sample": {"args": ["--map", "village_R01"]}}}
        with patch.object(panel, "PROBES", executor), \
                patch.object(panel, "stamp", return_value=None), \
                patch.object(panel.live_tools, "driver_builder_digest", return_value="builder"), \
                patch.object(panel.live_tools, "DRIVERS", Path(tempfile.gettempdir())), \
                patch.object(panel.farm, "RUNS", Path(tempfile.gettempdir())), \
                patch.object(panel.newmap, "CLIENT", Path(tempfile.gettempdir())), \
                patch.object(panel, "driver_inventory", side_effect=[[{"state": "old"}], [{"state": "new"}]]) as build:
            first = panel.cached_driver_inventory(data)
            self.assertEqual(first, [])
            data["jobs"]["sample"]["args"] = ["--map", "snow_R01"]
            second = panel.cached_driver_inventory(data)
            self.assertEqual(second, [])
            self.assertEqual(len(executor.futures), 1)
            executor.futures[0][1].finish([{"state": "old"}])
            third = panel.cached_driver_inventory(data)
            self.assertEqual(third, [{"state": "old"}])
            self.assertEqual(len(executor.futures), 2)
            executor.futures[1][1].finish([{"state": "new"}])
            self.assertEqual(panel.cached_driver_inventory(data), [{"state": "new"}])
            self.assertEqual(build.call_count, 0)


class StaticCatalogNotesTest(unittest.TestCase):
    def test_newly_admitted_maps_keep_their_former_blocker_as_a_note(self):
        rows = [
            {"track": "mine_C04", "name": "矿山 斜坡捷径（道具）", "laps": 3, "gameType": "item",
             "trainable": True, "blockers": [], "relaxedBlockers": ["moving-road", "road-descriptor"]},
            {"track": "village_R06", "name": "城镇 高速公路2", "laps": 2, "gameType": "speed",
             "trainable": True, "blockers": [], "relaxedBlockers": ["special-surface"]},
            {"track": "beach_I01", "name": "滨海大道 水上机场", "laps": 3, "gameType": "item",
             "trainable": False, "blockers": ["runtime-object:3 moving obstacles"], "relaxedBlockers": ["moving-road"]},
            {"track": "pirate_R03", "name": "海盗 惊涛骇浪", "laps": 3, "gameType": "speed",
             "trainable": True, "blockers": [], "relaxedBlockers": ["runtime-object:visual-only movables"]},
        ]
        with patch.object(panel, "race_tracks", return_value=rows), \
                patch.object(panel, "static_version", return_value="v"), \
                patch.object(panel, "karts", return_value=[]):
            maps = {row["track"]: row for row in panel.static_catalog()["maps"]}
        self.assertEqual(maps["mine_C04"]["notes"], ["有会动的路面"])
        self.assertEqual(maps["village_R06"]["notes"], ["有特殊路面"])
        self.assertEqual(maps["beach_I01"]["notes"], [])
        self.assertEqual(maps["pirate_R03"]["notes"], ["有只挂场景、不参与碰撞的机关"])


if __name__ == "__main__":
    unittest.main()
