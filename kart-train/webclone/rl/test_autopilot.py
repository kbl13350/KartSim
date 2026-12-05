"""Tests for 一键训练: the plan that runs both standard steps by itself. Run with python webclone/rl/test_autopilot.py."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import autopilot
import panel

RACE = ("个人", "国服", "标准")


class Hub:
    """A hub that accepts every dispatch at once, and whose jobs the test ends by hand."""

    def __init__(self):
        self.jobs, self.calls = {}, []
        self.workers = {"pc": {"approved": True}}
        self.finished = False  # the kart has a model that finished a race on the map
        self.saved = set()  # jobs with any saved network
        self.full = False
        self.hours = {}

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
        return {"ok": True, "text": f"RESULT packed a\nRESULT 已派给 pc：任务 {name}（城镇，1 小时）。\n几分钟后看成绩。"}

    def end(self, name, status="done", **extra):
        self.jobs[name].update(status=status, **extra)


class AutopilotTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.hub = Hub()
        self.pilot = self.make()

    def make(self):
        return autopilot.Autopilot(
            self.folder / "autopilot.json", hub_data=self.hub.data, act=self.hub.act,
            has_finished_model=lambda track, kart, repeat, race, data: self.hub.finished,
            has_saved_model=lambda name: name in self.hub.saved,
            pick_machine=lambda data: ("pc", "") if self.hub.workers else (None, "训练程序没有在运行"),
            job_hours=lambda name: self.hub.hours.get(name, 0.0), settle=0)

    def start(self, preset="standard"):
        return self.pilot.start("village_R01", 0, preset, 2, RACE, names={"track": "城镇 高速公路", "kart": "练习车"})

    def plan(self):
        return self.pilot.view({})[0]

    def test_both_steps_run_in_a_row_without_another_click(self):
        result = self.start()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["job"], "job1")
        first = self.hub.calls[0]
        self.assertEqual((first["action"], first["track"], first["kart"], first["hours"], first["machine"]),
                         ("start", "village_R01", 0, 1.0, "pc"))
        self.assertEqual((first["mode"], first["speedVersion"], first["speedTier"], first["repeat"]), (*RACE, 2))
        self.assertFalse(self.pilot.tick(), "a running job leaves the plan alone")
        self.assertEqual(self.plan()["phase"], "step1")

        self.hub.finished = True
        self.hub.end("job1")
        self.assertTrue(self.pilot.tick())
        second = self.hub.calls[1]
        self.assertEqual((second["action"], second["hours"]), ("next", 2.0))
        self.assertEqual((self.plan()["phase"], self.plan()["job"], self.plan()["state"]), ("step2", "job2", "running"))

        self.hub.end("job2")
        self.pilot.tick()
        self.assertEqual(self.plan()["state"], "done")
        self.assertEqual(len(self.hub.calls), 2, "a finished plan dispatches nothing more")
        self.assertFalse(self.pilot.tick())

    def test_a_kart_that_already_finished_only_continues(self):
        self.hub.finished = True
        result = self.start("quick")
        self.assertTrue(result["ok"])
        self.assertEqual((self.hub.calls[0]["action"], self.hub.calls[0]["hours"]), ("next", 0.6))
        self.assertEqual(self.plan()["phase"], "step2")
        self.assertTrue(self.plan()["continued"])
        self.assertIn("已有成绩", result["text"])

    def test_a_first_step_without_a_finished_race_gets_more_goes_then_advice(self):
        self.start()
        for extra in range(1, autopilot.EXTRA_FIRST_STEPS + 1):
            job = self.plan()["job"]
            self.hub.saved.add(job)
            self.hub.end(job)
            self.pilot.tick()
            call = self.hub.calls[-1]
            self.assertEqual((call["action"], call["job"], call["hours"]), ("continue-job", job, 1.0))
            self.assertEqual((self.plan()["phase"], self.plan()["extra"], self.plan()["state"]), ("step1", extra, "running"))
            self.assertIn(f"第 {extra} 轮", self.plan()["message"])
        job = self.plan()["job"]
        self.hub.saved.add(job)
        self.hub.end(job)
        self.pilot.tick()
        self.assertEqual(self.plan()["state"], "failed")
        self.assertIn("换一张简单的图", self.plan()["message"])

    def test_an_extra_go_that_finishes_moves_on_to_step_two(self):
        self.start()
        self.hub.saved.add("job1")
        self.hub.end("job1")
        self.pilot.tick()
        self.hub.finished = True
        self.hub.end("job2")
        self.pilot.tick()
        self.assertEqual((self.hub.calls[-1]["action"], self.plan()["phase"]), ("next", "step2"))

    def test_a_full_computer_is_waited_for(self):
        self.start()
        self.hub.finished, self.hub.full = True, True
        self.hub.end("job1")
        self.assertTrue(self.pilot.tick())
        self.assertEqual((self.plan()["state"], self.plan()["waiting"], self.plan()["phase"]), ("running", True, "step1"))
        self.assertIn("空出来以后会自动接着练", self.plan()["message"])
        self.assertFalse(self.pilot.tick(), "still full: nothing new to save")
        self.hub.full = False
        self.pilot.tick()
        self.assertEqual((self.plan()["waiting"], self.plan()["phase"], self.plan()["job"]), (False, "step2", "job2"))

    def test_the_ordinary_stop_button_ends_the_plan(self):
        self.start()
        self.hub.finished = True
        self.hub.end("job1", "stopped")
        self.pilot.note_stopped("job1")
        self.pilot.tick()
        self.assertEqual(self.plan()["state"], "stopped")
        self.assertEqual(len(self.hub.calls), 1, "step two must not start after the user stopped step one")

    def test_stopping_a_plan_stops_its_job(self):
        plan = self.start()["plan"]
        self.assertTrue(self.pilot.stop(plan)["ok"])
        self.assertEqual(self.hub.calls[-1], {"action": "stop", "job": "job1"})
        self.assertEqual(self.plan()["state"], "stopped")

    def test_an_interrupted_plan_resumes_with_the_hours_that_were_left(self):
        plan = self.start()["plan"]
        self.hub.saved.add("job1")
        self.hub.hours["job1"] = 0.4
        self.hub.end("job1", "killed")  # the worker went away; nobody pressed stop
        self.pilot.tick()
        self.assertEqual(self.plan()["state"], "interrupted")
        self.assertIn("继续训练", self.plan()["message"])
        self.assertTrue(self.pilot.resume(plan)["ok"])
        call = self.hub.calls[-1]
        self.assertEqual((call["action"], call["job"], call["hours"]), ("continue-job", "job1", 0.6))
        self.assertEqual((self.plan()["state"], self.plan()["phase"], self.plan()["job"]), ("running", "step1", "job2"))

    def test_resuming_before_anything_was_saved_starts_the_step_again(self):
        plan = self.start()["plan"]
        self.hub.end("job1", "stopped")
        self.pilot.tick()
        self.pilot.resume(plan)
        self.assertEqual((self.hub.calls[-1]["action"], self.hub.calls[-1]["hours"]), ("start", 1.0))

    def test_a_crashed_training_fails_the_plan_with_its_reason(self):
        self.start()
        self.hub.end("job1", "failed", error="CUDA out of memory")
        self.pilot.tick()
        self.assertEqual(self.plan()["state"], "failed")
        self.assertIn("CUDA out of memory", self.plan()["message"])

    def test_plans_survive_a_panel_restart(self):
        self.start()
        self.pilot = self.make()  # the panel was closed and opened again while the job kept running
        self.assertEqual(self.plan()["job"], "job1")
        self.hub.finished = True
        self.hub.end("job1")
        self.pilot.tick()
        self.assertEqual(self.plan()["phase"], "step2")
        saved = json.loads((self.folder / "autopilot.json").read_text("utf-8"))
        self.assertEqual(saved["plans"][0]["jobs"], ["job1", "job2"])

    def test_one_plan_per_map_and_kart_and_a_plain_reason_without_a_worker(self):
        self.start()
        again = self.start()
        self.assertFalse(again["ok"])
        self.assertIn("已经在一键训练里", again["text"])
        self.assertTrue(self.pilot.start("village_R02", 0, "standard", 2, RACE)["ok"], "another map is another plan")
        self.hub.workers = {}
        refused = self.pilot.start("village_R03", 0, "standard", 2, RACE)
        self.assertEqual(refused, {"ok": False, "text": "训练程序没有在运行"})
        self.assertFalse(self.pilot.start("village_R03", 0, "forever", 2, RACE)["ok"])

    def test_a_refused_first_dispatch_leaves_no_plan(self):
        self.hub.full = True
        result = self.start()
        self.assertFalse(result["ok"])
        self.assertIn("已经满了", result["text"])
        self.assertEqual(self.pilot.view({}), [])

    def test_view_adds_up_progress_and_hides_dismissed_plans(self):
        plan = self.start()["plan"]
        rows = {"job1": {"hours": 0.5, "planned": 1.0, "best": None, "status": "running", "active": True, "last": True}}
        shown = self.pilot.view(rows)[0]
        self.assertEqual((shown["doneHours"], shown["totalHours"], shown["best"], shown["canWatch"]), (0.5, 3.0, None, True))
        self.assertEqual((shown["trackName"], shown["kartName"]), ("城镇 高速公路", "练习车"))
        self.hub.finished = True
        self.hub.end("job1")
        self.pilot.tick()
        rows = {"job1": {"hours": 1.0, "planned": 1.0, "best": 120.5, "status": "done"},
                "job2": {"hours": 0.25, "planned": 2.0, "best": 118.25, "status": "running", "active": True,
                         "model": True}}
        shown = self.pilot.view(rows)[0]
        self.assertEqual((shown["doneHours"], shown["totalHours"], shown["best"], shown["jobHours"]), (1.25, 3.0, 118.25, 0.25))
        self.assertEqual(self.pilot.dismiss(plan)["ok"], True)
        self.assertEqual(len(self.pilot.view(rows)), 1, "a running plan cannot be put away")
        self.hub.end("job2")
        self.pilot.tick()
        self.pilot.dismiss(plan)
        self.assertEqual(self.pilot.view(rows), [])

    def test_a_training_cut_short_counts_for_what_it_trained(self):
        plan = self.start()["plan"]
        self.hub.saved.add("job1")
        self.hub.hours["job1"] = 0.4
        self.hub.end("job1", "killed")
        self.pilot.tick()
        self.pilot.resume(plan)
        rows = {"job1": {"hours": 0.4, "planned": 1.0, "status": "killed"},
                "job2": {"hours": 0.1, "planned": 0.6, "status": "running", "active": True}}
        shown = self.pilot.view(rows)[0]
        # 0.4 trained + 0.6 still planned for step one + 2 for step two, not 1 + 0.6 + 2
        self.assertEqual((shown["doneHours"], shown["totalHours"]), (0.5, 3.0))

    def test_resuming_never_asks_for_less_than_the_shortest_training(self):
        plan = self.start()["plan"]
        self.hub.saved.add("job1")
        self.hub.hours["job1"] = 0.99
        self.hub.end("job1", "killed")
        self.pilot.tick()
        self.pilot.resume(plan)
        self.assertEqual(self.hub.calls[-1]["hours"], autopilot.MIN_HOURS)

    def test_a_new_plan_replaces_the_old_result_card(self):
        self.start()
        self.hub.finished = True
        self.hub.end("job1")
        self.pilot.tick()
        self.hub.end("job2")
        self.pilot.tick()
        self.start()
        self.assertEqual([plan["state"] for plan in self.pilot.view({})], ["running"])

    def test_a_damaged_plan_file_starts_empty(self):
        (self.folder / "autopilot.json").write_text("{not json", "utf-8")
        self.assertEqual(self.make().view({}), [])

    def test_presets_keep_the_tuned_recipe_as_the_default(self):
        rows = {row["id"]: row for row in autopilot.presets()}
        self.assertEqual(rows["standard"]["hours"], [1.0, 2.0])
        self.assertTrue(rows["standard"]["default"])
        self.assertEqual([row["id"] for row in autopilot.presets() if row["default"]], ["standard"])


ADVICE = {"headline": "探索偏多，收一收", "start": "best", "hours": 9,
          "settings": [{"flag": "--entropy", "label": "探索力度", "before": 0.01, "value": 0.005, "reason": "稳定了"}],
          "switches": [{"flag": "--explore", "label": "探索模式", "on": True, "reason": "试新跑法"}]}


class CoachPlanTest(unittest.TestCase):
    """教练带练: the second step in rounds, each set up from the coach's reading of the one before."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.hub = Hub()
        self.ready, self.origin = True, None
        self.asked, self.states, self.best = [], {}, {}
        self.pilot = self.make()

    def make(self):
        return autopilot.Autopilot(
            self.folder / "autopilot.json", hub_data=self.hub.data, act=self.hub.act,
            has_finished_model=lambda track, kart, repeat, race, data: self.hub.finished,
            has_saved_model=lambda name: name in self.hub.saved,
            pick_machine=lambda data: ("pc", ""), job_hours=lambda name: self.hub.hours.get(name, 0.0), settle=0,
            best_job=lambda track, kart, repeat, race, data: self.origin, job_best=lambda name: self.best.get(name),
            coach_ready=lambda: self.ready, coach_ask=self.ask,
            coach_state=lambda name: self.states.get(name, {"state": "none"}))

    def ask(self, name):
        """Like the real coach: once asked it is thinking, until the test says how that ended."""
        self.asked.append(name)
        self.states.setdefault(name, {"state": "running"})

    def start(self, preset="standard", coach=True):
        return self.pilot.start("village_R01", 0, preset, 2, RACE, names={"track": "城镇", "kart": "练习车"}, coach=coach)

    def plan(self, rows=None):
        return self.pilot.view(rows or {})[0]

    def answer(self, job, **advice):
        self.states[job] = {"state": "done", "stale": False, "advice": {**ADVICE, **advice}}

    def to_second_round(self):
        """A fresh plan up to the end of its first coached-step training: job1 the basics, job2 round one."""
        self.assertTrue(self.start()["ok"])
        self.hub.finished = True
        self.hub.end("job1")
        self.pilot.tick()
        self.best.update(job1=115.6, job2=103.0)
        self.hub.end("job2")

    def test_the_second_step_runs_in_rounds_the_coach_sets_up(self):
        result = self.start()
        self.assertIn("AI 教练", result["text"])
        self.assertEqual((self.hub.calls[0]["action"], self.hub.calls[0]["hours"]), ("start", 1.0))
        self.assertEqual(self.plan()["totalHours"], 2.0, "one hour of basics is not on the job row yet, two are still to come")
        self.hub.finished = True
        self.hub.end("job1")
        self.pilot.tick()
        self.assertEqual((self.hub.calls[1]["action"], self.hub.calls[1]["hours"]), ("next", 1.0), "round one is the standard step, half as long")
        self.assertEqual((self.plan()["coach"]["round"], self.plan()["coach"]["rounds"]), (1, 2))
        self.assertEqual(self.asked, [], "nothing is asked while a round trains")

        self.best.update(job1=115.6, job2=103.0)
        self.hub.end("job2")
        self.assertTrue(self.pilot.tick())
        self.assertEqual(self.asked, ["job2"])
        self.assertEqual((len(self.hub.calls), self.plan()["state"]), (2, "running"))
        self.assertIn("教练正在看成绩", self.plan()["message"])
        self.assertTrue(self.plan()["coach"]["thinking"])
        self.assertFalse(self.pilot.tick(), "a thinking coach is waited for")
        self.assertEqual(self.asked, ["job2"])

        self.answer("job2")
        self.assertTrue(self.pilot.tick())
        call = self.hub.calls[2]
        self.assertEqual((call["action"], call["job"], call["coach"], call["model"], call["hours"]),
                         ("continue-job", "job2", True, "job2", 1.0), "the plan's hours, not the coach's")
        shown = self.plan()
        self.assertEqual((shown["job"], shown["coach"]["round"], shown["coach"]["thinking"]), ("job3", 2, False))
        self.assertEqual(shown["coach"]["notes"][0]["changes"], ["探索力度 0.01 → 0.005", "打开探索模式"])
        self.assertIn("第 2 轮按 AI 教练的安排在练：探索偏多，收一收（改动：探索力度 0.01 → 0.005；打开探索模式）", shown["message"])

        self.hub.end("job3")
        self.pilot.tick()
        self.assertEqual((self.plan()["state"], len(self.hub.calls), self.asked), ("done", 3, ["job2"]))

    def test_the_last_network_or_an_earlier_faster_round_can_be_the_start(self):
        self.to_second_round()
        self.pilot.tick()
        self.answer("job2", start="last")
        self.pilot.tick()
        self.assertEqual(self.hub.calls[-1]["model"], "job2:last")

    def test_a_round_that_got_slower_is_not_built_upon(self):
        self.to_second_round()
        self.best.update(job1=101.0, job2=103.0)
        self.pilot.tick()
        self.answer("job2", settings=[], switches=[])
        self.pilot.tick()
        self.assertEqual((self.hub.calls[-1]["job"], self.hub.calls[-1]["model"]), ("job2", "job1"))
        self.assertIn("设置没有改动", self.plan()["message"])

    def test_a_coach_that_cannot_be_reached_never_strands_the_plan(self):
        self.to_second_round()
        self.pilot.tick()
        self.states["job2"] = {"state": "failed", "error": "API Key 不对或已经失效。"}
        self.assertTrue(self.pilot.tick())
        call = self.hub.calls[-1]
        self.assertEqual((call["action"], call["job"], call["hours"]), ("continue-job", "job2", 1.0))
        self.assertNotIn("coach", call)
        self.assertIn("没联系上（API Key 不对或已经失效）", self.plan()["message"])
        self.assertEqual(self.plan()["coach"]["notes"][0]["failed"], "API Key 不对或已经失效")
        self.hub.end("job3")
        self.pilot.tick()
        self.assertEqual(self.plan()["state"], "done")

    def test_an_old_failure_or_an_outdated_answer_is_asked_again(self):
        self.to_second_round()
        self.states["job2"] = {"state": "failed", "error": "earlier, by hand"}
        self.pilot.tick()
        self.assertEqual((self.asked, len(self.hub.calls)), (["job2"], 2), "a failure from before the plan asked is not its answer")
        self.states["job2"] = {"state": "done", "stale": True, "advice": ADVICE}
        self.pilot.tick()
        self.assertEqual((self.asked, len(self.hub.calls)), (["job2", "job2"], 2))

    def test_a_kart_with_a_model_has_the_coach_read_it_before_round_one(self):
        self.hub.finished, self.origin = True, "old-best"
        self.hub.jobs["old-best"] = {"worker": "pc", "status": "stopped", "args": []}
        self.best["old-best"] = 104.0
        result = self.start("quick")
        self.assertTrue(result["ok"])
        self.assertIn("先看一下现有的成绩", result["text"])
        self.assertEqual((self.hub.calls, self.asked), ([], ["old-best"]))
        shown = self.plan()
        self.assertEqual((shown["job"], shown["jobs"], shown["coach"]["round"], shown["coach"]["rounds"], shown["totalHours"]),
                         (None, [], 0, 2, 0.6))
        self.assertIn("现有的成绩", shown["message"])
        self.assertFalse(self.pilot.tick() and self.hub.calls, "no answer yet, nothing dispatched")
        self.answer("old-best")
        self.pilot.tick()
        call = self.hub.calls[0]
        self.assertEqual((call["action"], call["job"], call["coach"], call["model"], call["hours"]),
                         ("continue-job", "old-best", True, "old-best", 0.3))
        self.hub.end(self.plan()["job"])
        self.pilot.tick()
        self.assertEqual(self.asked, ["old-best", self.plan()["jobs"][0]], "round two is read from round one")

    def test_no_answer_about_the_old_model_starts_the_standard_step(self):
        self.hub.finished, self.origin = True, "old-best"
        self.hub.jobs["old-best"] = {"worker": "pc", "status": "done", "args": []}
        self.start("quick")
        self.states["old-best"] = {"state": "failed", "error": "连不上"}
        self.pilot.tick()
        self.assertEqual((self.hub.calls[0]["action"], self.hub.calls[0]["hours"]), ("next", 0.3))
        self.assertEqual((self.plan()["coach"]["round"], self.plan()["state"]), (1, "running"))

    def test_a_full_computer_is_waited_for_with_the_same_model(self):
        self.to_second_round()
        self.pilot.tick()
        self.answer("job2", start="last")
        self.hub.full = True
        self.pilot.tick()
        self.assertTrue(self.plan()["waiting"])
        self.assertEqual(self.plan()["coach"]["round"], 2)
        self.hub.full = False
        self.pilot.tick()
        call = self.hub.calls[-1]
        self.assertEqual((call["job"], call["coach"], call["model"]), ("job2", True, "job2:last"))
        self.assertEqual((self.plan()["job"], self.plan()["waiting"]), ("job3", False))

    def test_a_plan_stopped_between_rounds_resumes_with_the_coach(self):
        self.to_second_round()
        self.pilot.tick()
        self.pilot.stop(self.plan()["id"])
        self.assertEqual(self.plan()["state"], "stopped")
        before = len(self.hub.calls)
        result = self.pilot.resume(self.plan()["id"])
        self.assertTrue(result["ok"])
        self.assertEqual((self.plan()["state"], len(self.hub.calls)), ("running", before), "nothing is trained twice")
        self.answer("job2")
        self.pilot.tick()
        self.assertTrue(self.hub.calls[-1]["coach"])

    def test_a_round_that_was_interrupted_is_finished_before_the_next(self):
        self.to_second_round()
        self.hub.jobs["job2"]["status"] = "killed"  # the worker went down under it
        self.hub.saved.add("job2")
        self.hub.hours["job2"] = 0.4
        self.pilot.tick()
        self.assertEqual(self.plan()["state"], "interrupted")
        self.pilot.resume(self.plan()["id"])
        call = self.hub.calls[-1]
        self.assertEqual((call["action"], call["job"], call["hours"]), ("continue-job", "job2", 0.6), "what is left of this round's hour")

    def test_a_restarted_panel_asks_again_and_carries_on(self):
        self.to_second_round()
        self.pilot.tick()
        self.pilot = self.make()
        del self.states["job2"]  # the thinking was in the old panel's memory
        self.assertEqual(self.plan()["coach"]["round"], 1)
        self.pilot.tick()
        self.assertEqual(self.asked, ["job2", "job2"])
        self.answer("job2")
        self.pilot.tick()
        self.assertEqual(self.plan()["job"], "job3")

    def test_a_coach_that_is_not_set_up_is_said_before_anything_starts(self):
        self.ready = False
        result = self.start()
        self.assertEqual((result["ok"], "AI 教练还没有设置好" in result["text"], self.hub.calls), (False, True, []))
        plain = autopilot.Autopilot(
            self.folder / "plain.json", hub_data=self.hub.data, act=self.hub.act, has_finished_model=lambda *args: False,
            has_saved_model=lambda name: False, pick_machine=lambda data: ("pc", ""), job_hours=lambda name: 0.0, settle=0)
        self.assertFalse(plain.start("village_R01", 0, "standard", 2, RACE, coach=True)["ok"])
        self.assertTrue(plain.start("village_R01", 0, "standard", 2, RACE)["ok"])

    def test_a_plan_without_the_coach_is_what_it_always_was(self):
        self.start(coach=False)
        self.hub.finished = True
        self.hub.end("job1")
        self.pilot.tick()
        self.assertEqual(self.hub.calls[1]["hours"], 2.0)
        self.assertIsNone(self.plan()["coach"])
        self.hub.end("job2")
        self.pilot.tick()
        self.assertEqual((self.plan()["state"], self.asked), ("done", []))

    def test_the_time_left_counts_the_rounds_not_started_yet(self):
        self.to_second_round()
        rows = {"job1": {"name": "job1", "hours": 1.0, "planned": 1.0, "best": 115.6, "active": False},
                "job2": {"name": "job2", "hours": 1.0, "planned": 1.0, "best": 103.0, "active": False}}
        shown = self.plan(rows)
        self.assertEqual((shown["doneHours"], shown["totalHours"], shown["best"], shown["bestJob"]), (2.0, 3.0, 103.0, "job2"))
        self.assertEqual([preset["hours"][1] / autopilot.COACH_ROUNDS[preset["id"]] for preset in autopilot.presets()],
                         [0.3, 1.0, 2.0])


