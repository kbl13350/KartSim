"""KRL1 server backed by the batched single-context GPU live device.

Accepts the positional CLI of ``bench/env-server.ts`` and
automatically exports & caches GPU track/kart assets when ``KART_GPU_*``
environment variables are not set.
"""

from __future__ import annotations

import math
import os
import struct
import sys
import time
from pathlib import Path

import numpy as np

GPU = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(GPU), str(GPU / "m2"), str(GPU / "m3")]

try:
    from .gpu_assets import CLIENT_DIR, check_track_supported, ensure_gpu_assets, strip_track_id, worker_physics_version
    from .live_queries import Scene
    from .ray_grid import RayGrid
    from .rl_ref import KsvReference, Mulberry32, OBS_DIM, RlOptions, WALL_PENALTY_M, encode_action
    from .track_meta import TrackMeta
except ImportError:  # direct execution
    from gpu_assets import CLIENT_DIR, check_track_supported, ensure_gpu_assets, strip_track_id, worker_physics_version  # type: ignore
    from live_queries import Scene  # type: ignore
    from ray_grid import RayGrid  # type: ignore
    from rl_ref import KsvReference, Mulberry32, OBS_DIM, RlOptions, WALL_PENALTY_M, encode_action  # type: ignore
    from track_meta import TrackMeta  # type: ignore


N_ACTIONS = 96


def _arg(argv: list[str], index: int, default: str | None = None) -> str | None:
    return argv[index] if index < len(argv) else default


def _js_num(raw: str | None, default: float) -> float:
    """Match JS ``Number(arg ?? default)``: undefined -> default, "" -> 0."""
    if raw is None:
        return default
    text = raw.strip()
    if text == "":
        return 0.0
    return float(text)


def _js_int(raw: str | None, default: int) -> int:
    return int(math.trunc(_js_num(raw, float(default))))


def _resolve_ksv_path(raw: str) -> Path:
    cand = Path(raw)
    if cand.is_file():
        return cand.resolve()
    in_client = CLIENT_DIR / raw
    if in_client.is_file():
        return in_client.resolve()
    return cand


