"""Exercise the four-platform publisher with tiny builds. Run python3 tests/test_update.py."""
from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import update  # noqa: E402
import serve_content  # noqa: E402


class UpdateFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.key = Path(tmp.name) / "sign.pem"
        with contextlib.redirect_stdout(io.StringIO()):
            update.keygen(cls.key)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = self.root / "client"
        self.out = self.root / "staging"
        active = patch.object(update, "CLIENT", self.client)
        active.start()
        self.addCleanup(active.stop)
        self.run_tool("export-key", "--key", self.key)
        self.put("native/build.py", b"import sys\nassert sys.argv[1:] == ['check', 'wasm']\n")
        self.put("native/kartclient.wasm", b"\0asm\1\0\0\0world")
        self.write_dlls(101)
        for name in update.FIRST:
            self.put("Game/" + name, b"{}")
        self.put("Game/social.json", b"{}")
        self.put("Game/locale-cards.pak", b"{}")
        track = self.pack("tracks/test.kpk")
        track.update(id="test", bundled=True)
        self.track = track
        self.put("Game/catalog.json", update.encode({"tracks": [track], "itemTracks": [
            dict(self.pack("items/tracks/test.kpk"), id="test")]}))
        self.put("Game/myroom.json", update.encode({"rooms": [], "walk": self.pack("rooms/walk.kpk")}))
        self.voice = update.digest(b"voice")
        self.put("Content/music/voice-" + self.voice[:16] + ".ogg", b"voice")
        self.put("Game/music/songs.json", update.encode({"songs": [], "voices": {"a": "5 " + self.voice[:16]}}))
        self.put("Unity/DesktopOnly/webui/webui.json", b"{}")
        self.put("Unity/DesktopOnly/webui/ui/top/1@zz.png", b"sprite")
        for language in ("en", "ko"):
            self.put(f"Unity/DesktopOnly/webui/{language}/solo/settings0.png", language.encode())

    def put(self, relative, data):
        dest = self.client / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return dest

    def pack(self, name):
        data = name.encode()
        self.put("Content/" + name, data)
        return {"hash": update.digest(data), "bytes": len(data)}

    def write_dlls(self, serial, mode="release"):
        for name in update.SYSTEMS:
            dest = "Builds/code/" + name
            self.put(dest + "/source.txt", update.digest(b"source").encode())
            self.put(dest + "/serial.txt", str(serial).encode())
            self.put(dest + "/profile.txt", f"6000.7.1f1 {mode}".encode())
            self.put(dest + "/Kart.Game.dll", f"MZ{name} Kart.Game.U{serial}\0".encode())
            self.put("Builds/art/" + name, b"UnityFS\0" + name.encode())

    def run_tool(self, *args):
        with patch.object(sys, "argv", ["update.py", *map(str, args)]), contextlib.redirect_stdout(io.StringIO()) as out:
            update.main()
        return out.getvalue()

    def publish(self, serial=101, *extra):
        self.run_tool("publish", "--out", self.out, "--key", self.key, "--version", "1.1", "--notes", "更新测试",
                      "--serial", serial, "--base", "1", "--content", self.client / "Content", *extra)
        return update.verified((self.out / "latest").read_bytes(), update.trusted_key())

    def blob(self, row):
        return update.blob(self.out, row["hash"])

    def verify(self):
        return self.run_tool("verify", "--out", self.out)


