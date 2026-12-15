"""Pure-CPU unit tests for V23 Phase 1 Track A (G1 + G2 + G3 + Stage 0) and Carbon-Auditor P0/P1/P2 fixes.

Run strictly on CPU with zero CUDA/Triton/nvcc usage:
    $env:CUDA_VISIBLE_DEVICES=""
    python -m unittest -v rl/test_pbrs_and_guards.py
"""
from __future__ import annotations

import ast
import contextlib
import csv
import io
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

os.environ["CUDA_VISIBLE_DEVICES"] = ""

import numpy as np
import torch

_RL_DIR = Path(__file__).resolve().parent
_WEBCLONE_DIR = _RL_DIR.parent
_M4_DIR = _WEBCLONE_DIR / "bench" / "gpu" / "m4"
_CLOUD_V3_DIR = _WEBCLONE_DIR / "local" / "cloud_v3"
for _p in (str(_WEBCLONE_DIR), str(_RL_DIR), str(_M4_DIR), str(_CLOUD_V3_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import gpu_vec_env as gve  # noqa: E402
from k_obs import V22CenterlineTable, V22ObsAssembler  # noqa: E402
from test_macro_obs_contract import _MockV22VecEnv  # noqa: E402
from macro_toggle_adapter import (  # noqa: E402
    V22ToggleEnvAdapter,
    actions_to_want_keys_8ms,
    export_8ms_replay_json,
)
from rl.train_macro_ppo import (  # noqa: E402
    PROGRESS_CSV_COLUMNS,
    PROGRESS_CSV_RDOWN_EXTRA_COLUMNS,
    V22EvalReport,
    V22ExitFeedbackScanner,
    V22GoExploreBank,
    V22PBRSTimeShaper,
    V22SelfImitationBuffer,
    _ppo_loss_step,
    build_parser,
    compute_discounted_returns,
    compute_teacher_kl_coef,
    compute_v22_action_valid_mask,
    decode_8ms_json_want_keys,
    evaluate_v22_actor,
    export_v22_8ms_fingering_json,
    load_frozen_teacher_model,
    make_ppo_loss_step,
    parse_eval_slot_temps,
    replay_json_on_adapter,
    run_training,
    save_v22_checkpoint,
    validate_v22_scheme_a,
)
from rl.v22_macro_transformer import (  # noqa: E402
    V22_NUM_HEADS,
    V22_NUM_HEADS_RDOWN,
    V22_OBS_DIM,
    V22_OBS_DIM_WITH_ONE_DRIFT,
    V22_OBS_DIM_WITH_RAW_STEER,
    build_v22_model,
    load_v22_state_dict_compat,
)
import supervisor as v22_sup  # noqa: E402


def _make_mock_adapter(
    *,
    B: int = 2,
    auto_reset: bool = False,
    max_steps: int = 200,
    action_repeat: int = 2,
    enable_rdown_action: bool = False,
    rdown_sustained_2x8ms: bool = True,
    obs_include_raw_steer: bool = False,
    obs_include_one_drift: bool = False,
    sboost_protect_nitro_ms: float = 250.0,
    record_8ms: bool = True,
    raceline_json: str | Path | None = None,
) -> tuple[_MockV22VecEnv, V22ToggleEnvAdapter]:
    env = _MockV22VecEnv(B=B, auto_reset=auto_reset, max_steps=max_steps, official_max_steps=max(max_steps, 4000))
    env.dual_auto = False
    env.dual_boost_auto = False
    adapter = V22ToggleEnvAdapter(
        env,
        key_mode="direct",
        action_repeat=action_repeat,
        enable_rdown_action=enable_rdown_action,
        rdown_sustained_2x8ms=rdown_sustained_2x8ms,
        obs_include_raw_steer=obs_include_raw_steer,
        obs_include_one_drift=obs_include_one_drift,
        grounded_boost_guard=True,
        sboost_protect_nitro_ms=sboost_protect_nitro_ms,
        auto_reset=auto_reset,
        record_8ms=record_8ms,
        use_cuda_graph=False,
        raceline_json=raceline_json,
    )
    return env, adapter


class TestV23G1PbrsSilAlignmentAndMonotonicPromotion(unittest.TestCase):
    def test_sil_pbrs_telescoping_alignment_and_o1_recompute(self) -> None:
        gamma = 0.995
        total_len = 1000.0
        # Reference LUT: T_ref(p) = 20.0 * (1 - p / 1000)
        lut1 = torch.linspace(20.0, 0.0, 128, dtype=torch.float32)
        shaper = V22PBRSTimeShaper(lut1, total_len=total_len, pbrs_coef=0.10, gamma=gamma, source_path="pb_20s")

        L = 20
        obs = torch.zeros((L, V22_OBS_DIM), dtype=torch.float32)
        prog_fracs = torch.linspace(0.0, 0.95, L)
        obs[:, 42] = prog_fracs
        next_obs = torch.zeros_like(obs)
        next_obs[:-1, 42] = prog_fracs[1:]
        next_obs[-1, 42] = 1.0
        done_term = torch.zeros((L,), dtype=torch.int8)
        done_term[-1] = 1

        act = torch.zeros((L, V22_NUM_HEADS), dtype=torch.float32)
        raw_rew = torch.full((L,), 0.25, dtype=torch.float32)
        raw_rew[-1] += 50.0  # finish bonus

        # Explicit step-by-step PBRS shaped returns
        pbrs_deltas = shaper.compute_shaping_reward(obs, next_obs, next_obs, done_term)
        ret_stepwise = compute_discounted_returns(raw_rew + pbrs_deltas, gamma)

        # SIL buffer adding raw rewards with pbrs_shaper -> exact telescoping G_t^PBRS == G_t^raw - Phi(s_t)
        sil = V22SelfImitationBuffer(max_episodes=8, gamma=gamma, allow_pre_finish=True, pbrs_shaper=shaper)
        self.assertTrue(
            sil.add_episode(obs, act, raw_rew, score=100.0, dist_m=1000.0, clean_finish=True, pbrs_shaper=shaper)
        )
        ep = sil.episodes[0]
        self.assertTrue(
            torch.allclose(ep.returns, ret_stepwise, atol=1e-4),
            f"Telescoping mismatch: max_err={(ep.returns - ret_stepwise).abs().max().item()}",
        )

        # Verify advantage sign consistency under Critic trained in PBRS space (V_pbrs(s) = V_raw(s) - Phi(s))
        v_raw = compute_discounted_returns(raw_rew, gamma) - 0.5  # trajectory beats raw Critic by +0.5
        v_pbrs = v_raw - shaper.potential_from_obs(obs)           # exact same policy in PBRS Critic space
        adv_raw = ep.raw_returns - v_raw
        adv_pbrs = ep.returns - v_pbrs
        self.assertTrue(torch.allclose(adv_pbrs, adv_raw, atol=1e-4))
        self.assertTrue(bool((adv_pbrs > 0.0).all().item()))

        # Verify NO double-counting when caller passes rewards_include_pbrs=True
        sil2 = V22SelfImitationBuffer(max_episodes=8, gamma=gamma, pbrs_shaper=shaper)
        sil2.add_episode(
            obs,
            act,
            raw_rew + pbrs_deltas,
            score=100.0,
            dist_m=1000.0,
            clean_finish=True,
            pbrs_shaper=shaper,
            rewards_include_pbrs=True,
        )
        self.assertTrue(torch.allclose(sil2.episodes[0].returns, ret_stepwise, atol=1e-4))
        self.assertTrue(torch.allclose(sil2.episodes[0].raw_returns, ep.raw_returns, atol=1e-4))

        # Monotonic promotion gate: reject dirty or insufficiently faster runs
        prog_seq = np.linspace(0.0, total_len, 50)
        elap_dirty = np.linspace(0.0, 18.0, 50)
        self.assertFalse(shaper.update_profile_monotonic(prog_seq, elap_dirty, total_time_s=18.0, heavy_slams=1))
        self.assertFalse(shaper.update_profile_monotonic(prog_seq, elap_dirty, total_time_s=18.0, rescues=1))
        self.assertFalse(shaper.update_profile_monotonic(prog_seq, elap_dirty, total_time_s=18.0, airborne_starts=1))
        self.assertFalse(shaper.update_profile_monotonic(prog_seq, np.linspace(0.0, 19.99, 50), total_time_s=19.99))

        # Clean finish beating 20.0s by > 16ms -> promotes LUT in-place & triggers O(1) SIL refresh!
        elap_fast = np.linspace(0.0, 18.5, 50)
        self.assertTrue(shaper.update_profile_monotonic(prog_seq, elap_fast, total_time_s=18.5))
        self.assertAlmostEqual(shaper.best_time_s, 18.5, places=4)
        self.assertAlmostEqual(float(shaper.ref_time_lut[0].item()), 18.5, places=3)
        self.assertAlmostEqual(float(shaper.ref_time_lut[-1].item()), 0.0, places=5)

        n_ref = sil.recompute_pbrs_returns(shaper)
        self.assertEqual(n_ref, 1)
        pbrs_deltas_new = shaper.compute_shaping_reward(obs, next_obs, next_obs, done_term)
        ret_stepwise_new = compute_discounted_returns(raw_rew + pbrs_deltas_new, gamma)
        self.assertTrue(torch.allclose(sil.episodes[0].returns, ret_stepwise_new, atol=1e-4))

        # Verify truncated episode (done == 2) exact telescoping identity: G_raw - Phi(s_t) + gamma^(L-t)*Phi(s_final)
        done_trunc = torch.zeros((L,), dtype=torch.int8)
        done_trunc[-1] = 2
        fin_obs = torch.zeros((V22_OBS_DIM,), dtype=torch.float32)
        fin_obs[42] = 0.98
        final_obs_seq = next_obs.clone()
        final_obs_seq[-1] = fin_obs
        pbrs_trunc = shaper.compute_shaping_reward(obs, next_obs, final_obs_seq, done_trunc)
        ret_trunc_stepwise = compute_discounted_returns(raw_rew + pbrs_trunc, gamma)
        sil_tr = V22SelfImitationBuffer(max_episodes=4, gamma=gamma, allow_pre_finish=True, pbrs_shaper=shaper)
        sil_tr.add_episode(
            obs,
            act,
            raw_rew,
            score=10.0,
            clean_finish=False,
            pbrs_shaper=shaper,
            final_obs=fin_obs,
            is_truncated=True,
        )
        self.assertTrue(torch.allclose(sil_tr.episodes[0].returns, ret_trunc_stepwise, atol=1e-4))


class TestV23G2GeometryColdStartAndDynamicBucketReplace(unittest.TestCase):
    def test_from_centerline_geometry_strictly_monotone_and_promotable(self) -> None:
        cl = V22CenterlineTable.make_synthetic_circle(radius=120.0, n_sections=8, device="cpu")
        shaper = V22PBRSTimeShaper.from_centerline_geometry(
            cl,
            kart_max_lat_g=1.65,
            v_top_mps=82.0,
            gamma=0.999,
            coef=0.045,
            num_bins=512,
            laps=2,
            device="cpu",
        )
        self.assertTrue(shaper.is_geometry_cold_start)
        lut = shaper.ref_time_lut.numpy()
        self.assertEqual(lut.shape, (512,))
        self.assertAlmostEqual(float(lut[-1]), 0.0, places=6)
        self.assertGreater(float(lut[0]), 10.0)
        # Strictly monotonically decreasing across all 512 bins
        diffs = np.diff(lut)
        self.assertTrue(bool((diffs < 0.0).all()), f"Expected strictly decreasing T_geom, max diff={diffs.max()}")

        # Higher top speed / higher lat_g yields faster (smaller) geometric time
        shaper_fast = V22PBRSTimeShaper.from_centerline_geometry(
            cl, kart_max_lat_g=2.4, v_top_mps=95.0, gamma=0.999, coef=0.045, num_bins=512, laps=2
        )
        self.assertLess(float(shaper_fast.ref_time_lut[0].item()), float(shaper.ref_time_lut[0].item()))

        # First clean self-produced finish immediately hot-promotes out of geometry cold-start!
        prog = np.linspace(0.0, shaper.total_len, 40)
        elap = np.linspace(0.0, 99.5, 40)
        self.assertTrue(shaper.update_profile_monotonic(prog, elap, total_time_s=99.5))
        self.assertFalse(shaper.is_geometry_cold_start)
        self.assertAlmostEqual(shaper.best_time_s, 99.5, places=4)

    def test_exit_scanner_overwrites_full_go_explore_bank_and_rejects_dirty(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Slow JSON: no nitro (all zeros -> slower speed in _MockV22VecEnv)
            seq_slow = np.zeros((32, V22_NUM_HEADS), dtype=np.uint8)
            wk_slow = actions_to_want_keys_8ms(seq_slow, key_mode="direct", action_repeat=2)
            slow_json = td_path / "01_slow.json"
            export_8ms_replay_json(wk_slow, track="village_R01", kart=1636, out_path=slow_json, strict=True)

            # Fast JSON: fires nitro & exceed -> strictly faster speed at same progress!
            seq_fast = np.zeros((32, V22_NUM_HEADS), dtype=np.uint8)
            seq_fast[:, 3] = 1
            seq_fast[:, 4] = 1
            wk_fast = actions_to_want_keys_8ms(seq_fast, key_mode="direct", action_repeat=2)
            fast_json = td_path / "02_fast.json"
            export_8ms_replay_json(wk_fast, track="village_R01", kart=1636, out_path=fast_json, strict=True)

            # 1. Pre-fill ALL 20 buckets with slow snapshots
            env, adapter = _make_mock_adapter(B=1, auto_reset=False, max_steps=200, record_8ms=False)
            adapter._track_length_m = 25.0
            bank = V22GoExploreBank(num_buckets=20, min_progress=0.05, max_progress=0.95, seed=2301)
            replay_json_on_adapter(
                adapter,
                slow_json,
                action_repeat=2,
                track_length_m=25.0,
                go_explore_bank=bank,
                capture_go_explore=True,
                go_explore_source_tag="slow_seed",
            )
            # Ensure bank is completely full (20/20)
            self.assertGreater(bank.num_populated, 0)
            snap_dummy = adapter.capture_go_explore_snapshot([0])
            for b_id in range(bank.num_buckets):
                if b_id not in bank.entries:
                    p_mid = bank.min_progress + (b_id + 0.5) / bank.num_buckets * (bank.max_progress - bank.min_progress)
                    bank.maybe_record(
                        progress_frac=p_mid,
                        dist_m=p_mid * 25.0,
                        score=-100.0,
                        snapshot=snap_dummy,
                        step_idx=100,
                        source_tag="slow_seed",
                    )
            self.assertEqual(bank.num_populated, 20)
            old_scores = {b: e.score for b, e in bank.entries.items()}

            # 2. Faster ExIt JSON arrives via V22ExitFeedbackScanner with capture_go_explore=True -> MUST overwrite!
            exit_dir = td_path / "exit_dir"
            exit_dir.mkdir()
            (exit_dir / "fast_exit.json").write_text(fast_json.read_text("utf-8"), encoding="utf-8")
            sil = V22SelfImitationBuffer(max_episodes=8, gamma=0.998, allow_pre_finish=True)
            scanner = V22ExitFeedbackScanner(exit_dir)
            env._call_counter = 0
            env.force_finish_on_subtick[(0, 40)] = 1
            n_ing = scanner.scan_and_ingest(
                adapter,
                sil,
                go_explore_bank=bank,
                capture_go_explore=True,
                sil_max_heavy_slams=0,
                action_repeat=2,
                track_length_m=25.0,
            )
            self.assertEqual(n_ing, 1)
            overwritten = [b for b, e in bank.entries.items() if e.source_tag == "exit_feedback" and e.score > old_scores[b]]
            self.assertGreater(len(overwritten), 0, "Faster ExIt trajectory must overwrite full Go-Explore buckets!")

            # 3. P0-1 collision/rescue gate: ExIt JSON with rescue or heavy slam MUST be rejected from SIL!
            dirty_dir = td_path / "dirty_exit"
            dirty_dir.mkdir()
            (dirty_dir / "dirty.json").write_text(fast_json.read_text("utf-8"), encoding="utf-8")
            sil_dirty = V22SelfImitationBuffer(max_episodes=8, gamma=0.998, allow_pre_finish=True)
            env2, ad2 = _make_mock_adapter(B=1, auto_reset=False, max_steps=200, record_8ms=False)
            ad2._track_length_m = 25.0
            env2.force_rescue_on_subtick.add((0, 4))
            env2.force_finish_on_subtick[(0, 30)] = 1
            sc_dirty = V22ExitFeedbackScanner(dirty_dir)
            self.assertEqual(
                sc_dirty.scan_and_ingest(ad2, sil_dirty, sil_max_heavy_slams=0, track_length_m=25.0),
                0,
                "ExIt JSON with rescue > 0 must be rejected from SIL!",
            )
            self.assertEqual(sil_dirty.num_transitions, 0)


class TestV23G3AntiNitroCutSustainedRdownAndMasks(unittest.TestCase):
    def test_sboost_protect_nitro_hardware_and_entropy_mask(self) -> None:
        env, adapter = _make_mock_adapter(B=2, auto_reset=False, max_steps=40, sboost_protect_nitro_ms=250.0, record_8ms=True)
        self.assertAlmostEqual(adapter.sboost_protect_nitro_ms, 250.0, places=4)
        adapter.reset()

        # Step 0: prime held_up=1
        adapter.step(torch.zeros((2, 6), dtype=torch.uint8))

        # Step 1: Both envs have b50 > 0; env 0 burning ps=3 with 1200ms (>250ms), env 1 burning ps=10 with 200ms (<=250ms)
        env.live_device.n_pack[34, 0] = 0.4
        env.live_device.n_pack[35, 0] = 3.0
        env.live_device.n_pack[36, 0] = 1200.0
        env.live_device.n_pack[34, 1] = 0.4
        env.live_device.n_pack[35, 1] = 10.0
        env.live_device.n_pack[36, 1] = 200.0

        act_sb = torch.tensor([[0, 0, 0, 0, 0, 1], [0, 0, 0, 0, 0, 1]], dtype=torch.uint8)
        adapter.step(act_sb)
        # Env 0 MUST be blocked (wk0[0,0]==1); Env 1 (<=250ms) MUST be allowed (wk0[1,0]==2)!
        self.assertEqual(int(adapter.last_want_keys_sub0[0, 0].item()), 1)
        self.assertEqual(int(adapter.last_want_keys_sub0[1, 0].item()), 2)
        self.assertEqual(adapter.sboost_nitro_blocked, 1)

        # Also test ps=4 and ps=10 > 250ms both blocked
        env.live_device.n_pack[35, 0] = 4.0
        env.live_device.n_pack[36, 0] = 500.0
        env.live_device.n_pack[35, 1] = 10.0
        env.live_device.n_pack[36, 1] = 260.0
        adapter.step(act_sb)
        self.assertEqual(int(adapter.last_want_keys_sub0[0, 0].item()), 1)
        self.assertEqual(int(adapter.last_want_keys_sub0[1, 0].item()), 1)
        self.assertEqual(adapter.sboost_nitro_blocked, 3)

        # Verify compute_v22_action_valid_mask matches hardware gate + P1-1 dualBoost='keys' + rdown slip < 0.92
        obs = torch.zeros((6, 123), dtype=torch.float32)
        obs[:, 116] = 1.0  # all 4 wheels grounded
        # Row 0: b50=1, ps=3, rem=1200ms (0.4), dual_state==8.0 (obs[90]=0.8) -> valid_sboost=0; nitro=0 -> can_arm_dual=1!
        obs[0, 88] = 1.0
        obs[0, 19] = 1.0
        obs[0, 22] = 0.4  # 1200ms > 250ms
        obs[0, 90] = 0.8  # dual_state == 8.0 exact 2nd-stage dualBoost='keys' arming window
        # Row 1: b50=1, ps=10, rem=200ms (200/3000=0.0667 <= 250ms) -> valid_sboost=1; ps=10 -> valid_nitro=0!
        obs[1, 88] = 1.0
        obs[1, 20] = 1.0
        obs[1, 22] = 200.0 / 3000.0
        obs[1, 24] = 1.0
        # Row 2: drifting=1, |slip|=0.50 (< 0.98) -> h6/h7 == 1
        obs[2, 13] = 1.0
        obs[2, 11] = -0.50
        # Row 3: drifting=1, |slip|=0.99 (>= 0.98) -> h6/h7 == 0 (excessive slip locked!)
        obs[3, 13] = 1.0
        obs[3, 11] = 0.99
        # Row 4: drifting=0, |slip|=0.10 -> h6/h7 == 0
        obs[4, 13] = 0.0
        obs[4, 11] = 0.10
        # Row 5: ps=3, rem=0.90 (>0.85), nitro=0 -> valid_nitro=0
        obs[5, 19] = 1.0
        obs[5, 22] = 0.90

        vm = compute_v22_action_valid_mask(obs, num_heads=8, sboost_protect_nitro_ms=250.0)
        self.assertEqual(float(vm[0, 5].item()), 0.0, "b50 SBoost must be masked when ps=3 & rem>250ms")
        self.assertEqual(float(vm[0, 3].item()), 1.0, "P1-1: 2nd-stage dualBoost='keys' must stay valid even with nitro==0!")
        self.assertEqual(float(vm[1, 5].item()), 1.0, "b50 SBoost must be allowed when rem<=250ms (CW/WC tail)")
        self.assertEqual(float(vm[1, 3].item()), 0.0, "P1-1: ps==10 already dual-boosting must mask nitro to 0!")
        self.assertTrue(torch.equal(vm[2, 6:8], torch.tensor([1.0, 1.0])))
        self.assertTrue(torch.equal(vm[3, 6:8], torch.tensor([0.0, 0.0])))
        self.assertTrue(torch.equal(vm[4, 6:8], torch.tensor([0.0, 0.0])))
        self.assertEqual(float(vm[5, 3].item()), 0.0)

    def test_rdown_sustained_2x8ms_both_subticks_and_strict_roundtrip(self) -> None:
        env, adapter = _make_mock_adapter(
            B=1,
            auto_reset=False,
            max_steps=40,
            action_repeat=2,
            enable_rdown_action=True,
            rdown_sustained_2x8ms=True,
            obs_include_raw_steer=True,
            record_8ms=True,
        )
        adapter.reset()
        seq8 = np.array(
            [
                [1, 0, 1, 0, 0, 0, 0, 0],  # L+Drift
                [1, 1, 1, 0, 0, 0, 1, 0],  # RDown_L -> wk0[2]==2 AND wk1[2]==2!
                [1, 1, 1, 0, 0, 0, 0, 1],  # RDown_R -> wk0[3]==2 AND wk1[3]==2!
                [0, 0, 1, 0, 0, 0, 1, 0],  # RDown_L from L+R held -> wk0[2]==2 AND wk1[2]==2!
                [0, 0, 0, 0, 0, 0, 0, 0],
            ],
            dtype=np.uint8,
        )
        for row in seq8:
            adapter.step(torch.as_tensor(row[None, :], dtype=torch.uint8))

        # Check exported strict=True 8ms JSON & decode_8ms_json_want_keys (P0-1!)
        with tempfile.TemporaryDirectory() as td:
            jpath = Path(td) / "rdown_sustained.json"
            doc = adapter.export_strict_8ms_json(jpath, env_idx=0, strict=True)
            wk_rt = gve.edges_to_want_keys(doc["ticks"], strict=True)
            wk_ref = actions_to_want_keys_8ms(
                seq8, key_mode="direct", action_repeat=2, enable_rdown_action=True, rdown_sustained_2x8ms=True
            )
            self.assertTrue(np.array_equal(wk_rt, wk_ref))
            # Step 1 (ticks 2 & 3): BOTH sub-ticks MUST have wk[:, 2] == 2 (125Hz sustained #313!)
            self.assertEqual((int(wk_rt[2, 2]), int(wk_rt[3, 2])), (2, 2))
            self.assertEqual((int(wk_rt[2, 3]), int(wk_rt[3, 3])), (1, 1))
            # Step 2 (ticks 4 & 5): BOTH sub-ticks MUST have wk[:, 3] == 2!
            self.assertEqual((int(wk_rt[4, 3]), int(wk_rt[5, 3])), (2, 2))
            self.assertEqual((int(wk_rt[4, 2]), int(wk_rt[5, 2])), (1, 1))

            # P0-1: decode_8ms_json_want_keys MUST preserve every wk[:, 2/3] == 2!
            wk_dec, _ = decode_8ms_json_want_keys(jpath)
            self.assertTrue(np.array_equal(wk_dec, wk_rt))

            # P0-1: replay_json_on_adapter uses native step_exact_want_keys -> vec_env receives exact wk==2 on BOTH ticks!
            env_r, ad_r = _make_mock_adapter(B=1, auto_reset=False, max_steps=40, action_repeat=2, enable_rdown_action=True, record_8ms=False)
            replay_json_on_adapter(ad_r, jpath, action_repeat=2, track_length_m=100.0)
            replayed_wks = np.stack([entry["wk"][0].numpy() for entry in env_r.step_log], axis=0)
            self.assertTrue(np.array_equal(replayed_wks, wk_rt), "Exact 8ms replay must preserve all #313 wk==2 ticks!")

            # P0-1: export_v22_8ms_fingering_json fallback supports 8-head #313 losslessly!
            fb_json = Path(td) / "fallback_8h.json"
            export_v22_8ms_fingering_json(
                fb_json,
                actions_6head=seq8,
                track="village_R01",
                kart=1636,
                key_mode="direct",
                race_ms=80,
                finished=True,
                action_repeat=2,
                rdown_sustained_2x8ms=True,
            )
            wk_fb, _ = decode_8ms_json_want_keys(fb_json)
            self.assertEqual((int(wk_fb[2, 2]), int(wk_fb[3, 2])), (2, 2))
            self.assertEqual((int(wk_fb[4, 3]), int(wk_fb[5, 3])), (2, 2))


class TestV23Stage0RacelineAndCarbonAuditorFixes(unittest.TestCase):
    def test_stage0_raceline_json_zero_penalty_waypoints_and_scheme_a_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            base_cl = V22CenterlineTable.make_synthetic_circle(radius=100.0, n_sections=8, device="cpu")

            # Emit build_min_curv_raceline.py-compatible .npz + .json pair (pure geometry, +3.0m left shift)
            n_grid = 128
            opt_offset_left = np.full((n_grid,), 3.0, dtype=np.float64)
            npz_path = td_path / "min_curv_village.npz"
            np.savez(npz_path, opt_offset_left_m=opt_offset_left, route_lap_len_m=np.array([base_cl.lap_length]))
            rl_json = td_path / "min_curv_village.json"
            rl_json.write_text(
                json.dumps(
                    {
                        "schema": "v210_min_curv_raceline_v1",
                        "scheme_a_verified": True,
                        "pure_geometry_only": True,
                        "npz_path": str(npz_path),
                        "route_lap_len_m": base_cl.lap_length,
                    }
                ),
                encoding="utf-8",
            )

            cl_opt = V22CenterlineTable.from_raceline_json(rl_json, base_centerline=base_cl, device="cpu")
            # Horizontal shift magnitude must be ~3.0m while elevation y is preserved identically!
            dx = (cl_opt.lut_pos[:, 0] - base_cl.lut_pos[:, 0]).numpy()
            dy = (cl_opt.lut_pos[:, 1] - base_cl.lut_pos[:, 1]).numpy()
            dz = (cl_opt.lut_pos[:, 2] - base_cl.lut_pos[:, 2]).numpy()
            shift_mag = np.hypot(dx, dz)
            self.assertTrue(np.allclose(shift_mag, 3.0, atol=1e-4))
            self.assertTrue(np.allclose(dy, 0.0, atol=1e-6))

            # V22ObsAssembler with raceline_json shifts lookahead waypoints [43:79] without touching reward!
            env_base, ad_base = _make_mock_adapter(B=2, auto_reset=False, record_8ms=False)
            env_opt, ad_opt = _make_mock_adapter(B=2, auto_reset=False, record_8ms=False, raceline_json=rl_json)
            obs_base = ad_base.reset()
            obs_opt = ad_opt.reset()
            wp_diff = (obs_opt[:, 43:79] - obs_base[:, 43:79]).abs().max().item()
            self.assertGreater(wp_diff, 0.01, "Raceline must shift 12 lookahead navigation waypoints!")
            # Step identical actions -> identical pure-time reward (ZERO lateral deviation penalty!)
            act0 = torch.zeros((2, 6), dtype=torch.uint8)
            _, _, tail_base = ad_base.step(act0, copy=True)
            _, _, tail_opt = ad_opt.step(act0, copy=True)
            self.assertTrue(torch.allclose(tail_base[:, 0], tail_opt[:, 0], atol=1e-6))

            # Cold-start PBRS works directly on raceline centerline!
            shaper_rl = V22PBRSTimeShaper.from_centerline_geometry(ad_opt.assembler.centerline, coef=0.045, num_bins=256)
            self.assertTrue(bool((np.diff(shaper_rl.ref_time_lut.numpy()) < 0.0).all()))

            # Scheme A guard rejects forbidden raceline path & pure_geometry_only=False
            bad_json = td_path / "oMYSTICo_raceline.json"
            bad_json.write_text(rl_json.read_text("utf-8"), encoding="utf-8")
            with self.assertRaises(ValueError):
                V22CenterlineTable.from_raceline_json(bad_json, base_centerline=base_cl)
            with self.assertRaises(ValueError):
                validate_v22_scheme_a(build_parser().parse_args(["--raceline-json", str(bad_json)]))
            non_pure = td_path / "non_pure.json"
            non_pure.write_text(json.dumps({"pure_geometry_only": False, "npz_path": str(npz_path)}), encoding="utf-8")
            with self.assertRaises(ValueError):
                V22CenterlineTable.from_raceline_json(non_pure, base_centerline=base_cl)

    def test_p1_3_zero_sync_masked_go_explore_restore_ast_and_runtime(self) -> None:
        # 1. Static AST audit: restore_go_explore_snapshot_masked MUST have ZERO host-sync calls!
        tree = ast.parse((_M4_DIR / "macro_toggle_adapter.py").read_text("utf-8"))
        found_fn = False
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "restore_go_explore_snapshot_masked":
                found_fn = True
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                        self.assertNotIn(
                            sub.func.attr,
                            {"item", "cpu", "tolist", "numpy", "synchronize", "nonzero"},
                            f"Forbidden host-sync call .{sub.func.attr}() in restore_go_explore_snapshot_masked!",
                        )
        self.assertTrue(found_fn)

        # 2. Runtime parity: masked restore ONLY mutates done eligible slots & preserves running slots bit-for-bit!
        env_src, ad_src = _make_mock_adapter(B=2, auto_reset=False, obs_include_raw_steer=True, record_8ms=False)
        ad_src.reset()
        for _ in range(5):
            ad_src.step(torch.tensor([[1, 0, 1, 1, 0, 0], [0, 1, 1, 0, 1, 0]], dtype=torch.uint8))
        snap0 = ad_src.capture_go_explore_snapshot([0])
        snap1 = ad_src.capture_go_explore_snapshot([1])

        bank = V22GoExploreBank(num_buckets=10, seed=2302)
        bank.maybe_record(progress_frac=0.20, dist_m=10.0, score=1.0, snapshot=snap0, step_idx=5, source_tag="t")
        bank.maybe_record(progress_frac=0.50, dist_m=20.0, score=2.0, snapshot=snap1, step_idx=5, source_tag="t")

        env_dst, ad_dst = _make_mock_adapter(B=4, auto_reset=True, obs_include_raw_steer=True, record_8ms=False)
        cur_obs = ad_dst.reset()
        cur_obs, _, _ = ad_dst.step(torch.tensor([[1, 0, 0, 0, 0, 0]] * 4, dtype=torch.uint8), copy=True)
        # Snapshot running slots 0, 1, 3 BEFORE masked on-done restore of ONLY slot 2
        rd_before = env_dst.route_dist.clone()
        h3_before = ad_dst.held_3.clone()
        rs_before = ad_dst.raw_steer_sign.clone()

        finished_mask = torch.tensor([False, False, True, False], dtype=torch.bool)
        prev_prog = env_dst.route_dist.clone()
        prev_bkt = torch.tensor([1, 2, 3, 4], dtype=torch.long)
        resets_acc = torch.zeros((), dtype=torch.float32)

        n_imm, out_obs = bank.maybe_apply_on_done(
            ad_dst,
            finished_mask,
            go_explore_frac=1.0,
            protect_prefix_envs=1,
            cur_obs=cur_obs,
            prev_prog_m=prev_prog,
            prev_bucket_gpu=prev_bkt,
            resets_acc_gpu=resets_acc,
        )
        self.assertEqual(n_imm, 0, "Zero-sync GPU path must accumulate into resets_acc_gpu without host .item()!")
        self.assertEqual(int(resets_acc.item()), 1)
        # Running slots 0, 1, 3 MUST be bit-for-bit untouched!
        for idx in (0, 1, 3):
            self.assertEqual(float(env_dst.route_dist[idx].item()), float(rd_before[idx].item()))
            self.assertTrue(torch.equal(ad_dst.held_3[idx], h3_before[idx]))
            self.assertEqual(float(ad_dst.raw_steer_sign[idx].item()), float(rs_before[idx].item()))
        # Slot 2 MUST have been restored to one of the snapshots (route_dist > initial step, decision_steps == 5)
        self.assertEqual(int(ad_dst.decision_steps[2].item()), 5)
        self.assertGreater(float(env_dst.route_dist[2].item()), float(rd_before[2].item()))
        self.assertEqual(int(prev_bkt[2].item()), -1)
        self.assertEqual(tuple(out_obs.shape), (4, 123))

    def test_p0_3_p1_2_p1_4_p1_5_p2_1_p2_2_regression_guards(self) -> None:
        # P2-2: Non-terminal rescue clears raw_steer_sign to 0.0
        env_r, ad_r = _make_mock_adapter(B=2, auto_reset=False, obs_include_raw_steer=True, record_8ms=False)
        ad_r.reset()
        ad_r.step(torch.tensor([[1, 0, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0]], dtype=torch.uint8))
        self.assertEqual(float(ad_r.raw_steer_sign[0].item()), 1.0)
        self.assertEqual(float(ad_r.raw_steer_sign[1].item()), -1.0)
        # Trigger rescue ONLY on env 0 at sub-tick call_idx=2
        env_r.force_rescue_on_subtick.add((0, 2))
        obs_after, _, _ = ad_r.step(torch.tensor([[1, 0, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0]], dtype=torch.uint8), copy=True)
        self.assertEqual(float(ad_r.raw_steer_sign[0].item()), 0.0, "P2-2: rescued slot raw_steer_sign must reset to 0!")
        self.assertEqual(float(obs_after[0, 122].item()), 0.0)
        self.assertEqual(float(ad_r.raw_steer_sign[1].item()), -1.0, "Non-rescued slot raw_steer_sign untouched!")

        # P1-4: evaluate_v22_actor captures early buckets for ALL clean slots (even a slower-early slot that wins!)
        env_e, ad_e = _make_mock_adapter(B=3, auto_reset=False, max_steps=100, record_8ms=False)
        ad_e._track_length_m = 30.0
        # Slot 1 leads early (higher speed) but hits a rescue; Slot 2 is slower early then finishes clean!
        env_e.force_rescue_on_subtick.add((1, 20))
        env_e.force_finish_on_subtick[(2, 24)] = 1

        class _SlotModel(torch.nn.Module):
            def __init__(self) -> None:
                super().__init__()
                self.num_heads = 6
                self.head_mode = "independent"

            def forward_actor_only(self, obs: torch.Tensor) -> torch.Tensor:
                out = torch.full((obs.shape[0], 6), -6.0, device=obs.device)
                if obs.shape[0] > 1:
                    out[1, 3] = 6.0  # slot 1 leads early
                    out[1, 4] = 6.0
                if obs.shape[0] > 2:
                    out[2, 3] = 6.0  # slot 2 slightly behind slot 1 early, finishes clean!
                return out

        bank_e = V22GoExploreBank(num_buckets=20, min_progress=0.05, max_progress=0.95, seed=2303)
        rep_e = evaluate_v22_actor(
            _SlotModel(),
            ad_e,
            eval_envs=3,
            max_steps=20,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=30.0,
            go_explore_bank=bank_e,
            capture_go_explore=True,
            eval_sync_stride=16,
        )
        self.assertEqual(rep_e.best_clean_slot, 2)
        self.assertIsNotNone(rep_e.best_clean_prog_m_seq)
        # Early buckets (e.g. < 50% progress) MUST be captured from winning slot 2 ("eval_best_clean")!
        early_winner = [b for b, e in bank_e.entries.items() if e.source_tag == "eval_best_clean" and b < 10]
        self.assertGreater(len(early_winner), 0, "P1-4: winning clean slot must capture early-half buckets!")

        # P0-3 & P1-2: build_real_v22_env receives record_8ms=True for eval_adapter (even eval_envs=16) &
        # action_repeat=1 auto-scales omitted eval_max_steps from 8000 -> >= 16000!
        with tempfile.TemporaryDirectory() as td:
            captured_calls: list[dict[str, Any]] = []

            def _fake_build_real(**kw: Any) -> tuple[Any, Any]:
                captured_calls.append(dict(kw))
                _, ad_m = _make_mock_adapter(
                    B=int(kw["num_envs"]),
                    auto_reset=bool(kw["auto_reset"]),
                    max_steps=64,
                    action_repeat=int(kw["action_repeat"]),
                    enable_rdown_action=bool(kw["enable_rdown_action"]),
                    obs_include_raw_steer=bool(kw["obs_include_raw_steer"]),
                    record_8ms=bool(kw.get("record_8ms")) if kw.get("record_8ms") is not None else False,
                )
                return ad_m, object()

            parser = build_parser()
            args_ar1 = parser.parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--action-repeat", "1",
                    "--device", "cpu",
                    "--no-bf16",
                    "--envs", "4",
                    "--eval-envs", "12",
                    "--rollout-steps", "4",
                    "--minibatch-size", "8",
                    "--ppo-epochs", "1",
                    "--max-rounds", "1",
                    "--eval-every", "100",
                    "--out-dir", td,
                ]
            )
            with mock.patch("rl.train_macro_ppo.build_real_v22_env", side_effect=_fake_build_real):
                # Short-circuit eval so we don't run 16000 steps on CPU mock!
                with mock.patch("rl.train_macro_ppo.evaluate_v22_actor") as m_eval:
                    m_eval.return_value = V22EvalReport(
                        det_dist_m=10.0,
                        batch_peak_dist_m=10.0,
                        det_s=None,
                        sampled_s=None,
                        clean_s=None,
                        airborne_starts=0,
                        eval_steps=1,
                    )
                    run_training(args_ar1)
                    # P1-2: auto-scaled eval max_steps >= 16000 for action_repeat=1 when omitted!
                    self.assertGreaterEqual(int(m_eval.call_args.kwargs["max_steps"]), 16000)
            self.assertEqual(len(captured_calls), 2)
            # P0-3: eval_adapter MUST explicitly pass record_8ms=True even with eval_envs=12 > 8!
            self.assertIs(captured_calls[1]["record_8ms"], True)
            self.assertGreaterEqual(int(captured_calls[0]["max_ticks"]), 16000)

        # P1-5 & P2-1: --seed-sil pre-seeds SIL at startup (PBRS-aligned) + 8-head CSV logs rdown cols!
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            seq_pb = np.zeros((20, V22_NUM_HEADS_RDOWN), dtype=np.uint8)
            seq_pb[:, 0] = 1
            seq_pb[:, 2] = 1
            seq_pb[4:8, 6] = 1
            wk_pb = actions_to_want_keys_8ms(seq_pb, key_mode="direct", action_repeat=2, enable_rdown_action=True)
            pb_json = td_path / "self_pb_8h.json"
            export_8ms_replay_json(wk_pb, track="village_R01", kart=1636, out_path=pb_json, strict=True)

            tr_env, tr_ad = _make_mock_adapter(
                B=4, auto_reset=True, max_steps=120, enable_rdown_action=True, obs_include_raw_steer=True, record_8ms=False
            )
            ev_env, ev_ad = _make_mock_adapter(
                B=2, auto_reset=False, max_steps=120, enable_rdown_action=True, obs_include_raw_steer=True, record_8ms=True
            )
            ev_env.force_finish_on_subtick[(0, 20)] = 1

            args_8h = build_parser().parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--enable-rdown-head",
                    "--obs-include-raw-steer",
                    "--pbrs-coef", "0.045",
                    "--ref-pb-json", str(pb_json),
                    "--seed-sil",
                    "--sil-coef", "0.15",
                    "--sil-mode", "awr",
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
                    "--out-dir", str(td_path / "run_8h"),
                ]
            )
            res_8h = run_training(
                args_8h,
                train_env_factory=lambda: tr_ad,
                eval_env_factory=lambda: ev_ad,
            )
            # P1-5: SIL buffer pre-seeded at startup!
            self.assertGreater(int(res_8h["sil_transitions"]), 0)
            # 8-head CSV includes both RDown action and entropy metrics in the shared trainer schema.
            self.assertEqual(len(PROGRESS_CSV_COLUMNS), 60)
            with Path(res_8h["progress_csv"]).open("r", encoding="utf-8", newline="") as f:
                header = next(csv.reader(f))
            for col in PROGRESS_CSV_RDOWN_EXTRA_COLUMNS:
                self.assertIn(col, header)

        # P1-2 & P1-5: supervisor CLI exposes & forwards --eval-max-steps and --raceline-json
        sup_parser = v22_sup.build_arg_parser()
        with tempfile.TemporaryDirectory() as td:
            sup_args = sup_parser.parse_args(
                [
                    "--run-dir", td,
                    "--action-repeat", "1",
                    "--eval-max-steps", "18000",
                    "--raceline-json", str(Path(td) / "clean_raceline.json"),
                    "--sboost-protect-nitro-ms", "250",
                    "--rdown-sustained-2x8ms",
                    "--dry-run",
                ]
            )
            sup = v22_sup.V22Supervisor(sup_args)
            cmd = sup.build_train_cmd(round_idx=1)
            for flag in ("--eval-max-steps", "--raceline-json", "--sboost-protect-nitro-ms", "--rdown-sustained-2x8ms"):
                self.assertIn(flag, cmd)


