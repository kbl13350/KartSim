"""Tests for the AI coach: what it sends, what it accepts back, and what the panel dispatches from it.

Run with python webclone/rl/test_coach.py. No network and no key needed: the service is a function in the test.
"""
import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import coach
import newmap
import panel

TRACK = "village_R01"
KEY = "sk-test-0123456789abcdef"  # made up for the tests
KNOBS = [knob for knob in newmap.KNOBS if knob[0] in panel.COACH_KNOBS]
SWITCHES = [(flag, label, text) for flag, label, text, _ in newmap.SWITCHES if flag in panel.COACH_SWITCHES]
LOG = [
    "map=village_R01 track=village_R01-track.1s lapLength=3711 m envs=192 obsDim=82 device=mps",
    "started from village_R01-s1.pt: 68812800 decisions, best race 115.63 s",
    "RACE round=20 hours=0.01 fell 90.11 s (3510 m) boosters=0 mini_boosts=0 exceeds=0 drifting=0% collisions=78 "
    "end_nitro=0 end_gauge=0.000 last_charge_remaining_m=3659.051 last_use_remaining_m=3659.051 final_500_s=na | best=None",
    "round 21 decisions=1.03M fps= 72447 speed=243.7 km/h",
    "RESULT ghost saved: /Users/someone/project/runs/x/records/.pending-40.ksv (104.912 s)",
    "RACE round=40 hours=0.50 finished 104.13 s (7422 m) boosters=34 mini_boosts=8 exceeds=8 drifting=76% collisions=2 "
    "end_nitro=0 end_gauge=1.000 last_charge_remaining_m=12.611 last_use_remaining_m=37.300 final_500_s=6.880 | best=104.13",
    "ROLLBACK restored best.pt after 3 regressed evaluations; continuing",
    "RACE round=60 hours=1.00 finished 103.25 s (7422 m) boosters=34 mini_boosts=10 exceeds=7 drifting=75% collisions=2 "
    "end_nitro=2 end_gauge=0.000 last_charge_remaining_m=4.899 last_use_remaining_m=91.153 final_500_s=7.024 | best=103.25",
]
PROGRESS = ["round,decisions,hours,fps,episode_m_per_s,episode_m,fell,stalled,entropy,kl,value_loss,race_outcome,race_s,race_m,best_s",
            "1,49152,0.000,50076,29.47,126,0.00,0.10,2.227,0.0078,0.0010,,,,",
            "2,98304,0.500,50076,60.00,3000,0.00,0.00,2.100,0.0070,0.0002,finished,104.13,7422,104.13",
            "3,147456,1.000,50076,67.00,3300,0.00,0.02,2.060,0.0072,0.0001,finished,103.25,7422,103.25",
            "4,196608,1.0"]  # caught mid-line
ANSWER = {"headline": "后半程进步变慢，探索力度偏大", "trend": "plateau",
          "findings": ["最近 20 场中位数 103.5 秒，和最好成绩只差 0.5 秒", "碰墙已经很少"],
          "start": "best", "hours": 1.5,
          "settings": [{"flag": "--entropy", "value": 0.005, "reason": "动作已经稳定，减少随机尝试"}],
          "switches": [], "expect": "预计再快 0.5 到 1 秒", "stop": False}


