"""Single-CUDA-context batched live environment.

The reference ``RlEnv`` steps one vehicle through scalar ``physref``.  This
batch keeps the same reward/observation contract but advances all environments
through the SoA ``LiveDevice`` kernels with one set of batched ray queries.
"""

from __future__ import annotations

import math
import time
import json

import numpy as np
from k_pack import FLAGS, NUMBERS
from live_device import LiveDevice
from obs_batch import observe_rays_batch
from physref import V3, keys_for
from post_frame_vec import Anim, post_frame as vec_post_frame
from rl_ref import OBS_DIM, RlEnv, RlOptions
from run_frame import Dual, refresh_rows
from frame_end_vec import frame_end as vec_frame_end
from frame_pre_vec import frame_pre as vec_frame_pre


class GpuBatch:
    def __init__(self, trace, meta, scene, grid, options: RlOptions, envs: int):
        self.trace = json.load(open(trace, encoding="utf-8"))
        self.trace["__path__"] = trace
        self.meta = meta
        self.scene = scene
        self.envs = envs
        self.refs = [
            RlEnv(trace, meta, scene, grid, RlOptions(**{**options.__dict__, "seed": options.seed + i}))
            for i in range(envs)
        ]
        self.vehicle = self.refs[0].vehicle
        self.device = LiveDevice(self.trace, scene, envs)
        self.device.capture_one()
        self.host = self.device.sync_to_host()
        self.vehicles = [ref.vehicle for ref in self.refs]
        self.timings = {name: 0.0 for name in
                        ("step", "physics", "sync", "vehicle", "frame_end",
                         "finish", "control", "observe", "reset")}
        self.pages = [ref.page for ref in self.refs]
        self.anim = Anim(self.vehicle, envs)
        cfg = type("VecCfg", (), {})()
        cfg.item_mode = bool(self.vehicle.item_mode)
        cfg.team_booster = bool(self.vehicle.team_booster)
        cfg.dual = Dual(self.trace["tuning"], cfg.item_mode,
                        bool(self.vehicle.dual_boost_auto),
                        bool(self.vehicle.dual_boost_auto_arm))
        self.vec_cfg = cfg
        post = type("PostCfg", (), {})()
        post.transform_auto_charge = bool(self.vehicle.visual.get("isTransformAutoCharge", False))
        post.auto_charge_low_speed = self.vehicle.visual.get("autoChargeLowSpeed", 0.0)
        post.transform_time = self.vehicle.visual.get("transformTime", 0.0)
        self.post_cfg = post
        self.slot_template = [False] * max(1, len(self.vehicle.runtime.speed_slot_disabled))
        self.drift_time = np.zeros(envs)
        self.saved = np.zeros((envs, 2), np.float32)
        for ref in self.refs:
            ref.defer_rays = True

    # ------------------------------------------------------------------
    def reset(self, force_official=None):
        obs = np.zeros((self.envs, OBS_DIM), dtype=np.float32)
        for i, ref in enumerate(self.refs):
            started = time.perf_counter()
            ref.defer_rays = False
            obs[i] = ref.reset(force_official)
            ref.defer_rays = True
            self.timings["reset"] += time.perf_counter() - started
            self.device.upload_env(i, ref.vehicle)
            self.drift_time[i] = 0.0
        self.host = self.device.sync_to_host()
        self.anim.state[:] = [ref.vehicle.animation.state for ref in self.refs]
        self.anim.entered[:] = [ref.vehicle.animation.entered_at for ref in self.refs]
        self.anim.override[:] = [ref.vehicle.animation.override for ref in self.refs]
        self.anim.last_physics[:] = [ref.vehicle.last_physics_state for ref in self.refs]
        return obs

    def _sync_vehicle(self, i, host):
        ref = self.refs[i]
        v = ref.vehicle
        b, r = v.body, v.runtime
        p = self.device.pack_env_np[i]
        right = p[9:12]
        forward = p[12:15]
        up = p[15:18]
        b.position = V3(float(host["pos"][i, 0]), float(host["pos"][i, 1]),
                        float(host["pos"][i, 2]))
        b.linear_velocity = V3(float(host["vel"][i, 0]), float(host["vel"][i, 1]),
                               float(host["vel"][i, 2]))
        b.angular_velocity = V3(float(host["ang"][i, 0]), float(host["ang"][i, 1]),
                                float(host["ang"][i, 2]))
        b.right = V3(float(right[0]), float(right[1]), float(right[2]))
        b.forward = V3(float(forward[0]), float(forward[1]), float(forward[2]))
        b.up = V3(float(up[0]), float(up[1]), float(up[2]))
        r.numbers = host["num"][i]
        r.flags = host["flg"][i]
        r.gravity = V3(float(host["gravity"][i, 0]), float(host["gravity"][i, 1]),
                       float(host["gravity"][i, 2]))
        r.special_normal = V3(float(host["special"][i, 0]),
                              float(host["special"][i, 1]),
                              float(host["special"][i, 2]))
        r.current_update_ms = float(host["num"][i, 19])
        capacity = max(float(v.tuning.get("driftMaxGauge", 1.0) or 1.0), 1.0)
        st = v.state
        st["x"], st["y"], st["z"] = b.position.x, b.position.y, b.position.z
        st["vx"], st["vy"], st["vz"] = (b.linear_velocity.x, b.linear_velocity.y,
                                        b.linear_velocity.z)
        st["heading"] = math.atan2(b.forward.x, b.forward.z)
        st["yawRate"] = b.angular_velocity.y
        st["right"] = {"x": b.right.x, "y": b.right.y, "z": b.right.z}
        st["forward"] = {"x": b.forward.x, "y": b.forward.y, "z": b.forward.z}
        st["up"] = {"x": b.up.x, "y": b.up.y, "z": b.up.z}
        st["forwardSpeed"] = float(r.localForwardSpeed)
        st["lateralSpeed"] = float(r.localRightSpeed)
        st["slipAngle"] = math.atan2(st["lateralSpeed"],
                                      abs(st["forwardSpeed"]) + 1e-4)
        st["steering"] = float(r.steeringAngle)
        st["boostGauge"] = min(capacity, float(r.committedGauge + r.pendingGauge)) / capacity
        st["driftEnergy"] = float(r.pendingGauge)
        st["boostTime"] = (float(r.stateRemainingMs) * 1e-3
                           if 1 <= float(r.physicsState) <= 11 else 0.0)
        drifting = bool(r.activeDrift or float(r.driftDecay) > 0 or r.oneSubstepDrift)
        st["drifting"] = drifting
        if drifting:
            self.drift_time[i] += 0.016
        else:
            self.drift_time[i] = 0.0
            st["driftDirection"] = 0
        st["driftTime"] = self.drift_time[i]
        v.animation.state = int(self.anim.state[i])

    # ------------------------------------------------------------------
    def step(self, actions):
        started = time.perf_counter()
        rewards = np.zeros(self.envs, np.float32)
        dones = np.zeros(self.envs, np.int32)
        finals = np.zeros((self.envs, OBS_DIM), np.float32)
        nexts = np.zeros((self.envs, OBS_DIM), np.float32)
        decoded = [None] * self.envs
        keys = [None] * self.envs
        inputs = [None] * self.envs
        wall = np.zeros(self.envs, bool)
        ended = [""] * self.envs
        rescued = np.zeros(self.envs, np.int32)
        active = np.ones(self.envs, bool)

        refresh_rows(self.host, self.vehicles, self.slot_template)
        control_at = time.perf_counter()
        for i, ref in enumerate(self.refs):
            action, dec, key = ref.begin_action(int(actions[i]))
            decoded[i], keys[i] = dec, key
            ref.page.apply_keys(ref.vehicle, key)
            inputs[i] = ref.page.acc.snapshot()
        self.timings["control"] += time.perf_counter() - control_at

        for frame in range(self.refs[0].options.repeat):
            frame_now = np.array([ref.now for ref in self.refs], dtype=np.float64)
            for i, ref in enumerate(self.refs):
                if not active[i]:
                    continue
                ref.now += 16.0
                frame_now[i] = ref.now
                inp = inputs[i]
                self.host["num"][i, 19] = float(int(ref.now) & 0xFFFFFFFF)
                self.host["num"][i, 20] = float(inp.get("reverse", 0))
            self.saved[:] = self.host["num"][:, 40:42]
            pre_at = time.perf_counter()
            vec_frame_pre(self.host["num"], self.host["flg"],
                          frame_now,
                          16.0, self.host["grounded"],
                          self.host["surface"] == 6, self.trace["tuning"])
            self.device.upload_control(self.host, self.vehicles)
            self.device.set_input(
                np.array([inp["forward"] for inp in inputs], np.float32),
                np.array([inp["reverse"] for inp in inputs], np.float32),
                np.array([inp["rawSteer"] for inp in inputs], np.float32),
                np.array([1.0 if inp["steeringInverted"] else 0.0 for inp in inputs], np.float32))
            self.timings["control"] += time.perf_counter() - pre_at
            physics_at = time.perf_counter()
            self.device.run_frame()
            self.timings["physics"] += time.perf_counter() - physics_at
            sync_at = time.perf_counter()
            self.host = self.device.sync_to_host()
            self.timings["sync"] += time.perf_counter() - sync_at
            vehicle_at = time.perf_counter()
            for i, ref in enumerate(self.refs):
                if not active[i]:
                    continue
                self._sync_vehicle(i, self.host)
                p = ref.vehicle.body.position
                ref.route = ref.meta.update_route(
                    ref.route, ref._last_position, [p.x, p.y, p.z])
                ref.vehicle.state["trackProgress"] = ref.route["distance"]
                ref._last_position = [p.x, p.y, p.z]
                wall[i] |= bool(self.host["flg"][i, 25])
            refresh_rows(self.host, self.vehicles, self.slot_template)
            num, flg = self.host["num"], self.host["flg"]
            num[:, 40] = self.saved[:, 0]
            num[:, 41] = self.saved[:, 1]
            ai = vec_frame_end(num, flg, np.ascontiguousarray(self.host["vel"]),
                               frame_now, self.trace["tuning"], self.vec_cfg)
            self.device.upload_control(self.host, self.vehicles)
            vec_post_frame(num, self.anim, ai, frame_now, self.post_cfg)
            self.device.upload_control(self.host, self.vehicles)
            self.timings["vehicle"] += time.perf_counter() - vehicle_at
            for i, ref in enumerate(self.refs):
                if not active[i]:
                    continue
                ref.vehicle.animation.state = int(self.anim.state[i])
                frame_ended, frame_rescued = ref.check_frame(wall[i])
                rescued[i] += frame_rescued
                if frame_rescued:
                    self.device.upload_pose(i, ref.vehicle)
                if frame_ended:
                    ended[i] = frame_ended
                    active[i] = False
            if not active.any():
                break

        finish_at = time.perf_counter()
        for i, ref in enumerate(self.refs):
            reward, done = ref.finish_action(0, decoded[i], bool(wall[i]),
                                             ended[i], int(rescued[i]))
            rewards[i], dones[i] = reward, done
        self.timings["finish"] += time.perf_counter() - finish_at
        obs_at = time.perf_counter()
        observe_rays_batch(self.refs, self.refs[0].grid)
        self.timings["observe"] += time.perf_counter() - obs_at
        for i, ref in enumerate(self.refs):
            finals[i] = ref.obs
        reset_at = time.perf_counter()
        did_reset = False
        for i, ref in enumerate(self.refs):
            if dones[i]:
                did_reset = True
                ref.defer_rays = False
                ref.reset()
                ref.defer_rays = True
                self.device.upload_env(i, ref.vehicle)
                self.anim.state[i] = ref.vehicle.animation.state
                self.anim.entered[i] = ref.vehicle.animation.entered_at
                self.anim.override[i] = ref.vehicle.animation.override
                self.anim.last_physics[i] = ref.vehicle.last_physics_state
                self.drift_time[i] = 0.0
            nexts[i] = ref.obs
        self.timings["reset"] += time.perf_counter() - reset_at
        if did_reset:
            self.host = self.device.sync_to_host()
        self.timings["step"] += time.perf_counter() - started
        return rewards, dones, finals, nexts

    def observe(self):
        return np.stack([ref.obs for ref in self.refs])
