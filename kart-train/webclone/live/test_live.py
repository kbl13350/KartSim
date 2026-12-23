"""Regression tests for AI page startup. Run with python webclone/live/test_live.py."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import torch

import live
import newmap  # changes sys.path so the training tools come before the live tools
import export_policy  # the training exporter may also already be cached by another tool
import train


class LiveRefRailTest(unittest.TestCase):
    def test_live_ref_passes_rail_registry_to_kart_env(self):
        source = (Path(live.__file__).parent / "live-ref.ts").read_text("utf-8")
        load = source.index("const railConfig = await loadRailRegistry(track!);")
        construct = source.index("const shared = new KartEnv(")
        self.assertLess(load, construct)
        self.assertIn("railConfig });", source[construct:source.index("const info = buildTrackInfo", construct)])


class LiveDriverTest(unittest.TestCase):
    track = "village_I04"
    kart = 1636
    source = "test-best"
    trained = 12.5

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.drivers = folder / "drivers"
        self.drivers.mkdir()
        self.runs = folder / "runs"
        row = {"track": self.track, "name": "测试赛道", "laps": 2}
        jobs = {self.source: {"args": ["--map", self.track, "--kart", str(self.kart)]}}
        for target, name, value in [
            (live, "DRIVERS", self.drivers),
            (newmap.farm, "RUNS", self.runs),
        ]:
            self.enterContext(patch.object(target, name, value))
        self.enterContext(patch.object(newmap, "hub", return_value={"jobs": jobs}))
        self.enterContext(patch.object(newmap, "find_map", return_value=row))
        self.enterContext(patch.object(newmap, "best_job", return_value=(self.trained, self.source)))
        self.enterContext(patch("builtins.print"))
        self.enterContext(patch.object(train, "ensure_kart_profiles"))
        self.enterContext(patch.object(live, "driver_profile_digest", return_value="real-kart-profile"))
        self.ident = live.driver_id(self.track, self.kart)
        self.model = {"source": self.source, "trained": self.trained, "repeat": 2, "driverVersion": live.DRIVER_VERSION,
                      "mode": "个人", "speedVersion": "国服", "speedTier": "标准",
                      "profileDigest": "real-kart-profile", "builderDigest": live.driver_builder_digest()}

    def test_startup_exports_with_training_exporter_already_loaded(self):
        self.assertEqual(Path(export_policy.__file__).parent, Path(newmap.__file__).parent)
        self.assertFalse(hasattr(export_policy, "export"))
        state = {"obs_mean": torch.zeros(4), "obs_var": torch.ones(4)}
        for index, rows, cols in ((0, 5, 4), (2, 5, 5), (4, 12, 5)):
            state[f"actor.{index}.weight"] = torch.zeros(rows, cols)
            state[f"actor.{index}.bias"] = torch.zeros(rows)
        job = self.runs / self.source
        job.mkdir(parents=True)
        torch.save({"policy": state, "args": {"repeat": 2}}, job / "best.pt")

        def reference_race(*args, **kwargs):
            prefix = self.drivers / self.ident
            Path(f"{prefix}-ref.json").write_text(json.dumps({
                "seconds": self.trained, "actions": [0, 0], "policyActions": [0, 0], "tuning": {}, "rules": {},
            }), "utf-8")
            np.zeros((2, 4), dtype="<f4").tofile(f"{prefix}-obs.bin")
            return SimpleNamespace(returncode=0, stdout="RESULT same", stderr="")

        with patch.object(train, "prepare", return_value=("track.1s", {"laps": 2})), \
                patch.object(live, "bundle_reference"), \
                patch.object(live.subprocess, "run", side_effect=reference_race) as run:
            live.cmd_drivers()
        output = self.drivers / f"{self.ident}.json"
        self.assertTrue(output.is_file(), "startup must use the live exporter despite the module-name collision")
        file = json.loads(output.read_text("utf-8"))
        self.assertEqual(file["kart"], self.kart)
        self.assertEqual(file["track"], self.track)
        self.assertEqual(file["source"], self.source)
        self.assertEqual(file["seconds"], self.trained)
        self.assertEqual(file["driverVersion"], live.DRIVER_VERSION)
        self.assertFalse(live.failed_note(self.ident).exists())
        self.assertEqual(list(self.drivers.glob("*.tmp.*")), [])
        run.assert_called_once()

    def test_legacy_failure_is_retried_after_the_fix(self):
        live.failed_note(self.ident).write_text(json.dumps(self.model), "utf-8")
        with patch.object(live, "cmd_driver") as driver:
            live.cmd_drivers()
        driver.assert_called_once_with(self.track, self.kart, 2, live.race_options.DEFAULT)

    def test_driver_lock_rejects_parallel_builds_and_releases_after_failure(self):
        with live.driver_build_lock():
            with self.assertRaisesRegex(SystemExit, "另一个窗口"):
                with live.driver_build_lock():
                    self.fail("parallel builder acquired the lock")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            with live.driver_build_lock():
                raise RuntimeError("failed")
        with live.driver_build_lock():
            pass

    def test_failed_verification_keeps_existing_driver(self):
        existing = self.drivers / f"{self.ident}.json"
        existing.write_bytes(b'{"previous":"verified-driver"}')
        job = self.runs / self.source
        job.mkdir(parents=True)
        (job / "best.pt").write_bytes(b"new-model")
        with patch.object(train, "prepare", return_value=("track.1s", {"laps": 2})), \
                patch.object(live, "bundle_reference"), \
                patch.object(live.shutil, "copyfile"), \
                patch.object(live.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout="", stderr="verification failed")), \
                patch.object(live.importlib.util, "module_from_spec") as exporter:
            exporter.return_value.export.side_effect = lambda model, draft, *args: draft.write_text("draft", "utf-8")
            with patch.object(live.importlib.util, "spec_from_file_location"):
                with self.assertRaises(SystemExit):
                    live.cmd_driver(self.track, self.kart)
        self.assertEqual(existing.read_bytes(), b'{"previous":"verified-driver"}')
        self.assertEqual(list(self.drivers.glob("*.tmp.*")), [])

    def test_failure_is_cached_until_builder_changes(self):
        with patch.object(live, "driver_builder_digest", return_value="builder-one"), \
                patch.object(live, "cmd_driver", side_effect=RuntimeError("export failed")) as driver:
            live.cmd_drivers()
            live.cmd_drivers()
        driver.assert_called_once_with(self.track, self.kart, 2, live.race_options.DEFAULT)
        with patch.object(live, "driver_builder_digest", return_value="builder-two"), \
                patch.object(live, "cmd_driver") as retry:
            live.cmd_drivers()
        retry.assert_called_once_with(self.track, self.kart, 2, live.race_options.DEFAULT)

    def test_busy_builder_is_not_cached_as_a_bad_model(self):
        with patch.object(live, "cmd_driver", side_effect=live.DriverBuildBusy("busy")):
            with self.assertRaises(live.DriverBuildBusy):
                live.cmd_drivers()
        self.assertFalse(live.failed_note(self.ident).exists())

    def test_current_successful_driver_does_not_need_a_rebuild(self):
        (self.drivers / f"{self.ident}.json").write_text(json.dumps({**self.model, "kart": self.kart}), "utf-8")
        with patch.object(live, "cmd_driver") as driver:
            live.cmd_drivers()
        driver.assert_not_called()

    def test_legacy_default_driver_without_race_fields_stays_current(self):
        legacy = {name: value for name, value in self.model.items()
                  if name not in ("mode", "speedVersion", "speedTier")}
        (self.drivers / f"{self.ident}.json").write_text(
            json.dumps({**legacy, "kart": self.kart}), "utf-8")
        with patch.object(live, "cmd_driver") as driver:
            live.cmd_drivers()
        driver.assert_not_called()
        self.assertEqual(live.driver_inventory()[0]["state"], "current")

    def test_inventory_detects_same_job_improved_time_and_ignores_malformed_files(self):
        path = self.drivers / f"{self.ident}.json"
        path.write_text(json.dumps({**self.model, "kart": self.kart}), "utf-8")
        self.assertEqual(live.driver_inventory()[0]["state"], "current")
        with patch.object(newmap, "best_job", return_value=(self.trained - 1, self.source)):
            self.assertEqual(live.driver_inventory()[0]["state"], "outdated")
        for contents in ("[]", "null", "{invalid"):
            path.write_text(contents, "utf-8")
            self.assertEqual(live.driver_inventory()[0]["state"], "missing")

    def test_inventory_explicit_retry_includes_cached_failures(self):
        live.failed_note(self.ident).write_text(json.dumps({**self.model, "builder": self.model["builderDigest"]}), "utf-8")
        self.assertEqual(live.driver_inventory()[0]["state"], "failed")
        self.assertEqual(live.outdated_drivers(), [])

    def test_inventory_keeps_map_kart_pairs_separate_and_reports_unfinished(self):
        data = {"jobs": {"a": {"args": ["--map", self.track, "--kart", "1636"]},
                         "b": {"args": ["--map", self.track]},
                         "c": {"args": ["--map", "pirate_R01"]}}}
        def best(track, kart, data=None, repeat=None, race=None):
            if track.lower() == "pirate_r01":
                raise SystemExit("尚未完赛")
            return self.trained, f"kart-{kart}"
        with patch.object(newmap, "find_map", side_effect=lambda track: {"track": track}), \
                patch.object(newmap, "best_job", side_effect=best):
            rows = live.driver_inventory(data)
        self.assertEqual({(row["track"], row["kart"], row["repeat"], row["state"]) for row in rows}, {
            (self.track.lower(), 1636, 2, "missing"), (self.track.lower(), 0, 2, "missing"),
            ("pirate_r01", 0, 2, "untrained")})

    def test_inventory_keeps_one_best_driver_per_rhythm(self):
        data = {"jobs": {
            "default": {"args": ["--map", self.track, "--kart", str(self.kart), "--repeat", "2"]},
            "slow": {"args": ["--map", self.track, "--kart", str(self.kart), "--repeat", "4"]},
        }}

        def best(track, kart, data=None, repeat=None, race=None):
            return (10.0 if repeat == 2 else 20.0), f"source-{repeat}"

        with patch.object(newmap, "find_map", return_value={"track": self.track}), \
                patch.object(newmap, "best_job", side_effect=best):
            rows = live.driver_inventory(data)
        by_repeat = {row["repeat"]: row for row in rows}
        self.assertEqual(set(by_repeat), {2, 4})
        self.assertEqual(by_repeat[4]["source"], "source-4")
        self.assertEqual(by_repeat[4]["state"], "missing")
        self.assertEqual(live.driver_id(self.track, self.kart, 4), self.ident + "-rpt4")

    def test_inventory_keeps_one_driver_per_race_setting(self):
        data = {"jobs": {
            "solo": {"args": ["--map", self.track, "--kart", str(self.kart)]},
            "team": {"args": ["--map", self.track, "--kart", str(self.kart),
                               "--mode", "组队", "--speed-tier", "S3"]},
        }}

        def best(track, kart, data=None, repeat=None, race=None):
            return (10.0 if race == ("个人", "国服", "标准") else 8.0), f"source-{race[0]}"

        with patch.object(newmap, "find_map", return_value={"track": self.track}), \
                patch.object(newmap, "best_job", side_effect=best):
            rows = live.driver_inventory(data)
        by_race = {(row["mode"], row["speedTier"]): row for row in rows}
        self.assertEqual(set(by_race), {("个人", "标准"), ("组队", "S3")})
        self.assertEqual(by_race[("组队", "S3")]["source"], "source-组队")
        self.assertEqual(by_race[("组队", "S3")]["state"], "missing")
        self.assertEqual(live.driver_id(self.track, self.kart, race=("组队", "国服", "S3")),
                         self.ident + "-team-cn-s3")

    def test_no_link_models_get_a_driver_of_their_own(self):
        data = {"jobs": {
            "plain": {"args": ["--map", self.track, "--kart", str(self.kart)]},
            "guarded": {"args": ["--map", self.track, "--kart", str(self.kart), "--no-link"]},
        }}
        asked = []

        def best(track, kart, data=None, repeat=None, race=None, no_link=None):
            asked.append(no_link)
            return (12.0, "guarded") if no_link else (10.0, "plain")

        def inventory():
            with patch.object(newmap, "find_map", return_value={"track": self.track}), \
                    patch.object(newmap, "best_job", side_effect=best):
                return {bool(row.get("noLink")): row for row in live.driver_inventory(data)}
        rows = inventory()
        self.assertEqual(set(rows), {False, True})  # the two families are two drivers of one map and kart
        self.assertEqual((rows[False]["source"], rows[True]["source"]), ("plain", "guarded"))
        self.assertEqual((rows[False]["state"], rows[True]["state"]), ("missing", "missing"))
        self.assertEqual(sorted(asked, key=str), [None, True])
        self.assertEqual(live.driver_id(self.track, self.kart, no_link=True), self.ident + "-nolink")
        self.assertEqual(live.driver_id(self.track, self.kart, 4, no_link=True), self.ident + "-nolink-rpt4")
        self.assertEqual(live.driver_id(self.track, self.kart, race=("组队", "国服", "S3"), no_link=True),
                         self.ident + "-team-cn-s3-nolink")
        # Each family's saved driver is its own: the ordinary driver's file says nothing about the other one.
        saved = {**self.model, "kart": self.kart, "source": "guarded", "trained": 12.0}
        (self.drivers / f"{self.ident}-nolink.json").write_text(json.dumps({**saved, "noLink": True}), "utf-8")
        rows = inventory()
        self.assertEqual((rows[False]["state"], rows[True]["state"]), ("missing", "current"))
        # A file in that place that was not made with the guard is not that driver.
        (self.drivers / f"{self.ident}-nolink.json").write_text(json.dumps(saved), "utf-8")
        self.assertEqual(inventory()[True]["state"], "outdated")

    def test_the_no_link_driver_is_made_from_the_no_link_models(self):
        todo = [(self.track, self.kart, 2, live.race_options.DEFAULT, "还没有", 12.0, "guarded", True),
                (self.track, self.kart, 2, live.race_options.DEFAULT, "还没有", 10.0, "plain", False)]
        with patch.object(live, "outdated_drivers", return_value=todo), patch.object(live, "cmd_driver") as driver:
            live.cmd_drivers()
        self.assertEqual([call.args for call in driver.call_args_list],
                         [(self.track, self.kart, 2, live.race_options.DEFAULT, True),
                          (self.track, self.kart, 2, live.race_options.DEFAULT)])

    def test_changed_resource_profile_rebuilds_existing_driver(self):
        (self.drivers / f"{self.ident}.json").write_text(json.dumps({
            **self.model, "kart": self.kart, "profileDigest": "obsolete-profile",
        }), "utf-8")
        with patch.object(live, "cmd_driver") as driver:
            live.cmd_drivers()
        driver.assert_called_once_with(self.track, self.kart, 2, live.race_options.DEFAULT)

    def test_unavailable_kart_is_explicitly_skipped(self):
        with patch.object(live, "driver_profile_digest", side_effect=ValueError("missing real model")), \
                patch.object(live, "cmd_driver") as driver:
            live.cmd_drivers()
        driver.assert_not_called()


if __name__ == "__main__":
    unittest.main()
