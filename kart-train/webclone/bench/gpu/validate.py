"""Compare the Python float32 reference against a JS substep trace."""

from __future__ import annotations

import argparse
import json
import math
import sys

from physref import NUMBER_INDEX, FLAG_INDEX, load_vehicle, load_state, substep


def flat_state(v) -> dict:
    out = {}
    b = v.body
    for name in ("position", "linear_velocity", "angular_velocity", "right", "forward", "up"):
        vec = getattr(b, name)
        out[f"body.{name}"] = [vec.x, vec.y, vec.z]
    w = v.wheels
    out["wheels.hit"] = [1 if x else 0 for x in w.hit]
    out["wheels.compression"] = list(w.compression)
    out["wheels.compression_delta"] = list(w.compression_delta)
    out["wheels.grounded"] = [1 if w.grounded else 0]
    for i in range(4):
        out[f"wheels.normal{i}"] = [w.normals[i].x, w.normals[i].y, w.normals[i].z]
    out["wheels.average_normal"] = [w.average_normal.x, w.average_normal.y, w.average_normal.z]
    out["wheels.surface_velocity"] = [w.surface_velocity.x, w.surface_velocity.y, w.surface_velocity.z]
    out["wheels.aux"] = [w.auxiliary_direction.x, w.auxiliary_direction.y, w.auxiliary_direction.z]
    for name, idx in NUMBER_INDEX.items():
        out[f"rt.{name}"] = [v.runtime.numbers[idx]]
    for name, idx in FLAG_INDEX.items():
        out[f"fl.{name}"] = [v.runtime.flags[idx]]
    out["state.drifting"] = [1 if v.state.get("drifting") else 0]
    out["state.driftTime"] = [v.state.get("driftTime", 0.0)]
    out["state.driftDirection"] = [v.state.get("driftDirection", 0)]
    return out


def expected_state(snapshot: dict, state: dict) -> dict:
    out = {}
    b = snapshot["body"]
    for name, key in (("position", "position"), ("linear_velocity", "linearVelocity"),
                      ("angular_velocity", "angularVelocity"), ("right", "right"),
                      ("forward", "forward"), ("up", "up")):
        vec = b[key]
        out[f"body.{name}"] = [vec["x"], vec["y"], vec["z"]]
    w = snapshot["wheels"]
    out["wheels.hit"] = [1 if x else 0 for x in w["hit"]]
    out["wheels.compression"] = list(w["compression"])
    out["wheels.compression_delta"] = list(w["compressionDelta"])
    out["wheels.grounded"] = [1 if w["grounded"] else 0]
    for i in range(4):
        n = w["normals"][i]
        out[f"wheels.normal{i}"] = [n["x"], n["y"], n["z"]]
    for key, name in (("averageNormal", "wheels.average_normal"), ("surfaceVelocity", "wheels.surface_velocity"),
                      ("auxiliaryDirection", "wheels.aux")):
        vec = w[key]
        out[name] = [vec["x"], vec["y"], vec["z"]]
    numbers = snapshot["runtime"]["numbers"]
    for key, idx in NUMBER_INDEX.items():
        out[f"rt.{key}"] = [float(numbers.get(str(idx), 0.0))]
    flags = snapshot["runtime"]["flags"]
    for key, idx in FLAG_INDEX.items():
        out[f"fl.{key}"] = [int(flags.get(str(idx), 0))]
    out["state.drifting"] = [1 if state.get("drifting") else 0]
    out["state.driftTime"] = [state.get("driftTime", 0.0)]
    out["state.driftDirection"] = [state.get("driftDirection", 0)]
    return out


def compare(expected: dict, actual: dict, tol: float):
    diffs = []
    for key, want in expected.items():
        got = actual.get(key)
        if got is None:
            diffs.append((key, want, None))
            continue
        for a, b in zip(want, got):
            if isinstance(a, float) or isinstance(b, float):
                if not (math.isfinite(a) and math.isfinite(b) and abs(a - b) <= tol):
                    diffs.append((key, want, got))
                    break
            elif a != b:
                diffs.append((key, want, got))
                break
    return diffs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--tol", type=float, default=0.0)
    parser.add_argument("--stop-on-first", action="store_true", default=False)
    args = parser.parse_args()

    vehicle, trace = load_vehicle(args.trace)
    bad = 0
    for index, item in enumerate(trace["substeps"][: args.limit]):
        load_state(vehicle, item["before"], item["state"] if "state" in item else item["before"]["state"])
        substep(vehicle, item["seconds"], item["input"], item["queries"])
        want = expected_state(item["after"], item["after"]["state"])
        got = flat_state(vehicle)
        diffs = compare(want, got, args.tol)
        if diffs:
            bad += 1
            print(f"substep {index}: {len(diffs)} mismatched fields")
            for key, w, g in diffs[:12]:
                print(f"   {key}: want {w} got {g}")
            if args.stop_on_first:
                break
        elif index < 5 or index == args.limit - 1:
            print(f"substep {index}: exact")
    print(f"{args.limit - bad}/{min(args.limit, len(trace['substeps']))} substeps exact")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
