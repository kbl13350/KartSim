"""Gate the dirt / slip tire branches against M1.

No packed track in this workspace contains a real dirt or slip section yet
(``wkc_R02`` S017-S030 has dirt, but it is not packed locally), so the
surfaces are injected into a recorded trace state.  Every lane is fed the
same runtime to M1 and to ``steering_kernel``; force, torque and all 25
state outputs must match bit for bit.
"""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")

from check_forces import prefix  # noqa: E402
from check_steering import OUTPUTS  # noqa: E402
from k_steering import steering_kernel  # noqa: E402
from physref import TIRE_ROAD_TABLE, apply_longitudinal, apply_steering_and_tires  # noqa: E402

# (name, surface, mode)
SCENARIOS = (
    ("dirt", "ordinary"),
    ("dirt", "active"),
    ("dirt", "decay"),
    ("slip", "ordinary"),
    ("slip", "active"),
    ("slip", "decay"),
    ("dirt", "oneshot"),
    ("slip", "oneshot"),
)


def prepare(vehicle, item, surface, mode):
    """Run the pre-steering substep, then force the requested surface state."""
    from physref import load_state

    load_state(vehicle, item["before"], item["before"]["state"])
    force, torque, _full3d, seconds = prefix(vehicle, item)
    apply_longitudinal(vehicle, seconds, item["input"], force)
    r = vehicle.runtime
    if r.delayedDriftRequest:
        r.delayedDriftRequest = False
        if r.driftDecay <= 0:
            r.activeDrift = True
            r.triggerPhase = True
            r.driftTailLatch = r.localForwardSpeed > 0
    vehicle.wheels.surface = surface
    vehicle.wheels.grounded = True
    r.triggerPhase = False
    r.oneSubstepDrift = False
    r.forwardOneShot = False
    r.roadTransient = 0.0
    r.driftDecay = 0.0
    r.tireEnvelope = 0.2
    r.tireEnvelopeRate = 0.1
    r.activeDrift = False
    if mode == "active":
        r.activeDrift = True
        r.driftDecay = 0.4
    elif mode == "decay":
        r.roadTransient = 0.4
    elif mode == "oneshot":
        r.forwardOneShot = True
        # |lateral| / ground > 0.6: M1 drops back to road 0 for both dirt and
        # slip; a mismatch shows up immediately in the grip force.
        r.localRightSpeed = r.localForwardSpeed
    return force, torque, seconds


