"""Compares what moves on exported tracks with the web client's own scene, at some 250 moments of 200 seconds.

    python3 tests/motion_check.py mine_R01 world_R10 …
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import web_export  # noqa: E402

web_export.session("track", web_export.bundle("track.js"), {"list": ",".join(sys.argv[1:]), "check": "1"}, "done",
                   lambda name, body: print(name, body.decode("utf-8", "replace")) if name.split("/")[0] in ("item", "failed") else None, 120)
