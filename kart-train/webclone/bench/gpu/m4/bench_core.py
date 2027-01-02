"""CUDA Graph benchmark for the bit-exact SoA core.

This measures the kernels already ported in M2/M3:
  ray query + OBB query + suspension + longitudinal + steering/tire
  + drag/integrate + position/orientation.

It is not a full tick benchmark: rebuild/probe/collision/gauge/frame stages are
still CPU in the reference path.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
import triton

HERE = Path(__file__).resolve().parent
GPU = HERE.parent
sys.path.insert(0, str(GPU))
sys.path.insert(0, str(GPU / "m2"))
sys.path.insert(0, str(GPU / "m3"))

from k_drag_integrate import drag_integrate_kernel  # noqa: E402
from k_longitudinal import longitudinal_kernel  # noqa: E402
from k_orientation import orientation_kernel  # noqa: E402
from k_steering import steering_kernel  # noqa: E402
from k_suspension import suspension_kernel  # noqa: E402
from query import obb_kernel, ray_kernel  # noqa: E402


def scalar(value, n, dtype=np.float32):
    return np.full(n, value, dtype=dtype)


def vector(values, n):
    return np.tile(np.asarray(values, dtype=np.float32), (n, 1))


def tensor(array, dtype=torch.float32):
    return torch.tensor(np.ascontiguousarray(array), device="cuda", dtype=dtype)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--tris", required=True)
    parser.add_argument("--envs", default="1,16,256")
    parser.add_argument("--replays", type=int, default=200)
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    tris = json.load(open(args.tris, encoding="utf-8"))["triangles"]
    first = trace["substeps"][0]
    b = first["before"]["body"]
    w = first["before"]["wheels"]
    r = first["before"]["runtime"]
    tuning = trace["tuning"]
    shape = trace["collisionShape"]

    tri = np.array([t[:9] for t in tris], dtype=np.float32).reshape(-1, 3, 3)
    tri_a = tri[:, 0]
    tri_ab = (tri[:, 1] - tri[:, 0]).astype(np.float32)
    tri_ac = (tri[:, 2] - tri[:, 0]).astype(np.float32)
    tri_b = tri[:, 1]
    tri_c = tri[:, 2]
    tri_ny = np.abs(np.array([t[9] for t in tris], dtype=np.float32))
    tri_count = tri.shape[0]
    tri_a_pad = np.vstack([tri_a, np.zeros((1, 3), np.float32)])
    tri_ab_pad = np.vstack([tri_ab, np.zeros((1, 3), np.float32)])
    tri_ac_pad = np.vstack([tri_ac, np.zeros((1, 3), np.float32)])
    tri_ny_pad = np.concatenate([tri_ny, np.zeros(1, np.float32)])

    def number(index):
        return float(r["numbers"][str(index)])

    def flag(index):
        return 1.0 if r["flags"][str(index)] else 0.0

    results = []
    for n in [int(x) for x in args.envs.split(",") if x]:
        # ---- query inputs ----
        rays = [q for q in first["queries"] if q["k"] == "ray"]
        ray_width = 19
        ray_idx = np.zeros((len(rays) * n, ray_width), dtype=np.int32)
        ray_origin = np.zeros((len(rays) * n, 3), dtype=np.float32)
        ray_move = np.zeros((len(rays) * n, 3), dtype=np.float32)
        ray_walls = np.zeros(len(rays) * n, dtype=np.int32)
        for e in range(n):
            for j, q in enumerate(rays):
                row = e * len(rays) + j
                ray_idx[row, :] = (np.arange(ray_width) + j * 17) % tri_count
                ray_origin[row] = q["o"]
                ray_move[row] = q["m"]
                ray_walls[row] = 1 if q["w"] else 0
        ray_fraction = torch.empty(len(rays) * n, device="cuda", dtype=torch.float32)
        ray_index = torch.empty(len(rays) * n, device="cuda", dtype=torch.int32)
        ray_a_t = tensor(tri_a_pad)
        ray_ab_t = tensor(tri_ab_pad)
        ray_ac_t = tensor(tri_ac_pad)
        ray_ny_t = tensor(tri_ny_pad)
        ray_idx_t = tensor(ray_idx, torch.int32)
        ray_origin_t = tensor(ray_origin)
        ray_move_t = tensor(ray_move)
        ray_walls_t = tensor(ray_walls, torch.int32)

        boxes = [q for q in first["queries"] if q["k"] == "obb"]
        box_values = np.zeros((n, 15), dtype=np.float32)
        box = boxes[0]["box"] if boxes else {
            "center": {"x": 0, "y": 0, "z": 0},
            "axes": [{"x": 1, "y": 0, "z": 0}, {"x": 0, "y": 1, "z": 0},
                     {"x": 0, "y": 0, "z": 1}],
            "halfExtents": [1, 1, 1],
        }
        axes = box["axes"]
        box_values[:] = [
            box["center"]["x"], box["center"]["y"], box["center"]["z"],
            axes[0]["x"], axes[0]["y"], axes[0]["z"],
            axes[1]["x"], axes[1]["y"], axes[1]["z"],
            axes[2]["x"], axes[2]["y"], axes[2]["z"],
            box["halfExtents"][0], box["halfExtents"][1], box["halfExtents"][2],
        ]
        obb_idx = np.tile(np.arange(tri_count, dtype=np.int32), (n, 1))
        obb_valid = np.ones_like(obb_idx)
        obb_out = torch.empty((n, tri_count), device="cuda", dtype=torch.int32)
        obb_a_t = tensor(tri_a)
        obb_b_t = tensor(tri_b)
        obb_c_t = tensor(tri_c)
        obb_idx_t = tensor(obb_idx, torch.int32)
        obb_valid_t = tensor(obb_valid, torch.int32)
        obb_box_t = tensor(box_values)

        # ---- suspension inputs ----
        sus_force = tensor(vector([0, 0, 0], n))
        sus_torque = tensor(vector([0, 0, 0], n))
        sus_up = tensor(vector([b["up"]["x"], b["up"]["y"], b["up"]["z"]], n))
        sus_hit = tensor(vector([1.0 if x else 0.0 for x in w["hit"]], n))
        sus_comp = tensor(vector(w["compression"], n))
        sus_delta = tensor(vector(w["compressionDelta"], n))
        sus_normals = tensor(
            np.tile(np.array([[x["x"], x["y"], x["z"]] for x in w["normals"]],
                             dtype=np.float32).reshape(1, 12), (n, 1)))
        sus_spring = tensor(scalar(r["suspensionSpring"], n))
        sus_pos = tensor(scalar(r["suspensionPositiveDamping"], n))
        sus_neg = tensor(scalar(r["suspensionNegativeDamping"], n))
        sus_hw = tensor(scalar(shape["rawHalfWidth"], n))
        sus_hl = tensor(scalar(shape["rawHalfLength"], n))
        sus_gravity = tensor(vector([r["gravity"]["x"], r["gravity"]["y"],
                                     r["gravity"]["z"]], n))
        sus_mass = tensor(scalar(tuning["mass"], n))
        sus_seconds = tensor(scalar(first["seconds"], n))
        sus_out_f = torch.empty((n, 3), device="cuda", dtype=torch.float32)
        sus_out_t = torch.empty((n, 3), device="cuda", dtype=torch.float32)

        # ---- longitudinal inputs ----
        lon_avg = tensor(vector([w["averageNormal"]["x"], w["averageNormal"]["y"],
                                 w["averageNormal"]["z"]], n))
        lon_special = tensor(vector([r["specialNormal"]["x"], r["specialNormal"]["y"],
                                     r["specialNormal"]["z"]], n))
        lon_right = tensor(vector([b["right"]["x"], b["right"]["y"], b["right"]["z"]], n))
        lon_forward = tensor(vector([b["forward"]["x"], b["forward"]["y"],
                                     b["forward"]["z"]], n))
        lon_up = tensor(vector([b["up"]["x"], b["up"]["y"], b["up"]["z"]], n))
        lon_vel = tensor(vector([b["linearVelocity"]["x"], b["linearVelocity"]["y"],
                                 b["linearVelocity"]["z"]], n))
        lon_fwd = tensor(scalar(first["input"]["forward"], n))
        lon_rev = tensor(scalar(first["input"]["reverse"], n))
        lon_live = tensor(scalar(number(40), n))
        lon_drive = tensor(scalar(number(39), n))
        lon_ps = tensor(scalar(number(35), n))
        lon_anim = tensor(scalar(number(50), n))
        lon_fs = tensor(scalar(number(52), n))
        lon_rs = tensor(scalar(number(53), n))
        lon_body_speed = tensor(scalar(number(55), n))
        lon_kmh = tensor(scalar(number(57), n))
        lon_mass_g = tensor(scalar(number(56), n))
        lon_draft = tensor(scalar(number(88), n))
        lon_reverse = tensor(scalar(number(22), n))
        lon_locked = tensor(scalar(1.0 if (flag(12) or flag(29)) else 0.0, n))
        lon_hw = tensor(scalar(flag(19), n))
        lon_grounded = tensor(scalar(1.0 if w["grounded"] else 0.0, n))
        lon_instant = tensor(scalar(flag(6), n))
        lon_one = tensor(scalar(flag(2), n))
        lon_active = tensor(scalar(flag(0), n))
        const_keys = (
            "startForwardAccelSpeed", "transAccelFactor", "boostAccelFactor",
            "driftBoostMulAccelFactor", "dualMulAccelFactor", "instAccelFactor",
            "wallCollGaugeMinVelBound", "driftEscapeForce", "backwardAccel",
            "gripBrake", "slipBrake",
        )
        lon_consts = [tensor(scalar(tuning.get(k, 0.0), n)) for k in const_keys]
        lon_transform = tensor(scalar(1.0 if tuning.get("useTransformBooster") else 0.0, n))
        lon_seconds = tensor(scalar(first["seconds"], n))
        lon_out_f = torch.empty((n, 3), device="cuda", dtype=torch.float32)
        lon_out_rev = torch.empty(n, device="cuda", dtype=torch.float32)
        lon_out_vel = torch.empty((n, 3), device="cuda", dtype=torch.float32)

        # ---- steering inputs ----
        st = {
            "force": torch.empty((n, 3), device="cuda", dtype=torch.float32),
            "torque": torch.empty((n, 3), device="cuda", dtype=torch.float32),
        }
        st_inputs = [
            tensor(vector([b["right"]["x"], b["right"]["y"], b["right"]["z"]], n)),
            tensor(vector([b["forward"]["x"], b["forward"]["y"], b["forward"]["z"]], n)),
            tensor(scalar(first["seconds"], n)),
            tensor(scalar(first["input"]["rawSteer"], n)),
            tensor(scalar(1.0 if first["input"]["steeringInverted"] else 0.0, n)),
            tensor(scalar(first["input"]["forward"], n)),
            tensor(scalar(b["angularVelocity"]["y"], n)),
            tensor(scalar(0.0, n)),
            tensor(scalar(number(52), n)),
            tensor(scalar(number(53), n)),
            tensor(scalar(number(55), n)),
            tensor(scalar(number(56), n)),
            tensor(scalar(number(42), n)),
            tensor(scalar(number(87), n)),
            tensor(scalar(number(23), n)),
            tensor(scalar(number(24), n)),
            tensor(scalar(flag(2), n)),
            tensor(scalar(flag(0), n)),
            tensor(scalar(number(25), n)),
            tensor(scalar(flag(10), n)),
            tensor(scalar(number(33), n)),
            tensor(scalar(number(34), n)),
            tensor(scalar(number(35), n)),
            tensor(scalar(number(36), n)),
            tensor(scalar(flag(1), n)),
            tensor(scalar(number(0), n)),
            tensor(scalar(flag(4), n)),
            tensor(scalar(number(1), n)),
            tensor(scalar(number(2), n)),
            tensor(scalar(number(3), n)),
            tensor(scalar(number(21), n)),
            tensor(scalar(number(30), n)),
            tensor(scalar(number(28), n)),
            tensor(scalar(number(31), n)),
            tensor(scalar(number(32), n)),
            tensor(scalar(number(29), n)),
            tensor(scalar(flag(9), n)),
            tensor(scalar(flag(13), n)),
            tensor(scalar(number(19), n), torch.int64),
            tensor(scalar(number(26), n), torch.int64),
            tensor(scalar(number(27), n)),
            tensor(scalar(0.0, n)),
            tensor(scalar(tuning["maxSteerDeg"], n)),
            tensor(scalar(tuning["steerConstraint"], n)),
            tensor(scalar(tuning["frontGripFactor"], n)),
            tensor(scalar(tuning["rearGripFactor"], n)),
            tensor(scalar(tuning["driftTrigFactor"], n)),
            tensor(scalar(tuning["driftTrigTime"], n)),
            tensor(scalar(tuning["driftSlipFactor"], n)),
            tensor(scalar(tuning["driftLeanFactor"], n)),
            tensor(scalar(tuning["steerLeanFactor"], n)),
            tensor(scalar(tuning["cornerDrawFactor"], n)),
            tensor(scalar(tuning["driftMaxGauge"], n)),
            tensor(scalar(0.0, n)),
        ]
        st_outputs = [
            torch.empty((n, 3), device="cuda", dtype=torch.float32),
            torch.empty((n, 3), device="cuda", dtype=torch.float32),
        ] + [torch.empty(n, device="cuda", dtype=torch.float32) for _ in range(25)]

        # ---- drag/integrate + orientation ----
        di_vel = tensor(vector([b["linearVelocity"]["x"], b["linearVelocity"]["y"],
                                b["linearVelocity"]["z"]], n))
        di_ang = tensor(vector([b["angularVelocity"]["x"], b["angularVelocity"]["y"],
                                b["angularVelocity"]["z"]], n))
        di_extra = tensor(vector([r["integrationExtraForce"]["x"],
                                  r["integrationExtraForce"]["y"],
                                  r["integrationExtraForce"]["z"]], n))
        di_live = tensor(scalar(number(41), n))
        di_scale = tensor(scalar(number(43), n))
        di_catch = tensor(scalar(number(86), n))
        di_road = tensor(scalar(1.0, n))
        di_air = tensor(scalar(tuning["airFriction"], n))
        di_mass = tensor(scalar(tuning["mass"], n))
        di_seconds = tensor(scalar(first["seconds"], n))
        di_apply = tensor(scalar(1.0 if w["grounded"] else 0.0, n))
        di_out_v = torch.empty((n, 3), device="cuda", dtype=torch.float32)
        di_out_a = torch.empty((n, 3), device="cuda", dtype=torch.float32)

        or_pos = tensor(vector([b["position"]["x"], b["position"]["y"],
                                b["position"]["z"]], n))
        or_right = tensor(vector([b["right"]["x"], b["right"]["y"], b["right"]["z"]], n))
        or_forward = tensor(vector([b["forward"]["x"], b["forward"]["y"],
                                    b["forward"]["z"]], n))
        or_up = tensor(vector([b["up"]["x"], b["up"]["y"], b["up"]["z"]], n))
        or_mode = tensor(scalar(0.0, n))
        or_free = tensor(scalar(flag(24), n))
        or_motion = tensor(scalar(number(63), n))
        or_seconds = tensor(scalar(first["seconds"], n))
        or_out_pos = torch.empty((n, 3), device="cuda", dtype=torch.float32)
        or_out_ang = torch.empty((n, 3), device="cuda", dtype=torch.float32)
        or_out_right = torch.empty((n, 3), device="cuda", dtype=torch.float32)
        or_out_forward = torch.empty((n, 3), device="cuda", dtype=torch.float32)
        or_out_up = torch.empty((n, 3), device="cuda", dtype=torch.float32)

        def query_stage():
            ray_kernel[(triton.cdiv(len(rays) * n, 128),)](
                ray_a_t, ray_ab_t, ray_ac_t, ray_ny_t, ray_idx_t,
                ray_origin_t, ray_move_t, ray_walls_t,
                ray_fraction, ray_index, len(rays) * n, S=ray_width, BLOCK=128,
                PHYSICS_VERSION=trace.get("physicsVersion", 1))
            obb_kernel[(triton.cdiv(n * tri_count, 128),)](
                obb_a_t, obb_b_t, obb_c_t, obb_idx_t, obb_valid_t,
                obb_box_t, obb_out, n * tri_count, S=tri_count, BLOCK=128)

        def force_stage():
            suspension_kernel[(1,)](
                sus_force, sus_torque, sus_up, sus_hit, sus_comp, sus_delta,
                sus_normals, sus_spring, sus_pos, sus_neg, sus_hw, sus_hl,
                sus_gravity, sus_mass, sus_seconds, sus_out_f, sus_out_t, N=n)
            longitudinal_kernel[(1,)](
                sus_out_f, lon_avg, lon_special, lon_right, lon_forward, lon_up,
                lon_vel, lon_fwd, lon_rev, lon_live, lon_drive, lon_ps, lon_anim,
                lon_fs, lon_rs, lon_body_speed, lon_kmh, lon_mass_g, lon_draft,
                lon_reverse, lon_locked, lon_hw, lon_grounded, lon_instant,
                lon_one, lon_active, *lon_consts, lon_transform, lon_seconds,
                lon_out_f, lon_out_rev, lon_out_vel, N=n)
            steering_kernel[(1,)](
                lon_out_f, sus_out_t, *st_inputs,
                st_outputs[0], st_outputs[1], *st_outputs[2:], N=n)

        def integrate_stage():
            drag_integrate_kernel[(1,)](
                di_vel, di_ang, st_outputs[0], st_outputs[1], di_extra,
                di_live, di_scale, di_catch, di_road, di_air,
                di_mass, di_seconds, di_apply, di_out_v, di_out_a, N=n)
            orientation_kernel[(1,)](
                or_pos, di_out_v, di_out_a, or_right, or_forward, or_up,
                or_mode, or_free, or_motion, or_seconds,
                or_out_pos, or_out_ang, or_out_right, or_out_forward, or_out_up, N=n)

        def run():
            query_stage()
            force_stage()
            integrate_stage()

        for _ in range(10):
            run()
        torch.cuda.synchronize()

        start = torch.cuda.Event(enable_timing=True)
        end = torch.cuda.Event(enable_timing=True)
        start.record()
        for _ in range(20):
            run()
        end.record()
        torch.cuda.synchronize()
        eager_ms = start.elapsed_time(end) / 20

        graph = torch.cuda.CUDAGraph()
        with torch.cuda.graph(graph):
            run()
        torch.cuda.synchronize()
        start.record()
        for _ in range(args.replays):
            graph.replay()
        end.record()
        torch.cuda.synchronize()
        graph_ms = start.elapsed_time(end) / args.replays

        results.append((n, eager_ms, graph_ms))
        print(f"envs={n:4d}  eager={eager_ms * 1000:9.1f} us  "
              f"graph={graph_ms * 1000:9.1f} us  "
              f"graph_ticks/s={n / (graph_ms * 1e-3):12.0f}")
        for name, fn in (("query", query_stage), ("forces", force_stage),
                         ("integrate", integrate_stage)):
            for _ in range(5):
                fn()
            torch.cuda.synchronize()
            start.record()
            for _ in range(100):
                fn()
            end.record()
            torch.cuda.synchronize()
            print(f"  {name:10s} {start.elapsed_time(end) / 100 * 1000:9.1f} us")

    print("\nported core only (query + suspension/longitudinal/steering + "
          "drag/integrate + orientation)")
    for n, eager_ms, graph_ms in results:
        print(f"  {n:4d} envs: {graph_ms * 1000:9.2f} us/tick, "
              f"{n * 1000 / graph_ms:12.0f} env-ticks/s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
