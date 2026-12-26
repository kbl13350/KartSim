#!/usr/bin/env python3
"""What the desktop interface shows before its lobby: the screen of the start, the login windows, the new driver. Called by tools/webui.py;
by itself it takes the pictures out of the pages that tools/webui/entry.sh wrote down: webui_entry.py <their folder> <.work/plates>."""
import json, pathlib, sys, urllib.request
from PIL import Image

PAGE = "http://127.0.0.1:8780"
# The picture: a page it is on, and where. Without its name in the resources, only the place tells which one it is.
PARTS = {
    "frames": ("entry-login", 0), "buttons": ("entry-login", "last"), "sign": ("entry-refused", (778, 393)), "info": ("entry-create", (406, 179)), "back": ("entry-create", (329, 161)),
    "driver": ("entry-create", (359, 291)), "dye": ("entry-create", (359, 406)), "paint": ("entry-create", (359, 496)),
    "face2-off": ("entry-f3-on", (368, 330)), "face2-over": ("entry-f2-over", (368, 330)), "face2-on": ("entry-create", (368, 330)), "face2-on-over": ("entry-f2-on-over", (368, 330)),
    "face3-off": ("entry-create", (430, 330)), "face3-over": ("entry-f3-over", (430, 330)), "face3-on": ("entry-f3-on", (430, 330)), "face3-on-over": ("entry-f3-on-over", (430, 330)),
    "color4-off": ("entry-c5-on", (416, 445)), "color4-over": ("entry-c4-over2", (416, 445)), "color4-on": ("entry-create", (416, 445)), "color4-on-over": ("entry-c4-over", (416, 445)),
    "color5-off": ("entry-create", (464, 445)), "color5-over": ("entry-c5-over", (464, 445)), "color5-on": ("entry-c5-on", (464, 445)), "color5-on-over": ("entry-c5-on-over", (464, 445)),
    "color7-off": ("entry-create", (512, 445)), "color7-over": ("entry-c7-over", (512, 445)), "color7-on": ("entry-c7-on", (512, 445)), "color7-on-over": ("entry-c7-on-over", (512, 445)),
}

def take(source, plates):
    from physics_scene import CLIENT
    (plates / "entry-season.json").write_text(json.dumps(json.loads((CLIENT / "src/ui/season-art.json").read_text())["loading"], ensure_ascii=False))
    pages = {}
    for name, (page, place) in PARTS.items():
        if page not in pages: pages[page] = [op for layer in json.loads((source / f"{page}.json").read_text()) for op in layer.get("ops", []) if op["t"] == "image" and not op.get("drawn")]
        found = [op for op in pages[page] if place in (0, "last") or tuple(op["at"][:2]) == place]
        if place not in (0, "last"): found = [op for op in found if op["at"][2] < 1600]
        Image.open(source / f"img/{found[-1 if place != 0 else 0]['id']}.png").save(plates / f"entry-{name}.png")
    for name in ("panda", "race-loading"):
        with urllib.request.urlopen(f"{PAGE}/ui/loading/{name}-1600.png") as answer: (plates / f"entry-start-{name.removesuffix('-loading')}.png").write_bytes(answer.read())
    for name in ("bar", "bar-small"): (plates / f"entry-{name}.png").write_bytes((source / f"entry-{name}.png").read_bytes())

def stretched(picture, size, rows, columns, areas):
    """A frame of the game as the web client draws it: nine parts, those between the corners drawn out."""
    out = Image.new("RGBA", size)
    ends = lambda whole, parts: [0, parts[0], whole - parts[2], whole]
    down, right = ends(size[1], rows), ends(size[0], columns)
    for r in range(3):
        for c in range(3):
            x, y, w, h = areas[r][c]
            box = (right[c + 1] - right[c], down[r + 1] - down[r])
            if min(box) > 0: out.paste(picture.crop((x, y, x + w, y + h)).resize(box, Image.BILINEAR), (right[c], down[r]))
    return out

def button(picture, x, size, middle):
    """The parts of a TextButton lie side by side in gui_'s picture, 24 pixels to the next state."""
    rows, columns = (62, 6), (4, 16, 4)
    left, center, right = (x, 4), (x + 4, 16), (x + 20, 4)
    areas = [[(at, y, wide, high) for at, wide in (left, center, right)] for y, high in ((62, 6), (66, 38), (104, 6))]
    areas[1][1] = (x + middle[0], 66, middle[1], 38)
    return stretched(picture, size, (6, 0, 6), (4, 0, 4), areas)

def make(plates, out):
    folder = out / "entry"
    folder.mkdir()
    def photo(name): return Image.open(plates / f"entry-{name}.png").convert("RGBA")
    for name in PARTS:
        if name not in ("frames", "buttons"): photo(name).save(folder / f"{name}.png")
    for name in ("bar", "bar-small"): photo(name).save(folder / f"{name}.png")
    for name in ("panda", "race"): photo(f"start-{name}").convert("RGB").save(folder / f"start-{name}.jpg", quality=93, subsampling=0)
    frames, buttons = photo("frames"), photo("buttons")
    # As small as they can be; WebParts.Frame draws them out from one rim of 41 and of 6 pixels.
    window = [[(182, 63, 18, 41), (200, 63, 1, 41), (201, 63, 18, 41)], [(182, 104, 18, 1), (200, 104, 1, 1), (201, 104, 18, 1)], [(182, 105, 18, 13), (200, 105, 1, 13), (201, 105, 18, 13)]]
    stretched(frames, (83, 83), (41, 0, 13), (18, 0, 18), window).save(folder / "window.png")
    frames.crop((141, 0, 154, 13)).save(folder / "field.png")
    frames.crop((39, 2, 41, 4)).save(folder / "line.png")
    for kind, first, middle in (("main", 164, (4, 16)), ("second", 260, (10, 1))):
        for size in ((150, 38), (132, 42), (150, 35)):
            if kind == "second" and size[1] == 35: continue
            for i, state in enumerate(("", "-over", "-down", "-off")): button(buttons, first + 24 * i, size, middle).save(folder / f"{kind}-{size[1]}{state}.png")
    # When which picture is up while the game starts (ui/season-art.ts): the panda's days have one of their own.
    rows = json.loads((plates / "entry-season.json").read_text())
    plan = out / "season/season.json"
    plan.write_text(json.dumps({**json.loads(plan.read_text()), "loading": [{"from": row["from"], "until": row["until"], "picture": f"entry/start-{'panda' if row['normal'].startswith('2026판다_') else 'race'}.jpg"} for row in rows]}, ensure_ascii=False))

if __name__ == "__main__": take(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))
