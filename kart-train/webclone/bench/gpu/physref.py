"""Float32-faithful Python port of the KartEnv standard-driving substep.

Reference target: webclone/KartSim-src/client/env-server.mjs
  advancePhysicsSubstep + the ~30 functions it calls on the "grounded,
  motionMode 0, no item, no rail" path.

Every Math.fround() in the JS is mirrored by f(); every other arithmetic stays
in IEEE double, exactly like a JS number.
"""

from __future__ import annotations

import json
import math

import numpy as np


def f(x) -> float:
    """Math.fround"""
    return float(np.float32(x))


PI = f(3.141592025756836)
HALF_WHEELBASE = f(0.5)
PHYSICS_SUBSTEP = f(0.0020000000949949026)
ROAD_BLEND = [f(2.0), f(0.5)]
TIRE_ROAD_TABLE = [
    [120, 0, 0, 1, 0, 0, 1, 1, 1, 1, 1],
    [120, 0, 0, 1, 0, 0, 1, 1, 1, 1, 1],
    [340, -1, -1, 1, 0, 0, 1, 0.6, 1, 1, 1],
    [120, 0, 0, 1, 0, 0, 1, 0.85, 1, 1, 1],
    [180, 0, 0, 0.5, 0, 0, 1, 0.6, 1, 1, 1],
    [120, -2, -2, 1, 0, 0, 1, 1, 1, 1, 1],
]
WHEEL_OFFSETS = [(1, 1), (-1, 1), (1, -1), (-1, -1)]
WHEEL_CORNERS = [(1, 1), (-1, 1), (1, -1), (-1, -1)]
WHEEL_HEIGHT = f(0.5)
WIDTH_INSET = f(0.8)
ORIGIN_LIFT = f(0.5)
RESTORED_VERTICAL_SPEED = f(0.18)
JUMP_COOLDOWN = f(0.30000001192092896)
UP = (0.0, 1.0, 0.0)

NUMBER_INDEX = {
    "triggerTimer": 0, "driftGaugeElapsed": 1, "pendingGauge": 2, "committedGauge": 3,
    "teamGaugeValue": 4, "teamGaugeTickMs": 5, "teamGaugeCharge": 6, "instantGauge": 7,
    "instantWallPreSpeedKmh": 8, "instantWallCollisionAnchorMs": 9, "instantWallCooldownAnchorMs": 10,
    "resetRefillInitial": 11, "resetRefillRemaining": 12, "resetRefillAnchorMs": 13,
    "wallCollisionPreSpeedKmh": 14, "wallCollisionAnchorMs": 15, "resultCrashAnchorMs": 16,
    "resultCrashCount": 17, "resultBoosterCount": 18, "currentUpdateMs": 19,
    "currentReverseSnapshot": 20, "lastCommittedPending": 21, "reverseAccumulator": 22,
    "steeringEnvelope": 23, "steeringAngle": 24, "tireTransient": 25,
    "motorcycleDriftTimestampMs": 26, "motorcycleTransientTorque": 27, "triggerRawSteer": 28,
    "roadTransient": 29, "driftDecay": 30, "tireEnvelope": 31, "tireEnvelopeRate": 32,
    "driftLifecycleB44": 33, "driftLifecycleB50": 34, "physicsState": 35, "stateRemainingMs": 36,
    "dualBoosterMode": 37, "dualBoosterState": 38, "driveScale": 39, "liveForwardAccel": 40,
    "liveDragFactor": 41, "steeringExponentialScale": 42, "dragScale": 43,
    "catchupDragScale": 86, "catchupSteeringScale": 87, "chargerDurationScale": 89,
    "draftAccelerationScale": 88, "gravityDivisor": 44, "gravityAnchorMs": 45,
    "chargerBoosterUses": 46, "chargerActivations": 47, "chargerPendingUses": 48,
    "chargerExpiryMs": 49, "animationSlot": 50, "teamSlotWindowEndMs": 51,
    "localForwardSpeed": 52, "localRightSpeed": 53, "localUpSpeed": 54, "bodySpeed": 55,
    "massGravityForce": 56, "cachedDisplaySpeedKmh": 57, "landingShockAudioStrength": 58,
    "collisionMotionStrength": 59, "collisionAudioStrength": 60, "steeringCollisionAudioGain": 61,
    "roadCooldown": 62, "motionMode": 63, "railCaptureTimeout": 64, "railCaptureDelay": 65,
    "railEntryTimerA": 66, "railEntryTimerB": 67, "railReturnTimer": 68,
    "railBadGeometryTimer": 69, "railScalar0": 70, "railScalar1": 71, "railScalar2": 72,
    "railEntryMarker": 73, "obstacleSuppressionRemainingMs": 74, "pressState": 75,
    "automaticResetLowCollisionTime": 76, "automaticResetHighCollisionTime": 77,
    "automaticResetObstacleTime": 78, "collisionResponseMagnitudeB6C": 79,
    "eventScaleAnchorMs": 80, "eventScaleDurationMs": 81, "eventScaleMode": 82,
    "teamGaugeSettledAtMs": 83, "dualReadyRemainingMs": 84, "speedSlotReorderedAtMs": 85,
}

FLAG_INDEX = {
    "activeDrift": 0, "triggerPhase": 1, "oneSubstepDrift": 2, "delayedDriftRequest": 3,
    "driftGaugeWindow": 4, "teamGaugeFullPending": 5, "instantAccelerationActive": 6,
    "tachometerIncGauge": 7, "tachometerGaugePreserveMarker": 8, "driftTailLatch": 9,
    "forwardOneShot": 10, "dualBoosterTeam": 11, "dualActiveSpeedLocked": 33,
    "raceMotionLocked": 12, "driveSteeringSuppressed": 13, "fullPhysicsBypass": 14,
    "interactionActive": 15, "chargerEnabled": 16, "chargerActive": 17, "mrContact": 18,
    "hwContact": 19, "contactWorking": 20, "contactRisingEdge": 21, "landingMotionTrigger": 22,
    "shockWaveRequest": 23, "freeOrientationLatch": 24, "collisionMotionHit": 25,
    "strongLateralCollision": 26, "railResetRequest": 27, "obstacleSuppressionLatch": 28,
    "pressProtected1C0": 29, "automaticResetRequest": 30, "visualScaleRestorePending": 31,
    "speedSlotReorderedEdge": 32,
}


class V3:
    __slots__ = ("x", "y", "z")

    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x = x
        self.y = y
        self.z = z

    def copy(self):
        return V3(self.x, self.y, self.z)

    def as_list(self):
        return [self.x, self.y, self.z]

    def __repr__(self):
        return f"V3({self.x!r}, {self.y!r}, {self.z!r})"


def vec3(value) -> V3:
    if value is None:
        return V3()
    if isinstance(value, dict):
        return V3(float(value["x"]), float(value["y"]), float(value["z"]))
    return V3(float(value[0]), float(value[1]), float(value[2]))


def fdot(a: V3, b: V3) -> float:
    return f(f(f(a.x * b.x) + f(a.z * b.z)) + f(a.y * b.y))


def flength(a: V3) -> float:
    return f(math.sqrt(fdot(a, a)))


def set_scaled(target: V3, source: V3, scalar: float) -> None:
    target.x = f(source.x * scalar)
    target.y = f(source.y * scalar)
    target.z = f(source.z * scalar)


def scale3(v: V3, scalar: float) -> None:
    v.x = f(v.x * scalar)
    v.y = f(v.y * scalar)
    v.z = f(v.z * scalar)


def add3(target: V3, source: V3) -> None:
    target.x = f(target.x + source.x)
    target.y = f(target.y + source.y)
    target.z = f(target.z + source.z)


def subtract3(target: V3, source: V3) -> None:
    target.x = f(target.x - source.x)
    target.y = f(target.y - source.y)
    target.z = f(target.z - source.z)


def cross_into(target: V3, left: V3, right: V3) -> None:
    x = f(f(left.y * right.z) - f(left.z * right.y))
    y = f(f(left.z * right.x) - f(left.x * right.z))
    z = f(f(left.x * right.y) - f(left.y * right.x))
    target.x, target.y, target.z = x, y, z


def cross_road_space(target: V3, left: V3, right: V3) -> None:
    lv = f(-left.z)
    rv = f(-right.z)
    x = f(f(lv * right.y) - f(left.y * rv))
    vertical = f(f(left.y * right.x) - f(left.x * right.y))
    y = f(f(left.x * rv) - f(lv * right.x))
    target.x, target.y, target.z = x, y, f(-vertical)


def normalize_into2(target: V3, source: V3) -> None:
    magnitude = flength(source)
    if magnitude > 0:
        target.x = f(source.x / magnitude)
        target.y = f(source.y / magnitude)
        target.z = f(source.z / magnitude)
    else:
        target.x = target.y = target.z = 1.0


def clear3(v: V3) -> None:
    v.x = v.y = v.z = 0.0


class Runtime:
    def __init__(self):
        object.__setattr__(self, "numbers", [0.0] * 90)
        object.__setattr__(self, "flags", [0] * 34)
        object.__setattr__(self, "gravity", V3(0.0, f(-58.80000305175781), 0.0))
        object.__setattr__(self, "special_normal", V3(0.0, 0.0, -0.0))
        object.__setattr__(self, "staged_external_force", V3())
        object.__setattr__(self, "staged_external_torque", V3())
        object.__setattr__(self, "integration_extra_force", V3())
        object.__setattr__(self, "visual_scale_a", V3())
        object.__setattr__(self, "rail_frame", None)
        object.__setattr__(self, "speed_slots", [])
        object.__setattr__(self, "speed_slot_disabled", [])
        object.__setattr__(self, "team_gauge_queue", [])
        object.__setattr__(self, "animation_input", None)
        object.__setattr__(self, "tachometer_normal_booster_duration", None)
        object.__setattr__(self, "suspension_spring", None)
        object.__setattr__(self, "suspension_positive_damping", None)
        object.__setattr__(self, "suspension_negative_damping", None)
        object.__setattr__(self, "rail_config", None)
        object.__setattr__(self, "rail_point", V3())
        object.__setattr__(self, "rail_relative_orientation", [V3(), V3(), V3()])
        object.__setattr__(self, "event_scale_primary", V3())
        object.__setattr__(self, "event_scale_secondary", V3())
        object.__setattr__(self, "event_scale_target", V3())
        object.__setattr__(self, "event_scale_start", V3())
        object.__setattr__(self, "visual_scale_transition_anchor_ms", None)
        object.__setattr__(self, "automatic_reset_interaction_active", True)

    def __getattr__(self, name):
        if name in NUMBER_INDEX:
            return self.numbers[NUMBER_INDEX[name]]
        if name in FLAG_INDEX:
            return self.flags[FLAG_INDEX[name]] != 0
        snake = "".join(("_" + ch.lower()) if ch.isupper() else ch for ch in name)
        if snake != name and snake in self.__dict__:
            return self.__dict__[snake]
        raise AttributeError(name)

    def __setattr__(self, name, value):
        if name in NUMBER_INDEX:
            self.numbers[NUMBER_INDEX[name]] = value
        elif name in FLAG_INDEX:
            self.flags[FLAG_INDEX[name]] = 1 if value else 0
        else:
            snake = "".join(("_" + ch.lower()) if ch.isupper() else ch for ch in name)
            object.__setattr__(self, snake, value)


class Body:
    def __init__(self):
        self.position = V3()
        self.linear_velocity = V3()
        self.angular_velocity = V3()
        self.right = V3(1, 0, 0)
        self.forward = V3(0, 0, 1)
        self.up = V3(0, 1, 0)


class Wheels:
    def __init__(self):
        self.hit = [False] * 4
        self.normals = [V3() for _ in range(4)]
        self.compression = [0.0] * 4
        self.compression_delta = [0.0] * 4
        self.average_normal = V3()
        self.surface_velocity = V3()
        self.auxiliary_direction = V3(0, 1, 0)
        self.grounded = False
        self.obstacle_ray_hit = False
        self.surface = None      # wheels.roadDescriptor surface attribute
        self.rail = False        # wheels.railContactDescriptor presence
        self.rail_id = None


class Vehicle:
    def __init__(self):
        self.body = Body()
        self.wheels = Wheels()
        self.runtime = Runtime()
        self.tuning = {}
        self.shape = {}
        self.item_mode = False
        self.team_booster = False
        self.dual_boost_auto = False
        self.dual_boost_auto_arm = False
        self.speed_race_mode = None
        self.visual = {}
        self.animation = KartAnimation({})
        self.last_physics_state = 0.0
        self.state = {}

    def visual_scale_mode(self) -> int:
        s = self.runtime.visual_scale_a
        if s.y == f(0.2):
            return 3
        if s.x == f(0.2):
            return 2
        if s.z == f(0.2):
            return 1
        return 0


def load_vehicle(trace_path: str) -> tuple[Vehicle, dict]:
    trace = json.load(open(trace_path, encoding="utf-8"))
    v = Vehicle()
    v.tuning = {k: val for k, val in trace["tuning"].items()}
    v.shape = {k: val for k, val in trace["collisionShape"].items()}
    v.item_mode = bool(trace.get("itemMode"))
    v.team_booster = bool(trace.get("teamBooster", False))
    v.speed_race_mode = trace.get("speedRaceMode")
    v.visual = trace.get("visual") or {}
    v.animation = KartAnimation((trace.get("profile") or {}).get("clipMs") or {})
    return v, trace


