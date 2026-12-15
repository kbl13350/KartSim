#!/usr/bin/env python3
"""Pure-CPU unit & mock end-to-end tests for V22.0 Macro-Transformer + SimBa On-Policy PPO.

Runs strictly on CPU (`CUDA_VISIBLE_DEVICES=""`) with zero GPU/CUDA/Triton initialization.
Covers:
  1. ABI parity with `bench/gpu/m4/macro_obs_contract.py` (122-d / 16 obs tokens + [STRAT] = 17 tokens)
  2. Exact parameter counts (`simba` ~4.34M, `macro_transformer` ~4.65M, ~+7% delta) + `lite` preset
  3. End-to-end gradient flow across all 122 input channels & all 17 tokens / projectors / trunks
  4. Strict FP32 Critic verification under outer BF16 autocast (`macro_transformer` & `simba`)
  5. FP64 Chan's parallel variance `RunningObsNorm` + FP32 6-head Bernoulli log-prob/entropy
  6. Exact `done == 2` `final_obs` GAE truncation bootstrap & sparse Critic forward spy
  7. `--pure-time-reward` numeric verification + `--no-pure-time-reward` ablation switch
  8. Adaptive entropy controller + STRICT Scheme-A rejection guard
  9. Go-Explore mid-track elite snapshot bank + Self-Imitation Learning (`relu(R - V)` backprop & zero-grad)
 10. Full 2-round mock end-to-end training (`macro_transformer` & `simba`), `--resume-last`,
     3-way decoupled PB, `progress.csv` parsing via `training_gate`, and canonical
     `strict=True` `8ms` fingering JSON export + grounded boost audit (`airborne_starts == 0`).
"""

from __future__ import annotations

import ast
import copy
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Sequence

# Force pure CPU before importing torch or project modules
os.environ["CUDA_VISIBLE_DEVICES"] = ""

import numpy as np
import torch

