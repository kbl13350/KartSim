"""AI page builds must retain the error cause and only cache successful output. No Node installation required."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import live


class LiveBuildTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client = self.root / "client"
        self.client.mkdir()
        self.page = self.client / "dist-ai"
        self.page.mkdir()
        self.sources = self.root / "sources"
        self.sources.mkdir()
        (self.sources / "config.ts").write_text("first build", "utf-8")
        for name, value in [("HERE", self.root), ("CLIENT", self.client), ("PAGE", self.page),
                            ("PAGE_SOURCES", ["config.ts"]), ("source_file", lambda name: self.sources / name)]:
            self.enterContext(patch.object(live, name, value))
        self.enterContext(patch("builtins.print"))

    def test_long_failure_keeps_root_cause_and_full_log(self):
        cause = "Cannot resolve entry module audio-worker.js"
        result = SimpleNamespace(returncode=1, stdout="bundling...\n", stderr=cause + "\n" + "stack frame\n" * 200)
        with patch.object(live.subprocess, "run", return_value=result):
            with self.assertRaises(SystemExit) as error:
                live.build(False)
        self.assertIn(cause, str(error.exception))
        self.assertEqual((self.root / "ai-build.log").read_text("utf-8"), result.stdout + result.stderr)
        self.assertFalse((self.page / "ai-build.json").exists())

    def test_success_is_cached_and_configuration_changes_rebuild(self):
        calls = []

        def bundle(*args, **kwargs):
            calls.append(kwargs)
            (self.page / "index.html").write_text("built", "utf-8")
            return SimpleNamespace(returncode=0, stdout="built successfully", stderr="")

        with patch.object(live.subprocess, "run", side_effect=bundle):
            self.assertTrue(live.build(False))
            self.assertFalse(live.build(False))
            (self.sources / "config.ts").write_text("fixed worker resolution", "utf-8")
            self.assertTrue(live.build(False))
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["env"]["VITE_MULTIPLAYER_SAME_ORIGIN"], "1")
        self.assertEqual(json.loads((self.page / "ai-build.json").read_text("utf-8"))["sources"], live.page_sources_digest())

    def test_exit_zero_without_html_is_still_a_failure(self):
        result = SimpleNamespace(returncode=0, stdout="no output page", stderr="")
        with patch.object(live.subprocess, "run", return_value=result):
            with self.assertRaises(SystemExit):
                live.build(False)
        self.assertFalse((self.page / "ai-build.json").exists())

    def test_upstream_patch_changes_invalidate_page_cache(self):
        upstream = self.root / "upstream"
        upstream.mkdir()
        patch_file = upstream / "phase.patch"
        patch_file.write_text("original phase", "utf-8")
        with patch.object(live.config, "WEBCLONE", self.root):
            before = live.page_sources_digest()
            patch_file.write_text("fixed phase", "utf-8")
            self.assertNotEqual(before, live.page_sources_digest())


if __name__ == "__main__":
    unittest.main()
