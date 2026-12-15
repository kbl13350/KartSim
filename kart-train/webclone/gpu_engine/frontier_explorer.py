"""Seed-free, map-agnostic forward frontier search for clean 8ms trajectories."""
from __future__ import annotations

import json
import math
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch

from .engine import (
    RolloutTelemetry,
    SnapshotPool,
    TrajectoryProfile,
    compute_airborne_boost_starts_torch,
    export_8ms_fingering_json,
    compute_final_held_7,
    load_seed_want_keys,
    sanitize_want_keys_sub,
)
from .search import (
    M_CUT_L,
    M_CUT_R,
    M_DRIFT_L,
    M_DRIFT_POP_L,
    M_DRIFT_POP_R,
    M_DRIFT_R,
    M_GATE_TRACK,
    M_STEER_L,
    M_STEER_R,
    M_STRAIGHT,
    M_TAP_L,
    M_TAP_R,
    OV_BOTH,
    OV_EXCEED,
    OV_KEEP,
    OV_NITRO,
    MacroBeamSearcher,
    _EngineClosedLoopAdapter,
)
from .policy import KART_MACRO_ACTION_SCHEMA, PolicyRuntime, load_policy_runtime
from .track_kart import assert_scheme_a_clean


def frontier_exit_code(result: dict[str, Any]) -> int:
    """Map a completed frontier run to an outcome code, not a generic nonnegative-distance check.

    0: a full route passed the official JS 0-ULP gate;
    3: a clean partial frontier or an unverified full-route candidate is available;
    4: the run completed without a reusable route or frontier.
    Runtime errors use 1; argparse/configuration errors use argparse's 2.
    """
    if result.get("status") == "verified_finish" and result.get("js_zero_ulp") is True:
        return 0
    if result.get("frontier_ready") is True or result.get("status") == "candidate_unverified":
        return 3
    return 4


def _best_frontier_artifact_path(
    out_dir: str | Path,
    *,
    wrote_frontier: bool,
    seed_json: str | Path | None,
) -> Path:
    """Return the actual reusable frontier file, not a canonical path that was never written."""
    if wrote_frontier or seed_json is None:
        return Path(out_dir) / "best_frontier_8ms.json"
    return Path(seed_json).resolve()


@dataclass(frozen=True)
class FrontierExploreConfig:
    out_dir: str | Path
    beam_width: int = 24
    segment_ticks: int = 240  # 8ms sub-ticks == 120 16ms decisions
    filter_ticks: int = 1  # hard admission check every simulator tick by default
    max_segments: int = 4096
    max_wall_drop_kmh: float = 5.0
    max_backtracks: int = 3
    retry_widening: int = 3
    spatial_bin_m: float = 24.0
    heading_bins: int = 8
    save_progress_delta_m: float = 0.0
    verify_js: bool = False
    seed: int = 0
    seed_json: str | Path | None = None
    suffix_segments: int = 48
    policy_ckpt: str | Path | None = None
    policy_fraction: float = 0.75


@dataclass
class FrontierState:
    actions: np.ndarray
    progress_m: float
    max_wall_drop_kmh: float = 0.0
    wall_ticks: int = 0
    rescues: int = 0
    airborne_starts: int = 0
    elapsed_ticks: int = 0
    pos_x: float = 0.0
    pos_z: float = 0.0
    heading_rad: float = 0.0
    raw_steer_sign: float = 0.0
    held_keys: tuple[int, ...] = (0, 0, 0, 0, 0, 0, 0)


@dataclass
class FrontierLayer:
    bank_base: int
    states: list[FrontierState]
    retries: int = 0


@dataclass(frozen=True)
class FinishAdmission:
    """What the final replay proved about a finish candidate.

    A clean CUDA replay is a candidate. Only the official JavaScript replay
    may promote it to a verified finish and write ``best_route_8ms.json``.
    """

    status: str
    race_ms: int = 0
    reason: str = ""

    @property
    def verified(self) -> bool:
        return self.status == "verified_finish"

    @property
    def candidate(self) -> bool:
        return self.status in {"verified_finish", "candidate_unverified"}


def strict_frontier_mask(
    *,
    active: torch.Tensor,
    done_codes: torch.Tensor,
    rescues: torch.Tensor,
    airborne_starts: torch.Tensor,
    heavy_slams: torch.Tensor,
    max_wall_drop_kmh: torch.Tensor,
    max_allowed_wall_drop_kmh: float,
) -> torch.Tensor:
    """Only unfinished, upright, zero-rescue rows within the light-rub gate survive."""
    return (
        active.bool()
        & (done_codes == 0)
        & (rescues == 0)
        & (airborne_starts == 0)
        & (heavy_slams == 0)
        & (max_wall_drop_kmh <= float(max_allowed_wall_drop_kmh))
    )


def nonregressing_frontier_mask(progress_m: torch.Tensor, prior_best_m: float) -> torch.Tensor:
    """Keep only children at or ahead of the best progress already reached by this beam."""
    return torch.isfinite(progress_m) & (progress_m >= float(prior_best_m))


def diverse_frontier_indices(
    progress_m: np.ndarray,
    speed_kmh: np.ndarray,
    pos_xyz: np.ndarray,
    heading_rad: np.ndarray,
    eligible: np.ndarray,
    *,
    top_k: int,
    spatial_bin_m: float = 24.0,
    heading_bins: int = 8,
) -> list[int]:
    """Prefer progress and speed while retaining spatial/heading alternatives."""
    valid = np.flatnonzero(np.asarray(eligible, dtype=np.bool_))
    if valid.size == 0:
        return []
    p = np.asarray(progress_m, dtype=np.float64).reshape(-1)
    v = np.asarray(speed_kmh, dtype=np.float64).reshape(-1)
    xyz = np.asarray(pos_xyz, dtype=np.float64).reshape(-1, 3)
    yaw = np.asarray(heading_rad, dtype=np.float64).reshape(-1)
    score = p + 0.025 * v
    order = valid[np.argsort(-score[valid], kind="stable")]
    bin_size = max(1.0, float(spatial_bin_m))
    n_yaw = max(1, int(heading_bins))
    signatures: set[tuple[int, int, int]] = set()
    chosen: list[int] = []
    for idx in order:
        i = int(idx)
        sig = (
            int(math.floor(xyz[i, 0] / bin_size)),
            int(math.floor(xyz[i, 2] / bin_size)),
            int(math.floor(((yaw[i] + math.pi) / (2.0 * math.pi)) * n_yaw)) % n_yaw,
        )
        if sig in signatures:
            continue
        signatures.add(sig)
        chosen.append(i)
        if len(chosen) >= int(top_k):
            break
    if len(chosen) < int(top_k):
        seen = set(chosen)
        for idx in order:
            i = int(idx)
            if i not in seen:
                chosen.append(i)
                seen.add(i)
                if len(chosen) >= int(top_k):
                    break
    return chosen


