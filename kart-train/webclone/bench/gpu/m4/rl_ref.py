"""Reference RL environment for the GPU tick engine's PPO adapter.

This is the correctness-first path: the vehicle runs through ``physref`` with
live ray queries from ``live_queries.Scene``, while route projection, reward,
outcome rules and the 82-float observation are exact Python ports of
``kartrl.ts``, ``kartenv.ts``, ``exceed-reward.ts``, ``reverse-guard.ts``,
``finish-context.ts``, and ``ksv-reference.ts``.
"""

from __future__ import annotations

import copy
import json
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

PROFILE = bool(os.environ.get("KART_PROFILE"))

try:
    from .live_queries import LiveQueryStream, Scene
    from .ray_grid import RayGrid
    from .track_meta import TrackMeta, project_section_distance
except ImportError:  # direct script execution from the gpu directory
    from live_queries import LiveQueryStream, Scene  # type: ignore
    from ray_grid import RayGrid  # type: ignore
    from track_meta import TrackMeta, project_section_distance  # type: ignore
from physref import (
    KEY_ORDER, KartAnimation, PageInput, Runtime, V3, Vehicle, decode_action, f,
    frame_end as _phys_frame_end, frame_header, handle_driving_command, keys_for,
    load_state, load_vehicle, post_frame, substep as _phys_substep,
    sync_presentation_fields, update_event_gravity, advance_obstacle_suppression,
    apply_jump_surface_tuning, vec3,
)


N_GATES = 5
OBS_DIM = 160
RAY_DEG = (-90, -60, -40, -25, -12, 0, 12, 25, 40, 60, 90)
RAY_COS = tuple(math.cos(math.radians(x)) for x in RAY_DEG)
RAY_SIN = tuple(math.sin(math.radians(x)) for x in RAY_DEG)
RAY_RANGE = tuple(30 if abs(x) >= 60 else 80 for x in RAY_DEG)
RAY_STEPS = (2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 8, 8, 8)
FALL_PROBE_M = 30.0
REWARD_PER_M = 0.05
WALL_PENALTY_M = 0.4
FALL_PENALTY = 5.0
STALL_PENALTY = 3.0
RESCUE_PENALTY_M = 2.5
RESCUE_LIMIT = 3
RESCUE_GRACE_STEPS = 3
REVERSE_LIMIT_M = 40.0
ROUTE_REWIND_M = 20.0
STALL_TICKS = 300
CREEP_TICKS = 600
CREEP_MIN_M = 20.0
MISSING_GROUND_GRACE_TICKS = 120
PENALTY_TICKS = 2
BOOSTER_SLOT = 6
TEAM_BOOSTER_SLOT = 14
KSV_REFERENCE_FORMAT = "kart-ksv-reference-v1"

OUTCOME = {
    "running": 0,
    "finished": 1,
    "fell": 2,
    "stuck": 3,
    "noProgress": 4,
    "truncated": 5,
}


def _u32(x: float | int) -> int:
    return int(math.trunc(float(x))) & 0xFFFFFFFF


# Record tris_path on Scene instances (idempotent, shared flag with live_device.py)
# so the reference path can load exact float32 b/c vertices.
if not getattr(Scene, "_obb_patched", False):
    _orig_scene_init = Scene.__init__

    def _patched_scene_init(self, tris_path: str, cells_path: str, device="cuda"):
        _orig_scene_init(self, tris_path, cells_path, device=device)
        self._tris_path = tris_path

    Scene.__init__ = _patched_scene_init
    Scene._obb_patched = True


def _js_triangle_normals(a: np.ndarray, b: np.ndarray, c: np.ndarray,
                         col9_ny: np.ndarray | None = None) -> np.ndarray:
    """JS track-road-extraction.ts triangleNormal: model-space [x, -z, y] (xzy summation)."""
    F32 = np.float32
    if a.shape[0] == 0:
        return np.zeros((0, 3), dtype=F32)
    am0, am1, am2 = a[:, 0], -a[:, 2], a[:, 1]
    bm0, bm1, bm2 = b[:, 0], -b[:, 2], b[:, 1]
    cm0, cm1, cm2 = c[:, 0], -c[:, 2], c[:, 1]
    ab0, ab1, ab2 = F32(bm0 - am0), F32(bm1 - am1), F32(bm2 - am2)
    ac0, ac1, ac2 = F32(cm0 - am0), F32(cm1 - am1), F32(cm2 - am2)
    nm0 = F32(F32(ab1 * ac2) - F32(ab2 * ac1))
    nm1 = F32(F32(ab2 * ac0) - F32(ab0 * ac2))
    nm2 = F32(F32(ab0 * ac1) - F32(ab1 * ac0))
    sq = F32(F32(F32(nm0 * nm0) + F32(nm1 * nm1)) + F32(nm2 * nm2))
    length = np.sqrt(sq.astype(np.float64)).astype(F32)
    ok = length != 0.0
    safe = np.where(ok, length, F32(1.0))
    um0 = np.where(ok, F32(nm0 / safe), F32(1.0))
    um1 = np.where(ok, F32(nm1 / safe), F32(1.0))
    um2 = np.where(ok, F32(nm2 / safe), F32(1.0))
    normals = np.stack([um0, um2, -um1], axis=1).astype(F32)
    if col9_ny is not None and col9_ny.shape[0] == normals.shape[0]:
        flip = (col9_ny * normals[:, 1]) < 0.0
        if np.any(flip):
            normals[flip] = -normals[flip]
    return normals


def align_scene_with_js(scene: Scene) -> None:
    """Load exact vertices and JS-order triangle normals into ``scene`` (idempotent).

    Produces the same ``normal``/``normal_y``/``t_normal``/``t_ny`` values as
    ``live_device._ensure_scene_obb`` so CPU reference and GPU paths agree.
    """
    if getattr(scene, "_js_aligned", False):
        return
    import torch

    path = getattr(scene, "_tris_path", None)
    col9 = None
    if path and os.path.isfile(path):
        tris = json.load(open(path, encoding="utf-8"))["triangles"]
        a = np.array([t[:3] for t in tris], dtype=np.float32).reshape(-1, 3)
        b = np.array([t[3:6] for t in tris], dtype=np.float32).reshape(-1, 3)
        c = np.array([t[6:9] for t in tris], dtype=np.float32).reshape(-1, 3)
        if tris and len(tris[0]) > 9:
            col9 = np.array([t[9] for t in tris], dtype=np.float32)
    else:
        a = np.asarray(scene.a, dtype=np.float32)
        b = (a + scene.t_ab[:-1].detach().cpu().numpy()).astype(np.float32)
        c = (a + scene.t_ac[:-1].detach().cpu().numpy()).astype(np.float32)
    normals = _js_triangle_normals(a, b, c, col9)
    scene._exact_abc = (a, b, c)
    scene.normal = normals
    scene.normal_y = np.abs(normals[:, 1]).astype(np.float32)
    pad = np.vstack([normals, np.zeros((1, 3), np.float32)])
    scene.t_normal = torch.tensor(pad, device=scene.dev, dtype=torch.float32)
    scene.t_ny = torch.tensor(np.append(scene.normal_y, np.float32(0.0)),
                              device=scene.dev, dtype=torch.float32)
    scene._js_aligned = True


def _imul32(a: int, b: int) -> int:
    return ((a & 0xFFFFFFFF) * (b & 0xFFFFFFFF)) & 0xFFFFFFFF


class Mulberry32:
    """Bit-exact port of env-server.ts Mulberry32 PRNG."""

    __slots__ = ("state",)

    def __init__(self, seed: int = 1, *, pre_hashed: bool = False):
        s = int(seed)
        self.state = (s & 0xFFFFFFFF) if pre_hashed else ((s * 2654435761) & 0xFFFFFFFF)

    def random(self) -> float:
        self.state = (self.state + 0x6D2B79F5) & 0xFFFFFFFF
        t = self.state
        t = _imul32(t ^ (t >> 15), t | 1)
        t = (t ^ (t + _imul32(t ^ (t >> 7), t | 61))) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0

    def __call__(self) -> float:
        return self.random()


def _finite_num(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"KSV reference {name} is not a number")
    return float(value)


class KsvReference:
    """Exact Python port of bench/ksv-reference.ts."""

    def __init__(self, data: dict):
        if not isinstance(data, dict) or data.get("format") != KSV_REFERENCE_FORMAT:
            raise ValueError("KSV reference has an unknown format")
        track = data.get("track")
        if not isinstance(track, str) or not track:
            raise ValueError("KSV reference has no track")
        samples = data.get("samples")
        if not isinstance(samples, list) or len(samples) < 2:
            raise ValueError("KSV reference has no time samples")
        line = data.get("line")
        if not isinstance(line, list) or len(line) < 2:
            raise ValueError("KSV reference has no route line")

        self.track: str = track
        self.time_ms: float = _finite_num(data.get("timeMs"), "timeMs")
        self.finish_progress: float = _finite_num(data.get("finishProgress"), "finishProgress")
        self.finish_speed: float = _finite_num(data.get("finishSpeed"), "finishSpeed")
        if self.time_ms <= 0 or self.finish_progress <= 0 or self.finish_speed < 0:
            raise ValueError("KSV reference values are out of range")

        times = np.empty(len(samples), dtype=np.float64)
        progress = np.empty(len(samples), dtype=np.float64)
        for i, row in enumerate(samples):
            if not isinstance(row, list) or len(row) < 2:
                raise ValueError(f"KSV reference sample {i} is invalid")
            times[i] = _finite_num(row[0], f"sample {i} time")
            progress[i] = max(0.0, _finite_num(row[1], f"sample {i} progress"))
            if i and times[i] < times[i - 1]:
                raise ValueError("KSV reference times are not sorted")
        if progress[0] != 0.0:
            raise ValueError("KSV reference must start at progress 0")
        self.times = times
        self.progress = progress

        lp = np.empty(len(line), dtype=np.float64)
        lx = np.empty(len(line), dtype=np.float64)
        lz = np.empty(len(line), dtype=np.float64)
        for i, row in enumerate(line):
            if not isinstance(row, list) or len(row) < 3:
                raise ValueError(f"KSV reference line point {i} is invalid")
            lp[i] = _finite_num(row[0], f"line {i} progress")
            lx[i] = _finite_num(row[1], f"line {i} x")
            lz[i] = _finite_num(row[2], f"line {i} z")
        self.line_progress = lp
        self.line_x = lx
        self.line_z = lz

        spans: list[list[float]] = []
        for i in range(len(lp) - 1):
            if math.hypot(lx[i + 1] - lx[i], lz[i + 1] - lz[i]) > 8.0:
                start, end = i, i + 1
                while start > 0 and math.hypot(lx[start] - lx[start - 1], lz[start] - lz[start - 1]) < 0.5:
                    start -= 1
                while end + 1 < len(lp) and math.hypot(lx[end + 1] - lx[end], lz[end + 1] - lz[end]) < 0.5:
                    end += 1
                spans.append([float(lp[start] - 10.0), float(lp[end] + 10.0)])
        spans.sort(key=lambda pair: pair[0])
        self.gap_spans: list[tuple[float, float]] = []
        merged: list[list[float]] = []
        for span in spans:
            if merged and span[0] <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], span[1])
            else:
                merged.append([span[0], span[1]])
        self.gap_spans = [(lo, hi) for lo, hi in merged]

    @classmethod
    def from_source(cls, source: "KsvReference | dict | str | Path | None") -> "KsvReference | None":
        if source is None or source == "":
            return None
        if isinstance(source, cls):
            return source
        if isinstance(source, dict):
            return cls(source)
        path = Path(source)
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def progress_at(self, ms: float) -> float:
        if ms <= 0.0:
            return 0.0
        if ms >= self.time_ms:
            extra = (ms - self.time_ms) / 1000.0
            return self.finish_progress + self.finish_speed * extra
        lo, hi = 0, len(self.times) - 1
        while hi - lo > 1:
            mid = (lo + hi) >> 1
            if self.times[mid] <= ms:
                lo = mid
            else:
                hi = mid
        t0, t1 = float(self.times[lo]), float(self.times[hi])
        p0, p1 = float(self.progress[lo]), float(self.progress[hi])
        if t1 <= t0:
            return p1
        return p0 + (p1 - p0) * ((ms - t0) / (t1 - t0))

    def point_at(self, progress: float) -> tuple[float, float] | None:
        if progress < 0.0 or progress > self.finish_progress:
            return None
        lo, hi = 0, len(self.line_progress) - 1
        if progress <= self.line_progress[0]:
            return float(self.line_x[0]), float(self.line_z[0])
        if progress >= self.line_progress[hi]:
            return float(self.line_x[hi]), float(self.line_z[hi])
        while hi - lo > 1:
            mid = (lo + hi) >> 1
            if self.line_progress[mid] <= progress:
                lo = mid
            else:
                hi = mid
        p0, p1 = float(self.line_progress[lo]), float(self.line_progress[hi])
        if p1 <= p0:
            return float(self.line_x[hi]), float(self.line_z[hi])
        frac = (progress - p0) / (p1 - p0)
        return (
            float(self.line_x[lo] + (self.line_x[hi] - self.line_x[lo]) * frac),
            float(self.line_z[lo] + (self.line_z[hi] - self.line_z[lo]) * frac),
        )

    def first_time_at(self, progress: float) -> float | None:
        if progress < 0.0 or progress > self.finish_progress:
            return None
        if progress <= self.progress[0]:
            return float(self.times[0])
        lo, hi = 0, len(self.progress) - 1
        while hi - lo > 1:
            mid = (lo + hi) >> 1
            if self.progress[mid] < progress:
                lo = mid
            else:
                hi = mid
        p0, p1 = float(self.progress[lo]), float(self.progress[hi])
        t0, t1 = float(self.times[lo]), float(self.times[hi])
        if p1 <= p0:
            return t1
        return t0 + (t1 - t0) * ((progress - p0) / (p1 - p0))

    def distance_at(self, progress: float, x: float, z: float) -> float:
        pt = self.point_at(progress)
        return math.hypot(x - pt[0], z - pt[1]) if pt is not None else math.inf

    def distance_near(self, progress: float, x: float, z: float, window: float) -> float:
        for lo_gap, hi_gap in self.gap_spans:
            if lo_gap <= progress <= hi_gap:
                return math.inf
        lo_p, hi_p = progress - window, progress + window
        low, high = 0, len(self.line_progress)
        while low < high:
            mid = (low + high) >> 1
            if self.line_progress[mid] < lo_p:
                low = mid + 1
            else:
                high = mid
        best = math.inf
        seen = False
        n = len(self.line_progress)
        i = low
        while i < n and self.line_progress[i] <= hi_p:
            seen = True
            d = math.hypot(x - float(self.line_x[i]), z - float(self.line_z[i]))
            if d < best:
                best = d
            i += 1
        if math.isfinite(best):
            return best
        return math.inf if seen else self.distance_at(progress, x, z)


