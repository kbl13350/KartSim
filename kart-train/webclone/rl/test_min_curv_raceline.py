#!/usr/bin/env python3
"""Pure-CPU (ZERO GPU / ZERO CUDA) unit tests for TUMFTM 100% pure-geometry min-curv raceline."""
from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

WEBCLONE_DIR = Path(__file__).resolve().parents[1]
RL_DIR = WEBCLONE_DIR / "rl"
REPORTS_DIR = WEBCLONE_DIR / "local" / "reports"
if str(RL_DIR) not in sys.path:
    sys.path.insert(0, str(RL_DIR))

import build_min_curv_raceline as bmc  # noqa: E402


class TestMinCurvRaceline(unittest.TestCase):
    def test_1_synthetic_closed_oval_cuts_inside_and_respects_bounds(self) -> None:
        """Pure synthetic closed oval: verifies inside-apex sign, arc reduction, curvature drop, and hard bounds."""
        n = 200
        theta = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
        # In KartSim basis (fwd=(0,1), +right/LEFT=(1,0)), increasing theta with cx=R*sin, cz=R*cos turns RIGHT?
        # Check: at theta=0: p=(0, R), dp/dth=(R, 0) = +X; at theta=pi/2: p=(R, 0), dp/dth=(0, -R) = -Z.
        # fwd=(1, 0) -> r=(fz, -fx)=(0, -1)=-Z (LEFT!). So turning +X -> -Z IS a LEFT turn (`kappa > 0`)!
        rx_a, rz_b = 120.0, 80.0
        cx = rx_a * np.sin(theta)
        cz = rz_b * np.cos(theta)
        cy = np.zeros_like(cx)
        dx = np.roll(cx, -1) - np.roll(cx, 1)
        dz = np.roll(cz, -1) - np.roll(cz, 1)
        dh = np.hypot(dx, dz) + 1e-12
        fx, fz = dx / dh, dz / dh
        rx, rz = fz, -fx
        seg = np.hypot(np.roll(cx, -1) - cx, np.roll(cz, -1) - cz)
        ds = float(np.mean(seg))
        center = {
            "n_nodes": n,
            "ds_m": ds,
            "cx": cx,
            "cy": cy,
            "cz": cz,
            "fx": fx,
            "fz": fz,
            "rx": rx,
            "rz": rz,
        }
        # Asymmetric narrow pinch on left vs right
        safe_l = np.full(n, 8.0, dtype=np.float64)
        safe_l[40:60] = 3.5  # tight chicane pinch
        safe_r = np.full(n, 10.0, dtype=np.float64)

        sol = bmc.solve_min_curv_raceline(center, safe_l, safe_r, max_iters=3000)
        off_l = sol["opt_offset_left_m"]
        opt_lat = sol["opt_lat_m"]

        # 1) Hard box bounds respected at every single node
        self.assertTrue(np.all(off_l <= safe_l + 1e-9))
        self.assertTrue(np.all(off_l >= -safe_r - 1e-9))
        self.assertTrue(np.all(opt_lat >= -safe_l - 1e-9))
        self.assertTrue(np.all(opt_lat <= safe_r + 1e-9))
        # Pinch respected strictly
        self.assertLessEqual(float(np.max(off_l[40:60])), 3.5 + 1e-9)

        # 2) Pure LEFT oval (center_curv > 0 everywhere) -> cuts toward LEFT (+right) inside wall!
        self.assertTrue(np.all(sol["center_curv"] > 0.0))
        self.assertGreater(float(np.mean(off_l)), 5.0)
        # Engine g0_lat*100 sign (`opt_lat_m = -off_l`) must be NEGATIVE on a pure LEFT turn!
        self.assertLess(float(np.mean(opt_lat)), -5.0)

        # 3) Significant path shortening & objective decrease on pure convex oval
        self.assertGreater(float(sol["arc_saved_m"]), 30.0)
        self.assertLess(float(sol["obj_final"]), float(sol["obj_init"]))

        # 4) Synthetic closed rounded-square race circuit (4 straights + 4 tight 90-deg corners): >40% curvature reduction!
        corners = [
            (0.0, 0.0), (120.0, 0.0), (140.0, 20.0), (140.0, 140.0),
            (120.0, 160.0), (0.0, 160.0), (-20.0, 140.0), (-20.0, 20.0),
        ]
        c_pts = np.asarray(corners, dtype=np.float64)
        c_wrap = np.vstack([c_pts, c_pts[0:1]])
        seg_c = np.hypot(np.diff(c_wrap[:, 0]), np.diff(c_wrap[:, 1]))
        cs = np.concatenate([[0.0], np.cumsum(seg_c)])
        s_u = np.linspace(0.0, cs[-1], n, endpoint=False)
        wx = np.interp(s_u, cs, c_wrap[:, 0])
        wz = np.interp(s_u, cs, c_wrap[:, 1])
        wdx = np.roll(wx, -1) - np.roll(wx, 1)
        wdz = np.roll(wz, -1) - np.roll(wz, 1)
        wdh = np.hypot(wdx, wdz) + 1e-12
        wfx, wfz = wdx / wdh, wdz / wdh
        w_center = {
            "n_nodes": n,
            "ds_m": float(cs[-1] / n),
            "cx": wx,
            "cy": cy,
            "cz": wz,
            "fx": wfx,
            "fz": wfz,
            "rx": wfz,
            "rz": -wfx,
        }
        w_sol = bmc.solve_min_curv_raceline(w_center, np.full(n, 10.0), np.full(n, 10.0), max_iters=3000)
        self.assertGreater(float(w_sol["curv_energy_reduction_pct"]), 40.0)
        self.assertLess(float(w_sol["obj_final"]), float(w_sol["obj_init"]))

    def test_2_village_r01_real_geometry_build_and_safety_invariants(self) -> None:
        """Build village_R01 raceline into a temp dir and verify wall clearance, inner apex, and arc savings."""
        ad = bmc.find_track_asset_dir("village_R01")
        with tempfile.TemporaryDirectory(prefix="v210_raceline_") as td:
            out_npz = Path(td) / "village_R01_min_curv_raceline.npz"
            out_json = Path(td) / "village_R01_min_curv_raceline.json"
            summary = bmc.build_and_save_raceline(
                "village_R01",
                asset_dir=ad,
                out_npz=out_npz,
                out_json=out_json,
                margin_m=2.2,
            )
            self.assertTrue(out_npz.is_file())
            self.assertTrue(out_json.is_file())
            self.assertTrue(summary["scheme_a_verified"])
            self.assertTrue(summary["pure_geometry_only"])
            self.assertEqual(summary["bounds_violations"], 0)
            self.assertGreaterEqual(summary["min_wall_clearance_m"], 2.199)
            self.assertGreaterEqual(summary["arc_saved_m"], 50.0)
            self.assertGreater(summary["curv_energy_reduction_pct"], 30.0)
            self.assertGreaterEqual(summary["sharp_turn_inner_apex_match_pct"], 90.0)
            # Narrow tunnel sec 27-28 (7.26-7.95m half-width) must stay >= 2.2m off the wall!
            ks = summary["key_sections"]
            self.assertGreaterEqual(ks["narrow_sec27_28"]["min_clearance_m"], 2.2)

            # Verify load_min_curv_raceline round-trip (NumPy + CPU Torch)
            data_np = bmc.load_min_curv_raceline(out_npz)
            self.assertEqual(data_np["track_id"], "village_R01")
            self.assertEqual(int(data_np["opt_lat_m"].shape[0]), int(summary["n_frames"]))
            self.assertTrue(np.all(np.isfinite(data_np["opt_lat_m"])))
            self.assertTrue(np.all(data_np["opt_lat_m"] >= -data_np["safe_left_m"] - 1e-4))
            self.assertTrue(np.all(data_np["opt_lat_m"] <= data_np["safe_right_m"] + 1e-4))

            import torch

            data_t = bmc.load_min_curv_raceline(out_npz, device=torch.device("cpu"))
            self.assertIsInstance(data_t["opt_lat_m"], torch.Tensor)
            self.assertEqual(tuple(data_t["opt_lat_m"].shape), (int(summary["n_frames"]),))

    def test_3_exported_reports_artifacts_exist_and_are_valid(self) -> None:
        """Verify committed reports/village_R01_min_curv_raceline.{npz,json} exist and match schema."""
        npz_p = REPORTS_DIR / "village_R01_min_curv_raceline.npz"
        json_p = REPORTS_DIR / "village_R01_min_curv_raceline.json"
        self.assertTrue(npz_p.is_file(), f"Missing {npz_p}")
        self.assertTrue(json_p.is_file(), f"Missing {json_p}")
        meta = json.loads(json_p.read_text(encoding="utf-8"))
        self.assertEqual(meta["schema"], "v210_min_curv_raceline_v1")
        self.assertEqual(meta["bounds_violations"], 0)
        self.assertGreaterEqual(meta["min_wall_clearance_m"], 2.199)
        self.assertGreaterEqual(meta["arc_saved_m"], 50.0)
        d = bmc.load_min_curv_raceline(npz_p)
        for key in ("opt_lat_m", "safe_left_m", "safe_right_m", "curv"):
            self.assertEqual(int(d[key].shape[0]), int(meta["n_frames"]))
            self.assertTrue(np.all(np.isfinite(d[key])))

    def test_4_compute_raceline_align_bonus_numpy_and_torch_parity(self) -> None:
        """Verify compute_raceline_align_bonus formula, cyclic wrap, dp<=0 gate, and NumPy==Torch parity."""
        import torch

        opt = np.array([-8.0, 0.0, 6.0, 10.0], dtype=np.float32)
        fidx = np.array([0, 1, 2, 7, 4], dtype=np.int64)  # 7%4=3 (10.0), 4%4=0 (-8.0)
        lat = np.array([-8.0, 2.5, 11.5, 9.0, -8.0], dtype=np.float32)
        dp = np.array([2.0, 2.0, 2.0, 1.0, -0.5], dtype=np.float32)

        b_np = bmc.compute_raceline_align_bonus(fidx, lat, dp, opt, coef=0.015)
        expected = np.array(
            [
                0.015 * 2.0 * 1.0,           # exact match (-8 vs -8)
                0.015 * 2.0 * 0.5,           # 2.5m off -> 1 - 2.5/5 = 0.5
                0.0,                         # 5.5m off (> 5.0m band) -> 0.0
                0.015 * 1.0 * 0.8,           # 1.0m off (wrapped idx 7->3, tgt=10.0) -> 0.8
                0.0,                         # dp < 0 -> strictly 0.0 (zero reverse farming!)
            ],
            dtype=np.float32,
        )
        np.testing.assert_allclose(b_np, expected, atol=1e-6)

        b_t = bmc.compute_raceline_align_bonus(
            torch.as_tensor(fidx),
            torch.as_tensor(lat),
            torch.as_tensor(dp),
            torch.as_tensor(opt),
            coef=0.015,
        )
        np.testing.assert_allclose(b_t.numpy(), expected, atol=1e-6)

        # coef == 0 returns exact zeros
        z_t = bmc.compute_raceline_align_bonus(torch.as_tensor(fidx), torch.as_tensor(lat), torch.as_tensor(dp), torch.as_tensor(opt), coef=0.0)
        self.assertEqual(float(z_t.abs().max().item()), 0.0)

        # lookup_raceline_frame_idx cyclic Lap 1 & Lap 2 wrap parity
        progs = np.array([0.0, 1727.485, 3454.97, 5182.455], dtype=np.float32)
        i_np = bmc.lookup_raceline_frame_idx(progs, 3454.97, 754)
        i_t = bmc.lookup_raceline_frame_idx(torch.as_tensor(progs), 3454.97, 754)
        np.testing.assert_array_equal(i_np, i_t.numpy())
        self.assertEqual(int(i_np[0]), 0)
        self.assertEqual(int(i_np[2]), 0)
        self.assertAlmostEqual(int(i_np[1]), 377, delta=1)
        self.assertAlmostEqual(int(i_np[3]), 377, delta=1)

    def test_5_pure_lf_no_crlf(self) -> None:
        for p in (RL_DIR / "build_min_curv_raceline.py", RL_DIR / "test_min_curv_raceline.py"):
            self.assertNotIn(b"\r\n", p.read_bytes(), f"CRLF found in {p.name}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
