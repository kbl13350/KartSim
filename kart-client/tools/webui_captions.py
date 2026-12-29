#!/usr/bin/env python3
"""Render translated captions on the game's existing desktop textures in headless Chrome.

    python3 tools/webui_captions.py tools/webui_captions.json

Input maps each path relative to webui to a list of [x, y, width, height, english,
korean, options?] in the original image's pixels. Use another path as a value to
reuse its layout, e.g. for the same banner in the lobby and the season menu.
Only the listed files in en/ and ko/ are written.
"""
import argparse
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import web_export

CLIENT = web_export.WORK.parent
WEBUI = CLIENT / "Unity/DesktopOnly/webui"
FONTS = CLIENT / "Unity/Assets/GameFont/Art"
SCRIPT = CLIENT / "tools/export/captions.js"
MAPPING = Path(__file__).with_suffix(".json")


def data_url(path):
    kind = {".png": "image/png", ".jpg": "image/jpeg", ".otf": "font/otf", ".ttf": "font/ttf"}[path.suffix]
    return f"data:{kind};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def prepare(root, captions):
    for name, rows in captions.items():
        if isinstance(rows, str):
            rows = captions[rows]
        path = root / name
        if (not path.resolve().is_relative_to(root.resolve()) or path.suffix not in (".png", ".jpg")
                or Path(name).parts[0] in ("en", "ko") or ".." in Path(name).parts or Path(name).is_absolute()):
            raise ValueError(f"invalid base texture {name}")
        for row in rows:
            if len(row) not in (6, 7) or not all(isinstance(s, str) for s in row[4:6]):
                raise ValueError(f"{name}: invalid caption {row}")
        yield {"name": name, "src": data_url(path), "rows": rows}


def render(captions, root=WEBUI, output=WEBUI):
    if not captions:
        return
    web_export.WORK.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=web_export.WORK) as folder:
        stage = Path(folder)
        script = stage / "captions.js"
        with script.open("w", encoding="utf-8") as file:
            print("const fonts =", json.dumps([data_url(FONTS / "GameFont.otf"), data_url(FONTS / "Korean.ttf")]), ";", file=file)
            print("const textures = [", file=file)
            for texture in prepare(root, captions):
                print(json.dumps(texture), ",", file=file)
            print("];", SCRIPT.read_text("utf-8"), file=file)
        names = list(captions)
        pending = {f"{locale}/{index}": Path(locale) / name
                   for locale in ("en", "ko") for index, name in enumerate(names)}
        files = list(pending.values())

        def receive(key, data):
            if key == "done":
                return
            path = stage / pending.pop(key)
            if not data.startswith(b"\x89PNG" if path.suffix == ".png" else b"\xff\xd8"):
                raise ValueError(f"wrong image format for {key}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        web_export.session("captions.js", script, {}, "done", receive, 240)
        if pending:
            raise ValueError(f"missing rendered textures: {list(pending.values())[:5]}")
        for name in files:
            path = output / name
            path.parent.mkdir(parents=True, exist_ok=True)
            (stage / name).replace(path)
    print(f"localized {len(captions)} desktop textures in en and ko")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mapping", type=Path, nargs="?", default=MAPPING)
    parser.add_argument("--output", type=Path, default=WEBUI)
    args = parser.parse_args()
    render(json.loads(args.mapping.read_text("utf-8")), output=args.output)
