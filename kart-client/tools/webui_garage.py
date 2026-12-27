"""The garage and the window 我的物品 of the desktop interface: Unity/DesktopOnly/webui/garage, called by tools/webui.py.
Sources: .work/garage-art (tools/export/garage.js: pictures, places, words, karts, films) and the pages garage-*.json in .work/plates (tools/webui/capture.mjs).
What the phone's garage takes from it is included in the update: garage.json and garage.pak. These alone: python3 tools/webui_garage.py"""
import io, json, re, shutil, struct
from PIL import Image
import webui_solo
from export import OUT
from physics_scene import GAME

# Drawn by the web client itself or only photographed: name, the page written down, the beginning of the picture's name there.
DRAWN = {"upgraded": "4314d5b9", "classic-upgraded": "15fdf442", "classic-sign": "62767454", "classic-level": "5795c552", "classic-digits": "2874df7c", "prepare-card": "9768a685", "prepare-chosen": "8e32501b"}
PREPARE = [178, 56, 1244, 788]  # the window 车辆强化 in garage-p-step
SCORES = ["TransAccelFactor", "DriftEscapeForce", "SteerConstraint", "NormalBoosterTime", "DriftMaxGauge"]
NO_CUBE = "~d50c~b85c~d130~c5c6~c74c~c774~bbf8~c9c001"
SKIPPED = re.compile(r"^frame0|^frame_new|^legacy~3amissing|^~b77c|^~ce74|^~d50c|^~c9c0|^~c2b9|^~ae30|pcroom|freeday|^myitem|^itemRoom|^modify|^icon_new")

def drawn(plates, begin): return next((plates / "img").glob(begin + "*.png"))

def small(picture, colors=256):
    """The picture with a palette; pictures of many soft colours stay as they are."""
    return picture.quantize(colors, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)

def pictures(art, out):
    known = {}
    for prefix in ("garage", "kartune", "tuning", "w"):
        for file in sorted(art.glob(prefix + "-*.png")): known.setdefault(file.stem.split("-", 1)[1], file)
    for name, file in known.items():
        if name == NO_CUBE: name = "no-cube"
        if SKIPPED.search(name): continue
        if name.startswith(("film", "cube", "best")): small(Image.open(file).convert("RGBA")).save(out / f"{name}.png", optimize=True)
        elif name.endswith("1920x1080"): Image.open(file).convert("RGB").crop((160, 90, 1760, 990)).save(out / "ground.png", optimize=True)
        else: shutil.copy(file, out / f"{name}.png")
    return known

def preparation(plates, out):
    """The window 车辆强化 without its karts and words."""
    page = json.loads((plates / "garage-p-step.json").read_text())
    kart = next(op["id"][:8] for layer in page for op in layer.get("ops") or [] if op["t"] == "image" and op["at"] == [330, 146, 230, 180])
    layer = next(layer for layer in page if layer.get("canvas") != "sent" and any(op.get("at") == [330, 146, 230, 180] for op in layer.get("ops") or []))
    layer["ops"] = [op for op in layer["ops"] if not op.get("id", "").startswith((kart, DRAWN["prepare-card"], DRAWN["prepare-chosen"]))]
    def put(ops, size):
        ground = Image.new("RGBA", size)
        for op in ops:
            x, y, w, h = [round(v) for v in op["at"]]
            if op["t"] == "rect": rgb, alpha = webui_solo.colour(op["color"]); piece = Image.new("RGBA", (w, h), (rgb >> 16, rgb >> 8 & 255, rgb & 255, round(alpha * 255)))
            else: sx, sy, sw, sh = op["src"]; piece = Image.open(drawn(plates, op["id"][:16])).convert("RGBA").resize((w, h), Image.NEAREST, (sx, sy, sx + sw, sy + sh))
            whole = Image.new("RGBA", size); whole.paste(piece, (x, y)); ground = Image.alpha_composite(ground, whole)
        return ground
    x, y, w, h = PREPARE
    put(layer["ops"], (1600, 900)).crop((x, y, x + w, y + h)).save(out / "prepare.png")

# What the phone's garage shows, of its many pictures; films in their largest size.
PHONE = re.compile(r"^(parts~3a|partsPiece_|legacy~|film\d+-(180|136)$|cube|best|icon_exceed[BS]|tooltip_icon_.*_b$|tuningBoard_icon_|tuning_mark_\d|tutorial-)")