class Service:
    """A chat service that answers from a script and remembers what it was asked."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, url, *, method="GET", headers=None, body=None, proxy="", timeout=300):
        self.calls.append({"url": url, "method": method, "headers": dict(headers or {}),
                           "body": json.loads(body) if body else None, "proxy": proxy})
        reply = self.replies.pop(0) if self.replies else chat(ANSWER)
        if isinstance(reply, Exception):
            raise reply
        return reply


def chat(content, finish="stop"):
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    return 200, json.dumps({"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": finish}]})


class CoachCase(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.service = Service()
        self.coach = coach.Coach(self.folder, KNOBS, SWITCHES, transport=self.service, environ={})

    def configure(self, **extra):
        return self.coach.save({"provider": "deepseek", "apiKey": KEY, **extra})


class SettingsTest(CoachCase):
    def test_the_key_never_reaches_the_page_and_the_file_is_private(self):
        shown = self.configure()
        self.assertNotIn(KEY, json.dumps(shown))
        self.assertEqual((shown["hasKey"], shown["keyTail"], shown["configured"]), (True, KEY[-4:], True))
        self.assertEqual((shown["provider"], shown["model"], shown["baseUrl"]),
                         ("deepseek", "deepseek-v4-pro", "https://api.deepseek.com"))
        self.assertEqual(self.coach.settings()["apiKey"], KEY)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE((self.folder / "coach.json").stat().st_mode), 0o600)

    def test_an_empty_key_keeps_the_saved_one_and_each_service_keeps_its_own(self):
        self.configure()
        self.coach.save({"provider": "deepseek", "apiKey": "", "model": "deepseek-flash"})
        self.assertEqual((self.coach.settings()["apiKey"], self.coach.settings()["model"]), (KEY, "deepseek-flash"))
        shown = self.coach.save({"provider": "openai", "apiKey": ""})
        self.assertEqual((shown["hasKey"], shown["configured"], shown["model"]), (False, False, "gpt-6.2-astra"))
        self.assertEqual(self.coach.save({"provider": "deepseek"})["model"], "deepseek-flash", "its own model is remembered")
        self.assertTrue(self.coach.configured())
        self.assertFalse(self.coach.save({"provider": "deepseek", "clearKey": True})["hasKey"])

    def test_what_is_typed_is_checked(self):
        for body, word in [({"provider": "nobody"}, "不认识"), ({"provider": "deepseek", "model": "two words"}, "模型名"),
                           ({"provider": "custom", "model": "m", "baseUrl": "ftp://x"}, "接口地址"),
                           ({"provider": "custom", "model": "m", "baseUrl": "https://user:pw@host/v1"}, "账号密码"),
                           ({"provider": "deepseek", "proxy": "socks5://127.0.0.1:1"}, "代理"),
                           ({"provider": "deepseek", "apiKey": "has space in it"}, "API Key"),
                           ("not a dict", "无效")]:
            with self.assertRaises(ValueError) as raised:
                self.coach.save(body)
            self.assertIn(word, str(raised.exception))
        shown = self.coach.save({"provider": "custom", "model": "my-model", "apiKey": KEY,
                                 "baseUrl": "https://relay.example.com/v1/chat/completions/"})
        self.assertEqual(shown["baseUrl"], "https://relay.example.com/v1", "a pasted endpoint is cut back to its base")

    def test_a_key_in_the_environment_is_used_when_none_is_saved(self):
        from_env = coach.Coach(self.folder, KNOBS, SWITCHES, transport=self.service, environ={"DEEPSEEK_API_KEY": KEY})
        shown = from_env.public()
        self.assertEqual((shown["configured"], shown["fromEnv"]), (True, True))
        self.assertNotIn(KEY, json.dumps(shown))

    def test_a_damaged_settings_file_reads_as_not_set_up(self):
        (self.folder / "coach.json").write_text("{broken", "utf-8")
        self.assertFalse(self.coach.configured())
        self.assertEqual(self.coach.public()["provider"], "deepseek")


class RequestTest(CoachCase):
    def test_the_question_goes_to_the_chosen_service_as_a_json_chat(self):
        self.configure(proxy="http://127.0.0.1:7890")
        self.assertEqual(self.coach.chat("system", "user"), json.dumps(ANSWER, ensure_ascii=False))
        sent = self.service.calls[0]
        self.assertEqual((sent["url"], sent["method"], sent["proxy"]),
                         ("https://api.deepseek.com/chat/completions", "POST", "http://127.0.0.1:7890"))
        self.assertEqual(sent["headers"]["Authorization"], f"Bearer {KEY}")
        self.assertEqual(sent["body"], {"model": "deepseek-v4-pro", "response_format": {"type": "json_object"},
                                        "messages": [{"role": "system", "content": "system"},
                                                     {"role": "user", "content": "user"}]})

    def test_a_service_without_json_mode_is_asked_again_without_it(self):
        self.configure()
        self.service.replies = [(400, '{"error": {"message": "response_format is not supported"}}'), chat(ANSWER)]
        self.coach.chat("system", "user")
        self.assertNotIn("response_format", self.service.calls[1]["body"])

    def test_failures_are_explained_and_never_show_the_key(self):
        self.configure()
        for reply, word in [((401, json.dumps({"error": {"message": f"Incorrect API key provided: {KEY}"}})), "API Key 不对"),
                            ((402, '{"error": {"message": "Insufficient Balance"}}'), "余额不足"),
                            ((404, "not found"), "模型名"), ((429, "{}"), "太频繁"), ((503, "{}"), "暂时出错"),
                            (OSError("connection refused"), "连不上 api.deepseek.com"),
                            ((200, "<html>a login page</html>"), "接口地址可能填错"),
                            ((200, '{"choices": []}'), "读不懂"), (chat("   "), "没有给出内容"),
                            (chat("", finish="length"), "截断")]:
            self.service.replies = [reply]
            with self.assertRaises(coach.CoachError) as raised:
                self.coach.chat("system", "user")
            self.assertIn(word, str(raised.exception))
            self.assertNotIn(KEY, str(raised.exception))

    def test_nothing_is_asked_without_a_key(self):
        with self.assertRaises(coach.CoachError):
            self.coach.chat("system", "user")
        self.assertEqual(self.service.calls, [])

    def test_the_connection_test_lists_models_and_checks_the_chosen_one(self):
        self.configure()
        models = json.dumps({"object": "list", "data": [{"id": "deepseek-flash"}, {"id": "deepseek-v4-pro"}]})
        self.service.replies = [(200, models)]
        result = self.coach.test()
        self.assertEqual((result["ok"], result["models"]), (True, ["deepseek-flash", "deepseek-v4-pro"]))
        self.assertEqual((self.service.calls[0]["url"], self.service.calls[0]["method"]),
                         ("https://api.deepseek.com/models", "GET"))
        self.coach.save({"provider": "deepseek", "model": "renamed-model"})
        self.service.replies = [(200, models)]
        result = self.coach.test()
        self.assertFalse(result["ok"])
        self.assertIn("renamed-model", result["text"])
        self.service.replies = [(404, "no such route"), chat('{"ok": true}')]  # a relay without a model list
        self.assertTrue(self.coach.test()["ok"])
        self.service.replies = [(401, "{}")]
        with self.assertRaises(coach.CoachError):
            self.coach.test()


class DigestTest(unittest.TestCase):
    def test_races_and_their_driving_figures_are_read_from_the_log(self):
        rows = coach.race_rows(LOG)
        self.assertEqual([(row["h"], row["outcome"], row["s"], row["m"]) for row in rows],
                         [(0.01, "fell", 90.11, 3510), (0.5, "finished", 104.13, 7422), (1.0, "finished", 103.25, 7422)])
        self.assertEqual(rows[2], {"h": 1.0, "outcome": "finished", "s": 103.25, "m": 7422, "boosters": 34, "miniBoosts": 10,
                                   "exceeds": 7, "driftingPct": 75, "collisions": 2, "endNitro": 2, "endGauge": 0.0,
                                   "final500S": 7.024})
        self.assertNotIn("final500S", rows[0], "a race that did not finish has no last 500 m")

    def test_the_digest_sums_a_training_up_without_paths(self):
        facts = coach.digest({"job": "x"}, {"--entropy": 0.01}, ["--explore"], LOG, PROGRESS)
        self.assertEqual(facts["result"]["outcomes"], {"fell": 1, "finished": 2})
        self.assertEqual((facts["result"]["bestS"], facts["result"]["bestAtHours"], facts["result"]["recentFinished"]),
                         (103.25, 1.0, "2/3"))
        self.assertEqual(facts["bestRace"]["s"], 103.25)
        self.assertEqual(facts["rollbacks"], 1)
        self.assertEqual(facts["switchesOn"], ["--explore"])
        self.assertEqual([point["h"] for point in facts["learning"]], [0.0, 0.5, 1.0], "the half-written last line is skipped")
        self.assertNotIn("/Users/", json.dumps(facts))
        self.assertEqual(coach.basis(LOG, "done"), {"races": 3, "status": "done", "hours": 1.0})

    def test_a_long_training_is_sampled_keeping_both_ends(self):
        many = [f"RACE round={n} hours={n / 100:.2f} finished {200 - n:.2f} s (7422 m) collisions={n} | best=1" for n in range(1, 101)]
        facts = coach.digest({}, {}, [], many, [])
        self.assertEqual(len(facts["timeline"]), coach.TIMELINE)
        self.assertEqual((facts["timeline"][0]["s"], facts["timeline"][-1]["s"]), (199.0, 100.0))
        self.assertEqual(facts["recentAverages"]["collisions"], 90.5)
        self.assertEqual(facts["learning"], [])

    def test_a_training_that_never_finished_reports_how_far_it_got(self):
        facts = coach.digest({}, {}, [], LOG[:3], [])
        self.assertEqual((facts["result"]["bestS"], facts["result"]["farthestM"], facts["bestRace"]), (None, 3510, None))

    def test_the_prompt_names_every_allowed_setting_and_nothing_else(self):
        prompt = coach.system_prompt(KNOBS, SWITCHES)
        for flag in (*panel.COACH_KNOBS, *panel.COACH_SWITCHES):
            self.assertIn(flag, prompt)
        for flag in ("--seed", "--start-section", "--ksv-time-reward", "--reverse-start", "--shortcut-reward"):
            self.assertNotIn(flag, prompt)
        self.assertIn("JSON", prompt)


class CleanTest(unittest.TestCase):
    def clean(self, raw, settings=None, switches=()):
        return coach.clean({**ANSWER, **raw}, KNOBS, SWITCHES, settings or {}, switches)

    def test_only_allowed_settings_inside_their_ranges_survive(self):
        advice = self.clean({"settings": [
            {"flag": "--entropy", "value": 5, "reason": "too high"}, {"flag": "--seed", "value": 3},
            {"flag": "--lr", "value": "0.001"}, {"flag": "--wall-penalty", "value": 0.4, "reason": "already so"},
            {"flag": "--wall-speed-penalty", "value": 2}, {"flag": "--wall-speed-penalty", "value": 9},
            {"flag": "--official", "value": float("nan")}, "nonsense"]})
        self.assertEqual([(entry["flag"], entry["value"], entry["before"]) for entry in advice["settings"]],
                         [("--entropy", 0.2, 0.01), ("--wall-speed-penalty", 2.0, 0.0)])
        self.assertEqual(advice["settings"][0]["label"], "探索力度")

    def test_a_change_is_measured_against_what_the_training_ran_with(self):
        advice = self.clean({"settings": [{"flag": "--gauge-reward", "value": 0}, {"flag": "--entropy", "value": 0.01}]},
                            settings={"--gauge-reward": 100.0, "--entropy": 0.02})
        self.assertEqual([(entry["flag"], entry["before"], entry["value"]) for entry in advice["settings"]],
                         [("--gauge-reward", 100.0, 0.0), ("--entropy", 0.02, 0.01)])

    def test_switches_start_and_hours_are_brought_into_shape(self):
        advice = self.clean({"switches": [{"flag": "--explore", "on": True}, {"flag": "--flying-start", "on": False},
                                          {"flag": "--reverse-start", "on": True}, {"flag": "--finish-drift-guard", "on": "yes"}],
                             "start": "LAST", "hours": 99, "trend": "great", "stop": "true"})
        self.assertEqual([(entry["flag"], entry["on"]) for entry in advice["switches"]], [("--explore", True)])
        self.assertEqual((advice["start"], advice["hours"], advice["trend"], advice["stop"]), ("best", 24.0, "", False))
        self.assertEqual(self.clean({"hours": 0.001, "start": "last"})["hours"], 0.05)
        self.assertEqual(self.clean({"hours": "long"})["hours"], 1.0)
        off = self.clean({"switches": [{"flag": "--explore", "on": False}]}, switches=["--explore"])
        self.assertEqual([(entry["flag"], entry["on"]) for entry in off["switches"]], [("--explore", False)])

    def test_an_answer_that_says_nothing_is_refused(self):
        for raw in ([1, 2], {"headline": " "}):
            with self.assertRaises(coach.CoachError):
                coach.clean(raw, KNOBS, SWITCHES, {}, [])

    def test_the_reply_may_wrap_its_json(self):
        self.assertEqual(coach.parse_json('好的：\n```json\n{"headline": "x"}\n```'), {"headline": "x"})
        for text in ("no json here", "{broken", ""):
            with self.assertRaises(coach.CoachError):
                coach.parse_json(text)

    def test_advice_is_laid_over_the_old_settings(self):
        advice = self.clean({"settings": [{"flag": "--entropy", "value": 0.005}],
                             "switches": [{"flag": "--explore", "on": True}, {"flag": "--flying-start", "on": False}]},
                            switches=["--flying-start"])
        self.assertEqual(coach.apply(advice, {"--seed": 7, "--entropy": 0.02}, ["--flying-start", "--reverse-start"]),
                         ({"--seed": 7, "--entropy": 0.005}, ["--explore", "--reverse-start"]))


class AdviceTest(CoachCase):
    def gather(self, races=3, status="done"):
        return lambda: ({"task": {"job": "run"}}, {"races": races, "status": status, "hours": 1.0}, {}, [])

    def test_an_advice_is_asked_once_and_kept(self):
        self.configure()
        record = self.coach.analyse("run", self.gather())
        self.assertEqual((record["advice"]["headline"], record["model"], record["provider"]),
                         (ANSWER["headline"], "deepseek-v4-pro", "DeepSeek"))
        asked = self.service.calls[0]["body"]["messages"]
        self.assertIn("--entropy", asked[0]["content"])
        self.assertEqual(json.loads(asked[1]["content"]), {"task": {"job": "run"}})
        self.assertEqual(self.coach.analyse("run", self.gather())["at"], record["at"])
        self.assertEqual(len(self.service.calls), 1, "nothing new to read, nothing new to pay for")
        self.coach.analyse("run", self.gather(races=4))
        self.coach.analyse("run", self.gather(races=4), force=True)
        self.assertEqual(len(self.service.calls), 3, "more races or an explicit request ask again")
        self.assertNotIn(KEY, (self.folder / "coach" / "run.json").read_text("utf-8"))

    def test_a_training_without_a_timed_race_is_not_sent(self):
        self.configure()
        with self.assertRaises(coach.CoachError) as raised:
            self.coach.analyse("run", self.gather(races=0))
        self.assertIn("还没有做过计时赛", str(raised.exception))
        self.assertEqual(self.service.calls, [])

    def wait(self, job):
        deadline = time.monotonic() + 5
        while self.coach.state(job)["state"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
        return self.coach.state(job, {"races": 3, "status": "done", "hours": 1.0})

    def test_the_page_follows_an_analysis_in_the_background(self):
        self.configure()
        self.assertEqual(self.coach.state("run")["state"], "none")
        self.assertTrue(self.coach.request("run", self.gather())["ok"])
        found = self.wait("run")
        self.assertEqual((found["state"], found["stale"], found["record"]["advice"]["hours"]), ("done", False, 1.5))
        self.assertTrue(self.coach.state("run", {"races": 9, "status": "done", "hours": 2.0})["stale"])

    def test_a_failed_analysis_says_why_and_can_be_asked_again(self):
        self.configure()
        self.service.replies = [(401, "{}")]
        self.coach.request("run", self.gather())
        found = self.wait("run")
        self.assertEqual(found["state"], "failed")
        self.assertIn("API Key", found["error"])
        self.coach.request("run", self.gather())
        self.assertEqual(self.wait("run")["state"], "done")

    def test_job_names_cannot_leave_the_cache_folder(self):
        for name in ("../coach", "a/b", ""):
            with self.assertRaises(coach.CoachError):
                self.coach.request(name, self.gather())
            self.assertIsNone(self.coach.record(name))

    def test_the_training_that_followed_an_advice_is_remembered(self):
        self.configure()
        self.coach.analyse("run", self.gather())
        self.coach.mark_applied("run", "run-x-coach")
        self.assertEqual(self.coach.applied_to("run-x-coach")[0], "run")
        self.assertIsNone(self.coach.applied_to("another"))
        self.coach.analyse("run", self.gather(races=4))
        self.assertEqual(self.coach.applied_to("run-x-coach")[0], "run", "a newer advice keeps what the older one led to")


class PanelCoachTest(unittest.TestCase):
    """The panel's side: which model a next round starts from, and how an advice becomes a dispatch."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.service = Service()
        self.coach = coach.Coach(self.folder, KNOBS, SWITCHES, transport=self.service, environ={})
        self.enterContext(patch.object(panel, "COACH", self.coach))
        self.old = {"worker": "worker", "status": "done", "args": [
            "--map", TRACK, "--hours", "2", "--init", "first.pt", "--gauge-reward", "0", "--entropy", "0.02",
            "--seed", "7", "--flying-start"]}
        self.data = {"jobs": {"old": self.old, "first": {"worker": "worker", "status": "done", "args": ["--map", TRACK]}},
                     "workers": {"worker": {"approved": True}}}
        self.enterContext(patch.object(panel, "hub_data", lambda: self.data))
        self.enterContext(patch.object(panel, "tracks", lambda: [{"track": TRACK, "name": "测试赛道"}]))
        self.enterContext(patch.object(panel, "karts", lambda: [{"id": 0, "name": "练习车"}]))
        self.enterContext(patch.object(panel.farm, "LOCAL_ONLY", False))
        self.enterContext(patch.object(panel, "section_problem", lambda track, settings: None))
        self.models = self.enterContext(patch.object(
            panel.newmap, "model_of", side_effect=lambda start, *args, **kwargs: (start, "best", Path("model.pt"))))
        self.ran = self.enterContext(patch.object(panel, "run", return_value={
            "ok": True, "text": "RESULT 已派给 worker：任务 village_R01-x-coach（测试赛道，自己配的，1.5 小时），从 old 起步。"}))

    def advise(self, **answer):
        self.coach.save({"provider": "deepseek", "apiKey": KEY})
        self.service.replies = [chat({**ANSWER, **answer})]
        settings, switches = panel.coach_job_settings(self.old)
        return self.coach.analyse("old", lambda: ({}, {"races": 3, "status": "done", "hours": 1.0}, settings, switches))

    def test_the_page_picks_the_best_or_the_last_model(self):
        panel.act({"action": "continue-job", "job": "old", "hours": 1, "from": "last"})
        self.assertEqual(self.models.call_args.args[0], "old:last")
        self.assertIn("old:last", self.ran.call_args.args)
        panel.act({"action": "continue-job", "job": "old", "hours": 1, "from": "best"})
        self.assertEqual(self.ran.call_args.args[self.ran.call_args.args.index("--from") + 1], "old")
        self.assertIn("刷新网页", panel.act({"action": "continue-job", "job": "old", "hours": 1, "from": "newest"})["text"])

    def test_a_missing_model_is_said_in_the_words_of_the_choice(self):
        self.models.side_effect = SystemExit("no such model")
        self.assertIn("改选“最后的状态”", panel.act({"action": "continue-job", "job": "old", "hours": 1, "from": "best"})["text"])
        self.assertIn("改选“最好成绩”", panel.act({"action": "continue-job", "job": "old", "hours": 1, "from": "last"})["text"])
        self.ran.assert_not_called()

    def test_the_settings_the_coach_reads_are_what_the_job_ran_with(self):
        settings, switches = panel.coach_job_settings(self.old)
        self.assertEqual((settings["--entropy"], settings["--gauge-reward"], settings["--wall-penalty"]), (0.02, 0.0, 0.4))
        self.assertEqual(switches, ["--flying-start"])
        fresh, _ = panel.coach_job_settings({"args": ["--map", TRACK]})
        self.assertEqual(fresh["--gauge-reward"], 100.0, "a job from scratch that names no gauge reward runs the standard one")

    def test_an_advice_becomes_a_tagged_dispatch_with_its_changes_on_top(self):
        self.advise(settings=[{"flag": "--entropy", "value": 0.005}, {"flag": "--wall-speed-penalty", "value": 1}],
                    switches=[{"flag": "--explore", "on": True}, {"flag": "--flying-start", "on": False}])
        result = panel.act({"action": "continue-job", "job": "old", "hours": 1.5, "from": "best", "coach": True})
        self.assertTrue(result["ok"])
        self.ran.assert_called_once_with("custom", TRACK, "worker", "1.5", "--from", "old", "--entropy", "0.005",
                                         "--seed", "7", "--wall-speed-penalty", "1.0", "--explore", "--tag", "coach")
        self.assertEqual(self.coach.applied_to("village_R01-x-coach")[0], "old")

    def test_coach_led_rounds_may_start_from_another_rounds_model(self):
        self.advise()
        panel.act({"action": "continue-job", "job": "old", "hours": 1, "coach": True, "model": "first"})
        args = self.ran.call_args.args
        self.assertEqual(args[args.index("--from") + 1], "first")
        self.assertEqual(args[args.index("--entropy") + 1], "0.005", "the settings are still the analysed job's, advised")

    def test_without_an_advice_nothing_is_dispatched_as_the_coachs(self):
        result = panel.act({"action": "continue-job", "job": "old", "hours": 1, "coach": True})
        self.assertEqual((result["ok"], "让教练分析" in result["text"]), (False, True))
        self.ran.assert_not_called()

    def test_a_failed_dispatch_is_not_recorded_as_followed(self):
        self.advise()
        self.ran.return_value = {"ok": False, "text": "worker 的训练位置已占满"}
        panel.act({"action": "continue-job", "job": "old", "hours": 1, "coach": True})
        self.assertEqual(self.coach.record("old")["applied"], [])

    def test_asking_needs_a_known_job_and_a_key(self):
        self.assertIn("不认识", panel.act({"action": "coach-advise", "job": "nobody"})["text"])
        self.assertIn("还没有设置", panel.act({"action": "coach-advise", "job": "old"})["text"])
        self.assertEqual(self.service.calls, [])
        self.assertEqual(panel.coach_summary(), {"configured": False, "label": "DeepSeek", "model": "deepseek-v4-pro"})

    def test_the_status_the_page_polls_carries_the_advice_but_no_key(self):
        self.advise()
        with patch.object(panel, "coach_basis", return_value={"races": 3, "status": "done", "hours": 1.0}):
            found = panel.coach_status("old")
        self.assertEqual((found["state"], found["stale"], found["advice"]["hours"], found["applied"]), ("done", False, 1.5, []))
        self.assertNotIn(KEY, json.dumps(found, ensure_ascii=False))
        self.assertEqual(panel.coach_status("never-asked")["state"], "none")

    def test_what_is_gathered_for_the_coach_names_no_folder_and_no_computer(self):
        runs = self.folder / "runs"
        (runs / "old").mkdir(parents=True)
        (runs / "old" / "log.txt").write_text("\n".join(LOG), "utf-8")
        (runs / "old" / "progress.csv").write_text("\n".join(PROGRESS), "utf-8")
        self.data["jobs"]["old"]["worker"] = "Someones-MacBook.local"
        with patch.object(panel.farm, "RUNS", runs), patch.object(panel.newmap, "maps", lambda: [
                {"track": TRACK, "name": "测试赛道", "laps": 2}]):
            facts, based_on, settings, switches = panel.coach_gather("old")
        text = json.dumps(facts, ensure_ascii=False)
        for secret in ("Someones-MacBook", str(self.folder), "/Users/"):
            self.assertNotIn(secret, text)
        self.assertEqual((facts["task"]["mapName"], facts["task"]["laps"], facts["task"]["lapLengthM"], facts["task"]["kart"]),
                         ("测试赛道", 2, 3711, "练习车"))
        self.assertEqual(facts["task"]["startedFrom"]["job"], "first")
        self.assertEqual(facts["result"]["bestS"], 103.25)
        self.assertEqual([entry["job"] for entry in facts["history"]], ["first"])
        self.assertEqual(based_on, {"races": 3, "status": "done", "hours": 1.0})
        self.assertEqual((settings["--entropy"], switches), (0.02, ["--flying-start"]))

    def test_the_diagnostics_bundle_never_collects_the_key(self):
        self.assertNotIn("coach", Path(panel.diagnostics.__file__).read_text("utf-8"))
        self.assertEqual(self.coach.path.parent, self.folder)
        self.assertEqual(panel.coach_ai.Coach(panel.config.LOCAL, [], []).path, panel.config.LOCAL / "coach.json")


if __name__ == "__main__":
    unittest.main()
