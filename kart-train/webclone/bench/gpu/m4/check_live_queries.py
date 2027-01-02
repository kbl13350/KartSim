"""Replay every recorded substep with live ray queries and compare to the trace."""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np

sys.path.insert(0, ".")
sys.path.insert(0, "m2")
sys.path.insert(0, "m3")

from live_queries import LiveQueryStream, Scene  # noqa: E402
from physref import load_state, load_vehicle, substep  # noqa: E402
from validate import compare, expected_state, flat_state  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--tris", required=True)
    parser.add_argument("--cells", required=True)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    vehicle, _ = load_vehicle(args.trace)
    scene = Scene(args.tris, args.cells)
    scene.physics_version = trace.get("physicsVersion", 1)
    subs = trace["substeps"][: args.limit or None]
    bad = 0
    queries = 0
    hit_bad = 0
    hit_total = 0
    for index, item in enumerate(subs):
        load_state(vehicle, item["before"], item["before"]["state"])
        recorded = item["queries"]
        obb = [q.get("hits") or [] for q in recorded if q["k"] == "obb"]
        stream = LiveQueryStream(scene, obb)
        substep(vehicle, item["seconds"], item["input"], stream)
        queries += len(stream.requests)
        recorded_hits = [q["hit"] for q in recorded if q["k"] == "ray"]
        if len(recorded_hits) != len(stream.results):
            print(f"substep {index}: {len(stream.results)} live rays vs "
                  f"{len(recorded_hits)} recorded")
            bad += 1
            continue
        for live, want in zip(stream.results, recorded_hits):
            hit_total += 1
            if not hit_equal(live, want):
                hit_bad += 1
                if hit_bad <= 3:
                    print(f"substep {index}: hit mismatch live={live} want={want}")
        want = expected_state(item["after"], item["after"]["state"])
        diffs = compare(want, flat_state(vehicle), 0.0)
        if diffs:
            bad += 1
            print(f"substep {index}: {len(diffs)} fields differ "
                  f"({len(stream.requests)} live rays)")
            for key, w, g in diffs[:8]:
                print(f"   {key}: want {w} got {g}")
            if bad >= 3:
                break
    print(f"{len(subs) - bad}/{len(subs)} substeps exact, "
          f"{hit_total - hit_bad}/{hit_total} hit payloads exact, {queries} live rays")
    return 0 if bad == 0 else 1


def _bits(values):
    return np.asarray(values, np.float32).view(np.uint32).tolist()


def hit_equal(live, want):
    if (live is None) != (want is None):
        return False
    if live is None:
        return True
    for key in ("p", "n", "sv", "aux"):
        if _bits(live[key]) != _bits(want[key]):
            return False
    if _bits([live["f"]]) != _bits([want["f"]]):
        return False
    return live.get("a") == want.get("a") and bool(live.get("obs")) == bool(want.get("obs"))


if __name__ == "__main__":
    sys.exit(main())
