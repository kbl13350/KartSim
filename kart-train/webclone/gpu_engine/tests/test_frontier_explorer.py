from __future__ import annotations

import numpy as np
import sys
import tempfile
import torch
import unittest
import importlib.util
from types import SimpleNamespace
from unittest import mock

from pathlib import Path

WEBCLONE_DIR = Path(__file__).resolve().parents[2]
RL_DIR = WEBCLONE_DIR / "rl"
for _path in (str(WEBCLONE_DIR), str(RL_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from gpu_engine.frontier_explorer import (
    FinishAdmission,
    FrontierExploreConfig,
    FrontierExplorer,
    FrontierState,
    _best_frontier_artifact_path,
    diverse_frontier_indices,
    frontier_exit_code,
    nonregressing_frontier_mask,
    policy_actions_to_macro_proposals,
    stratified_policy_temperatures,
    strict_frontier_mask,
)
from gpu_engine.engine import KartCudaEngine, SnapshotPool
from gpu_engine.policy import KART_MACRO_ACTION_SCHEMA, PolicyDescription, load_policy_runtime
from gpu_engine.search import M_CUT_L, M_CUT_R, M_DRIFT_L, M_DRIFT_R, M_STEER_L, M_STEER_R, M_STRAIGHT, OV_BOTH, OV_EXCEED, OV_KEEP, OV_NITRO, MacroBeamSearcher, _EngineClosedLoopAdapter
try:
    from rl.train_macro_ppo import build_parser, compute_pure_time_reward
except ImportError:
    build_parser = None  # type: ignore[assignment]
    compute_pure_time_reward = None  # type: ignore[assignment]


_FLYWHEEL_PATH = WEBCLONE_DIR / "local" / "cloud_v3" / "exit_16ms_single_gpu_flywheel.py"
_FLYWHEEL_MODULE = None
if _FLYWHEEL_PATH.is_file():
  _FLYWHEEL_SPEC = importlib.util.spec_from_file_location("single_gpu_flywheel", _FLYWHEEL_PATH)
  if _FLYWHEEL_SPEC is not None and _FLYWHEEL_SPEC.loader is not None:
    _FLYWHEEL_MODULE = importlib.util.module_from_spec(_FLYWHEEL_SPEC)
    _FLYWHEEL_SPEC.loader.exec_module(_FLYWHEEL_MODULE)


class TestFrontierExplorer(unittest.TestCase):
  @unittest.skipIf(
    _FLYWHEEL_MODULE is None or build_parser is None,
    "Optional local/cloud_v3 flywheel runner or rl/train_macro_ppo.py trainer is not present in this checkout",
  )
  def test_flywheel_ppo_command_matches_policy_shape_and_strict_sil_gates(self) -> None:
    cmd = _FLYWHEEL_MODULE.build_ppo_command(
      python_exe="python",
      trainer=Path("train_macro_ppo.py"),
      track="mine_R05",
      kart="16" + "36",
      laps=2,
      envs=32,
      ppo_rounds=3,
      seed_json=Path("frontier.json"),
      out_dir=Path("ppo_out"),
    )
    for flag in (
      "--key-mode", "--bf16", "--compile", "--enable-rdown-head",
      "--obs-include-raw-steer", "--obs-include-one-drift",
      "--sboost-protect-nitro-ms", "--sil-allow-pre-finish",
    ):
      self.assertIn(flag, cmd)
    self.assertEqual(cmd[cmd.index("--key-mode") + 1], "direct")
    self.assertEqual(cmd[cmd.index("--sboost-protect-nitro-ms") + 1], "250.0")
    self.assertEqual(cmd[cmd.index("--pb-max-wall-drop-kmh") + 1], "5.0")
    self.assertEqual(cmd[cmd.index("--heavy-wall-slam-kmh") + 1], "25.0")
    self.assertEqual(cmd[cmd.index("--heavy-wall-slam-coef") + 1], "2.5")
    self.assertEqual(cmd[cmd.index("--sil-max-heavy-slams") + 1], "0")
    parsed = build_parser().parse_args(cmd[3:])
    self.assertEqual(parsed.head_mode, "ar6")
    self.assertTrue(parsed.enable_rdown_head)
    self.assertTrue(parsed.obs_include_raw_steer)
    self.assertTrue(parsed.obs_include_one_drift)
    self.assertTrue(parsed.sil_allow_pre_finish)

  def test_strict_frontier_gate_allows_rub_and_kills_rescue_air_heavy_and_large_drop(self) -> None:
    active = torch.ones(6, dtype=torch.bool)
    done = torch.zeros(6, dtype=torch.int32)
    rescues = torch.tensor([0, 1, 0, 0, 0, 0])
    air = torch.tensor([0, 0, 1, 0, 0, 0])
    heavy = torch.tensor([0, 0, 0, 1, 0, 0])
    drop = torch.tensor([4.9, 0.0, 0.0, 0.0, 5.01, 0.0])
    done[5] = 2
    keep = strict_frontier_mask(
        active=active,
        done_codes=done,
        rescues=rescues,
        airborne_starts=air,
        heavy_slams=heavy,
        max_wall_drop_kmh=drop,
        max_allowed_wall_drop_kmh=5.0,
    )
    self.assertEqual(keep.tolist(), [True, False, False, False, False, False])


  def test_progress_selector_keeps_spatial_and_heading_alternatives(self) -> None:
    n = 24
    prog = np.linspace(900.0, 1000.0, n, dtype=np.float32)
    speed = np.full(n, 220.0, dtype=np.float32)
    xyz = np.zeros((n, 3), dtype=np.float32)
    xyz[:, 0] = np.arange(n, dtype=np.float32) * 30.0
    yaw = np.linspace(-3.0, 3.0, n, dtype=np.float32)
    chosen = diverse_frontier_indices(
        prog, speed, xyz, yaw, np.ones(n, dtype=np.bool_),
        top_k=8, spatial_bin_m=24.0, heading_bins=8,
    )
    self.assertEqual(len(chosen), 8)
    self.assertEqual(len(set(chosen)), 8)
    self.assertGreaterEqual(max(chosen), n - 8)


  def test_policy_prior_temperature_strata_and_direct_action_macro_compilation(self) -> None:
    temps = stratified_policy_temperatures(10, device=torch.device("cpu"))[:, 0]
    torch.testing.assert_close(
      temps,
      torch.tensor([0.0, 0.04, 0.08, 0.15, 0.25, 0.4, 0.6, 0.0, 0.04, 0.08]),
    )
    cfg = torch.zeros((5, 10), dtype=torch.float32)
    cfg[:, 3] = 0.045
    actions = torch.zeros((5, 8), dtype=torch.uint8)
    actions[0, [0, 2]] = 1
    actions[1, 1] = 1
    actions[2, [0, 1, 2, 3]] = 1
    actions[3, 4] = 1
    rows = torch.tensor([0, 1, 2, 3], dtype=torch.long)
    policy_actions_to_macro_proposals(cfg, actions, rows)
    self.assertEqual(int(cfg[0, 0]), M_DRIFT_L)
    self.assertEqual(float(cfg[0, 1]), 0.0)
    self.assertEqual(float(cfg[0, 2]), 1.0)
    self.assertAlmostEqual(float(cfg[0, 3]), 0.045, places=5)
    self.assertEqual(float(cfg[0, 4]), 1.0)
    self.assertEqual(int(cfg[1, 0]), M_STEER_R)
    self.assertEqual(int(cfg[2, 0]), M_DRIFT_L)
    self.assertEqual(int(cfg[2, 5]), OV_NITRO)
    self.assertEqual(int(cfg[3, 0]), M_STRAIGHT)
    self.assertEqual(int(cfg[3, 5]), OV_EXCEED)
    self.assertEqual(int(cfg[4, 0]), 0)
    self.assertIn(int(cfg[2, 5]), (OV_KEEP, OV_NITRO, OV_EXCEED, OV_BOTH))

  def test_closed_loop_policy_sampling_uses_stratified_temps_and_structured_quarter(self) -> None:
    explorer = FrontierExplorer.__new__(FrontierExplorer)
    explorer.config = SimpleNamespace(policy_fraction=0.65)
    explorer.engine = SimpleNamespace(envs=10, device=torch.device("cpu"), vec_env=SimpleNamespace(live_device=None))
    observed: dict[str, object] = {}

    class Runtime:
      description = SimpleNamespace(action_dim=6)
      bridge = SimpleNamespace(obs_buf=torch.zeros((10, 122)))

      def sample_actions_into(self, _obs: torch.Tensor, temps: torch.Tensor, actions: torch.Tensor) -> None:
        observed["temps"] = temps.clone()
        actions[:, 0] = 1

      def constrain_actions(self, _obs: torch.Tensor, actions: torch.Tensor) -> None:
        observed["constrained"] = True

    runtime = Runtime()
    explorer.policy_runtime = runtime
    explorer.policy_adapter = runtime.bridge
    explorer.policy_meta = {"num_heads": 6}

    with mock.patch.object(explorer, "_prepare_policy_observations"):
      actions, count = explorer._sample_policy_actions(decision_index=0, retry=0)
    self.assertEqual(count, 7)
    self.assertEqual(tuple(actions.shape), (10, 6))
    temps = observed["temps"]
    self.assertEqual(tuple(temps.shape), (10, 1))
    self.assertGreater(int(actions[:, :3].sum()), 0)
    self.assertTrue(observed["constrained"])

  def test_negative_start_progress_is_measured_as_net_forward_distance(self) -> None:
    explorer = FrontierExplorer.__new__(FrontierExplorer)
    explorer.start_progress_m = -70.0
    self.assertEqual(explorer._net_progress_m(-70.0), 0.0)
    self.assertEqual(explorer._net_progress_m(0.0), 70.0)

  def test_frontier_retries_instead_of_promoting_a_regressing_beam(self) -> None:
    keep = nonregressing_frontier_mask(torch.tensor([-62.2, 6.8, 8.1]), 6.8)
    self.assertEqual(keep.tolist(), [False, True, True])

  def test_finish_without_js_is_pending_candidate_not_verified_finish(self) -> None:
    with tempfile.TemporaryDirectory() as td:
      out_dir = Path(td)
      prof = SimpleNamespace(
        done="finished", rescues=0, airborne_starts=0, heavy_slams=0,
        max_wall_drop=0.0, wk=np.zeros((4, 7), dtype=np.uint8),
        race_ms=32, prog_m=np.asarray([100.0]), ticks=4, wall_ticks=0,
      )
      engine = SimpleNamespace(
        profile_trajectory=mock.Mock(return_value=prof),
        resolved=SimpleNamespace(),
        verify_trajectory=mock.Mock(return_value=SimpleNamespace(
          passed=True, fingering_ok=True, js_zero_ulp=False, race_ms=32, reason="",
        )),
      )
      explorer = FrontierExplorer.__new__(FrontierExplorer)
      explorer.engine = engine
      explorer.config = SimpleNamespace(max_wall_drop_kmh=5.0)
      explorer.out_dir = out_dir
      explorer.best_finish_ms = None
      explorer.candidate_finish_ms = None
      explorer.candidate_finish_status = None
      explorer.best_profile = None

      def export_candidate(path: str | Path, *_args: object, **_kwargs: object) -> Path:
        target = Path(path)
        target.write_text("candidate", encoding="utf-8")
        return target

      with mock.patch("gpu_engine.frontier_explorer.export_8ms_fingering_json", side_effect=export_candidate):
        admission = explorer._admit_finish(
          FrontierState(actions=prof.wk, progress_m=100.0, elapsed_ticks=4),
          verify_js=False,
        )

      self.assertEqual(admission, FinishAdmission("candidate_unverified", race_ms=32,
                                                   reason="official JavaScript parity was not requested"))
      self.assertTrue((out_dir / "candidate_finish_8ms.json").is_file())
      self.assertIsNone(explorer.best_finish_ms)
      engine.verify_trajectory.assert_called_once()
      self.assertFalse(engine.verify_trajectory.call_args.kwargs["run_js"])

  def test_frontier_exit_codes_separate_finish_partial_and_no_progress(self) -> None:
    self.assertEqual(frontier_exit_code({"status": "verified_finish", "js_zero_ulp": True}), 0)
    self.assertEqual(frontier_exit_code({"status": "candidate_unverified", "candidate_finished": True}), 3)
    self.assertEqual(frontier_exit_code({"status": "frontier_ready", "frontier_ready": True}), 3)
    # Starting at zero distance is not a reusable result.
    self.assertEqual(frontier_exit_code({"status": "no_progress", "best_progress_m": 0.0}), 4)
    self.assertNotEqual(frontier_exit_code({"status": "verified_finish", "js_zero_ulp": False}), 0)

  def test_seeded_frontier_reports_the_existing_seed_path_until_a_new_frontier_is_written(self) -> None:
    with tempfile.TemporaryDirectory() as td:
      out_dir = Path(td) / "out"
      seed = out_dir / "my_resume.json"
      seed.parent.mkdir()
      seed.write_text("{}", encoding="utf-8")
      self.assertEqual(
        _best_frontier_artifact_path(out_dir, wrote_frontier=False, seed_json=seed),
        seed.resolve(),
      )
      self.assertEqual(
        _best_frontier_artifact_path(out_dir, wrote_frontier=True, seed_json=seed),
        out_dir / "best_frontier_8ms.json",
      )

  def test_policy_checkpoint_uses_registered_model_runtime_without_binding_simulator(self) -> None:
    import gpu_engine.policy as policy_module

    with tempfile.TemporaryDirectory() as td:
      checkpoint_path = Path(td) / "policy.pt"
      torch.save({"policy_adapter": "test_runtime", "model_version": "custom-model-7"}, checkpoint_path)
      engine = object()
      runtime = SimpleNamespace()
      description = PolicyDescription(
        adapter="test_runtime", model_version="custom-model-7", architecture="test",
        observation_dim=12, action_dim=4, action_schema=KART_MACRO_ACTION_SCHEMA,
        action_repeat=2, key_mode="direct", head_mode="independent", metadata={},
      )
      runtime.description = description
      loader = mock.Mock(return_value=runtime)
      with mock.patch.dict(policy_module._POLICY_LOADERS, {"test_runtime": loader}):
        loaded = load_policy_runtime(checkpoint_path, device="cpu", webclone=WEBCLONE_DIR)
      self.assertIs(loaded, runtime)
      self.assertEqual(loader.call_args.args[1], torch.device("cpu"))
      self.assertEqual(loader.call_args.args[2], WEBCLONE_DIR)
      self.assertEqual(loaded.description.model_version, "custom-model-7")

  def test_finish_length_uses_route_progress_metric_not_legacy_geometry(self) -> None:
    engine = KartCudaEngine.__new__(KartCudaEngine)
    engine.vec_env = SimpleNamespace(
      lap_length=14526.782966758308,
      env_laps=2,
      gpu_meta=SimpleNamespace(lap_distance=16650.65),
    )
    engine.resolved = SimpleNamespace(
      track=SimpleNamespace(laps=2),
      track_meta=SimpleNamespace(lap_length=14526.782966758308),
    )
    self.assertAlmostEqual(engine.finish_line_prog_m, 33301.3, places=3)

  def test_policy_adapter_refreshes_all_124_observation_fields_after_each_tick(self) -> None:
    class EngineStub:
      def __init__(self) -> None:
        self.envs = 1
        self.device = torch.device("cpu")
        self.config = SimpleNamespace(heavy_wall_slam_kmh=25.0)
        self.vec_env = SimpleNamespace(
          route_dist=torch.tensor([-70.0]),
          rescues=torch.zeros(1, dtype=torch.int32),
          dec_wall=torch.zeros(1, dtype=torch.int32),
          ended=torch.zeros(1, dtype=torch.int32),
          live_device=SimpleNamespace(
            n_pack=torch.zeros((64, 1)),
            f_pack=torch.zeros((16, 1)),
            s={"vel": torch.zeros((1, 3))},
          ),
        )

      def read_grounded_4w(self) -> torch.Tensor:
        return torch.ones(1, dtype=torch.bool)

      def step_8ms(self, _wk: torch.Tensor, **_kwargs: object) -> None:
        self.vec_env.route_dist.add_(1.0)
        self.vec_env.live_device.f_pack[2, 0] = 1.0
        self.vec_env.live_device.s["vel"][0, 2] = 10.0

    class RouteAssembler:
      def __init__(self, engine: EngineStub) -> None:
        self.engine = engine

      def compute(self, *, out: torch.Tensor, **_kwargs: object) -> torch.Tensor:
        out.zero_()
        out[:, 0].copy_(self.engine.vec_env.route_dist)
        return out

    engine = EngineStub()
    adapter = _EngineClosedLoopAdapter(
      engine, obs_dim=124, num_heads=6, action_repeat=1,
      sboost_protect_nitro_ms=0.0,
    )
    adapter.assembler = RouteAssembler(engine)
    active = torch.ones(1, dtype=torch.bool)
    action = torch.zeros((1, 6), dtype=torch.uint8)
    for expected_progress in (-69.0, -68.0):
      adapter.step_policy_actions(action, active_mask=active)
      self.assertEqual(float(adapter.obs_buf[0, 0]), expected_progress)
      self.assertEqual(float(adapter.obs_buf[0, 122]), float(adapter.raw_steer_sign[0]))
      self.assertEqual(float(adapter.obs_buf[0, 123]), 1.0)

  def test_snapshot_gather_scatter_restores_position_velocity_and_route_progress_exactly(self) -> None:
    class SnapshotEnv:
      def __init__(self) -> None:
        self.envs = 2
        self.device = torch.device("cpu")
        self.pos = torch.tensor([[1.25, 2.5, 3.75], [0.0, 0.0, 0.0]])
        self.vel = torch.tensor([[4.5, 5.5, 6.5], [0.0, 0.0, 0.0]])
        self.route_dist = torch.tensor([123.0, 0.0])

      def _cpu_extract_row(self, env_idx: int) -> dict[str, torch.Tensor]:
        return {name: getattr(self, name)[env_idx].clone() for name in ("pos", "vel", "route_dist")}

      def _cpu_inject_row(self, row: dict[str, torch.Tensor], dst_idx: int) -> None:
        for name, value in row.items():
          getattr(self, name)[dst_idx].copy_(value)

    env = SnapshotEnv()
    expected = tuple(getattr(env, name)[0].clone() for name in ("pos", "vel", "route_dist"))
    snapshots = SnapshotPool(env, capacity=1)
    snapshots.gather([0], [0])
    env.pos[1].fill_(-1.0)
    env.vel[1].fill_(-1.0)
    env.route_dist[1] = -1.0
    snapshots.scatter([0], [1])
    actual = tuple(getattr(env, name)[1] for name in ("pos", "vel", "route_dist"))
    for restored, saved in zip(actual, expected):
      self.assertEqual(float((restored - saved).abs().max()), 0.0)

  def test_policy_is_sampled_each_sixteen_ms_and_segment_records_both_subticks(self) -> None:
    explorer = FrontierExplorer.__new__(FrontierExplorer)
    explorer.config = SimpleNamespace(max_wall_drop_kmh=5.0, policy_fraction=0.75)
    explorer.engine = SimpleNamespace(
      envs=2,
      device=torch.device("cpu"),
      tick_ms=8,
      vec_env=SimpleNamespace(ended=torch.zeros(2, dtype=torch.int32)),
    )
    explorer.policy_adapter = SimpleNamespace(
      held_3=torch.zeros((2, 3), dtype=torch.int32),
      episode_wall_hits=torch.zeros((2,), dtype=torch.int32),
      episode_rescues=torch.zeros((2,), dtype=torch.int32),
      episode_heavy_wall_slams=torch.zeros((2,), dtype=torch.int32),
    )
    explorer.policy_model = object()
    explorer.policy_sample_fn = object()
    explorer.policy_meta = {"num_heads": 6}
    active = torch.ones((2,), dtype=torch.bool)
    zeros_f = torch.zeros((2,), dtype=torch.float32)
    zeros_i = torch.zeros((2,), dtype=torch.int32)
    sample_calls = 0
    subtick_calls = 0

    def sample_actions(*, decision_index: int, retry: int) -> tuple[torch.Tensor, int]:
      nonlocal sample_calls
      sample_calls += 1
      return torch.zeros((2, 6), dtype=torch.uint8), 1

    def step_subtick(_actions: torch.Tensor, _active: torch.Tensor, max_wall: torch.Tensor, air: torch.Tensor) -> SimpleNamespace:
      nonlocal subtick_calls
      subtick_calls += 1
      keys = torch.zeros((2, 7), dtype=torch.uint8)
      keys[:, 0] = 1
      return SimpleNamespace(
        recorded_wk=keys.unsqueeze(0),
        max_wall_drop_kmh=max_wall.clone(),
        airborne_starts=air.clone(),
        wall_ticks=zeros_i.clone(),
        rescues=zeros_i.clone(),
        heavy_slams=zeros_i.clone(),
        finished=torch.zeros((2,), dtype=torch.bool),
        race_ms=zeros_i.clone(),
        prog_m=torch.tensor([-69.0 + subtick_calls, -70.0 + subtick_calls]),
        speed_kmh=torch.full((2,), 150.0),
        body_yaw_rad=zeros_f.clone(),
      )

    explorer._sample_policy_actions = sample_actions
    explorer._policy_subtick = step_subtick
    explorer._prepare_policy_observations = lambda *_args: None
    result = FrontierExplorer._run_closed_loop_policy_segment(
      explorer,
      parent_assign=torch.zeros((2,), dtype=torch.long),
      states=[SimpleNamespace(actions=np.zeros((0, 7), dtype=np.uint8), wall_ticks=0, rescues=0)],
      active=active,
      max_wall=zeros_f.clone(),
      air=zeros_i.clone(),
      segment_ticks=8,
      retry=0,
    )
    self.assertEqual(sample_calls, 4)
    self.assertEqual(subtick_calls, 8)
    self.assertEqual(result["ticks"], 8)
    self.assertEqual(tuple(result["actions"].shape), (8, 2, 7))
    self.assertEqual(result["policy_samples"], 4)


  def test_empty_seed_is_supported_and_config_has_hard_clean_defaults(self) -> None:
    cfg = FrontierExploreConfig(out_dir="frontier", seed_json=None)
    self.assertEqual(cfg.max_wall_drop_kmh, 5.0)
    self.assertEqual(cfg.filter_ticks, 1)
    self.assertIsNone(cfg.seed_json)
    # Constructing the explorer does not inspect or require a seed route.
    class EngineStub:
        envs = 32
        tick_ms = 8
        device = torch.device("cpu")
        finish_line_prog_m = 33301.3
        vec_env = object()

    explorer = FrontierExplorer(EngineStub(), cfg)
    self.assertIsInstance(explorer.proposer, MacroBeamSearcher)
    with self.assertRaises(ValueError):
      FrontierExplorer(EngineStub(), FrontierExploreConfig(out_dir="frontier", max_wall_drop_kmh=5.01))
    with self.assertRaises(ValueError):
      FrontierExplorer(EngineStub(), FrontierExploreConfig(out_dir="frontier", filter_ticks=2))


  def test_cpu_mock_expands_a_clean_frontier_from_zero_without_file_io(self) -> None:
    class SnapshotStub:
      def __init__(self) -> None:
        self.gathered: list[list[int]] = []

      def allocate(self, _capacity: int) -> None:
        pass

      def save(self, _slot: int, *, env_idx: int) -> None:
        self.saved_env = env_idx

      def scatter(self, _src: torch.Tensor) -> None:
        pass

      def gather(self, env_indices: list[int], _slots: list[int]) -> None:
        self.gathered.append(list(env_indices))

    class EngineStub:
      def __init__(self) -> None:
        self.envs = 8
        self.device = torch.device("cpu")
        self.tick_ms = 8
        self.finish_line_prog_m = 10000.0
        self.resolved = SimpleNamespace(
          track=SimpleNamespace(track_id="test_track", laps=2),
          kart=SimpleNamespace(kart_id=42),
        )
        self.vec_env = SimpleNamespace(
          ended=torch.zeros(self.envs, dtype=torch.int32),
          live_device=SimpleNamespace(s={"pos": torch.zeros((self.envs, 3))}),
        )
        self.snapshots = SnapshotStub()

      def reset(self, *, force_official: bool) -> None:
        self.vec_env.ended.zero_()

      def read_live_telemetry(self) -> SimpleNamespace:
        return SimpleNamespace(prog_m=torch.full((self.envs,), -70.0))

      def rollout_macro_batch_8ms(self, _cfg: torch.Tensor, n_ticks: int, **_kwargs: object) -> SimpleNamespace:
        progress = torch.arange(self.envs, dtype=torch.float32) + 100.0
        self.vec_env.live_device.s["pos"][:, 0] = torch.arange(self.envs, dtype=torch.float32) * 30.0
        recorded = torch.zeros((n_ticks, self.envs, 7), dtype=torch.uint8)
        recorded[:, :, 0] = 1
        zeros_f = torch.zeros(self.envs, dtype=torch.float32)
        zeros_i = torch.zeros(self.envs, dtype=torch.int32)
        return SimpleNamespace(
          recorded_wk=recorded,
          max_wall_drop_kmh=zeros_f,
          rescues=zeros_i,
          airborne_starts=zeros_i,
          heavy_slams=zeros_i,
          wall_ticks=zeros_i,
          prog_m=progress,
          speed_kmh=torch.full((self.envs,), 180.0),
          body_yaw_rad=torch.zeros(self.envs),
          finished=torch.zeros(self.envs, dtype=torch.bool),
          race_ms=zeros_i,
        )

    engine = EngineStub()
    config = FrontierExploreConfig(out_dir="mock-frontier-output", beam_width=4,
                                   segment_ticks=2, max_segments=1, suffix_segments=0)
    with (
      mock.patch.object(Path, "mkdir", autospec=True, return_value=None),
      mock.patch.object(Path, "write_text", autospec=True, return_value=0),
      mock.patch.object(FrontierExplorer, "_save_frontier", autospec=True,
                        side_effect=lambda self, _state, finished=False: (
                          setattr(self, "_frontier_written", True) or Path("mock-frontier.json")
                        )),
    ):
      result = FrontierExplorer(engine, config).run()
    self.assertFalse(result["finished"])
    self.assertEqual(result["status"], "frontier_ready")
    self.assertEqual(result["exit_code"], 3)
    self.assertTrue(result["frontier_ready"])
    self.assertEqual(result["segments_completed"], 1)
    self.assertEqual(len(engine.snapshots.gathered), 1)
    self.assertEqual(len(engine.snapshots.gathered[0]), 4)
    self.assertGreater(result["best_progress_m"], 0.0)


  @unittest.skipIf(
    compute_pure_time_reward is None,
    "Optional rl/train_macro_ppo.py trainer is not present in this checkout",
  )
  def test_rescue_penalty_default_preserves_reward_and_configured_penalty_is_strong(self) -> None:
    dp = torch.tensor([1.0, 1.0])
    done = torch.tensor([0, 0])
    finish = torch.zeros(2)
    fail = torch.zeros(2)
    rescued = torch.tensor([0.0, 1.0])
    base = compute_pure_time_reward(dp, done, finish, fail)
    legacy = compute_pure_time_reward(dp, done, finish, fail, rescue_penalty=0.0, step_rescued=rescued)
    guarded = compute_pure_time_reward(dp, done, finish, fail, rescue_penalty=25.0, step_rescued=rescued)
    self.assertTrue(torch.equal(base, legacy))
    self.assertEqual(float((legacy[1] - guarded[1]).item()), 25.0)


if __name__ == "__main__":
    unittest.main()

