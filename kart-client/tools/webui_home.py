"""The lobby's home page for tools/webui.py: photographs .work/plates/home-* (tools/webui/capture.mjs) and what
tools/lobby.py wrote there (pictures, rooms, film). A new player's room goes into the app, the others into Content/rooms."""
import gzip, hashlib, json, re, shutil
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
from export import CONTENT, repack

def carousel(plates, ui):
    """The pictures in their own size: the browser makes them smaller by its simplest way, and so does the app. Behind a strip stands itself, enlarged, darker and out of focus."""
    w, h = 584, 336
    for file in [*plates.glob("home-banner*.png"), *plates.glob("home-promo*.png")]:
        picture = Image.open(file).convert("RGB")
        picture.save(ui / f"{file.stem}.jpg", quality=95, subsampling=0)
        if "promo" not in file.stem or picture.width / picture.height <= w / h: continue
        wide, high = round(w * 1.2), round(h * 1.2)
        x = (picture.width - picture.height * wide / high) / 2
        behind = picture.resize((wide, high), Image.LANCZOS, (x, 0, picture.width - x, picture.height)).filter(ImageFilter.GaussianBlur(h * .06))
        behind = behind.crop((round(w * .1), round(h * .1), round(w * .1) + w, round(h * .1) + h))
        ImageEnhance.Brightness(behind).enhance(.62).save(ui / f"{file.stem}-behind.jpg", quality=92)

def unmarked(file, target):
    """
    A frame photographed at twice its size, back in its own: drawn out, every pixel has a quarter of its neighbour, and its lines would lie
    between the pixels. The outermost rows and columns, where the green marks of its original show, are not needed for that.
    """
    sheet = np.array(Image.open(file).convert("RGBA")).astype(float)
    sheet[..., :3] *= sheet[..., 3:] / 255
    for _ in range(2):
        sheet = np.concatenate([1.5 * sheet[1:-1:2] - .5 * sheet[2::2], 1.5 * sheet[-2:-1] - .5 * sheet[-3:-2]]).swapaxes(0, 1)
    sheet[..., :3] *= 255 / np.maximum(sheet[..., 3:], 1)
    Image.fromarray(np.clip(sheet.round(), 0, 255).astype(np.uint8)).save(target)

