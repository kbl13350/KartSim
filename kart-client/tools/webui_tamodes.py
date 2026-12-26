"""The windows of 赛道对决, 排位计时赛, 竞争排位赛 and the replays for the desktop interface: Unity/DesktopOnly/webui/garage/ta, called by tools/webui.py;
"python3 tools/webui_tamodes.py" makes only this folder anew. Source: .work/tamodes-art, which "python3 tools/webui_tamodes.py art" takes from
the web client (tools/export/tamodes.js, needs the game's resources and Chrome)."""
import json, pathlib, re, shutil, sys

HERE = pathlib.Path(__file__).resolve().parent.parent
ART = HERE / ".work/tamodes-art"

# Pages written down by tools/webui/capture.mjs: a picture on the wanted layer, the part that is kept, the places left empty because they are live.
PLATES = {
    "duel": ("99455635", [136, 47, 1328, 785], [[1036, 97, 205, 40], [1243, 97, 205, 40], [1034, 140, 416, 440], [147, 110, 586, 480], [550, 129, 586, 480], [596, 342, 73, 49], [188, 105, 502, 24], [154, 613, 352, 206], [690, 655, 140, 160],
        [1037, 665, 132, 22], [1037, 722, 132, 22], [865, 650, 71, 52], [865, 707, 71, 52], [865, 763, 71, 52], [1090, 781, 24, 20], [1200, 610, 248, 210], [1428, 56, 26, 26]]),
    "ranking": ("768ca6ec", [136, 47, 1328, 785], [[350, 115, 500, 450], [991, 166, 458, 420], [1037, 664, 132, 22], [1037, 721, 132, 22], [858, 648, 71, 52], [858, 705, 71, 52], [858, 762, 71, 52], [1080, 780, 48, 20], [1203, 608, 248, 214],
        [728, 645, 112, 171], [155, 613, 360, 214], [1428, 56, 26, 26]]),
    "replays": ("f6317dc5", [128, 123, 1344, 634], [[256, 128, 416, 40], [128, 171, 550, 330], [706, 180, 756, 570]]),
}

def art():
    import web_export
    from physics_scene import GAME
    if ART.exists(): shutil.rmtree(ART)
    ART.mkdir(parents=True)
    def take(name, body):
        kind, _, file = name.partition("/")
        if file: (ART / f"{file}.png").write_bytes(body)
        elif name != "done": (ART / f"{name}.json").write_bytes(body)
    prizes = json.loads((GAME.parent / "server-go/internal/data/season/competitive.json").read_text("utf-8"))["rewards"].values()
    items = sorted({f"{item['category']}:{item['itemId']}" for prize in prizes for item in prize["items"]})
    for part in ({"part": "windows"}, {"part": "gifts", "list": ",".join(items)}): web_export.session("tamodes.js", web_export.bundle("tamodes.js"), part, "done", take, 300)

def spelled(tree):
    """Picture names as the files are called, with their folder (Garage.Art)."""
    def file(name): return name and "ta/" + re.sub(r"[^\w@-]", lambda letter: f"~{ord(letter[0]):x}", name, flags=re.ASCII)
    if tree.get("picture"): tree["picture"] = file(tree["picture"])
    if tree.get("series"): tree["series"] = [file(name) for name in tree["series"]]
    for part in tree.get("parts", []): spelled(part)
    return tree

def make(out):
    from webui_garage import frame
    from webui_solo import compose
    garage = out / "garage"
    folder = garage / "ta"
    if folder.exists(): shutil.rmtree(folder)
    folder.mkdir()
    windows = json.loads((ART / "windows.json").read_text("utf-8"))
    if windows["missing"]: raise SystemExit(f"not found: {windows['missing']}")
    known = json.loads((garage / "garage.json").read_text("utf-8"))["frames"]
    frames = {name: [frame(state) for state in states] for name, states in windows["frames"].items() if name not in known}
    for file in ART.glob("t-*.png"):
        name = file.stem[2:]
        if not name.startswith("frame-"): shutil.copy(file, folder / f"{name}.png")
        elif not (garage / f"{name}.png").exists(): shutil.copy(file, garage / f"{name}.png")
    plates, words = {}, {}
    for name, (mark, part, live) in PLATES.items():
        picture, words[name] = compose(HERE / ".work/plates/tamodes", name, mark, part, live)
        picture.save(folder / f"{name}.png")
        plates[name] = part
    from PIL import Image, ImageDraw
    round = Image.new("L", (14 * 8, 14 * 8))
    ImageDraw.Draw(round).rounded_rectangle((0, 0, 14 * 8 - 1, 14 * 8 - 1), 6 * 8, 255)
    Image.merge("LA", (Image.new("L", (14, 14), 255), round.resize((14, 14), Image.BOX))).convert("RGBA").save(folder / "round.png")
    data = {"trees": {name: spelled(tree) for name, tree in windows["trees"].items()}, "frames": frames, "plates": plates, "words": words}
    (folder / "ta.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print(f"ta: {len(list(folder.glob('*.png')))} pictures, {sum(file.stat().st_size for file in folder.iterdir()) / 1e6:.1f} MB")

if __name__ == "__main__": art() if sys.argv[1:] == ["art"] else make(HERE / "Unity/DesktopOnly/webui")
