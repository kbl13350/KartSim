"""Fused register-resident 2ms physics substep Triton mega-kernels (V16.0).

Collapses the 13 separate per-kart post-``build_payload`` Triton kernels
(``live_timer_kernel`` -> ``live_pre_kernel`` -> ``live_post_pre_kernel`` ->
``live_suspension_air_kernel`` -> ``live_longitudinal_kernel`` ->
``live_steering_kernel`` -> ``live_pre_gauge_kernel`` ->
``live_drag_integrate_kernel`` -> ``live_post_gauge_kernel`` ->
``live_collision_kernel`` -> ``live_orientation_kernel`` ->
``live_shock_kernel`` -> ``substep_drift_time_kernel``) into **2 fused
register-resident Triton mega-kernels**:

1. ``fused_substep_stage1_kernel``: Timer + Pre + PostPre + Suspension/Air +
   Longitudinal + Steering + PreGauge + Drag/Velocity Integration (8 -> 1).
2. ``fused_substep_stage2_kernel``: PostGauge + OBB/Recovery Collision +
   Orientation Integration + Landing Shock + optional DriftTime (5 -> 1).

This cuts per-8ms-tick post-query kernel launches from 52 down to 8 while
preserving the exact per-kart execution order, ``rn.f32`` inline-PTX rounding,
and ``f32``/``f64`` boundaries for **0-ULP bit-identical (``torch.equal``)**
parity against the unfused path (``KART_FUSED_SUBSTEP=0``).
"""

from __future__ import annotations

import torch
import triton
import triton.language as tl

from k_live import (
    _add_f64_f32,
    _cross3,
    _div_f64_f32,
    _dot3_xzy,
    _length3_xzy,
    _mul_f64_f32,
    _normalize3_xzy,
    _q_integrate,
    _sq_f64_f32,
    _u32,
)
from ops import add, div, exp64, mul, sqrt, sub

PHYSICS_SUBSTEP_F32 = tl.constexpr(0.0020000000949949026)

# Constant table indices for the 45-float packed kart constant buffer
C_START_ACCEL = tl.constexpr(0)
C_TRANS_ACCEL = tl.constexpr(1)
C_BOOST_ACCEL = tl.constexpr(2)
C_DRIFT_MUL = tl.constexpr(3)
C_DUAL_MUL = tl.constexpr(4)
C_INST_FACTOR = tl.constexpr(5)
C_WALL_MIN_BOUND = tl.constexpr(6)
C_ESCAPE_FORCE = tl.constexpr(7)
C_BACKWARD_ACCEL = tl.constexpr(8)
C_GRIP_BRAKE = tl.constexpr(9)
C_SLIP_BRAKE = tl.constexpr(10)
C_USE_TRANSFORM = tl.constexpr(11)

C_MAX_STEER_DEG = tl.constexpr(12)
C_STEER_CONSTRAINT = tl.constexpr(13)
C_FRONT_GRIP = tl.constexpr(14)
C_REAR_GRIP = tl.constexpr(15)
C_DRIFT_TRIG_FACTOR = tl.constexpr(16)
C_DRIFT_TRIG_TIME = tl.constexpr(17)
C_DRIFT_SLIP_FACTOR = tl.constexpr(18)
C_DRIFT_LEAN_FACTOR = tl.constexpr(19)
C_STEER_LEAN_FACTOR = tl.constexpr(20)
C_CORNER_DRAW_FACTOR = tl.constexpr(21)
C_DRIFT_MAX_GAUGE = tl.constexpr(22)
C_MOTORCYCLE = tl.constexpr(23)

C_SPRING = tl.constexpr(24)
C_POSD = tl.constexpr(25)
C_NEGD = tl.constexpr(26)
C_HALF_W = tl.constexpr(27)
C_HALF_L = tl.constexpr(28)
C_MASS = tl.constexpr(29)
C_AIR = tl.constexpr(30)

C_CHARGE_BOOST_SPEED = tl.constexpr(31)
C_AUTO_CHARGE_LOW = tl.constexpr(32)
C_INST_LENGTH = tl.constexpr(33)
C_INST_GRIP = tl.constexpr(34)
C_INST_BOOST = tl.constexpr(35)
C_INST_BOOST_ADDED = tl.constexpr(36)
C_DRIFT_GAUGE_FACTOR = tl.constexpr(37)
C_CHARGE_BOOST_ADDED = tl.constexpr(38)
C_WALL_COOLDOWN = tl.constexpr(39)
C_DRIFT_GAUGE_RESET = tl.constexpr(40)
C_DRIFT_GAUGE_PRESERVE = tl.constexpr(41)
C_WALL_MIN_VEL = tl.constexpr(42)
C_INST_COOLDOWN = tl.constexpr(43)
C_INST_MIN_VEL = tl.constexpr(44)


@triton.jit
def _const_vec(consts_ptr, idx: tl.constexpr, BLOCK: tl.constexpr):
    return tl.broadcast_to(tl.load(consts_ptr + idx), (BLOCK,))


