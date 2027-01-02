"""KRL1 protocol server for the reference RL environment.

It accepts the same positional arguments as ``webclone/bench/env-server.ts``
for the fields it needs, and reads the dumped scene paths from:

    KART_GPU_TRACE, KART_GPU_META, KART_GPU_TRIS, KART_GPU_CELLS

The protocol is the existing learner contract:
    header: KRL1, int32 envs, int32 obsDim, int32 nActions, float32 lapLength
    R      -> float32[envs * obsDim]
    S+u8[] -> float32[envs * (2 * obsDim + 6)]

The implementation deliberately runs the scalar reference path.  It is the
integration oracle for observations/rewards/outcomes; the batched GPU device
will keep the same public surface once its live-query staging is wired.
"""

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
    from .gpu_assets import worker_physics_version
    from .live_queries import Scene
    from .ray_grid import RayGrid
    from .rl_ref import OBS_DIM, RlEnv, RlOptions
    from .track_meta import TrackMeta
except ImportError:  # direct execution: python m4/rl_server.py ...
    from blocklist import assert_supported  # type: ignore
    from gpu_assets import worker_physics_version  # type: ignore
    from live_queries import Scene  # type: ignore
    from ray_grid import RayGrid  # type: ignore
    from rl_ref import OBS_DIM, RlEnv, RlOptions  # type: ignore
    from track_meta import TrackMeta  # type: ignore


N_ACTIONS = 96


def _arg(argv, index, default=None):
    return argv[index] if index < len(argv) else default


def _env_path(name):
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is required for the Python RL server")
    return value


def _paths():
    return (_env_path("KART_GPU_TRACE"), _env_path("KART_GPU_META"),
            _env_path("KART_GPU_TRIS"), _env_path("KART_GPU_CELLS"))


class Server:
    def __init__(self, argv):
        self.track = _arg(argv, 0, "village_I04")
        self.physics_version = worker_physics_version(argv)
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
        self.trace, self.meta_path, self.tris, self.cells = _paths()
        self.meta = TrackMeta(self.meta_path)
        self.scene = Scene(self.tris, self.cells)
        self.scene.physics_version = self.physics_version
        self.grid = RayGrid(self.tris, self.cells, physics_version=self.physics_version)
        self.envs = [
            RlEnv(self.trace, self.meta, self.scene, self.grid,
                  RlOptions(repeat=self.repeat, max_steps=self.max_steps,
                            physics_version=self.physics_version,
                            official_prob=self.official, laps=self.laps,
                            seed=self.seed * 100 + i,
                            wall_penalty=self.wall_penalty,
                            flying_start=self.flying,
                            start_section=(self.start_section
                                           if self.start_section >= 0 else None),
                            gauge_reward=self.gauge_reward))
            for i in range(self.n)
        ]

    def bench(self) -> int:
        print(f"RESULT track={self.track} sections={len(self.meta.sections)} "
              f"lapLength={self.meta.lap_length:.0f} m obsDim={OBS_DIM} "
              f"nActions={N_ACTIONS}", flush=True)
        for env in self.envs:
            env.reset()
        rng = random.Random(self.seed)
        outcomes = [0] * 6
        steps = episodes = bad = 0
        total_progress = 0.0
        started = time.monotonic()
        while time.monotonic() - started < 8.0:
            for env in self.envs:
                action = (rng.randrange(3) + 3 * (1 if rng.random() < 0.85 else rng.randrange(3))
                          + 9 * (1 if rng.random() < 0.1 else 0)
                          + 18 * (1 if rng.random() < 0.05 else 0)
                          + 36 * (1 if rng.random() < 0.03 else 0))
                reward, done = env.step(action)
                steps += 1
                if not np.isfinite(reward) or not np.isfinite(env.obs).all():
                    bad += 1
                if done:
                    outcomes[env.outcome] += 1
                    episodes += 1
                    total_progress += env.progress
                    env.reset()
        sec = time.monotonic() - started
        print(f"RESULT decisions={steps} in {sec:.1f} s = {steps / sec:.0f}/s "
              f"episodes={episodes} meanProgress={total_progress / max(1, episodes):.0f} "
              f"nonFinite={bad}", flush=True)
        print("RESULT outcomes finished/fell/stuck/noProgress/truncated="
              + "/".join(str(x) for x in outcomes[1:]), flush=True)
        return 0

    def serve(self) -> int:
        profiling = bool(os.environ.get("KART_PROFILE"))
        stats = {"batches": 0, "read": 0.0, "reset": 0.0, "step": 0.0,
                 "pack": 0.0, "write": 0.0}

        def report() -> None:
            batches = max(1, stats["batches"])
            decisions = max(1, stats["batches"] * self.n)
            env_time = {name: sum(env.timings[name] for env in self.envs)
                        for name in ("step", "advance", "physics", "post", "route", "observe")}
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
                f"step_ms={1000 * env_time['step'] / decisions:.3f} "
                f"advance_ms={1000 * env_time['advance'] / decisions:.3f} "
                f"physics_ms={1000 * env_time['physics'] / decisions:.3f} "
                f"post_ms={1000 * env_time['post'] / decisions:.3f} "
                f"route_ms={1000 * env_time['route'] / decisions:.3f} "
                f"observe_ms={1000 * env_time['observe'] / decisions:.3f}",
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
                for i, env in enumerate(self.envs):
                    reset_out[i * OBS_DIM:(i + 1) * OBS_DIM] = env.reset()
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
            for i, env in enumerate(self.envs):
                reward, done = env.step(actions[i])
                final = env.obs.copy()
                step_out[(self.n + i) * OBS_DIM:(self.n + i + 1) * OBS_DIM] = final
                at = tail_base + i * 6
                step_out[at:at + 6] = np.array((
                    reward, float(done), float(env.outcome), float(env.progress),
                    float(env.steps), float(env.race_ms)), dtype=np.float32)
                if done:
                    env.reset()
                step_out[i * OBS_DIM:(i + 1) * OBS_DIM] = env.obs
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