def _ended_codes(engine: Any) -> torch.Tensor:
    ended = getattr(engine.vec_env, "ended", None)
    if isinstance(ended, torch.Tensor):
        return ended[: engine.envs].to(device=engine.device, dtype=torch.int32)
    return torch.zeros((engine.envs,), device=engine.device, dtype=torch.int32)


def _position_xyz(engine: Any) -> torch.Tensor:
    ld = getattr(engine.vec_env, "live_device", None)
    state = getattr(ld, "s", {}) if ld is not None else {}
    pos = state.get("pos") if isinstance(state, dict) else None
    if isinstance(pos, torch.Tensor) and pos.ndim == 2 and pos.shape[1] >= 3:
        return pos[: engine.envs, :3].to(torch.float32)
    return torch.zeros((engine.envs, 3), device=engine.device, dtype=torch.float32)


def stratified_policy_temperatures(count: int, *, device: torch.device) -> torch.Tensor:
    grid = torch.tensor([0.0, 0.04, 0.08, 0.15, 0.25, 0.40, 0.60], device=device, dtype=torch.float32)
    return grid[torch.arange(max(0, int(count)), device=device) % grid.numel()].unsqueeze(-1)


def policy_actions_to_macro_proposals(cfg: torch.Tensor, actions: torch.Tensor, rows: torch.Tensor) -> None:
    """Compile sampled direct-key proposals into ``macro_step.cuh`` 10-column macro arms.

    Column schema: ``[0: macro_id, 1: cfg_slip, 2: rlink_en, 3: rlink_b44, 4: dual_en,
    5: ov_id, 6: k_period, 7: retap_tick, 8: seg_len, 9: fin_burn_dist]``.
    """
    if rows.numel() == 0:
        return
    selected = actions.index_select(0, rows).to(torch.bool)
    left, right, drift = selected[:, 0], selected[:, 1], selected[:, 2]
    alternator = (torch.arange(rows.numel(), device=rows.device) % 2) == 0
    both_steer = left & right
    turn_l = (left & (~right)) | (both_steer & alternator) | ((~left) & (~right) & drift & alternator)
    turn_r = (right & (~left)) | (both_steer & (~alternator)) | ((~left) & (~right) & drift & (~alternator))
    first = torch.where(
        turn_l, torch.where(drift, M_DRIFT_L, M_STEER_L),
        torch.where(turn_r, torch.where(drift, M_DRIFT_R, M_STEER_R), M_STRAIGHT),
    )
    if selected.shape[1] >= 8:
        first = torch.where(selected[:, 6], M_DRIFT_POP_L, first)
        first = torch.where(selected[:, 7], M_DRIFT_POP_R, first)
    nitro, exceed = selected[:, 3], selected[:, 4]
    ov = torch.where(nitro & exceed, OV_BOTH, torch.where(nitro, OV_NITRO, torch.where(exceed, OV_EXCEED, OV_KEEP))).to(torch.float32)
    cfg[rows, 0] = first.to(torch.float32)
    cfg[rows, 1] = 0.0
    cfg[rows, 2] = 1.0
    cfg[rows, 3] = 0.045
    cfg[rows, 4] = 1.0
    cfg[rows, 5] = ov


