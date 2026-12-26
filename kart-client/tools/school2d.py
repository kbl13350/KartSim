"""Takes what races of 驾照 and 故事 show in 2D (tools/export/school2d.js) into .work/school2d and writes it for the client:
Unity/Assets/GameTouch/Resources/school (like the other pictures of the game not in git):  python3 tools/school2d.py
Set KART_RESOURCE_ROOT and KART_GAME_CLIENT as for the other exporters. "school2d.py pack" writes it again from what was taken."""
import gzip
import hashlib
import json
import shutil
import sys
import unicodedata

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import web_export
from physics_scene import GAME, HERE, WORK

OUT = WORK / "school2d"
PACK = HERE.parent / "Unity" / "Assets" / "GameTouch" / "Resources" / "school"
FONT = HERE.parent / "Unity" / "Assets" / "GameFont" / "Resources" / "GameFont.otf"
SCHOOL = GAME.parent / "server-go" / "internal" / "data" / "license" / "license.json"
# The hints that show a key: which of their pictures has it twice, one plate above the other, and what a phone's button is called.
BUTTONS = {"아이템_미사일": (2, "道具"), "아이템_물폭탄": (2, "道具"), "아이템": (1, "加速"), "아이템_실드": (2, "道具"), "아이템_날개": (2, "道具"), "아이템_우주선날림": (2, "道具"), "우드립": (1, "DRIFT"), "좌드립": (1, "DRIFT")}


def button(path, word):
    """The same picture with another word on its plates."""
    pixels = np.array(Image.open(path).convert("RGBA"))
    places = []
    for half in (0, len(pixels) // 2):
        full = pixels[half:half + len(pixels) // 2, :, 3] > 200
        left = int(np.argmax(full.any(axis=0)))
        rows = np.flatnonzero(full[:, left]) + half
        right = left + int(np.argmin(full[(rows[0] + rows[-1]) // 2 - half, left:]))
        inside = pixels[rows[0] + 4:rows[-1] - 5, left + 6:right - 6]
        ink = tuple(int(value) for value in inside.reshape(-1, 4)[inside.sum(axis=2).argmin()])
        inside[:] = inside[:, :1].copy()
        places.append(((left + right) / 2, (rows[0] + rows[-1]) / 2 - 1, (right - left) * (0.24 if len(word) > 2 else 0.29), ink))
    picture = Image.fromarray(pixels)
    for x, y, size, ink in places: ImageDraw.Draw(picture).text((x, y), word, ink, ImageFont.truetype(FONT, size), "mm")
    return picture


def pack():
    found = json.loads((OUT / "school2d.json").read_text())
    if PACK.exists(): shutil.rmtree(PACK)
    (PACK / "cover").mkdir(parents=True)
    normal = lambda text: unicodedata.normalize("NFC", str(text))
    names, files = {}, {}
    # Korean names of files: every system takes numbers.
    for number, cover in enumerate(found["covers"]):
        old, new = cover["name"], cover["name"] if cover["name"].isascii() and "@" not in cover["name"] else f"scene{number}"
        body = (OUT / "cover" / f"{normal(old)}.bytes").read_bytes()
        cover["file"] = files.setdefault(hashlib.md5(body).hexdigest(), new)
        cover["name"] = new
        if cover["file"] == new: (PACK / "cover" / f"{new}.bytes").write_bytes(gzip.compress(body, 9, mtime=0))
        for i in range(cover["pictures"]): shutil.copy(OUT / "picture" / "cover" / f"{normal(old)}-{i}.png", PACK / "cover" / f"{new}-{i}.png")
        if normal(old) in BUTTONS:
            i, word = BUTTONS[normal(old)]
            button(PACK / "cover" / f"{new}-{i}.png", word).save(PACK / "cover" / f"{new}-{i}-touch.png")
    for number, path in enumerate(sorted((OUT / "picture" / "panel").glob("*.png"))):
        name = normal(path.stem)
        names[f"panel/{name}"] = name if name.isascii() and "@" not in name else f"panel{number}"
        shutil.copy(path, PACK / f"{names[f'panel/{name}']}.png")
    for nodes in found["panels"].values():
        for node in nodes:
            if node.get("picture"): node["picture"] = names[normal(node["picture"])]
            if node.get("uv"): node["part"] = [float(value) for value in node.pop("uv").split()]
            for key in [key for key, value in node.items() if value in (None, False, "")]: del node[key]
    (PACK / "school.json").write_text(json.dumps({key: found[key] for key in ("covers", "panels", "events", "captions")}, ensure_ascii=False, separators=(",", ":")))
    print(f"{len(found['covers'])} scenes, {len(names)} pictures, {sum(path.stat().st_size for path in PACK.rglob('*') if path.is_file()) / 1e6:.1f} MB")


def keep(name, body):
    path = OUT / (unicodedata.normalize("NFC", name) + {"school2d": ".json", "cover": ".bytes"}.get(name.split("/")[0], ".png"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)


def main():
    if sys.argv[1:] != ["pack"]:
        if OUT.exists(): shutil.rmtree(OUT)
        courses = sorted({step["track"] for licence in json.loads(SCHOOL.read_text("utf-8"))["licenses"] for step in licence["steps"]})
        web_export.session("school2d.js", web_export.bundle("school2d.js"), {"courses": ",".join(courses)}, "school2d", keep, 240)
        failed = json.loads((OUT / "school2d.json").read_text())["failed"]
        for name, text in failed.items(): print("not exported:", name, text[:400])
    pack()


if __name__ == "__main__": main()
