"""The C++ env server (KartSim/kart-native) as a second engine for training.

train.py starts one env server per worker. The JS one is `node env-server.mjs <args>`; the native one is
`kart-native-env <scene> <args>` with the same arguments and the same answers, several times faster. The native
server reads no game resource: `native-dump.mjs` (kart-native/tools/dump-scene.ts, run by Node with the JS engine's
own loaders) writes everything about one race into a scene file first.

This module finds or builds the program, bundles the dumper, writes and caches scenes, and says so when a race
needs the JS engine after all (a ghost recording, a moving road, an 8 ms race). It also holds the panel's
engine choice (webclone/local/engine.json), which newmap.py adds to every training it dispatches.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINES = ("js", "native")
BINARY = "kart-native-env.exe" if os.name == "nt" else "kart-native-env"
DUMPER = "native-dump.mjs"
SETTING = HERE.parent / "local" / "engine.json"
# The env-server arguments a scene depends on, by position (bench/env-server.ts): track, laps, kart, equal
# branches, shortcut walls, team booster, speed, speed version, KSV reference, virtual walls, kart build, physics version.
# The number of races, the seed and the rewards are not in a scene. Mode only matters as "eval or not".
SCENE_ARGS = (0, 8, 13, 17, 27, 28, 29, 30, 31, 34, 35, 39)
SCENE_FILES = (0, 31, 34)
KEEP_SCENES = 48
_told = set()
_digests = {}


def _run(command, cwd=None, timeout=600):
    command = [str(part) for part in command]
    try:
        return subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as error:  # no Node, no shell, a hung compiler
        return subprocess.CompletedProcess(command, 1, "", str(error))


def source_dir():
    """KartSim/kart-native, or None in a copy that has no engine sources (a training pack, kart-train on its own)."""
    for candidate in (os.environ.get("KART_NATIVE_DIR"), HERE.parent.parent.parent / "kart-native"):
        if candidate and (Path(candidate) / "src" / "server.cpp").is_file():
            return Path(candidate)
    return None


def changed_sources(client):
    """The JS engine sources the C++ engine was ported from that have changed since (kart-native/ported-sources.json).

    The C++ engine is a hand port, so a changed JS file means the two engines may no longer agree: the training
    then runs in the JS engine until the change is ported and recorded (kart-native/tools/stamp-sources.py).
    Empty in a copy without engine sources: a pack carries the program only when this list was empty at packing."""
    source = source_dir()
    if source is None or not (Path(client) / "src" / "driving").is_dir():
        return []
    tool = source / "tools" / "stamp-sources.py"
    scope = {"__file__": str(tool), "__name__": "stamp_sources"}
    try:
        exec(compile(tool.read_text("utf-8"), str(tool), "exec"), scope)
        return scope["changed"](client)
    except Exception as error:  # an unreadable tool is a reason to distrust the port, not to trust it
        return [f"stamp-sources.py: {error}"]


def _stale_port(client):
    names = changed_sources(client)
    if not names:
        return None
    return ("JS 引擎的源码有改动，而 C++ 引擎还没有跟着改（" + "、".join(names[:4]) + ("…" if len(names) > 4 else "")
            + "）；为了不练出和游戏不一样的结果")


def compiler():
    """The C++ compiler build.sh / build.bat would use, or None."""
    for name in (os.environ.get("CXX"), "clang++", "g++", *(("cl",) if os.name == "nt" else ())):
        if name and shutil.which(name):
            return name
    return None


def _executable(path):
    # A pack travels as a zip of plain files: the program arrives without its execute permission.
    if os.name != "nt" and not os.access(path, os.X_OK):
        os.chmod(path, 0o755)
    return path


def _stale(program, source):
    newest = max(path.stat().st_mtime for path in (source / "src").iterdir() if path.suffix in (".cpp", ".h"))
    return program.stat().st_mtime < newest


def binary(build=False):
    """The native env server program, or None. With build=True it is compiled first when it is missing or older
    than its sources and this computer has a C++ compiler."""
    packed = HERE / BINARY
    if packed.is_file():
        return _executable(packed)
    source = source_dir()
    if source is None:
        return None
    program = source / "build" / BINARY
    if program.is_file() and not _stale(program, source):
        return _executable(program)
    if build and compiler():
        script = ["cmd", "/c", str(source / "build.bat")] if os.name == "nt" else ["sh", str(source / "build.sh")]
        result = _run(script, cwd=source)
        if result.returncode != 0:
            tell("build", f"C++ 引擎编译失败：{(result.stderr or result.stdout).strip()[-600:]}")
            return None
    return _executable(program) if program.is_file() and not _stale(program, source) else None


def dumper(client, newest=0.0):
    """native-dump.mjs in the client build copy (or the pack), bundled again when its sources are newer.

    `newest` is the newest modification time among the env sources train.prepare copied next to it."""
    client = Path(client)
    out = client / DUMPER
    source = source_dir()
    if source is None or not (client / "esbuild-bench.mjs").is_file():
        return out if out.is_file() else None
    tool, copy = source / "tools" / "dump-scene.ts", client / "native-dump.ts"
    if not copy.exists() or copy.read_bytes() != tool.read_bytes():
        shutil.copyfile(tool, copy)
    stamps = [newest, copy.stat().st_mtime]
    if (client / "env-server.mjs").is_file():
        stamps.append((client / "env-server.mjs").stat().st_mtime)
    if not out.exists() or out.stat().st_mtime < max(stamps):
        result = _run(["node", "esbuild-bench.mjs", "native-dump.ts", DUMPER], cwd=client)
        if result.returncode != 0:
            tell("dumper", f"C++ 引擎的场景导出程序打包失败：{(result.stderr or result.stdout).strip()[-600:]}")
            return None
    return out


def _digest(path):
    path = Path(path)
    stamp = (str(path), path.stat().st_mtime_ns, path.stat().st_size)
    if stamp not in _digests:
        _digests[stamp] = hashlib.sha256(path.read_bytes()).hexdigest()
    return _digests[stamp]


def scene_key(client, argv, program, dump):
    """What a scene file is cached under: everything that can change its contents."""
    client = Path(client)
    arg = lambda index: argv[index] if index < len(argv) else ""
    parts = [f"{index}={arg(index)}" for index in SCENE_ARGS]
    parts.append("eval" if arg(4) == "eval" else "train")
    parts.append("surfaces=" + os.environ.get("KART_EXPERIMENTAL_ROUTE_SURFACES", ""))
    for index in SCENE_FILES:
        name = arg(index)
        path = (client / name) if name and not Path(name).is_absolute() else Path(name) if name else None
        parts.append(_digest(path) if path and path.is_file() else "-")
    for path in (dump, program, client / "kart-profiles.json", client / "kart-builds.json"):
        parts.append(_digest(path) if Path(path).is_file() else "-")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:24]


def scene(client, argv, program, dump):
    """(scene file, None) for a race the native engine runs; (None, why not) for one that needs the JS engine."""
    client = Path(client)
    folder = client / "native-scenes"
    folder.mkdir(exist_ok=True)
    key = scene_key(client, argv, program, dump)
    path, verdict = folder / f"{key}.kns", folder / f"{key}.json"
    if verdict.is_file():
        try:
            known = json.loads(verdict.read_text("utf-8"))
            if known.get("native") and path.is_file():
                os.utime(path)  # a scene in use stays out of the clean-up below
                return path, None
            if not known.get("native"):
                return None, known.get("reason") or "这场比赛需要 JS 引擎"
        except (OSError, ValueError):
            pass
    partial = folder / f"{key}.{os.getpid()}.part"
    result = _run(["node", DUMPER, partial, *argv], cwd=client)
    line = next((text for text in result.stdout.splitlines() if text.startswith("RESULT scene=")), "")
    if result.returncode != 0 or not line:
        partial.unlink(missing_ok=True)
        return None, f"场景导出失败：{(result.stderr or result.stdout).strip()[-400:]}"
    native = " native=yes" in line
    reason = None if native else "这场比赛需要 JS 引擎：" + line.split(" native=no", 1)[-1].strip(" ()")
    if native:
        partial.replace(path)  # several trainings may write the same scene at once: the rename is atomic
    else:
        partial.unlink(missing_ok=True)
    verdict.write_text(json.dumps({"native": native, "reason": reason, "result": line}, ensure_ascii=False), "utf-8")
    scenes = sorted(folder.glob("*.kns"), key=lambda item: item.stat().st_mtime)
    for old in scenes[:-KEEP_SCENES]:
        old.unlink(missing_ok=True)
        old.with_suffix(".json").unlink(missing_ok=True)
    return (path, None) if native else (None, reason)


def tell(kind, message):
    """Say a thing once per training process: sixteen workers have the same thing to say."""
    if (kind, message) not in _told:
        _told.add((kind, message))
        print(f"WARNING {message}", flush=True)


def command(client, argv, env=None):
    """The command line that starts the native env server for these env-server arguments, or None when this
    race has to run in the JS engine (the reason is printed once)."""
    environment = os.environ if env is None else env
    if len(argv) > 4 and argv[4] == "eval" and environment.get("KART_KSV"):
        return None  # a ghost file of an evaluation race is written by the JS env server only
    stale = _stale_port(client)
    if stale:
        tell("stale", f"{stale}，这次训练改用 JS 引擎。")
        return None
    program = binary(build=True)
    if program is None:
        tell("binary", "选了 C++ 引擎，但这台电脑上没有编译好的 kart-native-env，也没有可用的 C++ 编译器；这次训练改用 JS 引擎。"
                       "（Mac 装 Xcode 命令行工具、Windows 装 LLVM 或 MinGW 后重试）")
        return None
    dump = dumper(client)
    if dump is None:
        tell("dumper", "选了 C++ 引擎，但没有场景导出程序 native-dump.mjs；这次训练改用 JS 引擎。")
        return None
    path, reason = scene(client, argv, program, dump)
    if path is None:
        tell("scene", f"{reason}；这次训练改用 JS 引擎。")
        return None
    return [str(program), str(path)]


def setting():
    """The engine the panel dispatches trainings with: "js" unless the user chose "native"."""
    try:
        value = json.loads(SETTING.read_text("utf-8")).get("engine")
    except (OSError, ValueError, AttributeError):
        value = None
    return value if value in ENGINES else "js"


def save_setting(value):
    if value not in ENGINES:
        raise ValueError(f"引擎只能是 {' 或 '.join(ENGINES)}")
    SETTING.parent.mkdir(parents=True, exist_ok=True)
    partial = SETTING.with_suffix(".tmp")
    partial.write_text(json.dumps({"engine": value}), "utf-8")
    partial.replace(SETTING)
    return value


def status(client=None):
    """What the panel shows next to the engine choice. `client` is the client build copy, when there is one."""
    answer = {"engine": setting(), "engines": list(ENGINES), "available": False, "built": False}
    stale = _stale_port(client) if client is not None else None
    if stale:
        return {**answer, "detail": f"{stale}，现在选 C++ 也会用 JS 引擎训练"}
    program, source, has_compiler = binary(), source_dir(), compiler() is not None
    if program is not None:
        detail = "C++ 引擎已就绪"
    elif source is not None and has_compiler:
        detail = "C++ 引擎还没编译，第一次用它训练时会自动编译（约十几秒）"
    elif source is not None:
        detail = "这台电脑没有 C++ 编译器，用不了 C++ 引擎（Mac 装 Xcode 命令行工具，Windows 装 LLVM 或 MinGW）"
    else:
        detail = "这份安装里没有 C++ 引擎的源码（kart-native 目录）"
    return {**answer, "available": program is not None or (source is not None and has_compiler),
            "built": program is not None, "detail": detail}


def with_engine(args):
    """A training's arguments with the panel's engine choice; arguments that name an engine are left alone."""
    if "--engine" in args or setting() != "native":
        return list(args)
    return [*args, "--engine", "native"]


def pack(client, folder, newest=0.0):
    """Put the native program and the scene dumper into a training pack when this computer has them; a pack
    without them trains with the JS engine. Returns the names copied."""
    client, folder = Path(client), Path(folder)
    program, dump = (None if changed_sources(client) else binary(build=setting() == "native")), None
    if program is not None:
        dump = dumper(client, newest)
    copied = []
    for path, name in ((program, BINARY), (dump, DUMPER)):
        target = folder / name
        if program is None or dump is None:
            target.unlink(missing_ok=True)  # never leave half an engine, or one older than its sources
            continue
        if not target.is_file() or target.read_bytes() != Path(path).read_bytes():
            shutil.copyfile(path, target)
        copied.append(name)
    return copied


if __name__ == "__main__":
    print(json.dumps(status(), ensure_ascii=False))
    sys.exit(0)
