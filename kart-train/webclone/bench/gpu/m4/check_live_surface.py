"""Live scene attributes -> road drag / surface codes, bitwise where numeric."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")
sys.path.insert(0, "m3")
sys.path.insert(0, "m4")

from k_drag_integrate import drag_integrate_kernel  # noqa: E402
from live_queries import LiveQueryStream, Scene  # noqa: E402
from physref import (  # noqa: E402
    TIRE_ROAD_TABLE, V3, Vehicle, apply_velocity_drag, integrate_velocity,
    load_state, load_vehicle, substep,
)
from road_factor import from_tag  # noqa: E402
from run_frame import SURFACE_CODES  # noqa: E402


def cast_down(scene: Scene, triangle: list, index: int):
    centre = np.mean(np.array(triangle[:9], np.float32).reshape(3, 3), axis=0)
    # Short probe along the normal: a tall ray can hit a stacked deck above.
    normal = scene.normal[index]
    origin = (centre + normal * np.float32(0.1)).astype(np.float32)
    move = (-normal * np.float32(0.2)).astype(np.float32)
    o, m, fraction, index = scene.rays([origin], [move], [0])
    if not np.isfinite(fraction[0]):
        return None
    return scene.hit_dict(o[0], m[0], fraction[0], index[0])


def check_dump(path: str, cells_path: str, vehicle_trace: str | None) -> int:
    data = json.load(open(path, encoding="utf-8"))
    scene = Scene(path, cells_path)
    wanted = {"DF0.5", "DF0.1", "DF3.0", "slip"}
    seen = {}
    candidates = {}
    for index, surface in enumerate(scene.surface):
        if surface in wanted:
            candidates.setdefault(surface, []).append(index)
    for surface, indices in candidates.items():
        roadlike = [i for i in indices if scene.normal[i][1] > 0.6]
        index = (roadlike or indices)[0]
        seen[surface] = (index, data["triangles"][index])
    failed = 0
    for surface, (index, triangle) in seen.items():
        hit = cast_down(scene, triangle, index)
        if hit is None or (hit.get("a") or {}).get("surface") != surface:
            print(f"FAIL {surface}: live hit {hit}")
            failed += 1
            continue
        if surface == "slip":
            code = SURFACE_CODES["slip"]
            if code != 4 or TIRE_ROAD_TABLE[4] == TIRE_ROAD_TABLE[0]:
                print("FAIL slip surface code / tire table")
                failed += 1
            else:
                print(f"OK   {surface}: code={code} tire={TIRE_ROAD_TABLE[4][0]}")
            continue
        factor = from_tag(surface)
        failed += check_drag(surface, factor)
    if vehicle_trace:
        failed += check_live_step(scene, data, vehicle_trace)
    print(f"{os.path.basename(path)}: {len(seen)} surface tags, {failed} failures")
    return failed


def check_live_step(scene: Scene, data: dict, vehicle_trace: str) -> int:
    trace = json.load(open(vehicle_trace, encoding="utf-8"))
    vehicle, _ = load_vehicle(vehicle_trace)
    snapshot = trace["substeps"][0]["before"]
    failed = 0
    for tag in ("DF0.5", "DF0.1", "DF3.0"):
        indices = [i for i, value in enumerate(scene.surface)
                   if value == tag and scene.normal[i][1] > 0.6]
        if not indices:
            continue
        index = indices[0]
        triangle = data["triangles"][index]
        centre = np.mean(np.array(triangle[:9], np.float32).reshape(3, 3), axis=0)
        normal = scene.normal[index]
        load_state(vehicle, snapshot, snapshot["state"])
        vehicle.body.position = V3(*(centre + normal * np.float32(0.05)))
        vehicle.body.up = V3(*normal)
        forward = np.array([0, 0, 1], np.float32)
        forward = forward - normal * np.dot(forward, normal)
        forward = forward / np.linalg.norm(forward)
        vehicle.body.forward = V3(*forward)
        vehicle.body.right = V3(*np.cross(forward, normal))
        vehicle.body.linear_velocity = V3()
        vehicle.body.angular_velocity = V3()
        stream = LiveQueryStream(scene, [])
        substep(vehicle, 0.002, trace["substeps"][0]["input"], stream)
        okay = vehicle.wheels.grounded and vehicle.wheels.surface == tag
        print(f"{'OK ' if okay else 'FAIL'} live substep {tag}: "
              f"grounded={vehicle.wheels.grounded} surface={vehicle.wheels.surface} "
              f"rays={len(stream.requests)}")
        failed += 0 if okay else 1
    return failed


def check_drag(surface: str, factor: float) -> int:
    vel = np.array([[38.75, -1.5, 120.5]], np.float32)
    ang = np.array([[-1.25, 0.75, 1.0]], np.float32)
    force = np.array([[260.0, 9.0, 410.0]], np.float32)
    torque = np.array([[-4.0, 1.0, 5.0]], np.float32)
    extra = np.array([[-1.0, 0.5, 1.5]], np.float32)
    air, mass, seconds = 0.0125, 168.0, 0.008
    live, scale, catchup = 0.85, 1.15, 1.05

    device = "cuda"
    t = lambda a: torch.tensor(a, device=device)
    out_v = torch.empty((1, 3), device=device)
    out_a = torch.empty((1, 3), device=device)
    drag_integrate_kernel[(1,)](
        t(vel), t(ang), t(force), t(torque), t(extra),
        t([live]), t([scale]), t([catchup]), t([factor]), t([air]), t([mass]),
        t([seconds]), t([1.0]), out_v, out_a, N=1)

    v = Vehicle()
    v.tuning = {"airFriction": air, "mass": mass}
    v.runtime.liveDragFactor = live
    v.runtime.dragScale = scale
    v.runtime.catchupDragScale = catchup
    v.wheels.grounded = True
    v.wheels.surface = surface
    v.body.linear_velocity = V3(*map(float, vel[0]))
    v.body.angular_velocity = V3(*map(float, ang[0]))
    fv, tv = V3(*map(float, force[0])), V3(*map(float, torque[0]))
    apply_velocity_drag(v, fv, tv, False)
    integrate_velocity(v, seconds, fv, tv, V3(*map(float, extra[0])))
    want_v = np.array([[v.body.linear_velocity.x, v.body.linear_velocity.y,
                        v.body.linear_velocity.z]], np.float32)
    want_a = np.array([[v.body.angular_velocity.x, v.body.angular_velocity.y,
                        v.body.angular_velocity.z]], np.float32)
    got_v, got_a = out_v.cpu().numpy(), out_a.cpu().numpy()
    if got_v.view(np.uint32).tolist() != want_v.view(np.uint32).tolist() or \
       got_a.view(np.uint32).tolist() != want_a.view(np.uint32).tolist():
        print(f"FAIL {surface} factor={factor}: got {got_v} want {want_v}")
        return 1
    print(f"OK   {surface}: factor={factor} drag bit-exact")
    return 0


def check_synthetic_slip() -> int:
    triangle = [-1, 0, -1, 1, 0, -1, 0, 0, 1, 1.0, "slip", None]
    with tempfile.TemporaryDirectory() as folder:
        tris = os.path.join(folder, "tris.json")
        cells = os.path.join(folder, "cells.json")
        json.dump({"trackId": "synthetic", "triangles": [triangle]}, open(tris, "w"))
        json.dump({"trackId": "synthetic", "cells": [[0, [0]]]}, open(cells, "w"))
        scene = Scene(tris, cells)
        hit = cast_down(scene, triangle, 0)
        okay = hit is not None and (hit.get("a") or {}).get("surface") == "slip"
        print(f"{'OK ' if okay else 'FAIL'} synthetic slip hit: {(hit or {}).get('a')}")
        return 0 if okay else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tris", action="append", default=[])
    parser.add_argument("--cells", action="append", default=[])
    parser.add_argument("--vehicle-trace", default="")
    args = parser.parse_args()
    if len(args.tris) != len(args.cells):
        parser.error("pass matching --tris/--cells pairs")
    failed = 0
    for tris, cells in zip(args.tris, args.cells):
        failed += check_dump(tris, cells, args.vehicle_trace or None)
    failed += check_synthetic_slip()
    print("ALL EXACT" if failed == 0 else f"{failed} FAILURES")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
