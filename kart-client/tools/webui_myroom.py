"""The windows of the player's room (小屋) in the desktop interface, Unity/DesktopOnly/webui/myroom, called by tools/webui.py; and what both interfaces know of the
rooms, included in the update: myroom.json and signs.pak (careers, emblems, gloves). Source: .work/myroom-art and Content/rooms (tools/myroom.py).
Alone: python3 tools/webui_myroom.py"""
import hashlib, json, re, shutil, struct
from pathlib import Path
from export import CONTENT, OUT as GAME
from webui_garage import frame, small, spelled
from PIL import Image

WORK, DESKTOP = Path(__file__).resolve().parent.parent / ".work", Path(__file__).resolve().parent.parent / "Unity" / "DesktopOnly" / "webui"

def entry(file):
    data = file.read_bytes()
    return {"bytes": len(data), "hash": hashlib.sha256(data).hexdigest()[:32]}

def song(path): return "-".join(re.fullmatch(r"sound_/bgm/(.+)/([^/]+)\.ogg", path).groups()) if path else ""

def plain(node):
    if node.get("name") == "lblMsg": node["frame"] = None
    for part in node.get("parts", []): plain(part)

def windows(art, out):
    shutil.rmtree(out / "myroom", ignore_errors=True)
    (out / "myroom").mkdir(parents=True)
    for file in art.glob("w-*.png"): shutil.copy(file, out / "myroom" / file.name[2:])
    shutil.copy(art / "koinBox.png", out / "myroom")
    found = json.loads((art / "windows.json").read_text("utf-8"))
    # The web client writes what is told of a couple without the frame that its place has.
    for tree in "coupleAccept", "coupleBroken", "coupleRequest": plain(found["trees"][tree])
    (out / "myroom/myroom.json").write_text(json.dumps({"trees": {name: spelled(tree) for name, tree in found["trees"].items()}, "frames": {name: [frame(state) for state in states] for name, states in found["frames"].items()}, "words": found["words"]}, ensure_ascii=False, separators=(",", ":")))

def common(art, game):
    tables, places, strides = [json.loads((art / f"{name}.json").read_text("utf-8")) for name in ("tables", "places", "strides")]
    rooms = [{"title": room["title"], "standard": room["isDefault"], "song": song(room.get("song")), "kartScale": room.get("scaleUpOnKart", 1), "pack": entry(CONTENT / "rooms" / f"{room['id']}.kpk"), "walk": entry(CONTENT / "rooms" / f"walk-{room['id']}.kpk"), **places[str(room["id"])]} for room in tables["environments"]]
    about = {"rooms": rooms, "choices": [{"id": one["id"], "label": one["label"], "song": song(one["path"])} for one in tables["choices"]], "usual": song(tables["usual"]), "careers": tables["careers"], "emblems": tables["emblems"],
        "strides": strides["of"], "walk": entry(CONTENT / "rooms" / "walk.kpk")}
    # The expedition's window takes its words after those of the list of drivers, as on the web.
    found = json.loads((art / "windows.json").read_text("utf-8"))
    of = lambda tree: {key: text for key, text in found["trees"][tree]["strings"].items() if not re.search("[가-힣]", text)}
    about["words"] = {**{key: text for key, text in of("dictionary").items() if re.search("engineGrade|[rR]eward|newDictionaryItemZero", key)}, **of("expedition"), **of("crew"), **found["words"]}
    game.mkdir(parents=True, exist_ok=True)
    (game / "myroom.json").write_text(json.dumps(about, ensure_ascii=False, separators=(",", ":")))
    index, data = {}, bytearray()
    for file in sorted([*art.glob("e-*.png"), *art.glob("c-*.png"), *art.glob("g-*.png")]):
        small(Image.open(file).convert("RGBA")).save(art / "small.tmp", "PNG", optimize=True)
        body = min((art / "small.tmp").read_bytes(), file.read_bytes(), key=len) if file.name.startswith("c-") else file.read_bytes()
        index[file.stem] = [len(data), len(body)]
        data += body
    (art / "small.tmp").unlink()
    text = json.dumps(index, separators=(",", ":")).encode()
    (game / "signs.pak").write_bytes(struct.pack("<I", len(text)) + text + data)
    print(f"{len(rooms)} rooms, {len(index)} signs, {len(data) / 1e6:.1f} MB")

def make(art, out, usual, game=GAME):
    """`usual`: the number of the room that webui_home.py puts into the desktop interface; phones and visitors take it from the server."""
    shutil.copy(out / "room.kpk", CONTENT / "rooms" / f"{usual}.kpk")
    windows(art, out)
    common(art, game)

if __name__ == "__main__": make(WORK / "myroom-art", DESKTOP, json.loads((DESKTOP / "webui.json").read_text("utf-8"))["home"]["room"]["id"])
