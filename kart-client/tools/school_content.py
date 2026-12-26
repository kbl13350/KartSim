"""Exports 驾照考试, 故事模式 and 挑战赛 for the Unity client, both interfaces:

    python3 tools/school_content.py                   everything
    python3 tools/school_content.py lessons chapters  only these (lessons, chapters, scenes, cast, lines, windows, uniforms), or single chapters by their names

Writes into kart-client/Content/solo/:
    school.kpk             the lessons: words, pictures, recordings; the targets of every course that has some
    chapters.kpk           all chapters of the story: steps, missions, their cards and the pictures of the ready window
    story-<chapter>.kpk    one chapter: its map, scenes, backgrounds and recordings
    cast-<character>.kpk   the pictures of one figure of the scenes
    lines-<track>.kpk      the racing lines of the drivers on a track
    battle.kpk             the pictures of the teams of 挑战赛 for the phone, made with the windows
into kart-client/Content/riders/ the drivers that wear other clothes there (uniforms), and .work/school-art, the original's windows (tools/webui_school.py packs them). tools/export.py puts the packs into the catalogue.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys

from PIL import Image

import content
import web_export
from physics_scene import GAME, HERE, WORK
from solo_content import SOLO, write

DATA, ART = GAME.parent / "server-go" / "internal" / "data", WORK / "school-art"
#: Courses whose targets are shot at: the lessons' and the story's (license/license-item-targets.ts).
STORY_COURSES = ["tomb_S02", "fengshen_S01", "panda_S01", "fengshen_S03", "maple_S03", "china_R02_sn11", "moonhill_I01_sn08"]


def campaign():
    """挑战赛 as the server knows it: its teams, courses and levels."""
    return json.loads((DATA / "season" / "events.json").read_text("utf-8"))["campaign"]


def ask(query, last="done", timeout=300):
    """What the page answers: its files by name, and its facts."""
    files, facts = {}, {}
    def take(name, body):
        if name.startswith("file/"): files[name[5:]] = body
        elif name != "done" and body: facts[name] = json.loads(body)
    web_export.session("school.js", web_export.bundle("school.js"), query, last, take, timeout)
    for part, found in facts.items():
        if found.get("missing"): print(f"  {part}: not there: {found.pop('missing')}")
    return files, facts


def packed(files):
    """The files one after the other, and where each is."""
    blob, rows = bytearray(), []
    for name, body in files.items():
        rows.append({"name": name, "data": {"at": len(blob), "bytes": len(body)}})
        blob += body + b"\0" * (-len(body) % 4)
    return rows, bytes(blob)


def smaller(name, body):
    """Big pictures that hide what is behind them as JPEG."""
    if not name.endswith(".png") or len(body) < 60_000: return name, body
    picture = Image.open(io.BytesIO(body))
    if "A" in picture.mode and picture.getchannel("A").getextrema()[0] < 255 or "transparency" in picture.info: return name, body
    out = io.BytesIO()
    picture.convert("RGB").save(out, "JPEG", quality=93, subsampling=0)
    return name, min(body, out.getvalue(), key=len)


def lessons():
    table = json.loads((DATA / "license" / "license.json").read_text("utf-8"))
    steps = [step for licence in table["licenses"] for step in licence["steps"]]
    rows = [{"step": step["step"], "icon": step["icon"] if step["icon"].startswith("missionIcon") else None, "rival": step.get("rival", {}).get("ksv")} for step in steps]
    rows += [{"step": rows[0]["step"], "icon": icon} for icon in ("missionIcon_L3_6_timeattack", "missionIcon_L2_3_shadow")]
    files, facts = ask({"part": "lessons", "table": json.dumps(rows), "emblem": table["pro"]["emblemId"], "tracks": ",".join(sorted({step["track"] for step in steps if step["rule"] == "item"}) + STORY_COURSES)})
    listed, blob = packed(files)
    found = facts["lessons"]
    write("school", {"files": listed, "texts": [{"name": name, "text": text} for name, text in found["texts"].items()], "targets": found["dummies"]}, blob)


def lit(body, grey, by):
    """A picture as the browser's filters grayscale and brightness make it."""
    picture = Image.open(io.BytesIO(body)).convert("RGBA")
    red, green, blue, alpha = picture.split()
    if grey: red = green = blue = Image.merge("RGB", (red, green, blue)).convert("L", (0.2126, 0.7152, 0.0722, 0))
    out = io.BytesIO()
    Image.merge("RGBA", (*(one.point(lambda value: min(255, round(value * by))) for one in (red, green, blue)), alpha)).save(out, "PNG", optimize=True)
    return out.getvalue()


