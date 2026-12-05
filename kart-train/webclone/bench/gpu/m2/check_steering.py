"""Validate the Triton steering / tire kernel against M1."""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")

from check_forces import prefix  # noqa: E402
from k_steering import steering_kernel  # noqa: E402
from physref import (  # noqa: E402
    apply_longitudinal, apply_steering_and_tires, apply_suspension, load_state,
    load_vehicle,
)


def prepare(v, item):
    load_state(v, item["before"], item["before"]["state"])
    force, torque, full3d, seconds = prefix(v, item)
    apply_suspension(v, seconds, force, torque)
    apply_longitudinal(v, seconds, item["input"], force)
    r = v.runtime
    if r.delayedDriftRequest:
        r.delayedDriftRequest = False
        if r.driftDecay <= 0:
            r.activeDrift = True
            r.triggerPhase = True
            r.driftTailLatch = r.localForwardSpeed > 0
    return force, torque, seconds


SCALARS = (
    "fspeed", "rspeed", "body_speed", "gravity_force",
    "steer_exp_scale", "catchup_steer_scale", "steering_env", "steering_angle",
    "one_drift", "active_drift", "tire_transient", "forward_one_shot",
    "b44", "b50", "physics_state", "state_remaining_ms",
    "trigger_phase", "trigger_timer", "gauge_window", "gauge_elapsed",
    "pending_gauge", "committed_gauge", "last_committed_pending",
    "drift_decay", "trigger_raw_steer", "tire_env", "tire_env_rate",
    "road_transient", "drift_tail_latch", "drive_suppressed",
    "now_ms", "moto_ts_ms",
    "max_steer_deg", "steer_constraint", "front_grip_factor", "rear_grip_factor",
    "drift_trig_factor", "drift_trig_time", "drift_slip_factor",
    "drift_lean_factor", "steer_lean_factor", "corner_draw_factor",
    "drift_max_gauge", "motorcycle",
)

