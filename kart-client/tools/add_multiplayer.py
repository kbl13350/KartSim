#!/usr/bin/env python3
"""Adds what a multiplayer race needs (the MULT block of kart-native/tools/dump-scene.ts) to kart packs that were exported
before that block existed; packs that have it stay untouched, so it may be run again at any time.
  python3 tools/add_multiplayer.py [folder with *.kpk]        default: the content folder's karts
A pack's driving data ends where the block belongs, so nothing is exported again."""
import base64
import gzip
import json
import struct
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import physics_scene

SPEEDS = {"physicsKart": "7", "physicsKart4": "4"}


def patch(path, blocks):
    raw = gzip.decompress(path.read_bytes())
    if raw[:4] != b"KPK1":
        return f"{path.name}: not a pack"
    length = struct.unpack_from("<I", raw, 4)[0]
    document, blob = json.loads(raw[8:8 + length]), raw[8 + length:]
    parts = {}
    for name, speed in SPEEDS.items():
        if name in document:
            at, size = document[name]["at"], document[name]["bytes"]
            part = blob[at:at + size]
            if b"MULT" not in part:
                parts[name] = part + base64.b64decode(blocks[speed])
    if not parts:
        return None
    # export.py puts these parts last: take the old ones off the end, else leave them behind unused.
    references = [document[name] for name in SPEEDS if name in document]
    first = min(reference["at"] for reference in references)
    held = sum(reference["bytes"] + -reference["bytes"] % 4 for reference in references)
    keep = {name: parts.get(name, blob[document[name]["at"]:document[name]["at"] + document[name]["bytes"]]) for name in SPEEDS if name in document}
    out = bytearray(blob[:first] if first + held == len(blob) else blob)
    out.extend(b"\0" * (-len(out) % 4))
    for name, data in keep.items():
        document[name] = {"at": len(out), "bytes": len(data)}
        out.extend(data + b"\0" * (-len(data) % 4))
    text = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    temporary = path.with_suffix(".part")
    temporary.write_bytes(gzip.compress(b"KPK1" + struct.pack("<I", len(text)) + text + bytes(out), 7, mtime=0))
    temporary.replace(path)
    return "patched"


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else physics_scene.HERE.parent / "Content" / "karts"
    packs = sorted(folder.glob("*.kpk"))
    if not packs:
        raise SystemExit(f"no kart packs in {folder}")
    physics_scene.prepare()
    tool, table = physics_scene.bundle(physics_scene.NATIVE / "tools" / "kart-mult.ts", "kart-mult.mjs"), physics_scene.WORK / "kart-mult.json"
    print(physics_scene.run(["node", tool, table, ",".join(sorted(set(SPEEDS.values()))), *(pack.stem for pack in packs)]).strip())
    blocks = json.loads(table.read_text("utf-8"))
    without = [pack.stem for pack in packs if pack.stem not in blocks]
    with ProcessPoolExecutor(4) as pool:
        jobs = [pool.submit(patch, pack, blocks[pack.stem]) for pack in packs if pack.stem in blocks]
        results = [job.result() for job in jobs]
    print(f"{results.count('patched')} packs patched, {results.count(None)} had it already, {len(without)} karts without numbers {without[:10]}")
    for problem in {result for result in results if result not in ("patched", None)}:
        print(problem)


if __name__ == "__main__":
    main()
