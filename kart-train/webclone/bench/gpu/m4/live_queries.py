"""Live ray queries for the GPU tick.

The trace-based engine stages recorded hits.  This module replaces them with
queries against a dumped scene (triangles + 4 m XZ cells).  It currently covers
the standard-road path: the 2 special-road probes, the 4 wheel probes and the
supplemental wheel-recovery probes.  OBB hits are not generated yet.

Ray selection must stay identical to ``physref``; the gate in
``check_live_queries.py`` replays every recorded substep with this stream and
compares the full state afterwards.
"""

from __future__ import annotations

import json
import sys

import numpy as np
import torch
import triton

sys.path.insert(0, ".")
sys.path.insert(0, "m2")
sys.path.insert(0, "m3")

from physref import QueryStream, RayHit  # noqa: E402
from query import ray_kernel  # noqa: E402
from road_factor import from_tag as road_factor_from_tag  # noqa: E402

SURFACE_CODES = {None: 0, "MR": 1, "HW": 2, "dirt": 3, "slip": 4, "bcharge": 5,
                 "점프": 6, "리셋": 7}


def surface_code_from_tag(tag: str | None) -> int:
    if tag is None:
        return 0
    if tag.startswith("MR"):
        return 1
    if tag.startswith("HW"):
        return 2
    return SURFACE_CODES.get(tag, 9)


def _triangle_normal(a, b, c):
    ab = (b - a).astype(np.float32)
    ac = (c - a).astype(np.float32)
    x = np.float32(np.float32(ab[1] * ac[2]) - np.float32(ab[2] * ac[1]))
    y = np.float32(np.float32(ab[2] * ac[0]) - np.float32(ab[0] * ac[2]))
    z = np.float32(np.float32(ab[0] * ac[1]) - np.float32(ab[1] * ac[0]))
    length = np.float32(np.sqrt(np.float32(
        np.float32(np.float32(x * x) + np.float32(y * y)) + np.float32(z * z))))
    if length == 0:
        return np.zeros(3, np.float32)
    return np.array([np.float32(x / length), np.float32(y / length),
                     np.float32(z / length)], np.float32)


def cell_coord(values):
    return np.trunc((values * np.float32(0.25)).astype(np.float32)).astype(np.int64)


