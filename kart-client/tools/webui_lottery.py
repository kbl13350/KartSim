"""寻宝, 精品道具场 and BINGO2: their stages and windows in the desktop interface, Unity/DesktopOnly/webui/lottery, called by tools/webui.py; and what both
interfaces show of them, bundled with the app: Resources/lottery (the moving scene behind the 精品道具场, the phone's pictures, the original's sentences).
Source: .work/lottery-art (tools/lottery.py, also with `films` and `ground ms=30000`). Alone: python3 tools/webui_lottery.py"""
import gzip, json, shutil
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter
from webui_garage import frame

HERE = Path(__file__).resolve().parent.parent
WORK, DESKTOP, GAME = HERE / ".work", HERE / "Unity" / "DesktopOnly" / "webui", HERE / "Unity" / "Assets" / "GameTouch" / "Resources" / "lottery"
# What the web client greys out (grayscale .6, brightness .8) while an activity is closed.
DIMMED = ["newgacha_Use1_01@zz", "newgacha_Use10_01@zz", "newgacha_Use10con_01@zz", "multiUse_01", "num", "count@zz", "use@zz"]
# The two arrows of the 精品道具场, brighter under the mouse (brightness 1.25).
ARROWS = ["왼쪽화살_01", "오른화살_01"]
RARITIES = {"normal": "일반", "rare": "레어", "epic": "에픽", "unique": "유니크", "legend": "레전드", "special": "스페셜", "ultimate": "얼티밋"}

# Sentences of the original's BINGO windows, which the phone shows too.
WORDS = ["startBody", "warnChangeBingoSet", "selectBingoSetTip", "selectBingoSetTip2", "mileagePrizeDlgMsg2", "bingoCompleteRewardText", "bingoCompleteReplaceRewardText"]

def spell(name): return name and "".join(letter if letter.isascii() and (letter.isalnum() or letter in "_-@") else f"~{ord(letter):x}" for letter in name)

def spelled(tree):
    """Picture names as the files are called."""
    if tree.get("picture"): tree["picture"] = spell(tree["picture"])
    if tree.get("series"): tree["series"] = [spell(name) for name in tree["series"]]
    for part in tree.get("parts", []): spelled(part)
    return tree

def matrix(picture, *by):
    """The browser's filters: every one a matrix on the colours."""
    data = np.asarray(picture.convert("RGBA")).astype(float)
    for one in by: data[..., :3] = np.clip(data[..., :3] @ np.array(one).T, 0, 255)
    return Image.fromarray(data.round().astype(np.uint8), "RGBA")

def gray(much):
    rest, weight = 1 - much, np.array([.2126, .7152, .0722])
    return [[weight[c] + rest * ((r == c) - weight[c]) for c in range(3)] for r in range(3)]

def turned(degrees):
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    return [[.213 + c * .787 - s * .213, .715 - c * .715 - s * .715, .072 - c * .072 + s * .928],
            [.213 - c * .213 + s * .143, .715 + c * .285 + s * .140, .072 - c * .072 - s * .283],
            [.213 - c * .213 - s * .787, .715 - c * .715 + s * .715, .072 + c * .928 + s * .072]]

def light(size=224, room=56):
    """The light on a slot of the board: a round shadow outside and inside of its edge (box-shadow 0 0 30px 12px, inset 0 0 26px 8px #fff6a8), at two thirds of a pixel."""
    whole = size + 2 * room
    y, x = np.mgrid[:whole, :whole] + .5
    far = np.hypot(x - whole / 2, y - whole / 2)
    disc = lambda radius: np.clip(radius - far + .5, 0, 1)
    soft = lambda mask, blur: np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur / 2))).astype(float) / 255
    inside = disc(size / 2)
    cover = (1 - inside) * soft(disc(size / 2 + 12), 30) + inside * (1 - soft(disc(size / 2 - 8), 26))
    return Image.fromarray(np.dstack([np.full_like(far, c) for c in (0xff, 0xf6, 0xa8)] + [cover * 255]).round().astype(np.uint8), "RGBA")

def strip(files):
    pictures = [Image.open(file).convert("RGBA") for file in files]
    made = Image.new("RGBA", (sum(one.width for one in pictures), pictures[0].height))
    for i, one in enumerate(pictures): made.paste(one, (i * one.width, 0))
    return made

def line(art, width):
    """The bar over a full line of the BINGO board, in one piece because it is drawn slanted: 8 pixels at each end, the rest between them drawn out."""
    small, made = Image.open(art / "w-line.png").convert("RGBa"), Image.new("RGBa", (width, 18))
    for part, x, wide in ((0, 8), 0, 8), ((8, small.width - 8), 8, width - 16), ((small.width - 8, small.width), width - 8, 8):
        made.paste(small.crop((part[0], 0, part[1], small.height)).resize((wide, 18), Image.BILINEAR), (x, 0))
    return made.convert("RGBA")

