"""Fail-closed GPU map gate with an opt-in for verified dynamic-geometry packs.

The legacy live path remains blocked by default for maps with dynamic physics.
Only a caller carrying a supported CUDA-native pack for the same track can
enable maps whose obstacle, rail, or moving-road mechanics are implemented by the GPU path.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

BLOCKLIST = Path(__file__).resolve().parents[3] / "rl" / "gpu-live-blocklist.json"
_VW_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]*)-vw-([A-Za-z0-9_-]{1,32})$", re.IGNORECASE)


def normalize_track_id(track: str) -> str:
    """Strip directory components, ``-track.1s`` suffix, and ``-vw-<slug>`` suffix."""
    name = re.split(r"[\\/]", str(track or "").strip())[-1]
    stripped = re.sub(r"-track\.1s$", "", name, flags=re.IGNORECASE)
    match = _VW_RE.fullmatch(stripped)
    return match.group(1) if match else stripped


def load_blocklist() -> dict:
    data = json.loads(BLOCKLIST.read_text(encoding="utf-8"))
    return {row["track"]: row for row in data["tracks"]}


def _verified_dynamic_support(track_id: str, row: dict, support: object | None) -> bool:
    if support is None:
        return False
    native = getattr(support, "native_bundle", None)
    if native is None:
        native = support

    pack_track = getattr(support, "track_id", None) or getattr(native, "track_id", None)
    if not pack_track or normalize_track_id(str(pack_track)).lower() != track_id.lower():
        return False
    if getattr(support, "available", True) is False or not bool(getattr(support, "supported", False)):
        return False
    if getattr(support, "unsupported_types", ()) or getattr(native, "unsupported_types", ()):
        return False
    if not callable(getattr(native, "to_cuda_native_dict", None)) or not callable(
        getattr(native, "allocate_env_state", None)
    ):
        return False

    has_obstacles = bool(
        getattr(support, "has_obstacles", False)
        or getattr(native, "has_moving_obstacles", False)
        or int(getattr(native, "num_models", 0) or 0) > 0
    )
    has_rails = bool(
        getattr(support, "has_rails", False)
        or getattr(native, "has_rails", False)
        or int(getattr(native, "num_rails", 0) or 0) > 0
        or int(getattr(native, "num_rail_sections", 0) or 0) > 0
    )
    has_warp = bool(getattr(native, "has_warpnext", False))
    has_moving_roads = bool(getattr(native, "has_moving_roads", False))
    has_hazards = int(getattr(native, "num_hazards", 0) or 0) > 0
    has_hazards = has_hazards or bool(getattr(support, "has_hazards", False))
    if row.get("movingObstacleOnly") and not has_obstacles:
        return False
    if row.get("railTriangles") and not has_rails:
        return False
    return bool(row.get("movingObstacleOnly") or row.get("railTriangles") or has_warp or has_hazards or has_moving_roads)


def assert_supported(
    track: str,
    *,
    allow_dynamic_supported: bool = False,
    dynamic_support: object | None = None,
) -> str:
    """Return the canonical track ID, rejecting blocklisted mechanics by default.

    ``allow_dynamic_supported`` only works with evidence for this exact track:
    a successful pack result and its executable CUDA-native scene/state hooks.
    """
    base_id = normalize_track_id(track)
    rows = load_blocklist()
    row = rows.get(base_id)
    canonical = base_id
    if row is None:
        lower_map = {k.lower(): (k, v) for k, v in rows.items()}
        hit = lower_map.get(base_id.lower())
        if hit is not None:
            canonical, row = hit
    if row is None:
        return base_id
    if allow_dynamic_supported and _verified_dynamic_support(base_id, row, dynamic_support):
        return canonical
    reasons = []
    if row.get("movingObstacleOnly"):
        reasons.append("moving obstacles")
    if row.get("railTriangles"):
        reasons.append("rails")
    reason = ", ".join(reasons) or "dynamic mechanics"
    if allow_dynamic_supported:
        reason = f"unverified or unsupported {reason}"
    raise SystemExit(
        f"GPU live path refuses map {canonical}: unsupported {reason}; "
        "use the default JS env-server for this map"
    )
