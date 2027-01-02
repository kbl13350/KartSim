"""Tests for the C++ engine choice (rl/native_engine.py): the panel setting, the scene cache key, the fall-back
to the JS engine, and, where this computer has the program, Node and the track, that both engines agree."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import native_engine

HERE = Path(__file__).resolve().parent
CLIENT = HERE.parent / "KartSim-src" / "client"
# The argument list train.py's Worker builds for env-server (bench/env-server.ts), by position.
ARGV = ["village_R01-track.1s", "practiceV1-param.xml", "12", "101", "train", "2", "1000", "0.25", "2", "100.0", "0", "10.0",
        "-1", "1587", "0.0", "-1", "-1", "0", "10.0", "1", "0", "50.0", "10.0", "0", "0.0", "0.0", "0.0", "0", "0", "7", "国服",
        "", "0.0", "0.0"]


class EngineSettingTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        patcher = mock.patch.object(native_engine, "SETTING", self.folder / "local" / "engine.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_engine_is_js_until_the_user_chooses_native(self):
        self.assertEqual(native_engine.setting(), "js")
        self.assertEqual(native_engine.with_engine(["--map", "village_R01"]), ["--map", "village_R01"])

    def test_the_choice_is_kept_and_rides_along_with_every_training(self):
        native_engine.save_setting("native")
        self.assertEqual(native_engine.setting(), "native")
        self.assertEqual(native_engine.with_engine(["--map", "village_R01"]), ["--map", "village_R01", "--engine", "native"])
        native_engine.save_setting("js")
        self.assertEqual(native_engine.with_engine(["--map", "village_R01"]), ["--map", "village_R01"])

    def test_a_training_that_names_its_engine_keeps_it(self):
        native_engine.save_setting("native")
        args = ["--map", "village_R01", "--engine", "js"]
        self.assertEqual(native_engine.with_engine(args), args)

    def test_an_unknown_engine_is_refused_and_a_damaged_file_reads_as_js(self):
        with self.assertRaises(ValueError):
            native_engine.save_setting("rust")
        native_engine.SETTING.parent.mkdir(parents=True)
        native_engine.SETTING.write_text("{not json", "utf-8")
        self.assertEqual(native_engine.setting(), "js")

    def test_status_says_what_the_panel_shows(self):
        status = native_engine.status()
        self.assertEqual(status["engine"], "js")
        self.assertEqual(status["engines"], ["js", "native"])
        self.assertIsInstance(status["available"], bool)
        self.assertTrue(status["detail"])


class SceneKeyTest(unittest.TestCase):
    def setUp(self):
        self.client = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.client, True)
        for name, text in (("village_R01-track.1s", "track"), ("kart-profiles.json", "{}"), ("native-dump.mjs", "dump"),
                           ("kart-native-env", "program")):
            (self.client / name).write_text(text, "utf-8")

    def key(self, argv):
        return native_engine.scene_key(self.client, argv, self.client / "kart-native-env", self.client / "native-dump.mjs")

    def changed(self, index, value):
        argv = list(ARGV)
        argv[index] = value
        return argv

    def test_races_seed_and_rewards_share_one_scene(self):
        base = self.key(ARGV)
        for index, value in ((2, "48"), (3, "7"), (5, "4"), (6, "500"), (7, "1"), (9, "0"), (11, "0.4"), (18, "0"), (21, "0")):
            self.assertEqual(self.key(self.changed(index, value)), base, f"argument {index}")
        self.assertEqual(self.key([*ARGV, "", "", "0.5", "0.6"]), base, "KSV and weak-section start shares")

    def test_track_kart_speed_laps_and_mode_each_make_their_own_scene(self):
        base = self.key(ARGV)
        for index, value in ((8, "3"), (13, "0"), (27, "1"), (28, "1"), (29, "4"), (30, "韩服复古")):
            self.assertNotEqual(self.key(self.changed(index, value)), base, f"argument {index}")
        self.assertNotEqual(self.key(self.changed(4, "eval")), base)
        self.assertNotEqual(self.key([*ARGV, "", "e1080"]), base, "kart build")
        self.assertNotEqual(self.key([*ARGV, "", "", "", "", "", "1"]), base, "legacy surface probes")

    def test_a_changed_track_file_program_or_dumper_makes_a_new_scene(self):
        base = self.key(ARGV)
        for name in ("village_R01-track.1s", "native-dump.mjs", "kart-native-env", "kart-profiles.json"):
            original = (self.client / name).read_text("utf-8")
            (self.client / name).write_text(original + " changed", "utf-8")
            self.assertNotEqual(self.key(ARGV), base, name)
            (self.client / name).write_text(original, "utf-8")


class FallBackTest(unittest.TestCase):
    def setUp(self):
        native_engine._told.clear()

    def test_a_ghost_recording_race_uses_the_js_engine_without_looking_for_the_program(self):
        argv = list(ARGV)
        argv[4] = "eval"
        with mock.patch.object(native_engine, "binary", side_effect=AssertionError("must not be asked")):
            self.assertIsNone(native_engine.command(CLIENT, argv, {"KART_KSV": "/tmp/ghost.ksv"}))

    def test_no_program_means_the_js_engine_and_one_warning(self):
        with mock.patch.object(native_engine, "binary", return_value=None), \
                mock.patch.object(native_engine, "changed_sources", return_value=[]), \
                mock.patch("builtins.print") as printed:
            self.assertIsNone(native_engine.command(CLIENT, ARGV, {}))
            self.assertIsNone(native_engine.command(CLIENT, ARGV, {}))
        self.assertEqual(printed.call_count, 1)
        self.assertIn("改用 JS 引擎", printed.call_args[0][0])

    def test_a_changed_js_source_keeps_the_training_in_the_js_engine(self):
        # The C++ engine is a hand port: when a ported JS file changed, nothing may be trained on the old port.
        with mock.patch.object(native_engine, "changed_sources", return_value=["src/driving/steering-tires.ts"]), \
                mock.patch.object(native_engine, "binary", side_effect=AssertionError("must not be asked")), \
                mock.patch("builtins.print") as printed:
            self.assertIsNone(native_engine.command(CLIENT, ARGV, {}))
            status = native_engine.status(CLIENT)
        self.assertIn("steering-tires.ts", printed.call_args[0][0])
        self.assertIn("改用 JS 引擎", printed.call_args[0][0])
        self.assertFalse(status["available"])
        self.assertIn("steering-tires.ts", status["detail"])

    def test_a_pack_made_while_the_port_is_behind_carries_no_native_engine(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / native_engine.BINARY).write_text("old", "utf-8")
        with mock.patch.object(native_engine, "changed_sources", return_value=["kartrl.ts"]), \
                mock.patch.object(native_engine, "binary", side_effect=AssertionError("must not be asked")):
            self.assertEqual(native_engine.pack(CLIENT, folder), [])
        self.assertFalse((folder / native_engine.BINARY).exists())

    @unittest.skipUnless(native_engine.source_dir() and (CLIENT / "src" / "driving").is_dir(), "needs kart-native and the client build copy")
    def test_the_recorded_sources_are_the_ones_the_port_names(self):
        record = json.loads((native_engine.source_dir() / "ported-sources.json").read_text("utf-8"))["files"]
        self.assertIn("src/driving/steering-tires.ts", record)
        self.assertIn("kartrl.ts", record)
        self.assertTrue(all(len(digest) == 64 for digest in record.values()))
        self.assertIsInstance(native_engine.changed_sources(CLIENT), list)

    def test_a_pack_never_keeps_half_an_engine(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / native_engine.BINARY).write_text("old", "utf-8")
        (folder / native_engine.DUMPER).write_text("old", "utf-8")
        with mock.patch.object(native_engine, "binary", return_value=None), \
                mock.patch.object(native_engine, "changed_sources", return_value=[]):
            self.assertEqual(native_engine.pack(CLIENT, folder), [])
        self.assertFalse((folder / native_engine.BINARY).exists())
        self.assertFalse((folder / native_engine.DUMPER).exists())

    def test_the_trainer_and_the_pack_know_the_module(self):
        sys.path.insert(0, str(HERE.parent / "farm"))
        import farm
        self.assertIn("native_engine.py", farm.PACK_PYTHON)
        self.assertIn('"--engine"', (HERE / "train.py").read_text("utf-8"))


def parity_ready():
    program, source = native_engine.binary(), native_engine.source_dir()
    # While a ported JS source is ahead of the C++ engine the two are expected to differ, and trainings use JS.
    return bool(program and source and not native_engine.changed_sources(CLIENT)
                and shutil.which("node") and (CLIENT / "village_R01-track.1s").is_file()
                and (CLIENT / "kartenv.ts").is_file()
                and (CLIENT / "kart-profiles.json").is_file() and (CLIENT / "esbuild-bench.mjs").is_file())


@unittest.skipUnless(parity_ready(), "needs the built native engine in step with the JS sources, Node and the village_R01 track")
class EnginesAgreeTest(unittest.TestCase):
    def test_both_engines_compute_the_same_races_bit_for_bit(self):
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work, True)
        result = subprocess.run([sys.executable, str(native_engine.source_dir() / "tests" / "run-parity.py"), "--client", str(CLIENT),
                                 "--work", str(work), "--maps", "village_R01", "--decisions", "600", "--races", "2",
                                 "--flying", "--style", "forward"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("IDENTICAL", result.stdout)
        self.assertIn("identical=1 different=0", result.stdout)

    @unittest.skipUnless((CLIENT / "world_R06-track.1s").is_file(), "needs the world_R06 track, which has a moving obstacle")
    def test_a_track_with_a_moving_obstacle_is_the_same_in_both_engines(self):
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work, True)
        result = subprocess.run([sys.executable, str(native_engine.source_dir() / "tests" / "run-parity.py"), "--client", str(CLIENT),
                                 "--work", str(work), "--maps", "world_R06", "--decisions", "600", "--races", "2",
                                 "--flying", "--style", "forward", "--coverage"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Not skipped as "needs the JS engine", and the obstacle's triangles were animated and compared.
        self.assertIn("identical=1 different=0 skipped=0", result.stdout)
        self.assertIn("moving obstacles: animated triangles", result.stdout)


if __name__ == "__main__":
    unittest.main()
