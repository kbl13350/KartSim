"""Takes the desktop's race display (tachometers, small maps, banners, figures) out of the game into .work/hud, for tools/webui.py:
    python3 tools/hud.py        (tools/export/hud.js; about two minutes)"""
import json
import shutil

import web_export
from physics_scene import HERE

OUT = HERE.parent / ".work" / "hud"


def keep(name, body):
    path = OUT / (name + (".json" if name == "hud" else ".raw" if name.startswith("film/") else ".png"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    web_export.session("hud.js", web_export.bundle("hud.js"), {}, "hud", keep, 600)
    found = json.loads((OUT / "hud.json").read_text("utf-8"))
    print(f"{len(found['karts'])} karts, {len(found['tachos'])} tachometers, {len(found['maps'])} maps, {len(found['failed'])} failed")
    for name, text in found["failed"].items():
        print(f"  {name}: {text[:160]}")


if __name__ == "__main__":
    main()
