import http.client
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import upstream_src

PATCH = """diff --git a/client/a.txt b/client/a.txt
--- a/client/a.txt
+++ b/client/a.txt
@@ -1,3 +1,3 @@
 one
-two
+TWO
 three
"""


class GitTreeTest(unittest.TestCase):
    def test_matches_git_for_a_small_folder(self):
        # git write-tree of a folder holding a = "hi\n" and d/b = "x"
        files = {"a": ("100644", b"hi\n"), "d/b": ("100644", b"x")}
        self.assertEqual(upstream_src.git_tree(files), "f0503869cc8406330cc18e0cc5bacc45a06a5274")
        self.assertEqual(upstream_src.git_tree({}), "4b825dc642cb6eb9a060e54bf8d69288fbee4904")

    def test_reads_only_the_client_folder_of_an_archive(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("KartSim-abc/client/src/x.ts", "x")
            archive.writestr("KartSim-abc/server/y.go", "y")
        with zipfile.ZipFile(data) as archive:
            self.assertEqual(upstream_src.client_files(archive), {"src/x.ts": ("100644", b"x")})


class PatchTest(unittest.TestCase):
    def run_patch(self, content, check_only=False):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "client" / "a.txt"
            target.parent.mkdir()
            target.write_bytes(content)
            state = upstream_src.apply_patch(Path(folder), PATCH, check_only)
            return state, target.read_bytes()

    def test_applies_and_keeps_crlf(self):
        self.assertEqual(self.run_patch(b"one\r\ntwo\r\nthree\r\n"), ("done", b"one\r\nTWO\r\nthree\r\n"))

    def test_applies_lf(self):
        self.assertEqual(self.run_patch(b"zero\none\ntwo\nthree\n"), ("done", b"zero\none\nTWO\nthree\n"))

    def test_recognises_an_applied_patch(self):
        self.assertEqual(self.run_patch(b"one\nTWO\nthree\n"), ("applied", b"one\nTWO\nthree\n"))

    def test_check_only_changes_nothing(self):
        self.assertEqual(self.run_patch(b"one\ntwo\nthree\n", check_only=True), ("missing", b"one\ntwo\nthree\n"))

    def test_reports_a_conflict(self):
        self.assertEqual(self.run_patch(b"one\nzwei\nthree\n")[0], "conflict")



class RepositoryTest(unittest.TestCase):
    """Inside a KartSim checkout the sources are a build copy of that checkout's own client folder."""

    def checkout(self, folder):
        client = Path(folder) / "KartSim" / "client"
        for path, content in {"package.json": "{}", "package-lock.json": "{}", "src/physics/a.ts": "one",
                              "src/timeattack/b.ts": "two", "tools/run.sh": "#!/bin/sh\n"}.items():
            (client / path).parent.mkdir(parents=True, exist_ok=True)
            (client / path).write_text(content, "utf-8")
        for built in ("node_modules/esbuild/package.json", "dist/index.html", ".vite/deps.json", "npm-debug.log", ".DS_Store",
                      "site/index.html", "site/site/film.mp4"):  # the last two: the official site, not the game
            (client / built).parent.mkdir(parents=True, exist_ok=True)
            (client / built).write_text("built", "utf-8")
        project = Path(folder) / "KartSim" / "kart-train"
        project.mkdir()
        return client, project, project / "webclone" / "KartSim-src"

    def test_finds_the_surrounding_checkout_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as folder:
            client, project, _ = self.checkout(folder)
            self.assertEqual(upstream_src.repository(project), client)
            alone = Path(folder) / "elsewhere" / "KartSim-Train"
            (alone.parent / "client").mkdir(parents=True)  # some other project's folder of that name
            alone.mkdir()
            self.assertIsNone(upstream_src.repository(alone))

    def test_copies_the_sources_and_not_what_was_installed_or_built(self):
        with tempfile.TemporaryDirectory() as folder:
            client, _, src = self.checkout(folder)
            self.assertFalse(upstream_src.present(src, client))
            mark, written, removed = upstream_src.sync(client, src)
            copied = sorted(path.relative_to(src / "client").as_posix() for path in (src / "client").rglob("*") if path.is_file())
            self.assertEqual(copied, ["package-lock.json", "package.json", "src/physics/a.ts", "src/timeattack/b.ts", "tools/run.sh"])
            self.assertEqual((written, removed), (5, 0))
            self.assertEqual(mark, upstream_src.fingerprint(client))
            self.assertTrue(upstream_src.present(src, client))
            self.assertFalse(upstream_src.present(src), "a build copy is not the stand-alone package's pinned download")

    def test_a_change_in_the_checkout_reaches_the_copy_and_clears_what_was_built_from_the_old_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            client, _, src = self.checkout(folder)
            upstream_src.sync(client, src)
            copy = src / "client"
            # What setup and the trainer leave in the copy: packages, copied bench sources, bundles, the AI page, a patch.
            for made in ("node_modules/esbuild/package.json", "env-server.mjs", "kartenv.ts", "village_R01-track.1s", "dist-ai/index.html"):
                (copy / made).parent.mkdir(parents=True, exist_ok=True)
                (copy / made).write_text("made", "utf-8")
            (copy / "src/timeattack/b.ts").write_text("two, patched", "utf-8")
            self.assertTrue(upstream_src.present(src, client), "patching and building in the copy does not make it stale")

            (client / "src/physics/a.ts").write_text("one, changed", "utf-8")
            (client / "tools/run.sh").unlink()
            self.assertFalse(upstream_src.present(src, client))
            mark, written, removed = upstream_src.sync(client, src)
            self.assertEqual((copy / "src/physics/a.ts").read_text("utf-8"), "one, changed")
            self.assertEqual((copy / "src/timeattack/b.ts").read_text("utf-8"), "two", "patches are applied again by setup")
            self.assertEqual((written, removed), (2, 1))
            self.assertFalse((copy / "tools/run.sh").exists())
            for gone in ("env-server.mjs", "kartenv.ts", "village_R01-track.1s", "dist-ai"):
                self.assertFalse((copy / gone).exists(), gone)
            self.assertTrue((copy / "node_modules/esbuild/package.json").is_file(), "installed packages stay")
            self.assertTrue(upstream_src.present(src, client))
            self.assertEqual(mark, upstream_src.fingerprint(client))

    def test_an_unchanged_checkout_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            client, _, src = self.checkout(folder)
            upstream_src.sync(client, src)
            (src / "client" / "env-server.mjs").write_text("made", "utf-8")
            (src / upstream_src.MARK).unlink()  # a lost mark alone: the copy is compared, not rebuilt
            self.assertEqual(upstream_src.sync(client, src)[1:], (0, 0))
            self.assertTrue((src / "client" / "env-server.mjs").is_file())


class FetchTest(unittest.TestCase):
    def test_rejects_an_archive_of_another_version(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "wrong.zip"
            with zipfile.ZipFile(archive, "w") as out:
                out.writestr("KartSim-x/client/a.txt", "other")
            with self.assertRaises(ValueError):
                upstream_src.unpack(archive, Path(folder) / "src")
            self.assertFalse((Path(folder) / "src" / "client").exists())

    def test_a_dropped_connection_keeps_what_arrived_and_is_an_oserror(self):
        class Dropping:
            status, headers = 200, {"Content-Length": "8"}

            def __init__(self):
                self.chunks = [b"half"]

            def read(self, size):
                if self.chunks:
                    return self.chunks.pop()
                raise http.client.IncompleteRead(b"", 4)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with tempfile.TemporaryDirectory() as folder, patch.object(upstream_src, "_open", return_value=Dropping()), \
                patch("builtins.print"):
            target = Path(folder) / "archive.zip"
            with self.assertRaises(OSError) as raised:
                upstream_src.download("https://example.invalid/a.zip", target)
            self.assertIn("连接中断", str(raised.exception))
            self.assertEqual(target.with_name("archive.zip.part").read_bytes(), b"half")
            self.assertFalse(target.exists())

    def test_fetch_resumes_one_source_while_it_gets_further(self):
        with tempfile.TemporaryDirectory() as folder:
            src, cache, calls = Path(folder) / "src", Path(folder) / "cache", []

            def download(url, target, say=print):
                calls.append(url)
                part = target.with_name(target.name + ".part")
                with part.open("ab") as out:
                    out.write(b"x")
                if len(calls) < 3:
                    raise OSError("连接中断（IncompleteRead）")
                part.replace(target)

            with patch.object(upstream_src, "ranked", lambda sources, say: sources), \
                    patch.object(upstream_src, "download", download), \
                    patch.object(upstream_src, "unpack") as unpack:
                upstream_src.fetch(src, cache, say=lambda text: None, sources=["https://one.invalid/a", "https://two.invalid/a"])
            self.assertEqual(calls, ["https://one.invalid/a"] * 3, "the first source was resumed, not abandoned")
            unpack.assert_called_once()

    def test_fetch_moves_on_when_a_source_gets_nowhere(self):
        with tempfile.TemporaryDirectory() as folder:
            calls = []

            def download(url, target, say=print):
                calls.append(url)
                if "one" in url:
                    raise OSError("timed out")
                target.write_bytes(b"zip")

            with patch.object(upstream_src, "ranked", lambda sources, say: sources), \
                    patch.object(upstream_src, "download", download), patch.object(upstream_src, "unpack"):
                upstream_src.fetch(Path(folder) / "src", Path(folder) / "cache", say=lambda text: None,
                                   sources=["https://one.invalid/a", "https://two.invalid/a"])
            self.assertEqual(calls, ["https://one.invalid/a", "https://two.invalid/a"])


if __name__ == "__main__":
    unittest.main()
