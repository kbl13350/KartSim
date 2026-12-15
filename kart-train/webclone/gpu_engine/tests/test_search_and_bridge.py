"""Focused pure-CPU checks for search evaluation helpers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch

WEBCLONE_DIR = Path(__file__).resolve().parents[2]
if str(WEBCLONE_DIR) not in sys.path:
    sys.path.insert(0, str(WEBCLONE_DIR))

from gpu_engine.search import _handoff_chunk_to_numpy  # noqa: E402
from gpu_engine.search import (
    _EngineClosedLoopAdapter,
    sample_v22_policy_actions_into,
    synthesize_corner_multistage_candidates,
    synthesize_kuaila_block_variants,
)


class TestHandoffChunkTransfer(unittest.TestCase):
    def test_chunk_transfer_matches_candidate_telemetry(self) -> None:
        telem = SimpleNamespace(
            finished=torch.tensor([True, False, True], dtype=torch.bool),
            rescues=torch.tensor([0, 1, 0], dtype=torch.int32),
            airborne_starts=torch.tensor([0, 0, 2], dtype=torch.int32),
            wall_ticks=torch.tensor([4, 8, 1], dtype=torch.int32),
            heavy_slams=torch.tensor([0, 1, 0], dtype=torch.int32),
            max_wall_drop_kmh=torch.tensor([0.9, 6.5, 0.0], dtype=torch.float32),
            effective_ms=torch.tensor([92344.25, 93000.5, 94000.0], dtype=torch.float32),
            race_ms=torch.tensor([92344, 93000, 94000], dtype=torch.int32),
        )
        packed = _handoff_chunk_to_numpy(telem, 2)
        expected = np.column_stack(
            (
                telem.finished[:2].numpy(),
                telem.rescues[:2].numpy(),
                telem.airborne_starts[:2].numpy(),
                telem.wall_ticks[:2].numpy(),
                telem.heavy_slams[:2].numpy(),
                telem.max_wall_drop_kmh[:2].numpy(),
                telem.effective_ms[:2].numpy(),
                telem.race_ms[:2].numpy(),
            )
        )
        self.assertEqual(packed.shape, (2, 8))
        np.testing.assert_allclose(packed, expected, rtol=0.0, atol=0.0)


class TestSearchMaskAlignment(unittest.TestCase):
    def test_direct_rdown_mask_unlocks_one_drift_and_keeps_slip_gate(self) -> None:
        class FixedPolicy:
            head_mode = "independent"

            def __call__(self, obs):
                logits = torch.full((obs.shape[0], 8), 8.0, dtype=torch.float32, device=obs.device)
                logits[:, 2] = -8.0
                return logits, None

        obs = torch.zeros((3, 124), dtype=torch.float32)
        obs[:, 116] = 1.0
        obs[:, 13] = 1.0
        obs[:, 11] = torch.tensor([0.90, 0.90, 0.99])
        obs[0, 123] = 1.0
        obs[2, 123] = 1.0
        out = torch.empty((3, 8), dtype=torch.uint8)
        sample_v22_policy_actions_into(
            FixedPolicy(), obs, torch.zeros((3, 1)), out,
            per_slot_det=True, mask_invalid_actions=True, key_mode="direct",
        )
        self.assertEqual(int(out[0, 2]), 0)
        self.assertEqual(int(out[0, 6]), 1, "one_drift supports #313 without Shift input")
        self.assertEqual(int(out[0, 7]), 0, "right repeat-down stays mutually exclusive")
        self.assertEqual(int(out[1, 6]), 0, "ordinary state still needs the Shift action")
        self.assertEqual(int(out[2, 6]), 0, "slip at or above the physical limit blocks #313")

    def test_burning_nitro_protection_does_not_depend_on_mini_boost_timer(self) -> None:
        adapter = _EngineClosedLoopAdapter.__new__(_EngineClosedLoopAdapter)
        adapter.envs = 2
        adapter.device = torch.device("cpu")
        adapter.obs_dim = 122
        adapter.key_mode = "direct"
        adapter.enable_rdown_action = False
        adapter.action_repeat = 1
        adapter.rdown_sustained_2x8ms = False
        adapter.sboost_protect_nitro_ms = 250.0
        adapter.sboost_dual_rlink_ms = 0.0
        adapter.grounded_boost_guard = True
        adapter.held_3 = torch.zeros((2, 3), dtype=torch.int32)
        adapter.held_up = torch.ones((2,), dtype=torch.int32)
        adapter.raw_steer_sign = torch.zeros((2,), dtype=torch.float32)
        adapter.prev_act_6 = torch.zeros((2, 6), dtype=torch.float32)
        adapter.airborne_ticks = torch.zeros((2,), dtype=torch.int32)
        adapter.prev_slip = torch.zeros((2,), dtype=torch.float32)
        adapter.decision_steps = torch.zeros((2,), dtype=torch.int32)
        adapter.prev_route_dist = torch.zeros((2,), dtype=torch.float32)
        adapter._wk_sub0 = torch.zeros((2, 7), dtype=torch.int32)
        adapter._wk_sub1 = torch.zeros((2, 7), dtype=torch.int32)
        adapter._sub1_active = torch.ones((2,), dtype=torch.int32)
        adapter._asm_obs_buf = torch.zeros((2, 122), dtype=torch.float32)
        adapter.obs_buf = torch.zeros((2, 122), dtype=torch.float32)
        adapter.assembler = SimpleNamespace(compute=lambda **_kwargs: None)
        adapter.rl_assembler = None
        adapter.engine = SimpleNamespace(read_grounded_4w=lambda: torch.ones((2,), dtype=torch.bool))
        n_pack = torch.zeros((37, 2), dtype=torch.float32)
        n_pack[35] = torch.tensor([3.0, 10.0])
        n_pack[36] = 1200.0
        n_pack[34] = 0.0
        adapter.vec_env = SimpleNamespace(live_device=SimpleNamespace(n_pack=n_pack))
        captured = []
        adapter._step_one_subtick = lambda wk, _mask: captured.append(wk.clone())

        actions = torch.zeros((2, 6), dtype=torch.uint8)
        actions[:, 5] = 1
        adapter.step_policy_actions(actions, active_mask=torch.ones((2,), dtype=torch.bool))

        self.assertEqual(captured[0][:, 0].tolist(), [1, 1])
        self.assertEqual(adapter.prev_act_6[:, 5].tolist(), [0.0, 0.0])

    def test_candidate_synthesizers_accept_evolving_seeds(self) -> None:
        base = np.zeros((96, 7), dtype=np.int32)
        base[:, 0] = 1
        base[18:72, 4] = 1
        base[18:72, 2] = 1
        kuaila_a = synthesize_kuaila_block_variants(
            base, 1, num_variants=24, prev_row=np.zeros(7, dtype=np.int32), seed=41,
        )
        kuaila_b = synthesize_kuaila_block_variants(
            base, 1, num_variants=24, prev_row=np.zeros(7, dtype=np.int32), seed=42,
        )
        corner_a = synthesize_corner_multistage_candidates(
            base, 1, num_variants=24, prev_row=np.zeros(7, dtype=np.int32), seed=41,
        )
        corner_b = synthesize_corner_multistage_candidates(
            base, 1, num_variants=24, prev_row=np.zeros(7, dtype=np.int32), seed=42,
        )
        self.assertFalse(np.array_equal(np.stack(kuaila_a), np.stack(kuaila_b)))
        self.assertFalse(np.array_equal(np.stack(corner_a), np.stack(corner_b)))


if __name__ == "__main__":
    unittest.main()
