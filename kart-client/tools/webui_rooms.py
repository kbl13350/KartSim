#!/usr/bin/env python3
"""Adds the pictures of the multiplayer pages to Unity/DesktopOnly/webui/ui (names room-*). Run it after webui.py, which empties that folder.
.work/rooms holds what they are made of: the web client's pictures as capture.mjs wrote them down (img/<number>.png), its files under /ui/multiplayer,
and what `webui_rooms.py export` fetches there with export/rooms.js (drawn/) and export/seats.js (seats/, alone with `export seats`).
The small emblems on the seats become Unity/DesktopOnly/webui/emblems; `webui_rooms.py seats` puts only these and the seats' button in their places."""
import json, pathlib, shutil, sys
from PIL import Image, ImageDraw

HERE = pathlib.Path(__file__).resolve().parent.parent
FROM, OUT = HERE / ".work/rooms", HERE / "Unity/DesktopOnly/webui/ui"
WINDOWS, BUTTONS = "78d671ebc052fbcc", "09b5ee51008c75e6"
# name: picture, the part of it (all of it when there is none)
PARTS = {
    "window": (WINDOWS, (182, 63, 219, 118)), "field": (WINDOWS, (141, 0, 154, 13)), "arrow": ("0774ae395bf68bce", None), "close": ("80e378013b38febb", None),
    **{f"blue-{state}": (BUTTONS, (164 + 24 * i, 62, 188 + 24 * i, 110)) for i, state in enumerate(("up", "over", "down", "off"))},
    **{f"grey-{state}": (BUTTONS, (260 + 24 * i, 62, 284 + 24 * i, 110)) for i, state in enumerate(("up", "over", "down", "off"))},
    "bubble": (WINDOWS, (207, 153, 248, 187)), "check-off": (WINDOWS, (17, 171, 37, 191)), "check-off-over": (WINDOWS, (17, 191, 37, 211)), "check-on": (WINDOWS, (37, 191, 57, 211)), "check-on-over": (WINDOWS, (37, 171, 57, 191)),
}
# The room, by the first signs of the pictures' numbers.
WHOLE = {
    "board": "eda1966774205113", "line": "4d7286499557e9d2", "level": "6d4c82e076660f52", "sign": "1e3aa279a056aad2", "box": "18a35f9550e9cd4a", "own": "07b77d3d27d1f8a8",
    "cover": "7c59ddb115d26828", "cover-red": "5aa38b35516aba29", "cover-blue": "d555540f99376d00", "shut": "da0750e6883d", "shut-over": "faf02db92ae9080b",
    "seat-taken": "e0d6083378fc5ef7", "seat-taken-over": "ef2971358265", "seat-empty": "1cc017ccffdf738d", "seat-empty-over": "2446dbeae55c6abe",
    "seat-red": "e8631dd328440836", "seat-blue": "5cce8ab7c9c58626", "seat-red-over": "83243fe7349beacb", "seat-blue-over": "a7b0894fa537e3f6",
    "radio-off": "f71538dc8f6eeacf", "radio-on": "9f11d9d38281d165", "lot": "6bd66e35197357cc", "random": "e8de40ffe905fae1",
    "tag-host-me": "bada11078960f1d1", "tag-host": "c38ae7f3bb40b9b7", "tag-ready": "a174a1f4e5007888", "tag-changing": "9707238f68618c01",
    "settings-up": "909afb0af848", "settings-over": "61761288a325", "settings-down": "ffb93caee6b0", "settings-off": "fac12fe2f4446ecc",
    "leave-up": "ab346ca02bc6", "leave-over": "0f9b6865521a", "leave-down": "483979d7d9b7", "leave-off": "f10e99e7746a2cd3",
    "items-up": "b53bca083014", "items-over": "c60a9ac3c3dd", "items-down": "6ec3bb65fe59", "items-off": "ab1a5d211192b840",
    "tracks-up": "645cc7092076", "tracks-over": "f696916df7b9", "tracks-down": "e7dfe2167166", "tracks-off": "87c0003a29fbf068",
    "team-up": "d79c455e47516ef0", "team-over": "18add48aad14", "team-down": "61e9c12fb6a5", "team-off": "f3c796f06f6f598d",
    "start-up": "59647888dcee1cd1", "start-over": "9587eaa63457", "start-down": "d0a113e9b7a0", "start-off": "c1a113440779aca4",
    "ready-up": "4ddec2f6dfd2fa3d", "ready-over": "824560b8d7d0e704", "ready-down": "02ee02c49b857082", "unready-up": "eea3495559c38912", "unready-over": "d8391e64b6d35cdb", "unready-off": "21ea198c8ba7baf3", "uncount-up": "08d4dbec3b70996d", "uncount-off": "3f32cb58411c43df", "count-up": "1b404692a9391ea7",
    "info-up": "2d41764ece23b4f0", "info-off": "7acc2583200383fd", "kick-up": "80e378013b38febb", "kick-off": "780139d2848ffe32",
}
BIG = 8  # drawn that large, kept at double size

