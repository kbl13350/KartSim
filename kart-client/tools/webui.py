#!/usr/bin/env python3
"""Packs the desktop interface: pages photographed from the web client (tools/webui/capture.mjs, in .work/plates) and the
race displays (tools/export/hud.js, in .work/hud) into Unity/DesktopOnly/webui. All positions are pixels of the web client's 1600 x 900 stage."""
import gzip, json, os, pathlib, shutil, sys, unicodedata
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from PIL import Image, ImageChops, ImageDraw
import webui_arena, webui_city, webui_entry, webui_garage, webui_home, webui_lottery, webui_myroom, webui_school, webui_season, webui_social, webui_solo, webui_tamodes

HERE = pathlib.Path(__file__).resolve().parent.parent
CONTENT = pathlib.Path(os.environ.get("KARTSIM_CONTENT") or HERE / "Content")
WORK, OUT = HERE / ".work", HERE / "Unity/DesktopOnly/webui"
PLATES, HUD = WORK / "plates", WORK / "hud"
STAGE = [0, 0, 1600, 834]

# page picture: photograph, the part that is kept, spots to clear of the example's words. A cleared spot takes the colours at `x`, row by row.
PAGES = {
    "backdrop": ("backdrop", None, []),
}
OPAQUE = {"backdrop"}
# Pictures the web client draws, by the name under which capture.mjs wrote them down.
DRAWN = {
    "race-lap": "accb782f", "race-diagonal": "c594d303", "race-small": "51e4d59e", "race-time": "1fa4ad55", "race-best": "6d4c1ba1", "race-digits": "75f3cd44",
    "race-st": "7510620b", "race-name": "1ae66635", "race-name2": "083cc745", "race-slot": "c2d08a25", "race-place": "edc38f1c",
    "result-crash": "8b473ba3", "result-times": "6069328f", "result-boost": "867b2b9d", "result-digits": "c3ee992a", "result-rp": "ddbb67cf", "result-lucci": "2000bb40",
    "bar-off": "5405c996", "shop-strip": "53a2dea5",
}

def photo(name):
    picture = Image.open(PLATES / f"{name}.png").convert("RGBA")
    return picture

def page(job):
    name, (source, part, clear) = job
    picture = photo(source)
    if part is None: part = [0, 0, 1600, 900] if name != "backdrop" else STAGE
    else:
        if picture.width != 3200: picture = picture.resize((3200, 1800), Image.LANCZOS)
        pixels = np.array(picture)
        for (x, y, w, h), at in clear: pixels[2 * y:2 * (y + h), 2 * x:2 * (x + w)] = pixels[2 * y:2 * (y + h), 2 * at:2 * at + 1]
        x, y, w, h = [2 * v for v in part]
        picture = Image.fromarray(pixels[y:y + h, x:x + w])
    if name in OPAQUE:
        ground = Image.new("RGB", picture.size)
        ground.paste(picture, mask=picture.getchannel("A"))
        ground.save(OUT / "ui" / f"{name}.jpg", quality=92, subsampling=0)
    else: picture.save(OUT / "ui" / f"{name}.png")
    return name, part

def cut_out(name):
    """An icon off its plain ground, whose colour is in the corner."""
    path = OUT / "ui" / f"{name}.png"
    pixels = np.array(Image.open(path)).astype(float)
    away = np.abs(pixels[..., :3] - pixels[1, 1, :3]).max(2)
    pixels[..., 3] = np.clip((away - 12) * 6, 0, 255)
    Image.fromarray(pixels.astype(np.uint8)).save(path)

