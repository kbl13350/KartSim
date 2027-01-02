"""指法标准: the one 指法 JSON every tool of this repository reads and writes (FINGERING_STANDARD.md at the repository root).

The same rules as webclone/live/live-trajectory.ts (the page and the Node tools), the game's AI 榜 parser
(client/src/timeattack/ai-input-file.ts) and its server (server-go/internal/data/airuns/input.go); the shared cases in
webclone/live/fingering-cases.json keep the copies in step.

  python webclone/rl/fingering.py check 文件.json            is it a standard file? would the AI 榜 take it?
  python webclone/rl/fingering.py upgrade 旧指法.json         an export older than the standard, as a standard file
  python webclone/rl/fingering.py core 指法.json              only what the AI 榜 reads (a much smaller file)
  python webclone/rl/fingering.py taps 指法.json              put the dual-booster taps into a file recorded with 自动双喷
The last three write next to the input (-标准.json / -精简.json / -AI榜.json) or to --output, and never overwrite a file.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

FORMAT = "kart-ai-live-trajectory-v1"
TICK_MS = 16  # the tick length every export so far has been written in
# The tick lengths a standard file may be written in. A file is driven at its own: the same key events drive
# differently at another tick length (FINGERING_STANDARD.md, 帧长), so a file is never re-timed.
TICKS_MS = (16, 8)
MAX_MS = 600_000  # the longest race a standard file may hold: ten minutes
ACTIONS = (0, 1, 2, 3, 4, 5, 6, 8, 11)  # the game's DrivingAction ids a standard file may carry
MAX_TICKS = MAX_MS // TICK_MS  # ten minutes of 16 ms ticks
MAX_EDGES = 64  # per tick
MAX_BYTES = 8 * 1024 * 1024  # what the AI 榜 accepts
RESOURCE = "p3553"
KEYS = ("up", "down", "left", "right", "drift", "boost", "exceed")
# The order one tick's key changes are dispatched in when only held states are known (KartEnv KEY_ORDER, the page's KEYS).
EDGE_ORDER = (("up", 2), ("down", 3), ("left", 0), ("right", 1), ("drift", 4), ("boost", 5), ("exceed", 8))
EDGE_KEY = {action: key for key, action in EDGE_ORDER}
TRACK = re.compile(r"[A-Za-z0-9_]{1,64}")
VIRTUAL = re.compile(r"([A-Za-z0-9][A-Za-z0-9_-]*)-vw-([A-Za-z0-9_-]{1,32})")  # rl/virtual_walls.py: a base track plus air walls
# Tools of this project whose exports, before race.dualBoostAuto was written, came from a kart that arms its dual
# booster (双喷) by itself: the game's 自动双重加速 setting, on by default and in the training environment.
AUTO_DUAL_BOOST_SOURCES = ("training-model", "web-live", "converted-key-edges")
AUTO_DUAL_BOOST_TEXT = ("这份指法是开着“自动双喷”跑出来的，游戏的 AI 榜会关掉自动双喷，上榜后少了这些双喷会走偏、撞墙。"
                        "先把双喷补成按键（训练面板“KSV 录像 → 指法”里选这份文件再下载，或重新从任务卡导出）")


def _integer(value, low, high):
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def physics_version(data: dict) -> int:
    """Unversioned recordings use the original KartSim math. Reject unknown versions, including booleans."""
    version = data.get("physicsVersion", 1)
    if isinstance(version, bool) or version not in (1, 2):
        raise ValueError("physicsVersion 应为 1 或 2")
    return int(version)


def tick_ms(data) -> int:
    """A file's tick length; 16 ms when the file names none of the standard's."""
    timing = data.get("timing") if isinstance(data, dict) else None
    value = timing.get("tickMs") if isinstance(timing, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value in TICKS_MS else TICK_MS


def max_ticks(tick: int) -> int:
    """How many ticks ten minutes are at a tick length (37,500 at 16 ms, 75,000 at 8 ms)."""
    return MAX_MS // tick


def is_fingering(data) -> bool:
    """A 指法 JSON of any age: the standard, or an export older than it."""
    return isinstance(data, dict) and data.get("format") == FORMAT and isinstance(data.get("ticks"), list) and len(data["ticks"]) > 0


def standard_problems(data) -> list[str]:
    """Why a file is not a 指法标准 file; an empty list means every tool here and the game's AI 榜 parser accept it."""
    if not isinstance(data, dict):
        return ["文件不是 JSON 对象"]
    problems = []
    if data.get("format") != FORMAT:
        problems.append(f"format 应为 {FORMAT}")
    timing = data.get("timing")
    try:
        physics_version(data)
    except ValueError as error:
        problems.append(str(error))
    declared = timing.get("tickMs") if isinstance(timing, dict) else None
    if not isinstance(declared, int) or isinstance(declared, bool) or declared not in TICKS_MS:
        problems.append("timing.tickMs 应为 " + " 或 ".join(str(value) for value in TICKS_MS))
    # A file with another tick length is read as 16 ms ticks for the rest of the check; it is not a standard file either way.
    tick_length = tick_ms(data)
    limit = max_ticks(tick_length)
    race = data.get("race") if isinstance(data.get("race"), dict) else {}
    conversion = data.get("conversion")
    source = conversion.get("sourceConfiguration") if isinstance(conversion, dict) else None
    track = race.get("trackId")
    track_ok = isinstance(track, str) and TRACK.fullmatch(track) is not None
    kart = race.get("kart").get("itemId") if isinstance(race.get("kart"), dict) else None
    if not track_ok:
        problems.append("race.trackId 应为游戏的赛道编号（字母、数字、下划线，最多 64 个字符）")
    if not _integer(kart, 0, 65535):
        problems.append("race.kart.itemId 应为 0–65535 的车型编号")
    if not _integer(race.get("laps"), 1, 9):
        problems.append("race.laps 应为 1–9")
    if not isinstance(source, dict):
        problems.append("缺少 conversion.sourceConfiguration（赛道、车型、服务器、速度、资源版本、个人/组队氮气、起步位）")
    else:
        if not isinstance(source.get("track"), str) or not track_ok or source["track"].lower() != track.lower():
            problems.append("conversion.sourceConfiguration.track 与 race.trackId 不一致")
        if not _integer(source.get("kart"), 0, 65535) or source.get("kart") != kart:
            problems.append("conversion.sourceConfiguration.kart 与 race.kart.itemId 不一致")
        if not isinstance(source.get("region"), str) or not source["region"]:
            problems.append("conversion.sourceConfiguration.region 应写明服务器规则（如 国服）")
        if not isinstance(source.get("resourceVersion"), str) or not source["resourceVersion"]:
            problems.append("conversion.sourceConfiguration.resourceVersion 应写明资源版本（如 p3553）")
        if not _integer(source.get("speed"), 0, 9):
            problems.append("conversion.sourceConfiguration.speed 应为 0–9 的速度编号")
        if not isinstance(source.get("personalNitro"), bool):
            problems.append("conversion.sourceConfiguration.personalNitro 应为 true（个人）或 false（组队）")
        if not _integer(source.get("startSlot"), 0, 8):
            problems.append("conversion.sourceConfiguration.startSlot 应为 0–8 的起步位")
    ticks = data.get("ticks")
    if not isinstance(ticks, list) or not 1 <= len(ticks) <= limit:
        return [*problems, f"ticks 应有 1–{limit} 拍（最多 10 分钟）"]
    for index, tick in enumerate(ticks):
        if not isinstance(tick, dict) or not _integer(tick.get("tick"), index, index) or not _integer(tick.get("timeMs"), index * tick_length, index * tick_length):
            return [*problems, f"第 {index + 1} 拍的 tick / timeMs 不连续"]
        edges = tick.get("edges")
        if not isinstance(edges, list):
            return [*problems, f"第 {index + 1} 拍缺少按键事件 edges（没有事件时写空数组）"]
        if len(edges) > MAX_EDGES:
            return [*problems, f"第 {index + 1} 拍的按键事件超过 {MAX_EDGES} 个"]
        for edge in edges:
            if not isinstance(edge, dict) or isinstance(edge.get("action"), bool) or edge.get("action") not in ACTIONS \
                    or not isinstance(edge.get("action"), int) or not isinstance(edge.get("down"), bool):
                return [*problems, f"第 {index + 1} 拍包含标准以外的按键事件"]
    return problems


