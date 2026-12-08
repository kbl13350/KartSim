"""车辆改装: the build code, and how it travels through race settings, job names, training and the panel.

Run with python webclone/rl/test_kart_build.py. The physics of a build is checked against the game's own garage
code in webclone/bench/test-kart-build.cjs.
"""
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import kart_build
import newmap
import panel
import race_options
import train

TRACK = "village_R01"
ROW = {"track": TRACK, "name": "测试赛道", "laps": 2, "gameType": "speed"}
X_KART, CLASSIC_KART = 1107, 1430
BUILD = "e1080h1080w1080b1080c132393"
ABLE = {X_KART: {"parts": "x", "locks": [False, False, False, True], "defaults": {}, "exceed": 0,
                 "progression": None, "cube": True},
        CLASSIC_KART: {"parts": None, "locks": [False] * 4, "defaults": {}, "exceed": 0,
                       "progression": "classic", "cube": True}}


class BuildCodeTest(unittest.TestCase):
    def test_the_stock_kart_is_the_empty_code(self):
        for nothing in ("", None, "  ", "p0000", "s102030"):
            self.assertEqual(kart_build.normalize(nothing), "")
        self.assertEqual(kart_build.marker(""), "")
        self.assertEqual(kart_build.label(""), "原装")

    def test_codes_are_put_in_one_canonical_form(self):
        self.assertEqual(kart_build.normalize("c933213"), "c133293")       # cube functions sorted
        self.assertEqual(kart_build.normalize("s753515"), "s153575")       # skills sorted
        self.assertEqual(kart_build.normalize("s905030"), "")              # a skill without points changes nothing
        self.assertEqual(kart_build.normalize("s951030"), "s102095")       # idle slots take the lowest free skills
        self.assertEqual(kart_build.normalize("e1080p00a0"), "e1080p00a0")
        self.assertEqual(kart_build.decode("e30x3s153575c132393"),
                         {"parts": {"engine": 30}, "exceed": 3, "skills": [(1, 5), (3, 5), (7, 5)],
                          "cube": [(1, 3), (2, 3), (9, 3)]})

    def test_what_the_garage_cannot_hold_is_rejected(self):
        for bad in ("zz", "h1e1", "pbbbb", "paaaa", "c111213", "s151525", "x11", "x0", "e0", "kbe1080", "c13"):
            with self.subTest(code=bad), self.assertRaises(ValueError):
                kart_build.normalize(bad)

    def test_a_build_is_described_in_words(self):
        self.assertEqual(kart_build.label("e1080paaa5c132393"),
                         "引擎 1080 · 强化 10/10/10/5 · 魔方 最高速度3 加速度3 漂移最佳化3")
        self.assertEqual(kart_build.short("e1080h1080paaa5c132393"), "部件×2 强化35 魔方")

    def test_each_generation_takes_only_its_own_changes(self):
        self.assertEqual(kart_build.capability(7, "某车 X")["parts"], "x")
        self.assertEqual(kart_build.capability(8, "某车 V1")["parts"], "v1")
        self.assertEqual(kart_build.capability(9, "某车 迅")["progression"], "xun")
        classic = kart_build.capability(3, "博特 Z7")
        self.assertEqual((classic["parts"], classic["progression"], classic["cube"]), (None, "classic", True))
        self.assertFalse(kart_build.capability(1, "棉花糖 C1")["cube"])     # the garage offers the first four none
        self.assertEqual(kart_build.check(BUILD[:-7] .replace("b1080", ""), ABLE[X_KART]), "e1080h1080w1080")
        for kart, code, why in [(X_KART, BUILD, "加速器槽是锁定的"), (X_KART, "e815c132393", "不在这代车的部件目录里"),
                                (X_KART, "paaa5", "没有 1–9 代的强化"), (X_KART, "x3", "超负荷"),
                                (CLASSIC_KART, "e1080", "不能在这里换部件"), (CLASSIC_KART, "s153575", "迅强化"),
                                (0, "c132393", "练习车不能改装")]:
            with self.subTest(kart=kart, code=code), self.assertRaisesRegex(ValueError, why):
                kart_build.check(code, ABLE.get(kart), kart)
        self.assertEqual(kart_build.part_values("v1", "engine")[1180], 1)
        self.assertNotIn(1180, kart_build.part_values("v1", "handle"))


