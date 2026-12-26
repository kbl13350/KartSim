"""Draws the phone's speed display and drift gauge:  python3 tools/race_dash.py

Shapes, places and colours are measured on a race picture of the mobile game (KartRider Rush+, 1920 x 1080), in the units
of the client's interface (900 to the screen's height); nothing is copied from it. Writes dash_*.png into
Unity/Assets/GameTouch/Resources, where RaceDash.cs expects them. Needs Pillow and numpy.
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "Unity/Assets/GameTouch/Resources"
FINE, KEPT = 10, 2.5  # pixels to a unit while drawing, and in the file


class Sheet:
    """A drawing board in units with x from its middle and y from its lower edge."""
    def __init__(self, width, height):
        self.size = (round(width * FINE), round(height * FINE))
        self.image = Image.new("RGBA", self.size)

    def mask(self, *shapes):
        mask = Image.new("L", self.size)
        pen = ImageDraw.Draw(mask)
        for shape in shapes:
            pen.polygon([(self.size[0] / 2 + x * FINE, self.size[1] - y * FINE) for x, y in shape], fill=255)
        return mask

    @staticmethod
    def rounded(mask, by):
        """Without sharp corners."""
        return mask.filter(ImageFilter.GaussianBlur(by * FINE)).point(lambda value: max(0, min(255, (value - 128) * 10 + 128)))

    def light(self, mask, color, alpha=1.0, blur=0.0):
        """Lays a colour (or a picture of colours) through a mask over what is there."""
        if blur:
            mask = mask.filter(ImageFilter.GaussianBlur(blur * FINE))
        layer = color if isinstance(color, Image.Image) else Image.new("RGBA", self.size, (*color, 255))
        layer = layer.copy()
        layer.putalpha(mask.point(lambda value: min(255, round(value * alpha))))
        self.image = Image.alpha_composite(self.image, layer)

    def slope(self, stops, low, high):
        """Colours by height: stops are (part of the way from low to high, colour)."""
        rows = (self.size[1] - np.arange(self.size[1]) - 0.5) / FINE
        part = np.clip((rows - low) / (high - low), 0, 1)
        places = [stop[0] for stop in stops]
        rgb = np.stack([np.interp(part, places, [stop[1][i] for stop in stops]) for i in range(3)], 1)
        picture = np.zeros((self.size[1], self.size[0], 4), np.uint8)
        picture[..., :3], picture[..., 3] = rgb[:, None], 255
        return Image.fromarray(picture, "RGBA")

    def save(self, name):
        # Clear pixels keep a neighbour's colour, or a dark rim shows where the picture is drawn smaller.
        size = tuple(round(side / FINE * KEPT) for side in self.size)
        data = np.asarray(self.image, float)
        cover = data[..., 3:] / 255
        thick = [Image.fromarray(layer.astype(np.float32), "F").resize(size, Image.LANCZOS) for layer in np.moveaxis(np.dstack([data[..., :3] * cover, cover]), 2, 0)]
        thick = np.dstack([np.asarray(layer) for layer in thick])
        cover = np.clip(thick[..., 3:], 0, 1)
        color = np.where(cover > 0.002, thick[..., :3] / np.maximum(cover, 0.002), np.array([255, 255, 255.0]))
        OUT.mkdir(parents=True, exist_ok=True)
        Image.fromarray(np.dstack([color.clip(0, 255), cover * 255]).round().astype(np.uint8), "RGBA").save(OUT / f"dash_{name}.png", optimize=True)


def side(low, high, at, steps=24):
    """The dial's edge between two heights: `at` gives how far from the middle it is."""
    return [(at(low + (high - low) * i / steps), low + (high - low) * i / steps) for i in range(steps + 1)]


