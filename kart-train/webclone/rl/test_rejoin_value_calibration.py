#!/usr/bin/env python3
"""CPU-only regression guards for rejoin and conservative-value calibration."""
from __future__ import annotations

import inspect
import os
import sys
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = ""
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import torch
from train_rejoin_policy import (
    V23RejoinActorCritic,
    compute_rejoin_potential_shaping,
)
from v23_conservative_value import (
    V23ConservativeValueEnsemble,
    V23ValueCalibrationStats,
    score_candidates_with_triple_gate,
)


class RejoinGuards(unittest.TestCase):
    def test_terminal_potential_is_zero_for_hit_and_failure_only(self) -> None:
        prev = torch.tensor([-2.0, -3.5, -1.25, -4.0])
        nxt = torch.tensor([-8.0, -9.0, -4.0, -2.0])
        hit = torch.tensor([True, False, False, False])
        fail = torch.tensor([False, True, False, False])
        shaping = compute_rejoin_potential_shaping(prev, nxt, gamma=0.97, hit_mask=hit, fail_mask=fail)
        done = hit | fail
        torch.testing.assert_close(shaping[done], -prev[done], rtol=0.0, atol=1e-7)
        self.assertAlmostEqual(float(shaping[2]), 0.97 * -4.0 - (-1.25), places=6)
        self.assertAlmostEqual(float(shaping[3]), 0.97 * -2.0 - (-4.0), places=6)

    def test_rollout_logp_and_value_stay_fixed_until_ppo_epochs_finish(self) -> None:
        torch.manual_seed(242)
        model = V23RejoinActorCritic(hidden=16, num_blocks=1, d_model=16, n_heads=4, tf_layers=1, strat_dim=8)
        model.eval()
        with torch.no_grad():
            model.actor_head.bias[2] = 12.0  # drift keeps both RDown heads in the same active support
            model.actor_head.bias[6] = -12.0
            model.actor_head.bias[7] = -12.0
        obs = torch.randn(3, 135)
        with torch.no_grad():
            actions, old_logp, _, _ = model.sample_actions_and_logp(obs, deterministic=True)
            old_value = model.forward_critic_only(obs)
            new_logp, _, new_value, _, _ = model.evaluate_actions(obs, actions.float())
        self.assertTrue(torch.all((new_logp - old_logp).abs() <= 1e-5))
        torch.testing.assert_close(new_value, old_value, rtol=0.0, atol=1e-5)

        source = inspect.getsource(sys.modules["train_rejoin_policy"])
        ppo_loop = source.index("for _ep in range(max(1, int(ppo_epochs)))")
        optimizer_step = source.index("optimizer.step()", ppo_loop)
        norm_update = source.index("raw_model.update_obs_norm(obs_flat[active_flat])")
        self.assertGreater(norm_update, optimizer_step)


class ValueCalibrationGuards(unittest.TestCase):
    def _score(self, stats: V23ValueCalibrationStats):
        return score_candidates_with_triple_gate(
            dt_kin_ms=torch.tensor([1.0, 3.0]),
            mu_j_cand_ms=torch.tensor([90.0, 91.0]),
            std_j_cand_ms=torch.tensor([1.0, 1.0]),
            mu_j_ref_ms=100.0,
            calibration_stats=stats,
        )

    def _calibrate(self, bias: float) -> V23ValueCalibrationStats:
        stats = V23ValueCalibrationStats(min_samples=20)
        n = 40
        stats.update(
            progress=torch.full((n,), 0.4),
            speed=torch.full((n,), 80.0),
            lateral_error=torch.zeros(n),
            predictions_ms=torch.full((n,), 100.0 + bias),
            targets_ms=torch.full((n,), 100.0),
            sigma_ms=torch.ones(n),
            head_predictions_ms=torch.full((n, 4), 100.0 + bias),
        )
        return stats

    def test_calibrated_ensemble_keeps_conservative_value_bonus(self) -> None:
        out = self._score(self._calibrate(0.0))
        self.assertFalse(bool(out["kinematic_fallback"].any()))
        self.assertTrue(bool((out["bonus_val_ms"] > 0).any()))
        self.assertGreaterEqual(out["calibration_diagnostics"]["global_coverage_95"], 0.90)

    def test_low_sigma_systematic_bias_trips_coverage_and_kinematic_fallback(self) -> None:
        stats = self._calibrate(15.0)
        out = self._score(stats)
        self.assertTrue(bool(out["kinematic_fallback"].all()))
        torch.testing.assert_close(out["total_score_ms"], torch.tensor([1.0, 3.0]))
        self.assertEqual(out["fallback_reasons"], ["global_coverage_below_threshold", "active_stratum_coverage_below_threshold", "four_head_same_direction_bias"])
        diag = out["calibration_diagnostics"]
        self.assertEqual(diag["samples"], 40)
        self.assertEqual(diag["global_coverage_95"], 0.0)
        self.assertGreater(diag["global_mae_ms"], 0.0)
        self.assertTrue(diag["same_direction_bias"])
        self.assertEqual(out["fallback_total_count"], 1)

    def test_ensemble_inference_carries_calibration_fallback_into_existing_gate(self) -> None:
        ensemble = V23ConservativeValueEnsemble(
            obs_dim=123, hidden_dim=8, num_layers=1, prior_hidden=32,
            calibration_min_samples=20, calibration_min_coverage=0.90,
        )
        stats = ensemble.calibration_stats
        n = 40
        stats.update(
            progress=torch.full((n,), 0.4), speed=torch.full((n,), 80.0), lateral_error=torch.zeros(n),
            predictions_ms=torch.full((n,), 115.0), targets_ms=torch.full((n,), 100.0), sigma_ms=torch.ones(n),
            head_predictions_ms=torch.full((n, 4), 115.0),
        )
        ensemble.eval()
        with torch.no_grad():
            mu, sigma, _ = ensemble(torch.zeros(2, 123), 100.0)
        self.assertTrue(bool(torch.isinf(sigma).all()))
        self.assertIn("four_head_same_direction_bias", ensemble.calibration_diagnostics["fallback_reasons"])
        gate = score_candidates_with_triple_gate(
            dt_kin_ms=torch.tensor([1.0, 2.0]), mu_j_cand_ms=mu, std_j_cand_ms=sigma, mu_j_ref_ms=100.0,
        )
        torch.testing.assert_close(gate["total_score_ms"], torch.tensor([1.0, 2.0]))
        self.assertTrue(bool(gate["sigma_tripped"].all()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
