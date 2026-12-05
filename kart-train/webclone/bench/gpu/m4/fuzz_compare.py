"""Generate a random/cruise trace and compare JS, M1 CPU and GPU replays."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GPU = HERE.parent
REPO = GPU.parents[2]
CLIENT = REPO / "webclone" / "KartSim-src" / "client"
SOURCE = GPU / "trace_substep.ts"
HASH = re.compile(r"trajectory hash ([0-9a-f]+)")


def run(command, cwd, timeout):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=timeout)
    print(f"$ {' '.join(str(part) for part in command)}", flush=True)
    print(result.stdout, end="", flush=True)
    if result.stderr:
        print(result.stderr, end="", flush=True)
    return result


def build_and_generate(args, node: str) -> None:
    shutil.copyfile(SOURCE, CLIENT / "_trace_substep.ts")
    result = run([node, "esbuild-bench.mjs", "_trace_substep.ts", "_trace_substep.mjs"],
                 CLIENT, args.timeout)
    if result.returncode:
        raise SystemExit("trace_substep build failed")
    result = run([node, "_trace_substep.mjs", args.map, args.trace, str(args.decisions),
                  args.profile, str(args.seed)], CLIENT, args.timeout)
    if result.returncode:
        raise SystemExit("trace generation failed")


def hashes(output: str) -> tuple[str, str]:
    found = HASH.findall(output)
    return (found[-2], found[-1]) if len(found) >= 2 else ("", "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--map", default="village_I04")
    parser.add_argument("--trace", default="fuzz-trace.json")
    parser.add_argument("--decisions", type=int, default=1000)
    parser.add_argument("--profile", choices=("fuzz", "cruise", "harsh", "lap"), default="fuzz")
    parser.add_argument("--seed", type=int, default=12345)
    parser.add_argument("--reuse-trace", action="store_true")
    parser.add_argument("--node", default="")
    parser.add_argument("--frames", type=int, default=0)
    parser.add_argument("--live-limit", type=int, default=0,
                        help="substeps for the live-query gate (0 = off)")
    parser.add_argument("--tris", default="")
    parser.add_argument("--cells", default="")
    parser.add_argument("--require-lap", action="store_true")
    parser.add_argument("--timeout", type=float, default=3600.0)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()

    node = args.node or shutil.which("node") or r"E:\scoop\apps\nodejs-lts\current\node.exe"
    if not args.reuse_trace:
        build_and_generate(args, node)
    trace = Path(args.trace)
    if not trace.is_absolute():
        trace = (GPU / trace).resolve()
    data = json.loads(trace.read_text(encoding="utf-8"))
    race = data.get("race") or {}
    ends = sum(1 for frame in data["frames"] if frame.get("kind") == "end")
    print(f"TRACE substeps={len(data['substeps'])} frames={len(data['frames'])} "
          f"used={race.get('used')} ended={race.get('ended')} "
          f"outcome={race.get('outcome')} progress={race.get('progress'):.2f} m",
          flush=True)
    if len(data["substeps"]) != ends * 8:
        print(f"TRACE inconsistent: substeps={len(data['substeps'])} "
              f"ends={ends} expected={ends * 8} (auto-reset frames are not replayable)",
              flush=True)
        return 1

    cpu = run([args.python, "runcheck.py", str(trace)] +
              (["--frames", str(args.frames)] if args.frames else []),
              GPU, args.timeout)
    gpu = run([args.python, "m4/run_frame.py", str(trace), "--frames",
               str(args.frames or 0)], GPU, args.timeout)
    cpu_js, cpu_py = hashes(cpu.stdout)
    gpu_js, gpu_py = hashes(gpu.stdout)
    cpu_ok = cpu.returncode == 0 and bool(cpu_js) and cpu_js == cpu_py
    gpu_ok = gpu.returncode == 0 and bool(gpu_js) and gpu_js == gpu_py
    cross_ok = bool(cpu_py) and cpu_py == gpu_py
    live_ok = True
    if args.live_limit:
        if not args.tris or not args.cells:
            raise SystemExit("--live-limit needs --tris and --cells")
        live = run([args.python, "m4/check_live_queries.py", str(trace),
                    "--tris", args.tris, "--cells", args.cells,
                    "--limit", str(args.live_limit)], GPU, args.timeout)
        live_ok = live.returncode == 0
    lap_ok = True
    if args.require_lap:
        lap_ok = race.get("ended") == 1 and race.get("outcome") == 1
    print(f"FUZZ cpu_js={cpu_js} cpu_py={cpu_py} gpu_py={gpu_py} "
          f"cpu_ok={cpu_ok} gpu_ok={gpu_ok} cross_ok={cross_ok} "
          f"live_ok={live_ok} lap_ok={lap_ok}", flush=True)
    return 0 if (cpu_ok and gpu_ok and cross_ok and live_ok and lap_ok) else 1


if __name__ == "__main__":
    sys.exit(main())
