"""Makes the catalogue of the exported game resources and puts the first of them into the Unity project.

    python3 tools/content.py        first: every track, kart and rider into kart-client/Content/
    python3 tools/item_content.py   and what item races need, into kart-client/Content/items/
    python3 tools/driving_content.py   what karts show while they drive, into kart-client/Content/driving/
    python3 tools/wear.py           and what drivers wear besides, into Content/wear/
    python3 tools/solo_content.py   and what races of one's own need, into Content/solo/
    python3 tools/sound_content.py  what karts and tracks sound like, into Content/sounds/
    python3 tools/music.py          the songs and the sounds of the interface, into Content/music/
    python3 tools/export.py         then this

Writes into Unity/Assets/StreamingAssets/Game/:
    catalog.json                all tracks, karts and riders there are, the paints and dyes
    tracks/ karts/ riders/      the packs that come with the app (BUNDLED); the others are downloaded when they are needed,
                                from <server>/kart-client/, which is the Content folder (tools/serve_content.py)
    music/                      the list of the songs, those of the pages and the sounds of the interface
and once the font of the game's menus, as Unity/Assets/GameFont/Resources/GameFont.otf.

The originals are read from kart-train/webclone/site with the web client's own loaders, so both clients show and
drive the same data. Needs Node, Google Chrome and a finished kart-train setup; Python 3.10 or newer.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import physics_scene
import web_export
from physics_scene import HERE

CONTENT = Path(os.environ.get("KARTSIM_CONTENT") or HERE.parent / "Content")
OUT = HERE.parent / "Unity" / "Assets" / "StreamingAssets" / "Game"
# Enough for a new account to race without waiting: the starter drivers, the practice kart, 疾影 迅 and a few tracks.
BUNDLED = {"tracks": ["village_R01", "forest_R02", "desert_R01", "ice_R02", "northeu_R01"], "karts": ["0", "1587"],
           "riders": ["2-0", "3-0", "2-1", "3-1"]}


def png(width, height, rgba):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    stride = width * 4
    rows = b"".join(b"\0" + rgba[row * stride:(row + 1) * stride] for row in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def repack(raw, extra=None):
    """The page's pack with its raw textures turned into PNG files: KPK1, JSON length, JSON, blob. `extra`: more bytes by name."""
    length = struct.unpack_from("<I", raw)[0]
    document, blob = json.loads(raw[4:4 + length]), raw[4 + length:]
    out = bytearray()

    def move(reference, change=None):
        data = blob[reference["at"]:reference["at"] + reference["bytes"]]
        data = change(data) if change else data
        reference["at"], reference["bytes"] = len(out), len(data)
        out.extend(data + b"\0" * (-len(data) % 4))

    def visit(value):
        if isinstance(value, dict):
            if set(value) == {"at", "bytes"}:
                move(value)
            else:
                for item in value.values():
                    visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    for texture in document["textures"]:
        for part in ("data", "paint"):
            if texture.get(part, {"bytes": 0})["bytes"]:
                move(texture[part], lambda data, t=texture: png(t["width"], t["height"], data))
        for level in texture.get("levels", ()):
            move(level["data"], lambda data, t=level: png(t["width"], t["height"], data))
    visit({key: value for key, value in document.items() if key != "textures"})
    for name, data in (extra or {}).items():
        document[name] = {"at": len(out), "bytes": len(data)}
        out.extend(data + b"\0" * (-len(data) % 4))
    text = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    return document, b"KPK1" + struct.pack("<I", len(text)) + text + bytes(out)


def font(path):
    if not path.exists():
        data = web_export.export("font.js", {}, "font")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def entries(kind, bundled):
    """What is in Content of this kind, by id: the pack's length and the start of its SHA-256."""
    def entry(path):
        data = path.read_bytes()
        return {"id": path.stem, "bytes": len(data), "hash": hashlib.sha256(data).hexdigest()[:32], "bundled": path.stem in bundled}
    with ThreadPoolExecutor(6) as pool:
        found = {row["id"]: row for row in pool.map(entry, sorted((CONTENT / kind).glob("*.kpk")))}
    missing = [name for name in bundled if name not in found]
    if missing:
        raise SystemExit(f"{kind} for the app are missing in Content: {', '.join(missing)}; run tools/content.py")
    return found


def document(path):
    data = gzip.decompress(path.read_bytes())
    return json.loads(data[8:8 + struct.unpack_from("<I", data, 4)[0]])


