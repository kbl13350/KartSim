"""The windows of the 等级赛 and of the 轮换模式 for the desktop interface: Unity/DesktopOnly/webui/garage/tier, called by tools/webui.py, and the pictures of the
grades for the phone: Unity/Assets/GameTouch/Resources/tier. "python3 tools/webui_arena.py" makes only these two anew. Source: .work/tier-art,
which "python3 tools/webui_arena.py art" takes from the web client (tools/export/tier.js, needs the game's resources and Chrome)."""
import json, pathlib, re, shutil, struct, sys

HERE = pathlib.Path(__file__).resolve().parent.parent
ART, PHONE = HERE / ".work/tier-art", HERE / "Unity/Assets/GameTouch/Resources/tier"
CLASSES = ["주니어", "시니어", "아마추어", "프로", "마스터", "레전드"]


def art():
    import web_export
    if ART.exists(): shutil.rmtree(ART)
    ART.mkdir(parents=True)
    def take(name, body):
        kind, _, file = name.partition("/")
        if file: (ART / f"{file}.png").write_bytes(body)
        elif name != "done": (ART / f"{name}.json").write_bytes(body)
    web_export.session("tier.js", web_export.bundle("tier.js"), {"goods": ",".join(f"{category}:{id}" for category, id in goods())}, "done", take, 300)


def goods():
    """The rewards of the seasons that are not in items.pak."""
    from webui_garage import GAME
    data = (HERE / "Unity/Assets/StreamingAssets/Game/items.pak").read_bytes()
    known = {struct.unpack_from("<2I", data, 4 + 16 * i) for i in range(struct.unpack_from("<I", data)[0])}
    rewards = json.loads((GAME.parent / "server-go/internal/data/season/tier.json").read_text("utf-8"))["rewards"]
    return sorted({(item["category"], item["itemId"]) for reward in rewards.values() for item in reward["items"]} - known)


def plain(name):
    """The grades' pictures by their number, 0 to 5, and step."""
    if name in ("등급없음_cn@zz", "큰리버스트랙"): return "none" if name[0] == "등" else "reverse"
    found = re.fullmatch(r"(\D+)등급(?:_0(\d))?", name)
    return f"big{CLASSES.index(found[1])}{found[2] or ''}" if found else None


def make(out):
    from webui_garage import frame
    garage = out / "garage"
    folder = garage / "tier"
    for old in (folder, PHONE):
        if old.exists(): shutil.rmtree(old)
        old.mkdir(parents=True)
    windows = json.loads((ART / "windows.json").read_text("utf-8"))
    if windows["missing"]: raise SystemExit(f"not found: {windows['missing']}")
    known = json.loads((garage / "garage.json").read_text("utf-8"))["frames"]
    for file in ART.glob("t-*.png"):
        name = re.sub(r"~([0-9a-f]+)", lambda code: chr(int(code[1], 16)), file.stem[2:])
        if name.startswith("frame-"):
            if not (garage / f"{name}.png").exists(): shutil.copy(file, garage / f"{name}.png")
            continue
        grade = plain(name)
        shutil.copy(file, folder / f"{grade or file.stem[2:]}.png")
        if grade and grade != "reverse" or re.fullmatch(r"grade_\d|goods_\d+_\d+", name): shutil.copy(file, PHONE / f"{grade or name}.png")
    def spelled(tree):
        def file(name): return name and "tier/" + re.sub(r"[^\w@-]", lambda letter: f"~{ord(letter[0]):x}", name, flags=re.ASCII)
        if tree.get("picture"): tree["picture"] = file(tree["picture"])
        if tree.get("series"): tree["series"] = [file(name) for name in tree["series"]]
        for part in tree.get("parts", []): spelled(part)
        return tree
    for file in ART.glob("ui-*.png"): shutil.copy(file, out / "ui" / file.name[3:])
    for file in ART.glob("death-*.png"): shutil.copy(file, folder / file.name)
    from webui_garage import GAME
    shutil.copy(GAME.parent / "mirror/ui/multiplayer/brave-mode.png", folder)
    # The phone draws the windows of the rotation itself: the words, and a picture for each game.
    words = windows["trees"]["rotation"]["strings"]
    (PHONE / "rotation.json").write_text(json.dumps({key: text for key, text in words.items() if re.match("gameType_.*_modeDesc|mission", key)}, ensure_ascii=False, separators=(",", ":")), "utf-8")
    for mode in json.loads((GAME / "src/multiplayer/rotation.json").read_text("utf-8"))["modes"]:
        guide = ART / ("t-" + re.sub(r"[^\w@-]", lambda letter: f"~{ord(letter[0]):x}", "modeThumb_" + mode["guide"], flags=re.ASCII) + ".png")
        if guide.exists(): shutil.copy(guide, PHONE / f"mode_{mode['gameplay']}.png")
    frames = {name: [frame(state) for state in states] for name, states in windows["frames"].items() if name not in known}
    (folder / "tier.json").write_text(json.dumps({"trees": {name: spelled(tree) for name, tree in windows["trees"].items()}, "frames": frames}, ensure_ascii=False, separators=(",", ":")), "utf-8")
    for place in (folder, PHONE): print(f"{place.name}: {len(list(place.glob('*.png')))} pictures, {sum(file.stat().st_size for file in place.iterdir()) / 1e6:.2f} MB")


if __name__ == "__main__": art() if sys.argv[1:] == ["art"] else make(HERE / "Unity/DesktopOnly/webui")
