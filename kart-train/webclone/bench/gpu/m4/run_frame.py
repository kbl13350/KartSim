"""Continuous 200-frame replay: GPU substeps + host frame/control layer.

All physics substeps (pre / forces / gauges / collision / orientation) run on
the GPU.  The per-frame settle functions from physref (frame_header/pre/end,
post_frame) stay on the host, per the agreed control-layer split.

The trace supplies the recorded queries and inputs, so this closes the substep
state machine over 1600 consecutive substeps without per-substep CPU sync.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import time

import numpy as np
import torch
import triton

sys.path.insert(0, ".")
sys.path.insert(0, "m2")

from k_collision import collision_kernel  # noqa: E402
from k_drag_integrate import drag_integrate_kernel  # noqa: E402
from frame_end_vec import Dual, frame_end as vec_frame_end  # noqa: E402
from frame_pre_vec import frame_pre as vec_frame_pre  # noqa: E402
from post_frame_vec import Anim, post_frame as vec_post_frame  # noqa: E402
from k_frame import post_pre_kernel, shock_kernel, timer_kernel  # noqa: E402
from k_gauge import post_gauge_kernel, pre_gauge_kernel  # noqa: E402
from k_longitudinal import longitudinal_kernel  # noqa: E402
from k_orientation import orientation_kernel  # noqa: E402
from k_pack import (  # noqa: E402
    ANG, AVG_N, AUX, BLOCK as PACK_BLOCK, COMP, DELTA, EXTRA, FLAGS, FORWARD,
    GRAVITY, GROUNDED, HIT, NORMALS, NUMBERS, OBSTACLE, POS, RAIL, RIGHT, SIZE,
    SPECIAL_N, STAGED_F, STAGED_T, SURFACE, SV, UP, VEL, pack_state_kernel,
)
from k_pre import MAX_SAMPLES, pre_kernel  # noqa: E402
from k_steering import steering_kernel  # noqa: E402
from k_suspension import suspension_kernel  # noqa: E402
from physref import (  # noqa: E402
    PageInput, QueryStream, V3, f, frame_end, frame_header, frame_pre, keys_for,
    load_state, load_vehicle, post_frame, scan_special_road,
)
from road_factor import from_tag as road_factor_from_tag  # noqa: E402

SURFACE_CODES = {None: 0, "MR": 1, "HW": 2, "dirt": 3, "slip": 4, "bcharge": 5,
                 "점프": 6, "리셋": 7}
SURFACE_NAMES = {v: k for k, v in SURFACE_CODES.items()}


def code(value):
    return SURFACE_CODES.get(value, 9)


def plan_substep(vehicle, item):
    load_state(vehicle, item["before"], item["before"]["state"])
    q = QueryStream(item["queries"])
    kmh = vehicle.runtime.cachedDisplaySpeedKmh
    scan_special_road(vehicle, q)
    scan_at = q.at
    cnt = 25 if kmh <= 50 else 18 if kmh <= 100 else 14 if kmh <= 180 else 10
    if scan_at == 1 + cnt and vehicle.runtime.mrContact:
        special = "MR"
    elif scan_at == 2 + cnt and vehicle.runtime.hwContact:
        special = "HW"
    else:
        special = None
    special_rays = []
    if special == "MR":
        special_rays = item["queries"][1:1 + cnt]
    elif special == "HW":
        special_rays = item["queries"][2:2 + cnt]
    wheel_rays = item["queries"][scan_at:scan_at + 4]
    obb = item["queries"][scan_at + 4]
    if obb["k"] != "obb":
        raise RuntimeError("expected obb query")
    total = len(item["queries"])
    rec_count = total - (scan_at + 5)
    hits = item["after"]["wheels"]["hit"]
    grounded = item["after"]["wheels"]["grounded"]
    contacts = sum(1 for x in hits if x)
    rec_valid = [0, 0, 0, 0]
    rec_hit = [0, 0, 0, 0]
    if grounded and contacts not in (0, 4):
        unhit = [i for i in range(4) if not hits[i]]
        for slot, wheel in enumerate(unhit):
            rec_valid[wheel] = 1
            if slot < rec_count:
                rec_hit[wheel] = 1 if item["queries"][scan_at + 5 + slot].get("hit") else 0
    return special, special_rays, wheel_rays, obb, rec_valid, rec_hit


class Device:
    def __init__(self, trace, frames_limit, envs=1):
        self.dev = "cuda"
        self.envs = envs
        self.trace = trace
        self.tuning = trace["tuning"]
        self.shape = trace["collisionShape"]
        self.subs = trace["substeps"]
        self.ends = [f for f in trace["frames"] if f["kind"] == "end"]
        if frames_limit:
            self.ends = self.ends[:frames_limit]
        self.n_frames = len(self.ends)
        self.n_sub = self.n_frames * 8

        self.vehicle, _ = load_vehicle(trace.get("__path__", ""))
        first = self.subs[0]["before"]
        load_state(self.vehicle, first, first["state"])
        b, w, r = first["body"], first["wheels"], first["runtime"]

        def t(value, dtype=torch.float32):
            return torch.tensor(np.asarray(value, dtype=np.float32),
                                device=self.dev, dtype=dtype)

        def rep(x):
            return x.expand(envs, *x.shape[1:]).contiguous() if envs > 1 else x

        self.n_pack = t([float(r["numbers"].get(str(i), 0.0)) for i in range(90)]).reshape(90, 1)
        self.f_pack = t([float(r["flags"].get(str(i), 0)) for i in range(34)]).reshape(34, 1)
        if envs > 1:
            self.n_pack = self.n_pack.expand(90, envs).contiguous()
            self.f_pack = self.f_pack.expand(34, envs).contiguous()
        self.s = {
            "pos": t([b["position"]["x"], b["position"]["y"], b["position"]["z"]]).reshape(1, 3),
            "vel": t([b["linearVelocity"]["x"], b["linearVelocity"]["y"], b["linearVelocity"]["z"]]).reshape(1, 3),
            "ang": t([b["angularVelocity"]["x"], b["angularVelocity"]["y"], b["angularVelocity"]["z"]]).reshape(1, 3),
            "right": t([b["right"]["x"], b["right"]["y"], b["right"]["z"]]).reshape(1, 3),
            "forward": t([b["forward"]["x"], b["forward"]["y"], b["forward"]["z"]]).reshape(1, 3),
            "up": t([b["up"]["x"], b["up"]["y"], b["up"]["z"]]).reshape(1, 3),
            "hit": t(w["hit"]).reshape(1, 4),
            "normals": t([[n["x"], n["y"], n["z"]] for n in w["normals"]]).reshape(1, 4, 3),
            "comp": t(w["compression"]).reshape(1, 4),
            "delta": t(w["compressionDelta"]).reshape(1, 4),
            "avg_n": t([w["averageNormal"]["x"], w["averageNormal"]["y"], w["averageNormal"]["z"]]).reshape(1, 3),
            "sv": t([w["surfaceVelocity"]["x"], w["surfaceVelocity"]["y"], w["surfaceVelocity"]["z"]]).reshape(1, 3),
            "aux": t([w["auxiliaryDirection"]["x"], w["auxiliaryDirection"]["y"], w["auxiliaryDirection"]["z"]]).reshape(1, 3),
            "grounded": t([1.0 if w["grounded"] else 0.0]),
            "obstacle": t([1.0 if w["obstacleRayHit"] else 0.0]),
            "surface": torch.tensor([code((w.get("roadAttrs") or {}).get("surface"))],
                                    device=self.dev, dtype=torch.int32),
            "road_factor": t([road_factor_from_tag((w.get("roadAttrs") or {}).get("surface"))]),
            "rail": t([1.0 if w.get("rail") else 0.0]),
            "rail_id": torch.tensor([0], device=self.dev, dtype=torch.int32),
            "force": t([r["stagedExternalForce"][k] for k in "xyz"]).reshape(1, 3),
            "torque": t([r["stagedExternalTorque"][k] for k in "xyz"]).reshape(1, 3),
            "extra": t([r["integrationExtraForce"][k] for k in "xyz"]).reshape(1, 3),
            "gravity": t([r["gravity"][k] for k in "xyz"]).reshape(1, 3),
            "special_n": t([r["specialNormal"][k] for k in "xyz"]).reshape(1, 3),
            "n": {i: self.n_pack[i] for i in range(90)},
            "f": {i: self.f_pack[i] for i in range(34)},
        }
        if envs > 1:
            for key, value in list(self.s.items()):
                if not isinstance(value, dict):
                    self.s[key] = rep(value)
        self.staged_f = self.s["force"].clone()
        self.staged_t = self.s["torque"].clone()
        self.s["staged_f"] = self.staged_f
        self.s["staged_t"] = self.staged_t

        self.shape_c = {
            "half_w": t([self.shape["rawHalfWidth"]]),
            "half_l": t([self.shape["rawHalfLength"]]),
            "raw_h": t([self.shape["rawHeight"]]),
            "sx": t([self.shape["scaleX"]]),
            "sy": t([self.shape["scaleY"]]),
        }
        self.wheel_pos = t([f(self.tuning["wheelPosition"])])
        self.visual_mode = torch.zeros(1, device=self.dev, dtype=torch.int32)
        self.zero = torch.zeros(1, device=self.dev)
        self.one = torch.ones(1, device=self.dev)
        self.now_i = torch.tensor([int(float(self.s["n"][19][0].item()))],
                                  device=self.dev, dtype=torch.int64).expand(envs).contiguous()
        self.moto_i = torch.tensor([int(float(self.s["n"][26][0].item()))],
                                   device=self.dev, dtype=torch.int64).expand(envs).contiguous()

        # ---- per-substep recorded payloads ----
        # Full-length arrays stay resident; the kernels read an 8-row staging
        # window so that one captured graph can replay any frame.
        subs = self.subs[: self.n_sub]
        full = {
            "seconds": t([s["seconds"] for s in subs]),
            "fwd_in": t([s["input"]["forward"] for s in subs]),
            "rev_in": t([s["input"]["reverse"] for s in subs]),
            "raw_steer": t([s["input"]["rawSteer"] for s in subs]),
            "inverted": t([1.0 if s["input"]["steeringInverted"] else 0.0 for s in subs]),
        }
        kmax = max([len(q["hits"] or []) for s in subs for q in s["queries"]
                    if q["k"] == "obb"] or [0])
        self.K = max(1, 1 << max(0, (kmax - 1).bit_length()))
        self.mr_match = np.zeros(len(subs), np.int32)
        self.hw_match = np.zeros(len(subs), np.int32)
        self.mr_valid = np.zeros((len(subs), MAX_SAMPLES), np.int32)
        self.mr_norm = np.zeros((len(subs), MAX_SAMPLES, 3), np.float32)
        self.hw_valid = np.zeros((len(subs), MAX_SAMPLES), np.int32)
        self.hw_norm = np.zeros((len(subs), MAX_SAMPLES, 3), np.float32)
        self.w_valid = np.zeros((len(subs), 4), np.int32)
        self.w_point = np.zeros((len(subs), 4, 3), np.float32)
        self.w_normal = np.zeros((len(subs), 4, 3), np.float32)
        self.w_surface = np.zeros((len(subs), 4), np.int32)
        self.w_road_factor = np.ones((len(subs), 4), np.float32)
        self.w_rail = np.zeros((len(subs), 4), np.int32)
        self.w_obs = np.zeros((len(subs), 4), np.int32)
        self.w_aux = np.zeros((len(subs), 4, 3), np.float32)
        self.w_sv = np.zeros((len(subs), 4, 3), np.float32)
        self.obb_valid = np.zeros((len(subs), self.K), np.int32)
        self.obb_norm = np.zeros((len(subs), self.K, 3), np.float32)
        self.rec_valid = np.zeros((len(subs), 4), np.int32)
        self.rec_hit = np.zeros((len(subs), 4), np.int32)

        for k, item in enumerate(subs):
            special, srays, wrays, obb, rv, rh = plan_substep(self.vehicle, item)
            if special == "MR":
                self.mr_match[k] = 1
            elif special == "HW":
                self.hw_match[k] = 1
            for j, ray in enumerate(srays):
                hit = ray.get("hit")
                if not hit:
                    continue
                attrs = hit.get("a") or {}
                valid = 1 if (attrs.get("surface") or "").startswith(special) else 0
                if special == "MR":
                    self.mr_valid[k, j] = valid
                    self.mr_norm[k, j] = hit["n"]
                else:
                    self.hw_valid[k, j] = valid
                    self.hw_norm[k, j] = hit["n"]
            for j, ray in enumerate(wrays):
                hit = ray.get("hit")
                if not hit:
                    continue
                attrs = hit.get("a") or {}
                self.w_valid[k, j] = 1
                self.w_point[k, j] = hit["p"]
                self.w_normal[k, j] = hit["n"]
                self.w_surface[k, j] = code(attrs.get("surface"))
                self.w_road_factor[k, j] = road_factor_from_tag(attrs.get("surface"))
                self.w_rail[k, j] = 0
                self.w_obs[k, j] = 1 if hit.get("obs") else 0
                self.w_aux[k, j] = hit["aux"]
                self.w_sv[k, j] = hit["sv"]
            for j, hit in enumerate(obb.get("hits") or []):
                self.obb_valid[k, j] = 1
                self.obb_norm[k, j] = hit["n"]
            self.rec_valid[k] = rv
            self.rec_hit[k] = rh

        def tc(array):
            return torch.tensor(np.ascontiguousarray(array), device=self.dev)

        full.update({
            "mr_match": tc(self.mr_match),
            "hw_match": tc(self.hw_match),
            "mr_valid": tc(self.mr_valid),
            "mr_norm": tc(self.mr_norm),
            "hw_valid": tc(self.hw_valid),
            "hw_norm": tc(self.hw_norm),
            "w_valid": tc(self.w_valid),
            "w_point": tc(self.w_point),
            "w_normal": tc(self.w_normal),
            "w_surface": tc(self.w_surface),
            "w_road_factor": tc(self.w_road_factor),
            "w_rail": tc(self.w_rail),
            "w_obs": tc(self.w_obs),
            "w_aux": tc(self.w_aux),
            "w_sv": tc(self.w_sv),
            "obb_valid": tc(self.obb_valid),
            "obb_norm": tc(self.obb_norm),
            "rec_valid": tc(self.rec_valid),
            "rec_hit": tc(self.rec_hit),
        })
        self.full = full
        self.stage = {
            key: torch.zeros((8 * envs,) + tuple(value.shape[1:]),
                             device=self.dev, dtype=value.dtype)
            for key, value in full.items()
        }
        for key, value in self.stage.items():
            bare = key in ("seconds", "fwd_in", "rev_in", "raw_steer", "inverted")
            setattr(self, key if bare else "t_" + key, value)

        def const(key, default=0.0, boolean=False):
            v = self.tuning.get(key, default)
            if boolean:
                v = 1.0 if v else 0.0
            return t([float(v)])

        self.long_consts = [const("startForwardAccelSpeed"), const("transAccelFactor"),
                            const("boostAccelFactor"), const("driftBoostMulAccelFactor"),
                            const("dualMulAccelFactor"), const("instAccelFactor"),
                            const("wallCollGaugeMinVelBound"), const("driftEscapeForce"),
                            const("backwardAccel"), const("gripBrake"), const("slipBrake"),
                            const("useTransformBooster", 0.0, True)]
        self.steer_consts = [const("maxSteerDeg"), const("steerConstraint"),
                             const("frontGripFactor"), const("rearGripFactor"),
                             const("driftTrigFactor"), const("driftTrigTime"),
                             const("driftSlipFactor"), const("driftLeanFactor"),
                             const("steerLeanFactor"), const("cornerDrawFactor"),
                             const("driftMaxGauge", 1.0),
                             t([1.0 if self.tuning.get("motorcycleType") else 0.0])]
        self.mass = const("mass", 1.0)
        self.air = const("airFriction")
        self.spring = t([self.vehicle.runtime.suspensionSpring or 0.0])
        self.posd = t([self.vehicle.runtime.suspensionPositiveDamping or 0.0])
        self.negd = t([self.vehicle.runtime.suspensionNegativeDamping or 0.0])
        self.null3 = torch.zeros(1, 3, device=self.dev)
        self.mode0 = torch.zeros(1, device=self.dev, dtype=torch.int32)
        self.scratch3 = torch.empty(1, 3, device=self.dev)

        # Hoisted constants: allocating them per substep breaks graph capture.
        self.charge_boost_speed = t([float(self.tuning.get("chargeBoostBySpeed", 0.0))])
        self.auto_charge_low_speed = t([float(self.tuning.get("autoChargeLowSpeed", 0.0))])
        self.inst_accel_gauge_length = t([float(self.tuning.get("instAccelGaugeLength", 0.0))])
        self.charge_inst_by_grip = t([float(self.tuning.get("chargeInstAccelGaugeByGrip", 0.0))])
        self.charge_inst_by_boost = t([float(self.tuning.get("chargeInstAccelGaugeByBoost", 0.0))])
        self.charge_inst_by_boost_added = t([float(self.tuning.get("chargeInstAccelGaugeByBoostAdded", 0.0))])
        self.drift_gauge_factor = t([float(self.tuning.get("driftGaugeFactor", 1.0))])
        self.charge_boost_speed_added = t([float(self.tuning.get("chargeBoostBySpeedAdded", 0.0))])
        self.wall_coll_cooldown = t([float(self.tuning.get("wallCollGaugeCooldownTime", 0.0))])
        self.drift_gauge_reset = t([1.0 if self.tuning.get("driftGaugeReset") else 0.0])
        self.drift_gauge_preserve = t([float(self.tuning.get("driftGaguePreservePercent", 0.0))])
        self.wall_coll_min_vel = t([float(self.tuning.get("wallCollGaugeMinVelBound", 0.0))])
        self.inst_accel_cooldown = t([float(self.tuning.get("instAccelGaugeCooldownTime", 0.0))])
        self.inst_accel_min_vel = t([float(self.tuning.get("instAccelGaugeMinVelBound", 0.0))])

        if envs > 1:
            for name in ("wheel_pos", "visual_mode", "zero", "one", "mass", "air",
                         "spring", "posd", "negd", "null3", "mode0", "scratch3",
                         "charge_boost_speed", "auto_charge_low_speed",
                         "inst_accel_gauge_length", "charge_inst_by_grip",
                         "charge_inst_by_boost", "charge_inst_by_boost_added",
                         "drift_gauge_factor", "charge_boost_speed_added",
                         "wall_coll_cooldown", "drift_gauge_reset",
                         "drift_gauge_preserve", "wall_coll_min_vel",
                         "inst_accel_cooldown", "inst_accel_min_vel"):
                setattr(self, name, rep(getattr(self, name)))
            for name in ("half_w", "half_l", "raw_h", "sx", "sy"):
                self.shape_c[name] = rep(self.shape_c[name])
            self.long_consts = [rep(x) for x in self.long_consts]
            self.steer_consts = [rep(x) for x in self.steer_consts]

        self.pack = torch.empty(SIZE, device=self.dev)
        self.pack_host = torch.empty(SIZE, dtype=torch.float32, pin_memory=True)

        # Persistent host staging: one row per environment, allocated once so
        # the runtime views never have to be re-pointed between frames.
        self.host = {
            "num": np.zeros((envs, 90), dtype=np.float64),
            "flg": np.zeros((envs, 34), dtype=np.int64),
            "vel": np.zeros((envs, 3), dtype=np.float32),
            "ang": np.zeros((envs, 3), dtype=np.float32),
            "pos": np.zeros((envs, 3), dtype=np.float32),
            "fwd": np.zeros((envs, 3), dtype=np.float32),
            "up": np.zeros((envs, 3), dtype=np.float32),
            "grounded": np.zeros(envs, dtype=bool),
            "surface": np.zeros(envs, dtype=np.int32),
            "gravity": np.zeros((envs, 3), dtype=np.float32),
            "special": np.zeros((envs, 3), dtype=np.float32),
        }

    def read_state(self):
        """One kernel + one D2H returns every field the host layer consumes."""
        s = self.s
        pack_state_kernel[(1,)](
            s["pos"], s["vel"], s["ang"], s["right"], s["forward"], s["up"],
            s["normals"], s["comp"], s["delta"], s["hit"],
            s["avg_n"], s["sv"], s["aux"], s["grounded"], s["obstacle"],
            s["rail"], s["surface"], self.n_pack, self.f_pack,
            s["gravity"], s["special_n"], s["staged_f"], s["staged_t"], s["extra"],
            self.pack, BLOCK=PACK_BLOCK,
        )
        self.pack_host.copy_(self.pack, non_blocking=True)
        torch.cuda.current_stream().synchronize()
        return self.pack_host.tolist()

    def snapshot_packed(self):
        v = self.read_state()
        xyz = lambda o: dict(zip("xyz", v[o:o + 3]))
        body = {
            "position": xyz(POS), "linearVelocity": xyz(VEL),
            "angularVelocity": xyz(ANG), "right": xyz(RIGHT),
            "forward": xyz(FORWARD), "up": xyz(UP),
        }
        wheels = {
            "hit": [bool(x) for x in v[HIT:HIT + 4]],
            "normals": [xyz(NORMALS + 3 * i) for i in range(4)],
            "compression": v[COMP:COMP + 4],
            "compressionDelta": v[DELTA:DELTA + 4],
            "averageNormal": xyz(AVG_N),
            "surfaceVelocity": xyz(SV),
            "auxiliaryDirection": xyz(AUX),
            "grounded": bool(v[GROUNDED]),
            "obstacleRayHit": bool(v[OBSTACLE]),
            "roadAttrs": {},
            "rail": bool(v[RAIL]),
        }
        runtime = {
            "numbers": {str(i): v[NUMBERS + i] for i in range(90)},
            "flags": {str(i): int(v[FLAGS + i]) for i in range(34)},
            "gravity": xyz(GRAVITY),
            "specialNormal": xyz(SPECIAL_N),
            "stagedExternalForce": xyz(STAGED_F),
            "stagedExternalTorque": xyz(STAGED_T),
            "integrationExtraForce": xyz(EXTRA),
            "visualScaleA": {"x": 1.0, "y": 1.0, "z": 1.0},
            "suspensionSpring": float(self.spring.item()),
            "suspensionPositiveDamping": float(self.posd.item()),
            "suspensionNegativeDamping": float(self.negd.item()),
        }
        return {"body": body, "wheels": wheels, "runtime": runtime, "state": {}}

    def sync_to_host(self):
        """One batched D2H of everything the control layer reads."""
        h = self.host
        np.copyto(h["num"], self.n_pack.detach().cpu().numpy().T)
        np.copyto(h["flg"], self.f_pack.detach().cpu().numpy().T, casting="unsafe")
        for key, tensor in (("vel", "vel"), ("ang", "ang"), ("pos", "pos"),
                            ("fwd", "forward"), ("up", "up"),
                            ("gravity", "gravity"), ("special", "special_n")):
            np.copyto(h[key], self.s[tensor].detach().cpu().numpy())
        np.copyto(h["grounded"], self.s["grounded"].detach().cpu().numpy() > 0)
        np.copyto(h["surface"], self.s["surface"].detach().cpu().numpy())
        return h

    def upload_control(self, host, vehicles):
        self.n_pack.copy_(torch.from_numpy(
            np.ascontiguousarray(host["num"].T, dtype=np.float32)))
        self.f_pack.copy_(torch.from_numpy(
            np.ascontiguousarray(host["flg"].T, dtype=np.float32)))
        grav = np.array([[v.runtime.gravity.x, v.runtime.gravity.y, v.runtime.gravity.z]
                         for v in vehicles], dtype=np.float32)
        spec = np.array([[v.runtime.special_normal.x, v.runtime.special_normal.y,
                          v.runtime.special_normal.z] for v in vehicles], dtype=np.float32)
        self.s["gravity"].copy_(torch.from_numpy(grav))
        self.s["special_n"].copy_(torch.from_numpy(spec))

    def upload_runtime(self, vehicle):
        """Host-only fields: the frame settle never touches body or wheels."""
        r = vehicle.runtime
        self.n_pack.copy_(torch.tensor(
            [float(r.numbers[i]) for i in range(90)], dtype=torch.float32).reshape(90, self.envs))
        self.f_pack.copy_(torch.tensor(
            [float(r.flags[i]) for i in range(34)], dtype=torch.float32).reshape(34, self.envs))
        self.s["gravity"].copy_(torch.tensor(
            [r.gravity.x, r.gravity.y, r.gravity.z], dtype=torch.float32))
        self.s["special_n"].copy_(torch.tensor(
            [r.special_normal.x, r.special_normal.y, r.special_normal.z],
            dtype=torch.float32))

    def stage_frame(self, base):
        for key, stage in self.stage.items():
            src = self.full[key][base:base + 8]
            dst = stage.view((8, self.envs) + tuple(src.shape[1:]))
            dst.copy_(src.unsqueeze(1).expand_as(dst))

    def save_state(self):
        saved = {}
        for key, value in self.s.items():
            if isinstance(value, dict):
                saved[key] = {i: x.clone() for i, x in value.items()}
            else:
                saved[key] = value.clone()
        saved["now_i"] = self.now_i.clone()
        saved["moto_i"] = self.moto_i.clone()
        return saved

    def restore_state(self, saved):
        for key, value in saved.items():
            if key in ("now_i", "moto_i"):
                getattr(self, key).copy_(value)
            elif isinstance(value, dict):
                for i, x in value.items():
                    self.s[key][i].copy_(x)
            else:
                self.s[key].copy_(value)

    def capture(self):
        saved = self.save_state()
        self.stage_frame(0)
        stream = torch.cuda.Stream()
        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
            for _ in range(3):
                for off in range(8):
                    self.substep(off)
        torch.cuda.current_stream().wait_stream(stream)
        self.restore_state(saved)
        graph = torch.cuda.CUDAGraph()
        with torch.cuda.graph(graph):
            for off in range(8):
                self.substep(off)
        self.restore_state(saved)
        return graph

    # ------------------------------------------------------------------
    def active(self):
        return ((self.s["grounded"] > 0) | (self.s["f"][18] > 0) | (self.s["f"][19] > 0))

    def merge(self, active, index, out, old):
        self.s["n"][index].copy_(torch.where(active, out, old))

    def merge_f(self, active, index, out, old):
        self.s["f"][index].copy_(torch.where(active, out, old))

    def blend3(self, active, key, out):
        torch.where(active.unsqueeze(1), out, self.s[key], out=self.s[key])

    def substep(self, k):
        s = self.s
        sl = slice(k * self.envs, (k + 1) * self.envs)
        n, fl = s["n"], s["f"]
        timer_kernel[(1,)](self.seconds[sl], n[36], n[35], n[33], n[34],
                           n[36], n[35], n[33], n[34], N=self.envs)
        pre_kernel[(1,)](
            s["pos"], s["right"], s["forward"], s["up"], s["vel"],
            s["staged_f"], s["staged_t"], s["comp"],
            self.shape_c["half_w"], self.shape_c["half_l"], self.shape_c["raw_h"],
            self.shape_c["sx"], self.shape_c["sy"], self.wheel_pos,
            self.visual_mode, n[57],
            fl[20], fl[22], fl[23], fl[24], s["gravity"], s["special_n"],
            self.t_mr_match[sl], self.t_hw_match[sl],
            self.t_mr_valid[sl], self.t_mr_norm[sl], self.t_hw_valid[sl], self.t_hw_norm[sl],
            self.t_w_valid[sl], self.t_w_point[sl], self.t_w_normal[sl], self.t_w_surface[sl],
            self.t_w_road_factor[sl],
            self.t_w_rail[sl], self.t_w_obs[sl], self.t_w_aux[sl], self.t_w_sv[sl],
            s["force"], s["torque"], s["right"], s["forward"], s["up"],
            s["gravity"], s["special_n"], n[52], n[53], n[54], n[55],
            fl[20], fl[18], fl[19], s["grounded"], s["hit"], s["normals"],
            s["comp"], s["delta"], s["avg_n"], s["sv"], s["aux"],
            s["surface"], s["road_factor"], s["rail"], s["rail_id"], s["obstacle"],
            fl[21], fl[22], fl[23], fl[24], N=self.envs,
        )
        s["staged_f"].zero_()
        s["staged_t"].zero_()
        post_pre_kernel[(1,)](
            s["grounded"], fl[18], fl[19], self.mode0, s["rail"], n[63], s["surface"],
            fl[3], n[30], n[52], fl[0], fl[2], fl[1], fl[9], n[23],
            s["special_n"], s["force"],
            n[40], n[39],
            n[63], n[65], fl[27], fl[3], fl[0], fl[1], fl[9], fl[2], n[23], s["force"],
            N=self.envs,
        )
        active = self.active()
        e = self.envs
        o_f, o_t = torch.empty(e, 3, device=self.dev), torch.empty(e, 3, device=self.dev)
        suspension_kernel[(1,)](
            s["force"], s["torque"], s["up"], s["hit"], s["comp"], s["delta"],
            s["normals"], self.spring, self.posd, self.negd,
            self.shape_c["half_w"], self.shape_c["half_l"], s["gravity"], self.mass,
            self.seconds[sl], o_f, o_t, N=self.envs)
        self.blend3(active, "force", o_f)
        self.blend3(active, "torque", o_t)

        o_f = torch.empty(e, 3, device=self.dev)
        o_rev = torch.empty(e, device=self.dev)
        o_vel = torch.empty(e, 3, device=self.dev)
        longitudinal_kernel[(1,)](
            s["force"], s["avg_n"], s["special_n"], s["right"], s["forward"], s["up"],
            s["vel"], self.fwd_in[sl], self.rev_in[sl], n[40], n[39], n[35], n[50],
            n[52], n[53], n[55], n[57], n[56], n[88], n[22],
            torch.maximum(fl[12], fl[29]), fl[19], s["grounded"], fl[6], fl[2], fl[0],
            *self.long_consts, self.seconds[sl], o_f, o_rev, o_vel, N=self.envs)
        self.blend3(active, "force", o_f)
        torch.where(active, o_rev, n[22], out=n[22])
        self.blend3(active, "vel", o_vel)

        road_f = ((s["surface"] == 3).float() + 2.0 * (s["surface"] == 4).float())
        moto_pres = torch.empty(e, device=self.dev)
        o_f = torch.empty(e, 3, device=self.dev)
        o_t = torch.empty(e, 3, device=self.dev)
        steering_kernel[(1,)](
            s["force"], s["torque"], s["right"], s["forward"],
            self.seconds[sl], self.raw_steer[sl], self.inverted[sl], self.fwd_in[sl],
            s["ang"][:, 1].contiguous(), road_f, n[52], n[53], n[55], n[56],
            n[42], n[87], n[23], n[24], fl[2], fl[0], n[25], fl[10], n[33], n[34],
            n[35], n[36], fl[1], n[0], fl[4], n[1], n[2], n[3], n[21], n[30], n[28],
            n[31], n[32], n[29], fl[9], fl[13], self.now_i, self.moto_i, n[27], n[20],
            *self.steer_consts,
            o_f, o_t,
            n[24], n[23], fl[2], fl[0], n[25], n[33], n[34], n[35], n[36],
            fl[1], n[0], fl[4], n[1], n[2], n[3], n[21], n[30], n[28],
            n[31], n[32], n[29], fl[9], self.moto_i, n[27], moto_pres,
            active, n[26], N=self.envs)
        self.blend3(active, "force", o_f)
        self.blend3(active, "torque", o_t)

        pre_gauge_kernel[(1,)](
            n[62], self.seconds[sl], active, s["surface"], n[57], fl[20], n[35],
            fl[4], self.steer_consts[10],
            self.charge_boost_speed, self.auto_charge_low_speed,
            n[3], n[62], fl[7], n[3], N=self.envs)

        drag_integrate_kernel[(1,)](
            s["vel"], s["ang"], s["force"], s["torque"], s["extra"],
            n[41], n[43], n[86], s["road_factor"], self.air, self.mass,
            self.seconds[sl], s["grounded"], s["vel"], s["ang"], N=self.envs)

        post_gauge_kernel[(1,)](
            self.seconds[sl], self.mode0, self.mode0, s["grounded"], n[52], n[53],
            n[57], n[35], fl[16], fl[17], fl[4], fl[7], self.steer_consts[10],
            self.auto_charge_low_speed, self.inst_accel_gauge_length,
            self.charge_inst_by_grip, self.charge_inst_by_boost,
            self.charge_inst_by_boost_added, self.drift_gauge_factor,
            self.charge_boost_speed, self.charge_boost_speed_added,
            self.wall_coll_cooldown,
            n[11], n[12], n[13], n[19], n[7], fl[6], n[2], n[1], n[3],
            n[7], fl[6], n[2], n[1], n[3], n[11], n[12], N=self.envs)

        c_out = [torch.empty(e, device=self.dev) for _ in range(2)]
        collision_kernel[(1,)](
            s["right"], s["forward"], s["up"], s["vel"], s["ang"], s["sv"],
            self.t_obb_valid[sl], self.t_obb_norm[sl],
            self.fwd_in[sl], self.raw_steer[sl], self.inverted[sl],
            s["grounded"], fl[18], fl[19], s["hit"].sum(1).to(torch.int32), s["surface"], n[33], s["avg_n"],
            self.t_rec_valid[sl], self.t_rec_hit[sl],
            n[19], n[16], n[17], n[23], n[79], n[59], n[60], n[61],
            n[2], n[1], fl[9], fl[4], fl[8], fl[26], fl[25], fl[12], fl[0], fl[10],
            fl[16], fl[17],
            self.drift_gauge_reset, self.drift_gauge_preserve,
            n[13], n[15], n[9], n[10],
            self.wall_coll_cooldown, self.steer_consts[10], self.wall_coll_min_vel,
            self.inst_accel_cooldown, self.inst_accel_gauge_length, self.inst_accel_min_vel,
            n[57], self.seconds[sl], n[76], n[77], n[78], fl[30],
            s["vel"], s["ang"],
            n[23], n[79], n[59], n[60], n[61], n[2], n[1], fl[9], fl[4], fl[8],
            fl[26], fl[25], fl[10], n[16], n[17], n[13], n[15], n[9], n[10],
            n[76], n[77], n[78], fl[30], *c_out,
            N=self.envs, K=self.K)

        orientation_kernel[(1,)](
            s["pos"], s["vel"], s["ang"], s["right"], s["forward"], s["up"],
            self.mode0, fl[24], n[63], self.seconds[sl],
            s["pos"], s["ang"], s["right"], s["forward"], s["up"], N=self.envs)
        shock_kernel[(1,)](n[58], n[79], n[58], N=self.envs)

    # ------------------------------------------------------------------
    def snapshot(self):
        g = lambda key: self.s[key].detach().cpu().numpy().reshape(-1).tolist()
        body = {
            "position": dict(zip("xyz", g("pos"))),
            "linearVelocity": dict(zip("xyz", g("vel"))),
            "angularVelocity": dict(zip("xyz", g("ang"))),
            "right": dict(zip("xyz", g("right"))),
            "forward": dict(zip("xyz", g("forward"))),
            "up": dict(zip("xyz", g("up"))),
        }
        normals = self.s["normals"].detach().cpu().numpy().reshape(4, 3)
        comp = self.s["comp"].detach().cpu().numpy().reshape(-1)
        delta = self.s["delta"].detach().cpu().numpy().reshape(-1)
        wheels = {
            "hit": [bool(x) for x in self.s["hit"].detach().cpu().numpy().reshape(-1)],
            "normals": [dict(zip("xyz", n)) for n in normals],
            "compression": comp.tolist(),
            "compressionDelta": delta.tolist(),
            "averageNormal": dict(zip("xyz", g("avg_n"))),
            "surfaceVelocity": dict(zip("xyz", g("sv"))),
            "auxiliaryDirection": dict(zip("xyz", g("aux"))),
            "grounded": bool(float(self.s["grounded"].item())),
            "obstacleRayHit": bool(float(self.s["obstacle"].item())),
            "roadAttrs": {},
            "rail": bool(float(self.s["rail"].item())),
        }
        numbers = {str(i): float(self.s["n"][i].item()) for i in range(90)}
        flags = {str(i): int(float(self.s["f"][i].item())) for i in range(34)}
        runtime = {
            "numbers": numbers, "flags": flags,
            "gravity": dict(zip("xyz", g("gravity"))),
            "specialNormal": dict(zip("xyz", g("special_n"))),
            "stagedExternalForce": dict(zip("xyz", g("staged_f"))),
            "stagedExternalTorque": dict(zip("xyz", g("staged_t"))),
            "integrationExtraForce": dict(zip("xyz", g("extra"))),
            "visualScaleA": {"x": 1.0, "y": 1.0, "z": 1.0},
            "suspensionSpring": float(self.spring.item()),
            "suspensionPositiveDamping": float(self.posd.item()),
            "suspensionNegativeDamping": float(self.negd.item()),
        }
        return {"body": body, "wheels": wheels, "runtime": runtime, "state": {}}

    def upload(self, snap):
        def put(tensor, values):
            tensor.copy_(torch.tensor(values, device=self.dev, dtype=torch.float32))
        body = snap["body"]
        put(self.s["pos"], [body["position"][k] for k in "xyz"])
        put(self.s["vel"], [body["linearVelocity"][k] for k in "xyz"])
        put(self.s["ang"], [body["angularVelocity"][k] for k in "xyz"])
        put(self.s["right"], [body["right"][k] for k in "xyz"])
        put(self.s["forward"], [body["forward"][k] for k in "xyz"])
        put(self.s["up"], [body["up"][k] for k in "xyz"])
        numbers = snap["runtime"]["numbers"]
        flags = snap["runtime"]["flags"]
        for i in range(90):
            self.s["n"][i].fill_(float(numbers.get(str(i), 0.0)))
        for i in range(34):
            self.s["f"][i].fill_(float(flags.get(str(i), 0)))
        self.now_i.fill_(int(float(numbers.get("19", 0.0))))
        self.moto_i.fill_(int(float(numbers.get("26", 0.0))))
        put(self.s["gravity"], [snap["runtime"]["gravity"][k] for k in "xyz"])
        put(self.s["special_n"], [snap["runtime"]["specialNormal"][k] for k in "xyz"])
        put(self.s["staged_f"], [snap["runtime"]["stagedExternalForce"][k] for k in "xyz"])
        put(self.s["staged_t"], [snap["runtime"]["stagedExternalTorque"][k] for k in "xyz"])
        put(self.s["extra"], [snap["runtime"]["integrationExtraForce"][k] for k in "xyz"])


def zero(value: float) -> float:
    return value + 0.0 if value == 0 else value


def feed(digest, body):
    for key in ("position", "linearVelocity", "angularVelocity", "forward", "up"):
        vec = body[key]
        digest.update(struct.pack("<3d", zero(vec["x"]), zero(vec["y"]), zero(vec["z"])))


def compare_control(frame, label, v_num, v_flg, vehicle, limit=6):
    """Bitwise comparison of a vectorised stage against the scalar reference."""
    bad = 0
    for i in range(90):
        a = float(np.float32(v_num[0, i]))
        b = float(np.float32(vehicle.runtime.numbers[i]))
        if np.float32(a).view(np.uint32) != np.float32(b).view(np.uint32):
            bad += 1
            if bad <= limit:
                print(f"frame {frame} {label} num[{i}] vec {a!r} scalar {b!r}")
    for i in range(34):
        if int(v_flg[0, i]) != int(vehicle.runtime.flags[i]):
            bad += 1
            if bad <= limit:
                print(f"frame {frame} {label} flag[{i}] vec {int(v_flg[0, i])} "
                      f"scalar {int(vehicle.runtime.flags[i])}")
    return bad


def attach_rows(host, vehicles):
    """Point each runtime at its row once; sync_to_host overwrites in place."""
    for i, v in enumerate(vehicles):
        v.runtime.numbers = host["num"][i]
        v.runtime.flags = host["flg"][i]


def refresh_rows(host, vehicles, slot_template):
    """Reset the transient fields that load_state() would rebuild each frame.

    After frame_pre / frame_end / post_frame moved to the vectorised path the
    only consumer left is the key dispatcher, which reads numbers/flags plus
    ``wheels.surface``; body and gravity are no longer mirrored here.
    """
    for i, v in enumerate(vehicles):
        rt = v.runtime.__dict__
        rt["speed_slots"] = []
        rt["speed_slot_disabled"] = list(slot_template)
        rt["team_gauge_queue"] = []
        rt["animation_input"] = None
        rt["tachometer_normal_booster_duration"] = None
        rt["visual_scale_transition_anchor_ms"] = None
        v.wheels.grounded = bool(host["grounded"][i])
        v.wheels.surface = SURFACE_NAMES.get(int(host["surface"][i]))


def run_batch(state, trace, args, graph):
    """End-to-end N-environment frame loop: GPU substeps + scalar control per row."""
    import copy as _copy

    subs = trace["substeps"]
    ends = state.ends
    envs = state.envs
    vehicles = [state.vehicle] + [_copy.deepcopy(state.vehicle) for _ in range(envs - 1)]
    pages = []
    for _ in vehicles:
        page = PageInput()
        page.seed(subs[0]["input"], keys_for(trace["actions"][0]))
        pages.append(page)
    for v in vehicles:
        v.runtime.numbers = np.zeros(90, dtype=np.float64)
        v.runtime.flags = np.zeros(34, dtype=np.int64)

    digest, js_digest = hashlib.sha256(), hashlib.sha256()
    prev_now = subs[0]["now"]
    bad = 0
    host = state.sync_to_host()
    saved = [(float(host["num"][i, 40]), float(host["num"][i, 41])) for i in range(envs)]
    vec_cfg = type("VecCfg", (), {})()
    vec_cfg.item_mode = bool(state.vehicle.item_mode)
    vec_cfg.team_booster = bool(state.vehicle.team_booster)
    vec_cfg.dual = Dual(trace["tuning"], vec_cfg.item_mode,
                        bool(state.vehicle.dual_boost_auto),
                        bool(state.vehicle.dual_boost_auto_arm))
    post_cfg = type("PostCfg", (), {})()
    post_cfg.transform_auto_charge = bool(state.vehicle.visual.get("isTransformAutoCharge", False))
    post_cfg.auto_charge_low_speed = state.vehicle.visual.get("autoChargeLowSpeed", 0.0)
    post_cfg.transform_time = state.vehicle.visual.get("transformTime", 0.0)
    anim = Anim(state.vehicle, envs)
    slot_template = [False] * max(1, len(state.vehicle.runtime.speed_slot_disabled))
    attach_rows(host, vehicles)
    clock = time.perf_counter()
    for frame in range(state.n_frames):
        base = frame * 8
        now = subs[base]["now"]
        refresh_rows(host, vehicles, slot_template)
        if frame > 0:
            elapsed = now - prev_now
            inp = subs[base]["input"]
            keys = keys_for(trace["actions"][frame // 2])
            for i, v in enumerate(vehicles):
                pages[i].apply_keys(v, keys)
            num, flg = host["num"], host["flg"]
            num[:, 20] = float(inp.get("reverse", 0))
            num[:, 19] = float(int(now) & 0xFFFFFFFF)
            saved = [(float(num[i, 40]), float(num[i, 41])) for i in range(envs)]
            vec_frame_pre(num, flg, now, elapsed, host["grounded"],
                          host["surface"] == 6, trace["tuning"])
            state.upload_control(host, vehicles)

        state.stage_frame(base)
        if graph is not None:
            graph.replay()
        else:
            for off in range(8):
                state.substep(off)

        host = state.sync_to_host()
        got = {
            "position": dict(zip("xyz", host["pos"][0])),
            "linearVelocity": dict(zip("xyz", host["vel"][0])),
            "angularVelocity": dict(zip("xyz", host["ang"][0])),
            "forward": dict(zip("xyz", host["fwd"][0])),
            "up": dict(zip("xyz", host["up"][0])),
        }
        want = ends[frame]["snap"]["body"]
        diff = 0
        for key in ("position", "linearVelocity", "angularVelocity", "forward", "up"):
            gv = [got[key][k] for k in "xyz"]
            wv = [want[key][k] for k in "xyz"]
            if any(np.float32(a).view(np.uint32) != np.float32(b).view(np.uint32)
                   for a, b in zip(gv, wv)):
                diff += 1
        if diff:
            bad += 1
            print(f"frame {frame}: {diff} body vectors differ")
            for key in ("position", "linearVelocity", "angularVelocity", "forward", "up"):
                print(f"   {key}: got {[got[key][k] for k in 'xyz']} "
                      f"want {[want[key][k] for k in 'xyz']}")
            if bad >= 3:
                break
        feed(digest, got)
        feed(js_digest, want)

        refresh_rows(host, vehicles, slot_template)
        num, flg = host["num"], host["flg"]
        num[:, 40] = [s[0] for s in saved]
        num[:, 41] = [s[1] for s in saved]
        ai = vec_frame_end(num, flg, np.ascontiguousarray(host["vel"]), now,
                           trace["tuning"], vec_cfg)
        state.upload_control(host, vehicles)
        vec_post_frame(num, anim, ai, now, post_cfg)
        prev_now = now
    elapsed = time.perf_counter() - clock
    print(f"{state.n_frames - bad}/{state.n_frames} frames exact (env 0 of {envs})")
    print(f"js  trajectory hash {js_digest.hexdigest()}")
    print(f"py  trajectory hash {digest.hexdigest()}")
    if args.timing:
        print(f"end-to-end {elapsed*1e3:.1f} ms, {state.n_frames/elapsed:,.1f} frames/s, "
              f"{state.n_frames*envs/elapsed:,.0f} env-frames/s")
    return 0 if bad == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--frames", type=int, default=200)
    parser.add_argument("--check-from", type=int, default=-1)
    parser.add_argument("--timing", action="store_true")
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--graph", action="store_true",
                        help="capture the 8-substep block into a CUDA Graph")
    parser.add_argument("--envs", type=int, default=1,
                        help="replicate the trace across N environments (bench only)")
    parser.add_argument("--gate-frame-end", action="store_true",
                        help="compare the vectorised frame_end against the scalar one")
    parser.add_argument("--gate-frame-pre", action="store_true",
                        help="compare the vectorised frame_pre against the scalar one")
    parser.add_argument("--gate-post-frame", action="store_true",
                        help="compare the vectorised post_frame against the scalar one")
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    trace["__path__"] = args.trace
    state = Device(trace, args.frames, args.envs)
    graph = state.capture() if args.graph else None
    if args.envs > 1 and not args.bench:
        return run_batch(state, trace, args, graph)
    if args.bench:
        torch.cuda.synchronize()
        start = time.perf_counter()
        total = state.n_frames * 8
        for frame in range(state.n_frames):
            state.stage_frame(frame * 8)
            if graph is not None:
                graph.replay()
            else:
                for off in range(8):
                    state.substep(off)
        torch.cuda.synchronize()
        elapsed = time.perf_counter() - start
        mode = "cuda graph" if graph is not None else "eager launches"
        print(f"{total * state.envs:,} env-substeps in {elapsed*1e3:.1f} ms, "
              f"{total * state.envs/elapsed:,.0f} env-substeps/s "
              f"(envs={state.envs}, {mode}, no host frame layer)")
        return 0
    vehicle = state.vehicle
    subs = trace["substeps"]
    ends = state.ends
    digest = hashlib.sha256()
    js_digest = hashlib.sha256()
    bad = 0
    sub_time = 0.0
    saved = (float(state.s["n"][40].item()), float(state.s["n"][41].item()))
    prev_now = subs[0]["now"]
    vec_cfg = None
    gate_failures = 0
    post_anim = None
    post_cfg = None
    if args.gate_post_frame:
        post_cfg = type("PostCfg", (), {})()
        post_cfg.transform_auto_charge = bool(vehicle.visual.get("isTransformAutoCharge", False))
        post_cfg.auto_charge_low_speed = vehicle.visual.get("autoChargeLowSpeed", 0.0)
        post_cfg.transform_time = vehicle.visual.get("transformTime", 0.0)
        post_anim = Anim(vehicle, 1)
    if args.gate_frame_end:
        vec_cfg = type("VecCfg", (), {})()
        vec_cfg.item_mode = bool(vehicle.item_mode)
        vec_cfg.team_booster = bool(vehicle.team_booster)
        vec_cfg.dual = Dual(trace["tuning"], vec_cfg.item_mode,
                            bool(vehicle.dual_boost_auto), bool(vehicle.dual_boost_auto_arm))
    page = PageInput()
    page.seed(subs[0]["input"], keys_for(trace["actions"][0]))
    for frame in range(state.n_frames):
        base = frame * 8
        now = subs[base]["now"]
        if frame > 0:
            elapsed = now - prev_now
            inp = subs[base]["input"]
            snap = state.snapshot_packed()
            load_state(vehicle, snap, snap["state"])
            page.apply_keys(vehicle, keys_for(trace["actions"][frame // 2]))
            vehicle.runtime.currentReverseSnapshot = f(inp.get("reverse", 0))
            saved = (vehicle.runtime.liveForwardAccel, vehicle.runtime.liveDragFactor)
            vehicle.runtime.currentUpdateMs = float(int(now) & 0xFFFFFFFF)
            if args.gate_frame_pre:
                pre_num = np.array([vehicle.runtime.numbers[i] for i in range(90)],
                                   dtype=np.float64).reshape(1, 90)
                pre_flg = np.array([vehicle.runtime.flags[i] for i in range(34)],
                                   dtype=np.int64).reshape(1, 34)
                pre_grounded = np.array([bool(vehicle.wheels.grounded)])
                pre_jump = np.array([vehicle.wheels.surface == "점프"])
            frame_pre(vehicle, now, elapsed)
            if args.gate_frame_pre:
                v_num, v_flg = pre_num.copy(), pre_flg.copy()
                vec_frame_pre(v_num, v_flg, now, elapsed, pre_grounded, pre_jump,
                              trace["tuning"])
                if compare_control(frame, "frame_pre", v_num, v_flg, vehicle):
                    gate_failures += 1
                    if gate_failures >= 5:
                        print("frame_pre gate: too many failing frames")
                        return 1
            state.upload_runtime(vehicle)
        state.stage_frame(base)
        for off in range(8):
            index = base + off
            if graph is not None:
                if off:
                    continue
                tick = time.perf_counter() if args.timing else 0.0
                graph.replay()
                if args.timing:
                    torch.cuda.synchronize()
                    sub_time += time.perf_counter() - tick
                continue
            tick = time.perf_counter() if args.timing else 0.0
            if args.check_from >= 0 and index >= args.check_from:
                pre_snap = state.snapshot()
                want_pre = subs[index]["before"]["runtime"]
                for group in ("numbers", "flags"):
                    got_g = pre_snap["runtime"][group]
                    for key, value in want_pre[group].items():
                        if float(got_g.get(key, 0.0)) != float(value):
                            print(f"substep {index} pre {group}[{key}] got {got_g.get(key)} "
                                  f"want {value}")
                for vec in ("gravity", "specialNormal", "stagedExternalForce",
                            "stagedExternalTorque", "integrationExtraForce"):
                    got_v = [pre_snap["runtime"][vec][k] for k in "xyz"]
                    want_v = [want_pre[vec][k] for k in "xyz"]
                    if got_v != want_v:
                        print(f"substep {index} pre {vec} got {got_v} want {want_v}")
                got_w = pre_snap["wheels"]
                want_w = subs[index]["before"]["wheels"]
                for key in ("hit", "compression", "compressionDelta", "grounded",
                            "obstacleRayHit"):
                    if got_w[key] != want_w[key]:
                        print(f"substep {index} pre wheels.{key} got {got_w[key]} "
                              f"want {want_w[key]}")
                for key in ("averageNormal", "surfaceVelocity", "auxiliaryDirection"):
                    got_v = [got_w[key][k] for k in "xyz"]
                    want_v = [want_w[key][k] for k in "xyz"]
                    if got_v != want_v:
                        print(f"substep {index} pre wheels.{key} got {got_v} want {want_v}")
                if got_w["normals"] != want_w["normals"]:
                    print(f"substep {index} pre wheels.normals differ")
                prev = subs[index]["before"]
                prev_attrs = (prev["wheels"].get("roadAttrs") or {}).get("surface")
                if index > 0:
                    prev_attrs = (subs[index - 1]["after"]["wheels"].get("roadAttrs") or {}).get("surface")
                got_surface = int(state.s["surface"].item())
                if got_surface != code(prev_attrs):
                    print(f"substep {index} pre surface got {got_surface} want {code(prev_attrs)}")
                got_rail = bool(float(state.s["rail"].item()))
                if got_rail != bool(prev["wheels"].get("rail")):
                    print(f"substep {index} pre rail got {got_rail} want {prev['wheels'].get('rail')}")
            state.substep(off)
            if args.timing:
                torch.cuda.synchronize()
                sub_time += time.perf_counter() - tick
            if args.check_from >= 0 and index >= args.check_from:
                got_body = state.snapshot()["body"]
                want_body = subs[index]["after"]["body"]
                diff = []
                for key in ("position", "linearVelocity", "angularVelocity", "forward", "up"):
                    gv = [got_body[key][k] for k in "xyz"]
                    wv = [want_body[key][k] for k in "xyz"]
                    if any(np.float32(a).view(np.uint32) != np.float32(b).view(np.uint32)
                           for a, b in zip(gv, wv)):
                        diff.append((key, gv, wv))
                if diff:
                    print(f"substep {index} (frame {frame} off {off}) diverges")
                    for key, gv, wv in diff:
                        print(f"   {key}: got {gv} want {wv}")
                    return 1
        snap = state.snapshot_packed()
        load_state(vehicle, snap, snap["state"])
        if vec_cfg is not None:
            pre_num = np.array([vehicle.runtime.numbers[i] for i in range(90)],
                               dtype=np.float64).reshape(1, 90)
            pre_flg = np.array([vehicle.runtime.flags[i] for i in range(34)],
                               dtype=np.int64).reshape(1, 34)
            pre_vel = np.array([[snap["body"]["linearVelocity"][k] for k in "xyz"]],
                               dtype=np.float32)
        frame_end(vehicle, now, saved, 16)
        if vec_cfg is not None:
            v_num, v_flg = pre_num.copy(), pre_flg.copy()
            vec_frame_end(v_num, v_flg, pre_vel, now, trace["tuning"], vec_cfg)
            if compare_control(frame, "frame_end", v_num, v_flg, vehicle):
                gate_failures += 1
                if gate_failures >= 5:
                    print("frame_end gate: too many failing frames")
                    return 1
        want = ends[frame]["snap"]["body"]
        got = snap["body"]
        diff = 0
        for key in ("position", "linearVelocity", "angularVelocity", "forward", "up"):
            gv = [got[key][k] for k in "xyz"]
            wv = [want[key][k] for k in "xyz"]
            if any(np.float32(a).view(np.uint32) != np.float32(b).view(np.uint32)
                   for a, b in zip(gv, wv)):
                diff += 1
        if diff:
            bad += 1
            print(f"frame {frame}: {diff} body vectors differ")
            for key in ("position", "linearVelocity", "forward"):
                gv = [got[key][k] for k in "xyz"]
                wv = [want[key][k] for k in "xyz"]
                print(f"   {key}: got {gv} want {wv}")
            if bad >= 3:
                break
        feed(digest, got)
        feed(js_digest, want)
        state.upload_runtime(vehicle)
        if post_anim is not None:
            inp_ai = vehicle.runtime.animation_input
            pre_num = np.array([vehicle.runtime.numbers[i] for i in range(90)],
                               dtype=np.float64).reshape(1, 90)
            pre_flg = np.array([vehicle.runtime.flags[i] for i in range(34)],
                               dtype=np.int64).reshape(1, 34)
        post_frame(vehicle, now)
        if post_anim is not None:
            v_num, v_flg = pre_num.copy(), pre_flg.copy()
            if inp_ai is None:
                mask = np.zeros(1, dtype=bool)
                ai = {k: np.zeros(1) for k in ("physicsState", "displaySpeedKmh", "dualMode")}
            else:
                mask = np.ones(1, dtype=bool)
                ai = {k: np.array([float(inp_ai[k])])
                      for k in ("physicsState", "displaySpeedKmh", "dualMode")}
            vec_post_frame(v_num, post_anim, ai, now, post_cfg, mask)
            gate_bad = compare_control(frame, "post_frame", v_num, v_flg, vehicle)
            if int(post_anim.state[0]) != int(vehicle.animation.state):
                gate_bad += 1
                if gate_bad <= 6:
                    print(f"frame {frame} post_frame anim.state vec {int(post_anim.state[0])} "
                          f"scalar {int(vehicle.animation.state)}")
            if gate_bad:
                gate_failures += 1
                if gate_failures >= 5:
                    print("post_frame gate: too many failing frames")
                    return 1
        prev_now = now
    print(f"{state.n_frames - bad}/{state.n_frames} frames exact")
    if args.gate_frame_end or args.gate_frame_pre or args.gate_post_frame:
        print(f"control gates: {gate_failures} failing frames")
    print(f"js  trajectory hash {js_digest.hexdigest()}")
    print(f"py  trajectory hash {digest.hexdigest()}")
    if args.timing:
        total = state.n_frames * 8
        print(f"substep wall {sub_time*1e3:.1f} ms, {total/sub_time:,.0f} substeps/s "
              f"({state.n_frames/sub_time:,.1f} frames/s, N=1, host-driven)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

