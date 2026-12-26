"""Takes the loading picture and the logo out of the game:  python3 tools/ui_art.py   (needs Pillow; not in git)"""
import io

from PIL import Image

import web_export
from physics_scene import HERE

OUT = HERE.parent / "Unity" / "Assets" / "GameTouch" / "Resources"
OUT.mkdir(parents=True, exist_ok=True)
for name, path in (("ui_loading.jpg", "zeta_/cn/loading/백기사_신_로딩페이지_1920.png"), ("ui_logo.png", "zeta_/cn/loading/logo.png")):
    picture = Image.open(io.BytesIO(web_export.export("picture.js", {"path": path}, "picture")))
    picture.convert("RGB" if name.endswith("jpg") else "RGBA").save(OUT / name, quality=92)
