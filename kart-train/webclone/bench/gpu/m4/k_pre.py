"""Triton pre-force stages: scan_special_road + rebuild_body_state + probe_wheels.

Query payloads are supplied by the caller (the query layer / trace).  Ray
origins are therefore not recomputed here; only the per-hit accumulation that
physref performs is replicated, in the same order and with the same rounding.

The special-surface branch (MR / HW) is implemented but the recorded traces
used by ``check_pre.py`` exercise the no-special-surface path only.
"""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, div, mul, sqrt, sub

WHEEL_HEIGHT = 0.5
BODY_HALF_HEIGHT = 0.5
RAY_WIDTH = 0.800000011920929
STANDARD_GRAVITY = -58.80000305175781
ROAD_GRAVITY = -9.800000190734863
PENETRATION_BIAS = 0.0010000000474974513
MAX_SAMPLES = 25


@triton.jit
def dot3(x0, y0, z0, x1, y1, z1):
    return add(add(mul(x0, x1), mul(z0, z1)), mul(y0, y1))


@triton.jit
def cross3(ax, ay, az, bx, by, bz):
    return (sub(mul(ay, bz), mul(az, by)),
            sub(mul(az, bx), mul(ax, bz)),
            sub(mul(ax, by), mul(ay, bx)))


@triton.jit
def normalize3(x, y, z):
    length = sqrt(add(add(mul(x, x), mul(z, z)), mul(y, y)))
    return div(x, length), div(y, length), div(z, length)


