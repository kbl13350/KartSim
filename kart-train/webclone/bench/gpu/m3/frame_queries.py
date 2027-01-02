"""Replay a full frame trace with query payloads produced by the Triton kernels."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys

import numpy as np
import torch
import triton

sys.path.insert(0, ".")
sys.path.insert(0, "m3")

from check_queries import gather_ray_candidates  # noqa: E402
from physref import (  # noqa: E402
    PageInput, frame_end, frame_header, frame_pre, keys_for, load_state,
    load_vehicle, post_frame, substep,
)
from query import obb_kernel, ray_kernel  # noqa: E402
from validate import compare, expected_state, flat_state  # noqa: E402


def _zero(value: float) -> float:
    return value + 0.0 if value == 0 else value


def _feed(digest, body) -> None:
    for vec in (body.position, body.linear_velocity, body.angular_velocity,
                body.forward, body.up):
        digest.update(struct.pack("<3d", _zero(vec.x), _zero(vec.y), _zero(vec.z)))


def _js_feed(digest, body: dict) -> None:
    for name in ("position", "linearVelocity", "angularVelocity", "forward", "up"):
        vec = body[name]
        digest.update(struct.pack("<3d", _zero(vec["x"]), _zero(vec["y"]), _zero(vec["z"])))


def _bits(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return np.float32(value).view(np.uint32)
    if isinstance(value, bool):
        return bool(value)
    if isinstance(value, list):
        return [_bits(x) for x in value]
    if isinstance(value, dict):
        return {k: _bits(v) for k, v in value.items()}
    return value


def _triangle_normal(a, b, c):
    ab = (b - a).astype(np.float32)
    ac = (c - a).astype(np.float32)
    x = np.float32(np.float32(ab[1] * ac[2]) - np.float32(ab[2] * ac[1]))
    y = np.float32(np.float32(ab[2] * ac[0]) - np.float32(ab[0] * ac[2]))
    z = np.float32(np.float32(ab[0] * ac[1]) - np.float32(ab[1] * ac[0]))
    length = np.float32(np.sqrt(np.float32(
        np.float32(np.float32(x * x) + np.float32(y * y)) + np.float32(z * z))))
    if length == 0:
        return (0.0, 0.0, 0.0)
    return (float(np.float32(x / length)),
            float(np.float32(y / length)),
            float(np.float32(z / length)))


def build(trace, tris, cells):
    a = np.array([t[:3] for t in tris["triangles"]], dtype=np.float32)
    b = np.array([t[3:6] for t in tris["triangles"]], dtype=np.float32)
    c = np.array([t[6:9] for t in tris["triangles"]], dtype=np.float32)
    normal_y = np.abs(np.array([t[9] for t in tris["triangles"]], dtype=np.float32))
    count = a.shape[0]

    rays = []
    boxes = []
    layout = []
    for substep_index, item in enumerate(trace["substeps"]):
        for query_index, query in enumerate(item["queries"]):
            if query["k"] == "ray":
                layout.append((substep_index, query_index, "ray", len(rays)))
                rays.append(query)
            else:
                layout.append((substep_index, query_index, "obb", len(boxes)))
                boxes.append(query)

    origin = np.array([q["o"] for q in rays], dtype=np.float32)
    move = np.array([q["m"] for q in rays], dtype=np.float32)
    walls = np.array([1 if q["w"] else 0 for q in rays], dtype=np.int32)
    idx_np, _ = gather_ray_candidates(origin, move, cells, count)
    ray_width = idx_np.shape[1]

    device = "cuda"

    def tensor(value, dtype=torch.float32):
        return torch.tensor(np.ascontiguousarray(value), device=device, dtype=dtype)

    pad = lambda value: np.vstack([value, np.zeros((1, 3), np.float32)])
    a_pad = pad(a)
    ab_pad = pad((b - a).astype(np.float32))
    ac_pad = pad((c - a).astype(np.float32))
    ny_pad = np.concatenate([normal_y, np.zeros(1, np.float32)])

    fraction = torch.empty(len(rays), device=device, dtype=torch.float32)
    best_index = torch.empty(len(rays), device=device, dtype=torch.int32)
    ray_kernel[(triton.cdiv(len(rays), 128),)](
        tensor(a_pad), tensor(ab_pad), tensor(ac_pad), tensor(ny_pad),
        tensor(idx_np, torch.int32), tensor(origin), tensor(move),
        tensor(walls, torch.int32), fraction, best_index,
        len(rays), S=ray_width, BLOCK=128, PHYSICS_VERSION=trace.get("physicsVersion", 1),
    )

    box_values = []
    for query in boxes:
        box = query["box"]
        axes = box["axes"]
        box_values.append([
            box["center"]["x"], box["center"]["y"], box["center"]["z"],
            axes[0]["x"], axes[0]["y"], axes[0]["z"],
            axes[1]["x"], axes[1]["y"], axes[1]["z"],
            axes[2]["x"], axes[2]["y"], axes[2]["z"],
            box["halfExtents"][0], box["halfExtents"][1], box["halfExtents"][2],
        ])
    box_values = np.array(box_values, dtype=np.float32)
    obb_idx = np.tile(np.arange(count, dtype=np.int32), (len(boxes), 1))
    obb_valid = np.ones_like(obb_idx)
    obb_hit = torch.empty((len(boxes), count), device=device, dtype=torch.int32)
    total = len(boxes) * count
    obb_kernel[(triton.cdiv(total, 128),)](
        tensor(a), tensor(b), tensor(c), tensor(obb_idx, torch.int32),
        tensor(obb_valid, torch.int32), tensor(box_values), obb_hit,
        total, S=count, BLOCK=128,
    )
    torch.cuda.synchronize()

    fractions = fraction.cpu().numpy()
    indices = best_index.cpu().numpy()
    obb_hits = obb_hit.cpu().numpy()

    ray_records = []
    for i, query in enumerate(rays):
        f = np.float32(fractions[i])
        if not np.isfinite(f):
            ray_records.append(None)
            continue
        o = origin[i]
        m = move[i]
        point = [
            float(np.float32(o[j] + np.float32(m[j] * f))) for j in range(3)
        ]
        normal = _triangle_normal(a[indices[i]], b[indices[i]], c[indices[i]])
        ray_records.append({
            "p": point,
            "n": list(normal),
            "sv": [0.0, 0.0, 0.0],
            "aux": [0.0, 1.0, 0.0],
            "f": float(f),
            "a": {},
            "obs": False,
        })

    obb_records = []
    for i in range(len(boxes)):
        hits = []
        for j in range(count):
            if not obb_hits[i, j]:
                continue
            tri = int(j)
            x = np.float32(np.float32(np.float32(a[tri, 0]) + np.float32(b[tri, 0]))
                           + np.float32(c[tri, 0]))
            y = np.float32(np.float32(np.float32(a[tri, 1]) + np.float32(b[tri, 1]))
                           + np.float32(c[tri, 1]))
            z = np.float32(np.float32(np.float32(a[tri, 2]) + np.float32(b[tri, 2]))
                           + np.float32(c[tri, 2]))
            scale = np.float32(0.3333300054073334)
            point = [float(np.float32(x * scale)),
                     float(np.float32(y * scale)),
                     float(np.float32(z * scale))]
            hits.append({"p": point,
                         "n": list(_triangle_normal(a[tri], b[tri], c[tri]))})
        obb_records.append(hits)

    generated = [[None] * len(item["queries"]) for item in trace["substeps"]]
    for substep_index, query_index, kind, row in layout:
        query = dict(trace["substeps"][substep_index]["queries"][query_index])
        if kind == "ray":
            query["hit"] = ray_records[row]
        else:
            query["hits"] = obb_records[row]
        generated[substep_index][query_index] = query
    return generated


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--tris", required=True)
    parser.add_argument("--cells", required=True)
    parser.add_argument("--frames", type=int, default=0)
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    tris = json.load(open(args.tris, encoding="utf-8"))
    cells = json.load(open(args.cells, encoding="utf-8"))
    generated = build(trace, tris, cells)

    payload_ok = 0
    payload_total = 0
    shown = 0
    for item, produced in zip(trace["substeps"], generated):
        for query, got in zip(item["queries"], produced):
            payload_total += 1
            if query["k"] == "ray":
                got_hit = got["hit"]
                if got_hit is None and query["hit"] is None:
                    payload_ok += 1
                    continue
                want = None if query["hit"] is None else {
                    "p": query["hit"]["p"], "n": query["hit"]["n"],
                    "sv": query["hit"]["sv"], "aux": query["hit"]["aux"],
                    "f": query["hit"]["f"], "a": query["hit"].get("a") or {},
                    "obs": bool(query["hit"].get("obs")),
                }
            else:
                got_hit = got["hits"]
                want = [{"p": h["p"], "n": h["n"]} for h in (query.get("hits") or [])]
            if _bits(got_hit) == _bits(want):
                payload_ok += 1
            elif shown < 5:
                shown += 1
                print("payload mismatch")
                print("  got ", got_hit)
                print("  want", want)
    print(f"query payloads exact {payload_ok}/{payload_total}")

    vehicle, _ = load_vehicle(args.trace)
    subs = trace["substeps"]
    ends = [f for f in trace["frames"] if f["kind"] == "end"]
    starts = {f["i"]: f for f in trace["frames"] if f["kind"] == "start"}
    if args.frames:
        ends = ends[: args.frames]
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
                diffs = compare(expected_state(start["snap"], start["snap"]["state"]),
                                flat_state(vehicle), 0.0)
                if diffs:
                    bad += 1
                    print(f"frame {index} begin: {len(diffs)} fields differ")
            frame_pre(vehicle, now, elapsed)
        for offset in range(8):
            item = subs[base + offset]
            substep(vehicle, item["seconds"], item["input"], generated[base + offset])
            r = vehicle.runtime
            r.landingShockAudioStrength = max(
                r.landingShockAudioStrength, r.collisionResponseMagnitudeB6C)
        frame_end(vehicle, now, saved, 16)
        want = expected_state(end["snap"], end["snap"]["state"])
        got = flat_state(vehicle)
        diffs = compare(want, got, 0.0)
        if diffs:
            bad += 1
            print(f"frame {index}: {len(diffs)} fields differ")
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
    return 0 if payload_ok == payload_total and bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
