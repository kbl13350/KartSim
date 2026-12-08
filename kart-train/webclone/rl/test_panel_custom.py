"""Tests for 自己配一个训练: newmap.py custom, and the panel's buttons for it. Run with python webclone/rl/test_panel_custom.py."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

import newmap
import panel

TRACK = "village_R01"
ROW = {"track": TRACK, "name": "测试赛道", "laps": 2, "gameType": "speed"}


def job(*args, track=TRACK):
    return {"worker": "worker", "status": "done", "args": ["--map", track, *args]}


class NewmapCustomTest(unittest.TestCase):
    """What newmap.py custom hands to the hub."""

    def setUp(self):
        data = {"workers": {"worker": {"approved": True}}, "jobs": {"first": job("--gauge-reward", "100")}}
        self.submitted = []
        for target, name, value in [
            (newmap, "hub", lambda: data),
            (newmap, "find_map", lambda key, trainable=True: ROW),
            (newmap, "free_machine", lambda name, local, queue=False: ["--workers", "8", "--envs", "24"]),
            (newmap, "best_job", lambda track, kart=0, repeat=None, race=None: (100.0, "first")),
            (newmap, "best_seconds", lambda name: 100.0),
            (newmap, "model_of", lambda start, track, kart, data=None, repeat=None, race=None: (*(start.split(":") + ["best"])[:2], Path("model.pt"))),
            (newmap, "submit", lambda machine, base, args: self.submitted.append((base, args)) or base),
            (newmap.farm, "pack", lambda maps: None),
            (newmap.shutil, "copyfile", lambda source, target: None),
        ]:
            self.enterContext(patch.object(target, name, value))
        self.enterContext(patch("builtins.print"))

    def test_nothing_set_is_the_standard_step(self):
        newmap.cmd_train("start", TRACK, "worker", 1.0, False)
        newmap.cmd_custom(TRACK, "worker", 1.0, False)
        newmap.cmd_train("next", TRACK, "worker", 2.0, False)
        newmap.cmd_custom(TRACK, "worker", 2.0, False, start="first")
        (_, first), (base, custom_first), (_, second), (_, custom_second) = self.submitted
        self.assertEqual(custom_first, first)
        self.assertEqual(custom_second, second)
        self.assertEqual(base, f"{TRACK}-x")
        self.assertNotIn("--reverse-start", custom_first)
        self.assertNotIn("--reverse-start", custom_second)

    def test_standard_steps_accept_an_explicit_seed(self):
        newmap.cmd_train("start", TRACK, "worker", 1.0, False, seed=27)
        args = self.submitted[0][1]
        self.assertEqual(args[args.index("--seed") + 1], "27")

    def test_nondefault_rhythm_reaches_args_and_is_named(self):
        newmap.cmd_train("start", TRACK, "worker", 1.0, False, repeat=4)
        newmap.cmd_custom(TRACK, "worker", 1.0, False, repeat=4)
        (train_base, train_args), (custom_base, custom_args) = self.submitted
        self.assertEqual(train_base, f"{TRACK}-s1-rpt4")
        self.assertEqual(train_args[train_args.index("--repeat") + 1], "4")
        self.assertEqual(custom_base, f"{TRACK}-x-rpt4")
        self.assertEqual(custom_args[custom_args.index("--repeat") + 1], "4")

    def test_reverse_specialist_switch_reaches_new_and_continued_jobs(self):
        for start in (None, "first"):
            newmap.cmd_custom(TRACK, "worker", 1.0, False, start=start, switches=["--reverse-start"])
        for _, args in self.submitted:
            self.assertIn("--reverse-start", args)

    def test_settings_reach_the_job_and_read_back_as_its_changes(self):
        newmap.cmd_custom(TRACK, "worker", 0.5, False, kart=1430, start="first:last", tag="wsp2", switches=["--flying-start"],
                          settings={"--wall-speed-penalty": 2.0, "--seed": 3, "--wall-penalty": 0.4})
        base, args = self.submitted[0]
        self.assertEqual(base, f"{TRACK}-x-k1430-wsp2")
        self.assertEqual(args[-9:], ["--init", "first-last.pt", "--gauge-reward", "0", "--wall-speed-penalty", "2", "--seed", "3", "--flying-start"])
        self.assertNotIn("--wall-penalty", args)  # a standard value is left to train.py, as the standard steps leave it
        self.assertEqual(newmap.settings_of({"args": args}), {"--wall-speed-penalty": 2.0, "--seed": 3})
        self.assertEqual(newmap.start_of({"args": args}, {"first"}), ("first", "last"))

    def test_refuses_what_it_cannot_run(self):
        for wrong in ({"settings": {"--wall-penalty": 99.0}}, {"tag": "2x"}, {"switches": ["--equal-branch-progress"]}):
            with self.assertRaises(SystemExit, msg=wrong):
                newmap.cmd_custom(TRACK, "worker", 1.0, False, **wrong)
        self.assertEqual(self.submitted, [])

    def test_dry_run_submits_nothing(self):
        newmap.cmd_custom(TRACK, "worker", 1.0, False, settings={"--entropy": 0.02}, dry_run=True)
        self.assertEqual(self.submitted, [])

    def test_ksv_reference_reaches_the_job_with_its_weights(self):
        ident = "0123456789ab"
        with tempfile.TemporaryDirectory() as folder:
            state, pack = Path(folder) / "state", Path(folder) / "pack"
            (state / "ksv-references").mkdir(parents=True)
            pack.mkdir()
            (state / "ksv-references" / f"{ident}.json").write_text(
                json.dumps({"track": TRACK, "source": "mine.ksv"}), encoding="utf-8")
            with patch.object(newmap.farm, "STATE", state), patch.object(newmap.farm, "PACK", pack):
                newmap.cmd_custom(TRACK, "worker", 1.0, False,
                                  settings={"--ksv-time-reward": 1.0, "--ksv-route-reward": 0.5},
                                  ksv_reference=ident)
        base, args = self.submitted[0]
        self.assertTrue(base.endswith("-ksv"))
        self.assertEqual(args[args.index("--ksv-reference") + 1], f"ksv-ref-{ident}.json")
        self.assertEqual(args[args.index("--ksv-time-reward") + 1], "1")
        self.assertEqual(args[args.index("--ksv-route-reward") + 1], "0.5")

    def test_ksv_weights_need_a_reference_and_a_reference_needs_weights(self):
        with self.assertRaises(SystemExit):
            newmap.cmd_custom(TRACK, "worker", 1.0, False, settings={"--ksv-time-reward": 1.0})
        with self.assertRaises(SystemExit):
            newmap.cmd_custom(TRACK, "worker", 1.0, False, settings={"--ksv-start": 0.5})
        with self.assertRaises(SystemExit):
            newmap.cmd_custom(TRACK, "worker", 1.0, False, ksv_reference="0123456789ab")

    def custom_with_reference(self, reference, settings):
        ident = "0123456789ab"
        with tempfile.TemporaryDirectory() as folder:
            state, pack = Path(folder) / "state", Path(folder) / "pack"
            (state / "ksv-references").mkdir(parents=True)
            pack.mkdir()
            (state / "ksv-references" / f"{ident}.json").write_text(json.dumps(reference), encoding="utf-8")
            with patch.object(newmap.farm, "STATE", state), patch.object(newmap.farm, "PACK", pack):
                newmap.cmd_custom(TRACK, "worker", 1.0, False, start="first", settings=settings, ksv_reference=ident)

    def test_ksv_practice_starts_alone_are_enough_for_a_reference(self):
        self.custom_with_reference({"track": TRACK, "source": "mine.ksv", "starts": [[100, 0, 0, 0, 1, 0, 70, 3, 1]]},
                                   {"--ksv-start": 0.5})
        base, args = self.submitted[0]
        self.assertTrue(base.endswith("-ksv"))
        self.assertEqual(args[args.index("--ksv-start") + 1], "0.5")
        self.assertEqual(args[args.index("--ksv-reference") + 1], "ksv-ref-0123456789ab.json")
        for flag in ("--ksv-time-reward", "--ksv-route-reward"):
            self.assertNotIn(flag, args)

    def test_ksv_practice_starts_need_a_reference_that_has_them(self):
        with self.assertRaises(SystemExit):
            self.custom_with_reference({"track": TRACK, "source": "old.ksv"}, {"--ksv-start": 0.5})
        with self.assertRaises(SystemExit):
            self.custom_with_reference({"track": TRACK, "source": "drift.ksv", "starts": []},
                                       {"--ksv-start": 0.5, "--ksv-route-reward": 0.3})
        self.assertEqual(self.submitted, [])
        # The line reward alone still works with such a reference.
        self.custom_with_reference({"track": TRACK, "source": "old.ksv"}, {"--ksv-route-reward": 0.3})
        self.assertEqual(len(self.submitted), 1)


class SettingsTest(unittest.TestCase):
    def test_changes_are_measured_against_the_standard_step_of_the_same_kind(self):
        self.assertEqual(newmap.settings_of(job("--gauge-reward", "100")), {})
        self.assertEqual(newmap.settings_of(job()), {"--gauge-reward": 0.0})  # from scratch, the standard is 100
        self.assertEqual(newmap.settings_of(job("--init", "a.pt", "--gauge-reward", "0", "--seed", "1", "--wall-penalty", "0.4")), {})
        self.assertEqual(newmap.settings_of(job("--init", "a.pt", "--gauge-reward", "100")), {"--gauge-reward": 100.0})

    def test_start_of_names_the_job_and_which_model(self):
        names = {"a", "b-last"}
        self.assertEqual(newmap.start_of(job("--init", "a.pt"), names), ("a", "best"))
        self.assertEqual(newmap.start_of(job("--init", "a-last.pt"), names), ("a", "last"))
        self.assertEqual(newmap.start_of(job("--init", "b-last.pt"), names), ("b-last", "best"))
        self.assertIsNone(newmap.start_of(job("--init", "gone.pt"), names))
        self.assertIsNone(newmap.start_of(job(), names))

    def test_model_of_takes_only_saved_models_of_this_map_and_kart(self):
        data = {"jobs": {"mine": job(), "other-kart": job("--kart", "1430"), "other-map": job(track="forest_R02")}}
        with tempfile.TemporaryDirectory() as folder, patch.object(newmap.farm, "RUNS", Path(folder)):
            for name in data["jobs"]:
                (Path(folder) / name).mkdir()
                (Path(folder) / name / "last.pt").touch()
            self.assertEqual(newmap.model_of("mine:last", TRACK, 0, data), ("mine", "last", Path(folder) / "mine" / "last.pt"))
            for wrong in ("mine", "mine:first", "other-kart:last", "other-map:last", "nobody:last"):
                with self.assertRaises(SystemExit, msg=wrong):
                    newmap.model_of(wrong, TRACK, 0, data)


class PanelCustomTest(unittest.TestCase):
    """What the panel's buttons turn into."""

    def setUp(self):
        self.enterContext(patch.object(panel.farm, "LOCAL_ONLY", False))
        for name, value in [("tracks", [ROW]), ("hub_data", {"jobs": {"first": job()}, "workers": {"worker": {}}}),
                            ("karts", [{"id": 0, "name": "练习车"}, {"id": 1430, "name": "测试车"}])]:
            self.enterContext(patch.object(panel, name, return_value=value))
        self.ran = self.enterContext(patch.object(panel, "run"))
        self.body = {"action": "custom", "track": TRACK, "machine": "worker", "hours": 0.5, "kart": 1430}

    def test_the_form_becomes_the_command(self):
        panel.act({**self.body, "start": "first:last", "settings": {"--wall-speed-penalty": 2, "--seed": 3.0, "--lr": 0.0001},
                   "switches": ["--flying-start"], "tag": "wsp2", "queue": True})
        self.ran.assert_called_once_with("custom", TRACK, "worker", "0.5", "--kart", "1430", "--from", "first:last",
                                         "--wall-speed-penalty", "2.0", "--seed", "3", "--lr", "0.0001",
                                         "--flying-start", "--tag", "wsp2", "--queue")

    def test_an_untouched_form_is_the_bare_command(self):
        panel.act({**self.body, "kart": 0, "start": None, "settings": {}, "switches": [], "tag": "", "queue": False})
        args = self.ran.call_args.args
        self.assertEqual(args[:4], ("custom", TRACK, "worker", "0.5"))
        self.assertEqual(args[-2], "--seed")
        self.assertGreaterEqual(int(args[-1]), 0)
        self.assertLess(int(args[-1]), 1_000_000)

    def test_default_seed_is_generated_for_each_panel_submission(self):
        with patch.object(panel.secrets, "randbelow", side_effect=[27, 8042]):
            panel.act({**self.body, "settings": {}, "switches": []})
            panel.act({**self.body, "settings": {}, "switches": []})
        self.assertEqual(self.ran.call_args_list[0].args[-2:], ("--seed", "27"))
        self.assertEqual(self.ran.call_args_list[1].args[-2:], ("--seed", "8042"))

    def test_manual_seed_is_preserved(self):
        with patch.object(panel.secrets, "randbelow", side_effect=AssertionError("seed should be kept")):
            for seed in (1, 3):
                panel.act({**self.body, "settings": {"--seed": seed}, "switches": []})
        self.assertEqual([call.args[-2:] for call in self.ran.call_args_list], [("--seed", "1"), ("--seed", "3")])

    def test_continue_job_keeps_its_settings_and_only_changes_hours(self):
        old = {"worker": "worker", "status": "done", "args": [
            "--map", TRACK, "--kart", "1430", "--hours", "2", "--gauge-reward", "0",
            "--wall-speed-penalty", "2", "--repeat", "4", "--seed", "7", "--flying-start"]}
        with patch.object(panel, "hub_data", return_value={"jobs": {"old": old}, "workers": {"worker": {}}}), \
                patch.object(panel.newmap, "model_of", return_value=("old", "best", Path("model.pt"))):
            panel.act({"action": "continue-job", "job": "old", "hours": 3.5})
        self.ran.assert_called_once_with("custom", TRACK, "worker", "3.5", "--repeat", "4", "--kart", "1430", "--from", "old",
                                         "--wall-speed-penalty", "2.0", "--seed", "7", "--flying-start")

    def test_continue_job_falls_back_to_the_last_model(self):
        old = {"worker": "worker", "status": "stopped", "args": ["--map", TRACK, "--hours", "1", "--seed", "9"]}
        models = [SystemExit("no best model"), ("old", "last", Path("last.pt"))]
        with patch.object(panel, "hub_data", return_value={"jobs": {"old": old}, "workers": {"worker": {}}}), \
                patch.object(panel.newmap, "model_of", side_effect=models):
            panel.act({"action": "continue-job", "job": "old", "hours": 1.5})
        self.ran.assert_called_once_with("custom", TRACK, "worker", "1.5", "--from", "old:last", "--seed", "9")

    def references(self, **stored):
        """Stored KSV references by id, in a folder of their own."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for ident, reference in stored.items():
            (folder / f"{ident}.json").write_text(json.dumps(reference), encoding="utf-8")
        self.enterContext(patch.object(panel, "KSV_REFERENCES", folder))
        panel.CACHE.clear()
        self.addCleanup(panel.CACHE.clear)

    KSV_JOB = {"worker": "worker", "status": "done", "args": [
        "--map", TRACK, "--kart", "1430", "--hours", "1", "--seed", "5",
        "--ksv-reference", "ksv-ref-0123456789ab.json",
        "--ksv-start", "0.5", "--ksv-route-reward", "0.3"]}

    def test_continue_job_keeps_its_ksv_reference_and_settings(self):
        self.references(**{"0123456789ab": {"track": TRACK, "source": "vega.ksv", "starts": [[1] * 9]}})
        with patch.object(panel, "hub_data", return_value={"jobs": {"old": self.KSV_JOB}, "workers": {"worker": {}}}), \
                patch.object(panel.newmap, "model_of", return_value=("old", "best", Path("model.pt"))):
            panel.act({"action": "continue-job", "job": "old", "hours": 2})
        args = self.ran.call_args.args
        self.assertEqual(args[args.index("--ksv-reference") + 1], "0123456789ab")
        self.assertEqual(args[args.index("--ksv-start") + 1], "0.5")
        self.assertEqual(args[args.index("--ksv-route-reward") + 1], "0.3")

    def test_continue_job_whose_reference_is_gone_goes_on_without_ksv(self):
        self.references()
        with patch.object(panel, "hub_data", return_value={"jobs": {"old": self.KSV_JOB}, "workers": {"worker": {}}}), \
                patch.object(panel.newmap, "model_of", return_value=("old", "best", Path("model.pt"))):
            self.assertTrue(panel.act({"action": "continue-job", "job": "old", "hours": 2}))
        args = self.ran.call_args.args
        for flag in ("--ksv-reference", "--ksv-start", "--ksv-time-reward", "--ksv-route-reward"):
            self.assertNotIn(flag, args)
        self.assertEqual(args[args.index("--seed") + 1], "5")

    def test_custom_sends_a_stored_ksv_reference(self):
        self.references(**{"0123456789ab": {"track": TRACK, "source": "vega.ksv", "starts": [[1] * 9]},
                           "ba9876543210": {"track": TRACK, "source": "drift.ksv", "starts": []},
                           "cccccccccccc": {"track": "beach_R01", "source": "beach.ksv", "starts": [[1] * 9]}})
        panel.act({**self.body, "ksvReference": "0123456789ab", "settings": {"--ksv-start": 0.5, "--ksv-route-reward": 0.3}})
        args = self.ran.call_args.args
        self.assertEqual(args[args.index("--ksv-reference") + 1], "0123456789ab")
        self.assertEqual(args[args.index("--ksv-start") + 1], "0.5")
        self.ran.reset_mock()
        for wrong in ({"ksvReference": "0123456789ab"},                                       # nothing to do with it
                      {"ksvReference": "ffffffffffff", "settings": {"--ksv-start": 0.5}},     # not stored
                      {"ksvReference": "../secret", "settings": {"--ksv-start": 0.5}},
                      {"ksvReference": "cccccccccccc", "settings": {"--ksv-start": 0.5}},     # another map
                      {"ksvReference": "ba9876543210", "settings": {"--ksv-start": 0.5}},     # no clean moment in it
                      {"settings": {"--ksv-start": 0.5}}):                                    # no reference
            self.assertFalse(panel.act({**self.body, **wrong})["ok"], wrong)
        self.ran.assert_not_called()
        # The line reward alone works with a recording that has no clean moment.
        self.assertTrue(panel.act({**self.body, "ksvReference": "ba9876543210", "settings": {"--ksv-route-reward": 0.3}}))
        self.ran.assert_called_once()

    def test_job_rows_name_their_ksv_reference(self):
        self.references(**{"0123456789ab": {"track": TRACK, "source": "vega.ksv", "player": "VEGA", "timeMs": 93551,
                                            "starts": [[1] * 9, [2] * 9]}})
        self.assertEqual(panel.ksv_reference_of(self.KSV_JOB),
                         {"id": "0123456789ab", "name": "vega.ksv", "player": "VEGA", "time": 93.551, "starts": 2})
        self.assertIsNone(panel.ksv_reference_of(job()))
        races = {"behind": [(0.5, "finished", 98.288)], "ahead": [(0.5, "finished", 93.0)], "none": []}
        data = {"workers": {}, "jobs": {name: dict(self.KSV_JOB) for name in races}}
        with patch.object(panel.newmap, "races", side_effect=lambda name: races[name]), \
                patch.object(panel.newmap, "race_collision_counts", return_value=[]), \
                patch.object(panel, "pace", return_value=None):
            rows = {row["name"]: row for row in panel.jobs(data)}
        self.assertEqual(rows["behind"]["ksvReference"]["id"], "0123456789ab")
        self.assertIn("KSV 参考 vega.ksv（93.551 秒，最好成绩还差 4.74 秒）", rows["behind"]["extras"])
        self.assertIn("KSV 参考 vega.ksv（93.551 秒，最好成绩已快过它 0.55 秒）", rows["ahead"]["extras"])
        self.assertIn("KSV 参考 vega.ksv（93.551 秒）", rows["none"]["extras"])
        self.assertIn("KSV 走线起步 0.5", rows["none"]["extras"])

    def test_reference_choices_are_this_maps_single_driver_recordings(self):
        def entry(path, track, seconds, players=1, **more):
            return {"path": path, "name": path, "ok": True, "track": track, "bestSeconds": seconds, "playerCount": players,
                    "participants": [{"name": f"车手{n}", "kart": 1430} for n in range(players)], **more}
        scan = {"entries": [entry("slow.ksv", TRACK, 99.5), entry("fast.ksv", "Village_r01", 93.551),
                            entry("copy.ksv", TRACK, 93.551, duplicateOf="fast.ksv"), entry("many.ksv", TRACK, 90.0, players=3),
                            entry("other.ksv", "beach_R01", 80.0), {**entry("bad.ksv", TRACK, None), "ok": False}]}
        with patch.object(panel.ksv_library, "scan", return_value=scan):
            choices = panel.ksv_reference_choices(TRACK)["choices"]
        self.assertEqual([row["path"] for row in choices], ["fast.ksv", "slow.ksv"])
        self.assertEqual(choices[0], {"path": "fast.ksv", "name": "fast.ksv", "player": "车手0", "kart": 1430,
                                      "kartName": "测试车", "seconds": 93.551})

    def test_continue_job_without_ksv_never_adds_ksv_rewards(self):
        old = {"worker": "worker", "status": "done", "args": [
            "--map", TRACK, "--kart", "1430", "--hours", "1", "--seed", "5"]}
        with patch.object(panel, "hub_data", return_value={"jobs": {"old": old}, "workers": {"worker": {}}}), \
                patch.object(panel.newmap, "model_of", return_value=("old", "best", Path("model.pt"))):
            panel.act({"action": "continue-job", "job": "old", "hours": 2})
        args = self.ran.call_args.args
        for flag in ("--ksv-reference", "--ksv-time-reward", "--ksv-route-reward"):
            self.assertNotIn(flag, args)

    def test_simple_steps_dispatch_with_random_seeds(self):
        with patch.object(panel.secrets, "randbelow", side_effect=[11, 22]):
            panel.act({"action": "start", "track": TRACK, "machine": "worker", "hours": 1, "kart": 0, "repeat": 4})
            panel.act({"action": "next", "track": TRACK, "machine": "worker", "hours": 2, "kart": 0, "repeat": 4})
        first, second = (call.args for call in self.ran.call_args_list)
        self.assertEqual(first[:6], ("start", TRACK, "worker", "1", "--repeat", "4"))
        self.assertEqual(first[-2:], ("--seed", "11"))
        self.assertEqual(second[:6], ("next", TRACK, "worker", "2", "--repeat", "4"))
        self.assertEqual(second[-2:], ("--seed", "22"))

    def test_simple_step_keeps_an_explicit_seed(self):
        panel.act({"action": "start", "track": TRACK, "machine": "worker", "hours": 1, "kart": 0, "seed": 7})
        self.assertEqual(self.ran.call_args.args[-2:], ("--seed", "7"))

    def test_reverse_specialist_form_switch_becomes_the_command(self):
        panel.act({**self.body, "switches": ["--reverse-start"]})
        args = self.ran.call_args.args
        self.assertEqual(args[:6], ("custom", TRACK, "worker", "0.5", "--kart", "1430"))
        self.assertEqual(args[-1], "--reverse-start")
        self.assertEqual(args[-3], "--seed")
        self.assertGreaterEqual(int(args[-2]), 0)
        self.assertLess(int(args[-2]), 1_000_000)

    def test_replay_probe_and_delete_use_the_selected_rhythm(self):
        with patch.object(panel, "background", return_value={"ok": True}) as background:
            panel.act({"action": "replay", "track": TRACK, "kart": 0, "repeat": 4})
        self.assertEqual(background.call_args.args[2:], ("replay", TRACK, "--repeat", "4"))
        with patch.object(panel.newmap, "latest_first_checkpoint", return_value="source"), \
                patch.object(panel, "background", return_value={"ok": True}) as background:
            panel.act({"action": "probe", "track": TRACK, "kart": 0, "repeat": 4})
        self.assertEqual(background.call_args.args[2:], ("probe", TRACK, "--repeat", "4"))
        with patch.object(panel.newmap, "probe_replays", return_value=[Path("old.ksv")]):
            panel.act({"action": "probe-delete", "track": TRACK, "kart": 0, "repeat": 4})
        self.ran.assert_called_once_with("probe-delete", TRACK, "--repeat", "4")

    def test_positions_are_validated_against_the_selected_track(self):
        course = {"sections": [{"id": 0, "start": [0, 0]}, {"id": 1, "start": None}, {"id": 2, "start": [20, 0]}]}
        with patch.object(panel, "track_sections", return_value=course):
            for settings in ({"--start-section": 1}, {"--start-section": 99},
                             {"--local-wall-penalty": 2},
                             {"--local-section-start": 2, "--local-section-end": 0},
                             {"--local-section-start": 0, "--local-section-end": 99}):
                self.assertFalse(panel.act({**self.body, "settings": settings})["ok"], settings)
            self.ran.assert_not_called()
            panel.act({**self.body, "settings": {"--start-section": 0, "--local-wall-penalty": 2,
                                                "--local-section-start": 0, "--local-section-end": 2}})
        args = self.ran.call_args.args
        self.assertEqual(args[:4], ("custom", TRACK, "worker", "0.5"))
        self.assertEqual(args[4:-2], ("--kart", "1430", "--start-section", "0",
                                     "--local-wall-penalty", "2.0", "--local-section-start", "0", "--local-section-end", "2"))
        self.assertEqual(args[-2], "--seed")
        self.assertGreaterEqual(int(args[-1]), 0)
        self.assertLess(int(args[-1]), 1_000_000)

    def test_refuses_what_the_command_does_not_take(self):
        for wrong in ({"settings": {"--gamma": 0.9}}, {"settings": {"--seed": 1.5}}, {"settings": {"--seed": "3"}}, {"settings": {"--lr": True}},
                      {"switches": ["--resume"]}, {"tag": "a b"}, {"start": "nobody"}, {"start": "first:best.pt"}, {"hours": 99},
                      {"machine": "stranger"}, {"kart": 7}, {"settings": {"--shortcut-reward": 1}},
                      {"switches": ["--equal-branch-progress"]},
                      {"settings": {"--ksv-time-reward": 1}}, {"ksvReference": "0123456789ab"}):
            self.assertFalse(panel.act({**self.body, **wrong})["ok"], wrong)
        self.ran.assert_not_called()

    def test_replay_of_one_job(self):
        with patch.object(panel, "background") as background:
            panel.act({"action": "replay", "track": TRACK, "kart": 0, "job": "first:last"})
            self.assertEqual(background.call_args.args[2:], ("replay", TRACK, "--job", "first:last"))
            self.assertFalse(panel.act({"action": "replay", "track": TRACK, "kart": 0, "job": "nobody"})["ok"])
            self.assertEqual(background.call_count, 1)

    def test_the_job_table_tells_what_a_job_changed_and_its_recent_level(self):
        data = {"workers": {}, "jobs": {"first": job("--gauge-reward", "100"),
                                         "tried": job("--init", "first-last.pt", "--gauge-reward", "0", "--seed", "37",
                                                      "--wall-speed-penalty", "2", "--flying-start",
                                                      "--shortcut-reward", "5", "--equal-branch-progress")}}
        races = [(0.1 * n, "finished", 100.0 + n) for n in range(12)] + [(1.3, "crashed", 0.0)]
        panel.CACHE.clear()
        self.addCleanup(panel.CACHE.clear)
        with patch.object(panel.newmap, "races", return_value=races):
            first, tried = panel.jobs(data)
        self.assertEqual(first["extras"], [])
        self.assertIsNone(first["seed"])
        self.assertIsNone(first["start"])
        self.assertEqual(tried["extras"], ["撞墙掉速扣分 2", "带速起步"])
        self.assertEqual(tried["repeat"], 2)
        self.assertEqual(tried["frequency"], "31.25 Hz")
        self.assertNotIn("--shortcut-reward", tried["settings"])
        self.assertNotIn("--equal-branch-progress", tried["switches"])
        self.assertEqual(tried["seed"], 37)
        self.assertEqual(tried["start"], ("first", "last"))
        self.assertEqual(tried["recent"], {"median": 107.0, "finished": 9, "races": 10})


class FrequencyIsolationTest(unittest.TestCase):
    """A model trained at one decision rhythm is never used as another rhythm's best or starting point."""

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runs = folder / "runs"
        for name in ("quick", "slow"):
            (self.runs / name).mkdir(parents=True)
            (self.runs / name / "best.pt").write_bytes(b"model")
            (self.runs / name / "last.pt").write_bytes(b"model")
        self.enterContext(patch.object(newmap.farm, "RUNS", self.runs))
        self.enterContext(patch.object(newmap, "best_seconds",
                                       side_effect=lambda name: 100.0 if name == "quick" else 200.0))
        self.data = {"jobs": {
            "quick": {"status": "done", "exit": 0, "submitted": 1,
                      "args": ["--map", TRACK, "--repeat", "2"]},
            "slow": {"status": "done", "exit": 0, "submitted": 2,
                     "args": ["--map", TRACK, "--repeat", "4"]},
        }}

    def test_best_job_stays_inside_one_rhythm(self):
        self.assertEqual(newmap.best_job(TRACK, 0, self.data, repeat=2), (100.0, "quick"))
        self.assertEqual(newmap.best_job(TRACK, 0, self.data, repeat=4), (200.0, "slow"))
        with self.assertRaises(SystemExit):
            newmap.best_job(TRACK, 0, self.data, repeat=8)

    def test_first_step_sources_stay_inside_one_rhythm(self):
        self.assertEqual(newmap.latest_first_job(TRACK, 0, self.data, repeat=2), "quick")
        self.assertEqual(newmap.latest_first_job(TRACK, 0, self.data, repeat=4), "slow")
        self.assertIsNone(newmap.latest_first_job(TRACK, 0, self.data, repeat=8))
        self.assertEqual(newmap.latest_first_checkpoint(TRACK, 0, self.data, repeat=4), "slow")

    def test_model_of_refuses_a_model_from_another_rhythm(self):
        self.assertEqual(newmap.model_of("slow", TRACK, 0, self.data, repeat=4),
                         ("slow", "best", self.runs / "slow" / "best.pt"))
        with self.assertRaisesRegex(SystemExit, "不能用于"):
            newmap.model_of("slow", TRACK, 0, self.data, repeat=2)

    def test_saved_replays_stay_inside_one_rhythm(self):
        ghosts = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(newmap, "GHOSTS", ghosts))
        default = ghosts / f"{TRACK}_AI_100000.ksv"
        marked = ghosts / f"{TRACK}_AI-rpt4_90000.ksv"
        legacy = ghosts / f"{TRACK}_AI_95000.ksv"
        for path in (default, marked, legacy):
            path.write_bytes(b"replay")
        legacy.with_suffix(".rules.json").write_text(json.dumps({"source": f"{TRACK}-s2-rpt4"}), "utf-8")
        probe = ghosts / f"{TRACK}_AI-probe-rpt4_80000.ksv"
        probe.write_bytes(b"probe")

        self.assertEqual([(path.name, ms) for path, _, ms in newmap.replays(0, TRACK, repeat=2)],
                         [(default.name, 100_000)])
        self.assertEqual({path.name for path, _, _ in newmap.replays(0, TRACK, repeat=4)},
                         {marked.name, legacy.name})
        self.assertEqual({path.name for path, _, _ in newmap.replays(0, TRACK)},
                         {default.name, marked.name, legacy.name})
        self.assertEqual([path.name for path, _, _ in newmap.probe_replays(0, TRACK, repeat=4)],
                         [probe.name])
        self.assertEqual(newmap.replay_repeat(legacy), 4)

    def test_panel_detail_uses_only_the_selected_rhythm_for_best_times(self):
        rows = [
            {"name": "quick", "map": TRACK, "kart": 0, "repeat": 2, "best": 100.0, "active": False,
             "statusText": "已结束", "hours": 1.0, "planned": 1.0, "machine": "worker", "oldRules": False},
            {"name": "slow", "map": TRACK, "kart": 0, "repeat": 4, "best": 200.0, "active": False,
             "statusText": "已结束", "hours": 1.0, "planned": 1.0, "machine": "worker", "oldRules": False},
        ]
        for item in [
            patch.object(panel, "tracks", return_value=[ROW]),
            patch.object(panel, "hub_data", return_value={"jobs": {}}),
            patch.object(panel, "jobs", return_value=rows),
            patch.object(panel, "karts", return_value=[{"id": 0, "name": "练习车"}]),
            patch.object(panel, "own_recording", return_value=("none", None, None)),
            patch.object(panel.newmap, "replays", return_value=[]),
            patch.object(panel.newmap, "probe_replays", return_value=[]),
            patch.object(panel.newmap, "latest_first_job", return_value=None),
            patch.object(panel.newmap, "latest_first_checkpoint", return_value=None),
            patch.object(panel, "verified_drivers", return_value={}),
            patch.object(panel, "borrowable", return_value=[]),
        ]:
            self.enterContext(item)
        fast, slow = panel.detail(TRACK, 0, 2), panel.detail(TRACK, 0, 4)
        self.assertEqual(fast["mapBest"], 100.0)
        self.assertEqual(slow["mapBest"], 200.0)
        self.assertEqual(fast["allKarts"][0]["best"], 100.0)
        self.assertEqual(slow["allKarts"][0]["best"], 200.0)
        self.assertEqual({job["name"] for job in fast["jobs"]}, {"quick", "slow"})


if __name__ == "__main__":
    unittest.main()