@triton.jit
def fused_substep_stage1_kernel(
    # Body & wheel state tensors
    pos, pos_lo, right, forward, up, vel, vel_lo, ang,
    staged_force, staged_torque, force, torque, extra,
    gravity_ptr, special_n_ptr,
    hit_ptr, normals_ptr, comp_ptr, delta_ptr,
    avg_n_ptr, sv_ptr, aux_ptr,
    grounded_ptr, obstacle_ptr, surface_ptr, road_factor_ptr, rail_ptr, rail_id_ptr, rc_id_ptr,
    # Packed runtime arrays & integer timestamps
    n_pack, f_pack, stride_env,
    now_i_ptr, moto_i_ptr,
    # Substep inputs & mode flags
    seconds_ptr, fwd_in_ptr, rev_in_ptr, raw_steer_ptr, inverted_ptr,
    visual_mode_ptr, mode0_ptr,
    # Packed kart tuning constants (45 float32)
    consts_ptr,
    # Live query payloads from build_payload_kernel
    mr_match, hw_match, mr_valid, mr_normal, hw_valid, hw_normal,
    wheel_valid, wheel_point, wheel_normal, wheel_surface, wheel_road_factor,
    wheel_rail, wheel_obstacle, wheel_aux, wheel_sv, wheel_rc,
    # Road consumer tables
    rc_kind_ptr, rc_params_ptr,
    # Dimensions & compile-time flags
    n,
    HAS_SPECIAL: tl.constexpr,
    HAS_CONSUMERS: tl.constexpr,
    TEAM_BOOSTER: tl.constexpr,
    GRIP_MODE: tl.constexpr,
    BLOCK: tl.constexpr,
    env_active_ptr=None,
    HAS_ACTIVE: tl.constexpr = False,
):
    """Fused Stage 1: timer -> pre -> post_pre -> suspension/air -> longitudinal -> steering -> pre_gauge -> drag/integrate."""
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    if HAS_ACTIVE:
        # V19.3 active_mask early exit: every load/store below is masked by `m`, so frozen lanes are
        # untouched and active lanes stay 0-ULP identical (pure per-env elementwise math).
        m = m & (tl.load(env_active_ptr + i, mask=m, other=0) != 0)
        if tl.max(m.to(tl.int32), axis=0) == 0:
            return

    zero = tl.zeros((BLOCK,), tl.float32)
    neg_zero = mul(zero, tl.full((BLOCK,), -1.0, tl.float32))
    dt = tl.load(seconds_ptr + i, mask=m, other=0.0)

    # =========================================================================
    # 1. live_timer_kernel
    # =========================================================================
    ms = tl.floor(add(mul(dt, 1000.0), 0.5))
    state_rem = tl.load(n_pack + 36 * stride_env + i, mask=m, other=0.0)
    ps = tl.load(n_pack + 35 * stride_env + i, mask=m, other=0.0)
    idle_t = state_rem <= 0.0
    ps = tl.where(idle_t & (ps != 0.0) & (ps != 2.0), 0.0, ps)
    state_rem = tl.where(idle_t, state_rem, tl.maximum(0.0, sub(state_rem, ms)))
    ps = tl.where((~idle_t) & (state_rem == 0.0), 0.0, ps)

    b50 = tl.load(n_pack + 34 * stride_env + i, mask=m, other=0.0)
    b50 = tl.where(b50 > 0.0, tl.maximum(0.0, sub(b50, dt)), b50)
    b44 = tl.load(n_pack + 33 * stride_env + i, mask=m, other=0.0)
    drift_t = (b44 > 0.0) | (ps == 2.0)
    b44 = tl.where(drift_t, sub(b44, dt), b44)
    exp_t = drift_t & (b44 <= 0.0)
    b44 = tl.where(exp_t, 0.0, b44)
    ps = tl.where(exp_t & (ps == 2.0), 0.0, ps)

    # =========================================================================
    # 2. live_pre_kernel
    # =========================================================================
    px64 = tl.load(pos + i * 3 + 0, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 0, mask=m, other=0.0)
    py64 = tl.load(pos + i * 3 + 1, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 1, mask=m, other=0.0)
    pz64 = tl.load(pos + i * 3 + 2, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 2, mask=m, other=0.0)
    rx = tl.load(right + i * 3 + 0, mask=m, other=1.0)
    ry = tl.load(right + i * 3 + 1, mask=m, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=m, other=0.0)
    fwx = tl.load(forward + i * 3 + 0, mask=m, other=0.0)
    fwy = tl.load(forward + i * 3 + 1, mask=m, other=0.0)
    fwz = tl.load(forward + i * 3 + 2, mask=m, other=1.0)
    bx = tl.load(up + i * 3 + 0, mask=m, other=0.0)
    by = tl.load(up + i * 3 + 1, mask=m, other=1.0)
    bz = tl.load(up + i * 3 + 2, mask=m, other=0.0)
    vx = tl.load(vel + i * 3 + 0, mask=m, other=0.0)
    vy = tl.load(vel + i * 3 + 1, mask=m, other=0.0)
    vz = tl.load(vel + i * 3 + 2, mask=m, other=0.0)
    vx64 = vx.to(tl.float64) + tl.load(vel_lo + i * 3 + 0, mask=m, other=0.0)
    vy64 = vy.to(tl.float64) + tl.load(vel_lo + i * 3 + 1, mask=m, other=0.0)
    vz64 = vz.to(tl.float64) + tl.load(vel_lo + i * 3 + 2, mask=m, other=0.0)

    frx = tl.load(staged_force + i * 3 + 0, mask=m, other=0.0)
    fry = tl.load(staged_force + i * 3 + 1, mask=m, other=0.0)
    frz = tl.load(staged_force + i * 3 + 2, mask=m, other=0.0)
    tqx = tl.load(staged_torque + i * 3 + 0, mask=m, other=0.0)
    tqy = tl.load(staged_torque + i * 3 + 1, mask=m, other=0.0)
    tqz = tl.load(staged_torque + i * 3 + 2, mask=m, other=0.0)
    tl.store(staged_force + i * 3 + 0, 0.0, mask=m)
    tl.store(staged_force + i * 3 + 1, 0.0, mask=m)
    tl.store(staged_force + i * 3 + 2, 0.0, mask=m)
    tl.store(staged_torque + i * 3 + 0, 0.0, mask=m)
    tl.store(staged_torque + i * 3 + 1, 0.0, mask=m)
    tl.store(staged_torque + i * 3 + 2, 0.0, mask=m)

    cached_kmh = tl.load(n_pack + 57 * stride_env + i, mask=m, other=0.0)

    if HAS_SPECIAL:
        mr = tl.load(mr_match + i, mask=m, other=0) != 0
        hw_hit = tl.load(hw_match + i, mask=m, other=0) != 0
        hw = (~mr) & hw_hit
        special_c = mr | hw

        gravity_x = tl.where(mr, tl.load(gravity_ptr + i * 3 + 0, mask=m, other=0.0), zero)
        gravity_y = tl.where(mr, tl.load(gravity_ptr + i * 3 + 1, mask=m, other=0.0),
                             tl.full((BLOCK,), -58.80000305175781, tl.float32))
        gravity_z = tl.where(mr, tl.load(gravity_ptr + i * 3 + 2, mask=m, other=0.0), neg_zero)

        snx = tl.where(special_c, 0.0, tl.load(special_n_ptr + i * 3 + 0, mask=m, other=0.0))
        sny = tl.where(special_c, 0.0, tl.load(special_n_ptr + i * 3 + 1, mask=m, other=0.0))
        snz = tl.where(special_c, neg_zero, tl.load(special_n_ptr + i * 3 + 2, mask=m, other=0.0))

        samples = tl.where(cached_kmh <= 50.0, 25,
                  tl.where(cached_kmh <= 100.0, 18,
                  tl.where(cached_kmh <= 180.0, 14, 10)))
        sum_x = zero
        sum_y = zero
        sum_z = zero
        hits_sp = tl.zeros((BLOCK,), tl.int32)
        for sample in tl.static_range(25):
            take = sample < samples
            use_mr = m & mr & take & (tl.load(mr_valid + i * 25 + sample, mask=m, other=0) != 0)
            use_hw = m & hw & take & (tl.load(hw_valid + i * 25 + sample, mask=m, other=0) != 0)
            use = use_mr | use_hw
            nx_s = tl.where(use_mr, tl.load(mr_normal + (i * 25 + sample) * 3 + 0, mask=use_mr, other=0.0),
                   tl.where(use_hw, tl.load(hw_normal + (i * 25 + sample) * 3 + 0, mask=use_hw, other=0.0), 0.0))
            ny_s = tl.where(use_mr, tl.load(mr_normal + (i * 25 + sample) * 3 + 1, mask=use_mr, other=0.0),
                   tl.where(use_hw, tl.load(hw_normal + (i * 25 + sample) * 3 + 1, mask=use_hw, other=0.0), 0.0))
            nz_s = tl.where(use_mr, tl.load(mr_normal + (i * 25 + sample) * 3 + 2, mask=use_mr, other=0.0),
                   tl.where(use_hw, tl.load(hw_normal + (i * 25 + sample) * 3 + 2, mask=use_hw, other=0.0), 0.0))
            sum_x = add(sum_x, nx_s)
            sum_y = add(sum_y, ny_s)
            sum_z = add(sum_z, nz_s)
            hits_sp = hits_sp + tl.where(use, 1, 0)

        divisor = tl.maximum(hits_sp.to(tl.float32), 1.0)
        any_hit = hits_sp != 0
        snx = tl.where(special_c & any_hit, div(sum_x, divisor), snx)
        sny = tl.where(special_c & any_hit, div(sum_y, divisor), sny)
        snz = tl.where(special_c & any_hit, div(sum_z, divisor), snz)

        bx = tl.where(special_c & any_hit, snx, bx)
        by = tl.where(special_c & any_hit, sny, by)
        bz = tl.where(special_c & any_hit, snz, bz)
        nfx, nfy, nfz = _cross3(rx, ry, rz, bx, by, bz)
        fwx = tl.where(special_c & any_hit, nfx, fwx)
        fwy = tl.where(special_c & any_hit, nfy, fwy)
        fwz = tl.where(special_c & any_hit, nfz, fwz)
        nrx, nry, nrz = _cross3(bx, by, bz, fwx, fwy, fwz)
        nrx, nry, nrz = _normalize3_xzy(nrx, nry, nrz)
        rx = tl.where(hw & any_hit, nrx, rx)
        ry = tl.where(hw & any_hit, nry, ry)
        rz = tl.where(hw & any_hit, nrz, rz)

        road_x = mul(mul(snx, -9.800000190734863), 6.0)
        road_y = mul(mul(sny, -9.800000190734863), 6.0)
        road_z = mul(mul(snz, -9.800000190734863), 6.0)
        use_road = special_c & any_hit
        gravity_x = tl.where(use_road, road_x, gravity_x)
        gravity_y = tl.where(use_road, road_y, gravity_y)
        gravity_z = tl.where(use_road, road_z, gravity_z)

        tl.store(right + i * 3 + 0, rx, mask=m)
        tl.store(right + i * 3 + 1, ry, mask=m)
        tl.store(right + i * 3 + 2, rz, mask=m)
        tl.store(forward + i * 3 + 0, fwx, mask=m)
        tl.store(forward + i * 3 + 1, fwy, mask=m)
        tl.store(forward + i * 3 + 2, fwz, mask=m)
        tl.store(up + i * 3 + 0, bx, mask=m)
        tl.store(up + i * 3 + 1, by, mask=m)
        tl.store(up + i * 3 + 2, bz, mask=m)
        tl.store(special_n_ptr + i * 3 + 0, snx, mask=m)
        tl.store(special_n_ptr + i * 3 + 1, sny, mask=m)
        tl.store(special_n_ptr + i * 3 + 2, snz, mask=m)
    else:
        mr = tl.zeros((BLOCK,), tl.int1)
        hw = tl.zeros((BLOCK,), tl.int1)
        special_c = tl.zeros((BLOCK,), tl.int1)
        snx = zero
        sny = zero
        snz = zero
        gravity_x = zero
        gravity_y = tl.full((BLOCK,), -58.80000305175781, tl.float32)
        gravity_z = neg_zero

    tl.store(gravity_ptr + i * 3 + 0, gravity_x, mask=m)
    tl.store(gravity_ptr + i * 3 + 1, gravity_y, mask=m)
    tl.store(gravity_ptr + i * 3 + 2, gravity_z, mask=m)

    speed_forward = add(add(_mul_f64_f32(vx64, fwx), _mul_f64_f32(vz64, fwz)), _mul_f64_f32(vy64, fwy))
    speed_right = add(add(_mul_f64_f32(vx64, rx), _mul_f64_f32(vz64, rz)), _mul_f64_f32(vy64, ry))
    speed_up = add(add(_mul_f64_f32(vx64, bx), _mul_f64_f32(vz64, bz)), _mul_f64_f32(vy64, by))
    speed_body = sqrt(add(add(_sq_f64_f32(vx64), _sq_f64_f32(vz64)), _sq_f64_f32(vy64)))

    was_working = (tl.load(f_pack + 20 * stride_env + i, mask=m, other=0.0) != 0.0) | special_c
    sum_nx = zero
    sum_ny = zero
    sum_nz = zero
    svx = zero
    svy = zero
    svz = zero
    contacts = tl.zeros((BLOCK,), tl.int32)
    grounded = tl.zeros((BLOCK,), tl.int1)
    surface_out = tl.zeros((BLOCK,), tl.int32)
    rc_out = tl.zeros((BLOCK,), tl.int32)
    road_factor_out = tl.full((BLOCK,), 1.0, tl.float32)
    aux_x = zero
    aux_y = tl.full((BLOCK,), 1.0, tl.float32)
    aux_z = zero
    rail_out = tl.zeros((BLOCK,), tl.int1)
    rail_id = tl.zeros((BLOCK,), tl.int32)
    rail_set = tl.zeros((BLOCK,), tl.int1)
    obstacle_out = tl.zeros((BLOCK,), tl.int1)
    road_set = tl.zeros((BLOCK,), tl.int1)
    base_dot_position = sub(add(add(_mul_f64_f32(px64, bx), _mul_f64_f32(pz64, bz)), _mul_f64_f32(py64, by)), 0.5)
    mode1 = tl.load(visual_mode_ptr + i, mask=m, other=0) == 1

    # Also compute suspension contributions inline while iterating over wheels 0..3
    # (exact same order & rn.f32 operations as live_suspension_air_kernel!)
    wux, wuy, wuz = bx, -bz, by
    sp_c = _const_vec(consts_ptr, C_SPRING, BLOCK)
    pd_c = _const_vec(consts_ptr, C_POSD, BLOCK)
    nd_c = _const_vec(consts_ptr, C_NEGD, BLOCK)
    hw_c = _const_vec(consts_ptr, C_HALF_W, BLOCK)
    hl_c = _const_vec(consts_ptr, C_HALF_L, BLOCK)

    for wheel in tl.static_range(4):
        idx = i * 4 + wheel
        valid = m & (tl.load(wheel_valid + idx, mask=m, other=0) != 0)
        old = tl.load(comp_ptr + idx, mask=m, other=0.0)
        wx = tl.load(wheel_point + idx * 3 + 0, mask=valid, other=0.0)
        wy = tl.load(wheel_point + idx * 3 + 1, mask=valid, other=0.0)
        wz = tl.load(wheel_point + idx * 3 + 2, mask=valid, other=0.0)
        nx = tl.load(wheel_normal + idx * 3 + 0, mask=valid, other=0.0)
        ny = tl.load(wheel_normal + idx * 3 + 1, mask=valid, other=0.0)
        nz = tl.load(wheel_normal + idx * 3 + 2, mask=valid, other=0.0)
        penetration = sub(_dot3_xzy(wx, wy, wz, bx, by, bz), base_dot_position)
        adjusted = tl.where(mode1, add(penetration, 0.0010000000474974513), penetration)
        compression = tl.minimum(tl.maximum(adjusted, 0.0), 1.0)
        compression = tl.where(valid, compression, 0.0)
        delta_w = tl.where(valid, sub(compression, old), 0.0)
        tl.store(hit_ptr + idx, tl.where(valid, 1.0, 0.0), mask=m)
        tl.store(normals_ptr + idx * 3 + 0, tl.where(valid, nx, 0.0), mask=m)
        tl.store(normals_ptr + idx * 3 + 1, tl.where(valid, ny, 0.0), mask=m)
        tl.store(normals_ptr + idx * 3 + 2, tl.where(valid, nz, 0.0), mask=m)
        tl.store(comp_ptr + idx, compression, mask=m)
        tl.store(delta_ptr + idx, delta_w, mask=m)

        grounded = grounded | valid
        contacts = contacts + tl.where(valid, 1, 0)
        sum_nx = add(sum_nx, tl.where(valid, nx, 0.0))
        sum_ny = add(sum_ny, tl.where(valid, ny, 0.0))
        sum_nz = add(sum_nz, tl.where(valid, nz, 0.0))

        first = valid & (~road_set)
        surface_out = tl.where(first, tl.load(wheel_surface + idx, mask=first, other=0), surface_out)
        if HAS_CONSUMERS:
            rc_out = tl.where(first, tl.load(wheel_rc + idx, mask=first, other=0), rc_out)
        road_factor_out = tl.where(first, tl.load(wheel_road_factor + idx, mask=first, other=1.0), road_factor_out)
        aux_x = tl.where(first, tl.load(wheel_aux + idx * 3 + 0, mask=first, other=0.0), aux_x)
        aux_y = tl.where(first, tl.load(wheel_aux + idx * 3 + 1, mask=first, other=1.0), aux_y)
        aux_z = tl.where(first, tl.load(wheel_aux + idx * 3 + 2, mask=first, other=0.0), aux_z)
        road_set = road_set | valid

        w_rail_val = tl.load(wheel_rail + idx, mask=valid, other=0)
        rail_hit = valid & (w_rail_val != 0)
        rail_id = tl.where(rail_hit & (~rail_set), w_rail_val, rail_id)
        rail_out = rail_out | rail_hit
        rail_set = rail_set | rail_hit
        obstacle_out = tl.where(valid, tl.load(wheel_obstacle + idx, mask=valid, other=0) != 0, obstacle_out)

        if wheel == 0:
            svx = tl.where(valid, add(svx, tl.load(wheel_sv + idx * 3 + 0, mask=valid, other=0.0)), svx)
            svy = tl.where(valid, add(svy, tl.load(wheel_sv + idx * 3 + 1, mask=valid, other=0.0)), svy)
            svz = tl.where(valid, add(svz, tl.load(wheel_sv + idx * 3 + 2, mask=valid, other=0.0)), svz)

    count_f = contacts.to(tl.float32)
    avg_nx = tl.where(contacts > 0, div(sum_nx, count_f), 0.0)
    avg_ny = tl.where(contacts > 0, div(sum_ny, count_f), 0.0)
    avg_nz = tl.where(contacts > 0, div(sum_nz, count_f), 0.0)

    rising = grounded & (~was_working)
    landing = (tl.load(f_pack + 22 * stride_env + i, mask=m, other=0.0) != 0.0) | rising
    shock_f = (tl.load(f_pack + 23 * stride_env + i, mask=m, other=0.0) != 0.0) | rising
    free_latch = tl.load(f_pack + 24 * stride_env + i, mask=m, other=0.0) != 0.0
    free_latch = tl.where(contacts > 2, tl.zeros((BLOCK,), tl.int1), free_latch)
    contact_working = grounded | special_c

    tl.store(n_pack + 52 * stride_env + i, speed_forward, mask=m)
    tl.store(n_pack + 53 * stride_env + i, speed_right, mask=m)
    tl.store(n_pack + 54 * stride_env + i, speed_up, mask=m)
    tl.store(n_pack + 55 * stride_env + i, speed_body, mask=m)
    tl.store(f_pack + 20 * stride_env + i, tl.where(contact_working, 1.0, 0.0), mask=m)
    tl.store(f_pack + 18 * stride_env + i, tl.where(mr, 1.0, 0.0), mask=m)
    tl.store(f_pack + 19 * stride_env + i, tl.where(hw, 1.0, 0.0), mask=m)
    tl.store(grounded_ptr + i, tl.where(grounded, 1.0, 0.0), mask=m)
    tl.store(avg_n_ptr + i * 3 + 0, avg_nx, mask=m)
    tl.store(avg_n_ptr + i * 3 + 1, avg_ny, mask=m)
    tl.store(avg_n_ptr + i * 3 + 2, avg_nz, mask=m)
    tl.store(sv_ptr + i * 3 + 0, svx, mask=m)
    tl.store(sv_ptr + i * 3 + 1, svy, mask=m)
    tl.store(sv_ptr + i * 3 + 2, svz, mask=m)
    tl.store(aux_ptr + i * 3 + 0, aux_x, mask=m)
    tl.store(aux_ptr + i * 3 + 1, aux_y, mask=m)
    tl.store(aux_ptr + i * 3 + 2, aux_z, mask=m)
    tl.store(surface_ptr + i, surface_out, mask=m)
    if HAS_CONSUMERS:
        tl.store(rc_id_ptr + i, rc_out, mask=m)
    tl.store(road_factor_ptr + i, road_factor_out, mask=m)
    tl.store(rail_ptr + i, tl.where(rail_out, 1.0, 0.0), mask=m)
    tl.store(rail_id_ptr + i, rail_id, mask=m)
    tl.store(obstacle_ptr + i, tl.where(obstacle_out, 1.0, 0.0), mask=m)
    tl.store(f_pack + 21 * stride_env + i, tl.where(rising, 1.0, 0.0), mask=m)
    tl.store(f_pack + 22 * stride_env + i, tl.where(landing, 1.0, 0.0), mask=m)
    tl.store(f_pack + 23 * stride_env + i, tl.where(shock_f, 1.0, 0.0), mask=m)
    tl.store(f_pack + 24 * stride_env + i, tl.where(free_latch, 1.0, 0.0), mask=m)

    # =========================================================================
    # 3. live_post_pre_kernel
    # =========================================================================
    full = tl.load(mode0_ptr + i, mask=m, other=0) != 0
    active_c = grounded | mr | hw

    motion_mode = tl.load(n_pack + 63 * stride_env + i, mask=m, other=0.0)
    capture_rail = (motion_mode == 0.0) & rail_out
    motion_mode = tl.where(capture_rail, 1.0, motion_mode)
    old_delay = tl.load(n_pack + 65 * stride_env + i, mask=m, other=0.0)
    rail_delay = tl.where(capture_rail, 0.009999999776482582, old_delay)
    rail_reset = (tl.load(f_pack + 27 * stride_env + i, mask=m, other=0.0) != 0.0) | (surface_out == 7)

    delayed_d = tl.load(f_pack + 3 * stride_env + i, mask=m, other=0.0) != 0.0
    can_arm_delayed = (not GRIP_MODE) & active_c & (~full) & delayed_d
    drift_decay = tl.load(n_pack + 30 * stride_env + i, mask=m, other=0.0)
    armed = can_arm_delayed & (drift_decay <= 0.0)
    cleared_pp = (~active_c) & (~full)
    active_drift = tl.where(cleared_pp, tl.zeros((BLOCK,), tl.int1),
                   tl.where(armed, tl.full((BLOCK,), 1, tl.int1),
                            tl.load(f_pack + 0 * stride_env + i, mask=m, other=0.0) != 0.0))
    trigger_phase = tl.where(cleared_pp, tl.zeros((BLOCK,), tl.int1),
                    tl.where(armed, tl.full((BLOCK,), 1, tl.int1),
                             tl.load(f_pack + 1 * stride_env + i, mask=m, other=0.0) != 0.0))
    drift_tail = tl.where(armed, speed_forward > 0.0,
                          tl.load(f_pack + 9 * stride_env + i, mask=m, other=0.0) != 0.0)
    one_drift = tl.where(cleared_pp, tl.zeros((BLOCK,), tl.int1),
                         tl.load(f_pack + 2 * stride_env + i, mask=m, other=0.0) != 0.0)
    steer_env = tl.where(cleared_pp, 0.0, tl.load(n_pack + 23 * stride_env + i, mask=m, other=0.0))

    live_accel = tl.load(n_pack + 40 * stride_env + i, mask=m, other=0.0)
    drive_scale = tl.load(n_pack + 39 * stride_env + i, mask=m, other=0.0)
    if HAS_SPECIAL:
        factor_hw = mul(mul(live_accel, drive_scale), 1.5)
        hover_hw = hw & (~grounded) & (~full)
        frx = tl.where(hover_hw, add(frx, mul(mul(snx, -10.0), factor_hw)), frx)
        fry = tl.where(hover_hw, add(fry, mul(mul(sny, -10.0), factor_hw)), fry)
        frz = tl.where(hover_hw, add(frz, mul(mul(snz, -10.0), factor_hw)), frz)

    tl.store(n_pack + 63 * stride_env + i, motion_mode, mask=m)
    tl.store(n_pack + 65 * stride_env + i, rail_delay, mask=m)
    tl.store(f_pack + 27 * stride_env + i, tl.where(rail_reset, 1.0, 0.0), mask=m)
    tl.store(f_pack + 3 * stride_env + i, tl.where(can_arm_delayed, 0.0, tl.where(delayed_d, 1.0, 0.0)), mask=m)

    # =========================================================================
    # 4. live_suspension_air_kernel
    # =========================================================================
    mass_v = _const_vec(consts_ptr, C_MASS, BLOCK)
    wfx, wfy, wfz = frx, -frz, fry
    wtx, wty, wtz = tqx, -tqz, tqy

    for wheel in tl.static_range(4):
        base = i * 4 + wheel
        d_val = tl.load(delta_ptr + base, mask=m, other=0.0)
        raw_sp = add(mul(sp_c, tl.load(comp_ptr + base, mask=m, other=0.0)),
                     mul(div(d_val, dt), tl.where(d_val > 0.0, pd_c, nd_c)))
        spring_force = tl.where(tl.load(hit_ptr + base, mask=m, other=0.0) != 0.0, raw_sp, 0.0)

        nb = i * 12 + wheel * 3
        wnx = tl.load(normals_ptr + nb + 0, mask=m, other=0.0)
        wny = tl.load(normals_ptr + nb + 1, mask=m, other=0.0)
        wnz = tl.load(normals_ptr + nb + 2, mask=m, other=0.0)
        dot_w = add(add(mul(wnx, wux), mul(-wnz, wuy)), mul(wny, wuz))
        vertical = tl.where(spring_force > 0.0, mul(dot_w, spring_force), 0.0)

        wfx = add(wfx, mul(wux, vertical))
        wfy = add(wfy, mul(wuy, vertical))
        wfz = add(wfz, mul(wuz, vertical))

        side_w = 1.0 - 2.0 * (wheel % 2)
        front_w = 1.0 - 2.0 * (wheel // 2)
        ox_w = mul(hw_c, side_w)
        oy_w = mul(-hl_c, front_w)
        cx_w = sub(mul(oy_w, vertical), mul(0.0, 0.0))
        cy_w = sub(mul(0.0, 0.0), mul(ox_w, vertical))
        wtx = add(wtx, mul(cx_w, 0.10000000149011612))
        wty = add(wty, mul(cy_w, 0.10000000149011612))

    wfx = add(wfx, mul(gravity_x, mass_v))
    wfy = add(wfy, mul(-gravity_z, mass_v))
    wfz = add(wfz, mul(gravity_y, mass_v))
    susp_fx, susp_fy, susp_fz = wfx, wfz, -wfy
    susp_tx, susp_ty, susp_tz = wtx, wtz, -wty

    gdiv = tl.load(n_pack + 44 * stride_env + i, mask=m, other=1.0)
    air_fx = add(frx, div(mul(gravity_x, mass_v), gdiv))
    air_fy = add(fry, div(mul(gravity_y, mass_v), gdiv))
    air_fz = add(frz, div(mul(gravity_z, mass_v), gdiv))
    ax = tl.load(ang + i * 3 + 0, mask=m, other=0.0)
    ay = tl.load(ang + i * 3 + 1, mask=m, other=0.0)
    az = tl.load(ang + i * 3 + 2, mask=m, other=0.0)
    air_tx = sub(tqx, mul(ax, 30.0))
    air_ty = sub(tqy, mul(ay, 30.0))
    air_tz = sub(tqz, mul(az, 30.0))
    free_air = free_latch | (motion_mode == 4.0) | (motion_mode == 6.0)
    corr_z = mul(sub(1.0, by), tl.where(ry > 0.0, 90.0, -90.0))
    air_tz = tl.where(free_air & (by < 0.5), sub(air_tz, corr_z), air_tz)
    air_tx = tl.where(free_air & (fwy > 0.5), add(air_tx, mul(add(fwy, 1.0), 90.0)),
             tl.where(free_air & (fwy < -0.5), sub(air_tx, mul(sub(1.0, fwy), 90.0)), air_tx))

    frx = tl.where(full, frx, tl.where(active_c, susp_fx, air_fx))
    fry = tl.where(full, fry, tl.where(active_c, susp_fy, air_fy))
    frz = tl.where(full, frz, tl.where(active_c, susp_fz, air_fz))
    tqx = tl.where(full, tqx, tl.where(active_c, susp_tx, air_tx))
    tqy = tl.where(full, tqy, tl.where(active_c, susp_ty, air_ty))
    tqz = tl.where(full, tqz, tl.where(active_c, susp_tz, air_tz))

    # =========================================================================
    # 5. live_longitudinal_kernel
    # =========================================================================
    suppressed = tl.load(f_pack + 13 * stride_env + i, mask=m, other=0.0) != 0.0
    write_drive = m & active_c & (~full) & (~suppressed)

    lv = -rz
    rv_n = -avg_nz
    fax_road = sub(mul(lv, avg_ny), mul(ry, rv_n))
    fax_vert = sub(mul(ry, avg_nx), mul(rx, avg_ny))
    fay_road = sub(mul(rx, rv_n), mul(lv, avg_nx))
    faz_road = -fax_vert

    if HAS_SPECIAL:
        hw_hover = hw & (~grounded)
        fax = tl.where(hw_hover, mul(snx, -10.0), fax_road)
        fay = tl.where(hw_hover, mul(sny, -10.0), fay_road)
        faz = tl.where(hw_hover, mul(snz, -10.0), faz_road)
    else:
        fax, fay, faz = fax_road, fay_road, faz_road

    locked = (tl.load(f_pack + 12 * stride_env + i, mask=write_drive, other=0.0) != 0.0) \
        | (tl.load(f_pack + 29 * stride_env + i, mask=write_drive, other=0.0) != 0.0)
    fwd_input = tl.load(fwd_in_ptr + i, mask=write_drive, other=0.0)
    rev_input = tl.load(rev_in_ptr + i, mask=write_drive, other=0.0)
    drive = (fwd_input > 0.0) & (~locked)

    anim_slot = tl.load(n_pack + 50 * stride_env + i, mask=write_drive, other=0.0)
    in_boost = (ps >= 1.0) & (ps <= 11.0)
    transform_b = (ps != 2.0) & ((anim_slot == 2.0) | (anim_slot == 4.0) | (anim_slot == 5.0) | (anim_slot == 6.0))
    use_tb = (_const_vec(consts_ptr, C_USE_TRANSFORM, BLOCK) != 0.0) & transform_b
    booster = tl.where(in_boost, tl.where(use_tb, _const_vec(consts_ptr, C_TRANS_ACCEL, BLOCK),
                                          _const_vec(consts_ptr, C_BOOST_ACCEL, BLOCK)), 1.0)
    if not GRIP_MODE:
        booster = tl.where(ps == 2.0, mul(booster, _const_vec(consts_ptr, C_DRIFT_MUL, BLOCK)), booster)
    booster = mul(booster, tl.load(n_pack + 88 * stride_env + i, mask=write_drive, other=1.0))
    booster = tl.where(ps == 10.0, mul(booster, _const_vec(consts_ptr, C_DUAL_MUL, BLOCK)), booster)

    inst_f = _const_vec(consts_ptr, C_INST_FACTOR, BLOCK)
    inst_mul = tl.where(_const_vec(consts_ptr, C_WALL_MIN_BOUND, BLOCK) > cached_kmh, mul(inst_f, 2.0), inst_f)
    booster = tl.where(tl.load(f_pack + 6 * stride_env + i, mask=write_drive, other=0.0) != 0.0, mul(booster, inst_mul), booster)

    drive_force = mul(live_accel, drive_scale)
    drive_force = tl.where(ps == 1.0, _const_vec(consts_ptr, C_START_ACCEL, BLOCK), drive_force)
    drive_force = tl.where(one_drift, _const_vec(consts_ptr, C_ESCAPE_FORCE, BLOCK), drive_force)
    dx_f = mul(mul(mul(fax, drive_force), fwd_input), booster)
    dy_f = mul(mul(mul(fay, drive_force), fwd_input), booster)
    dz_f = mul(mul(mul(faz, drive_force), fwd_input), booster)
    dfx = add(frx, dx_f)
    dfy = add(fry, dy_f)
    dfz = add(frz, dz_f)

    drifting_l = active_drift | one_drift
    recovery_l = tl.where(drifting_l, speed_body, tl.minimum(5.0, speed_body))
    recovery_l = tl.where(speed_forward < 0.0, recovery_l, 0.0)
    mg = tl.load(n_pack + 56 * stride_env + i, mask=write_drive, other=0.0)
    dfx = add(dfx, mul(mul(fwx, recovery_l), mg))
    dfy = add(dfy, mul(mul(fwy, recovery_l), mg))
    dfz = add(dfz, mul(mul(fwz, recovery_l), mg))

    rev_acc = tl.load(n_pack + 22 * stride_env + i, mask=write_drive, other=0.0)
    wants_brake = (rev_input > 0.0) | locked
    braking = wants_brake
    slow_l = speed_forward < 0.5
    rev_acc = tl.where(wants_brake & slow_l, add(rev_acc, dt), rev_acc)
    rev_acc = tl.where(wants_brake & slow_l & (speed_forward < -0.5), 1.0, rev_acc)
    reverse_ready = rev_acc > 0.2
    can_reverse = reverse_ready & wants_brake & slow_l & (~locked)
    rforce = -mul(_const_vec(consts_ptr, C_BACKWARD_ACCEL, BLOCK), drive_scale)
    rfx = mul(mul(fax, rforce), rev_input)
    rfy = mul(mul(fay, rforce), rev_input)
    rfz = mul(mul(faz, rforce), rev_input)
    bfx = tl.where(can_reverse, add(frx, rfx), frx)
    bfy = tl.where(can_reverse, add(fry, rfy), fry)
    bfz = tl.where(can_reverse, add(frz, rfz), frz)
    braking = tl.where(can_reverse, False, braking)

    clear_v = braking & slow_l & (((~reverse_ready) & (tl.abs(speed_right) < 0.2))
                                  | (reverse_ready & locked & (speed_forward >= -0.5)))
    braking = tl.where(clear_v, False, braking)
    cvx64 = tl.where(clear_v, 0.0, vx64)
    cvy64 = tl.where(clear_v, 0.0, vy64)
    cvz64 = tl.where(clear_v, 0.0, vz64)

    coast_l = (~wants_brake) & (speed_forward >= -0.5) & (speed_forward <= 0.5)
    rev_acc = tl.where(coast_l, add(rev_acc, dt), rev_acc)

    mag_v = sqrt(add(add(_sq_f64_f32(cvx64), _sq_f64_f32(cvz64)), _sq_f64_f32(cvy64)))
    tx_b = tl.where(mag_v > 0.0, _div_f64_f32(cvx64, mag_v), 1.0)
    ty_b = tl.where(mag_v > 0.0, _div_f64_f32(cvy64, mag_v), 1.0)
    tz_b = tl.where(mag_v > 0.0, _div_f64_f32(cvz64, mag_v), 1.0)
    updot_b = add(add(mul(tx_b, bx), mul(tz_b, bz)), mul(ty_b, by))
    tx_b = sub(tx_b, mul(bx, updot_b))
    ty_b = sub(ty_b, mul(by, updot_b))
    tz_b = sub(tz_b, mul(bz, updot_b))
    fdot2 = add(add(mul(tx_b, fax), mul(tz_b, faz)), mul(ty_b, fay))
    brake_force = tl.where(fdot2 > 0.800000011920929,
                           _const_vec(consts_ptr, C_GRIP_BRAKE, BLOCK),
                           _const_vec(consts_ptr, C_SLIP_BRAKE, BLOCK))
    bfx = tl.where(braking, sub(bfx, mul(tx_b, brake_force)), bfx)
    bfy = tl.where(braking, sub(bfy, mul(ty_b, brake_force)), bfy)
    bfz = tl.where(braking, sub(bfz, mul(tz_b, brake_force)), bfz)

    frx = tl.where(write_drive, tl.where(drive, dfx, bfx), frx)
    fry = tl.where(write_drive, tl.where(drive, dfy, bfy), fry)
    frz = tl.where(write_drive, tl.where(drive, dfz, bfz), frz)
    tl.store(n_pack + 22 * stride_env + i, tl.where(drive, 0.0, rev_acc), mask=write_drive)
    clear_vel_m = write_drive & (~drive) & clear_v
    vx64 = tl.where(clear_vel_m, 0.0, vx64)
    vy64 = tl.where(clear_vel_m, 0.0, vy64)
    vz64 = tl.where(clear_vel_m, 0.0, vz64)

    # =========================================================================
    # 6. live_steering_kernel
    # =========================================================================
    motorcycle_ = _const_vec(consts_ptr, C_MOTORCYCLE, BLOCK) != 0.0
    gs = sqrt(add(mul(speed_forward, speed_forward), mul(speed_right, speed_right)))
    direction = tl.where(speed_forward > 0.0, 1.0, -1.0)
    raw = tl.load(raw_steer_ptr + i, mask=write_drive, other=0.0)
    steer = mul(raw, tl.where(tl.load(inverted_ptr + i, mask=write_drive, other=0.0) != 0.0, -1.0, 1.0))
    max_steer = div(mul(3.141592025756836, _const_vec(consts_ptr, C_MAX_STEER_DEG, BLOCK)), 180.0)
    angle = mul(steer, max_steer)
    constraint = div(speed_forward, _const_vec(consts_ptr, C_STEER_CONSTRAINT, BLOCK))
    constraint = mul(constraint, tl.load(n_pack + 42 * stride_env + i, mask=write_drive, other=1.0))
    constraint = mul(constraint, tl.load(n_pack + 87 * stride_env + i, mask=write_drive, other=1.0))
    constraint = tl.abs(constraint)
    angle = mul(exp64(mul(constraint, -1.0)), angle)

    env_s = steer_env
    env_clip = (fwd_input != 0.0) & (mul(env_s, angle) > 0.0) & (tl.abs(env_s) < tl.abs(angle))
    angle = tl.where(env_clip, env_s, angle)
    env_s = tl.where(env_clip, env_s, angle)

    drifting_at_entry = active_drift | one_drift
    one_s = tl.zeros((BLOCK,), tl.int1)
    active_s = active_drift
    trigger_s = trigger_phase
    road_now = tl.where(surface_out == 3, 1.0, tl.where(surface_out == 4, 2.0, 0.0))
    b44_s = b44
    b50_s = b50
    ps_s = ps
    state_rem_s = state_rem

    ground_high = gs > 5.0
    front_yaw = div(mul(ay, 0.5), gs)
    rear_yaw = front_yaw
    lateral_ratio = div(speed_right, gs)
    tt_init = tl.load(n_pack + 25 * stride_env + i, mask=write_drive, other=0.0)
    transient = tl.minimum(mul(tl.abs(tt_init), 2.0), 0.9900000095367432)
    denom_m = add(mul(0.9000000357627869, transient), 1.1399999856948853)
    lateral_ratio = tl.where(motorcycle_, div(lateral_ratio, denom_m), lateral_ratio)

    special_rd = (road_now > 0.0) & (tl.load(f_pack + 10 * stride_env + i, mask=write_drive, other=0.0) != 0.0)
    drop_rd = (not GRIP_MODE) & special_rd & (tl.abs(lateral_ratio) > 0.6000000238418579) & (~(b44_s > 0.0))
    road_now = tl.where(drop_rd, 0.0, road_now)
    b50_s = tl.where(drop_rd, 0.0, b50_s)
    b44_s = tl.where(drop_rd, 0.5, b44_s)
    ps_s = tl.where(drop_rd, 2.0, ps_s)
    state_rem_s = tl.where(drop_rd, 0.0, state_rem_s)

    one_s = one_s | ((~active_drift) & (~trigger_s) & (tl.abs(speed_right) > mul(tl.abs(speed_forward), 1.2))
                     & (gs > 15.0))

    in_trigger = ground_high & trigger_s
    tire_env_now = tl.load(n_pack + 31 * stride_env + i, mask=write_drive, other=0.0)
    tire_env_rate_now = tl.load(n_pack + 32 * stride_env + i, mask=write_drive, other=0.0)
    drift_decay_s = drift_decay
    trigger_timer_now = tl.load(n_pack + 0 * stride_env + i, mask=write_drive, other=0.0)
    trigger_raw_now = tl.load(n_pack + 28 * stride_env + i, mask=write_drive, other=0.0)
    gauge_window_init = tl.load(f_pack + 4 * stride_env + i, mask=m, other=0.0) != 0.0
    gauge_window_now = gauge_window_init
    gauge_elapsed_now = tl.load(n_pack + 1 * stride_env + i, mask=write_drive, other=0.0)
    pending_now = tl.load(n_pack + 2 * stride_env + i, mask=write_drive, other=0.0)
    committed_init = tl.load(n_pack + 3 * stride_env + i, mask=m, other=0.0)
    committed_now = committed_init
    last_pending_now = tl.load(n_pack + 21 * stride_env + i, mask=write_drive, other=0.0)
    road_transient_now = tl.load(n_pack + 29 * stride_env + i, mask=write_drive, other=0.0)
    drift_tail_s = drift_tail
    moto_ts_now = tl.load(moto_i_ptr + i, mask=write_drive, other=0)
    moto_torque_now = tl.load(n_pack + 27 * stride_env + i, mask=write_drive, other=0.0)

    grip_front = zero
    grip_rear = zero
    lean = zero

    fg_factor = _const_vec(consts_ptr, C_FRONT_GRIP, BLOCK)
    rg_factor = _const_vec(consts_ptr, C_REAR_GRIP, BLOCK)
    ds_factor = _const_vec(consts_ptr, C_DRIFT_SLIP_FACTOR, BLOCK)

    tire_env_now = tl.where(in_trigger, 0.0, tire_env_now)
    tire_env_rate_now = tl.where(in_trigger, 0.0, tire_env_rate_now)
    grip_front = tl.where(in_trigger, 0.0, grip_front)
    # CN client product order (see client/src/driving/steering-tires.ts, commit a691a527).
    trig_rear = mul(mul(mul(mg, -1.0), fg_factor),
                    mul(_const_vec(consts_ptr, C_DRIFT_TRIG_FACTOR, BLOCK),
                        mul(steer, max_steer)))
    trig_rear = tl.where(motorcycle_, mul(trig_rear, 1.0800000429153442), trig_rear)
    grip_rear = tl.where(in_trigger, trig_rear, grip_rear)

    timer_active = trigger_timer_now > 0.0
    dec_timer = sub(trigger_timer_now, dt)
    expired_tr = timer_active & (~(dec_timer > 0.0))
    trigger_timer_now = tl.where(in_trigger & timer_active, dec_timer, trigger_timer_now)
    trigger_timer_now = tl.where(in_trigger & expired_tr, 0.0, trigger_timer_now)
    trigger_s = tl.where(in_trigger & expired_tr, False, trigger_s)
    start_window = in_trigger & expired_tr & (~gauge_window_now)
    gauge_window_now = tl.where(start_window, True, gauge_window_now)
    gauge_elapsed_now = tl.where(start_window, 0.0, gauge_elapsed_now)
    pending_now = tl.where(start_window, 0.0, pending_now)
    start_trigger = in_trigger & (~timer_active)
    trig_time_c = _const_vec(consts_ptr, C_DRIFT_TRIG_TIME, BLOCK)
    trigger_timer_now = tl.where(start_trigger, trig_time_c, trigger_timer_now)
    drift_decay_s = tl.where(start_trigger, mul(trig_time_c, 2.0), drift_decay_s)
    trigger_raw_now = tl.where(start_trigger, raw, trigger_raw_now)
    tire_transient_now = tt_init
    mt = (in_trigger & timer_active
          & (tl.abs(tire_transient_now) < 0.6599999666213989) & motorcycle_)
    tire_transient_now = tl.where(
        mt, add(tire_transient_now, mul(0.0020000000949949026, trigger_raw_now)),
        tire_transient_now)

    decay_group = ground_high & (~in_trigger) & (
        active_s | (drift_decay_s > 0.0) | one_s | (road_transient_now > 0.0))
    now_i_v = tl.load(now_i_ptr + i, mask=write_drive, other=0)
    moto_ts_now = tl.where(decay_group, now_i_v, moto_ts_now)

    dirt = road_now == 1.0
    dirt_active = decay_group & dirt & active_s
    sf_d = div(gs, 120.0)
    blend_d = tl.minimum(mul(sf_d, sf_d), 1.0)
    te = add(mul(mul(sub(1.0, tire_env_now), 1e-6), blend_d), tire_env_now)
    ter = add(mul(mul(sub(1.0, tire_env_rate_now), 5e-3), 1.0), tire_env_rate_now)
    tire_env_now = tl.where(dirt_active, te, tire_env_now)
    tire_env_rate_now = tl.where(dirt_active, ter, tire_env_rate_now)
    scale_d = sub(1.0, tire_env_rate_now)
    frx_s = tl.where(dirt_active, mul(frx, scale_d), frx)
    fry_s = tl.where(dirt_active, mul(fry, scale_d), fry)
    frz_s = tl.where(dirt_active, mul(frz, scale_d), frz)
    tire_env_now = tl.where(dirt_active & (tire_env_now > 1.0), 1.0, tire_env_now)

    angle_dirt = mul(mul(steer, max_steer), 1.0)
    front_factor = add(fg_factor, 0.0)
    rear_factor = sub(add(rg_factor, 0.0), tire_env_rate_now)
    dfront = mul(mul(mg, front_factor),
                 sub(sub(mul(angle_dirt, direction), lateral_ratio), front_yaw))
    drear = mul(mul(mg, rear_factor), add(mul(lateral_ratio, -1.0), rear_yaw))
    dfront = mul(mul(ds_factor, tire_env_now), dfront)
    drear = mul(mul(ds_factor, tire_env_now), drear)
    grip_front = tl.where(dirt_active, dfront, grip_front)
    grip_rear = tl.where(dirt_active, drear, grip_rear)

    dirt_idle = decay_group & dirt & (~active_s)
    te2 = add(mul(sub(1.0, tire_env_now), 1e-3), tire_env_now)
    tire_env_now = tl.where(dirt_idle, te2, tire_env_now)
    tire_env_rate_now = tl.where(dirt_idle, 0.0, tire_env_rate_now)
    angle_dirt2 = mul(angle, 1.0)
    dfront2 = mul(mul(mg, add(fg_factor, 0.0)),
                  sub(sub(mul(angle_dirt2, direction), lateral_ratio), front_yaw))
    drear2 = mul(mul(mg, add(rg_factor, 0.0)),
                 add(mul(lateral_ratio, -1.0), rear_yaw))
    dfront2 = mul(mul(ds_factor, 1.0), dfront2)
    drear2 = mul(mul(ds_factor, 1.0), drear2)
    grip_front = tl.where(dirt_idle, dfront2, grip_front)
    grip_rear = tl.where(dirt_idle, drear2, grip_rear)
    road_transient_now = tl.where(
        dirt_active | dirt_idle, tl.maximum(sub(road_transient_now, dt), 0.0),
        road_transient_now)

    active_other = decay_group & (~dirt) & active_s
    v1_r = tl.where(road_now == 0.0, 0.0, -2.0)
    v2_r = tl.where(road_now == 0.0, 0.0, -2.0)
    afront = mul(mul(mg, add(fg_factor, v1_r)),
                 sub(sub(mul(mul(steer, max_steer), direction), lateral_ratio), front_yaw))
    arear = mul(mul(mg, add(rg_factor, v2_r)),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    afront = mul(mul(ds_factor, 1.0), afront)
    arear = mul(mul(ds_factor, 1.0), arear)
    grip_front = tl.where(active_other, afront, grip_front)
    grip_rear = tl.where(active_other, arear, grip_rear)

    plain_drift = decay_group & (~dirt) & (~active_s)
    pfront = mul(mul(mg, fg_factor),
                 sub(sub(mul(angle, direction), lateral_ratio), front_yaw))
    prear = mul(mul(mg, rg_factor),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    pfront = mul(ds_factor, pfront)
    prear = mul(ds_factor, prear)
    grip_front = tl.where(plain_drift, pfront, grip_front)
    grip_rear = tl.where(plain_drift, prear, grip_rear)

    mt_decay = (decay_group & motorcycle_
                & (tl.abs(tire_transient_now) < 0.6599999666213989))
    tire_transient_now = tl.where(
        mt_decay, add(tire_transient_now, mul(0.0020000000949949026, trigger_raw_now)),
        tire_transient_now)

    lean = tl.where(decay_group,
                    mul(mul(add(grip_front, grip_rear), -1.0),
                        _const_vec(consts_ptr, C_DRIFT_LEAN_FACTOR, BLOCK)), lean)
    lean = tl.where(decay_group & (~(speed_body > 10.0)), mul(lean, 0.5), lean)
    lean = tl.where(decay_group & motorcycle_, mul(lean, -0.3499999940395355), lean)
    moto_torque_now = tl.where(decay_group & motorcycle_, tl.abs(lean), moto_torque_now)
    drift_decay_s = tl.where(decay_group, tl.maximum(sub(drift_decay_s, dt), 0.0), drift_decay_s)

    ordinary = ground_high & (~in_trigger) & (~decay_group)
    tt = tt_init
    tt = tl.where(ordinary & (tt > 0.0), tl.maximum(sub(tt, 0.002), 0.0), tt)
    tt = tl.where(ordinary & (tt < 0.0), tl.minimum(add(tt, 0.002), 0.0), tt)
    tire_transient_now = tl.where(ordinary, tt, tire_transient_now)

    ord_dirt = ordinary & (road_now == 1.0)
    ord_slip = ordinary & (road_now == 2.0)
    road_speed = tl.where(road_now == 1.0, 340.0, 180.0)
    ofrac = div(gs, road_speed)
    oblend = tl.minimum(add(mul(mul(2.0, ofrac), ofrac), 0.5), 1.0)
    surface_angle = tl.where(road_now == 2.0, mul(mul(steer, max_steer), oblend),
                             mul(add(1.0, oblend), angle))
    road_mult = tl.where(road_now == 2.0, 0.5, 1.0)
    rfront = mul(mul(mg, fg_factor),
                 sub(sub(mul(surface_angle, direction), lateral_ratio), front_yaw))
    rrear = mul(mul(mg, rg_factor),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    rfront = mul(mul(ds_factor, road_mult), rfront)
    rrear = mul(mul(ds_factor, road_mult), rrear)
    grip_front = tl.where(ord_dirt | ord_slip, rfront, grip_front)
    grip_rear = tl.where(ord_dirt | ord_slip, rrear, grip_rear)

    ofront = mul(mul(mg, fg_factor),
                 sub(sub(mul(angle, direction), lateral_ratio), front_yaw))
    orear = mul(mul(mg, rg_factor),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    grip_front = tl.where(ordinary & (road_now == 0.0), ofront, grip_front)
    grip_rear = tl.where(ordinary & (road_now == 0.0), orear, grip_rear)
    lean = tl.where(ordinary,
                    mul(mul(add(grip_front, grip_rear), -1.0),
                        _const_vec(consts_ptr, C_STEER_LEAN_FACTOR, BLOCK)), lean)
    elapsed_m = (now_i_v - moto_ts_now) & 4294967295
    lean = tl.where(ordinary & motorcycle_,
                    tl.where(elapsed_m > 700, mul(lean, -4.0), 0.0), lean)
    moto_torque_now = tl.where(ordinary & motorcycle_, 0.0, moto_torque_now)

    low_s = ~ground_high
    tt = tt_init
    tt = tl.where(low_s & (tt > 0.0), tl.maximum(sub(tt, 0.004), 0.0), tt)
    tt = tl.where(low_s & (tt < 0.0), tl.minimum(add(tt, 0.004), 0.0), tt)
    tire_transient_now = tl.where(low_s, tt, tire_transient_now)
    active_s = tl.where(low_s, False, active_s)
    trigger_timer_now = tl.where(low_s, 0.0, trigger_timer_now)
    drift_decay_s = tl.where(low_s, 0.0, drift_decay_s)
    trigger_s = tl.where(low_s, False, trigger_s)
    drift_tail_s = tl.where(low_s, False, drift_tail_s)
    moto_torque_now = tl.where(low_s & motorcycle_, 0.0, moto_torque_now)
    front_yaw_low = div(mul(ay, 0.5), 5.0)
    rear_yaw_low = front_yaw_low
    lr_low = div(speed_right, 5.0)
    near_stop = tl.where(gs < 0.5, 0.0, mul(angle, direction))
    lfront = mul(mul(mg, fg_factor), sub(sub(near_stop, lr_low), front_yaw_low))
    lrear = mul(mul(mg, rg_factor), add(mul(lr_low, -1.0), rear_yaw_low))
    grip_front = tl.where(low_s, lfront, grip_front)
    grip_rear = tl.where(low_s, lrear, grip_rear)

    commit_g = gauge_window_now & (low_s | ordinary)
    if TEAM_BOOSTER:
        tg_chg_now = tl.load(n_pack + 6 * stride_env + i, mask=write_drive, other=0.0)
        tg_chg_now = tl.where(commit_g & (pending_now > 0.0), pending_now, tg_chg_now)
        tl.store(n_pack + 6 * stride_env + i, tg_chg_now, mask=write_drive)
    charge_g = add(committed_now, pending_now)
    drift_max_g = _const_vec(consts_ptr, C_DRIFT_MAX_GAUGE, BLOCK)
    new_committed = tl.where(charge_g < drift_max_g, charge_g, drift_max_g)
    committed_now = tl.where(commit_g, new_committed, committed_now)
    gauge_window_now = tl.where(commit_g, False, gauge_window_now)
    gauge_elapsed_now = tl.where(commit_g, 0.0, gauge_elapsed_now)
    last_pending_now = tl.where(commit_g, pending_now, last_pending_now)
    pending_now = tl.where(commit_g, 0.0, pending_now)

    total_g = add(grip_front, grip_rear)
    yaw_s = sub(mul(0.5, grip_front), mul(0.5, grip_rear))
    corner_d = tl.where(ordinary, mul(mul(tl.abs(total_g), -1.0),
                                      _const_vec(consts_ptr, C_CORNER_DRAW_FACTOR, BLOCK)), 0.0)
    frx_s = add(frx_s, add(add(mul(rx, total_g), mul(mul(fwx, -1.0), corner_d)), mul(0.0, 0.0)))
    fry_s = add(fry_s, add(add(mul(ry, total_g), mul(mul(fwy, -1.0), corner_d)), mul(0.0, 0.0)))
    frz_s = add(frz_s, add(add(mul(rz, total_g), mul(mul(fwz, -1.0), corner_d)), mul(0.0, 0.0)))
    tqy_s = add(tqy, yaw_s)
    tqz_s = sub(tqz, lean)

    tail_set = drift_tail_s & drifting_at_entry & (~active_s) & (~one_s) & (b50_s == 0.0)
    drift_tail_s = tl.where(tail_set, speed_forward > 0.0, drift_tail_s)
    b50_s = tl.where(tail_set, 0.5, b50_s)

    # Gate steering outputs by write_drive so inactive lanes keep timer/post_pre values bit-identically
    frx = tl.where(write_drive, frx_s, frx)
    fry = tl.where(write_drive, fry_s, fry)
    frz = tl.where(write_drive, frz_s, frz)
    tqy = tl.where(write_drive, tqy_s, tqy)
    tqz = tl.where(write_drive, tqz_s, tqz)
    steer_env = tl.where(write_drive, env_s, steer_env)
    one_drift = tl.where(write_drive, one_s, one_drift)
    active_drift = tl.where(write_drive, active_s, active_drift)
    trigger_phase = tl.where(write_drive, trigger_s, trigger_phase)
    drift_tail = tl.where(write_drive, drift_tail_s, drift_tail)
    b44 = tl.where(write_drive, b44_s, b44)
    b50 = tl.where(write_drive, b50_s, b50)
    ps = tl.where(write_drive, ps_s, ps)
    state_rem = tl.where(write_drive, state_rem_s, state_rem)
    gauge_window = tl.where(write_drive, gauge_window_now, gauge_window_init)
    committed = tl.where(write_drive, committed_now, committed_init)

    # Store steering-only fields masked by write_drive
    tl.store(n_pack + 24 * stride_env + i, angle, mask=write_drive)
    tl.store(n_pack + 25 * stride_env + i, tire_transient_now, mask=write_drive)
    tl.store(n_pack + 0 * stride_env + i, trigger_timer_now, mask=write_drive)
    tl.store(f_pack + 4 * stride_env + i, tl.where(gauge_window_now, 1.0, 0.0), mask=write_drive)
    tl.store(n_pack + 1 * stride_env + i, gauge_elapsed_now, mask=write_drive)
    tl.store(n_pack + 2 * stride_env + i, pending_now, mask=write_drive)
    tl.store(n_pack + 21 * stride_env + i, last_pending_now, mask=write_drive)
    tl.store(n_pack + 30 * stride_env + i, drift_decay_s, mask=write_drive)
    tl.store(n_pack + 28 * stride_env + i, trigger_raw_now, mask=write_drive)
    tl.store(n_pack + 31 * stride_env + i, tire_env_now, mask=write_drive)
    tl.store(n_pack + 32 * stride_env + i, tire_env_rate_now, mask=write_drive)
    tl.store(n_pack + 29 * stride_env + i, road_transient_now, mask=write_drive)
    tl.store(moto_i_ptr + i, moto_ts_now, mask=write_drive)
    tl.store(n_pack + 27 * stride_env + i, moto_torque_now, mask=write_drive)
    tl.store(n_pack + 26 * stride_env + i, moto_ts_now.to(tl.float32), mask=write_drive)

    # Store post_pre+steering merged fields masked by m
    tl.store(n_pack + 23 * stride_env + i, steer_env, mask=m)
    tl.store(f_pack + 0 * stride_env + i, tl.where(active_drift, 1.0, 0.0), mask=m)
    tl.store(f_pack + 1 * stride_env + i, tl.where(trigger_phase, 1.0, 0.0), mask=m)
    tl.store(f_pack + 2 * stride_env + i, tl.where(one_drift, 1.0, 0.0), mask=m)
    tl.store(f_pack + 9 * stride_env + i, tl.where(drift_tail, 1.0, 0.0), mask=m)
    tl.store(n_pack + 33 * stride_env + i, b44, mask=m)
    tl.store(n_pack + 34 * stride_env + i, b50, mask=m)

    # =========================================================================
    # 7. live_pre_gauge_kernel
    # =========================================================================
    active_m = m & active_c
    cooldown_rc = tl.load(n_pack + 62 * stride_env + i, mask=m, other=0.0)

    if HAS_CONSUMERS:
        kind = tl.load(rc_kind_ptr + rc_out, mask=active_m & (rc_out > 0), other=0)
        has_pre = active_m & ((kind == 1) | (kind == 2) | (kind == 3))
        if tl.max(has_pre.to(tl.int32), axis=0) > 0:
            p0 = tl.load(rc_params_ptr + rc_out * 4 + 0, mask=has_pre, other=0.0)
            p1 = tl.load(rc_params_ptr + rc_out * 4 + 1, mask=has_pre, other=0.0)
            p2 = tl.load(rc_params_ptr + rc_out * 4 + 2, mask=has_pre, other=0.0)
            p3 = tl.load(rc_params_ptr + rc_out * 4 + 3, mask=has_pre, other=0.0)

            px_c = px64.to(tl.float32)
            py_c = py64.to(tl.float32)
            pz_c = pz64.to(tl.float32)
            vx_c = vx64.to(tl.float32)
            vy_c = vy64.to(tl.float32)
            vz_c = vz64.to(tl.float32)

            is_bh = active_m & (kind == 1)
            ox_bh = sub(p1, px_c)
            oy_bh = sub(p2, py_c)
            oz_bh = sub(p3, pz_c)
            dist_bh = sqrt(add(add(mul(ox_bh, ox_bh), mul(oz_bh, oz_bh)), mul(oy_bh, oy_bh)))
            ux_bh = tl.where(dist_bh != 0.0, div(ox_bh, dist_bh), ox_bh)
            uz_bh = tl.where(dist_bh != 0.0, div(oz_bh, dist_bh), oz_bh)
            vx_c = tl.where(is_bh, add(vx_c, mul(div(ux_bh, dist_bh), p0)), vx_c)
            vz_c = tl.where(is_bh, add(vz_c, mul(div(uz_bh, dist_bh), p0)), vz_c)

            is_mz = active_m & (kind == 2)
            vx_c = tl.where(is_mz, mul(sub(p1, px_c), p0), vx_c)
            vy_c = tl.where(is_mz, 0.0, vy_c)
            vz_c = tl.where(is_mz, mul(sub(p3, pz_c), p0), vz_c)
            can_ra_mz = is_mz & (~((ps >= 13.0) & (ps <= 16.0)))
            ps = tl.where(can_ra_mz, 16.0, ps)
            state_rem = tl.where(can_ra_mz, 3000.0, state_rem)

            vel_mod = is_bh | is_mz
            vx64 = tl.where(vel_mod, vx_c.to(tl.float64), vx64)
            vy64 = tl.where(vel_mod, vy_c.to(tl.float64), vy64)
            vz64 = tl.where(vel_mod, vz_c.to(tl.float64), vz64)

            is_bs = active_m & (kind == 3)
            if tl.max(is_bs.to(tl.int32), axis=0) > 0:
                spd_bs = sqrt(add(add(_sq_f64_f32(vx64), _sq_f64_f32(vz64)), _sq_f64_f32(vy64)))
                cdx = tl.where(spd_bs > 0.0, _div_f64_f32(vx64, spd_bs), 0.0)
                cdy = tl.where(spd_bs > 0.0, _div_f64_f32(vy64, spd_bs), 0.0)
                cdz = tl.where(spd_bs > 0.0, _div_f64_f32(vz64, spd_bs), 0.0)
                ret = 0.699999988079071
                frx = tl.where(is_bs, sub(mul(aux_x, p0), mul(mul(cdx, p0), ret)), frx)
                fry = tl.where(is_bs, sub(mul(aux_y, p0), mul(mul(cdy, p0), ret)), fry)
                frz = tl.where(is_bs, sub(mul(aux_z, p0), mul(mul(cdz, p0), ret)), frz)
                can_ra_bs = is_bs & (~((ps >= 13.0) & (ps <= 16.0)))
                ps = tl.where(can_ra_bs, 13.0, ps)
                state_rem = tl.where(can_ra_bs, 1000.0, state_rem)

        cooldown_rc = tl.where(active_m, tl.where(dt <= cooldown_rc, sub(cooldown_rc, dt), 0.0), cooldown_rc)
        ready_jmp = active_m & (cooldown_rc == 0.0) & ((kind == 4) | (kind == 5))
        if tl.max(ready_jmp.to(tl.int32), axis=0) > 0:
            jp0 = tl.load(rc_params_ptr + rc_out * 4 + 0, mask=ready_jmp, other=0.0)
            jp1 = tl.load(rc_params_ptr + rc_out * 4 + 1, mask=ready_jmp, other=0.0)
            jp2 = tl.load(rc_params_ptr + rc_out * 4 + 2, mask=ready_jmp, other=0.0)
            jvx = vx64.to(tl.float32)
            jvy = vy64.to(tl.float32)
            jvz = vz64.to(tl.float32)
            is_jm = ready_jmp & (kind == 4)
            is_dj = ready_jmp & (kind == 5)
            jm_dx = add(0.0, mul(aux_x, jp1))
            jm_dy = add(jp0, mul(aux_y, jp1))
            jm_dz = add(0.0, mul(aux_z, jp1))
            jvx = tl.where(is_jm, add(jvx, jm_dx), tl.where(is_dj, jp0, jvx))
            jvy = tl.where(is_jm, add(jvy, jm_dy), tl.where(is_dj, jp1, jvy))
            jvz = tl.where(is_jm, add(jvz, jm_dz), tl.where(is_dj, jp2, jvz))
            vx64 = tl.where(ready_jmp, jvx.to(tl.float64), vx64)
            vy64 = tl.where(ready_jmp, jvy.to(tl.float64), vy64)
            vz64 = tl.where(ready_jmp, jvz.to(tl.float64), vz64)
            cooldown_rc = tl.where(ready_jmp, 0.30000001192092896, cooldown_rc)
            can_ra_j = ready_jmp & (~((ps >= 13.0) & (ps <= 16.0)))
            ps = tl.where(can_ra_j, tl.where(is_jm, 14.0, 15.0), ps)
            state_rem = tl.where(can_ra_j, 1000.0, state_rem)
    else:
        cooldown_rc = tl.where(active_m, tl.where(dt <= cooldown_rc, sub(cooldown_rc, dt), 0.0), cooldown_rc)

    bcharge = surface_out == 5
    maximum_g = tl.maximum(drift_max_g, 1.0)
    committed = tl.where(active_m & bcharge,
                         tl.minimum(maximum_g, add(committed, 1.600000023841858)), committed)

    tach = (_const_vec(consts_ptr, C_CHARGE_BOOST_SPEED, BLOCK) != 0.0) & (maximum_g != 1.0) \
        & contact_working \
        & (ps == 0.0) \
        & (~gauge_window) \
        & (cached_kmh >= _const_vec(consts_ptr, C_AUTO_CHARGE_LOW, BLOCK))

    tl.store(n_pack + 62 * stride_env + i, cooldown_rc, mask=m)
    tl.store(f_pack + 7 * stride_env + i, tl.where(tach, 1.0, 0.0), mask=m)
    tl.store(n_pack + 3 * stride_env + i, committed, mask=m)
    tl.store(n_pack + 35 * stride_env + i, ps, mask=m)
    tl.store(n_pack + 36 * stride_env + i, state_rem, mask=m)
    # Persist force & torque prior to drag_integrate (matching unfused memory state bit-for-bit)
    tl.store(force + i * 3 + 0, frx, mask=m)
    tl.store(force + i * 3 + 1, fry, mask=m)
    tl.store(force + i * 3 + 2, frz, mask=m)
    tl.store(torque + i * 3 + 0, tqx, mask=m)
    tl.store(torque + i * 3 + 1, tqy, mask=m)
    tl.store(torque + i * 3 + 2, tqz, mask=m)

    # =========================================================================
    # 8. live_drag_integrate_kernel
    # =========================================================================
    airf = _const_vec(consts_ptr, C_AIR, BLOCK)
    lin_x = sub(0.0, _mul_f64_f32(vx64, airf))
    lin_y = sub(0.0, _mul_f64_f32(vy64, airf))
    lin_z = sub(0.0, _mul_f64_f32(vz64, airf))
    ang_x = sub(0.0, mul(ax, airf))
    ang_y = sub(0.0, mul(ay, airf))
    ang_z = sub(0.0, mul(az, airf))

    speed_d = sqrt(add(add(_sq_f64_f32(vx64), _sq_f64_f32(vz64)), _sq_f64_f32(vy64)))
    ld_v = tl.load(n_pack + 41 * stride_env + i, mask=m, other=0.0)
    ds_v = tl.load(n_pack + 43 * stride_env + i, mask=m, other=1.0)
    cd_v = tl.load(n_pack + 86 * stride_env + i, mask=m, other=1.0)
    apply_d = grounded | full
    sx_d = mul(mul(mul(mul(_mul_f64_f32(vx64, speed_d), ld_v), ds_v), cd_v), road_factor_out)
    sy_d = mul(mul(mul(mul(_mul_f64_f32(vy64, speed_d), ld_v), ds_v), cd_v), road_factor_out)
    sz_d = mul(mul(mul(mul(_mul_f64_f32(vz64, speed_d), ld_v), ds_v), cd_v), road_factor_out)
    lin_x = tl.where(apply_d, sub(lin_x, sx_d), lin_x)
    lin_y = tl.where(apply_d, sub(lin_y, sy_d), lin_y)
    lin_z = tl.where(apply_d, sub(lin_z, sz_d), lin_z)

    frx = add(frx, lin_x)
    fry = add(fry, lin_y)
    frz = add(frz, lin_z)
    tqx = add(tqx, ang_x)
    tqy = add(tqy, ang_y)
    tqz = add(tqz, ang_z)

    frx = add(frx, tl.load(extra + i * 3 + 0, mask=m, other=0.0))
    fry = add(fry, tl.load(extra + i * 3 + 1, mask=m, other=0.0))
    frz = add(frz, tl.load(extra + i * 3 + 2, mask=m, other=0.0))
    inf = float("inf")
    finite = ((frx == frx) & (tl.abs(frx) < inf) & (fry == fry) & (tl.abs(fry) < inf)
              & (frz == frz) & (tl.abs(frz) < inf))
    vx64 = tl.where(finite, vx64, 0.0)
    vy64 = tl.where(finite, vy64, 0.0)
    vz64 = tl.where(finite, vz64, 0.0)

    vx_out = _add_f64_f32(vx64, mul(div(frx, mass_v), dt))
    vy_out = _add_f64_f32(vy64, mul(div(fry, mass_v), dt))
    vz_out = _add_f64_f32(vz64, mul(div(frz, mass_v), dt))
    inverse = div(12.0, mass_v)
    ix = mul(inverse, ax)
    iy = mul(inverse, ay)
    iz = mul(inverse, az)
    gx_i = sub(mul(ay, iz), mul(az, iy))
    gy_i = sub(mul(az, ix), mul(ax, iz))
    gz_i = sub(mul(ax, iy), mul(ay, ix))
    cx_i = mul(inverse, sub(tqx, gx_i))
    cy_i = mul(inverse, sub(tqy, gy_i))
    cz_i = mul(inverse, sub(tqz, gz_i))
    ax_out = add(ax, mul(cx_i, dt))
    ay_out = add(ay, mul(cy_i, dt))
    az_out = add(az, mul(cz_i, dt))

    tl.store(vel + i * 3 + 0, vx_out, mask=m)
    tl.store(vel + i * 3 + 1, vy_out, mask=m)
    tl.store(vel + i * 3 + 2, vz_out, mask=m)
    tl.store(vel_lo + i * 3 + 0, 0.0, mask=m)
    tl.store(vel_lo + i * 3 + 1, 0.0, mask=m)
    tl.store(vel_lo + i * 3 + 2, 0.0, mask=m)
    tl.store(ang + i * 3 + 0, ax_out, mask=m)
    tl.store(ang + i * 3 + 1, ay_out, mask=m)
    tl.store(ang + i * 3 + 2, az_out, mask=m)


@triton.jit
def fused_substep_stage2_kernel(
    # Body & wheel state tensors
    pos, pos_lo, vel, ang, right, forward, up, sv_ptr, avg_n_ptr,
    grounded_ptr, hit_ptr, surface_ptr,
    # Packed runtime arrays
    n_pack, f_pack, stride_env,
    # Substep inputs & mode flags
    seconds_ptr, fwd_in_ptr, raw_steer_ptr, inverted_ptr,
    visual_mode_ptr, mode0_ptr, item_mode_ptr,
    # Packed kart tuning constants (45 float32)
    consts_ptr,
    # Collision query payloads
    obb_valid, obb_normal, rec_valid, rec_hit,
    # Optional RL drift-time buffers (used when WITH_DRIFT_TIME=True)
    act_active_ptr, drift_time_ptr, drift_dir_ptr,
    # Dimensions & compile-time flags
    n,
    K: tl.constexpr,
    GRIP_MODE: tl.constexpr,
    WITH_DRIFT_TIME: tl.constexpr,
    BLOCK: tl.constexpr,
    env_active_ptr=None,
    HAS_ACTIVE: tl.constexpr = False,
):
    """Fused Stage 2: post_gauge -> collision -> orientation -> shock -> optional substep_drift_time."""
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    if HAS_ACTIVE:
        m = m & (tl.load(env_active_ptr + i, mask=m, other=0) != 0)
        if tl.max(m.to(tl.int32), axis=0) == 0:
            return
    zero = tl.zeros((BLOCK,), tl.float32)

    dt = tl.load(seconds_ptr + i, mask=m, other=0.002)
    full = tl.load(mode0_ptr + i, mask=m, other=0) != 0
    item = tl.load(item_mode_ptr + i, mask=m, other=0) != 0
    grounded_m = tl.load(grounded_ptr + i, mask=m, other=0.0) != 0.0
    charger_on = tl.load(f_pack + 16 * stride_env + i, mask=m, other=0.0) != 0.0
    charger_active_m = tl.load(f_pack + 17 * stride_env + i, mask=m, other=0.0) != 0.0
    charged = charger_on & charger_active_m
    state = tl.load(n_pack + 35 * stride_env + i, mask=m, other=0.0)
    kmh_v = tl.load(n_pack + 57 * stride_env + i, mask=m, other=0.0)
    now_f = tl.load(n_pack + 19 * stride_env + i, mask=m, other=0.0)
    refill_a = tl.load(n_pack + 13 * stride_env + i, mask=m, other=0.0)

    # =========================================================================
    # 9. live_post_gauge_kernel
    # =========================================================================
    inst_cap = _const_vec(consts_ptr, C_INST_LENGTH, BLOCK)
    instant_v = tl.load(n_pack + 7 * stride_env + i, mask=m, other=0.0)
    inst_act = tl.load(f_pack + 6 * stride_env + i, mask=m, other=0.0) != 0.0
    drain = tl.maximum(0.0, sub(instant_v, mul(1000.0, dt)))
    rate_i = tl.where(state == 0.0, _const_vec(consts_ptr, C_INST_GRIP, BLOCK),
                      _const_vec(consts_ptr, C_INST_BOOST, BLOCK))
    rate_i = tl.where((state != 0.0) & charged, add(rate_i, _const_vec(consts_ptr, C_INST_BOOST_ADDED, BLOCK)), rate_i)
    charge_i = mul(mul(rate_i, dt), inst_cap)
    gain_i = tl.minimum(inst_cap, add(instant_v, charge_i))
    cap_on = inst_cap > 0.0
    can_charge = cap_on & (~inst_act) & (kmh_v >= _const_vec(consts_ptr, C_AUTO_CHARGE_LOW, BLOCK))
    instant_v = tl.where(cap_on, tl.where(inst_act, drain, tl.where(can_charge, gain_i, instant_v)), instant_v)
    inst_act = tl.where(cap_on, tl.where(inst_act, drain > 0.0, inst_act), inst_act)

    window = tl.load(f_pack + 4 * stride_env + i, mask=m, other=0.0) != 0.0
    local_fwd = tl.load(n_pack + 52 * stride_env + i, mask=m, other=0.0)
    local_right = tl.load(n_pack + 53 * stride_env + i, mask=m, other=0.0)
    eligible = (not GRIP_MODE) & (~item) & (grounded_m | full) & window & (local_fwd >= 0.0)
    maximum = _const_vec(consts_ptr, C_DRIFT_MAX_GAUGE, BLOCK)
    base_g = mul(mul(local_right, local_right), dt)
    base_g = tl.where(full, mul(base_g, 2.0), base_g)
    elapsed = add(tl.load(n_pack + 1 * stride_env + i, mask=m, other=0.0), tl.where(eligible, dt, 0.0))
    weighted = tl.where(elapsed < 0.20000000298023224, mul(3.0, base_g),
               tl.where(elapsed < 0.5, mul(1.5, base_g),
                        div(base_g, mul(2.0, elapsed))))
    weighted = tl.where(charged, mul(weighted, _const_vec(consts_ptr, C_DRIFT_GAUGE_FACTOR, BLOCK)), weighted)
    limited = eligible & (maximum == 1.0)
    pending = tl.load(n_pack + 2 * stride_env + i, mask=m, other=0.0)
    pending = tl.where(limited, 1.0, tl.where(eligible & (~limited), add(pending, weighted), pending))

    tach_on = tl.load(f_pack + 7 * stride_env + i, mask=m, other=0.0) != 0.0
    speed_eligible = tach_on & (~item)
    elapsed = tl.where(speed_eligible, add(elapsed, dt), elapsed)
    rate_b = _const_vec(consts_ptr, C_CHARGE_BOOST_SPEED, BLOCK)
    rate_b = tl.where(charged, add(rate_b, _const_vec(consts_ptr, C_CHARGE_BOOST_ADDED, BLOCK)), rate_b)
    gain_b = mul(dt, rate_b)
    gain_b = tl.where(full, mul(gain_b, 2.0), gain_b)
    committed_v = tl.load(n_pack + 3 * stride_env + i, mask=m, other=0.0)
    updated_c = add(committed_v, tl.where(speed_eligible, gain_b, 0.0))
    cap_g = tl.maximum(maximum, 1.0)
    committed_v = tl.where(speed_eligible, tl.where(updated_c >= cap_g, cap_g, updated_c), committed_v)

    w_cd_u32 = _u32(_const_vec(consts_ptr, C_WALL_COOLDOWN, BLOCK))
    r_initial = tl.load(n_pack + 11 * stride_env + i, mask=m, other=0.0)
    r_remaining = tl.load(n_pack + 12 * stride_env + i, mask=m, other=0.0)
    r_on = (w_cd_u32 != 0) & (r_remaining > 0.0)
    now_u = _u32(now_f)
    anc_u = _u32(refill_a)
    r_expired = ~(now_u < ((anc_u + w_cd_u32) & 0xFFFFFFFF))
    r_initial = tl.where(r_on & r_expired, 0.0, r_initial)
    r_remaining = tl.where(r_on & r_expired, 0.0, r_remaining)
    r_late = ~(now_u < ((anc_u + 500) & 0xFFFFFFFF))
    amount_late = mul(r_remaining, cap_g)
    fraction = mul(mul(r_initial, dt), 2.0)
    amount_frac = mul(fraction, cap_g)
    amount_rest = mul(r_remaining, cap_g)
    amount = tl.where(r_late, amount_late, tl.where(fraction < r_remaining, amount_frac, amount_rest))
    late_m = r_on & (~r_expired) & r_late
    frac_m = r_on & (~r_expired) & (~r_late) & (fraction < r_remaining)
    rest_m = r_on & (~r_expired) & (~r_late) & (~(fraction < r_remaining))
    r_initial = tl.where(r_expired | late_m | rest_m, 0.0, r_initial)
    r_remaining = tl.where(frac_m, sub(r_remaining, fraction),
                           tl.where(r_expired | late_m | rest_m, 0.0, r_remaining))
    committed_v = tl.where(r_on & (~r_expired), tl.minimum(cap_g, add(committed_v, amount)), committed_v)

    tl.store(n_pack + 7 * stride_env + i, instant_v, mask=m)
    tl.store(f_pack + 6 * stride_env + i, tl.where(inst_act, 1.0, 0.0), mask=m)
    tl.store(n_pack + 3 * stride_env + i, committed_v, mask=m)
    tl.store(n_pack + 11 * stride_env + i, r_initial, mask=m)
    tl.store(n_pack + 12 * stride_env + i, r_remaining, mask=m)

    # =========================================================================
    # 10. live_collision_kernel
    # =========================================================================
    rx = tl.load(right + i * 3 + 0, mask=m, other=1.0)
    ry = tl.load(right + i * 3 + 1, mask=m, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=m, other=0.0)
    fx = tl.load(forward + i * 3 + 0, mask=m, other=0.0)
    fy = tl.load(forward + i * 3 + 1, mask=m, other=0.0)
    fz = tl.load(forward + i * 3 + 2, mask=m, other=1.0)
    bx = tl.load(up + i * 3 + 0, mask=m, other=0.0)
    by = tl.load(up + i * 3 + 1, mask=m, other=1.0)
    bz = tl.load(up + i * 3 + 2, mask=m, other=0.0)
    svx = tl.load(sv_ptr + i * 3 + 0, mask=m, other=0.0)
    svy = tl.load(sv_ptr + i * 3 + 1, mask=m, other=0.0)
    svz = tl.load(sv_ptr + i * 3 + 2, mask=m, other=0.0)
    vx = add(tl.load(vel + i * 3 + 0, mask=m, other=0.0), svx)
    vy = add(tl.load(vel + i * 3 + 1, mask=m, other=0.0), svy)
    vz = add(tl.load(vel + i * 3 + 2, mask=m, other=0.0), svz)
    ax = tl.load(ang + i * 3 + 0, mask=m, other=0.0)
    ay = tl.load(ang + i * 3 + 1, mask=m, other=0.0)
    az = tl.load(ang + i * 3 + 2, mask=m, other=0.0)

    mr_m = tl.load(f_pack + 18 * stride_env + i, mask=m, other=0.0) != 0.0
    hw_m = tl.load(f_pack + 19 * stride_env + i, mask=m, other=0.0) != 0.0
    contacts = tl.zeros((BLOCK,), tl.int32)
    for w in tl.static_range(4):
        contacts += tl.where(tl.load(hit_ptr + i * 4 + w, mask=m, other=0.0) != 0.0, 1, 0)
    in_forward = tl.load(fwd_in_ptr + i, mask=m, other=0.0)
    in_steer = tl.load(raw_steer_ptr + i, mask=m, other=0.0)
    inverted = tl.load(inverted_ptr + i, mask=m, other=0.0) != 0.0

    env_c = tl.load(n_pack + 23 * stride_env + i, mask=m, other=0.0)
    b6c = tl.load(n_pack + 79 * stride_env + i, mask=m, other=0.0)
    strength = tl.load(n_pack + 59 * stride_env + i, mask=m, other=0.0)
    audio = tl.load(n_pack + 60 * stride_env + i, mask=m, other=0.0)
    steer_gain = tl.load(n_pack + 61 * stride_env + i, mask=m, other=0.0)
    tail = tl.load(f_pack + 9 * stride_env + i, mask=m, other=0.0) != 0.0
    marker = tl.load(f_pack + 8 * stride_env + i, mask=m, other=0.0) != 0.0
    strong = tl.load(f_pack + 26 * stride_env + i, mask=m, other=0.0) != 0.0
    hit_motion = tl.load(f_pack + 25 * stride_env + i, mask=m, other=0.0) != 0.0
    locked = tl.load(f_pack + 12 * stride_env + i, mask=m, other=0.0) != 0.0
    active_drift = tl.load(f_pack + 0 * stride_env + i, mask=m, other=0.0) != 0.0
    one_shot = tl.load(f_pack + 10 * stride_env + i, mask=m, other=0.0) != 0.0
    reset_flag = _const_vec(consts_ptr, C_DRIFT_GAUGE_RESET, BLOCK) != 0.0
    preserve = _const_vec(consts_ptr, C_DRIFT_GAUGE_PRESERVE, BLOCK)

    crash_a = tl.load(n_pack + 16 * stride_env + i, mask=m, other=0.0)
    crash_n = tl.load(n_pack + 17 * stride_env + i, mask=m, other=0.0)
    resp_hit = tl.zeros((BLOCK,), tl.int1)
    low_hit = tl.zeros((BLOCK,), tl.int1)

    for k in tl.static_range(K):
        valid = m & (tl.load(obb_valid + i * K + k, mask=m, other=0) != 0)
        if tl.max(valid.to(tl.int32)) > 0:
            nx = tl.load(obb_normal + (i * K + k) * 3 + 0, mask=valid, other=0.0)
            ny = tl.load(obb_normal + (i * K + k) * 3 + 1, mask=valid, other=0.0)
            nz = tl.load(obb_normal + (i * K + k) * 3 + 2, mask=valid, other=0.0)
            incident = _dot3_xzy(nx, ny, nz, vx, vy, vz)
            active_k = valid & (incident < 0.0)
            inx = mul(nx, incident)
            iny = mul(ny, incident)
            inz = mul(nz, incident)
            lat_x = sub(vx, inx)
            lat_y = sub(vy, iny)
            lat_z = sub(vz, inz)
            resp_hit = resp_hit | active_k
            env_c = tl.where(active_k, 0.0, env_c)

            high = active_k & ((ny > 0.6499999761581421) | mr_m | hw_m)
            rebound = mul(0.699999988079071, tl.abs(_dot3_xzy(fx, fy, fz, nx, ny, nz)))
            scx = mul(inx, rebound)
            scy = mul(iny, rebound)
            scz = mul(inz, rebound)
            vx = tl.where(high, sub(lat_x, scx), vx)
            vy = tl.where(high, sub(lat_y, scy), vy)
            vz = tl.where(high, sub(lat_z, scz), vz)
            b6c = tl.where(high, _length3_xzy(inx, iny, inz), b6c)

            axis_x, axis_y, axis_z = _cross3(nx, ny, nz, bx, by, bz)
            ax = tl.where(high, sub(ax, mul(_dot3_xzy(axis_x, axis_y, axis_z, rx, ry, rz),
                                            0.10000000149011612)), ax)
            az = tl.where(high, sub(az, mul(_dot3_xzy(axis_x, axis_y, axis_z, fx, fy, fz),
                                            0.10000000149011612)), az)

            low = active_k & (~high)
            low_hit = low_hit | low

            anchor_c = _u32(crash_a)
            recent = (crash_a != 4294967295.0) & (((now_u - anchor_c) & 0xFFFFFFFF) <= 2000)
            bump = low & (~locked) & (~recent)
            crash_n = tl.where(bump, ((crash_n.to(tl.int64) + 1) & 0xFFFFFFFF).to(tl.float32), crash_n)
            crash_a = tl.where(bump, now_u.to(tl.float32), crash_a)

            cleared_c = low & reset_flag & (preserve == 0.0)
            tail = tl.where(cleared_c, tl.zeros((BLOCK,), tl.int1), tail)
            window = tl.where(cleared_c, tl.zeros((BLOCK,), tl.int1), window)
            elapsed = tl.where(cleared_c, zero, elapsed)
            marked = low & reset_flag & (preserve != 0.0)
            marker = tl.where(marked, pending > 0.0, marker)
            factor_c = tl.where(charged, 100.0, preserve)
            pending = tl.where(low & reset_flag, mul(pending, factor_c), pending)

            impact = _length3_xzy(inx, iny, inz)
            strong = strong | (low & (impact > 10.0))
            hit_motion = hit_motion | low
            strength = tl.where(low, tl.maximum(strength, impact), strength)
            audio = tl.where(low, tl.maximum(audio, impact), audio)

            slide_speed = _length3_xzy(lat_x, lat_y, lat_z)
            lateral_recoil = tl.minimum(mul(1.5, impact), mul(0.6000000238418579, slide_speed))
            slide_x = tl.where(slide_speed > 0.0, div(lat_x, slide_speed), 0.0)
            slide_y = tl.where(slide_speed > 0.0, div(lat_y, slide_speed), 0.0)
            slide_z = tl.where(slide_speed > 0.0, div(lat_z, slide_speed), 0.0)
            rec_x = sub(mul(inx, -1.5), mul(slide_x, lateral_recoil))
            rec_y = sub(mul(iny, -1.5), mul(slide_y, lateral_recoil))
            rec_z = sub(mul(inz, -1.5), mul(slide_z, lateral_recoil))
            rec_y = tl.where(low, 0.0, rec_y)

            speed_sq = _dot3_xzy(vx, vy, vz, vx, vy, vz)
            assist = low & (speed_sq < 100.0) & (~active_drift) & grounded_m \
                & (in_forward == 1.0) & ((in_steer == 1.0) | (in_steer == -1.0))
            back_x = mul(fx, -1.0)
            back_y = mul(fy, -1.0)
            back_z = mul(fz, -1.0)
            back_len = _length3_xzy(back_x, back_y, back_z)
            bdx = div(back_x, back_len)
            bdy = div(back_y, back_len)
            bdz = div(back_z, back_len)
            align = _dot3_xzy(nx, ny, nz, bdx, bdy, bdz)
            right_scaled_x = mul(rx, in_steer)
            right_scaled_y = mul(ry, in_steer)
            right_scaled_z = mul(rz, in_steer)
            same_side = _dot3_xzy(nx, ny, nz, right_scaled_x, right_scaled_y, right_scaled_z) >= 0.0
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
            yaw_c = mul(add(mul(6.0, turn), 2.0), steer_dir)
            ay = tl.where(assist, add(ay, yaw_c), ay)
            gain_c = add(mul(tl.maximum(align_final, 1.0), 0.30000001192092896), 0.10000000149011612)
            steer_gain = tl.where(assist, gain_c, steer_gain)
            vx = tl.where(low, add(vx, rec_x), vx)
            vy = tl.where(low, add(vy, rec_y), vy)
            vz = tl.where(low, add(vz, rec_z), vz)

            fc = _dot3_xzy(nx, ny, nz, fx, fy, fz)
            rc_d = _dot3_xzy(nx, ny, nz, rx, ry, rz)
            half_impact = tl.abs(mul(_dot3_xzy(nx, ny, nz, vx, vy, vz), 0.5))
            impulse_scale = tl.minimum(30.0, tl.maximum(1.0, half_impact))  # CN client cap (commit a691a527)
            yaw_a = mul(mul(fc, tl.where(rc_d <= 0.0, 1.0, -1.0)), impulse_scale)
            yaw_b = mul(mul(rc_d, tl.where(fc <= 0.0, -1.0, 1.0)), impulse_scale)
            wall_yaw = tl.where(tl.abs(mul(fc, 0.800000011920929)) <= tl.abs(rc_d), yaw_a, yaw_b)
            accept_w = _dot3_xzy(0.0, wall_yaw, 0.0, 0.0, ay, 0.0) <= 1.0
            ay = tl.where(low & accept_w, add(ay, wall_yaw), ay)

    need_rec = m & grounded_m & (contacts > 0) & (contacts < 4)
    for wheel in tl.static_range(4):
        cast_r = need_rec & (tl.load(rec_valid + i * 4 + wheel, mask=need_rec, other=0) != 0) \
            & (tl.load(rec_hit + i * 4 + wheel, mask=need_rec, other=0) != 0)
        contacts = contacts + tl.where(cast_r, 1, 0)
    restored = need_rec & (contacts == 4)
    vy = tl.where(restored, add(vy, 0.18000000715255737), vy)

    slip = m & one_shot & (tl.load(surface_ptr + i, mask=m, other=0) == 4) \
        & (tl.load(n_pack + 33 * stride_env + i, mask=m, other=0.0) > 0.0)
    anx = tl.load(avg_n_ptr + i * 3 + 0, mask=m, other=0.0)
    any_ = tl.load(avg_n_ptr + i * 3 + 1, mask=m, other=0.0)
    anz = tl.load(avg_n_ptr + i * 3 + 2, mask=m, other=0.0)
    r2x, r2y, r2z = rx, mul(rz, -1.0), ry
    n2x, n2y, n2z = anx, mul(anz, -1.0), any_
    tx_s = sub(mul(r2y, n2z), mul(r2z, n2y))
    ty_s = sub(mul(r2x, n2y), mul(r2y, n2x))
    tz_s = mul(sub(mul(r2z, n2x), mul(r2x, n2z)), -1.0)
    mag_s = _length3_xzy(vx, vy, vz)
    tx_s = mul(mul(tx_s, mag_s), 0.5)
    ty_s = mul(mul(ty_s, mag_s), 0.5)
    tz_s = mul(mul(tz_s, mag_s), 0.5)
    vx = tl.where(slip, add(mul(vx, 0.5), tx_s), vx)
    vy = tl.where(slip, add(mul(vy, 0.5), ty_s), vy)
    vz = tl.where(slip, add(mul(vz, 0.5), tz_s), vz)

    low_time_v = tl.load(n_pack + 76 * stride_env + i, mask=m, other=0.0)
    high_time_v = tl.load(n_pack + 77 * stride_env + i, mask=m, other=0.0)
    auto_r = tl.load(f_pack + 30 * stride_env + i, mask=m, other=0.0) != 0.0
    next_low = add(low_time_v, dt)
    interrupt_low = (~resp_hit) | (~low_hit)
    low_time_v = tl.where(interrupt_low, 0.0, next_low)
    auto_r = auto_r | ((~interrupt_low) & (next_low > 1.0))
    next_high = add(high_time_v, dt)
    interrupt_high = (~resp_hit) | low_hit
    high_time_v = tl.where(interrupt_high, 0.0, next_high)
    auto_r = auto_r | ((~interrupt_high) & (next_high > 1.0))

    wall_a = tl.load(n_pack + 15 * stride_env + i, mask=m, other=0.0)
    inst_a = tl.load(n_pack + 9 * stride_env + i, mask=m, other=0.0)
    inst_cd_a = tl.load(n_pack + 10 * stride_env + i, mask=m, other=0.0)
    crash_ok = kmh_v >= _const_vec(consts_ptr, C_WALL_MIN_VEL, BLOCK)
    wall_open = (w_cd_u32 != 0) & crash_ok & (cap_g != 1.0) & (wall_a == 0.0) & hit_motion
    wall_allowed = now_u > ((_u32(refill_a) + w_cd_u32) & 0xFFFFFFFF)
    wall_open = wall_open & wall_allowed
    refill_a = tl.where(wall_open, 0.0, refill_a)
    wall_a = tl.where(wall_open, now_u.to(tl.float32), wall_a)

    inst_cd_u32 = _u32(_const_vec(consts_ptr, C_INST_COOLDOWN, BLOCK))
    inst_ok = (inst_cd_u32 != 0) & (inst_cap > 0.0) & (kmh_v >= _const_vec(consts_ptr, C_INST_MIN_VEL, BLOCK)) \
        & (inst_a == 0.0) & hit_motion
    inst_allowed = now_u > ((_u32(inst_cd_a) + inst_cd_u32) & 0xFFFFFFFF)
    inst_ok = inst_ok & inst_allowed
    inst_cd_a = tl.where(inst_ok, 0.0, inst_cd_a)
    inst_a = tl.where(inst_ok, now_u.to(tl.float32), inst_a)

    vx = sub(vx, svx)
    vy = sub(vy, svy)
    vz = sub(vz, svz)

    tl.store(vel + i * 3 + 0, vx, mask=m)
    tl.store(vel + i * 3 + 1, vy, mask=m)
    tl.store(vel + i * 3 + 2, vz, mask=m)
    tl.store(n_pack + 23 * stride_env + i, env_c, mask=m)
    tl.store(n_pack + 79 * stride_env + i, b6c, mask=m)
    tl.store(n_pack + 59 * stride_env + i, strength, mask=m)
    tl.store(n_pack + 60 * stride_env + i, audio, mask=m)
    tl.store(n_pack + 61 * stride_env + i, steer_gain, mask=m)
    tl.store(n_pack + 2 * stride_env + i, pending, mask=m)
    tl.store(n_pack + 1 * stride_env + i, elapsed, mask=m)
    tl.store(f_pack + 9 * stride_env + i, tl.where(tail, 1.0, 0.0), mask=m)
    tl.store(f_pack + 4 * stride_env + i, tl.where(window, 1.0, 0.0), mask=m)
    tl.store(f_pack + 8 * stride_env + i, tl.where(marker, 1.0, 0.0), mask=m)
    tl.store(f_pack + 26 * stride_env + i, tl.where(strong, 1.0, 0.0), mask=m)
    tl.store(f_pack + 25 * stride_env + i, tl.where(hit_motion, 1.0, 0.0), mask=m)
    tl.store(f_pack + 10 * stride_env + i, 0.0, mask=m)
    tl.store(n_pack + 16 * stride_env + i, crash_a, mask=m)
    tl.store(n_pack + 17 * stride_env + i, crash_n, mask=m)
    tl.store(n_pack + 13 * stride_env + i, refill_a, mask=m)
    tl.store(n_pack + 15 * stride_env + i, wall_a, mask=m)
    tl.store(n_pack + 9 * stride_env + i, inst_a, mask=m)
    tl.store(n_pack + 10 * stride_env + i, inst_cd_a, mask=m)
    tl.store(n_pack + 76 * stride_env + i, low_time_v, mask=m)
    tl.store(n_pack + 77 * stride_env + i, high_time_v, mask=m)
    tl.store(n_pack + 78 * stride_env + i, 0.0, mask=m)
    tl.store(f_pack + 30 * stride_env + i, tl.where(auto_r, 1.0, 0.0), mask=m)

    # =========================================================================
    # 11. live_orientation_kernel
    # =========================================================================
    px64 = tl.load(pos + i * 3 + 0, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 0, mask=m, other=0.0)
    py64 = tl.load(pos + i * 3 + 1, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 1, mask=m, other=0.0)
    pz64 = tl.load(pos + i * 3 + 2, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 2, mask=m, other=0.0)

    px_o = _add_f64_f32(px64, mul(vx, dt))
    py_o = _add_f64_f32(py64, mul(vy, dt))
    pz_o = _add_f64_f32(pz64, mul(vz, dt))

    mode1 = tl.load(visual_mode_ptr + i, mask=m, other=0) == 1
    ax = tl.where(mode1, 0.0, ax)
    az = tl.where(mode1, -0.0, az)

    free_o = (tl.load(f_pack + 24 * stride_env + i, mask=m, other=0.0) != 0.0) \
        | (tl.load(n_pack + 63 * stride_env + i, mask=m, other=0.0) == 6.0)

    m00 = rx
    m01 = -fx
    m02 = bx
    m10 = -rz
    m11 = fz
    m12 = -bz
    m20 = ry
    m21 = -fy
    m22 = by

    wx = ax
    wy = -az
    wz = ay

    done_o = ~m
    for attempt in tl.static_range(5):
        c00, c01, c02, c10, c11, c12, c20, c21, c22 = _q_integrate(
            m00, m01, m02, m10, m11, m12, m20, m21, m22, wx, wy, wz, dt)
        accept_o = free_o | (c22 >= 0.5) | (attempt == 4)
        take_o = (~done_o) & accept_o
        m00 = tl.where(take_o, c00, m00)
        m01 = tl.where(take_o, c01, m01)
        m02 = tl.where(take_o, c02, m02)
        m10 = tl.where(take_o, c10, m10)
        m11 = tl.where(take_o, c11, m11)
        m12 = tl.where(take_o, c12, m12)
        m20 = tl.where(take_o, c20, m20)
        m21 = tl.where(take_o, c21, m21)
        m22 = tl.where(take_o, c22, m22)
        done_o = done_o | take_o
        retry_o = ~done_o
        if attempt < 3:
            ax = tl.where(retry_o, mul(ax, 0.1), ax)
            az = tl.where(retry_o, mul(az, 0.1), az)
        else:
            ax = tl.where(retry_o, 0.0, ax)
            az = tl.where(retry_o, -0.0, az)
        wx = ax
        wy = -az
        wz = ay

    tl.store(pos + i * 3 + 0, px_o, mask=m)
    tl.store(pos + i * 3 + 1, py_o, mask=m)
    tl.store(pos + i * 3 + 2, pz_o, mask=m)
    tl.store(pos_lo + i * 3 + 0, 0.0, mask=m)
    tl.store(pos_lo + i * 3 + 1, 0.0, mask=m)
    tl.store(pos_lo + i * 3 + 2, 0.0, mask=m)
    tl.store(ang + i * 3 + 0, ax, mask=m)
    tl.store(ang + i * 3 + 1, ay, mask=m)
    tl.store(ang + i * 3 + 2, az, mask=m)
    tl.store(right + i * 3 + 0, m00, mask=m)
    tl.store(right + i * 3 + 1, m20, mask=m)
    tl.store(right + i * 3 + 2, -m10, mask=m)
    tl.store(forward + i * 3 + 0, -m01, mask=m)
    tl.store(forward + i * 3 + 1, -m21, mask=m)
    tl.store(forward + i * 3 + 2, m11, mask=m)
    tl.store(up + i * 3 + 0, m02, mask=m)
    tl.store(up + i * 3 + 1, m22, mask=m)
    tl.store(up + i * 3 + 2, -m12, mask=m)

    # =========================================================================
    # 12. live_shock_kernel
    # =========================================================================
    shock_prev = tl.load(n_pack + 58 * stride_env + i, mask=m, other=0.0)
    tl.store(n_pack + 58 * stride_env + i, tl.maximum(shock_prev, b6c), mask=m)

    # =========================================================================
    # 13. substep_drift_time_kernel (fused when called from GpuVecEnv)
    # =========================================================================
    if WITH_DRIFT_TIME:
        m_dt = m & (tl.load(act_active_ptr + i, mask=m, other=0) != 0)
        one_dr = tl.load(f_pack + 2 * stride_env + i, mask=m_dt, other=0.0) != 0.0
        dr_dec = tl.load(n_pack + 30 * stride_env + i, mask=m_dt, other=0.0)
        drifting_dt = active_drift | (dr_dec > 0.0) | one_dr
        dt_cur = tl.load(drift_time_ptr + i, mask=m_dt, other=0.0)
        dt_new = tl.where(drifting_dt, add(dt_cur, PHYSICS_SUBSTEP_F32), 0.0)
        tl.store(drift_time_ptr + i, dt_new, mask=m_dt)
        tl.store(drift_dir_ptr + i, 0, mask=m_dt & (~drifting_dt))


@triton.jit
def snapshot_bank_xfer_kernel(
    bank_ptr,
    src_idx_ptr,
    dst_idx_ptr,
    ptrs_ptr,
    row_u32_ptr,
    off_u32_ptr,
    n_pack_ptr,
    f_pack_ptr,
    stride_env,
    n_pack_off,
    f_pack_off,
    bank_stride,
    N_TENSORS: tl.constexpr,
    MAX_ROW_U32: tl.constexpr,
    IS_RESTORE: tl.constexpr,
    BLOCK_W: tl.constexpr,
):
    """Single-launch 0-ULP bitwise pack/unpack between flat VRAM snapshot bank and SoA env tensors.

    Grid: ``(M, N_TENSORS + 2)``. Every transfer uses raw 32-bit bitwise int32 loads/stores so
    float32/float64/int32/int64 bit patterns (including -0.0, subnormals, NaNs) are preserved 0-ULP.
    """
    pid_m = tl.program_id(0)
    pid_k = tl.program_id(1)
    s_i = tl.load(src_idx_ptr + pid_m).to(tl.int64)
    d_i = tl.load(dst_idx_ptr + pid_m).to(tl.int64)
    env_i = d_i if IS_RESTORE else s_i
    bank_i = s_i if IS_RESTORE else d_i
    bank_stride64 = tl.full((), 0, tl.int64) + bank_stride
    bank_base = bank_i * bank_stride64
    offs = tl.arange(0, BLOCK_W)

    if pid_k < N_TENSORS:
        base_ptr = tl.load(ptrs_ptr + pid_k).to(tl.pointer_type(tl.int32))
        row_w = tl.load(row_u32_ptr + pid_k)
        off_w = tl.load(off_u32_ptr + pid_k).to(tl.int64)
        env_base = env_i * row_w.to(tl.int64)
        bk_t = bank_base + off_w
        for w0 in tl.static_range(0, MAX_ROW_U32, BLOCK_W):
            cur = w0 + offs
            m = cur < row_w
            cur64 = cur.to(tl.int64)
            if IS_RESTORE:
                val = tl.load(bank_ptr + bk_t + cur64, mask=m, other=0)
                tl.store(base_ptr + env_base + cur64, val, mask=m)
            else:
                val = tl.load(base_ptr + env_base + cur64, mask=m, other=0)
                tl.store(bank_ptr + bk_t + cur64, val, mask=m)
    elif pid_k == N_TENSORS:
        # n_pack: (90, stride_env) float32 viewed as int32
        bk_n = bank_base + (tl.full((), 0, tl.int64) + n_pack_off)
        se64 = tl.full((), 0, tl.int64) + stride_env
        for w0 in tl.static_range(0, 128, BLOCK_W):
            cur = w0 + offs
            m = cur < 90
            cur64 = cur.to(tl.int64)
            if IS_RESTORE:
                val = tl.load(bank_ptr + bk_n + cur64, mask=m, other=0)
                tl.store(n_pack_ptr + cur64 * se64 + env_i, val, mask=m)
            else:
                val = tl.load(n_pack_ptr + cur64 * se64 + env_i, mask=m, other=0)
                tl.store(bank_ptr + bk_n + cur64, val, mask=m)
    else:
        # f_pack: (34, stride_env) float32 viewed as int32
        bk_f = bank_base + (tl.full((), 0, tl.int64) + f_pack_off)
        se64 = tl.full((), 0, tl.int64) + stride_env
        m = offs < 34
        offs64 = offs.to(tl.int64)
        if IS_RESTORE:
            val = tl.load(bank_ptr + bk_f + offs64, mask=m, other=0)
            tl.store(f_pack_ptr + offs64 * se64 + env_i, val, mask=m)
        else:
            val = tl.load(f_pack_ptr + offs64 * se64 + env_i, mask=m, other=0)
            tl.store(bank_ptr + bk_f + offs64, val, mask=m)


class FlatSnapshotTable:
    """Descriptor and single-kernel flat-VRAM bank capture/restore driver (0-ULP, zero host sync)."""

    def __init__(
        self,
        row_major_items: list[tuple[str, torch.Tensor]],
        n_pack: torch.Tensor,
        f_pack: torch.Tensor,
        envs: int,
        device: torch.device,
    ):
        self.envs = int(envs)
        self.device = device
        self.n_pack_i32 = n_pack.view(torch.int32)
        self.f_pack_i32 = f_pack.view(torch.int32)
        self.stride_env = int(n_pack.stride(0))

        seen_ptrs: set[int] = set()
        ptrs: list[int] = []
        row_u32: list[int] = []
        off_u32: list[int] = []
        sig_items: list[tuple[str, int]] = []
        cur_off = 0

        for name, t in row_major_items:
            t_slice = t[: self.envs]
            ptr = int(t_slice.data_ptr())
            if ptr in seen_ptrs:
                continue
            seen_ptrs.add(ptr)
            if not t_slice.is_contiguous():
                raise ValueError(f"FlatSnapshotTable requires contiguous row-major tensor: {name}")
            row_bytes = (t_slice.numel() // self.envs) * t_slice.element_size()
            if row_bytes % 4 != 0:
                raise ValueError(f"FlatSnapshotTable requires 4-byte aligned row_bytes: {name} ({row_bytes}B)")
            rw = row_bytes // 4
            ptrs.append(ptr)
            row_u32.append(rw)
            off_u32.append(cur_off)
            sig_items.append((name, rw))
            cur_off += rw

        self.n_pack_off = cur_off
        cur_off += 90
        self.f_pack_off = cur_off
        cur_off += 34
        self.total_u32 = cur_off
        self.n_tensors = len(ptrs)
        self.block_w = 64
        max_rw = max(row_u32) if row_u32 else 64
        self.max_row_u32 = ((max_rw + self.block_w - 1) // self.block_w) * self.block_w
        self.layout_sig = (self.total_u32, tuple(sig_items))

        self.ptrs_gpu = torch.tensor(ptrs, dtype=torch.int64, device=device)
        self.row_u32_gpu = torch.tensor(row_u32, dtype=torch.int32, device=device)
        self.off_u32_gpu = torch.tensor(off_u32, dtype=torch.int32, device=device)
        self._arange_envs = torch.arange(self.envs, dtype=torch.int32, device=device)
        self._zeros_envs = torch.zeros(self.envs, dtype=torch.int32, device=device)

    def _norm_idx(self, indices, limit: int) -> torch.Tensor | None:
        if indices is None:
            return None
        if isinstance(indices, int):
            i = indices + limit if indices < 0 else indices
            return torch.tensor([i], dtype=torch.int32, device=self.device)
        if isinstance(indices, slice):
            start, stop, step = indices.indices(limit)
            return torch.arange(start, stop, step, dtype=torch.int32, device=self.device)
        if isinstance(indices, torch.Tensor):
            t = indices.to(device=self.device, dtype=torch.int32, non_blocking=True)
            return t.unsqueeze(0) if t.ndim == 0 else t.reshape(-1).contiguous()
        return torch.as_tensor(indices, dtype=torch.int32, device=self.device).reshape(-1).contiguous()

    def alloc_bank(self, capacity: int) -> torch.Tensor:
        return torch.empty((int(capacity), self.total_u32), dtype=torch.int32, device=self.device)

    def capture(
        self,
        env_indices=None,
        *,
        bank: torch.Tensor | None = None,
        bank_indices=None,
    ) -> torch.Tensor:
        src = self._arange_envs if env_indices is None else self._norm_idx(env_indices, self.envs)
        M = int(src.numel())
        if bank is None:
            bank = torch.empty((M, self.total_u32), dtype=torch.int32, device=self.device)
            dst = torch.arange(M, dtype=torch.int32, device=self.device)
        else:
            if bank.ndim != 2 or bank.shape[1] != self.total_u32 or bank.dtype != torch.int32:
                raise ValueError(f"Expected int32 bank (*, {self.total_u32}), got {tuple(bank.shape)} {bank.dtype}")
            if bank_indices is None:
                if M > bank.shape[0]:
                    raise ValueError(f"Bank capacity {bank.shape[0]} < {M}")
                dst = torch.arange(M, dtype=torch.int32, device=self.device)
            else:
                dst = self._norm_idx(bank_indices, int(bank.shape[0]))
                if int(dst.numel()) != M:
                    raise ValueError(f"bank_indices len {dst.numel()} != env_indices len {M}")
        if M > 0:
            snapshot_bank_xfer_kernel[(M, self.n_tensors + 2)](
                bank, src, dst,
                self.ptrs_gpu, self.row_u32_gpu, self.off_u32_gpu,
                self.n_pack_i32, self.f_pack_i32,
                self.stride_env, self.n_pack_off, self.f_pack_off, self.total_u32,
                N_TENSORS=self.n_tensors, MAX_ROW_U32=self.max_row_u32,
                IS_RESTORE=False, BLOCK_W=self.block_w,
            )
        return bank

    def restore(self, bank: torch.Tensor, src_indices=None, dst_indices=None) -> None:
        if bank.ndim != 2 or bank.shape[1] != self.total_u32 or bank.dtype != torch.int32:
            raise ValueError(f"Expected int32 bank (*, {self.total_u32}), got {tuple(bank.shape)} {bank.dtype}")
        snap_count = int(bank.shape[0])
        s_idx = self._norm_idx(src_indices, snap_count)
        d_idx = self._norm_idx(dst_indices, self.envs)

        if s_idx is None and d_idx is None:
            d_idx = self._arange_envs
            if snap_count == self.envs:
                s_idx = self._arange_envs
            elif snap_count == 1:
                s_idx = self._zeros_envs
            else:
                raise ValueError(f"Snapshot size {snap_count} != env count {self.envs}")
        elif d_idx is None:
            d_idx = self._arange_envs
            if int(s_idx.numel()) == 1 and self.envs > 1:
                s_idx = s_idx.expand(self.envs).contiguous()
            elif int(s_idx.numel()) != self.envs:
                raise ValueError(f"src_indices len {s_idx.numel()} != env count {self.envs}")
        elif s_idx is None:
            M = int(d_idx.numel())
            if snap_count == 1:
                s_idx = torch.zeros(M, dtype=torch.int32, device=self.device)
            elif snap_count == M:
                s_idx = torch.arange(M, dtype=torch.int32, device=self.device)
            else:
                raise ValueError(f"Snapshot size {snap_count} != dst_indices len {M}")
        else:
            M = int(d_idx.numel())
            if int(s_idx.numel()) == 1 and M > 1:
                s_idx = s_idx.expand(M).contiguous()
            elif int(s_idx.numel()) != M:
                raise ValueError(f"src_indices len {s_idx.numel()} != dst_indices len {M}")

        M = int(d_idx.numel())
        if M > 0:
            snapshot_bank_xfer_kernel[(M, self.n_tensors + 2)](
                bank, s_idx, d_idx,
                self.ptrs_gpu, self.row_u32_gpu, self.off_u32_gpu,
                self.n_pack_i32, self.f_pack_i32,
                self.stride_env, self.n_pack_off, self.f_pack_off, self.total_u32,
                N_TENSORS=self.n_tensors, MAX_ROW_U32=self.max_row_u32,
                IS_RESTORE=True, BLOCK_W=self.block_w,
            )
