"""Soak-test the KRL1 env server with a random policy for a long run."""

from __future__ import annotations

import argparse
import os
import struct
import subprocess
import sys
import time
from array import array
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
GPU = HERE.parent
sys.path[:0] = [str(GPU), str(GPU / "m2"), str(GPU / "m3"), str(HERE)]

from proc_stats import Monitor, print_summary  # noqa: E402


def read_exact(stream, size: int) -> bytes:
    chunks, got = [], 0
    while got < size:
        data = stream.read(size - got)
        if not data:
            raise RuntimeError(f"env server closed after {got}/{size} bytes")
        chunks.append(data)
        got += len(data)
    return b"".join(chunks)


def percentile(values: array, fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--map", default="village_I04")
    parser.add_argument("--param", default="practiceV1-param.xml")
    parser.add_argument("--envs", type=int, default=16)
    parser.add_argument("--seed", type=int, default=424242)
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--laps", type=int, default=2)
    parser.add_argument("--official", type=float, default=0.25)
    parser.add_argument("--max-steps", type=int, default=1000)
    parser.add_argument("--decisions", type=int, default=1_000_000,
                        help="total decisions across all envs")
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--max-minutes", type=float, default=0.0)
    parser.add_argument("--log-every", type=float, default=10.0,
                        help="seconds between progress lines")
    parser.add_argument("--csv", default="stress-rl-server.csv")
    parser.add_argument("--trace", default="")
    parser.add_argument("--meta", default="")
    parser.add_argument("--tris", default="")
    parser.add_argument("--cells", default="")
    parser.add_argument("--max-rss-growth-mb", type=float, default=0.0)
    parser.add_argument("--max-gpu-growth-mb", type=float, default=0.0)
    args = parser.parse_args()

    env = os.environ.copy()
    for name, value in (("KART_GPU_TRACE", args.trace), ("KART_GPU_META", args.meta),
                        ("KART_GPU_TRIS", args.tris), ("KART_GPU_CELLS", args.cells)):
        if value:
            env[name] = value
        elif not env.get(name):
            parser.error(f"{name} is required (pass the matching --trace/--meta/"
                         f"--tris/--cells option or set it)")

    command = [sys.executable, str(HERE / "rl_server.py"), args.map, args.param,
               str(args.envs), str(args.seed), "train", str(args.repeat),
               str(args.max_steps), str(args.official), str(args.laps)]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=None, env=env)
    monitor = Monitor(process.pid, args.csv)
    outcomes = [0] * 6
    rewards: list[float] = []
    progress: list[float] = []
    latencies = array("f")
    decisions = episodes = nonfinite = 0
    started = last_log = time.monotonic()
    try:
        header = read_exact(process.stdout, 20)
        magic, count, obs_dim, actions, lap = struct.unpack("<4siiif", header)
        if magic != b"KRL1":
            raise RuntimeError(f"bad header {header!r}")
        if count != args.envs:
            raise RuntimeError(f"server envs={count}, asked {args.envs}")
        print(f"START envs={count} obs={obs_dim} actions={actions} lap={lap:.0f} "
              f"repeat={args.repeat} decisions={args.decisions}", flush=True)
        rng = np.random.default_rng(args.seed)
        process.stdin.write(b"R")
        process.stdin.flush()
        reset = np.frombuffer(read_exact(process.stdout, count * obs_dim * 4),
                              dtype=np.float32)
        if not np.isfinite(reset).all():
            raise RuntimeError("non-finite reset observation")
        monitor.sample(0, force=True)
        step_bytes = count * (2 * obs_dim + 6) * 4

        while decisions < args.decisions:
            if args.max_minutes and time.monotonic() - started >= args.max_minutes * 60:
                break
            actions_batch = rng.integers(0, actions, size=count, dtype=np.uint8)
            tick = time.perf_counter()
            process.stdin.write(b"S" + actions_batch.tobytes())
            process.stdin.flush()
            data = np.frombuffer(read_exact(process.stdout, step_bytes),
                                 dtype=np.float32).reshape(count, 2 * obs_dim + 6)
            latency = time.perf_counter() - tick
            if decisions >= args.warmup:
                latencies.append(latency)
            if not np.isfinite(data).all():
                nonfinite += 1
            tail = data[:, 2 * obs_dim:]
            done = tail[:, 1] != 0
            if done.any():
                for row in tail[done]:
                    outcome = int(row[2])
                    if 0 <= outcome < len(outcomes):
                        outcomes[outcome] += 1
                    progress.append(float(row[3]))
                    rewards.append(float(row[0]))
                episodes += int(done.sum())
            decisions += count
            monitor.sample(decisions)
            now = time.monotonic()
            if now - last_log >= args.log_every:
                last_log = now
                rate = decisions / max(1e-9, now - started)
                print(f"PROGRESS decisions={decisions} envs={count} "
                      f"decisions/s={rate:.0f} episodes={episodes} "
                      f"nonFinite={nonfinite}", flush=True)
    except KeyboardInterrupt:
        print("INTERRUPTED", flush=True)
    except Exception as error:
        print(f"ERROR {type(error).__name__}: {error}", flush=True)
        return 1
    finally:
        # Sample while the server is still alive: its RSS disappears on exit.
        try:
            monitor.sample(decisions, force=True)
        except Exception as error:
            print(f"WARN final memory sample failed: {error}", flush=True)
        try:
            process.stdin.write(b"Q")
            process.stdin.flush()
            process.wait(timeout=10)
        except Exception:
            process.kill()
        elapsed = time.monotonic() - started
        summary = monitor.summary()
        monitor.close()
        if decisions:
            env_decisions = decisions
            print(f"RESULT decisions={decisions} envs={count} seconds={elapsed:.2f} "
                  f"decisions_per_s={decisions / max(elapsed, 1e-9):.0f} "
                  f"env_decisions_per_s={env_decisions / max(elapsed, 1e-9):.0f} "
                  f"physics_substeps_per_s="
                  f"{env_decisions * args.repeat * 8 / max(elapsed, 1e-9):.0f} "
                  f"episodes={episodes} nonFinite={nonfinite}", flush=True)
            print("OUTCOMES " + " ".join(
                f"{name}={outcomes[index]}"
                for index, name in enumerate(
                    ("none", "finished", "fell", "stuck", "noProgress", "truncated"))),
                flush=True)
            if progress:
                print(f"EPISODE mean_progress_m={np.mean(progress):.1f} "
                      f"mean_reward={np.mean(rewards):.4f}", flush=True)
            if latencies:
                print(f"LATENCY p50={percentile(latencies, 0.50) * 1000:.2f}ms "
                      f"p95={percentile(latencies, 0.95) * 1000:.2f}ms "
                      f"p99={percentile(latencies, 0.99) * 1000:.2f}ms "
                      f"max={max(latencies) * 1000:.2f}ms", flush=True)
            print_summary(summary)
            failed = bool(nonfinite)
            if args.max_rss_growth_mb:
                failed |= summary.get("rss_growth_mb", 0) > args.max_rss_growth_mb
            if args.max_gpu_growth_mb:
                failed |= summary.get("gpu_growth_mb", 0) > args.max_gpu_growth_mb
            return 1 if failed else 0
        return 1


if __name__ == "__main__":
    sys.exit(main())
