"""tools/release.py on made-up builds: no Unity, no Mac and no Android SDK needed.

    python3 tests/test_release.py
"""
import contextlib
import hashlib
import io
import json
import plistlib
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import release  # noqa: E402

BOOT = "gfx-threading-mode=4\nwait-for-native-debugger=0\nbuild-guid=0\n"
VERSION = release.project_setting("bundleVersion")


def texts(*values):
    """As they stand in a C# assembly: UTF-16 with a length in front and a zero behind."""
    return b"BSJB" + b"".join(bytes([len(value) * 2 + 1]) + value.encode("utf-16-le") + b"\0" for value in values)


class ReadingTest(unittest.TestCase):
    def test_a_development_build_is_known_by_its_player_connection(self):
        self.assertFalse(release.is_development(BOOT))
        self.assertTrue(release.is_development("player-connection-mode=Listen\nplayer-connection-debug=0\n" + BOOT))

    def test_servers_are_the_addresses_without_a_path(self):
        code = texts("/api/account", "https://kartweb.app", "登录", "http://example.com/help", "http://192.168.1.5:8788")
        self.assertEqual(release.servers(code), {"https://kartweb.app", "http://192.168.1.5:8788"})

    def test_architectures(self):
        thin = struct.pack("<II", 0xFEEDFACF, 0x0100000C) + bytes(24)
        fat = struct.pack(">II", 0xCAFEBABE, 2) + struct.pack(">5I", 0x01000007, 3, 0, 0, 0) + struct.pack(">5I", 0x0100000C, 0, 0, 0, 0)
        self.assertEqual(release.mac_arch(thin), "arm64")
        self.assertEqual(release.mac_arch(fat), "universal")
        self.assertEqual(release.windows_arch(program(0x8664)), "x64")
        self.assertEqual(release.android_arch(["lib/arm64-v8a/libunity.so", "lib/arm64-v8a/libgame.so", "assets/x"]), "arm64-v8a")
        self.assertEqual(release.android_arch(["lib/arm64-v8a/libunity.so", "lib/armeabi-v7a/libunity.so"]), "universal")

    def test_android_versions(self):
        self.assertEqual(release.android_requires(26), "Android 8.0")
        self.assertEqual(release.android_requires(99), "Android API 99")


def program(cpu):
    return b"MZ" + bytes(0x3A) + struct.pack("<I", 0x80) + bytes(0x40) + b"PE\0\0" + struct.pack("<H", cpu) + bytes(18)


