#!/usr/bin/env python3
"""Export localized race, mobile, garage, lesson and chapter artwork.

Run webui_languages.py for the whole pipeline. These overlays use the existing
PicturePak format and never change the source packs or the imported Unity art.
"""
import gzip
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

import web_export
from webui_captions import CLIENT, WEBUI, MAPPING, render

MAPPINGS = Path(__file__).with_name("locale_art")
GAME = CLIENT / "Game"
LOCALES = ("en", "ko")
CHAPTER = "pack/chapters/"


def images(pack):
    """Read the image entries of a KPK or a PicturePak without transcoding."""
    if pack.suffix == ".kpk":
        with gzip.open(pack, "rb") as reader:
            if reader.read(4) != b"KPK1":
                raise ValueError(pack)
            table = json.loads(reader.read(int.from_bytes(reader.read(4), "little")))
            index = {Path(f["name"]).stem: (f["data"]["at"], f["data"]["bytes"])
                     for f in table["files"] if Path(f["name"]).suffix in (".jpg", ".png")}
            data = reader.read()
    else:
        with pack.open("rb") as reader:
            index = json.loads(reader.read(int.from_bytes(reader.read(4), "little")))
            data = reader.read()
    return {key: data[offset:offset + length] for key, (offset, length) in index.items()}


def write_pack(path, files):
    index = {}
    content = bytearray()
    places = {}
    for key, image in sorted(files.items()):
        if not image.startswith((b"\x89PNG", b"\xff\xd8")):
            raise ValueError(key)
        if image not in places:
            places[image] = (len(content), len(image))
            content.extend(image)
        index[key] = places[image]
    header = json.dumps(index, ensure_ascii=False, separators=(",", ":")).encode()
    with path.open("wb") as stream:
        stream.write(struct.pack("<I", len(header)))
        stream.write(header)
        stream.write(content)


def chapter_images():
    result = {}

    def take(name, data):
        if name == "done":
            for chapter, counts in json.loads(data).items():
                for locale in LOCALES:
                    for n in range(counts[locale]):
                        if f"{locale}/{CHAPTER}card-{chapter}-{n}" not in result:
                            raise ValueError(f"missing {locale} chapter {chapter}/{n}")
        else:
            locale, file = name.split("/")
            if locale not in LOCALES or not file.startswith("card-"):
                raise ValueError(name)
            result[locale + "/" + CHAPTER + Path(file).stem] = data

    script = "locale-cards.js"
    web_export.session(script, web_export.bundle(script), {}, "done", take, 240)
    return result


def build():
    desktop, other = {}, {}
    for path in sorted(MAPPINGS.glob("*.json")):
        for name, overlays in json.loads(path.read_text("utf-8")).items():
            if name in desktop or name in other:
                raise ValueError(f"duplicate caption {name}")
            target = other if name.startswith(("mobile/", "touch/", "pack/")) else desktop
            target[name] = overlays

    names = list(desktop)
    for start in range(0, len(names), 90):
        render({name: desktop[name] for name in names[start:start + 90]})

    # Use the same translated controls for shared desktop and mobile designs.
    season = images(GAME / "season.pak")
    garage = images(GAME / "garage.pak")
    sources = {"mobile/season": season, "mobile/garage": garage, "mobile/signs": images(GAME / "signs.pak")}
    for pack in ("school", "chapters"):
        sources["pack/" + pack] = images(CLIENT / "Content/solo" / (pack + ".kpk"))
    by_data = {(WEBUI / name).read_bytes(): name for name in desktop if name.startswith("events/")}
    copies = {"mobile/season/" + name: by_data[data] for name, data in season.items() if data in by_data}
    # Keep phone slides in their original JPEG format. Their captions are shared with desktop.
    layouts = json.loads(MAPPING.read_text("utf-8"))
    for name in garage:
        if name.startswith("tutorial-img_floterPopup_"):
            other["mobile/garage/" + name + ".jpg"] = layouts["garage/" + name + ".png"]
    variants = {}
    for key, source in copies.items():
        folder, name = key.rsplit("/", 1)
        variants["zh-CN/" + key] = sources[folder][name]
        for locale in LOCALES:
            variants[locale + "/" + key] = (WEBUI / locale / source).read_bytes()

    cards = chapter_images()
    with TemporaryDirectory(dir=web_export.WORK) as temp:
        stage = Path(temp)
        for name in other:
            key = str(Path(name).with_suffix(""))
            folder, stem = key.rsplit("/", 1)
            original = ((CLIENT / "Unity/Assets/GameTouch/Art" / name[6:]).read_bytes()
                        if name.startswith("touch/") else sources[folder][stem])
            if not name.startswith(CHAPTER):
                variants["zh-CN/" + key] = original
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original)
        render(other, root=stage, output=stage)
        for name in other:
            target = cards if name.startswith(CHAPTER) else variants
            for locale in LOCALES:
                target[locale + "/" + str(Path(name).with_suffix(""))] = (stage / locale / name).read_bytes()
        # Expand the single-image designs to the four UI states without duplicating bytes.
        for name in sources["pack/chapters"]:
            if name.startswith("card-"):
                for locale in LOCALES:
                    key = locale + "/" + CHAPTER + name
                    if key not in cards:
                        cards[key] = cards[key.rsplit("-", 1)[0] + "-0"]
        for name, files in (("locale-cards.pak", cards), ("locale-ui.pak", variants)):
            write_pack(stage / name, files)
            (stage / name).replace(GAME / name)
            print(name, len(files), "entries")


if __name__ == "__main__":
    build()
