"""换一张图训练：从查图到出回放，一条命令一步。在 webclone\\rl 里运行。

  python newmap.py list [关键词]          能直接训练的图：编号、圈数、中文名（关键词可以是中文名或编号的一部分）
  python newmap.py check 图               这张图能不能练、几圈
  python newmap.py machines               训练机器，和它们现在在跑什么
  python newmap.py start 图 机器 [小时]    第一步：带“攒气奖励”训练（默认 1 小时）
  python newmap.py next 图 机器 [小时]     第二步：从这张图目前最好的模型接着练，去掉攒气奖励（默认 2 小时）；可以重复执行
  python newmap.py chain                  学习链：一键训练依次走的几段，每段的加分、扣分和练法
  python newmap.py stage 图 机器 段 [小时] [--dry-run]  单独派学习链里的一段（段写 base / pace / polish 或 1 / 2 / 3）；第一段从零开始，
                                          后面的段从这张图这辆车目前最快的模型接着练（默认 1 小时）；--dry-run 只打印会派什么
  python newmap.py drill 图 机器 段号 [小时] [--flying] [--entropy 值]  专项：--flying 带速起步；--entropy 加大探索（默认 0.01）
  python newmap.py custom 图 机器 [小时] [--from 任务[:last]] [--cross-track] [--tag 备注] [--queue] [--dry-run] [设置…]
                                          自己配：起点和设置自己定，没给的和上面两步一样（默认 1 小时）。
                                          --from 从这张图某个任务的模型起步，写 任务:last 用它最后的网络，只写任务名用它最好那场；不给就从零开始。
                                          --cross-track 跨赛道起步：--from 写的是别的赛道上练好的任务。继承它的驾驶操作（漂移、集气、加速），
                                          这张图的走线和成绩重新练；设置按第一步的标准给（带攒气奖励）。要同操作频率、同模式同速度。
                                          设置是下面 KNOBS、SWITCHES 里的项，例如 --wall-speed-penalty 2 --seed 3。
                                          --tag 写进任务名；--queue 机器在忙就排在后面；--dry-run 只打印会派什么，不真派
  python newmap.py status [图]            每个训练任务的最好成绩
  python newmap.py replay 图 [--job 任务[:last]]  把这张图目前最好的模型（或 --job 指定的那个任务的模型）跑一场，回放放进离线网页版（单人游戏 → 回放 → 联赛回放）
  python newmap.py probe 图              把最近一次第一步的最远诊断跑法放进联赛回放
  python newmap.py probe-delete 图       删除这张图的诊断回放
  python newmap.py game 图                把这张图最快的 AI 回放做成真游戏能认的文件（要先在游戏里自己跑完过这张图的计时赛）
  python newmap.py install 图             同上，并直接放进游戏的玩家资料文件夹（你自己的记录会先自动留底）
  python newmap.py restore 图             把游戏里这张图换回你自己的记录
  python newmap.py stop 任务名            停掉一个训练任务（模型保留）

图用编号（例如 village_R01），机器名见 machines。前提：这台电脑上派活主程序在运行（webclone\\farm 里 python farm.py serve）。
--repeat 控制操作频率：2=31.25Hz（默认，文件名不标记）；1/2/4/8/16/32/64 = 62.5/31.25/15.625/7.8125/3.90625/1.953125/0.9765625Hz。
--kart 车型编号；--kart-build 改装码（kart_build.py，例如 e1080h1080w1080b1080c132393）让这辆车带着车库改装训练。
改装会改变车辆物理，所以带改装的任务、模型、司机和回放与原装车分开存放；不写就是原装车，一切照旧。
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import frequency
import kart_build
import native_engine
import race_options
import virtual_walls

HERE = Path(__file__).resolve().parent
FARM = HERE.parent / "farm"
CLIENT = HERE.parent / "KartSim-src" / "client"
GHOSTS = HERE / "ghosts"
MAPS = HERE / "maps.json"
sys.path[:0] = [str(HERE), str(FARM)]
import farm  # noqa: E402
from model_import import imported_jobs

RACE = re.compile(r"^RACE round=\d+ hours=([\d.]+) (\w+) ([\d.]+) s")
HOURS = {"start": 1.0, "next": 2.0}
# Stage 1 pays for filling the drift gauge, stage 2 continues without it: the recipe that worked on village_R01.
GAUGE_REWARD = 100
# The training environment's rules (webclone/bench/kartenv.ts). 2: the kart's collision box and the lengths of its
# transform clips are the page's (2026-11-18); 1: before that (a bigger box, shorter clips). A model only repeats its
# lap times under the rules it was trained in, so a map's best model is looked for among the jobs of the current
# rules first. Raise this number whenever the environment's physics changes.
RULES = 5  # every kart reads its own localized resources, bounds, engine grade and animation clips
# What a custom run (cmd_custom, the panel's 自己配一个训练) may set besides where it starts and how long it runs:
# (train.py option, its name on the panel, type, train.py's default, lowest, highest, what it does). The two standard
# steps leave every one of them at that default, except the gauge reward: GAUGE_REWARD from scratch, 0 when continuing.
KNOBS = [
    ("--gauge-reward", "攻气奖励", float, 0.0, 0, 1000, "攻满一管气记多少米进度。标准做法：从零练给 100，接着练给 0"),
    ("--mini-boost-reward", "小喷奖励", float, 0.0, 0, 50, "每次小喷刚触发记多少米进度。最多 50，0 是不启用"),
    ("--low-speed-exceed-reward", "三段加速提速奖励", float, 0.0, 0, 100, "成功启动后观察约 0.4 秒；比启动前至少提速 8 km/h 才按超出部分计奖，提速按每秒最多 80 km/h 封顶，奖励最多每秒结算一次。0 是不启用"),
    ("--wall-penalty", "撞墙扣分", float, 0.4, 0, 50, "车每有一拍（0.032 秒）碰着墙，扣多少米进度。蹭一下和猛撞一下扣得一样多"),
    ("--wall-speed-penalty", "撞墙掉速扣分", float, 0.0, 0, 20, "撞墙每掉 1 km/h 扣多少米进度，撞得越狠扣得越多。0 是不扣"),
    ("--shortcut-reward", "近道奖励", float, 0.0, 0, 50, "在岔路口走进较短的那条分支时，一次性记多少米进度。0 是不启用；建议和“岔路同等计分”一起用"),
    ("--ksv-time-reward", "KSV 速度奖励", float, 0.0, 0, 5, "每比参考 KSV 在同一比赛时间多推进 1 米，额外记多少米进度。参考跑完后仍按它的平均速度继续比较，所以超过它以后还能继续学；练习局在车速超过 50 km/h 后按参考经过同一位置的时间对齐比较。0 是不启用"),
    ("--ksv-route-reward", "KSV 路线奖励", float, 0.0, 0, 5, "每前进 1 米按离参考 KSV 走线的距离加减进度：贴线加满这个值，偏离约 4.7 米为 0，再远最多扣这个值；只奖励前进，停在线上不刷分。0 是不启用"),
    ("--weak-start", "弱点路段多练", float, 0.0, 0, 1, "中途起步的练习局里，有多大比例从“最近丢时间最多的路段”前面 60–360 米处起步。环境自己记每段路撞墙掉了多少速度、掉落、被救援和卡住的次数，折算成丢掉的秒数；不改奖励，只是让它在老出事的地方多练。建议和“带速起步”一起用。0 是不启用"),
    ("--ksv-start", "KSV 走线起步", float, 0.0, 0, 1, "中途起步的练习局里，有多大比例直接从参考 KSV 的走线上起步：位置、车头方向和车速都取自参考当时的状态（漂移中的时刻不用）。不改奖励，只是让 AI 亲自从高手走过的位置和速度往下开。0 是不启用"),
    ("--entropy", "探索力度", float, 0.01, 0, 0.2, "越大越爱试新按法，成绩也越飘"),
    ("--seed", "随机种子", int, 1, 0, 999999, "别的都不动只换种子再跑一次，用来看结果是不是碰巧"),
    ("--lr", "学习率", float, 3e-4, 1e-6, 0.01, "每轮改动网络的步子。小了稳但慢，大了快但容易练坏"),
    ("--official", "正式起点发车的比例", float, 0.25, 0, 1, "练习局里有多少从正式起点发车，其余从赛道中途起步"),
    ("--start-section", "中途练习起点", int, -1, -1, 9999, "在赛道图上选位置；不指定时随机选择。只影响中途起步的练习局，计时赛始终从正式起点跑"),
    ("--local-wall-penalty", "选中范围内撞墙额外扣分", float, 0.0, 0, 50, "只在赛道图高亮的范围内，每碰墙一拍再多扣多少米进度。0 是不启用"),
    ("--local-section-start", "加罚范围起点", int, -1, -1, 9999, "在赛道图上选择范围的起始位置，以橙色高亮为准"),
    ("--local-section-end", "加罚范围终点", int, -1, -1, 9999, "在赛道图上选择范围的结束位置，以橙色高亮为准"),
]
# The settings that only mean something with a KSV reference (cmd_custom's ksv_reference).
KSV_KNOBS = ("--ksv-start", "--ksv-time-reward", "--ksv-route-reward")
# On/off options of a custom run: (train.py option, name, what it does, the only map it works on or None).
SWITCHES = [
    ("--explore", "探索模式", "允许成绩暂时变差，继续寻找新的跑法；关闭自动回滚并放宽策略变化限制，增加随机尝试。历史最佳成绩仍会保留。", None),
    ("--reverse-start", "倒车专项训练", "默认关闭。开启后，中途练习局先把车头掉转，再学习倒车沿赛道正向跑；正式发车和计时赛不替它掉头。从零开始还会提高初始倒车偏好；接着练保留原模型偏好。正式起点发车比例仍由上面的参数控制。", None),
    ("--finish-drift-guard", "禁止终点前漂移", "最后一圈接近终点时，禁止再用漂移积攒氮气；训练和 AI 现场开车按同一设置运行", None),
    ("--flying-start", "带速起步", "中途起步的练习局从行进中开始：有车速，带着一些气和氮气", None),
    ("--no-link", "禁止 Link 漂移", "默认关闭。开启后，前一次漂移的小喷还没触发、前进键又一直按着没松时，不让下一次漂移开始：那一拍的漂移键不会按下，别的键照常。松开前进再起漂的普通双喷、连喷，以及小喷触发后或过期后的起漂都不受影响。训练、计时赛、AI 司机和导出的指法都按它执行，任务名带 -nolink", None),
    ("--equal-branch-progress", "岔路同等计分（实验）", "并行的几条路在汇合处记同样的进度", "village_I02"),
]
# 学习链: the trainings a kart goes through on a map, in order. The first stage starts from scratch; every later one
# starts from the fastest model the kart has on the map so far. A stage sets the options below; every other option
# of KNOBS and SWITCHES that some stage of the chain sets goes back to train.py's default, and anything the chain
# never touches (the seed, a KSV reference, a pinned section…) is kept from the training it continues.
#   加分: what earns reward in the stage.  扣分: what costs reward.  练法: where practice episodes start and how
#   boldly the driver experiments.  These texts are shown on the panel; the numbers are in "settings".
CHAIN = [
    {"key": "base", "label": "打基础", "goal": "学会跑完全程，学会“漂移 → 集气 → 放氮气”这一套",
     "settings": {"--gauge-reward": 100.0}, "switches": [],
     "plus": ["每前进 1 米记 1 米进度", "集满一管氮气槽记 100 米（用掉氮气不扣，所以它会有气就放）"],
     "minus": ["碰着墙每 0.032 秒扣 0.4 米", "掉出赛道 −100 米、卡住或不前进 −60 米、被救援一次 −2.5 米"],
     "practice": "四分之一的练习局从正式起点发车，其余从赛道中途随机位置静止起步"},
    {"key": "pace", "label": "提速补弱", "goal": "去掉集气奖励，改成只看跑得快不快；把老出事的弯练熟",
     "settings": {"--gauge-reward": 0.0, "--wall-speed-penalty": 0.3, "--weak-start": 0.6, "--official": 0.15},
     "switches": ["--flying-start"],
     "plus": ["每前进 1 米记 1 米进度（集气不再单独加分：气只有换成了速度才算数）"],
     "minus": ["碰着墙每 0.032 秒扣 0.4 米", "撞墙每掉 1 km/h 再扣 0.3 米：蹭一下几乎不扣，一头撞停要扣四十多米",
               "掉出赛道 −100 米、卡住或不前进 −60 米、被救援一次 −2.5 米"],
     "practice": "中途练习局带着车速、气和氮气起步；其中六成从“最近丢时间最多的路段”前面起步；正式起点发车占 15%"},
    {"key": "polish", "label": "冲成绩", "goal": "按计时赛的样子反复整场跑，把动作收细",
     "settings": {"--gauge-reward": 0.0, "--wall-speed-penalty": 0.3, "--weak-start": 0.4, "--official": 0.3,
                  "--entropy": 0.005, "--lr": 0.00015},
     "switches": ["--flying-start"],
     "plus": ["每前进 1 米记 1 米进度，没有任何附加分"],
     "minus": ["和上一段完全一样（换段时不改计分，免得它把刚学会的又练乱）：碰墙每 0.032 秒扣 0.4 米，撞墙每掉 1 km/h 再扣 0.3 米",
               "掉出赛道 −100 米、卡住或不前进 −60 米、被救援一次 −2.5 米"],
     "practice": "正式起点发车提到 30%（整场彩排，含起步）；中途练习局四成从弱点路段前起步；探索力度和学习率减半，少做大改动"},
]
# How the hours after the first stage are shared between the later stages, in order.
CHAIN_SHARES = (0.5, 0.5)
CHAIN_KNOBS = sorted({flag for stage in CHAIN for flag in stage["settings"]})
CHAIN_SWITCHES = sorted({flag for stage in CHAIN for flag in stage["switches"]})


def chain_stage(key):
    """A stage of CHAIN by its key or its 1-based number; None when there is no such stage."""
    text = str(key).strip().lower()
    for number, stage in enumerate(CHAIN, 1):
        if text in (stage["key"], str(number)):
            return stage
    return None


def chain_tag(stage):
    """What a stage's trainings carry in their job name: c1, c2…"""
    return f"c{CHAIN.index(stage) + 1}"


