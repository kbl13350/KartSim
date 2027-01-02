"""Bit-exact Triton ray / OBB kernels for the SoA tick."""

from __future__ import annotations

import sys
from pathlib import Path

import triton
import triton.language as tl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "m2"))

from ops import add, div, mul, ray_sum, static_ray_parallel, sub  # noqa: E402


@triton.jit
def ray_kernel(
    a, ab, ac, normal_y, idx, origin, move, allow_walls, out_fraction, out_index,
    count, S: tl.constexpr, BLOCK: tl.constexpr, PHYSICS_VERSION: tl.constexpr = 2,
):
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < count
    ox = tl.load(origin + offs * 3 + 0, mask=mask)
    oy = tl.load(origin + offs * 3 + 1, mask=mask)
    oz = tl.load(origin + offs * 3 + 2, mask=mask)
    mx = tl.load(move + offs * 3 + 0, mask=mask)
    my = tl.load(move + offs * 3 + 1, mask=mask)
    mz = tl.load(move + offs * 3 + 2, mask=mask)
    allow = tl.load(allow_walls + offs, mask=mask) > 0
    best = tl.full((BLOCK,), float("inf"), tl.float32)
    best_i = tl.full((BLOCK,), -1, tl.int32)
    for s in range(S):
        i = tl.load(idx + offs * S + s, mask=mask, other=0)
        ax = tl.load(a + i * 3 + 0, mask=mask, other=0.0)
        ay = tl.load(a + i * 3 + 1, mask=mask, other=0.0)
        az = tl.load(a + i * 3 + 2, mask=mask, other=0.0)
        abx = tl.load(ab + i * 3 + 0, mask=mask, other=0.0)
        aby = tl.load(ab + i * 3 + 1, mask=mask, other=0.0)
        abz = tl.load(ab + i * 3 + 2, mask=mask, other=0.0)
        acx = tl.load(ac + i * 3 + 0, mask=mask, other=0.0)
        acy = tl.load(ac + i * 3 + 1, mask=mask, other=0.0)
        acz = tl.load(ac + i * 3 + 2, mask=mask, other=0.0)
        px = sub(mul(my, acz), mul(mz, acy))
        py = sub(mul(mz, acx), mul(mx, acz))
        pz = sub(mul(mx, acy), mul(my, acx))
        det = ray_sum(mul(abx, px), mul(aby, py), mul(abz, pz), PHYSICS_VERSION)
        bad = static_ray_parallel(det, PHYSICS_VERSION)
        inv = div(1.0, det)
        dx = sub(ox, ax)
        dy = sub(oy, ay)
        dz = sub(oz, az)
        u = mul(ray_sum(mul(dx, px), mul(dy, py), mul(dz, pz), PHYSICS_VERSION), inv)
        bad = bad | (u < 0.0) | (u > 1.0)
        cx = sub(mul(dy, abz), mul(dz, aby))
        cy = sub(mul(dz, abx), mul(dx, abz))
        cz = sub(mul(dx, aby), mul(dy, abx))
        v = mul(ray_sum(mul(mx, cx), mul(my, cy), mul(mz, cz), PHYSICS_VERSION), inv)
        bad = bad | (v < 0.0) | (add(u, v) > 1.0)
        t = mul(ray_sum(mul(acx, cx), mul(acy, cy), mul(acz, cz), PHYSICS_VERSION), inv)
        bad = bad | (t < 0.0) | (t > 1.0)
        bad = bad | ((~allow)
                     & (tl.load(normal_y + i, mask=mask, other=0.0)
                        < 0.6499999761581421))
        t = tl.where(bad, float("inf"), t)
        take = t < best
        best = tl.where(take, t, best)
        best_i = tl.where(take, i, best_i)
    tl.store(out_fraction + offs, best, mask=mask)
    tl.store(out_index + offs, best_i, mask=mask)


@triton.jit
def _sep(min_a, max_a, limit):
    low = tl.where(max_a > min_a, min_a, max_a)
    high = tl.where(max_a > min_a, max_a, min_a)
    return (low > limit) | ((-limit) > high)


@triton.jit
def _edge_x(ey, ez, ay, az, by, bz, box_y, box_z):
    return _sep(sub(mul(ez, ay), mul(ey, az)),
                sub(mul(ez, by), mul(ey, bz)),
                add(mul(tl.abs(ez), box_y), mul(tl.abs(ey), box_z)))


@triton.jit
def _edge_y(ex, ez, ax, az, bx, bz, box_x, box_z):
    return _sep(add(mul(-ez, ax), mul(ex, az)),
                add(mul(-ez, bx), mul(ex, bz)),
                add(mul(tl.abs(ez), box_x), mul(tl.abs(ex), box_z)))


@triton.jit
def _edge_z(ex, ey, ax, ay, bx, by, box_x, box_y):
    return _sep(sub(mul(ey, ax), mul(ex, ay)),
                sub(mul(ey, bx), mul(ex, by)),
                add(mul(tl.abs(ey), box_x), mul(tl.abs(ex), box_y)))


@triton.jit
def _dot(x, y, z, ox, oy, oz):
    return add(add(mul(x, ox), mul(y, oy)), mul(z, oz))


@triton.jit
def _proj0(x, z, y, x0, y0, z0):
    return add(add(mul(x0, x), mul(-z0, z)), mul(y0, y))


@triton.jit
def _proj1(x, z, y, x1, y1, z1):
    return add(add(mul(-x1, x), mul(z1, z)), mul(-y1, y))


