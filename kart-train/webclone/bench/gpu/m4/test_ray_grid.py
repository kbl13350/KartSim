"""#27 regression tests for scalar, vectorized, and GPU wheel rays."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

try:
    from .gpu_assets import worker_physics_version
    from .ray_grid import CELL_FACTOR, RayGrid
except ImportError:  # unittest discover -s bench/gpu/m4
    from gpu_assets import worker_physics_version
    from ray_grid import CELL_FACTOR, RayGrid


class TestRayPhysics(unittest.TestCase):
    def test_worker_version_slot(self):
        base = [""] * 38 + ["1"]  # noLink belongs to the preceding slot.
        self.assertEqual(worker_physics_version(base), 2)
        for version in (1, 2):
            self.assertEqual(worker_physics_version([*base, str(version)]), version)
        for invalid in ("", "0", "3", "1.5"):
            with self.assertRaisesRegex(ValueError, "physicsVersion"):
                worker_physics_version([*base, invalid])

    def _grid(self, triangle, cell, version):
        with tempfile.TemporaryDirectory() as folder:
            tris, cells = Path(folder) / "tris.json", Path(folder) / "cells.json"
            tris.write_text(json.dumps({"triangles": [triangle]}), encoding="utf-8")
            cells.write_text(json.dumps({"cells": [[cell, [0]]]}), encoding="utf-8")
            return RayGrid(tris, cells, physics_version=version)

    triangle = [320.05035, 26.849836, -1116.332, 320.03, 26.849836, -1086.332,
                400.0489, 46.84984, -1116.2775]
    origin = (328.1436, 29.667374, -1108.2222)
    move = (-0.095013484, -0.98609227, 0.13636135)
    expected = ((1, 0x3F52E633), (2, 0x3F52E631))

    def test_village_r01_triangle_1716(self):
        for version, bits in self.expected:
            grid = self._grid(self.triangle, 82 * CELL_FACTOR + 277, version)
            scalar = grid.query_best(self.origin, self.move, False)
            batch = grid.query_many([self.origin], [self.move], False)
            self.assertEqual(np.float32(scalar).view("u4"), bits)
            self.assertEqual(batch[0].view("u4"), bits)

    @unittest.skipUnless(importlib.util.find_spec("triton"), "Triton not installed")
    def test_live_wheel_kernel(self):
        import torch
        if not torch.cuda.is_available():
            self.skipTest("CUDA unavailable")
        m4 = Path(__file__).resolve().parent
        sys.path[:0] = [str(m4), str(m4.parent / "m2")]
        try:
            from k_live import query_rays_kernel
        finally:
            del sys.path[:2]

        def gpu(values, dtype=torch.float32):
            return torch.tensor(values, device="cuda", dtype=dtype)

        a, b, c = gpu(self.triangle).reshape(3, 3)
        fraction = gpu([0])
        index = gpu([-1], torch.int32)
        for version, bits in self.expected:
            query_rays_kernel[(1,)](
                gpu(self.origin), gpu(self.move), gpu([0], torch.int32), torch.empty_like(index),
                a, b - a, c - a, gpu([0.97]),
                gpu([0, 1], torch.int32), gpu([0], torch.int32),
                fraction, index, torch.zeros_like(index), 1, 82, 277, 1, 1,
                K=1, MAX_CELLS=1, NTRI=1, BLOCK=128, PHYSICS_VERSION=version,
            )
            self.assertEqual(index.item(), 0)
            self.assertEqual(fraction.view(torch.int32).item(), bits)

    def test_static_cutoff_asymmetry(self):
        for version in (1, 2):
            grid = self._grid([0, 0, 0, 0, 0, 1, 1, 0, 0], 0, version)
            for d in (np.float32(1e-4), np.float32(-1e-4)):
                origin, move = (0.25, d / 2, 0.25), (0, -d, 0)
                expected = np.inf if version == 2 and d > 0 else 0.5
                self.assertEqual(grid.query_best(origin, move, True), expected)
                self.assertEqual(grid.query_many([origin], [move], True)[0], expected)
