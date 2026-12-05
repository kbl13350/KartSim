"""Training-only maps made by adding air walls to an existing track.

The segment viewer writes one JSON file per variant:

    webclone/rl/virtual-walls/<base-track>-vw-<slug>.json

The file stem is the map ID the panel and trainer use.  The base track keeps
its own .1s/resources; only collision triangles are appended, so every reward,
route and rendering path sees the original map.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
FOLDER = HERE / "virtual-walls"
ID = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]*)-vw-([A-Za-z0-9_-]{1,32})$")
MAX_WALLS = 500


def base_track(map_id: str) -> str:
    """The real track a virtual map ID is built on; ordinary IDs pass through."""
    match = ID.fullmatch(str(map_id or ""))
    return match[1] if match else str(map_id or "")


def is_virtual(map_id: str) -> bool:
    return ID.fullmatch(str(map_id or "")) is not None


def path_for(map_id: str) -> Path | None:
    if not is_virtual(map_id):
        return None
    path = FOLDER / f"{map_id}.json"
    if path.is_file():
        return path
    # Training packs are flat (workers reject archive directories), so an
    # unpacked trainer keeps the wall JSON next to train.py instead.
    packed = HERE / f"{map_id}.json"
    return packed if packed.is_file() else path


def wall_file(map_id: str) -> Path | None:
    path = path_for(map_id)
    if path is None:
        return None
    if not path.is_file():
        raise FileNotFoundError(f"找不到虚拟地图 {map_id} 的墙体文件：{path}")
    return path


def load(map_id: str) -> dict | None:
    path = path_for(map_id)
    if path is None:
        return None
    data = json.loads(path.read_text("utf-8"))
    if data.get("version") != 1:
        raise ValueError(f"{map_id} 的虚拟墙版本不受支持")
    walls = data.get("walls")
    if data.get("track") != base_track(map_id) or not isinstance(walls, list) or len(walls) > MAX_WALLS:
        raise ValueError(f"{map_id} 的虚拟墙文件与地图不匹配")
    return data


def listing(track: str | None = None) -> list[dict]:
    """Every readable virtual map, newest first; `track` filters by its base map."""
    rows = []
    if not FOLDER.is_dir():
        return rows
    for path in FOLDER.glob("*-vw-*.json"):
        map_id = path.stem
        match = ID.fullmatch(map_id)
        if not match or (track is not None and match[1].lower() != track.lower()):
            continue
        try:
            data = load(map_id)
            rows.append({
                "id": map_id,
                "track": match[1],
                "slug": data.get("slug") or match[2],
                "name": str(data.get("name") or match[2]),
                "walls": data["walls"],
                "updated": path.stat().st_mtime,
            })
        except (OSError, ValueError, KeyError):
            continue
    return sorted(rows, key=lambda row: (row["updated"], row["id"]), reverse=True)


def stamp() -> tuple:
    """Cache key for the panel: changing any wall file must reload the map list."""
    if not FOLDER.is_dir():
        return (0, 0)
    files = [path for path in FOLDER.glob("*-vw-*.json") if path.is_file()]
    return (len(files), max((path.stat().st_mtime_ns for path in files), default=0))
