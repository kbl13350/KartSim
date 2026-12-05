"""Bitwise probe: can Triton reproduce the float32 op sequences used by M1?

Every primitive is checked on real operands taken from a trace.  The script
fails loudly if a primitive is not bit-identical, so the answer is unambiguous.

Run:  ..\\..\\..\\.venv\\Scripts\\python.exe m2/probe.py %TEMP%\\i04-cruise.json
"""

from __future__ import annotations

import json
import math
import os
import sys

import numpy as np
import torch
import triton
import triton.language as tl
from triton.language.extra import libdevice


@triton.jit
def _mul_rn(a, b):
    return tl.inline_asm_elementwise("mul.rn.f32 $0, $1, $2;", "=f,f,f", [a, b],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def _add_rn(a, b):
    return tl.inline_asm_elementwise("add.rn.f32 $0, $1, $2;", "=f,f,f", [a, b],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def _sub_rn(a, b):
    return tl.inline_asm_elementwise("sub.rn.f32 $0, $1, $2;", "=f,f,f", [a, b],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def _div_rn(a, b):
    return tl.inline_asm_elementwise("div.rn.f32 $0, $1, $2;", "=f,f,f", [a, b],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def _sqrt_rn(a):
    return tl.inline_asm_elementwise("sqrt.rn.f32 $0, $1;", "=f,f", [a],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def _fma(a, b, c):
    return tl.inline_asm_elementwise("fma.rn.f32 $0, $1, $2, $3;", "=f,f,f,f", [a, b, c],
                                     dtype=tl.float32, is_pure=True, pack=1)


@triton.jit
def probe_kernel(A, B, C, X, EX, OUT, N: tl.constexpr):
    off = tl.arange(0, N)
    a = tl.load(A + off)
    b = tl.load(B + off)
    c = tl.load(C + off)
    x = tl.load(X + off)
    e = tl.load(EX + off)

    # JS: f(f(a * b) + c)  -- multiply rounds before the add.
    m = _mul_rn(a, b)
    out0 = _add_rn(m, c)
    # Naive Triton expression: the compiler is free to contract to FMA.
    out1 = a * b + c
    # Explicit hardware FMA reference.
    out2 = _fma(a, b, c)
    # Division / square root.
    out3 = _div_rn(a, b)
    out4 = _sqrt_rn(x)
    # exp: f32 libdevice vs f64 libdevice (JS Math.exp is double).
    out5 = libdevice.exp(e)
    out6 = libdevice.exp(e.to(tl.float64)).to(tl.float32)
    out7 = tl.exp(e)

    tl.store(OUT + 0 * N + off, out0)
    tl.store(OUT + 1 * N + off, out1)
    tl.store(OUT + 2 * N + off, out2)
    tl.store(OUT + 3 * N + off, out3)
    tl.store(OUT + 4 * N + off, out4)
    tl.store(OUT + 5 * N + off, out5)
    tl.store(OUT + 6 * N + off, out6)
    tl.store(OUT + 7 * N + off, out7)


def f32(values) -> np.ndarray:
    return np.asarray(values, dtype=np.float32)


def bits(values: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(values, dtype=np.float32).view(np.uint32)


def main() -> int:
    trace_path = sys.argv[1]
    trace = json.load(open(trace_path, encoding="utf-8"))
    subs = trace["substeps"]

    a_list, b_list, c_list, x_list, e_list = [], [], [], [], []
    for item in subs[:200]:
        body = item["before"]["body"]
        for key in ("linearVelocity", "angularVelocity", "forward", "up", "right", "position"):
            vec = body[key]
            for ch in ("x", "y", "z"):
                a_list.append(np.float32(vec[ch]))
        w = item["before"]["wheels"]
        for comp in w["compression"]:
            a_list.append(np.float32(comp))
        for n in w["normals"]:
            a_list.extend(np.float32(n[ch]) for ch in ("x", "y", "z"))
        quat = item["before"]["runtime"].get("quaternion") or {}
        numbers = item["before"]["runtime"]["numbers"]
        for key in ("0", "19", "25", "31", "40", "57"):
            a_list.append(np.float32(numbers.get(key, 0.0)))

    rng = np.random.default_rng(1234)
    n = 8192
    a = f32(a_list)[rng.integers(0, len(a_list), n)]
    b = f32(a_list)[rng.integers(0, len(a_list), n)]
    c = f32(a_list)[rng.integers(0, len(a_list), n)]
    x = np.abs(f32(a)) * np.float32(0.25) + np.float32(1e-3)
    e = -np.abs(f32(c)) * np.float32(0.01)

    device = "cuda"
    ta, tb, tc, tx, te = (torch.tensor(v, device=device) for v in (a, b, c, x, e))
    out = torch.empty((8, n), device=device, dtype=torch.float32)
    probe_kernel[(1,)](ta, tb, tc, tx, te, out, N=n)

    got = out.cpu().numpy()
    # Python/JS double reference, mirroring physref.f() exactly.
    ref0 = np.array([np.float32(np.float32(np.float32(pa) * np.float32(pb)) + np.float32(pc))
                     for pa, pb, pc in zip(a, b, c)], dtype=np.float32)
    ref2 = np.array([np.float32(float(pa) * float(pb) + float(pc)) for pa, pb, pc in zip(a, b, c)],
                    dtype=np.float32)
    ref3 = np.array([np.float32(np.float32(pa) / np.float32(pb)) for pa, pb in zip(a, b)],
                    dtype=np.float32)
    ref4 = np.array([np.float32(math.sqrt(float(px))) for px in x], dtype=np.float32)
    ref5 = np.array([np.float32(math.exp(float(pe))) for pe in e], dtype=np.float32)

    names = ["mul+add (rn)", "a*b+c (compiler)", "fma.rn", "div.rn", "sqrt.rn",
             "exp f32", "exp f64", "tl.exp (fast)"]
    refs = [ref0, ref0, ref2, ref3, ref4, ref5, ref5, ref5]
    ok = True
    for i, (name, ref) in enumerate(zip(names, refs)):
        # NaN payloads are unspecified on both sides; compare finite results only.
        mask = np.isfinite(ref)
        same = np.array_equal(bits(got[i])[mask], bits(ref)[mask])
        mismatches = int(np.count_nonzero(bits(got[i])[mask] != bits(ref)[mask]))
        skipped = int(np.count_nonzero(~mask))
        print(f"{name:22s} {'BITWISE' if same else f'{mismatches} mismatches':>16s}"
              f"  ({mask.sum()} finite, {skipped} non-finite skipped)")
        if i in (0, 3, 4, 6) and not same:
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
