"""Validate the Triton pre-force stages against the M1 reference.

Covers scan_special_road + rebuild_body_state + probe_wheels on the recorded
races.  Query payloads are taken from the trace, so only the accumulation and
body-state logic is under test here (matching the M3 query gate split).
"""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")

from k_pre import MAX_SAMPLES, pre_kernel  # noqa: E402
from physref import (  # noqa: E402
    V3, QueryStream, f, load_state, load_vehicle, probe_wheels, rebuild_body_state,
    scan_special_road, update_drift_windows, update_state_timer_seconds,
)
from road_factor import from_tag as road_factor_from_tag  # noqa: E402

SURFACE_CODES = {None: 0, "MR": 1, "HW": 2, "dirt": 3, "slip": 4, "bcharge": 5,
                 "점프": 6, "리셋": 7, "motorcycle": 8}


def surface_code(value):
    return SURFACE_CODES.get(value, 9)


def rail_code(value, table):
    if value is None:
        return 0
    if value not in table:
        table[value] = len(table) + 1
    return table[value]


def sample_count(kmh):
    if kmh <= 50:
        return 25
    if kmh <= 100:
        return 18
    if kmh <= 180:
        return 14
    return 10


def reference_prefix(vehicle, item, rail_ids):
    load_state(vehicle, item["before"], item["before"]["state"])
    q = QueryStream(item["queries"])
    r = vehicle.runtime
    seconds = f(item["seconds"])
    update_state_timer_seconds(vehicle, seconds)
    update_drift_windows(vehicle, seconds)
    cached = r.cachedDisplaySpeedKmh
    scan_special_road(vehicle, q)
    scan_at = q.at
    force = V3()
    torque = V3()
    rebuild_body_state(vehicle, force, torque)
    probe_wheels(vehicle, q, r.motionMode in (2, 3))

    cnt = sample_count(cached)
    if scan_at == 1 + cnt and r.mrContact:
        special = "MR"
    elif scan_at == 2 + cnt and r.hwContact:
        special = "HW"
    else:
        special = None
    special_rays = []
    if special == "MR":
        special_rays = item["queries"][1:1 + cnt]
    elif special == "HW":
        special_rays = item["queries"][2:2 + cnt]
    wheel_rays = item["queries"][scan_at:scan_at + 4]
    if len(wheel_rays) != 4:
        raise RuntimeError(f"wheel ray count {len(wheel_rays)} at substep {item['i']}")

    b, w = vehicle.body, vehicle.wheels
    return {
        "special": special,
        "special_rays": special_rays,
        "wheel_rays": wheel_rays,
        "force": (force.x, force.y, force.z),
        "torque": (torque.x, torque.y, torque.z),
        "right": (b.right.x, b.right.y, b.right.z),
        "forward": (b.forward.x, b.forward.y, b.forward.z),
        "up": (b.up.x, b.up.y, b.up.z),
        "gravity": (r.gravity.x, r.gravity.y, r.gravity.z),
        "special_normal": (r.special_normal.x, r.special_normal.y, r.special_normal.z),
        "speeds": (r.localForwardSpeed, r.localRightSpeed, r.localUpSpeed, r.bodySpeed),
        "contact": (r.contactWorking, r.mrContact, r.hwContact,
                    r.contactRisingEdge, r.landingMotionTrigger,
                    r.shockWaveRequest, r.freeOrientationLatch),
        "hit": [1.0 if x else 0.0 for x in w.hit],
        "normals": [[n.x, n.y, n.z] for n in w.normals],
        "compression": list(w.compression),
        "delta": list(w.compression_delta),
        "grounded": 1.0 if w.grounded else 0.0,
        "average_normal": (w.average_normal.x, w.average_normal.y, w.average_normal.z),
        "surface_velocity": (w.surface_velocity.x, w.surface_velocity.y, w.surface_velocity.z),
        "aux": (w.auxiliary_direction.x, w.auxiliary_direction.y, w.auxiliary_direction.z),
        "surface": surface_code(w.surface),
        "rail": 1.0 if w.rail else 0.0,
        "rail_id": rail_code(w.rail_id, rail_ids),
        "obstacle": 1.0 if w.obstacle_ray_hit else 0.0,
    }


