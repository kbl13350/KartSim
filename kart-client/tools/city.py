"""Exports what 卡丁城 needs beside its scenery (tracks/kartcity.kpk), for the Unity client:

    python3 tools/city.py                       everything
    python3 tools/city.py radio map story signs only these

Writes kart-client/Content/music/radio-*.ogg, the songs of the radio, with their list radio.json, and kart-client/Content/items/city.kpk: the map with its roads, kerbs and road network, the traffic's lanes and lights,
the people and their quests, the radio's list (tools/city/data.ts takes them out of the web client's own modules), the
skies of the evening and the night, the small map, the fuel gauge and the two loading pictures; Content/items/citystory.kpk: the
figures and backgrounds of the quests' talks, the pictures of their missions, the sounds of their results; the result's signs and
clock into Unity/Assets/GameTouch/Resources/city (like the other pictures of the game not in git); and .work/city-art, the windows
that tools/webui_city.py packs for the desktop interface. Set the variables of the other exporters.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
from io import BytesIO
from pathlib import Path

from PIL import Image

from physics_scene import CLIENT, GAME, HERE, NATIVE, WORK, run

import export
import web_export

PICTURES = {"dusk": "track_kartcity/kartcity_sky_dusk.png", "night": "track_kartcity/kartcity_sky_night.png", "minimap": "track_kartcity/xt_minimap.png", "snow": "theme_/ice/texture/snow.png",
            "tank": "stage_/bossgame/hpbox_0.png", "full": "stage_/bossgame/hp_1_1.png", "half": "stage_/bossgame/hp_1_2.png", "low": "stage_/bossgame/hp_1_3.png"}
LOADING = web_export.SITE / "ui" / "loading"
SIGNS = HERE.parent / "Unity" / "Assets" / "GameTouch" / "Resources" / "city"


def whole(path):
    """The file itself where the checkout has only git's word for it (LFS)."""
    first = path.read_bytes()[:200]
    if not first.startswith(b"version https://git-lfs"): return path
    name = first.decode().split("sha256:")[1].split()[0]
    store = Path(subprocess.run(["git", "-C", path.parent, "rev-parse", "--path-format=absolute", "--git-common-dir"], check=True, capture_output=True, text=True).stdout.strip())
    return store / "lfs" / "objects" / name[:2] / name[2:4] / name


def radio():
    music, songs = export.CONTENT / "music", json.loads((GAME / "src" / "city" / "city-radio-songs.json").read_text("utf-8"))["songs"]
    music.mkdir(parents=True, exist_ok=True)
    for song in songs:
        shutil.copyfile(whole(GAME.parent / "mirror" / "ui" / "radio" / f"{song['file']}.ogg"), music / f"radio-{song['file']}.ogg")
    (music / "radio.json").write_text(json.dumps({f"radio-{song['file']}": {"title": song["title"]} for song in songs}, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print(f"{len(songs)} songs of the radio")


def write(name, document, parts):
    """A pack of items: what it says of itself and the places of its parts."""
    blob, places = bytearray(), {}
    for part, data in parts.items():
        places[part] = {"at": len(blob), "bytes": len(data)}
        blob += data + b"\0" * (-len(data) % 8)
    text = json.dumps({"kind": "items", "id": name, **document(places)}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    path = export.CONTENT / "items" / f"{name}.kpk"
    path.write_bytes(gzip.compress(b"KPK1" + struct.pack("<I", len(text)) + text + blob, 9, mtime=0))
    print(f"{path.name}: {len(parts)} parts, {path.stat().st_size / 1e6:.1f} MB")


def city_map():
    tool, parts, found = WORK / "city-data.mjs", {}, {}
    run(["node", NATIVE / "tools" / "bundle-head.mjs", GAME, CLIENT, HERE / "city" / "data.ts", tool])
    with tempfile.TemporaryDirectory() as folder:
        run(["node", tool, folder])
        for path in sorted(Path(folder).iterdir()):
            parts[path.stem] = path.read_bytes()
    web_export.session("city.js", web_export.bundle("city.js"), {"list": ",".join(PICTURES.values())}, "done", found.__setitem__, 240)
    for name, path in PICTURES.items():
        if f"item/{path}" not in found:
            raise SystemExit(f"{path}: {found.get(f'failed/{path}', b'no answer').decode()[:300]}")
        parts[name] = found[f"item/{path}"]
    for number in (1, 2):  # Unity reads no WebP
        picture = BytesIO()
        Image.open(LOADING / f"city-loading-{number}.webp").convert("RGB").save(picture, "JPEG", quality=92, subsampling=0)
        parts[f"loading{number}"] = picture.getvalue()
    write("city", lambda places: {"city": places}, parts)


def asked(part, last="done", timeout=240):
    found = {}
    web_export.session("citystory.js", web_export.bundle("citystory.js"), {"part": part}, last, found.__setitem__, timeout)
    return found


def story():
    files = {name[5:]: body for name, body in asked("cast").items() if name.startswith("file/")}
    write("citystory", lambda places: {"files": [{"name": name, "data": places[name]} for name in files if not name.endswith(".ogg")],
                                       "sounds": [{"path": name, "name": name, "ogg": True, "data": places[name]} for name in ("missionSuccess.ogg", "missionFail.ogg")]}, files)
    art = WORK / "city-art"
    shutil.rmtree(art, ignore_errors=True)
    art.mkdir()
    for name, body in asked("windows").items():
        if name.startswith("picture/"): (art / f"{name[8:]}.png").write_bytes(body)
        elif name != "done": (art / f"{name}.json").write_bytes(body)


def signs():
    found = asked("signs")
    about, normal, names = json.loads(found["signs"]), lambda text: unicodedata.normalize("NFC", text), {}
    if about["failed"]: raise SystemExit(about["failed"])
    shutil.rmtree(SIGNS, ignore_errors=True)
    (SIGNS / "cover").mkdir(parents=True)
    files = {}
    for one in about["covers"]:
        body = found[f"cover/{one['name']}"]
        one["file"] = files.setdefault(hashlib.md5(body).hexdigest(), one["name"])
        if one["file"] == one["name"]: (SIGNS / "cover" / f"{one['name']}.bytes").write_bytes(gzip.compress(body, 9, mtime=0))
    for name, body in found.items():
        if name.startswith("picture/cover/"): (SIGNS / "cover" / f"{name[14:]}.png").write_bytes(body)
        elif name.startswith("picture/mark/"): (SIGNS / f"{name[13:]}.png").write_bytes(body)
        elif name.startswith("picture/panel/"):  # some have Korean names
            names[normal(name[8:])] = f"panel{len(names)}"
            (SIGNS / f"{names[normal(name[8:])]}.png").write_bytes(body)
    for node in about["panels"]["timer"]:
        if node.get("picture"): node["picture"] = names[normal(node["picture"])]
        if node.get("uv"): node["part"] = [float(value) for value in node.pop("uv").split()]
        for key in [key for key, value in node.items() if value in (None, False, "")]: del node[key]
    (SIGNS / "city.json").write_text(json.dumps({"covers": about["covers"], "timer": about["panels"]["timer"]}, ensure_ascii=False, separators=(",", ":")))
    print(f"{len(about['covers'])} signs, {sum(file.stat().st_size for file in SIGNS.rglob('*') if file.is_file()) / 1e3:.0f} kB")


def main():
    WORK.mkdir(exist_ok=True)
    parts = {"radio": radio, "map": city_map, "story": story, "signs": signs}
    for name in sys.argv[1:] or parts: parts[name]()

if __name__ == "__main__":
    main()