OUTPUTS = (
    "steering_angle", "steering_env", "one_drift", "active_drift", "tire_transient",
    "b44", "b50", "physics_state", "state_remaining_ms",
    "trigger_phase", "trigger_timer", "gauge_window", "gauge_elapsed",
    "pending_gauge", "committed_gauge", "last_committed_pending",
    "drift_decay", "trigger_raw_steer", "tire_env", "tire_env_rate",
    "road_transient", "drift_tail_latch", "moto_ts_ms",
    "moto_torque", "moto_presentation",
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    vehicle, _ = load_vehicle(args.trace)
    subs = trace["substeps"][: args.limit or None]
    count = len(subs)
    lanes = 1 << max(0, (count - 1).bit_length())

    rows = []
    ref_out = []
    ref_force = np.zeros((count, 3), dtype=np.float32)
    ref_torque = np.zeros((count, 3), dtype=np.float32)

    for index, item in enumerate(subs):
        force, torque, seconds = prepare(vehicle, item)
        r, b, w = vehicle.runtime, vehicle.body, vehicle.wheels
        row = {
            "force": (force.x, force.y, force.z),
            "torque": (torque.x, torque.y, torque.z),
            "right": (b.right.x, b.right.y, b.right.z),
            "forward": (b.forward.x, b.forward.y, b.forward.z),
            "sec": seconds,
            "raw_steer": item["input"]["rawSteer"],
            "inverted": 1.0 if item["input"]["steeringInverted"] else 0.0,
            "forward_in": item["input"]["forward"],
            "ang_y": b.angular_velocity.y,
            "road": 1.0 if w.surface == "dirt" else 2.0 if w.surface == "slip" else 0.0,
            "fspeed": r.localForwardSpeed,
            "rspeed": r.localRightSpeed,
            "body_speed": r.bodySpeed,
            "gravity_force": r.massGravityForce,
            "steer_exp_scale": r.steeringExponentialScale,
            "catchup_steer_scale": r.catchupSteeringScale,
            "steering_env": r.steeringEnvelope,
            "steering_angle": r.steeringAngle,
            "one_drift": 1.0 if r.oneSubstepDrift else 0.0,
            "active_drift": 1.0 if r.activeDrift else 0.0,
            "tire_transient": r.tireTransient,
            "forward_one_shot": 1.0 if r.forwardOneShot else 0.0,
            "b44": r.driftLifecycleB44,
            "b50": r.driftLifecycleB50,
            "physics_state": r.physicsState,
            "state_remaining_ms": r.stateRemainingMs,
            "trigger_phase": 1.0 if r.triggerPhase else 0.0,
            "trigger_timer": r.triggerTimer,
            "gauge_window": 1.0 if r.driftGaugeWindow else 0.0,
            "gauge_elapsed": r.driftGaugeElapsed,
            "pending_gauge": r.pendingGauge,
            "committed_gauge": r.committedGauge,
            "last_committed_pending": r.lastCommittedPending,
            "drift_decay": r.driftDecay,
            "trigger_raw_steer": r.triggerRawSteer,
            "tire_env": r.tireEnvelope,
            "tire_env_rate": r.tireEnvelopeRate,
            "road_transient": r.roadTransient,
            "drift_tail_latch": 1.0 if r.driftTailLatch else 0.0,
            "drive_suppressed": 1.0 if r.driveSteeringSuppressed else 0.0,
            "now_ms": int(r.currentUpdateMs),
            "moto_ts_ms": int(r.motorcycleDriftTimestampMs),
            "moto_torque": r.motorcycleTransientTorque,
            "moto_presentation": vehicle.state.get("motorcyclePresentation", 0.0),
            "max_steer_deg": float(vehicle.tuning["maxSteerDeg"]),
            "steer_constraint": float(vehicle.tuning["steerConstraint"]),
            "front_grip_factor": float(vehicle.tuning["frontGripFactor"]),
            "rear_grip_factor": float(vehicle.tuning["rearGripFactor"]),
            "drift_trig_factor": float(vehicle.tuning["driftTrigFactor"]),
            "drift_trig_time": float(vehicle.tuning["driftTrigTime"]),
            "drift_slip_factor": float(vehicle.tuning["driftSlipFactor"]),
            "drift_lean_factor": float(vehicle.tuning["driftLeanFactor"]),
            "steer_lean_factor": float(vehicle.tuning["steerLeanFactor"]),
            "corner_draw_factor": float(vehicle.tuning["cornerDrawFactor"]),
            "drift_max_gauge": float(vehicle.tuning["driftMaxGauge"]),
            "motorcycle": 1.0 if vehicle.tuning.get("motorcycleType") else 0.0,
        }
        before = dict(row)
        apply_steering_and_tires(vehicle, seconds, item["input"], force, torque)
        ref_force[index] = (force.x, force.y, force.z)
        ref_torque[index] = (torque.x, torque.y, torque.z)
        out = {
            "steering_angle": r.steeringAngle,
            "steering_env": r.steeringEnvelope,
            "one_drift": 1.0 if r.oneSubstepDrift else 0.0,
            "active_drift": 1.0 if r.activeDrift else 0.0,
            "tire_transient": r.tireTransient,
            "b44": r.driftLifecycleB44,
            "b50": r.driftLifecycleB50,
            "physics_state": r.physicsState,
            "state_remaining_ms": r.stateRemainingMs,
            "trigger_phase": 1.0 if r.triggerPhase else 0.0,
            "trigger_timer": r.triggerTimer,
            "gauge_window": 1.0 if r.driftGaugeWindow else 0.0,
            "gauge_elapsed": r.driftGaugeElapsed,
            "pending_gauge": r.pendingGauge,
            "committed_gauge": r.committedGauge,
            "last_committed_pending": r.lastCommittedPending,
            "drift_decay": r.driftDecay,
            "trigger_raw_steer": r.triggerRawSteer,
            "tire_env": r.tireEnvelope,
            "tire_env_rate": r.tireEnvelopeRate,
            "road_transient": r.roadTransient,
            "drift_tail_latch": 1.0 if r.driftTailLatch else 0.0,
            "moto_ts_ms": r.motorcycleDriftTimestampMs,
            "moto_torque": r.motorcycleTransientTorque,
            "moto_presentation": vehicle.state.get("motorcyclePresentation", 0.0),
        }
        rows.append(before)
        ref_out.append(out)

    def arr(name, dtype=np.float32):
        out = np.zeros((lanes,), dtype=dtype)
        for idx, row in enumerate(rows):
            out[idx] = row[name]
        return out

    def vec(name):
        out = np.zeros((lanes, 3), dtype=np.float32)
        for idx, row in enumerate(rows):
            out[idx] = row[name]
        return out

    device = "cuda"

    def tensor(a, dtype=torch.float32):
        return torch.tensor(np.ascontiguousarray(a), device=device, dtype=dtype)

    def empty(shape, dtype=torch.float32):
        return torch.empty(shape, device=device, dtype=dtype)

    out_force = empty((lanes, 3))
    out_torque = empty((lanes, 3))
    out_s = {name: empty((lanes,)) for name in OUTPUTS}

    steering_kernel[(1,)](
        tensor(vec("force")), tensor(vec("torque")), tensor(vec("right")),
        tensor(vec("forward")),
        tensor(arr("sec")), tensor(arr("raw_steer")), tensor(arr("inverted")),
        tensor(arr("forward_in")), tensor(arr("ang_y")), tensor(arr("road")),
        tensor(arr("fspeed")), tensor(arr("rspeed")), tensor(arr("body_speed")),
        tensor(arr("gravity_force")),
        tensor(arr("steer_exp_scale")), tensor(arr("catchup_steer_scale")),
        tensor(arr("steering_env")), tensor(arr("steering_angle")),
        tensor(arr("one_drift")), tensor(arr("active_drift")),
        tensor(arr("tire_transient")), tensor(arr("forward_one_shot")),
        tensor(arr("b44")), tensor(arr("b50")), tensor(arr("physics_state")),
        tensor(arr("state_remaining_ms")), tensor(arr("trigger_phase")),
        tensor(arr("trigger_timer")), tensor(arr("gauge_window")),
        tensor(arr("gauge_elapsed")), tensor(arr("pending_gauge")),
        tensor(arr("committed_gauge")), tensor(arr("last_committed_pending")),
        tensor(arr("drift_decay")), tensor(arr("trigger_raw_steer")),
        tensor(arr("tire_env")), tensor(arr("tire_env_rate")),
        tensor(arr("road_transient")), tensor(arr("drift_tail_latch")),
        tensor(arr("drive_suppressed")), tensor(arr("now_ms"), torch.int64),
        tensor(arr("moto_ts_ms"), torch.int64),
        tensor(arr("moto_torque")), tensor(arr("moto_presentation")),
        tensor(arr("max_steer_deg")), tensor(arr("steer_constraint")),
        tensor(arr("front_grip_factor")), tensor(arr("rear_grip_factor")),
        tensor(arr("drift_trig_factor")), tensor(arr("drift_trig_time")),
        tensor(arr("drift_slip_factor")), tensor(arr("drift_lean_factor")),
        tensor(arr("steer_lean_factor")), tensor(arr("corner_draw_factor")),
        tensor(arr("drift_max_gauge")), tensor(arr("motorcycle")),
        out_force, out_torque,
        out_s["steering_angle"], out_s["steering_env"],
        out_s["one_drift"], out_s["active_drift"], out_s["tire_transient"],
        out_s["b44"], out_s["b50"], out_s["physics_state"],
        out_s["state_remaining_ms"], out_s["trigger_phase"],
        out_s["trigger_timer"], out_s["gauge_window"], out_s["gauge_elapsed"],
        out_s["pending_gauge"], out_s["committed_gauge"],
        out_s["last_committed_pending"], out_s["drift_decay"],
        out_s["trigger_raw_steer"], out_s["tire_env"], out_s["tire_env_rate"],
        out_s["road_transient"], out_s["drift_tail_latch"],
        out_s["moto_ts_ms"], out_s["moto_torque"], out_s["moto_presentation"],
        N=lanes,
    )

    report("force", out_force, ref_force, count)
    report("torque", out_torque, ref_torque, count)
    for name in OUTPUTS:
        want = np.array([row[name] for row in ref_out], dtype=np.float32)
        report(name, out_s[name].view(-1, 1), want.reshape(-1, 1), count)
    return 0


def report(name, got_t, want, count):
    got = got_t.cpu().numpy()[:count]
    want = want[:count]
    raw = int(np.count_nonzero(got.view(np.uint32) != want.view(np.uint32)))
    g = (got + np.float32(0.0)).view(np.uint32)
    w = (want + np.float32(0.0)).view(np.uint32)
    bad = int(np.count_nonzero(g != w))
    total = g.size
    rows_g = g.reshape(count, -1)
    rows_w = w.reshape(count, -1)
    rows = int(np.count_nonzero(np.any(rows_g != rows_w, axis=1)))
    print(f"{name:24s} {total - bad}/{total} bits exact, {count - rows}/{count} rows exact "
          f"({raw} sign-of-zero bits)")


if __name__ == "__main__":
    sys.exit(main())