@triton.jit
def obb_kernel(
    a, b, c, idx, valid, box, out_hit, count,
    S: tl.constexpr, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < count
    q = offs // S
    s = offs % S
    i = tl.load(idx + offs, mask=mask, other=0)
    valid_ = tl.load(valid + offs, mask=mask, other=0) > 0
    base = box + q * 15
    ox = tl.load(base + 0, mask=mask, other=0.0)
    oy = tl.load(base + 1, mask=mask, other=0.0)
    oz = tl.load(base + 2, mask=mask, other=0.0)
    c0x = tl.load(base + 3, mask=mask, other=0.0)
    c0y = tl.load(base + 4, mask=mask, other=0.0)
    c0z = tl.load(base + 5, mask=mask, other=0.0)
    c1x = tl.load(base + 6, mask=mask, other=0.0)
    c1y = tl.load(base + 7, mask=mask, other=0.0)
    c1z = tl.load(base + 8, mask=mask, other=0.0)
    c2x = tl.load(base + 9, mask=mask, other=0.0)
    c2y = tl.load(base + 10, mask=mask, other=0.0)
    c2z = tl.load(base + 11, mask=mask, other=0.0)
    hx = tl.load(base + 12, mask=mask, other=0.0)
    hy = tl.load(base + 13, mask=mask, other=0.0)
    hz = tl.load(base + 14, mask=mask, other=0.0)

    ax = sub(tl.load(a + i * 3 + 0, mask=mask, other=0.0), ox)
    ay = sub(tl.load(a + i * 3 + 1, mask=mask, other=0.0), oy)
    az = sub(-tl.load(a + i * 3 + 2, mask=mask, other=0.0), -oz)
    bx = sub(tl.load(b + i * 3 + 0, mask=mask, other=0.0), ox)
    by = sub(tl.load(b + i * 3 + 1, mask=mask, other=0.0), oy)
    bz = sub(-tl.load(b + i * 3 + 2, mask=mask, other=0.0), -oz)
    cx = sub(tl.load(c + i * 3 + 0, mask=mask, other=0.0), ox)
    cy = sub(tl.load(c + i * 3 + 1, mask=mask, other=0.0), oy)
    cz = sub(-tl.load(c + i * 3 + 2, mask=mask, other=0.0), -oz)

    axp = _proj0(ax, az, ay, c0x, c0y, c0z)
    ayp = _proj1(ax, az, ay, c1x, c1y, c1z)
    azp = _proj0(ax, az, ay, c2x, c2y, c2z)
    bxp = _proj0(bx, bz, by, c0x, c0y, c0z)
    byp = _proj1(bx, bz, by, c1x, c1y, c1z)
    bzp = _proj0(bx, bz, by, c2x, c2y, c2z)
    cxp = _proj0(cx, cz, cy, c0x, c0y, c0z)
    cyp = _proj1(cx, cz, cy, c1x, c1y, c1z)
    czp = _proj0(cx, cz, cy, c2x, c2y, c2z)

    abx = sub(bxp, axp)
    aby = sub(byp, ayp)
    abz = sub(bzp, azp)
    bcx = sub(cxp, bxp)
    bcy = sub(cyp, byp)
    bcz = sub(czp, bzp)
    cax = sub(axp, cxp)
    cay = sub(ayp, cyp)
    caz = sub(azp, czp)

    sep = (_edge_x(aby, abz, ayp, azp, cyp, czp, hy, hz)
           | _edge_y(abx, abz, axp, azp, cxp, czp, hx, hz)
           | _edge_z(abx, aby, bxp, byp, cxp, cyp, hx, hy)
           | _edge_x(bcy, bcz, ayp, azp, cyp, czp, hy, hz)
           | _edge_y(bcx, bcz, axp, azp, cxp, czp, hx, hz)
           | _edge_z(bcx, bcy, axp, ayp, bxp, byp, hx, hy)
           | _edge_x(cay, caz, ayp, azp, byp, bzp, hy, hz)
           | _edge_y(cax, caz, axp, azp, bxp, bzp, hx, hz)
           | _edge_z(cax, cay, bxp, byp, cxp, cyp, hx, hy))
    sep = sep | (tl.minimum(tl.minimum(axp, bxp), cxp) > hx)
    sep = sep | ((-hx) > tl.maximum(tl.maximum(axp, bxp), cxp))
    sep = sep | (tl.minimum(tl.minimum(ayp, byp), cyp) > hy)
    sep = sep | ((-hy) > tl.maximum(tl.maximum(ayp, byp), cyp))
    sep = sep | (tl.minimum(tl.minimum(azp, bzp), czp) > hz)
    sep = sep | ((-hz) > tl.maximum(tl.maximum(azp, bzp), czp))

    nx = sub(mul(aby, bcz), mul(abz, bcy))
    ny = sub(mul(abz, bcx), mul(abx, bcz))
    nz = sub(mul(abx, bcy), mul(aby, bcx))
    plane = -_dot(nx, ny, nz, axp, ayp, azp)
    nrx = tl.where(nx > 0, -hx, hx)
    nry = tl.where(ny > 0, -hy, hy)
    nrz = tl.where(nz > 0, -hz, hz)
    front = add(_dot(nx, ny, nz, nrx, nry, nrz), plane)
    back = add(_dot(nx, ny, nz, -nrx, -nry, -nrz), plane)
    hit = (~sep) & (~(front > 0)) & (back >= 0) & valid_
    tl.store(out_hit + offs, tl.where(hit, 1, 0), mask=mask)
