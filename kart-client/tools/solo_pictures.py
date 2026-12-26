#!/usr/bin/env python3
"""Paints the parts of the single player pages (backdrops and promotions of the season, track picker, settings) with the web
client's own code:   python3 tools/solo_pictures.py [parts: ready menus season picker settings gifts music]
Writes .work/plates/solo/*.png and solo.json, from which tools/webui.py makes what the game shows."""
import json
import sys

import web_export
from physics_scene import ROOT, WORK

OUT = WORK / "plates" / "solo"
MISSIONS = ROOT / "server-go" / "internal" / "data" / "timeattack" / "missions.json"


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    def receive(name, body):
        if name.startswith("picture/"):
            path = OUT / f"{name.removeprefix('picture/')}.png"
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(body)
        elif name == "about":
            place = OUT / "solo.json"
            about = {**(json.loads(place.read_text("utf-8")) if place.exists() else {}), **json.loads(body)}
            place.write_text(json.dumps(about, ensure_ascii=False, indent=1), "utf-8")

    stocks = json.loads(MISSIONS.read_text("utf-8"))["rewardStocks"].values()
    gifts = sorted({f"{item['category']}:{item['itemId']}" for stock in stocks for item in stock.get("items", [])[:1]})
    web_export.session("solo.js", web_export.bundle("solo.js"), {"gifts": ",".join(gifts), **({"parts": ",".join(sys.argv[1:])} if sys.argv[1:] else {})}, "about", receive, 600)
    print(f"{len(list(OUT.glob('*.png')))} pictures")


if __name__ == "__main__":
    main()
