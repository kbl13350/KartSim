"""Validate the Triton orientation/position integrator against M1, bitwise."""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")

from check_drag_integrate import prefix  # noqa: E402
from k_orientation import orientation_kernel  # noqa: E402
from physref import (  # noqa: E402
    accumulate_drift_gauge, accumulate_speed_gauge, add3, advance_reset_gauge_refill,
    apply_slip_alignment, apply_supplemental_wheel_recovery, apply_velocity_drag,
    integrate_standard_orientation, integrate_velocity, load_state, load_vehicle,
    resolve_track_collision, update_instant_acceleration_charge,
    update_obstacle_reset_timer, update_primary_reset_timers,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    vehicle, _ = load_vehicle(args.trace)
    subs = trace["substeps"][: args.limit or None]
    count = len(subs)
    lanes = 1 << max(0, (count - 1).bit_length())

    def zeros(vec, shape=None):
        return np.zeros(shape or (lanes, vec), dtype=np.float32)

    pos0, vel0, ang0 = zeros(3), zeros(3), zeros(3)
    right0, forward0, up0 = zeros(3), zeros(3), zeros(3)
    visual = zeros(1)
    free = zeros(1)
    motion = zeros(1)
    seconds_a = zeros(1)
    ref = {k: zeros(3) for k in ("pos", "ang", "right", "forward", "up")}

    for index, item in enumerate(subs):
        load_state(vehicle, item["before"], item["before"]["state"])
        force, torque, full3d, q, seconds = prefix(vehicle, item)
        r = vehicle.runtime
        b = vehicle.body
        apply_velocity_drag(vehicle, force, torque, full3d)
        integrate_velocity(vehicle, seconds, force, torque, r.integration_extra_force)
        update_instant_acceleration_charge(vehicle, seconds)
        accumulate_drift_gauge(vehicle, seconds, full3d)
        accumulate_speed_gauge(vehicle, seconds, full3d)
        advance_reset_gauge_refill(vehicle, seconds, r.currentUpdateMs)
        if not full3d:
            add3(b.linear_velocity, vehicle.wheels.surface_velocity)
            collision = resolve_track_collision(vehicle, q, item["input"])
            update_primary_reset_timers(vehicle, collision, seconds)
            update_obstacle_reset_timer(vehicle, False, seconds)
            apply_supplemental_wheel_recovery(vehicle, q)
            apply_slip_alignment(vehicle)

        pos0[index] = (b.position.x, b.position.y, b.position.z)
        vel0[index] = (b.linear_velocity.x, b.linear_velocity.y, b.linear_velocity.z)
        ang0[index] = (b.angular_velocity.x, b.angular_velocity.y, b.angular_velocity.z)
        right0[index] = (b.right.x, b.right.y, b.right.z)
        forward0[index] = (b.forward.x, b.forward.y, b.forward.z)
        up0[index] = (b.up.x, b.up.y, b.up.z)
        visual[index] = vehicle.visual_scale_mode()
        free[index] = 1.0 if r.freeOrientationLatch else 0.0
        motion[index] = r.motionMode
        seconds_a[index] = seconds

        integrate_standard_orientation(vehicle, seconds)
        ref["pos"][index] = (b.position.x, b.position.y, b.position.z)
        ref["ang"][index] = (b.angular_velocity.x, b.angular_velocity.y, b.angular_velocity.z)
        ref["right"][index] = (b.right.x, b.right.y, b.right.z)
        ref["forward"][index] = (b.forward.x, b.forward.y, b.forward.z)
        ref["up"][index] = (b.up.x, b.up.y, b.up.z)

    device = "cuda"
    t = lambda a: torch.tensor(a, device=device)  # noqa: E731
    out = {k: torch.empty((lanes, 3), device=device, dtype=torch.float32) for k in ref}
    orientation_kernel[(1,)](
        t(pos0), t(vel0), t(ang0), t(right0), t(forward0), t(up0),
        t(visual), t(free), t(motion), t(seconds_a),
        out["pos"], out["ang"], out["right"], out["forward"], out["up"], N=lanes,
    )

    ok = True
    for key in ("pos", "ang", "right", "forward", "up"):
        got = out[key].cpu().numpy()[:count]
        want = ref[key][:count]
        raw_bad = int(np.count_nonzero(got.view(np.uint32) != want.view(np.uint32)))
        # -0.0 and +0.0 compare equal everywhere in the engine; M1 differs from
        # JS on those signs too, so canonicalise before the bit comparison.
        g = (got + np.float32(0.0)).view(np.uint32)
        w = (want + np.float32(0.0)).view(np.uint32)
        bad = int(np.count_nonzero(g != w))
        rows = int(np.count_nonzero(np.any(g != w, axis=1)))
        print(f"{key:8s} {count * 3 - bad}/{count * 3} bits exact, {count - rows}/{count} rows exact"
              f"  ({raw_bad} sign-of-zero bits)")
        if bad:
            ok = False
            for index in np.nonzero(np.any(g != w, axis=1))[0][:3]:
                print(f"   {index}: got {got[index]} want {want[index]}")
    print(f"substeps {count}, lanes {lanes}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