def road_of(surface: str) -> float:
    return 1.0 if surface == "dirt" else 2.0 if surface == "slip" else 0.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--limit", type=int, default=24,
                        help="number of recorded substeps to use as state seeds")
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    from physref import load_vehicle

    vehicle, _ = load_vehicle(args.trace)
    tuning = trace["tuning"]

    seeds = []
    for item in trace["substeps"]:
        from physref import load_state

        load_state(vehicle, item["before"], item["before"]["state"])
        if not vehicle.wheels.grounded:
            continue
        if abs(vehicle.runtime.localForwardSpeed) < 10.0:
            continue
        seeds.append(item)
        if len(seeds) >= args.limit:
            break
    if len(seeds) < 4:
        raise SystemExit("trace has too few fast grounded substeps for a terrain gate")

    rows = []
    ref_force = []
    ref_torque = []
    ref_out = []
    for item in seeds:
        for surface, mode in SCENARIOS:
            force, torque, seconds = prepare(vehicle, item, surface, mode)
            r, b = vehicle.runtime, vehicle.body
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
                "road": road_of(surface),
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
                "max_steer_deg": float(tuning["maxSteerDeg"]),
                "steer_constraint": float(tuning["steerConstraint"]),
                "front_grip_factor": float(tuning["frontGripFactor"]),
                "rear_grip_factor": float(tuning["rearGripFactor"]),
                "drift_trig_factor": float(tuning["driftTrigFactor"]),
                "drift_trig_time": float(tuning["driftTrigTime"]),
                "drift_slip_factor": float(tuning["driftSlipFactor"]),
                "drift_lean_factor": float(tuning["driftLeanFactor"]),
                "steer_lean_factor": float(tuning["steerLeanFactor"]),
                "corner_draw_factor": float(tuning["cornerDrawFactor"]),
                "drift_max_gauge": float(tuning["driftMaxGauge"]),
                "motorcycle": 1.0 if tuning.get("motorcycleType") else 0.0,
                "_scenario": f"{surface}/{mode}",
            }
            apply_steering_and_tires(vehicle, seconds, item["input"], force, torque)
            ref_force.append((force.x, force.y, force.z))
            ref_torque.append((torque.x, torque.y, torque.z))
            ref_out.append({name: _out_value(vehicle, name) for name in OUTPUTS})
            rows.append(row)

    count = len(rows)
    lanes = 1 << max(0, (count - 1).bit_length())
    device = "cuda"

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

    def tensor(a, dtype=torch.float32):
        return torch.tensor(np.ascontiguousarray(a), device=device, dtype=dtype)

    def empty(shape, dtype=torch.float32):
        return torch.empty(shape, device=device, dtype=dtype)

    # TIRE_ROAD_TABLE is indexed as road*2 (+1); road must stay in 0..2.
    roads = arr("road")
    if np.any((roads < 0) | (roads > 2)):
        raise SystemExit("road outside the 0..2 tire-table domain")
    if 2 * 2 + 1 >= len(TIRE_ROAD_TABLE):
        raise SystemExit("TIRE_ROAD_TABLE is missing the slip row")

    out_force = empty((lanes, 3))
    out_torque = empty((lanes, 3))
    out_s = {name: empty((lanes,)) for name in OUTPUTS}
    moto_number = empty((lanes,))
    active = torch.ones(lanes, device=device, dtype=torch.bool)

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
        active, moto_number,
        N=lanes,
    )

    failures = 0
    failures += report("force", out_force, np.array(ref_force, np.float32), count, rows)
    failures += report("torque", out_torque, np.array(ref_torque, np.float32), count, rows)
    for name in OUTPUTS:
        want = np.array([row[name] for row in ref_out], dtype=np.float32)
        failures += report(name, out_s[name].view(-1, 1), want.reshape(-1, 1),
                           count, rows)

    finite = all(np.all(np.isfinite(np.array([row[name] for row in ref_out],
                                             dtype=np.float32)))
                 for name in OUTPUTS)
    if not finite:
        print("FAIL: non-finite output in the M1 reference")
        failures += 1
    print(f"terrain lanes: {count} ({len(seeds)} seeds x {len(SCENARIOS)} scenarios)")
    return 1 if failures else 0


def _out_value(vehicle, name: str) -> float:
    r = vehicle.runtime
    attr = {
        "steering_angle": "steeringAngle",
        "steering_env": "steeringEnvelope",
        "one_drift": "oneSubstepDrift",
        "active_drift": "activeDrift",
        "tire_transient": "tireTransient",
        "b44": "driftLifecycleB44",
        "b50": "driftLifecycleB50",
        "physics_state": "physicsState",
        "state_remaining_ms": "stateRemainingMs",
        "trigger_phase": "triggerPhase",
        "trigger_timer": "triggerTimer",
        "gauge_window": "driftGaugeWindow",
        "gauge_elapsed": "driftGaugeElapsed",
        "pending_gauge": "pendingGauge",
        "committed_gauge": "committedGauge",
        "last_committed_pending": "lastCommittedPending",
        "drift_decay": "driftDecay",
        "trigger_raw_steer": "triggerRawSteer",
        "tire_env": "tireEnvelope",
        "tire_env_rate": "tireEnvelopeRate",
        "road_transient": "roadTransient",
        "drift_tail_latch": "driftTailLatch",
        "moto_ts_ms": "motorcycleDriftTimestampMs",
        "moto_torque": "motorcycleTransientTorque",
    }.get(name)
    if attr is None:
        return vehicle.state.get("motorcyclePresentation", 0.0)
    value = getattr(r, attr)
    return (1.0 if value else 0.0) if isinstance(value, bool) else float(value)


def report(name, got_t, want, count, rows) -> int:
    got = got_t.cpu().numpy()[:count]
    want = want[:count]
    g = (got + np.float32(0.0)).view(np.uint32)
    w = (want + np.float32(0.0)).view(np.uint32)
    bad = int(np.count_nonzero(g != w))
    total = g.size
    rows_g = g.reshape(count, -1)
    rows_w = w.reshape(count, -1)
    bad_rows = np.nonzero(np.any(rows_g != rows_w, axis=1))[0]
    print(f"{name:24s} {total - bad}/{total} bits exact, "
          f"{count - len(bad_rows)}/{count} rows exact")
    for idx in bad_rows[:4]:
        print(f"    {rows[idx]['_scenario']} lane {idx}: got {got[idx]} want {want[idx]}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
