"""Zero-Copy Full GPU-Resident Vectorized RL Environment (``GpuVecEnv``).

Keeps the entire KartSim decision step on the GPU:
- Action decoding (0..95 flat IDs or 5-head ``[steer, accel, drift, boost, exceed]``)
  + ``finishDriftGuard``
- ``PageInput`` edge-triggered driving command dispatch (rocket start, drift
  chords, instant boost, normal/team nitro, dual boost, exceed/charger)
- ``frame_pre`` + ``LiveDevice`` 8-substep CUDA Graph physics + ``frame_end``
  + ``update_mode_inventory`` + ``post_frame`` (``KartAnimation``)
- GPU route gate crossing, polyline projection, glitched-rewind repair,
  ``follow()`` potential & shortcut bonuses, hazards/rescue, and KSV pace/line
- GPU 30 m ground probe + 11-ray x 15-step terrain-following lidar & drop probe
- Full 82-float observation assembly + auto-reset on CUDA with zero PCIe syncs
"""

from __future__ import annotations

import copy
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import torch
import triton

M4_DIR = Path(__file__).resolve().parent
GPU_DIR = M4_DIR.parent
for _p in (M4_DIR, GPU_DIR / "m3", GPU_DIR / "m2", GPU_DIR):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)

from k_fused_substep import FlatSnapshotTable  # noqa: E402
from k_obs_rl import (  # noqa: E402
    GpuKsvRef,
    GpuRayGrid,
    GpuTrackMeta,
    OBS_DIM,
    OBS_V2_DIM,
    V19_MACRO_CFG_DIM,
    V19_M_CUT_L,
    V19_M_CUT_R,
    V19_M_DRIFT_L,
    V19_M_DRIFT_POP_L,
    V19_M_DRIFT_POP_R,
    V19_M_DRIFT_R,
    V19_M_GATE_TRACK,
    V19_M_KUAILA_L_MID,
    V19_M_KUAILA_L_TIGHT,
    V19_M_KUAILA_L_WIDE,
    V19_M_KUAILA_R_MID,
    V19_M_KUAILA_R_TIGHT,
    V19_M_KUAILA_R_WIDE,
    V19_M_KUAILA_STRAIGHT,
    V19_M_NUDGE_L,
    V19_M_NUDGE_R,
    V19_M_SEED_HINT,
    V19_M_STEER_L,
    V19_M_STEER_R,
    V19_M_STRAIGHT,
    V19_M_TAP_L,
    V19_M_TAP_R,
    V19_OV_BOTH,
    V19_OV_EXCEED,
    V19_OV_KEEP,
    V19_OV_NITRO,
    assign_shared_rng_kernel,
    car_obs_only_kernel,
    decode_actions_kernel,
    decode_want_keys_kernel,
    fill_obs_history_kernel,
    finish_and_car_obs_kernel,
    frame_begin_kernel,
    frame_begin_ordered_kernel,
    frame_end_post_kernel,
    reset_envs_kernel,
    route_and_check_kernel,
    shift_obs_history_kernel,
    snapshot_v2_before_kernel,
    solver_fast_tail_kernel,
    substep_drift_time_kernel,
    v19_init_k_accum_kernel,
    v19_macro_step_kernel,
    v19_post_tick_accum_kernel,
    v19_stage_wk_tick_kernel,
    stage_ordered_want_keys_kernel,
    ordered_prev_steer_kernel,
    ordered_decode_pulse_kernel,
    v2_shaping_kernel,
)
from live_device import LiveDevice  # noqa: E402
from live_queries import Scene, surface_code_from_tag  # noqa: E402
from physref import NEXT_ANIM_STATE, V3, f as f32, load_state, load_vehicle, vec3  # noqa: E402
from rl_ref import (  # noqa: E402
    CREEP_TICKS,
    MISSING_GROUND_GRACE_TICKS,
    RlEnv,
    RlOptions,
    STALL_TICKS,
    decisions_for,
)
from road_factor import from_tag as road_factor_from_tag  # noqa: E402
from run_frame import SURFACE_CODES  # noqa: E402
from track_meta import TrackMeta  # noqa: E402

N_ACTIONS = 96
ENV_BLOCK = 128
_VALID_ENV_BLOCKS = (32, 64, 128, 256)


def resolve_env_block(device: torch.device | str | None = None, override: int | None = None) -> int:
    """Select Triton ENV_BLOCK for GpuVecEnv kernels (override > KART_GPU_ENV_BLOCK > arch auto).

    On many-SM architectures (e.g. Blackwell sm_120 188-SM, or any GPU with >=140 SMs),
    defaults to 64 so 4,096 envs spawn 64 blocks/slot (384 blocks across 6 PPO slots) for
    full SM wave saturation. On Ampere A100 (108 SMs) and smaller GPUs, defaults to 128.
    """
    if override is not None:
        blk = int(override)
        if blk not in _VALID_ENV_BLOCKS:
            raise ValueError(f"Unsupported env_block={blk}; expected one of {_VALID_ENV_BLOCKS}")
        return blk
    raw = str(os.environ.get("KART_GPU_ENV_BLOCK", "")).strip()
    if raw:
        try:
            blk = int(raw)
        except ValueError as exc:
            raise ValueError(f"Invalid KART_GPU_ENV_BLOCK={raw!r}; expected one of {_VALID_ENV_BLOCKS}") from exc
        if blk not in _VALID_ENV_BLOCKS:
            raise ValueError(f"Unsupported KART_GPU_ENV_BLOCK={blk}; expected one of {_VALID_ENV_BLOCKS}")
        return blk
    if torch.cuda.is_available():
        dev = torch.device("cuda" if device is None else device)
        props = torch.cuda.get_device_properties(dev)
        if props.multi_processor_count >= 140 or (props.major, props.minor) >= (12, 0):
            return 64
    return ENV_BLOCK


