"""Focused pure-CPU regression tests for HandoffCasher performance and gates."""

from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import torch

WEBCLONE_DIR = Path(__file__).resolve().parents[2]
if str(WEBCLONE_DIR) not in sys.path:
    sys.path.insert(0, str(WEBCLONE_DIR))

from gpu_engine.search import (  # noqa: E402
    HandoffCasher,
    HandoffItem,
    empty_handoff_channel_diagnostics,
)


class TestHandoffCasherPerformance(unittest.TestCase):
    def test_cached_policies_are_reused_across_runs(self):
        engine = SimpleNamespace(
            envs=4,
            device=torch.device("cpu"),
            webclone=WEBCLONE_DIR,
            resolved=object(),
        )
        profile = SimpleNamespace(
            wk=np.zeros((8, 7), dtype=np.uint8),
            ticks=8,
            race_ms=1000,
            effective_ms=1000.0,
            prog_m=np.zeros(8, dtype=np.float32),
            airborne_starts=0,
            wall_ticks=0,
            rescues=0,
            heavy_slams=0,
        )
        rl_runtime = object()
        rejoin_runtime = object()
        policy_loader = mock.Mock(side_effect=lambda path, *_args, **_kwargs: rl_runtime if Path(path).name == "rl_policy.pt" else rejoin_runtime)
        casher = HandoffCasher(
            engine,
            rl_ckpt=WEBCLONE_DIR / "rl_policy.pt",
            rejoin_ckpt=WEBCLONE_DIR / "rejoin_policy.pt",
        )

        with mock.patch("gpu_engine.search.assert_scheme_a_clean"), \
             mock.patch("gpu_engine.search.load_policy_runtime", policy_loader), \
             mock.patch("gpu_engine.search.export_8ms_fingering_json", side_effect=lambda path, *_a, **_k: path):
            for _ in range(2):
                casher.run(
                    WEBCLONE_DIR / "seed.json",
                    WEBCLONE_DIR,
                    out_json=WEBCLONE_DIR / "cashed.json",
                    handoff_items=[],
                    base_prof=profile,
                )

        self.assertEqual(policy_loader.call_count, 2)
        self.assertEqual(casher.skip_full_tail_ticks, 2400)
        self.assertEqual(
            casher._rl_policy_cache[0],
            (str((WEBCLONE_DIR / "rl_policy.pt").resolve()), "cpu"),
        )
        self.assertEqual(
            casher._rejoin_policy_cache[0],
            (str((WEBCLONE_DIR / "rejoin_policy.pt").resolve()), "cpu"),
        )
        self.assertIs(casher._rl_policy_cache[1], rl_runtime)
        self.assertIs(casher._rejoin_policy_cache[1], rejoin_runtime)

    def test_midlap_bridge_concentrates_slots_and_stops_early(self):
        batch = 4
        prefix_ticks = 400
        rl_model = object()
        rejoin_model = object()

        def run_rollout(best_ticks, end_after_first):
            vec_env = SimpleNamespace(
                ended=torch.zeros(batch, dtype=torch.int32),
                race_ms=torch.zeros(batch, dtype=torch.int32),
                steps=torch.zeros(batch, dtype=torch.int32),
                route_dist=torch.zeros(batch),
                live_device=SimpleNamespace(s={}),
            )
            engine = SimpleNamespace(
                envs=batch,
                device=torch.device("cpu"),
                webclone=WEBCLONE_DIR,
                vec_env=vec_env,
                tick_ms=8,
                orchestrator=None,
            )

            class Adapter:
                def __init__(self):
                    self.obs_buf = torch.zeros((batch, 123))
                    self.rl_obs_buf = torch.zeros((batch, 123))
                    self.last_speed_kmh = torch.zeros(batch)
                    self.last_wall_drop_kmh = torch.zeros(batch)
                    self.episode_rescues = torch.zeros(batch, dtype=torch.int32)
                    self.episode_wall_hits = torch.zeros(batch, dtype=torch.int32)
                    self.episode_heavy_wall_slams = torch.zeros(batch, dtype=torch.int32)
                    self.actions = []

                def refresh_secondary_rl_obs(self):
                    return None

                def step_policy_actions(self, actions, *, active_mask):
                    self.actions.append(actions.clone())
                    vec_env.steps += 1
                    if end_after_first and len(self.actions) == 1:
                        vec_env.ended.fill_(1)
                    return [torch.zeros((batch, 7), dtype=torch.int32)]

            adapter = Adapter()
            best_prof = SimpleNamespace(
                wk=np.zeros((best_ticks, 7), dtype=np.uint8),
                ticks=best_ticks,
                prog_m=np.arange(best_ticks, dtype=np.float32),
            )
            item = HandoffItem(
                path=WEBCLONE_DIR / "candidate.npz",
                source="test",
                w_start=0,
                w_end=prefix_ticks,
                stage1_gain_ms=30.0,
                seed_race_ms=1000,
                prefix_wk=np.zeros((prefix_ticks, 7), dtype=np.uint8),
                prefix_sha256="prefix",
            )
            casher = HandoffCasher.__new__(HandoffCasher)
            casher.engine = engine
            casher.skip_full_tail_ticks = 2400
            casher.max_wall_ticks = 24
            casher.max_wall_drop_kmh = 5.0
            casher.mask_invalid_actions = True
            casher.rl_sprint_temps = (0.15, 0.3)
            casher.enable_active_bridge = True
            casher.active_bridge_ticks = 32
            casher.bridge_pos_err_m = 0.45
            casher.bridge_yaw_err_deg = 2.5
            casher.bridge_speed_err_kmh = 8.0
            casher.channel_diagnostics = empty_handoff_channel_diagnostics()

            def fake_runtime(model, metadata, *, goal_fn=None):
                runtime = SimpleNamespace(model=model, metadata=metadata, compute_goal_fn=goal_fn)
                runtime.sample_actions_into = lambda _obs, _temps, out, **_kwargs: out.fill_(1 if model is rl_model else 2)
                return runtime

            rl_policy = fake_runtime(rl_model, {"obs_dim": 123, "num_heads": 8, "action_repeat": 1})
            rejoin_policy = fake_runtime(
                rejoin_model,
                {"num_heads": 8},
                goal_fn=lambda **_kwargs: torch.zeros((batch, 12)),
            )

            with mock.patch("gpu_engine.search._EngineClosedLoopAdapter", return_value=adapter), \
                 mock.patch("gpu_engine.search._build_handoff_state_dict", return_value={}), \
                 mock.patch("gpu_engine.search.sync_adapter_from_handoff_state"), \
                 mock.patch.object(casher, "_assemble_rejoin_obs_135", return_value=torch.zeros((batch, 135))), \
                 mock.patch.object(casher, "_evaluate_candidate_batch", return_value=None):
                casher._eval_closed_loop_3way_rollout(
                    item,
                    SimpleNamespace(),
                    object(),
                    best_prof,
                    1000,
                    1000.0,
                    {"q1_track": 1, "q2_relay": 2},
                    rl_policy=rl_policy,
                    rejoin_policy=rejoin_policy,
                )
            return casher, adapter

        midlap, midlap_adapter = run_rollout(prefix_ticks + 3000, False)
        self.assertEqual(len(midlap_adapter.actions), 220)
        self.assertEqual(midlap.channel_diagnostics["ACTIVE-TRACK"]["candidates"], 0)
        self.assertEqual(midlap.channel_diagnostics["ACTIVE-BRIDGE"]["candidates"], batch)
        self.assertEqual(midlap.channel_diagnostics["RL-SPRINT"]["candidates"], 0)
        self.assertTrue(torch.all(midlap_adapter.actions[0] == 2))

        final_lap, final_adapter = run_rollout(prefix_ticks + 2400, True)
        self.assertEqual(len(final_adapter.actions), 1)
        self.assertEqual(final_lap.channel_diagnostics["ACTIVE-TRACK"]["candidates"], 1)
        self.assertEqual(final_lap.channel_diagnostics["ACTIVE-BRIDGE"]["candidates"], 1)
        self.assertEqual(final_lap.channel_diagnostics["RL-SPRINT"]["candidates"], 2)


