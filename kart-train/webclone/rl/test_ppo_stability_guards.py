from __future__ import annotations
import os, sys, unittest
os.environ['CUDA_VISIBLE_DEVICES']=''
from pathlib import Path
import torch
import numpy as np
import argparse
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
M4_DIR = Path(__file__).resolve().parents[1] / "bench" / "gpu" / "m4"
sys.path.insert(0, str(M4_DIR))
import rl.train_macro_ppo as trainer
from rl.train_macro_ppo import (
    StageTimer, _ppo_loss_step, V22EvalReport, assert_rollout_policy_parity, compute_teacher_kl_coef,
    detect_rollout_distribution_drift, freeze_sparse_entropy_heads, harvest_rollout_sil_segments, V22GoExploreBank,
    V22SelfImitationBuffer, build_parser, compute_v22_action_valid_mask,
    _export_eval_actions_json, _export_eval_slot_json, _pb_wall_drop_eligible,
    _zero_wall_candidate,
    export_v22_8ms_fingering_json,
)
from rl.v22_macro_transformer import build_v22_model, load_v22_state_dict_compat
from macro_toggle_adapter import actions_to_want_keys_8ms
from macro_toggle_adapter import dual_nitro_sboost_protected
from gpu_engine.search import dual_nitro_sboost_protected as search_dual_nitro_sboost_protected
from gpu_vec_env import edges_to_want_keys, want_keys_to_edges

