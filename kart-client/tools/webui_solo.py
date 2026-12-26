"""The single player pages of the desktop interface: Unity/DesktopOnly/webui/solo and /season, called by tools/webui.py.
Sources in .work/plates: solo/ (tools/solo_pictures.py) and the pages written down by tools/webui/capture.mjs (solo-*.json, img/)."""
import json, re, shutil
from PIL import Image, ImageDraw
from webui_home import unmarked

# plate: the page written down, its layer (by a picture on it), the part that is kept, the places left empty because they are live
PLATES = {
    "ready": ("solo-picker", "99455635", [136, 47, 1328, 785], [[1036, 97, 205, 40], [1243, 97, 205, 40], [1034, 144, 416, 440], [327, 110, 586, 480], [154, 613, 350, 205], [1037, 665, 132, 22], [1037, 722, 132, 22],
        [865, 650, 71, 52], [865, 707, 71, 52], [865, 763, 71, 52], [1081, 781, 60, 20], [1200, 610, 248, 210], [1428, 56, 26, 26]]),
    "picker": ("solo-picker", "8af61959", [110, 39, 1380, 822], [[111, 90, 190, 690], [289, 137, 12, 640], [318, 101, 20, 20], [406, 101, 20, 20], [351, 100, 32, 18], [439, 100, 32, 18], [315, 147, 1164, 630],
        [1470, 140, 30, 640], [648, 795, 146, 48], [806, 795, 146, 48], [1448, 49, 32, 32]]),
    "pause": ("solo-pause", "191130c9", [620, 360, 360, 180], [[691, 415, 104, 106], [805, 415, 104, 106], [944, 369, 26, 26]]),
}
# Pictures as they are, by the beginning of the name capture.mjs gave them.
DRAWN = {"pause-again0": "191130c9", "pause-again1": "4c1e5037", "pause-menu0": "fe146e9d", "pause-menu1": "2a5058e1", "reverse": "5d3651ba"}
READY = {
    **{f"start{i}": f"btn_gameStart_{i + 1}@cn" for i in range(3)}, **{f"items{i}": f"btn_singleItem2_{i + 1}@cn" for i in range(3)}, **{f"tracks{i}": f"btn_myItem_trackSelect_{i + 1}@cn" for i in range(3)},
    **{f"left{i}": f"timeAttack_main_btnOptionLeft_{i + 1}" for i in range(4)}, **{f"right{i}": f"timeAttack_main_btnOptionRight_{i + 1}" for i in range(4)},
    **{f"reward{i}": f"timeAttack_main_btnReward_{i + 1}" for i in range(4)}, **{f"tab{i}": f"timeAttack_main_tabBtn_{i + 1}" for i in range(4)},
    "goal": "timeAttack_main_slotNormalBG", "goal-hidden": "timeAttack_main_slotSpecialBG", "goal-clear": "timeAttack_main_slotNormalClear", "goal-hidden-clear": "timeAttack_main_slotSpecialClear",
    "goal-bar": "timeAttack_main_slotGageBar", "speed7": "timeAttack_main_iconMode7", "speed4": "timeAttack_main_iconMode4", "mode0": "timeAttack_main_iconBooster0", "mode1": "timeAttack_main_iconBooster1",
    "ghost1": "timeAttack_main_iconGhost1", "ghost2": "timeAttack_main_iconGhost2", "random": "timeAttack_main_randomInfoText@cn",
}

# Unity's names of keys that are not like the browser's.
KEYS = {"NumpadAdd": "NumpadPlus", "NumpadSubtract": "NumpadMinus", "NumpadDecimal": "NumpadPeriod", "Equal": "Equals"}
VIEW = [352, 181, 882, 528, 630]  # the key list: its place, and how high all of it is

def key(name):
    if name in KEYS: return KEYS[name]
    name = re.sub(r"^(Shift|Alt|Bracket)(Left|Right)$", r"\2\1", re.sub(r"^Key(?=.$)", "", name))
    return re.sub(r"^Arrow(.*)", r"\1Arrow", re.sub(r"^Control(Left|Right)$", r"\1Ctrl", name))

def inside(at, spots): return any(at[0] >= x - 1 and at[1] >= y - 1 and at[0] + at[2] <= x + w + 1 and at[1] + at[3] <= y + h + 1 for x, y, w, h in spots)