def load_state(v: Vehicle, snapshot: dict, state: dict) -> None:
    b = snapshot["body"]
    v.body.position = vec3(b["position"])
    v.body.linear_velocity = vec3(b["linearVelocity"])
    v.body.angular_velocity = vec3(b["angularVelocity"])
    v.body.right = vec3(b["right"])
    v.body.forward = vec3(b["forward"])
    v.body.up = vec3(b["up"])
    w = snapshot["wheels"]
    v.wheels.hit = [bool(x) for x in w["hit"]]
    v.wheels.normals = [vec3(n) for n in w["normals"]]
    v.wheels.compression = [float(x) for x in w["compression"]]
    v.wheels.compression_delta = [float(x) for x in w["compressionDelta"]]
    v.wheels.average_normal = vec3(w["averageNormal"])
    v.wheels.surface_velocity = vec3(w["surfaceVelocity"])
    v.wheels.auxiliary_direction = vec3(w["auxiliaryDirection"])
    v.wheels.grounded = bool(w["grounded"])
    v.wheels.obstacle_ray_hit = bool(w["obstacleRayHit"])
    attrs = w.get("roadAttrs") or {}
    v.wheels.surface = attrs.get("surface")
    v.wheels.rail = bool(w.get("rail"))
    v.wheels.rail_id = attrs.get("rail")
    r = snapshot["runtime"]
    v.runtime = Runtime()
    for key, value in r["numbers"].items():
        v.runtime.numbers[int(key)] = float(value)
    for key, value in r["flags"].items():
        v.runtime.flags[int(key)] = int(value)
    v.runtime.gravity = vec3(r.get("gravity"))
    v.runtime.special_normal = vec3(r.get("specialNormal"))
    v.runtime.staged_external_force = vec3(r.get("stagedExternalForce"))
    v.runtime.staged_external_torque = vec3(r.get("stagedExternalTorque"))
    v.runtime.integration_extra_force = vec3(r.get("integrationExtraForce"))
    v.runtime.visual_scale_a = vec3(r.get("visualScaleA"))
    v.runtime.suspension_spring = r.get("suspensionSpring")
    v.runtime.suspension_positive_damping = r.get("suspensionPositiveDamping")
    v.runtime.suspension_negative_damping = r.get("suspensionNegativeDamping")
    v.runtime.tachometer_normal_booster_duration = r.get("tachometerNormalBoosterDuration")
    v.runtime.animation_input = r.get("animationInput")
    v.runtime.rail_config = r.get("railConfig")
    v.runtime.visual_scale_transition_anchor_ms = r.get("visualScaleTransitionAnchorMs")
    v.state = {k: (dict(val) if isinstance(val, dict) else val) for k, val in state.items()}


BODY_HALF_HEIGHT = f(0.5)
RAY_WIDTH = f(0.800000011920929)
STANDARD_GRAVITY = f(-58.80000305175781)
ROAD_GRAVITY = f(-9.800000190734863)


class RayHit:
    __slots__ = ("point", "normal", "surface_velocity", "aux", "surface", "rail", "obstacle")

    def __init__(self, data: dict):
        self.point = vec3(data["p"])
        self.normal = vec3(data["n"])
        self.surface_velocity = vec3(data["sv"])
        self.aux = vec3(data["aux"])
        attrs = data.get("a") or {}
        self.surface = attrs.get("surface")
        self.rail = attrs.get("rail")
        self.obstacle = bool(data.get("obs"))


class QueryStream:
    def __init__(self, queries: list):
        self.queries = queries
        self.at = 0

    def ray(self, origin=None, move=None, walls=None) -> "RayHit | None":
        q = self.queries[self.at]
        self.at += 1
        assert q["k"] == "ray", q["k"]
        return RayHit(q["hit"]) if q["hit"] else None

    def obb(self) -> list:
        q = self.queries[self.at]
        self.at += 1
        assert q["k"] == "obb", q["k"]
        return q.get("hits") or []


def js_round(x: float) -> float:
    return math.floor(x + 0.5)


def update_state_timer_seconds(v: Vehicle, seconds: float) -> None:
    update_state_timer_ms(v, js_round(seconds * 1e3))


def update_state_timer_ms(v: Vehicle, milliseconds: float) -> None:
    r = v.runtime
    if r.stateRemainingMs <= 0:
        if r.physicsState != 0 and r.physicsState != 2:
            r.physicsState = 0
        return
    r.stateRemainingMs = max(0.0, r.stateRemainingMs - milliseconds)
    if r.stateRemainingMs == 0:
        r.physicsState = 0
    v.state["boostTime"] = r.stateRemainingMs * 1e-3 if 1 <= r.physicsState <= 11 else 0.0


def update_drift_windows(v: Vehicle, seconds: float) -> None:
    r = v.runtime
    if r.driftLifecycleB50 > 0:
        remaining = f(r.driftLifecycleB50 - seconds)
        r.driftLifecycleB50 = remaining if remaining > 0 else 0.0
    if r.driftLifecycleB44 > 0 or r.physicsState == 2:
        r.driftLifecycleB44 = f(r.driftLifecycleB44 - seconds)
        if r.driftLifecycleB44 <= 0:
            r.driftLifecycleB44 = 0.0
            if r.physicsState == 2:
                r.physicsState = 0


def _copy3(target: V3, source: V3) -> None:
    target.x, target.y, target.z = source.x, source.y, source.z


def _scaled_into(target: V3, source: V3, amount: float) -> None:
    target.x = f(source.x * amount)
    target.y = f(source.y * amount)
    target.z = f(source.z * amount)


def _sum_into(target: V3, left: V3, right: V3) -> None:
    target.x = f(left.x + right.x)
    target.y = f(left.y + right.y)
    target.z = f(left.z + right.z)


def _add_into(target: V3, source: V3) -> None:
    target.x = f(target.x + source.x)
    target.y = f(target.y + source.y)
    target.z = f(target.z + source.z)


def _sub_into(target: V3, left: V3, right: V3) -> None:
    target.x = f(left.x - right.x)
    target.y = f(left.y - right.y)
    target.z = f(left.z - right.z)


def _cross4(left: V3, right: V3) -> V3:
    return V3(
        f(f(left.y * right.z) - f(left.z * right.y)),
        f(f(left.z * right.x) - f(left.x * right.z)),
        f(f(left.x * right.y) - f(left.y * right.x)),
    )


def scan_special_road(v: Vehicle, q: QueryStream) -> None:
    if not scan_special_road_prefix(v, q, "MR", f(-2)):
        scan_special_road_prefix(v, q, "HW", f(-10))


def scan_special_road_prefix(v: Vehicle, q: QueryStream, prefix: str, ray_length: float) -> bool:
    body, wheels, r, shape = v.body, v.wheels, v.runtime, v.shape
    right = body.right.copy()
    forward = body.forward.copy()
    up = body.up.copy()
    half_up = V3()
    _scaled_into(half_up, up, BODY_HALF_HEIGHT)
    probe_origin = V3()
    tmp = V3()
    _scaled_into(tmp, forward, shape["rawHalfLength"])
    _scaled_into(tmp, tmp, RAY_WIDTH)
    _sum_into(probe_origin, body.position, tmp)
    _add_into(probe_origin, half_up)
    initial_ray = V3()
    _scaled_into(initial_ray, half_up, f(-2))
    initial = q.ray(probe_origin, initial_ray, True)
    if initial:
        wheels.surface = initial.surface
    surface = wheels.surface
    if not (surface or "")[:2] == prefix:
        if prefix == "MR":
            r.mrContact = False
        else:
            r.hwContact = False
        r.gravity = V3(0.0, STANDARD_GRAVITY, -0.0)
        return False
    r.contactWorking = True
    if prefix == "MR":
        r.mrContact = True
    else:
        r.hwContact = True
    r.special_normal = V3(0.0, 0.0, -0.0)
    speed = r.cachedDisplaySpeedKmh
    sample_count = 25 if speed <= 50 else 18 if speed <= 100 else 14 if speed <= 180 else 10
    half_width = V3()
    _scaled_into(half_width, right, shape["rawHalfWidth"])
    _scaled_into(half_width, half_width, RAY_WIDTH)
    half_length = V3()
    _scaled_into(half_length, forward, shape["rawHalfLength"])
    _scaled_into(half_length, half_length, RAY_WIDTH)
    center = V3()
    _sum_into(center, body.position, half_up)
    sampling_ray = V3()
    _scaled_into(sampling_ray, half_up, ray_length)
    increment = f(f(2) / f(sample_count - 1))
    hits = 0
    for sample in range(sample_count):
        along = f(increment * f(sample))
        forward_weight = f(f(along * f(-1)) + f(1))
        side_weight = f(along - f(1)) if sample % 2 == 0 else forward_weight
        sample_origin = V3()
        _scaled_into(tmp, half_length, forward_weight)
        _sum_into(sample_origin, center, tmp)
        _scaled_into(tmp, half_width, side_weight)
        _add_into(sample_origin, tmp)
        hit = q.ray(sample_origin, sampling_ray, True)
        if hit:
            _add_into(r.special_normal, hit.normal)
            hits += 1
    if hits != 0:
        r.special_normal.x = f(r.special_normal.x / f(hits))
        r.special_normal.y = f(r.special_normal.y / f(hits))
        r.special_normal.z = f(r.special_normal.z / f(hits))
        body.up = r.special_normal.copy()
        body.forward = _cross4(right, r.special_normal)
        if prefix == "HW":
            body.right = _cross4(r.special_normal, body.forward)
            mag = flength(body.right)
            body.right = V3(f(body.right.x / mag), f(body.right.y / mag), f(body.right.z / mag))
        r.gravity = V3(
            f(f(r.special_normal.x * ROAD_GRAVITY) * f(6)),
            f(f(r.special_normal.y * ROAD_GRAVITY) * f(6)),
            f(f(r.special_normal.z * ROAD_GRAVITY) * f(6)),
        )
    return True


def rebuild_body_state(v: Vehicle, force: V3, torque: V3) -> None:
    body, wheels, r = v.body, v.wheels, v.runtime
    _copy3(force, r.staged_external_force)
    _copy3(torque, r.staged_external_torque)
    clear3(r.staged_external_force)
    clear3(r.staged_external_torque)
    clear3(wheels.surface_velocity)
    r.localForwardSpeed = fdot(body.linear_velocity, body.forward)
    r.localRightSpeed = fdot(body.linear_velocity, body.right)
    r.localUpSpeed = fdot(body.linear_velocity, body.up)
    r.bodySpeed = f(math.sqrt(fdot(body.linear_velocity, body.linear_velocity)))


def probe_wheels(v: Vehicle, q: QueryStream, road_only: bool) -> None:
    body, wheels, r, shape = v.body, v.wheels, v.runtime, v.shape
    was_working = r.contactWorking
    old = list(wheels.compression)
    r.contactWorking = False
    wheels.grounded = False
    wheels.hit = [False] * 4
    wheels.average_normal = V3()
    wheels.surface = None
    wheels.rail = False
    wheels.rail_id = None
    wheels.auxiliary_direction = V3(0, 1, 0)
    wheels.obstacle_ray_hit = False
    road_set = False
    contacts = 0
    unscaled = shape["scaleX"] == 1 and shape["scaleY"] == 1 and shape["rawHeight"] == 1
    wheel_position = f(v.tuning["wheelPosition"]) if unscaled else f(f(v.tuning["wheelPosition"]) * f(shape["scaleY"]))
    tmp = V3()
    side = V3()
    _scaled_into(tmp, body.right, f(shape["rawHalfWidth"]))
    _scaled_into(side, tmp, wheel_position)
    forward = V3()
    _scaled_into(tmp, body.forward, f(shape["rawHalfLength"]))
    _scaled_into(forward, tmp, wheel_position)
    for wheel in range(4):
        side_sign, forward_sign = WHEEL_CORNERS[wheel]
        origin = V3()
        _scaled_into(tmp, body.up, WHEEL_HEIGHT)
        origin.x = f(body.position.x + tmp.x)
        origin.y = f(body.position.y + tmp.y)
        origin.z = f(body.position.z + tmp.z)
        _scaled_into(tmp, side, side_sign)
        _add_into(origin, tmp)
        _scaled_into(tmp, forward, forward_sign)
        _add_into(origin, tmp)
        direction = V3()
        _scaled_into(direction, body.up, f(-2 * WHEEL_HEIGHT))
        special = r.mrContact or r.hwContact
        hit = q.ray(origin, direction, (not road_only) if special else road_only)
        if not hit:
            wheels.compression[wheel] = 0.0
            wheels.compression_delta[wheel] = 0.0
            wheels.normals[wheel] = V3()
            continue
        wheels.hit[wheel] = True
        wheels.grounded = True
        r.contactWorking = True
        wheels.obstacle_ray_hit = hit.obstacle
        contacts += 1
        wheels.normals[wheel] = hit.normal.copy()
        _add_into(wheels.average_normal, hit.normal)
        if not wheels.rail and hit.rail:
            wheels.rail = True
            wheels.rail_id = hit.rail
        if not road_set:
            road_set = True
            wheels.surface = hit.surface
            wheels.auxiliary_direction = hit.aux.copy()
        penetration = f(fdot(hit.point, body.up) - f(fdot(body.position, body.up) - WHEEL_HEIGHT))
        adjusted = f(penetration + f(1e-3)) if v.visual_scale_mode() == 1 else penetration
        compression = min(f(2 * WHEEL_HEIGHT), max(0.0, adjusted))
        wheels.compression[wheel] = compression
        wheels.compression_delta[wheel] = f(compression - old[wheel])
        if wheel == 0:
            _add_into(wheels.surface_velocity, hit.surface_velocity)
    if contacts > 0:
        wheels.average_normal.x = f(wheels.average_normal.x / f(contacts))
        wheels.average_normal.y = f(wheels.average_normal.y / f(contacts))
        wheels.average_normal.z = f(wheels.average_normal.z / f(contacts))
    r.contactRisingEdge = wheels.grounded and not was_working
    r.landingMotionTrigger = r.landingMotionTrigger or r.contactRisingEdge
    r.shockWaveRequest = r.shockWaveRequest or r.contactRisingEdge
    if contacts > 2:
        r.freeOrientationLatch = False


