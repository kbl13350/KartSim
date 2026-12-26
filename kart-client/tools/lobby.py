#!/usr/bin/env python3
"""Writes what the lobby's home page shows out of the game packs: pictures (.work/plates/home-*), the film before the
login and the room behind the lobby (tools/export/lobby.js, track.js). tools/webui.py packs them afterwards."""
import json, sys
from web_export import WORK, bundle, session

PLATES = WORK / "plates"

def main():
    wanted, others = sys.argv[1:] or ["pictures", "room", "intro"], []
    def receive(name, body):
        kind, _, item = name.partition("/")
        if kind == "picture": (PLATES / f"{item}.png").write_bytes(body) if body[:4] == b"\x89PNG" else (PLATES / f"{item}.jpg").write_bytes(body)
        elif kind == "home": (PLATES / "home.json").write_bytes(body)
        elif kind == "intro": (PLATES / "home-intro.webm").write_bytes(body)
        elif kind == "item": (PLATES / f"home-{item}.pack").write_bytes(body)
        elif kind == "place": (PLATES / f"home-{item}.json").write_bytes(body)
        elif kind == "others": others.append(body.decode())
        elif kind in ("length", "failed"): print(kind, body.decode())
        else: print(name, len(body))
    for part in wanted:
        page = "track.js" if part == "room" else "lobby.js"
        script = bundle(page)
        session(page, script, {"list": "room"} if part == "room" else {"do": part}, "done", receive, 400)
        for rooms in others if part == "room" else []: session(page, script, {"list": rooms}, "done", receive, 400)
    print({file.name: file.stat().st_size for file in PLATES.glob("home*") if file.suffix != ".png"}, len(list(PLATES.glob("home-*.png"))), "pictures")

if __name__ == "__main__": main()
