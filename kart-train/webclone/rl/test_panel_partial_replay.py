import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import panel


def replay_row(name="mine-one"):
    return {"name": name, "map": "mine_R01", "kart": 7, "races": [[1.2, "timeout", 0.0]]}


class PartialReplayTest(unittest.TestCase):
    def test_progress_keeps_the_last_and_furthest_evaluations(self):
        with tempfile.TemporaryDirectory() as folder:
            runs = Path(folder) / "runs"
            csv_path = runs / "mine-one" / "progress.csv"
            csv_path.parent.mkdir(parents=True)
            csv_path.write_text(
                "round,hours,race_outcome,race_s,race_m\n"
                "20,0.20,timeout,,310\n"
                "40,0.40,timeout,,520\n"
                "60,0.60,timeout,,480\n", "utf-8")
            with patch.object(panel.farm, "RUNS", runs):
                result = panel.job_progress("mine-one")
        self.assertEqual(result["last"]["progress"], 480.0)
        self.assertEqual(result["farthest"]["progress"], 520.0)
        self.assertEqual(result["farthest"]["round"], 40)

    def test_farthest_falls_back_to_last_only_when_last_was_furthest(self):
        with tempfile.TemporaryDirectory() as folder:
            runs = Path(folder) / "runs"
            run = runs / "mine-one"
            run.mkdir(parents=True)
            last = run / "last.pt"
            last.write_bytes(b"last")
            (run / "progress.csv").write_text(
                "round,hours,race_outcome,race_s,race_m\n"
                "20,0.2,timeout,,310\n"
                "40,0.4,timeout,,520\n", "utf-8")
            with patch.object(panel.farm, "RUNS", runs):
                model, fallback = panel.job_replay_model("mine-one", "farthest")
            self.assertEqual(model, last)
            self.assertTrue(fallback)
            (run / "progress.csv").write_text(
                "round,hours,race_outcome,race_s,race_m\n"
                "20,0.2,timeout,,610\n"
                "40,0.4,timeout,,520\n", "utf-8")
            panel.CACHE.clear()
            with patch.object(panel.farm, "RUNS", runs):
                model, fallback = panel.job_replay_model("mine-one", "farthest")
            self.assertIsNone(model)
            self.assertFalse(fallback)

    def test_last_replay_prefers_the_frozen_evaluation_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            runs = Path(folder) / "runs"
            run = runs / "mine-one"
            run.mkdir(parents=True)
            (run / "last.pt").write_bytes(b"current-last")
            (run / "eval.pt").write_bytes(b"evaluated-last")
            with patch.object(panel.farm, "RUNS", runs):
                model, fallback = panel.job_replay_model("mine-one", "last")
            self.assertEqual(model, run / "eval.pt")
            self.assertFalse(fallback)

    def test_farthest_fallback_also_uses_the_evaluation_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            runs = Path(folder) / "runs"
            run = runs / "mine-one"
            run.mkdir(parents=True)
            (run / "last.pt").write_bytes(b"current-last")
            (run / "eval.pt").write_bytes(b"evaluated-last")
            (run / "progress.csv").write_text(
                "round,hours,race_outcome,race_s,race_m\n"
                "20,0.2,timeout,,310\n"
                "40,0.4,timeout,,520\n", "utf-8")
            with patch.object(panel.farm, "RUNS", runs):
                model, fallback = panel.job_replay_model("mine-one", "farthest")
            self.assertEqual(model, run / "eval.pt")
            self.assertTrue(fallback)

    def test_source_replay_paths_do_not_share_the_best_score_key(self):
        row = replay_row()
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / "last.pt"
            model.write_bytes(b"model-v1")
            with patch.object(panel.config, "LOCAL", Path(folder) / "local"):
                last = panel.job_replay_path(row, model, None, "last")
                farthest = panel.job_replay_path(row, model, None, "farthest")
        digest = hashlib.sha256(b"model-v1").hexdigest()[:12]
        self.assertEqual(last.name, f"mine-one-last-{digest}.json")
        self.assertEqual(farthest.name, f"mine-one-farthest-{digest}.json")

    def test_last_replay_cache_moves_with_the_evaluation_snapshot(self):
        row = replay_row()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            model = root / "eval.pt"
            model.write_bytes(b"eval-round-20")
            with patch.object(panel.config, "LOCAL", root / "local"):
                first = panel.job_replay_path(row, model, None, "last")
                model.write_bytes(b"eval-round-40")
                second = panel.job_replay_path(row, model, None, "last")
        self.assertNotEqual(first.name, second.name)

    def test_builds_and_reuses_an_unfinished_replay(self):
        row, task = replay_row(), {}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runs, local, bench = root / "runs", root / "local", root / "bench"
            model = runs / row["name"] / "last.pt"
            model.parent.mkdir(parents=True)
            model.write_bytes(b"last-model")
            bench.mkdir()
            calls = []

            def fake_export(model_path, out, track, name, laps, kart, source, seconds, race=None):
                calls.append((Path(model_path).read_bytes(), seconds))
                Path(out).write_text('{"format": 1}', "utf-8")

            def fake_run(args, **kwargs):
                out = Path(args[args.index("--out") + 1])
                out.write_text(json.dumps({
                    "format": "kart-race",
                    "metadata": {"track": {"id": "mine_R01"}, "ticks": 18750, "tickMs": 16},
                    "participants": [{"slot": 0, "id": "ai-1", "name": "AI 1"}],
                    "frames": [{"tick": 0}, {"tick": 18750}],
                    "inputs": {"keys": [], "slots": [{"changes": []}]},
                    "standings": [{"slot": 0, "rank": 1, "outcome": "timeout",
                                   "raceMs": None, "distance": 1234.5, "lap": 1}],
                }), "utf-8")
                return subprocess.CompletedProcess(args, 0, "ok", "")

            with patch.object(panel, "export_task_driver", side_effect=fake_export), \
                    patch.object(panel.subprocess, "run", side_effect=fake_run) as run, \
                    patch.object(panel.newmap, "find_map", return_value={"laps": 1}), \
                    patch.object(panel.newmap, "maps", return_value=[{"track": "mine_R01", "name": "矿山"}]), \
                    patch.object(panel.farm, "RUNS", runs), \
                    patch.object(panel.config, "LOCAL", local), \
                    patch.object(panel.config, "BENCH", bench):
                result = panel.build_job_replay(task, row, model, None, source="last")
                replay_path = next((local / "replays").glob("mine-one-last-*.json"))
                saved = json.loads(replay_path.read_text("utf-8"))
                panel.build_job_replay(task, row, model, None, source="last")
        self.assertIn("未完赛", result["text"])
        self.assertEqual(calls, [(b"last-model", 0.0)])
        self.assertEqual(saved["metadata"]["replay"]["source"], "last")
        self.assertTrue(saved["metadata"]["replay"]["partial"])
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--seconds") + 1], "300")
        self.assertIn("--faithful", command)
        self.assertEqual(run.call_count, 1)

    def test_last_replay_is_available_without_a_finished_race(self):
        data = {"workers": {}, "jobs": {"mine-one": {}}}
        with tempfile.TemporaryDirectory() as folder:
            runs = Path(folder) / "runs"
            run = runs / "mine-one"
            run.mkdir(parents=True)
            (run / "last.pt").write_bytes(b"last")
            with patch.object(panel, "hub_data", return_value=data), \
                    patch.object(panel, "jobs", return_value=[replay_row()]), \
                    patch.object(panel, "cached_job_replay", return_value=None), \
                    patch.object(panel.farm, "RUNS", runs), \
                    patch.object(panel, "background", return_value={"ok": True, "task": "task-one"}) as start:
                result = panel.start_job_replay("mine-one", data, source="last")
        self.assertEqual(result["task"], "task-one")
        self.assertEqual(start.call_args.args[0], ("job-replay", "mine-one", "last"))

    def test_act_routes_partial_sources_without_changing_best_calls(self):
        data = {"workers": {}, "jobs": {"mine-one": {}}}
        with patch.object(panel, "hub_data", return_value=data), \
                patch.object(panel, "start_job_replay", return_value={"ok": True, "task": "task-one"}) as start:
            panel.act({"action": "job-replay", "job": "mine-one", "source": "farthest"})
        start.assert_called_once_with("mine-one", data, False, "farthest")


if __name__ == "__main__":
    unittest.main()
