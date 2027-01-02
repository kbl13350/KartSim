"""Batched live-query device for the GPU tick engine (1 to 8,192+ environments).

The trace-based ``Device`` stages recorded ray and OBB payloads.  ``LiveDevice``
keeps the same SoA state layout, builds wheel/special/recovery rays and OBB
boxes from the current body pose every substep, queries the 4 m XZ cell grid on
the GPU, and runs multi-block physics substep stages across all SMs.
``capture_one()`` records all eight 2 ms substeps of a 16 ms frame into a
single CUDA Graph.
"""

from __future__ import annotations

import json
import os
import tempfile
import time

import numpy as np
import torch
import triton

from live_queries import Scene, surface_code_from_tag
from k_pre import BODY_HALF_HEIGHT, RAY_WIDTH, WHEEL_HEIGHT
from k_pack import (
    ANG, AVG_N, AUX, COMP, DELTA, EXTRA, FLAGS, FORWARD, GRAVITY, GROUNDED, HIT,
    NORMALS, NUMBERS, OBSTACLE, POS, RAIL, RIGHT, SIZE_ENV, SPECIAL_N, STAGED_F,
    STAGED_T, SV, UP, VEL,
)
from k_live import (
    EXTRA_RAYS as _EXTRA_RAYS,
    LIVE_BLOCK as _LIVE_BLOCK,
    MAIN_RAYS as _MAIN_RAYS,
    MAX_OBB_CELLS as _MAX_OBB_CELLS,
    OBB_HITS as _OBB_HITS,
    TOTAL_RAYS as _TOTAL_RAYS,
    build_payload_kernel,
    gen_main_kernel,
    gen_recovery_kernel,
    gen_special_probe_kernel,
    gen_special_samples_kernel,
    live_collision_kernel,
    live_drag_integrate_kernel,
    live_longitudinal_kernel,
    live_orientation_kernel,
    live_post_gauge_kernel,
    live_post_pre_kernel,
    live_pre_gauge_kernel,
    live_pre_kernel,
    live_shock_kernel,
    live_steering_kernel,
    live_suspension_air_kernel,
    live_timer_kernel,
    pack_live_env_kernel,
    query_obb_kernel,
    query_rays_kernel,
    resolve_special_basis_kernel,
)
from k_fused_substep import (
    FlatSnapshotTable,
    fused_substep_stage1_kernel,
    fused_substep_stage2_kernel,
)
from physref import f
from road_factor import from_tag as road_factor_from_tag, parse_road_consumer
from run_frame import SURFACE_CODES, SURFACE_NAMES, Device

# Record tris_path on Scene instances so LiveDevice loads exact float32 b/c
# vertices (avoiding 1-ULP (a + (b - a)) drift near origin) without modifying
# live_queries.py.
if not getattr(Scene, "_obb_patched", False):
    _orig_scene_init = Scene.__init__

    def _patched_scene_init(self, tris_path: str, cells_path: str, device="cuda"):
        _orig_scene_init(self, tris_path, cells_path, device=device)
        self._tris_path = tris_path

    Scene.__init__ = _patched_scene_init
    Scene._obb_patched = True

WIDTH_INSET = f(0.8)
ORIGIN_LIFT = f(0.5)
MAIN_RAYS = int(_MAIN_RAYS)
EXTRA_RAYS = int(_EXTRA_RAYS)
TOTAL_RAYS = int(_TOTAL_RAYS)
OBB_HITS = int(_OBB_HITS)
MAX_OBB_CELLS = int(_MAX_OBB_CELLS)
LIVE_BLOCK = int(_LIVE_BLOCK)
REC_RAYS = 4
SPEC_RAYS = 50


def _f(array):
    return np.asarray(array, dtype=np.float32)


def _js_triangle_normals(a: np.ndarray, b: np.ndarray, c: np.ndarray,
                         col9_ny: np.ndarray | None = None) -> np.ndarray:
    """Exact vectorised replica of JS track-road-extraction.ts triangleNormal + collisionPoint."""
    if a.shape[0] == 0:
        return np.zeros((0, 3), dtype=np.float32)
    am0, am1, am2 = a[:, 0], -a[:, 2], a[:, 1]
    bm0, bm1, bm2 = b[:, 0], -b[:, 2], b[:, 1]
    cm0, cm1, cm2 = c[:, 0], -c[:, 2], c[:, 1]
    ab0 = (bm0 - am0).astype(np.float32)
    ab1 = (bm1 - am1).astype(np.float32)
    ab2 = (bm2 - am2).astype(np.float32)
    ac0 = (cm0 - am0).astype(np.float32)
    ac1 = (cm1 - am1).astype(np.float32)
    ac2 = (cm2 - am2).astype(np.float32)
    nm0 = ((ab1 * ac2).astype(np.float32) - (ab2 * ac1).astype(np.float32)).astype(np.float32)
    nm1 = ((ab2 * ac0).astype(np.float32) - (ab0 * ac2).astype(np.float32)).astype(np.float32)
    nm2 = ((ab0 * ac1).astype(np.float32) - (ab1 * ac0).astype(np.float32)).astype(np.float32)
    sq01 = ((nm0 * nm0).astype(np.float32) + (nm1 * nm1).astype(np.float32)).astype(np.float32)
    sq = (sq01 + (nm2 * nm2).astype(np.float32)).astype(np.float32)
    length = np.sqrt(sq.astype(np.float64)).astype(np.float32)
    nz_mask = length != 0.0
    safe_len = np.where(nz_mask, length, np.float32(1.0))
    um0 = np.where(nz_mask, (nm0 / safe_len).astype(np.float32), np.float32(1.0))
    um1 = np.where(nz_mask, (nm1 / safe_len).astype(np.float32), np.float32(1.0))
    um2 = np.where(nz_mask, (nm2 / safe_len).astype(np.float32), np.float32(1.0))
    normals = np.stack([um0, um2, -um1], axis=1).astype(np.float32)
    if col9_ny is not None and col9_ny.shape[0] == normals.shape[0]:
        flip = (col9_ny * normals[:, 1]) < 0.0
        if np.any(flip):
            normals[flip] = -normals[flip]
    return normals


def _ensure_scene_obb(scene: Scene, tris_path: str | None = None) -> None:
    if getattr(scene, "_obb_ready", False):
        return
    dev = scene.dev
    pad3 = lambda v: np.vstack([v, np.zeros((1, 3), np.float32)])
    default_aux = np.tile(np.array([[0.0, 1.0, 0.0]], dtype=np.float32), (scene.count, 1))
    aux_arr = default_aux
    raw_tris = getattr(scene, "_raw_tris", None)
    path = tris_path or getattr(scene, "_tris_path", None)
    if raw_tris is not None or (path and os.path.isfile(path)):
        tris = raw_tris if raw_tris is not None else json.load(open(path, encoding="utf-8"))["triangles"]
        a = np.array([t[:3] for t in tris], dtype=np.float32).reshape(-1, 3)
        b = np.array([t[3:6] for t in tris], dtype=np.float32).reshape(-1, 3)
        c = np.array([t[6:9] for t in tris], dtype=np.float32).reshape(-1, 3)
        if tris and len(tris[0]) >= 15:
            aux_arr = np.array(
                [t[12:15] if len(t) >= 15 else (0.0, 1.0, 0.0) for t in tris],
                dtype=np.float32,
            ).reshape(-1, 3)
        t9 = (np.array([t[9] for t in tris], dtype=np.float32)
              if tris and len(tris[0]) > 9 else None)
        normals = _js_triangle_normals(a, b, c, t9)
        miny = np.minimum(np.minimum(a[:, 1], b[:, 1]), c[:, 1]).astype(np.float32)
        maxy = np.maximum(np.maximum(a[:, 1], b[:, 1]), c[:, 1]).astype(np.float32)
        scene.t_b = torch.tensor(pad3(b), device=dev, dtype=torch.float32)
        scene.t_c = torch.tensor(pad3(c), device=dev, dtype=torch.float32)
        scene.t_miny = torch.tensor(
            np.append(miny, np.float32(1e30)), device=dev, dtype=torch.float32)
        scene.t_maxy = torch.tensor(
            np.append(maxy, np.float32(-1e30)), device=dev, dtype=torch.float32)
    else:
        tb = (scene.t_a + scene.t_ab).to(torch.float32)
        tc = (scene.t_a + scene.t_ac).to(torch.float32)
        a = scene.t_a[:-1].detach().cpu().numpy()
        b = tb[:-1].detach().cpu().numpy()
        c = tc[:-1].detach().cpu().numpy()
        normals = _js_triangle_normals(a, b, c)
        miny = torch.minimum(torch.minimum(scene.t_a[:, 1], tb[:, 1]), tc[:, 1]).clone()
        maxy = torch.maximum(torch.maximum(scene.t_a[:, 1], tb[:, 1]), tc[:, 1]).clone()
        miny[-1] = 1e30
        maxy[-1] = -1e30
        scene.t_b = tb
        scene.t_c = tc
        scene.t_miny = miny
        scene.t_maxy = maxy
    scene.normal = normals
    scene.normal_y = np.abs(normals[:, 1]).astype(np.float32)
    scene.t_normal = torch.tensor(pad3(normals), device=dev, dtype=torch.float32)
    scene.t_ny = torch.tensor(
        np.append(scene.normal_y, np.float32(0.0)), device=dev, dtype=torch.float32)
    scene.t_rail = torch.tensor(
        np.append(scene.rail_flag, np.int32(0)), device=dev, dtype=torch.int32)
    pad_aux = np.vstack([aux_arr, np.array([[0.0, 1.0, 0.0]], dtype=np.float32)])
    scene.t_aux = torch.tensor(pad_aux, device=dev, dtype=torch.float32)

    # Pre-parse road-consumers.ts surface tags (BH, MZ, BS, JM, DJ)
    rc_map: dict[tuple[int, tuple[float, float, float, float]], int] = {}
    rc_kinds = [0]
    rc_params = [(0.0, 0.0, 0.0, 0.0)]
    rc_ids = np.zeros(scene.count + 1, dtype=np.int32)
    for ti, tag in enumerate(scene.surface):
        if not tag:
            continue
        kind, params = parse_road_consumer(tag)
        if kind == 0:
            continue
        key = (kind, params)
        cid = rc_map.get(key)
        if cid is None:
            cid = len(rc_kinds)
            rc_map[key] = cid
            rc_kinds.append(kind)
            rc_params.append(params)
        rc_ids[ti] = cid
    scene.has_consumers = len(rc_kinds) > 1
    scene.t_rc_id = torch.tensor(rc_ids, device=dev, dtype=torch.int32)
    scene.t_rc_kind = torch.tensor(np.asarray(rc_kinds, dtype=np.int32), device=dev, dtype=torch.int32)
    scene.t_rc_params = torch.tensor(np.asarray(rc_params, dtype=np.float32), device=dev, dtype=torch.float32)
    scene._obb_ready = True


