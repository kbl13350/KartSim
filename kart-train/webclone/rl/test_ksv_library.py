"""KSV library discovery, indexing, upload and merge selection."""
import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ksv_library


def inspected(track, player, kart, best):
    return {
        "trackName": track, "playerName": player, "playerCount": 1,
        "recordCount": 1, "kart": kart, "character": 1, "bestTimeMs": best,
        "stamps": 120, "movingIndex": 1, "lastTime": 900,
        "participants": [{"name": player, "startSlot": 0, "kart": kart, "character": 1}],
    }


class KsvLibraryTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "library"
        self.enterContext(patch.object(ksv_library, "FOLDER", self.folder))
        self.enterContext(patch.object(ksv_library, "INDEX", self.folder / ".index.json"))
        self.files = {
            b"a": inspected("beach_R04", "Alice", 1587, 62000),
            b"b": inspected("beach_R04", "Bob", 1636, 61000),
            b"same-name": inspected("beach_R04", "Alice", 1587, 63000),
            b"other": inspected("sword_R02", "Cara", 1493, 55000),
        }

        def inspect(_name, data):
            if data == b"bad":
                raise ValueError("坏文件")
            return self.files[data]

        self.enterContext(patch.object(ksv_library.spectate, "inspect_bytes", side_effect=inspect))

    def write(self, name, data):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / name).write_bytes(data)

    def test_scan_groups_maps_and_reports_fastest_slowest(self):
        self.write("a.ksv", b"a")
        self.write("b.ksv", b"b")
        self.write("same-name.ksv", b"same-name")
        self.write("copy.ksv", b"a")
        self.write("other.ksv", b"other")
        self.write("bad.ksv", b"bad")
        result = ksv_library.scan()
        self.assertEqual(result["stats"]["files"], 6)
        self.assertEqual(result["stats"]["valid"], 5)
        self.assertEqual(result["stats"]["errors"], 1)
        self.assertEqual(result["stats"]["maps"], 2)
        self.assertEqual(result["stats"]["duplicates"], 1)
        # Same names in different recordings are separate race entries.
        self.assertEqual(result["stats"]["players"], 4)
        beach = next(group for group in result["groups"] if group["track"] == "beach_R04")
        self.assertEqual(beach["count"], 4)
        self.assertEqual(beach["uniqueCount"], 3)
        self.assertEqual(beach["fastestMs"], 61000)
        self.assertEqual(beach["slowestMs"], 63000)
        self.assertEqual(beach["playerCount"], 3)
        self.assertEqual(beach["players"], ["Alice", "Bob"])
        self.assertEqual(beach["karts"], [1587, 1636])
        copy = next(row for row in result["entries"] if row["name"] == "copy.ksv")
        self.assertEqual(copy["md5"], hashlib.md5(b"a").hexdigest())
        self.assertEqual(copy["duplicateOf"], "a.ksv")

    def test_merge_by_map_drops_duplicate_content(self):
        self.write("a.ksv", b"a")
        self.write("b.ksv", b"b")
        self.write("copy.ksv", b"a")
        with patch.object(ksv_library.spectate, "merge_payload", return_value={"ok": True}) as merge:
            self.assertEqual(ksv_library.merge(track="beach_R04"), {"ok": True})
        names = [item["name"] for item in merge.call_args.args[0]["files"]]
        self.assertEqual(names, ["a.ksv", "b.ksv"])
        self.assertEqual(base64.b64decode(merge.call_args.args[0]["files"][0]["data"]), b"a")

    def test_upload_deduplicates_and_renames_conflicts(self):
        self.write("a.ksv", b"a")
        ksv_library.scan()
        payload = {"files": [
            {"name": "a.ksv", "data": base64.b64encode(b"new").decode()},
            {"name": "a.ksv", "data": base64.b64encode(b"new").decode()},
        ]}
        result = ksv_library.upload_many(payload)
        self.assertEqual(result["added"], 1)
        self.assertEqual(result["duplicates"], 1)
        self.assertTrue((self.folder / "a-2.ksv").is_file())
        scan = ksv_library.scan()
        self.assertEqual(scan["stats"]["files"], 2)

    def test_dedupe_keeps_one_copy_and_removes_the_rest(self):
        self.write("a.ksv", b"a")
        self.write("copy.ksv", b"a")
        self.write("copy-2.ksv", b"a")
        self.write("b.ksv", b"b")
        result = ksv_library.dedupe()
        self.assertEqual(result["removed"], 2)
        self.assertEqual(result["removedPaths"], ["copy-2.ksv", "copy.ksv"])
        self.assertTrue((self.folder / "a.ksv").is_file())
        self.assertTrue((self.folder / "b.ksv").is_file())
        self.assertFalse((self.folder / "copy.ksv").exists())
        self.assertFalse((self.folder / "copy-2.ksv").exists())
        self.assertEqual(result["stats"]["files"], 2)
        self.assertEqual(result["stats"]["duplicates"], 0)

    def test_delete_cannot_escape_the_library(self):
        self.write("a.ksv", b"a")
        with self.assertRaisesRegex(ValueError, "无效"):
            ksv_library.delete("../outside.ksv")
        ksv_library.delete("a.ksv")
        self.assertFalse((self.folder / "a.ksv").exists())

    def test_paths_merge_rejects_unknown_or_mixed_maps(self):
        self.write("a.ksv", b"a")
        self.write("other.ksv", b"other")
        with self.assertRaisesRegex(ValueError, "不在文件库"):
            ksv_library.merge(paths=["missing.ksv"])
        with self.assertRaisesRegex(ValueError, "同一张地图"):
            ksv_library.merge(paths=["a.ksv", "other.ksv"])


if __name__ == "__main__":
    unittest.main()
