"""Makes the on-screen buttons from the mobile game's own pictures:  python3 tools/touch_buttons.py

The mobile game's button files are not published, so the buttons are cut out of the publisher's App Store screenshots
(KartRider Rush+): the see-through plates are rebuilt, the symbols are the original pixels freed from the road behind
them, and what a banner or a light streak covers is completed from the symmetric half. The booster symbol is the PC
game's own item picture. Writes Unity/Assets/GameTouch/Resources/touch_<name>[_down].png; like all game resources they
stay out of git. Needs Python 3.10+ with Pillow and numpy, and what tools/export.py needs.
"""
import io
import json
import re
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import web_export

OUT = Path(__file__).resolve().parent.parent / "Unity/Assets/GameTouch/Resources"
STORE = "https://itunes.apple.com/lookup?id=1466736988&country=sg"  # KartRider Rush+, Nexon
SIZE, BIG = 512, 1024  # drawn at twice the size, then shrunk
BLUE = np.array([96, 190, 240.0])


def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as answer:
        return answer.read(10_000_000)


def symbol(picture, center, radius, turned=False, channel=None):
    """The bright symbol inside a dark plate, as a BIG square: colour and coverage without what shines through."""
    x, y = center
    part = picture.crop((round(x - radius), round(y - radius), round(x + radius), round(y + radius))).resize((BIG, BIG), Image.LANCZOS)
    rgb = np.asarray(part, float)
    light = rgb.max(axis=2) if channel is None else rgb[..., channel]
    if turned:  # the lower half, turned by 180 degrees, replaces the upper one
        half = BIG // 2
        rgb[:half], light[:half] = rgb[half:][::-1, ::-1], light[half:][::-1, ::-1]
    dark, bright = np.percentile(light, 30), np.percentile(light, 99.3)
    cover = np.clip((light - dark - 0.16 * (bright - dark)) / (0.45 * (bright - dark)), 0, 1)
    yy, xx = np.mgrid[:BIG, :BIG] / (BIG / 2) - 1
    cover *= np.hypot(xx, yy) < 0.93
    shade = np.clip(rgb * (238 / bright), 0, 255)
    return np.dstack([shade, cover * 255]).clip(0, 255).astype(np.uint8)


def scaled(layer, size, at=(0.5, 0.5)):
    """`layer` at `size` of the button's width, on an empty square."""
    canvas = Image.new("RGBA", (BIG, BIG))
    side = round(BIG * size)
    item = (layer if isinstance(layer, Image.Image) else Image.fromarray(layer, "RGBA")).resize((side, side), Image.LANCZOS)
    canvas.paste(item, (round(BIG * at[0] - side / 2), round(BIG * at[1] - side / 2)))
    return canvas


def filled(mask, color, alpha):
    layer = np.zeros((BIG, BIG, 4))
    layer[..., :3] = color
    layer[..., 3] = np.asarray(mask, float) * alpha
    return Image.fromarray(layer.clip(0, 255).astype(np.uint8), "RGBA")


def shrunk(mask, by):
    return mask.filter(ImageFilter.GaussianBlur(by / 2)).point(lambda v: 255 if v > 254 - 6 else 0).filter(ImageFilter.GaussianBlur(1.5)) \
        if by else mask


def plate(mask, inner, down):
    """The mobile game's plate: a dark see-through shape with a thin light line; pale blue and glowing while held."""
    line = Image.fromarray(np.clip(np.asarray(inner, int) - np.asarray(shrunk(inner, 12), int), 0, 255).astype(np.uint8))
    canvas = Image.new("RGBA", (BIG, BIG))
    if down:
        canvas.alpha_composite(filled(mask.filter(ImageFilter.GaussianBlur(26)), (70, 190, 255), 0.9))
        canvas.alpha_composite(filled(mask, (40, 120, 185), 0.75))
        canvas.alpha_composite(filled(inner, BLUE, 0.85))
        gradient = np.asarray(inner, float) * np.linspace(0, 0.45, BIG)[:, None]
        canvas.alpha_composite(filled(gradient, (235, 248, 255), 1))
        canvas.alpha_composite(filled(line, (240, 252, 255), 0.95))
    else:
        canvas.alpha_composite(filled(mask, (12, 14, 18), 0.42))
        canvas.alpha_composite(filled(inner, (8, 10, 14), 0.36))
        canvas.alpha_composite(filled(line, (225, 235, 245), 0.38))
    return canvas


def shape(draw):
    mask = Image.new("L", (BIG, BIG))
    draw(ImageDraw.Draw(mask))
    return mask.filter(ImageFilter.GaussianBlur(1.5))


def disc(radius):
    middle = BIG / 2
    return shape(lambda d: d.ellipse([middle - radius * BIG] * 2 + [middle + radius * BIG] * 2, fill=255))


def tinted(layer, color):
    pixels = np.asarray(layer).copy()
    pixels[..., :3] = color
    return Image.fromarray(pixels, "RGBA")


def save(name, normal, down):
    OUT.mkdir(parents=True, exist_ok=True)
    for suffix, picture in (("", normal), ("_down", down)):
        picture.resize((SIZE, SIZE), Image.LANCZOS).save(OUT / f"touch_{name}{suffix}.png")


