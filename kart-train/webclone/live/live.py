"""AI 现场开车（网页里看训练好的 AI 跑真图）的工具。在 webclone\\live 里运行。

  python live.py driver 图 [--kart 编号]  导出这张图和车型的最优 AI 司机（默认练习车），并与训练端核对
  python live.py page           开离线驾驶页面（自己开 / AI / 指法重放）：需要时先打包、给练出成绩的图补齐 AI 司机，再开服务并打开浏览器（http://127.0.0.1:8895/），关掉窗口即停
  python live.py drivers        给所有练出成绩的图补齐 AI 司机，有更好的模型就换成新的（page 开头会自动做这一步）
  python live.py build          重新打包 AI 页面（网页版源码加上 AI 接管的几处调用）
  python live.py selftest 图    自检：后台开一个浏览器让 AI 在页面里跑完这张图，逐拍和训练端的记录核对（比这张图的成绩多一分钟左右）
  python live.py selftest 图 [--kart 编号] [--uncapped | --hz60]  指定车型；--uncapped 检查高刷新率，--hz60 模拟普通 60 Hz 显示器

图用编号（例如 village_R01）。做好的司机文件在 webclone\\live\\drivers 里，打包好的页面在
webclone\\KartSim-src\\client\\dist-ai 里，都只留在本机。
"""
import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.request
import webbrowser
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent / "rl")]
import config
import frequency
import kart_build
import race_options
from action_space import encode_actions  # noqa: E402

CLIENT = config.CLIENT
DRIVERS = config.LIVE_DRIVERS
PAGE = config.CLIENT / "dist-ai"
PORT = config.LIVE_PORT
# what a driver file holds besides the model; files of another version are made again (outdated_drivers)
DRIVER_VERSION = 8
# copied next to the game client and bundled there, like the training environment (train.prepare)
SOURCES = ["action-space.ts", "finish-context.ts", "route-shortcuts.ts", "stationary-roads.ts", "rail-config.ts",
           "live-policy.ts", "live-observe.ts", "live-driver.ts", "repeat-action.ts", "repeat-policy.ts", "live-ref.ts", "live-trajectory.ts", "obstacle-scene.ts",
           "virtual-walls.mjs"]
PAGE_SOURCES = ["live-clock.ts", "live-hook.ts", "live-appearance.ts", "live-policy.ts", "live-observe.ts", "live-driver.ts", "repeat-action.ts", "repeat-policy.ts", "live-trajectory.ts",
                "live-replays.ts", "action-space.ts", "finish-context.ts", "vite.ai.config.ts"]


def source_file(name):
    return (config.BENCH if name in ("action-space.ts", "finish-context.ts", "route-shortcuts.ts",
                                     "stationary-roads.ts", "rail-config.ts", "obstacle-scene.ts",
                                     "virtual-walls.mjs") else HERE) / name


def bundle_reference(train):
    stale = False
    for name in SOURCES:
        src, dst = source_file(name), CLIENT / name
        if not dst.exists() or src.read_bytes() != dst.read_bytes():
            shutil.copyfile(src, dst)
            stale = True
    # train.prepare() bundles the training environment first; live-ref has to be redone whenever that changed too
    newest = max((CLIENT / name).stat().st_mtime for name in [*SOURCES, "kartenv.ts", "kartrl.ts"])
    out = CLIENT / "live-ref.mjs"
    if stale or not out.exists() or out.stat().st_mtime < newest:
        train.run(["node", "esbuild-bench.mjs", "live-ref.ts", "live-ref.mjs"], CLIENT)


def driver_id(track_id, kart, repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT):
    """One driver per map/kart/race/rhythm: all defaults keep the original names."""
    base = f"{track_id}-k{kart}" if kart else track_id
    return base + race_options.tag(*race) + frequency.tag(repeat)


def kart_name(kart):
    if not kart:
        return "练习用卡丁车 V1"
    try:
        path = config.API / "api_shop_catalog.json"
        return next(item["name"] for item in json.loads(path.read_text("utf-8"))["items"]
                    if item.get("kind") == "kart" and item.get("itemId") == kart)
    except (OSError, ValueError, StopIteration):
        return f"车型 {kart}"


