"""GPU-resident live ray generation, query and payload assembly.

The scalar live path builds ray origins on the CPU, runs a Triton ray kernel,
copies the hits back, and stages the payload back to the GPU.  That is one
device round-trip per substep and it serialises the whole tick.  These kernels
keep the ray generation, cell lookup, nearest-hit search and payload decode on
the device so the eight substeps of a frame can be captured in one graph.

The candidate set is a superset of ``Scene.gather`` (whole cells instead of
deduplicated triangles).  Nearest-hit selection is idempotent over a superset;
ties are resolved by the smallest triangle index, matching ``np.unique`` order
in the scalar path.
"""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, div, mul, sub

# Triton only allows constexpr globals inside kernels.  The Python side
# converts the ray counts back to ``int`` where it needs array shapes.
WHEEL_HEIGHT = tl.constexpr(0.5)
BODY_HALF_HEIGHT = tl.constexpr(0.5)
RAY_WIDTH = tl.constexpr(0.800000011920929)
WIDTH_INSET = tl.constexpr(0.800000011920929)
ORIGIN_LIFT = tl.constexpr(0.5)
PARALLEL_EPSILON = tl.constexpr(0.00010000000474974513)
WALL_NORMAL_Y = tl.constexpr(0.6499999761581421)
SURFACE_MR = tl.constexpr(1)
SURFACE_HW = tl.constexpr(2)

MAIN_RAYS = tl.constexpr(6)      # 0 MR probe, 1 HW probe, 2..5 wheels
EXTRA_RAYS = tl.constexpr(54)    # 0..24 MR samples, 25..49 HW, 50..53 recovery
TOTAL_RAYS = tl.constexpr(60)


@triton.jit
def _store3(ptr, e, ray, count, mask, x, y, z):
    base = (e * count + ray) * 3
    tl.store(ptr + base + 0, x, mask=mask)
    tl.store(ptr + base + 1, y, mask=mask)
    tl.store(ptr + base + 2, z, mask=mask)


@triton.jit
def gen_main_kernel(
    pos, right, fwd, up, out_o, out_m, out_walls, out_ncells,
    raw_half_width, raw_half_length, scale_x, scale_y, wheel_position,
    N: tl.constexpr, BLOCK: tl.constexpr,
):
    i = tl.arange(0, BLOCK)
    mask = i < N
    px = tl.load(pos + i * 3 + 0, mask=mask, other=0.0)
    py = tl.load(pos + i * 3 + 1, mask=mask, other=0.0)
    pz = tl.load(pos + i * 3 + 2, mask=mask, other=0.0)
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
    sx = tl.load(scale_x)
    sy = tl.load(scale_y)
    wp = tl.load(wheel_position)
    unscaled = (sx == 1.0) & (sy == 1.0)
    wp_scaled = tl.where(unscaled, wp, mul(wp, sy))

    half_up_x = mul(ux, BODY_HALF_HEIGHT)
    half_up_y = mul(uy, BODY_HALF_HEIGHT)
    half_up_z = mul(uz, BODY_HALF_HEIGHT)
    tmp_x = mul(mul(fx, raw_l), RAY_WIDTH)
    tmp_y = mul(mul(fy, raw_l), RAY_WIDTH)
    tmp_z = mul(mul(fz, raw_l), RAY_WIDTH)
    probe_x = add(add(px, tmp_x), half_up_x)
    probe_y = add(add(py, tmp_y), half_up_y)
    probe_z = add(add(pz, tmp_z), half_up_z)

    _store3(out_o, i, 0, MAIN_RAYS, mask, probe_x, probe_y, probe_z)
    _store3(out_m, i, 0, MAIN_RAYS, mask,
            mul(half_up_x, -2.0), mul(half_up_y, -2.0), mul(half_up_z, -2.0))
    _store3(out_o, i, 1, MAIN_RAYS, mask, probe_x, probe_y, probe_z)
    _store3(out_m, i, 1, MAIN_RAYS, mask,
            mul(half_up_x, -2.0), mul(half_up_y, -2.0), mul(half_up_z, -2.0))

    side_x = mul(mul(rx, raw_w), wp_scaled)
    side_y = mul(mul(ry, raw_w), wp_scaled)
    side_z = mul(mul(rz, raw_w), wp_scaled)
    ahead_x = mul(mul(fx, raw_l), wp_scaled)
    ahead_y = mul(mul(fy, raw_l), wp_scaled)
    ahead_z = mul(mul(fz, raw_l), wp_scaled)
    lift_x = mul(ux, WHEEL_HEIGHT)
    lift_y = mul(uy, WHEEL_HEIGHT)
    lift_z = mul(uz, WHEEL_HEIGHT)
    wheel_o_x = add(px, lift_x)
    wheel_o_y = add(py, lift_y)
    wheel_o_z = add(pz, lift_z)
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

    for r in tl.static_range(MAIN_RAYS):
        tl.store(out_walls + i * MAIN_RAYS + r, 1, mask=mask)
        tl.store(out_ncells + i * MAIN_RAYS + r, 0, mask=mask)


