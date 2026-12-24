#!/usr/bin/env python3
"""Pure-CPU (ZERO GPU / ZERO CUDA / ZERO Triton execution) regression test suite
for P2 (#589): K-rollout post-tick accumulator ordering when `auto_reset=True`.

Verifies on BOTH Triton `GpuVecEnv._k_tick_after_wk` (`bench/gpu/m4/gpu_vec_env.py`)
AND Native CUDA `CudaNativeEngine.{rollout_want_keys, rollout_macro}` (`bench/gpu/cuda_native/loader.py`):
  1. When `auto_reset=True` (`solver_fast=True` AND `solver_fast=False`), the post-tick
     accumulator ALWAYS executes BEFORE `_run_reset_And_observe`, latching the true pre-reset
     terminal `first_done_race_ms > 0`, `first_done_prog` (finish line), and `first_done_prev_prog`
     instead of post-reset zeros (`0.0`).
  2. Immediately after the accumulator latches, `_run_reset_And_observe` resets ONLY the done
     environments so the next tick starts cleanly from the start grid (`race_ms=0, route_dist=0`).
  3. When `auto_reset=True` and `deactivate_done=True`, a deactivated env is reset ONCE on its
     finishing tick and is NOT spuriously re-reset on subsequent ticks even if `ended` stays non-zero.
  4. When `auto_reset=False`, behavior is unchanged (zero resets, and `loader.py` `solver_fast=True`
     still executes the single fused 1-launch K-tick megakernel path).
"""
from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import torch

