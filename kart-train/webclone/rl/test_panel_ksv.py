"""KSV conversion input and safe player-folder installation checks."""
import json
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import panel


class KsvPanelTest(unittest.TestCase):
    def test_rejects_non_trajectory_json(self):
        with self.assertRaisesRegex(ValueError, "AI 指法或自己跑过"):
            panel.ksv_convert(b'{"format":"other"}')

    def test_accepts_manual_local_replay_source_format(self):
        payload = json.dumps({
            "format": "kart-ai-live-trajectory-v1",
            "source": "converted-key-edges",
            "race": {"trackId": "village_R01", "kart": {"itemId": 1587}},
        }).encode()
        with tempfile.TemporaryDirectory() as folder, patch.object(panel.newmap, "player_folder", return_value=Path(folder)):
            with self.assertRaisesRegex(FileNotFoundError, "先在游戏里跑完一次"):
                panel.ksv_convert(payload)

    def test_reports_missing_game_record_before_conversion(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(FileNotFoundError, "先在游戏里跑完一次"):
                panel.ksv_host("village_R01", folder)

    def test_uses_only_client_recognized_track_number_name(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            expected = root / "village_R01_7.ksv"
            expected.write_bytes(b"host")
            (root / "village_R01_custom.ksv").write_bytes(b"ignored")
            self.assertEqual(panel.ksv_host("village_R01", root), expected)

    def test_reads_kart_from_ksv_info_equipment_json(self):
        output = 'RESULT track=village_R01 time=92.304 s\nequipment {"character":1,"kart":1587,"plate":0}\n'
        self.assertEqual(panel.ksv_equipment_kart(output), 1587)
        self.assertIsNone(panel.ksv_equipment_kart("RESULT track=village_R01 time=92.304 s\n"))

    def test_automatically_selects_host_with_matching_kart(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("village_R01_1.ksv", "village_R01_7.ksv"):
                (root / name).write_bytes(b"host")
            outputs = [subprocess.CompletedProcess([], 0, 'equipment {"kart":1}\n'),
                       subprocess.CompletedProcess([], 0, 'equipment {"kart":1587}\n')]
            with patch.object(panel, "ksv_node", return_value="node"), patch.object(panel.subprocess, "run", side_effect=outputs):
                self.assertEqual(panel.ksv_host("village_R01", root, 1587).name, "village_R01_7.ksv")

    def test_install_keeps_original_and_preserves_existing_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / "village_R01_7.ksv"
            target.write_bytes(b"original")
            panel.install_ksv(b"new-record", target)
            self.assertEqual(target.read_bytes(), b"new-record")
            backup = root / "village_R01_7.ksv.backup"
            self.assertEqual(backup.read_bytes(), b"original")
            target.write_bytes(b"second-original")
            panel.install_ksv(b"second-record", target)
            self.assertEqual(backup.read_bytes(), b"original")
            dated = list(root.glob("village_R01_7.ksv.backup-*"))
            self.assertEqual(len(dated), 1)
            self.assertEqual(dated[0].read_bytes(), b"second-original")


class KsvPanelMarkupTest(unittest.TestCase):
    def test_transfer_panel_offers_download_and_install(self):
        page = "\n".join(path.read_text("utf-8")
                         for path in (panel.PAGE, panel.PAGE_CORE, panel.PAGE_API,
                                      panel.PAGE_APPEARANCE, panel.PAGE_UPDATES, panel.PAGE_NOTES,
                                      panel.PAGE_CATALOG, panel.PAGE_TASK_SETUP,
                                      panel.PAGE_REPLAYS, panel.PAGE_JS))
        self.assertIn("转换并下载 KSV", page)
        self.assertIn("转换并安装到玩家资料", page)
        self.assertIn('"/api/ksv-convert"', page)
        self.assertIn("训练最佳模型转 KSV", page)
        self.assertIn("KSV 录像工具", page)
        self.assertIn('data-act="export-model"', page)
        self.assertIn('id="importModelButton"', page)


class BestKsvTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.task = {"id": "test-best"}
        self.host = self.root / "village_R01_7.ksv"
        self.host.write_bytes(b"official")
        self.source = (b"best-model", "best.pt", {"args": ["--repeat", "3"]}, "village_R01", 1587, self.host)
        self.enterContext(patch.object(panel.newmap, "GHOSTS", self.root))
        self.enterContext(patch.dict(panel.KSV_RESULTS, clear=True))
        self.enterContext(patch.object(panel, "ksv_node", return_value="node"))

    def test_reuses_only_same_tasks_identical_best_snapshot(self):
        drive = self.root / "village_R01_AI-k1587_92320.ksv"
        drive.write_bytes(b"drive")
        drive.with_suffix(".rules.json").write_text(json.dumps({"source": "chosen", "rules": panel.newmap.RULES}))
        (self.root / "chosen-92.320s.pt").write_bytes(b"best-model")
        self.enterContext(patch.object(panel.newmap, "replays", return_value=[(drive, "village_R01", 92320)]))
        graft = self.enterContext(patch.object(panel, "ksv_graft", return_value=(b"converted", self.host.name, "92.320 秒")))
        run = self.enterContext(patch.object(panel.subprocess, "run"))
        result = panel.best_ksv_export(self.task, "chosen", self.source)
        self.assertTrue(result["ok"])
        run.assert_not_called()
        self.assertEqual(graft.call_args.args[0], drive)
        self.assertEqual(panel.KSV_RESULTS["test-best"], (b"converted", self.host.name))
        self.assertIn("download", self.task)

    def test_runs_selected_checkpoint_in_scratch_and_rejects_unfinished_race(self):
        self.enterContext(patch.object(panel.newmap, "replays", return_value=[]))
        commands = []

        def race(command, **kwargs):
            commands.append(command)
            snapshot = Path(command[command.index("--init") + 1])
            self.assertEqual(snapshot.read_bytes(), b"best-model")
            self.assertNotIn(str(panel.farm.RUNS), str(snapshot))
            self.assertEqual(command[command.index("--kart") + 1], "1587")
            self.assertEqual(command[command.index("--repeat") + 1], "3")
            Path(command[command.index("--ksv") + 1]).write_bytes(b"partial")
            return subprocess.CompletedProcess(command, 0, "deterministic: outcome=fell", "")

        self.enterContext(patch.object(panel.subprocess, "run", side_effect=race))
        with self.assertRaisesRegex(RuntimeError, "未能完整生成录像"):
            panel.best_ksv_export(self.task, "chosen", self.source)
        self.assertEqual(len(commands), 1)
        self.assertNotIn("test-best", panel.KSV_RESULTS)
        self.assertFalse(panel.KSV_LOCK.locked())

    def test_duplicate_conversion_does_not_start_another_race(self):
        with panel.KSV_LOCK:
            result = panel.best_ksv_export(self.task, "chosen", self.source)
        self.assertFalse(result["ok"])

    def test_successful_race_publishes_verified_file(self):
        self.enterContext(patch.object(panel.newmap, "replays", return_value=[]))

        def race(command, **kwargs):
            Path(command[command.index("--ksv") + 1]).write_bytes(b"finished-drive")
            return subprocess.CompletedProcess(command, 0, "deterministic: outcome=finished time=92.32 s", "")

        self.enterContext(patch.object(panel.subprocess, "run", side_effect=race))
        self.enterContext(patch.object(panel, "ksv_graft", return_value=(b"verified", self.host.name, "92.320 秒")))
        self.assertTrue(panel.best_ksv_export(self.task, "chosen", self.source)["ok"])
        self.assertEqual(panel.KSV_RESULTS["test-best"][0], b"verified")


class KsvHttpTest(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), panel.Handler)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.enterContext(patch.object(panel, "OWN_ORIGINS", {self.base}))
        self.enterContext(patch.dict(panel.KSV_RESULTS, {"ready": (b"verified-ksv", "pirate_R01_7.ksv")}, clear=True))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_best_result_download_and_expired_result(self):
        with urllib.request.urlopen(self.base + "/api/ksv-best-download?id=ready", timeout=3) as response:
            self.assertEqual(response.read(), b"verified-ksv")
            self.assertEqual(response.headers["Content-Disposition"], 'attachment; filename="pirate_R01_7.ksv"')
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(self.base + "/api/ksv-best-download?id=../outside", timeout=3)
        self.assertEqual(caught.exception.code, 404)

    def test_json_and_best_generation_share_busy_guard(self):
        request = urllib.request.Request(self.base + "/api/ksv-convert", data=b'{}',
                                         headers={"Content-Type": "application/json"})
        with panel.KSV_LOCK, self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=3)
        self.assertEqual(caught.exception.code, 409)

    def test_best_action_uses_named_task_and_background_worker(self):
        source = (b"best", "best.pt", {}, "pirate_R01", 1587, Path("host.ksv"))
        with patch.object(panel, "hub_data", return_value={"jobs": {}}), \
                patch.object(panel, "best_ksv_source", return_value=source) as select, \
                patch.object(panel, "background", return_value={"ok": True, "task": "pending"}) as background:
            result = panel.act({"action": "ksv-best", "job": "chosen"})
        self.assertTrue(result["ok"])
        select.assert_called_once_with("chosen")
        self.assertEqual(background.call_args.args[0], ("ksv-best", "chosen"))
        self.assertTrue(background.call_args.kwargs["exclusive"])


if __name__ == "__main__":
    unittest.main()