class RaceWithBuildTest(unittest.TestCase):
    def test_the_stock_kart_changes_nothing(self):
        self.assertEqual(race_options.normalize("组队", "国服", "S3", ""), ("组队", "国服", "S3"))
        self.assertEqual(race_options.fields(race_options.DEFAULT),
                         {"mode": "个人", "speedVersion": "国服", "speedTier": "标准"})
        self.assertEqual(race_options.build_of(race_options.DEFAULT), "")

    def test_a_build_is_the_fourth_setting_everywhere(self):
        race = race_options.normalize("组队", "国服", "S3", BUILD)
        self.assertEqual(race, ("组队", "国服", "S3", BUILD))
        self.assertNotEqual(race, race[:3])
        self.assertEqual(race_options.tag(*race), f"-team-cn-s3-kb{BUILD}")
        self.assertEqual(race_options.cli_args(*race), ["--mode", "组队", "--speed-tier", "S3", "--kart-build", BUILD])
        self.assertEqual(race_options.from_args(["--map", TRACK, *race_options.cli_args(*race)]), race)
        self.assertEqual(race_options.from_markers(race_options.split_markers(race_options.tag(*race))), race)
        self.assertEqual(race_options.from_row(race_options.fields(race)), race)
        self.assertEqual((race_options.speed(*race), race_options.booster(race[0])), (2, 1))
        self.assertIn("改装 部件×4 魔方", race_options.short_label(*race))

    def test_ordinary_names_are_never_read_as_a_build(self):
        for text in ("gold_R01-s1-k1587-rpt4", "kbehind-kb-kbz1", "village_R01_AI-k1430_95621", "tw_facelift_village_R01_rvs-x-b0"):
            with self.subTest(text=text):
                self.assertEqual(race_options.build_of(race_options.from_markers(race_options.split_markers(text))), "")
        self.assertEqual(race_options.split_markers(f"gold_R01-s1-k{X_KART}-kb{BUILD}-rpt4"), (f"kb{BUILD}",))


class TrainWithBuildTest(unittest.TestCase):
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
            train.Worker("track.1s", 1, 1, "train", 2, 1000, 0.25, 2, kart=X_KART, **options)
        return seen["argv"]

    def test_the_env_server_gets_the_build_after_the_wall_slot(self):
        stock = self.argv()
        self.assertEqual(len(stock), 34, "the stock kart keeps the argv it always had")
        built = self.argv(race=race_options.normalize(None, None, None, BUILD))
        self.assertEqual(built, [*stock, "", BUILD])
        walled = self.argv(race=race_options.normalize(None, None, None, BUILD), virtual_wall_file="/walls/a.json")
        self.assertEqual(walled[34:], ["/walls/a.json", BUILD])

    def test_the_ksv_start_share_follows_both_optional_slots(self):
        stock = self.argv()
        self.assertEqual(self.argv(ksv_reference="ref.json"), [*stock[:31], "ref.json", *stock[32:]])
        self.assertEqual(self.argv(ksv_reference="ref.json", ksv_start=0.5)[34:], ["", "", "0.5"])
        both = self.argv(race=race_options.normalize(None, None, None, BUILD), virtual_wall_file="/walls/a.json",
                         ksv_reference="ref.json", ksv_start=0.25)
        self.assertEqual(both[34:], ["/walls/a.json", BUILD, "0.25"])
        built = self.argv(race=race_options.normalize(None, None, None, BUILD), ksv_reference="ref.json", ksv_start=1.0)
        self.assertEqual(built[34:], ["", BUILD, "1.0"])

    def test_a_run_is_never_resumed_on_another_build(self):
        saved = {"map": TRACK, "kart": X_KART, "rules": 5, "profile_digest": "d"}
        self.assertIsNone(train.resume_configuration_error(saved, {**saved, "kart_build": ""}))
        self.assertIsNone(train.resume_configuration_error({**saved, "kart_build": BUILD}, {**saved, "kart_build": BUILD}))
        self.assertIn("改装", train.resume_configuration_error(saved, {**saved, "kart_build": BUILD}))

    def test_the_packed_trainer_ships_the_build_module(self):
        self.assertIn("kart_build.py", newmap.farm.PACK_PYTHON)
        self.assertIn("kart-build.ts", train.SOURCES)


