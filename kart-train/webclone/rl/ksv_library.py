"""Local KSV file library: scan, inspect, group and merge recordings.

Files live under webclone/local/ksv-library/. Their names do not matter: every
recording is decoded once and cached by size + mtime in a hidden index file.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
import config
import spectate
import virtual_walls

FOLDER = config.LOCAL / "ksv-library"
INDEX = FOLDER / ".index.json"
INDEX_VERSION = 2
MAX_FILE = 32 * 1024 * 1024
MAX_UPLOAD = 96 * 1024 * 1024
MAX_FILES = 200
LOCK = threading.Lock()
INVALID_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _load_index() -> dict:
    try:
        data = json.loads(INDEX.read_text("utf-8"))
    except (OSError, ValueError):
        data = {}
    files = data.get("files") if isinstance(data, dict) else None
    if data.get("version") != INDEX_VERSION or not isinstance(files, dict):
        return {"version": INDEX_VERSION, "files": {}}
    return {"version": INDEX_VERSION, "files": files}


def _save_index(data: dict) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    temporary = INDEX.with_name(INDEX.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    temporary.replace(INDEX)


def _relative(path: Path) -> str:
    try:
        return path.relative_to(FOLDER).as_posix()
    except ValueError:
        # _safe_path resolves links; a library reached through one (macOS: /var -> /private/var) must resolve too
        return path.resolve().relative_to(FOLDER.resolve()).as_posix()


def _safe_path(value: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("文件名无效。")
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("文件名无效。")
    path = (FOLDER / relative).resolve()
    if not path.is_relative_to(FOLDER.resolve()) or path.suffix.lower() != ".ksv":
        raise ValueError("文件名无效。")
    return path


def _safe_name(value: str) -> str:
    name = Path(str(value or "")).name
    name = INVALID_NAME.sub("_", name).strip().rstrip(".")
    if not name:
        name = "recording.ksv"
    if not name.lower().endswith(".ksv"):
        name += ".ksv"
    if len(name) > 120:
        name = name[-116:]
        name = name if name.lower().endswith(".ksv") else name[:116] + ".ksv"
    return name


def _available_name(name: str, index: dict) -> str:
    if _relative(FOLDER / name) not in index["files"] and not (FOLDER / name).exists():
        return name
    path = Path(name)
    for number in range(2, 10000):
        candidate = f"{path.stem}-{number}{path.suffix}"
        if _relative(FOLDER / candidate) not in index["files"] and not (FOLDER / candidate).exists():
            return candidate
    raise ValueError("同名 KSV 太多，无法生成新文件名。")


def _track_id(value) -> str:
    name = Path(str(value or "").strip()).name
    name = re.sub(r"(?:-track)?\.1s$", "", name, flags=re.IGNORECASE)
    return virtual_walls.base_track(name)


def _map_names() -> dict[str, dict]:
    try:
        rows = json.loads((config.RL / "maps.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(row.get("track", "")).lower(): row for row in rows if isinstance(row, dict)}


def _inspect(path: Path, data: bytes) -> tuple[dict | None, str, str | None]:
    try:
        meta = spectate.inspect_bytes(path.name, data)
    except Exception as error:
        return None, "", str(error)[:400]
    if not isinstance(meta, dict):
        return None, "", "读取 KSV 没有返回信息。"
    track = _track_id(meta.get("trackName"))
    if not track:
        return None, "", "KSV 缺少赛道编号。"
    return meta, track, None


def _record(path: Path, data: bytes | None = None) -> dict:
    stat = path.stat()
    if stat.st_size > MAX_FILE:
        return {"size": stat.st_size, "mtimeNs": stat.st_mtime_ns, "md5": "",
                "track": "", "error": "文件超过 32 MB。"}
    if data is None:
        data = path.read_bytes()
    meta, track, error = _inspect(path, data)
    return {"size": stat.st_size, "mtimeNs": stat.st_mtime_ns,
            "md5": hashlib.md5(data).hexdigest(), "track": track,
            "meta": meta or {}, "error": error}


def _record_safe(path: Path) -> dict:
    try:
        return _record(path)
    except OSError as error:
        return {"size": 0, "mtimeNs": 0, "md5": "", "track": "", "error": str(error)[:400]}


def _participants(meta: dict) -> list[dict]:
    result = []
    for row in meta.get("participants") or []:
        if not isinstance(row, dict):
            continue
        try:
            kart = int(row.get("kart"))
        except (TypeError, ValueError):
            kart = 0
        result.append({"name": str(row.get("name") or "未命名车手")[:64],
                       "kart": kart, "character": row.get("character")})
    return result


def _public(path: Path, row: dict, maps: dict[str, dict]) -> dict:
    meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
    track = str(row.get("track") or "")
    about = maps.get(track.lower(), {})
    participants = _participants(meta)
    best = meta.get("bestTimeMs")
    try:
        best = int(best) if best is not None and int(best) > 0 else None
    except (TypeError, ValueError):
        best = None
    last = meta.get("lastTime")
    try:
        recording_ms = int(last) * 100 if last is not None else None
    except (TypeError, ValueError):
        recording_ms = None
    return {
        "path": _relative(path),
        "name": path.name,
        "size": row.get("size", 0),
        "md5": row.get("md5") or "",
        "ok": not row.get("error") and bool(track),
        "error": row.get("error"),
        "track": track,
        "trackLabel": about.get("name") or track or "未知地图",
        "laps": about.get("laps"),
        "playerCount": len(participants),
        "participants": participants,
        "karts": sorted({row["kart"] for row in participants if row["kart"]}),
        "bestMs": best,
        "bestSeconds": round(best / 1000, 3) if best is not None else None,
        "recordingMs": recording_ms,
    }


def _unique(entries: list[dict]) -> list[dict]:
    seen, result = set(), []
    for entry in entries:
        key = entry.get("md5") or entry["path"]
        if key in seen:
            continue
        seen.add(key)
        result.append(entry)
    return result


def _groups(entries: list[dict]) -> list[dict]:
    by_track: dict[str, list[dict]] = {}
    for entry in entries:
        if entry.get("ok"):
            by_track.setdefault(entry["track"], []).append(entry)
    groups = []
    for track, rows in by_track.items():
        unique = _unique(rows)
        times = [row["bestMs"] for row in unique if row.get("bestMs")]
        karts = sorted({kart for row in unique for kart in row.get("karts", [])})
        players = sorted({player["name"] for row in unique for player in row.get("participants", [])})
        groups.append({
            "track": track,
            "trackLabel": rows[0]["trackLabel"],
            "count": len(rows),
            "uniqueCount": len(unique),
            "playerCount": sum(row["playerCount"] for row in unique),
            "fastestMs": min(times) if times else None,
            "slowestMs": max(times) if times else None,
            "karts": karts,
            "players": players,
            "paths": [row["path"] for row in rows],
            "mergePaths": [row["path"] for row in unique],
        })
    return sorted(groups, key=lambda row: (row["trackLabel"].lower(), row["track"]))


def scan(force: bool = False) -> dict:
    with LOCK:
        FOLDER.mkdir(parents=True, exist_ok=True)
        paths = sorted(
            path for path in FOLDER.rglob("*")
            if path.is_file() and not path.is_symlink() and path.suffix.lower() == ".ksv"
            and not any(part.startswith(".") for part in path.relative_to(FOLDER).parts)
        )
        index = _load_index()
        found = {}
        changed = False
        pending = []
        for path in paths:
            rel = _relative(path)
            try:
                stat = path.stat()
            except OSError:
                changed = True
                continue
            row = index["files"].get(rel)
            if (not force and isinstance(row, dict) and row.get("size") == stat.st_size
                    and row.get("mtimeNs") == stat.st_mtime_ns):
                found[rel] = row
                continue
            pending.append((rel, path))
            changed = True
        if pending:
            with ThreadPoolExecutor(max_workers=min(4, len(pending))) as pool:
                rows = pool.map(lambda item: _record_safe(item[1]), pending)
                for (rel, _path), row in zip(pending, rows):
                    found[rel] = row
        if set(index["files"]) != set(found):
            changed = True
        index["files"] = found
        if changed:
            _save_index(index)
        maps = _map_names()
        entries = [_public(FOLDER / rel, row, maps) for rel, row in found.items()]
        entries.sort(key=lambda row: (row["trackLabel"].lower(), row["name"].lower(), row["path"]))
        seen = {}
        for entry in entries:
            key = entry.get("md5")
            if key and key in seen:
                entry["duplicateOf"] = seen[key]
            elif key:
                seen[key] = entry["path"]
        groups = _groups(entries)
        valid = [row for row in entries if row["ok"]]
        unique_valid = _unique(valid)
        return {
            "ok": True,
            "folder": str(FOLDER),
            "entries": entries,
            "groups": groups,
            "stats": {
                "files": len(entries),
                "valid": len(valid),
                "errors": sum(1 for row in entries if not row["ok"]),
                "duplicates": sum(1 for row in entries if row.get("duplicateOf")),
                "players": sum(row["playerCount"] for row in unique_valid),
                "maps": len(groups),
            },
        }


def upload_many(payload) -> dict:
    items = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError("请选择要导入的 KSV 文件。")
    if len(items) > MAX_FILES:
        raise ValueError(f"一次最多导入 {MAX_FILES} 份 KSV。")
    decoded = []
    total = 0
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("KSV 文件内容无效。")
        name = _safe_name(item.get("name", ""))
        data = item.get("data")
        try:
            raw = base64.b64decode(data, validate=True)
        except (TypeError, ValueError, binascii.Error):
            raise ValueError(f"{name} 的文件内容不完整。") from None
        if not raw:
            raise ValueError(f"{name} 是空文件。")
        if len(raw) > MAX_FILE:
            raise ValueError(f"{name} 超过 32 MB。")
        total += len(raw)
        if total > MAX_UPLOAD:
            raise ValueError("一次导入的 KSV 合计不能超过 96 MB。")
        decoded.append((name, raw))

    scan()
    with LOCK:
        index = _load_index()
        hashes = {row.get("md5"): rel for rel, row in index["files"].items() if row.get("md5")}
        results = []
        added = duplicates = 0
        FOLDER.mkdir(parents=True, exist_ok=True)
        for original, raw in decoded:
            digest = hashlib.md5(raw).hexdigest()
            if digest in hashes:
                results.append({"name": original, "duplicate": True, "path": hashes[digest]})
                duplicates += 1
                continue
            name = _available_name(original, index)
            path = FOLDER / name
            temporary = path.with_name(path.name + ".tmp")
            temporary.write_bytes(raw)
            temporary.replace(path)
            row = _record(path, raw)
            rel = _relative(path)
            index["files"][rel] = row
            hashes[digest] = rel
            results.append({"name": name, "duplicate": False, "path": rel,
                            "ok": not row.get("error"), "error": row.get("error")})
            added += 1
        _save_index(index)
    return {"ok": True, "added": added, "duplicates": duplicates, "results": results}


def delete(relative: str) -> dict:
    path = _safe_path(relative)
    with LOCK:
        index = _load_index()
        rel = _relative(path)
        if path.is_file():
            path.unlink()
        index["files"].pop(rel, None)
        _save_index(index)
    return {"ok": True, "path": rel}


def dedupe() -> dict:
    snapshot = scan()
    duplicates = [entry for entry in snapshot["entries"] if entry.get("duplicateOf")]
    removed = []
    with LOCK:
        index = _load_index()
        for entry in duplicates:
            rel = entry["path"]
            path = _safe_path(rel)
            if path.is_file():
                path.unlink()
            index["files"].pop(rel, None)
            removed.append(rel)
        if removed:
            _save_index(index)
    result = scan()
    return {"ok": True, "removed": len(removed), "removedPaths": removed, "stats": result["stats"]}


def merge(paths=None, track=None) -> dict:
    result = scan()
    entries = [row for row in result["entries"] if row.get("ok")]
    if track is not None:
        if not isinstance(track, str) or not track.strip():
            raise ValueError("请选择要合并的地图。")
        wanted = _track_id(track).lower()
        selected = [row for row in entries if row["track"].lower() == wanted]
    else:
        if not isinstance(paths, list) or not paths:
            raise ValueError("请选择要合并的 KSV。")
        if len(paths) > 256:
            raise ValueError("一次最多合并 256 份 KSV。")
        by_path = {row["path"]: row for row in entries}
        selected = []
        for value in paths:
            if not isinstance(value, str) or value not in by_path:
                raise ValueError("选中的 KSV 不在文件库里，请刷新后重试。")
            selected.append(by_path[value])
    selected = _unique(selected)
    if not selected:
        raise ValueError("这张地图还没有可合并的 KSV。")
    tracks = {row["track"].lower() for row in selected}
    if len(tracks) != 1:
        raise ValueError("只能合并同一张地图的 KSV。")
    total = sum(row["size"] for row in selected)
    if total > 64 * 1024 * 1024:
        raise ValueError("选中的 KSV 合计超过 64 MB。")
    files = []
    for row in selected:
        path = _safe_path(row["path"])
        files.append({"name": path.name, "data": base64.b64encode(path.read_bytes()).decode("ascii")})
    return spectate.merge_payload({"files": files})


def open_folder() -> str:
    FOLDER.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(FOLDER)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(FOLDER)])
    else:
        subprocess.Popen(["xdg-open", str(FOLDER)])
    return str(FOLDER)
