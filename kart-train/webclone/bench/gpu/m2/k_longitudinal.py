"""Triton port of apply_longitudinal (drive / brake / reverse accumulator)."""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, div, length3, mul, sub


@triton.jit
def longitudinal_kernel(
    force, avg_normal, special_normal, right, forward, body_up, vel,
    fwd_in, rev_in, live_accel, drive_scale, physics_state, anim_slot,
    fwd_speed, right_speed, body_speed, cached_kmh, mass_g, draft,
    reverse_acc, locked_, hw, grounded, instant, one_drift, active_drift,
    start_accel, trans_accel, boost_accel, drift_mul, dual_mul, inst_factor,
    wall_min_bound, escape_force, backward_accel, grip_brake, slip_brake, use_transform,
    seconds, out_force, out_reverse, out_vel, N: tl.constexpr,
):
    i = tl.arange(0, N)
    fx = tl.load(force + i * 3 + 0)
    fy = tl.load(force + i * 3 + 1)
    fz = tl.load(force + i * 3 + 2)
    vx = tl.load(vel + i * 3 + 0)
    vy = tl.load(vel + i * 3 + 1)
    vz = tl.load(vel + i * 3 + 2)

    anx = tl.load(avg_normal + i * 3 + 0)
    any_ = tl.load(avg_normal + i * 3 + 1)
    anz = tl.load(avg_normal + i * 3 + 2)
    rx = tl.load(right + i * 3 + 0)
    ry = tl.load(right + i * 3 + 1)
    rz = tl.load(right + i * 3 + 2)
    ffx = tl.load(forward + i * 3 + 0)
    ffy = tl.load(forward + i * 3 + 1)
    ffz = tl.load(forward + i * 3 + 2)
    upx = tl.load(body_up + i * 3 + 0)
    upy = tl.load(body_up + i * 3 + 1)
    upz = tl.load(body_up + i * 3 + 2)

    # cross_road_space(body.right, average_normal)
    lv = -rz
    rv = -anz
    fax_road = sub(mul(lv, any_), mul(ry, rv))
    fax_vert = sub(mul(ry, anx), mul(rx, any_))
    fay_road = sub(mul(rx, rv), mul(lv, anx))
    faz_road = -fax_vert

    hw_hover = (tl.load(hw + i) != 0) & (tl.load(grounded + i) == 0)
    snx = tl.load(special_normal + i * 3 + 0)
    sny = tl.load(special_normal + i * 3 + 1)
    snz = tl.load(special_normal + i * 3 + 2)
    fax = tl.where(hw_hover, mul(snx, -10.0), fax_road)
    fay = tl.where(hw_hover, mul(sny, -10.0), fay_road)
    faz = tl.where(hw_hover, mul(snz, -10.0), faz_road)

    locked = tl.load(locked_ + i) != 0
    fwd_input = tl.load(fwd_in + i)
    rev_input = tl.load(rev_in + i)
    drive = (fwd_input > 0) & (~locked)

    ps = tl.load(physics_state + i)
    anim = tl.load(anim_slot + i)
    in_boost = (ps >= 1) & (ps <= 11)
    transform = (ps != 2) & ((anim == 2) | (anim == 4) | (anim == 5) | (anim == 6))
    use_tb = (tl.load(use_transform + i) != 0) & transform
    booster = tl.where(in_boost, tl.where(use_tb, tl.load(trans_accel + i),
                                          tl.load(boost_accel + i)), 1.0)
    booster = tl.where(ps == 2, mul(booster, tl.load(drift_mul + i)), booster)
    booster = mul(booster, tl.load(draft + i))
    booster = tl.where(ps == 10, mul(booster, tl.load(dual_mul + i)), booster)

    inst = tl.where(tl.load(wall_min_bound + i) > tl.load(cached_kmh + i),
                    mul(tl.load(inst_factor + i), 2.0), tl.load(inst_factor + i))
    booster = tl.where(tl.load(instant + i) != 0, mul(booster, inst), booster)

    drive_force = mul(tl.load(live_accel + i), tl.load(drive_scale + i))
    drive_force = tl.where(ps == 1, tl.load(start_accel + i), drive_force)
    drive_force = tl.where(tl.load(one_drift + i) != 0, tl.load(escape_force + i), drive_force)
    dx = mul(mul(mul(fax, drive_force), fwd_input), booster)
    dy = mul(mul(mul(fay, drive_force), fwd_input), booster)
    dz = mul(mul(mul(faz, drive_force), fwd_input), booster)
    dfx = add(fx, dx)
    dfy = add(fy, dy)
    dfz = add(fz, dz)

    fspeed = tl.load(fwd_speed + i)
    drifting = (tl.load(active_drift + i) != 0) | (tl.load(one_drift + i) != 0)
    body_spd = tl.load(body_speed + i)
    recovery = tl.where(drifting, body_spd, tl.minimum(5.0, body_spd))
    recovery = tl.where(fspeed < 0, recovery, 0.0)
    mg = tl.load(mass_g + i)
    dfx = add(dfx, mul(mul(ffx, recovery), mg))
    dfy = add(dfy, mul(mul(ffy, recovery), mg))
    dfz = add(dfz, mul(mul(ffz, recovery), mg))

    # ---- braking branch (only used when ~drive) ----
    reverse_acc = tl.load(reverse_acc + i)
    s = tl.load(seconds + i)
    wants_brake = (rev_input > 0) | locked
    braking = wants_brake
    slow = fspeed < 0.5
    reverse_acc = tl.where(wants_brake & slow, add(reverse_acc, s), reverse_acc)
    reverse_acc = tl.where(wants_brake & slow & (fspeed < -0.5), 1.0, reverse_acc)
    reverse_ready = reverse_acc > 0.2
    can_reverse = (reverse_acc > 0.2) & wants_brake & slow & (~locked)
    rforce = -mul(tl.load(backward_accel + i), tl.load(drive_scale + i))
    rfx = mul(mul(fax, rforce), rev_input)
    rfy = mul(mul(fay, rforce), rev_input)
    rfz = mul(mul(faz, rforce), rev_input)
    bfx = tl.where(can_reverse, add(fx, rfx), fx)
    bfy = tl.where(can_reverse, add(fy, rfy), fy)
    bfz = tl.where(can_reverse, add(fz, rfz), fz)
    braking = tl.where(can_reverse, False, braking)

    right_spd = tl.load(right_speed + i)
    clear = braking & slow & (((~reverse_ready) & (tl.abs(right_spd) < 0.2))
                              | (reverse_ready & locked & (fspeed >= -0.5)))
    braking = tl.where(clear, False, braking)
    cvx = tl.where(clear, 0.0, vx)
    cvy = tl.where(clear, 0.0, vy)
    cvz = tl.where(clear, 0.0, vz)

    coast = (~wants_brake) & (fspeed >= -0.5) & (fspeed <= 0.5)
    reverse_acc = tl.where(coast, add(reverse_acc, s), reverse_acc)

    # travel = normalize(vel), up component removed
    mag = length3(cvx, cvy, cvz)
    tx = tl.where(mag > 0, div(cvx, mag), 1.0)
    ty = tl.where(mag > 0, div(cvy, mag), 1.0)
    tz = tl.where(mag > 0, div(cvz, mag), 1.0)
    updot = add(add(mul(tx, upx), mul(tz, upz)), mul(ty, upy))
    tx = sub(tx, mul(upx, updot))
    ty = sub(ty, mul(upy, updot))
    tz = sub(tz, mul(upz, updot))
    fdot2 = add(add(mul(tx, fax), mul(tz, faz)), mul(ty, fay))
    brake_force = tl.where(fdot2 > 0.800000011920929,
                           tl.load(grip_brake + i), tl.load(slip_brake + i))
    bfx = tl.where(braking, sub(bfx, mul(tx, brake_force)), bfx)
    bfy = tl.where(braking, sub(bfy, mul(ty, brake_force)), bfy)
    bfz = tl.where(braking, sub(bfz, mul(tz, brake_force)), bfz)

    outx = tl.where(drive, dfx, bfx)
    outy = tl.where(drive, dfy, bfy)
    outz = tl.where(drive, dfz, bfz)
    out_rev = tl.where(drive, 0.0, reverse_acc)
    ovx = tl.where(drive, vx, cvx)
    ovy = tl.where(drive, vy, cvy)
    ovz = tl.where(drive, vz, cvz)

    tl.store(out_force + i * 3 + 0, outx)
    tl.store(out_force + i * 3 + 1, outy)
    tl.store(out_force + i * 3 + 2, outz)
    tl.store(out_reverse + i, out_rev)
    tl.store(out_vel + i * 3 + 0, ovx)
    tl.store(out_vel + i * 3 + 1, ovy)
    tl.store(out_vel + i * 3 + 2, ovz)