def _dot2(a: V3, b: V3) -> float:
    return f(f(f(a.x * b.x) + f(a.y * b.y)) + f(a.z * b.z))


def apply_suspension(v: Vehicle, seconds: float, force: V3, torque: V3) -> None:
    r, wheels, shape = v.runtime, v.wheels, v.shape
    spring = r.suspensionSpring
    positive = r.suspensionPositiveDamping
    negative = r.suspensionNegativeDamping
    if spring is None or positive is None or negative is None:
        raise RuntimeError("suspension coefficients missing")
    world_force = V3(force.x, f(-force.z), force.y)
    world_torque = V3(torque.x, f(-torque.z), torque.y)
    world_up = V3(v.body.up.x, f(-v.body.up.z), v.body.up.y)
    for wheel in range(4):
        spring_force = 0.0
        if wheels.hit[wheel]:
            delta = wheels.compression_delta[wheel]
            damping = positive if delta > 0 else negative
            spring_force = f(f(spring * wheels.compression[wheel]) + f(f(delta / seconds) * damping))
        vertical = 0.0
        if spring_force > 0:
            n = wheels.normals[wheel]
            normal = V3(n.x, f(-n.z), n.y)
            vertical = f(_dot2(normal, world_up) * spring_force)
        projected = V3()
        _scaled_into(projected, world_up, vertical)
        _add_into(world_force, projected)
        side, front = WHEEL_OFFSETS[wheel]
        wheel_offset = V3(f(f(shape["rawHalfWidth"]) * side), f(f(-shape["rawHalfLength"]) * front), 0.0)
        wheel_force = V3(0.0, 0.0, vertical)
        contribution = V3()
        cross_into(contribution, wheel_offset, wheel_force)
        leverage = f(0.10000000149011612)
        contribution.x = f(contribution.x * leverage)
        contribution.y = f(contribution.y * leverage)
        contribution.z = f(contribution.z * leverage)
        _add_into(world_torque, contribution)
    gravity = r.gravity
    gforce = V3(gravity.x, f(-gravity.z), gravity.y)
    scaled = V3()
    _scaled_into(scaled, gforce, f(v.tuning["mass"]))
    _add_into(world_force, scaled)
    force.x, force.y, force.z = world_force.x, world_force.z, f(-world_force.y)
    torque.x, torque.y, torque.z = world_torque.x, world_torque.z, f(-world_torque.y)


def apply_longitudinal(v: Vehicle, seconds: float, inp: dict, force: V3) -> None:
    body, wheels, r = v.body, v.wheels, v.runtime
    forward_speed = r.localForwardSpeed
    right_speed = r.localRightSpeed
    forward_axis = V3()
    if r.hwContact and not wheels.grounded:
        set_scaled(forward_axis, r.special_normal, f(-10))
    else:
        cross_road_space(forward_axis, body.right, wheels.average_normal)
    locked = r.raceMotionLocked or r.pressProtected1C0
    if inp["forward"] > 0 and not locked:
        drive_force = f(f(r.liveForwardAccel) * f(r.driveScale))
        if r.physicsState == 1:
            drive_force = f(v.tuning["startForwardAccelSpeed"])
        booster = f(1)
        if 1 <= r.physicsState <= 11:
            transform = r.physicsState != 2 and r.animationSlot in (2, 4, 5, 6)
            booster = f(v.tuning["transAccelFactor"]) if v.tuning.get("useTransformBooster") and transform else f(v.tuning["boostAccelFactor"])
        if r.physicsState == 2:
            booster = f(booster * f(v.tuning["driftBoostMulAccelFactor"]))
        booster = f(booster * f(r.draftAccelerationScale))
        if r.physicsState == 10:
            booster = f(booster * f(v.tuning["dualMulAccelFactor"]))
        if r.instantAccelerationActive:
            instant = f(v.tuning["instAccelFactor"])
            if f(v.tuning["wallCollGaugeMinVelBound"]) > r.cachedDisplaySpeedKmh:
                instant = f(instant * f(2))
            booster = f(booster * instant)
        if r.oneSubstepDrift:
            drive_force = f(v.tuning["driftEscapeForce"])
        drive = V3()
        set_scaled(drive, forward_axis, drive_force)
        scale3(drive, inp["forward"])
        scale3(drive, booster)
        add3(force, drive)
        if forward_speed < 0:
            recovery = r.bodySpeed if (r.activeDrift or r.oneSubstepDrift) else min(f(5), r.bodySpeed)
            set_scaled(drive, body.forward, recovery)
            scale3(drive, r.massGravityForce)
            add3(force, drive)
        r.reverseAccumulator = 0.0
        return
    braking = locked
    if inp["reverse"] > 0 or locked:
        braking = True
        if forward_speed < 0.5:
            r.reverseAccumulator = f(r.reverseAccumulator + seconds)
            if forward_speed < -0.5:
                r.reverseAccumulator = 1.0
            if r.reverseAccumulator > 0.2 and not locked:
                reverse = V3()
                set_scaled(reverse, forward_axis, f(-f(f(v.tuning["backwardAccel"]) * f(r.driveScale))))
                scale3(reverse, inp["reverse"])
                add3(force, reverse)
                braking = False
            reverse_ready = r.reverseAccumulator > 0.2
            if braking and ((not reverse_ready and abs(right_speed) < 0.2) or (reverse_ready and locked and forward_speed >= -0.5)):
                clear3(body.linear_velocity)
                braking = False
    elif -0.5 <= forward_speed <= 0.5:
        r.reverseAccumulator = f(r.reverseAccumulator + seconds)
    if not braking:
        return
    travel = V3()
    normalize_into2(travel, body.linear_velocity)
    up_component = V3()
    set_scaled(up_component, body.up, fdot(travel, body.up))
    subtract3(travel, up_component)
    brake_force = f(v.tuning["gripBrake"]) if fdot(travel, forward_axis) > f(0.800000011920929) else f(v.tuning["slipBrake"])
    brake = V3()
    set_scaled(brake, travel, brake_force)
    subtract3(force, brake)


def commit_drift_charge(v: Vehicle) -> None:
    r = v.runtime
    charge = f(r.committedGauge + r.pendingGauge)
    cap = f(v.tuning["driftMaxGauge"])
    r.committedGauge = charge if charge < cap else cap
    r.driftGaugeWindow = False
    r.driftGaugeElapsed = 0.0
    r.lastCommittedPending = r.pendingGauge
    r.pendingGauge = 0.0


def apply_steering_and_tires(v: Vehicle, seconds: float, inp: dict, force: V3, torque: V3) -> None:
    r, tuning, body = v.runtime, v.tuning, v.body
    if r.driveSteeringSuppressed:
        return
    motorcycle = tuning.get("motorcycleType")
    gravity_force = r.massGravityForce
    forward_speed = r.localForwardSpeed
    lateral_speed = r.localRightSpeed
    ground_speed = f(math.sqrt(f(f(forward_speed * forward_speed) + f(lateral_speed * lateral_speed))))
    direction = f(1) if forward_speed > 0 else f(-1)
    raw_steer = f(inp["rawSteer"])
    steer = f(raw_steer * (f(-1) if inp["steeringInverted"] else f(1)))
    max_steer = f(f(PI * f(tuning["maxSteerDeg"])) / f(180))
    steering_angle = f(steer * max_steer)
    speed_constraint = f(abs(f(f(forward_speed / f(tuning["steerConstraint"])) * f(r.steeringExponentialScale)) * f(r.catchupSteeringScale)))
    steering_angle = f(f(math.exp(f(-speed_constraint))) * steering_angle)
    if inp["forward"] != 0 and f(r.steeringEnvelope * steering_angle) > 0 and abs(r.steeringEnvelope) < abs(steering_angle):
        steering_angle = r.steeringEnvelope
    else:
        r.steeringEnvelope = steering_angle
    r.steeringAngle = steering_angle
    front_grip = f(0)
    rear_grip = f(0)
    lean_torque = f(0)
    ordinary_turn = False
    kind = v.wheels.surface
    road = 1 if kind == "dirt" else 2 if kind == "slip" else 0
    first_drift_slice = r.oneSubstepDrift
    drifting_at_entry = r.activeDrift or first_drift_slice
    r.oneSubstepDrift = False
    if ground_speed > f(5):
        front_yaw = f(f(body.angular_velocity.y * HALF_WHEELBASE) / ground_speed)
        rear_yaw = f(f(body.angular_velocity.y * HALF_WHEELBASE) / ground_speed)
        lateral_ratio = f(lateral_speed / ground_speed)
        if motorcycle:
            transient = min(f(abs(r.tireTransient) * f(2)), f(0.9900000095367432))
            lateral_ratio = f(lateral_ratio / f(f(f(0.9000000357627869) * transient) + f(1.1399999856948853)))
        if road > 0 and r.forwardOneShot:
            values = TIRE_ROAD_TABLE[road * 2]
            if abs(lateral_ratio) > f(values[7]) and not (r.driftLifecycleB44 > 0):
                road = 0
                r.driftLifecycleB50 = 0.0
                r.driftLifecycleB44 = f(0.5)
                r.physicsState = 2
                r.stateRemainingMs = 0.0
        if not r.activeDrift and not r.triggerPhase and abs(lateral_speed) > f(abs(forward_speed) * f(1.2)) and ground_speed > f(15):
            r.oneSubstepDrift = True
        if r.triggerPhase:
            r.tireEnvelope = 0.0
            r.tireEnvelopeRate = 0.0
            front_grip = 0.0
            # CN client product order (see client/src/driving/steering-tires.ts).
            rear_grip = f(f(-gravity_force * f(tuning["frontGripFactor"])) * f(f(tuning["driftTrigFactor"]) * f(steer * max_steer)))
            if motorcycle:
                rear_grip = f(rear_grip * f(1.0800000429153442))
            timer_active = r.triggerTimer > 0
            if timer_active:
                r.triggerTimer = f(r.triggerTimer - seconds)
                if not (r.triggerTimer > 0):
                    r.triggerTimer = 0.0
                    r.triggerPhase = False
                    if not r.driftGaugeWindow:
                        r.driftGaugeWindow = True
                        r.driftGaugeElapsed = 0.0
                        r.pendingGauge = 0.0
            else:
                r.triggerTimer = f(tuning["driftTrigTime"])
                r.driftDecay = f(r.triggerTimer * f(2))
                r.triggerRawSteer = raw_steer
            if motorcycle and timer_active and abs(r.tireTransient) < f(f(6) * f(0.10999999940395355)):
                r.tireTransient = f(r.tireTransient + f(PHYSICS_SUBSTEP * r.triggerRawSteer))
        elif r.activeDrift or r.driftDecay > 0 or r.oneSubstepDrift or r.roadTransient > 0:
            r.motorcycleDriftTimestampMs = float(int(r.currentUpdateMs) & 0xFFFFFFFF)
            if road == 1:
                values = TIRE_ROAD_TABLE[3]
                speed_fraction = f(ground_speed / f(values[0]))
                blend = min(f(speed_fraction * speed_fraction), f(1))
                if r.activeDrift:
                    r.tireEnvelope = f(f(f(f(f(1) - r.tireEnvelope) * f(1e-6)) * blend) + r.tireEnvelope)
                    r.tireEnvelopeRate = f(f(f(f(1) - r.tireEnvelopeRate) * f(5e-3)) + r.tireEnvelopeRate)
                    force.x = f(force.x * f(f(1) - r.tireEnvelopeRate))
                    force.y = f(force.y * f(f(1) - r.tireEnvelopeRate))
                    force.z = f(force.z * f(f(1) - r.tireEnvelopeRate))
                    if r.tireEnvelope > f(1):
                        r.tireEnvelope = f(1)
                    front_angle = f(f(steer * max_steer) * f(values[9]))
                    front_factor = f(f(tuning["frontGripFactor"]) + f(values[1]))
                    rear_factor = f(f(tuning["rearGripFactor"]) + f(values[2]) - r.tireEnvelopeRate)
                    front_grip = f(f(gravity_force * front_factor) * f(f(f(front_angle * direction) - lateral_ratio) - front_yaw))
                    rear_grip = f(f(gravity_force * rear_factor) * f(f(-lateral_ratio) + rear_yaw))
                    front_grip = f(f(f(tuning["driftSlipFactor"]) * r.tireEnvelope) * front_grip)
                    rear_grip = f(f(f(tuning["driftSlipFactor"]) * r.tireEnvelope) * rear_grip)
                else:
                    r.tireEnvelope = f(f(f(1) - r.tireEnvelope) * f(1e-3) + r.tireEnvelope)
                    r.tireEnvelopeRate = 0.0
                    front_angle = f(steering_angle * f(values[10]))
                    front_grip = f(f(gravity_force * f(f(tuning["frontGripFactor"]) + f(values[4]))) * f(f(f(front_angle * direction) - lateral_ratio) - front_yaw))
                    rear_grip = f(f(gravity_force * f(f(tuning["rearGripFactor"]) + f(values[5]))) * f(f(-lateral_ratio) + rear_yaw))
                    front_grip = f(f(f(tuning["driftSlipFactor"]) * f(values[6])) * front_grip)
                    rear_grip = f(f(f(tuning["driftSlipFactor"]) * f(values[6])) * rear_grip)
                r.roadTransient = max(f(r.roadTransient - seconds), f(0))
            elif r.activeDrift:
                values = TIRE_ROAD_TABLE[road * 2 + 1]
                front_grip = f(f(gravity_force * f(f(tuning["frontGripFactor"]) + f(values[1]))) * f(f(f(f(steer * max_steer) * direction) - lateral_ratio) - front_yaw))
                rear_grip = f(f(gravity_force * f(f(tuning["rearGripFactor"]) + f(values[2]))) * f(f(-lateral_ratio) + rear_yaw))
                front_grip = f(f(f(tuning["driftSlipFactor"]) * f(values[3])) * front_grip)
                rear_grip = f(f(f(tuning["driftSlipFactor"]) * f(values[3])) * rear_grip)
            else:
                front_grip = f(f(gravity_force * f(tuning["frontGripFactor"])) * f(f(f(steering_angle * direction) - lateral_ratio) - front_yaw))
                rear_grip = f(f(gravity_force * f(tuning["rearGripFactor"])) * f(f(-lateral_ratio) + rear_yaw))
                front_grip = f(f(tuning["driftSlipFactor"]) * front_grip)
                rear_grip = f(f(tuning["driftSlipFactor"]) * rear_grip)
            lean_torque = f(f(-f(front_grip + rear_grip)) * f(tuning["driftLeanFactor"]))
            if not (r.bodySpeed > f(10)):
                lean_torque = f(lean_torque * f(0.5))
            if motorcycle:
                if abs(r.tireTransient) < f(f(6) * f(0.10999999940395355)):
                    r.tireTransient = f(r.tireTransient + f(PHYSICS_SUBSTEP * r.triggerRawSteer))
                lean_torque = f(lean_torque * f(-0.3499999940395355))
                r.motorcycleTransientTorque = f(abs(lean_torque))
            r.driftDecay = max(f(r.driftDecay - seconds), f(0))
        else:
            ordinary_turn = True
            if r.tireTransient > 0:
                r.tireTransient = max(f(0), f(r.tireTransient - f(2e-3)))
            elif r.tireTransient < 0:
                r.tireTransient = min(f(0), f(r.tireTransient + f(2e-3)))
            if road > 0:
                values = TIRE_ROAD_TABLE[road * 2]
                speed_fraction = f(ground_speed / f(values[0]))
                blend = min(f(f(f(ROAD_BLEND[0] * speed_fraction) * speed_fraction) + ROAD_BLEND[1]), f(1))
                surface_angle = f(f(steer * max_steer) * blend) if road == 2 else f(f(f(1) + blend) * steering_angle)
                front_grip = f(f(gravity_force * f(tuning["frontGripFactor"])) * f(f(f(surface_angle * direction) - lateral_ratio) - front_yaw))
                rear_grip = f(f(gravity_force * f(tuning["rearGripFactor"])) * f(f(-lateral_ratio) + rear_yaw))
                front_grip = f(f(f(tuning["driftSlipFactor"]) * f(values[3])) * front_grip)
                rear_grip = f(f(f(tuning["driftSlipFactor"]) * f(values[3])) * rear_grip)
            else:
                front_grip = f(f(gravity_force * f(tuning["frontGripFactor"])) * f(f(f(steering_angle * direction) - lateral_ratio) - front_yaw))
                rear_grip = f(f(gravity_force * f(tuning["rearGripFactor"])) * f(f(-lateral_ratio) + rear_yaw))
            lean_torque = f(f(-f(front_grip + rear_grip)) * f(tuning["steerLeanFactor"]))
            if motorcycle:
                elapsed = (int(r.currentUpdateMs) & 0xFFFFFFFF) - int(r.motorcycleDriftTimestampMs) & 0xFFFFFFFF
                lean_torque = f(lean_torque * f(-4)) if elapsed > 700 else f(0)
                r.motorcycleTransientTorque = 0.0
            if r.driftGaugeWindow:
                commit_drift_charge(v)
    else:
        if r.tireTransient > 0:
            r.tireTransient = max(f(0), f(r.tireTransient - f(4e-3)))
        elif r.tireTransient < 0:
            r.tireTransient = min(f(0), f(r.tireTransient + f(4e-3)))
        r.activeDrift = False
        r.triggerTimer = 0.0
        r.driftDecay = 0.0
        r.triggerPhase = False
        r.driftTailLatch = False
        r.motorcycleTransientTorque = 0.0
        if r.driftGaugeWindow:
            commit_drift_charge(v)
        front_yaw = f(f(body.angular_velocity.y * HALF_WHEELBASE) / f(5))
        rear_yaw = f(f(body.angular_velocity.y * HALF_WHEELBASE) / f(5))
        lateral_ratio = f(lateral_speed / f(5))
        near_stop = 0.0 if ground_speed < f(0.5) else f(steering_angle * direction)
        front_grip = f(f(gravity_force * f(tuning["frontGripFactor"])) * f(f(near_stop - lateral_ratio) - front_yaw))
        rear_grip = f(f(gravity_force * f(tuning["rearGripFactor"])) * f(f(-lateral_ratio) + rear_yaw))
    total_grip = f(front_grip + rear_grip)
    yaw_torque = f(f(HALF_WHEELBASE * front_grip) - f(HALF_WHEELBASE * rear_grip))
    corner_drag = f(f(-abs(total_grip)) * f(tuning["cornerDrawFactor"])) if ordinary_turn else f(0)
    for axis in ("x", "y", "z"):
        transverse = f(f(f(getattr(body.right, axis) * total_grip) + f(f(-getattr(body.forward, axis)) * corner_drag)) + f(getattr(body.up, axis) * f(0)))
        setattr(force, axis, f(getattr(force, axis) + transverse))
    torque.y = f(torque.y + yaw_torque)
    torque.z = f(torque.z - lean_torque)
    if motorcycle:
        v.state["motorcyclePresentation"] = f(f(r.tireTransient * f(-0.5)) * f(6))
    if r.driftTailLatch and drifting_at_entry and not r.activeDrift and not r.oneSubstepDrift and r.driftLifecycleB50 == 0:
        r.driftTailLatch = forward_speed > 0
        r.driftLifecycleB50 = f(0.5)


