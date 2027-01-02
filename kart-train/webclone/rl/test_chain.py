"""Tests for the 学习链 (newmap.py CHAIN), 弱点路段多练 (--weak-start) and the 驾驶体检 a timed race prints.

Run with python webclone/rl/test_chain.py.
"""
import re
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import autopilot
import newmap
import panel
import train

RACE = ("个人", "国服", "标准")
TRACK = "village_R01"
BENCH = Path(__file__).resolve().parent.parent / "bench"


class ChainTest(unittest.TestCase):
    def test_every_stage_only_sets_what_a_custom_training_may_set(self):
        knobs = {name: (kind, low, high) for name, _, kind, _, low, high, _ in newmap.KNOBS}
        switches = {name for name, *_ in newmap.SWITCHES}
        self.assertEqual([stage["key"] for stage in newmap.CHAIN], ["base", "pace", "polish"])
        for stage in newmap.CHAIN:
            for flag, value in stage["settings"].items():
                kind, low, high = knobs[flag]
                self.assertIsInstance(value, kind, f"{stage['key']} {flag}")
                self.assertTrue(low <= value <= high, f"{stage['key']} {flag} = {value}")
                self.assertTrue(panel.visible_setting(flag), f"{flag} is hidden on the panel")
            self.assertLessEqual(set(stage["switches"]), switches)
            self.assertTrue(newmap.TAG.fullmatch(newmap.chain_tag(stage)))
            self.assertTrue(stage["plus"] and stage["minus"] and stage["practice"] and stage["goal"])
        self.assertEqual(newmap.CHAIN[0]["settings"], {"--gauge-reward": float(newmap.GAUGE_REWARD)},
                         "the first stage is the standard first step")

    def test_the_score_does_not_change_between_the_last_two_stages(self):
        """What earns and costs reward stays put from 提速补弱 to 冲成绩; only practice and boldness change."""
        scoring = ("--gauge-reward", "--mini-boost-reward", "--low-speed-exceed-reward", "--wall-penalty", "--wall-speed-penalty")
        pace, polish = newmap.chain_stage("pace"), newmap.chain_stage("polish")
        for flag in scoring:
            self.assertEqual(pace["settings"].get(flag), polish["settings"].get(flag), flag)
        self.assertEqual(pace["settings"]["--gauge-reward"], 0.0, "no bonus for a technique once the kart can race")

    def test_a_stage_is_found_by_key_or_number(self):
        self.assertIs(newmap.chain_stage("pace"), newmap.CHAIN[1])
        self.assertIs(newmap.chain_stage(3), newmap.CHAIN[2])
        self.assertIs(newmap.chain_stage(" Base "), newmap.CHAIN[0])
        self.assertIsNone(newmap.chain_stage("4"))
        self.assertIsNone(newmap.chain_stage(""))

    def test_a_stage_replaces_what_the_chain_manages_and_keeps_the_rest(self):
        old = {"--gauge-reward": 100.0, "--seed": 7, "--entropy": 0.02, "--start-section": 12, "--wall-speed-penalty": 2.0}
        settings, switches = newmap.chain_apply(newmap.chain_stage("pace"), old, ["--explore", "--flying-start"])
        self.assertEqual(settings, {"--seed": 7, "--start-section": 12, **newmap.chain_stage("pace")["settings"]},
                         "entropy is the chain's to set, so the pace stage puts it back to the default")
        self.assertEqual(switches, ["--explore", "--flying-start"])
        settings, switches = newmap.chain_apply(newmap.chain_stage("polish"), settings, switches)
        self.assertEqual(settings["--entropy"], 0.005)
        self.assertEqual(settings["--seed"], 7)
        settings, switches = newmap.chain_apply(newmap.chain_stage("base"), settings, switches)
        self.assertEqual(settings, {"--seed": 7, "--start-section": 12, "--gauge-reward": 100.0})
        self.assertEqual(switches, ["--explore"])

    def test_the_later_stages_share_the_hours_exactly(self):
        for total in (0.6, 2.0, 6.0, 0.35):
            hours = newmap.chain_hours(total)
            self.assertEqual(len(hours), len(newmap.CHAIN) - 1)
            self.assertAlmostEqual(sum(hours), total, places=6)
            self.assertTrue(all(value >= 0.05 for value in hours), hours)

    def test_the_panel_gets_the_chain_in_words(self):
        view = newmap.chain_view()
        self.assertEqual([stage["label"] for stage in view], ["打基础", "提速补弱", "冲成绩"])
        self.assertIn({"flag": "--weak-start", "label": "弱点路段多练", "value": 0.6}, view[1]["settings"])
        self.assertEqual(view[1]["switches"], [{"flag": "--flying-start", "label": "带速起步"}])

    def test_a_stage_is_dispatched_as_a_custom_training_from_the_fastest_model(self):
        # cmd_stage looks the starting model up in the hub's records (禁止 Link stays with it); none exist in a fresh clone
        with patch.object(newmap, "cmd_custom") as custom, patch.object(newmap, "best_job", return_value=(98.1, "fast")), \
                patch.object(newmap, "find_map", return_value={"track": TRACK}), \
                patch.object(newmap, "hub", return_value={"workers": {}, "jobs": {}}):
            newmap.cmd_stage(TRACK, "pc", "2", 1.5, False, kart=1587, repeat=1, seed=3)
        args, kwargs = custom.call_args
        self.assertEqual(args[:6], (TRACK, "pc", 1.5, False, 1587, "fast"))
        self.assertEqual(args[6], {**newmap.chain_stage("pace")["settings"], "--seed": 3})
        self.assertEqual((args[7], args[8]), (["--flying-start"], "c2"))
        self.assertEqual((kwargs["repeat"], kwargs["dry_run"]), (1, False))
        with patch.object(newmap, "cmd_custom") as custom, patch.object(newmap, "find_map", return_value={"track": TRACK}):
            newmap.cmd_stage(TRACK, "pc", "base", 1.0, False)
        self.assertIsNone(custom.call_args.args[5], "the first stage starts from scratch")
        with self.assertRaises(SystemExit):
            newmap.cmd_stage(TRACK, "pc", "nine", 1.0, False)