def report(name, got, want, count):
    got = np.asarray(got, dtype=np.float32)[:count]
    want = np.asarray(want, dtype=np.float32)[:count]
    raw = int(np.count_nonzero(got.view(np.uint32) != want.view(np.uint32)))
    g = (got + np.float32(0.0)).view(np.uint32)
    w = (want + np.float32(0.0)).view(np.uint32)
    bad = int(np.count_nonzero(g != w))
    total = g.size
    rows_bad = int(np.count_nonzero(np.any(g.reshape(count, -1) != w.reshape(count, -1), axis=1)))
    status = "OK " if bad == 0 else "BAD"
    print(f"{status} {name:24s} {total - bad}/{total} bits, {count - rows_bad}/{count} rows "
          f"({raw} sign-of-zero)")
    return bad


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--chunk", type=int, default=256)
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    vehicle, _ = load_vehicle(args.trace)
    subs = trace["substeps"][: args.limit or None]
    count = len(subs)
    lanes = 1 << max(0, (count - 1).bit_length())
    shape = trace["collisionShape"]
    wheel_pos = f(trace["tuning"]["wheelPosition"])
    rail_ids = {}

    def z(*dims):
        return np.zeros(dims, dtype=np.float32)

    pos = z(lanes, 3)
    right = z(lanes, 3)
    forward = z(lanes, 3)
    up = z(lanes, 3)
    vel = z(lanes, 3)
    staged_force = z(lanes, 3)
    staged_torque = z(lanes, 3)
    old_compression = z(lanes, 4)
    half_w = z(lanes)
    half_l = z(lanes)
    raw_h = z(lanes)
    scale_x = z(lanes)
    scale_y = z(lanes)
    wheel_position = z(lanes)
    visual_mode = np.zeros(lanes, dtype=np.int32)
    cached = z(lanes)
    prev_contact = z(lanes)
    prev_landing = z(lanes)
    prev_shock = z(lanes)
    prev_free = z(lanes)
    prev_gravity = z(lanes, 3)
    prev_special = z(lanes, 3)
    mr_match = np.zeros(lanes, dtype=np.int32)
    hw_match = np.zeros(lanes, dtype=np.int32)
    mr_valid = np.zeros((lanes, MAX_SAMPLES), dtype=np.int32)
    mr_normal = z(lanes, MAX_SAMPLES, 3)
    hw_valid = np.zeros((lanes, MAX_SAMPLES), dtype=np.int32)
    hw_normal = z(lanes, MAX_SAMPLES, 3)
    wheel_valid = np.zeros((lanes, 4), dtype=np.int32)
    wheel_point = z(lanes, 4, 3)
    wheel_normal = z(lanes, 4, 3)
    wheel_surface = np.zeros((lanes, 4), dtype=np.int32)
    wheel_road_factor = np.ones((lanes, 4), dtype=np.float32)
    wheel_rail = np.zeros((lanes, 4), dtype=np.int32)
    wheel_obstacle = np.zeros((lanes, 4), dtype=np.int32)
    wheel_aux = z(lanes, 4, 3)
    wheel_sv = z(lanes, 4, 3)

    ref = []
    for index, item in enumerate(subs):
        got = reference_prefix(vehicle, item, rail_ids)
        ref.append(got)
        b = item["before"]["body"]
        r = item["before"]["runtime"]
        pos[index] = [b["position"]["x"], b["position"]["y"], b["position"]["z"]]
        right[index] = [b["right"]["x"], b["right"]["y"], b["right"]["z"]]
        forward[index] = [b["forward"]["x"], b["forward"]["y"], b["forward"]["z"]]
        up[index] = [b["up"]["x"], b["up"]["y"], b["up"]["z"]]
        vel[index] = [b["linearVelocity"]["x"], b["linearVelocity"]["y"],
                      b["linearVelocity"]["z"]]
        staged_force[index] = [r["stagedExternalForce"]["x"], r["stagedExternalForce"]["y"],
                               r["stagedExternalForce"]["z"]]
        staged_torque[index] = [r["stagedExternalTorque"]["x"], r["stagedExternalTorque"]["y"],
                                r["stagedExternalTorque"]["z"]]
        old_compression[index] = item["before"]["wheels"]["compression"]
        half_w[index] = shape["rawHalfWidth"]
        half_l[index] = shape["rawHalfLength"]
        raw_h[index] = shape["rawHeight"]
        scale_x[index] = shape["scaleX"]
        scale_y[index] = shape["scaleY"]
        wheel_position[index] = wheel_pos
        va = r["visualScaleA"]
        visual_mode[index] = 3 if va["y"] == 0.20000000298023224 else \
                             2 if va["x"] == 0.20000000298023224 else \
                             1 if va["z"] == 0.20000000298023224 else 0
        cached[index] = r["numbers"]["57"]
        prev_contact[index] = 1.0 if r["flags"]["20"] else 0.0
        prev_landing[index] = 1.0 if r["flags"]["22"] else 0.0
        prev_shock[index] = 1.0 if r["flags"]["23"] else 0.0
        prev_free[index] = 1.0 if r["flags"]["24"] else 0.0
        prev_gravity[index] = [r["gravity"]["x"], r["gravity"]["y"], r["gravity"]["z"]]
        prev_special[index] = [r["specialNormal"]["x"], r["specialNormal"]["y"],
                               r["specialNormal"]["z"]]
        if got["special"] == "MR":
            mr_match[index] = 1
        elif got["special"] == "HW":
            hw_match[index] = 1
        for k, query in enumerate(got["special_rays"]):
            hit = query.get("hit")
            if hit is None:
                continue
            attrs = hit.get("a") or {}
            valid = 1 if (attrs.get("surface") or "").startswith(got["special"]) else 0
            if got["special"] == "MR":
                mr_valid[index, k] = valid
                mr_normal[index, k] = hit["n"]
            else:
                hw_valid[index, k] = valid
                hw_normal[index, k] = hit["n"]
        for k, query in enumerate(got["wheel_rays"]):
            hit = query.get("hit")
            if hit is None:
                continue
            attrs = hit.get("a") or {}
            wheel_valid[index, k] = 1
            wheel_point[index, k] = hit["p"]
            wheel_normal[index, k] = hit["n"]
            wheel_surface[index, k] = surface_code(attrs.get("surface"))
            wheel_road_factor[index, k] = road_factor_from_tag(attrs.get("surface"))
            wheel_rail[index, k] = rail_code(attrs.get("rail"), rail_ids)
            wheel_obstacle[index, k] = 1 if hit.get("obs") else 0
            wheel_aux[index, k] = hit["aux"]
            wheel_sv[index, k] = hit["sv"]

    device = "cuda"

    def t(array, dtype=torch.float32):
        return torch.tensor(np.ascontiguousarray(array), device=device, dtype=dtype)

    def out(*dims, dtype=torch.float32):
        return torch.empty(dims, device=device, dtype=dtype)

    outputs = {
        "force": out(lanes, 3), "torque": out(lanes, 3),
        "right": out(lanes, 3), "forward": out(lanes, 3), "up": out(lanes, 3),
        "gravity": out(lanes, 3), "special_normal": out(lanes, 3),
        "speed_forward": out(lanes), "speed_right": out(lanes),
        "speed_up": out(lanes), "speed_body": out(lanes),
        "contact": out(lanes), "mr": out(lanes), "hw": out(lanes),
        "grounded": out(lanes), "hit": out(lanes, 4), "normals": out(lanes, 4, 3),
        "compression": out(lanes, 4), "delta": out(lanes, 4),
        "average_normal": out(lanes, 3), "surface_velocity": out(lanes, 3),
        "aux": out(lanes, 3), "surface": out(lanes, dtype=torch.int32),
        "road_factor": out(lanes),
        "rail": out(lanes), "rail_id": out(lanes, dtype=torch.int32),
        "obstacle": out(lanes), "rising": out(lanes), "landing": out(lanes),
        "shock": out(lanes), "free": out(lanes),
    }
    inputs = [pos, right, forward, up, vel, staged_force, staged_torque,
              old_compression, half_w, half_l, raw_h, scale_x, scale_y,
              wheel_position, visual_mode, cached, prev_contact, prev_landing,
              prev_shock, prev_free, prev_gravity, prev_special, mr_match, hw_match,
              mr_valid, mr_normal, hw_valid, hw_normal, wheel_valid, wheel_point,
              wheel_normal, wheel_surface, wheel_road_factor, wheel_rail, wheel_obstacle,
              wheel_aux, wheel_sv]

    start = 0
    while start < lanes:
        stop = min(start + args.chunk, lanes)
        width = stop - start
        tensor_inputs = [t(a[start:stop], torch.int32 if a.dtype == np.int32 else torch.float32)
                         for a in inputs]
        tensor_outputs = []
        for key in ("force", "torque", "right", "forward", "up", "gravity",
                    "special_normal", "speed_forward", "speed_right", "speed_up",
                    "speed_body", "contact", "mr", "hw", "grounded", "hit", "normals",
                    "compression", "delta", "average_normal", "surface_velocity", "aux",
                    "surface", "road_factor", "rail", "rail_id", "obstacle", "rising", "landing",
                    "shock", "free"):
            tensor_outputs.append(outputs[key][start:stop])
        pre_kernel[(1,)](*(tensor_inputs + tensor_outputs), N=width)
        start = stop
    torch.cuda.synchronize()

    bad = 0
    np_out = {k: v.cpu().numpy() for k, v in outputs.items()}
    bad += report("body.right", np_out["right"], np.array([r["right"] for r in ref]), count)
    bad += report("body.forward", np_out["forward"], np.array([r["forward"] for r in ref]), count)
    bad += report("body.up", np_out["up"], np.array([r["up"] for r in ref]), count)
    bad += report("gravity", np_out["gravity"], np.array([r["gravity"] for r in ref]), count)
    bad += report("special_normal", np_out["special_normal"],
                  np.array([r["special_normal"] for r in ref]), count)
    bad += report("force", np_out["force"], np.array([r["force"] for r in ref]), count)
    bad += report("torque", np_out["torque"], np.array([r["torque"] for r in ref]), count)
    bad += report("speeds", np.stack([np_out["speed_forward"], np_out["speed_right"],
                                     np_out["speed_up"], np_out["speed_body"]], axis=1),
                  np.array([r["speeds"] for r in ref]), count)
    bad += report("contact flags", np.stack([np_out["contact"], np_out["mr"], np_out["hw"],
                                            np_out["rising"], np_out["landing"],
                                            np_out["shock"], np_out["free"]], axis=1),
                  np.array([r["contact"] for r in ref]).astype(np.float32), count)
    bad += report("wheels.hit", np_out["hit"], np.array([r["hit"] for r in ref]), count)
    bad += report("wheels.normals", np_out["normals"], np.array([r["normals"] for r in ref]), count)
    bad += report("wheels.compression", np_out["compression"],
                  np.array([r["compression"] for r in ref]), count)
    bad += report("wheels.delta", np_out["delta"], np.array([r["delta"] for r in ref]), count)
    bad += report("wheels.grounded", np_out["grounded"],
                  np.array([r["grounded"] for r in ref]), count)
    bad += report("average_normal", np_out["average_normal"],
                  np.array([r["average_normal"] for r in ref]), count)
    bad += report("surface_velocity", np_out["surface_velocity"],
                  np.array([r["surface_velocity"] for r in ref]), count)
    bad += report("aux", np_out["aux"], np.array([r["aux"] for r in ref]), count)
    bad += report("surface", np_out["surface"].astype(np.float32),
                  np.array([[r["surface"]] for r in ref], dtype=np.float32), count)
    bad += report("rail", np_out["rail"], np.array([r["rail"] for r in ref]), count)
    bad += report("rail_id", np_out["rail_id"].astype(np.float32),
                  np.array([[r["rail_id"]] for r in ref], dtype=np.float32), count)
    bad += report("obstacle", np_out["obstacle"], np.array([r["obstacle"] for r in ref]), count)
    print(f"{count} substeps, {'ALL EXACT' if bad == 0 else f'{bad} field groups differ'}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