class Scene:
    """Static triangles plus the game's 4 m XZ cell grid."""

    physics_version = 2

    def __init__(self, tris_path: str, cells_path: str, device="cuda"):
        tris = json.load(open(tris_path, encoding="utf-8"))
        self._raw_tris = tris["triangles"]
        cells = json.load(open(cells_path, encoding="utf-8"))
        a = np.array([t[:3] for t in tris["triangles"]], dtype=np.float32)
        b = np.array([t[3:6] for t in tris["triangles"]], dtype=np.float32)
        c = np.array([t[6:9] for t in tris["triangles"]], dtype=np.float32)
        # Columns 10/11 are optional so older 9/10-column dumps still load.
        self.surface = [t[10] if len(t) > 10 and isinstance(t[10], str) else None
                        for t in tris["triangles"]]
        self.rail = [t[11] if len(t) > 11 and isinstance(t[11], str) else None
                     for t in tris["triangles"]]
        self.code = np.asarray([surface_code_from_tag(tag) for tag in self.surface],
                               np.int32)
        self.factor = np.asarray([road_factor_from_tag(tag) for tag in self.surface],
                                 np.float32)
        self.rail_flag = np.asarray([1 if tag is not None else 0 for tag in self.rail],
                                    np.int32)
        self.count = a.shape[0]
        self.a = a
        self.normal = np.stack([_triangle_normal(a[i], b[i], c[i])
                                for i in range(self.count)])
        self.normal_y = np.abs(self.normal[:, 1]).astype(np.float32)

        keys = np.array([c[0] for c in cells["cells"]], dtype=np.int64)
        occupancy = [np.array(c[1], dtype=np.int32) for c in cells["cells"]]
        order = np.argsort(keys)
        self.keys = keys[order]
        self.starts = np.zeros(len(self.keys) + 1, dtype=np.int64)
        self.starts[1:] = np.cumsum([len(occupancy[i]) for i in order])
        self.owners = np.concatenate([occupancy[i] for i in order]).astype(np.int32) \
            if self.keys.size else np.zeros(0, np.int32)

        self.dev = device

        def pad(value):
            return np.vstack([value, np.zeros((1, 3), np.float32)])

        ta = pad(a)
        tb = pad(b)
        self.t_a = torch.tensor(ta, device=device)
        self.t_ab = torch.tensor((tb - ta).astype(np.float32), device=device)
        self.t_ac = torch.tensor(pad(c) - ta, device=device)
        self.t_ny = torch.tensor(np.concatenate([self.normal_y, np.zeros(1, np.float32)]),
                                 device=device)
        self.t_normal = torch.tensor(pad(self.normal), device=device)
        self.t_surface = torch.tensor(np.append(self.code, np.int32(9)),
                                      device=device, dtype=torch.int32)
        self.t_factor = torch.tensor(np.append(self.factor, np.float32(1.0)),
                                     device=device, dtype=torch.float32)

        # Dense 4 m cell grid for the GPU ray kernel.  Cells outside the dump
        # are simply empty; out-of-range lookups are masked in the kernel.
        if keys.size:
            decoded = []
            for key in self.keys:
                cx = int(round(int(key) / 67108864))
                cy = int(key) - cx * 67108864
                decoded.append((cx, cy))
            xs = [cx for cx, _cy in decoded]
            ys = [cy for _cx, cy in decoded]
            self.gx0, self.gy0 = min(xs), min(ys)
            self.gw = max(xs) - self.gx0 + 1
            self.gh = max(ys) - self.gy0 + 1
            slots = self.gw * self.gh
            counts = np.zeros(slots, dtype=np.int32)
            cell_of = []
            for (cx, cy), start, end in zip(decoded, self.starts[:-1],
                                            self.starts[1:]):
                cell = (cy - self.gy0) * self.gw + (cx - self.gx0)
                cell_of.append(cell)
                counts[cell] = end - start
            off = np.zeros(slots + 1, dtype=np.int32)
            np.cumsum(counts, out=off[1:])
            items = np.empty(int(off[-1]), dtype=np.int32)
            for (cx, cy), start, end in zip(decoded, self.starts[:-1],
                                            self.starts[1:]):
                cell = (cy - self.gy0) * self.gw + (cx - self.gx0)
                items[off[cell]:off[cell + 1]] = self.owners[start:end]
            self.cell_max = int(counts.max()) if counts.size else 0
            self.grid_off = torch.tensor(off, device=device, dtype=torch.int32)
            self.grid_items = torch.tensor(items, device=device, dtype=torch.int32)
        else:
            self.gx0 = self.gy0 = 0
            self.gw = self.gh = 0
            self.cell_max = 0
            self.grid_off = torch.zeros(1, device=device, dtype=torch.int32)
            self.grid_items = torch.zeros(0, device=device, dtype=torch.int32)

    def gather(self, origin, move):
        """Candidate triangle indices per ray, padded to a common width."""
        origin = np.asarray(origin, dtype=np.float32).reshape(-1, 3)
        move = np.asarray(move, dtype=np.float32).reshape(-1, 3)
        q = origin.shape[0]
        end = (origin + move).astype(np.float32)
        x0 = cell_coord(np.minimum(origin[:, 0], end[:, 0]))
        x1 = cell_coord(np.maximum(origin[:, 0], end[:, 0]))
        y0 = cell_coord(-np.maximum(origin[:, 2], end[:, 2]))
        y1 = cell_coord(-np.minimum(origin[:, 2], end[:, 2]))
        ncells = (x1 - x0 + 1) * (y1 - y0 + 1)
        ray_parts, tri_parts = [], []
        for k in range(int(ncells.max()) if q else 0):
            active = np.nonzero(k < ncells)[0]
            if active.size == 0:
                break
            span_x = x1[active] - x0[active] + 1
            kx = k % span_x
            ky = k // span_x
            key = (x0[active] + kx) * 67108864 + (y0[active] + ky)
            pos = np.minimum(np.searchsorted(self.keys, key), len(self.keys) - 1)
            found = self.keys[pos] == key
            if not found.any():
                continue
            ray = active[found]
            cell = pos[found]
            starts = self.starts[cell]
            counts = self.starts[cell + 1] - starts
            total = int(counts.sum())
            if total == 0:
                continue
            rid = np.repeat(ray, counts)
            base = np.repeat(starts - (np.cumsum(counts) - counts), counts)
            at = base + np.arange(total, dtype=np.int64)
            ray_parts.append(rid)
            tri_parts.append(self.owners[at].astype(np.int64))
        if q == 0:
            return np.zeros((0, 1), np.int32), np.zeros(0, np.int64)
        if not ray_parts:
            return np.full((q, 1), self.count, dtype=np.int32), np.zeros(q, np.int64)
        rid = np.concatenate(ray_parts)
        tri = np.concatenate(tri_parts)
        key = rid * (self.count + 1) + tri
        key = np.unique(key)
        rid = key // (self.count + 1)
        tri = key % (self.count + 1)
        widths = np.bincount(rid, minlength=q)
        width = max(1, int(widths.max()))
        idx = np.full((q, width), self.count, dtype=np.int32)
        order = np.argsort(rid, kind="stable")
        col = np.arange(rid.size) - np.repeat(np.cumsum(widths) - widths, widths)
        idx[rid[order], col] = tri[order]
        return idx, widths.astype(np.int64)

    def rays(self, origin, move, walls):
        origin = np.asarray(origin, dtype=np.float32).reshape(-1, 3)
        move = np.asarray(move, dtype=np.float32).reshape(-1, 3)
        walls = np.asarray(walls, dtype=np.int32).reshape(-1)
        idx, _used = self.gather(origin, move)
        q, s = idx.shape
        frac = torch.empty(q, device=self.dev, dtype=torch.float32)
        best = torch.empty(q, device=self.dev, dtype=torch.int32)
        if q:
            ray_kernel[(triton.cdiv(q, 128),)](
                self.t_a, self.t_ab, self.t_ac, self.t_ny,
                torch.tensor(np.ascontiguousarray(idx), device=self.dev, dtype=torch.int32),
                torch.tensor(origin, device=self.dev),
                torch.tensor(move, device=self.dev),
                torch.tensor(walls, device=self.dev, dtype=torch.int32),
                frac, best, q, S=s, BLOCK=128, PHYSICS_VERSION=self.physics_version,
            )
        packed = torch.stack((frac, best.to(torch.float32))).cpu().numpy()
        return origin, move, packed[0], packed[1].astype(np.int32)

    def hit_dict(self, origin, move, fraction, index):
        point = np.array([np.float32(origin[k] + np.float32(move[k] * fraction))
                          for k in range(3)], np.float32)
        normal = self.normal[int(index)]
        attrs = {}
        surface = self.surface[int(index)]
        if surface is not None:
            attrs["surface"] = surface
        rail = self.rail[int(index)]
        if rail is not None:
            attrs["rail"] = rail
        return {
            "p": [float(point[0]), float(point[1]), float(point[2])],
            "n": [float(normal[0]), float(normal[1]), float(normal[2])],
            "sv": [0.0, 0.0, 0.0],
            "aux": [0.0, 1.0, 0.0],
            "f": float(fraction),
            "a": attrs,
            "obs": False,
        }


class LiveQueryStream(QueryStream):
    """A ``QueryStream`` that performs each ray against the dumped scene."""

    def __init__(self, scene: Scene, obb_hits=None):
        super().__init__([])
        self.scene = scene
        self.requests = []
        self.results = []
        self._obb_hits = [] if obb_hits is None else list(obb_hits)
        self._obb_at = 0

    def ray(self, origin=None, move=None, walls=None):
        if origin is None or move is None:
            raise RuntimeError("live query needs the ray origin and movement")
        self.requests.append((
            [origin.x, origin.y, origin.z],
            [move.x, move.y, move.z],
            bool(walls),
        ))
        o, m, fraction, index = self.scene.rays(
            [[origin.x, origin.y, origin.z]], [[move.x, move.y, move.z]],
            [1 if walls else 0])
        if not np.isfinite(fraction[0]):
            self.results.append(None)
            return None
        hit = self.scene.hit_dict(o[0], m[0], fraction[0], index[0])
        self.results.append(hit)
        return RayHit(hit)

    def obb(self):
        if self._obb_at >= len(self._obb_hits):
            return []
        hits = self._obb_hits[self._obb_at]
        self._obb_at += 1
        return hits
