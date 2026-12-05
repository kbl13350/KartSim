"""Batched live-query device for the GPU tick engine.

The trace-based ``Device`` stages recorded ray payloads.  This subclass keeps
the same SoA state and Triton kernels, but builds the ray payloads from the
current body pose every substep and fills them from the static scene dump.

All environments advance in one CUDA context.  Ray queries are issued as one
batch per substep, then a single D2H brings back the hit data the next kernels
need.  ``capture_one()`` records one 2 ms substep, which is replayed eight
times with freshly written payloads.
"""

from __future__ import annotations

import time

import numpy as np
import torch
import triton

from live_queries import Scene
from k_pre import BODY_HALF_HEIGHT, RAY_WIDTH, WHEEL_HEIGHT
from k_pack import SIZE_ENV, pack_env_kernel
from k_live import (EXTRA_RAYS as _EXTRA_RAYS, MAIN_RAYS as _MAIN_RAYS,
                    TOTAL_RAYS as _TOTAL_RAYS, build_payload_kernel,
                    gen_extra_kernel, gen_main_kernel, query_rays_kernel)
from physref import f
from road_factor import from_tag as road_factor_from_tag
from run_frame import SURFACE_CODES, Device

WIDTH_INSET = f(0.8)
ORIGIN_LIFT = f(0.5)
MAIN_RAYS = int(_MAIN_RAYS)
EXTRA_RAYS = int(_EXTRA_RAYS)
TOTAL_RAYS = int(_TOTAL_RAYS)