def _wheel_rays(pos, right, fwd, up, tuning, shape):
    envs = pos.shape[0]
    raw_w = f(shape["rawHalfWidth"])
    raw_l = f(shape["rawHalfLength"])
    wheel_position = f(tuning["wheelPosition"])
    unscaled = (shape["scaleX"] == 1 and shape["scaleY"] == 1
                and shape["rawHeight"] == 1)
    if not unscaled:
        wheel_position = f(wheel_position * f(shape["scaleY"]))
    side = _f(_f(right * raw_w) * wheel_position)
    forward = _f(_f(fwd * raw_l) * wheel_position)
    lift = _f(up * WHEEL_HEIGHT)
    origin = _f(pos + lift)
    signs = ((1, 1), (-1, 1), (1, -1), (-1, -1))
    out_o = np.empty((envs, 4, 3), np.float32)
    for i, (side_sign, forward_sign) in enumerate(signs):
        point = _f(origin + _f(side * side_sign))
        point = _f(point + _f(forward * forward_sign))
        out_o[:, i] = point
    out_m = np.broadcast_to(_f(up * f(-2 * WHEEL_HEIGHT)),
                            (envs, 4, 3)).copy()
    return out_o, out_m


def _special_probe(pos, right, fwd, up, shape):
    raw_l = f(shape["rawHalfLength"])
    half_up = _f(up * BODY_HALF_HEIGHT)
    tmp = _f(_f(fwd * raw_l) * RAY_WIDTH)
    origin = _f(_f(pos + tmp) + half_up)
    mr_move = _f(half_up * f(-2))
    hw_move = _f(half_up * f(-10))
    return origin, mr_move, hw_move


def _special_samples(pos, right, fwd, up, shape, ray_length, count):
    envs = pos.shape[0]
    half_up = _f(up * BODY_HALF_HEIGHT)
    half_width = _f(_f(right * f(shape["rawHalfWidth"])) * RAY_WIDTH)
    half_length = _f(_f(fwd * f(shape["rawHalfLength"])) * RAY_WIDTH)
    center = _f(pos + half_up)
    move = _f(half_up * ray_length)
    out = np.empty((envs, 25, 3), np.float32)
    increment = f(f(2) / f(count - 1))
    for sample in range(25):
        along = f(increment * f(sample))
        forward_weight = f(f(along * f(-1)) + f(1))
        side_weight = f(along - f(1)) if sample % 2 == 0 else forward_weight
        point = _f(center + _f(half_length * forward_weight))
        point = _f(point + _f(half_width * side_weight))
        out[:, sample] = point
    out_m = np.broadcast_to(move, (envs, 25, 3)).copy()
    return out, out_m


def _recovery_rays(pos, right, fwd, up, shape, unhit):
    envs = pos.shape[0]
    raw_w = f(shape["rawHalfWidth"])
    raw_l = f(shape["rawHalfLength"])
    signs = ((1, 1), (-1, 1), (1, -1), (-1, -1))
    out_o = np.empty((envs, 4, 3), np.float32)
    for wheel, (side_sign, forward_sign) in enumerate(signs):
        origin = pos.copy()
        offset = _f(_f(right * raw_w) * side_sign)
        offset = _f(offset * WIDTH_INSET)
        origin = _f(origin + offset)
        offset = _f(_f(fwd * raw_l) * forward_sign)
        offset = _f(offset * WIDTH_INSET)
        origin = _f(origin + offset)
        origin = _f(origin + _f(up * ORIGIN_LIFT))
        origin[:, 1] = _f(origin[:, 1] + f(1))
        out_o[:, wheel] = origin
    out_m = np.broadcast_to(np.array((0.0, -2.0, -0.0), np.float32),
                            (envs, 4, 3)).copy()
    return out_o, out_m


class LiveMaps:
    """Vectorised hit decoding for ``Scene.rays`` results."""

    def __init__(self, scene: Scene):
        self.scene = scene

    def query(self, origin, move, walls):
        scene = self.scene
        origin = _f(origin).reshape(-1, 3)
        move = _f(move).reshape(-1, 3)
        walls = np.asarray(walls, np.int32).reshape(-1)
        _, _, fraction, index = scene.rays(origin, move, walls)
        hit = np.isfinite(fraction) & (index < scene.count)
        point = _f(origin + _f(move * fraction[:, None]))
        normal = np.zeros((origin.shape[0], 3), np.float32)
        normal[hit] = scene.normal[index[hit]]
        surface = np.full(origin.shape[0], 9, np.int32)
        surface[hit] = scene.code[index[hit]]
        rail = np.zeros(origin.shape[0], np.int32)
        factor = np.ones(origin.shape[0], np.float32)
        rail[hit] = scene.rail_flag[index[hit]]
        factor[hit] = scene.factor[index[hit]]
        return {
            "valid": hit, "point": point, "normal": normal,
            "surface": surface, "rail": rail, "factor": factor,
        }


