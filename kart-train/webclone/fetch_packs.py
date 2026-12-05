#!/usr/bin/env python3
"""Download /p3553/* packs, resuming partial files and skipping files of the expected size.

Usage: python webclone/fetch_packs.py [--lfs | --kartweb] [--workers 8] [--max-mb N] [--limit N]
The sources (kartweb.app, GitHub LFS and a GitHub proxy) are measured first and used fastest first; a file that one
source cannot deliver is taken from the next. --lfs / --kartweb only put that source first.
Every downloaded file is checked against the manifest sha256; a wrong one is deleted, so running again fetches it anew.
Ctrl+C stops downloads and keeps partial files.
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

ROOT = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(ROOT, "probe2", "___p3553_resources.json")
TARGET = os.path.join(ROOT, "site", "p3553")
SRC_KARTWEB = "https://kartweb.app/p3553/"
SRC_LFS = "https://media.githubusercontent.com/media/kbl13350/KartSim/main/mirror/p3553/"
SOURCES = {"kartweb.app": SRC_KARTWEB, "GitHub LFS": SRC_LFS, "gh-proxy.com": "https://gh-proxy.com/" + SRC_LFS}
PROBE_FILE = "stuff.rho"  # large and always present, so the first megabytes measure steady speed
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def log(*a):
    print(*a, flush=True)


def sha256_file(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def speed(base: str) -> float:
    """Bytes per second for the first 2 MB of the probe file from base; 0 when it does not answer in time."""
    try:
        out = subprocess.run(["curl", "-s", "-L", "--noproxy", "*", "-r", "0-2097151", "--max-time", "10", "-o", os.devnull,
                              "-A", UA, "-w", "%{http_code} %{speed_download}", base + PROBE_FILE],
                             capture_output=True, text=True, timeout=20).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return 0.0
    return float(out[1]) if len(out) == 2 and out[0] in ("200", "206") else 0.0


def looks_like_page(path: str) -> bool:
    """True when a file starts like an HTML page: what a site serves for a pack it does not have."""
    try:
        with open(path, "rb") as f:
            head = f.read(512).lstrip().lower()
    except OSError:
        return False
    return head.startswith((b"<!doctype", b"<html", b"<head", b"<?xml"))


def ranked(first: str | None = None) -> list[tuple[str, str]]:
    """[(name, base)] fastest first, measured together; `first` is put in front regardless."""
    speeds = {}
    threads = [threading.Thread(target=lambda n=name, b=base: speeds.__setitem__(n, speed(b)), daemon=True)
               for name, base in SOURCES.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(25)
    order = sorted(SOURCES, key=lambda name: (name != first, -speeds.get(name, 0.0)))
    log("测速：" + "，".join(f"{name} {speeds.get(name, 0.0) / 1048576:.1f} MB/s" for name in order))
    return [(name, SOURCES[name]) for name in order]


def run_curl(command, stop):
    """Keep ownership of the child until it exits, including when a download is cancelled."""
    if stop.is_set():
        return None
    # Windows curl must not independently handle the console interrupt and retry while Python stops.
    options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
    try:
        while not stop.is_set():
            try:
                return process.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                pass
        return None
    finally:
        if process.poll() is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass  # The download may have finished between poll() and terminate().
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main():
    workers = 8
    max_mb = None
    limit = None
    first = "GitHub LFS" if "--lfs" in sys.argv else "kartweb.app" if "--kartweb" in sys.argv else None
    if "--workers" in sys.argv:
        workers = int(sys.argv[sys.argv.index("--workers") + 1])
    if "--max-mb" in sys.argv:
        max_mb = float(sys.argv[sys.argv.index("--max-mb") + 1])
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    if workers < 1:
        raise SystemExit("--workers 必须至少为 1")

    with open(MANIFEST, encoding="utf-8") as manifest:
        files = json.load(manifest)["files"]
    os.makedirs(TARGET, exist_ok=True)

    todo = []
    for f in files:
        dest = os.path.join(TARGET, f["name"])
        if os.path.exists(dest) and os.path.getsize(dest) == f["size"]:
            continue
        if max_mb is not None and f["size"] > max_mb * 1048576:
            continue
        todo.append(f)
    todo.sort(key=lambda f: -f["size"])
    if limit:
        todo = todo[:limit]
    total = sum(f["size"] for f in todo)
    log(f"要下载：{len(todo)} 个文件，{total / 1048576:.0f} MB，同时 {workers} 个")
    if not todo:
        return 0
    sources = ranked(first)

    t_start = time.time()
    lock = threading.Lock()
    stop = threading.Event()
    state = {"bytes": 0, "ok": 0, "fail": []}

    def ticker():
        # the largest packs take minutes each: show the bytes on disk, partial files included
        while not stop.wait(15):
            on_disk = 0
            for f in todo:
                for path in (os.path.join(TARGET, f["name"]),):
                    try:
                        on_disk += min(os.path.getsize(path), f["size"])
                    except OSError:
                        pass
            elapsed = max(time.time() - t_start, 0.01)
            log(f"  … {on_disk / 1048576:.0f}/{total / 1048576:.0f} MB（{on_disk * 100 / max(total, 1):.0f}%），"
                f"{state['ok']}/{len(todo)} 个文件完成，平均 {on_disk / 1048576 / elapsed:.1f} MB/s")

    def fetch_one(f):
        dest = os.path.join(TARGET, f["name"])
        good = False
        for name, base in sources:
            url = base + urllib.parse.quote(f["name"])
            for _attempt in (1, 2):
                if stop.is_set():
                    return
                if os.path.exists(dest) and os.path.getsize(dest) > f["size"]:
                    os.remove(dest)
                run_curl(["curl", "-sS", "--fail", "--location", "--noproxy", "*", "-A", UA,
                          "--connect-timeout", "20", "--max-time", "3600", "--speed-limit", "20480", "--speed-time", "60",
                          "--retry", "2", "-C", "-", "-o", dest, url], stop)
                if stop.is_set():
                    return
                if os.path.exists(dest) and os.path.getsize(dest) == f["size"]:
                    break
                if os.path.exists(dest) and looks_like_page(dest):
                    os.remove(dest)  # an error page saved with status 200: this source does not have the file
                    break
            if stop.is_set():
                return
            if os.path.exists(dest) and os.path.getsize(dest) == f["size"]:
                if sha256_file(dest) == f["sha256"]:
                    good = True
                    break
                os.remove(dest)  # right size, wrong content: never resume from it
                log(f"  !! {f['name']}：{name} 给的内容校验不对，换下一个来源")
        with lock:
            if good:
                state["bytes"] += f["size"]
                state["ok"] += 1
                el = time.time() - t_start
                log(f"  ok {f['size'] / 1048576:7.1f} MB  {f['name']}  "
                    f"[{state['ok']}/{len(todo)}, {state['bytes'] / 1048576:.0f} MB, "
                    f"{state['bytes'] / 1048576 / max(el, 0.01):.2f} MB/s]")
            else:
                state["fail"].append((f["name"], "所有来源都没下成"))
                log(f"  !! {f['name']}")

    # Default KeyboardInterrupt unwinds the executor context, whose __exit__ waits for every queued
    # download. Turn console interrupts into cancellation instead, and poll rather than block forever.
    previous = {}
    for name in ("SIGINT", "SIGBREAK"):
        if hasattr(signal, name):
            sig = getattr(signal, name)
            previous[sig] = signal.signal(sig, lambda *_: stop.set())
    ex = ThreadPoolExecutor(max_workers=workers)
    futs = []
    threading.Thread(target=ticker, daemon=True).start()
    try:
        futs = [ex.submit(fetch_one, f) for f in todo]
        pending = set(futs)
        while pending and not stop.is_set():
            done, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
            for future in done:
                future.result()
    except KeyboardInterrupt:
        stop.set()
    except BaseException:
        stop.set()
        raise
    finally:
        try:
            if stop.is_set():
                log("\n正在停止下载，保留已下载的文件…")
                for future in futs:
                    future.cancel()
            ex.shutdown(wait=True, cancel_futures=True)
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)

    if stop.is_set():
        log("已中断下载。重新运行同一命令可继续下载；已完成的文件会跳过，未完成的文件会尝试续传。")
        return 130
    stop.set()  # ends the ticker

    okc = state["ok"]
    fail = state["fail"]
    done_bytes = state["bytes"]

    log(f"\n完成：{okc} 个文件，{done_bytes / 1048576:.0f} MB，用时 {(time.time() - t_start) / 60:.1f} 分钟")
    if fail:
        log(f"没下成 {len(fail)} 个（再运行一次会接着下）：")
        for n, why in fail[:20]:
            log("  !", n, why)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
