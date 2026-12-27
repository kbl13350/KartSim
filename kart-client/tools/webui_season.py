"""跑跑通行证, 繁荣兑换所, 合成, 签到任务, 回归任务, 在线有礼, 天降财神, 像素娃娃机 and 任务: their windows in the desktop interface, Unity/DesktopOnly/webui/events, called by
tools/webui.py; and what both interfaces take from them, included in the update: season.json (sentences) and season.pak (pictures). Source: .work/season-art
(tools/season.py). Alone: python3 tools/webui_season.py"""
import io, json, re, shutil, struct
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from export import OUT as GAME
from webui_garage import frame, spelled
from webui_social import DESKTOP, WORK, parts

# Controls without a name that the web client knows by the string they show: how it begins, and a name for them.
KNOWN = {"online": {"累计在线活动": "eventTitle", "- 根据总累计在线时间": "eventInfo"}}
# Films: how many pictures of them move; the others stand still from then on. What is not named here goes round.
ENDS = {"up": 28, "paper": 18}
# The sentences for the phone.
WORDS = {
    "pixelIntro": "blockInfo myBlockKoin", "exchange": "topGuideTxt_3 topGuideTxt_4 topGuideTxt_5 topGuideTxt_6", "attend": "attendCount firstDayNotice lastDayQuestNotice getAttendReward",
    "quests": "missionTextDefault missionTextDistance CloseDaily kPrevQuestComplete questEnableAll clubQuestNotOpen", "passMain": "disableType5_1 disableType5_2 disableType5_3",
}

# The pictures for the phone: how they are called there, and what part of them it takes. "of:" is another folder of the desktop interface.
PICTURES = {
    "gacha": "newgacha_goodsicon_1", "gacha-2": "newgacha_goodsicon_2", "RP": "RP", **{f"stamp-{shop}": f"img_exchangeCoin_{shop}" for shop in (3, 4, 5, 6)}, **{f"lamp-{lamp}": f"garage:parts:partsTailLamp12_{lamp}" for lamp in (1, 2, 3)},
    "jackpot": "bg@cn", "jackpot-won": "bg_reward@cn", "attend": ("backGround_allUser@zz", (0, 0, 1076, 190)), "wish": "returnUser_info1", "promise": "returnUser_info2", "pass-special": "스페셜패스배너",
    "claw-intro": "popupStartbg@zz", "claw-end": "popupFnishbg@zz", "claw-ground": "블록캐치bg", "claw-ground-fever": "블록캐치bg_fever", "claw-machine": "선물기계", "claw-machine-fever": "선물기계_fever", "claw-rail": "rail", "claw-line": "크레인줄",
    "claw-start": "게임시작@zz", "claw-fever": "피버타임@zz", "claw": "daoCrane", **{f"claw-{i}": f"daoCatch_{name}" for i, name in enumerate(("fail", "bronze", "silver", "gold", "diamond"))},
    **{f"boss-{pose}": f"공장장_0{pose}" for pose in (1, 2, 3)}, **{f"box-{i}": name for i, name in enumerate(("꽝박스", "동박스", "은박스", "금박스", "다이아박스"))},
}

def badge(side=28, by=4):
    """The sign of a point of the pass, which the web client draws itself (quest-screen.ts)."""
    picture = Image.new("RGBA", (side * by, side * by))
    draw, middle = ImageDraw.Draw(picture), side * by / 2
    ring = lambda radius, **how: draw.ellipse([middle - radius * by, middle - radius * by, middle + radius * by, middle + radius * by], **how)
    ring(13.25, fill=(30, 40, 60, 255))
    ring(10.75, fill=(40, 110, 200, 255))
    ring(10.25, outline=(230, 238, 247, 255), width=round(1.5 * by))
    draw.text((middle, middle), "P", (255, 255, 255, 255), ImageFont.truetype(str(GAME.parent / "Unity" / "Assets" / "GameFont" / "Art" / "GameFont.otf"), 13 * by), anchor="mm", stroke_width=1)
    return picture

