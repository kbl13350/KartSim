"""Validate the DFx.y road-drag factor against the M1 reference, bitwise."""

from __future__ import annotations

import sys

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")

from physref import (  # noqa: E402
    V3, Vehicle, apply_velocity_drag, f, integrate_velocity,
)
from k_drag_integrate import drag_integrate_kernel  # noqa: E402
from road_factor import from_tag  # noqa: E402


TAGS = [None, "DF1", "DF0.5", "DF1.0", "DF2.0", "DF3.0", "DF0.9", "df1.0"]
GROUNDED = [True, True, True, True, True, True, False, True]


def check_parser() -> int:
    want = {
        None: 1.0, "DF1": 1.0, "DF0.5": 0.5, "DF1.0": 1.0,
        "DF2.0": 2.0, "DF3.0": 3.0, "DF4.5": 4.5,
        # The game computes 9 * f32(0.1), not the decimal literal 0.9.
        "DF0.9": f(f(9) * f(0.1)), "df1.0": 1.0,
        "": 1.0, "DF1.5x": 1.0, "DF10.0": 1.0,
    }
    bad = 0
    for tag, expected in want.items():
        got = from_tag(tag)
        if got != f(expected):
            print(f"FAIL from_tag({tag!r}) = {got!r}, want {f(expected)!r}")
            bad += 1
    print(f"parser cases: {len(want) - bad}/{len(want)} exact")
    return bad


def check_drag() -> int:
    lanes = 1 << max(0, (len(TAGS) - 1).bit_length())
    vel = np.array([
        [31.5, -0.25, 88.25], [44.0, 0.5, 101.0], [55.5, 0.0, 77.75],
        [22.25, 1.0, 66.5], [38.75, -1.5, 120.5], [47.25, 0.25, 95.0],
        [52.0, 2.0, 84.5], [29.0, 0.75, 99.25],
    ], dtype=np.float32)
    ang = np.array([
        [0.25, -0.5, 1.25], [-0.75, 1.5, 0.5], [1.0, -1.25, -0.25],
        [0.5, 0.25, -1.5], [-1.25, 0.75, 1.0], [0.125, -0.625, 2.0],
        [1.5, -0.125, 0.75], [-0.25, 1.25, -0.5],
    ], dtype=np.float32)
    force = np.array([
        [120.0, -18.0, 340.0], [-90.0, 12.0, 220.0], [500.0, 0.0, -75.0],
        [30.0, -4.0, 160.0], [260.0, 9.0, 410.0], [-140.0, 20.0, 90.0],
        [75.0, -7.0, 300.0], [180.0, 3.0, -120.0],
    ], dtype=np.float32)
    torque = np.array([
        [3.0, -1.5, 7.0], [-2.0, 4.0, 1.0], [0.5, 2.5, -3.0],
        [6.0, 0.0, 2.0], [-4.0, 1.0, 5.0], [1.5, -2.0, 0.0],
        [-3.0, 3.5, -6.0], [2.0, -0.5, 4.0],
    ], dtype=np.float32)
    extra = np.array([
        [0.5, -0.25, 1.0], [-0.75, 0.5, 2.0], [1.25, 0.0, -0.5],
        [0.0, 0.25, 0.75], [-1.0, 0.5, 1.5], [0.25, -0.5, 0.0],
        [2.0, 1.0, -1.25], [-0.25, 0.0, 0.5],
    ], dtype=np.float32)

    tuning = {"airFriction": 0.0125, "mass": 168.0}
    runtime = {"liveDragFactor": 0.85, "dragScale": 1.15, "catchupDragScale": 1.05}
    seconds = 0.008

    def pad(a):
        out = np.zeros((lanes, 3), dtype=np.float32)
        out[:len(TAGS)] = a
        return out

    vel, ang, force, torque, extra = map(pad, (vel, ang, force, torque, extra))
    live = np.zeros(lanes, dtype=np.float32)
    scale = np.zeros(lanes, dtype=np.float32)
    catchup = np.zeros(lanes, dtype=np.float32)
    road = np.ones(lanes, dtype=np.float32)
    air = np.zeros(lanes, dtype=np.float32)
    mass = np.zeros(lanes, dtype=np.float32)
    secs = np.zeros(lanes, dtype=np.float32)
    apply_road = np.zeros(lanes, dtype=np.float32)
    for i in range(lanes):
        live[i] = runtime["liveDragFactor"]
        scale[i] = runtime["dragScale"]
        catchup[i] = runtime["catchupDragScale"]
        road[i] = from_tag(TAGS[i]) if i < len(TAGS) else 1.0
        air[i] = tuning["airFriction"]
        mass[i] = tuning["mass"]
        secs[i] = seconds
        apply_road[i] = 1.0 if i < len(TAGS) and GROUNDED[i] else 0.0

    device = "cuda"
    tensors = [torch.tensor(a, device=device) for a in (vel, ang, force, torque, extra)]
    scalars = [torch.tensor(a, device=device) for a in
               (live, scale, catchup, road, air, mass, secs, apply_road)]
    out_v = torch.empty((lanes, 3), device=device, dtype=torch.float32)
    out_a = torch.empty((lanes, 3), device=device, dtype=torch.float32)
    drag_integrate_kernel[(1,)](*tensors, *scalars, out_v, out_a, N=lanes)

    ref_v = np.zeros((lanes, 3), dtype=np.float32)
    ref_a = np.zeros((lanes, 3), dtype=np.float32)
    for i in range(len(TAGS)):
        v = Vehicle()
        v.tuning = tuning
        v.runtime.liveDragFactor = runtime["liveDragFactor"]
        v.runtime.dragScale = runtime["dragScale"]
        v.runtime.catchupDragScale = runtime["catchupDragScale"]
        v.wheels.grounded = GROUNDED[i]
        v.wheels.surface = TAGS[i]
        v.body.linear_velocity = V3(*map(float, vel[i]))
        v.body.angular_velocity = V3(*map(float, ang[i]))
        force_v = V3(*map(float, force[i]))
        torque_v = V3(*map(float, torque[i]))
        extra_v = V3(*map(float, extra[i]))
        apply_velocity_drag(v, force_v, torque_v, False)
        integrate_velocity(v, seconds, force_v, torque_v, extra_v)
        ref_v[i] = (v.body.linear_velocity.x, v.body.linear_velocity.y, v.body.linear_velocity.z)
        ref_a[i] = (v.body.angular_velocity.x, v.body.angular_velocity.y, v.body.angular_velocity.z)

    got_v = out_v.cpu().numpy()[:len(TAGS)]
    got_a = out_a.cpu().numpy()[:len(TAGS)]
    want_v = ref_v[:len(TAGS)]
    want_a = ref_a[:len(TAGS)]
    bad = int(np.count_nonzero(got_v.view(np.uint32) != want_v.view(np.uint32))
              + np.count_nonzero(got_a.view(np.uint32) != want_a.view(np.uint32)))
    for i, tag in enumerate(TAGS):
        same = (got_v[i].view(np.uint32) == want_v[i].view(np.uint32)).all() and \
               (got_a[i].view(np.uint32) == want_a[i].view(np.uint32)).all()
        print(f"{'OK ' if same else 'BAD'} {str(tag):>6} grounded={GROUNDED[i]:d} "
              f"factor={road[i]:.1f} "
              f"v={got_v[i].tolist()}")
    return 1 if bad else 0


def main() -> int:
    failed = check_parser()
    failed += check_drag()
    print("ALL EXACT" if failed == 0 else "MISMATCH")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
