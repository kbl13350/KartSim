"""Reference RL environment for the GPU tick engine's PPO adapter.

This is the correctness-first path: the vehicle runs through ``physref`` with
live ray queries from ``live_queries.Scene``, while route projection, reward,
outcome rules and the 82-float observation are the Python ports of ``kartrl.ts``.
It deliberately trades throughput for a small, inspectable implementation; the
batched GPU device can replace the same ``reset/step/observe`` surface later.
"""

from __future__ import annotations

import copy
import math
import os
import random
import time
from dataclasses import dataclass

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
    V3, PageInput, decode_action, f, frame, keys_for, load_state, load_vehicle,
    post_frame,
)


N_GATES = 5
OBS_DIM = 82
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
REVERSE_LIMIT_M = 40.0
STALL_TICKS = 300
CREEP_TICKS = 600
CREEP_MIN_M = 20.0
MISSING_GROUND_GRACE_TICKS = 120
PENALTY_TICKS = 2
BOOSTER_SLOT = 6

OUTCOME = {"running": 0, "finished": 1, "fell": 2, "stuck": 3,
           "noProgress": 4, "truncated": 5}


def _f32_list(values) -> list:
    return [f(x) for x in values]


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


@dataclass
class RlOptions:
    repeat: int = 2
    max_steps: int = 1000
    official_prob: float = 0.25
    laps: int = 2
    seed: int = 1
    wall_penalty: float = WALL_PENALTY_M
    wall_speed_penalty: float = 0.0
    finish_drift_guard: bool = True
    finish_aware: bool = True
    flying_start: bool = False
    start_section: int | None = None
    reverse_start: bool = False
    gauge_reward: float = 0.0
    mini_boost_reward: float = 0.0
    low_speed_exceed_reward: float = 0.0


