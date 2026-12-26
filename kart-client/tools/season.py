#!/usr/bin/env python3
"""Writes the windows of the season and of 任务 out of the game packs into .work/season-art (tools/export/season.js); tools/webui_season.py packs them.
    python3 tools/season.py [windows] [films]"""
import sys
from web_export import WORK, bundle, session

ART = WORK / "season-art"

if __name__ == "__main__":
    ART.mkdir(exist_ok=True)
    def receive(name, body):
        kind, _, item = name.partition("/")
        if kind == "picture": (ART / f"{item}.png").write_bytes(body)
        elif kind != "done": (ART / f"{kind}.json").write_bytes(body)
    script = bundle("season.js")
    for part in sys.argv[1:] or ["windows", "films"]: session("season.js", script, {"part": part}, "done", receive, 400)
    print({file.name: file.stat().st_size for file in ART.glob("*.json")}, len(list(ART.glob("*.png"))), "pictures")
