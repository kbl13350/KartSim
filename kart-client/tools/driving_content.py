"""Exports what karts show while they are driven (flames, waves, trails, sparks, tyre marks, dust …), for the Unity client.

    python3 tools/driving_content.py                 everything not exported yet
    python3 tools/driving_content.py common karts    only these (common, tuning, karts, roads, boosters, skids, coats or one booster-<type>, skid-<item> or coat-<number>), again

Writes into kart-client/Content/driving/:
    common.kpk              what is the same for all karts
    karts.kpk               which effects each kart has and where, and what the garage's lamps and flames are; a type of booster is named there as its pack is
    booster-<number>.kpk    the flames of one type of booster
    skid-<item>.kpk         the tyre marks of an item
    coat-<number>.kpk       the picture that a coating mirrors in a kart; karts.kpk tells which
    tuning.kpk              what tells before the start that a kart is tuned
    roads.kpk               the parts of the tracks' roads that raise dust or water or let a kart slide
The originals of kart-train may be older than the repository: KART_RESOURCE_ROOT (physics_scene.py).
tools/export.py puts the packs into the catalogue.
"""
from __future__ import annotations

import gzip
import json
import struct
import sys
import time
import zlib
from urllib.parse import quote

import web_export
from export import CONTENT, repack
from physics_scene import WORK

DRIVING = CONTENT / "driving"
PARTS = WORK / "driving"
CHUNK = 100


def pack_name(booster):
    """The packs' names have to do without the Chinese and other letters of some boosters'."""
    return f"booster-{zlib.crc32(booster.encode('utf-8')):08x}"


def save(name, body):
    found, data = repack(body)
    for warning in found["warnings"]:
        print(f"  {name}: {warning}")
    DRIVING.mkdir(parents=True, exist_ok=True)
    (DRIVING / f"{name}.kpk").write_bytes(gzip.compress(data, 7, mtime=0))


def plain(document):
    """A pack without pictures or models."""
    text = json.dumps({"textures": [], "warnings": [], **document}, ensure_ascii=False).encode("utf-8")
    return struct.pack("<I", len(text)) + text


def make(page, script, names, receive, wait=300):
    """Runs the page for these things and returns why some could not be exported."""
    problems = {}

    def take(name, body):
        where, _, item = name.partition("/")
        if where == "failed":
            problems[item] = body.decode("utf-8", "replace")
        elif where == "item":
            receive(item, body)
    web_export.session(page, script, {"list": ",".join(names)}, "done", take, wait)
    return problems


def karts(script, again):
    """The table of all karts, a part after the other: what is there already is kept in .work/driving."""
    PARTS.mkdir(parents=True, exist_ok=True)
    if again:
        for path in PARTS.glob("karts-*.json"):
            path.unlink()
    total, problems = len(json.loads(web_export.export("list.js", {}, "list"))["karts"]), {}
    wanted = [f"karts-{at}-{min(at + CHUNK, total)}" for at in range(0, total, CHUNK)]
    begun = time.time()
    for name in wanted:
        if not (PARTS / f"{name}.json").exists():
            if time.time() - begun > 200:
                raise SystemExit("not through with the karts yet: run it again")
            problems |= make("drivefx.js", script, [name], lambda item, body: (PARTS / f"{item}.json").write_bytes(body))
    rows = []
    for name in wanted:
        part = json.loads((PARTS / f"{name}.json").read_text("utf-8"))
        rows += part["rows"]
        problems |= part["problems"]
    found = extras(script)
    for row in rows:
        for booster in row["boosters"]:
            if booster["type"].startswith("12main2"):
                booster["fitting"] = True  # the garage may put another flame here
            booster["type"] = pack_name(booster["type"])
        row.pop("title")
    save("karts", plain({"kind": "drivingKarts", "drivingKarts": rows, "drivingLamps": found["lamps"], "drivingCoatings": found["coats"], "drivingFlames": [{**flame, "type": pack_name(flame["type"])} for flame in found["flames"]]}))
    return problems


