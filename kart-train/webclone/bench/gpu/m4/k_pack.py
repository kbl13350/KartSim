"""Pack the whole observable vehicle state into one flat buffer.

One kernel writes every field the host control layer needs, so a frame costs a
single device-to-host copy instead of ~190 per-field ``.item()`` round trips.
"""

from __future__ import annotations

import triton
import triton.language as tl


@triton.jit
def pack_state_kernel(
    pos, vel, ang, right, fwd, up, normals, comp, delta, hit,
    avg_n, sv, aux, grounded, obstacle, rail, surface,
    n_pack, f_pack, gravity, special_n, staged_f, staged_t, extra,
    out, BLOCK: tl.constexpr,
):
    lane = tl.arange(0, BLOCK)
    m3 = lane < 3
    m4 = lane < 4
    m12 = lane < 12
    m16 = lane < 16
    m34 = lane < 34
    m90 = lane < 90
    m1 = lane < 1

    tl.store(out + 0 + lane, tl.load(pos + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 3 + lane, tl.load(vel + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 6 + lane, tl.load(ang + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 9 + lane, tl.load(right + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 12 + lane, tl.load(fwd + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 15 + lane, tl.load(up + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 18 + lane, tl.load(normals + lane, mask=m12, other=0.0), mask=m12)
    tl.store(out + 30 + lane, tl.load(comp + lane, mask=m4, other=0.0), mask=m4)
    tl.store(out + 34 + lane, tl.load(delta + lane, mask=m4, other=0.0), mask=m4)
    tl.store(out + 38 + lane, tl.load(hit + lane, mask=m4, other=0.0), mask=m4)
    tl.store(out + 42 + lane, tl.load(avg_n + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 45 + lane, tl.load(sv + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 48 + lane, tl.load(aux + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 51 + lane, tl.load(grounded + lane, mask=m1, other=0.0), mask=m1)
    tl.store(out + 52 + lane, tl.load(obstacle + lane, mask=m1, other=0.0), mask=m1)
    tl.store(out + 53 + lane, tl.load(rail + lane, mask=m1, other=0.0), mask=m1)
    tl.store(out + 54 + lane, tl.load(surface + lane, mask=m1, other=0).to(tl.float32), mask=m1)
    tl.store(out + 55 + lane, tl.load(n_pack + lane, mask=m90, other=0.0), mask=m90)
    tl.store(out + 145 + lane, tl.load(f_pack + lane, mask=m34, other=0.0), mask=m34)
    tl.store(out + 179 + lane, tl.load(gravity + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 182 + lane, tl.load(special_n + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 185 + lane, tl.load(staged_f + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 188 + lane, tl.load(staged_t + lane, mask=m3, other=0.0), mask=m3)
    tl.store(out + 191 + lane, tl.load(extra + lane, mask=m3, other=0.0), mask=m3)


BLOCK = 256

# Field offsets in the packed buffer.
POS, VEL, ANG = 0, 3, 6
RIGHT, FORWARD, UP = 9, 12, 15
NORMALS, COMP, DELTA, HIT = 18, 30, 34, 38
AVG_N, SV, AUX = 42, 45, 48
GROUNDED, OBSTACLE, RAIL, SURFACE = 51, 52, 53, 54
NUMBERS, FLAGS = 55, 145
GRAVITY, SPECIAL_N = 179, 182
STAGED_F, STAGED_T, EXTRA = 185, 188, 191
SIZE = 194
SIZE_ENV = SIZE + 1


@triton.jit
def pack_env_kernel(
    pos, vel, ang, right, fwd, up, normals, comp, delta, hit,
    avg_n, sv, aux, grounded, obstacle, rail, surface,
    n_pack, f_pack, gravity, special_n, staged_f, staged_t, extra,
    overflow, out, BLOCK: tl.constexpr,
):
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
             tl.load(n_pack + e * 90 + lane, mask=m90, other=0.0), mask=m90)
    tl.store(out + base + 145 + lane,
             tl.load(f_pack + e * 34 + lane, mask=m34, other=0.0), mask=m34)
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
    if e == 0:
        tl.store(out + base + 194, tl.load(overflow).to(tl.float32))