class FrontierExplorer:
    """Forward beam exploration from the official start; no finished seed is required."""

    def __init__(self, engine: Any, config: FrontierExploreConfig) -> None:
        self.engine = engine
        self.config = config
        if not 0.0 <= float(config.max_wall_drop_kmh) <= 5.0:
            raise ValueError("Strict frontier mode permits a max wall speed drop only in [0, 5] km/h")
        if int(config.filter_ticks) != 1:
            raise ValueError("Strict frontier mode requires per-8ms-tick filtering (filter_ticks=1)")
        if int(getattr(engine, "tick_ms", 8)) != 8:
            raise ValueError("Strict frontier mode requires 8ms simulator ticks")
        self.out_dir = Path(config.out_dir)
        self.width = min(max(1, int(config.beam_width)), int(engine.envs))
        self.history_depth = max(2, int(config.max_backtracks) + 1)
        self.proposer = MacroBeamSearcher(
            engine,
            segment_ticks=max(8, int(config.segment_ticks)),
            beam_width=int(engine.envs),
            max_wall_ticks=2**30,
            max_wall_drop_kmh=float(config.max_wall_drop_kmh),
        )
        self.rng = np.random.default_rng(int(config.seed))
        self.start_progress_m = -float("inf")
        self.best_progress_m = -float("inf")
        self.best_profile: TrajectoryProfile | None = None
        self.best_finish_ms: int | None = None
        self.candidate_finish_ms: int | None = None
        self.candidate_finish_status: str | None = None
        self._frontier_written = False
        self.resume_finished = False
        self.completed_segments = 0
        self.backtrack_count = 0
        self._last_save_progress = -float("inf")
        self.policy_runtime: PolicyRuntime | None = None
        self.policy_meta: dict[str, Any] = {}
        self.policy_adapter: Any = None

    def _net_progress_m(self, progress_m: float) -> float:
        return float(progress_m) - float(self.start_progress_m)

    def _assert_scattered_frontier_matches(self, layer: FrontierLayer, parent_assign: torch.Tensor) -> None:
        """Fail loudly if a restored parent snapshot no longer matches its recorded route progress."""
        route_dist = getattr(self.engine.vec_env, "route_dist", None)
        if not isinstance(route_dist, torch.Tensor):
            return
        # A loaded seed is currently represented as a prefix, not as a saved live snapshot.
        if self.completed_segments == 0 and any(len(state.actions) for state in layer.states):
            return
        expected = torch.as_tensor(
            [state.progress_m for state in layer.states],
            dtype=torch.float32,
            device=self.engine.device,
        ).index_select(0, parent_assign)
        actual = route_dist[: self.engine.envs].to(torch.float32)
        max_diff = float((actual - expected).abs().max().item()) if actual.numel() else 0.0
        if max_diff > 1e-3:
            raise RuntimeError(
                f"SnapshotPool restored route_dist with max error {max_diff:.6f} m; "
                "frontier parent state is not aligned with its saved progress"
            )

    def _load_policy_prior(self) -> None:
        if not self.config.policy_ckpt:
            return
        policy_path = Path(self.config.policy_ckpt)
        assert_scheme_a_clean(policy_path)
        if not policy_path.is_file():
            raise FileNotFoundError(f"Policy checkpoint not found: {policy_path}")
        runtime = load_policy_runtime(
            policy_path,
            device=self.engine.device,
            webclone=self.engine.webclone,
        )
        description = runtime.description
        if description.action_repeat != 2:
            raise ValueError("frontier_explore policy prior must use action_repeat=2")
        if description.action_schema != KART_MACRO_ACTION_SCHEMA:
            raise ValueError(
                f"Unsupported policy action schema {description.action_schema!r}; "
                f"expected {KART_MACRO_ACTION_SCHEMA!r}"
            )
        self.policy_runtime = runtime
        self.policy_meta = {
            **dict(description.metadata),
            "adapter": description.adapter,
            "model_version": description.model_version,
            "arch": description.architecture,
            "action_repeat": description.action_repeat,
            "key_mode": description.key_mode,
            "obs_dim": description.observation_dim,
            "num_heads": description.action_dim,
            "head_mode": description.head_mode,
            "action_schema": description.action_schema,
        }
        meta = self.policy_meta
        # Physical stepping and observations belong to the simulator side. The
        # runtime only consumes the resulting same-device tensor and emits actions.
        self.policy_adapter = _EngineClosedLoopAdapter(
            self.engine,
            obs_dim=description.observation_dim,
            num_heads=description.action_dim,
            action_repeat=1,
            key_mode=description.key_mode,
            enable_rdown_action=description.action_dim >= 8,
            rdown_sustained_2x8ms=bool(meta.get("rdown_sustained_2x8ms", True)),
            sboost_protect_nitro_ms=float(meta.get("sboost_protect_nitro_ms", 250.0)),
            sboost_dual_rlink_ms=float(meta.get("sboost_dual_rlink_ms", 0.0)),
            grounded_boost_guard=True,
            raceline_json=str(meta.get("raceline_json", "") or ""),
            rl_raceline_json=str(meta.get("raceline_json", "") or ""),
        )

    def _raw_steer_sign(self, actions: np.ndarray) -> float:
        return self._advance_raw_steer_sign(
            0.0,
            False,
            False,
            np.asarray(actions, dtype=np.int32),
        )

    @staticmethod
    def _advance_raw_steer_sign(start: float, prev_l: bool, prev_r: bool, actions: np.ndarray) -> float:
        sign = float(start)
        for row in np.asarray(actions, dtype=np.int32):
            key_l, key_r = int(row[2]), int(row[3])
            want_l, want_r = key_l != 0, key_r != 0
            rdown_l, rdown_r = key_l == 2, key_r == 2
            event_l = (want_l != prev_l) and (not rdown_l)
            if event_l:
                sign = 1.0 if want_l else (-1.0 if prev_r else 0.0)
            cur_l = want_l if event_l else prev_l
            event_r = (want_r != prev_r) or rdown_r
            if event_r:
                sign = -1.0 if want_r else (1.0 if cur_l else 0.0)
            if rdown_l:
                sign = 1.0
            prev_l, prev_r = want_l, want_r
        return sign

    def _prepare_policy_observations(self, parent_indices: np.ndarray, states: list[FrontierState]) -> None:
        if self.policy_runtime is None or self.policy_adapter is None:
            return
        self.policy_runtime.prepare_observations(self.policy_adapter, parent_indices, states)

    def _sample_policy_actions(self, *, decision_index: int, retry: int) -> tuple[torch.Tensor, int]:
        if self.policy_runtime is None or self.policy_adapter is None:
            raise RuntimeError("Policy stepping requested without a loaded model")
        B = self.engine.envs
        fraction = min(0.75, max(0.60, float(self.config.policy_fraction)))
        count = max(1, min(B, int(math.floor(B * fraction + 0.5))))
        rows = torch.div(
            torch.arange(count, device=self.engine.device, dtype=torch.long) * B,
            count,
            rounding_mode="floor",
        ).clamp_(max=B - 1)
        temps = stratified_policy_temperatures(B, device=self.engine.device)
        temps[rows] = stratified_policy_temperatures(count, device=self.engine.device)
        actions = torch.zeros((B, self.policy_runtime.description.action_dim), dtype=torch.uint8, device=self.engine.device)
        self.policy_runtime.sample_actions_into(self.policy_adapter.obs_buf, temps, actions)
        policy_mask = torch.zeros((B,), dtype=torch.bool, device=self.engine.device)
        policy_mask[rows] = True
        structured_rows = torch.nonzero(~policy_mask, as_tuple=False).reshape(-1)
        if structured_rows.numel():
            self._write_structured_actions(actions, structured_rows, decision_index=decision_index, retry=retry)
        self.policy_runtime.constrain_actions(self.policy_adapter.obs_buf, actions)
        return actions, int(count)

    def _write_structured_actions(self, actions: torch.Tensor, rows: torch.Tensor, *, decision_index: int, retry: int) -> None:
        patterns = torch.remainder(rows + int(decision_index) + 3 * int(retry), 8)
        left = (patterns == 0) | (patterns == 2) | (patterns == 3)
        right = (patterns == 1) | (patterns == 2) | (patterns == 4)
        drift = patterns <= 4
        actions[rows, 0] = left.to(torch.uint8)
        actions[rows, 1] = right.to(torch.uint8)
        actions[rows, 2] = drift.to(torch.uint8)
        actions[rows, 3:5] = 0  # structured arms suppress boost inputs while exploring steering/drift
        if actions.shape[1] > 5:
            live = getattr(self.engine.vec_env, "live_device", None)
            n_pack = getattr(live, "n_pack", None) if live is not None else None
            if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 34:
                b50_ready = n_pack[34, : self.engine.envs].index_select(0, rows) > 0.0
                actions[rows, 5] = ((patterns == 5) & b50_ready).to(torch.uint8)
        if actions.shape[1] >= 8:
            actions[rows, 6] = ((patterns == 3) & drift).to(torch.uint8)
            actions[rows, 7] = ((patterns == 4) & drift).to(torch.uint8)

    def _policy_subtick(self, actions: torch.Tensor, active: torch.Tensor, max_wall: torch.Tensor, air: torch.Tensor) -> RolloutTelemetry:
        adapter = self.policy_adapter
        grounded = self.engine.read_grounded_4w()
        live_device = getattr(self.engine.vec_env, "live_device", None)
        n_pack = getattr(live_device, "n_pack", None) if live_device is not None else None
        b50_pre = n_pack[34, : self.engine.envs].clone() if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 34 else None
        wk = adapter.step_policy_actions(actions, active_mask=active)[0]
        air_inc = compute_airborne_boost_starts_torch(wk, grounded, b50_pre_seq=b50_pre).to(torch.int32)
        air = air + air_inc * active.to(torch.int32)
        max_wall = torch.maximum(max_wall, adapter.last_wall_drop_kmh)
        telem = self.engine.read_live_telemetry(recorded_wk=wk.unsqueeze(0))
        telem.wall_ticks = adapter.episode_wall_hits
        telem.rescues = adapter.episode_rescues
        telem.heavy_slams = adapter.episode_heavy_wall_slams
        telem.airborne_starts = air
        telem.max_wall_drop_kmh = max_wall
        telem.recorded_wk = wk.unsqueeze(0)
        return telem

    def _run_closed_loop_policy_segment(
        self,
        *,
        parent_assign: torch.Tensor,
        parent_indices: np.ndarray | None = None,
        states: list[FrontierState],
        active: torch.Tensor,
        max_wall: torch.Tensor,
        air: torch.Tensor,
        segment_ticks: int,
        retry: int,
    ) -> dict[str, Any]:
        """Run policy decisions at 16ms cadence with per-8ms admission pruning."""
        B = self.engine.envs
        adapter = self.policy_adapter
        parent_indices = (
            parent_assign.detach().to(device="cpu", dtype=torch.long).numpy()
            if parent_indices is None else np.asarray(parent_indices, dtype=np.int64)
        )
        self._prepare_policy_observations(parent_indices, states)
        max_wall = max_wall.clone()
        air = air.clone()
        wall_ticks = adapter.episode_wall_hits.clone()
        rescues = adapter.episode_rescues.clone()
        heavy = adapter.episode_heavy_wall_slams.clone()
        recorded_rows: list[torch.Tensor] = []
        finish_seen = torch.zeros((B,), dtype=torch.bool, device=self.engine.device)
        finish_candidates: list[tuple[int, FrontierState]] = []
        final_telem: RolloutTelemetry | None = None
        policy_samples = 0
        ticks_done = 0

        def collect_tick(telem: RolloutTelemetry) -> None:
            nonlocal active, max_wall, air, wall_ticks, rescues, heavy, ticks_done
            nonlocal finish_seen, final_telem
            final_telem = telem
            recorded_rows.append(telem.recorded_wk[0].detach().clone())
            ticks_done += 1
            max_wall = torch.maximum(max_wall, telem.max_wall_drop_kmh.float())
            air = telem.airborne_starts.to(torch.int32)
            wall_ticks = telem.wall_ticks.to(torch.int32)
            rescues = telem.rescues.to(torch.int32)
            heavy = telem.heavy_slams.to(torch.int32)
            done = torch.where(telem.finished, torch.ones_like(wall_ticks), _ended_codes(self.engine))
            clean_finished = (
                telem.finished & (~finish_seen) & (rescues == 0) & (air == 0) & (heavy == 0)
                & (max_wall <= float(self.config.max_wall_drop_kmh))
            )
            finish_seen |= telem.finished
            if bool(clean_finished.any().item()):
                actions_all = torch.stack(recorded_rows, dim=0).detach().cpu().numpy().astype(np.int32)
                for env_i in torch.nonzero(clean_finished, as_tuple=False).reshape(-1).detach().cpu().tolist():
                    parent = states[int(parent_indices[env_i])]
                    race_ms = int(telem.race_ms[env_i].item())
                    race_ticks = int(round(race_ms / max(1, int(self.engine.tick_ms)))) if race_ms > 0 else ticks_done + int(parent.elapsed_ticks)
                    n_tail = max(0, min(actions_all.shape[0], race_ticks - len(parent.actions)))
                    seq = sanitize_want_keys_sub(np.concatenate((parent.actions, actions_all[:n_tail, env_i]), axis=0))
                    finish_candidates.append((race_ms, FrontierState(
                        actions=seq,
                        progress_m=float(telem.prog_m[env_i].item()),
                        max_wall_drop_kmh=float(max_wall[env_i].item()),
                        wall_ticks=int(wall_ticks[env_i].item()),
                        rescues=int(rescues[env_i].item()),
                        airborne_starts=int(air[env_i].item()),
                        elapsed_ticks=len(seq),
                    )))
            active = strict_frontier_mask(
                active=active,
                done_codes=done,
                rescues=rescues,
                airborne_starts=air,
                heavy_slams=heavy,
                max_wall_drop_kmh=max_wall,
                max_allowed_wall_drop_kmh=self.config.max_wall_drop_kmh,
            )

        for decision_index in range(max(1, int(segment_ticks) // 2)):
            if not bool(active.any().item()):
                break
            actions, n_policy = self._sample_policy_actions(decision_index=decision_index, retry=retry)
            policy_samples += n_policy
            telem0 = self._policy_subtick(actions, active, max_wall, air)
            collect_tick(telem0)
            if not bool(active.any().item()):
                break
            # Action-repeat's second sub-tick holds steering and drift, carries
            # repeat-down intent, and releases one-shot boosts after tick zero.
            second = torch.zeros_like(actions)
            second[:, :3].copy_(adapter.held_3.to(torch.uint8))
            if actions.shape[1] >= 8:
                second[:, 6:8].copy_(actions[:, 6:8])
            telem1 = self._policy_subtick(second, active, max_wall, air)
            collect_tick(telem1)

        if final_telem is None:
            raise RuntimeError("Closed-loop segment produced no physics ticks")
        full_record = torch.stack(recorded_rows, dim=0)
        final_telem.recorded_wk = full_record
        final_telem.max_wall_drop_kmh = max_wall
        final_telem.wall_ticks = wall_ticks
        final_telem.rescues = rescues
        final_telem.heavy_slams = heavy
        final_telem.airborne_starts = air
        final_telem.finished = finish_seen
        return {
            "telem": final_telem,
            "actions": full_record,
            "active": active,
            "max_wall": max_wall,
            "air": air,
            "wall_ticks": wall_ticks,
            "rescues": rescues,
            "heavy": heavy,
            "ticks": ticks_done,
            "finish_candidates": finish_candidates,
            "policy_samples": policy_samples,
        }

    def _build_cfg(self, retry: int, global_tick: int) -> torch.Tensor:
        engine = self.engine
        cfg = self.proposer.build_macro_cfg_batch(
            engine.envs,
            has_seed=False,
            rng=self.rng,
            device=engine.device,
        )
        # Deterministic start-line controller, followed by balanced explicit
        # drift/counter-steer and nitro/exceed branches; retry widens target slip jitter.
        cfg[0, 0] = M_GATE_TRACK
        cfg[0, 1] = 0.0
        cfg[0, 2] = 1.0
        cfg[0, 3] = 0.045
        cfg[0, 4] = 1.0
        cfg[0, 5] = float(OV_KEEP)
        cfg[0, 6] = 2.0
        if engine.envs > 1:
            proposal_ids = torch.arange(1, engine.envs, device=engine.device)
            branch = torch.remainder(proposal_ids + int(global_tick) + int(retry) * 3, 12)
            m0 = torch.where(branch == 0, M_DRIFT_L,
                 torch.where(branch == 1, M_DRIFT_R,
                 torch.where(branch == 2, M_CUT_L,
                 torch.where(branch == 3, M_CUT_R,
                 torch.where(branch == 4, M_STEER_L,
                 torch.where(branch == 5, M_STEER_R,
                 torch.where(branch == 6, M_DRIFT_POP_L,
                 torch.where(branch == 7, M_DRIFT_POP_R,
                 torch.where(branch == 8, M_TAP_L, M_TAP_R)))))))))
            ov = torch.where(
                branch % 4 == 0, OV_KEEP,
                torch.where(branch % 4 == 1, OV_NITRO, torch.where(branch % 4 == 2, OV_BOTH, OV_EXCEED)),
            )
            jitter_scale = 0.04 * (1 + max(0, int(retry)))
            slip_val = (0.45 + (torch.rand((proposal_ids.numel(),), device=engine.device) * 2.0 - 1.0) * jitter_scale).clamp(0.30, 0.95)
            cfg[proposal_ids, 0] = m0.float()
            cfg[proposal_ids, 1] = slip_val
            cfg[proposal_ids, 2] = 1.0
            cfg[proposal_ids, 3] = 0.045
            cfg[proposal_ids, 4] = 1.0
            cfg[proposal_ids, 5] = ov.float()
            cfg[proposal_ids, 6] = (2 + (branch % 3)).float()
        return cfg

    def _save_frontier(self, state: FrontierState, *, finished: bool = False) -> Path:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        name = "best_route_8ms.json" if finished else "best_frontier_8ms.json"
        path = self.out_dir / name
        export_8ms_fingering_json(
            path,
            state.actions,
            resolved=self.engine.resolved,
            race_ms=(self.best_finish_ms if finished and self.best_finish_ms else state.elapsed_ticks * int(self.engine.tick_ms)),
            airborne_starts=int(state.airborne_starts),
            wall_ticks=int(state.wall_ticks),
            rescues=int(state.rescues),
            heavy_slams=0,
            max_wall_drop_kmh=float(state.max_wall_drop_kmh),
            source="gpu_engine_self_generated_frontier",
            extra_meta={"strict": True, "frontier_only": not finished, "finished": bool(finished),
                        "progress_m": float(state.progress_m),
                        "net_progress_m": self._net_progress_m(state.progress_m),
                        "elapsed_8ms_ticks": int(state.elapsed_ticks)},
        )
        npz = self.out_dir / ("best_route_8ms.npz" if finished else "best_frontier_8ms.npz")
        tmp_npz = npz.with_suffix(npz.suffix + ".tmp")
        with open(tmp_npz, "wb") as stream:
            np.savez_compressed(
                stream,
                want_keys=np.asarray(state.actions, dtype=np.uint8),
                progress_m=np.float32(state.progress_m),
                elapsed_ticks=np.int64(state.elapsed_ticks),
                max_wall_drop_kmh=np.float32(state.max_wall_drop_kmh),
                rescues=np.int32(state.rescues),
                airborne_starts=np.int32(state.airborne_starts),
            )
        os.replace(tmp_npz, npz)
        meta_path = self.out_dir / ("frontier_meta.json" if not finished else "best_route_meta.json")
        tmp_meta = meta_path.with_suffix(meta_path.suffix + ".tmp")
        tmp_meta.write_text(json.dumps({
            "strict": True,
            "track": self.engine.resolved.track.track_id,
            "kart": self.engine.resolved.kart.kart_id,
            "laps": self.engine.resolved.track.laps,
            "tick_ms": self.engine.tick_ms,
            "progress_m": float(state.progress_m),
            "elapsed_ticks": int(state.elapsed_ticks),
            "max_wall_drop_kmh": float(state.max_wall_drop_kmh),
            "rescues": int(state.rescues),
            "airborne_starts": int(state.airborne_starts),
            "finished": bool(finished),
            "updated_at": __import__("time").strftime("%Y-%m-%d %H:%M:%S"),
        }, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_meta, meta_path)
        if not finished:
            self._frontier_written = True
        self._last_save_progress = float(state.progress_m)
        return path

    def _admit_finish(self, state: FrontierState, verify_js: bool) -> FinishAdmission:
        # A batched row reaching the finish is only a proposal. Re-run its
        # exact recorded keys from the official t=0 reset before admission.
        prof = self.engine.profile_trajectory(state.actions, capture_snapshots=False)
        if (
            prof.done != "finished"
            or prof.rescues != 0
            or prof.airborne_starts != 0
            or prof.heavy_slams != 0
            or prof.max_wall_drop > float(self.config.max_wall_drop_kmh)
        ):
            self.candidate_finish_status = "rejected"
            return FinishAdmission("rejected", reason="clean full-route replay failed")
        target = self.out_dir / "candidate_finish_8ms.json"
        export_8ms_fingering_json(
            target,
            prof.wk,
            resolved=self.engine.resolved,
            race_ms=int(prof.race_ms),
            airborne_starts=int(prof.airborne_starts),
            wall_ticks=int(prof.wall_ticks),
            rescues=int(prof.rescues),
            heavy_slams=int(prof.heavy_slams),
            max_wall_drop_kmh=float(prof.max_wall_drop),
            source="gpu_engine_self_generated_frontier_finish",
            extra_meta={"strict": True, "finished": True,
                        "progress_m": float(prof.prog_m[-1]) if len(prof.prog_m) else float(state.progress_m)},
        )
        self.candidate_finish_ms = int(prof.race_ms)
        gate = self.engine.verify_trajectory(
            target,
            max_wall_ticks=max(int(prof.wall_ticks), 0),
            max_wall_drop_kmh=float(self.config.max_wall_drop_kmh),
            expect_finish=True,
            run_js=bool(verify_js),
        )
        if not gate.fingering_ok:
            return FinishAdmission("rejected", race_ms=int(prof.race_ms), reason=gate.reason or "fingering gate failed")
        if not verify_js:
            self.candidate_finish_status = "candidate_unverified"
            return FinishAdmission(
                "candidate_unverified",
                race_ms=int(prof.race_ms),
                reason="official JavaScript parity was not requested",
            )
        if not gate.passed or not gate.js_zero_ulp:
            self.candidate_finish_status = "js_rejected"
            return FinishAdmission("js_rejected", race_ms=int(prof.race_ms), reason=gate.reason or "official JavaScript parity failed")
        self.best_finish_ms = int(gate.race_ms)
        self.candidate_finish_status = "verified_finish"
        self.best_profile = prof
        clean_finish = FrontierState(
            actions=prof.wk.copy(),
            progress_m=float(prof.prog_m[-1]) if len(prof.prog_m) else float(state.progress_m),
            max_wall_drop_kmh=float(prof.max_wall_drop),
            wall_ticks=int(prof.wall_ticks),
            rescues=int(prof.rescues),
            airborne_starts=int(prof.airborne_starts),
            elapsed_ticks=int(prof.ticks),
        )
        self.best_progress_m = max(self.best_progress_m, self._net_progress_m(clean_finish.progress_m))
        best_route = self._save_frontier(clean_finish, finished=True)
        verified_dir = self.out_dir / "verified_pbs"
        verified_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(best_route, verified_dir / f"frontier_{self.best_finish_ms}ms_8ms.json")
        return FinishAdmission("verified_finish", race_ms=int(gate.race_ms))

    def _try_load_frontier(self, seed_json: str | Path | None) -> FrontierState | None:
        if seed_json is None:
            return None
        assert_scheme_a_clean(seed_json)
        seed_path = Path(seed_json).resolve()
        try:
            seed_path.relative_to(self.out_dir.resolve())
        except ValueError as exc:
            raise ValueError("Frontier resume accepts only this run's self-generated artifacts") from exc
        doc = json.loads(seed_path.read_text(encoding="utf-8"))
        if doc.get("source") not in {
            "gpu_engine_self_generated_frontier",
            "gpu_engine_self_generated_frontier_finish",
        }:
            raise ValueError("Frontier resume rejects non-self-generated trajectories")
        race = doc.get("race") if isinstance(doc.get("race"), dict) else {}
        kart = race.get("kart") if isinstance(race.get("kart"), dict) else {}
        if (
            str(race.get("trackId", "")) != self.engine.resolved.track.track_id
            or int(kart.get("itemId", -1)) != self.engine.resolved.kart.kart_id
            or int(race.get("laps", -1)) != self.engine.resolved.track.laps
        ):
            raise ValueError("Frontier resume track, kart, or lap metadata does not match this run")
        wk, _ = load_seed_want_keys(seed_json, strict=True)
        prof = self.engine.profile_trajectory(wk, capture_snapshots=False)
        if prof.done == "failed" or prof.rescues != 0 or prof.airborne_starts != 0 or prof.heavy_slams != 0 or prof.max_wall_drop > self.config.max_wall_drop_kmh:
            raise ValueError("Frontier resume JSON is not a clean self-generated prefix")
        self.resume_finished = prof.done == "finished"
        if self.resume_finished:
            self.best_profile = prof
        held_keys = compute_final_held_7(prof.wk)
        return FrontierState(
            actions=prof.wk.copy(),
            progress_m=float(prof.prog_m[-1]) if len(prof.prog_m) else 0.0,
            max_wall_drop_kmh=float(prof.max_wall_drop),
            rescues=int(prof.rescues), airborne_starts=int(prof.airborne_starts), elapsed_ticks=int(prof.ticks),
            raw_steer_sign=self._raw_steer_sign(prof.wk),
            held_keys=tuple(int(x) for x in held_keys),
        )

    def run(self, *, verify_js: bool | None = None) -> dict[str, Any]:
        if self.engine is None:
            raise RuntimeError("FrontierExplorer requires an attached KartCudaEngine")
        assert_scheme_a_clean(self.out_dir, self.config.seed_json, self.config.policy_ckpt)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        engine = self.engine
        self._load_policy_prior()
        B = int(engine.envs)
        W = min(self.width, B)
        ticks = max(2, int(self.config.segment_ticks))
        ticks += ticks % 2
        filter_ticks = 1
        verify = self.config.verify_js if verify_js is None else bool(verify_js)
        depth = self.history_depth
        engine.reset(force_official=True)
        engine.snapshots.allocate(W * depth)
        start_telem = engine.read_live_telemetry()
        self.start_progress_m = float(start_telem.prog_m[0].item())
        initial = self._try_load_frontier(self.config.seed_json)
        if initial is None:
            engine.reset(force_official=True)
            initial = FrontierState(np.zeros((0, 7), dtype=np.uint8), self.start_progress_m)
        self.best_progress_m = self._net_progress_m(initial.progress_m)
        if self.resume_finished:
            admission = self._admit_finish(initial, verify)
            finished_verified = admission.verified
            candidate_finished = admission.candidate
            result = {
                "track": engine.resolved.track.track_id,
                "kart": engine.resolved.kart.kart_id,
                "laps": engine.resolved.track.laps,
                "status": "verified_finish" if finished_verified else admission.status,
                "execution_complete": True,
                "finished": bool(finished_verified),
                "candidate_finished": bool(candidate_finished),
                "candidate_finish_ms": self.candidate_finish_ms,
                "candidate_finish_status": self.candidate_finish_status,
                "candidate_finish_json": (
                    str(self.out_dir / "candidate_finish_8ms.json") if self.candidate_finish_ms is not None else None
                ),
                "best_finish_ms": self.best_finish_ms if finished_verified else None,
                "js_zero_ulp": bool(finished_verified),
                "best_progress_m": self._net_progress_m(initial.progress_m),
                "total_length_m": float(engine.finish_line_prog_m),
                "segments_completed": 0,
                "segments_backtracked": 0,
                "candidates_evaluated": 0,
                "frontier_ready": False,
                "suffix_shaving_ready": bool(finished_verified),
                "best_frontier_json": None,
                "best_route_json": str(self.out_dir / "best_route_8ms.json") if finished_verified else None,
                "admission_reason": admission.reason,
            }
            result["exit_code"] = frontier_exit_code(result)
            if finished_verified and self.config.suffix_segments > 0:
                suffix_dir = self.out_dir / "suffix_search"
                suffix = MacroBeamSearcher(
                    engine,
                    segment_ticks=80,
                    beam_width=max(16, self.width),
                    max_wall_ticks=2**30,
                    max_wall_drop_kmh=self.config.max_wall_drop_kmh,
                )
                result["suffix_search"] = suffix.run(
                    out_dir=suffix_dir,
                    seed_json=self.out_dir / "best_route_8ms.json",
                    max_steps=int(self.config.suffix_segments),
                    verify_js=verify,
                    seed=int(self.config.seed) + 17,
                )
            (self.out_dir / "frontier_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            return result
        engine.snapshots.save(0, env_idx=0)
        layer0 = FrontierLayer(0, [initial])
        layers: list[FrontierLayer] = [layer0]
        rng = self.rng
        total_trials = 0
        finished_verified = False
        candidate_finished = False
        admission_reason = ""

        for segment_index in range(max(1, int(self.config.max_segments))):
            layer = layers[-1]
            if not layer.states:
                break
            current_width = len(layer.states)
            retry = min(int(layer.retries), int(self.config.retry_widening))
            parent_indices = np.minimum(
                (np.arange(B, dtype=np.int64) * current_width) // B,
                current_width - 1,
            )
            parent_assign = torch.as_tensor(parent_indices, device=engine.device, dtype=torch.long)
            src_slots = layer.bank_base + parent_assign
            engine.snapshots.scatter(src_slots)
            self._assert_scattered_frontier_matches(layer, parent_assign)
            parent_wall = torch.tensor([s.max_wall_drop_kmh for s in layer.states], device=engine.device, dtype=torch.float32)
            parent_rescue = torch.tensor([s.rescues for s in layer.states], device=engine.device, dtype=torch.int32)
            parent_air = torch.tensor([s.airborne_starts for s in layer.states], device=engine.device, dtype=torch.int32)
            parent_progress = torch.tensor([s.progress_m for s in layer.states], device=engine.device, dtype=torch.float32)
            cfg = None if self.policy_runtime is not None else self._build_cfg(retry, layer.states[0].elapsed_ticks)
            alive = torch.ones((B,), device=engine.device, dtype=torch.bool)
            max_wall = parent_wall.index_select(0, parent_assign)
            parent_wall_ticks = torch.tensor([s.wall_ticks for s in layer.states], device=engine.device, dtype=torch.int32)
            wall_ticks = parent_wall_ticks.index_select(0, parent_assign)
            rescues = parent_rescue.index_select(0, parent_assign)
            air = parent_air.index_select(0, parent_assign)
            heavy = torch.zeros((B,), device=engine.device, dtype=torch.int32)
            done = torch.zeros((B,), device=engine.device, dtype=torch.int32)
            progress = parent_progress.index_select(0, parent_assign)
            speed = torch.zeros((B,), device=engine.device)
            heading = torch.zeros((B,), device=engine.device)
            pos = torch.zeros((B, 3), device=engine.device)
            action_parts: list[np.ndarray] = []
            finish_candidates: list[tuple[int, int]] = []
            candidate_by_finish: list[FrontierState] = []
            finish_seen = torch.zeros((B,), device=engine.device, dtype=torch.bool)
            actual_ticks = 0
            start_tick = int(layer.states[0].elapsed_ticks)
            policy_samples = 0

            policy_segment = None
            if self.policy_runtime is not None:
                policy_segment = self._run_closed_loop_policy_segment(
                    parent_assign=parent_assign,
                    parent_indices=parent_indices,
                    states=layer.states,
                    active=alive,
                    max_wall=max_wall,
                    air=air,
                    segment_ticks=ticks,
                    retry=retry,
                )
                telem = policy_segment["telem"]
                rec_cpu = policy_segment["actions"].detach().to(device="cpu", dtype=torch.uint8).numpy()
                action_parts = [rec_cpu[i].copy() for i in range(int(rec_cpu.shape[0]))]
                actual_ticks = int(policy_segment["ticks"])
                total_trials += B * actual_ticks
                max_wall = policy_segment["max_wall"]
                rescues = policy_segment["rescues"]
                air = policy_segment["air"]
                heavy = policy_segment["heavy"]
                wall_ticks = policy_segment["wall_ticks"]
                alive = policy_segment["active"]
                progress = telem.prog_m.float()
                speed = telem.speed_kmh.float()
                heading = telem.body_yaw_rad.float()
                pos = _position_xyz(engine)
                done = torch.where(telem.finished, torch.ones_like(done), _ended_codes(engine))
                policy_samples = int(policy_segment["policy_samples"])
                for race_ms, candidate in policy_segment["finish_candidates"]:
                    finish_candidates.append((int(race_ms), len(candidate_by_finish)))
                    candidate_by_finish.append(candidate)

            for offset in (() if policy_segment is not None else range(0, ticks, filter_ticks)):
                n_ticks = min(filter_ticks, ticks - offset)
                telem = engine.rollout_macro_batch_8ms(
                    cfg,
                    n_ticks,
                    active_mask=alive,
                    start_tick=start_tick,
                    seg_offset=offset,
                    finish_line_prog=engine.finish_line_prog_m or None,
                    record_wk=True,
                    reset_rdown_state=(start_tick == 0 and offset == 0),
                    solver_fast=True,
                    deactivate_done=True,
                )
                if telem.recorded_wk is None:
                    raise RuntimeError("Frontier exploration requires recorded 8ms want_keys from macro rollout")
                rec = telem.recorded_wk.detach().to(device="cpu", dtype=torch.uint8).numpy()
                action_parts.extend(rec[i].copy() for i in range(int(rec.shape[0])))
                actual_ticks += int(rec.shape[0])
                total_trials += B * int(rec.shape[0])
                max_wall = torch.maximum(max_wall, telem.max_wall_drop_kmh.float())
                rescues = torch.maximum(rescues, telem.rescues.to(torch.int32))
                air = air + telem.airborne_starts.to(torch.int32)
                heavy = heavy + telem.heavy_slams.to(torch.int32)
                wall_ticks = wall_ticks + telem.wall_ticks.to(torch.int32)
                progress = telem.prog_m.float()
                speed = telem.speed_kmh.float()
                heading = telem.body_yaw_rad.float()
                pos = _position_xyz(engine)
                done = torch.where(telem.finished, torch.ones_like(done), _ended_codes(engine))
                newly_finished = telem.finished & (~finish_seen)
                finish_seen |= telem.finished
                finished_rows = torch.nonzero(
                    newly_finished & (rescues == 0) & (air == 0) & (heavy == 0)
                    & (max_wall <= self.config.max_wall_drop_kmh), as_tuple=False
                ).reshape(-1)
                if finished_rows.numel():
                    finished_idx = finished_rows.detach().cpu().tolist()
                    full_wk_k = np.stack(action_parts, axis=0)
                    for env_i in finished_idx:
                        prefix = layer.states[int(parent_indices[env_i])].actions
                        race_ms = int(telem.race_ms[env_i].item())
                        race_ticks = int(round(race_ms / max(1, int(engine.tick_ms)))) if race_ms > 0 else start_tick + actual_ticks
                        segment_ticks = max(0, min(full_wk_k.shape[0], race_ticks - len(prefix)))
                        segment_actions = full_wk_k[:segment_ticks, env_i, :].astype(np.int32)
                        seq = sanitize_want_keys_sub(np.concatenate((prefix, segment_actions), axis=0))
                        candidate = FrontierState(
                            actions=seq,
                            progress_m=float(progress[env_i].item()),
                            max_wall_drop_kmh=float(max_wall[env_i].item()),
                            wall_ticks=int(wall_ticks[env_i].item()),
                            rescues=int(rescues[env_i].item()),
                            airborne_starts=int(air[env_i].item()),
                            elapsed_ticks=len(seq),
                        )
                        finish_candidates.append((race_ms, len(candidate_by_finish)))
                        candidate_by_finish.append(candidate)
                eligible = strict_frontier_mask(
                    active=alive,
                    done_codes=done,
                    rescues=rescues,
                    airborne_starts=air,
                    heavy_slams=heavy,
                    max_wall_drop_kmh=max_wall,
                    max_allowed_wall_drop_kmh=self.config.max_wall_drop_kmh,
                )
                alive = eligible
                if not bool(alive.any().item()):
                    break
            has_survivors = bool(alive.any().item())
            if has_survivors:
                # Save the next clean frontier before an exact t=0 finish
                # replay resets the simulator state.
                eligible_np = alive.detach().cpu().numpy().astype(np.bool_)
                p_np = progress.detach().cpu().numpy()
                # The route coordinate is cumulative. Do not replace a useful
                # beam with children that all moved behind its best reached
                # point; retry/backtrack that same boundary instead.
                prior_best_m = max(float(state.progress_m) for state in layer.states)
                eligible_np &= nonregressing_frontier_mask(
                    torch.as_tensor(p_np, dtype=torch.float32), prior_best_m
                ).cpu().numpy()
                s_np = speed.detach().cpu().numpy()
                h_np = heading.detach().cpu().numpy()
                xyz_np = pos.detach().cpu().numpy()
                chosen = diverse_frontier_indices(
                    p_np, s_np, xyz_np, h_np, eligible_np,
                    top_k=W, spatial_bin_m=self.config.spatial_bin_m,
                    heading_bins=self.config.heading_bins,
                )
                has_survivors = bool(chosen)
                if not has_survivors:
                    best_candidate_m = float(np.max(p_np[alive.detach().cpu().numpy()])) if bool(alive.any().item()) else float("nan")
                    print(
                        f"frontier segment={segment_index + 1} no_progress clean={int(alive.sum().item())} "
                        f"candidate_m={best_candidate_m:.1f} floor_m={prior_best_m:.1f} retry={retry}",
                        flush=True,
                    )
                if has_survivors:
                    next_base = (
                        layers.pop(0).bank_base if len(layers) >= depth
                        else next(base for base in range(0, depth * W, W)
                                  if base not in {item.bank_base for item in layers})
                    )
                    engine.snapshots.gather(chosen, [next_base + i for i in range(len(chosen))])
                    full_actions = np.stack(action_parts, axis=0)
                    new_states: list[FrontierState] = []
                    for env_i in chosen:
                        parent_i = int(parent_indices[env_i])
                        parent = layer.states[parent_i]
                        wk = sanitize_want_keys_sub(np.concatenate((parent.actions, full_actions[:, env_i, :].astype(np.int32)), axis=0))
                        next_state = FrontierState(
                            actions=wk,
                            progress_m=float(p_np[env_i]),
                            max_wall_drop_kmh=float(max_wall[env_i].item()),
                            wall_ticks=int(wall_ticks[env_i].item()),
                            rescues=int(rescues[env_i].item()),
                            airborne_starts=int(air[env_i].item()),
                            elapsed_ticks=start_tick + actual_ticks,
                            pos_x=float(xyz_np[env_i, 0]),
                            pos_z=float(xyz_np[env_i, 2]),
                            heading_rad=float(h_np[env_i]),
                            raw_steer_sign=self._advance_raw_steer_sign(
                                parent.raw_steer_sign,
                                bool(parent.held_keys[2]),
                                bool(parent.held_keys[3]),
                                full_actions[:, env_i, :],
                            ),
                            held_keys=tuple(int(x) for x in compute_final_held_7(
                                full_actions[:, env_i, :].astype(np.int32),
                                init_held=np.asarray(parent.held_keys, dtype=np.int32),
                            )),
                        )
                        new_states.append(next_state)
                        net_progress = self._net_progress_m(next_state.progress_m)
                        if net_progress > self.best_progress_m:
                            self.best_progress_m = net_progress
                            self._save_frontier(next_state)
                    layers.append(FrontierLayer(next_base, new_states))
                    self.completed_segments += 1
                    print(
                        f"frontier segment={segment_index + 1} progress_m={max(s.progress_m for s in new_states):.1f} "
                        f"clean={len(new_states)} best_m={self.best_progress_m:.1f} retry={retry} policy_rows={policy_samples}",
                        flush=True,
                    )

            if candidate_by_finish:
                finish_order = sorted(range(len(candidate_by_finish)), key=lambda i: finish_candidates[i][0])
                for candidate_index in finish_order:
                    admission = self._admit_finish(candidate_by_finish[candidate_index], verify)
                    admission_reason = admission.reason
                    if admission.candidate:
                        candidate_finished = True
                    if admission.verified:
                        finished_verified = True
                        break
                    # Candidates are sorted by race time. Without JS parity, the
                    # first clean full-route replay is the fastest candidate and
                    # must remain pending rather than being silently rejected.
                    if admission.status == "candidate_unverified":
                        break
            if finished_verified:
                break

            if not has_survivors:
                if layer.retries < int(self.config.retry_widening):
                    layer.retries += 1
                    continue
                if len(layers) > 1 and self.backtrack_count < int(self.config.max_backtracks):
                    layers.pop()
                    self.backtrack_count += 1
                    layers[-1].retries += 1
                    continue
                break

        seeded_frontier = self.config.seed_json is not None and not self.resume_finished
        frontier_ready = bool(self._frontier_written or seeded_frontier)
        frontier_path = _best_frontier_artifact_path(
            self.out_dir,
            wrote_frontier=self._frontier_written,
            seed_json=self.config.seed_json if seeded_frontier else None,
        )
        if finished_verified:
            status = "verified_finish"
        elif self.candidate_finish_status == "candidate_unverified":
            status = "candidate_unverified"
        elif self.candidate_finish_status == "js_rejected":
            status = "js_rejected"
        elif frontier_ready:
            status = "frontier_ready"
        else:
            status = "no_progress"

        result = {
            "track": engine.resolved.track.track_id,
            "kart": engine.resolved.kart.kart_id,
            "laps": engine.resolved.track.laps,
            "status": status,
            "execution_complete": True,
            "finished": bool(finished_verified),
            "candidate_finished": bool(candidate_finished),
            "candidate_finish_ms": self.candidate_finish_ms,
            "candidate_finish_status": self.candidate_finish_status,
            "candidate_finish_json": (
                str(self.out_dir / "candidate_finish_8ms.json") if self.candidate_finish_ms is not None else None
            ),
            "js_zero_ulp": bool(finished_verified),
            "frontier_ready": frontier_ready,
            "best_finish_ms": self.best_finish_ms,
            "best_progress_m": max(self.best_progress_m, max((self._net_progress_m(s.progress_m) for s in layers[-1].states), default=-float("inf"))),
            "total_length_m": float(engine.finish_line_prog_m),
            "segments_completed": int(self.completed_segments),
            "segments_backtracked": int(self.backtrack_count),
            "candidates_evaluated": int(total_trials),
            "max_wall_drop_kmh": float(self.config.max_wall_drop_kmh),
            "rescues": 0,
            "airborne_starts": 0,
            "best_frontier_json": str(frontier_path) if frontier_ready else None,
            "best_route_json": str(self.out_dir / "best_route_8ms.json") if finished_verified else None,
            "suffix_shaving_ready": bool(finished_verified),
            "admission_reason": admission_reason,
            "policy_prior": ({
                "checkpoint": str(self.config.policy_ckpt),
                "head_mode": self.policy_meta.get("head_mode", ""),
                "action_repeat": int(self.policy_meta.get("action_repeat", 0)),
                "fraction": float(min(0.75, max(0.60, float(self.config.policy_fraction)))),
            } if self.policy_runtime is not None else None),
        }
        result["exit_code"] = frontier_exit_code(result)
        (self.out_dir / "frontier_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        if finished_verified and self.config.suffix_segments > 0:
            suffix_dir = self.out_dir / "suffix_search"
            suffix = MacroBeamSearcher(
                engine,
                segment_ticks=80,
                beam_width=max(16, self.width),
                max_wall_ticks=2**30,
                max_wall_drop_kmh=self.config.max_wall_drop_kmh,
            )
            suffix_result = suffix.run(
                out_dir=suffix_dir,
                seed_json=self.out_dir / "best_route_8ms.json",
                max_steps=int(self.config.suffix_segments),
                verify_js=verify,
                seed=int(self.config.seed) + 17,
            )
            result["suffix_search"] = suffix_result
            (self.out_dir / "frontier_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        return result
