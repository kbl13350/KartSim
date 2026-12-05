"""Validate k_collision against M1 on the recorded races."""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")

from k_collision import collision_kernel  # noqa: E402
from physref import (  # noqa: E402
    V3, QueryStream, add3, accumulate_drift_gauge, accumulate_speed_gauge,
    advance_reset_gauge_refill, apply_booster_charge_surface, apply_longitudinal,
    apply_reset_surface_request, apply_road_consumers, apply_slip_alignment,
    apply_steering_and_tires, apply_supplemental_wheel_recovery, apply_suspension,
    apply_velocity_drag, f, integrate_velocity,
    load_state, load_vehicle, probe_wheels, rebuild_body_state,
    resolve_track_collision, scan_special_road, subtract3, update_collision_gauge_owners,
    update_drift_windows, update_instant_acceleration_charge, update_obstacle_reset_timer,
    update_primary_reset_timers, update_speed_charge_eligibility,
    update_state_timer_seconds,
)

SURFACE_CODES = {"slip": 4}


def advance_to_collision(vehicle, item):
    load_state(vehicle, item["before"], item["before"]["state"])
    q = QueryStream(item["queries"])
    r = vehicle.runtime
    seconds = f(item["seconds"])
    full3d = r.motionMode in (2, 3)
    update_state_timer_seconds(vehicle, seconds)
    update_drift_windows(vehicle, seconds)
    scan_special_road(vehicle, q)
    force = V3()
    torque = V3()
    rebuild_body_state(vehicle, force, torque)
    probe_wheels(vehicle, q, full3d)
    if r.motionMode == 0 and vehicle.wheels.rail:
        r.motionMode = 1
        r.railCaptureDelay = f(0.009999999776482582)
    apply_reset_surface_request(vehicle)
    if vehicle.wheels.grounded or r.mrContact or r.hwContact:
        if not full3d:
            if r.hwContact and not vehicle.wheels.grounded:
                normal = r.special_normal
                hover = V3(f(normal.x * f(-10)), f(normal.y * f(-10)), f(normal.z * f(-10)))
                for factor in (r.liveForwardAccel, r.driveScale, f(1.5)):
                    hover.x = f(hover.x * factor)
                    hover.y = f(hover.y * factor)
                    hover.z = f(hover.z * factor)
                add3(force, hover)
            apply_suspension(vehicle, seconds, force, torque)
            if not r.driveSteeringSuppressed:
                apply_longitudinal(vehicle, seconds, item["input"], force)
            if r.delayedDriftRequest:
                r.delayedDriftRequest = False
                if r.driftDecay <= 0:
                    r.activeDrift = True
                    r.triggerPhase = True
                    r.driftTailLatch = r.localForwardSpeed > 0
            if not r.driveSteeringSuppressed:
                apply_steering_and_tires(vehicle, seconds, item["input"], force, torque)
        apply_road_consumers(vehicle, seconds, force)
        apply_booster_charge_surface(vehicle)
    elif not full3d:
        from physref import apply_airborne
        apply_airborne(vehicle, force, torque)
        r.activeDrift = False
        r.oneSubstepDrift = False
        r.triggerPhase = False
        r.steeringEnvelope = 0.0
    update_speed_charge_eligibility(vehicle, full3d)
    apply_velocity_drag(vehicle, force, torque, full3d)
    integrate_velocity(vehicle, seconds, force, torque, r.integration_extra_force)
    update_instant_acceleration_charge(vehicle, seconds)
    accumulate_drift_gauge(vehicle, seconds, full3d)
    accumulate_speed_gauge(vehicle, seconds, full3d)
    advance_reset_gauge_refill(vehicle, seconds, r.currentUpdateMs)
    if not full3d:
        add3(vehicle.body.linear_velocity, vehicle.wheels.surface_velocity)
    return q, seconds, full3d


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--chunk", type=int, default=256)
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    vehicle, _ = load_vehicle(args.trace)
    tuning = trace["tuning"]
    subs = trace["substeps"][: args.limit or None]
    count = len(subs)
    lanes = 1 << max(0, (count - 1).bit_length())
    hit_max = max([len(q.get("hits") or []) for s in subs for q in s["queries"] if q["k"] == "obb"] or [0])
    K = max(1, 1 << max(0, (hit_max - 1).bit_length()))

    def z(*dims):
        return np.zeros(dims, dtype=np.float32)

    right = z(lanes, 3)
    forward = z(lanes, 3)
    up = z(lanes, 3)
    vel = z(lanes, 3)
    ang = z(lanes, 3)
    sv = z(lanes, 3)
    obb_valid = np.zeros((lanes, K), dtype=np.int32)
    obb_normal = z(lanes, K, 3)
    inp_forward = z(lanes)
    inp_steer = z(lanes)
    inp_inverted = np.zeros(lanes, dtype=np.int32)
    grounded = z(lanes)
    mr = z(lanes)
    hw = z(lanes)
    contacts = np.zeros(lanes, dtype=np.int32)
    surface = np.zeros(lanes, dtype=np.int32)
    b44 = z(lanes)
    avg_normal = z(lanes, 3)
    rec_valid = np.zeros((lanes, 4), dtype=np.int32)
    rec_hit = np.zeros((lanes, 4), dtype=np.int32)
    current_ms = z(lanes)
    crash_anchor = z(lanes)
    crash_count = z(lanes)
    env = z(lanes)
    b6c = z(lanes)
    motion_strength = z(lanes)
    audio_strength = z(lanes)
    steer_audio = z(lanes)
    pending = z(lanes)
    drift_elapsed = z(lanes)
    drift_tail = z(lanes)
    drift_window = z(lanes)
    tach_marker = z(lanes)
    strong = z(lanes)
    motion_hit = z(lanes)
    race_locked = z(lanes)
    active_drift = z(lanes)
    one_shot = z(lanes)
    charger_on = z(lanes)
    charger_active = z(lanes)
    drift_reset = z(lanes)
    preserve = z(lanes)
    reset_refill_anchor = z(lanes)
    wall_anchor = z(lanes)
    instant_anchor = z(lanes)
    instant_cd_anchor = z(lanes)
    wall_cool = z(lanes)
    drift_max = z(lanes)
    wall_min = z(lanes)
    instant_cool = z(lanes)
    instant_len = z(lanes)
    instant_min = z(lanes)
    cached = z(lanes)
    seconds_a = z(lanes)
    low_time = z(lanes)
    high_time = z(lanes)
    obst_time = z(lanes)
    auto_reset = z(lanes)

    ref_vel = z(lanes, 3)
    ref_ang = z(lanes, 3)
    ref_scalars = z(lanes, 16)
    ref_flags = z(lanes, 7)
    ref_response = z(lanes, 2)

    for index, item in enumerate(subs):
        q, seconds, full3d = advance_to_collision(vehicle, item)
        if full3d:
            raise RuntimeError("check_collision only covers motionMode 0/1")
        b, r, w = vehicle.body, vehicle.runtime, vehicle.wheels
        right[index] = (b.right.x, b.right.y, b.right.z)
        forward[index] = (b.forward.x, b.forward.y, b.forward.z)
        up[index] = (b.up.x, b.up.y, b.up.z)
        vel[index] = (b.linear_velocity.x, b.linear_velocity.y, b.linear_velocity.z)
        ang[index] = (b.angular_velocity.x, b.angular_velocity.y, b.angular_velocity.z)
        sv[index] = (w.surface_velocity.x, w.surface_velocity.y, w.surface_velocity.z)
        obb_index = q.at
        hits = item["queries"][obb_index].get("hits") or []
        for k, hit in enumerate(hits):
            obb_valid[index, k] = 1
            obb_normal[index, k] = hit["n"]
        inp = item["input"]
        inp_forward[index] = inp["forward"]
        inp_steer[index] = inp["rawSteer"]
        inp_inverted[index] = 1 if inp["steeringInverted"] else 0
        grounded[index] = 1.0 if w.grounded else 0.0
        mr[index] = 1.0 if r.mrContact else 0.0
        hw[index] = 1.0 if r.hwContact else 0.0
        contact_count = sum(1 for x in w.hit if x)
        contacts[index] = contact_count
        surface[index] = SURFACE_CODES.get(w.surface, 0)
        b44[index] = r.driftLifecycleB44
        avg_normal[index] = (w.average_normal.x, w.average_normal.y, w.average_normal.z)
        nums = r.numbers
        current_ms[index] = nums[19]
        crash_anchor[index] = nums[16]
        crash_count[index] = nums[17]
        env[index] = nums[23]
        b6c[index] = nums[79]
        motion_strength[index] = nums[59]
        audio_strength[index] = nums[60]
        steer_audio[index] = nums[61]
        pending[index] = nums[2]
        drift_elapsed[index] = nums[1]
        drift_tail[index] = 1.0 if r.driftTailLatch else 0.0
        drift_window[index] = 1.0 if r.driftGaugeWindow else 0.0
        tach_marker[index] = 1.0 if r.tachometerGaugePreserveMarker else 0.0
        strong[index] = 1.0 if r.strongLateralCollision else 0.0
        motion_hit[index] = 1.0 if r.collisionMotionHit else 0.0
        race_locked[index] = 1.0 if r.raceMotionLocked else 0.0
        active_drift[index] = 1.0 if r.activeDrift else 0.0
        one_shot[index] = 1.0 if r.forwardOneShot else 0.0
        charger_on[index] = 1.0 if r.chargerEnabled else 0.0
        charger_active[index] = 1.0 if r.chargerActive else 0.0
        drift_reset[index] = 1.0 if tuning.get("driftGaugeReset") else 0.0
        preserve[index] = float(tuning.get("driftGaguePreservePercent", 0.0))
        reset_refill_anchor[index] = nums[13]
        wall_anchor[index] = nums[15]
        instant_anchor[index] = nums[9]
        instant_cd_anchor[index] = nums[10]
        wall_cool[index] = float(tuning.get("wallCollGaugeCooldownTime", 0.0))
        drift_max[index] = float(tuning.get("driftMaxGauge", 1.0))
        wall_min[index] = float(tuning.get("wallCollGaugeMinVelBound", 0.0))
        instant_cool[index] = float(tuning.get("instAccelGaugeCooldownTime", 0.0))
        instant_len[index] = float(tuning.get("instAccelGaugeLength", 0.0))
        instant_min[index] = float(tuning.get("instAccelGaugeMinVelBound", 0.0))
        cached[index] = nums[57]
        seconds_a[index] = seconds
        low_time[index] = nums[76]
        high_time[index] = nums[77]
        obst_time[index] = nums[78]
        auto_reset[index] = 1.0 if r.automaticResetRequest else 0.0

        collision = resolve_track_collision(vehicle, q, inp)
        recovery_start = q.at
        update_primary_reset_timers(vehicle, collision, seconds)
        update_obstacle_reset_timer(vehicle, False, seconds)
        apply_supplemental_wheel_recovery(vehicle, q)
        if recovery_start != q.at:
            unhit = [i for i in range(4) if not w.hit[i]]
            for slot, wheel in enumerate(unhit):
                rec_valid[index, wheel] = 1
                ray = item["queries"][recovery_start + slot]
                rec_hit[index, wheel] = 1 if ray.get("hit") else 0
        apply_slip_alignment(vehicle)
        update_collision_gauge_owners(vehicle, False)
        subtract3(vehicle.body.linear_velocity, w.surface_velocity)

        ref_vel[index] = (b.linear_velocity.x, b.linear_velocity.y, b.linear_velocity.z)
        ref_ang[index] = (b.angular_velocity.x, b.angular_velocity.y, b.angular_velocity.z)
        ref_scalars[index] = (
            r.steeringEnvelope, nums[79], nums[59], nums[60], nums[61], nums[2], nums[1],
            nums[16], nums[17], nums[13], nums[15], nums[9], nums[10], nums[76], nums[77],
            nums[78],
        )
        ref_flags[index] = (
            1.0 if r.strongLateralCollision else 0.0,
            1.0 if r.collisionMotionHit else 0.0,
            1.0 if r.driftTailLatch else 0.0,
            1.0 if r.driftGaugeWindow else 0.0,
            1.0 if r.tachometerGaugePreserveMarker else 0.0,
            1.0 if r.forwardOneShot else 0.0,
            1.0 if r.automaticResetRequest else 0.0,
        )
        ref_response[index] = (1.0 if collision["responseHit"] else 0.0,
                               1.0 if collision["lowHit"] else 0.0)

    device = "cuda"

    def t(array, dtype=torch.float32):
        return torch.tensor(np.ascontiguousarray(array), device=device, dtype=dtype)

    outputs = {
        "vel": torch.empty((lanes, 3), device=device),
        "ang": torch.empty((lanes, 3), device=device),
    }
    scalar_names = ["env", "b6c", "strength", "audio", "steer_audio", "pending",
                    "elapsed", "crash_anchor", "crash_count", "refill_anchor",
                    "wall_anchor", "instant_anchor", "instant_cd_anchor",
                    "low_time", "high_time", "obstacle_time"]
    flag_names = ["strong", "motion_hit", "tail", "window", "marker", "one_shot", "auto"]
    for name in scalar_names + flag_names + ["response_hit", "low_hit"]:
        outputs[name] = torch.empty((lanes,), device=device)
    out_order = (["vel", "ang"] + ["env", "b6c", "strength", "audio", "steer_audio",
                  "pending", "elapsed", "tail", "window", "marker", "strong",
                  "motion_hit", "one_shot", "crash_anchor", "crash_count",
                  "refill_anchor", "wall_anchor", "instant_anchor", "instant_cd_anchor",
                  "low_time", "high_time", "obstacle_time", "auto",
                  "response_hit", "low_hit"])
    inputs = [right, forward, up, vel, ang, sv,
              obb_valid, obb_normal, inp_forward, inp_steer, inp_inverted,
              grounded, mr, hw, contacts, surface, b44, avg_normal,
              rec_valid, rec_hit, current_ms, crash_anchor, crash_count,
              env, b6c, motion_strength, audio_strength, steer_audio,
              pending, drift_elapsed, drift_tail, drift_window, tach_marker,
              strong, motion_hit, race_locked, active_drift, one_shot,
              charger_on, charger_active, drift_reset, preserve,
              reset_refill_anchor, wall_anchor, instant_anchor, instant_cd_anchor,
              wall_cool, drift_max, wall_min, instant_cool, instant_len,
              instant_min, cached, seconds_a, low_time, high_time, obst_time, auto_reset]

    start = 0
    while start < lanes:
        stop = min(start + args.chunk, lanes)
        width = stop - start
        tin = [t(a[start:stop], torch.int32 if a.dtype == np.int32 else torch.float32)
               for a in inputs]
        tout = [outputs[k][start:stop] for k in out_order]
        collision_kernel[(1,)](*(tin + tout), N=width, K=K)
        start = stop
    torch.cuda.synchronize()

    got = {k: v.cpu().numpy() for k, v in outputs.items()}
    bad = 0
    bad += report("velocity", got["vel"], ref_vel, count)
    bad += report("angular", got["ang"], ref_ang, count)
    bad += report("scalars", np.stack([got[n] for n in scalar_names], axis=1),
                  ref_scalars, count)
    bad += report("flags", np.stack([got[n] for n in flag_names], axis=1),
                  ref_flags, count)
    bad += report("response/low", np.stack([got["response_hit"], got["low_hit"]], axis=1),
                  ref_response, count)
    print(f"{count} substeps, K={K}, {'ALL EXACT' if bad == 0 else f'{bad} groups differ'}")
    return 0 if bad == 0 else 1


