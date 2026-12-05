"""Launcher checks: bytes of the Windows launchers, and what the macOS / Linux ones find."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parent.parent


class LauncherTest(unittest.TestCase):
    def test_windows_launchers_keep_crlf_and_have_no_utf8_bom(self):
        for name in ("start.bat", "setup.bat"):
            raw = (ROOT / name).read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), name)
            self.assertTrue(raw.isascii(), f"{name}: keep localized output in Python, outside cmd parsing")
            self.assertIn(b"\r\n", raw, name)
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), name)

    def test_unix_launchers_keep_lf_and_share_one_tool_finder(self):
        for name in ("start.command", "setup.command", "webclone/unix_tools.sh"):
            raw = (ROOT / name).read_bytes()
            self.assertNotIn(b"\r", raw, f"{name}: a CRLF makes sh fail on its first line")
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), name)
        for name in ("start.command", "setup.command"):
            text = (ROOT / name).read_text("utf-8")
            self.assertTrue(text.startswith("#!/bin/sh\n"), name)
            self.assertIn(". webclone/unix_tools.sh", text, name)
            self.assertIn('"$KART_PYTHON" webclone/setup_env.py', text, f"{name}: setup runs on the Python the finder chose")
            self.assertNotIn("python3 webclone", text, f"{name}: a bare python3 is Apple's 3.9 on many Macs")


@unittest.skipIf(os.name == "nt" or not shutil.which("sh"), "needs a POSIX shell")
class UnixToolsTest(unittest.TestCase):
    """webclone/unix_tools.sh against a PATH of stand-in programs."""

    def setUp(self):
        self.bin = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def program(self, name, script):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + script + "\n", "utf-8")
        path.chmod(0o755)

    def sh(self, script):
        # KART_TOOL_DIRS empty: the Homebrew and python.org folders of this computer stay out of the search
        result = subprocess.run(["sh", "-c", f'. "{ROOT / "webclone" / "unix_tools.sh"}"; {script}'],
                                capture_output=True, text=True, stdin=subprocess.DEVNULL,
                                env={"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.bin), "KART_TOOL_DIRS": ""})
        return result.returncode, result.stdout

    def test_scripts_parse(self):
        for name in ("start.command", "setup.command", "webclone/unix_tools.sh"):
            self.assertEqual(subprocess.run(["sh", "-n", str(ROOT / name)]).returncode, 0, name)

    def test_a_versioned_python_is_preferred_over_an_old_python3(self):
        self.program("python3", "exit 1")  # too old: the version check fails
        self.program("python3.11", "exit 0")
        code, out = self.sh('kart_find_python && echo "$KART_PYTHON"')
        self.assertEqual((code, out.strip()), (0, str(self.bin / "python3.11")))

    def test_python_3_12_is_tried_first(self):
        for name in ("python3", "python3.10", "python3.12", "python3.13"):
            self.program(name, "exit 0")
        self.assertEqual(self.sh('kart_find_python && echo "$KART_PYTHON"')[1].strip(), str(self.bin / "python3.12"))

    def test_node_must_be_22_or_newer_and_come_with_npm(self):
        self.program("node", "echo v20.11.0")
        self.program("npm", "echo 10")
        self.assertNotEqual(self.sh("kart_node_ok")[0], 0, "node 20 is too old")
        self.program("node", "echo v22.3.0")
        self.assertEqual(self.sh("kart_node_ok")[0], 0)
        (self.bin / "npm").unlink()
        self.assertNotEqual(self.sh("kart_node_ok")[0], 0, "npm is needed too")


if __name__ == "__main__":
    unittest.main()
