import json
import tempfile
import unittest
from pathlib import Path

import newmap
import virtual_walls


class VirtualMapListTests(unittest.TestCase):
    def setUp(self):
        self.maps = tempfile.TemporaryDirectory()
        self.walls = tempfile.TemporaryDirectory()
        self.original_maps, self.original_walls = newmap.MAPS, virtual_walls.FOLDER
        newmap.MAPS = Path(self.maps.name) / "maps.json"
        virtual_walls.FOLDER = Path(self.walls.name)

    def tearDown(self):
        newmap.MAPS, virtual_walls.FOLDER = self.original_maps, self.original_walls
        self.maps.cleanup(); self.walls.cleanup()

    def write(self, trainable=True):
        newmap.MAPS.write_text(json.dumps([{
            "track": "village_I04", "name": "Village", "gameType": "speed", "laps": 2,
            "trainable": trainable, "blockers": [],
        }]), "utf-8")
        (virtual_walls.FOLDER / "village_I04-vw-a.json").write_text(json.dumps({
            "version": 1, "track": "village_I04", "name": "近道", "slug": "a",
            "walls": [{"id": "w1", "a": [0, 0, 0], "b": [0, 0, 1], "height": 1.5, "thickness": 0.2}],
        }), "utf-8")

    def test_virtual_maps_join_the_picker(self):
        self.write()
        rows = {row["track"]: row for row in newmap.maps()}
        self.assertIn("village_I04", rows)
        self.assertIn("village_I04-vw-a", rows)
        self.assertTrue(rows["village_I04-vw-a"]["virtual"])
        self.assertEqual(rows["village_I04-vw-a"]["virtualBase"], "village_I04")
        self.assertEqual(rows["village_I04-vw-a"]["laps"], 2)
        self.assertEqual(newmap.find_map("village_I04-vw-a")["virtualName"], "近道")
        self.assertEqual(virtual_walls.base_track("village_I04-vw-a"), "village_I04")

    def test_a_blocked_base_map_does_not_offer_variants(self):
        self.write(trainable=False)
        self.assertEqual([row["track"] for row in newmap.maps()], ["village_I04"])


if __name__ == "__main__":
    unittest.main()
