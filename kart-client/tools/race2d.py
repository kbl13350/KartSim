"""Takes what races against others show in 2D out of the game (tools/export/race2d.js) into .work/race2d:  python3 tools/race2d.py
"race2d.py check [scene,scene]" lets the web client's own code draw the made-up races of race2d_scenes.json into .work/race2d/web,
to hold the client's -dev-display against. "race2d.py pack" writes it for the client: Unity/Assets/GameTouch/Resources/race
(like the other pictures of the game not in git). Set KART_RESOURCE_ROOT as for the other exporters."""
import gzip
import hashlib
import json
import shutil
import sys
import unicodedata

from PIL import Image

import web_export
from physics_scene import HERE, WORK

OUT = WORK / "race2d"
ENDINGS = {"race2d": ".json", "cover": ".bytes", "places": ".json"}

PACK = HERE.parent / "Unity" / "Assets" / "GameTouch" / "Resources" / "race"
# File names that every system takes.
NAMES = {"board/rank_slot_observer2": "spot", "board/rank_slot_observer": "spot-line", "board/내순위표시_2": "own", "board/내순위표시_1": "own-line", "board/digit_rank_basic": "rank", "board/out@zz": "out",
    "board/big_num": "big", "board/small_num": "count", "board/st": "st", "board/diagonal": "diagonal", "item/공격당함@zz": "attacked", "item/효과적용@zz": "applied",
    "item/말풍선_슬롯2개_위치값슬롯3과동일": "balloon2", "item/말풍선_슬롯3개_위치값슬롯2와동일": "balloon3", "item/설정아이콘_01": "wrench", "notice/_none": "notice/none", "banner/2d_1S_통합@cn": "banner",
    "banner/finish-count": "finish-count", "mark-own-0": "mark-own", "mark-other-0": "mark-other"}
# These take the colour of a racer: white, with the cover they had.
TINTED = {"spot", "own"}

def pack():
    found = json.loads((OUT / "race2d.json").read_text())
    if PACK.exists(): shutil.rmtree(PACK)
    normal, names = lambda text: unicodedata.normalize("NFC", str(text)), {}
    for number, path in enumerate(sorted((OUT / "picture").rglob("*.png"))):
        name = normal(path.relative_to(OUT / "picture").with_suffix(""))
        kind = name.split("/")[0]
        new = NAMES.get(name) or (f"result/{number}" if kind == "result" else name.replace("item/", "").replace("@zz", ""))
        if not new.isascii(): continue
        names[name] = new
        (PACK / new).parent.mkdir(parents=True, exist_ok=True)
        if new in TINTED:
            cover = Image.open(path).convert("RGBA").getchannel("A")
            Image.merge("RGBA", (*[Image.new("L", cover.size, 255)] * 3, cover)).save(PACK / f"{new}.png")
        else: shutil.copy(path, PACK / f"{new}.png")
    def renamed(value):
        if isinstance(value, dict): return {key: renamed(item) for key, item in value.items() if item not in (None, False, "")}
        if isinstance(value, list): return [renamed(item) for item in value]
        return names.get(normal(value), value) if isinstance(value, str) else value
    (PACK / "cover").mkdir(exist_ok=True)
    files = {}
    for cover in found["covers"]:
        body = (OUT / "cover" / f"{cover['name']}.bytes").read_bytes()
        cover["file"] = files.setdefault(hashlib.md5(body).hexdigest(), cover["name"])
        if cover["file"] == cover["name"]: (PACK / "cover" / f"{cover['name']}.bytes").write_bytes(gzip.compress(body, 9, mtime=0))
    data = {key: renamed(found[key]) for key in ("teamGauge", "item", "covers", "results", "titles", "dyes", "teams", "card", "advance")}
    for nodes in data["teamGauge"].values():
        for node in nodes:
            if "uv" in node: node["uv"] = [int(value) for value in node["uv"].split()]
    data["sizes"] = {names[normal(name)]: size for name, size in found["sizes"].items() if normal(name) in names}
    (PACK / "race.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print(f"{len(names)} pictures, {sum(path.stat().st_size for path in PACK.rglob('*') if path.is_file()) / 1e6:.1f} MB")

def keep(name, body):
    if name == "done": return
    path = OUT / (name + ENDINGS.get(name.split("/")[0], ".png"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)

def main():
    if sys.argv[1:] == ["pack"]: return pack()
    if sys.argv[1:2] == ["check"]:
        query = {"scenes": (HERE / "race2d_scenes.json").read_text(), **({"only": sys.argv[2]} if len(sys.argv) > 2 else {})}
        return web_export.session("race2d-check.js", web_export.bundle("race2d-check.js"), query, "done", keep, 200)
    web_export.session("race2d.js", web_export.bundle("race2d.js"), {}, "race2d", keep, 200)
    failed = json.loads((OUT / "race2d.json").read_text())["failed"]
    if failed: raise SystemExit(f"not exported: {failed}")

if __name__ == "__main__": main()
