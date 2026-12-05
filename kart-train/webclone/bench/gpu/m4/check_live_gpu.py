"""Replay recorded substeps through the fully GPU-resident live path."""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np

sys.path.insert(0, ".")
sys.path.insert(0, "m2")
sys.path.insert(0, "m3")

from live_device import LiveDevice  # noqa: E402
from live_queries import Scene  # noqa: E402
from physref import load_state, load_vehicle  # noqa: E402
from validate import compare, expected_state, flat_state  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--tris", required=True)
    parser.add_argument("--cells", required=True)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--skip", type=int, default=0,
                        help="skip recorded substeps that contain OBB hits")
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    trace["__path__"] = args.trace
    scene = Scene(args.tris, args.cells)
    subs = trace["substeps"][args.skip: args.limit or None]
    device = LiveDevice(trace, scene, 1)
    vehicle, _ = load_vehicle(args.trace)
    bad = 0
    for index, item in enumerate(subs):
        load_state(vehicle, item["before"], item["before"]["state"])
        device.upload_env(0, vehicle)
        inp = item["input"]
        device.set_input(
            np.array([inp["forward"]], np.float32),
            np.array([inp["reverse"]], np.float32),
            np.array([inp["rawSteer"]], np.float32),
            np.array([1.0 if inp["steeringInverted"] else 0.0], np.float32),
        )
        now_ms = float(int(item["now"]) & 0xFFFFFFFF)
        device.s["n"][19].fill_(now_ms)
        device.now_i[0] = int(now_ms)
        device.s["n"][20].fill_(float(inp.get("reverse", 0)))
        device.prepare_substep()
        device.substep(0)
        snap = device.snapshot_packed()
        load_state(vehicle, snap, snap["state"])
        want = expected_state(item["after"], item["after"]["state"])
        diffs = compare(want, flat_state(vehicle), 0.0)
        diffs = [d for d in diffs if not (
            d[0] == "rt.resultCrashAnchorMs"
            and float(d[1][0]) >= 4294967295.0
            and float(d[2][0]) >= 4294967295.0)]
        if diffs:
            bad += 1
            print(f"substep {index}: {len(diffs)} fields differ")
            for key, w, g in diffs[:8]:
                print(f"   {key}: want {w} got {g}")
    print(f"{len(subs) - bad}/{len(subs)} GPU-live substeps exact")
    if device.overflow.item():
        print("GPU ray grid overflow flag set")
        return 1
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
