"""CPU port of the observation lidar in ``ray-grid.ts``.

The reference RL environment uses this for the 30 m ground probe and the
11-ray boundary lidar.  Physics queries still go through the Triton kernel in
``m3/query.py`` via ``live_queries.Scene``; this module only mirrors the
read-only observation grid so the CPU adapter does not need one GPU launch per
ray step.
"""

from __future__ import annotations

import json
import math

import numpy as np


def f(value) -> float:
    return float(np.float32(value))


CELL_FACTOR = 67108864
PARALLEL_EPSILON = f(0.0001)
FLOOR_NORMAL_Y = f(0.6499999761581421)
HEIGHT_EPSILON = 0.01


def cell_coordinate(value) -> int:
    return math.trunc(f(f(value) * f(0.25)))


def _cell(value, end):
    return np.trunc((np.minimum(value, end) * np.float32(0.25)).astype(np.float32)).astype(np.int64)


def _cell_max(value, end):
    return np.trunc((np.maximum(value, end) * np.float32(0.25)).astype(np.float32)).astype(np.int64)


def _cell_neg(value, end):
    return np.trunc((-np.maximum(value, end) * np.float32(0.25)).astype(np.float32)).astype(np.int64)


def _cell_neg_max(value, end):
    return np.trunc((-np.minimum(value, end) * np.float32(0.25)).astype(np.float32)).astype(np.int64)


