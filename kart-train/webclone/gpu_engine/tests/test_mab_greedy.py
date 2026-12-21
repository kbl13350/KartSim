"""Pure CPU regression tests for greedy segment search."""
from __future__ import annotations
import json, re, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import numpy as np
import torch
WEBCLONE_DIR = Path(__file__).resolve().parents[2]
if str(WEBCLONE_DIR) not in sys.path: sys.path.insert(0, str(WEBCLONE_DIR))
import gpu_engine
from gpu_engine import (BleedingSegment, MultiArmedBanditScheduler, OPERATOR_NAMES,
                        discover_bleeding_segments, generate_apex_rebuild,
                        generate_key_edge_mutate, generate_kuaila_rdown,
                        generate_rlink_chain, segment_resources_admissible)
from gpu_engine.mab_greedy import generate_drag_boost_chain, light_wall_admissible
from gpu_engine.mab_greedy import _grounded_candidates, _surgical_candidate_mask
from gpu_engine.cli import main as cli_main
from gpu_engine import TrackKartCatalog

_HAS_KART_PROFILES = bool(TrackKartCatalog(WEBCLONE_DIR).list_karts())
_SKIP_NO_KART_PROFILES = (
    "缺少 kart-profiles.json（车型参数表）；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源与车型参数"
)