class TrainOptionsTest(unittest.TestCase):
    def argv(self, **options):
        seen = {}

        class Process:
            stdin = None

            class stdout:
                read = staticmethod(lambda size: b"KRL1" + struct.pack("<iiif", 1, 82, 72, 1000.0))

        def popen(command, **_):
            seen["argv"] = command[2:]
            return Process()
        with patch.object(train.subprocess, "Popen", popen):
            train.Worker("track.1s", 1, 1, "train", 2, 1000, 0.25, 2, **options)
        return seen["argv"]

    def test_the_weak_start_share_takes_the_slot_after_the_ksv_start(self):
        stock = self.argv()
        self.assertEqual(len(stock), 34, "a training without it keeps the argv it always had")
        self.assertEqual(self.argv(weak_start=0.6), [*stock, "", "", "", "0.6"])
        self.assertEqual(self.argv(weak_start=0.6, ksv_start=0.5)[34:], ["", "", "0.5", "0.6"])

    def test_the_env_server_reads_that_slot(self):
        source = (BENCH / "env-server.ts").read_text("utf-8")
        names = re.search(r"const \[track, param, (.*?)\] = process\.argv\.slice\(2\);", source, re.S)[1]
        self.assertEqual([name.strip() for name in names.split(",")][-4:], ["ksvStartArg", "weakStartArg", "noLinkArg", "physicsVersionArg"])
        self.assertEqual(len(names.split(",")) + 2, 34 + 6)

    def test_legacy_demonstrations_select_version_after_no_link(self):
        self.assertEqual(self.argv(physics_version=2), self.argv())
        self.assertEqual(self.argv(physics_version=1)[34:], ["", "", "", "", "", "1"])
        self.assertEqual(self.argv(no_link=True, physics_version=1)[38:], ["1", "1"])
        with self.assertRaisesRegex(ValueError, "physicsVersion"):
            self.argv(physics_version=3)

    def test_no_link_takes_the_slot_after_the_weak_start(self):
        stock = self.argv()
        self.assertEqual(self.argv(no_link=False), stock, "a training without it keeps the argv it always had")
        self.assertEqual(self.argv(no_link=True), [*stock, "", "", "", "", "1"])
        self.assertEqual(self.argv(no_link=True, weak_start=0.6)[34:], ["", "", "", "0.6", "1"])
        self.assertEqual(self.argv(no_link=True, ksv_start=0.5)[34:], ["", "", "0.5", "", "1"])

    def test_the_telemetry_is_named_the_same_on_both_sides(self):
        source = (BENCH / "race-telemetry.ts").read_text("utf-8")
        block = re.search(r"export const TELEMETRY_FIELDS = \[(.*?)\] as const;", source, re.S)[1]
        self.assertEqual(tuple(re.findall(r'^\s*"(\w+)"', block, re.M)), train.TELEMETRY_FIELDS)

    def test_a_race_line_carries_the_telemetry_only_when_there_is_one(self):
        values = dict(zip(train.TELEMETRY_FIELDS, (88.66, 59.1, 275.4, 1.92, 1.04071, 3.312, 1, 120, 0.1234, 9, 11.8, 315.9, 263.85)))
        self.assertEqual(train.telemetry_text(values),
                         " boost_pct=88.7 dual_pct=59.1 wall_kmh=275 slow_s=1.92 path_ratio=1.0407 start_s=3.31 start_boost=1"
                         " drifts=120 drift_s=0.123 full_s=9.00 cut_s=11.80 top_kmh=316 avg_kmh=263.9")
        self.assertEqual(train.telemetry_text({}), "")

    def test_a_worker_reads_the_telemetry_the_server_sends(self):
        worker = train.Worker.__new__(train.Worker)
        payload = struct.pack(f"<{len(train.TELEMETRY_FIELDS)}f", *range(len(train.TELEMETRY_FIELDS)))
        replies = [struct.pack("<i", len(train.TELEMETRY_FIELDS)), payload, struct.pack("<i", 0)]
        sent = []
        worker.send = sent.append
        worker.read_bytes = lambda size: replies.pop(0)
        self.assertEqual(worker.telemetry(), {name: float(index) for index, name in enumerate(train.TELEMETRY_FIELDS)})
        self.assertEqual(worker.telemetry(), {}, "no race has ended yet")
        self.assertEqual(sent, [b"T", b"T"])