WHITE = 0xffffff

def colour(text):
    if text.startswith("#"): return int(text[1:7], 16), 1.0
    v = [float(n) for n in re.findall(r"[\d.]+", text)]
    return int(v[0]) << 16 | int(v[1]) << 8 | int(v[2]), v[3] if len(v) > 3 else 1.0

def compose(plates, source, mark, part, live):
    """One layer of a page: its pictures put together, its words as they are written there."""
    page = json.loads((plates / f"{source}.json").read_text())
    layer = next(layer for layer in page if any(op.get("id", "").startswith(mark) for op in layer.get("ops", [])))
    ground, known, words = Image.new("RGBA", (1600, 900)), {}, []
    for op in layer["ops"]:
        if op["t"] == "text":
            last = words[-1] if words else None
            if inside([op["x"], op["y"] - op["px"], op["w"], op["px"]], live): continue
            if last and (last["line"], last["px"]) == (op["y"], op["px"]) and 0 <= op["x"] - last["x"] < last["reach"] + 3:
                if op["x"] >= last["end"] - 0.5: last["text"] += op["text"]; last["end"] = op["x"] + op["w"]; last["reach"] = last["end"] - last["x"]
                if op["kind"] == "stroke": last["rim"] = op["wide"] / 2
                elif op["x"] == last["x"]: last["color"] = colour(op["color"])[0]
                continue
            words.append({"text": op["text"], "x": op["x"], "line": op["y"], "px": op["px"], "color": colour(op["color"])[0], "rim": op["wide"] / 2 if op["kind"] == "stroke" else 0, "end": op["x"] + op["w"], "reach": op["w"]})
            continue
        if inside(op["at"], live) or op["at"][2] >= 1600: continue
        x, y, w, h = op["at"]
        if op["t"] == "rect":
            rgb, alpha = colour(op["color"])
            piece = Image.new("RGBA", (round(w), round(h)), (rgb >> 16, rgb >> 8 & 255, rgb & 255, round(alpha * 255)))
        else:
            if op["id"] not in known: known[op["id"]] = Image.open(next((plates / "img").glob(op["id"][:16] + "*.png"))).convert("RGBA")
            sx, sy, sw, sh = op["src"]
            piece = known[op["id"]].resize((round(w), round(h)), Image.BILINEAR if (w, h) != (sw, sh) else Image.NEAREST, (sx, sy, sx + sw, sy + sh))
        whole = Image.new("RGBA", ground.size)
        whole.paste(piece, (round(x), round(y)))
        ground = Image.alpha_composite(ground, whole)
    x, y, w, h = part
    for word in words: word.pop("end"); word.pop("reach")
    return ground.crop((x, y, x + w, y + h)), words