class NewmapWithBuildTest(unittest.TestCase):
    def setUp(self):
        self.submitted, self.asked = [], []

        def best_job(track, kart=0, data=None, repeat=None, race=None):
            self.asked.append((kart, race))
            return 100.0, "first"
        for target, name, value in [
            (newmap, "hub", lambda: {"workers": {}, "jobs": {"first": {"args": ["--map", TRACK, "--rules", "5"]}}}),
            (newmap, "find_map", lambda key, trainable=True: ROW),
            (newmap, "free_machine", lambda name, local, queue=False: ["--workers", "8", "--envs", "24"]),
            (newmap, "best_job", best_job),
            (newmap, "submit", lambda machine, base, args: self.submitted.append((base, args)) or base),
            (newmap.farm, "pack", lambda maps: None),
            (newmap.shutil, "copyfile", lambda source, target: None),
        ]:
            self.enterContext(patch.object(target, name, value))
        self.enterContext(patch("builtins.print"))
        self.race = race_options.normalize(None, None, None, BUILD)

    def test_a_built_kart_gets_its_own_job_name_and_argument(self):
        newmap.cmd_train("start", TRACK, "worker", 1.0, False, kart=X_KART, race=self.race)
        newmap.cmd_train("start", TRACK, "worker", 1.0, False, kart=X_KART)
        (base, args), (stock_base, stock_args) = self.submitted
        self.assertEqual(base, f"{TRACK}-s1-k{X_KART}-kb{BUILD}")
        self.assertEqual(args[args.index("--kart-build") + 1], BUILD)
        self.assertEqual(stock_base, f"{TRACK}-s1-k{X_KART}")
        self.assertNotIn("--kart-build", stock_args)
        self.assertEqual(newmap.race_of({"args": args}), self.race)
        self.assertEqual(newmap.replay_driver(X_KART, race=self.race), f"AI-k{X_KART}-kb{BUILD}")

    def test_step_two_continues_the_build_and_borrows_only_stock_lines(self):
        newmap.cmd_train("next", TRACK, "worker", 2.0, False, kart=X_KART, race=self.race)
        newmap.cmd_train("next", TRACK, "worker", 2.0, False, kart=X_KART, borrow_kart=X_KART, race=self.race)
        self.assertEqual(self.asked, [(X_KART, self.race), (X_KART, self.race[:3])])
        self.assertEqual(self.submitted[1][0], f"{TRACK}-s2-k{X_KART}-kb{BUILD}-b{X_KART}")

    def test_a_build_the_kart_cannot_have_is_refused_before_dispatch(self):
        with patch.object(kart_build, "ensure_catalog"), patch.object(newmap, "kart_row", return_value={}), \
                patch.object(kart_build, "kart_capability", side_effect=lambda client, kart, *_: ABLE.get(kart)):
            self.assertEqual(newmap.checked_build(X_KART, "e1080c933213"), "e1080c133293")
            self.assertEqual(newmap.checked_build(X_KART, ""), "")
            for kart, code in [(X_KART, BUILD), (CLASSIC_KART, "e1080"), (0, "c132393"), (X_KART, "nonsense")]:
                with self.subTest(kart=kart, code=code), self.assertRaises(ValueError):
                    newmap.checked_build(kart, code)


class PanelWithBuildTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(panel.farm, "LOCAL_ONLY", False))
        self.jobs = {}
        for name, value in [
            ("tracks", [ROW]),
            ("hub_data", {"jobs": self.jobs, "workers": {"worker": {}}}),
            ("karts", [{"id": 0, "name": "练习车"}, {"id": X_KART, "name": "某车 X", "build": ABLE[X_KART]},
                       {"id": CLASSIC_KART, "name": "某车 SR", "build": ABLE[CLASSIC_KART]}]),
        ]:
            self.enterContext(patch.object(panel, name, return_value=value))
        self.enterContext(patch.object(kart_build, "ensure_catalog"))
        self.enterContext(patch.object(newmap, "kart_row", return_value={}))
        self.enterContext(patch.object(kart_build, "kart_capability", side_effect=lambda client, kart, *_: ABLE.get(kart)))

    def test_the_page_build_reaches_the_dispatch(self):
        body = {"action": "start", "track": TRACK, "machine": "worker", "kart": X_KART, "hours": 1, "seed": 7}
        with patch.object(panel, "run") as run:
            panel.act({**body, "build": "e1080c933213"})
            run.assert_called_once_with("start", TRACK, "worker", "1", "--kart-build", "e1080c133293",
                                        "--kart", str(X_KART), "--seed", "7")
            run.reset_mock()
            panel.act(body)
            run.assert_called_once_with("start", TRACK, "worker", "1", "--kart", str(X_KART), "--seed", "7")
            run.reset_mock()
            for refused in ({**body, "build": BUILD}, {**body, "kart": 0, "build": "c132393"},
                            {**body, "kart": CLASSIC_KART, "build": "e1080"}):
                result = panel.act(refused)
                self.assertFalse(result["ok"])
            run.assert_not_called()

    def test_requests_and_rows_agree_on_the_race(self):
        race = panel.request_race({"kart": X_KART, "build": "e1080"})
        self.assertEqual(race, ("个人", "国服", "标准", "e1080"))
        self.assertEqual(panel.query_race({"mode": "组队", "speedTier": "S3", "build": "e1080"}), ("组队", "国服", "S3", "e1080"))
        self.assertEqual(panel.query_race({"build": "nonsense"}), race_options.DEFAULT)
        self.assertEqual(panel.row_race({"mode": "个人", "speedVersion": "国服", "speedTier": "标准", "build": "e1080"}), race)
        self.assertEqual(panel.row_race({}), race_options.DEFAULT)

    def test_job_rows_name_the_build_and_borrowing_offers_the_stock_kart(self):
        def job(*args):
            return {"worker": "worker", "status": "done", "args": ["--map", TRACK, "--rules", "5", *args]}
        self.jobs.update({
            "kb-stock": job("--kart", str(X_KART)),
            "kb-built": job("--kart", str(X_KART), "--kart-build", "e1080"),
            "kb-other": job("--kart", str(CLASSIC_KART)),
        })
        runs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(panel.farm, "RUNS", runs))
        for name in self.jobs:  # every job finished one timed race and saved its best model
            (runs / name).mkdir()
            (runs / name / "log.txt").write_text("RACE round=20 hours=0.5 finished 90.00 s\n", "utf-8")
            (runs / name / "best.pt").touch()
        rows = {row["name"]: row for row in panel.jobs({"jobs": self.jobs, "workers": {}})}
        stock, built = rows["kb-stock"], rows["kb-built"]
        self.assertEqual((stock["build"], stock["buildLabel"], stock["best"]), ("", "", 90.0))
        self.assertEqual((built["build"], built["buildLabel"]), ("e1080", "引擎 1080"))
        self.assertIn("改装 引擎 1080", built["extras"])
        self.assertEqual(built["speed"], stock["speed"], "the speed label stays the three race settings")
        self.assertEqual(panel.row_race(built), ("个人", "国服", "标准", "e1080"))
        with patch.object(panel, "jobs", return_value=list(rows.values())):
            built = race_options.normalize(None, None, None, "e1080")
            self.assertEqual([entry["id"] for entry in panel.borrowable(TRACK, X_KART, race=built)], [X_KART, CLASSIC_KART])
            self.assertTrue(panel.borrowable(TRACK, X_KART, race=built)[0]["name"].endswith("（本车原装）"))
            self.assertEqual([entry["id"] for entry in panel.borrowable(TRACK, X_KART)], [CLASSIC_KART])


if __name__ == "__main__":
    unittest.main()
