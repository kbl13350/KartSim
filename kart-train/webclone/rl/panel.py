"""训练面板：一个只在这台电脑上打得开的网页，点按钮完成 newmap.py 的全部步骤。

  python panel.py            打开面板（桌面上的“卡丁车AI训练面板”做的就是这件事）；关掉这个窗口面板就停，训练不受影响
  python panel.py --port 8791 --no-browser   在另一个端口再开一个面板（改面板时试用，不碰正在用的那个）

Every button runs newmap.py, so the page and the command line do the same thing. The page adds what a command
line cannot show: the progress curves, and a replay drawn over the player's own drive.
"""
import hashlib
import gzip
import importlib.util
import json
import math
import os
import re
import secrets
import signal
import socket
import statistics
import subprocess
import sys
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
import time
import webbrowser
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import config
import appearance
import native_engine
import autopilot as autopilot_plans
import coach as coach_ai
import newmap  # noqa: E402  (puts webclone/farm on the path)
import frequency
import kart_build
import race_options
import farm  # noqa: E402
import finish_stats
import fingering
import fingering_sim
import model_import
import diagnostics
import environment_check
import setup_env
import panel_updates
import process_lifetime
import spectate
import ksv_library
import ksv_reference
import demos
import demo_review
from replay_library import ReplayLibrary
from viewer_build import build as build_viewers
sys.path.append(str(HERE.parent / "live"))
import live as live_tools

DEFAULT_PORT = config.PANEL_PORT
PORT = DEFAULT_PORT
STARTED = time.time()
TRACK_IMG = HERE / "track-img"  # unpacked xt_trackCard previews, served at /img/<track id>
KART_IMG = HERE / "kart-img"  # native garage card renders, served at /kart-img/<kart id>.webp
KART_RARITY = config.API / "kart-rarity.json"  # itemTable uniqueLevel for kart name colors
LIVE_PORT = config.LIVE_PORT  # unified offline driving page: manual / AI / trajectory playback
WORKER_DASHBOARD_PORT = config.WORKER_DASHBOARD_PORT
WEB_PORT = LIVE_PORT  # old panel actions use the same page and account
COUNTDOWN = 7.0  # seconds every recording spends on the grid before START
SILENT = 120  # seconds without a word after which a training computer counts as gone
PAGE = HERE / "panel.html"
PAGE_CSS = HERE / "panel.css"
PAGE_CORE = HERE / "panel-core.js"
PAGE_API = HERE / "panel-api.js"
PAGE_APPEARANCE = HERE / "panel-appearance.js"
PAGE_UPDATES = HERE / "panel-updates.js"
PAGE_NOTES = HERE / "panel-notes.js"
PAGE_CATALOG = HERE / "panel-catalog.js"
PAGE_TASK_SETUP = HERE / "panel-task-setup.js"
PAGE_NOVICE = HERE / "panel-novice.js"
PAGE_COACH = HERE / "panel-coach.js"
PAGE_REPLAYS = HERE / "panel-replays.js"
PAGE_SPECTATE = HERE / "panel-spectate.js"
PAGE_DEMOS = HERE / "panel-demos.js"
PAGE_JS = HERE / "panel.js"
RACE_INDEX = config.RACE_VIEWER / "index.html"
RACE_STYLE = config.RACE_VIEWER / "style.css"
RACE_BUNDLE = config.CACHE / "workspace" / "race" / "viewer.js"
MAP_BUNDLE = config.CACHE / "workspace" / "maps" / "viewer.js"
OWN_ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
KNOB_NAMES = {flag: label for flag, label, *_ in newmap.KNOBS}
HIDDEN_SETTINGS = {"--shortcut-reward", "--shortcut-penalty", "--shortcut-practice", "--shortcut-walls",
                   "--equal-branch-progress"}


def visible_setting(flag):
    return flag not in HIDDEN_SETTINGS and not flag.startswith("--shortcut-")


def job_repeat(job):
    try:
        repeat = int(newmap.option(job, "--repeat", str(frequency.DEFAULT_REPEAT)))
    except (TypeError, ValueError):
        return frequency.DEFAULT_REPEAT
    return repeat if frequency.valid(repeat) else frequency.DEFAULT_REPEAT


def job_race(job):
    return newmap.race_of(job)


def request_race(body):
    """Read the page's race fields, defaulting to 个人 · 国服 · 标准 with the stock kart.

    ``build`` is the selected kart's garage build (改装): it is checked against what that kart's garage allows,
    so a build never reaches a training job, a driver or a replay of a kart that could not have it.
    """
    try:
        build = body.get("build")
        if build:
            build = newmap.checked_build(int(body.get("kart") or 0), build)
        return race_options.normalize(body.get("mode"), body.get("speedVersion"), body.get("speedTier"), build)
    except (TypeError, ValueError) as error:
        raise ValueError(str(error)) from None


def query_race(query):
    """Read the same race fields from a GET query, falling back to the default race."""
    try:
        return race_options.from_row(query)
    except ValueError:
        return race_options.DEFAULT


def row_race(row):
    """The race a job, driver or task row was made for; a row from before a field existed has its default."""
    return race_options.from_row(row, race_options.DEFAULT)


RECENT = 10  # timed races the job table's median looks back over
TASKS, CACHE, LOCK = {}, {}, threading.Lock()
STAMP_CACHE, STAMP_LOCK = {}, threading.Lock()
STAMP_FUTURES = {}
STAMP_TTL = 5.0
KSV_RESULTS, KSV_LOCK = {}, threading.Lock()
KEYS_LOCK = threading.Lock()
SPECTATE_LOCK = threading.Lock()
SECTION_LOCK = threading.Lock()
SERVICE_STARTUP = {"state": "idle", "text": ""}
SERVICE_LOCK = threading.Lock()
LIVE_LOCK = threading.Lock()
ENVIRONMENT_LOCK = threading.Lock()
ENVIRONMENT_STATUS = {"state": "idle", "items": [], "setup": ""}
ENVIRONMENT_STARTED = 0.0
REPLAY_LOCK = threading.Lock()
REPLAY_LIBRARY = None
MAP_VIEWER_LOCK = threading.Lock()
MAP_VIEWER_HANDLER = None
AUTOPILOT = None
AUTOPILOT_LOCK = threading.Lock()
AUTOPILOT_WATCHING = False  # only the panel that owns the background services follows plans
COACH = None
COACH_LOCK = threading.Lock()
# What the AI coach may change between two trainings. Everything that needs a place on the track picked by hand
# (start section, local wall penalty), a reference file (KSV rewards) or is hidden from the page stays out.
COACH_KNOBS = ("--gauge-reward", "--mini-boost-reward", "--low-speed-exceed-reward", "--wall-penalty",
               "--wall-speed-penalty", "--entropy", "--lr", "--official")
COACH_SWITCHES = ("--explore", "--finish-drift-guard", "--flying-start")
COACH_HISTORY = 10  # earlier trainings of the same map and kart the coach is told about


def replay_node():
    bundled = config.TOOLS / "node" / ("node.exe" if os.name == "nt" else "bin/node")
    return str(bundled) if bundled.is_file() else shutil.which("node")


def replay_library():
    global REPLAY_LIBRARY
    with REPLAY_LOCK:
        if REPLAY_LIBRARY is None:
            node = replay_node()
            if not node:
                raise ValueError("找不到 Node.js，请先完成项目安装")
            REPLAY_LIBRARY = ReplayLibrary(config.LOCAL / "replays", node)
        return REPLAY_LIBRARY


def map_viewer_handler():
    global MAP_VIEWER_HANDLER
    with MAP_VIEWER_LOCK:
        if MAP_VIEWER_HANDLER is None:
            spec = importlib.util.spec_from_file_location("panel_map_viewer", config.MAP_VIEWER / "serve.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            MAP_VIEWER_HANDLER = module.make_handler(config.ROOT.resolve(), MAP_BUNDLE, {}, "village_R01")
        return MAP_VIEWER_HANDLER


def live_export():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{LIVE_PORT}/ai/race-export", timeout=2) as response:
            if response.status != 200:
                return None
            payload = json.loads(response.read(32 * 1024 * 1024 + 1))
            return payload if isinstance(payload, dict) and payload.get("format") == "kart-ai-live-trajectory-v1" \
                and isinstance(payload.get("ticks"), list) and len(payload["ticks"]) > 0 else None
    except (OSError, ValueError, urllib.error.URLError):
        return None


def live_status():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{LIVE_PORT}/ai/status", timeout=1) as response:
            data = json.loads(response.read(1024 * 1024))
            race = data.get("race") if isinstance(data, dict) else None
            available = bool(data.get("available") and isinstance(race, dict) and isinstance(race.get("ticks"), int)
                             and race["ticks"] > 0)
            return {**data, "available": available} if isinstance(data, dict) else {"available": False}
    except (OSError, ValueError, urllib.error.URLError):
        return {"available": False}


def live_export_filename(data):
    race = data.get("race") if isinstance(data, dict) else None
    race = race if isinstance(race, dict) else {}
    kart = race.get("kart") if isinstance(race.get("kart"), dict) else {}
    pet = race.get("flyingPet") if isinstance(race.get("flyingPet"), dict) else {}

    def safe_part(value, fallback):
        part = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "")).strip("_-")
        return part or fallback

    track = safe_part(race.get("trackId"), "unknown-map")
    try:
        race_tag = race_options.tag(race.get("mode"), race.get("speedVersion"), race.get("speedTier"), race.get("build"))
    except ValueError:
        race_tag = ""
    kart_id = safe_part(kart.get("itemId", 0), "0")
    try:
        seconds = float(race.get("raceMs")) / 1000
    except (TypeError, ValueError):
        seconds = 0
    time_part = f"{seconds:.3f}" if math.isfinite(seconds) and seconds >= 0 else "unknown-time"
    pet_id = pet.get("itemId")
    pet_part = f"Pet{safe_part(pet_id, 'unknown')}" if pet.get("equipped") and pet_id is not None else \
        "Fly" if pet.get("equipped") else "NoFly"
    timing = data.get("timing") if isinstance(data, dict) else None
    timing = timing if isinstance(timing, dict) else {}
    try:
        repeat = int(timing.get("repeat", race.get("repeat", frequency.DEFAULT_REPEAT)))
    except (TypeError, ValueError):
        repeat = frequency.DEFAULT_REPEAT
    return f"{track}_k{kart_id}_{pet_part}_{time_part}{race_tag.replace('-', '_')}{frequency.tag(repeat, '_')}.json"


def model_export(name, which):
    """Download a checkpoint already synced to the hub, without changing the training job."""
    if which not in ("best", "last"):
        raise ValueError("请选择最快模型或最后模型。")
    jobs = hub_data()["jobs"]
    if not farm.NAME.fullmatch(name) or name in (".", "..") or name not in jobs:
        raise FileNotFoundError("没有这个训练任务，请刷新面板后再试。")
    path = farm.RUNS / name / f"{which}.pt"
    if not path.resolve().is_relative_to(farm.RUNS.resolve()):
        raise FileNotFoundError("没有这个任务的模型。")
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise FileNotFoundError("这个模型尚未保存或同步到控制端，请稍后再试。") from None
    job = jobs[name]
    imported = job.get("imported", {})
    track = re.sub(r"[^A-Za-z0-9_-]", "_", newmap.option(job, "--map", "village_R01"))
    races = newmap.races(name)
    seconds = None
    if which == "best":
        # The displayed RACE time is rounded; best= retains the full recorded precision.
        log = farm.RUNS / name / "log.txt"
        exact = re.findall(r"\|\s*best=([\d.]+)(?=\s|$)", log.read_text("utf-8", "replace")) if log.exists() else []
        times = [float(value) for value in exact]
        times += [value for _, outcome, value in races if outcome == "finished"] if not times else []
        seconds = min((value for value in times if math.isfinite(value) and value > 0), default=None)
    elif races and races[-1][1] == "finished":
        seconds = races[-1][2]
    if imported.get("which") == which:
        seconds = imported.get("seconds")
    score = f"{seconds:.3f}" if seconds is not None and math.isfinite(seconds) and seconds > 0 else \
        "unfinished" if which == "last" and races else "unknown"
    repeat = job_repeat(job)
    race = job_race(job)
    return data, f"{track}-k{newmap.kart_of(job)}{race_options.tag(*race)}{frequency.tag(repeat)}-{which}-{score}.pt"


class KeysExportBusy(Exception):
    """Another fingering export is still driving its race."""


def keys_export(name):
    """Drive one task's best model once and return that race as the per-tick key file ("指法 JSON").

    It is the same faithful single-kart race as the best-score replay, written in the format the offline
    driving page exports and replays; the training job and its checkpoints are only read.
    """
    if not isinstance(name, str):
        raise ValueError("请选择训练任务。")
    model, _ = model_export(name, "best")
    row = next((candidate for candidate in jobs(hub_data()) if candidate["name"] == name), None)
    if row is None:
        raise FileNotFoundError("没有这个训练任务，请刷新面板后再试。")
    if not KEYS_LOCK.acquire(blocking=False):
        raise KeysExportBusy("另一份指法正在生成，请等它完成后再试。")
    try:
        seconds = job_best_seconds(row)
        try:
            laps = int(newmap.find_map(row["map"], trainable=False).get("laps") or 2)
        except SystemExit as error:  # newmap reports an unknown map the command-line way
            raise ValueError(str(error)) from None
        track_name = next((item.get("name", row["map"]) for item in newmap.maps()
                           if item["track"].lower() == row["map"].lower()), row["map"])
        config.LOCAL.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="job-keys-", dir=config.LOCAL) as scratch:
            scratch = Path(scratch)
            snapshot, driver, output = scratch / "best.pt", scratch / "driver.json", scratch / "keys.json"
            snapshot.write_bytes(model)  # a copy: training may replace the file meanwhile
            export_task_driver(snapshot, driver, row["map"], track_name, laps, row["kart"], name,
                               seconds if seconds is not None else 0.0, row_race(row))
            done = subprocess.run([
                sys.executable, "-X", "utf8", "-u", str(config.BENCH / "race_probe.py"),
                "--driver", str(driver), "--out", str(scratch / "race.json"), "--seconds", f"{JOB_REPLAY_SECONDS:g}",
                "--racers", "1", "--no-collisions", "--no-slipstream", "--no-catchup", "--faithful",
                "--trajectory", str(output),
            ], cwd=config.BENCH, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            if done.returncode != 0 or not output.is_file():
                detail = (done.stdout + done.stderr).strip()[-1200:]
                raise RuntimeError("指法没有生成成功。" + (f"\n{detail}" if detail else ""))
            data = json.loads(output.read_text("utf-8"))
    finally:
        KEYS_LOCK.release()
    race = data.get("race") if isinstance(data, dict) else None
    # The file names the game's track: a virtual training map (air walls) is exported as the track it is built on.
    if not isinstance(race, dict) or not fingering.is_fingering(data) \
            or str(race.get("trackId", "")).lower() != newmap.virtual_walls.base_track(row["map"]).lower():
        raise RuntimeError("生成的指法文件格式不对，没有导出。")
    problems = fingering.standard_problems(data)
    if problems:  # never hand out a file the game's AI 榜 or another tool of this repository would refuse
        raise RuntimeError("生成的指法不符合指法标准，没有导出：" + "；".join(problems))
    if race.get("state") != "finished":
        raise ValueError("最好模型这一场没有跑完，没有导出指法。可先在“成绩分析”里生成回放查看原因。")
    data["model"] = {**(data.get("model") if isinstance(data.get("model"), dict) else {}),
                     "job": name, "checkpoint": "best.pt", "checkpointSha256": hashlib.sha256(model).hexdigest(),
                     "trainingSeconds": seconds}
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), live_export_filename(data)


# 玩家示范复盘: an AI job's best model driven once, as a 指法 dict: {job: (best.pt's stamp, the file)}. Driving it takes a
# node process and some seconds, and a review may be asked for again and again; a new best model is driven anew.
JOB_FINGERING = {}


def job_fingering(name):
    version = stamp(farm.RUNS / name / "best.pt")
    hit = JOB_FINGERING.get(name)
    if hit and hit[0] == version:
        return hit[1]
    data = json.loads(keys_export(name)[0])
    JOB_FINGERING[name] = (version, data)
    return data


def demo_rows(track=""):
    """The 玩家示范 library as the page lists it: every demonstration, or one map's."""
    kart_names = {entry["id"]: entry["name"] for entry in karts()}
    rows = demos.listing(track=track or None)
    map_names = track_labels() if rows else {}
    for row in rows:
        row["kartName"] = kart_names.get(row["kart"], row["kartName"] or f"车型 {row['kart']}")
        # the page writes the track id where it has no name for the map; the panel's track table has one
        row["trackName"] = map_names.get(row["track"].lower()) or row["trackName"] or row["track"]
    # The AI jobs a demonstration can be compared with: finished models of its map (a virtual-wall map is the map
    # it is built on), the fastest first.
    wanted, targets = {row["track"].lower() for row in rows}, {}
    for job in jobs(hub_data()) if wanted else []:
        base = newmap.virtual_walls.base_track(job["map"]).lower()
        if base in wanted and job["model"] and job["best"] is not None:
            targets.setdefault(base, []).append({"job": job["name"], "kart": job["kart"], "best": job["best"],
                                                 "kartName": kart_names.get(job["kart"], f"车型 {job['kart']}"),
                                                 "frequency": job["frequency"], "oldRules": job["oldRules"],
                                                 "noLink": bool(job.get("noLink"))})
    for found in targets.values():
        found.sort(key=lambda entry: entry["best"])
    return {"demos": rows, "targets": targets, "folder": str(demos.FOLDER)}


def demo_review_of(name, job=None, other=None):
    """One demonstration against an AI job's best run (`job`) or against another demonstration (`other`), by corner."""
    first = demos.load(name)
    info = demos.summary(first)
    track = info["track"]
    notes = []
    if job:
        row = next((candidate for candidate in jobs(hub_data()) if candidate["name"] == job), None)
        if row is None:
            raise ValueError("没有这个训练任务，请刷新面板后再试。")
        if newmap.virtual_walls.base_track(row["map"]).lower() != track.lower():
            raise ValueError(f"这个任务练的是 {row['map']}，示范是 {track}：要选同一张图的任务。")
        second, names = job_fingering(job), ("你", "AI")
        against = {"job": job, "kart": row["kart"], "seconds": row["best"]}
    elif other:
        if other == name:
            raise ValueError("要选另一份示范来对比。")
        second, names = demos.load(other), ("这一场", "另一场")
        against = {"demo": other, **{key: demos.summary(second)[key] for key in ("kart", "seconds")}}
    else:
        raise ValueError("请选择要对比的 AI 任务或另一份示范。")
    theirs = demos.summary(second)
    if theirs["track"].lower() != track.lower():
        raise ValueError(f"两场不是同一张图（{track} 和 {theirs['track']}）。")
    if theirs["laps"] != info["laps"]:
        raise ValueError(f"两场圈数不同（{info['laps']} 圈和 {theirs['laps']} 圈）。")
    if theirs["kart"] != info["kart"] or theirs["build"] != info["build"]:
        notes.append("两场不是同一辆车（或改装不同）：速度上的差别有一部分来自车，走线、漂移和喷气的位置仍然可以比。")
    if (theirs["region"], theirs["speed"], theirs["personalNitro"]) != (info["region"], info["speed"], info["personalNitro"]):
        notes.append("两场的速度档或模式不同，用时不能直接比。")
    try:
        doc = track_sections(next(entry["track"] for entry in tracks() if entry["track"].lower() == track.lower()))
    except StopIteration:
        raise ValueError(f"面板的赛道表里没有 {track}，不能按路程对比。") from None
    result = demo_review.review(first, second, doc, names)
    result.update(text=demo_review.text(result), demo={"file": name, **info}, against=against, notes=notes)
    return result


def demo_action(body):
    """玩家示范: compare one by corner, or delete one."""
    action = body.get("action")
    try:
        if action == "demo-delete":
            demos.delete(body.get("demo"))
            return {"ok": True, "text": "已删除这份示范。"}
        review = demo_review_of(body.get("demo"), body.get("job") or None, body.get("other") or None)
        return {"ok": True, "text": review["text"], "review": review}
    except KeysExportBusy as error:
        return {"ok": False, "text": str(error)}
    except subprocess.TimeoutExpired:
        return {"ok": False, "text": "让 AI 跑一场用来对比时超时了，请稍后重试。"}
    except (ValueError, FileNotFoundError, RuntimeError, OSError) as error:
        return {"ok": False, "text": str(error)}


def demo_upload(payload):
    """A 指法 file the user picks becomes a demonstration: any finished race that carries the kart's state of every tick."""
    try:
        data = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        raise ValueError("文件不是有效的 JSON。") from None
    reason = demos.problem(data)
    if reason:
        raise ValueError(reason)
    name = demos.save(data, player_only=False)
    return {"ok": True, "file": name, **demos.summary(data),
            "text": f"已存入玩家示范：{name}"
                    + ("" if demos.summary(data)["player"] else "（文件没有标明是玩家自己开的，按你的选择收下）")}