def _parse_f32(text: str) -> float:
    try:
        return f(float(text))
    except ValueError:
        return float("nan")


def _pair_magnitude(text: str, tens: int, units: int) -> float:
    return f(f(f(ord(text[tens]) - 48) * f(20)) + f(f(ord(text[units]) - 48) * f(2)))


def apply_road_consumers(v: Vehicle, seconds: float, force: V3) -> None:
    body, r = v.body, v.runtime
    tag = v.wheels.surface or ""
    if tag[:2] == "BH" and len(tag) > 4 and tag[4] == ".":
        strength = _parse_f32(tag[3:6])
        target = V3(_parse_f32(tag[7:10]), _parse_f32(tag[15:18]), f(-_parse_f32(tag[11:14])))
        offset = V3(f(target.x - body.position.x), f(target.y - body.position.y), f(target.z - body.position.z))
        distance = f(math.sqrt(f(f(f(offset.x * offset.x) + f(offset.z * offset.z)) + f(offset.y * offset.y))))
        unit = V3()
        if distance != 0:
            unit.x = f(offset.x / distance)
            unit.y = f(offset.y / distance)
            unit.z = f(offset.z / distance)
        else:
            unit = offset.copy()
        inverse = V3(f(unit.x / distance), f(unit.y / distance), f(unit.z / distance))
        acceleration = V3(f(inverse.x * f(strength * f(25))), 0.0, f(inverse.z * f(strength * f(25))))
        _add_into(body.linear_velocity, acceleration)
    if tag[:2] == "MZ" and len(tag) > 4 and tag[4] == ".":
        strength = _parse_f32(tag[3:6])
        target = V3(_parse_f32(tag[7:10]), 0.0, f(-_parse_f32(tag[11:14])))
        offset = V3(f(target.x - body.position.x), f(target.y - body.position.y), f(target.z - body.position.z))
        offset.y = 0.0
        body.linear_velocity = V3(f(offset.x * strength), f(offset.y * strength), f(offset.z * strength))
        r.physicsState = 16
        r.stateRemainingMs = 3000.0
    if len(tag) == 5 and tag[:2] == "BS" and tag[3] == ".":
        high = f(f(ord(tag[2]) - 48) * f(1e4))
        low = f(f(ord(tag[4]) - 48) * f(1e3))
        strength = f(f(high + low) * f(3))
        speed = flength(body.linear_velocity)
        current_dir = V3()
        if speed > 0:
            current_dir.x = f(body.linear_velocity.x / speed)
            current_dir.y = f(body.linear_velocity.y / speed)
            current_dir.z = f(body.linear_velocity.z / speed)
        wanted = V3()
        set_scaled(wanted, v.wheels.auxiliary_direction, strength)
        current = V3()
        set_scaled(current, current_dir, strength)
        retention = f(0.699999988079071)
        current.x = f(current.x * retention)
        current.y = f(current.y * retention)
        current.z = f(current.z * retention)
        difference = V3()
        _sub_into(difference, wanted, current)
        force.x, force.y, force.z = difference.x, difference.y, difference.z
        r.physicsState = 13
        r.stateRemainingMs = 1000.0
    elapsed = f(seconds)
    r.roadCooldown = f(r.roadCooldown - elapsed) if elapsed <= r.roadCooldown else 0.0
    if r.roadCooldown != 0:
        return
    if len(tag) >= 5 and tag[:2] == "JM":
        vertical = directional = None
        if len(tag) == 9 and tag[3] == "." and tag[5] == "/" and tag[7] == ".":
            vertical = _pair_magnitude(tag, 2, 4)
            directional = _pair_magnitude(tag, 6, 8)
        elif len(tag) > 3 and tag[3] == ".":
            vertical = _pair_magnitude(tag, 2, 4)
            directional = vertical
        if vertical is not None and directional is not None:
            a = V3(0.0, vertical, 0.0)
            b = V3()
            set_scaled(b, v.wheels.auxiliary_direction, directional)
            _add_into(a, b)
            _add_into(body.linear_velocity, a)
            r.roadCooldown = JUMP_COOLDOWN
            r.physicsState = 14
            r.stateRemainingMs = 1000.0
        return
    if tag[:2] == "DJ":
        parts = tag[2:].split("/")
        if len(parts) < 3:
            return
        values = [_parse_f32(p) for p in parts[:3]]
        body.linear_velocity = V3(values[0], values[2], f(-values[1]))
        r.roadCooldown = JUMP_COOLDOWN
        r.physicsState = 15
        r.stateRemainingMs = 1000.0


def apply_booster_charge_surface(v: Vehicle) -> None:
    if v.wheels.surface != "bcharge":
        return
    limit = f(max(v.tuning["driftMaxGauge"], 1))
    v.runtime.committedGauge = f(min(limit, f(v.runtime.committedGauge + f(1.6))))


def update_speed_charge_eligibility(v: Vehicle, full3d: bool) -> None:
    r, tuning = v.runtime, v.tuning
    maximum = f(max(f(tuning["driftMaxGauge"]), f(1)))
    r.tachometerIncGauge = (
        f(tuning["chargeBoostBySpeed"]) != 0
        and maximum != f(1)
        and (full3d or r.contactWorking)
        and r.physicsState == 0
        and not r.driftGaugeWindow
        and f(r.cachedDisplaySpeedKmh) >= f(tuning["autoChargeLowSpeed"])
    )


def apply_velocity_drag(v: Vehicle, force: V3, torque: V3, full3d: bool) -> None:
    body, r, tuning = v.body, v.runtime, v.tuning
    air = f(tuning["airFriction"])
    linear = V3()
    angular = V3()
    scaled = V3()
    set_scaled(scaled, body.linear_velocity, air)
    subtract3(linear, scaled)
    set_scaled(scaled, body.angular_velocity, air)
    subtract3(angular, scaled)
    if full3d or v.wheels.grounded:
        tag = v.wheels.surface or ""
        road_factor = f(1)
        if len(tag) == 5 and tag[:2] == "DF" and tag[3] == ".":
            road_factor = f(f(ord(tag[2]) - 48) + f(f(ord(tag[4]) - 48) * f(0.1)))
        set_scaled(scaled, body.linear_velocity, flength(body.linear_velocity))
        scale3(scaled, f(r.liveDragFactor))
        scale3(scaled, f(r.dragScale))
        scale3(scaled, f(r.catchupDragScale))
        scale3(scaled, road_factor)
        subtract3(linear, scaled)
    add3(force, linear)
    add3(torque, angular)


def integrate_velocity(v: Vehicle, seconds: float, force: V3, torque: V3, extra: V3) -> None:
    body, tuning = v.body, v.tuning
    add3(force, extra)
    if not all(map(math.isfinite, (force.x, force.y, force.z))):
        clear3(body.linear_velocity)
    mass = f(tuning["mass"])
    body.linear_velocity.x = f(body.linear_velocity.x + f(f(force.x / mass) * seconds))
    body.linear_velocity.y = f(body.linear_velocity.y + f(f(force.y / mass) * seconds))
    body.linear_velocity.z = f(body.linear_velocity.z + f(f(force.z / mass) * seconds))
    inverse = f(f(12) / mass)
    w = body.angular_velocity
    inertia = V3(f(inverse * w.x), f(inverse * w.y), f(inverse * w.z))
    gyro = V3()
    cross_into(gyro, w, inertia)
    change = V3(f(torque.x - gyro.x), f(torque.y - gyro.y), f(torque.z - gyro.z))
    change = V3(f(inverse * change.x), f(inverse * change.y), f(inverse * change.z))
    scale3(change, seconds)
    add3(body.angular_velocity, change)