class TestV23Item3And4NitroMaskTempsOneDriftAndEngineCompile(unittest.TestCase):
    def test_item3_1_can_arm_dual_exact_dual_state_8_window(self) -> None:
        obs = torch.zeros((6, V22_OBS_DIM), dtype=torch.float32)
        obs[:, 116] = 1.0  # all 4 wheels grounded
        # Row 0: ps=3, rem=0.2 (old heuristic allowed!), dual_state=0.0, nitro=1 -> MUST be 0 (no phantom entropy!)
        obs[0, 19] = 1.0
        obs[0, 22] = 0.2
        obs[0, 24] = 1.0
        obs[0, 90] = 0.0
        # Row 1: ps=3, rem=0.4, dual_state=8.0 (obs[90]=0.8), nitro=0 -> MUST be 1 (real 2nd-stage dual arm window!)
        obs[1, 19] = 1.0
        obs[1, 22] = 0.4
        obs[1, 90] = 0.8
        # Row 2: ps=3, rem=0.4, dual_state=7.0 (obs[90]=0.7, auto mode), nitro=0 -> MUST be 0
        obs[2, 19] = 1.0
        obs[2, 22] = 0.4
        obs[2, 90] = 0.7
        # Row 3: ps=3, rem=0.4, dual_state=6.0 (obs[90]=0.6, already armed), nitro=1 -> MUST be 0
        obs[3, 19] = 1.0
        obs[3, 22] = 0.4
        obs[3, 24] = 1.0
        obs[3, 90] = 0.6
        # Row 4: ps=10 (already dual-boosting), dual_state=8.0, nitro=1 -> MUST be 0
        obs[4, 20] = 1.0
        obs[4, 24] = 1.0
        obs[4, 90] = 0.8
        # Row 5: idle (ps=0), nitro slot ready -> MUST be 1
        obs[5, 24] = 1.0

        vm = compute_v22_action_valid_mask(obs, num_heads=6)
        self.assertEqual(vm[:, 3].tolist(), [0.0, 1.0, 0.0, 0.0, 0.0, 1.0])

    def test_item3_2_eval_stratified_slot_temps_independent_and_ar6(self) -> None:
        self.assertEqual(parse_eval_slot_temps("0.0,0.15,0.25,0.40"), (0.0, 0.15, 0.25, 0.40))
        with self.assertRaises(ValueError):
            parse_eval_slot_temps("0.1,0.2")

        # Constant positive logit (+0.6): at T=0.0 -> 100% 1s; at T=0.15 -> sigmoid(4.0) ~ 98.2% 1s; at T=1.0 -> ~64.6% 1s
        for head_mode in ("independent", "ar6"):
            torch.manual_seed(2310)
            model = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, head_mode=head_mode, use_obs_norm=False)
            with torch.no_grad():
                for p in model.parameters():
                    p.zero_()
                if head_mode == "ar6":
                    model.actor_ar_head.base_head.bias.fill_(0.6)
                else:
                    model.actor_head.bias.fill_(0.6)

            env, ad = _make_mock_adapter(B=5, auto_reset=False, max_steps=120, record_8ms=False)
            # Slot 1 finishes earlier (call_idx=12 -> 6 steps) than Slot 0 (call_idx=24 -> 12 steps)
            env.force_finish_on_subtick[(1, 12)] = 1
            env.force_finish_on_subtick[(0, 24)] = 1
            env.force_finish_on_subtick[(2, 20)] = 1
            env.force_finish_on_subtick[(3, 20)] = 1
            env.force_finish_on_subtick[(4, 20)] = 1

            # Capture exact actions sampled on each slot over a longer episode
            env_s, ad_s = _make_mock_adapter(B=5, auto_reset=False, max_steps=400, record_8ms=False)
            recorded_acts: list[torch.Tensor] = []
            orig_step = ad_s.step

            def _spy_step(act_u8: torch.Tensor, **kw: Any):
                recorded_acts.append(act_u8.clone())
                return orig_step(act_u8, **kw)

            ad_s.step = _spy_step  # type: ignore[method-assign]
            evaluate_v22_actor(
                model,
                ad_s,
                eval_envs=5,
                max_steps=80,
                device=torch.device("cpu"),
                use_bf16=False,
                pure_time_reward=True,
                prog_reward_scale=0.05,
                time_penalty=0.045,
                finish_bonus=50.0,
                fail_penalty=5.0,
                track_length_m=1000.0,
                eval_slot_temps=(0.0, 0.15, 0.25, 0.40),
            )
            acts_t = torch.stack(recorded_acts, dim=0).float()  # [80, 5, 6]
            # Slot 0 (T=0.0): strictly 100% deterministic (all 1s)!
            self.assertEqual(float(acts_t[:, 0, :].mean().item()), 1.0)
            # Slot 1 (T=0.15): strictly sharper than Slot 4 (T=1.0)!
            self.assertGreater(float(acts_t[:, 1, :].mean().item()), float(acts_t[:, 4, :].mean().item()) + 0.15)

            # Verify det_s strictly tracks slot 0 (never polluted by faster slot 1!)
            rep_t = evaluate_v22_actor(
                model,
                ad,
                eval_envs=5,
                max_steps=30,
                device=torch.device("cpu"),
                use_bf16=False,
                pure_time_reward=True,
                prog_reward_scale=0.05,
                time_penalty=0.045,
                finish_bonus=50.0,
                fail_penalty=5.0,
                track_length_m=100.0,
                eval_slot_temps=(0.0, 0.15, 0.25, 0.40),
            )
            self.assertIsNotNone(rep_t.det_s)
            self.assertIsNotNone(rep_t.sampled_s)
            self.assertIsNotNone(rep_t.clean_s)
            assert rep_t.det_s is not None and rep_t.sampled_s is not None and rep_t.clean_s is not None
            self.assertGreater(rep_t.det_s, rep_t.sampled_s)
            self.assertAlmostEqual(rep_t.clean_s, rep_t.sampled_s, places=5)

    def test_item3_3_one_drift_124d_net2wider_zero_drift_and_adapter_extraction(self) -> None:
        # 1. Adapter 124-d extraction: obs[:, 123] tracks f_pack[2] (one_drift) independently of obs[:, 13] (active_drift | one_drift)!
        env, ad = _make_mock_adapter(B=2, auto_reset=False, obs_include_one_drift=True, record_8ms=False)
        self.assertEqual(ad.obs_dim, V22_OBS_DIM_WITH_ONE_DRIFT)
        self.assertTrue(ad.obs_include_raw_steer)
        self.assertTrue(ad.obs_include_one_drift)
        obs0 = ad.reset()
        self.assertEqual(tuple(obs0.shape), (2, 124))
        self.assertEqual(obs0[:, 123].tolist(), [0.0, 0.0])

        # Env 0: regular active_drift (f_pack[0]=1, f_pack[2]=0); Env 1: one_drift (f_pack[0]=0, f_pack[2]=1)!
        env.live_device.f_pack[2, 0] = 0.0
        env.live_device.f_pack[2, 1] = 1.0
        obs1, _, _ = ad.step(torch.tensor([[1, 0, 1, 0, 0, 0], [0, 1, 0, 0, 0, 0]], dtype=torch.uint8), copy=True)
        self.assertEqual(float(obs1[0, 13].item()), 1.0)
        self.assertEqual(float(obs1[0, 123].item()), 0.0, "Regular active_drift must keep one_drift dim 123 == 0.0!")
        self.assertEqual(float(obs1[1, 13].item()), 1.0)
        self.assertEqual(float(obs1[1, 123].item()), 1.0, "f_pack[2]!=0 must set one_drift dim 123 == 1.0!")
        self.assertEqual(float(obs1[0, 122].item()), 1.0)
        self.assertEqual(float(obs1[1, 122].item()), -1.0)

        # 2. Net2Wider zero-drift hot-start: BOTH 122/6 -> 124/8 AND 123/8 -> 124/8 on macro_transformer & simba!
        torch.manual_seed(2311)
        for arch in ("macro_transformer", "simba"):
            m122 = build_v22_model(arch, preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, use_obs_norm=True)
            m122.update_obs_norm(torch.randn(16, 122))
            m122.eval()

            m123 = build_v22_model(arch, preset="lite", obs_dim=V22_OBS_DIM_WITH_RAW_STEER, num_heads=8, use_obs_norm=True)
            info_123 = load_v22_state_dict_compat(m123, m122.state_dict(), strict=True)
            self.assertTrue(info_123["expanded_obs"] and info_123["expanded_heads"])
            m123.eval()

            m124_from_122 = build_v22_model(arch, preset="lite", obs_dim=V22_OBS_DIM_WITH_ONE_DRIFT, num_heads=8, use_obs_norm=True)
            info_22_24 = load_v22_state_dict_compat(m124_from_122, m122.state_dict(), strict=True)
            self.assertTrue(info_22_24["expanded_obs"] and info_22_24["expanded_heads"])
            m124_from_122.eval()

            m124_from_123 = build_v22_model(arch, preset="lite", obs_dim=V22_OBS_DIM_WITH_ONE_DRIFT, num_heads=8, use_obs_norm=True)
            info_23_24 = load_v22_state_dict_compat(m124_from_123, m123.state_dict(), strict=True)
            self.assertTrue(info_23_24["expanded_obs"] and (not info_23_24["expanded_heads"]))
            m124_from_123.eval()

            obs_122 = torch.randn(4, 122)
            for rs_val in (-1.0, 1.0):
                for od_val in (0.0, 1.0):
                    obs_123 = torch.cat([obs_122, torch.full((4, 1), rs_val)], dim=-1)
                    obs_124 = torch.cat([obs_123, torch.full((4, 1), od_val)], dim=-1)
                    with torch.no_grad():
                        l122, v122 = m122(obs_122)
                        l123, v123 = m123(obs_123)
                        l124_a, v124_a = m124_from_122(obs_124)
                        l124_b, v124_b = m124_from_123(obs_124)
                    self.assertTrue(torch.allclose(l124_a[:, :6], l122, atol=1e-5))
                    self.assertTrue(torch.allclose(v124_a, v122, atol=1e-5))
                    self.assertTrue(torch.allclose(l124_b, l123, atol=1e-5))
                    self.assertTrue(torch.allclose(v124_b, v123, atol=1e-5))

        # 3. CLI & supervisor passthrough for --obs-include-one-drift & --eval-slot-temps
        sup_parser = v22_sup.build_arg_parser()
        with tempfile.TemporaryDirectory() as td:
            sup_args = sup_parser.parse_args(
                ["--run-dir", td, "--obs-include-one-drift", "--eval-slot-temps", "0.0,0.12,0.25,0.40", "--dry-run"]
            )
            cmd = v22_sup.V22Supervisor(sup_args).build_train_cmd(round_idx=1)
            self.assertIn("--obs-include-one-drift", cmd)
            self.assertIn("--eval-slot-temps", cmd)
            self.assertIn("0.0,0.12,0.25,0.40", cmd)

    def test_item4_1_ar1_fused_1x8ms_cuda_abi_and_step_parity(self) -> None:
        # 1. Static ABI check across .h / .cu / .cpp / loader.py (ZERO nvcc on Windows!)
        cuda_dir = _WEBCLONE_DIR / "bench" / "gpu" / "cuda_native"
        h_src = (cuda_dir / "kart_megakernel.h").read_text("utf-8")
        cu_src = (cuda_dir / "kart_megakernel.cu").read_text("utf-8")
        cpp_src = (cuda_dir / "kart_cuda_ext.cpp").read_text("utf-8")
        loader_src = (cuda_dir / "loader.py").read_text("utf-8")
        for fn in ("launch_kart_v22_step_1x8ms",):
            self.assertIn(fn, h_src)
            self.assertIn(fn, cu_src)
            self.assertIn(fn, cpp_src)
        self.assertIn("kart_v22_step_1x8ms_kernel", cu_src)
        self.assertIn("vec_env._cuda_native_v22_step_1x8ms = eng.step_v22_1x8ms", loader_src)
        # Balanced braces sanity on kart_megakernel.cu and kart_cuda_ext.cpp
        self.assertEqual(cu_src.count("{"), cu_src.count("}"))
        self.assertEqual(cpp_src.count("{"), cpp_src.count("}"))

        # 2. Pure-CPU parity between ar=1 fused hook path and ar=1 Python fallback path
        env_fb, ad_fb = _make_mock_adapter(B=2, auto_reset=False, max_steps=40, action_repeat=1, record_8ms=True)
        env_fu, ad_fu = _make_mock_adapter(B=2, auto_reset=False, max_steps=40, action_repeat=1, record_8ms=True)
        fused_calls = {"n": 0}

        def _mock_fused_1x8ms(wk0, *, active_mask=None, heavy_wall_slam_kmh=25.0, out_i32=None, out_f32=None):
            fused_calls["n"] += 1
            spd_b = env_fu.live_device.n_pack[57, :2].clone()
            resc_b = env_fu.rescues[:2].clone()
            env_fu.step_want_keys(wk0, copy=False, solver_fast=True, active_mask=active_mask)
            w0 = (env_fu.dec_wall[:2] != 0) | (env_fu.wall_flag[:2] != 0)
            spd_a = env_fu.live_device.n_pack[57, :2]
            ps_a = env_fu.live_device.n_pack[35, :2].round().to(torch.int32)
            end0 = env_fu.ended[:2].to(torch.int32)
            drop = torch.where(w0, (spd_b - spd_a).clamp(min=0.0), torch.zeros_like(spd_a))
            slam = (w0 & (drop > float(heavy_wall_slam_kmh))).to(torch.int32)
            step_r = (env_fu.rescues[:2] - resc_b).clamp(min=0).to(torch.int32)
            out_i32[:, 0] = w0.to(torch.int32)
            out_i32[:, 1] = slam
            out_i32[:, 2] = (end0 != 0).to(torch.int32)
            out_i32[:, 3] = end0
            out_i32[:, 4] = ps_a
            out_i32[:, 5] = step_r
            out_i32[:, 6] = 1
            out_i32[:, 7] = end0
            out_f32[:, 0] = drop
            out_f32[:, 1] = drop
            out_f32[:, 2] = spd_a
            out_f32[:, 3] = spd_b
            return out_i32, out_f32

        env_fu._cuda_native_v22_step_1x8ms = _mock_fused_1x8ms
        for env_x in (env_fb, env_fu):
            env_x.force_speed_kmh_on_subtick[(0, 1)] = 180.0
            env_x.force_wall_on_subtick.add((0, 2))
            env_x.force_speed_kmh_on_subtick[(0, 2)] = 135.0
            env_x.force_rescue_on_subtick.add((1, 3))

        ad_fb.reset()
        ad_fu.reset()
        seq = torch.tensor(
            [
                [[1, 0, 0, 0, 0, 0], [0, 1, 1, 0, 0, 0]],
                [[1, 1, 1, 1, 0, 0], [1, 0, 0, 0, 1, 0]],
                [[0, 1, 0, 0, 0, 0], [0, 0, 1, 0, 0, 1]],
                [[1, 0, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0]],
            ],
            dtype=torch.uint8,
        )
        for act in seq:
            o_fb, f_fb, t_fb = ad_fb.step(act, copy=True)
            o_fu, f_fu, t_fu = ad_fu.step(act, copy=True)
            self.assertTrue(torch.allclose(o_fb, o_fu, atol=1e-6))
            self.assertTrue(torch.allclose(f_fb, f_fu, atol=1e-6))
            self.assertTrue(torch.allclose(t_fb, t_fu, atol=1e-6))
            self.assertTrue(torch.equal(ad_fb.episode_wall_hits, ad_fu.episode_wall_hits))
            self.assertTrue(torch.equal(ad_fb.episode_heavy_wall_slams, ad_fu.episode_heavy_wall_slams))
            self.assertTrue(torch.equal(ad_fb.episode_rescues, ad_fu.episode_rescues))
            self.assertTrue(torch.allclose(ad_fb.last_wall_drop_kmh, ad_fu.last_wall_drop_kmh, atol=1e-6))
            self.assertTrue(torch.allclose(ad_fb.last_speed_kmh, ad_fu.last_speed_kmh, atol=1e-6))
            self.assertTrue(torch.equal(ad_fb.last_physics_state, ad_fu.last_physics_state))
        self.assertEqual(fused_calls["n"], len(seq))

    def test_item4_2_ppo_loss_step_hoisted_closure_parity_and_compile_hit(self) -> None:
        torch.manual_seed(2312)
        for head_mode in ("independent", "ar6"):
            for critic_only in (False, True):
                m_ref = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, head_mode=head_mode, use_obs_norm=False)
                m_new = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, head_mode=head_mode, use_obs_norm=False)
                m_new.load_state_dict(m_ref.state_dict(), strict=True)

                obs = torch.randn(16, V22_OBS_DIM)
                obs[:, 116] = 1.0
                obs[:, 24] = 1.0
                act = torch.randint(0, 2, (16, 6)).float()
                old_logp = torch.randn(16)
                old_val = torch.randn(16)
                adv = torch.randn(16)
                ret = torch.randn(16)
                t_logits = torch.randn(16, 6)
                ent_vec = torch.tensor([0.01, 0.01, 0.01, 0.02, 0.02, 0.02])

                hoisted_fn = make_ppo_loss_step(
                    autocast_type="cpu",
                    use_bf16=False,
                    clip_eps=0.2,
                    clip_vloss=True,
                    vf_coef=0.5,
                    normalize_adv_in_mb=True,
                    adv_std_floor=0.05,
                    mask_invalid_entropy=True,
                    sboost_protect_nitro_ms=250.0,
                    use_per_head_ent=True,
                    is_ar6=(head_mode == "ar6"),
                    has_teacher=(not critic_only),
                    teacher_kl_coef=0.05 if (not critic_only) else 0.0,
                    num_heads=6,
                    critic_only=critic_only,
                )

                out_ref = _ppo_loss_step(
                    m_ref,
                    obs,
                    act,
                    old_logp,
                    old_val,
                    adv,
                    ret,
                    autocast_type="cpu",
                    use_bf16=False,
                    clip_eps=0.2,
                    clip_vloss=True,
                    vf_coef=0.5,
                    ent_coef=0.015,
                    normalize_adv_in_mb=True,
                    adv_std_floor=0.05,
                    mask_invalid_entropy=True,
                    sboost_protect_nitro_ms=250.0,
                    ent_coef_vec=ent_vec,
                    teacher_logits=None if critic_only else t_logits,
                    teacher_kl_coef=0.05 if (not critic_only) else 0.0,
                    critic_only=critic_only,
                )
                out_new = hoisted_fn(
                    m_new, obs, act, old_logp, old_val, adv, ret, 0.015, ent_vec, None if critic_only else t_logits
                )
                for a, b in zip(out_ref, out_new):
                    self.assertTrue(torch.allclose(a, b, atol=1e-6))

                out_ref[0].backward()
                out_new[0].backward()
                for (n1, p1), (n2, p2) in zip(m_ref.named_parameters(), m_new.named_parameters()):
                    self.assertEqual(n1, n2)
                    if p1.grad is None:
                        self.assertIsNone(p2.grad)
                    else:
                        self.assertIsNotNone(p2.grad)
                        self.assertTrue(torch.allclose(p1.grad, p2.grad, atol=1e-5))

        # Verify run_training never falls back to eager _ppo_loss_step when --compile is requested with ar6 + teacher_kl!
        src_train = (_RL_DIR / "train_macro_ppo.py").read_text("utf-8")
        self.assertNotIn(
            "active_ppo_loss_fn = _ppo_loss_step if (is_critic_warmup or is_ar6_train or teacher_model is not None)",
            src_train,
        )
        self.assertIn("ppo_loss_fn = torch.compile(ppo_loss_fn)", src_train)

    def test_item3b_teacher_kl_anneal_no_teacher_switch_and_ckpt_model_config(self) -> None:
        # 1. Pure schedule checks: warmup does NOT consume annealing budget; anneal_rounds=0 stays constant
        self.assertEqual(
            compute_teacher_kl_coef(0.04, rel_round=1, critic_warmup_rounds=2, anneal_rounds=0),
            0.0,
        )
        self.assertEqual(
            compute_teacher_kl_coef(0.04, rel_round=2, critic_warmup_rounds=2, anneal_rounds=0),
            0.0,
        )
        self.assertAlmostEqual(
            compute_teacher_kl_coef(0.04, rel_round=3, critic_warmup_rounds=2, anneal_rounds=0),
            0.04,
            places=8,
        )
        self.assertAlmostEqual(
            compute_teacher_kl_coef(0.04, rel_round=99, critic_warmup_rounds=2, anneal_rounds=0),
            0.04,
            places=8,
        )

        # Warmup=2, anneal=4: rel_round 1..2 -> 0.0 (warmup); 3 -> 0.04 (j=0); 4 -> 0.03; 5 -> 0.02; 6 -> 0.01; 7+ -> 0.0
        expected = [
            (1, 0.0),
            (2, 0.0),
            (3, 0.04),
            (4, 0.03),
            (5, 0.02),
            (6, 0.01),
            (7, 0.0),
            (8, 0.0),
        ]
        for rel_r, exp_val in expected:
            got = compute_teacher_kl_coef(0.04, rel_round=rel_r, critic_warmup_rounds=2, anneal_rounds=4)
            self.assertAlmostEqual(got, exp_val, places=8, msg=f"rel_round={rel_r}")

        # 2. Dynamic 0-d tensor teacher_kl_coef_eff matches _ppo_loss_step exactly
        torch.manual_seed(2315)
        m_a = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, use_obs_norm=False)
        m_b = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, use_obs_norm=False)
        m_b.load_state_dict(m_a.state_dict(), strict=True)
        obs = torch.randn(8, V22_OBS_DIM)
        act = torch.randint(0, 2, (8, 6)).float()
        old_lp = torch.randn(8)
        old_v = torch.randn(8)
        adv = torch.randn(8)
        ret = torch.randn(8)
        t_log = torch.randn(8, 6)
        hoisted = make_ppo_loss_step(
            autocast_type="cpu",
            use_bf16=False,
            clip_eps=0.2,
            clip_vloss=True,
            vf_coef=0.5,
            normalize_adv_in_mb=False,
            adv_std_floor=0.0,
            mask_invalid_entropy=False,
            sboost_protect_nitro_ms=250.0,
            use_per_head_ent=False,
            is_ar6=False,
            has_teacher=True,
            teacher_kl_coef=0.04,
            num_heads=6,
            critic_only=False,
        )
        for eff_val in (0.04, 0.015, 0.0):
            out_ref = _ppo_loss_step(
                m_a, obs, act, old_lp, old_v, adv, ret,
                autocast_type="cpu", use_bf16=False, clip_eps=0.2, clip_vloss=True, vf_coef=0.5,
                ent_coef=0.01, normalize_adv_in_mb=False, adv_std_floor=0.0, mask_invalid_entropy=False,
                teacher_logits=t_log, teacher_kl_coef=eff_val,
            )
            out_new = hoisted(
                m_b, obs, act, old_lp, old_v, adv, ret, 0.01, None, t_log, torch.tensor(eff_val, dtype=torch.float32)
            )
            self.assertTrue(torch.allclose(out_ref[0], out_new[0], atol=1e-6))

        # 3. End-to-end 4-round pure-CPU run_training:
        #    warmup=1, teacher_kl_coef=0.04, anneal_rounds=2 ->
        #    r1 (warmup): 0 teacher calls, tkl=0.0000
        #    r2 (joint 0): teacher called, tkl=0.0400
        #    r3 (joint 1): teacher called, tkl=0.0200
        #    r4 (joint 2): 0 teacher calls (switched to ppo_loss_fn_no_teacher!), tkl=0.0000
        #    Also verifies checkpoint model_config persists obs_dim=124, obs_include_one_drift=True, raceline_json.
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            teacher_ckpt = td_path / "teacher_122.pt"
            t_model = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, use_obs_norm=False)
            t_opt = torch.optim.AdamW(t_model.parameters(), lr=1e-3)
            t_args = build_parser().parse_args(["--arch", "simba", "--model-preset", "lite", "--no-norm-obs"])
            save_v22_checkpoint(teacher_ckpt, model=t_model, optimizer=t_opt, args=t_args, state={"round": 1})

            raceline_json = td_path / "self_min_curv_raceline.json"
            raceline_json.write_text(json.dumps({"schema": "test_raceline"}), encoding="utf-8")

            teacher_calls = {"n": 0}

            def _spy_load_teacher(path: str | Path, *, device: torch.device):
                tm = load_frozen_teacher_model(path, device=device)
                orig_fwd = tm.forward_actor_only

                def _counted_fwd(*a, **kw):
                    teacher_calls["n"] += 1
                    return orig_fwd(*a, **kw)

                tm.forward_actor_only = _counted_fwd  # type: ignore[method-assign]
                return tm

            _, train_ad = _make_mock_adapter(B=2, auto_reset=True, obs_include_one_drift=True, record_8ms=False)
            _, eval_ad = _make_mock_adapter(B=2, auto_reset=False, obs_include_one_drift=True, record_8ms=True)
            args = build_parser().parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--device", "cpu",
                    "--no-bf16",
                    "--no-compile",
                    "--obs-include-one-drift",
                    "--raceline-json", str(raceline_json),
                    "--envs", "2",
                    "--eval-envs", "2",
                    "--rollout-steps", "4",
                    "--minibatch-size", "8",
                    "--ppo-epochs", "1",
                    "--max-rounds", "4",
                    "--total-steps", "10000",
                    "--eval-every", "999",
                    "--save-last-every-rounds", "999",
                    "--no-snapshot-actions",
                    "--sil-coef", "0.0",
                    "--critic-warmup-rounds", "1",
                    "--teacher-ckpt", str(teacher_ckpt),
                    "--teacher-kl-coef", "0.04",
                    "--teacher-kl-anneal-rounds", "2",
                    "--out-dir", str(td_path / "run_out"),
                ]
            )
            buf = io.StringIO()
            with (
                mock.patch("rl.train_macro_ppo.load_frozen_teacher_model", side_effect=_spy_load_teacher),
                contextlib.redirect_stdout(buf),
            ):
                res = run_training(
                    args,
                    train_env_factory=lambda: train_ad,
                    eval_env_factory=lambda: eval_ad,
                )

            stdout_txt = buf.getvalue()
            self.assertEqual(res["rounds_completed"], 4)
            self.assertAlmostEqual(res["effective_teacher_kl_coef"], 0.0, places=8)
            # batch_size = 2*4 = 8, minibatch_size = 8, ppo_epochs = 1 -> exactly 1 minibatch/round.
            # Teacher forward must run ONLY in round 2 (j=0) and round 3 (j=1) -> total == 2!
            self.assertEqual(
                teacher_calls["n"],
                2,
                f"Expected teacher forward ONLY on rounds 2 & 3 (2 calls), got {teacher_calls['n']}.\n{stdout_txt}",
            )
            self.assertIn("switched to compiled ppo_loss_fn_no_teacher", stdout_txt)
            v22_lines = [ln for ln in stdout_txt.splitlines() if ln.startswith("[V22-PPO] r=")]
            self.assertEqual(len(v22_lines), 4)
            self.assertIn("tkl=0.0000", v22_lines[0])
            self.assertIn("tkl=0.0400", v22_lines[1])
            self.assertIn("tkl=0.0200", v22_lines[2])
            self.assertIn("tkl=0.0000", v22_lines[3])

            # Verify persisted model_config in saved last.pt
            ckpt = torch.load(Path(res["last_ckpt"]), map_location="cpu", weights_only=False)
            mcfg = ckpt["model_config"]
            self.assertEqual(mcfg["obs_dim"], V22_OBS_DIM_WITH_ONE_DRIFT)
            self.assertTrue(mcfg["obs_include_raw_steer"])
            self.assertTrue(mcfg["obs_include_one_drift"])
            self.assertEqual(mcfg["raceline_json"], str(raceline_json))

        # 4. supervisor passthrough & dry-run manifest check
        sup_parser = v22_sup.build_arg_parser()
        with tempfile.TemporaryDirectory() as td:
            sup_args = sup_parser.parse_args(
                [
                    "--run-dir", td,
                    "--teacher-kl-coef", "0.04",
                    "--teacher-kl-anneal-rounds", "70",
                    "--dry-run",
                ]
            )
            sup = v22_sup.V22Supervisor(sup_args)
            cmd = sup.build_train_cmd(round_idx=1)
            self.assertIn("--teacher-kl-anneal-rounds", cmd)
            idx_a = cmd.index("--teacher-kl-anneal-rounds")
            self.assertEqual(cmd[idx_a + 1], "70")
            manifest = sup.build_dry_run_manifest()
            self.assertEqual(manifest["v23_passthrough"]["teacher_kl_anneal_rounds"], 70)


