import tempfile
import unittest
from pathlib import Path
import subprocess
from unittest.mock import patch

import panel_updates


class PanelUpdatesTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(panel_updates, "SETTINGS", self.folder / "local" / "update.json"))
        panel_updates._current_cache = None
        panel_updates._git_cache = None
        with panel_updates._lock:
            panel_updates._state.update(status="idle", current="", latest="", newer=False)

    def test_version_date_comparison(self):
        self.assertTrue(panel_updates.is_newer("made from commit abcdef1 2026-11-26", "made from commit 1234567 2026-11-27"))
        self.assertFalse(panel_updates.is_newer("made from commit abcdef1 2026-11-27", "made from commit 1234567 2026-11-27"))
        self.assertFalse(panel_updates.is_newer("unknown", "not a version"))

    def test_no_configuration_disables_check(self):
        with patch.object(panel_updates, "current_version", return_value="开发版（git abc1234）"):
            status = panel_updates.status()
        self.assertEqual(status["status"], "disabled")
        self.assertEqual(status["settings"]["version_url"], "")

    def test_git_info_is_cached_for_status(self):
        panel_updates.save_settings({"version_url": "https://example.invalid/VERSION.txt"})
        result = subprocess.CompletedProcess([], 0, "abcdef1\x002026-11-27 12:00:00 +0800")
        with patch.object(panel_updates.subprocess, "run", return_value=result) as run:
            with patch.object(panel_updates, "_read_version", side_effect=OSError("offline")):
                panel_updates.status()
                panel_updates.status()
        self.assertEqual(run.call_count, 1)

    def test_update_guide_returns_only_update_section(self):
        guide_path = self.folder / "guide.md"
        guide_path.write_text("# 说明\n\n## 更新项目\n\n先备份。\n\n## 安装\n\n不要返回这里。\n", "utf-8")
        with patch.object(panel_updates, "GUIDE", guide_path):
            guide = panel_updates.update_guide()
        self.assertEqual(guide["title"], "更新项目")
        self.assertIn("先备份。", guide["content"])
        self.assertNotIn("不要返回这里。", guide["content"])

    def test_network_failure_is_silent_and_cached(self):
        panel_updates.save_settings({"version_url": "https://example.invalid/VERSION.txt"})
        with patch.object(panel_updates, "_read_version", side_effect=OSError("offline")):
            panel_updates._check("https://example.invalid/VERSION.txt", "current")
        self.assertEqual(panel_updates._state["status"], "failed")
        self.assertFalse(panel_updates._state["newer"])
        self.assertTrue(panel_updates._state["checked"])

    def test_new_version_sets_notice(self):
        panel_updates.save_settings({"version_url": "https://example.invalid/VERSION.txt"})
        latest = "made from commit 1234567 2026-11-27"
        with patch.object(panel_updates, "_read_version", return_value=latest):
            panel_updates._check("https://example.invalid/VERSION.txt", "made from commit abcdef1 2026-11-26")
        self.assertTrue(panel_updates._state["newer"])
        self.assertEqual(panel_updates._state["latest"], latest)

    def test_settings_reject_non_http_urls(self):
        with self.assertRaises(ValueError):
            panel_updates.save_settings({"version_url": "file:///VERSION.txt"})


if __name__ == "__main__":
    unittest.main()