def clean_gifts():
    """The lines of the gift window lie between the pixels of the photographs, whose green ground shines through some."""
    for path in [OUT / "ui/shop-give.png", *(OUT / "ui").glob("shop-pick*.png"), *(OUT / "ui").glob("shop-friend*.png")]:
        picture = Image.open(path)
        pixels = np.array(picture.convert("RGB")).astype(int)
        green = pixels[..., 1] > np.maximum(pixels[..., 0], pixels[..., 2]) + 6
        dark = pixels[..., 0] < 200
        pixels[green & dark], pixels[green & ~dark] = (188, 197, 208), 255
        if path.stem != "shop-give":  # and the edges of the arrow's own picture
            pixels[6:46, -47:-44] = pixels[6:46, -51:-48]
            pixels[44:47, -47:-5] = pixels[43:44, -47:-5]
            pixels[2:4, 4:-4], pixels[-4:-2, 4:-4], pixels[4:-4, 2:4], pixels[4:-4, -4:-2] = pixels[6:7, 4:-4], pixels[6:7, 4:-4], pixels[4:-4, 6:7], pixels[4:-4, 6:7]
        clean = Image.fromarray(pixels.astype(np.uint8))
        if picture.mode == "RGBA": clean.putalpha(picture.getchannel("A"))
        clean.save(path)
    # Their frames stand on whole pixels.
    for path in [OUT / "ui/shop-list-give.png", *(OUT / "ui").glob("shop-pick*.png"), *(OUT / "ui").glob("shop-friend*.png")]:
        picture = Image.open(path).convert("RGB")
        pen, right, foot = ImageDraw.Draw(picture), picture.width - 1, picture.height - 1
        if path.stem[-4:] in ("over", "down"):
            pen.rectangle((0, 0, right, foot), outline=(161, 182, 199), width=2)
            pen.rectangle((2, 2, right - 2, 3), fill=(199, 218, 230))
            pen.rectangle((2, 4, right - 2, 5), fill=(227, 242, 252))
        else:
            pen.rectangle((2, 2, right - 2, foot - 2), outline="white", width=2)
            pen.rectangle((0, 0, right, foot), outline=(166, 178, 192), width=2)
        picture.save(path)
    row = Image.new("RGB", (216, 22), "white")
    row.paste((19, 139, 255), (1, 1, 215, 21))
    for x, beside in ((1, 2), (214, 213)):
        for y, below in ((1, 2), (20, 19)):
            row.putpixel((x, y), (187, 222, 255))
            for near in ((beside, y), (x, below)): row.putpixel(near, (42, 150, 255))
    row = row.resize((432, 44), Image.NEAREST)
    for name in ("over", "down"): row.save(OUT / f"ui/shop-row-{name}.png")

def drawn(begin):
    found = sorted([*(PLATES / "img").glob(begin + "*.png"), *(WORK / "web/img").glob(begin + "*.png")])
    if not found: raise SystemExit(f"no picture {begin}*")
    return found[0]

