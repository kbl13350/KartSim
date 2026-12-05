"""Smoke-test the Python KRL1 server and the 82-float step contract."""

from __future__ import annotations

import os
import struct
import subprocess
import sys

import numpy as np


def read_exact(stream, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise RuntimeError(f"short read: {len(data)} of {size}")
    return data


def main() -> int:
    temp = os.environ.get("TEMP", ".")
    env = os.environ.copy()
    env.update({
        "KART_GPU_TRACE": os.path.join(temp, "i04-cruise.json"),
        "KART_GPU_META": os.path.join(temp, "i04-meta.json"),
        "KART_GPU_TRIS": os.path.join(temp, "i04-tris.json"),
        "KART_GPU_CELLS": os.path.join(temp, "i04-cells.json"),
    })
    process = subprocess.Popen(
        [sys.executable, "m4/rl_server.py", "village_I04", "practiceV1-param.xml",
         "1", "7", "train", "2", "1000", "1", "1"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
    assert process.stdin is not None and process.stdout is not None
    header = read_exact(process.stdout, 20)
    magic, envs, obs_dim, actions, lap_length = struct.unpack("<4siiif", header)
    assert magic == b"KRL1", magic
    assert (envs, obs_dim, actions) == (1, 82, 96)
    assert lap_length > 0

    process.stdin.write(b"R")
    process.stdin.flush()
    reset = np.frombuffer(read_exact(process.stdout, envs * obs_dim * 4), np.float32)
    assert reset.shape == (82,) and np.isfinite(reset).all()

    process.stdin.write(b"S" + bytes((3,)))
    process.stdin.flush()
    step = np.frombuffer(read_exact(process.stdout, envs * (2 * obs_dim + 6) * 4),
                         np.float32)
    assert step.shape == (2 * obs_dim + 6,)
    nxt, final, tail = step[:obs_dim], step[obs_dim:2 * obs_dim], step[2 * obs_dim:]
    assert np.isfinite(nxt).all() and np.isfinite(final).all() and np.isfinite(tail).all()
    assert tail[1] in (0.0, 1.0, 2.0)
    print(f"PASS KRL1 obs={obs_dim} actions={actions} lap={lap_length:.0f} m "
          f"done={tail[1]:.0f} outcome={tail[2]:.0f} progress={tail[3]:.2f} m")
    process.stdin.write(b"Q")
    process.stdin.flush()
    process.wait(timeout=20)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
