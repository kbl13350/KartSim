"""Parse the game's ``DFx.y`` road-drag tag.

``continuous-motion.ts`` only accepts the five-character form (``DF0.5``,
``DF1.0``, ``DF2.0``, ``DF3.0``); anything else, including a bare ``DF1``,
falls back to 1.0.  Keep the same char-code arithmetic and float32 rounding.
"""

from __future__ import annotations

import re

import numpy as np

_FLOAT_PREFIX_RE = re.compile(r"^\s*[+-]?(?:(?:\d+\.?\d*)|(?:\.\d+))(?:[eE][+-]?\d+)?")


def f(value) -> float:
    return float(np.float32(value))


def _parse_f32(text: str) -> float:
    m = _FLOAT_PREFIX_RE.match(text or "")
    if not m:
        return f(0.0)
    try:
        v = float(m.group(0))
    except ValueError:
        return f(0.0)
    return f(v) if np.isfinite(v) else f(0.0)


def _pair_mag(text: str, tens_idx: int, units_idx: int) -> float:
    tens = f(f(ord(text[tens_idx]) - 48) * f(20.0))
    units = f(f(ord(text[units_idx]) - 48) * f(2.0))
    return f(tens + units)


def from_tag(tag: str | None) -> float:
    tag = tag or ""
    if len(tag) == 5 and tag[:2] == "DF" and tag[3] == ".":
        return f(f(ord(tag[2]) - 48) + f(f(ord(tag[4]) - 48) * f(0.1)))
    return f(1)


def parse_road_consumer(tag: str | None) -> tuple[int, tuple[float, float, float, float]]:
    """Pre-parse ``road-consumers.ts`` surface tags into ``(kind, (p0, p1, p2, p3))`` float32s.

    Kinds:
      0 = none
      1 = BH (black-hole horizontal pull)
      2 = MZ (magnet zone velocity set + state 16)
      3 = BS (boost strip directional force + state 13)
      4 = JM (directional/vertical jump pad + state 14)
      5 = DJ (explicit 3D velocity jump pad + state 15)
    """
    tag = tag or ""
    zero4 = (f(0.0), f(0.0), f(0.0), f(0.0))
    if len(tag) >= 5 and tag[:2] == "BH" and tag[4] == ".":
        strength = _parse_f32(tag[3:6])
        return (
            1,
            (
                f(strength * f(25.0)),
                _parse_f32(tag[7:10]),
                _parse_f32(tag[15:18]),
                f(-_parse_f32(tag[11:14])),
            ),
        )
    if len(tag) >= 5 and tag[:2] == "MZ" and tag[4] == ".":
        return (
            2,
            (
                _parse_f32(tag[3:6]),
                _parse_f32(tag[7:10]),
                f(0.0),
                f(-_parse_f32(tag[11:14])),
            ),
        )
    if len(tag) == 5 and tag[:2] == "BS" and tag[3] == ".":
        high = f(f(ord(tag[2]) - 48) * f(10000.0))
        low = f(f(ord(tag[4]) - 48) * f(1000.0))
        return (3, (f(f(high + low) * f(3.0)), f(0.0), f(0.0), f(0.0)))
    if len(tag) >= 5 and tag[:2] == "JM":
        if len(tag) == 9 and tag[3] == "." and tag[5] == "/" and tag[7] == ".":
            return (4, (_pair_mag(tag, 2, 4), _pair_mag(tag, 6, 8), f(0.0), f(0.0)))
        if tag[3] == ".":
            vert = _pair_mag(tag, 2, 4)
            return (4, (vert, vert, f(0.0), f(0.0)))
        return (0, zero4)
    if tag[:2] == "DJ":
        parts = tag[2:].split("/")
        if len(parts) < 3:
            return (0, zero4)
        v0 = _parse_f32(parts[0])
        v1 = _parse_f32(parts[1])
        v2 = _parse_f32(parts[2])
        return (5, (v0, v2, f(-v1), f(0.0)))
    return (0, zero4)