def _f(array):
    return np.asarray(array, dtype=np.float32)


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
    def __init__(self, trace, scene: Scene, envs: int):
        super().__init__(trace, 1, envs)
        self.live_scene = scene
        self.live = LiveMaps(scene)
        self.K = 1
        self.graph = None
        self.dt = f(torch.tensor(0.002, dtype=torch.float32).item())
        self.seconds.fill_(0.002)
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
            ("obb_valid", (1,), np.int32),
            ("obb_norm", (1, 3), np.float32),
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
        self.has_special = bool(np.any((scene.code == 1) | (scene.code == 2)))
        self.extra_stride = EXTRA_RAYS if self.has_special else 4
        self.rec_base = 50 if self.has_special else 0
        self.extra_o = cuda((envs * self.extra_stride, 3))
        self.extra_m = cuda((envs * self.extra_stride, 3))
        self.extra_walls = cuda((envs * self.extra_stride,), torch.int32)
        self.extra_ncells = cuda((envs * self.extra_stride,), torch.int32)
        self.extra_frac = cuda((envs * self.extra_stride,))
        self.extra_idx = cuda((envs * self.extra_stride,), torch.int32)
        self.overflow = cuda((1,), torch.int32)
        self.pack_env = torch.empty((envs, SIZE_ENV), device=self.dev,
                                   dtype=torch.float32)
        self.pack_env_host = torch.empty((envs, SIZE_ENV), dtype=torch.float32,
                                         pin_memory=True)
        self.pack_env_np = self.pack_env_host.numpy()
        if scene.cell_max > 256:
            raise SystemExit(
                f"live GPU grid cell holds {scene.cell_max} triangles; "
                "the Triton ray kernel supports at most 256 per cell")
        self.KMAX = max(1, scene.cell_max)
        self.MAX_CELLS = 8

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
        blocks = triton.cdiv(count, 128) if count else 0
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
            NTRI=self.live_scene.count, BLOCK=128,
        )

    def sync_to_host(self):
        s = self.s
        pack_env_kernel[(self.envs,)](
            s["pos"], s["vel"], s["ang"], s["right"], s["forward"], s["up"],
            s["normals"], s["comp"], s["delta"], s["hit"],
            s["avg_n"], s["sv"], s["aux"], s["grounded"], s["obstacle"],
            s["rail"], s["surface"], self.n_pack, self.f_pack,
            s["gravity"], s["special_n"], s["staged_f"], s["staged_t"],
            s["extra"], self.overflow, self.pack_env, BLOCK=256,
        )
        self.pack_env_host.copy_(self.pack_env, non_blocking=True)
        torch.cuda.current_stream().synchronize()
        p = self.pack_env_host.numpy()
        self.pack_env_np = p
        h = self.host
        np.copyto(h["num"], p[:, 55:145])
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
        if float(p[:, 194].max()) > 0:
            raise RuntimeError(
                "GPU live ray kernel overflow: cell span or cell occupancy "
                "exceeds the compiled window")
        return h

    def prepare_substep(self):
        started = time.perf_counter()
        n = self.envs
        block = max(1, 1 << max(0, (n - 1).bit_length()))
        shape = self.shape_c

        gen_main_kernel[(1,)](
            self.s["pos"], self.s["right"], self.s["forward"], self.s["up"],
            self.main_o, self.main_m, self.main_walls, self.main_ncells,
            shape["half_w"], shape["half_l"], shape["sx"], shape["sy"],
            self.wheel_pos, N=n, BLOCK=block,
        )
        self._query(self.main_o, self.main_m, self.main_walls, self.main_ncells,
                    self.main_frac, self.main_idx, n * MAIN_RAYS)
        self.timings["pose"] += time.perf_counter() - started

        query_at = time.perf_counter()
        gen_extra_kernel[(1,)](
            self.s["pos"], self.s["right"], self.s["forward"], self.s["up"],
            self.s["n"][57],
            self.main_frac, self.main_idx, self.live_scene.t_surface,
            self.extra_o, self.extra_m, self.extra_walls, self.extra_ncells,
            shape["half_w"], shape["half_l"], N=n, BLOCK=block,
            NTRI=self.live_scene.count, STRIDE=self.extra_stride,
            REC=self.rec_base, HAS_SPECIAL=self.has_special,
        )
        self._query(self.extra_o, self.extra_m, self.extra_walls,
                    self.extra_ncells, self.extra_frac, self.extra_idx,
                    n * self.extra_stride)
        self.timings["query"] += time.perf_counter() - query_at

        stage_at = time.perf_counter()
        build_payload_kernel[(n,)](
            self.main_o, self.main_m, self.main_frac, self.main_idx,
            self.extra_frac, self.extra_idx,
            self.live_scene.t_normal, self.live_scene.t_surface,
            self.live_scene.t_factor,
            self.s["n"][57],
            self.t_mr_match, self.t_hw_match,
            self.t_mr_valid, self.t_mr_norm, self.t_hw_valid, self.t_hw_norm,
            self.t_w_valid, self.t_w_point, self.t_w_normal,
            self.t_w_surface, self.t_w_road_factor,
            self.t_w_rail, self.t_w_obs, self.t_w_aux, self.t_w_sv,
            self.t_rec_valid, self.t_rec_hit, self.s["grounded"],
            N=n, NTRI=self.live_scene.count, STRIDE=self.extra_stride,
            REC=self.rec_base, HAS_SPECIAL=self.has_special,
        )
        self.timings["stage"] += time.perf_counter() - stage_at

    def set_input(self, forward, reverse, raw_steer, inverted):
        n = self.envs
        for name, values in (("fwd_in", forward), ("rev_in", reverse),
                             ("raw_steer", raw_steer), ("inverted", inverted)):
            getattr(self, name)[:n].copy_(torch.from_numpy(
                np.ascontiguousarray(values, dtype=np.float32)))

    def capture_one(self):
        """Capture one frame (eight substeps) as a single graph.

        Replaying eight separate one-substep graphs costs eight graph-launch
        round trips per frame.  Capturing the whole substep loop keeps the
        intermediate state on the device and makes a frame one launch.
        """
        saved = self.save_state()
        stream = torch.cuda.Stream()
        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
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
    def upload_env(self, row, vehicle):
        def put(tensor, values):
            tensor[row].copy_(torch.tensor(values, device=self.dev,
                                           dtype=torch.float32))
        body = vehicle.body
        put(self.s["pos"], [body.position.x, body.position.y, body.position.z])
        put(self.s["vel"], [body.linear_velocity.x, body.linear_velocity.y,
                            body.linear_velocity.z])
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
        self.s["surface"][row] = SURFACE_CODES.get(w.surface, 9)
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
        self.s["pos"][row].copy_(torch.tensor(
            [body.position.x, body.position.y, body.position.z],
            dtype=torch.float32, device=self.dev))
        self.s["vel"][row].copy_(torch.tensor(
            [body.linear_velocity.x, body.linear_velocity.y,
             body.linear_velocity.z], dtype=torch.float32, device=self.dev))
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