class Hub:
    """A hub that accepts every dispatch at once, and whose jobs the test ends by hand."""

    def __init__(self):
        self.jobs, self.calls = {}, []
        self.workers = {"pc": {"approved": True}}
        self.finished = False
        self.saved, self.best, self.hours = set(), {}, {}
        self.full = False

    def data(self):
        return {"jobs": {name: dict(job) for name, job in self.jobs.items()}, "workers": self.workers}

    def act(self, body):
        self.calls.append(dict(body))
        if body["action"] == "stop":
            self.jobs[body["job"]]["status"] = "stopped"
            return {"ok": True, "text": "stopped"}
        if self.full:
            return {"ok": False, "text": "RESULT packed a\npc 的训练位置已占满（4 个任务）；等任务跑完"}
        name = f"job{len(self.jobs) + 1}"
        self.jobs[name] = {"worker": "pc", "status": "running", "submitted": len(self.jobs), "args": []}
        return {"ok": True, "text": f"RESULT 已派给 pc：任务 {name}（城镇，1 小时）。"}

    def end(self, name, status="done", best=None):
        self.jobs[name]["status"] = status
        if best is not None:
            self.best[name] = best


class ChainPlanTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.hub = Hub()
        self.pilot = self.make()

    def make(self, **extra):
        options = dict(
            hub_data=self.hub.data, act=self.hub.act,
            has_finished_model=lambda track, kart, repeat, race, data: self.hub.finished,
            has_saved_model=lambda name: name in self.hub.saved,
            pick_machine=lambda data: ("pc", ""), job_hours=lambda name: self.hub.hours.get(name, 0.0), settle=0,
            best_job=lambda track, kart, repeat, race, data: min(self.hub.best, key=self.hub.best.get) if self.hub.best else None,
            job_best=lambda name: self.hub.best.get(name),
            chain=[{"key": stage["key"], "label": stage["label"], "goal": stage["goal"]} for stage in newmap.CHAIN[1:]],
            chain_hours=newmap.chain_hours)
        options.update(extra)
        return autopilot.Autopilot(self.folder / "autopilot.json", **options)

    def start(self, preset="standard", **options):
        return self.pilot.start(TRACK, 1587, preset, 2, RACE, names={"track": "城镇 高速公路", "kart": "疾影 迅"},
                                **{"chain": True, **options})

    def plan(self):
        return self.pilot.view({})[0]

    def test_a_new_kart_goes_through_all_three_stages(self):
        result = self.start()
        self.assertTrue(result["ok"], result)
        self.assertIn("“提速补弱”、“冲成绩”", result["text"])
        self.assertEqual((self.hub.calls[0]["action"], self.hub.calls[0]["hours"]), ("start", 1.0))
        self.assertEqual(self.plan()["chain"], {"round": 0, "labels": ["提速补弱", "冲成绩"], "stages": ["pace", "polish"],
                                               "hours": [1.0, 1.0]})
        self.hub.finished = True
        self.hub.end("job1", best=117.4)
        self.assertTrue(self.pilot.tick())
        second = self.hub.calls[1]
        self.assertEqual((second["action"], second["job"], second["model"], second["stage"], second["hours"]),
                         ("continue-job", "job1", "job1", "pace", 1.0))
        self.assertEqual((self.plan()["phase"], self.plan()["chain"]["round"]), ("step2", 1))
        self.assertIn("提速补弱", self.plan()["message"])
        self.assertFalse(self.pilot.tick(), "a running stage leaves the plan alone")

        self.hub.end("job2", best=99.0)
        self.assertTrue(self.pilot.tick())
        third = self.hub.calls[2]
        self.assertEqual((third["job"], third["model"], third["stage"], third["hours"]), ("job2", "job2", "polish", 1.0))
        self.assertEqual(self.plan()["chain"]["round"], 2)

        self.hub.end("job3", best=97.5)
        self.pilot.tick()
        self.assertEqual(self.plan()["state"], "done")
        self.assertEqual(len(self.hub.calls), 3)
        self.assertFalse(self.pilot.tick())

    def test_a_stage_that_got_slower_is_not_built_upon(self):
        self.start()
        self.hub.finished = True
        self.hub.end("job1", best=101.0)
        self.pilot.tick()
        self.hub.end("job2", best=104.0)  # the pace stage ended slower than the model it started from
        self.pilot.tick()
        self.assertEqual((self.hub.calls[2]["job"], self.hub.calls[2]["model"], self.hub.calls[2]["stage"]),
                         ("job1", "job1", "polish"))

    def test_a_kart_with_a_model_starts_at_the_second_stage_from_its_fastest_training(self):
        self.hub.finished = True
        self.hub.best = {"old-slow": 103.0, "old-fast": 98.1}
        result = self.start("quick")
        self.assertTrue(result["ok"], result)
        first = self.hub.calls[0]
        self.assertEqual((first["action"], first["job"], first["model"], first["stage"], first["hours"]),
                         ("continue-job", "old-fast", "old-fast", "pace", 0.3))
        self.assertIn("已有成绩", result["text"])
        plan = self.plan()
        self.assertEqual((plan["phase"], plan["continued"], plan["chain"]["round"], plan["totalHours"]), ("step2", True, 1, 0.3))
        self.hub.end("job1", best=97.9)
        self.pilot.tick()
        self.assertEqual((self.hub.calls[1]["job"], self.hub.calls[1]["stage"], self.hub.calls[1]["hours"]), ("job1", "polish", 0.3))
        self.hub.end("job2", best=97.0)
        self.pilot.tick()
        self.assertEqual(self.plan()["state"], "done")

    def test_a_stage_waits_for_a_free_slot_and_keeps_its_stage(self):
        self.start()
        self.hub.finished = True
        self.hub.end("job1", best=110.0)
        self.hub.full = True
        self.assertTrue(self.pilot.tick())
        self.assertTrue(self.plan()["waiting"])
        self.hub.full = False
        self.pilot = self.make()  # a panel that was restarted while it waited carries on from the saved plan
        self.assertTrue(self.pilot.tick())
        call = self.hub.calls[-1]
        self.assertEqual((call["action"], call["stage"], call["job"]), ("continue-job", "pace", "job1"))
        self.assertEqual((self.plan()["chain"]["round"], self.plan()["waiting"]), (1, False))

    def test_an_interrupted_stage_goes_on_as_that_stage(self):
        self.start()
        self.hub.finished = True
        self.hub.end("job1", best=110.0)
        self.pilot.tick()
        self.hub.end("job2", status="stopped")
        self.hub.saved.add("job2")
        self.hub.hours["job2"] = 0.4
        self.pilot.tick()
        plan = self.plan()
        self.assertEqual(plan["state"], "interrupted")
        result = self.pilot.resume(plan["id"])
        self.assertTrue(result["ok"], result)
        call = self.hub.calls[-1]
        self.assertEqual((call["action"], call["job"], call["stage"], call["hours"]), ("continue-job", "job2", "pace", 0.6))
        self.assertNotIn("model", call, "it continues its own network, best or last, as the panel finds it")

    def test_stopped_between_two_stages_the_next_stage_follows(self):
        self.start()
        self.hub.finished = True
        self.hub.end("job1", best=110.0)
        self.pilot.tick()
        plan = self.plan()
        self.hub.end("job2", best=100.0)
        self.pilot.stop(plan["id"])
        self.assertTrue(self.pilot.resume(plan["id"])["ok"])
        self.assertEqual(len(self.hub.calls), 2, "nothing is dispatched by the click itself")
        self.assertTrue(self.pilot.tick())
        self.assertEqual(self.hub.calls[-1]["stage"], "polish")

    def test_a_first_stage_that_never_finished_is_repeated_before_the_chain(self):
        self.start()
        self.hub.saved.add("job1")
        self.hub.end("job1")
        self.pilot.tick()
        self.assertEqual((self.hub.calls[1]["action"], self.hub.calls[1]["job"]), ("continue-job", "job1"))
        self.assertNotIn("stage", self.hub.calls[1])
        self.assertEqual((self.plan()["phase"], self.plan()["chain"]["round"]), ("step1", 0))

    def test_the_two_classic_steps_remain_when_the_chain_is_not_asked_for(self):
        result = self.start(chain=False)
        self.assertTrue(result["ok"])
        self.assertIsNone(self.plan()["chain"])
        self.hub.finished = True
        self.hub.end("job1")
        self.pilot.tick()
        self.assertEqual((self.hub.calls[1]["action"], self.hub.calls[1]["hours"]), ("next", 2.0))

    def test_a_panel_without_a_chain_runs_the_classic_steps(self):
        self.pilot = self.make(chain=None, chain_hours=None)
        self.start()
        self.assertIsNone(self.plan()["chain"])

    def test_the_coach_leads_instead_of_the_chain(self):
        self.pilot = self.make(coach_ready=lambda: True, coach_ask=lambda name: None,
                               coach_state=lambda name: {"state": "running"})
        self.start(coach=True)
        plan = self.plan()
        self.assertIsNone(plan["chain"])
        self.assertIsNotNone(plan["coach"])