def dual_boost_auto(data) -> bool:
    """Whether a file's keys count on the kart arming its dual booster by itself (FINGERING_STANDARD.md, 双喷).

    race.dualBoostAuto says so; a file without it is read by where it came from. False is the standard's own rule, the
    AI 榜's: the dual booster fires only when the file taps the booster key for it."""
    race = data.get("race") if isinstance(data, dict) else None
    flag = race.get("dualBoostAuto") if isinstance(race, dict) else None
    if isinstance(flag, bool):
        return flag
    source = data.get("source") if isinstance(data, dict) else None
    return isinstance(source, str) and source in AUTO_DUAL_BOOST_SOURCES


def ranking_problems(data, size: int | None = None) -> list[str]:
    """What keeps a file off the game's AI 榜 as it is today: a standard file for a 国服 p3553 race, at most 8 MiB."""
    problems = standard_problems(data)
    if problems:
        return problems
    source = data["conversion"]["sourceConfiguration"]
    if source["region"] != "国服":
        problems.append(f"AI 榜目前只收国服规则的指法（这份是 {source['region']}）")
    if source["resourceVersion"] != RESOURCE:
        problems.append(f"AI 榜目前只收 {RESOURCE} 资源版本的指法")
    if size is not None and size > MAX_BYTES:
        problems.append("文件超过 AI 榜的 8 MB 上限：用“精简”只保留按键事件后再上传")
    return problems


