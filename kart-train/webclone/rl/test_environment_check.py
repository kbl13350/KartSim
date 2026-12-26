import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import environment_check


class EnvironmentCheckTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.setup = SimpleNamespace(
            upstream_src=SimpleNamespace(COMMIT="abcdef123456", present=lambda src: True,
                                         apply_patch=lambda *args, **kwargs: "applied"),
            PLACED={}, MANIFEST=self.root / "manifest.json", SITE=self.root / "site")
        self.setup.MANIFEST.write_text('{"files": []}', "utf-8")
        self.setup.SITE.mkdir()
        (self.setup.SITE / "__p3553").mkdir()
        for name in ("index.html", "__p3553/archive-index", "__p3553/resources"):
            (self.setup.SITE / name).touch()
        (self.root / ".venv" / "Scripts").mkdir(parents=True)
        (self.root / ".venv" / "Scripts" / "python.exe").touch()
        self.setup.PLACED = {"result_r01.ksv": self.root / "source.ksv"}
        self.setup.PLACED["result_r01.ksv"].write_text("expected", "utf-8")
        client = self.root / "webclone" / "KartSim-src" / "client"
        client.mkdir(parents=True)
        (client / "result_r01.ksv").write_text("expected", "utf-8")

    def collect(self, *, listening=lambda port: True, free=20 * 1073741824):
        return environment_check.collect(
            self.root, self.setup, listening, lambda: str(self.root / "webclone" / "farm"), lambda: True,
            disk_usage=lambda path: SimpleNamespace(free=free),
            setup_output="[好] mock setup")

    def test_missing_placed_file_is_reported(self):
        (self.root / "webclone" / "KartSim-src" / "client" / "result_r01.ksv").unlink()
        result = self.collect()
        placed = next(row for row in result["items"] if row["name"] == "安装文件")
        self.assertEqual(placed["status"], "bad")
        self.assertIn("result_r01.ksv", placed["detail"])
        self.assertTrue(placed["fix"])

    def test_a_page_that_is_not_the_games_is_reported(self):
        self.setup.page_ok = lambda path: path.name != "index.html"
        mirror = next(row for row in self.collect()["items"] if row["name"] == "资源镜像")
        self.assertEqual(mirror["status"], "bad")
        self.assertIn("网页文件 1", mirror["detail"])
        self.assertTrue(mirror["fix"])

    def test_occupied_port_is_reported(self):
        result = self.collect(listening=lambda port: port == 8892)
        port = next(row for row in result["items"] if row["name"] == "端口 8892")
        self.assertEqual(port["status"], "warn")
        self.assertIn("已被占用", port["detail"])

    def test_low_disk_is_missing(self):
        result = self.collect(free=int(1.5 * 1073741824))
        disk = next(row for row in result["items"] if row["name"] == "磁盘剩余空间")
        self.assertEqual(disk["status"], "bad")

    def test_check_continues_when_one_source_is_missing(self):
        self.setup.MANIFEST.unlink()
        result = self.collect()
        self.assertEqual(next(row for row in result["items"] if row["name"] == "资源镜像")["status"], "bad")
        self.assertTrue(any(row["name"] == "本机 worker" for row in result["items"]))
        self.assertEqual(result["setup"], "[好] mock setup")


if __name__ == "__main__":
    unittest.main()
