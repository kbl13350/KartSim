"""Tests for 跨赛道起步: a run that starts from a model trained on another track.

newmap.py custom --from 任务 --cross-track, and the panel's list and button for it.
Run with python webclone/rl/test_cross_track.py."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import newmap
import panel

TRACK = "china_R03"
DONOR_TRACK = "village_R01"
ROW = {"track": TRACK, "name": "新图", "laps": 2, "gameType": "speed"}
RACE_LINE = "RACE round=20 hours={hours} {outcome} {seconds} s\n"


def job(*args, track=DONOR_TRACK, **more):
    return {"worker": "worker", "status": "done", "args": ["--map", track, *args], **more}


class Runs:
    """A farm/state/runs folder with the files the rules read."""

    def __init__(self, test):
        self.folder = Path(test.enterContext(tempfile.TemporaryDirectory()))
        test.enterContext(patch.object(newmap.farm, "RUNS", self.folder))

    def add(self, name, races=((0.5, "finished", 95.0),), files=("best.pt", "last.pt"), config=None):
        run = self.folder / name
        run.mkdir()
        for file in files:
            (run / file).touch()
        (run / "log.txt").write_text("".join(RACE_LINE.format(hours=hours, outcome=outcome, seconds=seconds)
                                             for hours, outcome, seconds in races), "utf-8")
        if config is not None:
            (run / "config.json").write_text(json.dumps(config), "utf-8")
        return name


class CrossStartRulesTest(unittest.TestCase):
    """Which models of other tracks may start a run here."""

    def setUp(self):
        self.runs = Runs(self)

    def problem(self, name, entry, repeat=2, race=newmap.race_options.DEFAULT, track=TRACK):
        return newmap.cross_start_problem(name, entry, track, repeat, race)

    def test_a_finished_model_of_another_track_qualifies_whatever_its_kart(self):
        self.runs.add("donor")
        self.assertEqual(self.problem("donor", job()), "")
        self.assertEqual(self.problem("donor", job("--kart", "1430")), "")

    def test_this_tracks_own_jobs_are_not_cross_track(self):
        self.runs.add("mine")
        self.assertIn("同一张图", self.problem("mine", job(track=TRACK)))
        self.assertIn("同一张图", self.problem("mine", job(track=TRACK.upper())))

    def test_the_decision_rhythm_must_match(self):
        self.runs.add("fast")
        self.assertIn("同频率", self.problem("fast", job("--repeat", "1")))
        self.assertEqual(self.problem("fast", job("--repeat", "1"), repeat=1), "")

    def test_mode_and_speed_must_match_but_the_build_may_differ(self):
        self.runs.add("donor")
        other = next(mode for mode in newmap.race_options.MODES if mode != newmap.race_options.DEFAULT_MODE)
        self.assertIn("同模式、同速度", self.problem("donor", job("--mode", other)))
        built = newmap.race_options.normalize(*newmap.race_options.DEFAULT[:3], "e1080h1080w1080b1080c132393")
        self.assertEqual(self.problem("donor", job(), race=built), "")

    def test_a_model_that_never_finished_a_race_is_refused(self):
        self.runs.add("crashes", races=((0.5, "timeout", 300.0),))
        self.runs.add("silent", races=())
        self.assertIn("还没有跑完过整场", self.problem("crashes", job()))
        self.assertIn("还没有跑完过整场", self.problem("silent", job()))

    def test_an_imported_model_has_no_races_of_its_own_and_still_qualifies(self):
        self.runs.add("import-abc", races=())
        self.assertEqual(self.problem("import-abc", job(imported={"filename": "village_R01-k0-best-95.000.pt"})), "")

    def test_the_retired_input_layout_is_refused(self):
        self.runs.add("old", config={"finish_aware": False})
        self.runs.add("new", config={"finish_aware": True})
        self.assertIn("旧输入格式", self.problem("old", job()))
        self.assertEqual(self.problem("new", job()), "")

    def test_cross_model_of_names_the_file_and_refuses_what_the_rules_refuse(self):
        self.runs.add("donor")
        self.runs.add("only-last", files=("last.pt",))
        self.runs.add("mine")
        data = {"jobs": {"donor": job(), "only-last": job(), "mine": job(track=TRACK)}}
        self.assertEqual(newmap.cross_model_of("donor", TRACK, data), ("donor", "best", self.runs.folder / "donor" / "best.pt"))
        self.assertEqual(newmap.cross_model_of("donor:last", TRACK, data), ("donor", "last", self.runs.folder / "donor" / "last.pt"))
        for wrong in ("mine", "nobody", "donor:first", "only-last"):
            with self.assertRaises(SystemExit, msg=wrong):
                newmap.cross_model_of(wrong, TRACK, data)

    def test_first_finish_is_the_first_timed_race_that_reached_the_line(self):
        self.runs.add("learner", races=((0.1, "timeout", 300.0), (0.2, "finished", 130.0), (0.3, "finished", 120.0)))
        self.runs.add("never", races=((0.1, "timeout", 300.0),))
        self.assertEqual(newmap.first_finish("learner"), 0.2)
        self.assertIsNone(newmap.first_finish("never"))
        self.assertIsNone(newmap.first_finish("no-such-job"))


class CrossTrackDispatchTest(unittest.TestCase):
    """What newmap.py custom --cross-track hands to the hub."""

    def setUp(self):
        self.runs = Runs(self)
        self.runs.add("donor")
        self.data = {"workers": {"worker": {"approved": True}},
                     "jobs": {"donor": job("--kart", "1587", "--gauge-reward", "0", "--init", "x.pt")}}
        self.submitted, self.copied, self.printed = [], [], []
        pack = self.runs.folder.parent / "pack"
        for target, name, value in [
            (newmap, "hub", lambda: self.data),
            (newmap, "find_map", lambda key, trainable=True: ROW),
            (newmap, "maps", lambda: [ROW, {"track": DONOR_TRACK, "name": "老图"}]),
            (newmap, "free_machine", lambda name, local, queue=False: ["--workers", "8", "--envs", "24"]),
            (newmap, "submit", lambda machine, base, args: self.submitted.append((base, args)) or base),
            (newmap.farm, "pack", lambda maps: None),
            (newmap.farm, "PACK", pack),
            (newmap.shutil, "copyfile", lambda source, target: self.copied.append((Path(source), Path(target)))),
        ]:
            self.enterContext(patch.object(target, name, value))
        self.enterContext(patch("builtins.print", lambda *words, **_: self.printed.append(" ".join(map(str, words)))))

    def test_it_starts_from_the_other_tracks_model_with_the_first_steps_settings(self):
        newmap.cmd_custom(TRACK, "worker", 1.0, False, kart=1587, start="donor", cross_track=True)
        (base, args), = self.submitted
        self.assertEqual(base, f"{TRACK}-x-k1587-xt")
        self.assertEqual(args[args.index("--init") + 1], "donor.pt")
        self.assertEqual(args[args.index("--borrow-track") + 1], DONOR_TRACK)
        self.assertEqual(args[args.index("--gauge-reward") + 1], str(newmap.GAUGE_REWARD))  # the new map is still to learn
        self.assertNotIn("--borrow-kart", args)  # the same kart
        self.assertEqual(self.copied, [(self.runs.folder / "donor" / "best.pt", newmap.farm.PACK / "donor.pt")])
        self.assertEqual(newmap.settings_of({"args": args}), {})  # nothing differs from a first step
        self.assertIn("跨赛道起步", self.printed[0])
        self.assertIn("老图", self.printed[0])

    def test_another_karts_model_is_recorded_and_the_last_network_can_be_used(self):
        newmap.cmd_custom(TRACK, "worker", 1.0, False, kart=0, start="donor:last", cross_track=True, tag="try1")
        (base, args), = self.submitted
        self.assertEqual(base, f"{TRACK}-x-xt-try1")
        self.assertEqual(args[args.index("--init") + 1], "donor-last.pt")
        self.assertEqual(args[args.index("--borrow-kart") + 1], "1587")
        self.assertNotIn("--kart", args[:args.index("--init")])

    def test_what_the_form_sets_wins_over_the_first_steps_standard(self):
        newmap.cmd_custom(TRACK, "worker", 1.0, False, kart=1587, start="donor", cross_track=True,
                          settings={"--gauge-reward": 0.0, "--entropy": 0.03})
        args = self.submitted[0][1]
        self.assertEqual(args[args.index("--gauge-reward") + 1], "0")
        self.assertEqual(args[args.index("--entropy") + 1], "0.03")
        self.assertEqual(newmap.settings_of({"args": args}), {"--gauge-reward": 0.0, "--entropy": 0.03})

    def test_a_dry_run_dispatches_and_copies_nothing(self):
        newmap.cmd_custom(TRACK, "worker", 1.0, False, kart=1587, start="donor", cross_track=True, dry_run=True)
        self.assertEqual((self.submitted, self.copied), ([], []))
        self.assertIn("--borrow-track", self.printed[0])

    def test_it_needs_a_model_and_only_takes_other_tracks(self):
        with self.assertRaises(SystemExit):
            newmap.cmd_custom(TRACK, "worker", 1.0, False, cross_track=True)
        self.data["jobs"]["mine"] = job(track=TRACK)
        self.runs.add("mine")
        with self.assertRaises(SystemExit):
            newmap.cmd_custom(TRACK, "worker", 1.0, False, start="mine", cross_track=True)
        self.assertEqual(self.submitted, [])

    def test_without_the_flag_another_tracks_job_is_still_refused(self):
        with self.assertRaises(SystemExit):
            newmap.cmd_custom(TRACK, "worker", 1.0, False, kart=1587, start="donor")

    def test_the_command_line_flag_reaches_the_dispatch(self):
        with patch.object(newmap.sys, "argv", ["newmap.py", "custom", TRACK, "worker", "0.5", "--from", "donor", "--cross-track",
                                               "--kart", "1587", "--dry-run"]), \
                patch.object(newmap, "checked_build", lambda kart, build: ""), patch.object(newmap, "cmd_custom") as custom:
            newmap.main()
        self.assertIs(custom.call_args.args[-1], True)  # cross_track
        self.assertEqual(custom.call_args.args[5], "donor")

    def test_a_cross_track_run_counts_as_a_first_step(self):
        crossed = job("--init", "donor.pt", "--borrow-track", DONOR_TRACK, "--gauge-reward", "100", track=TRACK)
        second = job("--init", "mine.pt", "--gauge-reward", "0", track=TRACK)
        self.assertFalse(newmap.continuing(crossed))
        self.assertTrue(newmap.continuing(second))
        self.assertFalse(newmap.continuing(job(track=TRACK)))
        self.assertEqual(newmap.borrow_track_of(crossed), DONOR_TRACK)
        self.assertEqual(newmap.borrow_track_of(second), "")
        self.assertEqual(newmap.settings_of(crossed), {})
        self.assertEqual(newmap.settings_of(second), {})


class PanelCrossTrackTest(unittest.TestCase):
    """The panel's list of other tracks' models, its button, and how a cross-track job is shown."""

    def setUp(self):
        self.runs = Runs(self)
        self.enterContext(patch.object(panel.farm, "LOCAL_ONLY", False))
        self.enterContext(patch.object(panel.farm, "RUNS", self.runs.folder))
        self.jobs = {
            "slow": job("--kart", "1587"), "fast": job("--kart", "1587"), "other-kart": job(),
            "forest": job("--kart", "1587", track="forest_R02"), "unfinished": job("--kart", "1587", track="desert_I05"),
            "rhythm": job("--kart", "1587", "--repeat", "1", track="mine_R01"), "mine": job("--kart", "1587", track=TRACK),
            "crossed": job("--kart", "1587", "--init", "fast.pt", "--borrow-track", DONOR_TRACK, "--gauge-reward", "100", track=TRACK),
        }
        self.runs.add("slow", races=((0.5, "finished", 99.0),))
        self.runs.add("fast", races=((0.5, "finished", 95.0),))
        self.runs.add("other-kart", races=((0.5, "finished", 101.0),))
        self.runs.add("forest", races=((0.5, "finished", 120.0),))
        self.runs.add("unfinished", races=((0.5, "timeout", 300.0),))
        self.runs.add("rhythm", races=((0.5, "finished", 80.0),))
        self.runs.add("mine", races=((0.4, "timeout", 300.0), (0.8, "finished", 140.0)))
        self.runs.add("crossed", races=((0.1, "timeout", 300.0), (0.2, "finished", 150.0), (0.6, "finished", 139.0)))
        data = {"jobs": self.jobs, "workers": {"worker": {}}}
        names = [ROW, {"track": DONOR_TRACK, "name": "老图"}, {"track": "forest_R02", "name": "森林"}]
        for name, value in [("tracks", [ROW]), ("hub_data", data),
                            ("karts", [{"id": 0, "name": "练习车"}, {"id": 1587, "name": "测试车"}])]:
            self.enterContext(patch.object(panel, name, return_value=value))
        self.enterContext(patch.object(newmap, "maps", lambda: names))
        self.ran = self.enterContext(patch.object(panel, "run"))
        self.body = {"action": "custom", "track": TRACK, "machine": "worker", "hours": 0.5, "kart": 1587,
                     "settings": {"--seed": 5}, "switches": [], "tag": "", "queue": False}

    def test_the_list_offers_the_fastest_model_of_every_other_map_and_kart(self):
        found = panel.cross_starts(TRACK, 1587)
        self.assertEqual([(entry["job"], entry["sameKart"]) for entry in found],
                         [("forest", True), ("fast", True), ("other-kart", False)])  # this kart first, then map names
        self.assertEqual(found[1]["mapName"], "老图")
        self.assertEqual(found[1]["seconds"], 95.0)
        self.assertEqual(found[2]["kartName"], "练习车")
        # another rhythm has its own list; this map's own jobs never appear
        self.assertEqual([entry["job"] for entry in panel.cross_starts(TRACK, 1587, repeat=1)], ["rhythm"])

    def test_the_form_becomes_the_command(self):
        panel.act({**self.body, "start": "fast", "crossTrack": True})
        self.ran.assert_called_once_with("custom", TRACK, "worker", "0.5", "--kart", "1587", "--from", "fast", "--cross-track",
                                         "--seed", "5")

    def test_only_a_qualifying_model_is_dispatched(self):
        for start in ("mine", "unfinished", "rhythm", None):
            result = panel.act({**self.body, "start": start, "crossTrack": True})
            self.assertFalse(result["ok"], start)
        self.ran.assert_not_called()

    def test_without_the_cross_flag_the_command_is_the_old_one(self):
        panel.act({**self.body, "start": "mine"})
        self.assertNotIn("--cross-track", self.ran.call_args.args)

    def test_a_cross_track_job_is_a_first_step_that_says_where_it_came_from(self):
        rows = {row["name"]: row for row in panel.jobs(panel.hub_data())}
        crossed, mine = rows["crossed"], rows["mine"]
        self.assertEqual((crossed["stage"], crossed["borrowTrack"]), (1, DONOR_TRACK))
        self.assertIn("跨赛道起步：老图 的模型", crossed["extras"])
        self.assertEqual(crossed["start"], ("fast", "best"))
        self.assertEqual((crossed["firstFinish"], mine["firstFinish"]), (0.2, 0.8))
        self.assertIsNone(rows["unfinished"]["firstFinish"])
        self.assertEqual((mine["stage"], mine["borrowTrack"]), (1, None))
        compact = panel.overview_job(crossed, {1587: "测试车"}, {TRACK.lower(): "新图"})
        self.assertEqual((compact["borrowTrack"], compact["firstFinish"]), (DONOR_TRACK, 0.2))


if __name__ == "__main__":
    unittest.main()