def caveats(data) -> list[str]:
    """Why the game may drive these keys differently than the run that wrote them, as far as the file says."""
    race = data.get("race") if isinstance(data, dict) and isinstance(data.get("race"), dict) else {}
    notes = []
    if dual_boost_auto(data):
        notes.append("这份指法是开着“自动双喷”跑出来的，AI 榜会关掉自动双喷：直接上传会少掉这些双喷，走偏、撞墙，要先把双喷补成按键")
    if isinstance(race.get("build"), str) and race["build"]:
        notes.append(f"这份指法是改装后的车辆跑出来的（改装码 {race['build']}），AI 榜只用原厂车，上榜后走线和成绩会不同")
    if isinstance(race.get("trainingMap"), str) and race["trainingMap"]:
        notes.append(f"这份指法在带空气墙的训练图 {race['trainingMap']} 上跑出，游戏里没有这些墙")
    return notes


def _held(tick, index):
    keys = tick.get("keys")
    if not isinstance(keys, dict) or any(not isinstance(keys.get(key), bool) for key in KEYS):
        raise ValueError(f"第 {index + 1} 拍既没有按键事件 edges，也没有完整的按住状态 keys，无法升级。")
    return {key: keys[key] for key in KEYS}


def upgrade(data) -> dict:
    """An export older than the standard as a standard file; a standard file comes back as it is.

    The key events are worked out from the held keys, in the order the page dispatched them, and the race goes into
    conversion.sourceConfiguration. A virtual training map becomes its base track, which is the one the game has.
    Everything else in the file stays."""
    if not is_fingering(data):
        raise ValueError(f"不是指法 JSON（{FORMAT}）。")
    if not standard_problems(data):
        return data
    race = data.get("race")
    if not isinstance(race, dict) or not isinstance(race.get("kart"), dict):
        raise ValueError("指法缺少比赛信息（race），无法升级。")
    result = dict(data, physicsVersion=physics_version(data))
    race = dict(race)
    virtual = VIRTUAL.fullmatch(str(race.get("trackId", "")))
    if virtual:
        race.setdefault("trainingMap", race["trackId"])
        race["trackId"] = virtual[1]
    result["race"] = race
    ticks = data["ticks"]
    if any(not isinstance(tick, dict) for tick in ticks):
        raise ValueError("指法的逐拍记录无效，无法升级。")
    if not all(isinstance(tick.get("edges"), list) for tick in ticks):
        before, upgraded = dict.fromkeys(KEYS, False), []
        for index, tick in enumerate(ticks):
            held = _held(tick, index)
            edges = [{"action": action, "down": held[key]} for key, action in EDGE_ORDER if held[key] != before[key]]
            upgraded.append({**tick, "edges": edges})
            before = held
        result["ticks"] = upgraded
    conversion = dict(data["conversion"]) if isinstance(data.get("conversion"), dict) else {}
    if not isinstance(conversion.get("sourceConfiguration"), dict):
        speed = race.get("speed")
        conversion["sourceConfiguration"] = {
            "track": race.get("trackId"), "kart": race["kart"].get("itemId"),
            "region": race.get("speedVersion") if isinstance(race.get("speedVersion"), str) and race.get("speedVersion") else "国服",
            "speed": speed if _integer(speed, 0, 9) else 7, "resourceVersion": RESOURCE,
            "personalNitro": not (race.get("booster") == 1 or race.get("mode") == "组队"), "startSlot": 0}
    elif virtual:
        conversion["sourceConfiguration"] = {**conversion["sourceConfiguration"], "track": race["trackId"]}
    result["conversion"] = conversion
    left = standard_problems(result)
    if left:
        raise ValueError("这份指法无法升级为标准格式：" + "；".join(left))
    return result