def update_instant_acceleration_charge(v: Vehicle, seconds: float) -> None:
    r, tuning = v.runtime, v.tuning
    capacity = f(tuning["instAccelGaugeLength"])
    if not (capacity > 0):
        return
    if r.instantAccelerationActive:
        r.instantGauge = f(max(0.0, f(r.instantGauge - f(f(1e3) * seconds))))
        if not (r.instantGauge > 0):
            r.instantAccelerationActive = False
        return
    if not (f(r.cachedDisplaySpeedKmh) >= f(tuning["autoChargeLowSpeed"])):
        return
    rate = tuning["chargeInstAccelGaugeByGrip"] if r.physicsState == 0 else tuning["chargeInstAccelGaugeByBoost"]
    if r.physicsState != 0 and r.chargerEnabled and r.chargerActive:
        rate = rate + tuning["chargeInstAccelGaugeByBoostAdded"]
    charge = f(f(f(rate) * seconds) * capacity)
    r.instantGauge = f(min(capacity, f(r.instantGauge + charge)))


def accumulate_drift_gauge(v: Vehicle, seconds: float, full3d: bool) -> None:
    r, tuning = v.runtime, v.tuning
    if v.item_mode or (not v.wheels.grounded and not full3d) or (not r.driftGaugeWindow) or r.localForwardSpeed < 0:
        return
    if tuning["driftMaxGauge"] == 1:
        r.pendingGauge = 1.0
        return
    charge = f(f(r.localRightSpeed * r.localRightSpeed) * seconds)
    if full3d:
        charge = f(charge * f(2))
    r.driftGaugeElapsed = f(r.driftGaugeElapsed + seconds)
    elapsed = r.driftGaugeElapsed
    if elapsed < 0.2:
        weighted = f(3 * charge)
    elif elapsed < 0.5:
        weighted = f(1.5 * charge)
    else:
        weighted = f(charge / f(2 * elapsed))
    if r.chargerEnabled and r.chargerActive:
        weighted = f(weighted * tuning["driftGaugeFactor"])
    r.pendingGauge = f(r.pendingGauge + weighted)


def accumulate_speed_gauge(v: Vehicle, seconds: float, full3d: bool) -> None:
    r, tuning = v.runtime, v.tuning
    if not r.tachometerIncGauge or v.item_mode:
        return
    r.driftGaugeElapsed = f(r.driftGaugeElapsed + seconds)
    rate = f(tuning["chargeBoostBySpeed"])
    if r.chargerEnabled and r.chargerActive:
        rate = f(rate + f(tuning["chargeBoostBySpeedAdded"]))
    gain = f(seconds * rate)
    if full3d:
        gain = f(gain * f(2))
    updated = f(r.committedGauge + gain)
    cap = f(max(f(tuning["driftMaxGauge"]), f(1)))
    r.committedGauge = cap if updated >= cap else updated


def advance_reset_gauge_refill(v: Vehicle, seconds: float, now_ms: float) -> None:
    r, tuning = v.runtime, v.tuning
    cooldown = int(tuning["wallCollGaugeCooldownTime"]) & 0xFFFFFFFF
    if cooldown == 0 or not (r.resetRefillRemaining > 0):
        return
    now = int(now_ms) & 0xFFFFFFFF
    anchor = int(r.resetRefillAnchorMs) & 0xFFFFFFFF
    if not (now < (anchor + cooldown) & 0xFFFFFFFF):
        r.resetRefillRemaining = 0.0
        r.resetRefillInitial = 0.0
        return
    capacity = f(max(tuning["driftMaxGauge"], 1))
    if not (now < (anchor + 500) & 0xFFFFFFFF):
        amount = f(r.resetRefillRemaining * capacity)
        r.resetRefillRemaining = 0.0
        r.resetRefillInitial = 0.0
    else:
        fraction = f(f(r.resetRefillInitial * seconds) * f(2))
        remaining = r.resetRefillRemaining
        if fraction < remaining:
            amount = f(fraction * capacity)
            r.resetRefillRemaining = f(remaining - fraction)
        else:
            amount = f(remaining * capacity)
            r.resetRefillRemaining = 0.0
            r.resetRefillInitial = 0.0
    r.committedGauge = f(min(capacity, f(r.committedGauge + amount)))


def _quaternion_from_matrix(m: list) -> dict:
    first, second, third = m
    diagonal = [first.x, second.y, third.z]
    trace = f(f(first.x + second.y) + third.z)
    if trace > 0:
        root = f(math.sqrt(f(trace + f(1))))
        reciprocal = f(f(0.5) / root)
        return {
            "w": f(root * f(0.5)),
            "x": f(f(third.y - second.z) * reciprocal),
            "y": f(f(first.z - third.x) * reciprocal),
            "z": f(f(second.x - first.y) * reciprocal),
        }
    largest = 0
    if diagonal[1] > diagonal[largest]:
        largest = 1
    if diagonal[2] > diagonal[largest]:
        largest = 2
    nxt = (largest + 1) % 3
    last = (nxt + 1) % 3
    entries = [[first.x, first.y, first.z], [second.x, second.y, second.z], [third.x, third.y, third.z]]
    root = f(math.sqrt(f(f(f(diagonal[largest] - diagonal[nxt]) - diagonal[last]) + f(1))))
    reciprocal = f(f(0.5) / root)
    imaginary = [0.0, 0.0, 0.0]
    imaginary[largest] = f(root * f(0.5))
    imaginary[nxt] = f(f(entries[nxt][largest] + entries[largest][nxt]) * reciprocal)
    imaginary[last] = f(f(entries[last][largest] + entries[largest][last]) * reciprocal)
    return {
        "w": f(f(entries[last][nxt] - entries[nxt][last]) * reciprocal),
        "x": imaginary[0],
        "y": imaginary[1],
        "z": imaginary[2],
    }


def _matrix_from_quaternion(q: dict) -> list:
    w, x, y, z = q["w"], q["x"], q["y"], q["z"]
    xx, yy, zz = f(x * x), f(y * y), f(z * z)
    xy, xz, yz = f(x * y), f(x * z), f(y * z)
    wx, wy, wz = f(w * x), f(w * y), f(w * z)
    two = f(2)
    return [
        V3(f(f(1) - f(two * f(yy + zz))), f(two * f(xy - wz)), f(two * f(xz + wy))),
        V3(f(two * f(xy + wz)), f(f(1) - f(two * f(xx + zz))), f(two * f(yz - wx))),
        V3(f(two * f(xz - wy)), f(two * f(yz + wx)), f(f(1) - f(two * f(xx + yy)))),
    ]


def _body_basis_matrix(body: Body) -> list:
    right, forward, up = body.right, body.forward, body.up
    return [
        V3(right.x, f(-forward.x), up.x),
        V3(f(-right.z), forward.z, f(-up.z)),
        V3(right.y, f(-forward.y), up.y),
    ]


def _set_body_basis(body: Body, m: list) -> None:
    body.right = V3(m[0].x, m[2].x, f(-m[1].x))
    body.forward = V3(f(-m[0].y), f(-m[2].y), m[1].y)
    body.up = V3(m[0].z, m[2].z, f(-m[1].z))


def _integrate_orientation(matrix: list, angular: V3, seconds: float) -> list:
    q = _quaternion_from_matrix(matrix)
    dw = f(0)
    dw = f(dw - f(q["x"] * angular.x))
    dw = f(dw - f(q["y"] * angular.y))
    dw = f(dw - f(q["z"] * angular.z))
    dx = f(q["w"] * angular.x)
    dx = f(dx + f(q["y"] * angular.z))
    dx = f(dx - f(q["z"] * angular.y))
    dy = f(q["w"] * angular.y)
    dy = f(dy + f(q["z"] * angular.x))
    dy = f(dy - f(q["x"] * angular.z))
    dz = f(q["w"] * angular.z)
    dz = f(dz + f(q["x"] * angular.y))
    dz = f(dz - f(q["y"] * angular.x))
    half = f(seconds * f(0.5))
    nw = f(q["w"] + f(dw * half))
    nx = f(q["x"] + f(dx * half))
    ny = f(q["y"] + f(dy * half))
    nz = f(q["z"] + f(dz * half))
    length = f(math.sqrt(f(f(f(f(nw * nw) + f(nx * nx)) + f(ny * ny)) + f(nz * nz))))
    return _matrix_from_quaternion({"w": f(nw / length), "x": f(nx / length), "y": f(ny / length), "z": f(nz / length)})


def integrate_standard_orientation(v: Vehicle, seconds: float) -> None:
    body, r = v.body, v.runtime
    body.position.x = f(body.position.x + f(body.linear_velocity.x * seconds))
    body.position.y = f(body.position.y + f(body.linear_velocity.y * seconds))
    body.position.z = f(body.position.z + f(body.linear_velocity.z * seconds))
    if v.visual_scale_mode() == 1:
        body.angular_velocity.x = 0.0
        body.angular_velocity.z = -0.0
    free = r.freeOrientationLatch or r.motionMode == 6
    original = _body_basis_matrix(body)
    route_angular = V3(body.angular_velocity.x, f(-body.angular_velocity.z), body.angular_velocity.y)
    for attempt in range(5):
        candidate = _integrate_orientation(original, route_angular, seconds)
        if free or candidate[2].z >= f(0.5) or attempt == 4:
            _set_body_basis(body, candidate)
            return
        if attempt < 3:
            body.angular_velocity.x = f(body.angular_velocity.x * f(0.1))
            body.angular_velocity.z = f(body.angular_velocity.z * f(0.1))
            route_angular = V3(body.angular_velocity.x, f(-body.angular_velocity.z), body.angular_velocity.y)
        else:
            body.angular_velocity.x = 0.0
            body.angular_velocity.z = -0.0
            route_angular = V3(body.angular_velocity.x, f(-body.angular_velocity.z), body.angular_velocity.y)


def _dot3(a: V3, b: V3) -> float:
    return f(f(f(a.x * b.x) + f(a.z * b.z)) + f(a.y * b.y))


def _copy_scaled(target: V3, source: V3, scalar: float) -> None:
    target.x = f(source.x * scalar)
    target.y = f(source.y * scalar)
    target.z = f(source.z * scalar)


def _apply_high_obstacle_angular_response(v: Vehicle, normal: V3) -> None:
    body = v.body
    up = body.up
    axis = V3(
        f(f(normal.y * up.z) - f(normal.z * up.y)),
        f(f(normal.z * up.x) - f(normal.x * up.z)),
        f(f(normal.x * up.y) - f(normal.y * up.x)),
    )
    body.angular_velocity.x = f(body.angular_velocity.x - f(_dot3(axis, body.right) * f(0.1)))
    body.angular_velocity.z = f(body.angular_velocity.z - f(_dot3(axis, body.forward) * f(0.1)))


def _apply_wall_obstacle_angular_response(v: Vehicle, normal: V3) -> None:
    body = v.body
    forward_contact = _dot3(normal, body.forward)
    right_contact = _dot3(normal, body.right)
    half_impact = abs(f(_dot3(normal, body.linear_velocity) * f(0.5)))
    impulse_scale = min(f(30), max(f(1), half_impact))   # CN client cap
    if abs(f(forward_contact * f(0.8))) <= abs(right_contact):
        yaw = f(f(forward_contact * (f(1) if right_contact <= 0 else f(-1))) * impulse_scale)
    else:
        yaw = f(f(right_contact * (f(-1) if forward_contact <= 0 else f(1))) * impulse_scale)
    impulse = V3(0.0, yaw, 0.0)
    if _dot3(impulse, body.angular_velocity) <= 1:
        add3(body.angular_velocity, impulse)


def count_result_crash(v: Vehicle) -> None:
    r = v.runtime
    if r.raceMotionLocked:
        return
    now = _u32(r.currentUpdateMs)
    if r.resultCrashAnchorMs != 4294967295 and ((now - _u32(r.resultCrashAnchorMs)) & 0xFFFFFFFF) <= 2000:
        return
    r.resultCrashCount = float((int(r.resultCrashCount) + 1) & 0xFFFFFFFF)
    r.resultCrashAnchorMs = float(now)


def preserve_drift_charge_after_collision(v: Vehicle, charger_collision: bool) -> None:
    r, tuning = v.runtime, v.tuning
    if not tuning["driftGaugeReset"]:
        return
    preserve = f(tuning["driftGaguePreservePercent"])
    if preserve == 0:
        r.driftTailLatch = False
        r.driftGaugeWindow = False
        r.driftGaugeElapsed = 0.0
    if preserve != 0:
        r.tachometerGaugePreserveMarker = r.pendingGauge > 0
    factor = f(100) if (charger_collision and r.chargerEnabled and r.chargerActive) else preserve
    r.pendingGauge = f(r.pendingGauge * factor)


