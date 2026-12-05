"""Regression checks for one computer, one queue and persistent machine defaults."""
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import farm
import worker
import worker_dashboard

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rl"))
import newmap
import panel


class JoinScriptTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(farm, "LOCAL_ONLY", False))

    def test_pack_ships_every_python_module_the_trainer_imports(self):
        source = (Path(farm.__file__).resolve().parent.parent / "rl" / "train.py").read_text("utf-8")
        imported = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imported.add(node.module.split(".")[0])
        third_party = set(sys.stdlib_module_names) | {"numpy", "torch"}
        missing = sorted(name for name in imported - third_party if f"{name}.py" not in farm.PACK_PYTHON)
        self.assertEqual(missing, [], "打包的 train.py 会缺模块，工人一领任务就退出")

    def test_failure_reason_prefers_the_traceback_exception(self):
        log = """EVAL round=20 starting
Traceback (most recent call last):
  File "train.py", line 1124, in main
    det = race(policy, eval_env, device, True, args.repeat, out / "STOP")
TypeError: 'tuple' object is not callable
RESULT shortcutEntries=none
RESULT shortcutEntries=none
"""
        self.assertEqual(worker.failure_reason(log), "TypeError: 'tuple' object is not callable")

    def test_failure_reason_skips_a_shortcut_result_without_a_traceback(self):
        self.assertEqual(worker.failure_reason("starting\nRESULT shortcutEntries=none\n"),
                         "starting")

    def test_windows_join_response_is_utf8_without_bom_for_inline_execution(self):
        class Request:
            path = "/join?n=3&workers=4&threads=2"
            headers = {"Host": "192.168.1.20:8765"}
            hub = None

            def reply(self, code, payload, kind="application/json"):
                self.result = (code, payload, kind)

        request = Request()
        farm.Handler.do_GET(request)
        code, payload, kind = request.result
        self.assertEqual(code, 200)
        self.assertEqual(kind, "text/plain; charset=utf-8")
        self.assertTrue(payload.startswith(b"$dir = "))
        script = payload.decode("utf-8")
        self.assertNotIn("\ufeff", script)
        self.assertIn("加入训练电脑失败", script)
        self.assertNotRegex(script, r"(?im)^\s*exit(?:\s|$)")
        self.assertEqual(script, farm.join_script("/join", "192.168.1.20:8765",
                                                {"n": ["3"], "workers": ["4"], "threads": ["2"]}))

    def test_windows_join_script_bootstraps_missing_tools_and_reuses_marker(self):
        script = farm.join_script("/join", "192.168.1.20:8765", {})
        self.assertIn("/bootstrap.ps1", script)
        self.assertIn("Join-Path $cache 'setup-ok'", script)
        self.assertIn("自动安装 Python 或 Node.js 失败", script)
        self.assertIn("$python (Join-Path $dir 'worker.py')", script)
        self.assertNotIn("Install Python 3.11", script)

    def test_join_script_keeps_worker_options_and_shell_variant(self):
        windows = farm.join_script("/join", "hub:8765", {"workers": ["4"], "threads": ["2"], "n": ["3"]})
        self.assertIn("$env:KART_FARM_WORKERS = '4'", windows)
        self.assertIn("$env:KART_FARM_TORCH_THREADS = '2'", windows)
        self.assertIn("kart-farm-3", windows)
        unix = farm.join_script("/join.sh", "hub:8765", {})
        self.assertIn("python3 not found", unix)
        self.assertNotIn("/bootstrap.ps1", unix)

    @unittest.skipUnless(sys.platform == "win32", "Windows PowerShell join flow")
    def test_windows_join_reuses_bootstrap_node_path_and_cached_tools(self):
        root = Path(farm.__file__).resolve().parents[2]
        node = root / ".tools" / "node" / "node.exe"
        if not node.is_file():
            node = Path(shutil.which("node") or "missing-node")
        shells = [found for name in ("powershell.exe", "pwsh.exe") if (found := shutil.which(name))]
        if not shells or not node.is_file():
            self.skipTest("PowerShell and Node.js are required")

        def quote(value):
            return "'" + str(value).replace("'", "''") + "'"

        bootstrap = (root / "webclone" / "bootstrap.ps1").read_text("utf-8-sig")
        # Exercise the real bootstrap's path files without downloading software.
        bootstrap = bootstrap.replace("\ntry {\n", "\n" + "\n".join([
            f"function FindPython {{ return {quote(sys.executable)} }}",
            f"function FindNode {{ return {quote(node)} }}",
            "function InstallPython { throw 'unexpected Python installation' }",
            "function InstallNode { throw 'unexpected Node installation' }",
        ]) + "\ntry {\n")
        for shell in shells:
            for mode in ("bootstrap", "cached-system", "legacy-bundled", "stale-cache"):
                with self.subTest(shell=shell, mode=mode):
                    temp = self.enterContext(tempfile.TemporaryDirectory())
                    folder = Path(temp) / "worker space 中文"
                    cache = folder / ".cache"
                    cache.mkdir(parents=True)
                    fixture = Path(temp) / "bootstrap-fixture.ps1"
                    fixture.write_text(bootstrap, "utf-8-sig")
                    if mode != "bootstrap":
                        (cache / "setup-ok").touch()
                        (cache / "python-path.txt").write_text(sys.executable, "utf-8")
                        if mode == "legacy-bundled":
                            bundled = folder / ".tools" / "node" / "node.exe"
                            bundled.parent.mkdir(parents=True)
                            shutil.copyfile(node, bundled)
                        else:
                            (cache / "node-path.txt").write_text(
                                str(node if mode == "cached-system" else folder / "missing.exe"), "utf-8")
                    worker_source = "import json, shutil, sys; print('NODE_PATH:' + json.dumps(shutil.which('node'))); print('ARGS:' + repr(sys.argv[1:]))"
                    script = "\n".join([
                        "$ErrorActionPreference = 'Stop'",
                        f"$fixture = {quote(fixture)}",
                        "function Invoke-WebRequest($Uri, $OutFile, [switch]$UseBasicParsing) {",
                        "  if ($Uri.EndsWith('/bootstrap.ps1')) {",
                        "    Write-Output 'BOOTSTRAP_CALLED'; Copy-Item -LiteralPath $fixture -Destination $OutFile",
                        "  } elseif ($Uri.EndsWith('/worker.py')) {",
                        f"    [IO.File]::WriteAllText($OutFile, {quote(worker_source)})",
                        "  } elseif (-not $Uri.EndsWith('/worker_dashboard.py')) { throw 'unexpected request' }",
                        "}",
                        farm.join_script("/join", "hub:8765", {}).replace(
                            "$dir = Join-Path $env:USERPROFILE 'kart-farm'", f"$dir = {quote(folder)}"),
                    ])
                    command = Path(temp) / "join-test.ps1"
                    command.write_text(script, "utf-8-sig")
                    result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                             "-File", str(command)], capture_output=True, timeout=30,
                                            env={**os.environ, "PYTHONIOENCODING": "utf-8"})
                    output = result.stdout.decode("utf-8", "replace")
                    self.assertEqual(result.returncode, 0, (output, result.stderr))
                    node_line = next(line for line in output.splitlines() if line.startswith("NODE_PATH:"))
                    expected = bundled if mode == "legacy-bundled" else node
                    self.assertEqual(Path(json.loads(node_line.removeprefix("NODE_PATH:"))), expected)
                    self.assertIn("'http://hub:8765'", output)
                    self.assertEqual("BOOTSTRAP_CALLED" in output, mode in ("bootstrap", "stale-cache"))
                    self.assertTrue((cache / "setup-ok").is_file())
                    if mode != "legacy-bundled":
                        self.assertEqual((cache / "node-path.txt").read_text("utf-8-sig"), str(node))

    def test_hub_serves_shared_diagnostics_module_to_workers(self):
        class Request:
            path = "/diagnostics.py"
            query = ""
            headers = {"Host": "hub:8765"}
            hub = None

            def reply(self, code, payload, kind="application/json"):
                self.result = (code, payload, kind)

        request = Request()
        farm.Handler.do_GET(request)
        code, payload, kind = request.result
        self.assertEqual(code, 200)
        self.assertIn("text/plain", kind)
        self.assertIn(b"create_worker_archive", payload)


class MachineTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(farm, "LOCAL_ONLY", False))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(farm, "STATE", self.folder / "state"))
        self.enterContext(patch.object(farm, "PACK", self.folder / "pack"))
        self.enterContext(patch("builtins.print"))
        self.hub = farm.Hub()
        self.hub.hello("e5", "test-key", {"cpus": 32}, "192.0.2.1")
        self.hub.admin({"cmd": "approve", "name": "e5"})

    def profile(self):
        return self.hub.admin({"cmd": "profile", "name": "e5",
                               "profile": {"workers": 24, "envs": 8, "torch_threads": 4}})

    def test_save_retries_while_a_reader_holds_the_state_file(self):
        calls = []
        real_replace = os.replace

        def flaky_replace(source, target):
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError(13, "file is in use", str(target))
            return real_replace(source, target)

        self.hub.data["workers"]["e5"]["note"] = "saved after retry"
        with patch.object(farm.os, "replace", side_effect=flaky_replace), patch.object(farm.time, "sleep"):
            self.hub.save()
        self.assertEqual(farm.Hub().data["workers"]["e5"]["note"], "saved after retry")
        self.assertEqual(len(calls), 3)

    def test_service_stop_drains_local_results_and_preserves_queue(self):
        self.hub.hello("e5", "test-key", {"worker_version": 5, "cpus": 4, "memory_mb": 16000}, "127.0.0.1")
        self.hub.admin({"cmd": "slots", "name": "e5", "slots": 1})
        self.submit("active")
        self.submit("queued")
        self.hub.poll("e5", {"jobs": [], "available_memory_mb": 16000})
        with patch.object(farm.socket, "gethostname", return_value="e5"):
            self.assertNotIn("error", self.hub.admin({"cmd": "stop-services"}))
            self.assertIn("error", self.submit("blocked"))
            self.assertIn("error", self.hub.admin({"cmd": "shutdown"}))
            reply = self.hub.poll("e5", {"jobs": ["active"]})
            self.assertTrue(reply["shutdown"])
            self.assertEqual(reply["jobs"], [])
            self.assertEqual(reply["stop"], ["active"])
            self.hub.poll("e5", {"jobs": [], "finished": [{"job": "active", "exit": 0}]})
            self.assertTrue(self.hub.admin({"cmd": "shutdown"})["shutdown"])
        self.assertEqual(self.hub.data["jobs"]["active"]["status"], "stopped")
        self.assertEqual(self.hub.data["jobs"]["queued"]["status"], "queued")
        self.assertFalse(farm.Hub().stopping, "a restarted hub resumes dispatch")

    def test_service_stop_rejects_remote_training_and_old_local_workers(self):
        self.submit("remote")
        self.hub.poll("e5", {"jobs": []})
        with patch.object(farm.socket, "gethostname", return_value="other-pc"):
            self.assertIn("error", self.hub.admin({"cmd": "stop-services"}))
        self.assertFalse(self.hub.stopping)
        with patch.object(farm.socket, "gethostname", return_value="e5"):
            self.assertIn("error", self.hub.admin({"cmd": "stop-services"}))
        self.assertEqual(self.hub.data["jobs"]["remote"]["status"], "running")

    def test_worker_restart_marks_the_running_job_killed(self):
        self.submit("lost")
        self.hub.poll("e5", {"jobs": [], "available_memory_mb": 16000})
        self.assertEqual(self.hub.data["jobs"]["lost"]["status"], "running")
        self.hub.poll("e5", {"jobs": ["lost"], "available_memory_mb": 16000})
        self.hub.poll("e5", {"jobs": [], "available_memory_mb": 16000})
        job = self.hub.data["jobs"]["lost"]
        self.assertEqual(job["status"], "killed")
        self.assertEqual(job["exit"], "worker restarted")
        self.assertIn("强制终止", job["error"])

    def test_shutdown_retries_final_upload_even_after_training_exits(self):
        from unittest.mock import Mock
        manager = worker.Worker("http://127.0.0.1:1", self.folder / "worker")
        training = Mock(process=None, finished={"job": "saved", "exit": 0})
        manager.trainings = [training]
        replies = [OSError("temporary upload failure"), b'{"jobs":[],"stop":[]}']
        manager.call = Mock(side_effect=replies)
        with patch.object(worker.time, "sleep"):
            manager.shutdown()
        self.assertIsNone(training.finished)
        self.assertEqual(manager.call.call_count, 2)
        self.assertTrue(manager.call.call_args.args[1]["draining"])

    def test_auto_enrolment_only_accepts_panel_hosts_own_identity(self):
        with patch.object(farm.socket, "gethostname", return_value="local-pc"):
            for name, key in (("e5", "a" * 32), ("local-pc", "bad")):
                self.assertIn("error", self.hub.admin({"cmd": "local-worker", "name": name, "key": key}))
            self.assertNotIn("error", self.hub.admin({"cmd": "local-worker", "name": "local-pc", "key": "a" * 32}))
        self.assertTrue(self.hub.data["workers"]["local-pc"]["approved"])
        self.assertNotIn("seen", self.hub.data["workers"]["local-pc"], "registration is not a worker heartbeat")


    def test_auto_enrolment_preserves_defaults_and_wont_rotate_live_worker_key(self):
        self.profile()
        previous = dict(self.hub.data["workers"]["e5"])
        with patch.object(farm.socket, "gethostname", return_value="e5"):
            self.assertIn("error", self.hub.admin({"cmd": "local-worker", "name": "e5", "key": "b" * 32}))
            self.assertEqual(self.hub.data["workers"]["e5"], previous)
            self.hub.data["workers"]["e5"]["seen"] = 0
            self.assertNotIn("error", self.hub.admin({"cmd": "local-worker", "name": "e5", "key": "b" * 32}))
        self.assertEqual(self.hub.data["workers"]["e5"]["profile"], previous["profile"])

    def submit(self, name, args=()):
        return self.hub.admin({"cmd": "submit", "worker": "e5", "job": name, "args": list(args)})

    def test_defaults_survive_restart_and_explicit_benchmark_options_win(self):
        self.profile()
        self.hub = farm.Hub()
        self.submit("default")
        self.assertEqual(newmap.option(self.hub.data["jobs"]["default"], "--workers"), "24")
        self.submit("benchmark", ["--workers=12", "--envs", "16"])
        args = self.hub.data["jobs"]["benchmark"]["args"]
        self.assertNotIn("--workers", args)
        self.assertEqual(args.count("--envs"), 1)
        self.assertEqual(newmap.option({"args": args}, "--torch-threads"), "4")

    def test_one_queue_starts_next_job_only_after_finish(self):
        self.submit("first")
        self.submit("second")
        self.assertEqual(self.hub.poll("e5", {})["job"]["name"], "first")
        self.assertIsNone(self.hub.poll("e5", {"job": "first"})["job"])
        self.assertEqual(self.hub.data["jobs"]["second"]["status"], "queued")
        reply = self.hub.poll("e5", {"finished": {"job": "first", "exit": 0}})
        self.assertEqual(reply["job"]["name"], "second")
        self.assertEqual(self.hub.data["jobs"]["first"]["status"], "done")

    def test_failed_job_keeps_the_reason_the_worker_reported(self):
        self.submit("broken")
        self.hub.poll("e5", {})
        self.hub.poll("e5", {"finished": {"job": "broken", "exit": 1,
                                          "error": "ModuleNotFoundError: No module named 'race_options'"}})
        job = self.hub.data["jobs"]["broken"]
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["error"], "ModuleNotFoundError: No module named 'race_options'")

    def test_two_slots_stop_and_refill_independently_and_keep_one_machine(self):
        self.hub.hello("e5", "test-key", {"cpus": 32, "worker_version": 3}, "192.0.2.1")
        self.hub.admin({"cmd": "slots", "name": "e5", "slots": 2})
        for name in ("first", "second", "third"):
            self.submit(name)
        reply = self.hub.poll("e5", {"jobs": []})
        self.assertEqual([job["name"] for job in reply["jobs"]], ["first", "second"])
        self.assertEqual(reply["slots"], 2)
        self.hub.admin({"cmd": "stop", "job": "first"})
        reply = self.hub.poll("e5", {"jobs": ["first", "second"]})
        self.assertEqual(reply["stop"], ["first"])
        self.assertEqual(reply["jobs"], [])
        reply = self.hub.poll("e5", {"jobs": ["second"], "finished": [{"job": "first", "exit": 0}]})
        self.assertEqual([job["name"] for job in reply["jobs"]], ["third"])
        self.assertEqual(self.hub.data["jobs"]["first"]["status"], "stopped")
        self.assertEqual(self.hub.data["jobs"]["second"]["status"], "running")
        self.assertEqual(list(self.hub.data["workers"]), ["e5"])

    def test_legacy_mode_request_keeps_multi_task_capacity(self):
        self.hub.hello("e5", "test-key", {"cpus": 16, "memory_mb": 32_000, "worker_version": 3}, "192.0.2.1")
        machine = self.hub.data["workers"]["e5"]
        self.assertEqual(farm.capacity(machine), 4)
        self.hub.admin({"cmd": "mode", "name": "e5", "mode": "full"})
        self.assertEqual(farm.capacity(machine), 4)
        self.hub.admin({"cmd": "mode", "name": "e5", "mode": "parallel"})
        self.assertEqual(farm.capacity(machine), 4)

    def test_new_worker_slots_and_profile_are_assigned_from_hardware(self):
        cases = [
            ({"cpus": 12, "memory_mb": 16_237, "worker_version": 3}, 2, 4),
            ({"cpus": 12, "memory_mb": 24_000, "worker_version": 3}, 3, 3),
            ({"cpus": 16, "memory_mb": 32_000, "worker_version": 3}, 4, 3),
            ({"cpus": 8, "memory_mb": 32_000, "worker_version": 3}, 2, 3),
            ({"cpus": 32, "memory_mb": 64_000, "worker_version": 3}, 4, 6),
            ({"cpus": 16, "worker_version": 3}, 1, 12),
            ({"cpus": "unknown", "memory_mb": "unknown", "worker_version": 3}, 1, 3),
            ({"cpus": 1, "memory_mb": 8_000, "worker_version": 3}, 1, 1),
        ]
        for index, (info, slots, processes) in enumerate(cases):
            name = f"new-{index}"
            self.hub.hello(name, f"key-{index}", info, "192.0.2.2")
            record = self.hub.data["workers"][name]
            self.assertEqual(farm.capacity(record), slots)
            profile = farm.training_profile(record)
            self.assertEqual(profile["workers"], processes)
            self.assertEqual(profile["envs"] * processes, 192)

    def test_zero_active_tasks_still_has_a_safe_display_profile(self):
        profile = farm.training_profile({"info": {"cpus": 16, "memory_mb": 32_000,
                                                  "worker_version": 6},
                                        "active_tasks": 0})
        self.assertEqual(profile["workers"], 12)
        self.assertEqual(profile["envs"] * profile["workers"], 192)

    def test_local_and_remote_hardware_budgets_and_profiles_match(self):
        for cpus, memory, slots in ((4, 8000, 1), (12, 16236, 2),
                                    (16, 32000, 4), (24, 32768, 4)):
            info = {"cpus": cpus, "memory_mb": memory, "worker_version": 5}
            remote = {"address": "192.0.2.1", "info": info}
            for identity in ({"local_worker": True, "address": "192.0.2.2"},
                             {"address": "127.0.0.1"}, {"address": "::1"}):
                local = {**identity, "info": info}
                remote["mode"] = "parallel"
                with self.subTest(cpus=cpus, identity=identity):
                    self.assertEqual(farm.resource_info(local), info)
                    self.assertEqual(farm.capacity(local), slots)
                    self.assertEqual(farm.capacity(local), farm.capacity(remote))
                    for mode in ("parallel", "full"):
                        local["mode"] = remote["mode"] = mode
                        self.assertEqual(farm.training_profile(local), farm.training_profile(remote))
                    local.update(mode="parallel", slots=2, profile={
                        "workers": 6, "envs": 32, "torch_threads": 2})
                    self.assertEqual(farm.capacity(local), 2)
                    self.assertEqual(farm.training_profile(local), local["profile"])

    def test_local_and_remote_dispatch_match_without_local_memory_or_version_gate(self):
        for version in (3, 5):
            for mode in ("parallel", "full"):
                for available in (None, 1000):
                    replies = []
                    for index, (address, local) in enumerate((("127.0.0.1", True),
                                                             ("192.0.2.1", False))):
                        name = f"pc-{version}-{mode}-{available}-{index}"
                        self.hub.hello(name, "key", {"cpus": 16, "memory_mb": 32000,
                                                    "worker_version": version}, address)
                        record = self.hub.data["workers"][name]
                        record.update(approved=True, local_worker=local,
                                      resource_wait="old local reserve warning")
                        self.hub.admin({"cmd": "mode", "name": name, "mode": mode})
                        for job in range(5):
                            self.hub.admin({"cmd": "submit", "worker": name,
                                            "job": f"{name}-{job}", "args": []})
                        body = {"jobs": []}
                        if available is not None:
                            body["available_memory_mb"] = available
                        reply = self.hub.poll(name, body)
                        self.assertNotIn("resource_wait", record)
                        self.assertEqual(reply["resource_wait"], "")
                        self.assertTrue(all(j["reserve_percent"] == 0 for j in reply["jobs"]))
                        self.assertEqual(len(reply["jobs"]), 4)
                        replies.append([j["args"] for j in reply["jobs"]])
                    self.assertEqual(replies[0], replies[1])

    def test_removing_local_reserve_does_not_restart_running_tasks(self):
        self.hub.hello("e5", "test-key", {"cpus": 12, "memory_mb": 16000,
                                        "worker_version": 3}, "127.0.0.1")
        self.submit("running", ["--workers", "3", "--envs", "64"])
        self.submit("next")
        self.hub.data["jobs"]["running"]["status"] = "running"
        reply = self.hub.poll("e5", {"jobs": ["running"]})
        self.assertEqual([j["name"] for j in reply["jobs"]], ["next"])
        self.assertEqual(reply["stop"], [])
        self.assertEqual(self.hub.data["jobs"]["running"]["status"], "running")
        self.assertEqual(self.hub.data["jobs"]["running"]["args"][:4],
                         ["--workers", "3", "--envs", "64"])

    def test_hardware_refresh_recomputes_auto_capacity_and_dispatches_four_jobs(self):
        self.hub.hello("e5", "test-key", {"cpus": 16, "worker_version": 3}, "192.0.2.1")
        self.assertEqual(farm.capacity(self.hub.data["workers"]["e5"]), 1)
        self.hub.hello("e5", "test-key", {"cpus": 16, "memory_mb": 32_000, "worker_version": 3}, "192.0.2.1")
        for name in ("one", "two", "three", "four", "five"):
            self.submit(name)
        reply = self.hub.poll("e5", {"jobs": []})
        self.assertEqual(reply["slots"], 4)
        self.assertEqual(len(reply["jobs"]), 4)
        self.assertEqual(self.hub.data["jobs"]["five"]["status"], "queued")
        self.assertEqual(farm.capacity(farm.Hub().data["workers"]["e5"]), 4)

    def test_reconnecting_worker_keeps_manual_slots_and_profile(self):
        self.hub.hello("e5", "test-key", {"cpus": 16, "memory_mb": 32_000, "worker_version": 3}, "192.0.2.1")
        self.hub.admin({"cmd": "slots", "name": "e5", "slots": 2})
        self.hub.admin({"cmd": "profile", "name": "e5",
                        "profile": {"workers": 6, "envs": 32, "torch_threads": 2}})
        self.hub.hello("e5", "test-key", {"cpus": 16, "memory_mb": 32_000, "worker_version": 3}, "192.0.2.1")
        self.assertEqual(self.hub.data["workers"]["e5"]["slots"], 2)
        self.assertEqual(self.hub.data["workers"]["e5"]["profile"]["workers"], 6)

    def test_slots_persist_but_old_client_still_gets_one_job(self):
        self.hub.admin({"cmd": "slots", "name": "e5", "slots": 4})
        self.hub = farm.Hub()
        self.assertEqual(self.hub.data["workers"]["e5"]["slots"], 4)
        self.assertEqual(farm.capacity(self.hub.data["workers"]["e5"]), 1)
        self.submit("first")
        self.submit("second")
        self.assertEqual(self.hub.poll("e5", {})["job"]["name"], "first")
        self.assertIsNone(self.hub.poll("e5", {"job": "first"})["job"])

    def test_four_slots_run_independent_jobs_and_fifth_waits_for_a_free_slot(self):
        self.hub.hello("e5", "test-key", {"worker_version": 3}, "192.0.2.1")
        self.hub.admin({"cmd": "slots", "name": "e5", "slots": 4})
        names = [f"task-{index}" for index in range(1, 6)]
        for name in names:
            self.submit(name)
        reply = self.hub.poll("e5", {"jobs": []})
        self.assertEqual([job["name"] for job in reply["jobs"]], names[:4])
        self.assertEqual(self.hub.data["jobs"][names[4]]["status"], "queued")
        reply = self.hub.poll("e5", {"jobs": names[1:4], "finished": [{"job": names[0], "exit": 0}]})
        self.assertEqual([job["name"] for job in reply["jobs"]], names[4:])
        self.assertTrue(all(self.hub.data["jobs"][name]["status"] == "running" for name in names[1:]))

    def test_lower_capacity_and_shutdown_do_not_interrupt_other_jobs(self):
        self.hub.hello("e5", "test-key", {"worker_version": 3}, "192.0.2.1")
        self.hub.admin({"cmd": "slots", "name": "e5", "slots": 2})
        for name in ("first", "second", "third"):
            self.submit(name)
        self.hub.poll("e5", {"jobs": []})
        self.hub.admin({"cmd": "slots", "name": "e5", "slots": 1})
        reply = self.hub.poll("e5", {"jobs": ["first", "second"]})
        self.assertEqual(reply["stop"], [])
        self.assertEqual(reply["jobs"], [])
        reply = self.hub.poll("e5", {"jobs": [], "finished": [{"job": "first", "exit": 0},
                                                                  {"job": "second", "exit": 0}], "draining": True})
        self.assertEqual(reply["jobs"], [])
        self.assertEqual(self.hub.data["jobs"]["third"]["status"], "queued")

    def test_slots_reject_invalid_counts(self):
        for count in (0, 5, -1, True, "2", None):
            self.assertIn("error", self.hub.admin({"cmd": "slots", "name": "e5", "slots": count}))

    def test_adaptive_single_task_uses_machine_then_shares_and_recovers(self):
        self.hub.hello("e5", "test-key", {"cpus": 16, "memory_mb": 32000,
                                        "worker_version": 6}, "192.0.2.1")
        self.hub.data["workers"]["e5"].update(mode="full", profile={"workers": 4, "envs": 48, "torch_threads": 2})
        self.submit("one")
        first = self.hub.poll("e5", {"jobs": []})
        self.assertEqual(first["slots"], 4)
        self.assertEqual(newmap.option(first["jobs"][0], "--workers"), "12")
        self.assertIn("--auto-load", first["jobs"][0]["args"])
        self.submit("two")
        second = self.hub.poll("e5", {"jobs": ["one"]})
        self.assertEqual(set(second["load_profiles"]), {"one", "two"})
        self.assertEqual({r["workers"] for r in second["load_profiles"].values()}, {6})
        third = self.hub.poll("e5", {"jobs": ["one"], "finished": [{"job": "two", "exit": 0}]})
        self.assertEqual(third["load_profiles"]["one"]["workers"], 12)
        self.assertEqual(third["stop"], [])

    def test_adaptive_excludes_existing_fixed_jobs_and_helpers(self):
        self.hub.hello("e5", "test-key", {"cpus": 16, "memory_mb": 32000,
                                        "worker_version": 6}, "192.0.2.1")
        self.submit("existing")
        self.hub.data["jobs"]["existing"]["status"] = "running"
        self.submit("helper", ["--sim-for", "192.0.2.1:8793", "--sim-workers", "4"])
        reply = self.hub.poll("e5", {"jobs": ["existing"]})
        self.assertEqual(reply["load_profiles"], {})
        self.assertNotIn("--auto-load", reply["jobs"][0]["args"])

    def test_mode_validation_and_panel_rejects_removed_action(self):
        for mode in (None, "fast", "", 1):
            self.assertIn("error", self.hub.admin({"cmd": "mode", "name": "e5", "mode": mode}))
        self.assertNotIn("mode", self.hub.data["workers"]["e5"])
        with patch.object(panel, "hub_data", return_value=self.hub.data), \
                patch.object(panel, "tracks", return_value=[]):
            self.assertFalse(panel.act({"action": "mode", "machine": "e5", "mode": "full"})["ok"])

    def test_worker_relays_only_live_task_load_reports_and_writes_profile_atomically(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        manager = worker.Worker("http://127.0.0.1:1", self.folder / "worker")
        run = self.folder / "pack" / "runs" / "one"
        run.mkdir(parents=True)
        report = {"sample": time.time(), "fps": 20000, "generation": 1}
        (run / "load-status.json").write_text(json.dumps(report))
        training = SimpleNamespace(job={"name": "one"}, pack=run.parents[1], process=object(),
                                   finished=None, collect=Mock())
        manager.trainings = [training]
        request = {"generation": 2, "workers": 6, "envs": 32, "tasks": 2}
        manager.call = Mock(return_value=json.dumps({"jobs": [], "stop": [], "slots": 4,
                            "load_profiles": {"one": request}}).encode())
        manager.step()
        sent = manager.call.call_args.args[1]["load_reports"]["one"]
        self.assertEqual(sent["fps"], 20000)
        self.assertGreaterEqual(sent["age"], 0)
        self.assertEqual(json.loads((run / "load-request.json").read_text()), request)
        self.assertFalse((run / "load-request.tmp").exists())
        training.process = None
        self.assertEqual(manager.load_reports(), {})

    def test_dispatch_accepts_second_task_but_queues_after_capacity(self):
        self.hub.hello("e5", "test-key", {"worker_version": 3}, "192.0.2.1")
        self.hub.admin({"cmd": "slots", "name": "e5", "slots": 2})
        self.profile()
        self.submit("first")
        with patch.object(newmap, "hub", return_value=self.hub.data):
            self.assertIn("--workers", newmap.free_machine("e5", False))
            self.submit("second")
            with self.assertRaisesRegex(SystemExit, "已占满"):
                newmap.free_machine("e5", False)
            self.assertIn("--workers", newmap.free_machine("e5", False, queue=True))

    def test_one_worker_runs_two_real_processes_and_stops_only_requested_task(self):
        self.hub.hello("e5", "test-key", {"worker_version": 3}, "192.0.2.1")
        self.hub.admin({"cmd": "slots", "name": "e5", "slots": 2})
        farm.PACK.mkdir()
        (farm.PACK / "train.py").write_text(
            "import sys,time\nfrom pathlib import Path\n"
            "folder=Path('runs')/sys.argv[sys.argv.index('--name')+1]\n"
            "while not (folder/'STOP').exists(): time.sleep(.01)\n"
            "(folder/'config.json').write_text('{}')\n", encoding="utf-8")
        for name in ("first", "second", "third"):
            self.submit(name)
        with patch.object(worker, "choose_python", return_value=Path(sys.executable)), \
                patch.object(worker.platform, "node", return_value="e5"):
            manager = worker.Worker("http://test", self.folder / "client")
        uploads = []

        def call(path, body=None, raw=None):
            if path == "/poll":
                return json.dumps(self.hub.poll("e5", body)).encode()
            if path == "/package":
                return self.hub.package()[1]
            uploads.append((path, raw))
            return b"{}"

        manager.call = call
        try:
            manager.step()
            first, second = manager.trainings
            self.assertEqual([t.job["name"] for t in manager.trainings], ["first", "second"])
            self.assertNotEqual(first.pack, second.pack)
            other_pid = second.process.pid
            self.hub.admin({"cmd": "stop", "job": "first"})
            manager.step()
            first.process.wait(timeout=5)
            manager.step()
            self.assertEqual(first.job["name"], "third")
            self.assertEqual(second.process.pid, other_pid)
            self.assertIsNone(second.process.poll())
            self.assertEqual(self.hub.data["jobs"]["first"]["status"], "stopped")
            self.assertTrue(any("job=first&file=config.json" in path for path, _ in uploads))
            manager.shutdown()
            self.assertTrue(all(t.process is None for t in manager.trainings))
        finally:
            for training in manager.trainings:
                if training.process:
                    training.stop(force=True)
                    training.process.wait(timeout=5)
                    training.log.close()

    def test_retirement_keeps_history_and_refuses_reconnection_and_work(self):
        self.submit("old")
        self.assertIn("error", self.hub.admin({"cmd": "retire", "name": "e5"}))
        self.hub.admin({"cmd": "stop", "job": "old"})
        self.assertNotIn("error", self.hub.admin({"cmd": "retire", "name": "e5"}))
        self.assertEqual(self.hub.data["jobs"]["old"]["status"], "stopped")
        self.assertEqual(self.hub.hello("e5", "test-key", {}, "192.0.2.1")[0], 403)
        self.assertIsNone(self.hub.worker("e5", "test-key"))
        self.assertIn("error", self.submit("new"))
        self.hub.admin({"cmd": "approve", "name": "e5"})
        self.assertNotIn("error", self.submit("enabled-again"))

    def test_package_keeps_virtual_wall_files_flat_for_worker_install(self):
        import io
        import zipfile

        farm.PACK.mkdir()
        (farm.PACK / "train.py").write_text("", encoding="utf-8")
        wall = {"version": 1, "track": "village_I02", "name": "walls", "slug": "walls", "walls": []}
        (farm.PACK / "village_I02-vw-walls.json").write_text(json.dumps(wall), encoding="utf-8")
        with zipfile.ZipFile(io.BytesIO(self.hub.package()[1])) as archive:
            names = archive.namelist()
        self.assertIn("village_I02-vw-walls.json", names)
        self.assertTrue(all(name == Path(name).name for name in names))

    def test_profile_validation_does_not_change_existing_settings(self):
        self.profile()
        for wrong in ({"workers": 0, "envs": 12, "torch_threads": 4},
                      {"workers": True, "envs": 12, "torch_threads": 4}, {}, [], None):
            self.assertIn("error", self.hub.admin({"cmd": "profile", "name": "e5", "profile": wrong}))
        self.assertEqual(self.hub.data["workers"]["e5"]["profile"]["workers"], 24)


    def test_separate_inference_threads_are_persisted_and_reach_jobs(self):
        self.hub.admin({"cmd": "profile", "name": "e5",
                        "profile": {"workers": 24, "envs": 8, "torch_threads": 8, "inference_threads": 2}})
        self.hub = farm.Hub()
        self.submit("separate")
        self.assertEqual(newmap.option(self.hub.data["jobs"]["separate"], "--inference-threads"), "2")

    def test_newmap_prefers_machine_profile_over_old_split_worker_parameters(self):
        self.submit("old", ["--workers", "16", "--envs", "12", "--hours", "1"])
        self.hub.admin({"cmd": "stop", "job": "old"})
        self.profile()
        with patch.object(newmap, "hub", return_value=self.hub.data):
            args = newmap.free_machine("e5", False)
        self.assertEqual(newmap.option({"args": args}, "--workers"), "24")
        self.assertEqual(newmap.option({"args": args}, "--envs"), "8")
        self.assertEqual(newmap.option({"args": args}, "--torch-threads"), "4")

    def test_panel_hides_retired_entry_without_removing_history(self):
        self.hub.hello("e5-2", "old-key", {"cpus": 32}, "192.0.2.1")
        self.hub.admin({"cmd": "retire", "name": "e5-2"})
        self.hub.hello("e5", "test-key", {"cpus": 32, "worker_version": 3}, "192.0.2.1")
        self.hub.admin({"cmd": "slots", "name": "e5", "slots": 4})
        rows = [{"name": name, "machine": "e5", "kart": 1636, "status": "running", "active": True,
                 "map": "village_R01", "best": None, "hours": 0.1} for name in ("first", "second")]
        with patch.object(panel, "hub_data", return_value=self.hub.data), \
                patch.object(panel, "jobs", return_value=rows), \
                patch.object(panel.newmap, "maps", return_value=[]), \
                patch.object(panel.newmap, "replays", return_value=[]), \
                patch.object(panel, "own_records", return_value={}), \
                patch.object(panel, "race_tracks", return_value=[]), \
                patch.object(panel, "karts", return_value=[]), \
                patch.object(panel, "listening", return_value=False), \
                patch.object(panel, "lan_address", return_value="192.0.2.2"):
            overview = panel.overview()
            self.assertEqual([m["name"] for m in overview["machines"]], ["e5"])
            machine = overview["machines"][0]
            self.assertEqual((machine["slots"], machine["available"]), (4, 2))
            self.assertEqual((machine["running"], machine["queued"]), (2, 0))
            self.assertEqual([j["name"] for j in machine["jobs"]], ["first", "second"])
            self.assertEqual(len(overview["activeJobs"]), 2)
        self.assertIn("e5-2", self.hub.data["workers"])


class LocalOnlyTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(farm, "STATE", self.folder / "state"))
        self.enterContext(patch.object(farm, "PACK", self.folder / "pack"))
        self.enterContext(patch.object(farm, "LOCAL_ONLY", True))
        self.enterContext(patch.object(farm.socket, "gethostname", return_value="local-pc"))
        self.enterContext(patch("builtins.print"))
        self.hub = farm.Hub()

    def test_loopback_hub_accepts_only_the_panel_hosts_worker(self):
        self.assertEqual(farm.listen_host(), "127.0.0.1")
        code, _ = self.hub.hello("remote-pc", "key", {}, "192.0.2.1")
        self.assertEqual(code, 403)
        self.hub.admin({"cmd": "local-worker", "name": "local-pc", "key": "a" * 32})
        code, _ = self.hub.hello("local-pc", "a" * 32, {"cpus": 8, "worker_version": 7}, "127.0.0.1")
        self.assertEqual(code, 200)
        self.assertNotIn("error", self.hub.admin({"cmd": "submit", "worker": "local-pc",
                                                  "job": "local-job", "args": []}))
        self.hub.data["workers"]["remote-pc"] = {
            "key": "unused", "approved": True, "local_worker": False, "address": "192.0.2.1"}
        self.assertIn("error", self.hub.admin({"cmd": "submit", "worker": "remote-pc",
                                               "job": "remote-job", "args": []}))

    def test_external_join_routes_are_closed(self):
        class Request:
            path = "/join"
            headers = {}
            hub = None

            def reply(self, code, payload, kind="application/json"):
                self.result = (code, payload, kind)

        request = Request()
        farm.Handler.do_GET(request)
        self.assertEqual(request.result[0], 404)


