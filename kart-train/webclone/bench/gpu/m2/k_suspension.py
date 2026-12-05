"""Triton port of apply_suspension (four wheel springs + gravity, world-space swap)."""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, div, mul, sub


@triton.jit
def suspension_kernel(
    force, torque, up, hit, comp, delta, normals,
    spring, pos_damp, neg_damp, half_w, half_l, gravity, mass, seconds,
    out_force, out_torque, N: tl.constexpr,
):
    i = tl.arange(0, N)
    fx = tl.load(force + i * 3 + 0)
    fy = tl.load(force + i * 3 + 1)
    fz = tl.load(force + i * 3 + 2)
    tx = tl.load(torque + i * 3 + 0)
    ty = tl.load(torque + i * 3 + 1)
    tz = tl.load(torque + i * 3 + 2)
    ux = tl.load(up + i * 3 + 0)
    uy = tl.load(up + i * 3 + 1)
    uz = tl.load(up + i * 3 + 2)

    wfx, wfy, wfz = fx, -fz, fy
    wtx, wty, wtz = tx, -tz, ty
    wux, wuy, wuz = ux, -uz, uy

    sp = tl.load(spring + i)
    pd = tl.load(pos_damp + i)
    nd = tl.load(neg_damp + i)
    s = tl.load(seconds + i)

    for wheel in tl.static_range(4):
        base = i * 4 + wheel
        raw = add(mul(sp, tl.load(comp + base)),
                  mul(div(tl.load(delta + base), s),
                      tl.where(tl.load(delta + base) > 0, pd, nd)))
        spring_force = tl.where(tl.load(hit + base) != 0, raw, 0.0)

        nb = i * 12 + wheel * 3
        nx = tl.load(normals + nb + 0)
        ny = tl.load(normals + nb + 1)
        nz = tl.load(normals + nb + 2)
        # normal is (n.x, -n.z, n.y) in world space
        dot = add(add(mul(nx, wux), mul(-nz, wuy)), mul(ny, wuz))
        vertical = tl.where(spring_force > 0, mul(dot, spring_force), 0.0)

        wfx = add(wfx, mul(wux, vertical))
        wfy = add(wfy, mul(wuy, vertical))
        wfz = add(wfz, mul(wuz, vertical))

        side = 1.0 - 2.0 * (wheel % 2)
        front = 1.0 - 2.0 * (wheel // 2)
        ox = mul(tl.load(half_w + i), side)
        oy = mul(-tl.load(half_l + i), front)
        # cross((ox, oy, 0), (0, 0, vertical))
        cx = sub(mul(oy, vertical), mul(0.0, 0.0))
        cy = sub(mul(0.0, 0.0), mul(ox, vertical))
        wtx = add(wtx, mul(cx, 0.10000000149011612))
        wty = add(wty, mul(cy, 0.10000000149011612))

    m = tl.load(mass + i)
    gx = tl.load(gravity + i * 3 + 0)
    gy = tl.load(gravity + i * 3 + 1)
    gz = tl.load(gravity + i * 3 + 2)
    wfx = add(wfx, mul(gx, m))
    wfy = add(wfy, mul(-gz, m))
    wfz = add(wfz, mul(gy, m))

    tl.store(out_force + i * 3 + 0, wfx)
    tl.store(out_force + i * 3 + 1, wfz)
    tl.store(out_force + i * 3 + 2, -wfy)
    tl.store(out_torque + i * 3 + 0, wtx)
    tl.store(out_torque + i * 3 + 1, wtz)
    tl.store(out_torque + i * 3 + 2, -wty)