def extras(script=None):
    """What the garage puts on karts (kept in .work/driving)."""
    path = PARTS / "extras.json"
    if not path.exists():
        PARTS.mkdir(parents=True, exist_ok=True)
        for item, text in make("drivefx.js", script or web_export.bundle("drivefx.js"), ["extras"], lambda _, body: path.write_bytes(body)).items():
            raise SystemExit(f"{item}: {text}")
    return json.loads(path.read_text("utf-8"))


def roads(script):
    """What the tracks' roads raise, one track after the other; kept in .work/driving like the karts."""
    PARTS.mkdir(parents=True, exist_ok=True)
    rows = json.loads(web_export.export("list.js", {}, "list"))
    names = [row["id"] for row in rows["tracks"] + rows["doubles"]]
    left, problems, begun = [name for name in names if not (PARTS / f"roads-{name}.json").exists()], {}, time.time()
    for at in range(0, len(left), CHUNK):
        if time.time() - begun > 200:
            raise SystemExit("not through with the tracks yet: run it again")
        problems |= make("drivefx.js", script, [f"roads-{name}" for name in left[at:at + CHUNK]], lambda item, body: (PARTS / f"{item}.json").write_bytes(body))
    blob, rows = bytearray(), []
    for name in names:
        path = PARTS / f"roads-{name}.json"
        found = json.loads(path.read_text("utf-8")) if path.exists() else {"kinds": []}
        for kind in found["kinds"]:
            corners = struct.pack(f"<{len(kind['corners'])}f", *kind["corners"])
            kind["corners"] = {"at": len(blob), "bytes": len(corners)}
            blob += corners
        if found["kinds"]:
            rows.append(found)
    save("roads", plain({"kind": "drivingRoads", "drivingRoads": rows}) + bytes(blob))
    return problems


def boosters():
    """The types of booster that any kart has or the garage puts on one, by the names of their packs."""
    found = {flame["type"] for flame in extras()["flames"]}
    for path in PARTS.glob("karts-*.json"):
        for row in json.loads(path.read_text("utf-8"))["rows"]:
            found |= {booster["type"] for booster in row["boosters"]}
    return {pack_name(name): name for name in sorted(found)}


def main():
    wanted, again = sys.argv[1:] or ["common", "tuning", "karts", "roads", "boosters", "skids", "coats"], len(sys.argv) > 1
    problems, script = {}, web_export.bundle("drivefx.js")
    for name in ("common", "tuning"):
        if name in wanted and (again or not (DRIVING / f"{name}.kpk").exists()):
            problems |= make("drivefx.js", script, [name], save)
    if "karts" in wanted and (again or not (DRIVING / "karts.kpk").exists()):
        problems |= karts(script, False)
    if "roads" in wanted and (again or not (DRIVING / "roads.kpk").exists()):
        problems |= roads(script)
    names = boosters()
    picked = [name for name in names if name in wanted or "boosters" in wanted and not (DRIVING / f"{name}.kpk").exists()]
    if picked:
        problems |= make("drivefx.js", script, [quote(f"booster-{names[name]}", safe="") for name in picked], lambda item, body: save(pack_name(item.split("-", 1)[1]), body))
    found = extras(script)
    own = [("skids", f"skid-{item}") for item in found["skids"]] + [("coats", f"coat-{number}") for number in sorted({coat["picture"] for coat in found["coats"]})]
    left = [name for kind, name in own if name in wanted or kind in wanted and not (DRIVING / f"{name}.kpk").exists()]
    if left:
        problems |= make("drivefx.js", script, left, save)
    for item, text in problems.items():
        print(f"  {item}: {text[:600]}")
    files = [*DRIVING.glob("*.kpk")]
    print(f"{len(files)} packs, {sum(path.stat().st_size for path in files) / 1e6:.1f} MB, {len(problems)} failed")


if __name__ == "__main__":
    main()
