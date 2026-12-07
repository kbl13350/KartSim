"""Triton post-integration stages.

Mirrors physref.substep from ``add3(velocity, surface_velocity)`` through
``subtract3(velocity, surface_velocity)``:

  resolve_track_collision
  update_primary_reset_timers / update_obstacle_reset_timer
  apply_supplemental_wheel_recovery
  apply_slip_alignment
  update_collision_gauge_owners

OBB normals and the recovery rays are supplied by the caller.  Orientation
integration stays in ``k_orientation`` and runs after this kernel.
"""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, div, mul, sqrt, sub


@triton.jit
def dot3(x0, y0, z0, x1, y1, z1):
    return add(add(mul(x0, x1), mul(z0, z1)), mul(y0, y1))


@triton.jit
def cross3(ax, ay, az, bx, by, bz):
    return (sub(mul(ay, bz), mul(az, by)),
            sub(mul(az, bx), mul(ax, bz)),
            sub(mul(ax, by), mul(ay, bx)))


@triton.jit
def length3(x, y, z):
    return sqrt(dot3(x, y, z, x, y, z))


@triton.jit
def u32(x):
    return x.to(tl.int64) & 0xFFFFFFFF


@triton.jit
def collision_kernel(
    right, forward, up, vel, ang, surface_velocity,
    obb_valid, obb_normal,
    inp_forward, inp_steer, inp_inverted,
    grounded, mr, hw, contact_count, surface_code, drift_b44, average_normal,
    rec_valid, rec_hit,
    current_ms, crash_anchor, crash_count,
    steering_envelope, response_b6c, motion_strength, audio_strength, steer_audio,
    pending_gauge, drift_elapsed, drift_tail, drift_window, tach_marker,
    strong_lateral, motion_hit, race_locked, active_drift, forward_one_shot,
    charger_enabled, charger_active,
    drift_reset, preserve_percent,
    reset_refill_anchor, wall_anchor, instant_anchor, instant_cooldown_anchor,
    wall_cooldown, drift_max_gauge, wall_min_speed,
    instant_cooldown, instant_length, instant_min_speed, cached_kmh, seconds,
    low_time, high_time, obstacle_time, auto_reset,
    out_vel, out_ang, out_steering_envelope, out_response_b6c,
    out_motion_strength, out_audio_strength, out_steer_audio,
    out_pending_gauge, out_drift_elapsed, out_drift_tail, out_drift_window,
    out_tach_marker, out_strong_lateral, out_motion_hit, out_forward_one_shot,
    out_crash_anchor, out_crash_count,
    out_reset_refill_anchor, out_wall_anchor, out_instant_anchor,
    out_instant_cooldown_anchor, out_low_time, out_high_time, out_obstacle_time,
    out_auto_reset, out_response_hit, out_low_hit,
    N: tl.constexpr, K: tl.constexpr,
):
    i = tl.arange(0, N)
    rx = tl.load(right + i * 3 + 0)
    ry = tl.load(right + i * 3 + 1)
    rz = tl.load(right + i * 3 + 2)
    fx = tl.load(forward + i * 3 + 0)
    fy = tl.load(forward + i * 3 + 1)
    fz = tl.load(forward + i * 3 + 2)
    bx = tl.load(up + i * 3 + 0)
    by = tl.load(up + i * 3 + 1)
    bz = tl.load(up + i * 3 + 2)
    vx = add(tl.load(vel + i * 3 + 0), tl.load(surface_velocity + i * 3 + 0))
    vy = add(tl.load(vel + i * 3 + 1), tl.load(surface_velocity + i * 3 + 1))
    vz = add(tl.load(vel + i * 3 + 2), tl.load(surface_velocity + i * 3 + 2))
    ax = tl.load(ang + i * 3 + 0)
    ay = tl.load(ang + i * 3 + 1)
    az = tl.load(ang + i * 3 + 2)

    grounded_m = tl.load(grounded + i) != 0
    mr_m = tl.load(mr + i) != 0
    hw_m = tl.load(hw + i) != 0
    contacts = tl.load(contact_count + i)
    in_forward = tl.load(inp_forward + i)
    in_steer = tl.load(inp_steer + i)
    inverted = tl.load(inp_inverted + i) != 0

    env = tl.load(steering_envelope + i)
    b6c = tl.load(response_b6c + i)
    strength = tl.load(motion_strength + i)
    audio = tl.load(audio_strength + i)
    steer_gain = tl.load(steer_audio + i)
    pending = tl.load(pending_gauge + i)
    elapsed = tl.load(drift_elapsed + i)
    tail = tl.load(drift_tail + i) != 0
    window = tl.load(drift_window + i) != 0
    marker = tl.load(tach_marker + i) != 0
    strong = tl.load(strong_lateral + i) != 0
    hit_motion = tl.load(motion_hit + i) != 0
    locked = tl.load(race_locked + i) != 0
    drifting = tl.load(active_drift + i) != 0
    one_shot = tl.load(forward_one_shot + i) != 0
    charger_on = tl.load(charger_enabled + i) != 0
    charger_active_m = tl.load(charger_active + i) != 0
    reset_flag = tl.load(drift_reset + i) != 0
    preserve = tl.load(preserve_percent + i)

    now_f = tl.load(current_ms + i)
    crash_a = tl.load(crash_anchor + i)
    crash_n = tl.load(crash_count + i)
    resp_hit = tl.zeros((N,), tl.int1)
    low_hit = tl.zeros((N,), tl.int1)
    zero = tl.zeros((N,), tl.float32)

    for k in tl.static_range(K):
        valid = tl.load(obb_valid + i * K + k) != 0
        nx = tl.load(obb_normal + (i * K + k) * 3 + 0)
        ny = tl.load(obb_normal + (i * K + k) * 3 + 1)
        nz = tl.load(obb_normal + (i * K + k) * 3 + 2)
        incident = dot3(nx, ny, nz, vx, vy, vz)
        active = valid & (incident < 0.0)
        inx = mul(nx, incident)
        iny = mul(ny, incident)
        inz = mul(nz, incident)
        lat_x = sub(vx, inx)
        lat_y = sub(vy, iny)
        lat_z = sub(vz, inz)
        resp_hit = resp_hit | active
        env = tl.where(active, 0.0, env)

        high = active & ((ny > 0.6499999761581421) | mr_m | hw_m)
        rebound = mul(0.699999988079071, tl.abs(dot3(fx, fy, fz, nx, ny, nz)))
        scx = mul(inx, rebound)
        scy = mul(iny, rebound)
        scz = mul(inz, rebound)
        new_vx = sub(lat_x, scx)
        new_vy = sub(lat_y, scy)
        new_vz = sub(lat_z, scz)
        vx = tl.where(high, new_vx, vx)
        vy = tl.where(high, new_vy, vy)
        vz = tl.where(high, new_vz, vz)
        b6c = tl.where(high, length3(inx, iny, inz), b6c)

        axis_x, axis_y, axis_z = cross3(nx, ny, nz, bx, by, bz)
        ax = tl.where(high, sub(ax, mul(dot3(axis_x, axis_y, axis_z, rx, ry, rz),
                                       0.10000000149011612)), ax)
        az = tl.where(high, sub(az, mul(dot3(axis_x, axis_y, axis_z, fx, fy, fz),
                                       0.10000000149011612)), az)

        low = active & ~high
        low_hit = low_hit | low

        # count_result_crash
        now = u32(now_f)
        anchor = u32(crash_a)
        recent = (crash_a != 4294967295.0) & (((now - anchor) & 0xFFFFFFFF) <= 2000)
        bump = low & ~locked & ~recent
        crash_n = tl.where(bump, ((crash_n.to(tl.int64) + 1) & 0xFFFFFFFF).to(tl.float32), crash_n)
        crash_a = tl.where(bump, now.to(tl.float32), crash_a)

        # preserve_drift_charge_after_collision(charger_collision=True)
        cleared = low & reset_flag & (preserve == 0.0)
        tail = tl.where(cleared, tl.zeros((N,), tl.int1), tail)
        window = tl.where(cleared, tl.zeros((N,), tl.int1), window)
        elapsed = tl.where(cleared, zero, elapsed)
        marked = low & reset_flag & (preserve != 0.0)
        marker = tl.where(marked, pending > 0.0, marker)
        factor = tl.where(charger_on & charger_active_m, 100.0, preserve)
        pending = tl.where(low & reset_flag, mul(pending, factor), pending)

        impact = length3(inx, iny, inz)
        strong = strong | (low & (impact > 10.0))
        hit_motion = hit_motion | low
        strength = tl.where(low, tl.maximum(strength, impact), strength)
        audio = tl.where(low, tl.maximum(audio, impact), audio)

        slide_speed = length3(lat_x, lat_y, lat_z)
        lateral_recoil = tl.minimum(mul(1.5, impact),
                                    mul(0.6000000238418579, slide_speed))
        slide_x = tl.where(slide_speed > 0, div(lat_x, slide_speed), 0.0)
        slide_y = tl.where(slide_speed > 0, div(lat_y, slide_speed), 0.0)
        slide_z = tl.where(slide_speed > 0, div(lat_z, slide_speed), 0.0)
        rec_x = sub(mul(inx, -1.5), mul(slide_x, lateral_recoil))
        rec_y = sub(mul(iny, -1.5), mul(slide_y, lateral_recoil))
        rec_z = sub(mul(inz, -1.5), mul(slide_z, lateral_recoil))
        rec_y = tl.where(low, 0.0, rec_y)

        speed_sq = dot3(vx, vy, vz, vx, vy, vz)
        assist = low & (speed_sq < 100.0) & ~drifting & grounded_m \
            & (in_forward == 1.0) & ((in_steer == 1.0) | (in_steer == -1.0))
        back_x = mul(fx, -1.0)
        back_y = mul(fy, -1.0)
        back_z = mul(fz, -1.0)
        back_len = length3(back_x, back_y, back_z)
        bdx = div(back_x, back_len)
        bdy = div(back_y, back_len)
        bdz = div(back_z, back_len)
        align = dot3(nx, ny, nz, bdx, bdy, bdz)
        right_scaled_x = mul(rx, in_steer)
        right_scaled_y = mul(ry, in_steer)
        right_scaled_z = mul(rz, in_steer)
        same_side = dot3(nx, ny, nz, right_scaled_x, right_scaled_y, right_scaled_z) >= 0.0
        turn_a = mul(mul(align, align), align)
        align_b = sub(2.0, align)
        turn_b = tl.maximum(align_b, 1.5)
        turn = tl.where(same_side, turn_a, turn_b)
        align_final = tl.where(same_side, align, align_b)
        steering_scale = add(mul(3.0, align_final), 1.0)
        inc_x = div(inx, impact)
        inc_y = div(iny, impact)
        inc_z = div(inz, impact)
        rec_x = tl.where(assist, sub(rec_x, mul(inc_x, steering_scale)), rec_x)
        rec_y = tl.where(assist, sub(rec_y, mul(inc_y, steering_scale)), rec_y)
        rec_z = tl.where(assist, sub(rec_z, mul(inc_z, steering_scale)), rec_z)
        steer_dir = mul(in_steer, tl.where(inverted, -1.0, 1.0))
        rec_x = tl.where(assist, add(rec_x, mul(mul(rx, steering_scale), steer_dir)), rec_x)
        rec_y = tl.where(assist, add(rec_y, mul(mul(ry, steering_scale), steer_dir)), rec_y)
        rec_z = tl.where(assist, add(rec_z, mul(mul(rz, steering_scale), steer_dir)), rec_z)
        yaw = mul(add(mul(6.0, turn), 2.0), steer_dir)
        ay = tl.where(assist, add(ay, yaw), ay)
        gain = add(mul(tl.maximum(align_final, 1.0), 0.30000001192092896),
                   0.10000000149011612)
        steer_gain = tl.where(assist, gain, steer_gain)
        vx = tl.where(low, add(vx, rec_x), vx)
        vy = tl.where(low, add(vy, rec_y), vy)
        vz = tl.where(low, add(vz, rec_z), vz)

        # _apply_wall_obstacle_angular_response
        fc = dot3(nx, ny, nz, fx, fy, fz)
        rc = dot3(nx, ny, nz, rx, ry, rz)
        half_impact = tl.abs(mul(dot3(nx, ny, nz, vx, vy, vz), 0.5))
        impulse_scale = tl.minimum(30.0, tl.maximum(1.0, half_impact))   # CN client cap
        yaw_a = mul(mul(fc, tl.where(rc <= 0.0, 1.0, -1.0)), impulse_scale)
        yaw_b = mul(mul(rc, tl.where(fc <= 0.0, -1.0, 1.0)), impulse_scale)
        wall_yaw = tl.where(tl.abs(mul(fc, 0.800000011920929)) <= tl.abs(rc), yaw_a, yaw_b)
        accept = dot3(0.0, wall_yaw, 0.0, 0.0, ay, 0.0) <= 1.0
        ay = tl.where(low & accept, add(ay, wall_yaw), ay)

    # ---- supplemental wheel recovery -------------------------------------
    need = grounded_m & (contacts > 0) & (contacts < 4)
    for wheel in tl.static_range(4):
        cast = need & (tl.load(rec_valid + i * 4 + wheel) != 0) \
            & (tl.load(rec_hit + i * 4 + wheel) != 0)
        contacts = contacts + tl.where(cast, 1, 0)
    restored = need & (contacts == 4)
    vy = tl.where(restored, add(vy, 0.18000000715255737), vy)

    # ---- apply_slip_alignment ---------------------------------------------
    slip = one_shot & (tl.load(surface_code + i) == 4) & (tl.load(drift_b44 + i) > 0.0)
    anx = tl.load(average_normal + i * 3 + 0)
    any_ = tl.load(average_normal + i * 3 + 1)
    anz = tl.load(average_normal + i * 3 + 2)
    r2x, r2y, r2z = rx, mul(rz, -1.0), ry
    n2x, n2y, n2z = anx, mul(anz, -1.0), any_
    tx = sub(mul(r2y, n2z), mul(r2z, n2y))
    ty = sub(mul(r2x, n2y), mul(r2y, n2x))
    tz = mul(sub(mul(r2z, n2x), mul(r2x, n2z)), -1.0)
    magnitude = length3(vx, vy, vz)
    tx = mul(mul(tx, magnitude), 0.5)
    ty = mul(mul(ty, magnitude), 0.5)
    tz = mul(mul(tz, magnitude), 0.5)
    vx = tl.where(slip, add(mul(vx, 0.5), tx), vx)
    vy = tl.where(slip, add(mul(vy, 0.5), ty), vy)
    vz = tl.where(slip, add(mul(vz, 0.5), tz), vz)
    one_shot = tl.zeros((N,), tl.int1)

    # ---- reset timers ------------------------------------------------------
    low_time_v = tl.load(low_time + i)
    high_time_v = tl.load(high_time + i)
    obst_time_v = tl.load(obstacle_time + i)
    auto = tl.load(auto_reset + i) != 0
    dt = tl.load(seconds + i)
    next_low = add(low_time_v, dt)
    interrupt_low = (~resp_hit) | (~low_hit)
    low_time_v = tl.where(interrupt_low, 0.0, next_low)
    auto = auto | ((~interrupt_low) & (next_low > 1.0))
    next_high = add(high_time_v, dt)
    interrupt_high = (~resp_hit) | low_hit
    high_time_v = tl.where(interrupt_high, 0.0, next_high)
    auto = auto | ((~interrupt_high) & (next_high > 1.0))
    obst_time_v = tl.zeros((N,), tl.float32)

    # ---- update_collision_gauge_owners(False) -----------------------------
    wall_a = tl.load(wall_anchor + i)
    refill_a = tl.load(reset_refill_anchor + i)
    inst_a = tl.load(instant_anchor + i)
    inst_cd_a = tl.load(instant_cooldown_anchor + i)
    cooldown = u32(tl.load(wall_cooldown + i))
    capacity = tl.maximum(tl.load(drift_max_gauge + i), 1.0)
    minimum = tl.load(wall_min_speed + i)
    crash_ok = tl.load(cached_kmh + i) >= minimum
    wall_open = (cooldown != 0) & crash_ok & (capacity != 1.0) & (wall_a == 0.0) & hit_motion
    now_i = u32(now_f)
    wall_allowed = now_i > ((u32(refill_a) + cooldown) & 0xFFFFFFFF)
    wall_open = wall_open & wall_allowed
    refill_a = tl.where(wall_open, 0.0, refill_a)
    wall_a = tl.where(wall_open, now_i.to(tl.float32), wall_a)

    inst_cd = u32(tl.load(instant_cooldown + i))
    inst_len = tl.load(instant_length + i)
    inst_min = tl.load(instant_min_speed + i)
    inst_ok = (inst_cd != 0) & (inst_len > 0.0) & (tl.load(cached_kmh + i) >= inst_min) \
        & (inst_a == 0.0) & hit_motion
    inst_allowed = now_i > ((u32(inst_cd_a) + inst_cd) & 0xFFFFFFFF)
    inst_ok = inst_ok & inst_allowed
    inst_cd_a = tl.where(inst_ok, 0.0, inst_cd_a)
    inst_a = tl.where(inst_ok, now_i.to(tl.float32), inst_a)

    vx = sub(vx, tl.load(surface_velocity + i * 3 + 0))
    vy = sub(vy, tl.load(surface_velocity + i * 3 + 1))
    vz = sub(vz, tl.load(surface_velocity + i * 3 + 2))

    tl.store(out_vel + i * 3 + 0, vx)
    tl.store(out_vel + i * 3 + 1, vy)
    tl.store(out_vel + i * 3 + 2, vz)
    tl.store(out_ang + i * 3 + 0, ax)
    tl.store(out_ang + i * 3 + 1, ay)
    tl.store(out_ang + i * 3 + 2, az)
    tl.store(out_steering_envelope + i, env)
    tl.store(out_response_b6c + i, b6c)
    tl.store(out_motion_strength + i, strength)
    tl.store(out_audio_strength + i, audio)
    tl.store(out_steer_audio + i, steer_gain)
    tl.store(out_pending_gauge + i, pending)
    tl.store(out_drift_elapsed + i, elapsed)
    tl.store(out_drift_tail + i, tl.where(tail, 1.0, 0.0))
    tl.store(out_drift_window + i, tl.where(window, 1.0, 0.0))
    tl.store(out_tach_marker + i, tl.where(marker, 1.0, 0.0))
    tl.store(out_strong_lateral + i, tl.where(strong, 1.0, 0.0))
    tl.store(out_motion_hit + i, tl.where(hit_motion, 1.0, 0.0))
    tl.store(out_forward_one_shot + i, tl.where(one_shot, 1.0, 0.0))
    tl.store(out_crash_anchor + i, crash_a)
    tl.store(out_crash_count + i, crash_n)
    tl.store(out_reset_refill_anchor + i, refill_a)
    tl.store(out_wall_anchor + i, wall_a)
    tl.store(out_instant_anchor + i, inst_a)
    tl.store(out_instant_cooldown_anchor + i, inst_cd_a)
    tl.store(out_low_time + i, low_time_v)
    tl.store(out_high_time + i, high_time_v)
    tl.store(out_obstacle_time + i, obst_time_v)
    tl.store(out_auto_reset + i, tl.where(auto, 1.0, 0.0))
    tl.store(out_response_hit + i, tl.where(resp_hit, 1.0, 0.0))
    tl.store(out_low_hit + i, tl.where(low_hit, 1.0, 0.0))
