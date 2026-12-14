#!/usr/bin/env python3
"""V22.6 Pure-CPU Unit & Integration Tests covering Pipeline Audit Items (1)-(9).

Runs strictly on CPU (`CUDA_VISIBLE_DEVICES=""`) with ZERO CUDA / Triton / GPU execution.
Verifies:
  1. Static GPU 8ms recording buffers, CUDA Graph compatibility with `record_8ms=True`,
     and single batched D2H `export_strict_8ms_json` byte-for-byte parity.
  2. `forward_actor_only` & `forward_critic_only` exact parity + `evaluate_v22_actor`
     skipping FP32 Critic completely (0 Critic forward calls).
  3. Rollout decoupled batched FP32 Critic + `done==2` sparse bootstrap parity,
     fused GAE Triton-formula & PyTorch parity, `MacroTransformerEncoder.encode_tokens`
     fused no_grad cache invalidation & 100% legacy checkpoint `state_dict` compatibility.
  4. `GpuVecEnv._run_reset_And_observe(..., clear_ordered=False)` skipping 7 unused
     `ordered_*` / `macro_rdown_*` fills + fused adapter masked reset parity.
  5. Chunked zero-sync `RunningObsNorm.update` (zero `.item()`, exact FP64 Chan < 1e-12).
  6. Contiguous per-epoch PPO shuffle buffer + zero-copy minibatch slices parity.
  7. Device-resident `V22SelfImitationBuffer` vectorized `O(log N)` MC returns (zero `.item()`
     loop) & single end-of-call host readback in `run_sil_updates`.
  8. `_ppo_loss_step` compile-ready parity + native 3-tuple zero-dict rollout fast path.
  9. `V22GoExploreBank.apply_to_env` 1-call merged multi-bucket batch restore with 0-drift parity.
"""

from __future__ import annotations

import ast
import copy
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

os.environ["CUDA_VISIBLE_DEVICES"] = ""

import numpy as np
import torch