class RlEnv:
    """One live-query KART environment with the training observation contract."""

    def __init__(self, trace_path: str, meta: TrackMeta, scene: Scene,
                 grid: RayGrid, options: RlOptions):
        self.trace_path = trace_path
        self.meta = meta
        self.scene = scene
        self.grid = grid
        self.options = options
        self.rng = random.Random(options.seed)
        self._warm_cache: dict = {}
        self.vehicle, self.trace = load_vehicle(trace_path)
        self.template = self.trace["substeps"][0]["before"]
        self.template_state = self.template.get("state") or {}
        self.obs = np.zeros(OBS_DIM, dtype=np.float32)
        self.page = PageInput()
        self.now = 10000.0
        self.start_at = 0.0
        self.official = True
        self.done = 0
        self.outcome = 0
        self.steps = 0
        self.progress = 0.0
        self.race_ms = 0.0
        self.speed_kmh = 0.0
        self.wall = False
        self.route = {}
        self.section = 0
        self.base = 0.0
        self.potential = 0.0
        self.start_potential = 0.0
        self.best_potential = 0.0
        self.best_step = 0
        self.prev = [0, 0, 0, 0, 0]
        self.gauge = 0.0
        self.boosters = 0
        self.mini_boost_active = False
        self.missing_ground_steps = 0
        self.rescues = 0
        self.rescue_grace = 0
        self.best_distance = 0.0
        self.guard_lap = 1
        self.creep_step = 0
        self.creep_progress = 0.0
        self.branch = meta.info.get("branchProgress")
        self.timings = ({name: 0.0 for name in
                         ("step", "advance", "physics", "post", "route", "observe")}
                        if PROFILE else None)

    # ------------------------------------------------------------------
    # reset
    def _start(self, official: bool) -> dict:
        starts = self.meta.info.get("starts") or []
        if official or not starts:
            start = starts[0] if starts else {
                "section": self.meta.first,
                "position": [0.0, 0.0, 0.0],
                "forward": [0.0, 0.0, 1.0],
            }
            section = int(start["section"])
            position = list(start["position"])
            forward = list(start["forward"])
        else:
            pool = starts
            if self.options.start_section is not None:
                pinned = [s for s in starts if int(s["section"]) == self.options.start_section]
                pool = pinned or starts
            start = pool[int(self.rng.random() * len(pool)) % len(pool)]
            section = int(start["section"])
            side = (self.rng.random() * 2 - 1) * 2.5
            turn = (self.rng.random() * 2 - 1) * 0.15
            fx, fz = _unit_xz(float(start["forward"][0]), float(start["forward"][2]))
            rx, rz = fz, -fx
            x = float(start["position"][0]) + rx * side
            z = float(start["position"][2]) + rz * side
            y = self.grid.floor_y(None, x, float(start["position"][1]) + 3, z, 7)
            if not math.isfinite(y):
                x, z, y = map(float, start["position"])
            c, s = math.cos(turn), math.sin(turn)
            direction = -1.0 if self.options.reverse_start else 1.0
            forward = _f32_list((direction * (fx * c + rx * s), 0.0,
                                 direction * (fz * c + rz * s)))
            position = [f(x), f(y), f(z)]
        return {"section": section, "position": position, "forward": forward}

    def _load_spawn(self, spawn: dict, locked: bool) -> None:
        v = self.vehicle
        load_state(v, self.template, self.template_state)
        r = v.runtime
        # Keep the constructor-time tuning mirrors (drive scale, live accel and
        # drag) from the reset snapshot; zero only the transient race state.
        r.numbers[19] = self.now
        r.numbers[20] = 0.0
        r.numbers[35] = 0.0
        r.numbers[36] = 0.0
        r.numbers[52] = 0.0
        r.numbers[53] = 0.0
        r.numbers[54] = 0.0
        r.numbers[55] = 0.0
        r.numbers[57] = 0.0
        r.flags[12] = 1 if locked else 0
        r.flags[25] = 0
        r.flags[26] = 0
        r.flags[27] = 0
        r.flags[30] = 0
        r.gravity = V3(0.0, f(-58.80000305175781), 0.0)
        r.special_normal = V3(0.0, 0.0, -0.0)
        r.staged_external_force = V3()
        r.staged_external_torque = V3()
        r.integration_extra_force = V3()
        r.visual_scale_a = V3()
        r.speed_slots = [-1, -1, -1]
        r.speed_slot_disabled = [False, False, False]
        r.team_gauge_queue = [0.0, 0.0, 0.0]
        r.currentUpdateMs = self.now
        r.raceMotionLocked = locked
        r.automaticResetRequest = False
        r.railResetRequest = False
        r.collisionMotionHit = False
        v.state = {}
        v.last_physics_state = 0
        v.animation.state = 0
        v.animation.entered_at = 0.0
        v.animation.override = 0.0
        v.animation.clips = v.animation.clips or {}

        p = spawn["position"]
        fx, fz = _unit_xz(float(spawn["forward"][0]), float(spawn["forward"][2]))
        v.body.position = V3(f(p[0]), f(p[1]), f(p[2]))
        self._last_position = [p[0], p[1], p[2]]
        v.body.forward = V3(f(fx), 0.0, f(fz))
        v.body.up = V3(0.0, 1.0, 0.0)
        v.body.right = V3(f(fz), 0.0, f(-fx))
        v.body.linear_velocity = V3()
        v.body.angular_velocity = V3()
        v.wheels.hit = [False] * 4
        v.wheels.normals = [V3() for _ in range(4)]
        v.wheels.compression = [0.0] * 4
        v.wheels.compression_delta = [0.0] * 4
        v.wheels.average_normal = V3()
        v.wheels.surface_velocity = V3()
        v.wheels.auxiliary_direction = V3(0.0, 1.0, 0.0)
        v.wheels.grounded = False
        v.wheels.obstacle_ray_hit = False
        v.wheels.surface = None
        v.wheels.rail = False
        v.wheels.rail_id = None
        self.page = PageInput()
        self.section = int(spawn["section"])

    def _set_route(self, section: int) -> None:
        p = self.vehicle.body.position
        base = self.meta.info.get("sectionDistance")
        completed = float(base[section]) if base is not None and base[section] is not None else 0.0
        local = project_section_distance([p.x, p.y, p.z], self.meta.sections[section])
        self.route = {
            "section": section, "lap": 1, "localDistance": local,
            "completedDistance": completed,
            "distance": f(completed + local),
        }

    def reset(self, force_official: bool | None = None,
              warmup: int | None = None) -> np.ndarray:
        starts = self.meta.info.get("starts") or []
        self.official = (force_official if force_official is not None
                         else (not starts or self.rng.random() < self.options.official_prob))
        self.now = 10000.0
        spawn = self._start(self.official)
        self._load_spawn(spawn, locked=True)
        self._set_route(int(spawn["section"]))
        ticks = (30 if self.official else 5) if warmup is None else int(warmup)
        key = None
        if self.official and warmup is None:
            key = (int(spawn["section"]),
                   tuple(float(x) for x in spawn["position"]),
                   tuple(float(x) for x in spawn["forward"]), ticks)
        cached = self._warm_cache.get(key) if key is not None else None
        if cached is not None:
            self.vehicle = copy.deepcopy(cached["vehicle"])
            self.page = PageInput()
            self.now = cached["now"]
            self.route = dict(cached["route"])
            self._last_position = list(cached["last"])
        else:
            if ticks:
                self._warmup(ticks)
            if key is not None:
                self._warm_cache[key] = {
                    "vehicle": copy.deepcopy(self.vehicle),
                    "now": self.now,
                    "route": dict(self.route),
                    "last": list(self._last_position),
                }
        self.start_at = self.now if self.official else self.now - 60000.0
        self.vehicle.runtime.raceMotionLocked = False
        self.vehicle.runtime.automaticResetRequest = False
        self.done = 0
        self.outcome = 0
        self.steps = 0
        self.progress = 0.0
        self.race_ms = 0.0
        self.wall = False
        self.missing_ground_steps = 0
        self.rescues = 0
        self.rescue_grace = 0
        self.prev = [0, 0, 0, 0, 0]
        self.gauge = min(self.vehicle.state.get("boostGauge", 0.0), 1.0)
        self.boosters = int(self.vehicle.state.get("nitro", 0) or 0)
        self.mini_boost_active = self.vehicle.runtime.physicsState == 2
        self.section = self.route["section"]
        self.base = 0.0
        self.start_potential = self.best_potential = self._local()
        self.potential = self.start_potential
        self.best_step = 0
        self.best_distance = self.route["distance"]
        self.guard_lap = self.route["lap"]
        self.creep_step = 0
        self.creep_progress = 0.0
        self._observe()
        return self.obs

    def _warmup(self, ticks: int) -> None:
        keys = {name: False for name in ("left", "right", "up", "down", "drift",
                                          "boost", "exceed")}
        for _ in range(ticks):
            self._advance_frame(keys)

    # ------------------------------------------------------------------
    # one 16 ms frame
    def _advance_frame(self, keys: dict) -> None:
        started = time.perf_counter() if self.timings is not None else 0.0
        v = self.vehicle
        self.now += 16.0
        self.page.apply_keys(v, keys)
        inp = self.page.acc.snapshot()
        stream = LiveQueryStream(self.scene, [])
        physics_at = time.perf_counter() if self.timings is not None else 0.0
        frame(v, self.now, 16.0, inp, [stream] * 8)
        post_at = time.perf_counter() if self.timings is not None else 0.0
        post_frame(v, self.now)
        route_at = time.perf_counter() if self.timings is not None else 0.0
        p = v.body.position
        self.route = self.meta.update_route(
            self.route, [self._last_position[0], self._last_position[1], self._last_position[2]],
            [p.x, p.y, p.z])
        v.state["trackProgress"] = self.route["distance"]
        self._last_position = [p.x, p.y, p.z]
        if self.timings is not None:
            ended = time.perf_counter()
            self.timings["advance"] += ended - started
            self.timings["physics"] += post_at - physics_at
            self.timings["post"] += route_at - post_at
            self.timings["route"] += ended - route_at

    # ------------------------------------------------------------------
    # reward and route progress
    def _local(self) -> float:
        p = self.vehicle.body.position
        return self.meta.local_progress(self.route, [p.x, p.y, p.z])

    def _follow(self) -> None:
        section = self.route["section"]
        if section == self.section:
            return
        from_section = self.section
        if self.branch:
            exits = self.branch["exits"]
            metres = self.branch["metres"]
            if section in exits[from_section]:
                self.base += metres[from_section]
            elif from_section in exits[section]:
                self.base -= metres[section]
        else:
            next_section = self.meta.info["next"][from_section]
            if next_section == section:
                self.base += self.meta.info["chord"][from_section]
            elif self.meta.info["next"][section] == from_section:
                self.base -= self.meta.info["chord"][section]
        self.section = section

    def action_for(self, action: int) -> int:
        if not self.options.finish_drift_guard or not self.options.finish_aware:
            return action
        if self.obs[80] != 1:
            return action
        remaining = max(0.0, float(self.obs[81]) * 1000.0)
        booster_ms = float(self.vehicle.tuning.get("normalBoosterTime", 0.0))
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
        finish = self.meta.info.get("finish")
        if not finish:
            return 0.0, 0.0
        route = self.route
        if route["lap"] > self.options.laps:
            return 0.0, 0.0
        last = route["lap"] == self.options.laps
        table = finish["final"] if last else finish["regular"]
        current = table[route["section"]] - route["localDistance"]
        if last:
            remaining = current
        else:
            remaining = (current + max(0, self.options.laps - route["lap"] - 1)
                         * finish["regular"][finish["first"]]
                         + finish["final"][finish["first"]])
        if not math.isfinite(remaining):
            remaining = max(0.0, finish["regular"][finish["first"]]) * max(
                1, self.options.laps - route["lap"] + 1)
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
        below = self.grid.query_best((p.x, p.y + 1.0, p.z),
                                     (0.0, -FALL_PROBE_M, 0.0), False)
        ground = p.y + 1.0 - FALL_PROBE_M * below if below <= 1 else p.y
        self.speed_kmh = float(runtime.cachedDisplaySpeedKmh)
        o = self.obs
        i = 0
        o[i] = st.get("forwardSpeed", 0.0) / 60; i += 1
        o[i] = st.get("lateralSpeed", 0.0) / 20; i += 1
        o[i] = body.linear_velocity.y / 20; i += 1
        o[i] = max(-2.0, min(2.0, st.get("yawRate", 0.0) / 3.0)); i += 1
        o[i] = body.forward.y * 2; i += 1
        o[i] = body.right.y * 2; i += 1
        o[i] = st.get("steering", 0.0) * 5; i += 1
        o[i] = 1 if st.get("drifting") else 0; i += 1
        o[i] = st.get("driftDirection", 0); i += 1
        o[i] = min(float(st.get("driftTime", 0.0)), 2.0) / 2; i += 1
        o[i] = max(-1.5, min(1.5, float(st.get("slipAngle", 0.0)))); i += 1
        o[i] = min(float(st.get("boostGauge", 0.0)), 1.5); i += 1
        o[i] = float(st.get("nitro", 0)) / 2; i += 1
        o[i] = min(float(st.get("boostTime", 0.0)), 3.0) / 3; i += 1

        phase = int(runtime.physicsState)
        capacity = float(v.tuning.get("instAccelGaugeLength", 0.0) or 0.0)
        o[i] = 1 if phase == 1 else 0; i += 1
        o[i] = 1 if self.wall else 0; i += 1
        o[i] = 1 if phase == 2 else 0; i += 1
        o[i] = 1 if phase in (3, 4) else 0; i += 1
        o[i] = 1 if phase == 10 else 0; i += 1
        o[i] = 1 if int(runtime.animationSlot) in (2, 4, 5, 6) else 0; i += 1
        o[i] = float(runtime.instantGauge) / capacity if capacity > 0 else 0; i += 1
        o[i] = 1 if runtime.instantAccelerationActive else 0; i += 1

        charger_capacity = int(v.tuning.get("chargerSystemBoosterUseCount", 0) or 0) & 0xFFFFFFFF
        charger_enabled = bool(runtime.chargerEnabled and charger_capacity > 0)
        o[i] = 1 if charger_enabled else 0; i += 1
        o[i] = (min(1.0, float(int(runtime.chargerPendingUses) & 0xFFFFFFFF) / charger_capacity)
                if charger_enabled else 0.0); i += 1
        o[i] = 1 if charger_enabled and runtime.chargerActive else 0; i += 1
        duration = max(1.0, float(v.tuning.get("chargerSystemUseTime", 0.0) or 0.0))
        remaining = (max(0.0, min(1.0, (float(runtime.chargerExpiryMs)
                                       - float(runtime.currentUpdateMs)) / duration))
                     if charger_enabled and runtime.chargerActive else 0.0)
        o[i] = remaining; i += 1

        o[i] = 1 if self.official and self.now - self.start_at < 100 else 0; i += 1
        o[i:i + 5] = self.prev; i += 5
        airborne = min(1.0, max(0.0, (p.y - ground) / 5.0))
        hint = self.meta.info.get("jumpHint")
        o[i] = max(airborne, float(hint[self.section]) if hint else 0.0); i += 1

        section = self.section
        for _ in range(N_GATES):
            gate = self.meta.info["gateOut"][section]
            dx = gate["c"][0] - p.x
            dz = gate["c"][2] - p.z
            o[i] = max(-4.0, min(4.0, (dx * fx + dz * fz) / 100)); i += 1
            o[i] = max(-4.0, min(4.0, (dx * rx + dz * rz) / 100)); i += 1
            o[i] = max(-2.0, min(2.0, (gate["c"][1] - p.y) / 30)); i += 1
            o[i] = gate["n"][0] * fx + gate["n"][2] * fz; i += 1
            o[i] = gate["n"][0] * rx + gate["n"][2] * rz; i += 1
            section = self.meta.info["next"][section]

        info = {"p": p, "fx": fx, "fz": fz, "rx": rx, "rz": rz,
                "ground": ground, "base": i, "below": below}
        self._observe_info = info
        last, metres = self._finish_context()
        o[80] = last
        o[81] = metres / 1000.0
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
                if not frac <= 1:
                    wall = self.grid.query_best((x, y + 0.6, z),
                                                (nx - x, 0.0, nz - z), True)
                    if wall <= 1:
                        hit = dist + step * wall
                        break
                    lo, hi = 0.0, 1.0
                    for _ in range(3):
                        mid = (lo + hi) / 2
                        if self.grid.query_best((x + dx * step * mid, y + 3.0,
                                                 z + dz * step * mid),
                                                (0.0, -7.0, 0.0), False) <= 1:
                            lo = mid
                        else:
                            hi = mid
                    hit, drop = dist + step * lo, 1.0
                    break
                ny = y + 3.0 - 7.0 * frac
                wall = self.grid.query_best((x, y + 0.6, z),
                                            (nx - x, ny - y, nz - z), True)
                if wall <= 1:
                    hit = dist + step * wall
                    break
                x, z, y = nx, nz, ny
                dist += step
            o[i] = min(hit, ray_range) / 80; i += 1
            o[i + ray_count - 1] = drop

    # ------------------------------------------------------------------
    # stepping
    def begin_action(self, action: int):
        action = self.action_for(int(action))
        steer, accel, drift, boost, exceed = decode_action(action)
        return action, (steer, accel, drift, boost, exceed), keys_for(action)

    def check_frame(self, wall_hit: bool):
        """Bookkeeping that runs after one 16 ms physics frame."""
        rescued = 0
        ended = ""
        self._follow()
        if self.route["lap"] > self.options.laps:
            ended = "finished"
            self.race_ms = self.now - self.start_at
            return ended, rescued
        if self.vehicle.runtime.automaticResetRequest:
            self.vehicle.runtime.automaticResetRequest = False
            ended = "stuck"
            return ended, rescued
        if self.vehicle.body.position.y < -5:
            self._rescue()
            rescued += 1
            if self.rescues >= RESCUE_LIMIT:
                ended = "fell"
            return ended, rescued
        if not all(math.isfinite(x) for x in (
                self.vehicle.body.position.x, self.vehicle.body.position.y,
                self.vehicle.body.position.z)):
            ended = "fell"
        return ended, rescued

    def finish_action(self, action: int, decoded, wall: bool,
                      ended: str, rescued: int):
        steer, accel, drift, boost, exceed = decoded
        self.steps += 1
        self.wall = wall
        self.prev = [_steer_observation(steer, self.prev[0]),
                     1.0 if accel == 1 else -1.0 if accel == 2 else 0.0,
                     float(drift), float(boost), float(exceed)]
        potential = self.base + self._local()
        route_distance = self.route["distance"]
        wall_penalty = self.options.wall_penalty * self.options.repeat / PENALTY_TICKS
        reward = REWARD_PER_M * (potential - self.potential)
        if wall:
            reward -= REWARD_PER_M * wall_penalty
        if rescued:
            reward -= REWARD_PER_M * RESCUE_PENALTY_M * rescued
            self.best_potential = potential
            self.best_step = self.steps
            self.best_distance = route_distance
            self.rescue_grace = 3
            self.creep_step = self.steps
        if wall and self.options.wall_speed_penalty:
            reward -= (REWARD_PER_M * self.options.wall_speed_penalty
                       * max(0.0, self.speed_kmh - float(self.vehicle.runtime.cachedDisplaySpeedKmh)))

        if self.options.gauge_reward:
            gauge = min(float(self.vehicle.state.get("boostGauge", 0.0)), 1.0)
            boosters = int(self.vehicle.state.get("nitro", 0) or 0)
            reward += REWARD_PER_M * self.options.gauge_reward * (
                gauge - self.gauge + max(0, boosters - self.boosters))
            self.gauge, self.boosters = gauge, boosters
        mini = self.vehicle.runtime.physicsState == 2
        if self.options.mini_boost_reward and mini and not self.mini_boost_active:
            reward += REWARD_PER_M * self.options.mini_boost_reward
        self.mini_boost_active = mini

        reversed_now = False
        if self.rescue_grace > 0:
            self.rescue_grace -= 1
        else:
            if route_distance < self.best_distance - REVERSE_LIMIT_M and self.route["lap"] == self.guard_lap:
                reversed_now = True
            else:
                self.best_distance = max(self.best_distance, route_distance)
        self.guard_lap = self.route["lap"]

        self.potential = potential
        self.progress = potential - self.start_potential
        if potential > self.best_potential + 1.0:
            self.best_potential = potential
            self.best_step = self.steps
        creep_window = decisions_for(CREEP_TICKS, self.options.repeat)
        creeped = (self.steps - self.creep_step >= creep_window
                   and self.progress - self.creep_progress < CREEP_MIN_M)
        if self.steps - self.creep_step >= creep_window:
            self.creep_step = self.steps
            self.creep_progress = self.progress

        below = self._observe()
        self.missing_ground_steps = 0 if below <= 1 else self.missing_ground_steps + 1
        done = 0
        if ended == "finished":
            self.outcome, done = OUTCOME["finished"], 1
        elif ended == "fell" or self.missing_ground_steps > decisions_for(
                MISSING_GROUND_GRACE_TICKS, self.options.repeat):
            self.outcome, done = OUTCOME["fell"], 1
            reward -= FALL_PENALTY
        elif self.rescues >= RESCUE_LIMIT:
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
        elif self.steps >= self.options.max_steps:
            self.outcome, done = OUTCOME["truncated"], 2
        if done == 1 and not self.race_ms:
            self.race_ms = self.now - self.start_at
        self.done = done
        return reward, done

    def step(self, action: int):
        started = time.perf_counter() if self.timings is not None else 0.0
        if self.done:
            return 0.0, self.done
        action, decoded, keys = self.begin_action(action)
        wall = False
        ended = ""
        rescued = 0
        for _ in range(self.options.repeat):
            self._advance_frame(keys)
            wall |= bool(self.vehicle.runtime.collisionMotionHit)
            frame_ended, frame_rescued = self.check_frame(
                bool(self.vehicle.runtime.collisionMotionHit))
            rescued += frame_rescued
            if frame_ended:
                ended = frame_ended
                break
        reward, done = self.finish_action(action, decoded, wall, ended, rescued)
        if self.timings is not None:
            self.timings["step"] += time.perf_counter() - started
        return reward, done

    def _rescue(self) -> None:
        section = self.route["section"]
        frames = self.meta.sections[section]["frames"]
        if not frames:
            return
        frame0 = frames[0]
        p = frame0["position"]
        fwd = frame0["forward"]
        v = self.vehicle
        v.body.position = V3(f(p[0]), f(p[1]), f(p[2]))
        fx, fz = _unit_xz(float(fwd[0]), float(fwd[2]))
        v.body.forward = V3(f(fx), 0.0, f(fz))
        v.body.up = V3(0.0, 1.0, 0.0)
        v.body.right = V3(f(fz), 0.0, f(-fx))
        v.body.linear_velocity = V3()
        v.body.angular_velocity = V3()
        self.route = self.meta.refresh_projection(self.route, [p[0], p[1], p[2]])
        self._last_position = [v.body.position.x, v.body.position.y, v.body.position.z]
        self.rescues += 1
        self.rescue_grace = 3

    def snapshot(self) -> dict:
        return self.vehicle
