#!/usr/bin/env python3
"""The physics scenes of the tracks the web client offers, one complete file each, for the engine's tests:

    KART_RESOURCE_ROOT=… python3 track_scenes.py <folder> [-s seconds] [track …]

Each file has the practice kart in it. <folder>/list.tsv says what every scene contains or why there is none; a track that
stands in it is done, unless it is named. -s ends after that many seconds, the next call goes on."""
import json
import sys
import time
from pathlib import Path

import physics_scene
from content import listing

CHUNK, SMALL_TRACK, ANY_KART = 40, "village_R01", 0
COLUMNS = ("laps", "lap", "triangles", "cells", "sections", "labels", "obstacles", "moving", "events", "warps", "traps", "rail", "nodes", "billboards",
           "facing", "bytes", "model", "path")


def main():
    args = sys.argv[1:]
    end = time.time() + (float(args.pop(args.index("-s") + 1)) if "-s" in args else 1e9)
    args = [item for item in args if item != "-s"]
    folder, named = Path(args[0]), args[1:]
    folder.mkdir(parents=True, exist_ok=True)
    record = folder / "list.tsv"
    lines = {line.split("\t", 1)[0]: line for line in record.read_text("utf-8").splitlines()[1:]} if record.exists() else {}
    everything = [row["id"] for row in listing()["tracks"]]
    left = named or [track for track in everything if track not in lines]
    physics_scene.prepare()
    scene = physics_scene.WORK / "scenes" / "any-kart.kns"
    physics_scene.write(SMALL_TRACK, ANY_KART, 1, scene)
    kart = physics_scene.split(scene.read_bytes())[1]
    scene.unlink()
    while left and time.time() < end:
        chunk, left = left[:CHUNK], left[CHUNK:]
        for track, result in physics_scene.write_tracks(chunk, folder, kart).items():
            lines[track] = "\t".join([track, "FAILED", result] if isinstance(result, str) else [track, "ok", *(result[name] for name in COLUMNS)])
        order = {track: at for at, track in enumerate(everything)}
        record.write_text("\n".join(["\t".join(("track", "state", *COLUMNS)), *(lines[track] for track in sorted(lines, key=lambda track: order.get(track, 1e9)))]) + "\n", "utf-8")
    failed = [line for line in lines.values() if line.split("\t")[1] == "FAILED"]
    print(json.dumps({"written": len(lines) - len(failed), "failed": len(failed), "left": len(left)}))
    print("\n".join(failed))


if __name__ == "__main__":
    main()