def _pack_vehicle_template(vehicle, device: torch.device) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Pack a ``physref.Vehicle`` into ``(vec71, num90, flg34)`` float32 CUDA tensors."""
    b = vehicle.body
    w = vehicle.wheels
    r = vehicle.runtime
    vec = np.zeros(71, dtype=np.float32)
    vec[0:3] = [b.position.x, b.position.y, b.position.z]
    vec[3:6] = [b.linear_velocity.x, b.linear_velocity.y, b.linear_velocity.z]
    vec[6:9] = [b.angular_velocity.x, b.angular_velocity.y, b.angular_velocity.z]
    vec[9:12] = [b.right.x, b.right.y, b.right.z]
    vec[12:15] = [b.forward.x, b.forward.y, b.forward.z]
    vec[15:18] = [b.up.x, b.up.y, b.up.z]
    vec[18:22] = [1.0 if x else 0.0 for x in w.hit]
    for wi, n in enumerate(w.normals):
        vec[22 + wi * 3 : 25 + wi * 3] = [n.x, n.y, n.z]
    vec[34:38] = list(w.compression)
    vec[38:42] = list(w.compression_delta)
    vec[42:45] = [w.average_normal.x, w.average_normal.y, w.average_normal.z]
    vec[45:48] = [w.surface_velocity.x, w.surface_velocity.y, w.surface_velocity.z]
    vec[48:51] = [w.auxiliary_direction.x, w.auxiliary_direction.y, w.auxiliary_direction.z]
    vec[51] = 1.0 if w.grounded else 0.0
    vec[52] = 1.0 if w.obstacle_ray_hit else 0.0
    vec[53] = float(surface_code_from_tag(w.surface))
    vec[54] = float(road_factor_from_tag(w.surface))
    vec[55] = 1.0 if w.rail else 0.0
    vec[56:59] = [r.gravity.x, r.gravity.y, r.gravity.z]
    vec[59:62] = [r.special_normal.x, r.special_normal.y, r.special_normal.z]
    vec[62:65] = [r.staged_external_force.x, r.staged_external_force.y, r.staged_external_force.z]
    vec[65:68] = [r.staged_external_torque.x, r.staged_external_torque.y, r.staged_external_torque.z]
    vec[68:71] = [r.integration_extra_force.x, r.integration_extra_force.y, r.integration_extra_force.z]

    num = np.array([float(r.numbers[i]) for i in range(90)], dtype=np.float32)
    flg = np.array([float(r.flags[i]) for i in range(34)], dtype=np.float32)
    return (
        torch.as_tensor(vec, device=device, dtype=torch.float32),
        torch.as_tensor(num, device=device, dtype=torch.float32),
        torch.as_tensor(flg, device=device, dtype=torch.float32),
    )


def _build_fresh_vehicle(base_vehicle, trace_doc: dict):
    """Build a fresh un-stepped ``Vehicle`` matching ``new D.AL(...)`` / ``freshVehicle``."""
    v = copy.deepcopy(base_vehicle)
    fresh_doc = trace_doc.get("freshVehicle")
    if isinstance(fresh_doc, dict):
        load_state(v, fresh_doc, fresh_doc.get("state") or {})
        rt_doc = fresh_doc.get("runtime") or {}
        if "eventScalePrimary" in rt_doc and rt_doc["eventScalePrimary"] is not None:
            v.runtime.event_scale_primary = vec3(rt_doc["eventScalePrimary"])
        return v

    # Fallback for legacy recorded trace JSON without freshVehicle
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
    r.massGravityForce = f32(f32(float(t.get("mass", 1.0))) * f32(9.8))
    r.gravity = V3(0.0, f32(-58.80000305175781), 0.0)
    r.special_normal = V3(0.0, 0.0, -0.0)
    r.contactWorking = True
    r.visual_scale_a = V3(1.0, 1.0, 1.0)
    r.event_scale_primary = V3(
        f32(float(v.shape.get("scaleX", 1.0))),
        f32(float(v.shape.get("scaleY", 1.0))),
        f32(float(v.shape.get("rawHeight", 1.0))),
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
    return v


class GpuVecEnv:
    """Zero-Copy CUDA vectorized KartSim RL environment scaling to 8,192+ envs."""

    def __init__(
        self,
        trace_or_init,
        meta: TrackMeta,
        scene: Scene,
        grid=None,
        options: RlOptions | None = None,
        envs: int = 64,
        device: str | torch.device = "cuda",
        *,
        tris_path: str | os.PathLike | None = None,
        cells_path: str | os.PathLike | None = None,
        js_parity: bool = True,
        shared_rng: bool = False,
        auto_reset: bool = True,
        dual_boost_auto: bool | None = None,
        want_keys_only: bool = False,
        obs_v2: bool | None = None,
        hist_frames: int | None = None,
        env_block: int | None = None,
    ):
        if envs <= 0:
            raise ValueError(f"envs must be >= 1, got {envs}")
        self.device = torch.device(device)
        if self.device.type != "cuda":
            raise ValueError(f"GpuVecEnv requires a CUDA device, got {self.device}")
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA is not available for GpuVecEnv")
        if self.device.index is None:
            self.device = torch.device("cuda", torch.cuda.current_device())

        self.options = options if options is not None else RlOptions()
        self.envs = int(envs)
        self.n = self.envs
        self.total = self.envs
        self.env_block = resolve_env_block(self.device, override=env_block)
        self.obs_v2 = bool(getattr(self.options, "obs_v2", False) if obs_v2 is None else obs_v2)
        self.hist_frames = max(1, int(getattr(self.options, "hist_frames", 1) if hist_frames is None else hist_frames))
        self.frame_obs_dim = OBS_V2_DIM if self.obs_v2 else OBS_DIM
        self.obs_dim = self.frame_obs_dim * self.hist_frames
        self._hist_block_d = 1 << (self.frame_obs_dim - 1).bit_length()
        self.n_actions = N_ACTIONS
        self.workers: list = []
        self.js_parity = bool(js_parity)
        self.shared_rng = bool(shared_rng)
        self.auto_reset = bool(auto_reset)

        if isinstance(trace_or_init, (str, os.PathLike)):
            trace_path = str(trace_or_init)
            with open(trace_path, encoding="utf-8") as fh:
                trace_doc = json.load(fh)
            trace_doc["__path__"] = trace_path
        elif isinstance(trace_or_init, dict):
            trace_doc = dict(trace_or_init)
        else:
            raise TypeError(f"Unsupported trace_or_init type: {type(trace_or_init)}")
        if options is None:
            self.options.physics_version = trace_doc.get("physicsVersion", 1)
        self.physics_version = self.options.physics_version
        template_version = trace_doc.get("physicsVersion", self.physics_version)
        if isinstance(template_version, bool) or template_version not in (1, 2) or template_version != self.physics_version:
            raise ValueError("GPU init template and environment physicsVersion differ")
        self.trace = trace_doc

        self.meta = meta
        self.lap_length = float(meta.lap_length)
        self.scene = scene

        # Build LiveDevice (8-substep CUDA Graph physics engine, captured after state tensors allocate)
        eff_tris = str(tris_path) if tris_path else getattr(scene, "_tris_path", None)
        self.live_device = LiveDevice(trace_doc, scene, self.envs, tris_path=eff_tris,
                                      physics_version=self.physics_version)

        # Build GPU RayGrid (prefer exact float64 vertices from tris/cells files when available)
        if isinstance(grid, GpuRayGrid):
            self.gpu_grid = copy.copy(grid)  # Per-env version, shared geometry.
        elif eff_tris and cells_path and os.path.isfile(eff_tris) and os.path.isfile(str(cells_path)):
            self.gpu_grid = GpuRayGrid.from_files(eff_tris, cells_path, device=self.device)
        elif grid is not None:
            self.gpu_grid = GpuRayGrid.from_ray_grid(grid, device=self.device)
        elif eff_tris and os.path.isfile(eff_tris):
            raise ValueError("GpuVecEnv needs either a RayGrid/GpuRayGrid or both tris_path and cells_path")
        else:
            raise ValueError("GpuVecEnv requires grid or (tris_path, cells_path)")

        self.gpu_grid.physics_version = self.physics_version

        # Build GPU TrackMeta & KSV reference tables (lapTarget always mirrors options.laps as in KartEnv)
        if self.options.laps is not None:
            self.meta.lap_target = int(self.options.laps)
        self.gpu_meta = GpuTrackMeta(self.meta, device=self.device)

        ksv_src = self.options.ksv_reference
        self.gpu_ksv = GpuKsvRef(ksv_src, device=self.device) if ksv_src else GpuKsvRef(None, device=self.device)

        # Vehicle / tuning scalar constants
        v_ref = self.live_device.vehicle
        tuning = trace_doc.get("tuning") or v_ref.tuning
        visual = trace_doc.get("visual") or v_ref.visual or {}
        self.item_mode = bool(trace_doc.get("itemMode", v_ref.item_mode))
        self.team_booster = bool(trace_doc.get("teamBooster", self.options.race_booster))
        self.team_direct = bool(trace_doc.get("teamBoosterDirect", self.options.race_speed == 4))
        srm = trace_doc.get("speedRaceMode", getattr(v_ref, "speed_race_mode", None))
        self.grip_mode = bool(isinstance(srm, dict) and srm.get("kind") == "grip")
        self.dual_enabled = bool(tuning.get("dualBoosterEnabled", False))
        if dual_boost_auto is not None:
            self.dual_auto = bool(dual_boost_auto)
            self.dual_auto_arm = bool(dual_boost_auto)
        else:
            self.dual_auto = bool(trace_doc.get("dualBoostAuto", getattr(v_ref, "dual_boost_auto", True)))
            self.dual_auto_arm = bool(trace_doc.get("dualBoostAutoArm", getattr(v_ref, "dual_boost_auto_arm", True)))

        if self.item_mode:
            self.slot_cap = max(1, int(tuning.get("itemSlotCapacity", 2) or 2))
        else:
            self.slot_cap = max(1, int(tuning.get("speedSlotCapacity", 2) or 2))

        self.drift_max_gauge = float(f32(float(tuning.get("driftMaxGauge", 1.0) or 1.0)))
        raw_dbt = tuning.get("driftBoostTick", 0.0) or 0.0
        self.drift_boost_tick = float(f32(f32(float(raw_dbt)) / f32(1000.0)) if raw_dbt else f32(0.5))
        self.normal_booster_time = float(f32(max(0.0, float(math.trunc(float(tuning.get("normalBoosterTime", 0.0) or 0.0))))))
        self.team_booster_time = float(f32(max(0.0, float(math.trunc(float(tuning.get("teamBoosterTime", 0.0) or 0.0))))))
        self.start_booster_time = float(f32(max(0.0, float(math.trunc(float(tuning.get("startBoosterTimeSpeed", 0.0) or 0.0))))))
        self.inst_gauge_len = float(f32(float(tuning.get("instAccelGaugeLength", 0.0) or 0.0)))
        self.inst_min_usable = float(f32(float(tuning.get("instAccelGaugeMinUsable", 0.0) or 0.0)))
        self.inst_cooldown_u32 = int(tuning.get("instAccelGaugeCooldownTime", 0) or 0) & 0xFFFFFFFF
        self.inst_min_vel_loss = float(f32(float(tuning.get("instAccelGaugeMinVelLoss", 0.0) or 0.0)))
        self.charge_wall = float(f32(float(tuning.get("chargeInstAccelGaugeByWall", 0.0) or 0.0)))
        self.charge_wall_added = float(f32(float(tuning.get("chargeInstAccelGaugeByWallAdded", 0.0) or 0.0)))
        self.charger_use_count_u32 = int(tuning.get("chargerSystemBoosterUseCount", 0) or 0) & 0xFFFFFFFF
        self.charger_use_time = float(f32(float(tuning.get("chargerSystemUseTime", 0.0) or 0.0)))
        self.charger_dur = max(1.0, float(tuning.get("chargerSystemUseTime", 0.0) or 0.0))
        self.dual_trans_low = float(f32(float(tuning.get("dualTransLowSpeed", 0.0) or 0.0)))
        self.dual_tick_min = float(f32(float(tuning.get("dualBoosterTickMin", 0.0) or 0.0)))
        self.dual_tick_max = float(f32(float(tuning.get("dualBoosterTickMax", 0.0) or 0.0)))
        self.wall_coll_cooldown_u32 = int(tuning.get("wallCollGaugeCooldownTime", 0) or 0) & 0xFFFFFFFF
        self.wall_max_loss = float(f32(float(tuning.get("wallCollGaugeMaxVelLoss", 0.0) or 0.0)))
        self.wall_min_loss = float(f32(float(tuning.get("wallCollGaugeMinVelLoss", 0.0) or 0.0)))

        self.transform_auto = bool(visual.get("isTransformAutoCharge", False))
        self.auto_charge_low_vis = float(visual.get("autoChargeLowSpeed", 0.0) or 0.0)
        self.transform_time_vis = float(visual.get("transformTime", 0.0) or 0.0)

        # KartAnimation clip lookup tables (allocated with >= 8 entries so indices 1,3,4,6 are always valid)
        clips = {int(k): float(val) for k, val in ((trace_doc.get("profile") or {}).get("clipMs") or {}).items()}
        self.anim_max_state = max(clips) if clips else 0
        anim_table_len = max(8, self.anim_max_state + 1)
        has_clip_np = np.zeros(anim_table_len, dtype=np.int32)
        dur_np = np.zeros(anim_table_len, dtype=np.float64)
        next_np = np.full(anim_table_len, -1, dtype=np.int32)
        for k, dur in clips.items():
            has_clip_np[k] = 1
            dur_np[k] = dur
        for k, nxt in NEXT_ANIM_STATE.items():
            if k <= self.anim_max_state:
                next_np[k] = int(nxt)
        self.anim_has_clip = torch.as_tensor(has_clip_np, device=self.device, dtype=torch.int32)
        self.anim_dur = torch.as_tensor(dur_np, device=self.device, dtype=torch.float64)
        self.anim_next = torch.as_tensor(next_np, device=self.device, dtype=torch.int32)

        # Build fresh & official vehicle reset templates on GPU
        v_fresh = _build_fresh_vehicle(v_ref, trace_doc)
        self.fresh_vec, self.fresh_num, self.fresh_flg = _pack_vehicle_template(v_fresh, self.device)

        off_doc = trace_doc.get("officialReset")
        if isinstance(off_doc, dict) and isinstance(off_doc.get("snap"), dict):
            snap = off_doc["snap"]
            v_off = copy.deepcopy(v_ref)
            load_state(v_off, snap, snap.get("state") or {})
            rt_doc = snap.get("runtime") or {}
            if "eventScalePrimary" in rt_doc and rt_doc["eventScalePrimary"] is not None:
                v_off.runtime.event_scale_primary = vec3(rt_doc["eventScalePrimary"])
            self.off_vec, self.off_num, self.off_flg = _pack_vehicle_template(v_off, self.device)
            sb = snap.get("body") or {}
            p64_off = np.array([float(sb["position"][k]) for k in "xyz"], dtype=np.float64)
            v64_off = np.array([float(sb["linearVelocity"][k]) for k in "xyz"], dtype=np.float64)
            self.off_pos_lo = torch.as_tensor(p64_off - p64_off.astype(np.float32).astype(np.float64), device=self.device, dtype=torch.float64)
            self.off_vel_lo = torch.as_tensor(v64_off - v64_off.astype(np.float32).astype(np.float64), device=self.device, dtype=torch.float64)
            r_doc = off_doc["route"]
            self.off_route_sec = int(r_doc["section"])
            self.off_route_lap = int(r_doc["lap"])
            self.off_route_local = float(f32(float(r_doc["localDistance"])))
            self.off_route_comp = float(f32(float(r_doc["completedDistance"])))
            self.off_route_dist = float(f32(float(r_doc["distance"])))
            self.off_now_ms = float(off_doc.get("now", 10480.0))
            self.off_start_at = float(off_doc.get("startAt", 10480.0))
            anim_doc = snap.get("animation") or {}
            self.off_anim_state = int(anim_doc.get("state", 0))
            self.off_anim_entered = float(anim_doc.get("enteredAt", 0.0))
            self.off_anim_override = float(anim_doc.get("override", 0.0))
            self.off_anim_last_ps = float(snap.get("lastPhysicsState", 0.0))
        else:
            # Legacy recorded trace JSON fallback: run 1-time official settle via RlEnv
            from ray_grid import RayGrid
            cpu_grid = grid if (grid is not None and not isinstance(grid, GpuRayGrid)) else RayGrid(str(eff_tris), str(cells_path))
            ref_once = RlEnv(trace_doc, self.meta, self.scene, cpu_grid, self.options)
            ref_once.defer_rays = True
            ref_once.reset(force_official=True)
            self.off_vec, self.off_num, self.off_flg = _pack_vehicle_template(ref_once.vehicle, self.device)
            self.off_pos_lo = torch.zeros(3, device=self.device, dtype=torch.float64)
            self.off_vel_lo = torch.zeros(3, device=self.device, dtype=torch.float64)
            self.off_route_sec = int(ref_once.route["section"])
            self.off_route_lap = int(ref_once.route["lap"])
            self.off_route_local = float(f32(float(ref_once.route["localDistance"])))
            self.off_route_comp = float(f32(float(ref_once.route["completedDistance"])))
            self.off_route_dist = float(f32(float(ref_once.route["distance"])))
            self.off_now_ms = float(ref_once.now)
            self.off_start_at = float(ref_once.start_at)
            self.off_anim_state = int(ref_once.vehicle.animation.state)
            self.off_anim_entered = float(ref_once.vehicle.animation.entered_at)
            self.off_anim_override = float(ref_once.vehicle.animation.override)
            self.off_anim_last_ps = float(ref_once.vehicle.last_physics_state)

        # Precompute episode limit & decision window constants
        self.tick_ms = int(getattr(self.options, "tick_ms", trace_doc.get("tickMs", 16)) or 16)
        if self.tick_ms not in (8, 16):
            raise ValueError(f"Unsupported tick_ms={self.tick_ms}; expected 8 or 16")
        self.substeps_per_tick = self.tick_ms // 2
        self.tick_sec = self.tick_ms * 0.001
        tick_scale = 16 // self.tick_ms
        self.repeat = max(1, int(self.options.repeat))
        self.env_laps = int(self.options.laps)
        self.max_steps = int(self.options.max_steps)
        self.official_max_steps = max(self.max_steps, int(math.trunc(300.0 / (self.repeat * self.tick_sec))))
        self.stall_decisions = int(decisions_for(STALL_TICKS * tick_scale, self.repeat))
        self.creep_decisions = int(decisions_for(CREEP_TICKS * tick_scale, self.repeat))
        self.gnd_grace_decisions = int(decisions_for(MISSING_GROUND_GRACE_TICKS * tick_scale, self.repeat))
        self.last_sec_len = float(f32(float(self.meta.sections[self.meta.last]["length"])))

        # Allocate persistent GPU per-env RL & control state tensors
        B = self.envs
        S = self.gpu_meta.n_sections
        z_i32 = lambda *sh: torch.zeros(sh, device=self.device, dtype=torch.int32)
        z_i64 = lambda *sh: torch.zeros(sh, device=self.device, dtype=torch.int64)
        z_f32 = lambda *sh: torch.zeros(sh, device=self.device, dtype=torch.float32)
        z_f64 = lambda *sh: torch.zeros(sh, device=self.device, dtype=torch.float64)

        seeds = np.array([((int(self.options.seed) + i) * 2654435761) & 0xFFFFFFFF for i in range(B)], dtype=np.int64)
        self.rng_state = torch.as_tensor(seeds, device=self.device, dtype=torch.int64)
        init_shared = np.array([(int(self.options.seed) * 2654435761) & 0xFFFFFFFF], dtype=np.int64)
        self.shared_rng_state = torch.as_tensor(init_shared, device=self.device, dtype=torch.int64)

        self.held_keys = z_i32(B, 7)
        self.ordered_held = z_i32(B, 7)
        self.ordered_rescues = z_i32(B)
        self.ordered_valid = z_i32(B)
        self.ordered_acc_meta = z_i32(B, 2)
        self.ordered_tacho_ms = torch.full((B,), float("nan"), device=self.device, dtype=torch.float64)
        self.want_keys = z_i32(B, 7)
        self.decoded = z_i32(B, 5)
        self.acc_i32 = z_i32(B, 10)
        self.drift_time = z_f32(B)
        self.drift_dir = z_i32(B)
        self.speed_slots = torch.full((B, self.slot_cap), -1, device=self.device, dtype=torch.int32)
        self.slot_dis = z_i32(B, self.slot_cap)
        self.nitro = z_i32(B)
        self.team_q = z_f32(B, 32)
        self.team_q_len = z_i32(B)
        self.team_win_end = z_f64(B)

        self.anim_state = z_i32(B)
        self.anim_entered = z_f64(B)
        self.anim_override = z_f64(B)
        self.anim_last_ps = z_f32(B)

        self.saved_accel = z_f32(B)
        self.saved_drag = z_f32(B)

        self.last_pos = z_f32(B, 3)
        self.route_sec = z_i32(B)
        self.route_lap = z_i32(B)
        self.route_local = z_f32(B)
        self.route_comp = z_f32(B)
        self.route_dist = z_f32(B)

        self.rl_sec = z_i32(B)
        self.rl_base = z_f64(B)
        self.sec_before = z_i32(B)
        self.potential = z_f64(B)
        self.start_pot = z_f64(B)
        self.best_pot = z_f64(B)
        self.best_step = z_i32(B)
        self.progress = z_f64(B)
        self.steps = z_i32(B)
        self.wall_flag = z_i32(B)
        self.prev_act = z_f32(B, 5)
        self.prev_spd = z_f64(B)

        self.official = z_i32(B)
        self.now_ms = z_f64(B)
        self.start_at = z_f64(B)
        self.race_ms = z_f32(B)
        self.charger_exp = z_f64(B)

        self.gauge_prev = z_f64(B)
        self.boosters_prev = z_i32(B)
        self.mini_prev = z_i32(B)
        self.ex_active = z_i32(B)
        self.ex_win = z_i32(B)
        self.ex_cd = z_i32(B)
        self.ex_start = z_f64(B)
        self.ex_peak = z_f64(B)

        self.shortcut_bonus = z_f64(B)
        self.shortcut_awarded = z_i64(B, max(1, S))
        self.shortcut_base_lap = z_i32(B)
        self.shortcut_choices = z_i32(max(1, S))
        self.shortcut_entries = z_i32(max(1, S))

        self.last_route_dist = z_f64(B)
        self.last_race_ms = z_f64(B)
        self.ksv_anc_ms = torch.full((B,), float("nan"), device=self.device, dtype=torch.float64)
        self.ksv_anc_race = torch.full((B,), float("nan"), device=self.device, dtype=torch.float64)

        self.rescues = z_i32(B)
        self.best_dist = z_f64(B)
        self.rescue_grace = z_i32(B)
        self.guard_lap = z_i32(B)
        self.creep_step = z_i32(B)
        self.creep_prog = z_f64(B)
        self.missing_gnd = z_i32(B)
        self.low_spd_at = z_f64(B)

        self.act_active = z_i32(B)
        self.ended = z_i32(B)
        self.dec_wall = z_i32(B)
        self.dec_rescued = z_i32(B)
        self.dec_nitro_grants = z_i32(B)
        self.rew_f64 = z_f64(B)
        self.done_mask_i32 = z_i32(B)
        self._dummy_mask = z_i32(1)

        self.below_buf = z_f32(B)
        self.ground_buf = z_f64(B)
        self.obs_buf = z_f32(B, self.obs_dim)
        self.final_obs_buf = z_f32(B, self.obs_dim)
        self.tail_buf = z_f32(B, 6)
        self.supports_inplace_step = True

        # Static 5-head action staging buffer + 0..95 flat->5-head LUT so a single
        # Full-Step CUDA Graph serves both 5-head (B, 5) and flat (B,) callers.
        self._step_act_5h = z_i32(B, 5)
        lut_rows = []
        for a in range(N_ACTIONS):
            if a >= 72:
                c = a - 72
                lut_rows.append([3, c % 3, (c // 3) % 2, (c // 6) % 2, (c // 12) % 2])
            else:
                lut_rows.append([a % 3, (a // 3) % 3, (a // 9) % 2, (a // 18) % 2, (a // 36) % 2])
        self._decode_lut = torch.tensor(lut_rows, device=self.device, dtype=torch.int32)
        self._step_graph: torch.cuda.CUDAGraph | None = None

        self._arc_waste = float(getattr(self.options, "arc_waste_penalty", 0.0) or 0.0)
        self._drift_overflow = float(getattr(self.options, "drift_overflow_penalty", 0.0) or 0.0)
        self._nitro_idle = float(getattr(self.options, "nitro_idle_penalty", 0.0) or 0.0)
        self._has_v2_shaping = bool(self._arc_waste != 0.0 or self._drift_overflow != 0.0 or self._nitro_idle != 0.0)
        if self._has_v2_shaping:
            self._v2_pos0 = z_f64(B, 3)
            self._v2_pot0 = z_f64(B)
            self._v2_ps0 = z_f32(B)
            self._v2_b50_0 = z_f32(B)
            self._v2_acc0 = z_f32(B)
            self._v2_dr0 = z_i32(B)
            self._v2_t03_0 = z_f32(B)
            self._v2_g0_0 = z_f32(B)
            self._v2_g1_0 = z_f32(B)

        # Bind LiveDevice float64 reset residual buffers (pos_lo, vel_lo) if present, else fallback
        s = self.live_device.s
        self.pos_lo = s["pos_lo"] if "pos_lo" in s else z_f64(B, 3)
        self.vel_lo = s["vel_lo"] if "vel_lo" in s else z_f64(B, 3)

        # Snapshot buffers for freezing terminated envs across multi-frame (repeat > 1) decisions
        if self.repeat > 1:
            snap_keys = [
                k for k in (
                    "pos", "pos_lo", "vel", "vel_lo", "ang", "right", "forward", "up",
                    "hit", "normals", "comp", "delta", "avg_n", "sv", "aux",
                    "grounded", "obstacle", "surface", "road_factor", "rail", "rail_id", "rc_id",
                    "gravity", "special_n", "staged_f", "staged_t", "extra",
                )
                if k in s
            ]
            self._snap_s = {k: torch.empty_like(s[k]) for k in snap_keys}
            self._snap_n_pack = torch.empty_like(self.live_device.n_pack)
            self._snap_f_pack = torch.empty_like(self.live_device.f_pack)
            self._snap_now_i = z_i64(B)
            self._snap_moto_i = z_i64(B)
        else:
            self._snap_s = {}

        # Capture per-frame physics CUDA Graph (also used when step graph is disabled)
        self._want_keys_step_graph = None
        self._use_step_graph = str(os.environ.get("KART_GPU_STEP_GRAPH", "1")).strip().lower() not in ("0", "false", "no", "off")
        self._use_multitick_graph = self._use_step_graph and (
            str(os.environ.get("KART_GPU_MULTITICK_GRAPH", "1")).strip().lower() not in ("0", "false", "no", "off")
        )
        # V19.3 multi-tick CUDA-Graph static control, macro & telemetry accumulator buffers
        self._k_macro_cfg = z_f32(B, V19_MACRO_CFG_DIM)
        self._k_active = torch.ones((B,), device=self.device, dtype=torch.int32)
        self._k_running = z_i32(B)
        self._k_pre_ps = z_f32(B)
        self._k_acc_i32 = z_i32(B, 6)
        self._k_acc_f32 = z_f32(B, 8)
        self._k_meta_i32 = z_i32(4)
        self._k_seed_shift = z_i32(B)
        self._k_fin_prog = torch.full(
            (1,), float(self.lap_length * float(self.env_laps)), device=self.device, dtype=torch.float32,
        )
        self.macro_rdown_step = torch.full((B,), -100, device=self.device, dtype=torch.int32)
        self.macro_rdown_dir = z_i32(B)
        self._wk_k_graphs: dict[tuple, dict] = {}
        self._macro_k_graphs: dict[tuple, dict] = {}
        self._wk_step_graphs: dict[tuple[bool, bool], object] = {}
        self._multitick_graph_warned = False
        self.last_macro_wk: torch.Tensor | None = None

        self._capture_frame_graph()
        if self._use_step_graph:
            if want_keys_only:
                self._capture_want_keys_graph()
            else:
                self._capture_step_graph()

    # ------------------------------------------------------------------
    @classmethod
    def from_assets(
        cls,
        assets,
        options: RlOptions | None = None,
        envs: int = 64,
        device: str | torch.device = "cuda",
        obstacle_tensors: dict[str, torch.Tensor] | None = None,
        rail_tensors: dict[str, torch.Tensor] | None = None,
        obstacles_bundle: Any = None,
        rail_bundle: Any = None,
        **kwargs,
    ) -> "GpuVecEnv":
        """Construct directly from ``GpuAssets`` or asset path dictionary."""
        opts = options if options is not None else RlOptions()
        get = (lambda k: assets.get(k)) if isinstance(assets, dict) else (lambda k: getattr(assets, k, None))
        init_path = get("init") or get("trace")
        meta_obj = get("meta")
        tris_path = get("tris")
        cells_path = get("cells")
        if init_path is None or meta_obj is None or tris_path is None or cells_path is None:
            raise ValueError("assets must provide init/trace, meta, tris, and cells")

        meta = meta_obj if isinstance(meta_obj, TrackMeta) else TrackMeta(str(meta_obj))
        meta.lap_target = int(opts.laps)
        scene = Scene(str(tris_path), str(cells_path), device=device)
        gpu_grid = GpuRayGrid.from_files(str(tris_path), str(cells_path), device=device)
        env = cls(
            str(init_path),
            meta,
            scene,
            gpu_grid,
            options=options,
            envs=envs,
            device=device,
            tris_path=str(tris_path),
            cells_path=str(cells_path),
            **kwargs,
        )
        if obstacles_bundle is None and rail_bundle is None and not obstacle_tensors and not rail_tensors:
            return env
        resolved_bundle = obstacles_bundle if obstacles_bundle is not None else rail_bundle
        if (
            resolved_bundle is not None
            and bool(getattr(resolved_bundle, "is_empty", False))
            and rail_bundle is not None
            and not bool(getattr(rail_bundle, "is_empty", False))
        ):
            resolved_bundle = rail_bundle
        if obstacle_tensors is None and callable(getattr(resolved_bundle, "to_torch", None)):
            if not bool(getattr(resolved_bundle, "is_empty", False)):
                obstacle_tensors = resolved_bundle.to_torch(device)
        if rail_tensors is None and obstacle_tensors:
            rail_tensors = {
                name: tensor for name, tensor in obstacle_tensors.items()
                if "rail" in str(name).lower()
            }
        native_bundle = getattr(resolved_bundle, "native_bundle", None)
        if native_bundle is None:
            native_bundle = resolved_bundle
        primary_is_empty = resolved_bundle is None or bool(
            getattr(resolved_bundle, "is_empty", getattr(native_bundle, "is_empty", False))
        )
        if rail_bundle is not None:
            native_rail_bundle = getattr(rail_bundle, "native_bundle", None)
            if native_rail_bundle is None:
                native_rail_bundle = rail_bundle
            rail_is_empty = bool(getattr(rail_bundle, "is_empty", getattr(native_rail_bundle, "is_empty", False)))
            if not rail_is_empty:
                if not primary_is_empty and native_bundle is not native_rail_bundle:
                    raise ValueError("Separate obstacle and rail packs must be merged into one CUDA-native scene pack.")
                native_bundle = native_rail_bundle
            rail_bundle = native_rail_bundle
        elif bool(getattr(resolved_bundle, "has_rails", False)):
            rail_bundle = native_bundle
        # Static scenes carry no pack and retain the legacy allocation/launch path.
        pack_is_empty = primary_is_empty and (rail_bundle is None or bool(getattr(rail_bundle, "is_empty", True)))
        has_obstacle_tensors = any(
            (isinstance(tensor, torch.Tensor) and tensor.numel() > 0)
            or (isinstance(tensor, np.ndarray) and tensor.size > 0)
            for tensor in (obstacle_tensors or {}).values()
        )
        has_rail_tensors = any(
            (isinstance(tensor, torch.Tensor) and tensor.numel() > 0)
            or (isinstance(tensor, np.ndarray) and tensor.size > 0)
            for tensor in (rail_tensors or {}).values()
        )
        has_tensor_payload = has_obstacle_tensors or has_rail_tensors
        has_pack_payload = not pack_is_empty or has_tensor_payload
        if has_pack_payload and not (
            callable(getattr(native_bundle, "to_cuda_native_dict", None))
            and callable(getattr(native_bundle, "allocate_env_state", None))
        ):
            raise ValueError("Dynamic obstacle/rail assets are present but lack the CUDA-native pack interface.")
        if native_bundle is not None and has_pack_payload:
            env.obstacles_bundle = native_bundle
            env.obstacle_bundle = native_bundle
        if rail_bundle is not None and not bool(getattr(rail_bundle, "is_empty", False)):
            env.rail_bundle = rail_bundle
        if has_obstacle_tensors:
            env.obstacle_tensors = dict(obstacle_tensors)
        if has_rail_tensors:
            env.rail_tensors = dict(rail_tensors)
        return env

    # ------------------------------------------------------------------
    def _capture_frame_graph(self) -> None:
        ld = self.live_device
        B = self.envs
        env_blk = self.env_block
        blocks = triton.cdiv(B, env_blk)
        stride_env = ld.n_pack.stride(0)
        saved = ld.save_state()
        stream = torch.cuda.Stream(device=self.device)
        stream.wait_stream(torch.cuda.current_stream(self.device))
        with torch.cuda.stream(stream):
            for _ in range(2):
                for _ in range(self.substeps_per_tick):
                    ld.prepare_substep()
                    fused_dt = ld.substep(
                        0, act_active=self.act_active, drift_time=self.drift_time, drift_dir=self.drift_dir,
                    )
                    if not fused_dt:
                        substep_drift_time_kernel[(blocks,)](
                            self.act_active, ld.f_pack, ld.n_pack, stride_env,
                            self.drift_time, self.drift_dir, B, BLOCK=env_blk,
                        )
        torch.cuda.current_stream(self.device).wait_stream(stream)
        ld.restore_state(saved)
        self.drift_time.zero_()
        self.drift_dir.zero_()
        graph = torch.cuda.CUDAGraph()
        with torch.cuda.graph(graph):
            for _ in range(self.substeps_per_tick):
                ld.prepare_substep()
                fused_dt = ld.substep(
                    0, act_active=self.act_active, drift_time=self.drift_time, drift_dir=self.drift_dir,
                )
                if not fused_dt:
                    substep_drift_time_kernel[(blocks,)](
                        self.act_active, ld.f_pack, ld.n_pack, stride_env,
                        self.drift_time, self.drift_dir, B, BLOCK=env_blk,
                    )
        ld.restore_state(saved)
        self.drift_time.zero_()
        self.drift_dir.zero_()
        ld.graph = graph

    def _rl_state_tensors(self) -> dict[str, torch.Tensor]:
        names = [
            "rng_state", "shared_rng_state", "held_keys", "want_keys", "decoded", "acc_i32",
            "ordered_held", "ordered_rescues", "ordered_valid", "ordered_acc_meta", "ordered_tacho_ms",
            "macro_rdown_step", "macro_rdown_dir",
            "drift_time", "drift_dir", "speed_slots", "slot_dis", "nitro", "team_q", "team_q_len",
            "team_win_end", "anim_state", "anim_entered", "anim_override", "anim_last_ps",
            "saved_accel", "saved_drag", "last_pos", "route_sec", "route_lap", "route_local",
            "route_comp", "route_dist", "rl_sec", "rl_base", "sec_before", "potential",
            "start_pot", "best_pot", "best_step", "progress", "steps", "wall_flag", "prev_act",
            "prev_spd", "official", "now_ms", "start_at", "race_ms", "charger_exp", "gauge_prev",
            "boosters_prev", "mini_prev", "ex_active", "ex_win", "ex_cd", "ex_start", "ex_peak",
            "shortcut_bonus", "shortcut_awarded", "shortcut_base_lap", "shortcut_choices",
            "shortcut_entries", "last_route_dist", "last_race_ms", "ksv_anc_ms", "ksv_anc_race",
            "rescues", "best_dist", "rescue_grace", "guard_lap", "creep_step", "creep_prog",
            "missing_gnd", "low_spd_at", "act_active", "ended", "dec_wall", "dec_rescued",
            "dec_nitro_grants", "rew_f64", "done_mask_i32", "below_buf", "ground_buf",
            "obs_buf", "final_obs_buf", "tail_buf", "_step_act_5h",
        ]
        if self._has_v2_shaping:
            names.extend(["_v2_pos0", "_v2_pot0", "_v2_ps0", "_v2_b50_0", "_v2_acc0", "_v2_dr0", "_v2_t03_0", "_v2_g0_0", "_v2_g1_0"])
        return {name: getattr(self, name) for name in names}

    def _capture_step_graph(self) -> None:
        """Capture the entire decision step (decode + repeat frames + obs + lidar + auto-reset) into one CUDA Graph."""
        ld = self.live_device
        ld_saved = ld.save_state()
        rl_tensors = self._rl_state_tensors()
        rl_saved = {k: t.clone() for k, t in rl_tensors.items()}
        try:
            self._step_act_5h.zero_()
            self._step_act_5h[:, 1] = 1  # steady forward for realistic warmup/capture
            self._run_reset_And_observe(None, True)
            stream = torch.cuda.Stream(device=self.device)
            stream.wait_stream(torch.cuda.current_stream(self.device))
            with torch.cuda.stream(stream):
                for _ in range(2):
                    self._launch_step_kernels(self._step_act_5h, use_frame_graph=False)
            torch.cuda.current_stream(self.device).wait_stream(stream)
            self._run_reset_And_observe(None, True)
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph):
                self._launch_step_kernels(self._step_act_5h, use_frame_graph=False)
            self._step_graph = graph
        finally:
            ld.restore_state(ld_saved)
            for k, saved_t in rl_saved.items():
                rl_tensors[k].copy_(saved_t)
            del rl_saved, ld_saved

    def _capture_want_keys_graph(self) -> None:
        """Capture the entire direct want_keys step (repeat frames + obs + lidar) into one CUDA Graph."""
        ld = self.live_device
        ld_saved = ld.save_state()
        rl_tensors = self._rl_state_tensors()
        rl_saved = {k: t.clone() for k, t in rl_tensors.items()}
        try:
            self.want_keys.zero_()
            self.want_keys[:, 0] = 1
            self._run_reset_And_observe(None, True)
            stream = torch.cuda.Stream(device=self.device)
            stream.wait_stream(torch.cuda.current_stream(self.device))
            with torch.cuda.stream(stream):
                for _ in range(2):
                    self._launch_step_kernels(None, use_frame_graph=False, use_want_keys=True)
            torch.cuda.current_stream(self.device).wait_stream(stream)
            self._run_reset_And_observe(None, True)
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph):
                self._launch_step_kernels(None, use_frame_graph=False, use_want_keys=True)
            self._want_keys_step_graph = graph
        finally:
            ld.restore_state(ld_saved)
            for k, saved_t in rl_saved.items():
                rl_tensors[k].copy_(saved_t)
            del rl_saved, ld_saved

    def _ensure_inactive_snap(self) -> None:
        """Lazily allocate per-frame inactive-env snapshot buffers (needed by repeat>1 and by the
        unfused ``KART_FUSED_SUBSTEP=0`` ``active_mask`` fallback). Never call inside graph capture."""
        if self._snap_s:
            return
        s = self.live_device.s
        B = self.envs
        with torch.inference_mode(False), torch.no_grad():
            snap_keys = [
                k for k in (
                    "pos", "pos_lo", "vel", "vel_lo", "ang", "right", "forward", "up",
                    "hit", "normals", "comp", "delta", "avg_n", "sv", "aux",
                    "grounded", "obstacle", "surface", "road_factor", "rail", "rail_id", "rc_id",
                    "gravity", "special_n", "staged_f", "staged_t", "extra",
                )
                if k in s
            ]
            self._snap_s = {k: torch.empty_like(s[k]) for k in snap_keys}
            self._snap_n_pack = torch.empty_like(self.live_device.n_pack)
            self._snap_f_pack = torch.empty_like(self.live_device.f_pack)
            self._snap_now_i = torch.zeros((B,), device=self.device, dtype=torch.int64)
            self._snap_moto_i = torch.zeros((B,), device=self.device, dtype=torch.int64)

    def _snapshot_inactive_before_frame(self) -> None:
        s = self.live_device.s
        for k, dst in self._snap_s.items():
            dst.copy_(s[k])
        self._snap_n_pack.copy_(self.live_device.n_pack)
        self._snap_f_pack.copy_(self.live_device.f_pack)
        self._snap_now_i.copy_(self.live_device.now_i)
        self._snap_moto_i.copy_(self.live_device.moto_i)

    def _restore_inactive_after_frame(self) -> None:
        active = self.act_active != 0
        s = self.live_device.s
        m2 = active.unsqueeze(1)
        m3 = active.view(-1, 1, 1)
        for k, saved in self._snap_s.items():
            dst = s[k]
            if dst.ndim == 1:
                torch.where(active, dst, saved, out=dst)
            elif dst.ndim == 2:
                torch.where(m2, dst, saved, out=dst)
            else:
                torch.where(m3, dst, saved, out=dst)
        m_pack = active.unsqueeze(0)
        torch.where(m_pack, self.live_device.n_pack, self._snap_n_pack, out=self.live_device.n_pack)
        torch.where(m_pack, self.live_device.f_pack, self._snap_f_pack, out=self.live_device.f_pack)
        torch.where(active, self.live_device.now_i, self._snap_now_i, out=self.live_device.now_i)
        torch.where(active, self.live_device.moto_i, self._snap_moto_i, out=self.live_device.moto_i)

    def _run_reset_And_observe(
        self,
        mask_i32: torch.Tensor | None,
        force_official: bool | None,
        *,
        observe: bool = True,
        clear_ordered: bool = True,
    ) -> None:
        B = self.envs
        env_blk = self.env_block
        blocks = triton.cdiv(B, env_blk)
        s = self.live_device.s
        stride_env = self.live_device.n_pack.stride(0)
        force_mode = 0 if force_official is None else (1 if force_official else 2)

        pinned = self.options.start_section is not None and int(self.options.start_section) >= 0
        n_starts, st_sec, st_pos, st_fwd = self.gpu_meta.starts_for_pin(self.options.start_section)
        has_sc_prac = bool((not pinned) and (self.options.shortcut_practice > 0.0) and (self.gpu_meta.n_sc_starts > 0))
        has_mask = mask_i32 is not None
        mask_arg = self._dummy_mask if mask_i32 is None else mask_i32
        if clear_ordered:
            if mask_i32 is None:
                self.macro_rdown_step.fill_(-100)
                self.macro_rdown_dir.zero_()
                self.ordered_held.zero_()
                self.ordered_rescues.zero_()
                self.ordered_valid.zero_()
                self.ordered_acc_meta.zero_()
                self.ordered_tacho_ms.fill_(float(((self.trace.get("officialReset") or {}).get("snap", {}).get("runtime", {}).get("tachometerNormalBoosterDuration")) or float("nan")))
            else:
                resetting = mask_i32 != 0
                self.macro_rdown_step.masked_fill_(resetting, -100)
                self.macro_rdown_dir.masked_fill_(resetting, 0)
                self.ordered_held.masked_fill_(resetting[:, None], 0)
                self.ordered_rescues.masked_fill_(resetting, 0)
                self.ordered_valid.masked_fill_(resetting, 0)
                self.ordered_acc_meta.masked_fill_(resetting[:, None], 0)
                self.ordered_tacho_ms.masked_fill_(resetting, float("nan"))

        if self.shared_rng:
            assign_shared_rng_kernel[(1,)](
                mask_arg, has_mask,
                self.shared_rng_state, self.rng_state,
                force_mode, float(self.options.official_prob),
                int(n_starts), pinned, has_sc_prac, float(self.options.shortcut_practice),
                bool(self.options.finish_aware), bool(self.options.flying_start),
                B,
            )

        reset_envs_kernel[(blocks,)](
            mask_arg, has_mask,
            self.rng_state,
            force_mode,
            float(self.options.official_prob),
            s["pos"], self.pos_lo, s["vel"], self.vel_lo, s["ang"], s["right"], s["forward"], s["up"],
            s["hit"], s["normals"], s["comp"], s["delta"], s["avg_n"], s["sv"], s["aux"],
            s["grounded"], s["obstacle"], s["surface"], s["road_factor"], s["rail"], s["rail_id"],
            s["gravity"], s["special_n"], s["staged_f"], s["staged_t"], s["extra"],
            self.live_device.n_pack, self.live_device.f_pack, stride_env,
            self.live_device.now_i, self.live_device.moto_i,
            self.off_vec, self.off_num, self.off_flg, self.off_pos_lo, self.off_vel_lo,
            self.off_route_sec, self.off_route_lap, self.off_route_local, self.off_route_comp, self.off_route_dist,
            self.off_now_ms, self.off_start_at,
            self.off_anim_state, self.off_anim_entered, self.off_anim_override, self.off_anim_last_ps,
            self.fresh_vec, self.fresh_num, self.fresh_flg,
            self.held_keys, self.acc_i32, self.drift_time, self.drift_dir,
            self.speed_slots, self.slot_dis, self.nitro, self.team_q_len, self.team_win_end,
            self.anim_state, self.anim_entered, self.anim_override, self.anim_last_ps,
            self.last_pos, self.route_sec, self.route_lap, self.route_local, self.route_comp, self.route_dist,
            self.rl_sec, self.rl_base, self.potential, self.start_pot, self.best_pot, self.best_step,
            self.progress, self.steps, self.wall_flag, self.prev_act,
            self.official, self.now_ms, self.start_at, self.race_ms, self.charger_exp,
            self.gauge_prev, self.boosters_prev, self.mini_prev,
            self.ex_active, self.ex_win, self.ex_cd, self.ex_start, self.ex_peak,
            self.shortcut_bonus, self.shortcut_awarded, self.shortcut_base_lap, self.gpu_meta.n_sections,
            self.last_route_dist, self.last_race_ms, self.ksv_anc_ms, self.ksv_anc_race,
            self.rescues, self.best_dist, self.rescue_grace, self.guard_lap,
            self.creep_step, self.creep_prog, self.missing_gnd, self.low_spd_at,
            int(n_starts), st_sec, st_pos, st_fwd,
            int(self.gpu_meta.n_sc_starts), self.gpu_meta.sc_starts_sec, self.gpu_meta.sc_starts_pos, self.gpu_meta.sc_starts_fwd,
            pinned, has_sc_prac, float(self.options.shortcut_practice),
            self.last_sec_len, self.env_laps, self.drift_max_gauge, self.inst_gauge_len, self.tick_ms,
            self.gpu_meta.gate_in_c, self.gpu_meta.gate_in_n, self.gpu_meta.gate_out_c, self.gpu_meta.gate_out_n,
            self.gpu_meta.progress_metres,
            self.gpu_grid.tri_ax, self.gpu_grid.tri_ay, self.gpu_grid.tri_az,
            self.gpu_grid.tri_abx, self.gpu_grid.tri_aby, self.gpu_grid.tri_abz,
            self.gpu_grid.tri_acx, self.gpu_grid.tri_acy, self.gpu_grid.tri_acz,
            self.gpu_grid.tri_min_y, self.gpu_grid.tri_max_y,
            self.gpu_grid.cell_min_y, self.gpu_grid.cell_max_y,
            self.gpu_grid.floor_start, self.gpu_grid.floor_items,
            self.gpu_grid.x0, self.gpu_grid.y0, self.gpu_grid.width, self.gpu_grid.height, self.gpu_grid.ntri,
            FINISH_AWARE=bool(self.options.finish_aware),
            FLYING_START=bool(self.options.flying_start),
            REVERSE_START=bool(self.options.reverse_start),
            PHYSICS_VERSION=self.physics_version,
            SLOTS=self.slot_cap,
            envs=B,
            BLOCK=env_blk,
        )

        if not observe:
            return

        self.gpu_grid.probe_ground(s["pos"], self.below_buf, self.ground_buf, B, env_mask=mask_i32, pos_lo=self.pos_lo)
        car_obs_only_kernel[(blocks,)](
            mask_arg, has_mask,
            s["pos"], self.pos_lo, s["vel"], s["ang"], s["right"], s["forward"],
            self.live_device.n_pack, self.live_device.f_pack, stride_env,
            self.ground_buf, self.drift_time, self.drift_dir, self.nitro,
            self.wall_flag, self.official, self.now_ms, self.start_at, self.charger_exp,
            self.prev_act, self.prev_spd,
            self.rl_sec, self.route_sec, self.route_lap, self.route_local,
            self.drift_max_gauge, self.inst_gauge_len, self.charger_use_count_u32, self.charger_dur,
            self.gpu_meta.jump_hint, self.gpu_meta.gate_out_c, self.gpu_meta.gate_out_n, self.gpu_meta.next_sec,
            bool(self.gpu_meta.has_finish), self.gpu_meta.finish_first,
            self.gpu_meta.finish_regular, self.gpu_meta.finish_final, self.env_laps,
            self.obs_buf, self.obs_buf.stride(0),
            B, BLOCK=env_blk,
            speed_slots_ptr=self.speed_slots, slot_dis_ptr=self.slot_dis, inst_min_usable=self.inst_min_usable,
            SLOTS=self.slot_cap, ITEM_MODE=self.item_mode, TEAM_BOOSTER=self.team_booster, OBS_V2=self.obs_v2,
        )
        self.gpu_grid.march_lidar(s["pos"], s["forward"], s["right"], self.ground_buf, self.obs_buf, B, env_mask=mask_i32, pos_lo=self.pos_lo)
        if self.hist_frames > 1:
            fill_obs_history_kernel[(B,)](
                self.obs_buf, self.obs_buf.stride(0),
                mask_arg, has_mask,
                FRAME_DIM=self.frame_obs_dim, HIST_FRAMES=self.hist_frames, BLOCK_D=self._hist_block_d,
            )

    # ------------------------------------------------------------------
    def reset(self, force_official: bool | None = None) -> torch.Tensor:
        """Reset all environments on GPU and return ``(envs, 82)`` CUDA float32 observations."""
        self._run_reset_And_observe(None, force_official)
        return self.obs_buf.clone()

    def observe(self) -> torch.Tensor:
        """Return a fresh ``(envs, 82)`` CUDA float32 copy of the latest observations."""
        return self.obs_buf.clone()

    def _launch_step_kernels(
        self,
        act_5h: torch.Tensor | None,
        *,
        use_frame_graph: bool,
        use_want_keys: bool = False,
        run_lidar: bool = True,
        copy_final_obs: bool = True,
        solver_fast: bool = False,
        decode_mask: torch.Tensor | None = None,
        phys_mask: bool = False,
        ordered_events: tuple | None = None,
        defer_auto_reset: bool = False,
    ) -> None:
        """Launch one full decision step.

        V19.3 options (all default OFF -> unchanged training/eval path):
          - ``solver_fast``: pure-physics fast path. Skips ``snapshot_v2_before``, ``probe_ground``,
            ``shift_obs_history``, ``finish_and_car_obs`` (rewards/obs), ``v2_shaping``, ``march_lidar``
            and ``final_obs_buf`` copy; only a tiny ``solver_fast_tail_kernel`` keeps ``steps`` /
            ``wall_flag`` / ``prev_act`` exact for ``compute_obs_now()``. Termination comes from
            ``route_and_check_kernel`` (``ended`` / ``race_ms``).
          - ``decode_mask`` (``(B,)`` int32, want_keys path only): ``act_active = decode_mask != 0``.
          - ``phys_mask``: physics substeps early-exit for ``act_active == 0`` envs (fused path:
            masked ray/OBB/payload + Stage-1/2 kernels; unfused fallback: exact snapshot/restore).
        """
        B = self.envs
        env_blk = self.env_block
        blocks = triton.cdiv(B, env_blk)
        ld = self.live_device
        s = ld.s
        stride_env = ld.n_pack.stride(0)
        apply_guard = bool(self.options.finish_drift_guard is not False and self.options.finish_aware)

        # 1. Decode actions + optional finishDriftGuard + V8 Zero-Brake/Zero-Coast/0ms-Pulse
        zero_drop_v8 = (not bool(self.options.reverse_start)) and (not use_want_keys)
        if not use_want_keys:
            decode_actions_kernel[(blocks,)](
                act_5h, True,
                self.obs_buf, self.obs_buf.stride(0),
                ld.n_pack, stride_env,
                float(self.normal_booster_time), apply_guard,
                self.decoded, self.want_keys,
                self.sec_before, self.rl_sec,
                self.act_active, self.ended, self.dec_wall, self.dec_rescued, self.dec_nitro_grants,
                B, ZERO_DROP_V8=zero_drop_v8, BLOCK=env_blk,
            )
        else:
            # Direct want_keys (B, 7) path: single fused Triton kernel for 0-ULP GPU replay & mutations
            has_dm = decode_mask is not None
            decode_want_keys_kernel[(blocks,)](
                self.want_keys, self.decoded,
                self.sec_before, self.rl_sec,
                self.act_active, self.ended, self.dec_wall, self.dec_rescued, self.dec_nitro_grants,
                B, BLOCK=env_blk,
                active_mask_ptr=decode_mask if has_dm else self._dummy_mask,
                HAS_ACTIVE_MASK=has_dm,
            )
            if ordered_events is not None:
                ordered_decode_pulse_kernel[(blocks,)](
                    self.want_keys, self.decoded, B, BLOCK=env_blk,
                )

        fused_phys = bool(phys_mask and ld.use_fused_substep)
        snap_phys = bool(phys_mask and not ld.use_fused_substep)
        env_act = self.act_active if fused_phys else None

        # 2. Run repeat x tick_ms frames (PageInput + frame_pre + substeps + frame_end + post_frame + route/check)
        if self._has_v2_shaping and not solver_fast:
            snapshot_v2_before_kernel[(blocks,)](
                s["pos"], self.pos_lo, self.potential,
                ld.n_pack, stride_env, self.obs_buf, self.obs_buf.stride(0),
                self._v2_pos0, self._v2_pot0, self._v2_ps0, self._v2_b50_0, self._v2_acc0, self._v2_dr0,
                self._v2_t03_0, self._v2_g0_0, self._v2_g1_0,
                B, BLOCK=env_blk,
            )

        for frame_idx in range(self.repeat):
            need_snap = frame_idx > 0 or snap_phys
            if need_snap:
                self._snapshot_inactive_before_frame()

            frame_kernel = frame_begin_kernel if ordered_events is None else frame_begin_ordered_kernel
            event_args = () if ordered_events is None else ordered_events
            frame_kernel[(blocks,)](
                *event_args,
                self.act_active, self.want_keys, self.held_keys,
                self.acc_i32,
                self.drift_dir, self.speed_slots, self.slot_dis, self.nitro,
                self.now_ms, self.start_at, self.charger_exp,
                ld.n_pack, ld.f_pack, stride_env,
                ld.now_i, s["grounded"], s["surface"],
                ld.fwd_in, ld.rev_in,
                ld.raw_steer, ld.inverted,
                self.saved_accel, self.saved_drag,
                self.drift_boost_tick, self.normal_booster_time, self.team_booster_time, self.start_booster_time,
                self.inst_gauge_len, self.inst_min_usable, self.inst_cooldown_u32, self.inst_min_vel_loss,
                self.charge_wall, self.charge_wall_added,
                self.charger_use_count_u32, self.charger_use_time,
                self.dual_trans_low, self.dual_tick_min, self.dual_tick_max, self.tick_ms, int(frame_idx),
                SLOTS=self.slot_cap, ITEM_MODE=self.item_mode, TEAM_BOOSTER=self.team_booster,
                GRIP_MODE=self.grip_mode, DUAL_ENABLED=self.dual_enabled, DUAL_AUTO=self.dual_auto,
                JS_PARITY=self.js_parity,
                envs=B, BLOCK=env_blk, ZERO_DROP_V8=zero_drop_v8,
            )

            if use_frame_graph and not fused_phys:
                ld.run_frame()
            else:
                for _ in range(self.substeps_per_tick):
                    ld.prepare_substep(env_act)
                    fused_dt = ld.substep(
                        0, act_active=self.act_active, drift_time=self.drift_time, drift_dir=self.drift_dir,
                        env_active=env_act,
                    )
                    if not fused_dt:
                        substep_drift_time_kernel[(blocks,)](
                            self.act_active, ld.f_pack, ld.n_pack, stride_env,
                            self.drift_time, self.drift_dir, B, BLOCK=env_blk,
                        )

            if need_snap:
                self._restore_inactive_after_frame()

            frame_end_post_kernel[(blocks,)](
                self.act_active, s["vel"],
                ld.n_pack, ld.f_pack, stride_env,
                self.saved_accel, self.saved_drag,
                self.now_ms, self.charger_exp, self.team_win_end,
                self.speed_slots, self.slot_dis, self.nitro,
                self.team_q, self.team_q_len,
                self.anim_state, self.anim_entered, self.anim_override, self.anim_last_ps,
                self.anim_has_clip, self.anim_dur, self.anim_next, self.anim_max_state,
                self.dec_wall, self.dec_nitro_grants,
                self.drift_max_gauge, self.normal_booster_time, self.team_booster_time,
                self.dual_trans_low, self.dual_tick_min, self.dual_tick_max,
                self.wall_coll_cooldown_u32, self.wall_max_loss, self.wall_min_loss,
                self.auto_charge_low_vis, self.transform_time_vis,
                SLOTS=self.slot_cap, ITEM_MODE=self.item_mode, TEAM_BOOSTER=self.team_booster,
                TEAM_DIRECT=self.team_direct, GRIP_MODE=self.grip_mode,
                DUAL_ENABLED=self.dual_enabled, DUAL_AUTO=self.dual_auto, DUAL_AUTO_ARM=self.dual_auto_arm,
                TRANSFORM_AUTO=self.transform_auto, JS_PARITY=self.js_parity,
                envs=B, BLOCK=env_blk,
            )

            route_and_check_kernel[(blocks,)](
                self.act_active, self.ended, self.dec_rescued,
                s["pos"], self.pos_lo, s["vel"], self.vel_lo, s["ang"], s["right"], s["forward"], s["up"],
                s["hit"], s["normals"], s["comp"], s["delta"], s["avg_n"], s["sv"], s["aux"],
                s["grounded"], s["obstacle"], s["surface"], s["road_factor"], s["rail"], s["rail_id"],
                s["gravity"], s["special_n"], s["staged_f"], s["staged_t"], s["extra"],
                ld.n_pack, ld.f_pack, stride_env,
                ld.now_i, ld.moto_i,
                self.fresh_vec, self.fresh_num, self.fresh_flg,
                self.held_keys, self.acc_i32, self.drift_time, self.drift_dir,
                self.speed_slots, self.slot_dis, self.nitro, self.team_q_len, self.team_win_end,
                self.anim_state, self.anim_entered, self.anim_override, self.anim_last_ps,
                self.last_pos, self.route_sec, self.route_lap, self.route_local, self.route_comp, self.route_dist,
                self.rl_sec, self.rl_base, self.shortcut_bonus, self.shortcut_awarded, self.shortcut_base_lap,
                self.shortcut_choices, self.shortcut_entries,
                self.now_ms, self.start_at, self.race_ms, self.charger_exp, self.rescues, self.rescue_grace, self.low_spd_at,
                self.gpu_meta.n_sections, self.gpu_meta.first, self.gpu_meta.lap_target, self.env_laps,
                self.gpu_meta.sec_len, self.gpu_meta.out_start, self.gpu_meta.out_to, self.gpu_meta.out_final,
                self.gpu_meta.out_norm, self.gpu_meta.out_tri,
                self.gpu_meta.in_start, self.gpu_meta.in_from, self.gpu_meta.in_norm, self.gpu_meta.in_tri,
                self.gpu_meta.frame_start, self.gpu_meta.frame_pos, self.gpu_meta.frame_fwd,
                self.gpu_meta.frame_up, self.gpu_meta.frame_prefix,
                self.gpu_meta.next_sec, self.gpu_meta.chord, self.gpu_meta.progress_metres,
                bool(self.gpu_meta.has_branch), self.gpu_meta.branch_start, self.gpu_meta.branch_exits,
                self.gpu_meta.shortcut_preferred, float(self.options.shortcut_reward), float(self.options.shortcut_penalty),
                SLOTS=self.slot_cap, JS_PARITY=self.js_parity,
                envs=B, BLOCK=env_blk,
            )

        if solver_fast:
            # 3'. V19.3 pure-physics fast path: exact steps/wall_flag/prev_act bookkeeping only.
            solver_fast_tail_kernel[(blocks,)](
                self.decoded, self.dec_wall, self.prev_act, self.wall_flag, self.steps,
                B, BLOCK=env_blk,
                ORDERED=ordered_events is not None, ordered_acc_ptr=self.acc_i32,
            )
            if self.auto_reset and not defer_auto_reset:
                torch.ne(self.ended, 0, out=self.done_mask_i32)
                self._run_reset_And_observe(self.done_mask_i32, None)
            return

        # 3. Ground probe + history shift + finish_action (rewards/outcomes/tail + car/gate/finish obs) + 11-ray lidar
        self.gpu_grid.probe_ground(s["pos"], self.below_buf, self.ground_buf, B, env_mask=None, pos_lo=self.pos_lo)
        if self.hist_frames > 1:
            shift_obs_history_kernel[(B,)](
                self.obs_buf, self.obs_buf.stride(0),
                FRAME_DIM=self.frame_obs_dim, HIST_FRAMES=self.hist_frames, BLOCK_D=self._hist_block_d,
            )

        finish_and_car_obs_kernel[(blocks,)](
            self.decoded, self.sec_before, self.dec_wall, self.dec_rescued, self.ended,
            s["pos"], self.pos_lo, s["vel"], s["ang"], s["right"], s["forward"],
            ld.n_pack, ld.f_pack, stride_env,
            self.below_buf, self.ground_buf,
            self.drift_time, self.drift_dir, self.nitro,
            self.official, self.now_ms, self.start_at, self.race_ms, self.charger_exp,
            self.steps, self.wall_flag, self.prev_act, self.prev_spd,
            self.rl_sec, self.rl_base, self.potential, self.start_pot, self.best_pot, self.best_step,
            self.progress, self.gauge_prev, self.boosters_prev, self.mini_prev,
            self.ex_active, self.ex_win, self.ex_cd, self.ex_start, self.ex_peak,
            self.shortcut_bonus, self.last_route_dist, self.last_race_ms,
            self.ksv_anc_ms, self.ksv_anc_race,
            self.rescues, self.best_dist, self.rescue_grace, self.guard_lap,
            self.creep_step, self.creep_prog, self.missing_gnd,
            self.route_sec, self.route_lap, self.route_local, self.route_dist,
            self.gpu_meta.gate_in_c, self.gpu_meta.gate_in_n, self.gpu_meta.gate_out_c, self.gpu_meta.gate_out_n,
            self.gpu_meta.next_sec, self.gpu_meta.progress_metres,
            bool(self.gpu_meta.has_section_distance), self.gpu_meta.section_distance, self.gpu_meta.lap_distance,
            self.gpu_meta.jump_hint, bool(self.gpu_meta.has_finish), self.gpu_meta.finish_first,
            self.gpu_meta.finish_regular, self.gpu_meta.finish_final, self.env_laps,
            bool(self.gpu_ksv.enabled), self.gpu_ksv.times, self.gpu_ksv.progress, self.gpu_ksv.n_samples,
            self.gpu_ksv.line_p, self.gpu_ksv.line_x, self.gpu_ksv.line_z, self.gpu_ksv.n_line,
            self.gpu_ksv.gap_lo, self.gpu_ksv.gap_hi, self.gpu_ksv.n_gaps,
            self.gpu_ksv.time_ms, self.gpu_ksv.finish_progress, self.gpu_ksv.finish_speed,
            float(self.options.ksv_time_reward), float(self.options.ksv_route_reward),
            self.repeat, self.tick_ms, self.max_steps, self.official_max_steps,
            self.stall_decisions, self.creep_decisions, self.gnd_grace_decisions,
            float(self.options.wall_penalty), float(self.options.local_wall_penalty),
            int(self.options.local_section_start), int(self.options.local_section_end),
            float(self.options.wall_speed_penalty), float(self.options.gauge_reward),
            float(self.options.mini_boost_reward), float(self.options.low_speed_exceed_reward),
            float(getattr(self.options, "time_penalty", 0.0) or 0.0),
            self.drift_max_gauge, self.inst_gauge_len, self.charger_use_count_u32, self.charger_dur,
            FINISH_AWARE=bool(self.options.finish_aware), JS_PARITY=self.js_parity,
            obs_ptr=self.obs_buf, obs_stride=self.obs_buf.stride(0), tail_ptr=self.tail_buf,
            dec_nitro_grants_ptr=self.dec_nitro_grants, rew_f64_ptr=self.rew_f64,
            envs=B, BLOCK=env_blk, HAS_NITRO_IDLE=bool(self._nitro_idle != 0.0),
            speed_slots_ptr=self.speed_slots, slot_dis_ptr=self.slot_dis, inst_min_usable=self.inst_min_usable,
            SLOTS=self.slot_cap, ITEM_MODE=self.item_mode, TEAM_BOOSTER=self.team_booster, OBS_V2=self.obs_v2,
            ORDERED=ordered_events is not None, ordered_acc_ptr=self.acc_i32,
        )

        if self._has_v2_shaping:
            v2_shaping_kernel[(blocks,)](
                self._v2_pos0, self._v2_pot0, self._v2_ps0, self._v2_b50_0, self._v2_acc0, self._v2_dr0,
                self._v2_t03_0, self._v2_g0_0, self._v2_g1_0, self.rl_sec,
                s["pos"], self.pos_lo, self.potential, self.dec_rescued,
                self.obs_buf, self.obs_buf.stride(0), self.nitro,
                ld.n_pack, stride_env, self.tail_buf, self.rew_f64,
                self.repeat, self.tick_ms, self.slot_cap,
                self._arc_waste, self._drift_overflow, self._nitro_idle, float(self.options.mini_boost_reward),
                B, REVERSE_START=bool(self.options.reverse_start), BLOCK=env_blk,
            )

        if run_lidar:
            self.gpu_grid.march_lidar(s["pos"], s["forward"], s["right"], self.ground_buf, self.obs_buf, B, env_mask=None, pos_lo=self.pos_lo)

        # Preserve pre-reset observation in final_obs_buf, then optionally auto-reset terminated/truncated envs in-place on GPU
        if copy_final_obs:
            self.final_obs_buf.copy_(self.obs_buf)
        if self.auto_reset and not defer_auto_reset:
            torch.ne(self.tail_buf[:, 1], 0.0, out=self.done_mask_i32)
            self._run_reset_And_observe(self.done_mask_i32, None)

    def step(
        self, actions: torch.Tensor | np.ndarray | list | bytes | bytearray | memoryview,
        *, copy: bool = True,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Advance one RL decision step 100% on GPU.

        Accepts either ``(envs,)`` flat action IDs ``0..95`` or ``(envs, 5)``
        multi-discrete head choices ``[steer, accel, drift, boost, exceed]``.
        Returns ``(next_obs, final_obs, tail)`` CUDA ``float32`` tensors of
        shapes ``(envs, 160)``, ``(envs, 160)``, ``(envs, 6)``.
        When ``copy=False``, returns direct views into internal persistent
        buffers (valid until the next ``step``/``reset``) to avoid 3 clones/step.
        """
        B = self.envs
        if isinstance(actions, torch.Tensor):
            act_t = actions if actions.device == self.device else actions.to(device=self.device, non_blocking=True)
            if not act_t.is_contiguous():
                act_t = act_t.contiguous()
        elif isinstance(actions, (bytes, bytearray, memoryview)):
            arr = np.frombuffer(actions, dtype=np.uint8)
            act_t = torch.as_tensor(arr, device=self.device, dtype=torch.int32)
        else:
            act_t = torch.as_tensor(actions, device=self.device)
            if not act_t.is_contiguous():
                act_t = act_t.contiguous()

        if act_t.ndim == 2:
            if act_t.shape != (B, 5):
                raise ValueError(f"Expected 5-head actions of shape ({B}, 5), got {tuple(act_t.shape)}")
            self._step_act_5h.copy_(act_t)
        elif act_t.ndim == 1:
            if act_t.shape[0] != B:
                raise ValueError(f"Expected flat actions of shape ({B},), got {tuple(act_t.shape)}")
            idx = act_t if act_t.dtype in (torch.int32, torch.int64) else act_t.to(torch.int32)
            torch.index_select(self._decode_lut, 0, idx, out=self._step_act_5h)
        else:
            raise ValueError(f"Unsupported actions shape: {tuple(act_t.shape)}")

        if self._step_graph is not None:
            self._step_graph.replay()
        else:
            self._launch_step_kernels(self._step_act_5h, use_frame_graph=True)

        if copy:
            return self.obs_buf.clone(), self.final_obs_buf.clone(), self.tail_buf.clone()
        return self.obs_buf, self.final_obs_buf, self.tail_buf


    def step_want_keys(
        self,
        want_keys: torch.Tensor | np.ndarray,
        *,
        copy: bool = False,
        solver_fast: bool = False,
        active_mask: torch.Tensor | np.ndarray | None = None,
        use_graph: bool | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Advance one tick using explicit ``(envs, 7)`` int32 ``want_keys`` directly on GPU.

        ``want_keys`` columns (V19.0 ``[contract-v19-repeat-down]``):
          - ``0: up`` (0=off, 1=held, 2=0ms release->retap while held)
          - ``1: down`` (0/1)
          - ``2: left`` (0=off, 1=held [before right], 2=repeat_down / force-down AFTER right)
          - ``3: right`` (0=off, 1=held [after left=1], 2=repeat_down / force-down)
          - ``4: drift`` (0/1)
          - ``5: boost`` (0=off, 1=held, 2=0ms held retap, 3=0ms tap+release)
          - ``6: exceed`` (0=off, 1=held, 2=0ms held retap, 3=0ms tap+release)

        V19.3:
          - ``solver_fast=True``: pure-physics fast path (no lidar / ground probe / rewards / obs /
            history / final_obs copy). ``obs_buf``/``final_obs_buf``/``tail_buf`` are NOT refreshed;
            use ``read_solver_state()`` (``ended``/``race_ms``/route) and ``compute_obs_now()``.
          - ``active_mask`` ``(B,)`` (bool/uint8/int32): envs with 0 are frozen (no PageInput,
            physics substeps, frame_end, route/check); active envs stay 0-ULP identical.
        """
        B = self.envs
        if isinstance(want_keys, torch.Tensor):
            wk = want_keys.to(device=self.device, dtype=torch.int32, non_blocking=True)
        else:
            wk = torch.as_tensor(want_keys, device=self.device, dtype=torch.int32)
        if wk.shape != (B, 7):
            raise ValueError(f"Expected want_keys of shape ({B}, 7), got {tuple(wk.shape)}")
        masked = active_mask is not None
        fast = bool(solver_fast)
        if masked:
            self._stage_active_mask(active_mask)
            if not self.live_device.use_fused_substep:
                self._ensure_inactive_snap()
        self.want_keys.copy_(wk)
        capturing = bool(self.device.type == "cuda" and torch.cuda.is_current_stream_capturing())
        disable_all_graphs = (use_graph is False) or capturing
        allow_step_graph = (self._use_step_graph if use_graph is None else bool(use_graph)) and (not disable_all_graphs)
        if allow_step_graph and (not fast) and (not masked) and self._want_keys_step_graph is not None:
            self._want_keys_step_graph.replay()
        else:
            graph = self._get_or_capture_wk_step_graph(fast, masked) if allow_step_graph else None
            if graph is not None:
                graph.replay()
            else:
                self._launch_step_kernels(
                    None, use_frame_graph=(not disable_all_graphs), use_want_keys=True,
                    solver_fast=fast,
                    decode_mask=self._k_active if masked else None,
                    phys_mask=masked,
                )
        if copy:
            return self.obs_buf.clone(), self.final_obs_buf.clone(), self.tail_buf.clone()
        return self.obs_buf, self.final_obs_buf, self.tail_buf

    def _prepare_ordered_events(self, events, lengths):
        if self.repeat != 1:
            raise ValueError("ordered-events-v1 advances one tick; construct this environment with repeat=1")
        if not isinstance(events, torch.Tensor) or not isinstance(lengths, torch.Tensor):
            from ordered_events import unpack_ordered_events, pack_ordered_events
            rows = unpack_ordered_events(events, lengths)
            if any(edge["action"] == 11 and edge["down"] for row in rows for edge in row):
                raise ValueError("reset-down is unsupported by KartEnv driveByEdges")
            events, lengths = pack_ordered_events(rows)
            events = torch.as_tensor(events, device=self.device)
            lengths = torch.as_tensor(lengths, device=self.device)
        if events.dtype != torch.int32 or lengths.dtype != torch.int32:
            raise ValueError("ordered events and lengths must be int32")
        if events.ndim != 3 or events.shape[0] != self.envs or events.shape[2] != 2 or not 1 <= events.shape[1] <= 64:
            raise ValueError("expected events (B,E,2), E in 1..64")
        if lengths.shape != (self.envs,):
            raise ValueError("expected lengths (B,)")
        ev = events.to(self.device).contiguous()
        ln = lengths.to(self.device).contiguous()
        width = int(ev.shape[1])
        valid = torch.arange(width, device=self.device)[None, :] < ln[:, None]
        act, down = ev[:, :, 0], ev[:, :, 1]
        allowed = (act == 0) | (act == 1) | (act == 2) | (act == 3) | (act == 4) | (act == 5) | (act == 6) | (act == 8) | ((act == 11) & (down == 0))
        # Match driveByEdges: reset-down is unsupported, never silently translated.
        torch._assert_async(((ln >= 0) & (ln <= width)).all(), "ordered event length outside buffer")
        torch._assert_async((~valid | (allowed & ((down == 0) | (down == 1)))).all(), "invalid ordered event or unsupported reset-down")
        return ev, ln, width

    def step_edges(self, rows, **kwargs):
        from ordered_events import pack_ordered_events
        events, lengths = pack_ordered_events(rows)
        return self.step_ordered_events(events, lengths, **kwargs)

    def step_ordered_events(self, events, lengths, *, copy=False, solver_fast=False, active_mask=None):
        """Advance one tick using the exact event sequence for each environment."""
        ev, ln, width = self._prepare_ordered_events(events, lengths)
        frozen = self._capture_ordered_inactive(active_mask)
        stage_ordered_want_keys_kernel[(triton.cdiv(self.envs, self.env_block),)](
            ev, ln, self.held_keys, self.ordered_held, self.ordered_valid, self.ordered_rescues, self.rescues, self.want_keys, self.envs, EVENT_CAP=width, BLOCK=self.env_block,
        )
        masked = active_mask is not None
        if masked:
            self._stage_active_mask(active_mask)
            if not self.live_device.use_fused_substep:
                self._ensure_inactive_snap()
        self._launch_step_kernels(
            None, use_frame_graph=True, use_want_keys=True, solver_fast=bool(solver_fast),
            decode_mask=self._k_active if masked else None, phys_mask=masked,
            ordered_events=(ev, ln, width, self.ordered_held, self.ordered_rescues, self.ordered_valid, self.rescues, self.ordered_acc_meta, self.ordered_tacho_ms),
        )
        self.ordered_acc_meta.masked_fill_((self.rescues != self.ordered_rescues)[:, None], 0)
        self.ordered_tacho_ms.masked_fill_(self.rescues != self.ordered_rescues, float("nan"))
        self._restore_ordered_inactive(frozen)
        if copy:
            return self.obs_buf.clone(), self.final_obs_buf.clone(), self.tail_buf.clone()
        return self.obs_buf, self.final_obs_buf, self.tail_buf

    def _capture_ordered_inactive(self, active_mask):
        """Preserve the entire inactive lane, including observations and input bookkeeping."""
        if active_mask is None:
            return None
        self._stage_active_mask(active_mask)
        indices = torch.nonzero(self._k_active == 0, as_tuple=False).flatten()
        return self._get_snap_table().capture(indices), indices

    def _restore_ordered_inactive(self, saved):
        if saved is not None:
            snap, indices = saved
            self._get_snap_table().restore(snap, dst_indices=indices)

    def _get_or_capture_wk_step_graph(self, solver_fast: bool, masked: bool):
        """Lazily capture a whole-tick ``step_want_keys`` CUDA Graph for a (solver_fast, masked) variant."""
        key = (bool(solver_fast), bool(masked))
        if key == (False, False):
            return self._want_keys_step_graph
        if key in self._wk_step_graphs:
            return self._wk_step_graphs[key]
        self._wk_step_graphs[key] = None
        kw = dict(
            use_want_keys=True, solver_fast=key[0],
            decode_mask=self._k_active if key[1] else None, phys_mask=key[1],
        )
        with torch.inference_mode(False), torch.no_grad():
            saved = self._save_graph_capture_state()
            try:
                self.want_keys.zero_()
                self.want_keys[:, 0] = 1
                self._k_active.fill_(1)
                self._run_reset_And_observe(None, True)
                stream = torch.cuda.Stream(device=self.device)
                stream.wait_stream(torch.cuda.current_stream(self.device))
                with torch.cuda.stream(stream):
                    for _ in range(2):
                        self._launch_step_kernels(None, use_frame_graph=False, **kw)
                torch.cuda.current_stream(self.device).wait_stream(stream)
                self._run_reset_And_observe(None, True)
                graph = torch.cuda.CUDAGraph()
                with torch.cuda.graph(graph):
                    self._launch_step_kernels(None, use_frame_graph=False, **kw)
                self._wk_step_graphs[key] = graph
            except RuntimeError as exc:
                self._wk_step_graphs[key] = None
                if not self._multitick_graph_warned:
                    self._multitick_graph_warned = True
                    print(f"[GpuVecEnv] Warning: step_want_keys{key} CUDA Graph capture failed ({exc}); using ungraphed fallback.", flush=True)
            finally:
                self._restore_graph_capture_state(saved)
                del saved
        return self._wk_step_graphs[key]

    # ------------------------------------------------------------------
    # V19.3 solver helpers: on-demand observation + raw VRAM state views
    # ------------------------------------------------------------------
    def compute_obs_now(
        self,
        *,
        fill_history: bool = True,
        shift_history: bool = False,
        env_mask: torch.Tensor | None = None,
        copy: bool = False,
    ) -> torch.Tensor:
        """Compute the full ``(B, obs_dim)`` observation (car/gate/finish/V10/V2 + 11-ray lidar) ONCE
        from the current VRAM state, e.g. at the end of a ``solver_fast`` lookahead before a
        ``ValueNetGPU`` query.

        Frame 0 is bit-identical to the obs a full (non-fast) step would have produced at this state
        (``solver_fast_tail_kernel`` keeps ``wall_flag``/``prev_act`` exact). With ``hist_frames > 1``:
          - ``shift_history=True`` shifts older frames ``slot[h] <- slot[h-1]`` before writing frame 0
            (exact temporal history when called on the final ``hist_frames`` ticks of a rollout).
          - ``fill_history=True`` (default when ``not shift_history``) broadcasts frame 0 into older
            history slots so a single call produces valid ``704``-dim ``(176 x 4)`` features.
          - ``env_mask`` (optional ``(B,)`` int32): skips ground probe, car obs, and lidar on inactive envs.
        """
        B = self.envs
        env_blk = self.env_block
        blocks = triton.cdiv(B, env_blk)
        ld = self.live_device
        s = ld.s
        stride_env = ld.n_pack.stride(0)
        has_mask = env_mask is not None
        mask_arg = self._dummy_mask if not has_mask else env_mask
        if shift_history and self.hist_frames > 1:
            shift_obs_history_kernel[(B,)](
                self.obs_buf, self.obs_buf.stride(0),
                FRAME_DIM=self.frame_obs_dim, HIST_FRAMES=self.hist_frames, BLOCK_D=self._hist_block_d,
            )
        self.gpu_grid.probe_ground(s["pos"], self.below_buf, self.ground_buf, B, env_mask=env_mask, pos_lo=self.pos_lo)
        car_obs_only_kernel[(blocks,)](
            mask_arg, has_mask,
            s["pos"], self.pos_lo, s["vel"], s["ang"], s["right"], s["forward"],
            ld.n_pack, ld.f_pack, stride_env,
            self.ground_buf, self.drift_time, self.drift_dir, self.nitro,
            self.wall_flag, self.official, self.now_ms, self.start_at, self.charger_exp,
            self.prev_act, self.prev_spd,
            self.rl_sec, self.route_sec, self.route_lap, self.route_local,
            self.drift_max_gauge, self.inst_gauge_len, self.charger_use_count_u32, self.charger_dur,
            self.gpu_meta.jump_hint, self.gpu_meta.gate_out_c, self.gpu_meta.gate_out_n, self.gpu_meta.next_sec,
            bool(self.gpu_meta.has_finish), self.gpu_meta.finish_first,
            self.gpu_meta.finish_regular, self.gpu_meta.finish_final, self.env_laps,
            self.obs_buf, self.obs_buf.stride(0),
            B, BLOCK=env_blk,
            speed_slots_ptr=self.speed_slots, slot_dis_ptr=self.slot_dis, inst_min_usable=self.inst_min_usable,
            SLOTS=self.slot_cap, ITEM_MODE=self.item_mode, TEAM_BOOSTER=self.team_booster, OBS_V2=self.obs_v2,
        )
        self.gpu_grid.march_lidar(s["pos"], s["forward"], s["right"], self.ground_buf, self.obs_buf, B, env_mask=env_mask, pos_lo=self.pos_lo)
        if (not shift_history) and fill_history and self.hist_frames > 1:
            fill_obs_history_kernel[(B,)](
                self.obs_buf, self.obs_buf.stride(0),
                mask_arg, has_mask,
                FRAME_DIM=self.frame_obs_dim, HIST_FRAMES=self.hist_frames, BLOCK_D=self._hist_block_d,
            )
        return self.obs_buf.clone() if copy else self.obs_buf

    def read_solver_state(self) -> dict[str, torch.Tensor]:
        """Lightweight solver state read straight from VRAM (zero lidar / obs cost, zero host sync).

        Mostly direct views (do not mutate); ``slip``, ``boost_gauge``, ``drifting``, ``done``, ``pos_f64``
        are tiny derived tensors. ``ended``: 0=running, 1=finished, 2=fell, 3=stuck (per last tick).
        """
        ld = self.live_device
        s = ld.s
        n, fl = ld.n_pack, ld.f_pack
        B = self.envs
        fwd_spd = n[52, :B]
        lat_spd = n[53, :B]
        slip = torch.atan2(lat_spd.double(), fwd_spd.double().abs() + 1e-4).clamp_(-1.5, 1.5).float()
        drifting = (fl[0, :B] != 0) | (fl[2, :B] != 0) | (n[30, :B] > 0)
        gcap = max(float(self.drift_max_gauge), 1.0)
        boost_gauge = ((n[3, :B] + n[2, :B]).clamp(max=gcap) / gcap).clamp(max=1.5)
        return {
            "pos": s["pos"], "pos_lo": self.pos_lo, "pos_f64": s["pos"].double() + self.pos_lo.double(),
            "vel": s["vel"], "forward": s["forward"], "right": s["right"], "up": s["up"],
            "route_dist": self.route_dist, "route_sec": self.route_sec, "route_lap": self.route_lap,
            "route_local": self.route_local, "rl_sec": self.rl_sec,
            "ps": n[35, :B], "state_rem": n[36, :B], "b44": n[33, :B], "b50": n[34, :B],
            "dual_state": n[38, :B], "inst_gauge": n[7, :B], "inst_active": fl[6, :B],
            "boost_gauge": boost_gauge,
            "speed_kmh": n[57, :B], "fwd_spd": fwd_spd, "lat_spd": lat_spd,
            "slip": slip, "drifting": drifting,
            "drift_dir": self.drift_dir, "drift_time": self.drift_time,
            "nitro": self.nitro, "slot_dis0": self.slot_dis[:, 0] if self.slot_dis.ndim == 2 else self.slot_dis,
            "dec_wall": self.dec_wall, "rescues": self.rescues,
            "ended": self.ended, "done": self.ended != 0, "race_ms": self.race_ms,
            "now_ms": self.now_ms, "start_at": self.start_at, "steps": self.steps,
            "held_keys": self.held_keys, "act_active": self.act_active,
        }

    # ------------------------------------------------------------------
    # V19.3 Fused Reactive Macro Kernel + CUDA-Graphed Multi-Tick Rollouts
    # ------------------------------------------------------------------
    def reset_macro_state(self) -> None:
        """Reset persistent GPU `#313 repeat_down` Kuaila cadence state for all envs."""
        self.macro_rdown_step.fill_(-100)
        self.macro_rdown_dir.zero_()

    def _pack_k_accum_dict(self, *, copy: bool = False, wk_seq: torch.Tensor | None = None) -> dict[str, torch.Tensor]:
        ai = self._k_acc_i32.clone() if copy else self._k_acc_i32
        af = self._k_acc_f32.clone() if copy else self._k_acc_f32
        out: dict[str, torch.Tensor] = {
            "wall_ticks": ai[:, 0],
            "ps2_ticks": ai[:, 1],
            "rdown_ticks": ai[:, 2],
            "low_slip_k_ticks": ai[:, 3],
            "first_done_step": ai[:, 4],
            "first_done_outcome": ai[:, 5],
            "first_done_race_ms": af[:, 0],
            "min_spd": af[:, 1],
            "max_wdrop": af[:, 2],
            "first_done_prog": af[:, 4],
            "first_done_prev_prog": af[:, 5],
            "misfire_retaps": af[:, 7],
        }
        if wk_seq is not None:
            out["wk_seq"] = wk_seq.clone() if copy else wk_seq
        return out

    def _save_graph_capture_state(self) -> tuple:
        ld_saved = self.live_device.save_state()
        rl_tensors = self._rl_state_tensors()
        rl_saved = {k: t.clone() for k, t in rl_tensors.items()}
        extra_saved = (
            self.macro_rdown_step.clone(),
            self.macro_rdown_dir.clone(),
            self._k_macro_cfg.clone(),
            self._k_active.clone(),
            self._k_meta_i32.clone(),
            self._k_seed_shift.clone(),
            self._k_fin_prog.clone(),
        )
        return ld_saved, rl_tensors, rl_saved, extra_saved

    def _restore_graph_capture_state(self, saved: tuple) -> None:
        ld_saved, rl_tensors, rl_saved, extra_saved = saved
        self.live_device.restore_state(ld_saved)
        for k, saved_t in rl_saved.items():
            rl_tensors[k].copy_(saved_t)
        self.macro_rdown_step.copy_(extra_saved[0])
        self.macro_rdown_dir.copy_(extra_saved[1])
        self._k_macro_cfg.copy_(extra_saved[2])
        self._k_active.copy_(extra_saved[3])
        self._k_meta_i32.copy_(extra_saved[4])
        self._k_seed_shift.copy_(extra_saved[5])
        self._k_fin_prog.copy_(extra_saved[6])

    def _stage_macro_cfg(self, macro_cfg: torch.Tensor | np.ndarray, K: int) -> None:
        B = self.envs
        if isinstance(macro_cfg, torch.Tensor):
            cfg_t = macro_cfg.to(device=self.device, dtype=torch.float32, non_blocking=True)
        else:
            cfg_t = torch.as_tensor(macro_cfg, device=self.device, dtype=torch.float32)
        if cfg_t.ndim != 2 or cfg_t.shape[0] != B or cfg_t.shape[1] not in (8, V19_MACRO_CFG_DIM):
            raise ValueError(
                f"Expected macro_cfg of shape ({B}, 8) or ({B}, {V19_MACRO_CFG_DIM}), got {tuple(cfg_t.shape)}"
            )
        if cfg_t.shape[1] == V19_MACRO_CFG_DIM:
            self._k_macro_cfg.copy_(cfg_t)
        else:
            self._k_macro_cfg[:, :8].copy_(cfg_t)
            self._k_macro_cfg[:, 8].fill_(float(K))
            self._k_macro_cfg[:, 9].fill_(280.0)

    def _stage_active_mask(self, active: torch.Tensor | np.ndarray | None) -> None:
        B = self.envs
        if active is None:
            self._k_active.fill_(1)
            return
        if isinstance(active, torch.Tensor):
            a_t = active.to(device=self.device, dtype=torch.int32, non_blocking=True)
        else:
            a_t = torch.as_tensor(active, device=self.device, dtype=torch.int32)
        if a_t.shape != (B,):
            raise ValueError(f"Expected active mask of shape ({B},), got {tuple(a_t.shape)}")
        self._k_active.copy_(a_t)

    def _stage_seed_shift(self, seed_shift: torch.Tensor | np.ndarray | None) -> bool:
        if seed_shift is None:
            return False
        B = self.envs
        if isinstance(seed_shift, torch.Tensor):
            s_t = seed_shift.to(device=self.device, dtype=torch.int32, non_blocking=(seed_shift.device == self.device))
        else:
            s_t = torch.as_tensor(seed_shift, device=self.device, dtype=torch.int32)
        if s_t.shape != (B,):
            raise ValueError(f"Expected seed_shift of shape ({B},), got {tuple(s_t.shape)}")
        self._k_seed_shift.copy_(s_t)
        return True

    def _stage_meta_scalars(
        self, start_tick: int, seg_offset: int, has_seed: int, finish_line_prog: float | None, seed_k_len: int = 1,
    ) -> None:
        meta_cpu = torch.tensor(
            [int(start_tick), int(seg_offset), int(has_seed), max(1, int(seed_k_len))],
            dtype=torch.int32,
        )
        self._k_meta_i32.copy_(meta_cpu, non_blocking=False)
        if finish_line_prog is not None:
            self._k_fin_prog.fill_(float(finish_line_prog))
        else:
            self._k_fin_prog.fill_(float(self.lap_length * float(self.env_laps)))

    def _macro_geo_args(self) -> tuple:
        """Raw VRAM physics/route tensors consumed by ``v19_macro_step_kernel`` (solver_fast-safe)."""
        s = self.live_device.s
        return (
            s["pos"], self.pos_lo, s["forward"], s["right"], self.rl_sec,
            self.gpu_meta.gate_out_c, self.gpu_meta.gate_out_n, self.gpu_meta.next_sec,
        )

    def compute_macro_want_keys(
        self,
        macro_cfg: torch.Tensor | np.ndarray,
        *,
        active: torch.Tensor | np.ndarray | None = None,
        g_tick: int = 0,
        seg_step: int = 0,
        k_total: int = 40,
        finish_line_prog: float | None = None,
        seed_wk_row: torch.Tensor | np.ndarray | None = None,
        seed_wk_k: torch.Tensor | np.ndarray | None = None,
        seed_shift: torch.Tensor | np.ndarray | None = None,
        step_i: int = 0,
        out_want_keys: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """Run 1 launch of fused ``v19_macro_step_kernel`` on live GPU state -> ``(B, 7)`` int32 ``want_keys``.

        Reads raw VRAM physics/route state only (never ``obs_buf``), so it is valid after
        ``solver_fast`` ticks too. Accepts either single-row ``seed_wk_row`` ``(7,)``/``(1,7)``
        or multi-row ``seed_wk_k`` ``(L,7)`` with optional per-env ``seed_shift`` ``(B,)`` int32.
        """
        B = self.envs
        ld = self.live_device
        stride_env = int(ld.n_pack.stride(0))
        if int(ld.f_pack.stride(0)) != stride_env:
            raise RuntimeError(f"Stride mismatch: n_pack={stride_env} vs f_pack={int(ld.f_pack.stride(0))}")
        self._stage_macro_cfg(macro_cfg, k_total)
        self._stage_active_mask(active)
        has_seed = 0
        seed_k_len = 1
        seed_src = seed_wk_k if seed_wk_k is not None else seed_wk_row
        if seed_src is not None:
            sr = torch.as_tensor(seed_src, device=self.device, dtype=torch.int32)
            if sr.shape == (7,):
                seed_buf = sr.unsqueeze(0).contiguous()
            elif sr.ndim == 2 and sr.shape[1] == 7 and sr.shape[0] >= 1:
                seed_buf = sr.contiguous()
            else:
                raise ValueError(f"Expected seed_wk_row/seed_wk_k of shape (7,) or (L>=1, 7), got {tuple(sr.shape)}")
            has_seed = 1
            seed_k_len = int(seed_buf.shape[0])
        else:
            seed_buf = getattr(self, "_k_dummy_seed_1", None)
            if seed_buf is None:
                with torch.inference_mode(False), torch.no_grad():
                    seed_buf = torch.zeros((1, 7), device=self.device, dtype=torch.int32)
                self._k_dummy_seed_1 = seed_buf
        has_shift = self._stage_seed_shift(seed_shift)
        self._stage_meta_scalars(g_tick, seg_step, has_seed, finish_line_prog, seed_k_len=seed_k_len)

        dst = self.want_keys if out_want_keys is None else out_want_keys
        if dst.shape != (B, 7) or dst.dtype != torch.int32 or dst.device != self.device:
            raise ValueError(f"out_want_keys must be ({B}, 7) int32 on {self.device}")
        dummy_rec = getattr(self, "_k_dummy_rec_u8", None)
        if dummy_rec is None:
            with torch.inference_mode(False), torch.no_grad():
                dummy_rec = torch.empty((1, 1, 7), device=self.device, dtype=torch.uint8)
            self._k_dummy_rec_u8 = dummy_rec

        blocks = triton.cdiv(B, self.env_block)
        v19_macro_step_kernel[(blocks,)](
            self._k_macro_cfg, self._k_active,
            ld.n_pack, ld.f_pack, stride_env,
            *self._macro_geo_args(),
            self.held_keys, self.drift_dir, self.nitro, self.slot_dis, self.route_dist,
            self.macro_rdown_step, self.macro_rdown_dir,
            self._k_meta_i32, self._k_fin_prog, seed_buf,
            dst, dummy_rec, self._k_pre_ps,
            float(self.inst_min_usable), int(step_i), int(k_total), B,
            SLOTS=self.slot_cap, RECORD_WK=False, BLOCK=self.env_block,
            seed_shift_ptr=self._k_seed_shift, HAS_SEED_SHIFT=has_shift,
            ang_vel_ptr=ld.s["ang"], HAS_ANG_VEL=True,
        )
        return dst

    def _k_tick_after_wk(
        self,
        step_i: int,
        K: int,
        *,
        use_frame_graph: bool,
        skip_inter_lidar: bool,
        solver_fast: bool,
        masked: bool,
        deactivate_done: bool,
        refresh_tail_obs: bool = False,
    ) -> None:
        """One K-rollout tick after ``self.want_keys`` is staged: step kernels + post-tick accumulator.

        ``self._k_running`` is the live per-tick decode mask (init = ``active``; cleared on first done
        when ``deactivate_done``), so frozen/finished envs skip PageInput, physics and route/check.
        When ``solver_fast and refresh_tail_obs``, the final ``hist_frames`` ticks compute masked
        ``obs_buf`` (with history shift) inside the graph for exact 704-dim ``ValueNetGPU`` queries.
        """
        B = self.envs
        env_blk = self.env_block
        blocks = triton.cdiv(B, env_blk)
        ld = self.live_device
        stride_env = int(ld.n_pack.stride(0))
        tail_start = max(0, K - self.hist_frames)
        lidar_start = 0 if (self.auto_reset or not skip_inter_lidar) else tail_start
        self._launch_step_kernels(
            None,
            use_frame_graph=use_frame_graph,
            use_want_keys=True,
            run_lidar=step_i >= lidar_start,
            copy_final_obs=self.auto_reset or (step_i == K - 1),
            solver_fast=solver_fast,
            decode_mask=self._k_running,
            phys_mask=masked,
            defer_auto_reset=True,
        )
        if solver_fast and refresh_tail_obs and step_i >= tail_start:
            self.compute_obs_now(
                fill_history=False, shift_history=True,
                env_mask=self._k_running if masked else None,
            )
        if self.auto_reset:
            if solver_fast:
                torch.ne(self.ended, 0, out=self.done_mask_i32)
            else:
                torch.ne(self.tail_buf[:, 1], 0.0, out=self.done_mask_i32)
            if masked:
                self.done_mask_i32.mul_(self._k_running)
        v19_post_tick_accum_kernel[(blocks,)](
            self._k_running, self.want_keys, self._k_pre_ps,
            ld.n_pack, ld.f_pack, stride_env,
            self.route_dist, self.dec_wall, self.tail_buf, self.ended, self.race_ms,
            self._k_meta_i32, self._k_acc_i32, self._k_acc_f32,
            step_i, B,
            SOLVER_FAST=bool(solver_fast), DEACTIVATE_DONE=bool(deactivate_done), BLOCK=env_blk,
        )
        if self.auto_reset:
            self._run_reset_And_observe(self.done_mask_i32, None)

    def _k_init_accum(self) -> None:
        B = self.envs
        ld = self.live_device
        v19_init_k_accum_kernel[(triton.cdiv(B, self.env_block),)](
            self._k_active, ld.n_pack, int(ld.n_pack.stride(0)), self.route_dist,
            self._k_running, self._k_acc_i32, self._k_acc_f32,
            B, BLOCK=self.env_block,
        )

    def _launch_wk_k_body(
        self,
        wk_seq_buf: torch.Tensor,
        K: int,
        *,
        use_frame_graph: bool,
        skip_inter_lidar: bool,
        solver_fast: bool = False,
        masked: bool = False,
        deactivate_done: bool = False,
        refresh_tail_obs: bool = False,
    ) -> None:
        B = self.envs
        env_blk = self.env_block
        blocks = triton.cdiv(B, env_blk)
        ld = self.live_device
        stride_env = int(ld.n_pack.stride(0))
        if int(ld.f_pack.stride(0)) != stride_env:
            raise RuntimeError(f"Stride mismatch: n_pack={stride_env} vs f_pack={int(ld.f_pack.stride(0))}")
        self._k_init_accum()
        for step_i in range(K):
            v19_stage_wk_tick_kernel[(blocks,)](
                wk_seq_buf, self.want_keys, ld.n_pack, stride_env, self._k_pre_ps,
                step_i, B, BLOCK=env_blk,
            )
            self._k_tick_after_wk(
                step_i, K, use_frame_graph=use_frame_graph, skip_inter_lidar=skip_inter_lidar,
                solver_fast=solver_fast, masked=masked, deactivate_done=deactivate_done,
                refresh_tail_obs=refresh_tail_obs,
            )

    def _capture_k_graph(self, entry: dict, body, prep) -> None:
        """Warm up on a side stream (no Triton JIT inside capture), then capture ``body()`` once."""
        saved = self._save_graph_capture_state()
        try:
            prep()
            self._run_reset_And_observe(None, True)
            stream = torch.cuda.Stream(device=self.device)
            stream.wait_stream(torch.cuda.current_stream(self.device))
            with torch.cuda.stream(stream):
                body(False)
            torch.cuda.current_stream(self.device).wait_stream(stream)
            prep()
            self._run_reset_And_observe(None, True)
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph):
                body(False)
            entry["graph"] = graph
        except RuntimeError as exc:
            entry["graph"] = None
            entry["capture_failed"] = True
            if not self._multitick_graph_warned:
                self._multitick_graph_warned = True
                print(f"[GpuVecEnv] Warning: multi-tick CUDA Graph capture failed ({exc}); using ungraphed fallback.", flush=True)
        finally:
            self._restore_graph_capture_state(saved)
            del saved

    def _get_or_capture_wk_k_graph(
        self, K: int, skip_inter_lidar: bool, want_graph: bool,
        solver_fast: bool = False, masked: bool = False, deactivate_done: bool = False,
        refresh_tail_obs: bool = False,
    ) -> dict:
        key = (int(K), bool(skip_inter_lidar), bool(solver_fast), bool(masked), bool(deactivate_done), bool(refresh_tail_obs))
        entry = self._wk_k_graphs.get(key)
        if entry is not None and ((not want_graph) or entry["graph"] is not None or entry["capture_failed"]):
            return entry

        B = self.envs
        with torch.inference_mode(False), torch.no_grad():
            if entry is None:
                entry = {
                    "wk_seq_buf": torch.zeros((K, B, 7), device=self.device, dtype=torch.uint8),
                    "graph": None,
                    "capture_failed": False,
                }
                self._wk_k_graphs[key] = entry
            if not want_graph:
                return entry

            def prep():
                entry["wk_seq_buf"].zero_()
                entry["wk_seq_buf"][:, :, 0] = 1
                self._k_active.fill_(1)
                self._k_meta_i32.zero_()

            def body(use_frame_graph):
                self._launch_wk_k_body(
                    entry["wk_seq_buf"], K, use_frame_graph=use_frame_graph, skip_inter_lidar=skip_inter_lidar,
                    solver_fast=solver_fast, masked=masked, deactivate_done=deactivate_done,
                    refresh_tail_obs=refresh_tail_obs,
                )

            self._capture_k_graph(entry, body, prep)
        return entry

    def _k_mask_flags(self, active, active_mask, deactivate_done: bool):
        act = active if active is not None else active_mask
        masked = (act is not None) or bool(deactivate_done)
        if masked and not self.live_device.use_fused_substep:
            self._ensure_inactive_snap()
        return act, masked

    def rollout_want_keys_graph(
        self,
        wk_seq_k: torch.Tensor | np.ndarray,
        *,
        active: torch.Tensor | np.ndarray | None = None,
        active_mask: torch.Tensor | np.ndarray | None = None,
        start_tick: int = 0,
        solver_fast: bool = True,
        deactivate_done: bool = False,
        refresh_tail_obs: bool = False,
        skip_intermediate_lidar: bool | None = None,
        use_graph: bool | None = None,
        copy: bool = False,
        return_accum: bool = False,
    ):
        """Replay ``K`` consecutive ``(K, B, 7)`` ``want_keys`` ticks in 1 single ``cudaGraphLaunch`` (`0-ULP`).

        - ``solver_fast=True`` (default): pure-physics ticks (no lidar/obs/rewards); returned
          ``obs``/``final_obs``/``tail`` buffers are NOT refreshed -> use ``return_accum`` stats,
          ``read_solver_state()`` and ``compute_obs_now()``. ``solver_fast=False`` refreshes them
          bit-identically to tick-by-tick ``step_want_keys``.
        - ``active`` / ``active_mask`` ``(B,)``: frozen envs skip all kernels incl. physics substeps.
        - ``deactivate_done``: envs freeze right after their first done (finish/fall/stuck[/trunc]).
        """
        B = self.envs
        if isinstance(wk_seq_k, torch.Tensor):
            if wk_seq_k.ndim != 3 or wk_seq_k.shape[1] != B or wk_seq_k.shape[2] != 7:
                raise ValueError(f"Expected wk_seq_k of shape (K, {B}, 7), got {tuple(wk_seq_k.shape)}")
            K = int(wk_seq_k.shape[0])
            wk_src = wk_seq_k
        else:
            arr = np.asarray(wk_seq_k, dtype=np.uint8)
            if arr.ndim != 3 or arr.shape[1] != B or arr.shape[2] != 7:
                raise ValueError(f"Expected wk_seq_k of shape (K, {B}, 7), got {tuple(arr.shape)}")
            K = int(arr.shape[0])
            wk_src = torch.as_tensor(arr, device=self.device, dtype=torch.uint8)
        if K <= 0:
            raise ValueError(f"K must be >= 1, got {K}")

        fast = bool(solver_fast)
        act, masked = self._k_mask_flags(active, active_mask, deactivate_done)
        skip_inter = True if fast else ((not self.auto_reset) if skip_intermediate_lidar is None else bool(skip_intermediate_lidar))
        want_graph = self._use_multitick_graph if use_graph is None else bool(use_graph)
        tail_obs = bool(refresh_tail_obs and fast)
        entry = self._get_or_capture_wk_k_graph(K, skip_inter, want_graph, fast, masked, bool(deactivate_done), tail_obs)

        if wk_src.data_ptr() != entry["wk_seq_buf"].data_ptr():
            entry["wk_seq_buf"].copy_(wk_src.to(dtype=torch.uint8), non_blocking=(wk_src.device == self.device))
        self._stage_active_mask(act)
        self._stage_meta_scalars(start_tick, 0, 0, None)

        if want_graph and entry["graph"] is not None:
            entry["graph"].replay()
        else:
            self._launch_wk_k_body(
                entry["wk_seq_buf"], K, use_frame_graph=True, skip_inter_lidar=skip_inter,
                solver_fast=fast, masked=masked, deactivate_done=bool(deactivate_done),
                refresh_tail_obs=tail_obs,
            )

        obs_ret = self.obs_buf.clone() if copy else self.obs_buf
        fobs_ret = self.final_obs_buf.clone() if copy else self.final_obs_buf
        tail_ret = self.tail_buf.clone() if copy else self.tail_buf
        if return_accum:
            return obs_ret, fobs_ret, tail_ret, self._pack_k_accum_dict(copy=copy)
        return obs_ret, fobs_ret, tail_ret

    # Alias matching V19.3 Track C specification
    step_want_keys_k_graph = rollout_want_keys_graph

    def _launch_macro_k_body(
        self,
        K: int,
        seed_wk_buf: torch.Tensor,
        rec_wk_buf: torch.Tensor,
        *,
        record_wk: bool,
        use_frame_graph: bool,
        skip_inter_lidar: bool,
        solver_fast: bool = False,
        masked: bool = False,
        deactivate_done: bool = False,
        refresh_tail_obs: bool = False,
        has_seed_shift: bool = False,
    ) -> None:
        B = self.envs
        env_blk = self.env_block
        blocks = triton.cdiv(B, env_blk)
        ld = self.live_device
        stride_env = int(ld.n_pack.stride(0))
        if int(ld.f_pack.stride(0)) != stride_env:
            raise RuntimeError(f"Stride mismatch: n_pack={stride_env} vs f_pack={int(ld.f_pack.stride(0))}")
        min_ex = float(self.inst_min_usable)
        geo = self._macro_geo_args()

        self._k_init_accum()
        for step_i in range(K):
            v19_macro_step_kernel[(blocks,)](
                self._k_macro_cfg, self._k_running,
                ld.n_pack, ld.f_pack, stride_env,
                *geo,
                self.held_keys, self.drift_dir, self.nitro, self.slot_dis, self.route_dist,
                self.macro_rdown_step, self.macro_rdown_dir,
                self._k_meta_i32, self._k_fin_prog, seed_wk_buf,
                self.want_keys, rec_wk_buf, self._k_pre_ps,
                min_ex, step_i, K, B,
                SLOTS=self.slot_cap, RECORD_WK=record_wk, BLOCK=env_blk,
                seed_shift_ptr=self._k_seed_shift, HAS_SEED_SHIFT=bool(has_seed_shift),
                ang_vel_ptr=ld.s["ang"], HAS_ANG_VEL=True,
            )
            self._k_tick_after_wk(
                step_i, K, use_frame_graph=use_frame_graph, skip_inter_lidar=skip_inter_lidar,
                solver_fast=solver_fast, masked=masked, deactivate_done=deactivate_done,
                refresh_tail_obs=refresh_tail_obs,
            )

    def _get_or_capture_macro_k_graph(
        self, K: int, record_wk: bool, skip_inter_lidar: bool, want_graph: bool,
        solver_fast: bool = False, masked: bool = False, deactivate_done: bool = False,
        refresh_tail_obs: bool = False, has_seed_shift: bool = False, seed_cap: int = 0,
    ) -> dict:
        eff_cap = max(int(K) + 160, 256)
        if int(seed_cap) > eff_cap:
            eff_cap = ((int(seed_cap) + 63) // 64) * 64
        key = (
            int(K), bool(record_wk), bool(skip_inter_lidar), bool(solver_fast),
            bool(masked), bool(deactivate_done), bool(refresh_tail_obs),
            bool(has_seed_shift), int(eff_cap),
        )
        entry = self._macro_k_graphs.get(key)
        if entry is not None and ((not want_graph) or entry["graph"] is not None or entry["capture_failed"]):
            return entry

        B = self.envs
        with torch.inference_mode(False), torch.no_grad():
            if entry is None:
                rec_shape = (K, B, 7) if record_wk else (1, 1, 7)
                entry = {
                    "seed_wk_buf": torch.zeros((eff_cap, 7), device=self.device, dtype=torch.int32),
                    "rec_wk_buf": torch.zeros(rec_shape, device=self.device, dtype=torch.uint8),
                    "graph": None,
                    "capture_failed": False,
                }
                self._macro_k_graphs[key] = entry
            if not want_graph:
                return entry

            def prep():
                self._k_macro_cfg.zero_()
                self._k_macro_cfg[:, 2] = 1.0  # rlink_en
                self._k_macro_cfg[:, 4] = 1.0  # dual_en
                self._k_macro_cfg[:, 8] = float(K)
                self._k_active.fill_(1)
                self._k_meta_i32.zero_()
                self._k_meta_i32[3] = int(eff_cap)
                self._k_seed_shift.zero_()
                self.macro_rdown_step.fill_(-100)
                self.macro_rdown_dir.zero_()
                entry["seed_wk_buf"].zero_()

            def body(use_frame_graph):
                self._launch_macro_k_body(
                    K, entry["seed_wk_buf"], entry["rec_wk_buf"],
                    record_wk=record_wk, use_frame_graph=use_frame_graph, skip_inter_lidar=skip_inter_lidar,
                    solver_fast=solver_fast, masked=masked, deactivate_done=deactivate_done,
                    refresh_tail_obs=refresh_tail_obs, has_seed_shift=has_seed_shift,
                )

            self._capture_k_graph(entry, body, prep)
        return entry

    def rollout_macro_graph(
        self,
        macro_cfg: torch.Tensor | np.ndarray,
        K: int,
        *,
        active: torch.Tensor | np.ndarray | None = None,
        active_mask: torch.Tensor | np.ndarray | None = None,
        start_tick: int = 0,
        seg_offset: int = 0,
        finish_line_prog: float | None = None,
        seed_wk_k: torch.Tensor | np.ndarray | None = None,
        seed_shift: torch.Tensor | np.ndarray | None = None,
        record_wk_out: torch.Tensor | bool = False,
        reset_rdown_state: bool = False,
        solver_fast: bool = True,
        deactivate_done: bool = True,
        refresh_tail_obs: bool = False,
        skip_intermediate_lidar: bool | None = None,
        use_graph: bool | None = None,
        copy: bool = False,
        return_accum: bool = False,
    ):
        """Run ``K`` consecutive ``[v19_macro_step_kernel -> step_want_keys]`` ticks in 1 ``cudaGraphLaunch`` (`0-ULP`).

        ``macro_cfg`` is ``(B, 10)`` (or compact ``(B, 8)``) float32 per-env macro command config:
          ``[macro_id, target_slip, rlink_en, rlink_b44, dual_en, ov_cmd, k_period, start_retap_tick, seg_len, fin_burn_dist]``.
        ``seed_wk_k`` accepts ANY contiguous ``(L, 7)`` (``L >= 1``) tensor; optional per-env
        ``seed_shift`` ``(B,)`` int32 shifts each env's lookup to ``clamp(step_i + seed_shift[e], 0, L - 1)``.
        When ``record_wk_out`` is ``True`` or a ``(K, B, 7)`` tensor, exact emitted ``want_keys`` are recorded
        in VRAM for lossless ``0-ULP`` trajectory export (also accessible at ``self.last_macro_wk``).

        V19.3 defaults are solver-oriented: ``solver_fast=True`` (pure physics, obs/tail not refreshed;
        call ``compute_obs_now()`` once for a value-net query) and ``deactivate_done=True`` (finished /
        fallen / stuck envs freeze immediately and skip remaining physics inside the same graph).
        ``active``/``active_mask`` ``(B,)`` freezes envs from the start.
        """
        B = self.envs
        K = int(K)
        if K <= 0:
            raise ValueError(f"K must be >= 1, got {K}")
        record_tensor = record_wk_out if isinstance(record_wk_out, torch.Tensor) else None
        if record_tensor is not None and tuple(record_tensor.shape) != (K, B, 7):
            raise ValueError(f"Expected record_wk_out of shape ({K}, {B}, 7), got {tuple(record_tensor.shape)}")
        record_wk = bool(record_wk_out) if not isinstance(record_wk_out, torch.Tensor) else True

        sk: torch.Tensor | None = None
        seed_k_len = 1
        has_seed = 0
        if seed_wk_k is not None:
            sk = torch.as_tensor(seed_wk_k, device=self.device, dtype=torch.int32)
            if sk.ndim != 2 or sk.shape[1] != 7 or sk.shape[0] < 1:
                raise ValueError(f"Expected seed_wk_k of shape (L>=1, 7), got {tuple(sk.shape)}")
            seed_k_len = int(sk.shape[0])
            has_seed = 1
        has_shift = seed_shift is not None

        fast = bool(solver_fast)
        act, masked = self._k_mask_flags(active, active_mask, deactivate_done)
        skip_inter = True if fast else ((not self.auto_reset) if skip_intermediate_lidar is None else bool(skip_intermediate_lidar))
        want_graph = self._use_multitick_graph if use_graph is None else bool(use_graph)
        tail_obs = bool(refresh_tail_obs and fast)
        entry = self._get_or_capture_macro_k_graph(
            K, record_wk, skip_inter, want_graph, fast, masked, bool(deactivate_done), tail_obs,
            has_seed_shift=has_shift, seed_cap=seed_k_len,
        )

        self._stage_macro_cfg(macro_cfg, K)
        self._stage_active_mask(act)
        if has_shift:
            self._stage_seed_shift(seed_shift)
        if reset_rdown_state:
            self.reset_macro_state()
        if sk is not None:
            entry["seed_wk_buf"][:seed_k_len].copy_(sk)
        self._stage_meta_scalars(start_tick, seg_offset, has_seed, finish_line_prog, seed_k_len=seed_k_len)

        if want_graph and entry["graph"] is not None:
            entry["graph"].replay()
        else:
            self._launch_macro_k_body(
                K, entry["seed_wk_buf"], entry["rec_wk_buf"],
                record_wk=record_wk, use_frame_graph=True, skip_inter_lidar=skip_inter,
                solver_fast=fast, masked=masked, deactivate_done=bool(deactivate_done),
                refresh_tail_obs=tail_obs, has_seed_shift=has_shift,
            )

        rec_view = entry["rec_wk_buf"] if record_wk else None
        self.last_macro_wk = rec_view
        if record_tensor is not None and rec_view is not None:
            record_tensor.copy_(rec_view, non_blocking=(record_tensor.device == self.device))

        obs_ret = self.obs_buf.clone() if copy else self.obs_buf
        fobs_ret = self.final_obs_buf.clone() if copy else self.final_obs_buf
        tail_ret = self.tail_buf.clone() if copy else self.tail_buf
        if return_accum:
            return obs_ret, fobs_ret, tail_ret, self._pack_k_accum_dict(copy=copy, wk_seq=rec_view)
        return obs_ret, fobs_ret, tail_ret

    # Alias matching V19.3 Track C specification
    rollout_macro_k_graph = rollout_macro_graph

    # ------------------------------------------------------------------
    # Pure-VRAM Flat Snapshot Bank & Single-Kernel Batch Restore (Zero Host Sync)
    # ------------------------------------------------------------------
    _GLOBAL_RL_KEYS = frozenset({"shared_rng_state", "shortcut_choices", "shortcut_entries"})

    def _get_snap_table(self) -> FlatSnapshotTable:
        tbl = getattr(self, "_flat_snap_table", None)
        if tbl is None:
            ld = self.live_device
            items: list[tuple[str, torch.Tensor]] = [(f"ld.s.{k}", ld.s[k]) for k in ld._state_tensor_keys()]
            for name in ("now_i", "moto_i", "seconds", "fwd_in", "rev_in", "raw_steer", "inverted"):
                items.append((f"ld.{name}", getattr(ld, name)))
            # Include pos_lo / vel_lo if not aliased into ld.s
            items.append(("rl.pos_lo", self.pos_lo))
            items.append(("rl.vel_lo", self.vel_lo))
            for name, t in self._rl_state_tensors().items():
                if name not in self._GLOBAL_RL_KEYS and t.shape[0] == self.envs:
                    items.append((f"rl.{name}", t))
            tbl = FlatSnapshotTable(items, ld.n_pack, ld.f_pack, self.envs, self.device)
            self._flat_snap_table = tbl
        return tbl

    @property
    def snapshot_row_u32(self) -> int:
        return self._get_snap_table().total_u32

    def alloc_snapshot_bank(self, capacity: int) -> torch.Tensor:
        """Allocate a contiguous flat VRAM snapshot bank ``(capacity, snapshot_row_u32)`` int32."""
        return self._get_snap_table().alloc_bank(capacity)

    def capture_into_bank(self, bank: torch.Tensor, env_indices=None, bank_indices=None) -> torch.Tensor:
        """Capture selected envs directly into an existing flat VRAM snapshot bank in 1 Triton launch."""
        return self._get_snap_table().capture(env_indices, bank=bank, bank_indices=bank_indices)

    def restore_from_bank(self, bank: torch.Tensor, src_indices=None, dst_indices=None) -> None:
        """Restore arbitrary snapshot-bank rows into arbitrary env slots in 1 Triton launch (0-ULP)."""
        self._get_snap_table().restore(bank, src_indices=src_indices, dst_indices=dst_indices)

    def capture_snapshot(self, indices=None) -> dict:
        """Capture ALL device state tensors (LiveDevice + GpuVecEnv RL state) into a flat VRAM bank (1 launch)."""
        tbl = self._get_snap_table()
        flat = tbl.capture(indices)
        rl_tensors = self._rl_state_tensors()
        rl_global: dict[str, torch.Tensor] = {}
        for name, t in rl_tensors.items():
            if name in self._GLOBAL_RL_KEYS or t.shape[0] != self.envs:
                rl_global[name] = t.clone()
        return {
            "flat": flat,
            "layout_sig": tbl.layout_sig,
            "overflow": self.live_device.overflow.clone(),
            "rl_global": rl_global,
            "size": int(flat.shape[0]),
        }

    def restore_snapshot(self, snap: dict, src_indices=None, dst_indices=None) -> None:
        """Restore flat VRAM snapshot into ``dst_indices`` from ``src_indices`` in 1 Triton launch (0-ULP)."""
        tbl = self._get_snap_table()
        if "flat" in snap:
            if "layout_sig" in snap and snap["layout_sig"] != tbl.layout_sig:
                raise ValueError("GpuVecEnv snapshot layout mismatch across incompatible instances")
            tbl.restore(snap["flat"], src_indices=src_indices, dst_indices=dst_indices)
            if "overflow" in snap:
                self.live_device.overflow.copy_(snap["overflow"])
            if dst_indices is None and src_indices is None:
                rl_tensors = self._rl_state_tensors()
                for name, src_t in snap.get("rl_global", {}).items():
                    dst = rl_tensors.get(name)
                    if dst is not None and dst.shape == src_t.shape:
                        dst.copy_(src_t)
            return
        # Legacy dict-of-tensors fallback
        self.live_device.restore_snapshot(snap["live"], src_indices=src_indices, dst_indices=dst_indices)
        snap_count = int(snap["size"])
        s_idx = self.live_device._norm_idx(src_indices, snap_count)
        d_idx = self.live_device._norm_idx(dst_indices, self.envs)
        rl_tensors = self._rl_state_tensors()

        for name, src_t in snap["rl"].items():
            dst = rl_tensors.get(name)
            if dst is None:
                continue
            if s_idx is None and d_idx is None:
                if src_t.shape[0] == dst.shape[0]:
                    dst.copy_(src_t)
                elif src_t.shape[0] == 1:
                    dst.copy_(src_t.expand(*dst.shape))
                else:
                    raise ValueError(f"Snapshot size {src_t.shape[0]} != env count {dst.shape[0]} for {name}")
                continue
            vals = src_t if s_idx is None else src_t.index_select(0, s_idx)
            if d_idx is None:
                if vals.shape[0] == 1 and dst.shape[0] > 1:
                    vals = vals.expand(*dst.shape)
                dst.copy_(vals)
            else:
                if vals.shape[0] == 1 and d_idx.shape[0] > 1:
                    shape = list(vals.shape)
                    shape[0] = d_idx.shape[0]
                    vals = vals.expand(*shape)
                dst.index_copy_(0, d_idx, vals)

        if d_idx is None and s_idx is None:
            for name, src_t in snap.get("rl_global", {}).items():
                dst = rl_tensors.get(name)
                if dst is not None and dst.shape == src_t.shape:
                    dst.copy_(src_t)

    def shortcut_counts_host(self) -> tuple[dict[int, int], dict[int, int]]:
        """Read accumulated shortcut choice/entry counts (called once at summary/exit)."""
        choices_np = self.shortcut_choices.detach().cpu().numpy()
        entries_np = self.shortcut_entries.detach().cpu().numpy()
        choices = {int(i): int(v) for i, v in enumerate(choices_np) if int(v) > 0}
        entries = {int(i): int(v) for i, v in enumerate(entries_np) if int(v) > 0}
        return entries, choices

    def close(self) -> None:
        self._step_graph = None
        self._want_keys_step_graph = None
        self._wk_k_graphs.clear()
        self._macro_k_graphs.clear()
        self._wk_step_graphs.clear()
        self.last_macro_wk = None
        if getattr(self, "live_device", None) is not None:
            self.live_device.graph = None


# ---------------------------------------------------------------------------
# Canonical V19.0 want_keys <-> Fingering ReplayEdge[] Helpers ([contract-v19-repeat-down])
# ---------------------------------------------------------------------------
WANT_KEYS_COLS: tuple[str, ...] = ("up", "down", "left", "right", "drift", "boost", "exceed")
WANT_KEYS_COL_TO_ACT: tuple[int, ...] = (2, 3, 0, 1, 4, 5, 8)
WANT_KEYS_ACT_TO_COL: dict[int, int] = {act: col for col, act in enumerate(WANT_KEYS_COL_TO_ACT)}


def _validate_edge_encoding(ticks: list[dict], wk: np.ndarray) -> None:
    """Reject ordered events that the fixed-width GPU input would silently change."""
    encoded_edges, encoded_keys, _ = want_keys_to_edges(wk)
    held = {name: False for name in WANT_KEYS_COLS}
    for t, tk in enumerate(ticks):
        edges = tk.get("edges") if isinstance(tk, dict) else None
        if not isinstance(edges, list):
            held = dict(encoded_keys[t])
            continue
        original = []
        for edge in edges:
            action, down = int(edge["action"]), bool(edge["down"])
            col = WANT_KEYS_ACT_TO_COL.get(action)
            if col is None:
                raise ValueError(f"tick {t}: action {action} is not supported by GPU want_keys")
            held[WANT_KEYS_COLS[col]] = down
            # The JS accumulator dispatches boost/exceed only on down. Their releases
            # may be inserted by the GPU pulse encoding; final held state still matters.
            if down or action not in (5, 8):
                original.append((action, down))
        canonical = [
            (edge["action"], edge["down"]) for edge in encoded_edges[t]
            if edge["down"] or edge["action"] not in (5, 8)
        ]
        if original != canonical or held != encoded_keys[t]:
            raise ValueError(
                f"tick {t}: ordered edges are not losslessly representable by GPU want_keys; "
                "keep the original edges for JS replay (intra-tick releases, repeats or order would change)"
            )


def edges_to_want_keys(ticks: list[dict], *, strict: bool = False) -> np.ndarray:
    """Convert fingering ``ticks[]`` (ordered ``edges`` or ``keys``) -> ``(T, 7)`` int32 ``want_keys``.

    Losslessly preserves V19.0 ``repeat_down`` L/R steering flips (col 2/3 == 2), intra-tick
    ``[{1,true},{0,true}]`` ordering (col 2 == 2), 0ms ``UP_RETAP`` (col 0 == 2), and
    0ms boost/exceed retaps (2) and tap+release pulses (3).
    Legacy conversion keeps its original normalization by default. ``strict=True``
    rejects events outside that encoding; arbitrary event replay uses
    ``pack_ordered_events`` + ``step_ordered_events`` instead.
    """
    n = len(ticks)
    wk = np.zeros((n, 7), dtype=np.int32)
    held = [0] * 7
    for t, tk in enumerate(ticks):
        edges = tk.get("edges") if isinstance(tk, dict) else None
        if isinstance(edges, list):
            saw_down = [False] * 7
            saw_up = [False] * 7
            saw_repeat_down = [False] * 7
            last_pos = [-1] * 7
            cur = list(held)
            for pos_i, e in enumerate(edges):
                c = WANT_KEYS_ACT_TO_COL.get(int(e["action"]))
                if c is None:
                    continue
                if bool(e["down"]):
                    if cur[c] == 1:
                        saw_repeat_down[c] = True
                    saw_down[c] = True
                    cur[c] = 1
                else:
                    saw_up[c] = True
                    cur[c] = 0
                last_pos[c] = pos_i

            for c in range(7):
                if c == 0:
                    if held[0] == 1 and saw_up[0] and saw_down[0] and cur[0] == 1:
                        wk[t, 0] = 2
                    else:
                        wk[t, 0] = cur[0]
                elif c == 2:
                    # left=2: repeat_down while held (unless right fired after it) OR left-down AFTER right event
                    rt_after_lt = saw_down[3] and (last_pos[3] > last_pos[2])
                    lt_after_rt = saw_down[2] and (last_pos[3] >= 0) and (last_pos[2] > last_pos[3])
                    if cur[2] == 1 and ((saw_repeat_down[2] and not rt_after_lt) or lt_after_rt):
                        wk[t, 2] = 2
                    else:
                        wk[t, 2] = cur[2]
                elif c == 3:
                    if cur[3] == 1 and saw_repeat_down[3]:
                        wk[t, 3] = 2
                    else:
                        wk[t, 3] = cur[3]
                elif c in (5, 6):
                    if held[c] == 1 and saw_up[c] and saw_down[c] and cur[c] == 1:
                        wk[t, c] = 2
                    elif saw_down[c] and saw_up[c] and cur[c] == 0:
                        wk[t, c] = 3
                    elif held[c] == 1 and saw_repeat_down[c] and cur[c] == 1:
                        wk[t, c] = 2
                    else:
                        wk[t, c] = cur[c]
                else:
                    wk[t, c] = cur[c]
            held = cur
        else:
            keys = (tk.get("keys") or {}) if isinstance(tk, dict) else {}
            cur = [1 if keys.get(k) else 0 for k in WANT_KEYS_COLS]
            wk[t] = cur
            held = cur
    if strict:
        _validate_edge_encoding(ticks, wk)
    return wk


def want_keys_to_edges(wk: np.ndarray) -> tuple[list[list[dict]], list[dict[str, bool]], int]:
    """Convert ``(T, 7)`` int32 ``want_keys`` -> exact ``(edges[], keys[], dual_tap_count)``.

    Matches Triton ``frame_begin_kernel`` dispatch order 1-to-1:
      up(0) -> down(1) -> left_normal(2!=2) -> right(3) -> left_repeat_last(2==2) -> drift(4) -> boost(5) -> exceed(6).
    Emits exact ``{action: 0|1, down: true}`` on ``repeat_down`` without bogus release, passing ``rl/fingering.py check``.
    """
    n = int(wk.shape[0])
    all_edges: list[list[dict]] = []
    all_keys: list[dict[str, bool]] = []
    held = [0] * 7
    tap_count = 0
    for t in range(n):
        row = wk[t]
        edges: list[dict] = []
        new_held = list(held)

        # 0: UP (action 2)
        v0 = int(row[0])
        if v0 == 2 and held[0] == 1:
            edges.append({"action": 2, "down": False})
            edges.append({"action": 2, "down": True})
            new_held[0] = 1
        else:
            w0 = 1 if v0 != 0 else 0
            if w0 != held[0]:
                edges.append({"action": 2, "down": bool(w0)})
                new_held[0] = w0

        # 1: DOWN (action 3)
        w1 = 1 if int(row[1]) != 0 else 0
        if w1 != held[1]:
            edges.append({"action": 3, "down": bool(w1)})
            new_held[1] = w1

        # 2a: LEFT normal (action 0, deferred if v2 == 2)
        v2 = int(row[2])
        if v2 != 2:
            w2 = 1 if v2 != 0 else 0
            if w2 != held[2]:
                edges.append({"action": 0, "down": bool(w2)})
                new_held[2] = w2

        # 3: RIGHT (action 1; v3 == 2 always emits {1, true} without bogus release!)
        v3 = int(row[3])
        if v3 == 2:
            edges.append({"action": 1, "down": True})
            new_held[3] = 1
        else:
            w3 = 1 if v3 != 0 else 0
            if w3 != held[3]:
                edges.append({"action": 1, "down": bool(w3)})
                new_held[3] = w3

        # 2b: LEFT repeat_down / force-down LAST (action 0; runs AFTER RIGHT!)
        if v2 == 2:
            edges.append({"action": 0, "down": True})
            new_held[2] = 1

        # 4: DRIFT (action 4)
        w4 = 1 if int(row[4]) != 0 else 0
        if w4 != held[4]:
            edges.append({"action": 4, "down": bool(w4)})
            new_held[4] = w4

        # 5: BOOST (action 5) & 6: EXCEED (action 8)
        for c, act in ((5, 5), (6, 8)):
            vc = int(row[c])
            hc = held[c]
            if vc == 2 and hc == 1:
                edges.append({"action": act, "down": False})
                edges.append({"action": act, "down": True})
                new_held[c] = 1
                if c == 5:
                    tap_count += 1
            elif vc == 3:
                if hc == 1:
                    edges.append({"action": act, "down": False})
                edges.append({"action": act, "down": True})
                edges.append({"action": act, "down": False})
                new_held[c] = 0
                if c == 5:
                    tap_count += 1
            else:
                wc = 1 if vc in (1, 2) else 0
                if wc != hc:
                    edges.append({"action": act, "down": bool(wc)})
                    new_held[c] = wc

        held = new_held
        all_edges.append(edges)
        all_keys.append({WANT_KEYS_COLS[c]: bool(held[c]) for c in range(7)})
    return all_edges, all_keys, tap_count
