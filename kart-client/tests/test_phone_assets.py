"""Check the exported phone files used before the driver opens the garage or the shop."""
from hashlib import sha256
import json
from pathlib import Path
import struct
import unittest

CLIENT = Path(__file__).resolve().parents[1]
GAME = CLIENT / "Game"
DESKTOP = CLIENT / "Unity/DesktopOnly/webui/garage"


class PhoneAssets(unittest.TestCase):
    @unittest.skipUnless((GAME / "garage.pak").exists(), "run tools/webui_garage.py first")
    def test_plate_ids_and_original_pixels_travel_together(self):
        ids = json.loads((GAME / "garage.json").read_bytes())["plates"]
        self.assertTrue(ids)
        self.assertEqual(len(set(ids)), len(ids))
        self.assertNotIn(0, ids)  # the first tile is the template, not a wearable plate
        with (GAME / "garage.pak").open("rb") as f:
            length, = struct.unpack("<I", f.read(4))
            index = json.loads(f.read(length))
            offset, size = index["plates"]
            f.seek(4 + length + offset)
            sheet = f.read(size)
        self.assertEqual(len(sheet), size)
        self.assertTrue(sheet.startswith(b"\x89PNG\r\n\x1a\n"))
        width, height = struct.unpack_from(">II", sheet, 16)
        self.assertGreaterEqual(width, 16 * 45)
        self.assertGreaterEqual(height, (len(ids) // 16 + 1) * 20)
        if (DESKTOP / "garage.json").exists():
            self.assertEqual(ids, json.loads((DESKTOP / "garage.json").read_bytes())["plates"])
            self.assertEqual(sheet, (DESKTOP / "plates.png").read_bytes())

    @unittest.skipUnless((GAME / "music/songs.json").exists(), "run the music and catalogue exporters first")
    def test_menu_music_choices_resolve_to_audio(self):
        music = json.loads((GAME / "music/songs.json").read_bytes())
        songs = {row["id"]: row for row in music["songs"]}
        for selected in ("ready", "lobby", "room"):
            self.assertIn(music["pages"][selected], songs)
        self.assertEqual(music["choices"]["KARTSTORY"], "main-KartStory")
        self.assertEqual(list(music["choices"].values()).count("main-KartStory"), 1)
        self.assertIn("main-KartStory", songs)
        if (CLIENT / "Content/music").is_dir():
            clip = (CLIENT / "Content/music/main-KartStory.ogg").read_bytes()
            entry = songs["main-KartStory"]
            self.assertTrue(clip.startswith(b"OggS"))
            self.assertEqual(len(clip), entry["bytes"])
            self.assertEqual(sha256(clip).hexdigest()[:32], entry["hash"])


if __name__ == "__main__":
    unittest.main()