def dial(name, blocks, line, middle, glow):
    sheet = Sheet(460, 100)
    top = 64
    # Measured half widths, as smooth curves.
    curve = lambda *wide: np.poly1d(np.polyfit([0, 16, 32, 46, 57, 64], wide, 3))
    outer, inner, rim = curve(176, 165, 151, 134, 118, 104), curve(140, 133, 123, 111, 99, 89), curve(131, 125, 116, 105, 94, 85)
    whole = sheet.mask([(x, y) for x, y in side(0, top, outer)] + [(-x, y) for x, y in reversed(side(0, top, outer))])
    sheet.light(whole, glow, 0.55, 7)
    body = sheet.mask([(x, y) for x, y in side(0, top, rim)] + [(-x, y) for x, y in reversed(side(0, top, rim))])
    sheet.light(body, sheet.slope(middle, 0, top), 0.8)
    for x, wide in ((-70, 46), (0, 70), (70, 46)):  # light that comes up from below
        spot = Image.new("L", sheet.size)
        ImageDraw.Draw(spot).ellipse([sheet.size[0] / 2 + (x - wide) * FINE, sheet.size[1] - 14 * FINE, sheet.size[0] / 2 + (x + wide) * FINE, sheet.size[1] + 14 * FINE], fill=130)
        sheet.light(ImageChops.multiply(spot.filter(ImageFilter.GaussianBlur(9 * FINE)), body), line, 0.8)
    edges = [0, 10.5, 22.5, 33.5, 44.5, 54, 63]
    for i, color in enumerate(blocks):
        low, high = edges[i] + (0.9 if i else 0), edges[i + 1] - 0.9
        for turn in (-1, 1):
            block = sheet.mask([(turn * x, y) for x, y in side(low, high, outer, 6) + side(low, high, inner, 6)[::-1]])
            sheet.light(block, color, 0.9, 2.2)
            sheet.light(block, color)
    for turn in (-1, 1):
        sheet.light(sheet.mask([(turn * x, y) for x, y in side(0, top, lambda y: rim(y) + 3.4) + side(0, top, rim)[::-1]]), line, 0.8)
        for y, x in ((7.5, 118), (26, 111), (40, 102), (54, 89)):  # short marks inside
            sheet.light(sheet.mask([(turn * x, y - 1), (turn * (x - 8.5), y - 1), (turn * (x - 8.5), y + 1), (turn * x, y + 1)]), line, 0.9)
    sheet.save(name)


def gauge():
    width, height = 255, 21
    def box(grow):
        x, low, high = width / 2 + grow, 20 - grow, 20 + height + grow
        return [(-x, low), (x, low), (x, high), (-x, high)]
    sheet = Sheet(300, 61)
    frame = ImageChops.subtract(sheet.mask(box(0)), sheet.mask(box(-1.7)))
    sheet.light(sheet.mask(box(0)), (40, 34, 26), 0.6)
    sheet.light(ImageChops.multiply(ImageChops.subtract(sheet.mask(box(0)), sheet.mask(box(-5))).filter(ImageFilter.GaussianBlur(3 * FINE)), sheet.mask(box(0))), (150, 105, 55), 0.55)
    sheet.light(frame, (255, 176, 84), 1.0, 2.6)
    sheet.light(frame, (255, 214, 158))
    sheet.save("frame")
    # What fills it: bright yellow with darker flakes, the same at both ends so that it can run.
    rng, size = np.random.default_rng(7), (512, 64)
    noise = np.zeros(size[::-1])
    for grain, share in ((26, 0.6), (11, 0.4)):
        spots = Image.fromarray((rng.random(size[::-1]) * 255).astype(np.uint8)).resize(size)
        wide = np.tile(np.asarray(spots), (3, 3))
        soft = np.asarray(Image.fromarray(wide).filter(ImageFilter.GaussianBlur((grain, grain / 3.2))), float)[size[1]:2 * size[1], size[0]:2 * size[0]]
        noise += share * (soft - soft.mean()) / max(soft.std(), 1)
    flakes = np.clip((noise - 0.35) * 2.2, 0, 1)[..., None]
    color = np.array([255, 242, 78.0]) * (1 - flakes) + np.array([250, 204, 62.0]) * flakes
    Image.fromarray(np.dstack([color, np.full(size[::-1], 255)]).round().astype(np.uint8), "RGBA").save(OUT / "dash_fill.png", optimize=True)
    # The light at its end.
    yy, xx = np.mgrid[:240, :80]
    x, y = (xx - 39.5) / 40, (yy - 119.5) / 120
    ray = np.exp(-(x / 0.10) ** 2) * np.clip(1 - np.abs(y), 0, 1) ** 2.2
    core = np.exp(-(x / 0.42) ** 2 - (y / 0.2) ** 2)
    cover = np.clip(ray * 0.9 + core * 0.85, 0, 1)
    white = np.clip(np.exp(-(x / 0.09) ** 2 - (y / 0.3) ** 4) + core * 0.25, 0, 1)[..., None]
    color = np.array([255, 196, 104.0]) * (1 - white) + 255 * white
    Image.fromarray(np.dstack([color, cover * 255]).round().astype(np.uint8), "RGBA").save(OUT / "dash_spark.png", optimize=True)


