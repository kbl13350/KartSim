import json
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import diagnostics


class DiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.folder / "state"
        self.runs = self.state / "runs"
        self.logs = self.folder / "logs"
        self.logs.mkdir()
        self.runs.mkdir(parents=True)
        self.hub = {
            "workers": {"pc": {"key": "HASHED-KEY", "approved": True, "seen": 1,
                                 "info": {"token": "worker-token"},
                                 "load_balance": {"phase": "steady", "workers": 4, "reason": "ok"}}},
            "jobs": {"now": {"worker": "pc", "status": "running", "args": ["--secret", "job-secret"]}},
        }
        (self.state / "hub.json").write_text(json.dumps(self.hub), encoding="utf-8")
        (self.logs / "panel.log").write_text("worker-token\n" + "line\n" * 4, encoding="utf-8")
        run = self.runs / "now"
        run.mkdir()
        (run / "log.txt").write_text("job-secret\n", encoding="utf-8")
        (run / "config.json").write_text(json.dumps({"token": "config-token", "ok": 1}), encoding="utf-8")
        (run / "progress.csv").write_text("round,fps\n1,2\n", encoding="utf-8")
        self.patches = [
            patch.object(diagnostics, "ROOT", self.folder),
            patch.object(diagnostics, "FARM_DIR", self.folder),
            patch.object(diagnostics, "_hub_path", return_value=self.state / "hub.json"),
            patch.object(diagnostics, "_torch_info", return_value=("2.test", "cpu", "未知")),
            patch.object(diagnostics, "_gpu", return_value="未知"),
            patch.object(diagnostics, "_command", return_value="[好] test"),
            patch.object(diagnostics, "_port", return_value=False),
        ]
        for item in self.patches:
            item.start()
        self.addCleanup(lambda: [item.stop() for item in reversed(self.patches)])
        self.farm_patch = patch.object(diagnostics.farm, "STATE", self.state)
        self.runs_patch = patch.object(diagnostics.farm, "RUNS", self.runs)
        self.farm_patch.start(); self.runs_patch.start()
        self.addCleanup(self.farm_patch.stop); self.addCleanup(self.runs_patch.stop)

    def test_redacts_credentials_from_hub_logs_and_configs(self):
        entries = diagnostics.collect_entries()
        blob = "\n".join(content if isinstance(content, str) else content.decode() for _, content, _ in entries)
        for value in ("HASHED-KEY", "worker-token", "job-secret", "config-token"):
            self.assertNotIn(value, blob)
        self.assertIn("***", blob)

    def test_missing_source_still_creates_archive(self):
        (self.logs / "panel.log").unlink()
        data, name = diagnostics.create_archive()
        self.assertTrue(name.startswith("kart-diagnostics-"))
        with zipfile.ZipFile(__import__("io").BytesIO(data)) as archive:
            self.assertIn("summary.txt", archive.namelist())
            self.assertIn("hub.json", archive.namelist())

    def test_large_logs_are_truncated_to_size_limit(self):
        (self.logs / "panel.log").write_text("x" * (diagnostics.MAX_ZIP_BYTES * 2), encoding="utf-8")
        with patch.object(diagnostics, "MAX_ZIP_BYTES", 32 * 1024):
            data, _ = diagnostics.create_archive()
        self.assertLessEqual(len(data), 32 * 1024)

    def test_worker_archive_redacts_credentials_and_user_paths(self):
        worker = self.folder / "worker"
        run = worker / "pack" / "runs" / "active"
        run.mkdir(parents=True)
        (worker / "key.txt").write_text("worker-key-123", encoding="utf-8")
        (worker / "worker_dashboard_state.json").write_text(json.dumps({
            "port": 8792, "active": ["active"], "token": "state-token-123",
            "path": r"C:\\Users\\runner\\project",
        }), encoding="utf-8")
        (worker / "python-runtime.json").write_text(json.dumps({
            "python": "3.11", "password": "runtime-password-123", "device": "cpu",
        }), encoding="utf-8")
        (worker / "python-setup.log").write_text(
            "worker-key-123 state-token-123 runtime-password-123 C:\\Users\\runner\\file\n", encoding="utf-8")
        (run / "log.txt").write_text("state-token-123 runtime-password-123\n", encoding="utf-8")
        (run / "config.json").write_text(json.dumps({
            "authorization": "config-auth-123", "password": "config-password-123", "seed": 5,
        }), encoding="utf-8")
        (run / "progress.csv").write_text("round,fps\n1,2\n", encoding="utf-8")

        data, name = diagnostics.create_worker_archive(worker)
        self.assertRegex(name, r"^kart-diagnostics-[A-Za-z0-9_.-]+-\d{8}-\d{4}\.zip$")
        with zipfile.ZipFile(__import__("io").BytesIO(data)) as archive:
            self.assertEqual(archive.namelist()[0], "summary.txt")
            contents = "\n".join(archive.read(item).decode("utf-8") for item in archive.namelist())
            for value in ("worker-key-123", "state-token-123", "runtime-password-123",
                          "config-auth-123", "config-password-123", r"C:\Users\runner"):
                self.assertNotIn(value, contents)
            self.assertIn("***", contents)
            self.assertIn(r"C:\Users\<user>", contents)
            self.assertIn("tasks/active/config.json", archive.namelist())

    def test_filename_format(self):
        name = diagnostics.filename(datetime(2026, 11, 27, 3, 4))
        self.assertRegex(name, r"^kart-diagnostics-[A-Za-z0-9_.-]+-20261127-0304\.zip$")

    def test_version_placeholder_means_working_copy(self):
        self.assertEqual(diagnostics.project_version("$Format:%h %cs$\n", "abc1234"), "开发版（git abc1234）")
        self.assertEqual(diagnostics.project_version("244fa54 2026-11-27\n", "未知"), "244fa54 2026-11-27")
        self.assertEqual(diagnostics.project_version("", "abc1234"), "未知")

    def test_balance_text_shows_calibration_when_idle(self):
        idle = {"table": {"fingerprint": "fp", "best": {"1x16": 12, "2x16": 6}, "scores": {}}, "generation": 4}
        self.assertEqual(diagnostics.balance_text(idle), "负载 已标定：1 个任务 → 12 档、2 个任务 → 6 档")
        self.assertEqual(diagnostics.balance_text(None), "负载 尚未标定")
        self.assertEqual(diagnostics.balance_text({"table": {"best": {}}}), "负载 尚未标定")
        running = dict(idle, phase="steady", workers=12, reason="使用已标定配置")
        self.assertEqual(diagnostics.balance_text(running),
                         "负载 当前 phase=steady workers=12 reason=使用已标定配置；已标定：1 个任务 → 12 档、2 个任务 → 6 档")


if __name__ == "__main__":
    unittest.main()