@triton.jit
def gen_extra_kernel(
    pos, right, fwd, up, kmh,
    main_frac, main_idx, tri_surface,
    out_o, out_m, out_walls, out_ncells,
    raw_half_width, raw_half_length, N: tl.constexpr, BLOCK: tl.constexpr,
    NTRI: tl.constexpr, STRIDE: tl.constexpr, REC: tl.constexpr,
    HAS_SPECIAL: tl.constexpr,
):
    i = tl.arange(0, BLOCK)
    mask = i < N
    px = tl.load(pos + i * 3 + 0, mask=mask, other=0.0)
    py = tl.load(pos + i * 3 + 1, mask=mask, other=0.0)
    pz = tl.load(pos + i * 3 + 2, mask=mask, other=0.0)
    rx = tl.load(right + i * 3 + 0, mask=mask, other=0.0)
    ry = tl.load(right + i * 3 + 1, mask=mask, other=0.0)
    rz = tl.load(right + i * 3 + 2, mask=mask, other=0.0)
    fx = tl.load(fwd + i * 3 + 0, mask=mask, other=0.0)
    fy = tl.load(fwd + i * 3 + 1, mask=mask, other=0.0)
    fz = tl.load(fwd + i * 3 + 2, mask=mask, other=0.0)
    ux = tl.load(up + i * 3 + 0, mask=mask, other=0.0)
    uy = tl.load(up + i * 3 + 1, mask=mask, other=0.0)
    uz = tl.load(up + i * 3 + 2, mask=mask, other=0.0)

    f0 = tl.load(main_frac + i * MAIN_RAYS + 0, mask=mask, other=0.0)
    i0 = tl.load(main_idx + i * MAIN_RAYS + 0, mask=mask, other=-1)
    f1 = tl.load(main_frac + i * MAIN_RAYS + 1, mask=mask, other=0.0)
    i1 = tl.load(main_idx + i * MAIN_RAYS + 1, mask=mask, other=-1)
    v0 = (f0 < float("inf")) & (i0 >= 0)
    v1 = (f1 < float("inf")) & (i1 >= 0)
    s0 = tl.load(tri_surface + i0, mask=v0, other=9)
    s1 = tl.load(tri_surface + i1, mask=v1, other=9)
    mr = v0 & (s0 == SURFACE_MR)
    hw = (~mr) & v1 & (s1 == SURFACE_HW)

    contacts = tl.zeros((BLOCK,), tl.int32)
    grounded = tl.zeros((BLOCK,), tl.int1)
    for w in tl.static_range(4):
        fw = tl.load(main_frac + i * MAIN_RAYS + 2 + w, mask=mask, other=0.0)
        iw = tl.load(main_idx + i * MAIN_RAYS + 2 + w, mask=mask, other=-1)
        ok = (fw < float("inf")) & (iw >= 0)
        contacts += tl.where(ok, 1, 0)
        grounded = grounded | ok
    rec_mask = grounded & (contacts > 0) & (contacts < 4)

    speed = tl.load(kmh + i, mask=mask, other=0.0)
    count = tl.where(speed <= 50.0, 25,
             tl.where(speed <= 100.0, 18,
             tl.where(speed <= 180.0, 14, 10)))
    gcount_mr = tl.max(tl.where(mr, count, 0))
    gcount_hw = tl.max(tl.where(hw, count, 0))
    gcount_mr = tl.maximum(gcount_mr.to(tl.float32), 2.0)
    gcount_hw = tl.maximum(gcount_hw.to(tl.float32), 2.0)
    step_mr = div(2.0, sub(gcount_mr, 1.0))
    step_hw = div(2.0, sub(gcount_hw, 1.0))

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
    center_x = add(px, half_up_x)
    center_y = add(py, half_up_y)
    center_z = add(pz, half_up_z)

    if HAS_SPECIAL:
        for s in tl.static_range(25):
            along_mr = mul(step_mr, float(s))
            fw_mr = add(mul(along_mr, -1.0), 1.0)
            sw_mr = sub(along_mr, 1.0) if (s % 2) == 0 else fw_mr
            ox = add(center_x, mul(half_l_x, fw_mr))
            oy = add(center_y, mul(half_l_y, fw_mr))
            oz = add(center_z, mul(half_l_z, fw_mr))
            ox = add(ox, mul(half_w_x, sw_mr))
            oy = add(oy, mul(half_w_y, sw_mr))
            oz = add(oz, mul(half_w_z, sw_mr))
            live = mask & mr & (float(s) < count)
            _store3(out_o, i, s, STRIDE, live, ox, oy, oz)
            _store3(out_m, i, s, STRIDE, live,
                    mul(half_up_x, -2.0), mul(half_up_y, -2.0), mul(half_up_z, -2.0))
            tl.store(out_walls + i * STRIDE + s, 0, mask=mask)
            tl.store(out_ncells + i * STRIDE + s, 0, mask=mask)

            along_hw = mul(step_hw, float(s))
            fw_hw = add(mul(along_hw, -1.0), 1.0)
            sw_hw = sub(along_hw, 1.0) if (s % 2) == 0 else fw_hw
            ox = add(center_x, mul(half_l_x, fw_hw))
            oy = add(center_y, mul(half_l_y, fw_hw))
            oz = add(center_z, mul(half_l_z, fw_hw))
            ox = add(ox, mul(half_w_x, sw_hw))
            oy = add(oy, mul(half_w_y, sw_hw))
            oz = add(oz, mul(half_w_z, sw_hw))
            live = mask & hw & (float(s) < count)
            _store3(out_o, i, 25 + s, STRIDE, live, ox, oy, oz)
            _store3(out_m, i, 25 + s, STRIDE, live,
                    mul(half_up_x, -10.0), mul(half_up_y, -10.0), mul(half_up_z, -10.0))
            tl.store(out_walls + i * STRIDE + 25 + s, 0, mask=mask)
            tl.store(out_ncells + i * STRIDE + 25 + s, 0, mask=mask)

    for w in tl.static_range(4):
        side_sign = 1.0 if (w % 2) == 0 else -1.0
        ahead_sign = 1.0 if w < 2 else -1.0
        ox = add(px, mul(mul(mul(rx, raw_w), side_sign), WIDTH_INSET))
        oy = add(py, mul(mul(mul(ry, raw_w), side_sign), WIDTH_INSET))
        oz = add(pz, mul(mul(mul(rz, raw_w), side_sign), WIDTH_INSET))
        ox = add(ox, mul(mul(mul(fx, raw_l), ahead_sign), WIDTH_INSET))
        oy = add(oy, mul(mul(mul(fy, raw_l), ahead_sign), WIDTH_INSET))
        oz = add(oz, mul(mul(mul(fz, raw_l), ahead_sign), WIDTH_INSET))
        ox = add(ox, mul(ux, ORIGIN_LIFT))
        oy = add(oy, mul(uy, ORIGIN_LIFT))
        oz = add(oz, mul(uz, ORIGIN_LIFT))
        oy = add(oy, 1.0)
        live = mask & rec_mask
        _store3(out_o, i, REC + w, STRIDE, live, ox, oy, oz)
        _store3(out_m, i, REC + w, STRIDE, live, 0.0, -2.0, 0.0)
        tl.store(out_walls + i * STRIDE + REC + w, 0, mask=mask)
        tl.store(out_ncells + i * STRIDE + REC + w, 0, mask=mask)