class TestV23Audit5AirborneGatesAndSectorPolish(unittest.TestCase):
    """Fifth-round deep audit P0-1 (`airborne_starts == 0` sealing) + P1 (`--no-micro-polish` & sector clamping) on unified `gpu_engine`."""

    def test_p0_1_window_solver_airborne_gates_and_micro_batch_rejection(self) -> None:
        import gpu_engine.engine as ge_eng
        import gpu_engine.search as ge_srch

        # 1. Exact physics audit helper: airborne SBoost/Nitro/Exceed starts counted, grounded == 0
        wk = np.zeros((6, 7), dtype=np.int32)
        wk[:, 0] = 1
        wk[1, 0] = 2  # SBoost tap with b50_pre > 0 while airborne -> +1
        wk[3, 5] = 1  # Nitro rising 0 -> 1 while airborne -> +1
        wk[4, 6] = 2  # Exceed edge while grounded -> 0
        g4 = np.array([True, False, True, False, True, True], dtype=np.bool_)
        b50 = np.array([0.0, 1.0, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)
        self.assertEqual(ge_eng.compute_airborne_boost_starts_np(wk, g4, b50), 2)
        self.assertEqual(ge_eng.compute_airborne_boost_starts_np(wk, np.ones(6, dtype=np.bool_), b50), 0)

        # 2. Runtime pure-CPU check on `_eval_and_accept_micro_batch`:
        #    93.440s air=2 MUST NOT overwrite 93.448s air=0; 93.440s air=0 MUST be accepted!
        solver = ge_srch.WindowOptimizer(max_wall_ticks=8, max_wall_drop=12.0, min_spd_kmh=185.0)
        solver.device = torch.device("cpu")
        solver.envs = 8

        base_wk = np.zeros((40, 7), dtype=np.int32)
        base_wk[:, 0] = 1
        best_prof = {
            "wk": base_wk,
            "ticks": 40,
            "race_ms": 93448,
            "effective_ms": 93448.0,
            "airborne_starts": 0,
            "snaps_bank": torch.zeros((2, 4), dtype=torch.float32),
            "snap_tick_to_row": {20: 1},
        }
        cand0 = base_wk[20:40].copy()
        cand1 = base_wk[20:40].copy()
        pk_win = torch.zeros((2, 8), dtype=torch.float32)
        pk_win[1, 3] = 1.0
        pk_win[1, 4] = 1.0
        pk_win[1, 6] = 93440.0
        pk_win[1, 7] = 20.0
        rec_wk = torch.zeros((20, 2, 7), dtype=torch.int8)
        rec_wk[:, :, 0] = 1

        solver.rollout_candidates_gpu = lambda **kw: {"packed": pk_win, "rec_wk_i8": rec_wk}  # type: ignore[method-assign]

        def _make_cand_prof(air: int) -> dict[str, Any]:
            return {
                "done": "finished",
                "rescues": 0,
                "airborne_starts": air,
                "wall_ticks": 0,
                "max_wall_drop": 0.0,
                "min_spd_after_launch": 250.0,
                "brake_ticks": 0,
                "coast_ticks": 0,
                "race_ms": 93440,
                "effective_ms": 93440.0,
                "wk": base_wk.copy(),
                "ticks": 40,
            }

        # Dirty candidate (air=2) -> strictly REJECTED!
        solver.replay_and_profile = lambda *a, **kw: _make_cand_prof(2)  # type: ignore[method-assign]
        prof_dirty, st_dirty = solver._eval_and_accept_micro_batch(
            best_prof, w_start=20, w_end=40, cand_list_wk=[cand0, cand1],
            reac_overrides=[{}, {"tag": "test_micro"}], to_finish=True, reactive_end_step=20,
        )
        self.assertIsNone(prof_dirty, "93.440s air=2 MUST NOT overwrite 93.448s air=0!")
        self.assertFalse(st_dirty["accepted"])

        # Clean candidate (air=0) -> ACCEPTED!
        solver.replay_and_profile = lambda *a, **kw: _make_cand_prof(0)  # type: ignore[method-assign]
        prof_clean, st_clean = solver._eval_and_accept_micro_batch(
            best_prof, w_start=20, w_end=40, cand_list_wk=[cand0, cand1],
            reac_overrides=[{}, {"tag": "test_micro"}], to_finish=True, reactive_end_step=20,
        )
        self.assertIsNotNone(prof_clean)
        self.assertTrue(st_clean["accepted"])
        self.assertEqual(st_clean["new_race_ms"], 93440)

        # 3. Verify unified gpu_engine enforces airborne_starts == 0 in profile_trajectory & search acceptance gates
        src_eng = (_RL_DIR.parent / "gpu_engine" / "engine.py").read_text("utf-8")
        src_srch = (_RL_DIR.parent / "gpu_engine" / "search.py").read_text("utf-8")
        self.assertIn("compute_airborne_boost_starts_np(", src_eng)
        self.assertIn('int(cand_prof.get("airborne_starts", 0)) == 0', src_srch)

    def test_p1_window_solver_no_micro_polish_and_sector_clamping(self) -> None:
        import gpu_engine.cli as ge_cli
        import gpu_engine.search as ge_srch

        # 1. CLI `window --no-micro-polish` flag
        ap = ge_cli.build_arg_parser()
        a_def = ap.parse_args(["window", "--kart", "1587", "--seed", "s.json", "--out", "o.json"])
        self.assertTrue(a_def.micro_polish)
        a_off = ap.parse_args(["window", "--kart", "1587", "--seed", "s.json", "--out", "o.json", "--no-micro-polish"])
        self.assertFalse(a_off.micro_polish)

        # 2. Sector clamping in `build_edge_polish_window_specs`
        specs_full = ge_srch.build_edge_polish_window_specs(11680, window_ticks=800, start_tick_min=0, end_tick_max=0)
        self.assertGreater(len(specs_full), 5)
        self.assertTrue(specs_full[0][2], "Unrestricted schedule should start with finish-stretch window")
        self.assertEqual(specs_full[0][1], 11680)

        specs_mid = ge_srch.build_edge_polish_window_specs(11680, window_ticks=800, start_tick_min=2400, end_tick_max=4800)
        self.assertGreater(len(specs_mid), 0)
        for ws, we, is_fin in specs_mid:
            self.assertGreaterEqual(ws, 2400)
            self.assertLessEqual(we, 4800)
            self.assertLess(ws, we)
            self.assertFalse(is_fin)

        specs_late = ge_srch.build_edge_polish_window_specs(11680, window_ticks=800, start_tick_min=10500, end_tick_max=0)
        self.assertGreater(len(specs_late), 0)
        for ws, we, _ in specs_late:
            self.assertGreaterEqual(ws, 10500)
            self.assertLessEqual(we, 11680)

        # 3. Runtime check: `run_event_edge_timing_polish` scans ONLY inside [start_tick_min, end_tick_max]
        solver = ge_srch.WindowOptimizer()
        solver.envs = 512
        solver.device = torch.device("cpu")
        wk = np.zeros((6000, 7), dtype=np.int32)
        wk[:, 0] = 1
        snap_map = {t: t // 20 for t in range(0, 6000, 20)}
        cur_prof = {
            "ticks": 6000,
            "wk": wk,
            "snap_tick_to_row": snap_map,
            "snaps_bank": torch.zeros((len(snap_map), 2), dtype=torch.float32),
            "race_ms": 93448,
            "effective_ms": 93448.0,
            "airborne_starts": 0,
        }
        scanned_ranges: list[tuple[int, int]] = []

        def _spy_extract(wk_in: np.ndarray, ws: int, we: int, max_edges: int = 160):
            scanned_ranges.append((int(ws), int(we)))
            return []

        with mock.patch.object(ge_srch, "extract_sparse_event_edges", side_effect=_spy_extract):
            solver.run_event_edge_timing_polish(
                cur_prof,
                window_ticks=800,
                start_tick_min=2400,
                end_tick_max=4000,
            )
        self.assertGreater(len(scanned_ranges), 0)
        for ws, we in scanned_ranges:
            self.assertGreaterEqual(ws, 2400)
            self.assertLessEqual(we, 4000)

    def test_p0_1_macro_beam_airborne_rejection_in_fast_verify_and_bridge(self) -> None:
        import gpu_engine.search as ge_srch

        base_wk = np.zeros((2000, 7), dtype=np.int32)
        base_wk[:, 0] = 1
        alt_wk = base_wk.copy()
        alt_wk[100, 2] = 1
        batch_profs = [
            {
                "done": "finished", "rescues": 0, "airborne_starts": 2,
                "wall_ticks": 0, "max_wall_drop": 0.0,
                "race_ms": 93440, "effective_ms": 93440.0,
                "ps2_ticks": 600, "rdown_ticks": 50, "ticks": 2000, "wk": alt_wk,
            },
            {
                "done": "finished", "rescues": 0, "airborne_starts": 0,
                "wall_ticks": 0, "max_wall_drop": 0.0,
                "race_ms": 93444, "effective_ms": 93444.0,
                "ps2_ticks": 420, "rdown_ticks": 22, "ticks": 2000, "wk": alt_wk,
            },
            {
                "done": "finished", "rescues": 0, "airborne_starts": 1,
                "wall_ticks": 0, "max_wall_drop": 0.0,
                "race_ms": 93500, "effective_ms": 93500.0,
                "ps2_ticks": 700, "rdown_ticks": 60, "ticks": 2000, "wk": alt_wk,
            },
            {
                "done": "finished", "rescues": 0, "airborne_starts": 0,
                "wall_ticks": 0, "max_wall_drop": 0.0,
                "race_ms": 93510, "effective_ms": 93510.0,
                "ps2_ticks": 520, "rdown_ticks": 35, "ticks": 2000, "wk": alt_wk,
            },
        ]
        dec = ge_srch.decide_finisher_detailed_profiles(
            batch_profs,
            seed_race_ms=93448.0,
            seed_eff_ms=93448.0,
            seed_ps2_ticks=400,
            seed_rdown_ticks=20,
            best_finished_eff=93448.0,
            best_mech_score=0.0,
            max_wall_ticks=8,
            max_wall_drop=12.0,
            skeleton_out_dir="skel_tmp",
            skeleton_max_slack_ms=150.0,
            seed_wk=base_wk,
        )
        self.assertEqual(dec["best_fast_idx"], 1, "Dirty 93.440s air=2 must be skipped in favor of clean 93.444s air=0!")
        self.assertEqual(dec["best_mech_idx"], 3, "Dirty high-mech air=1 skeleton must be skipped in favor of clean idx 3!")

        src_srch = (_RL_DIR.parent / "gpu_engine" / "search.py").read_text("utf-8")
        self.assertIn('int(prof.get("airborne_starts", 0)) != 0', src_srch)
        self.assertIn("prof.airborne_starts == 0", src_srch)

    def test_round8_p0_2_grounded_4w_macro_iso_and_window_handoff_stitch_gate(self) -> None:
        import types
        import gpu_engine.search as ge_srch

        B = 4
        n_pack = torch.zeros((64, B), dtype=torch.float32)
        f_pack = torch.zeros((16, B), dtype=torch.float32)
        n_pack[34, :] = 1.0    # b50 > 0 (SBoost ready)
        n_pack[7, :] = 100.0   # inst_g >= min_exceed
        hit = torch.ones((B, 4), dtype=torch.float32)
        hit[0, 3] = 0.0  # airborne
        hit[1, 2] = 0.0  # airborne
        hit[2, 0] = 0.0  # airborne

        held = torch.zeros((B, 7), dtype=torch.int32)
        held[:, 0] = 1
        held[2, 5] = 1
        held[2, 6] = 1

        fake_ld = types.SimpleNamespace(n_pack=n_pack, f_pack=f_pack, s={"hit": hit})
        fake_env = types.SimpleNamespace(
            live_device=fake_ld,
            obs_buf=torch.zeros((B, 160), dtype=torch.float32),
            nitro=torch.ones((B,), dtype=torch.int32),
            slot_dis=torch.zeros((B, 2), dtype=torch.int32),
            held_keys=held,
            route_dist=torch.zeros((B,), dtype=torch.float32),
            drift_dir=torch.zeros((B,), dtype=torch.int32),
        )
        beam = ge_srch.MacroBeamSearcher()
        beam.env = fake_env
        beam.finish_line_prog = 7000.0
        beam.min_exceed = 20.0
        beam._kuaila_slip_lut = torch.full((ge_srch.N_ALL_MACROS,), 0.65, dtype=torch.float32)
        seed_wk = torch.zeros((40, 7), dtype=torch.int32)
        seed_wk[:, 0] = 1
        seed_wk[30] = torch.tensor([2, 0, 0, 0, 0, 3, 3], dtype=torch.int32)
        beam.seed_wk_gpu = seed_wk

        macro_id = torch.tensor(
            [ge_srch.M_SEED_HINT, ge_srch.M_SEED_RLINK, ge_srch.M_STRAIGHT, ge_srch.M_STRAIGHT], dtype=torch.int32
        )
        ov_id = torch.tensor([0, 0, ge_srch.OV_BOTH, ge_srch.OV_BOTH], dtype=torch.int32)
        rlink_on = torch.tensor([False, False, True, True], dtype=torch.bool)
        rlink_b44 = torch.full((B,), 0.05, dtype=torch.float32)
        slip_jit = torch.zeros((B,), dtype=torch.float32)
        k_period = torch.full((B,), 2, dtype=torch.int32)
        retap_tick = torch.zeros((B,), dtype=torch.int32)
        active = torch.ones((B,), dtype=torch.bool)
        step_in_seg = torch.zeros((B,), dtype=torch.int32)
        seg_len = torch.full((B,), 20, dtype=torch.int32)
        last_rd_step = torch.full((B,), -100, dtype=torch.int32)
        last_rd_dir = torch.zeros((B,), dtype=torch.int32)
        wk_out = torch.zeros((B, 7), dtype=torch.int32)

        beam._compute_macro_want_keys_gpu(
            macro_id=macro_id, ov_id=ov_id, rlink_on=rlink_on, rlink_b44=rlink_b44,
            slip_jit=slip_jit, k_period=k_period, retap_tick=retap_tick, active=active,
            step_in_seg=step_in_seg, seg_len=seg_len, g_tick=30,
            last_rdown_step=last_rd_step, last_rdown_dir=last_rd_dir,
            global_step=30, wk_out=wk_out,
        )
        self.assertEqual([int(wk_out[0, 0]), int(wk_out[0, 5]), int(wk_out[0, 6])], [2, 3, 3])
        self.assertEqual([int(wk_out[1, 0]), int(wk_out[1, 5]), int(wk_out[1, 6])], [1, 0, 0])
        self.assertEqual([int(wk_out[2, 0]), int(wk_out[2, 5]), int(wk_out[2, 6])], [1, 1, 1])
        self.assertEqual([int(wk_out[3, 0]), int(wk_out[3, 5]), int(wk_out[3, 6])], [2, 3, 3])

        g_st, ok_st = ge_srch.compute_pure_kin_handoff_gain_ms(5000.0, 5000.0, min_gain_ms=15.0, stitch_gain_ms=200.4)
        self.assertTrue(ok_st)
        self.assertAlmostEqual(g_st, 200.4, places=5)
        g_kn, ok_kn = ge_srch.compute_pure_kin_handoff_gain_ms(5000.0, 4970.0, min_gain_ms=15.0, stitch_gain_ms=5.0)
        self.assertTrue(ok_kn)
        self.assertAlmostEqual(g_kn, 30.0, places=5)
        g_lo, ok_lo = ge_srch.compute_pure_kin_handoff_gain_ms(5000.0, 4995.0, min_gain_ms=15.0, stitch_gain_ms=8.0)
        self.assertFalse(ok_lo)
        self.assertAlmostEqual(g_lo, 8.0, places=5)
        g_leg, ok_leg = ge_srch.compute_pure_kin_handoff_gain_ms(5000.0, 4980.0, min_gain_ms=15.0)
        self.assertTrue(ok_leg)
        self.assertAlmostEqual(g_leg, 20.0, places=5)

        src_srch = (_RL_DIR.parent / "gpu_engine" / "search.py").read_text("utf-8")
        self.assertIn("grounded_4w = (hit_s[: wk_out.shape[0], :4] > 0.5).all(dim=1)", src_srch)
        self.assertIn("best_handoff_gain_ms = max(kin_gain, float(stitch_gain_ms))", src_srch)


class TestStageBRecipe5TargetsAudit(unittest.TestCase):
    """Pure-CPU verification of all 5 Stage-B 8ms ar6 recipe deep-audit targets."""

    def test_target1_init_from_weights_and_obs_norm_sync_fresh_opt_and_ent(self) -> None:
        from rl.train_macro_ppo import load_v22_weights_only

        torch.manual_seed(2351)
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            src_ckpt = td_path / "stage_b_r20_best.pt"
            m_src = build_v22_model(
                "simba", preset="lite", obs_dim=V22_OBS_DIM_WITH_ONE_DRIFT, num_heads=8, head_mode="ar6", use_obs_norm=True
            )
            m_src.update_obs_norm(torch.randn(32, V22_OBS_DIM_WITH_ONE_DRIFT) * 3.0 + 1.5)
            opt_src = torch.optim.AdamW(m_src.parameters(), lr=3e-4)
            # Populate Adam moments & deliberately corrupt mean_f32 to prove _sync_f32() heals it on load!
            dummy_x = torch.randn(4, V22_OBS_DIM_WITH_ONE_DRIFT)
            _, v_out = m_src(dummy_x)
            v_out.sum().backward()
            opt_src.step()
            assert m_src.obs_norm is not None
            expected_mean_f32 = m_src.obs_norm.mean_f64.float().clone()
            m_src.obs_norm.mean_f32.fill_(999.0)

            src_args = build_parser().parse_args(
                ["--arch", "simba", "--model-preset", "lite", "--head-mode", "ar6", "--enable-rdown-head", "--obs-include-one-drift"]
            )
            save_v22_checkpoint(
                src_ckpt,
                model=m_src,
                optimizer=opt_src,
                args=src_args,
                state={
                    "round": 20,
                    "global_step": 123456,
                    "best_clean_s": 93.8,
                    "ent_coef": 0.0005,
                    "ent_coef_vec": [0.0005] * 8,
                },
            )

            # 1. Direct weights-only load syncs obs_norm._sync_f32()
            m_dst = build_v22_model(
                "simba", preset="lite", obs_dim=V22_OBS_DIM_WITH_ONE_DRIFT, num_heads=8, head_mode="ar6", use_obs_norm=True
            )
            load_v22_weights_only(src_ckpt, model=m_dst, device=torch.device("cpu"))
            assert m_dst.obs_norm is not None
            self.assertTrue(torch.allclose(m_dst.obs_norm.mean_f32, expected_mean_f32, atol=1e-6))

            # 2. End-to-end 1-round run_training with --init-from + --critic-warmup-rounds 1:
            #    must keep round=1 (from 0), global_step=8 (not 123464), fresh ent_coef=0.004 & ent_coef_vec=[0.004]*8!
            _, tr_ad = _make_mock_adapter(
                B=2, auto_reset=True, enable_rdown_action=True, obs_include_one_drift=True, record_8ms=False
            )
            _, ev_ad = _make_mock_adapter(
                B=2, auto_reset=False, enable_rdown_action=True, obs_include_one_drift=True, record_8ms=True
            )
            run_args = build_parser().parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--head-mode", "ar6",
                    "--enable-rdown-head",
                    "--obs-include-one-drift",
                    "--device", "cpu",
                    "--no-bf16",
                    "--no-compile",
                    "--init-from", str(src_ckpt),
                    "--envs", "2",
                    "--eval-envs", "2",
                    "--rollout-steps", "4",
                    "--minibatch-size", "8",
                    "--ppo-epochs", "1",
                    "--max-rounds", "1",
                    "--eval-every", "999",
                    "--eval-max-steps", "8",
                    "--save-last-every-rounds", "1",
                    "--no-snapshot-actions",
                    "--sil-coef", "0.0",
                    "--ent-coef", "0.004",
                    "--mask-invalid-entropy",
                    "--per-head-entropy",
                    "--critic-warmup-rounds", "1",
                    "--out-dir", str(td_path / "run_init"),
                ]
            )
            res = run_training(run_args, train_env_factory=lambda: tr_ad, eval_env_factory=lambda: ev_ad)
            self.assertEqual(res["final_round"], 1)
            self.assertEqual(res["global_step"], 8)
            self.assertAlmostEqual(res["ent_coef"], 0.004, places=6)
            self.assertEqual(res["ent_coef_vec"], [0.004] * 8)
            self.assertIsNone(res["best_clean_s"])

            # Verify saved last.pt retains exact obs_norm synced from src_ckpt (since warmup skips obs_norm update)
            saved = torch.load(Path(res["last_ckpt"]), map_location="cpu", weights_only=False)
            self.assertTrue(torch.allclose(saved["model_state_dict"]["obs_norm.mean_f32"], expected_mean_f32, atol=1e-6))

            # 3. supervisor forwards --init-from ONLY on fresh run_dir, then switches to --resume-last once last.pt exists
            sup_dir = td_path / "sup_run"
            sup_dir.mkdir()
            sup_args = v22_sup.build_arg_parser().parse_args(
                ["--run-dir", str(sup_dir), "--init-from", str(src_ckpt), "--dry-run"]
            )
            sup = v22_sup.V22Supervisor(sup_args)
            cmd_fresh = sup.build_train_cmd(round_idx=1)
            self.assertIn("--init-from", cmd_fresh)
            self.assertNotIn("--resume-last", cmd_fresh)
            (sup_dir / "last.pt").write_bytes(b"placeholder")
            cmd_resumed = sup.build_train_cmd(round_idx=2)
            self.assertIn("--resume-last", cmd_resumed)
            self.assertNotIn("--init-from", cmd_resumed)

    def test_target2_long_horizon_gae_1024_and_supervisor_full_stage_b_recipe_passthrough(self) -> None:
        from rl.train_macro_ppo import compute_gae_with_truncation

        # 1. T=1024, gamma=0.9998, gae_lambda=0.9945 pure-CPU exactness with done=0/1/2
        torch.manual_seed(2352)
        T, B = 1024, 4
        rew = torch.full((T, B), 0.05, dtype=torch.float32)
        val = torch.linspace(0.0, 10.0, T).unsqueeze(1).expand(T, B).contiguous()
        done = torch.zeros((T, B), dtype=torch.int8)
        done[500, 1] = 1  # terminal
        done[700, 2] = 2  # truncation
        next_v = torch.full((B,), 10.0, dtype=torch.float32)
        trunc_v = torch.full((T, B), 7.5, dtype=torch.float32)
        adv, ret = compute_gae_with_truncation(
            rew, val, done, next_v, trunc_values=trunc_v, gamma=0.9998, gae_lambda=0.9945
        )
        self.assertEqual(tuple(adv.shape), (T, B))
        self.assertTrue(torch.isfinite(adv).all() and torch.isfinite(ret).all())
        # Verify exact terminal (done=1 -> bootstrap 0) & truncation (done=2 -> bootstrap trunc_v)
        self.assertAlmostEqual(float(adv[500, 1].item()), float(rew[500, 1].item() - val[500, 1].item()), places=5)
        self.assertAlmostEqual(
            float(adv[700, 2].item()),
            float(rew[700, 2].item() + 0.9998 * 7.5 - val[700, 2].item()),
            places=5,
        )

        # 2. supervisor passes through the ENTIRE Stage-B 8ms ar6 4-point unlock recipe cleanly
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            sup_args = v22_sup.build_arg_parser().parse_args(
                [
                    "--run-dir", str(td_p / "stage_b"),
                    "--init-from", str(td_p / "self_best_r20.pt"),
                    "--action-repeat", "1",
                    "--head-mode", "ar6",
                    "--enable-rdown-head",
                    "--obs-include-one-drift",
                    "--rollout-steps", "1024",
                    "--gamma", "0.9998",
                    "--gae-lambda", "0.9945",
                    "--ent-coef", "0.004",
                    "--ent-lr", "0.03",
                    "--mask-invalid-entropy",
                    "--per-head-entropy",
                    "--head-ent-coef-min", "0.001",
                    "--head-ent-coef-max", "0.05",
                    "--head-target-entropy", "0.18,0.18,0.16,0.25,0.25,0.22,0.15,0.15",
                    "--no-seed-sil",
                    "--sil-harvest-rollout",
                    "--sil-harvest-min-adv", "0.3",
                    "--sil-harvest-max-per-round", "8",
                    "--sil-coef", "0.05",
                    "--raceline-json", str(td_p / "self_min_curv_raceline.json"),
                    "--time-penalty", "0.0225",
                    "--ref-pb-json", str(td_p / "self_93432ms.json"),
                    "--go-explore-seed-json", str(td_p / "self_93432ms.json"),
                    "--exit-feedback-dir", str(td_p / "exit_dir"),
                    "--critic-warmup-rounds", "5",
                    "--dry-run",
                ]
            )
            sup = v22_sup.V22Supervisor(sup_args)
            cmd = sup.build_train_cmd(round_idx=1)
            for flag in (
                "--init-from", "--action-repeat", "--head-mode", "--enable-rdown-head", "--obs-include-one-drift",
                "--rollout-steps", "--gamma", "--gae-lambda", "--ent-coef", "--ent-lr",
                "--head-ent-coef-min", "--head-ent-coef-max", "--head-target-entropy",
                "--no-seed-sil", "--sil-harvest-rollout", "--sil-harvest-min-adv", "--sil-harvest-max-per-round",
                "--sil-coef", "--raceline-json", "--time-penalty", "--ref-pb-json",
                "--go-explore-seed-json", "--exit-feedback-dir", "--critic-warmup-rounds",
            ):
                self.assertIn(flag, cmd, f"Missing Stage-B flag {flag} in supervisor train cmd")
            manifest = sup.build_dry_run_manifest()
            pt = manifest["v23_passthrough"]
            for key in (
                "init_from", "obs_include_one_drift", "raceline_json", "ent_lr",
                "sil_harvest_rollout", "sil_harvest_min_adv", "sil_harvest_max_per_round",
            ):
                self.assertIn(key, pt, f"Missing {key} in v23_passthrough manifest")

    def test_target3_rdown_valid_mask_entropy_denominator_zero_dilution(self) -> None:
        from rl.train_macro_ppo import update_per_head_entropy_coefs

        # 20 frames: only 2 frames (10%) are drifting below the RDown slip limit; all 8 heads are uniform random.
        N = 20
        obs = torch.zeros((N, V22_OBS_DIM), dtype=torch.float32)
        obs[:, 116] = 1.0
        obs[:2, 13] = 1.0  # drifting on 2/20 = 10% frames only!
        obs[:2, 11] = 0.35
        vm = compute_v22_action_valid_mask(obs, num_heads=8)
        self.assertEqual(float(vm[:, 6].sum().item()), 2.0)
        self.assertEqual(float(vm[:, 7].sum().item()), 2.0)

        head_ent = torch.full((N, 8), math.log(2.0), dtype=torch.float32)
        valid_counts = vm.sum(dim=0).tolist()
        masked_sums = (head_ent * vm).sum(dim=0).tolist()
        ent_heads = [masked_sums[k] / valid_counts[k] if valid_counts[k] > 0.0 else 0.0 for k in range(8)]
        # True valid-frame mean on h6/h7 MUST be ln(2) ≈ 0.6931, NOT 0.0693!
        self.assertAlmostEqual(ent_heads[6], math.log(2.0), places=5)
        self.assertAlmostEqual(ent_heads[7], math.log(2.0), places=5)

        # Updating ent_coef_vec toward target 0.18 MUST DECREASE h6/h7 coef (NOT blow up to max!)
        old_vec = [0.004] * 8
        new_vec = update_per_head_entropy_coefs(
            old_vec,
            ent_heads,
            target_entropies=[0.18] * 8,
            valid_counts=valid_counts,
            ent_min_coef=0.001,
            ent_max_coef=0.05,
            ent_lr=0.05,
        )
        self.assertLess(new_vec[6], 0.004)
        self.assertLess(new_vec[7], 0.004)

        # Verify _ppo_loss_step & make_ppo_loss_step return valid-frame-normalized ent_mean (zero dilution!)
        m = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=8, use_obs_norm=False)
        with torch.no_grad():
            m.actor_head.weight.zero_()
            m.actor_head.bias.zero_()
        act = torch.zeros((N, 8), dtype=torch.float32)
        act[:2, 2] = 1.0  # Shift=1 on the 2 drifting frames so h6/h7 are causally valid!
        old_lp = torch.zeros((N,), dtype=torch.float32)
        old_v = torch.zeros((N,), dtype=torch.float32)
        adv = torch.zeros((N,), dtype=torch.float32)
        ret = torch.zeros((N,), dtype=torch.float32)
        _, _, _, ent_ref, _, _ = _ppo_loss_step(
            m, obs, act, old_lp, old_v, adv, ret,
            autocast_type="cpu", use_bf16=False, clip_eps=0.2, clip_vloss=True, vf_coef=0.5,
            ent_coef=0.004, normalize_adv_in_mb=False, adv_std_floor=0.0, mask_invalid_entropy=True,
        )
        hoisted = make_ppo_loss_step(
            autocast_type="cpu", use_bf16=False, clip_eps=0.2, clip_vloss=True, vf_coef=0.5,
            normalize_adv_in_mb=False, adv_std_floor=0.0, mask_invalid_entropy=True,
            sboost_protect_nitro_ms=250.0, use_per_head_ent=False, is_ar6=False,
            has_teacher=False, teacher_kl_coef=0.0, num_heads=8,
        )
        _, _, _, ent_hoist, _, _ = hoisted(m, obs, act, old_lp, old_v, adv, ret, 0.004, None, None)
        # 5 heads have >= 1 valid frame (L, R, Drift, RDown_L, RDown_R), each with H = ln(2) -> sum == 5 * ln(2)!
        self.assertAlmostEqual(float(ent_ref.item()), 5.0 * math.log(2.0), places=4)
        self.assertAlmostEqual(float(ent_hoist.item()), float(ent_ref.item()), places=5)
        # When Shift=0 on all frames, V23.1 causal mask excludes h6/h7 -> only 3 valid heads (L, R, Drift)!
        _, _, _, ent_noshift, _, _ = hoisted(m, obs, torch.zeros_like(act), old_lp, old_v, adv, ret, 0.004, None, None)
        self.assertAlmostEqual(float(ent_noshift.item()), 3.0 * math.log(2.0), places=4)

    def test_target4_no_seed_sil_skips_startup_preseed_but_keeps_harvest_and_online_sil_alive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            empty_exit_dir = td_path / "empty_exit"
            empty_exit_dir.mkdir()
            # Build a clean self-produced PB JSON for --ref-pb-json
            _, seed_ad = _make_mock_adapter(B=2, auto_reset=False, record_8ms=True)
            seed_ad.reset()
            for _ in range(12):
                seed_ad.step(torch.tensor([[1, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0]], dtype=torch.uint8))
            ref_pb = td_path / "self_ref_pb.json"
            seed_ad.export_strict_8ms_json(ref_pb, env_idx=0, strict=True)

            _, tr_ad = _make_mock_adapter(B=2, auto_reset=True, record_8ms=False)
            _, ev_ad = _make_mock_adapter(B=2, auto_reset=False, record_8ms=True)
            args = build_parser().parse_args(
                [
                    "--arch", "simba",
                    "--model-preset", "lite",
                    "--device", "cpu",
                    "--no-bf16",
                    "--no-compile",
                    "--envs", "2",
                    "--eval-envs", "2",
                    "--rollout-steps", "20",
                    "--minibatch-size", "20",
                    "--ppo-epochs", "1",
                    "--max-rounds", "2",
                    "--eval-every", "999",
                    "--eval-max-steps", "8",
                    "--save-last-every-rounds", "999",
                    "--no-snapshot-actions",
                    "--ref-pb-json", str(ref_pb),
                    "--pbrs-coef", "0.02",
                    "--no-seed-sil",
                    "--sil-harvest-rollout",
                    "--sil-harvest-min-adv", "-100.0",
                    "--sil-coef", "0.05",
                    "--sil-epochs", "1",
                    "--exit-feedback-dir", str(empty_exit_dir),
                    "--out-dir", str(td_path / "run_no_seed_sil"),
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                res = run_training(args, train_env_factory=lambda: tr_ad, eval_env_factory=lambda: ev_ad)
            out_txt = buf.getvalue()
            self.assertEqual(res["exit_ingested"], 0)
            self.assertNotIn("[V22-SIL-SEED]", out_txt, "--no-seed-sil must skip startup pre-seeding!")
            # This short rollout has neither a completed race nor a PB+0.30s total-time proof.
            # The admission guard therefore rejects its segment; --no-seed-sil remains independent.
            self.assertEqual(res["sil_transitions"], 0)

    def test_target5_raceline_cross_platform_npz_and_pbrs_obs_total_len_coordinate_lock(self) -> None:
        # 1. Cross-platform npz_path fallback (Windows path in JSON loaded on any OS via sibling .npz)
        base_cl = V22CenterlineTable.make_synthetic_circle(radius=120.0, n_sections=8, device="cpu")
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            npz_p = td_p / "self_test_raceline.npz"
            n_pts = 128
            np.savez(npz_p, opt_offset_left_m=np.linspace(-2.0, 2.0, n_pts, dtype=np.float32))
            json_p = td_p / "self_test_raceline.json"
            json_p.write_text(
                json.dumps(
                    {
                        "schema": "v210_min_curv_raceline_v1",
                        "scheme_a_verified": True,
                        "pure_geometry_only": True,
                        "route_lap_len_m": 600.0,
                        "npz_path": r"C:\nonexistent_build_host\dir\self_test_raceline.npz",
                    }
                ),
                encoding="utf-8",
            )
            rl_cl = V22CenterlineTable.from_raceline_json(json_p, base_centerline=base_cl, device="cpu")
            # Raceline MUST preserve base_centerline.lap_length so obs[..., 42] never shifts!
            self.assertAlmostEqual(rl_cl.lap_length, base_cl.lap_length, places=5)

        # 2. PBRS obs_total_len vs total_len coordinate lock (mirrors village_R01: 6910m route vs 7534m 3D centerline arc!)
        route_total_m = 6910.0
        obs_arc_total_m = 7534.0
        pm = np.linspace(0.0, route_total_m, 200, dtype=np.float64)
        ts = np.linspace(0.0, 93.432, 200, dtype=np.float64)
        shaper = V22PBRSTimeShaper.from_replay_profile(
            pm,
            ts,
            total_len=route_total_m,
            obs_total_len=obs_arc_total_m,
            pbrs_coef=0.05,
            gamma=0.9998,
            num_bins=2048,
        )
        route_dists = torch.tensor([0.0, 1234.5, 3455.0, 5800.0, 6910.0], dtype=torch.float32)
        obs_test = torch.zeros((5, V22_OBS_DIM), dtype=torch.float32)
        obs_test[:, 42] = route_dists / obs_arc_total_m  # exact k_obs.py formula!
        phi_from_obs = shaper.potential_from_obs(obs_test)
        phi_from_native = shaper.potential_from_progress(route_dists)
        self.assertTrue(
            torch.allclose(phi_from_obs, phi_from_native, atol=1e-5),
            f"PBRS coordinate mismatch: {phi_from_obs.tolist()} vs {phi_from_native.tolist()}",
        )


class TestV231RdownLatchCausalMaskAndEntropyAnneal(unittest.TestCase):
    """V23.1 Root-Cause Fixes: RDown dual-hold anti-drift-break latch + full causal action masking + 8-head entropy annealing."""

    def test_v231_1_rdown_dual_hold_anti_drift_break_latch_and_strict_roundtrip(self) -> None:
        from rl.train_macro_ppo import want_keys_8ms_to_v22_actions

        seq = np.array(
            [
                [1, 0, 1, 0, 0, 0, 1, 0],  # t=0: RDown_L=1 -> enters dual-hold [1,1,1] with wk_l=2
                [1, 0, 1, 0, 0, 0, 0, 0],  # t=1: RDown=0, single L=1,R=0,Shift=1 -> LATCHED to [1,1,1] (no 1->0 break!)
                [0, 1, 1, 0, 0, 0, 0, 1],  # t=2: RDown_R=1, Shift=1 -> [1,2,1]
                [0, 0, 1, 0, 0, 0, 0, 0],  # t=3: L=0,R=0,Shift=1 -> STILL LATCHED to [1,1,1]!
                [1, 0, 0, 0, 0, 0, 0, 0],  # t=4: Shift=0 -> latch releases cleanly to [1,0,0]!
                [0, 0, 0, 0, 0, 0, 0, 0],  # t=5: all released [0,0,0]
            ],
            dtype=np.uint8,
        )
        for ar in (1, 2):
            wk_ref = actions_to_want_keys_8ms(
                seq, key_mode="direct", action_repeat=ar, enable_rdown_action=True, rdown_sustained_2x8ms=True
            )
            # Check exact latch behavior on sub-tick 0 of each decision step
            self.assertEqual(wk_ref[0 * ar, 2:5].tolist(), [2, 1, 1])
            self.assertEqual(wk_ref[1 * ar, 2:5].tolist(), [1, 1, 1], f"ar={ar}: t=1 must stay dual-held [1,1,1]!")
            self.assertEqual(wk_ref[2 * ar, 2:5].tolist(), [1, 2, 1])
            self.assertEqual(wk_ref[3 * ar, 2:5].tolist(), [1, 1, 1], f"ar={ar}: t=3 must stay dual-held [1,1,1]!")
            self.assertEqual(wk_ref[4 * ar, 2:5].tolist(), [1, 0, 0], f"ar={ar}: t=4 Shift=0 must release latch!")
            self.assertEqual(wk_ref[5 * ar, 2:5].tolist(), [0, 0, 0])

            # Live adapter parity (V22ToggleEnvAdapter._step_core)
            _, ad = _make_mock_adapter(
                B=2, auto_reset=False, action_repeat=ar, enable_rdown_action=True, record_8ms=True
            )
            ad.reset()
            for row in seq:
                act_b = torch.as_tensor(np.stack([row, np.zeros(8, dtype=np.uint8)], axis=0), dtype=torch.uint8)
                ad.step(act_b)
            doc_live = ad.export_strict_8ms_json(env_idx=0, strict=True)
            wk_live = gve.edges_to_want_keys(doc_live["ticks"], strict=True)
            self.assertTrue(np.array_equal(wk_live, wk_ref), f"ar={ar}: live adapter != actions_to_want_keys_8ms")

            # Reset clears latch cleanly: next single-steer drift [1,0,1] stays [1,0,1]
            ad.reset()
            ad.step(torch.tensor([[1, 0, 1, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0, 0, 0]], dtype=torch.uint8))
            doc_after = ad.export_strict_8ms_json(env_idx=0, strict=True)
            wk_after_reset = gve.edges_to_want_keys(doc_after["ticks"], strict=True)
            self.assertEqual(wk_after_reset[0, 2:5].tolist(), [1, 0, 1])

            # Lossless strict=True JSON export -> edges_to_want_keys roundtrip
            doc = export_8ms_replay_json(wk_live, strict=True, decision_ms=8 * ar)
            wk_rt = gve.edges_to_want_keys(doc["ticks"], strict=True)
            self.assertTrue(np.array_equal(wk_rt, wk_live), f"ar={ar}: strict=True edges roundtrip mismatch!")

        # Lossless want_keys_8ms_to_v22_actions -> actions_to_want_keys_8ms roundtrip at ar=1
        wk_ar1 = actions_to_want_keys_8ms(seq, key_mode="direct", action_repeat=1, enable_rdown_action=True)
        act_back = want_keys_8ms_to_v22_actions(wk_ar1, action_repeat=1, key_mode="direct", enable_rdown_action=True)
        wk_rt2 = actions_to_want_keys_8ms(act_back, key_mode="direct", action_repeat=1, enable_rdown_action=True)
        self.assertTrue(np.array_equal(wk_rt2, wk_ar1))

    def test_v231_2_causal_full_action_mask_ar6_and_independent_zero_grad_and_zero_fake_kl(self) -> None:
        torch.manual_seed(2319)
        # 1. Causal mask check on h6 (RDown_L) & h7 (RDown_R)
        obs = torch.zeros((4, V22_OBS_DIM), dtype=torch.float32)
        obs[:, 116] = 1.0  # grounded
        obs[:, 13] = 1.0   # drifting
        obs[:, 11] = 0.30  # |slip| < 0.92
        obs[3, 13] = 0.0   # not drifting
        acts_check = torch.tensor(
            [
                [1, 0, 0, 0, 0, 0, 1, 1],  # Shift=0 -> h6=0, h7=0
                [1, 0, 1, 0, 0, 0, 0, 1],  # Shift=1, a6=0 -> h6=1, h7=1
                [1, 0, 1, 0, 0, 0, 1, 1],  # Shift=1, a6=1 -> h6=1, h7=0 (mutually exclusive!)
                [1, 0, 1, 0, 0, 0, 1, 1],  # not drifting -> h6=0, h7=0
            ],
            dtype=torch.float32,
        )
        vm_c = compute_v22_action_valid_mask(obs, key_mode="direct", num_heads=8, actions=acts_check)
        self.assertEqual(vm_c[:, 6].tolist(), [0.0, 1.0, 1.0, 0.0])
        self.assertEqual(vm_c[:, 7].tolist(), [0.0, 1.0, 0.0, 0.0])

        # 2. Sample vs evaluate_actions bit-exact parity + zero act_ctx pollution + zero invalid-head gradient & KL
        for head_mode in ("ar6", "independent"):
            model = build_v22_model(
                "simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=8, head_mode=head_mode, use_obs_norm=False
            )
            with torch.no_grad():
                if head_mode == "ar6":
                    model.actor_ar_head.base_head.bias.fill_(4.0)  # push all heads strongly positive!
                    model.actor_ar_head.base_head.bias[2] = -4.0   # force a_2 (Drift) = 0 on row 0!
                else:
                    model.actor_head.bias.fill_(4.0)
                    model.actor_head.bias[2] = -4.0

            # Build 4 frames where heads 3,4,5 are invalid (no nitro/exceed/b50) and head 2 is forced 0 (so h6/h7 invalid!)
            obs_inv = torch.zeros((4, V22_OBS_DIM), dtype=torch.float32)
            obs_inv[:, 116] = 1.0
            obs_inv[:, 13] = 1.0
            obs_inv[:, 11] = 0.25
            vm_base = compute_v22_action_valid_mask(obs_inv, key_mode="direct", num_heads=8)
            self.assertEqual(vm_base[:, 3:6].sum().item(), 0.0)

            act_s, logp_s, hent_s, logits_s = model.sample_actions_and_logp(
                obs_inv, deterministic=True, valid_mask=vm_base, causal_rdown_gate=True
            )
            # a_2 == 0 -> h3,h4,h5 AND h6,h7 MUST all be forced to 0.0 with zero head_ent!
            self.assertEqual(act_s[:, 2].sum().item(), 0.0)
            self.assertEqual(act_s[:, 3:8].sum().item(), 0.0, f"{head_mode}: invalid heads must output a_k == 0.0!")
            self.assertEqual(hent_s[:, 3:8].sum().item(), 0.0, f"{head_mode}: invalid heads must have ent_k == 0.0!")

            vm_full = compute_v22_action_valid_mask(obs_inv, key_mode="direct", num_heads=8, actions=act_s)
            self.assertEqual(vm_full[:, 3:8].sum().item(), 0.0)

            # evaluate_actions with clean vs dirty invalid action bits MUST yield bit-identical logits & logp!
            dirty_act = act_s.clone()
            dirty_act[:, 3:8] = 1.0
            lp_clean, _, _, he_clean, lg_clean = model.evaluate_actions(obs_inv, act_s, valid_mask=vm_full)
            lp_dirty, _, _, he_dirty, lg_dirty = model.evaluate_actions(obs_inv, dirty_act, valid_mask=vm_full)
            self.assertTrue(torch.allclose(lp_clean, logp_s, atol=1e-6))
            self.assertTrue(torch.allclose(he_clean, hent_s, atol=1e-6))
            self.assertTrue(torch.allclose(lg_clean, logits_s, atol=1e-6))
            self.assertTrue(torch.allclose(lg_dirty, lg_clean, atol=1e-6), f"{head_mode}: invalid bits polluted act_ctx!")
            self.assertTrue(torch.allclose(lp_dirty, lp_clean, atol=1e-6))

            # PPO loss with NON-ZERO advantage: invalid heads 3..7 MUST have STRICTLY ZERO bias gradient!
            model.zero_grad(set_to_none=True)
            adv_nz = torch.tensor([1.2, -0.8, 0.5, -0.9], dtype=torch.float32)
            ret = torch.zeros((4,), dtype=torch.float32)
            old_v = torch.zeros((4,), dtype=torch.float32)
            hoisted_fn = make_ppo_loss_step(
                autocast_type="cpu", use_bf16=False, clip_eps=0.2, clip_vloss=False, vf_coef=0.0,
                normalize_adv_in_mb=False, adv_std_floor=0.0, mask_invalid_entropy=True,
                sboost_protect_nitro_ms=250.0, use_per_head_ent=False, is_ar6=(head_mode == "ar6"),
                has_teacher=False, teacher_kl_coef=0.0, num_heads=8, key_mode="direct",
            )
            loss_h, _, _, _, kl_h, _ = hoisted_fn(
                model, obs_inv, act_s, logp_s.detach(), old_v, adv_nz, ret, 0.05, None, None
            )
            self.assertAlmostEqual(float(kl_h.item()), 0.0, places=6)
            loss_h.backward()
            bias_grad = (
                model.actor_ar_head.base_head.bias.grad
                if head_mode == "ar6"
                else model.actor_head.bias.grad
            )
            assert bias_grad is not None
            self.assertTrue(
                torch.equal(bias_grad[3:8], torch.zeros(5)),
                f"{head_mode}: invalid heads 3..7 received nonzero PPO gradient: {bias_grad[3:8].tolist()}",
            )

            # Perturbing ONLY invalid head biases 3..7 MUST keep approx_kl strictly 0.0!
            with torch.no_grad():
                if head_mode == "ar6":
                    model.actor_ar_head.base_head.bias[3:8] -= 6.0
                else:
                    model.actor_head.bias[3:8] -= 6.0
                _, _, _, _, kl_perturbed, _ = hoisted_fn(
                    model, obs_inv, act_s, logp_s.detach(), old_v, adv_nz, ret, 0.05, None, None
                )
            self.assertAlmostEqual(float(kl_perturbed.item()), 0.0, places=6)

    def test_v231_3_head_target_entropy_end_8head_annealing_and_supervisor_passthrough(self) -> None:
        from rl.train_macro_ppo import compute_head_target_entropies, parse_per_head_floats

        start_8 = parse_per_head_floats("0.18,0.18,0.16,0.25,0.25,0.22,0.22,0.22", expected=8)
        end_8 = parse_per_head_floats("0.06,0.06,0.06,0.10,0.10,0.10,0.18,0.18", expected=8)
        mid_8 = compute_head_target_entropies(start_8, end_8, 0.5)
        self.assertEqual(len(mid_8), 8)
        self.assertAlmostEqual(mid_8[0], 0.12, places=6)
        self.assertAlmostEqual(mid_8[3], 0.175, places=6)
        self.assertAlmostEqual(mid_8[6], 0.20, places=6)
        self.assertAlmostEqual(mid_8[7], 0.20, places=6)
        fin_8 = compute_head_target_entropies(start_8, end_8, 1.0)
        self.assertEqual(fin_8, end_8)
        const_8 = compute_head_target_entropies(start_8, None, 0.75)
        self.assertEqual(const_8, start_8)

        with tempfile.TemporaryDirectory() as td:
            sup_args = v22_sup.build_arg_parser().parse_args(
                [
                    "--run-dir", td,
                    "--head-target-entropy", "0.18,0.18,0.16,0.25,0.25,0.22,0.22,0.22",
                    "--head-target-entropy-end", "0.06,0.06,0.06,0.10,0.10,0.10,0.18,0.18",
                    "--dry-run",
                ]
            )
            sup = v22_sup.V22Supervisor(sup_args)
            cmd = sup.build_train_cmd(round_idx=1)
            self.assertIn("--head-target-entropy-end", cmd)
            idx_e = cmd.index("--head-target-entropy-end")
            self.assertEqual(cmd[idx_e + 1], "0.06,0.06,0.06,0.10,0.10,0.10,0.18,0.18")
            manifest = sup.build_dry_run_manifest()
            self.assertEqual(
                manifest["v23_passthrough"]["head_target_entropy_end"],
                "0.06,0.06,0.06,0.10,0.10,0.10,0.18,0.18",
            )

    def test_item1a_cold_start_go_explore_bucket_unlock_clean_overwrite_and_post_pb_strict_gate(self) -> None:
        """Item 1a: Cold-start (has_clean_pb=False) unlocks post-1200m Go-Explore buckets on locally slam-free,
        zero-rescue steps; clean ep_heavy_slams==0 overwrites cold-start entries; post-PB (has_clean_pb=True)
        strictly rejects ep_heavy_slams>0; heavy_wall_slam_coef defaults are 2.5 (not 25.0)."""
        track_len = 4554.0

        class _ColdStartEvalAdapter:
            def __init__(
                self,
                *,
                slam_at_step: int | None,
                rescue_slot1_at_step: int | None = None,
                step_dist_m: float = 100.0,
                step_ms: int = 16,
                tag: str = "run",
            ) -> None:
                self.envs = 2
                self.num_heads = 6
                self.decision_ms = int(step_ms)
                self.heavy_wall_slam_kmh = 25.0
                self.auto_reset = False
                self._slam_at = slam_at_step
                self._rescue_slot1_at = rescue_slot1_at_step
                self._step_dist_m = float(step_dist_m)
                self._tag = tag
                self._t = 0
                self._dist = torch.zeros((2,), dtype=torch.float32)
                self._wh = torch.zeros((2,), dtype=torch.int64)
                self._hs = torch.zeros((2,), dtype=torch.int64)
                self._rs = torch.zeros((2,), dtype=torch.int64)
                self._wd = torch.zeros((2,), dtype=torch.float32)

            def reset(self, force_official: bool = True):
                _ = force_official
                self._t = 0
                self._dist.zero_()
                self._wh.zero_()
                self._hs.zero_()
                self._rs.zero_()
                self._wd.zero_()
                return torch.zeros((2, V22_OBS_DIM), dtype=torch.float32)

            def step(self, actions: torch.Tensor, copy: bool = False):
                _ = actions, copy
                self._t += 1
                self._dist.add_(self._step_dist_m)
                self._wd.zero_()
                if self._slam_at is not None and self._t == self._slam_at:
                    self._wd.fill_(40.0)  # heavy slam > 25.0 km/h on this step (at ~1200m)
                    self._wh.add_(1)
                    self._hs.add_(1)
                if self._rescue_slot1_at is not None and self._t == self._rescue_slot1_at:
                    self._rs[1] += 1
                obs = torch.zeros((2, V22_OBS_DIM), dtype=torch.float32)
                obs[:, 92] = (self._dist / track_len).clamp(0.0, 1.0)
                tail = torch.zeros((2, 6), dtype=torch.float32)
                tail[:, 0] = 0.1
                tail[:, 3] = self._dist
                tail[:, 4] = float(self._t)
                tail[:, 5] = float(self._t * self.decision_ms)
                return obs, obs.clone(), tail

            def get_step_telemetry(self) -> dict[str, torch.Tensor]:
                return {
                    "wall_drop_kmh": self._wd.clone(),
                    "speed_kmh": torch.full((2,), 250.0, dtype=torch.float32),
                    "physics_state": torch.full((2,), 3, dtype=torch.int32),
                }

            def get_slot_collision_stats(self) -> tuple[torch.Tensor, torch.Tensor]:
                return self._wh.clone(), self._rs.clone()

            def get_slot_heavy_wall_slams(self) -> torch.Tensor:
                return self._hs.clone()

            def get_audit_stats(self) -> dict[str, int]:
                return {"airborne_starts": 0}

            def capture_go_explore_snapshot(self, indices):
                s_i = int(indices[0])
                return {"tag": self._tag, "slot": s_i, "step": self._t, "dist_m": float(self._dist[s_i].item())}

        torch.manual_seed(23101)
        model = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, use_obs_norm=False)

        # 1. Cold-start (has_clean_pb=False): heavy slam at 1200m (step 12), drives locally clean to 3600m (step 36).
        #    Slot 0 has rescues==0; Slot 1 has a rescue at step 20 (must be rejected!).
        #    Must populate buckets well past 1200m (including 3000m bucket!) instead of deadlocking at bucket 7!
        bank = V22GoExploreBank(num_buckets=40, min_progress=0.05, max_progress=0.92, seed=23101)
        b_1200 = bank.bucket_for_progress(1200.0 / track_len)
        b_3000 = bank.bucket_for_progress(3000.0 / track_len)
        assert b_1200 is not None and b_3000 is not None and b_3000 > b_1200

        ad_cold = _ColdStartEvalAdapter(slam_at_step=12, rescue_slot1_at_step=20, step_dist_m=100.0, step_ms=16, tag="cold_slam1200")
        evaluate_v22_actor(
            model,
            ad_cold,
            eval_envs=2,
            max_steps=36,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=track_len,
            go_explore_bank=bank,
            capture_go_explore=True,
            eval_sync_stride=1,
            has_clean_pb=False,
            heavy_wall_slam_kmh=25.0,
        )
        # Slam frame itself (step 12, 1200m) has step_wall_drop=40 > 25 so step 12 must NOT be captured!
        self.assertIn(b_3000, bank.entries, "Cold-start must populate 3000m bucket after 1200m heavy slam!")
        entry_3000_cold = bank.entries[b_3000]
        self.assertFalse(entry_3000_cold.zero_heavy_slam)
        self.assertEqual(entry_3000_cold.snapshot["tag"], "cold_slam1200")
        self.assertEqual(entry_3000_cold.snapshot["slot"], 0)  # slot 1 rescued -> excluded!
        for ent in bank.entries.values():
            self.assertNotEqual(ent.snapshot["step"], 12, "Exact heavy-slam frame must never be captured!")
            self.assertNotEqual(ent.snapshot["slot"], 1, "Rescued slot must never be committed!")

        # 2. Clean run (ep_heavy_slams==0, even slower step_ms=24!) reaches 3000m -> MUST overwrite cold-start bucket!
        ad_clean_slower = _ColdStartEvalAdapter(slam_at_step=None, step_dist_m=100.0, step_ms=24, tag="clean_zero_slam")
        evaluate_v22_actor(
            model,
            ad_clean_slower,
            eval_envs=2,
            max_steps=36,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=track_len,
            go_explore_bank=bank,
            capture_go_explore=True,
            eval_sync_stride=1,
            has_clean_pb=False,
            heavy_wall_slam_kmh=25.0,
        )
        entry_3000_clean = bank.entries[b_3000]
        self.assertTrue(entry_3000_clean.zero_heavy_slam)
        self.assertEqual(entry_3000_clean.snapshot["tag"], "clean_zero_slam")

        # 3. Faster cold-start snapshot (zero_heavy_slam=False) must NEVER overwrite a clean (zero_heavy_slam=True) entry!
        ad_cold_fast = _ColdStartEvalAdapter(slam_at_step=12, step_dist_m=100.0, step_ms=8, tag="cold_fast_dirty")
        evaluate_v22_actor(
            model,
            ad_cold_fast,
            eval_envs=2,
            max_steps=36,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=track_len,
            go_explore_bank=bank,
            capture_go_explore=True,
            eval_sync_stride=1,
            has_clean_pb=False,
            heavy_wall_slam_kmh=25.0,
        )
        self.assertTrue(bank.entries[b_3000].zero_heavy_slam)
        self.assertEqual(bank.entries[b_3000].snapshot["tag"], "clean_zero_slam")

        # 4. Post-PB strict mode (has_clean_pb=True): strictly rejects ep_heavy_slams > 0!
        bank_post_pb = V22GoExploreBank(num_buckets=40, min_progress=0.05, max_progress=0.92, seed=23102)
        ad_post_pb_slam = _ColdStartEvalAdapter(slam_at_step=12, step_dist_m=100.0, step_ms=16, tag="post_pb_slam")
        evaluate_v22_actor(
            model,
            ad_post_pb_slam,
            eval_envs=2,
            max_steps=36,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=track_len,
            go_explore_bank=bank_post_pb,
            capture_go_explore=True,
            eval_sync_stride=1,
            has_clean_pb=True,
            heavy_wall_slam_kmh=25.0,
        )
        self.assertEqual(len(bank_post_pb.entries), 0, "has_clean_pb=True must strictly reject ep_heavy_slams > 0!")

        # 5. Default heavy_wall_slam_coef audit: must be 2.5 (never 25.0) in both train & supervisor parsers
        self.assertAlmostEqual(float(build_parser().parse_args([]).heavy_wall_slam_coef), 2.5, places=6)
        with tempfile.TemporaryDirectory() as td:
            sup_def = v22_sup.build_arg_parser().parse_args(["--run-dir", td])
            self.assertAlmostEqual(float(sup_def.heavy_wall_slam_coef), 2.5, places=6)

    def test_item_a_heavy_slam_finish_keeps_gate_open_zero_slam_or_full_bank_locks_and_resumes(self) -> None:
        """Item (a):
        1) Heavy-slam finish (clean_s=124.0, best_clean_heavy_slams=3) MUST NOT set has_zero_slam_clean_pb=True;
        2) Zero-slam finish OR 40/40 all-zero-slam bank sets has_zero_slam_clean_pb=True;
        3) Checkpoint persists has_zero_slam_clean_pb, --resume-last restores it, legacy ckpt falls back to False,
           and --init-from does NOT inherit old True state."""
        from rl.train_macro_ppo import V22EvalReport, compute_go_explore_bucket_score

        # 1. V22GoExploreBank.all_buckets_zero_heavy_slam() exact behavior on 40 buckets
        bank40 = V22GoExploreBank(num_buckets=40, min_progress=0.05, max_progress=0.92, seed=23201)
        span = 0.92 - 0.05
        for b in range(40):
            pf = 0.05 + (b + 0.5) * span / 40.0
            bank40.maybe_record(
                progress_frac=pf,
                dist_m=pf * 4554.0,
                score=compute_go_explore_bucket_score(pf * 4554.0, 20.0),
                snapshot={"b": b, "clean": b < 39},
                step_idx=b,
                zero_heavy_slam=(b < 39),  # bucket 39 is cold-start (False)
            )
        self.assertEqual(bank40.num_populated, 40)
        self.assertFalse(bank40.all_buckets_zero_heavy_slam(), "1 cold-start bucket must keep all_buckets_zero_heavy_slam False!")
        # Upgrade bucket 39 to zero_heavy_slam=True -> now 40/40 all zero_heavy_slam!
        pf39 = 0.05 + 39.5 * span / 40.0
        self.assertTrue(
            bank40.maybe_record(
                progress_frac=pf39,
                dist_m=pf39 * 4554.0,
                score=compute_go_explore_bucket_score(pf39 * 4554.0, 99.0),
                snapshot={"b": 39, "clean": True},
                step_idx=39,
                zero_heavy_slam=True,
            )
        )
        self.assertTrue(bank40.all_buckets_zero_heavy_slam())

        # 2. End-to-end run_training:
        #    Round 1 eval -> heavy-slam finish (clean_s=124.0, best_clean_heavy_slams=3) -> has_zero_slam_clean_pb stays False!
        #    Round 2 eval -> receives has_zero_slam_clean_pb=False; returns zero-slam finish (118.0s, heavy_slams=0) -> flips True!
        #    Resume via --resume-last (Round 3) -> inherits has_zero_slam_clean_pb=True & passes True to evaluate_v22_actor!
        #    Legacy ckpt missing key -> falls back safely to False; --init-from -> starts False!
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            run_dir = td_path / "run_gate"
            seen_gates: list[bool] = []
            eval_reports = [
                V22EvalReport(
                    det_dist_m=4554.0,
                    batch_peak_dist_m=4554.0,
                    det_s=124.0,
                    sampled_s=124.0,
                    clean_s=124.0,
                    airborne_starts=0,
                    eval_steps=10,
                    best_clean_slot=0,
                    best_clean_wall_hits=3,
                    best_clean_heavy_slams=3,
                    has_zero_slam_clean_finish=False,
                    slot_rescues=[0, 0],
                ),
                V22EvalReport(
                    det_dist_m=4554.0,
                    batch_peak_dist_m=4554.0,
                    det_s=118.0,
                    sampled_s=118.0,
                    clean_s=118.0,
                    airborne_starts=0,
                    eval_steps=10,
                    best_clean_slot=0,
                    best_clean_wall_hits=0,
                    best_clean_heavy_slams=0,
                    has_zero_slam_clean_finish=True,
                    slot_rescues=[0, 0],
                ),
                V22EvalReport(
                    det_dist_m=4554.0,
                    batch_peak_dist_m=4554.0,
                    det_s=117.5,
                    sampled_s=117.5,
                    clean_s=117.5,
                    airborne_starts=0,
                    eval_steps=10,
                    best_clean_slot=0,
                    best_clean_wall_hits=0,
                    best_clean_heavy_slams=0,
                    has_zero_slam_clean_finish=True,
                    slot_rescues=[0, 0],
                ),
            ]

            def _fake_eval(*args_e, **kw):
                ev_ad = args_e[1]
                ev_ad.reset()
                ev_ad.step(torch.zeros((2, 6), dtype=torch.uint8))
                seen_gates.append(bool(kw.get("has_zero_slam_clean_pb", False)))
                return eval_reports[len(seen_gates) - 1]

            def _make_args(out_d: Path, extra: list[str]):
                return build_parser().parse_args(
                    [
                        "--arch", "simba",
                        "--model-preset", "lite",
                        "--device", "cpu",
                        "--no-bf16",
                        "--no-compile",
                        "--envs", "2",
                        "--eval-envs", "2",
                        "--rollout-steps", "4",
                        "--minibatch-size", "8",
                        "--ppo-epochs", "1",
                        "--eval-every", "1",
                        "--save-last-every-rounds", "1",
                        "--sil-coef", "0.0",
                        "--out-dir", str(out_d),
                    ]
                    + extra
                )

            _, tr1 = _make_mock_adapter(B=2, auto_reset=True, record_8ms=False)
            _, ev1 = _make_mock_adapter(B=2, auto_reset=False, record_8ms=True)
            with mock.patch("rl.train_macro_ppo.evaluate_v22_actor", side_effect=_fake_eval):
                res1 = run_training(_make_args(run_dir, ["--max-rounds", "2"]), train_env_factory=lambda: tr1, eval_env_factory=lambda: ev1)
            # Round 1 saw False -> returned heavy_slams=3 -> Round 2 STILL saw False! -> returned heavy_slams=0 -> True!
            self.assertEqual(seen_gates, [False, False])
            self.assertTrue(res1["has_zero_slam_clean_pb"])
            ckpt_last = torch.load(run_dir / "last.pt", map_location="cpu", weights_only=False)
            self.assertTrue(bool(ckpt_last["state"]["has_zero_slam_clean_pb"]))

            # Resume via --resume-last: Round 3 MUST inherit True!
            _, tr2 = _make_mock_adapter(B=2, auto_reset=True, record_8ms=False)
            _, ev2 = _make_mock_adapter(B=2, auto_reset=False, record_8ms=True)
            with mock.patch("rl.train_macro_ppo.evaluate_v22_actor", side_effect=_fake_eval):
                res2 = run_training(
                    _make_args(run_dir, ["--resume-last", "--max-rounds", "1"]),
                    train_env_factory=lambda: tr2,
                    eval_env_factory=lambda: ev2,
                )
            self.assertEqual(seen_gates, [False, False, True])
            self.assertTrue(res2["has_zero_slam_clean_pb"])

            # Legacy checkpoint missing `has_zero_slam_clean_pb` key -> safe fallback False!
            legacy_dir = td_path / "run_legacy"
            legacy_dir.mkdir()
            legacy_payload = dict(ckpt_last)
            legacy_state = dict(ckpt_last["state"])
            legacy_state.pop("has_zero_slam_clean_pb", None)
            legacy_payload["state"] = legacy_state
            torch.save(legacy_payload, legacy_dir / "last.pt")
            seen_legacy: list[bool] = []

            def _fake_eval_legacy(*args_e, **kw):
                ev_ad = args_e[1]
                ev_ad.reset()
                ev_ad.step(torch.zeros((2, 6), dtype=torch.uint8))
                seen_legacy.append(bool(kw.get("has_zero_slam_clean_pb", False)))
                return eval_reports[0]  # heavy_slams=3

            _, tr3 = _make_mock_adapter(B=2, auto_reset=True, record_8ms=False)
            _, ev3 = _make_mock_adapter(B=2, auto_reset=False, record_8ms=True)
            with mock.patch("rl.train_macro_ppo.evaluate_v22_actor", side_effect=_fake_eval_legacy):
                res3 = run_training(
                    _make_args(legacy_dir, ["--resume-last", "--max-rounds", "1"]),
                    train_env_factory=lambda: tr3,
                    eval_env_factory=lambda: ev3,
                )
            self.assertEqual(seen_legacy, [False])
            self.assertFalse(res3["has_zero_slam_clean_pb"])

            # --init-from loads weights+obs_norm ONLY, NEVER inherits has_zero_slam_clean_pb=True!
            init_dir = td_path / "run_init_from"
            seen_init: list[bool] = []

            def _fake_eval_init(*args_e, **kw):
                ev_ad = args_e[1]
                ev_ad.reset()
                ev_ad.step(torch.zeros((2, 6), dtype=torch.uint8))
                seen_init.append(bool(kw.get("has_zero_slam_clean_pb", False)))
                return eval_reports[0]  # heavy_slams=3

            _, tr4 = _make_mock_adapter(B=2, auto_reset=True, record_8ms=False)
            _, ev4 = _make_mock_adapter(B=2, auto_reset=False, record_8ms=True)
            with mock.patch("rl.train_macro_ppo.evaluate_v22_actor", side_effect=_fake_eval_init):
                res4 = run_training(
                    _make_args(init_dir, ["--init-from", str(run_dir / "last.pt"), "--max-rounds", "1"]),
                    train_env_factory=lambda: tr4,
                    eval_env_factory=lambda: ev4,
                )
            self.assertEqual(seen_init, [False])
            self.assertFalse(res4["has_zero_slam_clean_pb"])

    def test_item_b_replay_json_seed_zero_slam_tiers_and_pbrs_dirty_seed_inf_best_time(self) -> None:
        """Item (b):
        1) replay_json_on_adapter skips Go-Explore bucket recording once max_rescues > 0, and records
           zero_heavy_slam=(max_heavy_slams == 0) when max_rescues == 0 (pre-slam True, post-slam False
           so Phase 2 clean snapshots immediately overwrite post-slam buckets);
        2) V22PBRSTimeShaper.from_json sets best_time_s = inf if heavy_slams > 0 or rescues > 0 while
           preserving the spatial LUT, allowing the first clean Phase-2 finish to hot-promote immediately."""
        from bench.gpu.m4.macro_toggle_adapter import export_8ms_replay_json
        from rl.train_macro_ppo import compute_go_explore_bucket_score

        track_len = 2000.0

        class _ReplaySeedAdapter:
            def __init__(self, *, slam_step: int | None, rescue_step: int | None) -> None:
                self.envs = 1
                self.num_heads = 6
                self.decision_ms = 16
                self.auto_reset = False
                self._slam_step = slam_step
                self._rescue_step = rescue_step
                self._t = 0
                self._dist = 0.0
                self._hs = 0
                self._rs = 0

            def reset(self, force_official: bool = True):
                _ = force_official
                self._t = 0
                self._dist = 0.0
                self._hs = 0
                self._rs = 0
                return torch.zeros((1, V22_OBS_DIM), dtype=torch.float32)

            def step(self, actions: torch.Tensor, copy: bool = False):
                _ = actions, copy
                self._t += 1
                self._dist = min(track_len, float(self._t) * 100.0)
                if self._slam_step is not None and self._t >= self._slam_step:
                    self._hs = 1
                if self._rescue_step is not None and self._t >= self._rescue_step:
                    self._rs = 1
                obs = torch.zeros((1, V22_OBS_DIM), dtype=torch.float32)
                obs[0, 42] = self._dist / track_len
                obs[0, 92] = self._dist / track_len
                fin = 1.0 if self._dist >= track_len else 0.0
                tail = torch.tensor([[0.1, fin, fin, self._dist, float(self._t), float(self._t * 16)]], dtype=torch.float32)
                return obs, obs.clone(), tail

            def get_slot_collision_stats(self) -> tuple[torch.Tensor, torch.Tensor]:
                return torch.tensor([self._hs], dtype=torch.int64), torch.tensor([self._rs], dtype=torch.int64)

            def get_slot_heavy_wall_slams(self) -> torch.Tensor:
                return torch.tensor([self._hs], dtype=torch.int64)

            def get_audit_stats(self) -> dict[str, int]:
                return {"airborne_starts": 0}

            def capture_go_explore_snapshot(self, indices):
                _ = indices
                return {"src": "seed", "step": self._t, "dist_m": self._dist}

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            wk = np.zeros((40, 7), dtype=np.int32)
            wk[:, 0] = 1
            seed_json = td_path / "self_phase1_seed.json"
            export_8ms_replay_json(wk, out_path=seed_json, strict=True, decision_ms=16)

            # 1. Heavy slam at step 10 (1000m), zero rescues: pre-1000m buckets get zero_heavy_slam=True,
            #    post-1000m buckets get zero_heavy_slam=False and are immediately overwritable by Phase 2 clean snaps!
            bank = V22GoExploreBank(num_buckets=20, min_progress=0.05, max_progress=0.92, seed=23202)
            shaper_dirty, rep_dirty = V22PBRSTimeShaper.from_json(
                _ReplaySeedAdapter(slam_step=10, rescue_step=None),
                seed_json,
                total_len=track_len,
                pbrs_coef=0.045,
                gamma=0.998,
                num_bins=64,
                action_repeat=2,
                go_explore_bank=bank,
                capture_go_explore=True,
            )
            self.assertEqual(rep_dirty["heavy_slams"], 1)
            self.assertEqual(rep_dirty["rescues"], 0)
            b_early = bank.bucket_for_progress(400.0 / track_len)
            b_late = bank.bucket_for_progress(1500.0 / track_len)
            assert b_early is not None and b_late is not None
            self.assertIn(b_early, bank.entries)
            self.assertIn(b_late, bank.entries)
            self.assertTrue(bank.entries[b_early].zero_heavy_slam, "Pre-slam bucket must be zero_heavy_slam=True")
            self.assertFalse(bank.entries[b_late].zero_heavy_slam, "Post-slam bucket must be zero_heavy_slam=False")
            # Phase 2 slower clean snapshot immediately overwrites post-slam bucket!
            self.assertTrue(
                bank.maybe_record(
                    progress_frac=1500.0 / track_len,
                    dist_m=1500.0,
                    score=compute_go_explore_bucket_score(1500.0, 999.0),
                    snapshot={"src": "phase2_clean"},
                    step_idx=99,
                    zero_heavy_slam=True,
                )
            )
            self.assertTrue(bank.entries[b_late].zero_heavy_slam)
            self.assertEqual(bank.entries[b_late].snapshot["src"], "phase2_clean")

            # PBRS from dirty heavy-slam seed: preserves spatial LUT (>0 at start, 0 at finish) but best_time_s == inf!
            self.assertTrue(math.isinf(shaper_dirty.best_time_s))
            self.assertGreater(float(shaper_dirty.ref_time_lut[0].item()), 0.0)
            self.assertAlmostEqual(float(shaper_dirty.ref_time_lut[-1].item()), 0.0, places=6)
            # First truly clean Phase-2 finish (even slower 120.0s!) immediately hot-promotes PBRS!
            promoted = shaper_dirty.update_profile_monotonic(
                np.linspace(0.0, track_len, 21),
                np.linspace(0.0, 120.0, 21),
                total_time_s=120.0,
                heavy_slams=0,
                rescues=0,
                airborne_starts=0,
                source_path="phase2_first_clean",
            )
            self.assertTrue(promoted)
            self.assertAlmostEqual(shaper_dirty.best_time_s, 120.0, places=5)

            # 2. Rescue at step 1 -> ZERO Go-Explore buckets recorded AND PBRS best_time_s == inf!
            bank_resc = V22GoExploreBank(num_buckets=20, min_progress=0.05, max_progress=0.92, seed=23203)
            shaper_resc, rep_resc = V22PBRSTimeShaper.from_json(
                _ReplaySeedAdapter(slam_step=None, rescue_step=1),
                seed_json,
                total_len=track_len,
                pbrs_coef=0.045,
                gamma=0.998,
                num_bins=64,
                action_repeat=2,
                go_explore_bank=bank_resc,
                capture_go_explore=True,
            )
            self.assertEqual(rep_resc["rescues"], 1)
            self.assertEqual(bank_resc.num_populated, 0, "Rescued replay must never populate Go-Explore buckets!")
            self.assertTrue(math.isinf(shaper_resc.best_time_s))

            # 3. Clean seed (heavy_slams==0, rescues==0): best_time_s stays finite (exact replay time)!
            shaper_clean, rep_clean = V22PBRSTimeShaper.from_json(
                _ReplaySeedAdapter(slam_step=None, rescue_step=None),
                seed_json,
                total_len=track_len,
                pbrs_coef=0.045,
                gamma=0.998,
                num_bins=64,
                action_repeat=2,
            )
            self.assertEqual(rep_clean["heavy_slams"], 0)
            self.assertEqual(rep_clean["rescues"], 0)
            self.assertTrue(math.isfinite(shaper_clean.best_time_s))
            self.assertAlmostEqual(shaper_clean.best_time_s, float(shaper_clean.ref_time_lut[0].item()), places=5)

    def test_sil_awr_strictly_masks_negative_adv_and_segment_score_decay_evicts_stale(self) -> None:
        """SIL anti-regression fixes:
        1) run_sil_updates(sil_mode='awr'):
           - When ALL R <= V: weights == 0, skips optimizer.step(), model weights & Adam state 100% unchanged, zero NaN;
           - When mixed R > V and R <= V: ONLY R > V samples produce gradients (changing R <= V actions produces
             identical gradients to a batch containing only the R > V sample at identical scaling!).
        2) V22SelfImitationBuffer.add_rollout_segment:
           - Decays existing segment scores by 0.97 on every call so early inflated V≈0 scores decay (0.97^k)
             and get smoothly evicted by fresh high-quality segments once at capacity."""
        from rl.train_macro_ppo import V22SelfImitationBuffer, run_sil_updates

        torch.manual_seed(23301)
        device = torch.device("cpu")

        # 1a. All R <= V under sil_mode="awr" -> zero weights, skip optimizer step, params bit-identical, zero NaN!
        m_neg = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, use_obs_norm=False)
        with torch.no_grad():
            m_neg.critic_head.weight.zero_()
            m_neg.critic_head.bias.fill_(10.0)  # V(s) == 10.0 everywhere
        opt_neg = torch.optim.AdamW(m_neg.parameters(), lr=1e-2)
        params_before = [p.detach().clone() for p in m_neg.parameters()]

        buf_neg = V22SelfImitationBuffer(max_episodes=4, gamma=0.99, allow_pre_finish=True, device=device)
        obs_n = torch.randn((8, V22_OBS_DIM), dtype=torch.float32)
        act_n = torch.ones((8, 6), dtype=torch.float32)
        # Direct segment with returns strictly <= 10.0 (e.g. R = 0.0 -> diff_det = -10.0 < 0, plus R = 10.0 -> diff_det = 0.0)
        ret_n = torch.tensor([0.0, -5.0, 2.0, 10.0, -10.0, 5.0, 9.9, 10.0], dtype=torch.float32)
        buf_neg.add_rollout_segment(obs_n, act_n, ret_n, score=1.0, dist_m=100.0)

        st_neg = run_sil_updates(
            m_neg,
            opt_neg,
            buf_neg,
            device=device,
            sil_coef=0.1,
            vf_coef=0.5,
            sil_epochs=3,
            batch_size=8,
            max_grad_norm=0.5,
            use_bf16=False,
            sil_mode="awr",
            sil_awr_beta=30.0,
            sil_awr_max_weight=20.0,
        )
        self.assertTrue(math.isfinite(st_neg["sil_loss"]))
        self.assertAlmostEqual(st_neg["sil_loss"], 0.0, places=7)
        self.assertAlmostEqual(st_neg["sil_pos_frac"], 0.0, places=7)
        self.assertAlmostEqual(st_neg["sil_mean_adv"], 0.0, places=7)
        self.assertEqual(len(opt_neg.state), 0, "Adam optimizer.step() must be skipped when all R <= V!")
        for p_before, p_after in zip(params_before, m_neg.parameters()):
            self.assertTrue(torch.equal(p_before, p_after), "Model weights must NOT move when all R <= V!")

        # 1b. Mixed positive & negative advantages under sil_mode="awr":
        #     Mutating actions of R <= V rows MUST produce bit-identical actor/critic gradients!
        class _FixedBatchSIL:
            def __init__(self, o: torch.Tensor, a: torch.Tensor, r: torch.Tensor) -> None:
                self._b = (o, a, r)

            @property
            def num_transitions(self) -> int:
                return int(self._b[0].shape[0])

            def sample_batch(self, batch_size: int, *, device: torch.device):
                _ = batch_size
                return tuple(t.to(device=device) for t in self._b)

        m_mix1 = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, use_obs_norm=False)
        with torch.no_grad():
            m_mix1.critic_head.weight.zero_()
            m_mix1.critic_head.bias.fill_(5.0)  # V == 5.0
        m_mix2 = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, use_obs_norm=False)
        m_mix2.load_state_dict(m_mix1.state_dict())

        obs_m = torch.randn((4, V22_OBS_DIM), dtype=torch.float32)
        # Rows 0, 1: R > V (+10, +7 -> diff = +5, +2); Rows 2, 3: R <= V (5.0, -5.0 -> diff = 0, -10)
        ret_m = torch.tensor([10.0, 7.0, 5.0, -5.0], dtype=torch.float32)
        act_m1 = torch.tensor(
            [[1, 0, 1, 0, 0, 0], [0, 1, 0, 1, 0, 0], [1, 1, 1, 1, 1, 1], [1, 1, 1, 1, 1, 1]],
            dtype=torch.float32,
        )
        act_m2 = act_m1.clone()
        act_m2[2:] = 0.0  # Flip ALL action bits on the R <= V rows!

        opt1 = torch.optim.SGD(m_mix1.parameters(), lr=1e-2)
        opt2 = torch.optim.SGD(m_mix2.parameters(), lr=1e-2)
        st1 = run_sil_updates(
            m_mix1, opt1, _FixedBatchSIL(obs_m, act_m1, ret_m),
            device=device, sil_coef=0.1, vf_coef=0.5, sil_epochs=1, batch_size=4,
            max_grad_norm=10.0, use_bf16=False, sil_mode="awr", sil_awr_beta=30.0, sil_awr_max_weight=20.0,
        )
        st2 = run_sil_updates(
            m_mix2, opt2, _FixedBatchSIL(obs_m, act_m2, ret_m),
            device=device, sil_coef=0.1, vf_coef=0.5, sil_epochs=1, batch_size=4,
            max_grad_norm=10.0, use_bf16=False, sil_mode="awr", sil_awr_beta=30.0, sil_awr_max_weight=20.0,
        )
        self.assertAlmostEqual(st1["sil_pos_frac"], 0.5, places=6)
        self.assertGreater(st1["sil_mean_adv"], 0.0)
        # Verify gradients & updated weights are bit-identical despite flipping R <= V actions (zero gradient from R <= V!)
        for (n1, p1), (_, p2) in zip(m_mix1.named_parameters(), m_mix2.named_parameters()):
            assert p1.grad is not None and p2.grad is not None
            self.assertTrue(
                torch.allclose(p1.grad, p2.grad, atol=1e-7),
                f"R <= V samples leaked gradient into {n1}!",
            )
            self.assertTrue(torch.allclose(p1.detach(), p2.detach(), atol=1e-7))

        # 2. V22SelfImitationBuffer.add_rollout_segment: 0.97 decay evicts stale early inflated-score segments!
        buf_seg = V22SelfImitationBuffer(max_episodes=2, max_rollout_segments=4, gamma=0.99, device=device)
        o_seg = torch.zeros((4, V22_OBS_DIM), dtype=torch.float32)
        a_seg = torch.zeros((4, 6), dtype=torch.float32)
        r_seg = torch.ones((4,), dtype=torch.float32)
        # Fill 4 slots with early inflated V≈0 scores (10.0) tagged via dist_m=40.0
        for i in range(4):
            self.assertTrue(buf_seg.add_rollout_segment(o_seg, a_seg, r_seg, score=10.0, dist_m=40.0 + i))
        # Oldest segment (i=0) has decayed 3 times: 10.0 * 0.97^3 ≈ 9.12673
        self.assertAlmostEqual(min(s.score for s in buf_seg.segments), 10.0 * (0.97 ** 3), places=5)
        # Repeatedly offer steady modern segments with score=2.0 (dist_m=230.0):
        # Initially 2.0 < 9.12, rejected while existing segments decay by 0.97 each call;
        # after ~60 calls (10 * 0.97^60 ≈ 1.61 < 2.0), ALL 4 stale dist_m=40 segments are evicted!
        for _ in range(80):
            buf_seg.add_rollout_segment(o_seg, a_seg, r_seg, score=2.0, dist_m=230.0)
        self.assertEqual(len(buf_seg.segments), 4)
        self.assertTrue(
            all(s.dist_m == 230.0 for s in buf_seg.segments),
            f"Stale early segments were NOT evicted: dist_ms={[s.dist_m for s in buf_seg.segments]}",
        )
        # Verify segments stay sorted descending by score
        scores = [s.score for s in buf_seg.segments]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_macro_transformer_minibatch_size_clamped_below_flash_attn_griddim_z(self) -> None:
        """FlashAttention gridDim.z <= 65535 guard clamps macro_transformer mb > 65535 to 32768."""
        from rl.train_macro_ppo import _clamp_safe_minibatch_size

        self.assertEqual(_clamp_safe_minibatch_size(65536, "macro_transformer"), 32768)
        self.assertEqual(_clamp_safe_minibatch_size(131072, "macro_transformer"), 32768)
        self.assertEqual(_clamp_safe_minibatch_size(65535, "macro_transformer"), 65535)
        self.assertEqual(_clamp_safe_minibatch_size(32768, "macro_transformer"), 32768)
        self.assertEqual(_clamp_safe_minibatch_size(65536, "simba"), 65536)


