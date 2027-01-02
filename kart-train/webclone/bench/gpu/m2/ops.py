"""Bit-exact float32 primitives for Triton.

Every op mirrors a `Math.fround`-guarded step in physref.py.  Inline PTX is used
because Triton/LLVM happily contracts `a * b + c` into a single FMA, which
changes rounding (measured: 119 / 8192 random operand triples from a real trace).
"""

from __future__ import annotations

import triton
import triton.language as tl
from triton.language.extra import libdevice


@triton.jit
def mul(a, b):
    return tl.inline_asm_elementwise("mul.rn.f32 $0, $1, $2;", "=f,f,f", [a, b],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def add(a, b):
    return tl.inline_asm_elementwise("add.rn.f32 $0, $1, $2;", "=f,f,f", [a, b],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def sub(a, b):
    return tl.inline_asm_elementwise("sub.rn.f32 $0, $1, $2;", "=f,f,f", [a, b],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def div(a, b):
    return tl.inline_asm_elementwise("div.rn.f32 $0, $1, $2;", "=f,f,f", [a, b],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def sqrt(a):
    return tl.inline_asm_elementwise("sqrt.rn.f32 $0, $1;", "=f,f", [a],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def exp64(a):
    """JS Math.exp is double precision; f32 libdevice exp is off by up to 1 ulp."""
    return libdevice.exp(a.to(tl.float64)).to(tl.float32)


@triton.jit
def dot3(x0, y0, z0, x1, y1, z1):
    return add(add(mul(x0, x1), mul(z0, z1)), mul(y0, y1))


@triton.jit
def ray_sum(x, y, z, PHYSICS_VERSION: tl.constexpr):
    # #27: X + Z + Y in KartSim coordinates. Keep each add separately rounded.
    if PHYSICS_VERSION == 1:
        return add(add(x, y), z)
    return add(add(x, z), y)


@triton.jit
def static_ray_parallel(det, PHYSICS_VERSION: tl.constexpr):
    if PHYSICS_VERSION == 1:
        # The previous GPU cutoff was one float above f32(1e-4).
        return (det > -0.00010000000474974513) & (det < 0.00010000000474974513)
    # det is float32. The original positive double cutoff includes f32(1e-4).
    return (det > -0.0001) & (det <= 0.0001)


@triton.jit
def length3(x, y, z):
    return sqrt(dot3(x, y, z, x, y, z))