def sheet(width, height): return Image.new("RGBA", (round(width * BIG), round(height * BIG)))

def gradient(size, above, below):
    column = Image.new("RGBA", (1, size[1]))
    for y in range(size[1]): column.putpixel((0, y), tuple(round(a + (b - a) * y / max(1, size[1] - 1)) for a, b in zip(above, below)))
    return column.resize(size)

def plate(width, height, radius, above, below, line, thick):
    """A rounded plate with its line drawn half outside, on ground two pixels larger all around."""
    picture = sheet(width + 4, height + 4)
    outer, inner = Image.new("L", picture.size), Image.new("L", picture.size)
    box = lambda by: [(2 - by) * BIG, (2 - by) * BIG, (2 + width + by) * BIG - 1, (2 + height + by) * BIG - 1]
    ImageDraw.Draw(outer).rounded_rectangle(box(0), radius * BIG, 255)
    picture.paste(gradient(picture.size, above, below), mask=outer)
    ring = Image.new("L", picture.size)
    ImageDraw.Draw(ring).rounded_rectangle(box(thick / 2), (radius + thick / 2) * BIG, 255)
    ImageDraw.Draw(ring).rounded_rectangle(box(-thick / 2), (radius - thick / 2) * BIG, 0)
    colour = Image.new("RGBA", picture.size, line[:3] + (0,))
    colour.putalpha(ring.point(lambda v: v * line[3] // 255))
    return Image.alpha_composite(picture, colour)

def strokes(picture, colour, thick, *lines):
    pen = ImageDraw.Draw(picture)
    for line in lines:
        points = [((x + 2) * BIG, (y + 2) * BIG) for x, y in line]
        pen.line(points, colour, round(thick * BIG), "curve")
        for x, y in points: pen.ellipse([x - thick * BIG / 2, y - thick * BIG / 2, x + thick * BIG / 2, y + thick * BIG / 2], colour)

def keep(picture, name): picture.resize((picture.width * 2 // BIG, picture.height * 2 // BIG), Image.LANCZOS).save(OUT / f"room-{name}.png")

def export(parts):
    import web_export
    for part in parts:
        into = FROM / {"rooms": "drawn"}.get(part, part)
        into.mkdir(parents=True, exist_ok=True)
        def receive(name, body):
            if name.startswith("item/"): name = name[5:]; (into / (name + (".json" if name == "counts" else ".png"))).write_bytes(body)
        web_export.session(f"{part}.js", web_export.bundle(f"{part}.js"), {}, "done", receive, 240)

def seats():
    # transferButton of lobby-room-template.ts: the crown and the arrow alone.
    Image.open(FROM / "seats/masterChange.png").convert("RGBA").crop((6, 9, 43, 40)).save(OUT / "room-transfer.png")
    emblems = OUT.parent / "emblems"
    shutil.rmtree(emblems, ignore_errors=True)
    emblems.mkdir()
    for picture in (FROM / "seats").glob("emblem-*.png"): shutil.copy(picture, emblems / picture.name.removeprefix("emblem-"))

def greyed(rest, grey, other):
    """`other` in the grey that the web client gives to `rest`: seldom seen, so never caught in a picture of its own."""
    first, second, third = (picture.load() for picture in (rest, grey, other))
    known = {sum(first[x, y][:3]) // 6: second[x, y] for x in range(rest.width) for y in range(rest.height)}
    result = grey.copy()
    for x in range(rest.width):
        for y in range(rest.height):
            if first[x, y] != third[x, y]: result.putpixel((x, y), known[min(known, key=lambda one: abs(one - sum(third[x, y][:3]) // 6))])
    return result

def item_tracks():
    """The tracks that the service takes in a room for items; for the phone too."""
    known = "server-go/internal/game/itemmode/itemmode.json"
    source = next(place / known for folder in (HERE, *HERE.parents) for place in (folder / ".work/head", folder) if (place / known).is_file())
    (HERE / "Unity/Assets/StreamingAssets/Game/item-tracks.json").write_text(json.dumps([track["id"] for track in json.loads(source.read_text())["tracks"]]))

def main():
    item_tracks()
    # The list draws its own shapes (client/src/ui/lobby-list-render.ts).
    for name, checked in (("off", False), ("on", True)):
        for state, cover in (("", 235), ("-over", 255)):
            box = plate(22, 22, 3, (255, 255, 255, cover), (255, 255, 255, cover), (60, 100, 170, 178), 1.5)
            if checked: strokes(box, (0x17, 0x86, 0xe8, 255), 3.2, [(5, 11.5), (9.5, 16), (17.5, 6.5)])
            keep(box, f"box-{name}{state}")
    for state, cover, line, thick in (("up", (246, 249, 253, 242), (170, 190, 222, 230), 1), ("over", (255, 255, 255, 255), (0x2a, 0x9d, 0xf4, 255), 2), ("down", (0xdf, 0xe8, 0xf6, 255), (0x2a, 0x9d, 0xf4, 255), 2)):
        button = plate(96, 78, 4, cover, cover, line, thick)
        strokes(button, (0x4b, 0x5b, 0x7a, 255), 3.5, [(35, 28), (61, 28)], [(48, 15), (48, 41)])
        keep(button, f"create-{state}")
    for state, above, below in (("up", (0x2a, 0xa2, 0xf6), (0x16, 0x73, 0xe0)), ("over", (0x4b, 0xbc, 0xff), (0x1d, 0x89, 0xee)), ("down", (0x14, 0x78, 0xd8), (0x0f, 0x62, 0xbd))):
        button = plate(310, 78, 4, above + (255,), below + (255,), (255, 255, 255, 191), 1.5)
        pen = ImageDraw.Draw(button)
        at = lambda *points: [(round((x + 2) * BIG), round((y + 2) * BIG)) for x, y in points]
        pen.polygon(at((34, 26), (52, 39), (34, 52)), "white")
        pen.rectangle(at((57, 26), (62, 52)), "white"); pen.rectangle(at((66, 26), (71, 52)), "white")
        chip = plate(48, 32, 4, (0, 0, 0, 0), (0, 0, 0, 0), (255, 255, 255, 230), 1.5)
        button.alpha_composite(chip, (240 * BIG, 23 * BIG))
        keep(button, f"quick-{state}")
    lock = sheet(16, 20)
    pen = ImageDraw.Draw(lock)
    pen.arc([v * BIG for v in (3, 3, 13, 13)], 180, 360, (0x7d, 0x8a, 0xa4, 255), 2 * BIG)
    pen.rounded_rectangle([v * BIG for v in (2, 8, 14, 18)], 2 * BIG, (0x7d, 0x8a, 0xa4, 255))
    keep(lock, "lock")
    # The tabs: the picture is as wide as the tab, and the part of it that is seen starts at .46 of its height less half the tab's.
    for name in ("speed", "item", "etc"):
        art = Image.open(FROM / f"tab-{name}.webp").convert("RGB")
        width, height = 1014, art.height * 1014 / art.width
        art.resize((width, round(height)), Image.LANCZOS).crop((0, round(height * .46 - 78), width, round(height * .46 + 78))).save(OUT / f"room-tab-{name}.png")
    for name, (picture, part) in PARTS.items():
        found = Image.open(next((FROM / "img").glob(picture + "*.png"))).convert("RGBA")
        (found.crop(part) if part else found).save(OUT / f"room-{name}.png")
    for name, number in WHOLE.items(): shutil.copy(next((FROM / "img").glob(number + "*.png")), OUT / f"room-{name}.png")
    look = lambda name: Image.open(OUT / f"room-{name}.png").convert("RGBA")
    for name in ("count", "ready"): greyed(look("start-up"), look("start-off"), look(name + "-up")).save(OUT / f"room-{name}-off.png")
    for picture in (FROM / "drawn").glob("*.png"): shutil.copy(picture, OUT / f"room-{picture.name}")
    seats()
    flag = Image.open(FROM / "category-flag.png").convert("RGBA")
    flag.resize((round(flag.width * 90 / flag.height), 90), Image.LANCZOS).save(OUT / "room-flag.png")

if __name__ == "__main__": export(sys.argv[2:] or ["rooms", "seats"]) if sys.argv[1:2] == ["export"] else seats() if sys.argv[1:] == ["seats"] else main()
