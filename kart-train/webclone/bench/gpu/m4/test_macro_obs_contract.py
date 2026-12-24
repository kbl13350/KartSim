#!/usr/bin/env python3
"""V22.0 Pure-CPU Unit Tests (ZERO GPU / ZERO CUDA / ZERO Triton execution).

Run under `CUDA_VISIBLE_DEVICES=""` to verify:
  1. Locked 122-d / 17-Token ABI contract (exact spans, zero overlaps/gaps, torch & numpy slicing).
  2. `k_obs.py` 122-d observation assembly (12 rays, 12 lookahead waypoints 8..245m with lap
     wrap-around, 4-wheel grounded contact, NaN/Inf clamping, masked partial refresh).
  3. `L=1 & R=1` simultaneous hold, `SBoost_tap` (`up=2` -> `up=1`), `direct` & `toggle` modes,
     and lossless `export_8ms_replay_json(..., strict=True)` <-> `edges_to_want_keys(..., strict=True)`.
  4. 4-wheel grounded boost guard (`grounded_boost_guard=True/False`) and `airborne_starts` telemetry.
  5. `V22ToggleEnvAdapter` 16ms `ar=2` sub-tick execution (`solver_fast=True` on both sub-ticks,
     sub-tick 0 termination freeze, `done==2` truncation pre-reset `final_obs`, pure-time reward).
  6. Go-Explore GPU snapshot capture & batch-restore zero-drift round-trip (physics + held keys).
  7. Static `kart_megakernel.cu` & `k_obs_rl.py` `L+R` contract audit, zero D2H syncs in `step()`,
     pure LF line endings, and pure-CPU Node.js edge legality check (when `node` is on PATH).
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np
import torch

WEBCLONE_DIR = Path(__file__).resolve().parents[3]
GPU_DIR = WEBCLONE_DIR / "bench" / "gpu"
M4_DIR = GPU_DIR / "m4"
CUDA_NATIVE_DIR = GPU_DIR / "cuda_native"
for _d in (str(M4_DIR), str(CUDA_NATIVE_DIR), str(GPU_DIR / "m3"), str(GPU_DIR / "m2"), str(GPU_DIR)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

# The imports under this guard pull in triton, which has no macOS wheel. Without it the tests are skipped
# instead of failing at import; with it installed nothing changes.
_HAS_TRITON = importlib.util.find_spec("triton") is not None
_SKIP_NO_TRITON = (
    "缺少 triton 包（PyPI 上只有 Linux 版，没有 macOS 版）；这里的测试要导入 Triton 内核模块，请在装有 triton 的机器上运行"
)
if _HAS_TRITON:
    from k_obs import (  # noqa: E402
        V22CenterlineTable,
        V22ObsAssembler,
        assemble_v22_obs_cpu_ref,
        query_v22_rays_fp32_cpu_ref,
    )
    from macro_obs_contract import (  # noqa: E402
        V22_LOOKAHEAD_M,
        V22_NUM_HEADS,
        V22_NUM_OBS_TOKENS,
        V22_NUM_TOKENS_WITH_CLS,
        V22_OBS_DIM,
        V22_TOKEN_DIMS,
        V22_TOKEN_NAMES,
        V22_TOKEN_SLICES,
        slice_v22_tokens_numpy,
        slice_v22_tokens_numpy_dict,
        slice_v22_tokens_torch,
        slice_v22_tokens_torch_dict,
        v22_check_obs_finite,
        validate_macro_obs_contract,
    )
    from macro_toggle_adapter import (  # noqa: E402
        V22ToggleEnvAdapter,
        actions_to_want_keys_8ms,
        export_8ms_replay_json,
    )


# ---------------------------------------------------------------------------
# Deterministic Pure-CPU Mock `GpuVecEnv` for Adapter / Snapshot Testing
# ---------------------------------------------------------------------------
class _MockV22VecEnv:
    """Pure-CPU deterministic mock implementing the exact `GpuVecEnv` surface used by `V22ToggleEnvAdapter`."""

    def __init__(
        self,
        B: int = 4,
        *,
        auto_reset: bool = True,
        max_steps: int = 10,
        official_max_steps: int = 1000,
    ) -> None:
        self.envs = int(B)
        self.device = torch.device("cpu")
        self.auto_reset = bool(auto_reset)
        self.max_steps = int(max_steps)
        self.official_max_steps = int(official_max_steps)
        self.env_laps = 2
        self.slot_cap = 2
        self.item_mode = False
        self.team_booster = False
        self.dual_auto = True
        self.dual_boost_auto = True
        self.drift_max_gauge = 4000.0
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
        self.drift_time = torch.zeros((B,), dtype=torch.float64)
        self.drift_dir = torch.zeros((B,), dtype=torch.int32)
        self.nitro = torch.ones((B,), dtype=torch.int32)
        self.speed_slots = torch.full((B, 2), 6, dtype=torch.int32)
        self.slot_dis = torch.zeros((B, 2), dtype=torch.int32)
        self.wall_flag = torch.zeros((B,), dtype=torch.int32)
        self.dec_wall = torch.zeros((B,), dtype=torch.int32)
        self.rescues = torch.zeros((B,), dtype=torch.int32)
        self.dec_rescued = torch.zeros((B,), dtype=torch.int32)
        self.official = torch.zeros((B,), dtype=torch.int32)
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
        self.gpu_meta = None

        self.step_log: list[dict[str, Any]] = []
        self.reset_masks: list[list[int]] = []
        self.force_finish_on_subtick: dict[tuple[int, int], int] = {}  # (env_i, call_idx) -> ended_code
        self.force_wall_on_subtick: set[tuple[int, int]] = set()  # (env_i, call_idx)
        self.force_rescue_on_subtick: set[tuple[int, int]] = set()  # (env_i, call_idx)
        self.force_speed_kmh_on_subtick: dict[tuple[int, int], float] = {}  # (env_i, call_idx) -> speed_kmh
        self._call_counter = 0
        self.closed = False

    def reset(self, force_official: bool | None = None) -> torch.Tensor:
        self._run_reset_And_observe(None, force_official)
        return self.obs_buf.clone()

    def _run_reset_And_observe(self, mask_i32: torch.Tensor | None, force_official: bool | None) -> None:
        if mask_i32 is None:
            idxs = list(range(self.envs))
        else:
            idxs = [i for i in range(self.envs) if int(mask_i32[i].item()) != 0]
        self.reset_masks.append(idxs)
        for i in idxs:
            self.live_device.s["pos"][i] = torch.tensor([0.0, 0.0, 0.0])
            self.live_device.s["vel"][i] = torch.tensor([0.0, 0.0, 0.0])
            self.live_device.s["ang"][i] = torch.tensor([0.0, 0.0, 0.0])
            self.live_device.s["forward"][i] = torch.tensor([0.0, 0.0, 1.0])
            self.live_device.s["right"][i] = torch.tensor([1.0, 0.0, 0.0])
            self.live_device.s["hit"][i] = torch.ones(4)
            self.live_device.s["grounded"][i] = 1.0
            self.live_device.n_pack[:, i] = 0.0
            self.live_device.f_pack[:, i] = 0.0
            self.drift_time[i] = 0.0
            self.drift_dir[i] = 0
            self.nitro[i] = 1
            self.route_sec[i] = 0
            self.route_lap[i] = 1
            self.route_local[i] = 0.0
            self.route_dist[i] = 0.0
            self.ended[i] = 0
            self.wall_flag[i] = 0
            self.dec_wall[i] = 0
            self.rescues[i] = 0
            self.dec_rescued[i] = 0
            self.race_ms[i] = 0.0
            self.now_ms[i] = 0.0
            if force_official is not None:
                self.official[i] = 1 if force_official else 0

    def step_want_keys(
        self,
        want_keys: torch.Tensor,
        *,
        copy: bool = False,
        solver_fast: bool = False,
        active_mask: torch.Tensor | None = None,
    ):
        call_idx = self._call_counter
        self._call_counter += 1
        self.step_log.append(
            {
                "call_idx": call_idx,
                "wk": want_keys.clone(),
                "solver_fast": bool(solver_fast),
                "active_mask": None if active_mask is None else active_mask.clone(),
            }
        )
        for i in range(self.envs):
            if active_mask is not None and int(active_mask[i].item()) == 0:
                continue
            self.ended[i] = 0
            hit_wall = (i, call_idx) in self.force_wall_on_subtick
            self.wall_flag[i] = 1 if hit_wall else 0
            self.dec_wall[i] = 1 if hit_wall else 0
            if (i, call_idx) in self.force_rescue_on_subtick:
                self.rescues[i] += 1
                self.dec_rescued[i] = 1
            else:
                self.dec_rescued[i] = 0
            up_v = int(want_keys[i, 0].item())
            lt_v = int(want_keys[i, 2].item())
            rt_v = int(want_keys[i, 3].item())
            dr_v = int(want_keys[i, 4].item())
            bs_v = int(want_keys[i, 5].item())
            ex_v = int(want_keys[i, 6].item())

            # Simple deterministic kinematics sensitive to L, R, L+R, Drift, Boost, Exceed, UP=2
            spd_delta = 1.0 + (0.5 if up_v == 2 else 0.0) + (1.5 if bs_v == 3 else 0.0) + (0.8 if ex_v == 3 else 0.0)
            self.live_device.n_pack[52, i] += spd_delta
            self.live_device.n_pack[57, i] = self.live_device.n_pack[52, i] * 3.6
            lat_delta = (1.2 if lt_v else 0.0) - (1.2 if rt_v else 0.0) + (0.3 if (lt_v and rt_v) else 0.0)
            self.live_device.n_pack[53, i] = lat_delta
            self.live_device.f_pack[0, i] = 1.0 if dr_v else 0.0
            self.drift_dir[i] = 1 if (dr_v and lt_v and not rt_v) else (-1 if (dr_v and rt_v) else 0)
            if bs_v == 3:
                self.live_device.n_pack[35, i] = 3.0
                self.live_device.n_pack[36, i] = 3000.0
            if ex_v == 3:
                self.live_device.f_pack[6, i] = 1.0

            step_dist = 0.6 + 0.02 * float(self.live_device.n_pack[52, i].item())
            forced_spd = self.force_speed_kmh_on_subtick.get((i, call_idx))
            if forced_spd is not None:
                self.live_device.n_pack[57, i] = float(forced_spd)
            self.route_dist[i] += step_dist
            self.route_local[i] += step_dist
            self.live_device.s["pos"][i, 2] += step_dist
            self.live_device.s["pos"][i, 0] += lat_delta * 0.1
            self.race_ms[i] += 8.0
            self.now_ms[i] += 8.0

            forced = self.force_finish_on_subtick.get((i, call_idx))
            if forced is not None:
                self.ended[i] = int(forced)
        return self.obs_buf, self.obs_buf, self.tail_buf

    def capture_snapshot(self, indices=None) -> dict[str, Any]:
        idx = None if indices is None else torch.as_tensor(indices, dtype=torch.long).view(-1)

        def _pick(t: torch.Tensor, dim: int = 0) -> torch.Tensor:
            return t.clone() if idx is None else t.index_select(dim, idx).clone()

        return {
            "size": self.envs if idx is None else int(idx.shape[0]),
            "s": {k: _pick(v, 0) for k, v in self.live_device.s.items()},
            "n_pack": _pick(self.live_device.n_pack, 1),
            "f_pack": _pick(self.live_device.f_pack, 1),
            "drift_time": _pick(self.drift_time),
            "drift_dir": _pick(self.drift_dir),
            "nitro": _pick(self.nitro),
            "route_sec": _pick(self.route_sec),
            "route_lap": _pick(self.route_lap),
            "route_local": _pick(self.route_local),
            "route_dist": _pick(self.route_dist),
            "ended": _pick(self.ended),
            "wall_flag": _pick(self.wall_flag),
            "rescues": _pick(self.rescues),
            "race_ms": _pick(self.race_ms),
            "now_ms": _pick(self.now_ms),
        }

    def restore_snapshot(self, snap: dict[str, Any], src_indices=None, dst_indices=None) -> None:
        s_idx = None if src_indices is None else torch.as_tensor(src_indices, dtype=torch.long).view(-1)
        d_idx = None if dst_indices is None else torch.as_tensor(dst_indices, dtype=torch.long).view(-1)

        def _put(dst: torch.Tensor, src: torch.Tensor, dim: int = 0) -> None:
            v = src if s_idx is None else src.index_select(dim, s_idx)
            if d_idx is None:
                dst.copy_(v)
            else:
                dst.index_copy_(dim, d_idx, v)

        for k, v in snap["s"].items():
            _put(self.live_device.s[k], v, 0)
        _put(self.live_device.n_pack, snap["n_pack"], 1)
        _put(self.live_device.f_pack, snap["f_pack"], 1)
        for name in ("drift_time", "drift_dir", "nitro", "route_sec", "route_lap", "route_local", "route_dist", "ended", "wall_flag", "rescues", "race_ms", "now_ms"):
            if name in snap:
                _put(getattr(self, name), snap[name], 0)

    def close(self) -> None:
        self.closed = True


# ---------------------------------------------------------------------------
# Unit Tests (Pure CPU)
# ---------------------------------------------------------------------------
@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class TestV22ToggleObsContract(unittest.TestCase):
    def test_1_locked_122d_17token_abi_contract_complete_and_disjoint(self) -> None:
        """Exact 122-d / 17-Token ABI partition check (zero gaps, zero overlaps, torch & numpy slicing)."""
        validate_macro_obs_contract()
        self.assertEqual(V22_OBS_DIM, 122)
        self.assertEqual(V22_NUM_OBS_TOKENS, 16)
        self.assertEqual(V22_NUM_TOKENS_WITH_CLS, 17)
        self.assertEqual(V22_NUM_HEADS, 6)
        self.assertEqual(
            V22_LOOKAHEAD_M,
            (8.0, 16.0, 26.0, 38.0, 52.0, 68.0, 86.0, 108.0, 134.0, 165.0, 200.0, 245.0),
        )
        self.assertEqual(V22_TOKEN_DIMS, (22, 35, 12, 5) + (4,) * 12)
        self.assertEqual(sum(V22_TOKEN_DIMS), 122)

        # Verify exact locked spans from #686
        self.assertEqual(V22_TOKEN_SLICES["T0_kinematics"], ((0, 13), (38, 43), (106, 110)))
        self.assertEqual(V22_TOKEN_SLICES["T1_boost_drift"], ((13, 33), (86, 94), (115, 122)))
        self.assertEqual(V22_TOKEN_SLICES["T2_wall_curb_lidar"], ((79, 86), (110, 115)))
        self.assertEqual(V22_TOKEN_SLICES["T3_prev_action"], ((33, 38),))
        self.assertEqual(V22_TOKEN_SLICES["T4_wp_8m"], ((43, 47),))
        self.assertEqual(V22_TOKEN_SLICES["T12_wp_134m"], ((75, 79),))
        self.assertEqual(V22_TOKEN_SLICES["T13_wp_165m"], ((94, 98),))
        self.assertEqual(V22_TOKEN_SLICES["T15_wp_245m"], ((102, 106),))

        # Torch & NumPy slicing produce identical values & exact shapes on batched (B, T, 122)
        obs_t = torch.arange(2 * 3 * 122, dtype=torch.float32).reshape(2, 3, 122)
        obs_np = obs_t.numpy()
        toks_t = slice_v22_tokens_torch(obs_t)
        toks_np = slice_v22_tokens_numpy(obs_np)
        self.assertEqual(len(toks_t), 16)
        self.assertEqual(len(toks_np), 16)
        for name, dim, tt, tn in zip(V22_TOKEN_NAMES, V22_TOKEN_DIMS, toks_t, toks_np):
            self.assertEqual(tuple(tt.shape), (2, 3, dim), name)
            self.assertEqual(tn.shape, (2, 3, dim), name)
            self.assertTrue(np.array_equal(tt.numpy(), tn), name)

        d_t = slice_v22_tokens_torch_dict(obs_t)
        d_np = slice_v22_tokens_numpy_dict(obs_np)
        self.assertEqual(set(d_t.keys()), set(V22_TOKEN_NAMES))
        self.assertEqual(set(d_np.keys()), set(V22_TOKEN_NAMES))

    def test_2_obs_v22_assembly_12_rays_12_waypoints_4wheels_and_nan_guard(self) -> None:
        """122-d CPU ref assembly: 12 rays, 12 lookahead waypoints w/ lap wrap-around, 4 wheels, NaN guard, env_mask."""
        env = _MockV22VecEnv(B=3)
        cl = V22CenterlineTable.make_synthetic_circle(radius=100.0, n_sections=8, device="cpu")
        # Env 0: near lap wrap-around (`lap_len - 20m`) so far waypoints (86..245m) wrap cleanly past 0!
        env.route_sec[0] = 0
        env.route_local[0] = float(cl.lap_length - 20.0)
        env.route_dist[0] = float(cl.lap_length - 20.0)
        # Env 1: airborne on rear-right wheel (`hit = [1, 1, 1, 0]`) + NaN/Inf injection test!
        env.live_device.s["hit"][1] = torch.tensor([1.0, 1.0, 1.0, 0.0])
        env.live_device.n_pack[52, 1] = float("nan")
        env.live_device.n_pack[53, 1] = float("inf")
        # Env 2: full 4-wheel grounded high-speed drift + dual boost
        env.live_device.n_pack[52, 2] = 75.0
        env.live_device.n_pack[53, 2] = 12.0
        env.live_device.n_pack[57, 2] = 270.0
        env.live_device.n_pack[35, 2] = 10.0
        env.live_device.n_pack[36, 2] = 1500.0
        env.live_device.n_pack[34, 2] = 0.6

        held_3 = torch.tensor([[1, 1, 1], [0, 1, 0], [1, 0, 1]], dtype=torch.int32)
        prev_act_6 = torch.tensor(
            [[1, 1, 1, 1, 0, 1], [0, 1, 0, 0, 1, 0], [1, 0, 1, 0, 0, 1]], dtype=torch.float32
        )
        airborne_ticks = torch.tensor([0, 16, 0], dtype=torch.int32)
        prev_slip = torch.zeros(3, dtype=torch.float32)
        rays = torch.tensor(
            [
                [0.8, 0.6, 0.5, 0.4, 0.5, 0.6, 0.9, 0.7, 0.6, 0.5, 0.6, 0.7],
                [float("nan"), float("inf"), -0.5, 0.25, 1.0, 1.0, 1.0, 0.3, 0.4, 0.5, 0.6, 0.7],
                [0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.8, 0.8, 0.8, 0.8, 0.8],
            ],
            dtype=torch.float32,
        )

        obs = assemble_v22_obs_cpu_ref(
            env, cl, held_3=held_3, prev_act_6=prev_act_6, airborne_ticks=airborne_ticks,
            prev_slip=prev_slip, ray_frac_12=rays,
        )
        self.assertEqual(tuple(obs.shape), (3, 122))
        self.assertTrue(v22_check_obs_finite(obs), "122-d obs must sanitize all NaN/Inf inputs")

        # Verify T3 prev_action & L+R simultaneous hold visible on env 0
        self.assertEqual(obs[0, 33:38].tolist(), [1.0, 1.0, 1.0, 1.0, 0.0])
        self.assertAlmostEqual(float(obs[0, 115].item()), 1.0)  # prev_sboost_tap
        # Verify 4-wheel grounded [106:110] and all4 [116]
        self.assertEqual(obs[1, 106:110].tolist(), [1.0, 1.0, 1.0, 0.0])
        self.assertEqual(float(obs[1, 116].item()), 0.0)
        self.assertEqual(obs[2, 106:110].tolist(), [1.0, 1.0, 1.0, 1.0])
        self.assertEqual(float(obs[2, 116].item()), 1.0)
        # Verify wall/curb lidar & nearest_wall_dist [118]
        self.assertAlmostEqual(float(obs[0, 118].item()), 0.4, places=5)
        self.assertAlmostEqual(float(obs[1, 79].item()), 1.0, places=5)  # NaN ray -> 1.0
        self.assertAlmostEqual(float(obs[1, 82].item()), 0.25, places=5)
        self.assertAlmostEqual(float(obs[1, 118].item()), 0.25, places=5)
        self.assertAlmostEqual(float(obs[1, 110].item()), 0.3, places=5)  # curb ray 0

        # Verify env_mask selective update only touches masked row (row 1) and preserves rows 0 & 2 bit-exactly
        obs_before = obs.clone()
        slip_before = prev_slip.clone()
        env.live_device.n_pack[52, 0] = 99.0  # should NOT affect row 0 because mask[0] == 0
        env.live_device.s["hit"][1] = torch.ones(4)
        mask = torch.tensor([0, 1, 0], dtype=torch.int32)
        assemble_v22_obs_cpu_ref(
            env, cl, held_3=held_3, prev_act_6=prev_act_6, airborne_ticks=airborne_ticks,
            prev_slip=prev_slip, ray_frac_12=rays, env_mask=mask, out=obs,
        )
        self.assertTrue(torch.equal(obs[0], obs_before[0]))
        self.assertTrue(torch.equal(obs[2], obs_before[2]))
        self.assertEqual(float(prev_slip[0].item()), float(slip_before[0].item()))
        self.assertEqual(float(prev_slip[2].item()), float(slip_before[2].item()))
        self.assertEqual(float(obs[1, 116].item()), 1.0)

    def test_3_lr_simultaneous_hold_sboost_tap_and_strict_8ms_roundtrip(self) -> None:
        """L+R simultaneous hold + SBoost_tap + direct/toggle modes round-trip losslessly via `edges_to_want_keys(..., strict=True)`."""
        # Sequence exercising:
        #   t=0: SBoost_tap=1 while UP not yet held (must emit clean up=1) + L=1
        #   t=1: L=1 & R=1 simultaneous (New-Cut / TokTok) + Drift=1 + SBoost_tap=1 (up=2 on sub0, up=1 on sub1!)
        #   t=2: Release R -> L=1 only + Nitro=1 (pulse=3)
        #   t=3: Press R again (L=1 & R=1) + Exceed=1 (pulse=3)
        #   t=4: Release both -> straight + Nitro=1 + SBoost_tap=1
        #   t=5: Simultaneous 0->(L=1 & R=1) in exact same tick + Drift=1
        direct_seq = np.array(
            [
                [1, 0, 0, 0, 0, 1],
                [1, 1, 1, 0, 0, 1],
                [1, 0, 1, 1, 0, 0],
                [1, 1, 0, 0, 1, 0],
                [0, 0, 0, 1, 0, 1],
                [1, 1, 1, 0, 0, 0],
            ],
            dtype=np.int32,
        )
        wk_direct = actions_to_want_keys_8ms(direct_seq, key_mode="direct")
        self.assertEqual(wk_direct.shape, (12, 7))
        # t=0 sub0: UP=1 (not 2 because UP wasn't held yet!)
        self.assertEqual(int(wk_direct[0, 0]), 1)
        # t=1 sub0: UP=2 (SBoost_tap while UP held!), L=1, R=1, Drift=1; sub1: UP=1 restored!
        self.assertEqual(wk_direct[2, :5].tolist(), [2, 0, 1, 1, 1])
        self.assertEqual(wk_direct[3, :5].tolist(), [1, 0, 1, 1, 1])
        # t=2 sub0: Nitro=3 pulse, sub1: Nitro=0
        self.assertEqual(int(wk_direct[4, 5]), 3)
        self.assertEqual(int(wk_direct[5, 5]), 0)
        # t=3 sub0: L=1 & R=1 + Exceed=3 pulse
        self.assertEqual(wk_direct[6, [2, 3, 6]].tolist(), [1, 1, 3])

        # Equivalent toggle sequence that produces BIT-IDENTICAL 8ms want_keys!
        toggle_seq = np.array(
            [
                [1, 0, 0, 0, 0, 1],  # held: 000 -> 100
                [0, 1, 1, 0, 0, 1],  # held: 100 -> 111
                [0, 1, 0, 1, 0, 0],  # held: 111 -> 101
                [0, 1, 1, 0, 1, 0],  # held: 101 -> 110
                [1, 1, 0, 1, 0, 1],  # held: 110 -> 000
                [1, 1, 1, 0, 0, 0],  # held: 000 -> 111
            ],
            dtype=np.int32,
        )
        wk_toggle = actions_to_want_keys_8ms(toggle_seq, key_mode="toggle")
        self.assertTrue(np.array_equal(wk_direct, wk_toggle))

        # Strict lossless round-trip export (`edges_to_want_keys(..., strict=True)` + real `rl/fingering.py` check!)
        sys.path.insert(0, str(WEBCLONE_DIR / "rl"))
        import fingering as fingering_mod

        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "v22_test_8ms.json"
            doc = export_8ms_replay_json(wk_direct, track="village_R01", kart=1636, strict=True, out_path=out_json)
            self.assertEqual(doc["format"], "kart-ai-live-trajectory-v1")
            self.assertTrue(doc["strictVerified"])
            self.assertEqual(doc["numTicks"], 12)
            self.assertEqual(doc["dualTapCount"], 2)
            self.assertEqual(fingering_mod.standard_problems(doc), [])
            self.assertEqual(fingering_mod.ranking_problems(doc, out_json.stat().st_size), [])
            self.assertTrue(out_json.is_file())
            reloaded = json.loads(out_json.read_text("utf-8"))
            self.assertEqual(len(reloaded["ticks"]), 12)
            # Confirm t=1 sub0 (tick 2) emitted 0ms UP retap [{2,false},{2,true}] + R down + Drift down
            edges_t2 = [(e["action"], e["down"]) for e in reloaded["ticks"][2]["edges"]]
            self.assertIn((2, False), edges_t2)
            self.assertIn((2, True), edges_t2)
            self.assertIn((1, True), edges_t2)
            self.assertIn((4, True), edges_t2)
            self.assertTrue(reloaded["ticks"][2]["keys"]["left"])
            self.assertTrue(reloaded["ticks"][2]["keys"]["right"])

            # Verify V22ToggleEnvAdapter live recording + `export_strict_8ms_json` + `get_audit_stats`
            mock_env = _MockV22VecEnv(B=1, auto_reset=False)
            mock_env.dual_auto = False
            mock_env.dual_boost_auto = False
            live_adapter = V22ToggleEnvAdapter(mock_env, key_mode="direct", grounded_boost_guard=True)
            live_adapter.reset()
            for row in direct_seq:
                live_adapter.step(torch.as_tensor(row[None, :], dtype=torch.int32))
            live_json = Path(tmp) / "v22_live_adapter_8ms.json"
            live_doc = live_adapter.export_strict_8ms_json(live_json, env_idx=0)
            self.assertEqual(fingering_mod.standard_problems(live_doc), [])
            self.assertEqual(fingering_mod.ranking_problems(live_doc, live_json.stat().st_size), [])
            self.assertEqual(live_doc["audit"]["airborne_starts"], 0)
            self.assertEqual(live_adapter.get_audit_stats()["airborne_starts"], 0)
            self.assertEqual(live_doc["numTicks"], 12)

    def test_4_grounded_boost_guard_and_airborne_starts_telemetry(self) -> None:
        """4-wheel grounded boost guard blocks airborne Nitro/Exceed/SBoost starts and reports `airborne_starts == 0`."""
        for guard in (True, False):
            env = _MockV22VecEnv(B=2, auto_reset=False)
            adapter = V22ToggleEnvAdapter(env, key_mode="direct", grounded_boost_guard=guard)
            adapter.reset()

            # Step 0: both envs 4-wheel grounded -> hold UP so UP_RETAP is armed
            adapter.step(torch.tensor([[0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0]], dtype=torch.int32))

            # Env 0 loses 1 wheel contact (`hit = [1, 1, 1, 0]`) & has b50 mini-boost window; Env 1 stays 4-wheel grounded
            env.live_device.s["hit"][0] = torch.tensor([1.0, 1.0, 1.0, 0.0])
            env.live_device.n_pack[34, :] = 0.5
            obs, _, _ = adapter.step(torch.tensor([[1, 1, 0, 1, 1, 1], [1, 1, 0, 1, 1, 1]], dtype=torch.int32))

            wk0 = adapter.last_want_keys_sub0
            # Env 1 (all 4 wheels grounded) ALWAYS gets full Nitro=3, Exceed=3, SBoost UP=2, AND L+R=1,1!
            self.assertEqual(wk0[1, [0, 2, 3, 5, 6]].tolist(), [2, 1, 1, 3, 3])
            self.assertEqual(adapter.dual_lr_steps, 2)

            if guard:
                # Env 0 (3/4 wheels grounded): L+R steering passes through, but Nitro/Exceed/SBoost are blocked!
                self.assertEqual(wk0[0, [0, 2, 3, 5, 6]].tolist(), [1, 1, 1, 0, 0])
                self.assertEqual(adapter.airborne_starts, 0)
                self.assertEqual(adapter.airborne_blocked, 1)
                self.assertGreater(float(obs[0, 117].item()), 0.0)  # airborne_time_norm > 0
            else:
                self.assertEqual(wk0[0, [0, 2, 3, 5, 6]].tolist(), [2, 1, 1, 3, 3])
                self.assertEqual(adapter.airborne_starts, 1)
                self.assertEqual(adapter.airborne_blocked, 0)

    def test_5_adapter_16ms_ar2_subticks_done2_final_obs_and_pure_time_reward(self) -> None:
        """16ms ar=2: sub-tick 0 skips obs, sub-tick 0 finisher freezes on sub-tick 1, done==2 preserves pre-reset `final_obs`."""
        env = _MockV22VecEnv(B=3, auto_reset=True, max_steps=4)  # max_decision_steps = 2
        adapter = V22ToggleEnvAdapter(
            env,
            key_mode="toggle",
            grounded_boost_guard=True,
            pure_time_reward=True,
            max_decision_steps=2,
            time_penalty_per_step=0.016,
            progress_scale=0.05,
            finish_bonus=50.0,
        )
        obs0 = adapter.reset()
        self.assertEqual(tuple(obs0.shape), (3, 122))
        self.assertFalse(env.auto_reset)  # adapter owns auto-reset at 16ms boundary

        # Decision step 0 (calls 0 & 1): Env 0 finishes on sub-tick 0 (call 0)!
        env.force_finish_on_subtick[(0, 0)] = 1
        act0 = torch.tensor([[1, 1, 1, 0, 0, 0], [1, 0, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0]], dtype=torch.int32)
        next_obs1, final_obs1, tail1 = adapter.step(act0, copy=True)

        # Both sub-ticks ran with solver_fast=True (skipping legacy 160-d obs & 165-probe lidar!)
        self.assertEqual(len(env.step_log), 2)
        self.assertTrue(env.step_log[0]["solver_fast"])
        self.assertTrue(env.step_log[1]["solver_fast"])
        # Env 0 was masked out on sub-tick 1 so its terminal state stayed frozen!
        self.assertEqual(env.step_log[1]["active_mask"].tolist(), [0, 1, 1])
        # Env 0: done==1, outcome==1, reward includes +50.0 finish_bonus, final_obs has held L+R+Drift=[1,1,1],
        # while post-reset next_obs has held=[0,0,0]!
        self.assertEqual(tail1[:, 1].tolist(), [1.0, 0.0, 0.0])
        self.assertEqual(tail1[:, 2].tolist(), [1.0, 0.0, 0.0])
        self.assertGreater(float(tail1[0, 0].item()), 49.9)
        self.assertEqual(final_obs1[0, 33:36].tolist(), [1.0, 1.0, 1.0])
        self.assertEqual(next_obs1[0, 33:36].tolist(), [0.0, 0.0, 0.0])
        # Envs 1 & 2 kept their toggled held state
        self.assertEqual(next_obs1[1, 33:36].tolist(), [1.0, 0.0, 0.0])
        self.assertEqual(next_obs1[2, 33:36].tolist(), [0.0, 1.0, 0.0])

        # Decision step 1: Envs 1 & 2 reach decision_steps == 2 == max_decision_steps -> done == 2 truncation!
        act1 = torch.zeros((3, 6), dtype=torch.int32)  # toggle=0 keeps held keys unchanged!
        next_obs2, final_obs2, tail2 = adapter.step(act1, copy=True)
        self.assertEqual(tail2[:, 1].tolist(), [0.0, 2.0, 2.0])
        self.assertEqual(tail2[:, 2].tolist(), [0.0, 5.0, 5.0])
        # Truncated envs 1 & 2: final_obs2 holds PRE-RESET non-zero progress & held keys, next_obs2 holds POST-RESET zeros!
        self.assertGreater(float(final_obs2[1, 42].item()), 0.0)
        self.assertEqual(final_obs2[1, 33:36].tolist(), [1.0, 0.0, 0.0])
        self.assertAlmostEqual(float(next_obs2[1, 42].item()), 0.0, places=6)
        self.assertEqual(next_obs2[1, 33:36].tolist(), [0.0, 0.0, 0.0])
        # Env 0 (running step 1 of episode 2) was NOT reset
        self.assertGreater(float(next_obs2[0, 42].item()), 0.0)

        adapter.close()
        self.assertTrue(env.auto_reset)  # restored cleanly on close
        self.assertTrue(env.closed)

    def test_6_go_explore_snapshot_capture_and_batch_restore_zero_drift(self) -> None:
        """Go-Explore GPU snapshot capture & batch-restore preserves physics + held_3 + toggle state with 0 drift."""
        env = _MockV22VecEnv(B=4, auto_reset=False)
        adapter = V22ToggleEnvAdapter(env, key_mode="toggle", grounded_boost_guard=True)
        adapter.reset()

        # Advance 3 steps with distinct toggle actions per env (including L+R hold on env 1)
        a_init = torch.tensor(
            [
                [1, 0, 0, 0, 0, 0],
                [1, 1, 1, 1, 0, 0],
                [0, 1, 1, 0, 1, 0],
                [1, 0, 1, 0, 0, 1],
            ],
            dtype=torch.int32,
        )
        for _ in range(3):
            adapter.step(a_init, copy=False)

        # Capture subset snapshots from env 1 and env 3
        snap = adapter.capture_go_explore_snapshot(env_indices=[1, 3])
        ref_obs_1 = adapter.obs_buf[1].clone()
        ref_obs_3 = adapter.obs_buf[3].clone()
        ref_held_1 = adapter.held_3[1].clone()
        ref_held_3 = adapter.held_3[3].clone()

        # Step forward 2 more steps from the snapshot to build ground-truth future trajectory for env 1 & env 3
        probe_act = torch.tensor([[0, 1, 0, 1, 0, 1]] * 4, dtype=torch.int32)
        gt_obs, _, gt_tail = adapter.step(probe_act, copy=True)
        gt_obs_1, gt_tail_1 = gt_obs[1].clone(), gt_tail[1].clone()
        gt_obs_3, gt_tail_3 = gt_obs[3].clone(), gt_tail[3].clone()

        # Completely wipe/reset all envs, then batch-restore snap[0, 1] -> dst envs [0, 2]!
        adapter.reset()
        adapter.restore_go_explore_snapshot(snap, src_indices=[0, 1], dst_indices=[0, 2], recompute_obs=False)
        self.assertTrue(torch.equal(adapter.obs_buf[0], ref_obs_1))
        self.assertTrue(torch.equal(adapter.obs_buf[2], ref_obs_3))
        self.assertTrue(torch.equal(adapter.held_3[0], ref_held_1))
        self.assertTrue(torch.equal(adapter.held_3[2], ref_held_3))

        # Re-step with the exact same toggle action -> restored envs [0, 2] MUST match ground-truth [1, 3] bit-for-bit!
        re_obs, _, re_tail = adapter.step(probe_act, copy=True)
        self.assertTrue(torch.equal(re_obs[0], gt_obs_1))
        self.assertTrue(torch.equal(re_tail[0], gt_tail_1))
        self.assertTrue(torch.equal(re_obs[2], gt_obs_3))
        self.assertTrue(torch.equal(re_tail[2], gt_tail_3))

    def test_7_static_lr_audit_zero_sync_lf_and_node_js_edge_legality(self) -> None:
        """Static audit: L+R lossless in CUDA/Triton, zero D2H syncs in step(), pure LF, untouched .cu/OBS_DIM, optional Node JS check."""
        # 1. Pure LF check on all V22 + Battle-A touched files
        v22_files = [
            M4_DIR / "macro_obs_contract.py",
            M4_DIR / "k_obs.py",
            M4_DIR / "macro_toggle_adapter.py",
            M4_DIR / "gpu_vec_env.py",
            M4_DIR / "test_macro_obs_contract.py",
        ]
        optional_rl_trainer = WEBCLONE_DIR / "rl" / "train_macro_ppo.py"
        if optional_rl_trainer.is_file():
            v22_files.append(optional_rl_trainer)
        for p in v22_files:
            raw = p.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"{p.name} must use pure LF line endings")

        # 2. Verify kart_megakernel.cu (+ modular kernels/*.cuh) supports L+R simultaneously (lossless PageInput contract)
        def _expand_cu(p: Path, _seen: set[Path] | None = None) -> str:
            seen = set() if _seen is None else _seen
            rp = p.resolve()
            if rp in seen:
                return ""
            seen.add(rp)
            out: list[str] = []
            for ln in rp.read_text("utf-8").splitlines():
                s = ln.strip()
                if s.startswith('#include "kernels/') and s.endswith('"'):
                    inc = (rp.parent / s.split('"', 2)[1]).resolve()
                    if inc.is_file():
                        out.append(_expand_cu(inc, seen))
                        continue
                out.append(ln)
            return "\n".join(out)

        cu_txt = _expand_cu(CUDA_NATIVE_DIR / "kart_megakernel.cu")
        self.assertIn("(lt && rt) ? 3 : (lt ? 1 : (rt ? 2 : 0))", cu_txt)
        self.assertIn("int32_t new_rs_lt = w_lt ? 1 : (right_held ? -1 : 0);", cu_txt)
        self.assertIn("int32_t new_rs_rt = w_rt ? -1 : (left_held ? 1 : 0);", cu_txt)

        # 3. Verify k_obs_rl.py untouched OBS_DIM=160/176 & independent left_held/right_held
        krl_txt = (M4_DIR / "k_obs_rl.py").read_text("utf-8")
        self.assertIn("OBS_DIM = 160", krl_txt)
        self.assertIn("OBS_V2_DIM = 176", krl_txt)
        self.assertIn("new_rs_lt = tl.where(w_lt, 1, tl.where(right_held, -1, 0))", krl_txt)
        self.assertIn("new_rs_rt = tl.where(w_rt, -1, tl.where(left_held, 1, 0))", krl_txt)

        # 4. Static AST check: ZERO `.item()` / `.cpu()` / `.synchronize()` inside `V22ToggleEnvAdapter.step()` & helpers
        adapter_tree = ast.parse((M4_DIR / "macro_toggle_adapter.py").read_text("utf-8"))
        forbidden = {"item", "cpu", "synchronize"}
        checked_methods: set[str] = set()
        zero_sync_methods = {
            "step",
            "_step_core",
            "_stage_action_u8",
            "_capture_step_graph",
            "_read_speed_kmh",
            "_read_speed_kmh_into",
            "_read_physics_state",
            "_read_physics_state_into",
            "_read_subtick_wall_hit",
            "_read_subtick_wall_hit_into",
            "_accumulate_subtick_collisions",
            "get_slot_collision_stats",
            "get_slot_heavy_wall_slams",
            "get_step_telemetry",
        }
        for node in ast.walk(adapter_tree):
            if isinstance(node, ast.ClassDef) and node.name == "V22ToggleEnvAdapter":
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name in zero_sync_methods:
                        checked_methods.add(item.name)
                        for sub in ast.walk(item):
                            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                                self.assertNotIn(
                                    sub.func.attr,
                                    forbidden,
                                    f"Forbidden D2H sync .{sub.func.attr}() in V22ToggleEnvAdapter.{item.name} at line {sub.lineno}",
                                )
        self.assertEqual(checked_methods, zero_sync_methods)

        # 5. Pure-CPU Node.js edge legality & PageInput L+R state-machine check (if `node` exists locally)
        node_bin = shutil.which("node")
        if node_bin:
            seq = np.array(
                [
                    [1, 0, 0, 0, 0, 0],  # L down
                    [1, 1, 1, 0, 0, 1],  # R down while L held + Drift + UP retap
                    [1, 0, 1, 1, 0, 0],  # R up -> instant L rawSteer=+1 + Nitro pulse
                    [1, 1, 0, 0, 1, 0],  # R down again + Drift up + Exceed pulse
                    [0, 0, 0, 0, 0, 0],  # L up, R up
                ],
                dtype=np.int32,
            )
            wk = actions_to_want_keys_8ms(seq, key_mode="direct")
            doc = export_8ms_replay_json(wk, strict=True)
            js_code = r"""
