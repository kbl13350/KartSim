"""Hard isolation for maps the GPU live path cannot simulate correctly.

The GPU live path only has the static collision mesh.  Maps whose physics
depends on moving obstacles, rails, scripted events or moving roads must never
reach it: silently ignoring those mechanics trains the policy on a different
world.  Keep them on the default JS ``env-server.mjs`` path.
"""

from __future__ import annotations

import json
from pathlib import Path

BLOCKLIST = Path(__file__).resolve().parents[3] / "rl" / "gpu-live-blocklist.json"


def load_blocklist() -> dict:
    data = json.loads(BLOCKLIST.read_text(encoding="utf-8"))
    return {row["track"]: row for row in data["tracks"]}


def assert_supported(track: str) -> None:
    rows = load_blocklist()
    row = rows.get(track)
    if row is None:
        return
    reasons = []
    if row.get("movingObstacleOnly"):
        reasons.append("moving obstacles")
    if row.get("railTriangles"):
        reasons.append("rails")
    raise SystemExit(
        f"GPU live path refuses map {track}: unsupported {', '.join(reasons) or 'dynamic mechanics'}; "
        "use the default JS env-server for this map"
    )