class ExceedRewardTracker:
    """Exact port of bench/exceed-reward.ts."""

    __slots__ = ("active", "window_steps", "cooldown_steps", "start_kmh", "peak_kmh")

    def __init__(self) -> None:
        self.active = False
        self.window_steps = 0
        self.cooldown_steps = 0
        self.start_kmh = 0.0
        self.peak_kmh = 0.0

    def reset(self, active: bool = False) -> None:
        self.active = bool(active)
        self.window_steps = 0
        self.cooldown_steps = 0
        self.start_kmh = 0.0
        self.peak_kmh = 0.0

    def update(
        self,
        active: bool,
        speed_before_kmh: float,
        speed_after_kmh: float,
        repeat: int,
        reward_per_kmh: float,
    ) -> float:
        decision_seconds = max(0.016, repeat * 0.016)
        if active and not self.active and self.cooldown_steps == 0:
            self.window_steps = max(1, math.ceil(0.4 / decision_seconds))
            self.cooldown_steps = math.ceil(1.0 / decision_seconds)
            self.start_kmh = speed_before_kmh
            self.peak_kmh = speed_after_kmh
        elif self.window_steps > 0:
            self.peak_kmh = max(self.peak_kmh, speed_after_kmh)

        if self.cooldown_steps > 0:
            self.cooldown_steps -= 1
        if self.window_steps > 0:
            self.window_steps -= 1

        reward = 0.0
        if self.window_steps == 0 and self.peak_kmh > 0.0:
            useful_gain = min(80.0, max(0.0, self.peak_kmh - self.start_kmh - 8.0))
            reward = reward_per_kmh * useful_gain
            self.peak_kmh = 0.0
        self.active = bool(active)
        return reward


def advance_reverse_guard(
    best_distance: float,
    rescue_grace: int,
    guard_lap: int,
    route_distance: float,
    lap: int,
    rescued: int,
    limit: float = REVERSE_LIMIT_M,
) -> tuple[float, int, int, bool]:
    """Exact port of bench/reverse-guard.ts."""
    if rescued:
        best_distance = route_distance
        rescue_grace = RESCUE_GRACE_STEPS
    lap_changed = lap != guard_lap
    if lap_changed:
        best_distance = route_distance
    if rescue_grace > 0:
        rescue_grace -= 1
        best_distance = route_distance
    elif not lap_changed and route_distance > best_distance:
        best_distance = route_distance
    reversed_now = (not lap_changed) and rescue_grace == 0 and (route_distance < best_distance - limit)
    return best_distance, rescue_grace, (lap if lap_changed else guard_lap), reversed_now


def _unit_xz(x: float, z: float) -> tuple[float, float]:
    length = math.hypot(x, z) or 1.0
    return x / length, z / length


def _steer_observation(steer: int, previous: float) -> float:
    if steer != 3:
        return -1.0 if steer == 1 else 1.0 if steer == 2 else 0.0
    if previous == 1:
        return -2.0
    return previous if abs(previous) == 2 else 2.0


def encode_action(choice) -> int:
    steer, accel, drift, boost, exceed = choice
    if steer == 3:
        return 72 + int(accel) + 3 * int(drift) + 6 * int(boost) + 12 * int(exceed)
    return int(steer) + 3 * int(accel) + 9 * int(drift) + 18 * int(boost) + 36 * int(exceed)


def decisions_for(ticks: int, repeat: int) -> int:
    return math.ceil(ticks / max(1, repeat))


def _cross3(left: V3, right: V3) -> V3:
    return V3(
        f(f(left.y * right.z) - f(left.z * right.y)),
        f(f(left.z * right.x) - f(left.x * right.z)),
        f(f(left.x * right.y) - f(left.y * right.x)),
    )


def _norm3(v: V3) -> V3:
    len_sq = f(f(f(v.x * v.x) + f(v.y * v.y)) + f(v.z * v.z))
    length = f(math.sqrt(len_sq))
    if length == 0.0:
        return V3(1.0, 1.0, 1.0)
    return V3(f(v.x / length), f(v.y / length), f(v.z / length))


def _reset_vehicle_from_route(v: Vehicle, pos: list[float] | tuple[float, float, float],
                              fwd: list[float] | tuple[float, float, float]) -> None:
    """Bit-exact port of driving/reset-runtime.ts::resetVehicleFromRoute + setBodyBasis."""
    v.body.position = V3(float(pos[0]), float(pos[1]), float(pos[2]))
    v.body.linear_velocity = V3()
    v.body.angular_velocity = V3()
    forward = V3(float(fwd[0]), f(-float(fwd[2])), float(fwd[1]))
    reverse = V3(f(-forward.x), f(-forward.y), f(-forward.z))
    right = _norm3(_cross3(reverse, V3(0.0, 0.0, 1.0)))
    up = _norm3(_cross3(right, reverse))
    # setBodyBasis([ [right.x, reverse.x, up.x], [right.y, reverse.y, up.y], [right.z, reverse.z, up.z] ])
    v.body.right = V3(right.x, right.z, f(-right.y))
    v.body.forward = V3(f(-reverse.x), f(-reverse.z), reverse.y)
    v.body.up = V3(up.x, up.z, f(-up.y))
    sync_presentation_fields(v)


def _start_race_booster(v: Vehicle) -> None:
    """Port of driving/vehicle-commands.ts::startVehicleRaceBooster."""
    if v.runtime.physicsState != 0:
        return
    dur_raw = (
        v.tuning.get("startBoosterTimeItem", v.tuning.get("startBoosterTimeSpeed", 0.0))
        if v.item_mode
        else v.tuning.get("startBoosterTimeSpeed", 0.0)
    )
    duration = max(0, int(math.trunc(float(dur_raw or 0.0))))
    v.runtime.physicsState = 1.0
    v.runtime.stateRemainingMs = float(duration)
    v.state["boostTime"] = duration * 0.001


def _update_mode_inventory(v: Vehicle) -> bool:
    """Port of driving/vehicle-commands.ts::updateVehicleModeInventory."""
    if v.item_mode:
        return False
    gauge_max = f(max(float(v.tuning.get("driftMaxGauge", 1.0) or 1.0), 1.0))
    if v.runtime.committedGauge != gauge_max:
        return False
    v.runtime.resetRefillInitial = 0.0
    v.runtime.resetRefillRemaining = 0.0
    v.runtime.committedGauge = f(v.runtime.committedGauge - gauge_max)
    slots = v.runtime.speed_slots
    for idx, slot in enumerate(slots):
        if slot == -1:
            slots[idx] = BOOSTER_SLOT
            break
    v.state["nitro"] = sum(1 for s in slots if s in (BOOSTER_SLOT, TEAM_BOOSTER_SLOT))
    v.state["boostGauge"] = f(min(gauge_max, f(v.runtime.committedGauge + v.runtime.pendingGauge)) / gauge_max)
    v.state["driftEnergy"] = v.runtime.pendingGauge
    return True


def _convert_team_booster_slots(v: Vehicle, now_ms: float, temporary: bool) -> None:
    """Port of driving/team-gauge.ts::convertVehicleTeamBoosterSlots."""
    slots = v.runtime.speed_slots
    disabled = v.runtime.speed_slot_disabled
    converted = False
    for idx in range(len(slots)):
        if slots[idx] == BOOSTER_SLOT:
            slots[idx] = TEAM_BOOSTER_SLOT
            if temporary and idx < len(disabled):
                disabled[idx] = True
            converted = True
    if converted:
        v.state["nitro"] = sum(1 for s in slots if s in (BOOSTER_SLOT, TEAM_BOOSTER_SLOT))
        if temporary:
            v.runtime.teamSlotWindowEndMs = now_ms + 1000.0


def _settle_instant_wall_charge_exact(v: Vehicle, now_ms: float) -> None:
    """Port of driving/collision-gauges.ts::settleInstantWallCharge (including charger bonus)."""
    r = v.runtime
    cooldown = _u32(v.tuning.get("instAccelGaugeCooldownTime", 0))
    capacity = f(v.tuning.get("instAccelGaugeLength", 0.0))
    if cooldown == 0 or not (capacity > 0):
        return
    now = _u32(now_ms)
    anchor = _u32(r.instantWallCollisionAnchorMs)
    if anchor == 0:
        r.instantWallPreSpeedKmh = r.cachedDisplaySpeedKmh
        return
    if r.instantWallCooldownAnchorMs != 0 or now < _u32(anchor + 500):
        return
    r.instantWallCollisionAnchorMs = 0.0
    r.instantWallCooldownAnchorMs = float(now)
    if f(r.instantWallPreSpeedKmh - r.cachedDisplaySpeedKmh) < v.tuning.get("instAccelGaugeMinVelLoss", 0.0):
        r.instantWallCooldownAnchorMs = 0.0
        return
    base_rate = float(v.tuning.get("chargeInstAccelGaugeByWall", 0.0))
    rate = (
        f(base_rate + float(v.tuning.get("chargeInstAccelGaugeByWallAdded", 0.0)))
        if (r.chargerEnabled and r.chargerActive)
        else base_rate
    )
    charge = f(f(rate) * capacity)
    r.instantGauge = f(min(capacity, f(r.instantGauge + charge)))