def driver_profile_digest(kart):
    """Invalidate only drivers whose real resource-derived kart configuration changed."""
    import train
    # The panel asks for every map/kart on each refresh; parsing the large
    # profile file each time dominated the inventory. Re-read only on change.
    try:
        stat = (train.CLIENT / "kart-profiles.json").stat()
    except OSError:
        return train.kart_profile_digest(kart)
    key = (kart, stat.st_mtime_ns, stat.st_size)
    if key not in PROFILE_DIGESTS:
        PROFILE_DIGESTS[key] = train.kart_profile_digest(kart)
    return PROFILE_DIGESTS[key]


PROFILE_DIGESTS = {}


def training_finish_drift_guard(run_dir):
    """Read the training switch; missing config means a legacy run."""
    try:
        config = json.loads((run_dir / "config.json").read_text("utf-8"))
    except (OSError, ValueError):
        return False
    return config.get("finish_drift_guard") is True


class DriverBuildBusy(SystemExit):
    pass


@contextmanager
def driver_build_lock():
    """Panel updates and page startup share temporary files and the reference bundle."""
    DRIVERS.mkdir(exist_ok=True)
    with (DRIVERS / ".driver-build.lock").open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if not handle.tell():
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise DriverBuildBusy("另一个窗口正在制作 AI 司机，请等它完成后再更新。") from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def cmd_driver(key, kart=0, repeat=None, race=race_options.DEFAULT):
    with driver_build_lock():
        _cmd_driver(key, kart, frequency.DEFAULT_REPEAT if repeat is None else repeat, race)