# Which of the seven bars a figure has: top, upper left, upper right, middle, lower left, lower right, bottom.
BARS = ["1110111", "0010010", "1011101", "1011011", "0111010", "1101011", "1101111", "1010010", "1111111", "1111011"]
CELL, TALL = 40, 58  # of one figure in the file, with room for its glow; the figure itself is 26 wide and 41 high


def bars(which, width=23.0, height=41.0, thick=6.0, gap=0.8):
    """The bars as polygons, leaning like the original's, from the middle of the foot."""
    half, cut = height / 2, thick * 0.55
    def flat(y, inside):  # a lying bar; `inside` is 1 when its long edge is up, -1 when it is down, 0 for the middle one
        x = width / 2 - gap
        if inside == 0:
            t = thick / 2
            return [(-x + 1, y), (-x + 1 + t, y + t), (x - 1 - t, y + t), (x - 1, y), (x - 1 - t, y - t), (-x + 1 + t, y - t)]
        return [(-x, y), (x, y), (x - thick, y - inside * thick), (-x + thick, y - inside * thick)]
    def upright(turn, low, high, foot, head):  # `foot`, `head`: how much shorter the inner edge is at that end
        return [(turn * width / 2, low), (turn * width / 2, high), (turn * (width / 2 - thick), high - head), (turn * (width / 2 - thick), low + foot)]
    shapes = [flat(height, 1), upright(-1, half + gap, height - gap, cut, thick), upright(1, half + gap, height - gap, cut, thick), flat(half, 0),
              upright(-1, gap, half - gap, thick, cut), upright(1, gap, half - gap, thick, cut), flat(0, -1)]
    return [[(x + (y - half) * 0.16, y) for x, y in shape] for shape, on in zip(shapes, which) if on == "1"]


def figures():
    sheet = Sheet(CELL * 11, TALL)
    shapes = []
    for figure in range(11):
        middle, low = (figure - 5) * CELL, (TALL - 41) / 2
        for shape in bars(BARS[figure]) if figure < 10 else [[(np.cos(a) * 3.2 - 2.5, 3.2 + np.sin(a) * 3.2) for a in np.linspace(0, 6.283, 24)]]:
            shapes.append([(middle + x, low + y) for x, y in shape])
    lit = sheet.rounded(sheet.mask(*shapes), 0.75)
    sheet.light(lit, (214, 206, 60), 1.0, 2.4)
    sheet.light(lit, (232, 222, 96), 0.9, 0.9)
    sheet.light(lit, (255, 255, 238))
    sheet.save("figures")


def label():
    """The gauge's name in the same bars: n₂o."""
    sheet = Sheet(56, 25)
    def put(which, x, y, width, height, thick):
        return [[(px + x, py + y) for px, py in shape] for shape in bars(which, width, height, thick, -0.7)]
    shapes = put("1110110", -16, 4, 13, 17, 3.2) + put(BARS[2], 1, 4, 9, 10, 2.4) + put(BARS[0], 17, 4, 13, 17, 3.2)
    lit = sheet.rounded(sheet.mask(*shapes), 0.7)
    sheet.light(lit, (22, 26, 34), 0.9, 1.2)
    sheet.light(lit, (206, 208, 204), 0.95)
    sheet.save("name")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    dial("dial", [(116, 250, 255), (116, 246, 255), (112, 236, 255), (104, 210, 255), (94, 170, 255), (104, 140, 242)], (150, 224, 232),
         [(0, (92, 164, 178)), (0.5, (66, 112, 122)), (1, (58, 84, 92))], (64, 200, 255))
    dial("dial_boost", [(255, 240, 120), (255, 226, 92), (255, 208, 76), (255, 184, 66), (250, 156, 62), (236, 126, 66)], (255, 226, 150),
         [(0, (190, 120, 58)), (0.5, (122, 76, 50)), (1, (84, 58, 52))], (255, 164, 50))
    gauge()
    figures()
    label()