def report(name, got, want, count):
    got = np.asarray(got, dtype=np.float32)[:count]
    want = np.asarray(want, dtype=np.float32)[:count]
    raw = int(np.count_nonzero(got.view(np.uint32) != want.view(np.uint32)))
    g = (got + np.float32(0.0)).view(np.uint32)
    w = (want + np.float32(0.0)).view(np.uint32)
    bad = int(np.count_nonzero(g != w))
    total = g.size
    rows_bad = int(np.count_nonzero(np.any(g.reshape(count, -1) != w.reshape(count, -1), axis=1)))
    print(f"{'OK ' if bad == 0 else 'BAD'} {name:16s} {total - bad}/{total} bits, "
          f"{count - rows_bad}/{count} rows ({raw} sign-of-zero)")
    if raw and bad:
        where = np.argwhere(g.view(np.uint32) != w.view(np.uint32))
        for row, col in where[:4]:
            print(f"   diff [{row},{col}] got {got.reshape(count, -1)[row, col]!r} "
                  f"want {want.reshape(count, -1)[row, col]!r}")
    elif bad == 0 and raw:
        where = np.argwhere(got.view(np.uint32) != want.view(np.uint32))
        print("   sign-of-zero at", where[:4].tolist())
    return bad


if __name__ == "__main__":
    sys.exit(main())