def pack(plates, out):
    ui, about = out / "ui", json.loads((plates / "home.json").read_text())
    def photo(name): return Image.open(plates / f"{name}.png").convert("RGBA")
    def part(name, corner, x, y, w, h):
        """A part of a photograph that began at `corner`, in pixels of the stage."""
        return photo(name).crop([2 * v for v in (x - corner[0], y - corner[1], x - corner[0] + w, y - corner[1] + h)])
    def clear(picture, corner, *spots):
        for x, y, w, h in spots: picture.paste("white", [2 * v for v in (x - corner[0], y - corner[1], x - corner[0] + w, y - corner[1] + h)])
        return picture
    def light(picture):
        """A white sign off its dark ground."""
        pixels = np.array(picture.convert("L")).astype(float)
        ground = pixels[0].mean()
        return Image.merge("LA", (Image.new("L", picture.size, 255), Image.fromarray(np.clip((pixels - ground - 6) * 255 / (249 - ground), 0, 255).astype(np.uint8))))
    def rounded(picture, radius):
        mask = Image.new("L", (picture.width * 4, picture.height * 4), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), radius * 8, 255)
        picture = picture.convert("RGBA")
        picture.putalpha(mask.resize(picture.size, Image.LANCZOS))
        return picture
    def framed(picture):
        """The web draws a window's outer line and what lies beside it in whole pixels only when it is not enlarged."""
        pixels = np.array(picture.convert("RGB"))
        pixels[:, 2:4], pixels[:, -4:-2] = pixels[:, 4:5], pixels[:, -5:-4]
        pixels[2:4], pixels[-4:-2] = (64, 115, 183), pixels[-5]
        pixels[:2] = pixels[-2:] = pixels[:, :2] = pixels[:, -2:] = 5
        return Image.fromarray(pixels)

    # Windows without what is live in them.
    places = {}
    def window(name, source, corner, spot, *spots):
        clear(photo(source), corner, *spots).crop([2 * v for v in (spot[0] - corner[0], spot[1] - corner[1], spot[0] - corner[0] + spot[2], spot[1] - corner[1] + spot[3])]).convert("RGB").save(ui / f"{name}.png")
        places[name] = list(spot)
    window("home-quickset", "home-quickset-off", (560, 170), (566, 176, 468, 549), (596, 260, 414, 376))
    window("home-account", "home-account", (530, 221), (536, 227, 528, 447), (680, 276, 370, 236), (687, 535, 183, 25))
    # Its first button as it is while the mouse is on the second one.
    with Image.open(ui / "home-account.png") as window_now:
        window_now.paste(part("home-account-idle", (530, 221), 664, 617, 132, 41).convert("RGB"), (2 * (664 - 536), 2 * (617 - 227)))
        window_now.save(ui / "home-account.png")
    # The message with one button: with two lines, and shorter by one.
    window("home-note", "home-note", (566, 325), (574, 333, 452, 234))
    note = Image.open(ui / "home-note.png")
    short = Image.new("RGB", (904, 420))
    short.paste(note.crop((0, 0, 904, 220)), (0, 0))
    short.paste(note.crop((0, 268, 904, 468)), (0, 220))
    short.save(ui / "home-note-short.png")
    places["home-note-short"] = [574, 345, 452, 210]
    # The message box, and the window 资源下载 with its question; its rows, gauge and buttons are drawn on it.
    window("home-ask", "home-ask", (566, 337), (574, 345, 452, 210))
    for name in ("home-quickset", "home-account", "home-note", "home-note-short", "home-ask"): framed(Image.open(ui / f"{name}.png")).save(ui / f"{name}.png")
    window("home-fetch", "home-fetch-done", (410, 130), (416, 135, 768, 631), (436, 206, 302, 438), (826, 320, 275, 23))
    window("home-fetch-ask", "home-fetch-ask", (570, 340), (586, 355, 428, 191))
    with Image.open(ui / "home-fetch.png") as window_now:
        window_now.paste((196, 206, 214), [2 * v for v in (770 - 416, 463 - 135, 1158 - 416, 582 - 135)])
        window_now.save(ui / "home-fetch.png")
    for name, source, spot in (("do", "part", (848, 386, 110, 28)), ("do-off", "done", (848, 386, 110, 28)), ("all", "part", (974, 653, 96, 28)), ("all-off", "part", (1076, 653, 96, 28)),
            ("page", "part", (1005, 616, 70, 24)), ("page-off", "part", (853, 616, 70, 24))): part(f"home-fetch-{source}", (410, 130), *spot).convert("RGB").save(ui / f"home-fetch-{name}.png")
    window("home-tip", "home-tip", (52, 646), (58, 674, 262, 145), (88, 678, 200, 20), (58, 708, 262, 108))
    for name, y in {"on": 272, "off": 496}.items(): part("home-quickset", (560, 170), 602, y - 8, 17, 17).convert("RGB").save(ui / f"home-check-{name}.png")
    part("home-tip", (52, 646), 296, 680, 18, 18).convert("RGB").save(ui / "home-tip-x.png")
    part("home-popup-frame", (300, 112), 676, 719, 248, 64).convert("RGB").save(ui / "home-pop-ok.png")
    for i, y in enumerate((248, 320)):
        for state, picture in {"": part("home-boards", (1282, 244), 1286, y, 292, 65), "-over": photo(f"home-board{i}-over"), "-down": photo(f"home-board{i}-down")}.items():
            rounded(picture, 4).save(ui / f"home-board{i}{state}.png")
        # Without its title, for one that the server's keeper sets: the colours of the web's style from left to right.
        board = np.array(Image.open(ui / f"home-board{i}.png")).astype(float)
        stops = np.array([[int(color[k:k + 2], 16) for k in (0, 2, 4)] for color in (("1868e6", "1f94fb", "56c8ff"), ("7a35e8", "a45af2", "e27bff"))[i]])
        across = np.clip((np.arange(3, 300) - 2.5) / 579, 0, 1)
        board[4:-4, 3:300, :3] = np.stack([np.interp(across, (0, .55, 1), stops[:, k]) for k in range(3)], 1)
        Image.fromarray(board.astype(np.uint8)).save(ui / f"home-board{i}-blank.png")
    for name, picture in {"gear": part("home-quick-head", (34, 274), 111, 283, 16, 16), "load": part("home-res", (1472, 4), 1504, 12, 16, 15),
        "left": part("home-tip", (52, 646), 64, 654, 13, 17), "right": part("home-tip", (52, 646), 123, 654, 13, 17)}.items():
        light(Image.alpha_composite(Image.new("RGBA", picture.size, (20, 28, 44, 255)), picture)).save(ui / f"home-{name}.png")
    for file in plates.glob("home-*.png"):
        if re.fullmatch(r"home-(pop-ok|tip-\w|acc-\w+|quick-\w+|ask-\w+|note-\w+|fetch-\w+)-(over|down)|home-(event|glove|face|coin|bar|menu|alert|fetch-(row|empty|full)).*", file.stem): shutil.copy(file, ui / file.name)
    for file in plates.glob("home-toast*.png"): unmarked(file, ui / file.name)
    # The web moves the button that is held; so does the app, with a picture that stays in its place.
    held = np.array(Image.open(plates / "home-pop-ok-down.png").convert("RGB"))
    Image.fromarray(np.concatenate([held[3:4], held[3:], held[-1:], held[-1:]])).save(ui / "home-pop-ok-down.png")

    for file in plates.glob("home-still*.png"): Image.open(file).convert("RGB").save(ui / f"{file.stem}.jpg", quality=92)
    carousel(plates, ui)
    for file in plates.glob("home-popup[0-9]*.png"): Image.open(file).convert("RGB").save(ui / f"{file.stem}.jpg", quality=94)

    (out / "room.kpk").write_bytes(gzip.compress(repack((plates / "home-room.pack").read_bytes())[1], 6, mtime=0))
    rooms = []
    (CONTENT / "rooms").mkdir(exist_ok=True)
    for file in plates.glob("home-room[0-9]*.json"):
        room = json.loads(file.read_text())
        data = gzip.compress(repack(file.with_suffix(".pack").read_bytes())[1], 7, mtime=0)
        (CONTENT / "rooms" / f"{room['id']}.kpk").write_bytes(data)
        rooms.append({**room, "bytes": len(data), "hash": hashlib.sha256(data).hexdigest()[:32]})
    shutil.copy(plates / "home-intro.webm", out / "intro.webm")
    return places, {**about, "banners": len(list(plates.glob("home-banner*.png"))), "room": json.loads((plates / "home-room.json").read_text()), "rooms": sorted(rooms, key=lambda room: room["id"])}
