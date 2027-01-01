"""Development check: draws what drivers wear with the web client's own code and with the native client from the same
cameras at the same moments, and measures the differences.

    python3 tests/wear_look.py web <set> [ids]      the web client's pictures
    python3 tests/wear_look.py native <set> [ids]   the native client's; needs a development build
    python3 tests/wear_look.py compare <set>        .work/wear-<set>.csv and what is over the limits
    python3 tests/wear_look.py sheet <set> <out.png> <ids>   web left, native right

Sets: wardrobe (uniforms, ground pets and both kinds together), goggle, headBand, handGearL, aura, balloon, flyingPet (every one, on one driver), drive (balloons and pets behind a
moving kart), room (the lobby's lone figure, in the order its page draws, also with every aura), home (the same with a kart in its aura), page (drivers with
everything on in a picture laid over a page, every fourth kart alone), bare (the driver alone), mixed (30 drivers, each on another
kart, with everything on), ghost (the same drivers as ghosts of the time attack, without aura and pet, and karts with a driver of their own).
Pictures go to .work/look/<side>/<id>.png, a row for each view and a column for each moment. What is there is kept.
"""
from __future__ import annotations

import csv
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent.parent
REPOSITORY = Path(os.environ.get("KARTSIM", Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(HERE / "tools"))
import physics_scene  # noqa: E402

physics_scene.ROOT, physics_scene.TRAIN, physics_scene.WORK = REPOSITORY, REPOSITORY / "kart-train", HERE / ".work"
WEB = HERE / ".work" / "client"  # links of one's own, for another web client: src, node_modules
if WEB.exists(): physics_scene.CLIENT = WEB
else: WEB = physics_scene.GAME
import web_export  # noqa: E402

LOOK, SIZE = HERE / ".work" / "look", 320
CONTENT = [Path(os.environ.get("KARTSIM_CONTENT") or HERE / ".work" / "Content"), REPOSITORY / "kart-client" / "Content"]
SLOTS = {"goggle": 8, "balloon": 9, "headBand": 11, "handGearL": 16, "aura": 26, "flyingPet": 52}
OWN = [1026, 55837, 876, 994, 1281, 56124]  # some of the karts with a driver of their own
LIMITS = {"shape": 0.25, "colour": 2, "worst": 40}
near = lambda fov: [{"from": [2.2, 1.9, 3.6], "at": [0, 1.1, 0], "fov": fov}, {"from": [-2.2, 2.1, -3.6], "at": [0, 1.1, 0], "fov": fov}]
wide = lambda fov: [{"from": [3.4, 2.4, 5], "at": [0, 1.2, -0.3], "fov": fov}, {"from": [-3.4, 2.6, -5.4], "at": [0, 1.2, -0.3], "fov": fov}]


def packs(kind):
    return sorted(int(path.stem.split("-")[1]) for path in (CONTENT[0] / "wear").glob(f"{kind}-*.kpk"))


def orders(name):
    base = {"kart": 0, "character": 2, "dye": 1, "paint": 1, "race": True}
    if name == "wardrobe":
        base.update(body=True, times=[496, 1696], views=wide(39))
        rows = [
            {"id": "wardrobe-default", "worn": {}},
            {"id": "wardrobe-shirt", "worn": {18: 1}},
            {"id": "wardrobe-incompatible", "worn": {18: 150}},
            {"id": "wardrobe-pet", "worn": {21: 2}},
            {"id": "wardrobe-preview", "worn": {18: 149, 21: 2, 52: 1}, "race": False},
            {"id": "wardrobe-drive", "worn": {18: 149, 21: 2, 52: 1}, "speed": 15, "yaw": 0.8, "launch": 304},
            {"id": "wardrobe-bike", "worn": {18: 1, 21: 47}, "kart": 1426},
            # This rider has no f23. Finishing on a bike must retain the uniform and a valid pose.
            {"id": "wardrobe-bike-finish", "worn": {18: 18, 21: 2}, "character": 24, "kart": 1426, "finishMotion": 13},
            {"id": "wardrobe-season", "worn": {18: 152, 21: 202}, "character": 500, "kart": 1587},
            {"id": "wardrobe-linked", "worn": {18: 149, 21: 1}, "kart": 837, "race": False, "views": wide(48)},
        ]
    elif name in ("goggle", "handGearL"):
        rows = [{"id": f"{name}-{item}", "worn": {SLOTS[name]: item}, "times": [496, 1296], "views": near(34)} for item in packs(name)]
        if name == "goggle":
            rows += [{**row, "id": row["id"] + "-shop", "race": False, "times": [496]} for row in rows]
    elif name == "headBand":
        rows = []
        for item in packs(name):
            rows.append({"id": f"{name}-{item}", "worn": {11: item}, "times": [496, 1296, 1696], "boost": [[640, 3], [1440, 2]], "views": near(38)})
            rows.append({"id": f"{name}-{item}-shop", "worn": {11: item}, "race": False, "times": [496], "views": near(38)})
    elif name == "aura":
        rows = [{"id": f"{name}-{item}", "worn": {26: item}, "times": [496, 1696, 2352], "goes": 2000, "views": wide(40)} for item in packs(name)]
    elif name == "balloon":
        rows = [{"id": f"{name}-{item}", "worn": {9: item}, "times": [496], "views": wide(36)} for item in packs(name)]
    elif name == "flyingPet":
        rows = [{"id": f"{name}-{item}", "worn": {52: item}, "race": False, "times": [496, 1296], "views": wide(36)} for item in packs(name)]
    elif name == "drive":
        some = random.Random(1).sample(packs("balloon"), 100)
        rows = [{"id": f"drive-balloon-{item}", "worn": {9: item}, "times": [496, 1296, 2496], "speed": 15, "yaw": 0.8, "views": wide(44)} for item in some]
        rows += [{"id": f"drive-flyingPet-{item}", "worn": {52: item}, "times": [208, 496, 1296, 2496], "launch": 304, "speed": 15, "yaw": 0.8, "views": wide(44)} for item in packs("flyingPet")]
    elif name == "room":
        some = random.Random(2)
        rows = [{"id": f"room-{at}", "race": False, "room": True, "worn": {SLOTS[kind]: some.choice(packs(kind)) for kind in SLOTS if kind != "balloon"}, "times": [496, 1296], "views": wide(40)} for at in range(20)]
        rows += [{"id": f"room-aura-{item}", "race": False, "room": True, "worn": {26: item}, "times": [496, 1296], "views": wide(40)} for item in packs("aura")]
    elif name in ("home", "page"):
        some, karts = random.Random(4), random.Random(5).sample(json.loads((HERE / "Game/catalog.json").read_text("utf-8"))["karts"], 20)
        rows = [{"id": f"{name}-{at}", "kart": int(kart["id"]), "dye": some.randint(1, 90), "paint": some.randint(1, 90), "race": False, "body": True, name: True,
                 "worn": {SLOTS[kind]: some.choice(packs(kind)) for kind in SLOTS}, "times": [496, 1296], "views": wide(44)} for at, kart in enumerate(karts)]
        if name == "home":
            rows = [{**row, "room": True} for row in rows]
        else:
            rows += [{**row, "id": f"page-own-{kart}", "kart": kart} for row, kart in zip(rows, OWN)]
            rows = [{**row, "page": [[25, 39, 59], [84, 105, 147], [230, 236, 244]][at % 3], "alone": at < 20 and at % 4 == 3} for at, row in enumerate(rows)]
    elif name in ("mixed", "ghost"):
        some, catalog = random.Random(3), json.loads((HERE / "Game/catalog.json").read_text("utf-8"))
        riders = {entry["id"] for entry in catalog["riders"]}
        both = sorted({int(entry.split("-")[0]) for entry in riders if entry.endswith("-0") and entry.split("-")[0].isdigit() and entry[:-1] + "1" in riders})
        karts = [some.choice(catalog["karts"]) for _ in range(24)] + [some.choice([kart for kart in catalog["karts"] if kart["pose"] == 1]) for _ in range(3)]
        karts += [{"id": item} for item in ("881", "1287", "1021")]  # these turn their driver round or aside
        drivers = some.sample(both, 10)
        rows = [{"id": f"mixed-{at}", "kart": int(kart["id"]), "character": drivers[at % 10], "dye": some.randint(1, 90), "paint": some.randint(1, 90), "body": True, "speed": 12, "yaw": 0.5, "launch": 304, "goes": 1500,
                 "boost": [[1000, 3]], "worn": {SLOTS[kind]: some.choice(packs(kind)) for kind in SLOTS}, "times": [208, 1296, 2496], "views": wide(44)} for at, kart in enumerate(karts)]
        if name == "ghost":
            rows = [{**row, "id": f"ghost-{at}", "ghost": True, "worn": {slot: item for slot, item in row["worn"].items() if slot not in (26, 52)}} for at, row in enumerate(rows)]
            rows += [{**row, "id": f"ghost-own-{kart}", "kart": kart, "times": [208, 496]} for row, kart in zip(rows, OWN)]
    elif name == "try":  # for looking into something: an order of one's own in $TRY
        rows = json.loads(os.environ["TRY"])
    elif name == "bare":
        rows = [{"id": f"bare-{at}", "worn": {}, "times": [496, 1296, 1696], "boost": [[640, 3], [1440, 2]] if at else [], "views": near(38)} for at in range(2)]
    return [{**base, **row} for row in rows]


def chosen(name, ids):
    return [row for row in orders(name) if not ids or row["id"] in ids or row["id"].split("-")[1] in ids]


def web(name, ids):
    folder = LOOK / "web"
    folder.mkdir(parents=True, exist_ok=True)
    left = [row for row in chosen(name, ids) if not (folder / f"{row['id']}.png").exists()]
    script = HERE / ".work" / "wear-look.bundle.js"
    physics_scene.run(["node", HERE / "tools" / "export" / "build.mjs", WEB, physics_scene.CLIENT, HERE / "tests" / "look" / "wear.js", script])
    begun, problems = time.time(), {}

    def receive(where, body):
        kind, _, item = where.partition("/")
        if kind == "item":
            (folder / f"{item}.png").write_bytes(body)
        elif kind == "failed":
            problems[item] = body.decode()
            print("  ", item, problems[item][:300], flush=True)

    for at in range(0, len(left), 60):
        if time.time() - begun > 200:
            sys.exit(3)  # more to do: called again, so that nobody waits for this one
        try:
            web_export.session("wear.js", script, {"size": SIZE, "orders": json.dumps(left[at:at + 60], separators=(",", ":"))}, "done", receive, 120)
        except RuntimeError as error:
            print("page:", str(error)[:500], flush=True)
        print(f"web: {min(at + 60, len(left))} of {len(left)} after {time.time() - begun:.0f} s", flush=True)
    return problems


def native(name, ids):
    folder = LOOK / "native"
    folder.mkdir(parents=True, exist_ok=True)
    app = HERE / "Builds/macOS/KartClient.app/Contents"
    built = max((app / "Resources/Data/Managed/Kart.Game.dll").stat().st_mtime, (HERE / "Builds/art/macos").stat().st_mtime)

    def drawn(row):  # by this build
        picture = folder / f"{row['id']}.png"
        return picture.exists() and picture.stat().st_mtime > built
    left = [row for row in chosen(name, ids) if (LOOK / "web" / f"{row['id']}.png").exists() and not drawn(row)]
    if not left:
        return
    for row in left:
        (folder / f"{row['id']}.png").unlink(missing_ok=True)
    listed = LOOK / f"{name}.json"
    listed.write_text(json.dumps(left))
    program = next((app / "MacOS").iterdir())
    log = LOOK / f"native-{name}.log"
    subprocess.run(["perl", "-e", "alarm shift; exec @ARGV", "900", str(program), "-screen-width", "640", "-screen-height", "360", "-screen-fullscreen", "0", "-logFile", str(log), "-dev-files", str(HERE), "-dev-wear", str(listed),
                    "-dev-out", str(folder), "-dev-content", ";".join(map(str, CONTENT)), "-dev-size", str(SIZE)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("\n".join([line[:300] for line in log.read_text("utf-8", "replace").splitlines() if "Dev wear" in line or "Exception" in line][-8:]), flush=True)


def soft(tile):
    return np.asarray(tile.filter(ImageFilter.GaussianBlur(1.5)), np.float32)


def cover(tile, ground):
    mask = (np.abs(np.asarray(tile, np.int16) - ground).max(2) > 2).astype(np.uint8) * 255
    return np.asarray(Image.fromarray(mask).filter(ImageFilter.GaussianBlur(1.5)), np.float32) / 255


def measure(a, b, ground=(128, 128, 128)):
    """shape: share of the outline's area that only one side covers, in %; colour: mean difference where both cover (0–255);
    worst: the largest mean difference of any 16×16 block there."""
    ca, cb = cover(a, ground), cover(b, ground)
    area = max(ca.sum(), cb.sum(), 1)
    both = (ca > 0.95) & (cb > 0.95)
    delta = np.abs(soft(a) - soft(b)).mean(2) * both
    n = delta.shape[0] // 16
    blocks = lambda x: x[:n * 16, :n * 16].reshape(n, 16, n, 16).sum((1, 3))
    count = blocks(both.astype(np.float32))
    return np.clip(np.abs(ca - cb) - 0.35, 0, 1).sum() / 0.65 / area * 100, delta.sum() / max(both.sum(), 1), np.where(count > 96, blocks(delta) / np.maximum(count, 1), 0).max()


def compare(name, ids):
    rows, missing = [], []
    for order in chosen(name, ids):
        a, b = (LOOK / side / f"{order['id']}.png" for side in ("web", "native"))
        if not a.exists() or not b.exists():
            missing.append(order["id"])
            continue
        a, b = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
        for column, moment in enumerate(order["times"]):
            for line in range(len(order["views"])):
                box = (column * SIZE, line * SIZE, (column + 1) * SIZE, (line + 1) * SIZE)
                rows.append([order["id"], moment, line, *(round(float(value), 3) for value in measure(a.crop(box), b.crop(box), order.get("page", (128, 128, 128))))])
    with (HERE / ".work" / f"wear-{name}.csv").open("w", newline="") as file:
        csv.writer(file).writerows([["id", "ms", "view", *LIMITS], *rows])
    if rows:
        for at, (key, limit) in enumerate(LIMITS.items()):
            values = np.array([row[3 + at] for row in rows])
            print(f"{name} {key}: median {np.median(values):.3f}  90% {np.percentile(values, 90):.3f}  99% {np.percentile(values, 99):.3f}  max {values.max():.2f}  over {limit}: {(values > limit).sum()}")
    over = {}
    for row in rows:
        if any(value > limit for value, limit in zip(row[3:], LIMITS.values())):
            over.setdefault(row[0], []).append(f"{row[1]}/{row[2]} {row[3]} {row[4]} {row[5]}")
    print(f"{len({row[0] for row in rows})} things, {len(rows)} pictures, {len(missing)} missing {missing[:8]}, {len(over)} over the limits")
    for item, texts in sorted(over.items(), key=lambda one: -max(float(text.split()[3]) + 30 * float(text.split()[1]) for text in one[1]))[:40]:
        print("  ", item, "|", "; ".join(texts))


def sheet(name, ids):
    out, *ids = ids
    tiles = []
    for order in chosen(name, ids):
        pair = [Image.open(path).convert("RGB") if (path := LOOK / side / f"{order['id']}.png").exists() else None for side in ("web", "native")]
        if not pair[0]:
            continue
        tile = Image.new("RGB", (pair[0].width * 2 + 4, pair[0].height + 14), (255, 255, 255))
        for at, picture in enumerate(pair):
            if picture:
                tile.paste(picture, (at * (pair[0].width + 4), 14))
        ImageDraw.Draw(tile).text((3, 1), order["id"], fill=(0, 0, 0))
        tiles.append(tile)
    page = Image.new("RGB", (max(tile.width for tile in tiles), sum(tile.height for tile in tiles)), (255, 255, 255))
    top = 0
    for tile in tiles:
        page.paste(tile, (0, top))
        top += tile.height
    page.thumbnail((2400, 2400))
    page.save(out)


if __name__ == "__main__":
    {"web": web, "native": native, "compare": compare, "sheet": sheet}[sys.argv[1]](sys.argv[2], sys.argv[3:])