def chain_apply(stage, settings, switches):
    """(settings, switches) of a training of `stage` that continues one with `settings` and `switches`."""
    kept = {flag: value for flag, value in settings.items() if flag not in CHAIN_KNOBS}
    return ({**kept, **stage["settings"]},
            sorted({flag for flag in switches if flag not in CHAIN_SWITCHES} | set(stage["switches"])))


def chain_hours(total):
    """Hours of every stage after the first when they share `total` hours."""
    hours = [round(total * share, 3) for share in CHAIN_SHARES]
    hours[-1] = round(total - sum(hours[:-1]), 3)
    return hours


def chain_view():
    """The chain as the panel shows it."""
    labels = {name: label for name, label, *_ in KNOBS}
    switch_labels = {name: label for name, label, *_ in SWITCHES}
    return [{"key": stage["key"], "label": stage["label"], "goal": stage["goal"], "tag": chain_tag(stage),
             "plus": stage["plus"], "minus": stage["minus"], "practice": stage["practice"],
             "settings": [{"flag": flag, "label": labels[flag], "value": value} for flag, value in stage["settings"].items()],
             "switches": [{"flag": flag, "label": switch_labels[flag]} for flag in stage["switches"]]}
            for stage in CHAIN]


TAG = re.compile(r"[A-Za-z][A-Za-z0-9]{0,15}")
BLOCKERS = {"moving-road": "有会动的路面", "road-descriptor": "路面数据里有训练环境读不懂的部分", "runtime-object": "有机关",
            "runtime-object:visual-only movables": "有只挂场景、不参与碰撞的机关",
            "special-surface": "有特殊路面", "load-error": "赛道文件读不出来", "no-lap-count-in-the-track-table": "游戏的赛道表里没有它的圈数",
            "game-mode": "不是竞速图也不是道具图，没核对过训练端和网页是否一致",
            "course-graph": "赛道分段路线图不完整"}
# Not races: BOSS fights and the "奔跑车手" variants are never trained or offered (name carries the mode as a prefix).
HIDDEN_GAME_TYPES = {"bossGame"}
HIDDEN_NAME_PREFIXES = ("[奔跑车手]",)
STATUS = {"queued": "排队中", "running": "训练中", "stopping": "正在停止", "stopped": "终止",
          "killed": "强制终止", "done": "完成", "failed": "报错"}


def status_of(job: dict) -> str:
    """A worker restart killed the job; keep it out of the ordinary error bucket."""
    status = job.get("status", "")
    return "killed" if status == "failed" and job.get("exit") == "worker restarted" else status


def status_text(job: dict) -> str:
    status = status_of(job)
    return STATUS.get(status, status)
KINDS = {"speed": "竞速", "item": "道具"}
GAME_FOLDER = Path("跑跑卡丁车") / "玩家资料"
FOR_GAME = HERE / "for-game"
MADE = FOR_GAME / "made.json"


def maps():
    """Every track of the resource mirror with its name, laps and whether the training harness can drive it."""
    if not MAPS.exists():
        print("第一次用，先把所有赛道检查一遍（一两分钟）…", flush=True)
        import train
        train.prepare("village_R01")  # bundles track-info.mjs along with the rest
        subprocess.run(["node", "track-info.mjs", "--list", str(MAPS)], cwd=CLIENT, check=True)
    rows = [row for row in json.loads(MAPS.read_text("utf-8"))
            if row.get("gameType") not in HIDDEN_GAME_TYPES
            and not (row.get("name") or "").startswith(HIDDEN_NAME_PREFIXES)]
    by_track = {row["track"].lower(): row for row in rows}
    for entry in virtual_walls.listing():
        base = by_track.get(entry["track"].lower())
        if not base or not base.get("trainable"):
            continue
        rows.append({
            **base,
            "track": entry["id"],
            "name": f"{base.get('name') or base['track']} · 虚拟墙 {entry['name']}",
            "virtual": True,
            "virtualBase": base["track"],
            "virtualName": entry["name"],
        })
    return rows


def blocker_label(blocker):
    """The picker's wording for one blocker; exact keys win over the `kind:` prefix."""
    return BLOCKERS.get(blocker) or BLOCKERS.get(blocker.split(":")[0], blocker)


def why_not(row):
    return "、".join(dict.fromkeys(blocker_label(blocker) for blocker in row["blockers"]))


def find_map(key, trainable=True):
    rows = maps()
    row = next((row for row in rows if row["track"].lower() == key.lower()), None)
    if not row:
        close = [row for row in rows if key.lower() in row["track"].lower() or key in row["name"]]
        hint = "；相近的有：" + "、".join(f"{row['track']}（{row['name']}）" for row in close[:8]) if close else ""
        raise SystemExit(f"没有编号为 {key} 的图{hint}")
    if trainable and not row["trainable"]:
        raise SystemExit(f"{row['track']}（{row['name']}）现在不能直接训练：{why_not(row)}。换一张 python newmap.py list 里有的图。")
    return row


def hub():
    path = farm.STATE / "hub.json"
    imports = imported_jobs(farm.STATE, farm.RUNS)
    if not path.exists() and not imports:
        raise SystemExit("还没有派活记录：先在 webclone\\farm 里运行 python farm.py serve，并让训练机器连上来")
    data = json.loads(path.read_text("utf-8")) if path.exists() else {"workers": {}, "jobs": {}}
    return {**data, "jobs": {**data["jobs"], **imports}}


