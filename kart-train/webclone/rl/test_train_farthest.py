import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import train


class FarthestCheckpointTest(unittest.TestCase):
    def test_only_a_longer_run_updates_the_farthest_snapshot(self):
        state, saved = {}, []
        self.assertTrue(train.record_farthest(state, 120.0, lambda: saved.append(120.0)))
        self.assertFalse(train.record_farthest(state, 120.0, lambda: saved.append(120.0)))
        self.assertFalse(train.record_farthest(state, 80.0, lambda: saved.append(80.0)))
        self.assertEqual(saved, [120.0])
        self.assertEqual(state["farthest_m"], 120.0)

    def test_zero_progress_does_not_replace_a_missing_snapshot(self):
        state, saved = {}, []
        self.assertFalse(train.record_farthest(state, 0.0, lambda: saved.append(0.0)))
        self.assertEqual(saved, [])


class LoadStatusWriteTest(unittest.TestCase):
    def test_busy_target_is_retried(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "load-status.json"
            target.write_text('{"old": true}', encoding="utf-8")
            replace = Path.replace
            calls = 0

            def busy_twice(path, destination):
                nonlocal calls
                calls += 1
                if calls <= 2:
                    raise PermissionError(13, "sharing violation")
                return replace(path, destination)

            with patch.object(Path, "replace", busy_twice):
                self.assertTrue(train.write_json_best_effort(target, {"new": True}))
            self.assertEqual(json.loads(target.read_text("utf-8")), {"new": True})
            self.assertEqual(list(Path(folder).glob("*.tmp")), [])

    def test_persistent_failure_is_not_fatal(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "load-status.json"
            target.write_text('{"old": true}', encoding="utf-8")
            with patch.object(Path, "replace", side_effect=PermissionError(13, "busy")):
                self.assertFalse(train.write_json_best_effort(target, {"new": True}))
            self.assertEqual(json.loads(target.read_text("utf-8")), {"old": True})
            self.assertEqual(list(Path(folder).glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
