"""玩家示范: races the player drove themselves, kept as 指法 files with every tick's keys and kart state.

The offline driving page records one in its 录制示范 mode (webclone/live/live-hook.ts) and hands it to the live
server, which calls save(). A file is an ordinary 指法 JSON (FINGERING_STANDARD.md) whose race.drivenBy is
"player"; every tool that reads 指法 files reads it. The library is a folder of this computer
(webclone/local/demos), like the KSV library: it is the user's data and never part of the repository.

demo_review.py compares a demonstration with an AI run corner by corner; imitate.py trains a starting network
from demonstrations.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
import config
import fingering

FOLDER = config.LOCAL / "demos"
# A file name of the library: words joined by single dots (the race time has one), never a path.
NAME = re.compile(r"(?=.{6,128}$)[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*\.json")
MAX_BYTES = 32 * 1024 * 1024
STATE_NUMBERS = 11  # x y z, vx vy vz, gauge, nitro, physics state, animation slot, action (live-hook.ts row())


def _race(data):
    race = data.get("race") if isinstance(data, dict) else None
    return race if isinstance(race, dict) else {}


def problem(data) -> str:
    """Why a file cannot be kept as a demonstration; "" when it can.

    A demonstration is a finished race in the 指法 standard that still carries the kart's state of every tick:
    the corner comparison reads positions and speeds, which key events alone do not give."""
    if not fingering.is_fingering(data):
        return "这不是指法 JSON（format 应为 kart-ai-live-trajectory-v1，并且有逐拍记录）。"
    problems = fingering.standard_problems(data)
    if problems:
        return "不符合指法标准：" + "；".join(problems[:3])
    race = _race(data)
    if not isinstance(race.get("raceMs"), (int, float)) or isinstance(race.get("raceMs"), bool) or race["raceMs"] <= 0:
        return "这场没有跑到终点（没有完赛用时），不能当示范。"
    ticks = data["ticks"]
    if any(not isinstance(tick, dict) or not isinstance(tick.get("state"), list) or len(tick["state"]) < STATE_NUMBERS
           for tick in (ticks[0], ticks[len(ticks) // 2], ticks[-1])):
        return "这份指法只有按键，没有逐拍的车辆状态，不能用来逐弯对比。请用游戏页“录制示范”或“导出上一场指法”得到的文件。"
    return ""


def summary(data) -> dict:
    """What the library lists of one file."""
    race = _race(data)
    kart = race.get("kart") if isinstance(race.get("kart"), dict) else {}
    source = data.get("conversion", {}).get("sourceConfiguration", {}) if isinstance(data.get("conversion"), dict) else {}
    presses = sum(1 for tick in data["ticks"] for edge in tick.get("edges") or () if isinstance(edge, dict) and edge.get("down"))
    return {"track": str(race.get("trackId") or ""), "trackName": str(race.get("trackName") or race.get("trackId") or ""),
            "kart": int(kart.get("itemId") or 0), "kartName": str(kart.get("name") or ""),
            "laps": race.get("laps"), "seconds": round(float(race.get("raceMs") or 0) / 1000, 3),
            "physicsVersion": fingering.physics_version(data),
            "ticks": len(data["ticks"]), "tickMs": fingering.tick_ms(data), "presses": presses,
            "player": race.get("drivenBy") == "player", "region": source.get("region"), "speed": source.get("speed"),
            "personalNitro": source.get("personalNitro"), "build": race.get("build") or "",
            "dualBoostAuto": fingering.dual_boost_auto(data), "exportedAt": data.get("exportedAt"),
            "notes": [str(note) for note in race.get("notes") or [] if isinstance(note, str)][:8]}


def _file_name(data, stamp=None) -> str:
    info = summary(data)
    track = re.sub(r"[^A-Za-z0-9_]+", "_", info["track"]).strip("_") or "map"
    moment = time.strftime("%Y%m%d-%H%M%S", time.localtime(stamp))
    return f"{track}-k{info['kart']}-{info['seconds']:.3f}s-{moment}.json"


def save(data, folder: Path | None = None, stamp=None, player_only=True) -> str | None:
    """Keep a finished demonstration; its file name, or None when the race is not one to keep.

    `player_only`: only a race the player drove (the page's 录制示范); an AI's or a replay's export is not a
    demonstration however it reached the server. An upload through the panel passes False: there the user says it is.
    """
    if player_only and _race(data).get("drivenBy") != "player":
        return None
    if problem(data):
        return None
    folder = FOLDER if folder is None else folder
    folder.mkdir(parents=True, exist_ok=True)
    name = _file_name(data, stamp)
    target, number = folder / name, 1
    while target.exists():
        number += 1
        target = folder / f"{name[:-5]}-{number}.json"
    scratch = target.with_suffix(".tmp")
    scratch.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    scratch.replace(target)
    return target.name


def path_of(name: str, folder: Path | None = None) -> Path:
    """The file of a listed demonstration; ValueError for anything that is not a name of the library."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("示范文件名不认识，请刷新后重新选择。")
    file = (FOLDER if folder is None else folder) / name
    if not file.is_file():
        raise ValueError("找不到这份示范，可能已被删除，请刷新。")
    return file


def load(name: str, folder: Path | None = None) -> dict:
    file = path_of(name, folder)
    if file.stat().st_size > MAX_BYTES:
        raise ValueError("示范文件超过 32 MB。")
    try:
        data = json.loads(file.read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"示范文件读不出来：{error}") from None
    reason = problem(data)
    if reason:
        raise ValueError(reason)
    return data


def listing(folder: Path | None = None, track: str | None = None) -> list[dict]:
    """Every demonstration of the library, the newest first; `track` keeps one map's."""
    folder = FOLDER if folder is None else folder
    rows = []
    for file in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        if not NAME.fullmatch(file.name) or file.stat().st_size > MAX_BYTES:
            continue
        try:
            data = json.loads(file.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if problem(data):
            continue
        row = {"file": file.name, "saved": file.stat().st_mtime, **summary(data)}
        if track is None or row["track"].lower() == track.lower():
            rows.append(row)
    return sorted(rows, key=lambda row: -row["saved"])


def delete(name: str, folder: Path | None = None) -> None:
    path_of(name, folder).unlink()