const doc = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const validActs = new Set([0, 1, 2, 3, 4, 5, 8]);
let leftHeld = false, rightHeld = false, rawSteer = 0;
let sawDualLR = false, sawUpRetap = false;
for (const tk of doc.ticks) {
  let upOff = false, upOn = false;
  for (const e of tk.edges) {
    if (!validActs.has(e.action) || typeof e.down !== 'boolean') {
      throw new Error(`Invalid edge at t=${tk.t}: ${JSON.stringify(e)}`);
    }
    if (e.action === 2 && !e.down) upOff = true;
    if (e.action === 2 && e.down) upOn = true;
    if (e.action === 0) { leftHeld = e.down; rawSteer = e.down ? 1 : (rightHeld ? -1 : 0); }
    if (e.action === 1) { rightHeld = e.down; rawSteer = e.down ? -1 : (leftHeld ? 1 : 0); }
  }
  if (upOff && upOn) sawUpRetap = true;
  if (leftHeld && rightHeld) sawDualLR = true;
  if (Boolean(tk.keys.left) !== leftHeld || Boolean(tk.keys.right) !== rightHeld) {
    throw new Error(`Held-key mismatch at t=${tk.t}`);
  }
}
if (!sawDualLR || !sawUpRetap) throw new Error(`Missing expected features: dualLR=${sawDualLR} upRetap=${sawUpRetap}`);
console.log(JSON.stringify({ ok: true, ticks: doc.ticks.length, sawDualLR, sawUpRetap, finalRawSteer: rawSteer }));
"""
            proc = subprocess.run(
                [node_bin, "-e", js_code],
                input=json.dumps(doc),
                text=True,
                capture_output=True,
                check=True,
                timeout=10,
            )
            res = json.loads(proc.stdout.strip())
            self.assertTrue(res["ok"])
            self.assertTrue(res["sawDualLR"])
            self.assertTrue(res["sawUpRetap"])
            self.assertEqual(res["finalRawSteer"], 0)

    def test_8_calibrated_reward_defaults_track_length_m_and_collision_stats(self) -> None:
        """Calibrated pure-time defaults, true 2-lap `track_length_m`, and zero-sync `get_slot_collision_stats`."""
        # 1. Calibrated pure-time reward defaults on V22ToggleEnvAdapter
        env_def = _MockV22VecEnv(B=2, auto_reset=False)
        cl_village = V22CenterlineTable.make_synthetic_circle(radius=3585.5 / (2.0 * np.pi), n_sections=16, device="cpu")
        adapter_def = V22ToggleEnvAdapter(env_def, centerline=cl_village)
        self.assertAlmostEqual(adapter_def.progress_scale, 0.05, places=6)
        self.assertAlmostEqual(adapter_def.time_penalty_per_step, 0.045, places=6)
        self.assertAlmostEqual(adapter_def.finish_bonus, 50.0, places=6)
        self.assertAlmostEqual(adapter_def.fail_penalty, 5.0, places=6)

        # 2. True 2-lap track_length_m resolution (never silently 2800.0)
        self.assertAlmostEqual(adapter_def.track_length_m, 7171.0, places=1)

        env_rl = _MockV22VecEnv(B=2, auto_reset=False)
        env_rl.route_len = 3585.5  # type: ignore[attr-defined]
        env_rl.env_laps = 2
        adapter_rl = V22ToggleEnvAdapter(env_rl)
        self.assertAlmostEqual(adapter_rl.track_length_m, 7171.0, places=1)

        env_meta = _MockV22VecEnv(B=2, auto_reset=False)
        env_meta.route_meta = {"lap_length": 1800.0}  # type: ignore[attr-defined]
        env_meta.env_laps = 3
        adapter_meta = V22ToggleEnvAdapter(env_meta)
        self.assertAlmostEqual(adapter_meta.track_length_m, 5400.0, places=1)

        env_syn = _MockV22VecEnv(B=2, auto_reset=False)
        adapter_syn = V22ToggleEnvAdapter(env_syn)
        self.assertNotAlmostEqual(adapter_syn.track_length_m, 2800.0, places=1)
        self.assertAlmostEqual(adapter_syn.track_length_m, adapter_syn.assembler.centerline.lap_length * 2.0, places=2)

        # 3. Zero-sync episode_wall_hits & episode_rescues tracking + sub-tick 0 mask + auto_reset + snapshot
        env = _MockV22VecEnv(B=3, auto_reset=True, max_steps=10)
        adapter = V22ToggleEnvAdapter(env, auto_reset=True)
        adapter.reset()
        wh0, rs0 = adapter.get_slot_collision_stats()
        self.assertEqual(wh0.tolist(), [0, 0, 0])
        self.assertEqual(rs0.tolist(), [0, 0, 0])

        # Step 0 (calls 0 & 1):
        #   env 0: wall hit on sub-tick 0 AND finishes on sub-tick 0 -> wall_hits=1 (not 2!), then auto-reset to 0
        #   env 1: wall hit on sub-tick 1 -> wall_hits=1, still alive
        #   env 2: rescue on sub-tick 0 -> rescues=1, still alive
        env.force_wall_on_subtick.add((0, 0))
        env.force_finish_on_subtick[(0, 0)] = 1
        env.force_wall_on_subtick.add((1, 1))
        env.force_rescue_on_subtick.add((2, 0))
        adapter.step(torch.zeros((3, 6), dtype=torch.int32))

        # Pre-reset snapshot captured env 0's exact collision count (1, not 2!)
        self.assertEqual(adapter._last_episode_wall_hits.tolist(), [1, 1, 0])
        self.assertEqual(adapter._last_episode_rescues.tolist(), [0, 0, 1])
        # Post-auto-reset live counters: env 0 cleared to 0; envs 1 & 2 preserved!
        wh1, rs1 = adapter.get_slot_collision_stats()
        self.assertEqual(wh1.tolist(), [0, 1, 0])
        self.assertEqual(rs1.tolist(), [0, 0, 1])

        # Snapshot save/restore preserves episode_wall_hits & episode_rescues
        snap = adapter.capture_go_explore_snapshot(env_indices=[1, 2])
        adapter.reset()
        self.assertEqual(adapter.get_slot_collision_stats()[0].tolist(), [0, 0, 0])
        self.assertEqual(adapter.get_slot_collision_stats()[1].tolist(), [0, 0, 0])
        adapter.restore_go_explore_snapshot(snap, src_indices=[0, 1], dst_indices=[0, 2])
        wh2, rs2 = adapter.get_slot_collision_stats()
        self.assertEqual(wh2.tolist(), [1, 0, 0])
        self.assertEqual(rs2.tolist(), [0, 0, 1])

    def test_9_heavy_wall_slam_penalty_and_zero_sync_tracking(self) -> None:
        """V22.2: <=25 km/h light wall rubs incur 0.0 penalty & 0 heavy_slams; -169 km/h slam incurs -3.60 & heavy_slams==1."""
        env = _MockV22VecEnv(B=5, auto_reset=True, max_steps=20)
        adapter = V22ToggleEnvAdapter(env, auto_reset=True)
        self.assertAlmostEqual(adapter.heavy_wall_slam_kmh, 25.0, places=6)
        self.assertAlmostEqual(adapter.heavy_wall_slam_coef, 2.5, places=6)
        adapter.reset()

        # Verify non-destructive 2-tuple signature of get_slot_collision_stats() & new get_slot_heavy_wall_slams()
        self.assertEqual(len(adapter.get_slot_collision_stats()), 2)
        self.assertEqual(adapter.get_slot_heavy_wall_slams().tolist(), [0, 0, 0, 0, 0])

        # Set identical 250.0 km/h entry speed across all 5 slots before decision step 0 (calls 0 & 1):
        #   slot 0: clean baseline (no wall hit, stays 250 km/h) -> penalty 0.0, heavy_slams 0
        #   slot 1: -7 km/h light rub on sub-tick 0 (250 -> 243 km/h, wall_hit=True) -> penalty 0.0, wall_hits 1, heavy_slams 0
        #   slot 2: -25 km/h exact threshold rub on sub-tick 1 (250 -> 225 km/h, wall_hit=True) -> penalty 0.0, wall_hits 1, heavy_slams 0
        #   slot 3: -169 km/h heavy wall slam on sub-tick 0 (250 -> 81 km/h, wall_hit=True) -> penalty -3.60, wall_hits 1, heavy_slams 1
        #   slot 4: -100 km/h speed drop WITHOUT wall hit (250 -> 150 km/h, wall_hit=False) -> penalty 0.0, wall_hits 0, heavy_slams 0
        env.live_device.n_pack[57, :] = 250.0
        for i in range(5):
            env.force_speed_kmh_on_subtick[(i, 0)] = 250.0
            env.force_speed_kmh_on_subtick[(i, 1)] = 250.0

        env.force_wall_on_subtick.add((1, 0))
        env.force_speed_kmh_on_subtick[(1, 0)] = 243.0  # -7 km/h light rub

        env.force_wall_on_subtick.add((2, 1))
        env.force_speed_kmh_on_subtick[(2, 1)] = 225.0  # -25 km/h exact boundary

        env.force_wall_on_subtick.add((3, 0))
        env.force_speed_kmh_on_subtick[(3, 0)] = 81.0   # -169 km/h heavy slam -> 2.5 * (169 - 25) / 100 = 3.60

        env.force_speed_kmh_on_subtick[(4, 0)] = 150.0  # non-wall deceleration -> 0 penalty

        _, _, tail = adapter.step(torch.zeros((5, 6), dtype=torch.int32), copy=True)
        rew = tail[:, 0]
        base_rew = float(rew[0].item())

        self.assertAlmostEqual(float(rew[1].item()) - base_rew, 0.0, places=6)
        self.assertAlmostEqual(float(rew[2].item()) - base_rew, 0.0, places=6)
        self.assertAlmostEqual(float(rew[3].item()) - base_rew, -3.60, places=5)
        self.assertAlmostEqual(float(rew[4].item()) - base_rew, 0.0, places=6)

        wh, rs = adapter.get_slot_collision_stats()
        hs = adapter.get_slot_heavy_wall_slams()
        self.assertEqual(wh.tolist(), [0, 1, 1, 1, 0])
        self.assertEqual(rs.tolist(), [0, 0, 0, 0, 0])
        self.assertEqual(hs.tolist(), [0, 0, 0, 1, 0])

        # Go-Explore snapshot capture & restore preserves episode_heavy_wall_slams
        snap = adapter.capture_go_explore_snapshot(env_indices=[3])
        self.assertIn("episode_heavy_wall_slams", snap)
        self.assertEqual(snap["episode_heavy_wall_slams"].tolist(), [1])

        # Sub-tick 0 heavy slam + finish -> counted once in _last_episode_heavy_wall_slams, auto-reset to 0 in live tensor
        env.live_device.n_pack[57, :] = 250.0
        env.force_wall_on_subtick.add((0, 2))
        env.force_speed_kmh_on_subtick[(0, 2)] = 81.0
        env.force_finish_on_subtick[(0, 2)] = 1
        adapter.step(torch.zeros((5, 6), dtype=torch.int32), copy=True)
        self.assertEqual(adapter._last_episode_heavy_wall_slams[0].item(), 1)
        self.assertEqual(adapter.get_slot_heavy_wall_slams()[0].item(), 0)

        # Restore snapshot into slot 0 -> episode_heavy_wall_slams[0] becomes 1 again; reset() clears all to 0
        adapter.restore_go_explore_snapshot(snap, src_indices=[0], dst_indices=[0])
        self.assertEqual(adapter.get_slot_heavy_wall_slams()[0].item(), 1)
        adapter.reset()
        self.assertEqual(adapter.get_slot_heavy_wall_slams().tolist(), [0, 0, 0, 0, 0])

        # Safe fallback when live_device lacks n_pack or has < 58 rows
        orig_n_pack = env.live_device.n_pack
        env.live_device.n_pack = torch.zeros((10, 5), dtype=torch.float32)
        self.assertEqual(adapter._read_speed_kmh().tolist(), [0.0] * 5)
        delattr(env.live_device, "n_pack")
        self.assertEqual(adapter._read_speed_kmh().tolist(), [0.0] * 5)
        env.live_device.n_pack = orig_n_pack

    def test_10_v22_4_step_telemetry_zero_sync_views_and_safe_fallback(self) -> None:
        """V22.4: get_step_telemetry() exposes zero-copy device buffers for wall_drop_kmh, speed_kmh, physics_state, step_rescued."""
        env = _MockV22VecEnv(B=4, auto_reset=True, max_steps=10)
        adapter = V22ToggleEnvAdapter(env, auto_reset=True)
        adapter.reset()

        telem0 = adapter.get_step_telemetry()
        self.assertEqual(set(telem0.keys()), {"wall_drop_kmh", "speed_kmh", "physics_state", "step_rescued"})
        # Zero-copy identity views onto persistent buffers
        self.assertIs(telem0["wall_drop_kmh"], adapter.last_wall_drop_kmh)
        self.assertIs(telem0["speed_kmh"], adapter.last_speed_kmh)
        self.assertIs(telem0["physics_state"], adapter.last_physics_state)
        self.assertIs(telem0["step_rescued"], adapter.last_step_rescued)
        self.assertEqual(telem0["wall_drop_kmh"].dtype, torch.float32)
        self.assertEqual(telem0["speed_kmh"].dtype, torch.float32)
        self.assertEqual(telem0["physics_state"].dtype, torch.int32)
        self.assertEqual(telem0["step_rescued"].dtype, torch.int32)
        self.assertEqual(telem0["wall_drop_kmh"].tolist(), [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(telem0["speed_kmh"].tolist(), [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(telem0["physics_state"].tolist(), [0, 0, 0, 0])
        self.assertEqual(telem0["step_rescued"].tolist(), [0, 0, 0, 0])

        # Setup step 0 (calls 0 & 1):
        #   slot 0: wall drop 250 -> 190 (-60 km/h) on sub-tick 0 + finishes on sub-tick 0 (auto-reset!) + ps=10
        #   slot 1: normal cruise at 240 km/h + ps=3 (nitro)
        #   slot 2: rescue on sub-tick 1 + ps=2 (mini boost) + 210 km/h
        #   slot 3: wall drop 250 -> 238 (-12 km/h) on sub-tick 1 + ps=4 (transform boost)
        env.live_device.n_pack[57, :] = 250.0
        env.live_device.n_pack[35, 0] = 10.0
        env.live_device.n_pack[35, 1] = 3.0
        env.live_device.n_pack[35, 2] = 2.0
        env.live_device.n_pack[35, 3] = 4.0

        env.force_wall_on_subtick.add((0, 0))
        env.force_speed_kmh_on_subtick[(0, 0)] = 190.0
        env.force_finish_on_subtick[(0, 0)] = 1
        env.force_rescue_on_subtick.add((0, 0))

        env.force_speed_kmh_on_subtick[(1, 0)] = 240.0
        env.force_speed_kmh_on_subtick[(1, 1)] = 240.0

        env.force_speed_kmh_on_subtick[(2, 0)] = 210.0
        env.force_speed_kmh_on_subtick[(2, 1)] = 210.0
        env.force_rescue_on_subtick.add((2, 1))

        env.force_speed_kmh_on_subtick[(3, 0)] = 250.0
        env.force_wall_on_subtick.add((3, 1))
        env.force_speed_kmh_on_subtick[(3, 1)] = 238.0

        adapter.step(torch.zeros((4, 6), dtype=torch.int32), copy=False)

        telem1 = adapter.get_step_telemetry()
        # Even though slot 0 auto-reset, last_* preserves its pre-reset step telemetry!
        self.assertAlmostEqual(float(telem1["wall_drop_kmh"][0].item()), 60.0, places=4)
        self.assertAlmostEqual(float(telem1["wall_drop_kmh"][1].item()), 0.0, places=4)
        self.assertAlmostEqual(float(telem1["wall_drop_kmh"][2].item()), 0.0, places=4)
        self.assertAlmostEqual(float(telem1["wall_drop_kmh"][3].item()), 12.0, places=4)
        self.assertEqual(telem1["speed_kmh"].tolist(), [190.0, 240.0, 210.0, 238.0])
        self.assertEqual(telem1["physics_state"].tolist(), [10, 3, 2, 4])
        self.assertEqual(telem1["step_rescued"].tolist(), [1, 0, 1, 0])

        # Next clean step (calls 2 & 3): step_rescued reports per-step delta (0), NOT cumulative episode_rescues!
        adapter.step(torch.zeros((4, 6), dtype=torch.int32), copy=False)
        self.assertEqual(adapter.get_step_telemetry()["step_rescued"].tolist(), [0, 0, 0, 0])
        self.assertEqual(adapter.episode_rescues[2].item(), 1)

        # Safe fallback when n_pack lacks row 35 or is missing
        orig_n_pack = env.live_device.n_pack
        env.live_device.n_pack = torch.zeros((20, 4), dtype=torch.float32)
        self.assertEqual(adapter._read_physics_state().tolist(), [0, 0, 0, 0])
        delattr(env.live_device, "n_pack")
        self.assertEqual(adapter._read_physics_state().tolist(), [0, 0, 0, 0])
        env.live_device.n_pack = orig_n_pack

        # reset() clears all 4 step telemetry buffers
        adapter.reset()
        self.assertEqual(adapter.last_wall_drop_kmh.tolist(), [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(adapter.last_speed_kmh.tolist(), [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(adapter.last_physics_state.tolist(), [0, 0, 0, 0])
        self.assertEqual(adapter.last_step_rescued.tolist(), [0, 0, 0, 0])

    def test_11_a1_auto_reset_observe_false_skips_legacy_obs_and_lidar(self) -> None:
        """A1: GpuVecEnv._run_reset_And_observe(..., observe=False) skips legacy 160-d obs & 165-ray lidar; V22 passes observe=False."""
        import gpu_vec_env as gve

        # 1. Exercise real GpuVecEnv._run_reset_And_observe with mocked Triton kernels & gpu_grid on CPU
        B = 4
        env = object.__new__(gve.GpuVecEnv)
        env.envs = B
        env.env_block = 64
        env.device = torch.device("cpu")
        env.shared_rng = False
        env.hist_frames = 4
        env.frame_obs_dim = 176
        env._hist_block_d = 256
        env.slot_cap = 2
        env.item_mode = False
        env.team_booster = False
        env.obs_v2 = True
        env.env_laps = 2
        env.tick_ms = 8
        env.last_sec_len = 100.0
        env.drift_max_gauge = 4000.0
        env.inst_gauge_len = 1000.0
        env.inst_min_usable = 300.0
        env.charger_use_count_u32 = 3
        env.charger_dur = 3000.0
        env.trace = {}
        env.options = types.SimpleNamespace(
            start_section=None,
            shortcut_practice=0.0,
            official_prob=0.5,
            finish_aware=True,
            flying_start=False,
            reverse_start=False,
        )
        z_f32 = lambda *sh: torch.zeros(sh, dtype=torch.float32)
        z_f64 = lambda *sh: torch.zeros(sh, dtype=torch.float64)
        z_i32 = lambda *sh: torch.zeros(sh, dtype=torch.int32)
        z_i64 = lambda *sh: torch.zeros(sh, dtype=torch.int64)
        s = {
            k: z_f32(B, 3)
            for k in (
                "pos", "vel", "ang", "right", "forward", "up", "avg_n", "sv", "aux",
                "gravity", "special_n", "staged_f", "staged_t", "extra",
            )
        }
        s.update(
            {
                "hit": z_f32(B, 4),
                "normals": z_f32(B, 4, 3),
                "comp": z_f32(B, 4),
                "delta": z_f32(B, 4),
                "grounded": z_f32(B),
                "obstacle": z_f32(B),
                "surface": z_f32(B),
                "road_factor": z_f32(B),
                "rail": z_f32(B),
                "rail_id": z_i32(B),
            }
        )
        env.live_device = types.SimpleNamespace(
            s=s,
            n_pack=z_f32(90, B),
            f_pack=z_f32(34, B),
            now_i=z_i64(B),
            moto_i=z_i64(B),
        )
        env.gpu_meta = types.SimpleNamespace(
            n_sections=4,
            n_sc_starts=0,
            sc_starts_sec=z_i32(1),
            sc_starts_pos=z_f32(1, 3),
            sc_starts_fwd=z_f32(1, 3),
            gate_in_c=z_f32(4, 3),
            gate_in_n=z_f32(4, 3),
            gate_out_c=z_f32(4, 3),
            gate_out_n=z_f32(4, 3),
            progress_metres=z_f32(4),
            jump_hint=z_i32(4),
            next_sec=z_i32(4),
            has_finish=False,
            finish_first=z_f32(3),
            finish_regular=z_f32(3),
            finish_final=z_f32(3),
            starts_for_pin=lambda _pin: (1, z_i32(1), z_f32(1, 3), z_f32(1, 3)),
        )
        env.gpu_grid = types.SimpleNamespace(
            tri_ax=z_f64(2), tri_ay=z_f64(2), tri_az=z_f64(2),
            tri_abx=z_f32(2), tri_aby=z_f32(2), tri_abz=z_f32(2),
            tri_acx=z_f32(2), tri_acy=z_f32(2), tri_acz=z_f32(2),
            tri_min_y=z_f64(2), tri_max_y=z_f64(2),
            cell_min_y=z_f64(2), cell_max_y=z_f64(2),
            floor_start=z_i32(2), floor_items=z_i32(2),
            x0=0, y0=0, width=1, height=1, ntri=1,
            probe_ground=mock.MagicMock(),
            march_lidar=mock.MagicMock(),
        )
        for name, val in (
            ("_dummy_mask", z_i32(1)),
            ("macro_rdown_step", z_i32(B)),
            ("macro_rdown_dir", z_i32(B)),
            ("ordered_held", z_i32(B, 7)),
            ("ordered_rescues", z_i32(B)),
            ("ordered_valid", z_i32(B)),
            ("ordered_acc_meta", z_i32(B, 2)),
            ("ordered_tacho_ms", z_f64(B)),
            ("rng_state", z_i64(B)),
            ("pos_lo", z_f64(B, 3)),
            ("vel_lo", z_f64(B, 3)),
            ("off_vec", z_f32(71)),
            ("off_num", z_f32(90)),
            ("off_flg", z_f32(34)),
            ("off_pos_lo", z_f64(3)),
            ("off_vel_lo", z_f64(3)),
            ("off_route_sec", 0),
            ("off_route_lap", 1),
            ("off_route_local", 0.0),
            ("off_route_comp", 0.0),
            ("off_route_dist", 0.0),
            ("off_now_ms", 0.0),
            ("off_start_at", 0.0),
            ("off_anim_state", 0),
            ("off_anim_entered", 0.0),
            ("off_anim_override", 0.0),
            ("off_anim_last_ps", 0.0),
            ("fresh_vec", z_f32(71)),
            ("fresh_num", z_f32(90)),
            ("fresh_flg", z_f32(34)),
            ("held_keys", z_i32(B, 7)),
            ("acc_i32", z_i32(B, 10)),
            ("drift_time", z_f32(B)),
            ("drift_dir", z_i32(B)),
            ("speed_slots", z_i32(B, 2)),
            ("slot_dis", z_i32(B, 2)),
            ("nitro", z_i32(B)),
            ("team_q_len", z_i32(B)),
            ("team_win_end", z_f64(B)),
            ("anim_state", z_i32(B)),
            ("anim_entered", z_f64(B)),
            ("anim_override", z_f64(B)),
            ("anim_last_ps", z_f32(B)),
            ("last_pos", z_f32(B, 3)),
            ("route_sec", z_i32(B)),
            ("route_lap", z_i32(B)),
            ("route_local", z_f32(B)),
            ("route_comp", z_f32(B)),
            ("route_dist", z_f32(B)),
            ("rl_sec", z_i32(B)),
            ("rl_base", z_f64(B)),
            ("potential", z_f64(B)),
            ("start_pot", z_f64(B)),
            ("best_pot", z_f64(B)),
            ("best_step", z_i32(B)),
            ("progress", z_f64(B)),
            ("steps", z_i32(B)),
            ("wall_flag", z_i32(B)),
            ("prev_act", z_f32(B, 5)),
            ("prev_spd", z_f64(B)),
            ("official", z_i32(B)),
            ("now_ms", z_f64(B)),
            ("start_at", z_f64(B)),
            ("race_ms", z_f32(B)),
            ("charger_exp", z_f64(B)),
            ("gauge_prev", z_f64(B)),
            ("boosters_prev", z_i32(B)),
            ("mini_prev", z_i32(B)),
            ("ex_active", z_i32(B)),
            ("ex_win", z_i32(B)),
            ("ex_cd", z_i32(B)),
            ("ex_start", z_f64(B)),
            ("ex_peak", z_f64(B)),
            ("shortcut_bonus", z_f64(B)),
            ("shortcut_awarded", z_i64(B, 4)),
            ("shortcut_base_lap", z_i32(B)),
            ("last_route_dist", z_f64(B)),
            ("last_race_ms", z_f64(B)),
            ("ksv_anc_ms", z_f64(B)),
            ("ksv_anc_race", z_f64(B)),
            ("rescues", z_i32(B)),
            ("best_dist", z_f64(B)),
            ("rescue_grace", z_i32(B)),
            ("guard_lap", z_i32(B)),
            ("creep_step", z_i32(B)),
            ("creep_prog", z_f64(B)),
            ("missing_gnd", z_i32(B)),
            ("low_spd_at", z_f64(B)),
            ("below_buf", z_f32(B)),
            ("ground_buf", z_f64(B)),
            ("obs_buf", z_f32(B, 176 * 4)),
        ):
            setattr(env, name, val)

        reset_k_spy = mock.MagicMock()
        car_obs_spy = mock.MagicMock()
        fill_hist_spy = mock.MagicMock()
        reset_k = mock.MagicMock()
        reset_k.__getitem__.return_value = reset_k_spy
        car_obs_k = mock.MagicMock()
        car_obs_k.__getitem__.return_value = car_obs_spy
        fill_hist_k = mock.MagicMock()
        fill_hist_k.__getitem__.return_value = fill_hist_spy

        mask = torch.tensor([1, 0, 1, 0], dtype=torch.int32)
        with (
            mock.patch.object(gve, "reset_envs_kernel", reset_k),
            mock.patch.object(gve, "car_obs_only_kernel", car_obs_k),
            mock.patch.object(gve, "fill_obs_history_kernel", fill_hist_k),
        ):
            # observe=False: resets state & runs reset_envs_kernel ONLY; skips ALL legacy obs/lidar kernels!
            env._run_reset_And_observe(mask, None, observe=False)
            self.assertEqual(reset_k_spy.call_count, 1)
            self.assertEqual(env.gpu_grid.probe_ground.call_count, 0)
            self.assertEqual(car_obs_spy.call_count, 0)
            self.assertEqual(env.gpu_grid.march_lidar.call_count, 0)
            self.assertEqual(fill_hist_spy.call_count, 0)

            # Default observe=True (V19/V20/V21 backward compatibility): invokes all 4 legacy obs/lidar steps!
            env._run_reset_And_observe(mask, None)
            self.assertEqual(reset_k_spy.call_count, 2)
            self.assertEqual(env.gpu_grid.probe_ground.call_count, 1)
            self.assertEqual(car_obs_spy.call_count, 1)
            self.assertEqual(env.gpu_grid.march_lidar.call_count, 1)
            self.assertEqual(fill_hist_spy.call_count, 1)

        # 2. Verify V22ToggleEnvAdapter.step() passes observe=False when supported AND falls back on legacy 2-arg mocks
        mock_v = _MockV22VecEnv(B=2, auto_reset=True)
        seen_observe_kwargs: list[bool] = []
        orig_reset_obs = mock_v._run_reset_And_observe

        def _reset_with_observe(mask_i32, force_official, *, observe: bool = True):
            seen_observe_kwargs.append(bool(observe))
            return orig_reset_obs(mask_i32, force_official)

        mock_v._run_reset_And_observe = _reset_with_observe  # type: ignore[method-assign]
        adapter = V22ToggleEnvAdapter(mock_v, auto_reset=True)
        adapter.reset()
        seen_observe_kwargs.clear()
        adapter.step(torch.zeros((2, 6), dtype=torch.uint8))
        self.assertEqual(seen_observe_kwargs, [False])

    def test_12_a2_zero_alloc_inplace_buffers_and_cuda_graph_gating(self) -> None:
        """A2: Persistent state buffers keep exact data_ptr() across steps, zero full_like/ones_like in _step_core, and graph gating/replay works."""
        env = _MockV22VecEnv(B=4, auto_reset=True, max_steps=6)
        adapter = V22ToggleEnvAdapter(env, key_mode="toggle", auto_reset=True, record_8ms=False, use_cuda_graph=True)
        adapter.reset()

        # 1. Verify ALL persistent state buffers are mutated IN-PLACE (exact tensor identity & data_ptr across steps & auto-resets)
        tracked = {
            "held_3": adapter.held_3,
            "held_up": adapter.held_up,
            "prev_act_6": adapter.prev_act_6,
            "airborne_ticks": adapter.airborne_ticks,
            "prev_slip": adapter.prev_slip,
            "prev_route_dist": adapter.prev_route_dist,
            "decision_steps": adapter.decision_steps,
            "episode_wall_hits": adapter.episode_wall_hits,
            "episode_rescues": adapter.episode_rescues,
            "episode_heavy_wall_slams": adapter.episode_heavy_wall_slams,
            "last_wall_drop_kmh": adapter.last_wall_drop_kmh,
            "last_speed_kmh": adapter.last_speed_kmh,
            "last_physics_state": adapter.last_physics_state,
            "last_step_rescued": adapter.last_step_rescued,
            "obs_buf": adapter.obs_buf,
            "final_obs_buf": adapter.final_obs_buf,
            "tail_buf": adapter.tail_buf,
            "_act_in_u8": adapter._act_in_u8,
        }
        ptrs_before = {k: (id(t), t.data_ptr()) for k, t in tracked.items()}

        env.live_device.s["hit"][0, 3] = 0.0  # trigger airborne_ticks increment & reset
        env.force_finish_on_subtick[(1, 0)] = 1  # trigger auto-reset on env 1
        for step_i in range(4):
            act = torch.tensor(
                [[1, 1, 1, 1, 0, 1], [0, 1, 0, 0, 1, 0], [1, 0, 1, 0, 0, 0], [0, 0, 0, 1, 1, 1]],
                dtype=torch.uint8,
            )
            adapter.step(act, copy=False)
            for k, t_orig in tracked.items():
                cur = getattr(adapter, k)
                self.assertIs(cur, t_orig, f"{k} was rebound on step {step_i} (breaks CUDA Graph!)")
                self.assertEqual((id(cur), cur.data_ptr()), ptrs_before[k], f"{k} data_ptr changed on step {step_i}")

        # 2. Verify CUDA Graph gating conditions (CPU / record_8ms / ray_frac_override / use_cuda_graph flag / env var)
        self.assertFalse(adapter._can_use_step_graph(None))  # CPU -> False
        adapter.device = torch.device("cuda", 0)
        self.assertTrue(adapter._can_use_step_graph(None))
        self.assertFalse(adapter._can_use_step_graph(torch.ones((4, 12))))
        adapter._record_8ms = True
        self.assertTrue(adapter._can_use_step_graph(None))
        adapter._record_8ms = False
        adapter.use_cuda_graph = False
        self.assertFalse(adapter._can_use_step_graph(None))
        adapter.use_cuda_graph = True
        adapter.device = torch.device("cpu")

        with mock.patch.dict(os.environ, {"KART_V22_STEP_GRAPH": "0"}):
            adapter_env_off = V22ToggleEnvAdapter(_MockV22VecEnv(B=2), record_8ms=False, use_cuda_graph=True)
            self.assertFalse(adapter_env_off.use_cuda_graph)

        # 3. Verify 1-replay graph capture & replay lifecycle with a pure-CPU mock graph object
        replay_count = {"n": 0}

        class _FakeGraph:
            def replay(self_g) -> None:
                replay_count["n"] += 1
                adapter._step_core(ray_frac_override=None, for_graph=True)

        capture_calls = {"n": 0}

        def _fake_capture() -> _FakeGraph:
            capture_calls["n"] += 1
            adapter._step_graph_attempted = True
            adapter._step_graph = _FakeGraph()
            return adapter._step_graph

        with (
            mock.patch.object(adapter, "_can_use_step_graph", return_value=True),
            mock.patch.object(adapter, "_capture_step_graph", side_effect=_fake_capture),
        ):
            a0 = torch.tensor([[1, 0, 0, 0, 0, 0]] * 4, dtype=torch.uint8)
            a1 = torch.tensor([[0, 1, 1, 0, 0, 0]] * 4, dtype=torch.uint8)
            adapter.step(a0, copy=False)
            adapter.step(a1, copy=False)
            self.assertEqual(capture_calls["n"], 1)
            self.assertEqual(replay_count["n"], 2)
            self.assertEqual(adapter._act_in_u8[0].tolist(), [0, 1, 1, 0, 0, 0])

        # 4. Static AST check: zero full_like / ones_like / zeros_like inside _step_core
        adapter_tree = ast.parse((M4_DIR / "macro_toggle_adapter.py").read_text("utf-8"))
        for node in ast.walk(adapter_tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_step_core":
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                        self.assertNotIn(
                            sub.func.attr,
                            {"full_like", "ones_like", "zeros_like"},
                            f"Forbidden allocation .{sub.func.attr}() in _step_core at line {sub.lineno}",
                        )

    def test_13_a3_fp32_2d_dda_precision_y_cull_seam_and_native_hook(self) -> None:
        """A3: FP32 2D Amanatides-Woo DDA matches exact brute-force MT (<1e-4) across c=0 seam, culls Y-out-of-band tris, and dispatches native hook."""
        from k_obs_rl import GpuRayGrid

        # Build a rich multi-cell 4m geometry spanning negative, c=0 (-4..+4 8m seam!), and positive X/Z:
        #   - Tri 0: Vertical wall at z = +10.0m, x in [-20, 20], y in [0.0, 2.0]  (hit by +Z ray)
        #   - Tri 1: Vertical wall at x = -6.0m, z in [-20, 20], y in [0.0, 2.0]   (hit across c=0 seam!)
        #   - Tri 2: Slanted wall at x + z = 12.0, y in [0.0, 2.0]                 (diagonal hit)
        #   - Tri 3: Floor triangle at y = 0.0 (MUST be culled by tri_min_y/max_y for rays at y=0.55 & y=0.18!)
        #   - Tri 4: Overhead bridge at y = 5.0 (MUST be culled by tri_min_y/max_y!)
        #   - Tri 5: Low curb at z = +5.0m, y in [0.0, 0.30] (hit by 0.18m curb ray, CULLED for 0.55m wall ray!)
        tris = [
            [-20.0, 0.0, 10.0, 20.0, 0.0, 10.0, 20.0, 2.0, 10.0],   # 0: wall z=10
            [-20.0, 0.0, 10.0, 20.0, 2.0, 10.0, -20.0, 2.0, 10.0],  # 1: wall z=10 (upper half)
            [-6.0, 0.0, -20.0, -6.0, 0.0, 20.0, -6.0, 2.0, 20.0],   # 2: wall x=-6
            [-6.0, 0.0, -20.0, -6.0, 2.0, 20.0, -6.0, 2.0, -20.0],  # 3: wall x=-6 (upper half)
            [0.0, 0.0, 12.0, 12.0, 0.0, 0.0, 12.0, 2.0, 0.0],       # 4: diagonal wall x+z=12
            [0.0, 0.0, 12.0, 12.0, 2.0, 0.0, 0.0, 2.0, 12.0],       # 5: diagonal wall x+z=12 (upper)
            [-20.0, 0.0, -20.0, 20.0, 0.0, -20.0, 20.0, 0.0, 20.0], # 6: flat floor y=0 (culled!)
            [-20.0, 5.0, -20.0, 20.0, 5.0, -20.0, 20.0, 5.0, 20.0], # 7: overhead bridge y=5 (culled!)
            [-2.0, 0.0, 5.0, 2.0, 0.0, 5.0, 2.0, 0.30, 5.0],        # 8: low curb y in [0, 0.30] at z=5
            [-2.0, 0.0, 5.0, 2.0, 0.30, 5.0, -2.0, 0.30, 5.0],      # 9: low curb upper half
        ]

        # Populate exact 4m trunc(u*0.25) cell map matching StaticTrackSurface / RayGrid
        CELL_FACTOR = 67108864
        cell_map: dict[tuple[int, int], list[int]] = {}
        for ti, t in enumerate(tris):
            xs = (t[0], t[3], t[6])
            zs = (t[2], t[5], t[8])
            c_min_x = int(np.trunc(np.float32(min(xs)) * np.float32(0.25)))
            c_max_x = int(np.trunc(np.float32(max(xs)) * np.float32(0.25)))
            c_min_y = int(np.trunc(np.float32(-max(zs)) * np.float32(0.25)))
            c_max_y = int(np.trunc(np.float32(-min(zs)) * np.float32(0.25)))
            for cx in range(c_min_x, c_max_x + 1):
                for cy in range(c_min_y, c_max_y + 1):
                    cell_map.setdefault((cx, cy), []).append(ti)
        cells = [(cx * CELL_FACTOR + cy, members) for (cx, cy), members in cell_map.items()]
        grid = GpuRayGrid(tris, cells, device="cpu")

        # Exact FP64 brute-force Möller-Trumbore oracle over all triangles
        def _bf_mt(o: np.ndarray, d: np.ndarray, rng: float) -> float:
            if not np.all(np.isfinite(o)):
                return 1.0
            m = d * rng
            best = 1.0
            for t in tris:
                a = np.array(t[0:3], dtype=np.float64)
                ab = np.array(t[3:6], dtype=np.float64) - a
                ac = np.array(t[6:9], dtype=np.float64) - a
                p = np.cross(m, ac)
                det = float(np.dot(ab, p))
                if abs(det) < 1e-4:
                    continue
                inv = 1.0 / det
                s = o - a
                u = float(np.dot(s, p)) * inv
                if u < 0.0 or u > 1.0:
                    continue
                q_v = np.cross(s, ab)
                v = float(np.dot(m, q_v)) * inv
                if v < 0.0 or u + v > 1.0:
                    continue
                frac = float(np.dot(ac, q_v)) * inv
                if 0.0 <= frac < best:
                    best = frac
            return best

        # Test 12 diverse rays: +Z wall (high & low curb), -X across c=0 seam, diagonal x+z=12,
        # boundary starts at x=4.0 & x=-4.0, miss ray (-Z), and NaN masked-out ray!
        origins = np.array(
            [
                [0.0, 0.55, 0.0],    # 0: wall ray (+Z -> passes over curb at z=5, hits wall at z=10 -> frac=10/50=0.2)
                [0.0, 0.18, 0.0],    # 1: curb ray (+Z -> hits curb at z=5 -> frac=5/25=0.2)
                [2.0, 0.55, 0.0],    # 2: -X across c=0 seam -> hits x=-6 (dist 8m / 40m = 0.2)
                [4.0, 0.55, 0.0],    # 3: exact boundary start x=4.0 going -X -> hits x=-6 (dist 10m / 40m = 0.25)
                [-4.0, 0.55, 0.0],   # 4: exact boundary start x=-4.0 going +X -> hits x+z=12 at x=12 (dist 16m / 40m = 0.4)
                [0.0, 0.55, 0.0],    # 5: 45-deg diagonal (+X, +Z) -> hits x+z=12 at (6,6), dist=6*sqrt(2)
                [0.0, 0.55, 0.0],    # 6: pure miss (-Z) -> 1.0
                [float("nan"), float("nan"), float("nan")],  # 7: masked-out NaN origin -> 1.0
                [-1.0, 0.55, 1.0],   # 8: crossing both x=0 and z=0 seams toward (+X, -Z)
                [5.0, 0.55, -3.0],   # 9: going (-X, +Z) across seam to hit x=-6 or z=10
                [0.0, 1.5, 0.0],     # 10: high wall ray (+Z -> hits upper wall z=10)
                [0.0, 0.55, 0.0],    # 11: +X -> hits diagonal wall at x=12
            ],
            dtype=np.float32,
        ).reshape(1, 12, 3)
        raw_dirs = np.array(
            [
                [0.0, 0.0, 1.0],
                [0.0, 0.0, 1.0],
                [-1.0, 0.0, 0.0],
                [-1.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [1.0, 0.0, 1.0],
                [0.0, 0.0, -1.0],
                [0.0, 0.0, 1.0],
                [1.0, 0.0, -0.5],
                [-0.8, 0.0, 0.6],
                [0.0, 0.0, 1.0],
                [1.0, 0.0, 0.0],
            ],
            dtype=np.float32,
        )
        norms = np.linalg.norm(raw_dirs, axis=1, keepdims=True)
        dirs = (raw_dirs / np.maximum(norms, 1e-8)).reshape(1, 12, 3)
        ranges = np.array([50.0, 25.0, 40.0, 40.0, 40.0, 50.0, 50.0, 50.0, 40.0, 40.0, 50.0, 50.0], dtype=np.float32)

        frac_out, stats = query_v22_rays_fp32_cpu_ref(origins, dirs, ranges, grid, return_stats=True)
        self.assertEqual(tuple(frac_out.shape), (1, 12))
        self.assertGreater(stats["tris_y_culled"], 0, "Pre-MT tri_min_y/max_y culling must cull floor/bridge/curb tris")
        self.assertLess(stats["mt_tests"], stats["tris_seen"])

        for ri in range(12):
            expected = _bf_mt(origins[0, ri].astype(np.float64), dirs[0, ri].astype(np.float64), float(ranges[ri]))
            got = float(frac_out[0, ri].item())
            self.assertLess(abs(got - expected), 1e-4, f"Ray {ri}: got={got:.6f} vs ref={expected:.6f}")

        # Explicit check: ray 0 (y=0.55) flew over low curb (y<=0.30) to z=10 (0.20); ray 1 (y=0.18) hit curb at z=5 (0.20)
        self.assertAlmostEqual(float(frac_out[0, 0].item()), 0.2, places=4)
        self.assertAlmostEqual(float(frac_out[0, 1].item()), 0.2, places=4)
        self.assertAlmostEqual(float(frac_out[0, 6].item()), 1.0, places=6)
        self.assertAlmostEqual(float(frac_out[0, 7].item()), 1.0, places=6)

        # Verify V22ObsAssembler dispatches vec_env._cuda_native_v22_rays_fp32 with exact ABI & unit dirs
        mock_env = _MockV22VecEnv(B=2)
        hook_calls: list[tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...], tuple[int, ...], bool]] = []

        def _fake_native_rays(o_t: torch.Tensor, d_t: torch.Tensor, r_t: torch.Tensor, out_t: torch.Tensor) -> None:
            # Verify unit-length horizontal dirs for finite origins
            fin_o = torch.isfinite(o_t[:, :, 0])
            d_norms = torch.linalg.norm(d_t, dim=-1)
            unit_ok = bool(((d_norms[fin_o] - 1.0).abs() < 1e-5).all().item()) if fin_o.any() else True
            hook_calls.append((tuple(o_t.shape), tuple(d_t.shape), tuple(r_t.shape), tuple(out_t.shape), unit_ok))
            out_t.fill_(0.35)

        mock_env._cuda_native_v22_rays_fp32 = _fake_native_rays  # type: ignore[attr-defined]
        asm = V22ObsAssembler(mock_env)
        obs = asm.compute(
            held_3=torch.zeros((2, 3), dtype=torch.int32),
            prev_act_6=torch.zeros((2, 6), dtype=torch.float32),
            airborne_ticks=torch.zeros((2,), dtype=torch.int32),
            prev_slip=torch.zeros((2,), dtype=torch.float32),
        )
        self.assertEqual(len(hook_calls), 1)
        self.assertEqual(hook_calls[0], ((2, 12, 3), (2, 12, 3), (12,), (2, 12), True))
        self.assertAlmostEqual(float(obs[0, 79].item()), 0.35, places=5)
        self.assertAlmostEqual(float(obs[0, 118].item()), 0.35, places=5)

        # Static AST audit of query_v22_rays_fp32_triton: zero tl.max, zero float64, pre-MT tri_min_y/max_y cull present
        kobs_src = (M4_DIR / "k_obs.py").read_text("utf-8")
        kobs_tree = ast.parse(kobs_src)
        found_triton_ray = False
        for node in ast.walk(kobs_tree):
            if isinstance(node, ast.FunctionDef) and node.name == "query_v22_rays_fp32_triton":
                found_triton_ray = True
                used_names: set[str] = set()
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Attribute):
                        self.assertNotEqual(
                            sub.attr,
                            "float64",
                            f"query_v22_rays_fp32_triton must be pure FP32 (found .float64 at line {sub.lineno})",
                        )
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                        self.assertNotEqual(
                            sub.func.attr,
                            "max",
                            f"query_v22_rays_fp32_triton must have ZERO tl.max block lockstep (line {sub.lineno})",
                        )
                    if isinstance(sub, ast.Name):
                        used_names.add(sub.id)
                self.assertIn("tri_min_y", used_names)
                self.assertIn("tri_max_y", used_names)
        self.assertTrue(found_triton_ray)


if __name__ == "__main__":
    unittest.main()
