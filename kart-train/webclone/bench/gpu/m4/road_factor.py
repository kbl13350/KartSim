"""Parse the game's ``DFx.y`` road-drag tag.

``continuous-motion.ts`` only accepts the five-character form (``DF0.5``,
``DF1.0``, ``DF2.0``, ``DF3.0``); anything else, including a bare ``DF1``,
falls back to 1.0.  Keep the same char-code arithmetic and float32 rounding.
"""

from __future__ import annotations

import numpy as np


def f(value) -> float:
    return float(np.float32(value))


def from_tag(tag: str | None) -> float:
    tag = tag or ""
    if len(tag) == 5 and tag[:2] == "DF" and tag[3] == ".":
        return f(f(ord(tag[2]) - 48) + f(f(ord(tag[4]) - 48) * f(0.1)))
    return f(1)
