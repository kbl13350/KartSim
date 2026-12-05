"""Run the real PPO trainer against the Python KRL1 env server and report E2E FPS."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "webclone" / "bench" / "gpu" / "m4"))

from proc_stats import Monitor, print_summary  # noqa: E402


ROUND = re.compile(
    r"round\s+(\d+)\s+decisions=\s*([0-9.]+)M\s+fps=\s*([0-9.]+).*?"
    r"entropy=([0-9.]+)\s+kl=([0-9.]+).*?"
    r"sim=(\d+)%\s+update=(\d+)%(?:\s+machineCpu=(\d+)%)?")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--map", default="village_I04")
    parser.add_argument("--name", default="stress-smoke")
    parser.add_argument("--hours", type=float, default=0.02)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--envs", type=int, default=4)
    parser.add_argument("--rollout", type=int, default=16)
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--laps", type=int, default=2)
    parser.add_argument("--official", type=float, default=0.25)
    parser.add_argument("--eval-every", type=int, default=1_000_000)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--torch-threads", type=int, default=2)
    parser.add_argument("--server-command", default="",
                        help="overrides KART_ENV_SERVER (default: Python rl_server.py)")
    parser.add_argument("--trace", default="")
    parser.add_argument("--meta", default="")
    parser.add_argument("--tris", default="")
    parser.add_argument("--cells", default="")
    parser.add_argument("--monitor-seconds", type=float, default=5.0)
    parser.add_argument("--csv", default="")
    parser.add_argument("--min-fps", type=float, default=0.0)
    parser.add_argument("--max-rss-growth-mb", type=float, default=0.0)
    parser.add_argument("--max-gpu-growth-mb", type=float, default=0.0)
    parser.add_argument("--dry-run", action="store_true")
    args, extra = parser.parse_known_args()

    env = os.environ.copy()
    for name, value in (("KART_GPU_TRACE", args.trace), ("KART_GPU_META", args.meta),
                        ("KART_GPU_TRIS", args.tris), ("KART_GPU_CELLS", args.cells)):
        if value:
            env[name] = value
        elif not env.get(name):
            parser.error(f"{name} is required (pass --trace/--meta/--tris/--cells)")
    server = args.server_command or (
        f'"{sys.executable}" "{REPO / "webclone" / "bench" / "gpu" / "m4" / "rl_server.py"}"')
    env["KART_ENV_SERVER"] = server
    env["PYTHONIOENCODING"] = "utf-8"

    command = [
        sys.executable, "-u", str(HERE / "train.py"),
        "--map", args.map, "--name", args.name, "--hours", str(args.hours),
        "--workers", str(args.workers), "--envs", str(args.envs),
        "--rollout", str(args.rollout), "--repeat", str(args.repeat),
        "--laps", str(args.laps), "--official", str(args.official),
        "--eval-every", str(args.eval_every), "--device", args.device,
        "--torch-threads", str(args.torch_threads),
        *extra,
    ]
    print("COMMAND " + " ".join(command), flush=True)
    print(f"KART_ENV_SERVER={server}", flush=True)
    if args.dry_run:
        return 0

    process = subprocess.Popen(command, cwd=REPO, env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                               errors="replace", bufsize=1)
    assert process.stdout is not None
    rounds: list[dict] = []
    output: list[str] = []
    lock = threading.Lock()

    def pump() -> None:
        for line in process.stdout:
            print(line, end="", flush=True)
            with lock:
                output.append(line)
            match = ROUND.search(line)
            if match:
                rounds.append({
                    "round": int(match.group(1)),
                    "decisions_m": float(match.group(2)),
                    "fps": float(match.group(3)),
                    "entropy": float(match.group(4)),
                    "kl": float(match.group(5)),
                    "sim": int(match.group(6)),
                    "update": int(match.group(7)),
                    "cpu": int(match.group(8)) if match.group(8) else None,
                })

    thread = threading.Thread(target=pump, daemon=True)
    thread.start()
    csv_path = args.csv or str(HERE / "runs" / args.name / "stress-memory.csv")
    monitor = Monitor(process.pid, csv_path, args.monitor_seconds)
    started = time.monotonic()
    while process.poll() is None:
        monitor.sample(0)
        time.sleep(0.5)
    elapsed = time.monotonic() - started
    monitor.sample(0, force=True)
    thread.join(timeout=5)
    summary = monitor.summary()
    monitor.close()

    progress = HERE / "runs" / args.name / "progress.csv"
    last = {}
    if progress.exists():
        with progress.open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
        if rows:
            last = rows[-1]
    print(f"RESULT exit={process.returncode} seconds={elapsed:.2f} rounds={len(rounds)} "
          f"last_fps={last.get('fps', '0')} decisions={last.get('decisions', '0')}",
          flush=True)
    if rounds:
        fps = [row["fps"] for row in rounds]
        sim = [row["sim"] for row in rounds]
        update = [row["update"] for row in rounds]
        print(f"E2E mean_fps={sum(fps) / len(fps):.1f} "
              f"min_fps={min(fps):.1f} max_fps={max(fps):.1f} "
              f"sim={sum(sim) / len(sim):.1f}% update={sum(update) / len(update):.1f}%",
              flush=True)
        print(f"LAST entropy={last.get('entropy')} kl={last.get('kl')} "
              f"value_loss={last.get('value_loss')} episode_m={last.get('episode_m')}",
              flush=True)
    print_summary(summary)

    failed = process.returncode != 0
    if args.min_fps and rounds and sum(r["fps"] for r in rounds) / len(rounds) < args.min_fps:
        failed = True
    if args.max_rss_growth_mb:
        failed |= summary.get("rss_growth_mb", 0) > args.max_rss_growth_mb
    if args.max_gpu_growth_mb:
        failed |= summary.get("gpu_growth_mb", 0) > args.max_gpu_growth_mb
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
