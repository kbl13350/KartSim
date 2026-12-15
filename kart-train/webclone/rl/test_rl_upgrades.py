#!/usr/bin/env python3
"""V22.8 Pure-CPU Unit & Integration Tests covering the 4 RL Structural Upgrades.

Runs strictly on CPU (`CUDA_VISIBLE_DEVICES=""`) with ZERO CUDA / Triton / GPU execution.
Verifies:
  1. Fix 1: Empirical `progress.csv` entropy hijacking audit + `compute_v22_action_valid_mask`
     zeroing invalid Nitro/Exceed/SBoost entropy gradients + 6-head independent adaptive
     `ent_coef_vec` with annealing & legacy scalar checkpoint compatibility.
  2. Fix 2: Global `adv-norm-scope=rollout` + `adv_std_floor` preventing residual noise
     amplification when EV -> 1, and exact GAE at `T=512 / gamma=0.999 / lam=0.98`.
  3. Fix 3: PBRS time-residual potential shaping (exact telescoping invariance, `done==1` -> 0
     vs `done==2` -> `final_obs`) + dense 160-bucket Go-Explore replay seeding + bidirectional
     ExIt `--exit-feedback-dir` + AWR SIL + online rollout harvesting + `--critic-warmup-rounds`
     zero Actor weight change + fail-closed STRICT Scheme A path guards.
  4. Fix 4: `V22ToggleEnvAdapter(action_repeat=1)` 8ms single-tick step & 1:1 `export_strict_8ms_json`
     + `--teacher-ckpt` KL anchoring gradient + `head_mode="ar6"` causal forward/sample/logp/entropy/grad.
  5. 100% backward compatibility loading the real `93.808s` `best.pt` / `last.pt` with `strict=True`.
"""

from __future__ import annotations

import csv
import inspect
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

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
    export_8ms_replay_json,
)
from rl.train_macro_ppo import (  # noqa: E402
    V22ExitFeedbackScanner,
    V22GoExploreBank,
    V22PBRSTimeShaper,
    V22SelfImitationBuffer,
    _compute_gae_with_truncation_pytorch,
    _ppo_loss_step,
    assert_scheme_a_path,
    bernoulli_kl_divergence,
    build_parser,
    compute_gae_with_truncation,
    compute_go_explore_bucket_score,
    compute_head_target_entropies,
    compute_v22_action_valid_mask,
    decode_8ms_json_want_keys,
    evaluate_v22_actor,
    harvest_rollout_sil_segments,
    load_frozen_teacher_model,
    load_v22_checkpoint,
    normalize_advantages,
    parse_per_head_floats,
    replay_json_on_adapter,
    run_sil_updates,
    run_training,
    save_v22_checkpoint,
    update_per_head_entropy_coefs,
    validate_v22_scheme_a,
    want_keys_8ms_to_v22_actions,
)
from rl.v22_macro_transformer import (  # noqa: E402
    V22_NUM_HEADS,
    V22_NUM_HEADS_RDOWN,
    V22_OBS_DIM,
    V22_OBS_DIM_WITH_RAW_STEER,
    build_v22_model,
    load_v22_state_dict_compat,
)


def _make_mock_adapter(
    *,
    B: int = 4,
    auto_reset: bool = True,
    max_steps: int = 80,
    action_repeat: int = 2,
    enable_rdown_action: bool = False,
    obs_include_raw_steer: bool = False,
    record_8ms: bool = True,
) -> tuple[_MockV22VecEnv, V22ToggleEnvAdapter]:
    env = _MockV22VecEnv(B=B, auto_reset=auto_reset, max_steps=max_steps, official_max_steps=max(max_steps, 4000))
    env.dual_auto = False
    env.dual_boost_auto = False
    adapter = V22ToggleEnvAdapter(
        env,
        key_mode="direct",
        action_repeat=action_repeat,
        enable_rdown_action=enable_rdown_action,
        obs_include_raw_steer=obs_include_raw_steer,
        grounded_boost_guard=True,
        auto_reset=auto_reset,
        record_8ms=record_8ms,
        use_cuda_graph=False,
    )
    return env, adapter


