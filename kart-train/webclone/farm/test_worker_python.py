"""Check runtime provisioning without downloading or installing packages in tests."""
import json
import hashlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import farm
import worker


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        # resolve(): on macOS the temporary folder is reached through the /var -> /private/var link,
        # and prepare_python reports the resolved path
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(worker, "say"))
        self.download = self.enterContext(patch.object(worker, "download_torch", return_value=self.folder / "torch.whl"))

    def test_gpu_host_installs_own_cuda_runtime_and_checks_it(self):
        target = worker.runtime_python(self.folder)
        info = {"python": str(target), "device": "cuda", "torch": "2.7.1+cu128", "gpu": "RTX 5060 Ti"}
        with patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": ""}), \
                patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker, "cuda_supported", return_value=True), \
                patch.object(worker, "probe_python", return_value=info) as probe, \
                patch.object(worker.subprocess, "run", return_value=Mock(returncode=0)) as run:
            self.assertEqual(worker.prepare_python(self.folder), info)
        self.assertEqual(probe.call_args.args, (target,))
        commands = [call.args[0] for call in run.call_args_list]
        self.assertIn([sys.executable, "-m", "venv", str(self.folder / ".venv")], commands)
        self.download.assert_called_once_with(target, self.folder, True)
        self.assertTrue(any("https://mirrors.aliyun.com/pypi/simple" in command for command in commands))
        self.assertFalse(any("tsinghua" in str(command) for command in commands))

    def test_cpu_host_falls_back_to_the_general_mirror_when_torch_mirrors_fail(self):
        target = worker.runtime_python(self.folder)
        info = {"python": str(target), "device": "cpu", "torch": "2.9.0", "gpu": ""}
        self.download.side_effect = RuntimeError("Torch 镜像均未满足下载要求：too slow")
        with patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": ""}), \
                patch.object(worker, "nvidia_present", return_value=False), \
                patch.object(worker, "cuda_supported", return_value=False), \
                patch.object(worker, "probe_python", return_value=info), \
                patch.object(worker.subprocess, "run", return_value=Mock(returncode=0)) as run:
            self.assertEqual(worker.prepare_python(self.folder, reuse_current=False), info)
        commands = [call.args[0] for call in run.call_args_list]
        fallback = [command for command in commands if worker.TORCH_FALLBACK in command]
        self.assertEqual(len(fallback), 1, commands)
        self.assertEqual(fallback[0][-2:], ["--index-url", "https://mirrors.aliyun.com/pypi/simple"])
        self.assertFalse(any("torch.whl" in str(command) for command in commands))

    def test_gpu_host_never_falls_back_to_a_build_without_cuda(self):
        self.download.side_effect = RuntimeError("Torch 镜像均未满足下载要求：too slow")
        with patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": ""}), \
                patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker, "cuda_supported", return_value=True), \
                patch.object(worker, "probe_python", return_value=None), \
                patch.object(worker.subprocess, "run", return_value=Mock(returncode=0)) as run:
            with self.assertRaisesRegex(RuntimeError, "镜像均未满足"):
                worker.prepare_python(self.folder)
        self.assertFalse(any(worker.TORCH_FALLBACK in call.args[0] for call in run.call_args_list))

    def test_existing_managed_cuda_runtime_is_reused(self):
        target = worker.runtime_python(self.folder)
        target.parent.mkdir(parents=True)
        target.touch()
        info = {"device": "cuda"}
        with patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": ""}), \
                patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker, "cuda_supported", return_value=True), \
                patch.object(worker, "probe_python", return_value=info), \
                patch.object(worker.subprocess, "run") as install:
            self.assertEqual(worker.prepare_python(self.folder), info)
            install.assert_not_called()

    def test_local_worker_reuses_installed_project_cuda_without_downloading(self):
        project = self.folder / "project"
        source = project / "webclone" / "farm" / "worker.py"
        source.parent.mkdir(parents=True)
        (project / "webclone" / "setup_env.py").touch()
        target = worker.runtime_python(project)
        target.parent.mkdir(parents=True)
        target.touch()
        info = {"python": str(target), "device": "cuda"}
        with patch.object(worker, "__file__", str(source)), \
                patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": ""}), \
                patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker, "cuda_supported", return_value=True), \
                patch.object(worker, "probe_python", return_value=info) as probe, \
                patch.object(worker.subprocess, "run") as install:
            self.assertEqual(worker.prepare_python(project / "webclone" / "farm" / "local-worker"), info)
            probe.assert_called_once_with(target)
            install.assert_not_called()
            self.download.assert_not_called()

    def test_full_installer_does_not_reuse_cpu_bootstrap_or_external_override(self):
        target = worker.runtime_python(self.folder)
        info = {"python": str(target), "device": "cpu"}
        with patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": "other-project/python"}), \
                patch.object(worker, "nvidia_present", return_value=False), \
                patch.object(worker, "probe_python", return_value=info) as probe, \
                patch.object(worker.subprocess, "run", return_value=Mock(returncode=0)) as install:
            self.assertEqual(worker.prepare_python(self.folder, reuse_current=False), info)
            probe.assert_called_once_with(target)
            self.assertTrue(any("venv" in call.args[0] for call in install.call_args_list))

    def test_cpu_torch_is_upgraded_on_gpu_host_and_cannot_silently_pass(self):
        target = worker.runtime_python(self.folder)
        target.parent.mkdir(parents=True)
        target.touch()
        with patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": ""}), \
                patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker, "cuda_supported", return_value=True), \
                patch.object(worker, "probe_python", return_value={"device": "cpu"}), \
                patch.object(worker.subprocess, "run", return_value=Mock(returncode=0)) as run:
            with self.assertRaisesRegex(RuntimeError, "设备实测"):
                worker.prepare_python(self.folder)
            self.download.assert_called_once_with(target, self.folder, True)
            self.assertTrue(any("--force-reinstall" in call.args[0]
                                for call in run.call_args_list), "CPU wheel must be replaced even if its version is newer")

    def test_install_failure_does_not_return_system_cpu_python(self):
        with patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": ""}), \
                patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker.subprocess, "run", return_value=Mock(returncode=1)):
            with self.assertRaisesRegex(RuntimeError, "安装失败"):
                worker.prepare_python(self.folder)

    def test_cpu_machine_reuses_working_python(self):
        info = {"device": "cpu", "python": sys.executable}
        with patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": ""}), \
                patch.object(worker, "nvidia_present", return_value=False), \
                patch.object(worker, "probe_python", return_value=info), \
                patch.object(worker.subprocess, "run") as install:
            self.assertEqual(worker.prepare_python(self.folder), info)
            install.assert_not_called()

    def test_machine_without_nvidia_installs_cpu_wheel_if_packages_missing(self):
        info = {"device": "cpu", "python": str(worker.runtime_python(self.folder))}
        with patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": ""}), \
                patch.object(worker, "nvidia_present", return_value=False), \
                patch.object(worker, "probe_python", side_effect=[None, info]), \
                patch.object(worker.subprocess, "run", return_value=Mock(returncode=0)) as install:
            self.assertEqual(worker.prepare_python(self.folder), info)
            commands = [call.args[0] for call in install.call_args_list]
            self.download.assert_called_once_with(worker.runtime_python(self.folder), self.folder, False)
            self.assertFalse(any("/cu128" in str(command) for command in commands))

    def test_explicit_broken_override_is_reported(self):
        with patch.dict(worker.os.environ, {"KART_FARM_CUDA_PYTHON": "bad/python.exe"}), \
                patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker, "probe_python", return_value={"device": "cpu"}):
            with self.assertRaisesRegex(RuntimeError, "KART_FARM_CUDA_PYTHON"):
                worker.prepare_python(self.folder)

    def test_setup_failure_blocks_dispatch_even_with_old_success_file(self):
        with patch.object(worker, "choose_python", return_value=Path(sys.executable)):
            manager = worker.Worker("http://test", self.folder)
        (self.folder / "python-runtime.json").write_text(json.dumps({"python": "old"}))
        manager.python_setup = Mock(returncode=1)
        manager.check_python_setup()
        self.assertIn("准备失败", manager.python_wait)
        self.assertFalse(manager.python_info)

    def test_setup_success_selects_managed_python(self):
        with patch.object(worker, "choose_python", return_value=Path(sys.executable)):
            manager = worker.Worker("http://test", self.folder)
        info = {"python": str(worker.runtime_python(self.folder)), "torch": "2.7.1+cu128",
                "device": "cuda", "gpu": "RTX 5060 Ti"}
        (self.folder / "python-runtime.json").write_text(json.dumps(info))
        manager.python_setup = Mock(returncode=0)
        manager.check_python_setup()
        self.assertEqual(manager.python, Path(info["python"]))
        self.assertEqual(manager.python_wait, "")
        self.assertEqual(manager.python_info, info)

    def test_probe_rejects_cuda_kernel_failure(self):
        failure = subprocess.CompletedProcess([], 1, stdout="", stderr="no kernel image")
        with patch.object(worker.subprocess, "run", return_value=failure):
            self.assertIsNone(worker.probe_python("python"))

    def test_only_successful_nvidia_driver_query_triggers_cuda_installation(self):
        for code, output, expected in ((0, "NVIDIA GeForce RTX 5060 Ti\n", True),
                                       (0, "", False), (1, "Driver unavailable", False)):
            with self.subTest(code=code, output=output), \
                    patch.object(worker.shutil, "which", return_value="nvidia-smi"), \
                    patch.object(worker.subprocess, "run", return_value=Mock(returncode=code, stdout=output)):
                self.assertEqual(worker.nvidia_present(), expected)

    def test_old_pascal_nvidia_card_uses_cpu_for_cu128(self):
        with patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker, "nvidia_executable", return_value="nvidia-smi"), \
                patch.object(worker.subprocess, "run", return_value=Mock(returncode=0, stdout="580.95, 6.1\n")):
            self.assertFalse(worker.cuda_supported())

    def test_modern_nvidia_card_can_use_cu128(self):
        with patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker, "nvidia_executable", return_value="nvidia-smi"), \
                patch.object(worker.subprocess, "run", return_value=Mock(returncode=0, stdout="580.95, 7.5\n")):
            self.assertTrue(worker.cuda_supported())

    def test_old_nvidia_driver_uses_cpu_even_with_modern_gpu(self):
        with patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker, "nvidia_executable", return_value="nvidia-smi"), \
                patch.object(worker.subprocess, "run", return_value=Mock(returncode=0, stdout="110.00, 8.6\n")):
            self.assertFalse(worker.cuda_supported())

    def test_old_driver_without_compute_cap_query_uses_cpu(self):
        with patch.object(worker, "nvidia_present", return_value=True), \
                patch.object(worker, "nvidia_executable", return_value="nvidia-smi"), \
                patch.object(worker.subprocess, "run", side_effect=[
                    Mock(returncode=0, stdout="452.39\n"), Mock(returncode=6, stdout="")]):
            self.assertFalse(worker.cuda_supported())

    def test_no_nvidia_driver_does_not_classify_amd_as_cuda(self):
        with patch.object(worker.shutil, "which", return_value=None), \
                patch.object(worker.Path, "exists", return_value=False), \
                patch.object(worker.subprocess, "run") as query:
            self.assertFalse(worker.nvidia_present())
            query.assert_not_called()

    def test_hub_keeps_queue_and_shutdown_responsive_during_setup(self):
        with patch.object(farm, "STATE", self.folder / "state"), \
                patch.object(farm, "PACK", self.folder / "pack"), \
                patch.object(farm, "LOCAL_ONLY", False), patch("builtins.print"):
            hub = farm.Hub()
            hub.hello("test", "key", {"worker_version": 7}, "127.0.0.1")
            hub.admin({"cmd": "approve", "name": "test"})
            hub.admin({"cmd": "submit", "worker": "test", "job": "task", "args": []})
            body = {"jobs": [], "python_wait": "正在安装 CUDA"}
            reply = hub.poll("test", body)
            self.assertEqual(reply["jobs"], [])
            self.assertEqual(reply["resource_wait"], "正在安装 CUDA")
            self.assertEqual(hub.data["jobs"]["task"]["status"], "queued")
            with patch.object(farm.socket, "gethostname", return_value="test"):
                self.assertNotIn("error", hub.admin({"cmd": "stop-services"}))
                self.assertTrue(hub.poll("test", body)["shutdown"])
                hub.admin({"cmd": "cancel-stop-services"})
            body["python_wait"] = ""
            body["python_runtime"] = {"python": "worker/.venv/python", "torch": "2.7.1+cu128",
                                      "device": "cuda", "gpu": "RTX 5060 Ti"}
            reply = hub.poll("test", body)
            self.assertEqual(reply["jobs"][0]["name"], "task")
            self.assertEqual(reply["resource_wait"], "")
            self.assertEqual(hub.data["workers"]["test"]["python_runtime"], body["python_runtime"])


class MirrorDownloadTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(worker, "say"))
        self.payload = b"x" * (2 * 1024 * 1024)
        self.checksum = hashlib.sha256(self.payload).hexdigest()
        self.name = "torch-2.11.0+cu128-cp311-cp311-win_amd64.whl"

        def resolve(python, mirror, flavor):
            return {"name": self.name, "url": f"{mirror}/{flavor}/{self.name}", "sha256": self.checksum}
        self.resolve = self.enterContext(patch.object(worker, "resolve_torch", side_effect=resolve))

    def response(self, data=None):
        response = io.BytesIO(self.payload if data is None else data)
        response.headers = {"Content-Length": str(len(response.getvalue()))}
        return response

    def test_fast_mirror_is_hash_verified_and_cached(self):
        with patch.object(worker, "open_torch_mirror", return_value=self.response()) as request, \
                patch.object(worker.time, "monotonic", side_effect=[0, .1, .2, .3]):
            target = worker.download_torch("python", self.folder, True)
        self.assertEqual(target.read_bytes(), self.payload)
        self.assertIn("mirror.sjtu.edu.cn", request.call_args.args[0])
        with patch.object(worker, "open_torch_mirror") as request:
            self.assertEqual(worker.download_torch("python", self.folder, True), target)
            request.assert_not_called()

    def test_bad_hash_falls_back_to_next_mirror(self):
        with patch.object(worker, "open_torch_mirror", side_effect=[self.response(b"z" * len(self.payload)), self.response()]) as request, \
                patch.object(worker.time, "monotonic", side_effect=[0, .1, .2, .3, 1, 1.1, 1.2, 1.3]):
            target = worker.download_torch("python", self.folder, True)
        self.assertEqual(target.read_bytes(), self.payload)
        self.assertIn("mirror.nju.edu.cn", request.call_args.args[0])

    def test_slow_downloads_fail_instead_of_continuing(self):
        with patch.object(worker, "open_torch_mirror", side_effect=lambda *a, **k: self.response()), \
                patch.object(worker.time, "monotonic", side_effect=[0, 20, 21, 41]):
            with self.assertRaisesRegex(RuntimeError, "速度.*未达标"):
                worker.download_torch("python", self.folder, True)

    def test_truncated_download_is_rejected(self):
        response = self.response()
        response.headers["Content-Length"] = str(len(self.payload) + 1)
        with patch.object(worker, "open_torch_mirror", side_effect=[response, OSError("offline")]), \
                patch.object(worker.time, "monotonic", side_effect=[0, .1, .2, .3, 1]):
            with self.assertRaisesRegex(RuntimeError, "下载不完整"):
                worker.download_torch("python", self.folder, True)

    def test_index_timeout_switches_mirror_before_downloading(self):
        resolved = {"name": self.name, "url": worker.TORCH_MIRRORS[1] + "/cu128/" + self.name,
                    "sha256": self.checksum}
        self.resolve.side_effect = [TimeoutError("index timed out"), resolved]
        with patch.object(worker, "open_torch_mirror", return_value=self.response()) as request, \
                patch.object(worker.time, "monotonic", side_effect=[0, .1, .2, .3]):
            target = worker.download_torch("python", self.folder, True)
        self.assertEqual(target.read_bytes(), self.payload)
        self.assertIn("mirror.nju.edu.cn", request.call_args.args[0])


class MirrorResolutionTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(worker, "say"))
        # These fixtures exercise target interpreter selection without requiring
        # the test runner itself to have packaging installed outside pip.
        tag_script = "from pip._vendor.packaging.tags import sys_tags; print(next(sys_tags()))"
        self.tag = subprocess.check_output([sys.executable, "-c", tag_script], text=True).strip()
        self.mirror = worker.TORCH_MIRRORS[0]

    def link(self, version="2.11.0+cu128", tag=None, checksum="a" * 64, **attrs):
        name = f"torch-{version}-{tag or self.tag}.whl"
        extra = " ".join(f'{key}="{value}"' for key, value in attrs.items())
        return f'<a href="https://download.pytorch.org/whl/cu128/{name}#sha256={checksum}" {extra}>wheel</a>'

    def resolve(self, html, flavor="cu128"):
        with patch.object(worker, "open_torch_mirror", return_value=io.BytesIO(html.encode())) as request:
            result = worker.resolve_torch(sys.executable, self.mirror, flavor)
        request.assert_called_once_with(f"{self.mirror}/{flavor}/torch/")
        return result

    def test_selection_uses_only_mirror_and_target_compatible_stable_cuda(self):
        html = "".join((self.link("2.7.1+cu128"), self.link(), self.link("2.12.0rc1+cu128"),
                        self.link("2.12.0+cpu"), self.link("2.12.0+cu128", "cp39-cp39-win32"),
                        self.link("2.12.0+cu128", **{"data-yanked": "broken"}),
                        self.link("2.13.0+cu128", **{"data-requires-python": "&gt;=99"}),
                        self.link("2.14.0+cu128", checksum="")))
        resolved = self.resolve(html)
        self.assertEqual(resolved["name"], f"torch-2.11.0+cu128-{self.tag}.whl")
        self.assertTrue(resolved["url"].startswith(self.mirror + "/cu128/"))
        self.assertNotIn("pytorch.org", resolved["url"])
        self.assertEqual(resolved["sha256"], "a" * 64)

    def test_cpu_selection_excludes_cuda(self):
        resolved = self.resolve(self.link("2.11.0+cpu") + self.link("2.12.0+cu128"), "cpu")
        self.assertIn("2.11.0+cpu", resolved["name"])

    def test_empty_or_incompatible_index_is_failure_not_official_fallback(self):
        with self.assertRaisesRegex(RuntimeError, "没有兼容"):
            self.resolve(self.link(tag="cp39-cp39-win32"))

    def test_official_requests_and_redirects_are_rejected(self):
        url = "https://download.pytorch.org/whl/cu128/torch.whl"
        with patch.object(worker.urllib.request, "build_opener") as opener:
            with self.assertRaises(OSError):
                worker.open_torch_mirror(url)
            opener.assert_not_called()
        handler = worker.TorchMirrorRedirect()
        for destination in (url, "https://download-r2.pytorch.org/wheel", "http://mirror.nju.edu.cn/wheel"):
            with self.subTest(destination=destination), self.assertRaises(OSError):
                handler.redirect_request(None, None, 302, "", {}, destination)


class DistributedSetupTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(farm, "STATE", self.folder / "state"))
        self.enterContext(patch.object(farm, "PACK", self.folder / "pack"))
        self.enterContext(patch.object(farm, "LOCAL_ONLY", False))
        self.enterContext(patch.object(worker, "choose_python", return_value=Path(sys.executable)))
        self.enterContext(patch("builtins.print"))
        self.hub = farm.Hub()
        self.hub.hello("test", "key", {"worker_version": 7}, "192.0.2.1")
        self.hub.admin({"cmd": "approve", "name": "test"})
        self.manager = worker.Worker("http://test", self.folder / "client")
        self.manager.call = Mock(side_effect=lambda path, body: json.dumps(self.hub.poll("test", body)).encode())

    def request(self):
        return self.hub.admin({"cmd": "prepare-python", "name": "test"})

    def test_install_request_is_delivered_and_acknowledged_once(self):
        self.assertNotIn("error", self.request())
        self.hub.admin({"cmd": "submit", "worker": "test", "job": "queued", "args": []})
        def start():
            self.manager.python_wait = "正在安装"
            self.manager.python_state = "preparing"
        with patch.object(self.manager, "start_python_setup", side_effect=start) as setup:
            self.manager.step()
            self.manager.step()
            setup.assert_called_once()
        self.assertEqual(self.manager.python_request, 1)
        self.assertEqual(self.hub.data["workers"]["test"]["python_setup_ack"], 1)
        self.assertEqual(self.hub.data["jobs"]["queued"]["status"], "queued")

    def test_running_training_continues_and_install_waits_without_new_dispatch(self):
        self.hub.admin({"cmd": "submit", "worker": "test", "job": "active", "args": []})
        self.hub.data["jobs"]["active"]["status"] = "running"
        self.hub.admin({"cmd": "submit", "worker": "test", "job": "queued", "args": []})
        self.assertNotIn("error", self.request())
        training = Mock(process=Mock(), finished=None, job={"name": "active"})
        self.manager.trainings = [training]
        with patch.object(self.manager, "start_python_setup") as setup, \
                patch.object(self.manager, "load_reports", return_value={}):
            self.manager.step()
            setup.assert_not_called()
            training.stop.assert_not_called()
            self.assertEqual(self.manager.python_request, 0)
            self.assertEqual(self.hub.data["jobs"]["queued"]["status"], "queued")
            training.process = None
            training.finished = {"job": "active", "exit": 0}
            self.manager.step()
            setup.assert_called_once()
        self.assertEqual(self.hub.data["jobs"]["active"]["status"], "done")
        self.assertEqual(self.manager.python_request, 1)

    def test_duplicate_click_does_not_schedule_another_install(self):
        self.request()
        self.request()
        self.assertEqual(self.hub.data["workers"]["test"]["python_setup_request"], 1)

    def test_failed_install_can_be_retried_from_panel(self):
        self.manager.python_request = 1
        record = self.hub.data["workers"]["test"]
        record.update(python_setup_request=1, python_setup_ack=1, python_setup_state="failed")
        self.manager.python_state = "failed"
        self.manager.python_wait = "上次安装失败"
        self.assertNotIn("error", self.request())
        with patch.object(self.manager, "start_python_setup") as setup:
            self.manager.step()
            setup.assert_called_once()
        self.assertEqual(self.manager.python_request, 2)

    def test_current_startup_install_is_reused(self):
        self.request()
        self.manager.python_setup = Mock()
        self.manager.python_state = "preparing"
        self.manager.python_wait = "正在安装"
        with patch.object(self.manager, "start_python_setup") as setup:
            self.manager.step()
            setup.assert_not_called()
        self.assertEqual(self.manager.python_request, 1)

    def test_draining_does_not_start_install(self):
        self.request()
        with patch.object(self.manager, "start_python_setup") as setup:
            self.manager.step(draining=True)
            setup.assert_not_called()
        self.assertEqual(self.manager.python_request, 0)

    def test_legacy_offline_and_unapproved_workers_cannot_receive_requests(self):
        record = self.hub.data["workers"]["test"]
        record["info"]["worker_version"] = 6
        self.assertIn("旧版", self.request()["error"])
        record["info"]["worker_version"] = 7
        record["seen"] = 0
        self.assertIn("离线", self.request()["error"])
        record["seen"] = worker.time.time()
        record["approved"] = False
        self.assertIn("批准", self.request()["error"])

    def test_install_request_survives_hub_restart(self):
        self.request()
        self.hub = farm.Hub()
        reply = self.hub.poll("test", {"jobs": [], "python_request": 0})
        self.assertEqual(reply["prepare_python"], 1)

    def test_subprocess_start_failure_remains_visible_and_does_not_crash_worker(self):
        with patch.object(worker.subprocess, "Popen", side_effect=OSError("Access denied")):
            self.manager.start_python_setup()
        self.assertEqual(self.manager.python_state, "failed")
        self.assertIn("Access denied", self.manager.python_wait)


if __name__ == "__main__":
    unittest.main()
