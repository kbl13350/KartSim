#!/usr/bin/env python3
"""V21.8 Part 1: Native CUDA (`attach_cuda_native`) RL Path Parity & Micro-Benchmark Suite.

Two modes:
  1. Default (pure-CPU `unittest`, ZERO GPU / ZERO CUDA / ZERO Triton execution — safe under
     `CUDA_VISIBLE_DEVICES=""` on local dev hosts):
       - Verifies `attach_cuda_native(env)` in-place binding contract, idempotency,
         `dual_boost_auto` propagation (`True` & `False`), zero-allocation `env.want_keys`
         staging, `close()` / `refresh_bindings()` cleanup, and graph capture fallback.
       - Verifies multi-instance isolation across simultaneous `envs=8192` (train),
         `envs=8` (eval), and `envs=4` (`sp_env`) instances (distinct `KartCudaContext`,
         distinct buffers, zero cross-instance mutation).
       - Verifies exact pre-reset `final_obs` delivery on `done==2` truncation ticks under
         `auto_reset=True, solver_fast=False, copy=False` (and `copy=True`), while `obs_buf`
         contains the post-reset start observation.
       - Statically verifies ZERO `.item()` / `.cpu()` / `synchronize()` sync points in
         `CudaNativeEngine.step_want_keys` & `_finish_full_obs_tick`, plus pure LF line endings.

  2. Cloud GPU Gate & Micro-Benchmark (`--run-gpu-parity`, run ONLY on cloud CUDA hosts!):
       - Instantiates two identical `GpuVecEnv(envs=64, auto_reset=True, dual_boost_auto=True,
         max_steps=180, official_prob=0.5, obs_v2=True, hist_frames=4, finish_aware=True)`
         instances (Triton reference vs `attach_cuda_native`) on `village_R01` `kart=1636` `tick_ms=8`.
       - Runs 250 consecutive `want_keys` ticks exercising start-boost (`t=11/12 UP=2`),
         drift (`L/R+Shift`), repeat-down (`#313`), `dual_boost_auto`, `exceed` (`col 6 = 3`),
         sustained wall contact, and `done==2` time truncation (`step==180`) + post-reset ticks.
       - Asserts strict **`torch.equal` (0-ULP exact bit identity)** on `obs`, `rew`
         (`tail[:, 0]`), `tail`, and `final_obs` on EVERY tick (including every `done==2` row).
       - On pass, benchmarks Triton vs `cuda_native` wall-clock throughput on:
           (a) `envs=8192 x 128` RL rollout (`auto_reset=True, solver_fast=False`)
           (b) `envs=8 x 2000` eval rollout (`auto_reset=False, solver_fast=False`)
         and emits a clean JSON summary.
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import inspect
import json
import os
import sys
import time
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

# Every test below imports loader.py or gpu_vec_env.py, which pull in triton (no macOS wheel). Without it the
# tests are skipped instead of failing at import; with it installed nothing changes.
_HAS_TRITON = importlib.util.find_spec("triton") is not None
_SKIP_NO_TRITON = (
    "缺少 triton 包（PyPI 上只有 Linux 版，没有 macOS 版）；这里的测试要导入 Triton 内核模块，请在装有 triton 的机器上运行"
)


# ---------------------------------------------------------------------------
# Pure-CPU Mock Builders for `CudaNativeEngine` & `attach_cuda_native`
# ---------------------------------------------------------------------------
class _FakeKartCudaContext:
    """In-memory pure-CPU stand-in for C++ `KartCudaContext` tracking exact per-instance state."""

    _next_id = 0

    def __init__(self, scene_d: dict, route_d: dict, cfg_d: dict, env_d: dict) -> None:
        _FakeKartCudaContext._next_id += 1
        self.instance_id = _FakeKartCudaContext._next_id
        self.scene_d = scene_d
        self.route_d = route_d
        self.cfg_d = dict(cfg_d)
        self.env_d = dict(env_d)
        self.bind_all_calls = 0
        self.step_wk_calls: list[tuple[int, bool, int]] = []
        self.v22_ray_calls: list[tuple[tuple[int, ...], int]] = []

    def query_v22_rays_fp32(
        self,
        origins: torch.Tensor,
        dirs: torch.Tensor,
        ranges: torch.Tensor,
        out_frac: torch.Tensor,
        block_threads: int = 128,
        env_mask: torch.Tensor | None = None,
    ) -> None:
        self.v22_ray_calls.append((tuple(origins.shape), int(block_threads)))
        # Fill 1.0 for NaN origins, 0.5 for valid origins to test in-place write contract
        previous = out_frac.clone() if env_mask is not None else None
        nan_mask = ~torch.isfinite(origins).all(dim=-1)
        out_frac.fill_(0.5)
        out_frac.masked_fill_(nan_mask, 1.0)
        if env_mask is not None:
            # The native binding leaves masked-out environments untouched.
            # Preserve the existing call-count tuple while mirroring that ABI.
            inactive = ~env_mask.to(dtype=torch.bool)
            if inactive.ndim == 1 and out_frac.ndim > 1:
                inactive = inactive[:, None]
            out_frac.masked_scatter_(inactive.expand_as(out_frac), previous.masked_select(inactive.expand_as(out_frac)))

    def bind_all(self, scene_d: dict, route_d: dict, cfg_d: dict, env_d: dict) -> None:
        self.bind_all_calls += 1
        self.scene_d = scene_d
        self.route_d = route_d
        self.cfg_d = dict(cfg_d)
        self.env_d = dict(env_d)

    def step_want_keys(self, wk: torch.Tensor, act_t: torch.Tensor | None, fast: bool, block_threads: int) -> None:
        self.step_wk_calls.append((int(wk.shape[0]), bool(fast), int(block_threads)))
        env_d = self.env_d
        steps = env_d["steps"]
        race_ms = env_d["race_ms"]
        route_dist = env_d["route_dist"]
        if act_t is None:
            steps.add_(1)
            race_ms.add_(8.0)
            route_dist.add_(wk[:, 0].to(torch.float32) * 1.25 + 0.5)
        else:
            m = act_t != 0
            steps[m] += 1
            race_ms[m] += 8.0
            route_dist[m] += wk[m, 0].to(torch.float32) * 1.25 + 0.5


def _make_full_mock_vec_env(
    B: int,
    *,
    auto_reset: bool = True,
    dual_auto: bool = True,
    dual_auto_arm: bool = True,
    max_steps: int = 2,
    obs_dim: int = 16,
) -> Any:
    """Build a pure-CPU mock `GpuVecEnv` containing every tensor referenced by `CudaNativeEngine._build_dicts`."""
    z_f32 = lambda *shape: torch.zeros(shape, dtype=torch.float32)
    z_f64 = lambda *shape: torch.zeros(shape, dtype=torch.float64)
    z_i32 = lambda *shape: torch.zeros(shape, dtype=torch.int32)
    z_i64 = lambda *shape: torch.zeros(shape, dtype=torch.int64)

    s = {
        "pos": z_f32(B, 3),
        "vel": z_f32(B, 3),
        "ang": z_f32(B, 3),
        "right": z_f32(B, 3),
        "forward": z_f32(B, 3),
        "up": z_f32(B, 3),
        "hit": z_f32(B, 4),
        "normals": z_f32(B, 4, 3),
        "comp": z_f32(B, 4),
        "delta": z_f32(B, 4),
        "avg_n": z_f32(B, 3),
        "sv": z_f32(B, 3),
        "aux": z_f32(B, 3),
        "grounded": z_f32(B),
        "obstacle": z_f32(B),
        "surface": z_f32(B),
        "road_factor": z_f32(B),
        "rail": z_f32(B),
        "rail_id": z_i32(B),
        "rc_id": z_i32(B),
        "gravity": z_f32(B, 3),
        "special_n": z_f32(B, 3),
        "staged_f": z_f32(B, 3),
        "staged_t": z_f32(B, 3),
        "force": z_f32(B, 3),
        "torque": z_f32(B, 3),
        "extra": z_f32(B, 3),
    }
    shape_c = {
        "half_w": torch.tensor([0.8], dtype=torch.float32),
        "half_l": torch.tensor([1.6], dtype=torch.float32),
        "raw_h": torch.tensor([0.7], dtype=torch.float32),
        "sx": torch.tensor([1.0], dtype=torch.float32),
        "sy": torch.tensor([1.0], dtype=torch.float32),
    }
    live_scene = types.SimpleNamespace(
        t_a=z_f32(4, 3),
        t_b=z_f32(4, 3),
        t_c=z_f32(4, 3),
        t_ab=z_f32(4, 3),
        t_ac=z_f32(4, 3),
        t_ny=z_f32(4),
        t_miny=z_f32(4),
        t_maxy=z_f32(4),
        t_normal=z_f32(4, 3),
        t_surface=z_i32(4),
        t_factor=z_f32(4),
        t_rail=z_i32(4),
        t_aux=z_f32(4, 3),
        t_rc_id=z_i32(4),
        t_rc_kind=z_i32(4),
        t_rc_params=z_f32(4, 4),
        grid_off=z_i32(8),
        grid_items=z_i32(8),
        gx0=0,
        gy0=0,
        gw=2,
        gh=2,
        count=4,
    )
    live_device = types.SimpleNamespace(
        s=s,
        live_scene=live_scene,
        KMAX=16,
        has_special=False,
        has_consumers=False,
        dt=0.008,
        shape_c=shape_c,
        wheel_pos=torch.tensor([0.45], dtype=torch.float32),
        obb_voff=torch.tensor([0.35], dtype=torch.float32),
        obb_hx=torch.tensor([0.8], dtype=torch.float32),
        obb_hy=torch.tensor([0.35], dtype=torch.float32),
        obb_hz=torch.tensor([1.6], dtype=torch.float32),
        n_pack=z_f32(90, B),
        f_pack=z_f32(34, B),
        now_i=z_i64(B),
        moto_i=z_i64(B),
        fwd_in=z_f32(B),
        rev_in=z_f32(B),
        raw_steer=z_f32(B),
        inverted=z_f32(B),
        visual_mode=z_i32(B),
        mode0=z_i32(B),
        item_mode_t=z_i32(B),
        substep_consts=z_f32(32),
    )

    gpu_grid = types.SimpleNamespace(
        v0=z_f32(4, 3),
        e1=z_f32(4, 3),
        e2=z_f32(4, 3),
        nrm=z_f32(4, 3),
        tflags=z_i32(4),
        tsurf=z_i32(4),
        trc=z_i32(4),
        trail=z_i32(4),
        cell_off=z_i32(8),
        cell_cnt=z_i32(8),
        cell_tris=z_i32(8),
        x_min=-100.0,
        z_min=-100.0,
        inv_cell=0.1,
        nx=2,
        nz=2,
        num_cells=4,
        probe_ground=mock.MagicMock(),
        march_lidar=mock.MagicMock(),
    )

    gpu_meta = types.SimpleNamespace(
        n_sections=4,
        first=0,
        lap_target=2,
        n_shortcuts=1,
        gate_in_c=z_f32(4, 3),
        gate_in_n=z_f32(4, 3),
        gate_out_c=z_f32(4, 3),
        gate_out_n=z_f32(4, 3),
        out_start=z_i32(5),
        out_to=z_i32(4),
        out_final=z_i32(4),
        out_norm=z_f32(4, 3),
        out_tri=z_f32(4, 9),
        in_start=z_i32(5),
        in_from=z_i32(4),
        in_norm=z_f32(4, 3),
        in_tri=z_f32(4, 9),
        frame_start=z_i32(5),
        frame_pos=z_f32(8, 3),
        frame_fwd=z_f32(8, 3),
        frame_up=z_f32(8, 3),
        frame_prefix=z_f32(8),
        chord=z_f32(4, 3),
        branch_start=z_i32(5),
        branch_exits=z_i32(4),
        shortcut_preferred=z_i32(4),
        has_branch=False,
        sec_p0=z_f32(4, 3),
        sec_p1=z_f32(4, 3),
        sec_len=z_f32(4),
        sec_dir=z_f32(4, 3),
        sec_right=z_f32(4, 3),
        sec_w=z_f32(4),
        sec_h=z_f32(4),
        sec_aabb_min=z_f32(4, 3),
        sec_aabb_max=z_f32(4, 3),
        sec_is_sc=z_i32(4),
        sec_sc_id=z_i32(4),
        next_sec=z_i32(4),
        prev_sec=z_i32(4),
        sec_cand_off=z_i32(5),
        sec_cand_cnt=z_i32(4),
        sec_cand_ids=z_i32(8),
        sec_cum=z_f32(4),
        has_section_distance=False,
        section_distance=z_f32(4),
        lap_distance=3454.97,
        progress_metres=z_f32(4),
        jump_hint=z_i32(4),
        has_finish=False,
        finish_first=z_f32(3),
        finish_regular=z_f32(3),
        finish_final=z_f32(3),
        sc_first_sec=z_i32(1),
        sc_last_sec=z_i32(1),
        sc_alt_sec=z_i32(1),
        sc_entry_len=z_f32(1),
        sc_exit_len=z_f32(1),
        sc_bonus=z_f32(1),
        sc_pen=z_f32(1),
        sc_min_lap=z_i32(1),
        sc_max_lap=z_i32(1),
    )

    gpu_ksv = types.SimpleNamespace(
        enabled=False,
        times=z_f32(1),
        progress=z_f32(1),
        n_samples=0,
        line_p=z_f32(1),
        line_x=z_f32(1),
        line_z=z_f32(1),
        n_line=0,
        gap_lo=z_f32(1),
        gap_hi=z_f32(1),
        n_gaps=0,
        time_ms=0.0,
        finish_progress=0.0,
        finish_speed=0.0,
    )

    options = types.SimpleNamespace(
        shortcut_reward=0.0,
        shortcut_penalty=0.0,
        ksv_time_reward=0.0,
        ksv_route_reward=0.0,
        wall_penalty=0.0,
        local_wall_penalty=0.0,
        local_section_start=-1,
        local_section_end=-1,
        wall_speed_penalty=0.0,
        gauge_reward=0.0,
        mini_boost_reward=0.0,
        low_speed_exceed_reward=0.0,
        time_penalty=0.0,
        finish_aware=True,
        reverse_start=False,
    )

    env = types.SimpleNamespace(
        envs=B,
        env_block=64,
        device=torch.device("cpu"),
        live_device=live_device,
        gpu_grid=gpu_grid,
        gpu_meta=gpu_meta,
        gpu_ksv=gpu_ksv,
        options=options,
        substeps_per_tick=1,
        repeat=1,
        tick_ms=8,
        pos_lo=z_f32(B, 3),
        vel_lo=z_f32(B, 3),
        slot_cap=2,
        env_laps=2,
        lap_length=3454.97,
        anim_max_state=16,
        hist_frames=1,
        frame_obs_dim=obs_dim,
        _hist_block_d=32,
        max_steps=max_steps,
        official_max_steps=max_steps,
        stall_decisions=500,
        creep_decisions=500,
        gnd_grace_decisions=50,
        drift_max_gauge=4000.0,
        drift_boost_tick=400.0,
        normal_booster_time=3000.0,
        team_booster_time=4000.0,
        start_booster_time=1200.0,
        inst_gauge_len=1000.0,
        inst_min_usable=300.0,
        inst_cooldown_u32=500,
        inst_min_vel_loss=20.0,
        charge_wall=500.0,
        charge_wall_added=100.0,
        charger_use_count_u32=1,
        charger_use_time=3000.0,
        charger_dur=3000.0,
        dual_trans_low=100.0,
        dual_tick_min=80.0,
        dual_tick_max=320.0,
        wall_coll_cooldown_u32=400,
        wall_max_loss=100.0,
        wall_min_loss=10.0,
        auto_charge_low_vis=0.0,
        transform_time_vis=0.0,
        item_mode=False,
        team_booster=False,
        team_direct=False,
        grip_mode=False,
        dual_enabled=True,
        dual_auto=bool(dual_auto),
        dual_auto_arm=bool(dual_auto_arm),
        transform_auto=True,
        js_parity=True,
        obs_v2=True,
        auto_reset=bool(auto_reset),
        _has_v2_shaping=False,
        _nitro_idle=0.0,
        _arc_waste=0.0,
        _drift_overflow=0.0,
        _use_step_graph=False,
        fresh_vec=z_f32(71),
        fresh_num=z_f32(90),
        fresh_flg=z_f32(34),
        anim_has_clip=z_i32(16),
        anim_dur=z_f32(16),
        anim_next=z_i32(16),
        held_keys=z_i32(B, 7),
        ordered_held=z_i32(B, 7),
        ordered_rescues=z_i32(B),
        ordered_valid=z_i32(B),
        ordered_acc_meta=z_i32(B, 4),
        ordered_tacho_ms=z_f32(B),
        want_keys=z_i32(B, 7),
        decoded=z_i32(B, 8),
        acc_i32=z_i32(B, 4),
        drift_time=z_f64(B),
        drift_dir=z_i32(B),
        speed_slots=z_i32(B, 2),
        slot_dis=z_i32(B, 2),
        nitro=z_i32(B),
        team_q=z_i32(B, 4),
        team_q_len=z_i32(B),
        team_win_end=z_f64(B),
        anim_state=z_i32(B),
        anim_entered=z_f64(B),
        anim_override=z_f64(B),
        anim_last_ps=z_f32(B),
        saved_accel=z_f32(B),
        saved_drag=z_f32(B),
        last_pos=z_f32(B, 3),
        route_sec=z_i32(B),
        route_lap=z_i32(B),
        route_local=z_f32(B),
        route_comp=z_f32(B),
        route_dist=z_f32(B),
        rl_sec=z_i32(B),
        rl_base=z_f64(B),
        sec_before=z_i32(B),
        potential=z_f64(B),
        start_pot=z_f64(B),
        best_pot=z_f64(B),
        best_step=z_i32(B),
        progress=z_f64(B),
        steps=z_i32(B),
        wall_flag=z_i32(B),
        prev_act=z_f32(B, 5),
        prev_spd=z_f64(B),
        official=z_i32(B),
        now_ms=z_f64(B),
        start_at=z_f64(B),
        race_ms=z_f32(B),
        charger_exp=z_f64(B),
        gauge_prev=z_f64(B),
        boosters_prev=z_i32(B),
        mini_prev=z_i32(B),
        ex_active=z_i32(B),
        ex_win=z_i32(B),
        ex_cd=z_i32(B),
        ex_start=z_f64(B),
        ex_peak=z_f64(B),
        low_spd_at=z_f64(B),
        shortcut_bonus=z_f64(B),
        shortcut_awarded=z_i64(B, 1),
        shortcut_base_lap=z_i32(B),
        shortcut_choices=z_i32(1),
        shortcut_entries=z_i32(1),
        last_route_dist=z_f64(B),
        last_race_ms=z_f64(B),
        ksv_anc_ms=z_f64(B),
        ksv_anc_race=z_f64(B),
        rescues=z_i32(B),
        best_dist=z_f64(B),
        rescue_grace=z_i32(B),
        guard_lap=z_i32(B),
        creep_step=z_i32(B),
        creep_prog=z_f64(B),
        missing_gnd=z_i32(B),
        act_active=z_i32(B),
        ended=z_i32(B),
        dec_wall=z_i32(B),
        dec_rescued=z_i32(B),
        dec_nitro_grants=z_i32(B),
        macro_rdown_step=torch.full((B,), -100, dtype=torch.int32),
        macro_rdown_dir=z_i32(B),
        _k_active=torch.ones(B, dtype=torch.int32),
        _k_running=torch.ones(B, dtype=torch.int32),
        _k_pre_ps=z_f32(B),
        _k_acc_i32=z_i32(B, 6),
        _k_acc_f32=z_f32(B, 8),
        below_buf=z_f32(B),
        ground_buf=z_f32(B),
        obs_buf=z_f32(B, obs_dim),
        final_obs_buf=z_f32(B, obs_dim),
        tail_buf=z_f32(B, 6),
        rew_f64=z_f64(B),
        done_mask_i32=z_i32(B),
        close_calls=0,
        reset_calls=[],
    )

    def _reset(force_official=None):
        env.steps.zero_()
        env.race_ms.zero_()
        env.route_dist.zero_()
        env.obs_buf.fill_(11.0)
        return env.obs_buf.clone()

    def _run_reset_And_observe(mask_i32, force_official):
        if mask_i32 is None:
            env.reset_calls.append(list(range(B)))
            env.steps.zero_()
            env.race_ms.zero_()
            env.route_dist.zero_()
            env.obs_buf.fill_(11.0)
        else:
            idxs = [i for i in range(B) if int(mask_i32[i].item()) != 0]
            env.reset_calls.append(idxs)
            for i in idxs:
                env.steps[i] = 0
                env.race_ms[i] = 0.0
                env.route_dist[i] = 0.0
                env.obs_buf[i].fill_(11.0)

    def _close():
        env.close_calls += 1

    env.reset = _reset
    env._run_reset_And_observe = _run_reset_And_observe
    env.close = _close
    env.capture_into_bank = mock.MagicMock()
    env.restore_from_bank = mock.MagicMock()
    return env


def _make_fake_ext_module():
    return types.SimpleNamespace(KartCudaContext=_FakeKartCudaContext)


# ---------------------------------------------------------------------------
# 1. Pure-CPU Unit Tests (`CUDA_VISIBLE_DEVICES=""`)
# ---------------------------------------------------------------------------
@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class TestCudaNativeRlParityCPU(unittest.TestCase):
    def test_1_attach_cuda_native_in_place_contract_and_idempotency(self) -> None:
        """`attach_cuda_native(env)` binds in-place, syncs `dual_boost_auto`, is idempotent, and cleans up on `close()`."""
        import loader as cn_loader

        fake_ext = _make_fake_ext_module()
        with mock.patch.object(cn_loader, "load_cuda_native_ext", return_value=fake_ext):
            for dual_flag in (True, False):
                env = _make_full_mock_vec_env(B=8, auto_reset=True, dual_auto=dual_flag, dual_auto_arm=dual_flag)
                orig_obs_id = id(env.obs_buf)
                orig_fobs_id = id(env.final_obs_buf)
                orig_tail_id = id(env.tail_buf)
                orig_wk_id = id(env.want_keys)
                orig_reset = env.reset
                orig_cap = env.capture_into_bank
                orig_res = env.restore_from_bank

                eng1 = cn_loader.attach_cuda_native(env)
                eng2 = cn_loader.attach_cuda_native(env)
                eng3 = cn_loader.attach_cuda_native(eng1)

                self.assertIs(eng1, eng2)
                self.assertIs(eng1, eng3)
                self.assertTrue(env.is_cuda_native)
                self.assertEqual(env.dual_boost_auto, dual_flag)
                self.assertEqual(eng1.dual_boost_auto, dual_flag)
                self.assertEqual(eng1.ctx.cfg_d["dual_auto"], dual_flag)
                self.assertEqual(eng1.ctx.cfg_d["dual_auto_arm"], dual_flag)
                self.assertEqual(id(env.obs_buf), orig_obs_id)
                self.assertEqual(id(env.final_obs_buf), orig_fobs_id)
                self.assertEqual(id(env.tail_buf), orig_tail_id)
                self.assertEqual(id(env.want_keys), orig_wk_id)
                self.assertIs(env.reset, orig_reset)
                self.assertIs(env.capture_into_bank, orig_cap)
                self.assertIs(env.restore_from_bank, orig_res)

                # Verify `refresh_bindings()` clears cached graph state and re-binds ctx
                eng1._wk_step_graph_full = object()
                eng1._wk_step_graph_attempted = True
                eng1.refresh_bindings()
                self.assertIsNone(eng1._wk_step_graph_full)
                self.assertFalse(eng1._wk_step_graph_attempted)
                self.assertEqual(eng1.ctx.bind_all_calls, 1)

                # Verify `env.close()` cleans up engine graphs & pinned refs and calls original close without recursion
                eng1._wk_step_graph_full = object()
                eng1._wk_step_graph_attempted = True
                env.close()
                self.assertIsNone(eng1._wk_step_graph_full)
                self.assertFalse(eng1._wk_step_graph_attempted)
                self.assertEqual(len(eng1._pinned_refs), 0)
                self.assertEqual(env.close_calls, 1)

    def test_2_multi_instance_isolation_8192_8_4(self) -> None:
        """Simultaneous train (8192), eval (8), and sp_env (4) envs stay 100% isolated in `KartCudaContext` & VRAM."""
        import loader as cn_loader

        fake_ext = _make_fake_ext_module()
        with mock.patch.object(cn_loader, "load_cuda_native_ext", return_value=fake_ext):
            env_train = _make_full_mock_vec_env(B=8192, auto_reset=True, dual_auto=True)
            env_eval = _make_full_mock_vec_env(B=8, auto_reset=False, dual_auto=True)
            env_sp = _make_full_mock_vec_env(B=4, auto_reset=False, dual_auto=False)

            eng_train = cn_loader.attach_cuda_native(env_train)
            eng_eval = cn_loader.attach_cuda_native(env_eval)
            eng_sp = cn_loader.attach_cuda_native(env_sp)

            # Distinct C++ context instances & independent config flags
            ids = {eng_train.ctx.instance_id, eng_eval.ctx.instance_id, eng_sp.ctx.instance_id}
            self.assertEqual(len(ids), 3)
            self.assertEqual((eng_train.envs, eng_eval.envs, eng_sp.envs), (8192, 8, 4))
            self.assertTrue(env_train.dual_boost_auto)
            self.assertTrue(env_eval.dual_boost_auto)
            self.assertFalse(env_sp.dual_boost_auto)
            self.assertIsNot(env_train.want_keys, env_eval.want_keys)
            self.assertIsNot(env_eval.want_keys, env_sp.want_keys)

            # Step only `env_eval` (solver_fast=True) and verify `env_train` & `env_sp` are untouched
            wk_eval = torch.zeros((8, 7), dtype=torch.int32)
            wk_eval[:, 0] = 1
            wk_eval[:, 5] = 2
            orig_eval_wk_ptr = env_eval.want_keys.data_ptr()
            env_eval.step_want_keys(wk_eval, copy=False, solver_fast=True)

            self.assertEqual(env_eval.want_keys.data_ptr(), orig_eval_wk_ptr)
            self.assertTrue(torch.equal(env_eval.want_keys, wk_eval))
            self.assertEqual(len(eng_eval.ctx.step_wk_calls), 1)
            self.assertEqual(len(eng_train.ctx.step_wk_calls), 0)
            self.assertEqual(len(eng_sp.ctx.step_wk_calls), 0)
            self.assertTrue(torch.all(env_eval.steps == 1))
            self.assertTrue(torch.all(env_train.steps == 0))
            self.assertTrue(torch.all(env_sp.steps == 0))

            # Now step `env_sp` with numpy input and verify zero leakage back to `env_eval`
            wk_sp = np.zeros((4, 7), dtype=np.int32)
            wk_sp[:, 0] = 1
            wk_sp[:, 6] = 3
            env_sp.step_want_keys(wk_sp, copy=False, solver_fast=True)
            self.assertEqual(len(eng_sp.ctx.step_wk_calls), 1)
            self.assertEqual(len(eng_eval.ctx.step_wk_calls), 1)
            self.assertTrue(torch.all(env_sp.steps == 1))
            self.assertTrue(torch.all(env_eval.steps == 1))
            self.assertTrue(torch.all(env_train.steps == 0))

    def test_3_step_want_keys_done2_truncation_final_obs_and_copy_semantics(self) -> None:
        """On `done==2` truncation (`auto_reset=True, solver_fast=False`), `final_obs` holds exact PRE-RESET obs while `obs_buf` holds POST-RESET obs."""
        import loader as cn_loader

        fake_ext = _make_fake_ext_module()
        B = 4
        obs_dim = 16
        env = _make_full_mock_vec_env(B=B, auto_reset=True, dual_auto=True, max_steps=2, obs_dim=obs_dim)
        # Pre-seed env 0 & 2 at step=1 so tick 0 hits `steps == 2 == max_steps` (`done == 2` truncation!),
        # while env 1 & 3 start at step=0 (`steps == 1`, still running).
        env.steps[:] = torch.tensor([1, 0, 1, 0], dtype=torch.int32)

        def _fake_finish_kernel_factory(_grid):
            def _call(*args, **kwargs):
                obs_ptr = kwargs["obs_ptr"]
                tail_ptr = kwargs["tail_ptr"]
                tail_ptr.zero_()
                for e in range(B):
                    st = int(env.steps[e].item())
                    # Deterministic recognizable pre-reset observation encoding (env_id, step, route_dist)
                    obs_ptr[e].fill_(float(100 * (e + 1) + st))
                    is_trunc = st >= env.max_steps
                    tail_ptr[e, 0] = float(e + 0.5)  # reward
                    tail_ptr[e, 1] = 2.0 if is_trunc else 0.0  # done == 2 (time truncation)
                    tail_ptr[e, 2] = 5.0 if is_trunc else 0.0  # outcome == 5 (truncated)
                    tail_ptr[e, 3] = float(env.route_dist[e].item())
                    tail_ptr[e, 4] = float(st)
                    tail_ptr[e, 5] = float(env.race_ms[e].item())
            return _call

        fake_finish = mock.MagicMock()
        fake_finish.__getitem__.side_effect = _fake_finish_kernel_factory

        with (
            mock.patch.object(cn_loader, "load_cuda_native_ext", return_value=fake_ext),
            mock.patch.object(cn_loader, "finish_and_car_obs_kernel", fake_finish),
        ):
            cn_loader.attach_cuda_native(env)
            wk = torch.zeros((B, 7), dtype=torch.int32)
            wk[:, 0] = 1
            orig_wk_ptr = env.want_keys.data_ptr()

            next_obs, final_obs, tail = env.step_want_keys(wk, copy=False, solver_fast=False)

            # Zero-copy view semantics when `copy=False` + zero-alloc staging into `env.want_keys`
            self.assertEqual(env.want_keys.data_ptr(), orig_wk_ptr)
            self.assertIs(next_obs, env.obs_buf)
            self.assertIs(final_obs, env.final_obs_buf)
            self.assertIs(tail, env.tail_buf)

            # Truncated rows (0, 2): tail[:, 1] == 2.0, final_obs holds PRE-RESET sentinel (102.0 / 302.0),
            # while next_obs holds POST-RESET start obs (11.0)!
            self.assertEqual(tail[:, 1].tolist(), [2.0, 0.0, 2.0, 0.0])
            self.assertEqual(tail[:, 2].tolist(), [5.0, 0.0, 5.0, 0.0])
            self.assertEqual(env.reset_calls[-1], [0, 2])
            self.assertTrue(torch.equal(final_obs[0], torch.full((obs_dim,), 102.0)))
            self.assertTrue(torch.equal(final_obs[2], torch.full((obs_dim,), 302.0)))
            self.assertTrue(torch.equal(next_obs[0], torch.full((obs_dim,), 11.0)))
            self.assertTrue(torch.equal(next_obs[2], torch.full((obs_dim,), 11.0)))
            # Non-truncated rows (1, 3): unchanged by auto-reset (both equal 201.0 / 401.0)
            self.assertTrue(torch.equal(final_obs[1], torch.full((obs_dim,), 201.0)))
            self.assertTrue(torch.equal(next_obs[1], torch.full((obs_dim,), 201.0)))
            self.assertTrue(torch.equal(final_obs[3], torch.full((obs_dim,), 401.0)))
            self.assertTrue(torch.equal(next_obs[3], torch.full((obs_dim,), 401.0)))

            # Verify `copy=True` returns distinct clones with bit-identical values
            next_c, final_c, tail_c = env.step_want_keys(wk, copy=True, solver_fast=False)
            self.assertIsNot(next_c, env.obs_buf)
            self.assertIsNot(final_c, env.final_obs_buf)
            self.assertIsNot(tail_c, env.tail_buf)
            self.assertTrue(torch.equal(next_c, env.obs_buf))
            self.assertTrue(torch.equal(final_c, env.final_obs_buf))
            self.assertTrue(torch.equal(tail_c, env.tail_buf))

    def test_4_graph_replay_fallback_zero_sync_and_pure_lf(self) -> None:
        """Verify graph replay/bypass routing, zero `.item()`/`.cpu()`/`synchronize()` in hot step, and pure LF."""
        import loader as cn_loader

        fake_ext = _make_fake_ext_module()
        env = _make_full_mock_vec_env(B=4, auto_reset=True, dual_auto=True)
        with mock.patch.object(cn_loader, "load_cuda_native_ext", return_value=fake_ext):
            eng = cn_loader.attach_cuda_native(env)
            fake_graph = mock.MagicMock()
            eng._wk_step_graph_attempted = True
            eng._wk_step_graph_full = fake_graph

            wk = torch.ones((4, 7), dtype=torch.int32)
            # Unmasked `solver_fast=False` -> uses captured CUDA Graph replay!
            env.step_want_keys(wk, copy=False, solver_fast=False)
            self.assertEqual(fake_graph.replay.call_count, 1)
            self.assertEqual(len(eng.ctx.step_wk_calls), 0)

            # `solver_fast=True` bypasses full-obs graph and calls `ctx.step_want_keys` directly
            env.step_want_keys(wk, copy=False, solver_fast=True)
            self.assertEqual(fake_graph.replay.call_count, 1)
            self.assertEqual(len(eng.ctx.step_wk_calls), 1)

        # Static AST verification: ZERO `.item()` / `.cpu()` / `.synchronize()` in hot step methods
        loader_path = CUDA_NATIVE_DIR / "loader.py"
        loader_bytes = loader_path.read_bytes()
        self.assertNotIn(b"\r\n", loader_bytes, "loader.py must use pure LF line endings")
        self_bytes = Path(__file__).read_bytes()
        self.assertNotIn(b"\r\n", self_bytes, "test_cuda_native_rl_parity.py must use pure LF line endings")

        tree = ast.parse(loader_bytes.decode("utf-8"))
        hot_methods = {"step_want_keys", "_run_full_wk_tick_eager", "_finish_full_obs_tick", "query_v22_rays_fp32"}
        forbidden_attrs = {"item", "cpu", "synchronize"}
        found_methods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in hot_methods:
                found_methods.add(node.name)
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                        self.assertNotIn(
                            sub.func.attr,
                            forbidden_attrs,
                            f"Forbidden D2H sync call .{sub.func.attr}() found in {node.name} at line {sub.lineno}",
                        )
        self.assertEqual(found_methods, hot_methods)

    def test_5_real_gpu_env_kwarg_signatures(self) -> None:
        """Static + pure-CPU instantiation check: all kwargs in `_make_real_gpu_env` match real `RlOptions`, `GpuVecEnv.__init__`, and `ensure_gpu_assets`."""
        from gpu_assets import ensure_gpu_assets
        from gpu_vec_env import GpuVecEnv
        from rl_ref import RlOptions

        rl_opt_params = set(inspect.signature(RlOptions).parameters.keys())
        vec_init_params = set(inspect.signature(GpuVecEnv.__init__).parameters.keys()) - {"self"}
        assets_params = set(inspect.signature(ensure_gpu_assets).parameters.keys())

        for auto_reset in (True, False):
            opts_kw = _build_rl_options_kwargs(
                tick_ms=8,
                kart=1636,
                max_steps=180 if auto_reset else 37500,
                official_prob=0.5 if auto_reset else 1.0,
                seed=1234,
            )
            bad_opt = set(opts_kw.keys()) - rl_opt_params
            self.assertEqual(bad_opt, set(), f"Invalid RlOptions kwargs: {bad_opt}")
            # Real pure-CPU RlOptions instantiation verifies types/defaults too
            opts = RlOptions(**opts_kw)
            self.assertEqual(opts.tick_ms, 8)
            self.assertEqual(opts.kart, 1636)
            self.assertTrue(opts.obs_v2)
            self.assertEqual(opts.hist_frames, 4)

            vec_kw = _build_vec_env_kwargs(
                envs=64 if auto_reset else 8,
                device="cuda",
                auto_reset=auto_reset,
                dual_boost_auto=True,
            )
            bad_vec = set(vec_kw.keys()) - vec_init_params
            self.assertEqual(bad_vec, set(), f"Invalid GpuVecEnv.__init__ kwargs: {bad_vec}")

        asset_kw = _build_ensure_assets_kwargs(track="village_R01", tick_ms=8, kart=1636)
        bad_asset = set(asset_kw.keys()) - assets_params
        self.assertEqual(bad_asset, set(), f"Invalid ensure_gpu_assets kwargs: {bad_asset}")

        wk = _build_stress_want_keys_script(250, 64)
        self.assertEqual(wk.shape, (250, 64, 7))
        self.assertEqual(wk.dtype, np.int32)
        self.assertTrue(np.any(wk[:, :, 0] == 2))  # start-boost retap
        self.assertTrue(np.any(wk[:, :, 2] == 2))  # #313 left rdown
        self.assertTrue(np.any(wk[:, :, 3] == 2))  # #313 right rdown
        self.assertTrue(np.any(wk[:, :, 4] == 1))  # drift
        self.assertTrue(np.any(wk[:, :, 5] == 3))  # nitro pulse
        self.assertTrue(np.any(wk[:, :, 6] == 3))  # exceed pulse

    def test_6_floor_grid_and_tri_f4_packing_parity(self) -> None:
        """B1/B3: `build_floor_grid` & `pack_scene_tri_f4` match exact 0-ULP semantics & bind into `scene_d`."""
        import loader as cn_loader

        wall_thr = np.float32(0.6499999761581421)
        below_thr = np.nextafter(wall_thr, np.float32(0.0))
        # 6 triangles + 1 sentinel: mix of floor (>= thr), exact boundary, 1-ULP below boundary, and walls
        t_a = torch.tensor([
            [0.0, 0.0, 0.0],
            [1.0, 2.0, 3.0],
            [4.0, 5.0, 6.0],
            [-2.0, 1.5, -3.0],
            [7.0, -1.0, 2.0],
            [3.0, 4.0, 5.0],
            [0.0, 0.0, 0.0],
        ], dtype=torch.float32)
        t_ab = torch.arange(21, dtype=torch.float32).reshape(7, 3) * 0.25
        t_ac = torch.arange(21, dtype=torch.float32).reshape(7, 3) * -0.5
        t_ny = torch.tensor([1.0, float(below_thr), float(wall_thr), 0.1, 0.95, 0.64, 0.0], dtype=torch.float32)
        t_miny = torch.tensor([-1.0, 0.0, 2.0, -5.0, -2.0, 3.0, 1e30], dtype=torch.float32)
        t_maxy = torch.tensor([1.0, 4.0, 7.0, 2.0, 0.5, 6.0, -1e30], dtype=torch.float32)

        # 2x2 grid (4 cells): cell0=[0,1,2,3], cell1=[] (empty), cell2=[4,5,1], cell3=[2,0,4,5,3]
        grid_off = torch.tensor([0, 4, 4, 7, 12], dtype=torch.int32)
        grid_items = torch.tensor([0, 1, 2, 3, 4, 5, 1, 2, 0, 4, 5, 3], dtype=torch.int32)

        # Case 1: fast CSR path (cell_max >= max cell count)
        f_off, f_items = cn_loader.build_floor_grid(grid_off, grid_items, t_ny, gw=2, gh=2, cell_max=16)
        self.assertEqual(f_off.dtype, torch.int32)
        self.assertEqual(f_items.dtype, torch.int32)
        # Keep only tris where !(ny < wall_thr): indices {0, 2, 4} (1 is 1-ULP below -> wall; 2 is exact -> floor!)
        expected_cells = [[0, 2], [], [4], [2, 0, 4]]
        for ci, exp in enumerate(expected_cells):
            got = f_items[int(f_off[ci]):int(f_off[ci + 1])].tolist()
            self.assertEqual(got, exp, f"Fast CSR mismatch in cell {ci}")

        # Case 2: cell_max truncation path (cell_max=3 truncates cell0 to [0,1,2] and cell3 to [2,0,4])
        f_off_t, f_items_t = cn_loader.build_floor_grid(grid_off, grid_items, t_ny, gw=2, gh=2, cell_max=3)
        expected_trunc = [[0, 2], [], [4], [2, 0, 4]]
        for ci, exp in enumerate(expected_trunc):
            got = f_items_t[int(f_off_t[ci]):int(f_off_t[ci + 1])].tolist()
            self.assertEqual(got, exp, f"Truncated CSR mismatch in cell {ci}")

        # Case 3: all-walls scene produces valid non-empty dummy f_items & zero ranges
        t_ny_walls = torch.full((7,), 0.1, dtype=torch.float32)
        f_off_w, f_items_w = cn_loader.build_floor_grid(grid_off, grid_items, t_ny_walls, gw=2, gh=2, cell_max=16)
        self.assertEqual(f_off_w.tolist(), [0, 0, 0, 0, 0])
        self.assertGreaterEqual(f_items_w.numel(), 1)

        # B3: float4 triplet packing exact bit identity
        f0, f1, f2 = cn_loader.pack_scene_tri_f4(t_a, t_ab, t_ac, t_ny, t_miny, t_maxy)
        for arr in (f0, f1, f2):
            self.assertEqual(arr.shape, (7, 4))
            self.assertEqual(arr.dtype, torch.float32)
            self.assertTrue(arr.is_contiguous())
        self.assertTrue(torch.equal(f0[:, :3], t_a))
        self.assertTrue(torch.equal(f0[:, 3], t_ny))
        self.assertTrue(torch.equal(f1[:, :3], t_ab))
        self.assertTrue(torch.equal(f1[:, 3], t_miny))
        self.assertTrue(torch.equal(f2[:, :3], t_ac))
        self.assertTrue(torch.equal(f2[:, 3], t_maxy))

        # Verify CudaNativeEngine._build_dicts injects & pins floor_grid + tri_f4 into scene_d
        fake_ext = _make_fake_ext_module()
        env = _make_full_mock_vec_env(B=4, auto_reset=False)
        with mock.patch.object(cn_loader, "load_cuda_native_ext", return_value=fake_ext):
            eng = cn_loader.attach_cuda_native(env)
            for k in ("floor_grid_off", "floor_grid_items", "tri_f4_0", "tri_f4_1", "tri_f4_2"):
                self.assertIn(k, eng.ctx.scene_d)
                self.assertTrue(eng.ctx.scene_d[k].is_contiguous())

    def test_7_v22_rays_fp32_binding_and_cpu_dda_reference(self) -> None:
        """B7: `query_v22_rays_fp32` hook contract, zero-sync AST, and exact trunc-seam 2D DDA geometry."""
        import loader as cn_loader

        fake_ext = _make_fake_ext_module()
        env = _make_full_mock_vec_env(B=4, auto_reset=False)
        with mock.patch.object(cn_loader, "load_cuda_native_ext", return_value=fake_ext):
            eng = cn_loader.attach_cuda_native(env)
            self.assertTrue(callable(getattr(env, "_cuda_native_v22_rays_fp32", None)))
            self.assertTrue(callable(getattr(env, "query_v22_rays_fp32", None)))

            origins = torch.zeros((4, 12, 3), dtype=torch.float32)
            origins[2].fill_(float("nan"))  # masked-out env
            dirs = torch.zeros((4, 12, 3), dtype=torch.float32)
            dirs[:, :, 0] = 1.0
            ranges = torch.full((12,), 50.0, dtype=torch.float32)
            out_frac = torch.zeros((4, 12), dtype=torch.float32)

            ret = env._cuda_native_v22_rays_fp32(origins, dirs, ranges, out_frac)
            self.assertIs(ret, out_frac)
            self.assertEqual(len(eng.ctx.v22_ray_calls), 1)
            self.assertEqual(eng.ctx.v22_ray_calls[0], ((4, 12, 3), 128))
            self.assertTrue(torch.all(out_frac[2] == 1.0))
            self.assertTrue(torch.all(out_frac[0] == 0.5))

        # Verify pure-CPU mirror of `query_v22_rays_fp32_kernel`'s trunc-seam 2D DDA matches brute-force MT < 1e-5
        def _dda_exit_bound(c: int, step: int) -> float:
            if step > 0:
                return float((c + 1) * 4 if c >= 0 else c * 4)
            return float(c * 4 if c > 0 else (c - 1) * 4)

        # Build synthetic scene spanning negative & positive X/Z across the 8m trunc(w*0.25)==0 seam
        # Tri 0: vertical wall at x = -6.0 (y in [0, 3], z in [-10, 10]) -> in cell cx=-1 (since trunc(-6*0.25)=-1)
        # Tri 1: vertical wall at x = +10.0 (y in [0, 3], z in [-10, 10]) -> in cell cx=+2
        # Tri 2: high overpass floor at y = 6.0 (should be Y-culled by ray at y = 0.55)
        # Tri 3: low curb at z = -6.0 (u = +6.0 -> cy=+1), y in [0, 0.30] (hit by 0.18m curb ray, missed by 0.55m wall ray)
        tris = [
            (np.array([-6.0, 0.0, -10.0], np.float32), np.array([-6.0, 3.0, -10.0], np.float32), np.array([-6.0, 0.0, 10.0], np.float32)),
            (np.array([-6.0, 3.0, -10.0], np.float32), np.array([-6.0, 3.0, 10.0], np.float32), np.array([-6.0, 0.0, 10.0], np.float32)),
            (np.array([10.0, 0.0, -10.0], np.float32), np.array([10.0, 3.0, -10.0], np.float32), np.array([10.0, 0.0, 10.0], np.float32)),
            (np.array([10.0, 3.0, -10.0], np.float32), np.array([10.0, 3.0, 10.0], np.float32), np.array([10.0, 0.0, 10.0], np.float32)),
            (np.array([-12.0, 6.0, -12.0], np.float32), np.array([12.0, 6.0, -12.0], np.float32), np.array([0.0, 6.0, 12.0], np.float32)),
            (np.array([-10.0, 0.0, -6.0], np.float32), np.array([10.0, 0.0, -6.0], np.float32), np.array([-10.0, 0.30, -6.0], np.float32)),
            (np.array([10.0, 0.0, -6.0], np.float32), np.array([10.0, 0.30, -6.0], np.float32), np.array([-10.0, 0.30, -6.0], np.float32)),
        ]
        gx0, gy0, gw, gh = -4, -4, 9, 9
        cells: dict[tuple[int, int], list[int]] = {}
        for ti, (a, b, c) in enumerate(tris):
            xs = [a[0], b[0], c[0]]
            zs = [a[2], b[2], c[2]]
            cx0 = int(np.trunc(min(xs) * np.float32(0.25)))
            cx1 = int(np.trunc(max(xs) * np.float32(0.25)))
            cy0 = int(np.trunc(-max(zs) * np.float32(0.25)))
            cy1 = int(np.trunc(-min(zs) * np.float32(0.25)))
            for cx_i in range(cx0, cx1 + 1):
                for cy_i in range(cy0, cy1 + 1):
                    cells.setdefault((cx_i, cy_i), []).append(ti)

        def _ray_dda_cpu(o, d, rng):
            if not (np.all(np.isfinite(o)) and np.all(np.isfinite(d)) and np.isfinite(rng) and rng > 0):
                return 1.0
            ox, oy, oz = map(float, o)
            mx, my, mz = float(d[0] * rng), float(d[1] * rng), float(d[2] * rng)
            ou, mu = -oz, -mz
            cx = int(np.trunc(np.float32(ox * 0.25)))
            cy = int(np.trunc(np.float32(ou * 0.25)))
            end_cx = int(np.trunc(np.float32((ox + mx) * 0.25)))
            end_cy = int(np.trunc(np.float32((ou + mu) * 0.25)))
            step_x = 1 if mx > 1e-12 else (-1 if mx < -1e-12 else 0)
            step_y = 1 if mu > 1e-12 else (-1 if mu < -1e-12 else 0)
            inv_mx = 1.0 / mx if step_x != 0 else 0.0
            inv_mu = 1.0 / mu if step_y != 0 else 0.0
            t_max_x = (_dda_exit_bound(cx, step_x) - ox) * inv_mx if step_x != 0 else 2.0
            t_max_y = (_dda_exit_bound(cy, step_y) - ou) * inv_mu if step_y != 0 else 2.0
            max_steps = min(512, abs(end_cx - cx) + abs(end_cy - cy) + 2)
            best = 1.0
            for _ in range(max_steps):
                t_next = min(t_max_x, t_max_y)
                for ti in cells.get((cx, cy), ()):
                    a, b, c = tris[ti]
                    miny = min(float(a[1]), float(b[1]), float(c[1]))
                    maxy = max(float(a[1]), float(b[1]), float(c[1]))
                    if maxy < oy - 0.02 or miny > oy + 0.02:
                        continue
                    ab = b - a
                    ac = c - a
                    p = np.cross(np.array([mx, my, mz], np.float32), ac)
                    det = float(np.dot(ab, p))
                    if abs(det) < 1e-4:
                        continue
                    inv = 1.0 / det
                    s_v = np.array([ox, oy, oz], np.float32) - a
                    u = float(np.dot(s_v, p)) * inv
                    if u < 0.0 or u > 1.0:
                        continue
                    q = np.cross(s_v, ab)
                    v = float(np.dot(np.array([mx, my, mz], np.float32), q)) * inv
                    if v < 0.0 or u + v > 1.0:
                        continue
                    t = float(np.dot(ac, q)) * inv
                    if 0.0 <= t < best:
                        best = t
                if t_next >= best or t_next > 1.0:
                    break
                if t_max_x < t_max_y:
                    cx += step_x
                    t_max_x = (_dda_exit_bound(cx, step_x) - ox) * inv_mx
                elif t_max_y < t_max_x:
                    cy += step_y
                    t_max_y = (_dda_exit_bound(cy, step_y) - ou) * inv_mu
                else:
                    if step_x == 0 and step_y == 0:
                        break
                    if step_x != 0:
                        cx += step_x
                        t_max_x = (_dda_exit_bound(cx, step_x) - ox) * inv_mx
                    if step_y != 0:
                        cy += step_y
                        t_max_y = (_dda_exit_bound(cy, step_y) - ou) * inv_mu
            return best

        # Ray crossing 8m zero-seam from +2 -> -6 (distance 8m out of 20m -> frac 0.4)
        self.assertAlmostEqual(_ray_dda_cpu([2.0, 0.55, 0.0], [-1.0, 0.0, 0.0], 20.0), 8.0 / 20.0, places=5)
        # Ray crossing 8m zero-seam from -2 -> +10 (distance 12m out of 20m -> frac 0.6)
        self.assertAlmostEqual(_ray_dda_cpu([-2.0, 0.55, 0.0], [1.0, 0.0, 0.0], 20.0), 12.0 / 20.0, places=5)
        # Curb ray at +0.18m hits z=-6 curb (dist 6m / 20m = 0.3), while +0.55m wall ray clears it (1.0)
        self.assertAlmostEqual(_ray_dda_cpu([0.0, 0.18, 0.0], [0.0, 0.0, -1.0], 20.0), 6.0 / 20.0, places=5)
        self.assertAlmostEqual(_ray_dda_cpu([0.0, 0.55, 0.0], [0.0, 0.0, -1.0], 20.0), 1.0, places=5)
        # NaN origin -> 1.0
        self.assertEqual(_ray_dda_cpu([float("nan"), 0.55, 0.0], [1.0, 0.0, 0.0], 20.0), 1.0)

    def test_8_fp32_fp64_single_step_0ulp_and_native_lf(self) -> None:
        """B5: Single-step float32(double(a) op double(b)) is bit-exact 0-ULP vs float32(a op b), and all native files are pure LF."""
        import loader as cn_loader

        rng = np.random.default_rng(20261210)
        a = rng.standard_normal(8192).astype(np.float32) * np.float32(500.0)
        b = rng.standard_normal(8192).astype(np.float32) * np.float32(0.5)
        # Include exact halfway / subnormal / tiny / large boundary values
        edge_a = np.array([1.0, -1.0, 0.0, -0.0, 1e-38, 1e-20, 1e20, np.float32(1.0 + 2**-23)], dtype=np.float32)
        edge_b = np.array([np.float32(2**-24), np.float32(-2**-25), np.float32(2**-26), 1e-38, 1e-20, 1e-7, 0.002, -0.002], dtype=np.float32)
        aa = np.concatenate([a, np.repeat(edge_a, len(edge_b))])
        bb = np.concatenate([b, np.tile(edge_b, len(edge_a))])

        with np.errstate(over="ignore"):
            add_f32 = (aa + bb).astype(np.float32)
            add_f64 = (aa.astype(np.float64) + bb.astype(np.float64)).astype(np.float32)
            mul_f32 = (aa * bb).astype(np.float32)
            mul_f64 = (aa.astype(np.float64) * bb.astype(np.float64)).astype(np.float32)
            sq_f32 = (aa * aa).astype(np.float32)
            sq_f64 = (aa.astype(np.float64) * aa.astype(np.float64)).astype(np.float32)

        self.assertTrue(np.array_equal(add_f32.view(np.uint32), add_f64.view(np.uint32)))
        self.assertTrue(np.array_equal(mul_f32.view(np.uint32), mul_f64.view(np.uint32)))
        self.assertTrue(np.array_equal(sq_f32.view(np.uint32), sq_f64.view(np.uint32)))

        # Verify pure LF on all CUDA native files & valid 12-char fingerprint
        for fname in ("kart_megakernel.h", "kart_megakernel.cu", "kart_cuda_ext.cpp", "loader.py"):
            raw = (CUDA_NATIVE_DIR / fname).read_bytes()
            self.assertNotIn(b"\r\n", raw, f"{fname} must use pure LF line endings")
        fp = cn_loader._source_fingerprint()
        self.assertEqual(len(fp), 12)
        self.assertTrue(all(ch in "0123456789abcdef" for ch in fp))


# ---------------------------------------------------------------------------
# 2. Cloud GPU 0-ULP Parity Gate & Micro-Benchmark (`--run-gpu-parity`)
# ---------------------------------------------------------------------------
def _build_stress_want_keys_script(ticks: int, envs: int) -> np.ndarray:
    """Deterministic `(ticks, envs, 7)` int32 script exercising every RL/physics branch:
    start-boost (`t=11/12 UP=2`), normal accel, L/R drift + `#313` repeat-down,
    `dual_boost_auto`, `exceed` (`col 6 = 3`), sustained hard wall contact, and post-reset ticks.
    """
    base_envs = min(int(envs), 4)
    wk_base = np.zeros((ticks, base_envs, 7), dtype=np.int32)
    wk_base[:, :, 0] = 1  # UP held baseline

    for mode in range(base_envs):
        # Start-boost window (ticks 11..12: 0ms UP release->retap)
        if ticks > 12:
            wk_base[11 + (mode % 2), mode, 0] = 2

        # Phase 1 (ticks 20..95): drift + repeat-down + nitro tap + exceed pulse
        for t in range(min(20, ticks), min(95, ticks)):
            if mode == 0:
                # Right drift with #313 repeat-down + countersteer + boost tap
                if 24 <= t <= 56:
                    wk_base[t, mode, 3] = 2 if t in (24, 32, 42) else 1
                    wk_base[t, mode, 4] = 1 if t <= 48 else 0
                elif 57 <= t <= 72:
                    wk_base[t, mode, 2] = 1
                if t in (60, 78):
                    wk_base[t, mode, 5] = 3
                if t == 84:
                    wk_base[t, mode, 6] = 3
            elif mode == 1:
                # Left drift with #313 repeat-down + dual-boost window
                if 22 <= t <= 54:
                    wk_base[t, mode, 2] = 2 if t in (22, 30, 40) else 1
                    wk_base[t, mode, 4] = 1 if t <= 46 else 0
                elif 55 <= t <= 70:
                    wk_base[t, mode, 3] = 1
                if t in (58, 76):
                    wk_base[t, mode, 5] = 2
                if t == 86:
                    wk_base[t, mode, 6] = 3
            elif mode == 2:
                # Hard sustained steer into wall to force wall collision & loss/recovery
                wk_base[t, mode, 3] = 1
                if 40 <= t <= 65:
                    wk_base[t, mode, 4] = 1
                if t == 75:
                    wk_base[t, mode, 5] = 3
            else:
                # Alternating fast S-drift + brake tap + exceed
                wk_base[t, mode, 2 if (t // 12) % 2 == 0 else 3] = 1
                if 30 <= t <= 50:
                    wk_base[t, mode, 4] = 1
                if t in (52, 53):
                    wk_base[t, mode, 1] = 1
                if t in (64, 82):
                    wk_base[t, mode, 5] = 3
                if t == 90:
                    wk_base[t, mode, 6] = 3

        # Phase 2 (ticks 95..249): sustained drift/boost/wall activity across truncation (`t=180`) & post-reset
        for t in range(min(95, ticks), ticks):
            if (t % 37) < 16:
                wk_base[t, mode, 2 if (mode % 2 == 0) else 3] = 1
                if (t % 37) < 10:
                    wk_base[t, mode, 4] = 1
            if t in (120, 150, 179, 180, 181, 210, 235):
                wk_base[t, mode, 5] = 3
            if t in (140, 195):
                wk_base[t, mode, 6] = 3
            if t in (191, 192):  # post-reset start-boost retap on truncated envs
                wk_base[t, mode, 0] = 2

    if envs <= base_envs:
        return wk_base
    reps = (int(envs) + base_envs - 1) // base_envs
    return np.tile(wk_base, (1, reps, 1))[:, : int(envs), :].copy()


def _build_ensure_assets_kwargs(*, track: str, tick_ms: int, kart: int) -> dict[str, Any]:
    return {
        "track": str(track),
        "tick_ms": int(tick_ms),
        "kart": int(kart),
        "kart_explicit": True,
        "laps": 2,
    }


def _build_rl_options_kwargs(
    *,
    tick_ms: int,
    kart: int,
    max_steps: int,
    official_prob: float,
    seed: int,
) -> dict[str, Any]:
    return {
        "repeat": 1,
        "tick_ms": int(tick_ms),
        "max_steps": int(max_steps),
        "official_prob": float(official_prob),
        "laps": 2,
        "seed": int(seed),
        "flying_start": False,
        "kart": int(kart),
        "finish_aware": True,
        "obs_v2": True,
        "hist_frames": 4,
    }


def _build_vec_env_kwargs(
    *,
    envs: int,
    device: str,
    auto_reset: bool,
    dual_boost_auto: bool,
) -> dict[str, Any]:
    return {
        "envs": int(envs),
        "device": device,
        "auto_reset": bool(auto_reset),
        "dual_boost_auto": bool(dual_boost_auto),
        "obs_v2": True,
        "hist_frames": 4,
    }


def _make_real_gpu_env(
    assets: Any,
    *,
    envs: int,
    tick_ms: int,
    kart: int,
    auto_reset: bool,
    dual_boost_auto: bool,
    max_steps: int,
    official_prob: float,
    seed: int,
    device: str = "cuda",
) -> Any:
    from gpu_vec_env import GpuVecEnv
    from rl_ref import RlOptions

    opts = RlOptions(
        **_build_rl_options_kwargs(
            tick_ms=tick_ms,
            kart=kart,
            max_steps=max_steps,
            official_prob=official_prob,
            seed=seed,
        )
    )
    return GpuVecEnv.from_assets(
        assets,
        options=opts,
        **_build_vec_env_kwargs(
            envs=envs,
            device=device,
            auto_reset=auto_reset,
            dual_boost_auto=dual_boost_auto,
        ),
    )


def _time_rollout(env: Any, wk_script: torch.Tensor, *, warmup: int = 8) -> dict[str, float]:
    steps = int(wk_script.shape[0])
    envs = int(wk_script.shape[1])
    env.reset()
    for i in range(warmup):
        env.step_want_keys(wk_script[i % steps], copy=False, solver_fast=False)
    torch.cuda.synchronize()
    t0 = time.perf_counter()
    for i in range(steps):
        env.step_want_keys(wk_script[i], copy=False, solver_fast=False)
    torch.cuda.synchronize()
    dt = time.perf_counter() - t0
    return {
        "envs": envs,
        "steps": steps,
        "wall_ms": round(dt * 1000.0, 3),
        "ms_per_tick": round((dt * 1000.0) / max(1, steps), 4),
        "env_ticks_per_sec": round((envs * steps) / max(dt, 1e-9), 1),
    }


def run_gpu_parity_and_bench(args: argparse.Namespace) -> dict[str, Any]:
    if not torch.cuda.is_available():
        raise RuntimeError("--run-gpu-parity requires a CUDA GPU (never run on CPU-only / local silent host).")

    from gpu_assets import ensure_gpu_assets
    from loader import attach_cuda_native

    assets = ensure_gpu_assets(
        **_build_ensure_assets_kwargs(track=args.track, tick_ms=args.tick_ms, kart=args.kart)
    )

    # ------------------------------------------------------------------
    # Phase A: Strict 0-ULP RL Parity Gate (250 ticks, envs=64, auto_reset=True, done==2 truncation)
    # ------------------------------------------------------------------
    env_tr = _make_real_gpu_env(
        assets,
        envs=args.parity_envs,
        tick_ms=args.tick_ms,
        kart=args.kart,
        auto_reset=True,
        dual_boost_auto=True,
        max_steps=args.trunc_max_steps,
        official_prob=0.5,
        seed=args.seed,
    )
    env_cu = _make_real_gpu_env(
        assets,
        envs=args.parity_envs,
        tick_ms=args.tick_ms,
        kart=args.kart,
        auto_reset=True,
        dual_boost_auto=True,
        max_steps=args.trunc_max_steps,
        official_prob=0.5,
        seed=args.seed,
    )
    attach_cuda_native(env_cu)

    obs_tr0 = env_tr.reset()
    obs_cu0 = env_cu.reset()
    if not torch.equal(obs_tr0, obs_cu0):
        max_diff = float((obs_tr0 - obs_cu0).abs().max().item())
        raise AssertionError(f"Reset obs mismatch before tick 0: max_abs_diff={max_diff}")

    wk_np = _build_stress_want_keys_script(args.ticks, args.parity_envs)
    wk_gpu = torch.as_tensor(wk_np, device="cuda", dtype=torch.int32)

    n_done_total = 0
    n_done2_trunc = 0
    n_wall_hits = 0
    max_speed_seen = 0.0

    for t in range(args.ticks):
        obs_tr, fobs_tr, tail_tr = env_tr.step_want_keys(wk_gpu[t], copy=False, solver_fast=False)
        obs_cu, fobs_cu, tail_cu = env_cu.step_want_keys(wk_gpu[t], copy=False, solver_fast=False)

        rew_tr = tail_tr[:, 0]
        rew_cu = tail_cu[:, 0]
        if not torch.equal(rew_tr, rew_cu):
            diff = (rew_tr - rew_cu).abs()
            idx = int(diff.argmax().item())
            raise AssertionError(
                f"0-ULP FAIL on rew at tick={t}, env={idx}: tr={rew_tr[idx].item()!r} vs cu={rew_cu[idx].item()!r}"
            )
        if not torch.equal(tail_tr, tail_cu):
            diff = (tail_tr - tail_cu).abs()
            flat = int(diff.argmax().item())
            e_i, c_i = divmod(flat, 6)
            raise AssertionError(
                f"0-ULP FAIL on tail at tick={t}, env={e_i}, col={c_i}: "
                f"tr={tail_tr[e_i, c_i].item()!r} vs cu={tail_cu[e_i, c_i].item()!r}"
            )
        if not torch.equal(obs_tr, obs_cu):
            diff = (obs_tr - obs_cu).abs()
            flat = int(diff.argmax().item())
            e_i, c_i = divmod(flat, int(obs_tr.shape[1]))
            raise AssertionError(
                f"0-ULP FAIL on obs at tick={t}, env={e_i}, col={c_i}: "
                f"tr={obs_tr[e_i, c_i].item()!r} vs cu={obs_cu[e_i, c_i].item()!r}"
            )
        if not torch.equal(fobs_tr, fobs_cu):
            diff = (fobs_tr - fobs_cu).abs()
            flat = int(diff.argmax().item())
            e_i, c_i = divmod(flat, int(fobs_tr.shape[1]))
            raise AssertionError(
                f"0-ULP FAIL on final_obs at tick={t}, env={e_i}, col={c_i}: "
                f"tr={fobs_tr[e_i, c_i].item()!r} vs cu={fobs_cu[e_i, c_i].item()!r}"
            )

        done_col = tail_cu[:, 1]
        n_done_total += int((done_col != 0.0).sum().item())
        n_done2_trunc += int((done_col == 2.0).sum().item())
        n_wall_hits += int((env_cu.dec_wall != 0).sum().item())
        spd_now = float(env_cu.live_device.n_pack[57].max().item())
        if spd_now > max_speed_seen:
            max_speed_seen = spd_now

    if n_done2_trunc <= 0:
        raise AssertionError(
            f"Expected at least one done==2 truncation tick (max_steps={args.trunc_max_steps}, ticks={args.ticks}), got 0!"
        )

    env_tr.close()
    env_cu.close()
    del env_tr, env_cu
    torch.cuda.empty_cache()

    result: dict[str, Any] = {
        "device": torch.cuda.get_device_name(0),
        "sm": ".".join(str(x) for x in torch.cuda.get_device_capability(0)),
        "track": args.track,
        "kart": int(args.kart),
        "tick_ms": int(args.tick_ms),
        "parity": {
            "passed": True,
            "zero_ulp_exact": True,
            "envs": int(args.parity_envs),
            "ticks": int(args.ticks),
            "trunc_max_steps": int(args.trunc_max_steps),
            "done_events": int(n_done_total),
            "done2_truncation_events": int(n_done2_trunc),
            "wall_hit_ticks": int(n_wall_hits),
            "max_speed_seen": round(max_speed_seen, 2),
        },
        "benchmark": {},
    }

    # ------------------------------------------------------------------
    # Phase B: Micro-Benchmark (`envs=8192 x 128` Train + `envs=8 x 2000` Eval)
    # ------------------------------------------------------------------
    if not args.skip_bench:
        bench_specs = [
            ("train_8192x128", args.bench_train_envs, args.bench_train_steps, True, 2000),
            ("eval_8x2000", args.bench_eval_envs, args.bench_eval_steps, False, 37500),
        ]
        for label, b_envs, b_steps, b_auto_reset, b_max_steps in bench_specs:
            wk_b = torch.as_tensor(_build_stress_want_keys_script(b_steps, b_envs), device="cuda", dtype=torch.int32)

            e_tr = _make_real_gpu_env(
                assets,
                envs=b_envs,
                tick_ms=args.tick_ms,
                kart=args.kart,
                auto_reset=b_auto_reset,
                dual_boost_auto=True,
                max_steps=b_max_steps,
                official_prob=1.0 if not b_auto_reset else 0.5,
                seed=args.seed,
            )
            tr_stats = _time_rollout(e_tr, wk_b)
            e_tr.close()
            del e_tr
            torch.cuda.empty_cache()

            e_cu = _make_real_gpu_env(
                assets,
                envs=b_envs,
                tick_ms=args.tick_ms,
                kart=args.kart,
                auto_reset=b_auto_reset,
                dual_boost_auto=True,
                max_steps=b_max_steps,
                official_prob=1.0 if not b_auto_reset else 0.5,
                seed=args.seed,
            )
            attach_cuda_native(e_cu)
            cu_stats = _time_rollout(e_cu, wk_b)
            e_cu.close()
            del e_cu, wk_b
            torch.cuda.empty_cache()

            speedup = tr_stats["wall_ms"] / max(cu_stats["wall_ms"], 1e-6)
            result["benchmark"][label] = {
                "triton": tr_stats,
                "cuda_native": cu_stats,
                "speedup_x": round(speedup, 3),
            }

    payload = json.dumps(result, indent=2, ensure_ascii=False)
    print(payload, flush=True)
    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload + "\n", encoding="utf-8")
    return result


def _parse_cli(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="V21.8 Native CUDA RL Parity Gate & Micro-Benchmark")
    p.add_argument("--run-gpu-parity", action="store_true", help="Run real CUDA 0-ULP parity gate & micro-benchmark (cloud GPU only)")
    p.add_argument("--track", default="village_R01")
    p.add_argument("--kart", type=int, default=1636)
    p.add_argument("--tick-ms", type=int, default=8)
    p.add_argument("--ticks", type=int, default=250)
    p.add_argument("--parity-envs", type=int, default=64)
    p.add_argument("--trunc-max-steps", type=int, default=180)
    p.add_argument("--seed", type=int, default=1234)
    p.add_argument("--bench-train-envs", type=int, default=8192)
    p.add_argument("--bench-train-steps", type=int, default=128)
    p.add_argument("--bench-eval-envs", type=int, default=8)
    p.add_argument("--bench-eval-steps", type=int, default=2000)
    p.add_argument("--skip-bench", action="store_true")
    p.add_argument("--json-out", default="")
    return p.parse_args(argv)


if __name__ == "__main__":
    if "--run-gpu-parity" in sys.argv[1:]:
        cli_args = _parse_cli(sys.argv[1:])
        run_gpu_parity_and_bench(cli_args)
    else:
        unittest.main()
