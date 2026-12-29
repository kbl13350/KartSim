"""Check localized controls and all variants in the exported Unity packs."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from locale_pictures import CLIENT, GAME, MAPPING, MAPPINGS, WEBUI, images, write_pack


def controls():
    for path in sorted(MAPPINGS.glob("*.json")):
        yield from json.loads(path.read_text("utf-8")).items()


class Captions(unittest.TestCase):
    def test_translated_rectangles(self):
        known = set(json.loads(MAPPING.read_text("utf-8")))
        for name, labels in controls():
            self.assertNotIn(name, known)
            known.add(name)
            self.assertTrue(labels, name)
            for x, y, width, height, en, ko, *options in labels:
                self.assertTrue(x >= 0 and y >= 0 and width > 0 and height > 0, name)
                self.assertIsInstance(en, str)
                self.assertIsInstance(ko, str)
                self.assertNotRegex(en + ko, r"[一-龥]", name)
                self.assertTrue(bool(en) == bool(ko), name)

    def test_shared_image_bytes_round_trip(self):
        data = {"en/card-0": b"\x89PNGseries", "en/card-1": b"\x89PNGseries", "ko/card-0": b"\xff\xd8other"}
        with tempfile.TemporaryDirectory() as directory:
            pack = Path(directory) / "check.pak"
            write_pack(pack, data)
            self.assertEqual(images(pack), data)
            self.assertEqual(pack.read_bytes().count(b"series"), 1)


@unittest.skipUnless((GAME / "locale-ui.pak").is_file(), "requires exported Unity assets")
class ExportedArt(unittest.TestCase):
    def test_chapter_states(self):
        cards = images(GAME / "locale-cards.pak")
        original = images(CLIENT / "Content/solo/chapters.kpk")
        states = [key for key in original if key.startswith("card-")]
        self.assertTrue(states)
        for name in states:
            for lang in ("en", "ko"):
                self.assertNotEqual(cards[lang + "/pack/chapters/" + name], original[name], name)

    def test_every_overlay_and_mobile_tutorial(self):
        pack = images(GAME / "locale-ui.pak")
        keys = {key[6:] for key in pack if key.startswith("zh-CN/")}
        self.assertTrue(keys)
        for lang in ("en", "ko"):
            self.assertEqual(keys, {key[3:] for key in pack if key.startswith(lang + "/")})
            for key in keys:
                self.assertNotEqual(pack[lang + "/" + key], pack["zh-CN/" + key], key)
        for name in images(GAME / "garage.pak"):
            if name.startswith("tutorial-img_floterPopup_"):
                self.assertIn("mobile/garage/" + name, keys)
        for name, labels in controls():
            if name.startswith("pack/chapters/"):
                continue
            if name.startswith(("mobile/", "touch/", "pack/")):
                self.assertIn(str(Path(name).with_suffix("")), keys)
            else:
                for lang in ("en", "ko"):
                    self.assertTrue((WEBUI / lang / name).is_file(), name)

    def test_desktop_and_hud_geometry(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("requires Pillow")
        from io import BytesIO
        ui = images(GAME / "locale-ui.pak")
        for name, labels in controls():
            if name.startswith("pack/chapters/"):
                continue
            key = str(Path(name).with_suffix(""))
            def source(lang):
                if name.startswith(("mobile/", "touch/", "pack/")):
                    return BytesIO(ui[(lang or "zh-CN") + "/" + key])
                return WEBUI / lang / name
            with Image.open(source("")) as original:
                w, h = original.size
            for x, y, width, height, *_ in labels:
                self.assertLessEqual(x + width, w, name)
                self.assertLessEqual(y + height, h, name)
            for lang in ("en", "ko"):
                with Image.open(source(lang)) as other:
                    self.assertEqual(other.size, (w, h), name)
                    other.verify()