@triton.jit
def pre_kernel(
    pos, right, forward, up, vel,
    staged_force, staged_torque,
    old_compression,
    half_width, half_length, raw_height, scale_x, scale_y,
    wheel_position, visual_mode, cached_kmh,
    prev_contact, prev_landing, prev_shock, prev_free_latch,
    prev_gravity, prev_special_normal,
    mr_match, hw_match,
    mr_valid, mr_normal, hw_valid, hw_normal,
    wheel_valid, wheel_point, wheel_normal, wheel_surface, wheel_road_factor,
    wheel_rail, wheel_obstacle, wheel_aux, wheel_sv,
    out_force, out_torque, out_right, out_forward, out_up,
    out_gravity, out_special_normal,
    out_speed_forward, out_speed_right, out_speed_up, out_speed_body,
    out_contact_working, out_mr, out_hw,
    out_grounded, out_hit, out_normals, out_compression, out_delta,
    out_average_normal, out_surface_velocity, out_aux,
    out_surface, out_road_factor, out_rail, out_rail_id, out_obstacle,
    out_contact_rising, out_landing_trigger, out_shock_request, out_free_latch,
    N: tl.constexpr,
):
    i = tl.arange(0, N)
    px = tl.load(pos + i * 3 + 0)
    py = tl.load(pos + i * 3 + 1)
    pz = tl.load(pos + i * 3 + 2)
    rx = tl.load(right + i * 3 + 0)
    ry = tl.load(right + i * 3 + 1)
    rz = tl.load(right + i * 3 + 2)
    fx = tl.load(forward + i * 3 + 0)
    fy = tl.load(forward + i * 3 + 1)
    fz = tl.load(forward + i * 3 + 2)
    bx = tl.load(up + i * 3 + 0)
    by = tl.load(up + i * 3 + 1)
    bz = tl.load(up + i * 3 + 2)
    vx = tl.load(vel + i * 3 + 0)
    vy = tl.load(vel + i * 3 + 1)
    vz = tl.load(vel + i * 3 + 2)

    sfx = tl.load(staged_force + i * 3 + 0)
    sfy = tl.load(staged_force + i * 3 + 1)
    sfz = tl.load(staged_force + i * 3 + 2)
    stx = tl.load(staged_torque + i * 3 + 0)
    sty = tl.load(staged_torque + i * 3 + 1)
    stz = tl.load(staged_torque + i * 3 + 2)

    # ---- scan_special_road ------------------------------------------------
    mr = tl.load(mr_match + i) != 0
    hw_hit = tl.load(hw_match + i) != 0
    hw = (~mr) & hw_hit
    special = mr | hw

    zero = tl.zeros((N,), tl.float32)
    neg_zero = mul(zero, tl.full((N,), -1.0, tl.float32))
    gravity_x = tl.where(mr, tl.load(prev_gravity + i * 3 + 0), zero)
    gravity_y = tl.where(mr, tl.load(prev_gravity + i * 3 + 1),
                         tl.full((N,), -58.80000305175781, tl.float32))
    gravity_z = tl.where(mr, tl.load(prev_gravity + i * 3 + 2), neg_zero)

    snx = tl.where(special, 0.0, tl.load(prev_special_normal + i * 3 + 0))
    sny = tl.where(special, 0.0, tl.load(prev_special_normal + i * 3 + 1))
    snz = tl.where(special, neg_zero, tl.load(prev_special_normal + i * 3 + 2))

    speed = tl.load(cached_kmh + i)
    samples = tl.where(speed <= 50.0, 25,
               tl.where(speed <= 100.0, 18,
               tl.where(speed <= 180.0, 14, 10)))
    sum_x = zero
    sum_y = zero
    sum_z = zero
    hits = tl.zeros((N,), tl.int32)
    for sample in tl.static_range(25):
        take = sample < samples
        use_mr = mr & take & (tl.load(mr_valid + i * 25 + sample) != 0)
        use_hw = hw & take & (tl.load(hw_valid + i * 25 + sample) != 0)
        use = use_mr | use_hw
        nx = tl.where(use_mr, tl.load(mr_normal + (i * 25 + sample) * 3 + 0),
             tl.where(use_hw, tl.load(hw_normal + (i * 25 + sample) * 3 + 0), 0.0))
        ny = tl.where(use_mr, tl.load(mr_normal + (i * 25 + sample) * 3 + 1),
             tl.where(use_hw, tl.load(hw_normal + (i * 25 + sample) * 3 + 1), 0.0))
        nz = tl.where(use_mr, tl.load(mr_normal + (i * 25 + sample) * 3 + 2),
             tl.where(use_hw, tl.load(hw_normal + (i * 25 + sample) * 3 + 2), 0.0))
        sum_x = add(sum_x, nx)
        sum_y = add(sum_y, ny)
        sum_z = add(sum_z, nz)
        hits = hits + tl.where(use, 1, 0)

    divisor = tl.maximum(hits.to(tl.float32), 1.0)
    any_hit = hits != 0
    snx = tl.where(special & any_hit, div(sum_x, divisor), snx)
    sny = tl.where(special & any_hit, div(sum_y, divisor), sny)
    snz = tl.where(special & any_hit, div(sum_z, divisor), snz)

    # body.up = special_normal; body.forward = cross(right, up)
    bx = tl.where(special, snx, bx)
    by = tl.where(special, sny, by)
    bz = tl.where(special, snz, bz)
    nfx, nfy, nfz = cross3(rx, ry, rz, bx, by, bz)
    fx = tl.where(special, nfx, fx)
    fy = tl.where(special, nfy, fy)
    fz = tl.where(special, nfz, fz)
    # HW additionally rebuilds right from cross(up, forward) and normalizes.
    nrx, nry, nrz = cross3(bx, by, bz, fx, fy, fz)
    nrx, nry, nrz = normalize3(nrx, nry, nrz)
    rx = tl.where(hw, nrx, rx)
    ry = tl.where(hw, nry, ry)
    rz = tl.where(hw, nrz, rz)

    road_x = mul(mul(snx, -9.800000190734863), 6.0)
    road_y = mul(mul(sny, -9.800000190734863), 6.0)
    road_z = mul(mul(snz, -9.800000190734863), 6.0)
    use_road = special & any_hit
    gravity_x = tl.where(use_road, road_x, gravity_x)
    gravity_y = tl.where(use_road, road_y, gravity_y)
    gravity_z = tl.where(use_road, road_z, gravity_z)

    # ---- rebuild_body_state ----------------------------------------------
    speed_forward = dot3(vx, vy, vz, fx, fy, fz)
    speed_right = dot3(vx, vy, vz, rx, ry, rz)
    speed_up = dot3(vx, vy, vz, bx, by, bz)
    speed_body = sqrt(dot3(vx, vy, vz, vx, vy, vz))

    # ---- probe_wheels -----------------------------------------------------
    was_working = (tl.load(prev_contact + i) != 0) | special
    hw_value = tl.load(half_width + i)
    hl_value = tl.load(half_length + i)
    sx = tl.load(scale_x + i)
    sy = tl.load(scale_y + i)
    rh = tl.load(raw_height + i)
    unscaled = (sx == 1.0) & (sy == 1.0) & (rh == 1.0)
    raw_wheel = tl.load(wheel_position + i)
    wheel_pos = tl.where(unscaled, raw_wheel, mul(raw_wheel, sy))

    sum_nx = zero
    sum_ny = zero
    sum_nz = zero
    svx = zero
    svy = zero
    svz = zero
    contacts = tl.zeros((N,), tl.int32)
    grounded = tl.zeros((N,), tl.int1)
    surface_out = tl.zeros((N,), tl.int32)
    road_factor_out = tl.full((N,), 1.0, tl.float32)
    aux_x = zero
    aux_y = tl.full((N,), 1.0, tl.float32)
    aux_z = zero
    rail_out = tl.zeros((N,), tl.int1)
    rail_id = tl.zeros((N,), tl.int32)
    rail_set = tl.zeros((N,), tl.int1)
    obstacle_out = tl.zeros((N,), tl.int1)
    road_set = tl.zeros((N,), tl.int1)
    base_dot_position = sub(dot3(px, py, pz, bx, by, bz), 0.5)
    mode1 = tl.load(visual_mode + i) == 1

    for wheel in tl.static_range(4):
        idx = i * 4 + wheel
        valid = tl.load(wheel_valid + idx) != 0
        old = tl.load(old_compression + idx)
        wx = tl.load(wheel_point + idx * 3 + 0)
        wy = tl.load(wheel_point + idx * 3 + 1)
        wz = tl.load(wheel_point + idx * 3 + 2)
        nx = tl.load(wheel_normal + idx * 3 + 0)
        ny = tl.load(wheel_normal + idx * 3 + 1)
        nz = tl.load(wheel_normal + idx * 3 + 2)
        penetration = sub(dot3(wx, wy, wz, bx, by, bz), base_dot_position)
        adjusted = tl.where(mode1, add(penetration, 0.0010000000474974513), penetration)
        compression = tl.minimum(tl.maximum(adjusted, 0.0), 1.0)
        compression = tl.where(valid, compression, 0.0)
        delta = tl.where(valid, sub(compression, old), 0.0)
        tl.store(out_hit + idx, tl.where(valid, 1.0, 0.0))
        tl.store(out_normals + idx * 3 + 0, tl.where(valid, nx, 0.0))
        tl.store(out_normals + idx * 3 + 1, tl.where(valid, ny, 0.0))
        tl.store(out_normals + idx * 3 + 2, tl.where(valid, nz, 0.0))
        tl.store(out_compression + idx, compression)
        tl.store(out_delta + idx, delta)

        grounded = grounded | valid
        contacts = contacts + tl.where(valid, 1, 0)
        sum_nx = add(sum_nx, tl.where(valid, nx, 0.0))
        sum_ny = add(sum_ny, tl.where(valid, ny, 0.0))
        sum_nz = add(sum_nz, tl.where(valid, nz, 0.0))

        first = valid & ~road_set
        surface_out = tl.where(first, tl.load(wheel_surface + idx), surface_out)
        road_factor_out = tl.where(first, tl.load(wheel_road_factor + idx), road_factor_out)
        aux_x = tl.where(first, tl.load(wheel_aux + idx * 3 + 0), aux_x)
        aux_y = tl.where(first, tl.load(wheel_aux + idx * 3 + 1), aux_y)
        aux_z = tl.where(first, tl.load(wheel_aux + idx * 3 + 2), aux_z)
        road_set = road_set | valid

        rail_hit = valid & (tl.load(wheel_rail + idx) != 0)
        rail_id = tl.where(rail_hit & ~rail_set, tl.load(wheel_rail + idx), rail_id)
        rail_out = rail_out | rail_hit
        rail_set = rail_set | rail_hit
        obstacle_out = tl.where(valid, tl.load(wheel_obstacle + idx) != 0, obstacle_out)

        if wheel == 0:
            svx = tl.where(valid, add(svx, tl.load(wheel_sv + idx * 3 + 0)), svx)
            svy = tl.where(valid, add(svy, tl.load(wheel_sv + idx * 3 + 1)), svy)
            svz = tl.where(valid, add(svz, tl.load(wheel_sv + idx * 3 + 2)), svz)

    count_f = contacts.to(tl.float32)
    avg_nx = tl.where(contacts > 0, div(sum_nx, count_f), 0.0)
    avg_ny = tl.where(contacts > 0, div(sum_ny, count_f), 0.0)
    avg_nz = tl.where(contacts > 0, div(sum_nz, count_f), 0.0)

    rising = grounded & ~was_working
    landing = (tl.load(prev_landing + i) != 0) | rising
    shock = (tl.load(prev_shock + i) != 0) | rising
    free_latch = tl.load(prev_free_latch + i) != 0
    free_latch = tl.where(contacts > 2, tl.zeros((N,), tl.int1), free_latch)

    tl.store(out_force + i * 3 + 0, sfx)
    tl.store(out_force + i * 3 + 1, sfy)
    tl.store(out_force + i * 3 + 2, sfz)
    tl.store(out_torque + i * 3 + 0, stx)
    tl.store(out_torque + i * 3 + 1, sty)
    tl.store(out_torque + i * 3 + 2, stz)
    tl.store(out_right + i * 3 + 0, rx)
    tl.store(out_right + i * 3 + 1, ry)
    tl.store(out_right + i * 3 + 2, rz)
    tl.store(out_forward + i * 3 + 0, fx)
    tl.store(out_forward + i * 3 + 1, fy)
    tl.store(out_forward + i * 3 + 2, fz)
    tl.store(out_up + i * 3 + 0, bx)
    tl.store(out_up + i * 3 + 1, by)
    tl.store(out_up + i * 3 + 2, bz)
    tl.store(out_gravity + i * 3 + 0, gravity_x)
    tl.store(out_gravity + i * 3 + 1, gravity_y)
    tl.store(out_gravity + i * 3 + 2, gravity_z)
    tl.store(out_special_normal + i * 3 + 0, snx)
    tl.store(out_special_normal + i * 3 + 1, sny)
    tl.store(out_special_normal + i * 3 + 2, snz)
    tl.store(out_speed_forward + i, speed_forward)
    tl.store(out_speed_right + i, speed_right)
    tl.store(out_speed_up + i, speed_up)
    tl.store(out_speed_body + i, speed_body)
    tl.store(out_contact_working + i, tl.where(grounded | special, 1.0, 0.0))
    tl.store(out_mr + i, tl.where(mr, 1.0, 0.0))
    tl.store(out_hw + i, tl.where(hw, 1.0, 0.0))
    tl.store(out_grounded + i, tl.where(grounded, 1.0, 0.0))
    tl.store(out_average_normal + i * 3 + 0, avg_nx)
    tl.store(out_average_normal + i * 3 + 1, avg_ny)
    tl.store(out_average_normal + i * 3 + 2, avg_nz)
    tl.store(out_surface_velocity + i * 3 + 0, svx)
    tl.store(out_surface_velocity + i * 3 + 1, svy)
    tl.store(out_surface_velocity + i * 3 + 2, svz)
    tl.store(out_aux + i * 3 + 0, aux_x)
    tl.store(out_aux + i * 3 + 1, aux_y)
    tl.store(out_aux + i * 3 + 2, aux_z)
    tl.store(out_surface + i, surface_out)
    tl.store(out_road_factor + i, road_factor_out)
    tl.store(out_rail + i, tl.where(rail_out, 1.0, 0.0))
    tl.store(out_rail_id + i, rail_id)
    tl.store(out_obstacle + i, tl.where(obstacle_out, 1.0, 0.0))
    tl.store(out_contact_rising + i, tl.where(rising, 1.0, 0.0))
    tl.store(out_landing_trigger + i, tl.where(landing, 1.0, 0.0))
    tl.store(out_shock_request + i, tl.where(shock, 1.0, 0.0))
    tl.store(out_free_latch + i, tl.where(free_latch, 1.0, 0.0))