def core(data) -> dict:
    """The standard core of a file, without the diagnostic extensions: what the game's AI 榜 reads, and nothing else.

    The core cannot say that its keys count on the automatic dual booster, and the AI 榜 would drive such keys
    differently, so a file that does is refused until the taps are in it (fingering_sim.dual_boost_taps)."""
    if dual_boost_auto(data):
        raise ValueError(AUTO_DUAL_BOOST_TEXT)
    data = upgrade(data)
    source = data["conversion"]["sourceConfiguration"]
    # Preserve omission in a legacy core: slimming a minimal file must not grow it.
    version = {"physicsVersion": physics_version(data)} if "physicsVersion" in data else {}
    return {"format": FORMAT, **version, "timing": {"tickMs": tick_ms(data)},
            "conversion": {"sourceConfiguration": {key: source[key] for key in
                                                   ("track", "kart", "region", "speed", "resourceVersion", "personalNitro", "startSlot")}},
            "race": {"trackId": data["race"]["trackId"], "kart": {"itemId": data["race"]["kart"]["itemId"]}, "laps": data["race"]["laps"]},
            "ticks": [{"tick": tick["tick"], "timeMs": tick["timeMs"],
                       "edges": [{"action": edge["action"], "down": edge["down"]} for edge in tick["edges"]]} for tick in data["ticks"]]}


def describe(data, size: int | None = None) -> dict:
    """What the panel and the command line say about a file."""
    if not is_fingering(data):
        return {"fingering": False, "standard": False, "ranked": False, "problems": [f"不是指法 JSON（{FORMAT}）"], "ranking": [],
                "dualBoostAuto": False, "caveats": []}
    problems = standard_problems(data)
    ranking = [] if problems else ranking_problems(data, size)
    race = data.get("race") if isinstance(data.get("race"), dict) else {}
    ticks = data["ticks"]
    events = sum(len(tick.get("edges") or ()) for tick in ticks if isinstance(tick, dict))
    upgradable = not problems
    if problems:
        try:
            upgrade(data)
            upgradable = True
        except (ValueError, TypeError, KeyError):
            upgradable = False
    return {"fingering": True, "standard": not problems, "ranked": not problems and not ranking, "problems": problems,
            "ranking": ranking, "upgradable": upgradable, "track": race.get("trackId"),
            "kart": race.get("kart", {}).get("itemId") if isinstance(race.get("kart"), dict) else None,
            "physicsVersion": data.get("physicsVersion", 1),
            "laps": race.get("laps"), "ticks": len(ticks), "tickMs": tick_ms(data), "seconds": len(ticks) * tick_ms(data) / 1000,
            "events": events,
            "source": data.get("source"), "dualBoostAuto": dual_boost_auto(data), "caveats": caveats(data)}


def encode(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("check", "upgrade", "core", "taps"))
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    raw = args.input.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        raise SystemExit("文件不是有效的 UTF-8 JSON。") from None
    if args.command == "check":
        report = describe(data, len(raw))
        if not report["fingering"]:
            raise SystemExit(report["problems"][0])
        print(f"{report['track']} · 车型 {report['kart']} · {report['laps']} 圈 · {report['ticks']} 拍（每拍 {report['tickMs']} 毫秒，{report['seconds']:.2f} 秒）· {report['events']} 个按键事件")
        if report["standard"]:
            print("符合指法标准。")
            if not report["ranked"]:
                print("AI 榜目前不收：" + "；".join(report["ranking"]))
            elif report["dualBoostAuto"]:
                print("AI 榜会收下这份文件，但跑出来和这里不一样（见下）。补上双喷按键：python webclone/rl/fingering.py taps <文件>")
            else:
                print("可以直接上传游戏的 AI 榜。")
            for note in report["caveats"]:
                print("注意：" + note + "。")
            return 0
        print("不符合指法标准：" + "；".join(report["problems"]))
        if not report["upgradable"]:
            print("这份文件缺的内容补不出来，不能自动升级。")
        elif report["dualBoostAuto"]:
            print("这是标准之前导出的旧指法，并且是开着自动双喷跑出来的。升级并补上双喷按键：python webclone/rl/fingering.py taps <文件>")
        else:
            print("这是标准之前导出的旧指法，可以升级：python webclone/rl/fingering.py upgrade <文件>")
        return 1
    try:
        if args.command == "taps":
            import fingering_sim  # the only command that drives the kart: it needs the installed game client
            result, summary = fingering_sim.dual_boost_taps(data)
            print(fingering_sim.taps_text(summary))
        else:
            result = upgrade(data) if args.command == "upgrade" else core(data)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    if args.command == "upgrade" and dual_boost_auto(result):
        print("注意：" + caveats(result)[0] + "。")
    suffix = {"upgrade": "-标准.json", "core": "-精简.json", "taps": "-AI榜.json"}[args.command]
    output = (args.output or args.input.with_name(args.input.stem + suffix)).resolve()
    if output == args.input.resolve() or output.exists():
        raise SystemExit(f"输出已存在或与输入相同，请用 --output 另选位置（不覆盖文件）：{output}")
    with output.open("xb") as stream:
        stream.write(encode(result))
    print(f"已写出：{output}")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    raise SystemExit(main())
