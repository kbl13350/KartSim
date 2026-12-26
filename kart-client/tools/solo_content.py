"""Exports what only races of one's own need, for the Unity client:

    python3 tools/solo_content.py            everything
    python3 tools/solo_content.py speeds     only this

Writes into kart-client/Content/solo/:
    speeds.kpk      what each speed level changes in the numbers a kart drives with
    duels.kpk       the recordings of the opponents of 赛道对决 and their portraits
    formula.kpk     the rounds of 极速方程: drivers, their numbers, the pit lanes, and its pictures
"python3 tools/solo_content.py check <file>" writes what the web client makes of every kart at every level and with what the
garage can do to it, for the client's -dev-speeds. tools/export.py puts the packs into the catalogue.
"""
from __future__ import annotations

import gzip
import json
import struct
import sys

from physics_scene import CLIENT, GAME, HERE, NATIVE, RESOURCES, WORK, run

import export
import web_export

SOLO = export.CONTENT / "solo"


def head(source, name, expose):
    """A tool over the newest web client's own modules, bundled for Node."""
    WORK.mkdir(exist_ok=True)
    run(["node", NATIVE / "tools" / "bundle-head.mjs", GAME, CLIENT, HERE / "solo" / source, WORK / name, expose])
    return WORK / name


def write(name, document, blob=b""):
    text = json.dumps({"kind": "solo", "id": name, **document}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    SOLO.mkdir(parents=True, exist_ok=True)
    path = SOLO / f"{name}.kpk"
    path.write_bytes(gzip.compress(b"KPK1" + struct.pack("<I", len(text)) + text + blob, 9, mtime=0))
    print(f"{path.name}: {path.stat().st_size / 1e3:.0f} kB")


def speeds(check=None):
    out = WORK / "speeds.json"
    pets = WORK / "speeds-pets.json"
    pets.write_text(json.dumps(export.document(export.CONTENT / "wear" / "petDriving.kpk")["petDriving"]))
    print(run(["node", head("speeds.ts", "speeds.mjs", "generated/vehicle.js:c40"), out, RESOURCES / "webclone" / "KartSim-src" / "client", *([check, pets, HERE.parent / "Unity" / "Assets" / "StreamingAssets" / "Game" / "garage.json"] if check else [])]).strip())
    if not check: write("speeds", {"speeds": json.loads(out.read_text())})


def duels():
    missions = json.loads((GAME.parent / "server-go" / "internal" / "data" / "timeattack" / "missions.json").read_text("utf-8"))
    stages = [stage for event in missions["duels"] for stage in event["stages"]]
    found = {}
    def ask(part, names):
        def take(name, body):
            if "/" in name: found[name] = body
            elif json.loads(body or b"{}").get("missing"): raise SystemExit(f"not found: {body}")
        web_export.session("tamodes.js", web_export.bundle("tamodes.js"), {"part": part, "list": ",".join(names)}, "done", take, 240)
    ask("duels", sorted({stage["ksv"] for stage in stages}))
    ask("portraits", sorted({str(stage["npc"]["characterId"]) for stage in stages}))
    blob, runs, portraits = b"", [], []
    for name, body in sorted(found.items()):
        kind, _, name = name.partition("/")
        place = {"data": {"at": len(blob), "bytes": len(body)}}
        if kind == "file": runs.append({"name": name.removesuffix(".ksv"), **place})
        else:
            who, pose = name.split("_")
            portraits.append({"character": int(who), "beaten": pose == "1", **place})
        blob += body + b"\0" * (-len(body) % 4)
    write("duels", {"runs": runs, "portraits": portraits}, blob)


def formula():
    found = {}
    web_export.session("tamodes.js", web_export.bundle("tamodes.js"), {"part": "formula"}, "done", found.__setitem__, 240)
    data = json.loads(found.pop("formula"))
    if data.pop("missing"): print("not found:", found)
    blob, pictures = b"", []
    for name, body in sorted(found.items()):
        if not name.startswith("picture/"): continue
        pictures.append({"name": name.partition("/")[2], "data": {"at": len(blob), "bytes": len(body)}})
        blob += body + b"\0" * (-len(body) % 4)
    write("formula", {"formula": data["rounds"], "formulaArt": pictures}, blob)


PARTS = {"speeds": speeds, "duels": duels, "formula": formula}

if __name__ == "__main__":
    if sys.argv[1:2] == ["check"]: speeds(sys.argv[2])
    else:
        for part in sys.argv[1:] or PARTS: PARTS[part]()
