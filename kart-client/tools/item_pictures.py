"""
Draws every item of the shop with the web client's own shop renderer, for the shop and the inventory, and takes the
pictures of all tracks:
    python3 tools/item_pictures.py [items] [cards] [places] [gifts]        (needs Pillow and numpy; some minutes)
Writes items.pak and cards.pak into Unity/Assets/StreamingAssets/Game, which stay out of git like all game resources:
the number of pictures, then category, itemId, place and length of each (four bytes each), then the PNG files (for the tracks,
whose itemId is their place in the web client's track list, JPEG where nothing shines through).
"places" writes .work/places.pak, which tools/webui.py takes for the desktop's shop: where each item stands in the web client's square
picture of it (two bytes each for left, top, width and height of 250), and the picture itself where items.pak has not all of it or not the same;
0x8000 more at the left tells of light that is only added to what is behind, and colours that are as strong as they cover.
"gifts" writes gifts.pak beside items.pak, made like places.pak: what can be won or found, but is not sold.
"""
import io
import json
import struct
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageChops

import web_export
from content import listing
from physics_scene import GAME, HERE

OUT = HERE.parent / "Unity" / "Assets" / "StreamingAssets" / "Game"
CATALOG = GAME.parent / "server-go" / "internal" / "data" / "economy" / "catalog.json"
SIZE, BATCH = (240, 150), 250


def small(png, limit=SIZE):
    picture = Image.open(io.BytesIO(png)).convert("RGBA")
    box = picture.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if not box:
        return None
    picture = picture.crop(box)
    picture.thumbnail(limit, Image.LANCZOS)
    packed = io.BytesIO()
    painted(picture).save(packed, "PNG", optimize=True)
    return packed.getvalue()


def painted(picture, inner=160):
    """With a palette of its own that leaves no steps in the smooth shades: most of it for what is solid, the rest for the edges."""
    pixels = np.asarray(picture).astype(float)
    alpha = np.round(pixels[..., 3] / 17) * 17
    solid, edge = alpha >= 250, (alpha > 0) & (alpha < 250)
    colours, place = np.zeros((1, 4)), np.zeros(alpha.shape, int)
    if solid.any():
        strip = Image.fromarray(pixels[solid][None, :, :3].astype("uint8")).quantize(inner, Image.Quantize.MEDIANCUT, kmeans=4)
        found = np.array(strip.getpalette()[:inner * 3], float).reshape(-1, 3)
        place[solid] = 1 + np.asarray(strip)[0]
        colours = np.concatenate([colours, np.concatenate([found, np.full((len(found), 1), 255)], 1)])
    if edge.any():
        strip = Image.fromarray(np.concatenate([pixels[edge][:, :3], alpha[edge][:, None]], 1)[None].astype("uint8"), "RGBA").quantize(256 - len(colours), Image.Quantize.FASTOCTREE)
        place[edge] = len(colours) + np.asarray(strip)[0]
        colours = np.concatenate([colours, np.array(strip.getpalette("RGBA"), float).reshape(-1, 4)])
    result = Image.fromarray(place.astype("uint8"), "P")
    result.putpalette(colours[:256].round().astype("uint8").tobytes(), "RGBA")
    return result


def split(data, items):
    at, drawn = 0, []
    for item in items:
        length, = struct.unpack_from("<I", data, at)
        at += 4
        picture = small(data[at:at + length]) if length else None
        at += length
        if picture:
            drawn.append((item["category"], item["itemId"], picture))
    return drawn


def draw(items):
    query = ",".join(f"{item['category']}:{item['itemId']}:{item['internalId']}" for item in items)
    return split(web_export.export("pictures.js", {"items": query}, "pictures"), items)


def cards(items):
    data, at, found = web_export.export("cards.js", {"items": ",".join(item["id"] for item in items)}, "cards"), 0, []
    for item in items:
        length, = struct.unpack_from("<I", data, at)
        at += 4 + length
        if length:
            picture, packed = Image.open(io.BytesIO(data[at - length:at])).convert("RGBA"), io.BytesIO()
            if sum(picture.getchannel("A").histogram()[:250]) > 100:  # round corners
                picture.save(packed, "PNG", optimize=True)
            else:
                picture.convert("RGB").save(packed, "JPEG", quality=84, optimize=True)
            found.append((0, item["place"], packed.getvalue()))
    return found


def fetched(items, size, **query):
    data, at, found = web_export.export("pictures.js", {"items": ",".join(f"{item['category']}:{item['itemId']}:{item['internalId']}" for item in items), "size": size, "light": 1, **query}, "pictures"), 0, []
    for _ in items:
        length, = struct.unpack_from("<I", data, at)
        at += 4 + length
        found.append(View(data[at - length:at], HEIGHTS[size]) if length else None)
    return found


HEIGHTS = {"detail": 250, "card": 230, "dialog": 300}  # at widths of 250, 360 and 440, over which the camera sees the same


