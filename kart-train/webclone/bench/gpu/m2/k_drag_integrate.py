"""Triton port of apply_velocity_drag + integrate_velocity (SoA over envs)."""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, div, length3, mul, sub


@triton.jit
def drag_integrate_kernel(
    vel, ang, force, torque, extra,
    live_drag, drag_scale, catchup_drag, road_factor, air, mass, seconds, apply_road,
    out_vel, out_ang, N: tl.constexpr,
):
    i = tl.arange(0, N)
    vx = tl.load(vel + i * 3 + 0)
    vy = tl.load(vel + i * 3 + 1)
    vz = tl.load(vel + i * 3 + 2)
    ax = tl.load(ang + i * 3 + 0)
    ay = tl.load(ang + i * 3 + 1)
    az = tl.load(ang + i * 3 + 2)
    fx = tl.load(force + i * 3 + 0)
    fy = tl.load(force + i * 3 + 1)
    fz = tl.load(force + i * 3 + 2)
    tx = tl.load(torque + i * 3 + 0)
    ty = tl.load(torque + i * 3 + 1)
    tz = tl.load(torque + i * 3 + 2)

    # add3(force, extra)
    fx = add(fx, tl.load(extra + i * 3 + 0))
    fy = add(fy, tl.load(extra + i * 3 + 1))
    fz = add(fz, tl.load(extra + i * 3 + 2))
    inf = float("inf")
    finite = ((fx == fx) & (tl.abs(fx) < inf) & (fy == fy) & (tl.abs(fy) < inf)
              & (fz == fz) & (tl.abs(fz) < inf))
    vx = tl.where(finite, vx, 0.0)
    vy = tl.where(finite, vy, 0.0)
    vz = tl.where(finite, vz, 0.0)

    # ---- apply_velocity_drag ----
    airf = tl.load(air + i)
    lin_x = sub(0.0, mul(vx, airf))
    lin_y = sub(0.0, mul(vy, airf))
    lin_z = sub(0.0, mul(vz, airf))
    ang_x = sub(0.0, mul(ax, airf))
    ang_y = sub(0.0, mul(ay, airf))
    ang_z = sub(0.0, mul(az, airf))

    speed = length3(vx, vy, vz)
    rf = tl.load(road_factor + i)
    ld = tl.load(live_drag + i)
    ds = tl.load(drag_scale + i)
    cd = tl.load(catchup_drag + i)
    apply = tl.load(apply_road + i) != 0.0
    # set_scaled() then four scale3() calls: round after every multiply, in this order.
    sx = mul(mul(mul(mul(mul(vx, speed), ld), ds), cd), rf)
    sy = mul(mul(mul(mul(mul(vy, speed), ld), ds), cd), rf)
    sz = mul(mul(mul(mul(mul(vz, speed), ld), ds), cd), rf)
    lin_x = tl.where(apply, sub(lin_x, sx), lin_x)
    lin_y = tl.where(apply, sub(lin_y, sy), lin_y)
    lin_z = tl.where(apply, sub(lin_z, sz), lin_z)

    fx = add(fx, lin_x)
    fy = add(fy, lin_y)
    fz = add(fz, lin_z)
    tx = add(tx, ang_x)
    ty = add(ty, ang_y)
    tz = add(tz, ang_z)

    # ---- integrate_velocity ----
    m = tl.load(mass + i)
    s = tl.load(seconds + i)
    vx = add(vx, mul(div(fx, m), s))
    vy = add(vy, mul(div(fy, m), s))
    vz = add(vz, mul(div(fz, m), s))
    inverse = div(12.0, m)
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

    tl.store(out_vel + i * 3 + 0, vx)
    tl.store(out_vel + i * 3 + 1, vy)
    tl.store(out_vel + i * 3 + 2, vz)
    tl.store(out_ang + i * 3 + 0, ax)
    tl.store(out_ang + i * 3 + 1, ay)
    tl.store(out_ang + i * 3 + 2, az)
