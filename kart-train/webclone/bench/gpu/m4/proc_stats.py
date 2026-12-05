"""Process RSS / GPU memory sampling for long-running GPU benchmarks."""

from __future__ import annotations

import csv
import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path


def _windows_rss(pid: int) -> int:
    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    handle = ctypes.windll.kernel32.OpenProcess(0x0410, False, pid)
    if not handle:
        return 0
    try:
        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        if not ctypes.windll.psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb):
            return 0
        return int(counters.WorkingSetSize)
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def rss_bytes(pid: int) -> int:
    if pid <= 0:
        return 0
    if os.name == "nt":
        return _windows_rss(pid)
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


def cpu_seconds(pid: int) -> float:
    """Kernel+user CPU seconds for one process (Windows or /proc)."""
    if pid <= 0:
        return 0.0
    if os.name != "nt":
        try:
            fields = Path(f"/proc/{pid}/stat").read_text().split()
            return (int(fields[13]) + int(fields[14])) / os.sysconf("SC_CLK_TCK")
        except (OSError, IndexError, ValueError):
            return 0.0

    class FileTime(ctypes.Structure):
        _fields_ = [("low", ctypes.c_ulong), ("high", ctypes.c_ulong)]

    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return 0.0
    try:
        creation, exit_time = FileTime(), FileTime()
        kernel, user = FileTime(), FileTime()
        if not ctypes.windll.kernel32.GetProcessTimes(
                handle, ctypes.byref(creation), ctypes.byref(exit_time),
                ctypes.byref(kernel), ctypes.byref(user)):
            return 0.0
        ticks = ((kernel.high << 32) | kernel.low) + ((user.high << 32) | user.low)
        return ticks / 10_000_000.0
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def process_tree(root: int) -> list[int]:
    """root plus every live descendant, using psutil when present."""
    try:
        import psutil  # type: ignore
        proc = psutil.Process(root)
        return [root, *(child.pid for child in proc.children(recursive=True))]
    except Exception:
        pass
    if os.name != "nt":
        return [root]
    script = ("Get-CimInstance Win32_Process | "
              "ForEach-Object { \"$($_.ProcessId),$($_.ParentProcessId)\" }")
    try:
        output = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except Exception:
        return [root]
    children: dict[int, list[int]] = {}
    for line in output.splitlines():
        parts = line.strip().split(",")
        if len(parts) != 2 or not all(part.isdigit() for part in parts):
            continue
        pid, parent = map(int, parts)
        children.setdefault(parent, []).append(pid)
    found, queue = [root], [root]
    while queue:
        for child in children.get(queue.pop(), []):
            if child not in found:
                found.append(child)
                queue.append(child)
    return found


def gpu_used_mib() -> int:
    values = gpu_counters()
    return values[2] if values else 0


def gpu_counters() -> tuple[int, int, int] | None:
    """(SM utilisation %, memory-controller %, used MiB), or None."""
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,utilization.memory,memory.used",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except Exception:
        return None
    sm = mem = used = 0
    for line in output.splitlines():
        try:
            parts = [int(float(part.strip())) for part in line.split(",")[:3]]
        except ValueError:
            continue
        if len(parts) == 3:
            sm += parts[0]
            mem += parts[1]
            used += parts[2]
    return (sm, mem, used) if sm or mem or used else None


class Monitor:
    """Sample root-process descendants' RSS and total GPU memory to CSV."""

    def __init__(self, root_pid: int, csv_path: str | os.PathLike[str],
                 interval_s: float = 5.0):
        self.root = root_pid
        self.interval = interval_s
        self.path = Path(csv_path)
        self.rows: list[dict] = []
        self.started = time.monotonic()
        self.next_at = self.started
        self.prev_cpu: float | None = None
        self.prev_at = self.started
        self.file = None
        self.writer = None

    def sample(self, decisions: int = 0, force: bool = False) -> dict | None:
        now = time.monotonic()
        if not force and now < self.next_at:
            return None
        self.next_at = now + self.interval
        pids = process_tree(self.root)
        rss = sum(rss_bytes(pid) for pid in pids)
        cpu = sum(cpu_seconds(pid) for pid in pids)
        elapsed = now - self.prev_at
        cpu_pct = (100.0 * (cpu - self.prev_cpu) / elapsed
                   if self.prev_cpu is not None and elapsed > 0 else 0.0)
        self.prev_cpu, self.prev_at = cpu, now
        counters = gpu_counters()
        row = {
            "seconds": round(now - self.started, 3),
            "decisions": int(decisions),
            "pids": len(pids),
            "rss_mb": round(rss / (1024 * 1024), 2),
            "cpu_pct": round(cpu_pct, 1),
            "gpu_pct": counters[0] if counters else 0,
            "gpu_mem_pct": counters[1] if counters else 0,
            "gpu_mb": counters[2] if counters else 0,
        }
        self.rows.append(row)
        if self.file is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.file = self.path.open("w", newline="", encoding="utf-8")
            self.writer = csv.DictWriter(self.file, fieldnames=list(row))
            self.writer.writeheader()
        self.writer.writerow(row)
        self.file.flush()
        return row

    def summary(self) -> dict:
        rows = [row for row in self.rows if row["rss_mb"] > 1.0]
        if not rows:
            return {}
        first, last = rows[0], rows[-1]
        peak = max(row["rss_mb"] for row in rows)
        gpu_peak = max(row["gpu_mb"] for row in rows)
        cpu_peak = max(row["cpu_pct"] for row in rows)
        cpu_mean = sum(row["cpu_pct"] for row in rows) / len(rows)
        gpu_mean = sum(row["gpu_pct"] for row in rows) / len(rows)
        gpu_util_peak = max(row["gpu_pct"] for row in rows)
        steps = max(1, last["decisions"] - first["decisions"])
        return {
            "samples": len(rows),
            "rss_first_mb": first["rss_mb"],
            "rss_last_mb": last["rss_mb"],
            "rss_peak_mb": peak,
            "rss_growth_mb": round(last["rss_mb"] - first["rss_mb"], 2),
            "rss_growth_mb_per_100k": round(
                (last["rss_mb"] - first["rss_mb"]) * 100000 / steps, 2),
            "gpu_first_mb": first["gpu_mb"],
            "gpu_last_mb": last["gpu_mb"],
            "gpu_peak_mb": gpu_peak,
            "gpu_growth_mb": last["gpu_mb"] - first["gpu_mb"],
            "cpu_mean_pct": round(cpu_mean, 1),
            "cpu_peak_pct": cpu_peak,
            "gpu_mean_pct": round(gpu_mean, 1),
            "gpu_peak_pct": gpu_util_peak,
        }

    def close(self) -> None:
        if self.file is not None:
            self.file.close()
            self.file = None


def print_summary(summary: dict) -> None:
    if not summary:
        print("no memory samples", flush=True)
        return
    print("MEMORY " + " ".join(f"{key}={value}" for key, value in summary.items()),
          flush=True)
