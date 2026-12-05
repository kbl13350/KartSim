"""Validate the Triton drag/integrate kernel against the M1 reference, bitwise."""

from __future__ import annotations

import argparse
import json
import math
import sys

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")

from physref import (  # noqa: E402
    V3, QueryStream, Vehicle, add3, apply_airborne, apply_booster_charge_surface,
    apply_longitudinal, apply_reset_surface_request, apply_road_consumers,
    apply_steering_and_tires, apply_suspension, apply_velocity_drag, f,
    integrate_velocity, load_state, load_vehicle, probe_wheels, rebuild_body_state,
    scan_special_road, update_drift_windows, update_speed_charge_eligibility,
    update_state_timer_seconds,
)
from k_drag_integrate import drag_integrate_kernel  # noqa: E402


def prefix(v: Vehicle, item: dict):
    """Mirror advancePhysicsSubstep up to (excluding) apply_velocity_drag."""
    q = QueryStream(item["queries"])
    r = v.runtime
    seconds = f(item["seconds"])
    full3d = r.motionMode in (2, 3)
    update_state_timer_seconds(v, seconds)
    update_drift_windows(v, seconds)
    scan_special_road(v, q)
    force = V3()
    torque = V3()
    rebuild_body_state(v, force, torque)
    probe_wheels(v, q, full3d)
    if r.motionMode == 0 and v.wheels.rail:
        r.motionMode = 1
        r.railCaptureDelay = f(0.009999999776482582)
    apply_reset_surface_request(v)
    if v.wheels.grounded or r.mrContact or r.hwContact:
        if not full3d:
            if r.hwContact and not v.wheels.grounded:
                normal = r.special_normal
                hover = V3(f(normal.x * f(-10)), f(normal.y * f(-10)), f(normal.z * f(-10)))
                for factor in (r.liveForwardAccel, r.driveScale, f(1.5)):
                    hover.x = f(hover.x * factor)
                    hover.y = f(hover.y * factor)
                    hover.z = f(hover.z * factor)
                add3(force, hover)
            apply_suspension(v, seconds, force, torque)
            if not r.driveSteeringSuppressed:
                apply_longitudinal(v, seconds, item["input"], force)
            if r.delayedDriftRequest:
                r.delayedDriftRequest = False
                if r.driftDecay <= 0:
                    r.activeDrift = True
                    r.triggerPhase = True
                    r.driftTailLatch = r.localForwardSpeed > 0
            if not r.driveSteeringSuppressed:
                apply_steering_and_tires(v, seconds, item["input"], force, torque)
        apply_road_consumers(v, seconds, force)
        apply_booster_charge_surface(v)
    elif not full3d:
        apply_airborne(v, force, torque)
        r.activeDrift = False
        r.oneSubstepDrift = False
        r.triggerPhase = False
        r.steeringEnvelope = 0.0
    update_speed_charge_eligibility(v, full3d)
    return force, torque, full3d, q, seconds


def road_factor(tag: str | None) -> float:
    if tag and len(tag) == 5 and tag[:2] == "DF" and tag[3] == ".":
        return f(f(ord(tag[2]) - 48) + f(f(ord(tag[4]) - 48) * f(0.1)))
    return f(1)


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

    def zeros(shape):
        return np.zeros(shape, dtype=np.float32)

    vel0 = zeros((lanes, 3))
    ang0 = zeros((lanes, 3))
    force = zeros((lanes, 3))
    torque = zeros((lanes, 3))
    extra = zeros((lanes, 3))
    live_drag = zeros(lanes)
    drag_scale = zeros(lanes)
    catchup = zeros(lanes)
    rf = zeros(lanes)
    air = zeros(lanes)
    mass = zeros(lanes)
    seconds_a = zeros(lanes)
    apply_road = zeros(lanes)
    ref_vel = zeros((lanes, 3))
    ref_ang = zeros((lanes, 3))

    for index, item in enumerate(subs):
        load_state(vehicle, item["before"], item["before"]["state"])
        force_v, torque_v, full3d, _, _ = prefix(vehicle, item)
        r = vehicle.runtime
        b = vehicle.body
        vel0[index] = (b.linear_velocity.x, b.linear_velocity.y, b.linear_velocity.z)
        ang0[index] = (b.angular_velocity.x, b.angular_velocity.y, b.angular_velocity.z)
        force[index] = (force_v.x, force_v.y, force_v.z)
        torque[index] = (torque_v.x, torque_v.y, torque_v.z)
        extra[index] = (r.integration_extra_force.x, r.integration_extra_force.y,
                        r.integration_extra_force.z)
        live_drag[index] = r.liveDragFactor
        drag_scale[index] = r.dragScale
        catchup[index] = r.catchupDragScale
        rf[index] = road_factor(vehicle.wheels.surface)
        air[index] = vehicle.tuning["airFriction"]
        mass[index] = vehicle.tuning["mass"]
        seconds_a[index] = item["seconds"]
        apply_road[index] = 1.0 if (full3d or vehicle.wheels.grounded) else 0.0

        apply_velocity_drag(vehicle, force_v, torque_v, full3d)
        integrate_velocity(vehicle, item["seconds"], force_v, torque_v, r.integration_extra_force)
        ref_vel[index] = (b.linear_velocity.x, b.linear_velocity.y, b.linear_velocity.z)
        ref_ang[index] = (b.angular_velocity.x, b.angular_velocity.y, b.angular_velocity.z)

    device = "cuda"
    tensors = [torch.tensor(a, device=device) if a.ndim == 2 else torch.tensor(a, device=device)
               for a in (vel0, ang0, force, torque, extra)]
    scalars = [torch.tensor(a, device=device) for a in
               (live_drag, drag_scale, catchup, rf, air, mass, seconds_a, apply_road)]
    out_v = torch.empty((lanes, 3), device=device, dtype=torch.float32)
    out_a = torch.empty((lanes, 3), device=device, dtype=torch.float32)
    drag_integrate_kernel[(1,)](*tensors, *scalars, out_v, out_a, N=lanes)

    got_v = out_v.cpu().numpy()[:count]
    got_a = out_a.cpu().numpy()[:count]
    want_v = ref_vel[:count]
    want_a = ref_ang[:count]

    bad_v = int(np.count_nonzero(got_v.view(np.uint32) != want_v.view(np.uint32)))
    bad_a = int(np.count_nonzero(got_a.view(np.uint32) != want_a.view(np.uint32)))
    frames_bad = int(np.count_nonzero(np.any(got_v.view(np.uint32) != want_v.view(np.uint32), axis=1)
                                      | np.any(got_a.view(np.uint32) != want_a.view(np.uint32), axis=1)))
    print(f"substeps {count}, lanes {lanes}")
    print(f"linear velocity bits: {count * 3 - bad_v}/{count * 3} exact")
    print(f"angular velocity bits: {count * 3 - bad_a}/{count * 3} exact")
    print(f"substeps fully exact: {count - frames_bad}/{count}")
    if frames_bad:
        for index in np.nonzero(np.any(got_v.view(np.uint32) != want_v.view(np.uint32), axis=1))[0][:3]:
            print(f"  {index}: got {got_v[index]} want {want_v[index]}")
    return 0 if frames_bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