class Publish(UpdateFixture):
    def test_drift_images_are_signed_and_updated_individually(self):
        self.put("Unity/Assets/Scripts/DriftLoading.cs", b"// Hot loading screen")
        folder = "Unity/Assets/Base/Resources/Boot/"
        names = ("Kart", "Circuit", "Racer", "Wordmark")
        prefix = b"\x89PNG\r\n\x1a\n"
        for name in names:
            self.put(folder + name + ".png", prefix + name.encode())

        def images(doc):
            return {f["name"]: f for f in doc["files"] if f["name"].startswith("drift/")}

        old = images(self.publish())
        self.assertEqual(set(old), {"drift/" + n + ".png" for n in names})
        self.assertTrue(all(row["start"] for row in old.values()))
        self.assertEqual(self.blob(old["drift/Kart.png"]).read_bytes(), prefix + b"Kart")
        self.write_dlls(102)
        self.put(folder + "Kart.png", prefix + b"New kart")
        new = images(self.publish(102))
        self.assertEqual([key for key in old if old[key] != new[key]], ["drift/Kart.png"])
        self.verify()

    def test_missing_drift_image_blocks_publication(self):
        self.put("Unity/Assets/Scripts/DriftLoading.cs", b"// Hot loading screen")
        with self.assertRaisesRegex(ValueError, "Kart.png"):
            self.publish()
        self.assertFalse((self.out / "latest").exists())

    def test_profile_gate_before_any_publish_writes(self):
        path = self.client / "Builds/code/ios/profile.txt"
        path.unlink()
        for profile in (None, "6000.6.7f1 release", "6000.7.1f1 release\nextra", "6000.7.1f1 development"):
            with self.subTest(profile=profile):
                if profile is not None:
                    path.write_text(profile)
                with self.assertRaisesRegex(ValueError, "ios 的 profile.txt"):
                    self.publish()
        with self.assertRaisesRegex(ValueError, "macos 的 profile.txt"):
            self.publish(101, "--development")
        self.write_dlls(101, mode="development")
        with self.assertRaisesRegex(ValueError, "6000.7.1f1 release"):
            self.publish()
        self.assertFalse((self.out / "latest").exists())
        self.assertFalse((self.out / "files").exists())
        self.publish(101, "--development")
        self.verify()

    def test_missing_localized_settings(self):
        (self.client / "Unity/DesktopOnly/webui/ko/solo/settings0.png").unlink()
        with self.assertRaisesRegex(ValueError, "webui_languages.py"):
            self.publish()

    def test_four_systems_and_indirect_assets(self):
        doc = self.publish()
        self.assertEqual(doc["notes"], "更新测试")
        self.assertEqual(set(doc["systems"]), set(update.SYSTEMS))
        mac = doc["systems"]["macos"]
        self.assertEqual(mac["folders"], doc["systems"]["windows"]["folders"])
        for mobile in ("android", "ios"):
            self.assertFalse(doc["systems"][mobile]["folders"])
        zips = {row["name"]: self.blob(row) for row in mac["folders"]}
        with zipfile.ZipFile(zips["webui/."]) as folder:
            self.assertEqual(folder.namelist(), ["webui.json"])
        with zipfile.ZipFile(zips["webui/ui"]) as folder:
            self.assertEqual(folder.read("top/1@zz.png"), b"sprite")
        for language in ("en", "ko"):
            with zipfile.ZipFile(zips["webui/" + language]) as folder:
                self.assertEqual(folder.read("solo/settings0.png"), language.encode())
        files = {entry["name"]: entry for entry in doc["files"]}
        self.assertTrue(files["catalog.json"]["start"])
        self.assertTrue(files["languages.json"]["start"])
        self.assertTrue(files["locale-ui.pak"]["start"])
        self.assertFalse(files["locale-cards.pak"]["start"])
        self.assertFalse(files["social.json"]["start"])
        self.assertFalse(json.loads(self.blob(files["catalog.json"]).read_bytes())["tracks"][0]["bundled"])
        self.assertTrue(json.loads((self.client / "Game/catalog.json").read_bytes())["tracks"][0]["bundled"])
        self.assertEqual(json.loads(self.blob(files["music/songs.json"]).read_bytes())["voices"]["a"], "5 " + self.voice)
        self.assertNotIn(b"PRIVATE KEY", (self.client / update.KEY_CS).read_bytes())
        self.verify()
        self.blob(self.track).unlink()
        with self.assertRaises(FileNotFoundError):
            self.verify()

    def test_key_lifecycle(self):
        with self.assertRaisesRegex(ValueError, "已存在"):
            self.run_tool("keygen", "--key", self.key)
        if os.name != "nt":
            self.assertEqual(self.key.stat().st_mode & 0o077, 0)
        checkout = self.root / "repository"
        (checkout / ".git").mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "仓库以外"):
            self.run_tool("keygen", "--key", checkout / "sign.pem")
        with patch.object(update, "private_key", return_value=update.rsa.generate_private_key(65537, 3072)):
            with self.assertRaisesRegex(ValueError, "不匹配"):
                self.publish()
        self.assertFalse((self.out / "latest").exists())

    def test_tamper_rejected(self):
        doc = self.publish()
        latest = self.out / "latest"
        signed = latest.read_bytes()
        latest.write_bytes(signed.replace(b'"serial":101', b'"serial":102'))
        with self.assertRaisesRegex(ValueError, "签名"):
            self.verify()
        latest.write_bytes(signed)
        self.blob(doc["systems"]["ios"]["code"]).write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "损坏"):
            self.verify()

    def test_atomic_publish_and_reuse(self):
        old = self.publish()
        before = (self.out / "latest").read_bytes()
        folders = {row["name"]: row for row in old["systems"]["windows"]["folders"]}
        stable = self.blob(folders["webui/."])
        written = stable.stat().st_mtime_ns
        with self.assertRaisesRegex(ValueError, "序号必须大于"):
            self.publish()
        with self.assertRaisesRegex(ValueError, "缺少上次"):
            self.publish(102, "--systems", "ios")
        with self.assertRaisesRegex(ValueError, "程序集"):
            self.publish(102)
        self.write_dlls(102)
        (self.client / "Game/cards.pak").unlink()
        with self.assertRaisesRegex(ValueError, "缺少启动资源"):
            self.publish(102)
        self.assertEqual(before, (self.out / "latest").read_bytes())
        self.put("Game/cards.pak", b"new")
        self.put("Unity/DesktopOnly/webui/ui/top/1@zz.png", b"other sprite")
        result = self.publish(102)
        self.assertEqual(stable.stat().st_mtime_ns, written)
        current = {row["name"]: row for row in result["systems"]["windows"]["folders"]}
        self.assertEqual(current.keys(), folders.keys())
        self.assertEqual({name for name in current if current[name] != folders[name]}, {"webui/ui"})
        update.verify(update.Store(self.out), old)
        self.verify()

    def test_input_not_matching_catalogue(self):
        self.put("Content/tracks/test.kpk", b"stale")
        with self.assertRaisesRegex(ValueError, "重新导出"):
            self.publish()
        self.assertFalse((self.out / "latest").exists())

    def test_activate_on_separate_host_without_private_key(self):
        target = self.root / "server"
        manifest = self.out / "latest"
        args = ("activate", "--out", target, "--manifest", manifest)
        self.publish()
        shutil.copytree(self.out / "files", target / "files")
        with patch.object(update, "private_key", side_effect=AssertionError("Only public key needed")):
            self.run_tool(*args)
        first = (target / "latest").read_bytes()
        self.assertEqual(first, manifest.read_bytes())
        with self.assertRaisesRegex(ValueError, "序号必须大于"):
            self.run_tool(*args)
        self.write_dlls(102)
        self.publish(102)
        with self.assertRaises(FileNotFoundError):
            self.run_tool(*args)
        self.assertEqual(first, (target / "latest").read_bytes())
        shutil.copytree(self.out / "files", target / "files", dirs_exist_ok=True)
        self.run_tool(*args)
        self.assertEqual((target / "latest").read_bytes(), manifest.read_bytes())

    def test_test_server(self):
        self.publish()
        handler = serve_content.handler(urlsplit("http://127.0.0.1"), self.out)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                def get(path, **headers):
                    with contextlib.closing(http.client.HTTPConnection(*httpd.server_address, timeout=2)) as conn:
                        conn.request("GET", "/kart-client/" + path, headers=headers)
                        response = conn.getresponse()
                        return response.status, response.read(), response.headers
                status, body, headers = get("latest")
                self.assertEqual((status, body), (200, (self.out / "latest").read_bytes()))
                self.assertEqual(headers["Cache-Control"], "no-store")
                file = self.blob(self.track).relative_to(self.out).as_posix()
                status, body, headers = get(file, Range="bytes=3-")
                self.assertEqual((status, body), (206, self.blob(self.track).read_bytes()[3:]))
                self.assertEqual(headers["Content-Range"], "bytes 3-14/15")
                self.assertEqual(get(file, Range="bytes=10000-")[0], 416)
                self.assertEqual(get("files/../latest")[0], 404)
            finally:
                httpd.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
