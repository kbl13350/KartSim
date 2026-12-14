#!/usr/bin/env python3
"""V23 Phase 2 Pure-CPU Unit & Integration Tests for `train_rejoin_policy.py` (ZERO GPU / ZERO CUDA).

Run strictly under `CUDA_VISIBLE_DEVICES=""` to verify:
  1. `compute_rejoin_goal_token_12d`: exact body-local frame rotation (e.g. 90 deg heading),
     smooth +/-pi yaw wrap, zero-error identity, and NaN/Inf clamping.
  2. `check_rejoin_manifold_hit`, `compute_rejoin_potential`, and `compute_rejoin_reward`:
     exact 6-DoF boundary gating (`0.30m / 1.8 deg / 0.05 rad / 6.0 km/h / nitro >= star / clean`),
     dense shaping sign, and terminal reward math.
  3. `V23RejoinActorCritic` (`lite` ~1.26M params): `135-d` forward/backward, `forward_actor_only`
     and `forward_critic_only` exact parity, strict FP32 Critic, and `load_v23_rejoin_policy` round-trip.
  4. STRICT Scheme A guard, `build_ref_manifold_and_snapshot_bank`, `apply_rejoin_state_perturbation`,
     and pure-CPU end-to-end short-horizon PPO producing reloadable `rejoin_v23_best.pt` + CSV.
  5. CLI parser and pure LF line-ending hygiene.
"""
from __future__ import annotations

import math
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any

# Hard Local Silent Iron Rule: enforce pure CPU before importing torch
os.environ["CUDA_VISIBLE_DEVICES"] = ""

import numpy as np
import torch

