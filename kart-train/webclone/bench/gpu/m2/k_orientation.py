"""Triton port of integrate_standard_orientation (position + quaternion basis)."""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, div, mul, sqrt, sub


@triton.jit
def _matrix_from_q(w, x, y, z):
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
def _entry(e00, e01, e02, e10, e11, e12, e20, e21, e22, row, col):
    r0 = tl.where(col == 0, e00, tl.where(col == 1, e01, e02))
    r1 = tl.where(col == 0, e10, tl.where(col == 1, e11, e12))
    r2 = tl.where(col == 0, e20, tl.where(col == 1, e21, e22))
    return tl.where(row == 0, r0, tl.where(row == 1, r1, r2))


@triton.jit
def _quaternion_from_matrix(m00, m01, m02, m10, m11, m12, m20, m21, m22):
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
    e_nl = _entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, nxt, largest)
    e_ln = _entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, largest, nxt)
    e_sl = _entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, last, largest)
    e_ls = _entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, largest, last)
    e_sn = _entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, last, nxt)
    e_ns = _entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, nxt, last)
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
def _integrate_orientation(m00, m01, m02, m10, m11, m12, m20, m21, m22,
                           wx, wy, wz, seconds):
    qw, qx, qy, qz = _quaternion_from_matrix(m00, m01, m02, m10, m11, m12, m20, m21, m22)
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
    return _matrix_from_q(div(nw, length), div(nx, length), div(ny, length), div(nz, length))


@triton.jit
def orientation_kernel(
    pos, vel, ang, right, forward, up,
    visual_mode, free_latch, motion_mode, seconds,
    out_pos, out_ang, out_right, out_forward, out_up, N: tl.constexpr,
):
    i = tl.arange(0, N)
    px = tl.load(pos + i * 3 + 0)
    py = tl.load(pos + i * 3 + 1)
    pz = tl.load(pos + i * 3 + 2)
    vx = tl.load(vel + i * 3 + 0)
    vy = tl.load(vel + i * 3 + 1)
    vz = tl.load(vel + i * 3 + 2)
    ax = tl.load(ang + i * 3 + 0)
    ay = tl.load(ang + i * 3 + 1)
    az = tl.load(ang + i * 3 + 2)
    rx = tl.load(right + i * 3 + 0)
    ry = tl.load(right + i * 3 + 1)
    rz = tl.load(right + i * 3 + 2)
    fx = tl.load(forward + i * 3 + 0)
    fy = tl.load(forward + i * 3 + 1)
    fz = tl.load(forward + i * 3 + 2)
    ux = tl.load(up + i * 3 + 0)
    uy = tl.load(up + i * 3 + 1)
    uz = tl.load(up + i * 3 + 2)
    s = tl.load(seconds + i)

    px = add(px, mul(vx, s))
    py = add(py, mul(vy, s))
    pz = add(pz, mul(vz, s))

    mode1 = tl.load(visual_mode + i) == 1
    ax = tl.where(mode1, 0.0, ax)
    az = tl.where(mode1, -0.0, az)

    free = (tl.load(free_latch + i) != 0.0) | (tl.load(motion_mode + i) == 6.0)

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

    done = tl.zeros((N,), dtype=tl.int1)
    for attempt in tl.static_range(5):
        c00, c01, c02, c10, c11, c12, c20, c21, c22 = _integrate_orientation(
            m00, m01, m02, m10, m11, m12, m20, m21, m22, wx, wy, wz, s)
        accept = free | (c22 >= 0.5) | (attempt == 4)
        take = ~done & accept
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

    tl.store(out_pos + i * 3 + 0, px)
    tl.store(out_pos + i * 3 + 1, py)
    tl.store(out_pos + i * 3 + 2, pz)
    tl.store(out_ang + i * 3 + 0, ax)
    tl.store(out_ang + i * 3 + 1, ay)
    tl.store(out_ang + i * 3 + 2, az)
    tl.store(out_right + i * 3 + 0, m00)
    tl.store(out_right + i * 3 + 1, m20)
    tl.store(out_right + i * 3 + 2, -m10)
    tl.store(out_forward + i * 3 + 0, -m01)
    tl.store(out_forward + i * 3 + 1, -m21)
    tl.store(out_forward + i * 3 + 2, m11)
    tl.store(out_up + i * 3 + 0, m02)
    tl.store(out_up + i * 3 + 1, m22)
    tl.store(out_up + i * 3 + 2, -m12)
