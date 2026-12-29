"""Check the desktop texture mapping and, after webui_languages.py, both real exports."""
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from webui_captions import MAPPING, prepare  # noqa: E402
from webui_languages import WEBUI, destinations, install  # noqa: E402


class ButtonNames(unittest.TestCase):
    def test_localized_button_is_reused_only_where_the_original_exists(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("school/btn_ready_2@zz.png", "ui/room-ready-over.png",
                         "ui/room-unready-up.png", "solo/ready-start0.png"):
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).touch()
            self.assertCountEqual(destinations(root, "stage_/mqReady/btn_ready_2.png"),
                                  ["school/btn_ready_2@zz.png", "ui/room-ready-over.png"])
            self.assertEqual(list(destinations(root, "stage_/mqReady/btn_start_1.png")), ["solo/ready-start0.png"])
            self.assertEqual(list(destinations(root, "stage_/mqReady/btn_cancel_3.png")), [])

    def test_install_preserves_other_exports_and_originals(self):
        with tempfile.TemporaryDirectory() as folder:
            stage, root = Path(folder) / "stage", Path(folder) / "webui"
            for locale in ("en", "ko"):
                for base in (stage / locale, root / locale, root):
                    (base / "ui").mkdir(parents=True, exist_ok=True)
                    (base / "ui/button.png").write_bytes(b"old")
                (root / locale / "ui/other.png").write_bytes(b"other")
                (stage / locale / "ui/button.png").write_bytes(locale.encode())
            install(stage, root)
            self.assertEqual((root / "ui/button.png").read_bytes(), b"old")
            for locale in ("en", "ko"):
                self.assertEqual((root / locale / "ui/button.png").read_bytes(), locale.encode())
                self.assertEqual((root / locale / "ui/other.png").read_bytes(), b"other")

    def test_caption_sources_and_translations(self):
        captions = json.loads(MAPPING.read_text("utf-8"))
        for name, rows in captions.items():
            if isinstance(rows, str):
                rows = captions[rows]
            self.assertTrue(any(row[4] and row[5] for row in rows), name)
            for row in rows:
                self.assertIn(len(row), (6, 7), name)
                self.assertNotRegex(row[4] + row[5], r"[\u4e00-\u9fff]", name)
                if len(row) == 7 and "size" in row[6]:
                    self.assertIsInstance(row[6]["size"], (int, float), name)
        for path in ("../outside.png", "/absolute.png", "en/ui/test.png", "ko/ui/test.png"):
            with self.assertRaises(ValueError):
                list(prepare(WEBUI, {path: []}))


@unittest.skipUnless(any((WEBUI / locale).exists() for locale in ("en", "ko")), "run tools/webui_languages.py first")
class DesktopPictures(unittest.TestCase):
    def test_captioned_images_in_both_languages(self):
        captions = json.loads(MAPPING.read_text("utf-8"))
        # The separate -behind.jpg textures contain only a blurred backdrop.
        for pattern in ("garage/tutorial-img_floterPopup_*.png", "season/promotion*.jpg", "ui/home-promo*[0-9].jpg"):
            files = {path.relative_to(WEBUI).as_posix() for path in WEBUI.glob(pattern)}
            self.assertTrue(files)
            self.assertFalse(files.difference(captions), files.difference(captions))
        for name in captions:
            for locale in ("en", "ko"):
                path = WEBUI / locale / name
                self.assertNotEqual(path.read_bytes(), (WEBUI / name).read_bytes(), path)

    def test_poster_dimensions_and_caption_bounds(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("use the webui exporter environment for JPEG dimensions")
        captions = json.loads(MAPPING.read_text("utf-8"))
        for name, rows in captions.items():
            if isinstance(rows, str):
                rows = captions[rows]
            with Image.open(WEBUI / name) as original:
                for x, y, w, h, *_ in rows:
                    self.assertTrue(0 <= x < x + w <= original.width and 0 <= y < y + h <= original.height, name)
                for locale in ("en", "ko"):
                    with Image.open(WEBUI / locale / name) as replacement:
                        self.assertEqual((replacement.format, replacement.size), (original.format, original.size), name)

    def test_all_replacements_keep_the_name_and_pixel_size(self):
        def size(path):
            with path.open("rb") as file:
                self.assertEqual(file.read(16), b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", path)
                return struct.unpack(">II", file.read(8))

        for locale in ("en", "ko"):
            root = WEBUI / locale
            for picture in root.rglob("*.png"):
                name = picture.relative_to(root)
                self.assertEqual(size(picture), size(WEBUI / name), name)

    def test_settings_and_menu_controls_in_both_languages(self):
        buttons = ["ok", "cancel", "openResources", "defaultKeyMap", "defaultGraphic", "defaultSound",
                   "tab0", "tab1", "tab2", "tab3"]
        names = [f"solo/settings-{button}{state}" for button in buttons for state in ("", "-over", "-down")]
        names += [f"solo/settings{i}" for i in range(4)]
        names += ["solo/settings-refused-invalidKey", "solo/settings-refused-alreadyUsedKey",
                  "ui/home-bar", "ui/home-quickset", "ui/home-account", "ui/room-ready-up", "ui/room-settings-down",
                  "solo/menu-single", "solo/1/menu-timeattack", "solo/menu-single-formula", "solo/1/menu-single-aiRanking",
                  "solo/ready-items0", "solo/ready-start1", "solo/ready-tracks2"]
        for name in names:
            pictures = {(WEBUI / locale / f"{name}.png").read_bytes() for locale in ("", "en", "ko")}
            self.assertEqual(len(pictures), 3, name)


if __name__ == "__main__":
    unittest.main()