def phone(events, desktop, game):
    index, data = {}, bytearray()
    def add(name, body):
        index[name] = [len(data), len(body)]
        data.extend(body)
    def save(picture, kind="PNG", **how):
        picture.save(packed := io.BytesIO(), kind, **how)
        return packed.getvalue()
    add("pass-point", save(badge(by=6), optimize=True))
    for name, source in PICTURES.items():
        source, part = source if isinstance(source, tuple) else (source, None)
        folder, _, own = source.rpartition("garage:")
        file = (desktop / "garage" if _ else events) / f"{spelled({"picture": own})["picture"]}.png"
        picture = Image.open(file).convert("RGBA")
        if part: add(name, save(picture.crop(part), optimize=True))
        elif picture.width * picture.height > 200000 and picture.getchannel("A").getextrema()[0] == 255: add(name, save(picture.convert("RGB"), "JPEG", quality=92, subsampling=0))
        else: add(name, file.read_bytes())
    text = json.dumps(index, separators=(",", ":")).encode()
    (game / "season.pak").write_bytes(struct.pack("<I", len(text)) + text + data)
    print(f"season.pak: {len(index)} pictures, {len(data) / 1e6:.1f} MB")

def adapt(trees):
    for name, tree in trees.items():
        for node in parts(tree):
            if node.pop("closes", None): node["name"] = "captionClose"
            for begin, known in KNOWN.get(name, {}).items():
                if not node.get("name") and (node.get("text") or "").startswith(begin): node["name"] = known
            if name == "pixelResult" and node.get("picture") == "imgRewardBg_win": node["name"] = "won"

def make(art, out, game=GAME):
    out = out / "events"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    for file in art.glob("w-*.png"): shutil.copy(file, out / file.name[2:])
    films = json.loads((art / "films.json").read_text("utf-8"))
    for name, film in films.items():
        picture, wide, high = Image.open(art / f"film-{name}.png").convert("RGBA"), film["cell"][0] + 2, film["cell"][1] + 2
        film["loops"], film["frames"] = name not in ENDS, ENDS.get(name, film["frames"])
        columns = min(film["columns"], film["frames"])
        rows = -(-film["frames"] // columns)
        picture.crop((0, 0, columns * wide, rows * high)).save(out / f"film-{name}.png", optimize=True)
        assert columns == film["columns"] or film["frames"] <= film["columns"]
    (out / "films.json").write_text(json.dumps(films, separators=(",", ":")))
    found = json.loads((art / "windows.json").read_text("utf-8"))
    adapt(found["trees"])
    (out / "events.json").write_text(json.dumps({"trees": {name: spelled(tree) for name, tree in found["trees"].items()}, "frames": {name: [frame(state) for state in states] for name, states in found["frames"].items()}, "words": found["words"]}, ensure_ascii=False, separators=(",", ":")))
    badge().save(out / "pass-point.png", optimize=True)
    game.mkdir(parents=True, exist_ok=True)
    phone(out, out.parent, game)
    told = {f"{tree}.{key}": text.strip() for tree, keys in WORDS.items() for key in keys.split() if (text := found["trees"][tree]["strings"].get(key))}
    told |= {f"back.{key}": text.strip() for key, text in found["trees"]["back"]["strings"].items() if not re.search("[가-힣]", text)}
    (game / "season.json").write_text(json.dumps(told, ensure_ascii=False, separators=(",", ":")), "utf-8")
    missing = [f"{tree}.{key}" for tree, keys in WORDS.items() for key in keys.split() if f"{tree}.{key}" not in told]
    print(f"season: {len(list(out.glob('*.png')))} pictures, {sum(file.stat().st_size for file in out.iterdir()) / 1e6:.1f} MB, {len(told)} sentences for the phone" + (f", missing {missing}" if missing else ""))

if __name__ == "__main__": make(WORK / "season-art", DESKTOP)