class RayGrid:
    def __init__(self, tris_path: str, cells_path: str, *, physics_version: int = 2):
        self.physics_version = physics_version
        with open(tris_path, encoding="utf-8") as src:
            tris = json.load(src)["triangles"]
        self.tri = []
        self.wall = []
        for triangle in tris:
            ax, ay, az, bx, by, bz, cx, cy, cz = (f(x) for x in triangle[:9])
            self.tri.extend((
                ax, ay, az,
                f(bx - ax), f(by - ay), f(bz - az),
                f(cx - ax), f(cy - ay), f(cz - az),
            ))
            normal_y = math.sqrt(f(f(f(f(by - ay) * f(cz - az)) - f(f(bz - az) * f(cy - ay))) ** 2
                                  + f(f(f(bz - az) * f(cx - ax)) - f(f(bx - ax) * f(cz - az))) ** 2
                                  + f(f(f(bx - ax) * f(cy - ay)) - f(f(by - ay) * f(cx - ax))) ** 2))
            # The dump already carries the exact triangle normal through the
            # physics scene.  Recomputing it here only classifies walls, and the
            # same threshold is used by ray-grid.ts.
            nx = f(f(f(by - ay) * f(cz - az)) - f(f(bz - az) * f(cy - ay)))
            ny = f(f(f(bz - az) * f(cx - ax)) - f(f(bx - ax) * f(cz - az)))
            nz = f(f(f(bx - ax) * f(cy - ay)) - f(f(by - ay) * f(cx - ax)))
            if normal_y:
                ny = f(ny / normal_y)
            self.wall.append(1 if abs(ny) < FLOOR_NORMAL_Y else 0)

        keys = []
        occupants = []
        with open(cells_path, encoding="utf-8") as src:
            cells = json.load(src)["cells"]
        for key, members in cells:
            keys.append(int(key))
            occupants.append(list(map(int, members)))
        order = sorted(range(len(keys)), key=lambda i: keys[i])
        keys = [keys[i] for i in order]
        occupants = [occupants[i] for i in order]

        self.x0 = self.y0 = 0
        self.width = self.height = 0
        if keys:
            decoded = []
            for key in keys:
                x = round(key / CELL_FACTOR)
                y = key - x * CELL_FACTOR
                if x * CELL_FACTOR + y != key:
                    raise ValueError(f"RayGrid cannot decode cell key {key}")
                decoded.append((x, y))
            xs = [x for x, _ in decoded]
            ys = [y for _, y in decoded]
            self.x0, self.y0 = min(xs), min(ys)
            self.width = max(xs) - self.x0 + 1
            self.height = max(ys) - self.y0 + 1

        self.start = [0] * (self.width * self.height + 1)
        for (x, y), members in zip(decoded, occupants):
            self.start[(y - self.y0) * self.width + (x - self.x0) + 1] = len(members)
        for i in range(1, len(self.start)):
            self.start[i] += self.start[i - 1]
        self.items = [0] * self.start[-1]
        for (x, y), members in zip(decoded, occupants):
            at = self.start[(y - self.y0) * self.width + (x - self.x0)]
            self.items[at:at + len(members)] = members

        self.cell_min_y = [float("inf")] * (self.width * self.height)
        self.cell_max_y = [float("-inf")] * (self.width * self.height)
        for (x, y), members in zip(decoded, occupants):
            if not members:
                continue
            low, high = float("inf"), float("-inf")
            for index in members:
                o = index * 9
                ay = self.tri[o + 1]
                by = ay + self.tri[o + 4]
                cy = ay + self.tri[o + 7]
                low = min(low, ay, by, cy)
                high = max(high, ay, by, cy)
            cell = (y - self.y0) * self.width + (x - self.x0)
            self.cell_min_y[cell] = low
            self.cell_max_y[cell] = high

        self.np_tri = np.asarray(self.tri, dtype=np.float32).reshape(-1, 9)
        self.np_wall = np.asarray(self.wall, dtype=bool)
        self.np_start = np.asarray(self.start, dtype=np.int64)
        self.np_items = np.asarray(self.items, dtype=np.int32)
        self.np_min_y = np.asarray(self.cell_min_y, dtype=np.float32)
        self.np_max_y = np.asarray(self.cell_max_y, dtype=np.float32)
        self.np_keys = np.asarray(keys, dtype=np.int64)

    def _cell_ranges(self, origin, move):
        origin = np.asarray(origin, dtype=np.float32).reshape(-1, 3)
        move = np.asarray(move, dtype=np.float32).reshape(-1, 3)
        ox, oy, oz = origin[:, 0], origin[:, 1], origin[:, 2]
        mx, my, mz = move[:, 0], move[:, 1], move[:, 2]
        ex = np.float32(ox + mx)
        ez = np.float32(oz + mz)
        ey = np.float32(oy + my)
        ray_min = np.minimum(oy, ey) - HEIGHT_EPSILON
        ray_max = np.maximum(oy, ey) + HEIGHT_EPSILON
        min_x = np.maximum(_cell(origin[:, 0], ex), self.x0) - self.x0
        max_x = np.minimum(_cell_max(origin[:, 0], ex), self.x0 + self.width - 1) - self.x0
        min_y = np.maximum(_cell_neg(origin[:, 2], ez), self.y0) - self.y0
        max_y = np.minimum(_cell_neg_max(origin[:, 2], ez), self.y0 + self.height - 1) - self.y0
        # A non-finite pose (e.g. after falling out of the world) can turn the
        # cell bounds into extreme negative integers; two negatives multiply
        # back into a huge positive span and index far outside the grid.
        bad = ~(np.isfinite(origin).all(axis=1)
                & np.isfinite(move).all(axis=1))
        min_x[bad] = 1
        max_x[bad] = 0
        min_y[bad] = 1
        max_y[bad] = 0
        return (origin, move, min_x.astype(np.int64), max_x.astype(np.int64),
                min_y.astype(np.int64), max_y.astype(np.int64), ray_min, ray_max)

    def _candidates(self, origin, move, include_walls):
        (origin, move, min_x, max_x, min_y, max_y,
         ray_min, ray_max) = self._cell_ranges(origin, move)
        q = origin.shape[0]
        if q == 0:
            return np.zeros(0, np.int64), np.zeros(0, np.int64)
        span_x = np.maximum(max_x - min_x + 1, 0)
        span_y = np.maximum(max_y - min_y + 1, 0)
        ncells = span_x * span_y
        total_cells = int(ncells.sum())
        if total_cells == 0:
            return np.zeros(0, np.int64), np.zeros(0, np.int64)
        rid = np.repeat(np.arange(q, dtype=np.int64), ncells)
        k = np.arange(total_cells, dtype=np.int64)
        k -= np.repeat(np.cumsum(ncells) - ncells, ncells)
        sx = span_x[rid]
        cx = min_x[rid] + k % sx
        cy = min_y[rid] + k // sx
        cell = cy * self.width + cx
        keep = ~((self.np_max_y[cell] < ray_min[rid])
                 | (ray_max[rid] < self.np_min_y[cell]))
        if not keep.any():
            return np.zeros(0, np.int64), np.zeros(0, np.int64)
        rid, cell = rid[keep], cell[keep]
        starts = self.np_start[cell]
        ends = self.np_start[cell + 1]
        counts = ends - starts
        total = int(counts.sum())
        if total == 0:
            return np.zeros(0, np.int64), np.zeros(0, np.int64)
        rid = np.repeat(rid, counts)
        base = np.repeat(starts - (np.cumsum(counts) - counts), counts)
        pos = base + np.arange(total, dtype=np.int64)
        tri = self.np_items[pos]
        allow = np.asarray(include_walls)[rid] | (~self.np_wall[tri])
        # Duplicate candidates do not change the minimum fraction, so no
        # ``np.unique`` sort is needed on the hot lidar path.
        return rid[allow], tri[allow].astype(np.int64)

    def _ray_sum(self, x, y, z):
        # Scalar products were already rounded. Arrays use NumPy float32 adds.
        if self.physics_version == 1:
            return np.float32(np.float32(x + y) + z)
        return np.float32(np.float32(x + z) + y)

    def query_best(self, origin, movement, include_walls: bool) -> float:
        positive_epsilon = PARALLEL_EPSILON if self.physics_version == 1 else 0.0001
        ox, oy, oz = (f(x) for x in origin)
        mx, my, mz = (f(x) for x in movement)
        end_x = f(ox + mx)
        end_z = f(oz + mz)
        end_y = f(oy + my)
        ray_min_y = min(oy, end_y) - HEIGHT_EPSILON
        ray_max_y = max(oy, end_y) + HEIGHT_EPSILON
        min_x = max(cell_coordinate(min(ox, end_x)), self.x0) - self.x0
        max_x = min(cell_coordinate(max(ox, end_x)), self.x0 + self.width - 1) - self.x0
        min_y = max(cell_coordinate(-max(oz, end_z)), self.y0) - self.y0
        max_y = min(cell_coordinate(-min(oz, end_z)), self.y0 + self.height - 1) - self.y0
        best = float("inf")
        seen = set()
        for y in range(min_y, max_y + 1):
            base = y * self.width
            for x in range(min_x, max_x + 1):
                cell = base + x
                if (self.cell_max_y[cell] < ray_min_y
                        or ray_max_y < self.cell_min_y[cell]):
                    continue
                for at in range(self.start[cell], self.start[cell + 1]):
                    index = self.items[at]
                    if index in seen:
                        continue
                    seen.add(index)
                    if not include_walls and self.wall[index]:
                        continue
                    o = index * 9
                    abx, aby, abz = self.tri[o + 3:o + 6]
                    acx, acy, acz = self.tri[o + 6:o + 9]
                    px = f(f(my * acz) - f(mz * acy))
                    py = f(f(mz * acx) - f(mx * acz))
                    pz = f(f(mx * acy) - f(my * acx))
                    det = float(self._ray_sum(f(abx * px), f(aby * py), f(abz * pz)))
                    if det > -PARALLEL_EPSILON and det < positive_epsilon:
                        continue
                    inv = f(1 / det)
                    sx = f(ox - self.tri[o])
                    sy = f(oy - self.tri[o + 1])
                    sz = f(oz - self.tri[o + 2])
                    u = f(float(self._ray_sum(f(sx * px), f(sy * py), f(sz * pz))) * inv)
                    if u < 0 or u > 1:
                        continue
                    cx = f(f(sy * abz) - f(sz * aby))
                    cy = f(f(sz * abx) - f(sx * abz))
                    cz = f(f(sx * aby) - f(sy * abx))
                    v = f(float(self._ray_sum(f(mx * cx), f(my * cy), f(mz * cz))) * inv)
                    if v < 0 or f(u + v) > 1:
                        continue
                    fraction = f(float(self._ray_sum(f(acx * cx), f(acy * cy), f(acz * cz))) * inv)
                    if 0 <= fraction <= 1 and not fraction > best:
                        best = fraction
        return best

    def query_many(self, origin, movement, include_walls):
        """Vectorised ``query_best`` for a batch of rays.

        ``include_walls`` may be a bool per ray.  Duplicate candidates do not
        change the minimum fraction, so they are collapsed per ray first.
        """
        origin = np.asarray(origin, dtype=np.float32).reshape(-1, 3)
        movement = np.asarray(movement, dtype=np.float32).reshape(-1, 3)
        walls = np.asarray(include_walls).reshape(-1)
        q = origin.shape[0]
        if walls.size == 1 and q != 1:
            walls = np.full(q, bool(walls[0]))
        best = np.full(q, np.inf, dtype=np.float32)
        if not q:
            return best
        rid, tri = self._candidates(origin, movement, walls)
        if not rid.size:
            return best
        tri_data = self.np_tri[tri]
        a = tri_data[:, 0:3]
        ab = tri_data[:, 3:6]
        ac = tri_data[:, 6:9]
        ox = origin[rid, 0]
        oy = origin[rid, 1]
        oz = origin[rid, 2]
        mx = movement[rid, 0]
        my = movement[rid, 1]
        mz = movement[rid, 2]
        px = (np.float32(my * ac[:, 2]) - np.float32(mz * ac[:, 1])).astype(np.float32)
        py = (np.float32(mz * ac[:, 0]) - np.float32(mx * ac[:, 2])).astype(np.float32)
        pz = (np.float32(mx * ac[:, 1]) - np.float32(my * ac[:, 0])).astype(np.float32)
        det = self._ray_sum(ab[:, 0] * px, ab[:, 1] * py, ab[:, 2] * pz)
        positive = det >= PARALLEL_EPSILON if self.physics_version == 1 else det > PARALLEL_EPSILON
        ok = (det <= -PARALLEL_EPSILON) | positive
        inv = np.zeros_like(det)
        np.divide(np.float32(1.0), det, out=inv, where=ok)
        sx = (ox - a[:, 0]).astype(np.float32)
        sy = (oy - a[:, 1]).astype(np.float32)
        sz = (oz - a[:, 2]).astype(np.float32)
        u = self._ray_sum(sx * px, sy * py, sz * pz) * inv
        ok &= (u >= 0) & (u <= 1)
        cx = (np.float32(sy * ab[:, 2]) - np.float32(sz * ab[:, 1])).astype(np.float32)
        cy = (np.float32(sz * ab[:, 0]) - np.float32(sx * ab[:, 2])).astype(np.float32)
        cz = (np.float32(sx * ab[:, 1]) - np.float32(sy * ab[:, 0])).astype(np.float32)
        v = self._ray_sum(mx * cx, my * cy, mz * cz) * inv
        ok &= (v >= 0) & ((u + v) <= 1)
        frac = self._ray_sum(ac[:, 0] * cx, ac[:, 1] * cy, ac[:, 2] * cz) * inv
        ok &= (frac >= 0) & (frac <= 1)
        if ok.any():
            np.minimum.at(best, rid[ok], frac[ok])
        return best

    def floor_y(self, surface, x, y_top, z, depth):
        hit = self.query_best((x, y_top, z), (0, -depth, 0), False)
        return y_top - depth * hit if hit <= 1 else float("nan")
