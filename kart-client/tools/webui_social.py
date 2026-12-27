"""奖励箱, 车手信息, 聊天, 好友 and 俱乐部: their windows in the desktop interface, Unity/DesktopOnly/webui/social, called by tools/webui.py; and what both
interfaces show of them, included in the update: social.json (sentences, faces, the order of characters in names) and clubs.pak (the signs of the clubs, the faces). Source: .work/social-art
(tools/social.py). Alone: python3 tools/webui_social.py"""
import json, shutil, struct, subprocess
from pathlib import Path
from export import OUT as GAME
from webui_garage import frame, spelled

WORK, DESKTOP = Path(__file__).resolve().parent.parent / ".work", Path(__file__).resolve().parent.parent / "Unity" / "DesktopOnly" / "webui"

def parts(node):
    yield node
    for part in node.get("parts", []): yield from parts(part)

def find(tree, name): return next(node for node in parts(tree) if node.get("name") == name)

def hide(tree, names):
    for node in parts(tree):
        if node.get("name") in names: node["hidden"] = True

def adapt(trees):
    """What the web client changes in the original's windows before it lays them out."""
    hide(trees["rider"], "joinRoom inviteRoom inviteCouple coupleInfo itemTier speedTier careerInfo versusModeInfo userInfo2 userRankInfo editIntroBtn introEdit rp pr".split())
    find(trees["rider"], "userInfo1Right")["parts"] = []
    next(node for node in parts(trees["rider"]) if node["kind"] == "CaptionWindow")["text"] = "车手信息"
    find(trees["rewardBox"], "giftDesc")["at"][3] = 216
    chat = trees["chat"]
    hide(chat, ["title", "mainview", "emoticon"])
    find(chat, "guildChatHistory")["at"][2] = 400
    find(chat, "input")["at"][2] = 340
    for name, x, wide in ("tabAll", 18, 84), ("tabClub", 106, 96): find(chat, "caption")["parts"].append({"kind": "Window", "name": name, "at": [1150 + x, 559, wide, 20]})
    hide(trees["messenger"], ["mainview", "tooltip", "addFriend2Chat"])
    for name in "clubMain", "clubList", "clubCreate", "clubHouse":
        find(trees[name], "backGround").setdefault("parts", []).append({"kind": "ImageButton", "name": "clubClose", "at": [1556, 14, 30, 30], "series": [f"kick_{state}" for state in range(1, 5)]})
    # The bar of the club's base has the name of a tab: the web client writes "我的俱乐部" over it, too.
    next(node for node in parts(trees["clubHouse"]) if node["kind"] == "Window" and node.get("name") == "myClub")["name"] = "clubBar"
    for i in range(9): find(trees["clubCreate"], f"clubMarkSlot_{i}")["at"] = [40 + i % 5 * 196, 206 + i // 5 * 196, 180, 180]

def windows(art, out):
    shutil.rmtree(out / "social", ignore_errors=True)
    (out / "social").mkdir(parents=True)
    for file in art.glob("w-*.png"): shutil.copy(file, out / "social" / file.name[2:])
    found = json.loads((art / "windows.json").read_text("utf-8"))
    adapt(found["trees"])
    (out / "social/social.json").write_text(json.dumps({"trees": {name: spelled(tree) for name, tree in found["trees"].items()}, "frames": {name: [frame(state) for state in states] for name, states in found["frames"].items()}, "words": {}}, ensure_ascii=False, separators=(",", ":")))

WORDS = {
    "messenger": "chatAlertGuide1 chatAlertGuide2 chatAlertGuide3 chatAlertGuide4 refuseConfirm bulkDeleteConfirm receiveFriendRequestStr autoRefuseStr autoDeleteStr acceptFriendStr refuseFriendStr sendFriendRequestStr",
    "rewardBox": "helpMessage", "rider": "defaultIntro licenseWarning1",
}

def order():
    """Signs, digits and the Chinese characters by their sound, as the web client sorts names (localeCompare); Unity's player knows no such order."""
    return subprocess.run(["node", "-e", """const all = [];
        for (const [from, to] of [[0x20, 0x40], [0x5b, 0x60], [0x7b, 0x7e], [0xa1, 0xbf], [0x2010, 0x2027], [0x2190, 0x21ff], [0x2460, 0x27bf], [0x3001, 0x303f], [0x4e00, 0x9fff]])
          for (let i = from; i <= to; i++) all.push(String.fromCharCode(i));
        process.stdout.write(all.filter(one => !/\\p{L}/u.test(one) || one >= "\u4e00").sort(new Intl.Collator("zh-Hans-CN").compare).join(""))"""], check=True, capture_output=True, text=True).stdout

def common(art, game):
    trees, faces = json.loads((art / "windows.json").read_text("utf-8"))["trees"], json.loads((art / "faces.json").read_text("utf-8"))
    game.mkdir(parents=True, exist_ok=True)
    about = {"words": {key: trees[tree]["strings"][key].strip() for tree, keys in WORDS.items() for key in keys.split()}, "faces": [{key: face[key] for key in ("text", "x", "y")} for face in faces["list"]], "cell": list(faces["cell"].values()) if isinstance(faces["cell"], dict) else faces["cell"], "sheet": [faces["width"], faces["height"]], "order": order()}
    (game / "social.json").write_text(json.dumps(about, ensure_ascii=False, separators=(",", ":")))
    index, data = {}, bytearray()
    for file in sorted([*art.glob("k-mark_*.png"), *art.glob("k-frame_*.png"), art / "faces.png"]):
        body = file.read_bytes()
        index[file.stem.removeprefix("k-").replace("_s", "|").replace("_", "-").replace("|", "_s")] = [len(data), len(body)]
        data += body
    text = json.dumps(index, separators=(",", ":")).encode()
    (game / "clubs.pak").write_bytes(struct.pack("<I", len(text)) + text + data)
    print(f"{len(index)} signs, {len(data) / 1e6:.1f} MB, {len(about['faces'])} faces")

def make(art, out, game=GAME):
    windows(art, out)
    common(art, game)

if __name__ == "__main__": make(WORK / "social-art", DESKTOP)