class LiveDevice(Device):
    def __init__(self, trace, scene: Scene, envs: int, *, tris_path: str | None = None,
                 physics_version: int | None = None):
        if isinstance(trace, (str, os.PathLike)):
            trace_path = str(trace)
            trace = json.load(open(trace_path, encoding="utf-8"))
            trace["__path__"] = trace_path
        elif isinstance(trace, dict) and not trace.get("__path__"):
            tmp_init = os.path.join(
                tempfile.gettempdir(), f"kartsim_live_init_{os.getpid()}.json")
            with open(tmp_init, "w", encoding="utf-8") as fh:
                json.dump({k: trace[k] for k in trace if k not in ("frames", "substeps")}
                          | {"frames": [], "substeps": trace.get("substeps", [])[:1]}, fh)
            trace = dict(trace)
            trace["__path__"] = tmp_init

        _ensure_scene_obb(scene, tris_path=tris_path)
        super().__init__({**trace, "frames": []}, 0, envs)
        self.trace = trace
        self.physics_version = trace.get("physicsVersion", 1) if physics_version is None else physics_version
        if isinstance(self.physics_version, bool) or self.physics_version not in (1, 2):
            raise ValueError(f"Invalid physicsVersion {self.physics_version!r}")
        self.ends = [fr for fr in trace.get("frames", []) if fr.get("kind") == "end"]
        first_b = self.subs[0]["before"]["body"]
        p64 = np.array([float(first_b["position"][k]) for k in "xyz"], dtype=np.float64)
        v64 = np.array([float(first_b["linearVelocity"][k]) for k in "xyz"], dtype=np.float64)
        p32 = p64.astype(np.float32)
        v32 = v64.astype(np.float32)
        self.s["pos_lo"] = (
            torch.tensor(p64 - p32.astype(np.float64), device=self.dev, dtype=torch.float64)
            .reshape(1, 3).expand(envs, 3).contiguous()
        )
        self.s["vel_lo"] = (
            torch.tensor(v64 - v32.astype(np.float64), device=self.dev, dtype=torch.float64)
            .reshape(1, 3).expand(envs, 3).contiguous()
        )
        if "dualBoostAuto" in trace:
            self.vehicle.dual_boost_auto = bool(trace["dualBoostAuto"])
        if "dualBoostAutoArm" in trace:
            self.vehicle.dual_boost_auto_arm = bool(trace["dualBoostAutoArm"])
        self.team_booster = bool(trace.get("teamBooster", getattr(self.vehicle, "team_booster", False)))
        srm = trace.get("speedRaceMode", getattr(self.vehicle, "speed_race_mode", None))
        self.grip_mode = bool(isinstance(srm, dict) and srm.get("kind") == "grip")
        self.s["rc_id"] = torch.zeros(envs, device=self.dev, dtype=torch.int32)

        # Free trace-staging allocations from Device.__init__ that LiveDevice
        # replaces with 1-row per-env live buffers.
        self.full = {}
        for key in list(self.stage.keys()):
            if key not in ("seconds", "fwd_in", "rev_in", "raw_steer", "inverted"):
                del self.stage[key]

        self.live_scene = scene
        self.live = LiveMaps(scene)
        self.K = OBB_HITS
        self.graph = None
        self.dt = f(torch.tensor(0.002, dtype=torch.float32).item())
        self.seconds.fill_(self.dt)
        self.timings = {"pose": 0.0, "query": 0.0, "stage": 0.0, "replay": 0.0}
        spec = [
            ("mr_match", (1,), np.int32),
            ("hw_match", (1,), np.int32),
            ("mr_valid", (25,), np.int32),
            ("mr_norm", (25, 3), np.float32),
            ("hw_valid", (25,), np.int32),
            ("hw_norm", (25, 3), np.float32),
            ("w_valid", (4,), np.int32),
            ("w_point", (4, 3), np.float32),
            ("w_normal", (4, 3), np.float32),
            ("w_surface", (4,), np.int32),
            ("w_road_factor", (4,), np.float32),
            ("w_rail", (4,), np.int32),
            ("w_obs", (4,), np.int32),
            ("w_aux", (4, 3), np.float32),
            ("w_sv", (4, 3), np.float32),
            ("w_rc", (4,), np.int32),
            ("obb_valid", (OBB_HITS,), np.int32),
            ("obb_norm", (OBB_HITS, 3), np.float32),
            ("rec_valid", (4,), np.int32),
            ("rec_hit", (4,), np.int32),
        ]
        int_fields = [x for x in spec if x[2] == np.int32]
        float_fields = [x for x in spec if x[2] == np.float32]
        self._ipos, self._fpos = {}, {}
        int_total = float_total = 0
        for name, shape, _dtype in int_fields:
            self._ipos[name] = (int_total, shape)
            int_total += int(np.prod(shape)) * envs
        for name, shape, _dtype in float_fields:
            self._fpos[name] = (float_total, shape)
            float_total += int(np.prod(shape)) * envs
        self.payload_i = torch.zeros(int_total, device=self.dev, dtype=torch.int32)
        self.payload_f = torch.zeros(float_total, device=self.dev, dtype=torch.float32)
        self.flat_i = np.zeros(int_total, np.int32)
        self.flat_f = np.zeros(float_total, np.float32)
        self._iv, self._fv = {}, {}
        for name, (offset, shape) in self._ipos.items():
            size = int(np.prod(shape)) * envs
            setattr(self, "t_" + name,
                    self.payload_i[offset:offset + size].view(envs, *shape))
            self._iv[name] = self.flat_i[offset:offset + size].reshape(envs, *shape)
        for name, (offset, shape) in self._fpos.items():
            size = int(np.prod(shape)) * envs
            setattr(self, "t_" + name,
                    self.payload_f[offset:offset + size].view(envs, *shape))
            self._fv[name] = self.flat_f[offset:offset + size].reshape(envs, *shape)

        def cuda(shape, dtype=torch.float32):
            return torch.zeros(shape, device=self.dev, dtype=dtype)

        self.main_o = cuda((envs * MAIN_RAYS, 3))
        self.main_m = cuda((envs * MAIN_RAYS, 3))
        self.main_walls = cuda((envs * MAIN_RAYS,), torch.int32)
        self.main_ncells = cuda((envs * MAIN_RAYS,), torch.int32)
        self.main_frac = cuda((envs * MAIN_RAYS,))
        self.main_idx = cuda((envs * MAIN_RAYS,), torch.int32)

        self.rec_o = cuda((envs * REC_RAYS, 3))
        self.rec_m = cuda((envs * REC_RAYS, 3))
        self.rec_walls = cuda((envs * REC_RAYS,), torch.int32)
        self.rec_ncells = cuda((envs * REC_RAYS,), torch.int32)
        self.rec_frac = cuda((envs * REC_RAYS,))
        self.rec_idx = cuda((envs * REC_RAYS,), torch.int32)

        self.has_special = bool(np.any((scene.code == 1) | (scene.code == 2)))
        self.has_consumers = bool(getattr(scene, "has_consumers", False))
        self.spec_stride = SPEC_RAYS if self.has_special else 1
        if self.has_special:
            self.spec_o = cuda((envs * SPEC_RAYS, 3))
            self.spec_m = cuda((envs * SPEC_RAYS, 3))
            self.spec_walls = cuda((envs * SPEC_RAYS,), torch.int32)
            self.spec_ncells = cuda((envs * SPEC_RAYS,), torch.int32)
            self.spec_frac = cuda((envs * SPEC_RAYS,))
            self.spec_idx = cuda((envs * SPEC_RAYS,), torch.int32)
            self.eff_right = cuda((envs, 3))
            self.eff_fwd = cuda((envs, 3))
            self.eff_up = cuda((envs, 3))
            self.spec_contact = cuda((envs,), torch.int32)
        else:
            self.spec_frac = cuda((envs,))
            self.spec_idx = cuda((envs,), torch.int32)
            self.spec_contact = cuda((1,), torch.int32)

        self.obb_idx = torch.full((envs, OBB_HITS), -1, device=self.dev, dtype=torch.int32)
        raw_h = float(self.shape["rawHeight"])
        raw_hw = float(self.shape["rawHalfWidth"])
        raw_hl = float(self.shape["rawHalfLength"])
        sx = float(self.shape["scaleX"])
        sy = float(self.shape["scaleY"])
        voff = f(f(0.4) * raw_h) if raw_h > 1.0 else f(raw_h)
        hx = f(raw_hw * sx)
        hy = f(raw_hl * sy)
        hz = f(f(0.699999988079071) * voff)
        self.obb_voff = torch.tensor([voff], device=self.dev, dtype=torch.float32)
        self.obb_hx = torch.tensor([hx], device=self.dev, dtype=torch.float32)
        self.obb_hy = torch.tensor([hy], device=self.dev, dtype=torch.float32)
        self.obb_hz = torch.tensor([hz], device=self.dev, dtype=torch.float32)

        self.item_mode_t = torch.full(
            (envs,), 1 if self.vehicle.item_mode else 0,
            device=self.dev, dtype=torch.int32)
        self.overflow = cuda((1,), torch.int32)
        self.pack_env = torch.empty((envs, SIZE_ENV), device=self.dev,
                                    dtype=torch.float32)
        self.pack_env_host = torch.empty((envs, SIZE_ENV), dtype=torch.float32,
                                         pin_memory=True)
        self.pack_env_np = self.pack_env_host.numpy()
        if scene.cell_max > 512:
            raise SystemExit(
                f"live GPU grid cell holds {scene.cell_max} triangles; "
                "the Triton query kernels support at most 512 per cell")
        self.KMAX = max(1, scene.cell_max)
        self.MAX_CELLS = 8
        self.MAX_OBB_CELLS = MAX_OBB_CELLS

        # V16.0 Fused 2ms Substep Mega-Kernels (default ON; set KART_FUSED_SUBSTEP=0 for unfused fallback)
        self.use_fused_substep = (
            str(os.environ.get("KART_FUSED_SUBSTEP", "1")).strip().lower()
            not in ("0", "false", "no", "off")
        )
        const_items = [
            *self.long_consts,
            *self.steer_consts,
            self.spring, self.posd, self.negd,
            self.shape_c["half_w"], self.shape_c["half_l"],
            self.mass, self.air,
            self.charge_boost_speed, self.auto_charge_low_speed,
            self.inst_accel_gauge_length, self.charge_inst_by_grip,
            self.charge_inst_by_boost, self.charge_inst_by_boost_added,
            self.drift_gauge_factor, self.charge_boost_speed_added,
            self.wall_coll_cooldown, self.drift_gauge_reset,
            self.drift_gauge_preserve, self.wall_coll_min_vel,
            self.inst_accel_cooldown, self.inst_accel_min_vel,
        ]
        self.substep_consts = torch.stack(
            [c[0].to(device=self.dev, dtype=torch.float32) for c in const_items]
        ).contiguous()
        self._dummy_i32 = cuda((1,), torch.int32)
        self._dummy_f32 = cuda((1,), torch.float32)

    # ------------------------------------------------------------------
    def _pose(self):
        s = self.s
        pack = torch.cat([s["pos"], s["right"], s["forward"], s["up"]], dim=1)
        return pack.detach().cpu().numpy().reshape(self.envs, 4, 3)

    def _stage_int(self, name, values):
        np.copyto(self._iv[name], np.asarray(values, dtype=np.int32))

    def _stage_float(self, name, values):
        np.copyto(self._fv[name], np.asarray(values, dtype=np.float32))

    def _query(self, origin, move, walls, ncells, frac, idx, count):
        blocks = triton.cdiv(count, LIVE_BLOCK) if count else 0
        if not blocks:
            return
        query_rays_kernel[(blocks,)](
            origin, move, walls, ncells,
            self.live_scene.t_a, self.live_scene.t_ab, self.live_scene.t_ac,
            self.live_scene.t_ny,
            self.live_scene.grid_off, self.live_scene.grid_items,
            frac, idx, self.overflow, count,
            self.live_scene.gx0, self.live_scene.gy0,
            self.live_scene.gw, self.live_scene.gh,
            K=self.KMAX, MAX_CELLS=self.MAX_CELLS,
            NTRI=self.live_scene.count, BLOCK=LIVE_BLOCK, PHYSICS_VERSION=self.physics_version,
        )

    def _query_obb(self, pos, pos_lo, right, fwd, up, env_active=None):
        n = self.envs
        blocks = triton.cdiv(n, LIVE_BLOCK)
        has_act = env_active is not None
        query_obb_kernel[(blocks,)](
            pos, pos_lo, right, fwd, up,
            self.obb_voff, self.obb_hx, self.obb_hy, self.obb_hz,
            self.live_scene.t_a, self.live_scene.t_b, self.live_scene.t_c,
            self.live_scene.t_miny, self.live_scene.t_maxy, self.live_scene.t_normal,
            self.live_scene.grid_off, self.live_scene.grid_items,
            self.t_obb_valid, self.t_obb_norm, self.obb_idx, self.overflow,
            n,
            self.live_scene.gx0, self.live_scene.gy0,
            self.live_scene.gw, self.live_scene.gh,
            K=self.KMAX, MAX_CELLS=self.MAX_OBB_CELLS, MAX_HITS=OBB_HITS,
            NTRI=self.live_scene.count, BLOCK=LIVE_BLOCK,
            env_active_ptr=env_active if has_act else self._dummy_i32, HAS_ACTIVE=has_act,
        )

    def sync_to_host(self):
        s = self.s
        pack_live_env_kernel[(self.envs,)](
            s["pos"], s["vel"], s["ang"], s["right"], s["forward"], s["up"],
            s["normals"], s["comp"], s["delta"], s["hit"],
            s["avg_n"], s["sv"], s["aux"], s["grounded"], s["obstacle"],
            s["rail"], s["surface"], self.n_pack, self.f_pack,
            s["gravity"], s["special_n"], s["staged_f"], s["staged_t"],
            s["extra"], self.overflow, self.pack_env, self.envs, BLOCK=256,
        )
        self.pack_env_host.copy_(self.pack_env, non_blocking=True)
        torch.cuda.current_stream().synchronize()
        p = self.pack_env_host.numpy()
        self.pack_env_np = p
        h = self.host
        np.copyto(h["num"], p[:, 55:145])
        h["num"][p[:, 55 + 16] == 4294967296.0, 16] = 4294967295.0
        np.copyto(h["flg"], p[:, 145:179], casting="unsafe")
        np.copyto(h["pos"], p[:, 0:3])
        np.copyto(h["vel"], p[:, 3:6])
        np.copyto(h["ang"], p[:, 6:9])
        np.copyto(h["fwd"], p[:, 12:15])
        np.copyto(h["up"], p[:, 15:18])
        np.copyto(h["gravity"], p[:, 179:182])
        np.copyto(h["special"], p[:, 182:185])
        np.copyto(h["grounded"], p[:, 51] > 0)
        np.copyto(h["surface"], p[:, 54].astype(np.int32))
        if float(p[0, 194]) > 0:
            raise RuntimeError(
                "GPU live ray/OBB kernel overflow: cell span, cell occupancy, "
                "or OBB hit count exceeds the compiled window")
        return h

    def snapshot_packed(self, env: int = 0, *, sync: bool = True) -> dict:
        if sync:
            self.sync_to_host()
        v = self.pack_env_np[env].tolist()
        xyz = lambda o: dict(zip("xyz", v[o:o + 3]))
        surf_name = SURFACE_NAMES.get(int(v[54]))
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
            "roadAttrs": {"surface": surf_name} if surf_name is not None else {},
            "rail": bool(v[RAIL]),
        }
        numbers = {str(i): v[NUMBERS + i] for i in range(90)}
        if numbers["16"] == 4294967296.0:
            numbers["16"] = 4294967295.0
        runtime = {
            "numbers": numbers,
            "flags": {str(i): int(v[FLAGS + i]) for i in range(34)},
            "gravity": xyz(GRAVITY),
            "specialNormal": xyz(SPECIAL_N),
            "stagedExternalForce": xyz(STAGED_F),
            "stagedExternalTorque": xyz(STAGED_T),
            "integrationExtraForce": xyz(EXTRA),
            "visualScaleA": {"x": 1.0, "y": 1.0, "z": 1.0},
            "suspensionSpring": float(self.spring[0].item()),
            "suspensionPositiveDamping": float(self.posd[0].item()),
            "suspensionNegativeDamping": float(self.negd[0].item()),
        }
        return {"body": body, "wheels": wheels, "runtime": runtime, "state": {}}

    def prepare_substep(self, env_active: torch.Tensor | None = None):
        """Build live rays/OBB queries + payload for one 2 ms substep.

        ``env_active`` (optional ``(envs,)`` int32, V19.3 ``active_mask`` early exit): when given and
        the fused substep path is ON, inactive envs emit no wheel/special rays, skip OBB queries,
        and never touch their payload / persistent ``grounded`` state (whole blocks exit early).
        Ignored on the unfused ``KART_FUSED_SUBSTEP=0`` fallback (callers snapshot/restore instead).
        """
        started = time.perf_counter()
        n = self.envs
        grid = (triton.cdiv(n, LIVE_BLOCK),)
        shape = self.shape_c
        s = self.s
        has_act = bool(env_active is not None and self.use_fused_substep)
        act_ptr = env_active if has_act else self._dummy_i32

        if self.has_special:
            gen_special_probe_kernel[grid](
                s["pos"], s["pos_lo"], s["forward"], s["up"],
                self.main_o, self.main_m, self.main_walls, self.main_ncells,
                shape["half_l"], n, BLOCK=LIVE_BLOCK,
                env_active_ptr=act_ptr, HAS_ACTIVE=has_act,
            )
            self._query(self.main_o, self.main_m, self.main_walls, self.main_ncells,
                        self.main_frac, self.main_idx, n * MAIN_RAYS)
            gen_special_samples_kernel[grid](
                s["pos"], s["pos_lo"], s["right"], s["forward"], s["up"], s["n"][57],
                self.main_frac, self.main_idx, self.live_scene.t_surface,
                self.spec_o, self.spec_m, self.spec_walls, self.spec_ncells,
                shape["half_w"], shape["half_l"], n,
                STRIDE=SPEC_RAYS, BLOCK=LIVE_BLOCK,
            )
            self._query(self.spec_o, self.spec_m, self.spec_walls, self.spec_ncells,
                        self.spec_frac, self.spec_idx, n * SPEC_RAYS)
            resolve_special_basis_kernel[grid](
                s["right"], s["forward"], s["up"], s["n"][57],
                self.main_frac, self.main_idx, self.spec_frac, self.spec_idx,
                self.live_scene.t_surface, self.live_scene.t_normal,
                self.eff_right, self.eff_fwd, self.eff_up, self.spec_contact,
                n, STRIDE=SPEC_RAYS, BLOCK=LIVE_BLOCK,
            )
            q_right, q_fwd, q_up = self.eff_right, self.eff_fwd, self.eff_up
        else:
            q_right, q_fwd, q_up = s["right"], s["forward"], s["up"]

        gen_main_kernel[grid](
            s["pos"], s["pos_lo"], q_right, q_fwd, q_up, self.spec_contact,
            self.main_o, self.main_m, self.main_walls, self.main_ncells,
            shape["half_w"], shape["half_l"], shape["raw_h"],
            shape["sx"], shape["sy"], self.wheel_pos,
            n, HAS_SPECIAL=self.has_special, BLOCK=LIVE_BLOCK,
            env_active_ptr=act_ptr, HAS_ACTIVE=has_act,
        )
        self._query(self.main_o, self.main_m, self.main_walls, self.main_ncells,
                    self.main_frac, self.main_idx, n * MAIN_RAYS)
        self.timings["pose"] += time.perf_counter() - started

        query_at = time.perf_counter()
        gen_recovery_kernel[grid](
            s["pos"], s["pos_lo"], q_right, q_fwd, q_up,
            self.main_frac, self.main_idx,
            self.rec_o, self.rec_m, self.rec_walls, self.rec_ncells,
            shape["half_w"], shape["half_l"], n,
            REC_STRIDE=REC_RAYS, BLOCK=LIVE_BLOCK,
        )
        self._query(self.rec_o, self.rec_m, self.rec_walls, self.rec_ncells,
                    self.rec_frac, self.rec_idx, n * REC_RAYS)
        self._query_obb(s["pos"], s["pos_lo"], q_right, q_fwd, q_up, env_active=act_ptr if has_act else None)
        self.timings["query"] += time.perf_counter() - query_at

        stage_at = time.perf_counter()
        build_payload_kernel[grid](
            self.main_o, self.main_m, self.main_frac, self.main_idx,
            self.spec_frac, self.spec_idx, self.rec_frac, self.rec_idx,
            self.live_scene.t_normal, self.live_scene.t_surface,
            self.live_scene.t_factor, self.live_scene.t_rail,
            self.live_scene.t_aux, self.live_scene.t_rc_id,
            s["n"][57],
            self.t_mr_match, self.t_hw_match,
            self.t_mr_valid, self.t_mr_norm, self.t_hw_valid, self.t_hw_norm,
            self.t_w_valid, self.t_w_point, self.t_w_normal,
            self.t_w_surface, self.t_w_road_factor,
            self.t_w_rail, self.t_w_obs, self.t_w_aux, self.t_w_sv, self.t_w_rc,
            self.t_rec_valid, self.t_rec_hit, s["grounded"],
            n, STRIDE=self.spec_stride, REC_STRIDE=REC_RAYS,
            HAS_SPECIAL=self.has_special, HAS_CONSUMERS=self.has_consumers, BLOCK=LIVE_BLOCK,
            env_active_ptr=act_ptr, HAS_ACTIVE=has_act,
        )
        self.timings["stage"] += time.perf_counter() - stage_at

    def substep(
        self,
        k: int = 0,
        *,
        act_active: torch.Tensor | None = None,
        drift_time: torch.Tensor | None = None,
        drift_dir: torch.Tensor | None = None,
        env_active: torch.Tensor | None = None,
    ) -> bool:
        """Multi-block physics substep scaling to 8,192+ envs with zero temp allocs.

        Returns ``True`` if ``drift_time``/``drift_dir`` were already updated inside
        the fused Stage-2 mega-kernel (when passed and ``use_fused_substep`` is ON).
        ``env_active`` (V19.3 ``active_mask``): fused Stage-1/Stage-2 skip inactive envs
        (block-level early exit when a whole block is inactive). Ignored when unfused.
        """
        s = self.s
        e = self.envs
        sl = slice(k * e, (k + 1) * e)
        grid = (triton.cdiv(e, LIVE_BLOCK),)

        if self.use_fused_substep:
            has_act = env_active is not None
            act_ptr = env_active if has_act else self._dummy_i32
            stride_env = self.n_pack.stride(0)
            fused_substep_stage1_kernel[grid](
                s["pos"], s["pos_lo"], s["right"], s["forward"], s["up"],
                s["vel"], s["vel_lo"], s["ang"],
                s["staged_f"], s["staged_t"], s["force"], s["torque"], s["extra"],
                s["gravity"], s["special_n"],
                s["hit"], s["normals"], s["comp"], s["delta"],
                s["avg_n"], s["sv"], s["aux"],
                s["grounded"], s["obstacle"], s["surface"], s["road_factor"],
                s["rail"], s["rail_id"], s["rc_id"],
                self.n_pack, self.f_pack, stride_env,
                self.now_i, self.moto_i,
                self.seconds[sl], self.fwd_in[sl], self.rev_in[sl],
                self.raw_steer[sl], self.inverted[sl],
                self.visual_mode, self.mode0,
                self.substep_consts,
                self.t_mr_match[sl], self.t_hw_match[sl],
                self.t_mr_valid[sl], self.t_mr_norm[sl],
                self.t_hw_valid[sl], self.t_hw_norm[sl],
                self.t_w_valid[sl], self.t_w_point[sl], self.t_w_normal[sl],
                self.t_w_surface[sl], self.t_w_road_factor[sl],
                self.t_w_rail[sl], self.t_w_obs[sl], self.t_w_aux[sl],
                self.t_w_sv[sl], self.t_w_rc[sl],
                self.live_scene.t_rc_kind, self.live_scene.t_rc_params,
                e,
                HAS_SPECIAL=self.has_special,
                HAS_CONSUMERS=self.has_consumers,
                TEAM_BOOSTER=self.team_booster,
                GRIP_MODE=self.grip_mode,
                BLOCK=LIVE_BLOCK,
                env_active_ptr=act_ptr,
                HAS_ACTIVE=has_act,
            )
            with_dt = (act_active is not None and drift_time is not None and drift_dir is not None)
            fused_substep_stage2_kernel[grid](
                s["pos"], s["pos_lo"], s["vel"], s["ang"],
                s["right"], s["forward"], s["up"], s["sv"], s["avg_n"],
                s["grounded"], s["hit"], s["surface"],
                self.n_pack, self.f_pack, stride_env,
                self.seconds[sl], self.fwd_in[sl], self.raw_steer[sl], self.inverted[sl],
                self.visual_mode, self.mode0, self.item_mode_t,
                self.substep_consts,
                self.t_obb_valid[sl], self.t_obb_norm[sl],
                self.t_rec_valid[sl], self.t_rec_hit[sl],
                act_active if with_dt else self._dummy_i32,
                drift_time if with_dt else self._dummy_f32,
                drift_dir if with_dt else self._dummy_i32,
                e,
                K=self.K,
                GRIP_MODE=self.grip_mode,
                WITH_DRIFT_TIME=with_dt,
                BLOCK=LIVE_BLOCK,
                env_active_ptr=act_ptr,
                HAS_ACTIVE=has_act,
            )
            return with_dt

        n, fl = s["n"], s["f"]
        live_timer_kernel[grid](
            self.seconds[sl], n[36], n[35], n[33], n[34],
            e, BLOCK=LIVE_BLOCK,
        )
        live_pre_kernel[grid](
            s["pos"], s["pos_lo"], s["right"], s["forward"], s["up"], s["vel"], s["vel_lo"],
            s["staged_f"], s["staged_t"], s["comp"],
            self.visual_mode, n[57],
            fl[20], fl[22], fl[23], fl[24], s["gravity"], s["special_n"],
            self.t_mr_match[sl], self.t_hw_match[sl],
            self.t_mr_valid[sl], self.t_mr_norm[sl],
            self.t_hw_valid[sl], self.t_hw_norm[sl],
            self.t_w_valid[sl], self.t_w_point[sl], self.t_w_normal[sl],
            self.t_w_surface[sl], self.t_w_road_factor[sl],
            self.t_w_rail[sl], self.t_w_obs[sl], self.t_w_aux[sl], self.t_w_sv[sl], self.t_w_rc[sl],
            s["force"], s["torque"],
            n[52], n[53], n[54], n[55],
            fl[18], fl[19], s["grounded"], s["hit"], s["normals"], s["delta"],
            s["avg_n"], s["sv"], s["aux"],
            s["surface"], s["road_factor"], s["rail"], s["rail_id"], s["obstacle"], s["rc_id"],
            fl[21],
            e, HAS_SPECIAL=self.has_special, HAS_CONSUMERS=self.has_consumers, BLOCK=LIVE_BLOCK,
        )
        live_post_pre_kernel[grid](
            s["grounded"], fl[18], fl[19], self.mode0, s["rail"],
            n[63], n[65], fl[27], s["surface"],
            fl[3], n[30], n[52],
            fl[0], fl[2], fl[1], fl[9], n[23],
            s["special_n"], s["force"], n[40], n[39],
            e, GRIP_MODE=self.grip_mode, BLOCK=LIVE_BLOCK,
        )
        live_suspension_air_kernel[grid](
            s["force"], s["torque"], s["right"], s["forward"], s["up"], s["ang"],
            s["grounded"], fl[18], fl[19], self.mode0,
            s["hit"], s["comp"], s["delta"], s["normals"],
            self.spring, self.posd, self.negd,
            self.shape_c["half_w"], self.shape_c["half_l"],
            s["gravity"], n[44], fl[24], n[63], self.mass, self.seconds[sl],
            e, BLOCK=LIVE_BLOCK,
        )
        live_longitudinal_kernel[grid](
            s["force"], s["avg_n"], s["special_n"],
            s["right"], s["forward"], s["up"], s["vel"], s["vel_lo"],
            self.fwd_in[sl], self.rev_in[sl],
            n[40], n[39], n[35], n[50],
            n[52], n[53], n[55], n[57], n[56], n[88],
            n[22], fl[12], fl[29], fl[13], fl[18], fl[19], s["grounded"], self.mode0,
            fl[6], fl[2], fl[0],
            *self.long_consts, self.seconds[sl],
            e, GRIP_MODE=self.grip_mode, BLOCK=LIVE_BLOCK,
        )
        live_steering_kernel[grid](
            s["force"], s["torque"], s["right"], s["forward"], s["ang"],
            self.seconds[sl], self.raw_steer[sl], self.inverted[sl], self.fwd_in[sl],
            s["surface"], s["grounded"], fl[18], fl[19], self.mode0,
            n[52], n[53], n[55], n[56],
            n[42], n[87],
            n[23], n[24], fl[2], fl[0], n[25],
            fl[10], n[33], n[34], n[35], n[36],
            fl[1], n[0], fl[4], n[1],
            n[2], n[3], n[21], n[6],
            n[30], n[28], n[31], n[32], n[29],
            fl[9], fl[13], self.now_i, self.moto_i, n[27], n[26],
            *self.steer_consts,
            e, TEAM_BOOSTER=self.team_booster, GRIP_MODE=self.grip_mode, BLOCK=LIVE_BLOCK,
        )
        live_pre_gauge_kernel[grid](
            n[62], self.seconds[sl], s["grounded"], fl[18], fl[19],
            s["surface"], n[57], fl[20], n[35], n[36], fl[4],
            self.steer_consts[10], self.charge_boost_speed, self.auto_charge_low_speed,
            n[3], fl[7],
            s["pos"], s["pos_lo"], s["vel"], s["vel_lo"], s["force"], s["aux"],
            s["rc_id"], self.live_scene.t_rc_kind, self.live_scene.t_rc_params,
            e, HAS_CONSUMERS=self.has_consumers, BLOCK=LIVE_BLOCK,
        )
        live_drag_integrate_kernel[grid](
            s["vel"], s["vel_lo"], s["ang"], s["force"], s["torque"], s["extra"],
            n[41], n[43], n[86], s["road_factor"], self.air, self.mass,
            self.seconds[sl], s["grounded"], self.mode0,
            e, BLOCK=LIVE_BLOCK,
        )
        live_post_gauge_kernel[grid](
            self.seconds[sl], self.mode0, self.item_mode_t, s["grounded"],
            n[52], n[53], n[57], n[35], fl[16], fl[17], fl[4], fl[7],
            self.steer_consts[10], self.auto_charge_low_speed,
            self.inst_accel_gauge_length, self.charge_inst_by_grip,
            self.charge_inst_by_boost, self.charge_inst_by_boost_added,
            self.drift_gauge_factor, self.charge_boost_speed,
            self.charge_boost_speed_added, self.wall_coll_cooldown,
            n[11], n[12], n[13], n[19], n[7], fl[6], n[2], n[1], n[3],
            e, GRIP_MODE=self.grip_mode, BLOCK=LIVE_BLOCK,
        )
        live_collision_kernel[grid](
            s["right"], s["forward"], s["up"], s["vel"], s["ang"], s["sv"],
            self.t_obb_valid[sl], self.t_obb_norm[sl],
            self.fwd_in[sl], self.raw_steer[sl], self.inverted[sl],
            s["grounded"], fl[18], fl[19], s["hit"], s["surface"], n[33], s["avg_n"],
            self.t_rec_valid[sl], self.t_rec_hit[sl],
            n[19], n[16], n[17],
            n[23], n[79], n[59], n[60], n[61],
            n[2], n[1], fl[9], fl[4], fl[8],
            fl[26], fl[25], fl[12], fl[0], fl[10],
            fl[16], fl[17],
            self.drift_gauge_reset, self.drift_gauge_preserve,
            n[13], n[15], n[9], n[10],
            self.wall_coll_cooldown, self.steer_consts[10], self.wall_coll_min_vel,
            self.inst_accel_cooldown, self.inst_accel_gauge_length, self.inst_accel_min_vel,
            n[57], self.seconds[sl], n[76], n[77], n[78], fl[30],
            e, K=self.K, BLOCK=LIVE_BLOCK,
        )
        live_orientation_kernel[grid](
            s["pos"], s["pos_lo"], s["vel"], s["ang"], s["right"], s["forward"], s["up"],
            self.visual_mode, fl[24], n[63], self.seconds[sl],
            e, BLOCK=LIVE_BLOCK,
        )
        live_shock_kernel[grid](
            n[58], n[79], e, BLOCK=LIVE_BLOCK,
        )
        return False

    def set_input(self, forward, reverse, raw_steer, inverted):
        n = self.envs
        for name, values in (("fwd_in", forward), ("rev_in", reverse),
                             ("raw_steer", raw_steer), ("inverted", inverted)):
            dst = getattr(self, name)[:n]
            if isinstance(values, torch.Tensor):
                dst.copy_(values.to(device=self.dev, dtype=torch.float32))
            else:
                dst.copy_(torch.from_numpy(
                    np.ascontiguousarray(values, dtype=np.float32)))

    def capture_one(self):
        """Capture one frame (eight substeps) as a single CUDA Graph."""
        saved = self.save_state()
        stream = torch.cuda.Stream()
        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
            for _ in range(2):
                for _ in range(8):
                    self.prepare_substep()
                    self.substep(0)
        torch.cuda.current_stream().wait_stream(stream)
        self.restore_state(saved)
        graph = torch.cuda.CUDAGraph()
        with torch.cuda.graph(graph):
            for _ in range(8):
                self.prepare_substep()
                self.substep(0)
        self.restore_state(saved)
        self.graph = graph
        return graph

    def run_frame(self):
        if self.graph is not None:
            replay_at = time.perf_counter()
            self.graph.replay()
            self.timings["replay"] += time.perf_counter() - replay_at
        else:
            for _ in range(8):
                self.prepare_substep()
                replay_at = time.perf_counter()
                self.substep(0)
                self.timings["replay"] += time.perf_counter() - replay_at

    # ------------------------------------------------------------------
    # Pure-VRAM In-GPU Snapshot & Batch-Indexed Restore (Zero Host Sync)
    # ------------------------------------------------------------------
    def _norm_idx(self, indices, limit: int) -> torch.Tensor | None:
        if indices is None:
            return None
        if isinstance(indices, int):
            return torch.tensor([indices], device=self.dev, dtype=torch.long)
        if isinstance(indices, slice):
            start, stop, step = indices.indices(limit)
            return torch.arange(start, stop, step, device=self.dev, dtype=torch.long)
        if isinstance(indices, torch.Tensor):
            t = indices.to(device=self.dev, dtype=torch.long)
            return t.unsqueeze(0) if t.ndim == 0 else t
        return torch.as_tensor(indices, device=self.dev, dtype=torch.long).reshape(-1)

    def _state_tensor_keys(self) -> tuple[str, ...]:
        return tuple(
            k for k, v in self.s.items()
            if not isinstance(v, dict) and isinstance(v, torch.Tensor) and v.shape[0] == self.envs
        )

    def _get_snap_table(self) -> FlatSnapshotTable:
        tbl = getattr(self, "_flat_snap_table", None)
        if tbl is None:
            items: list[tuple[str, torch.Tensor]] = [(f"s.{k}", self.s[k]) for k in self._state_tensor_keys()]
            for name in ("now_i", "moto_i", "seconds", "fwd_in", "rev_in", "raw_steer", "inverted"):
                items.append((name, getattr(self, name)))
            tbl = FlatSnapshotTable(items, self.n_pack, self.f_pack, self.envs, self.dev)
            self._flat_snap_table = tbl
        return tbl

    def capture_snapshot(self, indices=None) -> dict[str, torch.Tensor | int | tuple]:
        """Capture pure-VRAM flat snapshot of all LiveDevice physics tensors via 1 Triton kernel (zero host sync)."""
        tbl = self._get_snap_table()
        flat = tbl.capture(indices)
        return {
            "flat": flat,
            "layout_sig": tbl.layout_sig,
            "overflow": self.overflow.clone(),
            "size": int(flat.shape[0]),
        }

    def restore_snapshot(self, snap: dict, src_indices=None, dst_indices=None) -> None:
        """Restore pure-VRAM LiveDevice snapshot into ``dst_indices`` from ``src_indices`` via 1 Triton kernel."""
        if "flat" in snap:
            tbl = self._get_snap_table()
            if "layout_sig" in snap and snap["layout_sig"] != tbl.layout_sig:
                raise ValueError("LiveDevice snapshot layout mismatch across incompatible instances")
            tbl.restore(snap["flat"], src_indices=src_indices, dst_indices=dst_indices)
            if "overflow" in snap:
                self.overflow.copy_(snap["overflow"])
            return
        # Legacy dict-of-tensors fallback
        snap_count = int(snap["now_i"].shape[0])
        s_idx = self._norm_idx(src_indices, snap_count)
        d_idx = self._norm_idx(dst_indices, self.envs)

        def _restore_tensor(dst: torch.Tensor, src: torch.Tensor, dim: int = 0) -> None:
            if s_idx is None and d_idx is None:
                if src.shape[dim] == dst.shape[dim]:
                    dst.copy_(src)
                elif src.shape[dim] == 1:
                    shape = list(dst.shape)
                    dst.copy_(src.expand(*shape))
                else:
                    raise ValueError(f"Snapshot size {src.shape[dim]} != env count {dst.shape[dim]}")
                return
            vals = src if s_idx is None else src.index_select(dim, s_idx)
            if d_idx is None:
                if vals.shape[dim] == 1 and dst.shape[dim] > 1:
                    vals = vals.expand(*dst.shape)
                dst.copy_(vals)
            else:
                if vals.shape[dim] == 1 and d_idx.shape[0] > 1:
                    shape = list(vals.shape)
                    shape[dim] = d_idx.shape[0]
                    vals = vals.expand(*shape)
                dst.index_copy_(dim, d_idx, vals)

        s = self.s
        for k, src_t in snap["s"].items():
            if k in s:
                _restore_tensor(s[k], src_t, dim=0)
        _restore_tensor(self.n_pack, snap["n_pack"], dim=1)
        _restore_tensor(self.f_pack, snap["f_pack"], dim=1)
        _restore_tensor(self.now_i, snap["now_i"], dim=0)
        _restore_tensor(self.moto_i, snap["moto_i"], dim=0)
        for name in ("seconds", "fwd_in", "rev_in", "raw_steer", "inverted"):
            if name in snap:
                _restore_tensor(getattr(self, name)[:self.envs], snap[name], dim=0)
        if "overflow" in snap:
            self.overflow.copy_(snap["overflow"])

    # ------------------------------------------------------------------
    # Zero-Copy GPU template & masked scatter helpers (no host sync)
    # ------------------------------------------------------------------
    def template_from_snap(self, snap: dict) -> dict[str, torch.Tensor]:
        """Build a reusable GPU tensor template from a JS/init vehicle snapshot."""
        b, w, r = snap["body"], snap["wheels"], snap["runtime"]
        t = lambda v, dtype=torch.float32: torch.tensor(v, device=self.dev, dtype=dtype)
        surf_tag = (w.get("roadAttrs") or {}).get("surface")
        nums = [float(r["numbers"].get(str(i), r["numbers"].get(i, 0.0))) for i in range(90)]
        flgs = [float(r["flags"].get(str(i), r["flags"].get(i, 0))) for i in range(34)]
        p64 = np.array([float(b["position"][k]) for k in "xyz"], dtype=np.float64)
        v64 = np.array([float(b["linearVelocity"][k]) for k in "xyz"], dtype=np.float64)
        p32 = p64.astype(np.float32)
        v32 = v64.astype(np.float32)
        return {
            "pos": t(p32),
            "pos_lo": t(p64 - p32.astype(np.float64), dtype=torch.float64),
            "vel": t(v32),
            "vel_lo": t(v64 - v32.astype(np.float64), dtype=torch.float64),
            "ang": t([b["angularVelocity"]["x"], b["angularVelocity"]["y"], b["angularVelocity"]["z"]]),
            "right": t([b["right"]["x"], b["right"]["y"], b["right"]["z"]]),
            "forward": t([b["forward"]["x"], b["forward"]["y"], b["forward"]["z"]]),
            "up": t([b["up"]["x"], b["up"]["y"], b["up"]["z"]]),
            "hit": t([1.0 if x else 0.0 for x in w["hit"]]),
            "normals": t([[n["x"], n["y"], n["z"]] for n in w["normals"]]),
            "comp": t(list(w["compression"])),
            "delta": t(list(w["compressionDelta"])),
            "avg_n": t([w["averageNormal"]["x"], w["averageNormal"]["y"], w["averageNormal"]["z"]]),
            "sv": t([w["surfaceVelocity"]["x"], w["surfaceVelocity"]["y"], w["surfaceVelocity"]["z"]]),
            "aux": t([w["auxiliaryDirection"]["x"], w["auxiliaryDirection"]["y"], w["auxiliaryDirection"]["z"]]),
            "grounded": t(1.0 if w["grounded"] else 0.0),
            "obstacle": t(1.0 if w["obstacleRayHit"] else 0.0),
            "surface": t(surface_code_from_tag(surf_tag), dtype=torch.int32),
            "road_factor": t(road_factor_from_tag(surf_tag)),
            "rail": t(1.0 if w.get("rail") else 0.0),
            "rail_id": t(0, dtype=torch.int32),
            "gravity": t([r["gravity"][k] for k in "xyz"]),
            "special_n": t([r["specialNormal"][k] for k in "xyz"]),
            "staged_f": t([r["stagedExternalForce"][k] for k in "xyz"]),
            "staged_t": t([r["stagedExternalTorque"][k] for k in "xyz"]),
            "extra": t([r["integrationExtraForce"][k] for k in "xyz"]),
            "n_pack": t(nums),
            "f_pack": t(flgs),
            "now_i": t(int(nums[19]) & 0xFFFFFFFF, dtype=torch.int64),
            "moto_i": t(int(nums[26]) & 0xFFFFFFFF, dtype=torch.int64),
        }

    def capture_template(self, env_id: int = 0) -> dict[str, torch.Tensor]:
        """Capture current GPU state of ``env_id`` as a reusable template."""
        s = self.s
        tpl = {
            k: s[k][env_id].clone()
            for k in ("pos", "pos_lo", "vel", "vel_lo", "ang", "right", "forward", "up",
                      "hit", "normals", "comp", "delta", "avg_n", "sv", "aux",
                      "grounded", "obstacle", "surface", "road_factor",
                      "rail", "rail_id", "gravity", "special_n",
                      "staged_f", "staged_t", "extra")
        }
        tpl["n_pack"] = self.n_pack[:, env_id].clone()
        tpl["f_pack"] = self.f_pack[:, env_id].clone()
        tpl["now_i"] = self.now_i[env_id].clone()
        tpl["moto_i"] = self.moto_i[env_id].clone()
        return tpl

    def reset_masked(
        self,
        mask_or_ids,
        template: dict[str, torch.Tensor],
        *,
        pos: torch.Tensor | None = None,
        forward: torch.Tensor | None = None,
        up: torch.Tensor | None = None,
        right: torch.Tensor | None = None,
        vel: torch.Tensor | None = None,
        ang: torch.Tensor | None = None,
        now_ms: torch.Tensor | float | None = None,
        locked: torch.Tensor | bool | None = None,
    ) -> None:
        """Pure-GPU masked environment reset with zero host sync (`.item()`-free).

        ``mask_or_ids`` may be a boolean CUDA tensor ``(envs,)``, a 1-D integer
        index CUDA tensor ``(K,)``, or ``True`` / ``slice(None)`` for all envs.
        """
        s = self.s
        ids = None
        if mask_or_ids is True or mask_or_ids == slice(None):
            mask = torch.ones(self.envs, device=self.dev, dtype=torch.bool)
        elif isinstance(mask_or_ids, torch.Tensor) and mask_or_ids.dtype == torch.bool:
            mask = mask_or_ids
        else:
            ids = (mask_or_ids if isinstance(mask_or_ids, torch.Tensor)
                   else torch.as_tensor(mask_or_ids, device=self.dev, dtype=torch.int64))
            ids = ids.to(device=self.dev, dtype=torch.int64)
            mask = torch.zeros(self.envs, device=self.dev, dtype=torch.bool)
            mask.index_fill_(0, ids, True)

        m2 = mask.unsqueeze(1)
        m3 = mask.view(-1, 1, 1)
        for k in ("pos", "vel", "ang", "right", "forward", "up",
                  "hit", "comp", "delta", "avg_n", "sv", "aux",
                  "gravity", "special_n", "staged_f", "staged_t", "extra"):
            torch.where(m2, template[k].unsqueeze(0), s[k], out=s[k])
        zero_lo = torch.zeros((1, 3), device=self.dev, dtype=torch.float64)
        tpl_plo = template["pos_lo"].unsqueeze(0) if "pos_lo" in template else zero_lo
        tpl_vlo = template["vel_lo"].unsqueeze(0) if "vel_lo" in template else zero_lo
        torch.where(m2, tpl_plo, s["pos_lo"], out=s["pos_lo"])
        torch.where(m2, tpl_vlo, s["vel_lo"], out=s["vel_lo"])
        torch.where(m3, template["normals"].unsqueeze(0), s["normals"], out=s["normals"])
        for k in ("grounded", "obstacle", "surface", "road_factor", "rail", "rail_id"):
            torch.where(mask, template[k], s[k], out=s[k])
        s["force"].masked_fill_(m2, 0.0)
        s["torque"].masked_fill_(m2, 0.0)

        m_row = mask.unsqueeze(0)
        torch.where(m_row, template["n_pack"].unsqueeze(1), self.n_pack, out=self.n_pack)
        torch.where(m_row, template["f_pack"].unsqueeze(1), self.f_pack, out=self.f_pack)
        torch.where(mask, template["now_i"], self.now_i, out=self.now_i)
        torch.where(mask, template["moto_i"], self.moto_i, out=self.moto_i)

        def _scatter(dst, v):
            if v.ndim == 1:
                v = v.unsqueeze(0)
            if ids is not None and v.shape[0] == ids.shape[0] and v.shape[0] != self.envs:
                dst.index_copy_(0, ids, v)
            else:
                torch.where(m2, v, dst, out=dst)

        def _override_vec(dst, val, dst_lo=None):
            if val is None:
                return
            if dst_lo is not None and val.dtype == torch.float64:
                v64 = val.to(device=self.dev, dtype=torch.float64)
                v32 = v64.to(torch.float32)
                vlo = v64 - v32.to(torch.float64)
                _scatter(dst, v32)
                _scatter(dst_lo, vlo)
            else:
                _scatter(dst, val.to(device=self.dev, dtype=torch.float32))
                if dst_lo is not None:
                    dst_lo.masked_fill_(m2, 0.0)

        _override_vec(s["pos"], pos, s["pos_lo"])
        _override_vec(s["forward"], forward)
        _override_vec(s["up"], up)
        _override_vec(s["right"], right)
        _override_vec(s["vel"], vel, s["vel_lo"])
        _override_vec(s["ang"], ang)

        if now_ms is not None:
            if isinstance(now_ms, torch.Tensor):
                nw_i = now_ms.to(device=self.dev, dtype=torch.int64) & 0xFFFFFFFF
            else:
                nw_i = torch.tensor(int(now_ms) & 0xFFFFFFFF, device=self.dev, dtype=torch.int64)
            if ids is not None and nw_i.ndim == 1 and nw_i.shape[0] == ids.shape[0] and nw_i.shape[0] != self.envs:
                self.now_i.index_copy_(0, ids, nw_i)
                self.n_pack[19].index_copy_(0, ids, nw_i.to(torch.float32))
            else:
                torch.where(mask, nw_i, self.now_i, out=self.now_i)
                torch.where(mask, nw_i.to(torch.float32), self.n_pack[19], out=self.n_pack[19])
        if locked is not None:
            if isinstance(locked, torch.Tensor):
                lk = locked.to(device=self.dev, dtype=torch.float32)
            else:
                lk = torch.tensor(1.0 if locked else 0.0, device=self.dev, dtype=torch.float32)
            if ids is not None and lk.ndim == 1 and lk.shape[0] == ids.shape[0] and lk.shape[0] != self.envs:
                self.f_pack[12].index_copy_(0, ids, lk)
            else:
                torch.where(mask, lk, self.f_pack[12], out=self.f_pack[12])

    def scatter_pose_masked(
        self,
        mask_or_ids,
        pos: torch.Tensor,
        forward: torch.Tensor,
        up: torch.Tensor | None = None,
        right: torch.Tensor | None = None,
        zero_vel: bool = True,
    ) -> None:
        """Pure-GPU masked pose/velocity scatter for mid-episode rescues."""
        ids = None
        if isinstance(mask_or_ids, torch.Tensor) and mask_or_ids.dtype == torch.bool:
            mask = mask_or_ids
        else:
            ids = (mask_or_ids if isinstance(mask_or_ids, torch.Tensor)
                   else torch.as_tensor(mask_or_ids, device=self.dev, dtype=torch.int64))
            ids = ids.to(device=self.dev, dtype=torch.int64)
            mask = torch.zeros(self.envs, device=self.dev, dtype=torch.bool)
            mask.index_fill_(0, ids, True)
        m2 = mask.unsqueeze(1)

        def _put(dst, v):
            if v.ndim == 1:
                v = v.unsqueeze(0)
            if ids is not None and v.shape[0] == ids.shape[0] and v.shape[0] != self.envs:
                dst.index_copy_(0, ids, v)
            else:
                torch.where(m2, v, dst, out=dst)

        if pos.dtype == torch.float64:
            p64 = pos.to(device=self.dev, dtype=torch.float64)
            p32 = p64.to(torch.float32)
            _put(self.s["pos"], p32)
            _put(self.s["pos_lo"], p64 - p32.to(torch.float64))
        else:
            p = pos.to(device=self.dev, dtype=torch.float32)
            _put(self.s["pos"], p)
            self.s["pos_lo"].masked_fill_(m2, 0.0)
        fw = forward.to(device=self.dev, dtype=torch.float32)
        if fw.ndim == 1:
            fw = fw.unsqueeze(0)
        _put(self.s["forward"], fw)
        if up is not None:
            u = up.to(device=self.dev, dtype=torch.float32)
        else:
            u = torch.tensor([[0.0, 1.0, 0.0]], device=self.dev, dtype=torch.float32)
        _put(self.s["up"], u)
        if right is not None:
            r = right.to(device=self.dev, dtype=torch.float32)
        else:
            r = torch.stack([fw[:, 2], torch.zeros_like(fw[:, 0]), -fw[:, 0]], dim=-1)
        _put(self.s["right"], r)
        if zero_vel:
            self.s["vel"].masked_fill_(m2, 0.0)
            self.s["vel_lo"].masked_fill_(m2, 0.0)
            self.s["ang"].masked_fill_(m2, 0.0)

    # ------------------------------------------------------------------
    def upload_control(self, host, vehicles):
        super().upload_control(host, vehicles)
        now_arr = np.ascontiguousarray(host["num"][:, 19], dtype=np.int64) & 0xFFFFFFFF
        moto_arr = np.ascontiguousarray(host["num"][:, 26], dtype=np.int64) & 0xFFFFFFFF
        self.now_i.copy_(torch.from_numpy(now_arr))
        self.moto_i.copy_(torch.from_numpy(moto_arr))

    def upload_runtime(self, vehicle):
        r = vehicle.runtime
        self.n_pack.copy_(
            torch.tensor([float(r.numbers[i]) for i in range(90)],
                         dtype=torch.float32, device=self.dev)
            .reshape(90, 1).expand(90, self.envs)
        )
        self.f_pack.copy_(
            torch.tensor([float(r.flags[i]) for i in range(34)],
                         dtype=torch.float32, device=self.dev)
            .reshape(34, 1).expand(34, self.envs)
        )
        self.s["gravity"].copy_(
            torch.tensor([[r.gravity.x, r.gravity.y, r.gravity.z]],
                         dtype=torch.float32, device=self.dev).expand(self.envs, 3)
        )
        self.s["special_n"].copy_(
            torch.tensor([[r.special_normal.x, r.special_normal.y, r.special_normal.z]],
                         dtype=torch.float32, device=self.dev).expand(self.envs, 3)
        )
        self.now_i.fill_(int(float(r.numbers[19])) & 0xFFFFFFFF)
        self.moto_i.fill_(int(float(r.numbers[26])) & 0xFFFFFFFF)

    def upload_env(self, row, vehicle):
        def put(tensor, values):
            tensor[row].copy_(torch.tensor(values, device=self.dev,
                                           dtype=torch.float32))
        body = vehicle.body
        p64 = np.array([float(body.position.x), float(body.position.y),
                        float(body.position.z)], dtype=np.float64)
        v64 = np.array([float(body.linear_velocity.x), float(body.linear_velocity.y),
                        float(body.linear_velocity.z)], dtype=np.float64)
        p32 = p64.astype(np.float32)
        v32 = v64.astype(np.float32)
        self.s["pos"][row].copy_(torch.tensor(p32, device=self.dev, dtype=torch.float32))
        self.s["pos_lo"][row].copy_(torch.tensor(
            p64 - p32.astype(np.float64), device=self.dev, dtype=torch.float64))
        self.s["vel"][row].copy_(torch.tensor(v32, device=self.dev, dtype=torch.float32))
        self.s["vel_lo"][row].copy_(torch.tensor(
            v64 - v32.astype(np.float64), device=self.dev, dtype=torch.float64))
        put(self.s["ang"], [body.angular_velocity.x, body.angular_velocity.y,
                            body.angular_velocity.z])
        put(self.s["right"], [body.right.x, body.right.y, body.right.z])
        put(self.s["forward"], [body.forward.x, body.forward.y, body.forward.z])
        put(self.s["up"], [body.up.x, body.up.y, body.up.z])
        w = vehicle.wheels
        put(self.s["hit"], [1.0 if x else 0.0 for x in w.hit])
        put(self.s["comp"], list(w.compression))
        put(self.s["delta"], list(w.compression_delta))
        put(self.s["normals"], [[n.x, n.y, n.z] for n in w.normals])
        put(self.s["avg_n"], [w.average_normal.x, w.average_normal.y,
                              w.average_normal.z])
        put(self.s["sv"], [w.surface_velocity.x, w.surface_velocity.y,
                           w.surface_velocity.z])
        put(self.s["aux"], [w.auxiliary_direction.x, w.auxiliary_direction.y,
                            w.auxiliary_direction.z])
        self.s["grounded"][row] = 1.0 if w.grounded else 0.0
        self.s["obstacle"][row] = 1.0 if w.obstacle_ray_hit else 0.0
        self.s["surface"][row] = surface_code_from_tag(w.surface)
        self.s["road_factor"][row] = road_factor_from_tag(w.surface)
        self.s["rail"][row] = 1.0 if w.rail else 0.0
        self.s["rail_id"][row] = 0
        put(self.s["gravity"], [vehicle.runtime.gravity.x, vehicle.runtime.gravity.y,
                                vehicle.runtime.gravity.z])
        put(self.s["special_n"], [vehicle.runtime.special_normal.x,
                                  vehicle.runtime.special_normal.y,
                                  vehicle.runtime.special_normal.z])
        put(self.s["staged_f"], [vehicle.runtime.staged_external_force.x,
                                 vehicle.runtime.staged_external_force.y,
                                 vehicle.runtime.staged_external_force.z])
        put(self.s["staged_t"], [vehicle.runtime.staged_external_torque.x,
                                 vehicle.runtime.staged_external_torque.y,
                                 vehicle.runtime.staged_external_torque.z])
        put(self.s["extra"], [vehicle.runtime.integration_extra_force.x,
                              vehicle.runtime.integration_extra_force.y,
                              vehicle.runtime.integration_extra_force.z])
        self.n_pack[:, row].copy_(torch.tensor(
            [float(vehicle.runtime.numbers[i]) for i in range(90)],
            dtype=torch.float32, device=self.dev))
        self.f_pack[:, row].copy_(torch.tensor(
            [float(vehicle.runtime.flags[i]) for i in range(34)],
            dtype=torch.float32, device=self.dev))
        self.now_i[row] = int(float(vehicle.runtime.numbers[19])) & 0xFFFFFFFF
        self.moto_i[row] = int(float(vehicle.runtime.numbers[26])) & 0xFFFFFFFF

    def upload_pose(self, row, vehicle):
        body = vehicle.body
        p64 = np.array([float(body.position.x), float(body.position.y),
                        float(body.position.z)], dtype=np.float64)
        v64 = np.array([float(body.linear_velocity.x), float(body.linear_velocity.y),
                        float(body.linear_velocity.z)], dtype=np.float64)
        p32 = p64.astype(np.float32)
        v32 = v64.astype(np.float32)
        self.s["pos"][row].copy_(torch.tensor(
            p32, dtype=torch.float32, device=self.dev))
        self.s["pos_lo"][row].copy_(torch.tensor(
            p64 - p32.astype(np.float64), dtype=torch.float64, device=self.dev))
        self.s["vel"][row].copy_(torch.tensor(
            v32, dtype=torch.float32, device=self.dev))
        self.s["vel_lo"][row].copy_(torch.tensor(
            v64 - v32.astype(np.float64), dtype=torch.float64, device=self.dev))
        self.s["ang"][row].copy_(torch.tensor(
            [body.angular_velocity.x, body.angular_velocity.y,
             body.angular_velocity.z], dtype=torch.float32, device=self.dev))
        self.s["right"][row].copy_(torch.tensor(
            [body.right.x, body.right.y, body.right.z],
            dtype=torch.float32, device=self.dev))
        self.s["forward"][row].copy_(torch.tensor(
            [body.forward.x, body.forward.y, body.forward.z],
            dtype=torch.float32, device=self.dev))
        self.s["up"][row].copy_(torch.tensor(
            [body.up.x, body.up.y, body.up.z],
            dtype=torch.float32, device=self.dev))