class PanelAutopilotTest(unittest.TestCase):
    """The panel's side: what it checks before a plan starts, and where the plan hears about a stop."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.calls = []
        pilot = autopilot.Autopilot(
            self.folder / "autopilot.json", hub_data=lambda: {"jobs": {}, "workers": {}},
            act=lambda body: {"ok": False, "text": "not dispatched in this test"},
            has_finished_model=lambda *args: False, has_saved_model=lambda name: False,
            pick_machine=lambda data: (None, "训练程序没有在运行"), job_hours=lambda name: 0.0, settle=0)
        self.enterContext(patch.object(panel, "AUTOPILOT", pilot))
        self.enterContext(patch.object(panel, "tracks", lambda: [{"track": "village_R01", "name": "城镇 高速公路"}]))
        self.enterContext(patch.object(panel, "karts", lambda: [{"id": 0, "name": "练习车"}]))
        self.enterContext(patch.object(panel, "hub_data", lambda: {"jobs": {"job1": {}}, "workers": {}}))
        self.pilot = pilot

    def test_start_is_validated_before_anything_is_dispatched(self):
        self.assertIn("不能训练", panel.act({"action": "autopilot-start", "track": "nowhere"})["text"])
        self.assertIn("车型不认识", panel.act({"action": "autopilot-start", "track": "village_R01", "kart": 9})["text"])
        self.assertIn("操作频率", panel.act({"action": "autopilot-start", "track": "village_R01", "kart": 0, "repeat": 99})["text"])
        result = panel.act({"action": "autopilot-start", "track": "village_R01", "kart": 0, "preset": "quick"})
        self.assertEqual(result, {"ok": False, "text": "训练程序没有在运行"})

    def test_the_coach_flag_reaches_the_plan_only_as_a_real_true(self):
        with patch.object(self.pilot, "start", return_value={"ok": True, "text": ""}) as started:
            panel.act({"action": "autopilot-start", "track": "village_R01", "kart": 0, "preset": "quick", "coach": True})
            panel.act({"action": "autopilot-start", "track": "village_R01", "kart": 0, "preset": "quick", "coach": "yes"})
            panel.act({"action": "autopilot-start", "track": "village_R01", "kart": 0, "preset": "quick"})
        self.assertEqual([call.kwargs["coach"] for call in started.call_args_list], [True, False, False])

    def test_the_ordinary_stop_action_tells_the_plan(self):
        with patch.object(panel, "run", return_value={"ok": True, "text": "stopped"}), \
                patch.object(self.pilot, "note_stopped") as told:
            panel.act({"action": "stop", "job": "job1"})
        told.assert_called_once_with("job1")
        with patch.object(panel, "run", return_value={"ok": False, "text": "not active"}), \
                patch.object(self.pilot, "note_stopped") as told:
            panel.act({"action": "stop", "job": "job1"})
        told.assert_not_called()

    def test_overview_carries_plans_presets_and_whether_this_panel_follows_them(self):
        shown = panel.autopilot_view([])
        self.assertEqual(shown["plans"], [])
        self.assertEqual([row["id"] for row in shown["presets"]], ["quick", "standard", "long"])
        self.assertIs(shown["watching"], False)

    def test_local_worker_is_found_or_explained(self):
        import socket
        import time
        name = socket.gethostname()
        ready = {"workers": {name: {"approved": True, "local_worker": True, "seen": time.time()}}}
        self.assertEqual(panel.autopilot_machine(ready), (name, ""))
        gone = {"workers": {name: {"approved": True, "local_worker": True, "seen": 0}}}
        machine, why = panel.autopilot_machine(gone)
        self.assertIsNone(machine)
        self.assertIn("启动后台服务", why)
        with patch.dict(panel.SERVICE_STARTUP, {"state": "starting"}):
            self.assertIn("正在启动", panel.autopilot_machine(gone)[1])


if __name__ == "__main__":
    unittest.main()