def option(job, name, default=""):
    args = job["args"]
    return args[args.index(name) + 1] if name in args[:-1] else default


def races(job_name):
    """(hours into the run, outcome, seconds) of every timed race in a job's log."""
    log = farm.RUNS / job_name / "log.txt"
    found = (RACE.match(line) for line in (log.read_text("utf-8", "replace").splitlines() if log.exists() else []))
    return [(float(match[1]), match[2], float(match[3])) for match in found if match]


def race_collision_counts(job_name):
    """Counts for the saved best race and latest evaluation; old logs stay unknown.

    RACE times have two decimal places, but the carried best= value has full
    precision. Use its improvements to distinguish checkpoints with tied display
    times, and keep a later evaluation's count out of an earlier best score.
    """
    log = farm.RUNS / job_name / "log.txt"
    best, latest, best_time = None, None, None
    for line in log.read_text("utf-8", "replace").splitlines() if log.exists() else []:
        match = RACE.match(line)
        if not match:
            continue
        count = re.search(r"\bcollisions=(\d+)(?=\s|\||$)", line)
        latest = int(count[1]) if count else None
        if match[2] != "finished":
            continue
        seconds = float(match[3])
        exact = re.search(r"\|\s*best=([\d.]+)(?=\s|$)", line)
        if exact:
            seconds_best = float(exact[1])
            # A carried best from another evaluation must not inherit this count.
            if best_time is None or seconds_best < best_time:
                best = latest if abs(seconds - seconds_best) <= 0.00501 else None
                best_time = seconds_best
        elif best_time is None or seconds < best_time:
            best_time, best = seconds, latest
    return {"best": best, "last": latest}


def best_seconds(job_name):
    return min((seconds for _, outcome, seconds in races(job_name) if outcome == "finished"), default=None)


def old_rules(job):
    """Whether a job was trained before the environment's current rules."""
    return int(option(job, "--rules", "1")) != RULES


def kart_of(job):
    """The kart itemId a job was trained with. 0/absent = practice kart V1 (the original default)."""
    return int(option(job, "--kart", "0") or 0)


NO_LINK = "--no-link"


def no_link_of(job):
    """Whether a job trains with 禁止 Link (bench/no-link.ts): its model is driven and timed with the Link guard."""
    return NO_LINK in job.get("args", ())


def borrow_track_of(job):
    """The other track whose model a job started from (跨赛道起步); "" for every other job."""
    return option(job, "--borrow-track")


def continuing(job):
    """Whether a job is a 第二步 kind of run: it goes on from a model that already drives this map.

    A run that started from another track's model (--borrow-track) inherited the driving, not this map's line:
    it gets the first step's standard settings and is shown as a first step."""
    return bool(option(job, "--init")) and not borrow_track_of(job)


def repeat_of(job):
    """Physics ticks per decision a job was trained with. Absent/2 = the 31.25 Hz default."""
    try:
        return int(option(job, "--repeat", str(frequency.DEFAULT_REPEAT)))
    except ValueError:
        return frequency.DEFAULT_REPEAT


def race_of(job):
    """(mode, speed version, tier) a job was trained with; absent options mean the default race."""
    return race_options.from_args(job.get("args", ()))


def add_race_args(args, race):
    return [*args, *race_options.cli_args(*race)]


