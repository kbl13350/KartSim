"""Map- and kart-agnostic segment search with clean-finish admission."""
from __future__ import annotations

import json
import math
import os
import random
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import torch

from .engine import (
    KartCudaEngine,
    SnapshotPool,
    TrajectoryProfile,
    compute_wk_sha256,
    export_8ms_fingering_json,
    load_seed_want_keys,
    sanitize_want_keys_sub,
)
from .track_kart import assert_scheme_a_clean

OPERATOR_NAMES = ("key_edge_mutate", "kuaila_rdown", "rlink_chain", "apex_rebuild", "drag_boost_chain")
_SUBTICK_EFF_EPS_MS = 1e-3


def segment_resources_admissible(
    candidate_nitro: torch.Tensor,
    candidate_gauge: torch.Tensor,
    ref_nitro: float,
    ref_gauge: float,
) -> torch.Tensor:
    """Gate candidates on retained nitro and drift gauge resources."""
    return (candidate_nitro.to(torch.float32) >= float(ref_nitro)) & (
        candidate_gauge.to(torch.float32) >= float(ref_gauge) - 250.0
    )


def light_wall_admissible(profile: Any, *, max_wall_ticks: int = 24, max_wall_drop_kmh: float = 5.0) -> bool:
    return bool(profile.done == "finished" and int(profile.wall_ticks) <= int(max_wall_ticks)
                and int(profile.heavy_slams) == 0 and float(profile.max_wall_drop) <= float(max_wall_drop_kmh)
                and int(profile.rescues) == 0 and int(profile.airborne_starts) == 0)


@dataclass(frozen=True)
class BleedingSegment:
    segment_id: str
    start_tick: int
    end_tick: int
    kind: str
    turn_sign: int
    peak_slip_deg: float
    speed_drop: float
    mean_speed: float
    nitro_deficit: float
    curvature_score: float
    bleeding_score: float