def macho(cpu=0x0100000C, platform=2, kind=2, signed=False):
    commands = [struct.pack("<6I", 0x32, 24, platform, 15 << 16, 18 << 16, 0)]
    if signed:
        commands.append(struct.pack("<4I", 0x1D, 16, 72, 16))
    blob = b"".join(commands)
    return struct.pack("<8I", 0xFEEDFACF, cpu, 0, kind, len(commands), len(blob), 0, 0) + blob + bytes(16)


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "download"

    def windows(self, boot=BOOT, server="https://kartweb.app", version=VERSION):
        folder = self.root / "Windows"
        data = folder / "KartClient_Data"
        (data / "Managed").mkdir(parents=True, exist_ok=True)
        (folder / "KartClient.exe").write_bytes(program(0x8664))
        (folder / "UnityCrashHandler64.exe").write_bytes(program(0x8664))
        (data / "boot.config").write_text(boot, "utf-8")
        (data / "Managed/Assembly-CSharp.dll").write_bytes(texts(server))
        (data / "globalgamemanagers").write_bytes(bytes(8) + struct.pack("<I", len(version)) + version.encode() + bytes(8))
        notes = folder / "KartClient_BurstDebugInformation_DoNotShip"
        notes.mkdir(exist_ok=True)
        (notes / "notes.txt").write_text("x", "utf-8")
        return folder

    def android(self, boot=BOOT):
        path = self.root / "KartClient.apk"
        with zipfile.ZipFile(path, "w") as package:
            package.writestr("assets/bin/Data/boot.config", boot)
            package.writestr("lib/arm64-v8a/libunity.so", b"")
        return path

    def ios(self, boot=BOOT, platform="iPhoneOS", signed=True):
        path = self.root / "KartClient.ipa"
        folder = "Payload/KartClient.app/"
        with zipfile.ZipFile(path, "w") as package:
            package.writestr(folder + "Info.plist", plistlib.dumps({"CFBundleShortVersionString": VERSION,
                             "CFBundleSupportedPlatforms": [platform], "MinimumOSVersion": "15.0"}))
            package.writestr(folder + "Data/boot.config", boot)
            if signed:
                package.writestr(folder + "_CodeSignature/CodeResources", b"fixture")
        return path

    def unsigned_ios(self, *, info=None, base=None, omit="", files=None):
        path = self.root / "Unsigned.ipa"
        metadata = {"CFBundleShortVersionString": VERSION, "CFBundleExecutable": "KartClient",
                    "CFBundleSupportedPlatforms": ["iPhoneOS"], "MinimumOSVersion": "15.0", **(info or {})}
        stamp = {"generation": 1, "serial": 100, "version": VERSION, "code": "a" * 32, "physics": "b" * 32,
                 "aot": ["mscorlib.dll", "Kart.Base.dll"], **(base or {})}
        items = {"Info.plist": plistlib.dumps(metadata), "KartClient": macho(), "Data/boot.config": BOOT,
                 "Frameworks/UnityFramework.framework/UnityFramework": macho(kind=6),
                 "Data/Raw/base.json": json.dumps(stamp), "Data/Raw/aot/mscorlib.dll.bytes": b"fixture",
                 "Data/Raw/aot/Kart.Base.dll.bytes": b"fixture", **(files or {})}
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
            for name, data in items.items():
                if name != omit:
                    package.writestr("Payload/KartClient.app/" + name, data)
        return path

    def run_tool(self, *arguments):
        """With these builds only, and as on a computer without Unity."""
        nowhere = {platform: self.root / "none" / platform for platform in release.BUILDS}
        with mock.patch.object(release, "BUILDS", nowhere), mock.patch.object(release, "android_tools", lambda: (None, None)), \
                mock.patch.object(sys, "argv", ["release.py", "--out", str(self.out), *map(str, arguments)]), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            release.main()
        return said.getvalue()

    def refused(self, words, *arguments):
        with self.assertRaisesRegex(SystemExit, words):
            self.run_tool(*arguments)
        self.assertFalse(self.out.exists() and list(self.out.iterdir()), "nothing is left behind")

    def test_packages_and_catalogue(self):
        said = self.run_tool("--windows", self.windows(), "--android", self.android())
        self.assertIn("没有 macOS 版", said)
        latest = json.loads((self.out / "latest.json").read_text("utf-8"))
        self.assertEqual(latest["version"], VERSION)
        self.assertRegex(latest["released"], r"^\d{4}-\d\d-\d\d$")
        self.assertEqual(list(latest["packages"]), ["windows", "android"])
        for package in latest["packages"].values():
            data = (self.out / package["file"]).read_bytes()
            self.assertEqual((package["bytes"], package["sha256"]), (len(data), hashlib.sha256(data).hexdigest()))
        windows, android = latest["packages"]["windows"], latest["packages"]["android"]
        self.assertEqual((windows["file"], windows["arch"], windows["requires"]), (f"KartSim-{VERSION}-Windows-x64.zip", "x64", "Windows 10"))
        self.assertEqual((android["file"], android["arch"]), (f"KartSim-{VERSION}-Android-arm64.apk", "arm64-v8a"))
        with zipfile.ZipFile(self.out / windows["file"]) as package:
            names = package.namelist()
        self.assertIn(f"KartSim-{VERSION}/KartClient.exe", names)
        self.assertFalse([name for name in names if "DoNotShip" in name])
        self.assertEqual({path.name for path in self.out.iterdir()}, {"latest.json", windows["file"], android["file"]})

    def test_other_versions_stay_unless_cleaned(self):
        self.out.mkdir()
        for name in ("KartSim-0.9-Windows-x64.zip", "KartSim-0.9-macOS-arm64.zip", "notes.zip"):
            (self.out / name).write_bytes(b"old")
        folder = self.windows()
        self.run_tool("--windows", folder)
        self.assertTrue((self.out / "KartSim-0.9-Windows-x64.zip").exists())
        self.run_tool("--windows", folder, "--clean")
        self.assertEqual({path.name for path in self.out.iterdir()}, {"latest.json", "notes.zip", f"KartSim-{VERSION}-Windows-x64.zip"})

    def test_ios_and_split_desktop_assemblies(self):
        folder = self.windows()
        code = folder / "KartClient_Data/Managed"
        (code / "Assembly-CSharp.dll").rename(code / "Kart.Base.dll")
        self.refused("Kart.Game.dll", "--windows", folder)
        (code / "Kart.Game.dll").write_bytes(texts("游戏"))
        source = self.ios()
        self.run_tool("--ios", source, "--windows", folder)
        ios = json.loads((self.out / "latest.json").read_bytes())["packages"]["ios"]
        self.assertNotIn("signing", ios)
        self.assertEqual(ios["requires"], "iOS 15.0")
        self.assertEqual(ios["file"], f"KartSim-{VERSION}-iOS-arm64.ipa")
        self.assertEqual(source.read_bytes(), (self.out / ios["file"]).read_bytes())

    def test_unsigned_ios_requires_explicit_consent_and_marks_only_ios(self):
        source = self.unsigned_ios()
        self.refused("签名", "--ios", source)
        self.refused("没有 ", "--unsigned-ios")
        result = self.run_tool("--ios", source, "--unsigned-ios", "--windows", self.windows())
        self.assertIn("用户自行签名", result)
        packages = json.loads((self.out / "latest.json").read_bytes())["packages"]
        self.assertNotIn("signing", packages["windows"])
        ios = packages["ios"]
        self.assertEqual(ios["signing"], "user")
        self.assertEqual(ios["sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertEqual(source.read_bytes(), (self.out / ios["file"]).read_bytes())

    def test_unsigned_ios_rejects_signed_or_wrong_platform(self):
        self.refused("未签名", "--unsigned-ios", "--ios", self.ios())
        for message, args in [
            ("签名", {"files": {"embedded.mobileprovision": b"test"}}),
            ("签名", {"files": {"KartClient": macho(signed=True)}}),
            ("签名", {"files": {"Frameworks/UnityFramework.framework/UnityFramework": macho(kind=6, signed=True)}}),
            ("模拟器", {"info": {"CFBundleSupportedPlatforms": ["iPhoneSimulator"]}}),
            ("模拟器", {"files": {"KartClient": macho(platform=7)}}),
            ("arm64", {"files": {"KartClient": macho(cpu=0x01000007)}}),
            ("主程序", {"omit": "KartClient"}),
            ("程序不完整", {"files": {"KartClient": b"invalid"}}),
            ("开发版", {"files": {"Data/boot.config": "player-connection-mode=Listen\n" + BOOT}}),
        ]:
            with self.subTest(args=args):
                self.refused(message, "--unsigned-ios", "--ios", self.unsigned_ios(**args))

    def test_unsigned_ios_requires_complete_base_and_secure_network(self):
        for message, args in [
            ("基础包信息", {"omit": "Data/Raw/base.json"}),
            ("基础包信息", {"files": {"Data/Raw/base.json": "not JSON"}}),
            ("基础包信息", {"base": {"serial": 0}}),
            ("基础包信息", {"base": {"version": VERSION + ".2"}}),
            ("AOT", {"omit": "Data/Raw/aot/Kart.Base.dll.bytes"}),
            ("传输", {"info": {"NSAppTransportSecurity": {"NSAllowsArbitraryLoads": True}}}),
            ("传输", {"info": {"NSAppTransportSecurity": {
                "NSExceptionDomains": {"example.org": {"NSExceptionAllowsInsecureHTTPLoads": True}}}}}),
        ]:
            with self.subTest(args=args):
                self.refused(message, "--unsigned-ios", "--ios", self.unsigned_ios(**args))

    def test_base_version_from_isolated_build(self):
        version = VERSION + ".12"
        stamp = json.dumps({"version": version})
        folder = self.windows(version=version)
        data = folder / "KartClient_Data/StreamingAssets"
        data.mkdir()
        (data / "base.json").write_text(stamp, "utf-8")
        apk = self.android()
        with zipfile.ZipFile(apk, "a") as archive:
            archive.writestr("assets/base.json", stamp)
        self.run_tool("--windows", folder, "--android", apk)
        self.assertEqual(json.loads((self.out / "latest.json").read_bytes())["version"], version)

    def test_refusals(self):
        development = "player-connection-mode=Listen\n" + BOOT
        self.refused("开发版", "--windows", self.windows(boot=development))
        self.refused("开发版", "--android", self.android(boot=development))
        self.refused("开发版", "--ios", self.ios(boot=development))
        self.refused("模拟器", "--ios", self.ios(platform="iPhoneSimulator"))
        self.refused("签名", "--ios", self.ios(signed=False))
        self.refused("不是 https", "--windows", self.windows(server="http://192.168.1.5:8788"))
        self.refused("不是用现在的版本号", "--windows", self.windows(version="0.0.1"))
        self.refused("没有 ", "--macos", self.root / "missing.app")
        self.refused("还没有打好的包")

    def test_all_platforms_have_one_version(self):
        apps = [release.App(platform, self.root, version, "arm64", "") for platform, version in (("macos", "1.0"), ("android", "1.1"))]
        with self.assertRaisesRegex(SystemExit, "macOS 1.0，Android 1.1"):
            release.release(apps, self.out, "2026-01-01")

    def test_a_failure_keeps_the_last_release(self):
        self.run_tool("--windows", self.windows())
        before = {path.name: path.read_bytes() for path in self.out.iterdir()}
        with mock.patch.dict(release.PACKERS, windows=lambda app, target: (target.write_bytes(b"half"), release.stop("full"))):
            with self.assertRaises(SystemExit):
                self.run_tool("--windows", self.windows())
        self.assertEqual({path.name: path.read_bytes() for path in self.out.iterdir()}, before)


if __name__ == "__main__":
    unittest.main()
