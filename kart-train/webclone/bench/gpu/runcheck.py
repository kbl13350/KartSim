"""Replay a JS substep trace end-to-end (frame updates + substeps) and compare bitwise."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys

from physref import (
    PageInput, frame_end, frame_header, frame_pre, keys_for, load_state, load_vehicle, post_frame, substep,
)
from validate import compare, expected_state, flat_state


def _zero(value: float) -> float:
    """Canonicalise -0.0 -> +0.0; JS keeps the other zero sign in a few rotations."""
    return value + 0.0 if value == 0 else value


def _feed(digest, body) -> None:
    for vec in (body.position, body.linear_velocity, body.angular_velocity, body.forward, body.up):
        digest.update(struct.pack("<3d", _zero(vec.x), _zero(vec.y), _zero(vec.z)))


def _js_feed(digest, body: dict) -> None:
    for name in ("position", "linearVelocity", "angularVelocity", "forward", "up"):
        vec = body[name]
        digest.update(struct.pack("<3d", _zero(vec["x"]), _zero(vec["y"]), _zero(vec["z"])))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--frames", type=int, default=0)
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    vehicle, _ = load_vehicle(args.trace)
    subs = trace["substeps"]
    ends = [f for f in trace["frames"] if f["kind"] == "end"]
    starts = {f["i"]: f for f in trace["frames"] if f["kind"] == "start"}
    if args.frames:
        ends = ends[: args.frames]
    if len(subs) < len(ends) * 8:
        raise SystemExit("trace is missing substeps for the requested frames")

    first = subs[0]
    load_state(vehicle, first["before"], first["before"]["state"])
    saved = (vehicle.runtime.liveForwardAccel, vehicle.runtime.liveDragFactor)
    page = PageInput()
    actions = trace["actions"]
    page.seed(first["input"], keys_for(actions[0]))

    bad = 0
    js_digest = hashlib.sha256()
    py_digest = hashlib.sha256()
    for index, end in enumerate(ends):
        base = index * 8
        now = subs[base]["now"]
        inp = subs[base]["input"]
        if index > 0:
            elapsed = now - subs[base - 1]["now"]
            page.apply_keys(vehicle, keys_for(actions[index // 2]))
            saved = frame_header(vehicle, now, inp)
            start = starts.get(subs[base]["i"])
            if start:
                diffs = compare(expected_state(start["snap"], start["snap"]["state"]), flat_state(vehicle), 0.0)
                if diffs:
                    bad += 1
                    print(f"frame {index} begin: {len(diffs)} fields differ")
                    for key, want, got in diffs[:8]:
                        print(f"   {key}: want {want} got {got}")
            frame_pre(vehicle, now, elapsed)
        for offset in range(8):
            item = subs[base + offset]
            substep(vehicle, item["seconds"], item["input"], item["queries"])
            r = vehicle.runtime
            r.landingShockAudioStrength = max(r.landingShockAudioStrength, r.collisionResponseMagnitudeB6C)
        frame_end(vehicle, now, saved, 16)
        want = expected_state(end["snap"], end["snap"]["state"])
        got = flat_state(vehicle)
        diffs = compare(want, got, 0.0)
        if diffs:
            bad += 1
            print(f"frame {index} (i={end['i']} now={end['now']}): {len(diffs)} fields differ")
            for key, w, g in diffs[:8]:
                print(f"   {key}: want {w} got {g}")
        _js_feed(js_digest, end["snap"]["body"])
        _feed(py_digest, vehicle.body)
        if bad >= 3:
            break
        post_frame(vehicle, now)

    print(f"{len(ends) - bad}/{len(ends)} frames exact")
    print(f"js  trajectory hash {js_digest.hexdigest()}")
    print(f"py  trajectory hash {py_digest.hexdigest()}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