def discover_bleeding_segments(
    profile: TrajectoryProfile,
    *,
    raceline: Any = None,
    min_segment_ticks: int = 40,
    max_segment_ticks: int = 240,
    context_pre_ticks: int = 24,
    context_post_ticks: int = 24,
    max_segments: int = 24,
) -> list[BleedingSegment]:
    """Find high-slip/low-speed corners and boost-starved straights from one profile."""
    n = min(int(profile.ticks), len(profile.speed_kmh), len(profile.slip_rad))
    if n <= 0 or max_segments <= 0:
        return []
    lo_len, hi_len = max(1, int(min_segment_ticks)), max(1, int(max_segment_ticks))
    speed = np.asarray(profile.speed_kmh[:n], dtype=np.float32)
    slip = np.abs(np.rad2deg(np.asarray(profile.slip_rad[:n], dtype=np.float32)))
    yaw = np.asarray(profile.omega_y[:n], dtype=np.float32) if profile.omega_y is not None else np.gradient(np.unwrap(profile.body_yaw_rad[:n])).astype(np.float32)
    curvature = np.abs(yaw)
    nitro = np.asarray(profile.nitro_count[:n], dtype=np.float32)
    gauge = np.asarray(profile.drift_gauge[:n], dtype=np.float32)
    kap = np.zeros(n, dtype=np.float32)
    lateral = np.zeros(n, dtype=np.float32)
    if raceline is not None and len(getattr(raceline, "pos_xz", [])):
        pos = np.asarray(profile.pos_xyz[:n], dtype=np.float32)
        line = np.asarray(raceline.pos_xz, dtype=np.float32)
        if pos.shape[1] >= 3:
            xz = pos[:, [0, 2]]
        else:
            xz = pos[:, :2]
        nearest = np.argmin(np.sum((xz[:, None, :] - line[None, :, :]) ** 2, axis=2), axis=1)
        kap = np.abs(np.asarray(raceline.kappa, dtype=np.float32)[nearest])
        lateral = np.sqrt(np.sum((xz - line[nearest]) ** 2, axis=1))
    # Robust local reference separates genuine speed bleed from gradual acceleration.
    smooth = np.convolve(speed, np.ones(31, dtype=np.float32) / 31.0, mode="same")
    speed_loss = np.maximum(0.0, smooth - speed)
    curv_scale = max(float(np.percentile(curvature, 80)), 1e-4)
    slip_scale = max(float(np.percentile(slip, 80)), 1.0)
    nitro_ref = max(float(np.percentile(nitro, 80)), 1.0)
    gauge_ref = max(float(np.percentile(gauge, 80)), 1.0)
    corner_signal = (curvature / curv_scale + slip / slip_scale + kap / max(float(np.percentile(kap, 80)), 1e-5) + lateral / max(float(np.percentile(lateral, 80)), 1.0) + speed_loss / max(float(np.percentile(speed_loss, 80)), 1.0))
    straight_signal = (np.maximum(0.0, 1.0 - curvature / curv_scale) + np.maximum(0.0, 1.0 - slip / slip_scale) + np.maximum(0.0, 1.0 - nitro / nitro_ref) + np.maximum(0.0, 1.0 - gauge / gauge_ref))
    # Candidate windows are built from locally strong samples and expanded by context.
    candidates: list[tuple[float, int, int, str]] = []
    for kind, signal, threshold in (("corner", corner_signal, float(np.percentile(corner_signal, 65))), ("straight", straight_signal, float(np.percentile(straight_signal, 72)))):
        mask = signal >= threshold
        if kind == "corner":
            mask |= (slip >= np.percentile(slip, 70)) & (speed_loss >= np.percentile(speed_loss, 55))
        else:
            mask |= (curvature <= np.percentile(curvature, 35)) & ((nitro < nitro_ref * 0.55) | (gauge < gauge_ref * 0.55))
        t = 0
        while t < n:
            if not mask[t]:
                t += 1
                continue
            e = t + 1
            while e < n and mask[e]:
                e += 1
            if e - t >= max(8, lo_len // 3):
                a = max(0, t - int(context_pre_ticks))
                b = min(n, e + int(context_post_ticks))
                if b - a > hi_len:
                    center = (a + b) // 2
                    a, b = max(0, center - hi_len // 2), min(n, center + (hi_len + 1) // 2)
                if b - a >= lo_len:
                    candidates.append((float(np.mean(signal[t:e])), a, b, kind))
            t = e
    candidates.sort(key=lambda row: (-row[0], row[1], row[3]))
    kept: list[BleedingSegment] = []
    for _, a, b, kind in candidates:
        if any(a < s.end_tick and b > s.start_tick for s in kept):
            continue
        sl = slice(a, b)
        turn = float(np.mean(yaw[sl]))
        peak_slip = float(np.max(slip[sl]))
        drop = float(np.max(speed_loss[sl]))
        mean_speed = float(np.mean(speed[sl]))
        ndef = max(0.0, nitro_ref - float(np.mean(nitro[sl]))) + max(0.0, gauge_ref - float(np.mean(gauge[sl]))) / max(gauge_ref, 1.0) * nitro_ref
        cscore = float(np.mean(curvature[sl]) + np.mean(kap[sl]) + np.mean(lateral[sl]) * 0.01)
        score = max(1e-6, (peak_slip + drop + cscore * max(mean_speed, 1.0) + ndef * 0.02) * math.sqrt(b - a))
        kept.append(BleedingSegment(f"{kind}-{a}-{b}", a, b, kind, 1 if turn >= 0 else -1, peak_slip, drop, mean_speed, ndef, cscore, score))
        if len(kept) >= int(max_segments):
            break
    if not kept:
        width = min(hi_len, n)
        width = min(n, max(min(lo_len, n), width))
        if width > 0:
            count = min(int(max_segments), max(1, math.ceil(n / width)))
            edges = np.linspace(0, n, count + 1, dtype=np.int64)
            for i in range(count):
                a, b = int(edges[i]), int(edges[i + 1])
                if b - a < min(lo_len, n):
                    a = max(0, b - min(lo_len, n))
                if b > a:
                    sl = slice(a, b)
                    kept.append(BleedingSegment(f"fallback-{a}-{b}", a, b, "straight", 1 if float(np.mean(yaw[sl])) >= 0 else -1, float(np.max(slip[sl])), float(np.max(speed_loss[sl])), float(np.mean(speed[sl])), 0.0, float(np.mean(curvature[sl])), max(1e-6, float(np.mean(speed[sl])) * math.sqrt(b - a))))
    return sorted(kept, key=lambda s: s.start_tick)


@dataclass
class BanditArm:
    segment_id: str
    operator: str
    pulls: int = 0
    total_reward_ms: float = 0.0
    recent_reward_ema: float = 0.0
    zero_gain_streak: int = 0
    prior_bleeding: float = 0.0
    prior_late: float = 0.0
    success_count: int = 0
    best_single_gain_ms: float = 0.0
    last_pull_iter: int = -1
    alpha_prior: float = 1.0
    beta_prior: float = 1.0

    @property
    def key(self) -> str:
        return f"{self.segment_id}:{self.operator}"


class MultiArmedBanditScheduler:
    """UCB scheduler with bleeding priors, streak cooldown, and optional Thompson draws."""

    def __init__(self, segments: Sequence[BleedingSegment], *, use_thompson: bool = False, zero_streak_decay: float = 0.82, seed: int = 0, total_ticks: int | None = None) -> None:
        self.use_thompson = bool(use_thompson)
        self.zero_streak_decay = float(np.clip(zero_streak_decay, 0.05, 1.0))
        self.iteration = 0
        self.best_race_ms: int | None = None
        self.rng = random.Random(seed)
        inferred_ticks = max((s.end_tick for s in segments), default=1)
        lap_ticks = max(1, int(total_ticks if total_ticks is not None else inferred_ticks))
        self.arms = [
            BanditArm(
                s.segment_id, op, prior_bleeding=float(s.bleeding_score),
                prior_late=float(np.clip(s.start_tick / lap_ticks, 0.0, 1.0)),
            )
            for s in segments for op in OPERATOR_NAMES
        ]
        self._normalize_priors()

    def _normalize_priors(self) -> None:
        top = max((a.prior_bleeding for a in self.arms), default=1.0) or 1.0
        for arm in self.arms:
            arm.alpha_prior = 1.0 + min(4.0, arm.prior_bleeding / top * 4.0)
            arm.beta_prior = 1.0

    def select(self) -> tuple[BanditArm, float]:
        if not self.arms:
            raise RuntimeError("No segment/operator arms are available")
        total = sum(a.pulls for a in self.arms) + 1
        scores = []
        for arm in self.arms:
            mean = (arm.total_reward_ms + arm.alpha_prior * 8.0) / max(1.0, arm.pulls + arm.alpha_prior + arm.beta_prior)
            explore = math.sqrt(2.0 * math.log(total + 1) / (arm.pulls + 1))
            prior = min(1.0, arm.prior_bleeding / max(1e-12, max((x.prior_bleeding for x in self.arms), default=1.0)))
            score = (self.rng.betavariate(arm.alpha_prior + arm.success_count, arm.beta_prior + arm.zero_gain_streak) * max(1.0, mean) if self.use_thompson else mean + 12.0 * explore) * (0.65 + 0.7 * prior)
            score += 2.0 * arm.recent_reward_ema
            score *= 1.0 + 0.05 * float(np.clip(arm.prior_late, 0.0, 1.0))
            score *= self.zero_streak_decay ** arm.zero_gain_streak
            scores.append(score)
        idx = max(range(len(scores)), key=lambda i: (scores[i], -i))
        return self.arms[idx], float(scores[idx])

    def record(self, arm: BanditArm, gain_ms: float) -> None:
        gain = max(0.0, float(gain_ms))
        arm.pulls += 1
        arm.last_pull_iter = self.iteration
        arm.total_reward_ms += gain
        arm.recent_reward_ema = gain if arm.pulls == 1 else 0.7 * arm.recent_reward_ema + 0.3 * gain
        if gain > 0:
            arm.success_count += 1
            arm.best_single_gain_ms = max(arm.best_single_gain_ms, gain)
            arm.zero_gain_streak = 0
        else:
            arm.zero_gain_streak += 1
        self.iteration += 1

    def operator_contribution_ranking(self) -> list[dict[str, Any]]:
        rows = []
        for op in OPERATOR_NAMES:
            arms = [a for a in self.arms if a.operator == op]
            rows.append({"operator": op, "total_reward_ms": sum(a.total_reward_ms for a in arms), "success_count": sum(a.success_count for a in arms), "pulls": sum(a.pulls for a in arms)})
        return sorted(rows, key=lambda row: (-row["total_reward_ms"], -row["success_count"], row["operator"]))

    def to_dict(self, best_race_ms: int | None = None) -> dict[str, Any]:
        data = {"iteration": self.iteration, "use_thompson": self.use_thompson, "zero_streak_decay": self.zero_streak_decay, "arms": [asdict(a) for a in self.arms]}
        race = self.best_race_ms if best_race_ms is None else best_race_ms
        if race is not None:
            data["best_race_ms"] = int(race)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "MultiArmedBanditScheduler":
        obj = cls([], use_thompson=bool(data.get("use_thompson", False)), zero_streak_decay=float(data.get("zero_streak_decay", 0.82)))
        obj.iteration = int(data.get("iteration", 0))
        obj.best_race_ms = int(data["best_race_ms"]) if data.get("best_race_ms") is not None else None
        obj.arms = [BanditArm(**{k: v for k, v in row.items() if k in BanditArm.__dataclass_fields__}) for row in data.get("arms", [])]
        return obj

    def save_state(self, path: str | Path, *, best_race_ms: int | None = None) -> Path:
        dst = Path(path)
        assert_scheme_a_clean(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(dst.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(best_race_ms), indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, dst)
        return dst

    @classmethod
    def load_state(cls, path: str | Path) -> "MultiArmedBanditScheduler":
        p = Path(path)
        assert_scheme_a_clean(p)
        return cls.from_dict(json.loads(p.read_text(encoding="utf-8")))


def _sanitize_want_keys_batch(rows: np.ndarray, prev_row: np.ndarray | None = None) -> np.ndarray:
    """Vectorized counterpart of sanitize_want_keys_sub over candidate batches."""
    out = np.asarray(rows, dtype=np.int32).copy()
    if out.shape[-2] == 0:
        return out
    np.clip(out[..., 0], 0, 2, out=out[..., 0])
    out[..., 1] = (out[..., 1] != 0).astype(np.int32)
    np.clip(out[..., 2], 0, 2, out=out[..., 2])
    np.clip(out[..., 3], 0, 2, out=out[..., 3])
    out[..., 4] = (out[..., 4] != 0).astype(np.int32)
    np.clip(out[..., 5], 0, 3, out=out[..., 5])
    np.clip(out[..., 6], 0, 3, out=out[..., 6])
    if prev_row is None:
        held0 = np.zeros((*out.shape[:-2], 1, 7), dtype=np.int32)
    else:
        prev = np.asarray(prev_row, dtype=np.int32)
        held0 = np.broadcast_to(prev.reshape((*((1,) * (out.ndim - 2)), 1, 7)), (*out.shape[:-2], 1, 7))
    prev = np.concatenate((held0, out[..., :-1, :]), axis=-2)
    p_up = prev[..., 0] != 0
    out[..., 0] = np.where((out[..., 0] == 2) & (~p_up), 1, out[..., 0])
    p_rt = prev[..., 3] != 0
    right = np.where((out[..., 3] == 2) & (~p_rt), 1, out[..., 3])
    saw_right_down = (right == 2) | ((right == 1) & (~p_rt))
    p_lt = prev[..., 2] != 0
    out[..., 2] = np.where((out[..., 2] == 2) & (~p_lt) & (~saw_right_down), 1, out[..., 2])
    out[..., 3] = right
    for col in (5, 6):
        held = (prev[..., col] == 1) | (prev[..., col] == 2)
        out[..., col] = np.where((out[..., col] == 2) & (~held), 1, out[..., col])
    return out


def _shift_event_edge(base: np.ndarray, edge: Any, shift: int) -> np.ndarray:
    """Apply search's sparse-edge shift without repeated per-row normalization."""
    out = np.asarray(base, dtype=np.int32).copy()
    width = len(out)
    delta = int(shift)
    if delta == 0 or width < 4:
        return out
    new_tick = max(1, min(width - 2, int(edge.tick) + delta))
    if edge.kind.startswith("pulse_"):
        fill = 1 if edge.col in (0, 2, 3) else 0
        out[edge.tick, edge.col] = fill
        out[new_tick, edge.col] = edge.new_val
    elif edge.kind == "block_drift":
        duration = max(1, int(edge.end_tick) - int(edge.tick))
        new_end = min(width - 1, new_tick + duration)
        out[edge.tick:edge.end_tick, 4] = 0
        out[new_tick:new_end, 4] = 1
        if 0 <= edge.aux_tick < width:
            out[edge.aux_tick, 0] = 1
            moved_aux = min(width - 1, max(1, edge.aux_tick + delta))
            out[moved_aux, 0] = 2
    elif edge.kind == "step_edge":
        if delta < 0:
            out[new_tick:edge.tick, edge.col] = edge.new_val
        else:
            out[edge.tick:new_tick, edge.col] = edge.old_val
    return out


def _dedupe_batch(rows: Sequence[np.ndarray], base: np.ndarray, count: int) -> np.ndarray:
    if not rows:
        return np.empty((0,) + np.asarray(base).shape, dtype=np.uint8)
    batch = np.asarray(rows, dtype=np.int32)
    if batch.ndim != 3 or batch.shape[1:] != np.asarray(base).shape:
        raise ValueError(f"Expected candidate batch shape (N, {np.asarray(base).shape}), got {batch.shape}")
    cleaned_batch = _sanitize_want_keys_batch(batch)
    clean_base = _sanitize_want_keys_batch(np.asarray(base, dtype=np.int32))
    out: list[np.ndarray] = []
    seen: set[bytes] = set()
    base_sig = clean_base.tobytes()
    for clean in cleaned_batch:
        sig = clean.tobytes()
        if sig != base_sig and sig not in seen:
            out.append(clean)
            seen.add(sig)
        if len(out) >= count:
            break
    if not out:
        return np.empty((0,) + np.asarray(base).shape, dtype=np.uint8)
    return np.stack(out[:max(0, int(count))]).astype(np.uint8)


def _grounded_candidates(rows: np.ndarray, profile: TrajectoryProfile, start: int) -> np.ndarray:
    arr = np.asarray(rows, dtype=np.int32).copy()
    if arr.ndim != 3 or arr.shape[-1] != 7 or arr.shape[0] == 0:
        return arr.astype(np.uint8)
    g4 = np.asarray(profile.grounded_4w[start : start + arr.shape[1]], dtype=bool)
    if g4.size < arr.shape[1]:
        g4 = np.pad(g4, (0, arr.shape[1] - g4.size), constant_values=True)
    batch_size, width = arr.shape[:2]
    actions = arr
    held = np.broadcast_to(
        np.asarray(profile.wk[max(0, start - 1)], dtype=np.int32), (batch_size, 7),
    ).copy()
    # Vectorized across candidate lanes. Only the time axis is stepped so
    # held-key state follows the exact sequential codec semantics.
    for tick in range(width):
        action = actions[:, tick, :]
        slip_tick = min(start + tick, max(0, len(profile.slip_rad) - 1))
        p_up = held[:, 0] != 0
        p_lt = held[:, 2] != 0
        p_rt = held[:, 3] != 0

        action[:, 0] = np.where((action[:, 0] == 2) & (~p_up), 1, action[:, 0])
        action[:, 3] = np.where((action[:, 3] == 2) & (~p_rt), 1, action[:, 3])
        saw_rt_down = (action[:, 3] == 2) | ((action[:, 3] == 1) & (~p_rt))
        action[:, 2] = np.where((action[:, 2] == 2) & (~p_lt) & (~saw_rt_down), 1, action[:, 2])
        for col in (5, 6):
            p_col = (held[:, col] == 1) | (held[:, col] == 2)
            action[:, col] = np.where((action[:, col] == 2) & (~p_col), 1, action[:, col])

        air = not bool(g4[tick])
        if air:
            action[:, 0] = np.where(action[:, 0] == 2, 1, action[:, 0])
            for col in (5, 6):
                held_boost = held[:, col] != 0
                starts = (action[:, col] == 2) | (action[:, col] == 3) | ((action[:, col] == 1) & (~held_boost))
                action[:, col] = np.where(starts, held_boost.astype(np.int32), action[:, col])

        np.clip(action[:, 0], 0, 2, out=action[:, 0])
        action[:, 1] = (action[:, 1] != 0).astype(np.int32)
        np.clip(action[:, 2], 0, 2, out=action[:, 2])
        np.clip(action[:, 3], 0, 2, out=action[:, 3])
        action[:, 4] = (action[:, 4] != 0).astype(np.int32)
        np.clip(action[:, 5], 0, 3, out=action[:, 5])
        np.clip(action[:, 6], 0, 3, out=action[:, 6])

        p_up = held[:, 0] != 0
        action[:, 0] = np.where((action[:, 0] == 2) & (~p_up), 1, action[:, 0])
        p_rt = held[:, 3] != 0
        action[:, 3] = np.where((action[:, 3] == 2) & (~p_rt), 1, action[:, 3])
        saw_rt_down = (action[:, 3] == 2) | ((action[:, 3] == 1) & (~p_rt))
        p_lt = held[:, 2] != 0
        action[:, 2] = np.where((action[:, 2] == 2) & (~p_lt) & (~saw_rt_down), 1, action[:, 2])
        for col in (5, 6):
            p_col = (held[:, col] == 1) | (held[:, col] == 2)
            action[:, col] = np.where((action[:, col] == 2) & (~p_col), 1, action[:, col])
        held = action.copy()
    return actions.astype(np.uint8, copy=False)


def _single_edge_mutations(
    base: np.ndarray,
    prev: np.ndarray,
    *,
    quota: int,
    seed: int = 0,
) -> list[np.ndarray]:
    """Create only one-edge shifts or one-frame pulses for stable long replays."""
    from . import search

    source = np.asarray(base, dtype=np.int32)
    if source.ndim != 2 or source.shape[1] != 7 or len(source) == 0 or quota <= 0:
        return []
    initial = np.asarray(prev, dtype=np.int32).reshape(7)
    base_signature = source.tobytes()
    raw_rows: list[np.ndarray] = []
    seen: set[bytes] = {base_signature}

    def add(candidate: np.ndarray) -> None:
        candidate = np.asarray(candidate, dtype=np.int32)
        changed_ticks = np.flatnonzero(np.any(candidate != source, axis=1))
        if len(changed_ticks) == 0 or len(changed_ticks) > 2:
            return
        signature = candidate.tobytes()
        if signature not in seen:
            seen.add(signature)
            raw_rows.append(candidate.copy())

    def finish() -> list[np.ndarray]:
        if not raw_rows:
            return []
        cleaned_rows = _sanitize_want_keys_batch(np.stack(raw_rows), prev_row=initial)
        result: list[np.ndarray] = []
        signatures: set[bytes] = set()
        for cleaned in cleaned_rows:
            changed_ticks = np.flatnonzero(np.any(cleaned != source, axis=1))
            signature = cleaned.tobytes()
            if 0 < len(changed_ticks) <= 2 and signature not in signatures:
                signatures.add(signature)
                result.append(cleaned)
                if len(result) >= int(quota):
                    break
        return result

    events = search.extract_sparse_event_edges(source, 0, len(source), max_edges=max(24, int(quota)))
    raw_target = max(int(quota) + 8, int(math.ceil(int(quota) * 1.25)))
    for edge in events:
        for shift in (-2, -1, 1, 2):
            add(_shift_event_edge(source, edge, shift))
            if len(raw_rows) >= raw_target:
                return finish()

    rng = np.random.default_rng(int(seed))
    ticks = rng.permutation(len(source))
    cols = rng.permutation(7)
    for tick in ticks:
        for col in cols:
            candidate = source.copy()
            old = int(candidate[tick, col])
            if col in (5, 6):
                candidate[tick, col] = 0 if old else 3
            elif col == 1 or col == 4:
                candidate[tick, col] = 0 if old else 1
            else:
                candidate[tick, col] = 1 if old == 0 else 0
            add(candidate)
            if len(raw_rows) >= raw_target:
                return finish()
    return finish()


def _finish_operator_batch(
    rows: Sequence[np.ndarray],
    base: np.ndarray,
    profile: TrajectoryProfile,
    segment: BleedingSegment,
    *,
    count: int,
    seed: int = 0,
    surgical_fraction: float = 0.05,
) -> np.ndarray:
    """Reserve a bounded batch share for low-drift edge edits."""
    fraction = float(np.clip(surgical_fraction, 0.0, 0.25))
    quota = min(max(0, int(count)), int(math.ceil(max(0, int(count)) * fraction)))
    prev = profile.wk[segment.start_tick - 1] if segment.start_tick else np.zeros(7, dtype=np.int32)
    surgical = _single_edge_mutations(base, prev, quota=quota, seed=seed + segment.start_tick)
    row_limit = max(1, int(count) + max(16, int(count) // 4))
    base_signature = np.asarray(base, dtype=np.int32).tobytes()
    raw_unique: list[np.ndarray] = []
    seen: set[bytes] = {base_signature}
    for row in [*surgical, *rows[:row_limit]]:
        candidate = np.asarray(row, dtype=np.int32)
        signature = candidate.tobytes()
        if signature not in seen:
            seen.add(signature)
            raw_unique.append(candidate)
            if len(raw_unique) >= max(0, int(count)):
                break
    if not raw_unique:
        return np.empty((0,) + np.asarray(base).shape, dtype=np.uint8)
    grounded = _grounded_candidates(np.stack(raw_unique), profile, segment.start_tick)
    final: list[np.ndarray] = []
    final_seen = {base_signature}
    for candidate in grounded:
        signature = candidate.tobytes()
        if signature not in final_seen:
            final_seen.add(signature)
            final.append(candidate)
            if len(final) >= max(0, int(count)):
                break
    return np.stack(final).astype(np.uint8, copy=False) if final else np.empty((0,) + np.asarray(base).shape, dtype=np.uint8)


def _surgical_candidate_mask(candidates: np.ndarray, base: np.ndarray) -> np.ndarray:
    """Identify one-frame pulses and single-edge shifts (at most two rows)."""
    rows = np.asarray(candidates, dtype=np.int32)
    reference = np.asarray(base, dtype=np.int32)
    if rows.ndim != 3 or rows.shape[1:] != reference.shape:
        return np.zeros((len(rows),), dtype=bool)
    changed = rows != reference[None, :, :]
    changed_ticks = np.count_nonzero(np.any(changed, axis=2), axis=1)
    changed_cells = np.count_nonzero(changed, axis=(1, 2))
    return (changed_ticks > 0) & (changed_ticks <= 2) & (changed_cells <= 4)


def generate_key_edge_mutate(profile: TrajectoryProfile, segment: BleedingSegment, *, count: int, seed: int = 0) -> np.ndarray:
    from . import search
    base = np.asarray(profile.wk[segment.start_tick : segment.end_tick], dtype=np.int32)
    prev = profile.wk[segment.start_tick - 1] if segment.start_tick else np.zeros(7, dtype=np.int32)
    events = search.extract_sparse_event_edges(base, 0, len(base), max_edges=max(24, count))
    rows = []
    shifts = (-6, -4, -3, -2, -1, 1, 2, 3, 4, 6)
    for j, edge in enumerate(events):
        for shift in shifts:
            rows.append(_shift_event_edge(base, edge, shift))
        if edge.col in (0, 2, 3, 5, 6):
            pulse = base.copy()
            pulse[edge.tick, edge.col] = 0 if int(base[edge.tick, edge.col]) else 1
            rows.append(pulse)
    for i, first in enumerate(events[:min(len(events), 48)]):
        for second in events[i + 1:min(len(events), i + 5)]:
            for shift in (-4, -2, 2, 4):
                cand = base.copy()
                cand = _shift_event_edge(cand, first, shift)
                cand = _shift_event_edge(cand, second, -shift)
                rows.append(cand)
    rng = np.random.default_rng(seed + segment.start_tick)
    target_rows = max(1, int(count)) + max(16, int(count) // 4)
    while len(rows) < target_rows:
        cand = base.copy()
        if len(cand):
            t = int(rng.integers(1, len(cand)))
            col = int(rng.choice([0, 2, 3, 5, 6]))
            cand[t, col] = int(rng.choice([0, 1, 2, 3] if col >= 5 else [0, 1, 2]))
        rows.append(cand)
    np.random.default_rng(int(seed) + segment.start_tick).shuffle(rows)
    return _finish_operator_batch(rows, base, profile, segment, count=count, seed=seed)


def generate_kuaila_rdown(profile: TrajectoryProfile, segment: BleedingSegment, *, count: int, seed: int = 0) -> np.ndarray:
    from . import search
    base = np.asarray(profile.wk[segment.start_tick : segment.end_tick], dtype=np.int32)
    prev = profile.wk[segment.start_tick - 1] if segment.start_tick else np.zeros(7, dtype=np.int32)
    rows = search.synthesize_kuaila_block_variants(base, segment.turn_sign, num_variants=max(count, 2), prev_row=prev, drift_start_offset=max(0, len(base) // 5), drift_end_offset=max(4, len(base) * 4 // 5), jitter_radius=4, seed=int(seed))
    rows += search.materialize_joint_rlink_kuaila(base, ddir=segment.turn_sign, enable=True, limit=count)
    np.random.default_rng(int(seed)).shuffle(rows)
    return _finish_operator_batch(rows, base, profile, segment, count=count, seed=seed, surgical_fraction=0.0)


def generate_rlink_chain(profile: TrajectoryProfile, segment: BleedingSegment, *, count: int, inventory: int = 0, seed: int = 0) -> np.ndarray:
    from . import search
    base = np.asarray(profile.wk[segment.start_tick : segment.end_tick], dtype=np.int32)
    prev = profile.wk[segment.start_tick - 1] if segment.start_tick else np.zeros(7, dtype=np.int32)
    rows = []
    a, b = segment.start_tick, segment.end_tick
    has_nitro = bool(inventory > 0 or np.any(np.asarray(profile.nitro_count[a:b]) > 0))
    has_gauge = bool(inventory > 0 or np.any(np.asarray(profile.drift_gauge[a:b]) > 0))
    ps = np.asarray(profile.physics_state[a:b])
    b50 = np.asarray(profile.b50_pre[a:b])
    remaining = getattr(profile, "boost_rem_ms", None)
    boost_rem = np.asarray(remaining[a:b], dtype=np.float32) if remaining is not None else np.full(len(base), np.inf, dtype=np.float32)
    slip = np.abs(np.asarray(profile.slip_rad[a:b]))
    leaving_nitro = np.zeros(len(ps), dtype=bool)
    if len(ps) > 1:
        leaving_nitro[1:] = np.isin(ps[:-1], (3, 4, 10)) & ~np.isin(ps[1:], (3, 4, 10))
    # b44 is the mini-boost timer, not a Nitro timer. Use measured physics
    # state and remaining duration so an active Nitro is never cut early.
    safe_retap = (b50 > 0.0) & (~np.isin(ps, (3, 4)) | (boost_rem <= 250.0)) & (
        (ps != 10) | (boost_rem <= 700.0)
    )
    events = sorted(set(np.flatnonzero(leaving_nitro | (b50 > 0) | (slip > 0.3)).tolist()))
    if has_nitro or has_gauge:
        families = search.build_joint_rlink_kuaila_candidates(ddir=segment.turn_sign, enable=True)
        rows.extend(search.materialize_joint_rlink_kuaila(base, ddir=segment.turn_sign, enable=True, limit=min(count, len(families))))
        burning_unsafe = (np.isin(ps, (3, 4)) & (boost_rem > 250.0)) | ((ps == 10) & (boost_rem > 700.0))
        for cand in rows[1:]:
            if has_nitro:
                cand[: min(len(cand), 8), 0] = np.where(cand[: min(len(cand), 8), 0] == 2, 2, 1)
            cand[burning_unsafe & (cand[:, 0] == 2), 0] = base[burning_unsafe & (cand[:, 0] == 2), 0]
            if len(cand) > 2:
                cand[2, 5] = 1
    # Anchor retaps at measured Nitro tail / mini-boost / drift windows; never
    # cut an active boost. Vary retap cadence and drift/313 pulse timing.
    event_ticks = [t for t in events if 0 <= t < len(base)]
    anchors = event_ticks or list(range(8, max(9, len(base) - 8), 24))
    rng = np.random.default_rng(int(seed) + segment.start_tick)
    rng.shuffle(anchors)
    for anchor in anchors:
        if len(base) <= 3:
            break
        for spacing in (35, 45, 55, 65):
            for steer_shift in (-4, -2, 0, 2, 4):
                cand = base.copy()
                for tap in range(anchor, len(cand), spacing):
                    # UP_RETAP is legal only once the preceding Nitro is done.
                    if safe_retap[tap]:
                        cand[tap, 0] = 2
                    drift_tick = int(np.clip(tap + steer_shift, 0, len(cand) - 1))
                    steer_col = 2 if segment.turn_sign > 0 else 3
                    if drift_tick > 0:
                        cand[drift_tick - 1, steer_col] = 1
                        cand[drift_tick - 1, 4] = 1
                    cand[drift_tick, 4] = 1
                    cand[drift_tick, steer_col] = 2
                    release = min(len(cand) - 1, drift_tick + 3 + (spacing % 4))
                    cand[release, steer_col] = 0
                rows.append(cand)
    rng.shuffle(rows)
    return _finish_operator_batch(rows, base, profile, segment, count=count, seed=seed, surgical_fraction=0.0)


def generate_drag_boost_chain(profile: TrajectoryProfile, segment: BleedingSegment, *, count: int, seed: int = 0) -> np.ndarray:
    """Target measured one-drift / physics-state-two windows with varied boost chains."""
    from . import search
    base = np.asarray(profile.wk[segment.start_tick : segment.end_tick], dtype=np.int32)
    prev = profile.wk[segment.start_tick - 1] if segment.start_tick else np.zeros(7, dtype=np.int32)
    a, b = segment.start_tick, segment.end_tick
    ps = np.asarray(profile.physics_state[a:b])
    b50 = np.asarray(profile.b50_pre[a:b])
    remaining = getattr(profile, "boost_rem_ms", None)
    boost_rem = np.asarray(remaining[a:b], dtype=np.float32) if remaining is not None else np.full(len(base), np.inf, dtype=np.float32)
    slip = np.abs(np.asarray(profile.slip_rad[a:b]))
    speed = np.asarray(profile.speed_kmh[a:b])
    one_drift = (ps == 2) & ((slip > 0.3) | (base[:, 4] != 0)) & (speed >= 300.0)
    anchors = np.flatnonzero(one_drift).tolist()
    if not anchors:
        anchors = np.flatnonzero((ps == 2) | (slip > 0.3) | (b50 > 0)).tolist()
    if not anchors:
        return generate_rlink_chain(profile, segment, count=count, inventory=1, seed=seed)

    rows: list[np.ndarray] = []
    safe_retap = (b50 > 0.0) & (~np.isin(ps, (3, 4)) | (boost_rem <= 250.0)) & (
        (ps != 10) | (boost_rem <= 900.0) | one_drift
    )
    rng = np.random.default_rng(int(seed) + segment.start_tick)
    anchor_limit = min(len(anchors), max(16, math.ceil(max(1, int(count)) / 120)))
    if len(anchors) > anchor_limit:
        anchor_indices = np.linspace(0, len(anchors) - 1, anchor_limit, dtype=np.int64)
        anchors = [anchors[index] for index in anchor_indices]
    rng.shuffle(anchors)
    for anchor in anchors:
        for spacing in (35, 41, 47, 53, 59, 65):
            for win_len in (24, 48, 80, 120):
                first = int(anchor)
                win_end = min(len(base), first + win_len)
                if win_end <= first:
                    continue
                for entry_shift in (-3, -1, 0, 1, 3):
                    cand = base.copy()
                    window = slice(first, win_end)
                    local_drift = one_drift[window] | (slip[window] > 0.25)
                    release_shift = (slip[window] > 0.25) | (b50[window] > 0) | (ps[window] == 2)
                    cand[first:win_end, 4] = np.where(
                        release_shift, 0, cand[first:win_end, 4]
                    )

                    # Maintain dual-LR only while measured drift/slip is active;
                    # preserve the original steering on straight ticks.
                    drift_ticks = np.flatnonzero(local_drift) + first
                    cand[drift_ticks, 2:4] = 1
                    steer_col = 2 if segment.turn_sign > 0 else 3
                    for pulse in range(first + entry_shift, win_end, spacing):
                        pulse = max(first, pulse)
                        if not local_drift[pulse - first]:
                            continue
                        cand[pulse, steer_col] = 2
                        release = min(win_end - 1, pulse + 2 + ((spacing + abs(entry_shift)) % 4))
                        if local_drift[release - first]:
                            cand[release, steer_col] = 1

                    safe_ticks = np.flatnonzero(safe_retap[first:win_end]) + first
                    safe_stride = max(1, spacing // 24)
                    for tap in safe_ticks[::safe_stride]:
                        cand[tap, 0] = 2
                    rows.append(cand)
    rng.shuffle(rows)
    return _finish_operator_batch(rows, base, profile, segment, count=count, seed=seed, surgical_fraction=0.0)


def generate_apex_rebuild(profile: TrajectoryProfile, segment: BleedingSegment, *, count: int, raceline: Any = None, seed: int = 2041) -> np.ndarray:
    from . import search
    base = np.asarray(profile.wk[segment.start_tick : segment.end_tick], dtype=np.int32)
    prev = profile.wk[segment.start_tick - 1] if segment.start_tick else np.zeros(7, dtype=np.int32)
    rows = search.synthesize_corner_multistage_candidates(base, segment.turn_sign, num_variants=count, prev_row=prev, seed=int(seed))
    n = len(base)
    turn_col = 2 if segment.turn_sign > 0 else 3
    ps = np.asarray(profile.physics_state[segment.start_tick:segment.end_tick])
    b50 = np.asarray(profile.b50_pre[segment.start_tick:segment.end_tick])
    remaining = getattr(profile, "boost_rem_ms", None)
    boost_rem = np.asarray(remaining[segment.start_tick:segment.end_tick], dtype=np.float32) if remaining is not None else np.full(n, np.inf, dtype=np.float32)
    drift = (ps == 2) | (np.asarray(profile.slip_rad[segment.start_tick:segment.end_tick]) * segment.turn_sign > 0.25)
    safe_retap = (b50 > 0.0) & (~np.isin(ps, (3, 4)) | (boost_rem <= 250.0)) & ((ps != 10) | (boost_rem <= 900.0) | drift)
    rng = np.random.default_rng(int(seed) + segment.start_tick)
    probes = []
    # Keep the established candidate set; spend a bounded fraction on deep,
    # early-release micro-graze probes with explicit one-drift steer upkeep.
    for depth in (2, 4, 6, 8):
        for tap_len in (2, 4, 6, 8):
            cand = base.copy()
            if n:
                cut = min(n, max(1, n // 2))
                for t in range(cut):
                    if cand[t, turn_col] == 1:
                        cand[t, turn_col] = 2
                tap_start = max(0, cut - depth)
                tap_end = min(n, tap_start + tap_len)
                cand[tap_start:tap_end, 4] = 1
                cand[tap_end:min(n, tap_end + 4), 4] = 0
                for t in np.flatnonzero(drift):
                    cand[t, 2:4] = 1  # #313 steer maintenance through one_drift.
                for t in np.flatnonzero(safe_retap):
                    cand[t, 0] = 2
                if tap_start < n:
                    cand[tap_start, turn_col] = 2
            probes.append(cand)
    rows = list(rows) + probes if len(probes) else list(rows)
    rng.shuffle(rows)
    return _grounded_candidates(_dedupe_batch(rows, base, count), profile, segment.start_tick)


@dataclass
class MabGreedyConfig:
    work_dir: Path | str
    resume_state: Path | str | None = None
    exit_feedback_dir: Path | str | None = None
    rl_ckpt: Path | str | None = None
    rejoin_ckpt: Path | str | None = None
    verify_js: bool = False
    bridge_min_ticks: int = 32
    bridge_max_ticks: int = 160
    top_k: int = 8
    iterations: int = 100
    snapshot_stride: int = 1
    use_thompson: bool = False
    zero_streak_decay: float = 0.82
    raceline: Any = None
    inventory: int = 0
    seed: int = 0
    max_wall_ticks: int = 24
    max_segment_wall_ticks: int = 8
    max_wall_drop_kmh: float = 5.0
    closed_loop_max_handoffs: int = 2
    closed_loop_min_gain_ms: float = 20.0
    closed_loop_skip_full_tail_ticks: int = 2400

    def __post_init__(self) -> None:
        self.work_dir = Path(self.work_dir)
        if self.resume_state is not None:
            self.resume_state = Path(self.resume_state)
        if self.exit_feedback_dir is not None:
            self.exit_feedback_dir = Path(self.exit_feedback_dir)
        for path in (self.work_dir, self.resume_state, self.exit_feedback_dir, self.rl_ckpt, self.rejoin_ckpt):
            if path is not None:
                assert_scheme_a_clean(path)
        self.bridge_min_ticks = max(1, int(self.bridge_min_ticks))
        self.bridge_max_ticks = max(self.bridge_min_ticks, int(self.bridge_max_ticks))
        self.max_wall_ticks = max(0, int(self.max_wall_ticks))
        self.max_segment_wall_ticks = max(0, int(self.max_segment_wall_ticks))
        self.max_wall_drop_kmh = max(0.0, float(self.max_wall_drop_kmh))
        self.closed_loop_max_handoffs = max(1, int(self.closed_loop_max_handoffs))
        self.closed_loop_min_gain_ms = max(0.0, float(self.closed_loop_min_gain_ms))
        self.closed_loop_skip_full_tail_ticks = max(0, int(self.closed_loop_skip_full_tail_ticks))


class GreedySegmentOptimizer:
    """Evaluate segment arms and immediately lock in only strictly faster clean laps."""

    def __init__(self, engine: KartCudaEngine, best_wk: np.ndarray, config: MabGreedyConfig, *, raceline: Any = None, handoff_casher: Any = None) -> None:
        self.engine = engine
        self.config = config
        self.handoff_casher = handoff_casher
        self._handoff_casher_loaded = handoff_casher is not None
        self.raceline = raceline if raceline is not None else config.raceline
        self.best_wk = sanitize_want_keys_sub(np.asarray(best_wk, dtype=np.int32))
        if self.best_wk.ndim != 2 or self.best_wk.shape[1] != 7 or len(self.best_wk) == 0:
            raise ValueError("best_wk must be a non-empty (T, 7) trajectory")
        self.best_prof = engine.profile_trajectory(self.best_wk, snapshot_stride=config.snapshot_stride, capture_snapshots=True)
        if not light_wall_admissible(
            self.best_prof,
            max_wall_ticks=config.max_wall_ticks,
            max_wall_drop_kmh=config.max_wall_drop_kmh,
        ):
            raise ValueError("The starting trajectory must finish before greedy optimization")
        self.best_race_ms = int(self.best_prof.race_ms)
        promoted_pb = config.work_dir / "mab_greedy_pb.json"
        if config.resume_state is not None and Path(config.resume_state).is_file() and promoted_pb.is_file():
            saved_wk, _ = load_seed_want_keys(promoted_pb, strict=True)
            saved_profile = engine.profile_trajectory(saved_wk, snapshot_stride=config.snapshot_stride, capture_snapshots=True)
            if not light_wall_admissible(saved_profile, max_wall_ticks=config.max_wall_ticks, max_wall_drop_kmh=config.max_wall_drop_kmh):
                raise ValueError("Saved promoted PB no longer passes the clean-finish admission gate")
            if saved_profile.race_ms < self.best_race_ms or (
                saved_profile.race_ms == self.best_race_ms
                and saved_profile.effective_ms < self.best_prof.effective_ms - _SUBTICK_EFF_EPS_MS
            ):
                self.best_wk, self.best_prof, self.best_race_ms = saved_wk, saved_profile, int(saved_profile.race_ms)
        if int(engine.envs) <= 0:
            raise ValueError("engine.envs must be positive")
        self.snapshot_pool = getattr(engine, "snapshots", None)
        self.prefix_profile_cache: dict[str, Any] = {}
        try:
            from . import search
            self.prefix_profile_cache = search.build_prefix_profile_cache(engine, [])
        except (ImportError, AttributeError):
            pass
        self.segments = discover_bleeding_segments(self.best_prof, raceline=self.raceline)
        self.scheduler = MultiArmedBanditScheduler(
            self.segments, use_thompson=config.use_thompson,
            zero_streak_decay=config.zero_streak_decay, seed=config.seed,
            total_ticks=len(self.best_wk),
        )
        self.scheduler.best_race_ms = self.best_race_ms
        if config.resume_state is not None and Path(config.resume_state).is_file():
            state = MultiArmedBanditScheduler.load_state(config.resume_state)
            existing = {a.key: a for a in self.scheduler.arms}
            self.scheduler.iteration = state.iteration
            if state.best_race_ms is not None:
                self.best_race_ms = min(self.best_race_ms, state.best_race_ms)
                self.scheduler.best_race_ms = self.best_race_ms
            for arm in state.arms:
                if arm.key in existing:
                    # Late-segment bias is derived from the current profile,
                    # not learned state; preserve it when resuming older JSON.
                    arm.prior_late = existing[arm.key].prior_late
                    existing[arm.key] = arm
            self.scheduler.arms = list(existing.values())

    def _restore_profile_snapshot(self, tick: int) -> None:
        """Restore the nearest prior checkpoint and replay only its short suffix."""
        target_tick = max(0, min(int(tick), len(self.best_wk)))
        available = [
            (int(snap_tick), int(snap_row))
            for snap_tick, snap_row in self.best_prof.snap_tick_to_row.items()
            if 0 <= int(snap_tick) <= target_tick
        ]
        has_snapshot = bool(available)
        snapshot_tick, snapshot_row = max(available, default=(0, 0), key=lambda item: item[0])
        bank = self.best_prof.snaps_bank
        restored = False
        if has_snapshot and isinstance(bank, SnapshotPool):
            bank.restore(snapshot_row)
            restored = True
        elif has_snapshot and isinstance(bank, torch.Tensor):
            src = torch.full((self.engine.envs,), snapshot_row, dtype=torch.long, device=self.engine.device)
            dst = torch.arange(self.engine.envs, dtype=torch.long, device=self.engine.device)
            orch = getattr(self.engine, "orchestrator", None)
            orch_bank = getattr(orch, "snapshot_bank", None) if orch is not None else None
            compatible_orchestrator = (
                orch is not None and hasattr(orch, "restore_snapshot") and
                (orch_bank is None or (bank.ndim == 2 and bank.shape[1] == getattr(orch_bank, "row_u32", -1)))
            )
            if compatible_orchestrator:
                orch.restore_snapshot(bank, src_indices=src, dst_indices=dst)
                restored = True
            snapshots = getattr(self.engine, "snapshots", None)
            if not restored and snapshots is not None and getattr(snapshots, "uses_flat_bank", False):
                self.engine.vec_env.restore_from_bank(bank, src_indices=src, dst_indices=dst)
                restored = True
        if restored:
            delta = np.asarray(self.best_wk[snapshot_tick:target_tick], dtype=np.uint8)
            if len(delta):
                replay = np.broadcast_to(delta[:, None, :], (len(delta), self.engine.envs, 7)).copy()
                self.engine.rollout_batch_8ms(replay, start_tick=snapshot_tick)
            return
        self.engine.reset(force_official=True)
        if target_tick:
            prefix = np.broadcast_to(self.best_wk[:target_tick, None, :], (target_tick, self.engine.envs, 7)).copy()
            self.engine.rollout_batch_8ms(prefix, start_tick=0)

    def _generate(self, arm: BanditArm, seg: BleedingSegment) -> np.ndarray:
        count = int(self.engine.envs)
        iter_seed = (
            int(self.config.seed) * 10007
            + int(self.scheduler.iteration) * 131
            + int(arm.pulls) * 17
        )
        if arm.operator == "key_edge_mutate":
            return generate_key_edge_mutate(self.best_prof, seg, count=count, seed=iter_seed)
        if arm.operator == "kuaila_rdown":
            return generate_kuaila_rdown(self.best_prof, seg, count=count, seed=iter_seed)
        if arm.operator == "rlink_chain":
            return generate_rlink_chain(self.best_prof, seg, count=count, inventory=self.config.inventory, seed=iter_seed)
        if arm.operator == "drag_boost_chain":
            return generate_drag_boost_chain(self.best_prof, seg, count=count, seed=iter_seed)
        return generate_apex_rebuild(self.best_prof, seg, count=count, raceline=self.raceline, seed=iter_seed)

    def _get_handoff_casher(self) -> Any | None:
        """Lazily build the shared-engine closed-loop casher when configured."""
        if getattr(self, "_handoff_casher_loaded", False):
            return getattr(self, "handoff_casher", None)
        self._handoff_casher_loaded = True
        if getattr(self, "handoff_casher", None) is not None:
            return self.handoff_casher
        if getattr(self.config, "rejoin_ckpt", None) is None and getattr(self.config, "rl_ckpt", None) is None:
            return None
        from .search import HandoffCasher

        self.handoff_casher = HandoffCasher(
            self.engine,
            rl_ckpt=self.config.rl_ckpt,
            rejoin_ckpt=self.config.rejoin_ckpt,
            max_wall_ticks=self.config.max_wall_ticks,
            max_wall_drop_kmh=self.config.max_wall_drop_kmh,
            skip_full_tail_ticks=self.config.closed_loop_skip_full_tail_ticks,
        )
        return self.handoff_casher

    def _build_handoff_items(
        self,
        segment: BleedingSegment,
        segment_telem: Any,
        segment_candidates: np.ndarray,
        clean: torch.Tensor,
        *,
        limit: int,
        min_gain_ms: float = 12.0,
    ) -> list[Any]:
        from .search import HandoffItem

        n = min(len(segment_candidates), int(clean.numel()))
        if n <= 0 or limit <= 0:
            return []
        usable = clean[:n].detach().to(device="cpu", dtype=torch.bool).numpy()
        if not np.any(usable):
            return []
        cand_progress = segment_telem.prog_m[:n].detach().to(device="cpu", dtype=torch.float64).numpy()
        cand_speed = segment_telem.speed_kmh[:n].detach().to(device="cpu", dtype=torch.float64).numpy()
        ref_tick = min(max(0, segment.end_tick - 1), len(self.best_prof.prog_m) - 1)
        ref_progress = float(self.best_prof.prog_m[ref_tick])
        ref_speed_mps = max(1.0, float(self.best_prof.speed_kmh[ref_tick]) / 3.6)
        gains = 1000.0 * (
            (cand_progress - ref_progress)
            + 0.20 * ((cand_speed - float(self.best_prof.speed_kmh[ref_tick])) / 3.6)
        ) / ref_speed_mps
        eligible = np.flatnonzero(usable & np.isfinite(gains) & (gains >= float(min_gain_ms)))
        eligible = sorted(eligible.tolist(), key=lambda index: (-float(gains[index]), index))
        items: list[Any] = []
        seen_prefixes: set[str] = set()
        for index in eligible:
            mutated = np.asarray(segment_candidates[index], dtype=np.int32)
            prev = self.best_wk[segment.start_tick - 1] if segment.start_tick else np.zeros(7, dtype=np.int32)
            prefix_segment = _sanitize_want_keys_batch(mutated[None, ...], prev_row=prev)[0]
            prefix = np.concatenate((self.best_wk[:segment.start_tick], prefix_segment), axis=0).astype(np.uint8, copy=False)
            prefix_sha256 = compute_wk_sha256(prefix)
            if prefix_sha256 in seen_prefixes:
                continue
            seen_prefixes.add(prefix_sha256)
            rank = len(items)
            items.append(HandoffItem(
                path=self.config.work_dir / f"mab_handoff_{self.scheduler.iteration}_{rank}.npz",
                source="mab_greedy_kinematic_prefix",
                w_start=int(segment.start_tick),
                w_end=int(segment.end_tick),
                stage1_gain_ms=float(gains[index]),
                seed_race_ms=int(self.best_race_ms),
                prefix_wk=prefix,
                prefix_sha256=prefix_sha256,
            ))
            if len(items) >= max(1, int(limit)):
                break
        return items

    def _try_closed_loop_handoffs(
        self,
        segment: BleedingSegment,
        segment_telem: Any,
        segment_candidates: np.ndarray,
        clean: torch.Tensor,
    ) -> tuple[int, bool, float]:
        """Cash out high-gain local prefixes with the real HandoffCasher."""
        casher = self._get_handoff_casher()
        if casher is None:
            return 0, False, 0.0
        items = self._build_handoff_items(
            segment, segment_telem, segment_candidates, clean,
            limit=min(
                self.config.closed_loop_max_handoffs,
                max(1, int(self.config.top_k)),
            ),
            min_gain_ms=self.config.closed_loop_min_gain_ms,
        )
        if not items:
            return 0, False, 0.0

        self.config.work_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mab_handoff_", dir=self.config.work_dir) as temporary:
            handoff_dir = Path(temporary)
            seed_json = handoff_dir / "incumbent.json"
            out_json = handoff_dir / "cashed.json"
            assert_scheme_a_clean(handoff_dir, seed_json, out_json)
            casher.run(
                seed_json, handoff_dir, out_json=out_json, max_handoffs=len(items),
                verify_js=self.config.verify_js, handoff_items=items, base_prof=self.best_prof,
                prefix_cache=self.prefix_profile_cache,
            )
            if not out_json.is_file():
                return len(items), False, 0.0
            candidate_wk, _ = load_seed_want_keys(out_json, strict=True)
            passed, profile = self._clean_candidate(candidate_wk)
            if not passed:
                return len(items), False, 0.0
            if self.config.verify_js:
                verified = self.engine.verify_trajectory(
                    out_json, max_wall_ticks=self.config.max_wall_ticks,
                    max_wall_drop_kmh=self.config.max_wall_drop_kmh,
                    expect_finish=True, run_js=True,
                )
                if not bool(verified.passed):
                    return len(items), False, 0.0

            gain = float(self.best_race_ms - profile.race_ms)
            if gain <= 0.0:
                gain = max(0.0, float(self.best_prof.effective_ms - profile.effective_ms))
            self.best_wk = np.asarray(profile.wk, dtype=np.uint8).copy()
            self.best_prof = profile
            self.best_race_ms = int(profile.race_ms)
            self.snapshot_pool = getattr(self.engine, "snapshots", None)
            self.scheduler.best_race_ms = self.best_race_ms
            from . import search
            self.prefix_profile_cache = search.build_prefix_profile_cache(self.engine, [])
            return len(items), True, gain

    def _manifold_proximity_penalty(self, segment_telem: Any) -> torch.Tensor:
        """Penalize segment exits far from the incumbent's progress-matched path."""
        progress = getattr(segment_telem, "prog_m", None)
        yaw = getattr(segment_telem, "body_yaw_rad", None)
        live_device = getattr(getattr(self.engine, "vec_env", None), "live_device", None)
        state = getattr(live_device, "s", {}) if live_device is not None else {}
        position = state.get("pos") if isinstance(state, Mapping) else None
        if not isinstance(progress, torch.Tensor) or not isinstance(yaw, torch.Tensor) or not isinstance(position, torch.Tensor):
            return torch.zeros_like(segment_telem.race_ms, dtype=torch.float32)

        candidate_progress = progress.detach().to(torch.float64).cpu().numpy()
        candidate_yaw = yaw.detach().to(torch.float64).cpu().numpy()
        candidate_position = position[:, :3].detach().to(torch.float64).cpu().numpy()
        reference_progress = np.maximum.accumulate(np.asarray(self.best_prof.prog_m, dtype=np.float64))
        reference_ticks = np.clip(
            np.searchsorted(reference_progress, candidate_progress, side="left"),
            0, len(reference_progress) - 1,
        )
        reference_position = np.asarray(self.best_prof.pos_xyz[reference_ticks], dtype=np.float64)
        reference_right = np.asarray(self.best_prof.right_xyz[reference_ticks], dtype=np.float64)
        delta_xz = candidate_position[:, [0, 2]] - reference_position[:, [0, 2]]
        lateral_error = np.sum(delta_xz * reference_right[:, [0, 2]], axis=1)
        position_error = np.linalg.norm(delta_xz, axis=1)
        yaw_delta = candidate_yaw - np.asarray(self.best_prof.body_yaw_rad[reference_ticks], dtype=np.float64)
        yaw_error_deg = np.abs(np.rad2deg(np.arctan2(np.sin(yaw_delta), np.cos(yaw_delta))))
        # Lightly preserve useful speed gains while demoting exits that are
        # already too far off-line to survive a long open-loop suffix.
        penalty = (
            np.maximum(0.0, position_error - 0.08) * 1.5
            + np.maximum(0.0, yaw_error_deg - 0.4) * 0.05
            + np.maximum(0.0, np.abs(lateral_error) - 0.08) * 0.5
        ).astype(np.float32)
        return torch.as_tensor(penalty, device=progress.device, dtype=torch.float32)

    def _rank_segment_mutations(
        self,
        segment: BleedingSegment,
        segment_telem: Any,
        clean: torch.Tensor,
        ref_progress_m: float,
        ref_speed_kmh: float,
        *,
        top_k: int,
    ) -> tuple[torch.Tensor, torch.Tensor, float]:
        from . import search

        scores = (
            segment_telem.prog_m.to(torch.float32) - float(ref_progress_m)
            + 0.02 * (segment_telem.speed_kmh.to(torch.float32) - float(ref_speed_kmh))
        )
        remaining_ticks = max(0, len(self.best_wk) - segment.end_tick)
        manifold_weight = 0.35 if remaining_ticks > 2600 else 0.08
        penalty = self._manifold_proximity_penalty(segment_telem) * manifold_weight
        indices, _ = search.packed_clean_topk(scores - penalty, clean, top_k=max(0, int(top_k)))
        return indices, penalty, manifold_weight

    @staticmethod
    def _direct_mutation_order(
        candidates: np.ndarray,
        ranked_indices: Sequence[int],
        base: np.ndarray,
        *,
        envs: int,
    ) -> tuple[list[int], int]:
        """Prioritize a surgical quota, then fill direct splices by manifold rank."""
        ranked = [int(index) for index in ranked_indices]
        direct_limit = min(max(0, int(envs) // 2), len(ranked))
        if direct_limit == 0:
            return [], 0
        surgical_mask = _surgical_candidate_mask(candidates, base)
        surgical = [index for index in ranked if surgical_mask[index]]
        quota = min(len(surgical), direct_limit, max(0, int(math.ceil(int(envs) * 0.05))))
        direct = surgical[:quota]
        chosen = set(direct)
        direct.extend(index for index in ranked if index not in chosen)
        return direct[:direct_limit], quota

    def _clean_candidate(self, wk: np.ndarray) -> tuple[bool, TrajectoryProfile]:
        prof = self.engine.profile_trajectory(wk, snapshot_stride=self.config.snapshot_stride, capture_snapshots=True)
        best_eff = getattr(getattr(self, "best_prof", None), "effective_ms", float(self.best_race_ms))
        faster = prof.race_ms < self.best_race_ms or (
            prof.race_ms == self.best_race_ms and prof.effective_ms < best_eff - _SUBTICK_EFF_EPS_MS
        )
        clean = faster and light_wall_admissible(
            prof,
            max_wall_ticks=int(getattr(self.config, "max_wall_ticks", 24)),
            max_wall_drop_kmh=float(getattr(self.config, "max_wall_drop_kmh", 5.0)),
        )
        return bool(clean), prof

    def _phase_shift_candidates(
        self,
        candidates: np.ndarray,
        segment: BleedingSegment,
        segment_telem: Any,
        *,
        candidate_indices: Sequence[int] | None = None,
        offsets: Sequence[int] = (-2, -1, 0, 1, 2),
        bridge_ticks_set: Sequence[int] = (8, 16),
        proposal_limit: int | None = None,
        proposals: list[np.ndarray] | None = None,
        seen_signatures: set[tuple[Any, ...]] | None = None,
        include_control: bool = True,
    ) -> tuple[list[np.ndarray], int]:
        """Splice localized mutations at candidate-progress phase, with short shifted variants."""
        from . import search
        T = min(len(self.best_wk), len(self.best_prof.prog_m))
        if T < 2:
            return [], 0
        ref_progress = np.maximum.accumulate(np.asarray(self.best_prof.prog_m, dtype=np.float64))
        proposals = [] if proposals is None else proposals
        seen = set() if seen_signatures is None else seen_signatures
        bridge_hits = 0
        envs = max(1, int(getattr(getattr(self, "engine", None), "envs", 1 << 30)))
        proposal_limit = envs if proposal_limit is None else min(envs, max(0, int(proposal_limit)))
        # Keep one exact reference control in every full-suffix batch. It
        # distinguishes splice failures from a broken restore/start-tick path.
        if include_control and not proposals:
            self._append_unique_proposal(
                proposals, seen, np.asarray(self.best_wk[segment.start_tick:], dtype=np.uint8),
                signature=("incumbent",),
            )
        exit_progress = getattr(segment_telem, "prog_m", None)
        for index, mutation in enumerate(np.asarray(candidates, dtype=np.int32)):
            telem_index = int(candidate_indices[index]) if candidate_indices is not None else index
            cand_progress = float(exit_progress[telem_index].item()) if exit_progress is not None else float(self.best_prof.prog_m[min(segment.end_tick - 1, T - 1)])
            t_match = int(np.clip(np.searchsorted(ref_progress, cand_progress, side="left"), 1, T - 1))
            prev = self.best_wk[segment.start_tick - 1] if segment.start_tick else np.zeros(7, dtype=np.int32)
            mutation = sanitize_want_keys_sub(np.asarray(mutation, dtype=np.int32), prev_row=prev)
            mutation_key = mutation.tobytes()
            for delta in offsets:
                t_ref = int(np.clip(t_match + delta, 1, T - 1))
                tail = np.asarray(self.best_wk[t_ref:], dtype=np.int32)
                if len(tail):
                    tail = tail.copy()
                    tail[:1] = sanitize_want_keys_sub(tail[:1], prev_row=mutation[-1])
                direct = np.concatenate((mutation, tail), axis=0)
                added = self._append_unique_proposal(
                    proposals, seen, direct,
                    signature=("phase", mutation_key, t_ref),
                )
                bridge_hits += int(added)
                if len(proposals) >= proposal_limit:
                    break
            if len(proposals) >= proposal_limit:
                break
            if segment.end_tick >= T:
                continue
            live_device = getattr(getattr(self.engine, "vec_env", None), "live_device", None)
            state = getattr(live_device, "s", {}) if live_device is not None else {}
            pos_batch = state.get("pos") if isinstance(state, Mapping) else None
            if not isinstance(pos_batch, torch.Tensor) or telem_index >= pos_batch.shape[0]:
                continue
            for bridge_ticks in bridge_ticks_set:
                max_ref = max(1, T - bridge_ticks - 1)
                t_ref = int(np.clip(t_match, 1, max_ref))
                start_pos = pos_batch[telem_index, :3].detach().to(torch.float32).cpu().numpy()
                ref_pos = np.asarray(self.best_prof.pos_xyz[t_ref])
                ref_right = np.asarray(self.best_prof.right_xyz[t_ref])
                e_left = float(np.dot((start_pos - ref_pos)[[0, 2]], ref_right[[0, 2]]))
                yaw_value = segment_telem.body_yaw_rad[telem_index]
                yaw_now = float(yaw_value.item()) if isinstance(yaw_value, torch.Tensor) else float(yaw_value)
                yaw_ref = float(self.best_prof.body_yaw_rad[t_ref])
                e_yaw = math.degrees(math.atan2(math.sin(yaw_now-yaw_ref), math.cos(yaw_now-yaw_ref)))
                base = self.best_wk[t_ref:t_ref + bridge_ticks]
                bridge = search.build_micro_steer_bridge(
                    lateral_error_m=e_left, yaw_error_deg=e_yaw, speed_error_kmh=0,
                    ticks=bridge_ticks, base_wk=base,
                )
                bridge = sanitize_want_keys_sub(np.asarray(bridge, dtype=np.int32), prev_row=mutation[-1])
                tail = np.asarray(self.best_wk[t_ref + bridge_ticks:], dtype=np.int32).copy()
                if len(tail):
                    tail[:1] = sanitize_want_keys_sub(tail[:1], prev_row=bridge[-1])
                spliced = np.concatenate((mutation, bridge, tail), axis=0)
                added = self._append_unique_proposal(
                    proposals, seen, spliced,
                    signature=("bridge", mutation_key, t_ref, bridge_ticks, bridge.tobytes()),
                )
                bridge_hits += int(added)
                if len(proposals) >= proposal_limit:
                    break
        return proposals, bridge_hits

    @staticmethod
    def _append_unique_proposal(
        proposals: list[np.ndarray],
        seen: set[tuple[Any, ...]],
        candidate: np.ndarray,
        *,
        signature: tuple[Any, ...] | None = None,
    ) -> bool:
        clean = np.asarray(candidate, dtype=np.uint8).copy()
        payload_signature = ("payload", clean.tobytes())
        if payload_signature not in seen and (signature is None or signature not in seen):
            proposals.append(clean)
            seen.add(payload_signature)
            if signature is not None:
                seen.add(signature)
            return True
        return False

    @staticmethod
    def _prepare_suffix_batch(
        proposals: Sequence[np.ndarray],
        incumbent: np.ndarray,
        *,
        start_tick: int,
        envs: int,
    ) -> tuple[np.ndarray, list[np.ndarray], torch.Tensor]:
        """Build suffix-only replay batch; inactive lanes are masked, never counted."""
        num_real = min(len(proposals), max(0, int(envs)))
        if num_real == 0:
            return np.empty((0, 0, 7), dtype=np.uint8), [], torch.zeros((max(0, int(envs)),), dtype=torch.bool)
        tail_pad = np.tile(np.asarray([1, 0, 0, 0, 0, 0, 0], dtype=np.uint8), (256, 1))
        # Proposal rows already begin at start_tick; never materialize the
        # duplicated episode prefix for every candidate.
        real_candidates = [np.asarray(item, dtype=np.uint8) for item in proposals[:num_real]]
        suffixes = [np.concatenate((item, tail_pad), axis=0) for item in real_candidates]
        max_len = max(map(len, suffixes))
        padded = [
            np.concatenate((item, np.tile(tail_pad[:1], (max_len - len(item), 1))), axis=0)
            for item in suffixes
        ]
        baseline = np.concatenate((np.asarray(incumbent, dtype=np.uint8)[start_tick:], tail_pad), axis=0)
        if len(baseline) < max_len:
            baseline = np.concatenate((baseline, np.tile(tail_pad[:1], (max_len - len(baseline), 1))), axis=0)
        else:
            baseline = baseline[:max_len]
        while len(padded) < int(envs):
            padded.append(baseline.copy())
        batch = np.stack(padded, axis=1).astype(np.uint8, copy=False)
        active = torch.zeros((int(envs),), dtype=torch.bool)
        active[:num_real] = True
        return batch, real_candidates, active

    def _bridge_candidate(self, wk: np.ndarray, segment: BleedingSegment) -> tuple[np.ndarray, int]:
        """Find a short envelope rejoin and splice the incumbent suffix."""
        from . import search
        n = len(self.best_wk)
        minimum = min(max(1, self.config.bridge_min_ticks), n)
        maximum = min(max(minimum, self.config.bridge_max_ticks), n)
        if segment.end_tick >= n:
            return wk, 0
        probe = self.engine.profile_trajectory(wk, snapshot_stride=0, capture_snapshots=False)
        out = wk.copy()
        start = min(max(0, int(segment.end_tick)), n)
        end = min(n, start + maximum)
        if len(getattr(probe, "pos_xyz", ())) < end:
            return wk, 0
        hits = 0
        ref_prog = np.maximum.accumulate(np.asarray(self.best_prof.prog_m, dtype=np.float64))
        for tick in range(start + minimum, end):
            progress = float(probe.prog_m[min(tick, len(probe.prog_m) - 1)])
            t_ref_now = int(np.clip(np.searchsorted(ref_prog, progress, side="left"), 0, len(ref_prog) - 1))
            envelope = search.soft_bridge_envelope_match(
                probe.pos_xyz[tick], self.best_prof.pos_xyz[t_ref_now],
                probe.forward_xyz[tick], self.best_prof.forward_xyz[t_ref_now],
                probe.speed_kmh[tick], self.best_prof.speed_kmh[t_ref_now],
            )
            if (envelope["matched"] and abs(envelope["pos_err_m"]) <= 0.08 and
                    envelope["body_yaw_err_deg"] <= 0.4 and
                    abs(float(probe.slip_rad[tick])) <= 0.03):
                joined = np.concatenate((out[:tick], self.best_prof.wk[t_ref_now:]), axis=0)
                return sanitize_want_keys_sub(joined), hits + 1
            ref_pos = np.asarray(self.best_prof.pos_xyz[t_ref_now], dtype=np.float64)
            ref_right = np.asarray(self.best_prof.right_xyz[t_ref_now], dtype=np.float64)
            pos_delta = np.asarray(probe.pos_xyz[tick], dtype=np.float64) - ref_pos
            e_left = float(np.dot(pos_delta[[0, 2]], ref_right[[0, 2]]))
            cur_yaw = math.atan2(float(probe.forward_xyz[tick, 0]), float(probe.forward_xyz[tick, 2]))
            ref_yaw = math.atan2(float(self.best_prof.forward_xyz[t_ref_now, 0]), float(self.best_prof.forward_xyz[t_ref_now, 2]))
            e_yaw_left = math.degrees(math.atan2(math.sin(cur_yaw - ref_yaw), math.cos(cur_yaw - ref_yaw)))
            slip = abs(float(probe.slip_rad[tick]))
            if abs(e_left) <= 0.08 and abs(e_yaw_left) <= 0.4 and slip <= 0.03:
                joined = np.concatenate((out[:tick], self.best_prof.wk[t_ref_now:]), axis=0)
                return sanitize_want_keys_sub(joined), hits + 1
            base = np.asarray(self.best_prof.wk[t_ref_now], dtype=np.int32).reshape(1, 7)
            if tick < len(probe.grounded_4w) and not bool(probe.grounded_4w[tick]):
                out[tick] = base[0]
                continue
            if int(base[0, 4]) == 0:
                overlay = search.build_micro_steer_bridge(
                    lateral_error_m=e_left, yaw_error_deg=e_yaw_left,
                    speed_error_kmh=float(probe.speed_kmh[tick] - self.best_prof.speed_kmh[t_ref_now]),
                    ticks=1, base_wk=base,
                )
                out[tick] = overlay[0]
            else:
                out[tick] = base[0]
            hits += 1
        if end < n:
            progress = float(probe.prog_m[min(end - 1, len(probe.prog_m) - 1)])
            t_ref_now = int(np.clip(np.searchsorted(ref_prog, progress, side="left"), 0, len(ref_prog) - 1))
            out = np.concatenate((out[:end], self.best_prof.wk[t_ref_now:]), axis=0)
        return sanitize_want_keys_sub(out), hits

    def run_iteration(self) -> dict[str, Any]:
        iteration_started = time.perf_counter()
        if not self.segments:
            return {"status": "no_segments", "best_race_ms": self.best_race_ms}
        timing_s = {
            "generate_s": 0.0, "restore1_s": 0.0, "segment_s": 0.0,
            "splice_s": 0.0, "restore2_s": 0.0, "full_s": 0.0,
            "verify_s": 0.0,
        }
        arm, score = self.scheduler.select()
        seg = next(item for item in self.segments if item.segment_id == arm.segment_id)
        stage_started = time.perf_counter()
        candidates = self._generate(arm, seg)
        timing_s["generate_s"] = time.perf_counter() - stage_started
        from . import search

        def restore_start_state() -> None:
            if self.best_prof.snap_tick_to_row and self.best_prof.snaps_bank is not None:
                self._restore_profile_snapshot(int(seg.start_tick))
            else:
                self.engine.reset(force_official=True)
                if seg.start_tick:
                    prefix = np.broadcast_to(
                        self.best_wk[:seg.start_tick, None, :],
                        (seg.start_tick, self.engine.envs, 7),
                    ).copy()
                    self.engine.rollout_batch_8ms(prefix, start_tick=0)

        proposals: list[np.ndarray] = []
        bridge_hits = 0
        gain = 0.0
        promoted = False
        closed_loop_handoffs_tried = 0
        closed_loop_promoted = False
        segment_telem_for_handoff: Any | None = None
        candidates_for_handoff: np.ndarray | None = None
        clean_for_handoff: torch.Tensor | None = None
        num_real_proposals = 0
        direct_surgical_quota = 0
        clean_count = 0
        segment_filter = {"wall_kill": 0, "air_kill": 0, "rescue_kill": 0}
        rejection = {
            "wall_kill": 0, "air_kill": 0, "rescue_kill": 0, "slower": 0,
            "dnf": 0, "profile_reject": 0, "js_reject": 0,
            "unverified_admitted": 0, "promoted": 0,
        }
        proposal_outcomes = {
            "dnf": 0, "wall_kill": 0, "air_kill": 0, "rescue_kill": 0,
            "slower": 0, "profile_reject": 0, "js_reject": 0,
            "unverified_admitted": 0, "promoted": 0,
        }
        incumbent_control: dict[str, Any] | None = None
        batch_admitted = 0
        profiled_candidates = 0

        if np.asarray(candidates).size:
            stage_started = time.perf_counter()
            restore_start_state()
            timing_s["restore1_s"] += time.perf_counter() - stage_started
            stage_started = time.perf_counter()
            segment_candidates = np.asarray(candidates, dtype=np.uint8)
            num_segment_candidates = min(len(segment_candidates), int(self.engine.envs))
            real_segment_candidates = segment_candidates[:num_segment_candidates]
            segment_rows = [row.copy() for row in real_segment_candidates]
            while len(segment_rows) < int(self.engine.envs):
                segment_rows.append(np.asarray(self.best_wk[seg.start_tick:seg.end_tick], dtype=np.uint8).copy())
            segment_batch = np.stack(segment_rows, axis=1)
            segment_active = torch.zeros((int(self.engine.envs),), dtype=torch.bool, device=self.engine.device)
            segment_active[:num_segment_candidates] = True
            segment_telem = self.engine.rollout_batch_8ms(
                segment_batch, active_mask=segment_active, start_tick=seg.start_tick,
            )
            segment_telem_for_handoff = segment_telem
            candidates_for_handoff = real_segment_candidates
            ref_i = min(len(self.best_prof.speed_kmh) - 1, max(0, seg.end_tick - 1))
            ref_prog = float(self.best_prof.prog_m[ref_i])
            ref_speed = float(self.best_prof.speed_kmh[ref_i])
            ref_nitro = float(self.best_prof.nitro_count[ref_i])
            ref_gauge = float(self.best_prof.drift_gauge[ref_i])
            candidate_nitro = getattr(segment_telem, "nitro_count", None)
            candidate_gauge = getattr(segment_telem, "drift_gauge", None)
            if candidate_nitro is None:
                candidate_nitro = torch.full_like(segment_telem.race_ms, ref_nitro, dtype=torch.float32)
            if candidate_gauge is None:
                candidate_gauge = torch.full_like(segment_telem.race_ms, ref_gauge, dtype=torch.float32)
            candidate_wall = getattr(segment_telem, "wall_ticks", torch.zeros_like(segment_telem.race_ms))
            candidate_heavy = getattr(segment_telem, "heavy_slams", torch.zeros_like(segment_telem.race_ms))
            candidate_drop = getattr(segment_telem, "max_wall_drop_kmh", torch.zeros_like(segment_telem.race_ms, dtype=torch.float32))
            candidate_air = getattr(segment_telem, "airborne_starts", torch.zeros_like(segment_telem.race_ms))
            candidate_rescues = getattr(segment_telem, "rescues", torch.zeros_like(segment_telem.race_ms))
            resources_ok = segment_resources_admissible(candidate_nitro, candidate_gauge, ref_nitro, ref_gauge)
            segment_wall_bad = (candidate_wall > self.config.max_segment_wall_ticks) | (candidate_heavy > 0) | (candidate_drop > self.config.max_wall_drop_kmh)
            segment_clean = (~segment_wall_bad) & (candidate_rescues == 0) & (candidate_air == 0) & resources_ok
            clean = torch.zeros_like(segment_clean, dtype=torch.bool)
            clean[:num_segment_candidates] = segment_clean[:num_segment_candidates]
            clean_for_handoff = clean
            clean_count = int(clean.sum().item())
            segment_filter["wall_kill"] = int(segment_wall_bad[:num_segment_candidates].sum().item())
            segment_filter["air_kill"] = int((candidate_air[:num_segment_candidates] > 0).sum().item())
            segment_filter["rescue_kill"] = int((candidate_rescues[:num_segment_candidates] > 0).sum().item())
            indices, manifold_penalty, manifold_weight = self._rank_segment_mutations(
                seg, segment_telem, clean, ref_prog, ref_speed,
                top_k=num_segment_candidates,
            )
            timing_s["segment_s"] += time.perf_counter() - stage_started
            manifold_penalty_mean = float(manifold_penalty[:num_segment_candidates].mean().item()) if num_segment_candidates else 0.0
            stage_started = time.perf_counter()
            if indices.numel():
                chosen_indices = indices.detach().cpu().numpy()
                selected = real_segment_candidates[chosen_indices]
                control = np.asarray(self.best_wk[seg.start_tick:], dtype=np.uint8)
                seen_signatures: set[tuple[Any, ...]] = set()
                self._append_unique_proposal(
                    proposals, seen_signatures, control, signature=("incumbent",),
                )
                direct_order, direct_surgical_quota = self._direct_mutation_order(
                    real_segment_candidates, chosen_indices,
                    self.best_wk[seg.start_tick:seg.end_tick], envs=int(self.engine.envs),
                )
                if direct_order:
                    direct_rows = real_segment_candidates[direct_order]
                    proposals, bridge_hits = self._phase_shift_candidates(
                        direct_rows, seg, segment_telem,
                        candidate_indices=direct_order,
                        offsets=(0,), bridge_ticks_set=(),
                        proposal_limit=1 + len(direct_order),
                        proposals=proposals, seen_signatures=seen_signatures,
                        include_control=False,
                    )
                proposals, added_hits = self._phase_shift_candidates(
                    selected, seg, segment_telem,
                    candidate_indices=chosen_indices.tolist(),
                    offsets=(-2, -1, 1, 2), bridge_ticks_set=(8, 16),
                    proposal_limit=int(self.engine.envs),
                    proposals=proposals, seen_signatures=seen_signatures,
                    include_control=False,
                )
                bridge_hits += added_hits
            timing_s["splice_s"] += time.perf_counter() - stage_started

        if proposals:
            envs = int(self.engine.envs)
            stage_started = time.perf_counter()
            full_batch, full_candidates, active_mask = self._prepare_suffix_batch(
                proposals, self.best_wk, start_tick=seg.start_tick, envs=envs,
            )
            timing_s["splice_s"] += time.perf_counter() - stage_started
            num_real_proposals = len(full_candidates)
            active_mask = active_mask.to(device=self.engine.device)
            # Candidate batch starts from the captured segment prefix state;
            # this avoids replaying every prefix tick for every proposal.
            stage_started = time.perf_counter()
            restore_start_state()
            timing_s["restore2_s"] += time.perf_counter() - stage_started
            stage_started = time.perf_counter()
            full = self.engine.rollout_batch_8ms(
                full_batch, active_mask=active_mask, start_tick=seg.start_tick,
            )
            real = slice(0, num_real_proposals)
            best_eff = float(self.best_prof.effective_ms)
            race_better = (full.race_ms < self.best_race_ms) | (
                (full.race_ms == self.best_race_ms) & (full.effective_ms < best_eff - _SUBTICK_EFF_EPS_MS)
            )
            full_wall = getattr(full, "wall_ticks", torch.zeros_like(full.race_ms))
            full_heavy = getattr(full, "heavy_slams", torch.zeros_like(full.race_ms))
            full_drop = getattr(full, "max_wall_drop_kmh", torch.zeros_like(full.race_ms, dtype=torch.float32))
            full_air = getattr(full, "airborne_starts", torch.zeros_like(full.race_ms))
            full_rescues = getattr(full, "rescues", torch.zeros_like(full.race_ms))
            full_finished = getattr(full, "finished", torch.zeros_like(full.race_ms, dtype=torch.bool))
            incumbent_control = {
                "finished": bool(full_finished[0].item()),
                "race_ms": int(full.race_ms[0].item()),
                "effective_ms": float(full.effective_ms[0].item()),
                "wall_ticks": int(full_wall[0].item()),
                "airborne_starts": int(full_air[0].item()),
                "rescues": int(full_rescues[0].item()),
            }
            wall_bad = (full_wall > self.config.max_wall_ticks) | (full_heavy > 0) | (full_drop > self.config.max_wall_drop_kmh)
            admission = full_finished & (~wall_bad) & (full_rescues == 0) & (full_air == 0) & race_better
            rejection["wall_kill"] = int(wall_bad[real].sum().item())
            rejection["air_kill"] = int((full_air[real] > 0).sum().item())
            rejection["rescue_kill"] = int((full_rescues[real] > 0).sum().item())
            rejection["dnf"] = int((~full_finished[real]).sum().item())
            rejection["slower"] = int((full_finished[real] & (~wall_bad[real]) & (full_air[real] == 0) & (full_rescues[real] == 0) & ~race_better[real]).sum().item())
            live = full_finished[real]
            real_wall_bad = wall_bad[real]
            real_air = full_air[real]
            real_rescues = full_rescues[real]
            real_better = race_better[real]
            # Raw rejection counters may overlap (e.g. a DNF can also have a
            # wall collision). proposal_outcomes is an exclusive partition.
            proposal_outcomes["dnf"] = int((~full_finished[real]).sum().item())
            proposal_outcomes["wall_kill"] = int((live & real_wall_bad).sum().item())
            proposal_outcomes["air_kill"] = int((live & (~real_wall_bad) & (real_air > 0)).sum().item())
            proposal_outcomes["rescue_kill"] = int((live & (~real_wall_bad) & (real_air == 0) & (real_rescues > 0)).sum().item())
            proposal_outcomes["slower"] = int((live & (~real_wall_bad) & (real_air == 0) & (real_rescues == 0) & (~real_better)).sum().item())
            race_delta = (full.race_ms[real] - int(self.best_race_ms)).to(torch.float32)
            eff_delta = (full.effective_ms[real] - best_eff).to(torch.float32)
            rank_score = -(race_delta * 1000.0 + eff_delta)
            ranked, _ = search.packed_clean_topk(rank_score, admission[real], top_k=num_real_proposals)
            batch_admitted = int(admission[real].sum().item())
            timing_s["full_s"] += time.perf_counter() - stage_started
            # The batch is a filter. Verify up to top_k finalists so a false
            # positive in the first lane cannot waste the whole iteration.
            ranked_slots = ranked.detach().cpu().tolist()[:max(1, int(self.config.top_k))]
            stage_started = time.perf_counter()
            for slot in ranked_slots:
                profiled_candidates += 1
                candidate_suffix = np.asarray(full_candidates[int(slot)], dtype=np.uint8)
                candidate = np.concatenate((self.best_wk[:seg.start_tick], candidate_suffix), axis=0)
                candidate_with_margin = np.concatenate((candidate, np.tile(
                    np.asarray([[1, 0, 0, 0, 0, 0, 0]], dtype=np.uint8), (256, 1),
                )), axis=0)
                passed, prof = self._clean_candidate(candidate_with_margin)
                if not passed:
                    rejection["profile_reject"] += 1
                    proposal_outcomes["profile_reject"] += 1
                    continue
                candidate = np.asarray(prof.wk, dtype=np.uint8)
                if self.config.verify_js:
                    self.config.work_dir.mkdir(parents=True, exist_ok=True)
                    temp = self.config.work_dir / ".mab_greedy_verify.json"
                    try:
                        assert_scheme_a_clean(temp)
                        export_8ms_fingering_json(
                            temp, candidate, resolved=self.engine.resolved, race_ms=prof.race_ms,
                            airborne_starts=prof.airborne_starts, wall_ticks=prof.wall_ticks,
                            rescues=prof.rescues, heavy_slams=prof.heavy_slams,
                            max_wall_drop_kmh=prof.max_wall_drop,
                        )
                        verified = self.engine.verify_trajectory(
                            temp, max_wall_ticks=self.config.max_wall_ticks,
                            max_wall_drop_kmh=self.config.max_wall_drop_kmh,
                            expect_finish=True, run_js=True,
                        )
                    finally:
                        temp.unlink(missing_ok=True)
                    if not bool(verified.passed):
                        rejection["js_reject"] += 1
                        proposal_outcomes["js_reject"] += 1
                        continue
                old_race_ms = self.best_race_ms
                old_effective_ms = float(self.best_prof.effective_ms)
                gain = float(old_race_ms - prof.race_ms)
                if gain <= 0.0:
                    gain = max(0.0, old_effective_ms - float(prof.effective_ms))
                self.best_wk, self.best_prof, self.best_race_ms = candidate.copy(), prof, int(prof.race_ms)
                promoted = True
                rejection["promoted"] += 1
                proposal_outcomes["promoted"] += 1
                self.snapshot_pool = getattr(self.engine, "snapshots", None)
                self.scheduler.best_race_ms = self.best_race_ms
                self.prefix_profile_cache = search.build_prefix_profile_cache(self.engine, [])
                break
            timing_s["verify_s"] += time.perf_counter() - stage_started
            rejection["unverified_admitted"] = max(0, batch_admitted - profiled_candidates)
            proposal_outcomes["unverified_admitted"] = rejection["unverified_admitted"]
        if (
            not promoted
            and segment_telem_for_handoff is not None
            and candidates_for_handoff is not None
            and clean_for_handoff is not None
        ):
            closed_loop_handoffs_tried, closed_loop_promoted, handoff_gain = self._try_closed_loop_handoffs(
                seg, segment_telem_for_handoff, candidates_for_handoff, clean_for_handoff,
            )
            if closed_loop_promoted:
                promoted = True
                gain = handoff_gain
        if promoted:
            self._export_pb()
        self.scheduler.record(arm, gain)
        elapsed_s = time.perf_counter() - iteration_started
        telemetry = {"iteration": self.scheduler.iteration, "segment_id": seg.segment_id, "operator": arm.operator, "ucb_score": score, "candidates_evaluated": num_real_proposals, "mutations_screened": min(len(candidates), int(self.engine.envs)), "proposals": num_real_proposals, "direct_surgical": int(direct_surgical_quota) if np.asarray(candidates).size else 0, "soft_bridge_hits": bridge_hits, "clean_finishers": clean_count, "batch_admitted": batch_admitted, "profiled_candidates": profiled_candidates, "incumbent_control": incumbent_control, "manifold_penalty_mean": manifold_penalty_mean if np.asarray(candidates).size else 0.0, "manifold_weight": manifold_weight if np.asarray(candidates).size else 0.0, "backend_orchestrator": bool(getattr(self.engine, "orchestrator", None) is not None), "timing_s": timing_s, "proposal_outcomes": proposal_outcomes, "closed_loop_handoffs_tried": closed_loop_handoffs_tried, "closed_loop_promoted": int(closed_loop_promoted), "gain_ms": gain, "best_race_ms": self.best_race_ms, "elapsed_s": elapsed_s, "dnf": rejection["dnf"], "segment_filter": segment_filter, "rejections": rejection, "operator_contribution_ranking": self.scheduler.operator_contribution_ranking()}
        self.config.work_dir.mkdir(parents=True, exist_ok=True)
        with (self.config.work_dir / "mab_greedy_telemetry.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(telemetry, ensure_ascii=False) + "\n")
            stream.flush()
        print(
            f"iteration={telemetry['iteration']} operator={arm.operator} "
            f"gain_ms={gain:.1f} best_race_ms={self.best_race_ms} "
            f"segment={seg.segment_id} mutations={len(candidates)} proposals={num_real_proposals} hits={bridge_hits} "
            f"control_clean={bool(incumbent_control and incumbent_control['finished'] and incumbent_control['wall_ticks'] <= self.config.max_wall_ticks and incumbent_control['airborne_starts'] == 0 and incumbent_control['rescues'] == 0)} "
            f"wall_kill={rejection['wall_kill']} air_kill={rejection['air_kill']} "
            f"rescue_kill={rejection['rescue_kill']} dnf={rejection['dnf']} "
            f"slower={rejection['slower']} profile_reject={rejection['profile_reject']} "
            f"js_reject={rejection['js_reject']} promoted={rejection['promoted']} "
            f"closed_loop={closed_loop_promoted}/{closed_loop_handoffs_tried} "
            f"t_res={timing_s['restore1_s'] + timing_s['restore2_s']:.3f} "
            f"t_seg={timing_s['segment_s']:.3f} t_spl={timing_s['splice_s']:.3f} "
            f"t_ful={timing_s['full_s'] + timing_s['verify_s']:.3f} "
            f"best_ms={self.best_race_ms} elapsed_s={elapsed_s:.2f}", flush=True
        )
        if self.config.resume_state is not None:
            self.scheduler.save_state(self.config.resume_state, best_race_ms=self.best_race_ms)
        return telemetry

    def _export_pb(self) -> None:
        self.config.work_dir.mkdir(parents=True, exist_ok=True)
        out = self.config.work_dir / "mab_greedy_pb.json"
        export_8ms_fingering_json(
            out, self.best_wk, resolved=self.engine.resolved, race_ms=self.best_race_ms,
            airborne_starts=self.best_prof.airborne_starts, wall_ticks=self.best_prof.wall_ticks,
            rescues=self.best_prof.rescues, heavy_slams=self.best_prof.heavy_slams,
            max_wall_drop_kmh=self.best_prof.max_wall_drop, source="gpu_engine_mab_greedy",
        )
        if self.config.exit_feedback_dir is not None:
            dst = Path(self.config.exit_feedback_dir) / "mab_greedy_pb.json"
            assert_scheme_a_clean(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            temp = dst.with_suffix(dst.suffix + ".tmp")
            temp.write_bytes(out.read_bytes())
            os.replace(temp, dst)

    def run(self, iterations: int | None = None) -> list[dict[str, Any]]:
        return [self.run_iteration() for _ in range(max(0, int(self.config.iterations if iterations is None else iterations)))]


__all__ = [
    "BleedingSegment", "discover_bleeding_segments", "OPERATOR_NAMES", "BanditArm",
    "MultiArmedBanditScheduler", "segment_resources_admissible", "generate_key_edge_mutate", "generate_kuaila_rdown",
    "generate_rlink_chain", "generate_drag_boost_chain", "generate_apex_rebuild", "light_wall_admissible",
    "MabGreedyConfig", "GreedySegmentOptimizer",
]