def _sample_route_direction(sections: list[dict], section_index: int, local_distance: float) -> list[float] | None:
    """Port of world/route.ts::sampleRoute(sections, state, 0, 0) direction."""
    if section_index < 0 or section_index >= len(sections):
        return None
    section = sections[section_index]
    frames = section.get("frames") or []
    if len(frames) < 2:
        return None
    loc = f(local_distance)
    preceding = 0.0
    for i in range(len(frames) - 1):
        cur = frames[i]
        nxt = frames[i + 1]
        dx = f(nxt["position"][0] - cur["position"][0])
        dy = f(nxt["position"][1] - cur["position"][1])
        dz = f(nxt["position"][2] - cur["position"][2])
        seg_len = f(math.sqrt(f(f(f(dx * dx) + f(dz * dz)) + f(dy * dy))))
        end_dist = f(preceding + seg_len)
        if preceding <= loc <= end_dist:
            frac = f(f(loc - preceding) / seg_len) if seg_len != 0.0 else f(math.nan)
            cf, nf = cur["forward"], nxt["forward"]
            return [
                f(cf[0] + f(f(nf[0] - cf[0]) * frac)),
                f(cf[1] + f(f(nf[1] - cf[1]) * frac)),
                f(cf[2] + f(f(nf[2] - cf[2]) * frac)),
            ]
        preceding = end_dist
    return None


class _LiveVehicleQueryStream(LiveQueryStream):
    """LiveQueryStream with bit-exact p3553 OBB triangle collision queries."""

    def __init__(self, scene: Scene, vehicle: Vehicle):
        super().__init__(scene, None)
        self.vehicle = vehicle

    def obb(self) -> list[dict]:
        scene = self.scene
        cache = getattr(scene, "_obb_cache", None)
        if cache is None:
            align_scene_with_js(scene)
            a, b, c = scene._exact_abc
            min_y = np.minimum(np.minimum(a[:, 1], b[:, 1]), c[:, 1]).astype(np.float64)
            max_y = np.maximum(np.maximum(a[:, 1], b[:, 1]), c[:, 1]).astype(np.float64)
            cell_map: dict[int, np.ndarray] = {}
            for k_idx, key in enumerate(scene.keys):
                s0, s1 = int(scene.starts[k_idx]), int(scene.starts[k_idx + 1])
                if s1 > s0:
                    cell_map[int(key)] = scene.owners[s0:s1]
            cache = (a, b, c, min_y, max_y, cell_map)
            setattr(scene, "_obb_cache", cache)

        a_all, b_all, c_all, min_y, max_y, cell_map = cache
        v = self.vehicle
        body, shape = v.body, v.shape
        raw_h = float(v.runtime.event_scale_primary.z) if v.runtime.event_scale_primary.z else float(shape["rawHeight"])
        sx = float(v.runtime.event_scale_primary.x) if v.runtime.event_scale_primary.x else float(shape["scaleX"])
        sy = float(v.runtime.event_scale_primary.y) if v.runtime.event_scale_primary.y else float(shape["scaleY"])
        vertical = f(f(0.4) * raw_h) if raw_h > 1.0 else raw_h

        up, right, fwd, pos = body.up, body.right, body.forward, body.position
        v0x, v0y, v0z = f(up.x * vertical), f(up.y * vertical), f(up.z * vertical)
        bcx, bcy, bcz = f(pos.x + v0x), f(pos.y + v0y), f(pos.z + v0z)
        hx = f(float(shape["rawHalfWidth"]) * sx)
        hy = f(float(shape["rawHalfLength"]) * sy)
        hz = f(f(0.699999988079071) * vertical)

        # orientedBoxBounds (collision-geometry.ts:170-202)
        center_x, center_y, center_z = f(bcx), f(-bcz), f(bcy)
        x_x, x_y, x_z = f(right.x), f(-fwd.x), f(up.x)
        y_x, y_y, y_z = f(-right.z), f(fwd.z), f(-up.z)
        z_x, z_y, z_z = f(right.y), f(-fwd.y), f(up.y)
        b0 = b1 = b2 = b3 = b4 = b5 = 0.0
        for corner in range(8):
            px = hx if (corner & 4) else -hx
            py = hy if (corner & 2) else -hy
            pz = hz if (corner & 1) else -hz
            wx = f(f(f(f(x_x * px) + f(x_y * py)) + f(x_z * pz)) + center_x)
            wy = f(f(f(f(y_x * px) + f(y_y * py)) + f(y_z * pz)) + center_y)
            wz = f(f(f(f(z_x * px) + f(z_y * py)) + f(z_z * pz)) + center_z)
            if corner == 0:
                b0 = b3 = wx
                b1 = b4 = wy
                b2 = b5 = wz
            else:
                if b0 > wx: b0 = wx
                if b1 > wy: b1 = wy
                if b2 > wz: b2 = wz
                if wx > b3: b3 = wx
                if wy > b4: b4 = wy
                if wz > b5: b5 = wz

        min_cx = int(math.trunc(f(b0 * f(0.25))))
        max_cx = int(math.trunc(f(b3 * f(0.25))))
        min_cy = int(math.trunc(f(b1 * f(0.25))))
        max_cy = int(math.trunc(f(b4 * f(0.25))))

        candidates: list[int] = []
        seen: set[int] = set()
        for cy_cell in range(min_cy, max_cy + 1):
            for cx_cell in range(min_cx, max_cx + 1):
                occ = cell_map.get(cx_cell * 67108864 + cy_cell)
                if occ is None:
                    continue
                for raw_idx in occ:
                    idx = int(raw_idx)
                    if idx in seen:
                        continue
                    if max_y[idx] < b2 or b5 < min_y[idx]:
                        continue
                    seen.add(idx)
                    candidates.append(idx)

        if not candidates:
            return []

        cand = np.asarray(candidates, dtype=np.int32)
        F32 = np.float32
        ta = a_all[cand]
        tb = b_all[cand]
        tc = c_all[cand]
        c_x, c_y, c_z = F32(bcx), F32(bcy), F32(-bcz)
        ax, az, ay = F32(ta[:, 0] - c_x), F32(F32(-ta[:, 2]) - c_z), F32(ta[:, 1] - c_y)
        bx, bz, by = F32(tb[:, 0] - c_x), F32(F32(-tb[:, 2]) - c_z), F32(tb[:, 1] - c_y)
        cx, cz, cy = F32(tc[:, 0] - c_x), F32(F32(-tc[:, 2]) - c_z), F32(tc[:, 1] - c_y)

        def proj(vx, vz, vy, axis, flip: bool):
            axx = F32(-axis.x if flip else axis.x)
            azz = F32(axis.z if flip else -axis.z)
            ayy = F32(-axis.y if flip else axis.y)
            return F32(F32(F32(axx * vx) + F32(azz * vz)) + F32(ayy * vy))

        axp, ayp, azp = proj(ax, az, ay, right, False), proj(ax, az, ay, fwd, True), proj(ax, az, ay, up, False)
        bxp, byp, bzp = proj(bx, bz, by, right, False), proj(bx, bz, by, fwd, True), proj(bx, bz, by, up, False)
        cxp, cyp, czp = proj(cx, cz, cy, right, False), proj(cx, cz, cy, fwd, True), proj(cx, cz, cy, up, False)

        abx, aby, abz = F32(bxp - axp), F32(byp - ayp), F32(bzp - azp)
        bcx_e, bcy_e, bcz_e = F32(cxp - bxp), F32(cyp - byp), F32(czp - bzp)
        cax, cay, caz = F32(axp - cxp), F32(ayp - cyp), F32(azp - czp)
        fhx, fhy, fhz = F32(hx), F32(hy), F32(hz)

        def sep_interval(mn, mx, lim):
            low = np.where(mx > mn, mn, mx)
            high = np.where(mx > mn, mx, mn)
            return (low > lim) | (F32(-lim) > high)

        def edge_x(ey, ez, p1y, p1z, p2y, p2z):
            return sep_interval(
                F32(F32(ez * p1y) - F32(ey * p1z)),
                F32(F32(ez * p2y) - F32(ey * p2z)),
                F32(F32(np.abs(ez) * fhy) + F32(np.abs(ey) * fhz)),
            )

        def edge_y(ex, ez, p1x, p1z, p2x, p2z):
            return sep_interval(
                F32(F32(F32(-ez) * p1x) + F32(ex * p1z)),
                F32(F32(F32(-ez) * p2x) + F32(ex * p2z)),
                F32(F32(np.abs(ez) * fhx) + F32(np.abs(ex) * fhz)),
            )

        def edge_z(ex, ey, p1x, p1y, p2x, p2y):
            return sep_interval(
                F32(F32(ey * p1x) - F32(ex * p1y)),
                F32(F32(ey * p2x) - F32(ex * p2y)),
                F32(F32(np.abs(ey) * fhx) + F32(np.abs(ex) * fhy)),
            )

        sep = (
            edge_x(aby, abz, ayp, azp, cyp, czp)
            | edge_y(abx, abz, axp, azp, cxp, czp)
            | edge_z(abx, aby, bxp, byp, cxp, cyp)
            | edge_x(bcy_e, bcz_e, ayp, azp, cyp, czp)
            | edge_y(bcx_e, bcz_e, axp, azp, cxp, czp)
            | edge_z(bcx_e, bcy_e, axp, ayp, bxp, byp)
            | edge_x(cay, caz, ayp, azp, byp, bzp)
            | edge_y(cax, caz, axp, azp, bxp, bzp)
            | edge_z(cax, cay, bxp, byp, cxp, cyp)
            | (np.minimum(np.minimum(axp, bxp), cxp) > fhx)
            | (F32(-fhx) > np.maximum(np.maximum(axp, bxp), cxp))
            | (np.minimum(np.minimum(ayp, byp), cyp) > fhy)
            | (F32(-fhy) > np.maximum(np.maximum(ayp, byp), cyp))
            | (np.minimum(np.minimum(azp, bzp), czp) > fhz)
            | (F32(-fhz) > np.maximum(np.maximum(azp, bzp), czp))
        )

        nx = F32(F32(aby * bcz_e) - F32(abz * bcy_e))
        ny = F32(F32(abz * bcx_e) - F32(abx * bcz_e))
        nz = F32(F32(abx * bcy_e) - F32(aby * bcx_e))
        plane = F32(-F32(F32(F32(nx * axp) + F32(ny * ayp)) + F32(nz * azp)))
        nrx = np.where(nx > 0, F32(-fhx), fhx)
        nry = np.where(ny > 0, F32(-fhy), fhy)
        nrz = np.where(nz > 0, F32(-fhz), fhz)
        front = F32(F32(F32(F32(nx * nrx) + F32(ny * nry)) + F32(nz * nrz)) + plane)
        back = F32(F32(F32(F32(nx * F32(-nrx)) + F32(ny * F32(-nry))) + F32(nz * F32(-nrz))) + plane)
        hits = (~sep) & (~(front > 0)) & (back >= 0)
        hit_indices = cand[hits]
        return [
            {"n": [float(scene.normal[ti, 0]), float(scene.normal[ti, 1]), float(scene.normal[ti, 2])]}
            for ti in hit_indices
        ]


class _KartEnvPageInput(PageInput):
    """PageInput that also triggers KartEnv.route()'s startRaceBooster within 100 ms of GO."""

    def __init__(self, owner: "RlEnv"):
        super().__init__()
        self._owner = owner

    def apply_keys(self, v: Vehicle, keys: dict) -> None:
        events = []
        for name, action in KEY_ORDER:
            want = bool(keys.get(name))
            if want != self.held[name]:
                events.append((action, want))
                self.held[name] = want
        if events:
            owner = self._owner
            # Pre-tick clock matches driving-input-bridge.ts:104; rl_ref steps fixed 16.0 ms frames at L1302.
            effective_now = (owner.now - 16.0) if owner._frame_clock_ticked else owner.now

            def _route(effect: dict) -> None:
                snap = self.acc.snapshot()
                kind = effect["kind"]
                if kind == "instant-acceleration" and v.runtime.raceMotionLocked:
                    return
                handle_driving_command(v, effect, snap)
                if kind in ("forward-down", "forward-up") and abs(effective_now - owner.start_at) <= 100.0:
                    _start_race_booster(v)

            self.acc.dispatch(events, _route)


