"""Takes what the rooms' other games show in 2D out of the game (tools/export/arena2d.js) into .work/arena2d and writes it for the
client: Unity/Assets/GameTouch/Resources/arena (like the other pictures of the game not in git):  python3 tools/arena2d.py
Set KART_RESOURCE_ROOT as for the other exporters. "arena2d.py pack" writes it again from what was taken."""
import gzip
import json
import shutil
import sys
import unicodedata

from PIL import Image

import web_export
from physics_scene import HERE, WORK

OUT = WORK / "arena2d"
PACK = HERE.parent / "Unity" / "Assets" / "GameTouch" / "Resources" / "arena"

def pack():
    found = json.loads((OUT / "arena2d.json").read_text())
    if PACK.exists(): shutil.rmtree(PACK)
    normal, names = lambda text: unicodedata.normalize("NFC", str(text)), {}
    for number, path in enumerate(sorted((OUT / "picture").rglob("*.png"))):
        name = normal(path.relative_to(OUT / "picture").with_suffix(""))
        folder = name.split("/")[0]
        names[name] = name if folder in ("cover", "death", "film", "giant", "mark-flag", "mark-flag1", "room") and name.isascii() else f"{folder}/{number}"
        (PACK / names[name]).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, PACK / f"{names[name]}.png")
    def renamed(value):
        if isinstance(value, dict): return {key: renamed(item) for key, item in value.items() if item not in (None, False, "")}
        if isinstance(value, list): return [renamed(item) for item in value]
        return names.get(normal(value), value) if isinstance(value, str) else value
    (PACK / "cover").mkdir(exist_ok=True)
    for nodes in found["pages"].values():
        for node in nodes:
            if "uv" in node: node["part"] = [float(value) for value in node.pop("uv").split()]
    # Unity takes no picture larger than 2048 pixels as it is.
    for film in found["films"]:
        wide, high = (side + 2 for side in film["cell"])
        across, down, whole = 2048 // wide, 2048 // high, Image.open(PACK / f"{names[normal(film['picture'])]}.png")
        for first in range(0, film["frames"], across * down):
            count = min(across * down, film["frames"] - first)
            page = Image.new("RGBA", (across * wide, -(-count // across) * high))
            for at in range(count):
                x, y = (first + at) % film["columns"] * wide, (first + at) // film["columns"] * high
                page.paste(whole.crop((x, y, x + wide, y + high)), (at % across * wide, at // across * high))
            page.save(PACK / "film" / f"{film['name']}-{first // (across * down)}.png")
        (PACK / f"{names[normal(film['picture'])]}.png").unlink()
        film.update(picture=f"film/{film['name']}-", columns=across, rows=down)
    for cover in found["covers"]:
        cover["file"] = cover["name"]
        (PACK / "cover" / f"{cover['name']}.bytes").write_bytes(gzip.compress((OUT / "cover" / f"{cover['name']}.bytes").read_bytes(), 9, mtime=0))
    (PACK / "arena.json").write_text(json.dumps({key: renamed(found[key]) for key in ("pages", "covers", "films", "giant", "rp", "words", "cards", "own", "ownFlag")}, ensure_ascii=False, separators=(",", ":")))
    print(f"{len(names)} pictures, {sum(path.stat().st_size for path in PACK.rglob('*') if path.is_file()) / 1e6:.1f} MB")

def keep(name, body):
    path = OUT / (name + {"arena2d": ".json", "cover": ".bytes"}.get(name.split("/")[0], ".png"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)

def main():
    if sys.argv[1:] != ["pack"]:
        if OUT.exists(): shutil.rmtree(OUT)
        web_export.session("arena2d.js", web_export.bundle("arena2d.js"), {}, "arena2d", keep, 200)
        failed = json.loads((OUT / "arena2d.json").read_text())["failed"]
        if failed: raise SystemExit("not exported: " + "\n".join(f"{name}: {text[:600]}" for name, text in failed.items()))
    pack()

if __name__ == "__main__": main()