class Server:
    """Batched server for the positional arguments of bench/env-server.ts."""

    def __init__(self, argv: list[str], *, init_batch: bool = True):
        # Positional arguments from the training worker:
        # [0:track, 1:param, 2:nArg, 3:seedArg, 4:mode, 5:repeatArg, 6:maxArg,
        #  7:officialArg, 8:lapsArg, 9:gaugeArg, 10:flyingArg, 11:wallArg,
        #  12:startSectionArg, 13:kartArg, 14:localWallArg, 15:localStartArg,
        #  16:localEndArg, 17:equalBranchesArg, 18:wallSpeedArg, 19:finishArg,
        #  20:driftGuardArg, 21:miniBoostRewardArg, 22:lowSpeedExceedRewardArg,
        #  23:reverseStartArg, 24:shortcutRewardArg, 25:shortcutPenaltyArg,
        #  26:shortcutPracticeArg, 27:shortcutWallsArg, 28:raceBoosterArg,
        #  29:raceSpeedArg, 30:raceVersionArg, 31:ksvReferenceArg,
        #  32:ksvTimeRewardArg, 33:ksvRouteRewardArg, 34:virtualWallsArg,
        #  35:kartBuildArg, 36..38:training options, 39:physicsVersion]
        self.track = _arg(argv, 0, "village_I04") or "village_I04"
        self.physics_version = worker_physics_version(argv)
        self.track_id = strip_track_id(self.track)
        self.base_track_id = check_track_supported(self.track)

        self.param = _arg(argv, 1, "practiceV1-param.xml") or "practiceV1-param.xml"
        self.finish_aware = True
        self.obs_dim = OBS_DIM
        self.n = _js_int(_arg(argv, 2), 8)
        self.seed = _js_int(_arg(argv, 3), 1)
        self.mode = _arg(argv, 4, "train") or "train"
        self.eval_mode = self.mode == "eval"
        self.repeat = _js_int(_arg(argv, 5), 2)
        self.max_steps = _js_int(_arg(argv, 6), 1000)
        self.official = 1.0 if self.eval_mode else _js_num(_arg(argv, 7), 0.25)
        self.laps = _js_int(_arg(argv, 8), 2) if (self.eval_mode or self.finish_aware) else 1_000_000
        self.gauge_reward = _js_num(_arg(argv, 9), 0.0)
        self.flying = _arg(argv, 10) == "1"
        wall_arg = _arg(argv, 11)
        self.wall_penalty = WALL_PENALTY_M if wall_arg is None else _js_num(wall_arg, WALL_PENALTY_M)
        start_sec = _js_int(_arg(argv, 12), -1)
        self.start_section = start_sec if start_sec >= 0 else None

        kart_explicit = 13 < len(argv)
        self.kart = _js_int(_arg(argv, 13), 0)
        self.local_wall_penalty = _js_num(_arg(argv, 14), 0.0)
        self.local_section_start = _js_int(_arg(argv, 15), -1)
        self.local_section_end = _js_int(_arg(argv, 16), -1)
        self.equal_branches = _arg(argv, 17) == "1"
        self.wall_speed_penalty = _js_num(_arg(argv, 18), 0.0)
        _finish_arg = _arg(argv, 19)  # positional slot 19 (finishAware is always True, matching env-server.ts:21)
        self.finish_drift_guard = _arg(argv, 20) != "0"
        self.mini_boost_reward = _js_num(_arg(argv, 21), 0.0)
        self.low_speed_exceed_reward = _js_num(_arg(argv, 22), 0.0)
        self.reverse_start = _arg(argv, 23) == "1"
        self.shortcut_reward = _js_num(_arg(argv, 24), 0.0)
        self.shortcut_penalty = _js_num(_arg(argv, 25), 0.0)
        self.shortcut_practice = _js_num(_arg(argv, 26), 0.0)
        self.shortcut_walls = (_arg(argv, 27) == "1") and (self.mode != "eval")
        self.race_booster = _arg(argv, 28) == "1"
        self.race_speed = _js_int(_arg(argv, 29), 7)
        self.race_version = _arg(argv, 30) or "国服"
        ksv_ref_arg = _arg(argv, 31) or ""
        self.ksv_time_reward = _js_num(_arg(argv, 32), 0.0)
        self.ksv_route_reward = _js_num(_arg(argv, 33), 0.0)
        self.virtual_walls = _arg(argv, 34) or ""
        self.kart_build = _arg(argv, 35) or ""
        self.arc_waste_penalty = 0.0 if self.eval_mode else _js_num(_arg(argv, 36), 0.0)
        self.drift_overflow_penalty = 0.0 if self.eval_mode else _js_num(_arg(argv, 37), 0.0)
        self.nitro_idle_penalty = 0.0 if self.eval_mode else _js_num(_arg(argv, 38), 0.0)

        exp_raw = os.environ.get("KART_EXPERIMENTAL_ROUTE_SURFACES", "")
        self.allow_route_surfaces = [s for s in exp_raw.split(",") if s]
        if self.allow_route_surfaces and self.mode not in ("bench", "experiment"):
            raise SystemExit("experimental route surfaces require isolated bench or experiment mode")

        if self.equal_branches and self.base_track_id.lower() != "village_i02":
            raise SystemExit("Equal branch progress is currently enabled only for village_I02")

        self.ksv_reference: KsvReference | None = None
        if ksv_ref_arg:
            try:
                self.ksv_reference = KsvReference.from_source(_resolve_ksv_path(ksv_ref_arg))
            except (OSError, ValueError) as exc:
                raise SystemExit(str(exc)) from exc
            if self.ksv_reference is not None and self.ksv_reference.track.lower() != self.base_track_id.lower():
                raise SystemExit(f"KSV reference is for {self.ksv_reference.track}, not {self.base_track_id}")
        if self.ksv_reference is None and (self.ksv_time_reward > 0 or self.ksv_route_reward > 0):
            raise SystemExit("KSV reward weights were set without a reference file")

        self.rng = Mulberry32(self.seed)

        try:
            self.assets = ensure_gpu_assets(
                self.track,
                param=self.param,
                physics_version=self.physics_version,
                kart=self.kart,
                kart_explicit=kart_explicit,
                kart_build=self.kart_build,
                race_booster=self.race_booster,
                race_speed=self.race_speed,
                race_version=self.race_version,
                laps=self.laps,
                equal_branches=self.equal_branches,
                shortcut_walls=self.shortcut_walls,
                virtual_walls=self.virtual_walls,
                allow_route_surfaces=self.allow_route_surfaces,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            raise SystemExit(str(exc)) from exc

        self.trace = self.assets.init
        self.meta = TrackMeta(self.assets.meta)
        self.meta.lap_target = self.laps
        self.scene = Scene(self.assets.tris, self.assets.cells)
        self.scene.physics_version = self.physics_version
        self.grid = RayGrid(self.assets.tris, self.assets.cells, physics_version=self.physics_version)
        self.options = RlOptions(
            physics_version=self.physics_version,
            repeat=self.repeat,
            max_steps=self.max_steps,
            official_prob=self.official,
            laps=self.laps,
            seed=self.seed,
            rng=self.rng.random,
            gauge_reward=self.gauge_reward,
            flying_start=self.flying,
            wall_penalty=self.wall_penalty,
            start_section=self.start_section,
            kart=self.kart,
            kart_build=self.kart_build,
            race_booster=self.race_booster,
            race_speed=self.race_speed,
            race_version=self.race_version,
            local_wall_penalty=self.local_wall_penalty,
            local_section_start=self.local_section_start,
            local_section_end=self.local_section_end,
            equal_branches=self.equal_branches,
            wall_speed_penalty=self.wall_speed_penalty,
            finish_aware=self.finish_aware,
            finish_drift_guard=self.finish_drift_guard,
            mini_boost_reward=self.mini_boost_reward,
            low_speed_exceed_reward=self.low_speed_exceed_reward,
            reverse_start=self.reverse_start,
            shortcut_reward=self.shortcut_reward,
            shortcut_penalty=self.shortcut_penalty,
            shortcut_practice=self.shortcut_practice,
            shortcut_walls=self.shortcut_walls,
            ksv_reference=self.ksv_reference,
            ksv_time_reward=self.ksv_time_reward,
            ksv_route_reward=self.ksv_route_reward,
            virtual_walls=self.virtual_walls,
            arc_waste_penalty=self.arc_waste_penalty,
            drift_overflow_penalty=self.drift_overflow_penalty,
            nitro_idle_penalty=self.nitro_idle_penalty,
        )
        if init_batch:
            try:
                from .gpu_batch import GpuBatch
            except ImportError:
                from gpu_batch import GpuBatch  # type: ignore
            self.batch = GpuBatch(self.trace, self.meta, self.scene, self.grid, self.options, self.n)
        else:
            self.batch = None

    def _shortcut_summary(self) -> str:
        refs = getattr(self.batch, "refs", None)
        if not refs:
            return ""
        entries: dict[int, int] = {}
        choices: dict[int, int] = {}
        for ref in refs:
            for sec, cnt in getattr(ref, "shortcut_entries", {}).items():
                entries[sec] = entries.get(sec, 0) + cnt
            for sec, cnt in getattr(ref, "shortcut_choices", {}).items():
                choices[sec] = choices.get(sec, 0) + cnt
        if not choices:
            return ""
        forks = {
            int(f["section"]): int(f["preferred"])
            for f in (self.meta.info.get("shortcutForks") or [])
        }
        return ",".join(
            f"{sec}>{forks.get(sec)}:{entries.get(sec, 0)}/{cnt}"
            for sec, cnt in choices.items()
        )

    def _episode_tail_row(self, i: int, reward: float, done: int) -> tuple[float, float, float, float, float, float]:
        last_tail = getattr(self.batch, "last_tail", None)
        if last_tail is not None:
            row = last_tail[i]
            return (float(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5]))
        ref = self.batch.refs[i]
        if done:
            return (
                float(reward),
                float(done),
                float(getattr(ref, "ep_outcome", ref.outcome)),
                float(getattr(ref, "ep_progress", ref.progress)),
                float(getattr(ref, "ep_steps", ref.steps)),
                float(getattr(ref, "ep_race_ms", ref.race_ms)),
            )
        return (
            float(reward),
            float(done),
            float(ref.outcome),
            float(ref.progress),
            float(ref.steps),
            float(ref.race_ms),
        )

    def bench(self) -> int:
        starts = self.meta.info.get("starts") or []
        print(
            f"RESULT track={self.track} sections={len(self.meta.sections)} "
            f"lapLength={self.meta.lap_length:.0f} m validStarts={len(starts)} "
            f"obsDim={OBS_DIM} nActions={N_ACTIONS}",
            flush=True,
        )
        if self.ksv_reference is not None:
            print(
                f"KSVREF track={self.ksv_reference.track} "
                f"time={self.ksv_reference.time_ms / 1000.0:.3f} s "
                f"finish={self.ksv_reference.finish_progress:.0f} m "
                f"pace={self.ksv_reference.finish_speed:.1f} m/s",
                flush=True,
            )
        forks = self.meta.info.get("shortcutForks") or []
        if forks:
            print(
                "SHORTCUTS " + ",".join(f"{f['section']}>{f['preferred']}" for f in forks),
                flush=True,
            )
        self.batch.reset()
        rng = self.rng
        outcomes = [0] * 6
        steps = episodes = bad = 0
        total_progress = 0.0
        ksv_sum = 0.0
        ksv_pace = 0
        ksv_line = 0
        started = time.monotonic()
        while time.monotonic() - started < 8.0:
            actions = np.array(
                [
                    encode_action((
                        int(math.floor(rng.random() * 4.0)),
                        1 if rng.random() < 0.85 else int(math.floor(rng.random() * 3.0)),
                        1 if rng.random() < 0.1 else 0,
                        1 if rng.random() < 0.05 else 0,
                        1 if rng.random() < 0.03 else 0,
                    ))
                    for _ in range(self.n)
                ],
                dtype=np.uint8,
            )
            rewards, dones, finals, nexts = self.batch.step(actions)
            steps += self.n
            if not np.isfinite(rewards).all() or not np.isfinite(nexts).all():
                bad += 1
            refs = getattr(self.batch, "refs", None)
            if refs:
                for ref in refs:
                    ksv_sum += getattr(ref, "ksv_reward", 0.0)
                    ksv_pace += 1 if getattr(ref, "ksv_pace_on", False) else 0
                    ksv_line += 1 if getattr(ref, "ksv_line_on", False) else 0
            for i, done in enumerate(dones):
                if done:
                    _, _, out_code, prog, _, _ = self._episode_tail_row(i, float(rewards[i]), int(done))
                    episodes += 1
                    outcomes[int(out_code)] += 1
                    total_progress += prog
        sec = time.monotonic() - started
        print(
            f"RESULT decisions={steps} in {sec:.1f} s = {steps / sec:.0f}/s "
            f"({steps / sec * self.repeat * 0.016:.0f}x real time) "
            f"episodes={episodes} meanProgress={total_progress / max(1, episodes):.0f} m "
            f"nonFiniteBatches={bad}",
            flush=True,
        )
        if self.ksv_reference is not None:
            print(
                f"KSVREWARD mean={ksv_sum / max(1, steps):.5f} per decision  "
                f"pace={100.0 * ksv_pace / max(1, steps):.1f}% "
                f"line={100.0 * ksv_line / max(1, steps):.1f}%",
                flush=True,
            )
        print(
            "RESULT outcomes finished/fell/stuck/noProgress/truncated="
            + "/".join(str(x) for x in outcomes[1:]),
            flush=True,
        )
        shortcuts = self._shortcut_summary()
        if shortcuts:
            print(f"RESULT shortcutEntries={shortcuts}", flush=True)
        dt = self.batch.device.timings
        batches = max(1, steps // max(1, self.n))
        print(
            "RESULT_GPU "
            f"pose_ms={1000 * dt['pose'] / batches:.3f} "
            f"query_ms={1000 * dt['query'] / batches:.3f} "
            f"stage_ms={1000 * dt['stage'] / batches:.3f} "
            f"replay_ms={1000 * dt['replay'] / batches:.3f} "
            f"sync_ms={1000 * self.batch.timings.get('sync', 0.0) / batches:.3f} "
            f"vehicle_ms={1000 * self.batch.timings.get('vehicle', 0.0) / batches:.3f} "
            f"control_ms={1000 * self.batch.timings.get('control', 0.0) / batches:.3f} "
            f"obs_ms={1000 * self.batch.timings.get('observe', 0.0) / batches:.3f} "
            f"finish_ms={1000 * self.batch.timings.get('finish', 0.0) / batches:.3f} "
            f"step_ms={1000 * self.batch.timings.get('step', 0.0) / batches:.3f}",
            flush=True,
        )
        refs = getattr(self.batch, "refs", None)
        if refs and refs[0].timings is not None:
            obs = sum(ref.timings["observe"] for ref in refs)
            print(f"RESULT_REF observe_ms={1000 * obs / max(1, steps):.3f}", flush=True)
        return 0

    def serve(self) -> int:
        profiling = bool(os.environ.get("KART_PROFILE"))
        stats = {"batches": 0, "read": 0.0, "reset": 0.0, "step": 0.0, "pack": 0.0, "write": 0.0}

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
                file=sys.stderr,
                flush=True,
            )
            print(
                "PROFILE_ENV "
                f"step_ms={1000 * timing.get('step', 0.0) / decisions:.3f} "
                f"physics_ms={1000 * timing.get('physics', 0.0) / decisions:.3f} "
                f"reset_ms={1000 * timing.get('reset', 0.0) / decisions:.3f}",
                file=sys.stderr,
                flush=True,
            )

        header = struct.pack("<4siiif", b"KRL1", self.n, OBS_DIM, N_ACTIONS, float(self.meta.lap_length))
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
            step_out[: self.n * OBS_DIM] = np.asarray(nexts, dtype=np.float32).reshape(-1)
            step_out[self.n * OBS_DIM : tail_base] = np.asarray(finals, dtype=np.float32).reshape(-1)
            last_tail = getattr(self.batch, "last_tail", None)
            if last_tail is not None:
                step_out[tail_base:] = np.asarray(last_tail, dtype=np.float32).reshape(-1)
            else:
                for i in range(self.n):
                    at = tail_base + i * 6
                    step_out[at : at + 6] = self._episode_tail_row(i, float(rewards[i]), int(dones[i]))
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
        shortcuts = self._shortcut_summary()
        print(f"RESULT shortcutEntries={shortcuts or 'none'}", file=sys.stderr, flush=True)
        return 0


def main() -> int:
    server = Server(sys.argv[1:])
    return server.bench() if server.mode == "bench" else server.serve()


if __name__ == "__main__":
    raise SystemExit(main())