@dataclass
class RlOptions:
    repeat: int = 2
    tick_ms: int = 16
    max_steps: int = 1000
    official_prob: float = 0.25
    laps: int = 2
    seed: int = 1
    rng: Callable[[], float] | None = None
    gauge_reward: float = 0.0
    flying_start: bool = False
    wall_penalty: float = WALL_PENALTY_M
    start_section: int | None = None
    kart: int = 0
    kart_build: str = ""
    race_booster: bool = False
    race_speed: int = 7
    race_version: str = "国服"
    local_wall_penalty: float = 0.0
    local_section_start: int = -1
    local_section_end: int = -1
    equal_branches: bool = False
    wall_speed_penalty: float = 0.0
    finish_aware: bool = True
    finish_drift_guard: bool = True
    mini_boost_reward: float = 0.0
    low_speed_exceed_reward: float = 0.0
    reverse_start: bool = False
    shortcut_reward: float = 0.0
    shortcut_penalty: float = 0.0
    shortcut_practice: float = 0.0
    shortcut_walls: bool = False
    ksv_reference: KsvReference | dict | str | None = None
    ksv_time_reward: float = 0.0
    ksv_route_reward: float = 0.0
    virtual_walls: str = ""
    arc_waste_penalty: float = 0.0
    drift_overflow_penalty: float = 0.0
    nitro_idle_penalty: float = 0.0
    time_penalty: float = 0.0
    obs_v2: bool = False
    hist_frames: int = 1
    physics_version: int = 2

    def __post_init__(self):
        if isinstance(self.physics_version, bool) or self.physics_version not in (1, 2):
            raise ValueError(f"Invalid physicsVersion {self.physics_version!r}")