def track_rows(rows, packs):
    """The tracks that can be driven here, and those the web client has beside them. `category` is the theme a track is listed under when not under its own."""
    every = [{"id": row["id"], "title": row["title"], "theme": row["theme"], "category": row.get("resourceCategory", ""), "difficulty": row.get("difficulty") or 0,
              "laps": row["laps"], "reverse": bool(row.get("reverse")), "item": row["gameType"] == "item", "card": place,
              "favoriteTheme": (row.get("favorite") or {}).get("themeId", -1), "favoriteTrack": (row.get("favorite") or {}).get("trackId", 0)}
             for place, row in enumerate(rows)]
    return [{**packs[row["id"]], **row} for row in every if row["id"] in packs], [row for row in every if row["id"] not in packs]


def main():
    from content import listing
    from music import into_app
    rows = listing()
    font(OUT.parents[1] / "GameFont" / "Resources" / "GameFont.otf")
    BUNDLED["driving"] = ["common", "karts", "roads", *sorted({booster["type"] for row in document(CONTENT / "driving" / "karts.kpk")["drivingKarts"]
                                                               if str(row["id"]) in BUNDLED["karts"] for booster in row["boosters"]})]
    BUNDLED["sounds"] = ["common", "karts", "tracks", "engine-common", *(row["id"] for row in document(CONTENT / "sounds" / "karts.kpk")["engines"]
                                                                         if {str(kart) for kart in row["karts"]} & set(BUNDLED["karts"]))]
    packs = {kind: entries(kind, bundled) for kind, bundled in BUNDLED.items()}
    tracks, more = track_rows(rows["tracks"], packs["tracks"])
    cards = {row["id"]: place for place, row in enumerate(rows["tracks"])}
    doubles = [{**track, "card": cards[of]} for track, of in ((row, next(one["of"] for one in rows["doubles"] if one["id"] == row["id"]))
                                                            for row in track_rows(rows["doubles"], packs["tracks"])[0])]
    # The folder of a track without a picture, which the web client writes in its place.
    data = (OUT / "cards.pak").read_bytes()
    pictured = {struct.unpack_from("<I", data, 8 + 16 * at)[0] for at in range(struct.unpack_from("<I", data)[0])}
    for row in tracks + more + doubles:
        if row["card"] not in pictured:
            row["folder"] = rows["tracks"][row["card"]]["path"].split("/")[-2]
    karts = [{**packs["karts"][str(row["itemId"])], "title": row.get("title") or row.get("internalId", ""), "pose": row.get("characterAniType") or 0}
             for row in rows["karts"] if str(row["itemId"]) in packs["karts"] and (row["itemId"] or row.get("systemKey") == "practiceKart")]
    riders = [{**entry, "goggles": rows["goggles"].get(name.split("-")[-2], "")} for name, entry in packs["riders"].items()]
    present = {row["theme"] for row in tracks}
    parts = lambda value: [value >> shift & 255 for shift in (16, 8, 0)]
    colors = lambda name: [{"id": row["id"], "primary": parts(row["primary"]), "high": parts(row["high"])} for row in rows["colors"][name]]
    own = rows["colors"]["characters"]
    catalog = {"tracks": tracks, "more": more, "doubles": doubles, "themes": [{"id": key, "title": title} for key, title in rows["themes"].items() if key in present],
               "karts": karts, "riders": riders, "paints": colors("paints"), "dyes": colors("dyes"),
               "items": list(entries("items", []).values()), "itemTracks": list(entries("items/tracks", []).values()), "wear": list(entries("wear", []).values()),
               "driving": list(packs["driving"].values()), "sounds": list(packs["sounds"].values()), "solo": list(entries("solo", []).values()),
               "ownDyes": [{"id": row["itemId"], "dye": own[row["internalId"].lower()]} for row in rows["characters"] if row["internalId"].lower() in own]}
    text = json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))
    for kind, bundled in BUNDLED.items():
        folder = OUT / kind
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.kpk"):
            if old.stem not in bundled:
                old.unlink()
        for name in bundled:
            shutil.copyfile(CONTENT / kind / f"{name}.kpk", folder / f"{name}.kpk")
    (OUT / "catalog.json").write_text(text, "utf-8")
    into_app(OUT / "music")
    inside = sum(entry["bytes"] for kind in packs.values() for entry in kind.values() if entry["bundled"])
    everything = sum(entry["bytes"] for kind in packs.values() for entry in kind.values())
    print(f"{len(tracks)} tracks and {len(doubles)} doubles, {len(karts)} karts, {len(packs['riders'])} riders: {everything / 1e9:.2f} GB, in the app {inside / 1e6:.1f} MB, catalogue {len(text) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