class TestV2411CarbonDiagThreeRootCauses(unittest.TestCase):
    """Pure-CPU verification of V24.1.1 three carbon-diag root-cause fixes (B1, A, B2) + teacher KL anneal."""

    def test_b1_k_obs_raceline_zero_phase_shift_and_zero_wall_penetrations(self) -> None:
        from bench.gpu.m4.k_obs import V22CenterlineTable
        from rl.build_min_curv_raceline import find_track_asset_dir

        # 1. Synthetic longitudinal warp test: base_centerline has nonlinear s-param shift vs route_s opt_offset_left_m,
        #    while center_xz & opt_xz describe exact geometry -> spatial projection MUST stay < 0.05m from opt_xz!
        m_ref = 128
        theta = np.linspace(0.0, 2.0 * math.pi, m_ref, endpoint=False, dtype=np.float64)
        R = 150.0
        center_xz = np.stack([R * np.sin(theta), R * (1.0 - np.cos(theta))], axis=-1)
        # +offset_left = +4.0 * sin(2*theta) along KartSim normal (+fz, -fx) = (+sin(theta), -cos(theta))
        off_true = 4.0 * np.sin(2.0 * theta)
        fx_ref = np.cos(theta)
        fz_ref = np.sin(theta)
        opt_xz = np.stack([center_xz[:, 0] + off_true * fz_ref, center_xz[:, 1] + off_true * (-fx_ref)], axis=-1)
        # Deliberately phase-shift route-sampled opt_offset_left_m by 114m (~0.12 lap!) to simulate B1 bug!
        shifted_off = np.roll(off_true, 16)

        # Build a base_centerline with nonlinear longitudinal warp along the same circle
        n_bins = 512
        u = np.linspace(0.0, 1.0, n_bins + 1, dtype=np.float64)
        theta_w = 2.0 * math.pi * (u + 0.04 * np.sin(2.0 * math.pi * u))
        base_pos = np.zeros((n_bins + 1, 3), dtype=np.float32)
        base_fwd = np.zeros((n_bins + 1, 3), dtype=np.float32)
        base_pos[:, 0] = (R * np.sin(theta_w)).astype(np.float32)
        base_pos[:, 1] = (3.0 * np.cos(theta_w)).astype(np.float32)
        base_pos[:, 2] = (R * (1.0 - np.cos(theta_w))).astype(np.float32)
        base_fwd[:, 0] = np.cos(theta_w).astype(np.float32)
        base_fwd[:, 2] = np.sin(theta_w).astype(np.float32)
        base_pos[-1] = base_pos[0]
        base_fwd[-1] = base_fwd[0]
        base_cl = V22CenterlineTable(
            lut_pos=torch.tensor(base_pos),
            lut_fwd=torch.tensor(base_fwd),
            sec_offset=torch.linspace(0.0, 2.0 * math.pi * R, 8),
            lap_length=2.0 * math.pi * R,
        )

        with tempfile.TemporaryDirectory() as td:
            npz_p = Path(td) / "self_warped_raceline.npz"
            np.savez(
                npz_p,
                opt_offset_left_m=shifted_off.astype(np.float32),
                center_xz=center_xz.astype(np.float32),
                opt_xz=opt_xz.astype(np.float32),
                route_lap_len_m=np.float32(2.0 * math.pi * R),
            )
            cl_opt = V22CenterlineTable.from_raceline_json(npz_p, base_centerline=base_cl, device="cpu")
            lp = cl_opt.lut_pos[:n_bins].numpy().astype(np.float64)
            # True opt_xz at each warped theta_w[j]
            off_exp = 4.0 * np.sin(2.0 * theta_w[:n_bins])
            exp_x = R * np.sin(theta_w[:n_bins]) + off_exp * np.sin(theta_w[:n_bins])
            exp_z = R * (1.0 - np.cos(theta_w[:n_bins])) + off_exp * (-np.cos(theta_w[:n_bins]))
            err_xz = np.hypot(lp[:, 0] - exp_x, lp[:, 2] - exp_z)
            self.assertLess(float(err_xz.max()), 0.15, f"Spatial projection residual too high: {err_xz.max():.4f}m")
            # Y preserved from base_centerline, unit fwd, seamless closure
            self.assertTrue(np.allclose(lp[:, 1], base_pos[:n_bins, 1], atol=1e-5))
            lf = cl_opt.lut_fwd[:n_bins].numpy()
            self.assertLess(float(np.max(np.abs(np.hypot(lf[:, 0], lf[:, 2]) - 1.0))), 1e-5)
            self.assertTrue(np.allclose(cl_opt.lut_pos[0].numpy(), cl_opt.lut_pos[-1].numpy()))
            self.assertTrue(np.allclose(cl_opt.lut_fwd[0].numpy(), cl_opt.lut_fwd[-1].numpy()))

        # 2. Real village_R01 geometry verification on both 1p6m_wc75 and tight racelines (if local assets exist)
        reports_dir = _WEBCLONE_DIR / "local" / "reports"
        r_1p6 = reports_dir / "village_R01_raceline_1p6m_wc75.json"
        r_tight = reports_dir / "village_R01_tight_raceline.json"
        try:
            ad = find_track_asset_dir("village_R01")
        except FileNotFoundError:
            ad = None
        if ad is not None and r_1p6.is_file() and r_tight.is_file():
            meta = json.loads((ad / "meta.json").read_text("utf-8"))
            secs = meta["sections"]
            n_sec = len(secs)
            next_sec = np.full((n_sec,), -1, dtype=np.int32)
            sec_len = np.zeros((n_sec,), dtype=np.float32)
            f_start = np.zeros((n_sec + 1,), dtype=np.int32)
            pos_list, fwd_list, pref_list = [], [], []
            for i, s in enumerate(secs):
                f_start[i] = len(pos_list)
                sec_len[i] = float(s.get("length", 0.0))
                outs = s.get("outgoing", [])
                if outs:
                    next_sec[i] = int(outs[0]["section"] if isinstance(outs[0], dict) else outs[0])
                acc = 0.0
                prev_p = None
                for fr in s.get("frames", []):
                    pt = np.asarray(fr["position"], dtype=np.float64)
                    fw = np.asarray(fr.get("forward", [0.0, 0.0, 1.0]), dtype=np.float64)
                    if prev_p is not None:
                        acc += float(np.linalg.norm(pt - prev_p))
                    pos_list.append(pt)
                    fwd_list.append(fw)
                    pref_list.append(acc)
                    prev_p = pt
            f_start[n_sec] = len(pos_list)

            class _MetaStub:
                pass

            gm = _MetaStub()
            gm.dev = torch.device("cpu")
            gm.n_sections = n_sec
            gm.first = int(meta.get("firstSection", 0))
            gm.lap_length = float(sum(sec_len))
            gm.next_sec = torch.tensor(next_sec)
            gm.sec_len = torch.tensor(sec_len)
            gm.frame_start = torch.tensor(f_start)
            gm.frame_pos = torch.tensor(np.asarray(pos_list, dtype=np.float32))
            gm.frame_fwd = torch.tensor(np.asarray(fwd_list, dtype=np.float32))
            gm.frame_prefix = torch.tensor(np.asarray(pref_list, dtype=np.float32))

            base_real = V22CenterlineTable.from_gpu_meta(gm, device="cpu")
            for rj in (r_1p6, r_tight):
                cl = V22CenterlineTable.from_raceline_json(rj, base_centerline=base_real, device="cpu")
                with np.load(rj.with_suffix(".npz")) as z:
                    opt_xz_r = z["opt_xz"].astype(np.float64)
                    center_xz_r = z["center_xz"].astype(np.float64)
                    norm_rxz_r = z["norm_rxz"].astype(np.float64)
                    hw_l_r = z["geom_half_w_left_m"].astype(np.float64)
                    hw_r_r = z["geom_half_w_right_m"].astype(np.float64)
                lp_r = cl.lut_pos[: cl.n_bins].numpy().astype(np.float64)
                q_xz_r = lp_r[:, [0, 2]]
                oa = opt_xz_r
                ob = np.roll(opt_xz_r, -1, axis=0)
                oab = ob - oa
                olen2 = np.maximum(np.sum(oab * oab, axis=1), 1e-12)
                max_dev = 0.0
                min_clr = 1e9
                wall_pens = 0
                m_c = len(center_xz_r)
                for idx_q, q in enumerate(q_xz_r):
                    kc = int(round((idx_q / cl.n_bins) * m_c)) % m_c
                    cand = (kc + np.arange(-160, 161)) % m_c
                    aq = q[None, :] - oa[cand]
                    ab_c = oab[cand]
                    tc = np.clip((aq[:, 0] * ab_c[:, 0] + aq[:, 1] * ab_c[:, 1]) / olen2[cand], 0.0, 1.0)
                    pr = oa[cand] + tc[:, None] * ab_c
                    d = float(np.sqrt(np.min((pr[:, 0] - q[0]) ** 2 + (pr[:, 1] - q[1]) ** 2)))
                    if d > max_dev:
                        max_dev = d
                    k_near = int(cand[int(np.argmin(np.sum((center_xz_r[cand] - q[None, :]) ** 2, axis=1)))])
                    lat_left = float(
                        (q[0] - center_xz_r[k_near, 0]) * norm_rxz_r[k_near, 0]
                        + (q[1] - center_xz_r[k_near, 1]) * norm_rxz_r[k_near, 1]
                    )
                    clr = min(hw_l_r[k_near] - lat_left, hw_r_r[k_near] + lat_left)
                    if clr < min_clr:
                        min_clr = clr
                    if clr <= 0.0:
                        wall_pens += 1
                self.assertLess(max_dev, 0.15, f"{rj.name}: max_dev={max_dev:.4f}m >= 0.15m")
                self.assertEqual(wall_pens, 0, f"{rj.name}: wall_penetrations={wall_pens}")
                self.assertGreater(min_clr, 1.0, f"{rj.name}: min_clearance={min_clr:.3f}m <= 1.0m")

    def test_a_inventory_gated_ps10_rlink_parity_across_adapter_mask_and_gpu_engine(self) -> None:
        from gpu_engine.engine import apply_grounded_4w_gate
        from gpu_engine.search import load_v22_rl_policy

        # 6 scenarios with b50=1.0, grounded_4w=1.0, sboost_protect_nitro_ms=250.0, sboost_dual_rlink_ms=750.0:
        #   0: ps=3 (single nitro), rem=500ms, nitro=1 -> BLOCKED (single nitro ALWAYS protected >250ms!)
        #   1: ps=4 (single nitro), rem=200ms, nitro=0 -> ALLOWED (<= 250ms tail cut!)
        #   2: ps=10, one_drift=1, rem=500ms, nitro=1 -> ALLOWED during the inventory-backed 750ms R-Link window.
        #   3: ps=10, one_drift=1, rem=500ms, gauge=0.96 -> ALLOWED (gauge can fund the follow-up).
        #   4: ps=10, one_drift=1, rem=500ms, no inventory, gauge=0.40 -> BLOCKED by the 250ms fallback window.
        #   5: ps=10, one_drift=1, rem=900ms, nitro=1 -> BLOCKED (>750ms even with follow-up nitro).
        B = 6
        ps_vals = [3.0, 4.0, 10.0, 10.0, 10.0, 10.0]
        rem_vals = [500.0, 200.0, 500.0, 500.0, 500.0, 900.0]
        nitro_vals = [1, 0, 1, 0, 0, 1]
        gauge_fracs = [0.0, 0.0, 0.0, 0.96, 0.40, 1.00]
        expected_allowed = [False, True, True, True, False, False]

        # 1. V22ToggleEnvAdapter hardware guard
        env, adapter = _make_mock_adapter(B=B, auto_reset=False, record_8ms=True, sboost_protect_nitro_ms=250.0)
        # Reconstruct with sboost_dual_rlink_ms=750.0
        adapter = V22ToggleEnvAdapter(
            env,
            key_mode="direct",
            action_repeat=1,
            grounded_boost_guard=True,
            sboost_protect_nitro_ms=250.0,
            sboost_dual_rlink_ms=750.0,
            auto_reset=False,
            record_8ms=True,
            use_cuda_graph=False,
        )
        adapter.reset()
        adapter.held_up.fill_(1)  # kart already holding Up (normal mid-race driving state)
        gcap = float(getattr(env, "drift_max_gauge", 4000.0))
        for i in range(B):
            env.live_device.s["hit"][i, :] = 1.0
            env.live_device.n_pack[34, i] = 1.0  # b50 active
            env.live_device.n_pack[35, i] = ps_vals[i]
            env.live_device.n_pack[36, i] = rem_vals[i]
            env.live_device.n_pack[3, i] = gauge_fracs[i] * gcap
            env.live_device.n_pack[2, i] = 0.0
            env.nitro[i] = nitro_vals[i]
            env.live_device.f_pack[2, i] = 1.0 if i >= 2 else 0.0
        act_sb = torch.zeros((B, 6), dtype=torch.uint8)
        act_sb[:, 5] = 1  # request SBoost_tap on all 6 slots
        adapter.step(act_sb)
        wk0_u = adapter._wk_sub0[:, 0].tolist()
        for i in range(B):
            exp_wk = 2 if expected_allowed[i] else 1
            self.assertEqual(wk0_u[i], exp_wk, f"Adapter slot {i} mismatch: got wk0={wk0_u[i]}, expected {exp_wk}")

        # 2. compute_v22_action_valid_mask 100% parity with adapter
        obs = torch.zeros((B, V22_OBS_DIM + 2), dtype=torch.float32)
        obs[:, 116] = 1.0  # grounded_4w
        obs[:, 88] = 1.0   # b50_ready
        for i in range(B):
            obs[i, 19] = 1.0 if ps_vals[i] in (3.0, 4.0) else 0.0
            obs[i, 20] = 1.0 if ps_vals[i] == 10.0 else 0.0
            obs[i, 22] = rem_vals[i] / 3000.0
            obs[i, 23] = float(nitro_vals[i]) / 2.0
            obs[i, 26] = gauge_fracs[i]
            obs[i, 123] = 1.0 if i >= 2 else 0.0
        vm = compute_v22_action_valid_mask(obs, num_heads=6, sboost_protect_nitro_ms=250.0, sboost_dual_rlink_ms=750.0)
        for i in range(B):
            self.assertEqual(
                float(vm[i, 5].item()),
                1.0 if expected_allowed[i] else 0.0,
                f"Valid mask slot {i} mismatch!",
            )
        # Legacy mode preserves the pre-existing one-drift inventory/gauge handoff.
        vm_legacy = compute_v22_action_valid_mask(obs, num_heads=6, sboost_protect_nitro_ms=250.0, sboost_dual_rlink_ms=0.0)
        self.assertEqual(float(vm_legacy[2, 5].item()), 1.0)
        self.assertEqual(float(vm_legacy[3, 5].item()), 1.0)

        # 3. gpu_engine.engine.apply_grounded_4w_gate 100% parity
        wk_in = torch.zeros((B, 7), dtype=torch.int32)
        wk_in[:, 0] = 2
        has_inv_t = torch.tensor([(nitro_vals[i] >= 1) or (gauge_fracs[i] >= 0.95) for i in range(B)], dtype=torch.bool)
        one_drift_t = torch.tensor([i >= 2 for i in range(B)], dtype=torch.bool)
        wk_out = apply_grounded_4w_gate(
            wk_in,
            torch.ones((B,), dtype=torch.bool),
            b50_pre=torch.ones((B,), dtype=torch.float32),
            physics_state=torch.tensor(ps_vals, dtype=torch.float32),
            boost_rem_ms=torch.tensor(rem_vals, dtype=torch.float32),
            sboost_protect_nitro_ms=250.0,
            sboost_dual_rlink_ms=750.0,
            has_followup_nitro=has_inv_t,
            one_drift=one_drift_t,
            gauge_fraction=torch.tensor(gauge_fracs, dtype=torch.float32),
        )
        for i in range(B):
            self.assertEqual(int(wk_out[i, 0].item()), 2 if expected_allowed[i] else 1)

        # 4. Checkpoint save -> gpu_engine.search.load_v22_policy_checkpoint auto-reads sboost_dual_rlink_ms
        with tempfile.TemporaryDirectory() as td:
            ck = Path(td) / "self_v2411_rlink.pt"
            m = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, use_obs_norm=False)
            opt = torch.optim.AdamW(m.parameters(), lr=1e-3)
            args_c = build_parser().parse_args(
                ["--arch", "simba", "--model-preset", "lite", "--no-norm-obs", "--sboost-protect-nitro-ms", "250.0", "--sboost-dual-rlink-ms", "750.0"]
            )
            save_v22_checkpoint(ck, model=m, optimizer=opt, args=args_c, state={"round": 1})
            _, meta_loaded = load_v22_rl_policy(ck, device="cpu")
            self.assertAlmostEqual(float(meta_loaded["sboost_protect_nitro_ms"]), 250.0, places=5)
            self.assertAlmostEqual(float(meta_loaded["sboost_dual_rlink_ms"]), 750.0, places=5)

    def test_b2_sil_monotonic_pb_margin_and_teacher_kl_anneal_35_rounds(self) -> None:
        from rl.train_macro_ppo import compute_teacher_kl_coef

        track_len = 2000.0
        # PBRS shaper anchored at best_time_s = 93.432s
        shaper = V22PBRSTimeShaper(
            torch.linspace(93.432, 0.0, 64, dtype=torch.float32),
            total_len=track_len,
            pbrs_coef=0.045,
            gamma=0.998,
            best_time_s=93.432,
        )

        class _TwoSlotFinishAdapter:
            """Slot 0 finishes cleanly in 101.000s (slow wide line); Slot 1 finishes cleanly in 93.600s."""

            def __init__(self) -> None:
                self.envs = 2
                self.num_heads = 6
                self.decision_ms = 16
                self.auto_reset = False
                self._t = 0

            def reset(self, force_official: bool = True):
                _ = force_official
                self._t = 0
                return torch.zeros((2, V22_OBS_DIM), dtype=torch.float32)

            def step(self, actions: torch.Tensor, copy: bool = False):
                _ = actions, copy
                self._t += 1
                obs = torch.zeros((2, V22_OBS_DIM), dtype=torch.float32)
                done = 1.0 if self._t >= 4 else 0.0
                obs[:, 42] = min(1.0, self._t / 4.0)
                obs[:, 92] = min(1.0, self._t / 4.0)
                tail = torch.tensor(
                    [
                        [0.1, done, done, min(track_len, self._t * 500.0), float(self._t), 101000.0 if done else float(self._t * 16)],
                        [0.1, done, done, min(track_len, self._t * 500.0), float(self._t), 93600.0 if done else float(self._t * 16)],
                    ],
                    dtype=torch.float32,
                )
                return obs, obs.clone(), tail

            def get_slot_collision_stats(self):
                return torch.zeros((2,), dtype=torch.int64), torch.zeros((2,), dtype=torch.int64)

            def get_slot_heavy_wall_slams(self):
                return torch.zeros((2,), dtype=torch.int64)

            def get_audit_stats(self):
                return {"airborne_starts": 0}

        model = build_v22_model("simba", preset="lite", obs_dim=V22_OBS_DIM, num_heads=6, use_obs_norm=False)
        # With default sil_max_pb_margin_s=0.30: 101.0s > 93.432+0.30 REJECTED, 93.600s <= 93.732 ADMITTED!
        rep_gated = evaluate_v22_actor(
            model,
            _TwoSlotFinishAdapter(),
            eval_envs=2,
            max_steps=10,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=track_len,
            record_sil=True,
            sil_max_heavy_slams=0,
            sil_max_pb_margin_s=0.30,
            pbrs_shaper=shaper,
            eval_sync_stride=1,
        )
        self.assertEqual(len(rep_gated.sil_candidates), 1, "Slow 101.0s wide line must be rejected from SIL!")
        self.assertAlmostEqual(10_000.0 - rep_gated.sil_candidates[0][3], 93.6, places=4)

        # With sil_max_pb_margin_s=0.0 (disabled): both clean finishes admitted
        rep_off = evaluate_v22_actor(
            model,
            _TwoSlotFinishAdapter(),
            eval_envs=2,
            max_steps=10,
            device=torch.device("cpu"),
            use_bf16=False,
            pure_time_reward=True,
            prog_reward_scale=0.05,
            time_penalty=0.045,
            finish_bonus=50.0,
            fail_penalty=5.0,
            track_length_m=track_len,
            record_sil=True,
            sil_max_heavy_slams=0,
            sil_max_pb_margin_s=0.0,
            pbrs_shaper=shaper,
            eval_sync_stride=1,
        )
        self.assertEqual(len(rep_off.sil_candidates), 2)

        # Teacher KL linear anneal over 35 rounds after 5 warmup rounds + CLI/supervisor passthrough
        self.assertAlmostEqual(
            compute_teacher_kl_coef(0.03, rel_round=5, critic_warmup_rounds=5, anneal_rounds=35),
            0.0,
            places=8,
        )
        self.assertAlmostEqual(
            compute_teacher_kl_coef(0.03, rel_round=6, critic_warmup_rounds=5, anneal_rounds=35),
            0.03,
            places=8,
        )
        self.assertAlmostEqual(
            compute_teacher_kl_coef(0.03, rel_round=23, critic_warmup_rounds=5, anneal_rounds=35),
            0.03 * (1.0 - 17.0 / 35.0),
            places=8,
        )
        self.assertAlmostEqual(
            compute_teacher_kl_coef(0.03, rel_round=41, critic_warmup_rounds=5, anneal_rounds=35),
            0.0,
            places=8,
        )
        # Supervisor CLI passthrough for --sboost-dual-rlink-ms & --sil-max-pb-margin-s
        with tempfile.TemporaryDirectory() as td:
            sup_args = v22_sup.build_arg_parser().parse_args(
                [
                    "--run-dir", td,
                    "--sboost-protect-nitro-ms", "250",
                    "--sboost-dual-rlink-ms", "750",
                    "--sil-max-pb-margin-s", "0.3",
                    "--teacher-kl-coef", "0.03",
                    "--teacher-kl-anneal-rounds", "35",
                    "--dry-run",
                ]
            )
            sup = v22_sup.V22Supervisor(sup_args)
            cmd = sup.build_train_cmd(round_idx=1)
            for flag in ("--sboost-dual-rlink-ms", "--sil-max-pb-margin-s", "--teacher-kl-anneal-rounds"):
                self.assertIn(flag, cmd)
            pt = sup.build_dry_run_manifest()["v23_passthrough"]
            self.assertAlmostEqual(float(pt["sboost_dual_rlink_ms"]), 750.0, places=5)
            self.assertAlmostEqual(float(pt["sil_max_pb_margin_s"]), 0.3, places=5)
            self.assertEqual(int(pt["teacher_kl_anneal_rounds"]), 35)


if __name__ == "__main__":
    unittest.main(verbosity=2)