class RlEnv:
    """One live-query KART environment with 100% kartrl.ts / kartenv.ts parity."""

    def __init__(self, trace_path: str, meta: TrackMeta, scene: Scene,
                 grid: RayGrid, options: RlOptions, *, dual_boost_auto: bool | None = None):
        self.trace_path = trace_path
        self.meta = meta
        self.meta.lap_target = options.laps
        align_scene_with_js(scene)
        # A shared geometry cache can serve old and current trajectories together.
        self.scene = copy.copy(scene)
        self.grid = copy.copy(grid)
        self.scene.physics_version = self.grid.physics_version = options.physics_version
        self.options = options
        self._rng_fn: Callable[[], float] = (
            options.rng if options.rng is not None else Mulberry32(options.seed).random
        )
        self.ksv_ref: KsvReference | None = KsvReference.from_source(options.ksv_reference)
        self._warm_cache: dict = {}
        self.vehicle, self.trace = load_vehicle(trace_path)
        if dual_boost_auto is not None:
            self._ordered_dual_boost_auto = bool(dual_boost_auto)
        self._configure_vehicle_flags(self.vehicle)
        # A caller-supplied KART_GPU_TRACE can be from another physics version.
        # In that case, settle the fresh vehicle under this worker's rules.
        template_version = self.trace.get("physicsVersion", 1)
        if isinstance(template_version, bool) or template_version not in (1, 2):
            raise ValueError(f"Invalid template physicsVersion {template_version!r}")
        self.official_reset_doc: dict | None = (
            self.trace.get("officialReset") if template_version == options.physics_version else None
        )
        self.fresh_vehicle_doc: dict | None = self.trace.get("freshVehicle")
        self.template = self.trace["substeps"][0]["before"]
        self.template_state = self.template.get("state") or {}

        self.obs = np.zeros(OBS_DIM, dtype=np.float32)
        self._frame_clock_ticked = False
        self.page: PageInput = _KartEnvPageInput(self)
        self.now = 10000.0
        self.start_at = 0.0
        self.official = True
        self.done = 0
        self.outcome = 0
        self.steps = 0
        self.progress = 0.0
        self.race_ms = 0.0
        self.ep_outcome = 0
        self.ep_progress = 0.0
        self.ep_steps = 0
        self.ep_race_ms = 0.0
        self.speed_kmh = 0.0
        self.wall = False
        self.route: dict = {}
        self.section = 0
        self._section_before = 0
        self.base = 0.0
        self.potential = 0.0
        self.start_potential = 0.0
        self.best_potential = 0.0
        self.best_step = 0
        self.prev: list[float] = [0.0, 0.0, 0.0, 0.0, 0.0]
        self.gauge = 0.0
        self.boosters = 0
        self.mini_boost_active = False
        self.exceeding = False
        self.exceed_reward = ExceedRewardTracker()
        self.missing_ground_steps = 0
        self.env_rescues = 0
        self.rescues_seen = 0
        self.rescues = 0
        self.rescue_grace = 0
        self.best_distance = 0.0
        self.guard_lap = 1
        self.last_route_distance = 0.0
        self.last_race_ms = 0.0
        self.low_speed_reset_started_at = 0.0
        self.creep_step = 0
        self.creep_progress = 0.0
        self.ksv_reward = 0.0
        self.ksv_pace_on = False
        self.ksv_line_on = False
        self.ksv_anchor_ms = math.nan
        self.ksv_anchor_race_ms = math.nan
        self.shortcut_bonus = 0.0
        self.shortcut_awarded: set[tuple[int, int]] = set()
        self.shortcut_preferred: dict[int, int] = {
            int(fork["section"]): int(fork["preferred"])
            for fork in (meta.info.get("shortcutForks") or [])
        }
        # Lifetime shortcut diagnostics (intentionally survive episode resets, matching kartrl.ts).
        self.shortcut_entries: dict[int, int] = {}
        self.shortcut_choices: dict[int, int] = {}
        self.branch = meta.info.get("branchProgress")
        self._section_distance: list[float] | None = None
        raw_sd = meta.info.get("sectionDistance")
        if raw_sd is not None:
            self._section_distance = [math.nan if x is None else float(x) for x in raw_sd]
        self._lap_distance: float = float(
            meta.info.get("lapDistance") if meta.info.get("lapDistance") is not None else meta.lap_length
        )
        raw_finish = meta.info.get("finish")
        if raw_finish:
            self._finish = {
                "regular": [math.inf if x is None else float(x) for x in raw_finish["regular"]],
                "final": [math.inf if x is None else float(x) for x in raw_finish["final"]],
                "first": int(raw_finish["first"]),
            }
        else:
            self._finish = None
        self.timings = (
            {name: 0.0 for name in ("step", "advance", "physics", "post", "route", "observe")}
            if PROFILE
            else None
        )

    def _configure_vehicle_flags(self, v: Vehicle) -> None:
        v.dual_boost_auto = bool(getattr(self, "_ordered_dual_boost_auto", self.trace.get("dualBoostAuto", True)))
        v.dual_boost_auto_arm = bool(getattr(self, "_ordered_dual_boost_auto", self.trace.get("dualBoostAutoArm", True)))
        v.team_booster = bool(self.trace.get("teamBooster", self.options.race_booster))
        setattr(v, "team_booster_direct", bool(self.trace.get("teamBoosterDirect", self.options.race_speed == 4)))
        setattr(v, "external_team_gauge", bool(self.trace.get("externalTeamGauge", False)))

    def _slot_capacity(self) -> int:
        if self.vehicle.item_mode:
            return max(1, int(self.vehicle.tuning.get("itemSlotCapacity", 2) or 2))
        return max(1, int(self.vehicle.tuning.get("speedSlotCapacity", 2) or 2))

    def _apply_fresh_runtime_extras(self, v: Vehicle, snap_doc: dict | None = None) -> None:
        r = v.runtime
        rt_doc = (snap_doc or {}).get("runtime") or {}
        cap = self._slot_capacity()
        slots = rt_doc.get("speedSlots")
        disabled = rt_doc.get("speedSlotDisabled")
        queue = rt_doc.get("teamGaugeQueue")
        r.speed_slots = [int(x) for x in slots] if isinstance(slots, list) else [-1] * cap
        r.speed_slot_disabled = [bool(x) for x in disabled] if isinstance(disabled, list) else [False] * len(r.speed_slots)
        r.team_gauge_queue = [float(x) for x in queue] if isinstance(queue, list) else []
        r.automatic_reset_interaction_active = bool(rt_doc.get("automaticResetInteractionActive", True))
        if "eventScalePrimary" in rt_doc and rt_doc["eventScalePrimary"] is not None:
            r.event_scale_primary = vec3(rt_doc["eventScalePrimary"])
        if "eventScaleSecondary" in rt_doc and rt_doc["eventScaleSecondary"] is not None:
            r.event_scale_secondary = vec3(rt_doc["eventScaleSecondary"])
        else:
            r.event_scale_secondary = V3(1.0, 1.0, 1.0)
        if "eventScaleTarget" in rt_doc and rt_doc["eventScaleTarget"] is not None:
            r.event_scale_target = vec3(rt_doc["eventScaleTarget"])
        if "eventScaleStart" in rt_doc and rt_doc["eventScaleStart"] is not None:
            r.event_scale_start = vec3(rt_doc["eventScaleStart"])
        anim_doc = (snap_doc or {}).get("animation") or {}
        v.animation = KartAnimation((self.trace.get("profile") or {}).get("clipMs") or {})
        v.animation.state = int(anim_doc.get("state", 0))
        v.animation.entered_at = float(anim_doc.get("enteredAt", 0.0))
        v.animation.override = float(anim_doc.get("override", 0.0))
        v.last_physics_state = float((snap_doc or {}).get("lastPhysicsState", 0.0))

    def _load_fresh_vehicle(self) -> None:
        v = self.vehicle
        self._configure_vehicle_flags(v)
        if self.fresh_vehicle_doc is not None:
            load_state(v, self.fresh_vehicle_doc, self.fresh_vehicle_doc.get("state") or {})
            self._apply_fresh_runtime_extras(v, self.fresh_vehicle_doc)
            return
        # Fallback for legacy trace.json files that lack freshVehicle.
        load_state(v, self.template, self.template_state)
        r = v.runtime
        t = v.tuning
        r.numbers = [0.0] * 90
        r.flags = [0] * 34
        r.teamGaugeTickMs = -1.0
        r.speedSlotReorderedAtMs = -1.0
        r.resultCrashAnchorMs = 4294967295.0
        r.interactionActive = True
        r.driveScale = 1.0
        r.liveForwardAccel = float(t.get("forwardAccel", 0.0))
        r.liveDragFactor = float(t.get("dragFactor", 0.0))
        r.steeringExponentialScale = 1.0
        r.dragScale = 1.0
        r.catchupDragScale = 1.0
        r.catchupSteeringScale = 1.0
        r.draftAccelerationScale = 1.0
        r.chargerDurationScale = 1.0
        r.gravityDivisor = 1.0
        r.chargerEnabled = bool(t.get("chargerEnabled", False))
        r.massGravityForce = f(f(float(t.get("mass", 1.0))) * f(9.8))
        r.gravity = V3(0.0, f(-58.80000305175781), 0.0)
        r.special_normal = V3(0.0, 0.0, -0.0)
        r.contactWorking = True
        r.visual_scale_a = V3(1.0, 1.0, 1.0)
        r.event_scale_primary = V3(
            f(float(v.shape.get("scaleX", 1.0))),
            f(float(v.shape.get("scaleY", 1.0))),
            f(float(v.shape.get("rawHeight", 1.0))),
        )
        v.wheels.hit = [False] * 4
        v.wheels.normals = [V3() for _ in range(4)]
        v.wheels.compression = [0.5, 0.5, 0.5, 0.5]
        v.wheels.compression_delta = [0.0] * 4
        v.wheels.average_normal = V3()
        v.wheels.surface_velocity = V3()
        v.wheels.auxiliary_direction = V3(0.0, 1.0, 0.0)
        v.wheels.grounded = False
        v.wheels.obstacle_ray_hit = False
        v.wheels.surface = None
        v.wheels.rail = False
        v.wheels.rail_id = None
        v.state = {
            "steering": 0.0, "drifting": False, "driftDirection": 0, "driftTime": 0.0,
            "driftEnergy": 0.0, "boostGauge": 0.0, "nitro": 0, "boostTime": 0.0,
            "trackProgress": 0.0, "slipAngle": 0.0, "forwardSpeed": 0.0, "lateralSpeed": 0.0,
            "yawRate": 0.0,
        }
        self._apply_fresh_runtime_extras(v, None)

    def _reset_at_pose(
        self,
        section: int,
        position: list[float] | tuple[float, float, float],
        forward: list[float] | tuple[float, float, float],
    ) -> None:
        """Exact port of KartEnv.resetAt(section, frame)."""
        self._load_fresh_vehicle()
        v = self.vehicle
        _reset_vehicle_from_route(v, position, forward)
        last_len = float(self.meta.sections[self.meta.last]["length"])
        completed = -last_len
        dist = f(completed)
        self.route = {
            "section": int(section),
            "lap": 1,
            "localDistance": 0.0,
            "completedDistance": completed,
            "distance": dist,
        }
        v.state["trackProgress"] = dist
        self.page = _KartEnvPageInput(self)
        self.low_speed_reset_started_at = 0.0
        self.now = 10080.0  # 10_000 + 5 * 16 ms locked clock ticks (no physics substeps)
        self.start_at = self.now - 60000.0
        v.runtime.raceMotionLocked = False
        v.runtime.automaticResetRequest = False
        v.runtime.railResetRequest = False
        p = v.body.position
        self._last_position = [p.x, p.y, p.z]

    # ------------------------------------------------------------------
    # reset
    def reset(self, force_official: bool | None = None,
              warmup: int | None = None) -> np.ndarray:
        rng = self._rng_fn
        starts = self.meta.info.get("starts") or []
        self.official = (
            bool(force_official)
            if force_official is not None
            else (len(starts) == 0 or rng() < self.options.official_prob)
        )

        if self.official:
            if self.official_reset_doc is not None and warmup is None:
                snap = self.official_reset_doc["snap"]
                self._configure_vehicle_flags(self.vehicle)
                load_state(self.vehicle, snap, snap.get("state") or {})
                self._apply_fresh_runtime_extras(self.vehicle, snap)
                self.route = dict(self.official_reset_doc["route"])
                self.now = float(self.official_reset_doc["now"])
                self.start_at = float(self.official_reset_doc["startAt"])
                self.env_rescues = int(self.official_reset_doc.get("rescues", 0))
                p = self.vehicle.body.position
                self._last_position = [p.x, p.y, p.z]
                self.page = _KartEnvPageInput(self)
            else:
                # Legacy trace fallback when officialReset snapshot is absent.
                road_start = self.meta.info.get("roadStart")
                self._load_fresh_vehicle()
                v = self.vehicle
                if road_start:
                    pos = list(road_start["position"])
                    fwd = list(road_start["forward"])
                elif starts:
                    pos = list(starts[0]["position"])
                    fwd = list(starts[0]["forward"])
                else:
                    pos = [0.0, 0.0, 0.0]
                    fwd = [0.0, 0.0, 1.0]
                _reset_vehicle_from_route(v, pos, fwd)
                gy = self.grid.floor_y(None, v.body.position.x, f(v.body.position.y + 10.0), v.body.position.z, 100.0)
                if math.isfinite(gy):
                    v.body.position.y = gy
                self.route = self.meta.reset_route([v.body.position.x, v.body.position.y, v.body.position.z])
                v.state["trackProgress"] = self.route["distance"]
                v.runtime.raceMotionLocked = True
                self.page = _KartEnvPageInput(self)
                self.now = 10000.0
                ticks = 30 if warmup is None else int(warmup)
                self.start_at = self.now + ticks * 16.0
                self._last_position = [v.body.position.x, v.body.position.y, v.body.position.z]
                self._warmup(ticks)
                v.runtime.raceMotionLocked = False
                v.runtime.automaticResetRequest = False
            self.low_speed_reset_started_at = 0.0
        else:
            shortcut_starts = self.meta.info.get("shortcutStarts") or []
            use_shortcut = (
                self.options.start_section is None
                and bool(self.options.shortcut_practice)
                and len(shortcut_starts) > 0
                and rng() < self.options.shortcut_practice
            )
            if self.options.start_section is None:
                pool = shortcut_starts if use_shortcut else starts
            else:
                pool = [s for s in starts if int(s["section"]) == self.options.start_section]
            use = pool if pool else starts
            s = use[int(math.floor(rng() * len(use))) % len(use)]
            side = (rng() * 2.0 - 1.0) * 2.5
            turn = (rng() * 2.0 - 1.0) * 0.15
            sfx, sfz = float(s["forward"][0]), float(s["forward"][2])
            rx, rz = sfz, -sfx
            x = float(s["position"][0]) + rx * side
            z = float(s["position"][2]) + rz * side
            y = self.grid.floor_y(None, x, float(s["position"][1]) + 3.0, z, 7.0)
            if not math.isfinite(y):
                x, y, z = float(s["position"][0]), float(s["position"][1]), float(s["position"][2])
            c, sn = math.cos(turn), math.sin(turn)
            direction = -1.0 if self.options.reverse_start else 1.0
            fwd = [direction * (sfx * c + rx * sn), 0.0, direction * (sfz * c + rz * sn)]
            self._reset_at_pose(int(s["section"]), [x, y, z], fwd)
            if warmup is not None and warmup > 0:
                self._warmup(int(warmup))
            if self.options.finish_aware:
                self.route = {
                    **self.route,
                    "lap": 1 + int(math.floor(rng() * self.options.laps)),
                }
            if self.options.flying_start:
                v = self.vehicle
                uf1 = rng()
                uf2 = rng()
                uf3 = rng()
                speed_kmh = 180.0 + uf1 * 115.0
                speed = speed_kmh / 3.6
                v.body.linear_velocity = V3(fwd[0] * speed, 0.0, fwd[2] * speed)
                v.runtime.localForwardSpeed = f(speed)
                v.runtime.bodySpeed = f(speed)
                v.runtime.cachedDisplaySpeedKmh = f(speed_kmh)
                v.state["forwardSpeed"] = v.runtime.localForwardSpeed
                max_gauge = max(float(v.tuning.get("driftMaxGauge", 1.0) or 1.0), 1.0)
                v.runtime.committedGauge = f(uf2 * 0.95 * max_gauge)
                inst_cap = max(0.0, float(v.tuning.get("instAccelGaugeLength", 0.0) or 0.0))
                if inst_cap > 0.0:
                    u_inst = (uf1 + uf2) - 1.0 if (uf1 + uf2) >= 1.0 else (uf1 + uf2)
                    v.runtime.instantGauge = f(u_inst * 0.95 * inst_cap)
                for _ in range(int(math.floor(uf3 * 3.0))):
                    slots = v.runtime.speed_slots
                    for idx, val in enumerate(slots):
                        if val == -1:
                            slots[idx] = BOOSTER_SLOT
                            break
                cap_f = f(max_gauge)
                v.state["boostGauge"] = f(min(cap_f, f(v.runtime.committedGauge + v.runtime.pendingGauge)) / cap_f)
                v.state["nitro"] = sum(1 for slot in v.runtime.speed_slots if slot == BOOSTER_SLOT)

        self.section = int(self.route["section"])
        self._section_before = self.section
        self.base = 0.0
        self.done = 0
        self.outcome = 0
        self.steps = 0
        self.progress = 0.0
        self.race_ms = 0.0
        self.wall = False
        self.missing_ground_steps = 0
        self.ksv_reward = 0.0
        self.ksv_pace_on = False
        self.ksv_line_on = False
        self.shortcut_bonus = 0.0
        self.shortcut_awarded.clear()
        self.ksv_anchor_ms = math.nan
        self.ksv_anchor_race_ms = math.nan
        self.rescues_seen = self.env_rescues
        self.rescues = 0
        self.rescue_grace = 0
        self.creep_step = 0
        self.creep_progress = 0.0
        self.prev = [0.0, 0.0, 0.0, 0.0, 0.0]
        self._ordered_driver_held = None
        self._ordered_rescues = self.env_rescues
        self.gauge = min(float(self.vehicle.state.get("boostGauge", 0.0)), 1.0)
        self.boosters = int(self.vehicle.state.get("nitro", 0) or 0)
        self.mini_boost_active = self.vehicle.runtime.physicsState == 2
        self.exceeding = bool(self.vehicle.runtime.instantAccelerationActive)
        self.exceed_reward.reset(self.exceeding)
        self.start_potential = self.best_potential = self._local()
        self.potential = self.start_potential
        self.best_step = 0
        self.last_route_distance = float(self.route["distance"])
        self.best_distance = self.last_route_distance
        self.guard_lap = int(self.route["lap"])
        self.last_race_ms = self.now - self.start_at
        self._observe()
        return self.obs

    def _warmup(self, ticks: int) -> None:
        keys = {name: False for name in ("left", "right", "up", "down", "drift", "boost", "exceed")}
        for _ in range(ticks):
            self._advance_frame(keys, check_hazards=False)

    # ------------------------------------------------------------------
    # one 16 ms frame
    def _run_vehicle_frame(self, v: Vehicle, now_ms: float, elapsed_ms: float, inp: dict, streams: list) -> None:
        saved = frame_header(v, now_ms, inp)
        r = v.runtime
        apply_jump_surface_tuning(v)
        r.collisionMotionHit = False
        r.collisionMotionStrength = 0.0
        r.landingMotionTrigger = False
        r.landingShockAudioStrength = 0.0
        update_event_gravity(v, now_ms)
        _settle_instant_wall_charge_exact(v, now_ms)
        advance_obstacle_suppression(v, elapsed_ms)

        remaining = int(elapsed_ms)
        index = 0
        while remaining != 0:
            slice_ms = min(remaining, 2)
            remaining -= slice_ms
            _phys_substep(v, f(f(slice_ms) * f(1e-3)), inp, streams[index])
            index += 1
            r.landingShockAudioStrength = max(r.landingShockAudioStrength, r.collisionResponseMagnitudeB6C)

        team_direct = bool(getattr(v, "team_booster_direct", False))
        grip_race = bool(v.speed_race_mode and v.speed_race_mode.get("kind") == "grip")
        if not v.item_mode and v.team_booster and team_direct and not grip_race:
            # team-gauge.ts: teamBoosterDirect converts slots immediately and skips queue travel.
            orig_team = v.team_booster
            v.team_booster = False
            try:
                _phys_frame_end(v, now_ms, saved, elapsed_ms)
            finally:
                v.team_booster = orig_team
            _convert_team_booster_slots(v, now_ms, False)
            sync_presentation_fields(v)
        else:
            prev_settled = r.teamGaugeSettledAtMs
            _phys_frame_end(v, now_ms, saved, elapsed_ms)
            if v.team_booster and r.teamGaugeFullPending and r.teamGaugeSettledAtMs != prev_settled:
                _convert_team_booster_slots(v, now_ms, True)

    def _repair_backward_route_jump(self, route_before: dict, pos_before: list[float], rescued_this_frame: bool) -> None:
        if rescued_this_frame:
            return
        after = self.route
        if after["lap"] != route_before["lap"]:
            return
        lost = float(route_before["distance"]) - float(after["distance"])
        if lost <= ROUTE_REWIND_M:
            return
        sec_idx = int(route_before["section"])
        if sec_idx < 0 or sec_idx >= len(self.meta.sections):
            return
        direction = _sample_route_direction(self.meta.sections, sec_idx, float(route_before["localDistance"]))
        if direction is None:
            return
        p = self.vehicle.body.position
        dx = p.x - pos_before[0]
        dy = p.y - pos_before[1]
        dz = p.z - pos_before[2]
        moved = math.hypot(dx, dy, dz)
        along = dx * direction[0] + dy * direction[1] + dz * direction[2]
        if not (lost > ROUTE_REWIND_M and lost > moved + 5.0 and along > 0.0):
            return
        sec_len = float(self.meta.sections[sec_idx]["length"])
        local_dist = min(sec_len, float(route_before["localDistance"]) + along)
        comp = float(route_before["completedDistance"])
        self.route = {
            **route_before,
            "localDistance": local_dist,
            "distance": f(comp + local_dist),
        }
        self.vehicle.state["trackProgress"] = self.route["distance"]
        self._last_position = [p.x, p.y, p.z]

    def _advance_frame(self, keys: dict, *, check_hazards: bool = True, ordered_edges=None) -> None:
        started = time.perf_counter() if self.timings is not None else 0.0
        v = self.vehicle
        route_before = dict(self.route)
        pos_before = [v.body.position.x, v.body.position.y, v.body.position.z]
        tick_ms = 16.0 if ordered_edges is None else float(self.options.tick_ms)
        self.now += tick_ms
        self._frame_clock_ticked = True
        try:
            if ordered_edges is None:
                self.page.apply_keys(v, keys)
            else:
                # driveByEdges keeps driver keys across rescue; KartEnv forgets its keyboard.
                events = ordered_edges
                if self._ordered_rescues != self.env_rescues:
                    events = [(action, bool(keys[name])) for name, action in KEY_ORDER
                              if bool(keys[name]) != bool(self.page.held[name])]
                self._ordered_rescues = self.env_rescues
                self.page.held = dict(keys)
                event_ms = self.now if getattr(v, "dual_boost_auto", True) or self.now <= self.start_at else self.now - tick_ms
                def route_ordered(effect):
                    kind = effect["kind"]
                    if kind == "instant-acceleration" and v.runtime.raceMotionLocked:
                        return
                    handle_driving_command(v, effect, self.page.acc.snapshot())
                    if kind in ("forward-down", "forward-up") and abs(event_ms - self.start_at) <= 100.0:
                        _start_race_booster(v)
                self.page.acc.dispatch(events, route_ordered)
        finally:
            self._frame_clock_ticked = False
        inp = self.page.acc.snapshot()
        stream = _LiveVehicleQueryStream(self.scene, v)
        physics_at = time.perf_counter() if self.timings is not None else 0.0
        self._run_vehicle_frame(v, self.now, tick_ms, inp, [stream] * (int(tick_ms) // 2))
        _update_mode_inventory(v)
        post_at = time.perf_counter() if self.timings is not None else 0.0
        post_frame(v, self.now)
        route_at = time.perf_counter() if self.timings is not None else 0.0
        p = v.body.position
        self.route = self.meta.update_route(
            self.route,
            [self._last_position[0], self._last_position[1], self._last_position[2]],
            [p.x, p.y, p.z],
        )
        v.state["trackProgress"] = self.route["distance"]
        self._last_position = [p.x, p.y, p.z]
        if not check_hazards:
            self._repair_backward_route_jump(route_before, pos_before, False)
        else:
            self._pending_route_before = (route_before, pos_before)
        if self.timings is not None:
            ended = time.perf_counter()
            self.timings["advance"] += ended - started
            self.timings["physics"] += post_at - physics_at
            self.timings["post"] += route_at - post_at
            self.timings["route"] += ended - route_at

    # ------------------------------------------------------------------
    # reward and route progress
    def _local(self) -> float:
        s = self.section
        p = self.vehicle.body.position
        gi = self.meta.info["gateIn"][s]
        go = self.meta.info["gateOut"][s]
        a = max(0.0, (p.x - gi["c"][0]) * gi["n"][0] + (p.y - gi["c"][1]) * gi["n"][1] + (p.z - gi["c"][2]) * gi["n"][2])
        b = max(0.0, (go["c"][0] - p.x) * go["n"][0] + (go["c"][1] - p.y) * go["n"][1] + (go["c"][2] - p.z) * go["n"][2])
        if a + b > 1e-6:
            metres = self.branch["metres"][s] if self.branch else self.meta.info["chord"][s]
            return float(metres) * a / (a + b)
        return 0.0

    def _follow(self) -> None:
        section = int(self.route["section"])
        if section == self.section:
            return
        from_section = self.section
        if self.branch:
            exits = self.branch["exits"]
            metres = self.branch["metres"]
            if section in exits[from_section]:
                self.base += float(metres[from_section])
            elif from_section in exits[section]:
                self.base -= float(metres[section])
        else:
            next_section = self.meta.info["next"][from_section]
            if next_section == section:
                self.base += float(self.meta.info["chord"][from_section])
            elif self.meta.info["next"][section] == from_section:
                self.base -= float(self.meta.info["chord"][section])

        lap = int(self.route["lap"])
        preferred = self.shortcut_preferred.get(from_section)
        if preferred is not None:
            self.shortcut_choices[from_section] = self.shortcut_choices.get(from_section, 0) + 1
            if preferred == section:
                self.shortcut_entries[from_section] = self.shortcut_entries.get(from_section, 0) + 1
            shortcut_key = (lap, from_section)
            if shortcut_key not in self.shortcut_awarded:
                self.shortcut_awarded.add(shortcut_key)
                if preferred == section:
                    if self.options.shortcut_reward:
                        self.shortcut_bonus += REWARD_PER_M * self.options.shortcut_reward
                elif self.options.shortcut_penalty:
                    self.shortcut_bonus -= REWARD_PER_M * self.options.shortcut_penalty
        self.section = section

    def action_for(self, action: int) -> int:
        if self.options.finish_drift_guard is False or not self.options.finish_aware:
            return action
        if self.obs[80] != 1:
            return action
        remaining = max(0.0, float(self.obs[81]) * 1000.0)
        booster_ms = float(self.vehicle.tuning.get("normalBoosterTime", 0.0) or 0.0)
        speed = max(0.0, float(self.vehicle.runtime.cachedDisplaySpeedKmh))
        reach = speed / 3.6 * max(0.0, booster_ms) / 1000.0
        if remaining > reach * 0.9:
            return action
        decoded = list(decode_action(action))
        if decoded[2] == 0:
            return action
        decoded[2] = 0
        return encode_action(decoded)

    def _finish_context(self) -> tuple[float, float]:
        finish = self._finish
        if not finish:
            return 0.0, 0.0
        route = self.route
        lap = int(route["lap"])
        if lap > self.options.laps:
            return 0.0, 0.0
        last = lap == self.options.laps
        table = finish["final"] if last else finish["regular"]
        current = table[int(route["section"])] - float(route["localDistance"])
        if last:
            remaining = current
        else:
            first = finish["first"]
            remaining = (
                current
                + max(0, self.options.laps - lap - 1) * finish["regular"][first]
                + finish["final"][first]
            )
        if not math.isfinite(remaining):
            first = finish["first"]
            reg_first = finish["regular"][first]
            if not math.isfinite(reg_first):
                reg_first = 0.0
            remaining = max(0.0, reg_first) * max(1, self.options.laps - lap + 1)
        return (1.0 if last else 0.0), max(0.0, remaining)

    # ------------------------------------------------------------------
    # observation
    def _observe(self) -> float:
        started = time.perf_counter() if self.timings is not None else 0.0
        v = self.vehicle
        st = v.state
        body = v.body
        runtime = v.runtime
        p = body.position
        fx, fz = _unit_xz(body.forward.x, body.forward.z)
        rx, rz = _unit_xz(body.right.x, body.right.z)
        below = self.grid.query_best((p.x, p.y + 1.0, p.z), (0.0, -FALL_PROBE_M, 0.0), False)
        ground = p.y + 1.0 - FALL_PROBE_M * below if below <= 1 else p.y
        self.speed_kmh = float(runtime.cachedDisplaySpeedKmh)
        o = self.obs
        i = 0
        o[i] = float(st.get("forwardSpeed", 0.0)) / 60.0; i += 1
        o[i] = float(st.get("lateralSpeed", 0.0)) / 20.0; i += 1
        o[i] = body.linear_velocity.y / 20.0; i += 1
        o[i] = max(-2.0, min(2.0, float(st.get("yawRate", 0.0)) / 3.0)); i += 1
        o[i] = body.forward.y * 2.0; i += 1
        o[i] = body.right.y * 2.0; i += 1
        o[i] = float(st.get("steering", 0.0)) * 5.0; i += 1
        o[i] = 1.0 if st.get("drifting") else 0.0; i += 1
        o[i] = float(st.get("driftDirection", 0)); i += 1
        o[i] = min(float(st.get("driftTime", 0.0)), 2.0) / 2.0; i += 1
        o[i] = max(-1.5, min(1.5, float(st.get("slipAngle", 0.0)))); i += 1
        o[i] = min(float(st.get("boostGauge", 0.0)), 1.5); i += 1
        o[i] = float(st.get("nitro", 0)) / 2.0; i += 1
        o[i] = min(float(st.get("boostTime", 0.0)), 3.0) / 3.0; i += 1

        phase = int(runtime.physicsState)
        capacity = float(v.tuning.get("instAccelGaugeLength", 0.0) or 0.0)
        o[i] = 1.0 if phase == 1 else 0.0; i += 1
        o[i] = 1.0 if self.wall else 0.0; i += 1
        o[i] = 1.0 if phase == 2 else 0.0; i += 1
        o[i] = 1.0 if phase in (3, 4) else 0.0; i += 1
        o[i] = 1.0 if phase == 10 else 0.0; i += 1
        o[i] = 1.0 if int(runtime.animationSlot) in (2, 4, 5, 6) else 0.0; i += 1
        o[i] = float(runtime.instantGauge) / capacity if capacity > 0.0 else 0.0; i += 1
        o[i] = 1.0 if runtime.instantAccelerationActive else 0.0; i += 1

        charger_capacity = int(v.tuning.get("chargerSystemBoosterUseCount", 0) or 0) & 0xFFFFFFFF
        charger_enabled = bool(runtime.chargerEnabled and charger_capacity > 0)
        o[i] = 1.0 if charger_enabled else 0.0; i += 1
        o[i] = (
            min(1.0, float(int(runtime.chargerPendingUses) & 0xFFFFFFFF) / charger_capacity)
            if charger_enabled
            else 0.0
        ); i += 1
        o[i] = 1.0 if (charger_enabled and runtime.chargerActive) else 0.0; i += 1
        duration = max(1.0, float(v.tuning.get("chargerSystemUseTime", 0.0) or 0.0))
        remaining = (
            max(0.0, min(1.0, (float(runtime.chargerExpiryMs) - float(runtime.currentUpdateMs)) / duration))
            if (charger_enabled and runtime.chargerActive)
            else 0.0
        )
        o[i] = remaining; i += 1

        o[i] = 1.0 if (self.official and self.now - self.start_at < 100.0) else 0.0; i += 1
        o[i:i + 5] = self.prev; i += 5
        airborne = min(1.0, max(0.0, (p.y - ground) / 5.0))
        hint = self.meta.info.get("jumpHint")
        o[i] = max(airborne, float(hint[self.section]) if hint else 0.0); i += 1

        section = self.section
        nx0, nz0 = 0.0, 1.0
        x2, y2, z2 = p.x, p.y, p.z
        nx3, nz3 = 0.0, 1.0
        for g_idx in range(N_GATES):
            gate = self.meta.info["gateOut"][section]
            if g_idx == 0:
                nx0, nz0 = float(gate["n"][0]), float(gate["n"][2])
            elif g_idx == 2:
                x2, y2, z2 = float(gate["c"][0]), float(gate["c"][1]), float(gate["c"][2])
            elif g_idx == 3:
                nx3, nz3 = float(gate["n"][0]), float(gate["n"][2])
            dx = gate["c"][0] - p.x
            dz = gate["c"][2] - p.z
            o[i] = max(-4.0, min(4.0, (dx * fx + dz * fz) / 100.0)); i += 1
            o[i] = max(-4.0, min(4.0, (dx * rx + dz * rz) / 100.0)); i += 1
            o[i] = max(-2.0, min(2.0, (gate["c"][1] - p.y) / 30.0)); i += 1
            o[i] = gate["n"][0] * fx + gate["n"][2] * fz; i += 1
            o[i] = gate["n"][0] * rx + gate["n"][2] * rz; i += 1
            section = self.meta.info["next"][section]

        info = {
            "p": p, "fx": fx, "fz": fz, "rx": rx, "rz": rz,
            "ground": ground, "base": i, "below": below,
        }
        self._observe_info = info
        last, metres = self._finish_context()
        o[80] = last
        o[81] = metres / 1000.0

        # V10 160-dim tail features (obs[82..159]):
        x5, y5, z5 = x2, y2, z2
        nx6, nz6 = nx3, nz3
        x9, y9, z9 = x2, y2, z2
        nx9, nz9 = nx3, nz3
        for gi in range(5):
            gate = self.meta.info["gateOut"][section]
            if gi == 0:
                x5, y5, z5 = float(gate["c"][0]), float(gate["c"][1]), float(gate["c"][2])
            elif gi == 1:
                nx6, nz6 = float(gate["n"][0]), float(gate["n"][2])
            elif gi == 4:
                x9, y9, z9 = float(gate["c"][0]), float(gate["c"][1]), float(gate["c"][2])
                nx9, nz9 = float(gate["n"][0]), float(gate["n"][2])
            dx = gate["c"][0] - p.x
            dz = gate["c"][2] - p.z
            off = 82 + gi * 5
            o[off + 0] = max(-4.0, min(4.0, (dx * fx + dz * fz) / 100.0))
            o[off + 1] = max(-4.0, min(4.0, (dx * rx + dz * rz) / 100.0))
            o[off + 2] = max(-2.5, min(2.5, (gate["c"][1] - p.y) / 40.0))
            o[off + 3] = gate["n"][0] * fx + gate["n"][2] * fz
            o[off + 4] = gate["n"][0] * rx + gate["n"][2] * rz
            section = self.meta.info["next"][section]

        x19, y19, z19 = x9, y9, z9
        nx19, nz19 = nx9, nz9
        for fi, hops in enumerate((2, 3, 4, 5, 6, 8)):
            for _ in range(hops):
                section = self.meta.info["next"][section]
            gate = self.meta.info["gateOut"][section]
            if fi == 2:
                x19, y19, z19 = float(gate["c"][0]), float(gate["c"][1]), float(gate["c"][2])
                nx19, nz19 = float(gate["n"][0]), float(gate["n"][2])
            dx = gate["c"][0] - p.x
            dz = gate["c"][2] - p.z
            off = 107 + fi * 5
            o[off + 0] = max(-3.0, min(3.0, (dx * fx + dz * fz) / 350.0))
            o[off + 1] = max(-3.0, min(3.0, (dx * rx + dz * rz) / 350.0))
            o[off + 2] = max(-2.5, min(2.5, (gate["c"][1] - p.y) / 60.0))
            o[off + 3] = gate["n"][0] * fx + gate["n"][2] * fz
            o[off + 4] = gate["n"][0] * rx + gate["n"][2] * rz

        lap_frac = 0.0
        if self._finish:
            reg_first = float(self._finish["regular"][self._finish["first"]])
            reg_cur = float(self._finish["regular"][int(self.route["section"])]) - float(self.route["localDistance"])
            if math.isfinite(reg_first) and reg_first > 1.0 and math.isfinite(reg_cur) and abs(reg_first) < 1e20 and abs(reg_cur) < 1e20:
                lap_frac = 1.0 - max(0.0, min(reg_first, reg_cur)) / reg_first
        theta = 6.283185307179586 * lap_frac
        for hi, harm in enumerate((1.0, 2.0, 4.0, 8.0, 12.0, 16.0)):
            ang = harm * theta
            o[137 + hi * 2] = math.sin(ang)
            o[138 + hi * 2] = math.cos(ang)

        def _grade(xa: float, ya: float, za: float, xb: float, yb: float, zb: float, min_d: float) -> float:
            return max(-1.0, min(1.0, (yb - ya) / max(min_d, math.hypot(xb - xa, zb - za)))) * 3.0

        def _turn(nxa: float, nza: float, nxb: float, nzb: float) -> float:
            return math.atan2(nxb * nza - nzb * nxa, nxb * nxa + nzb * nza + 1e-12) / 3.141592653589793

        o[149] = _grade(p.x, p.y, p.z, x2, y2, z2, 10.0)
        o[150] = _grade(x2, y2, z2, x5, y5, z5, 10.0)
        o[151] = _grade(x5, y5, z5, x9, y9, z9, 10.0)
        o[152] = _grade(x9, y9, z9, x19, y19, z19, 20.0)
        t03 = _turn(nx0, nz0, nx3, nz3)
        t36 = _turn(nx3, nz3, nx6, nz6)
        t69 = _turn(nx6, nz6, nx9, nz9)
        t919 = _turn(nx9, nz9, nx19, nz19)
        o[153] = t03
        o[154] = t36
        o[155] = t69
        o[156] = t919
        o[157] = lap_frac
        nitro_v = float(st.get("nitro", 0))
        bg_v = float(st.get("boostGauge", 0.0))
        o[158] = min(3.0, nitro_v + min(max(bg_v, 0.0), 1.0)) / 3.0
        o[159] = min(2.0, abs(t03) + abs(t36) + abs(t69)) / 2.0
        if not getattr(self, "defer_rays", False):
            self._observe_rays_one(info)
        if self.timings is not None:
            self.timings["observe"] += time.perf_counter() - started
        return below

    def _observe_rays_one(self, info) -> None:
        o = self.obs
        i = info["base"]
        p = info["p"]
        fx, fz, rx, rz = info["fx"], info["fz"], info["rx"], info["rz"]
        ground = info["ground"]
        ray_count = len(RAY_DEG)
        for k in range(ray_count):
            dx = fx * RAY_COS[k] + rx * RAY_SIN[k]
            dz = fz * RAY_COS[k] + rz * RAY_SIN[k]
            ray_range = RAY_RANGE[k]
            x, z, y = p.x, p.z, ground
            dist, hit, drop = 0.0, float(ray_range), 0.0
            for step in RAY_STEPS:
                if dist >= ray_range:
                    break
                nx, nz = x + dx * step, z + dz * step
                frac = self.grid.query_best((nx, y + 3.0, nz), (0.0, -7.0, 0.0), False)
                if not (frac <= 1):
                    wall = self.grid.query_best((x, y + 0.6, z), (nx - x, 0.0, nz - z), True)
                    if wall <= 1:
                        hit = dist + step * wall
                        break
                    lo, hi = 0.0, 1.0
                    for _ in range(3):
                        mid = (lo + hi) / 2.0
                        if self.grid.query_best((x + dx * step * mid, y + 3.0, z + dz * step * mid),
                                                (0.0, -7.0, 0.0), False) <= 1:
                            lo = mid
                        else:
                            hi = mid
                    hit, drop = dist + step * lo, 1.0
                    break
                ny = y + 3.0 - 7.0 * frac
                wall = self.grid.query_best((x, y + 0.6, z), (nx - x, ny - y, nz - z), True)
                if wall <= 1:
                    hit = dist + step * wall
                    break
                x, z, y = nx, nz, ny
                dist += step
            o[i] = min(hit, ray_range) / 80.0; i += 1
            o[i + ray_count - 1] = drop

    # ------------------------------------------------------------------
    # stepping
    def begin_action(self, action: int):
        action = self.action_for(int(action))
        self._section_before = self.section
        p0 = self.vehicle.body.position
        self._decision_pos_before = (float(p0.x), float(p0.y), float(p0.z))
        steer, accel, drift, boost, exceed = decode_action(action)
        return action, (steer, accel, drift, boost, exceed), keys_for(action)

    def check_frame(self, wall_hit: bool):
        """Bookkeeping that runs after one 16 ms physics frame (matching KartEnv.advance + RlEnv.follow)."""
        v = self.vehicle
        ended = ""
        rescues_before = self.env_rescues

        if int(self.route["lap"]) > self.options.laps:
            ended = "finished"
            self.race_ms = self.now - self.start_at

        if not ended and v.body.position.y < -5.0:
            self._rescue()
        if not ended and v.runtime.railResetRequest:
            v.runtime.railResetRequest = False
            self._rescue()
        if not ended and not math.isfinite(v.body.position.x):
            ended = "fell"
        if not ended and v.runtime.automaticResetRequest:
            v.runtime.automaticResetRequest = False
            ended = "stuck"
        if not ended:
            vel = v.body.linear_velocity
            held = self.page.held
            low_speed_throttle = (
                (bool(held.get("up")) or bool(held.get("down")))
                and (vel.x * vel.x + vel.y * vel.y + vel.z * vel.z <= 1.0)
            )
            if not low_speed_throttle:
                self.low_speed_reset_started_at = 0.0
            elif self.low_speed_reset_started_at == 0.0:
                self.low_speed_reset_started_at = self.now
            elif self.now - self.low_speed_reset_started_at > 2000.0:
                self.low_speed_reset_started_at = 0.0
                self._rescue()

        pending = getattr(self, "_pending_route_before", None)
        if pending is not None:
            self._pending_route_before = None
            if not ended:
                self._repair_backward_route_jump(pending[0], pending[1], self.env_rescues != rescues_before)

        self._follow()
        rescued = self.env_rescues - rescues_before
        return ended, rescued

    def finish_action(self, action: int, decoded, wall: bool,
                      ended: str, rescued: int, nitro_grants: int | None = None, *, ordered_steer=None):
        steer, accel, drift, boost, exceed = decoded
        self.steps += 1
        self.wall = wall
        self.prev = [
            _steer_observation(steer, self.prev[0]) if ordered_steer is None else ordered_steer,
            1.0 if accel == 1 else (-1.0 if accel == 2 else 0.0),
            float(drift),
            float(boost),
            float(exceed),
        ]
        potential = self.base + self._local()
        if rescued > 0:
            self.rescues += rescued
            self.rescues_seen = self.env_rescues

        route = self.route
        route_distance = float(route["distance"])
        route_progress = route_distance
        if not self.official and self._section_distance is not None:
            sec_base = self._section_distance[self.section]
            route_progress = (
                sec_base + float(route["localDistance"]) + max(0, int(route["lap"]) - 1) * self._lap_distance
                if math.isfinite(sec_base)
                else math.nan
            )

        race_ms = self.now - self.start_at
        local_start = self.options.local_section_start
        local_end = self.options.local_section_end
        local_wall = (
            wall
            and local_start >= 0
            and local_end >= local_start
            and (
                (local_start <= self._section_before <= local_end)
                or (local_start <= self.section <= local_end)
            )
        )
        wall_penalty = (
            (self.options.wall_penalty + (self.options.local_wall_penalty if local_wall else 0.0))
            * self.options.repeat
            / PENALTY_TICKS
        )
        reward = REWARD_PER_M * (potential - self.potential) - (REWARD_PER_M * wall_penalty if wall else 0.0)
        dt_sec = self.options.repeat * 0.016
        if not rescued and self.options.arc_waste_penalty:
            bx, by, bz = getattr(self, "_decision_pos_before", (0.0, 0.0, 0.0))
            p1 = self.vehicle.body.position
            ds3d = math.sqrt((p1.x - bx) ** 2 + (p1.y - by) ** 2 + (p1.z - bz) ** 2)
            dpot = potential - self.potential
            if abs(dpot) < dt_sec * 120.0:
                clamp_m = 1.5 * self.options.repeat
                arc_excess = max(-clamp_m, min(clamp_m, ds3d - dpot))
                reward -= REWARD_PER_M * self.options.arc_waste_penalty * arc_excess
        if self.options.drift_overflow_penalty and bool(self.vehicle.state.get("drifting", False)):
            st = self.vehicle.state
            rt = self.vehicle.runtime
            max_slots = self._slot_capacity()
            nitro_cnt = int(st.get("nitro", 0) or 0)
            bg_val = float(st.get("boostGauge", 0.0) or 0.0)
            slip_val = float(st.get("slipAngle", 0.0) or 0.0)
            saturated = 1.0 if (nitro_cnt >= max_slots or (nitro_cnt >= max_slots - 1 and bg_val >= 0.85)) else 0.0
            drag_waste = 0.7 if (float(rt.driftGaugeElapsed) > 0.45 and abs(slip_val) < 0.82) else 0.0
            pen_factor = max(saturated, drag_waste)
            if pen_factor > 0.0:
                reward -= REWARD_PER_M * self.options.drift_overflow_penalty * 12.0 * dt_sec * pen_factor
        if (
            self.options.nitro_idle_penalty
            and self.vehicle.runtime.physicsState == 0
            and int(self.vehicle.state.get("nitro", 0) or 0) >= 1
            and float(self.vehicle.runtime.cachedDisplaySpeedKmh) > 130.0
        ):
            reward -= REWARD_PER_M * self.options.nitro_idle_penalty * 15.0 * dt_sec

        if rescued:
            reward -= REWARD_PER_M * RESCUE_PENALTY_M * rescued
            self.best_potential = potential
            self.best_step = self.steps
            self.best_distance = route_distance
            self.rescue_grace = RESCUE_GRACE_STEPS
            self.creep_step = self.steps

        self.best_distance, self.rescue_grace, self.guard_lap, reversed_now = advance_reverse_guard(
            self.best_distance,
            self.rescue_grace,
            self.guard_lap,
            route_distance,
            int(route["lap"]),
            rescued,
            REVERSE_LIMIT_M,
        )

        cur_speed_kmh = float(self.vehicle.runtime.cachedDisplaySpeedKmh)
        if wall and self.options.wall_speed_penalty:
            reward -= REWARD_PER_M * self.options.wall_speed_penalty * max(0.0, self.speed_kmh - cur_speed_kmh)

        if self.ksv_ref is not None:
            self.ksv_reward = 0.0
            self.ksv_pace_on = False
            self.ksv_line_on = False
            cap = self.options.repeat * 0.016 * 120.0
            ai_delta = max(-cap, min(cap, route_distance - self.last_route_distance))
            if self.options.ksv_time_reward and not self.official and math.isnan(self.ksv_anchor_ms):
                if (
                    ai_delta > 0.0
                    and cur_speed_kmh >= 50.0
                    and route_progress >= 0.0
                    and route_progress <= self.ksv_ref.finish_progress
                ):
                    at = self.ksv_ref.first_time_at(route_progress)
                    self.ksv_anchor_ms = at if at is not None else math.inf
                    self.ksv_anchor_race_ms = race_ms
            if self.options.ksv_time_reward and (self.official or math.isfinite(self.ksv_anchor_ms)):
                raw_delta = (
                    self.ksv_ref.progress_at(race_ms) - self.ksv_ref.progress_at(self.last_race_ms)
                    if self.official
                    else (
                        self.ksv_ref.progress_at(self.ksv_anchor_ms + race_ms - self.ksv_anchor_race_ms)
                        - self.ksv_ref.progress_at(self.ksv_anchor_ms + self.last_race_ms - self.ksv_anchor_race_ms)
                    )
                )
                ref_delta = max(-cap, min(cap, raw_delta))
                extra = REWARD_PER_M * self.options.ksv_time_reward * (ai_delta - ref_delta)
                reward += extra
                self.ksv_reward += extra
                self.ksv_pace_on = True
            if (
                self.options.ksv_route_reward
                and ai_delta > 0.0
                and route_progress >= 0.0
                and route_progress <= self.ksv_ref.finish_progress
            ):
                p = self.vehicle.body.position
                distance = self.ksv_ref.distance_near(route_progress, p.x, p.z, 10.0)
                if math.isfinite(distance):
                    closeness = 2.0 * math.exp(-(distance * distance) / (2.0 * 4.0 * 4.0)) - 1.0
                    extra = REWARD_PER_M * self.options.ksv_route_reward * ai_delta * closeness
                    reward += extra
                    self.ksv_reward += extra
                    self.ksv_line_on = True
        else:
            self.ksv_reward = 0.0
            self.ksv_pace_on = False
            self.ksv_line_on = False

        if self.options.gauge_reward:
            gauge = min(float(self.vehicle.state.get("boostGauge", 0.0)), 1.0)
            boosters = int(self.vehicle.state.get("nitro", 0) or 0)
            granted = (
                (0 if rescued else nitro_grants)
                if nitro_grants is not None
                else max(0, boosters - self.boosters)
            )
            reward += REWARD_PER_M * self.options.gauge_reward * (
                gauge - self.gauge + granted
            )
            self.gauge, self.boosters = gauge, boosters

        mini = self.vehicle.runtime.physicsState == 2
        if self.options.mini_boost_reward and mini and not self.mini_boost_active:
            reward += REWARD_PER_M * self.options.mini_boost_reward
        self.mini_boost_active = mini

        exceeding = bool(self.vehicle.runtime.instantAccelerationActive)
        reward += REWARD_PER_M * self.exceed_reward.update(
            exceeding,
            self.speed_kmh,
            cur_speed_kmh,
            self.options.repeat,
            self.options.low_speed_exceed_reward,
        )
        self.exceeding = exceeding

        reward += self.shortcut_bonus
        self.shortcut_bonus = 0.0

        self.potential = potential
        self.last_route_distance = route_distance
        self.last_race_ms = race_ms
        self.progress = potential - self.start_potential
        if rescued:
            self.creep_progress = self.progress

        creep_window = decisions_for(CREEP_TICKS, self.options.repeat)
        creeped = (
            self.steps - self.creep_step >= creep_window
            and self.progress - self.creep_progress < CREEP_MIN_M
        )
        if self.steps - self.creep_step >= creep_window:
            self.creep_step = self.steps
            self.creep_progress = self.progress

        if potential > self.best_potential + 1.0:
            self.best_potential = potential
            self.best_step = self.steps

        below = self._observe()
        self.missing_ground_steps = 0 if below <= 1 else self.missing_ground_steps + 1

        max_steps_limit = (
            max(self.options.max_steps, int(math.trunc(300.0 / (self.options.repeat * 0.016))))
            if (self.options.finish_aware and self.official)
            else self.options.max_steps
        )

        done = 0
        if ended == "finished":
            self.outcome, done = OUTCOME["finished"], 1
        elif ended == "fell" or self.missing_ground_steps > decisions_for(
            MISSING_GROUND_GRACE_TICKS, self.options.repeat
        ):
            self.outcome, done = OUTCOME["fell"], 1
            reward -= FALL_PENALTY
        elif rescued and self.rescues >= RESCUE_LIMIT:
            self.outcome, done = OUTCOME["fell"], 1
            reward -= FALL_PENALTY
        elif reversed_now:
            self.outcome, done = OUTCOME["stuck"], 1
            reward -= STALL_PENALTY
        elif ended == "stuck":
            self.outcome, done = OUTCOME["stuck"], 1
            reward -= STALL_PENALTY
        elif self.steps - self.best_step > decisions_for(STALL_TICKS, self.options.repeat):
            self.outcome, done = OUTCOME["noProgress"], 1
            reward -= STALL_PENALTY
        elif creeped:
            self.outcome, done = OUTCOME["noProgress"], 1
            reward -= STALL_PENALTY
        elif self.steps >= max_steps_limit:
            self.outcome, done = OUTCOME["truncated"], 2
        self.done = done
        self.ep_outcome = self.outcome
        self.ep_progress = self.progress
        self.ep_steps = self.steps
        self.ep_race_ms = self.race_ms
        return reward, done

    def step(self, action: int):
        started = time.perf_counter() if self.timings is not None else 0.0
        if self.done:
            return 0.0, self.done
        action, decoded, keys = self.begin_action(action)
        wall = False
        ended = ""
        rescued = 0
        nitro_grants = 0
        for _ in range(self.options.repeat):
            n_before = int(self.vehicle.state.get("nitro", 0) or 0)
            bc_before = int(getattr(self.vehicle.runtime, "resultBoosterCount", 0) or 0)
            self._advance_frame(keys, check_hazards=True)
            hit = bool(self.vehicle.runtime.collisionMotionHit)
            wall |= hit
            frame_ended, frame_rescued = self.check_frame(hit)
            rescued += frame_rescued
            if frame_rescued == 0:
                n_after = int(self.vehicle.state.get("nitro", 0) or 0)
                bc_after = int(getattr(self.vehicle.runtime, "resultBoosterCount", 0) or 0)
                nitro_grants += max(0, (n_after - n_before) + max(0, bc_after - bc_before))
            if frame_ended:
                ended = frame_ended
                break
        reward, done = self.finish_action(action, decoded, wall, ended, rescued, nitro_grants=nitro_grants)
        if self.timings is not None:
            self.timings["step"] += time.perf_counter() - started
        return reward, done

    def step_edges(self, edges):
        """Advance one actual tick using raw ordered DrivingAction edges.

        This new entry requires repeat=1 and a tick_ms-matched asset snapshot.
        The existing integer-action step retains its original 16 ms behavior.
        """
        from ordered_events import pack_ordered_events
        pack_ordered_events([edges])
        if self.options.repeat != 1 or self.options.tick_ms not in (8, 16):
            raise ValueError("ordered-events-v1 requires repeat=1")
        if any(edge["action"] == 11 and edge["down"] for edge in edges):
            raise ValueError("reset-down is unsupported by KartEnv driveByEdges")
        if self.done:
            return 0.0, self.done
        if self._ordered_driver_held is None or self._ordered_rescues == self.env_rescues:
            held = dict(self.page.held)
        else:
            held = dict(self._ordered_driver_held)
        was_up, released, retap = bool(held["up"]), False, False
        key_by_action = {action: name for name, action in KEY_ORDER}
        events = []
        for edge in edges:
            action, down = edge["action"], edge["down"]
            events.append((action, down))
            if action == 2:
                released |= was_up and not down
                retap |= released and down
            if action in key_by_action:
                held[key_by_action[action]] = down
        self._ordered_driver_held = dict(held)
        self._section_before = self.section
        p = self.vehicle.body.position
        self._decision_pos_before = (p.x, p.y, p.z)
        steer = 3 if held["left"] and held["right"] else 1 if held["left"] else 2 if held["right"] else 0
        accel = 0 if retap and held["up"] else 2 if held["down"] else 1 if held["up"] else 0
        decoded = (steer, accel, int(held["drift"]), int(held["boost"]), int(held["exceed"]))
        self._advance_frame(held, ordered_edges=events)
        hit = bool(self.vehicle.runtime.collisionMotionHit)
        ended, rescued = self.check_frame(hit)
        ordered_steer = -2.0 * self.page.acc.raw_steer if steer == 3 else -1.0 if steer == 1 else 1.0 if steer == 2 else 0.0
        result = self.finish_action(0, decoded, hit, ended, rescued, ordered_steer=ordered_steer)
        return result

    def capture_ordered_snapshot(self):
        """Capture mutable simulation/bookkeeping, retaining shared read-only assets."""
        import copy
        shared = {"meta", "scene", "grid", "options", "trace", "ksv_ref", "_warm_cache", "_rng_fn"}
        return copy.deepcopy({k: v for k, v in self.__dict__.items() if k not in shared and k != "page"} | {
            "_ordered_page_acc": self.page.acc, "_ordered_page_held": self.page.held})

    def restore_ordered_snapshot(self, snap):
        import copy
        state = copy.deepcopy(snap)
        acc, held = state.pop("_ordered_page_acc"), state.pop("_ordered_page_held")
        self.__dict__.update(state)
        self.page = _KartEnvPageInput(self)
        self.page.acc, self.page.held = acc, held

    def _rescue(self) -> None:
        """Exact port of KartEnv.resetFromCurrentSection()."""
        previous = dict(self.route)
        saved_now = self.now
        saved_start_at = self.start_at
        section = int(previous["section"])
        frames = self.meta.sections[section]["frames"]
        if not frames:
            return
        frame0 = frames[0]
        self._reset_at_pose(section, frame0["position"], frame0["forward"])
        self.route = {
            **self.route,
            "lap": previous["lap"],
            "completedDistance": previous["completedDistance"],
            "distance": previous["distance"],
        }
        self.vehicle.state["trackProgress"] = self.route["distance"]
        self.now = saved_now
        self.start_at = saved_start_at
        self.low_speed_reset_started_at = 0.0
        self.env_rescues += 1

    def snapshot(self) -> Vehicle:
        return self.vehicle
