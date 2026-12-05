"""Measure independent learners together, with a common start after warm-up."""
import csv
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path


def gpu_snapshot():
    executable = shutil.which("nvidia-smi")
    if not executable:
        return []
    try:
        result = subprocess.run(
            [executable, "--query-gpu=index,name,utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3)
        if result.returncode:
            return []
        rows = []
        for row in csv.reader(result.stdout.splitlines()):
            if len(row) != 5:
                continue
            index, name, usage, used, total = [value.strip() for value in row]
            number = lambda value: int(value) if value.isdigit() else None
            rows.append({"index": index, "name": name, "utilization_percent": number(usage),
                         "memory_used_mb": number(used), "memory_total_mb": number(total)})
        return rows
    except (OSError, subprocess.SubprocessError):
        return []


def read_progress(folder):
    path = folder / "progress.csv"
    if not path.exists():
        return []
    try:
        return list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))
    except (OSError, ValueError):
        return []


def benchmark(args, here):
    name = args.name or args.map
    folder = here / "runs" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.json").write_text(json.dumps(vars(args), indent=1), encoding="utf-8")
    barrier = folder / "START"
    barrier.unlink(missing_ok=True)
    argv = []
    source = iter(sys.argv[1:])
    for arg in source:
        if arg in ("--benchmark-copies", "--name"):
            next(source)
        elif not arg.startswith(("--benchmark-copies=", "--name=")):
            argv.append(arg)
    copies = []
    try:
        hardware = gpu_snapshot()
        print("BENCHMARK GPUs " + json.dumps(hardware), flush=True)
        for index in range(args.benchmark_copies):
            child = folder / f"copy-{index + 1}"
            child.mkdir(exist_ok=True)
            (child / "READY").unlink(missing_ok=True)
            (child / "STOP").unlink(missing_ok=True)
            output = open(child / "log.txt", "wb")
            try:
                process = subprocess.Popen([sys.executable, "-u", "train.py", *argv, "--name", f"{name}/copy-{index + 1}"],
                                           cwd=here, stdout=output, stderr=subprocess.STDOUT,
                                           env={**os.environ, "KART_BENCH_BARRIER": str(barrier.resolve())})
            except BaseException:
                output.close()
                raise
            copies.append((process, child, output))
        print(f"BENCHMARK starting {len(copies)} independent trainings; waiting for all to warm up", flush=True)
        deadline = time.monotonic() + 180
        while not all((child / "READY").exists() for _, child, _ in copies):
            if any(process.poll() is not None for process, _, _ in copies):
                raise RuntimeError("a training exited before warm-up completed")
            if time.monotonic() >= deadline or (folder / "STOP").exists():
                raise RuntimeError("benchmark warm-up timed out or was stopped")
            time.sleep(0.5)
        barrier.touch()
        started = time.monotonic()
        print("BENCHMARK all trainings started together", flush=True)
        gpu_samples, next_gpu_sample = [], 0
        with open(folder / "progress.csv", "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["round", "decisions", "hours", "fps"])
            stop_at = None
            while any(process.poll() is None for process, _, _ in copies):
                if any(process.poll() not in (None, 0) for process, _, _ in copies):
                    raise RuntimeError("a benchmark training failed; see its child log")
                if (folder / "STOP").exists():
                    stop_at = stop_at or time.monotonic()
                    for _, child, _ in copies:
                        (child / "STOP").touch()
                    if time.monotonic() - stop_at >= 45:
                        raise RuntimeError("benchmark training did not stop in time")
                if time.monotonic() >= next_gpu_sample:
                    gpu_samples.extend(gpu_snapshot())
                    next_gpu_sample = time.monotonic() + 15
                rows = [read_progress(child) for _, child, _ in copies]
                last = [r[-1] for r in rows if r]
                decisions = sum(int(r["decisions"]) for r in last)
                fps = sum(float(r["fps"]) for r in last)
                writer.writerow([min((len(r) for r in rows), default=0), decisions,
                                 (time.monotonic() - started) / 3600, fps])
                handle.flush()
                print(f"BENCHMARK active={sum(p.poll() is None for p, _, _ in copies)} "
                      f"total_fps={fps:.0f} total_decisions={decisions}", flush=True)
                time.sleep(5)
        summaries = []
        for process, child, _ in copies:
            rows = read_progress(child)
            steady = rows[3:] or rows
            median = statistics.median(float(r["fps"]) for r in steady) if steady else 0
            text = (child / "log.txt").read_text(encoding="utf-8", errors="replace")
            loads = [int(v) for v in re.findall(r"machineCpu=(\d+)%", text)]
            device = re.search(r"\bdevice=(\S+)", text)
            result = {"copy": child.name, "exit": process.returncode, "rounds": len(rows),
                      "median_fps": round(median), "decisions": int(rows[-1]["decisions"]) if rows else 0,
                      "device": device.group(1) if device else None,
                      "machine_cpu_median": statistics.median(loads) if loads else None}
            summaries.append(result)
            print("BENCHMARK COPY " + json.dumps(result), flush=True)
        summary = {"copies": summaries, "total_median_fps": sum(s["median_fps"] for s in summaries),
                   "common_wall_seconds": round(time.monotonic() - started, 2)}
        summary["gpus"] = []
        for gpu in hardware:
            samples = [sample for sample in gpu_samples if sample["index"] == gpu["index"]]
            usage = [sample["utilization_percent"] for sample in samples if sample["utilization_percent"] is not None]
            memory = [sample["memory_used_mb"] for sample in samples if sample["memory_used_mb"] is not None]
            summary["gpus"].append({**gpu, "samples": len(samples),
                                    "utilization_median_percent": statistics.median(usage) if usage else None,
                                    "sampled_memory_used_max_mb": max(memory) if memory else None})
        (folder / "config.json").write_text(json.dumps({**vars(args), "benchmark": summary}, indent=1), encoding="utf-8")
        print("RESULT BENCHMARK " + json.dumps(summary), flush=True)
        if any(p.returncode != 0 for p, _, _ in copies):
            raise RuntimeError("a benchmark training failed")
    except Exception:
        for process, child, _ in copies:
            try:
                tail = (child / "log.txt").read_text(encoding="utf-8", errors="replace").splitlines()[-20:]
                print(f"BENCHMARK CHILD LOG {child.name} exit={process.poll()}\n" + "\n".join(tail), flush=True)
            except OSError:
                pass
        raise
    finally:
        for process, child, _ in copies:
            if process.poll() is None:
                (child / "STOP").touch()
        cleanup_deadline = time.monotonic() + 45
        for process, _, output in copies:
            try:
                process.wait(timeout=max(0, cleanup_deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], timeout=10)
                else:
                    process.kill()
            output.close()