class TestV228Fix1MaskedPerHeadEntropy(unittest.TestCase):
    def test_progress_csv_empirical_entropy_hijacking_audit(self) -> None:
        csv_path = _WEBCLONE_DIR / "local" / "backups" / "a100_v223_s25_emergency" / "progress.csv"
        if not csv_path.is_file():
            self.skipTest(f"Backup progress.csv not found at {csv_path}")
        last_row: dict[str, str] | None = None
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                last_row = row
        self.assertIsNotNone(last_row)
        assert last_row is not None
        r_num = int(last_row["round"])
        self.assertGreaterEqual(r_num, 7000)
        h0 = float(last_row["ent_h0"])
        h1 = float(last_row["ent_h1"])
        h2 = float(last_row["ent_h2"])
        h3 = float(last_row["ent_h3"])
        h4 = float(last_row["ent_h4"])
        h5 = float(last_row["ent_h5"])
        total_ent = float(last_row["entropy"])
        ev = float(last_row["explained_variance"])

        # Confirm Nitro (h3 ~ 0.683) and Exceed (h4 ~ 0.599) hijack >50% of total entropy while SBoost (h5 ~ 0.070) collapses
        self.assertGreater(h3, 0.65)
        self.assertGreater(h4, 0.55)
        self.assertLess(h5, 0.10)
        self.assertGreater((h3 + h4) / max(1e-6, total_ent), 0.50)
        self.assertGreater(ev, 0.99)
        self.assertTrue(all(0.0 <= x <= 0.70 for x in (h0, h1, h2, h3, h4, h5)))

    def test_valid_mask_physics_and_zero_invalid_entropy_gradient(self) -> None:
        obs = torch.zeros((5, V22_OBS_DIM), dtype=torch.float32)
        # Row 0: Grounded, NO nitro, NO exceed, NO sboost -> only [1,1,1,0,0,0]
        obs[0, 116] = 1.0
        # Row 1: Airborne (116=0) even with nitro/exceed/sboost ready -> still [1,1,1,0,0,0]
        obs[1, 116] = 0.0
        obs[1, 24] = 1.0
        obs[1, 30] = 1.0
        obs[1, 88] = 1.0
        # Row 2: Grounded, nitro ready (24=1), exceed ready (30=1), b50 ready (88=1) -> [1,1,1,1,1,1]
        obs[2, 116] = 1.0
        obs[2, 24] = 1.0
        obs[2, 30] = 1.0
        obs[2, 88] = 1.0
        # Row 3: Grounded, nitro available (23=0.5) BUT already freshly full-boosting (19=1, 22=0.9) -> h3=0; start_boost_window (121=1) -> h5=1
        obs[3, 116] = 1.0
        obs[3, 23] = 0.5
        obs[3, 19] = 1.0
        obs[3, 22] = 0.9
        obs[3, 121] = 1.0
        # Row 4: Grounded, ps=3 active nitro in real dual_state==8.0 arming window (obs[90]==0.8) -> h3=1; exceed active (93=1) -> h4=0
        obs[4, 116] = 1.0
        obs[4, 23] = 0.5
        obs[4, 19] = 1.0
        obs[4, 22] = 0.2
        obs[4, 90] = 0.8
        obs[4, 30] = 1.0
        obs[4, 93] = 1.0

        vm = compute_v22_action_valid_mask(obs)
        expected = torch.tensor(
            [
                [1.0, 1.0, 1.0, 0.0, 0.0, 0.0],
                [1.0, 1.0, 1.0, 0.0, 0.0, 0.0],
                [1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
                [1.0, 1.0, 1.0, 0.0, 0.0, 1.0],
                [1.0, 1.0, 1.0, 1.0, 0.0, 0.0],
            ],
            dtype=torch.float32,
        )
        self.assertTrue(torch.equal(vm, expected))

        # Verify entropy bonus gradient on invalid Nitro/Exceed/SBoost heads is STRICTLY ZERO under mask_invalid_entropy=True
        torch.manual_seed(2281)
        model = build_v22_model("simba", preset="lite", use_obs_norm=False)
        invalid_obs = obs[:2].repeat(4, 1)  # all frames have valid_mask[:, 3:6] == 0
        act = torch.zeros((8, V22_NUM_HEADS), dtype=torch.float32)
        old_logp = torch.zeros((8,), dtype=torch.float32)
        old_val = torch.zeros((8,), dtype=torch.float32)
        # Zero advantage so pg_loss gradient is zero; only entropy bonus produces actor_head.bias gradient
        zero_adv = torch.zeros((8,), dtype=torch.float32)
        ret = torch.zeros((8,), dtype=torch.float32)

        model.zero_grad(set_to_none=True)
        loss_masked, _, _, _, _, _ = _ppo_loss_step(
            model,
            invalid_obs,
            act,
            old_logp,
            old_val,
            zero_adv,
            ret,
            autocast_type="cpu",
            use_bf16=False,
            clip_eps=0.2,
            clip_vloss=False,
            vf_coef=0.0,
            ent_coef=0.1,
            normalize_adv_in_mb=False,
            mask_invalid_entropy=True,
        )
        loss_masked.backward()
        head_bias_grad = model.actor_head.bias.grad.detach().clone()
        # Heads 3, 4, 5 MUST have strictly zero gradient from entropy on invalid frames!
        self.assertTrue(torch.equal(head_bias_grad[3:], torch.zeros(3)))

        # On valid frames (row 2), heads 3, 4, 5 MUST receive non-zero entropy gradient when logits != 0
        with torch.no_grad():
            model.actor_head.bias.fill_(1.5)
        model.zero_grad(set_to_none=True)
        valid_obs = obs[2:3].repeat(8, 1)
        loss_valid, _, _, _, _, _ = _ppo_loss_step(
            model,
            valid_obs,
            act,
            old_logp,
            old_val,
            zero_adv,
            ret,
            autocast_type="cpu",
            use_bf16=False,
            clip_eps=0.2,
            clip_vloss=False,
            vf_coef=0.0,
            ent_coef=0.1,
            normalize_adv_in_mb=False,
            mask_invalid_entropy=True,
        )
        loss_valid.backward()
        valid_bias_grad = model.actor_head.bias.grad.detach().clone()
        self.assertTrue(bool((valid_bias_grad[3:].abs() > 1e-5).all().item()))

    def test_per_head_entropy_independent_update_and_annealing(self) -> None:
        start_t = parse_per_head_floats("0.18,0.18,0.16,0.25,0.25,0.22")
        end_t = parse_per_head_floats("0.08,0.08,0.08,0.20,0.20,0.22")
        mid_t = compute_head_target_entropies(start_t, end_t, 0.5)
        self.assertAlmostEqual(mid_t[0], 0.13, places=6)
        self.assertAlmostEqual(mid_t[5], 0.22, places=6)

        init_vec = [0.015] * 6
        # h0..h2 above target -> coef decreases; h3 empty window -> unchanged; h4 below target -> increases; h5 collapsed -> increases
        obs_ent = [0.45, 0.42, 0.25, 0.68, 0.10, 0.05]
        valid_counts = [100.0, 100.0, 100.0, 0.0, 20.0, 15.0]
        upd = update_per_head_entropy_coefs(
            init_vec,
            obs_ent,
            target_entropies=start_t,
            valid_counts=valid_counts,
            ent_min_coef=0.0005,
            ent_max_coef=0.08,
            ent_lr=0.1,
        )
        self.assertLess(upd[0], init_vec[0])
        self.assertLess(upd[1], init_vec[1])
        self.assertLess(upd[2], init_vec[2])
        self.assertAlmostEqual(upd[3], init_vec[3], places=12)  # zero valid frames -> frozen
        self.assertGreater(upd[4], init_vec[4])
        self.assertGreater(upd[5], init_vec[5])


class TestV228Fix2AdvantageNormAndLongHorizonGAE(unittest.TestCase):
    def test_rollout_adv_norm_with_std_floor_prevents_noise_amplification(self) -> None:
        torch.manual_seed(2282)
        # Simulate EV=0.998 tiny residual noise (std ~ 0.002)
        tiny_noise = torch.randn(4096, dtype=torch.float32) * 0.002
        legacy_norm = normalize_advantages(tiny_noise, std_floor=0.0)
        floored_norm = normalize_advantages(tiny_noise, std_floor=0.05)

        self.assertAlmostEqual(float(legacy_norm.std(correction=0).item()), 1.0, places=3)
        self.assertLess(float(floored_norm.std(correction=0).item()), 0.06)

        # When true advantage signal is strong (std = 1.5 >> 0.05), std_floor does not distort it
        strong_sig = torch.randn(4096, dtype=torch.float32) * 1.5
        strong_legacy = normalize_advantages(strong_sig, std_floor=0.0)
        strong_floored = normalize_advantages(strong_sig, std_floor=0.05)
        self.assertLess(float((strong_legacy - strong_floored).abs().max().item()), 1e-5)

        # Verify _ppo_loss_step(..., normalize_adv_in_mb=False) preserves un-renormalized small advantages
        model = build_v22_model("simba", preset="lite", use_obs_norm=False)
        obs = torch.randn(16, V22_OBS_DIM)
        act = torch.randint(0, 2, (16, V22_NUM_HEADS)).float()
        with torch.no_grad():
            logits, val = model(obs)
            old_logp, _ = torch.distributions.Bernoulli(logits=logits).log_prob(act).sum(-1), val
        # Perturb weights slightly so ratio != 1 and pg_loss reflects advantage scale directly
        with torch.no_grad():
            model.actor_head.bias.add_(0.2)
        mb_tiny = tiny_noise[:16]
        _, pg_mb_norm, _, _, _, _ = _ppo_loss_step(
            model, obs, act, old_logp, val, mb_tiny, val,
            autocast_type="cpu", use_bf16=False, clip_eps=0.2, clip_vloss=False,
            vf_coef=0.0, ent_coef=0.0, normalize_adv_in_mb=True, adv_std_floor=0.0,
        )
        _, pg_rollout_norm, _, _, _, _ = _ppo_loss_step(
            model, obs, act, old_logp, val, normalize_advantages(mb_tiny, std_floor=0.05), val,
            autocast_type="cpu", use_bf16=False, clip_eps=0.2, clip_vloss=False,
            vf_coef=0.0, ent_coef=0.0, normalize_adv_in_mb=False,
        )
        self.assertGreater(abs(float(pg_mb_norm.item())), 5.0 * abs(float(pg_rollout_norm.item())))

    def test_long_horizon_gae_t512_gamma0999_lam098_exactness(self) -> None:
        torch.manual_seed(2283)
        T, B = 512, 8
        gamma, lam = 0.999, 0.98
        rew = torch.randn(T, B, dtype=torch.float32) * 0.1
        val = torch.randn(T, B, dtype=torch.float32)
        next_v = torch.randn(B, dtype=torch.float32)
        trunc_v = torch.randn(T, B, dtype=torch.float32)
        dones = torch.zeros(T, B, dtype=torch.int8)
        dones[127, 0] = 1  # natural terminal
        dones[255, 1] = 2  # truncation
        dones[511, 2] = 2  # truncation on last step

        adv, ret = compute_gae_with_truncation(
            rew, val, dones, next_v, trunc_values=trunc_v, gamma=gamma, gae_lambda=lam
        )
        self.assertEqual(tuple(adv.shape), (T, B))
        self.assertTrue(bool(torch.isfinite(adv).all().item()))
        self.assertTrue(bool(torch.isfinite(ret).all().item()))

        # Check exact single-step formulas on terminal (done==1) & truncation (done==2) boundaries
        # At done==1 (t=127, b=0): boot_v=0, gae carry=0 -> adv = r - v
        expected_term = float(rew[127, 0] - val[127, 0])
        self.assertAlmostEqual(float(adv[127, 0].item()), expected_term, places=5)
        # At done==2 (t=255, b=1): boot_v=trunc_v[255,1], gae carry=0 -> adv = r + gamma*trunc_v - v
        expected_trunc = float(rew[255, 1] + gamma * trunc_v[255, 1] - val[255, 1])
        self.assertAlmostEqual(float(adv[255, 1].item()), expected_trunc, places=5)
        # At done==2 on final step (t=511, b=2): uses trunc_v[511,2], NOT next_v[2]
        expected_trunc_last = float(rew[511, 2] + gamma * trunc_v[511, 2] - val[511, 2])
        self.assertAlmostEqual(float(adv[511, 2].item()), expected_trunc_last, places=5)
        # Verify exact parity with reference helper
        adv_ref, ret_ref = _compute_gae_with_truncation_pytorch(
            rew, val, dones, next_v, trunc_values=trunc_v, gamma=gamma, gae_lambda=lam
        )
        self.assertTrue(torch.allclose(adv, adv_ref, atol=1e-6))
        self.assertTrue(torch.allclose(ret, ret_ref, atol=1e-6))


class TestV228Fix3PBRSGoExploreExItWarmupSchemeA(unittest.TestCase):
    def test_pbrs_telescoping_conservation_and_done1_vs_done2(self) -> None:
        # Linear reference profile: 0m -> 0s, 1000m -> 20s (50 m/s)
        prog_seq = np.linspace(0.0, 1000.0, 501)
        time_seq = np.linspace(0.0, 20.0, 501)
        pbrs_coef = 2.5
        gamma = 0.998
        shaper = V22PBRSTimeShaper.from_replay_profile(
            prog_seq,
            time_seq,
            total_len=1000.0,
            pbrs_coef=pbrs_coef,
            gamma=gamma,
            num_bins=2048,
            device="cpu",
        )
        self.assertEqual(shaper.num_bins, 2048)
        # Phi(0) = -2.5 * 20.0 = -50.0; Phi(1000) = 0.0
        self.assertAlmostEqual(float(shaper.potential_from_progress(torch.tensor(0.0)).item()), -50.0, places=3)
        self.assertAlmostEqual(float(shaper.potential_from_progress(torch.tensor(1000.0)).item()), 0.0, places=5)

        # 1. Exact telescoping sum for ANY terminal path (done==1 on last step):
        #    sum_{t=0}^{H-1} gamma^t * (gamma * Phi(s_{t+1}) - Phi(s_t)) == -Phi(s_0)
        for path_progs in (
            [0.0, 150.0, 420.0, 780.0, 1000.0],
            [0.0, 50.0, 300.0, 250.0, 600.0, 900.0, 1000.0],  # includes backtrack!
        ):
            disc_sum = 0.0
            for t in range(len(path_progs) - 1):
                cur_obs = torch.zeros((1, V22_OBS_DIM))
                nxt_obs = torch.zeros((1, V22_OBS_DIM))
                fin_obs = torch.zeros((1, V22_OBS_DIM))
                cur_obs[0, 42] = path_progs[t] / 1000.0
                is_last = (t == len(path_progs) - 2)
                done_c = torch.tensor([1 if is_last else 0], dtype=torch.int8)
                # Even if post-reset next_obs resets to 0 on terminal step, done==1 forces Phi(s_term)=0
                nxt_obs[0, 42] = 0.0 if is_last else (path_progs[t + 1] / 1000.0)
                fin_obs[0, 42] = path_progs[t + 1] / 1000.0
                f_t = float(shaper.compute_shaping_reward(cur_obs, nxt_obs, fin_obs, done_c).item())
                disc_sum += (gamma ** t) * f_t
            expected_tel = -float(shaper.potential_from_progress(torch.tensor(path_progs[0])).item())
            self.assertAlmostEqual(disc_sum, expected_tel, places=4)

        # 2. Truncation boundary (done==2): MUST use final_obs (e.g. 600m), NOT post-reset next_obs (0m)!
        cur_obs = torch.zeros((1, V22_OBS_DIM))
        nxt_obs = torch.zeros((1, V22_OBS_DIM))  # reset to 0m!
        fin_obs = torch.zeros((1, V22_OBS_DIM))
        cur_obs[0, 42] = 0.50  # 500m -> T_rem = 10s -> Phi = -25
        nxt_obs[0, 42] = 0.00  # post-reset 0m -> Phi = -50 (WRONG if used!)
        fin_obs[0, 42] = 0.60  # pre-reset 600m -> T_rem = 8s -> Phi = -20 (CORRECT!)
        f_trunc = float(shaper.compute_shaping_reward(cur_obs, nxt_obs, fin_obs, torch.tensor([2], dtype=torch.int8)).item())
        expected_trunc = gamma * (-20.0) - (-25.0)
        self.assertAlmostEqual(f_trunc, expected_trunc, places=3)

        # Compare against done==1 on same obs -> Phi(s_term)=0 so f_term = 0 - (-25) = +25
        f_term = float(shaper.compute_shaping_reward(cur_obs, nxt_obs, fin_obs, torch.tensor([1], dtype=torch.int8)).item())
        self.assertAlmostEqual(f_term, 25.0, places=3)

    def test_dense_160_bucket_go_explore_seeding_and_exit_feedback_awr(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Build a self-produced 8ms replay JSON long enough to cross >100 buckets of a 160-bucket track
            n_dec = 220
            rng = np.random.default_rng(2284)
            seq = rng.integers(0, 2, size=(n_dec, V22_NUM_HEADS), dtype=np.uint8)
            wk = actions_to_want_keys_8ms(seq, key_mode="direct", action_repeat=2)
            pb_json = td_path / "self_pb_test_8ms.json"
            export_8ms_replay_json(wk, track="village_R01", kart=1636, out_path=pb_json, strict=True)

            env, adapter = _make_mock_adapter(B=2, auto_reset=False, max_steps=1000, action_repeat=2, record_8ms=False)
            # Mark finish at step 215 (call_idx = 215*2 = 430) so replay completes cleanly
            env.force_finish_on_subtick[(0, 430)] = 1

            # Make mock track length match actual mock distance at finish (~1850m) so 215 steps span 0..100% densely
            bank = V22GoExploreBank(num_buckets=160, min_progress=0.05, max_progress=0.95, seed=2284)
            adapter._track_length_m = 1850.0
            rep = replay_json_on_adapter(
                adapter,
                pb_json,
                action_repeat=2,
                key_mode="direct",
                track_length_m=1850.0,
                go_explore_bank=bank,
                capture_go_explore=True,
                device=torch.device("cpu"),
            )
            self.assertTrue(rep["finished"])
            self.assertGreaterEqual(bank.num_populated, 100, f"Expected dense 160-bucket seeding, got {bank.num_populated}")

            # Verify multi-bucket batch restore on a 16-env training adapter
            _, train_adapter = _make_mock_adapter(B=16, auto_reset=True, max_steps=1000, action_repeat=2, record_8ms=False)
            train_adapter.reset()
            n_rest, obs_ref = bank.apply_to_env(train_adapter, num_envs=16, go_explore_frac=0.5, protect_prefix_envs=2)
            self.assertEqual(n_rest, 7)
            self.assertIsNotNone(obs_ref)

            # Verify Bidirectional ExIt Scanner discovers & ingests JSON into SIL, and skips duplicates / .meta.json
            (td_path / "ignored.meta.json").write_text('{"ticks": []}', encoding="utf-8")
            sil_buf = V22SelfImitationBuffer(max_episodes=8, gamma=0.998, device=torch.device("cpu"))
            scanner = V22ExitFeedbackScanner(td_path)
            env._call_counter = 0
            env.force_finish_on_subtick[(0, 430)] = 1
            n1 = scanner.scan_and_ingest(
                adapter,
                sil_buf,
                action_repeat=2,
                key_mode="direct",
                track_length_m=600.0,
                device=torch.device("cpu"),
            )
            self.assertEqual(n1, 1)
            self.assertGreater(sil_buf.num_transitions, 100)
            # Rescan with no new files -> 0 newly ingested
            n2 = scanner.scan_and_ingest(
                adapter,
                sil_buf,
                action_repeat=2,
                key_mode="direct",
                track_length_m=600.0,
                device=torch.device("cpu"),
            )
            self.assertEqual(n2, 0)

            # Verify SIL AWR mode stability (even with huge advantages!) & parameter updates
            model = build_v22_model("simba", preset="lite", use_obs_norm=False)
            opt = torch.optim.Adam(model.parameters(), lr=1e-3)
            w_before = model.actor_head.weight.detach().clone()
            st_awr = run_sil_updates(
                model,
                opt,
                sil_buf,
                sil_coef=0.1,
                sil_epochs=2,
                batch_size=64,
                sil_mode="awr",
                sil_awr_beta=0.5,
                sil_awr_max_weight=20.0,
                device=torch.device("cpu"),
            )
            self.assertTrue(np.isfinite(st_awr["sil_loss"]))
            self.assertGreater(st_awr["sil_updates"], 0.0)
            self.assertFalse(torch.equal(w_before, model.actor_head.weight.detach()))

    def test_online_rollout_sil_harvesting_preserves_clean_finishes(self) -> None:
        buf = V22SelfImitationBuffer(max_episodes=2, gamma=0.99, allow_pre_finish=False, device=torch.device("cpu"))
        # Add 2 clean full finishes
        for i in range(2):
            buf.add_episode(
                torch.randn(10, V22_OBS_DIM),
                torch.randint(0, 2, (10, V22_NUM_HEADS)).float(),
                torch.ones(10),
                score=9900.0 + i,
                clean_finish=True,
            )
        T, B = 32, 4
        obs_b = torch.randn(T, B, V22_OBS_DIM)
        act_b = torch.randint(0, 2, (T, B, V22_NUM_HEADS)).float()
        ret_b = torch.ones(T, B) * 5.0
        adv_b = torch.zeros(T, B)
        done_b = torch.zeros(T, B, dtype=torch.int8)
        clean_b = torch.ones(T, B, dtype=torch.bool)
        # Env 0: clean high adv -> should be harvested!
        adv_b[:, 0] = 2.0
        # Env 1: high adv BUT heavy wall slam in middle -> breaks contiguous >=16 run if at t=15!
        adv_b[:, 1] = 3.0
        clean_b[10, 1] = False
        clean_b[22, 1] = False
        # Env 2: low adv -> rejected
        adv_b[:, 2] = 0.1
        # Env 3: clean high adv -> should be harvested!
        adv_b[:, 3] = 1.5

        added = harvest_rollout_sil_segments(
            obs_b, act_b, ret_b, adv_b, done_b, clean_b, buf, min_adv=0.5, min_seg_len=16, max_segments=4
        )
        self.assertEqual(added, 2)
        self.assertEqual(len(buf.episodes), 2)  # Clean finishes NEVER evicted!
        self.assertEqual(len(buf.segments), 2)
        self.assertEqual(buf.num_transitions, 20 + 64)

    def test_critic_warmup_freezes_actor_weights_strictly_zero_change(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            parser = build_parser()
            args = parser.parse_args(
                [
                    "--arch", "macro_transformer",
                    "--model-preset", "lite",
                    "--device", "cpu",
                    "--no-bf16",
                    "--envs", "4",
                    "--eval-envs", "2",
                    "--rollout-steps", "8",
                    "--minibatch-size", "16",
                    "--ppo-epochs", "2",
                    "--max-rounds", "2",
                    "--eval-every", "10",
                    "--eval-max-steps", "8",
                    "--critic-warmup-rounds", "2",
                    "--out-dir", td,
                ]
            )
            # Run 1 round first to get a checkpoint, then resume for 2 critic-warmup rounds
            args_init = parser.parse_args(
                [
                    "--arch", "macro_transformer",
                    "--model-preset", "lite",
                    "--device", "cpu",
                    "--no-bf16",
                    "--envs", "4",
                    "--eval-envs", "2",
                    "--rollout-steps", "8",
                    "--minibatch-size", "16",
                    "--ppo-epochs", "1",
                    "--max-rounds", "1",
                    "--eval-every", "10",
                    "--eval-max-steps", "8",
                    "--out-dir", td,
                ]
            )
            run_training(
                args_init,
                train_env_factory=lambda: _make_mock_adapter(B=4, auto_reset=True, max_steps=64, record_8ms=False)[1],
                eval_env_factory=lambda: _make_mock_adapter(B=2, auto_reset=False, max_steps=64, record_8ms=False)[1],
            )
            ckpt_before = torch.load(Path(td) / "last.pt", map_location="cpu", weights_only=False)
            sd_before = {k: v.clone() for k, v in ckpt_before["model_state_dict"].items()}

            # Resume for 2 rounds under --critic-warmup-rounds 2
            args.resume = str(Path(td) / "last.pt")
            run_training(
                args,
                train_env_factory=lambda: _make_mock_adapter(B=4, auto_reset=True, max_steps=64, record_8ms=False)[1],
                eval_env_factory=lambda: _make_mock_adapter(B=2, auto_reset=False, max_steps=64, record_8ms=False)[1],
            )
            ckpt_after = torch.load(Path(td) / "last.pt", map_location="cpu", weights_only=False)
            sd_after = ckpt_after["model_state_dict"]

            critic_changed = False
            for k, v_before in sd_before.items():
                v_after = sd_after[k]
                if k.startswith("critic_"):
                    if not torch.equal(v_before, v_after):
                        critic_changed = True
                else:
                    # Actor, macro_encoder, and obs_norm MUST be bit-for-bit identical during critic warmup!
                    self.assertTrue(
                        torch.equal(v_before, v_after),
                        f"Non-critic tensor {k!r} mutated during critic warmup!",
                    )
            self.assertTrue(critic_changed, "Critic parameters must update during critic warmup!")

    def test_scheme_a_forbidden_path_guards(self) -> None:
        parser = build_parser()
        forbidden_samples = (
            "/tmp/oMYSTICo_replay.json",
            "/data/_top6_dataset/best.json",
            "/runs/ksv-ref-track01.json",
            "/mnt/v18_exp_shards/shard0.json",
        )
        for flag in ("--ref-pb-json", "--go-explore-seed-json", "--exit-feedback-dir", "--teacher-ckpt"):
            for bad in forbidden_samples:
                args = parser.parse_args([flag, bad])
                with self.assertRaises(ValueError, msg=f"{flag}={bad} must be blocked by Scheme A"):
                    validate_v22_scheme_a(args)
                with self.assertRaises(ValueError):
                    assert_scheme_a_path(bad, flag_name=flag)
        # Direct APIs must also reject forbidden paths
        for bad in forbidden_samples:
            with self.assertRaises(ValueError):
                decode_8ms_json_want_keys(bad)
            with self.assertRaises(ValueError):
                V22ExitFeedbackScanner(bad)
            with self.assertRaises(ValueError):
                load_frozen_teacher_model(bad, device=torch.device("cpu"))


class TestV228Fix4ActionRepeat1TeacherKLAndAR6(unittest.TestCase):
    def test_adapter_action_repeat_1_8ms_step_and_exact_export(self) -> None:
        env, adapter = _make_mock_adapter(B=2, auto_reset=False, max_steps=40, action_repeat=1, record_8ms=True)
        self.assertEqual(adapter.action_repeat, 1)
        self.assertEqual(adapter.decision_ms, 8)
        adapter.reset()

        seq = np.array(
            [
                [1, 0, 0, 0, 0, 0],
                [1, 1, 1, 0, 0, 1],
                [0, 1, 0, 1, 0, 0],
                [0, 0, 1, 0, 1, 1],
                [1, 0, 0, 0, 0, 0],
            ],
            dtype=np.uint8,
        )
        # Inject wall hit with 40 km/h drop on step 2 (call_idx = 2) for env 0
        env.force_speed_kmh_on_subtick[(0, 1)] = 150.0
        env.force_wall_on_subtick.add((0, 2))
        env.force_speed_kmh_on_subtick[(0, 2)] = 110.0

        for idx, row in enumerate(seq):
            act = torch.as_tensor(np.stack([row, row], axis=0), dtype=torch.uint8)
            obs, fin_obs, tail = adapter.step(act, copy=True)
            self.assertEqual(tuple(obs.shape), (2, V22_OBS_DIM))
            self.assertEqual(tuple(fin_obs.shape), (2, V22_OBS_DIM))
            self.assertEqual(len(env.step_log), idx + 1, "action_repeat=1 must call step_want_keys ONCE per step!")
            self.assertAlmostEqual(float(tail[0, 5].item()), float((idx + 1) * 8), places=3)

        # Heavy wall slam telemetry captured on single 8ms tick (40 km/h drop > 25 km/h)
        self.assertEqual(int(adapter.episode_wall_hits[0].item()), 1)
        self.assertEqual(int(adapter.episode_heavy_wall_slams[0].item()), 1)

        # Export strict=True 8ms JSON: 5 steps -> EXACTLY 5 ticks (1:1), lossless edges roundtrip!
        doc = adapter.export_strict_8ms_json(env_idx=0, strict=True)
        self.assertEqual(doc["numTicks"], len(seq))
        self.assertEqual(doc["timing"]["tickMs"], 8)
        self.assertEqual(doc["timing"]["decisionMs"], 8)
        wk_ref = actions_to_want_keys_8ms(seq, key_mode="direct", action_repeat=1)
        wk_rt = gve.edges_to_want_keys(doc["ticks"], strict=True)
        self.assertTrue(np.array_equal(wk_rt, wk_ref))

        # Round-trip decode via want_keys_8ms_to_v22_actions(..., action_repeat=1)
        act_rt = want_keys_8ms_to_v22_actions(wk_rt, action_repeat=1, key_mode="direct")
        # Step 0 had held_up=0 so sboost_tap=0; steps 1..4 all match exactly
        self.assertTrue(np.array_equal(act_rt, seq))

    def test_teacher_kl_anchoring_gradient_and_8ms_training_loop(self) -> None:
        torch.manual_seed(2285)
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            teacher_path = td_path / "teacher_16ms.pt"
            parser = build_parser()
            t_args = parser.parse_args(["--arch", "simba", "--model-preset", "lite", "--device", "cpu", "--no-bf16"])
            teacher_src = build_v22_model("simba", preset="lite", use_obs_norm=True)
            with torch.no_grad():
                teacher_src.actor_head.bias.copy_(torch.tensor([1.0, -1.0, 0.5, -0.5, 0.2, -0.8]))
            t_opt = torch.optim.Adam(teacher_src.parameters(), lr=1e-3)
            save_v22_checkpoint(teacher_path, model=teacher_src, optimizer=t_opt, args=t_args, state={"round": 1})

            teacher = load_frozen_teacher_model(teacher_path, device=torch.device("cpu"))
            self.assertTrue(all(not p.requires_grad for p in teacher.parameters()))

            student = build_v22_model("simba", preset="lite", use_obs_norm=True)
            obs = torch.randn(16, V22_OBS_DIM)
            act = torch.randint(0, 2, (16, V22_NUM_HEADS)).float()
            with torch.no_grad():
                t_logits = teacher.forward_actor_only(obs)
                s_logits = student.forward_actor_only(obs)
            # Zero KL when identical
            self.assertAlmostEqual(float(bernoulli_kl_divergence(t_logits, t_logits).max().item()), 0.0, places=6)
            # Positive KL when different
            self.assertGreater(float(bernoulli_kl_divergence(s_logits, t_logits).mean().item()), 0.01)

            # Verify KL anchoring produces non-zero gradient pulling student toward teacher even with zero adv/vf/ent
            student.zero_grad(set_to_none=True)
            loss_kl, _, _, _, _, _ = _ppo_loss_step(
                student,
                obs,
                act,
                torch.zeros(16),
                torch.zeros(16),
                torch.zeros(16),
                torch.zeros(16),
                autocast_type="cpu",
                use_bf16=False,
                clip_eps=0.2,
                clip_vloss=False,
                vf_coef=0.0,
                ent_coef=0.0,
                normalize_adv_in_mb=False,
                teacher_logits=t_logits,
                teacher_kl_coef=0.2,
            )
            self.assertGreater(float(loss_kl.item()), 0.0)
            loss_kl.backward()
            self.assertIsNotNone(student.actor_head.bias.grad)
            self.assertGreater(float(student.actor_head.bias.grad.abs().sum().item()), 1e-4)

            # End-to-end 1-round 8ms (action_repeat=1) training with teacher KL anchoring
            run_args = parser.parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--action-repeat", "1",
                    "--teacher-ckpt", str(teacher_path),
                    "--teacher-kl-coef", "0.05",
                    "--mask-invalid-entropy",
                    "--per-head-entropy",
                    "--adv-norm-scope", "rollout",
                    "--adv-std-floor", "0.05",
                    "--device", "cpu",
                    "--no-bf16",
                    "--envs", "4",
                    "--eval-envs", "2",
                    "--rollout-steps", "8",
                    "--minibatch-size", "16",
                    "--ppo-epochs", "1",
                    "--max-rounds", "1",
                    "--eval-max-steps", "8",
                    "--out-dir", str(td_path / "run_8ms"),
                ]
            )
            res = run_training(
                run_args,
                train_env_factory=lambda: _make_mock_adapter(B=4, auto_reset=True, max_steps=32, action_repeat=1, record_8ms=False)[1],
                eval_env_factory=lambda: _make_mock_adapter(B=2, auto_reset=False, max_steps=32, action_repeat=1, record_8ms=True)[1],
            )
            self.assertEqual(res["rounds_completed"], 1)
            self.assertEqual(len(res["ent_coef_vec"]), 6)

    def test_ar6_autoregressive_head_causality_sampling_eval_and_training(self) -> None:
        torch.manual_seed(2286)
        for arch in ("macro_transformer", "simba"):
            model = build_v22_model(arch, preset="lite", use_obs_norm=True, head_mode="ar6", ar_hidden=32)
            model.update_obs_norm(torch.randn(16, V22_OBS_DIM))
            model.eval()
            obs = torch.randn(12, V22_OBS_DIM)

            # 1. Verify sample_actions_and_logp skips Critic trunk completely
            critic_calls = {"n": 0}
            h_c = model.critic_trunk.register_forward_hook(lambda *_a: critic_calls.__setitem__("n", critic_calls["n"] + 1))
            try:
                with torch.no_grad():
                    act_s, logp_s, hent_s, logits_s = model.sample_actions_and_logp(obs, deterministic=False)
                self.assertEqual(critic_calls["n"], 0, f"{arch}/ar6 sample_actions_and_logp must skip Critic!")
            finally:
                h_c.remove()

            # 2. Exact parity between autoregressive sampling logits/logp/ent and teacher-forced evaluate_actions
            with torch.no_grad():
                logp_e, tot_ent_e, val_e, hent_e, logits_e = model.evaluate_actions(obs, act_s)
                logits_ao = model.forward_actor_only(obs, actions=act_s)
            self.assertTrue(torch.allclose(logits_s, logits_e, atol=1e-5), f"{arch}/ar6 logits mismatch")
            self.assertTrue(torch.allclose(logits_s, logits_ao, atol=1e-5), f"{arch}/ar6 actor_only mismatch")
            self.assertTrue(torch.allclose(logp_s, logp_e, atol=1e-5), f"{arch}/ar6 logp mismatch")
            self.assertTrue(torch.allclose(hent_s, hent_e, atol=1e-5), f"{arch}/ar6 head_ent mismatch")
            self.assertTrue(torch.allclose(hent_e.sum(dim=-1), tot_ent_e, atol=1e-5))
            self.assertEqual(val_e.dtype, torch.float32)

            # 3. Strict causality check: flipping a_0 MUST NOT affect logit_0, MUST affect downstream logits (1..5)
            act_a = torch.zeros((12, V22_NUM_HEADS), dtype=torch.float32)
            act_b = act_a.clone()
            act_b[:, 0] = 1.0
            with torch.no_grad():
                la = model.forward_actor_only(obs, actions=act_a)
                lb = model.forward_actor_only(obs, actions=act_b)
            self.assertTrue(torch.equal(la[:, 0], lb[:, 0]), "Head 0 must NOT depend on a_0!")
            self.assertGreater(float((la[:, 1:] - lb[:, 1:]).abs().max().item()), 1e-6, "Downstream heads must condition on a_0!")

            # Flipping a_5 MUST NOT affect heads 0..5 logits at all!
            act_c = act_a.clone()
            act_c[:, 5] = 1.0
            with torch.no_grad():
                lc = model.forward_actor_only(obs, actions=act_c)
            self.assertTrue(torch.equal(la, lc), "No head may depend on future/self action a_5!")

            # 4. Backward gradients flow cleanly into actor_ar_head, actor_trunk, and critic_head
            model.train()
            model.zero_grad(set_to_none=True)
            logp_g, tot_ent_g, val_g, _, _ = model.evaluate_actions(obs, act_s)
            loss_g = -logp_g.mean() - 0.01 * tot_ent_g.mean() + 0.5 * (val_g ** 2).mean()
            loss_g.backward()
            for name, p in model.named_parameters():
                if name.startswith("actor_ar_head."):
                    self.assertIsNotNone(p.grad, f"Missing grad on {name}")
                    self.assertTrue(bool(torch.isfinite(p.grad).all().item()))

        # 5. End-to-end 1-round training + eval with --head-mode ar6
        with tempfile.TemporaryDirectory() as td:
            parser = build_parser()
            args = parser.parse_args(
                [
                    "--arch", "macro_transformer",
                    "--model-preset", "lite",
                    "--head-mode", "ar6",
                    "--mask-invalid-entropy",
                    "--per-head-entropy",
                    "--adv-norm-scope", "rollout",
                    "--device", "cpu",
                    "--no-bf16",
                    "--envs", "4",
                    "--eval-envs", "2",
                    "--rollout-steps", "8",
                    "--minibatch-size", "16",
                    "--ppo-epochs", "1",
                    "--max-rounds", "1",
                    "--eval-max-steps", "8",
                    "--out-dir", td,
                ]
            )
            res = run_training(
                args,
                train_env_factory=lambda: _make_mock_adapter(B=4, auto_reset=True, max_steps=32, record_8ms=False)[1],
                eval_env_factory=lambda: _make_mock_adapter(B=2, auto_reset=False, max_steps=32, record_8ms=False)[1],
            )
            self.assertEqual(res["rounds_completed"], 1)


class TestV228LegacyCheckpointCompat(unittest.TestCase):
    def test_load_real_93808s_best_and_last_strict_true(self) -> None:
        backup_dir = _WEBCLONE_DIR / "local" / "backups" / "a100_v223_s25_emergency"
        best_pt = backup_dir / "best.pt"
        last_pt = backup_dir / "last.pt"
        if not best_pt.is_file():
            self.skipTest(f"Legacy 93.808s checkpoint not found at {best_pt}")

        for ckpt_path in (best_pt, last_pt):
            if not ckpt_path.is_file():
                continue
            model = build_v22_model("macro_transformer", preset="default", use_obs_norm=True)
            opt = torch.optim.Adam(model.parameters(), lr=3e-4)
            state = load_v22_checkpoint(ckpt_path, model=model, optimizer=opt, device=torch.device("cpu"))
            self.assertIsInstance(state, dict)
            # Also verify frozen teacher loader works with strict=True on legacy checkpoint!
            teacher = load_frozen_teacher_model(ckpt_path, device=torch.device("cpu"))
            obs = torch.randn(4, V22_OBS_DIM)
            with torch.no_grad():
                logits, val = model(obs)
                t_logits = teacher.forward_actor_only(obs)
                act_f, logp, hent, _ = model.sample_actions_and_logp(obs, deterministic=True)
            self.assertTrue(torch.allclose(logits, t_logits, atol=1e-6))
            self.assertTrue(bool(torch.isfinite(logits).all().item()))
            self.assertTrue(bool(torch.isfinite(val).all().item()))
            self.assertTrue(bool(torch.isfinite(logp).all().item()))
            self.assertTrue(bool(torch.isfinite(hent).all().item()))
            self.assertEqual(tuple(act_f.shape), (4, V22_NUM_HEADS))


class TestV228AdditionsABCD(unittest.TestCase):
    def test_addition_a_rdown_8head_strict_edges_and_entropy_mask(self) -> None:
        # Exercise ALL (prev_L, prev_R) transitions with RDown_L (col 6) and RDown_R (col 7) while Drift=1
        env, adapter = _make_mock_adapter(
            B=1,
            auto_reset=False,
            max_steps=100,
            action_repeat=2,
            enable_rdown_action=True,
            obs_include_raw_steer=True,
            record_8ms=True,
        )
        self.assertEqual(adapter.num_heads, 8)
        self.assertEqual(adapter.obs_dim, 123)
        obs0 = adapter.reset()
        self.assertEqual(tuple(obs0.shape), (1, 123))
        self.assertAlmostEqual(float(obs0[0, 122].item()), 0.0, places=6)

        seq8 = np.array(
            [
                [1, 0, 1, 0, 0, 0, 0, 0],  # L+Drift -> raw_st = +1
                [1, 1, 1, 0, 0, 0, 0, 0],  # press R while L held -> L+R+Drift, raw_st = -1 (later press wins!)
                [1, 1, 1, 0, 0, 0, 1, 0],  # RDown_L while (prev_L=1, prev_R=1) -> wk0[2]=2, wk0[3]=1, raw_st=+1
                [1, 1, 1, 0, 0, 0, 0, 1],  # RDown_R while (prev_L=1, prev_R=1) -> wk0[2]=1, wk0[3]=2, raw_st=-1
                [0, 0, 1, 0, 0, 0, 0, 0],  # V23.1 dual-hold anti-drift-break latch: Shift=1 keeps L=1,R=1 -> raw_st=-1!
                [0, 0, 0, 0, 0, 0, 1, 0],  # Drift=0 releases latch & ignores RDown_L -> L=0, R=0, raw_st=0
                [0, 0, 1, 0, 0, 0, 1, 0],  # RDown_L from (0,0) -> wk0[2]=2, wk0[3]=1, raw_st=+1
                [0, 0, 0, 0, 0, 0, 0, 0],  # Drift=0 releases latch -> L=0, R=0, raw_st=0
                [0, 1, 1, 0, 0, 0, 0, 0],  # R+Drift -> raw_st=-1
                [0, 0, 1, 0, 0, 0, 0, 1],  # RDown_R from (0,1) -> wk0[2]=1, wk0[3]=2, raw_st=-1
                [1, 0, 1, 0, 0, 0, 0, 0],  # V23.1 latch: Shift=1 keeps L=1,R=1 -> raw_st=-1 (no drift break!)
                [1, 0, 0, 0, 0, 0, 0, 0],  # Drift=0 releases latch -> L=1, R=0, raw_st=+1
                [0, 0, 1, 0, 0, 0, 1, 0],  # RDown_L from (1,0) -> wk0[2]=2, wk0[3]=1, raw_st=+1
            ],
            dtype=np.uint8,
        )
        expected_raw_st = [1.0, -1.0, 1.0, -1.0, -1.0, 0.0, 1.0, 0.0, -1.0, -1.0, -1.0, 1.0, 1.0]
        for step_i, row in enumerate(seq8):
            obs, _, _ = adapter.step(torch.as_tensor(row[None, :], dtype=torch.uint8), copy=True)
            self.assertAlmostEqual(
                float(obs[0, 122].item()),
                expected_raw_st[step_i],
                places=5,
                msg=f"step {step_i}: raw_steer_sign mismatch",
            )
            self.assertAlmostEqual(float(adapter.raw_steer_sign[0].item()), expected_raw_st[step_i], places=5)

        self.assertEqual(adapter.rdown_l_steps, 3)
        self.assertEqual(adapter.rdown_r_steps, 2)

        # Verify strict=True 8ms edge JSON lossless round-trip AND exact parity with functional actions_to_want_keys_8ms!
        doc = adapter.export_strict_8ms_json(env_idx=0, strict=True)
        wk_rt = gve.edges_to_want_keys(doc["ticks"], strict=True)
        wk_ref = actions_to_want_keys_8ms(seq8, key_mode="direct", action_repeat=2, enable_rdown_action=True)
        self.assertTrue(np.array_equal(wk_rt, wk_ref))
        # Confirm genuine #313 repeat_down values (wk[:,2]==2 and wk[:,3]==2) exist in the exported 8ms stream!
        self.assertTrue(bool((wk_rt[:, 2] == 2).any()))
        self.assertTrue(bool((wk_rt[:, 3] == 2).any()))

        # Verify 8-head valid_mask masks RDown_L/R outside drift (obs[13]==0) and enables during drift (obs[13]==1)
        obs_m = torch.zeros((2, 123), dtype=torch.float32)
        obs_m[0, 13] = 0.0  # not drifting
        obs_m[1, 13] = 1.0  # drifting
        vm8 = compute_v22_action_valid_mask(obs_m, num_heads=8)
        self.assertEqual(tuple(vm8.shape), (2, 8))
        self.assertTrue(torch.equal(vm8[0, 6:8], torch.tensor([0.0, 0.0])))
        self.assertTrue(torch.equal(vm8[1, 6:8], torch.tensor([1.0, 1.0])))

    def test_addition_ab_hotstart_122_6h_to_123_8h_zero_drift_from_93808s_ckpt(self) -> None:
        backup_best = _WEBCLONE_DIR / "local" / "backups" / "a100_v223_s25_emergency" / "best.pt"
        if backup_best.is_file():
            ckpt = torch.load(backup_best, map_location="cpu", weights_only=False)
            sd_old = ckpt["model_state_dict"]
            preset = "default"
        else:
            src_m = build_v22_model("macro_transformer", preset="lite", obs_dim=122, num_heads=6)
            sd_old = src_m.state_dict()
            preset = "lite"

        model_122_6 = build_v22_model("macro_transformer", preset=preset, obs_dim=122, num_heads=6)
        model_122_6.load_state_dict(sd_old, strict=True)
        model_122_6.eval()

        model_123_8 = build_v22_model("macro_transformer", preset=preset, obs_dim=123, num_heads=8)
        info = load_v22_state_dict_compat(model_123_8, sd_old, strict=True, rdown_init_bias=-3.0)
        self.assertTrue(info["expanded_heads"])
        self.assertTrue(info["expanded_obs"])
        model_123_8.eval()

        torch.manual_seed(2287)
        obs_122 = torch.randn(4, 122, dtype=torch.float32)
        for rs_val in (-1.0, 0.0, 1.0):
            obs_123 = torch.cat([obs_122, torch.full((4, 1), rs_val, dtype=torch.float32)], dim=-1)
            with torch.no_grad():
                l6, v6 = model_122_6(obs_122)
                l8, v8 = model_123_8(obs_123)
            # First 6 logits and Critic value MUST be bit-identical regardless of raw_steer_sign!
            self.assertTrue(torch.allclose(l8[:, :6], l6, atol=1e-5))
            self.assertTrue(torch.allclose(v8, v6, atol=1e-5))
            # Newly added RDown_L/R heads MUST initialize to bias = -3.0 (zero weights)!
            self.assertTrue(torch.allclose(l8[:, 6:8], torch.full((4, 2), -3.0), atol=1e-6))

        # Verify Go-Explore snapshot preserves raw_steer_sign with 0 drift across restore
        _, src_ad = _make_mock_adapter(B=2, auto_reset=False, obs_include_raw_steer=True, record_8ms=False)
        src_ad.reset()
        # Env 0: L then L+R -> raw_steer_sign = -1; Env 1: L only -> +1
        src_ad.step(torch.tensor([[1, 0, 0, 0, 0, 0], [1, 0, 0, 0, 0, 0]], dtype=torch.uint8))
        src_ad.step(torch.tensor([[1, 1, 0, 0, 0, 0], [1, 0, 0, 0, 0, 0]], dtype=torch.uint8))
        self.assertAlmostEqual(float(src_ad.raw_steer_sign[0].item()), -1.0, places=5)
        self.assertAlmostEqual(float(src_ad.raw_steer_sign[1].item()), 1.0, places=5)
        snap = src_ad.capture_go_explore_snapshot([0, 1])

        _, dst_ad = _make_mock_adapter(B=2, auto_reset=False, obs_include_raw_steer=True, record_8ms=False)
        dst_ad.reset()
        dst_ad.restore_go_explore_snapshot(snap, src_indices=[0, 1], dst_indices=[1, 0], recompute_obs=True)
        self.assertAlmostEqual(float(dst_ad.raw_steer_sign[1].item()), -1.0, places=5)
        self.assertAlmostEqual(float(dst_ad.raw_steer_sign[0].item()), 1.0, places=5)
        self.assertAlmostEqual(float(dst_ad.obs_buf[1, 122].item()), -1.0, places=5)
        self.assertAlmostEqual(float(dst_ad.obs_buf[0, 122].item()), 1.0, places=5)

    def test_addition_c_weakspots_zero_crash_speed_deficit_and_go_explore_scoring(self) -> None:
        # 1. Pace-normalized Go-Explore bucket score: fast car at bucket head beats slow car at bucket tail!
        s_fast_head = compute_go_explore_bucket_score(dist_m=205.0, elapsed_s=2.60, nominal_speed_mps=75.0)
        s_slow_tail = compute_go_explore_bucket_score(dist_m=248.0, elapsed_s=3.50, nominal_speed_mps=75.0)
        self.assertGreater(s_fast_head, s_slow_tail)

        # 2. Eval Go-Explore capture selects fastest clean sampled slot (slot 1) over slower deterministic slot 0!
        env, eval_ad = _make_mock_adapter(B=2, auto_reset=False, max_steps=120, record_8ms=False)
        eval_ad._track_length_m = 40.0
        # Make slot 1 finish earlier (call_idx=20 -> 10 steps) and faster than slot 0 (call_idx=36 -> 18 steps)
        env.force_finish_on_subtick[(1, 20)] = 1
        env.force_finish_on_subtick[(0, 36)] = 1

        class _BiasModel(torch.nn.Module):
            def __init__(self) -> None:
                super().__init__()
                self.num_heads = 6
                self.head_mode = "independent"

            def forward_actor_only(self, obs: torch.Tensor) -> torch.Tensor:
                # Slot 0 outputs low logits (no boost -> slower), slot 1 outputs high logits (boost -> faster!)
                out = torch.full((obs.shape[0], 6), -6.0, device=obs.device)
                if obs.shape[0] > 1:
                    out[1, 3] = 6.0  # nitro on slot 1 -> higher speed & further progress!
                    out[1, 4] = 6.0
                return out

        bank = V22GoExploreBank(num_buckets=20, min_progress=0.05, max_progress=0.95, seed=2288)
        rep = evaluate_v22_actor(
            _BiasModel(),
            eval_ad,
            eval_envs=2,
            max_steps=25,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=40.0,
            go_explore_bank=bank,
            capture_go_explore=True,
            eval_sync_stride=1,
        )
        self.assertEqual(rep.best_clean_slot, 1)
        self.assertGreater(bank.num_populated, 0)
        self.assertTrue(any(e.source_tag == "eval_best_clean" for e in bank.entries.values()))

        # 3. Zero-crash WeakSpots: verify slow speed produces >0 bucket_loss even with 0 wall hits / 0 rescues / 0 fails!
        with tempfile.TemporaryDirectory() as td:
            parser = build_parser()
            args = parser.parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--device", "cpu",
                    "--no-bf16",
                    "--envs", "4",
                    "--eval-envs", "2",
                    "--rollout-steps", "16",
                    "--minibatch-size", "16",
                    "--ppo-epochs", "1",
                    "--max-rounds", "1",
                    "--eval-max-steps", "8",
                    "--go-explore-buckets", "10",
                    "--out-dir", td,
                ]
            )
            tr_env, tr_ad = _make_mock_adapter(B=4, auto_reset=True, max_steps=200, record_8ms=False)
            tr_ad._track_length_m = 20.0
            # Zero walls/rescues/fails, but make env 0..1 fast (250 km/h) and env 2..3 slow (120 km/h)
            for c_idx in range(40):
                tr_env.force_speed_kmh_on_subtick[(0, c_idx)] = 250.0
                tr_env.force_speed_kmh_on_subtick[(1, c_idx)] = 250.0
                tr_env.force_speed_kmh_on_subtick[(2, c_idx)] = 120.0
                tr_env.force_speed_kmh_on_subtick[(3, c_idx)] = 120.0
            run_training(
                args,
                train_env_factory=lambda: tr_ad,
                eval_env_factory=lambda: _make_mock_adapter(B=2, auto_reset=False, max_steps=64, record_8ms=False)[1],
            )
            ckpt = torch.load(Path(td) / "last.pt", map_location="cpu", weights_only=False)
            weak_loss = ckpt["state"]["weak_bucket_loss"]
            self.assertGreater(sum(weak_loss), 0.0, "Zero-crash speed deficit must populate WeakSpots bucket_loss!")

    def test_addition_d_go_explore_on_done_never_interrupts_running_envs(self) -> None:
        # Build a self-produced JSON to pre-seed Go-Explore buckets
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            seq = np.zeros((30, V22_NUM_HEADS), dtype=np.uint8)
            seq[:, 0] = 1
            wk = actions_to_want_keys_8ms(seq, key_mode="direct", action_repeat=2)
            seed_json = td_path / "seed_self_8ms.json"
            export_8ms_replay_json(wk, track="village_R01", kart=1636, out_path=seed_json, strict=True)

            tr_env, tr_ad = _make_mock_adapter(B=8, auto_reset=True, max_steps=2000, record_8ms=False)
            tr_ad._track_length_m = 40.0
            ev_env, ev_ad = _make_mock_adapter(B=2, auto_reset=False, max_steps=2000, record_8ms=False)
            ev_ad._track_length_m = 40.0

            restore_events: list[tuple[int, list[int]]] = []
            orig_restore = tr_ad.restore_go_explore_snapshot

            def _tracking_restore(snapshot: dict[str, Any], *, src_indices: Any = None, dst_indices: Any = None, **kw: Any):
                dst_l = [int(x) for x in (dst_indices if dst_indices is not None else [])]
                restore_events.append((len(tr_env.step_log), dst_l))
                return orig_restore(snapshot, src_indices=src_indices, dst_indices=dst_indices, **kw)

            tr_ad.restore_go_explore_snapshot = _tracking_restore  # type: ignore[method-assign]

            # Force env 5 to naturally finish on round 2 step 3 (global step = 8 + 3 = 11 -> subtick call_idx = 22)
            # All other envs (0..4, 6..7) NEVER finish across all 3 rounds!
            tr_env.force_finish_on_subtick[(5, 22)] = 1

            parser = build_parser()
            args = parser.parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--device", "cpu",
                    "--no-bf16",
                    "--envs", "8",
                    "--eval-envs", "2",
                    "--rollout-steps", "8",
                    "--minibatch-size", "16",
                    "--ppo-epochs", "1",
                    "--max-rounds", "3",
                    "--eval-every", "10",
                    "--eval-max-steps", "8",
                    "--go-explore-frac", "1.0",
                    "--go-explore-buckets", "10",
                    "--go-explore-seed-json", str(seed_json),
                    "--go-explore-on-done",
                    "--out-dir", str(td_path / "run_on_done"),
                ]
            )
            run_training(
                args,
                train_env_factory=lambda: tr_ad,
                eval_env_factory=lambda: ev_ad,
            )

            # Event 0: one-time cold-start scatter at step_log=0 (round 1 start, before any env has driven)
            # Event 1: ONLY env [5] when env 5 naturally finished at call_idx=22!
            # ZERO mid-run restores at round 2 start or round 3 start on active envs 0..4, 6..7!
            post_start_restores = [(s_log, dst) for (s_log, dst) in restore_events if s_log > 0]
            self.assertEqual(len(post_start_restores), 1, f"Expected ONLY natural-done restore, got {restore_events}")
            self.assertEqual(post_start_restores[0][1], [5], "Only naturally finished env 5 may be Go-Explore restored!")


if __name__ == "__main__":
    unittest.main(verbosity=2)
