"""Validate the Triton ray / OBB query kernels against the recorded JS results."""

from __future__ import annotations

import argparse
import json
import sys
import time

import numpy as np
import torch
import triton

sys.path.insert(0, ".")
sys.path.insert(0, "m3")

from query import obb_kernel, ray_kernel  # noqa: E402


def cell_coord(values):
    return np.trunc((values * np.float32(0.25)).astype(np.float32)).astype(np.int64)


def gather_ray_candidates(origin, move, cells, triangle_count):
    keys = np.array([c[0] for c in cells["cells"]], dtype=np.int64)
    occupancy = [np.array(c[1], dtype=np.int32) for c in cells["cells"]]
    order = np.argsort(keys)
    keys = keys[order]
    occupancy = [occupancy[i] for i in order]
    counts = np.array([len(x) for x in occupancy], dtype=np.int64)
    starts = np.zeros(len(keys) + 1, dtype=np.int64)
    starts[1:] = np.cumsum(counts)
    owners = np.concatenate(occupancy).astype(np.int32)

    end = (origin + move).astype(np.float32)
    x0 = cell_coord(np.minimum(origin[:, 0], end[:, 0]))
    x1 = cell_coord(np.maximum(origin[:, 0], end[:, 0]))
    y0 = cell_coord(-np.maximum(origin[:, 2], end[:, 2]))
    y1 = cell_coord(-np.minimum(origin[:, 2], end[:, 2]))
    ncells = (x1 - x0 + 1) * (y1 - y0 + 1)
    lists = [[] for _ in range(origin.shape[0])]
    for k in range(int(ncells.max())):
        active = np.nonzero(k < ncells)[0]
        if active.size == 0:
            break
        span_x = x1[active] - x0[active] + 1
        kx = k % span_x
        ky = k // span_x
        key = (x0[active] + kx) * 67108864 + (y0[active] + ky)
        pos = np.minimum(np.searchsorted(keys, key), len(keys) - 1)
        found = keys[pos] == key
        for j, p in zip(active[found], pos[found]):
            lists[j].append(p)

    total = np.array([sum(starts[p + 1] - starts[p] for p in ps) for ps in lists],
                     dtype=np.int64)
    width = int(total.max())
    idx = np.full((origin.shape[0], width), triangle_count, dtype=np.int32)
    for j, ps in enumerate(lists):
        ps.sort()
        at = 0
        for p in ps:
            s, e = starts[p], starts[p + 1]
            idx[j, at:at + (e - s)] = owners[s:e]
            at += e - s
    return idx, total


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tris", required=True)
    parser.add_argument("--rays", required=True)
    parser.add_argument("--cells", required=True)
    parser.add_argument("--obb", required=True)
    parser.add_argument("--ray-limit", type=int, default=0)
    parser.add_argument("--obb-limit", type=int, default=0)
    args = parser.parse_args()

    tris = json.load(open(args.tris, encoding="utf-8"))
    rays = json.load(open(args.rays, encoding="utf-8"))
    cells = json.load(open(args.cells, encoding="utf-8"))
    obb = json.load(open(args.obb, encoding="utf-8"))

    a = np.array([t[:3] for t in tris["triangles"]], dtype=np.float32)
    b = np.array([t[3:6] for t in tris["triangles"]], dtype=np.float32)
    c = np.array([t[6:9] for t in tris["triangles"]], dtype=np.float32)
    ny = np.abs(np.array([t[9] for t in tris["triangles"]], dtype=np.float32))
    n = a.shape[0]
    # One zero triangle so sentinel candidate loads are always degenerate.
    a = np.vstack([a, np.zeros((1, 3), np.float32)])
    b = np.vstack([b, np.zeros((1, 3), np.float32)])
    c = np.vstack([c, np.zeros((1, 3), np.float32)])
    ny = np.concatenate([ny, np.zeros(1, np.float32)])

    origin = np.array(rays["origins"], dtype=np.float32).reshape(-1, 3)
    move = np.array(rays["moves"], dtype=np.float32).reshape(-1, 3)
    walls = np.array(rays["walls"], dtype=np.int32)
    expect = np.array(rays["results"], dtype=np.float64)
    physics_version = rays.get("physicsVersion", 1)
    limit = args.ray_limit or origin.shape[0]
    origin, move, walls, expect = origin[:limit], move[:limit], walls[:limit], expect[:limit]

    idx_np, used = gather_ray_candidates(origin, move, cells, n)
    q, s = idx_np.shape
    print(f"rays {q}, candidates mean {used.mean():.2f}, max {s}")

    dev = "cuda"
    ta = torch.from_numpy(a).to(dev)
    tb = torch.from_numpy((b - a).astype(np.float32)).to(dev)
    tc = torch.from_numpy((c - a).astype(np.float32)).to(dev)
    ta_abs = ta
    tb_abs = torch.from_numpy(b).to(dev)
    tc_abs = torch.from_numpy(c).to(dev)
    tny = torch.from_numpy(ny).to(dev)
    tidx = torch.from_numpy(np.ascontiguousarray(idx_np)).to(dev)
    to = torch.from_numpy(origin).to(dev)
    tm = torch.from_numpy(move).to(dev)
    tw = torch.from_numpy(walls).to(dev)
    out_f = torch.empty(q, device=dev, dtype=torch.float32)
    out_i = torch.empty(q, device=dev, dtype=torch.int32)
    grid = (triton.cdiv(q, 128),)
    for _ in range(2):
        ray_kernel[grid](ta, tb, tc, tny, tidx, to, tm, tw, out_f, out_i, q,
                         S=s, BLOCK=128, PHYSICS_VERSION=physics_version)
    torch.cuda.synchronize()
    t0 = time.perf_counter()
    for _ in range(5):
        ray_kernel[grid](ta, tb, tc, tny, tidx, to, tm, tw, out_f, out_i, q,
                         S=s, BLOCK=128, PHYSICS_VERSION=physics_version)
    torch.cuda.synchronize()
    elapsed = (time.perf_counter() - t0) / 5
    got = out_f.cpu().numpy()
    hit = expect >= 0
    ok = (np.isfinite(got) == hit) & (~hit | (got.astype(np.float64) == expect))
    print(f"ray fraction exact {int(ok.sum())}/{q}, {q / elapsed / 1e6:.1f}M rays/s")
    if not np.all(ok):
        bad = np.nonzero(~ok)[0][:10]
        for i in bad:
            print(f"  ray {i}: got {got[i]!r} want {expect[i]!r}")

    boxes = np.array(obb["boxes"], dtype=np.float32).reshape(-1, 15)
    candidates = obb["candidates"]
    matched = obb["matched"]
    limit = args.obb_limit or len(candidates)
    boxes, candidates, matched = boxes[:limit], candidates[:limit], matched[:limit]
    width = max(len(x) for x in candidates)
    idx_o = np.full((limit, width), n, dtype=np.int32)
    valid = np.zeros((limit, width), dtype=np.int32)
    for i, cand in enumerate(candidates):
        idx_o[i, :len(cand)] = cand
        valid[i, :len(cand)] = 1
    print(f"obb {limit}, candidates max {width}, matches {sum(len(x) for x in matched)}")

    tidx_o = torch.from_numpy(idx_o).to(dev)
    tvalid = torch.from_numpy(valid).to(dev)
    tbox = torch.from_numpy(boxes).to(dev)
    out_hit = torch.empty((limit, width), device=dev, dtype=torch.int32)
    total = limit * width
    grid_o = (triton.cdiv(total, 128),)
    for _ in range(2):
        obb_kernel[grid_o](ta_abs, tb_abs, tc_abs, tidx_o, tvalid, tbox, out_hit, total,
                           S=width, BLOCK=128)
    torch.cuda.synchronize()
    res = out_hit.cpu().numpy()
    good = 0
    for i in range(limit):
        got_hits = sorted(int(idx_o[i, j]) for j in range(width) if res[i, j])
        if got_hits == sorted(matched[i]):
            good += 1
    print(f"obb matched-set exact {good}/{limit}")
    return 0 if np.all(ok) and good == limit else 1


if __name__ == "__main__":
    sys.exit(main())