def resolve_track_collision(v: Vehicle, q: QueryStream, inp: dict) -> dict:
    body, r, shape = v.body, v.runtime, v.shape
    response_hit = False
    low_hit = False
    offset = shape["rawHeight"]
    vertical = f(f(0.4) * shape["rawHeight"]) if shape["rawHeight"] > 1 else offset
    hits = q.obb()
    for hit in hits:
        normal = vec3(hit["n"])
        incident = _dot3(normal, body.linear_velocity)
        if incident >= 0:
            continue
        incoming = V3()
        _copy_scaled(incoming, normal, incident)
        lateral = V3(
            f(body.linear_velocity.x - incoming.x),
            f(body.linear_velocity.y - incoming.y),
            f(body.linear_velocity.z - incoming.z),
        )
        response_hit = True
        r.steeringEnvelope = 0.0
        if normal.y > f(0.65) or r.mrContact or r.hwContact:
            rebound = f(f(0.699999988079071) * abs(_dot3(body.forward, normal)))
            scaled = V3()
            _copy_scaled(scaled, incoming, rebound)
            body.linear_velocity = V3(f(lateral.x - scaled.x), f(lateral.y - scaled.y), f(lateral.z - scaled.z))
            r.collisionResponseMagnitudeB6C = flength(incoming)
            _apply_high_obstacle_angular_response(v, normal)
            continue
        low_hit = True
        count_result_crash(v)
        preserve_drift_charge_after_collision(v, True)
        impact = flength(incoming)
        if impact > f(10):
            r.strongLateralCollision = True
        r.collisionMotionHit = True
        r.collisionMotionStrength = max(r.collisionMotionStrength, impact)
        r.collisionAudioStrength = max(r.collisionAudioStrength, impact)
        slide_speed = flength(lateral)
        lateral_recoil = min(f(f(1.5) * impact), f(f(0.6000000238418579) * slide_speed))
        slide = V3(0.0, 0.0, 0.0)
        if slide_speed > 0:
            slide = V3(f(lateral.x / slide_speed), f(lateral.y / slide_speed), f(lateral.z / slide_speed))
        recoil = V3()
        a = V3()
        _copy_scaled(a, incoming, f(-1.5))
        b = V3()
        _copy_scaled(b, slide, lateral_recoil)
        _sub_into(recoil, a, b)
        recoil.y = 0.0
        speed_sq = _dot3(body.linear_velocity, body.linear_velocity)
        if speed_sq < f(100) and not r.activeDrift and v.wheels.grounded and inp["forward"] == 1 and inp["rawSteer"] in (1, -1):
            backward = V3(f(-body.forward.x), f(-body.forward.y), f(-body.forward.z))
            backward_length = flength(backward)
            backward_direction = V3(f(backward.x / backward_length), f(backward.y / backward_length), f(backward.z / backward_length))
            alignment = _dot3(normal, backward_direction)
            right_scaled = V3()
            _copy_scaled(right_scaled, body.right, inp["rawSteer"])
            if _dot3(normal, right_scaled) >= 0:
                turn_amplifier = f(f(alignment * alignment) * alignment)
            else:
                alignment = f(2 - alignment)
                turn_amplifier = max(alignment, f(1.5))
            steering_scale = f(f(f(3) * alignment) + f(1))
            incoming_direction = V3(f(incoming.x / impact), f(incoming.y / impact), f(incoming.z / impact))
            a = V3()
            _copy_scaled(a, incoming_direction, steering_scale)
            subtract3(recoil, a)
            steer = inp["rawSteer"] * (-1 if inp["steeringInverted"] else 1)
            b = V3()
            _copy_scaled(b, body.right, steering_scale)
            _copy_scaled(b, b, steer)
            add3(recoil, b)
            body.angular_velocity.y = f(body.angular_velocity.y + f(f(f(f(f(6) * turn_amplifier) + f(2)) * steer)))
            r.steeringCollisionAudioGain = f(f(max(alignment, f(1)) * f(0.30000001192092896)) + f(0.10000000149011612))
        add3(body.linear_velocity, recoil)
        _apply_wall_obstacle_angular_response(v, normal)
    return {"responseHit": response_hit, "lowHit": low_hit}


def apply_supplemental_wheel_recovery(v: Vehicle, q: QueryStream) -> None:
    if not v.wheels.grounded:
        return
    contacts = sum(1 for h in v.wheels.hit if h)
    if contacts == 0 or contacts == 4:
        return
    body, shape = v.body, v.shape
    for wheel in range(4):
        if v.wheels.hit[wheel]:
            continue
        width_sign, length_sign = WHEEL_CORNERS[wheel]
        origin = V3(body.position.x, body.position.y, body.position.z)
        offset = V3()
        _copy_scaled(offset, body.right, shape["rawHalfWidth"])
        scale3(offset, width_sign)
        scale3(offset, WIDTH_INSET)
        add3(origin, offset)
        _copy_scaled(offset, body.forward, shape["rawHalfLength"])
        scale3(offset, length_sign)
        scale3(offset, WIDTH_INSET)
        add3(origin, offset)
        _copy_scaled(offset, body.up, ORIGIN_LIFT)
        add3(origin, offset)
        origin.y = f(origin.y + f(1))
        recovery_ray = V3(0.0, f(-2), -0.0)
        if q.ray(origin, recovery_ray, False):
            contacts += 1
    if contacts == 4:
        body.linear_velocity.y = f(body.linear_velocity.y + RESTORED_VERTICAL_SPEED)


def apply_slip_alignment(v: Vehicle) -> None:
    r, wheels, body = v.runtime, v.wheels, v.body
    if r.forwardOneShot and wheels.surface == "slip" and r.driftLifecycleB44 > 0:
        right = body.right
        normal = wheels.average_normal
        right_x, right_y, right_z = right.x, f(-right.z), right.y
        normal_x, normal_y, normal_z = normal.x, f(-normal.z), normal.y
        tangent = V3(
            f(f(right_y * normal_z) - f(right_z * normal_y)),
            f(f(right_x * normal_y) - f(right_y * normal_x)),
            f(-f(f(right_z * normal_x) - f(right_x * normal_z))),
        )
        magnitude = flength(body.linear_velocity)
        for axis in ("x", "y", "z"):
            setattr(tangent, axis, f(getattr(tangent, axis) * magnitude))
            setattr(tangent, axis, f(getattr(tangent, axis) * f(0.5)))
            setattr(body.linear_velocity, axis, f(getattr(body.linear_velocity, axis) * f(0.5)))
            setattr(body.linear_velocity, axis, f(getattr(body.linear_velocity, axis) + getattr(tangent, axis)))
    r.forwardOneShot = False


def apply_airborne(v: Vehicle, force: V3, torque: V3) -> None:
    r, body = v.runtime, v.body
    mass = f(v.tuning["mass"])
    for axis in ("x", "y", "z"):
        gravity = f(getattr(r.gravity, axis) * mass)
        setattr(force, axis, f(getattr(force, axis) + f(gravity / r.gravityDivisor)))
    spin = V3()
    set_scaled(spin, body.angular_velocity, f(30))
    subtract3(torque, spin)
    if not r.freeOrientationLatch and r.motionMode != 6:
        return
    up_y = f(body.up.y)
    if up_y < f(0.5):
        correction = f(f(f(1) - up_y) * (f(90) if body.right.y > 0 else f(-90)))
        torque.z = f(torque.z - correction)
    forward_y = f(body.forward.y)
    if forward_y > f(0.5):
        torque.x = f(torque.x + f(f(forward_y + f(1)) * f(90)))
    elif forward_y < f(-0.5):
        torque.x = f(torque.x - f(f(f(1) - forward_y) * f(90)))


def apply_reset_surface_request(v: Vehicle) -> None:
    if v.wheels.surface == "리셋":
        v.runtime.railResetRequest = True


def update_primary_reset_timers(v: Vehicle, collision: dict, seconds: float) -> None:
    r = v.runtime
    r.automaticResetLowCollisionTime = _advance_reset_timer(
        v, r.automaticResetLowCollisionTime, (not collision["responseHit"]) or (not collision["lowHit"]), seconds, f(1))
    r.automaticResetHighCollisionTime = _advance_reset_timer(
        v, r.automaticResetHighCollisionTime, (not collision["responseHit"]) or collision["lowHit"], seconds, f(1))


def update_obstacle_reset_timer(v: Vehicle, collided: bool, seconds: float) -> None:
    r = v.runtime
    r.automaticResetObstacleTime = _advance_reset_timer(v, r.automaticResetObstacleTime, not collided, seconds, f(0.4))


def _advance_reset_timer(v: Vehicle, elapsed: float, interrupted: bool, seconds: float, threshold: float) -> float:
    if interrupted:
        return 0.0
    nxt = f(elapsed + seconds)
    if nxt > threshold:
        v.runtime.automaticResetRequest = True
    return nxt


def _u32(x: float) -> int:
    return int(x) & 0xFFFFFFFF


def begin_wall_gauge_window(v: Vehicle) -> None:
    r, tuning = v.runtime, v.tuning
    cooldown = _u32(tuning["wallCollGaugeCooldownTime"])
    capacity = f(max(f(tuning["driftMaxGauge"]), f(1)))
    speed = f(r.cachedDisplaySpeedKmh)
    minimum = f(tuning["wallCollGaugeMinVelBound"])
    crash = not (math.isnan(speed) or math.isnan(minimum)) and speed >= minimum
    if cooldown == 0 or not crash or capacity == f(1) or r.wallCollisionAnchorMs != 0:
        return
    now = _u32(r.currentUpdateMs)
    if now <= (_u32(r.resetRefillAnchorMs) + cooldown) & 0xFFFFFFFF:
        return
    r.resetRefillAnchorMs = 0.0
    r.wallCollisionAnchorMs = float(now)


def begin_instant_wall_charge_window(v: Vehicle, now_ms: float) -> None:
    r, tuning = v.runtime, v.tuning
    cooldown = _u32(tuning["instAccelGaugeCooldownTime"])
    if cooldown == 0 or not (tuning["instAccelGaugeLength"] > 0):
        return
    if not (f(r.cachedDisplaySpeedKmh) >= f(tuning["instAccelGaugeMinVelBound"])):
        return
    if r.instantWallCollisionAnchorMs != 0:
        return
    now = _u32(now_ms)
    if now <= (_u32(r.instantWallCooldownAnchorMs) + cooldown) & 0xFFFFFFFF:
        return
    r.instantWallCooldownAnchorMs = 0.0
    r.instantWallCollisionAnchorMs = float(now)


def update_collision_gauge_owners(v: Vehicle, contact_hit: bool) -> None:
    if not v.runtime.collisionMotionHit and not contact_hit:
        return
    begin_wall_gauge_window(v)
    begin_instant_wall_charge_window(v, v.runtime.currentUpdateMs)


def substep(v: Vehicle, seconds: float, inp: dict, queries) -> None:
    q = queries if isinstance(queries, QueryStream) else QueryStream(queries)
    r = v.runtime
    seconds = f(seconds)
    full3d = r.motionMode in (2, 3)
    update_state_timer_seconds(v, seconds)
    update_drift_windows(v, seconds)
    scan_special_road(v, q)
    force = V3()
    torque = V3()
    rebuild_body_state(v, force, torque)
    probe_wheels(v, q, full3d)
    if r.motionMode == 0 and v.wheels.rail:
        r.motionMode = 1
        r.railCaptureDelay = f(0.009999999776482582)
    apply_reset_surface_request(v)
    if v.wheels.grounded or r.mrContact or r.hwContact:
        if not full3d:
            if r.hwContact and not v.wheels.grounded:
                normal = r.special_normal
                hover = V3(f(normal.x * f(-10)), f(normal.y * f(-10)), f(normal.z * f(-10)))
                for factor in (r.liveForwardAccel, r.driveScale, f(1.5)):
                    hover.x = f(hover.x * factor)
                    hover.y = f(hover.y * factor)
                    hover.z = f(hover.z * factor)
                add3(force, hover)
            apply_suspension(v, seconds, force, torque)
            if not r.driveSteeringSuppressed:
                apply_longitudinal(v, seconds, inp, force)
            if r.delayedDriftRequest:
                r.delayedDriftRequest = False
                if r.driftDecay <= 0:
                    r.activeDrift = True
                    r.triggerPhase = True
                    r.driftTailLatch = r.localForwardSpeed > 0
            if not r.driveSteeringSuppressed:
                apply_steering_and_tires(v, seconds, inp, force, torque)
        apply_road_consumers(v, seconds, force)
        apply_booster_charge_surface(v)
    elif not full3d:
        apply_airborne(v, force, torque)
        r.activeDrift = False
        r.oneSubstepDrift = False
        r.triggerPhase = False
        r.steeringEnvelope = 0.0
    update_speed_charge_eligibility(v, full3d)
    apply_velocity_drag(v, force, torque, full3d)
    integrate_velocity(v, seconds, force, torque, r.integration_extra_force)
    update_instant_acceleration_charge(v, seconds)
    accumulate_drift_gauge(v, seconds, full3d)
    accumulate_speed_gauge(v, seconds, full3d)
    advance_reset_gauge_refill(v, seconds, r.currentUpdateMs)
    if not full3d:
        add3(v.body.linear_velocity, v.wheels.surface_velocity)
        collision = resolve_track_collision(v, q, inp)
        update_primary_reset_timers(v, collision, seconds)
        update_obstacle_reset_timer(v, False, seconds)
        apply_supplemental_wheel_recovery(v, q)
        apply_slip_alignment(v)
        integrate_standard_orientation(v, seconds)
        update_collision_gauge_owners(v, False)
        subtract3(v.body.linear_velocity, v.wheels.surface_velocity)
    drifting = r.activeDrift or r.driftDecay > 0 or r.oneSubstepDrift
    v.state["drifting"] = drifting
    v.state["driftTime"] = f(v.state.get("driftTime", 0.0) + seconds) if drifting else 0.0
    if not drifting:
        v.state["driftDirection"] = 0
    if isinstance(queries, list) and not q.at == len(queries):
        raise RuntimeError(f"query stream not exhausted: {q.at}/{len(queries)}")


# ---------------------------------------------------------------------------
# Frame-level update: advanceVehicleFrame + the per-frame settle functions.
# ---------------------------------------------------------------------------


def _num_add(left: float, right: float) -> float:
    if math.isnan(right):
        return f(right)
    if math.isnan(left):
        return f(left)
    return f(left + right)


def _num_mul(left: float, right: float) -> float:
    if math.isnan(right):
        return f(right)
    if math.isnan(left):
        return f(left)
    return f(left * right)