class View:
    """A picture in the middle of a square of 250. `laid`: its colours as strong as they cover, brighter where it only adds light (`light`)."""
    def __init__(self, png, height):
        picture = Image.open(io.BytesIO(png))
        self.light = picture.height > height
        width, self.top = picture.width, (picture.width - height) // 2
        if self.light:
            bands = [*picture.convert("RGB").crop((0, 0, width, height)).split(), picture.convert("L").crop((0, height, width, 2 * height))]
        else:
            straight = Image.new("RGBA", (width, width))
            straight.paste(picture.convert("RGBA"), (0, self.top))
            self.straight = straight.resize((250, 250), Image.LANCZOS) if width > 250 else straight
            bands = [ImageChops.multiply(band, straight.getchannel("A")) for band in straight.split()[:3]] + [straight.getchannel("A")]
        square = [Image.new("L", (width, width)) for _ in bands]
        for band, ground in zip(bands, square):
            ground.paste(band, (0, self.top if self.light else 0))
        self.laid = Image.merge("RGBA", [band.resize((250, 250), Image.BOX if width == 250 else Image.LANCZOS) for band in square])
        self.top = -(-self.top * 250 // width)
        self.box = Image.fromarray((np.asarray(self.laid).max(2) > 8).astype("uint8")).getbbox()

    def unlike(self, other):
        """Another moment or another place, seen in squares of 10; the black outline is as thick in a small picture as in a large one."""
        top = max(self.top, other.top) + 2
        rows = (250 - 2 * top) // 10
        one, two = (np.asarray(view.laid).astype(float)[top:top + rows * 10].reshape(rows, 10, 25, 10, 4).mean((1, 3)) for view in (self, other))
        return np.abs(one - two).sum() / 4 > 10 * max(1, ((one.max(2) > 8) | (two.max(2) > 8)).sum())

    def packed(self, own=True, limit=(250, 250)):
        box = self.box
        head = struct.pack("<4H", box[0] + (0x8000 if self.light else 0), box[1], box[2] - box[0], box[3] - box[1])
        if not own:
            return head
        png = io.BytesIO()
        if self.light:
            self.laid.crop(box).save(png, "PNG", optimize=True)
            return head + png.getvalue()
        self.straight.save(png, "PNG")
        return head + small(png.getvalue(), limit)


def places(items):
    """
    The web client looks at every item with a camera of its own and draws it anew for a tip, a card and the buying window: at another moment for
    some, and a character has stood up by then. What is unlike the tip's stands once more under 200 (card) or 100 more (window).
    """
    found = []
    drivers, others = ([item for item in items if (item["category"] == 1) == one] for one in (True, False))
    for part, later in ((drivers, {"later": 1500}), (others, {})):
        if not part:
            continue
        for item, tip, card, window in zip(part, fetched(part, "detail"), fetched(part, "card"), fetched(part, "dialog", **later)):
            if not tip or not tip.box:
                continue
            other = card and card.box and card.unlike(tip)
            found.append((item["category"], item["itemId"], tip.packed(tip.light or other or tip.box[1] < 45 or tip.box[3] > 205)))
            if other:
                found.append((item["category"] + 200, item["itemId"], card.packed(card.light)))
            if window and window.box and (later or window.unlike(tip)):
                found.append((item["category"] + 100, item["itemId"], window.packed()))
    return found


def gifts(sold):
    names, sold = json.loads(web_export.export("itemnames.js", {}, "names")), {f"{item['category']}:{item['itemId']}" for item in sold}
    items = [{"category": int(key.split(":")[0]), "itemId": int(key.split(":")[1]), "internalId": name} for key, name in names.items() if key not in sold]
    write("gifts.pak", items, lambda part: [(item["category"], item["itemId"], tip.packed(limit=(160, 160))) for item, tip in zip(part, fetched(part, "detail")) if tip and tip.box], BATCH, pages=2)


def write(name, items, work, batch, out=OUT, pages=4):
    def patient(part):
        for left in (2, 1, 0):
            try:
                return work(part)
            except RuntimeError as error:  # a busy machine
                if not left:
                    raise
                print(error, flush=True)
    pictures = work(items[:1])  # builds the page once before the others share it
    with ThreadPoolExecutor(pages) as jobs:
        for drawn in jobs.map(patient, [items[at:at + batch] for at in range(1, len(items), batch)]):
            pictures += drawn
    place, table = 4 + 16 * len(pictures), []
    for category, item_id, picture in pictures:
        table.append(struct.pack("<4I", category, item_id, place, len(picture)))
        place += len(picture)
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_bytes(struct.pack("<I", len(pictures)) + b"".join(table) + b"".join(picture for *_, picture in pictures))
    print(f"{name}: {len(pictures)} of {len(items)}, {place / 1e6:.1f} MB")


def main():
    items = json.loads(CATALOG.read_text(encoding="utf-8"))["items"]
    items.append({"category": 3, "itemId": 0, "internalId": "practiceV1"})
    wanted = sys.argv[1:] or ["items", "cards", "places", "gifts"]
    if "items" in wanted:
        write("items.pak", items, draw, BATCH)
    if "places" in wanted:
        write("places.pak", items, places, 60, HERE.parent / ".work")
    if "gifts" in wanted:
        gifts(items)
    if "cards" in wanted:
        write("cards.pak", [{"id": row["id"], "place": place} for place, row in enumerate(listing()["tracks"])], cards, 200)


if __name__ == "__main__":
    main()
