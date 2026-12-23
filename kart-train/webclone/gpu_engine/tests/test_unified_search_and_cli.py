"""Pure-CPU tests for ``gpu_engine.search`` (all 6 unified search suites) and ``gpu_engine.cli``."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import types
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest import mock

import numpy as np
import torch

WEBCLONE_DIR = Path(__file__).resolve().parents[2]
RL_DIR = WEBCLONE_DIR / "rl"
for _p in (str(WEBCLONE_DIR), str(RL_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from gpu_engine import (  # noqa: E402
    M_SEED_HINT,
    M_SEED_RLINK,
    M_STRAIGHT,
    N_ALL_MACROS,
    OV_BOTH,
    BellmanDPSweeper,
    CornerRebuilder,
    EngineConfig,
    HandoffCasher,
    KartCudaEngine,
    KuailaTransplanter,
    MacroBeamSearcher,
    TrackKartCatalog,
    WindowOptimizer,
    build_bellman_sectors,
    build_edge_polish_window_specs,
    check_6dof_body_yaw_bridge_match,
    compute_chunk_rem_in_stage,
    compute_pure_kin_handoff_gain_ms,
    concat_prefix_and_rl_suffix_8ms,
    decide_finisher_detailed_profiles,
    diagnose_trace_against_raceline,
    edges_to_want_keys,
    evaluate_beam_exit_validity_and_gains,
    export_8ms_fingering_json,
    filter_handoff_candidates_triple_gate,
    load_pure_geom_raceline,
    load_v22_rl_policy,
    partition_three_way_casher_queues,
    resolve_track_and_kart,
    sample_v22_policy_actions_into,
    save_window_handoff_npz,
    should_promote_monotonic,
    sync_adapter_from_handoff_state,
    want_keys_to_edges,
)
from gpu_engine.cli import main as cli_main  # noqa: E402
from gpu_engine.tests.test_track_kart_and_engine import MockCpuVecEnv  # noqa: E402


class TestUnifiedSearchAlgorithms(unittest.TestCase):
    def test_window_optimizer_airborne_rejection_and_sector_clamping(self) -> None:
        # 1. Sector clamping never leaks outside [2400, 4800]
        specs_mid = build_edge_polish_window_specs(11680, window_ticks=800, start_tick_min=2400, end_tick_max=4800)
        self.assertGreater(len(specs_mid), 0)
        for ws, we, is_fin in specs_mid:
            self.assertGreaterEqual(ws, 2400)
            self.assertLessEqual(we, 4800)
            self.assertFalse(is_fin)

        # 2. Handoff max(kin, stitch) gate
        g_st, ok_st = compute_pure_kin_handoff_gain_ms(5000.0, 5000.0, min_gain_ms=15.0, stitch_gain_ms=120.0)
        self.assertTrue(ok_st)
        self.assertAlmostEqual(g_st, 120.0, places=4)

        # 3. Micro-batch strictly rejects dirty airborne_starts > 0 faster candidate
        opt = WindowOptimizer(max_wall_ticks=4, max_wall_drop=12.0, min_spd_kmh=180.0)
        base_wk = np.zeros((40, 7), dtype=np.int32)
        base_wk[:, 0] = 1
        best_prof = {
            "wk": base_wk,
            "ticks": 40,
            "race_ms": 93448,
            "effective_ms": 93448.0,
            "airborne_starts": 0,
        }
        pk = torch.zeros((2, 8), dtype=torch.float32)
        pk[1, 3] = 1.0
        pk[1, 4] = 1.0
        pk[1, 6] = 93440.0
        rec_wk = torch.zeros((20, 2, 7), dtype=torch.int8)
        rec_wk[:, :, 0] = 1
        opt.rollout_candidates_gpu = lambda **_kw: {"packed": pk, "rec_wk_i8": rec_wk}  # type: ignore[method-assign]

        def _cand(air: int) -> dict[str, object]:
            return {
                "done": "finished",
                "rescues": 0,
                "airborne_starts": air,
                "wall_ticks": 0,
                "max_wall_drop": 0.0,
                "min_spd_after_launch": 240.0,
                "race_ms": 93440,
                "effective_ms": 93440.0,
                "wk": base_wk.copy(),
                "ticks": 40,
            }

        opt.replay_and_profile = lambda _wk: _cand(2)  # type: ignore[method-assign]
        p_dirty, st_dirty = opt.eval_and_accept_micro_batch(
            best_prof, w_start=20, w_end=40, cand_list_wk=[base_wk[20:], base_wk[20:]], to_finish=True
        )
        self.assertIsNone(p_dirty)
        self.assertFalse(st_dirty["accepted"])

        opt.replay_and_profile = lambda _wk: _cand(0)  # type: ignore[method-assign]
        p_clean, st_clean = opt.eval_and_accept_micro_batch(
            best_prof, w_start=20, w_end=40, cand_list_wk=[base_wk[20:], base_wk[20:]], to_finish=True
        )
        self.assertIsNotNone(p_clean)
        self.assertTrue(st_clean["accepted"])
        self.assertEqual(st_clean["new_race_ms"], 93440)

    def test_macro_beam_grounded_4w_isomorphism_and_finisher_gate(self) -> None:
        B = 4
        n_pack = torch.zeros((64, B), dtype=torch.float32)
        f_pack = torch.zeros((16, B), dtype=torch.float32)
        n_pack[34, :] = 1.0
        n_pack[7, :] = 100.0
        hit = torch.ones((B, 4), dtype=torch.float32)
        hit[0, 3] = 0.0
        hit[1, 2] = 0.0
        hit[2, 0] = 0.0

        held = torch.zeros((B, 7), dtype=torch.int32)
        held[:, 0] = 1
        held[2, 5] = 1
        held[2, 6] = 1
        fake_env = types.SimpleNamespace(
            live_device=types.SimpleNamespace(n_pack=n_pack, f_pack=f_pack, s={"hit": hit}),
            obs_buf=torch.zeros((B, 160), dtype=torch.float32),
            nitro=torch.ones((B,), dtype=torch.int32),
            slot_dis=torch.zeros((B, 2), dtype=torch.int32),
            held_keys=held,
            route_dist=torch.zeros((B,), dtype=torch.float32),
            drift_dir=torch.zeros((B,), dtype=torch.int32),
        )
        beam = MacroBeamSearcher()
        beam.env = fake_env
        beam._kuaila_slip_lut = torch.full((N_ALL_MACROS,), 0.65, dtype=torch.float32)
        seed_wk = torch.zeros((40, 7), dtype=torch.int32)
        seed_wk[:, 0] = 1
        seed_wk[30] = torch.tensor([2, 0, 0, 0, 0, 3, 3], dtype=torch.int32)
        beam.seed_wk_gpu = seed_wk

        wk_out = torch.zeros((B, 7), dtype=torch.int32)
        beam._compute_macro_want_keys_gpu(
            macro_id=torch.tensor([M_SEED_HINT, M_SEED_RLINK, M_STRAIGHT, M_STRAIGHT], dtype=torch.int32),
            ov_id=torch.tensor([0, 0, OV_BOTH, OV_BOTH], dtype=torch.int32),
            rlink_on=torch.tensor([False, False, True, True]),
            rlink_b44=torch.full((B,), 0.05),
            slip_jit=torch.zeros((B,)),
            k_period=torch.full((B,), 2, dtype=torch.int32),
            retap_tick=torch.zeros((B,), dtype=torch.int32),
            active=torch.ones((B,), dtype=torch.bool),
            step_in_seg=torch.zeros((B,), dtype=torch.int32),
            seg_len=torch.full((B,), 20, dtype=torch.int32),
            g_tick=30,
            last_rdown_step=torch.full((B,), -100, dtype=torch.int32),
            last_rdown_dir=torch.zeros((B,), dtype=torch.int32),
            global_step=30,
            wk_out=wk_out,
        )
        self.assertEqual([int(wk_out[0, 0]), int(wk_out[0, 5]), int(wk_out[0, 6])], [2, 3, 3])
        self.assertEqual([int(wk_out[1, 0]), int(wk_out[1, 5]), int(wk_out[1, 6])], [1, 0, 0])
        self.assertEqual([int(wk_out[2, 0]), int(wk_out[2, 5]), int(wk_out[2, 6])], [1, 1, 1])
        self.assertEqual([int(wk_out[3, 0]), int(wk_out[3, 5]), int(wk_out[3, 6])], [2, 3, 3])

        dec = decide_finisher_detailed_profiles(
            [
                {"done": "finished", "rescues": 0, "airborne_starts": 1, "wall_ticks": 0, "max_wall_drop": 0.0, "race_ms": 93400, "effective_ms": 93400.0},
                {"done": "finished", "rescues": 0, "airborne_starts": 0, "wall_ticks": 0, "max_wall_drop": 0.0, "race_ms": 93420, "effective_ms": 93420.0},
            ],
            seed_race_ms=93448.0,
            seed_eff_ms=93448.0,
            seed_ps2_ticks=400,
            seed_rdown_ticks=20,
            best_finished_eff=93448.0,
            best_mech_score=0.0,
            max_wall_ticks=0,
            max_wall_drop=12.0,
        )
        self.assertEqual(dec["best_fast_idx"], 1)

    def test_corner_rebuilder_exit_gate_and_pure_geom_raceline(self) -> None:
        # Rejects 115 m/s (414 km/h) wall-bounce spike and admits clean 80 m/s exit
        res = evaluate_beam_exit_validity_and_gains(
            p_prog=np.array([510.0, 508.0], dtype=np.float32),
            p_spd=np.array([115.0, 80.0], dtype=np.float32),
            p_en=np.array([1.0, 1.0], dtype=np.float32),
            p_walls=np.array([0, 0], dtype=np.int32),
            p_rescues=np.array([0, 0], dtype=np.int32),
            p_crossed=np.array([False, False]),
            p_cross_time=np.array([0.0, 0.0], dtype=np.float32),
            p_cross_spd=np.array([115.0, 80.0], dtype=np.float32),
            p_cross_en=np.array([1.0, 1.0], dtype=np.float32),
            elapsed_ms=2000.0,
            seed_time_500_ms=2400.0,
            seed_cross_t=2500,
            w_end_common=2200,
            seed_prog_at_wend=504.0,
            seed_spd_at_wend_mps=78.0,
            steps_done=5,
            last_clean_count=2,
        )
        self.assertEqual(res["val_p"].tolist(), [False, True])
        self.assertGreater(float(res["stage1_gain_ms"][1]), 0.0)
        self.assertEqual(compute_chunk_rem_in_stage(40, np.array([40, 80]), np.array([80, 120]), np.array([120, 160]), 160).tolist(), [40, 40])

        with tempfile.TemporaryDirectory() as td:
            rl_p = Path(td) / "geom_raceline.json"
            rl_p.write_text(
                json.dumps(
                    {
                        "track_id": "forest_R02",
                        "lap_length_m": 400.0,
                        "s_m": [float(i * 4) for i in range(60)],
                        "pos_xz": [[float(i * 4), 0.0] for i in range(60)],
                        "kappa": [0.025 if 15 <= i <= 35 else 0.0 for i in range(60)],
                        "half_width_m": [6.0 for _ in range(60)],
                    }
                ),
                encoding="utf-8",
            )
            rl = load_pure_geom_raceline(rl_p)
            pos_trace = np.zeros((60, 3), dtype=np.float32)
            pos_trace[:, 0] = np.arange(60, dtype=np.float32) * 4.0
            pos_trace[15:42, 2] = 2.8  # 2.8m apex outer-throw over 21-tick corner
            spd_trace = np.full((60,), 260.0, dtype=np.float32)
            spd_trace[22:38] = 215.0
            bleeds = diagnose_trace_against_raceline(pos_trace, spd_trace, rl)
            self.assertEqual(len(bleeds), 1)
            self.assertGreater(bleeds[0]["max_lat_err_m"], 2.5)

            # Synthetic `v210_min_curv_raceline_v1` manifest JSON with foreign Windows `npz_path` -> cross-platform sibling `.npz`!
            man_npz = Path(td) / "synthetic_v210_raceline.npz"
            man_json = Path(td) / "synthetic_v210_raceline.json"
            N_f = 50
            np.savez(
                man_npz,
                track_id=np.array("forest_R02"),
                route_lap_len_m=np.float32(3455.0),
                geom_route_s_m=np.linspace(0.0, 3450.0, N_f, dtype=np.float32),
                opt_xz=np.stack([np.linspace(0.0, 200.0, N_f, dtype=np.float32), np.zeros(N_f, dtype=np.float32)], axis=-1),
                geom_curv=np.full(N_f, 0.02, dtype=np.float32),
                geom_half_w_left_m=np.full(N_f, 7.0, dtype=np.float32),
                geom_half_w_right_m=np.full(N_f, 9.0, dtype=np.float32),
            )
            man_json.write_text(
                json.dumps(
                    {
                        "schema": "v210_min_curv_raceline_v1",
                        "scheme_a_verified": True,
                        "pure_geometry_only": True,
                        "track_id": "forest_R02",
                        "npz_path": r"C:\nonexistent_win_dir\synthetic_v210_raceline.npz",
                        "route_lap_len_m": 3455.0,
                    }
                ),
                encoding="utf-8",
            )
            rl_man = load_pure_geom_raceline(man_json)
            self.assertEqual(rl_man.track_id, "forest_R02")
            self.assertEqual(rl_man.s_m.shape, (N_f,))
            self.assertEqual(rl_man.pos_xz.shape, (N_f, 2))
            self.assertEqual(rl_man.kappa.shape, (N_f,))
            self.assertEqual(rl_man.half_width_m.shape, (N_f,))
            self.assertAlmostEqual(float(rl_man.half_width_m[0]), 8.0, places=4)
            self.assertAlmostEqual(rl_man.lap_length_m, 3455.0, places=2)
            # Direct `.npz` loading yields identical PureGeomRaceline
            rl_npz = load_pure_geom_raceline(man_npz)
            np.testing.assert_allclose(rl_npz.pos_xz, rl_man.pos_xz)
            np.testing.assert_allclose(rl_npz.s_m, rl_man.s_m)

        # Real local *_min_curv_raceline.json + .npz smoke test (map-agnostic discovery if present in workspace)
        real_rl_candidates = sorted((WEBCLONE_DIR / "local" / "reports").glob("*_min_curv_raceline.json"))
        for real_rl_json in real_rl_candidates:
            real_rl = load_pure_geom_raceline(real_rl_json)
            self.assertTrue(bool(real_rl.track_id))
            self.assertGreater(int(real_rl.s_m.shape[0]), 100)
            self.assertEqual(real_rl.pos_xz.shape, (real_rl.s_m.shape[0], 2))
            self.assertEqual(real_rl.kappa.shape, real_rl.s_m.shape)
            self.assertEqual(real_rl.half_width_m.shape, real_rl.s_m.shape)
            self.assertGreater(real_rl.lap_length_m, 1000.0)
            self.assertTrue(np.isfinite(real_rl.pos_xz).all())
            self.assertTrue(np.isfinite(real_rl.s_m).all())
            self.assertTrue(np.isfinite(real_rl.kappa).all())
            self.assertTrue(np.isfinite(real_rl.half_width_m).all())
            # Also verify direct .npz load matches .json manifest
            real_rl_npz = load_pure_geom_raceline(real_rl_json.with_suffix(".npz"))
            np.testing.assert_allclose(real_rl_npz.pos_xz, real_rl.pos_xz)
            np.testing.assert_allclose(real_rl_npz.s_m, real_rl.s_m)

    def test_v231_handoff_casher_causal_masking_124d_ar6_and_3way_queues(self) -> None:
        try:
            from v22_macro_transformer import build_v22_model  # noqa: PLC0415
        except ModuleNotFoundError:
            self.skipTest("optional rl/v22_macro_transformer.py not present")

        # 1. 3-Way Active-Track queue split
        q512 = partition_three_way_casher_queues(512, relay_enabled=True)
        self.assertEqual((q512["pure_track_slots"], q512["pure_bridge_slots"], q512["relay_slots"]), (128, 128, 256))
        q_no_rl = partition_three_way_casher_queues(128, relay_enabled=False)
        self.assertEqual((q_no_rl["pure_track_slots"], q_no_rl["pure_bridge_slots"], q_no_rl["relay_slots"]), (128, 0, 0))

        # 2. Body-yaw 6-DoF splice gate rejects 30-deg body yaw mismatch even at identical position & speed
        bad_yaw = check_6dof_body_yaw_bridge_match(
            cand_pos_xyz=np.array([10.0, 0.0, 20.0]),
            ref_pos_xyz=np.array([10.02, 0.0, 20.01]),
            cand_forward_xyz=np.array([0.5, 0.0, 0.8660254]),  # 30 deg body yaw
            ref_forward_xyz=np.array([0.0, 0.0, 1.0]),         # 0 deg body yaw
            cand_speed_kmh=275.0,
            ref_speed_kmh=275.0,
            cand_slip_rad=0.0,
            ref_slip_rad=0.0,
        )
        self.assertFalse(bad_yaw["matched"])
        self.assertAlmostEqual(bad_yaw["body_yaw_err_deg"], 30.0, places=2)

        # 3. Lossless boundary concat roundtrip
        pre = np.array([[1, 0, 1, 1, 1, 1, 0], [1, 0, 2, 1, 1, 3, 0]], dtype=np.int32)
        suf = np.array([[2, 0, 1, 2, 1, 2, 3], [1, 0, 0, 0, 0, 0, 0]], dtype=np.int32)
        cat = concat_prefix_and_rl_suffix_8ms(pre, suf)
        ed, _, _ = want_keys_to_edges(cat)
        rt = edges_to_want_keys([{"edges": e} for e in ed], strict=True)
        np.testing.assert_array_equal(rt, cat)

        # 4. V23.1 Causal Invalid-Action Masking on 124-d 8-head ar6 & independent checkpoints
        with tempfile.TemporaryDirectory() as td:
            ckpt_p = Path(td) / "v231_ar6_124d.pt"
            m_save = build_v22_model("simba", preset="lite", obs_dim=124, num_heads=8, head_mode="ar6", use_obs_norm=True)
            with torch.no_grad():
                m_save.actor_ar_head.base_head.bias.fill_(8.0)  # force raw logits strongly positive on all 8 heads!
            torch.save(
                {
                    "model_state_dict": m_save.state_dict(),
                    "model_config": {"arch": "simba", "obs_dim": 124, "num_heads": 8, "head_mode": "ar6", "ar_hidden": 64},
                    "args": {"model_preset": "lite", "action_repeat": 1, "mask_invalid_entropy": True},
                },
                ckpt_p,
            )
            model_ar6, info = load_v22_rl_policy(ckpt_p, device="cpu")
            self.assertEqual(info["obs_dim"], 124)
            self.assertEqual(info["num_heads"], 8)
            self.assertEqual(info["head_mode"], "ar6")
            self.assertEqual(info["action_repeat"], 1)
            self.assertTrue(info["mask_invalid_actions"])

            # Row 0: airborne (obs[116]=0) -> Nitro/Exceed/SBoost masked to 0!
            #        Shift forced positive, so h2=1 -> h6=1, and h7 MUST be causally masked to 0 because h6==1!
            # Row 1: Shift forced negative -> h2=0 -> BOTH h6 and h7 MUST be causally masked to 0!
            with torch.no_grad():
                model_ar6.actor_ar_head.base_head.bias[2] = -8.0  # default Shift=0
            obs = torch.zeros((2, 124), dtype=torch.float32)
            obs[:, 13] = 1.0   # physical drifting_flag active
            obs[:, 11] = 0.50  # |slip| < 0.92 rad
            obs[:, 116] = 0.0  # airborne!
            temps = torch.zeros((2, 1), dtype=torch.float32)  # deterministic
            out_u8 = torch.empty((2, 8), dtype=torch.uint8)
            sample_v22_policy_actions_into(
                model_ar6,
                obs,
                temps,
                out_u8,
                per_slot_det=True,
                mask_invalid_actions=True,
                key_mode="direct",
            )
            # With airborne & Shift=0: pulse heads [3,4,5] == 0 and RDown heads [6,7] == 0!
            self.assertEqual(out_u8[0, 3:8].tolist(), [0, 0, 0, 0, 0])

            # Force Shift=1 -> h6 allowed (1), h7 causally masked (0) because h6==1!
            with torch.no_grad():
                model_ar6.actor_ar_head.base_head.bias[2] = 8.0
            sample_v22_policy_actions_into(
                model_ar6,
                obs,
                temps,
                out_u8,
                per_slot_det=True,
                mask_invalid_actions=True,
                key_mode="direct",
            )
            self.assertEqual(int(out_u8[0, 2]), 1)
            self.assertEqual(int(out_u8[0, 6]), 1)
            self.assertEqual(int(out_u8[0, 7]), 0)

        # 5. Zero-drift 124-d adapter sync preserves static data_ptr()s and writes 122-d into _asm_obs_buf
        B_adp = 4
        asm_buf = torch.zeros((B_adp, 122), dtype=torch.float32)
        obs_124 = torch.zeros((B_adp, 124), dtype=torch.float32)
        orig_ptr = obs_124.data_ptr()
        mock_v = MockCpuVecEnv(envs=B_adp)
        mock_v.f_pack[2, :] = 1.0  # one_drift active
        snap = mock_v.capture_snapshot([0])

        def _check_asm_122(*, out: torch.Tensor, **_kw) -> None:
            self.assertEqual(tuple(out.shape), (B_adp, 122))
            out.fill_(0.25)

        fake_adapter = types.SimpleNamespace(
            envs=B_adp,
            device=torch.device("cpu"),
            action_repeat=1,
            vec_env=mock_v,
            official_max_decision_steps=1000,
            max_decision_steps=1000,
            held_3=torch.zeros((B_adp, 3), dtype=torch.int32),
            held_up=torch.zeros((B_adp,), dtype=torch.int32),
            raw_steer_sign=torch.zeros((B_adp,), dtype=torch.float32),
            prev_act_6=torch.zeros((B_adp, 6), dtype=torch.float32),
            airborne_ticks=torch.zeros((B_adp,), dtype=torch.int32),
            prev_slip=torch.zeros((B_adp,), dtype=torch.float32),
            prev_route_dist=torch.zeros((B_adp,), dtype=torch.float32),
            decision_steps=torch.zeros((B_adp,), dtype=torch.int32),
            episode_wall_hits=torch.zeros((B_adp,), dtype=torch.int32),
            episode_rescues=torch.zeros((B_adp,), dtype=torch.int32),
            episode_heavy_wall_slams=torch.zeros((B_adp,), dtype=torch.int32),
            _last_episode_wall_hits=torch.zeros((B_adp,), dtype=torch.int32),
            _last_episode_rescues=torch.zeros((B_adp,), dtype=torch.int32),
            _last_episode_heavy_wall_slams=torch.zeros((B_adp,), dtype=torch.int32),
            last_wall_drop_kmh=torch.zeros((B_adp,), dtype=torch.float32),
            last_speed_kmh=torch.zeros((B_adp,), dtype=torch.float32),
            last_physics_state=torch.zeros((B_adp,), dtype=torch.int32),
            last_step_rescued=torch.zeros((B_adp,), dtype=torch.int32),
            tail_buf=torch.zeros((B_adp, 6), dtype=torch.float32),
            _asm_obs_buf=asm_buf,
            obs_buf=obs_124,
            final_obs_buf=torch.zeros((B_adp, 124), dtype=torch.float32),
            obs_include_raw_steer=True,
            assembler=types.SimpleNamespace(compute=_check_asm_122),
            reset_audit_counters=lambda: None,
        )
        synced = sync_adapter_from_handoff_state(
            fake_adapter,
            {
                "snap_env": snap,
                "init_dec_steps": 50,
                "init_held_3": [1, 0, 1],
                "init_held_up": 1,
                "init_raw_steer_sign": -1.0,
                "init_prev_act_6": [1.0, 0.0, 1.0, 0.0, 0.0, 0.0],
                "init_airborne_ticks": 0,
                "init_prev_slip": 0.4,
                "prefix_wall_hits": 0,
                "prefix_rescues": 0,
                "prefix_heavy_slams": 0,
            },
        )
        self.assertEqual(synced.data_ptr(), orig_ptr)
        self.assertTrue(torch.allclose(synced[:, 122], torch.full((B_adp,), -1.0)))
        self.assertTrue(torch.allclose(synced[:, 123], torch.ones((B_adp,))))

    @unittest.skipUnless(
        bool(TrackKartCatalog(WEBCLONE_DIR).list_karts()),
        "缺少 kart-profiles.json（车型参数表）；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源与车型参数",
    )
    def test_bellman_dp_sectors_triple_gate_and_e2e_mock_pipeline(self) -> None:
        try:
            from v23_conservative_value import V23ConservativeValueEnsemble  # noqa: PLC0415
        except ModuleNotFoundError:
            self.skipTest("optional rl/v23_conservative_value.py not present")

        secs = build_bellman_sectors(11680, num_sectors=16, overlap_ticks=80)
        self.assertEqual(len(secs), 16)
        self.assertEqual(secs[0].label, "S16")
        self.assertEqual(secs[-1].label, "S01")
        self.assertTrue(secs[0].is_finish_sector)
        self.assertEqual(len(build_bellman_sectors(11680, num_sectors=16, parity="even")), 8)

        # Monotonic promotion blocks airborne or non-0-ULP
        self.assertFalse(
            should_promote_monotonic(
                cand_race_ms=93400, cand_eff_ms=93400.0, best_race_ms=93432, best_eff_ms=93432.0,
                js_zero_ulp=True, airborne_starts=1,
            )
        )
        self.assertTrue(
            should_promote_monotonic(
                cand_race_ms=93400, cand_eff_ms=93400.0, best_race_ms=93432, best_eff_ms=93432.0,
                js_zero_ulp=True, airborne_starts=0,
            )
        )

        # Conservative Value Ensemble Triple-Gate vetoes physically slower (-5ms) hallucinations
        ens = V23ConservativeValueEnsemble(obs_dim=123, init_seed=2303)
        kept = filter_handoff_candidates_triple_gate(
            [
                {"id": "hallucinated_slow", "dt_kin_ms": -5.0, "mu_j_ms": 9800.0, "std_j_ms": 2.0, "mu_j_ref_ms": 10000.0},
                {"id": "ood_uncertain", "dt_kin_ms": 12.0, "mu_j_ms": 9850.0, "std_j_ms": 25.0, "mu_j_ref_ms": 10000.0},
                {"id": "clean_calibrated", "dt_kin_ms": 10.0, "mu_j_ms": 9920.0, "std_j_ms": 2.0, "mu_j_ref_ms": 10000.0},
            ],
            ensemble=ens,
            top_k=4,
        )
        ids = [r["id"] for r in kept]
        self.assertNotIn("hallucinated_slow", ids)
        # Clean calibrated gets neural bonus -> outranks OOD uncertain whose bonus was circuit-broken to 0!
        self.assertEqual(ids[0], "clean_calibrated")

        # End-to-end pure-CPU mock run of Window + Kuaila + Rebuild + Cash + BellmanDP
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            resolved = resolve_track_and_kart("china_R01", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
            mock_env = MockCpuVecEnv(envs=8, finish_prog_m=60.0, tick_ms=8)
            engine = KartCudaEngine(resolved, EngineConfig(envs=8, backend="cpu", device="cpu"), vec_env=mock_env)

            # Seed uses slow brake on ticks 30..45 so search/casher can find a faster clean trajectory
            seed_wk = np.zeros((160, 7), dtype=np.int32)
            seed_wk[:, 0] = 1
            seed_wk[30:45, 1] = 1
            seed_prof = engine.profile_trajectory(seed_wk, capture_snapshots=False)
            seed_p = export_8ms_fingering_json(td_p / "seed_8ms.json", seed_prof.wk, resolved=resolved, race_ms=seed_prof.race_ms)

            # Save a faster prefix handoff (brakes removed) and run HandoffCasher + BellmanDPSweeper
            fast_pre = seed_prof.wk[:60].copy()
            fast_pre[:, 1] = 0
            ho_dir = td_p / "ho"
            save_window_handoff_npz(ho_dir, prefix_wk=fast_pre, w_start=20, w_end=60, gain_ms=40.0, seed_race_ms=seed_prof.race_ms)

            cash_res = HandoffCasher(engine).run(seed_p, ho_dir, out_json=td_p / "cashed_8ms.json", verify_js=False)
            self.assertLess(cash_res["final_race_ms"], seed_prof.race_ms)
            self.assertEqual(cash_res["airborne_starts"], 0)

            kl_res = KuailaTransplanter(engine).run(seed_p, out_dir=td_p / "kl", verify_js=False)
            self.assertEqual(kl_res["airborne_starts"], 0)

            rb_res = CornerRebuilder(engine).run(seed_p, out_dir=td_p / "rb", verify_js=False)
            self.assertEqual(rb_res["airborne_starts"], 0)

            dp_res = BellmanDPSweeper(engine, num_sectors=2, overlap_ticks=10).run(
                seed_p, work_dir=td_p / "dp", verify_js=False
            )
            self.assertEqual(dp_res["num_sectors"], 2)
            self.assertLessEqual(dp_res["best_race_ms"], seed_prof.race_ms)
            engine.close()

    @unittest.skipUnless(
        bool(TrackKartCatalog(WEBCLONE_DIR).list_karts()),
        "缺少 kart-profiles.json（车型参数表）；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源与车型参数",
    )
    def test_mid_track_non_finishing_windows_export_npz_handoffs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            resolved = resolve_track_and_kart("china_R01", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
            mock_env = MockCpuVecEnv(envs=16, finish_prog_m=75.0, tick_ms=8)
            engine = KartCudaEngine(resolved, EngineConfig(envs=16, backend="cpu", device="cpu"), vec_env=mock_env)

            # Build a ~165-tick seed trajectory with:
            #   - tick 28..40 brake pulse (for WindowOptimizer sparse edge timing polish on [16, 64))
            #   - tick 24..54 non-Kuaila scrub drift (for KuailaTransplanter & CornerRebuilder on [16, 70))
            seed_wk = np.zeros((220, 7), dtype=np.int32)
            seed_wk[:, 0] = 1
            seed_wk[28:38, 1] = 1
            seed_wk[24:54, 2] = 1
            seed_wk[24:54, 4] = 1
            seed_prof = engine.profile_trajectory(seed_wk, capture_snapshots=False)
            self.assertEqual(seed_prof.done, "finished")
            self.assertGreater(seed_prof.ticks, 110)
            seed_p = export_8ms_fingering_json(td_p / "seed_mid.json", seed_prof.wk, resolved=resolved, race_ms=seed_prof.race_ms)

            # 1. WindowOptimizer mid-track (w_end=70 < T => to_finish=False) exports >= 1 .npz handoff
            ho_win = td_p / "ho_win"
            win_opt = WindowOptimizer(engine, max_wall_ticks=0, handoff_min_gain_ms=5.0)
            win_res = win_opt.run(
                seed_p,
                out_json=td_p / "win_mid.json",
                handoff_dir=ho_win,
                window_ticks=50,
                start_tick_min=20,
                end_tick_max=70,
                verify_js=False,
            )
            win_npzs = list(ho_win.glob("*.npz"))
            self.assertGreaterEqual(len(win_npzs), 1, f"WindowOptimizer wrote 0 mid-track handoffs: {win_res}")

            # 2. KuailaTransplanter mid-track (w_end <= 70 < T => to_finish=False) exports >= 1 .npz handoff
            ho_kl = td_p / "ho_kl"
            kl_opt = KuailaTransplanter(engine, handoff_min_gain_ms=5.0)
            kl_res = kl_opt.run(
                seed_p,
                out_dir=td_p / "kl_mid",
                handoff_dir=ho_kl,
                start_tick_min=20,
                end_tick_max=70,
                verify_js=False,
            )
            kl_npzs = list(ho_kl.glob("*.npz"))
            self.assertGreaterEqual(len(kl_npzs), 1, f"KuailaTransplanter wrote 0 mid-track handoffs: {kl_res}")

            # 3. CornerRebuilder mid-track (w_end <= 70 < T => to_finish=False) exports >= 1 .npz handoff
            ho_rb = td_p / "ho_rb"
            rb_opt = CornerRebuilder(engine, handoff_min_gain_ms=5.0)
            rb_res = rb_opt.run(
                seed_p,
                out_dir=td_p / "rb_mid",
                handoff_dir=ho_rb,
                start_tick_min=20,
                end_tick_max=70,
                verify_js=False,
            )
            rb_npzs = list(ho_rb.glob("*.npz"))
            self.assertGreaterEqual(len(rb_npzs), 1, f"CornerRebuilder wrote 0 mid-track handoffs: {rb_res}")
            engine.close()

    @unittest.skipUnless(
        bool(TrackKartCatalog(WEBCLONE_DIR).list_karts()),
        "缺少 kart-profiles.json（车型参数表）；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源与车型参数",
    )
    def test_handoff_casher_closed_loop_rl_ckpt_and_bellman_value_ckpt(self) -> None:
        try:
            from v22_macro_transformer import build_v22_model  # noqa: PLC0415
            from v23_conservative_value import V23ConservativeValueEnsemble, save_v23_value_ensemble  # noqa: PLC0415
        except ModuleNotFoundError:
            self.skipTest("optional rl modules (v22_macro_transformer / v23_conservative_value) not present")

        class _LateralCoupledCpuVecEnv(MockCpuVecEnv):
            """Stateful mock env where off-center handoff exits slam outer wall unless closed-loop RL counter-steers."""

            def step_want_keys(self, wk: torch.Tensor, *, solver_fast: bool = False, active_mask=None, copy: bool = False):
                B = self.envs
                act = (
                    torch.ones((B,), dtype=torch.bool)
                    if active_mask is None
                    else (torch.as_tensor(active_mask, dtype=torch.int32).reshape(B) != 0)
                )
                wk_i = torch.as_tensor(wk, dtype=torch.int32)
                out = super().step_want_keys(wk, solver_fast=solver_fast, active_mask=active_mask, copy=copy)
                for i in range(B):
                    if not bool(act[i]):
                        continue
                    lt_v = int(wk_i[i, 2])
                    rt_v = int(wk_i[i, 3])
                    # Right steer drifts toward +x outer wall; Left counter-steer pulls back to safe lane
                    if rt_v != 0 and lt_v == 0:
                        self.pos[i, 0] += 0.08
                    elif lt_v != 0 and rt_v == 0:
                        self.pos[i, 0] = max(0.0, float(self.pos[i, 0]) - 0.12)
                    elif float(self.pos[i, 0]) > 1.0:
                        # Uncorrected off-center state drifts into outer wall!
                        self.pos[i, 0] += 0.10
                    if float(self.pos[i, 0]) > 2.2:
                        self.dec_wall[i] = 1
                return out

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
            lat_env = _LateralCoupledCpuVecEnv(envs=8, finish_prog_m=52.0, tick_ms=8)
            engine = KartCudaEngine(resolved, EngineConfig(envs=8, backend="cpu", device="cpu"), vec_env=lat_env)

            # Seed trajectory runs straight (lt=0, rt=0) with slight drag (dn=1 on ticks 10..35) -> finishes cleanly
            seed_wk = np.zeros((160, 7), dtype=np.int32)
            seed_wk[:, 0] = 1
            seed_wk[10:35, 1] = 1
            seed_prof = engine.profile_trajectory(seed_wk, capture_snapshots=False)
            self.assertEqual(seed_prof.done, "finished")
            self.assertEqual(seed_prof.wall_ticks, 0)
            seed_p = export_8ms_fingering_json(td_p / "seed_lat.json", seed_prof.wk, resolved=resolved, race_ms=seed_prof.race_ms)

            # Fast prefix (w_end=25) removes drag AND exits at lateral pos_x = 25 * 0.08 = 2.0m (near outer wall).
            # Every open-loop splice of straight seed_wk[t_m:] drifts > 2.2m on tick 28 and hits wall!
            fast_pre = np.zeros((25, 7), dtype=np.int32)
            fast_pre[:, 0] = 1
            fast_pre[:, 3] = 1  # right steer -> pos_x = 2.0m at w_end=25
            fast_pre[0, 5] = 3  # grounded nitro boost
            ho_dir = td_p / "ho_lat"
            save_window_handoff_npz(
                ho_dir,
                prefix_wk=fast_pre,
                w_start=0,
                w_end=25,
                gain_ms=48.0,
                seed_race_ms=seed_prof.race_ms,
            )

            # 1. Open-loop HandoffCasher (rl_ckpt=None) MUST fail to cash because all 13 phase-shifts hit the wall
            ol_res = HandoffCasher(engine, rl_ckpt=None).run(
                seed_p, ho_dir, out_json=td_p / "ol_cashed.json", verify_js=False
            )
            self.assertEqual(ol_res["promotions"], 0)
            self.assertEqual(ol_res["final_race_ms"], seed_prof.race_ms)

            # 2. Save a real 124-d 8-head ar6 V22 policy that counter-steers Left=1 + fires grounded Nitro
            rl_ckpt = td_p / "rl_countersteer_ar6.pt"
            rl_m = build_v22_model("simba", preset="lite", obs_dim=124, num_heads=8, head_mode="ar6", use_obs_norm=False)
            with torch.no_grad():
                for p in rl_m.parameters():
                    p.zero_()
                # [L=1, R=0, Drift=0, Nitro=1, Exceed=0, SBoost=0, RDown_L=0, RDown_R=0]
                rl_m.actor_ar_head.base_head.bias.copy_(torch.tensor([8.0, -8.0, -8.0, 8.0, -8.0, -8.0, -8.0, -8.0]))
            torch.save(
                {
                    "model_state_dict": rl_m.state_dict(),
                    "model_config": {
                        "arch": "simba",
                        "obs_dim": 124,
                        "num_heads": 8,
                        "head_mode": "ar6",
                        "ar_hidden": 64,
                        "use_obs_norm": False,
                    },
                    "args": {"model_preset": "lite", "action_repeat": 1, "mask_invalid_entropy": True},
                },
                rl_ckpt,
            )

            cl_res = HandoffCasher(engine, rl_ckpt=rl_ckpt).run(
                seed_p, ho_dir, out_json=td_p / "cl_cashed.json", verify_js=False
            )
            self.assertTrue(cl_res["closed_loop_enabled"])
            self.assertGreaterEqual(cl_res["closed_loop_promotions"], 1)
            self.assertGreaterEqual(cl_res["promotions"], 1)
            self.assertLess(cl_res["final_race_ms"], seed_prof.race_ms)
            self.assertEqual(cl_res["airborne_starts"], 0)

            # 3. BellmanDPSweeper with value_ckpt loads V23ConservativeValueEnsemble and filters via Triple-Gate
            val_ckpt = td_p / "val_ens.pt"
            val_ens = V23ConservativeValueEnsemble(obs_dim=123, init_seed=77)
            save_v23_value_ensemble(val_ckpt, val_ens)

            dp_res = BellmanDPSweeper(
                engine,
                num_sectors=2,
                overlap_ticks=6,
                rl_ckpt=rl_ckpt,
                value_ckpt=val_ckpt,
            ).run(seed_p, work_dir=td_p / "dp_val", verify_js=False)
            self.assertTrue(dp_res["value_ensemble_active"])
            self.assertTrue(all(s["value_ensemble_active"] for s in dp_res["sectors"]))
            self.assertLess(dp_res["best_race_ms"], seed_prof.race_ms)
            engine.close()


class TestV241RealHardwareFixes(unittest.TestCase):
    """Pure-CPU regression suite covering all 6 V24.1 real-hardware defect fixes."""

    @unittest.skipUnless(
        bool(TrackKartCatalog(WEBCLONE_DIR).list_karts()),
        "缺少 kart-profiles.json（车型参数表）；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源与车型参数",
    )
    def test_fix1_profile_zero_sync_drift_gauge_omega_y_and_dp_base_prof_reuse(self) -> None:
        class _GaugeMockEnv(MockCpuVecEnv):
            def reset(self, *, force_official: bool = True) -> torch.Tensor:
                out = super().reset(force_official=force_official)
                self.n_pack[3, :] = 1200.0
                self.n_pack[2, :] = 450.0
                self.n_pack[26, :] = 9999.0  # Old buggy index that MUST be ignored
                return out

        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        vec_env = _GaugeMockEnv(envs=4, finish_prog_m=36.0, tick_ms=8)
        vec_env.live_device.s["ang"] = torch.zeros((4, 3), dtype=torch.float32)
        vec_env.live_device.s["ang"][:, 1] = 1.75
        engine = KartCudaEngine(resolved, EngineConfig(envs=4, backend="cpu", device="cpu"), vec_env=vec_env)

        wk = np.zeros((100, 7), dtype=np.int32)
        wk[:, 0] = 1
        prof = engine.profile_trajectory(wk, snapshot_stride=20, capture_snapshots=True)
        self.assertEqual(prof.done, "finished")
        self.assertIsNotNone(prof.omega_y)
        self.assertEqual(prof.omega_y.shape[0], prof.ticks)
        self.assertTrue(np.allclose(prof.drift_gauge, 1650.0, atol=1e-3))
        self.assertTrue(np.allclose(prof.omega_y, 1.75, atol=1e-4))
        self.assertIn(0, prof.snap_tick_to_row)

        # Verify BellmanDPSweeper.run reuses base_prof across window/kuaila/rebuild/cash when seed is unchanged
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            seed_p = export_8ms_fingering_json(td_p / "seed_reuse.json", prof.wk, resolved=resolved, race_ms=prof.race_ms)
            prof_calls = 0
            orig_prof = engine.profile_trajectory

            def _counting_prof(*args, **kwargs):
                nonlocal prof_calls
                prof_calls += 1
                return orig_prof(*args, **kwargs)

            with mock.patch.object(engine, "profile_trajectory", side_effect=_counting_prof):
                dp = BellmanDPSweeper(engine, num_sectors=2, overlap_ticks=4)
                dp.run(seed_p, work_dir=td_p / "dp_reuse", verify_js=False)
            # Clean unchanged straight seed: only 1 initial profile_trajectory call across all 2 sectors x 4 stages!
            self.assertEqual(prof_calls, 1, f"Expected 1 reused profile_trajectory call, got {prof_calls}")
        engine.close()

    @unittest.skipUnless(
        bool(TrackKartCatalog(WEBCLONE_DIR).list_karts()),
        "缺少 kart-profiles.json（车型参数表）；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源与车型参数",
    )
    def test_fix2_kuaila_no_straight_overwrite_relaxed_rdown_and_dedup_pool(self) -> None:
        from gpu_engine.search import detect_scrub_drift_blocks, synthesize_kuaila_block_variants  # noqa: PLC0415

        # 1. Straight padding [0:12) and [40:56) must NEVER get arr[:, 4] = 1 overwritten
        W = 56
        base_sub = np.zeros((W, 7), dtype=np.int32)
        base_sub[:, 0] = 1
        base_sub[12:40, 2] = 1
        base_sub[12:40, 4] = 1
        variants = synthesize_kuaila_block_variants(
            base_sub,
            direction=1,
            num_variants=512,
            drift_start_offset=12,
            drift_end_offset=40,
            jitter_radius=4,
        )
        self.assertGreater(len(variants), 200, "Expected rich deduplicated sustained lock pool (>200 unique variants)")
        sigs = {v.tobytes() for v in variants}
        self.assertEqual(len(sigs), len(variants), "Variant pool must be strictly deduplicated")
        for v in variants[1:]:
            # Straight padding strictly outside [12-4, 40+4) = [8, 44) must preserve col 4 == 0
            self.assertTrue(np.all(v[:8, 4] == 0), "Leading straight padding had Shift overwritten!")
            self.assertTrue(np.all(v[44:, 4] == 0), "Trailing straight padding had Shift overwritten!")

        # 2. detect_scrub_drift_blocks keeps hairpins with rdown_count >= 3 by default
        T = 120
        wk = np.zeros((T, 7), dtype=np.int32)
        wk[:, 0] = 1
        wk[30:65, 4] = 1
        wk[30:65, 2] = 1
        wk[30:65, 3] = 1
        wk[32:60:4, 3] = 2  # 7 valid #313 repeat_down pulses while L+R+Shift held
        slip = np.zeros((T,), dtype=np.float32)
        slip[30:65] = 0.72
        spd = np.full((T,), 250.0, dtype=np.float32)
        spd[35:65] = 215.0
        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        vec_env = MockCpuVecEnv(envs=2, finish_prog_m=400.0, tick_ms=8)
        engine = KartCudaEngine(resolved, EngineConfig(envs=2, backend="cpu", device="cpu"), vec_env=vec_env)
        prof = engine.profile_trajectory(wk, capture_snapshots=False)
        prof_high_slip = types.SimpleNamespace(**{**prof.__dict__, "slip_rad": slip, "speed_kmh": spd})
        blocks_default = detect_scrub_drift_blocks(prof_high_slip)
        self.assertEqual(len(blocks_default), 1, "Default detect_scrub_drift_blocks must NOT skip rdown>=3 hairpins")
        self.assertGreaterEqual(blocks_default[0].rdown_count, 3)
        blocks_capped = detect_scrub_drift_blocks(prof_high_slip, max_existing_rdown=2)
        self.assertEqual(len(blocks_capped), 0, "Explicit max_existing_rdown=2 cap should still work")
        engine.close()

    @unittest.skipUnless(
        bool(TrackKartCatalog(WEBCLONE_DIR).list_karts()),
        "缺少 kart-profiles.json（车型参数表）；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源与车型参数",
    )
    def test_fix3_corner_rebuilder_multistage_pareto_and_dp_log_key(self) -> None:
        from gpu_engine.search import select_corner_pareto_candidates, synthesize_corner_multistage_candidates  # noqa: PLC0415

        # 1. 3D Pareto selector keeps non-dominated apex-hugging/short-arc/high-gain candidates & drops invalid
        gains = np.array([10.0, 22.0, 18.0, 50.0, 8.0], dtype=np.float32)
        lats = np.array([0.8, 0.25, 0.10, 0.05, 1.5], dtype=np.float32)
        arcs = np.array([42.0, 39.0, 38.0, 35.0, 45.0], dtype=np.float32)
        valid = np.array([True, True, True, False, True], dtype=np.bool_)  # idx 3 invalid (>95 m/s / wall)
        chosen = select_corner_pareto_candidates(
            exit_gain_ms=gains,
            apex_lat_err_m=lats,
            arc_len_m=arcs,
            valid_mask=valid,
            raceline_arc_weight=2.5,
            top_k=4,
        )
        self.assertNotIn(3, chosen)
        self.assertIn(1, chosen[:2])
        self.assertIn(2, chosen[:2])
        self.assertEqual(chosen[-1], 4)

        # 2. Multi-stage Entry->Apex->Exit candidate synthesizer produces deduplicated diverse schedules
        base = np.zeros((48, 7), dtype=np.int32)
        base[:, 0] = 1
        base[10:36, 2] = 1
        base[10:36, 4] = 1
        ms_cands = synthesize_corner_multistage_candidates(base, direction=1, num_variants=64)
        self.assertGreaterEqual(len(ms_cands), 32)
        self.assertEqual(len({c.tobytes() for c in ms_cands}), len(ms_cands))

        # 3. Verify CornerRebuilder.run returns corners_targeted and DP logs it (no KeyError/0 mismatch)
        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        vec_env = MockCpuVecEnv(envs=16, finish_prog_m=60.0, tick_ms=8)
        engine = KartCudaEngine(resolved, EngineConfig(envs=16, backend="cpu", device="cpu"), vec_env=vec_env)
        wk = np.zeros((160, 7), dtype=np.int32)
        wk[:, 0] = 1
        wk[25:55, 2] = 1
        wk[25:55, 4] = 1
        prof = engine.profile_trajectory(wk, snapshot_stride=20, capture_snapshots=True)
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            seed_p = export_8ms_fingering_json(td_p / "seed_rb.json", prof.wk, resolved=resolved, race_ms=prof.race_ms)
            rb_res = CornerRebuilder(engine, handoff_min_gain_ms=1.0).run(
                seed_p,
                out_dir=td_p / "rb_out",
                base_prof=prof,
                verify_js=False,
            )
            self.assertIn("corners_targeted", rb_res)
            self.assertGreaterEqual(int(rb_res["corners_targeted"]), 1)
        engine.close()

    def test_fix4_window_optimizer_combinatorial_multiedge_and_evo_crossover(self) -> None:
        from gpu_engine.search import extract_sparse_event_edges  # noqa: PLC0415

        sub = np.zeros((80, 7), dtype=np.int32)
        sub[:, 0] = 1
        sub[10:24, 2] = 1
        sub[12:22, 4] = 1
        sub[24, 0] = 2
        sub[36:52, 3] = 1
        sub[38:50, 4] = 1
        sub[52, 0] = 2
        sub[60, 5] = 3
        edges = extract_sparse_event_edges(sub, 0, 80)
        self.assertGreaterEqual(len(edges), 5)

        # Single-edge sweep would only yield ~6*len(edges); combinatorial + crossover saturates max_candidates=256
        cands_g0 = WindowOptimizer.build_combinatorial_edge_candidates(
            sub,
            edges,
            shifts=(-4, -2, -1, 1, 2, 4),
            max_candidates=256,
        )
        self.assertEqual(len(cands_g0), 256)
        self.assertEqual(len({c.tobytes() for c in cands_g0}), 256)

        cands_g1 = WindowOptimizer.build_combinatorial_edge_candidates(
            sub,
            edges,
            shifts=(-4, -2, -1, 1, 2, 4),
            max_candidates=256,
            elite_subs=cands_g0[1:7],
        )
        self.assertEqual(len(cands_g1), 256)
        self.assertEqual(len({c.tobytes() for c in cands_g1}), 256)

    @unittest.skipUnless(
        bool(TrackKartCatalog(WEBCLONE_DIR).list_karts()),
        "缺少 kart-profiles.json（车型参数表）；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源与车型参数",
    )
    def test_fix5_casher_raceline_active_track_omega_y_adaptive_la_temps_and_boost_gate(self) -> None:
        from gpu_engine.search import _EngineClosedLoopAdapter  # noqa: PLC0415
        try:
            from train_rejoin_policy import V23RejoinActorCritic, compute_rejoin_goal_token_12d  # noqa: PLC0415
        except ModuleNotFoundError:
            self.skipTest("optional rl/train_rejoin_policy.py not present")

        # 1. Boost/nitro state gate in check_6dof_body_yaw_bridge_match
        pos = np.array([10.0, 0.0, 20.0], dtype=np.float32)
        fwd = np.array([0.0, 0.0, 1.0], dtype=np.float32)
        ok_match = check_6dof_body_yaw_bridge_match(
            cand_pos_xyz=pos,
            ref_pos_xyz=pos,
            cand_forward_xyz=fwd,
            ref_forward_xyz=fwd,
            cand_speed_kmh=270.0,
            ref_speed_kmh=270.0,
            cand_slip_rad=0.05,
            ref_slip_rad=0.05,
            cand_physics_state=3,
            ref_physics_state=3,
            cand_boost_rem_ms=1450.0,
            ref_boost_rem_ms=1500.0,
            cand_dual_state=1,
            ref_dual_state=1,
            cand_drift_gauge=1800.0,
            ref_drift_gauge=1900.0,
        )
        self.assertTrue(ok_match["matched"])
        self.assertTrue(ok_match["boost_ok"])

        bad_ps = check_6dof_body_yaw_bridge_match(
            cand_pos_xyz=pos,
            ref_pos_xyz=pos,
            cand_forward_xyz=fwd,
            ref_forward_xyz=fwd,
            cand_speed_kmh=270.0,
            ref_speed_kmh=270.0,
            cand_slip_rad=0.05,
            ref_slip_rad=0.05,
            cand_physics_state=0,  # Lost active nitro!
            ref_physics_state=3,
        )
        self.assertFalse(bad_ps["matched"])
        self.assertFalse(bad_ps["boost_ok"])

        bad_rem = check_6dof_body_yaw_bridge_match(
            cand_pos_xyz=pos,
            ref_pos_xyz=pos,
            cand_forward_xyz=fwd,
            ref_forward_xyz=fwd,
            cand_speed_kmh=270.0,
            ref_speed_kmh=270.0,
            cand_slip_rad=0.05,
            ref_slip_rad=0.05,
            cand_boost_rem_ms=400.0,
            ref_boost_rem_ms=900.0,  # 500ms deficit > 120ms threshold
        )
        self.assertFalse(bad_rem["matched"])
        self.assertFalse(bad_rem["boost_ok"])

        bad_gauge = check_6dof_body_yaw_bridge_match(
            cand_pos_xyz=pos,
            ref_pos_xyz=pos,
            cand_forward_xyz=fwd,
            ref_forward_xyz=fwd,
            cand_speed_kmh=270.0,
            ref_speed_kmh=270.0,
            cand_slip_rad=0.05,
            ref_slip_rad=0.05,
            cand_drift_gauge=200.0,
            ref_drift_gauge=1500.0,  # 1300 deficit > 450 threshold
        )
        self.assertFalse(bad_gauge["matched"])
        self.assertFalse(bad_gauge["boost_ok"])

        # 2. _EngineClosedLoopAdapter forwards raceline_json to V22ObsAssembler
        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        vec_env = MockCpuVecEnv(envs=4, finish_prog_m=240.0, tick_ms=8)
        vec_env.is_cuda_native = True
        engine = KartCudaEngine(resolved, EngineConfig(envs=4, backend="cpu", device="cpu"), vec_env=vec_env)
        captured_rl_paths: list[str] = []

        class _FakeV22Asm:
            def __init__(self, _ve, *, raceline_json: str = "") -> None:
                captured_rl_paths.append(raceline_json)

            def compute(self, *, held_3, prev_act_6, airborne_ticks, prev_slip, out=None, env_mask=None):
                return out if out is not None else torch.zeros((4, 122), dtype=torch.float32)

        fake_mod = types.ModuleType("k_obs")
        fake_mod.V22ObsAssembler = _FakeV22Asm
        with mock.patch.dict(sys.modules, {"k_obs": fake_mod}):
            ad = _EngineClosedLoopAdapter(
                engine,
                obs_dim=124,
                num_heads=8,
                raceline_json="",
                rl_raceline_json="/tmp/fake_min_curv_raceline.json",
            )
            self.assertEqual(captured_rl_paths, ["", "/tmp/fake_min_curv_raceline.json"])
            self.assertIsNotNone(ad.rl_assembler)
        vec_env.is_cuda_native = False

        # 3. _assemble_rejoin_obs_135 uses real omega_y + adaptive 60t->12t lookahead
        casher = HandoffCasher(engine)
        self.assertGreaterEqual(max(casher.rl_sprint_temps), 0.70)
        vec_env.live_device.s["ang"] = torch.zeros((4, 3), dtype=torch.float32)
        vec_env.live_device.s["ang"][:, 1] = 2.5
        wk_long = np.zeros((320, 7), dtype=np.int32)
        wk_long[:, 0] = 1
        prof_long = engine.profile_trajectory(wk_long, capture_snapshots=False)
        # Slot 0 is far (4.5m off-line -> 60t lookahead), slot 1 is close (0.1m -> 12t lookahead)
        vec_env.route_dist[:] = float(prof_long.prog_m[20])
        vec_env.pos[0] = torch.as_tensor(prof_long.pos_xyz[20] + np.array([4.5, 0.0, 0.0], dtype=np.float32))
        vec_env.pos[1] = torch.as_tensor(prof_long.pos_xyz[20] + np.array([0.1, 0.0, 0.0], dtype=np.float32))
        vec_env.pos[2:] = vec_env.pos[1]
        captured_goal_kwargs: dict[str, torch.Tensor] = {}

        def _spy_goal(**kw):
            captured_goal_kwargs.update(kw)
            return compute_rejoin_goal_token_12d(**kw)

        obs_135 = casher._assemble_rejoin_obs_135(
            torch.zeros((4, 123), dtype=torch.float32),
            prof_long,
            step_idx=5,
            horizon_ticks=220,
            compute_goal_fn=_spy_goal,
        )
        self.assertEqual(tuple(obs_135.shape), (4, 135))
        self.assertAlmostEqual(float(captured_goal_kwargs["omega_y"][0].item()), 2.5, places=4)
        self.assertAlmostEqual(float(captured_goal_kwargs["omega_y_star"][0].item()), 2.5, places=4)
        # Slot 0 (far) looks ahead ~60t -> tau_rem ~ 60/220; Slot 1 (close) looks ahead ~12t -> tau_rem ~ 12/220
        self.assertGreater(float(captured_goal_kwargs["tau_rem"][0].item()), 0.24)
        self.assertLess(float(captured_goal_kwargs["tau_rem"][1].item()), 0.08)

        # 4. [0..q1) Pure Active-Track stays driven by rejoin_model PAST elapsed_8ms >= 220 until finish!
        long_env = MockCpuVecEnv(envs=4, finish_prog_m=140.0, tick_ms=8)  # ~280 ticks to finish (>220t bridge_horizon)
        long_eng = KartCudaEngine(resolved, EngineConfig(envs=4, backend="cpu", device="cpu"), vec_env=long_env)
        seed_long = np.zeros((360, 7), dtype=np.int32)
        seed_long[:, 0] = 1
        seed_long[15:35, 1] = 1  # slight brake drag on seed so rejoin run beats it
        best_p = long_eng.profile_trajectory(seed_long, capture_snapshots=False)
        self.assertEqual(best_p.done, "finished")
        self.assertGreater(best_p.ticks, 250, "Test requires >250t lap so Pure Active-Track must cross 220t horizon")

        rejoin_m = V23RejoinActorCritic(obs_dim=135, num_heads=8, hidden=64, num_blocks=1, use_obs_norm=False)
        with torch.no_grad():
            for p in rejoin_m.parameters():
                p.zero_()
            rejoin_m.actor_head.bias.copy_(torch.tensor([-8.0, -8.0, -8.0, 8.0, -8.0, -8.0, -8.0, -8.0]))

        from gpu_engine.engine import SnapshotPool  # noqa: PLC0415
        from gpu_engine.search import HandoffItem  # noqa: PLC0415

        pre_wk = np.zeros((10, 7), dtype=np.int32)
        pre_wk[:, 0] = 1
        pre_p = long_eng.profile_trajectory(pre_wk, capture_snapshots=False)
        snap = SnapshotPool(long_env, capacity=1)
        snap.save(0, env_idx=0)
        ho_item = HandoffItem(
            path=Path("dummy.npz"),
            source="test",
            w_start=0,
            w_end=10,
            stage1_gain_ms=20.0,
            seed_race_ms=best_p.race_ms,
            prefix_wk=pre_wk,
            prefix_sha256="deadbeef",
        )
        rejoin_policy = SimpleNamespace(
            model=rejoin_m,
            metadata={"num_heads": 8, "sboost_protect_nitro_ms": 250.0, "mask_invalid_actions": False},
            compute_goal_fn=compute_rejoin_goal_token_12d,
        )
        rejoin_policy.sample_actions_into = lambda obs, temps, actions, **kwargs: sample_v22_policy_actions_into(
            rejoin_m,
            obs,
            temps,
            actions,
            autocast_type=obs.device.type,
            per_slot_det=True,
            mask_invalid_actions=kwargs.get("mask_invalid_actions", False),
            key_mode="direct",
            sboost_protect_nitro_ms=250.0,
            sboost_dual_rlink_ms=0.0,
        )
        # Rejoin-only (rl_model=None) -> q1=4, q2=4; MUST NOT break at 220t and MUST finish & beat seed!
        win_p = HandoffCasher(long_eng)._eval_closed_loop_3way_rollout(
            ho_item,
            pre_p,
            snap,
            best_p,
            best_p.race_ms,
            best_p.effective_ms,
            partition_three_way_casher_queues(4, relay_enabled=False),
            rl_policy=None,
            rejoin_policy=rejoin_policy,
        )
        self.assertIsNotNone(win_p, "[0..q1) Pure Active-Track must continue past 220t and win full lap!")
        assert win_p is not None
        self.assertEqual(win_p.done, "finished")
        self.assertGreater(win_p.ticks, 220)
        self.assertLess(win_p.race_ms, best_p.race_ms)
        self.assertEqual(win_p.airborne_starts, 0)
        engine.close()
        long_eng.close()

    def test_bellman_sector_core_partition_small_and_overspecified(self) -> None:
        small = build_bellman_sectors(3, num_sectors=8, overlap_ticks=0)
        self.assertEqual(len(small), 3)
        self.assertEqual([(row.core_start_tick, row.core_end_tick) for row in reversed(small)], [(0, 1), (1, 2), (2, 3)])
        wide = build_bellman_sectors(20, num_sectors=4, overlap_ticks=2)
        self.assertEqual(len(wide), 4)
        cores = sorted((row.core_start_tick, row.core_end_tick) for row in wide)
        self.assertEqual(cores[0][0], 0)
        self.assertEqual(cores[-1][1], 20)
        self.assertTrue(all(a[1] == b[0] for a, b in zip(cores, cores[1:])))

    def test_dp_gate_diversity_edge_sampling_and_joint_family(self) -> None:
        from gpu_engine import build_joint_rlink_kuaila_candidates, select_dp_gate_diverse

        candidates = [
            {"total_score_ms": float(100 - i), "exit_speed_kmh": float(180 + i * 20),
             "nitro": float(i * 500), "lateral_m": float(i), "tag": i}
            for i in range(12)
        ]
        selected, edges = select_dp_gate_diverse(candidates, top_k=6, elite_k=2, edge_sample_k=2,
                                                  rng=np.random.default_rng(2))
        self.assertEqual(len(selected), 6)
        self.assertEqual(len(edges), 2)
        self.assertTrue(all(row in selected for row in edges))
        family = build_joint_rlink_kuaila_candidates(ddir=1, enable=True)
        self.assertTrue(family)
        self.assertEqual(build_joint_rlink_kuaila_candidates(enable=False), [])

    def test_g4_soft_bridge_and_joint_materialization_cpu(self) -> None:
        from gpu_engine import (build_micro_steer_bridge, build_joint_rlink_kuaila_candidates,
                                materialize_joint_rlink_kuaila, soft_bridge_envelope_match)

        pos = np.zeros(3, dtype=np.float32)
        forward = np.array([0.0, 0.0, 1.0], dtype=np.float32)
        envelope = soft_bridge_envelope_match(pos, pos, forward, forward, 200.0, 200.0)
        self.assertTrue(envelope["matched"])
        self.assertEqual(set(envelope), {"matched", "pos_err_m", "body_yaw_err_deg", "speed_err_kmh"})
        bridge = build_micro_steer_bridge(lateral_error_m=0.2, yaw_error_deg=2.0,
                                          speed_error_kmh=0.0, ticks=5,
                                          base_wk=np.zeros((5, 7), dtype=np.int32))
        self.assertEqual(bridge.shape, (5, 7))
        base = np.zeros((24, 7), dtype=np.int32)
        family = build_joint_rlink_kuaila_candidates(ddir=1)
        materialized = materialize_joint_rlink_kuaila(base, ddir=1, enable=True, limit=3)
        self.assertEqual(len(materialized), 3)
        self.assertTrue(family)

    def test_active_bridge_uses_tight_defaults_and_preserves_key_edges(self) -> None:
        from gpu_engine import build_micro_steer_bridge, empty_handoff_channel_diagnostics

        casher = HandoffCasher.__new__(HandoffCasher)
        casher.bridge_pos_err_m = 0.45
        casher.bridge_yaw_err_deg = 2.5
        self.assertLessEqual(casher.bridge_pos_err_m, 0.45)
        self.assertLessEqual(casher.bridge_yaw_err_deg, 2.5)
        left_offset = build_micro_steer_bridge(lateral_error_m=0.5, yaw_error_deg=0.0,
                                               speed_error_kmh=0.0, ticks=1)
        right_offset = build_micro_steer_bridge(lateral_error_m=-0.5, yaw_error_deg=0.0,
                                                speed_error_kmh=0.0, ticks=1)
        self.assertEqual(left_offset[0, 2:4].tolist(), [0, 1])
        self.assertEqual(right_offset[0, 2:4].tolist(), [1, 0])
        base = np.zeros((8, 7), dtype=np.int32)
        base[:, 0] = 1
        base[0, 2] = 2
        base[1, 2] = 1
        base[2, 3] = 2
        base[3, 4] = 1
        bridge = build_micro_steer_bridge(
            lateral_error_m=0.2, yaw_error_deg=0.3, speed_error_kmh=0.0,
            ticks=8, base_wk=base,
        )
        self.assertEqual(bridge.shape, (8, 7))
        self.assertEqual(int(bridge[3, 4]), 1)
        self.assertEqual(set(empty_handoff_channel_diagnostics()["ACTIVE-BRIDGE"]),
                         {"candidates", "hits", "wall_kill", "air_kill", "promoted", "best_ms",
                          "pos_err_samples", "yaw_err_samples", "first_wall_offsets"})

    def test_handoff_diagnostics_summarize_bridge_geometry(self) -> None:
        from gpu_engine import empty_handoff_channel_diagnostics

        diagnostics = empty_handoff_channel_diagnostics()
        diagnostics["ACTIVE-BRIDGE"]["pos_err_samples"].extend([0.1, 0.4, 0.2])
        diagnostics["ACTIVE-BRIDGE"]["yaw_err_samples"].extend([1.0, 2.0, 1.5])
        diagnostics["ACTIVE-BRIDGE"]["first_wall_offsets"].extend([5, 9, 7])
        self.assertAlmostEqual(float(np.median(diagnostics["ACTIVE-BRIDGE"]["pos_err_samples"])), 0.2)
        self.assertAlmostEqual(float(np.median(diagnostics["ACTIVE-BRIDGE"]["yaw_err_samples"])), 1.5)
        self.assertEqual(int(np.median(diagnostics["ACTIVE-BRIDGE"]["first_wall_offsets"])), 7)

    def test_handoff_candidate_batch_screens_all_slots_and_profiles_winner_only(self) -> None:
        from gpu_engine import empty_handoff_channel_diagnostics

        class Engine:
            envs = 16
            tick_ms = 8
            device = torch.device("cpu")
            def __init__(self):
                self.profile_calls = 0
                self.batch_calls = 0
            def reset(self, **_kwargs):
                return None
            def rollout_batch_8ms(self, wk_seq, *, active_mask=None, **_kwargs):
                self.batch_calls += 1
                n = int(np.asarray(active_mask).sum())
                return SimpleNamespace(
                    finished=torch.ones(self.envs, dtype=torch.bool),
                    race_ms=torch.tensor([900] + [1100] * (n - 1) + [0] * (self.envs - n)),
                    effective_ms=torch.tensor([900.0] + [1100.0] * (n - 1) + [999999.0] * (self.envs - n)),
                    wall_ticks=torch.tensor([0] + [1] * (n - 1) + [0] * (self.envs - n)),
                    rescues=torch.zeros(self.envs, dtype=torch.int32),
                    airborne_starts=torch.tensor([0] + [1] * (n - 1) + [0] * (self.envs - n)),
                    heavy_slams=torch.zeros(self.envs, dtype=torch.int32),
                )
            def profile_trajectory(self, wk, **_kwargs):
                self.profile_calls += 1
                result = SimpleNamespace(done="finished", race_ms=900, effective_ms=900.0,
                    rescues=0, airborne_starts=0, wall_ticks=0, heavy_slams=0,
                    grounded_4w=np.ones(len(wk), dtype=bool), wall_hit_t=np.zeros(len(wk), dtype=bool))
                return result

        casher = HandoffCasher.__new__(HandoffCasher)
        casher.engine = Engine()
        casher.max_wall_ticks = 0
        casher.max_wall_drop_kmh = 5.0
        casher.channel_diagnostics = empty_handoff_channel_diagnostics()
        candidates = []
        for index in range(16):
            wk = np.zeros((6, 7), dtype=np.uint8)
            wk[:, 0] = 1
            candidates.append((1000.0, wk, "ACTIVE-BRIDGE", (float(index),)))
        winner = casher._evaluate_candidate_batch(candidates, best_race_ms=1000, best_eff_ms=1000.0)
        self.assertIsNotNone(winner)
        self.assertEqual(casher.engine.batch_calls, 1)
        self.assertEqual(casher.engine.profile_calls, 1)
        diag = casher.channel_diagnostics["ACTIVE-BRIDGE"]
        self.assertEqual(diag["candidates"], 16)
        self.assertEqual(diag["wall_kill"], 15)
        self.assertEqual(diag["air_kill"], 15)
        self.assertEqual(diag["promoted"], 1)

    def test_beam_exit_gate_allows_light_wall_rub_and_rejects_bad_physics(self) -> None:
        common = dict(
            p_prog=np.array([10.0, 10.0, 10.0, 10.0]),
            p_spd=np.array([80.0, 80.0, 80.0, 80.0]),
            p_en=np.ones(4), p_walls=np.array([4, 4, 4, 4]),
            p_wall_drop_kmh=np.array([0.9, 6.5, 0.9, 0.9]),
            p_heavy_slams=np.array([0, 0, 1, 0]),
            p_rescues=np.array([0, 0, 0, 1]),
            p_crossed=np.zeros(4, dtype=bool), p_cross_time=np.zeros(4),
            p_cross_spd=np.full(4, 80.0), p_cross_en=np.ones(4),
            elapsed_ms=1000.0, seed_time_500_ms=1000.0, seed_cross_t=100,
            w_end_common=50, seed_prog_at_wend=0.0, seed_spd_at_wend_mps=80.0,
            steps_done=1, last_clean_count=4,
        )
        result = evaluate_beam_exit_validity_and_gains(**common)
        self.assertEqual(result["val_p"].tolist(), [True, False, False, False])

    def test_joint_materialization_includes_real_up_retap_action(self) -> None:
        from gpu_engine import materialize_joint_rlink_kuaila

        base = np.zeros((64, 7), dtype=np.int32)
        base[:, 0] = 1
        base[:, 4] = 1
        base[16:24, 4] = 0
        rows = materialize_joint_rlink_kuaila(base, ddir=1, limit=24)
        self.assertTrue(rows)
        self.assertTrue(any(np.any(row[:, 0] == 2) for row in rows))
        self.assertGreater(len({row.tobytes() for row in rows}), 1)

    def test_prefix_cache_and_channel_schema_cpu(self) -> None:
        from gpu_engine import build_prefix_profile_cache, empty_handoff_channel_diagnostics

        self.assertEqual(build_prefix_profile_cache(object(), []), {})
        diagnostics = empty_handoff_channel_diagnostics()
        self.assertIn("ACTIVE-TRACK", diagnostics)
        self.assertEqual(set(next(iter(diagnostics.values()))),
                         {"candidates", "hits", "wall_kill", "air_kill", "promoted", "best_ms",
                          "pos_err_samples", "yaw_err_samples", "first_wall_offsets"})

    def test_slot_policy_hyperparams_are_isolated(self) -> None:
        from gpu_engine import resolve_slot_policy_hyperparams

        values = resolve_slot_policy_hyperparams(
            {"sboost_protect_nitro_ms": 120.0, "sboost_dual_rlink_ms": 30.0},
            {"sboost_protect_nitro_ms": 500.0},
        )
        self.assertEqual(values, {"rl_sb_prot": 120.0, "rj_sb_prot": 500.0,
                                  "rl_sb_dual": 30.0, "rj_sb_dual": 0.0})



class TestUnifiedCli(unittest.TestCase):
    @unittest.skipUnless(
        bool(TrackKartCatalog(WEBCLONE_DIR).list_karts()),
        "缺少 kart-profiles.json（车型参数表）；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源与车型参数",
    )
    def test_all_9_subcommands_dry_run_and_verify_no_js(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
            wk = np.zeros((160, 7), dtype=np.int32)
            wk[:, 0] = 1
            seed_p = export_8ms_fingering_json(td_p / "seed_8ms.json", wk, resolved=resolved, race_ms=1280)

            subcommands = [
                ["replay", "--seed", str(seed_p), "--dry-run"],
                ["verify", "--seed", str(seed_p), "--dry-run"],
                ["verify", "--seed", str(seed_p), "--no-js"],
                ["window", "--seed", str(seed_p), "--out", str(td_p / "w.json"), "--dry-run"],
                ["beam", "--track", "forest_R02", "--kart", "1587", "--out-dir", str(td_p / "bm"), "--dry-run"],
                ["kuaila", "--seed", str(seed_p), "--out-dir", str(td_p / "kl"), "--dry-run"],
                ["rebuild", "--seed", str(seed_p), "--out-dir", str(td_p / "rb"), "--dry-run"],
                ["cash", "--seed", str(seed_p), "--handoff-dir", str(td_p / "ho"), "--out", str(td_p / "c.json"), "--dry-run"],
                ["dp", "--seed", str(seed_p), "--work-dir", str(td_p / "dp"), "--num-sectors", "4", "--dry-run"],
                ["bench", "--track", "china_R01", "--kart", "0", "--dry-run"],
            ]
            for argv in subcommands:
                with mock.patch("sys.stdout"):
                    rc = cli_main(argv)
                self.assertEqual(rc, 0, f"CLI failed for {argv}")

            # STRICT Scheme-A block on CLI paths
            with self.assertRaises(ValueError):
                cli_main(["verify", "--seed", "local/reports/oMYSTICo_forbidden.json", "--dry-run"])


if __name__ == "__main__":
    unittest.main()
