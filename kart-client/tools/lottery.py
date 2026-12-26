#!/usr/bin/env python3
"""Writes 寻宝, 精品道具场 and BINGO2 out of the game packs into .work/lottery-art (tools/export/lottery.js); tools/webui_lottery.py packs them.
    python3 tools/lottery.py [films|ground [name=value]…]"""
import sys

from web_export import WORK, bundle, session

ART = WORK / "lottery-art"

if __name__ == "__main__":
    ART.mkdir(exist_ok=True)
    def receive(name, body):
        kind, _, item = name.partition("/")
        if kind in ("picture", "film"): (ART / (item.replace("/", "-") if kind == "picture" else f"film-{item}")).with_suffix(".png").write_bytes(body)
        elif kind == "cover": (ART / f"{item}.bytes").write_bytes(body)
        elif kind != "done": (ART / f"{kind}.json").write_bytes(body)
    query = {"part": sys.argv[1], **dict(one.split("=", 1) for one in sys.argv[2:])} if sys.argv[1:] else {}
    session("lottery.js", bundle("lottery.js"), query, "done", receive, 400)
    print({file.name: file.stat().st_size for file in ART.glob("*.json")}, len(list(ART.glob("*.png"))), "pictures")