HELD = (24, 104, 170)  # symbols on a held button


def icon(name, layer):
    layer.resize((256, 256), Image.LANCZOS).save(OUT / f"{name}.png")


def button(name, layer, radius=0.43, held=HELD):
    outer, inner = disc(radius), disc(radius * 0.9)
    pictures = [plate(outer, inner, down) for down in (False, True)]
    pictures[0].alpha_composite(layer)
    pictures[1].alpha_composite(tinted(layer, held) if held else layer)
    save(name, *pictures)


def main():
    shots = json.loads(fetch(STORE))["results"][0]["screenshotUrls"]
    battle = next(url for url in shots if "battle" in url)
    def shot(url):
        return Image.open(io.BytesIO(fetch(re.sub(r"/\d+x\d+bb\.jpg$", "/2208x1242bb.jpg", url)))).convert("RGB")
    picture = shot(battle)
    if picture.size != (2208, 1242) or len(shots) < 5:
        raise SystemExit("the App Store screenshot has changed; the button positions below no longer fit")

    # Steering: a triangle with a waist, traced from the screenshot (x to the left, y from its axis, in pixels).
    points = [(84, 0), (86, 22), (96, 46), (116, 70), (146, 92), (190, 116), (240, 140), (290, 162), (325, 173), (346, 175), (366, 170),
              (381, 158), (389, 141), (392, 118), (390, 95), (382, 70), (371, 45), (364, 22), (362, 0)]
    outline = points + [(x, -y) for x, y in reversed(points[1:-1])]
    scale, middle = BIG * 0.86 / 350, (84 + 392) / 2
    mask = shape(lambda d: d.polygon([((x - middle) * scale + BIG / 2, y * scale + BIG / 2) for x, y in outline], fill=255))
    mask = mask.filter(ImageFilter.GaussianBlur(14)).point(lambda v: 255 if v > 127 else 0).filter(ImageFilter.GaussianBlur(1.5))
    chevron = symbol(picture, (243, 970), 62)
    chevron = scaled(chevron, 124 * scale / BIG, ((243 - middle) * scale / BIG + 0.5, 0.5))
    normal, down = plate(mask, shrunk(mask, 34), False), plate(mask, shrunk(mask, 34), True)
    normal.alpha_composite(chevron)
    down.alpha_composite(tinted(chevron, HELD))
    save("left", normal, down)
    save("right", normal.transpose(Image.FLIP_LEFT_RIGHT), down.transpose(Image.FLIP_LEFT_RIGHT))

    button("drift", scaled(symbol(picture, (1943, 972), 118), 118 / 135 * 0.86))
    button("small", scaled(symbol(picture, (1650, 820), 55), 0.86), held=(255, 255, 255))
    button("reset", scaled(symbol(picture, (78.3, 640.5), 46, turned=True), 0.78))
    # The gear and the arrow of the other screens, on shots where they stand against plain blue.
    icon("ui_gear", scaled(symbol(shot(shots[2]), (2066, 50), 32, channel=0), 1))
    icon("ui_back", scaled(symbol(shot(shots[4]), (131, 47), 62, channel=1), 1))
    booster = Image.open(io.BytesIO(web_export.export("picture.js", {"path": "item/slot/item6.png"}, "picture"))).convert("RGBA")
    icon("ui_n2o", scaled(booster.crop(booster.getbbox()), 0.9))
    button("slot", Image.new("RGBA", (BIG, BIG)), held=None)
    button("boost", scaled(booster.crop(booster.getbbox()).resize((512, 512), Image.LANCZOS), 0.5), held=None)

    # Too small in every screenshot to cut out: redrawn after them.
    def brake(d):
        for y, half in ((0.40, 0.17), (0.50, 0.155), (0.60, 0.14)):
            d.line([(BIG * (0.5 - half), BIG * y), (BIG * (0.5 + half), BIG * y)], fill=255, width=34)
    corners = lambda grow: [(BIG * x, BIG * y) for x, y in ((.13 - grow, .16 - grow), (.87 + grow, .16 - grow), (.80 + grow, .84 + grow), (.20 - grow, .84 + grow))]
    def rounded(grow):
        flat = shape(lambda d: d.polygon(corners(grow), fill=255))
        return flat.filter(ImageFilter.GaussianBlur(40)).point(lambda v: 255 if v > 127 else 0).filter(ImageFilter.GaussianBlur(1.5))
    lines = filled(shape(brake), (228, 234, 242), 0.95)
    pictures = [plate(rounded(0), rounded(-0.05), held) for held in (False, True)]
    pictures[0].alpha_composite(lines)
    pictures[1].alpha_composite(tinted(lines, HELD))
    save("brake", *pictures)
    bolt = [(.56, .26), (.35, .54), (.48, .54), (.42, .76), (.66, .44), (.53, .44)]
    button("exceed", filled(shape(lambda d: d.polygon([(BIG * x, BIG * y) for x, y in bolt], fill=255)), (228, 234, 242), 0.95))
    print(f"buttons written to {OUT}")


if __name__ == "__main__":
    main()