def fingering_file(payload, mode):
    """指法标准 for one uploaded file: a report (mode check), or the standard / slimmed file to download.

    A file recorded with the automatic dual booster (自动双喷) gets the booster-key taps written into it before it is
    handed out: the game's AI 榜 turns 自动双喷 off, and without the taps the kart leaves the line there.

    Returns (JSON-able report, None, None) for check, else (file bytes, download name, what was done to the file)."""
    if not payload or len(payload) > 32 * 1024 * 1024:
        raise ValueError("指法文件为空或超过 32 MB。")
    try:
        source = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        raise ValueError("文件不是有效的 UTF-8 JSON。") from None
    if mode == "check":
        report = fingering.describe(source, len(payload))
        if report.get("standard"):
            # The size of the slimmed file; the few taps a file recorded with 自动双喷 still gets do not change it.
            sized = {**source, "race": {**source["race"], "dualBoostAuto": False}}
            report["coreBytes"] = len(fingering.encode(fingering.core(sized)))
        return report, None, None
    if not fingering.is_fingering(source):
        raise ValueError("请选择指法 JSON（kart-ai-live-trajectory-v1）。")
    standard, note = fingering.upgrade(source), ""
    if fingering.dual_boost_auto(standard):
        try:
            standard, summary = fingering_sim.dual_boost_taps(standard)
        except RuntimeError as error:
            raise ValueError(str(error)) from None
        note = fingering_sim.taps_text(summary)
    stem = Path(live_export_filename(standard)).stem  # named like the export it came from (track, kart, time)
    result = standard if mode == "standard" else fingering.core(standard)
    return fingering.encode(result), f"{stem}-{'标准' if mode == 'standard' else '精简'}.json", note


def ksv_node():
    bundled = config.TOOLS / "node" / ("node.exe" if os.name == "nt" else "node")
    return str(bundled) if bundled.is_file() else shutil.which("node")


KSV_REFERENCES = farm.STATE / "ksv-references"
KSV_REFERENCE_ID = re.compile(r"[0-9a-f]{12}")


