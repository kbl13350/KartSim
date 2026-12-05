"""A kart's garage build (改装) as one short code, shared by job names, files and the training environment.

  e1080h1080w1180b1080   部件：引擎 / 方向盘 / 车轮 / 加速器。X、V1 车写车库部件的数值，迅车写部件等级 1..30
  x3                     迅：超负荷类型 1..10
  paaa5                  1–9 代强化：速度 / 弯道 / 漂移 / 加速器，每项一位（0..9，a = 10）
  s153575                迅强化：三组（技能 1..9，点数 0..5），按技能排序
  c132393                改装魔方：三组（功能 1..9，等级 1..3），按功能排序

Segments come in this order and each is optional; the empty code is the stock kart and writes nothing anywhere,
so every existing job, file and model keeps its name. webclone/bench/kart-build.ts reads the same grammar and lets
the game's own garage code turn it into kart parameters; this module only checks, orders and describes a code.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

SLOTS = ("engine", "handle", "wheel", "booster")
SLOT_NAMES = {"engine": "引擎", "handle": "方向盘", "wheel": "车轮", "booster": "加速器"}
# No capturing groups: race_options embeds BODY in the patterns that read markers out of job and file names.
BODY = (r"(?:e\d{1,4})?(?:h\d{1,4})?(?:w\d{1,4})?(?:b\d{1,4})?(?:x\d{1,2})?"
        r"(?:p[0-9a]{4}|s(?:[1-9][0-5]){3})?(?:c(?:[1-9][1-3]){3})?")
_CODE = re.compile(r"(?:e(?P<engine>\d{1,4}))?(?:h(?P<handle>\d{1,4}))?(?:w(?P<wheel>\d{1,4}))?(?:b(?P<booster>\d{1,4}))?"
                   r"(?:x(?P<exceed>\d{1,2}))?(?:p(?P<points>[0-9a]{4})|s(?P<skills>(?:[1-9][0-5]){3}))?"
                   r"(?:c(?P<cube>(?:[1-9][1-3]){3}))?")
# In a name the code follows this prefix: village_R01-s1-k1587-kbe1080h1080c132393.
MARKER = "kb"
MARKER_PATTERN = MARKER + r"(?=[ehwbxpsc])" + BODY

CLASSIC_STATS = ("速度", "弯道", "漂移", "加速器")
CLASSIC_BUDGET = 35   # points of strengthening level 5 (the game's c20)
XUN_BUDGET = 15       # level * (level + 1) / 2 at level 5
# The game's ability table (library `Er`): what a cube function and a 迅 skill number mean.
CUBE_NAMES = {1: "最高速度", 2: "加速度", 3: "弯道加速度", 4: "组队加速器时间", 5: "个人加速器时间",
              6: "启动加速器时间", 7: "变形加速度", 8: "集气速度", 9: "漂移最佳化"}
SKILL_NAMES = {1: "普通行驶加速度", 2: "弯道加速", 3: "最高速度", 4: "加速时间", 5: "组队加速时间",
               6: "启动加速时间", 7: "变形加速度", 8: "漂移最佳化", 9: "集气速度"}
# X / V1 garage parts (the game's T20): value ranges per quality; V1 engines and wheels sit 100 higher.
PART_RANGES = ((810, 900, 10, 4), (910, 1000, 10, 3), (1005, 1050, 5, 2), (1053, 1080, 3, 1))
GRADE_NAMES = {1: "终极", 2: "稀有", 3: "高级", 4: "普通"}
# The garage offers no cube to the first four generations, which the game recognises by the kart's name.
_EARLY = re.compile(r"(?:^|[\s_-])(?:C1|E2|G3|R4)(?:$|[\s_-])", re.I)


def _pairs(text):
    return [(int(text[index]), int(text[index + 1])) for index in range(0, len(text), 2)]


def decode(code):
    """{"parts": {slot: number}, "exceed": n, "points": [4], "skills": [(id, points)], "cube": [(function, level)]}."""
    code = str(code or "").strip()
    match = _CODE.fullmatch(code)
    if not code or not match:
        raise ValueError(f"改装码无法识别：{code}")
    build = {"parts": {slot: int(match[slot]) for slot in SLOTS if match[slot] is not None}}
    if match["exceed"] is not None:
        build["exceed"] = int(match["exceed"])
    if match["points"]:
        build["points"] = [int(digit, 11) for digit in match["points"]]
    if match["skills"]:
        build["skills"] = _pairs(match["skills"])
    if match["cube"]:
        build["cube"] = _pairs(match["cube"])
    return build


def encode(build):
    """The canonical code of a decoded build: nothing that changes nothing, pairs in a fixed order."""
    parts = build.get("parts") or {}
    text = "".join(f"{slot[0]}{int(parts[slot])}" for slot in SLOTS if parts.get(slot) is not None)
    if build.get("exceed") is not None:
        text += f"x{int(build['exceed'])}"
    points = [int(value) for value in build.get("points") or ()]
    if any(points):
        text += "p" + "".join("0123456789a"[value] for value in points)
    skills = sorted((int(skill), int(value)) for skill, value in build.get("skills") or () if int(value) > 0)
    if skills:
        # A slot without points changes nothing: fill it with the lowest skills not otherwise chosen.
        spare = (skill for skill in range(1, 10) if skill not in {skill for skill, _ in skills})
        skills = sorted(skills + [(next(spare), 0) for _ in range(3 - len(skills))])
        text += "s" + "".join(f"{skill}{value}" for skill, value in skills)
    cube = sorted((int(function), int(level)) for function, level in build.get("cube") or ())
    if cube:
        text += "c" + "".join(f"{function}{level}" for function, level in cube)
    return text


def normalize(code):
    """Canonical code, "" for the stock kart. Raises ValueError for anything the grammar or the game rejects."""
    code = str(code or "").strip()
    if not code:
        return ""
    build = decode(code)
    for slot, value in build["parts"].items():
        if value < 1:
            raise ValueError(f"{SLOT_NAMES[slot]}的部件数值无效：{value}")
    if "exceed" in build and not 1 <= build["exceed"] <= 10:
        raise ValueError("超负荷类型必须在 1..10 内")
    points = build.get("points")
    if points and (len(points) != 4 or max(points) > 10 or sum(points) > CLASSIC_BUDGET):
        raise ValueError(f"强化点数每项 0..10，总共最多 {CLASSIC_BUDGET} 点")
    skills = build.get("skills")
    if skills:
        if len({skill for skill, _ in skills}) != 3:
            raise ValueError("迅强化的三个性能槽不能选同一个技能")
        if sum(value for _, value in skills) > XUN_BUDGET:
            raise ValueError(f"迅强化最多 {XUN_BUDGET} 点")
    cube = build.get("cube")
    if cube and len({function for function, _ in cube}) != 3:
        raise ValueError("改装魔方的三项功能不能重复")
    return encode(build)


def marker(code, separator="-"):
    code = normalize(code)
    return f"{separator}{MARKER}{code}" if code else ""


def from_marker(text):
    """The code inside a name marker, or "" when the text is not one."""
    text = str(text or "")
    if not re.fullmatch(MARKER_PATTERN, text):
        return ""
    try:
        return normalize(text[len(MARKER):])
    except ValueError:
        return ""


def part_values(family, slot):
    """Values the garage lists for an X or V1 slot, best last: {value: quality}."""
    shift = 100 if family == "v1" and slot in ("engine", "wheel") else 0
    return {value + shift: grade for low, high, step, grade in PART_RANGES for value in range(low, high + 1, step)}


def label(code):
    """The build in words, for a job card or a message: 引擎 1080 · 强化 10/10/10/5 · 魔方 最高速度3 …"""
    code = normalize(code)
    if not code:
        return "原装"
    build, text = decode(code), []
    text += [f"{SLOT_NAMES[slot]} {value}" for slot, value in build["parts"].items()]
    if "exceed" in build:
        text.append(f"超负荷 {build['exceed']}")
    if build.get("points"):
        text.append("强化 " + "/".join(str(value) for value in build["points"]))
    if build.get("skills"):
        text.append("强化 " + " ".join(f"{SKILL_NAMES[skill]}{value}" for skill, value in build["skills"] if value))
    if build.get("cube"):
        text.append("魔方 " + " ".join(f"{CUBE_NAMES[function]}{level}" for function, level in build["cube"]))
    return " · ".join(text)


def short(code):
    """A few characters for a crowded line: 部件×4 强化35 魔方."""
    code = normalize(code)
    if not code:
        return "原装"
    build, text = decode(code), []
    if build["parts"]:
        text.append(f"部件×{len(build['parts'])}")
    if "exceed" in build:
        text.append(f"超负荷{build['exceed']}")
    used = sum(build.get("points") or ()) + sum(value for _, value in build.get("skills") or ())
    if used:
        text.append(f"强化{used}")
    if build.get("cube"):
        text.append("魔方")
    return " ".join(text)


def capability(grade, name="", locks=None, exceed=0, defaults=None):
    """What the garage lets one kart change, from its engine generation (the game's x20, a20 and p20)."""
    grade = grade if isinstance(grade, int) and not isinstance(grade, bool) else None
    family = None if grade is None else "legacy" if 0 <= grade <= 6 else {7: "x", 8: "v1", 9: "xun"}.get(grade)
    locked = list(locks or ())[:4]
    return {
        # Parts of the first nine generations come from the item inventory, which the code does not carry.
        "parts": family if family in ("x", "v1", "xun") else None,
        "locks": [bool(value) for value in locked] if locked else [False] * 4,
        "defaults": dict(defaults or {}) if family == "xun" else {},
        "exceed": int(exceed or 0) if family == "xun" else 0,
        "progression": None if grade is None else "classic" if 0 <= grade <= 6 else "xun" if grade == 9 else None,
        "cube": grade == 9 or (grade is not None and 1 <= grade <= 8 and not _EARLY.search(name or "")),
    }


def check(code, able, kart=None):
    """Canonical code for a kart whose `capability` is `able`; ValueError names what this kart cannot take."""
    code = normalize(code)
    if not code:
        return ""
    if kart == 0 or not able:
        raise ValueError("练习车不能改装" if kart == 0 else "这辆车没有可核对的改装资料，不能带改装训练")
    build = decode(code)
    family = able.get("parts")
    for index, slot in enumerate(SLOTS):
        value = build["parts"].get(slot)
        if value is None:
            continue
        if not family:
            raise ValueError("这辆车不能在这里换部件（只有 X、V1、迅车型的部件已接入）")
        if able.get("locks", [False] * 4)[index]:
            raise ValueError(f"这辆车的{SLOT_NAMES[slot]}槽是锁定的，不能换")
        if family == "xun" and not 1 <= value <= 30:
            raise ValueError(f"迅{SLOT_NAMES[slot]}的等级必须在 1..30 内")
        if family in ("x", "v1") and value not in part_values(family, slot):
            raise ValueError(f"{SLOT_NAMES[slot]} {value} 不在这代车的部件目录里")
    if "exceed" in build and family != "xun":
        raise ValueError("只有迅车型能改超负荷类型")
    if build.get("points") and able.get("progression") != "classic":
        raise ValueError("这辆车没有 1–9 代的强化")
    if build.get("skills") and able.get("progression") != "xun":
        raise ValueError("只有迅车型有迅强化")
    if build.get("cube") and not able.get("cube"):
        raise ValueError("这辆车不能用改装魔方")
    return code


def ensure_catalog(client, bench):
    """Export kart-builds.json (bench/kart-builds.ts) next to the game client; redone when a source is newer.

    Returns the file, or None while the kart profiles it is made from do not exist yet. A packed training copy
    never calls this: the env server carries the game's rules itself.
    """
    client, bench = Path(client), Path(bench)
    output, profiles = client / "kart-builds.json", client / "kart-profiles.json"
    sources = [bench / "kart-build.ts", bench / "kart-builds.ts"]
    if not profiles.is_file() or not all(path.is_file() for path in sources):
        return output if output.is_file() else None
    if output.is_file() and output.stat().st_mtime >= max(path.stat().st_mtime for path in [*sources, profiles]):
        return output
    for path in sources:
        target = client / path.name
        if not target.exists() or target.read_bytes() != path.read_bytes():
            shutil.copyfile(path, target)
    for command in (["node", "esbuild-bench.mjs", "kart-builds.ts", "kart-builds.mjs"], ["node", "kart-builds.mjs"]):
        result = subprocess.run(command, cwd=client, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode != 0:
            raise RuntimeError(f"没能导出车型的改装资料：{(result.stderr or result.stdout)[-400:]}")
    return output


_CATALOG = {}


def catalog(client):
    """kart-builds.json as {"karts": {id: row}, "tables": {...}}, read again when the file changes; {} without it."""
    path = Path(client) / "kart-builds.json"
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return {}
    if _CATALOG.get("stamp") != (str(path), stamp):
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        _CATALOG.update(stamp=(str(path), stamp), data=data if isinstance(data, dict) and data.get("version") == 1 else {})
    return _CATALOG["data"]


def kart_capability(client, kart, grade=None, name=""):
    """What the garage lets kart `kart` change: the exported row, or the generation's rules without one."""
    if not kart:
        return None
    row = (catalog(client).get("karts") or {}).get(str(kart))
    if row is None:
        able = capability(grade, name) if catalog(client) == {} else None
    else:
        able = {"parts": row.get("parts"), "locks": [bool(value) for value in row.get("locks") or [0, 0, 0, 0]],
                "defaults": dict(zip(SLOTS, row.get("defaults") or ())), "exceed": int(row.get("exceed") or 0),
                "progression": row.get("progression"), "cube": bool(row.get("cube")) and not _EARLY.search(name or "")}
    if not able or not (able["parts"] or able["progression"] or able["cube"]):
        return None
    return able
