"""GPU-resident live ray/OBB generation, grid queries, payload assembly, and
multi-block physics substep kernels scaling to 8,192+ environments.

All kernels launch over ``grid = (cdiv(count, BLOCK),)`` with runtime ``count``
and inline-PTX IEEE-754 ``rn.f32`` primitives from ``ops.py`` so every stage
compiles once, runs across all GPU SMs without single-CTA register/thread limits,
captures cleanly into an 8-substep CUDA Graph, and matches JS ``KartEnv`` with
0 ULP tolerance.
"""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, div, exp64, length3, mul, ray_sum, sqrt, static_ray_parallel, sub

WHEEL_HEIGHT = tl.constexpr(0.5)
BODY_HALF_HEIGHT = tl.constexpr(0.5)
RAY_WIDTH = tl.constexpr(0.800000011920929)
WIDTH_INSET = tl.constexpr(0.800000011920929)
ORIGIN_LIFT = tl.constexpr(0.5)
WALL_NORMAL_Y = tl.constexpr(0.6499999761581421)
OBB_HALF_Z_SCALE = tl.constexpr(0.699999988079071)
SURFACE_MR = tl.constexpr(1)
SURFACE_HW = tl.constexpr(2)

MAIN_RAYS = tl.constexpr(6)       # 0 MR probe, 1 HW probe, 2..5 wheels
EXTRA_RAYS = tl.constexpr(54)     # 0..24 MR samples, 25..49 HW, 50..53 recovery
TOTAL_RAYS = tl.constexpr(60)
OBB_HITS = tl.constexpr(16)
MAX_OBB_CELLS = tl.constexpr(16)
LIVE_BLOCK = tl.constexpr(128)


@triton.jit
def _dot3_xzy(x0, y0, z0, x1, y1, z1):
    """JS release dot product: sums (x*x + z*z) + y*y."""
    return add(add(mul(x0, x1), mul(z0, z1)), mul(y0, y1))


@triton.jit
def _dot3_xyz(x0, y0, z0, x1, y1, z1):
    """JS f32 dot product: sums (x*x + y*y) + z*z."""
    return add(add(mul(x0, x1), mul(y0, y1)), mul(z0, z1))


@triton.jit
def _cross3(ax, ay, az, bx, by, bz):
    return (sub(mul(ay, bz), mul(az, by)),
            sub(mul(az, bx), mul(ax, bz)),
            sub(mul(ax, by), mul(ay, bx)))


@triton.jit
def _length3_xzy(x, y, z):
    return sqrt(_dot3_xzy(x, y, z, x, y, z))


@triton.jit
def _normalize3_xzy(x, y, z):
    mag = _length3_xzy(x, y, z)
    ok = mag != 0.0
    return (tl.where(ok, div(x, mag), 1.0),
            tl.where(ok, div(y, mag), 1.0),
            tl.where(ok, div(z, mag), 1.0))


@triton.jit
def _u32(x):
    return x.to(tl.int64) & 0xFFFFFFFF


@triton.jit
def _store3(ptr, e, ray, count, mask, x, y, z):
    base = (e * count + ray) * 3
    tl.store(ptr + base + 0, x, mask=mask)
    tl.store(ptr + base + 1, y, mask=mask)
    tl.store(ptr + base + 2, z, mask=mask)


