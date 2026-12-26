"""Draws the line icons: the web client's own for kinds of items (shown while an item has no picture), and the interface's:  python3 tools/item_icons.py   (needs Pillow)"""
import io

from PIL import Image

import web_export
from physics_scene import HERE

KINDS = ["kart", "character", "pet", "flyingPet", "balloon", "headBand", "goggle", "handGearL", "color", "dye", "aura", "skidMark", "plate", "etc",
         "shop", "bag", "person", "race", "box", "lock", "gift",
         "home_video", "home_grid", "home_board", "home_charge", "home_perks", "home_top", "home_mail", "home_gear", "home_wifi", "home_plus", "home_chat", "home_lock", "home_cards", "home_people", "home_house", "home_bulb", "home_wheel", "home_cart", "home_gift", "home_lucky", "home_castle", "home_versus", "home_letter", "home_bell", "home_banquet", "home_star", "home_badge", "home_hexagon"]
OUT = HERE.parent / "Unity" / "Assets" / "Icons" / "Resources"
sheet = Image.open(io.BytesIO(web_export.export("icons.js", {"kinds": ",".join(KINDS)}, "icons"))).convert("RGBA")
OUT.mkdir(parents=True, exist_ok=True)
for index, kind in enumerate(KINDS):
    sheet.crop((256 * index, 0, 256 * index + 256, 192)).save(OUT / f"{kind if '_' in kind else 'item_' + kind}.png")
