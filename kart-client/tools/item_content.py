"""Exports what item races add to the tracks and karts, for the Unity client.

    python3 tools/item_content.py                 everything not exported yet
    python3 tools/item_content.py fx sounds       only these (fx, sounds, award, arena, boxes or tracks, or single tracks by their ids), again

Writes into kart-client/Content/items/:
    fx.kpk                  the models of every item, how they are staged, how hits move karts
    sounds.kpk              their sounds
    targets.kpk             what lessons and missions have to be shot at, and the arrow over it
    award.kpk               the stand for the winners of every race with others
    arena.kpk               models and sounds of the rooms' other games (giants, flags, random karts)
    box-<theme>.kpk         the item boxes of a track theme
    tracks/<id>.kpk         where the boxes and traps of a track are and how they move; only of tracks that have any
The originals of kart-train may be older than the repository and lack a few items: KART_RESOURCE_ROOT (physics_scene.py).
tools/export.py puts the packs into the catalogue.
"""
from __future__ import annotations

import gzip
import json
import sys

import web_export
from export import CONTENT, document, repack

ITEMS = CONTENT / "items"
CHUNK = 60
NOTHING = "no items on this track"


def make(page, names, folder, prefix=""):
    """Exports these things with a page of tools/export/ and returns why others could not be."""
    problems = {}
    script = web_export.bundle(page)

    def receive(name, body):
        where, _, item = name.partition("/")
        if where == "failed":
            problems[item] = body.decode("utf-8", "replace")
        elif where == "item":
            found, data = repack(body)
            for warning in found["warnings"]:
                print(f"  {item}: {warning}")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{item}.kpk").write_bytes(gzip.compress(data, 7, mtime=0))
    for at in range(0, len(names), CHUNK):
        web_export.session(page, script, {"list": ",".join(prefix + name for name in names[at:at + CHUNK])}, "done", receive, 300)
    return {item: text for item, text in problems.items() if NOTHING not in text}


def main():
    wanted = sys.argv[1:] or ["fx", "sounds", "targets", "award", "arena", "tracks", "boxes"]
    problems = {}
    models = [name for name in ("fx", "sounds", "targets") if name in wanted and (len(sys.argv) > 1 or not (ITEMS / f"{name}.kpk").exists())]
    if models:
        problems |= make("itemfx.js", models, ITEMS)
    for name in ("award", "arena"):
        if name in wanted and (len(sys.argv) > 1 or not (ITEMS / f"{name}.kpk").exists()):
            problems |= make(f"{name}.js", [name], ITEMS)
    named = [name for name in wanted if name not in ("fx", "sounds", "targets", "award", "arena", "tracks", "boxes")]
    if named:
        problems |= make("itemtrack.js", named, ITEMS / "tracks")
    if "tracks" in wanted:
        rows = json.loads(web_export.export("list.js", {}, "list"))
        # Beside the packs of the tracks that have items: a list of those that have none.
        empty = ITEMS / "none.json"
        none = json.loads(empty.read_text("utf-8")) if empty.exists() and len(sys.argv) == 1 else []
        left = [row["id"] for row in rows["tracks"] + rows["doubles"] if row["id"] not in none and (len(sys.argv) > 1 or not (ITEMS / "tracks" / f"{row['id']}.kpk").exists())]
        problems |= make("itemtrack.js", left, ITEMS / "tracks") if left else {}
        empty.write_text(json.dumps(sorted({*none, *(name for name in left if not (ITEMS / "tracks" / f"{name}.kpk").exists() and name not in problems)})), "utf-8")
    if "boxes" in wanted:
        themes = {document(path)["theme"] for path in (ITEMS / "tracks").glob("*.kpk")}
        left = sorted(theme for theme in themes if len(sys.argv) > 1 or not (ITEMS / f"box-{theme}.kpk").exists())
        if left:
            problems |= make("itemfx.js", left, ITEMS, "box-")
    for item, text in problems.items():
        print(f"  {item}: {text[:600]}")
    files = [*ITEMS.glob("*.kpk"), *(ITEMS / "tracks").glob("*.kpk")]
    print(f"{len(files)} packs, {sum(path.stat().st_size for path in files) / 1e6:.1f} MB, {len(problems)} failed")


if __name__ == "__main__":
    main()
