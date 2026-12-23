"""Tests for 禁止 Link 漂移 (--no-link) outside the physics: the switch, the name and family of its models, and how
the panel shows and continues them. The key rule itself is checked against the game by bench/test-no-link.cjs, the
page driver by live/test-live-driver.cjs, the C++ engine by kart-native/tests/run-parity.py --no-link.
Run with python webclone/rl/test_no_link.py."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import newmap
import panel

TRACK = "village_R01"
ROW = {"track": TRACK, "name": "测试赛道", "laps": 2, "gameType": "speed"}
RACE_LINE = "RACE round=20 hours=0.5 finished {seconds} s\n"


def job(*args, track=TRACK, **more):
    return {"worker": "worker", "status": "done", "args": ["--map", track, *args], **more}


class NoLinkDispatchTest(unittest.TestCase):
    def setUp(self):
        self.runs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.jobs = {}
        self.data = {"workers": {"worker": {"approved": True}}, "jobs": self.jobs}
        self.submitted, self.printed = [], []
        for target, name, value in [
            (newmap, "hub", lambda: self.data),
            (newmap, "find_map", lambda key, trainable=True: ROW),
            (newmap, "maps", lambda: [ROW]),
            (newmap, "free_machine", lambda name, local, queue=False: ["--workers", "8", "--envs", "24"]),
            (newmap, "submit", lambda machine, base, args: self.submitted.append((base, args)) or base),
            (newmap.farm, "RUNS", self.runs),
            (newmap.farm, "PACK", self.runs.parent / "pack"),
            (newmap.farm, "pack", lambda maps: None),
            (newmap.shutil, "copyfile", lambda source, target: None),
        ]:
            self.enterContext(patch.object(target, name, value))
        self.enterContext(patch("builtins.print", lambda *words, **_: self.printed.append(" ".join(map(str, words)))))

    def add(self, name, seconds, *args):
        self.jobs[name] = job(*args)
        (self.runs / name).mkdir()
        (self.runs / name / "best.pt").touch()
        (self.runs / name / "last.pt").touch()
        (self.runs / name / "log.txt").write_text(RACE_LINE.format(seconds=seconds), "utf-8")

    def test_the_switch_is_offered_and_off_by_default(self):
        self.assertIn(newmap.NO_LINK, [flag for flag, *_ in newmap.SWITCHES])
        self.assertFalse(newmap.no_link_of(job()))
        self.assertTrue(newmap.no_link_of(job("--no-link")))
        newmap.cmd_custom(TRACK, "worker", 1.0, False)
        self.assertNotIn("--no-link", self.submitted[0][1])
        self.assertEqual(self.submitted[0][0], f"{TRACK}-x")

    def test_a_custom_run_with_the_switch_says_so_in_its_name_and_arguments(self):
        newmap.cmd_custom(TRACK, "worker", 1.0, False, kart=1587, switches=["--no-link"], tag="t1")
        (base, args), = self.submitted
        self.assertEqual(base, f"{TRACK}-x-k1587-nolink-t1")
        self.assertIn("--no-link", args)
        self.assertIn("禁止 Link 漂移", self.printed[0])

    def test_the_two_families_are_never_ranked_together(self):
        self.add("linked", 95.0)
        self.add("guarded", 101.0, "--no-link")
        self.assertEqual(newmap.best_job(TRACK), (95.0, "linked"))  # the ordinary models when there are any
        self.assertEqual(newmap.best_job(TRACK, no_link=False), (95.0, "linked"))
        self.assertEqual(newmap.best_job(TRACK, no_link=True), (101.0, "guarded"))
        self.add("guarded-fast", 90.0, "--no-link")
        self.assertEqual(newmap.best_job(TRACK), (95.0, "linked"), "a faster 禁止 Link model does not displace the ordinary one")
        del self.jobs["linked"]
        self.assertEqual(newmap.best_job(TRACK), (90.0, "guarded-fast"), "a kart trained only with the switch still continues")
        with self.assertRaises(SystemExit):
            newmap.best_job(TRACK, no_link=False)
        del self.jobs["guarded"], self.jobs["guarded-fast"]
        with self.assertRaises(SystemExit) as caught:
            newmap.best_job(TRACK, no_link=True)
        self.assertIn("禁止 Link", str(caught.exception))

    def test_going_on_from_a_no_link_model_keeps_the_switch(self):
        self.add("guarded", 101.0, "--no-link", "--gauge-reward", "100")
        newmap.cmd_train("next", TRACK, "worker", 2.0, False)
        newmap.cmd_drill(TRACK, "worker", 3, 1.0, False)
        newmap.cmd_stage(TRACK, "worker", "polish", 1.0, False)
        (step, step_args), (drill, drill_args), (stage, stage_args) = self.submitted
        self.assertEqual((step, drill), (f"{TRACK}-s2-nolink", f"{TRACK}-drill3-nolink"))
        self.assertTrue(stage.startswith(f"{TRACK}-x-nolink"), stage)
        for args in (step_args, drill_args, stage_args):
            self.assertIn("--no-link", args)
            self.assertEqual(args[args.index("--init") + 1], "guarded.pt")
        self.assertIn("沿用禁止 Link", self.printed[0])

    def test_going_on_from_an_ordinary_model_stays_ordinary(self):
        self.add("linked", 95.0, "--gauge-reward", "100")
        newmap.cmd_train("next", TRACK, "worker", 2.0, False)
        newmap.cmd_stage(TRACK, "worker", "polish", 1.0, False)
        for base, args in self.submitted:
            self.assertNotIn("--no-link", args)
            self.assertNotIn("nolink", base)

    def test_status_names_the_family(self):
        self.add("guarded", 101.0, "--no-link")
        self.add("linked", 95.0)
        newmap.cmd_status(TRACK)
        lines = {line.split()[0]: line for line in self.printed}
        self.assertIn("禁止 Link", lines["guarded"])
        self.assertNotIn("禁止 Link", lines["linked"])


class NoLinkPanelTest(unittest.TestCase):
    def setUp(self):
        self.runs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(panel.farm, "LOCAL_ONLY", False))
        self.enterContext(patch.object(panel.farm, "RUNS", self.runs))
        self.enterContext(patch.object(newmap.farm, "RUNS", self.runs))
        self.jobs = {"guarded": job("--kart", "1587", "--no-link"), "linked": job("--kart", "1587"),
                     "elsewhere": job("--kart", "1587", "--no-link", track="forest_R02")}
        for name, seconds in (("guarded", 101.0), ("linked", 95.0), ("elsewhere", 120.0)):
            (self.runs / name).mkdir()
            (self.runs / name / "best.pt").touch()
            (self.runs / name / "log.txt").write_text(RACE_LINE.format(seconds=seconds), "utf-8")
        data = {"jobs": self.jobs, "workers": {"worker": {}}}
        for name, value in [("tracks", [ROW]), ("hub_data", data), ("karts", [{"id": 1587, "name": "测试车"}]),
                            ("track_labels", {"forest_r02": "森林"})]:
            self.enterContext(patch.object(panel, name, return_value=value))
        self.ran = self.enterContext(patch.object(panel, "run"))

    def test_a_job_row_says_it_and_shows_the_switch(self):
        rows = {row["name"]: row for row in panel.jobs(panel.hub_data())}
        self.assertEqual((rows["guarded"]["noLink"], rows["linked"]["noLink"]), (True, False))
        self.assertIn("禁止 Link 漂移", rows["guarded"]["extras"])
        self.assertIn("--no-link", rows["guarded"]["switches"])
        self.assertNotIn("禁止 Link 漂移", rows["linked"]["extras"])
        compact = panel.overview_job(rows["guarded"], {1587: "测试车"}, {TRACK.lower(): "测试赛道"})
        self.assertIs(compact["noLink"], True)

    def test_the_form_sends_the_switch_like_any_other(self):
        panel.act({"action": "custom", "track": TRACK, "machine": "worker", "hours": 0.5, "kart": 1587,
                   "start": "guarded", "settings": {"--seed": 5}, "switches": ["--no-link"], "tag": "", "queue": False})
        self.ran.assert_called_once_with("custom", TRACK, "worker", "0.5", "--kart", "1587", "--from", "guarded",
                                         "--seed", "5", "--no-link")

    def test_the_next_round_of_a_no_link_job_keeps_the_switch(self):
        (self.runs / "guarded" / "last.pt").touch()
        with patch.object(panel, "act", wraps=panel.act) as act:
            panel.act({"action": "continue-job", "job": "guarded", "hours": 1, "machine": "worker", "from": "best"})
        custom = next(call.args[0] for call in act.call_args_list if call.args[0].get("action") == "custom")
        self.assertIn("--no-link", custom["switches"])

    def test_models_of_other_tracks_and_demo_targets_carry_the_mark(self):
        found = panel.cross_starts(TRACK, 1587)
        self.assertEqual([(entry["job"], entry["noLink"]) for entry in found], [("elsewhere", True)])


if __name__ == "__main__":
    unittest.main()