def film(job):
    """A film's pictures side by side, each with an empty pixel around it: light over black in the colours, its cover in alpha."""
    source, target, (_, _, width, height), frames = job
    data = np.pad(np.fromfile(source, np.uint8).reshape(frames, height, width, 4), ((0, 0), (1, 1), (1, 1), (0, 0)))
    width, height = width + 2, height + 2
    columns = min(frames, max(1, 4096 // width))
    rows = -(-frames // columns)
    sheet = np.zeros((rows * height, columns * width, 4), np.uint8)
    for i in range(frames): sheet[i // columns * height:(i // columns + 1) * height, i % columns * width:(i % columns + 1) * width] = data[i]
    Image.fromarray(sheet).save(target, compress_level=6)
    return columns

def panel(source, target):
    """A tachometer's picture as the web client gives it to the graphics card: a little sharper inside (UB of its formats.js), colours times alpha."""
    was = np.array(Image.open(source).convert("RGBA")).astype(float)
    now, alpha = was.copy(), was[1:-1, 1:-1, 3]
    around = (was[1:-1, :-2] + was[1:-1, 2:] + was[:-2, 1:-1] + was[2:, 1:-1]) / 4
    more = np.clip((was[1:-1, 1:-1] - around) * 0.3, -6, 6)
    now[1:-1, 1:-1, 3] += np.where((alpha > 0) & (alpha < 255), more[..., 3], 0)
    now[1:-1, 1:-1, :3] += np.where((alpha == 255) & (around[..., 3] == 255), 1, 0)[..., None] * more[..., :3]
    now = np.rint(np.clip(now, 0, 255))
    now[..., :3] = np.floor(now[..., :3] * now[..., 3:] / 255 + 0.5)
    Image.fromarray(now.astype(np.uint8)).save(target)

def numbers(text): return [float(v) for v in text.split()]

def described(part, names):
    """The panels with what is needed to draw them: kind, place, part of the picture."""
    rows = []
    for node in part["nodes"]:
        a = node["attributes"]
        row = {"kind": node["kind"], "name": a.get("name", ""), "parent": node["parent"], "at": node["at"], "hidden": a.get("visible") == "false"}
        if a.get("texture") in part["sizes"]:
            width, height = part["sizes"][a["texture"]]
            row.update(picture=names[a["texture"]], size=[width, height], uv=numbers(a["uvRect"]) if "uvRect" in a else [0, 0, width, height])
        if a.get("autoLoadImage") and "resetting-1" in names: row.update(picture=names["resetting-1"], second=names["resetting-2"])
        if "altSize" in a: row["over"] = [numbers(a["altRelativePos"])[0], numbers(a["altSize"])[0]]
        if node.get("characters"): row["characters"] = node["characters"]
        if node.get("graduation"): row["dial"] = node["graduation"]
        if "indiGaugeDegree" in a: row["degree"] = float(a["indiGaugeDegree"]); row["drainMs"] = float(a["indiGaugeFullLenth"])
        rows.append(row)
    return rows

def tachometers(hud, pool):
    films, tachos, short = [], {}, {}
    for number, (key, tacho) in enumerate(hud["tachos"].items()):
        pictures = sorted((HUD / "tacho" / key).glob("*.png"))
        if len(pictures) < 3: raise SystemExit(f"no pictures of {key}")
        names, folder = {}, OUT / "tacho" / str(number)
        folder.mkdir(exist_ok=True)
        for i, picture in enumerate(pictures):
            name = unicodedata.normalize("NFC", picture.stem)
            names[name] = f"{number}/{i}"
            if name == "slots": shutil.copy(picture, folder / f"{i}.png")
            else: panel(picture, folder / f"{i}.png")
        # The web client puts the other side's face into the same tachometer (dv of its vehicle.js).
        if "디셉티콘" in key and tacho["type"] == "NineTacho":
            for i in (1, 2): names[f"autobotFace_{i}"] = names[f"decepticonFace_{i}"]
        short[key] = number
        tachos[number] = entry = {"type": tacho["type"], "folder": key.split("-", 1)[1], "slots": names["slots"], "nodes": described(tacho, names), "films": []}
        if "boost" in tacho: entry["boost"] = described(tacho["boost"], names)
        for i, item in enumerate(tacho["films"]):
            job = HUD / "film" / key / f"{item['name']}.raw", folder / f"film{i}.png", item["at"], item["frames"]
            x, y, width, height = item["at"]
            films.append((entry, {**item, "at": [x - 1, y - 1, width + 2, height + 2], "picture": f"{number}/film{i}"}, pool.submit(film, job)))
    for entry, item, work in films: entry["films"].append({**item, "columns": work.result()})
    return tachos, short

def unfold(hud, tachos, short):
    """How many ms the karts with a round gauge unfold when a booster starts (0: its light never gets steady), from their packs."""
    times, missing = {}, []
    for kart, key in hud["karts"].items():
        path = CONTENT / "karts" / f"{kart}.kpk"
        if tachos[short[key]]["type"] != "Tacho1": continue
        if not path.exists():
            missing.append(kart)
            continue
        body = gzip.decompress(path.read_bytes())
        document = json.loads(body[8:8 + int.from_bytes(body[4:8], "little")])
        clip = next((clip["duration"] for clip in document["clips"] if clip["state"] == 1), 0)
        if clip: times[kart] = document["transformTime"] or clip
    if missing: print(f"without a pack in {CONTENT}/karts, so their gauges will not unfold: {len(missing)} karts, {missing[:5]}")
    if not times: raise SystemExit("no gauge unfolds: are the karts exported (tools/content.py)?")
    return times

def grounds(tracks):
    """The small maps as they are, but in greys where they have no colours."""
    for id in tracks:
        picture = Image.open(HUD / "map" / f"{id}.png").convert("RGBA")
        red, green, blue, cover = picture.split()
        coloured = max(ImageChops.difference(red, green).getextrema()[1], ImageChops.difference(green, blue).getextrema()[1]) > 12
        (picture if coloured else Image.merge("LA", (picture.convert("L"), cover))).save(OUT / "map" / f"{id}.png")

def main():
    if OUT.exists(): shutil.rmtree(OUT)
    for name in ("ui", "tacho", "map"): (OUT / name).mkdir(parents=True)
    hud = json.loads((HUD / "hud.json").read_text())
    with ProcessPoolExecutor(6) as pool:
        pages = pool.map(page, PAGES.items())
        tachos, short = tachometers(hud, pool)
        places = dict(pages)
    race = Image.open(PLATES / "s-n1.png").convert("RGBA").resize((1600, 900), Image.LANCZOS)
    for name, spot in {"sign-music": (1291, 666, 1307, 684), "sign-track": (1291, 691, 1309, 705)}.items():
        race.crop(spot).save(OUT / "ui" / f"{name}.png")
        cut_out(name)
    # The shop and the gifts (tools/webui/shop.sh): each part photographed by itself, without words, at the place that the page draws it.
    for file in PLATES.glob("shop-*.png"):
        if file.stem not in ("shop-empty", "shop-gifts-tabs-off"): shutil.copy(file, OUT / "ui" / file.name)
    def part(source, target, x, y, width, height): Image.open(PLATES / f"{source}.png").crop([2 * v for v in (x, y, x + width, y + height)]).save(OUT / f"ui/{target}.png")
    # What is switched off behind a question kept its words, the box of gifts its pages, which the received ones have not, and the opened list a lit row: the picture beside them goes over it.
    def cover(name, x, y, width, height, beside):
        picture = Image.open(OUT / f"ui/{name}.png")
        picture.paste(picture.crop((2 * beside, 2 * y, 2 * beside + 1, 2 * (y + height))).resize((2 * width, 2 * height)), (2 * x, 2 * y))
        picture.save(OUT / f"ui/{name}.png")
    part("shop-gifts-tabs-off", "shop-gifts-tab-off", 0, 0, 483, 30)
    cover("shop-gifts-tab-off", 198, 2, 88, 24, 190)
    cover("shop-take-off", 22, 12, 34, 24, 15)
    cover("shop-gifts", 146, 540, 706, 30, 140)
    # Its border lies between the pixels and was photographed half through: it is black, and the box begins right beside it.
    gifts = Image.open(OUT / "ui/shop-gifts.png")
    for x, beside in ((6, 10), (1992, 1988)): gifts.paste(gifts.crop((beside, 0, beside + 1, 1176)).resize((2, 1176)), (x, 0))
    pen = ImageDraw.Draw(gifts)
    pen.rectangle((6, 1166, 1993, 1167), fill="#a9b0be")
    pen.rectangle((4, 4, 1995, 1169), outline="#050505", width=2)
    gifts.save(OUT / "ui/shop-gifts.png")
    cover("shop-list-give", 4, 4, 220, 48, 4)
    clean_gifts()
    # Where the tip's frame is joined together the browser lets a little of the page through.
    tip = np.array(Image.open(OUT / "ui/shop-tip.png"))
    tip[:, 488:490, 3] = tip[:, 488:490, 3] * 0.76
    Image.fromarray(tip).save(OUT / "ui/shop-tip.png")
    # Frames that are drawn out to any size or let the page shine through are taken from the web client's own picture.
    for name, place in {"shop-dark": (0, 112, 6, 118), "shop-named": (105, 22, 118, 48), "shop-bar": (105, 48, 118, 60),
                        "shop-bar-thumb": (162, 94, 174, 119), "shop-bar-thumb-over": (138, 94, 150, 119), "shop-bar-thumb-down": (150, 94, 162, 119)}.items():
        frame = Image.open(drawn("78d671eb")).convert("RGBA").crop(place)
        frame.resize((2 * frame.width, 2 * frame.height), Image.NEAREST).save(OUT / f"ui/{name}.png")
    # The ring that turns while the shop is read; the web client has it from its style sheet.
    size = 30 * 8
    ring = Image.new("RGBA", (size, size))
    draw, thick = ImageDraw.Draw(ring), round(size * 4 / 36)
    draw.arc((0, 0, size - 1, size - 1), 0, 360, (255, 255, 255, 64), thick)
    draw.arc((0, 0, size - 1, size - 1), 225, 315, (255, 230, 107, 255), thick)
    ring.resize((60, 60), Image.LANCZOS).save(OUT / "ui/shop-spinner.png")
    banners = {}
    for name, item in hud["banners"].items():
        file = "banner-" + str(sorted({b["texture"] for b in hud["banners"].values()}).index(item["texture"]))
        shutil.copy(HUD / "banner" / f"{item['texture']}.png", OUT / "ui" / f"{file}.png")
        banners[name] = {**item, "texture": file}
    for file in PLATES.glob("mark-*.png"): shutil.copy(file, OUT / "ui" / file.name)
    shutil.copy(HUD / "banner/item6.png", OUT / "ui/item-boost.png")
    for name, begin in DRAWN.items(): shutil.copy(drawn(begin), OUT / "ui" / f"{name}.png")
    grounds(hud["maps"])
    shutil.copy(WORK / "places.pak", OUT / "places.pak")  # tools/item_pictures.py
    webui_solo.make(PLATES, OUT)
    webui_garage.make(PLATES, WORK / "garage-art", OUT)
    webui_tamodes.make(OUT)
    webui_arena.make(OUT)
    webui_entry.make(PLATES, OUT)
    home_places, home = webui_home.pack(PLATES, OUT)
    webui_myroom.make(WORK / "myroom-art", OUT, home["room"]["id"])
    webui_social.make(WORK / "social-art", OUT)
    webui_lottery.make(WORK / "lottery-art", OUT)
    webui_season.make(WORK / "season-art", OUT)
    webui_school.make(OUT)
    webui_city.make(WORK / "city-art", OUT)
    data = {"places": {**places, **home_places}, "home": home, "karts": {kart: short[key] for kart, key in hud["karts"].items()}, "unfold": unfold(hud, tachos, short), "bare": hud["bare"], "tachos": tachos, "maps": hud["maps"], "banners": banners}
    (OUT / "webui.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print(f"{sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file()) / 1e6:.1f} MB, {len(tachos)} tachometers, {sum(len(t['films']) for t in tachos.values())} films, {len(hud['maps'])} maps")

if __name__ == "__main__": grounds(json.loads((HUD / "hud.json").read_text())["maps"]) if sys.argv[1:] == ["maps"] else main()