class PanelChainTest(unittest.TestCase):
    """The panel's side: how a stage of the chain becomes a dispatch."""

    def setUp(self):
        self.old = {"worker": "worker", "status": "done", "args": [
            "--map", TRACK, "--hours", "1", "--gauge-reward", "100", "--entropy", "0.02", "--seed", "7", "--explore"]}
        self.data = {"jobs": {"old": self.old}, "workers": {"worker": {"approved": True}}}
        self.enterContext(patch.object(panel, "hub_data", lambda: self.data))
        self.enterContext(patch.object(panel, "tracks", lambda: [{"track": TRACK, "name": "测试赛道"}]))
        self.enterContext(patch.object(panel, "karts", lambda: [{"id": 0, "name": "练习车"}]))
        self.enterContext(patch.object(panel.farm, "LOCAL_ONLY", False))
        self.enterContext(patch.object(panel, "section_problem", lambda track, settings: None))
        self.enterContext(patch.object(
            panel.newmap, "model_of", side_effect=lambda start, *args, **kwargs: (start, "best", Path("model.pt"))))
        self.ran = self.enterContext(patch.object(panel, "run", return_value={
            "ok": True, "text": "RESULT 已派给 worker：任务 village_R01-x-c2（测试赛道，自己配的，1 小时），从 old 起步。"}))

    def test_a_stage_becomes_a_tagged_dispatch_with_its_settings_on_the_jobs_own(self):
        result = panel.act({"action": "continue-job", "job": "old", "hours": 1, "stage": "pace", "model": "old"})
        self.assertTrue(result["ok"], result)
        self.ran.assert_called_once_with(
            "custom", TRACK, "worker", "1", "--from", "old", "--seed", "7", "--gauge-reward", "0.0",
            "--wall-speed-penalty", "0.3", "--weak-start", "0.6", "--official", "0.15",
            "--explore", "--flying-start", "--tag", "c2")

    def test_the_last_stage_halves_the_exploration_and_the_learning_rate(self):
        panel.act({"action": "continue-job", "job": "old", "hours": 2, "stage": "polish"})
        args = self.ran.call_args.args
        self.assertEqual(args[args.index("--entropy") + 1], "0.005")
        self.assertEqual(args[args.index("--lr") + 1], "0.00015")
        self.assertEqual(args[-2:], ("--tag", "c3"))

    def test_there_is_no_stage_to_continue_into_the_first_one(self):
        for stage in ("base", "nine", ""):
            result = panel.act({"action": "continue-job", "job": "old", "hours": 1, "stage": stage})
            self.assertEqual((result["ok"], "学习链" in result["text"]), (False, True), stage)
        self.ran.assert_not_called()

    def test_the_overview_tells_the_page_the_chain(self):
        with patch.object(panel, "AUTOPILOT", None), patch.object(panel.config, "LOCAL", Path(self.enterContext(tempfile.TemporaryDirectory()))):
            view = panel.autopilot_view([])
        self.assertEqual([stage["key"] for stage in view["chain"]], ["base", "pace", "polish"])


if __name__ == "__main__":
    unittest.main()