def chapters():
    files, facts = ask({"part": "chapters"})
    # A card with one picture gets that of the mouse and that of a locked one, as the web client paints them.
    for name in [name for name in files if re.fullmatch(r"card-.*-0\.png", name) and name[:-5] + "1.png" not in files]:
        files[name[:-5] + "1.png"], files[name[:-5] + "3.png"] = lit(files[name], False, 1.12), lit(files[name], True, 0.7)
    listed, blob = packed(files)
    rows = facts["chapters"]["chapters"]
    (WORK / "school-chapters.json").write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
    write("chapters", {"files": listed, "story": json.dumps(rows, ensure_ascii=False, separators=(",", ":"))}, blob)


def scenes(names=()):
    rows = json.loads((WORK / "school-chapters.json").read_text("utf-8"))
    kept = WORK / "school-figures.json"
    figures = json.loads(kept.read_text("utf-8")) if kept.exists() else {}
    for row in rows:
        name = row["name"]
        if names and name not in names or row["steps"] is None: continue
        files, facts = ask({"part": "chapter", "name": name})
        found = facts["chapter"]
        for who, pictures in found.pop("figures").items(): figures[who] = sorted({*figures.get(who, []), *pictures})
        listed, blob = packed(dict(smaller(*pair) for pair in files.items()))
        write(f"story-{name}", {"files": listed, "story": json.dumps(found, ensure_ascii=False, separators=(",", ":"))}, blob)
    kept.write_text(json.dumps(figures, ensure_ascii=False), "utf-8")


def cast():
    figures = json.loads((WORK / "school-figures.json").read_text("utf-8"))
    for who, pictures in sorted(figures.items()):
        files, _ = ask({"part": "cast", "list": "|".join(pictures)})
        listed, blob = packed(files)
        write("cast-" + re.sub(r"[^\w-]", lambda letter: f"~{ord(letter[0]):x}", who, flags=re.ASCII), {"files": listed}, blob)


def lines():
    files, count = {}, 0
    def take(name, body):
        nonlocal files, count
        kind, _, name = name.partition("/")
        if kind == "file": files[name.partition("|")[2]] = body
        elif kind == "track":
            listed, blob = packed(files)
            write(f"lines-{name}", {"files": listed}, blob)
            files, count = {}, count + 1
    web_export.session("school.js", web_export.bundle("school.js"), {"part": "lines"}, "done", take, 300)
    print(f"{count} tracks with lines")


def windows():
    if ART.exists(): shutil.rmtree(ART)
    ART.mkdir(parents=True)
    def take(name, body):
        kind, _, file = name.partition("/")
        if file: (ART / f"{file}.png").write_bytes(body)
        elif name != "done": (ART / f"{name}.json").write_bytes(body)
    web_export.session("school.js", web_export.bundle("school.js"), {"part": "windows", "teams": "|".join(team["name"] for team in campaign()["teams"])}, "done", take, 300)
    print("windows:", json.loads((ART / "windows.json").read_text("utf-8"))["missing"], len(list(ART.glob("*.png"))), "pictures")
    # What the phone shows of the teams.
    teams = [team["name"] for team in campaign()["teams"]]
    files = {f"{kind}-{name}.png": (ART / f"{file}@zz.png").read_bytes() for name in teams for kind, file in (("thumb", f"teams+{name}Thumb1"), ("vs", f"battle+{name}Vs"))}
    listed, blob = packed(files)
    write("battle", {"files": listed}, blob)


def uniforms():
    """The drivers in the clothes that only these races give them, each in the seat of his kart."""
    poses = {str(kart["itemId"]): kart.get("characterAniType") or 0 for kart in content.listing()["karts"]}
    wanted = set()
    def look(one):
        if isinstance(one, dict):
            if one.get("uniform") and one.get("character") and one.get("kart"): wanted.add(f"uniform-{one['uniform']}-{one['character']}-{poses.get(str(one['kart']), 0)}")
            for part in one.values(): look(part)
        elif isinstance(one, list):
            for part in one: look(part)
    look(json.loads((WORK / "school-chapters.json").read_text("utf-8")))
    look(campaign())
    subprocess.run([sys.executable, str(HERE / "content.py"), "riders", *sorted(wanted)], check=True)


PARTS = {"lessons": lessons, "chapters": chapters, "scenes": scenes, "cast": cast, "lines": lines, "windows": windows, "uniforms": uniforms}

if __name__ == "__main__":
    asked = sys.argv[1:] or [*PARTS]
    for part in asked:
        if part in PARTS: PARTS[part]()
    single = [name for name in asked if re.match("chapter", name) and name not in PARTS]
    if single: scenes(single)