@triton.jit
def _add_f64_f32(a_f64, b_f32):
    return tl.inline_asm_elementwise(
        "{ .reg .f64 %d, %s; cvt.f64.f32 %d, $2; add.rn.f64 %s, $1, %d; cvt.rn.f32.f64 $0, %s; }",
        "=f,d,f", [a_f64, b_f32], dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def _mul_f64_f32(a_f64, b_f32):
    return tl.inline_asm_elementwise(
        "{ .reg .f64 %d, %p; cvt.f64.f32 %d, $2; mul.rn.f64 %p, $1, %d; cvt.rn.f32.f64 $0, %p; }",
        "=f,d,f", [a_f64, b_f32], dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def _sq_f64_f32(a_f64):
    return tl.inline_asm_elementwise(
        "{ .reg .f64 %p; mul.rn.f64 %p, $1, $1; cvt.rn.f32.f64 $0, %p; }",
        "=f,d", [a_f64], dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def _div_f64_f32(a_f64, b_f32):
    return tl.inline_asm_elementwise(
        "{ .reg .f64 %d, %q; cvt.f64.f32 %d, $2; div.rn.f64 %q, $1, %d; cvt.rn.f32.f64 $0, %q; }",
        "=f,d,f", [a_f64, b_f32], dtype=tl.float32, is_pure=True, pack=1)


# ---------------------------------------------------------------------------
# Live ray & special-road generation
# ---------------------------------------------------------------------------


@triton.jit
def gen_special_probe_kernel(
    pos, pos_lo, fwd, up, out_o, out_m, out_walls, out_ncells,
    raw_half_length, n, BLOCK: tl.constexpr,
    env_active_ptr=None, HAS_ACTIVE: tl.constexpr = False,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    mask = i < n
    # V19.3 active_mask early exit: inactive envs emit walls=-1 probes, so
    # query_rays_kernel skips them and downstream MR/HW special sampling stays off.
    if HAS_ACTIVE:
        live = mask & (tl.load(env_active_ptr + i, mask=mask, other=0) != 0)
    else:
        live = mask
    px64 = tl.load(pos + i * 3 + 0, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 0, mask=mask, other=0.0)
    py64 = tl.load(pos + i * 3 + 1, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 1, mask=mask, other=0.0)
    pz64 = tl.load(pos + i * 3 + 2, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 2, mask=mask, other=0.0)
    fx = tl.load(fwd + i * 3 + 0, mask=mask, other=0.0)
    fy = tl.load(fwd + i * 3 + 1, mask=mask, other=0.0)
    fz = tl.load(fwd + i * 3 + 2, mask=mask, other=0.0)
    ux = tl.load(up + i * 3 + 0, mask=mask, other=0.0)
    uy = tl.load(up + i * 3 + 1, mask=mask, other=0.0)
    uz = tl.load(up + i * 3 + 2, mask=mask, other=0.0)

    raw_l = tl.load(raw_half_length)
    half_up_x = mul(ux, BODY_HALF_HEIGHT)
    half_up_y = mul(uy, BODY_HALF_HEIGHT)
    half_up_z = mul(uz, BODY_HALF_HEIGHT)
    tmp_x = mul(mul(fx, raw_l), RAY_WIDTH)
    tmp_y = mul(mul(fy, raw_l), RAY_WIDTH)
    tmp_z = mul(mul(fz, raw_l), RAY_WIDTH)
    probe_x = add(_add_f64_f32(px64, tmp_x), half_up_x)
    probe_y = add(_add_f64_f32(py64, tmp_y), half_up_y)
    probe_z = add(_add_f64_f32(pz64, tmp_z), half_up_z)
    mx = mul(half_up_x, -2.0)
    my = mul(half_up_y, -2.0)
    mz = mul(half_up_z, -2.0)

    for r in tl.static_range(2):
        _store3(out_o, i, r, MAIN_RAYS, mask, probe_x, probe_y, probe_z)
        _store3(out_m, i, r, MAIN_RAYS, mask, mx, my, mz)
        tl.store(out_walls + i * MAIN_RAYS + r, tl.where(live, 1, -1), mask=mask)
        tl.store(out_ncells + i * MAIN_RAYS + r, 0, mask=mask)
    for r in tl.static_range(2, MAIN_RAYS):
        tl.store(out_walls + i * MAIN_RAYS + r, -1, mask=mask)
        tl.store(out_ncells + i * MAIN_RAYS + r, 0, mask=mask)


@triton.jit
def gen_special_samples_kernel(
    pos, pos_lo, right, fwd, up, kmh,
    main_frac, main_idx, tri_surface,
    out_o, out_m, out_walls, out_ncells,
    raw_half_width, raw_half_length, n,
    STRIDE: tl.constexpr, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    mask = i < n
    px64 = tl.load(pos + i * 3 + 0, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 0, mask=mask, other=0.0)
    py64 = tl.load(pos + i * 3 + 1, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 1, mask=mask, other=0.0)
    pz64 = tl.load(pos + i * 3 + 2, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 2, mask=mask, other=0.0)
    rx = tl.load(right + i * 3 + 0, mask=mask, other=0.0)
    ry = tl.load(right + i * 3 + 1, mask=mask, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=mask, other=0.0)
    fx = tl.load(fwd + i * 3 + 0, mask=mask, other=0.0)
    fy = tl.load(fwd + i * 3 + 1, mask=mask, other=0.0)
    fz = tl.load(fwd + i * 3 + 2, mask=mask, other=0.0)
    ux = tl.load(up + i * 3 + 0, mask=mask, other=0.0)
    uy = tl.load(up + i * 3 + 1, mask=mask, other=0.0)
    uz = tl.load(up + i * 3 + 2, mask=mask, other=0.0)

    f0 = tl.load(main_frac + i * MAIN_RAYS + 0, mask=mask, other=float("inf"))
    i0 = tl.load(main_idx + i * MAIN_RAYS + 0, mask=mask, other=-1)
    f1 = tl.load(main_frac + i * MAIN_RAYS + 1, mask=mask, other=float("inf"))
    i1 = tl.load(main_idx + i * MAIN_RAYS + 1, mask=mask, other=-1)
    v0 = mask & (f0 < float("inf")) & (i0 >= 0)
    v1 = mask & (f1 < float("inf")) & (i1 >= 0)
    s0 = tl.load(tri_surface + i0, mask=v0, other=9)
    s1 = tl.load(tri_surface + i1, mask=v1, other=9)
    mr = v0 & (s0 == SURFACE_MR)
    hw = (~mr) & v1 & (s1 == SURFACE_HW)

    speed = tl.load(kmh + i, mask=mask, other=0.0)
    count = tl.where(speed <= 50.0, 25,
             tl.where(speed <= 100.0, 18,
             tl.where(speed <= 180.0, 14, 10)))
    step = div(2.0, sub(count.to(tl.float32), 1.0))

    raw_w = tl.load(raw_half_width)
    raw_l = tl.load(raw_half_length)
    half_up_x = mul(ux, BODY_HALF_HEIGHT)
    half_up_y = mul(uy, BODY_HALF_HEIGHT)
    half_up_z = mul(uz, BODY_HALF_HEIGHT)
    half_w_x = mul(mul(rx, raw_w), RAY_WIDTH)
    half_w_y = mul(mul(ry, raw_w), RAY_WIDTH)
    half_w_z = mul(mul(rz, raw_w), RAY_WIDTH)
    half_l_x = mul(mul(fx, raw_l), RAY_WIDTH)
    half_l_y = mul(mul(fy, raw_l), RAY_WIDTH)
    half_l_z = mul(mul(fz, raw_l), RAY_WIDTH)
    center_x = _add_f64_f32(px64, half_up_x)
    center_y = _add_f64_f32(py64, half_up_y)
    center_z = _add_f64_f32(pz64, half_up_z)

    for s in tl.static_range(25):
        along = mul(step, float(s))
        fw = add(mul(along, -1.0), 1.0)
        sw = sub(along, 1.0) if (s % 2) == 0 else fw
        ox = add(add(center_x, mul(half_l_x, fw)), mul(half_w_x, sw))
        oy = add(add(center_y, mul(half_l_y, fw)), mul(half_w_y, sw))
        oz = add(add(center_z, mul(half_l_z, fw)), mul(half_w_z, sw))

        live_mr = mask & mr & (s < count)
        _store3(out_o, i, s, STRIDE, live_mr, ox, oy, oz)
        _store3(out_m, i, s, STRIDE, live_mr,
                mul(half_up_x, -2.0), mul(half_up_y, -2.0), mul(half_up_z, -2.0))
        tl.store(out_walls + i * STRIDE + s, tl.where(live_mr, 1, -1), mask=mask)
        tl.store(out_ncells + i * STRIDE + s, 0, mask=mask)

        live_hw = mask & hw & (s < count)
        _store3(out_o, i, 25 + s, STRIDE, live_hw, ox, oy, oz)
        _store3(out_m, i, 25 + s, STRIDE, live_hw,
                mul(half_up_x, -10.0), mul(half_up_y, -10.0), mul(half_up_z, -10.0))
        tl.store(out_walls + i * STRIDE + 25 + s, tl.where(live_hw, 1, -1), mask=mask)
        tl.store(out_ncells + i * STRIDE + 25 + s, 0, mask=mask)

    for w in tl.static_range(4):
        tl.store(out_walls + i * STRIDE + 50 + w, -1, mask=mask)
        tl.store(out_ncells + i * STRIDE + 50 + w, 0, mask=mask)


@triton.jit
def resolve_special_basis_kernel(
    right, fwd, up, kmh,
    main_frac, main_idx, extra_frac, extra_idx,
    tri_surface, tri_normal,
    eff_right, eff_fwd, eff_up, spec_contact,
    n, STRIDE: tl.constexpr, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    mask = i < n
    rx = tl.load(right + i * 3 + 0, mask=mask, other=0.0)
    ry = tl.load(right + i * 3 + 1, mask=mask, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=mask, other=0.0)
    fx = tl.load(fwd + i * 3 + 0, mask=mask, other=0.0)
    fy = tl.load(fwd + i * 3 + 1, mask=mask, other=0.0)
    fz = tl.load(fwd + i * 3 + 2, mask=mask, other=0.0)
    ux = tl.load(up + i * 3 + 0, mask=mask, other=0.0)
    uy = tl.load(up + i * 3 + 1, mask=mask, other=0.0)
    uz = tl.load(up + i * 3 + 2, mask=mask, other=0.0)

    f0 = tl.load(main_frac + i * MAIN_RAYS + 0, mask=mask, other=float("inf"))
    i0 = tl.load(main_idx + i * MAIN_RAYS + 0, mask=mask, other=-1)
    f1 = tl.load(main_frac + i * MAIN_RAYS + 1, mask=mask, other=float("inf"))
    i1 = tl.load(main_idx + i * MAIN_RAYS + 1, mask=mask, other=-1)
    v0 = mask & (f0 < float("inf")) & (i0 >= 0)
    v1 = mask & (f1 < float("inf")) & (i1 >= 0)
    s0 = tl.load(tri_surface + i0, mask=v0, other=9)
    s1 = tl.load(tri_surface + i1, mask=v1, other=9)
    mr = v0 & (s0 == SURFACE_MR)
    hw = (~mr) & v1 & (s1 == SURFACE_HW)
    special = mr | hw

    speed = tl.load(kmh + i, mask=mask, other=0.0)
    count = tl.where(speed <= 50.0, 25,
             tl.where(speed <= 100.0, 18,
             tl.where(speed <= 180.0, 14, 10)))
    sum_x = tl.zeros((BLOCK,), tl.float32)
    sum_y = tl.zeros((BLOCK,), tl.float32)
    sum_z = tl.zeros((BLOCK,), tl.float32)
    hits = tl.zeros((BLOCK,), tl.int32)
    for s in tl.static_range(25):
        take = s < count
        fr_mr = tl.load(extra_frac + i * STRIDE + s, mask=mask & mr & take, other=float("inf"))
        ix_mr = tl.load(extra_idx + i * STRIDE + s, mask=mask & mr & take, other=-1)
        ok_mr = mask & mr & take & (fr_mr < float("inf")) & (ix_mr >= 0)

        fr_hw = tl.load(extra_frac + i * STRIDE + 25 + s, mask=mask & hw & take, other=float("inf"))
        ix_hw = tl.load(extra_idx + i * STRIDE + 25 + s, mask=mask & hw & take, other=-1)
        ok_hw = mask & hw & take & (fr_hw < float("inf")) & (ix_hw >= 0)

        use = ok_mr | ok_hw
        ix = tl.where(ok_mr, ix_mr, ix_hw)
        nx = tl.load(tri_normal + ix * 3 + 0, mask=use, other=0.0)
        ny = tl.load(tri_normal + ix * 3 + 1, mask=use, other=0.0)
        nz = tl.load(tri_normal + ix * 3 + 2, mask=use, other=0.0)
        sum_x = add(sum_x, nx)
        sum_y = add(sum_y, ny)
        sum_z = add(sum_z, nz)
        hits = hits + tl.where(use, 1, 0)

    any_hit = special & (hits != 0)
    denom = tl.maximum(hits.to(tl.float32), 1.0)
    snx = div(sum_x, denom)
    sny = div(sum_y, denom)
    snz = div(sum_z, denom)

    ux = tl.where(any_hit, snx, ux)
    uy = tl.where(any_hit, sny, uy)
    uz = tl.where(any_hit, snz, uz)
    nfx, nfy, nfz = _cross3(rx, ry, rz, ux, uy, uz)
    fx = tl.where(any_hit, nfx, fx)
    fy = tl.where(any_hit, nfy, fy)
    fz = tl.where(any_hit, nfz, fz)
    nrx, nry, nrz = _cross3(ux, uy, uz, fx, fy, fz)
    nrx, nry, nrz = _normalize3_xzy(nrx, nry, nrz)
    rx = tl.where(hw & (hits != 0), nrx, rx)
    ry = tl.where(hw & (hits != 0), nry, ry)
    rz = tl.where(hw & (hits != 0), nrz, rz)

    tl.store(eff_right + i * 3 + 0, rx, mask=mask)
    tl.store(eff_right + i * 3 + 1, ry, mask=mask)
    tl.store(eff_right + i * 3 + 2, rz, mask=mask)
    tl.store(eff_fwd + i * 3 + 0, fx, mask=mask)
    tl.store(eff_fwd + i * 3 + 1, fy, mask=mask)
    tl.store(eff_fwd + i * 3 + 2, fz, mask=mask)
    tl.store(eff_up + i * 3 + 0, ux, mask=mask)
    tl.store(eff_up + i * 3 + 1, uy, mask=mask)
    tl.store(eff_up + i * 3 + 2, uz, mask=mask)
    tl.store(spec_contact + i, tl.where(special, 1, 0), mask=mask)


@triton.jit
def gen_main_kernel(
    pos, pos_lo, right, fwd, up, spec_contact,
    out_o, out_m, out_walls, out_ncells,
    raw_half_width, raw_half_length, raw_height, scale_x, scale_y, wheel_position,
    n, HAS_SPECIAL: tl.constexpr, BLOCK: tl.constexpr,
    env_active_ptr=None, HAS_ACTIVE: tl.constexpr = False,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    mask = i < n
    if HAS_ACTIVE:
        live = mask & (tl.load(env_active_ptr + i, mask=mask, other=0) != 0)
    else:
        live = mask
    px64 = tl.load(pos + i * 3 + 0, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 0, mask=mask, other=0.0)
    py64 = tl.load(pos + i * 3 + 1, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 1, mask=mask, other=0.0)
    pz64 = tl.load(pos + i * 3 + 2, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 2, mask=mask, other=0.0)
    rx = tl.load(right + i * 3 + 0, mask=mask, other=0.0)
    ry = tl.load(right + i * 3 + 1, mask=mask, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=mask, other=0.0)
    fx = tl.load(fwd + i * 3 + 0, mask=mask, other=0.0)
    fy = tl.load(fwd + i * 3 + 1, mask=mask, other=0.0)
    fz = tl.load(fwd + i * 3 + 2, mask=mask, other=0.0)
    ux = tl.load(up + i * 3 + 0, mask=mask, other=0.0)
    uy = tl.load(up + i * 3 + 1, mask=mask, other=0.0)
    uz = tl.load(up + i * 3 + 2, mask=mask, other=0.0)

    raw_w = tl.load(raw_half_width)
    raw_l = tl.load(raw_half_length)
    raw_h = tl.load(raw_height)
    sx = tl.load(scale_x)
    sy = tl.load(scale_y)
    wp = tl.load(wheel_position)
    unscaled = (sx == 1.0) & (sy == 1.0) & (raw_h == 1.0)
    wp_scaled = tl.where(unscaled, wp, mul(wp, sy))

    if not HAS_SPECIAL:
        for r in tl.static_range(2):
            tl.store(out_walls + i * MAIN_RAYS + r, -1, mask=mask)
            tl.store(out_ncells + i * MAIN_RAYS + r, 0, mask=mask)
        wheel_wall = 0
    else:
        sc = tl.load(spec_contact + i, mask=mask, other=0) != 0
        wheel_wall = tl.where(sc, 1, 0)
        for r in tl.static_range(2):
            tl.store(out_walls + i * MAIN_RAYS + r, -1, mask=mask)
            tl.store(out_ncells + i * MAIN_RAYS + r, 0, mask=mask)

    side_x = mul(mul(rx, raw_w), wp_scaled)
    side_y = mul(mul(ry, raw_w), wp_scaled)
    side_z = mul(mul(rz, raw_w), wp_scaled)
    ahead_x = mul(mul(fx, raw_l), wp_scaled)
    ahead_y = mul(mul(fy, raw_l), wp_scaled)
    ahead_z = mul(mul(fz, raw_l), wp_scaled)
    lift_x = mul(ux, WHEEL_HEIGHT)
    lift_y = mul(uy, WHEEL_HEIGHT)
    lift_z = mul(uz, WHEEL_HEIGHT)
    wheel_o_x = _add_f64_f32(px64, lift_x)
    wheel_o_y = _add_f64_f32(py64, lift_y)
    wheel_o_z = _add_f64_f32(pz64, lift_z)
    wheel_m_x = mul(ux, -2.0 * WHEEL_HEIGHT)
    wheel_m_y = mul(uy, -2.0 * WHEEL_HEIGHT)
    wheel_m_z = mul(uz, -2.0 * WHEEL_HEIGHT)

    for w in tl.static_range(4):
        side_sign = 1.0 if (w % 2) == 0 else -1.0
        ahead_sign = 1.0 if w < 2 else -1.0
        ox = add(wheel_o_x, mul(side_x, side_sign))
        oy = add(wheel_o_y, mul(side_y, side_sign))
        oz = add(wheel_o_z, mul(side_z, side_sign))
        ox = add(ox, mul(ahead_x, ahead_sign))
        oy = add(oy, mul(ahead_y, ahead_sign))
        oz = add(oz, mul(ahead_z, ahead_sign))
        _store3(out_o, i, 2 + w, MAIN_RAYS, mask, ox, oy, oz)
        _store3(out_m, i, 2 + w, MAIN_RAYS, mask,
                wheel_m_x, wheel_m_y, wheel_m_z)
        # Inactive envs (V19.3 active_mask) emit walls=-1 wheel rays -> skipped by query_rays_kernel;
        # with no wheel contact, gen_recovery_kernel also emits no recovery rays for them.
        tl.store(out_walls + i * MAIN_RAYS + 2 + w, tl.where(live, wheel_wall, -1), mask=mask)
        tl.store(out_ncells + i * MAIN_RAYS + 2 + w, 0, mask=mask)


@triton.jit
def gen_recovery_kernel(
    pos, pos_lo, right, fwd, up,
    main_frac, main_idx,
    out_o, out_m, out_walls, out_ncells,
    raw_half_width, raw_half_length, n,
    REC_STRIDE: tl.constexpr, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    mask = i < n
    px64 = tl.load(pos + i * 3 + 0, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 0, mask=mask, other=0.0)
    py64 = tl.load(pos + i * 3 + 1, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 1, mask=mask, other=0.0)
    pz64 = tl.load(pos + i * 3 + 2, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 2, mask=mask, other=0.0)
    rx = tl.load(right + i * 3 + 0, mask=mask, other=0.0)
    ry = tl.load(right + i * 3 + 1, mask=mask, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=mask, other=0.0)
    fx = tl.load(fwd + i * 3 + 0, mask=mask, other=0.0)
    fy = tl.load(fwd + i * 3 + 1, mask=mask, other=0.0)
    fz = tl.load(fwd + i * 3 + 2, mask=mask, other=0.0)
    ux = tl.load(up + i * 3 + 0, mask=mask, other=0.0)
    uy = tl.load(up + i * 3 + 1, mask=mask, other=0.0)
    uz = tl.load(up + i * 3 + 2, mask=mask, other=0.0)

    contacts = tl.zeros((BLOCK,), tl.int32)
    grounded = tl.zeros((BLOCK,), tl.int1)
    for w in tl.static_range(4):
        fw = tl.load(main_frac + i * MAIN_RAYS + 2 + w, mask=mask, other=float("inf"))
        iw = tl.load(main_idx + i * MAIN_RAYS + 2 + w, mask=mask, other=-1)
        ok = mask & (fw < float("inf")) & (iw >= 0)
        contacts += tl.where(ok, 1, 0)
        grounded = grounded | ok
    rec_mask = mask & grounded & (contacts > 0) & (contacts < 4)

    raw_w = tl.load(raw_half_width)
    raw_l = tl.load(raw_half_length)
    for w in tl.static_range(4):
        fw = tl.load(main_frac + i * MAIN_RAYS + 2 + w, mask=mask, other=float("inf"))
        iw = tl.load(main_idx + i * MAIN_RAYS + 2 + w, mask=mask, other=-1)
        wheel_ok = (fw < float("inf")) & (iw >= 0)
        live = rec_mask & (~wheel_ok)
        side_sign = 1.0 if (w % 2) == 0 else -1.0
        ahead_sign = 1.0 if w < 2 else -1.0
        ox = _add_f64_f32(px64, mul(mul(mul(rx, raw_w), side_sign), WIDTH_INSET))
        oy = _add_f64_f32(py64, mul(mul(mul(ry, raw_w), side_sign), WIDTH_INSET))
        oz = _add_f64_f32(pz64, mul(mul(mul(rz, raw_w), side_sign), WIDTH_INSET))
        ox = add(ox, mul(mul(mul(fx, raw_l), ahead_sign), WIDTH_INSET))
        oy = add(oy, mul(mul(mul(fy, raw_l), ahead_sign), WIDTH_INSET))
        oz = add(oz, mul(mul(mul(fz, raw_l), ahead_sign), WIDTH_INSET))
        ox = add(ox, mul(ux, ORIGIN_LIFT))
        oy = add(oy, mul(uy, ORIGIN_LIFT))
        oz = add(oz, mul(uz, ORIGIN_LIFT))
        oy = add(oy, 1.0)
        _store3(out_o, i, w, REC_STRIDE, live, ox, oy, oz)
        _store3(out_m, i, w, REC_STRIDE, live, 0.0, -2.0, -0.0)
        tl.store(out_walls + i * REC_STRIDE + w, tl.where(live, 0, -1), mask=mask)
        tl.store(out_ncells + i * REC_STRIDE + w, 0, mask=mask)


# ---------------------------------------------------------------------------
# 4m XZ grid ray & OBB queries
# ---------------------------------------------------------------------------


@triton.jit
def query_rays_kernel(
    origin, move, walls, ncells,
    tri_a, tri_ab, tri_ac, tri_ny,
    grid_off, grid_items,
    out_frac, out_idx, overflow,
    count, gx0, gy0, gw, gh,
    K: tl.constexpr, MAX_CELLS: tl.constexpr, NTRI: tl.constexpr,
    BLOCK: tl.constexpr, PHYSICS_VERSION: tl.constexpr = 2,
):
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < count
    raw_w = tl.load(walls + offs, mask=mask, other=-1)
    active_ray = mask & (raw_w >= 0)

    best = tl.full((BLOCK,), float("inf"), tl.float32)
    best_i = tl.full((BLOCK,), -1, tl.int32)
    if tl.max(active_ray.to(tl.int32)) == 0:
        tl.store(out_frac + offs, best, mask=mask)
        tl.store(out_idx + offs, best_i, mask=mask)
        return

    ox = tl.load(origin + offs * 3 + 0, mask=active_ray, other=0.0)
    oy = tl.load(origin + offs * 3 + 1, mask=active_ray, other=0.0)
    oz = tl.load(origin + offs * 3 + 2, mask=active_ray, other=0.0)
    mx = tl.load(move + offs * 3 + 0, mask=active_ray, other=0.0)
    my = tl.load(move + offs * 3 + 1, mask=active_ray, other=0.0)
    mz = tl.load(move + offs * 3 + 2, mask=active_ray, other=0.0)
    allow = raw_w > 0

    ex = add(ox, mx)
    ez = add(oz, mz)
    min_x = mul(tl.minimum(ox, ex), 0.25)
    max_x = mul(tl.maximum(ox, ex), 0.25)
    min_y = mul(-tl.maximum(oz, ez), 0.25)
    max_y = mul(-tl.minimum(oz, ez), 0.25)
    x0 = min_x.to(tl.int32)
    x1 = max_x.to(tl.int32)
    y0 = min_y.to(tl.int32)
    y1 = max_y.to(tl.int32)
    span_x = tl.where(active_ray, x1 - x0 + 1, 1)
    span_y = tl.where(active_ray, y1 - y0 + 1, 0)
    nc = span_x * span_y
    tl.store(ncells + offs, nc, mask=mask)
    over = active_ray & (nc > MAX_CELLS)
    if tl.max(over.to(tl.int32)) > 0:
        tl.atomic_max(overflow, 1)

    max_nc = tl.minimum(tl.max(nc), MAX_CELLS)
    for k in range(MAX_CELLS):
        if k < max_nc:
            active = active_ray & (k < nc)
            kx = k % span_x
            ky = k // span_x
            cx = x0 + kx
            cy = y0 + ky
            inside = active & (cx >= gx0) & (cx < gx0 + gw) & (cy >= gy0) & (cy < gy0 + gh)
            cell = (cy - gy0) * gw + (cx - gx0)
            start = tl.load(grid_off + cell, mask=inside, other=0)
            end = tl.load(grid_off + cell + 1, mask=inside, other=0)
            cnt = end - start
            ctoo = inside & (cnt > K)
            if tl.max(ctoo.to(tl.int32)) > 0:
                tl.atomic_max(overflow, 1)
            max_cnt = tl.minimum(tl.max(tl.where(inside, cnt, 0)), K)
            for s in range(K):
                if s < max_cnt:
                    cand = inside & (s < cnt)
                    i = tl.load(grid_items + start + s, mask=cand, other=NTRI)
                    ax = tl.load(tri_a + i * 3 + 0, mask=cand, other=0.0)
                    ay = tl.load(tri_a + i * 3 + 1, mask=cand, other=0.0)
                    az = tl.load(tri_a + i * 3 + 2, mask=cand, other=0.0)
                    abx = tl.load(tri_ab + i * 3 + 0, mask=cand, other=0.0)
                    aby = tl.load(tri_ab + i * 3 + 1, mask=cand, other=0.0)
                    abz = tl.load(tri_ab + i * 3 + 2, mask=cand, other=0.0)
                    acx = tl.load(tri_ac + i * 3 + 0, mask=cand, other=0.0)
                    acy = tl.load(tri_ac + i * 3 + 1, mask=cand, other=0.0)
                    acz = tl.load(tri_ac + i * 3 + 2, mask=cand, other=0.0)
                    px = sub(mul(my, acz), mul(mz, acy))
                    py = sub(mul(mz, acx), mul(mx, acz))
                    pz = sub(mul(mx, acy), mul(my, acx))
                    det = ray_sum(mul(abx, px), mul(aby, py), mul(abz, pz), PHYSICS_VERSION)
                    bad = (~cand) | static_ray_parallel(det, PHYSICS_VERSION)
                    inv = div(1.0, det)
                    dx = sub(ox, ax)
                    dy = sub(oy, ay)
                    dz = sub(oz, az)
                    u = mul(ray_sum(mul(dx, px), mul(dy, py), mul(dz, pz), PHYSICS_VERSION), inv)
                    bad = bad | (u < 0.0) | (u > 1.0)
                    cx2 = sub(mul(dy, abz), mul(dz, aby))
                    cy2 = sub(mul(dz, abx), mul(dx, abz))
                    cz2 = sub(mul(dx, aby), mul(dy, abx))
                    v = mul(ray_sum(mul(mx, cx2), mul(my, cy2), mul(mz, cz2), PHYSICS_VERSION), inv)
                    bad = bad | (v < 0.0) | (add(u, v) > 1.0)
                    t = mul(ray_sum(mul(acx, cx2), mul(acy, cy2), mul(acz, cz2), PHYSICS_VERSION), inv)
                    bad = bad | (t < 0.0) | (t > 1.0)
                    bad = bad | ((~allow)
                                 & (tl.load(tri_ny + i, mask=cand, other=0.0)
                                    < WALL_NORMAL_Y))
                    t = tl.where(bad, float("inf"), t)
                    take = (t < best) | ((t == best) & (i < best_i))
                    best = tl.where(take, t, best)
                    best_i = tl.where(take, i, best_i)

    tl.store(out_frac + offs, best, mask=mask)
    tl.store(out_idx + offs, best_i, mask=mask)


@triton.jit
def _obb_sep(min_a, max_a, limit):
    low = tl.where(max_a > min_a, min_a, max_a)
    high = tl.where(max_a > min_a, max_a, min_a)
    return (low > limit) | ((-limit) > high)


@triton.jit
def _obb_edge_x(ey, ez, ay, az, by, bz, box_y, box_z):
    return _obb_sep(sub(mul(ez, ay), mul(ey, az)),
                    sub(mul(ez, by), mul(ey, bz)),
                    add(mul(tl.abs(ez), box_y), mul(tl.abs(ey), box_z)))


@triton.jit
def _obb_edge_y(ex, ez, ax, az, bx, bz, box_x, box_z):
    return _obb_sep(add(mul(-ez, ax), mul(ex, az)),
                    add(mul(-ez, bx), mul(ex, bz)),
                    add(mul(tl.abs(ez), box_x), mul(tl.abs(ex), box_z)))


@triton.jit
def _obb_edge_z(ex, ey, ax, ay, bx, by, box_x, box_y):
    return _obb_sep(sub(mul(ey, ax), mul(ex, ay)),
                    sub(mul(ey, bx), mul(ex, by)),
                    add(mul(tl.abs(ey), box_x), mul(tl.abs(ex), box_y)))


@triton.jit
def _obb_proj0(x, z, y, x0, y0, z0):
    return add(add(mul(x0, x), mul(-z0, z)), mul(y0, y))


@triton.jit
def _obb_proj1(x, z, y, x1, y1, z1):
    return add(add(mul(-x1, x), mul(z1, z)), mul(-y1, y))


@triton.jit
def _obb_xform(a, b, c, x, y, z, off):
    return add(add(add(mul(a, x), mul(b, y)), mul(c, z)), off)


@triton.jit
def query_obb_kernel(
    pos, pos_lo, right, fwd, up,
    obb_voff, obb_hx, obb_hy, obb_hz,
    tri_a, tri_b, tri_c, tri_miny, tri_maxy, tri_normal,
    grid_off, grid_items,
    out_obb_valid, out_obb_norm, out_obb_idx, overflow,
    count, gx0, gy0, gw, gh,
    K: tl.constexpr, MAX_CELLS: tl.constexpr, MAX_HITS: tl.constexpr,
    NTRI: tl.constexpr, BLOCK: tl.constexpr,
    env_active_ptr=None, HAS_ACTIVE: tl.constexpr = False,
):
    """Bit-exact GPU port of resolveVehicleTrackCollision OBB box + StaticTrackSurface.queryObb."""
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < count
    if HAS_ACTIVE:
        # V19.3 active_mask early exit (inactive lanes keep stale scratch; Stage-2 is masked too)
        mask = mask & (tl.load(env_active_ptr + offs, mask=mask, other=0) != 0)
        if tl.max(mask.to(tl.int32)) == 0:
            return

    for slot in tl.static_range(MAX_HITS):
        dst = offs * MAX_HITS + slot
        tl.store(out_obb_valid + dst, 0, mask=mask)
        tl.store(out_obb_idx + dst, -1, mask=mask)
        tl.store(out_obb_norm + dst * 3 + 0, 0.0, mask=mask)
        tl.store(out_obb_norm + dst * 3 + 1, 0.0, mask=mask)
        tl.store(out_obb_norm + dst * 3 + 2, 0.0, mask=mask)

    px64 = tl.load(pos + offs * 3 + 0, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + offs * 3 + 0, mask=mask, other=0.0)
    py64 = tl.load(pos + offs * 3 + 1, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + offs * 3 + 1, mask=mask, other=0.0)
    pz64 = tl.load(pos + offs * 3 + 2, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo + offs * 3 + 2, mask=mask, other=0.0)
    rx = tl.load(right + offs * 3 + 0, mask=mask, other=1.0)
    ry = tl.load(right + offs * 3 + 1, mask=mask, other=0.0)
    rz = tl.load(right + offs * 3 + 2, mask=mask, other=0.0)
    fx = tl.load(fwd + offs * 3 + 0, mask=mask, other=0.0)
    fy = tl.load(fwd + offs * 3 + 1, mask=mask, other=0.0)
    fz = tl.load(fwd + offs * 3 + 2, mask=mask, other=1.0)
    ux = tl.load(up + offs * 3 + 0, mask=mask, other=0.0)
    uy = tl.load(up + offs * 3 + 1, mask=mask, other=1.0)
    uz = tl.load(up + offs * 3 + 2, mask=mask, other=0.0)

    voff = tl.load(obb_voff)
    hx = tl.load(obb_hx)
    hy = tl.load(obb_hy)
    hz = tl.load(obb_hz)

    bcx = _add_f64_f32(px64, mul(ux, voff))
    bcy = _add_f64_f32(py64, mul(uy, voff))
    bcz = _add_f64_f32(pz64, mul(uz, voff))

    # orientedBoxBounds (collision-geometry.ts lines 170-202)
    center_x = bcx
    center_y = -bcz
    center_z = bcy
    xX, xY, xZ = rx, -fx, ux
    yX, yY, yZ = -rz, fz, -uz
    zX, zY, zZ = ry, -fy, uy

    b0 = _obb_xform(xX, xY, xZ, -hx, -hy, -hz, center_x)
    b1 = _obb_xform(yX, yY, yZ, -hx, -hy, -hz, center_y)
    b2 = _obb_xform(zX, zY, zZ, -hx, -hy, -hz, center_z)
    b3 = b0
    b4 = b1
    b5 = b2
    for corner in tl.static_range(1, 8):
        cx_c = hx if (corner & 4) != 0 else -hx
        cy_c = hy if (corner & 2) != 0 else -hy
        cz_c = hz if (corner & 1) != 0 else -hz
        wx = _obb_xform(xX, xY, xZ, cx_c, cy_c, cz_c, center_x)
        wy = _obb_xform(yX, yY, yZ, cx_c, cy_c, cz_c, center_y)
        wz = _obb_xform(zX, zY, zZ, cx_c, cy_c, cz_c, center_z)
        b0 = tl.where(b0 > wx, wx, b0)
        b1 = tl.where(b1 > wy, wy, b1)
        b2 = tl.where(b2 > wz, wz, b2)
        b3 = tl.where(wx > b3, wx, b3)
        b4 = tl.where(wy > b4, wy, b4)
        b5 = tl.where(wz > b5, wz, b5)

    x0 = mul(b0, 0.25).to(tl.int32)
    x1 = mul(b3, 0.25).to(tl.int32)
    y0 = mul(b1, 0.25).to(tl.int32)
    y1 = mul(b4, 0.25).to(tl.int32)
    span_x = tl.where(mask, x1 - x0 + 1, 1)
    span_y = tl.where(mask, y1 - y0 + 1, 0)
    nc = span_x * span_y
    over = mask & (nc > MAX_CELLS)
    if tl.max(over.to(tl.int32)) > 0:
        tl.atomic_max(overflow, 1)

    nhits = tl.zeros((BLOCK,), tl.int32)
    max_nc = tl.minimum(tl.max(nc), MAX_CELLS)
    for k in range(MAX_CELLS):
        if k < max_nc:
            active = mask & (k < nc)
            kx = k % span_x
            ky = k // span_x
            cx = x0 + kx
            cy = y0 + ky
            inside = active & (cx >= gx0) & (cx < gx0 + gw) & (cy >= gy0) & (cy < gy0 + gh)
            cell = (cy - gy0) * gw + (cx - gx0)
            start = tl.load(grid_off + cell, mask=inside, other=0)
            end = tl.load(grid_off + cell + 1, mask=inside, other=0)
            cnt = end - start
            ctoo = inside & (cnt > K)
            if tl.max(ctoo.to(tl.int32)) > 0:
                tl.atomic_max(overflow, 1)
            max_cnt = tl.minimum(tl.max(tl.where(inside, cnt, 0)), K)
            for s in range(K):
                if s < max_cnt:
                    cand = inside & (s < cnt)
                    tri_i = tl.load(grid_items + start + s, mask=cand, other=NTRI)
                    tmax_y = tl.load(tri_maxy + tri_i, mask=cand, other=-1e30)
                    tmin_y = tl.load(tri_miny + tri_i, mask=cand, other=1e30)
                    y_ok = cand & (~(tmax_y < b2)) & (~(b5 < tmin_y))
                    if tl.max(y_ok.to(tl.int32)) > 0:
                        ax = sub(tl.load(tri_a + tri_i * 3 + 0, mask=y_ok, other=0.0), bcx)
                        ay = sub(tl.load(tri_a + tri_i * 3 + 1, mask=y_ok, other=0.0), bcy)
                        az = sub(-tl.load(tri_a + tri_i * 3 + 2, mask=y_ok, other=0.0), -bcz)
                        bx = sub(tl.load(tri_b + tri_i * 3 + 0, mask=y_ok, other=0.0), bcx)
                        by = sub(tl.load(tri_b + tri_i * 3 + 1, mask=y_ok, other=0.0), bcy)
                        bz = sub(-tl.load(tri_b + tri_i * 3 + 2, mask=y_ok, other=0.0), -bcz)
                        cxv = sub(tl.load(tri_c + tri_i * 3 + 0, mask=y_ok, other=0.0), bcx)
                        cyv = sub(tl.load(tri_c + tri_i * 3 + 1, mask=y_ok, other=0.0), bcy)
                        czv = sub(-tl.load(tri_c + tri_i * 3 + 2, mask=y_ok, other=0.0), -bcz)

                        axp = _obb_proj0(ax, az, ay, rx, ry, rz)
                        ayp = _obb_proj1(ax, az, ay, fx, fy, fz)
                        azp = _obb_proj0(ax, az, ay, ux, uy, uz)
                        bxp = _obb_proj0(bx, bz, by, rx, ry, rz)
                        byp = _obb_proj1(bx, bz, by, fx, fy, fz)
                        bzp = _obb_proj0(bx, bz, by, ux, uy, uz)
                        cxp = _obb_proj0(cxv, czv, cyv, rx, ry, rz)
                        cyp = _obb_proj1(cxv, czv, cyv, fx, fy, fz)
                        czp = _obb_proj0(cxv, czv, cyv, ux, uy, uz)

                        abx = sub(bxp, axp)
                        aby = sub(byp, ayp)
                        abz = sub(bzp, azp)
                        bc_x = sub(cxp, bxp)
                        bc_y = sub(cyp, byp)
                        bc_z = sub(czp, bzp)
                        cax = sub(axp, cxp)
                        cay = sub(ayp, cyp)
                        caz = sub(azp, czp)

                        sep = (_obb_edge_x(aby, abz, ayp, azp, cyp, czp, hy, hz)
                               | _obb_edge_y(abx, abz, axp, azp, cxp, czp, hx, hz)
                               | _obb_edge_z(abx, aby, bxp, byp, cxp, cyp, hx, hy)
                               | _obb_edge_x(bc_y, bc_z, ayp, azp, cyp, czp, hy, hz)
                               | _obb_edge_y(bc_x, bc_z, axp, azp, cxp, czp, hx, hz)
                               | _obb_edge_z(bc_x, bc_y, axp, ayp, bxp, byp, hx, hy)
                               | _obb_edge_x(cay, caz, ayp, azp, byp, bzp, hy, hz)
                               | _obb_edge_y(cax, caz, axp, azp, bxp, bzp, hx, hz)
                               | _obb_edge_z(cax, cay, bxp, byp, cxp, cyp, hx, hy))
                        sep = sep | (tl.minimum(tl.minimum(axp, bxp), cxp) > hx)
                        sep = sep | ((-hx) > tl.maximum(tl.maximum(axp, bxp), cxp))
                        sep = sep | (tl.minimum(tl.minimum(ayp, byp), cyp) > hy)
                        sep = sep | ((-hy) > tl.maximum(tl.maximum(ayp, byp), cyp))
                        sep = sep | (tl.minimum(tl.minimum(azp, bzp), czp) > hz)
                        sep = sep | ((-hz) > tl.maximum(tl.maximum(azp, bzp), czp))

                        nx = sub(mul(aby, bc_z), mul(abz, bc_y))
                        ny = sub(mul(abz, bc_x), mul(abx, bc_z))
                        nz = sub(mul(abx, bc_y), mul(aby, bc_x))
                        plane = -_dot3_xyz(nx, ny, nz, axp, ayp, azp)
                        nrx = tl.where(nx > 0.0, -hx, hx)
                        nry = tl.where(ny > 0.0, -hy, hy)
                        nrz = tl.where(nz > 0.0, -hz, hz)
                        front = add(_dot3_xyz(nx, ny, nz, nrx, nry, nrz), plane)
                        back = add(_dot3_xyz(nx, ny, nz, -nrx, -nry, -nrz), plane)
                        hit = y_ok & (~sep) & (~(front > 0.0)) & (back >= 0.0)

                        if tl.max(hit.to(tl.int32)) > 0:
                            dup = tl.zeros((BLOCK,), tl.int1)
                            for slot in tl.static_range(MAX_HITS):
                                prev_i = tl.load(out_obb_idx + offs * MAX_HITS + slot,
                                                 mask=hit, other=-1)
                                dup = dup | ((slot < nhits) & (prev_i == tri_i))
                            add_hit = hit & (~dup)
                            too_many = add_hit & (nhits >= MAX_HITS)
                            if tl.max(too_many.to(tl.int32)) > 0:
                                tl.atomic_max(overflow, 1)
                            store_ok = add_hit & (nhits < MAX_HITS)
                            tnx = tl.load(tri_normal + tri_i * 3 + 0, mask=store_ok, other=0.0)
                            tny = tl.load(tri_normal + tri_i * 3 + 1, mask=store_ok, other=0.0)
                            tnz = tl.load(tri_normal + tri_i * 3 + 2, mask=store_ok, other=0.0)
                            dst = offs * MAX_HITS + nhits
                            tl.store(out_obb_idx + dst, tri_i, mask=store_ok)
                            tl.store(out_obb_valid + dst, 1, mask=store_ok)
                            tl.store(out_obb_norm + dst * 3 + 0, tnx, mask=store_ok)
                            tl.store(out_obb_norm + dst * 3 + 1, tny, mask=store_ok)
                            tl.store(out_obb_norm + dst * 3 + 2, tnz, mask=store_ok)
                            nhits = tl.where(store_ok, nhits + 1, nhits)


# ---------------------------------------------------------------------------
# Payload assembly & packed host readback
# ---------------------------------------------------------------------------


@triton.jit
def build_payload_kernel(
    main_o, main_m, main_frac, main_idx,
    extra_frac, extra_idx, rec_frac, rec_idx,
    tri_normal, tri_surface, tri_factor, tri_rail, tri_aux, tri_rc,
    kmh,
    mr_match, hw_match, mr_valid, mr_norm, hw_valid, hw_norm,
    w_valid, w_point, w_normal, w_surface, w_road_factor,
    w_rail, w_obs, w_aux, w_sv, w_rc,
    rec_valid, rec_hit, grounded,
    n, STRIDE: tl.constexpr, REC_STRIDE: tl.constexpr,
    HAS_SPECIAL: tl.constexpr, HAS_CONSUMERS: tl.constexpr, BLOCK: tl.constexpr,
    env_active_ptr=None, HAS_ACTIVE: tl.constexpr = False,
):
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = e < n
    if HAS_ACTIVE:
        # V19.3 active_mask: never touch persistent `grounded` (or payload) of frozen envs
        m = m & (tl.load(env_active_ptr + e, mask=m, other=0) != 0)
        if tl.max(m.to(tl.int32)) == 0:
            return
    base = e * MAIN_RAYS

    if HAS_SPECIAL:
        f0 = tl.load(main_frac + base + 0, mask=m, other=float("inf"))
        i0 = tl.load(main_idx + base + 0, mask=m, other=-1)
        f1 = tl.load(main_frac + base + 1, mask=m, other=float("inf"))
        i1 = tl.load(main_idx + base + 1, mask=m, other=-1)
        v0 = m & (f0 < float("inf")) & (i0 >= 0)
        v1 = m & (f1 < float("inf")) & (i1 >= 0)
        s0 = tl.load(tri_surface + i0, mask=v0, other=9)
        s1 = tl.load(tri_surface + i1, mask=v1, other=9)
        mr = v0 & (s0 == SURFACE_MR)
        hw = (~mr) & v1 & (s1 == SURFACE_HW)
        tl.store(mr_match + e, tl.where(mr, 1, 0), mask=m)
        tl.store(hw_match + e, tl.where(hw, 1, 0), mask=m)
    else:
        mr = tl.zeros((BLOCK,), tl.int1)
        hw = tl.zeros((BLOCK,), tl.int1)
        tl.store(mr_match + e, 0, mask=m)
        tl.store(hw_match + e, 0, mask=m)

    contacts = tl.zeros((BLOCK,), tl.int32)
    for w in tl.static_range(4):
        fw = tl.load(main_frac + base + 2 + w, mask=m, other=float("inf"))
        iw = tl.load(main_idx + base + 2 + w, mask=m, other=-1)
        ok = m & (fw < float("inf")) & (iw >= 0)
        contacts += tl.where(ok, 1, 0)
        ox = tl.load(main_o + (base + 2 + w) * 3 + 0, mask=m, other=0.0)
        oy = tl.load(main_o + (base + 2 + w) * 3 + 1, mask=m, other=0.0)
        oz = tl.load(main_o + (base + 2 + w) * 3 + 2, mask=m, other=0.0)
        mx = tl.load(main_m + (base + 2 + w) * 3 + 0, mask=m, other=0.0)
        my = tl.load(main_m + (base + 2 + w) * 3 + 1, mask=m, other=0.0)
        mz = tl.load(main_m + (base + 2 + w) * 3 + 2, mask=m, other=0.0)
        px = add(ox, mul(mx, fw))
        py = add(oy, mul(my, fw))
        pz = add(oz, mul(mz, fw))
        nx = tl.load(tri_normal + iw * 3 + 0, mask=ok, other=0.0)
        ny = tl.load(tri_normal + iw * 3 + 1, mask=ok, other=0.0)
        nz = tl.load(tri_normal + iw * 3 + 2, mask=ok, other=0.0)
        surf = tl.load(tri_surface + iw, mask=ok, other=9)
        fact = tl.load(tri_factor + iw, mask=ok, other=1.0)
        rail = tl.load(tri_rail + iw, mask=ok, other=0)
        ax_x = tl.load(tri_aux + iw * 3 + 0, mask=ok, other=0.0)
        ax_y = tl.load(tri_aux + iw * 3 + 1, mask=ok, other=1.0)
        ax_z = tl.load(tri_aux + iw * 3 + 2, mask=ok, other=0.0)
        tl.store(w_valid + e * 4 + w, tl.where(ok, 1, 0), mask=m)
        tl.store(w_point + (e * 4 + w) * 3 + 0, tl.where(ok, px, 0.0), mask=m)
        tl.store(w_point + (e * 4 + w) * 3 + 1, tl.where(ok, py, 0.0), mask=m)
        tl.store(w_point + (e * 4 + w) * 3 + 2, tl.where(ok, pz, 0.0), mask=m)
        tl.store(w_normal + (e * 4 + w) * 3 + 0, nx, mask=m)
        tl.store(w_normal + (e * 4 + w) * 3 + 1, ny, mask=m)
        tl.store(w_normal + (e * 4 + w) * 3 + 2, nz, mask=m)
        tl.store(w_surface + e * 4 + w, surf, mask=m)
        tl.store(w_road_factor + e * 4 + w, fact, mask=m)
        tl.store(w_rail + e * 4 + w, rail, mask=m)
        tl.store(w_obs + e * 4 + w, 0, mask=m)
        tl.store(w_aux + (e * 4 + w) * 3 + 0, ax_x, mask=m)
        tl.store(w_aux + (e * 4 + w) * 3 + 1, ax_y, mask=m)
        tl.store(w_aux + (e * 4 + w) * 3 + 2, ax_z, mask=m)
        tl.store(w_sv + (e * 4 + w) * 3 + 0, 0.0, mask=m)
        tl.store(w_sv + (e * 4 + w) * 3 + 1, 0.0, mask=m)
        tl.store(w_sv + (e * 4 + w) * 3 + 2, 0.0, mask=m)
        if HAS_CONSUMERS:
            rc_v = tl.load(tri_rc + iw, mask=ok, other=0)
            tl.store(w_rc + e * 4 + w, rc_v, mask=m)

    if HAS_SPECIAL:
        speed = tl.load(kmh + e, mask=m, other=0.0)
        count = tl.where(speed <= 50.0, 25,
                 tl.where(speed <= 100.0, 18,
                 tl.where(speed <= 180.0, 14, 10)))
        for s in tl.static_range(25):
            take = m & mr & (s < count)
            fr = tl.load(extra_frac + e * STRIDE + s, mask=take, other=float("inf"))
            ix = tl.load(extra_idx + e * STRIDE + s, mask=take, other=-1)
            ok = take & (fr < float("inf")) & (ix >= 0)
            tl.store(mr_valid + e * 25 + s, tl.where(ok, 1, 0), mask=m)
            tl.store(mr_norm + (e * 25 + s) * 3 + 0,
                     tl.load(tri_normal + ix * 3 + 0, mask=ok, other=0.0), mask=m)
            tl.store(mr_norm + (e * 25 + s) * 3 + 1,
                     tl.load(tri_normal + ix * 3 + 1, mask=ok, other=0.0), mask=m)
            tl.store(mr_norm + (e * 25 + s) * 3 + 2,
                     tl.load(tri_normal + ix * 3 + 2, mask=ok, other=0.0), mask=m)

            take = m & hw & (s < count)
            fr = tl.load(extra_frac + e * STRIDE + 25 + s, mask=take, other=float("inf"))
            ix = tl.load(extra_idx + e * STRIDE + 25 + s, mask=take, other=-1)
            ok = take & (fr < float("inf")) & (ix >= 0)
            tl.store(hw_valid + e * 25 + s, tl.where(ok, 1, 0), mask=m)
            tl.store(hw_norm + (e * 25 + s) * 3 + 0,
                     tl.load(tri_normal + ix * 3 + 0, mask=ok, other=0.0), mask=m)
            tl.store(hw_norm + (e * 25 + s) * 3 + 1,
                     tl.load(tri_normal + ix * 3 + 1, mask=ok, other=0.0), mask=m)
            tl.store(hw_norm + (e * 25 + s) * 3 + 2,
                     tl.load(tri_normal + ix * 3 + 2, mask=ok, other=0.0), mask=m)

    rec_ok = m & (contacts > 0) & (contacts < 4)
    for w in tl.static_range(4):
        hit = tl.load(main_frac + base + 2 + w, mask=m, other=float("inf"))
        hidx = tl.load(main_idx + base + 2 + w, mask=m, other=-1)
        wheel_ok = m & (hit < float("inf")) & (hidx >= 0)
        take = rec_ok & (~wheel_ok)
        fr = tl.load(rec_frac + e * REC_STRIDE + w, mask=take, other=float("inf"))
        ix = tl.load(rec_idx + e * REC_STRIDE + w, mask=take, other=-1)
        ok = take & (fr < float("inf")) & (ix >= 0)
        tl.store(rec_valid + e * 4 + w, tl.where(take, 1, 0), mask=m)
        tl.store(rec_hit + e * 4 + w, tl.where(ok, 1, 0), mask=m)

    tl.store(grounded + e, tl.where(contacts > 0, 1.0, 0.0), mask=m)


@triton.jit
def pack_live_env_kernel(
    pos, vel, ang, right, fwd, up, normals, comp, delta, hit,
    avg_n, sv, aux, grounded, obstacle, rail, surface,
    n_pack, f_pack, gravity, special_n, staged_f, staged_t, extra,
    overflow, out, envs, BLOCK: tl.constexpr,
):
    """SoA-aware packed readback for N environments (n_pack is (90, envs), f_pack is (34, envs))."""
    e = tl.program_id(0)
    lane = tl.arange(0, BLOCK)
    m3 = lane < 3
    m4 = lane < 4
    m12 = lane < 12
    m34 = lane < 34
    m90 = lane < 90
    m1 = lane < 1
    base = e * 195

    tl.store(out + base + 0 + lane,
             tl.load(pos + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 3 + lane,
             tl.load(vel + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 6 + lane,
             tl.load(ang + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 9 + lane,
             tl.load(right + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 12 + lane,
             tl.load(fwd + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 15 + lane,
             tl.load(up + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 18 + lane,
             tl.load(normals + e * 12 + lane, mask=m12, other=0.0), mask=m12)
    tl.store(out + base + 30 + lane,
             tl.load(comp + e * 4 + lane, mask=m4, other=0.0), mask=m4)
    tl.store(out + base + 34 + lane,
             tl.load(delta + e * 4 + lane, mask=m4, other=0.0), mask=m4)
    tl.store(out + base + 38 + lane,
             tl.load(hit + e * 4 + lane, mask=m4, other=0.0), mask=m4)
    tl.store(out + base + 42 + lane,
             tl.load(avg_n + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 45 + lane,
             tl.load(sv + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 48 + lane,
             tl.load(aux + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 51 + lane,
             tl.load(grounded + e + lane, mask=m1, other=0.0), mask=m1)
    tl.store(out + base + 52 + lane,
             tl.load(obstacle + e + lane, mask=m1, other=0.0), mask=m1)
    tl.store(out + base + 53 + lane,
             tl.load(rail + e + lane, mask=m1, other=0.0), mask=m1)
    tl.store(out + base + 54 + lane,
             tl.load(surface + e + lane, mask=m1, other=0).to(tl.float32), mask=m1)
    tl.store(out + base + 55 + lane,
             tl.load(n_pack + lane * envs + e, mask=m90, other=0.0), mask=m90)
    tl.store(out + base + 145 + lane,
             tl.load(f_pack + lane * envs + e, mask=m34, other=0.0), mask=m34)
    tl.store(out + base + 179 + lane,
             tl.load(gravity + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 182 + lane,
             tl.load(special_n + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 185 + lane,
             tl.load(staged_f + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 188 + lane,
             tl.load(staged_t + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + base + 191 + lane,
             tl.load(extra + e * 3 + lane, mask=m3, other=0.0), mask=m3)
    ov = tl.load(overflow).to(tl.float32) if e == 0 else 0.0
    tl.store(out + base + 194, ov)


# ---------------------------------------------------------------------------
# Multi-block physics substep stages (arbitrary envs, 1..8192+)
# ---------------------------------------------------------------------------


@triton.jit
def live_timer_kernel(
    seconds, state_remaining, physics_state, b44, b50,
    n, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    dt = tl.load(seconds + i, mask=m, other=0.0)
    ms = tl.floor(add(mul(dt, 1000.0), 0.5))
    remaining = tl.load(state_remaining + i, mask=m, other=0.0)
    state = tl.load(physics_state + i, mask=m, other=0.0)
    idle = remaining <= 0.0
    state = tl.where(idle & (state != 0.0) & (state != 2.0), 0.0, state)
    remaining = tl.where(idle, remaining, tl.maximum(0.0, sub(remaining, ms)))
    state = tl.where((~idle) & (remaining == 0.0), 0.0, state)

    b50_v = tl.load(b50 + i, mask=m, other=0.0)
    b50_v = tl.where(b50_v > 0.0, tl.maximum(0.0, sub(b50_v, dt)), b50_v)
    b44_v = tl.load(b44 + i, mask=m, other=0.0)
    drift = (b44_v > 0.0) | (state == 2.0)
    b44_v = tl.where(drift, sub(b44_v, dt), b44_v)
    expired = drift & (b44_v <= 0.0)
    b44_v = tl.where(expired, 0.0, b44_v)
    state = tl.where(expired & (state == 2.0), 0.0, state)

    tl.store(state_remaining + i, remaining, mask=m)
    tl.store(physics_state + i, state, mask=m)
    tl.store(b44 + i, b44_v, mask=m)
    tl.store(b50 + i, b50_v, mask=m)


@triton.jit
def live_pre_kernel(
    pos, pos_lo, right, forward, up, vel, vel_lo,
    staged_force, staged_torque,
    old_compression,
    visual_mode, cached_kmh,
    prev_contact, prev_landing, prev_shock, prev_free_latch,
    prev_gravity, prev_special_normal,
    mr_match, hw_match,
    mr_valid, mr_normal, hw_valid, hw_normal,
    wheel_valid, wheel_point, wheel_normal, wheel_surface, wheel_road_factor,
    wheel_rail, wheel_obstacle, wheel_aux, wheel_sv, wheel_rc,
    out_force, out_torque,
    out_speed_forward, out_speed_right, out_speed_up, out_speed_body,
    out_mr, out_hw,
    out_grounded, out_hit, out_normals, out_delta,
    out_average_normal, out_surface_velocity, out_aux,
    out_surface, out_road_factor, out_rail, out_rail_id, out_obstacle, out_rc,
    out_contact_rising,
    n, HAS_SPECIAL: tl.constexpr, HAS_CONSUMERS: tl.constexpr, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    px64 = tl.load(pos + i * 3 + 0, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 0, mask=m, other=0.0)
    py64 = tl.load(pos + i * 3 + 1, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 1, mask=m, other=0.0)
    pz64 = tl.load(pos + i * 3 + 2, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 2, mask=m, other=0.0)
    rx = tl.load(right + i * 3 + 0, mask=m, other=1.0)
    ry = tl.load(right + i * 3 + 1, mask=m, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=m, other=0.0)
    fx = tl.load(forward + i * 3 + 0, mask=m, other=0.0)
    fy = tl.load(forward + i * 3 + 1, mask=m, other=0.0)
    fz = tl.load(forward + i * 3 + 2, mask=m, other=1.0)
    bx = tl.load(up + i * 3 + 0, mask=m, other=0.0)
    by = tl.load(up + i * 3 + 1, mask=m, other=1.0)
    bz = tl.load(up + i * 3 + 2, mask=m, other=0.0)
    vx64 = tl.load(vel + i * 3 + 0, mask=m, other=0.0).to(tl.float64) + tl.load(vel_lo + i * 3 + 0, mask=m, other=0.0)
    vy64 = tl.load(vel + i * 3 + 1, mask=m, other=0.0).to(tl.float64) + tl.load(vel_lo + i * 3 + 1, mask=m, other=0.0)
    vz64 = tl.load(vel + i * 3 + 2, mask=m, other=0.0).to(tl.float64) + tl.load(vel_lo + i * 3 + 2, mask=m, other=0.0)

    sfx = tl.load(staged_force + i * 3 + 0, mask=m, other=0.0)
    sfy = tl.load(staged_force + i * 3 + 1, mask=m, other=0.0)
    sfz = tl.load(staged_force + i * 3 + 2, mask=m, other=0.0)
    stx = tl.load(staged_torque + i * 3 + 0, mask=m, other=0.0)
    sty = tl.load(staged_torque + i * 3 + 1, mask=m, other=0.0)
    stz = tl.load(staged_torque + i * 3 + 2, mask=m, other=0.0)
    tl.store(staged_force + i * 3 + 0, 0.0, mask=m)
    tl.store(staged_force + i * 3 + 1, 0.0, mask=m)
    tl.store(staged_force + i * 3 + 2, 0.0, mask=m)
    tl.store(staged_torque + i * 3 + 0, 0.0, mask=m)
    tl.store(staged_torque + i * 3 + 1, 0.0, mask=m)
    tl.store(staged_torque + i * 3 + 2, 0.0, mask=m)

    zero = tl.zeros((BLOCK,), tl.float32)
    neg_zero = mul(zero, tl.full((BLOCK,), -1.0, tl.float32))

    if HAS_SPECIAL:
        mr = tl.load(mr_match + i, mask=m, other=0) != 0
        hw_hit = tl.load(hw_match + i, mask=m, other=0) != 0
        hw = (~mr) & hw_hit
        special = mr | hw

        gravity_x = tl.where(mr, tl.load(prev_gravity + i * 3 + 0, mask=m, other=0.0), zero)
        gravity_y = tl.where(mr, tl.load(prev_gravity + i * 3 + 1, mask=m, other=0.0),
                             tl.full((BLOCK,), -58.80000305175781, tl.float32))
        gravity_z = tl.where(mr, tl.load(prev_gravity + i * 3 + 2, mask=m, other=0.0), neg_zero)

        snx = tl.where(special, 0.0, tl.load(prev_special_normal + i * 3 + 0, mask=m, other=0.0))
        sny = tl.where(special, 0.0, tl.load(prev_special_normal + i * 3 + 1, mask=m, other=0.0))
        snz = tl.where(special, neg_zero, tl.load(prev_special_normal + i * 3 + 2, mask=m, other=0.0))

        speed = tl.load(cached_kmh + i, mask=m, other=0.0)
        samples = tl.where(speed <= 50.0, 25,
                  tl.where(speed <= 100.0, 18,
                  tl.where(speed <= 180.0, 14, 10)))
        sum_x = zero
        sum_y = zero
        sum_z = zero
        hits = tl.zeros((BLOCK,), tl.int32)
        for sample in tl.static_range(25):
            take = sample < samples
            use_mr = m & mr & take & (tl.load(mr_valid + i * 25 + sample, mask=m, other=0) != 0)
            use_hw = m & hw & take & (tl.load(hw_valid + i * 25 + sample, mask=m, other=0) != 0)
            use = use_mr | use_hw
            nx = tl.where(use_mr, tl.load(mr_normal + (i * 25 + sample) * 3 + 0, mask=use_mr, other=0.0),
                 tl.where(use_hw, tl.load(hw_normal + (i * 25 + sample) * 3 + 0, mask=use_hw, other=0.0), 0.0))
            ny = tl.where(use_mr, tl.load(mr_normal + (i * 25 + sample) * 3 + 1, mask=use_mr, other=0.0),
                 tl.where(use_hw, tl.load(hw_normal + (i * 25 + sample) * 3 + 1, mask=use_hw, other=0.0), 0.0))
            nz = tl.where(use_mr, tl.load(mr_normal + (i * 25 + sample) * 3 + 2, mask=use_mr, other=0.0),
                 tl.where(use_hw, tl.load(hw_normal + (i * 25 + sample) * 3 + 2, mask=use_hw, other=0.0), 0.0))
            sum_x = add(sum_x, nx)
            sum_y = add(sum_y, ny)
            sum_z = add(sum_z, nz)
            hits = hits + tl.where(use, 1, 0)

        divisor = tl.maximum(hits.to(tl.float32), 1.0)
        any_hit = hits != 0
        snx = tl.where(special & any_hit, div(sum_x, divisor), snx)
        sny = tl.where(special & any_hit, div(sum_y, divisor), sny)
        snz = tl.where(special & any_hit, div(sum_z, divisor), snz)

        bx = tl.where(special & any_hit, snx, bx)
        by = tl.where(special & any_hit, sny, by)
        bz = tl.where(special & any_hit, snz, bz)
        nfx, nfy, nfz = _cross3(rx, ry, rz, bx, by, bz)
        fx = tl.where(special & any_hit, nfx, fx)
        fy = tl.where(special & any_hit, nfy, fy)
        fz = tl.where(special & any_hit, nfz, fz)
        nrx, nry, nrz = _cross3(bx, by, bz, fx, fy, fz)
        nrx, nry, nrz = _normalize3_xzy(nrx, nry, nrz)
        rx = tl.where(hw & any_hit, nrx, rx)
        ry = tl.where(hw & any_hit, nry, ry)
        rz = tl.where(hw & any_hit, nrz, rz)

        road_x = mul(mul(snx, -9.800000190734863), 6.0)
        road_y = mul(mul(sny, -9.800000190734863), 6.0)
        road_z = mul(mul(snz, -9.800000190734863), 6.0)
        use_road = special & any_hit
        gravity_x = tl.where(use_road, road_x, gravity_x)
        gravity_y = tl.where(use_road, road_y, gravity_y)
        gravity_z = tl.where(use_road, road_z, gravity_z)

        tl.store(right + i * 3 + 0, rx, mask=m)
        tl.store(right + i * 3 + 1, ry, mask=m)
        tl.store(right + i * 3 + 2, rz, mask=m)
        tl.store(forward + i * 3 + 0, fx, mask=m)
        tl.store(forward + i * 3 + 1, fy, mask=m)
        tl.store(forward + i * 3 + 2, fz, mask=m)
        tl.store(up + i * 3 + 0, bx, mask=m)
        tl.store(up + i * 3 + 1, by, mask=m)
        tl.store(up + i * 3 + 2, bz, mask=m)
        tl.store(prev_special_normal + i * 3 + 0, snx, mask=m)
        tl.store(prev_special_normal + i * 3 + 1, sny, mask=m)
        tl.store(prev_special_normal + i * 3 + 2, snz, mask=m)
    else:
        mr = tl.zeros((BLOCK,), tl.int1)
        hw = tl.zeros((BLOCK,), tl.int1)
        special = tl.zeros((BLOCK,), tl.int1)
        gravity_x = zero
        gravity_y = tl.full((BLOCK,), -58.80000305175781, tl.float32)
        gravity_z = neg_zero

    tl.store(prev_gravity + i * 3 + 0, gravity_x, mask=m)
    tl.store(prev_gravity + i * 3 + 1, gravity_y, mask=m)
    tl.store(prev_gravity + i * 3 + 2, gravity_z, mask=m)

    speed_forward = add(add(_mul_f64_f32(vx64, fx), _mul_f64_f32(vz64, fz)), _mul_f64_f32(vy64, fy))
    speed_right = add(add(_mul_f64_f32(vx64, rx), _mul_f64_f32(vz64, rz)), _mul_f64_f32(vy64, ry))
    speed_up = add(add(_mul_f64_f32(vx64, bx), _mul_f64_f32(vz64, bz)), _mul_f64_f32(vy64, by))
    speed_body = sqrt(add(add(_sq_f64_f32(vx64), _sq_f64_f32(vz64)), _sq_f64_f32(vy64)))

    was_working = (tl.load(prev_contact + i, mask=m, other=0.0) != 0.0) | special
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
    mode1 = tl.load(visual_mode + i, mask=m, other=0) == 1

    for wheel in tl.static_range(4):
        idx = i * 4 + wheel
        valid = m & (tl.load(wheel_valid + idx, mask=m, other=0) != 0)
        old = tl.load(old_compression + idx, mask=m, other=0.0)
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
        delta = tl.where(valid, sub(compression, old), 0.0)
        tl.store(out_hit + idx, tl.where(valid, 1.0, 0.0), mask=m)
        tl.store(out_normals + idx * 3 + 0, tl.where(valid, nx, 0.0), mask=m)
        tl.store(out_normals + idx * 3 + 1, tl.where(valid, ny, 0.0), mask=m)
        tl.store(out_normals + idx * 3 + 2, tl.where(valid, nz, 0.0), mask=m)
        tl.store(old_compression + idx, compression, mask=m)
        tl.store(out_delta + idx, delta, mask=m)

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
    landing = (tl.load(prev_landing + i, mask=m, other=0.0) != 0.0) | rising
    shock = (tl.load(prev_shock + i, mask=m, other=0.0) != 0.0) | rising
    free_latch = tl.load(prev_free_latch + i, mask=m, other=0.0) != 0.0
    free_latch = tl.where(contacts > 2, tl.zeros((BLOCK,), tl.int1), free_latch)

    tl.store(out_force + i * 3 + 0, sfx, mask=m)
    tl.store(out_force + i * 3 + 1, sfy, mask=m)
    tl.store(out_force + i * 3 + 2, sfz, mask=m)
    tl.store(out_torque + i * 3 + 0, stx, mask=m)
    tl.store(out_torque + i * 3 + 1, sty, mask=m)
    tl.store(out_torque + i * 3 + 2, stz, mask=m)
    tl.store(out_speed_forward + i, speed_forward, mask=m)
    tl.store(out_speed_right + i, speed_right, mask=m)
    tl.store(out_speed_up + i, speed_up, mask=m)
    tl.store(out_speed_body + i, speed_body, mask=m)
    tl.store(prev_contact + i, tl.where(grounded | special, 1.0, 0.0), mask=m)
    tl.store(out_mr + i, tl.where(mr, 1.0, 0.0), mask=m)
    tl.store(out_hw + i, tl.where(hw, 1.0, 0.0), mask=m)
    tl.store(out_grounded + i, tl.where(grounded, 1.0, 0.0), mask=m)
    tl.store(out_average_normal + i * 3 + 0, avg_nx, mask=m)
    tl.store(out_average_normal + i * 3 + 1, avg_ny, mask=m)
    tl.store(out_average_normal + i * 3 + 2, avg_nz, mask=m)
    tl.store(out_surface_velocity + i * 3 + 0, svx, mask=m)
    tl.store(out_surface_velocity + i * 3 + 1, svy, mask=m)
    tl.store(out_surface_velocity + i * 3 + 2, svz, mask=m)
    tl.store(out_aux + i * 3 + 0, aux_x, mask=m)
    tl.store(out_aux + i * 3 + 1, aux_y, mask=m)
    tl.store(out_aux + i * 3 + 2, aux_z, mask=m)
    tl.store(out_surface + i, surface_out, mask=m)
    if HAS_CONSUMERS:
        tl.store(out_rc + i, rc_out, mask=m)
    tl.store(out_road_factor + i, road_factor_out, mask=m)
    tl.store(out_rail + i, tl.where(rail_out, 1.0, 0.0), mask=m)
    tl.store(out_rail_id + i, rail_id, mask=m)
    tl.store(out_obstacle + i, tl.where(obstacle_out, 1.0, 0.0), mask=m)
    tl.store(out_contact_rising + i, tl.where(rising, 1.0, 0.0), mask=m)
    tl.store(prev_landing + i, tl.where(landing, 1.0, 0.0), mask=m)
    tl.store(prev_shock + i, tl.where(shock, 1.0, 0.0), mask=m)
    tl.store(prev_free_latch + i, tl.where(free_latch, 1.0, 0.0), mask=m)


@triton.jit
def live_post_pre_kernel(
    grounded, mr, hw, full3d, rail, motion_mode, rail_delay, rail_reset, surface_code,
    delayed_drift, drift_decay, local_forward,
    active_drift, one_drift, trigger_phase, drift_tail, steering_env,
    special_normal, force_base, live_accel, drive_scale,
    n, GRIP_MODE: tl.constexpr = False, BLOCK: tl.constexpr = 256,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    grounded_m = tl.load(grounded + i, mask=m, other=0.0) != 0.0
    mr_m = tl.load(mr + i, mask=m, other=0.0) != 0.0
    hw_m = tl.load(hw + i, mask=m, other=0.0) != 0.0
    full = tl.load(full3d + i, mask=m, other=0) != 0
    active = grounded_m | mr_m | hw_m

    mode = tl.load(motion_mode + i, mask=m, other=0.0)
    rail_m = tl.load(rail + i, mask=m, other=0.0) != 0.0
    capture = (mode == 0.0) & rail_m
    mode = tl.where(capture, 1.0, mode)
    old_delay = tl.load(rail_delay + i, mask=m, other=0.0)
    delay = tl.where(capture, 0.009999999776482582, old_delay)
    old_reset = tl.load(rail_reset + i, mask=m, other=0.0) != 0.0
    reset = old_reset | (tl.load(surface_code + i, mask=m, other=0) == 7)

    delayed = tl.load(delayed_drift + i, mask=m, other=0.0) != 0.0
    can_arm_delayed = (not GRIP_MODE) & active & (~full) & delayed
    armed = can_arm_delayed & (tl.load(drift_decay + i, mask=m, other=0.0) <= 0.0)
    cleared = (~active) & (~full)
    drift = tl.where(cleared, tl.zeros((BLOCK,), tl.int1),
            tl.where(armed, tl.full((BLOCK,), 1, tl.int1),
                     tl.load(active_drift + i, mask=m, other=0.0) != 0.0))
    trigger = tl.where(cleared, tl.zeros((BLOCK,), tl.int1),
              tl.where(armed, tl.full((BLOCK,), 1, tl.int1),
                       tl.load(trigger_phase + i, mask=m, other=0.0) != 0.0))
    tail = tl.where(armed, tl.load(local_forward + i, mask=m, other=0.0) > 0.0,
                    tl.load(drift_tail + i, mask=m, other=0.0) != 0.0)
    one = tl.where(cleared, tl.zeros((BLOCK,), tl.int1),
                   tl.load(one_drift + i, mask=m, other=0.0) != 0.0)
    env = tl.where(cleared, 0.0, tl.load(steering_env + i, mask=m, other=0.0))

    nx = tl.load(special_normal + i * 3 + 0, mask=m, other=0.0)
    ny = tl.load(special_normal + i * 3 + 1, mask=m, other=0.0)
    nz = tl.load(special_normal + i * 3 + 2, mask=m, other=0.0)
    factor = mul(mul(tl.load(live_accel + i, mask=m, other=0.0),
                     tl.load(drive_scale + i, mask=m, other=0.0)), 1.5)
    hover = hw_m & (~grounded_m) & (~full)
    fx = tl.load(force_base + i * 3 + 0, mask=m, other=0.0)
    fy = tl.load(force_base + i * 3 + 1, mask=m, other=0.0)
    fz = tl.load(force_base + i * 3 + 2, mask=m, other=0.0)
    fx = tl.where(hover, add(fx, mul(mul(nx, -10.0), factor)), fx)
    fy = tl.where(hover, add(fy, mul(mul(ny, -10.0), factor)), fy)
    fz = tl.where(hover, add(fz, mul(mul(nz, -10.0), factor)), fz)

    tl.store(motion_mode + i, mode, mask=m)
    tl.store(rail_delay + i, delay, mask=m)
    tl.store(rail_reset + i, tl.where(reset, 1.0, 0.0), mask=m)
    tl.store(delayed_drift + i, tl.where(can_arm_delayed, 0.0,
                                         tl.where(delayed, 1.0, 0.0)), mask=m)
    tl.store(active_drift + i, tl.where(drift, 1.0, 0.0), mask=m)
    tl.store(trigger_phase + i, tl.where(trigger, 1.0, 0.0), mask=m)
    tl.store(drift_tail + i, tl.where(tail, 1.0, 0.0), mask=m)
    tl.store(one_drift + i, tl.where(one, 1.0, 0.0), mask=m)
    tl.store(steering_env + i, env, mask=m)
    tl.store(force_base + i * 3 + 0, fx, mask=m)
    tl.store(force_base + i * 3 + 1, fy, mask=m)
    tl.store(force_base + i * 3 + 2, fz, mask=m)


@triton.jit
def live_suspension_air_kernel(
    force, torque, right, forward, up, ang,
    grounded, mr, hw, full3d,
    hit, comp, delta, normals,
    spring, pos_damp, neg_damp, half_w, half_l,
    gravity, gravity_divisor, free_latch, motion_mode, mass, seconds,
    n, BLOCK: tl.constexpr,
):
    """Fused apply_suspension (grounded/special) + apply_airborne (airborne)."""
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    fx = tl.load(force + i * 3 + 0, mask=m, other=0.0)
    fy = tl.load(force + i * 3 + 1, mask=m, other=0.0)
    fz = tl.load(force + i * 3 + 2, mask=m, other=0.0)
    tx = tl.load(torque + i * 3 + 0, mask=m, other=0.0)
    ty = tl.load(torque + i * 3 + 1, mask=m, other=0.0)
    tz = tl.load(torque + i * 3 + 2, mask=m, other=0.0)
    ux = tl.load(up + i * 3 + 0, mask=m, other=0.0)
    uy = tl.load(up + i * 3 + 1, mask=m, other=1.0)
    uz = tl.load(up + i * 3 + 2, mask=m, other=0.0)

    grounded_m = tl.load(grounded + i, mask=m, other=0.0) != 0.0
    mr_m = tl.load(mr + i, mask=m, other=0.0) != 0.0
    hw_m = tl.load(hw + i, mask=m, other=0.0) != 0.0
    full = tl.load(full3d + i, mask=m, other=0) != 0
    active = grounded_m | mr_m | hw_m

    mass_v = tl.load(mass + i, mask=m, other=1.0)
    gx = tl.load(gravity + i * 3 + 0, mask=m, other=0.0)
    gy = tl.load(gravity + i * 3 + 1, mask=m, other=0.0)
    gz = tl.load(gravity + i * 3 + 2, mask=m, other=0.0)

    # ---- suspension branch (active & ~full) ----
    wfx, wfy, wfz = fx, -fz, fy
    wtx, wty, wtz = tx, -tz, ty
    wux, wuy, wuz = ux, -uz, uy
    sp = tl.load(spring + i, mask=m, other=0.0)
    pd = tl.load(pos_damp + i, mask=m, other=0.0)
    nd = tl.load(neg_damp + i, mask=m, other=0.0)
    s = tl.load(seconds + i, mask=m, other=0.002)
    hw_val = tl.load(half_w + i, mask=m, other=0.0)
    hl_val = tl.load(half_l + i, mask=m, other=0.0)

    for wheel in tl.static_range(4):
        base = i * 4 + wheel
        d_val = tl.load(delta + base, mask=m, other=0.0)
        raw = add(mul(sp, tl.load(comp + base, mask=m, other=0.0)),
                  mul(div(d_val, s), tl.where(d_val > 0.0, pd, nd)))
        spring_force = tl.where(tl.load(hit + base, mask=m, other=0.0) != 0.0, raw, 0.0)

        nb = i * 12 + wheel * 3
        nx = tl.load(normals + nb + 0, mask=m, other=0.0)
        ny = tl.load(normals + nb + 1, mask=m, other=0.0)
        nz = tl.load(normals + nb + 2, mask=m, other=0.0)
        dot = add(add(mul(nx, wux), mul(-nz, wuy)), mul(ny, wuz))
        vertical = tl.where(spring_force > 0.0, mul(dot, spring_force), 0.0)

        wfx = add(wfx, mul(wux, vertical))
        wfy = add(wfy, mul(wuy, vertical))
        wfz = add(wfz, mul(wuz, vertical))

        side = 1.0 - 2.0 * (wheel % 2)
        front = 1.0 - 2.0 * (wheel // 2)
        ox = mul(hw_val, side)
        oy = mul(-hl_val, front)
        cx = sub(mul(oy, vertical), mul(0.0, 0.0))
        cy = sub(mul(0.0, 0.0), mul(ox, vertical))
        wtx = add(wtx, mul(cx, 0.10000000149011612))
        wty = add(wty, mul(cy, 0.10000000149011612))

    wfx = add(wfx, mul(gx, mass_v))
    wfy = add(wfy, mul(-gz, mass_v))
    wfz = add(wfz, mul(gy, mass_v))
    susp_fx, susp_fy, susp_fz = wfx, wfz, -wfy
    susp_tx, susp_ty, susp_tz = wtx, wtz, -wty

    # ---- airborne branch (~active & ~full) ----
    gdiv = tl.load(gravity_divisor + i, mask=m, other=1.0)
    air_fx = add(fx, div(mul(gx, mass_v), gdiv))
    air_fy = add(fy, div(mul(gy, mass_v), gdiv))
    air_fz = add(fz, div(mul(gz, mass_v), gdiv))
    ax = tl.load(ang + i * 3 + 0, mask=m, other=0.0)
    ay = tl.load(ang + i * 3 + 1, mask=m, other=0.0)
    az = tl.load(ang + i * 3 + 2, mask=m, other=0.0)
    air_tx = sub(tx, mul(ax, 30.0))
    air_ty = sub(ty, mul(ay, 30.0))
    air_tz = sub(tz, mul(az, 30.0))
    free = (tl.load(free_latch + i, mask=m, other=0.0) != 0.0) \
        | (tl.load(motion_mode + i, mask=m, other=0.0) == 4.0) \
        | (tl.load(motion_mode + i, mask=m, other=0.0) == 6.0)
    ry = tl.load(right + i * 3 + 1, mask=m, other=0.0)
    fwy = tl.load(forward + i * 3 + 1, mask=m, other=0.0)
    corr_z = mul(sub(1.0, uy), tl.where(ry > 0.0, 90.0, -90.0))
    air_tz = tl.where(free & (uy < 0.5), sub(air_tz, corr_z), air_tz)
    air_tx = tl.where(free & (fwy > 0.5), add(air_tx, mul(add(fwy, 1.0), 90.0)),
             tl.where(free & (fwy < -0.5), sub(air_tx, mul(sub(1.0, fwy), 90.0)), air_tx))

    out_fx = tl.where(full, fx, tl.where(active, susp_fx, air_fx))
    out_fy = tl.where(full, fy, tl.where(active, susp_fy, air_fy))
    out_fz = tl.where(full, fz, tl.where(active, susp_fz, air_fz))
    out_tx = tl.where(full, tx, tl.where(active, susp_tx, air_tx))
    out_ty = tl.where(full, ty, tl.where(active, susp_ty, air_ty))
    out_tz = tl.where(full, tz, tl.where(active, susp_tz, air_tz))

    tl.store(force + i * 3 + 0, out_fx, mask=m)
    tl.store(force + i * 3 + 1, out_fy, mask=m)
    tl.store(force + i * 3 + 2, out_fz, mask=m)
    tl.store(torque + i * 3 + 0, out_tx, mask=m)
    tl.store(torque + i * 3 + 1, out_ty, mask=m)
    tl.store(torque + i * 3 + 2, out_tz, mask=m)


@triton.jit
def live_longitudinal_kernel(
    force, avg_normal, special_normal, right, forward, body_up, vel, vel_lo,
    fwd_in, rev_in, live_accel, drive_scale, physics_state, anim_slot,
    fwd_speed, right_speed, body_speed, cached_kmh, mass_g, draft,
    reverse_acc, race_locked, press_prot, drive_suppressed, mr, hw, grounded, full3d,
    instant, one_drift, active_drift,
    start_accel, trans_accel, boost_accel, drift_mul, dual_mul, inst_factor,
    wall_min_bound, escape_force, backward_accel, grip_brake, slip_brake, use_transform,
    seconds, n, GRIP_MODE: tl.constexpr = False, BLOCK: tl.constexpr = 256,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    grounded_m = tl.load(grounded + i, mask=m, other=0.0) != 0.0
    mr_m = tl.load(mr + i, mask=m, other=0.0) != 0.0
    hw_m = tl.load(hw + i, mask=m, other=0.0) != 0.0
    full = tl.load(full3d + i, mask=m, other=0) != 0
    suppressed = tl.load(drive_suppressed + i, mask=m, other=0.0) != 0.0
    write = m & (grounded_m | mr_m | hw_m) & (~full) & (~suppressed)

    fx = tl.load(force + i * 3 + 0, mask=write, other=0.0)
    fy = tl.load(force + i * 3 + 1, mask=write, other=0.0)
    fz = tl.load(force + i * 3 + 2, mask=write, other=0.0)
    vx = tl.load(vel + i * 3 + 0, mask=write, other=0.0)
    vy = tl.load(vel + i * 3 + 1, mask=write, other=0.0)
    vz = tl.load(vel + i * 3 + 2, mask=write, other=0.0)
    vx64 = vx.to(tl.float64) + tl.load(vel_lo + i * 3 + 0, mask=write, other=0.0)
    vy64 = vy.to(tl.float64) + tl.load(vel_lo + i * 3 + 1, mask=write, other=0.0)
    vz64 = vz.to(tl.float64) + tl.load(vel_lo + i * 3 + 2, mask=write, other=0.0)

    anx = tl.load(avg_normal + i * 3 + 0, mask=write, other=0.0)
    any_ = tl.load(avg_normal + i * 3 + 1, mask=write, other=1.0)
    anz = tl.load(avg_normal + i * 3 + 2, mask=write, other=0.0)
    rx = tl.load(right + i * 3 + 0, mask=write, other=1.0)
    ry = tl.load(right + i * 3 + 1, mask=write, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=write, other=0.0)
    ffx = tl.load(forward + i * 3 + 0, mask=write, other=0.0)
    ffy = tl.load(forward + i * 3 + 1, mask=write, other=0.0)
    ffz = tl.load(forward + i * 3 + 2, mask=write, other=1.0)
    upx = tl.load(body_up + i * 3 + 0, mask=write, other=0.0)
    upy = tl.load(body_up + i * 3 + 1, mask=write, other=1.0)
    upz = tl.load(body_up + i * 3 + 2, mask=write, other=0.0)

    lv = -rz
    rv = -anz
    fax_road = sub(mul(lv, any_), mul(ry, rv))
    fax_vert = sub(mul(ry, anx), mul(rx, any_))
    fay_road = sub(mul(rx, rv), mul(lv, anx))
    faz_road = -fax_vert

    hw_hover = hw_m & (~grounded_m)
    snx = tl.load(special_normal + i * 3 + 0, mask=write, other=0.0)
    sny = tl.load(special_normal + i * 3 + 1, mask=write, other=0.0)
    snz = tl.load(special_normal + i * 3 + 2, mask=write, other=0.0)
    fax = tl.where(hw_hover, mul(snx, -10.0), fax_road)
    fay = tl.where(hw_hover, mul(sny, -10.0), fay_road)
    faz = tl.where(hw_hover, mul(snz, -10.0), faz_road)

    locked = (tl.load(race_locked + i, mask=write, other=0.0) != 0.0) \
        | (tl.load(press_prot + i, mask=write, other=0.0) != 0.0)
    fwd_input = tl.load(fwd_in + i, mask=write, other=0.0)
    rev_input = tl.load(rev_in + i, mask=write, other=0.0)
    drive = (fwd_input > 0.0) & (~locked)

    ps = tl.load(physics_state + i, mask=write, other=0.0)
    anim = tl.load(anim_slot + i, mask=write, other=0.0)
    in_boost = (ps >= 1.0) & (ps <= 11.0)
    transform = (ps != 2.0) & ((anim == 2.0) | (anim == 4.0) | (anim == 5.0) | (anim == 6.0))
    use_tb = (tl.load(use_transform + i, mask=write, other=0.0) != 0.0) & transform
    booster = tl.where(in_boost, tl.where(use_tb, tl.load(trans_accel + i, mask=write, other=1.0),
                                          tl.load(boost_accel + i, mask=write, other=1.0)), 1.0)
    if not GRIP_MODE:
        booster = tl.where(ps == 2.0, mul(booster, tl.load(drift_mul + i, mask=write, other=1.0)), booster)
    booster = mul(booster, tl.load(draft + i, mask=write, other=1.0))
    booster = tl.where(ps == 10.0, mul(booster, tl.load(dual_mul + i, mask=write, other=1.0)), booster)

    inst_f = tl.load(inst_factor + i, mask=write, other=1.0)
    inst = tl.where(tl.load(wall_min_bound + i, mask=write, other=0.0)
                    > tl.load(cached_kmh + i, mask=write, other=0.0),
                    mul(inst_f, 2.0), inst_f)
    booster = tl.where(tl.load(instant + i, mask=write, other=0.0) != 0.0, mul(booster, inst), booster)

    drive_force = mul(tl.load(live_accel + i, mask=write, other=0.0),
                      tl.load(drive_scale + i, mask=write, other=0.0))
    drive_force = tl.where(ps == 1.0, tl.load(start_accel + i, mask=write, other=0.0), drive_force)
    one_d = tl.load(one_drift + i, mask=write, other=0.0) != 0.0
    drive_force = tl.where(one_d, tl.load(escape_force + i, mask=write, other=0.0), drive_force)
    dx = mul(mul(mul(fax, drive_force), fwd_input), booster)
    dy = mul(mul(mul(fay, drive_force), fwd_input), booster)
    dz = mul(mul(mul(faz, drive_force), fwd_input), booster)
    dfx = add(fx, dx)
    dfy = add(fy, dy)
    dfz = add(fz, dz)

    fspeed = tl.load(fwd_speed + i, mask=write, other=0.0)
    drifting = (tl.load(active_drift + i, mask=write, other=0.0) != 0.0) | one_d
    body_spd = tl.load(body_speed + i, mask=write, other=0.0)
    recovery = tl.where(drifting, body_spd, tl.minimum(5.0, body_spd))
    recovery = tl.where(fspeed < 0.0, recovery, 0.0)
    mg = tl.load(mass_g + i, mask=write, other=0.0)
    dfx = add(dfx, mul(mul(ffx, recovery), mg))
    dfy = add(dfy, mul(mul(ffy, recovery), mg))
    dfz = add(dfz, mul(mul(ffz, recovery), mg))

    rev_acc = tl.load(reverse_acc + i, mask=write, other=0.0)
    s = tl.load(seconds + i, mask=write, other=0.002)
    wants_brake = (rev_input > 0.0) | locked
    braking = wants_brake
    slow = fspeed < 0.5
    rev_acc = tl.where(wants_brake & slow, add(rev_acc, s), rev_acc)
    rev_acc = tl.where(wants_brake & slow & (fspeed < -0.5), 1.0, rev_acc)
    reverse_ready = rev_acc > 0.2
    can_reverse = reverse_ready & wants_brake & slow & (~locked)
    rforce = -mul(tl.load(backward_accel + i, mask=write, other=0.0),
                  tl.load(drive_scale + i, mask=write, other=0.0))
    rfx = mul(mul(fax, rforce), rev_input)
    rfy = mul(mul(fay, rforce), rev_input)
    rfz = mul(mul(faz, rforce), rev_input)
    bfx = tl.where(can_reverse, add(fx, rfx), fx)
    bfy = tl.where(can_reverse, add(fy, rfy), fy)
    bfz = tl.where(can_reverse, add(fz, rfz), fz)
    braking = tl.where(can_reverse, False, braking)

    right_spd = tl.load(right_speed + i, mask=write, other=0.0)
    clear = braking & slow & (((~reverse_ready) & (tl.abs(right_spd) < 0.2))
                              | (reverse_ready & locked & (fspeed >= -0.5)))
    braking = tl.where(clear, False, braking)
    cvx = tl.where(clear, 0.0, vx)
    cvy = tl.where(clear, 0.0, vy)
    cvz = tl.where(clear, 0.0, vz)
    cvx64 = tl.where(clear, 0.0, vx64)
    cvy64 = tl.where(clear, 0.0, vy64)
    cvz64 = tl.where(clear, 0.0, vz64)

    coast = (~wants_brake) & (fspeed >= -0.5) & (fspeed <= 0.5)
    rev_acc = tl.where(coast, add(rev_acc, s), rev_acc)

    mag = sqrt(add(add(_sq_f64_f32(cvx64), _sq_f64_f32(cvz64)), _sq_f64_f32(cvy64)))
    tx = tl.where(mag > 0.0, _div_f64_f32(cvx64, mag), 1.0)
    ty = tl.where(mag > 0.0, _div_f64_f32(cvy64, mag), 1.0)
    tz = tl.where(mag > 0.0, _div_f64_f32(cvz64, mag), 1.0)
    updot = add(add(mul(tx, upx), mul(tz, upz)), mul(ty, upy))
    tx = sub(tx, mul(upx, updot))
    ty = sub(ty, mul(upy, updot))
    tz = sub(tz, mul(upz, updot))
    fdot2 = add(add(mul(tx, fax), mul(tz, faz)), mul(ty, fay))
    brake_force = tl.where(fdot2 > 0.800000011920929,
                           tl.load(grip_brake + i, mask=write, other=0.0),
                           tl.load(slip_brake + i, mask=write, other=0.0))
    bfx = tl.where(braking, sub(bfx, mul(tx, brake_force)), bfx)
    bfy = tl.where(braking, sub(bfy, mul(ty, brake_force)), bfy)
    bfz = tl.where(braking, sub(bfz, mul(tz, brake_force)), bfz)

    tl.store(force + i * 3 + 0, tl.where(drive, dfx, bfx), mask=write)
    tl.store(force + i * 3 + 1, tl.where(drive, dfy, bfy), mask=write)
    tl.store(force + i * 3 + 2, tl.where(drive, dfz, bfz), mask=write)
    tl.store(reverse_acc + i, tl.where(drive, 0.0, rev_acc), mask=write)
    tl.store(vel + i * 3 + 0, tl.where(drive, vx, cvx), mask=write)
    tl.store(vel + i * 3 + 1, tl.where(drive, vy, cvy), mask=write)
    tl.store(vel + i * 3 + 2, tl.where(drive, vz, cvz), mask=write)
    clear_lo = write & (~drive) & clear
    tl.store(vel_lo + i * 3 + 0, 0.0, mask=clear_lo)
    tl.store(vel_lo + i * 3 + 1, 0.0, mask=clear_lo)
    tl.store(vel_lo + i * 3 + 2, 0.0, mask=clear_lo)


@triton.jit
def live_steering_kernel(
    force, torque, right, forward, ang,
    sec, raw_steer, inverted, forward_in, surface_code,
    grounded, mr, hw, full3d,
    fspeed, rspeed, body_speed, gravity_force,
    steer_exp_scale, catchup_steer_scale,
    steering_env, steering_angle, one_drift, active_drift, tire_transient,
    forward_one_shot, b44, b50, physics_state, state_remaining_ms,
    trigger_phase, trigger_timer, gauge_window, gauge_elapsed,
    pending_gauge, committed_gauge, last_committed_pending, team_gauge_charge,
    drift_decay, trigger_raw_steer, tire_env, tire_env_rate, road_transient,
    drift_tail_latch, drive_suppressed, now_ms, moto_ts_ms, moto_torque, moto_number,
    max_steer_deg, steer_constraint, front_grip_factor, rear_grip_factor,
    drift_trig_factor, drift_trig_time, drift_slip_factor,
    drift_lean_factor, steer_lean_factor, corner_draw_factor,
    drift_max_gauge, motorcycle,
    n, TEAM_BOOSTER: tl.constexpr = False, GRIP_MODE: tl.constexpr = False, BLOCK: tl.constexpr = 256,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    grounded_m = tl.load(grounded + i, mask=m, other=0.0) != 0.0
    mr_m = tl.load(mr + i, mask=m, other=0.0) != 0.0
    hw_m = tl.load(hw + i, mask=m, other=0.0) != 0.0
    full = tl.load(full3d + i, mask=m, other=0) != 0
    suppressed = tl.load(drive_suppressed + i, mask=m, other=0.0) != 0.0
    write = m & (~suppressed) & (grounded_m | mr_m | hw_m) & (~full)

    fx = tl.load(force + i * 3 + 0, mask=write, other=0.0)
    fy = tl.load(force + i * 3 + 1, mask=write, other=0.0)
    fz = tl.load(force + i * 3 + 2, mask=write, other=0.0)
    tx = tl.load(torque + i * 3 + 0, mask=write, other=0.0)
    ty = tl.load(torque + i * 3 + 1, mask=write, other=0.0)
    tz = tl.load(torque + i * 3 + 2, mask=write, other=0.0)
    rx = tl.load(right + i * 3 + 0, mask=write, other=1.0)
    ry = tl.load(right + i * 3 + 1, mask=write, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=write, other=0.0)
    fwx = tl.load(forward + i * 3 + 0, mask=write, other=0.0)
    fwy = tl.load(forward + i * 3 + 1, mask=write, other=0.0)
    fwz = tl.load(forward + i * 3 + 2, mask=write, other=1.0)
    ang_y = tl.load(ang + i * 3 + 1, mask=write, other=0.0)

    s = tl.load(sec + i, mask=write, other=0.002)
    fs = tl.load(fspeed + i, mask=write, other=0.0)
    ls = tl.load(rspeed + i, mask=write, other=0.0)
    gravity = tl.load(gravity_force + i, mask=write, other=0.0)
    motorcycle_ = tl.load(motorcycle + i, mask=write, other=0.0) != 0.0

    gs = sqrt(add(mul(fs, fs), mul(ls, ls)))
    direction = tl.where(fs > 0.0, 1.0, -1.0)
    raw = tl.load(raw_steer + i, mask=write, other=0.0)
    steer = mul(raw, tl.where(tl.load(inverted + i, mask=write, other=0.0) != 0.0, -1.0, 1.0))
    max_steer = div(mul(3.141592025756836, tl.load(max_steer_deg + i, mask=write, other=0.0)), 180.0)
    angle = mul(steer, max_steer)
    constraint = div(fs, tl.load(steer_constraint + i, mask=write, other=1.0))
    constraint = mul(constraint, tl.load(steer_exp_scale + i, mask=write, other=1.0))
    constraint = mul(constraint, tl.load(catchup_steer_scale + i, mask=write, other=1.0))
    constraint = tl.abs(constraint)
    angle = mul(exp64(mul(constraint, -1.0)), angle)

    env = tl.load(steering_env + i, mask=write, other=0.0)
    env_clip = (tl.load(forward_in + i, mask=write, other=0.0) != 0.0) \
        & (mul(env, angle) > 0.0) & (tl.abs(env) < tl.abs(angle))
    angle = tl.where(env_clip, env, angle)
    env = tl.where(env_clip, env, angle)

    one0 = tl.load(one_drift + i, mask=write, other=0.0)
    active0 = tl.load(active_drift + i, mask=write, other=0.0)
    drifting_at_entry = (active0 != 0.0) | (one0 != 0.0)
    one = tl.zeros((BLOCK,), tl.int1)
    active = active0 != 0.0
    trigger = tl.load(trigger_phase + i, mask=write, other=0.0) != 0.0
    surf_c = tl.load(surface_code + i, mask=write, other=0)
    road_now = tl.where(surf_c == 3, 1.0, tl.where(surf_c == 4, 2.0, 0.0))
    b44_now = tl.load(b44 + i, mask=write, other=0.0)
    b50_now = tl.load(b50 + i, mask=write, other=0.0)
    physics_now = tl.load(physics_state + i, mask=write, other=0.0)
    state_remaining_now = tl.load(state_remaining_ms + i, mask=write, other=0.0)

    ground_high = gs > 5.0
    front_yaw = div(mul(ang_y, 0.5), gs)
    rear_yaw = front_yaw
    lateral_ratio = div(ls, gs)
    tt_init = tl.load(tire_transient + i, mask=write, other=0.0)
    transient = tl.minimum(mul(tl.abs(tt_init), 2.0), 0.9900000095367432)
    denom = add(mul(0.9000000357627869, transient), 1.1399999856948853)
    lateral_ratio = tl.where(motorcycle_, div(lateral_ratio, denom), lateral_ratio)

    special = (road_now > 0.0) & (tl.load(forward_one_shot + i, mask=write, other=0.0) != 0.0)
    drop = (not GRIP_MODE) & special & (tl.abs(lateral_ratio) > 0.6000000238418579) & (~(b44_now > 0.0))
    road_now = tl.where(drop, 0.0, road_now)
    b50_now = tl.where(drop, 0.0, b50_now)
    b44_now = tl.where(drop, 0.5, b44_now)
    physics_now = tl.where(drop, 2.0, physics_now)
    state_remaining_now = tl.where(drop, 0.0, state_remaining_now)

    one = one | ((active0 == 0.0) & (~trigger) & (tl.abs(ls) > mul(tl.abs(fs), 1.2))
                 & (gs > 15.0))

    in_trigger = ground_high & trigger
    tire_env_now = tl.load(tire_env + i, mask=write, other=0.0)
    tire_env_rate_now = tl.load(tire_env_rate + i, mask=write, other=0.0)
    drift_decay_now = tl.load(drift_decay + i, mask=write, other=0.0)
    trigger_timer_now = tl.load(trigger_timer + i, mask=write, other=0.0)
    trigger_raw_now = tl.load(trigger_raw_steer + i, mask=write, other=0.0)
    gauge_window_now = tl.load(gauge_window + i, mask=write, other=0.0) != 0.0
    gauge_elapsed_now = tl.load(gauge_elapsed + i, mask=write, other=0.0)
    pending_now = tl.load(pending_gauge + i, mask=write, other=0.0)
    committed_now = tl.load(committed_gauge + i, mask=write, other=0.0)
    last_pending_now = tl.load(last_committed_pending + i, mask=write, other=0.0)
    road_transient_now = tl.load(road_transient + i, mask=write, other=0.0)
    drift_tail_now = tl.load(drift_tail_latch + i, mask=write, other=0.0) != 0.0
    moto_ts_now = tl.load(moto_ts_ms + i, mask=write, other=0)
    moto_torque_now = tl.load(moto_torque + i, mask=write, other=0.0)

    grip_front = tl.zeros((BLOCK,), tl.float32)
    grip_rear = tl.zeros((BLOCK,), tl.float32)
    lean = tl.zeros((BLOCK,), tl.float32)

    fg_factor = tl.load(front_grip_factor + i, mask=write, other=0.0)
    rg_factor = tl.load(rear_grip_factor + i, mask=write, other=0.0)
    ds_factor = tl.load(drift_slip_factor + i, mask=write, other=0.0)

    tire_env_now = tl.where(in_trigger, 0.0, tire_env_now)
    tire_env_rate_now = tl.where(in_trigger, 0.0, tire_env_rate_now)
    grip_front = tl.where(in_trigger, 0.0, grip_front)
    # CN client product order (see client/src/driving/steering-tires.ts, commit a691a527).
    trig_rear = mul(mul(mul(gravity, -1.0), fg_factor),
                    mul(tl.load(drift_trig_factor + i, mask=write, other=0.0),
                        mul(steer, max_steer)))
    trig_rear = tl.where(motorcycle_, mul(trig_rear, 1.0800000429153442), trig_rear)
    grip_rear = tl.where(in_trigger, trig_rear, grip_rear)

    timer_active = trigger_timer_now > 0.0
    dec_timer = sub(trigger_timer_now, s)
    expired = timer_active & (~(dec_timer > 0.0))
    trigger_timer_now = tl.where(in_trigger & timer_active, dec_timer, trigger_timer_now)
    trigger_timer_now = tl.where(in_trigger & expired, 0.0, trigger_timer_now)
    trigger = tl.where(in_trigger & expired, False, trigger)
    start_window = in_trigger & expired & (~gauge_window_now)
    gauge_window_now = tl.where(start_window, True, gauge_window_now)
    gauge_elapsed_now = tl.where(start_window, 0.0, gauge_elapsed_now)
    pending_now = tl.where(start_window, 0.0, pending_now)
    start_trigger = in_trigger & (~timer_active)
    trig_time_c = tl.load(drift_trig_time + i, mask=write, other=0.0)
    trigger_timer_now = tl.where(start_trigger, trig_time_c, trigger_timer_now)
    drift_decay_now = tl.where(start_trigger, mul(trig_time_c, 2.0), drift_decay_now)
    trigger_raw_now = tl.where(start_trigger, raw, trigger_raw_now)
    tire_transient_now = tt_init
    mt = (in_trigger & timer_active
          & (tl.abs(tire_transient_now) < 0.6599999666213989) & motorcycle_)
    tire_transient_now = tl.where(
        mt, add(tire_transient_now, mul(0.0020000000949949026, trigger_raw_now)),
        tire_transient_now)

    decay_group = ground_high & (~in_trigger) & (
        active | (drift_decay_now > 0.0) | one | (road_transient_now > 0.0))
    now_i = tl.load(now_ms + i, mask=write, other=0)
    moto_ts_now = tl.where(decay_group, now_i, moto_ts_now)

    dirt = road_now == 1.0
    dirt_active = decay_group & dirt & active
    sf = div(gs, 120.0)
    blend = tl.minimum(mul(sf, sf), 1.0)
    te = add(mul(mul(sub(1.0, tire_env_now), 1e-6), blend), tire_env_now)
    ter = add(mul(mul(sub(1.0, tire_env_rate_now), 5e-3), 1.0), tire_env_rate_now)
    tire_env_now = tl.where(dirt_active, te, tire_env_now)
    tire_env_rate_now = tl.where(dirt_active, ter, tire_env_rate_now)
    scale = sub(1.0, tire_env_rate_now)
    fx = tl.where(dirt_active, mul(fx, scale), fx)
    fy = tl.where(dirt_active, mul(fy, scale), fy)
    fz = tl.where(dirt_active, mul(fz, scale), fz)
    tire_env_now = tl.where(dirt_active & (tire_env_now > 1.0), 1.0, tire_env_now)

    angle_dirt = mul(mul(steer, max_steer), 1.0)
    front_factor = add(fg_factor, 0.0)
    rear_factor = sub(add(rg_factor, 0.0), tire_env_rate_now)
    dfront = mul(mul(gravity, front_factor),
                 sub(sub(mul(angle_dirt, direction), lateral_ratio), front_yaw))
    drear = mul(mul(gravity, rear_factor), add(mul(lateral_ratio, -1.0), rear_yaw))
    dfront = mul(mul(ds_factor, tire_env_now), dfront)
    drear = mul(mul(ds_factor, tire_env_now), drear)
    grip_front = tl.where(dirt_active, dfront, grip_front)
    grip_rear = tl.where(dirt_active, drear, grip_rear)

    dirt_idle = decay_group & dirt & (~active)
    te2 = add(mul(sub(1.0, tire_env_now), 1e-3), tire_env_now)
    tire_env_now = tl.where(dirt_idle, te2, tire_env_now)
    tire_env_rate_now = tl.where(dirt_idle, 0.0, tire_env_rate_now)
    angle_dirt2 = mul(angle, 1.0)
    dfront2 = mul(mul(gravity, add(fg_factor, 0.0)),
                  sub(sub(mul(angle_dirt2, direction), lateral_ratio), front_yaw))
    drear2 = mul(mul(gravity, add(rg_factor, 0.0)),
                 add(mul(lateral_ratio, -1.0), rear_yaw))
    dfront2 = mul(mul(ds_factor, 1.0), dfront2)
    drear2 = mul(mul(ds_factor, 1.0), drear2)
    grip_front = tl.where(dirt_idle, dfront2, grip_front)
    grip_rear = tl.where(dirt_idle, drear2, grip_rear)
    road_transient_now = tl.where(
        dirt_active | dirt_idle, tl.maximum(sub(road_transient_now, s), 0.0),
        road_transient_now)

    active_other = decay_group & (~dirt) & active
    v1 = tl.where(road_now == 0.0, 0.0, -2.0)
    v2 = tl.where(road_now == 0.0, 0.0, -2.0)
    afront = mul(mul(gravity, add(fg_factor, v1)),
                 sub(sub(mul(mul(steer, max_steer), direction), lateral_ratio), front_yaw))
    arear = mul(mul(gravity, add(rg_factor, v2)),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    afront = mul(mul(ds_factor, 1.0), afront)
    arear = mul(mul(ds_factor, 1.0), arear)
    grip_front = tl.where(active_other, afront, grip_front)
    grip_rear = tl.where(active_other, arear, grip_rear)

    plain_drift = decay_group & (~dirt) & (~active)
    pfront = mul(mul(gravity, fg_factor),
                 sub(sub(mul(angle, direction), lateral_ratio), front_yaw))
    prear = mul(mul(gravity, rg_factor),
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
                        tl.load(drift_lean_factor + i, mask=write, other=0.0)), lean)
    lean = tl.where(decay_group & (~(tl.load(body_speed + i, mask=write, other=0.0) > 10.0)),
                    mul(lean, 0.5), lean)
    lean = tl.where(decay_group & motorcycle_, mul(lean, -0.3499999940395355), lean)
    moto_torque_now = tl.where(decay_group & motorcycle_, tl.abs(lean), moto_torque_now)
    drift_decay_now = tl.where(
        decay_group, tl.maximum(sub(drift_decay_now, s), 0.0), drift_decay_now)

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
    rfront = mul(mul(gravity, fg_factor),
                 sub(sub(mul(surface_angle, direction), lateral_ratio), front_yaw))
    rrear = mul(mul(gravity, rg_factor),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    rfront = mul(mul(ds_factor, road_mult), rfront)
    rrear = mul(mul(ds_factor, road_mult), rrear)
    grip_front = tl.where(ord_dirt | ord_slip, rfront, grip_front)
    grip_rear = tl.where(ord_dirt | ord_slip, rrear, grip_rear)

    ofront = mul(mul(gravity, fg_factor),
                 sub(sub(mul(angle, direction), lateral_ratio), front_yaw))
    orear = mul(mul(gravity, rg_factor),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    grip_front = tl.where(ordinary & (road_now == 0.0), ofront, grip_front)
    grip_rear = tl.where(ordinary & (road_now == 0.0), orear, grip_rear)
    lean = tl.where(ordinary,
                    mul(mul(add(grip_front, grip_rear), -1.0),
                        tl.load(steer_lean_factor + i, mask=write, other=0.0)), lean)
    elapsed = (now_i - moto_ts_now) & 4294967295
    lean = tl.where(ordinary & motorcycle_,
                    tl.where(elapsed > 700, mul(lean, -4.0), 0.0), lean)
    moto_torque_now = tl.where(ordinary & motorcycle_, 0.0, moto_torque_now)

    low = ~ground_high
    tt = tt_init
    tt = tl.where(low & (tt > 0.0), tl.maximum(sub(tt, 0.004), 0.0), tt)
    tt = tl.where(low & (tt < 0.0), tl.minimum(add(tt, 0.004), 0.0), tt)
    tire_transient_now = tl.where(low, tt, tire_transient_now)
    active = tl.where(low, False, active)
    trigger_timer_now = tl.where(low, 0.0, trigger_timer_now)
    drift_decay_now = tl.where(low, 0.0, drift_decay_now)
    trigger = tl.where(low, False, trigger)
    drift_tail_now = tl.where(low, False, drift_tail_now)
    moto_torque_now = tl.where(low & motorcycle_, 0.0, moto_torque_now)
    front_yaw_low = div(mul(ang_y, 0.5), 5.0)
    rear_yaw_low = front_yaw_low
    lr_low = div(ls, 5.0)
    near_stop = tl.where(gs < 0.5, 0.0, mul(angle, direction))
    lfront = mul(mul(gravity, fg_factor),
                 sub(sub(near_stop, lr_low), front_yaw_low))
    lrear = mul(mul(gravity, rg_factor),
                add(mul(lr_low, -1.0), rear_yaw_low))
    grip_front = tl.where(low, lfront, grip_front)
    grip_rear = tl.where(low, lrear, grip_rear)

    commit = gauge_window_now & (low | ordinary)
    if TEAM_BOOSTER:
        tg_chg_now = tl.load(team_gauge_charge + i, mask=write, other=0.0)
        tg_chg_now = tl.where(commit & (pending_now > 0.0), pending_now, tg_chg_now)
        tl.store(team_gauge_charge + i, tg_chg_now, mask=write)
    charge = add(committed_now, pending_now)
    cap = tl.load(drift_max_gauge + i, mask=write, other=1.0)
    new_committed = tl.where(charge < cap, charge, cap)
    committed_now = tl.where(commit, new_committed, committed_now)
    gauge_window_now = tl.where(commit, False, gauge_window_now)
    gauge_elapsed_now = tl.where(commit, 0.0, gauge_elapsed_now)
    last_pending_now = tl.where(commit, pending_now, last_pending_now)
    pending_now = tl.where(commit, 0.0, pending_now)

    total = add(grip_front, grip_rear)
    yaw = sub(mul(0.5, grip_front), mul(0.5, grip_rear))
    corner = tl.where(ordinary, mul(mul(tl.abs(total), -1.0),
                                    tl.load(corner_draw_factor + i, mask=write, other=0.0)), 0.0)
    fx = add(fx, add(add(mul(rx, total), mul(mul(fwx, -1.0), corner)), mul(0.0, 0.0)))
    fy = add(fy, add(add(mul(ry, total), mul(mul(fwy, -1.0), corner)), mul(0.0, 0.0)))
    fz = add(fz, add(add(mul(rz, total), mul(mul(fwz, -1.0), corner)), mul(0.0, 0.0)))
    ty = add(ty, yaw)
    tz = sub(tz, lean)

    tail_set = drift_tail_now & drifting_at_entry & (~active) & (~one) & (b50_now == 0.0)
    drift_tail_now = tl.where(tail_set, fs > 0.0, drift_tail_now)
    b50_now = tl.where(tail_set, 0.5, b50_now)

    tl.store(force + i * 3 + 0, fx, mask=write)
    tl.store(force + i * 3 + 1, fy, mask=write)
    tl.store(force + i * 3 + 2, fz, mask=write)
    tl.store(torque + i * 3 + 0, tx, mask=write)
    tl.store(torque + i * 3 + 1, ty, mask=write)
    tl.store(torque + i * 3 + 2, tz, mask=write)
    tl.store(steering_angle + i, angle, mask=write)
    tl.store(steering_env + i, env, mask=write)
    tl.store(one_drift + i, tl.where(one, 1.0, 0.0), mask=write)
    tl.store(active_drift + i, tl.where(active, 1.0, 0.0), mask=write)
    tl.store(tire_transient + i, tire_transient_now, mask=write)
    tl.store(b44 + i, b44_now, mask=write)
    tl.store(b50 + i, b50_now, mask=write)
    tl.store(physics_state + i, physics_now, mask=write)
    tl.store(state_remaining_ms + i, state_remaining_now, mask=write)
    tl.store(trigger_phase + i, tl.where(trigger, 1.0, 0.0), mask=write)
    tl.store(trigger_timer + i, trigger_timer_now, mask=write)
    tl.store(gauge_window + i, tl.where(gauge_window_now, 1.0, 0.0), mask=write)
    tl.store(gauge_elapsed + i, gauge_elapsed_now, mask=write)
    tl.store(pending_gauge + i, pending_now, mask=write)
    tl.store(committed_gauge + i, committed_now, mask=write)
    tl.store(last_committed_pending + i, last_pending_now, mask=write)
    tl.store(drift_decay + i, drift_decay_now, mask=write)
    tl.store(trigger_raw_steer + i, trigger_raw_now, mask=write)
    tl.store(tire_env + i, tire_env_now, mask=write)
    tl.store(tire_env_rate + i, tire_env_rate_now, mask=write)
    tl.store(road_transient + i, road_transient_now, mask=write)
    tl.store(drift_tail_latch + i, tl.where(drift_tail_now, 1.0, 0.0), mask=write)
    tl.store(moto_ts_ms + i, moto_ts_now, mask=write)
    tl.store(moto_torque + i, moto_torque_now, mask=write)
    tl.store(moto_number + i, moto_ts_now.to(tl.float32), mask=write)


@triton.jit
def live_pre_gauge_kernel(
    road_cooldown, seconds, grounded, mr, hw, surface_code, cached_kmh, contact,
    physics_state, state_remaining, drift_window, drift_max_gauge, charge_boost_by_speed,
    auto_charge_low, committed_gauge, out_tach,
    pos, pos_lo, vel, vel_lo, force, aux, rc_id, rc_kind_ptr, rc_params_ptr,
    n, HAS_CONSUMERS: tl.constexpr = False, BLOCK: tl.constexpr = 256,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    elapsed = tl.load(seconds + i, mask=m, other=0.002)
    active_m = m & (
        (tl.load(grounded + i, mask=m, other=0.0) != 0.0)
        | (tl.load(mr + i, mask=m, other=0.0) != 0.0)
        | (tl.load(hw + i, mask=m, other=0.0) != 0.0)
    )
    cooldown = tl.load(road_cooldown + i, mask=m, other=0.0)
    ps = tl.load(physics_state + i, mask=m, other=0.0)

    if HAS_CONSUMERS:
        rc = tl.load(rc_id + i, mask=active_m, other=0)
        kind = tl.load(rc_kind_ptr + rc, mask=active_m & (rc > 0), other=0)
        has_pre = active_m & ((kind == 1) | (kind == 2) | (kind == 3))
        state_rem = tl.load(state_remaining + i, mask=m, other=0.0)
        if tl.max(has_pre.to(tl.int32), axis=0) > 0:
            p0 = tl.load(rc_params_ptr + rc * 4 + 0, mask=has_pre, other=0.0)
            p1 = tl.load(rc_params_ptr + rc * 4 + 1, mask=has_pre, other=0.0)
            p2 = tl.load(rc_params_ptr + rc * 4 + 2, mask=has_pre, other=0.0)
            p3 = tl.load(rc_params_ptr + rc * 4 + 3, mask=has_pre, other=0.0)

            px = (tl.load(pos + i * 3 + 0, mask=has_pre, other=0.0).to(tl.float64)
                  + tl.load(pos_lo + i * 3 + 0, mask=has_pre, other=0.0)).to(tl.float32)
            py = (tl.load(pos + i * 3 + 1, mask=has_pre, other=0.0).to(tl.float64)
                  + tl.load(pos_lo + i * 3 + 1, mask=has_pre, other=0.0)).to(tl.float32)
            pz = (tl.load(pos + i * 3 + 2, mask=has_pre, other=0.0).to(tl.float64)
                  + tl.load(pos_lo + i * 3 + 2, mask=has_pre, other=0.0)).to(tl.float32)
            vx64 = tl.load(vel + i * 3 + 0, mask=has_pre, other=0.0).to(tl.float64) + tl.load(vel_lo + i * 3 + 0, mask=has_pre, other=0.0)
            vy64 = tl.load(vel + i * 3 + 1, mask=has_pre, other=0.0).to(tl.float64) + tl.load(vel_lo + i * 3 + 1, mask=has_pre, other=0.0)
            vz64 = tl.load(vel + i * 3 + 2, mask=has_pre, other=0.0).to(tl.float64) + tl.load(vel_lo + i * 3 + 2, mask=has_pre, other=0.0)
            vx = vx64.to(tl.float32)
            vy = vy64.to(tl.float32)
            vz = vz64.to(tl.float32)

            # BH (kind == 1)
            is_bh = active_m & (kind == 1)
            ox_bh = sub(p1, px)
            oy_bh = sub(p2, py)
            oz_bh = sub(p3, pz)
            dist_bh = sqrt(add(add(mul(ox_bh, ox_bh), mul(oz_bh, oz_bh)), mul(oy_bh, oy_bh)))
            ux_bh = tl.where(dist_bh != 0.0, div(ox_bh, dist_bh), ox_bh)
            uz_bh = tl.where(dist_bh != 0.0, div(oz_bh, dist_bh), oz_bh)
            acc_x = mul(div(ux_bh, dist_bh), p0)
            acc_z = mul(div(uz_bh, dist_bh), p0)
            vx = tl.where(is_bh, add(vx, acc_x), vx)
            vz = tl.where(is_bh, add(vz, acc_z), vz)

            # MZ (kind == 2)
            is_mz = active_m & (kind == 2)
            vx = tl.where(is_mz, mul(sub(p1, px), p0), vx)
            vy = tl.where(is_mz, 0.0, vy)
            vz = tl.where(is_mz, mul(sub(p3, pz), p0), vz)
            can_ra_mz = is_mz & (~((ps >= 13.0) & (ps <= 16.0)))
            ps = tl.where(can_ra_mz, 16.0, ps)
            state_rem = tl.where(can_ra_mz, 3000.0, state_rem)

            vel_mod = is_bh | is_mz
            tl.store(vel + i * 3 + 0, vx, mask=vel_mod)
            tl.store(vel + i * 3 + 1, vy, mask=vel_mod)
            tl.store(vel + i * 3 + 2, vz, mask=vel_mod)
            tl.store(vel_lo + i * 3 + 0, 0.0, mask=vel_mod)
            tl.store(vel_lo + i * 3 + 1, 0.0, mask=vel_mod)
            tl.store(vel_lo + i * 3 + 2, 0.0, mask=vel_mod)

            # BS (kind == 3)
            is_bs = active_m & (kind == 3)
            if tl.max(is_bs.to(tl.int32), axis=0) > 0:
                spd_bs = sqrt(add(add(_sq_f64_f32(vx64), _sq_f64_f32(vz64)), _sq_f64_f32(vy64)))
                cdx = tl.where(spd_bs > 0.0, _div_f64_f32(vx64, spd_bs), 0.0)
                cdy = tl.where(spd_bs > 0.0, _div_f64_f32(vy64, spd_bs), 0.0)
                cdz = tl.where(spd_bs > 0.0, _div_f64_f32(vz64, spd_bs), 0.0)
                ax_x = tl.load(aux + i * 3 + 0, mask=is_bs, other=0.0)
                ax_y = tl.load(aux + i * 3 + 1, mask=is_bs, other=1.0)
                ax_z = tl.load(aux + i * 3 + 2, mask=is_bs, other=0.0)
                wx = mul(ax_x, p0)
                wy = mul(ax_y, p0)
                wz = mul(ax_z, p0)
                ret = 0.699999988079071
                cx = mul(mul(cdx, p0), ret)
                cy = mul(mul(cdy, p0), ret)
                cz = mul(mul(cdz, p0), ret)
                tl.store(force + i * 3 + 0, sub(wx, cx), mask=is_bs)
                tl.store(force + i * 3 + 1, sub(wy, cy), mask=is_bs)
                tl.store(force + i * 3 + 2, sub(wz, cz), mask=is_bs)
                can_ra_bs = is_bs & (~((ps >= 13.0) & (ps <= 16.0)))
                ps = tl.where(can_ra_bs, 13.0, ps)
                state_rem = tl.where(can_ra_bs, 1000.0, state_rem)

        cooldown = tl.where(active_m, tl.where(elapsed <= cooldown, sub(cooldown, elapsed), 0.0), cooldown)
        ready_jmp = active_m & (cooldown == 0.0) & ((kind == 4) | (kind == 5))
        if tl.max(ready_jmp.to(tl.int32), axis=0) > 0:
            jp0 = tl.load(rc_params_ptr + rc * 4 + 0, mask=ready_jmp, other=0.0)
            jp1 = tl.load(rc_params_ptr + rc * 4 + 1, mask=ready_jmp, other=0.0)
            jp2 = tl.load(rc_params_ptr + rc * 4 + 2, mask=ready_jmp, other=0.0)
            jvx = (tl.load(vel + i * 3 + 0, mask=ready_jmp, other=0.0).to(tl.float64)
                   + tl.load(vel_lo + i * 3 + 0, mask=ready_jmp, other=0.0)).to(tl.float32)
            jvy = (tl.load(vel + i * 3 + 1, mask=ready_jmp, other=0.0).to(tl.float64)
                   + tl.load(vel_lo + i * 3 + 1, mask=ready_jmp, other=0.0)).to(tl.float32)
            jvz = (tl.load(vel + i * 3 + 2, mask=ready_jmp, other=0.0).to(tl.float64)
                   + tl.load(vel_lo + i * 3 + 2, mask=ready_jmp, other=0.0)).to(tl.float32)
            jax_x = tl.load(aux + i * 3 + 0, mask=ready_jmp, other=0.0)
            jax_y = tl.load(aux + i * 3 + 1, mask=ready_jmp, other=1.0)
            jax_z = tl.load(aux + i * 3 + 2, mask=ready_jmp, other=0.0)

            is_jm = ready_jmp & (kind == 4)
            is_dj = ready_jmp & (kind == 5)
            jm_dx = add(0.0, mul(jax_x, jp1))
            jm_dy = add(jp0, mul(jax_y, jp1))
            jm_dz = add(0.0, mul(jax_z, jp1))
            jvx = tl.where(is_jm, add(jvx, jm_dx), tl.where(is_dj, jp0, jvx))
            jvy = tl.where(is_jm, add(jvy, jm_dy), tl.where(is_dj, jp1, jvy))
            jvz = tl.where(is_jm, add(jvz, jm_dz), tl.where(is_dj, jp2, jvz))

            tl.store(vel + i * 3 + 0, jvx, mask=ready_jmp)
            tl.store(vel + i * 3 + 1, jvy, mask=ready_jmp)
            tl.store(vel + i * 3 + 2, jvz, mask=ready_jmp)
            tl.store(vel_lo + i * 3 + 0, 0.0, mask=ready_jmp)
            tl.store(vel_lo + i * 3 + 1, 0.0, mask=ready_jmp)
            tl.store(vel_lo + i * 3 + 2, 0.0, mask=ready_jmp)
            cooldown = tl.where(ready_jmp, 0.30000001192092896, cooldown)
            can_ra_j = ready_jmp & (~((ps >= 13.0) & (ps <= 16.0)))
            ps = tl.where(can_ra_j, tl.where(is_jm, 14.0, 15.0), ps)
            state_rem = tl.where(can_ra_j, 1000.0, state_rem)

        tl.store(physics_state + i, ps, mask=m)
        tl.store(state_remaining + i, state_rem, mask=m)
    else:
        cooldown = tl.where(active_m, tl.where(elapsed <= cooldown, sub(cooldown, elapsed), 0.0),
                            cooldown)

    committed = tl.load(committed_gauge + i, mask=m, other=0.0)
    bcharge = tl.load(surface_code + i, mask=m, other=0) == 5
    maximum = tl.maximum(tl.load(drift_max_gauge + i, mask=m, other=1.0), 1.0)
    committed = tl.where(active_m & bcharge,
                         tl.minimum(maximum, add(committed, 1.600000023841858)), committed)

    tach = (tl.load(charge_boost_by_speed + i, mask=m, other=0.0) != 0.0) & (maximum != 1.0) \
        & (tl.load(contact + i, mask=m, other=0.0) != 0.0) \
        & (ps == 0.0) \
        & (tl.load(drift_window + i, mask=m, other=0.0) == 0.0) \
        & (tl.load(cached_kmh + i, mask=m, other=0.0) >= tl.load(auto_charge_low + i, mask=m, other=0.0))

    tl.store(road_cooldown + i, cooldown, mask=m)
    tl.store(out_tach + i, tl.where(tach, 1.0, 0.0), mask=m)
    tl.store(committed_gauge + i, committed, mask=m)


@triton.jit
def live_drag_integrate_kernel(
    vel, vel_lo, ang, force, torque, extra,
    live_drag, drag_scale, catchup_drag, road_factor, air, mass, seconds, grounded, full3d,
    n, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    vx64 = tl.load(vel + i * 3 + 0, mask=m, other=0.0).to(tl.float64) + tl.load(vel_lo + i * 3 + 0, mask=m, other=0.0)
    vy64 = tl.load(vel + i * 3 + 1, mask=m, other=0.0).to(tl.float64) + tl.load(vel_lo + i * 3 + 1, mask=m, other=0.0)
    vz64 = tl.load(vel + i * 3 + 2, mask=m, other=0.0).to(tl.float64) + tl.load(vel_lo + i * 3 + 2, mask=m, other=0.0)
    ax = tl.load(ang + i * 3 + 0, mask=m, other=0.0)
    ay = tl.load(ang + i * 3 + 1, mask=m, other=0.0)
    az = tl.load(ang + i * 3 + 2, mask=m, other=0.0)
    fx = tl.load(force + i * 3 + 0, mask=m, other=0.0)
    fy = tl.load(force + i * 3 + 1, mask=m, other=0.0)
    fz = tl.load(force + i * 3 + 2, mask=m, other=0.0)
    tx = tl.load(torque + i * 3 + 0, mask=m, other=0.0)
    ty = tl.load(torque + i * 3 + 1, mask=m, other=0.0)
    tz = tl.load(torque + i * 3 + 2, mask=m, other=0.0)

    airf = tl.load(air + i, mask=m, other=0.0)
    lin_x = sub(0.0, _mul_f64_f32(vx64, airf))
    lin_y = sub(0.0, _mul_f64_f32(vy64, airf))
    lin_z = sub(0.0, _mul_f64_f32(vz64, airf))
    ang_x = sub(0.0, mul(ax, airf))
    ang_y = sub(0.0, mul(ay, airf))
    ang_z = sub(0.0, mul(az, airf))

    speed = sqrt(add(add(_sq_f64_f32(vx64), _sq_f64_f32(vz64)), _sq_f64_f32(vy64)))
    rf = tl.load(road_factor + i, mask=m, other=1.0)
    ld = tl.load(live_drag + i, mask=m, other=0.0)
    ds = tl.load(drag_scale + i, mask=m, other=1.0)
    cd = tl.load(catchup_drag + i, mask=m, other=1.0)
    apply = (tl.load(grounded + i, mask=m, other=0.0) != 0.0) \
        | (tl.load(full3d + i, mask=m, other=0) != 0)
    sx = mul(mul(mul(mul(_mul_f64_f32(vx64, speed), ld), ds), cd), rf)
    sy = mul(mul(mul(mul(_mul_f64_f32(vy64, speed), ld), ds), cd), rf)
    sz = mul(mul(mul(mul(_mul_f64_f32(vz64, speed), ld), ds), cd), rf)
    lin_x = tl.where(apply, sub(lin_x, sx), lin_x)
    lin_y = tl.where(apply, sub(lin_y, sy), lin_y)
    lin_z = tl.where(apply, sub(lin_z, sz), lin_z)

    fx = add(fx, lin_x)
    fy = add(fy, lin_y)
    fz = add(fz, lin_z)
    tx = add(tx, ang_x)
    ty = add(ty, ang_y)
    tz = add(tz, ang_z)

    # integrate_velocity: add3(force, extra) AFTER apply_velocity_drag
    fx = add(fx, tl.load(extra + i * 3 + 0, mask=m, other=0.0))
    fy = add(fy, tl.load(extra + i * 3 + 1, mask=m, other=0.0))
    fz = add(fz, tl.load(extra + i * 3 + 2, mask=m, other=0.0))
    inf = float("inf")
    finite = ((fx == fx) & (tl.abs(fx) < inf) & (fy == fy) & (tl.abs(fy) < inf)
              & (fz == fz) & (tl.abs(fz) < inf))
    vx64 = tl.where(finite, vx64, 0.0)
    vy64 = tl.where(finite, vy64, 0.0)
    vz64 = tl.where(finite, vz64, 0.0)

    mass_v = tl.load(mass + i, mask=m, other=1.0)
    s = tl.load(seconds + i, mask=m, other=0.002)
    vx = _add_f64_f32(vx64, mul(div(fx, mass_v), s))
    vy = _add_f64_f32(vy64, mul(div(fy, mass_v), s))
    vz = _add_f64_f32(vz64, mul(div(fz, mass_v), s))
    inverse = div(12.0, mass_v)
    ix = mul(inverse, ax)
    iy = mul(inverse, ay)
    iz = mul(inverse, az)
    gx = sub(mul(ay, iz), mul(az, iy))
    gy = sub(mul(az, ix), mul(ax, iz))
    gz = sub(mul(ax, iy), mul(ay, ix))
    cx = mul(inverse, sub(tx, gx))
    cy = mul(inverse, sub(ty, gy))
    cz = mul(inverse, sub(tz, gz))
    ax = add(ax, mul(cx, s))
    ay = add(ay, mul(cy, s))
    az = add(az, mul(cz, s))

    tl.store(vel + i * 3 + 0, vx, mask=m)
    tl.store(vel + i * 3 + 1, vy, mask=m)
    tl.store(vel + i * 3 + 2, vz, mask=m)
    tl.store(vel_lo + i * 3 + 0, 0.0, mask=m)
    tl.store(vel_lo + i * 3 + 1, 0.0, mask=m)
    tl.store(vel_lo + i * 3 + 2, 0.0, mask=m)
    tl.store(ang + i * 3 + 0, ax, mask=m)
    tl.store(ang + i * 3 + 1, ay, mask=m)
    tl.store(ang + i * 3 + 2, az, mask=m)


@triton.jit
def live_post_gauge_kernel(
    seconds, full3d, item_mode, grounded, local_forward, local_right,
    cached_kmh, physics_state, charger_enabled, charger_active,
    drift_window, tach, drift_max_gauge, auto_charge_low,
    inst_length, inst_grip, inst_boost, inst_boost_added,
    drift_factor, boost_rate, boost_rate_added,
    wall_cooldown, reset_initial, reset_remaining, reset_anchor, now_ms,
    instant_gauge, instant_active, pending, drift_elapsed, committed,
    n, GRIP_MODE: tl.constexpr = False, BLOCK: tl.constexpr = 256,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    dt = tl.load(seconds + i, mask=m, other=0.002)
    full = tl.load(full3d + i, mask=m, other=0) != 0
    item = tl.load(item_mode + i, mask=m, other=0) != 0
    charged = (tl.load(charger_enabled + i, mask=m, other=0.0) != 0.0) \
        & (tl.load(charger_active + i, mask=m, other=0.0) != 0.0)
    state = tl.load(physics_state + i, mask=m, other=0.0)
    speed = tl.load(cached_kmh + i, mask=m, other=0.0)

    capacity = tl.load(inst_length + i, mask=m, other=0.0)
    instant = tl.load(instant_gauge + i, mask=m, other=0.0)
    active = tl.load(instant_active + i, mask=m, other=0.0) != 0.0
    drain = tl.maximum(0.0, sub(instant, mul(1000.0, dt)))
    rate = tl.where(state == 0.0, tl.load(inst_grip + i, mask=m, other=0.0),
                    tl.load(inst_boost + i, mask=m, other=0.0))
    rate = tl.where((state != 0.0) & charged,
                    add(rate, tl.load(inst_boost_added + i, mask=m, other=0.0)), rate)
    charge = mul(mul(rate, dt), capacity)
    gain = tl.minimum(capacity, add(instant, charge))
    cap_on = capacity > 0.0
    can_charge = cap_on & (~active) & (speed >= tl.load(auto_charge_low + i, mask=m, other=0.0))
    instant = tl.where(cap_on, tl.where(active, drain, tl.where(can_charge, gain, instant)), instant)
    active = tl.where(cap_on, tl.where(active, drain > 0.0, active), active)

    window = tl.load(drift_window + i, mask=m, other=0.0) != 0.0
    eligible = (not GRIP_MODE) & (~item) & ((tl.load(grounded + i, mask=m, other=0.0) != 0.0) | full) & window \
        & (tl.load(local_forward + i, mask=m, other=0.0) >= 0.0)
    maximum = tl.load(drift_max_gauge + i, mask=m, other=1.0)
    right = tl.load(local_right + i, mask=m, other=0.0)
    base = mul(mul(right, right), dt)
    base = tl.where(full, mul(base, 2.0), base)
    elapsed = add(tl.load(drift_elapsed + i, mask=m, other=0.0), tl.where(eligible, dt, 0.0))
    weighted = tl.where(elapsed < 0.20000000298023224, mul(3.0, base),
               tl.where(elapsed < 0.5, mul(1.5, base),
                        div(base, mul(2.0, elapsed))))
    weighted = tl.where(charged, mul(weighted, tl.load(drift_factor + i, mask=m, other=1.0)), weighted)
    limited = eligible & (maximum == 1.0)
    pending_v = tl.load(pending + i, mask=m, other=0.0)
    pending_v = tl.where(limited, 1.0,
                         tl.where(eligible & (~limited), add(pending_v, weighted), pending_v))

    tach_on = tl.load(tach + i, mask=m, other=0.0) != 0.0
    speed_eligible = tach_on & (~item)
    elapsed = tl.where(speed_eligible, add(elapsed, dt), elapsed)
    rate_b = tl.load(boost_rate + i, mask=m, other=0.0)
    rate_b = tl.where(charged, add(rate_b, tl.load(boost_rate_added + i, mask=m, other=0.0)), rate_b)
    gain_b = mul(dt, rate_b)
    gain_b = tl.where(full, mul(gain_b, 2.0), gain_b)
    committed_v = tl.load(committed + i, mask=m, other=0.0)
    updated = add(committed_v, tl.where(speed_eligible, gain_b, 0.0))
    cap = tl.maximum(maximum, 1.0)
    committed_v = tl.where(speed_eligible, tl.where(updated >= cap, cap, updated), committed_v)

    cooldown = _u32(tl.load(wall_cooldown + i, mask=m, other=0.0))
    initial = tl.load(reset_initial + i, mask=m, other=0.0)
    remaining = tl.load(reset_remaining + i, mask=m, other=0.0)
    on = (cooldown != 0) & (remaining > 0.0)
    now = _u32(tl.load(now_ms + i, mask=m, other=0.0))
    anchor = _u32(tl.load(reset_anchor + i, mask=m, other=0.0))
    expired = ~(now < ((anchor + cooldown) & 0xFFFFFFFF))
    initial = tl.where(on & expired, 0.0, initial)
    remaining = tl.where(on & expired, 0.0, remaining)
    late = ~(now < ((anchor + 500) & 0xFFFFFFFF))
    amount_late = mul(remaining, cap)
    fraction = mul(mul(initial, dt), 2.0)
    amount_frac = mul(fraction, cap)
    amount_rest = mul(remaining, cap)
    amount = tl.where(late, amount_late, tl.where(fraction < remaining, amount_frac, amount_rest))
    late_m = on & (~expired) & late
    frac_m = on & (~expired) & (~late) & (fraction < remaining)
    rest_m = on & (~expired) & (~late) & (~(fraction < remaining))
    initial = tl.where(expired | late_m | rest_m, 0.0, initial)
    remaining = tl.where(frac_m, sub(remaining, fraction),
                         tl.where(expired | late_m | rest_m, 0.0, remaining))
    committed_v = tl.where(on & (~expired), tl.minimum(cap, add(committed_v, amount)), committed_v)

    tl.store(instant_gauge + i, instant, mask=m)
    tl.store(instant_active + i, tl.where(active, 1.0, 0.0), mask=m)
    tl.store(pending + i, pending_v, mask=m)
    tl.store(drift_elapsed + i, elapsed, mask=m)
    tl.store(committed + i, committed_v, mask=m)
    tl.store(reset_initial + i, initial, mask=m)
    tl.store(reset_remaining + i, remaining, mask=m)


@triton.jit
def live_collision_kernel(
    right, forward, up, vel, ang, surface_velocity,
    obb_valid, obb_normal,
    inp_forward, inp_steer, inp_inverted,
    grounded, mr, hw, wheel_hit, surface_code, drift_b44, average_normal,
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
    n, K: tl.constexpr, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    rx = tl.load(right + i * 3 + 0, mask=m, other=1.0)
    ry = tl.load(right + i * 3 + 1, mask=m, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=m, other=0.0)
    fx = tl.load(forward + i * 3 + 0, mask=m, other=0.0)
    fy = tl.load(forward + i * 3 + 1, mask=m, other=0.0)
    fz = tl.load(forward + i * 3 + 2, mask=m, other=1.0)
    bx = tl.load(up + i * 3 + 0, mask=m, other=0.0)
    by = tl.load(up + i * 3 + 1, mask=m, other=1.0)
    bz = tl.load(up + i * 3 + 2, mask=m, other=0.0)
    svx = tl.load(surface_velocity + i * 3 + 0, mask=m, other=0.0)
    svy = tl.load(surface_velocity + i * 3 + 1, mask=m, other=0.0)
    svz = tl.load(surface_velocity + i * 3 + 2, mask=m, other=0.0)
    vx = add(tl.load(vel + i * 3 + 0, mask=m, other=0.0), svx)
    vy = add(tl.load(vel + i * 3 + 1, mask=m, other=0.0), svy)
    vz = add(tl.load(vel + i * 3 + 2, mask=m, other=0.0), svz)
    ax = tl.load(ang + i * 3 + 0, mask=m, other=0.0)
    ay = tl.load(ang + i * 3 + 1, mask=m, other=0.0)
    az = tl.load(ang + i * 3 + 2, mask=m, other=0.0)

    grounded_m = tl.load(grounded + i, mask=m, other=0.0) != 0.0
    mr_m = tl.load(mr + i, mask=m, other=0.0) != 0.0
    hw_m = tl.load(hw + i, mask=m, other=0.0) != 0.0
    contacts = tl.zeros((BLOCK,), tl.int32)
    for w in tl.static_range(4):
        contacts += tl.where(tl.load(wheel_hit + i * 4 + w, mask=m, other=0.0) != 0.0, 1, 0)
    in_forward = tl.load(inp_forward + i, mask=m, other=0.0)
    in_steer = tl.load(inp_steer + i, mask=m, other=0.0)
    inverted = tl.load(inp_inverted + i, mask=m, other=0.0) != 0.0

    env = tl.load(steering_envelope + i, mask=m, other=0.0)
    b6c = tl.load(response_b6c + i, mask=m, other=0.0)
    strength = tl.load(motion_strength + i, mask=m, other=0.0)
    audio = tl.load(audio_strength + i, mask=m, other=0.0)
    steer_gain = tl.load(steer_audio + i, mask=m, other=0.0)
    pending = tl.load(pending_gauge + i, mask=m, other=0.0)
    elapsed = tl.load(drift_elapsed + i, mask=m, other=0.0)
    tail = tl.load(drift_tail + i, mask=m, other=0.0) != 0.0
    window = tl.load(drift_window + i, mask=m, other=0.0) != 0.0
    marker = tl.load(tach_marker + i, mask=m, other=0.0) != 0.0
    strong = tl.load(strong_lateral + i, mask=m, other=0.0) != 0.0
    hit_motion = tl.load(motion_hit + i, mask=m, other=0.0) != 0.0
    locked = tl.load(race_locked + i, mask=m, other=0.0) != 0.0
    drifting = tl.load(active_drift + i, mask=m, other=0.0) != 0.0
    one_shot = tl.load(forward_one_shot + i, mask=m, other=0.0) != 0.0
    charger_on = tl.load(charger_enabled + i, mask=m, other=0.0) != 0.0
    charger_active_m = tl.load(charger_active + i, mask=m, other=0.0) != 0.0
    reset_flag = tl.load(drift_reset + i, mask=m, other=0.0) != 0.0
    preserve = tl.load(preserve_percent + i, mask=m, other=0.0)

    now_f = tl.load(current_ms + i, mask=m, other=0.0)
    crash_a = tl.load(crash_anchor + i, mask=m, other=0.0)
    crash_n = tl.load(crash_count + i, mask=m, other=0.0)
    resp_hit = tl.zeros((BLOCK,), tl.int1)
    low_hit = tl.zeros((BLOCK,), tl.int1)
    zero = tl.zeros((BLOCK,), tl.float32)

    for k in tl.static_range(K):
        valid = m & (tl.load(obb_valid + i * K + k, mask=m, other=0) != 0)
        if tl.max(valid.to(tl.int32)) > 0:
            nx = tl.load(obb_normal + (i * K + k) * 3 + 0, mask=valid, other=0.0)
            ny = tl.load(obb_normal + (i * K + k) * 3 + 1, mask=valid, other=0.0)
            nz = tl.load(obb_normal + (i * K + k) * 3 + 2, mask=valid, other=0.0)
            incident = _dot3_xzy(nx, ny, nz, vx, vy, vz)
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

            low = active & (~high)
            low_hit = low_hit | low

            now = _u32(now_f)
            anchor = _u32(crash_a)
            recent = (crash_a != 4294967295.0) & (((now - anchor) & 0xFFFFFFFF) <= 2000)
            bump = low & (~locked) & (~recent)
            crash_n = tl.where(bump, ((crash_n.to(tl.int64) + 1) & 0xFFFFFFFF).to(tl.float32), crash_n)
            crash_a = tl.where(bump, now.to(tl.float32), crash_a)

            cleared = low & reset_flag & (preserve == 0.0)
            tail = tl.where(cleared, tl.zeros((BLOCK,), tl.int1), tail)
            window = tl.where(cleared, tl.zeros((BLOCK,), tl.int1), window)
            elapsed = tl.where(cleared, zero, elapsed)
            marked = low & reset_flag & (preserve != 0.0)
            marker = tl.where(marked, pending > 0.0, marker)
            factor = tl.where(charger_on & charger_active_m, 100.0, preserve)
            pending = tl.where(low & reset_flag, mul(pending, factor), pending)

            impact = _length3_xzy(inx, iny, inz)
            strong = strong | (low & (impact > 10.0))
            hit_motion = hit_motion | low
            strength = tl.where(low, tl.maximum(strength, impact), strength)
            audio = tl.where(low, tl.maximum(audio, impact), audio)

            slide_speed = _length3_xzy(lat_x, lat_y, lat_z)
            lateral_recoil = tl.minimum(mul(1.5, impact),
                                        mul(0.6000000238418579, slide_speed))
            slide_x = tl.where(slide_speed > 0.0, div(lat_x, slide_speed), 0.0)
            slide_y = tl.where(slide_speed > 0.0, div(lat_y, slide_speed), 0.0)
            slide_z = tl.where(slide_speed > 0.0, div(lat_z, slide_speed), 0.0)
            rec_x = sub(mul(inx, -1.5), mul(slide_x, lateral_recoil))
            rec_y = sub(mul(iny, -1.5), mul(slide_y, lateral_recoil))
            rec_z = sub(mul(inz, -1.5), mul(slide_z, lateral_recoil))
            rec_y = tl.where(low, 0.0, rec_y)

            speed_sq = _dot3_xzy(vx, vy, vz, vx, vy, vz)
            assist = low & (speed_sq < 100.0) & (~drifting) & grounded_m \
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
            yaw = mul(add(mul(6.0, turn), 2.0), steer_dir)
            ay = tl.where(assist, add(ay, yaw), ay)
            gain = add(mul(tl.maximum(align_final, 1.0), 0.30000001192092896),
                       0.10000000149011612)
            steer_gain = tl.where(assist, gain, steer_gain)
            vx = tl.where(low, add(vx, rec_x), vx)
            vy = tl.where(low, add(vy, rec_y), vy)
            vz = tl.where(low, add(vz, rec_z), vz)

            fc = _dot3_xzy(nx, ny, nz, fx, fy, fz)
            rc = _dot3_xzy(nx, ny, nz, rx, ry, rz)
            half_impact = tl.abs(mul(_dot3_xzy(nx, ny, nz, vx, vy, vz), 0.5))
            impulse_scale = tl.minimum(30.0, tl.maximum(1.0, half_impact))  # CN client cap (commit a691a527)
            yaw_a = mul(mul(fc, tl.where(rc <= 0.0, 1.0, -1.0)), impulse_scale)
            yaw_b = mul(mul(rc, tl.where(fc <= 0.0, -1.0, 1.0)), impulse_scale)
            wall_yaw = tl.where(tl.abs(mul(fc, 0.800000011920929)) <= tl.abs(rc), yaw_a, yaw_b)
            accept = _dot3_xzy(0.0, wall_yaw, 0.0, 0.0, ay, 0.0) <= 1.0
            ay = tl.where(low & accept, add(ay, wall_yaw), ay)

    need = m & grounded_m & (contacts > 0) & (contacts < 4)
    for wheel in tl.static_range(4):
        cast = need & (tl.load(rec_valid + i * 4 + wheel, mask=need, other=0) != 0) \
            & (tl.load(rec_hit + i * 4 + wheel, mask=need, other=0) != 0)
        contacts = contacts + tl.where(cast, 1, 0)
    restored = need & (contacts == 4)
    vy = tl.where(restored, add(vy, 0.18000000715255737), vy)

    slip = m & one_shot & (tl.load(surface_code + i, mask=m, other=0) == 4) \
        & (tl.load(drift_b44 + i, mask=m, other=0.0) > 0.0)
    anx = tl.load(average_normal + i * 3 + 0, mask=m, other=0.0)
    any_ = tl.load(average_normal + i * 3 + 1, mask=m, other=0.0)
    anz = tl.load(average_normal + i * 3 + 2, mask=m, other=0.0)
    r2x, r2y, r2z = rx, mul(rz, -1.0), ry
    n2x, n2y, n2z = anx, mul(anz, -1.0), any_
    tx = sub(mul(r2y, n2z), mul(r2z, n2y))
    ty = sub(mul(r2x, n2y), mul(r2y, n2x))
    tz = mul(sub(mul(r2z, n2x), mul(r2x, n2z)), -1.0)
    magnitude = _length3_xzy(vx, vy, vz)
    tx = mul(mul(tx, magnitude), 0.5)
    ty = mul(mul(ty, magnitude), 0.5)
    tz = mul(mul(tz, magnitude), 0.5)
    vx = tl.where(slip, add(mul(vx, 0.5), tx), vx)
    vy = tl.where(slip, add(mul(vy, 0.5), ty), vy)
    vz = tl.where(slip, add(mul(vz, 0.5), tz), vz)

    low_time_v = tl.load(low_time + i, mask=m, other=0.0)
    high_time_v = tl.load(high_time + i, mask=m, other=0.0)
    auto = tl.load(auto_reset + i, mask=m, other=0.0) != 0.0
    dt = tl.load(seconds + i, mask=m, other=0.002)
    next_low = add(low_time_v, dt)
    interrupt_low = (~resp_hit) | (~low_hit)
    low_time_v = tl.where(interrupt_low, 0.0, next_low)
    auto = auto | ((~interrupt_low) & (next_low > 1.0))
    next_high = add(high_time_v, dt)
    interrupt_high = (~resp_hit) | low_hit
    high_time_v = tl.where(interrupt_high, 0.0, next_high)
    auto = auto | ((~interrupt_high) & (next_high > 1.0))

    wall_a = tl.load(wall_anchor + i, mask=m, other=0.0)
    refill_a = tl.load(reset_refill_anchor + i, mask=m, other=0.0)
    inst_a = tl.load(instant_anchor + i, mask=m, other=0.0)
    inst_cd_a = tl.load(instant_cooldown_anchor + i, mask=m, other=0.0)
    cooldown = _u32(tl.load(wall_cooldown + i, mask=m, other=0.0))
    capacity = tl.maximum(tl.load(drift_max_gauge + i, mask=m, other=1.0), 1.0)
    minimum = tl.load(wall_min_speed + i, mask=m, other=0.0)
    kmh_v = tl.load(cached_kmh + i, mask=m, other=0.0)
    crash_ok = kmh_v >= minimum
    wall_open = (cooldown != 0) & crash_ok & (capacity != 1.0) & (wall_a == 0.0) & hit_motion
    now_i = _u32(now_f)
    wall_allowed = now_i > ((_u32(refill_a) + cooldown) & 0xFFFFFFFF)
    wall_open = wall_open & wall_allowed
    refill_a = tl.where(wall_open, 0.0, refill_a)
    wall_a = tl.where(wall_open, now_i.to(tl.float32), wall_a)

    inst_cd = _u32(tl.load(instant_cooldown + i, mask=m, other=0.0))
    inst_len = tl.load(instant_length + i, mask=m, other=0.0)
    inst_min = tl.load(instant_min_speed + i, mask=m, other=0.0)
    inst_ok = (inst_cd != 0) & (inst_len > 0.0) & (kmh_v >= inst_min) \
        & (inst_a == 0.0) & hit_motion
    inst_allowed = now_i > ((_u32(inst_cd_a) + inst_cd) & 0xFFFFFFFF)
    inst_ok = inst_ok & inst_allowed
    inst_cd_a = tl.where(inst_ok, 0.0, inst_cd_a)
    inst_a = tl.where(inst_ok, now_i.to(tl.float32), inst_a)

    vx = sub(vx, svx)
    vy = sub(vy, svy)
    vz = sub(vz, svz)

    tl.store(vel + i * 3 + 0, vx, mask=m)
    tl.store(vel + i * 3 + 1, vy, mask=m)
    tl.store(vel + i * 3 + 2, vz, mask=m)
    tl.store(ang + i * 3 + 0, ax, mask=m)
    tl.store(ang + i * 3 + 1, ay, mask=m)
    tl.store(ang + i * 3 + 2, az, mask=m)
    tl.store(steering_envelope + i, env, mask=m)
    tl.store(response_b6c + i, b6c, mask=m)
    tl.store(motion_strength + i, strength, mask=m)
    tl.store(audio_strength + i, audio, mask=m)
    tl.store(steer_audio + i, steer_gain, mask=m)
    tl.store(pending_gauge + i, pending, mask=m)
    tl.store(drift_elapsed + i, elapsed, mask=m)
    tl.store(drift_tail + i, tl.where(tail, 1.0, 0.0), mask=m)
    tl.store(drift_window + i, tl.where(window, 1.0, 0.0), mask=m)
    tl.store(tach_marker + i, tl.where(marker, 1.0, 0.0), mask=m)
    tl.store(strong_lateral + i, tl.where(strong, 1.0, 0.0), mask=m)
    tl.store(motion_hit + i, tl.where(hit_motion, 1.0, 0.0), mask=m)
    tl.store(forward_one_shot + i, 0.0, mask=m)
    tl.store(crash_anchor + i, crash_a, mask=m)
    tl.store(crash_count + i, crash_n, mask=m)
    tl.store(reset_refill_anchor + i, refill_a, mask=m)
    tl.store(wall_anchor + i, wall_a, mask=m)
    tl.store(instant_anchor + i, inst_a, mask=m)
    tl.store(instant_cooldown_anchor + i, inst_cd_a, mask=m)
    tl.store(low_time + i, low_time_v, mask=m)
    tl.store(high_time + i, high_time_v, mask=m)
    tl.store(obstacle_time + i, 0.0, mask=m)
    tl.store(auto_reset + i, tl.where(auto, 1.0, 0.0), mask=m)


@triton.jit
def _q_matrix_from_q(w, x, y, z):
    xx = mul(x, x)
    yy = mul(y, y)
    zz = mul(z, z)
    xy = mul(x, y)
    xz = mul(x, z)
    yz = mul(y, z)
    wx = mul(w, x)
    wy = mul(w, y)
    wz = mul(w, z)
    two = 2.0
    m00 = sub(1.0, mul(two, add(yy, zz)))
    m01 = mul(two, sub(xy, wz))
    m02 = mul(two, add(xz, wy))
    m10 = mul(two, add(xy, wz))
    m11 = sub(1.0, mul(two, add(xx, zz)))
    m12 = mul(two, sub(yz, wx))
    m20 = mul(two, sub(xz, wy))
    m21 = mul(two, add(yz, wx))
    m22 = sub(1.0, mul(two, add(xx, yy)))
    return m00, m01, m02, m10, m11, m12, m20, m21, m22


@triton.jit
def _q_entry(e00, e01, e02, e10, e11, e12, e20, e21, e22, row, col):
    r0 = tl.where(col == 0, e00, tl.where(col == 1, e01, e02))
    r1 = tl.where(col == 0, e10, tl.where(col == 1, e11, e12))
    r2 = tl.where(col == 0, e20, tl.where(col == 1, e21, e22))
    return tl.where(row == 0, r0, tl.where(row == 1, r1, r2))


@triton.jit
def _q_from_matrix(m00, m01, m02, m10, m11, m12, m20, m21, m22):
    trace = add(add(m00, m11), m22)
    root_pos = sqrt(add(trace, 1.0))
    rec_pos = div(0.5, root_pos)
    w_pos = mul(root_pos, 0.5)
    x_pos = mul(sub(m21, m12), rec_pos)
    y_pos = mul(sub(m02, m20), rec_pos)
    z_pos = mul(sub(m10, m01), rec_pos)

    d0, d1, d2 = m00, m11, m22
    largest = tl.where(d1 > d0, 1, 0)
    largest = tl.where(d2 > tl.where(largest == 0, d0, d1), 2, largest)
    nxt = tl.where(largest == 0, 1, tl.where(largest == 1, 2, 0))
    last = tl.where(largest == 0, 2, tl.where(largest == 1, 0, 1))
    dl = tl.where(largest == 0, d0, tl.where(largest == 1, d1, d2))
    dn = tl.where(nxt == 0, d0, tl.where(nxt == 1, d1, d2))
    ds = tl.where(last == 0, d0, tl.where(last == 1, d1, d2))
    root_neg = sqrt(add(sub(sub(dl, dn), ds), 1.0))
    rec_neg = div(0.5, root_neg)

    imag_l = mul(root_neg, 0.5)
    e_nl = _q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, nxt, largest)
    e_ln = _q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, largest, nxt)
    e_sl = _q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, last, largest)
    e_ls = _q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, largest, last)
    e_sn = _q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, last, nxt)
    e_ns = _q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, nxt, last)
    imag_n = mul(add(e_nl, e_ln), rec_neg)
    imag_s = mul(add(e_sl, e_ls), rec_neg)
    w_neg = mul(sub(e_sn, e_ns), rec_neg)

    use_pos = trace > 0.0
    w = tl.where(use_pos, w_pos, w_neg)
    qx = tl.where(use_pos, x_pos, tl.where(largest == 0, imag_l,
                                         tl.where(nxt == 0, imag_n, imag_s)))
    qy = tl.where(use_pos, y_pos, tl.where(largest == 1, imag_l,
                                         tl.where(nxt == 1, imag_n, imag_s)))
    qz = tl.where(use_pos, z_pos, tl.where(largest == 2, imag_l,
                                         tl.where(nxt == 2, imag_n, imag_s)))
    return w, qx, qy, qz


@triton.jit
def _q_integrate(m00, m01, m02, m10, m11, m12, m20, m21, m22, wx, wy, wz, seconds):
    qw, qx, qy, qz = _q_from_matrix(m00, m01, m02, m10, m11, m12, m20, m21, m22)
    dw = sub(0.0, mul(qx, wx))
    dw = sub(dw, mul(qy, wy))
    dw = sub(dw, mul(qz, wz))
    dx = mul(qw, wx)
    dx = add(dx, mul(qy, wz))
    dx = sub(dx, mul(qz, wy))
    dy = mul(qw, wy)
    dy = add(dy, mul(qz, wx))
    dy = sub(dy, mul(qx, wz))
    dz = mul(qw, wz)
    dz = add(dz, mul(qx, wy))
    dz = sub(dz, mul(qy, wx))
    half = mul(seconds, 0.5)
    nw = add(qw, mul(dw, half))
    nx = add(qx, mul(dx, half))
    ny = add(qy, mul(dy, half))
    nz = add(qz, mul(dz, half))
    length = sqrt(add(add(add(mul(nw, nw), mul(nx, nx)), mul(ny, ny)), mul(nz, nz)))
    return _q_matrix_from_q(div(nw, length), div(nx, length), div(ny, length), div(nz, length))


@triton.jit
def live_orientation_kernel(
    pos, pos_lo, vel, ang, right, forward, up,
    visual_mode, free_latch, motion_mode, seconds,
    n, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    px64 = tl.load(pos + i * 3 + 0, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 0, mask=m, other=0.0)
    py64 = tl.load(pos + i * 3 + 1, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 1, mask=m, other=0.0)
    pz64 = tl.load(pos + i * 3 + 2, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo + i * 3 + 2, mask=m, other=0.0)
    vx = tl.load(vel + i * 3 + 0, mask=m, other=0.0)
    vy = tl.load(vel + i * 3 + 1, mask=m, other=0.0)
    vz = tl.load(vel + i * 3 + 2, mask=m, other=0.0)
    ax = tl.load(ang + i * 3 + 0, mask=m, other=0.0)
    ay = tl.load(ang + i * 3 + 1, mask=m, other=0.0)
    az = tl.load(ang + i * 3 + 2, mask=m, other=0.0)
    rx = tl.load(right + i * 3 + 0, mask=m, other=1.0)
    ry = tl.load(right + i * 3 + 1, mask=m, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=m, other=0.0)
    fx = tl.load(forward + i * 3 + 0, mask=m, other=0.0)
    fy = tl.load(forward + i * 3 + 1, mask=m, other=0.0)
    fz = tl.load(forward + i * 3 + 2, mask=m, other=1.0)
    ux = tl.load(up + i * 3 + 0, mask=m, other=0.0)
    uy = tl.load(up + i * 3 + 1, mask=m, other=1.0)
    uz = tl.load(up + i * 3 + 2, mask=m, other=0.0)
    s = tl.load(seconds + i, mask=m, other=0.002)

    px = _add_f64_f32(px64, mul(vx, s))
    py = _add_f64_f32(py64, mul(vy, s))
    pz = _add_f64_f32(pz64, mul(vz, s))

    mode1 = tl.load(visual_mode + i, mask=m, other=0) == 1
    ax = tl.where(mode1, 0.0, ax)
    az = tl.where(mode1, -0.0, az)

    free = (tl.load(free_latch + i, mask=m, other=0.0) != 0.0) \
        | (tl.load(motion_mode + i, mask=m, other=0.0) == 6.0)

    m00 = rx
    m01 = -fx
    m02 = ux
    m10 = -rz
    m11 = fz
    m12 = -uz
    m20 = ry
    m21 = -fy
    m22 = uy

    wx = ax
    wy = -az
    wz = ay

    done = ~m
    for attempt in tl.static_range(5):
        c00, c01, c02, c10, c11, c12, c20, c21, c22 = _q_integrate(
            m00, m01, m02, m10, m11, m12, m20, m21, m22, wx, wy, wz, s)
        accept = free | (c22 >= 0.5) | (attempt == 4)
        take = (~done) & accept
        m00 = tl.where(take, c00, m00)
        m01 = tl.where(take, c01, m01)
        m02 = tl.where(take, c02, m02)
        m10 = tl.where(take, c10, m10)
        m11 = tl.where(take, c11, m11)
        m12 = tl.where(take, c12, m12)
        m20 = tl.where(take, c20, m20)
        m21 = tl.where(take, c21, m21)
        m22 = tl.where(take, c22, m22)
        done = done | take
        retry = ~done
        if attempt < 3:
            ax = tl.where(retry, mul(ax, 0.1), ax)
            az = tl.where(retry, mul(az, 0.1), az)
        else:
            ax = tl.where(retry, 0.0, ax)
            az = tl.where(retry, -0.0, az)
        wx = ax
        wy = -az
        wz = ay

    tl.store(pos + i * 3 + 0, px, mask=m)
    tl.store(pos + i * 3 + 1, py, mask=m)
    tl.store(pos + i * 3 + 2, pz, mask=m)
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


@triton.jit
def live_shock_kernel(landing_shock, response_b6c, n, BLOCK: tl.constexpr):
    pid = tl.program_id(0)
    i = pid * BLOCK + tl.arange(0, BLOCK)
    m = i < n
    tl.store(landing_shock + i,
             tl.maximum(tl.load(landing_shock + i, mask=m, other=0.0),
                        tl.load(response_b6c + i, mask=m, other=0.0)),
             mask=m)
