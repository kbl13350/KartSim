#!/usr/bin/env python3
"""Exports the course of the team that drives a race of 勇者组队竞速赛 the other way round, and both teams' start lines:

    python3 tools/brave_course.py                 writes kart-client/Content/items/brave.kpk; then tools/export.py puts it into the catalogue

The scenery and the road are those of the track's own pack. KART_NATIVE: the kart-native that makes the scenes (dump-track.ts with `@brave`)."""
import gzip
import json
import struct

import physics_scene
from export import CONTENT

TRACK = "village_R07"


def start(scene):
    """The start line of a scene: position and forward (track-scene.ts, WRLD: two sections, how many laps, then the line)."""
    if scene.count(b"WRLD") != 1:
        raise SystemExit("the scene's start line is not where it was")
    return struct.unpack_from("<6d", scene, scene.index(b"WRLD") + 4 + 8 + 4 + 8)


def main():
    physics_scene.prepare()
    folder = physics_scene.WORK / "scenes"
    found = {}
    for name, result in physics_scene.write_tracks([TRACK, TRACK + "@brave"], folder).items():
        if not isinstance(result, dict):
            raise SystemExit(f"{name}: {result}")
        found[name] = ((folder / f"{name}.kns").read_bytes(), int(result["head"]))
    (own, _), (other, head) = found[TRACK], found[TRACK + "@brave"]
    blob = other + b"\0" * (-len(other) % 4)
    document = json.dumps({"id": "brave", "kind": "brave", "physicsHead": {"at": 0, "bytes": head}, "physicsTail": {"at": head, "bytes": len(other) - head},
                           "starts": [*start(own), *start(other)]}).encode()
    document += b" " * (-len(document) % 4)
    path = CONTENT / "items" / "brave.kpk"
    path.write_bytes(gzip.compress(b"KPK1" + struct.pack("<I", len(document)) + document + blob, 9, mtime=0))
    print(f"{path.name}: {path.stat().st_size / 1e6:.2f} MB, start lines {start(own)} and {start(other)}")


if __name__ == "__main__":
    main()