def make_profile(wk, race_ms=1000):
    from gpu_engine import TrajectoryProfile
    n=len(wk); t=np.arange(n,dtype=np.float32); omega=np.zeros(n,dtype=np.float32)
    omega[n//3:max(n//3+1,n//2)]=.3
    speed=np.full(n,220,dtype=np.float32); speed[n//3:max(n//3+1,n//2)]-=35
    return TrajectoryProfile(wk=np.asarray(wk,dtype=np.int32),ticks=n,tick_ms=8,done="finished",
        race_ms=race_ms,effective_ms=float(race_ms),prog_m=t*2,
        pos_xyz=np.stack((t*.1,np.zeros(n),np.zeros(n)),axis=1),
        forward_xyz=np.tile([[0.,0.,1.]],(n,1)),right_xyz=np.tile([[1.,0.,0.]],(n,1)),vel_xyz=np.zeros((n,3)),
        speed_kmh=speed,body_yaw_rad=np.cumsum(omega),slip_rad=np.where(omega!=0,.2,0),
        grounded_4w=np.ones(n,dtype=bool),physics_state=np.zeros(n,dtype=np.int32),
        boost_rem_ms=np.zeros(n),b44=np.zeros(n),b50_pre=np.zeros(n),dual_state=np.zeros(n,dtype=np.int32),
        drift_gauge=np.full(n,1000,dtype=np.float32),nitro_count=np.full(n,3,dtype=np.int32),
        exceed_gauge=np.zeros(n),wall_hit_t=np.zeros(n,dtype=bool),wall_ticks=0,heavy_slams=0,
        max_wall_drop=0.,min_spd_after_launch=0.,rescues=0,airborne_starts=0,ps2_ticks=0,dual_ticks=0,
        rdown_ticks=0,omega_y=omega)

def seg(name="corner", start=0, end=24, score=10):
    return BleedingSegment(name,start,end,"corner",1,8,20,200,1,.2,score)

class TestMabGreedy(unittest.TestCase):
    def test_each_operator_receives_evolving_iteration_seed(self):
        from gpu_engine import GreedySegmentOptimizer
        from gpu_engine.mab_greedy import BanditArm

        opt = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        opt.config = SimpleNamespace(seed=13, inventory=0)
        opt.engine = SimpleNamespace(envs=4)
        opt.best_prof = object()
        opt.raceline = None
        opt.scheduler = SimpleNamespace(iteration=5)
        cases = (
            ("key_edge_mutate", "generate_key_edge_mutate"),
            ("kuaila_rdown", "generate_kuaila_rdown"),
            ("rlink_chain", "generate_rlink_chain"),
            ("drag_boost_chain", "generate_drag_boost_chain"),
            ("apex_rebuild", "generate_apex_rebuild"),
        )
        for operator, function_name in cases:
            opt.scheduler.iteration = 5
            seen = []

            def make_batch(*_args, seed=0, **_kwargs):
                seen.append(int(seed))
                return np.full((1, 1, 7), int(seed) % 251, dtype=np.uint8)

            arm = BanditArm("segment", operator, pulls=3)
            with mock.patch(f"gpu_engine.mab_greedy.{function_name}", side_effect=make_batch):
                first = opt._generate(arm, seg())
                opt.scheduler.iteration += 1
                arm.pulls += 1
                second = opt._generate(arm, seg())
            self.assertNotEqual(seen[0], seen[1], operator)
            self.assertFalse(np.array_equal(first, second), operator)
            self.assertEqual(seen[0], 13 * 10007 + 5 * 131 + 3 * 17)

    def test_real_operator_batches_change_across_consecutive_pulls(self):
        wk = np.zeros((120, 7), dtype=np.int32)
        wk[:, 0] = 1
        profile = make_profile(wk)
        profile.physics_state[20:100] = 2
        profile.speed_kmh[20:100] = 320.0
        profile.slip_rad[20:100] = 0.45
        profile.b50_pre[24:100:17] = 1.0
        section = seg("seeded", 0, 120)
        generators = (
            lambda seed: generate_key_edge_mutate(profile, section, count=24, seed=seed),
            lambda seed: generate_kuaila_rdown(profile, section, count=24, seed=seed),
            lambda seed: generate_rlink_chain(profile, section, count=24, inventory=0, seed=seed),
            lambda seed: generate_drag_boost_chain(profile, section, count=24, seed=seed),
            lambda seed: generate_apex_rebuild(profile, section, count=24, seed=seed),
        )
        for generate in generators:
            before = generate(1001)
            after = generate(1149)
            self.assertFalse(np.array_equal(before, after))

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_real_profile_snapshot_contract_and_tensor_bank_restore_dispatch(self):
        from gpu_engine import EngineConfig, KartCudaEngine, SnapshotPool, resolve_track_and_kart
        from gpu_engine import GreedySegmentOptimizer
        from gpu_engine.tests.test_track_kart_and_engine import MockCpuVecEnv

        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        vec_env = MockCpuVecEnv(envs=2, finish_prog_m=40.0, tick_ms=8)
        engine = KartCudaEngine(resolved, EngineConfig(envs=2, backend="cpu", device="cpu"), vec_env=vec_env)
        wk = np.zeros((120, 7), dtype=np.int32)
        wk[:, 0] = 1
        try:
            prof = engine.profile_trajectory(wk, snapshot_stride=8, capture_snapshots=True)
            self.assertIn(0, prof.snap_tick_to_row)
            self.assertIsInstance(prof.snaps_bank, (torch.Tensor, SnapshotPool))
            self.assertIsInstance(engine.snapshots, SnapshotPool)
            optimizer = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
            optimizer.engine = engine
            optimizer.best_wk = wk
            optimizer.best_prof = prof
            row = prof.snap_tick_to_row[0]
            optimizer._restore_profile_snapshot(0)
            self.assertEqual(engine.vec_env.steps.tolist(), [0, 0])

            # Tensor banks returned by an orchestrated/flat profile use the
            # engine's real snapshot restoration routes, never Tensor.restore.
            tensor_bank = torch.zeros((3, 4), dtype=torch.int32)
            calls = []
            optimizer.engine.snapshots = SimpleNamespace(uses_flat_bank=True)
            optimizer.engine.orchestrator = None
            optimizer.engine.vec_env.restore_from_bank = lambda bank, **kw: calls.append((bank, kw))
            optimizer.best_prof.snaps_bank = tensor_bank
            optimizer.best_prof.snap_tick_to_row = {0: 2}
            optimizer._restore_profile_snapshot(0)
            self.assertIs(calls[0][0], tensor_bank)
            self.assertTrue(torch.equal(calls[0][1]["src_indices"], torch.tensor([2, 2])))
            self.assertTrue(torch.equal(calls[0][1]["dst_indices"], torch.tensor([0, 1])))
        finally:
            engine.close()

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_restore_uses_nearest_prior_snapshot_and_replays_only_delta(self):
        from gpu_engine import EngineConfig, KartCudaEngine, GreedySegmentOptimizer, resolve_track_and_kart
        from gpu_engine.tests.test_track_kart_and_engine import MockCpuVecEnv

        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        engine = KartCudaEngine(
            resolved, EngineConfig(envs=2, backend="cpu", device="cpu"),
            vec_env=MockCpuVecEnv(envs=2, finish_prog_m=40.0, tick_ms=8),
        )
        try:
            wk = np.zeros((120, 7), dtype=np.int32); wk[:, 0] = 1
            profile = engine.profile_trajectory(wk, snapshot_stride=16, capture_snapshots=True)
            target_tick = 35
            self.assertIsNone(profile.snap_tick_to_row.get(target_tick))
            optimizer = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
            optimizer.engine = engine; optimizer.best_wk = wk; optimizer.best_prof = profile
            rollout = engine.rollout_batch_8ms
            calls = []
            def record_rollout(batch, **kwargs):
                calls.append((batch.shape[0], kwargs.get("start_tick")))
                return rollout(batch, **kwargs)
            engine.rollout_batch_8ms = record_rollout
            optimizer._restore_profile_snapshot(target_tick)
            nearest_tick = max(tick for tick in profile.snap_tick_to_row if tick <= target_tick)
            self.assertEqual(nearest_tick, 32)
            self.assertEqual(calls, [(target_tick - nearest_tick, nearest_tick)])
            self.assertLess(calls[0][0], 16)
            self.assertEqual(engine.vec_env.steps.tolist(), [target_tick, target_tick])
        finally:
            engine.close()

    def test_package_exports_and_resource_gate(self):
        self.assertEqual(len(gpu_engine.__all__),len(set(gpu_engine.__all__)))
        for key in gpu_engine.__all__: self.assertTrue(hasattr(gpu_engine,key),key)
        self.assertEqual(segment_resources_admissible(torch.tensor([2,1]),torch.tensor([800,800]),2,1000).tolist(),[True,False])

    def test_profile_discovery_corner_straight_fallback_and_raceline(self):
        wk=np.zeros((240,7),dtype=np.int32); wk[:,0]=1; prof=make_profile(wk)
        rows=discover_bleeding_segments(prof,min_segment_ticks=12,max_segment_ticks=80)
        self.assertTrue(rows); self.assertTrue(all(x.end_tick<=len(wk) for x in rows))
        line=SimpleNamespace(pos_xz=np.zeros((12,2),dtype=np.float32),kappa=np.linspace(0,.1,12))
        self.assertTrue(discover_bleeding_segments(prof,raceline=line,min_segment_ticks=12,max_segment_ticks=80))
        prof.omega_y[:]=0; prof.slip_rad[:]=0; prof.speed_kmh[:]=200
        prof.nitro_count[:]=3; prof.drift_gauge[:]=1000
        fallback=discover_bleeding_segments(prof,min_segment_ticks=20,max_segment_ticks=60)
        self.assertTrue(fallback); self.assertTrue(all(x.kind=="straight" for x in fallback))

    def test_bandit_prior_cooldown_rewards_ranking_thompson_and_json_state(self):
        s=MultiArmedBanditScheduler([seg(),seg("low",score=1)],seed=7)
        arm,_=s.select(); self.assertEqual(arm.segment_id,"corner")
        s.record(arm,0); self.assertEqual(arm.zero_gain_streak,1)
        s.select(); s.record(arm,0); self.assertEqual(arm.zero_gain_streak,2)
        r=MultiArmedBanditScheduler([seg()],seed=3); target=next(a for a in r.arms if a.operator=="key_edge_mutate")
        for _ in range(180):
            chosen,_=r.select(); r.record(chosen,12 if chosen is target else 0)
        self.assertGreaterEqual(target.pulls/180,.8)
        self.assertEqual(r.operator_contribution_ranking()[0]["operator"],target.operator)
        th=MultiArmedBanditScheduler([seg()],use_thompson=True,seed=2); th.select(); th.record(th.arms[0],9); th.best_race_ms=900
        payload=json.dumps(th.to_dict())
        restored=MultiArmedBanditScheduler.from_dict(json.loads(payload))
        self.assertEqual((restored.iteration,restored.best_race_ms),(th.iteration,900))
        self.assertEqual([vars(a) for a in restored.arms],[vars(a) for a in th.arms])
        late = MultiArmedBanditScheduler(
            [seg("early", 0, 20), seg("late", 80, 100)], total_ticks=100, seed=9,
        )
        selected, _ = late.select()
        self.assertEqual(selected.segment_id, "late")

    def test_operator_batches_are_diverse_and_grounded(self):
        wk=np.zeros((40,7),dtype=np.int32); wk[:,0]=1; prof=make_profile(wk); prof.grounded_4w[5]=False
        section=seg("mix",0,24)
        generators=[lambda:generate_key_edge_mutate(prof,section,count=6,seed=2),
                    lambda:generate_kuaila_rdown(prof,section,count=6),
                    lambda:generate_rlink_chain(prof,section,count=6,inventory=0),
                    lambda:generate_apex_rebuild(prof,section,count=6)]
        from gpu_engine import compute_airborne_boost_starts_np
        for fn in generators:
            rows=fn(); self.assertLessEqual(rows.shape[0],6); self.assertEqual(rows.shape[1:],(24,7)); self.assertEqual(rows.dtype,np.uint8)
            self.assertGreater(rows.shape[0],0)
            self.assertGreater(len({x.tobytes() for x in rows}),1)
            for row in rows: self.assertEqual(compute_airborne_boost_starts_np(row,prof.grounded_4w[:24]),0)

    def test_only_key_edge_operator_keeps_a_small_surgical_quota(self):
        wk = np.zeros((96, 7), dtype=np.int32); wk[:, 0] = 1
        profile = make_profile(wk)
        section = seg("surgical", 0, 64)
        generators = (
            (lambda: generate_key_edge_mutate(profile, section, count=40, seed=5), 2),
            (lambda: generate_kuaila_rdown(profile, section, count=40), 0),
            (lambda: generate_rlink_chain(profile, section, count=40), 0),
            (lambda: generate_drag_boost_chain(profile, section, count=40), 0),
        )
        for generate, expected_quota in generators:
            observed = []
            with mock.patch(
                "gpu_engine.mab_greedy._single_edge_mutations",
                side_effect=lambda _base, _prev, *, quota, **_kwargs: (observed.append(quota) or []),
            ):
                rows = generate()
            self.assertGreater(len(rows), 0)
            self.assertEqual(observed, [expected_quota])

    def test_full_batch_direct_quota_prioritizes_surgical_candidates(self):
        from gpu_engine import GreedySegmentOptimizer

        base = np.zeros((110, 7), dtype=np.uint8); base[:, 0] = 1
        candidates = np.broadcast_to(base, (2048, *base.shape)).copy()
        candidates[:1536, 2:4] = 1
        candidates[:1536, 4] = 1
        pulse_values = ((1, 1), (2, 1), (3, 1), (5, 1), (5, 3))
        for index in range(1536, 2048):
            tick, variant = divmod(index - 1536, len(pulse_values))
            col, value = pulse_values[variant]
            candidates[index, tick, col] = value
        ranked, surgical_quota = GreedySegmentOptimizer._direct_mutation_order(
            candidates, list(range(2048)), base, envs=2048,
        )
        self.assertEqual(len(ranked), 1024)
        self.assertEqual(surgical_quota, 103)
        self.assertTrue(all(_surgical_candidate_mask(candidates[[index]], base)[0] for index in ranked[:103]))
        self.assertGreaterEqual(len(set(ranked[:103])), 103)

        profile = make_profile(base)
        optimizer = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        optimizer.best_wk = base.astype(np.int32)
        optimizer.best_prof = profile
        optimizer.engine = SimpleNamespace(envs=2048, vec_env=SimpleNamespace(live_device=None))
        optimizer.config = SimpleNamespace(top_k=8)
        section = seg("direct", 0, len(base))
        direct_rows = candidates[ranked[:103]]
        telem = SimpleNamespace(
            prog_m=torch.full((2048,), float(profile.prog_m[-1])),
        )
        proposals, hits = optimizer._phase_shift_candidates(
            direct_rows, section, telem,
            candidate_indices=ranked[:103], offsets=(0,), bridge_ticks_set=(),
            proposal_limit=104,
        )
        batch, real, _active = optimizer._prepare_suffix_batch(
            proposals, base, start_tick=0, envs=2048,
        )
        self.assertEqual(len(real), 104)
        self.assertEqual(hits, 103)
        actual_direct = batch[:len(base), 1:104, :].transpose(1, 0, 2)
        np.testing.assert_array_equal(actual_direct[:, :len(base), :], direct_rows)

    def test_vectorized_grounded_candidates_match_scalar_reference_and_scale(self):
        from gpu_engine import apply_grounded_4w_gate, apply_repeat_down_latch, sanitize_want_keys_sub

        rng = np.random.default_rng(37)
        base = np.zeros((80, 7), dtype=np.int32)
        base[:, 0] = 1
        profile = make_profile(base)
        profile.wk[:, 0] = rng.integers(0, 2, size=len(base))
        profile.wk[:, 2:4] = rng.integers(0, 3, size=(len(base), 2))
        profile.wk[:, 4] = rng.integers(0, 2, size=len(base))
        profile.wk[:, 5:7] = rng.integers(0, 4, size=(len(base), 2))
        profile.grounded_4w[:] = rng.random(len(base)) > 0.2
        profile.slip_rad[:] = rng.uniform(-0.5, 0.5, size=len(base))
        start = 13
        rows = rng.integers(0, 5, size=(23, 31, 7), dtype=np.int32)
        expected = rows.copy()
        initial = profile.wk[start - 1].copy()
        for batch_index in range(len(rows)):
            held = initial.copy()
            for tick in range(rows.shape[1]):
                action = torch.as_tensor(expected[batch_index, tick:tick + 1], dtype=torch.int32)
                held_tensor = torch.as_tensor(held.reshape(1, 7), dtype=torch.int32)
                drift_tick = bool(abs(profile.slip_rad[start + tick]) > 0.12)
                action = apply_repeat_down_latch(action, held_tensor, torch.tensor([drift_tick]))
                action = apply_grounded_4w_gate(
                    action, torch.tensor([profile.grounded_4w[start + tick]]),
                    prev_held_7=held_tensor,
                )
                expected[batch_index, tick] = sanitize_want_keys_sub(
                    action.numpy(), prev_row=held,
                )[0]
                held = expected[batch_index, tick].copy()
        actual = _grounded_candidates(rows, profile, start).astype(np.int32)
        np.testing.assert_array_equal(actual, expected)

        large = np.zeros((2048, 200, 7), dtype=np.int32)
        large[:, :, 0] = 1
        before = torch.get_num_threads()
        try:
            torch.set_num_threads(1)
            started = __import__("time").perf_counter()
            result = _grounded_candidates(large, profile, 0)
            elapsed = __import__("time").perf_counter() - started
        finally:
            torch.set_num_threads(before)
        self.assertEqual(result.shape, (2048, 200, 7))
        self.assertLess(elapsed, 0.5, f"vectorized batch took {elapsed:.3f}s")

    def test_clean_gate_rejects_all_triple_faults_and_non_improving(self):
        from gpu_engine import GreedySegmentOptimizer
        wk=np.ones((8,7),dtype=np.int32); opt=GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        opt.best_race_ms=100; opt.config=SimpleNamespace(snapshot_stride=0)
        clean=make_profile(wk,90); opt.engine=SimpleNamespace(profile_trajectory=lambda *_a,**_k:clean)
        self.assertTrue(opt._clean_candidate(wk)[0])
        for key in ("heavy_slams", "airborne_starts", "rescues"):
            bad=make_profile(wk,90); setattr(bad,key,1); opt.engine.profile_trajectory=lambda *_a,_p=bad,**_k:_p
            self.assertFalse(opt._clean_candidate(wk)[0])
        same=make_profile(wk,100); opt.engine.profile_trajectory=lambda *_a,**_k:same
        self.assertFalse(opt._clean_candidate(wk)[0])

    def test_light_wall_gate_accepts_only_bounded_non_heavy_rubs(self):
        profile = make_profile(np.ones((8, 7), dtype=np.int32))
        profile.wall_ticks = 4
        profile.max_wall_drop = 1.3
        self.assertTrue(light_wall_admissible(profile, max_wall_ticks=24, max_wall_drop_kmh=5.0))
        for key, value in (("max_wall_drop", 25.0), ("heavy_slams", 1), ("airborne_starts", 1), ("rescues", 1), ("wall_ticks", 25)):
            candidate = make_profile(profile.wk)
            candidate.wall_ticks = profile.wall_ticks
            candidate.max_wall_drop = profile.max_wall_drop
            setattr(candidate, key, value)
            self.assertFalse(light_wall_admissible(candidate), key)

    def test_candidate_exit_progress_drives_deduplicated_phase_splices(self):
        from gpu_engine import GreedySegmentOptimizer
        wk = np.zeros((100, 7), dtype=np.int32); wk[:, 0] = 1
        profile = make_profile(wk)
        optimizer = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        optimizer.best_wk = wk; optimizer.best_prof = profile
        optimizer.engine = SimpleNamespace(vec_env=SimpleNamespace(live_device=None))
        rows = np.stack((wk[:20], wk[:20].copy()))
        rows[0, 2, 1] = 1
        rows[1, 3, 1] = 1
        telem = SimpleNamespace(prog_m=torch.tensor([70.0, 30.0]), body_yaw_rad=torch.zeros(2))
        proposals, _ = optimizer._phase_shift_candidates(rows, seg("phase", 0, 20), telem)
        self.assertGreater(len(proposals), 1)
        # The two candidate progress values map to distinct reference phases.
        first_len = len(proposals[0])
        self.assertNotEqual(proposals[0].tobytes(), wk.tobytes())
        references = {int(np.searchsorted(np.maximum.accumulate(profile.prog_m), p, side="left")) for p in (70.0, 30.0)}
        self.assertEqual(len(references), 2)
        signatures = [row.tobytes() for row in proposals]
        self.assertEqual(len(signatures), len(set(signatures)))
        self.assertNotIn(wk.tobytes(), signatures)

    def test_long_suffix_ranking_penalizes_off_manifold_exits(self):
        from gpu_engine import GreedySegmentOptimizer
        wk = np.zeros((100, 7), dtype=np.int32); wk[:, 0] = 1
        profile = make_profile(wk)
        positions = torch.tensor([[2.0, 0.0, 0.0], [5.0, 0.0, 0.0]])
        optimizer = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        optimizer.best_prof = profile
        optimizer.engine = SimpleNamespace(
            vec_env=SimpleNamespace(live_device=SimpleNamespace(s={"pos": positions})),
        )
        telemetry = SimpleNamespace(
            prog_m=torch.tensor([40.0, 40.0]),
            body_yaw_rad=torch.tensor([0.0, 1.0]),
            race_ms=torch.tensor([1000, 1000]),
        )
        penalty = optimizer._manifold_proximity_penalty(telemetry)
        self.assertAlmostEqual(float(penalty[0]), 0.0, places=6)
        self.assertGreater(float(penalty[1]), 2.0)
        base_score = torch.tensor([40.0, 48.0])
        adjusted_score = base_score - penalty
        self.assertLess(float(adjusted_score[1]), float(adjusted_score[0]))

    def test_suffix_batch_uses_margin_masks_padding_and_counts_real_proposals(self):
        from gpu_engine import GreedySegmentOptimizer
        base = np.ones((50, 7), dtype=np.uint8)
        proposal = base.copy(); proposal[4, 1] = 1
        batch, real, active = GreedySegmentOptimizer._prepare_suffix_batch(
            [proposal], base, start_tick=10, envs=4,
        )
        self.assertEqual(batch.shape[0], len(proposal) + 256)
        self.assertEqual(batch.shape[1], 4)
        self.assertEqual(len(real), 1)
        self.assertEqual(active.tolist(), [True, False, False, False])
        # Tail action remains held-UP and the tail has the exact finish margin.
        np.testing.assert_array_equal(batch[-256:, 0], np.tile([1, 0, 0, 0, 0, 0, 0], (256, 1)))

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_incumbent_control_restores_at_segment_tick_and_finishes_cleanly(self):
        from gpu_engine import EngineConfig, KartCudaEngine, GreedySegmentOptimizer, resolve_track_and_kart
        from gpu_engine.tests.test_track_kart_and_engine import MockCpuVecEnv

        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        engine = KartCudaEngine(
            resolved, EngineConfig(envs=2, backend="cpu", device="cpu"),
            vec_env=MockCpuVecEnv(envs=2, finish_prog_m=40.0, tick_ms=8),
        )
        try:
            wk = np.zeros((120, 7), dtype=np.int32)
            wk[:, 0] = 1
            profile = engine.profile_trajectory(wk, snapshot_stride=1, capture_snapshots=True)
            section = seg("control", 24, 40)
            optimizer = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
            optimizer.engine = engine
            optimizer.config = gpu_engine.MabGreedyConfig(work_dir=Path("control-work"), top_k=2)
            optimizer.best_wk = wk
            optimizer.best_prof = profile
            candidates, hits = optimizer._phase_shift_candidates(
                wk[section.start_tick:section.end_tick][None], section,
                SimpleNamespace(prog_m=torch.tensor([profile.prog_m[section.end_tick - 1]])),
            )
            self.assertGreaterEqual(hits, 0)
            self.assertLessEqual(hits, len(candidates))
            np.testing.assert_array_equal(candidates[0], wk[section.start_tick:])
            batch, real, active = optimizer._prepare_suffix_batch(
                candidates, wk, start_tick=section.start_tick, envs=engine.envs,
            )
            optimizer._restore_profile_snapshot(section.start_tick)
            result = engine.rollout_batch_8ms(batch, active_mask=active, start_tick=section.start_tick)
            self.assertTrue(bool(result.finished[0]))
            self.assertEqual(int(result.wall_ticks[0]), 0)
            self.assertEqual(int(result.airborne_starts[0]), 0)
            self.assertEqual(int(result.rescues[0]), 0)
            self.assertEqual(int(result.race_ms[0]), profile.race_ms)
        finally:
            engine.close()

    def test_phase_splicing_never_sanitizes_the_full_lap_prefix(self):
        from gpu_engine import GreedySegmentOptimizer
        from gpu_engine.mab_greedy import sanitize_want_keys_sub

        wk = np.zeros((10000, 7), dtype=np.int32); wk[:, 0] = 1
        profile = make_profile(wk)
        optimizer = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        optimizer.best_wk = wk
        optimizer.best_prof = profile
        optimizer.engine = SimpleNamespace(envs=2048, vec_env=SimpleNamespace(live_device=None))
        optimizer.config = SimpleNamespace(top_k=2)
        section = seg("large", 4000, 4200)
        candidates = np.stack((wk[4000:4200].copy(), wk[4000:4200].copy()))
        candidates[0, 20, 1] = 1
        candidates[1, 30, 1] = 1
        telem = SimpleNamespace(prog_m=torch.tensor([profile.prog_m[4199], profile.prog_m[4199]]))
        touched = []
        def record_sanitize(actions, *args, **kwargs):
            touched.append(len(actions))
            return sanitize_want_keys_sub(actions, *args, **kwargs)
        with mock.patch("gpu_engine.mab_greedy.sanitize_want_keys_sub", side_effect=record_sanitize):
            proposals, hits = optimizer._phase_shift_candidates(candidates, section, telem)
        self.assertGreater(len(proposals), 1)
        self.assertLessEqual(hits, len(proposals))
        self.assertLessEqual(max(touched), section.end_tick - section.start_tick)
        self.assertLessEqual(sum(touched), 2 * (section.end_tick - section.start_tick) + 2 * 20)
        self.assertTrue(all(len(row) < len(wk) for row in proposals))

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_top_k_fallback_promotes_second_ranked_after_first_profile_rejects(self):
        from gpu_engine import GreedySegmentOptimizer

        class Engine:
            envs = 4
            device = "cpu"
            vec_env = SimpleNamespace(live_device=None)
            def __init__(self):
                self.resolved = gpu_engine.resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
                self.calls = 0
            def reset(self, **_kwargs):
                return None
            def rollout_batch_8ms(self, batch, **_kwargs):
                self.calls += 1
                if self.calls == 1:
                    return SimpleNamespace(
                        prog_m=torch.tensor([10.0, 11.0, 12.0, 0.0]),
                        speed_kmh=torch.full((4,), 200.0), race_ms=torch.full((4,), 1000),
                        nitro_count=torch.full((4,), 3), drift_gauge=torch.full((4,), 1000.0),
                        wall_ticks=torch.zeros(4, dtype=torch.int32), heavy_slams=torch.zeros(4, dtype=torch.int32),
                        max_wall_drop_kmh=torch.zeros(4), rescues=torch.zeros(4, dtype=torch.int32),
                        airborne_starts=torch.zeros(4, dtype=torch.int32),
                    )
                return SimpleNamespace(
                    finished=torch.tensor([True, False, True, True]),
                    wall_ticks=torch.tensor([0, 30, 0, 0], dtype=torch.int32),
                    heavy_slams=torch.zeros(4, dtype=torch.int32), max_wall_drop_kmh=torch.zeros(4),
                    rescues=torch.tensor([0, 1, 0, 0], dtype=torch.int32),
                    airborne_starts=torch.tensor([0, 1, 0, 0], dtype=torch.int32),
                    race_ms=torch.tensor([1000, 900, 800, 810]), effective_ms=torch.tensor([1000., 900., 800., 810.]),
                )

        wk = np.zeros((32, 7), dtype=np.int32); wk[:, 0] = 1
        best = make_profile(wk, 1000); best.snap_tick_to_row = {}; best.effective_ms = 1000.0
        section = seg("fallback", 0, 6)
        engine = Engine()
        optimizer = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        optimizer.engine = engine
        optimizer.config = gpu_engine.MabGreedyConfig(work_dir=Path("fallback-work"), top_k=2)
        optimizer.best_wk = wk.copy(); optimizer.best_prof = best; optimizer.best_race_ms = 1000
        optimizer.snapshot_pool = None; optimizer.prefix_profile_cache = {}
        optimizer.segments = [section]
        optimizer.scheduler = MultiArmedBanditScheduler([section], seed=1)
        optimizer.scheduler.select = lambda: (optimizer.scheduler.arms[0], 1.0)
        candidates = np.zeros((2, 6, 7), dtype=np.uint8)
        candidates[0, 1, 1] = 1
        candidates[1, 2, 1] = 1
        optimizer._generate = lambda *_args: candidates
        failed = make_profile(wk, 1000)
        passed = make_profile(wk, 900)
        optimizer._clean_candidate = mock.Mock(side_effect=[(False, failed), (True, passed)])
        stream = mock.MagicMock()
        stream.__enter__.return_value = stream
        stream.__exit__.return_value = False
        with mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "open", return_value=stream), \
             mock.patch.object(optimizer, "_export_pb"), \
             mock.patch("gpu_engine.search.build_prefix_profile_cache", return_value={}):
            record = optimizer.run_iteration()
        self.assertEqual(optimizer._clean_candidate.call_count, 2)
        self.assertEqual(optimizer.best_race_ms, 900)
        self.assertEqual(record["rejections"]["profile_reject"], 1)
        self.assertEqual(record["rejections"]["promoted"], 1)
        self.assertEqual(record["rejections"]["wall_kill"], 1)
        self.assertEqual(record["rejections"]["air_kill"], 1)
        self.assertEqual(record["rejections"]["rescue_kill"], 1)
        self.assertEqual(record["dnf"], 1)
        self.assertEqual(record["rejections"]["slower"], 1)
        self.assertTrue(record["incumbent_control"]["finished"])
        self.assertEqual(record["incumbent_control"]["race_ms"], 1000)
        self.assertEqual(record["proposals"], record["candidates_evaluated"])
        self.assertLessEqual(record["soft_bridge_hits"], record["proposals"])
        self.assertEqual(sum(record["proposal_outcomes"].values()), record["proposals"])
        timing_keys = {"restore1_s", "segment_s", "splice_s", "restore2_s", "full_s", "verify_s"}
        self.assertTrue(timing_keys.issubset(record["timing_s"]))
        self.assertTrue(all(np.isfinite(value) and value >= 0 for value in record["timing_s"].values()))
        self.assertIn("backend_orchestrator", record)

    def test_stateful_grounded_candidates_preserve_interior_repeat_down_and_held_nitro(self):
        from gpu_engine.mab_greedy import _grounded_candidates
        wk = np.zeros((10, 7), dtype=np.int32); wk[:, 0] = 1; wk[:, 5] = 1
        profile = make_profile(wk)
        profile.wk[3, 2] = 1; profile.wk[3, 4] = 1
        profile.grounded_4w[4] = False
        profile.slip_rad[1:8] = 0.4
        rows = np.zeros((1, 6, 7), dtype=np.int32); rows[:, :, 0] = 1; rows[:, :, 5] = 1
        rows[0, 1, 2:4] = 1
        rows[0, 2, 2:4] = 2; rows[0, 2, 4] = 1
        rows[0, 3:5, 5] = 1
        cleaned = _grounded_candidates(rows, profile, 3)
        self.assertEqual(int(cleaned[0, 2, 2]), 2)
        self.assertEqual(int(cleaned[0, 2, 3]), 2)

    def test_drag_boost_chain_targets_one_drift_physics_state_two_with_diversity(self):
        wk = np.zeros((180, 7), dtype=np.int32); wk[:, 0] = 1; wk[:, 4] = 1; wk[:, 2] = 1
        profile = make_profile(wk)
        profile.physics_state[10:170] = 2
        profile.b44[10:170] = 0.0
        profile.speed_kmh[10:170] = 320.0
        profile.slip_rad[10:170] = 0.4
        profile.b50_pre[20:170:30] = 1.0
        profile.physics_state[35:45] = 3
        profile.boost_rem_ms[35:45] = 1200.0
        profile.b50_pre[35:45] = 1.0
        section = seg("drag", 0, 180)
        rows = generate_drag_boost_chain(profile, section, count=48)
        self.assertEqual(rows.shape, (48, 180, 7))
        self.assertGreater(len({row.tobytes() for row in rows}), 40)
        self.assertTrue(any(np.any(row[:, 0] == 2) and np.any(row[:, 2:4] == 2) for row in rows))
        self.assertTrue(np.any(rows[:, :, 4] == 1), "Shift outside a localized drift window must be preserved")
        self.assertFalse(np.any(rows[:, 35:45, 0] == 2), "active Nitro must not be cut by UP_RETAP")

    def test_drag_boost_chain_allows_late_dual_nitro_retap(self):
        wk = np.zeros((80, 7), dtype=np.int32); wk[:, 0] = 1
        profile = make_profile(wk)
        profile.physics_state[10:70] = 10
        profile.boost_rem_ms[10:70] = 800.0
        profile.b50_pre[20:70:10] = 1.0
        rows = generate_drag_boost_chain(profile, seg("late-dual", 0, 80), count=32, seed=14)
        self.assertTrue(np.any(rows[:, 20:70:10, 0] == 2))

    def test_apex_rebuild_adds_micro_angle_graze_probes(self):
        wk = np.zeros((96, 7), dtype=np.int32); wk[:, 0] = 1; wk[:, 2] = 1
        profile = make_profile(wk)
        profile.physics_state[30:80] = 2
        profile.speed_kmh[30:80] = 320.0
        profile.slip_rad[30:80] = 0.4
        profile.b50_pre[35:80:8] = 1.0
        section = seg("graze", 0, 96)
        rows = generate_apex_rebuild(profile, section, count=48, seed=32)
        self.assertEqual(rows.shape, (48, 96, 7))
        self.assertGreater(len({row.tobytes() for row in rows}), 30)
        self.assertTrue(np.any(rows[:, :, 0] == 2), "grounded b50 ticks should receive retap probes")
        self.assertTrue(np.any((rows[:, :, 2] == 2) & (rows[:, :, 4] == 1)))
        self.assertTrue(np.any(rows[:, 30:80, 2:4] == 1), "maintain steer during measured one_drift")

    def test_drag_boost_chain_preserves_entry_and_straight_approach(self):
        wk = np.zeros((160, 7), dtype=np.int32)
        wk[:, 0] = 1
        wk[20:30, 2] = 1
        wk[20:30, 4] = 1
        profile = make_profile(wk)
        profile.physics_state[30:150] = 2
        profile.speed_kmh[30:150] = 320.0
        profile.slip_rad[30:150] = 0.4
        profile.b50_pre[40:150:25] = 1.0
        rows = generate_drag_boost_chain(profile, seg("localized-drag", 0, 160), count=32, seed=19)

        np.testing.assert_array_equal(rows[:, :30], np.broadcast_to(wk[:30], rows[:, :30].shape))
        straight = rows[:, :20, 2:5]
        self.assertFalse(np.any(np.all(straight == np.array([1, 1, 0]), axis=2)))
        self.assertTrue(np.any(np.all(rows[:, 30:150, 2:4] == 1, axis=2)))
        self.assertTrue(np.any(rows[:, 30:150, 2:4] == 2))

    def test_rlink_chain_does_not_retap_burning_single_or_dual_nitro(self):
        wk = np.zeros((100, 7), dtype=np.int32)
        wk[:, 0] = 1
        profile = make_profile(wk)
        profile.physics_state[20:40] = 3
        profile.physics_state[40:60] = 4
        profile.boost_rem_ms[20:60] = 1300.0
        profile.b50_pre[20:60] = 1.0
        rows = generate_rlink_chain(profile, seg("burning", 0, 100), count=24, seed=77)
        self.assertFalse(np.any(rows[:, 20:60, 0] == 2))

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_closed_loop_handoff_fallback_promotes_high_gain_clean_prefix(self):
        from gpu_engine import GreedySegmentOptimizer

        class InlineDirectory:
            def __enter__(self):
                return str(Path(__file__).parent)

            def __exit__(self, *_args):
                return False

        with mock.patch("tempfile.TemporaryDirectory", return_value=InlineDirectory()):
            root = Path(__file__).parent
            resolved = gpu_engine.resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
            incumbent = np.zeros((24, 7), dtype=np.uint8)
            incumbent[:, 0] = 1
            faster = incumbent.copy()
            faster[4, 2] = 1
            best_profile = make_profile(incumbent, 1000)
            faster_profile = make_profile(faster, 900)

            class Engine:
                envs = 1
                device = "cpu"
                orchestrator = None
                snapshots = None
                vec_env = SimpleNamespace()

                def __init__(self):
                    self.resolved = resolved

                def reset(self, **_kwargs):
                    return None

                def rollout_batch_8ms(self, batch, **_kwargs):
                    if batch.shape[0] == 4:
                        return SimpleNamespace(
                            prog_m=torch.tensor([200.0]), speed_kmh=torch.tensor([320.0]), race_ms=torch.tensor([1000]),
                            nitro_count=torch.tensor([3]), drift_gauge=torch.tensor([1000.0]),
                            wall_ticks=torch.tensor([0]), heavy_slams=torch.tensor([0]),
                            max_wall_drop_kmh=torch.tensor([0.0]), rescues=torch.tensor([0]),
                            airborne_starts=torch.tensor([0]), body_yaw_rad=torch.tensor([0.0]),
                        )
                    return SimpleNamespace(
                        finished=torch.tensor([True]), race_ms=torch.tensor([1000]),
                        effective_ms=torch.tensor([1000.0]), wall_ticks=torch.tensor([0]),
                        heavy_slams=torch.tensor([0]), max_wall_drop_kmh=torch.tensor([0.0]),
                        rescues=torch.tensor([0]), airborne_starts=torch.tensor([0]),
                    )

                def profile_trajectory(self, _candidate, **_kwargs):
                    return faster_profile

            class Casher:
                def __init__(self):
                    self.items = []

                def run(self, _seed, _handoff_dir, *, out_json, handoff_items, **_kwargs):
                    self.items = list(handoff_items)

            engine = Engine()
            section = seg("handoff", 0, 4)
            opt = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
            opt.engine = engine
            opt.config = gpu_engine.MabGreedyConfig(work_dir=Path(__file__).parent, top_k=2)
            opt.best_wk = incumbent.copy()
            opt.best_prof = best_profile
            opt.best_race_ms = 1000
            opt.snapshot_pool = None
            opt.prefix_profile_cache = {}
            opt.segments = [section]
            opt.scheduler = MultiArmedBanditScheduler([section], seed=1)
            opt.scheduler.select = lambda: (opt.scheduler.arms[0], 1.0)
            opt._generate = lambda *_args: np.zeros((1, 4, 7), dtype=np.uint8)
            casher = Casher()
            opt.handoff_casher = casher
            opt._handoff_casher_loaded = True
            opt._export_pb = lambda: None

            class Stream:
                def __enter__(self): return self
                def __exit__(self, *_args): return False
                def write(self, _line): return None
                def flush(self): return None

            with mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "open", lambda *_args, **_kwargs: Stream()), \
                 mock.patch.object(Path, "is_file", lambda path: path.name == "cashed.json"), \
                 mock.patch("gpu_engine.mab_greedy.export_8ms_fingering_json"), \
                 mock.patch("gpu_engine.mab_greedy.load_seed_want_keys", return_value=(faster, {})):
                telemetry = opt.run_iteration()

        self.assertEqual(telemetry["proposals"], 1)
        self.assertGreaterEqual(telemetry["closed_loop_handoffs_tried"], 1)
        self.assertEqual(telemetry["closed_loop_promoted"], 1)
        self.assertEqual(opt.best_race_ms, 900)
        self.assertEqual(len(casher.items), 1)
        self.assertGreaterEqual(casher.items[0].stage1_gain_ms, 12.0)

    def test_closed_loop_limits_gain_and_deduplicates_prefixes(self):
        from gpu_engine import GreedySegmentOptimizer

        class InlineDirectory:
            def __enter__(self):
                return str(Path(__file__).parent)

            def __exit__(self, *_args):
                return False

        class Casher:
            def run(self, _seed, _handoff_dir, *, max_handoffs, handoff_items, **_kwargs):
                self.max_handoffs = max_handoffs
                self.items = list(handoff_items)

        incumbent = np.zeros((4, 7), dtype=np.uint8)
        best_profile = make_profile(incumbent, 1000)
        candidates = np.zeros((4, 4, 7), dtype=np.uint8)
        candidates[2, 1, 2] = 1
        telemetry = SimpleNamespace(
            prog_m=torch.tensor([20.0, 20.0, 10.0, 6.1]),
            speed_kmh=torch.full((4,), 220.0),
        )
        casher = Casher()
        opt = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        opt.engine = SimpleNamespace(envs=4, device="cpu")
        opt.config = gpu_engine.MabGreedyConfig(
            work_dir=Path(__file__).parent,
            top_k=8,
            closed_loop_max_handoffs=2,
            closed_loop_min_gain_ms=20.0,
        )
        opt.best_wk = incumbent
        opt.best_prof = best_profile
        opt.best_race_ms = 1000
        opt.scheduler = SimpleNamespace(iteration=0)
        opt.handoff_casher = casher
        opt._handoff_casher_loaded = True
        opt.prefix_profile_cache = {}
        with mock.patch("tempfile.TemporaryDirectory", return_value=InlineDirectory()), \
             mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "is_file", return_value=False), \
             mock.patch("gpu_engine.mab_greedy.assert_scheme_a_clean"):
            tried, promoted, gain = opt._try_closed_loop_handoffs(
                seg("dedup", 0, 4), telemetry, candidates, torch.ones(4, dtype=torch.bool)
            )

        self.assertEqual(tried, 2)
        self.assertFalse(promoted)
        self.assertEqual(gain, 0.0)
        self.assertEqual(casher.max_handoffs, 2)
        self.assertEqual(len(casher.items), 2)
        self.assertEqual(len({item.prefix_sha256 for item in casher.items}), 2)
        self.assertTrue(all(item.stage1_gain_ms >= 20.0 for item in casher.items))

    def test_bridge_microsteer_return_and_minimum_ticks(self):
        from gpu_engine import GreedySegmentOptimizer
        wk=np.ones((12,7),dtype=np.int32); prof=make_profile(wk)
        engine=SimpleNamespace(profile_trajectory=lambda *_a,**_k:prof)
        opt=GreedySegmentOptimizer.__new__(GreedySegmentOptimizer); opt.best_wk=wk; opt.best_prof=prof
        opt.engine=engine; opt.config=SimpleNamespace(bridge_min_ticks=1,bridge_max_ticks=4)
        bridged,hits=opt._bridge_candidate(wk.copy(),seg("edge",0,4))
        self.assertEqual(bridged.shape[1],7); self.assertGreater(hits,0)

    def test_micro_steer_bridge_sign_base_preservation_and_grounded_boost_sanitizer(self):
        from gpu_engine import (build_micro_steer_bridge, compute_airborne_boost_starts_np,
                                sanitize_open_loop_grounded_boosts)
        right = build_micro_steer_bridge(lateral_error_m=0.5, yaw_error_deg=0,
                                         speed_error_kmh=0, ticks=2)
        left = build_micro_steer_bridge(lateral_error_m=-0.5, yaw_error_deg=0,
                                        speed_error_kmh=0, ticks=2)
        self.assertTrue(np.all(right[:, 2:4] == np.array([0, 1])))
        self.assertTrue(np.all(left[:, 2:4] == np.array([1, 0])))
        base = np.zeros((3, 7), dtype=np.int32)
        base[:, 0] = 2
        base[:, 5] = 2
        base[:, 6] = 1
        base[:, 4] = 1
        base[:, 2] = 1
        preserved = build_micro_steer_bridge(lateral_error_m=0.5, yaw_error_deg=0,
                                              speed_error_kmh=0, ticks=3, base_wk=base)
        np.testing.assert_array_equal(preserved[:, [0, 4, 5, 6]], base[:, [0, 4, 5, 6]])
        np.testing.assert_array_equal(preserved[:, 2:4], base[:, 2:4])
        wk = np.zeros((6, 7), dtype=np.int32)
        wk[:, 0] = 1
        wk[1, 0] = 2
        wk[1, 5] = 2
        wk[4, 0] = 2
        wk[4, 5] = 2
        grounded = np.array([True, False, False, True, False, False], dtype=bool)
        cleaned = sanitize_open_loop_grounded_boosts(wk, grounded, max_pending_ticks=2)
        self.assertIn(int(cleaned[3, 0]), (1, 2))
        self.assertGreaterEqual(int(cleaned[3, 5]), 1)
        self.assertNotEqual(int(cleaned[4, 0]), 2)
        self.assertNotEqual(int(cleaned[4, 5]), 2)
        self.assertEqual(compute_airborne_boost_starts_np(cleaned, grounded), 0)

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_bridge_airborne_probe_bounds_and_distant_wall_rebridge(self):
        from gpu_engine import GreedySegmentOptimizer
        wk = np.ones((8, 7), dtype=np.int32)
        best = make_profile(wk)
        probe = make_profile(wk.copy())
        probe.grounded_4w = np.array([True, True], dtype=bool)
        probe.pos_xyz[:, 0] = 10.0
        opt = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        opt.best_wk = wk.copy(); opt.best_prof = best
        opt.engine = SimpleNamespace(profile_trajectory=lambda *_a, **_k: probe)
        opt.config = SimpleNamespace(bridge_min_ticks=1, bridge_max_ticks=3)
        bridged, _ = opt._bridge_candidate(wk.copy(), seg("short", 1, 2))
        self.assertEqual(bridged.shape[1], 7)
        self.assertTrue(np.array_equal(bridged[2], best.wk[2]))

        class Engine:
            envs = 8
            device = "cpu"
            vec_env = SimpleNamespace()
            def __init__(self):
                self.resolved = gpu_engine.resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
                self.calls = 0
                self.profile_calls = 0
                self.batch_widths = []
            def reset(self, **_kw):
                return None
            def rollout_batch_8ms(self, batch, **_kw):
                self.batch_widths.append(batch.shape[1])
                if self.calls == 0:
                    self.calls += 1
                    return SimpleNamespace(prog_m=torch.ones(1), speed_kmh=torch.ones(1), race_ms=torch.tensor([1000]),
                        nitro_count=torch.full((1,), 3), drift_gauge=torch.full((1,), 1000.),
                        wall_ticks=torch.zeros(1, dtype=torch.int32), rescues=torch.zeros(1, dtype=torch.int32),
                        airborne_starts=torch.zeros(1, dtype=torch.int32))
                return SimpleNamespace(finished=torch.ones(8, dtype=torch.bool), wall_ticks=torch.zeros(8, dtype=torch.int32),
                    rescues=torch.zeros(8, dtype=torch.int32), airborne_starts=torch.zeros(8, dtype=torch.int32),
                    race_ms=torch.full((8,), 900), effective_ms=torch.full((8,), 900.))
            def profile_trajectory(self, candidate, **_kw):
                self.profile_calls += 1
                result = make_profile(candidate, 900)
                if self.calls < 2:
                    result.wall_hit_t = np.zeros(len(candidate), dtype=bool)
                    result.wall_hit_t[min(len(candidate) - 1, 20)] = True
                return result
            def verify_trajectory(self, *_a, **_kw):
                return SimpleNamespace(passed=True)

        engine = Engine()
        section = seg("distant", 0, 3)
        opt = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        opt.engine = engine
        opt.config = gpu_engine.MabGreedyConfig(work_dir=Path("mock-work2") / "work", exit_feedback_dir=Path("mock-work2") / "feedback",
                                                verify_js=False, bridge_min_ticks=1, bridge_max_ticks=3, top_k=1)
        opt.best_wk = wk.copy(); opt.best_prof = make_profile(wk, 1000); opt.best_prof.snap_tick_to_row = {}
        opt.best_prof.effective_ms = 1000.; opt.best_race_ms = 1000; opt.snapshot_pool = None
        opt.prefix_profile_cache = {}; opt.segments = [section]; opt.scheduler = MultiArmedBanditScheduler([section], seed=1)
        opt.scheduler.select = lambda: (opt.scheduler.arms[0], 1.)
        opt._generate = lambda *_: np.zeros((2, 3, 7), dtype=np.uint8)
        bridge_calls = []
        opt._bridge_candidate = lambda candidate, _seg: (bridge_calls.append(_seg) or (candidate.copy(), 1))
        opt._clean_candidate = lambda candidate: (True, make_profile(candidate, 900))
        writes = []
        class Stream:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def write(self, line): writes.append(line)
            def flush(self): pass
        with mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "open", lambda *_a, **_k: Stream()), \
             mock.patch.object(opt, "_export_pb"), mock.patch("gpu_engine.search.packed_clean_topk", side_effect=lambda scores, clean, top_k: (torch.nonzero(clean).flatten()[:top_k], scores[torch.nonzero(clean).flatten()[:top_k]])):
            row = opt.run_iteration()
        self.assertEqual(len(bridge_calls), 0)
        self.assertEqual(row["best_race_ms"], 900)
        self.assertEqual(len(bridge_calls), 0)
        self.assertLessEqual(engine.profile_calls, 1)
        self.assertLessEqual(engine.profile_calls, 1)
        self.assertGreater(engine.batch_widths[-1], 1)
        self.assertLessEqual(row["candidates_evaluated"], engine.envs)
        self.assertIn("elapsed_s", row)
        self.assertIn("dnf", row)


    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_run_iteration_bridges_short_candidate_and_js_gate_exports_only_clean_pb(self):
        from gpu_engine import GreedySegmentOptimizer
        wk=np.zeros((24,7),dtype=np.int32); wk[:,0]=1; best=make_profile(wk,1000)
        best.snap_tick_to_row={}; best.effective_ms=1000.
        section=seg("short",0,6)
        resolved=gpu_engine.resolve_track_and_kart("forest_R02",1587,laps=2,tick_ms=8,webclone=WEBCLONE_DIR)
        class Engine:
            envs=1; device="cpu"
            vec_env=SimpleNamespace()
            def __init__(self,passed): self.resolved=resolved; self.passed=passed; self.calls=0
            def reset(self,**kw): pass
            def rollout_batch_8ms(self,batch,**kw):
                self.calls+=1
                if self.calls==1:
                    return SimpleNamespace(prog_m=torch.ones(1),speed_kmh=torch.ones(1),race_ms=torch.tensor([1000]),
                        nitro_count=torch.full((1,),3),drift_gauge=torch.full((1,),1000.),
                        wall_ticks=torch.zeros(1,dtype=torch.int32),rescues=torch.zeros(1,dtype=torch.int32),
                        airborne_starts=torch.zeros(1,dtype=torch.int32))
                return SimpleNamespace(finished=torch.ones(1,dtype=torch.bool),wall_ticks=torch.zeros(1,dtype=torch.int32),
                    rescues=torch.zeros(1,dtype=torch.int32),airborne_starts=torch.zeros(1,dtype=torch.int32),
                    race_ms=torch.tensor([900]),effective_ms=torch.tensor([900.]))
            def profile_trajectory(self,candidate,**kw): return make_profile(candidate,900)
            def verify_trajectory(self,*a,**kw): return SimpleNamespace(passed=self.passed)
        for verified in (False,True):
            root=Path(__file__).parent / ("temp-js-pass" if verified else "temp-js-fail")
            root.mkdir(exist_ok=True)
            try:
                engine=Engine(verified); opt=GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
                opt.engine=engine; opt.config=gpu_engine.MabGreedyConfig(work_dir=root/"work",exit_feedback_dir=root/"feedback",
                    verify_js=True,bridge_min_ticks=1,bridge_max_ticks=4,top_k=1)
                opt.best_wk=wk.copy(); opt.best_prof=best; opt.best_race_ms=1000; opt.snapshot_pool=None
                opt.prefix_profile_cache={}; opt.segments=[section]; opt.scheduler=MultiArmedBanditScheduler([section],seed=1)
                opt.scheduler.select=lambda:(opt.scheduler.arms[0],1.)
                opt._generate=lambda *_:np.zeros((1,6,7),dtype=np.uint8)
                opt._bridge_candidate=lambda candidate,_seg:(candidate[:-1].copy(),2)
                opt._clean_candidate=lambda candidate:(True,make_profile(candidate,900))
                telemetry_path=root/"work"/"mab_greedy_telemetry.jsonl"
                writes=[]
                class Stream:
                    def __enter__(self): return self
                    def __exit__(self,*_): return False
                    def write(self,line): writes.append(line)
                    def flush(self): pass
                def open_stream(path,*_a,**_k): return Stream()
                with mock.patch.object(Path,"mkdir"), mock.patch.object(Path,"open",open_stream), \
                     mock.patch.object(opt,"_export_pb") as export_pb, \
                     mock.patch("gpu_engine.mab_greedy.export_8ms_fingering_json"), \
                     mock.patch("gpu_engine.search.should_promote_monotonic", return_value=True), \
                     mock.patch("gpu_engine.search.packed_clean_topk", side_effect=lambda scores, clean, top_k: (torch.nonzero(clean).flatten()[:top_k], scores[torch.nonzero(clean).flatten()[:top_k]])):
                    row=opt.run_iteration()
                self.assertGreater(row["soft_bridge_hits"],0)
                self.assertEqual(opt.best_race_ms,900 if verified else 1000)
                self.assertEqual(export_pb.called,verified)
                fields={"iteration","segment_id","operator","ucb_score","candidates_evaluated","soft_bridge_hits",
                    "clean_finishers","gain_ms","best_race_ms","operator_contribution_ranking"}
                record=json.loads(writes[0])
                self.assertTrue(fields.issubset(record))
            finally:
                for child in root.rglob("*"):
                    if child.is_file(): child.unlink()
                for child in sorted(root.rglob("*"), reverse=True):
                    if child.is_dir(): child.rmdir()
                root.rmdir()
    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_cli_plan_json_and_scheme_a_guard(self):
        out=[]
        with mock.patch("sys.stdout") as stream:
            rc=cli_main(["mab_greedy","--track","forest_R02","--kart","1587","--seed","",
                         "--work-dir",".","--backend","cpu","--max-wall-ticks","24","--dry-run"])
            out=[call.args[0] for call in stream.write.call_args_list]
        self.assertEqual(rc,0); plan=json.loads("".join(out)); self.assertEqual(plan["command"],"mab_greedy")
        self.assertEqual(plan["max_wall_ticks"],24)
        self.assertEqual(plan["max_wall_drop_kmh"],5.0)
        with mock.patch("gpu_engine.cli._resolve_from_cli_args", side_effect=AssertionError("resolution must not run")):
            with self.assertRaises(ValueError):
                cli_main(["mab_greedy","--track","forest_R02","--kart","1587","--seed",
                          "local/reports/oMYSTICo_forbidden.json","--work-dir",".","--dry-run"])

    def test_subtick_tie_rejection_and_effective_ms_ranking(self):
        from gpu_engine import GreedySegmentOptimizer, MultiArmedBanditScheduler

        wk = np.zeros((32, 7), dtype=np.int32)
        wk[:, 0] = 1
        best = make_profile(wk, 93432)
        best.snap_tick_to_row = {}
        best.effective_ms = 93424.50
        section = seg("subtick", 0, 6)

        class Engine:
            envs = 4
            device = "cpu"
            vec_env = SimpleNamespace()
            snapshots = None

            def __init__(self):
                self.calls = 0
                self.profiled_markers = []

            def reset(self, force_official=True):
                return None

            def rollout_batch_8ms(self, batch, active_mask=None, start_tick=0, **_kw):
                self.calls += 1
                n = batch.shape[1]
                if self.calls == 1:
                    return SimpleNamespace(
                        race_ms=torch.zeros(n, dtype=torch.int32),
                        prog_m=torch.full((n,), 20.0), speed_kmh=torch.full((n,), 200.0),
                        nitro_count=torch.full((n,), 3), drift_gauge=torch.full((n,), 1000.0),
                        wall_ticks=torch.zeros(n, dtype=torch.int32), rescues=torch.zeros(n, dtype=torch.int32),
                        airborne_starts=torch.zeros(n, dtype=torch.int32),
                        heavy_slams=torch.zeros(n, dtype=torch.int32),
                        max_wall_drop_kmh=torch.zeros(n, dtype=torch.float32),
                    )
                # Slot 0: exact incumbent tie (93424.50 -> must be rejected as slower!)
                # Slot 1: slightly faster sub-tick (93424.40)
                # Slot 2: fastest sub-tick (93424.10 -> must rank #1 ahead of slot 1!)
                return SimpleNamespace(
                    finished=torch.tensor([True, True, True, False]),
                    wall_ticks=torch.zeros(4, dtype=torch.int32),
                    heavy_slams=torch.zeros(4, dtype=torch.int32),
                    max_wall_drop_kmh=torch.zeros(4, dtype=torch.float32),
                    rescues=torch.zeros(4, dtype=torch.int32),
                    airborne_starts=torch.zeros(4, dtype=torch.int32),
                    race_ms=torch.tensor([93432, 93432, 93432, 0]),
                    effective_ms=torch.tensor([93424.50, 93424.40, 93424.10, 999999.0]),
                )

            def profile_trajectory(self, candidate, **_kw):
                marker = int(candidate[0, 1])
                self.profiled_markers.append(marker)
                p = make_profile(candidate[:32], 93432)
                p.effective_ms = 93424.10 if marker == 2 else 93424.40
                return p

        engine = Engine()
        opt = GreedySegmentOptimizer.__new__(GreedySegmentOptimizer)
        opt.engine = engine
        opt.config = gpu_engine.MabGreedyConfig(work_dir=Path("subtick-work"), verify_js=False, top_k=2)
        opt.best_wk = wk.copy()
        opt.best_prof = best
        opt.best_race_ms = 93432
        opt.snapshot_pool = None
        opt.prefix_profile_cache = {}
        opt.segments = [section]
        opt.scheduler = MultiArmedBanditScheduler([section], seed=1)
        opt.scheduler.select = lambda: (opt.scheduler.arms[0], 1.0)
        c1 = np.zeros((6, 7), dtype=np.uint8); c1[:, 0] = 1; c1[0, 1] = 1
        c2 = np.zeros((6, 7), dtype=np.uint8); c2[:, 0] = 1; c2[0, 1] = 2
        opt._generate = lambda *_: np.stack([c1, c2], axis=0)
        opt._phase_shift_candidates = lambda *_a, **_kw: ([wk.copy(), np.vstack([c1, wk[6:]]), np.vstack([c2, wk[6:]])], 2)
        opt._export_pb = lambda: None
        with mock.patch("pathlib.Path.open", mock.mock_open()), mock.patch("pathlib.Path.mkdir"):
            telem = opt.run_iteration()
        self.assertEqual(telem["rejections"]["slower"], 1)
        self.assertEqual(telem["batch_admitted"], 2)
        self.assertEqual(telem["incumbent_control"]["effective_ms"], 93424.5)
        self.assertEqual(engine.profiled_markers, [2])
        self.assertAlmostEqual(opt.best_prof.effective_ms, 93424.10, places=3)
        self.assertEqual(telem["rejections"]["promoted"], 1)

    def test_source_and_cli_names_are_free_of_version_literals(self):
        source=(WEBCLONE_DIR/"gpu_engine"/"mab_greedy.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"(?i)\bv\d+",source))
        parser=gpu_engine.cli.build_arg_parser(); actions=parser._subparsers._group_actions[0].choices["mab_greedy"]
        names=" ".join(actions._option_string_actions); exported=" ".join(x for x in gpu_engine.__all__ if x.startswith("mab_greedy"))
        self.assertIsNone(re.search(r"(?i)\bv\d+",names+exported))

if __name__=="__main__": unittest.main()