def ksv_reference_make(payload, track, filename):
    """Validate one KSV of this map and store the compact reference the trainer reads (KSV 路线学习)."""
    if not payload or len(payload) > 32 * 1024 * 1024:
        raise ValueError("KSV 文件为空或超过 32 MB。")
    if track not in {row["track"] for row in tracks()}:
        raise ValueError("这张地图不能训练，请刷新面板后重试。")
    node = ksv_node()
    if not node:
        raise RuntimeError("找不到 Node.js，请重新运行项目安装程序后再试。")
    import train
    base_track = newmap.virtual_walls.base_track(track)
    train.prepare(track)
    with tempfile.TemporaryDirectory(prefix="kart-ksv-ref-") as scratch_name:
        scratch = Path(scratch_name)
        source, stamps_path = scratch / "reference.ksv", scratch / "stamps.json"
        source.write_bytes(payload)
        info = subprocess.run([node, "ksv-info.mjs", str(source), base_track, str(stamps_path)],
                              cwd=newmap.CLIENT, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)
        if info.returncode:
            raise ValueError("这个文件读不出来，它可能不是 KSV 录像。")
        found_track = re.search(r"\btrack=(\S+)", info.stdout)
        found_time = re.search(r"\btime=([0-9.]+) s", info.stdout)
        found_stamps = re.search(r"\bstamps=(\d+)", info.stdout)
        found_player = re.search(r'\bplayer=("(?:[^"\\]|\\.)*")', info.stdout)
        if not found_track or not found_time or not found_stamps:
            raise ValueError("KSV 读取结果不完整，请重新导出后再试。")
        if found_track.group(1).lower() != base_track.lower():
            raise ValueError(f"这份 KSV 是 {found_track.group(1)} 的，不是当前地图 {base_track}。")
        if int(found_stamps.group(1)) < 10:
            raise ValueError("KSV 里的采样点太少，无法作为参考。")
        try:
            stamps = json.loads(stamps_path.read_text("utf-8"))
        except (OSError, ValueError):
            raise ValueError("KSV 的轨迹读不出来，请重新导出后再试。") from None
    name = Path(str(filename or "")).name or "reference.ksv"
    reference = ksv_reference.build(base_track, name, round(float(found_time.group(1)) * 1000), stamps,
                                    track_sections(track)["sections"])
    try:
        reference["player"] = json.loads(found_player.group(1)) if found_player else ""
    except ValueError:
        reference["player"] = ""
    ident = hashlib.sha256(payload).hexdigest()[:12]
    KSV_REFERENCES.mkdir(parents=True, exist_ok=True)
    saved = KSV_REFERENCES / f"{ident}.json"
    temporary = saved.with_name(saved.name + ".tmp")
    temporary.write_text(json.dumps(reference, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(saved)
    return {"ok": True, **ksv_reference_summary(ident, reference), "track": base_track,
            "stamps": reference["stampCount"], "progress": reference["finishProgress"], "points": len(reference["line"])}


def ksv_reference_choices(track):
    """The KSV library's single-driver recordings of this map, fastest first: what a reference can be picked from."""
    base = newmap.virtual_walls.base_track(str(track or "")).lower()
    names = {entry["id"]: entry["name"] for entry in karts()}
    rows = []
    for entry in ksv_library.scan()["entries"]:
        if (not entry.get("ok") or entry.get("duplicateOf") or str(entry.get("track", "")).lower() != base
                or entry.get("playerCount") != 1):
            continue
        driver = entry["participants"][0]
        rows.append({"path": entry["path"], "name": entry["name"], "player": driver.get("name") or "",
                     "kart": driver.get("kart"), "kartName": names.get(driver.get("kart"), ""),
                     "seconds": entry.get("bestSeconds")})
    rows.sort(key=lambda row: (row["seconds"] is None, row["seconds"] or 0, row["name"]))
    return {"ok": True, "choices": rows}


def ksv_reference_summary(ident, reference):
    """What the page shows of a stored reference."""
    return {"id": ident, "name": reference.get("source") or "reference.ksv", "player": reference.get("player") or "",
            "time": (reference.get("timeMs") or 0) / 1000, "starts": len(reference.get("starts") or [])}


def ksv_reference_stored(ident):
    """The stored reference with this id, or None."""
    if not isinstance(ident, str) or not KSV_REFERENCE_ID.fullmatch(ident):
        return None
    try:
        reference = json.loads((KSV_REFERENCES / f"{ident}.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return reference if isinstance(reference, dict) else None


def ksv_reference_of(job):
    """The reference a job trains with: {id, name, player, time, starts}, or None."""
    match = re.fullmatch(r"ksv-ref-([0-9a-f]{12})\.json", newmap.option(job, "--ksv-reference", "") or "")
    if not match:
        return None
    reference = cached(("ksv_reference", match.group(1)), stamp(KSV_REFERENCES / f"{match.group(1)}.json"),
                       lambda: ksv_reference_stored(match.group(1)))
    return ksv_reference_summary(match.group(1), reference or {})


def ksv_host(track, folder, kart=None):
    if not isinstance(track, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", track):
        raise ValueError("指法里的赛道编号无效。")
    hosts = sorted(path for path in Path(folder).glob(f"{track}_*.ksv")
                   if re.fullmatch(re.escape(track) + r"_\d+\.ksv", path.name))
    if not hosts:
        raise FileNotFoundError(f"游戏里还没有《{track}》的计时赛记录。请先在游戏里跑完一次这张图，再回来转换。")
    if kart is not None:
        node = ksv_node()
        if not node:
            raise RuntimeError("找不到 Node.js，请重新运行项目安装程序。")
        for host in hosts:
            info = subprocess.run([node, "ksv-info.mjs", str(host), track], cwd=newmap.CLIENT, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=30)
            if not info.returncode and ksv_equipment_kart(info.stdout) == kart:
                return host
        raise ValueError("这张图没有同车型的官服录像。请先在游戏里用这辆车跑完一次该赛道的计时赛。")
    return hosts[0]


def install_ksv(data, target):
    target = Path(target)
    backup = target.with_name(target.name + ".backup")
    if backup.exists() and newmap.digest(backup) != newmap.digest(target):
        backup = target.with_name(f"{target.name}.backup-{time.strftime('%Y%m%d-%H%M%S')}")
    if not backup.exists():
        shutil.copyfile(target, backup)
    if newmap.digest(backup) != newmap.digest(target):
        raise RuntimeError("原录像留底核对失败，玩家资料没有改动。")
    temporary = target.with_name(target.name + ".tmp")
    try:
        temporary.write_bytes(data)
        if hashlib.sha256(temporary.read_bytes()).hexdigest() != hashlib.sha256(data).hexdigest():
            raise RuntimeError("新录像写入核对失败，玩家资料没有改动。")
        temporary.replace(target)
        if newmap.digest(target) != hashlib.sha256(data).hexdigest():
            raise RuntimeError("安装后核对失败，请用同目录的 .backup 文件还原原录像。")
    finally:
        temporary.unlink(missing_ok=True)
    return backup


def ksv_equipment_kart(output):
    match = re.search(r"^equipment\s+(\{.*\})\s*$", output, re.MULTILINE)
    if not match:
        return None
    try:
        equipment = json.loads(match.group(1))
    except ValueError:
        return None
    kart = equipment.get("kart") if isinstance(equipment, dict) else None
    return kart if isinstance(kart, int) and not isinstance(kart, bool) else None


def ksv_graft(drive, host, output, track, kart):
    node = ksv_node()
    if not node:
        raise RuntimeError("找不到 Node.js，请重新运行项目安装程序。")
    info = subprocess.run([node, "ksv-info.mjs", str(host), track], cwd=newmap.CLIENT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=30)
    if info.returncode or ksv_equipment_kart(info.stdout) != kart:
        raise ValueError("这张图的官服录像不是同一车型。请先在游戏里用这辆车跑完一次该赛道的计时赛。")
    graft = subprocess.run([node, "ksv-graft.mjs", str(drive), str(host), str(output), track], cwd=newmap.CLIENT,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    if graft.returncode or not output.is_file() or "drive kept: true" not in graft.stdout:
        raise RuntimeError("录像完整性核对没有通过，未生成 KSV。")
    info = subprocess.run([node, "ksv-info.mjs", str(output), track], cwd=newmap.CLIENT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=30)
    seconds = re.search(r"\btime=([\d.]+) s", info.stdout)
    if info.returncode or not seconds or ksv_equipment_kart(info.stdout) != kart:
        raise RuntimeError("生成的 KSV 无法重新读取，未安装文件。")
    return output.read_bytes(), host.name, f"赛道 {track}，车型 {kart}，录像用时 {seconds[1]} 秒。"


def best_ksv_source(name):
    if not isinstance(name, str):
        raise ValueError("请选择训练任务。")
    model, filename = model_export(name, "best")
    job = hub_data()["jobs"][name]
    track, kart = newmap.option(job, "--map", "village_R01"), newmap.kart_of(job)
    host = ksv_host(track, newmap.player_folder(), kart)
    return model, filename, job, track, kart, host


def best_ksv_export(task, name, source):
    if not KSV_LOCK.acquire(blocking=False):
        return {"ok": False, "text": "另一个 KSV 正在制作，请等它完成后再试。"}
    try:
        model, _, job, track, kart, host = source
        with tempfile.TemporaryDirectory(prefix="kart-best-ksv-") as scratch_name:
            scratch = Path(scratch_name)
            checkpoint, drive = scratch / "best.pt", None
            checkpoint.write_bytes(model)
            repeat = newmap.repeat_of(job)
            race = job_race(job)
            for path, _, ms in sorted(newmap.replays(kart, track, repeat=repeat, race=race), key=lambda row: row[2]):
                saved_model = newmap.GHOSTS / f"{name}-{ms / 1000:.3f}s.pt"
                rules = path.with_suffix(".rules.json")
                if not saved_model.is_file() or hashlib.sha256(saved_model.read_bytes()).digest() != hashlib.sha256(model).digest():
                    continue
                try:
                    metadata = json.loads(rules.read_text("utf-8")) if rules.is_file() else {}
                except (OSError, ValueError):
                    continue
                if metadata.get("source") == name and metadata.get("rules") == newmap.RULES and not metadata.get("diagnostic") \
                        and metadata.get("repeat", repeat) == repeat:
                    drive = path
                    break
            if drive is None:
                drive = scratch / "drive.ksv"
                command = [sys.executable, "-X", "utf8", str(HERE / "train.py"), "--race", "--races", "1",
                           "--map", track, "--kart", str(kart), "--init", str(checkpoint), "--name", str(scratch / "race"),
                           "--ksv", str(drive), "--ksv-look", str(host), "--device", "cpu", "--torch-threads", "1",
                           "--inference-threads", "1", "--repeat", newmap.option(job, "--repeat", "2"),
                           *race_options.cli_args(*race)]
                for flag in ("--equal-branch-progress", "--no-finish-drift-guard"):
                    if flag in job.get("args", []):
                        command.append(flag)
                node = ksv_node()
                if not node:
                    raise RuntimeError("找不到 Node.js，请重新运行项目安装程序。")
                env = {**os.environ, "PATH": str(Path(node).parent) + os.pathsep + os.environ.get("PATH", ""),
                       "PYTHONIOENCODING": "utf-8", "KART_EVAL_SECONDS": "300", "KART_KSV_PARTIAL": "0"}
                result = subprocess.run(command, cwd=HERE, capture_output=True, text=True, encoding="utf-8",
                                        errors="replace", timeout=600, env=env)
                if result.returncode or "deterministic: outcome=finished" not in result.stdout or not drive.is_file():
                    raise RuntimeError("最佳模型本次未能完整生成录像，未改动玩家资料。可先用任务行的“回放 · 最好模型”查看原因。")
            data, filename, details = ksv_graft(drive, host, scratch / "game.ksv", track, kart)
        with LOCK:
            KSV_RESULTS[task["id"]] = (data, filename)
            for old in list(KSV_RESULTS)[:-6]:
                del KSV_RESULTS[old]
            task["download"] = "/api/ksv-best-download?id=" + task["id"]
        return {"ok": True, "text": f"{name}：最佳模型 KSV 已准备好。{details}文件用时以录像为准，可能与训练时显示的成绩略有不同。"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "text": "最佳模型制作录像超时，未改动玩家资料。请稍后重试。"}
    finally:
        KSV_LOCK.release()


def ksv_convert(payload, install=False):
    """Convert one public trajectory JSON and optionally install it beside the game's recording."""
    if not payload or len(payload) > 32 * 1024 * 1024:
        raise ValueError("指法文件为空或超过 32 MB。")
    try:
        source = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        raise ValueError("文件不是有效的 UTF-8 JSON。") from None
    if not isinstance(source, dict) or source.get("format") != "kart-ai-live-trajectory-v1":
        raise ValueError("请选择 AI 指法或自己跑过的本地重放 JSON。")
    race = source.get("race") if isinstance(source.get("race"), dict) else {}
    track = race.get("trackId", "")
    kart = race.get("kart", {}).get("itemId") if isinstance(race.get("kart"), dict) else None
    if isinstance(kart, bool) or not isinstance(kart, int) or kart < 0:
        raise ValueError("指法里的车型编号无效。")
    folder = newmap.player_folder()
    host = ksv_host(track, folder, kart)
    node = ksv_node()
    if not node:
        raise RuntimeError("找不到 Node.js。请重新运行项目安装程序后再试。")
    client, bench = newmap.CLIENT, config.BENCH
    with tempfile.TemporaryDirectory(prefix="kart-ksv-") as scratch_name:
            scratch = Path(scratch_name)
            source_path, drive_path, output_path = scratch / "trajectory.json", scratch / "drive.ksv", scratch / "result.ksv"
            source_path.write_bytes(payload)
            sources = ["trajectory-to-ksv.ts", "kartenv.ts", "ksv.ts", "kart-profile.ts", "kart-build.ts", "route-shortcuts.ts",
                       "stationary-roads.ts", "rail-config.ts", "action-space.ts", "finish-context.ts",
                       "obstacle-scene.ts", "virtual-walls.mjs"]
            for name in sources:
                source_file, target_file = bench / name, client / name
                if not source_file.is_file():
                    raise FileNotFoundError(f"转换程序缺少文件：{source_file.name}")
                if not target_file.exists() or target_file.read_bytes() != source_file.read_bytes():
                    shutil.copyfile(source_file, target_file)
            trajectory_source, trajectory_target = config.LIVE / "live-trajectory.ts", client / "live-trajectory.ts"
            if not trajectory_target.exists() or trajectory_target.read_bytes() != trajectory_source.read_bytes():
                shutil.copyfile(trajectory_source, trajectory_target)
            build = subprocess.run([node, "esbuild-bench.mjs", "trajectory-to-ksv.ts", "trajectory-to-ksv.mjs"], cwd=client,
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            if build.returncode:
                raise RuntimeError("准备 KSV 转换程序失败，请重新运行安装程序后再试。")
            convert = subprocess.run([node, "trajectory-to-ksv.mjs", str(source_path), str(host), f"{track}-track.1s", str(drive_path)],
                                     cwd=client, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            if convert.returncode or not drive_path.is_file():
                raise ValueError((convert.stderr or convert.stdout).strip()[-600:] or "指法无法完成这张地图，未生成 KSV。")
            data, filename, details = ksv_graft(drive_path, host, output_path, track, kart)
            if install:
                install_ksv(data, folder / filename)
            return data, filename, details


def listening(port):
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def running_panel_state(port):
    """Return ready, stale, legacy, foreign or unknown for a panel port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/panel-health", timeout=2) as response:
            health = json.load(response)
    except urllib.error.HTTPError as error:
        return "legacy" if error.code == 404 else "unknown"
    except (OSError, ValueError, urllib.error.URLError):
        return "unknown"
    if health.get("application") != config.PANEL_APPLICATION:
        return "foreign"
    if health.get("contract") != config.PANEL_CONTRACT:
        return "stale"
    return "ready"


def _command_matches_panel(command, port):
    text = str(command or "").replace("\\", "/").lower()
    script = str(HERE / "panel.py").replace("\\", "/").lower()
    relative = str((HERE / "panel.py").relative_to(config.ROOT)).replace("\\", "/").lower()
    if script not in text and relative not in text:
        return False
    # The launchers start the panel without --port: that one listens on the default port.
    named = re.search(r"--port\s+(\d+)(?:\s|$)", text)
    return int(named[1]) == int(port) if named else int(port) == DEFAULT_PORT


def _command_matches_live(command, port):
    text = str(command or "").replace("\\", "/").lower()
    scripts = [str(config.LIVE / name).replace("\\", "/").lower() for name in ("serve-live.py", "live.py")]
    return any(script in text for script in scripts) \
        and re.search(rf"--port\s+{int(port)}(?:\s|$)", text) is not None


def _listener_processes(port):
    """Return the listener and its parent, when their command lines are readable."""
    if os.name == "nt":
        script = (
            f"$c = Get-NetTCPConnection -LocalPort {int(port)} -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; "
            "if ($c) { $p = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $c.OwningProcess); "
            "$q = if ($p) { Get-CimInstance Win32_Process -Filter ('ProcessId=' + $p.ParentProcessId) }; "
            "@($p, $q) | Where-Object { $_ } | Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress }"
        )
        try:
            result = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8)
        except (OSError, subprocess.SubprocessError):
            return []
        if result.returncode != 0 or not result.stdout.strip():
            return []
        try:
            items = json.loads(result.stdout)
        except ValueError:
            return []
        items = [items] if isinstance(items, dict) else items
        return [{"pid": int(item["ProcessId"]), "parent": int(item.get("ParentProcessId") or 0),
                 "command": item.get("CommandLine") or ""} for item in items if item.get("ProcessId")]

    lsof = shutil.which("lsof")
    if not lsof:
        return []
    try:
        result = subprocess.run([lsof, "-nP", f"-iTCP:{int(port)}", "-sTCP:LISTEN", "-t"],
                                capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    processes = []
    for pid in (line.strip() for line in result.stdout.splitlines() if line.strip().isdigit()):
        try:
            ps = subprocess.run(["ps", "-p", pid, "-o", "ppid=,command="],
                                capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            continue
        parts = ps.stdout.strip().split(None, 1)
        if len(parts) == 2:
            processes.append({"pid": int(pid), "parent": int(parts[0]), "command": parts[1]})
    return processes


def stop_stale_panel(port):
    """Stop only a panel whose command line points at this checkout and port."""
    targets = []
    for process in _listener_processes(port):
        if process["pid"] not in targets and _command_matches_panel(process["command"], port):
            targets.append(process["pid"])
    targets = [pid for pid in targets if pid > 4 and pid != os.getpid()]
    if not targets:
        return False
    for pid in targets:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=5)
            else:
                os.kill(pid, 15)
        except (OSError, subprocess.SubprocessError):
            pass
    for _ in range(40):
        if not listening(port):
            return True
        time.sleep(0.25)
    return False


def stop_live():
    """Stop only this checkout's offline-driving listener, never a foreign program on the same port."""
    targets = []
    for process in _listener_processes(LIVE_PORT):
        if process["pid"] not in targets and _command_matches_live(process["command"], LIVE_PORT):
            targets.append(process["pid"])
    targets = [pid for pid in targets if pid > 4 and pid != os.getpid()]
    if not targets:
        if not listening(LIVE_PORT):
            return {"ok": True, "text": "离线驾驶没有在运行。"}
        return {"ok": False, "text": "离线驾驶端口被其他程序占用，无法确认是本项目的服务，未执行关闭。"}
    for pid in targets:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=5)
            else:
                os.kill(pid, signal.SIGTERM)
        except (OSError, subprocess.SubprocessError):
            pass
    for _ in range(40):
        if not listening(LIVE_PORT):
            return {"ok": True, "text": "离线驾驶已关闭。"}
        time.sleep(0.25)
    return {"ok": False, "text": "离线驾驶没有在 10 秒内退出，请稍后重试。"}


def live_control(action):
    if action == "live-stop":
        return stop_live()
    stopped = stop_live()
    if not stopped["ok"]:
        return stopped
    result = launch("live")
    if result.get("ok"):
        result["text"] = "离线驾驶已重新启动，会重新读取最新 AI 司机。" + result["text"]
    return result


def panel_assets_ready(port):
    """A running panel from before the asset split lacks these routes."""
    for path in ("/panel.css", "/panel.js"):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=2) as response:
                if response.status != 200 or not response.read(1):
                    return False
        except (OSError, ValueError, urllib.error.URLError):
            return False
    return True


def _environment_hub_home():
    try:
        import panel_services
        return panel_services.admin({"cmd": "workers"}).get("home", "")
    except Exception:
        return ""


def _environment_worker_online():
    try:
        record = hub_data().get("workers", {}).get(socket.gethostname(), {})
        return time.time() - record.get("seen", 0) < SILENT and bool(record.get("approved"))
    except Exception:
        return False


def _environment_service_probe(port):
    worker_port = WORKER_DASHBOARD_PORT
    paths = {worker_port: "/health", LIVE_PORT: "/ai/ping"}
    path = paths.get(port)
    if not path:
        return ""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=1) as response:
            body = response.read(4096).decode("utf-8", "replace")
            if port == worker_port and response.status == 200 and body.strip() == "ok":
                return "本机 worker 状态页正在使用"
            if port == LIVE_PORT and response.status == 200 and '"server"' in body and "kart-ai-live" in body:
                return "本项目离线驾驶正在使用"
    except (OSError, ValueError, urllib.error.URLError):
        pass
    return ""


def _environment_setup_output():
    try:
        result = subprocess.run([sys.executable, str(config.WEBCLONE / "setup_env.py"), "--check"], cwd=config.ROOT,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        return (result.stdout + result.stderr).strip()
    except (OSError, subprocess.SubprocessError) as error:
        return f"无法读取：{error}"


def _run_environment_check():
    global ENVIRONMENT_STARTED
    try:
        result = environment_check.collect(config.ROOT, setup_env, listening, _environment_hub_home,
                                           _environment_worker_online, setup_output=_environment_setup_output(),
                                           service_probe=_environment_service_probe,
                                           ports=(farm.PORT, WORKER_DASHBOARD_PORT, LIVE_PORT))
        with ENVIRONMENT_LOCK:
            ENVIRONMENT_STATUS.update(state="ready", items=result["items"], setup=result["setup"], updated=result["updated"])
    except Exception as error:
        with ENVIRONMENT_LOCK:
            ENVIRONMENT_STATUS.update(state="ready", items=[{"name": "环境检查", "status": "warn",
                "detail": f"无法读取：{error}", "fix": False}], setup="", updated=time.time())
    finally:
        ENVIRONMENT_STARTED = time.time()


def environment_status():
    global ENVIRONMENT_STARTED
    with ENVIRONMENT_LOCK:
        status = dict(ENVIRONMENT_STATUS)
        age = time.time() - float(status.get("updated", 0) or 0)
        running = status.get("state") == "checking"
    if running:
        return status
    if status.get("state") == "ready" and age < 60:
        return status
    with ENVIRONMENT_LOCK:
        if ENVIRONMENT_STATUS.get("state") != "checking":
            ENVIRONMENT_STATUS["state"] = "checking"
            threading.Thread(target=_run_environment_check, daemon=True, name="panel-environment-check").start()
        return dict(ENVIRONMENT_STATUS)


# Port probes wait for a refused connection on Windows. Keep the last result
# for a few seconds and refresh it in the background so overview never waits.
PROBES = ThreadPoolExecutor(max_workers=4, thread_name_prefix="panel-probe")
PORT_PROBE_TTL = 3.0
PORT_STATUS, PORT_STATUS_LOCK = {}, threading.Lock()
LIVE_STATUS = {"value": {"available": False}, "checked": 0.0, "future": None}
LIVE_STATUS_LOCK = threading.Lock()
DRIVER_INVENTORY = {"version": None, "value": [], "future": None}
DRIVER_INVENTORY_LOCK = threading.Lock()


def _port_probe_done(port, future):
    try:
        value = bool(future.result())
    except Exception:
        value = False
    with PORT_STATUS_LOCK:
        entry = PORT_STATUS.setdefault(port, {"value": False, "checked": 0.0, "future": None})
        entry.update(value=value, checked=time.monotonic(), future=None)


def port_status(port):
    """Return the latest port result and schedule a refresh when it expires."""
    now = time.monotonic()
    future = None
    with PORT_STATUS_LOCK:
        entry = PORT_STATUS.setdefault(port, {"value": False, "checked": 0.0, "future": None})
        if now - entry["checked"] >= PORT_PROBE_TTL and entry["future"] is None:
            future = PROBES.submit(listening, port)
            entry["future"] = future
        value = entry["value"]
    if future is not None:
        future.add_done_callback(lambda done, checked_port=port: _port_probe_done(checked_port, done))
    return value


def cached_live_status(live):
    """Read the live page status in the background; its endpoint can be slow while loading."""
    if not live:
        return {"available": False}
    now = time.monotonic()
    future = None
    with LIVE_STATUS_LOCK:
        if now - LIVE_STATUS["checked"] >= PORT_PROBE_TTL and LIVE_STATUS["future"] is None:
            future = PROBES.submit(live_status)
            LIVE_STATUS["future"] = future
        value = LIVE_STATUS["value"]
    if future is not None:
        def done(result):
            try:
                status = result.result()
            except Exception:
                status = {"available": False}
            with LIVE_STATUS_LOCK:
                LIVE_STATUS.update(value=status, checked=time.monotonic(), future=None)
        future.add_done_callback(done)
    return value


def lan_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))  # sends nothing: it only picks the network card that faces the LAN
            return probe.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def stamp(path):
    key = str(path)
    now = time.monotonic()
    future = None
    with STAMP_LOCK:
        hit = STAMP_CACHE.get(key)
        if hit and now - hit[0] < STAMP_TTL:
            return hit[1]
        if hit and key not in STAMP_FUTURES:
            future = PROBES.submit(_read_stamp, path)
            STAMP_FUTURES[key] = future
    if future is not None:
        def done(result, expected=future, cache_key=key):
            try:
                value = result.result()
            except OSError:
                value = None
            with STAMP_LOCK:
                if STAMP_FUTURES.get(cache_key) is expected:
                    STAMP_CACHE[cache_key] = (time.monotonic(), value)
                    STAMP_FUTURES.pop(cache_key, None)

        future.add_done_callback(done)
        return hit[1]
    try:
        value = _read_stamp(path)
    except OSError:
        value = None
    with STAMP_LOCK:
        STAMP_CACHE[key] = (now, value)
    return value


def _read_stamp(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


def cached(key, version, make):
    """make() once per version of a file: logs and recordings are read again only after they changed."""
    with LOCK:
        hit = CACHE.get(key)
    if hit and hit[0] == version:
        return hit[1]
    value = make()
    with LOCK:
        CACHE[key] = (version, value)
    return value


def hub_data():
    path = farm.STATE / "hub.json"
    for _ in range(3):  # the hub may be in the middle of writing it
        try:
            data = json.loads(path.read_text("utf-8"))
            CACHE["hub"] = data
            return {**data, "jobs": {**data["jobs"], **model_import.imported_jobs(farm.STATE, farm.RUNS)}}
        except FileNotFoundError:
            break
        except (OSError, ValueError):
            time.sleep(0.05)
    data = CACHE.get("hub", {"workers": {}, "jobs": {}})
    return {**data, "jobs": {**data["jobs"], **model_import.imported_jobs(farm.STATE, farm.RUNS)}}


def tracks():
    return cached("maps", (stamp(newmap.MAPS), newmap.virtual_walls.stamp()),
                  lambda: [row for row in newmap.maps() if row["trainable"]])


def section_read_error(result):
    lines = (result.stderr or result.stdout).strip().splitlines()
    reason = next((line.strip() for line in lines if line.lstrip().startswith("Error:")), "未知错误")
    return RuntimeError(f"赛道位置读取失败，请重试（{reason}）")


def track_sections(track):
    """Read-only course map, with ids and safe starts from the actual training environment."""
    row = next(row for row in tracks() if row["track"] == track)
    client, bench = newmap.CLIENT, HERE.parent / "bench"
    sources = ["action-space.ts", "finish-context.ts", "kart-profile.ts", "kart-build.ts", "kartenv.ts", "kartrl.ts",
               "route-shortcuts.ts",
               "stationary-roads.ts", "rail-config.ts", "track-sections.ts", "rho-extract.ts", "obstacle-scene.ts",
               "race-telemetry.ts", "weak-spots.ts", "no-link.ts", "virtual-walls.mjs"]
    track_file = client / f"{newmap.virtual_walls.base_track(row['track'])}-track.1s"
    dependencies = [client / "src/resources/track-course-graph.ts", client / "src/resources/track-model-admission.ts",
                    client / "kart-profiles.json", config.SITE / "__p3553" / "resources"]
    version = (tuple(stamp(bench / name) for name in sources), stamp(track_file), tuple(stamp(p) for p in dependencies))

    def read():
        # Different browser tabs may ask at the same time; never bundle over a file another call is running.
        with SECTION_LOCK:
            import train
            train.ensure_kart_profiles()
            for name in sources:
                source, target = bench / name, client / name
                if not target.exists() or target.read_bytes() != source.read_bytes():
                    target.write_bytes(source.read_bytes())
            for entry in ("track-sections", "rho-extract"):
                bundle = client / f"{entry}.mjs"
                if bundle.exists() and bundle.stat().st_mtime_ns >= max(
                        p.stat().st_mtime_ns for p in [*(client / name for name in sources), *dependencies]):
                    continue
                result = subprocess.run(["node", "esbuild-bench.mjs", f"{entry}.ts", f"{entry}.mjs"], cwd=client,
                                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
                if result.returncode:
                    raise RuntimeError("赛道位置图准备失败，请重试")
            base_track = newmap.virtual_walls.base_track(track)
            if not track_file.exists():
                result = subprocess.run(["node", "rho-extract.mjs", base_track, "track.1s", track_file.name], cwd=client,
                                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
                if result.returncode:
                    raise RuntimeError("赛道文件读取失败，请重试")
            result = subprocess.run(["node", "track-sections.mjs", base_track, track_file.name, "practiceV1-param.xml"], cwd=client,
                                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            if result.returncode:
                raise section_read_error(result)
            return json.loads(result.stdout)
    return cached(("sections", track), version, read)


def section_problem(track, settings):
    """Reject silent random-start fallback and numeric ranges that would do nothing."""
    start = settings.get("--start-section", -1)
    penalty = settings.get("--local-wall-penalty", 0)
    low, high = (settings.get(name, -1) for name in ("--local-section-start", "--local-section-end"))
    if start == low == high == -1 and penalty == 0:
        return None
    course = track_sections(track)
    by_id = {row["id"]: row for row in course["sections"]}
    for value in (start, low, high):
        if value != -1 and value not in by_id:
            return "选中的赛道位置不存在，请在赛道图上重新选择。"
    if start != -1 and by_id[start]["start"] is None:
        return "这个位置不能安全地中途起步，请在赛道图上换一个位置。"
    if low != -1 and high != -1 and low > high:
        return "加罚范围的起始编号大于结束编号，请查看高亮范围后重新选择。"
    if penalty > 0 and (low == -1 or high == -1):
        return "请在赛道图上选齐加罚范围的起点和终点。"
    return None


def kart_rarity():
    """Rarity level (0-7) per kart from the client itemTable's uniqueLevel; missing entries stay unknown."""
    if not KART_RARITY.is_file():
        return {}

    def read():
        try:
            rows = json.loads(KART_RARITY.read_text("utf-8")).get("rarity", {})
            return {str(key): value for key, value in rows.items()
                    if isinstance(value, int) and not isinstance(value, bool)}
        except (OSError, ValueError, AttributeError):
            return {}
    return cached("kart-rarity", stamp(KART_RARITY), read)


KART_BUILDS_RETRY = {"after": 0.0}


def kart_builds_file():
    """kart-builds.json next to the game client, exported on first use; None when it cannot be made here."""
    path = newmap.CLIENT / "kart-builds.json"
    if time.monotonic() >= KART_BUILDS_RETRY["after"]:
        try:
            return kart_build.ensure_catalog(newmap.CLIENT, config.BENCH)
        except (OSError, RuntimeError) as error:
            # Every overview poll comes through here: say it once and try again in ten minutes.
            KART_BUILDS_RETRY["after"] = time.monotonic() + 600
            print(f"WARNING {error}", flush=True)
    return path if path.is_file() else None


def karts():
    """Karts that can actually be trained: those with bundled physics, plus the practice kart (itemId 0).

    Read from the same sources the offline garage uses. Cached by file stamp; the default entry is always first.
    ``grade`` is the catalog's engineGrade, the game's own generation marker. ``build`` says what the kart's
    garage lets it change (parts, strengthening, cube); a kart without it can only be trained stock.
    """
    catalog = config.API / "api_shop_catalog.json"
    data_dir = config.CLIENT / "src" / "physics" / "data"
    builds = kart_builds_file()

    def read():
        profiles = newmap.CLIENT / "kart-profiles.json"
        profile_data = json.loads(profiles.read_text("utf-8"))["profiles"] if profiles.is_file() else {}
        ready = set(profile_data) if profiles.is_file() else None
        physics = set()
        for path in data_dir.glob("vehicle-physics-*.csv"):
            with path.open(encoding="utf-8-sig") as handle:
                next(handle, None)
                for line in handle:
                    cols = line.strip().split(",")
                    if len(cols) >= 2 and cols[1] in ("4", "7"):
                        physics.add(cols[0])
        rarity = kart_rarity()
        rows = [{"id": 0, "name": "练习用卡丁车 V1", "grade": profile_data.get("0", {}).get("engineGrade"),
                 "rarity": rarity.get("0")}]
        try:
            shop = json.loads(catalog.read_text("utf-8"))
            for item in shop.get("items", []):
                if item.get("kind") == "kart" and str(item.get("itemId")) in physics \
                        and (ready is None or str(item.get("itemId")) in ready):
                    row = {"id": item["itemId"], "name": item.get("name", f"车型 {item['itemId']}"),
                           "grade": item.get("engineGrade"), "type": item.get("kartType"),
                           "rarity": rarity.get(str(item["itemId"]))}
                    able = kart_build.kart_capability(newmap.CLIENT, row["id"], row["grade"], row["name"])
                    if able:
                        # Only what differs from "nothing special" goes to the page: 1500 rows travel together.
                        row["build"] = {key: value for key, value in able.items()
                                        if value and value != [False, False, False, False]}
                    rows.append(row)
        except (OSError, ValueError):
            pass
        return rows
    return cached("karts", (stamp(catalog), stamp(newmap.CLIENT / "kart-profiles.json"), stamp(builds) if builds else None,
                            stamp(KART_RARITY) if KART_RARITY.is_file() else None,
                            tuple(stamp(p) for p in data_dir.glob("vehicle-physics-*.csv"))), read)


def race_tracks():
    """Every map the game races on, trainable or not: a track the game's track table gives no lap count is no race map."""
    return cached("races", (stamp(newmap.MAPS), newmap.virtual_walls.stamp()),
                  lambda: [row for row in newmap.maps()
                           if not any(blocker.startswith("no-lap-count") for blocker in row["blockers"])])


def static_version():
    catalog = config.API / "api_shop_catalog.json"
    profiles = newmap.CLIENT / "kart-profiles.json"
    physics = newmap.CLIENT / "src" / "physics" / "data"
    builds = kart_builds_file()
    return hashlib.sha256(repr((stamp(newmap.MAPS), newmap.virtual_walls.stamp(), stamp(catalog), stamp(profiles),
                                stamp(builds) if builds else None,
                                stamp(KART_RARITY) if KART_RARITY.is_file() else None,
                                tuple((path.name, stamp(path)) for path in physics.glob("vehicle-physics-*.csv")))).encode()).hexdigest()[:16]


def static_catalog():
    version = static_version()
    rows = race_tracks()

    def notes(row):
        if not row.get("trainable"):
            return []
        # road-descriptor was a parser limitation this admission fixed, not a
        # track feature worth warning about on the tile.
        return [newmap.blocker_label(blocker) for blocker in row.get("relaxedBlockers", [])
                if blocker.split(":")[0] != "road-descriptor"]

    maps = [{"track": row["track"], "name": row.get("name", ""), "laps": row.get("laps"),
             "kind": newmap.KINDS.get(row.get("gameType"), row.get("gameType", "")),
             "trainable": bool(row.get("trainable")),
             "why": "" if row.get("trainable") else newmap.why_not(row),
             "notes": notes(row)} for row in rows]
    # The option tables of the 改装 editor (parts, cube functions, 迅 skills) come from the game's own library.
    return {"version": version, "maps": maps, "karts": karts(),
            "builds": kart_build.catalog(newmap.CLIENT).get("tables") or {}}


def pace(name, job):
    """How fast a run simulates, from the last line of its progress.csv; None before its first round.

    speedup: game seconds driven per real second, all its karts together; driven: hours of driving so far;
    nextRace: seconds until its next timed race, at the pace of its rounds so far.
    """
    path = farm.RUNS / name / "progress.csv"

    def read():
        try:
            lines = path.read_text("utf-8").splitlines()
            last = dict(zip(lines[0].split(","), lines[-1].split(",")))
            return float(last["fps"]), float(last["decisions"]), int(last["round"]), float(last["hours"])
        except (OSError, ValueError, KeyError, IndexError):  # not written yet, or caught mid-line
            return None
    found = cached(("pace", name), stamp(path), read)
    if not found or not found[2]:
        return None
    fps, decisions, rounds, hours = found
    tick = int(newmap.option(job, "--repeat", "2")) * 0.016  # game seconds one decision covers
    every = int(newmap.option(job, "--eval-every", "20"))
    return {"speedup": round(fps * tick), "driven": round(decisions * tick / 3600, 1), "hours": hours,
            "nextRace": round((every - rounds % every) * hours * 3600 / rounds),
            "updated": path.stat().st_mtime if path.exists() else None}


def jobs(data):
    rows = []
    evolution_chains = {}
    map_names = None  # read once, and only when a job names another track
    for name, job in data["jobs"].items():
        races = cached(("races", name), stamp(farm.RUNS / name / "log.txt"), lambda: newmap.races(name))
        collisions = cached(("collisions", name), stamp(farm.RUNS / name / "log.txt"),
                            lambda: newmap.race_collision_counts(name))
        finished = [seconds for _, outcome, seconds in races if outcome == "finished"]
        seed = newmap.option(job, "--seed")
        try:
            seed = int(seed)
        except (TypeError, ValueError):
            seed = None
        # What the job runs with that the standard step of its kind would not have given it.
        settings = {flag: value for flag, value in newmap.settings_of(job).items() if visible_setting(flag)}
        switches = [flag for flag, *_ in newmap.SWITCHES if flag in job["args"] and visible_setting(flag)]
        repeat = job_repeat(job)
        race = job_race(job)
        extras = ([f"{KNOB_NAMES[flag]} {value:g}" for flag, value in settings.items() if flag != "--seed"]
                  + [label for flag, label, *_ in newmap.SWITCHES if flag in switches])
        if repeat != frequency.DEFAULT_REPEAT:
            extras.append(f"操作频率 {frequency.label(repeat)}")
        if race[:3] != race_options.DEFAULT:
            extras.append(f"比赛设置 {race_options.label(*race[:3])}")
        if race_options.build_of(race):
            extras.append(f"改装 {kart_build.label(race_options.build_of(race))}")
        # The level a job drives at now: one race is a draw, and its best race is the luckiest of all its draws.
        recent = [seconds for _, outcome, seconds in races[-RECENT:] if outcome == "finished"]
        status = newmap.status_of(job)
        live_pace = pace(name, job) if status in farm.ACTIVE else None
        run_log = farm.RUNS / name / "log.txt"
        resources = cached(("finish_resources", name), stamp(run_log),
                           lambda: finish_stats.resource_stats(run_log, RECENT))
        finish_mode = cached(("finish_mode", name),
                             (stamp(farm.RUNS / name / "config.json"), stamp(run_log), tuple(job["args"])),
                             lambda: finish_stats.training_mode(farm.RUNS / name, job))
        try:
            evolution = spectate.evolution_count(name, data, evolution_chains)
        except ValueError:
            evolution = 0
        reference = ksv_reference_of(job)
        if reference:
            # How far the job's best race is from the recording it learns from (another kart's time is only a guide).
            best = min(finished, default=None)
            gap = "" if best is None or not reference["time"] else (
                f"，最好成绩还差 {best - reference['time']:.2f} 秒" if best > reference["time"]
                else f"，最好成绩已快过它 {reference['time'] - best:.2f} 秒")
            extras.append(f"KSV 参考 {reference['name']}（{reference['time']:.3f} 秒{gap}）")
        borrow_track = newmap.borrow_track_of(job)
        if borrow_track:
            map_names = track_labels() if map_names is None else map_names
            extras.append(f"跨赛道起步：{track_label(borrow_track, map_names)} 的模型")
        rows.append({"name": name, "map": newmap.option(job, "--map", "village_R01"), "kart": newmap.kart_of(job),
                     "repeat": repeat, "frequency": frequency.label(repeat), "ksvReference": reference,
                     "mode": race[0], "speedVersion": race[1], "speedTier": race[2],
                     "build": race_options.build_of(race),
                     "buildLabel": kart_build.label(race_options.build_of(race)) if race_options.build_of(race) else "",
                     "speed": race_options.label(*race[:3]),
                     "stage": 2 if newmap.continuing(job) else 1,
                     # 跨赛道起步: the other track this run's start was trained on; its own first finished timed race
                     # (hours into the run) is what it is compared by with a from-scratch run of the same map.
                     "borrowTrack": borrow_track or None,
                     # 禁止 Link: the job trains, and its model is driven, with the Link guard (bench/no-link.ts).
                     "noLink": newmap.no_link_of(job),
                     "firstFinish": next((hours for hours, outcome, _ in races if outcome == "finished"), None),
                     "machine": job["worker"], "status": status, "statusText": "已导入" if job.get("imported") else newmap.status_text(job),
                     "error": job.get("error"),
                     "imported": job.get("imported"),
                     "started": job.get("started"), "ended": job.get("ended"),
                     "active": status in farm.ACTIVE, "planned": float(newmap.option(job, "--hours", "1")),
                      "hours": live_pace["hours"] if live_pace else (races[-1][0] if races else 0.0),
                      "best": min(finished, default=None), "races": races, "collisions": collisions,
                     "finishMode": finish_mode, "resources": resources,
                     "model": stamp(farm.RUNS / name / "best.pt") is not None, "extras": extras, "seed": seed,
                     "evolution": evolution,
                     "last": stamp(farm.RUNS / name / "last.pt") is not None, "settings": settings, "switches": switches,
                     "init": newmap.option(job, "--init"), "start": newmap.start_of(job, data["jobs"]),
                     "recent": {"median": round(statistics.median(recent), 3) if recent else None, "finished": len(recent),
                                "races": len(races[-RECENT:])},
                      "oldRules": newmap.old_rules(job),
                      "pace": live_pace, "lastUpdate": stamp(run_log)[0] / 1e9 if stamp(run_log) else None})
    return rows


def overview_job(row, kart_names, map_names):
    """The compact task preview shared by current and history pages."""
    result = {key: row.get(key) for key in (
        "name", "map", "kart", "machine", "status", "statusText", "active", "planned",
        "hours", "best", "seed", "started", "ended", "stage", "recent", "collisions", "resources",
        "oldRules", "model", "last", "imported", "extras", "finishMode", "repeat", "frequency", "error",
        "mode", "speedVersion", "speedTier", "build", "buildLabel", "speed", "evolution", "ksvReference",
        "borrowTrack", "firstFinish", "noLink")}
    result.update({
        "kartName": kart_names.get(row["kart"], f"车型 {row['kart']}"),
        "mapName": map_names.get(row["map"].lower(), row["map"]),
        "recentTimes": [seconds for _, outcome, seconds in (row.get("races") or [])
                        if outcome == "finished"][-RECENT:],
        "lastRace": row["races"][-1] if row.get("races") else None,
    })
    if row.get("active"):
        result["races"] = row.get("races")
    return result


def job_detail(name):
    """One task for the score dialog, including the races hidden from overview polling."""
    data = hub_data()
    row = next((candidate for candidate in jobs(data) if candidate["name"] == name), None)
    if row is None:
        return None
    kart_names = {entry["id"]: entry["name"] for entry in karts()}
    map_names = {entry["track"].lower(): entry.get("name", "") for entry in newmap.maps()}
    result = overview_job(row, kart_names, map_names)
    model = farm.RUNS / name / "best.pt"
    best_race = min((race for race in row["races"] if race[1] == "finished"),
                    key=lambda race: race[2], default=None)
    result.update({
        "bestRace": best_race,
        "races": row["races"],
        "recentRaces": row["races"][-RECENT:],
        "canReplay": bool(best_race and model.is_file()),
        "replay": cached_job_replay(row, model),
    })
    last_model, _ = job_replay_model(name, "last")
    farthest_model, farthest_fallback = job_replay_model(name, "farthest")
    result.update({
        "progress": job_progress(name),
        "lastReplay": cached_job_replay(row, last_model, source="last") if last_model else None,
        "farthestReplay": cached_job_replay(row, farthest_model, source="farthest") if farthest_model else None,
        "canLastReplay": bool(last_model),
        "canFarthestReplay": bool(farthest_model),
        "lastReplaySnapshot": bool(last_model and last_model.name == EVAL_SNAPSHOT),
        "farthestFallback": farthest_fallback,
    })
    return result


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def job_best_seconds(row):
    return min((race[2] for race in (row.get("races") or []) if race[1] == "finished"), default=None)


REPLAY_LABELS = {"best": "最好成绩", "last": "最后一次", "farthest": "最远一次"}
REPLAY_MODELS = {"best": "best.pt", "last": "last.pt", "farthest": "farthest.pt"}
EVAL_SNAPSHOT = "eval.pt"
JOB_REPLAY_SECONDS = 300.0


def job_progress(name):
    """The last and the furthest timed evaluation in a run's progress.csv."""
    path = farm.RUNS / name / "progress.csv"

    def read():
        try:
            lines = path.read_text("utf-8").splitlines()
            if len(lines) < 2:
                return None
            header = lines[0].split(",")
            rows = []
            for line in lines[1:]:
                values = line.split(",")
                if len(values) < len(header):
                    continue
                entry = dict(zip(header, values))
                outcome = (entry.get("race_outcome") or "").strip()
                if not outcome:
                    continue
                try:
                    progress, round_number = float(entry["race_m"]), int(entry.get("round") or 0)
                except (KeyError, TypeError, ValueError):
                    continue
                try:
                    seconds = float(entry["race_s"]) if outcome == "finished" else None
                except (KeyError, TypeError, ValueError):
                    seconds = None
                try:
                    hours = float(entry["hours"])
                except (KeyError, TypeError, ValueError):
                    hours = None
                rows.append({"round": round_number, "hours": hours, "outcome": outcome,
                             "progress": progress, "seconds": seconds})
            if not rows:
                return None
            farthest = max(rows, key=lambda row: (row["progress"], row["round"]))
            return {"last": rows[-1], "farthest": farthest}
        except (OSError, ValueError, IndexError):
            return None
    return cached(("job_progress", name), stamp(path), read)


def job_replay_model(name, source):
    """The checkpoint for one replay source.

    A race shown as "the latest" must use the weights evaluation actually ran
    with.  last.pt keeps moving while training continues, so prefer the frozen
    eval.pt snapshot and fall back for tasks trained before it existed.
    """
    if source not in REPLAY_MODELS:
        return None, False
    run = farm.RUNS / name
    if source == "last" and (run / EVAL_SNAPSHOT).is_file():
        return run / EVAL_SNAPSHOT, False
    model = run / REPLAY_MODELS[source]
    if model.is_file():
        return model, False
    if source != "farthest":
        return None, False
    progress, last = job_progress(name), run / "last.pt"
    if (progress and last.is_file()
            and progress["last"]["progress"] >= progress["farthest"]["progress"] - 1e-6):
        # The last evaluation is also the furthest; use the same frozen weights
        # that produced its progress number when the worker uploaded them.
        return ((run / EVAL_SNAPSHOT) if (run / EVAL_SNAPSHOT).is_file() else last), True
    return None, False


def job_replay_key(row, seconds=None, source="best"):
    if source == "best":
        return f"{row['name']}-solo-{int(round(seconds * 1000))}"
    return f"{row['name']}-{source}"


def job_replay_path(row, model, seconds=None, source="best"):
    """A score-versioned cache: retraining reuses the replay until the task's best time improves."""
    if model is None or not model.is_file():
        return None
    if source == "best" and seconds is None:
        return None
    return config.LOCAL / "replays" / f"{job_replay_key(row, seconds, source)}-{file_digest(model)[:12]}.json"


def job_source_replay_entries(row, source):
    folder = config.LOCAL / "replays"
    if folder.is_dir() and source in REPLAY_LABELS and source != "best":
        pattern = re.compile(rf"^{re.escape(row['name'])}-{re.escape(source)}-[0-9a-f]+(?:-\d+)?\.json$")
        entries = [path for path in folder.glob(f"{row['name']}-{source}-*.json")
                   if pattern.match(path.name) and path.stat().st_size]
        return sorted(entries, key=lambda path: path.stat().st_mtime, reverse=True)
    return []


def job_replay_entries(row):
    folder = config.LOCAL / "replays"
    if not folder.is_dir():
        return []
    pattern = re.compile(rf"^{re.escape(row['name'])}-solo-(\d+)-[0-9a-f]+(?:-\d+)?\.json$")
    entries = []
    for path in folder.glob(f"{row['name']}-solo-*.json"):
        match = pattern.match(path.name)
        if match and path.stat().st_size:
            entries.append((path, int(match.group(1)) / 1000))
    return sorted(entries, key=lambda entry: entry[0].stat().st_mtime, reverse=True)


def replay_has_keys(path):
    """Whether a replay file carries the per-tick key record the player shows as fingering."""
    def read():
        try:
            return isinstance(json.loads(path.read_text("utf-8")).get("inputs"), dict)
        except (OSError, ValueError, AttributeError):
            return False
    try:
        version = (path.stat().st_mtime_ns, path.stat().st_size)
    except OSError:
        return False
    return cached(("replay-keys", str(path)), version, read)


def replay_lacks_keys(replay):
    """A current replay cached before keys were recorded.

    It is rebuilt once from the same model instead of being reopened, so the
    player can show the fingering.  An outdated replay stays as it is: it is
    history, and the page already offers to regenerate it.
    """
    return bool(replay) and not replay.get("stale") and replay.get("keys") is False


def cached_job_replay(row, model=None, seconds=None, source="best"):
    if source != "best":
        entries = job_source_replay_entries(row, source)
        if not entries:
            return None
        path = entries[0]
        digest = file_digest(model)[:12] if model is not None and model.is_file() else None
        return {"id": hashlib.sha256(path.name.encode()).hexdigest()[:20], "name": path.stem,
                "cached": True, "stale": bool(digest and f"-{digest}" not in path.stem),
                "source": source, "keys": replay_has_keys(path)}
    seconds = job_best_seconds(row) if seconds is None else seconds
    if seconds is None:
        return None
    entries = job_replay_entries(row)
    if not entries:
        return None
    current_ms = int(round(seconds * 1000))
    path, replay_seconds = next(((entry, value) for entry, value in entries
                                 if int(round(value * 1000)) == current_ms), entries[0])
    stale = int(round(replay_seconds * 1000)) != current_ms
    return {"id": hashlib.sha256(path.name.encode()).hexdigest()[:20], "name": path.stem,
            "cached": True, "stale": stale, "seconds": replay_seconds, "current": seconds,
            "keys": replay_has_keys(path)}


def export_task_driver(model, out, track, name, laps, kart, source, seconds, race=race_options.DEFAULT):
    """Export one task model as the 82-input driver consumed by the eight-kart race probe."""
    spec = importlib.util.spec_from_file_location("_kart_task_export_policy",
                                                  config.LIVE / "export_policy.py")
    export_policy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(export_policy)
    race = race_options.normalize(*race)

    def setting(key, default):
        try:
            return json.loads((farm.RUNS / source / "config.json").read_text("utf-8")).get(key, default)
        except (OSError, ValueError, AttributeError):
            return default

    export_policy.export(model, out, track, name, int(laps), float(seconds), source, {
        "kart": int(kart),
        "kartName": live_tools.kart_name(int(kart)),
        "finishDriftGuard": live_tools.training_finish_drift_guard(farm.RUNS / source),
        # 禁止 Link: a task's replay, 指法 and comparison run are driven the way the task was trained.
        "noLink": setting("no_link", False) is True,
        "finishAware": bool(setting("finish_aware", True)),
        "equalBranches": bool(setting("equal_branches", False)),
        **race_options.fields(race),
        "speed": race_options.speed(*race), "booster": race_options.booster(race[0]),
    })


def build_job_replay(task, row, model, seconds, force=False, source="best", model_note=""):
    """Race one task's best model and publish the result into the replay library."""
    label = REPLAY_LABELS.get(source, "比赛")
    cached = cached_job_replay(row, model, seconds, source)
    if cached and not force and not replay_lacks_keys(cached):
        task["replay"] = cached
        return {"ok": True, "text": f"{row['name']}：已有{label}回放，直接打开历史缓存。"}
    if source == "best" and seconds is None:
        raise ValueError("这个任务还没有完赛成绩，不能生成最好成绩回放。")
    map_row = newmap.find_map(row["map"], trainable=False)
    laps = int(map_row.get("laps") or 2)
    track_name = next((item.get("name", row["map"]) for item in newmap.maps()
                       if item["track"].lower() == row["map"].lower()), row["map"])
    config.LOCAL.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="job-replay-", dir=config.LOCAL) as scratch:
        scratch = Path(scratch)
        snapshot, driver, output = scratch / "best.pt", scratch / "driver.json", scratch / "race.json"
        shutil.copyfile(model, snapshot)
        suffix = f"-{int(time.time())}" if force else ""
        final = job_replay_path(row, snapshot, seconds, source)
        final = final.with_name(f"{final.stem}{suffix}{final.suffix}") if suffix else final
        if final.is_file() and final.stat().st_size and not force and replay_has_keys(final):
            replay = {"id": hashlib.sha256(final.name.encode()).hexdigest()[:20],
                      "name": final.stem, "cached": True, "source": source, "keys": True}
            task["replay"] = replay
            return {"ok": True, "text": f"{row['name']}：已有{label}回放，直接打开历史缓存。"}
        task["text"] = f"正在把{label}模型导出为比赛司机…"
        export_task_driver(snapshot, driver, row["map"], track_name, laps,
                           row["kart"], row["name"], seconds if seconds is not None else 0.0, row_race(row))
        task["text"] = "正在生成单车计时回放，通常需要十几秒…"
        done = subprocess.run([
            sys.executable, "-X", "utf8", "-u", str(config.BENCH / "race_probe.py"),
            "--driver", str(driver), "--out", str(output), "--seconds", f"{JOB_REPLAY_SECONDS:g}", "--racers", "1",
            "--no-collisions", "--no-slipstream", "--no-catchup", "--faithful",
        ], cwd=config.BENCH, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode != 0 or not output.is_file():
            detail = (done.stdout + done.stderr).strip()[-2200:]
            raise RuntimeError("比赛回放没有生成成功。" + (f"\n{detail}" if detail else ""))
        race = json.loads(output.read_text("utf-8"))
        metadata = race.get("metadata") or {}
        race_track = (metadata.get("track") or {}).get("id", "")
        if race.get("format") != "kart-race" or race_track.lower() != row["map"].lower() or \
                len(race.get("participants") or []) != 1 or not race.get("frames"):
            raise ValueError("比赛回放文件格式不对，没有放进回放列表。")
        standings = race.get("standings") or [{}]
        finished = standings[0].get("outcome") == "finished"
        race.setdefault("metadata", {})["replay"] = {
            "source": source, "job": row["name"], "partial": not finished,
            "progressM": standings[0].get("distance"), "lap": standings[0].get("lap"),
        }
        output.write_text(json.dumps(race, ensure_ascii=False), "utf-8")
        final.parent.mkdir(parents=True, exist_ok=True)
        output.replace(final)
    race_seconds = int(metadata.get("ticks") or 0) * int(metadata.get("tickMs") or 16) / 1000
    distance = standings[0].get("distance")
    replay = {"id": hashlib.sha256(final.name.encode()).hexdigest()[:20],
              "name": final.stem, "cached": False, "stale": False, "keys": replay_has_keys(final),
              "source": source, "seconds": seconds, "current": seconds,
              "duration": race_seconds, "finished": finished, "distance": distance,
              "lap": standings[0].get("lap")}
    task["replay"] = replay
    if source == "best":
        text = f"{row['name']}：单车计时回放已生成（{race_seconds:.2f} 秒），正在打开。"
    elif finished:
        text = f"{row['name']}：{label}回放已生成（完赛 {float(seconds or race_seconds):.2f} 秒），正在打开。"
    else:
        detail = f"，最远 {float(distance):.0f} 米" if isinstance(distance, (int, float)) else ""
        text = f"{row['name']}：{label}回放已生成（未完赛，录制 {race_seconds:.2f} 秒{detail}），正在打开。"
    return {"ok": True, "text": text + (f" {model_note}" if model_note else "")}


def start_job_replay(name, data=None, force=False, source="best"):
    data = hub_data() if data is None else data
    row = next((candidate for candidate in jobs(data) if candidate["name"] == name), None)
    if row is None:
        return {"ok": False, "text": "面板不认识这个任务，刷新网页后再试一次。"}
    if source not in REPLAY_LABELS:
        return {"ok": False, "text": "面板不认识这种回放来源，刷新网页后再试一次。"}
    model, fallback = job_replay_model(name, source)
    if model is None:
        if source == "farthest":
            return {"ok": False, "text": "这个任务训练时还没有保存最远进度快照；重新训练一次后可生成。"}
        return {"ok": False, "text": "这个任务还没有保存最后一次模型，等训练跑一会儿再生成回放。"}
    seconds = job_best_seconds(row) if source == "best" else None
    if source == "best" and seconds is None:
        return {"ok": False, "text": "这个任务还没有完赛成绩，不能生成最好成绩回放。"}
    label = REPLAY_LABELS[source]
    cached = cached_job_replay(row, model, seconds, source)
    if cached and not force and not replay_lacks_keys(cached):
        if source == "best":
            text = (f"{name}：已有回放（{cached['seconds']:.2f} 秒），直接打开。"
                    f"最好成绩已更新为 {seconds:.2f} 秒，可点“重新生成”。" if cached["stale"]
                    else f"{name}：已有最好成绩比赛回放，直接打开历史缓存。")
        else:
            text = (f"{name}：模型快照已更新；旧的{label}回放仍可观看，需要时重新生成。"
                    if cached["stale"] else f"{name}：已有{label}回放，直接打开历史缓存。")
        return {"ok": True, "text": text, "replay": cached}
    note = ("旧任务训练时没有单独保存最远快照；最后一次恰好就是最远进度，因此使用最后一次的模型。"
            if fallback else "")
    if source == "last" and model.name != EVAL_SNAPSHOT:
        note = ("旧任务训练时没有保存评测快照，这次回放使用当前的 last.pt，"
                "可能与“最近”成绩不完全一致。")
    if replay_lacks_keys(cached) and not force:
        note = ("原来的回放没有按键记录，已用同一个模型重新生成，播放器里可以看到指法。" + note)
    key = ("job-replay", name) if source == "best" else ("job-replay", name, source)
    return background(key, f"生成{label}回放（{name}）", exclusive=True,
                      work_fn=lambda task: build_job_replay(
                          task, row, model, seconds, force, source=source, model_note=note))


def lineage(name):
    import task_lineage
    data = hub_data()
    found = task_lineage.build(name, data, farm.RUNS)
    if found is None:
        return None
    for node in found["nodes"]:
        races = cached(("races", node["name"]), stamp(farm.RUNS / node["name"] / "log.txt"),
                       lambda: newmap.races(node["name"]))
        node["best"] = min((seconds for _, outcome, seconds in races if outcome == "finished"), default=None)
    return found


def replay_old_rules(path):
    try:
        return json.loads(path.with_suffix(".rules.json").read_text("utf-8"))["rules"] != newmap.RULES
    except (OSError, ValueError, KeyError):
        return True


def verified_drivers(kart):
    """Times rerun under this kart's current resources, rather than historical training scores."""
    profile_path = newmap.CLIENT / "kart-profiles.json"
    paths = sorted(config.LIVE_DRIVERS.glob("*.json"))

    def read():
        try:
            profiles = json.loads(profile_path.read_text("utf-8"))
            profile = profiles["profiles"][str(kart)]
        except (OSError, ValueError, KeyError):
            return {}
        digest = hashlib.sha256(json.dumps({"profile": profile, "sources": profiles.get("sourceDigest")}, sort_keys=True).encode()).hexdigest()
        result = {}
        for path in paths:
            if path.name.endswith(("-ref.json", ".tmp.json")):
                continue
            try:
                data = json.loads(path.read_text("utf-8"))
                if data.get("kart", 0) == kart and data.get("profileDigest") == digest and data.get("rules", {}).get("visual"):
                    race = race_options.from_row(data)
                    key = (data["track"].lower(), int(data.get("repeat", frequency.DEFAULT_REPEAT)), *race)
                    # A map can have an ordinary driver and a 禁止 Link one: the ordinary driver's time is the map's.
                    if key in result and data.get("noLink"):
                        continue
                    result[key] = {
                        "seconds": data["seconds"], "source": data["source"],
                        "pageSeconds": data["seconds"] - data["tickMs"] / 1000}
            except (OSError, ValueError, KeyError):
                continue
        return result
    return cached(("verified-drivers", kart), (stamp(profile_path), tuple(stamp(path) for path in paths)), read)


def saved_driver_maps(race=None):
    """A saved AI driver is training history even if its original job is no longer in the hub."""
    paths = sorted(config.LIVE_DRIVERS.glob("*.json"))

    def read():
        found = set()
        for path in paths:
            if path.name.endswith(("-ref.json", ".tmp.json")):
                continue
            try:
                data = json.loads(path.read_text("utf-8"))
                if race is None or race_options.from_row(data) == race_options.normalize(*race):
                    found.add(data["track"].lower())
            except (OSError, ValueError, KeyError, AttributeError):
                continue
        return found
    return cached(("saved-driver-maps", race), tuple((path.name, stamp(path)) for path in paths), read)


def driver_inventory(data):
    paths = [newmap.CLIENT / "kart-profiles.json", *live_tools.DRIVERS.glob("*.json"),
             *live_tools.DRIVERS.glob("*.failed")]
    # Driver validity depends on the job arguments and saved best model. Hub
    # heartbeats and the active log do not change which driver is current.
    jobs_version = tuple(sorted((name, tuple(job.get("args", ())),
                                 stamp(farm.RUNS / name / "best.pt"))
                                for name, job in data["jobs"].items()))
    paths.extend(farm.RUNS / name / "best.pt" for name in data["jobs"])
    version = (jobs_version, tuple((str(path), stamp(path)) for path in paths),
               live_tools.driver_builder_digest())
    return cached("driver-inventory", version, lambda: live_tools.driver_inventory(data))


def cached_driver_inventory(data):
    """Build the first inventory off the overview request's critical path."""
    paths = [newmap.CLIENT / "kart-profiles.json", *live_tools.DRIVERS.glob("*.json"),
             *live_tools.DRIVERS.glob("*.failed")]
    jobs_version = tuple(sorted((name, tuple(job.get("args", ())),
                                 stamp(farm.RUNS / name / "best.pt"))
                                for name, job in data["jobs"].items()))
    paths.extend(farm.RUNS / name / "best.pt" for name in data["jobs"])
    version = (jobs_version, tuple((str(path), stamp(path)) for path in paths),
               live_tools.driver_builder_digest())
    future = None
    with DRIVER_INVENTORY_LOCK:
        if version != DRIVER_INVENTORY["version"] and DRIVER_INVENTORY["future"] is None:
            future = PROBES.submit(driver_inventory, data)
            DRIVER_INVENTORY.update(version=version, future=future)
        value = DRIVER_INVENTORY["value"]
    if future is not None:
        def done(result, expected=version, expected_future=future):
            try:
                value = result.result()
            except Exception:
                value = []
            with DRIVER_INVENTORY_LOCK:
                if DRIVER_INVENTORY["future"] is expected_future:
                    if DRIVER_INVENTORY["version"] == expected:
                        DRIVER_INVENTORY["value"] = value
                    DRIVER_INVENTORY["future"] = None
        future.add_done_callback(done)
    return value


def driver_statuses(inventory, tasks):
    """Overlay only outcomes for the same model; new training results remain pending."""
    result = [dict(row) for row in inventory]
    latest = next((task for task in tasks if task["key"][0] == "driver-update-all"), None)
    if latest:
        for row in result:
            item = next((item for item in latest.get("items", []) if item["track"].lower() == row["track"].lower()
                         and item["kart"] == row["kart"]
                         and item.get("repeat", frequency.DEFAULT_REPEAT) == row.get("repeat", frequency.DEFAULT_REPEAT)
                         and row_race(item) == row_race(row)
                         and bool(item.get("noLink")) == bool(row.get("noLink"))
                         and item.get("source") == row.get("source")
                         and item.get("trained") == row.get("trained")), None)
            if row["state"] != "current" and item:
                if item["state"] == "failed" or latest["state"] == "running" and item["state"] in ("waiting", "updating"):
                    row.update(state=item["state"], reason=item.get("reason", "正在逐个制作司机"))
    return result


def overview(kart=0, global_only=False, race=race_options.DEFAULT):
    """Scores for one kart, with machine occupancy and map training presence shared across all karts."""
    race = race_options.normalize(*race)
    hub = port_status(farm.PORT)
    live = port_status(LIVE_PORT)
    web = live if WEB_PORT == LIVE_PORT else port_status(WEB_PORT)
    data, now = hub_data(), time.time()
    all_rows = jobs(data)  # 机器忙不忙是全局事实：别的车型的任务也在占着机器，不能因为切了车型就当成空闲
    matches_race = lambda row: row_race(row) == race
    rows = [row for row in all_rows if row["kart"] == kart and matches_race(row)]
    trained_any = set() if global_only else {row["map"].lower() for row in all_rows if matches_race(row)}
    active_any = set() if global_only else {row["map"].lower() for row in all_rows
                                            if row["active"] and matches_race(row)}
    if not global_only:
        trained_any.update(track.lower() for _, track, _ in newmap.replays(None, race=race))
        trained_any.update(saved_driver_maps(race))
    machines, here = [], not newmap.trains_here()  # this computer only hands out work, unless it was told to train too
    workers = data["workers"].items()
    if farm.LOCAL_ONLY:
        workers = ((name, machine) for name, machine in workers if farm.is_local_worker(name, machine))
    for name, machine in workers:
        if machine.get("retired"):
            continue
        busy = [row for row in all_rows if row["machine"] == name and row["active"]]
        slots = farm.capacity(machine)
        machines.append({"name": name, "local": here and machine.get("address") == "127.0.0.1",
                         "localWorker": farm.is_local_worker(name, machine), "address": machine.get("address", "?"),
                         "cpus": machine.get("info", {}).get("cpus"), "approved": machine["approved"],
                         "online": now - machine.get("seen", 0) < SILENT,
                         "slots": slots, "available": max(0, slots - len(busy)),
                         "mode": "parallel",
                         "adaptive": machine.get("info", {}).get("worker_version", 0) >= 6,
                         "loadBalance": ((machine["load_balance"].get("reason", "")
                                          + f" · 每任务 {machine['load_balance']['workers']}×{192 // machine['load_balance']['workers']}")
                                         if machine.get("load_balance", {}).get("workers") else ""),
                         "resourceWait": machine.get("resource_wait", ""),
                         "runtime": machine.get("python_runtime", {}),
                         "environmentManage": machine.get("info", {}).get("worker_version", 0) >= 7,
                         "environmentState": machine.get("python_setup_state", "unknown"),
                         "environmentPending": machine.get("python_setup_request", 0) > machine.get("python_setup_ack", 0),
                         "running": sum(row["status"] != "queued" for row in busy),
                         "queued": sum(row["status"] == "queued" for row in busy),
                         "jobs": [{"name": row["name"], "kart": row["kart"], "status": row["status"]} for row in busy],
                         "job": busy[0]["name"] if busy else None,
                         "jobKart": busy[0]["kart"] if busy else None})
    # Running jobs are a global fact: the current-task module must show them even
    # when no draft map or kart is selected. Carry the same training facts the
    # detail table uses, plus a compact view of the parent task they started from.
    active_jobs = [{key: row.get(key) for key in (
                        "name", "map", "kart", "machine", "best", "hours", "planned", "seed", "started",
                        "stage", "status", "statusText", "extras", "finishMode", "pace", "recent",
                        "collisions", "resources", "oldRules", "init", "start", "imported", "last",
                        "model", "lastUpdate", "repeat", "frequency", "mode", "speedVersion", "speedTier",
                        "build", "buildLabel", "speed", "evolution", "borrowTrack", "firstFinish", "noLink")}
                    | {"active": True, "lastRace": row["races"][-1] if row.get("races") else None,
                       "races": row.get("races") or [],
                       "recentTimes": [seconds for _, outcome, seconds in (row.get("races") or [])
                                       if outcome == "finished"][-RECENT:]}
                    for row in all_rows if row.get("active")]
    rows_by_name = {row["name"]: row for row in all_rows}
    for job in active_jobs:
        start = job.get("start")
        parent = rows_by_name.get(start[0]) if start else None
        job["parent"] = ({"name": parent["name"], "which": start[1] if len(start) > 1 else "best",
                          "best": parent.get("best"), "hours": parent.get("hours"),
                          "planned": parent.get("planned"), "started": parent.get("started"),
                          "status": parent.get("statusText") or parent.get("status")}
                         if parent else None)
    kart_names = {entry["id"]: entry["name"] for entry in karts()}
    map_names = {row["track"].lower(): row.get("name", "") for row in newmap.maps()}
    for job in active_jobs:
        job["kartName"] = kart_names.get(job["kart"], f"车型 {job['kart']}")
        job["mapName"] = map_names.get(job["map"].lower(), job["map"])
    with LOCK:
        tasks = sorted((json.loads(json.dumps(task)) for task in TASKS.values()), key=lambda task: -task["started"])
    # The current-task page uses the global overview, but it also owns the
    # "update all drivers" control. Include the compact inventory there too;
    # it is cached and built off the request path, so this does not add a
    # blocking scan of every saved model.
    inventory = driver_statuses(cached_driver_inventory(data), tasks)
    compact_inventory = [{key: row[key] for key in ("track", "kart", "repeat", "mode", "speedVersion",
                                                    "speedTier", "build", "state", "reason")
                          if key in row}
                         for row in inventory]
    for job in active_jobs:
        job["driver"] = next((row for row in inventory if row["track"].lower() == job["map"].lower()
                              and row["kart"] == job["kart"]
                              and (row.get("repeat") or frequency.DEFAULT_REPEAT)
                              == (job.get("repeat") or frequency.DEFAULT_REPEAT)
                              and row_race(row) == row_race(job)
                              and bool(row.get("noLink")) == bool(job.get("noLink"))),
                             {"state": "untrained", "reason": "尚无可用的完赛模型"})
    active_jobs.sort(key=lambda job: job["name"])
    if global_only:
        return {"hub": hub, "web": web, "webPort": WEB_PORT, "live": live, "livePort": LIVE_PORT,
                "panelPort": PORT, "workerPort": WORKER_DASHBOARD_PORT,
                "aiExport": cached_live_status(live), "join": "" if farm.LOCAL_ONLY else f"irm http://{lan_address()}:{farm.PORT}/join | iex",
                "localOnly": farm.LOCAL_ONLY,
                "machines": machines, "maps": [], "staticVersion": static_version(), "activeJobs": active_jobs,
                "recentWindow": RECENT, "autopilot": autopilot_view(all_rows), "coach": coach_summary(),
                "jobs": [overview_job(row, kart_names, map_names) for row in all_rows],
                "tasks": tasks[:6], "canUpdateDrivers": True, "driverInventory": compact_inventory,
                "serviceStartup": dict(SERVICE_STARTUP), "driverUpdates": [task for task in tasks if task["key"][0].startswith("driver-update")][:6]}
    # rows are already filtered to this kart, so all three buckets below are kart-isolated by construction.
    best, old, active = {}, {}, set()
    for row in rows:
        track = row["map"].lower()
        if row["best"] is not None:
            times = old if row["oldRules"] else best
            times[track] = min(times.get(track, math.inf), row["best"])
        if row["active"]:
            active.add(track)
    for path, track, ms in newmap.replays(kart, race=race):
        times = old if replay_old_rules(path) else best
        key = track.lower()
        times[key] = min(times.get(key, math.inf), ms / 1000)
    for (key, _, *driver_race), driver in verified_drivers(kart).items():
        if tuple(driver_race) != race:
            continue
        best[key] = min(best.get(key, math.inf), driver["seconds"])
    own, known = own_records(), {row["track"].lower(): row for row in newmap.maps()}
    races = [row for row in race_tracks() if not row.get("virtual")]

    def card(track, row, static=False):
        key = track.lower()
        result = {"track": track, "best": best.get(key, old.get(key)), "bestOld": key not in best and key in old,
                  "active": key in active, "trainedAny": key in trained_any, "activeAny": key in active_any,
                  "ran": key in own, "own": own[key][1] if key in own else None,
                  "name": row.get("name") or track}
        if static:
            result.update({"laps": row.get("laps"),
                           "kind": newmap.KINDS.get(row.get("gameType"), row.get("gameType", "")),
                           "trainable": bool(row.get("trainable")),
                           "why": "" if row.get("trainable") else newmap.why_not(row) if row else "训练环境的资源里没有这张图（那份资源比你装的游戏旧）"})
        return result
    listed = {row["track"].lower() for row in races}
    maps = [card(row["track"], row) for row in races] + [card(track, known.get(key, {})) for key, (track, _) in own.items() if key not in listed]
    maps = [row for row in maps if row["best"] is not None or row["active"] or row["trainedAny"] or row["activeAny"] or row["ran"]]
    # The full inventory is only needed to count pending combinations. Keep
    # model provenance out of every active job row and the recurring overview.
    for job in active_jobs:
        job["driver"] = {key: job["driver"][key] for key in ("track", "kart", "state", "reason", "repeat",
                                                             "mode", "speedVersion", "speedTier", "build")
                         if key in job["driver"]}
    return {"hub": hub, "web": web, "webPort": WEB_PORT,
            "live": live, "livePort": LIVE_PORT, "panelPort": PORT, "workerPort": WORKER_DASHBOARD_PORT,
            # Without the page running, asking it would only wait for the timeout.
            "aiExport": cached_live_status(live),
            "join": "" if farm.LOCAL_ONLY else f"irm http://{lan_address()}:{farm.PORT}/join | iex",
            "localOnly": farm.LOCAL_ONLY, "machines": machines, "maps": maps,
            "staticVersion": static_version(), "activeJobs": active_jobs, "recentWindow": RECENT,
            "autopilot": autopilot_view(all_rows), "coach": coach_summary(),
            "jobs": [overview_job(row, kart_names, map_names) for row in all_rows],
            "tasks": tasks[:6], "canUpdateDrivers": True, "driverInventory": compact_inventory,
            "serviceStartup": dict(SERVICE_STARTUP),
            "driverUpdates": [task for task in tasks if task["key"][0].startswith("driver-update")][:6]}


def own_recording(track):
    """(what the game has for a map: "none", "own" or "ai"; that file; the player's own recording of the map or None)."""
    current, aside = newmap.game_recording(track)
    holds = "none" if not current else "ai" if newmap.digest(current) in newmap.made() else "own"
    return holds, current, current if holds == "own" else aside[-1] if aside else None


def own_records():
    """{track in lower case: (track, seconds or None)} for every map the player has a recording of in the game. Read again
    whenever the game saves or a recording is swapped, so a race just driven shows up within one refresh of the page."""
    folder = newmap.player_folder()
    files = sorted(folder.glob("*.ksv*")) if folder.is_dir() else []

    def read():
        found = {}
        for path in files:
            track, _, number = path.name.split(".ksv")[0].rpartition("_")
            if track and number.isdigit() and track.lower() not in found:
                own = own_recording(track)[2]
                if own:
                    found[track.lower()] = (track, seconds_of(own, track))
        return found
    return cached("own", (tuple((path.name, stamp(path)) for path in files), stamp(newmap.MADE)), read)


def seconds_of(path, track):
    """The time a recording was driven in. Nothing else of its header leaves this function: it names the player."""
    def read():
        run = subprocess.run(["node", "ksv-info.mjs", str(path), track], cwd=newmap.CLIENT, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
        found = re.search(r"time=([\d.]+) s", run.stdout)
        return float(found[1]) if run.returncode == 0 and found else None
    return cached(("seconds", str(path)), stamp(path), read)


def borrowable(track, kart, repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT):
    """Karts with a finished model on this track: candidates to borrow a starting line from.

    A kart qualifies only if it actually has a saved best.pt with a real finished time, so you can never borrow
    an empty or borrowed-but-unproven model. A build belongs to one kart, so the line always comes from a
    stock-kart model of the same mode and speed. The current kart is excluded while it is stock (borrowing from
    yourself is pointless); with a build selected, its own stock model is the most useful line to start from.
    """
    race = race_options.normalize(*race)
    stock, built = race[:3], bool(race_options.build_of(race))
    by_kart = {}
    for job in jobs(hub_data()):
        if job["map"].lower() != track.lower() or (job["kart"] == kart and not built) or job["best"] is None \
                or job["repeat"] != repeat or row_race(job) != stock:
            continue
        if not (farm.RUNS / job["name"] / "best.pt").exists():
            continue
        other = job["kart"]
        by_kart[other] = min(by_kart.get(other, math.inf), job["best"])
    names = {entry["id"]: entry["name"] for entry in karts()}
    return [{"id": k, "name": names.get(k, f"车型 {k}") + ("（本车原装）" if k == kart else ""), "seconds": s}
            for k, s in sorted(by_kart.items(), key=lambda item: (item[0] != kart, item[1]))]


def track_labels():
    """{track id in lower case: its name as the picker shows it}; a track the table has no name for is left out."""
    return {row["track"].lower(): row["name"] for row in newmap.maps() if row.get("name")}


def track_label(track, names=None):
    """A track's name; its id when the table has no name for it."""
    return (track_labels() if names is None else names).get(str(track).lower()) or str(track)


def cross_starts(track, kart, repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT, data=None, rows=None):
    """Models of OTHER tracks a run on this track can start from (跨赛道起步): the fastest job of every map and kart.

    newmap.cross_start_problem() decides what qualifies: a finished (or imported) model of the same decision
    rhythm, mode and speed. This kart's models come first, then the others, each group in map order.
    """
    data = hub_data() if data is None else data
    race = race_options.normalize(*race)
    kart_names = {entry["id"]: entry["name"] for entry in karts()}
    map_names = track_labels()
    best = {}
    for row in jobs(data) if rows is None else rows:
        name, job = row["name"], data["jobs"].get(row["name"])
        if not job or not row.get("model") or newmap.cross_start_problem(name, job, track, repeat, race):
            continue
        key = (row["map"].lower(), row["kart"])
        seconds = row["best"] if row.get("best") is not None else math.inf
        if key not in best or seconds < best[key][0]:
            best[key] = (seconds, row)
    found = [{"job": row["name"], "map": row["map"], "mapName": track_label(row["map"], map_names), "kart": row["kart"],
              "kartName": kart_names.get(row["kart"], f"车型 {row['kart']}"), "sameKart": row["kart"] == kart,
              "seconds": row.get("best"), "imported": bool(row.get("imported")), "oldRules": bool(row.get("oldRules")),
              "buildLabel": row.get("buildLabel") or "", "noLink": bool(row.get("noLink"))}
             for _, row in best.values()]
    return sorted(found, key=lambda entry: (not entry["sameKart"], entry["mapName"], entry["kartName"]))


def replay_job(ms, names):
    """The job a replay was driven by, when it is one of `names`: newmap.py replay leaves the model it raced beside the
    replay as <job>-<seconds>s.pt."""
    suffix = f"-{ms / 1000:.3f}s.pt"
    return next((path.name[:-len(suffix)] for path in newmap.GHOSTS.glob(f"*{suffix}") if path.name[:-len(suffix)] in names), None)


def detail(track, kart=0, repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT):
    race = race_options.normalize(*race)
    row = next(row for row in tracks() if row["track"] == track)
    holds, current, own = own_recording(track)
    data = hub_data()
    every_row = jobs(data)
    all_map_rows = [job for job in every_row if job["map"].lower() == track.lower()]
    race_rows = [job for job in all_map_rows if row_race(job) == race]
    rows = [job for job in race_rows if job["kart"] == kart]
    kart_names = {entry["id"]: entry["name"] for entry in karts()}
    all_karts = []
    map_best = min((job["best"] for job in race_rows
                    if job["best"] is not None and job["repeat"] == repeat
                    ), default=None)
    for kart_id in sorted({entry["id"] for entry in karts()}):
        grouped = [job for job in race_rows if job["kart"] == kart_id and job["repeat"] == repeat]
        replay_best = min((ms / 1000 for _, _, ms in newmap.replays(kart_id, track, repeat=repeat, race=race)),
                          default=None)
        candidates = [value for value in (min((job["best"] for job in grouped if job["best"] is not None), default=None), replay_best) if value is not None]
        if candidates:
            map_best = min(map_best, *candidates) if map_best is not None else min(candidates)
        all_karts.append({"id": kart_id, "name": kart_names.get(kart_id, f"车型 {kart_id}"),
                          "active": sum(job["active"] for job in grouped),
                          "jobs": [{"name": job["name"], "active": job["active"], "statusText": job["statusText"],
                                    "best": job["best"], "hours": job["hours"], "planned": job["planned"],
                                    "machine": job["machine"]} for job in grouped],
                          "best": min((job["best"] for job in grouped if job["best"] is not None), default=None)})
    names = {job["name"] for job in rows if job["repeat"] == repeat}
    replays = sorted(({"file": path.name, "seconds": ms / 1000, "job": replay_job(ms, names),
                       "oldRules": replay_old_rules(path), "repeat": newmap.replay_repeat(path)}
                      for path, _, ms in newmap.replays(kart, track, repeat=repeat, race=race)),
                     key=lambda replay: replay["seconds"])
    probes = [{"file": path.name, "seconds": ms / 1000, "diagnostic": True,
               "repeat": newmap.replay_repeat(path)}
              for path, _, ms in newmap.probe_replays(kart, track, repeat=repeat, race=race)]
    first = newmap.latest_first_job(track, kart, data, repeat=repeat, race=race)
    first_checkpoint = newmap.latest_first_checkpoint(track, kart, data, repeat=repeat, race=race)
    return {"track": track, "name": row["name"], "laps": row["laps"], "kind": newmap.KINDS.get(row["gameType"], row["gameType"]),
            "jobs": rows, "allJobs": race_rows, "allKarts": all_karts, "mapBest": map_best,
            "verified": verified_drivers(kart).get((track.lower(), repeat, *race)),
            # What 自己配一个训练 offers: every option newmap.py custom takes, with the value the standard steps give it.
            "knobs": [{"name": flag, "label": label, "integer": kind is int, "standard": default, "low": low, "high": high, "help": text}
                      for flag, label, kind, default, low, high, text in newmap.KNOBS if visible_setting(flag)],
            "switches": [{"name": flag, "label": label, "help": text} for flag, label, text, only in newmap.SWITCHES
                         if visible_setting(flag) and (not only or only.lower() == track.lower())],
            "gauge": newmap.GAUGE_REWARD, "recent": RECENT, "finishVersion": 1,
            "replays": replays + probes,
            "probe": {"replays": probes, "eligible": bool(first_checkpoint), "source": first_checkpoint},
            "latestFirst": {"name": first, "seconds": newmap.best_seconds(first)} if first else None,
            "borrowable": borrowable(track, kart, repeat, race),
            "crossStarts": cross_starts(track, kart, repeat, race, data, every_row),
            "game": {"holds": holds, "file": current.name if current else None, "backups": len(newmap.game_recording(track)[1]),
                     "ai": seconds_of(current, track) if holds == "ai" else None, "own": seconds_of(own, track) if own else None}}


def summarise(stamps, seconds, laps):
    """A recording as the page draws it: race clock, place, speed and boost of every stamp, and where speed was lost abruptly."""
    if len(stamps) > 1 and math.dist((stamps[0]["x"], stamps[0]["y"]), (stamps[1]["x"], stamps[1]["y"])) > 2000:
        stamps = stamps[1:]  # the game's own files open with a placeholder stamp at the origin
    stamps = [s for s in stamps if s["time"] / 10 - COUNTDOWN <= seconds + 0.05]
    t = [round(s["time"] / 10 - COUNTDOWN, 1) for s in stamps]
    x, y = [s["x"] / 10 for s in stamps], [s["y"] / 10 for s in stamps]  # metres
    v = [0.0] + [math.dist((x[i], y[i]), (x[i - 1], y[i - 1])) / max(t[i] - t[i - 1], 0.1) * 3.6 for i in range(1, len(t))]  # km/h
    # 1 nitro or its automatic second stage, 2 mini-boost after a drift, 3 start boost
    kind = [1 if s["status"] & 7 == 1 or s["status"] & 8192 else 2 if s["status"] & 7 == 3 else 3 if s["status"] & 7 == 7 else 0 for s in stamps]
    drops = []
    for i in range(5, len(t)):
        if t[i] > 0 and v[i - 5] > 160 and v[i] < 0.65 * v[i - 5] and (not drops or t[i] - drops[-1]["t"] > 1.5):
            drops.append({"t": t[i], "x": round(x[i], 1), "y": round(y[i], 1), "from": round(v[i - 5]), "to": round(min(v[i:i + 4]))})
    racing = [i for i in range(len(t)) if t[i] >= 0]
    first = next((t[i] for i in racing if kind[i] == 1), None)
    gaps, since = [], None
    for i in racing:
        if kind[i] == 1 or i == racing[-1]:
            if since is not None and t[i] - since >= 1.0:
                gaps.append({"t": since, "seconds": round(t[i] - since, 1)})
            since = None
        elif since is None and first is not None and t[i] > first:
            since = t[i]
    # Race clock at every later pass of the place the kart started from: where one lap ends and the next begins.
    home, passes, i = racing[0], [], racing[0]
    while i < len(t):
        if t[i] > (passes[-1] if passes else 0) + 15 and t[i] < seconds - 3 and math.dist((x[i], y[i]), (x[home], y[home])) < 40:
            while i + 1 < len(t) and math.dist((x[i + 1], y[i + 1]), (x[home], y[home])) < math.dist((x[i], y[i]), (x[home], y[home])):
                i += 1
            passes.append(t[i])
        i += 1
    return {"seconds": seconds, "t": t, "x": [round(value, 1) for value in x], "y": [round(value, 1) for value in y],
            "v": [round(value) for value in v], "kind": kind, "drops": drops, "firstNitro": first, "gaps": gaps,
            "coverage": round(sum(kind[i] == 1 for i in racing) / max(len(racing), 1), 3),
            "laps": passes if len(passes) == laps - 1 else []}


def trace(track, which, kart=0):
    """One of a map's AI replays by file name, or the player's own recording for "own"."""
    row = next(row for row in tracks() if row["track"] == track)
    if which == "own":
        path = own_recording(track)[2]
    else:
        path = next((path for path, _, _ in newmap.replays(kart, track) if path.name == which), None)
        if not path:
            path = next((path for path, _, _ in newmap.probe_replays(kart, track) if path.name == which), None)
    if not path or not path.exists():
        return None

    def read():
        with tempfile.TemporaryDirectory() as scratch:
            out = Path(scratch) / "stamps.json"
            run = subprocess.run(["node", "ksv-info.mjs", str(path), track, str(out)], cwd=newmap.CLIENT, capture_output=True, text=True,
                                 encoding="utf-8", errors="replace")
            found = re.search(r"time=([\d.]+) s", run.stdout)
            if run.returncode != 0 or not found or not out.exists():
                raise RuntimeError("这个录像读不出来")
            return summarise(json.loads(out.read_text("utf-8")), float(found[1]), int(row["laps"]))
    return cached(("trace", str(path)), stamp(path), read)


def run(*args, script=None):
    done = subprocess.run([sys.executable, "-X", "utf8", str(script or HERE / "newmap.py"), *args], cwd=(script or HERE / "newmap.py").parent,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    return {"ok": done.returncode == 0, "text": (done.stdout + done.stderr).strip()}


def background(key, title, *args, script=None, success_text=None, failure_text=None, exclusive=False, work_fn=None):
    """A step that takes minutes: the page gets its outcome from the task list of the next overviews."""
    with LOCK:
        for pending in TASKS.values():
            same_group = pending["key"][0].startswith("driver-update") and key[0].startswith("driver-update")
            if pending["state"] == "running" and (pending["key"] == key or exclusive and (pending["key"][0] == key[0] or same_group)):
                return {"ok": False, "text": f"{pending['title']}：已经在做了，等它做完。"}
        task = {"id": str(time.time_ns()), "key": key, "title": title, "state": "running", "text": "", "started": time.time()}
        TASKS[task["id"]] = task

    def work():
        try:
            result = work_fn(task) if work_fn else run(*args, script=script) if script else run(*args)
        except Exception as error:
            result = {"ok": False, "text": str(error)}
        text = success_text if result["ok"] and success_text else (
            f"{failure_text}\n{result['text']}" if not result["ok"] and failure_text else result["text"])
        with LOCK:
            task.update(state="done" if result["ok"] else "failed", text=text, ended=time.time())
    threading.Thread(target=work, daemon=True).start()
    return {"ok": True, "text": f"{title}：已开始，正在后台逐个准备，完成后会在这里提示。", "task": task["id"]}


def update_all_drivers(task, candidates):
    with LOCK:
        task.update(total=len(candidates), completed=0, items=[{**row, "state": "waiting"} for row in candidates])
    failures = []
    for index, row in enumerate(candidates):
        repeat = row.get("repeat", frequency.DEFAULT_REPEAT)
        race = race_options.from_row(row)
        rhythm = "" if repeat == frequency.DEFAULT_REPEAT else f" · {frequency.label(repeat)}"
        settings = "" if race == race_options.DEFAULT else f" · {race_options.label(*race)}"
        with LOCK:
            task["items"][index]["state"] = "updating"
            task["title"] = f"更新司机 {index + 1}/{len(candidates)} · {row['track']} · {live_tools.kart_name(row['kart'])}{settings}{rhythm}"
        try:
            args = ["driver", row["track"], "--kart", str(row["kart"]), *race_options.cli_args(*race)]
            if repeat != frequency.DEFAULT_REPEAT:
                args += ["--repeat", str(repeat)]
            if row.get("noLink"):
                args.append("--no-link")  # the 禁止 Link models' own driver
            result = run(*args, script=config.LIVE / "live.py")
        except Exception as error:
            result = {"ok": False, "text": str(error)}
        with LOCK:
            task["items"][index].update(state="done" if result["ok"] else "failed", reason=result["text"])
            task["completed"] = index + 1
        if not result["ok"]:
            failures.append(f"{row['track']} · {live_tools.kart_name(row['kart'])}{settings}{rhythm}：{result['text'][-600:]}")
    text = f"司机更新完成：成功 {len(candidates) - len(failures)}，失败 {len(failures)}。刷新游戏页面后使用已更新的跑法，无需重启离线驾驶。"
    if failures:
        text += "\n失败组合的原有司机保留，可再次点击重试。\n" + "\n".join(failures)
    return {"ok": not failures, "text": text}


def coach():
    global COACH
    with COACH_LOCK:
        if COACH is None:
            COACH = coach_ai.Coach(
                config.LOCAL, [knob for knob in newmap.KNOBS if knob[0] in COACH_KNOBS],
                [(flag, label, text) for flag, label, text, _ in newmap.SWITCHES if flag in COACH_SWITCHES])
        return COACH


def coach_job_settings(job):
    """({setting: value} a job ran with, the switches it had on), of what the coach may change."""
    continuing = newmap.continuing(job)
    settings = {}
    for flag, _, kind, *_ in coach().knobs:
        standard = newmap.standard(flag, continuing)
        try:
            settings[flag] = kind(float(newmap.option(job, flag, standard)))
        except ValueError:
            settings[flag] = kind(standard)
    return settings, [flag for flag, *_ in coach().switches if flag in job["args"]]


def _run_lines(name, filename):
    try:
        return (farm.RUNS / name / filename).read_text("utf-8", "replace").splitlines()
    except OSError:
        return []


def coach_basis(name, data=None):
    """What an advice for this job would be based on right now: asked again with nothing new, it is not asked again."""
    job = (data or hub_data())["jobs"].get(name)
    if not job:
        return None
    return coach_ai.basis(_run_lines(name, "log.txt"), newmap.status_of(job))


def coach_gather(name):
    """Everything the coach is told about one training: (facts, basis, its settings, its switches).

    Only names and numbers leave this computer: no folder, no computer name.
    """
    data = hub_data()
    job = data["jobs"].get(name)
    if not job:
        raise coach_ai.CoachError("面板不认识这个任务，刷新网页后再试一次。")
    rows = {row["name"]: row for row in jobs(data)}
    row = rows[name]
    log_lines = _run_lines(name, "log.txt")
    kart_names = {entry["id"]: entry["name"] for entry in karts()}
    known = next((entry for entry in newmap.maps() if entry["track"].lower() == row["map"].lower()), {})
    lap = next((re.search(r"lapLength=(\d+) m", line) for line in log_lines[:400] if "lapLength=" in line), None)
    start = row.get("start")
    origin = None
    if start and start[0] in rows:
        origin = {"job": start[0], "network": start[1], "bestS": rows[start[0]]["best"]}
    task = {"job": name, "map": row["map"], "mapName": known.get("name") or row["map"], "laps": known.get("laps"),
            "lapLengthM": int(lap[1]) if lap else None,
            "kart": kart_names.get(row["kart"], f"车型 {row['kart']}"), "race": row["speed"],
            "decisionsPerSecond": row["frequency"],
            "stage": (f"第一步，跨赛道起步：网络来自 {track_label(row['borrowTrack'])} 上练好的模型，"
                      "继承了驾驶操作，这张图的走线要重新学" if row.get("borrowTrack")
                      else "从零开始（第一步）" if row["stage"] == 1 else "从已有模型接着练"),
            "startedFrom": origin, "status": row["statusText"],
            "trainedHours": row["hours"], "plannedHours": row["planned"]}
    settings, switches = coach_job_settings(job)

    def same_setup(other):
        return (other["map"].lower() == row["map"].lower() and other["kart"] == row["kart"]
                and other["repeat"] == row["repeat"]
                and row_race(other) == row_race(row))  # the same mode, speed and kart build

    earlier = sorted((other for other in rows.values() if other["name"] != name and same_setup(other)),
                     key=lambda other: data["jobs"][other["name"]].get("submitted", 0))[-COACH_HISTORY:]
    history = []
    for other in earlier:
        own_settings, own_switches = coach_job_settings(data["jobs"][other["name"]])
        history.append({"job": other["name"],
                        "stage": ("第一步（跨赛道起步）" if other.get("borrowTrack")
                                  else "第一步" if other["stage"] == 1 else "接着练"),
                        "startedFrom": other["start"][0] if other.get("start") else None,
                        "hours": other["hours"], "bestS": other["best"],
                        "recentMedianS": (other.get("recent") or {}).get("median"),
                        "settings": own_settings, "switchesOn": own_switches,
                        "setUpByCoach": bool(coach().applied_to(other["name"]))})
    previous = None
    followed = coach().applied_to(name)
    if followed and followed[0] in rows:
        before, advice = rows[followed[0]], followed[1]["advice"]
        previous = {"forJob": followed[0], "headline": advice.get("headline"),
                    "changes": [{"flag": entry["flag"], "from": entry["before"], "to": entry["value"]}
                                for entry in advice.get("settings", [])]
                    + [{"flag": entry["flag"], "on": entry["on"]} for entry in advice.get("switches", [])],
                    "startedFromNetwork": advice.get("start"),
                    "bestBeforeS": before["best"], "bestAfterS": row["best"],
                    "recentMedianBeforeS": (before.get("recent") or {}).get("median"),
                    "recentMedianAfterS": (row.get("recent") or {}).get("median")}
    facts = coach_ai.digest(task, settings, switches, log_lines, _run_lines(name, "progress.csv"),
                            history=history, previous=previous)
    return facts, coach_ai.basis(log_lines, row["status"]), settings, switches


def coach_status(name):
    """The coach's word on one training, for the page and for 教练带练: its state and the advice itself."""
    try:
        found = coach().state(name, coach_basis(name))
    except coach_ai.CoachError as error:
        return {"state": "failed", "error": str(error), "record": None}
    record = found.pop("record")
    if record:
        found.update(advice=record["advice"], at=record.get("at"), model=record.get("model"),
                     provider=record.get("provider"), basis=record.get("basis"),
                     applied=[entry.get("job") for entry in record.get("applied", [])])
    return found


def coach_action(body):
    """AI 教练: ask about a training, or check the key."""
    action = body.get("action")
    if action == "coach-test":
        try:
            return coach().test()
        except coach_ai.CoachError as error:
            return {"ok": False, "text": str(error), "models": []}
    name = str(body.get("job") or "")
    if name not in hub_data()["jobs"]:
        return {"ok": False, "text": "面板不认识这个任务，刷新网页后再试一次。"}
    if not coach().configured():
        return {"ok": False, "text": "还没有设置 AI 教练：点右上角“AI 教练”，填好 API Key。"}
    try:
        return coach().request(name, lambda: coach_gather(name), force=bool(body.get("force")))
    except coach_ai.CoachError as error:
        return {"ok": False, "text": str(error)}


def autopilot_machine(data):
    """(this computer's training worker, or None and what to do about it) for 一键训练."""
    local = [(name, machine) for name, machine in data.get("workers", {}).items()
             if farm.is_local_worker(name, machine) and machine.get("approved") and not machine.get("retired")]
    online = [name for name, machine in local if time.time() - machine.get("seen", 0) < SILENT]
    if online:
        return online[0], ""
    if SERVICE_STARTUP.get("state") == "starting":
        return None, "这台电脑的训练程序正在启动，等十几秒再点一次。"
    return None, ("这台电脑的训练程序没有在运行：打开右上角“服务诊断”点“启动后台服务”，"
                  "或者关掉启动窗口后重新双击 start。")


def autopilot_has_model(track, kart, repeat, race, data):
    """Whether this kart already has a model that finished a race on this map: 一键训练 then only continues."""
    return autopilot_best_job(track, kart, repeat, race, data) is not None


def autopilot_best_job(track, kart, repeat, race, data):
    """The job whose saved model is this kart's fastest on this map, or None."""
    try:
        return newmap.best_job(track, kart, data, repeat=repeat, race=race)[1]
    except SystemExit:
        return None


def autopilot():
    global AUTOPILOT
    with AUTOPILOT_LOCK:
        if AUTOPILOT is None:
            AUTOPILOT = autopilot_plans.Autopilot(
                config.LOCAL / "autopilot.json", hub_data=hub_data, act=act,
                has_finished_model=autopilot_has_model,
                has_saved_model=lambda name: any((farm.RUNS / name / f"{which}.pt").is_file() for which in ("best", "last")),
                pick_machine=autopilot_machine,
                job_hours=lambda name: next((row["hours"] for row in jobs(hub_data()) if row["name"] == name), 0.0),
                status_of=newmap.status_of,
                best_job=autopilot_best_job, job_best=newmap.best_seconds,
                coach_ready=lambda: coach().configured(),
                coach_ask=lambda name: coach().request(name, lambda: coach_gather(name)),
                coach_state=coach_status,
                # 学习链: the stages a plan without a coach goes through after 打基础 (newmap.py CHAIN).
                chain=[{"key": stage["key"], "label": stage["label"], "goal": stage["goal"]} for stage in newmap.CHAIN[1:]],
                chain_hours=newmap.chain_hours)
        return AUTOPILOT


def coach_summary():
    """Whether the AI coach is set up, for every page that offers it."""
    settings = coach().settings()
    return {"configured": coach().configured(), "label": settings["label"], "model": settings["model"]}


def autopilot_view(rows):
    return {"plans": autopilot().view({row["name"]: row for row in rows}), "presets": autopilot_plans.presets(),
            "watching": AUTOPILOT_WATCHING, "chain": newmap.chain_view()}


def autopilot_action(body):
    """一键训练: start a plan, or stop / resume / put away one the page shows."""
    action = body.get("action")
    if action != "autopilot-start":
        plan = str(body.get("plan") or "")
        return {"autopilot-stop": autopilot().stop, "autopilot-resume": autopilot().resume,
                "autopilot-dismiss": autopilot().dismiss}[action](plan)
    track = body.get("track")
    row = next((row for row in tracks() if row["track"] == track), None)
    if not row:
        return {"ok": False, "text": "这张图现在不能训练，请换一张图。"}
    kart = body.get("kart", 0)
    kart_row = next((entry for entry in karts() if entry["id"] == kart), None)
    if isinstance(kart, bool) or not isinstance(kart, int) or not kart_row:
        return {"ok": False, "text": "车型不认识，刷新网页再选一次。"}
    try:
        repeat = int(body.get("repeat") or frequency.DEFAULT_REPEAT)
    except (TypeError, ValueError):
        repeat = 0
    if not frequency.valid(repeat):
        return {"ok": False, "text": "操作频率不认识，刷新网页后再试。"}
    try:
        race = request_race(body)
    except ValueError as error:
        return {"ok": False, "text": f"{error} 刷新网页后再试。"}
    return autopilot().start(track, kart, str(body.get("preset") or autopilot_plans.DEFAULT_PRESET), repeat, race,
                             names={"track": row.get("name") or track, "kart": kart_row.get("name") or ""},
                             coach=body.get("coach") is True,
                             # The 学习链 is how a plan trains unless the page asks for the two classic steps.
                             chain=body.get("chain") is not False)


def launch(what):
    port, command, folder, name = {"hub": (farm.PORT, ["farm.py", "serve"], farm.HERE, "派活程序"),
                                   "web": (LIVE_PORT, ["live.py", "page", "--no-open", "--port", str(LIVE_PORT)], config.LIVE, "离线驾驶"),
                                   # (--no-open: the panel's own button opens the page once it is up)
                                   "live": (LIVE_PORT, ["live.py", "page", "--no-open", "--port", str(LIVE_PORT)], config.LIVE,
                                            "离线驾驶")}[what]
    if listening(port):
        return {"ok": True, "text": f"{name}已经在运行。"}
    if os.name == "nt":
        subprocess.Popen([sys.executable, *command], cwd=folder, creationflags=subprocess.CREATE_NEW_CONSOLE)
        output, keep = "新弹出的黑窗口", "它开在一个新的黑窗口里，那个窗口不要关。"
    else:
        # macOS and Linux have no console window to open: it runs in the background and writes to a log file.
        log = config.LOGS / f"{what}.log"
        log.parent.mkdir(exist_ok=True)
        subprocess.Popen([sys.executable, *command], cwd=folder, stdout=open(log, "ab"), stderr=subprocess.STDOUT, start_new_session=True)
        output, keep = f"日志文件 logs/{log.name} ", f"它在后台运行（关掉面板它还在），输出记在 logs/{log.name}。"
    for _ in range(40):
        if listening(port):
            return {"ok": True, "text": f"{name}已启动。{keep}"}
        time.sleep(0.25)
    if what in ("web", "live"):
        # before it serves, live.py bundles the page and makes the AI drivers that are missing or outdated
        progress = "新弹出的黑窗口里有进度，那个窗口不要关" if os.name == "nt" else f"进度记在 logs/{what}.log"
        return {"ok": True, "text": f"离线驾驶正在准备：先打包页面、给练出成绩的图做 AI 司机，可能要一两分钟（{progress}）。"
                                   "好了以后顶部“离线驾驶”会显示“运行中”，可选择自己开、AI 开或指法重放。"}
    return {"ok": False, "text": f"{name}没有启动起来，看看{output}里写了什么。"}


def act(body):
    action = body.get("action")
    if action in ("live-stop", "live-restart"):
        if not LIVE_LOCK.acquire(blocking=False):
            return {"ok": False, "text": "离线驾驶正在处理，请稍候。"}
        try:
            return live_control(action)
        finally:
            LIVE_LOCK.release()
    if body.get("action") in ("services-stop", "services-start"):
        if not SERVICE_LOCK.acquire(blocking=False):
            return {"ok": False, "text": "后台服务正在处理，请稍候。"}
        stopping = body["action"] == "services-stop"
        SERVICE_STARTUP.update(state="stopping" if stopping else "starting",
                               text="正在保存训练结果并停止后台服务…" if stopping else "正在启动后台服务…")
        def control():
            try:
                if stopping:
                    import panel_services
                    text = panel_services.stop_services(lan_address)
                    SERVICE_STARTUP.update(state="stopped", text=text)
                else:
                    start_services()
            except Exception as error:
                SERVICE_STARTUP.update(state="failed", text=str(error))
            finally:
                SERVICE_LOCK.release()
        threading.Thread(target=control, daemon=True).start()
        return {"ok": True, "text": SERVICE_STARTUP["text"]}
    if str(body.get("action") or "") in ("autopilot-start", "autopilot-stop", "autopilot-resume", "autopilot-dismiss"):
        return autopilot_action(body)
    if str(body.get("action") or "") in ("coach-advise", "coach-test"):
        return coach_action(body)
    if str(body.get("action") or "") in ("demo-review", "demo-delete"):
        return demo_action(body)
    action, track, data = body.get("action"), body.get("track"), hub_data()
    if action == "job-replay":
        source = str(body.get("source") or "best")
        if source == "best":
            return start_job_replay(str(body.get("job") or ""), data, bool(body.get("force")))
        return start_job_replay(str(body.get("job") or ""), data, bool(body.get("force")), source)
    if action == "ksv-best":
        name = body.get("job", "")
        try:
            source = best_ksv_source(name)
        except (ValueError, FileNotFoundError) as error:
            return {"ok": False, "text": str(error)}
        return background((action, name), f"最佳模型转 KSV（{name}）", exclusive=True,
                          work_fn=lambda task: best_ksv_export(task, name, source))
    row = next((row for row in tracks() if row["track"] == track), None)
    if action == "continue-job":
        name = str(body.get("job") or "")
        job = data["jobs"].get(name)
        if not job:
            return {"ok": False, "text": "面板不认识这个任务，刷新网页后再试一次。"}
        job_track = newmap.option(job, "--map", "village_R01")
        kart = newmap.kart_of(job)
        hours = float(body.get("hours") or newmap.option(job, "--hours", "2"))
        if not 0.05 <= hours <= 24:
            return {"ok": False, "text": "训练时长要在 0.05 到 24 小时之间。"}
        repeat = job_repeat(job)
        race = job_race(job)
        # Continue from the best saved model, or the last one when the job never finished a timed race; the page may
        # ask for either one ("from"), and 教练带练 names the model itself, which may be another round's ("model").
        wanted = str(body.get("from") or "")
        if wanted not in ("", "best", "last"):
            return {"ok": False, "text": "起点只能选“最好成绩”或“最后的状态”，刷新网页再选一次。"}
        candidates = {"best": (name,), "last": (f"{name}:last",)}.get(wanted, (name, f"{name}:last"))
        if body.get("model"):
            candidates = (str(body["model"]),)
        start = None
        for candidate in candidates:
            try:
                newmap.model_of(candidate, job_track, kart, data, repeat=repeat, race=race)
                start = candidate
                break
            except SystemExit:
                continue
        if not start:
            return {"ok": False, "text": ("这个任务没有跑完过整场比赛，没有“最好成绩”的模型可用：改选“最后的状态”。" if wanted == "best" else
                                          "这个任务没有存下最后的模型：改选“最好成绩”。" if wanted == "last" else
                                          "这个任务还没有存下可用的模型，等它练出成绩后再接着练。")}
        machine = str(body.get("machine") or job.get("worker") or "")
        if machine not in data["workers"] or (farm.LOCAL_ONLY and not farm.is_local_worker(machine, data["workers"][machine])):
            machine = next((name for name, record in data["workers"].items()
                            if farm.is_local_worker(name, record) and record.get("approved")), "")
        if not machine:
            return {"ok": False, "text": "本机 worker 不可用，训练任务无法派发。"}
        # Keep every explicit training option of the old job, including its seed; only the hours change.
        settings = {}
        for flag, _, kind, default, *_ in newmap.KNOBS:
            if not visible_setting(flag):
                continue
            raw = newmap.option(job, flag, None)
            if raw is None:
                continue
            try:
                value = kind(float(raw))
            except ValueError:
                continue
            if value != default or flag == "--seed":
                settings[flag] = value
        switches = [flag for flag, *_ in newmap.SWITCHES if flag in job["args"] and visible_setting(flag)]
        advised = None
        if body.get("coach"):
            # The coach's advice for this job, as coach.py checked it: only allowed settings inside their ranges.
            advised = coach().record(name)
            if not advised:
                return {"ok": False, "text": "没有找到 AI 教练对这次训练的建议：先点“让教练分析”。"}
            settings, switches = coach_ai.apply(advised["advice"], settings, switches)
        staged = None
        if body.get("stage") is not None:
            # A stage of the 学习链 (一键训练): that stage's rewards, penalties and practice starts on the job's own settings.
            staged = newmap.chain_stage(body["stage"])
            if not staged or staged is newmap.CHAIN[0]:
                return {"ok": False, "text": "学习链里没有这一段可以接着练，刷新网页后再试。"}
            settings, switches = newmap.chain_apply(staged, settings, switches)
        # A job that learns from a KSV keeps its reference; without one its KSV settings mean nothing.
        reference = ksv_reference_of(job)
        if not reference or not ksv_reference_stored(reference["id"]):
            reference = None
            settings = {flag: value for flag, value in settings.items() if flag not in newmap.KSV_KNOBS}
        result = act({"action": "custom", "track": job_track, "machine": machine, "hours": hours, "kart": kart,
                      "start": start, "settings": settings, "switches": switches, "repeat": repeat,
                      "ksvReference": reference["id"] if reference else None,
                      **race_options.fields(race),
                      **({"tag": "coach"} if advised else {"tag": newmap.chain_tag(staged)} if staged else {})})
        if advised and result.get("ok"):
            created = autopilot_plans.DISPATCHED.search(result.get("text") or "")
            if created:
                coach().mark_applied(name, created[1])  # the next advice is told how this one turned out
        return result
    if action == "driver-update-all":
        candidates = [row for row in driver_inventory(data) if row["state"] in ("missing", "outdated", "failed")]
        if not candidates:
            return {"ok": True, "text": "当前没有待更新的司机。尚未完赛或车型资源不可用的组合暂时无法制作。"}
        return background((action,), f"更新 {len(candidates)} 个司机", exclusive=True,
                          work_fn=lambda task: update_all_drivers(task, candidates))
    if action == "driver-update":
        if not row:
            return {"ok": False, "text": "没有这张可训练的地图，请刷新面板后再选一次。"}
        kart = body.get("kart", 0)
        if isinstance(kart, bool) or not isinstance(kart, int) or kart not in {entry["id"] for entry in karts()}:
            return {"ok": False, "text": "车型不认识，刷新网页再选一次。"}
        try:
            repeat = int(body.get("repeat") or frequency.DEFAULT_REPEAT)
        except (TypeError, ValueError):
            return {"ok": False, "text": "操作频率不认识，刷新网页后再试。"}
        if not frequency.valid(repeat):
            return {"ok": False, "text": "操作频率超出范围，刷新网页后再试。"}
        try:
            race = request_race(body)
        except ValueError as error:
            return {"ok": False, "text": f"{error} 刷新网页后再试。"}
        kart_name = next(entry["name"] for entry in karts() if entry["id"] == kart)
        rhythm = "" if repeat == frequency.DEFAULT_REPEAT else f" · {frequency.label(repeat)}"
        settings = "" if race == race_options.DEFAULT else f" · {race_options.label(*race)}"
        target = f"{row['name']} · {kart_name}{settings}{rhythm}"
        args = ["driver", track, "--kart", str(kart), *race_options.cli_args(*race)]
        if repeat != frequency.DEFAULT_REPEAT:
            args += ["--repeat", str(repeat)]
        return background((action, track, kart, repeat, *race), f"更新最新跑法（{target}）",
                          *args, script=config.LIVE / "live.py",
                          success_text=f"{target}：新跑法已准备好，刷新游戏页面后生效。无需关闭离线驾驶窗口。",
                          failure_text=f"{target}：更新失败，原有司机保留。", exclusive=True)
    machine = data["workers"].get(body.get("machine"))
    machine_ok = machine is not None and (
        not farm.LOCAL_ONLY or farm.is_local_worker(body["machine"], machine))
    if action in ("start", "next", "custom") and body.get("machine") and not machine_ok:
        return {"ok": False, "text": "外部训练电脑已停用，只能派给本机 worker。"}
    if action in ("start", "next") and row and machine_ok:
        hours = float(body.get("hours") or newmap.HOURS[action])
        if not 0.05 <= hours <= 24:
            return {"ok": False, "text": "训练时长要在 0.05 到 24 小时之间。"}
        try:
            repeat = int(body.get("repeat") or frequency.DEFAULT_REPEAT)
        except (TypeError, ValueError):
            return {"ok": False, "text": "操作频率不认识，刷新网页后再试。"}
        if not frequency.valid(repeat):
            return {"ok": False, "text": "操作频率超出范围，刷新网页后再试。"}
        try:
            race = request_race(body)
        except ValueError as error:
            return {"ok": False, "text": f"{error} 刷新网页后再试。"}
        kart = int(body.get("kart") or 0)
        if kart not in {entry["id"] for entry in karts()}:
            return {"ok": False, "text": "车型不认识，刷新网页再选一次。"}
        args = [action, track, body["machine"], f"{hours:g}"]
        args += race_options.cli_args(*race)
        if repeat != frequency.DEFAULT_REPEAT:
            args += ["--repeat", str(repeat)]
        if kart:
            args += ["--kart", str(kart)]  # 0/absent keeps the exact old path: practice kart V1
        if body.get("fromFirst") is not None:
            first = newmap.latest_first_job(track, kart, data, repeat=repeat, race=race)
            if action != "next" or body.get("borrow") is not None or not first or body["fromFirst"] != first:
                return {"ok": False, "text": "只能使用本车在这张图最近一次第一步的可用存档，请刷新后再选。"}
            args += ["--from-first", first]
        if action == "next" and body.get("borrow") is not None:
            borrow = int(body["borrow"])
            # Only an explicit pick of a kart that actually has a finished model on this map is accepted.
            # borrowable() leaves the kart itself out unless a build is selected (then its stock model qualifies).
            if borrow not in {entry["id"] for entry in borrowable(track, kart, repeat, race)}:
                return {"ok": False, "text": "只能借这张图已经跑出成绩的其他车型（带改装时也可以借本车原装的模型）。刷新网页再选。"}
            args += ["--borrow-kart", str(borrow)]
        seed = body.get("seed")
        if seed is None:
            seed = secrets.randbelow(1_000_000)
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 999_999:
            return {"ok": False, "text": "随机种子要在 0 到 999999 之间。"}
        args += ["--seed", str(seed)]
        return run(*args)
    if action == "custom" and row and machine_ok:
        # 自己配一个训练: the page sends only what differs from the standard steps; newmap.py custom checks the values.
        try:
            repeat = int(body.get("repeat") or frequency.DEFAULT_REPEAT)
        except (TypeError, ValueError):
            return {"ok": False, "text": "操作频率不认识，刷新网页后再试。"}
        if not frequency.valid(repeat):
            return {"ok": False, "text": "操作频率超出范围，刷新网页后再试。"}
        try:
            race = request_race(body)
        except ValueError as error:
            return {"ok": False, "text": f"{error} 刷新网页后再试。"}
        kart = int(body.get("kart") or 0)
        if kart not in {entry["id"] for entry in karts()}:
            return {"ok": False, "text": "车型不认识，刷新网页再选一次。"}
        hours = float(body.get("hours") or 1)
        if not 0.05 <= hours <= 24:
            return {"ok": False, "text": "训练时长要在 0.05 到 24 小时之间。"}
        args = ["custom", track, body["machine"], f"{hours:g}"]
        args += race_options.cli_args(*race)
        if repeat != frequency.DEFAULT_REPEAT:
            args += ["--repeat", str(repeat)]
        if kart:
            args += ["--kart", str(kart)]
        if body.get("start"):
            name, _, which = str(body["start"]).partition(":")
            if name not in data["jobs"] or which not in ("", "last"):
                return {"ok": False, "text": "起点任务面板不认识，刷新网页再选一次。"}
            args += ["--from", str(body["start"])]
        if body.get("crossTrack"):
            # 跨赛道起步: only a model the form's list offers; newmap.py custom checks it once more.
            name = str(body.get("start") or "").partition(":")[0]
            if not name:
                return {"ok": False, "text": "跨赛道起步要先选一个其他赛道上练好的模型。"}
            problem = newmap.cross_start_problem(name, data["jobs"][name], track, repeat, race)
            if problem:
                return {"ok": False, "text": problem}
            args.append("--cross-track")
        kinds = {flag: kind for flag, _, kind, *_ in newmap.KNOBS}
        settings = dict(body.get("settings") or {})
        if any(not visible_setting(flag) for flag in settings):
            return {"ok": False, "text": "有一项设置已暂时隐藏，刷新网页后再试。"}
        if "--seed" not in settings:
            settings["--seed"] = secrets.randbelow(1_000_000)
        for flag, value in settings.items():
            if (flag not in kinds or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                    or (kinds[flag] is int and value != int(value))):
                return {"ok": False, "text": "有一项设置面板不认识，或者填的不是数，刷新网页再填一次。"}
            args += [flag, str(int(value)) if kinds[flag] is int else repr(float(value))]
        reference_id = str(body.get("ksvReference") or "")
        ksv_weight = sum(float(settings.get(flag, 0) or 0) for flag in newmap.KSV_KNOBS)
        if reference_id:
            reference = ksv_reference_stored(reference_id)
            if not reference:
                return {"ok": False, "text": "找不到这份 KSV 参考，请在“KSV 路线学习”里重新选择。"}
            if str(reference.get("track", "")).lower() != newmap.virtual_walls.base_track(track).lower():
                return {"ok": False, "text": f"这份 KSV 属于 {reference.get('track')}，不是当前地图。"}
            if ksv_weight <= 0:
                return {"ok": False, "text": "选了 KSV 参考，但走线起步、路线奖励和速度奖励都是 0；至少把一项设成大于 0。"}
            if float(settings.get("--ksv-start", 0) or 0) > 0 and not reference.get("starts"):
                return {"ok": False, "text": "这份 KSV 里没有可用的走线起步点（整场几乎都在漂移）；把“KSV 走线起步”设为 0，或换一份 KSV。"}
            args += ["--ksv-reference", reference_id]
        elif ksv_weight > 0:
            return {"ok": False, "text": "KSV 走线起步或奖励大于 0，但还没有选择参考 KSV。"}
        for flag in body.get("switches") or []:
            if flag not in {name for name, *_ in newmap.SWITCHES} or not visible_setting(flag):
                return {"ok": False, "text": "有一个开关面板不认识，刷新网页再选一次。"}
            args.append(flag)
        problem = section_problem(track, body.get("settings") or {})
        if problem:
            return {"ok": False, "text": problem}
        tag = str(body.get("tag") or "")
        if tag and not newmap.TAG.fullmatch(tag):
            return {"ok": False, "text": "备注只能用字母和数字，字母开头，最多 16 个字符。"}
        if tag:
            args += ["--tag", tag]
        if body.get("queue"):
            args.append("--queue")
        return run(*args)
    if action == "stop" and body.get("job") in data["jobs"]:
        result = run("stop", body["job"])
        if result["ok"]:
            autopilot().note_stopped(body["job"])  # its plan must not start the next step by itself
        return result
    if action == "approve" and body.get("machine") in data["workers"]:
        return run("approve", body["machine"], script=farm.HERE / "farm.py")
    if action == "worker-environment":
        import panel_services
        try:
            result = panel_services.admin({"cmd": "prepare-python", "name": body.get("machine")})
            return {"ok": True, "text": "\n".join(result["lines"])}
        except (OSError, RuntimeError) as error:
            return {"ok": False, "text": str(error)}
    if action == "restore" and row:
        return run(action, track)
    if action in ("game", "install", "replay", "probe", "probe-delete") and row:
        kart = int(body.get("kart") or 0)
        if kart not in {entry["id"] for entry in karts()}:
            return {"ok": False, "text": "车型不认识，刷新网页再选一次。"}
        try:
            repeat = int(body.get("repeat") or frequency.DEFAULT_REPEAT)
        except (TypeError, ValueError):
            return {"ok": False, "text": "操作频率不认识，刷新页面再试。"}
        if not frequency.valid(repeat):
            return {"ok": False, "text": "操作频率超出范围，刷新页面再试。"}
        try:
            race = request_race(body)
        except ValueError as error:
            return {"ok": False, "text": f"{error} 刷新页面再试。"}
        args = [action, track, *race_options.cli_args(*race)]
        if kart:
            args += ["--kart", str(kart)]
        if repeat != frequency.DEFAULT_REPEAT and action != "probe":
            args += ["--repeat", str(repeat)]
        if action == "probe-delete":
            if not list(newmap.probe_replays(kart, track, repeat=repeat, race=race)):
                return {"ok": True, "text": "这张图没有诊断回放，不需要删除。"}
            return run(*args)
        if action not in ("replay", "probe"):
            return run(*args)
        label = f"{'生成诊断回放' if action == 'probe' else '导出回放'}（{row['name']}" + (f"，车型 {kart}" if kart else "") + "）"
        if action == "replay" and body.get("job"):  # one job's model instead of the map's fastest
            name, _, which = str(body["job"]).partition(":")
            if name not in data["jobs"] or which not in ("", "last"):
                return {"ok": False, "text": "面板不认识这个任务，刷新网页再试一次。"}
            args += ["--job", str(body["job"])]
            label = label[:-1] + f"，{name} {'最后的网络' if which else '最好那场'}）"
        if action == "probe":
            try:
                repeat = int(body.get("repeat") or frequency.DEFAULT_REPEAT)
            except (TypeError, ValueError):
                return {"ok": False, "text": "操作频率不认识，刷新网页后再试。"}
            if not frequency.valid(repeat):
                return {"ok": False, "text": "操作频率超出范围，刷新网页后再试。"}
            if repeat != frequency.DEFAULT_REPEAT:
                args += ["--repeat", str(repeat)]
            if not newmap.latest_first_checkpoint(track, kart, data, repeat=repeat, race=race):
                return {"ok": False, "text": "仅支持已结束并保存检查点的第一步训练；当前没有可用存档。"}
        return background((action, track, kart, repeat, *race), label, *args)
    if action == "launch" and body.get("what") in ("hub", "web", "live"):
        return launch(body["what"])
    return {"ok": False, "text": "面板不认识这个操作，刷新网页再试一次。"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body, kind="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def map_viewer(self):
        """A map-viewer handler sharing this request's socket and stream state."""
        handler = map_viewer_handler()
        viewer = handler.__new__(handler)
        viewer.__dict__ = self.__dict__
        return viewer

    def guarded(self, answer):
        # Only this computer's own page may talk to the panel: it can start training and write into the game's folder.
        if self.headers.get("Host") not in {origin.split("//")[1] for origin in OWN_ORIGINS}:
            return self.reply(403, {"error": "forbidden"})
        try:
            answer()
        except StopIteration:
            self.reply(404, {"error": "没有这张图"})
        except Exception as error:  # the page shows it; folders are cut out because they name the Windows user
            message = re.sub(r"[A-Za-z]:\\[^\s'\"]*", "…", f"{type(error).__name__}: {error}")
            print(f"请求 {self.path} 失败：{message}", flush=True)
            self.reply(500, {"error": message})

    def do_GET(self):
        url = urlparse(self.path)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}

        def answer():
            kart = int(query.get("kart") or 0)
            if url.path == "/":
                self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/panel.css":
                self.reply(200, PAGE_CSS.read_bytes(), "text/css; charset=utf-8")
            elif url.path == "/panel-core.js":
                self.reply(200, PAGE_CORE.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-api.js":
                self.reply(200, PAGE_API.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-appearance.js":
                self.reply(200, PAGE_APPEARANCE.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-updates.js":
                self.reply(200, PAGE_UPDATES.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-notes.js":
                self.reply(200, PAGE_NOTES.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-catalog.js":
                self.reply(200, PAGE_CATALOG.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-task-setup.js":
                self.reply(200, PAGE_TASK_SETUP.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-novice.js":
                self.reply(200, PAGE_NOVICE.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-coach.js":
                self.reply(200, PAGE_COACH.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-replays.js":
                self.reply(200, PAGE_REPLAYS.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-spectate.js":
                self.reply(200, PAGE_SPECTATE.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel-demos.js":
                self.reply(200, PAGE_DEMOS.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/panel.js":
                self.reply(200, PAGE_JS.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/api/panel-health":
                self.reply(200, {"application": config.PANEL_APPLICATION,
                                 "contract": config.PANEL_CONTRACT,
                                 "pid": os.getpid(), "started": STARTED})
            elif url.path == "/api/static":
                self.reply(200, static_catalog())
            elif url.path == "/api/ksv-library":
                self.reply(200, ksv_library.scan(force=query.get("force") == "1"))
            elif url.path == "/api/ksv-reference-choices":
                self.reply(200, ksv_reference_choices(query.get("track", "")))
            elif url.path == "/api/overview":
                self.reply(200, overview(kart, "kart" not in query, query_race(query)))
            elif url.path == "/api/environment":
                self.reply(200, environment_status())
            elif url.path == "/api/appearance":
                self.reply(200, {"settings": appearance.load(), "catalog": appearance.catalog()})
            elif url.path == "/api/engine":
                # 物理引擎: which env server the trainings dispatched from here run on (rl/native_engine.py).
                self.reply(200, native_engine.status(newmap.CLIENT))
            elif url.path == "/api/updates":
                self.reply(200, panel_updates.status())
            elif url.path == "/api/update-guide":
                self.reply(200, panel_updates.update_guide())
            elif url.path == "/api/model-export":
                try:
                    data, filename = model_export(query.get("job", ""), query.get("which", ""))
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                except FileNotFoundError as error:
                    return self.reply(404, {"error": str(error)})
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif url.path == "/api/keys-export":
                try:
                    data, filename = keys_export(query.get("job", ""))
                except FileNotFoundError as error:
                    return self.reply(404, {"error": str(error)})
                except KeysExportBusy as error:
                    return self.reply(409, {"error": str(error)})
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                except subprocess.TimeoutExpired:
                    return self.reply(504, {"error": "生成指法超时，请稍后重试。"})
                except (OSError, RuntimeError) as error:
                    return self.reply(500, {"error": str(error)})
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{quote(filename, safe="._-")}"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif url.path == "/api/ksv-best-download":
                with LOCK:
                    result = KSV_RESULTS.get(query.get("id", ""))
                if result is None:
                    return self.reply(404, {"error": "这个 KSV 已过期或面板已重启，请重新生成。"})
                data, filename = result
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{quote(filename, safe="._-")}"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif url.path == "/api/spectate-ksv":
                try:
                    path, filename = spectate.download(query.get("id", ""))
                    data = path.read_bytes()
                except (KeyError, OSError):
                    return self.reply(404, {"error": "这个合并 KSV 不存在或已被移动。"})
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{quote(filename, safe="._-")}"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif url.path == "/api/ai-export":
                found = live_export()
                if not found:
                    return self.reply(404, {"error": "AI 现场还没有完成并提交一场比赛"})
                data = json.dumps(found, ensure_ascii=False).encode("utf-8")
                filename = quote(live_export_filename(found), safe="._-")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif url.path == "/api/replays":
                self.reply(200, {"replays": replay_library().catalog()})
            elif url.path in ("/api/race", "/api/replay"):
                library = replay_library()
                ident = query.get("id") or next(iter(library.files()), "")
                try:
                    raw = library.read(ident)
                except KeyError:
                    return self.reply(404, {"error": "回放不存在"})
                except (ValueError, OSError) as error:
                    return self.reply(422, {"error": f"回放文件无法播放：{error}"[:240]})
                zipped = "gzip" in self.headers.get("Accept-Encoding", "")
                data = gzip.compress(raw, compresslevel=3) if zipped else raw
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Vary", "Accept-Encoding")
                if zipped:
                    self.send_header("Content-Encoding", "gzip")
                self.end_headers()
                self.wfile.write(data)
            elif url.path == "/race":
                location = "/race/" + (f"?{url.query}" if url.query else "")
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif url.path in ("/race/", "/race/index.html"):
                self.reply(200, RACE_INDEX.read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/race/style.css":
                self.reply(200, RACE_STYLE.read_bytes(), "text/css; charset=utf-8")
            elif url.path == "/race/viewer.js":
                if not RACE_BUNDLE.is_file():
                    return self.reply(503, "比赛播放器资源尚未准备好，请稍后重试。", "text/plain; charset=utf-8")
                self.reply(200, RACE_BUNDLE.read_bytes(), "text/javascript; charset=utf-8")
            elif url.path == "/api/diagnostics":
                data, filename = diagnostics.create_archive()
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f'attachment; filename="{quote(filename, safe="._-")}"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif url.path == "/api/map":
                try:
                    repeat = int(query.get("repeat") or frequency.DEFAULT_REPEAT)
                except ValueError:
                    repeat = frequency.DEFAULT_REPEAT
                if not frequency.valid(repeat):
                    repeat = frequency.DEFAULT_REPEAT
                self.reply(200, detail(query.get("track", ""), kart, repeat, query_race(query)))
            elif url.path == "/api/trace":
                found = trace(query.get("track", ""), query.get("file", ""), kart)
                self.reply(200 if found else 404, found or {"error": "没有这个录像"})
            elif url.path == "/api/sections":
                self.reply(200, track_sections(query.get("track", "")))
            elif url.path == "/api/demos":
                self.reply(200, demo_rows(query.get("track", "")))
            elif url.path == "/api/demo-download":
                try:
                    file = demos.path_of(query.get("demo", ""))
                except ValueError as error:
                    return self.reply(404, {"error": str(error)})
                data = file.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{quote(file.name, safe="._-")}"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif url.path == "/api/coach":
                self.reply(200, coach().public())
            elif url.path == "/api/coach-advice":
                name = query.get("job", "")
                if name not in hub_data()["jobs"]:
                    return self.reply(404, {"error": "没有这个任务"})
                self.reply(200, coach_status(name))
            elif url.path == "/api/lineage":
                found = lineage(query.get("job", ""))
                self.reply(200 if found else 404, found or {"error": "没有这个任务的继承记录"})
            elif url.path == "/api/job":
                found = job_detail(query.get("name", ""))
                self.reply(200 if found else 404, found or {"error": "没有这个任务"})
            elif url.path == "/api/evolution":
                # The newest record-breaking races of a training chain: what "进化赛" can put in one race.
                try:
                    self.reply(200, spectate.evolution_summary(query.get("job", ""), hub_data()))
                except ValueError as error:
                    self.reply(400, {"error": str(error)})
            elif url.path == "/api/task":
                with LOCK:
                    found = TASKS.get(query.get("id", ""))
                    found = json.loads(json.dumps(found)) if found else None
                self.reply(200 if found else 404, found or {"error": "没有这个后台任务"})
            elif url.path == "/maps":
                location = "/maps/" + (f"?{url.query}" if url.query else "")
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif url.path.startswith("/maps/") or url.path.startswith(("/p3553/", "/__p3553/", "/assets/")):
                if url.path.startswith("/maps/"):
                    self.path = "/" + url.path[len("/maps/"):] + (f"?{url.query}" if url.query else "")
                self.map_viewer()._get()
            elif url.path.startswith("/img/"):
                # Only a bare track id from the map table, so no path traversal. Track ids are [A-Za-z0-9_].
                tid = url.path[len("/img/"):].strip().lower()
                # A virtual map reuses its base track's artwork.
                base = tid.split("-vw-", 1)[0]
                if re.fullmatch(r"[a-z0-9_-]+", tid) and re.fullmatch(r"[a-z0-9_]+", base):
                    image = TRACK_IMG / f"{base}.png"
                    if not image.is_file() and base.endswith("_rvs"):
                        image = TRACK_IMG / f"{base[:-4]}.png"
                    if image.is_file():
                        self.reply(200, image.read_bytes(), "image/png")
                    else:
                        self.reply(404, b"", "image/png")
                else:
                    self.reply(404, b"", "image/png")
            elif url.path.startswith("/kart-img/"):
                # Only a bare numeric kart id, so no path traversal.
                name = url.path[len("/kart-img/"):].strip()
                if re.fullmatch(r"\d{1,6}\.webp", name):
                    image = KART_IMG / name
                    if image.is_file():
                        self.reply(200, image.read_bytes(), "image/webp")
                    else:
                        self.reply(404, b"", "image/webp")
                else:
                    self.reply(404, b"", "image/webp")
            else:
                self.reply(404, {"error": "not found"})
        self.guarded(answer)

    def do_POST(self):
        def answer():
            origin = self.headers.get("Origin")
            # The wall editor is served under /maps/ but its store belongs to
            # the map-viewer handler.  Forward the write instead of duplicating
            # the validation and JSON layout here.
            if self.path.startswith("/maps/api/virtual-walls"):
                self.path = self.path[len("/maps"):]
                self.map_viewer().do_POST()
                return
            if self.path == "/api/updates":
                allowed_origins = {f"http://127.0.0.1:{self.server.server_port}",
                                   f"http://localhost:{self.server.server_port}"}
                if (origin and origin not in allowed_origins) or self.headers.get_content_type() != "application/json":
                    return self.reply(403, {"error": "请求来源不正确。"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 4096:
                        raise ValueError("设置内容无效。")
                    settings = panel_updates.save_settings(json.loads(self.rfile.read(size)))
                except (ValueError, UnicodeError) as error:
                    return self.reply(400, {"error": str(error)})
                return self.reply(200, {"settings": settings})
            if self.path == "/api/coach":
                # The key is written to this computer only; the answer carries its last four characters at most.
                if (origin and origin not in OWN_ORIGINS) or self.headers.get_content_type() != "application/json":
                    return self.reply(403, {"error": "forbidden"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 4096:
                        raise ValueError("设置内容无效。")
                    settings = coach().save(json.loads(self.rfile.read(size)))
                except (ValueError, UnicodeError) as error:
                    return self.reply(400, {"error": str(error)})
                return self.reply(200, {"settings": settings})
            if self.path == "/api/engine":
                if (origin and origin not in OWN_ORIGINS) or self.headers.get_content_type() != "application/json":
                    return self.reply(403, {"error": "forbidden"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 256:
                        raise ValueError("引擎设置请求大小无效。")
                    native_engine.save_setting(json.loads(self.rfile.read(size)).get("engine"))
                except (ValueError, UnicodeError, AttributeError) as error:
                    return self.reply(400, {"error": str(error)})
                return self.reply(200, native_engine.status(newmap.CLIENT))
            if self.path == "/api/appearance":
                if (origin and origin not in OWN_ORIGINS) or self.headers.get_content_type() != "application/json":
                    return self.reply(403, {"error": "forbidden"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 2048:
                        raise ValueError("外观设置请求大小无效。")
                    settings = appearance.save(json.loads(self.rfile.read(size)))
                except (ValueError, UnicodeError) as error:
                    return self.reply(400, {"error": str(error)})
                return self.reply(200, {"settings": settings})
            if self.path == "/api/environment-repair":
                origin = self.headers.get("Origin")
                allowed_origins = {f"http://127.0.0.1:{self.server.server_port}",
                                   f"http://localhost:{self.server.server_port}"}
                if origin and origin not in allowed_origins:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                if os.name != "nt":
                    return self.reply(400, {"error": "自动修复只支持 Windows，请在项目目录运行 setup.command。"})
                root = config.ROOT
                setup = root / "setup.bat"
                if not setup.is_file():
                    return self.reply(404, {"error": "找不到 setup.bat，请重新解压项目文件。"})
                subprocess.Popen(["cmd.exe", "/c", "start", "", str(setup)], cwd=root,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                self.reply(200, {"ok": True, "text": "已打开修复窗口；完成后回到面板刷新检查。"})
                return
            if self.path == "/api/model-import":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "forbidden"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if size <= 0 or size > model_import.MAX_BYTES:
                        return self.reply(413, {"error": "PT 文件为空或超过 64 MB。"})
                    if self.headers.get("Content-Type", "").split(";")[0] != "application/octet-stream":
                        return self.reply(400, {"error": "请上传 PT 文件。"})
                    payload = self.rfile.read(size)
                    if len(payload) != size:
                        return self.reply(400, {"error": "上传内容不完整，请重试。"})
                    result = model_import.import_model(unquote(self.headers.get("X-Model-Filename", "")), payload,
                        farm.STATE, farm.RUNS, tracks(), {entry["id"] for entry in karts()})
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                return self.reply(200, result)
            if self.path == "/api/ksv-reference":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                # The page sends either the file itself, or the name of one already in the KSV library.
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if size <= 0 or size > 32 * 1024 * 1024:
                        return self.reply(413, {"error": "KSV 文件为空或超过 32 MB。"})
                    kind = self.headers.get("Content-Type", "").split(";")[0]
                    payload = self.rfile.read(size)
                    if len(payload) != size:
                        return self.reply(400, {"error": "上传内容不完整，请重试。"})
                    if kind == "application/json":
                        request = json.loads(payload)
                        if not isinstance(request, dict):
                            return self.reply(400, {"error": "请求格式不正确。"})
                        path = ksv_library._safe_path(request.get("library"))
                        if not path.is_file():
                            return self.reply(400, {"error": "KSV 文件库里没有这个文件，请重新扫描后再选。"})
                        return self.reply(200, ksv_reference_make(path.read_bytes(), str(request.get("track") or ""), path.name))
                    if kind != "application/octet-stream":
                        return self.reply(400, {"error": "请上传 KSV 文件。"})
                    return self.reply(200, ksv_reference_make(payload, unquote(self.headers.get("X-Track", "")),
                                                              unquote(self.headers.get("X-KSV-Filename", ""))))
                except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as error:
                    return self.reply(400, {"error": str(error) or "KSV 参考读取失败。"})
            if self.path == "/api/replay-delete":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                    return self.reply(400, {"error": "删除录像的请求格式不正确。"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 4096:
                        raise ValueError("删除录像的请求内容无效。")
                    body = json.loads(self.rfile.read(size))
                    ident = body.get("id") if isinstance(body, dict) else None
                    if not isinstance(ident, str) or not ident:
                        raise ValueError("缺少要删除的录像。")
                    library = replay_library()
                    path = library.files().get(ident)
                    if path is None:
                        return self.reply(404, {"error": "录像不存在或已经被删除。"})
                    merged = None
                    try:
                        replay = json.loads(path.read_text("utf-8"))
                        merged = ((replay.get("metadata") or {}).get("replay") or {}).get("mergedKsv")
                    except (OSError, ValueError, AttributeError):
                        pass
                    library.delete(ident)
                except KeyError:
                    return self.reply(404, {"error": "录像不存在或已经被删除。"})
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                except OSError as error:
                    return self.reply(500, {"error": f"删除录像失败：{error}"})
                try:
                    merged_deleted = spectate.delete_merged(merged) if isinstance(merged, str) else False
                except OSError:
                    merged_deleted = False
                return self.reply(200, {"ok": True, "name": path.stem,
                                        "mergedKsvDeleted": merged_deleted})
            if self.path == "/api/evolution-merge":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 4096:
                        raise ValueError("训练任务请求无效。")
                    if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                        return self.reply(400, {"error": "请选择训练任务。"})
                    payload = json.loads(self.rfile.read(size))
                    if not isinstance(payload, dict):
                        raise ValueError("训练任务请求无效。")
                    if not SPECTATE_LOCK.acquire(blocking=False):
                        return self.reply(409, {"error": "另一场 KSV 赛事正在合并，请等它完成后再试。"})
                    try:
                        # count: how many of the newest records share the race, 1 to spectate.EVOLUTION_LIMIT.
                        result = spectate.merge_evolution(payload.get("job", ""), hub_data(),
                                                          payload.get("count", spectate.EVOLUTION_LIMIT))
                    finally:
                        SPECTATE_LOCK.release()
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                except FileNotFoundError as error:
                    return self.reply(400, {"error": str(error)})
                except subprocess.TimeoutExpired:
                    return self.reply(504, {"error": "合并超时，请稍后重试。"})
                except (OSError, RuntimeError) as error:
                    return self.reply(500, {"error": str(error)})
                return self.reply(200, result)
            if self.path == "/api/ksv-library-upload":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 160 * 1024 * 1024:
                        raise ValueError("KSV 导入内容为空或过大。")
                    if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                        return self.reply(400, {"error": "请选择 KSV 文件。"})
                    if not SPECTATE_LOCK.acquire(blocking=False):
                        return self.reply(409, {"error": "另一个 KSV 任务正在处理，请稍后再试。"})
                    try:
                        result = ksv_library.upload_many(json.loads(self.rfile.read(size)))
                    finally:
                        SPECTATE_LOCK.release()
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                except (OSError, RuntimeError) as error:
                    return self.reply(500, {"error": str(error)})
                return self.reply(200, result)
            if self.path == "/api/ksv-library-delete":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                    return self.reply(400, {"error": "删除请求格式不正确。"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 4096:
                        raise ValueError("删除请求内容无效。")
                    body = json.loads(self.rfile.read(size))
                    if not isinstance(body, dict):
                        raise ValueError("删除请求内容无效。")
                    if not SPECTATE_LOCK.acquire(blocking=False):
                        return self.reply(409, {"error": "另一个 KSV 任务正在处理，请稍后再试。"})
                    try:
                        result = ksv_library.delete(body.get("path", ""))
                    finally:
                        SPECTATE_LOCK.release()
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                except (OSError, RuntimeError) as error:
                    return self.reply(500, {"error": str(error)})
                return self.reply(200, result)
            if self.path == "/api/ksv-library-dedupe":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                if not SPECTATE_LOCK.acquire(blocking=False):
                    return self.reply(409, {"error": "另一个 KSV 任务正在处理，请稍后再试。"})
                try:
                    result = ksv_library.dedupe()
                except (OSError, RuntimeError) as error:
                    return self.reply(500, {"error": str(error)})
                finally:
                    SPECTATE_LOCK.release()
                return self.reply(200, result)
            if self.path == "/api/ksv-library-open":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                try:
                    return self.reply(200, {"ok": True, "folder": ksv_library.open_folder()})
                except OSError as error:
                    return self.reply(500, {"error": str(error)})
            if self.path == "/api/ksv-library-merge":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 64 * 1024:
                        raise ValueError("KSV 合并请求无效。")
                    if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                        return self.reply(400, {"error": "请选择要合并的 KSV。"})
                    payload = json.loads(self.rfile.read(size))
                    if not isinstance(payload, dict):
                        raise ValueError("KSV 合并请求无效。")
                    if not SPECTATE_LOCK.acquire(blocking=False):
                        return self.reply(409, {"error": "另一场 KSV 赛事正在合并，请等它完成后再试。"})
                    try:
                        result = ksv_library.merge(paths=payload.get("paths"), track=payload.get("track"))
                    finally:
                        SPECTATE_LOCK.release()
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                except subprocess.TimeoutExpired:
                    return self.reply(504, {"error": "合并超时，请稍后重试。"})
                except (OSError, RuntimeError) as error:
                    return self.reply(500, {"error": str(error)})
                return self.reply(200, result)
            if self.path == "/api/ksv-merge":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if size <= 0 or size > 96 * 1024 * 1024:
                        return self.reply(413, {"error": "KSV 合计内容为空或过大。"})
                    if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                        return self.reply(400, {"error": "请上传 KSV 文件。"})
                    payload = self.rfile.read(size)
                    if len(payload) != size:
                        return self.reply(400, {"error": "上传内容不完整，请重试。"})
                    if not SPECTATE_LOCK.acquire(blocking=False):
                        return self.reply(409, {"error": "另一场 KSV 赛事正在合并，请等它完成后再试。"})
                    try:
                        result = spectate.merge_payload(json.loads(payload))
                    finally:
                        SPECTATE_LOCK.release()
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                except FileNotFoundError as error:
                    return self.reply(400, {"error": str(error)})
                except subprocess.TimeoutExpired:
                    return self.reply(504, {"error": "合并超时，请稍后重试。"})
                except (OSError, RuntimeError) as error:
                    return self.reply(500, {"error": str(error)})
                return self.reply(200, result)
            if self.path == "/api/demo-upload":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if size <= 0 or size > demos.MAX_BYTES:
                        return self.reply(413, {"error": "指法文件为空或超过 32 MB。"})
                    payload = self.rfile.read(size)
                    if len(payload) != size:
                        return self.reply(400, {"error": "上传内容不完整，请重试。"})
                    return self.reply(200, demo_upload(payload))
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                except OSError as error:
                    return self.reply(500, {"error": str(error)})
            if self.path == "/api/fingering":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if size <= 0 or size > 32 * 1024 * 1024:
                        return self.reply(413, {"error": "指法文件为空或超过 32 MB。"})
                    payload = self.rfile.read(size)
                    if len(payload) != size:
                        return self.reply(400, {"error": "上传内容不完整，请重试。"})
                    mode = self.headers.get("X-Fingering-Mode", "check")
                    if mode not in ("check", "standard", "core"):
                        return self.reply(400, {"error": "操作类型无效，请刷新面板后重试。"})
                    result, filename, note = fingering_file(payload, mode)
                except ValueError as error:
                    return self.reply(400, {"error": str(error)})
                if filename is None:
                    return self.reply(200, result)
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{quote(filename, safe="._-")}"')
                if note:
                    self.send_header("X-Fingering-Note", quote(note, safe=""))
                self.send_header("Content-Length", str(len(result)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(result)
                return
            if self.path == "/api/ksv-convert":
                if origin and origin not in OWN_ORIGINS:
                    return self.reply(403, {"error": "请求来源不正确，请从本机面板重试。"})
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if size <= 0 or size > 32 * 1024 * 1024:
                        return self.reply(413, {"error": "指法文件为空或超过 32 MB。"})
                    if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                        return self.reply(400, {"error": "请选择 AI 指法 JSON 文件。"})
                    payload = self.rfile.read(size)
                    if len(payload) != size:
                        return self.reply(400, {"error": "上传内容不完整，请重试。"})
                    mode = self.headers.get("X-KSV-Mode", "download")
                    if mode not in ("download", "install"):
                        return self.reply(400, {"error": "操作类型无效，请刷新面板后重试。"})
                    if not KSV_LOCK.acquire(blocking=False):
                        return self.reply(409, {"error": "另一个 KSV 正在制作，请等它完成后再试。"})
                    try:
                        data, filename, details = ksv_convert(payload, install=mode == "install")
                    finally:
                        KSV_LOCK.release()
                except (ValueError, FileNotFoundError) as error:
                    return self.reply(400, {"error": str(error)})
                except subprocess.TimeoutExpired:
                    return self.reply(504, {"error": "转换超过 30 秒，未改动玩家资料。请稍后再试。"})
                except OSError as error:
                    return self.reply(500, {"error": f"读取或写入文件失败：{error}"})
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{quote(filename, safe="._-")}"')
                self.send_header("X-KSV-Result", quote(details, safe="=;,_-. "))
                self.send_header("X-KSV-Installed", "1" if mode == "install" else "0")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path != "/api/do" or (origin and origin not in OWN_ORIGINS) or "application/json" not in self.headers.get("Content-Type", ""):
                return self.reply(403, {"error": "forbidden"})
            self.reply(200, act(json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")))
        self.guarded(answer)


def start_services():
    import panel_services
    try:
        text = panel_services.ensure_services(hub_data, lan_address)
        SERVICE_STARTUP.update(state="done", text=text)
    except Exception as error:
        text = f"自动启动未完成：{error}"
        SERVICE_STARTUP.update(state="failed", text=text)
    print(text, flush=True)


def main():
    global PORT, OWN_ORIGINS, AUTOPILOT_WATCHING
    try:
        process_lifetime.install()
    except OSError as error:
        print(f"进程生命周期保护未启用：{error}", flush=True)
    if "--port" in sys.argv[1:-1]:  # a second panel beside the one in use, to try a change of the panel itself
        PORT = int(sys.argv[sys.argv.index("--port") + 1])
        OWN_ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
    address = f"http://127.0.0.1:{PORT}/"
    if listening(PORT):
        state = running_panel_state(PORT)
        if state == "ready":
            print("面板已经开着了，网页已重新打开。")
            if "--no-browser" not in sys.argv:
                webbrowser.open(address)
            return
        if state in ("legacy", "stale") and stop_stale_panel(PORT):
            print("检测到旧版面板，已停止旧进程，正在启动新版…", flush=True)
        else:
            print("训练面板端口被旧版或无法确认的程序占用，请关闭后重新运行 start.bat。", flush=True)
            return
    try:
        node = replay_node()
        if not node:
            raise ValueError("找不到 Node.js，请先完成项目安装")
        build_viewers(config.ROOT, config.CACHE / "workspace", node)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"回放与地图资源准备失败：{error}；训练面板仍会启动。", flush=True)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as error:
        print(f"训练面板启动失败：{error}", flush=True)
        return
    if "--no-browser" not in sys.argv:
        webbrowser.open(address)
    if (PORT == DEFAULT_PORT or "--start-services" in sys.argv) and "--no-services" not in sys.argv:
        # Local enrolment is now the normal panel workflow. Also allow existing loopback workers in this process.
        os.environ["KART_TRAIN_HERE"] = "1"
        AUTOPILOT_WATCHING = True
        threading.Thread(target=autopilot().run_forever, daemon=True).start()
        SERVICE_STARTUP.update(state="starting", text="正在启动派活程序并接入本机训练电脑…")
        SERVICE_LOCK.acquire()
        def startup():
            try:
                start_services()
            finally:
                SERVICE_LOCK.release()
        threading.Thread(target=startup, daemon=True).start()
    print(f"训练面板已打开：{address}\n" + (
        "关闭这个窗口会同时停止后台服务、训练进程和相关 Node.js / Python 进程。" if os.name == "nt" else
        # macOS / Linux: the hub and worker run in their own sessions and outlive this window.
        "关掉这个窗口只会关掉面板网页，正在进行的训练会在后台继续；再运行一次 start 就能回到面板。\n"
        "想彻底停止：先在面板里停止训练，或在“服务诊断”里点“停止后台服务”。"), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
