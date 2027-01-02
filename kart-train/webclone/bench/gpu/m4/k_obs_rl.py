"""Zero-copy GPU kernels and device structures for the KartSim RL environment.

Provides:
- ``GpuRayGrid``: GPU 4 m XZ cell grid + 30 m ground probe + 11-ray 15-step
  terrain-following lidar & binary-search drop probe + O(ray_length) slab DDA
  general ray query (no ``MAX_CELLS`` or ``K`` cap).
- ``GpuTrackMeta`` & ``GpuKsvRef``: GPU route graph, gate crossing, polyline
  projection, glitched-rewind repair, shortcut tracking, finish distances, and
  KSV pace/line reference tables.
- Triton kernels for batched action decoding + finish-drift guard, ``PageInput``
  edge-triggered key dispatch, ``frame_pre``, ``frame_end``,
  ``update_mode_inventory``, ``post_frame`` (``Anim`` state machine),
  ``finish_action`` rewards/termination, 82-dim observation assembly, and
  per-env Mulberry32 GPU-resident auto-reset.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import torch
import triton
import triton.language as tl
from triton.language.extra import libdevice

from ops import add, div, mul, ray_sum, sqrt, static_ray_parallel, sub

OBS_DIM = 160
OBS_V2_DIM = 176
N_GATES = 5
N_RAYS = 11
RAY_DEG = (-90, -60, -40, -25, -12, 0, 12, 25, 40, 60, 90)
RAY_COS = tuple(math.cos(math.radians(x)) for x in RAY_DEG)
RAY_SIN = tuple(math.sin(math.radians(x)) for x in RAY_DEG)
RAY_RANGE = tuple(30.0 if abs(x) >= 60 else 80.0 for x in RAY_DEG)
RAY_STEPS = (2.0, 2.0, 3.0, 3.0, 4.0, 4.0, 5.0, 5.0, 6.0, 6.0, 8.0, 8.0, 8.0, 8.0, 8.0)

CELL_FACTOR = 67108864
PARALLEL_EPSILON = tl.constexpr(0.00010000000474974513)
FLOOR_NORMAL_Y = 0.6499999761581421
HEIGHT_EPSILON = tl.constexpr(0.01)
FALL_PROBE_M = tl.constexpr(30.0)
PHYSICS_SUBSTEP = tl.constexpr(0.0020000000949949026)
BOOSTER_SLOT = tl.constexpr(6)
TEAM_BOOSTER_SLOT = tl.constexpr(14)

REWARD_PER_M = tl.constexpr(0.05)
FALL_PENALTY = tl.constexpr(5.0)
STALL_PENALTY = tl.constexpr(3.0)
RESCUE_PENALTY_M = tl.constexpr(2.5)
RESCUE_LIMIT = tl.constexpr(3)
REVERSE_LIMIT_M = tl.constexpr(40.0)
CREEP_MIN_M = tl.constexpr(20.0)
ROUTE_REWIND_M = tl.constexpr(20.0)


def _f32(x) -> float:
    return float(np.float32(x))


# ============================================================================
# Mulberry32 GPU PRNG (bit-identical to env-server.ts)
# ============================================================================

@triton.jit
def _mulberry32_next(state):
    """Advance uint32 state (stored in int64) and return (new_state, uniform_f64)."""
    s = (state + 0x6D2B79F5) & 0xFFFFFFFF
    t = s
    t = ((t ^ (t >> 15)) * (t | 1)) & 0xFFFFFFFF
    t2 = ((t ^ (t >> 7)) * (t | 61)) & 0xFFFFFFFF
    t = (t ^ ((t + t2) & 0xFFFFFFFF)) & 0xFFFFFFFF
    u = (t ^ (t >> 14)) & 0xFFFFFFFF
    val = u.to(tl.float64) * (1.0 / 4294967296.0)
    return s, val


# ============================================================================
# Inline float32 / route / basis math helpers
# ============================================================================

@triton.jit
def _u32(x):
    return x.to(tl.int64) & 0xFFFFFFFF


@triton.jit
def _route_dot(ax, ay, az, bx, by, bz):
    x = mul(ax, bx)
    z = mul(sub(0.0, az), sub(0.0, bz))
    y = mul(ay, by)
    return add(add(x, z), y)


@triton.jit
def _route_len(vx, vy, vz):
    x2 = mul(vx, vx)
    z2 = mul(vz, vz)
    y2 = mul(vy, vy)
    return sqrt(add(add(x2, z2), y2))


@triton.jit
def _route_unit(vx, vy, vz):
    l = _route_len(vx, vy, vz)
    zero = l == 0.0
    nz = sub(0.0, vz)
    ux = tl.where(zero, 1.0, div(vx, l))
    uy = tl.where(zero, 1.0, div(vy, l))
    uz = tl.where(zero, -1.0, sub(0.0, div(nz, l)))
    return ux, uy, uz


@triton.jit
def _cross_client(ax, ay, az, bx, by, bz):
    az_neg = sub(0.0, az)
    bz_neg = sub(0.0, bz)
    cx = sub(mul(az_neg, by), mul(ay, bz_neg))
    enc_z = sub(mul(ay, bx), mul(ax, by))
    cy = sub(mul(ax, bz_neg), mul(az_neg, bx))
    return cx, cy, sub(0.0, enc_z)


@triton.jit
def _cross3_std(ax, ay, az, bx, by, bz):
    return (
        sub(mul(ay, bz), mul(az, by)),
        sub(mul(az, bx), mul(ax, bz)),
        sub(mul(ax, by), mul(ay, bx)),
    )


@triton.jit
def _norm3_reset(vx, vy, vz):
    lsq = add(add(mul(vx, vx), mul(vy, vy)), mul(vz, vz))
    l = sqrt(lsq)
    z = l == 0.0
    return (
        tl.where(z, 1.0, div(vx, l)),
        tl.where(z, 1.0, div(vy, l)),
        tl.where(z, 1.0, div(vz, l)),
    )


@triton.jit
def _reset_basis_from_forward(ffx, ffy, ffz):
    """Exact port of resetVehicleFromRoute (reset-runtime.ts:89-99)."""
    fw_x = ffx
    fw_y = sub(0.0, ffz)
    fw_z = ffy
    rv_x = sub(0.0, fw_x)
    rv_y = sub(0.0, fw_y)
    rv_z = sub(0.0, fw_z)
    cr_x, cr_y, cr_z = _cross3_std(rv_x, rv_y, rv_z, 0.0, 0.0, 1.0)
    rt_x, rt_y, rt_z = _norm3_reset(cr_x, cr_y, cr_z)
    cu_x, cu_y, cu_z = _cross3_std(rt_x, rt_y, rt_z, rv_x, rv_y, rv_z)
    up_x, up_y, up_z = _norm3_reset(cu_x, cu_y, cu_z)
    # setBodyBasis([ [rt.x, rv.x, up.x], [rt.y, rv.y, up.y], [rt.z, rv.z, up.z] ])
    body_rx = rt_x
    body_ry = rt_z
    body_rz = sub(0.0, rt_y)
    body_fx = sub(0.0, rv_x)
    body_fy = sub(0.0, rv_z)
    body_fz = rv_y
    body_ux = up_x
    body_uy = up_z
    body_uz = sub(0.0, up_y)
    return body_rx, body_ry, body_rz, body_fx, body_fy, body_fz, body_ux, body_uy, body_uz


# ============================================================================
# GPU RayGrid + Lidar / Ground / DDA Kernels
# ============================================================================

@triton.jit
def _ray_v_z(mz, cz, PHYSICS_VERSION: tl.constexpr):
    # Web routeDot rounds Z before the product, even for double-precision lidar.
    if PHYSICS_VERSION == 1:
        return (mz * cz.to(tl.float64)).to(tl.float32)
    return mul(mz.to(tl.float32), cz)


@triton.jit
def _query_cell_box(
    ox, oy, oz, mx, my, mz, active,
    tri_ax, tri_ay, tri_az,
    tri_abx, tri_aby, tri_abz,
    tri_acx, tri_acy, tri_acz,
    tri_min_y, tri_max_y,
    cell_min_y, cell_max_y,
    start_ptr, items_ptr,
    x0, y0, width, height, ntri,
    BLOCK: tl.constexpr,
    FP32: tl.constexpr = False,
    PHYSICS_VERSION: tl.constexpr = 2,
):
    """Exact port of RayGrid.queryBest (ray-grid.ts) with runtime cell/tri loops."""
    finite = (
        active
        & (ox == ox) & (oy == oy) & (oz == oz)
        & (mx == mx) & (my == my) & (mz == mz)
        & (tl.abs(ox) < 1e20) & (tl.abs(oy) < 1e20) & (tl.abs(oz) < 1e20)
    )
    if FP32:
        end_x = (ox + mx).to(tl.float32)
        end_y = (oy + my).to(tl.float32)
        end_z = (oz + mz).to(tl.float32)
    else:
        end_x = (ox + mx).to(tl.float32).to(tl.float64)
        end_y = (oy + my).to(tl.float32).to(tl.float64)
        end_z = (oz + mz).to(tl.float32).to(tl.float64)

    ray_min_y = tl.minimum(oy, end_y) - 0.01
    ray_max_y = tl.maximum(oy, end_y) + 0.01

    c_min_x = mul(tl.minimum(ox, end_x).to(tl.float32), 0.25).to(tl.int32)
    c_max_x = mul(tl.maximum(ox, end_x).to(tl.float32), 0.25).to(tl.int32)
    c_min_y = mul((-tl.maximum(oz, end_z)).to(tl.float32), 0.25).to(tl.int32)
    c_max_y = mul((-tl.minimum(oz, end_z)).to(tl.float32), 0.25).to(tl.int32)

    min_x = tl.maximum(c_min_x, x0) - x0
    max_x = tl.minimum(c_max_x, x0 + width - 1) - x0
    min_y = tl.maximum(c_min_y, y0) - y0
    max_y = tl.minimum(c_max_y, y0 + height - 1) - y0

    span_x = tl.where(finite & (max_x >= min_x) & (max_y >= min_y), max_x - min_x + 1, 0)
    span_y = tl.where(finite & (max_x >= min_x) & (max_y >= min_y), max_y - min_y + 1, 0)
    ncells = span_x * span_y
    max_nc = tl.max(ncells, axis=0)

    best = tl.full((BLOCK,), float("inf"), tl.float32)
    safe_sx = tl.maximum(span_x, 1)

    k = 0
    while k < max_nc:
        in_cell = finite & (k < ncells)
        cx = min_x + (k % safe_sx)
        cy = min_y + (k // safe_sx)
        cell = cy * width + cx
        c_min = tl.load(cell_min_y + cell, mask=in_cell, other=float("inf"))
        c_max = tl.load(cell_max_y + cell, mask=in_cell, other=float("-inf"))
        y_ok = in_cell & (~((c_max < ray_min_y) | (ray_max_y < c_min)))
        j_start = tl.load(start_ptr + cell, mask=y_ok, other=0)
        j_end = tl.load(start_ptr + cell + 1, mask=y_ok, other=0)
        cnt = tl.where(y_ok, j_end - j_start, 0)
        max_cnt = tl.max(cnt, axis=0)

        s = 0
        while s < max_cnt:
            cand = y_ok & (s < cnt)
            idx = tl.load(items_ptr + j_start + s, mask=cand, other=ntri)
            tmin = tl.load(tri_min_y + idx, mask=cand, other=float("inf"))
            tmax = tl.load(tri_max_y + idx, mask=cand, other=float("-inf"))
            tok = cand & (~((tmax < ray_min_y) | (ray_max_y < tmin)))

            ax = tl.load(tri_ax + idx, mask=tok, other=0.0)
            ay = tl.load(tri_ay + idx, mask=tok, other=0.0)
            az = tl.load(tri_az + idx, mask=tok, other=0.0)
            abx = tl.load(tri_abx + idx, mask=tok, other=0.0)
            aby = tl.load(tri_aby + idx, mask=tok, other=0.0)
            abz = tl.load(tri_abz + idx, mask=tok, other=0.0)
            acx = tl.load(tri_acx + idx, mask=tok, other=0.0)
            acy = tl.load(tri_acy + idx, mask=tok, other=0.0)
            acz = tl.load(tri_acz + idx, mask=tok, other=0.0)

            if FP32:
                px = sub(my * acz, mz * acy)
                py = sub(mz * acx, mx * acz)
                pz = sub(mx * acy, my * acx)
            else:
                px = sub((my * acz.to(tl.float64)).to(tl.float32), (mz * acy.to(tl.float64)).to(tl.float32))
                py = sub((mz * acx.to(tl.float64)).to(tl.float32), (mx * acz.to(tl.float64)).to(tl.float32))
                pz = sub((mx * acy.to(tl.float64)).to(tl.float32), (my * acx.to(tl.float64)).to(tl.float32))
            det = ray_sum(mul(abx, px), mul(aby, py), mul(abz, pz), PHYSICS_VERSION)
            det_ok = tok & (~static_ray_parallel(det, PHYSICS_VERSION))
            inv = tl.where(det_ok, (1.0 / det) if FP32 else (1.0 / det.to(tl.float64)).to(tl.float32), 0.0)

            sx = (ox - ax).to(tl.float32)
            sy = (oy - ay).to(tl.float32)
            sz = (oz - az).to(tl.float32)
            u = mul(ray_sum(mul(sx, px), mul(sy, py), mul(sz, pz), PHYSICS_VERSION), inv)
            u_ok = det_ok & (u >= 0.0) & (u <= 1.0)

            cx2 = sub(mul(sy, abz), mul(sz, aby))
            cy2 = sub(mul(sz, abx), mul(sx, abz))
            cz2 = sub(mul(sx, aby), mul(sy, abx))
            if FP32:
                v = mul(ray_sum(mx * cx2, my * cy2, mz * cz2, PHYSICS_VERSION), inv)
            else:
                v = mul(ray_sum(
                    (mx * cx2.to(tl.float64)).to(tl.float32),
                    (my * cy2.to(tl.float64)).to(tl.float32),
                    _ray_v_z(mz, cz2, PHYSICS_VERSION), PHYSICS_VERSION), inv)
            v_ok = u_ok & (v >= 0.0) & (add(u, v) <= 1.0)
            frac = mul(ray_sum(mul(acx, cx2), mul(acy, cy2), mul(acz, cz2), PHYSICS_VERSION), inv)
            hit_ok = v_ok & (frac >= 0.0) & (frac <= 1.0) & (~(frac > best))
            best = tl.where(hit_ok, frac, best)
            s += 1
        k += 1

    return best


@triton.jit
def query_rays_dda_kernel(
    origin_ptr, move_ptr, walls_ptr, out_frac_ptr, count,
    tri_ax, tri_ay, tri_az,
    tri_abx, tri_aby, tri_abz,
    tri_acx, tri_acy, tri_acz,
    tri_min_y, tri_max_y,
    cell_min_y, cell_max_y,
    all_start, all_items, floor_start, floor_items,
    x0, y0, width, height, ntri,
    BLOCK: tl.constexpr,
    FP32: tl.constexpr = False,
    PHYSICS_VERSION: tl.constexpr = 2,
):
    """O(ray_length) slab-DDA ray query supporting arbitrary long rays (60-500m+).

    Splits long horizontal rays into <=8m slabs along ``t in [0, 1]`` so each
    slab visits only local 4m cells (handling the ``Math.trunc`` seam around 0
    identically to ``StaticTrackSurface``) and exits early once ``best <= t1``.
    """
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < count

    ox = tl.load(origin_ptr + offs * 3 + 0, mask=mask, other=0.0).to(tl.float64)
    oy = tl.load(origin_ptr + offs * 3 + 1, mask=mask, other=0.0).to(tl.float64)
    oz = tl.load(origin_ptr + offs * 3 + 2, mask=mask, other=0.0).to(tl.float64)
    mx = tl.load(move_ptr + offs * 3 + 0, mask=mask, other=0.0).to(tl.float64)
    my = tl.load(move_ptr + offs * 3 + 1, mask=mask, other=0.0).to(tl.float64)
    mz = tl.load(move_ptr + offs * 3 + 2, mask=mask, other=0.0).to(tl.float64)
    inc_walls = tl.load(walls_ptr + offs, mask=mask, other=0) != 0

    finite = (
        mask
        & (ox == ox) & (oy == oy) & (oz == oz)
        & (mx == mx) & (my == my) & (mz == mz)
        & (tl.abs(ox) < 1e20) & (tl.abs(oy) < 1e20) & (tl.abs(oz) < 1e20)
    )
    horiz = libdevice.hypot(mx, mz)
    n_slabs = tl.where(finite, tl.maximum(1, libdevice.ceil(horiz / 8.0).to(tl.int32)), 0)
    max_slabs = tl.max(n_slabs, axis=0)
    best = tl.full((BLOCK,), float("inf"), tl.float32)

    slab = tl.zeros((), tl.int32)
    while slab < max_slabs:
        t0 = slab.to(tl.float64) / tl.maximum(n_slabs, 1).to(tl.float64)
        t1 = (slab + 1).to(tl.float64) / tl.maximum(n_slabs, 1).to(tl.float64)
        active = finite & (slab < n_slabs) & (best.to(tl.float64) > t0)
        if tl.max(active.to(tl.int32), axis=0) > 0:
            s0x = ox + mx * t0
            s0y = oy + my * t0
            s0z = oz + mz * t0
            s1x = ox + mx * t1
            s1y = oy + my * t1
            s1z = oz + mz * t1

            ray_min_y = tl.minimum(s0y, s1y) - 0.02
            ray_max_y = tl.maximum(s0y, s1y) + 0.02
            c_min_x = mul(tl.minimum(s0x, s1x).to(tl.float32), 0.25).to(tl.int32)
            c_max_x = mul(tl.maximum(s0x, s1x).to(tl.float32), 0.25).to(tl.int32)
            c_min_y = mul((-tl.maximum(s0z, s1z)).to(tl.float32), 0.25).to(tl.int32)
            c_max_y = mul((-tl.minimum(s0z, s1z)).to(tl.float32), 0.25).to(tl.int32)

            min_x = tl.maximum(c_min_x, x0) - x0
            max_x = tl.minimum(c_max_x, x0 + width - 1) - x0
            min_y = tl.maximum(c_min_y, y0) - y0
            max_y = tl.minimum(c_max_y, y0 + height - 1) - y0

            ok_box = active & (max_x >= min_x) & (max_y >= min_y)
            span_x = tl.where(ok_box, max_x - min_x + 1, 0)
            span_y = tl.where(ok_box, max_y - min_y + 1, 0)
            ncells = span_x * span_y
            max_nc = tl.max(ncells, axis=0)
            safe_sx = tl.maximum(span_x, 1)

            k = 0
            while k < max_nc:
                in_cell = ok_box & (k < ncells)
                cx = min_x + (k % safe_sx)
                cy = min_y + (k // safe_sx)
                cell = cy * width + cx
                c_min = tl.load(cell_min_y + cell, mask=in_cell, other=float("inf"))
                c_max = tl.load(cell_max_y + cell, mask=in_cell, other=float("-inf"))
                y_ok = in_cell & (~((c_max < ray_min_y) | (ray_max_y < c_min)))

                js_w = tl.load(all_start + cell, mask=y_ok & inc_walls, other=0)
                je_w = tl.load(all_start + cell + 1, mask=y_ok & inc_walls, other=0)
                js_f = tl.load(floor_start + cell, mask=y_ok & (~inc_walls), other=0)
                je_f = tl.load(floor_start + cell + 1, mask=y_ok & (~inc_walls), other=0)
                j_start = tl.where(inc_walls, js_w, js_f)
                j_end = tl.where(inc_walls, je_w, je_f)
                cnt = tl.where(y_ok, j_end - j_start, 0)
                max_cnt = tl.max(cnt, axis=0)

                s = 0
                while s < max_cnt:
                    cand = y_ok & (s < cnt)
                    idx_w = tl.load(all_items + j_start + s, mask=cand & inc_walls, other=ntri)
                    idx_f = tl.load(floor_items + j_start + s, mask=cand & (~inc_walls), other=ntri)
                    idx = tl.where(inc_walls, idx_w, idx_f)

                    ax = tl.load(tri_ax + idx, mask=cand, other=0.0)
                    ay = tl.load(tri_ay + idx, mask=cand, other=0.0)
                    az = tl.load(tri_az + idx, mask=cand, other=0.0)
                    abx = tl.load(tri_abx + idx, mask=cand, other=0.0)
                    aby = tl.load(tri_aby + idx, mask=cand, other=0.0)
                    abz = tl.load(tri_abz + idx, mask=cand, other=0.0)
                    acx = tl.load(tri_acx + idx, mask=cand, other=0.0)
                    acy = tl.load(tri_acy + idx, mask=cand, other=0.0)
                    acz = tl.load(tri_acz + idx, mask=cand, other=0.0)

                    px = sub((my * acz.to(tl.float64)).to(tl.float32),
                             (mz * acy.to(tl.float64)).to(tl.float32))
                    py = sub((mz * acx.to(tl.float64)).to(tl.float32),
                             (mx * acz.to(tl.float64)).to(tl.float32))
                    pz = sub((mx * acy.to(tl.float64)).to(tl.float32),
                             (my * acx.to(tl.float64)).to(tl.float32))
                    det = ray_sum(mul(abx, px), mul(aby, py), mul(abz, pz), PHYSICS_VERSION)
                    det_ok = cand & (~static_ray_parallel(det, PHYSICS_VERSION))
                    inv = tl.where(det_ok, (1.0 / det.to(tl.float64)).to(tl.float32), 0.0)

                    sx = (ox - ax).to(tl.float32)
                    sy = (oy - ay).to(tl.float32)
                    sz = (oz - az).to(tl.float32)
                    u = mul(ray_sum(mul(sx, px), mul(sy, py), mul(sz, pz), PHYSICS_VERSION), inv)
                    u_ok = det_ok & (u >= 0.0) & (u <= 1.0)

                    cx2 = sub(mul(sy, abz), mul(sz, aby))
                    cy2 = sub(mul(sz, abx), mul(sx, abz))
                    cz2 = sub(mul(sx, aby), mul(sy, abx))
                    v = mul(
                        ray_sum(
                            (mx * cx2.to(tl.float64)).to(tl.float32),
                            (my * cy2.to(tl.float64)).to(tl.float32),
                            _ray_v_z(mz, cz2, PHYSICS_VERSION), PHYSICS_VERSION,
                        ),
                        inv,
                    )
                    v_ok = u_ok & (v >= 0.0) & (add(u, v) <= 1.0)
                    frac = mul(ray_sum(mul(acx, cx2), mul(acy, cy2), mul(acz, cz2), PHYSICS_VERSION), inv)
                    hit_ok = v_ok & (frac >= 0.0) & (frac <= 1.0) & (~(frac > best))
                    best = tl.where(hit_ok, frac, best)
                    s += 1
                k += 1
        slab += 1

    tl.store(out_frac_ptr + offs, best, mask=mask)


@triton.jit
def ground_probe_kernel(
    pos_ptr, pos_lo_ptr, env_mask_ptr, HAS_MASK: tl.constexpr,
    out_below_ptr, out_ground_ptr, envs,
    tri_ax, tri_ay, tri_az,
    tri_abx, tri_aby, tri_abz,
    tri_acx, tri_acy, tri_acz,
    tri_min_y, tri_max_y,
    cell_min_y, cell_max_y,
    floor_start, floor_items,
    x0, y0, width, height, ntri,
    BLOCK: tl.constexpr,
    FP32: tl.constexpr = False,
    PHYSICS_VERSION: tl.constexpr = 2,
):
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    mask = e < envs
    if HAS_MASK:
        mask = mask & (tl.load(env_mask_ptr + e, mask=mask, other=0) != 0)
    if tl.max(mask.to(tl.int32), axis=0) == 0:
        return

    F = tl.float32 if FP32 else tl.float64
    px = tl.load(pos_ptr + e * 3 + 0, mask=mask, other=0.0).to(F) + tl.load(pos_lo_ptr + e * 3 + 0, mask=mask, other=0.0).to(F)
    py = tl.load(pos_ptr + e * 3 + 1, mask=mask, other=0.0).to(F) + tl.load(pos_lo_ptr + e * 3 + 1, mask=mask, other=0.0).to(F)
    pz = tl.load(pos_ptr + e * 3 + 2, mask=mask, other=0.0).to(F) + tl.load(pos_lo_ptr + e * 3 + 2, mask=mask, other=0.0).to(F)
    zero_f64 = tl.zeros((BLOCK,), F)
    down_f64 = tl.full((BLOCK,), -30.0, F)

    below = _query_cell_box(
        px, py + 1.0, pz, zero_f64, down_f64, zero_f64, mask,
        tri_ax, tri_ay, tri_az,
        tri_abx, tri_aby, tri_abz,
        tri_acx, tri_acy, tri_acz,
        tri_min_y, tri_max_y,
        cell_min_y, cell_max_y,
        floor_start, floor_items,
        x0, y0, width, height, ntri,
        FP32=FP32, BLOCK=BLOCK, PHYSICS_VERSION=PHYSICS_VERSION,
    )
    ground = tl.where(below <= 1.0, py + 1.0 - 30.0 * below.to(F), py)
    tl.store(out_below_ptr + e, below, mask=mask)
    tl.store(out_ground_ptr + e, ground, mask=mask)


@triton.jit
def lidar_march_kernel(
    pos_ptr, pos_lo_ptr, fwd_ptr, right_ptr, ground_ptr,
    env_mask_ptr, HAS_MASK: tl.constexpr,
    ray_cos_ptr, ray_sin_ptr, ray_range_ptr, ray_steps_ptr,
    obs_ptr, obs_stride, envs,
    tri_ax, tri_ay, tri_az,
    tri_abx, tri_aby, tri_abz,
    tri_acx, tri_acy, tri_acz,
    tri_min_y, tri_max_y,
    cell_min_y, cell_max_y,
    all_start, all_items, floor_start, floor_items,
    x0, y0, width, height, ntri,
    BLOCK: tl.constexpr,
    FP32: tl.constexpr = False,
    PHYSICS_VERSION: tl.constexpr = 2,
):
    """Fused 11-ray x 15-step terrain-following lidar + drop probe -> obs[:, 58:80]."""
    pid = tl.program_id(0)
    idx = pid * BLOCK + tl.arange(0, BLOCK)
    total = envs * 11
    valid = idx < total
    e = idx // 11
    k = idx % 11
    if HAS_MASK:
        valid = valid & (tl.load(env_mask_ptr + e, mask=valid, other=0) != 0)
    if tl.max(valid.to(tl.int32), axis=0) == 0:
        return

    F = tl.float32 if FP32 else tl.float64
    px = tl.load(pos_ptr + e * 3 + 0, mask=valid, other=0.0).to(F) + tl.load(pos_lo_ptr + e * 3 + 0, mask=valid, other=0.0).to(F)
    pz = tl.load(pos_ptr + e * 3 + 2, mask=valid, other=0.0).to(F) + tl.load(pos_lo_ptr + e * 3 + 2, mask=valid, other=0.0).to(F)
    ground = tl.load(ground_ptr + e, mask=valid, other=0.0).to(F)

    fx0 = tl.load(fwd_ptr + e * 3 + 0, mask=valid, other=0.0).to(F)
    fz0 = tl.load(fwd_ptr + e * 3 + 2, mask=valid, other=0.0).to(F)
    fh = libdevice.hypot(fx0, fz0)
    fh = tl.where(fh == 0.0, 1.0, fh)
    fx = fx0 / fh
    fz = fz0 / fh

    rx0 = tl.load(right_ptr + e * 3 + 0, mask=valid, other=0.0).to(F)
    rz0 = tl.load(right_ptr + e * 3 + 2, mask=valid, other=0.0).to(F)
    rh = libdevice.hypot(rx0, rz0)
    rh = tl.where(rh == 0.0, 1.0, rh)
    rx = rx0 / rh
    rz = rz0 / rh

    rcos = tl.load(ray_cos_ptr + k, mask=valid, other=1.0)
    rsin = tl.load(ray_sin_ptr + k, mask=valid, other=0.0)
    rrange = tl.load(ray_range_ptr + k, mask=valid, other=80.0)

    dx = fx * rcos + rx * rsin
    dz = fz * rcos + rz * rsin

    x = px
    z = pz
    y = ground
    dist = tl.zeros((BLOCK,), F)
    hit = rrange
    drop = tl.zeros((BLOCK,), F)
    active = valid

    zero_f64 = tl.zeros((BLOCK,), F)
    down7_f64 = tl.full((BLOCK,), -7.0, F)

    step_i = 0
    while step_i < 15:
        step = tl.load(ray_steps_ptr + step_i).to(F)
        act = active & (dist < rrange)
        if tl.max(act.to(tl.int32), axis=0) > 0:
            nx = x + dx * step
            nz = z + dz * step
            f_floor = _query_cell_box(
                nx, y + 3.0, nz, zero_f64, down7_f64, zero_f64, act,
                tri_ax, tri_ay, tri_az,
                tri_abx, tri_aby, tri_abz,
                tri_acx, tri_acy, tri_acz,
                tri_min_y, tri_max_y,
                cell_min_y, cell_max_y,
                floor_start, floor_items,
                x0, y0, width, height, ntri,
                FP32=FP32, BLOCK=BLOCK, PHYSICS_VERSION=PHYSICS_VERSION,
            )
            floor_ok = f_floor <= 1.0

            # Branch A: floor missed -> horizontal wall check, then 3-step edge binary search
            miss = act & (~floor_ok)
            if tl.max(miss.to(tl.int32), axis=0) > 0:
                w_miss = _query_cell_box(
                    x, y + 0.6, z, nx - x, zero_f64, nz - z, miss,
                    tri_ax, tri_ay, tri_az,
                    tri_abx, tri_aby, tri_abz,
                    tri_acx, tri_acy, tri_acz,
                    tri_min_y, tri_max_y,
                    cell_min_y, cell_max_y,
                    all_start, all_items,
                    x0, y0, width, height, ntri,
                    FP32=FP32, BLOCK=BLOCK, PHYSICS_VERSION=PHYSICS_VERSION,
                )
                w_hit = miss & (w_miss <= 1.0)
                hit = tl.where(w_hit, dist + step * w_miss.to(F), hit)

                edge = miss & (~(w_miss <= 1.0))
                if tl.max(edge.to(tl.int32), axis=0) > 0:
                    lo = tl.zeros((BLOCK,), F)
                    hi = tl.full((BLOCK,), 1.0, F)
                    for _ in tl.static_range(3):
                        mid = (lo + hi) * 0.5
                        p_edge = _query_cell_box(
                            x + dx * step * mid, y + 3.0, z + dz * step * mid,
                            zero_f64, down7_f64, zero_f64, edge,
                            tri_ax, tri_ay, tri_az,
                            tri_abx, tri_aby, tri_abz,
                            tri_acx, tri_acy, tri_acz,
                            tri_min_y, tri_max_y,
                            cell_min_y, cell_max_y,
                            floor_start, floor_items,
                            x0, y0, width, height, ntri,
                            FP32=FP32, BLOCK=BLOCK, PHYSICS_VERSION=PHYSICS_VERSION,
                        )
                        ok_e = p_edge <= 1.0
                        lo = tl.where(edge & ok_e, mid, lo)
                        hi = tl.where(edge & (~ok_e), mid, hi)
                    hit = tl.where(edge, dist + step * lo, hit)
                    drop = tl.where(edge, 1.0, drop)
                active = tl.where(miss, False, active)

            # Branch B: floor hit -> sloped wall check, advance surface point
            ok_branch = act & floor_ok
            if tl.max(ok_branch.to(tl.int32), axis=0) > 0:
                ny = y + 3.0 - 7.0 * f_floor.to(F)
                w_ok = _query_cell_box(
                    x, y + 0.6, z, nx - x, ny - y, nz - z, ok_branch,
                    tri_ax, tri_ay, tri_az,
                    tri_abx, tri_aby, tri_abz,
                    tri_acx, tri_acy, tri_acz,
                    tri_min_y, tri_max_y,
                    cell_min_y, cell_max_y,
                    all_start, all_items,
                    x0, y0, width, height, ntri,
                    FP32=FP32, BLOCK=BLOCK, PHYSICS_VERSION=PHYSICS_VERSION,
                )
                wall_hit = ok_branch & (w_ok <= 1.0)
                hit = tl.where(wall_hit, dist + step * w_ok.to(F), hit)
                active = tl.where(wall_hit, False, active)

                cont = ok_branch & (~(w_ok <= 1.0))
                x = tl.where(cont, nx, x)
                z = tl.where(cont, nz, z)
                y = tl.where(cont, ny, y)
                dist = tl.where(cont, dist + step, dist)
        step_i += 1

    obs_dist = (tl.minimum(hit, rrange) / 80.0).to(tl.float32)
    obs_drop = drop.to(tl.float32)
    tl.store(obs_ptr + e * obs_stride + 58 + k, obs_dist, mask=valid)
    tl.store(obs_ptr + e * obs_stride + 69 + k, obs_drop, mask=valid)


class GpuRayGrid:
    """GPU-resident 4m XZ spatial grid mirroring ``ray-grid.ts``."""

    physics_version = 2

    def __init__(self, tris_data: list, cells_data: list, device: str | torch.device = "cuda"):
        self.dev = torch.device(device)
        self._zero_pos_buffers: dict[tuple[tuple[int, ...], torch.dtype, torch.device], torch.Tensor] = {}
        self.obs_fp32 = False
        n = len(tris_data)
        self.ntri = n

        ax = np.zeros(n + 1, dtype=np.float64)
        ay = np.zeros(n + 1, dtype=np.float64)
        az = np.zeros(n + 1, dtype=np.float64)
        abx = np.zeros(n + 1, dtype=np.float32)
        aby = np.zeros(n + 1, dtype=np.float32)
        abz = np.zeros(n + 1, dtype=np.float32)
        acx = np.zeros(n + 1, dtype=np.float32)
        acy = np.zeros(n + 1, dtype=np.float32)
        acz = np.zeros(n + 1, dtype=np.float32)
        min_y = np.full(n + 1, np.inf, dtype=np.float64)
        max_y = np.full(n + 1, -np.inf, dtype=np.float64)
        wall = np.zeros(n, dtype=np.uint8)

        if n > 0:
            raw = np.array([row[:9] for row in tris_data], dtype=np.float64)
            ax[:n], ay[:n], az[:n] = raw[:, 0], raw[:, 1], raw[:, 2]
            bx, by, bz = raw[:, 3], raw[:, 4], raw[:, 5]
            cx, cy, cz = raw[:, 6], raw[:, 7], raw[:, 8]
            abx[:n] = (bx - ax[:n]).astype(np.float32)
            aby[:n] = (by - ay[:n]).astype(np.float32)
            abz[:n] = (bz - az[:n]).astype(np.float32)
            acx[:n] = (cx - ax[:n]).astype(np.float32)
            acy[:n] = (cy - ay[:n]).astype(np.float32)
            acz[:n] = (cz - az[:n]).astype(np.float32)
            min_y[:n] = np.minimum(np.minimum(ay[:n], by), cy)
            max_y[:n] = np.maximum(np.maximum(ay[:n], by), cy)

            has_ny = len(tris_data[0]) > 9 and tris_data[0][9] is not None
            if has_ny:
                ny_arr = np.array([float(row[9]) for row in tris_data], dtype=np.float64)
                wall[:] = (np.abs(ny_arr) < FLOOR_NORMAL_Y).astype(np.uint8)
            else:
                nx_f = (aby[:n] * acz[:n]).astype(np.float32) - (abz[:n] * acy[:n]).astype(np.float32)
                ny_f = (abz[:n] * acx[:n]).astype(np.float32) - (abx[:n] * acz[:n]).astype(np.float32)
                nz_f = (abx[:n] * acy[:n]).astype(np.float32) - (aby[:n] * acx[:n]).astype(np.float32)
                ln = np.sqrt(
                    ((nx_f * nx_f).astype(np.float32) + (ny_f * ny_f).astype(np.float32)).astype(np.float32)
                    + (nz_f * nz_f).astype(np.float32)
                ).astype(np.float32)
                ny_unit = np.where(ln > 0, (ny_f / np.where(ln > 0, ln, 1.0)).astype(np.float32), 0.0)
                wall[:] = (np.abs(ny_unit) < np.float32(FLOOR_NORMAL_Y)).astype(np.uint8)

        decoded = []
        occupants = []
        for key, members in cells_data:
            k_int = int(key)
            cx_i = round(k_int / CELL_FACTOR)
            cy_i = k_int - cx_i * CELL_FACTOR
            if cx_i * CELL_FACTOR + cy_i != k_int:
                raise ValueError(f"GpuRayGrid cannot decode cell key {k_int}")
            decoded.append((cx_i, cy_i))
            occupants.append(np.asarray(members, dtype=np.int32))

        if decoded:
            xs = [c[0] for c in decoded]
            ys = [c[1] for c in decoded]
            self.x0 = int(min(xs))
            self.y0 = int(min(ys))
            self.width = int(max(xs) - self.x0 + 1)
            self.height = int(max(ys) - self.y0 + 1)
        else:
            self.x0 = self.y0 = 0
            self.width = self.height = 1

        ncells = self.width * self.height
        counts = np.zeros(ncells + 1, dtype=np.int32)
        f_counts = np.zeros(ncells + 1, dtype=np.int32)
        cell_min_y = np.full(ncells, np.inf, dtype=np.float64)
        cell_max_y = np.full(ncells, -np.inf, dtype=np.float64)

        for (cx_i, cy_i), mem in zip(decoded, occupants):
            cell = (cy_i - self.y0) * self.width + (cx_i - self.x0)
            counts[cell + 1] = mem.size
            if mem.size:
                floors = mem[wall[mem] == 0]
                f_counts[cell + 1] = floors.size
                cell_min_y[cell] = float(min_y[mem].min())
                cell_max_y[cell] = float(max_y[mem].max())

        start = np.cumsum(counts, dtype=np.int32)
        floor_start = np.cumsum(f_counts, dtype=np.int32)
        items = np.empty(max(1, int(start[-1])), dtype=np.int32)
        floor_items = np.empty(max(1, int(floor_start[-1])), dtype=np.int32)
        items[0] = n
        floor_items[0] = n

        for (cx_i, cy_i), mem in zip(decoded, occupants):
            if not mem.size:
                continue
            cell = (cy_i - self.y0) * self.width + (cx_i - self.x0)
            at = start[cell]
            items[at:at + mem.size] = mem
            floors = mem[wall[mem] == 0]
            if floors.size:
                fat = floor_start[cell]
                floor_items[fat:fat + floors.size] = floors

        t = lambda arr, dtype: torch.as_tensor(np.ascontiguousarray(arr), device=self.dev, dtype=dtype)
        self.tri_ax = t(ax, torch.float64)
        self.tri_ay = t(ay, torch.float64)
        self.tri_az = t(az, torch.float64)
        self.tri_abx = t(abx, torch.float32)
        self.tri_aby = t(aby, torch.float32)
        self.tri_abz = t(abz, torch.float32)
        self.tri_acx = t(acx, torch.float32)
        self.tri_acy = t(acy, torch.float32)
        self.tri_acz = t(acz, torch.float32)
        self.tri_min_y = t(min_y, torch.float64)
        self.tri_max_y = t(max_y, torch.float64)
        self.cell_min_y = t(cell_min_y, torch.float64)
        self.cell_max_y = t(cell_max_y, torch.float64)
        self.start = t(start, torch.int32)
        self.items = t(items, torch.int32)
        self.floor_start = t(floor_start, torch.int32)
        self.floor_items = t(floor_items, torch.int32)

        self.ray_cos = t(RAY_COS, torch.float64)
        self.ray_sin = t(RAY_SIN, torch.float64)
        self.ray_range = t(RAY_RANGE, torch.float64)
        self.ray_steps = t(RAY_STEPS, torch.float64)
        self._dummy_mask = torch.zeros(1, device=self.dev, dtype=torch.int32)
        self._init_obs_fp32_geometry()

    def _init_obs_fp32_geometry(self) -> None:
        """Cache float32 versions used only by opt-in strategy-observation probes."""
        for name in ("tri_ax", "tri_ay", "tri_az", "tri_min_y", "tri_max_y",
                     "cell_min_y", "cell_max_y", "ray_cos", "ray_sin",
                     "ray_range", "ray_steps"):
            setattr(self, name + "_f32", getattr(self, name).to(dtype=torch.float32))

    def set_obs_fp32(self, enabled: bool = False) -> None:
        self.obs_fp32 = bool(enabled)

    @classmethod
    def from_files(cls, tris_path: str | Path, cells_path: str | Path,
                   device: str | torch.device = "cuda") -> "GpuRayGrid":
        with open(tris_path, encoding="utf-8") as ft:
            tris = json.load(ft)["triangles"]
        with open(cells_path, encoding="utf-8") as fc:
            cells = json.load(fc)["cells"]
        return cls(tris, cells, device=device)

    @classmethod
    def from_ray_grid(cls, grid, device: str | torch.device = "cuda") -> "GpuRayGrid":
        """Build from an in-memory CPU ``RayGrid`` without re-reading JSON."""
        obj = cls.__new__(cls)
        obj.physics_version = grid.physics_version
        obj.dev = torch.device(device)
        n = int(grid.np_tri.shape[0])
        obj.ntri = n
        tri = grid.np_tri
        ax = np.zeros(n + 1, dtype=np.float64)
        ay = np.zeros(n + 1, dtype=np.float64)
        az = np.zeros(n + 1, dtype=np.float64)
        abx = np.zeros(n + 1, dtype=np.float32)
        aby = np.zeros(n + 1, dtype=np.float32)
        abz = np.zeros(n + 1, dtype=np.float32)
        acx = np.zeros(n + 1, dtype=np.float32)
        acy = np.zeros(n + 1, dtype=np.float32)
        acz = np.zeros(n + 1, dtype=np.float32)
        min_y = np.full(n + 1, np.inf, dtype=np.float64)
        max_y = np.full(n + 1, -np.inf, dtype=np.float64)
        if n > 0:
            ax[:n], ay[:n], az[:n] = tri[:, 0], tri[:, 1], tri[:, 2]
            abx[:n], aby[:n], abz[:n] = tri[:, 3], tri[:, 4], tri[:, 5]
            acx[:n], acy[:n], acz[:n] = tri[:, 6], tri[:, 7], tri[:, 8]
            by = ay[:n] + aby[:n].astype(np.float64)
            cy = ay[:n] + acy[:n].astype(np.float64)
            min_y[:n] = np.minimum(np.minimum(ay[:n], by), cy)
            max_y[:n] = np.maximum(np.maximum(ay[:n], by), cy)

        obj.x0 = int(grid.x0)
        obj.y0 = int(grid.y0)
        obj.width = max(1, int(grid.width))
        obj.height = max(1, int(grid.height))
        ncells = obj.width * obj.height
        start = grid.np_start.astype(np.int32)
        items = grid.np_items.astype(np.int32) if grid.np_items.size else np.array([n], dtype=np.int32)
        wall = grid.np_wall

        f_counts = np.zeros(ncells + 1, dtype=np.int32)
        for c in range(min(ncells, len(start) - 1)):
            seg = grid.np_items[start[c]:start[c + 1]]
            if seg.size:
                f_counts[c + 1] = int((~wall[seg]).sum())
        floor_start = np.cumsum(f_counts, dtype=np.int32)
        floor_items = np.empty(max(1, int(floor_start[-1])), dtype=np.int32)
        floor_items[0] = n
        for c in range(min(ncells, len(start) - 1)):
            seg = grid.np_items[start[c]:start[c + 1]]
            if seg.size:
                fl = seg[~wall[seg]]
                if fl.size:
                    at = floor_start[c]
                    floor_items[at:at + fl.size] = fl

        cell_min_y = grid.np_min_y.astype(np.float64) if grid.np_min_y.size else np.full(ncells, np.inf)
        cell_max_y = grid.np_max_y.astype(np.float64) if grid.np_max_y.size else np.full(ncells, -np.inf)

        t = lambda arr, dtype: torch.as_tensor(np.ascontiguousarray(arr), device=obj.dev, dtype=dtype)
        obj.tri_ax = t(ax, torch.float64)
        obj.tri_ay = t(ay, torch.float64)
        obj.tri_az = t(az, torch.float64)
        obj.tri_abx = t(abx, torch.float32)
        obj.tri_aby = t(aby, torch.float32)
        obj.tri_abz = t(abz, torch.float32)
        obj.tri_acx = t(acx, torch.float32)
        obj.tri_acy = t(acy, torch.float32)
        obj.tri_acz = t(acz, torch.float32)
        obj.tri_min_y = t(min_y, torch.float64)
        obj.tri_max_y = t(max_y, torch.float64)
        obj.cell_min_y = t(cell_min_y, torch.float64)
        obj.cell_max_y = t(cell_max_y, torch.float64)
        obj.start = t(start, torch.int32)
        obj.items = t(items, torch.int32)
        obj.floor_start = t(floor_start, torch.int32)
        obj.floor_items = t(floor_items, torch.int32)
        obj.ray_cos = t(RAY_COS, torch.float64)
        obj.ray_sin = t(RAY_SIN, torch.float64)
        obj.ray_range = t(RAY_RANGE, torch.float64)
        obj.ray_steps = t(RAY_STEPS, torch.float64)
        obj._dummy_mask = torch.zeros(1, device=obj.dev, dtype=torch.int32)
        obj._zero_pos_buffers = {}
        obj.obs_fp32 = False
        obj._init_obs_fp32_geometry()
        return obj

    def probe_ground(self, pos: torch.Tensor, out_below: torch.Tensor,
                     out_ground: torch.Tensor, envs: int,
                     env_mask: torch.Tensor | None = None,
                     pos_lo: torch.Tensor | None = None,
                     obs_fp32: bool = False) -> None:
        if envs <= 0:
            return
        if pos_lo is None:
            pos_lo = self._zero_pos_buffers.get((tuple(pos.shape), pos.dtype, pos.device))
            if pos_lo is None:
                pos_lo = torch.zeros_like(pos)
                self._zero_pos_buffers[(tuple(pos.shape), pos.dtype, pos.device)] = pos_lo
        fp32 = bool(obs_fp32 or self.obs_fp32)
        tri_pos = tuple(getattr(self, n + "_f32") for n in ("tri_ax", "tri_ay", "tri_az")) if fp32 else (self.tri_ax, self.tri_ay, self.tri_az)
        tri_min_y = self.tri_min_y_f32 if fp32 else self.tri_min_y
        tri_max_y = self.tri_max_y_f32 if fp32 else self.tri_max_y
        cell_min_y = self.cell_min_y_f32 if fp32 else self.cell_min_y
        cell_max_y = self.cell_max_y_f32 if fp32 else self.cell_max_y
        blocks = triton.cdiv(envs, 128)
        ground_probe_kernel[(blocks,)](
            pos, pos_lo, self._dummy_mask if env_mask is None else env_mask,
            env_mask is not None,
            out_below, out_ground, envs,
            *tri_pos,
            self.tri_abx, self.tri_aby, self.tri_abz,
            self.tri_acx, self.tri_acy, self.tri_acz,
            tri_min_y, tri_max_y,
            cell_min_y, cell_max_y,
            self.floor_start, self.floor_items,
            self.x0, self.y0, self.width, self.height, self.ntri,
            BLOCK=128, FP32=fp32, PHYSICS_VERSION=self.physics_version,
        )

    def march_lidar(self, pos: torch.Tensor, fwd: torch.Tensor, right: torch.Tensor,
                    ground: torch.Tensor, obs: torch.Tensor, envs: int,
                    env_mask: torch.Tensor | None = None,
                    pos_lo: torch.Tensor | None = None,
                    obs_fp32: bool = False) -> None:
        if envs <= 0:
            return
        if pos_lo is None:
            pos_lo = self._zero_pos_buffers.get((tuple(pos.shape), pos.dtype, pos.device))
            if pos_lo is None:
                pos_lo = torch.zeros_like(pos)
                self._zero_pos_buffers[(tuple(pos.shape), pos.dtype, pos.device)] = pos_lo
        fp32 = bool(obs_fp32 or self.obs_fp32)
        tri_pos = tuple(getattr(self, n + "_f32") for n in ("tri_ax", "tri_ay", "tri_az")) if fp32 else (self.tri_ax, self.tri_ay, self.tri_az)
        tri_min_y = self.tri_min_y_f32 if fp32 else self.tri_min_y
        tri_max_y = self.tri_max_y_f32 if fp32 else self.tri_max_y
        cell_min_y = self.cell_min_y_f32 if fp32 else self.cell_min_y
        cell_max_y = self.cell_max_y_f32 if fp32 else self.cell_max_y
        rays = tuple(getattr(self, n + "_f32") for n in ("ray_cos", "ray_sin", "ray_range", "ray_steps")) if fp32 else (self.ray_cos, self.ray_sin, self.ray_range, self.ray_steps)
        total = envs * 11
        blocks = triton.cdiv(total, 128)
        lidar_march_kernel[(blocks,)](
            pos, pos_lo, fwd, right, ground,
            self._dummy_mask if env_mask is None else env_mask,
            env_mask is not None,
            *rays,
            obs, obs.stride(0), envs,
            *tri_pos,
            self.tri_abx, self.tri_aby, self.tri_abz,
            self.tri_acx, self.tri_acy, self.tri_acz,
            tri_min_y, tri_max_y,
            cell_min_y, cell_max_y,
            self.start, self.items, self.floor_start, self.floor_items,
            self.x0, self.y0, self.width, self.height, self.ntri,
            BLOCK=128, FP32=fp32, PHYSICS_VERSION=self.physics_version,
        )

    def query_many_gpu(self, origin: torch.Tensor, move: torch.Tensor,
                       include_walls: torch.Tensor | bool) -> torch.Tensor:
        origin = origin.contiguous().view(-1, 3).to(device=self.dev, dtype=torch.float32)
        move = move.contiguous().view(-1, 3).to(device=self.dev, dtype=torch.float32)
        q = origin.shape[0]
        out = torch.full((q,), float("inf"), device=self.dev, dtype=torch.float32)
        if q == 0:
            return out
        if isinstance(include_walls, bool):
            walls = torch.full((q,), 1 if include_walls else 0, device=self.dev, dtype=torch.int32)
        else:
            walls = include_walls.contiguous().view(-1).to(device=self.dev, dtype=torch.int32)
        query_rays_dda_kernel[(triton.cdiv(q, 128),)](
            origin, move, walls, out, q,
            self.tri_ax, self.tri_ay, self.tri_az,
            self.tri_abx, self.tri_aby, self.tri_abz,
            self.tri_acx, self.tri_acy, self.tri_acz,
            self.tri_min_y, self.tri_max_y,
            self.cell_min_y, self.cell_max_y,
            self.start, self.items, self.floor_start, self.floor_items,
            self.x0, self.y0, self.width, self.height, self.ntri,
            BLOCK=128, PHYSICS_VERSION=self.physics_version,
        )
        return out


# ============================================================================
# GPU TrackMeta + KsvReference Structures
# ============================================================================

class GpuKsvRef:
    """GPU tables for KSV pace & racing-line rewards (ksv-reference.ts)."""

    def __init__(self, data: dict | None, device: str | torch.device = "cuda"):
        self.dev = torch.device(device)
        t64 = lambda arr: torch.as_tensor(np.ascontiguousarray(arr, dtype=np.float64),
                                          device=self.dev, dtype=torch.float64)
        if not data:
            self.enabled = False
            self.time_ms = 1.0
            self.finish_progress = 0.0
            self.finish_speed = 0.0
            self.n_samples = 0
            self.n_line = 0
            self.n_gaps = 0
            self.times = t64([0.0, 1.0])
            self.progress = t64([0.0, 0.0])
            self.line_p = t64([0.0, 1.0])
            self.line_x = t64([0.0, 0.0])
            self.line_z = t64([0.0, 0.0])
            self.gap_lo = t64([0.0])
            self.gap_hi = t64([-1.0])
            return

        if isinstance(data, (str, Path)):
            data = json.loads(Path(data).read_text(encoding="utf-8"))
        elif hasattr(data, "raw_data"):
            data = data.raw_data
        elif not isinstance(data, dict):
            # Support KsvReference Python object with attributes
            data = {
                "timeMs": float(getattr(data, "time_ms", getattr(data, "timeMs", 1.0))),
                "finishProgress": float(getattr(data, "finish_progress", getattr(data, "finishProgress", 1.0))),
                "finishSpeed": float(getattr(data, "finish_speed", getattr(data, "finishSpeed", 0.0))),
                "samples": list(zip(getattr(data, "times"), getattr(data, "progress"))),
                "line": list(zip(
                    data.line_progress if hasattr(data, "line_progress") else data.lineProgress,
                    data.line_x if hasattr(data, "line_x") else data.lineX,
                    data.line_z if hasattr(data, "line_z") else data.lineZ,
                )),
            }

        self.enabled = True
        self.time_ms = float(data["timeMs"])
        self.finish_progress = float(data["finishProgress"])
        self.finish_speed = float(data["finishSpeed"])
        samples = np.asarray(data["samples"], dtype=np.float64)
        line = np.asarray(data["line"], dtype=np.float64)
        times = samples[:, 0]
        prog = np.maximum(0.0, samples[:, 1])
        lp, lx, lz = line[:, 0], line[:, 1], line[:, 2]

        spans = []
        for i in range(len(lp) - 1):
            if math.hypot(float(lx[i + 1] - lx[i]), float(lz[i + 1] - lz[i])) > 8.0:
                s_i, e_i = i, i + 1
                while s_i > 0 and math.hypot(float(lx[s_i] - lx[s_i - 1]), float(lz[s_i] - lz[s_i - 1])) < 0.5:
                    s_i -= 1
                while e_i + 1 < len(lp) and math.hypot(float(lx[e_i + 1] - lx[e_i]), float(lz[e_i + 1] - lz[e_i])) < 0.5:
                    e_i += 1
                spans.append([float(lp[s_i] - 10.0), float(lp[e_i] + 10.0)])
        spans.sort(key=lambda r: r[0])
        merged: list[list[float]] = []
        for sp in spans:
            if merged and sp[0] <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], sp[1])
            else:
                merged.append(sp)

        self.n_samples = int(len(times))
        self.n_line = int(len(lp))
        self.n_gaps = int(len(merged))
        self.times = t64(times)
        self.progress = t64(prog)
        self.line_p = t64(lp)
        self.line_x = t64(lx)
        self.line_z = t64(lz)
        if merged:
            arr_g = np.asarray(merged, dtype=np.float64)
            self.gap_lo = t64(arr_g[:, 0])
            self.gap_hi = t64(arr_g[:, 1])
        else:
            self.gap_lo = t64([0.0])
            self.gap_hi = t64([-1.0])


class GpuTrackMeta:
    """GPU-resident route sections, gates, polylines, starts, and finish tables."""

    def __init__(self, meta, raw_meta: dict | None = None, device: str | torch.device = "cuda"):
        self.dev = torch.device(device)
        self.first = int(meta.first)
        self.last = int(meta.last)
        self.lap_target = -1 if meta.lap_target is None else int(meta.lap_target)
        self.lap_length = float(meta.lap_length)
        sections = meta.sections
        info = meta.info
        self.n_sections = len(sections)
        S = self.n_sections

        sec_len = np.array([_f32(sec["length"]) for sec in sections], dtype=np.float32)

        # Outgoing edges CSR + gate geometry (each gate has 2 triangles x 3 vertices x 3 coords)
        out_counts = [len(sec.get("outgoing") or []) for sec in sections]
        out_start = np.zeros(S + 1, dtype=np.int32)
        out_start[1:] = np.cumsum(out_counts)
        total_out = max(1, int(out_start[-1]))
        out_to = np.zeros(total_out, dtype=np.int32)
        out_final = np.zeros(total_out, dtype=np.int32)
        out_norm = np.zeros((total_out, 3), dtype=np.float32)
        out_tri = np.zeros((total_out, 18), dtype=np.float32)
        cur = 0
        for sec in sections:
            for edge in sec.get("outgoing") or []:
                g = edge["gate"]
                out_to[cur] = int(edge["section"])
                out_final[cur] = 1 if g.get("final") else 0
                out_norm[cur] = [_f32(x) for x in g["normal"]]
                tris = g["triangles"]
                flat18 = []
                for ti in range(2):
                    for vi in range(3):
                        flat18.extend(_f32(c) for c in tris[ti][vi])
                out_tri[cur] = flat18
                cur += 1

        # Incoming edges CSR
        in_counts = [len(sec.get("incoming") or []) for sec in sections]
        in_start = np.zeros(S + 1, dtype=np.int32)
        in_start[1:] = np.cumsum(in_counts)
        total_in = max(1, int(in_start[-1]))
        in_from = np.zeros(total_in, dtype=np.int32)
        in_norm = np.zeros((total_in, 3), dtype=np.float32)
        in_tri = np.zeros((total_in, 18), dtype=np.float32)
        cur = 0
        for sec in sections:
            for edge in sec.get("incoming") or []:
                g = edge["gate"]
                in_from[cur] = int(edge["section"])
                in_norm[cur] = [_f32(x) for x in g["normal"]]
                tris = g["triangles"]
                flat18 = []
                for ti in range(2):
                    for vi in range(3):
                        flat18.extend(_f32(c) for c in tris[ti][vi])
                in_tri[cur] = flat18
                cur += 1

        # Section frame polylines CSR + exact float32 prefix distances
        f_counts = [len(sec.get("frames") or []) for sec in sections]
        frame_start = np.zeros(S + 1, dtype=np.int32)
        frame_start[1:] = np.cumsum(f_counts)
        total_f = max(1, int(frame_start[-1]))
        frame_pos = np.zeros((total_f, 3), dtype=np.float32)
        frame_fwd = np.zeros((total_f, 3), dtype=np.float32)
        frame_up = np.zeros((total_f, 3), dtype=np.float32)
        frame_prefix = np.zeros(total_f, dtype=np.float32)
        cur = 0
        for sec in sections:
            frames = sec.get("frames") or []
            dist = _f32(0.0)
            for fi, fr in enumerate(frames):
                p = [_f32(c) for c in fr["position"]]
                fw = [_f32(c) for c in fr["forward"]]
                up = [_f32(c) for c in (fr.get("up") or (0.0, 1.0, 0.0))]
                if fi > 0:
                    prev_p = frame_pos[cur - 1]
                    dx = _f32(p[0] - prev_p[0])
                    dy = _f32(p[1] - prev_p[1])
                    dz = _f32(p[2] - prev_p[2])
                    seg_len = _f32(math.sqrt(_f32(_f32(_f32(dx * dx) + _f32(dz * dz)) + _f32(dy * dy))))
                    dist = _f32(dist + seg_len)
                frame_pos[cur] = p
                frame_fwd[cur] = fw
                frame_up[cur] = up
                frame_prefix[cur] = dist
                cur += 1

        def _vec_list(items, key):
            out = np.zeros((S, 3), dtype=np.float64)
            for si, g in enumerate(items):
                v = g[key]
                out[si] = [v["x"], v["y"], v["z"]] if isinstance(v, dict) else v
            return out

        gate_in_c = _vec_list(info["gateIn"], "c")
        gate_in_n = _vec_list(info["gateIn"], "n")
        gate_out_c = _vec_list(info["gateOut"], "c")
        gate_out_n = _vec_list(info["gateOut"], "n")
        next_sec = np.asarray(info["next"], dtype=np.int32)
        chord = np.asarray(info["chord"], dtype=np.float64)

        branch = info.get("branchProgress")
        self.has_branch = branch is not None
        if branch is not None:
            progress_metres = np.asarray(branch["metres"], dtype=np.float64)
            exits_list = branch["exits"]
            b_counts = [len(ex) for ex in exits_list]
            b_start = np.zeros(S + 1, dtype=np.int32)
            b_start[1:] = np.cumsum(b_counts)
            b_exits = np.concatenate([np.asarray(ex, dtype=np.int32) for ex in exits_list]) if sum(b_counts) else np.zeros(1, dtype=np.int32)
        else:
            progress_metres = chord.copy()
            b_start = np.zeros(S + 1, dtype=np.int32)
            b_exits = np.zeros(1, dtype=np.int32)

        sec_dist_raw = info.get("sectionDistance")
        self.has_section_distance = sec_dist_raw is not None
        if sec_dist_raw is not None:
            sec_dist = np.array([np.nan if v is None else float(v) for v in sec_dist_raw], dtype=np.float64)
        else:
            sec_dist = np.full(S, np.nan, dtype=np.float64)
        self.lap_distance = float(info.get("lapDistance") or self.lap_length)

        jh = info.get("jumpHint")
        jump_hint = np.asarray(jh, dtype=np.float64) if jh is not None else np.zeros(S, dtype=np.float64)

        fin = info.get("finish")
        self.has_finish = fin is not None
        if fin is not None:
            self.finish_first = int(fin["first"])
            fin_reg = np.array([np.inf if v is None else float(v) for v in fin["regular"]], dtype=np.float64)
            fin_fin = np.array([np.inf if v is None else float(v) for v in fin["final"]], dtype=np.float64)
        else:
            self.finish_first = self.first
            fin_reg = np.zeros(S, dtype=np.float64)
            fin_fin = np.zeros(S, dtype=np.float64)

        shortcut_pref = np.full(S, -1, dtype=np.int32)
        forks = info.get("shortcutForks") or (raw_meta or {}).get("info", {}).get("shortcutForks") or []
        for fk in forks:
            shortcut_pref[int(fk["section"])] = int(fk["preferred"])

        def _pack_starts(st_list):
            if not st_list:
                return (
                    0,
                    np.zeros(1, dtype=np.int32),
                    np.zeros((1, 3), dtype=np.float64),
                    np.array([[0.0, 0.0, 1.0]], dtype=np.float64),
                )
            s_sec = np.array([int(s["section"]) for s in st_list], dtype=np.int32)
            s_pos = np.array([[s["position"]["x"], s["position"]["y"], s["position"]["z"]]
                              if isinstance(s["position"], dict) else s["position"]
                              for s in st_list], dtype=np.float64)
            s_fwd = np.array([[s["forward"]["x"], s["forward"]["y"], s["forward"]["z"]]
                              if isinstance(s["forward"], dict) else s["forward"]
                              for s in st_list], dtype=np.float64)
            return len(st_list), s_sec, s_pos, s_fwd

        starts = info.get("starts") or []
        sc_starts = info.get("shortcutStarts") or (raw_meta or {}).get("info", {}).get("shortcutStarts") or []
        self.n_starts, st_sec, st_pos, st_fwd = _pack_starts(starts)
        self.n_sc_starts, sc_sec, sc_pos, sc_fwd = _pack_starts(sc_starts)

        self.pinned_Cache: dict[int, tuple[int, torch.Tensor, torch.Tensor, torch.Tensor]] = {}
        self._starts_raw = starts

        tf32 = lambda a: torch.as_tensor(np.ascontiguousarray(a, dtype=np.float32), device=self.dev, dtype=torch.float32)
        tf64 = lambda a: torch.as_tensor(np.ascontiguousarray(a, dtype=np.float64), device=self.dev, dtype=torch.float64)
        ti32 = lambda a: torch.as_tensor(np.ascontiguousarray(a, dtype=np.int32), device=self.dev, dtype=torch.int32)

        self.sec_len = tf32(sec_len)
        self.out_start = ti32(out_start)
        self.out_to = ti32(out_to)
        self.out_final = ti32(out_final)
        self.out_norm = tf32(out_norm)
        self.out_tri = tf32(out_tri)
        self.in_start = ti32(in_start)
        self.in_from = ti32(in_from)
        self.in_norm = tf32(in_norm)
        self.in_tri = tf32(in_tri)
        self.frame_start = ti32(frame_start)
        self.frame_pos = tf32(frame_pos)
        self.frame_fwd = tf32(frame_fwd)
        self.frame_up = tf32(frame_up)
        self.frame_prefix = tf32(frame_prefix)
        self.gate_in_c = tf64(gate_in_c)
        self.gate_in_n = tf64(gate_in_n)
        self.gate_out_c = tf64(gate_out_c)
        self.gate_out_n = tf64(gate_out_n)
        self.next_sec = ti32(next_sec)
        self.chord = tf64(chord)
        self.progress_metres = tf64(progress_metres)
        self.branch_start = ti32(b_start)
        self.branch_exits = ti32(b_exits)
        self.section_distance = tf64(sec_dist)
        self.jump_hint = tf64(jump_hint)
        self.finish_regular = tf64(fin_reg)
        self.finish_final = tf64(fin_fin)
        self.shortcut_preferred = ti32(shortcut_pref)
        self.starts_sec = ti32(st_sec)
        self.starts_pos = tf64(st_pos)
        self.starts_fwd = tf64(st_fwd)
        self.sc_starts_sec = ti32(sc_sec)
        self.sc_starts_pos = tf64(sc_pos)
        self.sc_starts_fwd = tf64(sc_fwd)

    def starts_for_pin(self, start_section: int | None):
        if start_section is None or start_section < 0:
            return self.n_starts, self.starts_sec, self.starts_pos, self.starts_fwd
        if start_section in self.pinned_Cache:
            return self.pinned_Cache[start_section]
        pinned = [s for s in self._starts_raw if int(s["section"]) == int(start_section)]
        if not pinned:
            res = (self.n_starts, self.starts_sec, self.starts_pos, self.starts_fwd)
        else:
            s_sec = torch.tensor([int(s["section"]) for s in pinned], device=self.dev, dtype=torch.int32)
            s_pos = torch.tensor([[s["position"]["x"], s["position"]["y"], s["position"]["z"]]
                                  if isinstance(s["position"], dict) else s["position"]
                                  for s in pinned], device=self.dev, dtype=torch.float64)
            s_fwd = torch.tensor([[s["forward"]["x"], s["forward"]["y"], s["forward"]["z"]]
                                  if isinstance(s["forward"], dict) else s["forward"]
                                  for s in pinned], device=self.dev, dtype=torch.float64)
            res = (len(pinned), s_sec, s_pos, s_fwd)
        self.pinned_Cache[start_section] = res
        return res


# ============================================================================
# Route Projection & Gate Crossing Triton Primitives
# ============================================================================

@triton.jit
def _crosses_tri(tri_ptr, edge_idx, tri_offset, sx, sy, sz, mx, my, mz, mask):
    base = edge_idx * 18 + tri_offset
    p0x = tl.load(tri_ptr + base + 0, mask=mask, other=0.0)
    p0y = tl.load(tri_ptr + base + 1, mask=mask, other=0.0)
    p0z = tl.load(tri_ptr + base + 2, mask=mask, other=0.0)
    p1x = tl.load(tri_ptr + base + 3, mask=mask, other=0.0)
    p1y = tl.load(tri_ptr + base + 4, mask=mask, other=0.0)
    p1z = tl.load(tri_ptr + base + 5, mask=mask, other=0.0)
    p2x = tl.load(tri_ptr + base + 6, mask=mask, other=0.0)
    p2y = tl.load(tri_ptr + base + 7, mask=mask, other=0.0)
    p2z = tl.load(tri_ptr + base + 8, mask=mask, other=0.0)

    eax = sub(p1x, p0x)
    eay = sub(p1y, p0y)
    eaz = sub(p1z, p0z)
    ebx = sub(p2x, p0x)
    eby = sub(p2y, p0y)
    ebz = sub(p2z, p0z)

    px, py, pz = _cross_client(mx, my, mz, ebx, eby, ebz)
    div_val = _route_dot(eax, eay, eaz, px, py, pz)
    ok = mask & (~((div_val > -PARALLEL_EPSILON) & (div_val < PARALLEL_EPSILON)))
    rcp = tl.where(ok, div(1.0, div_val), 0.0)

    fx = sub(sx, p0x)
    fy = sub(sy, p0y)
    fz = sub(sz, p0z)
    u = mul(_route_dot(fx, fy, fz, px, py, pz), rcp)
    ok = ok & (u >= 0.0) & (u <= 1.0)

    cx, cy, cz = _cross_client(fx, fy, fz, eax, eay, eaz)
    v = mul(_route_dot(mx, my, mz, cx, cy, cz), rcp)
    ok = ok & (v >= 0.0) & (add(u, v) <= 1.0)
    frac = mul(_route_dot(ebx, eby, ebz, cx, cy, cz), rcp)
    return ok & (frac >= 0.0) & (frac <= 1.0)


@triton.jit
def _gate_crossing(tri_ptr, norm_ptr, edge_idx, prev_x, prev_y, prev_z, cur_x, cur_y, cur_z, mask):
    mx = sub(cur_x, prev_x)
    my = sub(cur_y, prev_y)
    mz = sub(cur_z, prev_z)
    hit0 = _crosses_tri(tri_ptr, edge_idx, 0, prev_x, prev_y, prev_z, mx, my, mz, mask)
    hit1 = _crosses_tri(tri_ptr, edge_idx, 9, prev_x, prev_y, prev_z, mx, my, mz, mask & (~hit0))
    crossed = mask & (hit0 | hit1)
    nx = tl.load(norm_ptr + edge_idx * 3 + 0, mask=crossed, other=0.0)
    ny = tl.load(norm_ptr + edge_idx * 3 + 1, mask=crossed, other=0.0)
    nz = tl.load(norm_ptr + edge_idx * 3 + 2, mask=crossed, other=0.0)
    d = _route_dot(mx, my, mz, nx, ny, nz)
    return tl.where(crossed, tl.where(d >= 0.0, 1, -1), 0)


@triton.jit
def _project_sec_dist(
    px, py, pz, sec, active,
    sec_len_ptr, frame_start_ptr, frame_pos_ptr, frame_fwd_ptr, frame_prefix_ptr,
    BLOCK: tl.constexpr,
):
    f0 = tl.load(frame_start_ptr + sec, mask=active, other=0)
    f1 = tl.load(frame_start_ptr + sec + 1, mask=active, other=0)
    nf = tl.where(active, f1 - f0, 0)
    max_nf = tl.max(nf, axis=0)

    after = nf
    found = tl.zeros((BLOCK,), tl.int1)
    k = 0
    while k < max_nf:
        chk = active & (~found) & (k < nf)
        idx = f0 + k
        fpx = tl.load(frame_pos_ptr + idx * 3 + 0, mask=chk, other=0.0)
        fpy = tl.load(frame_pos_ptr + idx * 3 + 1, mask=chk, other=0.0)
        fpz = tl.load(frame_pos_ptr + idx * 3 + 2, mask=chk, other=0.0)
        ffx = tl.load(frame_fwd_ptr + idx * 3 + 0, mask=chk, other=0.0)
        ffy = tl.load(frame_fwd_ptr + idx * 3 + 1, mask=chk, other=0.0)
        ffz = tl.load(frame_fwd_ptr + idx * 3 + 2, mask=chk, other=0.0)
        d = _route_dot(sub(px, fpx), sub(py, fpy), sub(pz, fpz), ffx, ffy, ffz)
        neg = chk & (d < 0.0)
        after = tl.where(neg, k, after)
        found = found | neg
        k += 1

    valid_proj = active & (nf > 0) & (after > 0)
    before_idx = f0 + tl.maximum(after - 1, 0)
    after_idx = f0 + tl.minimum(after, tl.maximum(nf - 1, 0))
    dist_base = tl.load(frame_prefix_ptr + before_idx, mask=valid_proj, other=0.0)

    bpx = tl.load(frame_pos_ptr + before_idx * 3 + 0, mask=valid_proj, other=0.0)
    bpy = tl.load(frame_pos_ptr + before_idx * 3 + 1, mask=valid_proj, other=0.0)
    bpz = tl.load(frame_pos_ptr + before_idx * 3 + 2, mask=valid_proj, other=0.0)
    bfx = tl.load(frame_fwd_ptr + before_idx * 3 + 0, mask=valid_proj, other=0.0)
    bfy = tl.load(frame_fwd_ptr + before_idx * 3 + 1, mask=valid_proj, other=0.0)
    bfz = tl.load(frame_fwd_ptr + before_idx * 3 + 2, mask=valid_proj, other=0.0)

    apx = tl.load(frame_pos_ptr + after_idx * 3 + 0, mask=valid_proj, other=0.0)
    apy = tl.load(frame_pos_ptr + after_idx * 3 + 1, mask=valid_proj, other=0.0)
    apz = tl.load(frame_pos_ptr + after_idx * 3 + 2, mask=valid_proj, other=0.0)

    rel_x = sub(px, bpx)
    rel_y = sub(py, bpy)
    rel_z = sub(pz, bpz)
    fwd_dot = _route_dot(rel_x, rel_y, rel_z, bfx, bfy, bfz)

    seg_x = sub(apx, bpx)
    seg_y = sub(apy, bpy)
    seg_z = sub(apz, bpz)
    seg_l = _route_len(seg_x, seg_y, seg_z)
    ux, uy, uz = _route_unit(seg_x, seg_y, seg_z)
    seg_dot = tl.maximum(0.0, _route_dot(rel_x, rel_y, rel_z, ux, uy, uz))

    at_end = after == nf
    use_seg = (~at_end) & (seg_l > 0.10000000149011612)
    local = tl.where(use_seg, seg_dot, fwd_dot)
    total = add(dist_base, local)
    slen = tl.load(sec_len_ptr + sec, mask=valid_proj, other=0.0)
    res = tl.where(total > slen, slen, total)
    return tl.where(valid_proj, res, 0.0)


@triton.jit
def _local_progress(
    px_f64, py_f64, pz_f64, sec, mask,
    gate_in_c, gate_in_n, gate_out_c, gate_out_n, progress_metres,
):
    gicx = tl.load(gate_in_c + sec * 3 + 0, mask=mask, other=0.0)
    gicy = tl.load(gate_in_c + sec * 3 + 1, mask=mask, other=0.0)
    gicz = tl.load(gate_in_c + sec * 3 + 2, mask=mask, other=0.0)
    ginx = tl.load(gate_in_n + sec * 3 + 0, mask=mask, other=0.0)
    giny = tl.load(gate_in_n + sec * 3 + 1, mask=mask, other=0.0)
    ginz = tl.load(gate_in_n + sec * 3 + 2, mask=mask, other=0.0)

    gocx = tl.load(gate_out_c + sec * 3 + 0, mask=mask, other=0.0)
    gocy = tl.load(gate_out_c + sec * 3 + 1, mask=mask, other=0.0)
    gocz = tl.load(gate_out_c + sec * 3 + 2, mask=mask, other=0.0)
    gonx = tl.load(gate_out_n + sec * 3 + 0, mask=mask, other=0.0)
    gony = tl.load(gate_out_n + sec * 3 + 1, mask=mask, other=0.0)
    gonz = tl.load(gate_out_n + sec * 3 + 2, mask=mask, other=0.0)

    a = tl.maximum(0.0, (px_f64 - gicx) * ginx + (py_f64 - gicy) * giny + (pz_f64 - gicz) * ginz)
    b = tl.maximum(0.0, (gocx - px_f64) * gonx + (gocy - py_f64) * gony + (gocz - pz_f64) * gonz)
    denom = a + b
    metres = tl.load(progress_metres + sec, mask=mask, other=0.0)
    return tl.where(mask & (denom > 1e-6), metres * a / tl.where(denom > 1e-6, denom, 1.0), 0.0)


# ============================================================================
# Action Decode & Per-Frame GPU Control Kernels
# ============================================================================

@triton.jit
def decode_actions_kernel(
    actions_ptr, IS_5HEAD: tl.constexpr,
    obs_ptr, obs_stride,
    n_pack_ptr, stride_env,
    booster_ms, APPLY_DRIFT_GUARD: tl.constexpr,
    out_decoded_ptr, out_keys_ptr,
    out_sec_before_ptr, rl_sec_ptr,
    out_act_active_ptr, out_ended_ptr, out_dec_wall_ptr, out_dec_rescued_ptr, out_dec_nitro_grants_ptr,
    envs, ZERO_DROP_V8: tl.constexpr = True, BLOCK: tl.constexpr = 128,
):
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = e < envs

    if IS_5HEAD:
        steer = tl.load(actions_ptr + e * 5 + 0, mask=m, other=0).to(tl.int32)
        accel = tl.load(actions_ptr + e * 5 + 1, mask=m, other=0).to(tl.int32)
        drift = tl.load(actions_ptr + e * 5 + 2, mask=m, other=0).to(tl.int32)
        boost = tl.load(actions_ptr + e * 5 + 3, mask=m, other=0).to(tl.int32)
        exceed = tl.load(actions_ptr + e * 5 + 4, mask=m, other=0).to(tl.int32)
    else:
        act = tl.load(actions_ptr + e, mask=m, other=0).to(tl.int32)
        both = act >= 72
        chord = act - 72
        steer = tl.where(both, 3, act % 3)
        accel = tl.where(both, chord % 3, (act // 3) % 3)
        drift = tl.where(both, (chord // 3) % 2, (act // 9) % 2)
        boost = tl.where(both, (chord // 6) % 2, (act // 18) % 2)
        exceed = tl.where(both, (chord // 12) % 2, (act // 36) % 2)

    if APPLY_DRIFT_GUARD:
        o80 = tl.load(obs_ptr + e * obs_stride + 80, mask=m, other=0.0)
        o81 = tl.load(obs_ptr + e * obs_stride + 81, mask=m, other=0.0).to(tl.float64)
        speed = tl.maximum(0.0, tl.load(n_pack_ptr + 57 * stride_env + e, mask=m, other=0.0).to(tl.float64))
        rem = tl.maximum(0.0, o81 * 1000.0)
        reach = speed / 3.6 * tl.maximum(0.0, booster_ms) / 1000.0
        guard = m & (o80 == 1.0) & (~(rem > reach * 0.9))
        drift = tl.where(guard, 0, drift)

    if ZERO_DROP_V8:
        # V8.1/V16.0 Smart Zero-Drop Gate (promote float operands to f64 to match JS Number thresholds at 0-ULP):
        # - Hard-ban brake (accel==2 -> steady throttle 1)
        # - Fire native 0ms UP_RETAP (accel==0) ONLY when b50 > 0 (triggers/refreshes state 2 Link boost!)
        #   or tail WC-Link C-cancel (ps==2 & b44<=0.14 & boost==1 & nitro>=1). Never kill active boosters!
        ps_pre = tl.load(n_pack_ptr + 35 * stride_env + e, mask=m, other=0.0)
        b44_pre = tl.load(n_pack_ptr + 33 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        b50_pre = tl.load(n_pack_ptr + 34 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        spd_pre = tl.load(n_pack_ptr + 57 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        nit_norm = tl.load(obs_ptr + e * obs_stride + 12, mask=m, other=0.0).to(tl.float64)
        has_nit = nit_norm >= 0.49
        has_two_nit = nit_norm >= 0.99
        gauge_pre = tl.load(obs_ptr + e * obs_stride + 11, mask=m, other=0.0).to(tl.float64)
        obs_rem_pre = tl.load(obs_ptr + e * obs_stride + 13, mask=m, other=0.0).to(tl.float64)
        drifting_pre = tl.load(obs_ptr + e * obs_stride + 7, mask=m, other=0.0).to(tl.float64) > 0.5
        obs_sl_pre = tl.abs(tl.load(obs_ptr + e * obs_stride + 10, mask=m, other=0.0).to(tl.float64))
        obs_fin_lp = tl.load(obs_ptr + e * obs_stride + 80, mask=m, other=0.0).to(tl.float64)
        obs_fin_m = tl.load(obs_ptr + e * obs_stride + 81, mask=m, other=1.0).to(tl.float64)
        obs_st_win = tl.load(obs_ptr + e * obs_stride + 26, mask=m, other=0.0).to(tl.float64) > 0.5
        can_start_retap = obs_st_win & ((ps_pre == 0.0) | (ps_pre == 1.0))
        can_cw_cancel = (
            ((ps_pre != 3.0) & (ps_pre != 4.0) & (ps_pre != 10.0))
            | (obs_rem_pre <= 0.065)
            | ((obs_rem_pre <= 0.16) & has_nit)
            | ((~drifting_pre) & (obs_sl_pre <= 0.78) & (obs_rem_pre <= 0.72) & (has_two_nit | (has_nit & (gauge_pre >= 0.45))))
            | ((obs_rem_pre <= 0.42) & has_two_nit & (gauge_pre >= 0.65))
            | ((obs_fin_lp > 0.5) & (obs_fin_m < 0.26) & has_nit & (obs_rem_pre <= 0.45))
        )
        straight_mini = (~drifting_pre) | (obs_sl_pre <= 0.88)
        not_blk_nitro = ~((boost == 1) & has_nit & (ps_pre == 0.0))
        can_rlink = (ps_pre == 2.0) & (b44_pre <= 0.08) & (b50_pre > 0.0)
        can_wc_tail = (ps_pre == 2.0) & (b44_pre <= 0.14) & (boost == 1) & has_nit
        can_pulse = can_start_retap | ((b50_pre > 0.0) & can_cw_cancel & straight_mini & not_blk_nitro) | can_rlink | can_wc_tail
        accel = tl.where((accel == 2) | ((accel == 0) & (~can_pulse)), 1, accel)
        # V10.3 Physics-Exact Exceed Gate: unlock <200km/h 2.58x/2.38x Double-Exceed in S47 apex + ps=2 334km/h resonance!
        can_ex = ((spd_pre < 200.0) & (obs_sl_pre <= 1.02)) | ((obs_sl_pre <= 1.02) & ((ps_pre == 2.0) | (ps_pre == 3.0) | (ps_pre == 4.0) | (ps_pre == 10.0))) | ((obs_fin_lp > 0.5) & (obs_fin_m < 0.18))
        exceed = tl.where((exceed == 1) & can_ex, 1, 0)

    tl.store(out_decoded_ptr + e * 5 + 0, steer, mask=m)
    tl.store(out_decoded_ptr + e * 5 + 1, accel, mask=m)
    tl.store(out_decoded_ptr + e * 5 + 2, drift, mask=m)
    tl.store(out_decoded_ptr + e * 5 + 3, boost, mask=m)
    tl.store(out_decoded_ptr + e * 5 + 4, exceed, mask=m)

    # KEY_ORDER: 0=up (in ZERO_DROP_V8: 1=steady up, 2=intra-tick 0ms UP_RETAP [{2,false},{2,true}]), 1=down, 2=left, 3=right, 4=drift, 5=boost, 6=exceed
    if ZERO_DROP_V8:
        k_up = tl.where(accel == 0, 2, 1)
        k_down = tl.zeros((BLOCK,), tl.int32)
    else:
        k_up = tl.where(accel == 1, 1, 0)
        k_down = tl.where(accel == 2, 1, 0)
    k_left = tl.where((steer == 1) | (steer == 3), 1, 0)
    k_right = tl.where((steer == 2) | (steer == 3), 1, 0)
    k_drift = tl.where(drift == 1, 1, 0)
    k_boost = tl.where(boost == 1, 1, 0)
    k_exceed = tl.where(exceed == 1, 1, 0)

    tl.store(out_keys_ptr + e * 7 + 0, k_up, mask=m)
    tl.store(out_keys_ptr + e * 7 + 1, k_down, mask=m)
    tl.store(out_keys_ptr + e * 7 + 2, k_left, mask=m)
    tl.store(out_keys_ptr + e * 7 + 3, k_right, mask=m)
    tl.store(out_keys_ptr + e * 7 + 4, k_drift, mask=m)
    tl.store(out_keys_ptr + e * 7 + 5, k_boost, mask=m)
    tl.store(out_keys_ptr + e * 7 + 6, k_exceed, mask=m)

    tl.store(out_sec_before_ptr + e, tl.load(rl_sec_ptr + e, mask=m, other=0), mask=m)
    tl.store(out_act_active_ptr + e, 1, mask=m)
    tl.store(out_ended_ptr + e, 0, mask=m)
    tl.store(out_dec_wall_ptr + e, 0, mask=m)
    tl.store(out_dec_rescued_ptr + e, 0, mask=m)
    tl.store(out_dec_nitro_grants_ptr + e, 0, mask=m)


@triton.jit
def _set_bits(word, on_bit, off_bit, enabled):
    return tl.where(enabled, (word & (~off_bit)) | on_bit, (word & (~on_bit)) | off_bit)


@triton.jit
def frame_begin_kernel(
    act_active_ptr, want_keys_ptr, held_keys_ptr,
    acc_i32_ptr,  # (B, 10): left, right, raw_drift, derived_drift, started_hold, fwd_src, rev_src, raw_steer, marker, press_cnt
    drift_dir_ptr, speed_slots_ptr, slot_dis_ptr, nitro_ptr,
    now_ms_ptr, start_at_ptr, charger_exp_ptr,
    n_pack_ptr, f_pack_ptr, stride_env,
    now_i_ptr, grounded_ptr, surface_ptr,
    fwd_in_ptr, rev_in_ptr, raw_steer_ptr, inverted_ptr,
    saved_accel_ptr, saved_drag_ptr,
    # Scalar vehicle / tuning constants
    drift_boost_tick, normal_booster_time, team_booster_time, start_booster_time,
    inst_gauge_len, inst_min_usable, inst_cooldown_u32, inst_min_vel_loss,
    charge_wall, charge_wall_added,
    charger_use_count_u32, charger_use_time,
    dual_trans_low, dual_tick_min, dual_tick_max, tick_ms, frame_idx,
    SLOTS: tl.constexpr, ITEM_MODE: tl.constexpr, TEAM_BOOSTER: tl.constexpr,
    GRIP_MODE: tl.constexpr, DUAL_ENABLED: tl.constexpr, DUAL_AUTO: tl.constexpr,
    JS_PARITY: tl.constexpr,
    envs, BLOCK: tl.constexpr, ZERO_DROP_V8: tl.constexpr = False,
):
    """Per-frame clock advance + PageInput edge dispatch + frame_pre."""
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = (e < envs) & (tl.load(act_active_ptr + e, mask=e < envs, other=0) != 0)
    if tl.max(m.to(tl.int32), axis=0) == 0:
        return

    tick_ms_f64 = tl.zeros((), tl.float64) + tick_ms
    tick_ms_f32 = tl.zeros((), tl.float32) + tick_ms
    now_ms = tl.load(now_ms_ptr + e, mask=m, other=10000.0) + tick_ms_f64
    start_at = tl.load(start_at_ptr + e, mask=m, other=0.0)
    tl.store(now_ms_ptr + e, now_ms, mask=m)

    # Load accumulator state
    left_held = tl.load(acc_i32_ptr + e * 10 + 0, mask=m, other=0) != 0
    right_held = tl.load(acc_i32_ptr + e * 10 + 1, mask=m, other=0) != 0
    raw_drift = tl.load(acc_i32_ptr + e * 10 + 2, mask=m, other=0) != 0
    der_drift = tl.load(acc_i32_ptr + e * 10 + 3, mask=m, other=0) != 0
    started_hold = tl.load(acc_i32_ptr + e * 10 + 4, mask=m, other=0) != 0
    fwd_src = tl.load(acc_i32_ptr + e * 10 + 5, mask=m, other=0)
    rev_src = tl.load(acc_i32_ptr + e * 10 + 6, mask=m, other=0)
    raw_st = tl.load(acc_i32_ptr + e * 10 + 7, mask=m, other=0)
    marker = tl.load(acc_i32_ptr + e * 10 + 8, mask=m, other=0)
    press_cnt = tl.load(acc_i32_ptr + e * 10 + 9, mask=m, other=0)
    drift_dir = tl.load(drift_dir_ptr + e, mask=m, other=0)

    # Load runtime fields mutated by key dispatch
    ps = tl.load(n_pack_ptr + 35 * stride_env + e, mask=m, other=0.0)
    state_rem = tl.load(n_pack_ptr + 36 * stride_env + e, mask=m, other=0.0)
    b44 = tl.load(n_pack_ptr + 33 * stride_env + e, mask=m, other=0.0)
    b50 = tl.load(n_pack_ptr + 34 * stride_env + e, mask=m, other=0.0)
    drift_decay = tl.load(n_pack_ptr + 30 * stride_env + e, mask=m, other=0.0)
    local_fwd = tl.load(n_pack_ptr + 52 * stride_env + e, mask=m, other=0.0)
    body_spd = tl.load(n_pack_ptr + 55 * stride_env + e, mask=m, other=0.0)
    road_trans = tl.load(n_pack_ptr + 29 * stride_env + e, mask=m, other=0.0)
    inst_gauge = tl.load(n_pack_ptr + 7 * stride_env + e, mask=m, other=0.0)
    res_boost_cnt = tl.load(n_pack_ptr + 18 * stride_env + e, mask=m, other=0.0)
    chg_uses = tl.load(n_pack_ptr + 46 * stride_env + e, mask=m, other=0.0)
    chg_acts = tl.load(n_pack_ptr + 47 * stride_env + e, mask=m, other=0.0)
    chg_pend = tl.load(n_pack_ptr + 48 * stride_env + e, mask=m, other=0.0)
    chg_scale = tl.load(n_pack_ptr + 89 * stride_env + e, mask=m, other=1.0)
    chg_exp_f64 = tl.load(charger_exp_ptr + e, mask=m, other=0.0)
    dual_mode = tl.load(n_pack_ptr + 37 * stride_env + e, mask=m, other=0.0)
    dual_state = tl.load(n_pack_ptr + 38 * stride_env + e, mask=m, other=0.0)
    dual_rem = tl.load(n_pack_ptr + 84 * stride_env + e, mask=m, other=0.0)
    speed_kmh = tl.load(n_pack_ptr + 57 * stride_env + e, mask=m, other=0.0)

    act_drift = tl.load(f_pack_ptr + 0 * stride_env + e, mask=m, other=0.0) != 0.0
    trig_phase = tl.load(f_pack_ptr + 1 * stride_env + e, mask=m, other=0.0) != 0.0
    del_drift = tl.load(f_pack_ptr + 3 * stride_env + e, mask=m, other=0.0) != 0.0
    inst_act = tl.load(f_pack_ptr + 6 * stride_env + e, mask=m, other=0.0) != 0.0
    tail_latch = tl.load(f_pack_ptr + 9 * stride_env + e, mask=m, other=0.0) != 0.0
    fwd_oneshot = tl.load(f_pack_ptr + 10 * stride_env + e, mask=m, other=0.0) != 0.0
    race_locked = tl.load(f_pack_ptr + 12 * stride_env + e, mask=m, other=0.0) != 0.0
    chg_en = tl.load(f_pack_ptr + 16 * stride_env + e, mask=m, other=0.0) != 0.0
    chg_act = tl.load(f_pack_ptr + 17 * stride_env + e, mask=m, other=0.0) != 0.0
    contact_wk = tl.load(f_pack_ptr + 20 * stride_env + e, mask=m, other=0.0) != 0.0
    dual_spd_lock = tl.load(f_pack_ptr + 33 * stride_env + e, mask=m, other=0.0) != 0.0
    surf_code = tl.load(surface_ptr + e, mask=m, other=0)

    now_u32 = now_ms.to(tl.int64) & 0xFFFFFFFF
    # In physref.py, snapshot is captured before events; in KartEnv.route(), snapshot is read per event.
    snap_fwd_pre = fwd_src

    # 0: UP (FORWARD) — supports native V8 intra-tick 0ms UP_RETAP (raw_w_up == 2 on frame_idx == 0 when h_up is True)
    raw_w_up = tl.load(want_keys_ptr + e * 7 + 0, mask=m, other=0)
    w_up = raw_w_up != 0
    h_up = tl.load(held_keys_ptr + e * 7 + 0, mask=m, other=0) != 0
    pulse_up = m & (raw_w_up == 2) & (frame_idx == 0) & h_up

    # First half of 0ms UP_RETAP ({action: 2, down: false}):
    up_rel_p = pulse_up & ((ps < 13.0) | (ps > 16.0))
    ps = tl.where(up_rel_p, 0.0, ps)
    state_rem = tl.where(up_rel_p, 0.0, state_rem)
    if JS_PARITY:
        # Match kartenv.ts:commandTime() (commit af8aefb1):
        # dualBoost === "auto" or countdown (now_ms <= start_at) uses now_ms;
        # AI-ranking "keys"/"assist" during racing (now_ms > start_at) uses now_ms - tick_ms.
        event_ms = now_ms if DUAL_AUTO else tl.where(now_ms <= start_at, now_ms, now_ms - tick_ms_f64)
        rb_p = pulse_up & (tl.abs(event_ms - start_at) <= 100.0) & (ps == 0.0)
        ps = tl.where(rb_p, 1.0, ps)
        state_rem = tl.where(rb_p, start_booster_time, state_rem)

    # Normal edge OR second half of 0ms UP_RETAP ({action: 2, down: true}):
    ev_up = (m & (w_up != h_up)) | pulse_up
    tl.store(held_keys_ptr + e * 7 + 0, tl.where(w_up, 1, 0), mask=ev_up)
    fwd_src = tl.where(ev_up, tl.where(w_up, 1, 0), fwd_src)
    marker = tl.where(ev_up, _set_bits(marker, 1, 2, w_up), marker)
    up_down = ev_up & w_up
    fwd_oneshot = tl.where(up_down, True, fwd_oneshot)
    if not GRIP_MODE:
        ib = up_down & (b50 > 0.0)
        b50 = tl.where(ib, 0.0, b50)
        b44 = tl.where(ib, drift_boost_tick, b44)
        ps = tl.where(ib, 2.0, ps)
        state_rem = tl.where(ib, 0.0, state_rem)
    up_rel = m & (w_up != h_up) & (~w_up) & ((ps < 13.0) | (ps > 16.0))
    ps = tl.where(up_rel, 0.0, ps)
    state_rem = tl.where(up_rel, 0.0, state_rem)
    if JS_PARITY:
        rb = ev_up & (tl.abs(event_ms - start_at) <= 100.0) & (ps == 0.0)
        ps = tl.where(rb, 1.0, ps)
        state_rem = tl.where(rb, start_booster_time, state_rem)

    # 1: DOWN (REVERSE)
    w_dn = tl.load(want_keys_ptr + e * 7 + 1, mask=m, other=0) != 0
    h_dn = tl.load(held_keys_ptr + e * 7 + 1, mask=m, other=0) != 0
    ev_dn = m & (w_dn != h_dn)
    tl.store(held_keys_ptr + e * 7 + 1, tl.where(w_dn, 1, 0), mask=ev_dn)
    rev_src = tl.where(ev_dn, tl.where(w_dn, 1, 0), rev_src)
    marker = tl.where(ev_dn, _set_bits(marker, 4, 8, w_dn), marker)

    # 2a: LEFT (STEER_LEFT) — normal edge (runs BEFORE RIGHT unless raw_w_lt == 2 on frame_idx == 0!)
    # V19.0 repeat_down contract (#313):
    #   raw_w_lt == 2 on frame_idx == 0 ALWAYS dispatches {action: 0, down: true} AFTER RIGHT without releasing
    #   held_keys (supporting both held L+R+Shift repeat-down steer-flip AND intra-tick [{1,true},{0,true}] order!).
    raw_w_lt = tl.load(want_keys_ptr + e * 7 + 2, mask=m, other=0)
    w_lt = raw_w_lt != 0
    h_lt = tl.load(held_keys_ptr + e * 7 + 2, mask=m, other=0) != 0
    rep_lt = m & (raw_w_lt == 2) & (frame_idx == 0)
    ev_lt = m & (w_lt != h_lt) & (~rep_lt)
    tl.store(held_keys_ptr + e * 7 + 2, tl.where(w_lt, 1, 0), mask=ev_lt)
    new_rs_lt = tl.where(w_lt, 1, tl.where(right_held, -1, 0))
    left_held = tl.where(ev_lt, w_lt, left_held)
    raw_st = tl.where(ev_lt, new_rs_lt, raw_st)
    m_pos = _set_bits(_set_bits(marker, 16, 32, True), 64, 128, False)
    m_neg = _set_bits(_set_bits(marker, 64, 128, True), 16, 32, False)
    m_zero = _set_bits(_set_bits(marker, 16, 32, False), 64, 128, False)
    marker = tl.where(ev_lt, tl.where(raw_st > 0, m_pos, tl.where(raw_st < 0, m_neg, m_zero)), marker)
    # update_drift_chord on LEFT
    ds_lt = ev_lt & w_lt & raw_drift & (raw_st != 0) & (~started_hold)
    started_hold = tl.where(ds_lt, True, started_hold)
    der_drift = tl.where(ds_lt, True, tl.where(ev_lt & (~w_lt), raw_drift, der_drift))
    if not GRIP_MODE:
        can_ds = ds_lt & (drift_decay <= 0.0)
        act_drift = tl.where(can_ds, True, act_drift)
        trig_phase = tl.where(can_ds, True, trig_phase)
        tail_latch = tl.where(can_ds, local_fwd > 0.0, tail_latch)
        del_drift = tl.where(can_ds & (~contact_wk), True, del_drift)
        drift_dir = tl.where(ds_lt, tl.where(raw_st > 0, 1, -1), drift_dir)
        stop_lt = ev_lt & (~w_lt)
        dirt_tr = stop_lt & (surf_code == 3) & act_drift & (road_trans <= 0.0)
        sf = div(body_spd, 120.0)
        road_trans = tl.where(dirt_tr, mul(10.0, mul(sf, sf)), road_trans)
        act_drift = tl.where(stop_lt, False, act_drift)
        del_drift = tl.where(stop_lt, False, del_drift)

    # 3: RIGHT (STEER_RIGHT) — raw_w_rt == 2 on frame_idx == 0 ALWAYS dispatches {action: 1, down: true} without release!
    raw_w_rt = tl.load(want_keys_ptr + e * 7 + 3, mask=m, other=0)
    w_rt = raw_w_rt != 0
    h_rt = tl.load(held_keys_ptr + e * 7 + 3, mask=m, other=0) != 0
    rep_rt = m & (raw_w_rt == 2) & (frame_idx == 0)
    ev_rt = (m & (w_rt != h_rt)) | rep_rt
    tl.store(held_keys_ptr + e * 7 + 3, tl.where(w_rt, 1, 0), mask=ev_rt)
    new_rs_rt = tl.where(w_rt, -1, tl.where(left_held, 1, 0))
    right_held = tl.where(ev_rt, w_rt, right_held)
    raw_st = tl.where(ev_rt, new_rs_rt, raw_st)
    m_pos = _set_bits(_set_bits(marker, 16, 32, True), 64, 128, False)
    m_neg = _set_bits(_set_bits(marker, 64, 128, True), 16, 32, False)
    m_zero = _set_bits(_set_bits(marker, 16, 32, False), 64, 128, False)
    marker = tl.where(ev_rt, tl.where(raw_st > 0, m_pos, tl.where(raw_st < 0, m_neg, m_zero)), marker)
    ds_rt = ev_rt & w_rt & raw_drift & (raw_st != 0) & (~started_hold)
    started_hold = tl.where(ds_rt, True, started_hold)
    der_drift = tl.where(ds_rt, True, tl.where(ev_rt & (~w_rt), raw_drift, der_drift))
    if not GRIP_MODE:
        can_ds = ds_rt & (drift_decay <= 0.0)
        act_drift = tl.where(can_ds, True, act_drift)
        trig_phase = tl.where(can_ds, True, trig_phase)
        tail_latch = tl.where(can_ds, local_fwd > 0.0, tail_latch)
        del_drift = tl.where(can_ds & (~contact_wk), True, del_drift)
        drift_dir = tl.where(ds_rt, tl.where(raw_st > 0, 1, -1), drift_dir)
        stop_rt = ev_rt & (~w_rt)
        dirt_tr = stop_rt & (surf_code == 3) & act_drift & (road_trans <= 0.0)
        sf = div(body_spd, 120.0)
        road_trans = tl.where(dirt_tr, mul(10.0, mul(sf, sf)), road_trans)
        act_drift = tl.where(stop_rt, False, act_drift)
        del_drift = tl.where(stop_rt, False, del_drift)

    # 2b: Deferred LEFT repeat_down / force-down LAST (raw_w_lt == 2 on frame_idx == 0; 0 overhead when unused!)
    if tl.max(rep_lt.to(tl.int32), axis=0) > 0:
        tl.store(held_keys_ptr + e * 7 + 2, 1, mask=rep_lt)
        left_held = tl.where(rep_lt, True, left_held)
        raw_st = tl.where(rep_lt, 1, raw_st)
        m_pos2 = _set_bits(_set_bits(marker, 16, 32, True), 64, 128, False)
        marker = tl.where(rep_lt, m_pos2, marker)
        ds_lt2 = rep_lt & raw_drift & (~started_hold)
        started_hold = tl.where(ds_lt2, True, started_hold)
        der_drift = tl.where(ds_lt2, True, der_drift)
        if not GRIP_MODE:
            can_ds2 = ds_lt2 & (drift_decay <= 0.0)
            act_drift = tl.where(can_ds2, True, act_drift)
            trig_phase = tl.where(can_ds2, True, trig_phase)
            tail_latch = tl.where(can_ds2, local_fwd > 0.0, tail_latch)
            del_drift = tl.where(can_ds2 & (~contact_wk), True, del_drift)
            drift_dir = tl.where(ds_lt2, 1, drift_dir)

    # 4: DRIFT
    w_dr = tl.load(want_keys_ptr + e * 7 + 4, mask=m, other=0) != 0
    h_dr = tl.load(held_keys_ptr + e * 7 + 4, mask=m, other=0) != 0
    ev_dr = m & (w_dr != h_dr)
    tl.store(held_keys_ptr + e * 7 + 4, tl.where(w_dr, 1, 0), mask=ev_dr)
    raw_drift = tl.where(ev_dr, w_dr, raw_drift)
    press_cnt = tl.where(ev_dr & w_dr, (press_cnt + 1) & 0xFFFF, press_cnt)
    started_hold = tl.where(ev_dr & (~w_dr), False, started_hold)
    ds_dr = ev_dr & w_dr & raw_drift & (raw_st != 0) & (~started_hold)
    started_hold = tl.where(ds_dr, True, started_hold)
    der_drift = tl.where(ds_dr, True, tl.where(ev_dr & (~w_dr), raw_drift, der_drift))
    if not GRIP_MODE:
        can_ds = ds_dr & (drift_decay <= 0.0)
        act_drift = tl.where(can_ds, True, act_drift)
        trig_phase = tl.where(can_ds, True, trig_phase)
        tail_latch = tl.where(can_ds, local_fwd > 0.0, tail_latch)
        del_drift = tl.where(can_ds & (~contact_wk), True, del_drift)
        drift_dir = tl.where(ds_dr, tl.where(raw_st > 0, 1, -1), drift_dir)
        stop_dr = ev_dr & (~w_dr)
        dirt_tr = stop_dr & (surf_code == 3) & act_drift & (road_trans <= 0.0)
        sf = div(body_spd, 120.0)
        road_trans = tl.where(dirt_tr, mul(10.0, mul(sf, sf)), road_trans)
        act_drift = tl.where(stop_dr, False, act_drift)
        del_drift = tl.where(stop_dr, False, del_drift)

    # 5: BOOST (USE_ITEM) — supports gated V8 0ms BOOST_RETAP, raw_w_bs==2 (held retap), and raw_w_bs==3 (tap+release)
    raw_w_bs = tl.load(want_keys_ptr + e * 7 + 5, mask=m, other=0)
    w_bs = (raw_w_bs == 1) | (raw_w_bs == 2)
    h_bs = tl.load(held_keys_ptr + e * 7 + 5, mask=m, other=0) != 0
    ev_bs = m & (w_bs != h_bs)
    tl.store(held_keys_ptr + e * 7 + 5, tl.where(w_bs, 1, 0), mask=ev_bs)
    pulse_bs = m & (((raw_w_bs == 2) & h_bs) | (raw_w_bs == 3)) & (frame_idx == 0)
    held_bs = (m & (frame_idx == 0) & w_bs & h_bs) if ZERO_DROP_V8 else tl.zeros((BLOCK,), tl.int1)
    cand_bs = (ev_bs & w_bs) | pulse_bs | held_bs
    if (not ITEM_MODE) and (tl.max(cand_bs.to(tl.int32), axis=0) > 0):
        fwd_for_boost = fwd_src if JS_PARITY else snap_fwd_pre
        s0 = tl.load(speed_slots_ptr + e * SLOTS + 0, mask=cand_bs, other=-1)
        d0 = tl.load(slot_dis_ptr + e * SLOTS + 0, mask=cand_bs, other=1) != 0
        is_team = (s0 == TEAM_BOOSTER_SLOT) & TEAM_BOOSTER
        slot_ready_bs = (
            ((ps == 0.0) | (ps == 18.0))
            & (fwd_for_boost > 0)
            & (~d0)
            & ((s0 == BOOSTER_SLOT) | is_team)
        )
        dual_arm_bs = (
            ((ps == 3.0) | (ps == 4.0)) & (dual_state == 8.0)
            if (DUAL_ENABLED and (not DUAL_AUTO))
            else tl.zeros((BLOCK,), tl.int1)
        )
        fire_bs = (ev_bs & w_bs) | pulse_bs | (held_bs & (slot_ready_bs | dual_arm_bs))
        can_start = fire_bs & slot_ready_bs
        if tl.max(can_start.to(tl.int32), axis=0) > 0:
            # Shift speed_slots & slot_dis left by 1
            if SLOTS > 1:
                for si in tl.static_range(SLOTS - 1):
                    nxt_s = tl.load(speed_slots_ptr + e * SLOTS + si + 1, mask=can_start, other=-1)
                    nxt_d = tl.load(slot_dis_ptr + e * SLOTS + si + 1, mask=can_start, other=0)
                    tl.store(speed_slots_ptr + e * SLOTS + si, nxt_s, mask=can_start)
                    tl.store(slot_dis_ptr + e * SLOTS + si, nxt_d, mask=can_start)
            tl.store(speed_slots_ptr + e * SLOTS + (SLOTS - 1), -1, mask=can_start)
            tl.store(slot_dis_ptr + e * SLOTS + (SLOTS - 1), 0, mask=can_start)

            cnt_n = tl.zeros((BLOCK,), tl.int32)
            for si in tl.static_range(SLOTS):
                sv = tl.load(speed_slots_ptr + e * SLOTS + si, mask=can_start, other=-1)
                cnt_n += tl.where((sv == BOOSTER_SLOT) | (sv == TEAM_BOOSTER_SLOT), 1, 0)
            tl.store(nitro_ptr + e, cnt_n, mask=can_start)

            dur = tl.where(is_team, team_booster_time, normal_booster_time)
            ps = tl.where(can_start, tl.where(is_team, 4.0, 3.0), ps)
            dual_spd_lock = tl.where(can_start, False, dual_spd_lock)
            state_rem = tl.where(can_start, dur, state_rem)

            unlk = can_start & (~race_locked)
            res_boost_cnt = tl.where(unlk, ((res_boost_cnt.to(tl.int64) + 1) & 0xFFFFFFFF).to(tl.float32), res_boost_cnt)
            chg_uses = tl.where(unlk, chg_uses + 1.0, chg_uses)
            chg_pend = tl.where(unlk & chg_en & (~chg_act), chg_pend + 1.0, chg_pend)
            cuc_i64 = tl.zeros((), tl.int64) + charger_use_count_u32
            if charger_use_count_u32 > 0:
                safe_cuc = tl.maximum(1, cuc_i64)
                q_uses = (chg_uses.to(tl.int64) // safe_cuc).to(tl.float32)
                cur_upd_u32 = tl.load(now_i_ptr + e, mask=m, other=0) & 0xFFFFFFFF
                act_chg = (
                    unlk & chg_en & (~chg_act)
                    & (chg_uses != 0.0)
                    & (q_uses > chg_acts)
                    & (~(chg_exp_f64 > cur_upd_u32.to(tl.float64)))
                    & (chg_pend.to(tl.int64) == cuc_i64)
                )
                chg_act = tl.where(act_chg, True, chg_act)
                chg_acts = tl.where(act_chg, chg_acts + 1.0, chg_acts)
                chg_pend = tl.where(act_chg, 0.0, chg_pend)
                dur_chg = tl.maximum(1.0, mul(charger_use_time, chg_scale)).to(tl.int64)
                new_exp = ((cur_upd_u32 + dur_chg) & 0xFFFFFFFF).to(tl.float64)
                chg_exp_f64 = tl.where(act_chg, new_exp, chg_exp_f64)

        # arm_dual_booster
        if DUAL_ENABLED:
            arm_chk = fire_bs & ((ps == 3.0) | (ps == 4.0))
            if tl.max(arm_chk.to(tl.int32), axis=0) > 0:
                lck = arm_chk & dual_spd_lock
                dual_state = tl.where(lck, 4.0, dual_state)
                dual_mode = tl.where(lck, 0.0, dual_mode)
                dual_rem = tl.where(lck, 0.0, dual_rem)
                live_d = arm_chk & (~dual_spd_lock)
                dur_d = tl.where(ps == 4.0, team_booster_time, normal_booster_time)
                el_d = dur_d - state_rem
                tk_d = div(dur_d, 100.0)
                mn_d = mul(tk_d, dual_tick_min).to(tl.int32).to(tl.float32)
                mx_d = mul(tk_d, dual_tick_max).to(tl.int32).to(tl.float32)
                cls_d = tl.where(
                    el_d > mx_d + 50.0, 3.0,
                    tl.where(
                        el_d < mn_d, 2.0,
                        tl.where(
                            dual_trans_low > speed_kmh, 4.0,
                            tl.where(dual_state == 6.0, 6.0, 7.0 if DUAL_AUTO else 8.0),
                        ),
                    ),
                )
                below_d = live_d & (cls_d < 6.0)
                dual_state = tl.where(below_d, cls_d, dual_state)
                dual_rem = tl.where(below_d, 0.0, dual_rem)
                dual_mode = tl.where(below_d & (dual_mode == 1.0), 0.0, dual_mode)
                good_d = live_d & (cls_d >= 6.0)
                dual_mode = tl.where(good_d, 1.0, dual_mode)
                dual_rem = tl.where(good_d, tl.maximum(0.0, mx_d - el_d), dual_rem)
                dual_state = tl.where(good_d, 6.0, dual_state)

    # 6: EXCEED (GAUGE_STATE) — supports gated V8 0ms EXCEED_RETAP, raw_w_ex==2 (held retap), and raw_w_ex==3 (tap+release)
    raw_w_ex = tl.load(want_keys_ptr + e * 7 + 6, mask=m, other=0)
    w_ex = (raw_w_ex == 1) | (raw_w_ex == 2)
    h_ex = tl.load(held_keys_ptr + e * 7 + 6, mask=m, other=0) != 0
    ev_ex = m & (w_ex != h_ex)
    tl.store(held_keys_ptr + e * 7 + 6, tl.where(w_ex, 1, 0), mask=ev_ex)
    allow_ex = (~race_locked) if JS_PARITY else tl.full((BLOCK,), True, tl.int1)
    pulse_ex = m & (((raw_w_ex == 2) & h_ex) | (raw_w_ex == 3)) & (frame_idx == 0)
    retap_ex = (m & (frame_idx == 0) & w_ex & h_ex & (~inst_act)) if ZERO_DROP_V8 else tl.zeros((BLOCK,), tl.int1)
    fire_ex = ((ev_ex & w_ex) | pulse_ex | retap_ex) & allow_ex & (inst_gauge_len > 0.0) & (inst_gauge >= inst_min_usable)
    inst_act = tl.where(fire_ex, True, inst_act)

    # Store updated PageInput state
    tl.store(acc_i32_ptr + e * 10 + 0, tl.where(left_held, 1, 0), mask=m)
    tl.store(acc_i32_ptr + e * 10 + 1, tl.where(right_held, 1, 0), mask=m)
    tl.store(acc_i32_ptr + e * 10 + 2, tl.where(raw_drift, 1, 0), mask=m)
    tl.store(acc_i32_ptr + e * 10 + 3, tl.where(der_drift, 1, 0), mask=m)
    tl.store(acc_i32_ptr + e * 10 + 4, tl.where(started_hold, 1, 0), mask=m)
    tl.store(acc_i32_ptr + e * 10 + 5, fwd_src, mask=m)
    tl.store(acc_i32_ptr + e * 10 + 6, rev_src, mask=m)
    tl.store(acc_i32_ptr + e * 10 + 7, raw_st, mask=m)
    tl.store(acc_i32_ptr + e * 10 + 8, marker, mask=m)
    tl.store(acc_i32_ptr + e * 10 + 9, press_cnt, mask=m)
    tl.store(drift_dir_ptr + e, drift_dir, mask=m)
    tl.store(charger_exp_ptr + e, chg_exp_f64, mask=m)

    # Write LiveDevice substep inputs
    tl.store(fwd_in_ptr + e, fwd_src.to(tl.float32), mask=m)
    tl.store(rev_in_ptr + e, rev_src.to(tl.float32), mask=m)
    tl.store(raw_steer_ptr + e, raw_st.to(tl.float32), mask=m)
    tl.store(inverted_ptr + e, 0.0, mask=m)

    # Frame header + frame_pre
    tl.store(now_i_ptr + e, now_u32, mask=m)
    tl.store(n_pack_ptr + 19 * stride_env + e, now_u32.to(tl.float32), mask=m)
    tl.store(n_pack_ptr + 20 * stride_env + e, rev_src.to(tl.float32), mask=m)

    live_accel = tl.load(n_pack_ptr + 40 * stride_env + e, mask=m, other=0.0)
    live_drag = tl.load(n_pack_ptr + 41 * stride_env + e, mask=m, other=0.0)
    tl.store(saved_accel_ptr + e, live_accel, mask=m)
    tl.store(saved_drag_ptr + e, live_drag, mask=m)

    grounded = tl.load(grounded_ptr + e, mask=m, other=0.0) > 0.0
    on_jump = grounded & (surf_code == 6)
    tl.store(n_pack_ptr + 40 * stride_env + e, tl.where(on_jump, 6000.0, live_accel), mask=m)
    tl.store(n_pack_ptr + 41 * stride_env + e, tl.where(on_jump, 0.5, live_drag), mask=m)

    # Clear frame motion flags
    tl.store(f_pack_ptr + 25 * stride_env + e, 0.0, mask=m)
    tl.store(n_pack_ptr + 59 * stride_env + e, 0.0, mask=m)
    tl.store(f_pack_ptr + 22 * stride_env + e, 0.0, mask=m)
    tl.store(n_pack_ptr + 58 * stride_env + e, 0.0, mask=m)

    # update_event_gravity
    g_div = tl.load(n_pack_ptr + 44 * stride_env + e, mask=m, other=1.0)
    g_anc = tl.load(n_pack_ptr + 45 * stride_env + e, mask=m, other=0.0)
    g_start = (g_div != 1.0) & (g_anc == 0.0)
    g_anc_u32 = _u32(g_anc)
    g_done = (~g_start) & (~(((now_u32 - g_anc_u32) & 0xFFFFFFFF) <= 1000)) & (g_div != 1.0) & grounded
    g_anc = tl.where(g_start, now_u32.to(tl.float32), tl.where(g_done, 0.0, g_anc))
    g_div = tl.where(g_done, 1.0, g_div)
    tl.store(n_pack_ptr + 44 * stride_env + e, g_div, mask=m)
    tl.store(n_pack_ptr + 45 * stride_env + e, g_anc, mask=m)

    # settle_instant_wall_charge
    if (inst_cooldown_u32 != 0) & (inst_gauge_len > 0.0):
        iw_anc = _u32(tl.load(n_pack_ptr + 9 * stride_env + e, mask=m, other=0.0))
        iw_cd = tl.load(n_pack_ptr + 10 * stride_env + e, mask=m, other=0.0)
        iw_pre = tl.load(n_pack_ptr + 8 * stride_env + e, mask=m, other=0.0)
        iw_idle = iw_anc == 0
        iw_pre = tl.where(iw_idle, speed_kmh, iw_pre)
        iw_hot = (~iw_idle) & (iw_cd == 0.0) & (~(now_u32 < ((iw_anc + 500) & 0xFFFFFFFF)))
        loss = sub(iw_pre, speed_kmh)
        weak = loss < inst_min_vel_loss
        new_iw_anc = tl.where(iw_hot, 0.0, iw_anc.to(tl.float32))
        new_iw_cd = tl.where(iw_hot & (~weak), now_u32.to(tl.float32), iw_cd)
        cw_base = tl.zeros((BLOCK,), tl.float32) + charge_wall
        cw_add = tl.zeros((BLOCK,), tl.float32) + charge_wall_added
        ig_len_v = tl.zeros((BLOCK,), tl.float32) + inst_gauge_len
        rate_w = tl.where(JS_PARITY & chg_en & chg_act, add(cw_base, cw_add), cw_base)
        chg_amt = mul(rate_w, ig_len_v)
        inst_gauge = tl.where(iw_hot & (~weak), tl.minimum(ig_len_v, add(inst_gauge, chg_amt)), inst_gauge)
        tl.store(n_pack_ptr + 8 * stride_env + e, iw_pre, mask=m)
        tl.store(n_pack_ptr + 9 * stride_env + e, new_iw_anc, mask=m)
        tl.store(n_pack_ptr + 10 * stride_env + e, new_iw_cd, mask=m)

    # advance_obstacle_suppression
    obs_rem = tl.load(n_pack_ptr + 74 * stride_env + e, mask=m, other=0.0)
    obs_act = obs_rem > 0.0
    if tl.max((m & obs_act).to(tl.int32), axis=0) > 0:
        obs_new = tl.maximum(0.0, obs_rem - tick_ms_f32)
        tl.store(n_pack_ptr + 74 * stride_env + e, obs_new, mask=m & obs_act)
        obs_done = m & obs_act & (obs_new == 0.0)
        tl.store(f_pack_ptr + 29 * stride_env + e, 0.0, mask=obs_done & (~race_locked))
        tl.store(n_pack_ptr + 75 * stride_env + e, 0.0, mask=obs_done)
        tl.store(f_pack_ptr + 28 * stride_env + e, 0.0, mask=obs_done)
        tl.store(f_pack_ptr + 31 * stride_env + e, 1.0, mask=obs_done)

    # Store mutated runtime numbers & flags
    tl.store(n_pack_ptr + 7 * stride_env + e, inst_gauge, mask=m)
    tl.store(n_pack_ptr + 18 * stride_env + e, res_boost_cnt, mask=m)
    tl.store(n_pack_ptr + 29 * stride_env + e, road_trans, mask=m)
    tl.store(n_pack_ptr + 33 * stride_env + e, b44, mask=m)
    tl.store(n_pack_ptr + 34 * stride_env + e, b50, mask=m)
    tl.store(n_pack_ptr + 35 * stride_env + e, ps, mask=m)
    tl.store(n_pack_ptr + 36 * stride_env + e, state_rem, mask=m)
    tl.store(n_pack_ptr + 37 * stride_env + e, dual_mode, mask=m)
    tl.store(n_pack_ptr + 38 * stride_env + e, dual_state, mask=m)
    tl.store(n_pack_ptr + 46 * stride_env + e, chg_uses, mask=m)
    tl.store(n_pack_ptr + 47 * stride_env + e, chg_acts, mask=m)
    tl.store(n_pack_ptr + 48 * stride_env + e, chg_pend, mask=m)
    tl.store(n_pack_ptr + 49 * stride_env + e, chg_exp_f64.to(tl.float32), mask=m)
    tl.store(n_pack_ptr + 84 * stride_env + e, dual_rem, mask=m)

    tl.store(f_pack_ptr + 0 * stride_env + e, tl.where(act_drift, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 1 * stride_env + e, tl.where(trig_phase, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 3 * stride_env + e, tl.where(del_drift, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 6 * stride_env + e, tl.where(inst_act, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 9 * stride_env + e, tl.where(tail_latch, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 10 * stride_env + e, tl.where(fwd_oneshot, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 17 * stride_env + e, tl.where(chg_act, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 33 * stride_env + e, tl.where(dual_spd_lock, 1.0, 0.0), mask=m)


@triton.jit
def frame_begin_ordered_kernel(
    events_ptr, lengths_ptr, EVENT_CAP: tl.constexpr,
    ordered_held_ptr, ordered_rescues_ptr, ordered_valid_ptr, rescues_ptr, acc_meta_ptr, tacho_ptr,
    act_active_ptr, want_keys_ptr, held_keys_ptr,
    acc_i32_ptr,  # (B, 10): left, right, raw_drift, derived_drift, started_hold, fwd_src, rev_src, raw_steer, marker, press_cnt
    drift_dir_ptr, speed_slots_ptr, slot_dis_ptr, nitro_ptr,
    now_ms_ptr, start_at_ptr, charger_exp_ptr,
    n_pack_ptr, f_pack_ptr, stride_env,
    now_i_ptr, grounded_ptr, surface_ptr,
    fwd_in_ptr, rev_in_ptr, raw_steer_ptr, inverted_ptr,
    saved_accel_ptr, saved_drag_ptr,
    # Scalar vehicle / tuning constants
    drift_boost_tick, normal_booster_time, team_booster_time, start_booster_time,
    inst_gauge_len, inst_min_usable, inst_cooldown_u32, inst_min_vel_loss,
    charge_wall, charge_wall_added,
    charger_use_count_u32, charger_use_time,
    dual_trans_low, dual_tick_min, dual_tick_max, tick_ms, frame_idx,
    SLOTS: tl.constexpr, ITEM_MODE: tl.constexpr, TEAM_BOOSTER: tl.constexpr,
    GRIP_MODE: tl.constexpr, DUAL_ENABLED: tl.constexpr, DUAL_AUTO: tl.constexpr,
    JS_PARITY: tl.constexpr,
    envs, BLOCK: tl.constexpr, ZERO_DROP_V8: tl.constexpr = False,
):
    """One clock advance; consume ordered events before frame_pre."""
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = (e < envs) & (tl.load(act_active_ptr + e, mask=e < envs, other=0) != 0)
    if tl.max(m.to(tl.int32), axis=0) == 0:
        return

    tick_ms_f64 = tl.zeros((), tl.float64) + tick_ms
    tick_ms_f32 = tl.zeros((), tl.float32) + tick_ms
    now_ms = tl.load(now_ms_ptr + e, mask=m, other=10000.0) + tick_ms_f64
    start_at = tl.load(start_at_ptr + e, mask=m, other=0.0)
    tl.store(now_ms_ptr + e, now_ms, mask=m)

    # Load accumulator state
    left_held = tl.load(acc_i32_ptr + e * 10 + 0, mask=m, other=0) != 0
    right_held = tl.load(acc_i32_ptr + e * 10 + 1, mask=m, other=0) != 0
    raw_drift = tl.load(acc_i32_ptr + e * 10 + 2, mask=m, other=0) != 0
    der_drift = tl.load(acc_i32_ptr + e * 10 + 3, mask=m, other=0) != 0
    started_hold = tl.load(acc_i32_ptr + e * 10 + 4, mask=m, other=0) != 0
    fwd_src = tl.load(acc_i32_ptr + e * 10 + 5, mask=m, other=0)
    rev_src = tl.load(acc_i32_ptr + e * 10 + 6, mask=m, other=0)
    raw_st = tl.load(acc_i32_ptr + e * 10 + 7, mask=m, other=0)
    marker = tl.load(acc_i32_ptr + e * 10 + 8, mask=m, other=0)
    press_cnt = tl.load(acc_i32_ptr + e * 10 + 9, mask=m, other=0)
    drift_dir = tl.load(drift_dir_ptr + e, mask=m, other=0)

    # Load runtime fields mutated by key dispatch
    ps = tl.load(n_pack_ptr + 35 * stride_env + e, mask=m, other=0.0)
    state_rem = tl.load(n_pack_ptr + 36 * stride_env + e, mask=m, other=0.0)
    b44 = tl.load(n_pack_ptr + 33 * stride_env + e, mask=m, other=0.0)
    b50 = tl.load(n_pack_ptr + 34 * stride_env + e, mask=m, other=0.0)
    drift_decay = tl.load(n_pack_ptr + 30 * stride_env + e, mask=m, other=0.0)
    local_fwd = tl.load(n_pack_ptr + 52 * stride_env + e, mask=m, other=0.0)
    body_spd = tl.load(n_pack_ptr + 55 * stride_env + e, mask=m, other=0.0)
    road_trans = tl.load(n_pack_ptr + 29 * stride_env + e, mask=m, other=0.0)
    inst_gauge = tl.load(n_pack_ptr + 7 * stride_env + e, mask=m, other=0.0)
    res_boost_cnt = tl.load(n_pack_ptr + 18 * stride_env + e, mask=m, other=0.0)
    chg_uses = tl.load(n_pack_ptr + 46 * stride_env + e, mask=m, other=0.0)
    chg_acts = tl.load(n_pack_ptr + 47 * stride_env + e, mask=m, other=0.0)
    chg_pend = tl.load(n_pack_ptr + 48 * stride_env + e, mask=m, other=0.0)
    chg_scale = tl.load(n_pack_ptr + 89 * stride_env + e, mask=m, other=1.0)
    chg_exp_f64 = tl.load(charger_exp_ptr + e, mask=m, other=0.0)
    dual_mode = tl.load(n_pack_ptr + 37 * stride_env + e, mask=m, other=0.0)
    dual_state = tl.load(n_pack_ptr + 38 * stride_env + e, mask=m, other=0.0)
    dual_rem = tl.load(n_pack_ptr + 84 * stride_env + e, mask=m, other=0.0)
    speed_kmh = tl.load(n_pack_ptr + 57 * stride_env + e, mask=m, other=0.0)

    act_drift = tl.load(f_pack_ptr + 0 * stride_env + e, mask=m, other=0.0) != 0.0
    trig_phase = tl.load(f_pack_ptr + 1 * stride_env + e, mask=m, other=0.0) != 0.0
    del_drift = tl.load(f_pack_ptr + 3 * stride_env + e, mask=m, other=0.0) != 0.0
    inst_act = tl.load(f_pack_ptr + 6 * stride_env + e, mask=m, other=0.0) != 0.0
    tail_latch = tl.load(f_pack_ptr + 9 * stride_env + e, mask=m, other=0.0) != 0.0
    fwd_oneshot = tl.load(f_pack_ptr + 10 * stride_env + e, mask=m, other=0.0) != 0.0
    race_locked = tl.load(f_pack_ptr + 12 * stride_env + e, mask=m, other=0.0) != 0.0
    chg_en = tl.load(f_pack_ptr + 16 * stride_env + e, mask=m, other=0.0) != 0.0
    chg_act = tl.load(f_pack_ptr + 17 * stride_env + e, mask=m, other=0.0) != 0.0
    contact_wk = tl.load(f_pack_ptr + 20 * stride_env + e, mask=m, other=0.0) != 0.0
    dual_spd_lock = tl.load(f_pack_ptr + 33 * stride_env + e, mask=m, other=0.0) != 0.0
    surf_code = tl.load(surface_ptr + e, mask=m, other=0)

    now_u32 = now_ms.to(tl.int64) & 0xFFFFFFFF
    # In physref.py, snapshot is captured before events; in KartEnv.route(), snapshot is read per event.
    snap_fwd_pre = fwd_src

    if JS_PARITY:
        event_ms = now_ms if DUAL_AUTO else tl.where(now_ms <= start_at, now_ms, now_ms - tick_ms_f64)
    else:
        event_ms = now_ms
    count = tl.load(lengths_ptr + e, mask=m, other=0)
    batch_down = tl.load(acc_meta_ptr + e * 2, mask=m, other=0)
    drift_released = tl.load(acc_meta_ptr + e * 2 + 1, mask=m, other=0)
    rescues = tl.load(rescues_ptr + e, mask=m, other=0)
    valid = tl.load(ordered_valid_ptr + e, mask=m, other=0) != 0
    resync = valid & (tl.load(ordered_rescues_ptr + e, mask=m, other=0) != rescues)
    count = tl.where(resync, 7, count)
    ei = 0
    while ei < tl.max(count, axis=0):
        em = m & (ei < count)
        off = (e * EVENT_CAP + ei) * 2
        action = tl.load(events_ptr + off, mask=em & (~resync), other=-1)
        down = tl.load(events_ptr + off + 1, mask=em & (~resync), other=0) != 0
        col = tl.where(action == 2, 0, tl.where(action == 3, 1, tl.where(action == 0, 2,
              tl.where(action == 1, 3, tl.where(action == 4, 4, tl.where(action == 5, 5, 6))))))
        col = tl.where(resync, ei, col)
        target = tl.load(want_keys_ptr + e * 7 + tl.minimum(ei, 6), mask=em & resync, other=0) != 0
        existing = tl.load(held_keys_ptr + e * 7 + tl.minimum(ei, 6), mask=em & resync, other=0) != 0
        resync_action = tl.where(ei == 0, 2, tl.where(ei == 1, 3, tl.where(ei == 2, 0,
                        tl.where(ei == 3, 1, tl.where(ei == 4, 4, tl.where(ei == 5, 5, 8))))))
        action = tl.where(resync, resync_action, action)
        down = tl.where(resync, target, down)
        em = em & ((~resync) | (target != existing))
        known = (action == 0) | (action == 1) | (action == 2) | (action == 3) | (action == 4) | (action == 5) | (action == 8)
        tl.store(held_keys_ptr + e * 7 + col, down.to(tl.int32), mask=em & known)
        up_ev = em & (action == 2)
        batch_down = tl.where(up_ev, down.to(tl.int32), batch_down)
        fwd_src = tl.where(up_ev, down.to(tl.int32), fwd_src)
        marker = tl.where(up_ev, _set_bits(marker, 1, 2, down), marker)
        up_down = up_ev & down
        fwd_oneshot = tl.where(up_down, True, fwd_oneshot)
        if not GRIP_MODE:
            ib = up_down & (b50 > 0.0)
            b50 = tl.where(ib, 0.0, b50)
            b44 = tl.where(ib, drift_boost_tick, b44)
            ps = tl.where(ib, 2.0, ps)
            state_rem = tl.where(ib, 0.0, state_rem)
        up_rel = up_ev & (~down) & ((ps < 13.0) | (ps > 16.0))
        ps = tl.where(up_rel, 0.0, ps)
        state_rem = tl.where(up_rel, 0.0, state_rem)
        if JS_PARITY:
            rb = up_ev & (tl.abs(event_ms - start_at) <= 100.0) & (ps == 0.0)
            ps = tl.where(rb, 1.0, ps)
            state_rem = tl.where(rb, start_booster_time, state_rem)
        rev_ev = em & (action == 3)
        rev_src = tl.where(rev_ev, down.to(tl.int32), rev_src)
        marker = tl.where(rev_ev, _set_bits(marker, 4, 8, down), marker)
        left_ev = em & (action == 0)
        right_ev = em & (action == 1)
        drift_ev = em & (action == 4)
        drift_released = tl.where(drift_ev, (~down).to(tl.int32), drift_released)
        left_held = tl.where(left_ev, down, left_held)
        right_held = tl.where(right_ev, down, right_held)
        raw_st = tl.where(left_ev, tl.where(down, 1, tl.where(right_held, -1, 0)), raw_st)
        raw_st = tl.where(right_ev, tl.where(down, -1, tl.where(left_held, 1, 0)), raw_st)
        m_pos = _set_bits(_set_bits(marker, 16, 32, True), 64, 128, False)
        m_neg = _set_bits(_set_bits(marker, 64, 128, True), 16, 32, False)
        m_zero = _set_bits(_set_bits(marker, 16, 32, False), 64, 128, False)
        marker = tl.where(left_ev | right_ev, tl.where(raw_st > 0, m_pos, tl.where(raw_st < 0, m_neg, m_zero)), marker)
        raw_drift = tl.where(drift_ev, down, raw_drift)
        press_cnt = tl.where(drift_ev & down, (press_cnt + 1) & 0xFFFF, press_cnt)
        started_hold = tl.where(drift_ev & (~down), False, started_hold)
        chord_ev = left_ev | right_ev | drift_ev
        ds = chord_ev & down & raw_drift & (raw_st != 0) & (~started_hold)
        started_hold = tl.where(ds, True, started_hold)
        der_drift = tl.where(ds, True, tl.where(chord_ev & (~down), raw_drift, der_drift))
        if not GRIP_MODE:
            can_ds = ds & (drift_decay <= 0.0)
            act_drift = tl.where(can_ds, True, act_drift)
            trig_phase = tl.where(can_ds, True, trig_phase)
            tail_latch = tl.where(can_ds, local_fwd > 0.0, tail_latch)
            del_drift = tl.where(can_ds & (~contact_wk), True, del_drift)
            drift_dir = tl.where(ds, tl.where(raw_st > 0, 1, -1), drift_dir)
            stop = chord_ev & (~down)
            dirt_tr = stop & (surf_code == 3) & act_drift & (road_trans <= 0.0)
            sf = div(body_spd, 120.0)
            road_trans = tl.where(dirt_tr, mul(10.0, mul(sf, sf)), road_trans)
            act_drift = tl.where(stop, False, act_drift)
            del_drift = tl.where(stop, False, del_drift)
        ev_bs = em & (action == 5)
        w_bs = down
        pulse_bs = tl.zeros((BLOCK,), tl.int1)
        held_bs = tl.zeros((BLOCK,), tl.int1)
        cand_bs = (ev_bs & w_bs) | pulse_bs | held_bs
        if (not ITEM_MODE) and (tl.max(cand_bs.to(tl.int32), axis=0) > 0):
            fwd_for_boost = fwd_src if JS_PARITY else snap_fwd_pre
            s0 = tl.load(speed_slots_ptr + e * SLOTS + 0, mask=cand_bs, other=-1)
            d0 = tl.load(slot_dis_ptr + e * SLOTS + 0, mask=cand_bs, other=1) != 0
            is_team = (s0 == TEAM_BOOSTER_SLOT) & TEAM_BOOSTER
            slot_ready_bs = (
                ((ps == 0.0) | (ps == 18.0))
                & (fwd_for_boost > 0)
                & (~d0)
                & ((s0 == BOOSTER_SLOT) | is_team)
            )
            dual_arm_bs = (
                ((ps == 3.0) | (ps == 4.0)) & (dual_state == 8.0)
                if (DUAL_ENABLED and (not DUAL_AUTO))
                else tl.zeros((BLOCK,), tl.int1)
            )
            fire_bs = (ev_bs & w_bs) | pulse_bs | (held_bs & (slot_ready_bs | dual_arm_bs))
            can_start = fire_bs & slot_ready_bs
            if tl.max(can_start.to(tl.int32), axis=0) > 0:
                # Shift speed_slots & slot_dis left by 1
                if SLOTS > 1:
                    for si in tl.static_range(SLOTS - 1):
                        nxt_s = tl.load(speed_slots_ptr + e * SLOTS + si + 1, mask=can_start, other=-1)
                        nxt_d = tl.load(slot_dis_ptr + e * SLOTS + si + 1, mask=can_start, other=0)
                        tl.store(speed_slots_ptr + e * SLOTS + si, nxt_s, mask=can_start)
                        tl.store(slot_dis_ptr + e * SLOTS + si, nxt_d, mask=can_start)
                tl.store(speed_slots_ptr + e * SLOTS + (SLOTS - 1), -1, mask=can_start)
                tl.store(slot_dis_ptr + e * SLOTS + (SLOTS - 1), 0, mask=can_start)

                cnt_n = tl.zeros((BLOCK,), tl.int32)
                for si in tl.static_range(SLOTS):
                    sv = tl.load(speed_slots_ptr + e * SLOTS + si, mask=can_start, other=-1)
                    cnt_n += tl.where((sv == BOOSTER_SLOT) | (sv == TEAM_BOOSTER_SLOT), 1, 0)
                tl.store(nitro_ptr + e, cnt_n, mask=can_start)

                dur = tl.where(is_team, team_booster_time, normal_booster_time)
                tl.store(tacho_ptr + e, dur.to(tl.float64), mask=can_start)
                ps = tl.where(can_start, tl.where(is_team, 4.0, 3.0), ps)
                dual_spd_lock = tl.where(can_start, False, dual_spd_lock)
                state_rem = tl.where(can_start, dur, state_rem)

                unlk = can_start & (~race_locked)
                res_boost_cnt = tl.where(unlk, ((res_boost_cnt.to(tl.int64) + 1) & 0xFFFFFFFF).to(tl.float32), res_boost_cnt)
                chg_uses = tl.where(unlk, chg_uses + 1.0, chg_uses)
                chg_pend = tl.where(unlk & chg_en & (~chg_act), chg_pend + 1.0, chg_pend)
                cuc_i64 = tl.zeros((), tl.int64) + charger_use_count_u32
                if charger_use_count_u32 > 0:
                    safe_cuc = tl.maximum(1, cuc_i64)
                    q_uses = (chg_uses.to(tl.int64) // safe_cuc).to(tl.float32)
                    cur_upd_u32 = tl.load(now_i_ptr + e, mask=m, other=0) & 0xFFFFFFFF
                    act_chg = (
                        unlk & chg_en & (~chg_act)
                        & (chg_uses != 0.0)
                        & (q_uses > chg_acts)
                        & (~(chg_exp_f64 > cur_upd_u32.to(tl.float64)))
                        & (chg_pend.to(tl.int64) == cuc_i64)
                    )
                    chg_act = tl.where(act_chg, True, chg_act)
                    chg_acts = tl.where(act_chg, chg_acts + 1.0, chg_acts)
                    chg_pend = tl.where(act_chg, 0.0, chg_pend)
                    dur_chg = tl.maximum(1.0, mul(charger_use_time, chg_scale)).to(tl.int64)
                    new_exp = ((cur_upd_u32 + dur_chg) & 0xFFFFFFFF).to(tl.float64)
                    chg_exp_f64 = tl.where(act_chg, new_exp, chg_exp_f64)

            # arm_dual_booster
            if DUAL_ENABLED:
                arm_chk = fire_bs & ((ps == 3.0) | (ps == 4.0))
                if tl.max(arm_chk.to(tl.int32), axis=0) > 0:
                    lck = arm_chk & dual_spd_lock
                    dual_state = tl.where(lck, 4.0, dual_state)
                    dual_mode = tl.where(lck, 0.0, dual_mode)
                    dual_rem = tl.where(lck, 0.0, dual_rem)
                    live_d = arm_chk & (~dual_spd_lock)
                    dur_d = tl.where(ps == 4.0, team_booster_time, normal_booster_time)
                    el_d = dur_d - state_rem
                    tk_d = div(dur_d, 100.0)
                    mn_d = mul(tk_d, dual_tick_min).to(tl.int32).to(tl.float32)
                    mx_d = mul(tk_d, dual_tick_max).to(tl.int32).to(tl.float32)
                    cls_d = tl.where(
                        el_d > mx_d + 50.0, 3.0,
                        tl.where(
                            el_d < mn_d, 2.0,
                            tl.where(
                                dual_trans_low > speed_kmh, 4.0,
                                tl.where(dual_state == 6.0, 6.0, 7.0 if DUAL_AUTO else 8.0),
                            ),
                        ),
                    )
                    below_d = live_d & (cls_d < 6.0)
                    dual_state = tl.where(below_d, cls_d, dual_state)
                    dual_rem = tl.where(below_d, 0.0, dual_rem)
                    dual_mode = tl.where(below_d & (dual_mode == 1.0), 0.0, dual_mode)
                    good_d = live_d & (cls_d >= 6.0)
                    dual_mode = tl.where(good_d, 1.0, dual_mode)
                    dual_rem = tl.where(good_d, tl.maximum(0.0, mx_d - el_d), dual_rem)
                    dual_state = tl.where(good_d, 6.0, dual_state)
        fire_ex = em & (action == 8) & down & (~race_locked) & (inst_gauge_len > 0.0) & (inst_gauge >= inst_min_usable)
        inst_act = tl.where(fire_ex, True, inst_act)
        ei += 1

    for ki in tl.static_range(7):
        target = (tl.load(want_keys_ptr + e * 7 + ki, mask=m, other=0) != 0).to(tl.int32)
        tl.store(ordered_held_ptr + e * 7 + ki, target, mask=m)
    tl.store(ordered_rescues_ptr + e, rescues, mask=m)
    tl.store(ordered_valid_ptr + e, 1, mask=m)
    tl.store(acc_meta_ptr + e * 2, batch_down, mask=m)
    tl.store(acc_meta_ptr + e * 2 + 1, drift_released, mask=m)

    # Store updated PageInput state
    tl.store(acc_i32_ptr + e * 10 + 0, tl.where(left_held, 1, 0), mask=m)
    tl.store(acc_i32_ptr + e * 10 + 1, tl.where(right_held, 1, 0), mask=m)
    tl.store(acc_i32_ptr + e * 10 + 2, tl.where(raw_drift, 1, 0), mask=m)
    tl.store(acc_i32_ptr + e * 10 + 3, tl.where(der_drift, 1, 0), mask=m)
    tl.store(acc_i32_ptr + e * 10 + 4, tl.where(started_hold, 1, 0), mask=m)
    tl.store(acc_i32_ptr + e * 10 + 5, fwd_src, mask=m)
    tl.store(acc_i32_ptr + e * 10 + 6, rev_src, mask=m)
    tl.store(acc_i32_ptr + e * 10 + 7, raw_st, mask=m)
    tl.store(acc_i32_ptr + e * 10 + 8, marker, mask=m)
    tl.store(acc_i32_ptr + e * 10 + 9, press_cnt, mask=m)
    tl.store(drift_dir_ptr + e, drift_dir, mask=m)
    tl.store(charger_exp_ptr + e, chg_exp_f64, mask=m)

    # Write LiveDevice substep inputs
    tl.store(fwd_in_ptr + e, fwd_src.to(tl.float32), mask=m)
    tl.store(rev_in_ptr + e, rev_src.to(tl.float32), mask=m)
    tl.store(raw_steer_ptr + e, raw_st.to(tl.float32), mask=m)
    tl.store(inverted_ptr + e, 0.0, mask=m)

    # Frame header + frame_pre
    tl.store(now_i_ptr + e, now_u32, mask=m)
    tl.store(n_pack_ptr + 19 * stride_env + e, now_u32.to(tl.float32), mask=m)
    tl.store(n_pack_ptr + 20 * stride_env + e, rev_src.to(tl.float32), mask=m)

    live_accel = tl.load(n_pack_ptr + 40 * stride_env + e, mask=m, other=0.0)
    live_drag = tl.load(n_pack_ptr + 41 * stride_env + e, mask=m, other=0.0)
    tl.store(saved_accel_ptr + e, live_accel, mask=m)
    tl.store(saved_drag_ptr + e, live_drag, mask=m)

    grounded = tl.load(grounded_ptr + e, mask=m, other=0.0) > 0.0
    on_jump = grounded & (surf_code == 6)
    tl.store(n_pack_ptr + 40 * stride_env + e, tl.where(on_jump, 6000.0, live_accel), mask=m)
    tl.store(n_pack_ptr + 41 * stride_env + e, tl.where(on_jump, 0.5, live_drag), mask=m)

    # Clear frame motion flags
    tl.store(f_pack_ptr + 25 * stride_env + e, 0.0, mask=m)
    tl.store(n_pack_ptr + 59 * stride_env + e, 0.0, mask=m)
    tl.store(f_pack_ptr + 22 * stride_env + e, 0.0, mask=m)
    tl.store(n_pack_ptr + 58 * stride_env + e, 0.0, mask=m)

    # update_event_gravity
    g_div = tl.load(n_pack_ptr + 44 * stride_env + e, mask=m, other=1.0)
    g_anc = tl.load(n_pack_ptr + 45 * stride_env + e, mask=m, other=0.0)
    g_start = (g_div != 1.0) & (g_anc == 0.0)
    g_anc_u32 = _u32(g_anc)
    g_done = (~g_start) & (~(((now_u32 - g_anc_u32) & 0xFFFFFFFF) <= 1000)) & (g_div != 1.0) & grounded
    g_anc = tl.where(g_start, now_u32.to(tl.float32), tl.where(g_done, 0.0, g_anc))
    g_div = tl.where(g_done, 1.0, g_div)
    tl.store(n_pack_ptr + 44 * stride_env + e, g_div, mask=m)
    tl.store(n_pack_ptr + 45 * stride_env + e, g_anc, mask=m)

    # settle_instant_wall_charge
    if (inst_cooldown_u32 != 0) & (inst_gauge_len > 0.0):
        iw_anc = _u32(tl.load(n_pack_ptr + 9 * stride_env + e, mask=m, other=0.0))
        iw_cd = tl.load(n_pack_ptr + 10 * stride_env + e, mask=m, other=0.0)
        iw_pre = tl.load(n_pack_ptr + 8 * stride_env + e, mask=m, other=0.0)
        iw_idle = iw_anc == 0
        iw_pre = tl.where(iw_idle, speed_kmh, iw_pre)
        iw_hot = (~iw_idle) & (iw_cd == 0.0) & (~(now_u32 < ((iw_anc + 500) & 0xFFFFFFFF)))
        loss = sub(iw_pre, speed_kmh)
        weak = loss < inst_min_vel_loss
        new_iw_anc = tl.where(iw_hot, 0.0, iw_anc.to(tl.float32))
        new_iw_cd = tl.where(iw_hot & (~weak), now_u32.to(tl.float32), iw_cd)
        cw_base = tl.zeros((BLOCK,), tl.float32) + charge_wall
        cw_add = tl.zeros((BLOCK,), tl.float32) + charge_wall_added
        ig_len_v = tl.zeros((BLOCK,), tl.float32) + inst_gauge_len
        rate_w = tl.where(JS_PARITY & chg_en & chg_act, add(cw_base, cw_add), cw_base)
        chg_amt = mul(rate_w, ig_len_v)
        inst_gauge = tl.where(iw_hot & (~weak), tl.minimum(ig_len_v, add(inst_gauge, chg_amt)), inst_gauge)
        tl.store(n_pack_ptr + 8 * stride_env + e, iw_pre, mask=m)
        tl.store(n_pack_ptr + 9 * stride_env + e, new_iw_anc, mask=m)
        tl.store(n_pack_ptr + 10 * stride_env + e, new_iw_cd, mask=m)

    # advance_obstacle_suppression
    obs_rem = tl.load(n_pack_ptr + 74 * stride_env + e, mask=m, other=0.0)
    obs_act = obs_rem > 0.0
    if tl.max((m & obs_act).to(tl.int32), axis=0) > 0:
        obs_new = tl.maximum(0.0, obs_rem - tick_ms_f32)
        tl.store(n_pack_ptr + 74 * stride_env + e, obs_new, mask=m & obs_act)
        obs_done = m & obs_act & (obs_new == 0.0)
        tl.store(f_pack_ptr + 29 * stride_env + e, 0.0, mask=obs_done & (~race_locked))
        tl.store(n_pack_ptr + 75 * stride_env + e, 0.0, mask=obs_done)
        tl.store(f_pack_ptr + 28 * stride_env + e, 0.0, mask=obs_done)
        tl.store(f_pack_ptr + 31 * stride_env + e, 1.0, mask=obs_done)

    # Store mutated runtime numbers & flags
    tl.store(n_pack_ptr + 7 * stride_env + e, inst_gauge, mask=m)
    tl.store(n_pack_ptr + 18 * stride_env + e, res_boost_cnt, mask=m)
    tl.store(n_pack_ptr + 29 * stride_env + e, road_trans, mask=m)
    tl.store(n_pack_ptr + 33 * stride_env + e, b44, mask=m)
    tl.store(n_pack_ptr + 34 * stride_env + e, b50, mask=m)
    tl.store(n_pack_ptr + 35 * stride_env + e, ps, mask=m)
    tl.store(n_pack_ptr + 36 * stride_env + e, state_rem, mask=m)
    tl.store(n_pack_ptr + 37 * stride_env + e, dual_mode, mask=m)
    tl.store(n_pack_ptr + 38 * stride_env + e, dual_state, mask=m)
    tl.store(n_pack_ptr + 46 * stride_env + e, chg_uses, mask=m)
    tl.store(n_pack_ptr + 47 * stride_env + e, chg_acts, mask=m)
    tl.store(n_pack_ptr + 48 * stride_env + e, chg_pend, mask=m)
    tl.store(n_pack_ptr + 49 * stride_env + e, chg_exp_f64.to(tl.float32), mask=m)
    tl.store(n_pack_ptr + 84 * stride_env + e, dual_rem, mask=m)

    tl.store(f_pack_ptr + 0 * stride_env + e, tl.where(act_drift, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 1 * stride_env + e, tl.where(trig_phase, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 3 * stride_env + e, tl.where(del_drift, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 6 * stride_env + e, tl.where(inst_act, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 9 * stride_env + e, tl.where(tail_latch, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 10 * stride_env + e, tl.where(fwd_oneshot, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 17 * stride_env + e, tl.where(chg_act, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 33 * stride_env + e, tl.where(dual_spd_lock, 1.0, 0.0), mask=m)


@triton.jit
def substep_drift_time_kernel(
    act_active_ptr, f_pack_ptr, n_pack_ptr, stride_env,
    drift_time_ptr, drift_dir_ptr,
    envs, BLOCK: tl.constexpr,
):
    """Per-2ms-substep driftTime & driftDirection update (captured inside 8-substep CUDA Graph)."""
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = (e < envs) & (tl.load(act_active_ptr + e, mask=e < envs, other=0) != 0)
    act_dr = tl.load(f_pack_ptr + 0 * stride_env + e, mask=m, other=0.0) != 0.0
    one_dr = tl.load(f_pack_ptr + 2 * stride_env + e, mask=m, other=0.0) != 0.0
    dr_dec = tl.load(n_pack_ptr + 30 * stride_env + e, mask=m, other=0.0)
    drifting = act_dr | (dr_dec > 0.0) | one_dr
    dt_cur = tl.load(drift_time_ptr + e, mask=m, other=0.0)
    dt_new = tl.where(drifting, add(dt_cur, PHYSICS_SUBSTEP), 0.0)
    tl.store(drift_time_ptr + e, dt_new, mask=m)
    tl.store(drift_dir_ptr + e, 0, mask=m & (~drifting))


@triton.jit
def frame_end_post_kernel(
    act_active_ptr, vel_ptr,
    n_pack_ptr, f_pack_ptr, stride_env,
    saved_accel_ptr, saved_drag_ptr,
    now_ms_ptr, charger_exp_ptr, team_win_end_ptr,
    speed_slots_ptr, slot_dis_ptr, nitro_ptr,
    team_q_ptr, team_q_len_ptr,
    anim_state_ptr, anim_entered_ptr, anim_override_ptr, anim_last_ps_ptr,
    anim_has_clip_ptr, anim_dur_ptr, anim_next_ptr, anim_max_state,
    dec_wall_ptr, dec_nitro_grants_ptr,
    # Constants
    drift_max_gauge, normal_booster_time, team_booster_time,
    dual_trans_low, dual_tick_min, dual_tick_max,
    wall_coll_cooldown_u32, wall_max_loss, wall_min_loss,
    auto_charge_low_vis, transform_time_vis,
    SLOTS: tl.constexpr, ITEM_MODE: tl.constexpr, TEAM_BOOSTER: tl.constexpr,
    TEAM_DIRECT: tl.constexpr, GRIP_MODE: tl.constexpr,
    DUAL_ENABLED: tl.constexpr, DUAL_AUTO: tl.constexpr, DUAL_AUTO_ARM: tl.constexpr,
    TRANSFORM_AUTO: tl.constexpr, JS_PARITY: tl.constexpr,
    envs, BLOCK: tl.constexpr,
):
    """Per-frame epilogue: frame_end + update_mode_inventory + post_frame."""
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = (e < envs) & (tl.load(act_active_ptr + e, mask=e < envs, other=0) != 0)
    if tl.max(m.to(tl.int32), axis=0) == 0:
        return

    now_ms = tl.load(now_ms_ptr + e, mask=m, other=0.0)
    now_u32 = now_ms.to(tl.int64) & 0xFFFFFFFF

    # Restore saved liveForwardAccel / liveDragFactor
    tl.store(n_pack_ptr + 40 * stride_env + e, tl.load(saved_accel_ptr + e, mask=m, other=0.0), mask=m)
    tl.store(n_pack_ptr + 41 * stride_env + e, tl.load(saved_drag_ptr + e, mask=m, other=0.0), mask=m)

    # expire_charger
    chg_exp = tl.load(charger_exp_ptr + e, mask=m, other=0.0)
    chg_act = tl.load(f_pack_ptr + 17 * stride_env + e, mask=m, other=0.0) != 0.0
    chg_en = tl.load(f_pack_ptr + 16 * stride_env + e, mask=m, other=0.0) != 0.0
    exp_m = m & (chg_exp != 0.0) & chg_act & chg_en & (~(now_ms <= chg_exp))
    if tl.max(exp_m.to(tl.int32), axis=0) > 0:
        tl.store(f_pack_ptr + 17 * stride_env + e, 0.0, mask=exp_m)
        tl.store(n_pack_ptr + 49 * stride_env + e, 0.0, mask=exp_m)
        tl.store(n_pack_ptr + 48 * stride_env + e, 0.0, mask=exp_m)
        tl.store(charger_exp_ptr + e, 0.0, mask=exp_m)

    # cache_display_speed
    vx = tl.load(vel_ptr + e * 3 + 0, mask=m, other=0.0)
    vy = tl.load(vel_ptr + e * 3 + 1, mask=m, other=0.0)
    vz = tl.load(vel_ptr + e * 3 + 2, mask=m, other=0.0)
    sq = add(add(mul(vx, vx), mul(vz, vz)), mul(vy, vy))
    spd = mul(sqrt(sq), 3.5999999046325684)
    tl.store(n_pack_ptr + 57 * stride_env + e, spd, mask=m)

    # update_dual_booster (capturing animationInput)
    ps = tl.load(n_pack_ptr + 35 * stride_env + e, mask=m, other=0.0)
    state_rem = tl.load(n_pack_ptr + 36 * stride_env + e, mask=m, other=0.0)
    dual_mode = tl.load(n_pack_ptr + 37 * stride_env + e, mask=m, other=0.0)
    dual_state = tl.load(n_pack_ptr + 38 * stride_env + e, mask=m, other=0.0)
    dual_rem = tl.load(n_pack_ptr + 84 * stride_env + e, mask=m, other=0.0)
    dual_team = tl.load(f_pack_ptr + 11 * stride_env + e, mask=m, other=0.0) != 0.0
    dual_lock = tl.load(f_pack_ptr + 33 * stride_env + e, mask=m, other=0.0) != 0.0

    ai_ps = ps
    ai_spd = spd
    ai_dual_mode = dual_mode

    if (not DUAL_ENABLED) or ITEM_MODE:
        dual_rem = tl.zeros((BLOCK,), tl.float32)
        ready = tl.zeros((BLOCK,), tl.int1)
        rem_raw = tl.zeros((BLOCK,), tl.float32)
    else:
        lck = dual_lock & ((ps == 3.0) | (ps == 4.0))
        live = (~lck) & ((ps == 3.0) | (ps == 4.0))
        dead = (~lck) & (~live) & (ps != 10.0)

        dual_state = tl.where(lck, 4.0, tl.where(dead, tl.where(ps == 0.0, 0.0, 1.0), dual_state))
        dual_mode = tl.where(lck, 0.0, tl.where(dead & (dual_mode == 1.0), 0.0, dual_mode))
        dual_rem = tl.where(lck | dead, 0.0, dual_rem)

        dur = tl.where(ps == 4.0, team_booster_time, normal_booster_time)
        elapsed = dur - state_rem
        tick = div(dur, 100.0)
        mn = mul(tick, dual_tick_min).to(tl.int32).to(tl.float32)
        mx = mul(tick, dual_tick_max).to(tl.int32).to(tl.float32)
        cls = tl.where(
            elapsed > mx + 50.0, 3.0,
            tl.where(
                elapsed < mn, 2.0,
                tl.where(
                    dual_trans_low > spd, 4.0,
                    tl.where(dual_state == 6.0, 6.0, 7.0 if DUAL_AUTO else 8.0),
                ),
            ),
        )
        dual_state = tl.where(live, cls, dual_state)
        below = live & (cls < 6.0)
        dual_rem = tl.where(below, 0.0, dual_rem)
        dual_mode = tl.where(below & (dual_mode == 1.0), 0.0, dual_mode)
        good = live & (cls >= 6.0)
        dual_mode = tl.where(good, 1.0, dual_mode)
        rem_raw = mx - elapsed
        dual_rem = tl.where(good, tl.maximum(0.0, rem_raw), dual_rem)
        ready = good

    m10 = ps == 10.0
    low10 = m10 & (dual_trans_low > spd)
    air10 = m10 & (~(dual_trans_low > spd))
    ps = tl.where(low10, tl.where(dual_team, 4.0, 3.0), ps)
    dual_state = tl.where(low10, 4.0, dual_state)
    dual_mode = tl.where(low10, 0.0, tl.where(air10, 3.0, dual_mode))
    dual_rem = tl.where(m10, 0.0, dual_rem)
    dual_lock = tl.where(low10, True, dual_lock)

    non10_ready = (~m10) & ready
    if DUAL_AUTO_ARM:
        dual_state = tl.where(non10_ready, 6.0, dual_state)
    fire_dual = non10_ready & (dual_state == 6.0) & (rem_raw <= 0.0)
    dual_team = tl.where(fire_dual, ps == 4.0, dual_team)
    ps = tl.where(fire_dual, 10.0, ps)
    dual_state = tl.where(fire_dual, 5.0, dual_state)
    dual_mode = tl.where(fire_dual, 3.0, dual_mode)
    dual_rem = tl.where(fire_dual, 0.0, dual_rem)

    tl.store(n_pack_ptr + 35 * stride_env + e, ps, mask=m)
    tl.store(n_pack_ptr + 37 * stride_env + e, dual_mode, mask=m)
    tl.store(n_pack_ptr + 38 * stride_env + e, dual_state, mask=m)
    tl.store(n_pack_ptr + 84 * stride_env + e, dual_rem, mask=m)
    tl.store(f_pack_ptr + 11 * stride_env + e, tl.where(dual_team, 1.0, 0.0), mask=m)
    tl.store(f_pack_ptr + 33 * stride_env + e, tl.where(dual_lock, 1.0, 0.0), mask=m)

    # update_team_gauge (supports team mode)
    if TEAM_BOOSTER and (not ITEM_MODE):
        if TEAM_DIRECT or GRIP_MODE:
            conv = tl.zeros((BLOCK,), tl.int1)
            for si in tl.static_range(SLOTS):
                sv = tl.load(speed_slots_ptr + e * SLOTS + si, mask=m, other=-1)
                hit6 = m & (sv == BOOSTER_SLOT)
                tl.store(speed_slots_ptr + e * SLOTS + si, TEAM_BOOSTER_SLOT, mask=hit6)
                conv = conv | hit6
        if not (TEAM_DIRECT and (not GRIP_MODE)):
            tg_val = tl.load(n_pack_ptr + 4 * stride_env + e, mask=m, other=0.0)
            tg_tick = tl.load(n_pack_ptr + 5 * stride_env + e, mask=m, other=-1.0).to(tl.float64)
            tg_chg = tl.load(n_pack_ptr + 6 * stride_env + e, mask=m, other=0.0)
            q_len = tl.load(team_q_len_ptr + e, mask=m, other=0)

            if not GRIP_MODE:
                push = m & (tg_chg > 0.0) & (q_len < 32)
                tgt_new = tl.minimum(1.0, add(div(tg_chg, 8000.0), tg_val))
                tl.store(team_q_ptr + e * 32 + q_len, tgt_new, mask=push)
                q_len = tl.where(push, q_len + 1, q_len)
                tg_chg = tl.where(m & (tg_chg > 0.0), 0.0, tg_chg)

            has_q = m & (q_len > 0)
            need_tick = has_q & (tg_tick < 0.0)
            tg_tick = tl.where(need_tick, now_ms, tg_tick)
            adv_q = has_q & (~need_tick)
            if tl.max(adv_q.to(tl.int32), axis=0) > 0:
                inc = mul(div((now_ms - tg_tick).to(tl.float32), 1000.0), 0.10000000149011612)
                tgt0 = tl.load(team_q_ptr + e * 32 + 0, mask=adv_q, other=0.0)
                nxt_v = add(tg_val, inc)
                keep = adv_q & (tgt0 >= nxt_v)
                pop = adv_q & (~(tgt0 >= nxt_v))
                tg_val = tl.where(keep, nxt_v, tl.where(pop, tgt0, tg_val))
                tg_tick = tl.where(pop, -1.0, tg_tick)
                if tl.max(pop.to(tl.int32), axis=0) > 0:
                    qi = 0
                    while qi < 31:
                        qv = tl.load(team_q_ptr + e * 32 + qi + 1, mask=pop, other=0.0)
                        tl.store(team_q_ptr + e * 32 + qi, qv, mask=pop)
                        qi += 1
                    q_len = tl.where(pop, q_len - 1, q_len)
                    full_t = pop & (tgt0 >= 1.0)
                    tl.store(f_pack_ptr + 5 * stride_env + e, 1.0, mask=full_t)
                    tl.store(n_pack_ptr + 83 * stride_env + e, now_u32.to(tl.float32), mask=full_t)
                    tg_val = tl.where(full_t, 0.0, tg_val)
                    conv_f = tl.zeros((BLOCK,), tl.int1)
                    for si in tl.static_range(SLOTS):
                        sv = tl.load(speed_slots_ptr + e * SLOTS + si, mask=full_t, other=-1)
                        hit6 = full_t & (sv == BOOSTER_SLOT)
                        tl.store(speed_slots_ptr + e * SLOTS + si, TEAM_BOOSTER_SLOT, mask=hit6)
                        tl.store(slot_dis_ptr + e * SLOTS + si, 1, mask=hit6)
                        conv_f = conv_f | hit6
                    tl.store(team_win_end_ptr + e, now_ms + 1000.0, mask=conv_f)
                    tl.store(n_pack_ptr + 51 * stride_env + e, (now_ms + 1000.0).to(tl.float32), mask=conv_f)

            tl.store(n_pack_ptr + 4 * stride_env + e, tg_val, mask=m)
            tl.store(n_pack_ptr + 5 * stride_env + e, tg_tick.to(tl.float32), mask=m)
            tl.store(n_pack_ptr + 6 * stride_env + e, tg_chg, mask=m)
            tl.store(team_q_len_ptr + e, q_len, mask=m)

    # update_team_slot_window
    tw_end = tl.load(team_win_end_ptr + e, mask=m, other=0.0)
    tw_exp = m & (tw_end != 0.0) & (~(now_ms < tw_end))
    if tl.max(tw_exp.to(tl.int32), axis=0) > 0:
        tl.store(team_win_end_ptr + e, 0.0, mask=tw_exp)
        tl.store(n_pack_ptr + 51 * stride_env + e, 0.0, mask=tw_exp)
        for si in tl.static_range(SLOTS):
            tl.store(slot_dis_ptr + e * SLOTS + si, 0, mask=tw_exp)

    # settle_wall_gauge
    if wall_coll_cooldown_u32 != 0:
        wc_anc = _u32(tl.load(n_pack_ptr + 15 * stride_env + e, mask=m, other=0.0))
        wc_pre = tl.load(n_pack_ptr + 14 * stride_env + e, mask=m, other=0.0)
        rr_anc = tl.load(n_pack_ptr + 13 * stride_env + e, mask=m, other=0.0)
        wc_idle = wc_anc == 0
        wc_pre = tl.where(wc_idle, spd, wc_pre)
        wc_hot = (~wc_idle) & (rr_anc == 0.0) & (~(now_u32 < ((wc_anc + 500) & 0xFFFFFFFF)))
        if tl.max((m & wc_hot).to(tl.int32), axis=0) > 0:
            loss_w = sub(wc_pre, spd)
            bad_w = (loss_w != loss_w) | (wall_min_loss != wall_min_loss)
            high_w = (~bad_w) & (loss_w >= wall_max_loss)
            low_w = (~bad_w) & (loss_w < wall_min_loss)
            mid_w = (~bad_w) & (~high_w) & (~low_w)
            frac_w = div(sub(loss_w, wall_min_loss), sub(wall_max_loss, wall_min_loss))
            new_rr_anc = tl.where(wc_hot & (~bad_w) & (~low_w), now_u32.to(tl.float32), rr_anc)
            rr_init = tl.load(n_pack_ptr + 11 * stride_env + e, mask=m, other=0.0)
            rr_rem = tl.load(n_pack_ptr + 12 * stride_env + e, mask=m, other=0.0)
            rr_init = tl.where(wc_hot & high_w, 1.0099999904632568, tl.where(wc_hot & mid_w, frac_w, rr_init))
            rr_rem = tl.where(wc_hot & high_w, 1.0099999904632568, tl.where(wc_hot & mid_w, frac_w, rr_rem))
            tl.store(n_pack_ptr + 15 * stride_env + e, tl.where(wc_hot, 0.0, wc_anc.to(tl.float32)), mask=m)
            tl.store(n_pack_ptr + 13 * stride_env + e, new_rr_anc, mask=m)
            tl.store(n_pack_ptr + 11 * stride_env + e, rr_init, mask=m)
            tl.store(n_pack_ptr + 12 * stride_env + e, rr_rem, mask=m)
        tl.store(n_pack_ptr + 14 * stride_env + e, wc_pre, mask=m)

    # update_mode_inventory (KartEnv.advance: v.updateModeInventory())
    if JS_PARITY and (not ITEM_MODE):
        gmax = tl.maximum(drift_max_gauge, 1.0)
        comm = tl.load(n_pack_ptr + 3 * stride_env + e, mask=m, other=0.0)
        full_g = m & (comm == gmax)
        if tl.max(full_g.to(tl.int32), axis=0) > 0:
            tl.store(n_pack_ptr + 11 * stride_env + e, 0.0, mask=full_g)
            tl.store(n_pack_ptr + 12 * stride_env + e, 0.0, mask=full_g)
            tl.store(n_pack_ptr + 3 * stride_env + e, sub(comm, gmax), mask=full_g)
            placed = tl.zeros((BLOCK,), tl.int1)
            cnt_n = tl.zeros((BLOCK,), tl.int32)
            for si in tl.static_range(SLOTS):
                sv = tl.load(speed_slots_ptr + e * SLOTS + si, mask=full_g, other=-1)
                put = full_g & (~placed) & (sv == -1)
                sv_new = tl.where(put, BOOSTER_SLOT, sv)
                tl.store(speed_slots_ptr + e * SLOTS + si, sv_new, mask=full_g)
                placed = placed | put
                cnt_n += tl.where((sv_new == BOOSTER_SLOT) | (sv_new == TEAM_BOOSTER_SLOT), 1, 0)
            tl.store(nitro_ptr + e, cnt_n, mask=full_g)
            granted = full_g & placed
            prev_grants = tl.load(dec_nitro_grants_ptr + e, mask=granted, other=0)
            tl.store(dec_nitro_grants_ptr + e, prev_grants + 1, mask=granted)

    # post_frame (KartAnimation state machine)
    a_state = tl.load(anim_state_ptr + e, mask=m, other=0)
    a_ent = tl.load(anim_entered_ptr + e, mask=m, other=0.0)
    a_ovr = tl.load(anim_override_ptr + e, mask=m, other=0.0)
    a_last_ps = tl.load(anim_last_ps_ptr + e, mask=m, other=0.0)

    charging = (ai_ps > 2.0) & (ai_ps < 12.0)
    if TRANSFORM_AUTO:
        charging = charging | (ai_spd.to(tl.float64) > auto_charge_low_vis)

    dual12 = (ai_dual_mode == 1.0) | (ai_dual_mode == 2.0)
    c4_ok = (4 <= anim_max_state) & (tl.load(anim_has_clip_ptr + 4) != 0)
    c6_ok = (6 <= anim_max_state) & (tl.load(anim_has_clip_ptr + 6) != 0)
    c1_ok = (1 <= anim_max_state) & (tl.load(anim_has_clip_ptr + 1) != 0)
    c3_ok = (3 <= anim_max_state) & (tl.load(anim_has_clip_ptr + 3) != 0)

    tr4 = m & c4_ok & dual12 & charging & (a_state == 2)
    a_state = tl.where(tr4, 4, a_state)
    a_ent = tl.where(tr4, now_ms, a_ent)
    a_ovr = tl.where(tr4, tl.where(transform_time_vis > 0.0, transform_time_vis, 0.0), a_ovr)

    tr6 = m & c6_ok & (~dual12) & (ai_ps != 10.0) & ((a_state == 4) | (a_state == 5))
    a_state = tl.where(tr6, 6, a_state)
    a_ent = tl.where(tr6, now_ms, a_ent)
    a_ovr = tl.where(tr6, 0.0, a_ovr)

    tr1 = m & c1_ok & charging & ((a_state == 0) | (a_state == 3))
    a_state = tl.where(tr1, 1, a_state)
    a_ent = tl.where(tr1, now_ms, a_ent)
    a_ovr = tl.where(tr1, tl.where(transform_time_vis > 0.0, transform_time_vis, 0.0), a_ovr)

    tr3 = m & c3_ok & (~charging) & ((a_state == 1) | (a_state == 2))
    a_state = tl.where(tr3, 3, a_state)
    a_ent = tl.where(tr3, now_ms, a_ent)
    a_ovr = tl.where(tr3, 0.0, a_ovr)

    a_ent = tl.where(m & (a_ent == 0.0), now_ms, a_ent)

    sel = tl.minimum(tl.maximum(a_state, 0), anim_max_state)
    has_c = tl.load(anim_has_clip_ptr + sel, mask=m, other=0) != 0
    nxt_s = tl.load(anim_next_ptr + sel, mask=m, other=-1)
    clip_dur = tl.load(anim_dur_ptr + sel, mask=m, other=0.0)
    eff_dur = tl.where(a_ovr > 0.0, a_ovr, clip_dur)
    adv_a = m & has_c & (nxt_s >= 0) & ((now_ms - a_ent) >= eff_dur)
    if tl.max(adv_a.to(tl.int32), axis=0) > 0:
        nxt_clamped = tl.minimum(tl.maximum(nxt_s, 0), anim_max_state)
        nxt_has = tl.load(anim_has_clip_ptr + nxt_clamped, mask=adv_a, other=0) != 0
        do_adv = adv_a & nxt_has
        a_state = tl.where(do_adv, nxt_s, a_state)
        a_ent = tl.where(do_adv, now_ms, a_ent)
        a_ovr = tl.where(do_adv, 0.0, a_ovr)

    ps_changed = m & (ps != a_last_ps)
    a_last_ps = tl.where(ps_changed, ps, a_last_ps)
    dual_use = ps_changed & (ps == 10.0) & (dual_mode == 3.0) & (a_state < 4) & c4_ok
    a_state = tl.where(dual_use, 4, a_state)
    a_ent = tl.where(dual_use, 0.0, a_ent)
    a_ovr = tl.where(dual_use, 1.0, a_ovr)

    tl.store(anim_state_ptr + e, a_state, mask=m)
    tl.store(anim_entered_ptr + e, a_ent, mask=m)
    tl.store(anim_override_ptr + e, a_ovr, mask=m)
    tl.store(anim_last_ps_ptr + e, a_last_ps, mask=m)
    tl.store(n_pack_ptr + 50 * stride_env + e, a_state.to(tl.float32), mask=m)

    # Accumulate wall hit
    hit_wall = tl.load(f_pack_ptr + 25 * stride_env + e, mask=m, other=0.0) != 0.0
    prev_w = tl.load(dec_wall_ptr + e, mask=m, other=0) != 0
    tl.store(dec_wall_ptr + e, tl.where(prev_w | hit_wall, 1, 0), mask=m)


# ============================================================================
# GPU Route Update, Glitched-Rewind Repair, Follow & Frame Termination/Rescue
# ============================================================================

@triton.jit
def _copy_template_to_env(
    e, mask,
    pos_ptr, vel_ptr, ang_ptr, right_ptr, fwd_ptr, up_ptr,
    hit_ptr, normals_ptr, comp_ptr, delta_ptr, avg_n_ptr, sv_ptr, aux_ptr,
    grounded_ptr, obstacle_ptr, surface_ptr, road_factor_ptr, rail_ptr, rail_id_ptr,
    gravity_ptr, special_n_ptr, staged_f_ptr, staged_t_ptr, extra_ptr,
    n_pack_ptr, f_pack_ptr, stride_env, now_i_ptr, moto_i_ptr,
    tpl_vec_ptr,  # 55 floats: pos(3),vel(3),ang(3),right(3),fwd(3),up(3),hit(4),normals(12),comp(4),delta(4),avg_n(3),sv(3),aux(3),grounded,obstacle,surface,road_factor,rail,gravity(3),special_n(3)... -> 63 floats
    tpl_num_ptr,  # 90 floats
    tpl_flg_ptr,  # 34 floats
):
    for c in tl.static_range(3):
        tl.store(pos_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 0 + c), mask=mask)
        tl.store(vel_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 3 + c), mask=mask)
        tl.store(ang_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 6 + c), mask=mask)
        tl.store(right_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 9 + c), mask=mask)
        tl.store(fwd_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 12 + c), mask=mask)
        tl.store(up_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 15 + c), mask=mask)
        tl.store(avg_n_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 42 + c), mask=mask)
        tl.store(sv_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 45 + c), mask=mask)
        tl.store(aux_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 48 + c), mask=mask)
        tl.store(gravity_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 56 + c), mask=mask)
        tl.store(special_n_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 59 + c), mask=mask)
        tl.store(staged_f_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 62 + c), mask=mask)
        tl.store(staged_t_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 65 + c), mask=mask)
        tl.store(extra_ptr + e * 3 + c, tl.load(tpl_vec_ptr + 68 + c), mask=mask)
    for w in tl.static_range(4):
        tl.store(hit_ptr + e * 4 + w, tl.load(tpl_vec_ptr + 18 + w), mask=mask)
        tl.store(comp_ptr + e * 4 + w, tl.load(tpl_vec_ptr + 34 + w), mask=mask)
        tl.store(delta_ptr + e * 4 + w, tl.load(tpl_vec_ptr + 38 + w), mask=mask)
    for wn in tl.static_range(12):
        tl.store(normals_ptr + e * 12 + wn, tl.load(tpl_vec_ptr + 22 + wn), mask=mask)

    tl.store(grounded_ptr + e, tl.load(tpl_vec_ptr + 51), mask=mask)
    tl.store(obstacle_ptr + e, tl.load(tpl_vec_ptr + 52), mask=mask)
    tl.store(surface_ptr + e, tl.load(tpl_vec_ptr + 53).to(tl.int32), mask=mask)
    tl.store(road_factor_ptr + e, tl.load(tpl_vec_ptr + 54), mask=mask)
    tl.store(rail_ptr + e, tl.load(tpl_vec_ptr + 55), mask=mask)
    tl.store(rail_id_ptr + e, 0, mask=mask)

    for ni in tl.static_range(90):
        nv = tl.load(tpl_num_ptr + ni)
        tl.store(n_pack_ptr + ni * stride_env + e, nv, mask=mask)
    for fi in tl.static_range(34):
        fv = tl.load(tpl_flg_ptr + fi)
        tl.store(f_pack_ptr + fi * stride_env + e, fv, mask=mask)
    n19 = tl.load(tpl_num_ptr + 19).to(tl.int64) & 0xFFFFFFFF
    n26 = tl.load(tpl_num_ptr + 26).to(tl.int64) & 0xFFFFFFFF
    tl.store(now_i_ptr + e, n19, mask=mask)
    tl.store(moto_i_ptr + e, n26, mask=mask)


@triton.jit
def route_and_check_kernel(
    act_active_ptr, ended_ptr, dec_rescued_ptr,
    pos_ptr, pos_lo_ptr, vel_ptr, vel_lo_ptr, ang_ptr, right_ptr, fwd_ptr, up_ptr,
    hit_ptr, normals_ptr, comp_ptr, delta_ptr, avg_n_ptr, sv_ptr, aux_ptr,
    grounded_ptr, obstacle_ptr, surface_ptr, road_factor_ptr, rail_ptr, rail_id_ptr,
    gravity_ptr, special_n_ptr, staged_f_ptr, staged_t_ptr, extra_ptr,
    n_pack_ptr, f_pack_ptr, stride_env, now_i_ptr, moto_i_ptr,
    fresh_vec_ptr, fresh_num_ptr, fresh_flg_ptr,
    held_keys_ptr, acc_i32_ptr, drift_time_ptr, drift_dir_ptr,
    speed_slots_ptr, slot_dis_ptr, nitro_ptr, team_q_len_ptr, team_win_end_ptr,
    anim_state_ptr, anim_entered_ptr, anim_override_ptr, anim_last_ps_ptr,
    last_pos_ptr, route_sec_ptr, route_lap_ptr, route_local_ptr, route_comp_ptr, route_dist_ptr,
    rl_sec_ptr, rl_base_ptr, shortcut_bonus_ptr, shortcut_awarded_ptr, shortcut_base_lap_ptr,
    shortcut_choices_ptr, shortcut_entries_ptr,
    now_ms_ptr, start_at_ptr, race_ms_ptr, charger_exp_ptr, rescues_ptr, rescue_grace_ptr, low_spd_at_ptr,
    # TrackMeta tensors
    n_sections, first_sec, lap_target, env_laps,
    sec_len_ptr, out_start_ptr, out_to_ptr, out_final_ptr, out_norm_ptr, out_tri_ptr,
    in_start_ptr, in_from_ptr, in_norm_ptr, in_tri_ptr,
    frame_start_ptr, frame_pos_ptr, frame_fwd_ptr, frame_up_ptr, frame_prefix_ptr,
    next_sec_ptr, chord_ptr, progress_metres_ptr,
    HAS_BRANCH: tl.constexpr, branch_start_ptr, branch_exits_ptr,
    shortcut_pref_ptr, shortcut_reward, shortcut_penalty,
    SLOTS: tl.constexpr, JS_PARITY: tl.constexpr,
    envs, BLOCK: tl.constexpr,
):
    """Batched GPU update_route + repairBackwardRouteJump + follow() + check_frame."""
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = (e < envs) & (tl.load(act_active_ptr + e, mask=e < envs, other=0) != 0)
    if tl.max(m.to(tl.int32), axis=0) == 0:
        return

    prev_x = tl.load(last_pos_ptr + e * 3 + 0, mask=m, other=0.0)
    prev_y = tl.load(last_pos_ptr + e * 3 + 1, mask=m, other=0.0)
    prev_z = tl.load(last_pos_ptr + e * 3 + 2, mask=m, other=0.0)
    cur_x = tl.load(pos_ptr + e * 3 + 0, mask=m, other=0.0)
    cur_y = tl.load(pos_ptr + e * 3 + 1, mask=m, other=0.0)
    cur_z = tl.load(pos_ptr + e * 3 + 2, mask=m, other=0.0)

    before_sec = tl.load(route_sec_ptr + e, mask=m, other=0)
    before_lap = tl.load(route_lap_ptr + e, mask=m, other=1)
    before_local = tl.load(route_local_ptr + e, mask=m, other=0.0)
    before_comp = tl.load(route_comp_ptr + e, mask=m, other=0.0)
    before_dist = tl.load(route_dist_ptr + e, mask=m, other=0.0)

    sec_idx = before_sec
    lap = before_lap
    comp = before_comp
    moved_fwd = tl.zeros((BLOCK,), tl.int1)
    max_trans = n_sections * 2

    # 1. Forward gate transitions
    loop_f = m
    trans = 0
    while (trans <= max_trans) & (tl.max(loop_f.to(tl.int32), axis=0) > 0):
        es = tl.load(out_start_ptr + sec_idx, mask=loop_f, other=0)
        ee = tl.load(out_start_ptr + sec_idx + 1, mask=loop_f, other=0)
        ne = tl.where(loop_f, ee - es, 0)
        max_ne = tl.max(ne, axis=0)
        crossed = tl.zeros((BLOCK,), tl.int1)
        self_loop = tl.zeros((BLOCK,), tl.int1)

        ei = 0
        while ei < max_ne:
            chk = loop_f & (~crossed) & (ei < ne)
            edge_id = es + ei
            cr = _gate_crossing(out_tri_ptr, out_norm_ptr, edge_id, prev_x, prev_y, prev_z, cur_x, cur_y, cur_z, chk) > 0
            to_sec = tl.load(out_to_ptr + edge_id, mask=chk, other=0)

            need_fol = chk & (~cr)
            if tl.max(need_fol.to(tl.int32), axis=0) > 0:
                fs = tl.load(out_start_ptr + to_sec, mask=need_fol, other=0)
                fe = tl.load(out_start_ptr + to_sec + 1, mask=need_fol, other=0)
                nf = tl.where(need_fol, fe - fs, 0)
                max_nf = tl.max(nf, axis=0)
                fi = 0
                while fi < max_nf:
                    fchk = need_fol & (~cr) & (fi < nf)
                    fid = fs + fi
                    fto = tl.load(out_to_ptr + fid, mask=fchk, other=0)
                    fchk = fchk & (fto != sec_idx)
                    fcr = _gate_crossing(out_tri_ptr, out_norm_ptr, fid, prev_x, prev_y, prev_z, cur_x, cur_y, cur_z, fchk) > 0
                    cr = cr | fcr
                    fi += 1

            take = chk & cr
            if tl.max(take.to(tl.int32), axis=0) > 0:
                slen = tl.load(sec_len_ptr + sec_idx, mask=take, other=0.0)
                comp = tl.where(take, add(comp, slen), comp)
                is_fin = tl.load(out_final_ptr + edge_id, mask=take, other=0) != 0
                inc_lap = (to_sec == first_sec) | (is_fin & (lap_target >= 0) & (before_lap == lap_target))
                lap = tl.where(take & inc_lap, lap + 1, lap)
                self_loop = self_loop | (take & (to_sec == sec_idx))
                sec_idx = tl.where(take, to_sec, sec_idx)
                moved_fwd = moved_fwd | take
                crossed = crossed | take
            ei += 1

        loop_f = loop_f & crossed & (~self_loop)
        trans += 1

    # 2. Reverse gate transitions (when not moved_forward)
    loop_r = m & (~moved_fwd)
    trans = 0
    while (trans <= max_trans) & (tl.max(loop_r.to(tl.int32), axis=0) > 0):
        es = tl.load(in_start_ptr + sec_idx, mask=loop_r, other=0)
        ee = tl.load(in_start_ptr + sec_idx + 1, mask=loop_r, other=0)
        ne = tl.where(loop_r, ee - es, 0)
        max_ne = tl.max(ne, axis=0)
        crossed = tl.zeros((BLOCK,), tl.int1)
        self_loop = tl.zeros((BLOCK,), tl.int1)

        ei = 0
        while ei < max_ne:
            chk = loop_r & (~crossed) & (ei < ne)
            edge_id = es + ei
            cr = _gate_crossing(in_tri_ptr, in_norm_ptr, edge_id, prev_x, prev_y, prev_z, cur_x, cur_y, cur_z, chk) < 0
            take = chk & cr
            if tl.max(take.to(tl.int32), axis=0) > 0:
                from_sec = tl.load(in_from_ptr + edge_id, mask=take, other=0)
                tlen = tl.load(sec_len_ptr + from_sec, mask=take, other=0.0)
                comp = tl.where(take, sub(comp, tlen), comp)
                dec_lap = sec_idx == first_sec
                lap = tl.where(take & dec_lap, tl.where(lap > 0, lap - 1, 0), lap)
                self_loop = self_loop | (take & (sec_idx == from_sec))
                sec_idx = tl.where(take, from_sec, sec_idx)
                crossed = crossed | take
            ei += 1

        loop_r = loop_r & crossed & (~self_loop)
        trans += 1

    # 3. Project onto active section polyline
    local = _project_sec_dist(
        cur_x, cur_y, cur_z, sec_idx, m,
        sec_len_ptr, frame_start_ptr, frame_pos_ptr, frame_fwd_ptr, frame_prefix_ptr,
        BLOCK=BLOCK,
    )
    dist = add(comp, local)

    # Update last_pos before rescue check (matching NormalRaceCoordinator commit)
    tl.store(last_pos_ptr + e * 3 + 0, cur_x, mask=m)
    tl.store(last_pos_ptr + e * 3 + 1, cur_y, mask=m)
    tl.store(last_pos_ptr + e * 3 + 2, cur_z, mask=m)

    # 4. Termination & Rescue checks (KartEnv.advance + RlEnv.check_frame)
    now_ms = tl.load(now_ms_ptr + e, mask=m, other=0.0)
    start_at = tl.load(start_at_ptr + e, mask=m, other=0.0)
    ended = tl.zeros((BLOCK,), tl.int32)  # 0=run, 1=finished, 2=fell, 3=stuck
    rescued_now = tl.zeros((BLOCK,), tl.int1)

    fin_now = m & (lap > env_laps)
    ended = tl.where(fin_now, 1, ended)
    tl.store(race_ms_ptr + e, (now_ms - start_at).to(tl.float32), mask=fin_now)

    still = m & (ended == 0)
    if not JS_PARITY:
        # Legacy rl_ref check order: automaticResetRequest before y < -5
        auto_req = still & (tl.load(f_pack_ptr + 30 * stride_env + e, mask=still, other=0.0) != 0.0)
        tl.store(f_pack_ptr + 30 * stride_env + e, 0.0, mask=auto_req)
        ended = tl.where(auto_req, 3, ended)
        still = still & (~auto_req)

    # Rescue conditions: y < -5, railResetRequest, or 2000ms low-speed throttle
    fall_y = still & (cur_y < -5.0)
    rail_req = tl.zeros((BLOCK,), tl.int1)
    if JS_PARITY:
        rail_req = still & (~fall_y) & (tl.load(f_pack_ptr + 27 * stride_env + e, mask=still, other=0.0) != 0.0)
        tl.store(f_pack_ptr + 27 * stride_env + e, 0.0, mask=rail_req)

    do_rescue = fall_y | rail_req

    still_after_r1 = still & (~do_rescue)
    non_fin = still_after_r1 & (~((cur_x == cur_x) & (cur_y == cur_y) & (cur_z == cur_z)
                                  & (tl.abs(cur_x) < 1e30) & (tl.abs(cur_y) < 1e30) & (tl.abs(cur_z) < 1e30)))
    ended = tl.where(non_fin, 2, ended)
    still_after_nf = still_after_r1 & (~non_fin)

    if JS_PARITY:
        auto_req = still_after_nf & (tl.load(f_pack_ptr + 30 * stride_env + e, mask=still_after_nf, other=0.0) != 0.0)
        tl.store(f_pack_ptr + 30 * stride_env + e, 0.0, mask=auto_req)
        ended = tl.where(auto_req, 3, ended)
        still_ls = still_after_nf & (~auto_req)

        # Low-speed throttle reset (> 2000ms with up/down held and |v|^2 <= 1)
        h_up = tl.load(held_keys_ptr + e * 7 + 0, mask=still_ls, other=0) != 0
        h_dn = tl.load(held_keys_ptr + e * 7 + 1, mask=still_ls, other=0) != 0
        vx = tl.load(vel_ptr + e * 3 + 0, mask=still_ls, other=0.0).to(tl.float64)
        vy = tl.load(vel_ptr + e * 3 + 1, mask=still_ls, other=0.0).to(tl.float64)
        vz = tl.load(vel_ptr + e * 3 + 2, mask=still_ls, other=0.0).to(tl.float64)
        low_thr = still_ls & (h_up | h_dn) & (vx * vx + vy * vy + vz * vz <= 1.0)
        ls_at = tl.load(low_spd_at_ptr + e, mask=still_ls, other=0.0)
        ls_at = tl.where(still_ls & (~low_thr), 0.0, ls_at)
        ls_start = low_thr & (ls_at == 0.0)
        ls_at = tl.where(ls_start, now_ms, ls_at)
        ls_fire = low_thr & (~ls_start) & ((now_ms - ls_at) > 2000.0)
        ls_at = tl.where(ls_fire, 0.0, ls_at)
        tl.store(low_spd_at_ptr + e, ls_at, mask=still_ls)
        do_rescue = do_rescue | ls_fire

    if tl.max(do_rescue.to(tl.int32), axis=0) > 0:
        f0_r = tl.load(frame_start_ptr + sec_idx, mask=do_rescue, other=0)
        f1_r = tl.load(frame_start_ptr + sec_idx + 1, mask=do_rescue, other=0)
        has_f = do_rescue & (f1_r > f0_r)
        no_f = do_rescue & (~(f1_r > f0_r))
        ended = tl.where(no_f, 2, ended)
        if tl.max(has_f.to(tl.int32), axis=0) > 0:
            rescued_now = has_f
            rpx = tl.load(frame_pos_ptr + f0_r * 3 + 0, mask=has_f, other=0.0)
            rpy = tl.load(frame_pos_ptr + f0_r * 3 + 1, mask=has_f, other=0.0)
            rpz = tl.load(frame_pos_ptr + f0_r * 3 + 2, mask=has_f, other=0.0)
            rfx = tl.load(frame_fwd_ptr + f0_r * 3 + 0, mask=has_f, other=0.0)
            rfy = tl.load(frame_fwd_ptr + f0_r * 3 + 1, mask=has_f, other=0.0)
            rfz = tl.load(frame_fwd_ptr + f0_r * 3 + 2, mask=has_f, other=1.0)

            if JS_PARITY:
                # resetFromCurrentSection resets full vehicle runtime/wheels/acc/held/anim
                _copy_template_to_env(
                    e, has_f,
                    pos_ptr, vel_ptr, ang_ptr, right_ptr, fwd_ptr, up_ptr,
                    hit_ptr, normals_ptr, comp_ptr, delta_ptr, avg_n_ptr, sv_ptr, aux_ptr,
                    grounded_ptr, obstacle_ptr, surface_ptr, road_factor_ptr, rail_ptr, rail_id_ptr,
                    gravity_ptr, special_n_ptr, staged_f_ptr, staged_t_ptr, extra_ptr,
                    n_pack_ptr, f_pack_ptr, stride_env, now_i_ptr, moto_i_ptr,
                    fresh_vec_ptr, fresh_num_ptr, fresh_flg_ptr,
                )
                brx, bry, brz, bfx, bfy, bfz, bux, buy, buz = _reset_basis_from_forward(rfx, rfy, rfz)
                tl.store(pos_ptr + e * 3 + 0, rpx, mask=has_f)
                tl.store(pos_ptr + e * 3 + 1, rpy, mask=has_f)
                tl.store(pos_ptr + e * 3 + 2, rpz, mask=has_f)
                for lc in tl.static_range(3):
                    tl.store(pos_lo_ptr + e * 3 + lc, 0.0, mask=has_f)
                    tl.store(vel_lo_ptr + e * 3 + lc, 0.0, mask=has_f)
                tl.store(right_ptr + e * 3 + 0, brx, mask=has_f)
                tl.store(right_ptr + e * 3 + 1, bry, mask=has_f)
                tl.store(right_ptr + e * 3 + 2, brz, mask=has_f)
                tl.store(fwd_ptr + e * 3 + 0, bfx, mask=has_f)
                tl.store(fwd_ptr + e * 3 + 1, bfy, mask=has_f)
                tl.store(fwd_ptr + e * 3 + 2, bfz, mask=has_f)
                tl.store(up_ptr + e * 3 + 0, bux, mask=has_f)
                tl.store(up_ptr + e * 3 + 1, buy, mask=has_f)
                tl.store(up_ptr + e * 3 + 2, buz, mask=has_f)
                now_u32 = now_ms.to(tl.int64) & 0xFFFFFFFF
                tl.store(now_i_ptr + e, now_u32, mask=has_f)
                # JS synchronizeClock(now) syncs vehicle clock (now_i) only; runtime.numbers[19] stays fresh_num[19] (0.0)
                tl.store(f_pack_ptr + 12 * stride_env + e, 0.0, mask=has_f)
                for ki in tl.static_range(7):
                    tl.store(held_keys_ptr + e * 7 + ki, 0, mask=has_f)
                for ai in tl.static_range(10):
                    tl.store(acc_i32_ptr + e * 10 + ai, 0, mask=has_f)
                for si in tl.static_range(SLOTS):
                    tl.store(speed_slots_ptr + e * SLOTS + si, -1, mask=has_f)
                    tl.store(slot_dis_ptr + e * SLOTS + si, 0, mask=has_f)
                tl.store(nitro_ptr + e, 0, mask=has_f)
                tl.store(team_q_len_ptr + e, 0, mask=has_f)
                tl.store(team_win_end_ptr + e, 0.0, mask=has_f)
                tl.store(charger_exp_ptr + e, 0.0, mask=has_f)
                tl.store(drift_time_ptr + e, 0.0, mask=has_f)
                tl.store(drift_dir_ptr + e, 0, mask=has_f)
                tl.store(anim_state_ptr + e, 0, mask=has_f)
                tl.store(anim_entered_ptr + e, 0.0, mask=has_f)
                tl.store(anim_override_ptr + e, 0.0, mask=has_f)
                tl.store(anim_last_ps_ptr + e, 0.0, mask=has_f)
                tl.store(low_spd_at_ptr + e, 0.0, mask=has_f)
                local = tl.where(has_f, 0.0, local)
                # Keep previous lap, completedDistance, distance (kartenv.ts:478-479)
            else:
                # Legacy rl_ref._rescue: pose-only reset + refresh_projection
                fh = libdevice.hypot(rfx.to(tl.float64), rfz.to(tl.float64))
                fh = tl.where(fh == 0.0, 1.0, fh)
                ufx = (rfx.to(tl.float64) / fh).to(tl.float32)
                ufz = (rfz.to(tl.float64) / fh).to(tl.float32)
                tl.store(pos_ptr + e * 3 + 0, rpx, mask=has_f)
                tl.store(pos_ptr + e * 3 + 1, rpy, mask=has_f)
                tl.store(pos_ptr + e * 3 + 2, rpz, mask=has_f)
                for lc in tl.static_range(3):
                    tl.store(pos_lo_ptr + e * 3 + lc, 0.0, mask=has_f)
                    tl.store(vel_lo_ptr + e * 3 + lc, 0.0, mask=has_f)
                tl.store(vel_ptr + e * 3 + 0, 0.0, mask=has_f)
                tl.store(vel_ptr + e * 3 + 1, 0.0, mask=has_f)
                tl.store(vel_ptr + e * 3 + 2, 0.0, mask=has_f)
                tl.store(ang_ptr + e * 3 + 0, 0.0, mask=has_f)
                tl.store(ang_ptr + e * 3 + 1, 0.0, mask=has_f)
                tl.store(ang_ptr + e * 3 + 2, 0.0, mask=has_f)
                tl.store(fwd_ptr + e * 3 + 0, ufx, mask=has_f)
                tl.store(fwd_ptr + e * 3 + 1, 0.0, mask=has_f)
                tl.store(fwd_ptr + e * 3 + 2, ufz, mask=has_f)
                tl.store(up_ptr + e * 3 + 0, 0.0, mask=has_f)
                tl.store(up_ptr + e * 3 + 1, 1.0, mask=has_f)
                tl.store(up_ptr + e * 3 + 2, 0.0, mask=has_f)
                tl.store(right_ptr + e * 3 + 0, ufz, mask=has_f)
                tl.store(right_ptr + e * 3 + 1, 0.0, mask=has_f)
                tl.store(right_ptr + e * 3 + 2, sub(0.0, ufx), mask=has_f)
                loc_r = _project_sec_dist(
                    rpx, rpy, rpz, sec_idx, has_f,
                    sec_len_ptr, frame_start_ptr, frame_pos_ptr, frame_fwd_ptr, frame_prefix_ptr,
                    BLOCK=BLOCK,
                )
                local = tl.where(has_f, loc_r, local)
                dist = tl.where(has_f, add(comp, loc_r), dist)

            tl.store(last_pos_ptr + e * 3 + 0, rpx, mask=has_f)
            tl.store(last_pos_ptr + e * 3 + 1, rpy, mask=has_f)
            tl.store(last_pos_ptr + e * 3 + 2, rpz, mask=has_f)
            resc_cnt = tl.load(rescues_ptr + e, mask=has_f, other=0) + 1
            tl.store(rescues_ptr + e, resc_cnt, mask=has_f)
            dec_r = tl.load(dec_rescued_ptr + e, mask=has_f, other=0) + 1
            tl.store(dec_rescued_ptr + e, dec_r, mask=has_f)
            if not JS_PARITY:
                tl.store(rescue_grace_ptr + e, 3, mask=has_f)
                ended = tl.where(has_f & (resc_cnt >= RESCUE_LIMIT), 2, ended)

    # 5. repairBackwardRouteJump (kartenv.ts:592-615)
    if JS_PARITY:
        chk_rep = (
            m & (ended == 0) & (~rescued_now)
            & (lap == before_lap)
            & ((before_dist.to(tl.float64) - dist.to(tl.float64)) > 20.0)
        )
        if tl.max(chk_rep.to(tl.int32), axis=0) > 0:
            f0_b = tl.load(frame_start_ptr + before_sec, mask=chk_rep, other=0)
            f1_b = tl.load(frame_start_ptr + before_sec + 1, mask=chk_rep, other=0)
            nf_b = tl.where(chk_rep, f1_b - f0_b, 0)
            max_nfb = tl.max(nf_b, axis=0)
            sampled = tl.zeros((BLOCK,), tl.int1)
            dir_x = tl.zeros((BLOCK,), tl.float32)
            dir_y = tl.zeros((BLOCK,), tl.float32)
            dir_z = tl.zeros((BLOCK,), tl.float32)

            bi = 0
            while bi + 1 < max_nfb:
                sc = chk_rep & (~sampled) & (bi + 1 < nf_b)
                p0_d = tl.load(frame_prefix_ptr + f0_b + bi, mask=sc, other=0.0)
                p1_d = tl.load(frame_prefix_ptr + f0_b + bi + 1, mask=sc, other=0.0)
                in_seg = sc & (before_local >= p0_d) & (before_local <= p1_d)
                if tl.max(in_seg.to(tl.int32), axis=0) > 0:
                    seg_len = sub(p1_d, p0_d)
                    fr = tl.where(seg_len > 0.0, div(sub(before_local, p0_d), seg_len), 0.0)
                    c_fx = tl.load(frame_fwd_ptr + (f0_b + bi) * 3 + 0, mask=in_seg, other=0.0)
                    c_fy = tl.load(frame_fwd_ptr + (f0_b + bi) * 3 + 1, mask=in_seg, other=0.0)
                    c_fz = tl.load(frame_fwd_ptr + (f0_b + bi) * 3 + 2, mask=in_seg, other=0.0)
                    n_fx = tl.load(frame_fwd_ptr + (f0_b + bi + 1) * 3 + 0, mask=in_seg, other=0.0)
                    n_fy = tl.load(frame_fwd_ptr + (f0_b + bi + 1) * 3 + 1, mask=in_seg, other=0.0)
                    n_fz = tl.load(frame_fwd_ptr + (f0_b + bi + 1) * 3 + 2, mask=in_seg, other=0.0)
                    dir_x = tl.where(in_seg, add(c_fx, mul(sub(n_fx, c_fx), fr)), dir_x)
                    dir_y = tl.where(in_seg, add(c_fy, mul(sub(n_fy, c_fy), fr)), dir_y)
                    dir_z = tl.where(in_seg, add(c_fz, mul(sub(n_fz, c_fz), fr)), dir_z)
                    sampled = sampled | in_seg
                bi += 1

            dx_m = cur_x.to(tl.float64) - prev_x.to(tl.float64)
            dy_m = cur_y.to(tl.float64) - prev_y.to(tl.float64)
            dz_m = cur_z.to(tl.float64) - prev_z.to(tl.float64)
            moved = libdevice.sqrt(dx_m * dx_m + dy_m * dy_m + dz_m * dz_m)
            along = dx_m * dir_x.to(tl.float64) + dy_m * dir_y.to(tl.float64) + dz_m * dir_z.to(tl.float64)
            lost = before_dist.to(tl.float64) - dist.to(tl.float64)
            glitch = chk_rep & sampled & (lost > 20.0) & (lost > moved + 5.0) & (along > 0.0)
            if tl.max(glitch.to(tl.int32), axis=0) > 0:
                bs_len = tl.load(sec_len_ptr + before_sec, mask=glitch, other=0.0).to(tl.float64)
                rep_loc = tl.minimum(bs_len, before_local.to(tl.float64) + along).to(tl.float32)
                rep_dist = (before_comp.to(tl.float64) + rep_loc.to(tl.float64)).to(tl.float32)
                sec_idx = tl.where(glitch, before_sec, sec_idx)
                lap = tl.where(glitch, before_lap, lap)
                comp = tl.where(glitch, before_comp, comp)
                local = tl.where(glitch, rep_loc, local)
                dist = tl.where(glitch, rep_dist, dist)

    # Store updated route state
    tl.store(route_sec_ptr + e, sec_idx, mask=m)
    tl.store(route_lap_ptr + e, lap, mask=m)
    tl.store(route_local_ptr + e, local, mask=m)
    tl.store(route_comp_ptr + e, comp, mask=m)
    tl.store(route_dist_ptr + e, dist, mask=m)

    # 6. follow() (kartrl.ts:372-400)
    rl_sec = tl.load(rl_sec_ptr + e, mask=m, other=0)
    sec_chg = m & (sec_idx != rl_sec)
    if tl.max(sec_chg.to(tl.int32), axis=0) > 0:
        rl_base = tl.load(rl_base_ptr + e, mask=sec_chg, other=0.0)
        if HAS_BRANCH:
            bs0 = tl.load(branch_start_ptr + rl_sec, mask=sec_chg, other=0)
            be0 = tl.load(branch_start_ptr + rl_sec + 1, mask=sec_chg, other=0)
            nb0 = tl.where(sec_chg, be0 - bs0, 0)
            m_nb0 = tl.max(nb0, axis=0)
            fwd_hit = tl.zeros((BLOCK,), tl.int1)
            bi = 0
            while bi < m_nb0:
                bchk = sec_chg & (bi < nb0)
                ex = tl.load(branch_exits_ptr + bs0 + bi, mask=bchk, other=-1)
                fwd_hit = fwd_hit | (bchk & (ex == sec_idx))
                bi += 1

            bs1 = tl.load(branch_start_ptr + sec_idx, mask=sec_chg & (~fwd_hit), other=0)
            be1 = tl.load(branch_start_ptr + sec_idx + 1, mask=sec_chg & (~fwd_hit), other=0)
            nb1 = tl.where(sec_chg & (~fwd_hit), be1 - bs1, 0)
            m_nb1 = tl.max(nb1, axis=0)
            bwd_hit = tl.zeros((BLOCK,), tl.int1)
            bi = 0
            while bi < m_nb1:
                bchk = sec_chg & (~fwd_hit) & (bi < nb1)
                ex = tl.load(branch_exits_ptr + bs1 + bi, mask=bchk, other=-1)
                bwd_hit = bwd_hit | (bchk & (ex == rl_sec))
                bi += 1

            m_from = tl.load(progress_metres_ptr + rl_sec, mask=sec_chg, other=0.0)
            m_to = tl.load(progress_metres_ptr + sec_idx, mask=sec_chg, other=0.0)
            rl_base = tl.where(fwd_hit, rl_base + m_from, tl.where(bwd_hit, rl_base - m_to, rl_base))
        else:
            nxt_from = tl.load(next_sec_ptr + rl_sec, mask=sec_chg, other=-1)
            nxt_to = tl.load(next_sec_ptr + sec_idx, mask=sec_chg, other=-1)
            c_from = tl.load(chord_ptr + rl_sec, mask=sec_chg, other=0.0)
            c_to = tl.load(chord_ptr + sec_idx, mask=sec_chg, other=0.0)
            rl_base = tl.where(
                nxt_from == sec_idx, rl_base + c_from,
                tl.where(nxt_to == rl_sec, rl_base - c_to, rl_base),
            )

        # Shortcut bonus/penalty (once per (lap, from_section) 64-bit mask relative to episode start lap) + telemetry counters
        pref = tl.load(shortcut_pref_ptr + rl_sec, mask=sec_chg, other=-1)
        has_fork = sec_chg & (pref >= 0)
        if tl.max(has_fork.to(tl.int32), axis=0) > 0:
            tl.atomic_add(shortcut_choices_ptr + rl_sec, 1, mask=has_fork)
            tl.atomic_add(shortcut_entries_ptr + rl_sec, 1, mask=has_fork & (pref == sec_idx))
        base_lap = tl.load(shortcut_base_lap_ptr + e, mask=has_fork, other=0)
        rel_lap = lap - base_lap + 2
        has_pref = has_fork & (rel_lap >= 0) & (rel_lap < 62)
        if tl.max(has_pref.to(tl.int32), axis=0) > 0:
            aw_idx = e * n_sections + rl_sec
            aw_mask = tl.load(shortcut_awarded_ptr + aw_idx, mask=has_pref, other=0)
            bit = (tl.zeros((BLOCK,), tl.int64) + 1) << rel_lap.to(tl.int64)
            unseen = has_pref & ((aw_mask & bit) == 0)
            if tl.max(unseen.to(tl.int32), axis=0) > 0:
                tl.store(shortcut_awarded_ptr + aw_idx, aw_mask | bit, mask=unseen)
                sc_b = tl.load(shortcut_bonus_ptr + e, mask=unseen, other=0.0)
                delta_sc = tl.where(pref == sec_idx, REWARD_PER_M * shortcut_reward, -REWARD_PER_M * shortcut_penalty)
                tl.store(shortcut_bonus_ptr + e, sc_b + delta_sc, mask=unseen)

        tl.store(rl_base_ptr + e, rl_base, mask=sec_chg)
        tl.store(rl_sec_ptr + e, sec_idx, mask=sec_chg)

    done_frame = m & (ended != 0)
    if tl.max(done_frame.to(tl.int32), axis=0) > 0:
        tl.store(ended_ptr + e, ended, mask=done_frame)
        tl.store(act_active_ptr + e, 0, mask=done_frame)


# ============================================================================
# GPU Observation Assembly + Finish Action (Rewards / Outcomes / Tail)
# ============================================================================

@triton.jit
def _v10_grade(xa, ya, za, xb, yb, zb, min_d):
    dxz = tl.maximum(min_d, libdevice.hypot(xb - xa, zb - za))
    return tl.minimum(1.0, tl.maximum(-1.0, (yb - ya) / dxz)) * 3.0


@triton.jit
def _v10_turn(nxa, nza, nxb, nzb):
    return libdevice.atan2(nxb * nza - nzb * nxa, nxb * nxa + nzb * nza + 1e-12) / 3.141592653589793


@triton.jit
def _v10_store_far_gate(obs_ptr, off, s_cur, px, py, pz, fx, fz, rx, rz, gate_out_c_ptr, gate_out_n_ptr, m):
    gcx = tl.load(gate_out_c_ptr + s_cur * 3 + 0, mask=m, other=0.0).to(tl.float64)
    gcy = tl.load(gate_out_c_ptr + s_cur * 3 + 1, mask=m, other=0.0).to(tl.float64)
    gcz = tl.load(gate_out_c_ptr + s_cur * 3 + 2, mask=m, other=0.0).to(tl.float64)
    gnx = tl.load(gate_out_n_ptr + s_cur * 3 + 0, mask=m, other=0.0).to(tl.float64)
    gnz = tl.load(gate_out_n_ptr + s_cur * 3 + 2, mask=m, other=0.0).to(tl.float64)
    dx = gcx - px
    dz = gcz - pz
    tl.store(obs_ptr + off + 0, tl.minimum(3.0, tl.maximum(-3.0, (dx * fx + dz * fz) / 350.0)).to(tl.float32), mask=m)
    tl.store(obs_ptr + off + 1, tl.minimum(3.0, tl.maximum(-3.0, (dx * rx + dz * rz) / 350.0)).to(tl.float32), mask=m)
    tl.store(obs_ptr + off + 2, tl.minimum(2.5, tl.maximum(-2.5, (gcy - py) / 60.0)).to(tl.float32), mask=m)
    tl.store(obs_ptr + off + 3, (gnx * fx + gnz * fz).to(tl.float32), mask=m)
    tl.store(obs_ptr + off + 4, (gnx * rx + gnz * rz).to(tl.float32), mask=m)
    return gcx, gcy, gcz, gnx, gnz


@triton.jit
def _write_car_and_gate_obs(
    e, m,
    pos_ptr, pos_lo_ptr, vel_ptr, ang_ptr, right_ptr, fwd_ptr,
    n_pack_ptr, f_pack_ptr, stride_env,
    ground_ptr, drift_time_ptr, drift_dir_ptr, nitro_ptr,
    wall_flag, official_b, now_ms, start_at, charger_exp,
    prev_ptr, rl_sec, route_sec, route_lap, route_local,
    # Tuning & TrackMeta
    drift_max_gauge, inst_gauge_len, charger_cap_u32, charger_dur,
    jump_hint_ptr, gate_out_c_ptr, gate_out_n_ptr, next_sec_ptr,
    HAS_FINISH: tl.constexpr, finish_first, finish_reg_ptr, finish_fin_ptr, env_laps,
    obs_ptr, obs_stride,
    speed_slots_ptr, slot_dis_ptr, inst_min_usable,
    SLOTS: tl.constexpr, ITEM_MODE: tl.constexpr, TEAM_BOOSTER: tl.constexpr,
    OBS_V2: tl.constexpr,
):
    px = tl.load(pos_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64)
    py = tl.load(pos_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64)
    pz = tl.load(pos_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64)
    vy = tl.load(vel_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64)
    yaw_rate = tl.load(ang_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64)

    fx0 = tl.load(fwd_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64)
    fy0 = tl.load(fwd_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64)
    fz0 = tl.load(fwd_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64)
    fh = libdevice.hypot(fx0, fz0)
    fh = tl.where(fh == 0.0, 1.0, fh)
    fx = fx0 / fh
    fz = fz0 / fh

    rx0 = tl.load(right_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64)
    ry0 = tl.load(right_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64)
    rz0 = tl.load(right_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64)
    rh = libdevice.hypot(rx0, rz0)
    rh = tl.where(rh == 0.0, 1.0, rh)
    rx = rx0 / rh
    rz = rz0 / rh

    ground = tl.load(ground_ptr + e, mask=m, other=0.0)
    fwd_spd = tl.load(n_pack_ptr + 52 * stride_env + e, mask=m, other=0.0).to(tl.float64)
    lat_spd = tl.load(n_pack_ptr + 53 * stride_env + e, mask=m, other=0.0).to(tl.float64)
    steer_ang = tl.load(n_pack_ptr + 24 * stride_env + e, mask=m, other=0.0).to(tl.float64)

    act_dr = tl.load(f_pack_ptr + 0 * stride_env + e, mask=m, other=0.0) != 0.0
    one_dr = tl.load(f_pack_ptr + 2 * stride_env + e, mask=m, other=0.0) != 0.0
    dr_dec = tl.load(n_pack_ptr + 30 * stride_env + e, mask=m, other=0.0)
    drifting = act_dr | (dr_dec > 0.0) | one_dr
    dr_dir = tl.load(drift_dir_ptr + e, mask=m, other=0).to(tl.float64)
    dr_time = tl.load(drift_time_ptr + e, mask=m, other=0.0).to(tl.float64)
    slip = libdevice.atan2(lat_spd, tl.abs(fwd_spd) + 1e-4)

    gcap = tl.maximum(drift_max_gauge, 1.0)
    comm = tl.load(n_pack_ptr + 3 * stride_env + e, mask=m, other=0.0)
    pend = tl.load(n_pack_ptr + 2 * stride_env + e, mask=m, other=0.0)
    boost_gauge = div(tl.minimum(gcap, add(comm, pend)), gcap).to(tl.float64)
    nitro = tl.load(nitro_ptr + e, mask=m, other=0).to(tl.float64)

    ps = tl.load(n_pack_ptr + 35 * stride_env + e, mask=m, other=0.0)
    ps_i = ps.to(tl.int32)
    state_rem = tl.load(n_pack_ptr + 36 * stride_env + e, mask=m, other=0.0).to(tl.float64)
    boost_time = tl.where((ps_i >= 1) & (ps_i <= 11), state_rem * 1e-3, 0.0)

    anim_slot = tl.load(n_pack_ptr + 50 * stride_env + e, mask=m, other=0.0).to(tl.int32)
    transformed = (anim_slot == 2) | (anim_slot == 4) | (anim_slot == 5) | (anim_slot == 6)
    inst_g = tl.load(n_pack_ptr + 7 * stride_env + e, mask=m, other=0.0).to(tl.float64)
    inst_act = tl.load(f_pack_ptr + 6 * stride_env + e, mask=m, other=0.0) != 0.0

    chg_en = (tl.load(f_pack_ptr + 16 * stride_env + e, mask=m, other=0.0) != 0.0) & (charger_cap_u32 > 0)
    chg_pend = _u32(tl.load(n_pack_ptr + 48 * stride_env + e, mask=m, other=0.0)).to(tl.float64)
    chg_act = chg_en & (tl.load(f_pack_ptr + 17 * stride_env + e, mask=m, other=0.0) != 0.0)
    now_u32_f = (now_ms.to(tl.int64) & 0xFFFFFFFF).to(tl.float64)
    chg_rem = tl.where(chg_act, tl.minimum(1.0, tl.maximum(0.0, (charger_exp - now_u32_f) / charger_dur)), 0.0)

    base = e * obs_stride
    tl.store(obs_ptr + base + 0, (fwd_spd / 60.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 1, (lat_spd / 20.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 2, (vy / 20.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 3, tl.minimum(2.0, tl.maximum(-2.0, yaw_rate / 3.0)).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 4, (fy0 * 2.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 5, (ry0 * 2.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 6, (steer_ang * 5.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 7, tl.where(drifting, 1.0, 0.0), mask=m)
    tl.store(obs_ptr + base + 8, dr_dir.to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 9, (tl.minimum(dr_time, 2.0) / 2.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 10, tl.minimum(1.5, tl.maximum(-1.5, slip)).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 11, tl.minimum(boost_gauge, 1.5).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 12, (nitro / 2.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 13, (tl.minimum(boost_time, 3.0) / 3.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 14, tl.where(ps_i == 1, 1.0, 0.0), mask=m)
    tl.store(obs_ptr + base + 15, tl.where(wall_flag, 1.0, 0.0), mask=m)
    tl.store(obs_ptr + base + 16, tl.where(ps_i == 2, 1.0, 0.0), mask=m)
    tl.store(obs_ptr + base + 17, tl.where((ps_i == 3) | (ps_i == 4), 1.0, 0.0), mask=m)
    tl.store(obs_ptr + base + 18, tl.where(ps_i == 10, 1.0, 0.0), mask=m)
    tl.store(obs_ptr + base + 19, tl.where(transformed, 1.0, 0.0), mask=m)
    ig_len_f64 = tl.zeros((), tl.float64) + inst_gauge_len
    obs20 = tl.where(ig_len_f64 > 0.0, (inst_g / tl.where(ig_len_f64 > 0.0, ig_len_f64, 1.0)).to(tl.float32), 0.0)
    chg_cap_f64 = tl.maximum(1, tl.zeros((), tl.int64) + charger_cap_u32).to(tl.float64)
    tl.store(obs_ptr + base + 20, obs20, mask=m)
    tl.store(obs_ptr + base + 21, tl.where(inst_act, 1.0, 0.0), mask=m)
    tl.store(obs_ptr + base + 22, tl.where(chg_en, 1.0, 0.0), mask=m)
    tl.store(obs_ptr + base + 23, tl.where(chg_en, tl.minimum(1.0, chg_pend / chg_cap_f64), 0.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 24, tl.where(chg_act, 1.0, 0.0), mask=m)
    tl.store(obs_ptr + base + 25, chg_rem.to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 26, tl.where(official_b & ((now_ms - start_at) < 100.0), 1.0, 0.0), mask=m)

    for pi in tl.static_range(5):
        tl.store(obs_ptr + base + 27 + pi, tl.load(prev_ptr + e * 5 + pi, mask=m, other=0.0), mask=m)

    airborne = tl.minimum(1.0, tl.maximum(0.0, (py - ground) / 5.0))
    jhint = tl.load(jump_hint_ptr + rl_sec, mask=m, other=0.0)
    tl.store(obs_ptr + base + 32, tl.maximum(airborne, jhint).to(tl.float32), mask=m)

    s_cur = rl_sec
    nx0 = tl.zeros_like(px)
    nz0 = tl.zeros_like(px) + 1.0
    x2 = px
    y2 = py
    z2 = pz
    nx3 = nx0
    nz3 = nz0
    for gi in tl.static_range(5):
        gcx = tl.load(gate_out_c_ptr + s_cur * 3 + 0, mask=m, other=0.0).to(tl.float64)
        gcy = tl.load(gate_out_c_ptr + s_cur * 3 + 1, mask=m, other=0.0).to(tl.float64)
        gcz = tl.load(gate_out_c_ptr + s_cur * 3 + 2, mask=m, other=0.0).to(tl.float64)
        gnx = tl.load(gate_out_n_ptr + s_cur * 3 + 0, mask=m, other=0.0).to(tl.float64)
        gnz = tl.load(gate_out_n_ptr + s_cur * 3 + 2, mask=m, other=0.0).to(tl.float64)
        if gi == 0:
            nx0 = gnx
            nz0 = gnz
        if gi == 2:
            x2 = gcx
            y2 = gcy
            z2 = gcz
        if gi == 3:
            nx3 = gnx
            nz3 = gnz
        dx = gcx - px
        dz = gcz - pz
        g_off = base + 33 + gi * 5
        tl.store(obs_ptr + g_off + 0, tl.minimum(4.0, tl.maximum(-4.0, (dx * fx + dz * fz) / 100.0)).to(tl.float32), mask=m)
        tl.store(obs_ptr + g_off + 1, tl.minimum(4.0, tl.maximum(-4.0, (dx * rx + dz * rz) / 100.0)).to(tl.float32), mask=m)
        tl.store(obs_ptr + g_off + 2, tl.minimum(2.0, tl.maximum(-2.0, (gcy - py) / 30.0)).to(tl.float32), mask=m)
        tl.store(obs_ptr + g_off + 3, (gnx * fx + gnz * fz).to(tl.float32), mask=m)
        tl.store(obs_ptr + g_off + 4, (gnx * rx + gnz * rz).to(tl.float32), mask=m)
        s_cur = tl.load(next_sec_ptr + s_cur, mask=m, other=0)

    if HAS_FINISH:
        over = route_lap > env_laps
        last_b = (~over) & (route_lap == env_laps)
        f_reg = tl.load(finish_reg_ptr + route_sec, mask=m, other=0.0).to(tl.float64)
        f_fin = tl.load(finish_fin_ptr + route_sec, mask=m, other=0.0).to(tl.float64)
        f_cur = tl.where(last_b, f_fin, f_reg) - route_local.to(tl.float64)
        reg_first = tl.load(finish_reg_ptr + finish_first).to(tl.float64)
        fin_first = tl.load(finish_fin_ptr + finish_first).to(tl.float64)
        mid_laps = tl.maximum(0, env_laps - route_lap - 1).to(tl.float64)
        rem_f = tl.where(last_b, f_cur, f_cur + mid_laps * reg_first + fin_first)
        fin_ok = (rem_f == rem_f) & (tl.abs(rem_f) < 1e20)
        fallback = tl.maximum(0.0, reg_first) * tl.maximum(1, env_laps - route_lap + 1).to(tl.float64)
        metres = tl.where(over, 0.0, tl.maximum(0.0, tl.where(fin_ok, rem_f, fallback)))
        tl.store(obs_ptr + base + 80, tl.where((~over) & last_b, 1.0, 0.0), mask=m)
        tl.store(obs_ptr + base + 81, (metres / 1000.0).to(tl.float32), mask=m)
        reg_cur = f_reg - route_local.to(tl.float64)
        gps_ok = (reg_first == reg_first) & (reg_first > 1.0) & (tl.abs(reg_first) < 1e20) & (reg_cur == reg_cur) & (tl.abs(reg_cur) < 1e20)
        safe_first = tl.where(gps_ok, reg_first, 1.0)
        lap_frac = tl.where(gps_ok, 1.0 - tl.minimum(safe_first, tl.maximum(0.0, reg_cur)) / safe_first, 0.0)
    else:
        tl.store(obs_ptr + base + 80, 0.0, mask=m)
        tl.store(obs_ptr + base + 81, 0.0, mask=m)
        lap_frac = tl.zeros_like(px)

    # V10 Near Gates 5..9 -> obs[82..106]
    x5 = x2
    y5 = y2
    z5 = z2
    nx6 = nx3
    nz6 = nz3
    x9 = x2
    y9 = y2
    z9 = z2
    nx9 = nx3
    nz9 = nz3
    for gi in tl.static_range(5):
        gcx = tl.load(gate_out_c_ptr + s_cur * 3 + 0, mask=m, other=0.0).to(tl.float64)
        gcy = tl.load(gate_out_c_ptr + s_cur * 3 + 1, mask=m, other=0.0).to(tl.float64)
        gcz = tl.load(gate_out_c_ptr + s_cur * 3 + 2, mask=m, other=0.0).to(tl.float64)
        gnx = tl.load(gate_out_n_ptr + s_cur * 3 + 0, mask=m, other=0.0).to(tl.float64)
        gnz = tl.load(gate_out_n_ptr + s_cur * 3 + 2, mask=m, other=0.0).to(tl.float64)
        if gi == 0:
            x5 = gcx
            y5 = gcy
            z5 = gcz
        if gi == 1:
            nx6 = gnx
            nz6 = gnz
        if gi == 4:
            x9 = gcx
            y9 = gcy
            z9 = gcz
            nx9 = gnx
            nz9 = gnz
        dx = gcx - px
        dz = gcz - pz
        g_off = base + 82 + gi * 5
        tl.store(obs_ptr + g_off + 0, tl.minimum(4.0, tl.maximum(-4.0, (dx * fx + dz * fz) / 100.0)).to(tl.float32), mask=m)
        tl.store(obs_ptr + g_off + 1, tl.minimum(4.0, tl.maximum(-4.0, (dx * rx + dz * rz) / 100.0)).to(tl.float32), mask=m)
        tl.store(obs_ptr + g_off + 2, tl.minimum(2.5, tl.maximum(-2.5, (gcy - py) / 40.0)).to(tl.float32), mask=m)
        tl.store(obs_ptr + g_off + 3, (gnx * fx + gnz * fz).to(tl.float32), mask=m)
        tl.store(obs_ptr + g_off + 4, (gnx * rx + gnz * rz).to(tl.float32), mask=m)
        s_cur = tl.load(next_sec_ptr + s_cur, mask=m, other=0)

    # V10 Far Multi-Scale Gates [+12, +15, +19, +24, +30, +38] -> obs[107..136]
    for _ in tl.static_range(2):
        s_cur = tl.load(next_sec_ptr + s_cur, mask=m, other=0)
    _v10_store_far_gate(obs_ptr, base + 107, s_cur, px, py, pz, fx, fz, rx, rz, gate_out_c_ptr, gate_out_n_ptr, m)
    for _ in tl.static_range(3):
        s_cur = tl.load(next_sec_ptr + s_cur, mask=m, other=0)
    _v10_store_far_gate(obs_ptr, base + 112, s_cur, px, py, pz, fx, fz, rx, rz, gate_out_c_ptr, gate_out_n_ptr, m)
    for _ in tl.static_range(4):
        s_cur = tl.load(next_sec_ptr + s_cur, mask=m, other=0)
    x19, y19, z19, nx19, nz19 = _v10_store_far_gate(obs_ptr, base + 117, s_cur, px, py, pz, fx, fz, rx, rz, gate_out_c_ptr, gate_out_n_ptr, m)
    for _ in tl.static_range(5):
        s_cur = tl.load(next_sec_ptr + s_cur, mask=m, other=0)
    _v10_store_far_gate(obs_ptr, base + 122, s_cur, px, py, pz, fx, fz, rx, rz, gate_out_c_ptr, gate_out_n_ptr, m)
    for _ in tl.static_range(6):
        s_cur = tl.load(next_sec_ptr + s_cur, mask=m, other=0)
    _v10_store_far_gate(obs_ptr, base + 127, s_cur, px, py, pz, fx, fz, rx, rz, gate_out_c_ptr, gate_out_n_ptr, m)
    for _ in tl.static_range(8):
        s_cur = tl.load(next_sec_ptr + s_cur, mask=m, other=0)
    _v10_store_far_gate(obs_ptr, base + 132, s_cur, px, py, pz, fx, fz, rx, rz, gate_out_c_ptr, gate_out_n_ptr, m)

    # V10 6-Harmonic Fourier Track GPS -> obs[137..148]
    theta = 6.283185307179586 * lap_frac
    tl.store(obs_ptr + base + 137, libdevice.sin(1.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 138, libdevice.cos(1.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 139, libdevice.sin(2.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 140, libdevice.cos(2.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 141, libdevice.sin(4.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 142, libdevice.cos(4.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 143, libdevice.sin(8.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 144, libdevice.cos(8.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 145, libdevice.sin(12.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 146, libdevice.cos(12.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 147, libdevice.sin(16.0 * theta).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 148, libdevice.cos(16.0 * theta).to(tl.float32), mask=m)

    # V10 Slope + Curvature + Macro Context -> obs[149..159]
    tl.store(obs_ptr + base + 149, _v10_grade(px, py, pz, x2, y2, z2, 10.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 150, _v10_grade(x2, y2, z2, x5, y5, z5, 10.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 151, _v10_grade(x5, y5, z5, x9, y9, z9, 10.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 152, _v10_grade(x9, y9, z9, x19, y19, z19, 20.0).to(tl.float32), mask=m)
    t03 = _v10_turn(nx0, nz0, nx3, nz3)
    t36 = _v10_turn(nx3, nz3, nx6, nz6)
    t69 = _v10_turn(nx6, nz6, nx9, nz9)
    t919 = _v10_turn(nx9, nz9, nx19, nz19)
    tl.store(obs_ptr + base + 153, t03.to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 154, t36.to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 155, t69.to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 156, t919.to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 157, lap_frac.to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 158, (tl.minimum(3.0, nitro + tl.minimum(tl.maximum(boost_gauge, 0.0), 1.0)) / 3.0).to(tl.float32), mask=m)
    tl.store(obs_ptr + base + 159, (tl.minimum(2.0, tl.abs(t03) + tl.abs(t36) + tl.abs(t69)) / 2.0).to(tl.float32), mask=m)

    if OBS_V2:
        # V17.0 deterministic hidden-physics features [160..175] (FP64 -> FP32, 0-ULP parity with JS)
        b44 = tl.load(n_pack_ptr + 33 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        b50 = tl.load(n_pack_ptr + 34 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        dual_st = tl.load(n_pack_ptr + 38 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        dual_rem = tl.load(n_pack_ptr + 84 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        s0 = tl.load(speed_slots_ptr + e * SLOTS + 0, mask=m, other=-1)
        d0 = tl.load(slot_dis_ptr + e * SLOTS + 0, mask=m, other=0) != 0
        if ITEM_MODE:
            slot0_ready = d0 & (~d0)
        elif TEAM_BOOSTER:
            slot0_ready = (~d0) & ((s0 == BOOSTER_SLOT) | (s0 == TEAM_BOOSTER_SLOT))
        else:
            slot0_ready = (~d0) & (s0 == BOOSTER_SLOT)
        dr_elap = tl.load(n_pack_ptr + 1 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        gcap_v2 = tl.maximum(tl.zeros((), tl.float64) + drift_max_gauge, 1.0)
        pend_f64 = pend.to(tl.float64)
        dr_dec_f64 = dr_dec.to(tl.float64)
        ig_min_f64 = tl.zeros((), tl.float64) + inst_min_usable
        ex_ready = (~inst_act) & (ig_len_f64 > 0.0) & (inst_g >= ig_min_f64)
        spd_kmh_f64 = tl.load(n_pack_ptr + 57 * stride_env + e, mask=m, other=0.0).to(tl.float64)

        tl.store(obs_ptr + base + 160, tl.minimum(1.0, tl.maximum(0.0, b44)).to(tl.float32), mask=m)
        tl.store(obs_ptr + base + 161, tl.minimum(1.0, tl.maximum(0.0, b50)).to(tl.float32), mask=m)
        tl.store(obs_ptr + base + 162, tl.where(b50 > 0.0, 1.0, 0.0), mask=m)
        tl.store(obs_ptr + base + 163, tl.minimum(1.0, tl.maximum(0.0, dual_st / 10.0)).to(tl.float32), mask=m)
        tl.store(obs_ptr + base + 164, tl.where(dual_st == 8.0, 1.0, 0.0), mask=m)
        tl.store(obs_ptr + base + 165, tl.where(dual_st == 6.0, 1.0, 0.0), mask=m)
        tl.store(obs_ptr + base + 166, tl.minimum(1.0, tl.maximum(0.0, dual_rem / 1000.0)).to(tl.float32), mask=m)
        tl.store(obs_ptr + base + 167, tl.where(d0, 1.0, 0.0), mask=m)
        tl.store(obs_ptr + base + 168, tl.where(slot0_ready, 1.0, 0.0), mask=m)
        tl.store(obs_ptr + base + 169, tl.minimum(1.0, tl.maximum(0.0, state_rem / 500.0)).to(tl.float32), mask=m)
        tl.store(obs_ptr + base + 170, tl.minimum(1.0, tl.maximum(0.0, dr_elap)).to(tl.float32), mask=m)
        tl.store(obs_ptr + base + 171, tl.minimum(1.0, tl.maximum(0.0, pend_f64 / gcap_v2)).to(tl.float32), mask=m)
        tl.store(obs_ptr + base + 172, tl.minimum(1.0, tl.maximum(0.0, dr_dec_f64)).to(tl.float32), mask=m)
        tl.store(obs_ptr + base + 173, tl.where(act_dr, 1.0, 0.0), mask=m)
        tl.store(obs_ptr + base + 174, tl.where(ex_ready, 1.0, 0.0), mask=m)
        tl.store(obs_ptr + base + 175, tl.minimum(1.5, tl.maximum(0.0, spd_kmh_f64 / 300.0)).to(tl.float32), mask=m)


@triton.jit
def _ksv_progress_at(ms, mask, times_ptr, prog_ptr, n_samples, time_ms, finish_prog, finish_spd, BLOCK: tl.constexpr):
    early = ms <= 0.0
    late = ms >= time_ms
    extra = (ms - time_ms) / 1000.0
    late_val = finish_prog + finish_spd * extra

    lo = tl.zeros((BLOCK,), tl.int32)
    hi = tl.zeros((BLOCK,), tl.int32) + tl.maximum(1, n_samples - 1)
    mid_m = mask & (~early) & (~late) & (n_samples >= 2)
    for _ in tl.static_range(16):
        go = mid_m & ((hi - lo) > 1)
        mid = (lo + hi) >> 1
        tm = tl.load(times_ptr + mid, mask=go, other=0.0)
        le = tm <= ms
        lo = tl.where(go & le, mid, lo)
        hi = tl.where(go & (~le), mid, hi)
    t0 = tl.load(times_ptr + lo, mask=mid_m, other=0.0)
    t1 = tl.load(times_ptr + hi, mask=mid_m, other=1.0)
    p0 = tl.load(prog_ptr + lo, mask=mid_m, other=0.0)
    p1 = tl.load(prog_ptr + hi, mask=mid_m, other=0.0)
    interp = tl.where(t1 <= t0, p1, p0 + (p1 - p0) * ((ms - t0) / tl.where(t1 > t0, t1 - t0, 1.0)))
    return tl.where(early, 0.0, tl.where(late, late_val, interp))


@triton.jit
def _ksv_first_time_at(prog, mask, times_ptr, prog_ptr, n_samples, BLOCK: tl.constexpr):
    p_zero = tl.load(prog_ptr + 0)
    t_zero = tl.load(times_ptr + 0)
    at_start = prog <= p_zero
    lo = tl.zeros((BLOCK,), tl.int32)
    hi = tl.zeros((BLOCK,), tl.int32) + tl.maximum(1, n_samples - 1)
    mid_m = mask & (~at_start) & (n_samples >= 2)
    for _ in tl.static_range(16):
        go = mid_m & ((hi - lo) > 1)
        mid = (lo + hi) >> 1
        pm = tl.load(prog_ptr + mid, mask=go, other=0.0)
        lt = pm < prog
        lo = tl.where(go & lt, mid, lo)
        hi = tl.where(go & (~lt), mid, hi)
    p0 = tl.load(prog_ptr + lo, mask=mid_m, other=0.0)
    p1 = tl.load(prog_ptr + hi, mask=mid_m, other=1.0)
    t0 = tl.load(times_ptr + lo, mask=mid_m, other=0.0)
    t1 = tl.load(times_ptr + hi, mask=mid_m, other=0.0)
    interp = tl.where(p1 <= p0, t1, t0 + (t1 - t0) * ((prog - p0) / tl.where(p1 > p0, p1 - p0, 1.0)))
    return tl.where(at_start, t_zero, interp)


@triton.jit
def _ksv_distance_near(
    prog, px, pz, mask,
    line_p_ptr, line_x_ptr, line_z_ptr, n_line,
    gap_lo_ptr, gap_hi_ptr, n_gaps,
    BLOCK: tl.constexpr,
):
    in_gap = tl.zeros((BLOCK,), tl.int1)
    gi = 0
    while gi < n_gaps:
        glo = tl.load(gap_lo_ptr + gi)
        ghi = tl.load(gap_hi_ptr + gi)
        in_gap = in_gap | ((prog >= glo) & (prog <= ghi))
        gi += 1

    ok = mask & (~in_gap) & (n_line >= 2)
    lo_p = prog - 10.0
    hi_p = prog + 10.0
    low = tl.zeros((BLOCK,), tl.int32)
    high = tl.zeros((BLOCK,), tl.int32) + n_line
    for _ in tl.static_range(16):
        go = ok & (low < high)
        mid = (low + high) >> 1
        pm = tl.load(line_p_ptr + mid, mask=go, other=0.0)
        lt = pm < lo_p
        low = tl.where(go & lt, mid + 1, low)
        high = tl.where(go & (~lt), mid, high)

    best = tl.full((BLOCK,), float("inf"), tl.float64)
    seen = tl.zeros((BLOCK,), tl.int1)
    idx = low
    loop = ok & (idx < n_line)
    if tl.max(loop.to(tl.int32), axis=0) > 0:
        lp_v = tl.load(line_p_ptr + idx, mask=loop, other=float("inf"))
        loop = loop & (lp_v <= hi_p)
    while tl.max(loop.to(tl.int32), axis=0) > 0:
        seen = seen | loop
        lx_v = tl.load(line_x_ptr + idx, mask=loop, other=0.0)
        lz_v = tl.load(line_z_ptr + idx, mask=loop, other=0.0)
        d = libdevice.hypot(px - lx_v, pz - lz_v)
        best = tl.where(loop & (d < best), d, best)
        idx = idx + 1
        loop = ok & (idx < n_line)
        if tl.max(loop.to(tl.int32), axis=0) > 0:
            lp_v = tl.load(line_p_ptr + idx, mask=loop, other=float("inf"))
            loop = loop & (lp_v <= hi_p)

    # Exact fallback to KsvReference.distanceAt() (ksv-reference.ts:195-197) when no
    # reference line point fell inside [prog - 10, prog + 10].
    need_fb = ok & (~seen) & (best >= 1e20)
    if tl.max(need_fb.to(tl.int32), axis=0) > 0:
        p_first = tl.load(line_p_ptr + 0)
        p_last = tl.load(line_p_ptr + n_line - 1)
        at_lo = need_fb & (prog <= p_first)
        at_hi = need_fb & (prog >= p_last)
        mid_fb = need_fb & (~at_lo) & (~at_hi)
        fb_lo = tl.zeros((BLOCK,), tl.int32)
        fb_hi = tl.zeros((BLOCK,), tl.int32) + (n_line - 1)
        for _ in tl.static_range(16):
            go_fb = mid_fb & ((fb_hi - fb_lo) > 1)
            fb_mid = (fb_lo + fb_hi) >> 1
            pm_fb = tl.load(line_p_ptr + fb_mid, mask=go_fb, other=0.0)
            le_fb = pm_fb <= prog
            fb_lo = tl.where(go_fb & le_fb, fb_mid, fb_lo)
            fb_hi = tl.where(go_fb & (~le_fb), fb_mid, fb_hi)
        p0_fb = tl.load(line_p_ptr + fb_lo, mask=mid_fb, other=0.0)
        p1_fb = tl.load(line_p_ptr + fb_hi, mask=mid_fb, other=1.0)
        x0_fb = tl.load(line_x_ptr + fb_lo, mask=mid_fb, other=0.0)
        x1_fb = tl.load(line_x_ptr + fb_hi, mask=mid_fb, other=0.0)
        z0_fb = tl.load(line_z_ptr + fb_lo, mask=mid_fb, other=0.0)
        z1_fb = tl.load(line_z_ptr + fb_hi, mask=mid_fb, other=0.0)
        span_fb = tl.where(p1_fb > p0_fb, p1_fb - p0_fb, 1.0)
        frac_fb = tl.where(p1_fb > p0_fb, (prog - p0_fb) / span_fb, 1.0)
        rx_mid = x0_fb + (x1_fb - x0_fb) * frac_fb
        rz_mid = z0_fb + (z1_fb - z0_fb) * frac_fb
        rx_lo = tl.load(line_x_ptr + 0)
        rz_lo = tl.load(line_z_ptr + 0)
        rx_hi = tl.load(line_x_ptr + n_line - 1)
        rz_hi = tl.load(line_z_ptr + n_line - 1)
        rx_fb = tl.where(at_lo, rx_lo, tl.where(at_hi, rx_hi, rx_mid))
        rz_fb = tl.where(at_lo, rz_lo, tl.where(at_hi, rz_hi, rz_mid))
        d_fb = libdevice.hypot(px - rx_fb, pz - rz_fb)
        best = tl.where(need_fb, d_fb, best)

    return tl.where(ok, best, float("inf"))


@triton.jit
def finish_and_car_obs_kernel(
    decoded_ptr, sec_before_ptr, dec_wall_ptr, dec_rescued_ptr, ended_ptr,
    pos_ptr, pos_lo_ptr, vel_ptr, ang_ptr, right_ptr, fwd_ptr,
    n_pack_ptr, f_pack_ptr, stride_env,
    below_ptr, ground_ptr,
    drift_time_ptr, drift_dir_ptr, nitro_ptr,
    official_ptr, now_ms_ptr, start_at_ptr, race_ms_ptr, charger_exp_ptr,
    steps_ptr, wall_flag_ptr, prev_ptr, prev_spd_ptr,
    rl_sec_ptr, rl_base_ptr, potential_ptr, start_pot_ptr, best_pot_ptr, best_step_ptr,
    progress_ptr, gauge_prev_ptr, boosters_prev_ptr, mini_prev_ptr,
    ex_active_ptr, ex_win_ptr, ex_cd_ptr, ex_start_ptr, ex_peak_ptr,
    shortcut_bonus_ptr, last_route_dist_ptr, last_race_ms_ptr,
    ksv_anc_ms_ptr, ksv_anc_race_ptr,
    rescues_ptr, best_dist_ptr, rescue_grace_ptr, guard_lap_ptr,
    creep_step_ptr, creep_prog_ptr, missing_gnd_ptr,
    route_sec_ptr, route_lap_ptr, route_local_ptr, route_dist_ptr,
    # TrackMeta & KsvRef
    gate_in_c, gate_in_n, gate_out_c, gate_out_n, next_sec_ptr, progress_metres_ptr,
    HAS_SEC_DIST: tl.constexpr, sec_dist_ptr, lap_distance,
    jump_hint_ptr, HAS_FINISH: tl.constexpr, finish_first, finish_reg_ptr, finish_fin_ptr, env_laps,
    HAS_KSV: tl.constexpr, ksv_times_ptr, ksv_prog_ptr, ksv_n_samples,
    ksv_line_p_ptr, ksv_line_x_ptr, ksv_line_z_ptr, ksv_n_line,
    ksv_gap_lo_ptr, ksv_gap_hi_ptr, ksv_n_gaps,
    ksv_time_ms, ksv_fin_prog, ksv_fin_spd, ksv_time_rew, ksv_route_rew,
    # Options & tuning
    repeat, tick_ms, max_steps, official_max_steps, stall_decisions, creep_decisions, gnd_grace_decisions,
    wall_penalty, local_wall_penalty, local_sec_start, local_sec_end,
    wall_speed_penalty, gauge_reward, mini_boost_reward, low_speed_exceed_reward, time_penalty,
    drift_max_gauge, inst_gauge_len, charger_cap_u32, charger_dur,
    FINISH_AWARE: tl.constexpr, JS_PARITY: tl.constexpr,
    obs_ptr, obs_stride, tail_ptr, dec_nitro_grants_ptr, rew_f64_ptr,
    envs, BLOCK: tl.constexpr, HAS_NITRO_IDLE: tl.constexpr = False,
    speed_slots_ptr=None, slot_dis_ptr=None, inst_min_usable=0.0,
    SLOTS: tl.constexpr = 2, ITEM_MODE: tl.constexpr = False, TEAM_BOOSTER: tl.constexpr = False,
    OBS_V2: tl.constexpr = False,
    ORDERED: tl.constexpr = False, ordered_acc_ptr=None,
):
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    if tl.max(m.to(tl.int32), axis=0) == 0:
        return

    steer = tl.load(decoded_ptr + e * 5 + 0, mask=m, other=0)
    accel = tl.load(decoded_ptr + e * 5 + 1, mask=m, other=0)
    drift = tl.load(decoded_ptr + e * 5 + 2, mask=m, other=0)
    boost = tl.load(decoded_ptr + e * 5 + 3, mask=m, other=0)
    exceed = tl.load(decoded_ptr + e * 5 + 4, mask=m, other=0)

    steps = tl.load(steps_ptr + e, mask=m, other=0) + 1
    tl.store(steps_ptr + e, steps, mask=m)

    wall = tl.load(dec_wall_ptr + e, mask=m, other=0) != 0
    tl.store(wall_flag_ptr + e, tl.where(wall, 1, 0), mask=m)

    # Update prev[0..4] with _steer_observation
    prev0 = tl.load(prev_ptr + e * 5 + 0, mask=m, other=0.0)
    st_normal = tl.where(steer == 1, -1.0, tl.where(steer == 2, 1.0, 0.0))
    st_both = tl.where(prev0 == 1.0, -2.0, tl.where(tl.abs(prev0) == 2.0, prev0, 2.0))
    new_prev0 = tl.where(steer != 3, st_normal, st_both)
    if ORDERED:
        raw = tl.load(ordered_acc_ptr + e * 10 + 7, mask=m, other=0)
        new_prev0 = tl.where(steer == 3, -2.0 * raw.to(tl.float32), new_prev0)
    new_prev1 = tl.where(accel == 1, 1.0, tl.where(accel == 2, -1.0, 0.0))
    tl.store(prev_ptr + e * 5 + 0, new_prev0, mask=m)
    tl.store(prev_ptr + e * 5 + 1, new_prev1, mask=m)
    tl.store(prev_ptr + e * 5 + 2, drift.to(tl.float32), mask=m)
    tl.store(prev_ptr + e * 5 + 3, boost.to(tl.float32), mask=m)
    tl.store(prev_ptr + e * 5 + 4, exceed.to(tl.float32), mask=m)

    px = tl.load(pos_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64)
    py = tl.load(pos_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64)
    pz = tl.load(pos_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64)

    rl_sec = tl.load(rl_sec_ptr + e, mask=m, other=0)
    rl_base = tl.load(rl_base_ptr + e, mask=m, other=0.0)
    loc_prog = _local_progress(px, py, pz, rl_sec, m, gate_in_c, gate_in_n, gate_out_c, gate_out_n, progress_metres_ptr)
    potential = rl_base + loc_prog
    old_pot = tl.load(potential_ptr + e, mask=m, other=0.0)

    rescued = tl.load(dec_rescued_ptr + e, mask=m, other=0)
    route_sec = tl.load(route_sec_ptr + e, mask=m, other=0)
    route_lap = tl.load(route_lap_ptr + e, mask=m, other=1)
    route_local = tl.load(route_local_ptr + e, mask=m, other=0.0)
    route_dist = tl.load(route_dist_ptr + e, mask=m, other=0.0).to(tl.float64)

    official = tl.load(official_ptr + e, mask=m, other=1) != 0
    now_ms = tl.load(now_ms_ptr + e, mask=m, other=0.0)
    start_at = tl.load(start_at_ptr + e, mask=m, other=0.0)
    cur_race_ms = now_ms - start_at

    # Wall penalty + local section wall penalty
    sec_before = tl.load(sec_before_ptr + e, mask=m, other=0)
    loc_wall = (
        wall & (local_sec_start >= 0) & (local_sec_end >= local_sec_start)
        & (((sec_before >= local_sec_start) & (sec_before <= local_sec_end))
           | ((rl_sec >= local_sec_start) & (rl_sec <= local_sec_end)))
    )
    repeat_f64 = tl.zeros((), tl.float64) + repeat
    tick_sec = (tl.zeros((), tl.float64) + tick_ms) * 0.001
    prev_spd = tl.load(prev_spd_ptr + e, mask=m, other=0.0)
    cur_spd = tl.load(n_pack_ptr + 57 * stride_env + e, mask=m, other=0.0).to(tl.float64)
    spd_drop_w = tl.maximum(0.0, prev_spd - cur_spd)
    chg_act_w = (charger_cap_u32 > 0) & (tl.load(f_pack_ptr + 16 * stride_env + e, mask=m, other=0.0) != 0.0) & (tl.load(f_pack_ptr + 17 * stride_env + e, mask=m, other=0.0) != 0.0)
    is_chg_rub = wall & chg_act_w & (spd_drop_w < 9.5) & (cur_spd > 185.0)
    is_light_graze = wall & (~is_chg_rub) & (spd_drop_w < 6.0) & (cur_spd > 195.0)
    rub_scale = tl.where(is_chg_rub, 0.10, tl.where(is_light_graze, 0.25, 1.0))
    wp_m = (wall_penalty + tl.where(loc_wall, local_wall_penalty, 0.0)) * (repeat_f64 * tick_sec / 0.032) * rub_scale
    reward = REWARD_PER_M * (potential - old_pot) - tl.where(wall, REWARD_PER_M * wp_m, 0.0)
    if time_penalty != 0.0:
        reward = reward - REWARD_PER_M * time_penalty * (repeat_f64 * tick_sec)

    best_pot = tl.load(best_pot_ptr + e, mask=m, other=0.0)
    best_step = tl.load(best_step_ptr + e, mask=m, other=0)
    best_dist = tl.load(best_dist_ptr + e, mask=m, other=0.0)
    r_grace = tl.load(rescue_grace_ptr + e, mask=m, other=0)
    g_lap = tl.load(guard_lap_ptr + e, mask=m, other=1)
    creep_step = tl.load(creep_step_ptr + e, mask=m, other=0)
    creep_prog = tl.load(creep_prog_ptr + e, mask=m, other=0.0)

    has_resc = rescued > 0
    reward = tl.where(has_resc, reward - REWARD_PER_M * RESCUE_PENALTY_M * rescued.to(tl.float64), reward)
    best_pot = tl.where(has_resc, potential, best_pot)
    best_step = tl.where(has_resc, steps, best_step)
    creep_step = tl.where(has_resc, steps, creep_step)

    # advanceReverseGuard (reverse-guard.ts)
    if JS_PARITY:
        best_dist = tl.where(has_resc, route_dist, best_dist)
        r_grace = tl.where(has_resc, 3, r_grace)
        lap_chg = route_lap != g_lap
        best_dist = tl.where(lap_chg, route_dist, best_dist)
        in_grace = r_grace > 0
        r_grace_after = tl.where(in_grace, r_grace - 1, r_grace)
        best_dist = tl.where(in_grace, route_dist,
                             tl.where((~lap_chg) & (route_dist > best_dist), route_dist, best_dist))
        reversed_now = (~lap_chg) & (~in_grace) & (route_dist < (best_dist - REVERSE_LIMIT_M))
        r_grace = r_grace_after
        g_lap = tl.where(lap_chg, route_lap, g_lap)
    else:
        best_dist = tl.where(has_resc, route_dist, best_dist)
        r_grace = tl.where(has_resc, 3, r_grace)
        in_grace = r_grace > 0
        r_grace = tl.where(in_grace, r_grace - 1, r_grace)
        reversed_now = (~in_grace) & (route_dist < (best_dist - REVERSE_LIMIT_M)) & (route_lap == g_lap)
        best_dist = tl.where((~in_grace) & (~reversed_now), tl.maximum(best_dist, route_dist), best_dist)
        g_lap = route_lap

    tl.store(best_dist_ptr + e, best_dist, mask=m)
    tl.store(rescue_grace_ptr + e, r_grace, mask=m)
    tl.store(guard_lap_ptr + e, g_lap, mask=m)

    # Wall speed penalty (uses speed BEFORE this decision vs displaySpeedKmh AFTER, with charger_rub 90% exemption)
    if wall_speed_penalty != 0.0:
        reward = tl.where(wall, reward - REWARD_PER_M * wall_speed_penalty * rub_scale * spd_drop_w, reward)

    # KSV pace & line reward
    if HAS_KSV:
        route_prog = route_dist
        if HAS_SEC_DIST:
            sd_base = tl.load(sec_dist_ptr + rl_sec, mask=m, other=float("nan"))
            prac_prog = tl.where(sd_base == sd_base,
                                 sd_base + route_local.to(tl.float64) + tl.maximum(0, route_lap - 1).to(tl.float64) * lap_distance,
                                 float("nan"))
            route_prog = tl.where(official, route_dist, prac_prog)

        cap_d = repeat_f64 * tick_sec * 120.0
        last_rd = tl.load(last_route_dist_ptr + e, mask=m, other=0.0)
        last_rm = tl.load(last_race_ms_ptr + e, mask=m, other=0.0)
        ai_delta = tl.minimum(cap_d, tl.maximum(-cap_d, route_dist - last_rd))

        anc_ms = tl.load(ksv_anc_ms_ptr + e, mask=m, other=float("nan"))
        anc_rm = tl.load(ksv_anc_race_ptr + e, mask=m, other=float("nan"))
        if ksv_time_rew != 0.0:
            need_anc = m & (~official) & (anc_ms != anc_ms) & (ai_delta > 0.0) & (cur_spd >= 50.0) & (route_prog >= 0.0) & (route_prog <= ksv_fin_prog)
            if tl.max(need_anc.to(tl.int32), axis=0) > 0:
                at_t = _ksv_first_time_at(route_prog, need_anc, ksv_times_ptr, ksv_prog_ptr, ksv_n_samples, BLOCK=BLOCK)
                anc_ms = tl.where(need_anc, at_t, anc_ms)
                anc_rm = tl.where(need_anc, cur_race_ms, anc_rm)
                tl.store(ksv_anc_ms_ptr + e, anc_ms, mask=need_anc)
                tl.store(ksv_anc_race_ptr + e, anc_rm, mask=need_anc)

            anc_ok = (anc_ms == anc_ms) & (tl.abs(anc_ms) < 1e20)
            pace_on = m & (official | anc_ok)
            if tl.max(pace_on.to(tl.int32), axis=0) > 0:
                t_now = tl.where(official, cur_race_ms, anc_ms + cur_race_ms - anc_rm)
                t_prev = tl.where(official, last_rm, anc_ms + last_rm - anc_rm)
                p_now = _ksv_progress_at(t_now, pace_on, ksv_times_ptr, ksv_prog_ptr, ksv_n_samples, ksv_time_ms, ksv_fin_prog, ksv_fin_spd, BLOCK=BLOCK)
                p_prev = _ksv_progress_at(t_prev, pace_on, ksv_times_ptr, ksv_prog_ptr, ksv_n_samples, ksv_time_ms, ksv_fin_prog, ksv_fin_spd, BLOCK=BLOCK)
                ref_delta = tl.minimum(cap_d, tl.maximum(-cap_d, p_now - p_prev))
                reward = tl.where(pace_on, reward + REWARD_PER_M * ksv_time_rew * (ai_delta - ref_delta), reward)

        if ksv_route_rew != 0.0:
            line_chk = m & (ai_delta > 0.0) & (route_prog >= 0.0) & (route_prog <= ksv_fin_prog)
            if tl.max(line_chk.to(tl.int32), axis=0) > 0:
                lat_d = _ksv_distance_near(
                    route_prog, px, pz, line_chk,
                    ksv_line_p_ptr, ksv_line_x_ptr, ksv_line_z_ptr, ksv_n_line,
                    ksv_gap_lo_ptr, ksv_gap_hi_ptr, ksv_n_gaps,
                    BLOCK=BLOCK,
                )
                d_fin = line_chk & (lat_d < 1e20)
                lin_tail = 0.08 * tl.maximum(0.0, tl.minimum(25.0, lat_d - 3.5))
                closeness = 2.0 * libdevice.exp(-(lat_d * lat_d) / 32.0) - 1.0 - lin_tail
                in_curb_sec = ((rl_sec >= 18) & (rl_sec <= 22)) | ((rl_sec >= 8) & (rl_sec <= 12)) | ((rl_sec >= 38) & (rl_sec <= 42)) | ((rl_sec >= 52) & (rl_sec <= 58))
                curb_mul = tl.where(in_curb_sec, 1.85, 1.0)
                reward = tl.where(d_fin, reward + REWARD_PER_M * ksv_route_rew * curb_mul * ai_delta * closeness, reward)

    # Gauge reward (counts true nitro slot insertions `placed`, fixing same-decision spend+refill kuaila!)
    if gauge_reward != 0.0:
        gcap = tl.maximum(drift_max_gauge, 1.0)
        comm = tl.load(n_pack_ptr + 3 * stride_env + e, mask=m, other=0.0)
        pend = tl.load(n_pack_ptr + 2 * stride_env + e, mask=m, other=0.0)
        bg = tl.minimum(1.0, div(tl.minimum(gcap, add(comm, pend)), gcap).to(tl.float64))
        nb = tl.load(nitro_ptr + e, mask=m, other=0)
        old_g = tl.load(gauge_prev_ptr + e, mask=m, other=0.0)
        granted = tl.where(rescued == 0, tl.load(dec_nitro_grants_ptr + e, mask=m, other=0), 0)
        reward += REWARD_PER_M * gauge_reward * (bg - old_g + granted.to(tl.float64))
        tl.store(gauge_prev_ptr + e, bg, mask=m)
        tl.store(boosters_prev_ptr + e, nb, mask=m)

    # Mini-boost reward
    ps_cur = tl.load(n_pack_ptr + 35 * stride_env + e, mask=m, other=0.0)
    mini_now = ps_cur == 2.0
    mini_was = tl.load(mini_prev_ptr + e, mask=m, other=0) != 0
    if mini_boost_reward != 0.0:
        reward = tl.where(mini_now & (~mini_was), reward + REWARD_PER_M * mini_boost_reward, reward)
    tl.store(mini_prev_ptr + e, tl.where(mini_now, 1, 0), mask=m)

    # ExceedRewardTracker (exceed-reward.ts)
    exceeding = tl.load(f_pack_ptr + 6 * stride_env + e, mask=m, other=0.0) != 0.0
    ex_was = tl.load(ex_active_ptr + e, mask=m, other=0) != 0
    ex_win = tl.load(ex_win_ptr + e, mask=m, other=0)
    ex_cd = tl.load(ex_cd_ptr + e, mask=m, other=0)
    ex_st = tl.load(ex_start_ptr + e, mask=m, other=0.0)
    ex_pk = tl.load(ex_peak_ptr + e, mask=m, other=0.0)

    dec_sec = tl.maximum(tick_sec, repeat_f64 * tick_sec)
    trig_ex = exceeding & (~ex_was) & (ex_cd == 0)
    in_win = (~trig_ex) & (ex_win > 0)
    win_init = tl.maximum(1, libdevice.ceil(0.4 / dec_sec).to(tl.int32))
    cd_init = libdevice.ceil(1.0 / dec_sec).to(tl.int32)
    ex_win = tl.where(trig_ex, win_init, ex_win)
    ex_cd = tl.where(trig_ex, cd_init, ex_cd)
    ex_st = tl.where(trig_ex, prev_spd, ex_st)
    ex_pk = tl.where(trig_ex, cur_spd, tl.where(in_win, tl.maximum(ex_pk, cur_spd), ex_pk))

    ex_cd = tl.where(ex_cd > 0, ex_cd - 1, 0)
    ex_win = tl.where(ex_win > 0, ex_win - 1, 0)
    pay_ex = (ex_win == 0) & (ex_pk > 0.0)
    gain_ex = tl.minimum(80.0, tl.maximum(0.0, ex_pk - ex_st - 8.0))
    if low_speed_exceed_reward != 0.0:
        reward = tl.where(pay_ex, reward + REWARD_PER_M * low_speed_exceed_reward * gain_ex, reward)
    ex_pk = tl.where(pay_ex, 0.0, ex_pk)
    tl.store(ex_active_ptr + e, tl.where(exceeding, 1, 0), mask=m)
    tl.store(ex_win_ptr + e, ex_win, mask=m)
    tl.store(ex_cd_ptr + e, ex_cd, mask=m)
    tl.store(ex_start_ptr + e, ex_st, mask=m)
    tl.store(ex_peak_ptr + e, ex_pk, mask=m)

    # Shortcut bonus
    sc_b = tl.load(shortcut_bonus_ptr + e, mask=m, other=0.0)
    reward += sc_b
    tl.store(shortcut_bonus_ptr + e, 0.0, mask=m)

    # Progress, creep & stall tracking
    tl.store(potential_ptr + e, potential, mask=m)
    tl.store(last_route_dist_ptr + e, route_dist, mask=m)
    tl.store(last_race_ms_ptr + e, cur_race_ms, mask=m)
    start_pot = tl.load(start_pot_ptr + e, mask=m, other=0.0)
    progress = potential - start_pot
    tl.store(progress_ptr + e, progress, mask=m)

    if JS_PARITY:
        creep_prog = tl.where(has_resc, progress, creep_prog)
    at_creep = (steps - creep_step) >= creep_decisions
    creeped = at_creep & ((progress - creep_prog) < CREEP_MIN_M)
    creep_step = tl.where(at_creep, steps, creep_step)
    creep_prog = tl.where(at_creep, progress, creep_prog)
    tl.store(creep_step_ptr + e, creep_step, mask=m)
    tl.store(creep_prog_ptr + e, creep_prog, mask=m)

    new_best = potential > (best_pot + 1.0)
    best_pot = tl.where(new_best, potential, best_pot)
    best_step = tl.where(new_best, steps, best_step)
    tl.store(best_pot_ptr + e, best_pot, mask=m)
    tl.store(best_step_ptr + e, best_step, mask=m)

    # Refresh prev_spd = displaySpeedKmh (as observe() does)
    tl.store(prev_spd_ptr + e, cur_spd, mask=m)

    # Missing-ground steps & Outcome resolution
    below = tl.load(below_ptr + e, mask=m, other=0.0)
    mg_old = tl.load(missing_gnd_ptr + e, mask=m, other=0)
    mg_new = tl.where(below <= 1.0, 0, mg_old + 1)
    tl.store(missing_gnd_ptr + e, mg_new, mask=m)

    ended = tl.load(ended_ptr + e, mask=m, other=0)  # 1=finished, 2=fell, 3=stuck
    total_rescues = tl.load(rescues_ptr + e, mask=m, other=0)
    resc_fell = (has_resc & (total_rescues >= RESCUE_LIMIT)) if JS_PARITY else (total_rescues >= RESCUE_LIMIT)
    eff_max_steps = tl.where(FINISH_AWARE & official & JS_PARITY, official_max_steps, max_steps)

    c_fin = ended == 1
    c_fell = (~c_fin) & ((ended == 2) | (mg_new > gnd_grace_decisions) | resc_fell)
    c_rev = (~c_fin) & (~c_fell) & reversed_now
    c_stk = (~c_fin) & (~c_fell) & (~c_rev) & (ended == 3)
    c_stl = (~c_fin) & (~c_fell) & (~c_rev) & (~c_stk) & ((steps - best_step) > stall_decisions)
    c_crp = (~c_fin) & (~c_fell) & (~c_rev) & (~c_stk) & (~c_stl) & creeped
    c_trn = (~c_fin) & (~c_fell) & (~c_rev) & (~c_stk) & (~c_stl) & (~c_crp) & (steps >= eff_max_steps)

    if HAS_NITRO_IDLE:
        nb_fin = tl.load(nitro_ptr + e, mask=m, other=0)
        reward = tl.where(c_fin & (nb_fin >= 1), reward - REWARD_PER_M * 16.0 * nb_fin.to(tl.float64), reward)
    reward = tl.where(c_fell, reward - FALL_PENALTY,
                      tl.where(c_rev | c_stk | c_stl | c_crp, reward - STALL_PENALTY, reward))

    done = tl.where(c_fin | c_fell | c_rev | c_stk | c_stl | c_crp, 1,
                    tl.where(c_trn, 2, 0))
    outcome = tl.where(
        c_fin, 1,
        tl.where(
            c_fell, 2,
            tl.where(
                c_rev | c_stk, 3,
                tl.where(c_stl | c_crp, 4, tl.where(c_trn, 5, 0)),
            ),
        ),
    )

    rms = tl.load(race_ms_ptr + e, mask=m, other=0.0)
    if not JS_PARITY:
        rms = tl.where((done == 1) & (rms == 0.0), cur_race_ms.to(tl.float32), rms)
        tl.store(race_ms_ptr + e, rms, mask=m)

    # Write tail: [reward, done, outcome, progress, steps, race_ms] + keep exact f64 reward for v2_shaping
    tl.store(rew_f64_ptr + e, reward, mask=m)
    tl.store(tail_ptr + e * 6 + 0, reward.to(tl.float32), mask=m)
    tl.store(tail_ptr + e * 6 + 1, done.to(tl.float32), mask=m)
    tl.store(tail_ptr + e * 6 + 2, outcome.to(tl.float32), mask=m)
    tl.store(tail_ptr + e * 6 + 3, progress.to(tl.float32), mask=m)
    tl.store(tail_ptr + e * 6 + 4, steps.to(tl.float32), mask=m)
    tl.store(tail_ptr + e * 6 + 5, rms, mask=m)

    # Write car + gate + finish obs (0..57, 80..81)
    chg_exp = tl.load(charger_exp_ptr + e, mask=m, other=0.0)
    _write_car_and_gate_obs(
        e, m,
        pos_ptr, pos_lo_ptr, vel_ptr, ang_ptr, right_ptr, fwd_ptr,
        n_pack_ptr, f_pack_ptr, stride_env,
        ground_ptr, drift_time_ptr, drift_dir_ptr, nitro_ptr,
        wall, official, now_ms, start_at, chg_exp,
        prev_ptr, rl_sec, route_sec, route_lap, route_local,
        drift_max_gauge, inst_gauge_len, charger_cap_u32, charger_dur,
        jump_hint_ptr, gate_out_c, gate_out_n, next_sec_ptr,
        HAS_FINISH, finish_first, finish_reg_ptr, finish_fin_ptr, env_laps,
        obs_ptr, obs_stride,
        speed_slots_ptr, slot_dis_ptr, inst_min_usable,
        SLOTS, ITEM_MODE, TEAM_BOOSTER, OBS_V2,
    )


@triton.jit
def car_obs_only_kernel(
    env_mask_ptr, HAS_MASK: tl.constexpr,
    pos_ptr, pos_lo_ptr, vel_ptr, ang_ptr, right_ptr, fwd_ptr,
    n_pack_ptr, f_pack_ptr, stride_env,
    ground_ptr, drift_time_ptr, drift_dir_ptr, nitro_ptr,
    wall_flag_ptr, official_ptr, now_ms_ptr, start_at_ptr, charger_exp_ptr,
    prev_ptr, prev_spd_ptr,
    rl_sec_ptr, route_sec_ptr, route_lap_ptr, route_local_ptr,
    drift_max_gauge, inst_gauge_len, charger_cap_u32, charger_dur,
    jump_hint_ptr, gate_out_c_ptr, gate_out_n_ptr, next_sec_ptr,
    HAS_FINISH: tl.constexpr, finish_first, finish_reg_ptr, finish_fin_ptr, env_laps,
    obs_ptr, obs_stride,
    envs, BLOCK: tl.constexpr,
    speed_slots_ptr=None, slot_dis_ptr=None, inst_min_usable=0.0,
    SLOTS: tl.constexpr = 2, ITEM_MODE: tl.constexpr = False, TEAM_BOOSTER: tl.constexpr = False,
    OBS_V2: tl.constexpr = False,
):
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    if HAS_MASK:
        m = m & (tl.load(env_mask_ptr + e, mask=m, other=0) != 0)
    if tl.max(m.to(tl.int32), axis=0) == 0:
        return

    cur_spd = tl.load(n_pack_ptr + 57 * stride_env + e, mask=m, other=0.0).to(tl.float64)
    tl.store(prev_spd_ptr + e, cur_spd, mask=m)

    wall = tl.load(wall_flag_ptr + e, mask=m, other=0) != 0
    official = tl.load(official_ptr + e, mask=m, other=1) != 0
    now_ms = tl.load(now_ms_ptr + e, mask=m, other=0.0)
    start_at = tl.load(start_at_ptr + e, mask=m, other=0.0)
    chg_exp = tl.load(charger_exp_ptr + e, mask=m, other=0.0)
    rl_sec = tl.load(rl_sec_ptr + e, mask=m, other=0)
    route_sec = tl.load(route_sec_ptr + e, mask=m, other=0)
    route_lap = tl.load(route_lap_ptr + e, mask=m, other=1)
    route_local = tl.load(route_local_ptr + e, mask=m, other=0.0)

    _write_car_and_gate_obs(
        e, m,
        pos_ptr, pos_lo_ptr, vel_ptr, ang_ptr, right_ptr, fwd_ptr,
        n_pack_ptr, f_pack_ptr, stride_env,
        ground_ptr, drift_time_ptr, drift_dir_ptr, nitro_ptr,
        wall, official, now_ms, start_at, chg_exp,
        prev_ptr, rl_sec, route_sec, route_lap, route_local,
        drift_max_gauge, inst_gauge_len, charger_cap_u32, charger_dur,
        jump_hint_ptr, gate_out_c_ptr, gate_out_n_ptr, next_sec_ptr,
        HAS_FINISH, finish_first, finish_reg_ptr, finish_fin_ptr, env_laps,
        obs_ptr, obs_stride,
        speed_slots_ptr, slot_dis_ptr, inst_min_usable,
        SLOTS, ITEM_MODE, TEAM_BOOSTER, OBS_V2,
    )


@triton.jit
def shift_obs_history_kernel(
    obs_ptr, obs_stride,
    FRAME_DIM: tl.constexpr, HIST_FRAMES: tl.constexpr, BLOCK_D: tl.constexpr,
):
    """In-place newest-first history shift: slot[h] <- slot[h-1] for h = H-1..1."""
    e = tl.program_id(0)
    d = tl.arange(0, BLOCK_D)
    m = d < FRAME_DIM
    base = e * obs_stride
    for rev in tl.static_range(HIST_FRAMES - 1):
        h = (HIST_FRAMES - 1) - rev
        val = tl.load(obs_ptr + base + (h - 1) * FRAME_DIM + d, mask=m, other=0.0)
        tl.store(obs_ptr + base + h * FRAME_DIM + d, val, mask=m)


@triton.jit
def fill_obs_history_kernel(
    obs_ptr, obs_stride,
    env_mask_ptr, HAS_MASK: tl.constexpr,
    FRAME_DIM: tl.constexpr, HIST_FRAMES: tl.constexpr, BLOCK_D: tl.constexpr,
):
    """Broadcast slot[0] into slot[1..H-1] on reset/auto-reset (CUDA-Graph safe)."""
    e = tl.program_id(0)
    if HAS_MASK:
        if tl.load(env_mask_ptr + e) == 0:
            return
    d = tl.arange(0, BLOCK_D)
    m = d < FRAME_DIM
    base = e * obs_stride
    val = tl.load(obs_ptr + base + d, mask=m, other=0.0)
    for h in tl.static_range(1, HIST_FRAMES):
        tl.store(obs_ptr + base + h * FRAME_DIM + d, val, mask=m)


# ============================================================================
# GPU-Resident Auto-Reset Kernel (Official & Practice Spawns + Mulberry32)
# ============================================================================

@triton.jit
def reset_envs_kernel(
    reset_mask_ptr, HAS_MASK: tl.constexpr,
    rng_state_ptr,
    FORCE_MODE: tl.constexpr,  # 0=sample official_prob, 1=force official, 2=force practice
    official_prob,
    # LiveDevice state tensors
    pos_ptr, pos_lo_ptr, vel_ptr, vel_lo_ptr, ang_ptr, right_ptr, fwd_ptr, up_ptr,
    hit_ptr, normals_ptr, comp_ptr, delta_ptr, avg_n_ptr, sv_ptr, aux_ptr,
    grounded_ptr, obstacle_ptr, surface_ptr, road_factor_ptr, rail_ptr, rail_id_ptr,
    gravity_ptr, special_n_ptr, staged_f_ptr, staged_t_ptr, extra_ptr,
    n_pack_ptr, f_pack_ptr, stride_env, now_i_ptr, moto_i_ptr,
    # Pre-built templates
    off_vec_ptr, off_num_ptr, off_flg_ptr, off_pos_lo_ptr, off_vel_lo_ptr,
    off_route_sec, off_route_lap, off_route_local, off_route_comp, off_route_dist,
    off_now_ms, off_start_at,
    off_anim_state, off_anim_entered, off_anim_override, off_anim_last_ps,
    fresh_vec_ptr, fresh_num_ptr, fresh_flg_ptr,
    # Per-env RL & control state
    held_keys_ptr, acc_i32_ptr, drift_time_ptr, drift_dir_ptr,
    speed_slots_ptr, slot_dis_ptr, nitro_ptr, team_q_len_ptr, team_win_end_ptr,
    anim_state_ptr, anim_entered_ptr, anim_override_ptr, anim_last_ps_ptr,
    last_pos_ptr, route_sec_ptr, route_lap_ptr, route_local_ptr, route_comp_ptr, route_dist_ptr,
    rl_sec_ptr, rl_base_ptr, potential_ptr, start_pot_ptr, best_pot_ptr, best_step_ptr,
    progress_ptr, steps_ptr, wall_flag_ptr, prev_ptr,
    official_ptr, now_ms_ptr, start_at_ptr, race_ms_ptr, charger_exp_ptr,
    gauge_prev_ptr, boosters_prev_ptr, mini_prev_ptr,
    ex_active_ptr, ex_win_ptr, ex_cd_ptr, ex_start_ptr, ex_peak_ptr,
    shortcut_bonus_ptr, shortcut_awarded_ptr, shortcut_base_lap_ptr, n_sections,
    last_route_dist_ptr, last_race_ms_ptr, ksv_anc_ms_ptr, ksv_anc_race_ptr,
    rescues_ptr, best_dist_ptr, rescue_grace_ptr, guard_lap_ptr,
    creep_step_ptr, creep_prog_ptr, missing_gnd_ptr, low_spd_at_ptr,
    # Practice start pools & TrackMeta
    n_starts, starts_sec_ptr, starts_pos_ptr, starts_fwd_ptr,
    n_sc_starts, sc_starts_sec_ptr, sc_starts_pos_ptr, sc_starts_fwd_ptr,
    PINNED: tl.constexpr, HAS_SC_PRACTICE: tl.constexpr, shortcut_practice,
    last_sec_len, env_laps, drift_max_gauge, inst_gauge_len, tick_ms,
    gate_in_c, gate_in_n, gate_out_c, gate_out_n, progress_metres_ptr,
    # RayGrid for practice floor_y snap
    tri_ax, tri_ay, tri_az,
    tri_abx, tri_aby, tri_abz,
    tri_acx, tri_acy, tri_acz,
    tri_min_y, tri_max_y,
    cell_min_y, cell_max_y,
    floor_start, floor_items,
    x0, y0, width, height, ntri,
    # Flags
    FINISH_AWARE: tl.constexpr, FLYING_START: tl.constexpr, REVERSE_START: tl.constexpr,
    SLOTS: tl.constexpr,
    envs, BLOCK: tl.constexpr, PHYSICS_VERSION: tl.constexpr = 2,
):
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    if HAS_MASK:
        m = m & (tl.load(reset_mask_ptr + e, mask=m, other=0) != 0)
    if tl.max(m.to(tl.int32), axis=0) == 0:
        return

    rng = tl.load(rng_state_ptr + e, mask=m, other=1)
    if FORCE_MODE == 1:
        is_off = tl.full((BLOCK,), True, tl.int1)
    elif FORCE_MODE == 2:
        is_off = tl.full((BLOCK,), n_starts == 0, tl.int1)
    else:
        need_r0 = m & (n_starts > 0)
        rng_n, r0 = _mulberry32_next(rng)
        rng = tl.where(need_r0, rng_n, rng)
        is_off = (n_starts == 0) | (r0 < official_prob)

    off_m = m & is_off
    prac_m = m & (~is_off)

    # ---- A. Official spawn (pre-settled KartEnv.reset() snapshot) -----------
    if tl.max(off_m.to(tl.int32), axis=0) > 0:
        _copy_template_to_env(
            e, off_m,
            pos_ptr, vel_ptr, ang_ptr, right_ptr, fwd_ptr, up_ptr,
            hit_ptr, normals_ptr, comp_ptr, delta_ptr, avg_n_ptr, sv_ptr, aux_ptr,
            grounded_ptr, obstacle_ptr, surface_ptr, road_factor_ptr, rail_ptr, rail_id_ptr,
            gravity_ptr, special_n_ptr, staged_f_ptr, staged_t_ptr, extra_ptr,
            n_pack_ptr, f_pack_ptr, stride_env, now_i_ptr, moto_i_ptr,
            off_vec_ptr, off_num_ptr, off_flg_ptr,
        )
        for lc in tl.static_range(3):
            tl.store(pos_lo_ptr + e * 3 + lc, tl.load(off_pos_lo_ptr + lc), mask=off_m)
            tl.store(vel_lo_ptr + e * 3 + lc, tl.load(off_vel_lo_ptr + lc), mask=off_m)
        opx = tl.load(off_vec_ptr + 0)
        opy = tl.load(off_vec_ptr + 1)
        opz = tl.load(off_vec_ptr + 2)
        tl.store(last_pos_ptr + e * 3 + 0, opx, mask=off_m)
        tl.store(last_pos_ptr + e * 3 + 1, opy, mask=off_m)
        tl.store(last_pos_ptr + e * 3 + 2, opz, mask=off_m)
        tl.store(route_sec_ptr + e, off_route_sec, mask=off_m)
        tl.store(route_lap_ptr + e, off_route_lap, mask=off_m)
        tl.store(route_local_ptr + e, off_route_local, mask=off_m)
        tl.store(route_comp_ptr + e, off_route_comp, mask=off_m)
        tl.store(route_dist_ptr + e, off_route_dist, mask=off_m)
        tl.store(now_ms_ptr + e, off_now_ms, mask=off_m)
        tl.store(start_at_ptr + e, off_start_at, mask=off_m)
        for si in tl.static_range(SLOTS):
            tl.store(speed_slots_ptr + e * SLOTS + si, -1, mask=off_m)
            tl.store(slot_dis_ptr + e * SLOTS + si, 0, mask=off_m)
        tl.store(nitro_ptr + e, 0, mask=off_m)

    # ---- B. Practice spawn (KartEnv.resetAt() + RlEnv.reset() randomization) -
    if tl.max(prac_m.to(tl.int32), axis=0) > 0:
        _copy_template_to_env(
            e, prac_m,
            pos_ptr, vel_ptr, ang_ptr, right_ptr, fwd_ptr, up_ptr,
            hit_ptr, normals_ptr, comp_ptr, delta_ptr, avg_n_ptr, sv_ptr, aux_ptr,
            grounded_ptr, obstacle_ptr, surface_ptr, road_factor_ptr, rail_ptr, rail_id_ptr,
            gravity_ptr, special_n_ptr, staged_f_ptr, staged_t_ptr, extra_ptr,
            n_pack_ptr, f_pack_ptr, stride_env, now_i_ptr, moto_i_ptr,
            fresh_vec_ptr, fresh_num_ptr, fresh_flg_ptr,
        )

        # Optional shortcutPractice pool selection (only when not pinned)
        use_sc = tl.zeros((BLOCK,), tl.int1)
        if (not PINNED) and HAS_SC_PRACTICE:
            rng_sc, r_sc = _mulberry32_next(rng)
            rng = tl.where(prac_m, rng_sc, rng)
            use_sc = prac_m & (r_sc < shortcut_practice)

        rng1, u_idx = _mulberry32_next(rng)
        rng2, u_side = _mulberry32_next(rng1)
        rng3, u_turn = _mulberry32_next(rng2)
        rng = tl.where(prac_m, rng3, rng)

        pool_len = tl.where(use_sc, n_sc_starts, n_starts)
        pick = (u_idx * pool_len.to(tl.float64)).to(tl.int32) % tl.maximum(1, pool_len)

        sec_st = tl.load(starts_sec_ptr + pick, mask=prac_m & (~use_sc), other=0)
        sx0 = tl.load(starts_pos_ptr + pick * 3 + 0, mask=prac_m & (~use_sc), other=0.0)
        sy0 = tl.load(starts_pos_ptr + pick * 3 + 1, mask=prac_m & (~use_sc), other=0.0)
        sz0 = tl.load(starts_pos_ptr + pick * 3 + 2, mask=prac_m & (~use_sc), other=0.0)
        sfx0 = tl.load(starts_fwd_ptr + pick * 3 + 0, mask=prac_m & (~use_sc), other=0.0)
        sfz0 = tl.load(starts_fwd_ptr + pick * 3 + 2, mask=prac_m & (~use_sc), other=1.0)
        if (not PINNED) and HAS_SC_PRACTICE:
            sec_sc = tl.load(sc_starts_sec_ptr + pick, mask=use_sc, other=0)
            sx_sc = tl.load(sc_starts_pos_ptr + pick * 3 + 0, mask=use_sc, other=0.0)
            sy_sc = tl.load(sc_starts_pos_ptr + pick * 3 + 1, mask=use_sc, other=0.0)
            sz_sc = tl.load(sc_starts_pos_ptr + pick * 3 + 2, mask=use_sc, other=0.0)
            sfx_sc = tl.load(sc_starts_fwd_ptr + pick * 3 + 0, mask=use_sc, other=0.0)
            sfz_sc = tl.load(sc_starts_fwd_ptr + pick * 3 + 2, mask=use_sc, other=1.0)
            sec_st = tl.where(use_sc, sec_sc, sec_st)
            sx0 = tl.where(use_sc, sx_sc, sx0)
            sy0 = tl.where(use_sc, sy_sc, sy0)
            sz0 = tl.where(use_sc, sz_sc, sz0)
            sfx0 = tl.where(use_sc, sfx_sc, sfx0)
            sfz0 = tl.where(use_sc, sfz_sc, sfz0)

        side = (u_side * 2.0 - 1.0) * 2.5
        turn = (u_turn * 2.0 - 1.0) * 0.15
        srx = sfz0
        srz = -sfx0
        cand_x = sx0 + srx * side
        cand_z = sz0 + srz * side

        zero_f64 = tl.zeros((BLOCK,), tl.float64)
        down7_f64 = tl.full((BLOCK,), -7.0, tl.float64)
        f_snap = _query_cell_box(
            cand_x, sy0 + 3.0, cand_z, zero_f64, down7_f64, zero_f64, prac_m,
            tri_ax, tri_ay, tri_az,
            tri_abx, tri_aby, tri_abz,
            tri_acx, tri_acy, tri_acz,
            tri_min_y, tri_max_y,
            cell_min_y, cell_max_y,
            floor_start, floor_items,
            x0, y0, width, height, ntri,
            BLOCK=BLOCK, PHYSICS_VERSION=PHYSICS_VERSION,
        )
        snap_ok = f_snap <= 1.0
        px64 = tl.where(snap_ok, cand_x, sx0)
        py64 = tl.where(snap_ok, sy0 + 3.0 - 7.0 * f_snap.to(tl.float64), sy0)
        pz64 = tl.where(snap_ok, cand_z, sz0)
        px_p = px64.to(tl.float32)
        py_p = py64.to(tl.float32)
        pz_p = pz64.to(tl.float32)
        px_lo = px64 - px_p.to(tl.float64)
        py_lo = py64 - py_p.to(tl.float64)
        pz_lo = pz64 - pz_p.to(tl.float64)

        ct = libdevice.cos(turn)
        st = libdevice.sin(turn)
        dir_sign = -1.0 if REVERSE_START else 1.0
        fwd_x64 = dir_sign * (sfx0 * ct + srx * st)
        fwd_z64 = dir_sign * (sfz0 * ct + srz * st)

        brx, bry, brz, bfx, bfy, bfz, bux, buy, buz = _reset_basis_from_forward(
            fwd_x64.to(tl.float32), tl.zeros((BLOCK,), tl.float32), fwd_z64.to(tl.float32)
        )
        tl.store(pos_ptr + e * 3 + 0, px_p, mask=prac_m)
        tl.store(pos_ptr + e * 3 + 1, py_p, mask=prac_m)
        tl.store(pos_ptr + e * 3 + 2, pz_p, mask=prac_m)
        tl.store(pos_lo_ptr + e * 3 + 0, px_lo, mask=prac_m)
        tl.store(pos_lo_ptr + e * 3 + 1, py_lo, mask=prac_m)
        tl.store(pos_lo_ptr + e * 3 + 2, pz_lo, mask=prac_m)
        tl.store(vel_lo_ptr + e * 3 + 0, 0.0, mask=prac_m)
        tl.store(vel_lo_ptr + e * 3 + 1, 0.0, mask=prac_m)
        tl.store(vel_lo_ptr + e * 3 + 2, 0.0, mask=prac_m)
        tl.store(right_ptr + e * 3 + 0, brx, mask=prac_m)
        tl.store(right_ptr + e * 3 + 1, bry, mask=prac_m)
        tl.store(right_ptr + e * 3 + 2, brz, mask=prac_m)
        tl.store(fwd_ptr + e * 3 + 0, bfx, mask=prac_m)
        tl.store(fwd_ptr + e * 3 + 1, bfy, mask=prac_m)
        tl.store(fwd_ptr + e * 3 + 2, bfz, mask=prac_m)
        tl.store(up_ptr + e * 3 + 0, bux, mask=prac_m)
        tl.store(up_ptr + e * 3 + 1, buy, mask=prac_m)
        tl.store(up_ptr + e * 3 + 2, buz, mask=prac_m)

        tl.store(last_pos_ptr + e * 3 + 0, px_p, mask=prac_m)
        tl.store(last_pos_ptr + e * 3 + 1, py_p, mask=prac_m)
        tl.store(last_pos_ptr + e * 3 + 2, pz_p, mask=prac_m)

        # Practice clock: 5 locked ticks (now = 10000 + 5*tick_ms, startAt = now - 60000), unlocked
        prac_now_i = 10000 + 5 * tick_ms
        prac_now_f64 = tl.zeros((), tl.float64) + prac_now_i
        prac_now_f32 = tl.zeros((), tl.float32) + prac_now_i
        tl.store(now_ms_ptr + e, prac_now_f64, mask=prac_m)
        tl.store(start_at_ptr + e, prac_now_f64 - 60000.0, mask=prac_m)
        tl.store(now_i_ptr + e, prac_now_i, mask=prac_m)
        tl.store(n_pack_ptr + 19 * stride_env + e, prac_now_f32, mask=prac_m)
        tl.store(f_pack_ptr + 12 * stride_env + e, 0.0, mask=prac_m)

        # Route state after resetRouteState + warpRouteToSection
        prac_lap = tl.full((BLOCK,), 1, tl.int32)
        if FINISH_AWARE:
            rng_l, u_lap = _mulberry32_next(rng)
            rng = tl.where(prac_m, rng_l, rng)
            prac_lap = 1 + (u_lap * (tl.zeros((), tl.float64) + env_laps)).to(tl.int32)

        comp_p = tl.zeros((BLOCK,), tl.float32) - last_sec_len
        tl.store(route_sec_ptr + e, sec_st, mask=prac_m)
        tl.store(route_lap_ptr + e, prac_lap, mask=prac_m)
        tl.store(route_local_ptr + e, 0.0, mask=prac_m)
        tl.store(route_comp_ptr + e, comp_p, mask=prac_m)
        tl.store(route_dist_ptr + e, comp_p, mask=prac_m)

        for si in tl.static_range(SLOTS):
            tl.store(speed_slots_ptr + e * SLOTS + si, -1, mask=prac_m)
            tl.store(slot_dis_ptr + e * SLOTS + si, 0, mask=prac_m)
        tl.store(nitro_ptr + e, 0, mask=prac_m)

        if FLYING_START:
            rng_f1, uf1 = _mulberry32_next(rng)
            rng_f2, uf2 = _mulberry32_next(rng_f1)
            rng_f3, uf3 = _mulberry32_next(rng_f2)
            rng = tl.where(prac_m, rng_f3, rng)
            f_spd_kmh = 180.0 + uf1 * 115.0
            f_spd = f_spd_kmh / 3.6
            fvx64 = fwd_x64 * f_spd
            fvz64 = fwd_z64 * f_spd
            fvx = fvx64.to(tl.float32)
            fvz = fvz64.to(tl.float32)
            tl.store(vel_ptr + e * 3 + 0, fvx, mask=prac_m)
            tl.store(vel_ptr + e * 3 + 1, 0.0, mask=prac_m)
            tl.store(vel_ptr + e * 3 + 2, fvz, mask=prac_m)
            tl.store(vel_lo_ptr + e * 3 + 0, fvx64 - fvx.to(tl.float64), mask=prac_m)
            tl.store(vel_lo_ptr + e * 3 + 1, 0.0, mask=prac_m)
            tl.store(vel_lo_ptr + e * 3 + 2, fvz64 - fvz.to(tl.float64), mask=prac_m)
            f_spd_f32 = f_spd.to(tl.float32)
            tl.store(n_pack_ptr + 52 * stride_env + e, f_spd_f32, mask=prac_m)
            tl.store(n_pack_ptr + 55 * stride_env + e, f_spd_f32, mask=prac_m)
            tl.store(n_pack_ptr + 57 * stride_env + e, f_spd_kmh.to(tl.float32), mask=prac_m)
            gmax_f = (tl.zeros((), tl.float64) + tl.maximum(drift_max_gauge, 1.0))
            comm_f = (uf2 * 0.95 * gmax_f).to(tl.float32)
            tl.store(n_pack_ptr + 3 * stride_env + e, comm_f, mask=prac_m)
            ig_max_f = tl.zeros((), tl.float64) + inst_gauge_len
            u_inst = tl.where((uf1 + uf2) >= 1.0, (uf1 + uf2) - 1.0, uf1 + uf2)
            ig_f = (u_inst * 0.95 * ig_max_f).to(tl.float32)
            tl.store(n_pack_ptr + 7 * stride_env + e, ig_f, mask=prac_m & (ig_max_f > 0.0))
            n_bst = tl.minimum(SLOTS, (uf3 * 3.0).to(tl.int32))
            for si in tl.static_range(SLOTS):
                tl.store(speed_slots_ptr + e * SLOTS + si,
                         tl.where(si < n_bst, BOOSTER_SLOT, -1), mask=prac_m)
            tl.store(nitro_ptr + e, n_bst, mask=prac_m)

    tl.store(rng_state_ptr + e, rng, mask=m)

    # ---- Common episode bookkeeping reset -----------------------------------
    tl.store(official_ptr + e, tl.where(is_off, 1, 0), mask=m)
    for ki in tl.static_range(7):
        tl.store(held_keys_ptr + e * 7 + ki, 0, mask=m)
    for ai in tl.static_range(10):
        tl.store(acc_i32_ptr + e * 10 + ai, 0, mask=m)
    tl.store(team_q_len_ptr + e, 0, mask=m)
    tl.store(team_win_end_ptr + e, 0.0, mask=m)
    tl.store(drift_time_ptr + e, 0.0, mask=m)
    tl.store(drift_dir_ptr + e, 0, mask=m)
    tl.store(anim_state_ptr + e, tl.where(is_off, off_anim_state, 0), mask=m)
    tl.store(anim_entered_ptr + e, tl.where(is_off, off_anim_entered, 0.0), mask=m)
    tl.store(anim_override_ptr + e, tl.where(is_off, off_anim_override, 0.0), mask=m)
    tl.store(anim_last_ps_ptr + e, tl.where(is_off, off_anim_last_ps, 0.0), mask=m)

    r_sec = tl.load(route_sec_ptr + e, mask=m, other=0)
    r_lap = tl.load(route_lap_ptr + e, mask=m, other=0)
    r_dist = tl.load(route_dist_ptr + e, mask=m, other=0.0).to(tl.float64)
    now_v = tl.load(now_ms_ptr + e, mask=m, other=0.0)
    st_v = tl.load(start_at_ptr + e, mask=m, other=0.0)

    px_cur = tl.load(pos_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64)
    py_cur = tl.load(pos_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64)
    pz_cur = tl.load(pos_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64)
    init_pot = _local_progress(px_cur, py_cur, pz_cur, r_sec, m,
                               gate_in_c, gate_in_n, gate_out_c, gate_out_n, progress_metres_ptr)

    gcap = tl.maximum(drift_max_gauge, 1.0)
    comm_cur = tl.load(n_pack_ptr + 3 * stride_env + e, mask=m, other=0.0)
    pend_cur = tl.load(n_pack_ptr + 2 * stride_env + e, mask=m, other=0.0)
    bg_init = tl.minimum(1.0, div(tl.minimum(gcap, add(comm_cur, pend_cur)), gcap).to(tl.float64))
    nb_init = tl.load(nitro_ptr + e, mask=m, other=0)
    ps_init = tl.load(n_pack_ptr + 35 * stride_env + e, mask=m, other=0.0)
    ex_init = tl.load(f_pack_ptr + 6 * stride_env + e, mask=m, other=0.0) != 0.0

    tl.store(rl_sec_ptr + e, r_sec, mask=m)
    tl.store(rl_base_ptr + e, 0.0, mask=m)
    tl.store(potential_ptr + e, init_pot, mask=m)
    tl.store(start_pot_ptr + e, init_pot, mask=m)
    tl.store(best_pot_ptr + e, init_pot, mask=m)
    tl.store(best_step_ptr + e, 0, mask=m)
    tl.store(progress_ptr + e, 0.0, mask=m)
    tl.store(steps_ptr + e, 0, mask=m)
    tl.store(wall_flag_ptr + e, 0, mask=m)
    for pi in tl.static_range(5):
        tl.store(prev_ptr + e * 5 + pi, 0.0, mask=m)
    tl.store(race_ms_ptr + e, 0.0, mask=m)
    tl.store(charger_exp_ptr + e, 0.0, mask=m)
    tl.store(gauge_prev_ptr + e, bg_init, mask=m)
    tl.store(boosters_prev_ptr + e, nb_init, mask=m)
    tl.store(mini_prev_ptr + e, tl.where(ps_init == 2.0, 1, 0), mask=m)
    tl.store(ex_active_ptr + e, tl.where(ex_init, 1, 0), mask=m)
    tl.store(ex_win_ptr + e, 0, mask=m)
    tl.store(ex_cd_ptr + e, 0, mask=m)
    tl.store(ex_start_ptr + e, 0.0, mask=m)
    tl.store(ex_peak_ptr + e, 0.0, mask=m)
    tl.store(shortcut_bonus_ptr + e, 0.0, mask=m)
    tl.store(shortcut_base_lap_ptr + e, r_lap, mask=m)
    si_loop = 0
    while si_loop < n_sections:
        tl.store(shortcut_awarded_ptr + e * n_sections + si_loop, 0, mask=m)
        si_loop += 1
    tl.store(last_route_dist_ptr + e, r_dist, mask=m)
    tl.store(last_race_ms_ptr + e, now_v - st_v, mask=m)
    tl.store(ksv_anc_ms_ptr + e, float("nan"), mask=m)
    tl.store(ksv_anc_race_ptr + e, float("nan"), mask=m)
    tl.store(rescues_ptr + e, 0, mask=m)
    tl.store(best_dist_ptr + e, r_dist, mask=m)
    tl.store(rescue_grace_ptr + e, 0, mask=m)
    tl.store(guard_lap_ptr + e, r_lap, mask=m)
    tl.store(creep_step_ptr + e, 0, mask=m)
    tl.store(creep_prog_ptr + e, 0.0, mask=m)
    tl.store(missing_gnd_ptr + e, 0, mask=m)
    tl.store(low_spd_at_ptr + e, 0.0, mask=m)


@triton.jit
def assign_shared_rng_kernel(
    reset_mask_ptr, HAS_MASK: tl.constexpr,
    shared_state_ptr, out_env_rng_ptr,
    FORCE_MODE: tl.constexpr, official_prob,
    n_starts, PINNED: tl.constexpr, HAS_SC_PRACTICE: tl.constexpr, shortcut_practice,
    FINISH_AWARE: tl.constexpr, FLYING_START: tl.constexpr,
    envs,
):
    """Pre-slice a single sequential Mulberry32 stream across envs 0..envs-1 on GPU."""
    s = tl.load(shared_state_ptr + 0)
    true_b = tl.zeros((), tl.int32) == 0
    i = tl.zeros((), tl.int32)
    while i < envs:
        do_r = true_b
        if HAS_MASK:
            do_r = tl.load(reset_mask_ptr + i) != 0
        if do_r:
            tl.store(out_env_rng_ptr + i, s)
            if FORCE_MODE == 1:
                is_off = true_b
            elif FORCE_MODE == 2:
                is_off = (tl.zeros((), tl.int32) + n_starts) == 0
            else:
                has_st = (tl.zeros((), tl.int32) + n_starts) > 0
                s_n, r0 = _mulberry32_next(s)
                s = tl.where(has_st, s_n, s)
                is_off = (~has_st) | (r0 < official_prob)
            if not is_off:
                if (not PINNED) and HAS_SC_PRACTICE:
                    s, r_sc = _mulberry32_next(s)
                s, _ = _mulberry32_next(s)
                s, _ = _mulberry32_next(s)
                s, _ = _mulberry32_next(s)
                if FINISH_AWARE:
                    s, _ = _mulberry32_next(s)
                if FLYING_START:
                    s, _ = _mulberry32_next(s)
                    s, _ = _mulberry32_next(s)
                    s, _ = _mulberry32_next(s)
        i += 1
    tl.store(shared_state_ptr + 0, s)


@triton.jit
def snapshot_v2_before_kernel(
    pos_ptr, pos_lo_ptr, potential_ptr,
    n_pack_ptr, stride_env, obs_ptr, obs_stride,
    out_pos0_ptr, out_pot0_ptr, out_ps0_ptr, out_b50_0_ptr, out_acc0_ptr, out_dr0_ptr,
    out_t03_0_ptr, out_g0_0_ptr, out_g1_0_ptr,
    envs, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    px = tl.load(pos_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64)
    py = tl.load(pos_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64)
    pz = tl.load(pos_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64)
    pot0 = tl.load(potential_ptr + e, mask=m, other=0.0)
    ps0 = tl.load(n_pack_ptr + 35 * stride_env + e, mask=m, other=0.0)
    b50_0 = tl.load(n_pack_ptr + 34 * stride_env + e, mask=m, other=0.0)
    acc0 = tl.load(obs_ptr + e * obs_stride + 28, mask=m, other=1.0)
    dr_b = tl.load(obs_ptr + e * obs_stride + 7, mask=m, other=0.0) > 0.5
    st_win_b = tl.load(obs_ptr + e * obs_stride + 26, mask=m, other=0.0) > 0.5
    dr0 = tl.where(dr_b, 1, 0) | tl.where(st_win_b, 2, 0)
    has160 = m & (obs_stride >= 160)
    t03_0 = tl.load(obs_ptr + e * obs_stride + 153, mask=has160, other=1.0)
    g0_0 = tl.load(obs_ptr + e * obs_stride + 149, mask=has160, other=0.0)
    g1_0 = tl.load(obs_ptr + e * obs_stride + 150, mask=has160, other=0.0)
    tl.store(out_pos0_ptr + e * 3 + 0, px, mask=m)
    tl.store(out_pos0_ptr + e * 3 + 1, py, mask=m)
    tl.store(out_pos0_ptr + e * 3 + 2, pz, mask=m)
    tl.store(out_pot0_ptr + e, pot0, mask=m)
    tl.store(out_ps0_ptr + e, ps0, mask=m)
    tl.store(out_b50_0_ptr + e, b50_0, mask=m)
    tl.store(out_acc0_ptr + e, acc0, mask=m)
    tl.store(out_dr0_ptr + e, dr0, mask=m)
    tl.store(out_t03_0_ptr + e, t03_0, mask=m)
    tl.store(out_g0_0_ptr + e, g0_0, mask=m)
    tl.store(out_g1_0_ptr + e, g1_0, mask=m)


@triton.jit
def v2_shaping_kernel(
    pos0_ptr, pot0_ptr, ps0_ptr, b50_0_ptr, acc0_ptr, dr0_ptr, t03_0_ptr, g0_0_ptr, g1_0_ptr, rl_sec_ptr,
    pos_ptr, pos_lo_ptr, potential_ptr, dec_rescued_ptr,
    obs_ptr, obs_stride, nitro_ptr,
    n_pack_ptr, stride_env, tail_ptr, rew_f64_ptr,
    repeat, tick_ms, slot_cap,
    arc_waste_penalty, drift_overflow_penalty, nitro_idle_penalty, mini_boost_reward,
    envs, REVERSE_START: tl.constexpr = False, BLOCK: tl.constexpr = 128,
):
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    if tl.max(m.to(tl.int32), axis=0) == 0:
        return

    repeat_f64 = tl.zeros((), tl.float64) + repeat
    tick_sec = (tl.zeros((), tl.float64) + tick_ms) * 0.001
    dt_sec = repeat_f64 * tick_sec
    delta_rew = tl.zeros((BLOCK,), tl.float64)

    if arc_waste_penalty != 0.0:
        rescued = tl.load(dec_rescued_ptr + e, mask=m, other=0)
        bx = tl.load(pos0_ptr + e * 3 + 0, mask=m, other=0.0)
        by = tl.load(pos0_ptr + e * 3 + 1, mask=m, other=0.0)
        bz = tl.load(pos0_ptr + e * 3 + 2, mask=m, other=0.0)
        p1x = tl.load(pos_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 0, mask=m, other=0.0).to(tl.float64)
        p1y = tl.load(pos_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 1, mask=m, other=0.0).to(tl.float64)
        p1z = tl.load(pos_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e * 3 + 2, mask=m, other=0.0).to(tl.float64)
        dx = p1x - bx
        dy = p1y - by
        dz = p1z - bz
        ds3d = libdevice.sqrt(dx * dx + dy * dy + dz * dz)
        pot0 = tl.load(pot0_ptr + e, mask=m, other=0.0)
        pot1 = tl.load(potential_ptr + e, mask=m, other=0.0)
        dpot = pot1 - pot0
        ok_arc = (rescued == 0) & (tl.abs(dpot) < (dt_sec * 120.0))
        clamp_m = 1.5 * repeat_f64 * (tick_sec / 0.016)
        arc_ex = tl.maximum(-clamp_m, tl.minimum(clamp_m, ds3d - dpot))
        sec_arc = tl.load(rl_sec_ptr + e, mask=m, other=0)
        in_key_arc = ((sec_arc >= 18) & (sec_arc <= 22)) | ((sec_arc >= 8) & (sec_arc <= 12)) | ((sec_arc >= 38) & (sec_arc <= 59))
        arc_mul = tl.where(arc_ex > 0.0, tl.where(in_key_arc, 3.2, 2.2), 1.0)
        delta_rew = tl.where(ok_arc, delta_rew - REWARD_PER_M * arc_waste_penalty * arc_mul * arc_ex, delta_rew)

    if drift_overflow_penalty != 0.0:
        drifting = tl.load(obs_ptr + e * obs_stride + 7, mask=m, other=0.0) > 0.5
        ps0_d = tl.load(ps0_ptr + e, mask=m, other=0.0)
        nitro = tl.load(nitro_ptr + e, mask=m, other=0)
        bg = tl.load(obs_ptr + e * obs_stride + 11, mask=m, other=0.0).to(tl.float64)
        slip_abs = tl.abs(tl.load(obs_ptr + e * obs_stride + 10, mask=m, other=0.0).to(tl.float64))
        dr_elapsed = tl.load(n_pack_ptr + 1 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        sec_dr = tl.load(rl_sec_ptr + e, mask=m, other=0)
        # Pre-step obs[153] matches kartrl.ts:533 (read before observe() at kartrl.ts:696).
        t03_abs = tl.abs(tl.load(t03_0_ptr + e, mask=m, other=1.0).to(tl.float64))
        prev_st_d = tl.abs(tl.load(obs_ptr + e * obs_stride + 27, mask=m, other=0.0).to(tl.float64))
        active_kuaila = (prev_st_d > 1.5) & drifting & (dr_elapsed <= 0.28)
        is_str_sec = (t03_abs < 0.085) | (sec_dr == 32) | (sec_dr == 33) | (sec_dr == 1) | (sec_dr == 2)
        str_drag = tl.where(is_str_sec & (~active_kuaila) & (dr_elapsed > 0.185), tl.minimum(3.2, 1.2 + 4.5 * (dr_elapsed - 0.185)), 0.0)
        sat = tl.where((nitro >= slot_cap) & (bg >= 0.85), 1.0, 0.0)
        over_dual = tl.where((ps0_d == 10.0) & (nitro >= slot_cap) & (bg >= 0.55), 0.9, 0.0)
        drag_w = tl.where((~active_kuaila) & (dr_elapsed > 0.24) & (slip_abs < 0.85), 0.95, 0.0)
        pen_f = tl.maximum(tl.maximum(sat, over_dual), tl.maximum(drag_w, str_drag))
        delta_rew = tl.where(
            drifting & (pen_f > 0.0),
            delta_rew - REWARD_PER_M * drift_overflow_penalty * 16.0 * dt_sec * pen_f,
            delta_rew,
        )

    if nitro_idle_penalty != 0.0:
        ps = tl.load(n_pack_ptr + 35 * stride_env + e, mask=m, other=0.0)
        ps0 = tl.load(ps0_ptr + e, mask=m, other=0.0)
        b50_0 = tl.load(b50_0_ptr + e, mask=m, other=0.0)
        acc0 = tl.load(acc0_ptr + e, mask=m, other=1.0)
        dr0_bits = tl.load(dr0_ptr + e, mask=m, other=0)
        dr0 = (dr0_bits & 1) != 0
        st_win_0 = (dr0_bits & 2) != 0
        rl_sec = tl.load(rl_sec_ptr + e, mask=m, other=0)
        nitro = tl.load(nitro_ptr + e, mask=m, other=0)
        bg_now = tl.load(obs_ptr + e * obs_stride + 11, mask=m, other=0.0).to(tl.float64)
        dr_now = tl.load(obs_ptr + e * obs_stride + 7, mask=m, other=0.0) > 0.5
        spd = tl.load(n_pack_ptr + 57 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        cur_acc = tl.load(obs_ptr + e * obs_stride + 28, mask=m, other=1.0)

        idle = (ps == 0.0) & (nitro >= 1) & (spd > 130.0)
        delta_rew = tl.where(idle, delta_rew - REWARD_PER_M * nitro_idle_penalty * 18.0 * dt_sec, delta_rew)

        # V10.3 All-8-Problems Shaping: No-Shift L+R lock penalty, ps=2 2.18x + Exceed 1.55x resonance, <202 Double-Exceed & S15 Pre-Uphill Exceed!
        prev_st_v = tl.abs(tl.load(obs_ptr + e * obs_stride + 27, mask=m, other=0.0).to(tl.float64))
        prev_dr_v = tl.load(obs_ptr + e * obs_stride + 29, mask=m, other=0.0).to(tl.float64)
        no_shift_lr = (prev_st_v > 1.5) & (prev_dr_v < 0.5) & (~dr_now)
        delta_rew = tl.where(no_shift_lr, delta_rew - REWARD_PER_M * 3.2 * dt_sec, delta_rew)

        b44 = tl.load(n_pack_ptr + 33 * stride_env + e, mask=m, other=0.0).to(tl.float64)
        ex_on = tl.load(obs_ptr + e * obs_stride + 21, mask=m, other=0.0) > 0.5
        slip_now = tl.abs(tl.load(obs_ptr + e * obs_stride + 10, mask=m, other=0.0).to(tl.float64))
        spd_scale = tl.minimum(1.35, tl.maximum(0.0, spd / 270.0))
        eff_s2 = (ps == 2.0) & (slip_now <= 1.08)
        s2_mul = tl.where(ex_on, 1.55, 1.0)
        dual_enter = (ps == 10.0) & (ps0 != 10.0)
        dual_sustain = ps == 10.0
        wc_link = (ps0 == 2.0) & ((ps == 3.0) | (ps == 4.0)) & (b44 <= 0.14)
        clean_s2_start = eff_s2 & (ps0 == 0.0) & (b50_0 > 0.0)
        delta_rew = tl.where(eff_s2, delta_rew + REWARD_PER_M * 7.5 * s2_mul * spd_scale * dt_sec, delta_rew)
        delta_rew = tl.where(dual_enter, delta_rew + REWARD_PER_M * 2.5, delta_rew)
        delta_rew = tl.where(dual_sustain, delta_rew + REWARD_PER_M * 6.5 * spd_scale * dt_sec, delta_rew)
        delta_rew = tl.where(ex_on & (slip_now <= 1.02) & (spd > 290.0), delta_rew + REWARD_PER_M * 0.45 * (spd - 290.0) * dt_sec, delta_rew)
        delta_rew = tl.where(ex_on & (slip_now <= 1.02) & (spd > 150.0) & (spd < 202.0), delta_rew + REWARD_PER_M * 5.5 * dt_sec, delta_rew)
        # Pre-step obs[149..150] matches kartrl.ts:569 (read before observe() at kartrl.ts:696).
        g0_v = tl.load(g0_0_ptr + e, mask=m, other=0.0).to(tl.float64)
        g1_v = tl.load(g1_0_ptr + e, mask=m, other=0.0).to(tl.float64)
        delta_rew = tl.where(ex_on & (slip_now <= 1.02) & (g1_v > 0.35) & (g0_v < 0.25), delta_rew + REWARD_PER_M * 4.5 * dt_sec, delta_rew)
        delta_rew = tl.where(wc_link, delta_rew + REWARD_PER_M * 2.0, delta_rew)
        delta_rew = tl.where(clean_s2_start, delta_rew + REWARD_PER_M * 0.8, delta_rew)

        if not REVERSE_START:
            # V8/V15: cur_acc == 0.0 means accel==0 (0ms UP_RETAP pulse). Exempt valid t<=12 96ms start-boost retaps!
            pulsed_up = tl.abs(cur_acc) < 0.25
            valid_start_retap = st_win_0 & ((ps0 == 0.0) | (ps0 == 1.0))
            bad_pulse = pulsed_up & (b50_0 <= 0.0) & (~wc_link) & (~valid_start_retap)
            was_boosting = (ps0 == 2.0) | (ps0 == 3.0) | (ps0 == 4.0) | (ps0 == 10.0)
            killed_boost = bad_pulse & was_boosting
            idle_spam = bad_pulse & (~was_boosting) & (spd > 40.0)
            delta_rew = tl.where(killed_boost, delta_rew - REWARD_PER_M * nitro_idle_penalty * 4.5, delta_rew)
            delta_rew = tl.where(idle_spam, delta_rew - REWARD_PER_M * nitro_idle_penalty * 0.45, delta_rew)

    cur_r = tl.load(rew_f64_ptr + e, mask=m, other=0.0)
    tl.store(rew_f64_ptr + e, cur_r + delta_rew, mask=m)
    tl.store(tail_ptr + e * 6 + 0, (cur_r + delta_rew).to(tl.float32), mask=m)


@triton.jit
def decode_want_keys_kernel(
    want_keys_ptr,
    decoded_ptr,
    sec_before_ptr,
    rl_sec_ptr,
    act_active_ptr,
    ended_ptr,
    dec_wall_ptr,
    dec_rescued_ptr,
    dec_nitro_grants_ptr,
    envs,
    BLOCK: tl.constexpr,
    active_mask_ptr=None,
    HAS_ACTIVE_MASK: tl.constexpr = False,
):
    """Fused 1-kernel decode of (envs, 7) want_keys -> (envs, 5) decoded + per-step reset flags.

    ``HAS_ACTIVE_MASK`` (V19.3): ``act_active[e] = (active_mask[e] != 0)`` instead of 1, so
    ``frame_begin`` / physics substeps / ``frame_end_post`` / ``route_and_check`` all skip frozen envs.
    """
    e = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    base_wk = e * 7
    up = tl.load(want_keys_ptr + base_wk + 0, mask=m, other=0)
    dn = tl.load(want_keys_ptr + base_wk + 1, mask=m, other=0)
    lt = tl.load(want_keys_ptr + base_wk + 2, mask=m, other=0) != 0
    rt = tl.load(want_keys_ptr + base_wk + 3, mask=m, other=0) != 0
    dr = tl.load(want_keys_ptr + base_wk + 4, mask=m, other=0) != 0
    bs = tl.load(want_keys_ptr + base_wk + 5, mask=m, other=0)
    ex = tl.load(want_keys_ptr + base_wk + 6, mask=m, other=0)

    steer = tl.where(lt & rt, 3, tl.where(lt, 1, tl.where(rt, 2, 0)))
    accel = tl.where(dn != 0, 2, tl.where(up != 0, 1, 0))
    drift = tl.where(dr, 1, 0)
    boost = tl.where((bs == 1) | (bs == 2), 1, 0)
    exceed = tl.where((ex == 1) | (ex == 2), 1, 0)

    base_d = e * 5
    tl.store(decoded_ptr + base_d + 0, steer, mask=m)
    tl.store(decoded_ptr + base_d + 1, accel, mask=m)
    tl.store(decoded_ptr + base_d + 2, drift, mask=m)
    tl.store(decoded_ptr + base_d + 3, boost, mask=m)
    tl.store(decoded_ptr + base_d + 4, exceed, mask=m)

    sec = tl.load(rl_sec_ptr + e, mask=m, other=0)
    tl.store(sec_before_ptr + e, sec, mask=m)
    if HAS_ACTIVE_MASK:
        act_in = tl.load(active_mask_ptr + e, mask=m, other=0) != 0
        tl.store(act_active_ptr + e, tl.where(act_in, 1, 0), mask=m)
    else:
        tl.store(act_active_ptr + e, 1, mask=m)
    tl.store(ended_ptr + e, 0, mask=m)
    tl.store(dec_wall_ptr + e, 0, mask=m)
    tl.store(dec_rescued_ptr + e, 0, mask=m)
    tl.store(dec_nitro_grants_ptr + e, 0, mask=m)


@triton.jit
def stage_ordered_want_keys_kernel(events, lengths, held, ordered_held, ordered_valid, ordered_rescues, rescues, want, envs, EVENT_CAP: tl.constexpr, BLOCK: tl.constexpr):
    e = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    for col in tl.static_range(7):
        value = tl.load(held + e * 7 + col, mask=m, other=0)
        driver = tl.load(ordered_held + e * 7 + col, mask=m, other=0)
        valid_driver = tl.load(ordered_valid + e, mask=m, other=0) != 0
        valid_driver = valid_driver & (tl.load(ordered_rescues + e, mask=m, other=0) != tl.load(rescues + e, mask=m, other=0))
        value = tl.where(valid_driver, driver, value)
        was_up = value != 0
        released_up = tl.zeros((BLOCK,), tl.int1)
        retapped_up = tl.zeros((BLOCK,), tl.int1)
        if col == 0:
            action_for_col = 2
        elif col == 1:
            action_for_col = 3
        elif col == 2:
            action_for_col = 0
        elif col == 3:
            action_for_col = 1
        elif col == 4:
            action_for_col = 4
        elif col == 5:
            action_for_col = 5
        else:
            action_for_col = 8
        n = tl.load(lengths + e, mask=m, other=0)
        j = 0
        while j < tl.max(n, axis=0):
            valid = m & (j < n)
            off = (e * EVENT_CAP + j) * 2
            act = tl.load(events + off, mask=valid, other=-1)
            down = tl.load(events + off + 1, mask=valid, other=0)
            if col == 0:
                up_event = valid & (act == 2)
                released_up = released_up | (up_event & (down == 0) & was_up)
                retapped_up = retapped_up | (up_event & (down != 0) & released_up)
            value = tl.where(valid & (act == action_for_col), down, value)
            j += 1
        if col == 0:
            value = tl.where((value != 0) & retapped_up, 2, value)
        tl.store(want + e * 7 + col, value, mask=m)


@triton.jit
def ordered_decode_pulse_kernel(want, decoded, envs, BLOCK: tl.constexpr):
    e = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    pulse = tl.load(want + e * 7, mask=m, other=0) == 2
    tl.store(decoded + e * 5 + 1, 0, mask=m & pulse)


@triton.jit
def ordered_prev_steer_kernel(decoded, accumulator, prev, envs, BLOCK: tl.constexpr):
    e = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    both = tl.load(decoded + e * 5, mask=m, other=0) == 3
    raw = tl.load(accumulator + e * 10 + 7, mask=m, other=0)
    tl.store(prev + e * 5, -2.0 * raw.to(tl.float32), mask=m & both)


# ============================================================================
# V19.3 Fused Reactive Macro Kernel + Multi-Tick CUDA-Graph Helpers
# ============================================================================

V19_M_STRAIGHT = 0
V19_M_NUDGE_L = 1
V19_M_NUDGE_R = 2
V19_M_TAP_L = 3
V19_M_TAP_R = 4
V19_M_STEER_L = 5
V19_M_STEER_R = 6
V19_M_DRIFT_L = 7
V19_M_DRIFT_R = 8
V19_M_CUT_L = 9
V19_M_CUT_R = 10
V19_M_DRIFT_POP_L = 11
V19_M_DRIFT_POP_R = 12
V19_M_KUAILA_L_TIGHT = 13
V19_M_KUAILA_L_MID = 14
V19_M_KUAILA_L_WIDE = 15
V19_M_KUAILA_R_TIGHT = 16
V19_M_KUAILA_R_MID = 17
V19_M_KUAILA_R_WIDE = 18
V19_M_KUAILA_STRAIGHT = 19
V19_M_GATE_TRACK = 20
V19_M_SEED_HINT = 21
V19_M_SEED_KUAILA_RDOWN = 22
V19_M_SEED_RLINK = 23
V19_M_SEED_TRIM_L = 24
V19_M_SEED_TRIM_R = 25
V19_M_SEED_TRIM_S = 26
V19_M_CORNER_KUAILA_RLINK_L = 27
V19_M_CORNER_KUAILA_RLINK_R = 28
V19_NUM_MACROS = 29

V19_OV_KEEP = 0
V19_OV_NITRO = 1
V19_OV_EXCEED = 2
V19_OV_BOTH = 3

V19_MACRO_CFG_DIM = 10


@triton.jit
def _v19_slip_f32(n_pack_ptr, se64, e64, mask):
    """Bit-identical replica of ``obs[10]`` (clamped body slip) from raw VRAM ``n_pack[52/53]``."""
    fwd_spd = tl.load(n_pack_ptr + 52 * se64 + e64, mask=mask, other=0.0).to(tl.float64)
    lat_spd = tl.load(n_pack_ptr + 53 * se64 + e64, mask=mask, other=0.0).to(tl.float64)
    slip = libdevice.atan2(lat_spd, tl.abs(fwd_spd) + 1e-4)
    return tl.minimum(1.5, tl.maximum(-1.5, slip)).to(tl.float32), (fwd_spd / 60.0).to(tl.float32)


@triton.jit
def _v19_gate_feats(
    e64, mask, pos_ptr, pos_lo_ptr, fwd_ptr, right_ptr, rl_sec_ptr,
    gate_out_c_ptr, gate_out_n_ptr, next_sec_ptr,
):
    """Bit-identical replica of ``obs[34, 37, 39, 42, 47]`` (gate 0/1 lateral+heading, gate 2 heading).

    Computed directly from raw VRAM physics/route tensors (``pos + pos_lo``, horizontal unit
    ``forward``/``right``, ``rl_sec -> next_sec`` walk) exactly like ``_write_car_and_gate_obs``,
    so ``v19_macro_step_kernel`` works identically with ``solver_fast=True`` (stale ``obs_buf``).
    """
    px = tl.load(pos_ptr + e64 * 3 + 0, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e64 * 3 + 0, mask=mask, other=0.0).to(tl.float64)
    pz = tl.load(pos_ptr + e64 * 3 + 2, mask=mask, other=0.0).to(tl.float64) + tl.load(pos_lo_ptr + e64 * 3 + 2, mask=mask, other=0.0).to(tl.float64)
    fx0 = tl.load(fwd_ptr + e64 * 3 + 0, mask=mask, other=0.0).to(tl.float64)
    fz0 = tl.load(fwd_ptr + e64 * 3 + 2, mask=mask, other=0.0).to(tl.float64)
    fh = libdevice.hypot(fx0, fz0)
    fh = tl.where(fh == 0.0, 1.0, fh)
    rx0 = tl.load(right_ptr + e64 * 3 + 0, mask=mask, other=0.0).to(tl.float64)
    rz0 = tl.load(right_ptr + e64 * 3 + 2, mask=mask, other=0.0).to(tl.float64)
    rh = libdevice.hypot(rx0, rz0)
    rh = tl.where(rh == 0.0, 1.0, rh)
    rx = rx0 / rh
    rz = rz0 / rh

    s0 = tl.load(rl_sec_ptr + e64, mask=mask, other=0)
    g0cx = tl.load(gate_out_c_ptr + s0 * 3 + 0, mask=mask, other=0.0).to(tl.float64)
    g0cz = tl.load(gate_out_c_ptr + s0 * 3 + 2, mask=mask, other=0.0).to(tl.float64)
    g0nx = tl.load(gate_out_n_ptr + s0 * 3 + 0, mask=mask, other=0.0).to(tl.float64)
    g0nz = tl.load(gate_out_n_ptr + s0 * 3 + 2, mask=mask, other=0.0).to(tl.float64)
    g0_lat = tl.minimum(4.0, tl.maximum(-4.0, ((g0cx - px) * rx + (g0cz - pz) * rz) / 100.0)).to(tl.float32)
    g0_hdg = (g0nx * rx + g0nz * rz).to(tl.float32)

    s1 = tl.load(next_sec_ptr + s0, mask=mask, other=0)
    g1cx = tl.load(gate_out_c_ptr + s1 * 3 + 0, mask=mask, other=0.0).to(tl.float64)
    g1cz = tl.load(gate_out_c_ptr + s1 * 3 + 2, mask=mask, other=0.0).to(tl.float64)
    g1nx = tl.load(gate_out_n_ptr + s1 * 3 + 0, mask=mask, other=0.0).to(tl.float64)
    g1nz = tl.load(gate_out_n_ptr + s1 * 3 + 2, mask=mask, other=0.0).to(tl.float64)
    g1_lat = tl.minimum(4.0, tl.maximum(-4.0, ((g1cx - px) * rx + (g1cz - pz) * rz) / 100.0)).to(tl.float32)
    g1_hdg = (g1nx * rx + g1nz * rz).to(tl.float32)

    s2 = tl.load(next_sec_ptr + s1, mask=mask, other=0)
    g2nx = tl.load(gate_out_n_ptr + s2 * 3 + 0, mask=mask, other=0.0).to(tl.float64)
    g2nz = tl.load(gate_out_n_ptr + s2 * 3 + 2, mask=mask, other=0.0).to(tl.float64)
    g2_hdg = (g2nx * rx + g2nz * rz).to(tl.float32)
    return g0_lat, g0_hdg, g1_lat, g1_hdg, g2_hdg


@triton.jit
def _v19_kuaila_drift_step(want, ddir_eff, held_lt, held_rt, both_held, can_flip, prev_rd_dir):
    """Mirror-symmetric #313 in-drift Kuaila steer controller (invoked only while drifting).

    - When both L and R are held (`both_held`), pulses `repeat_down` (`2`) ONLY on
      `can_flip & (want != 0) & (want != prev_rd_dir)`, holding `(1, 1)` otherwise.
    - When `~both_held`, NEVER releases a held steer key (releasing either kills `act_drift`),
      and transitions cleanly into `both_held` via `0 -> 1` on the opposite key (ZERO fake `2`).
    """
    fire_rd = both_held & can_flip & (want != 0) & (want != prev_rd_dir)
    bh_lt = tl.where(fire_rd & (want > 0), 2, 1)
    bh_rt = tl.where(fire_rd & (want < 0), 2, 1)

    nb_fire_l = (~both_held) & (want > 0) & (~held_lt) & ((~held_rt) | can_flip)
    nb_fire_r = (~both_held) & (want < 0) & (~held_rt) & ((~held_lt) | can_flip)
    neither = (~held_lt) & (~held_rt)
    nb_lt = tl.where(held_lt | nb_fire_l | (neither & (want == 0) & (ddir_eff > 0)), 1, 0)
    nb_rt = tl.where(held_rt | nb_fire_r | (neither & (want == 0) & (ddir_eff < 0)), 1, 0)

    out_lt = tl.where(both_held, bh_lt, nb_lt)
    out_rt = tl.where(both_held, bh_rt, nb_rt)
    did_upd = fire_rd | nb_fire_l | nb_fire_r
    upd_dir = tl.where(fire_rd, want, tl.where(nb_fire_l, 1, tl.where(nb_fire_r, -1, 0)))
    return out_lt, out_rt, did_upd, upd_dir


@triton.jit
def v19_macro_step_kernel(
    macro_cfg_ptr,
    active_ptr,
    n_pack_ptr,
    f_pack_ptr,
    stride_env,
    pos_ptr,
    pos_lo_ptr,
    fwd_ptr,
    right_ptr,
    rl_sec_ptr,
    gate_out_c_ptr,
    gate_out_n_ptr,
    next_sec_ptr,
    held_keys_ptr,
    drift_dir_ptr,
    nitro_ptr,
    slot_dis_ptr,
    route_dist_ptr,
    last_rdown_step_ptr,
    last_rdown_dir_ptr,
    meta_i32_ptr,
    fin_prog_ptr,
    seed_wk_k_ptr,
    want_keys_out_ptr,
    record_wk_ptr,
    pre_ps_ptr,
    min_exceed,
    step_i,
    k_total,
    envs,
    SLOTS: tl.constexpr,
    RECORD_WK: tl.constexpr,
    BLOCK: tl.constexpr,
    seed_shift_ptr=None,
    HAS_SEED_SHIFT: tl.constexpr = False,
    ang_vel_ptr=None,
    HAS_ANG_VEL: tl.constexpr = False,
):
    """Fused 1-launch Triton reactive macro step kernel (V19.3).

    Reads live GPU state in VRAM and writes canonical `#313` `(B, 7)` int32 `want_keys`
    (including closed-loop `L+R+Shift` `#313 repeat_down` slip control, `0%`-misfire
    `ps=2` `R-Link`, `0-tick` `dual_state == 8` legal dual-boost trigger, `88/96ms`
    start-retap, nitro/exceed overlays, and zero-waste finish burn), optionally
    recording `(K, B, 7)` uint8 `want_keys` into VRAM for lossless `0-ULP` export.

    ``macro_cfg`` `(B, 10)` float32 columns:
      0: macro_id (0..28; 22..26 are V20.2 Seed-Residual micro-macros, 27..28 are V20.5 Corner Kuaila+RLink L/R)
      1: target_slip (rad; >0 overrides LUT, <=0 uses macro_id default)
      2: rlink_en (>0.5 enables zero-misfire ps=2 R-Link)
      3: rlink_b44 (s; <=0 defaults to 0.045)
      4: dual_en (>0.5 enables 0-tick dual_state==8 legal dual-boost trigger)
      5: ov_cmd (0=KEEP, 1=NITRO, 2=EXCEED, 3=BOTH)
      6: k_period (int >=1; <=0 defaults to 2)
      7: start_retap_tick (int; >0 fires 0ms UP_RETAP on g_tick == start_retap_tick)
      8: seg_len (int; <=0 defaults to k_total)
      9: fin_burn_dist (m; >0 burns finish nitro/exceed within dist / dist+40m)

    ``meta_i32`` `(4,)` int32: `[base_tick, base_seg_step, has_seed, seed_k_len]`.

    V20.3 ``seed_shift``: optional ``(B,)`` int32 per-env progress-aligned offset into ``seed_wk_k``
    (``s_idx = clamp(step_i + seed_shift[e], 0, seed_k_len - 1)``; zero overhead when ``HAS_SEED_SHIFT=False``).

    V19.3 ``solver_fast``: every observation-derived feature (``obs[0]`` speed, ``obs[10]`` slip,
    ``obs[34/37/39/42/47]`` gate lat/heading) is recomputed bit-identically from raw VRAM
    physics/route tensors, so the kernel never reads (possibly stale) ``obs_buf``.
    """
    e = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    e64 = e.to(tl.int64)
    se64 = tl.full((), stride_env, tl.int64)

    g_tick = tl.load(meta_i32_ptr + 0) + step_i
    seg_step = tl.load(meta_i32_ptr + 1) + step_i
    has_seed = tl.load(meta_i32_ptr + 2) != 0
    seed_k_len = tl.maximum(1, tl.load(meta_i32_ptr + 3))
    fin_prog = tl.load(fin_prog_ptr + 0)

    active = (tl.load(active_ptr + e64, mask=m, other=0) != 0) & m

    cfg_base = e64 * 10
    raw_macro_id = tl.load(macro_cfg_ptr + cfg_base + 0, mask=m, other=0.0).to(tl.int32)
    # V20.2 Seed-Residual fallback when !has_seed: 22 -> 19 (KUAILA_STRAIGHT), 23..26 -> 0 (STRAIGHT)
    macro_id = tl.where(
        (~has_seed) & (raw_macro_id == 22),
        19,
        tl.where((~has_seed) & (raw_macro_id >= 23) & (raw_macro_id <= 26), 0, raw_macro_id),
    )
    cfg_slip = tl.load(macro_cfg_ptr + cfg_base + 1, mask=m, other=0.0)
    rlink_en = tl.load(macro_cfg_ptr + cfg_base + 2, mask=m, other=0.0) > 0.5
    cfg_b44 = tl.load(macro_cfg_ptr + cfg_base + 3, mask=m, other=0.0)
    rlink_b44 = tl.where(cfg_b44 > 0.0, cfg_b44, 0.045)
    dual_en = tl.load(macro_cfg_ptr + cfg_base + 4, mask=m, other=0.0) > 0.5
    ov_id = tl.load(macro_cfg_ptr + cfg_base + 5, mask=m, other=0.0).to(tl.int32)
    cfg_kp = tl.load(macro_cfg_ptr + cfg_base + 6, mask=m, other=0.0).to(tl.int32)
    k_period = tl.where(cfg_kp > 0, cfg_kp, 2)
    retap_tick = tl.load(macro_cfg_ptr + cfg_base + 7, mask=m, other=0.0).to(tl.int32)
    cfg_seg = tl.load(macro_cfg_ptr + cfg_base + 8, mask=m, other=0.0).to(tl.int32)
    seg_len = tl.where(cfg_seg > 0, cfg_seg, k_total)
    fin_burn_dist = tl.load(macro_cfg_ptr + cfg_base + 9, mask=m, other=0.0)

    # Read live GPU physics state directly in VRAM
    ps = tl.load(n_pack_ptr + 35 * se64 + e64, mask=m, other=0.0)
    state_rem = tl.load(n_pack_ptr + 36 * se64 + e64, mask=m, other=0.0)
    b44 = tl.load(n_pack_ptr + 33 * se64 + e64, mask=m, other=0.0)
    b50 = tl.load(n_pack_ptr + 34 * se64 + e64, mask=m, other=0.0)
    dual_st = tl.load(n_pack_ptr + 38 * se64 + e64, mask=m, other=0.0)
    inst_g = tl.load(n_pack_ptr + 7 * se64 + e64, mask=m, other=0.0)
    dr_dec = tl.load(n_pack_ptr + 30 * se64 + e64, mask=m, other=0.0)

    f0 = tl.load(f_pack_ptr + 0 * se64 + e64, mask=m, other=0.0)
    f1 = tl.load(f_pack_ptr + 1 * se64 + e64, mask=m, other=0.0)
    f2 = tl.load(f_pack_ptr + 2 * se64 + e64, mask=m, other=0.0)
    inst_act = tl.load(f_pack_ptr + 6 * se64 + e64, mask=m, other=0.0) != 0.0
    act_drift = f0 != 0.0
    trig_phase = f1 != 0.0
    one_drift = f2 != 0.0
    drifting = act_drift | one_drift | (dr_dec > 0.0)

    tl.store(pre_ps_ptr + e64, ps, mask=m)

    slip, obs_spd_n = _v19_slip_f32(n_pack_ptr, se64, e64, m)
    slip_abs = tl.abs(slip)
    if HAS_ANG_VEL:
        yaw_ay = tl.load(ang_vel_ptr + e64 * 3 + 1, mask=m, other=0.0).to(tl.float32)
    else:
        yaw_ay = tl.zeros((BLOCK,), tl.float32)
    # V20.9 RC-A: Physical signed slip direction (LEFT drift: slip < 0 -> +1; RIGHT drift: slip > 0 -> -1)
    slip_dir = tl.where(slip > 0.0, -1, 1)
    has_slip_dir = slip_abs > 0.12
    g0_lat = tl.zeros((BLOCK,), tl.float32)
    g0_hdg = tl.zeros((BLOCK,), tl.float32)
    g1_lat = tl.zeros((BLOCK,), tl.float32)
    g1_hdg = tl.zeros((BLOCK,), tl.float32)
    g2_hdg = tl.zeros((BLOCK,), tl.float32)
    # Gate features are only consumed by KUAILA_STRAIGHT (bias dir) and GATE_TRACK.
    need_g = m & ((macro_id == 19) | (macro_id == 20))
    if tl.max(need_g.to(tl.int32), axis=0) > 0:
        g0_lat, g0_hdg, g1_lat, g1_hdg, g2_hdg = _v19_gate_feats(
            e64, m, pos_ptr, pos_lo_ptr, fwd_ptr, right_ptr, rl_sec_ptr,
            gate_out_c_ptr, gate_out_n_ptr, next_sec_ptr,
        )

    nit_now = tl.load(nitro_ptr + e64, mask=m, other=0)
    slot_dis0 = tl.load(slot_dis_ptr + e64 * SLOTS + 0, mask=m, other=0) != 0
    slot_ok = (nit_now >= 1) & (~slot_dis0) & ((ps == 0.0) | (ps == 18.0))

    hk_base = e64 * 7
    held_up = tl.load(held_keys_ptr + hk_base + 0, mask=m, other=0) != 0
    held_lt = tl.load(held_keys_ptr + hk_base + 2, mask=m, other=0) != 0
    held_rt = tl.load(held_keys_ptr + hk_base + 3, mask=m, other=0) != 0
    held_dr = tl.load(held_keys_ptr + hk_base + 4, mask=m, other=0) != 0
    held_bs = tl.load(held_keys_ptr + hk_base + 5, mask=m, other=0) != 0
    held_ex = tl.load(held_keys_ptr + hk_base + 6, mask=m, other=0) != 0
    both_held = held_lt & held_rt

    rdist = tl.load(route_dist_ptr + e64, mask=m, other=0.0)
    rem_dist_m = tl.maximum(0.0, fin_prog - rdist)

    # 1) Pure-physics steering & drift macro decoding
    half_seg = tl.maximum(1, seg_len // 2)
    qtr_seg = tl.maximum(1, seg_len // 4)
    in_first_half = seg_step < half_seg
    in_first_qtr = seg_step < qtr_seg

    is_nudge_l = (macro_id == 1) & in_first_half
    is_nudge_r = (macro_id == 2) & in_first_half
    is_tap_l = (macro_id == 3) & in_first_qtr
    is_tap_r = (macro_id == 4) & in_first_qtr
    is_steer_l = macro_id == 5
    is_steer_r = macro_id == 6
    is_dr_l = (macro_id == 7) | ((macro_id == 11) & in_first_half)
    is_dr_r = (macro_id == 8) | ((macro_id == 12) & in_first_half)
    is_cut_l = (macro_id == 9) | ((macro_id == 12) & (~in_first_half))
    is_cut_r = (macro_id == 10) | ((macro_id == 11) & (~in_first_half))

    lt_val = tl.where(is_nudge_l | is_tap_l | is_steer_l | is_dr_l | is_cut_l, 1, 0)
    rt_val = tl.where(is_nudge_r | is_tap_r | is_steer_r | is_dr_r | is_cut_r, 1, 0)
    dr_val = tl.where(is_dr_l | is_dr_r, 1, 0)

    # 2) V20.9/V20.13 Signed-Slip + Yaw-Rate PD `#313` Kuaila (13,14,16,17,19) & `M_TOUPIA` One-Drift Glide (15,18)
    is_k_l = (macro_id >= 13) & (macro_id <= 15)
    is_k_r = (macro_id >= 16) & (macro_id <= 18)
    is_k_st = macro_id == 19
    is_k_any = is_k_l | is_k_r | is_k_st
    is_toupia = (macro_id == 15) | (macro_id == 18)

    def_slip = tl.where(
        (macro_id == 13) | (macro_id == 16),
        0.38,
        tl.where(
            (macro_id == 15) | (macro_id == 18),
            0.91,
            tl.where(macro_id == 19, 0.35, 0.46),
        ),
    )
    raw_slip = tl.where(cfg_slip > 0.0, cfg_slip, def_slip)
    target_slip = tl.minimum(0.98, tl.maximum(0.30, raw_slip))

    bias_dir = tl.where(
        is_k_l,
        1,
        tl.where(is_k_r, -1, tl.where((g0_lat + 0.5 * g0_hdg) >= 0.0, 1, -1)),
    )
    # RC-A: When |slip| > 0.12 rad, lock ctrl_dir to physical slip_dir (NEVER trust flipped ddir_env!)
    ddir_eff = tl.where(has_slip_dir, slip_dir, bias_dir)

    last_rd_step = tl.load(last_rdown_step_ptr + e64, mask=m, other=-100)
    last_rd_dir = tl.load(last_rdown_dir_ptr + e64, mask=m, other=0)
    can_flip = (g_tick - last_rd_step) >= k_period

    k_cd_f = ddir_eff.to(tl.float32)
    k_signed_slip = (-slip) * k_cd_f
    k_pred_slip = k_signed_slip + (0.16 * (yaw_ay * k_cd_f))
    k_too_wide = k_pred_slip > (target_slip + 0.025)
    k_too_tight = k_pred_slip < (target_slip - 0.025)
    k_want = tl.where(k_too_wide, -ddir_eff, tl.where(k_too_tight, ddir_eff, 0))
    alt_dir = tl.where(
        last_rd_dir != 0,
        -last_rd_dir,
        tl.where(held_lt & (~held_rt), -1, tl.where(held_rt & (~held_lt), 1, -ddir_eff)),
    )
    # RC-D: Forbid M_KUAILA_STRAIGHT (19) blind L2/R2 chatter when ~act_drift or pred_slip > 0.45!
    k_want = tl.where(is_k_st & act_drift & (k_want == 0) & (k_pred_slip <= 0.45), alt_dir, k_want)

    kd_lt, kd_rt, kd_upd, kd_dir = _v19_kuaila_drift_step(
        k_want, ddir_eff, held_lt, held_rt, both_held, can_flip, last_rd_dir,
    )
    # RC-B: When ~act_drift, NEVER press Shift=1 while dr_dec > 0, one_drift, too_wide, or opposite slip!
    k_block_ign = (dr_dec > 0.0) | one_drift | k_too_wide | (has_slip_dir & (slip_dir != bias_dir))
    k_ign_lt = tl.where(k_block_ign, tl.where(k_want > 0, 1, 0), tl.where(bias_dir > 0, 1, 0))
    k_ign_rt = tl.where(k_block_ign, tl.where(k_want < 0, 1, 0), tl.where(bias_dir < 0, 1, 0))
    k_ign_dr = tl.where(k_block_ign, 0, tl.where(held_dr, 0, 1))

    # V20.13 Upgrade A: M_TOUPIA_L/R (15/18) unlocks 2.139x C_ESCAPE_FORCE `one_drift` (Shift=0, |slip| > 50.2 deg)
    # Early-release PD (`tp_pred = signed_slip + 0.20*yaw_signed`) releases Shift before ay overshoots past 60 deg!
    tp_target = tl.maximum(0.88, target_slip)
    tp_pred = k_signed_slip + (0.20 * (yaw_ay * k_cd_f))
    tp_glide = is_toupia & (one_drift | (k_signed_slip >= 0.89) | ((act_drift | (dr_dec > 0.0)) & (~trig_phase) & (tp_pred >= tp_target)))
    tp_too_wide = (tp_pred > (tp_target + 0.02)) | (k_signed_slip > 0.96)
    tp_too_tight = (tp_pred < (tp_target - 0.02)) & (k_signed_slip < 0.90)
    tp_want = tl.where(tp_too_wide, -ddir_eff, tl.where(tp_too_tight, ddir_eff, 0))
    tp_glide_lt = tl.where(tp_want > 0, 1, 0)
    tp_glide_rt = tl.where(tp_want < 0, 1, 0)
    tp_kick_lt = tl.where(bias_dir > 0, 1, 0)
    tp_kick_rt = tl.where(bias_dir < 0, 1, 0)
    tp_lt = tl.where(tp_glide, tp_glide_lt, tl.where(act_drift, tp_kick_lt, k_ign_lt))
    tp_rt = tl.where(tp_glide, tp_glide_rt, tl.where(act_drift, tp_kick_rt, k_ign_rt))
    tp_dr = tl.where(tp_glide, 0, tl.where(act_drift, 1, k_ign_dr))

    k_out_lt = tl.where(is_toupia, tp_lt, tl.where(act_drift, kd_lt, k_ign_lt))
    k_out_rt = tl.where(is_toupia, tp_rt, tl.where(act_drift, kd_rt, k_ign_rt))
    k_out_dr = tl.where(is_toupia, tp_dr, tl.where(act_drift, 1, k_ign_dr))

    lt_val = tl.where(is_k_any, k_out_lt, lt_val)
    rt_val = tl.where(is_k_any, k_out_rt, rt_val)
    dr_val = tl.where(is_k_any, k_out_dr, dr_val)

    did_k_rd = active & is_k_any & (~is_toupia) & act_drift & kd_upd
    new_rd_step = tl.where(did_k_rd, g_tick, last_rd_step)
    new_rd_dir = tl.where(did_k_rd, kd_dir, tl.where(~act_drift, 0, last_rd_dir))

    # 3) Map-agnostic onboard Gate-Tracking macro (`M_GATE_TRACK == 20`) with inside-apex bias & PD `#313` Kuaila
    is_gt = macro_id == 20
    turn_curve = g0_hdg + 0.75 * g1_hdg + 0.45 * g2_hdg
    # V20.13b Upgrade B: Safe inside-apex racing line bias (+/-5.5m, strictly < 6.26m narrowest net half-width!)
    lat_bias = tl.minimum(0.055, tl.maximum(-0.055, 0.05 * turn_curve))
    u_gate = 2.6 * (g0_lat + lat_bias) + 1.8 * g0_hdg + 1.1 * (g1_lat + lat_bias) + 0.85 * g1_hdg
    gt_turn_dir = tl.where(turn_curve >= 0.0, 1, -1)
    gt_start_dr = (
        is_gt & (~act_drift) & (dr_dec <= 0.0) & (~one_drift)
        & (tl.abs(turn_curve) > 0.44) & (obs_spd_n > 0.55)
        & ((~has_slip_dir) | (slip_dir == gt_turn_dir))
    )
    gt_keep_dr = is_gt & act_drift & (tl.abs(turn_curve) > 0.22) & (slip_abs < 0.92)
    gt_ddir = tl.where(has_slip_dir, slip_dir, gt_turn_dir)
    gt_cd_f = gt_ddir.to(tl.float32)
    gt_pred_slip = ((-slip) * gt_cd_f) + (0.16 * (yaw_ay * gt_cd_f))
    gt_too_wide = gt_pred_slip > (target_slip + 0.025)
    gt_too_tight = gt_pred_slip < (target_slip - 0.025)
    gt_want = tl.where(gt_too_wide, -gt_ddir, tl.where(gt_too_tight, gt_ddir, 0))
    gk_lt, gk_rt, gk_upd, gk_dir = _v19_kuaila_drift_step(
        gt_want, gt_ddir, held_lt, held_rt, both_held, can_flip, last_rd_dir,
    )

    gt_lt = tl.where(
        gt_start_dr,
        tl.where(turn_curve > 0.0, 1, 0),
        tl.where(gt_keep_dr, gk_lt, tl.where(u_gate > 0.065, 1, 0)),
    )
    gt_rt = tl.where(
        gt_start_dr,
        tl.where(turn_curve < 0.0, 1, 0),
        tl.where(gt_keep_dr, gk_rt, tl.where(u_gate < -0.065, 1, 0)),
    )
    gt_dr_v = tl.where(gt_start_dr, tl.where(held_dr, 0, 1), tl.where(gt_keep_dr, 1, 0))
    lt_val = tl.where(is_gt, gt_lt, lt_val)
    rt_val = tl.where(is_gt, gt_rt, rt_val)
    dr_val = tl.where(is_gt, gt_dr_v, dr_val)

    did_gt_rd = active & gt_keep_dr & gk_upd
    new_rd_step = tl.where(did_gt_rd, g_tick, new_rd_step)
    new_rd_dir = tl.where(did_gt_rd, gk_dir, new_rd_dir)

    # 3b) V20.9/V20.13 Atomic Fast-Apex Corner Composite Macros: `27=M_CORNER_KUAILA_RLINK_L`, `28=M_CORNER_KUAILA_RLINK_R`
    # When `target_slip >= 0.88`, upgrades smoothly to TouPia `one_drift` glide + clean `ck_tail` exit into `b50 -> ps=2`!
    is_ck_l = macro_id == 27
    is_ck_r = macro_id == 28
    is_ck = is_ck_l | is_ck_r
    c_dir = tl.where(is_ck_l, 1, -1)
    # RC-D: Hold Shift for 28t on 40t exit mode (past 25t trigger_phase!) & release final 12t for escape thrust + b50 -> ps=2!
    ck_tail = tl.where(seg_len >= 24, 12, tl.where(seg_len >= 12, 6, 4))
    ck_exit = is_ck & (((seg_len >= 6) & (seg_step >= (seg_len - ck_tail))) | ((~act_drift) & (b50 > 0.0)))
    ck_is_tp = target_slip >= 0.88
    ck_hold_dr = is_ck & (~ck_exit) & (~ck_is_tp) & act_drift
    ck_ddir = tl.where(has_slip_dir, slip_dir, c_dir)
    ck_cd_f = ck_ddir.to(tl.float32)
    ck_signed_slip = (-slip) * ck_cd_f
    ck_pred_slip = ck_signed_slip + (0.16 * (yaw_ay * ck_cd_f))
    ck_too_wide = ck_pred_slip > (target_slip + 0.025)
    ck_too_tight = ck_pred_slip < (target_slip - 0.025)
    ck_want = tl.where(ck_too_wide, -ck_ddir, tl.where(ck_too_tight, ck_ddir, 0))
    ck_k_lt, ck_k_rt, ck_upd, ck_dir = _v19_kuaila_drift_step(
        ck_want, ck_ddir, held_lt, held_rt, both_held, can_flip, last_rd_dir,
    )
    ck_block_ign = (dr_dec > 0.0) | one_drift | ck_too_wide | (has_slip_dir & (slip_dir != c_dir))
    ck_exit_cs = drifting & (ck_pred_slip > 0.28)
    ck_ign_lt = tl.where(ck_block_ign, tl.where(ck_want > 0, 1, 0), tl.where(c_dir > 0, 1, 0))
    ck_ign_rt = tl.where(ck_block_ign, tl.where(ck_want < 0, 1, 0), tl.where(c_dir < 0, 1, 0))
    ck_ign_dr = tl.where(ck_block_ign, 0, tl.where(held_dr, 0, 1))

    ck_tp_pred = ck_signed_slip + (0.20 * (yaw_ay * ck_cd_f))
    ck_tp_glide = ck_is_tp & (one_drift | (ck_signed_slip >= 0.89) | ((act_drift | (dr_dec > 0.0)) & (~trig_phase) & (ck_tp_pred >= target_slip)))
    ck_tp_wide = (ck_tp_pred > (target_slip + 0.02)) | (ck_signed_slip > 0.96)
    ck_tp_tight = (ck_tp_pred < (target_slip - 0.02)) & (ck_signed_slip < 0.90)
    ck_tp_want = tl.where(ck_tp_wide, -ck_ddir, tl.where(ck_tp_tight, ck_ddir, 0))
    ck_tp_lt = tl.where(ck_tp_glide, tl.where(ck_tp_want > 0, 1, 0), tl.where(act_drift, tl.where(c_dir > 0, 1, 0), ck_ign_lt))
    ck_tp_rt = tl.where(ck_tp_glide, tl.where(ck_tp_want < 0, 1, 0), tl.where(act_drift, tl.where(c_dir < 0, 1, 0), ck_ign_rt))
    ck_tp_dr = tl.where(ck_tp_glide, 0, tl.where(act_drift, 1, ck_ign_dr))

    ck_run_lt = tl.where(ck_is_tp, ck_tp_lt, tl.where(act_drift, ck_k_lt, ck_ign_lt))
    ck_run_rt = tl.where(ck_is_tp, ck_tp_rt, tl.where(act_drift, ck_k_rt, ck_ign_rt))
    ck_run_dr = tl.where(ck_is_tp, ck_tp_dr, tl.where(act_drift, 1, ck_ign_dr))

    ck_lt = tl.where(
        ck_exit,
        tl.where(ck_exit_cs & (ck_ddir < 0), 1, 0),
        ck_run_lt,
    )
    ck_rt = tl.where(
        ck_exit,
        tl.where(ck_exit_cs & (ck_ddir > 0), 1, 0),
        ck_run_rt,
    )
    ck_dr_v = tl.where(ck_exit, 0, ck_run_dr)
    lt_val = tl.where(is_ck, ck_lt, lt_val)
    rt_val = tl.where(is_ck, ck_rt, rt_val)
    dr_val = tl.where(is_ck, ck_dr_v, dr_val)

    did_ck_rd = active & ck_hold_dr & ck_upd
    new_rd_step = tl.where(did_ck_rd, g_tick, new_rd_step)
    new_rd_dir = tl.where(did_ck_rd, ck_dir, new_rd_dir)

    # Assemble base want_keys
    wk0 = tl.full((BLOCK,), 1, tl.int32)
    wk1 = tl.zeros((BLOCK,), tl.int32)
    wk2 = lt_val
    wk3 = rt_val
    wk4 = dr_val
    wk5 = tl.zeros((BLOCK,), tl.int32)
    wk6 = tl.zeros((BLOCK,), tl.int32)

    # 4) Optional Scheme-A Own-PB `SEED_HINT` (21) & V20.2 Seed-Residual Micro-Macros (22..26)
    # V20.3 per-env progress-aligned seed_shift: s_idx = clamp(step_i + shift, 0, seed_k_len - 1)
    if HAS_SEED_SHIFT:
        sh_i = tl.load(seed_shift_ptr + e64, mask=m, other=0)
        s_idx = tl.minimum(seed_k_len - 1, tl.maximum(0, step_i + sh_i)).to(tl.int64)
        seed_off = s_idx * 7
        s0 = tl.load(seed_wk_k_ptr + seed_off + 0, mask=m, other=0)
        s1 = tl.load(seed_wk_k_ptr + seed_off + 1, mask=m, other=0)
        s2 = tl.load(seed_wk_k_ptr + seed_off + 2, mask=m, other=0)
        s3 = tl.load(seed_wk_k_ptr + seed_off + 3, mask=m, other=0)
        s4 = tl.load(seed_wk_k_ptr + seed_off + 4, mask=m, other=0)
        s5 = tl.load(seed_wk_k_ptr + seed_off + 5, mask=m, other=0)
        s6 = tl.load(seed_wk_k_ptr + seed_off + 6, mask=m, other=0)
    else:
        s_idx = tl.minimum(seed_k_len - 1, tl.maximum(0, step_i))
        seed_off = s_idx * 7
        s0 = tl.load(seed_wk_k_ptr + seed_off + 0)
        s1 = tl.load(seed_wk_k_ptr + seed_off + 1)
        s2 = tl.load(seed_wk_k_ptr + seed_off + 2)
        s3 = tl.load(seed_wk_k_ptr + seed_off + 3)
        s4 = tl.load(seed_wk_k_ptr + seed_off + 4)
        s5 = tl.load(seed_wk_k_ptr + seed_off + 5)
        s6 = tl.load(seed_wk_k_ptr + seed_off + 6)

    is_sh = (macro_id == 21) & has_seed
    is_sres = (macro_id >= 22) & (macro_id <= 26) & has_seed
    sr_k_on = (macro_id == 22) & has_seed & act_drift
    seed_dir_22 = tl.where((s3 != 0) & (s2 == 0), -1, tl.where((s2 != 0) & (s3 == 0), 1, slip_dir))
    ddir_22 = tl.where(has_slip_dir, slip_dir, seed_dir_22)
    sr_cd_f = ddir_22.to(tl.float32)
    sr_pred_slip = ((-slip) * sr_cd_f) + (0.16 * (yaw_ay * sr_cd_f))
    sr_too_wide = sr_pred_slip > (target_slip + 0.025)
    sr_too_tight = sr_pred_slip < (target_slip - 0.025)
    sr_want = tl.where(sr_too_wide, -ddir_22, tl.where(sr_too_tight, ddir_22, 0))
    sr_lt, sr_rt, sr_upd, sr_dir = _v19_kuaila_drift_step(
        sr_want, ddir_22, held_lt, held_rt, both_held, can_flip, last_rd_dir,
    )

    did_sr_rd = active & sr_k_on & sr_upd
    new_rd_step = tl.where(did_sr_rd, g_tick, new_rd_step)
    new_rd_dir = tl.where(did_sr_rd, sr_dir, new_rd_dir)
    tl.store(last_rdown_step_ptr + e64, new_rd_step, mask=m)
    tl.store(last_rdown_dir_ptr + e64, new_rd_dir, mask=m)

    sr_w0 = tl.where(s0 == 2, 2, 1)
    s2_clean = tl.where(s2 != 0, 1, 0)
    s3_clean = tl.where(s3 != 0, 1, 0)
    sr_w2 = tl.where(
        sr_k_on, sr_lt,
        tl.where(
            macro_id == 22, s2_clean,
            tl.where(macro_id == 24, 1, tl.where((macro_id == 25) | (macro_id == 26), 0, s2)),
        ),
    )
    sr_w3 = tl.where(
        sr_k_on, sr_rt,
        tl.where(
            macro_id == 22, s3_clean,
            tl.where(macro_id == 25, 1, tl.where((macro_id == 24) | (macro_id == 26), 0, s3)),
        ),
    )

    wk0 = tl.where(is_sh, s0, tl.where(is_sres, sr_w0, wk0))
    wk1 = tl.where(is_sh | is_sres, s1, wk1)
    wk2 = tl.where(is_sh, s2, tl.where(is_sres, sr_w2, wk2))
    wk3 = tl.where(is_sh, s3, tl.where(is_sres, sr_w3, wk3))
    wk4 = tl.where(is_sh | is_sres, s4, wk4)
    wk5 = tl.where(is_sh | is_sres, s5, wk5)
    wk6 = tl.where(is_sh | is_sres, s6, wk6)

    # 5) Always-On 8ms Deterministic Micro-Layer (skipped on SEED_HINT & inactive slots)
    micro_act = active & (~is_sh)

    # 5a) Exact start-boost 88/96ms UP_RETAP
    do_start_retap = micro_act & (retap_tick > 0) & (g_tick == retap_tick) & (g_tick <= 20) & held_up
    wk0 = tl.where(do_start_retap, 2, wk0)

    # 5b) V20.13 Upgrade C: Non-Cancelling `ps=2` (`2.18x`) `R-Link` Auto-Chainer
    # Never overwrite live Nitro (`ps=3/4`) or Dual-Boost (`ps=10`) with >250ms remaining!
    rl_ok = micro_act & rlink_en & (g_tick >= 20) & held_up
    rlink_ps_ok = (ps == 0.0) | (ps == 18.0) | (((ps == 3.0) | (ps == 4.0) | (ps == 10.0)) & (state_rem <= 250.0))
    trig_idle = (b50 > 0.0) & rlink_ps_ok & (~drifting) & (wk4 == 0)
    trig_ref = (ps == 2.0) & (b50 > 0.0) & (b44 <= rlink_b44) & (slip_abs <= 0.88)
    do_rlink = rl_ok & (trig_idle | trig_ref)
    wk0 = tl.where(do_rlink, 2, wk0)

    # 5c) `0-tick` `dual_state == 8` Automatic Legal Dual-Boost Trigger (`dualBoostAuto=False`)
    bs_pulse = tl.where(held_bs, 2, 3)
    dual_arm = micro_act & dual_en & ((ps == 3.0) | (ps == 4.0)) & (tl.abs(dual_st - 8.0) < 0.5)
    wk5 = tl.where(dual_arm, bs_pulse, wk5)

    # 5d) Nitro / Peak-Stacking Exceed Macro Overlays + Zero-Waste Finish Burn
    want_nit = micro_act & ((ov_id == 1) | (ov_id == 3)) & (g_tick >= 24)
    wc_nit_ok = (nit_now >= 1) & (~slot_dis0) & (ps == 2.0) & (b44 <= 0.025) & (b50 <= 0.0)
    fire_nit = want_nit & (slot_ok | wc_nit_ok)
    fin_nit = micro_act & (fin_burn_dist > 0.0) & (rem_dist_m < fin_burn_dist) & (rem_dist_m > 4.0) & slot_ok
    do_nit = fire_nit | fin_nit
    wk5 = tl.where(do_nit, bs_pulse, wk5)

    # V20.13 Upgrade D: Peak-Stacking Exceed (`1.29x` stacked on `ps=2`/`10`/`3`/`4`, or anti-overflow at >=90% cap = `4.5 * min_exceed`)
    want_ex = micro_act & ((ov_id == 2) | (ov_id == 3)) & (g_tick >= 24)
    fin_ex = micro_act & (fin_burn_dist > 0.0) & (rem_dist_m < (fin_burn_dist + 40.0)) & (rem_dist_m > 4.0)
    inst_cap_90 = 4.5 * min_exceed
    ex_peak = (ps == 2.0) | (ps == 10.0) | (((ps == 3.0) | (ps == 4.0)) & (state_rem > 300.0)) | (inst_g >= inst_cap_90)
    ex_ok = (~inst_act) & (inst_g >= min_exceed)
    do_ex = ((want_ex & ex_peak) | fin_ex) & ex_ok
    ex_pulse = tl.where(held_ex, 2, 3)
    wk6 = tl.where(do_ex, ex_pulse, wk6)

    # Store canonical want_keys (B, 7) int32
    tl.store(want_keys_out_ptr + hk_base + 0, wk0, mask=m)
    tl.store(want_keys_out_ptr + hk_base + 1, wk1, mask=m)
    tl.store(want_keys_out_ptr + hk_base + 2, wk2, mask=m)
    tl.store(want_keys_out_ptr + hk_base + 3, wk3, mask=m)
    tl.store(want_keys_out_ptr + hk_base + 4, wk4, mask=m)
    tl.store(want_keys_out_ptr + hk_base + 5, wk5, mask=m)
    tl.store(want_keys_out_ptr + hk_base + 6, wk6, mask=m)

    # Optional lossless `(K, B, 7)` uint8 VRAM recording for 0-ULP export
    if RECORD_WK:
        rec_base = (tl.full((), step_i, tl.int64) * tl.full((), envs, tl.int64) + e64) * 7
        tl.store(record_wk_ptr + rec_base + 0, wk0.to(tl.uint8), mask=m)
        tl.store(record_wk_ptr + rec_base + 1, wk1.to(tl.uint8), mask=m)
        tl.store(record_wk_ptr + rec_base + 2, wk2.to(tl.uint8), mask=m)
        tl.store(record_wk_ptr + rec_base + 3, wk3.to(tl.uint8), mask=m)
        tl.store(record_wk_ptr + rec_base + 4, wk4.to(tl.uint8), mask=m)
        tl.store(record_wk_ptr + rec_base + 5, wk5.to(tl.uint8), mask=m)
        tl.store(record_wk_ptr + rec_base + 6, wk6.to(tl.uint8), mask=m)


@triton.jit
def v19_stage_wk_tick_kernel(
    wk_seq_ptr,
    want_keys_out_ptr,
    n_pack_ptr,
    stride_env,
    pre_ps_ptr,
    step_i,
    envs,
    BLOCK: tl.constexpr,
):
    """Copy 1 tick from `(K, B, 7)` uint8 sequence -> `(B, 7)` int32 `want_keys` + save pre-step `ps`."""
    e = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    e64 = e.to(tl.int64)
    se64 = tl.full((), stride_env, tl.int64)
    src_base = (tl.full((), step_i, tl.int64) * tl.full((), envs, tl.int64) + e64) * 7
    dst_base = e64 * 7

    for c in tl.static_range(7):
        v = tl.load(wk_seq_ptr + src_base + c, mask=m, other=0).to(tl.int32)
        tl.store(want_keys_out_ptr + dst_base + c, v, mask=m)

    ps = tl.load(n_pack_ptr + 35 * se64 + e64, mask=m, other=0.0)
    tl.store(pre_ps_ptr + e64, ps, mask=m)


@triton.jit
def v19_init_k_accum_kernel(
    active_ptr,
    n_pack_ptr,
    stride_env,
    route_dist_ptr,
    k_running_ptr,
    acc_i32_ptr,
    acc_f32_ptr,
    envs,
    BLOCK: tl.constexpr,
):
    """Initialize multi-tick GPU telemetry accumulators in 1 launch (captured as node 0 of K-tick graph)."""
    e = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    e64 = e.to(tl.int64)
    se64 = tl.full((), stride_env, tl.int64)

    act = tl.load(active_ptr + e64, mask=m, other=0) != 0
    tl.store(k_running_ptr + e64, tl.where(act, 1, 0), mask=m)

    ib = e64 * 6
    tl.store(acc_i32_ptr + ib + 0, 0, mask=m)   # wall_ticks
    tl.store(acc_i32_ptr + ib + 1, 0, mask=m)   # ps2_ticks
    tl.store(acc_i32_ptr + ib + 2, 0, mask=m)   # rdown_ticks
    tl.store(acc_i32_ptr + ib + 3, 0, mask=m)   # low_slip_k_ticks
    tl.store(acc_i32_ptr + ib + 4, -1, mask=m)  # first_done_step (1..K, -1 if running)
    tl.store(acc_i32_ptr + ib + 5, 0, mask=m)   # first_done_outcome

    spd0 = tl.load(n_pack_ptr + 57 * se64 + e64, mask=m, other=0.0)
    prog0 = tl.load(route_dist_ptr + e64, mask=m, other=0.0)
    fb = e64 * 8
    tl.store(acc_f32_ptr + fb + 0, 0.0, mask=m)    # first_done_race_ms
    tl.store(acc_f32_ptr + fb + 1, 999.0, mask=m)  # min_spd
    tl.store(acc_f32_ptr + fb + 2, 0.0, mask=m)    # max_wdrop
    tl.store(acc_f32_ptr + fb + 3, spd0, mask=m)   # prev_spd
    tl.store(acc_f32_ptr + fb + 4, 0.0, mask=m)    # first_done_prog
    tl.store(acc_f32_ptr + fb + 5, 0.0, mask=m)    # first_done_prev_prog
    tl.store(acc_f32_ptr + fb + 6, prog0, mask=m)  # prev_prog
    tl.store(acc_f32_ptr + fb + 7, 0.0, mask=m)    # misfire_retaps


@triton.jit
def v19_post_tick_accum_kernel(
    k_running_ptr,
    want_keys_ptr,
    pre_ps_ptr,
    n_pack_ptr,
    f_pack_ptr,
    stride_env,
    route_dist_ptr,
    dec_wall_ptr,
    tail_buf_ptr,
    ended_ptr,
    race_ms_ptr,
    meta_i32_ptr,
    acc_i32_ptr,
    acc_f32_ptr,
    step_i,
    envs,
    SOLVER_FAST: tl.constexpr,
    DEACTIVATE_DONE: tl.constexpr,
    BLOCK: tl.constexpr,
):
    """Fused 1-launch post-tick telemetry & first-done latch accumulator inside K-tick CUDA Graph.

    - Telemetry accumulates only while ``k_running != 0`` AND not yet done (``first_done_step == -1``).
    - ``SOLVER_FAST``: done/outcome/race_ms come from ``route_and_check_kernel`` (``ended``: 1=finished,
      2=fell, 3=stuck; ``race_ms``) since ``finish_and_car_obs_kernel`` / ``tail_buf`` are skipped.
    - ``DEACTIVATE_DONE``: clears ``k_running`` on first done, which doubles as the live per-tick
      ``active_mask`` of the K-tick graph -> finished/failed envs skip all remaining physics substeps.
    """
    e = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    e64 = e.to(tl.int64)
    se64 = tl.full((), stride_env, tl.int64)

    running = (tl.load(k_running_ptr + e64, mask=m, other=0) != 0) & m
    ib = e64 * 6
    first_step = tl.load(acc_i32_ptr + ib + 4, mask=running, other=0)
    alive = running & (first_step == -1)
    if tl.max(alive.to(tl.int32), axis=0) == 0:
        return

    g_tick = tl.load(meta_i32_ptr + 0) + step_i
    wk_base = e64 * 7
    wk0 = tl.load(want_keys_ptr + wk_base + 0, mask=alive, other=0)
    wk2 = tl.load(want_keys_ptr + wk_base + 2, mask=alive, other=0)
    wk3 = tl.load(want_keys_ptr + wk_base + 3, mask=alive, other=0)

    pre_ps = tl.load(pre_ps_ptr + e64, mask=alive, other=0.0)
    cur_ps = tl.load(n_pack_ptr + 35 * se64 + e64, mask=alive, other=0.0)
    cur_spd = tl.load(n_pack_ptr + 57 * se64 + e64, mask=alive, other=0.0)
    dr_dec = tl.load(n_pack_ptr + 30 * se64 + e64, mask=alive, other=0.0)
    f0 = tl.load(f_pack_ptr + 0 * se64 + e64, mask=alive, other=0.0)
    f2 = tl.load(f_pack_ptr + 2 * se64 + e64, mask=alive, other=0.0)
    cur_dr = (f0 != 0.0) | (f2 != 0.0) | (dr_dec > 0.0)

    cur_slip, _spd_n = _v19_slip_f32(n_pack_ptr, se64, e64, alive)
    cur_slip_abs = tl.abs(cur_slip)
    cur_prog = tl.load(route_dist_ptr + e64, mask=alive, other=0.0)
    cur_wall = tl.load(dec_wall_ptr + e64, mask=alive, other=0) != 0

    if SOLVER_FAST:
        ended_v = tl.load(ended_ptr + e64, mask=alive, other=0)
        done_b = ended_v != 0
        out_i = ended_v
        race_ms = tl.load(race_ms_ptr + e64, mask=alive, other=0.0)
    else:
        tb = e64 * 6
        done_b = tl.load(tail_buf_ptr + tb + 1, mask=alive, other=0.0) != 0.0
        out_i = tl.load(tail_buf_ptr + tb + 2, mask=alive, other=0.0).to(tl.int32)
        race_ms = tl.load(tail_buf_ptr + tb + 5, mask=alive, other=0.0)

    wt = tl.load(acc_i32_ptr + ib + 0, mask=alive, other=0) + tl.where(cur_wall, 1, 0)
    p2 = tl.load(acc_i32_ptr + ib + 1, mask=alive, other=0) + tl.where(cur_ps == 2.0, 1, 0)
    rd = tl.load(acc_i32_ptr + ib + 2, mask=alive, other=0) + tl.where((wk2 == 2) | (wk3 == 2), 1, 0)
    lsk_hit = cur_dr & (wk2 != 0) & (wk3 != 0) & (cur_slip_abs >= 0.30) & (cur_slip_abs <= 0.84)
    lsk = tl.load(acc_i32_ptr + ib + 3, mask=alive, other=0) + tl.where(lsk_hit, 1, 0)
    tl.store(acc_i32_ptr + ib + 0, wt, mask=alive)
    tl.store(acc_i32_ptr + ib + 1, p2, mask=alive)
    tl.store(acc_i32_ptr + ib + 2, rd, mask=alive)
    tl.store(acc_i32_ptr + ib + 3, lsk, mask=alive)

    fb = e64 * 8
    min_spd = tl.minimum(tl.load(acc_f32_ptr + fb + 1, mask=alive, other=999.0), cur_spd)
    prev_spd = tl.load(acc_f32_ptr + fb + 3, mask=alive, other=0.0)
    wdrop = tl.where(cur_wall, tl.maximum(0.0, prev_spd - cur_spd), 0.0)
    max_wdrop = tl.maximum(tl.load(acc_f32_ptr + fb + 2, mask=alive, other=0.0), wdrop)
    prev_prog = tl.load(acc_f32_ptr + fb + 6, mask=alive, other=0.0)

    emitted_up2 = (wk0 == 2) & (g_tick > 14)
    good_retap = (cur_ps == 2.0) | ((pre_ps == 2.0) & ((cur_ps == 3.0) | (cur_ps == 4.0)))
    mis = tl.load(acc_f32_ptr + fb + 7, mask=alive, other=0.0) + tl.where(emitted_up2 & (~good_retap), 1.0, 0.0)

    tl.store(acc_f32_ptr + fb + 1, min_spd, mask=alive)
    tl.store(acc_f32_ptr + fb + 2, max_wdrop, mask=alive)
    tl.store(acc_f32_ptr + fb + 3, cur_spd, mask=alive)
    tl.store(acc_f32_ptr + fb + 6, cur_prog, mask=alive)
    tl.store(acc_f32_ptr + fb + 7, mis, mask=alive)

    just_done = alive & done_b
    if tl.max(just_done.to(tl.int32), axis=0) > 0:
        tl.store(acc_i32_ptr + ib + 4, step_i + 1, mask=just_done)
        tl.store(acc_i32_ptr + ib + 5, out_i, mask=just_done)
        tl.store(acc_f32_ptr + fb + 0, race_ms, mask=just_done)
        tl.store(acc_f32_ptr + fb + 4, cur_prog, mask=just_done)
        tl.store(acc_f32_ptr + fb + 5, prev_prog, mask=just_done)
        if DEACTIVATE_DONE:
            tl.store(k_running_ptr + e64, 0, mask=just_done)


@triton.jit
def solver_fast_tail_kernel(
    decoded_ptr,
    dec_wall_ptr,
    prev_ptr,
    wall_flag_ptr,
    steps_ptr,
    envs,
    BLOCK: tl.constexpr,
    ORDERED: tl.constexpr = False, ordered_acc_ptr=None,
):
    """V19.3 ``solver_fast`` minimal tail: the exact ``steps`` / ``wall_flag`` / ``prev_act[0..4]``
    bookkeeping of ``finish_and_car_obs_kernel`` (no rewards / obs / lidar), so that a later
    ``GpuVecEnv.compute_obs_now()`` reproduces the full-step frame-0 observation bit-identically.
    """
    e = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    m = e < envs
    steer = tl.load(decoded_ptr + e * 5 + 0, mask=m, other=0)
    accel = tl.load(decoded_ptr + e * 5 + 1, mask=m, other=0)
    drift = tl.load(decoded_ptr + e * 5 + 2, mask=m, other=0)
    boost = tl.load(decoded_ptr + e * 5 + 3, mask=m, other=0)
    exceed = tl.load(decoded_ptr + e * 5 + 4, mask=m, other=0)

    steps = tl.load(steps_ptr + e, mask=m, other=0) + 1
    tl.store(steps_ptr + e, steps, mask=m)
    wall = tl.load(dec_wall_ptr + e, mask=m, other=0) != 0
    tl.store(wall_flag_ptr + e, tl.where(wall, 1, 0), mask=m)

    prev0 = tl.load(prev_ptr + e * 5 + 0, mask=m, other=0.0)
    st_normal = tl.where(steer == 1, -1.0, tl.where(steer == 2, 1.0, 0.0))
    st_both = tl.where(prev0 == 1.0, -2.0, tl.where(tl.abs(prev0) == 2.0, prev0, 2.0))
    new_prev0 = tl.where(steer != 3, st_normal, st_both)
    if ORDERED:
        raw = tl.load(ordered_acc_ptr + e * 10 + 7, mask=m, other=0)
        new_prev0 = tl.where(steer == 3, -2.0 * raw.to(tl.float32), new_prev0)
    new_prev1 = tl.where(accel == 1, 1.0, tl.where(accel == 2, -1.0, 0.0))
    tl.store(prev_ptr + e * 5 + 0, new_prev0, mask=m)
    tl.store(prev_ptr + e * 5 + 1, new_prev1, mask=m)
    tl.store(prev_ptr + e * 5 + 2, drift.to(tl.float32), mask=m)
    tl.store(prev_ptr + e * 5 + 3, boost.to(tl.float32), mask=m)
    tl.store(prev_ptr + e * 5 + 4, exceed.to(tl.float32), mask=m)