_THIS_FILE = Path(__file__).resolve()
_RL_DIR = _THIS_FILE.parent
_WEBCLONE_DIR = _RL_DIR.parent
for _p in (str(_WEBCLONE_DIR), str(_RL_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bench.gpu.m4 import macro_obs_contract  # noqa: E402
from rl import training_gate  # noqa: E402
from rl.train_macro_ppo import (  # noqa: E402
    PROGRESS_CSV_COLUMNS,
    V22GoExploreBank,
    V22SelfImitationBuffer,
    _resolve_adapter_track_length_m,
    append_progress_csv,
    bernoulli_log_prob_and_head_entropy,
    build_parser,
    compute_gae_with_truncation,
    compute_pure_time_reward,
    eval_sparse_final_values_fp32,
    evaluate_v22_actor,
    export_v22_8ms_fingering_json,
    format_milestone_ckpt_name,
    parse_milestone_steps,
    run_sil_updates,
    run_training,
    update_adaptive_entropy_coef,
    validate_v22_scheme_a,
)
from rl.v22_macro_transformer import (  # noqa: E402
    V22_ACTION_NAMES,
    V22_LOOKAHEAD_M,
    V22_NUM_HEADS,
    V22_OBS_DIM,
    RunningObsNorm,
    bernoulli_log_prob_and_entropy,
    build_v22_model,
    count_parameters,
    slice_v22_tokens,
)


class MockV22ToggleAdapter:
    """Deterministic pure-CPU mock of `V22ToggleEnvAdapter` for end-to-end PPO tests.

    - Emits finite 122-d observations matching the locked V22 ABI (`obs[:, 42]` = `total_progress`).
    - Supports `direct` and `toggle` 6-head `[L, R, Drift, Nitro, Exceed, SBoost_tap]` actions.
    - Exercises `done == 0` (running), `done == 1` (clean finish), and `done == 2` (truncation with distinct `final_obs`).
    - Implements `capture_snapshot` / `restore_snapshot` for Go-Explore and `get_audit_stats` (`airborne_starts == 0`).
    """

    def __init__(
        self,
        num_envs: int,
        *,
        key_mode: str = "direct",
        track_length_m: float = 200.0,
        max_ep_steps: int = 12,
        finish_enabled: bool = True,
        faster_slot1: bool = False,
        seed: int = 42,
        slot_wall_hits: Sequence[int] | None = None,
        slot_heavy_wall_slams: Sequence[int] | None = None,
        slot_rescues: Sequence[int] | None = None,
        slot_dp: Sequence[float] | None = None,
    ) -> None:
        self.num_envs = int(num_envs)
        self.key_mode = str(key_mode)
        self.track_length_m = float(track_length_m)
        self.max_ep_steps = int(max_ep_steps)
        self.finish_enabled = bool(finish_enabled)
        self.faster_slot1 = bool(faster_slot1)
        self.rng = np.random.default_rng(int(seed))
        self.airborne_starts: int = 0
        self.restore_calls: int = 0
        self._inject_wall_hits = np.asarray(slot_wall_hits, dtype=np.int32) if slot_wall_hits is not None else np.zeros((self.num_envs,), dtype=np.int32)
        self._inject_heavy_wall_slams = (
            np.asarray(slot_heavy_wall_slams, dtype=np.int32)
            if slot_heavy_wall_slams is not None
            else np.zeros((self.num_envs,), dtype=np.int32)
        )
        self._inject_rescues = np.asarray(slot_rescues, dtype=np.int32) if slot_rescues is not None else np.zeros((self.num_envs,), dtype=np.int32)
        self._slot_dp = np.asarray(slot_dp, dtype=np.float32) if slot_dp is not None else None
        self.episode_wall_hits = torch.zeros((self.num_envs,), dtype=torch.int32)
        self.episode_heavy_wall_slams = torch.zeros((self.num_envs,), dtype=torch.int32)
        self.episode_rescues = torch.zeros((self.num_envs,), dtype=torch.int32)

        self.progress_m = np.zeros((self.num_envs,), dtype=np.float32)
        self.ep_step = np.zeros((self.num_envs,), dtype=np.int32)
        self.held = np.zeros((self.num_envs, 3), dtype=np.uint8)
        self._last_obs = np.zeros((self.num_envs, V22_OBS_DIM), dtype=np.float32)

    def _make_obs(self) -> torch.Tensor:
        obs = np.zeros((self.num_envs, V22_OBS_DIM), dtype=np.float32)
        prog_frac = np.clip(self.progress_m / self.track_length_m, 0.0, 1.0)
        obs[:, 0] = 0.75 + 0.1 * prog_frac
        obs[:, 3] = 0.80
        obs[:, 7] = 1.0  # grounded
        obs[:, 33:36] = self.held.astype(np.float32)
        obs[:, 41] = prog_frac
        obs[:, 42] = prog_frac  # locked total_progress channel
        obs[:, 106:110] = 1.0   # 4 wheels grounded
        obs[:, 116] = 1.0       # all_4_wheels_grounded
        # Populate lookahead waypoints smoothly
        for i in range(9):
            obs[:, 43 + i * 4 + 1] = (i + 1) * 0.1
        for i in range(3):
            obs[:, 94 + i * 4 + 1] = (i + 10) * 0.1
        self._last_obs = obs
        return torch.from_numpy(obs.copy())

    def reset(self) -> torch.Tensor:
        self.progress_m.fill(0.0)
        self.ep_step.fill(0)
        self.held.fill(0)
        self.episode_wall_hits.zero_()
        self.episode_heavy_wall_slams.zero_()
        self.episode_rescues.zero_()
        return self._make_obs()

    def get_slot_collision_stats(self) -> tuple[torch.Tensor, torch.Tensor]:
        return self.episode_wall_hits, self.episode_rescues

    def get_slot_heavy_wall_slams(self) -> torch.Tensor:
        return self.episode_heavy_wall_slams

    def get_obs(self) -> torch.Tensor:
        return self._make_obs()

    def get_audit_stats(self) -> dict[str, int]:
        return {"airborne_starts": int(self.airborne_starts)}

    def capture_snapshot(self, indices: list[int] | None = None) -> dict[str, np.ndarray]:
        idx = [0] if indices is None else list(indices)
        return {
            "progress_m": self.progress_m[idx].copy(),
            "ep_step": self.ep_step[idx].copy(),
            "held": self.held[idx].copy(),
        }

    def restore_snapshot(self, snap: dict[str, np.ndarray], *, dst_indices: list[int]) -> None:
        self.restore_calls += 1
        for dst in dst_indices:
            self.progress_m[dst] = float(snap["progress_m"][0])
            self.ep_step[dst] = int(snap["ep_step"][0])
            self.held[dst] = snap["held"][0].copy()

    def step(self, actions_u8: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, dict[str, Any]]:
        act = actions_u8.detach().cpu().numpy().astype(np.uint8)
        if self.key_mode == "toggle":
            self.held = np.bitwise_xor(self.held, act[:, :3] & 1)
        else:
            self.held = act[:, :3] & 1

        # Deterministic forward advance per step
        if self._slot_dp is not None:
            base_dp = self._slot_dp.copy()
        else:
            base_dp = np.full((self.num_envs,), 22.0, dtype=np.float32)
            if self.faster_slot1 and self.num_envs > 1:
                base_dp[1:] = 29.0  # makes sampled slot finish faster than det slot 0
        # Slight action-dependent speed bonus
        base_dp += 1.5 * (act[:, 3] & 1) + 0.5 * (act[:, 5] & 1)

        self.progress_m += base_dp
        self.ep_step += 1
        # Inject configured wall hits / rescues on step 1
        if np.any(self._inject_wall_hits > 0):
            self.episode_wall_hits = torch.maximum(self.episode_wall_hits, torch.from_numpy(self._inject_wall_hits.copy()))
        if np.any(self._inject_heavy_wall_slams > 0):
            self.episode_heavy_wall_slams = torch.maximum(
                self.episode_heavy_wall_slams, torch.from_numpy(self._inject_heavy_wall_slams.copy())
            )
        if np.any(self._inject_rescues > 0):
            self.episode_rescues = torch.maximum(self.episode_rescues, torch.from_numpy(self._inject_rescues.copy()))

        is_finish = self.finish_enabled & (self.progress_m >= self.track_length_m)
        is_trunc = (~is_finish) & (self.ep_step >= self.max_ep_steps)
        is_fail = np.zeros((self.num_envs,), dtype=bool)

        done_code = np.zeros((self.num_envs,), dtype=np.int8)
        done_code[is_finish] = 1
        done_code[is_trunc] = 2

        race_ms = (self.ep_step * 16).astype(np.int64)
        # Capture pre-reset final_obs for done != 0
        final_obs_t = self._make_obs()

        # Shaped native reward (distinct from pure_time_reward so ablation is testable)
        shaped_rew = base_dp * 0.5 + 5.0 * is_finish.astype(np.float32)

        # Auto-reset finished/truncated slots for training envs
        prog_m_before_reset = self.progress_m.copy()
        reset_mask = done_code != 0
        if np.any(reset_mask):
            self.progress_m[reset_mask] = 0.0
            self.ep_step[reset_mask] = 0
            self.held[reset_mask] = 0

        next_obs_t = self._make_obs()
        info = {
            "progress_m": torch.from_numpy(prog_m_before_reset),
            "prog_delta_m": torch.from_numpy(base_dp),
            "is_finish": torch.from_numpy(is_finish),
            "is_fail": torch.from_numpy(is_fail),
            "race_ms": torch.from_numpy(race_ms),
            "offtrack": torch.zeros((self.num_envs,), dtype=torch.bool),
            "airborne_starts": int(self.airborne_starts),
        }
        return (
            next_obs_t,
            torch.from_numpy(shaped_rew),
            torch.from_numpy(done_code),
            final_obs_t,
            info,
        )


class TestV22ModelAndContract(unittest.TestCase):
    def test_abi_matches_macro_obs_contract(self) -> None:
        self.assertEqual(V22_OBS_DIM, macro_obs_contract.V22_OBS_DIM)
        self.assertEqual(V22_NUM_HEADS, macro_obs_contract.V22_NUM_HEADS)
        self.assertEqual(V22_LOOKAHEAD_M, macro_obs_contract.V22_LOOKAHEAD_M)
        self.assertEqual(V22_ACTION_NAMES, macro_obs_contract.V22_ACTION_NAMES)

        torch.manual_seed(101)
        obs = torch.randn(7, V22_OBS_DIM, dtype=torch.float32)
        t0, t1, t2, t3, wp = slice_v22_tokens(obs)
        contract_toks = macro_obs_contract.slice_v22_tokens_torch(obs)

        self.assertTrue(torch.equal(t0, contract_toks[0]))
        self.assertTrue(torch.equal(t1, contract_toks[1]))
        self.assertTrue(torch.equal(t2, contract_toks[2]))
        self.assertTrue(torch.equal(t3, contract_toks[3]))
        for i in range(12):
            self.assertTrue(torch.equal(wp[:, i, :], contract_toks[4 + i]))

    def test_param_counts_default_and_lite(self) -> None:
        simba = build_v22_model("simba", preset="default")
        macro = build_v22_model("macro_transformer", preset="default")
        c_simba = count_parameters(simba)
        c_macro = count_parameters(macro)

        # Locked spec: simba ~4.34M, macro_transformer ~4.65M (~+7% delta)
        self.assertGreaterEqual(c_simba["total"], 4_200_000)
        self.assertLessEqual(c_simba["total"], 4_500_000)
        self.assertGreaterEqual(c_macro["total"], 4_500_000)
        self.assertLessEqual(c_macro["total"], 4_850_000)

        delta_pct = (c_macro["total"] - c_simba["total"]) / float(c_simba["total"]) * 100.0
        self.assertGreaterEqual(delta_pct, 5.0)
        self.assertLessEqual(delta_pct, 10.0)

        simba_lite = build_v22_model("simba", preset="lite")
        macro_lite = build_v22_model("macro_transformer", preset="lite")
        self.assertLess(count_parameters(simba_lite)["total"], c_simba["total"])
        self.assertLess(count_parameters(macro_lite)["total"], c_macro["total"])

    def test_122d_to_17_token_gradient_flow(self) -> None:
        torch.manual_seed(7)
        model = build_v22_model("macro_transformer", preset="lite", use_obs_norm=False)
        obs = torch.randn(6, V22_OBS_DIM, dtype=torch.float32, requires_grad=True)
        logits, values = model(obs)
        self.assertEqual(tuple(logits.shape), (6, V22_NUM_HEADS))
        self.assertEqual(tuple(values.shape), (6,))

        loss = logits.pow(2).mean() + values.pow(2).mean()
        loss.backward()

        self.assertIsNotNone(obs.grad)
        assert obs.grad is not None
        self.assertTrue(torch.isfinite(obs.grad).all().item())
        # Every single one of the 122 input channels must receive non-zero gradient!
        chan_grad_norm = obs.grad.abs().sum(dim=0)
        self.assertTrue((chan_grad_norm > 0.0).all().item(), "Found dead channel in 122-d input")

        # Verify every parameter in the 17-token Macro-Transformer + SimBa Actor & Critic gets finite non-zero grad
        must_have_grad = (
            "macro_encoder.proj_t0.weight",
            "macro_encoder.proj_t1.weight",
            "macro_encoder.proj_t2.weight",
            "macro_encoder.proj_t3.weight",
            "macro_encoder.proj_wp.weight",
            "macro_encoder.strat_token",
            "macro_encoder.pos_embed",
            "macro_encoder.blocks.0.qkv.weight",
            "macro_encoder.blocks.1.qkv.weight",
            "actor_trunk.in_proj.weight",
            "actor_head.weight",
            "critic_trunk.in_proj.weight",
            "critic_head.weight",
        )
        param_map = dict(model.named_parameters())
        for name in must_have_grad:
            self.assertIn(name, param_map)
            g = param_map[name].grad
            self.assertIsNotNone(g, f"Missing grad for {name}")
            assert g is not None
            self.assertTrue(torch.isfinite(g).all().item(), f"Non-finite grad for {name}")
            self.assertGreater(float(g.abs().sum().item()), 0.0, f"Zero grad for {name}")

    def test_strict_fp32_critic_under_bf16_autocast(self) -> None:
        torch.manual_seed(11)
        for arch in ("macro_transformer", "simba"):
            model = build_v22_model(arch, preset="lite", use_obs_norm=True)
            obs = torch.randn(8, V22_OBS_DIM, dtype=torch.float32)

            seen_critic_in_dtypes: list[torch.dtype] = []
            seen_critic_out_dtypes: list[torch.dtype] = []
            seen_actor_out_dtypes: list[torch.dtype] = []

            def _critic_hook(_m: Any, inp: Any, out: Any) -> None:
                seen_critic_in_dtypes.append(inp[0].dtype)
                seen_critic_out_dtypes.append(out.dtype)

            def _actor_hook(_m: Any, _inp: Any, out: Any) -> None:
                seen_actor_out_dtypes.append(out.dtype)

            h1 = model.critic_trunk.register_forward_hook(_critic_hook)
            h2 = model.actor_trunk.register_forward_hook(_actor_hook)
            try:
                with torch.amp.autocast(device_type="cpu", dtype=torch.bfloat16, enabled=True):
                    logits, values = model(obs)
                    v_only = model.value(obs)
            finally:
                h1.remove()
                h2.remove()

            # Critic MUST stay strictly FP32 everywhere even under outer BF16 autocast!
            self.assertEqual(values.dtype, torch.float32, f"{arch}: values drifted out of FP32")
            self.assertEqual(v_only.dtype, torch.float32, f"{arch}: .value() drifted out of FP32")
            self.assertTrue(all(dt == torch.float32 for dt in seen_critic_in_dtypes))
            self.assertTrue(all(dt == torch.float32 for dt in seen_critic_out_dtypes))
            # Actor branch actively benefits from BF16 autocast
            self.assertTrue(any(dt == torch.bfloat16 for dt in seen_actor_out_dtypes))
            self.assertTrue(torch.isfinite(logits.float()).all().item())
            self.assertTrue(torch.isfinite(values).all().item())

    def test_running_obs_norm_chan_parallel_variance(self) -> None:
        torch.manual_seed(19)
        norm = RunningObsNorm(V22_OBS_DIM)
        batches = [torch.randn(n, V22_OBS_DIM) * (i + 1.5) + (i - 1.0) for i, n in enumerate((13, 29, 7, 51))]
        for b in batches:
            norm.update(b)
        full = torch.cat(batches, dim=0).to(torch.float64)
        ref_mean = full.mean(dim=0)
        ref_var = full.var(dim=0, unbiased=False)
        self.assertLess(float((norm.mean - ref_mean).abs().max().item()), 1e-10)
        self.assertLess(float((norm.var - ref_var).abs().max().item()), 1e-10)
        out = norm.normalize(batches[0])
        self.assertEqual(out.dtype, torch.float32)
        self.assertTrue(torch.isfinite(out).all().item())

    def test_bernoulli_log_prob_and_entropy_fp32(self) -> None:
        torch.manual_seed(23)
        logits_bf16 = torch.randn(16, V22_NUM_HEADS).to(torch.bfloat16)
        actions = torch.randint(0, 2, (16, V22_NUM_HEADS), dtype=torch.float32)
        logp, ent = bernoulli_log_prob_and_entropy(logits_bf16, actions)
        self.assertEqual(logp.dtype, torch.float32)
        self.assertEqual(ent.dtype, torch.float32)

        dist = torch.distributions.Bernoulli(logits=logits_bf16.float())
        ref_logp = dist.log_prob(actions).sum(dim=-1)
        ref_ent = dist.entropy().sum(dim=-1)
        self.assertLess(float((logp - ref_logp).abs().max().item()), 1e-5)
        self.assertLess(float((ent - ref_ent).abs().max().item()), 1e-5)

        # Extreme logits stability (zero NaN/Inf)
        ext = torch.tensor([[50.0, -50.0, 40.0, -40.0, 0.0, 25.0]], dtype=torch.float32)
        lp_ext, ent_ext = bernoulli_log_prob_and_entropy(ext, torch.tensor([[1.0, 0.0, 0.0, 1.0, 1.0, 1.0]]))
        self.assertTrue(torch.isfinite(lp_ext).all().item())
        self.assertTrue(torch.isfinite(ent_ext).all().item())


class TestV22MathAndSchemeA(unittest.TestCase):
    def test_gae_done2_final_obs_bootstrap_exact(self) -> None:
        # T=5, B=3:
        #   env 0: all running (done=0)
        #   env 1: natural terminal at t=2 (done=1) -> bootstrap 0, reset gae carry
        #   env 2: truncation at t=2 (done=2) -> bootstrap trunc_values[2, 2]=42.0, reset gae carry!
        gamma = 0.9
        lam = 0.8
        rewards = torch.tensor(
            [
                [1.0, 1.0, 1.0],
                [2.0, 2.0, 2.0],
                [3.0, 3.0, 3.0],
                [4.0, 4.0, 4.0],
                [5.0, 5.0, 5.0],
            ],
            dtype=torch.float32,
        )
        values = torch.tensor(
            [
                [10.0, 10.0, 10.0],
                [11.0, 11.0, 11.0],
                [12.0, 12.0, 12.0],
                [13.0, 13.0, 13.0],
                [14.0, 14.0, 14.0],
            ],
            dtype=torch.float32,
        )
        dones = torch.tensor(
            [
                [0, 0, 0],
                [0, 0, 0],
                [0, 1, 2],
                [0, 0, 0],
                [0, 0, 0],
            ],
            dtype=torch.int8,
        )
        next_val = torch.tensor([15.0, 15.0, 15.0], dtype=torch.float32)
        trunc_vals = torch.zeros_like(values)
        trunc_vals[2, 2] = 42.0

        adv, ret = compute_gae_with_truncation(
            rewards,
            values,
            dones,
            next_val,
            trunc_values=trunc_vals,
            gamma=gamma,
            gae_lambda=lam,
        )

        # Analytical check at t=2:
        # env 1 (done==1): delta_2 = 3 + 0 - 12 = -9.0; NO carry from t=3!
        self.assertAlmostEqual(float(adv[2, 1].item()), -9.0, places=5)
        self.assertAlmostEqual(float(ret[2, 1].item()), 3.0, places=5)

        # env 2 (done==2): delta_2 = 3 + 0.9 * 42.0 - 12 = 28.8; NO carry from t=3!
        expected_adv_2_2 = 3.0 + gamma * 42.0 - 12.0
        self.assertAlmostEqual(float(adv[2, 2].item()), expected_adv_2_2, places=5)
        self.assertAlmostEqual(float(ret[2, 2].item()), expected_adv_2_2 + 12.0, places=5)

        # Analytical check at t=1 for env 2 (done==0): propagates adv[2, 2] cleanly!
        expected_delta_1_2 = 2.0 + gamma * 12.0 - 11.0
        expected_adv_1_2 = expected_delta_1_2 + gamma * lam * expected_adv_2_2
        self.assertAlmostEqual(float(adv[1, 2].item()), expected_adv_1_2, places=5)

        # Confirm env 0 (done==0 at t=2) DOES carry t=3 into t=2 and differs from env 1 & env 2
        self.assertNotAlmostEqual(float(adv[2, 0].item()), float(adv[2, 1].item()), places=3)
        self.assertNotAlmostEqual(float(adv[2, 0].item()), float(adv[2, 2].item()), places=3)

    def test_eval_sparse_final_values_fp32_only_queries_cut_rows(self) -> None:
        torch.manual_seed(31)
        model = build_v22_model("simba", preset="lite", use_obs_norm=False)
        rows_queried: list[int] = []
        orig_value = model.value

        def spy_value(x: torch.Tensor) -> torch.Tensor:
            rows_queried.append(int(x.shape[0]))
            return orig_value(x)

        model.value = spy_value  # type: ignore[method-assign]

        final_obs = torch.randn(8, 6, V22_OBS_DIM)
        dones = torch.zeros(8, 6, dtype=torch.int8)

        # Case 1: zero done==2 rows -> Critic NEVER called!
        tv0, n0 = eval_sparse_final_values_fp32(model, final_obs, dones, chunk_size=2)
        self.assertEqual(n0, 0)
        self.assertEqual(rows_queried, [])
        self.assertTrue((tv0 == 0.0).all().item())

        # Case 2: exactly 3 sparse done==2 rows -> Critic queries ONLY 3 rows (chunked 2 + 1)!
        coords = [(1, 2), (4, 0), (7, 5)]
        for t, b in coords:
            dones[t, b] = 2
        dones[2, 3] = 1  # natural terminal must NOT be queried
        tv, n_cut = eval_sparse_final_values_fp32(model, final_obs, dones, chunk_size=2)
        self.assertEqual(n_cut, 3)
        self.assertEqual(sum(rows_queried), 3)
        self.assertEqual(rows_queried, [2, 1])

        for t in range(8):
            for b in range(6):
                if (t, b) in coords:
                    ref_v = float(orig_value(final_obs[t : t + 1, b]).item())
                    self.assertAlmostEqual(float(tv[t, b].item()), ref_v, places=6)
                else:
                    self.assertEqual(float(tv[t, b].item()), 0.0)

    def test_pure_time_reward_and_ablation(self) -> None:
        dp = torch.tensor([2.5, 25.0, -10.0, 1.0], dtype=torch.float32)
        done = torch.tensor([0, 1, 1, 0], dtype=torch.int8)
        fin = torch.tensor([False, True, False, False])
        fail = torch.tensor([False, False, True, False])
        rew = compute_pure_time_reward(
            dp,
            done,
            fin,
            fail,
            prog_reward_scale=1.0,
            time_penalty=0.016,
            finish_bonus=200.0,
            fail_penalty=20.0,
        )
        # Slot 0: 2.5 - 0.016 = 2.484
        # Slot 1: clamp(25->15) - 0.016 + 200 = 214.984
        # Slot 2: clamp(-10->-5) - 0.016 - 20 = -25.016
        # Slot 3: 1.0 - 0.016 = 0.984
        self.assertAlmostEqual(float(rew[0].item()), 2.484, places=4)
        self.assertAlmostEqual(float(rew[1].item()), 214.984, places=4)
        self.assertAlmostEqual(float(rew[2].item()), -25.016, places=4)
        self.assertAlmostEqual(float(rew[3].item()), 0.984, places=4)

        parser = build_parser()
        args_default = parser.parse_args([])
        args_ablate = parser.parse_args(["--no-pure-time-reward"])
        self.assertTrue(args_default.pure_time_reward)
        self.assertFalse(args_ablate.pure_time_reward)

        # Calibrated P0 #1 defaults: prog_reward_scale=0.05, time_penalty=0.045, finish_bonus=50.0, fail_penalty=5.0
        self.assertAlmostEqual(args_default.prog_reward_scale, 0.05, places=6)
        self.assertAlmostEqual(args_default.time_penalty, 0.045, places=6)
        self.assertAlmostEqual(args_default.finish_bonus, 50.0, places=6)
        self.assertAlmostEqual(args_default.fail_penalty, 5.0, places=6)
        self.assertEqual(args_default.eval_every, 20)
        self.assertFalse(args_default.sil_allow_pre_finish)
        self.assertAlmostEqual(args_default.sil_adv_clip, 5.0, places=6)
        self.assertEqual(args_default.milestone_steps, "25000000,60000000,120000000")

        # Speed calibration check: 288 km/h = 1.28 m/16ms -> +0.019 > 0; crawl 180 km/h = 0.80 m/16ms -> -0.005 < 0
        cal_rew = compute_pure_time_reward(
            torch.tensor([1.28, 0.80], dtype=torch.float32),
            torch.tensor([0, 0], dtype=torch.int8),
            torch.tensor([False, False]),
            torch.tensor([False, False]),
        )
        self.assertAlmostEqual(float(cal_rew[0].item()), 0.019, places=5)
        self.assertLess(float(cal_rew[1].item()), 0.0)
        # 2-lap village_R01 (~7171m over ~5600 steps at 1.28 m/step) total undiscounted return is O(100~350)
        est_2lap_return = 7171.0 * 0.05 - 5600.0 * 0.045 + 50.0
        self.assertGreater(est_2lap_return, 100.0)
        self.assertLess(est_2lap_return, 350.0)

    def test_adaptive_entropy_controller(self) -> None:
        # Entropy below target -> raise coef
        up = update_adaptive_entropy_coef(0.01, 0.5, target_entropy=1.5, ent_min_coef=0.001, ent_max_coef=0.08, ent_lr=0.1)
        self.assertGreater(up, 0.01)
        # Entropy above target -> lower coef
        dn = update_adaptive_entropy_coef(0.01, 2.5, target_entropy=1.5, ent_min_coef=0.001, ent_max_coef=0.08, ent_lr=0.1)
        self.assertLess(dn, 0.01)
        # Clamping bounds
        hi = update_adaptive_entropy_coef(0.079, 0.0, target_entropy=2.0, ent_min_coef=0.001, ent_max_coef=0.08, ent_lr=0.5)
        lo = update_adaptive_entropy_coef(0.0011, 4.0, target_entropy=1.0, ent_min_coef=0.001, ent_max_coef=0.08, ent_lr=0.5)
        self.assertAlmostEqual(hi, 0.08, places=6)
        self.assertAlmostEqual(lo, 0.001, places=6)
        # Disabled when target_entropy <= 0
        same = update_adaptive_entropy_coef(0.02, 0.1, target_entropy=0.0, ent_min_coef=0.001, ent_max_coef=0.08)
        self.assertAlmostEqual(same, 0.02, places=6)

    def test_scheme_a_guard_rejects_forbidden_inputs(self) -> None:
        parser = build_parser()
        clean_args = parser.parse_args(["--out-dir", "v22_scheme_a_run", "--track", "village_R01"])
        validate_v22_scheme_a(clean_args)  # must pass

        for bad in (
            "runs/oMYSTICo_demo",
            "data/_top6_dataset/foo",
            "exports/ksv-ref-390.json",
            "shards/v18_exp_shards",
            "notes/competitor_intel_run",
        ):
            bad_args = parser.parse_args(["--out-dir", bad])
            with self.assertRaises(ValueError):
                validate_v22_scheme_a(bad_args)


class TestV22GoExploreAndSIL(unittest.TestCase):
    def test_go_explore_bank_capture_and_restore(self) -> None:
        bank = V22GoExploreBank(num_buckets=10, min_progress=0.05, max_progress=0.95, seed=7)
        env = MockV22ToggleAdapter(num_envs=8, track_length_m=200.0)
        env.progress_m[0] = 50.0  # 0.25 progress
        snap1 = env.capture_snapshot([0])
        self.assertTrue(bank.maybe_record(progress_frac=0.25, dist_m=50.0, score=10.0, snapshot=snap1, step_idx=5))
        # Lower score in same bucket rejected; higher accepted
        self.assertFalse(bank.maybe_record(progress_frac=0.25, dist_m=50.0, score=5.0, snapshot=snap1, step_idx=6))
        self.assertTrue(bank.maybe_record(progress_frac=0.25, dist_m=52.0, score=15.0, snapshot=snap1, step_idx=7))
        self.assertEqual(bank.num_populated, 1)

        env.reset()
        restored, _ = bank.apply_to_env(env, num_envs=8, go_explore_frac=0.5, protect_prefix_envs=2)
        self.assertEqual(restored, 3)  # 50% of 6 eligible slots (indices 2..7)
        self.assertEqual(float(env.progress_m[0]), 0.0)  # protected prefix untouched
        self.assertEqual(float(env.progress_m[1]), 0.0)
        self.assertEqual(int((env.progress_m[2:] == 50.0).sum()), 3)

    def test_native_macro_toggle_adapter_3tuple_unpack_and_go_explore_api(self) -> None:
        from rl.train_macro_ppo import _unpack_step

        next_obs = torch.randn(4, V22_OBS_DIM)
        final_obs = torch.randn(4, V22_OBS_DIM)
        tail = torch.tensor(
            [
                [1.5, 0.0, 0.0, 120.0, 10.0, 160.0],
                [52.0, 1.0, 1.0, 2800.0, 500.0, 92400.0],
                [-4.5, 1.0, 2.0, 450.0, 40.0, 640.0],
                [0.8, 2.0, 5.0, 1500.0, 2000.0, 32000.0],
            ],
            dtype=torch.float32,
        )
        obs_o, rew_o, done_o, fobs_o, info_o = _unpack_step((next_obs, final_obs, tail), prev_obs=next_obs)
        self.assertTrue(torch.equal(obs_o, next_obs))
        self.assertTrue(torch.equal(fobs_o, final_obs))
        self.assertTrue(torch.equal(rew_o, tail[:, 0]))
        self.assertEqual(done_o.tolist(), [0, 1, 1, 2])
        self.assertTrue(info_o["from_v22_tail"])
        self.assertEqual(info_o["is_finish"].tolist(), [False, True, False, False])
        self.assertEqual(info_o["is_fail"].tolist(), [False, False, True, False])
        self.assertEqual(info_o["race_ms"].tolist(), [160, 92400, 640, 32000])

    def test_sil_buffer_and_positive_advantage_backprop(self) -> None:
        torch.manual_seed(53)
        model = build_v22_model("macro_transformer", preset="lite", use_obs_norm=False)
        opt = torch.optim.Adam(model.parameters(), lr=1e-3)
        buf = V22SelfImitationBuffer(max_episodes=2, gamma=0.9)

        obs = torch.randn(10, V22_OBS_DIM)
        act = torch.randint(0, 2, (10, V22_NUM_HEADS)).float()
        # Case A: large positive returns >> initial V(~0) -> must backprop and update weights
        rew_pos = torch.full((10,), 5.0)
        self.assertTrue(buf.add_episode(obs, act, rew_pos, score=100.0, dist_m=150.0, clean_finish=True))
        self.assertEqual(buf.num_transitions, 10)
        # Verify MC return at t=9 is 5.0 and at t=8 is 5.0 + 0.9*5.0 = 9.5
        self.assertAlmostEqual(float(buf.episodes[0].returns[9].item()), 5.0, places=5)
        self.assertAlmostEqual(float(buf.episodes[0].returns[8].item()), 9.5, places=5)

        w_before = copy.deepcopy(model.actor_head.weight.detach())
        stats_pos = run_sil_updates(
            model,
            opt,
            buf,
            sil_coef=0.5,
            sil_epochs=2,
            batch_size=10,
            device=torch.device("cpu"),
        )
        self.assertGreater(stats_pos["sil_loss"], 0.0)
        self.assertGreater(stats_pos["sil_pos_frac"], 0.5)
        self.assertFalse(torch.equal(w_before, model.actor_head.weight.detach()))

        # Case B: strongly negative returns << V -> relu(R - V) == 0 -> ZERO weight change!
        buf_neg = V22SelfImitationBuffer(max_episodes=2, gamma=0.9)
        rew_neg = torch.full((10,), -50.0)
        self.assertTrue(buf_neg.add_episode(obs, act, rew_neg, score=1.0, clean_finish=True))
        w_before_neg = copy.deepcopy(model.actor_head.weight.detach())
        stats_neg = run_sil_updates(
            model,
            opt,
            buf_neg,
            sil_coef=0.5,
            sil_epochs=2,
            batch_size=10,
            device=torch.device("cpu"),
        )
        self.assertEqual(stats_neg["sil_pos_frac"], 0.0)
        self.assertEqual(stats_neg["sil_loss"], 0.0)
        self.assertTrue(torch.equal(w_before_neg, model.actor_head.weight.detach()))

    def test_sil_strict_clean_admission_and_huber_adv_clip_guard(self) -> None:
        torch.manual_seed(61)
        obs = torch.randn(8, V22_OBS_DIM)
        act = torch.randint(0, 2, (8, V22_NUM_HEADS)).float()
        rew_crash = torch.full((8,), 10.0)

        # Default buffer (allow_pre_finish=False) MUST reject early crashed / non-clean-finish episodes!
        buf_strict = V22SelfImitationBuffer(max_episodes=4, gamma=0.998)
        self.assertFalse(buf_strict.add_episode(obs, act, rew_crash, score=500.0, dist_m=300.0, clean_finish=False))
        self.assertEqual(buf_strict.num_transitions, 0)
        self.assertTrue(buf_strict.add_episode(obs, act, rew_crash, score=9900.0, dist_m=7171.0, clean_finish=True))
        self.assertEqual(buf_strict.num_transitions, 8)

        # Opt-in allow_pre_finish=True admits pre-finish BEFORE first clean finish, then evicts & blocks crashed ones!
        buf_opt = V22SelfImitationBuffer(max_episodes=4, gamma=0.998, allow_pre_finish=True)
        self.assertTrue(buf_opt.add_episode(obs, act, rew_crash, score=100.0, dist_m=400.0, clean_finish=False))
        self.assertEqual(len(buf_opt.episodes), 1)
        self.assertTrue(buf_opt.add_episode(obs, act, rew_crash, score=9910.0, dist_m=7171.0, clean_finish=True))
        self.assertEqual(len(buf_opt.episodes), 1)
        self.assertTrue(buf_opt.episodes[0].clean_finish)
        self.assertFalse(buf_opt.add_episode(obs, act, rew_crash, score=99999.0, dist_m=600.0, clean_finish=False))

        # Extreme return gradient explosion guard: adv_pos clamped at sil_adv_clip=5.0 + SmoothL1 value loss
        model = build_v22_model("simba", preset="lite", use_obs_norm=False)
        opt = torch.optim.Adam(model.parameters(), lr=1e-4)
        buf_huge = V22SelfImitationBuffer(max_episodes=2, gamma=0.998)
        rew_huge = torch.full((8,), 100.0)  # R_0 ~ 794 (would have produced quadratic 0.5*794^2 = 315,000!)
        self.assertTrue(buf_huge.add_episode(obs, act, rew_huge, score=9900.0, clean_finish=True))
        stats = run_sil_updates(
            model,
            opt,
            buf_huge,
            sil_coef=0.05,
            sil_epochs=1,
            batch_size=8,
            sil_adv_clip=5.0,
            vf_coef=0.5,
            device=torch.device("cpu"),
        )
        self.assertLessEqual(stats["sil_mean_adv"], 5.0 + 1e-5)
        self.assertLess(stats["sil_loss"], 30.0)  # Strictly bounded & mild (no quadratic 88.7~96.3+ explosion!)
        for p in model.parameters():
            self.assertTrue(torch.isfinite(p).all().item())

    def test_evaluate_v22_actor_zero_per_step_cpu_numpy_and_strict_collision_gate(self) -> None:
        # 1. Static AST audit: ZERO `.cpu()` or `.numpy()` inside `evaluate_v22_actor`'s `for step_idx` loop!
        src = (_RL_DIR / "train_macro_ppo.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        checked_eval = False
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "evaluate_v22_actor":
                for stmt in node.body:
                    if isinstance(stmt, ast.For) and isinstance(stmt.target, ast.Name) and stmt.target.id == "step_idx":
                        checked_eval = True
                        for sub in ast.walk(stmt):
                            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                                self.assertNotIn(
                                    sub.func.attr,
                                    {"cpu", "numpy", "item"},
                                    f"Forbidden .{sub.func.attr}() inside evaluate_v22_actor loop at line {sub.lineno}",
                                )
        self.assertTrue(checked_eval)

        # CLI --allow-wall-hits default=True and --no-allow-wall-hits override
        parser = build_parser()
        self.assertTrue(parser.parse_args([]).allow_wall_hits)
        self.assertTrue(parser.parse_args(["--allow-wall-hits"]).allow_wall_hits)
        self.assertFalse(parser.parse_args(["--no-allow-wall-hits"]).allow_wall_hits)

        # 2. Runtime collision gate — Mode A: allow_wall_hits=True (default)
        #   slot 0: fastest (dp=40) with rescues=1 -> det_s set, MUST STILL BE STRICTLY REJECTED!
        #   slot 1: 2nd fastest (dp=30) with wall_hits=3, rescues=0 -> ALLOWED into clean_s & SIL!
        #   slot 2: 3rd fastest (dp=22) with wall_hits=0, rescues=0 -> also valid clean finish (slower).
        torch.manual_seed(71)
        model = build_v22_model("simba", preset="lite", use_obs_norm=False)
        env_mixed = MockV22ToggleAdapter(
            num_envs=3,
            track_length_m=200.0,
            max_ep_steps=48,
            finish_enabled=True,
            slot_dp=[40.0, 30.0, 22.0],
            slot_wall_hits=[0, 3, 0],
            slot_rescues=[1, 0, 0],
        )
        bank = V22GoExploreBank(num_buckets=20, seed=7)
        rep_allow = evaluate_v22_actor(
            model,
            env_mixed,
            eval_envs=3,
            max_steps=48,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=200.0,
            go_explore_bank=bank,
            capture_go_explore=True,
            record_sil=True,
            eval_sync_stride=16,
        )
        self.assertIsNotNone(rep_allow.det_s)
        self.assertIsNotNone(rep_allow.sampled_s)
        self.assertIsNotNone(rep_allow.clean_s)
        self.assertEqual(rep_allow.best_clean_slot, 1)
        self.assertEqual(rep_allow.best_clean_wall_hits, 3)
        self.assertGreater(rep_allow.clean_s, rep_allow.det_s)
        self.assertAlmostEqual(rep_allow.clean_s, rep_allow.sampled_s, places=5)
        self.assertEqual(rep_allow.slot_wall_hits, [0, 3, 0])
        self.assertEqual(rep_allow.slot_rescues, [1, 0, 0])

        # Verify SIL admission under allow_wall_hits=True:
        # slot 0 (rescues=1) rejected; slot 1 (wall_hits=3, rescues=0) & slot 2 (clean) admitted!
        self.assertEqual(len(rep_allow.sil_candidates), 3)
        self.assertFalse(rep_allow.sil_candidates[0][5])  # slot 0 rescues=1 -> clean_finish=False
        self.assertTrue(rep_allow.sil_candidates[1][5])   # slot 1 wall_hits=3, rescues=0 -> clean_finish=True
        self.assertTrue(rep_allow.sil_candidates[2][5])   # slot 2 wall_hits=0, rescues=0 -> clean_finish=True
        sil_buf = V22SelfImitationBuffer(max_episodes=4, gamma=0.998, allow_pre_finish=False)
        admitted = [
            sil_buf.add_episode(o, a, r, score=sc, dist_m=dm, clean_finish=cln)
            for (o, a, r, sc, dm, cln) in rep_allow.sil_candidates
        ]
        self.assertEqual(admitted, [False, True, True])
        self.assertEqual(len(sil_buf.episodes), 2)

        # 3. Runtime collision gate — Mode B: allow_wall_hits=False (strict wall_hits == 0)
        #   Same scenario: slot 0 (rescues=1) & slot 1 (wall_hits=3) MUST BOTH BE REJECTED;
        #   ONLY slot 2 (wall_hits=0, rescues=0) is accepted!
        rep_strict = evaluate_v22_actor(
            model,
            env_mixed,
            eval_envs=3,
            max_steps=48,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=200.0,
            record_sil=True,
            eval_sync_stride=16,
            allow_wall_hits=False,
        )
        self.assertIsNotNone(rep_strict.det_s)
        self.assertIsNotNone(rep_strict.sampled_s)
        self.assertIsNotNone(rep_strict.clean_s)
        self.assertEqual(rep_strict.best_clean_slot, 2)
        self.assertEqual(rep_strict.best_clean_wall_hits, 0)
        self.assertGreater(rep_strict.clean_s, rep_strict.det_s)
        self.assertGreater(rep_strict.clean_s, rep_strict.sampled_s)
        self.assertFalse(rep_strict.sil_candidates[0][5])
        self.assertFalse(rep_strict.sil_candidates[1][5])
        self.assertTrue(rep_strict.sil_candidates[2][5])

        # Under allow_wall_hits=False, when ALL slots have wall_hits > 0 or rescues > 0 -> clean_s MUST be None!
        env_all_dirty = MockV22ToggleAdapter(
            num_envs=2,
            track_length_m=200.0,
            max_ep_steps=20,
            finish_enabled=True,
            slot_wall_hits=[2, 0],
            slot_rescues=[0, 2],
        )
        rep_dirty_strict = evaluate_v22_actor(
            model,
            env_all_dirty,
            eval_envs=2,
            max_steps=20,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=200.0,
            allow_wall_hits=False,
        )
        self.assertIsNotNone(rep_dirty_strict.det_s)
        self.assertIsNone(rep_dirty_strict.clean_s)
        self.assertIsNone(rep_dirty_strict.best_clean_slot)
        self.assertIsNone(rep_dirty_strict.best_clean_wall_hits)

        # Under allow_wall_hits=True on the same env, slot 0 (wall_hits=2, rescues=0) passes while slot 1 (rescues=2) is rejected!
        rep_dirty_allow = evaluate_v22_actor(
            model,
            env_all_dirty,
            eval_envs=2,
            max_steps=20,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=200.0,
            allow_wall_hits=True,
        )
        self.assertIsNotNone(rep_dirty_allow.clean_s)
        self.assertEqual(rep_dirty_allow.best_clean_slot, 0)
        self.assertEqual(rep_dirty_allow.best_clean_wall_hits, 2)

        # Under allow_wall_hits=True, when ALL slots have rescues > 0 -> clean_s MUST STILL be None!
        env_all_rescues = MockV22ToggleAdapter(
            num_envs=2,
            track_length_m=200.0,
            max_ep_steps=20,
            finish_enabled=True,
            slot_wall_hits=[0, 1],
            slot_rescues=[1, 2],
        )
        rep_rescues = evaluate_v22_actor(
            model,
            env_all_rescues,
            eval_envs=2,
            max_steps=20,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=200.0,
            allow_wall_hits=True,
        )
        self.assertIsNotNone(rep_rescues.det_s)
        self.assertIsNone(rep_rescues.clean_s)
        self.assertIsNone(rep_rescues.best_clean_slot)
        self.assertIsNone(rep_rescues.best_clean_wall_hits)

        # When airborne_starts > 0 -> clean_s MUST STILL be None even under allow_wall_hits=True!
        env_air = MockV22ToggleAdapter(num_envs=2, track_length_m=200.0, max_ep_steps=20, finish_enabled=True)
        orig_step = env_air.step

        def _step_with_air(act_u8: torch.Tensor):
            env_air.airborne_starts += 1
            return orig_step(act_u8)

        env_air.step = _step_with_air  # type: ignore[method-assign]
        rep_air = evaluate_v22_actor(
            model,
            env_air,
            eval_envs=2,
            max_steps=20,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=200.0,
            allow_wall_hits=True,
        )
        self.assertGreater(rep_air.airborne_starts, 0)
        self.assertIsNone(rep_air.clean_s)
        self.assertIsNone(rep_air.best_clean_wall_hits)

    def test_track_length_m_resolution_and_permanent_milestones(self) -> None:
        # 1. Milestone parsing & formatting
        self.assertEqual(parse_milestone_steps("25000000,60000000,120000000"), [25_000_000, 60_000_000, 120_000_000])
        self.assertEqual(parse_milestone_steps(""), [])
        self.assertEqual(format_milestone_ckpt_name(25_000_000), "ckpt_25M.pt")
        self.assertEqual(format_milestone_ckpt_name(60_000_000), "ckpt_60M.pt")
        self.assertEqual(format_milestone_ckpt_name(120_000_000), "ckpt_120M.pt")
        self.assertEqual(format_milestone_ckpt_name(128), "ckpt_128.pt")

        # 2. Multi-lap track_length_m resolution from adapter / centerline / route_len
        class _FakeAdapter:
            def __init__(self, track_length_m: float):
                self.track_length_m = track_length_m

        self.assertAlmostEqual(_resolve_adapter_track_length_m(_FakeAdapter(7171.0)), 7171.0, places=2)

        # 3. End-to-end permanent milestone snapshot saving & resume non-overwrite protection
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "v22_milestones"
            parser = build_parser()
            base_cli = [
                "--arch", "simba",
                "--model-preset", "lite",
                "--envs", "4",
                "--eval-envs", "2",
                "--rollout-steps", "16",
                "--minibatch-size", "32",
                "--ppo-epochs", "1",
                "--eval-every", "20",
                "--eval-max-steps", "12",
                "--save-last-every-rounds", "1",
                "--no-bf16",
                "--device", "cpu",
                "--out-dir", str(out_dir),
            ]
            # Phase 1: run 2 rounds (64 -> 128 steps), crossing milestones 64 & 128
            args1 = parser.parse_args(base_cli + ["--total-steps", "128", "--milestone-steps", "64,128,192"])
            res1 = run_training(
                args1,
                train_env_factory=lambda: MockV22ToggleAdapter(num_envs=4, track_length_m=7171.0, max_ep_steps=8, seed=31),
                eval_env_factory=lambda: MockV22ToggleAdapter(num_envs=2, track_length_m=7171.0, max_ep_steps=10, seed=32),
            )
            self.assertAlmostEqual(res1["track_length_m"], 7171.0, places=1)
            ckpt_64 = out_dir / "ckpt_64.pt"
            ckpt_128 = out_dir / "ckpt_128.pt"
            ckpt_192 = out_dir / "ckpt_192.pt"
            self.assertTrue(ckpt_64.is_file())
            self.assertTrue(ckpt_128.is_file())
            self.assertFalse(ckpt_192.is_file())
            self.assertEqual(res1["saved_milestones"], [64, 128])
            bytes_64_before = ckpt_64.read_bytes()
            bytes_128_before = ckpt_128.read_bytes()

            # Phase 2: resume to 192 steps -> ckpt_64 & ckpt_128 MUST NOT be overwritten, ckpt_192 created!
            args2 = parser.parse_args(base_cli + ["--total-steps", "192", "--milestone-steps", "64,128,192", "--resume-last"])
            res2 = run_training(
                args2,
                train_env_factory=lambda: MockV22ToggleAdapter(num_envs=4, track_length_m=7171.0, max_ep_steps=8, seed=33),
                eval_env_factory=lambda: MockV22ToggleAdapter(num_envs=2, track_length_m=7171.0, max_ep_steps=10, seed=34),
            )
            self.assertTrue(ckpt_192.is_file())
            self.assertEqual(res2["saved_milestones"], [64, 128, 192])
            self.assertEqual(ckpt_64.read_bytes(), bytes_64_before)
            self.assertEqual(ckpt_128.read_bytes(), bytes_128_before)


class TestV22EndToEndMockTraining(unittest.TestCase):
    def test_e2e_2round_macro_transformer_with_go_explore_sil_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "v22_macro_e2e"
            parser = build_parser()
            args = parser.parse_args(
                [
                    "--arch", "macro_transformer",
                    "--model-preset", "lite",
                    "--track", "village_R01",
                    "--kart", "1636",
                    "--seed", "2201",
                    "--envs", "8",
                    "--eval-envs", "4",
                    "--rollout-steps", "16",
                    "--minibatch-size", "32",
                    "--ppo-epochs", "2",
                    "--total-steps", "256",  # exactly 2 rounds (8*16 = 128 steps/round)
                    "--key-mode", "toggle",
                    "--env-backend", "triton",
                    "--pure-time-reward",
                    "--go-explore-frac", "0.25",
                    "--sil-coef", "0.1",
                    "--sil-epochs", "1",
                    "--sil-batch-size", "16",
                    "--eval-every", "1",
                    "--eval-max-steps", "20",
                    "--save-last-every-rounds", "1",
                    "--no-bf16",
                    "--device", "cpu",
                    "--out-dir", str(out_dir),
                ]
            )
            train_env = MockV22ToggleAdapter(num_envs=8, key_mode="toggle", track_length_m=200.0, max_ep_steps=7, seed=1)
            eval_env = MockV22ToggleAdapter(
                num_envs=4,
                key_mode="toggle",
                track_length_m=200.0,
                max_ep_steps=18,
                finish_enabled=True,
                faster_slot1=True,
                seed=2,
            )

            res = run_training(
                args,
                train_env_factory=lambda: train_env,
                eval_env_factory=lambda: eval_env,
            )

            self.assertEqual(res["rounds_completed"], 2)
            self.assertEqual(res["global_step"], 256)
            self.assertGreater(res["peak_dist_m"], 190.0)
            # 3-way PB decoupled: slot 1 finished faster than deterministic slot 0
            self.assertIsNotNone(res["best_det_s"])
            self.assertIsNotNone(res["best_sampled_s"])
            self.assertIsNotNone(res["best_clean_s"])
            self.assertLess(res["best_sampled_s"], res["best_det_s"])
            self.assertAlmostEqual(res["best_clean_s"], res["best_sampled_s"], places=4)

            # Go-Explore captured snapshots in round 1 and applied resets in round 2!
            self.assertGreater(res["go_explore_buckets"], 0)
            self.assertGreater(train_env.restore_calls, 0)
            # SIL populated from own eval rollouts
            self.assertGreater(res["sil_transitions"], 0)

            # Checkpoints and progress.csv exist and parse cleanly through training_gate!
            self.assertTrue(Path(res["last_ckpt"]).is_file())
            self.assertTrue(Path(res["best_ckpt"]).is_file())
            csv_path = Path(res["progress_csv"])
            self.assertTrue(csv_path.is_file())
            parsed = training_gate.parse_v22_progress_csv(csv_path, milestones=(128, 256))
            self.assertEqual(parsed["rows"], 2)
            self.assertEqual(parsed["final_steps"], 256)
            self.assertEqual(parsed["airborne_starts"], 0)
            self.assertIsNotNone(parsed["effective_sps"])
            self.assertGreater(parsed["effective_sps"], 0.0)
            self.assertIsNotNone(parsed["det_dist_m_at"]["128"])
            self.assertIsNotNone(parsed["det_dist_m_at"]["256"])

            # Verify canonical strict=True 8ms fingering JSON + grounded audit
            self.assertGreaterEqual(len(res["exported_jsons"]), 1)
            exported_path = Path(res["exported_jsons"][0])
            self.assertTrue(exported_path.is_file())
            self.assertTrue(exported_path.with_suffix(".meta.json").is_file())
            summary = training_gate.read_fingering_summary(exported_path)
            self.assertEqual(summary["tick_ms"], 8)
            self.assertTrue(summary["has_states"])
            self.assertGreater(summary["ticks"], 0)
            meta = json.loads(exported_path.with_suffix(".meta.json").read_text(encoding="utf-8"))
            audit = training_gate.audit_airborne_boost_starts(export_meta=meta, require_explicit_metric=True)
            self.assertTrue(audit["passed"])
            self.assertEqual(audit["airborne_starts"], 0)

    def test_e2e_simba_ablation_and_resume_last(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "v22_simba_resume"
            parser = build_parser()
            common_cli = [
                "--arch", "simba",
                "--model-preset", "lite",
                "--envs", "6",
                "--eval-envs", "2",
                "--rollout-steps", "12",
                "--minibatch-size", "24",
                "--ppo-epochs", "1",
                "--total-steps", "200",
                "--max-rounds", "1",
                "--key-mode", "direct",
                "--env-backend", "triton",
                "--no-pure-time-reward",
                "--eval-every", "1",
                "--eval-max-steps", "15",
                "--save-last-every-rounds", "1",
                "--no-bf16",
                "--device", "cpu",
                "--out-dir", str(out_dir),
            ]
            args1 = parser.parse_args(common_cli)
            res1 = run_training(
                args1,
                train_env_factory=lambda: MockV22ToggleAdapter(num_envs=6, key_mode="direct", max_ep_steps=8, seed=10),
                eval_env_factory=lambda: MockV22ToggleAdapter(num_envs=2, key_mode="direct", max_ep_steps=12, seed=11),
            )
            self.assertEqual(res1["final_round"], 1)
            self.assertEqual(res1["global_step"], 72)

            # Resume for round 2 using --resume-last
            args2 = parser.parse_args(common_cli + ["--resume-last"])
            res2 = run_training(
                args2,
                train_env_factory=lambda: MockV22ToggleAdapter(num_envs=6, key_mode="direct", max_ep_steps=8, seed=12),
                eval_env_factory=lambda: MockV22ToggleAdapter(num_envs=2, key_mode="direct", max_ep_steps=12, seed=13),
            )
            self.assertEqual(res2["final_round"], 2)
            self.assertEqual(res2["global_step"], 144)
            parsed = training_gate.parse_v22_progress_csv(Path(res2["progress_csv"]), milestones=(72, 144))
            self.assertEqual(parsed["rows"], 2)
            self.assertEqual(parsed["final_steps"], 144)

    def test_export_8ms_fingering_json_toggle_and_sboost_encoding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "probe_toggle_8ms.json"
            # Step 0: toggle L+R ON + SBoost_tap=1
            # Step 1: hold L+R (toggle 0,0) + Nitro=1
            # Step 2: toggle R OFF (0,1,0) + Exceed=1
            actions = np.array(
                [
                    [1, 1, 0, 0, 0, 1],
                    [0, 0, 0, 1, 0, 0],
                    [0, 1, 0, 0, 1, 0],
                ],
                dtype=np.uint8,
            )
            meta = export_v22_8ms_fingering_json(
                out_json,
                actions_6head=actions,
                track="village_R01",
                kart=1636,
                key_mode="toggle",
                race_ms=48,
                finished=True,
                airborne_starts=0,
            )
            self.assertEqual(meta["num_8ms_ticks"], 6)
            data = json.loads(out_json.read_text(encoding="utf-8"))
            ticks = data["ticks"]
            # Step 0 -> ticks 0,1: L=1, R=1; tick 0 up=2 (SBoost_tap), tick 1 up=1
            self.assertEqual((ticks[0]["left"], ticks[0]["right"], ticks[0]["up"]), (1, 1, 2))
            self.assertEqual((ticks[1]["left"], ticks[1]["right"], ticks[1]["up"]), (1, 1, 1))
            # Step 1 -> ticks 2,3: L=1, R=1 still held; tick 2 item=1, tick 3 item=0
            self.assertEqual((ticks[2]["left"], ticks[2]["right"], ticks[2]["item"]), (1, 1, 1))
            self.assertEqual((ticks[3]["left"], ticks[3]["right"], ticks[3]["item"]), (1, 1, 0))
            # Step 2 -> ticks 4,5: L=1, R=0 toggled off; tick 4 exceed=1
            self.assertEqual((ticks[4]["left"], ticks[4]["right"], ticks[4]["exceed"]), (1, 0, 1))
            self.assertEqual((ticks[5]["left"], ticks[5]["right"], ticks[5]["exceed"]), (1, 0, 0))
            self.assertEqual(len(PROGRESS_CSV_COLUMNS), 60)
            self.assertEqual(PROGRESS_CSV_COLUMNS[48], "ckpt_s")
            self.assertEqual(
                PROGRESS_CSV_COLUMNS[49:],
                (
                    "eval_wall_kmh",
                    "eval_boost_pct",
                    "eval_any_boost_pct",
                    "eval_dual_pct",
                    "eval_mini_pct",
                    "ps2_frac",
                    "one_drift_ps2_frac",
                    "hi_spd_315_frac",
                    "eval_top_kmh",
                    "eval_avg_kmh",
                    "eval_path_ratio",
                ),
            )

    def test_e2e_allow_wall_hits_pb_export_metadata_and_no_allow_wall_hits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parser = build_parser()
            # Mode 1: default --allow-wall-hits allows faster wall_hits=2 slot into clean_s, SIL, and PB JSON metadata/v22_audit
            out_allow = Path(tmp) / "v22_wall_allow"
            args_allow = parser.parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--envs", "4",
                    "--eval-envs", "3",
                    "--rollout-steps", "8",
                    "--minibatch-size", "16",
                    "--ppo-epochs", "1",
                    "--total-steps", "32",
                    "--sil-coef", "0.05",
                    "--sil-epochs", "1",
                    "--sil-batch-size", "8",
                    "--eval-every", "1",
                    "--eval-max-steps", "20",
                    "--no-bf16",
                    "--device", "cpu",
                    "--out-dir", str(out_allow),
                ]
            )
            self.assertTrue(args_allow.allow_wall_hits)
            res_allow = run_training(
                args_allow,
                train_env_factory=lambda: MockV22ToggleAdapter(num_envs=4, track_length_m=200.0, max_ep_steps=8, seed=91),
                eval_env_factory=lambda: MockV22ToggleAdapter(
                    num_envs=3,
                    track_length_m=200.0,
                    max_ep_steps=20,
                    finish_enabled=True,
                    slot_dp=[35.0, 28.0, 22.0],
                    slot_wall_hits=[2, 0, 0],
                    slot_rescues=[0, 1, 0],
                    seed=92,
                ),
            )
            self.assertIsNotNone(res_allow["best_clean_s"])
            self.assertEqual(res_allow["best_clean_wall_hits"], 2)
            self.assertGreater(res_allow["sil_transitions"], 0)
            self.assertGreaterEqual(len(res_allow["exported_jsons"]), 1)
            pb_json_path = next(
                Path(path) for path in res_allow["exported_jsons"]
                if "_zero_wall_" not in Path(path).name
            )
            pb_doc = json.loads(pb_json_path.read_text(encoding="utf-8"))
            pb_meta = json.loads(pb_json_path.with_suffix(".meta.json").read_text(encoding="utf-8"))
            self.assertEqual(pb_doc["metadata"]["best_clean_wall_hits"], 2)
            self.assertEqual(pb_doc["race"]["v22_audit"]["best_clean_wall_hits"], 2)
            self.assertEqual(pb_doc["race"]["v22_audit"]["wall_hits"], 2)
            self.assertTrue(pb_doc["race"]["v22_audit"]["allow_wall_hits"])
            self.assertEqual(pb_meta["best_clean_wall_hits"], 2)
            self.assertEqual(pb_meta["v22_audit"]["best_clean_wall_hits"], 2)

            # Mode 2: --no-allow-wall-hits rejects slot 0 (wall_hits=2) & slot 1 (rescues=1), picks slot 2 (wall_hits=0)
            out_strict = Path(tmp) / "v22_wall_strict"
            args_strict = parser.parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--envs", "4",
                    "--eval-envs", "3",
                    "--rollout-steps", "8",
                    "--minibatch-size", "16",
                    "--ppo-epochs", "1",
                    "--total-steps", "32",
                    "--eval-every", "1",
                    "--eval-max-steps", "20",
                    "--no-allow-wall-hits",
                    "--no-bf16",
                    "--device", "cpu",
                    "--out-dir", str(out_strict),
                ]
            )
            self.assertFalse(args_strict.allow_wall_hits)
            res_strict = run_training(
                args_strict,
                train_env_factory=lambda: MockV22ToggleAdapter(num_envs=4, track_length_m=200.0, max_ep_steps=8, seed=91),
                eval_env_factory=lambda: MockV22ToggleAdapter(
                    num_envs=3,
                    track_length_m=200.0,
                    max_ep_steps=20,
                    finish_enabled=True,
                    slot_dp=[35.0, 28.0, 22.0],
                    slot_wall_hits=[2, 0, 0],
                    slot_rescues=[0, 1, 0],
                    seed=92,
                ),
            )
            self.assertIsNotNone(res_strict["best_clean_s"])
            self.assertEqual(res_strict["best_clean_wall_hits"], 0)
            self.assertGreater(res_strict["best_clean_s"], res_allow["best_clean_s"])
            pb_strict_path = Path(res_strict["exported_jsons"][0])
            pb_strict_doc = json.loads(pb_strict_path.read_text(encoding="utf-8"))
            self.assertEqual(pb_strict_doc["race"]["v22_audit"]["best_clean_wall_hits"], 0)
            self.assertFalse(pb_strict_doc["race"]["v22_audit"]["allow_wall_hits"])

    def test_v22_2_heavy_wall_slam_sil_gate_pb_metadata_and_real_adapter_e2e(self) -> None:
        """V22.2: light rub (-7 km/h) enters SIL w/ 0 penalty; heavy slam (-169 km/h) incurs -3.60 & is rejected by SIL."""
        import contextlib
        import io

        parser = build_parser()
        args_def = parser.parse_args([])
        self.assertAlmostEqual(args_def.heavy_wall_slam_kmh, 25.0, places=6)
        self.assertAlmostEqual(args_def.heavy_wall_slam_coef, 2.5, places=6)
        self.assertEqual(args_def.sil_max_heavy_slams, 0)

        args_ovr = parser.parse_args(
            ["--heavy-wall-slam-kmh", "30.0", "--heavy-wall-slam-coef", "4.0", "--sil-max-heavy-slams", "1"]
        )
        self.assertAlmostEqual(args_ovr.heavy_wall_slam_kmh, 30.0, places=6)
        self.assertAlmostEqual(args_ovr.heavy_wall_slam_coef, 4.0, places=6)
        self.assertEqual(args_ovr.sil_max_heavy_slams, 1)

        # 1. evaluate_v22_actor SIL gate:
        #    slot 0: fast heavy slam (wall_hits=2, heavy_slams=1, rescues=0) -> REJECTED from SIL!
        #    slot 1: light rub (wall_hits=3, heavy_slams=0, rescues=0) -> ADMITTED into SIL!
        #    slot 2: clean (wall_hits=0, heavy_slams=0, rescues=0) -> ADMITTED into SIL!
        torch.manual_seed(83)
        model = build_v22_model("simba", preset="lite", use_obs_norm=False)
        env_slam = MockV22ToggleAdapter(
            num_envs=3,
            track_length_m=200.0,
            max_ep_steps=20,
            finish_enabled=True,
            slot_dp=[40.0, 30.0, 22.0],
            slot_wall_hits=[2, 3, 0],
            slot_heavy_wall_slams=[1, 0, 0],
            slot_rescues=[0, 0, 0],
        )
        rep = evaluate_v22_actor(
            model,
            env_slam,
            eval_envs=3,
            max_steps=20,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=200.0,
            record_sil=True,
            allow_wall_hits=True,
            sil_max_heavy_slams=0,
        )
        self.assertEqual(rep.slot_wall_hits, [2, 3, 0])
        self.assertEqual(rep.slot_heavy_wall_slams, [1, 0, 0])
        # A heavy-slam slot is not a clean PB candidate even when wall contact is enabled.
        self.assertEqual(rep.best_clean_slot, 1)
        self.assertEqual(rep.best_clean_heavy_slams, 0)
        # Only slot 1 (light rub) and slot 2 (clean) pass into sil_candidates; slot 0 (heavy slam) is strictly excluded!
        self.assertEqual(len(rep.sil_candidates), 2)
        self.assertTrue(all(c[5] for c in rep.sil_candidates))
        sil_buf = V22SelfImitationBuffer(max_episodes=4, gamma=0.998, allow_pre_finish=True)
        admitted = [
            sil_buf.add_episode(o, a, r, score=sc, dist_m=dm, clean_finish=cln)
            for (o, a, r, sc, dm, cln) in rep.sil_candidates
        ]
        self.assertEqual(admitted, [True, True])
        self.assertEqual(len(sil_buf.episodes), 2)

        # With sil_max_heavy_slams=1, slot 0 IS admitted too
        rep_relaxed = evaluate_v22_actor(
            model,
            env_slam,
            eval_envs=3,
            max_steps=20,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=200.0,
            record_sil=True,
            allow_wall_hits=True,
            sil_max_heavy_slams=1,
        )
        self.assertEqual(len(rep_relaxed.sil_candidates), 3)
        # The relaxed limit keeps the heavy-slam trajectory as a candidate, but does not relabel
        # it as a clean finish or let it compete with clean PB eligibility.
        self.assertEqual([c[5] for c in rep_relaxed.sil_candidates], [False, True, True])

        # 2. Real V22ToggleEnvAdapter + evaluate_v22_actor pure-CPU integration:
        #    slot 0: -169 km/h heavy slam -> -3.60 penalty, heavy_slams==1, REJECTED by SIL!
        #    slot 1: -7 km/h light rub -> 0.0 penalty, wall_hits==1, heavy_slams==0, ADMITTED by SIL!
        from bench.gpu.m4.test_macro_obs_contract import _MockV22VecEnv
        from bench.gpu.m4.macro_toggle_adapter import V22ToggleEnvAdapter

        vec = _MockV22VecEnv(B=2, auto_reset=False, max_steps=10)
        real_adapter = V22ToggleEnvAdapter(
            vec,
            auto_reset=False,
            pure_time_reward=True,
            heavy_wall_slam_kmh=25.0,
            heavy_wall_slam_coef=2.5,
        )
        orig_reset = real_adapter.reset

        def _reset_with_speed(force_official: bool | None = None) -> torch.Tensor:
            o = orig_reset(force_official=force_official)
            vec.live_device.n_pack[57, :] = 250.0
            vec.force_speed_kmh_on_subtick.clear()
            vec.force_wall_on_subtick.clear()
            vec.force_finish_on_subtick.clear()
            vec._call_counter = 0
            # Decision step 0 (calls 0 & 1): slot 0 hits -169 km/h slam; slot 1 hits -7 km/h light rub
            vec.force_wall_on_subtick.add((0, 0))
            vec.force_speed_kmh_on_subtick[(0, 0)] = 81.0
            vec.force_speed_kmh_on_subtick[(0, 1)] = 81.0
            vec.force_wall_on_subtick.add((1, 0))
            vec.force_speed_kmh_on_subtick[(1, 0)] = 243.0
            vec.force_speed_kmh_on_subtick[(1, 1)] = 243.0
            # Both finish cleanly on decision step 1 (call 2)
            vec.force_finish_on_subtick[(0, 2)] = 1
            vec.force_finish_on_subtick[(1, 2)] = 1
            return o

        real_adapter.reset = _reset_with_speed  # type: ignore[method-assign]
        rep_real = evaluate_v22_actor(
            model,
            real_adapter,
            eval_envs=2,
            max_steps=6,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=real_adapter.track_length_m,
            record_sil=True,
            allow_wall_hits=True,
            sil_max_heavy_slams=0,
        )
        self.assertEqual(rep_real.slot_wall_hits, [1, 1])
        self.assertEqual(rep_real.slot_heavy_wall_slams, [1, 0])
        # Only slot 1 (-7 km/h light rub) enters sil_candidates; slot 0 (-169 km/h heavy slam) is rejected!
        self.assertEqual(len(rep_real.sil_candidates), 1)
        self.assertTrue(rep_real.sil_candidates[0][5])

        # 3. End-to-end run_training logs startup header, [V22-PB] heavy_slams, PB JSON metadata/v22_audit, and rejects heavy slam from SIL
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "v22_heavy_slam_e2e"
            args_e2e = parser.parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--envs", "4",
                    "--eval-envs", "2",
                    "--rollout-steps", "8",
                    "--minibatch-size", "16",
                    "--ppo-epochs", "1",
                    "--total-steps", "32",
                    "--sil-coef", "0.05",
                    "--sil-epochs", "1",
                    "--sil-batch-size", "8",
                    "--eval-every", "1",
                    "--eval-max-steps", "20",
                    "--heavy-wall-slam-kmh", "25.0",
                    "--heavy-wall-slam-coef", "2.5",
                    "--sil-max-heavy-slams", "0",
                    "--no-bf16",
                    "--device", "cpu",
                    "--out-dir", str(out_dir),
                ]
            )
            buf_out = io.StringIO()
            with contextlib.redirect_stdout(buf_out):
                res_e2e = run_training(
                    args_e2e,
                    train_env_factory=lambda: MockV22ToggleAdapter(num_envs=4, track_length_m=200.0, max_ep_steps=8, seed=95),
                    eval_env_factory=lambda: MockV22ToggleAdapter(
                        num_envs=2,
                        track_length_m=200.0,
                        max_ep_steps=20,
                        finish_enabled=True,
                        slot_dp=[35.0, 25.0],
                        slot_wall_hits=[2, 1],
                    slot_heavy_wall_slams=[1, 0],  # Heavy slot is excluded; the light-rub slot remains a clean PB/SIL candidate.
                        slot_rescues=[0, 0],
                        seed=96,
                    ),
                )
            stdout_txt = buf_out.getvalue()
            self.assertIn("heavy_slam_kmh=25 heavy_slam_coef=2.5", stdout_txt)
            self.assertIn("sil_max_heavy_slams=0", stdout_txt)
            self.assertIn("[V22-PB]", stdout_txt)
            self.assertIn("wall=1 heavy_slams=0", stdout_txt)
            self.assertEqual(res_e2e["best_clean_heavy_slams"], 0)
            self.assertGreater(res_e2e["sil_transitions"], 0)
            pb_path = Path(next(path for path in res_e2e["exported_jsons"] if "_zero_wall_" not in Path(path).name))
            pb_doc = json.loads(pb_path.read_text(encoding="utf-8"))
            pb_meta = json.loads(pb_path.with_suffix(".meta.json").read_text(encoding="utf-8"))
            self.assertEqual(pb_doc["metadata"]["heavy_slams"], 0)
            self.assertEqual(pb_doc["metadata"]["best_clean_heavy_slams"], 0)
            self.assertEqual(pb_doc["race"]["v22_audit"]["heavy_slams"], 0)
            self.assertEqual(pb_doc["race"]["v22_audit"]["best_clean_heavy_slams"], 0)
            self.assertEqual(pb_meta["heavy_slams"], 0)
            self.assertEqual(pb_meta["best_clean_heavy_slams"], 0)
            self.assertEqual(pb_meta["v22_audit"]["heavy_slams"], 0)

    def test_v22_4_weak_spots_dynamic_weighting_floor_and_decay(self) -> None:
        """V22.4: WeakSpots biases Go-Explore 1-2 buckets ahead of high-loss buckets with 15% uniform floor & halving decay."""
        parser = build_parser()
        self.assertTrue(parser.parse_args([]).go_explore_weak_weight)
        self.assertTrue(parser.parse_args(["--go-explore-weak-weight"]).go_explore_weak_weight)
        self.assertFalse(parser.parse_args(["--no-go-explore-weak-weight"]).go_explore_weak_weight)

        bank = V22GoExploreBank(num_buckets=20, min_progress=0.05, max_progress=0.92, seed=2241)
        self.assertAlmostEqual(bank.KMH_PER_SECOND_LOST, 110.0, places=6)
        self.assertAlmostEqual(bank.FAILURE_SECONDS, 3.0, places=6)
        self.assertAlmostEqual(bank.RESCUE_SECONDS, 2.0, places=6)
        self.assertAlmostEqual(bank.PRIOR_VISITS, 4.0, places=6)
        self.assertEqual(bank.HALVE_EVERY_VISITS, 4096)
        self.assertAlmostEqual(bank.FLOOR_SHARE, 0.15, places=6)

        # Populate all 20 buckets with synthetic snapshots
        for b in range(20):
            p_mid = bank.min_progress + (b + 0.5) / 20.0 * (bank.max_progress - bank.min_progress)
            self.assertTrue(
                bank.maybe_record(
                    progress_frac=p_mid,
                    dist_m=p_mid * 7171.0,
                    score=100.0 + b,
                    snapshot={"bucket": b},
                    step_idx=b,
                )
            )
        self.assertEqual(bank.num_populated, 20)

        # Before any loss data: strictly uniform & empty weak_summary
        probs_init = bank.bucket_sampling_probs(weak_weighted=True)
        self.assertTrue(np.allclose(probs_init, np.full((20,), 1.0 / 20.0), atol=1e-9))
        self.assertEqual(bank.weak_summary(top=3), "")

        # Inject severe weakness at bucket 12 (score = 30 / (10 + 4) = 2.142857) and bucket 15 (score = 11.8 / (6 + 4) = 1.18)
        visits = np.zeros((20,), dtype=np.float64)
        losses = np.zeros((20,), dtype=np.float64)
        visits[12] = 10.0
        losses[12] = 30.0
        visits[15] = 6.0
        losses[15] = 11.8
        bank.record_rollout_weakness(visits, losses)

        self.assertEqual(bank.weak_summary(top=2), "b12:2.14,b15:1.18")
        probs_w = bank.bucket_sampling_probs(weak_weighted=True)
        self.assertAlmostEqual(float(probs_w.sum()), 1.0, places=9)

        # Buckets 10 & 11 (1-2 ahead of b12) get highest weight; buckets 13 & 14 (1-2 ahead of b15) next;
        # all other 16 buckets retain exact 15% uniform floor (0.15 / 20 = 0.0075 each)!
        expected_floor = 0.15 / 20.0
        for b in range(20):
            self.assertGreaterEqual(float(probs_w[b]), expected_floor - 1e-12)
        non_ahead = [b for b in range(20) if b not in (10, 11, 13, 14)]
        for b in non_ahead:
            self.assertAlmostEqual(float(probs_w[b]), expected_floor, places=9)
        self.assertAlmostEqual(float(probs_w[10]), float(probs_w[11]), places=9)
        self.assertAlmostEqual(float(probs_w[13]), float(probs_w[14]), places=9)
        self.assertGreater(float(probs_w[10]), float(probs_w[13]))
        self.assertGreater(float(probs_w[10] + probs_w[11] + probs_w[13] + probs_w[14]), 0.87)

        # Empirical apply_to_env sampling confirms strong bias toward 1-2 buckets ahead + floor coverage
        counts_w = np.zeros((20,), dtype=np.int64)
        counts_u = np.zeros((20,), dtype=np.int64)

        class _CountingAdapter:
            def __init__(self, counter: np.ndarray) -> None:
                self.counter = counter

            def restore_go_explore_snapshot(self, snap: dict[str, int], *, dst_indices: list[int]) -> None:
                self.counter[int(snap["bucket"])] += len(dst_indices)

        for _ in range(20):
            bank.apply_to_env(_CountingAdapter(counts_w), num_envs=201, go_explore_frac=1.0, protect_prefix_envs=1, weak_weighted=True)
            bank.apply_to_env(_CountingAdapter(counts_u), num_envs=201, go_explore_frac=1.0, protect_prefix_envs=1, weak_weighted=False)

        ahead_share_w = float(counts_w[[10, 11, 13, 14]].sum()) / float(counts_w.sum())
        non_ahead_share_w = float(counts_w[non_ahead].sum()) / float(counts_w.sum())
        ahead_share_u = float(counts_u[[10, 11, 13, 14]].sum()) / float(counts_u.sum())
        self.assertGreater(ahead_share_w, 0.80)
        self.assertGreater(non_ahead_share_w, 0.08)  # 15% * (16/20) = 12% expected
        self.assertTrue(all(counts_w[b] > 0 for b in non_ahead))
        self.assertLess(abs(ahead_share_u - 0.20), 0.04)  # uniform 4/20 = 20%

        # Exponential decay every HALVE_EVERY_VISITS (4096) visits fades old trouble cleanly
        score_b12_before = bank.bucket_score(12)
        clean_visits = np.zeros((20,), dtype=np.float64)
        clean_visits[0] = 4096.0
        bank.record_rollout_weakness(clean_visits, np.zeros((20,), dtype=np.float64))
        self.assertAlmostEqual(float(bank.bucket_loss[12]), 15.0, places=6)
        self.assertAlmostEqual(float(bank.bucket_visits[12]), 5.0, places=6)
        self.assertLess(bank.bucket_score(12), score_b12_before)
        self.assertAlmostEqual(bank.bucket_score(12), 15.0 / (5.0 + 4.0), places=6)

    def test_v22_4_online_gpu_driving_telemetry_exact_metrics_and_ast_zero_sync(self) -> None:
        """V22.4: evaluate_v22_actor computes exact 7 driving telemetry metrics on-device with zero per-step sync."""
        # 1. Static AST audit: ZERO .cpu()/.numpy()/.item()/.tolist() inside rollout inner loop (`for t in range(rollout_steps)`)
        #    AND zero .cpu()/.numpy()/.item() inside evaluate_v22_actor loop (`for step_idx`).
        src = (_RL_DIR / "train_macro_ppo.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        checked_eval = False
        checked_rollout = False
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "evaluate_v22_actor":
                for stmt in node.body:
                    if isinstance(stmt, ast.For) and isinstance(stmt.target, ast.Name) and stmt.target.id == "step_idx":
                        checked_eval = True
                        for sub in ast.walk(stmt):
                            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                                self.assertNotIn(
                                    sub.func.attr,
                                    {"cpu", "numpy", "item"},
                                    f"Forbidden .{sub.func.attr}() in evaluate_v22_actor at line {sub.lineno}",
                                )
            if isinstance(node, ast.FunctionDef) and node.name == "run_training":
                for sub_node in ast.walk(node):
                    if (
                        isinstance(sub_node, ast.For)
                        and isinstance(sub_node.target, ast.Name)
                        and sub_node.target.id == "t"
                        and isinstance(sub_node.iter, ast.Call)
                        and isinstance(sub_node.iter.func, ast.Name)
                        and sub_node.iter.func.id == "range"
                        and len(sub_node.iter.args) == 1
                        and isinstance(sub_node.iter.args[0], ast.Name)
                        and sub_node.iter.args[0].id == "rollout_steps"
                    ):
                        checked_rollout = True
                        for sub in ast.walk(sub_node):
                            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                                self.assertNotIn(
                                    sub.func.attr,
                                    {"cpu", "numpy", "item", "tolist"},
                                    f"Forbidden .{sub.func.attr}() in rollout loop at line {sub.lineno}",
                                )
        self.assertTrue(checked_eval)
        self.assertTrue(checked_rollout)

        # 2. Exact analytical telemetry verification on a 2-slot adapter:
        #    slot 0: slower (dp=0.5 m/step, does not finish in 8 steps), constant 100 km/h, ps=0, wall_drop=5.0/step
        #    slot 1: finishes cleanly in exactly 8 steps (dp=1.0 m/step, track_length_m=8.0):
        #      speeds = [180, 216, 252, 288, 288, 252, 216, 180] -> top=288.0, avg=234.0
        #      ps     = [10, 10, 3, 4, 2, 2, 0, 0] -> boost(3,4,10)=4/8=50%, dual(10)=2/8=25%, mini(2)=2/8=25%
        #      wall   = [0, 12.5, 0, 0, 37.5, 0, 0, 0] -> wall_kmh = 50.0
        #      dist   = sum(s/3.6 * 0.016) = 8 * (234/3.6) * 0.016 = 8.32 m; prog=8.0 m -> path_ratio = 1.04
        class _TelemMockAdapter(MockV22ToggleAdapter):
            def __init__(self, *, finish_enabled: bool = True) -> None:
                super().__init__(
                    num_envs=2,
                    track_length_m=8.0,
                    max_ep_steps=10,
                    finish_enabled=finish_enabled,
                    slot_dp=[0.5, 1.0],
                    seed=123,
                )
                self._step_i = 0
                self._s1_spd = [180.0, 216.0, 252.0, 288.0, 288.0, 252.0, 216.0, 180.0]
                self._s1_ps = [10, 10, 3, 4, 2, 2, 0, 0]
                self._s1_wd = [0.0, 5.0, 0.0, 0.0, 5.0, 0.0, 0.0, 0.0]
                self.last_wall_drop_kmh = torch.zeros((2,), dtype=torch.float32)
                self.last_speed_kmh = torch.zeros((2,), dtype=torch.float32)
                self.last_physics_state = torch.zeros((2,), dtype=torch.int32)
                self.last_step_rescued = torch.zeros((2,), dtype=torch.int32)

            def reset(self) -> torch.Tensor:
                self._step_i = 0
                self.last_wall_drop_kmh.zero_()
                self.last_speed_kmh.zero_()
                self.last_physics_state.zero_()
                self.last_step_rescued.zero_()
                return super().reset()

            def get_step_telemetry(self) -> dict[str, torch.Tensor]:
                return {
                    "wall_drop_kmh": self.last_wall_drop_kmh,
                    "speed_kmh": self.last_speed_kmh,
                    "physics_state": self.last_physics_state,
                    "step_rescued": self.last_step_rescued,
                }

            def step(self, actions_u8: torch.Tensor):
                # Force zero action speed bonus so dp stays strictly [0.5, 1.0]
                out = super().step(torch.zeros_like(actions_u8))
                idx = min(self._step_i, len(self._s1_spd) - 1)
                self.last_wall_drop_kmh = torch.tensor([5.0, self._s1_wd[idx]], dtype=torch.float32)
                self.last_speed_kmh = torch.tensor([108.0, self._s1_spd[idx]], dtype=torch.float32)
                self.last_physics_state = torch.tensor([3, self._s1_ps[idx]], dtype=torch.int32)
                self.last_step_rescued = torch.zeros((2,), dtype=torch.int32)
                self._step_i += 1
                return out

        torch.manual_seed(224)
        model = build_v22_model("simba", preset="lite", use_obs_norm=False)
        rep_clean = evaluate_v22_actor(
            model,
            _TelemMockAdapter(finish_enabled=True),
            eval_envs=2,
            max_steps=8,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=8.0,
            allow_wall_hits=True,
        )
        self.assertEqual(rep_clean.best_clean_slot, 1)
        self.assertAlmostEqual(rep_clean.eval_wall_kmh, 10.0, places=4)
        self.assertAlmostEqual(rep_clean.eval_boost_pct, 50.0, places=4)
        self.assertAlmostEqual(rep_clean.eval_dual_pct, 25.0, places=4)
        self.assertAlmostEqual(rep_clean.eval_mini_pct, 25.0, places=4)
        self.assertAlmostEqual(rep_clean.eval_top_kmh, 288.0, places=4)
        self.assertAlmostEqual(rep_clean.eval_avg_kmh, 234.0, places=4)
        self.assertAlmostEqual(rep_clean.eval_path_ratio, 1.04, places=4)

        # Fallback to slot 0 when no slot finishes cleanly
        rep_dnf = evaluate_v22_actor(
            model,
            _TelemMockAdapter(finish_enabled=False),
            eval_envs=2,
            max_steps=8,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=8.0,
            allow_wall_hits=True,
        )
        self.assertIsNone(rep_dnf.best_clean_slot)
        self.assertAlmostEqual(rep_dnf.eval_wall_kmh, 40.0, places=4)
        self.assertAlmostEqual(rep_dnf.eval_boost_pct, 100.0, places=4)
        self.assertAlmostEqual(rep_dnf.eval_dual_pct, 0.0, places=4)
        self.assertAlmostEqual(rep_dnf.eval_mini_pct, 0.0, places=4)
        self.assertAlmostEqual(rep_dnf.eval_top_kmh, 108.0, places=4)
        self.assertAlmostEqual(rep_dnf.eval_avg_kmh, 108.0, places=4)
        # slot 0: 8 steps * (108/3.6)*0.016 = 3.84m over 4.0m progress -> path_ratio = 0.96
        self.assertAlmostEqual(rep_dnf.eval_path_ratio, 0.96, places=4)

    def test_progress_csv_legacy_header_upgrade_and_resume_compat(self) -> None:
        """append_progress_csv preserves legacy columns and adds the current telemetry schema."""
        import contextlib
        import csv
        import io

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "progress.csv"
            legacy_cols = list(PROGRESS_CSV_COLUMNS[:49])
            self.assertEqual(len(legacy_cols), 49)
            self.assertEqual(legacy_cols[-1], "ckpt_s")

            # Write authentic V22.3 49-column progress.csv with 2 historical rows
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=legacy_cols, lineterminator="\n")
                w.writeheader()
                w.writerow({
                    "round": 1, "steps": 262144, "wall_s": 10.0, "effective_sps": 26214,
                    "arch": "macro_transformer", "det_dist_m": 1200.5, "peak_dist_m": 1200.5,
                    "best_clean_s": 98.5, "airborne_starts": 0, "ckpt_s": 0.02,
                })
                w.writerow({
                    "round": 2, "steps": 524288, "wall_s": 20.0, "effective_sps": 26214,
                    "arch": "macro_transformer", "det_dist_m": 2400.0, "peak_dist_m": 2400.0,
                    "best_clean_s": 96.2, "airborne_starts": 0, "ckpt_s": 0.03,
                })

            new_columns = PROGRESS_CSV_COLUMNS[len(legacy_cols):]
            column_index = {name: PROGRESS_CSV_COLUMNS.index(name) for name in new_columns}
            # Upgrade the header atomically; preserve all legacy fields and blank every added column in historical rows.
            append_progress_csv(
                csv_path,
                {
                    "round": 3, "steps": 786432, "wall_s": 30.0, "effective_sps": 26214,
                    "arch": "macro_transformer", "det_dist_m": 3600.0, "peak_dist_m": 3600.0,
                    "best_clean_s": 94.1, "airborne_starts": 0, "ckpt_s": 0.02,
                    "eval_wall_kmh": 42.5, "eval_boost_pct": 68.2, "eval_dual_pct": 31.4,
                    "eval_mini_pct": 12.0, "eval_top_kmh": 295.3, "eval_avg_kmh": 241.8,
                    "eval_path_ratio": 0.987,
                },
            )
            self.assertNotIn(b"\r\n", csv_path.read_bytes())
            self.assertFalse(csv_path.with_suffix(".csv.tmp").exists())

            with csv_path.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f))
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[0], list(PROGRESS_CSV_COLUMNS))
            self.assertEqual(len(rows[0]), len(PROGRESS_CSV_COLUMNS))
            self.assertEqual(len(rows[1]), len(PROGRESS_CSV_COLUMNS))
            self.assertEqual(len(rows[2]), len(PROGRESS_CSV_COLUMNS))
            self.assertEqual(len(rows[3]), len(PROGRESS_CSV_COLUMNS))
            # Legacy rows are preserved with blank values for all added columns.
            self.assertEqual(rows[1][0], "1")
            self.assertEqual(rows[1][49:], [""] * len(new_columns))
            self.assertEqual(rows[2][0], "2")
            self.assertEqual(rows[2][49:], [""] * len(new_columns))
            # Telemetry columns are looked up by name so new metrics do not shift existing meanings.
            self.assertEqual(rows[3][0], "3")
            self.assertAlmostEqual(float(rows[3][column_index["eval_wall_kmh"]]), 42.5, places=3)
            self.assertAlmostEqual(float(rows[3][column_index["eval_boost_pct"]]), 68.2, places=3)
            self.assertAlmostEqual(float(rows[3][column_index["eval_dual_pct"]]), 31.4, places=3)
            self.assertAlmostEqual(float(rows[3][column_index["eval_mini_pct"]]), 12.0, places=3)
            self.assertAlmostEqual(float(rows[3][column_index["eval_top_kmh"]]), 295.3, places=3)
            self.assertAlmostEqual(float(rows[3][column_index["eval_avg_kmh"]]), 241.8, places=3)
            self.assertAlmostEqual(float(rows[3][column_index["eval_path_ratio"]]), 0.987, places=4)

            # training_gate.parse_v22_progress_csv reads upgraded CSV cleanly!
            parsed = training_gate.parse_v22_progress_csv(csv_path, milestones=(262144, 786432))
            self.assertEqual(parsed["rows"], 3)
            self.assertEqual(parsed["final_steps"], 786432)
            self.assertAlmostEqual(parsed["best_clean_s"], 94.1, places=3)

            # End-to-end --resume-last from a legacy V22.3 checkpoint (lacking weak_bucket_* state) + 49-col CSV
            out_dir = Path(tmp) / "v223_resume_run"
            out_dir.mkdir(parents=True, exist_ok=True)
            parser = build_parser()
            cli = [
                "--arch", "simba",
                "--model-preset", "lite",
                "--envs", "4",
                "--eval-envs", "2",
                "--rollout-steps", "8",
                "--minibatch-size", "16",
                "--ppo-epochs", "1",
                "--total-steps", "64",
                "--max-rounds", "1",
                "--eval-every", "1",
                "--eval-max-steps", "12",
                "--save-last-every-rounds", "1",
                "--no-bf16",
                "--device", "cpu",
                "--out-dir", str(out_dir),
            ]
            # Round 1 creates last.pt, then strip weak_* keys & rewrite CSV as legacy 49-col to simulate V22.3 artifact
            run_training(
                parser.parse_args(cli),
                train_env_factory=lambda: MockV22ToggleAdapter(num_envs=4, track_length_m=200.0, max_ep_steps=8, seed=41),
                eval_env_factory=lambda: MockV22ToggleAdapter(num_envs=2, track_length_m=200.0, max_ep_steps=12, seed=42),
            )
            ckpt_p = out_dir / "last.pt"
            ckpt = torch.load(ckpt_p, map_location="cpu", weights_only=False)
            for k in ("weak_bucket_loss", "weak_bucket_visits", "weak_visits_since_halved"):
                ckpt["state"].pop(k, None)
            torch.save(ckpt, ckpt_p)
            run_csv = out_dir / "progress.csv"
            with run_csv.open("r", encoding="utf-8", newline="") as f:
                r1_rows = list(csv.DictReader(f))
            with run_csv.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=legacy_cols, extrasaction="ignore", lineterminator="\n")
                w.writeheader()
                for rr in r1_rows:
                    w.writerow(rr)

            # Resume from the legacy checkpoint and upgrade its CSV to the current telemetry header.
            buf_out = io.StringIO()
            with contextlib.redirect_stdout(buf_out):
                res_resumed = run_training(
                    parser.parse_args(cli + ["--resume-last"]),
                    train_env_factory=lambda: MockV22ToggleAdapter(num_envs=4, track_length_m=200.0, max_ep_steps=8, seed=43),
                    eval_env_factory=lambda: MockV22ToggleAdapter(num_envs=2, track_length_m=200.0, max_ep_steps=12, seed=44),
                )
            stdout_txt = buf_out.getvalue()
            self.assertIn("[V22-TELEM]", stdout_txt)
            self.assertIn("weak_top=", stdout_txt)
            self.assertEqual(res_resumed["final_round"], 2)
            with run_csv.open("r", encoding="utf-8", newline="") as f:
                upgraded = list(csv.reader(f))
            self.assertEqual(len(upgraded), 3)
            self.assertEqual(len(upgraded[0]), len(PROGRESS_CSV_COLUMNS))
            added_columns = len(PROGRESS_CSV_COLUMNS) - len(legacy_cols)
            self.assertEqual(upgraded[1][len(legacy_cols):], [""] * added_columns)
            upgraded_new_row = dict(zip(upgraded[0], upgraded[2]))
            for metric in ("eval_wall_kmh", "eval_boost_pct", "eval_path_ratio"):
                self.assertNotEqual(upgraded_new_row[metric], "")

    def test_a4_single_pass_bernoulli_log_prob_and_head_entropy_zero_drift(self) -> None:
        """A4: Single-pass bernoulli_log_prob_and_head_entropy matches reference with 0 drift & rollout loop has no dup entropy or sync."""
        torch.manual_seed(225)
        logits = torch.randn(64, V22_NUM_HEADS, dtype=torch.float32) * 3.0
        probs = torch.sigmoid(logits)
        actions = torch.bernoulli(probs)

        ref_logp, ref_tot_ent = bernoulli_log_prob_and_entropy(logits, actions)
        model = build_v22_model("simba", preset="lite", use_obs_norm=False)
        m_logp, m_tot_ent, m_head_ent = model.bernoulli_log_prob_and_entropy(logits, actions)

        new_logp, new_head_ent = bernoulli_log_prob_and_head_entropy(logits, actions, probs=probs)
        new_logp_np, new_head_ent_np = bernoulli_log_prob_and_head_entropy(logits, actions, probs=None)

        self.assertEqual(tuple(new_head_ent.shape), (64, V22_NUM_HEADS))
        self.assertLess(float((new_logp - ref_logp).abs().max().item()), 1e-6)
        self.assertLess(float((new_logp - m_logp).abs().max().item()), 1e-6)
        self.assertLess(float((new_head_ent - m_head_ent).abs().max().item()), 1e-6)
        self.assertLess(float((new_head_ent.sum(dim=-1) - ref_tot_ent).abs().max().item()), 1e-6)
        self.assertTrue(torch.equal(new_logp, new_logp_np))
        self.assertTrue(torch.equal(new_head_ent, new_head_ent_np))

        # Extreme logits stability (zero NaN/Inf, matches ref)
        ext_logits = torch.tensor([[50.0, -50.0, 12.0, -12.0, 0.0, 25.0]], dtype=torch.float32)
        ext_act = torch.tensor([[1.0, 0.0, 0.0, 1.0, 1.0, 0.0]], dtype=torch.float32)
        ext_lp, ext_he = bernoulli_log_prob_and_head_entropy(ext_logits, ext_act, probs=torch.sigmoid(ext_logits))
        ext_ref_lp, ext_ref_ent = bernoulli_log_prob_and_entropy(ext_logits, ext_act)
        self.assertTrue(torch.isfinite(ext_lp).all().item())
        self.assertTrue(torch.isfinite(ext_he).all().item())
        self.assertLess(float((ext_lp - ext_ref_lp).abs().max().item()), 1e-5)
        self.assertLess(float((ext_he.sum(dim=-1) - ext_ref_ent).abs().max().item()), 1e-5)

        # Static AST audit of rollout loop in run_training: single-pass entropy, zero p_clamped duplicate, zero D2H syncs
        src = (_RL_DIR / "train_macro_ppo.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        checked_rollout = False
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "run_training":
                for sub in ast.walk(node):
                    if (
                        isinstance(sub, ast.For)
                        and isinstance(sub.target, ast.Name)
                        and sub.target.id == "t"
                        and isinstance(sub.iter, ast.Call)
                        and isinstance(sub.iter.func, ast.Name)
                        and sub.iter.func.id == "range"
                        and len(sub.iter.args) == 1
                        and isinstance(sub.iter.args[0], ast.Name)
                        and sub.iter.args[0].id == "rollout_steps"
                    ):
                        checked_rollout = True
                        loop_src = ast.get_source_segment(src, sub) or ""
                        self.assertIn("bernoulli_log_prob_and_head_entropy", loop_src)
                        self.assertNotIn("p_clamped", loop_src)
                        for call in ast.walk(sub):
                            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                                self.assertNotIn(
                                    call.func.attr,
                                    {"item", "cpu", "numpy", "synchronize"},
                                    f"Forbidden D2H sync .{call.func.attr}() in rollout loop at line {call.lineno}",
                                )
        self.assertTrue(checked_rollout)

    def test_resumed_sil_buffer_policy_version_prevents_startup_seed_pruning(self) -> None:
        """Regression: --resume must align sil_buffer.policy_version to start_round before pre-seeding."""
        buf = V22SelfImitationBuffer(max_episodes=4, gamma=0.99, allow_pre_finish=True)
        buf.policy_version = 20
        obs = torch.zeros((8, V22_OBS_DIM), dtype=torch.float32)
        act = torch.zeros((8, V22_NUM_HEADS), dtype=torch.float32)
        rew = torch.ones((8,), dtype=torch.float32)
        self.assertTrue(buf.add_episode(obs, act, rew, score=100.0, dist_m=100.0, clean_finish=True))
        # Advancing to round 21 with max_policy_age=5 must retain the startup seed (age == 1 <= 5)
        buf.policy_version = 21
        removed = buf.prune_stale(current_policy_version=21, max_policy_age=5)
        self.assertEqual(removed, 0)
        self.assertEqual(len(buf.episodes), 1)
        # Verify run_training sets sil_buffer.policy_version = int(start_round)
        src = (_RL_DIR / "train_macro_ppo.py").read_text(encoding="utf-8")
        self.assertIn("sil_buffer.policy_version = int(start_round)", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