class WorkerDashboardTest(unittest.TestCase):
    def make_run(self, folder, name="sample", config=None):
        run = Path(folder) / "pack" / "runs" / name
        run.mkdir(parents=True)
        if config is not None:
            (run / "config.json").write_text(json.dumps(config), encoding="utf-8")
        (run / "progress.csv").write_text(
            "round,decisions,hours,fps,race_outcome,race_s,best_s\n"
            "7,15000,0.007,1000,finished,50,50\n", encoding="utf-8")
        return run

    def test_pace_matches_panel_formula_and_uses_actual_training_config(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.make_run(folder, config={"map": "pirate_R01", "kart": 1636,
                                               "laps": 2, "rules": 5, "repeat": 4, "eval_every": 5})
            job = {"args": ["--map=wrong", "--repeat", "4", "--eval-every", "5"]}
            row = worker_dashboard._run_summary(run, job)
            self.assertEqual((row["map"], row["kart"], row["laps"], row["rules"]),
                             ("pirate_R01", 1636, 2, 5))
            with patch.object(farm, "RUNS", run.parent):
                pace = panel.pace("sample", job)
            self.assertEqual(row["speedup"], pace["speedup"])
            self.assertEqual(row["next_race_seconds"], pace["nextRace"])
            self.assertEqual(row["progress_updated"], (run / "progress.csv").stat().st_mtime)

    def test_eval_start_and_completion_are_detected_from_training_files(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.make_run(folder, config={"eval_every": 8})
            (run / "log.txt").write_text("EVAL round=8 starting\n", encoding="utf-8")
            self.assertTrue(worker_dashboard._run_summary(run)["evaluating"])
            with (run / "progress.csv").open("a", encoding="utf-8") as stream:
                stream.write("8,16000,0.008,1000,finished,49,49\n")
            result = worker_dashboard._run_summary(run)
            self.assertFalse(result["evaluating"])
            self.assertEqual(result["next_race_seconds"], 29)

    def test_special_tasks_do_not_report_scheduled_training_races(self):
        with tempfile.TemporaryDirectory() as folder:
            for config, mode in (({"sim_for": "192.0.2.1:8793"}, "helper"),
                                 ({"benchmark_copies": 2}, "benchmark"), ({"race": True}, "race")):
                run = self.make_run(folder, name=mode, config=config)
                result = worker_dashboard._run_summary(run)
                self.assertEqual(result["mode"], mode)
                self.assertIsNone(result["next_race_seconds"])

    def test_snapshot_uses_job_arguments_before_config_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.make_run(folder)
            training = type("Training", (), {"job": {"name": run.name, "args": [
                "--map=forest_R01", "--repeat", "3", "--eval-every", "10", "--kart", "1587"]},
                "process": object(), "pack": run.parents[1]})()
            result = worker_dashboard.snapshot(Path(folder), [training])["runs"][0]
            self.assertEqual(result["map"], "forest_R01")
            self.assertEqual(result["speedup"], 48)
            self.assertEqual(result["eval_every"], 10)

    def test_web_process_enriches_legacy_snapshots_without_panel_or_hub(self):
        with tempfile.TemporaryDirectory() as folder:
            self.make_run(folder, "historical", {"map": "old_map"})
            self.make_run(Path(folder) / "slot-2", config={"map": "pirate_R01", "repeat": 4})
            state = {"updated": time.time(), "runs": [{"name": "sample"}], "active": ["sample"]}
            (Path(folder) / "worker_dashboard_state.json").write_text(json.dumps(state), encoding="utf-8")
            dashboard = worker_dashboard.Dashboard(Path(folder))
            with patch.object(worker_dashboard.urllib.request, "urlopen", side_effect=AssertionError("network data dependency")):
                result = dashboard.read_state()
            self.assertEqual(len(result["runs"]), 1)
            self.assertEqual(result["runs"][0]["map"], "pirate_R01")
            self.assertEqual(result["runs"][0]["speedup"], 64)
            self.assertIn("observed_at", result)
            with patch.object(worker_dashboard.time, "time", return_value=state["updated"] + 30):
                stale = dashboard.read_state()
            self.assertTrue(stale["stale"])
            self.assertEqual(stale["runs"][0]["map"], "pirate_R01")
            self.assertEqual(stale["runs"][0]["speedup"], 64)

    def test_api_hot_reload_reaches_server_from_an_older_class(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(worker_dashboard.__file__).read_text(encoding="utf-8")
            namespace = {"__name__": "dashboard_live_upgrade_test", "__file__": worker_dashboard.__file__}
            code = compile(source, worker_dashboard.__file__, "exec")
            exec(code, namespace)
            dashboard = namespace["Dashboard"](Path(folder), port=0).start()
            try:
                original_class = type(dashboard)
                # Mimic a failed old update: new globals exist, but the bound
                # server still references an earlier Dashboard and handler.
                namespace["Dashboard"] = type("Dashboard", (), {})
                exec(code, namespace)
                self.assertIsNot(type(dashboard), original_class)
                self.assertIs(type(dashboard), namespace["Dashboard"])
                with worker_dashboard.urllib.request.urlopen(
                        f"http://127.0.0.1:{dashboard.server.server_port}/api/status", timeout=3) as response:
                    result = json.load(response)
                self.assertIn("observed_at", result)
                self.assertTrue(result["stale"])
            finally:
                dashboard.stop()

    def test_status_shows_active_runs_with_best_last_and_improvement(self):
        with tempfile.TemporaryDirectory() as folder:
            runs = Path(folder) / "pack" / "runs"
            run = runs / "sample"
            run.mkdir(parents=True)
            (run / "progress.csv").write_text(
                "round,decisions,hours,fps,race_outcome,race_s,best_s\n"
                "1,100,0.1,1000,finished,50,50\n"
                "2,200,0.2,1100,finished,48,48\n"
                "3,300,0.3,1200,finished,49,48\n", encoding="utf-8")

            training = type("Training", (), {"job": {"name": "sample"}, "process": object(),
                                               "pack": Path(folder) / "pack"})()
            result = worker_dashboard.snapshot(Path(folder), [training])
            row = result["runs"][0]
            self.assertEqual(row["best"], 48)
            self.assertEqual(row["last"], 49)
            self.assertEqual(row["fps"], 1200)
            self.assertAlmostEqual(row["improvement_hours"], 0.1)
            self.assertEqual(row["improvement_gain"], 2)
            self.assertEqual([item["seconds"] for item in row["evaluations"]], [50, 48, 49])
            self.assertEqual(result["active"], ["sample"])

    def test_status_hides_historical_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder) / "pack" / "runs" / "finished"
            old.mkdir(parents=True)
            (old / "progress.csv").write_text("round,hours,fps,race_outcome,race_s,best_s\n", encoding="utf-8")
            result = worker_dashboard.snapshot(Path(folder), [])
            self.assertEqual(result["runs"], [])
            self.assertEqual(result["active"], [])

    def test_page_uses_minute_time_and_contains_evolution_chart(self):
        self.assertIn("function draw(canvas,points)", worker_dashboard.PAGE)
        self.assertIn("圈速越低越好", worker_dashboard.PAGE)
        self.assertIn("time=v=>", worker_dashboard.PAGE)
        self.assertIn("比之前快", worker_dashboard.PAGE)
        self.assertIn("导出诊断包", worker_dashboard.PAGE)

    def test_diagnostic_endpoint_is_nonblocking_for_duplicates(self):
        class Response:
            def __init__(self, address=("127.0.0.1", 1)):
                self.status = None
                self.body = None
                self.client_address = address

            def _reply(self, code, body, _kind):
                self.status, self.body = code, body

        with tempfile.TemporaryDirectory() as folder:
            dashboard = worker_dashboard.Dashboard(Path(folder), port=9876)
            dashboard.diagnostic_lock.acquire()
            response = Response()
            try:
                dashboard.send_diagnostics(response)
            finally:
                dashboard.diagnostic_lock.release()
            self.assertEqual(response.status, 409)
            self.assertIn("正在生成", response.body.decode())

    def test_diagnostic_endpoint_rejects_remote_clients(self):
        class Response:
            client_address = ("192.168.1.20", 1)

            def _reply(self, code, body, _kind):
                self.status, self.body = code, body

        with tempfile.TemporaryDirectory() as folder:
            dashboard = worker_dashboard.Dashboard(Path(folder), port=9876)
            response = Response()
            dashboard.send_diagnostics(response)
            self.assertEqual(response.status, 403)
            self.assertIn("请在训练机本机打开 http://127.0.0.1:9876 导出", response.body.decode())

    def test_diagnostic_http_endpoint_returns_downloadable_archive(self):
        import io
        import zipfile

        with tempfile.TemporaryDirectory() as folder:
            dashboard = worker_dashboard.Dashboard(Path(folder), port=0)
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w") as archive:
                archive.writestr("summary.txt", "worker test")
            dashboard.diagnostic_module = type("Diagnostics", (), {
                "create_worker_archive": staticmethod(lambda _folder: (output.getvalue(), "kart-diagnostics-test.zip"))
            })
            dashboard.start()
            self.addCleanup(dashboard.stop)
            with worker_dashboard.urllib.request.urlopen(
                    f"http://127.0.0.1:{dashboard.server.server_port}/diagnostics.zip", timeout=3) as response:
                data = response.read()
                self.assertEqual(response.headers.get_content_type(), "application/zip")
                self.assertIn("kart-diagnostics-test.zip", response.headers["Content-Disposition"])
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                self.assertEqual(archive.read("summary.txt"), b"worker test")

    @unittest.skipUnless(shutil.which("node"), "Node.js is required to exercise the dashboard page")
    def test_page_preserves_delayed_tasks_and_clears_confirmed_idle(self):
        script = worker_dashboard.PAGE.split("<script>", 1)[1].split("</script>", 1)[0]
        result = subprocess.run(
            [shutil.which("node"), str(Path(__file__).with_name("test_worker_dashboard.cjs"))],
            input=json.dumps(script), capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_dashboard_keeps_runs_during_slow_upload_and_accepts_confirmed_idle(self):
        with tempfile.TemporaryDirectory() as folder:
            dashboard = worker_dashboard.Dashboard(Path(folder), port=9876)
            now = time.time()
            state = {"updated": now, "port": 9876, "runs": [{"name": "active"}],
                     "active": ["active"], "worker": "test"}
            path = Path(folder) / "worker_dashboard_state.json"
            path.write_text(json.dumps(state), encoding="utf-8")
            for elapsed in (0, 25, 30, 60, 3600):
                with self.subTest(elapsed=elapsed), patch.object(worker_dashboard.time, "time", return_value=now + elapsed):
                    result = dashboard.read_state()
                    self.assertEqual(result["runs"], state["runs"])
                    self.assertEqual(result["active"], ["active"])
                    self.assertEqual(result["updated"], now)
                    self.assertEqual(result["stale"], elapsed > worker_dashboard.STATE_MAX_AGE)
                    self.assertFalse(result["status_error"])
            state.update(updated=now + 3600, runs=[], active=[])
            path.write_text(json.dumps(state), encoding="utf-8")
            with patch.object(worker_dashboard.time, "time", return_value=now + 3600):
                idle = dashboard.read_state()
            self.assertEqual(idle["runs"], [])
            self.assertEqual(idle["active"], [])
            self.assertFalse(idle["stale"])

    def test_dashboard_retains_last_snapshot_on_read_failure_and_recovers(self):
        with tempfile.TemporaryDirectory() as folder:
            dashboard = worker_dashboard.Dashboard(Path(folder), port=9876)
            path = Path(folder) / "worker_dashboard_state.json"
            state = {"updated": time.time(), "runs": [{"name": "active"}], "active": ["active"]}
            path.write_text(json.dumps(state), encoding="utf-8")
            dashboard.read_state()
            for invalid in ('{', 'null', '[]', '{}', '{"updated": "nan", "runs": [], "active": []}'):
                with self.subTest(invalid=invalid):
                    path.write_text(invalid, encoding="utf-8")
                    result = dashboard.read_state()
                    self.assertEqual(result["runs"], state["runs"])
                    self.assertEqual(result["updated"], state["updated"])
                    self.assertTrue(result["stale"])
                    self.assertTrue(result["status_error"])
            path.unlink()
            self.assertEqual(dashboard.read_state()["active"], ["active"])
            path.write_text(json.dumps(state), encoding="utf-8")
            self.assertFalse(dashboard.read_state()["stale"])
            self.assertFalse(dashboard.read_state()["status_error"])

    def test_dashboard_without_snapshot_reports_unknown_status(self):
        with tempfile.TemporaryDirectory() as folder:
            dashboard = worker_dashboard.Dashboard(Path(folder), port=9876)
            result = dashboard.read_state()
            self.assertTrue(result["stale"])
            self.assertTrue(result["status_error"])
            self.assertIsNone(result["updated"])
            self.assertEqual(result["runs"], [])

    def test_hot_loaded_dashboard_does_not_require_new_instance_attributes(self):
        with tempfile.TemporaryDirectory() as folder:
            # update_once switches the class of an existing instance without
            # running __init__, including when the state file is unavailable.
            dashboard = object.__new__(worker_dashboard.Dashboard)
            dashboard.folder, dashboard.port = Path(folder), 9876
            self.assertTrue(dashboard.read_state()["status_error"])

    def test_hot_load_as_main_updates_existing_instance_without_rebinding_port(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(worker_dashboard.__file__).read_text(encoding="utf-8")
            script = Path(folder) / "worker_dashboard.py"
            script.write_text(source, encoding="utf-8")
            namespace = {"__name__": "__main__", "__file__": str(script)}
            with patch.object(sys, "argv", [str(script)]):
                exec(compile(source, str(script), "exec"), namespace)
            dashboard = namespace["Dashboard"](Path(folder), port=9876)
            dashboard.hub = "http://hub"
            original_class = type(dashboard)
            updated_source = (source + "\n# updated source\n").encode("utf-8")
            with patch.object(sys, "argv", [str(script), "--serve", "http://hub", folder, "9876"]), \
                    patch.object(worker_dashboard.urllib.request, "urlopen") as urlopen, \
                    patch("http.server.ThreadingHTTPServer", side_effect=AssertionError("attempted to bind again")):
                urlopen.return_value.__enter__.return_value.read.return_value = updated_source
                self.assertTrue(dashboard.update_once())
                self.assertIsNot(type(dashboard), original_class)
                self.assertIs(type(dashboard), namespace["Dashboard"])
                self.assertEqual(script.read_bytes(), updated_source)
                self.assertTrue(dashboard.read_state()["status_error"])
                self.assertFalse(dashboard.update_once())

    def test_update_reloads_code_without_replacing_dashboard_instance(self):
        with tempfile.TemporaryDirectory() as folder:
            dashboard = worker_dashboard.Dashboard(Path(folder), port=9876)
            dashboard.hub = "http://hub"
            source = Path(worker_dashboard.__file__).read_bytes()
            with patch.object(worker_dashboard.urllib.request, "urlopen") as urlopen:
                urlopen.return_value.__enter__.return_value.read.return_value = source
                instance_id = id(dashboard)
                self.assertFalse(dashboard.update_once())
                self.assertEqual(id(dashboard), instance_id)


class InstanceTest(unittest.TestCase):
    @unittest.skipUnless(worker.os.name == "nt", "Windows console allocation")
    def test_detached_worker_starts_trainers_without_allocating_a_console(self):
        # Exercise the real detached-worker -> trainer chain. Redirecting stdout
        # alone does not prevent Windows from allocating a new, empty console.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "train.py").write_text(
                "import ctypes,json,sys\nfrom pathlib import Path\n"
                "ctypes.windll.kernel32.GetConsoleWindow.restype=ctypes.c_void_p\n"
                "Path('console.json').write_text(json.dumps({'console':bool(ctypes.windll.kernel32.GetConsoleWindow()),'args':sys.argv[1:]}))\n"
                "print('training output',flush=True)\n", encoding="utf-8")
            launcher = (
                "import sys\nfrom pathlib import Path\nfrom types import SimpleNamespace\n"
                "sys.path.insert(0,sys.argv[1])\nimport worker\n"
                "root=Path(sys.argv[2])\n"
                "manager=SimpleNamespace(folder=root,python=Path(sys.executable),call=None)\n"
                "training=worker.Training(manager,0)\ntraining.pack=root\n"
                "try:\n"
                " training.start({'name':'console-test','args':['--seed','7'],'reserve_percent':int(sys.argv[3])},'')\n"
                " code=training.process.wait(timeout=15)\n"
                " if code: raise SystemExit(code)\n"
                "finally:\n"
                " if training.process and training.process.poll() is None: training.process.kill(); training.process.wait()\n"
                " if training.log: training.log.close()\n")
            for reserve in (0, 15):
                with self.subTest(reserve=reserve):
                    (root / "console.json").unlink(missing_ok=True)
                    with (root / "worker.log").open("wb") as output:
                        child = subprocess.Popen([sys.executable, "-c", launcher, str(Path(worker.__file__).parent),
                                                  str(root), str(reserve)], cwd=root, stdin=subprocess.DEVNULL,
                                                 stdout=output, stderr=subprocess.STDOUT,
                                                 creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
                        try:
                            code = child.wait(timeout=25)
                        finally:
                            if child.poll() is None:
                                child.kill(); child.wait(timeout=5)
                    self.assertEqual(code, 0, (root / "worker.log").read_text("utf-8", errors="replace"))
                    result = json.loads((root / "console.json").read_text())
                    self.assertFalse(result["console"])
                    self.assertEqual(result["args"], ["--seed", "7", "--name", "console-test"])
                    self.assertIn("training output", (root / "runs" / "console-test" / "log.txt").read_text())

    @unittest.skipUnless(worker.os.name == "nt" or hasattr(worker.os, "sched_getaffinity"), "CPU affinity platform")
    def test_reserved_launcher_preserves_args_and_children_inherit_cpu_budget(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "training_helper.py").write_text("VALUE = 'from-pack'\n", encoding="utf-8")
            (root / "train.py").write_text(
                "import ctypes,json,os,subprocess,sys\nfrom training_helper import VALUE\nassert VALUE=='from-pack'\n"
                "def cpus():\n"
                " if os.name=='nt':\n"
                "  k=ctypes.windll.kernel32\n"
                "  k.GetCurrentProcess.restype=ctypes.c_void_p\n"
                "  k.GetProcessAffinityMask.argtypes=[ctypes.c_void_p,ctypes.POINTER(ctypes.c_size_t),ctypes.POINTER(ctypes.c_size_t)]\n"
                "  a,s=ctypes.c_size_t(),ctypes.c_size_t()\n"
                "  assert k.GetProcessAffinityMask(k.GetCurrentProcess(),ctypes.byref(a),ctypes.byref(s))\n"
                "  return [i for i in range(ctypes.sizeof(a)*8) if a.value&(1<<i)]\n"
                " return sorted(os.sched_getaffinity(0))\n"
                "if '--child' in sys.argv: print(json.dumps(cpus()))\n"
                "else:\n"
                " from pathlib import Path\n"
                " child=json.loads(subprocess.check_output([sys.executable,'train.py','--child']))\n"
                " Path('result.json').write_text(json.dumps({'parent':cpus(),'child':child,'args':sys.argv[1:]}))\n",
                encoding="utf-8")
            original = json.loads(subprocess.check_output([sys.executable, "train.py", "--child"], cwd=root, timeout=10))
            args = ["--name", "local-test", "--workers", "3", "--envs", "64"]
            subprocess.run([sys.executable, str(Path(worker.__file__).resolve()), "--train-reserved", "15", *args],
                           cwd=root, check=True, capture_output=True, timeout=15)
            result = json.loads((root / "result.json").read_text())
            self.assertEqual(result["args"], args)
            self.assertEqual(result["parent"], original[:worker.reserved_cpu_count(len(original), 15)])
            self.assertEqual(result["parent"], result["child"])

    def test_available_memory_is_physical_and_not_more_than_total(self):
        total, available = worker.physical_memory_mb(), worker.available_memory_mb()
        if total is None or available is None:
            self.skipTest("physical memory readings unavailable")
        self.assertGreater(available, 0)
        self.assertLessEqual(available, total)

    def test_new_client_waits_for_updated_hub_before_polling(self):
        # The status page is stood in for: starting and stopping the real one waits with time.sleep on
        # macOS / Linux, which this test turns into the interrupt that ends the loop.
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(worker, "choose_python", return_value=Path(sys.executable)), \
                patch.object(worker, "say"), \
                patch.object(worker, "start_dashboard_process"), \
                patch.object(worker, "dashboard_started", return_value=True), \
                patch.object(worker.time, "sleep", side_effect=KeyboardInterrupt):
            manager = worker.Worker("http://test", Path(folder))
            with patch.object(manager, "call", return_value=b'{"approved":true}') as request:
                with patch.object(manager, "start_python_setup"), self.assertRaises(KeyboardInterrupt):
                    manager.run()
                manager.stop_dashboard()
                self.assertEqual(request.call_count, 1)
                self.assertEqual(request.call_args.args[0], "/hello")

    def test_different_folders_and_tags_share_a_process_lock_until_exit(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(worker.Path, "home", return_value=Path(folder)):
            code = ("import sys; from pathlib import Path; import worker; "
                    "worker.Path.home=lambda:Path(sys.argv[1]); "
                    "lock=worker.instance_lock('http://example.test:8765/'); print('acquired')")
            def attempt():
                return subprocess.run([sys.executable, "-X", "utf8", "-c", code, folder],
                                      cwd=Path(worker.__file__).parent, capture_output=True, text=True,
                                      encoding="utf-8", timeout=10)
            with worker.instance_lock("http://example.test:8765"):
                duplicate = attempt()
                self.assertNotEqual(duplicate.returncode, 0)
                self.assertIn("一个 PowerShell", duplicate.stderr)
            released = attempt()
            self.assertEqual(released.returncode, 0, released.stderr)


if __name__ == "__main__":
    unittest.main()
