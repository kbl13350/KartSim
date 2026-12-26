#!/usr/bin/env python3
"""Writes the player's room (小屋) out of the game packs with tools/export/myroom.js.

    python3 tools/myroom.py [windows] [tables] [rooms] [walk]

windows, tables: the windows of the room and what they list, into .work/myroom-art; tools/webui_myroom.py packs that for the desktop.
rooms, walk:     Content/rooms/walk-<id>.kpk (what stops a walking rider in each room) and Content/rooms/walk.kpk (the strides).
tools/export.py puts the list of all into the app (myroom.json).
"""
import gzip, json, sys
from export import CONTENT, repack
from web_export import WORK, bundle, session

ART = WORK / "myroom-art"

def main():
    wanted, about = sys.argv[1:] or ["windows", "tables", "rooms", "walk"], {}
    ART.mkdir(exist_ok=True)
    (CONTENT / "rooms").mkdir(exist_ok=True)
    def receive(name, body):
        kind, _, item = name.partition("/")
        if kind == "picture": (ART / f"{item}.png").write_bytes(body)
        elif kind == "item": (CONTENT / "rooms" / ("walk.kpk" if item == "walk" else f"walk-{item}.kpk")).write_bytes(gzip.compress(repack(body)[1], 7, mtime=0))
        elif kind == "place": about.setdefault("places", {})[item] = json.loads(body)
        elif kind == "ids": about["ids"] = body.decode()
        elif kind != "done": (ART / f"{kind}.json").write_bytes(body)
    script = bundle("myroom.js")
    for part in wanted:
        session("myroom.js", script, {"part": part, "list": "all"}, "done", receive, 400)
        if part == "rooms":
            session("myroom.js", script, {"part": part, "list": about["ids"]}, "done", receive, 400)
            (ART / "places.json").write_text(json.dumps(about["places"], separators=(",", ":")))
    print({file.name: file.stat().st_size for file in ART.glob("*.json")}, len(list(ART.glob("*.png"))), "pictures;", len(list((CONTENT / "rooms").glob("walk*"))), "files in", CONTENT / "rooms")

if __name__ == "__main__": main()