class TestHandoffWallDiagnostics(unittest.TestCase):
    def test_light_wall_grazes_do_not_count_as_wall_kills(self):
        walls = [5, 25, 0, 0, 0]
        drops = [1.0, 0.0, 5.1, 0.0, 0.0]
        slams = [0, 0, 0, 1, 0]
        rescues = [0, 0, 0, 0, 1]
        candidates = [
            (0.0, np.zeros((4, 7), dtype=np.uint8), "ACTIVE-BRIDGE", (index,))
            for index in range(len(walls))
        ]

        fallback_profiles = [
            SimpleNamespace(
                wall_ticks=walls[index],
                heavy_slams=slams[index],
                max_wall_drop=drops[index],
                rescues=rescues[index],
                airborne_starts=0,
                done="unfinished",
                race_ms=2000,
                effective_ms=2000.0,
            )
            for index in range(len(walls))
        ]
        fallback = HandoffCasher.__new__(HandoffCasher)
        fallback.engine = SimpleNamespace(profile_trajectory=mock.Mock(side_effect=fallback_profiles))
        fallback.max_wall_ticks = 24
        fallback.max_wall_drop_kmh = 5.0
        fallback.channel_diagnostics = empty_handoff_channel_diagnostics()
        fallback._evaluate_candidate_batch(candidates, best_race_ms=1000, best_eff_ms=1000.0)
        self.assertEqual(fallback.channel_diagnostics["ACTIVE-BRIDGE"]["wall_kill"], 4)

        vector = HandoffCasher.__new__(HandoffCasher)
        telemetry = SimpleNamespace(
            finished=torch.zeros(len(walls), dtype=torch.bool),
            race_ms=torch.full((len(walls),), 2000, dtype=torch.int32),
            effective_ms=torch.full((len(walls),), 2000.0),
            wall_ticks=torch.tensor(walls, dtype=torch.int32),
            heavy_slams=torch.tensor(slams, dtype=torch.int32),
            max_wall_drop_kmh=torch.tensor(drops, dtype=torch.float32),
            rescues=torch.tensor(rescues, dtype=torch.int32),
            airborne_starts=torch.zeros(len(walls), dtype=torch.int32),
        )
        vector.engine = SimpleNamespace(
            envs=len(walls),
            reset=mock.Mock(),
            rollout_batch_8ms=mock.Mock(return_value=telemetry),
        )
        vector.max_wall_ticks = 24
        vector.max_wall_drop_kmh = 5.0
        vector.channel_diagnostics = empty_handoff_channel_diagnostics()
        vector._evaluate_candidate_batch(candidates, best_race_ms=1000, best_eff_ms=1000.0)
        self.assertEqual(vector.channel_diagnostics["ACTIVE-BRIDGE"]["wall_kill"], 4)

    def test_soft_bridge_first_hit_does_not_block_later_better_matches(self):
        """Regression: 1 soft hit expands 25 variants, so capping by len(bridge_cands)<16 froze collection."""
        src = (WEBCLONE_DIR / "gpu_engine" / "search.py").read_text(encoding="utf-8")
        self.assertIn("len(spliced_slots) < 32", src)
        self.assertNotIn("len(bridge_cands) < 16", src)
        self.assertIn("if t_ref < we + elapsed_8ms:", src)

    def test_macro_beam_cfg_matches_cuda_megakernel_schema(self):
        """Regression: macro_cfg columns must match macro_step.cuh [id, slip, rlink_en, b44, dual_en, ov_id, kp, retap, seg_len, fin_burn]."""
        from gpu_engine.search import MacroBeamSearcher, M_SEED_HINT, OV_KEEP, OV_NITRO, OV_EXCEED, OV_BOTH

        searcher = MacroBeamSearcher(segment_ticks=24)
        cfg = searcher.build_macro_cfg_batch(64, has_seed=True, rng=np.random.default_rng(7), device=torch.device("cpu"))
        self.assertEqual(tuple(cfg.shape), (64, 10))
        self.assertEqual(int(cfg[0, 0].item()), M_SEED_HINT)
        # col 1 is cfg_slip in radians (<= 1.0), NOT a second macro id (0..28)
        self.assertLessEqual(float(cfg[:, 1].max().item()), 1.0)
        # col 3 is rlink_b44 threshold (~0.02..0.10), NOT an override id
        self.assertLessEqual(float(cfg[:, 3].max().item()), 0.10)
        # col 5 is ov_id in {0,1,2,3}, NOT 0.045 (which truncated to 0)
        ov_vals = set(int(v) for v in cfg[:, 5].tolist())
        self.assertTrue(ov_vals.issubset({OV_KEEP, OV_NITRO, OV_EXCEED, OV_BOTH}))
        self.assertGreater(len(ov_vals), 1)
        # col 6 is k_period in {2,3,4}
        self.assertTrue(set(int(v) for v in cfg[:, 6].tolist()).issubset({2, 3, 4}))
        # col 8 is full segment_ticks
        self.assertTrue(torch.all(cfg[:, 8] == 24.0))



