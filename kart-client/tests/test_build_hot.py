"""Test the isolated build driver without running an Editor or touching a real project."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import build_hot  # noqa: E402


class BuildCopies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = self.root / "原项目"
        self.cache = self.root / "cache"
        self.editor = self.root / "Unity"
        self.editor.touch()
        self.calls = []
        self.native_checks = []
        for target in build_hot.PLATFORMS.values():
            self.put("Unity/Assets/Plugins/" + target.plugin)
        for name in ("Unity/Assets/StreamingAssets/Game/old", "Unity/Assets/HybridCLR/generated",
                     "Unity/Assets/GameFont/Resources/BootFont.otf", "Unity/Assets/GameFont/Resources/BootKorean.ttf",
                     "native/kartclient.wasm", "native/wasm3-LICENSE",
                     "Unity/Packages/com.code-philosophy.hybridclr/package.json", ".work/il2cpp/libil2cpp/.kart-version"):
            self.put(name)
        self.put("Unity/ProjectSettings/ProjectSettings.asset", "  bundleVersion: 1.0\n")
        for change in (patch.object(build_hot, "CLIENT", self.client),
                       patch.dict(os.environ, {"KART_BUILD_DIR": str(self.cache), "UNITY": str(self.editor)})):
            change.start()
            self.addCleanup(change.stop)

    def put(self, name, data="test"):
        path = self.client / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)
        return path

    def unity(self, command, cwd, **_):
        self.calls.append(command)
        value = lambda key: command[command.index(key) + 1]
        project = Path(value("-projectPath"))
        self.assertEqual(cwd / "Unity", project)
        self.assertFalse((project / "Assets/StreamingAssets").exists())
        self.assertFalse((project / "Assets/HybridCLR").exists())
        self.assertTrue((project / "Assets/GameFont/Resources/BootFont.otf").is_file())
        self.assertTrue((project / "Assets/GameFont/Resources/BootKorean.ttf").is_file())
        self.assertTrue((project / "Packages/com.code-philosophy.hybridclr/package.json").is_file())
        name, platform = next((n, p) for n, p in build_hot.PLATFORMS.items() if p.target == value("-buildTarget"))
        out = cwd / "Builds"
        if value("-executeMethod").endswith("HotBuild.Update"):
            code = out / "code" / name
            code.mkdir(parents=True)
            (code / "serial.txt").write_text(value("-kart-serial"))
            (code / "source.txt").write_text("1" * 32)
            mode = "development" if "-development" in command else "release"
            (code / "profile.txt").write_text(f"6000.7.1f1 {mode}\n")
            (code / "Kart.Game.dll").write_text("fixture")
            (out / "art").mkdir()
            (out / "art" / name).write_text(name)
        else:
            self.assertTrue((cwd / "native/kartclient.wasm").exists())
            if name in ("ios", "android"):
                self.assertTrue((cwd / ".work/il2cpp/libil2cpp/.kart-version").is_file())
            self.assertEqual(value("-executeMethod"), "KartClient.Editor.ProjectSetup." + platform.build)
            app = out / platform.binary
            app.parent.mkdir(parents=True)
            if name == "android":
                with zipfile.ZipFile(app, "w") as apk:
                    apk.writestr("AndroidManifest.xml", value("-kart-version"))
            else:
                app.write_text(value("-kart-version"))
        return subprocess.CompletedProcess(command, 0)

    def run_tool(self, *args, editor=None):
        def run(command, **kwargs):
            if command[0] == sys.executable:
                self.assertEqual(command[1:3], [str(self.client / "native/build.py"), "check"])
                self.assertTrue(kwargs["check"])
                self.assertFalse({"PLUGINS", "ENGINE"}.intersection(kwargs["env"]))
                self.native_checks.append(command[3:])
                return subprocess.CompletedProcess(command, 0)
            return (editor or self.unity)(command, **kwargs)

        with patch.object(sys, "argv", ["build_hot.py", *args]), patch.object(subprocess, "run", side_effect=run), \
                contextlib.redirect_stdout(io.StringIO()):
            build_hot.main()

    def test_all_targets_and_isolation(self):
        self.run_tool("--serial", "101", "--version", "1.2", "--development")
        self.assertEqual(self.native_checks, [list(build_hot.PLATFORMS)])
        self.assertEqual(len(self.calls), 8)
        self.assertTrue(all("-development" in c and "-accept-apiupdate" in c for c in self.calls))
        self.assertTrue((self.client / "Unity/Assets/StreamingAssets/Game/old").is_file())
        self.assertFalse((self.client / "Unity/Library").exists())
        for name, platform in build_hot.PLATFORMS.items():
            builds = self.client / "Builds"
            if name == "android":
                with zipfile.ZipFile(builds / platform.binary) as apk:
                    self.assertEqual(apk.read("AndroidManifest.xml"), b"1.2")
            else:
                self.assertEqual((builds / platform.binary).read_text(), "1.2")
            self.assertEqual((builds / "code" / name / "serial.txt").read_text(), "101")
            self.assertEqual((builds / "code" / name / "profile.txt").read_text().strip(), "6000.7.1f1 development")
            self.assertEqual((builds / "art" / name).read_text(), name)

    def test_cache_and_previous_outputs(self):
        self.run_tool("--serial", "101", "--systems", "android", "--only", "base")
        self.assertFalse((self.client / "Builds/code").exists())
        self.assertNotIn("-development", self.calls[-1])
        folder = build_hot.cache_dir(self.editor.resolve(), "android")
        library = folder / "Unity/Library"
        library.mkdir()
        (library / "marker").touch()
        self.put("Builds/Android/extra", "user")
        self.run_tool("--serial", "102", "--systems", "android", "--only", "update")
        self.assertEqual(self.native_checks, [["android"], ["wasm"]])
        self.assertTrue((library / "marker").exists())
        self.assertEqual((self.client / "Builds/Android/extra").read_text(), "user")
        self.run_tool("--serial", "103", "--systems", "android", "--only", "base")
        self.assertEqual(next((self.client / "Builds/.previous").glob("*/Android/extra")).read_text(), "user")
        self.assertEqual((self.client / "Builds/code/android/serial.txt").read_text(), "102")

    def test_unknown_location_and_interrupted_build(self):
        folder = build_hot.cache_dir(self.editor.resolve(), "macos")
        folder.mkdir(parents=True)
        (folder / "important").touch()
        with self.assertRaisesRegex(ValueError, "保留未知缓存"):
            self.run_tool("--serial", "101", "--systems", "macos")
        self.assertTrue((folder / "important").exists())
        previous = self.put("Builds/Windows/important", "keep")
        with self.assertRaisesRegex(RuntimeError, "退出码"):
            self.run_tool("--serial", "101", "--systems", "windows", editor=lambda *a, **kw: subprocess.CompletedProcess([], 1))
        self.assertEqual(previous.read_text(), "keep")

    def test_editor_precedence(self):
        local = self.put(f".work/mobile-root/{build_hot.EDITOR}/Unity.app/Contents/MacOS/Unity")
        self.assertEqual(build_hot.editor(None), self.editor.resolve())
        self.assertEqual(build_hot.editor(local), local.resolve())

    def test_wrong_update_profile_keeps_previous_build(self):
        previous = self.put("Builds/code/macos/serial.txt", "100")

        def mismatch(command, cwd, **kwargs):
            result = self.unity(command, cwd, **kwargs)
            (cwd / "Builds/code/macos/profile.txt").write_text("6000.7.1f1 development")
            return result

        with self.assertRaisesRegex(ValueError, "6000.7.1f1 release"):
            self.run_tool("--serial", "101", "--systems", "macos", "--only", "update", editor=mismatch)
        self.assertEqual(previous.read_text(), "100")
        self.assertFalse((self.client / "Builds/art/macos").exists())

    def test_android_rejects_export_directory_or_invalid_apk(self):
        path = build_hot.PLATFORMS["android"].binary
        previous = self.put("Builds/" + path, "keep")
        for kind in ("directory", "file", "zip"):
            def broken(command, cwd, **kwargs):
                app = cwd / "Builds" / path
                app.parent.mkdir(parents=True)
                if kind == "directory":
                    app.mkdir()
                elif kind == "file":
                    app.write_text("not an apk")
                else:
                    with zipfile.ZipFile(app, "w") as archive:
                        archive.writestr("unrelated", "test")
                return subprocess.CompletedProcess(command, 0)
            with self.subTest(kind=kind), self.assertRaisesRegex(RuntimeError, "APK"):
                self.run_tool("--serial", "101", "--systems", "android", "--only", "base", editor=broken)
            self.assertEqual(previous.read_text(), "keep")

    def test_cache_cannot_be_in_project_inputs_or_outputs(self):
        for name in ("Unity/Assets", "Builds", ".work/il2cpp", "native"):
            with self.subTest(name=name), patch.dict(os.environ, {"KART_BUILD_DIR": str(self.client / name)}):
                with self.assertRaisesRegex(ValueError, "KART_BUILD_DIR"):
                    self.run_tool("--serial", "101", "--systems", "macos")
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
