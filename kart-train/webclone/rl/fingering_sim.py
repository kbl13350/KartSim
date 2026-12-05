"""The part of 指法标准 that has to drive the kart: putting the dual-booster taps into a file.

A file recorded with 自动双喷 (the training environment, the offline page) has no key presses for its dual boosters;
the game's AI 榜 turns 自动双喷 off, so there the kart misses them and leaves the line. bench/fingering-dual-boost.ts
replays the file both ways in the training environment and writes the taps into it when the two replays agree on
every tick. This module bundles and runs that program beside the installed game client.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent):  # fingering.py runs from the command line too, where webclone is not on the path
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
import config  # noqa: E402
import fingering  # noqa: E402

CLIENT = config.CLIENT
# What bench/fingering-dual-boost.ts is bundled from, next to the game client (the panel's KSV conversion shares them).
BENCH_SOURCES = ("fingering-dual-boost.ts", "kartenv.ts", "kart-profile.ts", "kart-build.ts", "route-shortcuts.ts",
                 "stationary-roads.ts", "rail-config.ts", "action-space.ts", "finish-context.ts", "obstacle-scene.ts",
                 "virtual-walls.mjs")
QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def node():
    bundled = config.TOOLS / "node" / ("node.exe" if os.name == "nt" else "node")
    return str(bundled) if bundled.is_file() else shutil.which("node")


def _same(source: Path, target: Path) -> bool:
    return target.is_file() and target.read_bytes() == source.read_bytes()


def _program(executable) -> None:
    """Bundle the converter when one of its sources is newer than the bundle."""
    changed = False
    for name, folder in [(name, config.BENCH) for name in BENCH_SOURCES] + [("live-trajectory.ts", config.LIVE)]:
        source, target = folder / name, CLIENT / name
        if not source.is_file():
            raise RuntimeError(f"转换程序缺少文件：{name}")
        if not _same(source, target):
            shutil.copyfile(source, target)
            changed = True
    bundle = CLIENT / "fingering-dual-boost.mjs"
    if changed or not bundle.is_file():
        build = subprocess.run([executable, "esbuild-bench.mjs", "fingering-dual-boost.ts", bundle.name], cwd=CLIENT,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                               creationflags=QUIET)
        if build.returncode:
            bundle.unlink(missing_ok=True)
            raise RuntimeError("准备转换程序失败，请重新运行安装程序后再试。")


def _track(track: str) -> str:
    """The unpacked track beside the client; unpack it when this computer has not driven the map yet."""
    name = f"{track}-track.1s"
    if not (CLIENT / name).is_file():
        import train  # heavy, and only needed for a map nobody has trained or converted on here
        try:
            train.prepare(track)
        except SystemExit as error:
            raise ValueError(f"这台电脑上还没有《{track}》这张图的赛道数据，无法模拟这份指法：{error}") from None
    return name


def dual_boost_taps(data) -> tuple[dict, dict]:
    """The file with the booster-key taps that arm its dual boosters written in, and what the replay found.

    Raises ValueError when the file does not need them, cannot be driven here, or would not drive the same with them.
    The summary: taps, ticks, state ("finished", ...), raceMs, strayedAtTick (where the replay first left the kart
    states the file recorded, -1 never, None when the file has none)."""
    if not fingering.is_fingering(data):
        raise ValueError(f"请选择指法 JSON（{fingering.FORMAT}）。")
    if not fingering.dual_boost_auto(data):
        raise ValueError("这份指法已经按 AI 榜的规则（关闭自动双喷）记录，不需要再补按键。")
    standard = fingering.upgrade(data)
    track = standard["race"]["trackId"]
    executable = node()
    if not executable:
        raise RuntimeError("找不到 Node.js。请重新运行项目安装程序后再试。")
    _program(executable)
    track_file = _track(track)
    with tempfile.TemporaryDirectory(prefix="fingering-taps-") as scratch:
        source, output = Path(scratch) / "source.json", Path(scratch) / "taps.json"
        source.write_bytes(fingering.encode(standard))
        done = subprocess.run([executable, "fingering-dual-boost.mjs", str(source), track_file, str(output)], cwd=CLIENT,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                              creationflags=QUIET)
        if done.returncode or not output.is_file():
            lines = [line for line in (done.stderr or done.stdout).strip().splitlines() if "Warning" not in line and line.strip()]
            raise ValueError(lines[0] if lines and done.returncode == 1 else
                             "这份指法无法在本地模拟，没有补上按键。" + ("\n" + "\n".join(lines[-6:]) if lines else ""))
        result = json.loads(output.read_text("utf-8"))
        try:
            summary = json.loads(done.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            summary = {}
    if fingering.standard_problems(result) or fingering.dual_boost_auto(result):
        raise RuntimeError("补上按键后的指法不符合指法标准，没有导出。")
    return result, summary


def taps_text(summary: dict) -> str:
    """What one conversion did, for the panel and the command line."""
    taps, state = summary.get("taps", 0), summary.get("state")
    text = f"已把自动双喷补成按键：补了 {taps} 次氮气键点按，按 AI 榜的规则重放与原来逐帧相同。"
    if state == "finished" and isinstance(summary.get("raceMs"), (int, float)):
        text += f"这份指法在本地模拟里跑完，用时 {summary['raceMs'] / 1000:.3f} 秒。"
    elif state:
        text += "注意：这份指法在本地模拟里没有跑完。"
    strayed = summary.get("strayedAtTick")
    if isinstance(strayed, int) and strayed >= 0:
        text += f"注意：本地重放从第 {strayed + 1} 帧起就和文件自己记录的车辆状态不同，这份指法可能是别的版本导出的，建议从任务卡重新导出。"
    return text
