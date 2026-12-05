"""Chain substeps without frame-level updates and report the frame delta."""

from __future__ import annotations

import argparse
import json
import sys

from physref import load_vehicle, load_state, substep
from validate import flat_state, expected_state, compare


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--run", type=int, default=8)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    vehicle, _ = load_vehicle(args.trace)
    base = args.offset
    first = trace["substeps"][base]
    load_state(vehicle, first["before"], first["before"]["state"])
    for item in trace["substeps"][base: base + args.run]:
        substep(vehicle, item["seconds"], item["input"], item["queries"])
    got = flat_state(vehicle)
    last = trace["substeps"][base + args.run - 1]
    want = expected_state(last["after"], last["after"]["state"])
    diffs = compare(want, got, 0.0)
    print(f"chained {args.run} substeps: {len(diffs)} fields differ")
    for key, w, g in diffs[:20]:
        print(f"   {key}: want {w} got {g}")

    nxt = trace["substeps"][base + args.run]
    before_next = expected_state(nxt["before"], nxt["before"]["state"])
    frame_delta = compare(before_next, want, 0.0)
    print(f"frame update changes {len(frame_delta)} fields")
    for key, w, g in frame_delta[:30]:
        print(f"   {key}: {g} -> {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