# ---------------------------------------------------------------------------
# Page input layer: DrivingInputAccumulator + handleVehicleDrivingCommand.
# The environment dispatches key edges once per 16 ms frame, before the frame.
# ---------------------------------------------------------------------------


FORWARD, REVERSE, STEER_LEFT, STEER_RIGHT, DRIFT, USE_ITEM, GAUGE_STATE = 2, 3, 0, 1, 4, 5, 8
KEY_ORDER = (
    ("up", FORWARD),
    ("down", REVERSE),
    ("left", STEER_LEFT),
    ("right", STEER_RIGHT),
    ("drift", DRIFT),
    ("boost", USE_ITEM),
    ("exceed", GAUGE_STATE),
)


def _set_action_bits(word: int, on_bit: int, off_bit: int, enabled: bool) -> int:
    return (word & ~off_bit | on_bit) if enabled else (word & ~on_bit | off_bit)


class DrivingInput:
    def __init__(self):
        self.left_held = False
        self.right_held = False
        self.raw_drift_held = False
        self.derived_drift_held = False
        self.drift_started_this_hold = False
        self.forward_source = 0
        self.reverse_source = 0
        self.raw_steer = 0
        self.swap_forward_reverse = False
        self.invert_steering = False
        self.action_marker_word = 0
        self.forward_batch_gate = False
        self.forward_batch_down = False
        self.drift_press_count = 0
        self.drift_release_marker = False

    def snapshot(self) -> dict:
        return {
            "forward": self.reverse_source if self.swap_forward_reverse else self.forward_source,
            "reverse": self.forward_source if self.swap_forward_reverse else self.reverse_source,
            "steer": self.raw_steer * (-1 if self.invert_steering else 1),
            "rawSteer": self.raw_steer,
            "steeringInverted": self.invert_steering,
            "rawDriftHeld": self.raw_drift_held,
            "derivedDriftHeld": self.derived_drift_held,
            "actionMarkerWord": self.action_marker_word,
        }

    def dispatch(self, events: list, report) -> None:
        for action, down in events:
            if action == FORWARD:
                self.forward_batch_down = down
                if self.forward_batch_gate:
                    if down:
                        self.forward_batch_gate = False
                    else:
                        self.forward_batch_down = True
                    break
            self.dispatch_one(action, down, report)

    def dispatch_one(self, action: int, down: bool, report) -> None:
        if action == STEER_LEFT:
            if down:
                self.set_raw_steer(1)
                self.left_held = True
            else:
                self.left_held = False
                self.set_raw_steer(-1 if self.right_held else 0)
            self.update_drift_chord(down, report)
        elif action == STEER_RIGHT:
            if down:
                self.set_raw_steer(-1)
                self.right_held = True
            else:
                self.right_held = False
                self.set_raw_steer(1 if self.left_held else 0)
            self.update_drift_chord(down, report)
        elif action == FORWARD:
            self.forward_source = 1 if down else 0
            self.action_marker_word = _set_action_bits(self.action_marker_word, 1, 2, down)
            report({"kind": "forward-down" if down else "forward-up"})
        elif action == REVERSE:
            self.reverse_source = 1 if down else 0
            self.action_marker_word = _set_action_bits(self.action_marker_word, 4, 8, down)
            report({"kind": "reverse-down" if down else "reverse-up"})
        elif action == DRIFT:
            self.raw_drift_held = down
            if down:
                self.drift_press_count = (self.drift_press_count + 1) & 0xFFFF
                self.drift_release_marker = False
            else:
                self.drift_release_marker = True
                self.drift_started_this_hold = False
            self.update_drift_chord(down, report)
        elif action == USE_ITEM:
            if down:
                report({"kind": "use-item-or-booster"})
        elif action == GAUGE_STATE:
            if down:
                report({"kind": "instant-acceleration"})

    def update_drift_chord(self, pressed: bool, report) -> None:
        if pressed:
            if not self.raw_drift_held or self.raw_steer == 0 or self.drift_started_this_hold:
                return
            self.drift_started_this_hold = True
            self.derived_drift_held = True
            report({"kind": "drift-start", "direction": 1 if self.raw_steer > 0 else -1})
            return
        self.derived_drift_held = self.raw_drift_held
        report({"kind": "drift-stop", "active": self.raw_drift_held})

    def set_raw_steer(self, direction: int) -> None:
        self.raw_steer = direction
        if direction > 0:
            self.action_marker_word = _set_action_bits(self.action_marker_word, 16, 32, True)
            self.action_marker_word = _set_action_bits(self.action_marker_word, 64, 128, False)
        elif direction < 0:
            self.action_marker_word = _set_action_bits(self.action_marker_word, 64, 128, True)
            self.action_marker_word = _set_action_bits(self.action_marker_word, 16, 32, False)
        else:
            self.action_marker_word = _set_action_bits(self.action_marker_word, 16, 32, False)
            self.action_marker_word = _set_action_bits(self.action_marker_word, 64, 128, False)