_THIS_FILE = Path(__file__).resolve()
_RL_DIR = _THIS_FILE.parent
_WEBCLONE_DIR = _RL_DIR.parent
_M4_DIR = _WEBCLONE_DIR / "bench" / "gpu" / "m4"
for _p in (str(_WEBCLONE_DIR), str(_RL_DIR), str(_M4_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bench.gpu.m4 import gpu_vec_env as gve  # noqa: E402
from bench.gpu.m4.test_macro_obs_contract import _MockV22VecEnv  # noqa: E402
from bench.gpu.m4.macro_toggle_adapter import (  # noqa: E402
    V22ToggleEnvAdapter,
    actions_to_want_keys_8ms,
)
from rl.train_macro_ppo import (  # noqa: E402
    V22GoExploreBank,
    V22SelfImitationBuffer,
    _compute_gae_with_truncation_pytorch,
    _ppo_loss_step,
    build_parser,
    compute_discounted_returns,
    compute_gae_with_truncation,
    eval_batch_values_fp32,
    eval_sparse_final_values_fp32,
    evaluate_v22_actor,
    run_sil_updates,
    run_training,
)
from rl.v22_macro_transformer import (  # noqa: E402
    V22_NUM_HEADS,
    V22_OBS_DIM,
    RunningObsNorm,
    bernoulli_log_prob_and_entropy,
    build_v22_model,
    slice_v22_tokens,
)


class TestV226Item1Record8msAndCudaGraph(unittest.TestCase):
    def test_step_graph_allowed_with_record_8ms_and_static_export_parity(self) -> None:
        env = _MockV22VecEnv(B=2, auto_reset=False, max_steps=40)
        env.dual_auto = False
        env.dual_boost_auto = False
        # Intentionally small initial capacity (3) to also test safe dynamic growth without data loss
        adapter = V22ToggleEnvAdapter(
            env,
            key_mode="direct",
            grounded_boost_guard=True,
            record_8ms=True,
            max_record_steps=3,
            use_cuda_graph=True,
        )
        # 1. _can_use_step_graph() MUST return True on CUDA even when record_8ms=True!
        self.assertFalse(adapter._can_use_step_graph(None))  # CPU -> False
        adapter.device = torch.device("cuda", 0)
        self.assertTrue(adapter._can_use_step_graph(None))
        self.assertFalse(adapter._can_use_step_graph(torch.ones((2, 12))))
        adapter.device = torch.device("cpu")

        # 2. Simulate CUDA Graph replay recording across 8 steps (including sub-tick 0 finish on env 1 at step 5)
        adapter.reset()
        replay_calls = {"n": 0}

        class _FakeGraph:
            def replay(self_g) -> None:
                replay_calls["n"] += 1
                adapter._step_core(ray_frac_override=None, for_graph=True)

        def _fake_capture() -> _FakeGraph:
            adapter._step_graph_attempted = True
            adapter._step_graph = _FakeGraph()
            return adapter._step_graph

        seq = np.array(
            [
                [1, 0, 0, 0, 0, 1],
                [1, 1, 1, 0, 0, 1],
                [1, 0, 1, 1, 0, 0],
                [1, 1, 0, 0, 1, 0],
                [0, 0, 0, 1, 0, 1],
                [1, 1, 1, 0, 0, 0],
                [0, 1, 0, 0, 0, 1],
                [0, 0, 0, 0, 0, 0],
            ],
            dtype=np.uint8,
        )
        # Env 1 finishes on sub-tick 0 of step 5 (call_idx = 5*2 = 10) -> step 5 emits only 1 tick for env 1!
        env.force_finish_on_subtick[(1, 10)] = 1

        with (
            mock.patch.object(adapter, "_can_use_step_graph", return_value=True),
            mock.patch.object(adapter, "_capture_step_graph", side_effect=_fake_capture),
        ):
            for row in seq:
                act = torch.as_tensor(np.stack([row, row], axis=0), dtype=torch.uint8)
                adapter.step(act, copy=False)

        self.assertEqual(replay_calls["n"], len(seq))
        self.assertEqual(adapter._rec_len, len(seq))
        self.assertIsNotNone(adapter._rec_wk0_buf)
        assert adapter._rec_wk0_buf is not None
        self.assertEqual(adapter._rec_wk0_buf.dtype, torch.uint8)

        # Env 0: all 8 steps full 2 sub-ticks -> 16 ticks, exact byte parity with functional reference
        doc0 = adapter.export_strict_8ms_json(env_idx=0, strict=True)
        self.assertEqual(doc0["numTicks"], 16)
        wk_ref0 = actions_to_want_keys_8ms(seq, key_mode="direct")
        wk_rt0 = gve.edges_to_want_keys(doc0["ticks"], strict=True)
        self.assertTrue(np.array_equal(wk_rt0, wk_ref0))

        # Env 1 with max_decision_steps=6: steps 0..4 (10 ticks) + step 5 sub-tick 0 only (1 tick) = 11 ticks
        doc1 = adapter.export_strict_8ms_json(env_idx=1, max_decision_steps=6, strict=True)
        self.assertEqual(doc1["numTicks"], 11)
        wk_ref1 = actions_to_want_keys_8ms(seq[:6], key_mode="direct")[:11]
        wk_rt1 = gve.edges_to_want_keys(doc1["ticks"], strict=True)
        self.assertTrue(np.array_equal(wk_rt1, wk_ref1))

        # 3. Static AST audit: zero per-step `.item()`/`.cpu()`/`.numpy()` loops inside export_strict_8ms_json
        #    and zero `.clone()` in `_append_recorded_step` / `_step_core`.
        tree = ast.parse((_M4_DIR / "macro_toggle_adapter.py").read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "export_strict_8ms_json":
                for sub in ast.walk(node):
                    self.assertNotIsInstance(sub, ast.For, "export_strict_8ms_json must not loop per step")
            if isinstance(node, ast.FunctionDef) and node.name == "_append_recorded_step":
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                        self.assertNotIn(sub.func.attr, {"clone", "item", "cpu", "numpy", "synchronize"})


class TestV226Item2ActorCriticSplit(unittest.TestCase):
    def test_actor_only_and_critic_only_exact_parity_and_eval_skips_critic(self) -> None:
        torch.manual_seed(2261)
        for arch in ("macro_transformer", "simba"):
            model = build_v22_model(arch, preset="lite", use_obs_norm=True)
            model.update_obs_norm(torch.randn(32, V22_OBS_DIM))
            model.eval()
            obs = torch.randn(16, V22_OBS_DIM, dtype=torch.float32)

            actor_calls = {"n": 0}
            critic_calls = {"n": 0}
            h_a = model.actor_trunk.register_forward_hook(lambda *_a: actor_calls.__setitem__("n", actor_calls["n"] + 1))
            h_c = model.critic_trunk.register_forward_hook(lambda *_a: critic_calls.__setitem__("n", critic_calls["n"] + 1))
            try:
                with torch.no_grad():
                    logits_full, val_full = model(obs)
                    actor_calls["n"] = 0
                    critic_calls["n"] = 0

                    logits_only = model.forward_actor_only(obs)
                    self.assertEqual(actor_calls["n"], 1, f"{arch}: actor_trunk should run once")
                    self.assertEqual(critic_calls["n"], 0, f"{arch}: forward_actor_only must skip critic_trunk!")
                    self.assertTrue(torch.equal(logits_only, logits_full), f"{arch}: actor_only != forward[0]")

                    actor_calls["n"] = 0
                    critic_calls["n"] = 0
                    with torch.amp.autocast(device_type="cpu", dtype=torch.bfloat16, enabled=True):
                        val_only = model.forward_critic_only(obs)
                    self.assertEqual(actor_calls["n"], 0, f"{arch}: forward_critic_only must skip actor_trunk!")
                    self.assertEqual(critic_calls["n"], 1, f"{arch}: critic_trunk should run once")
                    self.assertEqual(val_only.dtype, torch.float32, f"{arch}: critic must stay strictly FP32")
                    # Under FP32 (no outer bf16) critic_only must be bit-identical to forward[1]
                    val_only_fp32 = model.forward_critic_only(obs)
                    self.assertTrue(torch.equal(val_only_fp32, val_full), f"{arch}: critic_only != forward[1]")

                    # evaluate_v22_actor must invoke critic_trunk ZERO times!
                    critic_calls["n"] = 0
                    vec = _MockV22VecEnv(B=2, auto_reset=False, max_steps=10)
                    adapter = V22ToggleEnvAdapter(vec, auto_reset=False)
                    evaluate_v22_actor(
                        model,
                        adapter,
                        eval_envs=2,
                        max_steps=5,
                        device=torch.device("cpu"),
                        use_bf16=False,
                        pure_time_reward=True,
                        prog_reward_scale=0.05,
                        time_penalty=0.045,
                        finish_bonus=50.0,
                        fail_penalty=5.0,
                        track_length_m=adapter.track_length_m,
                    )
                    self.assertEqual(critic_calls["n"], 0, f"{arch}: evaluate_v22_actor must never run FP32 Critic!")
            finally:
                h_a.remove()
                h_c.remove()


class TestV226Item3DecoupledCriticEncodeTokensGaeAndCheckpoint(unittest.TestCase):
    def test_rollout_decoupled_critic_and_truncation_gae_parity(self) -> None:
        torch.manual_seed(2262)
        model = build_v22_model("macro_transformer", preset="lite", use_obs_norm=True)
        model.update_obs_norm(torch.randn(64, V22_OBS_DIM))
        model.eval()

        T, B = 12, 8
        obs_buf = torch.randn(T, B, V22_OBS_DIM)
        final_obs_buf = torch.randn(T, B, V22_OBS_DIM)
        next_obs = torch.randn(B, V22_OBS_DIM)
        rew_buf = torch.randn(T, B)
        done_buf = torch.zeros(T, B, dtype=torch.int8)
        done_buf[3, 1] = 1
        done_buf[5, 2] = 2
        done_buf[11, 7] = 2

        with torch.no_grad():
            # Reference: per-step model(obs_t)[1]
            ref_val = torch.stack([model(obs_buf[t])[1] for t in range(T)], dim=0)
            # Decoupled batched chunked FP32 Critic (chunk=23 to test arbitrary chunk boundary)
            batched_val = eval_batch_values_fp32(
                model, obs_buf.reshape(T * B, V22_OBS_DIM), chunk_size=23
            ).reshape(T, B)
            self.assertLess(float((batched_val - ref_val).abs().max().item()), 1e-5)

            next_val_ref = model.value(next_obs).float()
            next_val_new = model.forward_critic_only(next_obs).float()
            self.assertTrue(torch.equal(next_val_ref, next_val_new))

            trunc_vals, n_cut = eval_sparse_final_values_fp32(model, final_obs_buf, done_buf, chunk_size=2)
            self.assertEqual(n_cut, 2)

            adv_ref, ret_ref = _compute_gae_with_truncation_pytorch(
                rew_buf, ref_val, done_buf, next_val_ref, trunc_values=trunc_vals, gamma=0.998, gae_lambda=0.95
            )
            adv_new, ret_new = compute_gae_with_truncation(
                rew_buf, batched_val, done_buf, next_val_new, trunc_values=trunc_vals, gamma=0.998, gae_lambda=0.95
            )
            self.assertLess(float((adv_new - adv_ref).abs().max().item()), 1e-5)
            self.assertLess(float((ret_new - ret_ref).abs().max().item()), 1e-5)

        # Mirror Triton kernel reverse scan formula (`next_v = v_t`) against PyTorch reference (0-ULP!)
        adv_mirror = torch.empty((T, B), dtype=torch.float32)
        ret_mirror = torch.empty((T, B), dtype=torch.float32)
        g = 0.998
        gl = g * 0.95
        nv = next_val_ref.clone()
        lg = torch.zeros((B,), dtype=torch.float32)
        for step in range(T):
            t = T - 1 - step
            r_t = rew_buf[t]
            v_t = ref_val[t]
            d_t = done_buf[t].to(torch.int32)
            is_run = (d_t == 0).float()
            is_tr = (d_t == 2).float()
            boot_v = is_run * nv + is_tr * trunc_vals[t]
            delta = r_t + g * boot_v - v_t
            lg = delta + gl * is_run * lg
            adv_mirror[t] = lg
            ret_mirror[t] = lg + v_t
            nv = v_t
        self.assertTrue(torch.equal(adv_mirror, adv_ref))
        self.assertTrue(torch.equal(ret_mirror, ret_ref))

    def test_encode_tokens_fused_cache_invalidation_and_checkpoint_compat(self) -> None:
        torch.manual_seed(2263)
        model = build_v22_model("macro_transformer", preset="lite", use_obs_norm=True)
        enc = model.macro_encoder
        obs_n = torch.randn(10, V22_OBS_DIM, dtype=torch.float32)

        # Exact legacy reference using slice_v22_tokens + 5 independent linears
        def _legacy_encode_tokens(x: torch.Tensor) -> torch.Tensor:
            t0, t1, t2, t3, wp = slice_v22_tokens(x)
            B = int(x.shape[0])
            seq = torch.cat(
                (
                    enc.strat_token.expand(B, 1, enc.d_model),
                    enc.proj_t0(t0).unsqueeze(1),
                    enc.proj_t1(t1).unsqueeze(1),
                    enc.proj_t2(t2).unsqueeze(1),
                    enc.proj_t3(t3).unsqueeze(1),
                    enc.proj_wp(wp),
                ),
                dim=1,
            )
            return seq + enc.pos_embed

        ref_seq = _legacy_encode_tokens(obs_n).detach()
        # 1. Grad path parity
        grad_seq = enc.encode_tokens(obs_n)
        self.assertLess(float((grad_seq - ref_seq).abs().max().item()), 1e-6)
        # 2. no_grad fused block-diagonal GEMM path parity
        with torch.no_grad():
            fused_seq = enc.encode_tokens(obs_n)
        self.assertIsNotNone(enc._fused_infer_cache)
        self.assertLess(float((fused_seq - ref_seq).abs().max().item()), 1e-5)

        # 3. Mutating weights invalidates cache automatically via tensor._version
        with torch.no_grad():
            enc.proj_t1.weight.add_(0.25)
            enc.pos_embed.add_(0.1)
            ref_after = _legacy_encode_tokens(obs_n)
            fused_after = enc.encode_tokens(obs_n)
        self.assertLess(float((fused_after - ref_after).abs().max().item()), 1e-5)

        # 4. 100% legacy checkpoint state_dict compatibility (NO _perm_idx or cache keys in state_dict!)
        sd = model.state_dict()
        self.assertNotIn("macro_encoder._perm_idx", sd)
        self.assertTrue(all("_fused" not in k for k in sd.keys()))
        model2 = build_v22_model("macro_transformer", preset="lite", use_obs_norm=True)
        missing, unexpected = model2.load_state_dict(copy.deepcopy(sd), strict=True)
        self.assertEqual(missing, [])
        self.assertEqual(unexpected, [])
        with torch.no_grad():
            self.assertTrue(torch.allclose(model(obs_n)[0], model2(obs_n)[0], atol=1e-6))
            self.assertTrue(torch.allclose(model(obs_n)[1], model2(obs_n)[1], atol=1e-6))


class TestV226Item4LightweightResetAndFusedAdapterReset(unittest.TestCase):
    def test_clear_ordered_false_skips_7_ordered_buffers_and_adapter_reset_parity(self) -> None:
        # 1. GpuVecEnv._run_reset_And_observe(..., clear_ordered=False) leaves all 7 ordered/macro_rdown tensors untouched
        B = 4
        env = object.__new__(gve.GpuVecEnv)
        env.envs = B
        env.env_block = 64
        env.device = torch.device("cpu")
        env.shared_rng = False
        env.hist_frames = 1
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
        z32 = lambda *sh: torch.zeros(sh, dtype=torch.float32)
        z64 = lambda *sh: torch.zeros(sh, dtype=torch.float64)
        zi32 = lambda *sh: torch.zeros(sh, dtype=torch.int32)
        zi64 = lambda *sh: torch.zeros(sh, dtype=torch.int64)
        s = {k: z32(B, 3) for k in ("pos", "vel", "ang", "right", "forward", "up", "avg_n", "sv", "aux", "gravity", "special_n", "staged_f", "staged_t", "extra")}
        s.update({"hit": z32(B, 4), "normals": z32(B, 4, 3), "comp": z32(B, 4), "delta": z32(B, 4), "grounded": z32(B), "obstacle": z32(B), "surface": z32(B), "road_factor": z32(B), "rail": z32(B), "rail_id": zi32(B)})
        env.live_device = types.SimpleNamespace(s=s, n_pack=z32(90, B), f_pack=z32(34, B), now_i=zi64(B), moto_i=zi64(B))
        env.gpu_meta = types.SimpleNamespace(
            n_sections=4, n_sc_starts=0, sc_starts_sec=zi32(1), sc_starts_pos=z32(1, 3), sc_starts_fwd=z32(1, 3),
            gate_in_c=z32(4, 3), gate_in_n=z32(4, 3), gate_out_c=z32(4, 3), gate_out_n=z32(4, 3), progress_metres=z32(4),
            starts_for_pin=lambda _p: (1, zi32(1), z32(1, 3), z32(1, 3)),
        )
        env.gpu_grid = types.SimpleNamespace(
            tri_ax=z64(2), tri_ay=z64(2), tri_az=z64(2), tri_abx=z32(2), tri_aby=z32(2), tri_abz=z32(2),
            tri_acx=z32(2), tri_acy=z32(2), tri_acz=z32(2), tri_min_y=z64(2), tri_max_y=z64(2),
            cell_min_y=z64(2), cell_max_y=z64(2), floor_start=zi32(2), floor_items=zi32(2),
            x0=0, y0=0, width=1, height=1, ntri=1,
        )
        # Sentinel values in the 7 ordered_* / macro_rdown_* tensors
        env.macro_rdown_step = torch.full((B,), 77, dtype=torch.int32)
        env.macro_rdown_dir = torch.full((B,), 3, dtype=torch.int32)
        env.ordered_held = torch.full((B, 7), 5, dtype=torch.int32)
        env.ordered_rescues = torch.full((B,), 9, dtype=torch.int32)
        env.ordered_valid = torch.full((B,), 1, dtype=torch.int32)
        env.ordered_acc_meta = torch.full((B, 2), 4, dtype=torch.int32)
        env.ordered_tacho_ms = torch.full((B,), 1234.5, dtype=torch.float64)
        for name, val in (
            ("_dummy_mask", zi32(1)), ("rng_state", zi64(B)), ("pos_lo", z64(B, 3)), ("vel_lo", z64(B, 3)),
            ("off_vec", z32(71)), ("off_num", z32(90)), ("off_flg", z32(34)), ("off_pos_lo", z64(3)), ("off_vel_lo", z64(3)),
            ("off_route_sec", 0), ("off_route_lap", 1), ("off_route_local", 0.0), ("off_route_comp", 0.0), ("off_route_dist", 0.0),
            ("off_now_ms", 0.0), ("off_start_at", 0.0), ("off_anim_state", 0), ("off_anim_entered", 0.0), ("off_anim_override", 0.0), ("off_anim_last_ps", 0.0),
            ("fresh_vec", z32(71)), ("fresh_num", z32(90)), ("fresh_flg", z32(34)), ("held_keys", zi32(B, 7)), ("acc_i32", zi32(B, 10)),
            ("drift_time", z32(B)), ("drift_dir", zi32(B)), ("speed_slots", zi32(B, 2)), ("slot_dis", zi32(B, 2)), ("nitro", zi32(B)),
            ("team_q_len", zi32(B)), ("team_win_end", z64(B)), ("anim_state", zi32(B)), ("anim_entered", z64(B)), ("anim_override", z64(B)), ("anim_last_ps", z32(B)),
            ("last_pos", z32(B, 3)), ("route_sec", zi32(B)), ("route_lap", zi32(B)), ("route_local", z32(B)), ("route_comp", z32(B)), ("route_dist", z32(B)),
            ("rl_sec", zi32(B)), ("rl_base", z64(B)), ("potential", z64(B)), ("start_pot", z64(B)), ("best_pot", z64(B)), ("best_step", zi32(B)),
            ("progress", z64(B)), ("steps", zi32(B)), ("wall_flag", zi32(B)), ("prev_act", z32(B, 5)), ("official", zi32(B)), ("now_ms", z64(B)),
            ("start_at", z64(B)), ("race_ms", z32(B)), ("charger_exp", z64(B)), ("gauge_prev", z64(B)), ("boosters_prev", zi32(B)), ("mini_prev", zi32(B)),
            ("ex_active", zi32(B)), ("ex_win", zi32(B)), ("ex_cd", zi32(B)), ("ex_start", z64(B)), ("ex_peak", z64(B)),
            ("shortcut_bonus", z64(B)), ("shortcut_awarded", zi64(B, 4)), ("shortcut_base_lap", zi32(B)), ("last_route_dist", z64(B)),
            ("last_race_ms", z64(B)), ("ksv_anc_ms", z64(B)), ("ksv_anc_race", z64(B)), ("rescues", zi32(B)), ("best_dist", z64(B)),
            ("rescue_grace", zi32(B)), ("guard_lap", zi32(B)), ("creep_step", zi32(B)), ("creep_prog", z64(B)), ("missing_gnd", zi32(B)), ("low_spd_at", z64(B)),
        ):
            setattr(env, name, val)

        reset_k = mock.MagicMock()
        reset_k.__getitem__.return_value = mock.MagicMock()
        mask = torch.tensor([1, 0, 1, 0], dtype=torch.int32)
        with mock.patch.object(gve, "reset_envs_kernel", reset_k):
            env._run_reset_And_observe(mask, None, observe=False, clear_ordered=False)
            # Sentinels MUST remain untouched when clear_ordered=False!
            self.assertEqual(env.macro_rdown_step.tolist(), [77, 77, 77, 77])
            self.assertEqual(env.ordered_held[:, 0].tolist(), [5, 5, 5, 5])
            self.assertEqual(env.ordered_tacho_ms.tolist(), [1234.5, 1234.5, 1234.5, 1234.5])

            # Default clear_ordered=True still resets masked rows!
            env._run_reset_And_observe(mask, None, observe=False)
            self.assertEqual(env.macro_rdown_step.tolist(), [-100, 77, -100, 77])
            self.assertEqual(env.ordered_held[:, 0].tolist(), [0, 5, 0, 5])
            self.assertTrue(torch.isnan(env.ordered_tacho_ms[0]).item())
            self.assertEqual(float(env.ordered_tacho_ms[1].item()), 1234.5)

        # 2. Verify V22ToggleEnvAdapter passes observe=False, clear_ordered=False & resets adapter state cleanly
        mock_v = _MockV22VecEnv(B=3, auto_reset=True)
        seen_kwargs: list[tuple[bool, bool]] = []
        orig_reset = mock_v._run_reset_And_observe

        def _spy_reset(mask_i32, force_official, *, observe: bool = True, clear_ordered: bool = True):
            seen_kwargs.append((bool(observe), bool(clear_ordered)))
            return orig_reset(mask_i32, force_official)

        mock_v._run_reset_And_observe = _spy_reset  # type: ignore[method-assign]
        adapter = V22ToggleEnvAdapter(mock_v, auto_reset=True)
        adapter.reset()
        seen_kwargs.clear()
        mock_v.force_finish_on_subtick[(0, 0)] = 1
        adapter.step(torch.tensor([[1, 1, 1, 1, 0, 1], [1, 0, 0, 0, 0, 0], [0, 1, 1, 0, 0, 0]], dtype=torch.uint8))
        self.assertEqual(seen_kwargs, [(False, False)])
        self.assertEqual(adapter.held_3[0].tolist(), [0, 0, 0])
        self.assertEqual(adapter.held_3[1].tolist(), [1, 0, 0])
        self.assertEqual(adapter.decision_steps.tolist(), [0, 1, 1])


class TestV226Item5RunningObsNormChunkedZeroSync(unittest.TestCase):
    def test_chunked_update_exact_fp64_parity_and_zero_item_sync(self) -> None:
        torch.manual_seed(2265)
        batches = [torch.randn(n, V22_OBS_DIM) * (i + 2.0) + (i - 1.5) for i, n in enumerate((37, 150, 19, 211))]
        full = torch.cat(batches, dim=0).to(torch.float64)
        ref_mean = full.mean(dim=0)
        ref_var = full.var(dim=0, unbiased=False)

        for chunk_rows in (17, 64, 4096):
            norm = RunningObsNorm(V22_OBS_DIM)
            for b in batches:
                norm.update(b, chunk_rows=chunk_rows)
            self.assertLess(float((norm.mean_f64 - ref_mean).abs().max().item()), 1e-12)
            self.assertLess(float((norm.var_f64 - ref_var).abs().max().item()), 1e-12)
            self.assertEqual(float(norm.count_f64.item()), float(full.shape[0]))
            self.assertEqual(
                set(norm.state_dict().keys()),
                {"mean_f64", "var_f64", "count_f64", "mean_f32", "inv_std_f32"},
            )

        # Static AST audit: RunningObsNorm.update must contain ZERO `.item()` calls!
        tree = ast.parse((_RL_DIR / "v22_macro_transformer.py").read_text("utf-8"))
        checked = False
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "RunningObsNorm":
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name == "update":
                        checked = True
                        for sub in ast.walk(item):
                            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                                self.assertNotIn(sub.func.attr, {"item", "cpu", "numpy", "tolist"})
        self.assertTrue(checked)


class TestV226Item6ContiguousPPOShuffleAndItem8CompileStep(unittest.TestCase):
    def test_contiguous_epoch_shuffle_and_ppo_loss_step_exact_parity(self) -> None:
        torch.manual_seed(2266)
        N = 64
        mb = 16
        model = build_v22_model("macro_transformer", preset="lite", use_obs_norm=False)
        b_obs = torch.randn(N, V22_OBS_DIM)
        b_act = torch.randint(0, 2, (N, V22_NUM_HEADS)).float()
        b_logp = torch.randn(N)
        b_val = torch.randn(N)
        b_adv = torch.randn(N)
        b_ret = torch.randn(N)
        perm = torch.randperm(N)

        shuf_obs = torch.empty_like(b_obs)
        shuf_act = torch.empty_like(b_act)
        shuf_logp = torch.empty_like(b_logp)
        shuf_val = torch.empty_like(b_val)
        shuf_adv = torch.empty_like(b_adv)
        shuf_ret = torch.empty_like(b_ret)
        torch.index_select(b_obs, 0, perm, out=shuf_obs)
        torch.index_select(b_act, 0, perm, out=shuf_act)
        torch.index_select(b_logp, 0, perm, out=shuf_logp)
        torch.index_select(b_val, 0, perm, out=shuf_val)
        torch.index_select(b_adv, 0, perm, out=shuf_adv)
        torch.index_select(b_ret, 0, perm, out=shuf_ret)

        for start in range(0, N, mb):
            end = min(N, start + mb)
            idx = perm[start:end]
            self.assertTrue(shuf_obs[start:end].is_contiguous())
            self.assertTrue(torch.equal(shuf_obs[start:end], b_obs[idx]))

            loss_new, pg_new, vf_new, ent_new, kl_new, cf_new = _ppo_loss_step(
                model,
                shuf_obs[start:end],
                shuf_act[start:end],
                shuf_logp[start:end],
                shuf_val[start:end],
                shuf_adv[start:end],
                shuf_ret[start:end],
                autocast_type="cpu",
                use_bf16=False,
                clip_eps=0.2,
                clip_vloss=True,
                vf_coef=0.5,
                ent_coef=0.015,
            )

            # Inline reference calculation
            adv_r = b_adv[idx]
            adv_r = (adv_r - adv_r.mean()) / (adv_r.std(correction=0) + 1e-8)
            logits_r, val_r = model(b_obs[idx])
            logp_r, ent_r = bernoulli_log_prob_and_entropy(logits_r, b_act[idx])
            lr = logp_r - b_logp[idx]
            rat = torch.exp(torch.clamp(lr, -20.0, 20.0))
            pg_r = torch.maximum(-adv_r * rat, -adv_r * torch.clamp(rat, 0.8, 1.2)).mean()
            vc = b_val[idx] + torch.clamp(val_r.float() - b_val[idx], -0.2, 0.2)
            vf_r = 0.5 * torch.maximum((val_r.float() - b_ret[idx]) ** 2, (vc - b_ret[idx]) ** 2).mean()
            loss_r = pg_r + 0.5 * vf_r - 0.015 * ent_r.mean()

            self.assertLess(float((loss_new - loss_r).abs().item()), 1e-6)
            self.assertLess(float((pg_new - pg_r).abs().item()), 1e-6)
            self.assertLess(float((vf_new - vf_r).abs().item()), 1e-6)
            self.assertLess(float((ent_new - ent_r.mean()).abs().item()), 1e-6)
            self.assertTrue(torch.isfinite(kl_new).item() and torch.isfinite(cf_new).item())

    def test_native_3tuple_rollout_fast_path_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "v226_native_3tuple"
            parser = build_parser()
            args = parser.parse_args(
                [
                    "--arch", "macro_transformer",
                    "--model-preset", "lite",
                    "--envs", "4",
                    "--eval-envs", "2",
                    "--rollout-steps", "8",
                    "--minibatch-size", "16",
                    "--ppo-epochs", "2",
                    "--total-steps", "64",
                    "--eval-every", "1",
                    "--eval-max-steps", "10",
                    "--no-bf16",
                    "--device", "cpu",
                    "--out-dir", str(out_dir),
                ]
            )
            res = run_training(
                args,
                train_env_factory=lambda: V22ToggleEnvAdapter(_MockV22VecEnv(B=4, auto_reset=True, max_steps=10), auto_reset=True),
                eval_env_factory=lambda: V22ToggleEnvAdapter(_MockV22VecEnv(B=2, auto_reset=False, max_steps=20), auto_reset=False),
            )
            self.assertEqual(res["rounds_completed"], 2)
            self.assertEqual(res["global_step"], 64)
            self.assertTrue(Path(res["last_ckpt"]).is_file())


class TestV226Item7VectorizedSILAndDeviceResidentBuffer(unittest.TestCase):
    def test_vectorized_discounted_returns_and_sil_zero_item_loop(self) -> None:
        torch.manual_seed(2267)
        for length in (0, 1, 2, 7, 128, 8000):
            rew = torch.randn(length, dtype=torch.float32)
            gamma = 0.998
            got = compute_discounted_returns(rew, gamma)
            self.assertEqual(tuple(got.shape), (length,))
            # FP64 serial reference
            ref = np.zeros((length,), dtype=np.float64)
            running = 0.0
            rew_np = rew.numpy().astype(np.float64)
            for t in range(length - 1, -1, -1):
                running = rew_np[t] + gamma * running
                ref[t] = running
            if length > 0:
                max_err = float(np.max(np.abs(got.numpy() - ref)))
                self.assertLess(max_err, 5e-4, f"len={length}: max_err={max_err}")

        # Device-resident SIL buffer + run_sil_updates positive & negative guard
        buf = V22SelfImitationBuffer(max_episodes=4, gamma=0.99, device=torch.device("cpu"))
        obs = torch.randn(16, V22_OBS_DIM)
        act = torch.randint(0, 2, (16, V22_NUM_HEADS)).float()
        rew_pos = torch.full((16,), 3.0)
        self.assertTrue(buf.add_episode(obs, act, rew_pos, score=10.0, clean_finish=True))
        self.assertEqual(buf.episodes[0].obs.device, torch.device("cpu"))

        model = build_v22_model("simba", preset="lite", use_obs_norm=False)
        opt = torch.optim.Adam(model.parameters(), lr=1e-3)
        st = run_sil_updates(model, opt, buf, sil_coef=0.1, sil_epochs=2, batch_size=8, device=torch.device("cpu"))
        self.assertGreater(st["sil_loss"], 0.0)
        self.assertGreater(st["sil_pos_frac"], 0.0)

        # Static AST audit: zero `.item()` inside compute_discounted_returns and V22SelfImitationBuffer.add_episode
        tree = ast.parse((_RL_DIR / "train_macro_ppo.py").read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "compute_discounted_returns":
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                        self.assertNotIn(sub.func.attr, {"item", "cpu", "numpy", "tolist"})
            if isinstance(node, ast.ClassDef) and node.name == "V22SelfImitationBuffer":
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name == "add_episode":
                        for sub in ast.walk(item):
                            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                                self.assertNotIn(sub.func.attr, {"item", "cpu", "numpy", "tolist"})


class TestV226Item9GoExploreSingleCallMultiBucketRestore(unittest.TestCase):
    def test_20_bucket_single_call_merged_restore_zero_drift_parity(self) -> None:
        # Build 20 distinct snapshots from a real V22ToggleEnvAdapter(_MockV22VecEnv)
        src_env = _MockV22VecEnv(B=20, auto_reset=False, max_steps=100)
        src_adapter = V22ToggleEnvAdapter(src_env, key_mode="toggle", auto_reset=False)
        src_adapter.reset()

        bank_batched = V22GoExploreBank(num_buckets=20, min_progress=0.05, max_progress=0.95, seed=99)
        bank_ref = V22GoExploreBank(num_buckets=20, min_progress=0.05, max_progress=0.95, seed=99)

        torch.manual_seed(2269)
        for step_i in range(4):
            act = torch.randint(0, 2, (20, V22_NUM_HEADS), dtype=torch.uint8)
            src_adapter.step(act, copy=False)
            # Differentiate each bucket's route_dist & physics state clearly
            for b in range(20):
                src_env.route_dist[b] = 50.0 + b * 27.5 + step_i
                src_env.live_device.n_pack[52, b] = 10.0 + b * 1.3
                src_env.live_device.s["pos"][b, 2] = 50.0 + b * 27.5

        src_adapter.assembler.compute(
            held_3=src_adapter.held_3,
            prev_act_6=src_adapter.prev_act_6,
            airborne_ticks=src_adapter.airborne_ticks,
            prev_slip=src_adapter.prev_slip,
            out=src_adapter.obs_buf,
        )

        for b in range(20):
            snap = src_adapter.capture_go_explore_snapshot(env_indices=[b])
            p_mid = bank_batched.min_progress + (b + 0.5) / 20.0 * (bank_batched.max_progress - bank_batched.min_progress)
            self.assertTrue(bank_batched.maybe_record(progress_frac=p_mid, dist_m=float(b), score=100.0 + b, snapshot=snap, step_idx=b))
            self.assertTrue(bank_ref.maybe_record(progress_frac=p_mid, dist_m=float(b), score=100.0 + b, snapshot=snap, step_idx=b))

        # Target A: new single-call merged batch restore
        dst_env_a = _MockV22VecEnv(B=32, auto_reset=False, max_steps=100)
        dst_adapter_a = V22ToggleEnvAdapter(dst_env_a, key_mode="toggle", auto_reset=False)
        dst_adapter_a.reset()
        restore_call_count = {"n": 0}
        orig_restore_a = dst_adapter_a.restore_go_explore_snapshot

        def _counting_restore(*a, **kw):
            restore_call_count["n"] += 1
            return orig_restore_a(*a, **kw)

        dst_adapter_a.restore_go_explore_snapshot = _counting_restore  # type: ignore[method-assign]
        restored_a, obs_a = bank_batched.apply_to_env(
            dst_adapter_a, num_envs=32, go_explore_frac=0.8, protect_prefix_envs=2, weak_weighted=False
        )
        self.assertEqual(restored_a, 24)
        self.assertEqual(restore_call_count["n"], 1, "Multi-bucket Go-Explore restore MUST invoke restore_go_explore_snapshot ONCE!")
        self.assertIsNotNone(obs_a)

        # Target B: forced legacy per-bucket loop restore (same RNG seed -> exact same assignments!)
        dst_env_b = _MockV22VecEnv(B=32, auto_reset=False, max_steps=100)
        dst_adapter_b = V22ToggleEnvAdapter(dst_env_b, key_mode="toggle", auto_reset=False)
        dst_adapter_b.reset()
        with mock.patch.object(bank_ref, "_get_merged_v22_snapshot", return_value=(None, {})):
            restored_b, _ = bank_ref.apply_to_env(
                dst_adapter_b, num_envs=32, go_explore_frac=0.8, protect_prefix_envs=2, weak_weighted=False
            )
        self.assertEqual(restored_b, 24)

        # Bit-for-bit 0-drift equivalence across ALL physics + adapter tensors and subsequent step!
        self.assertTrue(torch.equal(dst_adapter_a.obs_buf, dst_adapter_b.obs_buf))
        self.assertTrue(torch.equal(dst_adapter_a.held_3, dst_adapter_b.held_3))
        self.assertTrue(torch.equal(dst_adapter_a.prev_act_6, dst_adapter_b.prev_act_6))
        self.assertTrue(torch.equal(dst_adapter_a.decision_steps, dst_adapter_b.decision_steps))
        self.assertTrue(torch.equal(dst_env_a.route_dist, dst_env_b.route_dist))
        self.assertTrue(torch.equal(dst_env_a.live_device.n_pack, dst_env_b.live_device.n_pack))
        self.assertTrue(torch.equal(dst_env_a.live_device.s["pos"], dst_env_b.live_device.s["pos"]))
        # Protected prefix slots [0, 1] untouched
        self.assertEqual(dst_env_a.route_dist[:2].tolist(), [0.0, 0.0])

        probe_act = torch.randint(0, 2, (32, V22_NUM_HEADS), dtype=torch.uint8)
        oa, _, ta = dst_adapter_a.step(probe_act, copy=True)
        ob, _, tb = dst_adapter_b.step(probe_act, copy=True)
        self.assertTrue(torch.equal(oa, ob))
        self.assertTrue(torch.equal(ta, tb))


class TestV226Fused2x8msParity(unittest.TestCase):
    """Pure-CPU A/B parity between `use_fused_2x8ms=True` (`_cuda_native_v22_step_2x8ms`) and `False` (2x `step_want_keys`)."""

    @staticmethod
    def _attach_cpu_fused_2x8ms_mock(vec: _MockV22VecEnv, call_counter: dict[str, int]) -> None:
        """Attach a pure-CPU mirror of `kart_v22_step_2x8ms_kernel` obeying `V22_2X8MS_I32_COLS`/`V22_2X8MS_F32_COLS`."""
        B = vec.envs

        def _mock_fused_2x8ms(
            wk0: torch.Tensor,
            wk1: torch.Tensor,
            *,
            active_mask: torch.Tensor | None = None,
            heavy_wall_slam_kmh: float = 25.0,
            out_i32: torch.Tensor | None = None,
            out_f32: torch.Tensor | None = None,
        ) -> tuple[torch.Tensor, torch.Tensor]:
            call_counter["n"] += 1
            oi = torch.zeros((B, 8), dtype=torch.int32) if out_i32 is None else out_i32
            of = torch.zeros((B, 4), dtype=torch.float32) if out_f32 is None else out_f32
            if active_mask is not None:
                raise AssertionError("V22ToggleEnvAdapter always calls fused 2x8ms with active_mask=None")

            spd_before = vec.live_device.n_pack[57, :B].clone()
            rescues_before = vec.rescues[:B].clone()

            # Sub-tick 0
            vec.step_want_keys(wk0, copy=False, solver_fast=True)
            wall0 = (vec.wall_flag[:B] != 0) | (vec.dec_wall[:B] != 0) | (vec.live_device.f_pack[25, :B] > 0.5)
            spd_mid = vec.live_device.n_pack[57, :B].clone()
            ps_mid = torch.round(vec.live_device.n_pack[35, :B]).to(torch.int32)
            ended0 = vec.ended[:B].clone()
            done0 = ended0 != 0
            sub1_act = (~done0).to(torch.int32)

            # Sub-tick 1 (masked by ~done0 so sub-tick 0 finishers stay frozen!)
            vec.step_want_keys(wk1, copy=False, solver_fast=True, active_mask=sub1_act)
            wall1 = ((vec.wall_flag[:B] != 0) | (vec.dec_wall[:B] != 0) | (vec.live_device.f_pack[25, :B] > 0.5)) & (~done0)
            spd_after = torch.where(done0, spd_mid, vec.live_device.n_pack[57, :B])
            ps_after = torch.where(done0, ps_mid, torch.round(vec.live_device.n_pack[35, :B]).to(torch.int32))
            ended_any = torch.where(done0, ended0, vec.ended[:B])

            any_wall = wall0 | wall1
            wall_hit_count = wall0.to(torch.int32) + wall1.to(torch.int32)
            min_spd = torch.where(done0, spd_mid, torch.minimum(spd_mid, spd_after))
            wall_drop = torch.where(any_wall, torch.clamp(spd_before - min_spd, min=0.0), torch.zeros_like(spd_before))
            w0_drop = torch.where(wall0, torch.clamp(spd_before - spd_mid, min=0.0), torch.zeros_like(spd_before))
            w1_drop = torch.where(wall1, torch.clamp(spd_mid - spd_after, min=0.0), torch.zeros_like(spd_before))
            max_wall_drop = torch.maximum(w0_drop, w1_drop)
            heavy_slam = (any_wall & (wall_drop > float(heavy_wall_slam_kmh))).to(torch.int32)
            step_rescued = torch.clamp(vec.rescues[:B] - rescues_before, min=0)
            grounded_4w_after = (vec.live_device.s["hit"][:B, :4] > 0.5).all(dim=1).to(torch.int32)

            oi[:, 0].copy_(wall_hit_count)
            oi[:, 1].copy_(heavy_slam)
            oi[:, 2].copy_(done0.to(torch.int32))
            oi[:, 3].copy_(ended_any)
            oi[:, 4].copy_(ps_after)
            oi[:, 5].copy_(step_rescued)
            oi[:, 6].copy_(grounded_4w_after)
            oi[:, 7].copy_(ended0)

            of[:, 0].copy_(wall_drop)
            of[:, 1].copy_(max_wall_drop)
            of[:, 2].copy_(spd_after)
            of[:, 3].copy_(spd_before)
            return oi, of

        vec._cuda_native_v22_step_2x8ms = _mock_fused_2x8ms  # type: ignore[attr-defined]

    def test_fused_2x8ms_vs_unfused_exact_parity_telemetry_reset_and_export(self) -> None:
        # 1. Verify KART_V22_FUSED_2X8MS=0 env var disables fused path cleanly
        with mock.patch.dict(os.environ, {"KART_V22_FUSED_2X8MS": "0"}):
            ad_off = V22ToggleEnvAdapter(_MockV22VecEnv(B=2), use_fused_2x8ms=True)
            self.assertFalse(ad_off.use_fused_2x8ms)

        # 2. Construct twin identical envs (auto_reset=True, max_steps=10 -> max_decision_steps=5 -> exercises done==2 too!)
        B = 4
        vec_fused = _MockV22VecEnv(B=B, auto_reset=True, max_steps=10)
        vec_ref = _MockV22VecEnv(B=B, auto_reset=True, max_steps=10)
        for v in (vec_fused, vec_ref):
            v.dual_auto = False
            v.dual_boost_auto = False
        fused_calls = {"n": 0}
        self._attach_cpu_fused_2x8ms_mock(vec_fused, fused_calls)

        ad_fused = V22ToggleEnvAdapter(
            vec_fused,
            key_mode="toggle",
            grounded_boost_guard=True,
            pure_time_reward=True,
            auto_reset=True,
            record_8ms=True,
            use_fused_2x8ms=True,
            heavy_wall_slam_kmh=25.0,
            heavy_wall_slam_coef=2.5,
        )
        ad_ref = V22ToggleEnvAdapter(
            vec_ref,
            key_mode="toggle",
            grounded_boost_guard=True,
            pure_time_reward=True,
            auto_reset=True,
            record_8ms=True,
            use_fused_2x8ms=False,
            heavy_wall_slam_kmh=25.0,
            heavy_wall_slam_coef=2.5,
        )
        o_f0 = ad_fused.reset()
        o_r0 = ad_ref.reset()
        self.assertTrue(torch.equal(o_f0, o_r0))

        ptr_i32_before = ad_fused._v22_2x8ms_i32.data_ptr()
        ptr_f32_before = ad_fused._v22_2x8ms_f32.data_ptr()

        # Inject rich physics events identically into both envs:
        #   step 0 (calls 0,1): env 0 heavy wall slam (-80 km/h) + finish on sub-tick 0!
        #                       env 1 light wall rub (-10 km/h) on sub-tick 1
        #                       env 2 rescue on sub-tick 1 + ps=2
        #                       env 3 airborne (3/4 wheels) attempting Nitro+Exceed+SBoost -> MUST be blocked (airborne_starts==0!)
        for v in (vec_fused, vec_ref):
            v.live_device.n_pack[57, :] = 250.0
            v.live_device.n_pack[34, :] = 0.5  # b50 window active for airborne SBoost audit
            v.live_device.n_pack[35, 0] = 10.0
            v.live_device.n_pack[35, 1] = 3.0
            v.live_device.n_pack[35, 2] = 2.0
            v.live_device.n_pack[35, 3] = 4.0
            v.live_device.s["hit"][3] = torch.tensor([1.0, 1.0, 1.0, 0.0])

            v.force_wall_on_subtick.add((0, 0))
            v.force_speed_kmh_on_subtick[(0, 0)] = 170.0
            v.force_finish_on_subtick[(0, 0)] = 1

            v.force_speed_kmh_on_subtick[(1, 0)] = 250.0
            v.force_wall_on_subtick.add((1, 1))
            v.force_speed_kmh_on_subtick[(1, 1)] = 240.0

            v.force_speed_kmh_on_subtick[(2, 0)] = 230.0
            v.force_speed_kmh_on_subtick[(2, 1)] = 225.0
            v.force_rescue_on_subtick.add((2, 1))

            # Step 2 (calls 4,5): env 1 heavy slam on sub-tick 1 (-60 km/h)
            v.force_speed_kmh_on_subtick[(1, 4)] = 240.0
            v.force_wall_on_subtick.add((1, 5))
            v.force_speed_kmh_on_subtick[(1, 5)] = 180.0

        actions = [
            torch.tensor([[1, 1, 1, 1, 0, 1], [1, 0, 1, 0, 1, 0], [0, 1, 0, 0, 0, 1], [1, 1, 0, 1, 1, 1]], dtype=torch.uint8),
            torch.tensor([[0, 1, 0, 0, 0, 1], [0, 0, 0, 1, 0, 1], [1, 0, 1, 0, 1, 0], [0, 0, 1, 1, 0, 1]], dtype=torch.uint8),
            torch.tensor([[1, 0, 1, 0, 1, 0], [0, 1, 1, 0, 0, 0], [0, 0, 0, 1, 0, 1], [1, 0, 0, 0, 1, 0]], dtype=torch.uint8),
            torch.tensor([[0, 0, 0, 1, 0, 0], [1, 1, 0, 0, 1, 1], [0, 1, 0, 0, 0, 0], [0, 1, 1, 0, 0, 1]], dtype=torch.uint8),
            torch.tensor([[0, 0, 0, 0, 0, 1], [0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0]], dtype=torch.uint8),
            torch.tensor([[1, 0, 0, 1, 0, 1], [0, 1, 0, 0, 0, 0], [1, 1, 0, 0, 1, 0], [0, 0, 0, 1, 0, 0]], dtype=torch.uint8),
        ]

        for step_i, act in enumerate(actions):
            if step_i == 1:
                # Re-ground env 3 on step 1 to verify SBoost_tap + Nitro resume cleanly
                vec_fused.live_device.s["hit"][3] = torch.ones(4)
                vec_ref.live_device.s["hit"][3] = torch.ones(4)

            no_f, fo_f, tail_f = ad_fused.step(act, copy=True)
            no_r, fo_r, tail_r = ad_ref.step(act, copy=True)

            self.assertTrue(torch.equal(no_f, no_r), f"step {step_i}: next_obs mismatch")
            self.assertTrue(torch.equal(fo_f, fo_r), f"step {step_i}: final_obs mismatch")
            self.assertTrue(torch.equal(tail_f, tail_r), f"step {step_i}: tail (rew/done/outcome/dist/steps/ms) mismatch")
            self.assertTrue(torch.equal(ad_fused.episode_wall_hits, ad_ref.episode_wall_hits), f"step {step_i}: wall_hits")
            self.assertTrue(torch.equal(ad_fused.episode_rescues, ad_ref.episode_rescues), f"step {step_i}: rescues")
            self.assertTrue(torch.equal(ad_fused.episode_heavy_wall_slams, ad_ref.episode_heavy_wall_slams), f"step {step_i}: heavy_slams")
            self.assertTrue(torch.equal(ad_fused._last_episode_wall_hits, ad_ref._last_episode_wall_hits))
            self.assertTrue(torch.equal(ad_fused._last_episode_rescues, ad_ref._last_episode_rescues))
            self.assertTrue(torch.equal(ad_fused._last_episode_heavy_wall_slams, ad_ref._last_episode_heavy_wall_slams))
            self.assertTrue(torch.equal(ad_fused.last_wall_drop_kmh, ad_ref.last_wall_drop_kmh), f"step {step_i}: wall_drop")
            self.assertTrue(torch.equal(ad_fused.last_speed_kmh, ad_ref.last_speed_kmh), f"step {step_i}: speed_kmh")
            self.assertTrue(torch.equal(ad_fused.last_physics_state, ad_ref.last_physics_state), f"step {step_i}: physics_state")
            self.assertTrue(torch.equal(ad_fused.last_step_rescued, ad_ref.last_step_rescued), f"step {step_i}: step_rescued")
            self.assertTrue(torch.equal(ad_fused.held_3, ad_ref.held_3))
            self.assertTrue(torch.equal(ad_fused.held_up, ad_ref.held_up))

        self.assertEqual(fused_calls["n"], len(actions))
        self.assertEqual(ad_fused._v22_2x8ms_i32.data_ptr(), ptr_i32_before)
        self.assertEqual(ad_fused._v22_2x8ms_f32.data_ptr(), ptr_f32_before)
        # Strict airborne boost guard preserved 100%!
        self.assertEqual(ad_fused.airborne_starts, 0)
        self.assertEqual(ad_ref.airborne_starts, 0)
        self.assertEqual(ad_fused.airborne_blocked, ad_ref.airborne_blocked)
        self.assertGreater(ad_fused.airborne_blocked, 0)
        self.assertEqual(ad_fused.dual_lr_steps, ad_ref.dual_lr_steps)

        # Byte-for-byte export_strict_8ms_json parity across ALL 4 envs (including env 0 with sub-tick 0 early finish!)
        for ei in range(B):
            doc_f = ad_fused.export_strict_8ms_json(env_idx=ei, strict=True)
            doc_r = ad_ref.export_strict_8ms_json(env_idx=ei, strict=True)
            self.assertEqual(doc_f, doc_r, f"export_strict_8ms_json mismatch on env {ei}")


if __name__ == "__main__":
    unittest.main()