def make(plates, out):
    """Everything of these pages; the facts go into solo/solo.json."""
    own, solo, season = plates / "solo", out / "solo", out / "season"
    solo.mkdir(); season.mkdir()
    about = json.loads((own / "solo.json").read_text("utf-8"))
    data = {"plates": {}, "words": {}, "ink": {name: [WHITE if color == "white" else colour(color)[0] for _, color in states] for name, states in about["ink"].items()}, "themes": about["themes"], "groups": about["groups"], "said": about["said"], "minimum": about["minimum"], "notice": about["notice"], "described": 225}
    for name, (source, mark, part, live) in PLATES.items():
        picture, words = compose(plates, source, mark, part, live)
        picture.save(solo / f"{name}.png")
        data["plates"][name], data["words"][name] = part, words

    menus = about["menus"]
    cards = menus.pop("banner")
    data["banner"] = [cards[0] + 14, cards[1] + cards[3] - 6, cards[2] - 28, 586 - cards[3] - 24]
    data["menus"] = menus
    for name in menus: data["plates"][f"menu-{name}"] = [0, 0, 1600, 834]
    for file in own.glob("menu-*.png"): shutil.copy(file, solo / file.name)
    shutil.copytree(own / "1", solo / "1")

    for name, picture in READY.items(): shutil.copy(own / "ready" / f"{picture}.png", solo / f"ready-{name}.png")
    for i in range(3): shutil.copy(own / f"settings-image-kick_{i + 1}.png", solo / f"close{i}.png")
    for name, begin in DRAWN.items(): shutil.copy(next((plates / "img").glob(begin + "*.png")), solo / f"{name}.png")
    for name in ("again", "menu"):  # pressed: from the older photograph at twice the size, which lacks the last row
        with Image.open(plates / f"pause-{name}-down.png") as old:
            whole = Image.new("RGB", (208, 212))
            whole.paste(old.crop((2, 210, 210, 212)), (0, 210))
            whole.paste(old.crop((2, 2, 210, 212)), (0, 0))
            whole.save(solo / f"pause-{name}2.png")
    dot = Image.new("L", (96, 96))
    ImageDraw.Draw(dot).ellipse((0, 0, 95, 95), 255)
    Image.merge("LA", (Image.new("L", (24, 24), 255), dot.resize((24, 24), Image.LANCZOS))).save(solo / "dot.png")
    for file in own.glob("picker-*.png"):
        if file.stem != "picker-main": shutil.copy(file, solo / file.name)
    unmarked(own / "picker-notice.png", solo / "picker-notice.png")
    with Image.open(solo / "picker-notice.png") as notice:  # the app writes its title
        notice.paste(notice.crop((178, 8, 179, 37)).resize((68, 29)), (178, 8))
        notice.save(solo / "picker-notice.png")
    shutil.copytree(own / "gift", solo / "gift")

    settings = about["settings"]
    known, usual = {row["code"]: row for row in settings["names"]}, settings["defaults"]
    for name, code in settings["scan"].items(): known.setdefault(code, {"code": code, "name": "", "allowed": False})["key"] = key(name)
    data["settings"] = {**{name: settings[name] for name in ("words", "pads", "keys", "speeds", "refused", "minimum", "blur")}, "names": list(known.values()), "keyView": VIEW,
        "places": {page: rows["frames"] for page, rows in settings["places"].items()}, "controls": {page: rows["controls"] for page, rows in settings["places"].items()},
        "defaults": {"on": {**{name: value for name, value in usual.items() if isinstance(value, bool)}, "itemStateNotice": True, "itemStateTotalNotice": True, "dispIngameItemInfoCard": True}, "volume": {name: usual[name] for name in ("bgmVolume", "fxVolume")}, "keyMap": usual["keyMap"], "gamepadMap": usual["gamepadMap"]}}
    def put(name, whole):
        box = whole.getchannel("A").getbbox()
        box = [box[0] // 2 * 2, box[1] // 2 * 2, -(-box[2] // 2) * 2, -(-box[3] // 2) * 2]
        whole.crop(box).save(solo / f"{name}.png")
        data["plates"][name] = [v / 2 for v in (box[0], box[1], box[2] - box[0], box[3] - box[1])]
    for i in range(4):
        with Image.open(own / f"settings-page{i}.png") as whole:
            if i == 2:  # the names of the keys move with the list
                x, y, _, height, _ = [2 * v for v in VIEW]
                whole.paste(whole.crop((1000, y, 1001, y + height)).resize((1000 - x, height)), (x, y))
            put(f"settings{i}", whole)
    for file in own.glob("settings-*.png"):
        if not re.match(r"settings-(page|full|image|close|bgmVolume)", file.stem): shutil.copy(file, solo / file.name)
    for i in range(1, 5): shutil.copy(own / f"settings-image-btn_radio_{i}.png", solo / f"settings-radio{i - 1}.png")
    for name in ("invalidKey", "alreadyUsedKey"):
        with Image.open(own / f"settings-refused-{name}.png") as whole: put(f"settings-refused-{name}", whole)
    with Image.open(own / "season-loading.png") as whole: put("loading", whole)
    pictures = {row["picture"] for rows in about["season"].values() for row in rows}
    others = sorted(file.stem.removeprefix("season-") for file in own.glob("season-banner*.png"))
    for name in [*pictures, *others]: Image.open(own / f"season-{name}.png").convert("RGB").save(season / f"{name}.jpg", quality=93, subsampling=0)
    (season / "season.json").write_text(json.dumps({**{kind: [{**row, "picture": f"season/{row['picture']}.jpg"} for row in rows] for kind, rows in about["season"].items()}, "others": [f"season/{name}.jpg" for name in others]}))
    (solo / "solo.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
