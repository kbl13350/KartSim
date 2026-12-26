#!/usr/bin/env python3
"""Do the packs hold the physics that kart-native/tests/tracks/run.py compared with the web? Every track pack's two parts of
the scene file against the dumps that run left in its work folder, byte for byte, and the kart packs of its five karts.
  python3 tests/pack_scenes.py <work folder of run.py> [<content folder>]"""
import gzip
import json
import re
import struct
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path


def parts(path, *names):
    raw = gzip.decompress(path.read_bytes())
    length = struct.unpack_from("<I", raw, 4)[0]
    document, blob = json.loads(raw[8:8 + length]), memoryview(raw)[8 + length:]
    return [bytes(blob[document[name]["at"]:document[name]["at"] + document[name]["bytes"]]) if name in document else None for name in names]


def check_track(scene, pack):
    said = re.search(r"\bhead=(\d+)", scene.with_suffix(".txt").read_text())
    whole, head = scene.read_bytes(), int(said.group(1))
    return parts(pack, "physicsHead", "physicsTail") == [whole[:head], whole[head:]]


def check_kart(part, pack): return parts(pack, "physicsKart") == [part.read_bytes()]


def main():
    work = Path(sys.argv[1]) / "scenes"
    content = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent.parent / "Content"
    dumps = max((path for path in work.iterdir() if path.is_dir()), key=lambda path: path.stat().st_mtime)
    jobs = [(check_track, scene, content / "tracks" / f"{scene.stem}.kpk") for scene in sorted(dumps.glob("*.kns"))]
    jobs += [(check_kart, part, content / "karts" / f"{part.stem}.kpk") for part in sorted(work.glob("*.part"))]
    without = [pack.name for _, _, pack in jobs if not pack.exists()]
    jobs = [job for job in jobs if job[2].exists()]
    with ProcessPoolExecutor(2) as pool:
        bad = [pack.name for (_, _, pack), same in zip(jobs, pool.map(check, jobs)) if not same]
    print(f"{len(jobs) - len(bad)} of {len(jobs)} packs hold the compared physics" + (f"; not: {' '.join(bad)}" if bad else "") + (f"; no pack: {' '.join(without)}" if without else ""))
    return bool(bad)


def check(job): return job[0](*job[1:])


if __name__ == "__main__": sys.exit(main())