def kart_row(kart):
    """{"grade", "name"} of a kart from the game's shop catalog; {} when it is not listed there."""
    try:
        shop = json.loads((HERE.parent / "api" / "api_shop_catalog.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    for item in shop.get("items", []):
        if item.get("kind") == "kart" and item.get("itemId") == kart:
            return {"grade": item.get("engineGrade"), "name": item.get("name", "")}
    return {}


def checked_build(kart, build):
    """The canonical build code for this kart; ValueError when its garage would not allow the build."""
    if not kart_build.normalize(build):
        return ""
    try:
        kart_build.ensure_catalog(CLIENT, HERE.parent / "bench")
    except (OSError, RuntimeError):
        pass  # the generation's own rules still apply, and the env server checks the build with the game's code
    row = kart_row(kart)
    return kart_build.check(build, kart_build.kart_capability(CLIENT, kart, row.get("grade"), row.get("name", "")), kart)


def standard(name, continuing):
    """What the two standard steps give an option of KNOBS: `continuing` is step 2, a run that starts from a model."""
    if name == "--gauge-reward":
        return 0.0 if continuing else float(GAUGE_REWARD)
    return next(knob[3] for knob in KNOBS if knob[0] == name)


def settings_of(job):
    """{option: value} of the KNOBS a job runs with that the standard step of its kind would have set otherwise."""
    second, found = continuing(job), {}
    for name, _, kind, default, *_ in KNOBS:
        try:
            value = kind(float(option(job, name, default)))
        except ValueError:
            continue
        if value != standard(name, second):
            found[name] = value
    return found


def start_of(job, names):
    """(job, "best" or "last") whose model a job started from, when that is one of `names`; None from scratch or unknown."""
    stem = option(job, "--init")[:-3] if option(job, "--init").endswith(".pt") else ""
    if stem in names:
        return stem, "best"
    if stem.endswith("-last") and stem[:-5] in names:
        return stem[:-5], "last"
    return None


def model_of(start, track, kart, data=None, repeat=None, race=None):
    """(job, "best" or "last", model file) for 任务 or 任务:last: a job of this map, kart, rhythm and race."""
    name, _, which = start.partition(":")
    which = which or "best"
    job = (hub() if data is None else data)["jobs"].get(name)
    if which not in ("best", "last") or not job or option(job, "--map", "village_R01").lower() != track.lower() or kart_of(job) != kart:
        raise SystemExit(f"{start}：要写成 任务名 或 任务名:last，而且得是这张图、这辆车的任务（python newmap.py status {track} 看有哪些）")
    if repeat is not None and repeat_of(job) != repeat:
        raise SystemExit(f"{start} 是 {frequency.label(repeat_of(job))} 的任务，不能用于 {frequency.label(repeat)} 的训练；"
                         "请选同频率的模型。")
    if race is not None and race_of(job) != race_options.normalize(*race):
        raise SystemExit(f"{start} 是 {race_options.label(*race_of(job))} 的任务，不能用于 "
                         f"{race_options.label(*race)} 的训练；请选同模式、同速度的模型。")
    path = farm.RUNS / name / f"{which}.pt"
    if not path.is_file():
        raise SystemExit(f"{name} 还没有存下" + ("跑完过整场的模型" if which == "best" else "模型") + "，等它练一会儿再试")
    return name, which, path


def cross_start_problem(name, job, track, repeat, race):
    """Why job `name` cannot lend its model to a run on another track (跨赛道起步); "" when it can.

    The network reads the same 82 inputs on every map and kart (bench/kartrl.ts: the car, the next gates in the
    car's frame, a boundary lidar), so a model of any map loads. What has to match is what its weights were trained
    to do with one decision: the decision rhythm, and the race's mode and speed. The kart and its build may differ;
    this map's line and lap time are learned and earned again.
    """
    donor_map = option(job, "--map", "village_R01")
    if donor_map.lower() == track.lower():
        return f"{name} 就是这张图的任务：同一张图直接选它接着练，不用跨赛道起步。"
    if repeat_of(job) != repeat:
        return (f"{name} 是 {frequency.label(repeat_of(job))} 的任务，不能用于 {frequency.label(repeat)} 的训练；"
                "请选同频率的模型。")
    if race_of(job)[:3] != race_options.normalize(*race)[:3]:
        return (f"{name} 是 {race_options.label(*race_of(job)[:3])} 的任务，不能用于 "
                f"{race_options.label(*race[:3])} 的训练；请选同模式、同速度的模型。")
    try:
        config = json.loads((farm.RUNS / name / "config.json").read_text("utf-8"))
    except (OSError, ValueError):
        config = {}
    if isinstance(config, dict) and config.get("finish_aware") is False:
        return f"{name} 用的是已停用的旧输入格式，现在的训练读不了它。"
    if not job.get("imported") and best_seconds(name) is None:
        return f"{name} 还没有跑完过整场的模型：跨赛道起步要用在自己的图上练好的模型。"
    return ""


def cross_model_of(start, track, data=None, repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT):
    """(job, "best" or "last", model file) for 任务 or 任务:last of ANOTHER track: the start of a 跨赛道起步 run."""
    name, _, which = start.partition(":")
    which = which or "best"
    job = (hub() if data is None else data)["jobs"].get(name)
    if which not in ("best", "last") or not job:
        raise SystemExit(f"{start}：要写成 任务名 或 任务名:last，而且得是别的赛道上已有的任务（python newmap.py status 看有哪些）")
    problem = cross_start_problem(name, job, track, repeat, race)
    if problem:
        raise SystemExit(problem)
    path = farm.RUNS / name / f"{which}.pt"
    if not path.is_file():
        raise SystemExit(f"{name} 还没有存下" + ("跑完过整场的模型" if which == "best" else "模型") + "，等它练一会儿再试")
    return name, which, path


def first_finish(job_name):
    """Hours into a run at which a timed race first reached the finish; None while none has.

    Timed races come every --eval-every rounds, so this is the first check that passed, not the exact moment.
    It is what a 跨赛道起步 run and a from-scratch run of the same map are compared by."""
    return next((hours for hours, outcome, _ in races(job_name) if outcome == "finished"), None)


def best_job(map_id, kart=0, data=None, repeat=None, race=None, no_link=None):
    """(seconds, job) of the fastest saved model of a map, among jobs of the SAME kart only.

    Models trained with 禁止 Link and ordinary models are never ranked together: they drive under different rules, so
    their times do not compare. `no_link` True or False names the family; None takes the ordinary models when the
    map has any and the 禁止 Link ones otherwise, so a kart trained only with the switch still continues.

    Karts never share models or lap times: a job without --kart is the practice kart (0), so old practice-kart
    jobs stay in their own bucket and are never mixed with an ordinary kart's jobs (and vice versa).
    When `repeat` is given, only jobs trained at that decision rhythm qualify: a 0.98 Hz model and a 31.25 Hz
    model are not interchangeable even on the same kart and map.
    """
    timed = [(old_rules(job), best_seconds(name), name) for name, job in (hub() if data is None else data)["jobs"].items()
             if option(job, "--map", "village_R01").lower() == map_id.lower()
             and kart_of(job) == kart and (repeat is None or repeat_of(job) == repeat)
             and (race is None or race_of(job) == race_options.normalize(*race))
             and (farm.RUNS / name / "best.pt").exists()]
    timed = [entry for entry in timed if entry[1] is not None]
    jobs = (hub() if data is None else data)["jobs"]
    ordinary = [entry for entry in timed if not no_link_of(jobs[entry[2]])]
    guarded = [entry for entry in timed if no_link_of(jobs[entry[2]])]
    timed = (ordinary or guarded) if no_link is None else guarded if no_link else ordinary
    if not timed:
        what = "练习车V1" if kart == 0 else f"车型 {kart}"
        rhythm = f"（{frequency.label(repeat)}）" if repeat is not None else ""
        race_text = f"（{race_options.label(*race)}）" if race is not None else ""
        family = "（禁止 Link）" if no_link else ""
        raise SystemExit(f"{map_id} 的{what}{rhythm}{race_text}{family}还没有跑完过整场比赛的模型：先 start，等 status 里出现成绩")
    return min(timed)[1:]


def latest_first_job(map_id, kart=0, data=None, repeat=None, race=None):
    """Latest submitted fresh run that ended successfully and saved a best model."""
    data = hub() if data is None else data
    candidates = ((job.get("submitted", 0), name) for name, job in data["jobs"].items()
                  if option(job, "--map", "village_R01").lower() == map_id.lower()
                  and kart_of(job) == kart
                  and (repeat is None or repeat_of(job) == repeat)
                  and (race is None or race_of(job) == race_options.normalize(*race))
                  and not any(arg.split("=", 1)[0] in ("--init", "--resume", "--race") for arg in job["args"])
                  and job["status"] in ("done", "stopped") and job.get("exit") == 0
                  and (farm.RUNS / name / "best.pt").is_file())
    return max(candidates, default=(0, None))[1]


def latest_first_checkpoint(map_id, kart=0, data=None, repeat=None, race=None):
    """The latest stage-1 checkpoint, including a currently running training job."""
    data = hub() if data is None else data
    if any(option(job, "--map", "village_R01").lower() == map_id.lower() and kart_of(job) == kart
           and (repeat is None or repeat_of(job) == repeat)
           and (race is None or race_of(job) == race_options.normalize(*race)) and option(job, "--init")
           for job in data["jobs"].values()):
        return None  # once stage 2 has been run, this pair is no longer first-step-only
    candidates = ((job.get("submitted", 0), name) for name, job in data["jobs"].items()
                  if option(job, "--map", "village_R01").lower() == map_id.lower()
                  and kart_of(job) == kart
                  and (repeat is None or repeat_of(job) == repeat)
                  and (race is None or race_of(job) == race_options.normalize(*race))
                  and not any(arg.split("=", 1)[0] in ("--init", "--resume", "--race") for arg in job["args"])
                  and job["status"] in ("queued", "running", "done", "stopped")
                  and (farm.RUNS / name / "last.pt").is_file())
    return max(candidates, default=(0, None))[1]


def trains_here():
    """The normal panel starts a worker in farm/local-worker."""
    return os.environ.get("KART_TRAIN_HERE") == "1" or (farm.HERE / "local-worker").is_dir()


def free_machine(name, local, queue=False):
    """Return per-training defaults; require a free slot unless queuing is allowed."""
    data = hub()
    machine = data["workers"].get(name)
    if not machine or not machine["approved"] or machine.get("retired"):
        raise SystemExit(f"没有叫 {name} 的可用机器；python newmap.py machines 看有哪些")
    if machine.get("address") == "127.0.0.1" and not local and not trains_here():
        raise SystemExit(f"{name} 就是这台电脑，训练会把它拖慢；确实要用，就在命令末尾加 --local")
    busy = [job for job, entry in data["jobs"].items() if entry["worker"] == name and entry["status"] in farm.ACTIVE]
    if len(busy) >= farm.capacity(machine) and not queue:
        raise SystemExit(f"{name} 的训练位置已占满（{len(busy)} 个任务）；等任务跑完，或者先 python newmap.py stop {busy[0]}")
    if farm.training_profile(machine):
        return [arg for key, value in farm.training_profile(machine).items() for arg in ("--" + key.replace("_", "-"), str(value))]
    # Env processes and races per process: what this computer ran last, else three quarters of its cores.
    for job in reversed(list(data["jobs"].values())):
        if job["worker"] == name and option(job, "--workers") and option(job, "--envs") and float(option(job, "--hours", "1")) >= 0.1:
            return ["--workers", option(job, "--workers"), "--envs", option(job, "--envs")]
    processes = max(2, min(16, int(machine.get("info", {}).get("cpus", 8)) * 3 // 4))
    return ["--workers", str(processes), "--envs", str(max(4, 192 // processes))]


def submit(machine, base, args):
    # Persist the new-run default in the job, so queued work has a reviewable mode.
    if not any(flag in args for flag in ("--resume", "--finish-aware", "--no-finish-aware")):
        args = [*args, "--finish-aware"]
    # The panel's engine choice (物理引擎) rides along with every training; JS, the default, adds nothing.
    args = native_engine.with_engine(args)
    used = hub()["jobs"]
    job = next(name for name in [base, *(f"{base}-{n}" for n in range(2, 1000))] if name not in used)
    farm.ask({"cmd": "submit", "worker": machine, "job": job, "args": args})
    return job


def cmd_list(key=""):
    rows = sorted((row for row in maps() if key.lower() in row["track"].lower() or key in row["name"]), key=lambda row: row["track"].lower())
    good = [row for row in rows if row["trainable"]]
    for row in good:
        print(f"{row['track']:<30}{row['laps']} 圈  {KINDS.get(row['gameType'], row['gameType'])}  {row['name']}")
    print(f"以上 {len(good)} 张能直接训练。" + (f"另有 {len(rows) - len(good)} 张符合关键词但现在不能练，原因用 python newmap.py check 图 查。" if len(rows) > len(good) else ""))


def cmd_check(key):
    row = find_map(key, trainable=False)
    audit = row.get("routeAudit", {})
    route = (f"主环 {audit['lapSections']} 段闭合"
             + (f"，另有 {audit['terminalBranches']} 个不在主环上的弃段" if audit.get("terminalBranches") else ""))
    print(f"{row['track']}（{row['name'] or '赛道表里没有中文名'}）：" + (f"可以训练，{row['laps']} 圈，{KINDS.get(row['gameType'], row['gameType'])}图；{route}。"
                                                                    if row["trainable"] else f"现在不能直接训练：{why_not(row)}；{route}。"))


def cmd_machines():
    data = hub()
    for name, machine in data["workers"].items():
        if machine.get("retired"):
            continue
        busy = [job for job, entry in data["jobs"].items() if entry["worker"] == name and entry["status"] in farm.ACTIVE]
        silent = time.time() - machine.get("seen", 0)
        state = ("还没批准" if not machine["approved"] else f"连不上（{silent / 60:.0f} 分钟没有消息）" if silent > 120
                 else f"任务 {len(busy)} 个 / 同时最多 {farm.capacity(machine)} 个：{'、'.join(busy)}" if busy else "空闲")
        where = "这台电脑" if machine.get("address") == "127.0.0.1" else machine.get("address", "?")
        print(f"{name:<22}{where:<18}{machine.get('info', {}).get('cpus', '?')} 逻辑线程  {state}")


def kart_suffix(kart):
    """Job-name suffix for a kart. Practice kart keeps the original names so all old data is untouched."""
    return "" if kart == 0 else f"-k{kart}"


def cmd_train(command, key, machine, hours, local, kart=0, borrow_kart=None, from_first=None, seed=None,
              repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT):
    row = find_map(key)
    size = free_machine(machine, local)
    suffix = kart_suffix(kart) + race_options.tag(*race)
    rhythm = frequency.tag(repeat)
    args = add_race_args(["--map", row["track"], "--hours", f"{hours:g}", "--rules", str(RULES), *size], race)
    if repeat != frequency.DEFAULT_REPEAT:
        args += ["--repeat", str(repeat)]
    if kart:
        args += ["--kart", str(kart)]
    if seed is not None:
        args += ["--seed", str(seed)]
    if command == "start":
        farm.pack([row["track"]])
        job = submit(machine, f"{row['track']}-s1{suffix}{rhythm}", [*args, "--gauge-reward", str(GAUGE_REWARD)])
        print(f"RESULT 已派给 {machine}：任务 {job}（{row['name']}，{row['laps']} 圈，第一步，{hours:g} 小时）。")
    else:
        # 显式借走线：从 borrow_kart 车型在这张图的最快模型起步（只读复制，绝不动那辆车的目录）。
        # 不借（默认）时和以前完全一样：从本车自己的最快模型接着练。
        donor = borrow_kart if borrow_kart is not None else kart
        # A build belongs to one kart, so a borrowed line always comes from the donor's stock-kart model:
        # that is also how a built kart starts from the line its own stock model already drives.
        donor_race = race[:3] if borrow_kart is not None else race
        if from_first is not None:
            source = latest_first_job(row["track"], kart, repeat=repeat, race=race)
            if not source or source != from_first:
                raise SystemExit("最近一次第一步的可用存档已变更，请刷新面板后重新选择。")
            seconds = best_seconds(source)
        else:
            seconds, source = best_job(row["track"], donor, repeat=repeat, race=donor_race)
        note = "，旧规则下的成绩" if old_rules(hub()["jobs"][source]) else ""
        farm.pack([row["track"]])
        shutil.copyfile(farm.RUNS / source / "best.pt", farm.PACK / f"{source}.pt")
        extra = []
        if borrow_kart is not None:
            # A run that borrowed a start is tagged: recorded in the job and in train.py's config.json.
            extra += ["--borrow-kart", str(borrow_kart)]
        borrow_suffix = f"-b{borrow_kart}" if borrow_kart is not None else ""
        # 禁止 Link stays with the model: going on from one keeps the switch (the advanced form can drop it).
        guarded = no_link_of(hub()["jobs"][source])
        if guarded:
            extra.append(NO_LINK)
        job = submit(machine, f"{row['track']}-s2{suffix}{borrow_suffix}{rhythm}{'-nolink' if guarded else ''}",
                     [*args, "--init", f"{source}.pt", "--gauge-reward", "0", *extra])
        who = ("本车最近一次第一步的模型" if from_first is not None else
               "本车原装时的最快模型" if borrow_kart == kart else
               f"车型 {borrow_kart} 的最快模型" if borrow_kart is not None else "本车最快模型")
        result = f"（{seconds:.2f} 秒{note}）" if seconds is not None else ""
        print(f"RESULT 已派给 {machine}：任务 {job}（{row['name']}，第二步，{hours:g} 小时），从{who} {source}{result}起步。"
              + ("借来的只是走线，成绩要用本车物理重新跑出来。" if borrow_kart is not None else "")
              + ("起点是“禁止 Link”练出的模型，这次沿用禁止 Link。" if guarded else ""))
    print(f"几分钟后用 python newmap.py status {row['track']} 看成绩。")


def cmd_drill(key, machine, section, hours, local, flying=False, entropy=None, kart=0,
              repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT):
    """从这张图最好的模型起步，练习局只在指定赛道段起步。整圈计时仍从正式起点，成绩可和别的任务直接比。"""
    row = find_map(key)
    size = free_machine(machine, local)
    seconds, source = best_job(row["track"], kart, repeat=repeat, race=race)
    note = "，旧规则下的成绩" if old_rules(hub()["jobs"][source]) else ""
    farm.pack([row["track"]])
    shutil.copyfile(farm.RUNS / source / "best.pt", farm.PACK / f"{source}.pt")
    args = add_race_args(["--map", row["track"], "--hours", f"{hours:g}", "--rules", str(RULES), *size,
                          "--init", f"{source}.pt", "--gauge-reward", "0", "--start-section", str(section)], race)
    if repeat != frequency.DEFAULT_REPEAT:
        args += ["--repeat", str(repeat)]
    if kart:
        args += ["--kart", str(kart)]
    if flying:
        args.append("--flying-start")
    if entropy is not None:
        args.extend(["--entropy", f"{entropy:g}"])
    guarded = no_link_of(hub()["jobs"][source])
    if guarded:
        args.append(NO_LINK)  # 禁止 Link stays with the model it goes on from
    suffix = ("f" if flying else "") + (f"e{entropy:g}" if entropy is not None else "") + kart_suffix(kart) \
        + race_options.tag(*race) + frequency.tag(repeat) + ("-nolink" if guarded else "")
    job = submit(machine, f"{row['track']}-drill{section}{suffix}", args)
    print(f"RESULT 已派给 {machine}：专项任务 {job}（{row['name']}，只练第 {section} 段{'，带速起步' if flying else ''}"
          f"{f'，探索力度 {entropy:g}' if entropy is not None else ''}，{hours:g} 小时），"
          f"从 {source} 的模型（{seconds:.2f} 秒{note}）接着练。")
    print("整圈计时仍从正式起点，成绩可直接和别的项目比；退步就 stop 掉这个任务、不用它。")


def cmd_custom(key, machine, hours, local, kart=0, start=None, settings=None, switches=(), tag="", queue=False, dry_run=False,
               repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT, ksv_reference=None, cross_track=False):
    """自己配的一次训练：从哪起步、练多久、KNOBS 和 SWITCHES 里的设置都自己定，没给的和标准两步一样。

    With nothing set it submits exactly what start (no `start`) or next (a `start`) would, under another job name.
    `cross_track`: `start` is a job of ANOTHER track (跨赛道起步). The run keeps that model's driving and learns this
    map's line, so what is not set is what the first step gives (the gauge reward stays on).
    """
    row = find_map(key)
    data, settings = hub(), dict(settings or {})
    labels = {name: label for name, label, *_ in KNOBS}
    if tag and not TAG.fullmatch(tag):
        raise SystemExit("--tag 只能用字母和数字，字母开头，最多 16 个字符，比如 wsp2")
    for name, label, _, _, low, high, _ in KNOBS:
        if name in settings and not low <= settings[name] <= high:
            raise SystemExit(f"{label}（{name}）要在 {low:g} 到 {high:g} 之间，现在是 {settings[name]:g}")
    base_track = virtual_walls.base_track(row["track"])
    for name, label, _, only in SWITCHES:
        if name in switches and only and only.lower() != base_track.lower():
            raise SystemExit(f"{label}（{name}）只能用在 {only} 这张图上")
    if cross_track and not start:
        raise SystemExit("--cross-track 要和 --from 一起用：--from 写别的赛道上练好的任务名。")
    if cross_track:
        source, which, model = cross_model_of(start, row["track"], data, repeat=repeat, race=race)
    else:
        source, which, model = model_of(start, row["track"], kart, data, repeat=repeat, race=race) if start else (None, None, None)
    donor = data["jobs"][source] if cross_track else None
    size = free_machine(machine, local, queue)
    waiting = [name for name, entry in data["jobs"].items() if entry["worker"] == machine and entry["status"] in farm.ACTIVE]
    settings.setdefault("--gauge-reward", standard("--gauge-reward", bool(source) and not cross_track))
    ksv_weights = sum(settings.get(name, 0) or 0 for name in KSV_KNOBS)
    if ksv_weights > 0 and not ksv_reference:
        raise SystemExit("KSV 走线起步、速度奖励或路线奖励大于 0，但没有给 --ksv-reference 参考文件。")
    if ksv_reference and ksv_weights <= 0:
        raise SystemExit("选了 KSV 参考文件，但走线起步、速度奖励和路线奖励都是 0；至少把一项设成大于 0。")
    if ksv_reference:
        if not re.fullmatch(r"[0-9a-f]{12}", ksv_reference):
            raise SystemExit("KSV 参考编号无效，请在面板里重新上传。")
        saved = farm.STATE / "ksv-references" / f"{ksv_reference}.json"
        try:
            reference = json.loads(saved.read_text("utf-8"))
        except (OSError, ValueError):
            raise SystemExit("找不到这次上传的 KSV 参考，请重新上传。") from None
        if str(reference.get("track", "")).lower() != base_track.lower():
            raise SystemExit(f"这份 KSV 是 {reference.get('track')} 的，不是 {base_track}。")
        if (settings.get("--ksv-start", 0) or 0) > 0 and not reference.get("starts"):
            raise SystemExit("这份 KSV 参考里没有可用的走线起步点（整场几乎都在漂移，或是旧版本生成的参考）；"
                             "重新选择 KSV，或把 KSV 走线起步设为 0。")
        stored = farm.PACK / f"ksv-ref-{ksv_reference}.json"
        stored.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(saved, stored)
    args = add_race_args(["--map", row["track"], "--hours", f"{hours:g}", "--rules", str(RULES), *size], race)
    if repeat != frequency.DEFAULT_REPEAT:
        args += ["--repeat", str(repeat)]
    if kart:
        args += ["--kart", str(kart)]
    if source:
        args += ["--init", f"{source}.pt" if which == "best" else f"{source}-last.pt"]
    if cross_track:
        # Records only (train.py): which track, and which kart when it is another one, the start was trained on.
        args += ["--borrow-track", option(donor, "--map", "village_R01")]
        if kart_of(donor) != kart:
            args += ["--borrow-kart", str(kart_of(donor))]
    if ksv_reference:
        args += ["--ksv-reference", f"ksv-ref-{ksv_reference}.json"]
    for name, _, kind, default, *_ in KNOBS:
        if name in settings and (name == "--gauge-reward" or settings[name] != default):
            args += [name, str(settings[name]) if kind is int else f"{settings[name]:g}"]
    args += [name for name, *_ in SWITCHES if name in switches]
    changed = ([f"{labels[name]} {value:g}" for name, value in settings_of({"args": args}).items()]
               + [label for name, label, *_ in SWITCHES if name in switches]
               + ([f"KSV 参考 {reference.get('source', ksv_reference)}"] if ksv_reference else []))
    base = f"{row['track']}-x{kart_suffix(kart)}{race_options.tag(*race)}{frequency.tag(repeat)}" \
        + ("-ksv" if ksv_reference else "") \
        + ("-xt" if cross_track else "") \
        + ("-nolink" if NO_LINK in switches else "") \
        + (f"-{tag}" if tag else "")
    if dry_run:
        print(f"RESULT 只是预演，没有派出去。会派给 {machine} 的任务（名字 {base}，重名就在后面加编号）：{' '.join(args)}")
        return
    farm.pack([row["track"]])
    if source:
        shutil.copyfile(model, farm.PACK / args[args.index("--init") + 1])
    job = submit(machine, base, args)
    seconds = best_seconds(source) if source and which == "best" else None
    origin = ("从零开始" if not source else f"从 {source} " + ("最后的网络" if which == "last" else "最好那场的模型")
              + (f"（{seconds:.2f} 秒）" if seconds is not None else "") + "起步")
    if cross_track:
        donor_map = option(donor, "--map", "village_R01")
        donor_name = next((entry["name"] for entry in maps() if entry["track"].lower() == donor_map.lower()), "") or donor_map
        origin = (f"跨赛道起步：从 {source}（{donor_name}"
                  + (f"，在那张图 {seconds:.2f} 秒" if seconds is not None else "") + "）"
                  + ("最后的网络" if which == "last" else "最好那场的模型") + "起步，继承的是驾驶操作，"
                  "这张图的走线和成绩要重新练出来；设置按第一步的标准")
    print(f"RESULT 已派给 {machine}：任务 {job}（{row['name']}，自己配的，{hours:g} 小时），{origin}。"
          + (f"和标准做法的差别：{'、'.join(changed)}。" if changed else "设置和标准做法一样。")
          + (f"{machine} 的训练位置已占满，这个任务排队等空位后自动开始。"
             if len(waiting) >= farm.capacity(data["workers"][machine]) else ""))
    print(f"几分钟后用 python newmap.py status {row['track']} 看成绩。")


def cmd_chain():
    for number, stage in enumerate(chain_view(), 1):
        print(f"第 {number} 段 {stage['label']}（{stage['key']}）：{stage['goal']}")
        print("  加分：" + "；".join(stage["plus"]))
        print("  扣分：" + "；".join(stage["minus"]))
        print("  练法：" + stage["practice"])
        options = [f"{entry['flag']} {entry['value']:g}" for entry in stage["settings"]] + [entry["flag"] for entry in stage["switches"]]
        print("  设置：" + " ".join(options))


def cmd_stage(key, machine, stage_key, hours, local, kart=0, repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT,
              seed=None, dry_run=False):
    """学习链里的一段，单独派出去。第一段从零开始；后面的段从这张图这辆车目前最快的模型接着练。"""
    stage = chain_stage(stage_key)
    if not stage:
        raise SystemExit(f"学习链里没有“{stage_key}”这一段。能写的有：" + "、".join(
            f"{number}（{entry['key']}，{entry['label']}）" for number, entry in enumerate(CHAIN, 1)))
    row = find_map(key)
    settings = dict(stage["settings"])
    if seed is not None:
        settings["--seed"] = seed
    start, switches = None, list(stage["switches"])
    if stage is not CHAIN[0]:
        start = best_job(row["track"], kart, repeat=repeat, race=race)[1]
        if no_link_of(hub()["jobs"].get(start, {})):
            switches.append(NO_LINK)  # 禁止 Link stays with the model the stage goes on from
    cmd_custom(key, machine, hours, local, kart, start, settings, switches, chain_tag(stage),
               dry_run=dry_run, repeat=repeat, race=race)


def cmd_status(key=""):
    names = {row["track"].lower(): row["name"] for row in maps()}
    shown = 0
    for name, job in hub()["jobs"].items():
        map_id = option(job, "--map", "village_R01")
        if key and map_id.lower() != key.lower():
            continue
        shown += 1
        timed, best = races(name), best_seconds(name)
        stage = "第二步" if continuing(job) else "第一步·跨赛道起步" if borrow_track_of(job) else "第一步"
        if best is None:
            result = "还没有跑完整场的比赛" + (f"（已练 {timed[-1][0]:.2f} 小时）" if timed else "")
        else:
            hours, outcome, seconds = timed[-1]
            result = (f"已练 {hours:.2f} 小时，首次完赛在第 {first_finish(name):.2f} 小时，最好 {best:.2f} 秒，最近一场 "
                      + (f"{seconds:.2f} 秒" if outcome == "finished" else f"没跑完（{outcome}）"))
        print(f"{name:<26}{names.get(map_id.lower(), map_id)}  {stage}{'·禁止 Link' if no_link_of(job) else ''}  {job['worker']}  {status_text(job)}  {result}"
              + ("  （旧规则）" if old_rules(job) else ""))
    if not shown:
        print("没有训练任务。" if not key else f"{key} 还没有训练任务。")


def replay_driver(kart, repeat=None, race=None):
    """Replay name for one kart, race and rhythm; defaults keep the original name."""
    base = f"AI-k{kart}" if kart else "AI"
    return base + (race_options.tag(*race) if race is not None else "") \
        + (frequency.tag(repeat) if repeat is not None else "")


def probe_driver(kart, repeat=None, race=None):
    base = f"AI-probe-k{kart}" if kart else "AI-probe"
    return base + (race_options.tag(*race) if race is not None else "") \
        + (frequency.tag(repeat) if repeat is not None else "")


def replay_repeat(path, marked=None):
    """The rhythm a saved replay was driven at: filename marker, sidecar, then source job name."""
    if marked:
        return int(marked)
    try:
        metadata = json.loads(path.with_suffix(".rules.json").read_text("utf-8"))
    except (OSError, ValueError):
        metadata = {}
    value = metadata.get("repeat") if isinstance(metadata, dict) else None
    if isinstance(value, int) and not isinstance(value, bool) and frequency.valid(value):
        return value
    source = metadata.get("source") if isinstance(metadata, dict) else None
    match = re.search(r"-rpt(\d+)(?:-|$)", source) if isinstance(source, str) else None
    if match and frequency.valid(int(match[1])):
        return int(match[1])
    return frequency.DEFAULT_REPEAT


def replay_race(path, markers=None):
    """The race a saved replay was driven at: sidecar first, then its filename markers."""
    try:
        metadata = json.loads(path.with_suffix(".rules.json").read_text("utf-8"))
    except (OSError, ValueError):
        metadata = {}
    if isinstance(metadata, dict):
        try:
            return race_options.from_row(metadata)
        except ValueError:
            pass
    return race_options.from_markers(markers if markers is not None else race_options.split_markers(path.stem))


def _saved_replays(kart, track, driver, repeat, race=None, probe=False):
    if kart is None:
        base = r"AI(?:-k\d+)?" if not probe else r"AI-probe(?:-k\d+)?"
        glob = f"{track or '*'}_{'AI-probe*' if probe else 'AI*'}_*.ksv"
    else:
        base, glob = re.escape(driver), f"{track or '*'}_{driver}*_*.ksv"
    markers = rf"(?:{race_options.TAG_PATTERN})(?:-{race_options.TAG_PATTERN})*"
    pattern = re.compile(rf"(?P<track>[A-Za-z0-9_]+)_{base}(?P<race>{markers})?"
                         rf"(?:-rpt(?P<repeat>\d+))?_(?P<ms>\d+)\.ksv")
    for path in GHOSTS.glob(glob):
        match = pattern.fullmatch(path.name)
        if not match or (track is not None and match["track"] != track):
            continue
        if repeat is not None and replay_repeat(path, match["repeat"]) != repeat:
            continue
        if race is not None and replay_race(path, race_options.split_markers(match["race"] or "")) \
                != race_options.normalize(*race):
            continue
        yield path, match["track"], int(match["ms"])


def replays(kart=0, track=None, repeat=None, race=None):
    # None lists the union of all karts; the default still means the practice kart only.
    driver = "AI" if kart is None else replay_driver(kart)
    yield from _saved_replays(kart, track, driver, repeat, race)


def probe_replays(kart=0, track=None, repeat=None, race=None):
    """Diagnostic replays are deliberately separate from official AI replays and records."""
    driver = "AI-probe" if kart is None else probe_driver(kart)
    yield from _saved_replays(kart, track, driver, repeat, race, probe=True)


def cmd_probe(key, kart=0, repeat=None, race=race_options.DEFAULT):
    row = find_map(key)
    source = latest_first_checkpoint(row["track"], kart, repeat=repeat, race=race)
    if not source:
        raise SystemExit("这张图还没有已结束的第一步存档（需要先停止或跑完第一步，再生成诊断回放）。")
    if repeat is None:
        repeat = repeat_of(hub()["jobs"][source])
    checkpoint = farm.RUNS / source / "last.pt"
    GHOSTS.mkdir(exist_ok=True)
    driver = probe_driver(kart, repeat, race)
    with tempfile.TemporaryDirectory(prefix="probe-", dir=GHOSTS) as scratch:
        temp, model = Path(scratch) / "replay.tmp", Path(scratch) / "model.pt"
        shutil.copyfile(checkpoint, model)
        race_args = [sys.executable, "-X", "utf8", "-u", str(HERE / "train.py"),
                     "--map", row["track"], "--name", "ghost-probe", "--race", "--races", "1",
                     "--init", str(model), "--ksv", str(temp), "--ksv-name", driver, "--repeat", str(repeat)]
        if kart:
            race_args += ["--kart", str(kart)]
        print(f"用 {source} 的第一步存档生成诊断回放（只看最远跑到哪里）…", flush=True)
        env = {**os.environ, "KART_KSV_PARTIAL": "1", "KART_EVAL_SECONDS": "300"}
        run = subprocess.run(race_args, cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        output = run.stdout + run.stderr
        saved = re.search(r"RESULT ghost saved: .* \(([\d.]+) s\)", output)
        if run.returncode != 0 or not saved or not temp.exists():
            detail = output[-2500:].strip() or f"(诊断子进程没有输出；退出码 {run.returncode})"
            raise SystemExit("没能导出诊断回放：\n" + detail)
        ms = round(float(saved[1]) * 1000)
        final = GHOSTS / f"{row['track']}_{driver}_{ms}.ksv"
        old_replays = list(probe_replays(kart, row["track"], repeat=repeat, race=race))
        temp.replace(final)
        final.with_suffix(".rules.json").write_text(json.dumps({
            "rules": RULES, "kart": kart, "source": source, "repeat": repeat, "diagnostic": True,
            **race_options.fields(race)}), "utf-8")
        for old, _, _ in old_replays:
            if old != final:
                old.unlink(missing_ok=True)
    print(f"RESULT 诊断回放已放好：{final.name}（{ms / 1000:.3f} 秒，来源 {source}）。")


def cmd_probe_delete(key, kart=0, repeat=None, race=race_options.DEFAULT):
    row = find_map(key, trainable=False)
    deleted = 0
    for path, _, _ in list(probe_replays(kart, row["track"], repeat=repeat, race=race)):
        path.unlink(missing_ok=True)
        deleted += 1
    print(f"RESULT 已删除 {deleted} 个诊断回放。" if deleted else "这张图没有诊断回放，不需要删除。")


def cmd_replay(key, kart=0, start=None, repeat=None, race=race_options.DEFAULT):
    """Race a model once on this computer and keep the replay: the map's best model, or the one of 任务 / 任务:last."""
    row = find_map(key)
    data = hub()
    if start:
        source, which, trained = model_of(start, row["track"], kart, data, repeat=repeat, race=race)
        # A replay of "the last race" has to use the weights that evaluation ran
        # with; last.pt has moved on by the time someone clicks it.
        if which == "last" and (farm.RUNS / source / "eval.pt").is_file():
            trained = farm.RUNS / source / "eval.pt"
        if repeat is None:
            repeat = repeat_of(data["jobs"][source])
        seconds = best_seconds(source) if which == "best" else None
    else:
        (seconds, source), which = best_job(row["track"], kart, data, repeat=repeat, race=race), "best"
        if repeat is None:
            repeat = repeat_of(data["jobs"][source])
        trained = farm.RUNS / source / "best.pt"
    GHOSTS.mkdir(exist_ok=True)
    driver = replay_driver(kart, repeat, race)
    model, ghost = GHOSTS / f"{source}-best.tmp.pt", GHOSTS / f"{row['track']}-{driver}-new.tmp"
    shutil.copyfile(trained, model)
    what = "最近一次评测的网络" if which == "last" else "的模型" + (f"（训练时最好 {seconds:.2f} 秒）" if seconds is not None else "")
    print(f"用 {source} {what}在这台电脑上跑一场，大约一分钟（图越长越久）…", flush=True)
    race_args = [sys.executable, "-X", "utf8", "-u", str(HERE / "train.py"), "--map", row["track"], "--name", "ghost-export", "--race", "--races", "1",
                 "--init", str(model), "--ksv", str(ghost), "--repeat", str(repeat)]
    race_args += race_options.cli_args(*race)
    if kart:
        race_args += ["--kart", str(kart)]  # replay must be driven with the same kart physics it was trained on
    # Exporting a full recording on this computer can outlast the trainer's 30 s eval budget.
    # Keep a finite deadline, as for diagnostic recordings, and allow an explicit override.
    env = {**os.environ, "KART_KSV_PARTIAL": "1", "KART_EVAL_SECONDS": os.environ.get("KART_EVAL_SECONDS", "300")}
    run = subprocess.run(race_args, cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    output = run.stdout + run.stderr  # the env server reports the saved file on stderr
    saved = re.search(r"RESULT ghost saved: .* \(([\d.]+) s\)", output)
    if run.returncode != 0 or not saved or not ghost.exists():
        raise SystemExit("没能导出回放：\n" + output[-1500:])
    ms = round(float(saved[1]) * 1000)
    race_result = re.search(r"RESULT map=\S+ laps=\d+ deterministic: outcome=(\w+)", output)
    if not race_result:
        raise SystemExit("回放已生成，但缺少比赛结束状态，无法归类：\n" + output[-1500:])
    if race_result[1] != "finished":
        diagnostic_driver = probe_driver(kart, repeat, race)
        final = GHOSTS / f"{row['track']}_{diagnostic_driver}_{ms}.ksv"
        ghost.replace(final)
        final.with_suffix(".rules.json").write_text(json.dumps({
            "rules": RULES, "kart": kart, "source": source, "repeat": repeat,
            "diagnostic": True, "outcome": race_result[1], **race_options.fields(race),
        }), "utf-8")
        model.unlink(missing_ok=True)
        print(f"RESULT 未完赛，已保存诊断回放：{final.name}（{ms / 1000:.3f} 秒，结束原因 {race_result[1]}）。可以查看完整行驶过程，不计入完赛成绩。")
        return
    # The file has to say the same time, and hold the 7 s countdown before the kart leaves the grid.
    check = subprocess.run(["node", "ksv-info.mjs", str(ghost), row["track"]], cwd=CLIENT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace").stdout
    moved = re.search(r"first moves at stamp \d+, ([\d.]+) s into the file", check)
    if f"time={ms / 1000:.3f} s" not in check or not moved or not 7.0 <= float(moved[1]) <= 8.0:
        raise SystemExit("导出的回放没通过核对（成绩或起步时刻不对），没有放进列表：\n" + check[-600:])
    final = GHOSTS / f"{row['track']}_{driver}_{ms}.ksv"
    ghost.replace(final)
    model.replace(GHOSTS / f"{source}-{ms / 1000:.3f}s.pt")
    final.with_suffix(".rules.json").write_text(json.dumps({
        "rules": RULES, "kart": kart, "source": source, "repeat": repeat, **race_options.fields(race)}), "utf-8")
    print(f"RESULT 回放已放好：{final.name}（{ms / 1000:.3f} 秒）。打开离线网页版 → 单人游戏 → 回放 → 联赛回放，找“{row['name']} {driver}”。")


def player_folder():
    """Where the game keeps its recordings. Documents can be moved to another drive, so Windows is asked for it."""
    if os.environ.get("KART_PLAYER_FOLDER"):  # tests point this at a scratch folder
        return Path(os.environ["KART_PLAYER_FOLDER"])
    if os.name != "nt":  # the game is Windows only: elsewhere this folder does not exist and everything about it finds nothing
        return Path.home() / "Documents" / GAME_FOLDER
    import ctypes
    documents = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, documents)
    return Path(documents.value) / GAME_FOLDER


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def made():
    """Digests of every file made here for the game: what tells them from the player's own recordings."""
    kept = set(json.loads(MADE.read_text("utf-8"))) if MADE.exists() else set()
    return kept | {digest(path) for path in FOR_GAME.rglob("*.ksv")}


def game_recording(track):
    """(the recording the game has for a map or None, the player's own recordings that were moved aside - oldest first)."""
    folder = player_folder()
    current = sorted(folder.glob(f"{track}_*.ksv"))
    aside = sorted(folder.glob(f"{track}_*.ksv.backup*"), key=lambda path: path.stat().st_mtime)
    return (current[0] if current else None), aside


def game_file(row, kart=0, repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT):
    """The fastest AI drive of a map inside the game's own recording of it: (file, its seconds, where the game expects it)."""
    track = row["track"]
    drives = sorted(replays(kart, track, repeat=repeat, race=race), key=lambda replay: replay[2])
    if not drives:
        raise SystemExit(f"当前车型在这张图还没有 AI 回放，先导出回放（python newmap.py replay {track} --kart {kart}）。")
    # The game only takes a recording whose header it wrote itself, so the drive goes into the player's own recording of this map.
    current, aside = game_recording(track)
    host = current or (aside[-1] if aside else None)
    if not host:
        raise SystemExit(f"在 文档\\{GAME_FOLDER} 里没找到这张图的录像（{track}_数字.ksv）。\n"
                         "游戏只认它自己存下的录像的“外壳”：先在游戏里自己跑完一次这张图的计时赛，再来做这一步。")
    target = host.with_name(host.name.split(".ksv")[0] + ".ksv")
    out = (FOR_GAME / track / replay_driver(kart) if kart else FOR_GAME / track) / target.name
    out.parent.mkdir(parents=True, exist_ok=True)
    run = subprocess.run(["node", "ksv-graft.mjs", str(drives[0][0]), str(host), str(out), track], cwd=CLIENT, capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    done = re.search(r"time=([\d.]+) s .* drive kept: true", run.stdout)
    if run.returncode != 0 or not done or not out.exists():
        out.unlink(missing_ok=True)
        raise SystemExit("没能做出游戏用的文件：\n" + re.sub(r"\S*[\\/]", "", (run.stdout + run.stderr)[-600:]))
    MADE.write_text(json.dumps(sorted(made())), "utf-8")
    return out, done[1], target


def cmd_game(key, kart=0, repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT):
    row = find_map(key)
    out, seconds, target = game_file(row, kart, repeat, race)
    kept = game_recording(row["track"])[1]
    print(f"RESULT 已生成：{out.relative_to(HERE.parent.parent)}（{row['name']}，AI {seconds} 秒）。放进游戏：\n"
          f"  1. 打开 文档\\{GAME_FOLDER}，" + (f"你自己的记录已经留过底（{kept[-1].name}），这一步跳过；\n" if kept else
                                              f"把里面原来的 {target.name} 改名留底（比如后面加 .backup），那是你自己的记录；\n") +
          f"  2. 把刚生成的 {out.name} 复制进去" + ("，覆盖里面那个同名文件" if kept else "") + "，文件名不要改；\n"
          "  3. 进游戏，在平时和自己的记录对战的地方，对手就换成 AI 了。\n"
          "想换回自己的记录：删掉复制进去的那个文件，把留底的改回原名。\n"
           f"（这两步也可以让程序做：python newmap.py install {row['track']} --kart {kart}，换回用 restore。）")


def cmd_install(key, kart=0, repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT):
    row = find_map(key)
    out, seconds, target = game_file(row, kart, repeat, race)
    note = "游戏文件夹里原来没有这张图的录像"
    if target.exists():
        if digest(target) == digest(out):
            print(f"RESULT 游戏里放着的已经是这个文件（{row['name']}，AI {seconds} 秒），不用再放。")
            return
        if digest(target) in made():
            note = "原来放着的是之前的 AI 文件，已换成新的"
        else:
            backup = target.with_name(target.name + ".backup")
            if backup.exists() and digest(backup) != digest(target):  # an earlier backup is never written over
                backup = target.with_name(f"{target.name}.backup-{time.strftime('%Y%m%d-%H%M%S')}")
            if not backup.exists():
                shutil.copyfile(target, backup)
            if digest(backup) != digest(target):
                raise SystemExit("给你自己的记录留底没有成功，游戏文件夹里什么都没改。")
            note = f"你自己的记录已留底为 {backup.name}"
    shutil.copyfile(out, target)
    if digest(target) != digest(out):
        raise SystemExit(f"复制进游戏文件夹后核对不一致，请用“换回自己的记录”还原（python newmap.py restore {row['track']}）。")
    print(f"RESULT 已放进游戏：{row['name']} 的对手现在是 AI {seconds} 秒。{note}。进游戏，在平时和自己的记录对战的地方就能和它比。")


def cmd_restore(key):
    row = find_map(key)
    current, aside = game_recording(row["track"])
    if not aside:
        raise SystemExit("没有留底的记录可以换回" + ("：游戏文件夹里现在放着的就是你自己的记录。" if current and digest(current) not in made() else "。"))
    backup = aside[-1]
    target = backup.with_name(backup.name.split(".ksv")[0] + ".ksv")
    if target.exists() and digest(target) != digest(backup) and digest(target) not in made():
        raise SystemExit(f"游戏文件夹里的 {target.name} 不是 AI 文件（可能是你新跑出的记录），没有动它。")
    shutil.copyfile(backup, target)
    if digest(target) != digest(backup):
        raise SystemExit(f"换回后核对不一致：请手动把 {backup.name} 复制一份并改名为 {target.name}。")
    print(f"RESULT 已换回你自己的记录（{target.name}）。留底文件 {backup.name} 还留着。")


def main():
    local = "--local" in sys.argv
    argv = [arg for arg in sys.argv[1:] if arg != "--local"]
    # --kart N selects the kart itemId (0/absent = practice kart V1). Parsed globally so every command can use it.
    kart = 0
    if "--kart" in argv:
        at = argv.index("--kart")
        if at + 1 >= len(argv):
            raise SystemExit("--kart 后面要给车型编号，比如 --kart 1430")
        kart = int(argv[at + 1])
        argv = argv[:at] + argv[at + 2:]
    # --repeat N: physics ticks each decision holds. 2 is 31.25 Hz (the default);
    # 1/2/4/8/16/32/64 are 62.5/31.25/15.625/7.8125/3.90625/1.953125/0.9765625 Hz.
    repeat = frequency.DEFAULT_REPEAT
    if "--repeat" in argv:
        at = argv.index("--repeat")
        if at + 1 >= len(argv):
            raise SystemExit(f"--repeat 后面要给一个 {frequency.MIN_REPEAT} 到 {frequency.MAX_REPEAT} 的整数。")
        try:
            repeat = int(argv[at + 1])
        except ValueError:
            raise SystemExit(f"--repeat 后面要给一个 {frequency.MIN_REPEAT} 到 {frequency.MAX_REPEAT} 的整数。")
        if not frequency.valid(repeat):
            raise SystemExit(f"--repeat 要在 {frequency.MIN_REPEAT} 到 {frequency.MAX_REPEAT} 之间。")
        argv = argv[:at] + argv[at + 2:]
    # --mode / --speed-version / --speed-tier: the race settings every model, driver and replay is isolated by.
    def take_option(name, default):
        if name not in argv:
            return default
        at = argv.index(name)
        if at + 1 >= len(argv):
            raise SystemExit(f"{name} 后面要给一个值。")
        value = argv[at + 1]
        del argv[at:at + 2]
        return value
    try:
        race = race_options.normalize(take_option("--mode", race_options.DEFAULT_MODE),
                                      take_option("--speed-version", race_options.DEFAULT_VERSION),
                                      take_option("--speed-tier", race_options.DEFAULT_TIER),
                                      # --kart-build: the kart's garage build; it isolates results like mode and speed.
                                      checked_build(kart, take_option("--kart-build", "")))
    except ValueError as error:
        raise SystemExit(str(error))
    # --borrow-kart N: explicitly start this kart's step-2 from kart N's fastest model on the same map.
    # Absent = never borrow. Explicit 0 borrows the practice kart.
    borrow_kart = None
    if "--borrow-kart" in argv:
        at = argv.index("--borrow-kart")
        if at + 1 >= len(argv):
            raise SystemExit("--borrow-kart 后面要给车型编号，比如 --borrow-kart 0")
        borrow_kart = int(argv[at + 1])
        argv = argv[:at] + argv[at + 2:]
    from_first = None
    if "--from-first" in argv:
        at = argv.index("--from-first")
        if at + 1 >= len(argv):
            raise SystemExit("--from-first 后面要给最近一次第一步的任务名。")
        from_first = argv[at + 1]
        argv = argv[:at] + argv[at + 2:]
    command, *rest = argv or [""]
    seed = None
    if command in (*HOURS, "stage") and "--seed" in rest:
        at = rest.index("--seed")
        if at + 1 >= len(rest):
            raise SystemExit("--seed 后面要给一个 0 到 999999 的整数。")
        try:
            seed = int(rest[at + 1])
        except ValueError:
            raise SystemExit("--seed 后面要给一个 0 到 999999 的整数。")
        if not 0 <= seed <= 999_999:
            raise SystemExit("--seed 要在 0 到 999999 之间。")
        rest = rest[:at] + rest[at + 2:]
    if from_first is not None and (command != "next" or borrow_kart is not None):
        raise SystemExit("--from-first 只用于第二步，且不能同时借其他车型。")
    if command == "list" and len(rest) <= 1:
        cmd_list(*rest)
    elif command == "check" and len(rest) == 1:
        cmd_check(rest[0])
    elif command == "machines" and not rest:
        cmd_machines()
    elif command == "chain" and not rest:
        cmd_chain()
    elif command == "stage" and len([word for word in rest if word != "--dry-run"]) in (3, 4):
        if borrow_kart is not None:
            raise SystemExit("stage 不跨车型借模型：跨车借走线用 next 加 --borrow-kart。")
        dry_run, rest = "--dry-run" in rest, [word for word in rest if word != "--dry-run"]
        cmd_stage(rest[0], rest[1], rest[2], float(rest[3]) if len(rest) == 4 else 1.0, local, kart, repeat, race, seed,
                  dry_run)
    elif command == "drill":
        flying = "--flying" in rest
        parts = [a for a in rest if a != "--flying"]
        entropy = None
        if "--entropy" in parts:
            at = parts.index("--entropy")
            if at + 1 >= len(parts):
                raise SystemExit("--entropy 后面要给一个数，比如 --entropy 0.05")
            entropy = float(parts[at + 1])
            parts = parts[:at] + parts[at + 2:]
        if len(parts) in (3, 4):
            cmd_drill(parts[0], parts[1], int(parts[2]), float(parts[3]) if len(parts) == 4 else 1.0, local, flying, entropy,
                      kart, repeat, race)
        else:
            raise SystemExit(__doc__)
    elif command == "custom":
        if borrow_kart is not None:
            raise SystemExit("custom 不跨车型借模型：跨车借走线用 next 加 --borrow-kart。")
        kinds = {name: kind for name, _, kind, *_ in KNOBS}
        settings, switches, parts, chosen, words = {}, [], [], {"--from": None, "--tag": "", "--ksv-reference": None}, iter(rest)
        for word in words:
            if word in kinds or word in chosen:
                value = next(words, None)
                if value is None:
                    raise SystemExit(f"{word} 后面要给一个值。")
                if word in chosen:
                    chosen[word] = value
                    continue
                try:
                    settings[word] = kinds[word](value)
                except ValueError:
                    raise SystemExit(f"{word} 后面要给一个{'整数' if kinds[word] is int else '数'}，现在是 {value}。")
            elif word in [name for name, *_ in SWITCHES]:
                switches.append(word)
            elif word.startswith("--") and word not in ("--queue", "--dry-run", "--cross-track"):
                raise SystemExit(f"custom 不认识 {word}。能设置的有：{' '.join([*kinds, *(name for name, *_ in SWITCHES)])}")
            else:
                parts.append(word)
        flags, parts = [word for word in parts if word.startswith("--")], [word for word in parts if not word.startswith("--")]
        if len(parts) not in (2, 3):
            raise SystemExit(__doc__)
        cmd_custom(parts[0], parts[1], float(parts[2]) if len(parts) == 3 else 1.0, local, kart, chosen["--from"], settings, switches,
                   chosen["--tag"], "--queue" in flags, "--dry-run" in flags, repeat, race, chosen["--ksv-reference"],
                   "--cross-track" in flags)
    elif command in HOURS and len(rest) in (2, 3):
        if borrow_kart == kart and not race_options.build_of(race):
            raise SystemExit("借给自己没意义：--borrow-kart 要填别的车型编号。")
        cmd_train(command, rest[0], rest[1], float(rest[2]) if len(rest) == 3 else HOURS[command],
                  local, kart, borrow_kart, from_first, seed, repeat, race)
    elif command == "status" and len(rest) <= 1:
        cmd_status(*rest)
    elif command == "replay" and (len(rest) == 1 or len(rest) == 3 and rest[1] == "--job"):
        cmd_replay(rest[0], kart, rest[2] if len(rest) == 3 else None, repeat, race)
    elif command == "probe" and len(rest) == 1:
        cmd_probe(rest[0], kart, repeat, race)
    elif command == "probe-delete" and len(rest) == 1:
        cmd_probe_delete(rest[0], kart, repeat, race)
    elif command in ("game", "install") and len(rest) == 1:
        {"game": cmd_game, "install": cmd_install}[command](rest[0], kart, repeat, race)
    elif command == "restore" and len(rest) == 1:
        cmd_restore(rest[0])
    elif command == "stop" and len(rest) == 1:
        farm.ask({"cmd": "stop", "job": rest[0]})
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
