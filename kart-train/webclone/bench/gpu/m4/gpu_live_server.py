"""KRL1 server backed by the batched single-context GPU live device."""

from __future__ import annotations

import os
import random
import struct
import sys
import time
from pathlib import Path

import numpy as np

GPU = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(GPU), str(GPU / "m2"), str(GPU / "m3")]

try:
    from .blocklist import assert_supported
    from .gpu_batch import GpuBatch
    from .live_queries import Scene
    from .ray_grid import RayGrid
    from .rl_ref import OBS_DIM, RlOptions
    from .track_meta import TrackMeta
except ImportError:  # direct execution
    from blocklist import assert_supported  # type: ignore
    from gpu_batch import GpuBatch  # type: ignore
    from live_queries import Scene  # type: ignore
    from ray_grid import RayGrid  # type: ignore
    from rl_ref import OBS_DIM, RlOptions  # type: ignore
    from track_meta import TrackMeta  # type: ignore


N_ACTIONS = 96


def _arg(argv, index, default=None):
    return argv[index] if index < len(argv) else default


def _env_path(name):
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is required for the GPU live server")
    return value


class Server:
    def __init__(self, argv):
        self.track = _arg(argv, 0, "village_I04")
        assert_supported(self.track)
        self.n = int(_arg(argv, 2, 1))
        self.seed = int(_arg(argv, 3, 1))
        self.mode = _arg(argv, 4, "train")
        self.repeat = int(_arg(argv, 5, 2))
        self.max_steps = int(_arg(argv, 6, 1000))
        self.official = 1.0 if self.mode == "eval" else float(_arg(argv, 7, 0.25))
        self.laps = int(_arg(argv, 8, 2))
        self.gauge_reward = float(_arg(argv, 9, 0.0))
        self.flying = _arg(argv, 10, "0") == "1"
        self.wall_penalty = float(_arg(argv, 11, 0.4))
        self.start_section = int(_arg(argv, 12, -1))
        self.trace = _env_path("KART_GPU_TRACE")
        self.meta = TrackMeta(_env_path("KART_GPU_META"))
        self.scene = Scene(_env_path("KART_GPU_TRIS"), _env_path("KART_GPU_CELLS"))
        self.grid = RayGrid(_env_path("KART_GPU_TRIS"), _env_path("KART_GPU_CELLS"))
        options = RlOptions(
            repeat=self.repeat, max_steps=self.max_steps,
            official_prob=self.official, laps=self.laps, seed=self.seed,
            wall_penalty=self.wall_penalty, flying_start=self.flying,
            start_section=(self.start_section if self.start_section >= 0 else None),
            gauge_reward=self.gauge_reward)
        self.batch = GpuBatch(self.trace, self.meta, self.scene, self.grid, options, self.n)

    def bench(self) -> int:
        print(f"RESULT track={self.track} sections={len(self.meta.sections)} "
              f"lapLength={self.meta.lap_length:.0f} m obsDim={OBS_DIM} "
              f"nActions={N_ACTIONS}", flush=True)
        self.batch.reset()
        rng = random.Random(self.seed)
        outcomes = [0] * 6
        steps = episodes = bad = 0
        total_progress = 0.0
        started = time.monotonic()
        while time.monotonic() - started < 8.0:
            actions = np.array([
                (rng.randrange(3) + 3 * (1 if rng.random() < 0.85 else rng.randrange(3))
                 + 9 * (1 if rng.random() < 0.1 else 0)
                 + 18 * (1 if rng.random() < 0.05 else 0)
                 + 36 * (1 if rng.random() < 0.03 else 0))
                for _ in range(self.n)], np.uint8)
            rewards, dones, finals, nexts = self.batch.step(actions)
            steps += self.n
            if not np.isfinite(rewards).all() or not np.isfinite(nexts).all():
                bad += 1
            for i, done in enumerate(dones):
                if done:
                    episodes += 1
                    outcomes[self.batch.refs[i].outcome] += 1
                    total_progress += self.batch.refs[i].progress
        sec = time.monotonic() - started
        print(f"RESULT decisions={steps} in {sec:.1f} s = {steps / sec:.0f}/s "
              f"episodes={episodes} meanProgress="
              f"{total_progress / max(1, episodes):.0f} nonFiniteBatches={bad}", flush=True)
        print("RESULT outcomes finished/fell/stuck/noProgress/truncated="
              + "/".join(str(x) for x in outcomes[1:]), flush=True)
        dt = self.batch.device.timings
        batches = max(1, steps // max(1, self.n))
        print("RESULT_GPU "
              f"pose_ms={1000 * dt['pose'] / batches:.3f} "
              f"query_ms={1000 * dt['query'] / batches:.3f} "
              f"stage_ms={1000 * dt['stage'] / batches:.3f} "
              f"replay_ms={1000 * dt['replay'] / batches:.3f} "
              f"sync_ms={1000 * self.batch.timings['sync'] / batches:.3f} "
              f"vehicle_ms={1000 * self.batch.timings['vehicle'] / batches:.3f} "
              f"control_ms={1000 * self.batch.timings['control'] / batches:.3f} "
              f"obs_ms={1000 * self.batch.timings['observe'] / batches:.3f} "
              f"finish_ms={1000 * self.batch.timings['finish'] / batches:.3f} "
              f"step_ms={1000 * self.batch.timings['step'] / batches:.3f}",
              flush=True)
        if self.batch.refs[0].timings is not None:
            obs = sum(ref.timings["observe"] for ref in self.batch.refs)
            print(f"RESULT_REF observe_ms={1000 * obs / max(1, steps):.3f}",
                  flush=True)
        return 0

    def serve(self) -> int:
        profiling = bool(os.environ.get("KART_PROFILE"))
        stats = {"batches": 0, "read": 0.0, "reset": 0.0, "step": 0.0,
                 "pack": 0.0, "write": 0.0}

        def report():
            batches = max(1, stats["batches"])
            decisions = max(1, stats["batches"] * self.n)
            timing = self.batch.timings
            print(
                "PROFILE "
                f"batches={stats['batches']} decisions={decisions} "
                f"read_wait_ms={1000 * stats['read'] / batches:.3f} "
                f"reset_ms={1000 * stats['reset'] / batches:.3f} "
                f"step_ms={1000 * stats['step'] / batches:.3f} "
                f"pack_ms={1000 * stats['pack'] / batches:.3f} "
                f"write_ms={1000 * stats['write'] / batches:.3f}",
                file=sys.stderr, flush=True)
            print(
                "PROFILE_ENV "
                f"step_ms={1000 * timing['step'] / decisions:.3f} "
                f"physics_ms={1000 * timing['physics'] / decisions:.3f} "
                f"reset_ms={1000 * timing['reset'] / decisions:.3f}",
                file=sys.stderr, flush=True)

        header = struct.pack("<4siiif", b"KRL1", self.n, OBS_DIM, N_ACTIONS,
                             float(self.meta.lap_length))
        sys.stdout.buffer.write(header)
        sys.stdout.buffer.flush()
        reset_out = np.zeros(self.n * OBS_DIM, dtype=np.float32)
        step_out = np.zeros(self.n * (2 * OBS_DIM + 6), dtype=np.float32)
        tail_base = self.n * 2 * OBS_DIM
        stdin = sys.stdin.buffer
        while True:
            read_at = time.perf_counter()
            command = stdin.read(1)
            stats["read"] += time.perf_counter() - read_at
            if not command or command == b"Q":
                break
            if command == b"R":
                reset_at = time.perf_counter()
                reset_out[:] = self.batch.reset().reshape(-1)
                stats["reset"] += time.perf_counter() - reset_at
                payload = reset_out.tobytes()
                write_at = time.perf_counter()
                sys.stdout.buffer.write(payload)
                sys.stdout.buffer.flush()
                stats["write"] += time.perf_counter() - write_at
                continue
            if command != b"S":
                continue
            actions_at = time.perf_counter()
            actions = stdin.read(self.n)
            stats["read"] += time.perf_counter() - actions_at
            if len(actions) != self.n:
                break
            step_at = time.perf_counter()
            rewards, dones, finals, nexts = self.batch.step(actions)
            for i in range(self.n):
                step_out[(self.n + i) * OBS_DIM:(self.n + i + 1) * OBS_DIM] = finals[i]
                ref = self.batch.refs[i]
                at = tail_base + i * 6
                step_out[at:at + 6] = np.array((
                    rewards[i], float(dones[i]), float(ref.outcome),
                    float(ref.progress), float(ref.steps), float(ref.race_ms)),
                    dtype=np.float32)
                step_out[i * OBS_DIM:(i + 1) * OBS_DIM] = nexts[i]
            stats["step"] += time.perf_counter() - step_at
            pack_at = time.perf_counter()
            payload = step_out.tobytes()
            stats["pack"] += time.perf_counter() - pack_at
            write_at = time.perf_counter()
            sys.stdout.buffer.write(payload)
            sys.stdout.buffer.flush()
            stats["write"] += time.perf_counter() - write_at
            stats["batches"] += 1
            if profiling and stats["batches"] % 100 == 0:
                report()
        if profiling and stats["batches"]:
            report()
        return 0


def main() -> int:
    server = Server(sys.argv[1:])
    return server.bench() if server.mode == "bench" else server.serve()


if __name__ == "__main__":
    raise SystemExit(main())