def make(art, out, game=GAME):
    folder = out / "lottery"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for file in art.glob("w-*.png"): shutil.copy(file, folder / file.name[2:])
    found = json.loads((art / "windows.json").read_text("utf-8"))
    (folder / "lottery.json").write_text(json.dumps({"trees": {name: spelled(tree) for name, tree in found["trees"].items()}, "frames": {name: [frame(state) for state in states] for name, states in found["frames"].items()}, "words": {}}, ensure_ascii=False, separators=(",", ":")))
    for name in DIMMED: matrix(Image.open(art / f"w-{spell(name)}.png"), gray(.6), np.eye(3) * .8).save(folder / f"{spell(name)}~dim.png")
    for name in ARROWS: matrix(Image.open(art / f"w-{spell(name)}.png"), np.eye(3) * 1.25).save(folder / f"{spell(name)}~lit.png")
    glows = {rarity: Image.open(art / f"w-{spell('아이템출현광원_' + name)}.png") for rarity, name in RARITIES.items()}
    for rarity, picture in glows.items():
        shutil.copy(picture.filename, folder / f"glow-{rarity}.png")
        matrix(picture, turned(-20), np.eye(3) * 1.2).save(folder / f"glow-{rarity}-sure.png")
    light().save(folder / "light.png")
    # The rings around a drawn number are drawn in 400 ms and stay.
    for name in "check", "last": strip(sorted(art.glob(f"film-{name}-*.png"))[:11]).save(folder / f"ring-{name}.png")
    for width in 400, 550: line(art, width).save(folder / f"line-{width}.png")
    common(art, game, found, glows)

def round_of(ground, body):
    """How many moments the scene runs until all of its pieces begin again (tools/lottery.py ground ms=30000 takes several rounds); the first moment of all is another."""
    pieces, frames = ground["pieces"], ground["frames"]
    corners = sum(piece["count"] for piece in pieces)
    data = np.frombuffer(body, np.uint8).reshape(frames, -1)
    places = data[:, 4 * len(pieces):4 * len(pieces) + 4 * corners].copy().view("<i2").astype(int)
    for many in range(100, frames // 2):
        unlike = [np.abs(kept[many + 1:] - kept[1:-many]).max() for kept in (places / ground["fine"], data[:, 0:2 * len(pieces):2].astype(int))]
        if unlike[0] <= 1 and unlike[1] <= 4: return many
    raise SystemExit("the scene does not come round; take more of it")

def common(art, game, found, glows):
    shutil.rmtree(game, ignore_errors=True)
    (game / "cover").mkdir(parents=True)
    ground, body = json.loads((art / "ground.json").read_text("utf-8")), (art / "ground.bytes").read_bytes()
    size, many = len(body) // ground["frames"], round_of(ground, body)
    ground.pop("odd", None)
    ground |= {"file": ground["name"], "frames": many + 1, "durationMs": many * ground["stepMs"]}
    (game / "cover" / "ground.bytes").write_bytes(gzip.compress(body[many * size:(2 * many + 1) * size], 9, mtime=0))
    for i in range(ground["pictures"]): shutil.copy(art / f"cover-ground-{i}.png", game / "cover" / f"ground-{i}.png")
    for rarity, picture in glows.items(): picture.save(game / f"glow-{rarity}.png", optimize=True)
    # The board's cube, as treasure-hunt-view.ts cuts it (background-size 290.9% 145.5%, at 28% 4%).
    cube = Image.open(art / f"w-{spell('확정가챠꽝아이템')}.png").convert("RGBA")
    wide, high = cube.width / 2.909, cube.height / 1.455
    x, y = (cube.width - wide) * .28, (cube.height - high) * .04
    cube.resize((192, 192), Image.LANCZOS, (x, y, x + wide, y + high)).save(game / "cube.png", optimize=True)
    for name in "check", "last": strip(sorted(art.glob(f"film-{name}-*.png"))[:11]).save(game / f"ring-{name}.png", optimize=True)
    # The paper that flies when the points' prize is given: a second long, four beside each other, sixteen in a picture of 2048 at most.
    burst = [Image.open(art / f"film-mileage-{i:03}.png").convert("RGBA") for i in range(25)]
    for number in range(0, 25, 16):
        some = burst[number:number + 16]
        sheet = Image.new("RGBA", (4 * some[0].width, (len(some) + 3) // 4 * some[0].height))
        for i, one in enumerate(some): sheet.paste(one, (i % 4 * one.width, i // 4 * one.height))
        sheet.save(game / f"confetti-{number // 16}.png", optimize=True)
    words = {}
    for tree in found["trees"].values(): words |= {key: tree["strings"][key] for key in WORDS if key in tree.get("strings", {})}
    (game / "lottery.json").write_text(json.dumps({"ground": ground, "words": words}, ensure_ascii=False, separators=(",", ":")))
    print(f"lottery: {len(list(art.glob('w-*.png')))} pictures, the scene's round {ground['durationMs']} ms of {len(ground['pieces'])} pieces, {sum(file.stat().st_size for file in game.rglob('*') if file.is_file()) / 1e6:.1f} MB bundled")

if __name__ == "__main__": make(WORK / "lottery-art", DESKTOP)
