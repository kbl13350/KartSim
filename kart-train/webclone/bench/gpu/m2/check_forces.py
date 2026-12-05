"""Validate the Triton suspension / longitudinal force kernels against M1."""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")

from k_longitudinal import longitudinal_kernel  # noqa: E402
from k_suspension import suspension_kernel  # noqa: E402
from physref import (  # noqa: E402
    V3, QueryStream, add3, apply_longitudinal, apply_reset_surface_request,
    apply_suspension, f, load_state, load_vehicle, probe_wheels, rebuild_body_state,
    scan_special_road, update_drift_windows, update_state_timer_seconds,
)


def prefix(v, item):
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
        if not full3d and r.hwContact and not v.wheels.grounded:
            normal = r.special_normal
            hover = V3(f(normal.x * f(-10)), f(normal.y * f(-10)), f(normal.z * f(-10)))
            for factor in (r.liveForwardAccel, r.driveScale, f(1.5)):
                hover.x = f(hover.x * factor)
                hover.y = f(hover.y * factor)
                hover.z = f(hover.z * factor)
            add3(force, hover)
    return force, torque, full3d, seconds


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

    def z(shape):
        return np.zeros(shape, dtype=np.float32)

    # suspension inputs
    force0, torque0, up = z((lanes, 3)), z((lanes, 3)), z((lanes, 3))
    hit, comp, delta = z((lanes, 4)), z((lanes, 4)), z((lanes, 4))
    normals = z((lanes, 4, 3))
    spring, posd, negd = z(lanes), z(lanes), z(lanes)
    half_w, half_l = z(lanes), z(lanes)
    gravity = z((lanes, 3))
    mass, seconds_a = z(lanes), z(lanes)
    # longitudinal inputs
    fwd_in, rev_in = z(lanes), z(lanes)
    live_accel, drive_scale = z(lanes), z(lanes)
    physics_state, anim_slot = z(lanes), z(lanes)
    fwd_speed, right_speed, body_speed = z(lanes), z(lanes), z(lanes)
    cached_kmh, mass_g = z(lanes), z(lanes)
    draft, reverse_acc = z(lanes), z(lanes)
    locked, hw, grounded, instant, one_drift, active_drift = (z(lanes) for _ in range(6))
    avg_normal, special_normal, right, forward, body_up, vel = (
        z((lanes, 3)) for _ in range(6))
    consts = {}
    for key in ("startForwardAccelSpeed", "transAccelFactor", "boostAccelFactor",
                "driftBoostMulAccelFactor", "dualMulAccelFactor", "instAccelFactor",
                "wallCollGaugeMinVelBound", "driftEscapeForce", "backwardAccel",
                "gripBrake", "slipBrake", "useTransformBooster"):
        consts[key] = z(lanes)

    ref_sus_force, ref_sus_torque = z((lanes, 3)), z((lanes, 3))
    ref_force, ref_reverse, ref_vel = z((lanes, 3)), z(lanes), z((lanes, 3))

    for index, item in enumerate(subs):
        load_state(vehicle, item["before"], item["before"]["state"])
        force, torque, full3d, seconds = prefix(vehicle, item)
        b, r, w = vehicle.body, vehicle.runtime, vehicle.wheels
        force0[index] = (force.x, force.y, force.z)
        torque0[index] = (torque.x, torque.y, torque.z)
        up[index] = (b.up.x, b.up.y, b.up.z)
        hit[index] = [1.0 if x else 0.0 for x in w.hit]
        comp[index] = w.compression
        delta[index] = w.compression_delta
        normals[index] = [(n.x, n.y, n.z) for n in w.normals]
        spring[index] = r.suspensionSpring
        posd[index] = r.suspensionPositiveDamping
        negd[index] = r.suspensionNegativeDamping
        half_w[index] = vehicle.shape["rawHalfWidth"]
        half_l[index] = vehicle.shape["rawHalfLength"]
        gravity[index] = (r.gravity.x, r.gravity.y, r.gravity.z)
        mass[index] = vehicle.tuning["mass"]
        seconds_a[index] = seconds

        apply_suspension(vehicle, seconds, force, torque)
        ref_sus_force[index] = (force.x, force.y, force.z)
        ref_sus_torque[index] = (torque.x, torque.y, torque.z)

        # longitudinal snapshot
        fwd_in[index] = item["input"]["forward"]
        rev_in[index] = item["input"]["reverse"]
        live_accel[index] = r.liveForwardAccel
        drive_scale[index] = r.driveScale
        physics_state[index] = r.physicsState
        anim_slot[index] = r.animationSlot
        fwd_speed[index] = r.localForwardSpeed
        right_speed[index] = r.localRightSpeed
        body_speed[index] = r.bodySpeed
        cached_kmh[index] = r.cachedDisplaySpeedKmh
        mass_g[index] = r.massGravityForce
        draft[index] = r.draftAccelerationScale
        reverse_acc[index] = r.reverseAccumulator
        locked[index] = 1.0 if (r.raceMotionLocked or r.pressProtected1C0) else 0.0
        hw[index] = 1.0 if r.hwContact else 0.0
        grounded[index] = 1.0 if w.grounded else 0.0
        instant[index] = 1.0 if r.instantAccelerationActive else 0.0
        one_drift[index] = 1.0 if r.oneSubstepDrift else 0.0
        active_drift[index] = 1.0 if r.activeDrift else 0.0
        avg_normal[index] = (w.average_normal.x, w.average_normal.y, w.average_normal.z)
        special_normal[index] = (r.special_normal.x, r.special_normal.y, r.special_normal.z)
        right[index] = (b.right.x, b.right.y, b.right.z)
        forward[index] = (b.forward.x, b.forward.y, b.forward.z)
        body_up[index] = (b.up.x, b.up.y, b.up.z)
        vel[index] = (b.linear_velocity.x, b.linear_velocity.y, b.linear_velocity.z)
        for key, arr in consts.items():
            arr[index] = float(vehicle.tuning.get(key, 0.0)) if key != "useTransformBooster" \
                else (1.0 if vehicle.tuning.get(key) else 0.0)

        force_v = V3(force.x, force.y, force.z)
        apply_longitudinal(vehicle, seconds, item["input"], force_v)
        ref_force[index] = (force_v.x, force_v.y, force_v.z)
        ref_reverse[index] = r.reverseAccumulator
        ref_vel[index] = (b.linear_velocity.x, b.linear_velocity.y, b.linear_velocity.z)

    device = "cuda"
    t = lambda a: torch.tensor(a, device=device)  # noqa: E731
    o_f = torch.empty((lanes, 3), device=device, dtype=torch.float32)
    o_t = torch.empty((lanes, 3), device=device, dtype=torch.float32)
    suspension_kernel[(1,)](
        t(force0), t(torque0), t(up), t(hit), t(comp), t(delta), t(normals),
        t(spring), t(posd), t(negd), t(half_w), t(half_l), t(gravity), t(mass), t(seconds_a),
        o_f, o_t, N=lanes)

    report("suspension force", o_f, ref_sus_force, count)
    report("suspension torque", o_t, ref_sus_torque, count)

    o_f2 = torch.empty((lanes, 3), device=device, dtype=torch.float32)
    o_rev = torch.empty((lanes,), device=device, dtype=torch.float32)
    o_vel = torch.empty((lanes, 3), device=device, dtype=torch.float32)
    longitudinal_kernel[(1,)](
        t(ref_sus_force), t(avg_normal), t(special_normal), t(right), t(forward), t(body_up), t(vel),
        t(fwd_in), t(rev_in), t(live_accel), t(drive_scale), t(physics_state), t(anim_slot),
        t(fwd_speed), t(right_speed), t(body_speed), t(cached_kmh), t(mass_g), t(draft),
        t(reverse_acc), t(locked), t(hw), t(grounded), t(instant), t(one_drift), t(active_drift),
        *(t(consts[k]) for k in consts),
        t(seconds_a), o_f2, o_rev, o_vel, N=lanes)

    report("longitudinal force", o_f2, ref_force, count)
    report("reverse accumulator", o_rev.view(-1, 1), ref_reverse.reshape(-1, 1), count)
    report("velocity after brake", o_vel, ref_vel, count)
    return 0


def report(name, got_t, want, count):
    got = got_t.cpu().numpy()[:count]
    want = want[:count]
    raw = int(np.count_nonzero(got.view(np.uint32) != want.view(np.uint32)))
    g = (got + np.float32(0.0)).view(np.uint32)
    w = (want + np.float32(0.0)).view(np.uint32)
    bad = int(np.count_nonzero(g != w))
    total = g.size
    rows_g = g.reshape(count, -1)
    rows_w = w.reshape(count, -1)
    rows = int(np.count_nonzero(np.any(rows_g != rows_w, axis=1)))
    print(f"{name:22s} {total - bad}/{total} bits exact, {count - rows}/{count} rows exact "
          f"({raw} sign-of-zero bits)")


if __name__ == "__main__":
    sys.exit(main())
