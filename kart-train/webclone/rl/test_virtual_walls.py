import json
import tempfile
import unittest
from pathlib import Path

import virtual_walls


WALL = {"id": "w1", "a": [1, 2, 3], "b": [1, 2, 8], "height": 1.5, "thickness": 0.2}


class VirtualWallStoreTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.original = virtual_walls.FOLDER
        virtual_walls.FOLDER = Path(self.folder.name)

    def tearDown(self):
        virtual_walls.FOLDER = self.original
        self.folder.cleanup()

    def write(self, map_id, track, walls=(WALL,), name="shortcut"):
        data = {"version": 1, "track": track, "name": name, "slug": map_id.rsplit("-vw-", 1)[1],
                "walls": list(walls)}
        (virtual_walls.FOLDER / f"{map_id}.json").write_text(json.dumps(data), "utf-8")

    def test_ids_and_base_tracks(self):
        self.assertEqual(virtual_walls.base_track("village_I04-vw-shortcut"), "village_I04")
        self.assertEqual(virtual_walls.base_track("village_I04"), "village_I04")
        self.assertTrue(virtual_walls.is_virtual("village_I04-vw-a"))
        self.assertFalse(virtual_walls.is_virtual("village_I04"))
        self.assertIsNone(virtual_walls.wall_file("village_I04"))

    def test_listing_filters_by_base_and_loads_walls(self):
        self.write("village_I04-vw-a", "village_I04")
        self.write("mine_R01-vw-b", "mine_R01", name="mine")
        rows = virtual_walls.listing()
        self.assertEqual({row["id"] for row in rows}, {"village_I04-vw-a", "mine_R01-vw-b"})
        self.assertEqual(virtual_walls.listing("village_I04")[0]["walls"], [WALL])
        loaded = virtual_walls.load("village_I04-vw-a")
        self.assertEqual(loaded["name"], "shortcut")

    def test_missing_or_mismatched_files_fail_loudly(self):
        with self.assertRaises(FileNotFoundError):
            virtual_walls.wall_file("village_I04-vw-missing")
        self.write("village_I04-vw-bad", "mine_R01")
        with self.assertRaises(ValueError):
            virtual_walls.load("village_I04-vw-bad")
        self.assertEqual(virtual_walls.listing("village_I04"), [])

    def test_stamp_changes_when_a_wall_is_written(self):
        before = virtual_walls.stamp()
        self.write("village_I04-vw-a", "village_I04")
        self.assertNotEqual(before, virtual_walls.stamp())

    def test_packed_flat_layout_is_found_next_to_trainer(self):
        folder = tempfile.TemporaryDirectory()
        original = (virtual_walls.HERE, virtual_walls.FOLDER)
        virtual_walls.HERE = Path(folder.name)
        virtual_walls.FOLDER = Path(folder.name) / "virtual-walls"
        try:
            data = {"version": 1, "track": "village_I04", "name": "shortcut", "slug": "flat", "walls": [WALL]}
            (Path(folder.name) / "village_I04-vw-flat.json").write_text(json.dumps(data), "utf-8")
            self.assertEqual(virtual_walls.wall_file("village_I04-vw-flat").name, "village_I04-vw-flat.json")
            self.assertEqual(virtual_walls.load("village_I04-vw-flat")["walls"], [WALL])
        finally:
            virtual_walls.HERE, virtual_walls.FOLDER = original
            folder.cleanup()


if __name__ == "__main__":
    unittest.main()
