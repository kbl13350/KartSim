#!/usr/bin/env python3
"""Writes the windows of 奖励箱, 车手信息, 聊天, 好友 and 俱乐部 out of the game packs into .work/social-art (tools/export/social.js); tools/webui_social.py packs them.
    python3 tools/social.py"""
from web_export import WORK, bundle, session

ART = WORK / "social-art"

if __name__ == "__main__":
    ART.mkdir(exist_ok=True)
    def receive(name, body):
        kind, _, item = name.partition("/")
        if kind == "picture": (ART / f"{item}.png").write_bytes(body)
        elif kind != "done": (ART / f"{kind}.json").write_bytes(body)
    session("social.js", bundle("social.js"), {}, "done", receive, 400)
    print({file.name: file.stat().st_size for file in ART.glob("*.json")}, len(list(ART.glob("*.png"))), "pictures")
