"""Validate pre/post gauge kernels against M1 on the recorded races."""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")

from k_gauge import post_gauge_kernel, pre_gauge_kernel  # noqa: E402
from physref import (  # noqa: E402
    V3, QueryStream, add3, accumulate_drift_gauge, accumulate_speed_gauge,
    advance_reset_gauge_refill, apply_booster_charge_surface, apply_longitudinal,
    apply_reset_surface_request, apply_road_consumers, apply_steering_and_tires,
    apply_suspension, apply_velocity_drag, f, integrate_velocity, load_state,
    load_vehicle, probe_wheels, rebuild_body_state, scan_special_road,
    update_drift_windows, update_instant_acceleration_charge,
    update_speed_charge_eligibility, update_state_timer_seconds,
)


def advance_to_pre_gauge(vehicle, item):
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
    return seconds, full3d, force, torque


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

    def z(*dims):
        return np.zeros(dims, dtype=np.float32)

    road = z(lanes)
    active = z(lanes)
    surface = np.zeros(lanes, dtype=np.int32)
    cached = z(lanes)
    contact = z(lanes)
    state = z(lanes)
    window = z(lanes)
    drift_max = z(lanes)
    boost_rate = z(lanes)
    auto_low = z(lanes)
    committed = z(lanes)
    seconds_a = z(lanes)
    full3d = z(lanes)
    item_mode = z(lanes)
    grounded = z(lanes)
    local_fwd = z(lanes)
    local_right = z(lanes)
    charger_on = z(lanes)
    charger_active = z(lanes)
    tach = z(lanes)
    inst_len = z(lanes)
    inst_grip = z(lanes)
    inst_boost = z(lanes)
    inst_add = z(lanes)
    drift_factor = z(lanes)
    boost_add = z(lanes)
    wall_cool = z(lanes)
    reset_initial = z(lanes)
    reset_remaining = z(lanes)
    reset_anchor = z(lanes)
    now_ms = z(lanes)
    instant = z(lanes)
    instant_active = z(lanes)
    pending = z(lanes)
    drift_elapsed = z(lanes)

    ref_pre = z(lanes, 3)
    ref_post = z(lanes, 6)

    for index, item in enumerate(subs):
        seconds, full, force, torque = advance_to_pre_gauge(vehicle, item)
        r, w = vehicle.runtime, vehicle.wheels
        road[index] = r.roadCooldown
        active[index] = 1.0 if (w.grounded or r.mrContact or r.hwContact) else 0.0
        surface[index] = 5 if w.surface == "bcharge" else 0
        cached[index] = r.cachedDisplaySpeedKmh
        contact[index] = 1.0 if r.contactWorking else 0.0
        state[index] = r.physicsState
        window[index] = 1.0 if r.driftGaugeWindow else 0.0
        drift_max[index] = float(tuning.get("driftMaxGauge", 1.0))
        boost_rate[index] = float(tuning.get("chargeBoostBySpeed", 0.0))
        auto_low[index] = float(tuning.get("autoChargeLowSpeed", 0.0))
        committed[index] = r.committedGauge
        seconds_a[index] = seconds
        full3d[index] = 1.0 if full else 0.0
        item_mode[index] = 1.0 if vehicle.item_mode else 0.0
        grounded[index] = 1.0 if w.grounded else 0.0
        local_fwd[index] = r.localForwardSpeed
        local_right[index] = r.localRightSpeed
        charger_on[index] = 1.0 if r.chargerEnabled else 0.0
        charger_active[index] = 1.0 if r.chargerActive else 0.0
        inst_len[index] = float(tuning.get("instAccelGaugeLength", 0.0))
        inst_grip[index] = float(tuning.get("chargeInstAccelGaugeByGrip", 0.0))
        inst_boost[index] = float(tuning.get("chargeInstAccelGaugeByBoost", 0.0))
        inst_add[index] = float(tuning.get("chargeInstAccelGaugeByBoostAdded", 0.0))
        drift_factor[index] = float(tuning.get("driftGaugeFactor", 1.0))
        boost_add[index] = float(tuning.get("chargeBoostBySpeedAdded", 0.0))
        wall_cool[index] = float(tuning.get("wallCollGaugeCooldownTime", 0.0))
        reset_initial[index] = r.resetRefillInitial
        reset_remaining[index] = r.resetRefillRemaining
        reset_anchor[index] = r.resetRefillAnchorMs
        now_ms[index] = r.currentUpdateMs
        instant[index] = r.instantGauge
        instant_active[index] = 1.0 if r.instantAccelerationActive else 0.0
        pending[index] = r.pendingGauge
        drift_elapsed[index] = r.driftGaugeElapsed

        update_speed_charge_eligibility(vehicle, full)
        ref_pre[index] = (r.roadCooldown, 1.0 if r.tachometerIncGauge else 0.0, r.committedGauge)
        tach[index] = 1.0 if r.tachometerIncGauge else 0.0

        apply_velocity_drag(vehicle, force, torque, full)
        integrate_velocity(vehicle, seconds, force, torque, r.integration_extra_force)
        update_instant_acceleration_charge(vehicle, seconds)
        accumulate_drift_gauge(vehicle, seconds, full)
        accumulate_speed_gauge(vehicle, seconds, full)
        advance_reset_gauge_refill(vehicle, seconds, r.currentUpdateMs)
        ref_post[index] = (r.instantGauge, 1.0 if r.instantAccelerationActive else 0.0,
                           r.pendingGauge, r.driftGaugeElapsed, r.committedGauge,
                           r.resetRefillRemaining)

    device = "cuda"

    def t(array, dtype=torch.float32):
        return torch.tensor(np.ascontiguousarray(array), device=device, dtype=dtype)

    def alloc(*dims):
        return torch.empty(dims, device=device)

    out_road = alloc(lanes)
    out_tach = alloc(lanes)
    out_committed_pre = alloc(lanes)
    out_instant = alloc(lanes)
    out_instant_active = alloc(lanes)
    out_pending = alloc(lanes)
    out_elapsed = alloc(lanes)
    out_committed = alloc(lanes)
    out_initial = alloc(lanes)
    out_remaining = alloc(lanes)

    start = 0
    while start < lanes:
        stop = min(start + args.chunk, lanes)
        width = stop - start
        pre_gauge_kernel[(1,)](
            t(road[start:stop]), t(seconds_a[start:stop]),
            t(active[start:stop]),
            t(surface[start:stop], torch.int32), t(cached[start:stop]),
            t(contact[start:stop]), t(state[start:stop]), t(window[start:stop]),
            t(drift_max[start:stop]), t(boost_rate[start:stop]), t(auto_low[start:stop]),
            t(committed[start:stop]),
            out_road[start:stop], out_tach[start:stop], out_committed_pre[start:stop],
            N=width,
        )
        post_gauge_kernel[(1,)](
            t(seconds_a[start:stop]), t(full3d[start:stop]), t(item_mode[start:stop]),
            t(grounded[start:stop]), t(local_fwd[start:stop]), t(local_right[start:stop]),
            t(cached[start:stop]), t(state[start:stop]),
            t(charger_on[start:stop]), t(charger_active[start:stop]),
            t(window[start:stop]), t(tach[start:stop]), t(drift_max[start:stop]),
            t(auto_low[start:stop]), t(inst_len[start:stop]), t(inst_grip[start:stop]),
            t(inst_boost[start:stop]), t(inst_add[start:stop]), t(drift_factor[start:stop]),
            t(boost_rate[start:stop]), t(boost_add[start:stop]), t(wall_cool[start:stop]),
            t(reset_initial[start:stop]), t(reset_remaining[start:stop]),
            t(reset_anchor[start:stop]), t(now_ms[start:stop]), t(instant[start:stop]),
            t(instant_active[start:stop]), t(pending[start:stop]), t(drift_elapsed[start:stop]),
            t(committed[start:stop]),
            out_instant[start:stop], out_instant_active[start:stop], out_pending[start:stop],
            out_elapsed[start:stop], out_committed[start:stop], out_initial[start:stop],
            out_remaining[start:stop],
            N=width,
        )
        start = stop
    torch.cuda.synchronize()

    bad = 0
    bad += report("pre", np.stack([
        out_road.cpu().numpy(), out_tach.cpu().numpy(),
        out_committed_pre.cpu().numpy()], axis=1), ref_pre, count)
    bad += report("post", np.stack([
        out_instant.cpu().numpy(), out_instant_active.cpu().numpy(),
        out_pending.cpu().numpy(), out_elapsed.cpu().numpy(),
        out_committed.cpu().numpy(), out_remaining.cpu().numpy()], axis=1),
                  ref_post, count)
    print(f"{count} substeps, {'ALL EXACT' if bad == 0 else f'{bad} groups differ'}")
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
    print(f"{'OK ' if bad == 0 else 'BAD'} {name:8s} {total - bad}/{total} bits, "
          f"{count - rows_bad}/{count} rows ({raw} sign-of-zero)")
    if bad:
        where = np.argwhere(g.reshape(count, -1) != w.reshape(count, -1))
        for row, col in where[:4]:
            print(f"   diff [{row},{col}] got {got.reshape(count, -1)[row, col]!r} "
                  f"want {want.reshape(count, -1)[row, col]!r}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
