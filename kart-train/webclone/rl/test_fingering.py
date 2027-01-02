import copy
import json
import tempfile
import unittest
from pathlib import Path

import fingering

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE.parent / "live" / "fingering-cases.json").read_text("utf-8"))["cases"]
# Inside the KartSim repository: the fixture the game's own AI 榜 tests use.
GAME_FIXTURE = HERE.parents[2] / "testdata" / "ai-runs" / "input.json"


def case(name):
    return copy.deepcopy(next(item["file"] for item in CASES if item["name"] == name))


class SharedCasesTest(unittest.TestCase):
    """The same cases webclone/live/test-live-trajectory.cjs runs through the page's parser and the game's."""

    def test_every_case_is_judged_as_the_shared_file_says(self):
        for item in CASES:
            with self.subTest(item["name"]):
                file = copy.deepcopy(item["file"])
                problems = fingering.standard_problems(file)
                self.assertEqual(not problems, item["standard"], problems)
                self.assertEqual(not fingering.ranking_problems(file), item["ranked"])
                self.assertEqual(file, item["file"], "checking never changes the file")
                report = fingering.describe(file)
                self.assertEqual((report["standard"], report["ranked"]), (item["standard"], item["ranked"]))
                # 双喷: whether the keys count on the kart arming its dual booster by itself (the AI 榜 turns that off).
                auto = item.get("autoDualBoost") is True
                self.assertEqual(fingering.dual_boost_auto(file), auto)
                self.assertEqual((report["dualBoostAuto"], any("自动双喷" in note for note in report["caveats"])), (auto, auto))

    def test_physics_version_is_part_of_the_core(self):
        data = case("core-only")
        self.assertEqual(fingering.physics_version(data), 1)
        for version in (1, 2):
            file = dict(data, physicsVersion=version)
            self.assertEqual(fingering.core(file)["physicsVersion"], version)
            self.assertEqual(fingering.describe(file)["physicsVersion"], version)
        for version in (None, 0, 3, 1.5, True, "2", []):
            file = dict(data, physicsVersion=version)
            self.assertRegex(" ".join(fingering.standard_problems(file)), "physicsVersion")
            with self.assertRaisesRegex(ValueError, "physicsVersion"):
                fingering.core(file)

    def test_standard_files_are_not_rewritten_and_slim_to_the_core(self):
        for item in CASES:
            if not item["standard"]:
                continue
            with self.subTest(item["name"]):
                file = copy.deepcopy(item["file"])
                self.assertIs(fingering.upgrade(file), file)
                if item.get("autoDualBoost"):
                    # The core cannot say it counts on the automatic dual booster: none until the taps are in the file.
                    with self.assertRaisesRegex(ValueError, "自动双喷"):
                        fingering.core(file)
                    file["race"]["dualBoostAuto"] = False  # as fingering_sim.dual_boost_taps leaves it
                core = fingering.core(file)
                self.assertEqual(list(core), ["format", "timing", "conversion", "race", "ticks"])
                self.assertEqual(fingering.standard_problems(core), [])
                self.assertEqual(not fingering.ranking_problems(core), item["ranked"])
                self.assertEqual([tick["edges"] for tick in core["ticks"]], [tick["edges"] for tick in file["ticks"]])
                self.assertLessEqual(len(fingering.encode(core)), len(fingering.encode(file)))

    def test_older_exports_upgrade_or_say_why_not(self):
        for item in CASES:
            if item["standard"]:
                continue
            with self.subTest(item["name"]):
                file = copy.deepcopy(item["file"])
                if not item.get("upgradable"):
                    with self.assertRaises(ValueError):
                        fingering.upgrade(file)
                    self.assertFalse(fingering.describe(file).get("upgradable"))
                    continue
                upgraded = fingering.upgrade(file)
                self.assertEqual(fingering.standard_problems(upgraded), [])
                self.assertEqual(fingering.ranking_problems(upgraded), [])
                self.assertEqual(file, item["file"], "the uploaded file itself is left as it was")
                self.assertTrue(fingering.describe(file)["upgradable"])