WEBCLONE_DIR = Path(__file__).resolve().parents[3]
M4_DIR = WEBCLONE_DIR / "bench" / "gpu" / "m4"
CUDA_NATIVE_DIR = WEBCLONE_DIR / "bench" / "gpu" / "cuda_native"
for _d in (str(M4_DIR), str(CUDA_NATIVE_DIR)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

# Every test below imports loader.py or gpu_vec_env.py, which pull in triton (no macOS wheel). Without it the
# tests are skipped instead of failing at import; with it installed nothing changes.
_HAS_TRITON = importlib.util.find_spec("triton") is not None
_SKIP_NO_TRITON = (
    "缺少 triton 包（PyPI 上只有 Linux 版，没有 macOS 版）；这里的测试要导入 Triton 内核模块，请在装有 triton 的机器上运行"
)


def _cpu_post_tick_accum(
    k_running: torch.Tensor,
    want_keys: torch.Tensor,
    pre_ps: torch.Tensor,
    n_pack: torch.Tensor,
    f_pack: torch.Tensor,
    route_dist: torch.Tensor,
    dec_wall: torch.Tensor,
    tail_buf: torch.Tensor,
    ended: torch.Tensor,
    race_ms: torch.Tensor,
    base_tick: int,
    acc_i32: torch.Tensor,
    acc_f32: torch.Tensor,
    step_i: int,
    *,
    solver_fast: bool,
    deactivate_done: bool,
) -> None:
    """Exact pure-CPU mirror of `v19_post_tick_accum_kernel` (`k_obs_rl.py:5577`) & `kart_post_tick_accum_kernel` (`kart_megakernel.cu:5331`)."""
    B = int(k_running.shape[0])
    for e in range(B):
        if int(k_running[e].item()) == 0:
            continue
        if int(acc_i32[e, 4].item()) != -1:
            continue
        cur_ps = float(n_pack[35, e].item())
        cur_spd = float(n_pack[57, e].item())
        cur_prog = float(route_dist[e].item())
        cur_wall = int(dec_wall[e].item()) != 0
        if solver_fast:
            ended_v = int(ended[e].item())
            done_b = ended_v != 0
            out_i = ended_v
            rms = float(race_ms[e].item())
        else:
            done_b = float(tail_buf[e, 1].item()) != 0.0
            out_i = int(tail_buf[e, 2].item())
            rms = float(tail_buf[e, 5].item())

        if cur_wall:
            acc_i32[e, 0] += 1
        if cur_ps == 2.0:
            acc_i32[e, 1] += 1
        prev_spd = float(acc_f32[e, 3].item())
        prev_prog = float(acc_f32[e, 6].item())
        acc_f32[e, 1] = min(float(acc_f32[e, 1].item()), cur_spd)
        if cur_wall:
            acc_f32[e, 2] = max(float(acc_f32[e, 2].item()), max(0.0, prev_spd - cur_spd))
        acc_f32[e, 3] = cur_spd
        acc_f32[e, 6] = cur_prog

        if done_b:
            acc_i32[e, 4] = step_i + 1
            acc_i32[e, 5] = out_i
            acc_f32[e, 0] = rms
            acc_f32[e, 4] = cur_prog
            acc_f32[e, 5] = prev_prog
            if deactivate_done:
                k_running[e] = 0


def _make_mock_vec_env(B: int = 2, *, auto_reset: bool = True):
    """Build a pure-CPU mock `GpuVecEnv`-shaped object bound to real `GpuVecEnv` methods."""
    import gpu_vec_env as gve

    env = object.__new__(gve.GpuVecEnv)
    env.envs = B
    env.env_block = 64
    env.device = torch.device("cpu")
    env.auto_reset = bool(auto_reset)
    env.hist_frames = 1
    env.lap_length = 3454.97
    env.env_laps = 2
    env.obs_buf = torch.zeros((B, 16), dtype=torch.float32)
    env.final_obs_buf = torch.zeros((B, 16), dtype=torch.float32)
    env.tail_buf = torch.zeros((B, 6), dtype=torch.float32)
    env.want_keys = torch.zeros((B, 7), dtype=torch.int32)
    env.ended = torch.zeros(B, dtype=torch.int32)
    env.dec_wall = torch.zeros(B, dtype=torch.int32)
    env.dec_rescued = torch.zeros(B, dtype=torch.int32)
    env.dec_nitro_grants = torch.zeros(B, dtype=torch.int32)
    env.done_mask_i32 = torch.zeros(B, dtype=torch.int32)
    env.race_ms = torch.zeros(B, dtype=torch.float32)
    env.route_dist = torch.zeros(B, dtype=torch.float32)
    env.macro_rdown_step = torch.full((B,), -100, dtype=torch.int32)
    env.macro_rdown_dir = torch.zeros(B, dtype=torch.int32)
    env.last_macro_wk = None
    env._has_v2_shaping = False

    n_pack = torch.zeros((64, B), dtype=torch.float32)
    f_pack = torch.zeros((24, B), dtype=torch.float32)
    env.live_device = types.SimpleNamespace(n_pack=n_pack, f_pack=f_pack)

    env._k_active = torch.ones(B, dtype=torch.int32)
    env._k_running = torch.ones(B, dtype=torch.int32)
    env._k_pre_ps = torch.zeros(B, dtype=torch.float32)
    env._k_meta_i32 = torch.zeros(4, dtype=torch.int32)
    env._k_acc_i32 = torch.zeros((B, 6), dtype=torch.int32)
    env._k_acc_i32[:, 4] = -1
    env._k_acc_f32 = torch.zeros((B, 8), dtype=torch.float32)
    env._k_acc_f32[:, 1] = 999.0
    env._k_macro_cfg = torch.zeros((B, 10), dtype=torch.float32)
    env._k_rec_wk_u8 = None
    env.reset_counts = [0] * B
    env.events_log: list[str] = []

    def _run_reset_And_observe(mask_i32, force_official):
        # Exact mirror of reset_envs_kernel (`k_obs_rl.py:4495`):
        # resets race_ms -> 0.0, route_dist -> 0.0, n_pack -> 0.0, leaves `ended` untouched!
        for e in range(B):
            if mask_i32 is None or int(mask_i32[e].item()) != 0:
                env.reset_counts[e] += 1
                env.race_ms[e] = 0.0
                env.route_dist[e] = 0.0
                env.live_device.n_pack[:, e] = 0.0
                env.live_device.f_pack[:, e] = 0.0
                env.obs_buf[e] = 0.0
                env.events_log.append(f"reset:e{e}")

    env._run_reset_And_observe = _run_reset_And_observe
    return env


@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class TestKRolloutAutoResetAccumOrder(unittest.TestCase):
    def test_1_triton_k_tick_after_wk_accum_before_auto_reset(self) -> None:
        """Real `GpuVecEnv._k_tick_after_wk`: post-tick accum reads PRE-RESET terminal state on BOTH fast/full paths."""
        import gpu_vec_env as gve

        for solver_fast in (True, False):
            for auto_reset in (True, False):
                for deactivate_done in (False, True):
                    env = _make_mock_vec_env(B=2, auto_reset=auto_reset)
                    # Start just before finish on env 0 (`6909.4m`), mid-track on env 1 (`3000.0m`)
                    env.route_dist[:] = torch.tensor([6909.4, 3000.0], dtype=torch.float32)
                    env._k_acc_f32[:, 6] = env.route_dist.clone()
                    env.live_device.n_pack[57, :] = torch.tensor([280.0, 270.0])
                    env._k_acc_f32[:, 3] = env.live_device.n_pack[57, :].clone()
                    env._k_acc_f32[:, 1] = env.live_device.n_pack[57, :].clone()

                    tick_counter = {"t": 0}

                    def _fake_launch_step(
                        _act,
                        *,
                        use_frame_graph,
                        use_want_keys=False,
                        run_lidar=True,
                        copy_final_obs=True,
                        solver_fast=False,
                        decode_mask=None,
                        phys_mask=False,
                        ordered_events=None,
                        defer_auto_reset=False,
                    ):
                        t = tick_counter["t"]
                        tick_counter["t"] += 1
                        env.tail_buf.zero_()
                        # Simulate decode_want_keys clearing ended on active envs, then stepping
                        for e in range(2):
                            if decode_mask is not None and int(decode_mask[e].item()) == 0:
                                continue
                            env.ended[e] = 0
                            env.route_dist[e] += 0.6
                            env.live_device.n_pack[57, e] = 285.0 if e == 0 else 272.0
                            env.live_device.n_pack[35, e] = 2.0 if e == 0 else 0.0
                            if e == 0 and t == 0:
                                # Env 0 crosses finish line on tick 0!
                                env.ended[0] = 1
                                env.race_ms[0] = 92928.0
                                if not solver_fast:
                                    env.tail_buf[0, 1] = 1.0
                                    env.tail_buf[0, 2] = 1.0
                                    env.tail_buf[0, 5] = 92928.0
                            else:
                                env.race_ms[e] = float((t + 1) * 8)
                        if (not solver_fast) and copy_final_obs:
                            env.final_obs_buf.copy_(env.obs_buf)
                        if env.auto_reset and not defer_auto_reset:
                            if solver_fast:
                                torch.ne(env.ended, 0, out=env.done_mask_i32)
                            else:
                                torch.ne(env.tail_buf[:, 1], 0.0, out=env.done_mask_i32)
                            env._run_reset_And_observe(env.done_mask_i32, None)

                    env._launch_step_kernels = _fake_launch_step

                    def _fake_accum_kernel_factory(_grid):
                        def _call(
                            k_running, wk, pre_ps, n_pack, f_pack, _se,
                            route_dist, dec_wall, tail_buf, ended, race_ms,
                            meta_i32, acc_i32, acc_f32, step_i, _B,
                            *, SOLVER_FAST, DEACTIVATE_DONE, BLOCK,
                        ):
                            env.events_log.append(f"accum:s{step_i}")
                            _cpu_post_tick_accum(
                                k_running, wk, pre_ps, n_pack, f_pack,
                                route_dist, dec_wall, tail_buf, ended, race_ms,
                                int(meta_i32[0].item()), acc_i32, acc_f32, step_i,
                                solver_fast=SOLVER_FAST, deactivate_done=DEACTIVATE_DONE,
                            )
                        return _call

                    fake_accum = mock.MagicMock()
                    fake_accum.__getitem__.side_effect = _fake_accum_kernel_factory

                    with mock.patch.object(gve, "v19_post_tick_accum_kernel", fake_accum):
                        for step_i in range(2):
                            env._k_tick_after_wk(
                                step_i, 2,
                                use_frame_graph=False,
                                skip_inter_lidar=True,
                                solver_fast=solver_fast,
                                masked=deactivate_done,
                                deactivate_done=deactivate_done,
                                refresh_tail_obs=False,
                            )

                    acc = env._pack_k_accum_dict(copy=True)
                    ctx_msg = f"fast={solver_fast} auto_reset={auto_reset} deact={deactivate_done}"
                    self.assertEqual(int(acc["first_done_step"][0].item()), 1, ctx_msg)
                    self.assertEqual(int(acc["first_done_outcome"][0].item()), 1, ctx_msg)
                    self.assertAlmostEqual(float(acc["first_done_race_ms"][0].item()), 92928.0, places=3, msg=ctx_msg)
                    self.assertAlmostEqual(float(acc["first_done_prog"][0].item()), 6910.0, places=3, msg=ctx_msg)
                    self.assertAlmostEqual(float(acc["first_done_prev_prog"][0].item()), 6909.4, places=3, msg=ctx_msg)
                    self.assertEqual(int(acc["ps2_ticks"][0].item()), 1, ctx_msg)
                    # Env 1 never finished
                    self.assertEqual(int(acc["first_done_step"][1].item()), -1, ctx_msg)
                    self.assertEqual(env.reset_counts[1], 0, ctx_msg)

                    if auto_reset:
                        # Env 0 was reset ONCE on tick 0 AFTER accum latched!
                        self.assertEqual(env.reset_counts[0], 1, ctx_msg)
                        self.assertLess(env.events_log.index("accum:s0"), env.events_log.index("reset:e0"), ctx_msg)
                        if deactivate_done:
                            # Stayed reset & inactive on tick 1
                            self.assertAlmostEqual(float(env.route_dist[0].item()), 0.0, places=3, msg=ctx_msg)
                            self.assertAlmostEqual(float(env.race_ms[0].item()), 0.0, places=3, msg=ctx_msg)
                        else:
                            # Advanced into new episode on tick 1 from 0.0 -> 0.6!
                            self.assertAlmostEqual(float(env.route_dist[0].item()), 0.6, places=3, msg=ctx_msg)
                    else:
                        self.assertEqual(env.reset_counts[0], 0, ctx_msg)
                        if deactivate_done:
                            self.assertAlmostEqual(float(env.route_dist[0].item()), 6910.0, places=3, msg=ctx_msg)
                            self.assertAlmostEqual(float(env.race_ms[0].item()), 92928.0, places=3, msg=ctx_msg)

    def test_2_cuda_native_loader_rollout_want_keys_and_macro_auto_reset(self) -> None:
        """Real `CudaNativeEngine.{rollout_want_keys, rollout_macro}`: exact pre-reset accum & fused fast path."""
        import loader as cn_loader

        for method_name in ("rollout_want_keys", "rollout_macro"):
            for solver_fast in (True, False):
                for auto_reset in (True, False):
                    for deactivate_done in (False, True):
                        env = _make_mock_vec_env(B=2, auto_reset=auto_reset)
                        env.route_dist[:] = torch.tensor([6909.4, 3000.0], dtype=torch.float32)
                        env.live_device.n_pack[57, :] = torch.tensor([280.0, 270.0])

                        wrapper = object.__new__(cn_loader.CudaNativeEngine)
                        wrapper.vec_env = env
                        wrapper.envs = 2
                        wrapper.device = torch.device("cpu")
                        wrapper.block_threads = 64
                        wrapper.last_macro_wk = None

                        fused_calls: list[tuple[int, bool]] = []

                        class _FakeCtx:
                            def _init_if_needed(self, init_accum, act_t):
                                if init_accum:
                                    env._k_running.copy_(act_t if act_t is not None else torch.ones(2, dtype=torch.int32))
                                    env._k_acc_i32.zero_()
                                    env._k_acc_i32[:, 4] = -1
                                    env._k_acc_f32.zero_()
                                    env._k_acc_f32[:, 1] = env.live_device.n_pack[57, :]
                                    env._k_acc_f32[:, 3] = env.live_device.n_pack[57, :]
                                    env._k_acc_f32[:, 6] = env.route_dist

                            def _step_ticks(self, step_start, step_count, base_t, act_t, init_accum, do_accum, deact, fast):
                                fused_calls.append((step_count, bool(do_accum)))
                                self._init_if_needed(init_accum, act_t)
                                for s_i in range(step_start, step_start + step_count):
                                    env.tail_buf.zero_()
                                    for e in range(2):
                                        if int(env._k_running[e].item()) == 0:
                                            # Mirror kart_megakernel.cu:5248 early return: leaves env.ended[e] untouched!
                                            continue
                                        env.ended[e] = 0
                                        env.route_dist[e] += 0.6
                                        env.live_device.n_pack[57, e] = 285.0 if e == 0 else 272.0
                                        env.live_device.n_pack[35, e] = 2.0 if e == 0 else 0.0
                                        if e == 0 and s_i == 0:
                                            env.ended[0] = 1
                                            env.race_ms[0] = 92928.0
                                            if not fast:
                                                env.tail_buf[0, 1] = 1.0
                                                env.tail_buf[0, 2] = 1.0
                                                env.tail_buf[0, 5] = 92928.0
                                        else:
                                            env.race_ms[e] = float((s_i + 1) * 8)
                                    if do_accum:
                                        _cpu_post_tick_accum(
                                            env._k_running, env.want_keys, env._k_pre_ps,
                                            env.live_device.n_pack, env.live_device.f_pack,
                                            env.route_dist, env.dec_wall, env.tail_buf, env.ended, env.race_ms,
                                            base_t, env._k_acc_i32, env._k_acc_f32, s_i,
                                            solver_fast=fast, deactivate_done=deact,
                                        )

                            def rollout_want_keys_k(self, _wk, _K, s0, cnt, base_t, act_t, init_a, do_a, deact, fast, _blk):
                                self._step_ticks(s0, cnt, base_t, act_t, init_a, do_a, deact, fast)

                            def rollout_macro_k(
                                self, _cfg, _K, s0, cnt, base_t, _bseg, _hs, _fp, _sb, _sh, _rb, _rwk,
                                act_t, init_a, do_a, deact, fast, _blk,
                            ):
                                self._step_ticks(s0, cnt, base_t, act_t, init_a, do_a, deact, fast)

                            def post_tick_accum(self, tail_buf, base_t, step_i, fast, deact, _blk):
                                env.events_log.append(f"accum:s{step_i}")
                                _cpu_post_tick_accum(
                                    env._k_running, env.want_keys, env._k_pre_ps,
                                    env.live_device.n_pack, env.live_device.f_pack,
                                    env.route_dist, env.dec_wall, tail_buf, env.ended, env.race_ms,
                                    base_t, env._k_acc_i32, env._k_acc_f32, step_i,
                                    solver_fast=fast, deactivate_done=deact,
                                )

                        def _fake_finish_full_obs(*, run_lidar=True, copy_final_obs=True, ordered=False, defer_auto_reset=False):
                            if copy_final_obs:
                                env.final_obs_buf.copy_(env.obs_buf)
                            if env.auto_reset and not defer_auto_reset:
                                torch.ne(env.tail_buf[:, 1], 0.0, out=env.done_mask_i32)
                                env._run_reset_And_observe(env.done_mask_i32, None)

                        wrapper.ctx = _FakeCtx()
                        wrapper._finish_full_obs_tick = _fake_finish_full_obs

                        if method_name == "rollout_want_keys":
                            wk = torch.zeros((3, 2, 7), dtype=torch.uint8)
                            _, _, _, acc = wrapper.rollout_want_keys(
                                wk, solver_fast=solver_fast, deactivate_done=deactivate_done, return_accum=True,
                            )
                        else:
                            cfg = torch.zeros((2, 10), dtype=torch.float32)
                            _, _, _, acc = wrapper.rollout_macro(
                                cfg, 3, solver_fast=solver_fast, deactivate_done=deactivate_done, return_accum=True,
                            )

                        ctx_msg = f"{method_name} fast={solver_fast} auto_reset={auto_reset} deact={deactivate_done}"
                        self.assertEqual(int(acc["first_done_step"][0].item()), 1, ctx_msg)
                        self.assertEqual(int(acc["first_done_outcome"][0].item()), 1, ctx_msg)
                        self.assertAlmostEqual(float(acc["first_done_race_ms"][0].item()), 92928.0, places=3, msg=ctx_msg)
                        self.assertAlmostEqual(float(acc["first_done_prog"][0].item()), 6910.0, places=3, msg=ctx_msg)
                        self.assertAlmostEqual(float(acc["first_done_prev_prog"][0].item()), 6909.4, places=3, msg=ctx_msg)
                        self.assertEqual(int(acc["ps2_ticks"][0].item()), 1, ctx_msg)
                        self.assertEqual(int(acc["first_done_step"][1].item()), -1, ctx_msg)
                        self.assertEqual(env.reset_counts[1], 0, ctx_msg)

                        if auto_reset:
                            # Reset fired ONCE (even across K=3 ticks when deactivate_done=True leaves ended[0]==1!)
                            self.assertEqual(env.reset_counts[0], 1, ctx_msg)
                            self.assertLess(env.events_log.index("accum:s0"), env.events_log.index("reset:e0"), ctx_msg)
                            if deactivate_done:
                                self.assertAlmostEqual(float(env.route_dist[0].item()), 0.0, places=3, msg=ctx_msg)
                            else:
                                # Tick 0 reset to 0.0, then ticks 1 & 2 each advanced +0.6 -> 1.2!
                                self.assertAlmostEqual(float(env.route_dist[0].item()), 1.2, places=3, msg=ctx_msg)
                        else:
                            self.assertEqual(env.reset_counts[0], 0, ctx_msg)
                            if solver_fast:
                                # Confirmed 1-launch fused megakernel path completely untouched!
                                self.assertEqual(fused_calls, [(3, True)], ctx_msg)

    def test_3_zero_crlf_on_modified_files(self) -> None:
        for p in (
            M4_DIR / "gpu_vec_env.py",
            CUDA_NATIVE_DIR / "loader.py",
            M4_DIR / "test_krollout_autoreset_accum.py",
        ):
            self.assertNotIn(b"\r\n", p.read_bytes(), f"CRLF found in {p.name}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