def phone(desktop, game):
    """garage.json without what only the computer's pages read, and garage.pak: an index and the pictures one after the other."""
    data, index, packed = json.loads((desktop / "garage.json").read_text("utf-8")), {}, bytearray()
    for name in ("names", "frames", "styles", "bar", "buttons", "cards", "moves", "plates"): data.pop(name, None)
    data["trees"] = {name: {"strings": data["trees"][name]["strings"]} for name in ("scrap", "exchange")}
    for kart in data["karts"].values():
        for name in ("scores", "unique", *(("radar",) if kart.get("grade", 9) > 6 else ())): kart.pop(name, None)  # the web of values is that of the older karts
    (game / "garage.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    for file in sorted(desktop.glob("*.png")):
        if not PHONE.search(file.stem): continue
        body, picture = file.read_bytes(), Image.open(file).convert("RGBA")
        if file.stem.startswith("tutorial-") and picture.getchannel("A").getextrema()[0] == 255:
            picture.convert("RGB").save(photo := io.BytesIO(), "JPEG", quality=92, subsampling=0)
            body = min(body, photo.getvalue(), key=len)
        index[file.stem] = [len(packed), len(body)]
        packed += body
    text = json.dumps(index, separators=(",", ":")).encode()
    (game / "garage.pak").write_bytes(struct.pack("<I", len(text)) + text + packed)
    print(f"garage for the phone: {len(index)} pictures, {len(packed) / 1e6:.1f} MB, garage.json {(game / 'garage.json').stat().st_size / 1e6:.1f} MB")

def frame(state):
    box = lambda part: [state[part][side] for side in ("x", "y", "width", "height")]
    return [state["texture"], *[box(part) for part in ("caption", "left", "right", "client", "bottom")], [state["captionLeftMargin"], state["captionRightMargin"], state["bottomLeftMargin"], state["bottomRightMargin"]]] if state["texture"] else None

def karts(found):
    rows = {}
    for row in found["rows"]:
        base = row.get("radar")
        rows[f"{row['itemId']}" if row["itemId"] else row["systemKey"]] = {key: value for key, value in {
            "inside": row.get("internalId"), "grade": row.get("engineGrade"), "rarity": row.get("vehicleRarityLevel"), "unique": row.get("uniqueLevel"), "exceed": row.get("defaultExceedType"), "locks": row["partsLocks"], "effectLock": row.get("partsBoosterEffectLock"),
            "defaults": [row.get(f"default{name}Type", 0) for name in ("Engine", "Handle", "Wheel", "Booster")], "input": [row["input"].get(name) for name in SCORES], "scores": [row["scores"][name] for name in SCORES],
            "radar": base, "functions": row["functions"], "factory": row["factory"] or None}.items() if value is not None}
    return rows

def stuff(art, out):
    """The pictures of the counted things as in items.pak (tools/item_pictures.py), and the names that the shop's list does not have."""
    things, table, packed = json.loads((art / "things.json").read_text("utf-8")), [], []
    place = 4 + 16 * len(things["icons"])
    for key in things["icons"]:
        file = io.BytesIO()
        small(Image.open(art / f"s-{key.replace(':', '-')}.png").convert("RGBA")).save(file, "PNG", optimize=True)
        table.append(struct.pack("<4I", *map(int, key.split(":")), place, len(file.getvalue())))
        packed.append(file.getvalue())
        place += len(packed[-1])
    (out / "stuff.pak").write_bytes(struct.pack("<I", len(table)) + b"".join(table + packed))
    sold = {f"{item['category']}:{item['itemId']}": item["name"] for item in json.loads((GAME.parent / "server-go/internal/data/economy/catalog.json").read_text("utf-8"))["items"]}
    names = {**{f"{category}:{id}": name for category, rows in things["lists"].items() for id, name in rows if id}, **things["stuff"]}
    names = {key: name for key, name in names.items() if sold.get(key) != name}
    (OUT / "names.json").write_text(json.dumps(names, ensure_ascii=False, separators=(",", ":")), "utf-8")

def spelled(tree):
    """Picture names as the files are called; the ground is kept only where it is seen."""
    def file(name): return name and re.sub(r"[^\w@-]", lambda letter: f"~{ord(letter[0]):x}", name, flags=re.ASCII)
    if tree.get("picture"): tree["picture"] = file(tree["picture"])
    if (tree.get("picture") or "").endswith("1920x1080"): tree["picture"], tree["at"] = "ground", [0, 0, 1600, 900]
    if tree.get("series"): tree["series"] = [file(name) for name in tree["series"]]
    for part in tree.get("parts", []): spelled(part)
    return tree

def make(plates, art, out):
    out = out / "garage"
    out.mkdir()
    pictures(art, out)
    preparation(plates, out)
    for name, begin in DRAWN.items(): shutil.copy(drawn(plates, begin), out / f"{name}.png")
    for name, box in {"digits": (0, 0, 560, 48), "words": (0, 0, 1080, 100)}.items():  # letters of the browser's own font, four times as large
        ink = Image.open(plates / f"garage-{name}.png").convert("L").crop(box)
        Image.merge("LA", (Image.new("L", ink.size, 255), ink)).convert("RGBA").save(out / f"thin-{name}.png")
    about, windows, films, found, cards = [json.loads((art / f"{name}.json").read_text("utf-8")) for name in ("art", "windows", "films", "karts", "cards")]
    for file in [art / "cards.kpk", art / "faces.kpk", *art.glob("skidMark-*.kpk")]: shutil.copy(file, out)  # tools/garage_cards.py
    films |= {film["name"]: film for film in json.loads((art / "more.json").read_text("utf-8")).values()}
    parts, tune = about["parts"], about["kartune"]
    keep = re.compile(r"^kartBodyEffct_|^exceedDesc|^disassemble|^loGrade|^parts(Engine|Handle|Wheel|Booster)12$")
    stuff(art, out)
    data = {
        "karts": karts(found), "weights": found["weights"],
        "body": {kind: [source["table"]["rows"][name] for name in SCORES] for kind, source in found["sources"].items()},
        "grid": {grade: {name: [[row["min"], row["max"], row["unit"]] for row in rows] for name, rows in fields.items()} for grade, fields in found["sources"]["x-v1"]["grid"].items()},
        "partScores": {f"{part['category']}:{part['itemId']}": part["score"] for part in found["sources"]["xun"]["parts"]},
        "skillScores": {id: [[row[name] for name in SCORES if name != "SteerConstraint"] for row in rows] for id, rows in found["sources"]["xun"]["skills"].items()},
        "parts": [{**part, "name": name} for part, name in zip(parts["list"], about["names"])], "models": parts["models"], "films": films,
        "lamps": [one for one in parts["cosmetics"] if one["slot"] == "tailLamp"], "effects": [one for one in parts["cosmetics"] if one["slot"] == "boosterEffect"], "coatings": parts["coatings"],
        "skills": about["skills"], "abilities": about["abilities"], "exceedTypes": tune["exceedTypes"], "exceedUnable": tune["exceedUnable"], "rarities": {int(key): webui_solo.colour(color)[0] for key, color in about["tuning"]["qualityColors"].items()},
        "told": {one["id"]: [one["title"], one["description"]] for one in tune["enchant"]},
        "words": {key: text for key, text in {**parts["strings"], **{key: text for key, text in tune["strings"].items() if key.startswith("exceedDesc")}}.items() if keep.search(key) and not re.search("[가-힣]", text)},
        "tutorial": [[f"tutorial-{page['image']}", page["template"] == "1"] for page in json.loads((art / "tutorial.json").read_text("utf-8"))["pages"]],
        "cards": {**{key: value for key, value in cards.items() if key != "failed"}, "cameras": {kind: [round(value, 5) for value in [*place, *along, angle]] for kind, (place, along, angle, *_) in cards["cameras"].items()}},
        "moves": json.loads((art / "moves.json").read_text("utf-8")),
        "plates": json.loads((art / "plates.json").read_text("utf-8"))["ids"],
        "trees": {name: spelled(tree) for name, tree in windows["trees"].items() if not name.startswith("thing")}, "frames": {name: [frame(state) for state in states] for name, states in windows["frames"].items()},
        "styles": {name: [{"frame": frame(state["frame"]), "color": webui_solo.colour({"white": "#ffffff", "black": "#3c3c3c"}.get(state["textColor"], state["textColor"]))[0]} for state in style["states"]] for name, style in windows["styles"].items()},
        "bar": [frame(parts["scrollbar"]["areaFrame"]), *[frame(state) for state in parts["scrollbar"]["buttonFrames"]]],
        "buttons": {name: frame(state) for name, state in {**{f"action{state}": one for state, one in tune["actionFrames"].items()}, **tune["windowFrames"]}.items()},
    }
    (out / "garage.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    phone(out, OUT)

if __name__ == "__main__": phone(OUT.parent / "Unity" / "DesktopOnly/webui/garage", OUT)