class UpgradeTest(unittest.TestCase):
    def test_key_events_come_from_the_held_keys_in_dispatch_order(self):
        file = case("legacy-held-keys")
        file["ticks"][1]["keys"].update({"up": False, "left": True, "drift": True, "boost": True})
        file["ticks"][2]["keys"].update({"up": False, "left": False, "drift": False, "boost": False})
        upgraded = fingering.upgrade(file)
        self.assertEqual([tick["edges"] for tick in upgraded["ticks"]], [
            [{"action": 2, "down": True}],
            [{"action": 2, "down": False}, {"action": 0, "down": True}, {"action": 4, "down": True}, {"action": 5, "down": True}],
            [{"action": 0, "down": False}, {"action": 4, "down": False}, {"action": 5, "down": False}]])
        self.assertEqual(upgraded["ticks"][1]["keys"], file["ticks"][1]["keys"], "the diagnostic extensions stay")
        self.assertEqual(upgraded["start"], file["start"])

    def test_the_race_goes_into_the_source_configuration(self):
        file = case("legacy-held-keys")
        file["race"].update({"speedVersion": "国服", "speed": 4, "mode": "组队", "booster": 1})
        self.assertEqual(fingering.upgrade(file)["conversion"]["sourceConfiguration"], {
            "track": "village_R01", "kart": 1587, "region": "国服", "speed": 4, "resourceVersion": "p3553",
            "personalNitro": False, "startSlot": 0})

    def test_a_virtual_training_map_becomes_its_base_track(self):
        upgraded = fingering.upgrade(case("legacy-virtual-map"))
        self.assertEqual(upgraded["race"]["trackId"], "village_R01")
        self.assertEqual(upgraded["race"]["trainingMap"], "village_R01-vw-test")
        self.assertEqual(upgraded["conversion"]["sourceConfiguration"]["track"], "village_R01")

    def test_a_file_without_events_or_complete_keys_cannot_be_upgraded(self):
        file = case("legacy-held-keys")
        del file["ticks"][1]["keys"]["drift"]
        with self.assertRaisesRegex(ValueError, "第 2 拍"):
            fingering.upgrade(file)
        with self.assertRaisesRegex(ValueError, "不是指法"):
            fingering.upgrade({"format": "kart-ai-actions-v1", "ticks": [{}]})

    def test_booleans_do_not_pass_as_numbers(self):
        for path, value in ((("timing", "tickMs"), True), (("race", "laps"), True), (("ticks", 0, "tick"), False)):
            file = case("core-only")
            node = file
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            self.assertTrue(fingering.standard_problems(file), path)
        file = case("core-only")
        file["ticks"][0]["edges"][0]["action"] = True
        self.assertTrue(fingering.standard_problems(file))


class TickLengthTest(unittest.TestCase):
    """帧长: a file is checked, slimmed and described in its own tick length, 16 or 8 ms."""

    def test_an_8_ms_file_is_a_standard_file_and_keeps_its_tick_length(self):
        file = case("tick-8-with-diagnostics")
        self.assertEqual(fingering.standard_problems(file), [])
        self.assertEqual(fingering.ranking_problems(file), [])
        self.assertEqual(fingering.tick_ms(file), 8)
        core = fingering.core(file)
        self.assertEqual(core["timing"], {"tickMs": 8})
        self.assertEqual([tick["timeMs"] for tick in core["ticks"]], [0, 8, 16])
        self.assertEqual(fingering.standard_problems(core), [])
        report = fingering.describe(file)
        self.assertEqual((report["tickMs"], report["ticks"], report["seconds"]), (8, 3, 0.024))
        sixteen = fingering.describe(case("dual-boost-taps-written"))
        self.assertEqual((sixteen["tickMs"], sixteen["seconds"]), (16, 0.048))
        self.assertEqual(fingering.core(case("dual-boost-taps-written"))["timing"], {"tickMs": 16})

    def test_ten_minutes_is_the_limit_at_either_tick_length(self):
        for tick, count, ok in ((16, 37_500, True), (16, 37_501, False), (8, 75_000, True), (8, 75_001, False)):
            file = case("core-only")
            file["timing"]["tickMs"] = tick
            file["ticks"] = [{"tick": index, "timeMs": index * tick, "edges": []} for index in range(count)]
            self.assertEqual(not fingering.standard_problems(file), ok, (tick, count))
        self.assertEqual((fingering.max_ticks(16), fingering.max_ticks(8)), (37_500, 75_000))

    def test_only_16_and_8_are_tick_lengths(self):
        for value in (4, 32, 0, 8.0, "8", None, True):
            file = case("core-only")
            file["timing"]["tickMs"] = value
            self.assertRegex("；".join(fingering.standard_problems(file)), "16 或 8", value)
            self.assertEqual(fingering.tick_ms(file), 16, value)

    def test_an_older_export_in_8_ms_ticks_is_upgraded_in_8_ms_ticks(self):
        file = case("legacy-held-keys")
        file["timing"]["tickMs"] = 8
        for tick in file["ticks"]:
            tick["timeMs"] = tick["tick"] * 8
        upgraded = fingering.upgrade(file)
        self.assertEqual(upgraded["timing"]["tickMs"], 8)
        self.assertEqual(fingering.standard_problems(upgraded), [])