def decode_action(action: int) -> tuple:
    if action >= 72:
        chord = action - 72
        return (3, chord % 3, (chord // 3) % 2, (chord // 6) % 2, (chord // 12) % 2)
    return (action % 3, (action // 3) % 3, (action // 9) % 2, (action // 18) % 2, (action // 36) % 2)


def keys_for(action: int) -> dict:
    steer, accel, drift, boost, exceed = decode_action(action)
    return {
        "left": steer == 1 or steer == 3,
        "right": steer == 2 or steer == 3,
        "up": accel == 1,
        "down": accel == 2,
        "drift": drift == 1,
        "boost": boost == 1,
        "exceed": exceed == 1,
    }


def stop_drift(v: Vehicle) -> None:
    r = v.runtime
    if v.wheels.surface == "dirt" and r.activeDrift and r.roadTransient <= 0:
        speed_fraction = f(r.bodySpeed / f(120))
        r.roadTransient = f(f(10) * f(speed_fraction * speed_fraction))
    r.activeDrift = False
    r.delayedDriftRequest = False


def start_drift_instant_boost(v: Vehicle) -> None:
    r = v.runtime
    r.driftLifecycleB50 = 0.0
    tick = v.tuning.get("driftBoostTick")
    r.driftLifecycleB44 = f(f(tick) / f(1000)) if tick else f(0.5)
    r.physicsState = 2.0
    r.stateRemainingMs = 0.0
    v.state["boostTime"] = 0.0


def start_normal_booster(v: Vehicle, inp: dict) -> bool:
    r = v.runtime
    if v.item_mode:
        return False
    if (r.physicsState != 0 and r.physicsState != 18) or inp.get("forward", 0) <= 0:
        return False
    slots = r.speed_slots
    if not slots or r.speed_slot_disabled[0]:
        return False
    team_boost = slots[0] == 14 and v.team_booster
    if slots[0] != 6 and not team_boost:
        return False
    slots.pop(0)
    slots.append(-1)
    r.speed_slot_disabled.pop(0)
    r.speed_slot_disabled.append(False)
    v.state["nitro"] = sum(1 for s in slots if s in (6, 14))
    duration = max(0, int(v.tuning["teamBoosterTime"] if team_boost else v.tuning["normalBoosterTime"]))
    r.tachometer_normal_booster_duration = duration
    r.physicsState = 4.0 if team_boost else 3.0
    r.dualActiveSpeedLocked = False
    r.stateRemainingMs = float(duration)
    v.state["boostTime"] = duration * 1e-3
    if not r.raceMotionLocked:
        r.resultBoosterCount = float((int(r.resultBoosterCount) + 1) & 0xFFFFFFFF)
        r.chargerBoosterUses = r.chargerBoosterUses + 1
        if r.chargerEnabled and not r.chargerActive:
            r.chargerPendingUses = r.chargerPendingUses + 1
        uses = _u32(v.tuning["chargerSystemBoosterUseCount"])
        if (r.chargerEnabled and uses != 0 and r.chargerBoosterUses != 0
                and int(r.chargerBoosterUses / uses) > r.chargerActivations
                and not (r.chargerExpiryMs > r.currentUpdateMs) and not r.chargerActive
                and r.chargerPendingUses == uses):
            r.chargerActive = True
            r.chargerActivations = r.chargerActivations + 1
            r.chargerPendingUses = 0.0
            duration_ms = int(max(1, f(f(v.tuning["chargerSystemUseTime"]) * r.chargerDurationScale)))
            r.chargerExpiryMs = float((int(r.currentUpdateMs) + duration_ms) & 0xFFFFFFFF)
    return True


def arm_dual_booster(v: Vehicle) -> None:
    if v.runtime.physicsState not in (3, 4):
        return
    if _refresh_dual_booster_ready(v) is not None:
        v.runtime.dualBoosterState = 6.0


def handle_driving_command(v: Vehicle, effect: dict, inp: dict) -> None:
    kind = effect["kind"]
    r = v.runtime
    grip = bool(v.speed_race_mode and v.speed_race_mode.get("kind") == "grip")
    if kind == "drift-start":
        if grip:
            return
        if r.driftDecay <= 0:
            r.activeDrift = True
            r.triggerPhase = True
            r.driftTailLatch = r.localForwardSpeed > 0
            if not r.contactWorking:
                r.delayedDriftRequest = True
        v.state["driftDirection"] = effect["direction"]
    elif kind == "drift-stop":
        if grip:
            return
        stop_drift(v)
    elif kind == "use-item-or-booster":
        if v.item_mode:
            return
        start_normal_booster(v, inp)
        arm_dual_booster(v)
    elif kind == "instant-acceleration":
        if v.tuning["instAccelGaugeLength"] > 0 and r.instantGauge >= v.tuning["instAccelGaugeMinUsable"]:
            r.instantAccelerationActive = True
    elif kind == "forward-down":
        r.forwardOneShot = True
        if r.driftLifecycleB50 > 0 and not grip:
            start_drift_instant_boost(v)
    elif kind == "forward-up":
        if r.physicsState < 13 or r.physicsState > 16:
            r.physicsState = 0.0
            r.stateRemainingMs = 0.0
            v.state["boostTime"] = 0.0


class PageInput:
    """KartEnv.applyKeys: edge-triggered dispatch on top of DrivingInput."""

    def __init__(self):
        self.acc = DrivingInput()
        self.held = {name: False for name, _ in KEY_ORDER}

    def seed(self, snapshot: dict, keys: dict) -> None:
        """Adopt an accumulator state that the JS side already reached."""
        acc = self.acc
        acc.forward_source = snapshot["forward"]
        acc.reverse_source = snapshot["reverse"]
        acc.raw_steer = snapshot["rawSteer"]
        acc.raw_drift_held = bool(snapshot["rawDriftHeld"])
        acc.derived_drift_held = bool(snapshot["derivedDriftHeld"])
        acc.drift_started_this_hold = acc.derived_drift_held
        acc.action_marker_word = snapshot["actionMarkerWord"]
        acc.left_held = snapshot["rawSteer"] > 0
        acc.right_held = snapshot["rawSteer"] < 0
        self.held = {name: bool(keys.get(name)) for name, _ in KEY_ORDER}

    def apply_keys(self, v: Vehicle, keys: dict) -> None:
        events = []
        for name, action in KEY_ORDER:
            want = bool(keys.get(name))
            if want != self.held[name]:
                events.append((action, want))
                self.held[name] = want
        if events:
            snapshot = self.acc.snapshot()
            self.acc.dispatch(events, lambda effect: handle_driving_command(v, effect, snapshot))


def apply_jump_surface_tuning(v: Vehicle) -> None:
    if not v.wheels.grounded or v.wheels.surface != "점프":
        return
    v.runtime.liveForwardAccel = f(6000)
    v.runtime.liveDragFactor = f(0.5)


def update_event_gravity(v: Vehicle, now_ms: float) -> None:
    r = v.runtime
    now = _u32(now_ms)
    if r.gravityDivisor != 1 and r.gravityAnchorMs == 0:
        r.gravityAnchorMs = float(now)
        return
    if _u32(now - _u32(r.gravityAnchorMs)) <= 1000 or r.gravityDivisor == 1 or not v.wheels.grounded:
        return
    r.gravityDivisor = 1
    r.gravityAnchorMs = 0.0


def advance_obstacle_suppression(v: Vehicle, elapsed_ms: float) -> None:
    r = v.runtime
    if r.obstacleSuppressionRemainingMs <= 0:
        return
    r.obstacleSuppressionRemainingMs = max(
        0.0,
        r.obstacleSuppressionRemainingMs - max(0.0, float(math.trunc(elapsed_ms))),
    )
    if r.obstacleSuppressionRemainingMs != 0:
        return
    if not r.raceMotionLocked:
        r.pressProtected1C0 = False
    r.pressState = 0.0
    r.obstacleSuppressionLatch = False
    if v.visual_scale_mode() != 0:
        r.visualScaleRestorePending = True


def settle_instant_wall_charge(v: Vehicle, now_ms: float) -> None:
    r = v.runtime
    cooldown = _u32(v.tuning["instAccelGaugeCooldownTime"])
    capacity = f(v.tuning["instAccelGaugeLength"])
    if cooldown == 0 or not capacity > 0:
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
    if f(r.instantWallPreSpeedKmh - r.cachedDisplaySpeedKmh) < v.tuning["instAccelGaugeMinVelLoss"]:
        r.instantWallCooldownAnchorMs = 0.0
        return
    rate = v.tuning["chargeInstAccelGaugeByWall"]
    charge = f(f(rate) * capacity)
    r.instantGauge = f(min(capacity, f(r.instantGauge + charge)))


def cache_display_speed(v: Vehicle) -> None:
    vel = v.body.linear_velocity
    squared = _num_add(_num_add(_num_mul(vel.x, vel.x), _num_mul(vel.z, vel.z)), _num_mul(vel.y, vel.y))
    speed = f(math.sqrt(f(squared)))
    v.runtime.cachedDisplaySpeedKmh = f(speed * f(3.5999999046325684))


def expire_charger(v: Vehicle, now_ms: float) -> None:
    r = v.runtime
    if r.chargerExpiryMs == 0 or not r.chargerActive or not r.chargerEnabled or now_ms <= r.chargerExpiryMs:
        return
    r.chargerActive = False
    r.chargerExpiryMs = 0.0
    r.chargerPendingUses = 0.0


def _clear_dual_booster_ready(v: Vehicle, state: float) -> None:
    v.runtime.dualBoosterState = state
    if v.runtime.dualBoosterMode == 1:
        v.runtime.dualBoosterMode = 0.0


def _classify_dual_booster_ready(v: Vehicle, elapsed: float, minimum: float, maximum: float) -> float:
    if elapsed > maximum + 50:
        return 3.0
    if elapsed < minimum:
        return 2.0
    if f(v.tuning["dualTransLowSpeed"]) > v.runtime.cachedDisplaySpeedKmh:
        return 4.0
    if v.runtime.dualBoosterState == 6:
        return 6.0
    return 7.0 if v.dual_boost_auto else 8.0


def _refresh_dual_booster_ready(v: Vehicle):
    r = v.runtime
    if not v.tuning["dualBoosterEnabled"] or v.item_mode:
        r.dualReadyRemainingMs = 0.0
        return None
    if r.dualActiveSpeedLocked and r.physicsState in (3, 4):
        r.dualBoosterState = 4.0
        r.dualBoosterMode = 0.0
        r.dualReadyRemainingMs = 0.0
        return None
    team_boost = r.physicsState == 4
    if r.physicsState != 3 and not team_boost:
        r.dualReadyRemainingMs = 0.0
        _clear_dual_booster_ready(v, 0.0 if r.physicsState == 0 else 1.0)
        return None
    duration = max(0.0, float(math.trunc(v.tuning["teamBoosterTime"] if team_boost else v.tuning["normalBoosterTime"])))
    elapsed = duration - r.stateRemainingMs
    tick = f(f(duration) / f(100))
    minimum = float(math.trunc(f(tick * f(v.tuning["dualBoosterTickMin"]))))
    maximum = float(math.trunc(f(tick * f(v.tuning["dualBoosterTickMax"]))))
    r.dualBoosterState = _classify_dual_booster_ready(v, elapsed, minimum, maximum)
    if r.dualBoosterState < 6:
        r.dualReadyRemainingMs = 0.0
        _clear_dual_booster_ready(v, r.dualBoosterState)
        return None
    r.dualBoosterMode = 1.0
    r.dualReadyRemainingMs = max(0.0, maximum - elapsed)
    return maximum - elapsed


def update_dual_booster(v: Vehicle) -> None:
    r = v.runtime
    r.animationInput = {
        "physicsState": r.physicsState,
        "displaySpeedKmh": r.cachedDisplaySpeedKmh,
        "dualMode": r.dualBoosterMode,
        "dualBoosterState": r.dualBoosterState,
        "dualReadyRemainingMs": _refresh_dual_booster_ready(v),
    }
    if r.physicsState == 10:
        if f(v.tuning["dualTransLowSpeed"]) > r.cachedDisplaySpeedKmh:
            r.physicsState = 4.0 if r.dualBoosterTeam else 3.0
            r.dualBoosterState = 4.0
            r.dualBoosterMode = 0.0
            r.dualReadyRemainingMs = 0.0
            r.dualActiveSpeedLocked = True
            return
        r.dualBoosterMode = 3.0
        r.dualReadyRemainingMs = 0.0
        return
    remaining = r.animationInput["dualReadyRemainingMs"]
    if remaining is not None:
        if v.dual_boost_auto_arm:
            r.dualBoosterState = 6.0
        if r.dualBoosterState == 6 and remaining <= 0:
            r.dualBoosterTeam = r.physicsState == 4
            r.physicsState = 10.0
            r.dualBoosterState = 5.0
            r.dualBoosterMode = 3.0
            r.dualReadyRemainingMs = 0.0


def update_team_gauge(v: Vehicle, now_ms: float) -> None:
    r = v.runtime
    grip_race = bool(v.speed_race_mode and v.speed_race_mode.get("kind") == "grip")
    if v.item_mode or not v.team_booster:
        return
    charge = r.teamGaugeCharge
    if charge > 0 and not grip_race:
        target = min(1.0, f(f(charge / f(8000)) + r.teamGaugeValue))
        r.team_gauge_queue.append(target)
        r.teamGaugeCharge = 0.0
    queue = r.team_gauge_queue
    if not queue:
        return
    if r.teamGaugeTickMs < 0:
        r.teamGaugeTickMs = float(now_ms)
        return
    increment = f(f(f(now_ms - r.teamGaugeTickMs) / 1000) * f(0.1))
    target = queue[0]
    nxt = f(r.teamGaugeValue + increment)
    if target >= nxt:
        r.teamGaugeValue = nxt
        return
    r.teamGaugeValue = target
    r.teamGaugeTickMs = -1.0
    queue.pop(0)
    if target >= 1:
        r.teamGaugeFullPending = True
        r.teamGaugeSettledAtMs = float(_u32(now_ms))
        r.teamGaugeValue = 0.0


def update_team_slot_window(v: Vehicle, now_ms: float) -> None:
    r = v.runtime
    end = r.teamSlotWindowEndMs
    if end == 0 or now_ms < end:
        return
    r.teamSlotWindowEndMs = 0.0
    for i in range(len(r.speed_slot_disabled)):
        r.speed_slot_disabled[i] = False


def settle_wall_gauge(v: Vehicle, now_ms: float) -> None:
    r = v.runtime
    if not _u32(v.tuning["wallCollGaugeCooldownTime"]):
        return
    anchor = _u32(r.wallCollisionAnchorMs)
    if anchor == 0:
        r.wallCollisionPreSpeedKmh = r.cachedDisplaySpeedKmh
        return
    if r.resetRefillAnchorMs != 0 or _u32(now_ms) < _u32(anchor + 500):
        return
    r.wallCollisionAnchorMs = 0.0
    r.resetRefillAnchorMs = float(_u32(now_ms))
    loss = f(r.wallCollisionPreSpeedKmh - r.cachedDisplaySpeedKmh)
    max_loss = f(v.tuning["wallCollGaugeMaxVelLoss"])
    min_loss = f(v.tuning["wallCollGaugeMinVelLoss"])
    if math.isnan(loss) or math.isnan(min_loss):
        r.resetRefillAnchorMs = 0.0
        return
    if loss >= max_loss:
        fraction = f(1.01)
        r.resetRefillInitial = fraction
        r.resetRefillRemaining = fraction
    elif loss < min_loss:
        r.resetRefillAnchorMs = 0.0
    else:
        fraction = f(f(loss - min_loss) / f(max_loss - min_loss))
        r.resetRefillInitial = fraction
        r.resetRefillRemaining = fraction


def sync_presentation_fields(v: Vehicle) -> None:
    r, b, w = v.runtime, v.body, v.wheels
    forward_speed = r.localForwardSpeed
    lateral_speed = r.localRightSpeed
    v.state["x"] = b.position.x
    v.state["y"] = b.position.y
    v.state["z"] = b.position.z
    v.state["vx"] = b.linear_velocity.x
    v.state["vy"] = b.linear_velocity.y
    v.state["vz"] = b.linear_velocity.z
    v.state["heading"] = math.atan2(b.forward.x, b.forward.z)
    v.state["yawRate"] = b.angular_velocity.y
    v.state["right"] = {"x": b.right.x, "y": b.right.y, "z": b.right.z}
    v.state["forward"] = {"x": b.forward.x, "y": b.forward.y, "z": b.forward.z}
    v.state["up"] = {"x": b.up.x, "y": b.up.y, "z": b.up.z}
    v.state["visualScale"] = {
        "x": f(r.visual_scale_a.x * v.shape["scaleX"]),
        "y": f(r.visual_scale_a.z * v.shape["rawHeight"]),
        "z": f(r.visual_scale_a.y * v.shape["scaleY"]),
    }
    v.state["forwardSpeed"] = forward_speed
    v.state["lateralSpeed"] = lateral_speed
    v.state["slipAngle"] = math.atan2(lateral_speed, abs(forward_speed) + 1e-4)
    v.state["steering"] = r.steeringAngle
    v.state["wheelCompression"] = list(w.compression)
    capacity = f(max(v.tuning["driftMaxGauge"], 1))
    v.state["boostGauge"] = f(min(capacity, f(r.committedGauge + r.pendingGauge)) / capacity)
    v.state["driftEnergy"] = r.pendingGauge


def frame_header(v: Vehicle, now_ms: float, inp: dict) -> tuple:
    """advanceVehicleFrame prologue: clock stamp + reverse snapshot."""
    r = v.runtime
    r.currentUpdateMs = float(_u32(now_ms))
    r.currentReverseSnapshot = f(inp.get("reverse", 0))
    saved = (r.liveForwardAccel, r.liveDragFactor)
    return saved


def frame_pre(v: Vehicle, now_ms: float, elapsed_ms: float) -> None:
    """advanceVehicleFrame: everything between the prologue and the substep loop."""
    r = v.runtime
    apply_jump_surface_tuning(v)
    r.collisionMotionHit = False
    r.collisionMotionStrength = 0.0
    r.landingMotionTrigger = False
    r.landingShockAudioStrength = 0.0
    update_event_gravity(v, now_ms)
    settle_instant_wall_charge(v, now_ms)
    advance_obstacle_suppression(v, elapsed_ms)


def frame_begin(v: Vehicle, now_ms: float, elapsed_ms: float, inp: dict) -> tuple:
    saved = frame_header(v, now_ms, inp)
    frame_pre(v, now_ms, elapsed_ms)
    return saved


def frame_end(v: Vehicle, now_ms: float, saved: tuple, elapsed_ms: float) -> None:
    """Everything advanceVehicleFrame does after the substep loop."""
    r = v.runtime
    r.liveForwardAccel, r.liveDragFactor = saved
    if r.eventScaleMode == 1:
        raise NotImplementedError("event scale animation is not ported")
    if r.visual_scale_transition_anchor_ms not in (None, 0):
        raise NotImplementedError("visual scale animation is not ported")
    expire_charger(v, now_ms)
    cache_display_speed(v)
    update_dual_booster(v)
    update_team_gauge(v, now_ms)
    update_team_slot_window(v, now_ms)
    settle_wall_gauge(v, now_ms)
    sync_presentation_fields(v)


def frame(v: Vehicle, now_ms: float, elapsed_ms: float, inp: dict, queries_by_substep: list) -> None:
    """One 16 ms frame: frame_begin, 2 ms slices, frame_end."""
    saved = frame_begin(v, now_ms, elapsed_ms, inp)
    r = v.runtime
    remaining = int(elapsed_ms)
    index = 0
    while remaining != 0:
        slice_ms = min(remaining, 2)
        remaining -= slice_ms
        substep(v, f(f(slice_ms) * f(1e-3)), inp, queries_by_substep[index])
        index += 1
        r.landingShockAudioStrength = max(r.landingShockAudioStrength, r.collisionResponseMagnitudeB6C)
    frame_end(v, now_ms, saved, elapsed_ms)


# ---------------------------------------------------------------------------
# Page animation slot (presentation state, but part of the exported runtime).
# ---------------------------------------------------------------------------


NEXT_ANIM_STATE = {1: 2, 6: 2, 3: 0, 4: 5}


class KartAnimation:
    def __init__(self, clips: dict):
        self.clips = {int(k): v for k, v in (clips or {}).items()}
        self.state = 0
        self.entered_at = 0.0
        self.override = 0.0

    def enter(self, state: int, time: float, duration: float) -> None:
        if state not in self.clips:
            return
        self.state = state
        self.entered_at = time
        self.override = duration if duration > 0 else 0.0

    def update(self, time: float, charging: bool, transform_time: float, dual_mode: float, physics_state: float) -> int:
        if dual_mode == 1 or dual_mode == 2:
            if charging and self.state == 2:
                self.enter(4, time, transform_time)
        elif physics_state != 10 and self.state in (4, 5):
            self.enter(6, time, 0)
        if charging and self.state in (0, 3):
            self.enter(1, time, transform_time)
        elif not charging and self.state in (1, 2):
            self.enter(3, time, 0)
        if self.entered_at == 0:
            self.entered_at = time
        nxt = NEXT_ANIM_STATE.get(self.state)
        duration = self.override if self.override > 0 else self.clips.get(self.state, 0)
        if self.state in self.clips and nxt is not None and time - self.entered_at >= duration:
            self.enter(nxt, time, 0)
        return self.state

    def enter_dual_use(self) -> int:
        if self.state < 4:
            self.enter(4, 0, 1)
        return self.state


def post_frame(v: Vehicle, now_ms: float) -> None:
    """KartEnv.advance: consume the animation input and update the animation slot."""
    r = v.runtime
    inp = r.animation_input
    r.animation_input = None
    vis = v.visual
    if inp is not None:
        charging = ((vis["isTransformAutoCharge"] and inp["displaySpeedKmh"] > vis["autoChargeLowSpeed"])
                    or (2 < inp["physicsState"] < 12))
        r.animationSlot = float(v.animation.update(now_ms, charging, vis["transformTime"],
                                                   inp["dualMode"], inp["physicsState"]))
    physics_state = r.physicsState
    if physics_state != v.last_physics_state:
        v.last_physics_state = physics_state
        if physics_state == 10 and r.dualBoosterMode == 3:
            r.animationSlot = float(v.animation.enter_dual_use())