@triton.jit
def query_rays_kernel(
    origin, move, walls, ncells,
    tri_a, tri_ab, tri_ac, tri_ny,
    grid_off, grid_items,
    out_frac, out_idx, overflow,
    count, gx0, gy0, gw, gh,
    K: tl.constexpr, MAX_CELLS: tl.constexpr, NTRI: tl.constexpr,
    BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < count
    ox = tl.load(origin + offs * 3 + 0, mask=mask, other=0.0)
    oy = tl.load(origin + offs * 3 + 1, mask=mask, other=0.0)
    oz = tl.load(origin + offs * 3 + 2, mask=mask, other=0.0)
    mx = tl.load(move + offs * 3 + 0, mask=mask, other=0.0)
    my = tl.load(move + offs * 3 + 1, mask=mask, other=0.0)
    mz = tl.load(move + offs * 3 + 2, mask=mask, other=0.0)
    allow = tl.load(walls + offs, mask=mask, other=1) > 0

    ex = add(ox, mx)
    ey = add(oy, my)
    ez = add(oz, mz)
    min_x = mul(tl.minimum(ox, ex), 0.25)
    max_x = mul(tl.maximum(ox, ex), 0.25)
    min_y = mul(-tl.maximum(oz, ez), 0.25)
    max_y = mul(-tl.minimum(oz, ez), 0.25)
    x0 = min_x.to(tl.int32)
    x1 = max_x.to(tl.int32)
    y0 = min_y.to(tl.int32)
    y1 = max_y.to(tl.int32)
    span_x = x1 - x0 + 1
    span_y = y1 - y0 + 1
    nc = span_x * span_y
    tl.store(ncells + offs, nc, mask=mask)
    over = mask & (nc > MAX_CELLS)
    if tl.max(over.to(tl.int32)) > 0:
        tl.atomic_max(overflow, 1)

    best = tl.full((BLOCK,), float("inf"), tl.float32)
    best_i = tl.full((BLOCK,), -1, tl.int32)
    for k in range(MAX_CELLS):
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
        for s in range(K):
            cand = inside & (s < cnt)
            i = tl.load(grid_items + start + s, mask=cand, other=NTRI)
            ax = tl.load(tri_a + i * 3 + 0, mask=mask, other=0.0)
            ay = tl.load(tri_a + i * 3 + 1, mask=mask, other=0.0)
            az = tl.load(tri_a + i * 3 + 2, mask=mask, other=0.0)
            abx = tl.load(tri_ab + i * 3 + 0, mask=mask, other=0.0)
            aby = tl.load(tri_ab + i * 3 + 1, mask=mask, other=0.0)
            abz = tl.load(tri_ab + i * 3 + 2, mask=mask, other=0.0)
            acx = tl.load(tri_ac + i * 3 + 0, mask=mask, other=0.0)
            acy = tl.load(tri_ac + i * 3 + 1, mask=mask, other=0.0)
            acz = tl.load(tri_ac + i * 3 + 2, mask=mask, other=0.0)
            px = sub(mul(my, acz), mul(mz, acy))
            py = sub(mul(mz, acx), mul(mx, acz))
            pz = sub(mul(mx, acy), mul(my, acx))
            det = add(add(mul(abx, px), mul(aby, py)), mul(abz, pz))
            bad = (det > -PARALLEL_EPSILON) & (det < PARALLEL_EPSILON)
            inv = div(1.0, det)
            dx = sub(ox, ax)
            dy = sub(oy, ay)
            dz = sub(oz, az)
            u = mul(add(add(mul(dx, px), mul(dy, py)), mul(dz, pz)), inv)
            bad = bad | (u < 0.0) | (u > 1.0)
            cx2 = sub(mul(dy, abz), mul(dz, aby))
            cy2 = sub(mul(dz, abx), mul(dx, abz))
            cz2 = sub(mul(dx, aby), mul(dy, abx))
            v = mul(add(add(mul(mx, cx2), mul(my, cy2)), mul(mz, cz2)), inv)
            bad = bad | (v < 0.0) | (add(u, v) > 1.0)
            t = mul(add(add(mul(acx, cx2), mul(acy, cy2)), mul(acz, cz2)), inv)
            bad = bad | (t < 0.0) | (t > 1.0)
            bad = bad | ((~allow)
                         & (tl.load(tri_ny + i, mask=mask, other=0.0)
                            < WALL_NORMAL_Y))
            t = tl.where(bad, float("inf"), t)
            take = (t < best) | ((t == best) & (i < best_i))
            best = tl.where(take, t, best)
            best_i = tl.where(take, i, best_i)

    tl.store(out_frac + offs, best, mask=mask)
    tl.store(out_idx + offs, best_i, mask=mask)


@triton.jit
def build_payload_kernel(
    main_o, main_m, main_frac, main_idx, extra_frac, extra_idx,
    tri_normal, tri_surface, tri_factor,
    kmh,
    mr_match, hw_match, mr_valid, mr_norm, hw_valid, hw_norm,
    w_valid, w_point, w_normal, w_surface, w_road_factor,
    w_rail, w_obs, w_aux, w_sv,
    rec_valid, rec_hit, grounded,
    N: tl.constexpr, NTRI: tl.constexpr, STRIDE: tl.constexpr,
    REC: tl.constexpr, HAS_SPECIAL: tl.constexpr,
):
    e = tl.program_id(0)
    m = e < N
    base = e * MAIN_RAYS

    f0 = tl.load(main_frac + base + 0, mask=m)
    i0 = tl.load(main_idx + base + 0, mask=m)
    f1 = tl.load(main_frac + base + 1, mask=m)
    i1 = tl.load(main_idx + base + 1, mask=m)
    v0 = m & (f0 < float("inf")) & (i0 >= 0)
    v1 = m & (f1 < float("inf")) & (i1 >= 0)
    s0 = tl.load(tri_surface + i0, mask=v0, other=9)
    s1 = tl.load(tri_surface + i1, mask=v1, other=9)
    mr = v0 & (s0 == SURFACE_MR)
    hw = (~mr) & v1 & (s1 == SURFACE_HW)
    tl.store(mr_match + e, tl.where(mr, 1, 0), mask=m)
    tl.store(hw_match + e, tl.where(hw, 1, 0), mask=m)

    contacts = 0
    for w in tl.static_range(4):
        fw = tl.load(main_frac + base + 2 + w, mask=m)
        iw = tl.load(main_idx + base + 2 + w, mask=m)
        ok = m & (fw < float("inf")) & (iw >= 0)
        contacts += tl.where(ok, 1, 0)
        ox = tl.load(main_o + (base + 2 + w) * 3 + 0, mask=m)
        oy = tl.load(main_o + (base + 2 + w) * 3 + 1, mask=m)
        oz = tl.load(main_o + (base + 2 + w) * 3 + 2, mask=m)
        mx = tl.load(main_m + (base + 2 + w) * 3 + 0, mask=m)
        my = tl.load(main_m + (base + 2 + w) * 3 + 1, mask=m)
        mz = tl.load(main_m + (base + 2 + w) * 3 + 2, mask=m)
        px = add(ox, mul(mx, fw))
        py = add(oy, mul(my, fw))
        pz = add(oz, mul(mz, fw))
        nx = tl.load(tri_normal + iw * 3 + 0, mask=ok, other=0.0)
        ny = tl.load(tri_normal + iw * 3 + 1, mask=ok, other=0.0)
        nz = tl.load(tri_normal + iw * 3 + 2, mask=ok, other=0.0)
        surf = tl.load(tri_surface + iw, mask=ok, other=9)
        fact = tl.load(tri_factor + iw, mask=ok, other=1.0)
        tl.store(w_valid + e * 4 + w, tl.where(ok, 1, 0), mask=m)
        tl.store(w_point + (e * 4 + w) * 3 + 0, tl.where(ok, px, 0.0), mask=m)
        tl.store(w_point + (e * 4 + w) * 3 + 1, tl.where(ok, py, 0.0), mask=m)
        tl.store(w_point + (e * 4 + w) * 3 + 2, tl.where(ok, pz, 0.0), mask=m)
        tl.store(w_normal + (e * 4 + w) * 3 + 0, nx, mask=m)
        tl.store(w_normal + (e * 4 + w) * 3 + 1, ny, mask=m)
        tl.store(w_normal + (e * 4 + w) * 3 + 2, nz, mask=m)
        tl.store(w_surface + e * 4 + w, surf, mask=m)
        tl.store(w_road_factor + e * 4 + w, fact, mask=m)
        tl.store(w_rail + e * 4 + w, 0, mask=m)
        tl.store(w_obs + e * 4 + w, 0, mask=m)
        tl.store(w_aux + (e * 4 + w) * 3 + 0, 0.0, mask=m)
        tl.store(w_aux + (e * 4 + w) * 3 + 1, 1.0, mask=m)
        tl.store(w_aux + (e * 4 + w) * 3 + 2, 0.0, mask=m)
        tl.store(w_sv + (e * 4 + w) * 3 + 0, 0.0, mask=m)
        tl.store(w_sv + (e * 4 + w) * 3 + 1, 0.0, mask=m)
        tl.store(w_sv + (e * 4 + w) * 3 + 2, 0.0, mask=m)

    speed = tl.load(kmh + e, mask=m, other=0.0)
    count = tl.where(speed <= 50.0, 25,
             tl.where(speed <= 100.0, 18,
             tl.where(speed <= 180.0, 14, 10)))
    if HAS_SPECIAL:
        for s in tl.static_range(25):
            take = m & mr & (float(s) < count)
            fr = tl.load(extra_frac + e * STRIDE + s, mask=take, other=0.0)
            ix = tl.load(extra_idx + e * STRIDE + s, mask=take, other=-1)
            ok = take & (fr < float("inf")) & (ix >= 0)
            surf = tl.load(tri_surface + ix, mask=ok, other=9)
            ok = ok & (surf == SURFACE_MR)
            tl.store(mr_valid + e * 25 + s, tl.where(ok, 1, 0), mask=m)
            tl.store(mr_norm + (e * 25 + s) * 3 + 0,
                     tl.load(tri_normal + ix * 3 + 0, mask=ok, other=0.0), mask=m)
            tl.store(mr_norm + (e * 25 + s) * 3 + 1,
                     tl.load(tri_normal + ix * 3 + 1, mask=ok, other=0.0), mask=m)
            tl.store(mr_norm + (e * 25 + s) * 3 + 2,
                     tl.load(tri_normal + ix * 3 + 2, mask=ok, other=0.0), mask=m)

            take = m & hw & (float(s) < count)
            fr = tl.load(extra_frac + e * STRIDE + 25 + s, mask=take, other=0.0)
            ix = tl.load(extra_idx + e * STRIDE + 25 + s, mask=take, other=-1)
            ok = take & (fr < float("inf")) & (ix >= 0)
            surf = tl.load(tri_surface + ix, mask=ok, other=9)
            ok = ok & (surf == SURFACE_HW)
            tl.store(hw_valid + e * 25 + s, tl.where(ok, 1, 0), mask=m)
            tl.store(hw_norm + (e * 25 + s) * 3 + 0,
                     tl.load(tri_normal + ix * 3 + 0, mask=ok, other=0.0), mask=m)
            tl.store(hw_norm + (e * 25 + s) * 3 + 1,
                     tl.load(tri_normal + ix * 3 + 1, mask=ok, other=0.0), mask=m)
            tl.store(hw_norm + (e * 25 + s) * 3 + 2,
                     tl.load(tri_normal + ix * 3 + 2, mask=ok, other=0.0), mask=m)

    rec_ok = m & (contacts > 0) & (contacts < 4)
    for w in tl.static_range(4):
        hit = tl.load(main_frac + base + 2 + w, mask=m)
        hidx = tl.load(main_idx + base + 2 + w, mask=m)
        wheel_ok = m & (hit < float("inf")) & (hidx >= 0)
        take = rec_ok & (~wheel_ok)
        fr = tl.load(extra_frac + e * STRIDE + REC + w, mask=take, other=0.0)
        ix = tl.load(extra_idx + e * STRIDE + REC + w, mask=take, other=-1)
        ok = take & (fr < float("inf")) & (ix >= 0)
        tl.store(rec_valid + e * 4 + w, tl.where(take, 1, 0), mask=m)
        tl.store(rec_hit + e * 4 + w, tl.where(ok, 1, 0), mask=m)

    tl.store(grounded + e, tl.where(contacts > 0, 1.0, 0.0), mask=m)
