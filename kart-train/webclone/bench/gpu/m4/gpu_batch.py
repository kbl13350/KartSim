"""Single-CUDA-context batched live environment backed by ``GpuVecEnv``.

Preserves the NumPy ``reset()`` / ``step(actions)`` / ``last_tail`` / ``timings``
/ ``shortcut_entries`` contract used by ``gpu_live_server.py`` while running all
physics substeps, driving commands, route updates, 11-ray lidar, rewards, and
auto-resets on the GPU via ``GpuVecEnv``.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
import torch

from gpu_vec_env import GpuVecEnv
from rl_ref import OBS_DIM, RlOptions


class _ShortcutStatsProxy:
    """Lightweight lazy proxy exposing GPU shortcut counters for Server._shortcut_summary()."""

    timings = None
    ksv_reward = 0.0
    ksv_pace_on = False
    ksv_line_on = False

    def __init__(self, vec: GpuVecEnv):
        self._vec = vec

    @property
    def shortcut_entries(self) -> dict[int, int]:
        entries, _ = self._vec.shortcut_counts_host()
        return entries

    @property
    def shortcut_choices(self) -> dict[int, int]:
        _, choices = self._vec.shortcut_counts_host()
        return choices


class GpuBatch:
    def __init__(self, trace, meta, scene, grid, options: RlOptions, envs: int):
        self.meta = meta
        self.scene = scene
        self.envs = int(envs)
        self.options = options

        tris_path = getattr(scene, "_tris_path", None)
        cells_path = None
        if tris_path:
            tp = Path(str(tris_path))
            cand_cells = tp.with_name(tp.name.replace("tris", "cells"))
            if cand_cells.is_file():
                cells_path = str(cand_cells)

        # When options.rng is provided (as in gpu_live_server.py), share one sequential
        # Mulberry32 stream across envs 0..envs-1 on GPU for lockstep parity with env-server.ts.
        shared_rng = getattr(options, "rng", None) is not None
        self.vec = GpuVecEnv(
            trace,
            meta,
            scene,
            grid,
            options=options,
            envs=self.envs,
            device="cuda",
            tris_path=tris_path,
            cells_path=cells_path,
            js_parity=True,
            shared_rng=shared_rng,
        )
        self.trace = self.vec.trace
        self.device = self.vec.live_device
        self.vehicle = self.device.vehicle
        self.refs = [_ShortcutStatsProxy(self.vec)]
        self.timings = {
            name: 0.0
            for name in (
                "step", "physics", "sync", "vehicle", "frame_end",
                "finish", "control", "observe", "reset",
            )
        }

        # Pinned host staging buffers for fast single-DMA transfer to KRL1 stdio server
        self._reset_host = torch.empty((self.envs, OBS_DIM), dtype=torch.float32, pin_memory=True)
        self._step_gpu = torch.empty((self.envs, 2 * OBS_DIM + 6), device=self.vec.device, dtype=torch.float32)
        self._step_host = torch.empty((self.envs, 2 * OBS_DIM + 6), dtype=torch.float32, pin_memory=True)
        self.last_tail = np.zeros((self.envs, 6), dtype=np.float32)

    def reset(self, force_official=None) -> np.ndarray:
        started = time.perf_counter()
        obs_t = self.vec.reset(force_official=force_official)
        self._reset_host.copy_(obs_t, non_blocking=True)
        torch.cuda.current_stream().synchronize()
        out = self._reset_host.numpy().copy()
        self.timings["reset"] += time.perf_counter() - started
        return out

    def step(self, actions):
        started = time.perf_counter()
        next_t, final_t, tail_t = self.vec.step(actions)
        sync_at = time.perf_counter()
        self._step_gpu[:, :OBS_DIM].copy_(next_t)
        self._step_gpu[:, OBS_DIM : 2 * OBS_DIM].copy_(final_t)
        self._step_gpu[:, 2 * OBS_DIM :].copy_(tail_t)
        self._step_host.copy_(self._step_gpu, non_blocking=True)
        torch.cuda.current_stream().synchronize()
        now = time.perf_counter()
        self.timings["physics"] += sync_at - started
        self.timings["sync"] += now - sync_at
        self.timings["step"] += now - started

        packed = self._step_host.numpy()
        nexts = packed[:, :OBS_DIM].copy()
        finals = packed[:, OBS_DIM : 2 * OBS_DIM].copy()
        self.last_tail = packed[:, 2 * OBS_DIM :].copy()
        rewards = self.last_tail[:, 0].copy()
        dones = self.last_tail[:, 1].astype(np.int32)
        return rewards, dones, finals, nexts

    def observe(self) -> np.ndarray:
        return self.vec.observe().detach().cpu().numpy()