def _cmd_driver(key, kart=0, repeat=frequency.DEFAULT_REPEAT, race=race_options.DEFAULT):
    import numpy as np
    import newmap
    import train

    # newmap prepends rl/ to sys.path, and rl/export_policy.py has a different API. Load our file explicitly,
    # even when the training exporter has already been imported and cached under the same module name.
    spec = importlib.util.spec_from_file_location("_kart_live_export_policy", HERE / "export_policy.py")
    export_policy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(export_policy)

    row = newmap.find_map(key)
    track_id = row["track"]
    if newmap.virtual_walls.is_virtual(track_id):
        raise SystemExit("这张虚拟地图只用于训练（空气墙不在游戏里），不能生成 AI 司机。")
    trained, source = newmap.best_job(track_id, kart, repeat=repeat, race=race)
    track_file, about = train.prepare(track_id)
    laps = int(about.get("laps") or row["laps"])
    bundle_reference(train)
    DRIVERS.mkdir(exist_ok=True)
    ident = driver_id(track_id, kart, repeat, race)
    model, draft, prefix = DRIVERS / f"{ident}.tmp.pt", DRIVERS / f"{ident}.tmp.json", DRIVERS / ident
    shutil.copyfile(newmap.farm.RUNS / source / "best.pt", model)  # a copy: training may replace the file meanwhile
    try:
        metadata = {"kart": kart, "kartName": kart_name(kart), "repeat": repeat,
                    **race_options.fields(race),
                    "speed": race_options.speed(*race), "booster": race_options.booster(race[0]),
                    "profileDigest": driver_profile_digest(kart),
                    "finishDriftGuard": training_finish_drift_guard(newmap.farm.RUNS / source),
                    "builderDigest": driver_builder_digest()}
        if race_options.build_of(race):
            # A driver of a built kart only takes over a kart with the same build in the game's garage.
            metadata["buildLabel"] = kart_build.label(race_options.build_of(race))
        export_policy.export(model, draft, track_id, row["name"], laps, 0, source, metadata)
        print(f"用 {source} 的模型（训练时最好 {trained:.2f} 秒），在命令行里跑两场核对，大约半分钟…", flush=True)
        def reference_run():
            return subprocess.run(["node", "live-ref.mjs", track_file, "practiceV1-param.xml", str(draft), str(laps), str(prefix)],
                                  cwd=CLIENT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        run = reference_run()
        # Some older runs were recorded before the finish-drift switch was made
        # part of the training config. If the tagged mode fails but the legacy
        # mode reproduces the trainer exactly, keep the legacy mode in the driver
        # metadata instead of making the live driver alter a verified model.
        if run.returncode != 0 and metadata["finishDriftGuard"]:
            legacy_metadata = {**metadata, "finishDriftGuard": False}
            export_policy.export(model, draft, track_id, row["name"], laps, 0, source, legacy_metadata)
            legacy = reference_run()
            if legacy.returncode == 0:
                metadata = legacy_metadata
                run = legacy
                print("RESULT 旧模型兼容：按训练时的旧规则（禁漂关闭）核对通过", flush=True)
        print(run.stdout.strip(), flush=True)
        if run.returncode != 0:
            raise SystemExit("没做成：页面那套开法和训练环境没对上（见上面的 RESULT）。\n" + run.stderr[-800:])
        ref = json.loads(Path(f"{prefix}-ref.json").read_text("utf-8"))
        # the same observations through the trainer's own torch code: does the page's arithmetic pick the same keys?
        seen = np.fromfile(f"{prefix}-obs.bin", dtype="<f4").reshape(len(ref["actions"]), -1)
        torch_choices = export_policy.reference(model, seen)
        torch_actions = encode_actions(np.asarray(torch_choices)[:, :5]).tolist()
        other = sum(1 for a, b in zip(torch_actions, ref["policyActions"]) if a != b)
        if ref.get("repeatChoices") is not None:
            repeat_choices = [a[5] for a in torch_choices]
            other += sum(a != b for a, b in zip(repeat_choices, ref["repeatChoices"]))
        print(f"RESULT torch 对照：{len(torch_actions)} 次决定里，按键和训练端算法不同的有 {other} 次")
        if other:
            raise SystemExit("没做成：页面的算法和训练端的算法在同样的输入下按了不同的键。")
        # The page refuses takeover if its real kart differs from this verified reference.
        export_policy.export(model, draft, track_id, row["name"], laps, ref["seconds"], source,
                             {**metadata, "tuning": ref["tuning"], "rules": ref["rules"],
                               "trained": trained, "driverVersion": DRIVER_VERSION})
        draft.replace(prefix.with_suffix(".json"))
        failed_note(ident).unlink(missing_ok=True)
    finally:
        model.unlink(missing_ok=True)
        draft.unlink(missing_ok=True)
    print(f"RESULT AI 司机已做好：{ident}（{row['name']} · {metadata['kartName']}），{laps} 圈 {ref['seconds']:.3f} 秒，来自 {source}。")


def failed_note(ident):
    return DRIVERS / f"{ident}.failed"


def cmd_repeat_driver(checkpoint, output, track, kart, laps):
    """Build an explicitly trained repeat-v2 checkpoint through the normal live loader."""
    import numpy as np
    import train
    from repeat_distill import load_checkpoint
    load_checkpoint(checkpoint)
    spec = importlib.util.spec_from_file_location("_kart_repeat_export", HERE / "export_policy.py")
    exporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exporter)
    output = Path(output).resolve()
    with driver_build_lock(), tempfile.TemporaryDirectory(prefix="repeat_driver_") as directory:
        track_file, _ = train.prepare(track)
        bundle_reference(train)
        draft, prefix = Path(directory) / "driver.json", Path(directory) / "reference"
        metadata = {"kart": kart, "kartName": kart_name(kart), "speed": 7, "booster": 0,
                    "speedVersion": "国服", "speedTier": "标准", "mode": "个人",
                    "profileDigest": driver_profile_digest(kart), "finishDriftGuard": False,
                    "driverVersion": DRIVER_VERSION, "builderDigest": driver_builder_digest()}
        exporter.export(checkpoint, draft, track, track, laps, 0, Path(checkpoint).name, metadata)
        run = subprocess.run(["node", "live-ref.mjs", track_file, "practiceV1-param.xml", str(draft), str(laps), str(prefix)],
                             cwd=CLIENT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(run.stdout.strip(), flush=True)
        if run.returncode:
            raise SystemExit("Repeat driver reference did not finish with matching observations and events.\n" + run.stderr[-2000:])
        reference = json.loads(Path(f"{prefix}-ref.json").read_text("utf-8"))
        obs = np.fromfile(f"{prefix}-obs.bin", dtype="<f4").reshape(-1, 176)
        choices = np.asarray(exporter.reference(checkpoint, obs))
        if (encode_actions(choices[:, :5]).tolist() != reference["policyActions"] or
                choices[:, 5].tolist() != reference["repeatChoices"]):
            raise SystemExit("Repeat driver Python/TypeScript decisions differ")
        exporter.export(checkpoint, output, track, track, laps, reference["seconds"], Path(checkpoint).name,
                        {**metadata, "tuning": reference["tuning"], "rules": reference["rules"]})
    print(f"RESULT repeat-v2 driver: {output}", flush=True)


def driver_builder_digest():
    """Retry cached failures after the driver builder or exporter is fixed, keeping good drivers intact."""
    digest = hashlib.sha256()
    for path in [*(source_file(name) for name in ("live.py", "export_policy.py", "live-ref.ts")),
                 config.BENCH / "kartenv.ts", config.BENCH / "kart-build.ts", config.BENCH / "kartrl.ts",
                 config.BENCH / "route-shortcuts.ts",
                 config.BENCH / "stationary-roads.ts", config.BENCH / "rail-config.ts",
                 config.BENCH / "obstacle-scene.ts", config.BENCH / "ray-grid.ts",
                 config.BENCH / "virtual-walls.mjs"]:
        digest.update(path.read_bytes())
    return digest.hexdigest()


def driver_inventory(data=None):
    """One status per map/kart/rhythm, using the same model and validity rules as the exporter."""
    import newmap

    data = newmap.hub() if data is None else data
    best = {}
    result = []
    for job in data["jobs"].values():
        track, kart = newmap.option(job, "--map", "village_R01").lower(), newmap.kart_of(job)
        if newmap.virtual_walls.is_virtual(track):
            continue
        repeat = newmap.repeat_of(job)
        race = newmap.race_of(job)
        key = (track, kart, repeat, *race)
        if key in best:
            continue
        try:
            track_id = newmap.find_map(track)["track"]
            best[key] = (track_id, kart, repeat, race, *newmap.best_job(track_id, kart, data=data, repeat=repeat, race=race))
        except SystemExit as error:
            best[key] = None  # no model that finished a race yet, or a map that cannot be trained any more
            result.append({"track": track, "kart": kart, "repeat": repeat, **race_options.fields(race),
                           "state": "untrained", "reason": str(error)})
    builder = driver_builder_digest()
    for track_id, kart, repeat, race, seconds, job in filter(None, best.values()):
        ident = driver_id(track_id, kart, repeat, race)
        made, failed = DRIVERS / f"{ident}.json", failed_note(ident)
        try:
            file = json.loads(made.read_text("utf-8")) if made.is_file() else None
        except (OSError, ValueError):
            file = None
        if not isinstance(file, dict):
            file = None
        version = DRIVER_VERSION
        try:
            profile_digest = driver_profile_digest(kart)
        except (OSError, ValueError, KeyError) as error:
            result.append({"track": track_id, "kart": kart, "repeat": repeat, **race_options.fields(race),
                           "state": "unavailable", "reason": str(error)})
            continue
        model = {"source": job, "trained": seconds, "repeat": repeat, "driverVersion": version,
                 **race_options.fields(race),
                 "profileDigest": profile_digest, "builderDigest": builder}
        # Drivers made before race settings existed carry no mode/speed fields; they are solo/CN/standard.
        saved = {**file, "mode": file.get("mode", race_options.DEFAULT_MODE),
                 "speedVersion": file.get("speedVersion", race_options.DEFAULT_VERSION),
                 "speedTier": file.get("speedTier", race_options.DEFAULT_TIER)} if isinstance(file, dict) else None
        current = saved is not None and saved.get("kart", 0) == kart \
            and int(saved.get("repeat", frequency.DEFAULT_REPEAT)) == repeat \
            and all(saved.get(name) == value for name, value in model.items())
        try:
            previous_failure = json.loads(failed.read_text("utf-8")) == {**model, "builder": builder}
        except (OSError, ValueError):
            previous_failure = False
        why = "还没有" if not file else "是旧版本做的" if file.get("driverVersion") != version else "不是用现在最好的模型做的"
        result.append({"track": track_id, "kart": kart, "repeat": repeat, **model,
                       "state": "current" if current else "failed" if previous_failure else "outdated" if file else "missing",
                       "reason": "已是最新司机，刷新游戏页面后使用" if current else why})
    return result


def outdated_drivers():
    """Startup skips cached failures; explicit panel updates can retry them."""
    return [(row["track"], row["kart"], row["repeat"],
             race_options.from_row(row, race_options.DEFAULT),
             row["reason"], row["trained"], row["source"])
            for row in driver_inventory() if row["state"] in ("missing", "outdated")]


def cmd_drivers():
    """Makes missing/outdated drivers. Cached failures are retried when the best model or builder changes."""
    import train
    train.ensure_kart_profiles()
    todo = outdated_drivers()
    if not todo:
        print("练出成绩的图都有 AI 司机，而且都是用最好的模型做的。", flush=True)
        return
    for number, (track_id, kart, repeat, race, why, seconds, job) in enumerate(todo, 1):
        ident = driver_id(track_id, kart, repeat, race)
        print(f"[{number}/{len(todo)}] {ident} 的 AI 司机{why}，现在做（每个约半分钟到一分钟）…", flush=True)
        try:
            cmd_driver(track_id, kart, repeat, race)
        except DriverBuildBusy:
            raise  # another export is not evidence that this model cannot be made into a driver
        except (SystemExit, Exception) as error:  # one map failing does not stop the others or the page
            DRIVERS.mkdir(exist_ok=True)
            failed_note(ident).write_text(
                json.dumps({"source": job, "trained": seconds, "repeat": repeat,
                            **race_options.fields(race),
                            "driverVersion": DRIVER_VERSION,
                            "profileDigest": driver_profile_digest(kart),
                            "builderDigest": driver_builder_digest(),
                            "builder": driver_builder_digest()}), "utf-8")
            print(f"RESULT {ident} 的 AI 司机没做成，先跳过：{error}", flush=True)


def page_sources_digest():
    digest = hashlib.sha256()
    for name in PAGE_SOURCES:
        digest.update(source_file(name).read_bytes())
    for patch in sorted((config.WEBCLONE / "upstream").glob("*.patch")):
        digest.update(patch.name.encode("utf-8"))
        digest.update(patch.read_bytes())
    return digest.hexdigest()


def build(force):
    """Bundles the page when it is missing or was made from other live-*.ts sources. True when it bundled."""
    stamp, wanted = PAGE / "ai-build.json", page_sources_digest()
    if not force and (PAGE / "index.html").is_file() and stamp.is_file() \
            and json.loads(stamp.read_text("utf-8")).get("sources") == wanted:
        return False
    print("打包 AI 页面（十几秒）…", flush=True)
    for name in PAGE_SOURCES:
        shutil.copyfile(source_file(name), CLIENT / name)
    # The client's own vite.config.ts stamps a build with the resource manifest it reads from ../mirror (the
    # KartSim repository layout). This project keeps the resources in webclone/site, so the manifest the page
    # will really be served with is put where the client looks for it. Pages still take resources from site first.
    manifest, expected = config.SITE / "__p3553" / "resources", config.MIRROR / "__p3553" / "resources"
    if manifest.is_file() and not (expected.is_file() and expected.read_bytes() == manifest.read_bytes()):
        expected.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(manifest, expected)
    result = subprocess.run("npx vite build --config vite.ai.config.ts", cwd=CLIENT, shell=True,
                            env={**os.environ, "VITE_MULTIPLAYER_SAME_ORIGIN": "1"},
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    output = result.stdout + result.stderr
    (HERE / "ai-build.log").write_text(output, "utf-8")
    if result.returncode != 0 or not (PAGE / "index.html").is_file():
        raise SystemExit("AI 页面没打包成功（完整日志：webclone/live/ai-build.log）：\n" + output)
    stamp.write_text(json.dumps({"sources": wanted}), "utf-8")
    print("RESULT AI 页面已打包。", flush=True)
    return True


def driver_tracks():
    return sorted(path.stem for path in DRIVERS.glob("*.json") if not path.name.endswith(("-ref.json", ".tmp.json")))


def ai_page_status(url):
    try:
        with urllib.request.urlopen(url + "ai/ping", timeout=2) as reply:
            status = json.load(reply)
            return status if status.get("server") == "kart-ai-live" else None
    except (OSError, ValueError):
        return None


def cmd_page(port, open_browser, refresh=True):
    url = f"http://127.0.0.1:{port}/"
    built = build(False)
    if refresh:
        try:
            cmd_drivers()
        except (SystemExit, Exception) as error:
            print(f"没能检查 AI 司机齐不齐（页面照常开，已有的 AI 司机照常用）：{error}", flush=True)
    status = ai_page_status(url)
    if status:
        if status.get("driverIndexVersion", 1) < 2:
            raise SystemExit("旧版 AI 页面服务还在运行。请关闭它的黑窗口，再在训练面板右上角重新启动离线驾驶，才能加载其它车型的 AI 司机。")
        # the running server reads the page files on every request, so a fresh bundle only needs a reload
        print(f"AI 页面已经开着：{url}" + ("（刚重新打包过，在浏览器里刷新一下）" if built else ""))
        if open_browser:
            webbrowser.open(url)
        return
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            raise SystemExit(f"{port} 端口被别的程序占着，AI 页面开不了。可以换一个：python live.py page --port 8796")
    tracks = driver_tracks()
    if tracks:
        print(f"AI 司机：{'、'.join(tracks)}。页面默认 AI 开，进对应图的计时赛由 AI 接管。F8 可松手/恢复。")
    else:
        print("还没有 AI 司机，仍可自己开或导入指法重放。先在训练面板上练出一张图的成绩，再重新打开。")
    print("关掉这个窗口即停止。", flush=True)
    if open_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    raise SystemExit(subprocess.run([sys.executable, str(HERE / "serve-live.py"), "--port", str(port)]).returncode)


def find_browser():
    for name in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
        for root in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            path = Path(os.environ.get(root) or "") / name
            if path.is_file():
                return path
    for path in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                 *(shutil.which(name) or "" for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"))):
        if path and Path(path).is_file():
            return Path(path)
    raise SystemExit("没找到 Chrome 或 Edge，自检做不了（AI 页面本身不受影响）。")


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def stop(process):
    if process.poll() is not None:
        return
    if os.name == "nt":  # the browser is a tree of processes
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
    else:
        process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


def cmd_selftest(key, uncapped=False, kart=0, hz60=False, repeat=frequency.DEFAULT_REPEAT,
                 race=race_options.DEFAULT):
    import newmap

    track_id = newmap.find_map(key)["track"]
    ident = driver_id(track_id, kart, repeat, race)
    ref = DRIVERS / f"{ident}-ref.json"
    if not ref.is_file() or not (DRIVERS / f"{ident}.json").is_file():
        extra = "".join(f" {value}" for value in race_options.cli_args(*race))
        extra += "" if repeat == frequency.DEFAULT_REPEAT else f" --repeat {repeat}"
        raise SystemExit(f"这个地图、车型、模式和频率还没有 AI 司机，先执行：python live.py driver {track_id} --kart {kart}{extra}")
    build(False)
    browser = find_browser()
    # its own server, browser and browser profile: an open AI page and your own browser are left alone
    page_port, debug_port = free_port(), free_port()
    profile = Path(tempfile.mkdtemp(prefix="kart-ai-selftest-"))
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    server = subprocess.Popen([sys.executable, str(HERE / "serve-live.py"), "--port", str(page_port)], **quiet)
    chrome = subprocess.Popen([str(browser), "--headless=new", f"--remote-debugging-port={debug_port}",
                               f"--user-data-dir={profile}", "--window-size=1280,720", "--mute-audio", "--no-first-run",
                               "--autoplay-policy=no-user-gesture-required",
                               # frames as fast as the computer draws them, like a display faster than the steps
                               *(["--disable-frame-rate-limit", "--disable-gpu-vsync"] if uncapped else []),
                               "about:blank"], **quiet)
    try:
        mode = "60hz" if hz60 else "uncapped" if uncapped else ""
        code = subprocess.run(["node", str(HERE / "live-selftest.mjs"), str(debug_port),
                               f"http://127.0.0.1:{page_port}/", str(ref), *([mode] if mode else [])]).returncode
    finally:
        stop(chrome)
        stop(server)
        shutil.rmtree(profile, ignore_errors=True)
    raise SystemExit(code)


def main():
    command, *rest = sys.argv[1:] or [""]
    if command in ("driver", "selftest"):
        parser = argparse.ArgumentParser(prog=f"live.py {command}")
        parser.add_argument("track")
        parser.add_argument("--kart", type=int, default=0)
        parser.add_argument("--repeat", type=int, default=frequency.DEFAULT_REPEAT)
        parser.add_argument("--mode", choices=race_options.MODES, default=race_options.DEFAULT_MODE)
        parser.add_argument("--speed-version", choices=tuple(race_options.SPEEDS), default=race_options.DEFAULT_VERSION)
        parser.add_argument("--speed-tier", default=race_options.DEFAULT_TIER)
        parser.add_argument("--kart-build", default="", help="the kart's garage build code (改装); default: the stock kart")
        if command == "selftest":
            display = parser.add_mutually_exclusive_group()
            display.add_argument("--uncapped", action="store_true")
            display.add_argument("--hz60", action="store_true")
        args = parser.parse_args(rest)
        if args.kart < 0:
            parser.error("--kart 必须是非负的车型编号")
        if not frequency.valid(args.repeat):
            parser.error(f"--repeat 要在 {frequency.MIN_REPEAT} 到 {frequency.MAX_REPEAT} 之间")
        try:
            race = race_options.normalize(args.mode, args.speed_version, args.speed_tier, args.kart_build)
        except ValueError as error:
            parser.error(str(error))
        if command == "driver":
            cmd_driver(args.track, args.kart, args.repeat, race)
        else:
            cmd_selftest(args.track, args.uncapped, args.kart, args.hz60, args.repeat, race)
    elif command == "repeat-driver":
        parser = argparse.ArgumentParser(prog="live.py repeat-driver")
        parser.add_argument("checkpoint", type=Path)
        parser.add_argument("output", type=Path)
        parser.add_argument("--track", default="village_R01")
        parser.add_argument("--kart", type=int, default=1636)
        parser.add_argument("--laps", type=int, default=2)
        args = parser.parse_args(rest)
        if args.kart < 0 or not 1 <= args.laps <= 9:
            parser.error("kart must be nonnegative and laps must be 1..9")
        cmd_repeat_driver(args.checkpoint, args.output, args.track, args.kart, args.laps)
    elif command == "drivers" and not rest:
        cmd_drivers()
    elif command == "build" and not rest:
        build(True)
    elif command == "page":
        port, open_browser, refresh = PORT, True, True
        while rest:
            option = rest.pop(0)
            if option == "--no-open":
                open_browser = False
            elif option == "--no-refresh":
                refresh = False
            elif option == "--port" and rest and rest[0].isdigit():
                port = int(rest.pop(0))
            else:
                print(__doc__)
                raise SystemExit(2)
        cmd_page(port, open_browser, refresh)
    else:
        print(__doc__)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