class RankingTest(unittest.TestCase):
    def test_a_standard_file_over_eight_megabytes_needs_slimming(self):
        file = case("with-diagnostics")
        self.assertEqual(fingering.ranking_problems(file, fingering.MAX_BYTES), [])
        self.assertRegex("；".join(fingering.ranking_problems(file, fingering.MAX_BYTES + 1)), "8 MB")

    @unittest.skipUnless(GAME_FIXTURE.is_file(), "only inside the KartSim repository")
    def test_the_game_fixture_is_a_standard_file(self):
        file = json.loads(GAME_FIXTURE.read_text("utf-8"))
        self.assertEqual(fingering.standard_problems(file), [])
        self.assertEqual(fingering.ranking_problems(file, GAME_FIXTURE.stat().st_size), [])


class CaveatsTest(unittest.TestCase):
    def test_a_built_kart_and_air_walls_are_pointed_out(self):
        file = case("dual-boost-taps-written")
        self.assertEqual(fingering.describe(file)["caveats"], [])
        file["race"].update({"build": "e1080h1080w1080b1080c132393", "trainingMap": "village_R01-vw-inner"})
        report = fingering.describe(file)
        self.assertTrue(report["ranked"], "still a standard file the AI 榜 parses")
        self.assertRegex(report["caveats"][0], "改装.*e1080h1080w1080b1080c132393.*原厂车")
        self.assertRegex(report["caveats"][1], "空气墙.*village_R01-vw-inner")
        self.assertNotIn("build", fingering.core(file)["race"], "the core carries no extension")


class CommandLineTest(unittest.TestCase):
    def test_upgrade_and_core_write_beside_the_input_and_never_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "旧指法.json"
            source.write_text(json.dumps(case("legacy-held-keys"), ensure_ascii=False), "utf-8")
            self.assertEqual(fingering.main(["check", str(source)]), 1)
            self.assertEqual(fingering.main(["upgrade", str(source)]), 0)
            upgraded = Path(folder) / "旧指法-标准.json"
            self.assertEqual(fingering.standard_problems(json.loads(upgraded.read_text("utf-8"))), [])
            self.assertEqual(fingering.main(["check", str(upgraded)]), 0)
            with self.assertRaises(SystemExit):
                fingering.main(["upgrade", str(source)])
            # An export of the training environment counts on the automatic dual booster: no slimmed file of it.
            with self.assertRaisesRegex(SystemExit, "自动双喷"):
                fingering.main(["core", str(source), "--output", str(Path(folder) / "core.json")])
            tapped = Path(folder) / "补过按键.json"
            file = json.loads(upgraded.read_text("utf-8"))
            file["race"]["dualBoostAuto"] = False
            tapped.write_text(json.dumps(file, ensure_ascii=False), "utf-8")
            self.assertEqual(fingering.main(["core", str(tapped), "--output", str(Path(folder) / "core.json")]), 0)
            core = json.loads((Path(folder) / "core.json").read_text("utf-8"))
            self.assertEqual(list(core), ["format", "physicsVersion", "timing", "conversion", "race", "ticks"])
            self.assertNotIn("keys", core["ticks"][0])


if __name__ == "__main__":
    unittest.main()
