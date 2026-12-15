"""Lossless ordered-events-v1 interchange, independent of GPU runtime imports."""
from __future__ import annotations

import numpy as np

SCHEMA = "ordered-events-v1"
MAX_EVENTS = 64
ACTIONS = (0, 1, 2, 3, 4, 5, 6, 8, 11)


def pack_ordered_events(rows: list[list[dict]]) -> tuple[np.ndarray, np.ndarray]:
    """Pack batch/tick rows without sorting, merging, retiming, or removing edges."""
    lengths = np.asarray([len(row) for row in rows], dtype=np.int32)
    if np.any(lengths > MAX_EVENTS):
        raise ValueError(f"ordered-events-v1 allows at most {MAX_EVENTS} edges per tick")
    width = max(1, int(lengths.max(initial=0)))
    events = np.zeros((len(rows), width, 2), dtype=np.int32)
    for i, row in enumerate(rows):
        for j, edge in enumerate(row):
            action, down = edge["action"], edge["down"]
            if isinstance(action, bool) or not isinstance(action, int) or action not in ACTIONS:
                raise ValueError(f"tick {i} edge {j}: invalid driving action {action!r}")
            if not isinstance(down, bool):
                raise ValueError(f"tick {i} edge {j}: down must be a boolean")
            events[i, j] = action, int(down)
    return events, lengths


def unpack_ordered_events(events, lengths) -> list[list[dict]]:
    arr, sizes = np.asarray(events), np.asarray(lengths)
    if arr.dtype != np.int32 or sizes.dtype != np.int32:
        raise ValueError("ordered events and lengths must be int32")
    if arr.ndim != 3 or arr.shape[2] != 2 or sizes.shape != (arr.shape[0],):
        raise ValueError("expected events (B,E,2) and lengths (B,)")
    if not 1 <= arr.shape[1] <= MAX_EVENTS:
        raise ValueError("event width must be in 1..64")
    if np.any(sizes < 0) or np.any(sizes > arr.shape[1]) or np.any(sizes != sizes.astype(np.int32)):
        raise ValueError("event lengths are outside the buffer")
    rows = []
    for i, length in enumerate(sizes):
        row = []
        for action, down in arr[i, :int(length)]:
            if action not in ACTIONS or down not in (0, 1):
                raise ValueError(f"row {i}: invalid event value")
            row.append({"action": int(action), "down": bool(down)})
        rows.append(row)
    return rows


def snapshot_gpu_vehicle(env, lane=0):
    """Read every field in the official dump_init.snapVehicle contract.

    Dynamic fields come from the simulation tensors. Unpacked immutable runtime
    vectors and nullable configuration retain their original asset values.
    This diagnostic readback synchronizes; stepping remains device resident.
    """
    import copy
    import math
    ld = env.live_device
    vehicle = ld.snapshot_packed(lane)
    rescued = int(env.rescues[lane].item()) != 0
    template = env.trace.get("freshVehicle", {}) if rescued else (env.trace.get("officialReset") or {}).get("snap", {})
    runtime = copy.deepcopy(template.get("runtime", {}))
    runtime.update(vehicle["runtime"])
    vehicle["runtime"] = runtime
    for key, tensor in (("position", ld.s["pos"].double() + env.pos_lo),
                        ("linearVelocity", ld.s["vel"].double() + env.vel_lo)):
        vehicle["body"][key] = dict(zip("xyz", tensor[lane].tolist()))
    attrs = vehicle["wheels"]["roadAttrs"]
    vehicle["wheels"]["roadAttrs"] = attrs or None
    runtime["speedSlots"] = env.speed_slots[lane].tolist()
    runtime["speedSlotDisabled"] = [bool(x) for x in env.slot_dis[lane].tolist()]
    runtime["teamGaugeQueue"] = env.team_q[lane, :int(env.team_q_len[lane].item())].tolist()
    tacho = env.ordered_tacho_ms[lane].item()
    runtime["tachometerNormalBoosterDuration"] = None if math.isnan(tacho) else tacho
    vehicle["animation"] = {"state":env.anim_state[lane].item(), "enteredAt":env.anim_entered[lane].item(),
                            "override":env.anim_override[lane].item()}
    vehicle["lastPhysicsState"] = env.anim_last_ps[lane].item()
    n = ld.n_pack[:, lane].tolist()
    fl = ld.f_pack[:, lane].tolist()
    b = vehicle["body"]
    state = copy.deepcopy(template.get("state", {}))
    for axis in "xyz":
        state[axis] = b["position"][axis]
        state["v" + axis] = b["linearVelocity"][axis]
    state.update({
        "heading":math.atan2(b["forward"]["x"], b["forward"]["z"]),
        "yawRate":b["angularVelocity"]["y"], "right":b["right"], "forward":b["forward"], "up":b["up"],
        "visualScale":{"x":float(np.float32(runtime["visualScaleA"]["x"] * ld.vehicle.shape["scaleX"])),
                       "y":float(np.float32(runtime["visualScaleA"]["z"] * ld.vehicle.shape["rawHeight"])),
                       "z":float(np.float32(runtime["visualScaleA"]["y"] * ld.vehicle.shape["scaleY"]))},
        "wheelCompression":vehicle["wheels"]["compression"], "steering":n[24],
        "drifting":bool(fl[0] or fl[2] or n[30] > 0), "driftDirection":env.drift_dir[lane].item(),
        "driftTime":env.drift_time[lane].item(), "driftEnergy":n[2],
        "boostGauge":float(np.float32(min(max(env.drift_max_gauge,1), float(np.float32(n[3]+n[2]))) / max(env.drift_max_gauge,1))),
        "nitro":env.nitro[lane].item(), "boostTime":n[36]*0.001 if 1 <= n[35] <= 11 else 0,
        "trackProgress":env.route_dist[lane].item(), "slipAngle":math.atan2(n[53],abs(n[52])+1e-4),
        "forwardSpeed":n[52], "lateralSpeed":n[53],
    })
    if bool(ld.mode0[lane].item()):
        state["motorcyclePresentation"] = float(np.float32(np.float32(n[25]*np.float32(-0.5))*np.float32(6)))
    vehicle["state"] = state
    return vehicle
