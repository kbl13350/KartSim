"""Exports what is heard of a kart while it is driven and around a track, for the Unity client.

    python3 tools/sound_content.py                everything not exported yet
    python3 tools/sound_content.py common karts   only these (common, karts, tracks, pets, engines, around or one engine-<name>), again

Writes into kart-client/Content/sounds/:
    common.kpk              the sounds all karts share, those of the roads, of the start, the laps and the warnings
    karts.kpk               which engine each kart is heard with, and its generation
    tracks.kpk              which sounds stand beside each track and where
    pets.kpk                what flying pets say when they come
    engine-<name>.kpk       the sounds of one engine; what it lacks is in engine-common.kpk
    around-<number>.kpk     one sound beside tracks; tracks.kpk tells which
The originals of kart-train may be older than the repository: KART_RESOURCE_ROOT (physics_scene.py).
tools/export.py puts the packs into the catalogue.
"""
from __future__ import annotations

import gzip
import json
import sys
import zlib
from urllib.parse import quote

import web_export
from driving_content import plain
from export import CONTENT, repack
from physics_scene import WORK

SOUNDS = CONTENT / "sounds"
PARTS = WORK / "sounds"
CHUNK = 120


def save(name, body):
    SOUNDS.mkdir(parents=True, exist_ok=True)
    (SOUNDS / f"{name}.kpk").write_bytes(gzip.compress(repack(body)[1], 7, mtime=0))


def around(path):
    """The packs' names have to do without the Korean letters of the files'."""
    return f"around-{zlib.crc32(path.encode('utf-8')):08x}"


def make(script, names, receive, query=None):
    problems = {}

    def take(name, body):
        where, _, item = name.partition("/")
        if where == "failed":
            problems[item] = body.decode("utf-8", "replace")
        elif where == "item":
            receive(item, body)
    web_export.session("sounds.js", script, {"list": ",".join(quote(name, safe="") for name in names), **(query or {})}, "done", take, 300)
    return problems


def table(script, name, query=None):
    """One of the page's tables; kept in .work/sounds for the names of the packs."""
    path = PARTS / f"{name}.json"
    PARTS.mkdir(parents=True, exist_ok=True)
    problems = make(script, [name.partition("-")[0]], lambda _, body: path.write_bytes(body), query)
    if problems:
        raise SystemExit(str(problems)[:800])
    for problem in (found := json.loads(path.read_text("utf-8")))["problems"]:
        print(f"  {name}: {problem[:400]}")
    return found["rows"]


def karts(script):
    rows, engines = table(script, "karts"), {}
    for row in rows:
        engines.setdefault(row["engine"].lower(), []).append(row)
    save("karts", plain({"kind": "engines", "engines": [{"id": f"engine-{name}", "karts": [row["id"] for row in found], "grades": [row["grade"] for row in found]}
                                                        for name, found in sorted(engines.items())]}))


def tracks(script):
    listed, rows = json.loads(web_export.export("list.js", {}, "list")), []
    ids = [row["id"] for row in listed["tracks"] + listed["doubles"]]
    for at in range(0, len(ids), CHUNK):
        rows += table(script, f"tracks-{at}", {"ids": ",".join(ids[at:at + CHUNK])})
    for row in rows:
        for sound in row["around"] + row["events"]:
            sound["pack"] = around(sound.pop("path"))
    save("tracks", plain({"kind": "around", "trackSounds": rows}))


def main():
    wanted, again = sys.argv[1:] or ["common", "karts", "tracks", "pets", "engines", "around"], len(sys.argv) > 1
    script, problems = web_export.bundle("sounds.js"), {}
    needed = lambda name: name in wanted and (again or not (SOUNDS / f"{name}.kpk").exists())
    if left := [name for name in ("common", "pets") if needed(name)]:
        problems |= make(script, left, save)
    if needed("karts"):
        karts(script)
    if needed("tracks"):
        tracks(script)
    # The packs' names have no capitals, the game finds its files only with them.
    engines = [f"engine-{name}" for name in sorted({row["engine"] for row in json.loads((PARTS / "karts.json").read_text("utf-8"))["rows"]} | {"common"})]
    left = [name for name in engines if name.lower() in wanted or "engines" in wanted and not (SOUNDS / f"{name.lower()}.kpk").exists()]
    if left:
        problems |= make(script, left, lambda item, body: save(item.lower(), body))
    if "around" in wanted:
        files = {sound["path"] for path in PARTS.glob("tracks-*.json") for row in json.loads(path.read_text("utf-8"))["rows"] for sound in row["around"] + row["events"]}
        left = [f"around-{path.rpartition('/')[2]}" for path in sorted(files) if not (SOUNDS / f"{around(path)}.kpk").exists()]
        problems |= make(script, left, lambda item, body: save(around(f"sound_/fx/surround/{item.partition("-")[2]}"), body)) if left else {}
    for item, text in problems.items():
        print(f"  {item}: {text[:600]}")
    files = [*SOUNDS.glob("*.kpk")]
    print(f"{len(files)} packs, {sum(path.stat().st_size for path in files) / 1e6:.1f} MB, {len(problems)} failed")


if __name__ == "__main__":
    main()