RL_DIR = Path(__file__).resolve().parent
WEBCLONE_DIR = RL_DIR.parent
GPU_DIR = WEBCLONE_DIR / "bench" / "gpu"
M4_DIR = GPU_DIR / "m4"
for _p in (str(RL_DIR), str(M4_DIR), str(GPU_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from train_rejoin_policy import (  # noqa: E402
    V23_REJOIN_BASE_OBS_DIM,
    V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS,
    V23_REJOIN_GAUGE_SCHEMA,
    V23_REJOIN_GOAL_DIM,
    V23_REJOIN_HORIZON_TICKS,
    V23_REJOIN_NUM_HEADS,
    V23_REJOIN_OBS_DIM,
    RefManifoldTable,
    V23RejoinActorCritic,
    apply_rejoin_state_perturbation,
    assert_rejoin_scheme_a_clean,
    basis_xz_from_yaw,
    build_parser,
    build_ref_manifold_and_snapshot_bank,
    build_rejoin_obs_135_from_state,
    build_v23_rejoin_model,
    check_rejoin_manifold_hit,
    compute_curriculum_scale,
    compute_perpendicular_manifold_error,
    compute_rejoin_goal_token_12d,
    compute_rejoin_potential,
    compute_rejoin_reward,
    compute_single_tube_drift_gauge,
    compute_weighted_masked_entropy,
    concat_rejoin_obs_135,
    extract_rejoin_env_state_batch,
    init_rejoin_model_from_rejoin_ckpt,
    init_rejoin_model_from_rl_ckpt,
    load_v23_rejoin_policy,
    lookup_receding_target_ticks,
    save_v23_rejoin_checkpoint,
    train_rejoin_policy,
    wrap_angle_rad,
)
from macro_toggle_adapter import V22ToggleEnvAdapter, export_8ms_replay_json  # noqa: E402


# ---------------------------------------------------------------------------
# Pure-CPU Deterministic Mock VecEnv for End-to-End Rejoin PPO Test
# ---------------------------------------------------------------------------
class _MockRejoinVecEnv:
    """Minimal pure-CPU deterministic mock supporting `V22ToggleEnvAdapter(ar=1, 8-head, 123-d)`."""

    def __init__(self, B: int = 4, *, finish_line_prog: float = 500.0) -> None:
        self.envs = int(B)
        self.device = torch.device("cpu")
        self.auto_reset = False
        self.max_steps = 20000
        self.official_max_steps = 20000
        self.env_laps = 2
        self.lap_length = float(finish_line_prog) / 2.0
        self.total_route_m = float(finish_line_prog)
        self.finish_line_prog = float(finish_line_prog)
        self.slot_cap = 2
        self.item_mode = False
        self.team_booster = False
        self.dual_auto = False
        self.dual_boost_auto = False
        self.drift_max_gauge = 3740.0
        self.inst_gauge_len = 1000.0
        self.inst_min_usable = 300.0
        self.charger_dur = 3000.0

        s = {
            "pos": torch.zeros((B, 3), dtype=torch.float32),
            "vel": torch.zeros((B, 3), dtype=torch.float32),
            "ang": torch.zeros((B, 3), dtype=torch.float32),
            "right": torch.tensor([[1.0, 0.0, 0.0]] * B, dtype=torch.float32),
            "forward": torch.tensor([[0.0, 0.0, 1.0]] * B, dtype=torch.float32),
            "up": torch.tensor([[0.0, 1.0, 0.0]] * B, dtype=torch.float32),
            "hit": torch.ones((B, 4), dtype=torch.float32),
            "grounded": torch.ones((B,), dtype=torch.float32),
        }
        self.live_device = types.SimpleNamespace(
            s=s,
            n_pack=torch.zeros((90, B), dtype=torch.float32),
            f_pack=torch.zeros((34, B), dtype=torch.float32),
        )
        self.pos_lo = torch.zeros((B, 3), dtype=torch.float32)
        self.vel_lo = torch.zeros((B, 3), dtype=torch.float32)
        self.drift_time = torch.zeros((B,), dtype=torch.float64)
        self.drift_dir = torch.zeros((B,), dtype=torch.int32)
        self.nitro = torch.ones((B,), dtype=torch.int32)
        self.speed_slots = torch.full((B, 2), 6, dtype=torch.int32)
        self.slot_dis = torch.zeros((B, 2), dtype=torch.int32)
        self.wall_flag = torch.zeros((B,), dtype=torch.int32)
        self.dec_wall = torch.zeros((B,), dtype=torch.int32)
        self.rescues = torch.zeros((B,), dtype=torch.int32)
        self.dec_rescued = torch.zeros((B,), dtype=torch.int32)
        self.official = torch.ones((B,), dtype=torch.int32)
        self.now_ms = torch.zeros((B,), dtype=torch.float64)
        self.start_at = torch.zeros((B,), dtype=torch.float64)
        self.charger_exp = torch.zeros((B,), dtype=torch.float64)
        self.route_sec = torch.zeros((B,), dtype=torch.int32)
        self.route_lap = torch.ones((B,), dtype=torch.int32)
        self.route_local = torch.zeros((B,), dtype=torch.float32)
        self.route_dist = torch.zeros((B,), dtype=torch.float32)
        self.ended = torch.zeros((B,), dtype=torch.int32)
        self.race_ms = torch.zeros((B,), dtype=torch.float32)
        self.tail_buf = torch.zeros((B, 6), dtype=torch.float32)
        self.obs_buf = torch.zeros((B, 160), dtype=torch.float32)
        self.final_obs_buf = torch.zeros((B, 160), dtype=torch.float32)
        self.gpu_meta = None

    def reset(self, force_official: bool | None = None) -> torch.Tensor:
        self._run_reset_And_observe(None, force_official)
        return self.obs_buf.clone()

    def _run_reset_And_observe(
        self,
        mask_i32: torch.Tensor | None,
        force_official: bool | None,
        *,
        observe: bool = True,
        clear_ordered: bool = True,
    ) -> None:
        idxs = list(range(self.envs)) if mask_i32 is None else [
            i for i in range(self.envs) if int(mask_i32[i].item()) != 0
        ]
        for i in idxs:
            self.live_device.s["pos"][i].zero_()
            self.live_device.s["vel"][i] = torch.tensor([0.0, 0.0, 50.0])
            self.live_device.s["ang"][i].zero_()
            self.live_device.s["right"][i] = torch.tensor([1.0, 0.0, 0.0])
            self.live_device.s["forward"][i] = torch.tensor([0.0, 0.0, 1.0])
            self.live_device.s["up"][i] = torch.tensor([0.0, 1.0, 0.0])
            self.live_device.s["hit"][i].fill_(1.0)
            self.live_device.s["grounded"][i] = 1.0
            self.live_device.n_pack[:, i].zero_()
            self.live_device.n_pack[3, i] = 1500.0
            self.live_device.n_pack[52, i] = 50.0
            self.live_device.n_pack[57, i] = 180.0
            self.live_device.f_pack[:, i].zero_()
            self.pos_lo[i].zero_()
            self.vel_lo[i].zero_()
            self.nitro[i] = 1
            self.wall_flag[i] = 0
            self.dec_wall[i] = 0
            self.rescues[i] = 0
            self.dec_rescued[i] = 0
            self.route_dist[i] = 0.0
            self.route_local[i] = 0.0
            self.ended[i] = 0
            self.race_ms[i] = 0.0

    def step_want_keys(
        self,
        wk: torch.Tensor,
        *,
        copy: bool = False,
        solver_fast: bool = False,
        active_mask: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        B = self.envs
        wk_i = wk.to(dtype=torch.int32)
        for i in range(B):
            if active_mask is not None and int(active_mask[i].item()) == 0:
                continue
            if int(self.ended[i].item()) != 0:
                continue
            row = wk_i[i]
            l_v = 1.0 if int(row[2].item()) > 0 else 0.0
            r_v = 1.0 if int(row[3].item()) > 0 else 0.0
            dr_v = 1.0 if int(row[4].item()) > 0 else 0.0
            bo_v = 1.0 if int(row[5].item()) > 0 else 0.0

            steer = (r_v - l_v) * 0.02
            fwd = self.live_device.s["forward"][i]
            yaw = math.atan2(float(fwd[0].item()), float(fwd[2].item())) + steer
            fx, fz = math.sin(yaw), math.cos(yaw)
            rx, rz = math.cos(yaw), -math.sin(yaw)
            self.live_device.s["forward"][i] = torch.tensor([fx, 0.0, fz])
            self.live_device.s["right"][i] = torch.tensor([rx, 0.0, rz])
            self.live_device.s["ang"][i, 1] = steer / 0.008

            spd_ms = 55.0 + 10.0 * bo_v
            lat_ms = (r_v - l_v) * 2.0 + dr_v * 1.5
            self.live_device.s["pos"][i, 0] += (fx * spd_ms + rx * lat_ms) * 0.008
            self.live_device.s["pos"][i, 2] += (fz * spd_ms + rz * lat_ms) * 0.008
            self.live_device.s["vel"][i, 0] = fx * spd_ms + rx * lat_ms
            self.live_device.s["vel"][i, 2] = fz * spd_ms + rz * lat_ms
            self.live_device.n_pack[52, i] = spd_ms
            self.live_device.n_pack[53, i] = lat_ms
            self.live_device.n_pack[57, i] = spd_ms * 3.6
            self.live_device.n_pack[3, i] = min(3740.0, float(self.live_device.n_pack[3, i].item()) + 20.0 * dr_v)

            self.route_dist[i] += spd_ms * 0.008
            self.route_local[i] = float(self.route_dist[i].item()) % self.lap_length
            self.race_ms[i] += 8.0
            if float(self.route_dist[i].item()) >= self.finish_line_prog:
                self.ended[i] = 1
        return self.obs_buf, self.final_obs_buf, self.tail_buf

    def capture_snapshot(self, indices: list[int] | torch.Tensor | None = None) -> dict[str, Any]:
        idx = list(range(self.envs)) if indices is None else (
            indices.tolist() if isinstance(indices, torch.Tensor) else list(indices)
        )
        idx_t = torch.as_tensor(idx, dtype=torch.long)
        return {
            "s": {k: v[idx_t].clone() for k, v in self.live_device.s.items()},
            "n_pack": self.live_device.n_pack[:, idx_t].clone(),
            "f_pack": self.live_device.f_pack[:, idx_t].clone(),
            "pos_lo": self.pos_lo[idx_t].clone(),
            "vel_lo": self.vel_lo[idx_t].clone(),
            "nitro": self.nitro[idx_t].clone(),
            "wall_flag": self.wall_flag[idx_t].clone(),
            "dec_wall": self.dec_wall[idx_t].clone(),
            "rescues": self.rescues[idx_t].clone(),
            "dec_rescued": self.dec_rescued[idx_t].clone(),
            "official": self.official[idx_t].clone(),
            "route_dist": self.route_dist[idx_t].clone(),
            "route_local": self.route_local[idx_t].clone(),
            "ended": self.ended[idx_t].clone(),
            "race_ms": self.race_ms[idx_t].clone(),
        }

    def restore_snapshot(
        self,
        snap: dict[str, Any],
        *,
        src_indices: torch.Tensor | None = None,
        dst_indices: torch.Tensor | None = None,
    ) -> None:
        src = torch.arange(snap["route_dist"].shape[0], dtype=torch.long) if src_indices is None else src_indices.long()
        dst = torch.arange(self.envs, dtype=torch.long) if dst_indices is None else dst_indices.long()
        for k, v in snap["s"].items():
            self.live_device.s[k][dst] = v[src]
        self.live_device.n_pack[:, dst] = snap["n_pack"][:, src]
        self.live_device.f_pack[:, dst] = snap["f_pack"][:, src]
        for attr in (
            "pos_lo", "vel_lo", "nitro", "wall_flag", "dec_wall", "rescues",
            "dec_rescued", "official", "route_dist", "route_local", "ended", "race_ms",
        ):
            getattr(self, attr)[dst] = snap[attr][src]


# ---------------------------------------------------------------------------
# 1. Body-Local 12-d Goal Token Projection & Wrap-Around Tests
# ---------------------------------------------------------------------------
class TestGoalTokenLocalFrameTransform(unittest.TestCase):
    def test_90deg_heading_projection_and_basis_equivalence(self) -> None:
        # Heading +90 deg (+pi/2): forward=(+1, 0, 0), right=(0, 0, -1)
        yaw = torch.tensor([math.pi / 2.0], dtype=torch.float32)
        fwd, right = basis_xz_from_yaw(yaw)
        torch.testing.assert_close(fwd, torch.tensor([[1.0, 0.0, 0.0]]), atol=1e-6, rtol=0.0)
        torch.testing.assert_close(right, torch.tensor([[0.0, 0.0, -1.0]]), atol=1e-6, rtol=0.0)

        pos = torch.tensor([[10.0, 1.0, 5.0]], dtype=torch.float32)
        # Target is 20m straight ahead (+X), 4m to vehicle's right (-Z), +2m higher (+Y)
        pos_star = torch.tensor([[30.0, 3.0, 1.0]], dtype=torch.float32)
        yaw_star = torch.tensor([math.pi / 2.0 + 0.25], dtype=torch.float32)

        common = dict(
            pos=pos,
            pos_star=pos_star,
            yaw_star=yaw_star,
            fwd_spd=torch.tensor([75.0]),
            fwd_spd_star=torch.tensor([50.0]),
            lat_spd=torch.tensor([15.0]),
            lat_spd_star=torch.tensor([0.0]),
            omega_y=torch.tensor([1.0]),
            omega_y_star=torch.tensor([0.0]),
            slip=torch.tensor([0.30]),
            slip_star=torch.tensor([0.10]),
            gauge=torch.tensor([3740.0]),
            gauge_star=torch.tensor([1870.0]),
            nitro_slots=torch.tensor([2.0]),
            nitro_slots_star=torch.tensor([1.0]),
            tau_rem=torch.tensor([0.5]),
        )
        g_basis = compute_rejoin_goal_token_12d(forward=fwd, right=right, **common)
        g_yaw = compute_rejoin_goal_token_12d(yaw=yaw, **common)
        self.assertEqual(g_basis.shape, (1, V23_REJOIN_GOAL_DIM))
        torch.testing.assert_close(g_basis, g_yaw, atol=1e-6, rtol=0.0)

        expected = torch.tensor([[
            4.0 / 4.0,                    # dx_local / 4
            20.0 / 20.0,                  # dz_local / 20
            2.0 / 2.0,                    # dy / 2
            math.sin(0.25),               # sin(d_yaw)
            math.cos(0.25) - 1.0,         # cos(d_yaw) - 1
            (75.0 - 50.0) / 50.0,         # (v_fwd - v_fwd*) / 50
            (15.0 - 0.0) / 30.0,          # (v_lat - v_lat*) / 30
            (1.0 - 0.0) / 2.0,            # (omega_y - omega_y*) / 2
            0.30 - 0.10,                  # slip - slip*
            (3740.0 - 1870.0) / 3740.0,   # (G - G*) / 3740
            2.0 - 1.0,                    # n_nitro - n_nitro*
            0.5,                          # tau_rem
        ]], dtype=torch.float32)
        torch.testing.assert_close(g_basis, expected, atol=1e-6, rtol=0.0)

    def test_yaw_wrap_across_pi_and_zero_residual_identity(self) -> None:
        # +175 deg to -175 deg => shortest signed delta is +10 deg (not -350 deg)
        y0 = torch.tensor([math.radians(175.0)])
        y1 = torch.tensor([math.radians(-175.0)])
        dy = wrap_angle_rad(y1 - y0)
        self.assertAlmostEqual(float(dy.item()), math.radians(10.0), places=6)

        zeros3 = torch.zeros((2, 3), dtype=torch.float32)
        zeros1 = torch.zeros((2,), dtype=torch.float32)
        g_zero = compute_rejoin_goal_token_12d(
            pos=zeros3, pos_star=zeros3, yaw=zeros1, yaw_star=zeros1,
            fwd_spd=zeros1, fwd_spd_star=zeros1, lat_spd=zeros1, lat_spd_star=zeros1,
            omega_y=zeros1, omega_y_star=zeros1, slip=zeros1, slip_star=zeros1,
            gauge=zeros1, gauge_star=zeros1, nitro_slots=zeros1, nitro_slots_star=zeros1,
            tau_rem=torch.tensor([0.25, 0.75]),
        )
        torch.testing.assert_close(g_zero[:, :11], torch.zeros((2, 11)), atol=1e-7, rtol=0.0)
        torch.testing.assert_close(g_zero[:, 11], torch.tensor([0.25, 0.75]), atol=1e-7, rtol=0.0)

        # NaN/Inf clamping safety
        bad = torch.tensor([float("nan"), float("inf")])
        g_safe = compute_rejoin_goal_token_12d(
            pos=zeros3, pos_star=zeros3, yaw=zeros1, yaw_star=zeros1,
            fwd_spd=bad, fwd_spd_star=zeros1, lat_spd=zeros1, lat_spd_star=zeros1,
            omega_y=zeros1, omega_y_star=zeros1, slip=bad, slip_star=zeros1,
            gauge=zeros1, gauge_star=zeros1, nitro_slots=zeros1, nitro_slots_star=zeros1,
            tau_rem=bad,
        )
        self.assertTrue(bool(torch.isfinite(g_safe).all().item()))


# ---------------------------------------------------------------------------
# 2. 6-DoF Manifold Hit Thresholds & Reward Formula Tests
# ---------------------------------------------------------------------------
class TestManifoldHitAndRewards(unittest.TestCase):
    def test_6dof_hit_boundaries(self) -> None:
        # 9 cases under Rejoin v3 asymmetric under-speed defaults (0.35m / 2.5 deg / 0.08 rad / under_spd <= 3.0 km/h):
        # [0]=exact pass (tight+hit), [1]=near-threshold pass (hit only), [2]=FASTER +25km/h (tight+hit! ZERO overspeed penalty!),
        # [3..8]=each single criterion violated (pos, yaw, slip, under-speed, nitro deficit, heavy slam)!
        pos = torch.tensor([
            [0.0, 0.0, 0.0],     # 0: exact -> hit & tight_hit
            [0.34, 0.0, 0.0],    # 1: within 0.35m -> hit only (fails 0.12m tight)
            [0.0, 0.0, 0.0],     # 2: FASTER (+25 km/h above ref!) -> STILL hit & tight_hit!
            [0.36, 0.0, 0.0],    # 3: pos > 0.35m -> FAIL
            [0.0, 0.0, 0.0],     # 4: yaw > 2.5 deg -> FAIL
            [0.0, 0.0, 0.0],     # 5: slip > 0.08 rad -> FAIL
            [0.0, 0.0, 0.0],     # 6: UNDER-SPEED (246.5 vs 250.0, deficit 3.5 > 3.0) -> FAIL
            [0.0, 0.0, 0.0],     # 7: nitro deficit -> FAIL
            [0.0, 0.0, 0.0],     # 8: heavy slam > 0 -> FAIL
        ], dtype=torch.float32)
        pos_star = torch.zeros_like(pos)
        yaw = torch.tensor([0.0, math.radians(2.45), 0.0, 0.0, math.radians(2.55), 0.0, 0.0, 0.0, 0.0])
        yaw_star = torch.zeros(9)
        slip = torch.tensor([0.0, 0.079, 0.0, 0.0, 0.0, 0.081, 0.0, 0.0, 0.0])
        slip_star = torch.zeros(9)
        spd = torch.tensor([250.0, 247.1, 275.0, 250.0, 250.0, 250.0, 246.5, 250.0, 250.0])
        spd_star = torch.full((9,), 250.0)
        nitro = torch.tensor([1, 2, 1, 1, 1, 1, 1, 0, 1], dtype=torch.int32)
        nitro_star = torch.ones(9, dtype=torch.int32)
        rescues = torch.zeros(9, dtype=torch.int32)
        slams = torch.tensor([0, 0, 0, 0, 0, 0, 0, 0, 1], dtype=torch.int32)

        res = check_rejoin_manifold_hit(
            pos=pos, pos_star=pos_star, yaw=yaw, yaw_star=yaw_star,
            slip=slip, slip_star=slip_star, spd_kmh=spd, spd_star_kmh=spd_star,
            nitro_slots=nitro, nitro_slots_star=nitro_star,
            rescues=rescues, heavy_slams=slams,
        )
        self.assertEqual(res["hit"].tolist(), [True, True, True, False, False, False, False, False, False])
        self.assertEqual(res["tight_hit"].tolist(), [True, False, True, False, False, False, False, False, False])
        self.assertAlmostEqual(float(res["under_spd_kmh"][2].item()), 0.0, places=5)
        self.assertAlmostEqual(float(res["under_spd_kmh"][6].item()), 3.5, places=5)

        # Asymmetric potential: slot 2 (+25 km/h faster than ref) MUST have Phi == 0.0 (ZERO overspeed penalty)!
        phi0 = compute_rejoin_potential(
            pos=pos[:3], pos_star=pos_star[:3], yaw=yaw[:3], yaw_star=yaw_star[:3],
            slip=slip[:3], slip_star=slip_star[:3], spd_kmh=spd[:3], spd_star_kmh=spd_star[:3],
            nitro_slots=nitro[:3], nitro_slots_star=nitro_star[:3],
        )
        self.assertAlmostEqual(float(phi0[0].item()), 0.0, places=6)
        self.assertLess(float(phi0[1].item()), 0.0)
        self.assertAlmostEqual(float(phi0[2].item()), 0.0, places=6)

        # Conflict-free receding potential: car +30m ahead along +Z forward tangent with 0m lateral offset
        # gets Phi == 0.0 (ZERO backward pull toward +0t!), while 2.0m lateral offset (+X right) IS penalized!
        rec_pos = torch.tensor([[0.0, 0.0, 30.0], [2.0, 0.0, 30.0]], dtype=torch.float32)
        rec_star = torch.zeros((2, 3), dtype=torch.float32)
        rec_right = torch.tensor([[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=torch.float32)
        phi_rec = compute_rejoin_potential(
            pos=rec_pos, pos_star=rec_star,
            yaw=torch.zeros(2), yaw_star=torch.zeros(2),
            slip=torch.zeros(2), slip_star=torch.zeros(2),
            spd_kmh=torch.tensor([270.0, 270.0]), spd_star_kmh=torch.tensor([250.0, 250.0]),
            nitro_slots=torch.ones(2), nitro_slots_star=torch.ones(2),
            receding_mask=torch.tensor([True, True]),
            ref_right=rec_right,
        )
        self.assertAlmostEqual(float(phi_rec[0].item()), 0.0, places=6)
        self.assertAlmostEqual(float(phi_rec[1].item()), -0.12 * 2.0, places=5)

        # Light wall rub (20 km/h <= 25) gets 0 slam penalty; heavy slam (45 km/h) gets penalized
        r_hit = compute_rejoin_reward(
            phi_prev=torch.tensor([-1.0, -1.0]),
            phi_next=torch.tensor([0.0, -0.5]),
            gamma=0.995,
            hit_info={k: v[:2] for k, v in res.items()},
            wall_drop_kmh=torch.tensor([20.0, 45.0]),
            hit_mask=torch.tensor([True, False]),
            fail_mask=torch.tensor([False, False]),
            slam_coef=0.1,
        )
        # Slot 0: -0.008 + (0 - (-1.0)) - 0 + 20.0 = 20.992
        self.assertAlmostEqual(float(r_hit[0].item()), 20.992, places=4)
        # Slot 1: -0.008 + (0.995*(-0.5) - (-1.0)) - 0.1*(45-25) = -0.008 + 0.5025 - 2.0 = -1.5055
        self.assertAlmostEqual(float(r_hit[1].item()), -1.5055, places=4)

        # Dense progress + speed-keeping reward: forward progress rewarded, hard braking (<0.85 v*) penalized
        r_dense = compute_rejoin_reward(
            phi_prev=torch.tensor([-0.5, -0.5]),
            phi_next=torch.tensor([-0.5, -0.5]),
            gamma=1.0,
            hit_info={k: v[:2] for k, v in res.items()},
            wall_drop_kmh=torch.tensor([0.0, 0.0]),
            hit_mask=torch.tensor([False, False]),
            fail_mask=torch.tensor([False, False]),
            prog_delta_m=torch.tensor([0.5, 0.0]),
            spd_kmh=torch.tensor([250.0, 150.0]),
            spd_star_kmh=torch.tensor([250.0, 250.0]),
            progress_coef=0.06,
            spd_keep_coef=0.04,
        )
        self.assertGreater(float(r_dense[0].item()), 0.0)
        self.assertLess(float(r_dense[1].item()), -0.02)

    def test_v5_speed_retention_and_rdown_entropy_weighting(self) -> None:
        """Rejoin v5 speed retention: w_spd=0.35, spd_floor=0.97*v_ref, and #313 head (6,7) entropy scaling=0.25."""
        import inspect  # noqa: PLC0415

        # 1. Verify exact function defaults
        self.assertAlmostEqual(
            float(inspect.signature(compute_rejoin_potential).parameters["w_spd"].default), 0.35, places=6
        )
        self.assertAlmostEqual(
            float(inspect.signature(compute_rejoin_reward).parameters["spd_floor"].default), 0.97, places=6
        )
        self.assertAlmostEqual(
            float(inspect.signature(compute_weighted_masked_entropy).parameters["rdown_ent_scale"].default),
            0.25,
            places=6,
        )
        self.assertAlmostEqual(
            float(inspect.signature(train_rejoin_policy).parameters["rdown_ent_scale"].default), 0.25, places=6
        )

        # 2. Potential under-speed penalty: -18 km/h (-5 m/s) => -0.35 * 5.0 = -1.75; +18 km/h => 0.0
        zeros3 = torch.zeros((2, 3), dtype=torch.float32)
        zeros1 = torch.zeros((2,), dtype=torch.float32)
        ones1 = torch.ones((2,), dtype=torch.float32)
        phi_spd = compute_rejoin_potential(
            pos=zeros3, pos_star=zeros3, yaw=zeros1, yaw_star=zeros1,
            slip=zeros1, slip_star=zeros1,
            spd_kmh=torch.tensor([232.0, 268.0]),
            spd_star_kmh=torch.tensor([250.0, 250.0]),
            nitro_slots=ones1, nitro_slots_star=ones1,
        )
        self.assertAlmostEqual(float(phi_spd[0].item()), -0.35 * (18.0 / 3.6), places=5)
        self.assertAlmostEqual(float(phi_spd[1].item()), 0.0, places=6)

        # 3. Reward speed floor at 0.97 * v_ref (= 242.5 km/h for v*=250):
        #    slot 0 at 245 km/h (>= 242.5) gets 0 floor penalty; slot 1 at 232 km/h (10.5 below floor) IS penalized
        dummy_hit = {
            "pos_err_m": zeros1, "yaw_err_rad": zeros1, "slip_err_rad": zeros1,
            "spd_err_kmh": zeros1, "under_spd_kmh": zeros1,
        }
        r_floor = compute_rejoin_reward(
            phi_prev=zeros1, phi_next=zeros1, gamma=1.0,
            hit_info=dummy_hit, wall_drop_kmh=zeros1,
            hit_mask=torch.tensor([False, False]), fail_mask=torch.tensor([False, False]),
            spd_kmh=torch.tensor([245.0, 232.0]),
            spd_star_kmh=torch.tensor([250.0, 250.0]),
            spd_keep_coef=0.04,
        )
        self.assertAlmostEqual(float(r_floor[0].item()), -0.008, places=6)
        expected_pen = 0.04 * (242.5 - 232.0) / 50.0
        self.assertAlmostEqual(float(r_floor[1].item()), -0.008 - expected_pen, places=6)

        # 4. #313 head entropy weighting: 8-head scales heads 6,7 by 0.25; 6-head is completely untouched!
        h8 = torch.ones((4, 8), dtype=torch.float32, requires_grad=True)
        m8 = torch.ones((4, 8), dtype=torch.float32)
        ent8 = compute_weighted_masked_entropy(h8, m8)
        self.assertAlmostEqual(float(ent8.item()), 6.0 + 2.0 * 0.25, places=6)
        ent8.backward()
        assert h8.grad is not None
        # Gradient wrt heads 0..5 is 1/4, wrt heads 6..7 is 0.25/4
        torch.testing.assert_close(h8.grad[:, :6], torch.full((4, 6), 0.25), atol=1e-6, rtol=0.0)
        torch.testing.assert_close(h8.grad[:, 6:], torch.full((4, 2), 0.25 * 0.25), atol=1e-6, rtol=0.0)

        # 6-head policy: num_heads < 8 -> NO scaling applied to last 2 heads
        h6 = torch.ones((4, 6), dtype=torch.float32)
        m6 = torch.ones((4, 6), dtype=torch.float32)
        ent6 = compute_weighted_masked_entropy(h6, m6, rdown_ent_scale=0.25)
        self.assertAlmostEqual(float(ent6.item()), 6.0, places=6)

    def test_root_cause_c_gauge_schema_v2_and_receding_curriculum_helpers(self) -> None:
        # Root Cause C: unclamped n_pack[2] (10336) + committed n_pack[3] (1200) MUST clamp to 3740.0
        g = compute_single_tube_drift_gauge(
            torch.tensor([1200.0, 500.0, -10.0]),
            torch.tensor([10336.0, 800.0, 0.0]),
            drift_max_gauge=3740.0,
        )
        torch.testing.assert_close(g, torch.tensor([3740.0, 1300.0, 0.0]), atol=1e-5, rtol=0.0)

        env = _MockRejoinVecEnv(B=2, finish_line_prog=500.0)
        env.reset(force_official=True)
        env.live_device.n_pack[3, 0] = 1200.0
        env.live_device.n_pack[2, 0] = 10336.0  # real-GPU unclamped pending drift value
        env.live_device.n_pack[35, 0] = 3.0     # active boost physicsState in [1..11]
        env.live_device.n_pack[36, 0] = 920.0   # remaining boost_ms
        env.live_device.n_pack[3, 1] = 400.0
        env.live_device.n_pack[2, 1] = 350.0
        env.live_device.n_pack[35, 1] = 0.0     # normal state -> boost_ms == 0
        env.live_device.n_pack[36, 1] = 500.0
        st = extract_rejoin_env_state_batch(env, 2)
        torch.testing.assert_close(st["gauge"], torch.tensor([3740.0, 750.0]), atol=1e-4, rtol=0.0)
        torch.testing.assert_close(st["boost_ms"], torch.tensor([920.0, 0.0]), atol=1e-4, rtol=0.0)
        self.assertAlmostEqual(float(st["gauge_cap"]), 3740.0, places=3)

        # Perturbation curriculum ramp: 0.20 -> 1.0 over first 35% rounds, then 1.0
        self.assertAlmostEqual(compute_curriculum_scale(1, 100, 0.35, min_scale=0.20), 0.20, places=5)
        self.assertAlmostEqual(compute_curriculum_scale(18, 100, 0.35, min_scale=0.20), 0.20 + 0.80 * (17.0 / 35.0), places=4)
        self.assertAlmostEqual(compute_curriculum_scale(36, 100, 0.35, min_scale=0.20), 1.0, places=5)
        self.assertAlmostEqual(compute_curriculum_scale(80, 100, 0.35, min_scale=0.20), 1.0, places=5)
        self.assertAlmostEqual(compute_curriculum_scale(1, 100, 0.0, min_scale=0.20), 1.0, places=5)

        # Receding-horizon target sliding lookup (scalar & per-env tensor lookaheads)
        T = 200
        prog_ref = torch.linspace(0.0, 199.0, T)
        ref = RefManifoldTable(
            pos=torch.zeros((T, 3)),
            forward=torch.tensor([[0.0, 0.0, 1.0]]).expand(T, 3).clone(),
            right=torch.tensor([[1.0, 0.0, 0.0]]).expand(T, 3).clone(),
            yaw=torch.zeros((T,)),
            fwd_spd=torch.full((T,), 60.0),
            lat_spd=torch.zeros((T,)),
            spd_kmh=torch.full((T,), 216.0),
            omega_y=torch.zeros((T,)),
            slip=torch.zeros((T,)),
            gauge=torch.zeros((T,)),
            nitro_slots=torch.ones((T,)),
            prog=prog_ref,
            elapsed_s=torch.arange(T, dtype=torch.float32) * 0.008,
        )
        idx_near, t_goal = lookup_receding_target_ticks(ref, torch.tensor([10.2, 170.0]), torch.tensor([45, 60]))
        self.assertEqual(idx_near.tolist(), [10, 170])
        self.assertEqual(t_goal.tolist(), [55, 199])  # second clamped to T-1

        # Shared 135-d builder produces exact finite tensor
        obs135 = build_rejoin_obs_135_from_state(
            torch.zeros((2, V23_REJOIN_BASE_OBS_DIM)),
            st,
            ref.lookup_by_tick(t_goal),
            torch.tensor([0.25, 0.30]),
        )
        self.assertEqual(obs135.shape, (2, V23_REJOIN_OBS_DIM))
        self.assertTrue(bool(torch.isfinite(obs135).all().item()))

    def test_v4_perpendicular_manifold_hit_and_adaptive_lookahead_annealing(self) -> None:
        """Rejoin v4 geometry fixes:
        1) +1.8m longitudinal lead with 0 lateral/vertical error & 0 under-speed => hit=True, tight_hit=True, Phi=0.0.
        2) Adaptive receding lookahead anneals linearly 60t (|e_lat|>=2.5m) -> 12t (|e_lat|<=0.5m).
        """
        # 1. Test along both straight (+Z) and 45-deg rotated corner tangent
        yaw45 = math.pi / 4.0
        fwd45 = torch.tensor([math.sin(yaw45), 0.0, math.cos(yaw45)], dtype=torch.float32)
        right45 = torch.tensor([math.cos(yaw45), 0.0, -math.sin(yaw45)], dtype=torch.float32)
        pos_star = torch.zeros((4, 3), dtype=torch.float32)
        ref_right = torch.stack([
            torch.tensor([1.0, 0.0, 0.0]),  # slot 0: +Z tangent, +1.8m ahead, 0 lat/y -> PASS
            right45,                        # slot 1: 45-deg tangent, +1.8m ahead along fwd45, 0 lat/y -> PASS
            torch.tensor([1.0, 0.0, 0.0]),  # slot 2: +1.8m ahead + 0.40m lateral -> FAIL (>0.35m)
            torch.tensor([1.0, 0.0, 0.0]),  # slot 3: +1.8m ahead + 0.40m vertical -> FAIL (>0.35m)
        ], dim=0)
        pos = torch.stack([
            torch.tensor([0.0, 0.0, 1.8]),
            1.8 * fwd45,
            torch.tensor([0.40, 0.0, 1.8]),
            torch.tensor([0.0, 0.40, 1.8]),
        ], dim=0)
        yaws = torch.tensor([0.0, yaw45, 0.0, 0.0], dtype=torch.float32)
        zeros = torch.zeros((4,), dtype=torch.float32)
        spd = torch.tensor([275.0, 270.0, 270.0, 270.0], dtype=torch.float32)  # >= v_ref (270 km/h = 75 m/s)
        spd_star = torch.full((4,), 270.0, dtype=torch.float32)
        nitro = torch.ones((4,), dtype=torch.int32)

        e_perp, e_lat, e_y = compute_perpendicular_manifold_error(pos, pos_star, ref_right)
        torch.testing.assert_close(e_perp, torch.tensor([0.0, 0.0, 0.40, 0.40]), atol=1e-5, rtol=0.0)
        torch.testing.assert_close(e_lat, torch.tensor([0.0, 0.0, 0.40, 0.0]), atol=1e-5, rtol=0.0)
        torch.testing.assert_close(e_y, torch.tensor([0.0, 0.0, 0.0, 0.40]), atol=1e-5, rtol=0.0)

        # With ref_right: +1.8m longitudinal lead MUST hit=True & tight_hit=True with 0.0 pos_err_m!
        h_perp = check_rejoin_manifold_hit(
            pos=pos, pos_star=pos_star, yaw=yaws, yaw_star=yaws,
            slip=zeros, slip_star=zeros, spd_kmh=spd, spd_star_kmh=spd_star,
            nitro_slots=nitro, nitro_slots_star=nitro, ref_right=ref_right,
        )
        self.assertEqual(h_perp["hit"].tolist(), [True, True, False, False])
        self.assertEqual(h_perp["tight_hit"].tolist(), [True, True, False, False])
        self.assertAlmostEqual(float(h_perp["pos_err_m"][0].item()), 0.0, places=6)
        self.assertAlmostEqual(float(h_perp["pos_err_m"][1].item()), 0.0, places=6)
        self.assertAlmostEqual(float(h_perp["pos_err_3d_m"][0].item()), 1.8, places=5)

        # Potential for FIXED-target envs (receding_mask=False) with ref_right MUST ALSO give 0.0 penalty for +1.8m lead!
        phi_fixed = compute_rejoin_potential(
            pos=pos, pos_star=pos_star, yaw=yaws, yaw_star=yaws,
            slip=zeros, slip_star=zeros, spd_kmh=spd, spd_star_kmh=spd_star,
            nitro_slots=nitro, nitro_slots_star=nitro,
            receding_mask=torch.zeros((4,), dtype=torch.bool),
            ref_right=ref_right,
        )
        self.assertAlmostEqual(float(phi_fixed[0].item()), 0.0, places=6)
        self.assertAlmostEqual(float(phi_fixed[1].item()), 0.0, places=6)
        self.assertAlmostEqual(float(phi_fixed[2].item()), -0.12 * 0.40, places=5)
        self.assertAlmostEqual(float(phi_fixed[3].item()), -0.12 * 0.40, places=5)

        # Terminal reward gives full 20.0 bonus on slots 0 & 1 (zero position deduction despite +1.8m lead)
        r_term = compute_rejoin_reward(
            phi_prev=torch.zeros(4), phi_next=phi_fixed, gamma=0.995,
            hit_info=h_perp, wall_drop_kmh=torch.zeros(4),
            hit_mask=h_perp["hit"], fail_mask=torch.zeros(4, dtype=torch.bool),
        )
        self.assertAlmostEqual(float(r_term[0].item()), 20.0 - 0.008, places=5)
        self.assertAlmostEqual(float(r_term[1].item()), 20.0 - 0.008, places=5)

        # Backward compatibility (ref_right=None for Casher [ACTIVE-SNAP]): 3D spherical distance still rejects +1.8m
        h_3d = check_rejoin_manifold_hit(
            pos=pos[:1], pos_star=pos_star[:1], yaw=yaws[:1], yaw_star=yaws[:1],
            slip=zeros[:1], slip_star=zeros[:1], spd_kmh=spd[:1], spd_star_kmh=spd_star[:1],
            nitro_slots=nitro[:1], nitro_slots_star=nitro[:1],
        )
        self.assertEqual(h_3d["hit"].tolist(), [False])
        self.assertAlmostEqual(float(h_3d["pos_err_m"][0].item()), 1.8, places=5)

        # 2. Adaptive receding lookahead annealing: |e_lat| >= 2.5m -> 60t, |e_lat| <= 0.5m -> 12t, 1.5m -> 36t
        T = 200
        prog_ref = torch.linspace(0.0, 199.0, T)
        ref_pos = torch.zeros((T, 3), dtype=torch.float32)
        ref_pos[:, 2] = prog_ref
        ref = RefManifoldTable(
            pos=ref_pos,
            forward=torch.tensor([[0.0, 0.0, 1.0]]).expand(T, 3).clone(),
            right=torch.tensor([[1.0, 0.0, 0.0]]).expand(T, 3).clone(),
            yaw=torch.zeros((T,)),
            fwd_spd=torch.full((T,), 75.0),
            lat_spd=torch.zeros((T,)),
            spd_kmh=torch.full((T,), 270.0),
            omega_y=torch.zeros((T,)),
            slip=torch.zeros((T,)),
            gauge=torch.zeros((T,)),
            nitro_slots=torch.ones((T,)),
            prog=prog_ref,
            elapsed_s=torch.arange(T, dtype=torch.float32) * 0.008,
        )
        q_prog = torch.full((6,), 50.0, dtype=torch.float32)
        # Lateral offsets along +X: [0.0, 0.3, 0.5, 1.5, 2.5, 4.0]m (with arbitrary +1.8m longitudinal lead along +Z)
        q_pos = torch.tensor([
            [0.0, 0.0, 51.8],
            [-0.3, 0.0, 51.8],
            [0.5, 0.0, 51.8],
            [1.5, 0.0, 51.8],
            [-2.5, 0.0, 51.8],
            [4.0, 0.0, 51.8],
        ], dtype=torch.float32)
        idx_n, t_g = lookup_receding_target_ticks(
            ref, q_prog, 60, pos=q_pos, min_lookahead_ticks=12, lat_lo_m=0.5, lat_hi_m=2.5
        )
        self.assertEqual(idx_n.tolist(), [50, 50, 50, 50, 50, 50])
        self.assertEqual((t_g - idx_n).tolist(), [12, 12, 12, 36, 60, 60])

        # Backward compatible 3-arg call (used by gpu_v22_handoff_casher.py) keeps fixed 60t unchanged
        idx_bc, t_bc = lookup_receding_target_ticks(ref, q_prog, 60)
        self.assertEqual((t_bc - idx_bc).tolist(), [60, 60, 60, 60, 60, 60])

        # Per-slot randomized max lookahead tensor [35..100]t -> 12t adaptive annealing + 3-arg tensor compat
        slot_la_hi = torch.tensor([35, 45, 60, 80, 100, 100], dtype=torch.long)
        # 3-arg tensor call (Casher lookahead_vec) keeps exact per-slot values without annealing
        idx_t3, t_t3 = lookup_receding_target_ticks(ref, q_prog, slot_la_hi)
        self.assertEqual((t_t3 - idx_t3).tolist(), [35, 45, 60, 80, 100, 100])
        # Large lateral offset (|e_lat| >= 2.5m) preserves per-slot max lookahead [35..100]
        q_pos_far = torch.tensor([[3.0, 0.0, 51.8]] * 6, dtype=torch.float32)
        idx_far, t_far = lookup_receding_target_ticks(
            ref, q_prog, slot_la_hi, pos=q_pos_far, min_lookahead_ticks=12
        )
        self.assertEqual((t_far - idx_far).tolist(), [35, 45, 60, 80, 100, 100])
        # Tight lateral offset (|e_lat| <= 0.5m) anneals ALL slots cleanly to 12t
        q_pos_near = torch.tensor([[0.25, 0.0, 51.8]] * 6, dtype=torch.float32)
        idx_cl, t_cl = lookup_receding_target_ticks(
            ref, q_prog, slot_la_hi, pos=q_pos_near, min_lookahead_ticks=12
        )
        self.assertEqual((t_cl - idx_cl).tolist(), [12, 12, 12, 12, 12, 12])
        # Midpoint lateral offset (|e_lat| == 1.5m => alpha = 0.5) linearly interpolates per-slot
        q_pos_mid = torch.tensor([[1.5, 0.0, 51.8]] * 6, dtype=torch.float32)
        idx_mid, t_mid = lookup_receding_target_ticks(
            ref, q_prog, slot_la_hi, pos=q_pos_mid, min_lookahead_ticks=12
        )
        expected_mid = [round(12 + 0.5 * (hi - 12)) for hi in (35, 45, 60, 80, 100, 100)]
        self.assertEqual((t_mid - idx_mid).tolist(), expected_mid)


# ---------------------------------------------------------------------------
# 3. 135-d Model Forward/Backward, Actor-Only Parity & Checkpoint Round-Trip
# ---------------------------------------------------------------------------
class TestV23RejoinActorCriticModelAndCheckpoint(unittest.TestCase):
    def test_forward_backward_actor_only_and_ckpt_roundtrip(self) -> None:
        torch.manual_seed(2301)
        model = build_v23_rejoin_model(preset="lite")
        self.assertIsInstance(model, V23RejoinActorCritic)
        n_params = model.parameter_count()
        # Spec: lite preset ~1.25M params
        self.assertGreater(n_params, 1_000_000)
        self.assertLess(n_params, 1_550_000)

        obs_123 = torch.randn(6, V23_REJOIN_BASE_OBS_DIM)
        goal_12 = torch.randn(6, V23_REJOIN_GOAL_DIM)
        obs_135 = concat_rejoin_obs_135(obs_123, goal_12)
        self.assertEqual(obs_135.shape, (6, V23_REJOIN_OBS_DIM))

        model.update_obs_norm(obs_135)
        model.eval()
        logits_full, val_full = model(obs_135)
        logits_only = model.forward_actor_only(obs_135)
        val_only = model.forward_critic_only(obs_135)

        self.assertEqual(logits_full.shape, (6, V23_REJOIN_NUM_HEADS))
        self.assertEqual(val_full.shape, (6,))
        self.assertEqual(val_full.dtype, torch.float32)
        self.assertEqual(val_only.dtype, torch.float32)
        torch.testing.assert_close(logits_only, logits_full, atol=1e-6, rtol=0.0)
        torch.testing.assert_close(val_only, val_full, atol=1e-6, rtol=0.0)

        # Backward pass verifies gradients flow cleanly into T_goal projection + actor + critic
        model.train()
        act = torch.randint(0, 2, (6, V23_REJOIN_NUM_HEADS), dtype=torch.float32)
        lp, ent, val, head_ent, _ = model.evaluate_actions(obs_135, act)
        self.assertEqual(head_ent.shape, (6, V23_REJOIN_NUM_HEADS))
        loss = -lp.mean() + 0.5 * val.square().mean() - 0.01 * ent.mean()
        loss.backward()
        self.assertIsNotNone(model.macro_encoder.proj_goal.weight.grad)
        self.assertGreater(float(model.macro_encoder.proj_goal.weight.grad.abs().sum().item()), 0.0)
        for name, p in model.named_parameters():
            if p.requires_grad:
                self.assertIsNotNone(p.grad, f"Missing grad for {name}")
                self.assertTrue(bool(torch.isfinite(p.grad).all().item()), f"Non-finite grad in {name}")

        # Checkpoint save + load_v23_rejoin_policy round-trip
        with tempfile.TemporaryDirectory() as td:
            ckpt_p = Path(td) / "rejoin_v23_best.pt"
            save_v23_rejoin_checkpoint(ckpt_p, model, metrics={"hit_rate": 0.72, "mean_pos_err_m": 0.21})
            reloaded, info = load_v23_rejoin_policy(ckpt_p, device="cpu")
            self.assertEqual(info["metrics"]["hit_rate"], 0.72)
            model.eval()
            with torch.no_grad():
                l1 = model.forward_actor_only(obs_135)
                l2 = reloaded.forward_actor_only(obs_135)
                v1 = model.forward_critic_only(obs_135)
                v2 = reloaded.forward_critic_only(obs_135)
            torch.testing.assert_close(l1, l2, atol=0.0, rtol=0.0)
            torch.testing.assert_close(v1, v2, atol=0.0, rtol=0.0)

    def test_init_from_rl_net2wider_exact_step0_parity_122_and_123(self) -> None:
        """Net2Wider `--init-from-rl`: 122/123-d RL best.pt -> 135-d Rejoin matches step-0 actor logits bit-exactly."""
        from v22_macro_transformer import build_v22_model, model_config_dict  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for src_obs_dim, src_heads in ((123, 8), (122, 6)):
                torch.manual_seed(2310 + src_obs_dim)
                rl_m = build_v22_model(
                    arch="macro_transformer",
                    preset="lite",
                    obs_dim=src_obs_dim,
                    num_heads=src_heads,
                    use_obs_norm=True,
                )
                obs_src = torch.randn((8, src_obs_dim), dtype=torch.float32) * 2.5
                rl_m.update_obs_norm(obs_src)
                rl_m.eval()

                ck_p = root / f"rl_src_{src_obs_dim}d_{src_heads}h.pt"
                torch.save(
                    {
                        "arch": "macro_transformer",
                        "model_config": model_config_dict(rl_m),
                        "model_state_dict": rl_m.state_dict(),
                    },
                    ck_p,
                )

                rj_m, info = init_rejoin_model_from_rl_ckpt(ck_p, device="cpu")
                self.assertEqual(info["src_obs_dim"], src_obs_dim)
                self.assertEqual(info["src_num_heads"], src_heads)
                rj_m.eval()

                # Construct 135-d input with ARBITRARY non-zero 12-d T_goal: step-0 logits MUST match rl_m identically!
                if src_obs_dim == 123:
                    obs_123 = obs_src
                else:
                    obs_123 = torch.cat((obs_src, torch.randn((8, 1))), dim=-1)
                goal_12 = torch.randn((8, V23_REJOIN_GOAL_DIM)) * 5.0
                obs_135 = concat_rejoin_obs_135(obs_123, goal_12)

                with torch.no_grad():
                    logits_rl = rl_m.forward_actor_only(obs_src)
                    logits_rj = rj_m.forward_actor_only(obs_135)
                torch.testing.assert_close(logits_rj[:, :src_heads], logits_rl, atol=1e-5, rtol=1e-5)

                # Step-1 backward MUST immediately flow non-zero gradients into `proj_goal` and `actor_trunk` T_goal cols!
                rj_m.train()
                act = torch.randint(0, 2, (8, V23_REJOIN_NUM_HEADS), dtype=torch.float32)
                lp, ent, val, _, _ = rj_m.evaluate_actions(obs_135, act)
                (-lp.mean() + 0.5 * val.square().mean() - 0.01 * ent.mean()).backward()
                self.assertGreater(float(rj_m.macro_encoder.proj_goal.weight.grad.abs().sum().item()), 0.0)
                self.assertGreater(
                    float(rj_m.actor_trunk.in_proj.weight.grad[:, V23_REJOIN_BASE_OBS_DIM:V23_REJOIN_OBS_DIM].abs().sum().item()),
                    0.0,
                )


# ---------------------------------------------------------------------------
# 4. Scheme A Guard, Perturbation & End-to-End Pure-CPU Short-Horizon PPO
# ---------------------------------------------------------------------------
class TestSchemeAGuardPerturbationAndEndToEndPPO(unittest.TestCase):
    def test_scheme_a_blocks_forbidden_paths(self) -> None:
        for bad in (
            "/tmp/oMYSTICo_91296.json",
            "/tmp/competitor_intel/pb.json",
            "/tmp/_top6_dataset/seed.json",
            "/tmp/ksv-ref-1636.json",
            "/tmp/id390_trace.json",
        ):
            with self.assertRaises(ValueError, msg=f"Failed to block {bad}"):
                assert_rejoin_scheme_a_clean(bad)
        assert_rejoin_scheme_a_clean("/tmp/v227_pure_rl_k1636_93.688s.json")

    def test_end_to_end_self_supervised_rejoin_ppo_cpu(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pb_path = root / "self_pb_v227_k1636.json"
            out_dir = root / "rejoin_out"

            # Create clean self-produced 120-tick 8ms PB JSON
            wk_pb = np.zeros((120, 7), dtype=np.uint8)
            wk_pb[:, 0] = 1
            wk_pb[20:40, 2] = 1
            wk_pb[40:60, 3] = 1
            export_8ms_replay_json(
                wk_pb,
                track="village_R01",
                kart=1636,
                laps=2,
                tick_ms=8,
                dual_boost_auto=False,
                strict=True,
                out_path=pb_path,
            )

            # Build RefManifoldTable & exit snapshot bank via B=1 mock adapter
            prof_vec = _MockRejoinVecEnv(B=1, finish_line_prog=500.0)
            prof_adp = V22ToggleEnvAdapter(
                prof_vec,
                key_mode="direct",
                action_repeat=1,
                enable_rdown_action=True,
                obs_include_raw_steer=True,
                grounded_boost_guard=True,
                sboost_protect_nitro_ms=V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS,
                auto_reset=False,
                record_8ms=False,
                use_cuda_graph=False,
                use_fused_2x8ms=False,
            )
            ref_table, snap_bank, snap_ticks = build_ref_manifold_and_snapshot_bank(
                prof_adp,
                pb_path,
                num_bank_snapshots=16,
                min_start_tick=10,
                min_tail_margin_ticks=20,
            )
            self.assertIsInstance(ref_table, RefManifoldTable)
            self.assertEqual(ref_table.num_ticks, 120)
            self.assertEqual(int(snap_ticks.shape[0]), 16)

            # Build B=4 training mock adapter & verify perturbation stays finite
            train_vec = _MockRejoinVecEnv(B=4, finish_line_prog=500.0)
            train_adp = V22ToggleEnvAdapter(
                train_vec,
                key_mode="direct",
                action_repeat=1,
                enable_rdown_action=True,
                obs_include_raw_steer=True,
                grounded_boost_guard=True,
                sboost_protect_nitro_ms=V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS,
                auto_reset=False,
                record_8ms=False,
                use_cuda_graph=False,
                use_fused_2x8ms=False,
            )
            train_adp.reset(force_official=True)
            train_adp.restore_go_explore_snapshot(
                snap_bank,
                src_indices=torch.tensor([0, 1, 2, 3], dtype=torch.long),
                dst_indices=torch.tensor([0, 1, 2, 3], dtype=torch.long),
            )
            pos_before = train_vec.live_device.s["pos"].clone()
            g_pert = torch.Generator(device="cpu").manual_seed(99)
            apply_rejoin_state_perturbation(train_adp, clean_frac=0.0, generator=g_pert)
            self.assertGreater(float((train_vec.live_device.s["pos"] - pos_before).abs().sum().item()), 0.0)
            self.assertTrue(bool(torch.isfinite(train_adp.obs_buf).all().item()))
            self.assertEqual(int(train_adp.obs_buf.shape[1]), V23_REJOIN_BASE_OBS_DIM)

            # Run 3 real Rejoin v4 PPO rounds (default receding_frac=1.0, per-slot [35..100]t->12t + 250ms nitro protect)
            # Verify G4 best.pt curriculum lock-in fix & zero tick-0 early-exit under receding_frac=1.0!
            model = build_v23_rejoin_model(preset="lite")
            w_init = model.actor_head.weight.detach().clone()
            res = train_rejoin_policy(
                ref_pb_json=pb_path,
                out_dir=out_dir,
                device_str="cpu",
                envs=4,
                horizon_ticks=12,
                rounds=3,
                ppo_epochs=2,
                minibatch_size=16,
                goal_min_ticks=15,
                goal_max_ticks=30,
                perturb_curriculum_frac=0.50,
                perturb_min_scale=0.20,
                sboost_protect_nitro_ms=V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS,
                bf16=False,
                compile_model=False,
                log_every=1,
                save_every=1,
                adapter=train_adp,
                ref_table=ref_table,
                snap_bank=snap_bank,
                snap_ticks=snap_ticks,
                model=model,
            )
            self.assertGreater(float((model.actor_head.weight.detach() - w_init).abs().sum().item()), 0.0)
            self.assertTrue(Path(res["best_ckpt"]).is_file())
            self.assertTrue(Path(res["last_ckpt"]).is_file())
            self.assertTrue(Path(res["csv_path"]).is_file())
            self.assertEqual(res["last_metrics"]["airborne_starts"], 0)
            # Under default receding_frac=1.0, all 4 envs run full H=12 ticks across 3 rounds => 144 env steps (no tick-0 early exit!)
            self.assertEqual(int(res["last_metrics"]["steps"]), 3 * 4 * 12)
            self.assertIn("tight_hit_rate", res["last_metrics"])
            self.assertIn("track_pos_err_m", res["last_metrics"])
            self.assertIn("cur_scale", res["last_metrics"])
            self.assertAlmostEqual(float(res["last_metrics"]["cur_scale"]), 1.0, places=4)

            reloaded, meta = load_v23_rejoin_policy(res["best_ckpt"], device="cpu")
            self.assertEqual(meta["schema"], "v23_rejoin_policy_ckpt_v1")
            self.assertEqual(meta["gauge_schema"], V23_REJOIN_GAUGE_SCHEMA)
            self.assertAlmostEqual(float(meta["sboost_protect_nitro_ms"]), 250.0, places=5)
            self.assertAlmostEqual(float(meta["args"]["rdown_ent_scale"]), 0.25, places=5)
            self.assertAlmostEqual(float(meta["args"]["receding_frac"]), 1.0, places=5)
            self.assertEqual(int(meta["args"]["receding_lookahead_lo"]), 35)
            self.assertEqual(int(meta["args"]["receding_lookahead_hi"]), 100)
            self.assertEqual(int(meta["args"]["receding_lookahead_min_ticks"]), 12)
            # G4 curriculum lock-in regression guard: best.pt MUST come from full-strength round (cur_scale >= 0.999)!
            self.assertGreaterEqual(float(meta["metrics"]["cur_scale"]), 0.999)
            self.assertEqual(int(meta["metrics"]["round"]), 3)
            out_logits = reloaded.forward_actor_only(torch.zeros((2, V23_REJOIN_OBS_DIM)))
            self.assertEqual(out_logits.shape, (2, V23_REJOIN_NUM_HEADS))
            self.assertTrue(bool(torch.isfinite(out_logits).all().item()))

    def test_r8_init_from_rejoin_exact_parity_and_v5_finetune(self) -> None:
        """Round-8 P1: `--init-from-rejoin` bit-exact 135-d + obs_norm warm-start, fresh optimizer, priority over `--init-from-rl`."""
        torch.manual_seed(2026)
        v4_model = build_v23_rejoin_model(preset="lite").to("cpu")
        # Populate non-trivial obs_norm running statistics
        sample_obs = torch.randn((32, V23_REJOIN_OBS_DIM), dtype=torch.float32) * 3.0 + 1.5
        v4_model.update_obs_norm(sample_obs)
        v4_model.eval()
        probe_obs = torch.randn((5, V23_REJOIN_OBS_DIM), dtype=torch.float32)
        with torch.no_grad():
            ref_logits = v4_model.forward_actor_only(probe_obs).clone()
            ref_vals = v4_model.forward_critic_only(probe_obs).clone()
            ref_mean = v4_model.obs_norm.mean_f64.clone()
            ref_var = v4_model.obs_norm.var_f64.clone()
            ref_cnt = v4_model.obs_norm.count_f64.clone()

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            v4_ckpt = td_p / "rejoin_v23_v4_best.pt"
            save_v23_rejoin_checkpoint(
                v4_ckpt,
                v4_model,
                metrics={"round": 2400, "hit_rate": 0.91},
                args_dict={"receding_frac": 1.0},
            )

            # 1) Exact bit-level restoration for both model=None and pre-built model
            loaded_new, info_new = init_rejoin_model_from_rejoin_ckpt(None, v4_ckpt, device="cpu")
            loaded_new.eval()
            self.assertEqual(info_new["obs_dim"], V23_REJOIN_OBS_DIM)
            self.assertEqual(info_new["num_heads"], V23_REJOIN_NUM_HEADS)
            self.assertTrue(info_new["has_obs_norm"])
            self.assertEqual(info_new["src_round"], 2400)
            with torch.no_grad():
                torch.testing.assert_close(loaded_new.forward_actor_only(probe_obs), ref_logits, atol=0.0, rtol=0.0)
                torch.testing.assert_close(loaded_new.forward_critic_only(probe_obs), ref_vals, atol=0.0, rtol=0.0)
                torch.testing.assert_close(loaded_new.obs_norm.mean_f64, ref_mean, atol=0.0, rtol=0.0)
                torch.testing.assert_close(loaded_new.obs_norm.var_f64, ref_var, atol=0.0, rtol=0.0)
                torch.testing.assert_close(loaded_new.obs_norm.count_f64, ref_cnt, atol=0.0, rtol=0.0)

            fresh_model = build_v23_rejoin_model(preset="lite").to("cpu")
            loaded_in, _ = init_rejoin_model_from_rejoin_ckpt(fresh_model, v4_ckpt, device="cpu")
            loaded_in.eval()
            with torch.no_grad():
                torch.testing.assert_close(loaded_in.forward_actor_only(probe_obs), ref_logits, atol=0.0, rtol=0.0)
                torch.testing.assert_close(loaded_in.obs_norm.mean_f64, ref_mean, atol=0.0, rtol=0.0)

            # 2) End-to-end short-horizon v5 fine-tuning: init_from_rejoin takes priority over init_from_rl,
            #    uses fresh optimizer + perturb_min_scale=1.0 (full strength from round 1!)
            prof_vec = _MockRejoinVecEnv(B=1, finish_line_prog=500.0)
            prof_adp = V22ToggleEnvAdapter(
                prof_vec, key_mode="direct", action_repeat=1,
                enable_rdown_action=True, obs_include_raw_steer=True,
                grounded_boost_guard=True, auto_reset=False, record_8ms=False,
            )
            T_ref = 160
            wk_ref = np.zeros((T_ref, 7), dtype=np.uint8)
            wk_ref[:, 0] = 1
            pb_path = td_p / "self_pb_v5_test.json"
            export_8ms_replay_json(
                wk_ref,
                track="village_R01",
                kart=1636,
                laps=2,
                tick_ms=8,
                dual_boost_auto=False,
                strict=True,
                out_path=pb_path,
            )
            ref_table, snap_bank, snap_ticks = build_ref_manifold_and_snapshot_bank(
                prof_adp, pb_path, num_bank_snapshots=16, min_start_tick=10, min_tail_margin_ticks=20,
            )
            train_vec = _MockRejoinVecEnv(B=4, finish_line_prog=500.0)
            train_adp = V22ToggleEnvAdapter(
                train_vec, key_mode="direct", action_repeat=1,
                enable_rdown_action=True, obs_include_raw_steer=True,
                grounded_boost_guard=True, auto_reset=False, record_8ms=False,
            )
            ft_out = td_p / "v5_ft_out"
            res = train_rejoin_policy(
                ref_pb_json=pb_path,
                out_dir=ft_out,
                device_str="cpu",
                envs=4,
                horizon_ticks=12,
                rounds=2,
                ppo_epochs=2,
                minibatch_size=16,
                lr=1e-4,
                rdown_ent_scale=0.25,
                perturb_min_scale=1.0,
                init_from_rejoin=v4_ckpt,
                init_from_rl=td_p / "nonexistent_rl_ckpt_must_be_ignored.pt",
                bf16=False,
                compile_model=False,
                log_every=1,
                save_every=1,
                adapter=train_adp,
                ref_table=ref_table,
                snap_bank=snap_bank,
                snap_ticks=snap_ticks,
            )
            self.assertTrue(Path(res["best_ckpt"]).is_file())
            self.assertAlmostEqual(float(res["last_metrics"]["cur_scale"]), 1.0, places=5)
            ft_model, ft_meta = load_v23_rejoin_policy(res["best_ckpt"], device="cpu")
            self.assertEqual(str(ft_meta["args"]["init_from_rejoin"]), str(v4_ckpt))
            self.assertAlmostEqual(float(ft_meta["args"]["rdown_ent_scale"]), 0.25, places=5)
            # Weights updated cleanly by fresh AdamW optimizer during 2 rounds of v5 PPO
            self.assertGreater(
                float((ft_model.actor_head.weight.detach() - v4_model.actor_head.weight.detach()).abs().sum().item()),
                0.0,
            )


# ---------------------------------------------------------------------------
# 5. CLI Parser & Pure-LF Hygiene
# ---------------------------------------------------------------------------
class TestCliAndHygiene(unittest.TestCase):
    def test_cli_parser_and_lf_line_endings(self) -> None:
        self.assertAlmostEqual(V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS, 250.0, places=4)
        args_def = build_parser().parse_args([
            "--ref-pb-json", "/tmp/self_pb_93688ms.json",
            "--out-dir", "/tmp/rejoin_out",
        ])
        import inspect  # noqa: PLC0415

        self.assertAlmostEqual(
            float(inspect.signature(train_rejoin_policy).parameters["receding_frac"].default), 1.0, places=5
        )
        self.assertEqual(args_def.horizon_ticks, V23_REJOIN_HORIZON_TICKS)
        self.assertEqual(args_def.goal_min_ticks, 60)
        self.assertEqual(args_def.goal_max_ticks, 140)
        self.assertAlmostEqual(args_def.receding_frac, 1.0, places=4)
        self.assertEqual(args_def.receding_lookahead_ticks, 60)
        self.assertEqual(args_def.receding_lookahead_lo, 35)
        self.assertEqual(args_def.receding_lookahead_hi, 100)
        self.assertEqual(args_def.receding_lookahead_min_ticks, 12)
        self.assertAlmostEqual(args_def.perturb_curriculum_frac, 0.35, places=4)
        self.assertAlmostEqual(args_def.perturb_min_scale, 0.20, places=4)
        self.assertAlmostEqual(args_def.sboost_protect_nitro_ms, 250.0, places=4)
        self.assertAlmostEqual(args_def.rdown_ent_scale, 0.25, places=4)
        self.assertEqual(args_def.init_from_rejoin, "")
        self.assertEqual(args_def.init_from_rl, "")

        args = build_parser().parse_args([
            "--ref-pb-json", "/tmp/self_pb_93688ms.json",
            "--out-dir", "/tmp/rejoin_out",
            "--init-from-rejoin", "/tmp/rejoin_v23_v4_best.pt",
            "--init-from-rl", "/tmp/a100_best.pt",
            "--envs", "1024",
            "--horizon-ticks", "188",
            "--goal-min-ticks", "50",
            "--goal-max-ticks", "120",
            "--receding-frac", "0.60",
            "--receding-lookahead-ticks", "45",
            "--receding-lookahead-lo", "40",
            "--receding-lookahead-hi", "90",
            "--receding-lookahead-min-ticks", "16",
            "--perturb-curriculum-frac", "0.40",
            "--sboost-protect-nitro-ms", "250.0",
            "--rdown-ent-scale", "0.15",
            "--rounds", "3000",
            "--preset", "lite",
            "--compile",
        ])
        self.assertEqual(args.init_from_rejoin, "/tmp/rejoin_v23_v4_best.pt")
        self.assertEqual(args.init_from_rl, "/tmp/a100_best.pt")
        self.assertEqual(args.horizon_ticks, 188)
        self.assertEqual(args.goal_min_ticks, 50)
        self.assertEqual(args.goal_max_ticks, 120)
        self.assertAlmostEqual(args.receding_frac, 0.60, places=4)
        self.assertEqual(args.receding_lookahead_ticks, 45)
        self.assertEqual(args.receding_lookahead_lo, 40)
        self.assertEqual(args.receding_lookahead_hi, 90)
        self.assertEqual(args.receding_lookahead_min_ticks, 16)
        self.assertAlmostEqual(args.perturb_curriculum_frac, 0.40, places=4)
        self.assertAlmostEqual(args.rdown_ent_scale, 0.15, places=4)
        self.assertEqual(args.rounds, 3000)
        self.assertTrue(args.compile)

        for fp in (RL_DIR / "train_rejoin_policy.py", Path(__file__).resolve()):
            self.assertNotIn(b"\r\n", fp.read_bytes(), f"CRLF detected in {fp}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