class TestPPOStabilityGuards(unittest.TestCase):
    def test_dual_nitro_mask_matches_adapter_and_search(self):
        obs = torch.zeros(8, 124)
        obs[:, 20] = 1.0
        obs[:, 116] = 1.0
        obs[:, 87] = 0.1
        obs[:, 22] = 0.0
        obs[:, 22] = torch.tensor([800, 1500, 650, 500, 500, 200, 300, 1500]) / 3000.0
        obs[:, 123] = torch.tensor([1, 1, 1, 1, 1, 1, 0, 0], dtype=torch.float32)
        obs[:, 23] = torch.tensor([1, 0, 1, 0, 0, 0, 0, 1], dtype=torch.float32)
        obs[:, 26] = torch.tensor([0, 0, 0, 0.96, 0, 0, 0, 0], dtype=torch.float32)
        valid = compute_v22_action_valid_mask(obs, sboost_protect_nitro_ms=250.0, sboost_dual_rlink_ms=700.0)
        policy_kwargs = {"sboost_protect_nitro_ms": 250.0, "sboost_dual_rlink_ms": 700.0}
        protected = dual_nitro_sboost_protected(
            torch.full((8,), 10.0), obs[:, 22] * 3000.0, obs[:, 123] > 0.5,
            (obs[:, 23] >= 0.49) | (obs[:, 26] >= 0.95), obs[:, 26],
            **policy_kwargs,
        )
        searched = search_dual_nitro_sboost_protected(
            torch.full((8,), 10.0), obs[:, 22] * 3000.0, obs[:, 123] > 0.5,
            (obs[:, 23] >= 0.49) | (obs[:, 26] >= 0.95), obs[:, 26],
            **policy_kwargs,
        )
        torch.testing.assert_close(protected, searched, rtol=0.0, atol=0.0)
        torch.testing.assert_close(valid[:, 5] > 0.5, ~protected, rtol=0.0, atol=0.0)
        torch.testing.assert_close(
            protected,
            torch.tensor([True, True, False, False, True, False, True, True]),
            rtol=0.0,
            atol=0.0,
        )

    def test_eval_report_accepts_complete_evaluation_return_contract(self):
        report = V22EvalReport(
            det_dist_m=0.0, batch_peak_dist_m=0.0, det_s=None, sampled_s=None,
            clean_s=None, airborne_starts=0, eval_steps=0,
            best_clean_slot=None, best_clean_actions=None, best_clean_race_ms=None,
            best_clean_wall_hits=None, best_clean_heavy_slams=None,
            best_clean_max_wall_drop_kmh=None, pb_max_wall_drop_kmh=5.0,
            has_zero_slam_clean_finish=False,
            best_clean_prog_m_seq=None, best_clean_elapsed_s_seq=None, pbrs_applied=False,
            slot_wall_hits=[], slot_heavy_wall_slams=[], slot_rescues=[], slot_finish_s=[],
            sil_candidates=[], eval_wall_kmh=0.0, eval_boost_pct=0.0,
            eval_any_boost_pct=0.0,
            eval_dual_pct=0.0, eval_mini_pct=0.0,
            eval_one_drift_mini_pct=0.0, eval_hi_spd_315_pct=0.0,
            eval_top_kmh=0.0, eval_avg_kmh=0.0, eval_path_ratio=0.0,
            best_zero_wall_slot=None, best_zero_wall_s=None,
            best_zero_wall_actions=None, best_zero_wall_race_ms=None,
            ps2_frac=0.0, one_drift_ps2_frac=0.0, hi_spd_315_frac=0.0,
        )
        self.assertIsNone(report.best_zero_wall_actions)

    def test_sboost_mask_allows_ps2_one_drift_and_nitro_handoff(self):
        obs = torch.zeros(3, 124)
        obs[:, 116] = 1.0
        obs[:, 20] = 0.0
        obs[:, 86] = torch.tensor([0.0, 0.0, 0.1])  # b44==0 handoff for first two rows
        obs[:, 87] = 0.1  # SBoost window ready
        obs[:, 13] = 1.0  # one_drift implies drifting; action mask must not gate on drift state
        obs[:, 123] = 1.0
        valid = compute_v22_action_valid_mask(
            obs, sboost_protect_nitro_ms=250.0, sboost_dual_rlink_ms=750.0,
        )
        self.assertTrue(bool((valid[:, 5] == 1).all()))

    def test_repeat_down_mask_and_autoregressive_logp_allow_one_drift(self):
        obs = torch.zeros(1, 124)
        obs[:, 13] = 1.0
        obs[:, 11] = 0.95
        obs[:, 123] = 1.0
        actions = torch.zeros(1, 8)
        mask = compute_v22_action_valid_mask(obs, num_heads=8, key_mode="direct", actions=actions)
        self.assertEqual(float(mask[0, 6]), 1.0)
        self.assertEqual(float(mask[0, 7]), 1.0)
        actions[0, 6] = 1.0
        exclusive = compute_v22_action_valid_mask(obs, num_heads=8, key_mode="direct", actions=actions)
        self.assertEqual(float(exclusive[0, 6]), 1.0)
        self.assertEqual(float(exclusive[0, 7]), 0.0)

        model = build_v22_model(num_heads=8, head_mode="ar6", obs_dim=124)
        ar_head = model.actor_ar_head
        with torch.no_grad():
            ar_head.base_head.weight.zero_()
            ar_head.base_head.bias.zero_()
            ar_head.base_head.bias[2] = -10.0  # Shift remains released.
            ar_head.base_head.bias[6] = 10.0
            ar_head.base_head.bias[7] = 10.0
            ar_head.ar_out.weight.zero_()
            ar_head.ar_out.bias.zero_()

        valid = compute_v22_action_valid_mask(obs, num_heads=8, key_mode="direct")
        sampled, old_logp, _, _ = model.sample_actions_and_logp(
            obs, deterministic=True, valid_mask=valid, causal_rdown_gate=True,
        )
        self.assertEqual(float(sampled[0, 2]), 0.0)
        self.assertEqual(float(sampled[0, 6]), 1.0)
        self.assertEqual(float(sampled[0, 7]), 0.0)
        new_logp = model.evaluate_actions(obs, sampled, valid_mask=valid)[0]
        torch.testing.assert_close(new_logp, old_logp, rtol=0.0, atol=1e-6)

        with torch.no_grad():
            ar_head.base_head.bias[6] = -10.0
            ar_head.base_head.bias[7] = 10.0
        sampled, old_logp, _, _ = model.sample_actions_and_logp(
            obs, deterministic=True, valid_mask=valid, causal_rdown_gate=True,
        )
        self.assertEqual(float(sampled[0, 2]), 0.0)
        self.assertEqual(float(sampled[0, 6]), 0.0)
        self.assertEqual(float(sampled[0, 7]), 1.0)
        new_logp = model.evaluate_actions(obs, sampled, valid_mask=valid)[0]
        torch.testing.assert_close(new_logp, old_logp, rtol=0.0, atol=1e-6)

    def test_sboost_mask_protects_nitro_without_b44_and_allows_drift_handoff(self):
        obs = torch.zeros(7, 124)
        obs[:, 116] = 1.0
        obs[:, 86] = 0.0  # b44_mini_active is off for nitro ps states.
        obs[:, 87] = 0.1  # b50 SBoost is ready on all rows.
        obs[0, 19] = 1.0  # ps==3 single Nitro, 2000ms remain.
        obs[1, 19] = 1.0  # ps==4 single Nitro, 2000ms remain.
        obs[0:2, 22] = 2000.0 / 3000.0
        obs[0:2, 19] = 1.0
        obs[2:7, 20] = 1.0  # ps==10 dual Nitro.
        obs[2:7, 22] = torch.tensor([500.0, 650.0, 800.0, 200.0, 1500.0]) / 3000.0
        obs[2, 23] = 1.0
        obs[2, 123] = 1.0  # Follow-up inventory supports one_drift handoff.
        obs[3, 23] = 1.0
        obs[3, 123] = 1.0  # Inventory supports handoff through the configured 700ms window.
        obs[4, 123] = 1.0
        obs[4, 26] = 0.55  # Intermediate gauge does not bypass the configured inventory window.
        obs[5, 123] = 1.0  # Unfunded handoff is allowed only in the final 250ms.
        # Row 6 is a straight-line dual Nitro and remains protected above 250ms.
        valid = compute_v22_action_valid_mask(
            obs, num_heads=8, sboost_protect_nitro_ms=250.0, sboost_dual_rlink_ms=700.0,
        )
        self.assertEqual(float(valid[0, 5]), 0.0)
        self.assertEqual(float(valid[1, 5]), 0.0)
        self.assertEqual(float(valid[2, 5]), 1.0)
        self.assertEqual(float(valid[3, 5]), 1.0)
        self.assertEqual(float(valid[4, 5]), 0.0)
        self.assertEqual(float(valid[5, 5]), 1.0)
        self.assertEqual(float(valid[6, 5]), 0.0)

    def test_tunable_wall_threshold_and_drag_bonus_cli(self):
        args = build_parser().parse_args(["--heavy-wall-slam-kmh", "25.0", "--pb-max-wall-drop-kmh", "5.0"])
        self.assertEqual(args.heavy_wall_slam_kmh, 25.0)
        self.assertEqual(args.pb_max_wall_drop_kmh, 5.0)
        self.assertTrue(_pb_wall_drop_eligible(3.2, args.pb_max_wall_drop_kmh))
        self.assertFalse(_pb_wall_drop_eligible(12.0, args.pb_max_wall_drop_kmh))
        # A 12 km/h rub remains below the independent training heavy-slam threshold.
        self.assertLessEqual(12.0, args.heavy_wall_slam_kmh)
        self.assertFalse(12.0 > args.heavy_wall_slam_kmh)
        self.assertEqual(args.drag_boost_bonus, 0.0)

    def test_recommended_8ms_profile_and_explicit_overrides(self):
        args = build_parser().parse_args(["--target-8ms-profile"])
        self.assertTrue(args.target_8ms_profile)
        self.assertEqual(args.action_repeat, 1)
        self.assertTrue(args.obs_include_one_drift)
        self.assertTrue(args.obs_include_raw_steer)
        self.assertTrue(args.enable_rdown_head)
        self.assertEqual(args.sboost_dual_rlink_ms, 700.0)
        self.assertTrue(args.mask_invalid_entropy)
        self.assertTrue(args.per_head_entropy)
        self.assertAlmostEqual(args.gamma, 0.9998)
        self.assertAlmostEqual(args.gae_lambda, 0.9945)
        self.assertEqual(args.drag_boost_bonus, 0.0)
        overridden = build_parser().parse_args([
            "--target-8ms-profile", "--action-repeat", "2", "--no-mask-invalid-entropy",
        ])
        self.assertEqual(overridden.action_repeat, 2)
        self.assertFalse(overridden.mask_invalid_entropy)

    def test_eight_head_action_sequences_roundtrip_and_export(self):
        rng = np.random.default_rng(84021)
        cases = []
        for bitset in range(16):
            seq = np.zeros((16, 8), dtype=np.uint8)
            seq[0] = np.asarray([(bitset >> j) & 1 for j in range(8)], dtype=np.uint8)
            cases.append(seq)
        tick_zero_sboost = np.zeros((8, 8), dtype=np.uint8)
        tick_zero_sboost[0, 5] = 1
        self.assertEqual(
            int(actions_to_want_keys_8ms(tick_zero_sboost, action_repeat=1, enable_rdown_action=True)[0, 0]),
            1,
        )
        cases.append(tick_zero_sboost)
        adversarial = np.zeros((16, 8), dtype=np.uint8)
        adversarial[0, [2, 6]] = 1  # tick-zero left repeat with shift
        adversarial[1, [2, 7]] = 1  # right repeat after a held-left frame
        adversarial[2, [2, 6, 7]] = 1  # mutual repeat request
        adversarial[3, [3, 5]] = 1  # nitro and SBoost pulse
        adversarial[4, [4, 7]] = 1  # exceed and right repeat
        adversarial[5, 2] = 1  # drift release between repeat requests
        adversarial[6, [2, 6]] = 1
        cases.append(adversarial)
        one_drift_sequence = np.zeros((5, 8), dtype=np.uint8)
        one_drift_sequence[0, 6] = 1  # Repeat-down while Shift is released.
        one_drift_sequence[1, 7] = 1
        one_drift_sequence[2, [5, 7]] = 1
        one_drift_case_index = len(cases)
        cases.append(one_drift_sequence)
        cases.extend(rng.integers(0, 2, size=(18, 8), dtype=np.uint8) for _ in range(64))

        with patch.object(Path, "mkdir"), patch.object(Path, "write_text", return_value=0), \
             patch("rl.train_macro_ppo.os.replace"):
            for action_repeat in (1, 2):
                for case_idx, actions in enumerate(cases):
                    one_drift_mask = np.ones((len(actions),), dtype=np.bool_) if case_idx == one_drift_case_index else None
                    wk = actions_to_want_keys_8ms(
                        actions, key_mode="direct", action_repeat=action_repeat,
                        enable_rdown_action=True, rdown_sustained_2x8ms=True,
                        one_drift_mask=one_drift_mask,
                    )
                    edges, keys, _ = want_keys_to_edges(wk)
                    ticks = [
                        {"tick": i, "timeMs": 8 * i, "edges": edges[i], "keys": keys[i]}
                        for i in range(len(edges))
                    ]
                    roundtrip = edges_to_want_keys(ticks, strict=True)
                    np.testing.assert_array_equal(roundtrip, wk)
                    meta = export_v22_8ms_fingering_json(
                        Path(f"virtual_exports/ar{action_repeat}_{case_idx}.json"),
                        actions_6head=actions,
                        track="synthetic_track",
                        kart=1,
                        key_mode="direct",
                        race_ms=1000,
                        finished=True,
                        action_repeat=action_repeat,
                        one_drift_mask=one_drift_mask,
                    )
                    self.assertEqual(meta["num_8ms_ticks"], len(wk))

    def test_recorded_zero_wall_export_is_preferred_with_action_fallback(self):
        class RecordedAdapter:
            def __init__(self):
                self.calls = []

            def export_strict_8ms_json(self, out_path, *, env_idx, max_decision_steps, metadata):
                self.calls.append((out_path, env_idx, max_decision_steps, metadata))

        adapter = RecordedAdapter()
        actions = np.zeros((4, 8), dtype=np.uint8)
        exported = []
        ok = _export_eval_slot_json(
            adapter, Path("recorded_zero_wall.json"), 2, actions, 4000, 4.0,
            "zero_wall", 0.0, 0, 0, 1, 100, argparse.Namespace(arch="simba"),
            Path("unused_skeletons"), exported, True, 1, True,
        )
        self.assertTrue(ok)
        self.assertEqual(len(adapter.calls), 1)
        self.assertEqual(adapter.calls[0][1:3], (2, 4))
        self.assertEqual(exported, ["recorded_zero_wall.json"])

        class BrokenRecordedAdapter:
            def export_strict_8ms_json(self, *args, **kwargs):
                raise ValueError("strict export unavailable")

        with patch.object(trainer, "_export_eval_actions_json") as fallback:
            fallback_exported = []
            self.assertTrue(_export_eval_slot_json(
                BrokenRecordedAdapter(), Path("fallback.json"), 0, actions, 4000, 4.0,
                "zero_wall", 0.0, 0, 0, 1, 100, argparse.Namespace(arch="simba"),
                Path("unused_skeletons"), fallback_exported, True, 1, True,
            ))
            fallback.assert_called_once()

    def test_light_rub_is_pb_eligible_and_zero_wall_export_is_independent(self):
        args = build_parser().parse_args([])
        self.assertTrue(_pb_wall_drop_eligible(3.2, args.pb_max_wall_drop_kmh))
        self.assertFalse(_pb_wall_drop_eligible(12.0, args.pb_max_wall_drop_kmh))
        self.assertTrue(_zero_wall_candidate(1000, True, 0, 0, 0))
        self.assertEqual(args.heavy_wall_slam_kmh, 25.0)
        self.assertLessEqual(12.0, args.heavy_wall_slam_kmh)
        self.assertEqual(args.drag_boost_bonus, 0.0)

    def test_sparse_entropy_bonus_compensation_and_empty_mask_are_finite(self):
        class TinyPolicy(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.logits = torch.nn.Parameter(torch.ones(6))

            def forward(self, obs):
                return self.logits.expand(obs.shape[0], -1), obs.new_zeros(obs.shape[0])

        batch = 100
        model = TinyPolicy()
        obs = torch.zeros(batch, 122)
        obs[:, 116] = 1.0
        obs[:2, 24] = 1.0  # Nitro is valid on 2/100 frames (2%, below the 5% floor).
        zeros = torch.zeros(batch)
        loss, *_ = _ppo_loss_step(
            model, obs, torch.zeros(batch, 6), zeros, zeros, zeros, zeros,
            autocast_type="cpu", use_bf16=False, clip_eps=0.2, clip_vloss=False,
            vf_coef=0.0, ent_coef=1.0, normalize_adv_in_mb=False,
            mask_invalid_entropy=True,
        )
        loss.backward()
        p = torch.sigmoid(torch.tensor(1.0))
        per_frame_grad = float((p * (1.0 - p) * torch.log((1.0 - p) / p)))
        expected = -per_frame_grad * (2.0 / batch) / 0.05
        self.assertAlmostEqual(float(model.logits.grad[3]), expected, places=6)
        self.assertTrue(torch.isfinite(loss))

        empty_model = TinyPolicy()
        empty_obs = obs.clone()
        empty_obs[:, 24] = 0.0
        empty_loss, *_ = _ppo_loss_step(
            empty_model, empty_obs, torch.zeros(batch, 6), zeros, zeros, zeros, zeros,
            autocast_type="cpu", use_bf16=False, clip_eps=0.2, clip_vloss=False,
            vf_coef=0.0, ent_coef=1.0, normalize_adv_in_mb=False,
            mask_invalid_entropy=True,
        )
        empty_loss.backward()
        self.assertTrue(torch.isfinite(empty_loss))
        self.assertTrue(torch.isfinite(empty_model.logits.grad).all())
        self.assertEqual(float(empty_model.logits.grad[3]), 0.0)

    def test_obs_parity_and_timer(self):
        x=torch.ones(4); assert_rollout_policy_parity(x,x,x,x)
        with self.assertRaises(AssertionError): assert_rollout_policy_parity(x,x+1e-3,x,x)
        t=StageTimer(torch.device('cpu')); t.start(); t.stop(); self.assertGreaterEqual(t.seconds(),0)

    def test_rdown_gate_without_mask(self):
        m=build_v22_model(num_heads=8, head_mode='ar6')
        obs=torch.randn(64,122); obs[:,13]=0
        a,*_=m.sample_actions_and_logp(obs, valid_mask=None)
        self.assertEqual(int(a[:,6:].sum()),0)
        obs[:,13]=1; a,*_=m.sample_actions_and_logp(obs, valid_mask=None)
        self.assertEqual(int(((a[:,6]>0.5)&(a[:,7]>0.5)).sum()),0)

    def test_entropy_sparse_and_teacher_smooth(self):
        # <0.2% frames stay frozen; >=0.2% sparse action heads (e.g. 2% SBoost/Exceed) adapt cleanly.
        self.assertEqual(freeze_sparse_entropy_heads([.1, .2], [.3, .4], [1, 1000], total_frames=1000), [.1, .4])
        self.assertEqual(freeze_sparse_entropy_heads([.1, .2], [.3, .4], [20, 1000], total_frames=1000), [.3, .4])
        vals=[compute_teacher_kl_coef(1,rel_round=i,anneal_rounds=4,smooth=True) for i in range(1,8)]
        self.assertGreater(vals[1],vals[0]); self.assertEqual(vals[-1],0.0)

    def test_rollout_distribution_drift_ignores_single_dim_shift_and_catches_bulk_shock(self):
        ref_mean = torch.zeros(124)
        ref_std = torch.ones(124)
        obs_single = torch.zeros(65, 124)
        obs_single[:, 0] = 3.0  # Single track-phase dim shift must not freeze Actor updates.
        vals_mild = torch.linspace(-1.0, 1.0, 65) + 0.4
        drift_single, obs_sig, val_sig = detect_rollout_distribution_drift(
            obs_single, vals_mild,
            reference_mean=ref_mean, reference_std=ref_std, reference_value_median=0.0, value_std=1.0,
        )
        self.assertFalse(drift_single)
        self.assertLess(obs_sig, 0.1)
        self.assertAlmostEqual(val_sig, 0.4, places=5)

        obs_shock = torch.full((64, 124), 2.0)  # Genuine bulk shift triggers protection.
        drift_bulk, obs_sig_b, _ = detect_rollout_distribution_drift(
            obs_shock, vals_mild,
            reference_mean=ref_mean, reference_std=ref_std, reference_value_median=0.0, value_std=1.0,
        )
        self.assertTrue(drift_bulk)
        self.assertGreater(obs_sig_b, 1.5)

    def test_sil_gate_age_and_go_explore_age(self):
        b=V22SelfImitationBuffer(device='cpu'); obs=torch.zeros(8,122); act=torch.zeros(8,6); ret=torch.ones(8)
        self.assertEqual(harvest_rollout_sil_segments(obs[:,None],act[:,None],ret[:,None],torch.ones(8,1),torch.zeros(8,1),torch.ones(8,1),b,strict_time_proof=True),0)
        g=V22GoExploreBank(num_buckets=1); g.maybe_record(progress_frac=.2,dist_m=1,score=1,snapshot={'x':1},step_idx=0,eval_round=0,ppo_round=0)
        self.assertEqual(g.expire(eval_round=6,ppo_round=0),1)

    def test_weak_spots_ignore_dirty_buckets_and_cap_clean_weight(self):
        bank = V22GoExploreBank(num_buckets=5)
        for bucket in range(5):
            bank.maybe_record(
                progress_frac=0.05 + (bucket + 0.2) * (0.87 / 5), dist_m=1, score=1,
                snapshot={"bucket": bucket}, step_idx=0, eval_round=0, ppo_round=0,
                zero_heavy_slam=(bucket != 4),
            )
        # Target bucket 1 has extreme loss, but bucket 4 is a dirty cold-start
        # snapshot. It has no eligible weak spot ahead and keeps only uniform share.
        bank.bucket_visits[:] = 0
        bank.bucket_visits[1:] = 1
        bank.bucket_loss[:] = [0, 1_000_000, 1_000_000, 1_000_000, 0]
        probs = bank.bucket_sampling_probs(weak_weighted=True)
        self.assertLess(probs[4], probs[1])
        self.assertLessEqual(float(probs.max()), 0.15 / 5 + 0.85 * (4 / 6) + 1e-9)
        # The dirty bucket still participates in the 15% uniform floor only.
        self.assertAlmostEqual(float(probs[4]), 0.15 / 5, places=9)

    def test_optional_heads_and_legacy_compat(self):
        old=build_v22_model(); new=build_v22_model(aux_phys_coef=1,kart_profile_cond=True)
        info=load_v22_state_dict_compat(new,old.state_dict(),strict=True)
        self.assertFalse(info['exact']); self.assertEqual(int(torch.count_nonzero(new.profile_cond_proj.weight)),0)
        self.assertEqual(tuple(new.aux_phys_predict(torch.zeros(2,122)).shape),(2,3))

    def test_parser_flags(self):
        a=build_parser().parse_args([])
        self.assertFalse(a.freeze_obs_norm); self.assertEqual(a.aux_phys_coef,0.0); self.assertFalse(a.kart_profile_cond)

if __name__=='__main__': unittest.main(verbosity=2)
