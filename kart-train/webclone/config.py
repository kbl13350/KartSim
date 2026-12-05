"""Shared project paths and local service ports.

This module is the only place that defines the integrated panel defaults.
Command-line options still override a port for one process; environment
variables override it for a process tree.
"""
from __future__ import annotations

import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
WEBCLONE = ROOT / "webclone"
CACHE = ROOT / ".cache"
TOOLS = ROOT / ".tools"
LOGS = ROOT / "logs"
VENV = ROOT / ".venv"
PANEL_APPLICATION = "kart-customer-panel"
PANEL_CONTRACT = 18  # 18: serves panel-coach.js, /api/coach and the coach-* actions (AI 教练)

API = WEBCLONE / "api"
BENCH = WEBCLONE / "bench"
FARM = WEBCLONE / "farm"
FARM_PACK = FARM / "pack"
FARM_STATE = FARM / "state"
FARM_RUNS = FARM_STATE / "runs"
LIVE = WEBCLONE / "live"
LIVE_DRIVERS = LIVE / "drivers"
LOCAL = WEBCLONE / "local"
MAP_VIEWER = WEBCLONE / "map-viewer"
RACE_VIEWER = WEBCLONE / "race-viewer"
RL = WEBCLONE / "rl"
RL_GHOSTS = RL / "ghosts"
RL_FOR_GAME = RL / "for-game"
WORKSPACE = WEBCLONE / "workspace"

UPSTREAM = WEBCLONE / "KartSim-src"
CLIENT = UPSTREAM / "client"
MIRROR = UPSTREAM / "mirror"
SITE = WEBCLONE / "site"


def _port(name: str, default: int) -> int:
    raw = os.environ.get(f"KART_{name}_PORT")
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"KART_{name}_PORT 必须是整数：{raw!r}") from error
    if not 1 <= value <= 65535:
        raise ValueError(f"KART_{name}_PORT 必须在 1..65535 内：{value}")
    return value


PANEL_PORT = _port("PANEL", 8890)
FARM_PORT = _port("FARM", 8865)
LIVE_PORT = _port("LIVE", 8895)
WORKER_DASHBOARD_PORT = _port("WORKER_DASHBOARD", 8892)
