"""Build the Unity player, update payload, or both, in isolated per-target copies.

    python3 tools/build_hot.py --serial 101 --version 1.1
    python3 tools/build_hot.py --serial 102 --only update --systems macos android

No signing key is read here. See UPDATES.md for prerequisites and publication.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

CLIENT = Path(__file__).resolve().parents[1]
EDITOR = "6000.7.1f1"


@dataclass(frozen=True)
class Platform:
    target: str
    build: str
    binary: str
    plugin: str


PLATFORMS = {
    "macos": Platform("StandaloneOSX", "BuildMac", "macOS/KartClient.app", "macOS/libkartclient.dylib"),
    "windows": Platform("Win64", "BuildWindows", "Windows/KartClient.exe", "Windows/x86_64/kartclient.dll"),
    "android": Platform("Android", "BuildAndroid", "Android/KartClient.apk", "Android/arm64-v8a/libkartclient.so"),
    "ios": Platform("iOS", "BuildIos", "iOS/Unity-iPhone.xcodeproj", "iOS/libkartclient.a"),
}


def check_profile(folder, development):
    mode = "development" if development else "release"
    expected = f"{EDITOR} {mode}"
    stamp = folder / "profile.txt"
    if not stamp.is_file() or stamp.read_text("utf-8-sig").splitlines() != [expected]:
        raise ValueError(f"{folder.name} 的 profile.txt 应为 {expected}，请按对应版本和模式重新构建")


def editor(option):
    if option or os.environ.get("UNITY"):
        candidates = [Path(option or os.environ["UNITY"]).expanduser()]
    else:
        executable = "Unity.app/Contents/MacOS/Unity"
        candidates = [Path("/Applications/Unity/Hub/Editor") / EDITOR / executable,
                      CLIENT / ".work/mobile-root" / EDITOR / executable,
                      Path("C:/Program Files/Unity/Hub/Editor") / EDITOR / "Editor/Unity.exe",
                      Path.home() / "Unity/Hub/Editor" / EDITOR / "Editor/Unity"]
    for path in candidates:
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(f"找不到 Unity {EDITOR}，请用 --unity 指定编辑器可执行文件")


def cache_dir(unity, system):
    usual = Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache")
    parent = Path(os.environ.get("KART_BUILD_DIR") or usual).expanduser().resolve()
    stamp = hashlib.sha256(f"{CLIENT}\n{unity}".encode()).hexdigest()[:16]
    return parent / ("kart-hot-" + stamp) / system


@contextmanager
def workspace(unity, system):
    # KART_BUILD_DIR only selects a parent. Never use it as a working copy or clean it.
    root = cache_dir(unity, system)
    for name in ("Unity", "Builds", ".work/il2cpp", "native"):
        if root.is_relative_to((CLIENT / name).resolve()):
            raise ValueError(f"请将 KART_BUILD_DIR 设在 {CLIENT / name} 以外")
    if system == "android" and not str(root).isascii():
        raise ValueError("请用 KART_BUILD_DIR 指定不带中文的缓存路径")
    if root.parent.is_symlink() or root.is_symlink():
        raise ValueError(f"缓存目录不能是符号链接 {root}")
    marker = root / ".kart-build"
    owner = f"{CLIENT}\n{unity}\n{system}\n"
    if not root.exists():
        root.mkdir(mode=0o700, parents=True)
        marker.write_text(owner, encoding="utf-8")
    if marker.is_symlink() or not marker.is_file() or marker.read_text("utf-8") != owner:
        raise ValueError(f"保留未知缓存 {root}，请另选 KART_BUILD_DIR")
    lock = root / ".building"
    lock.mkdir()
    try:
        for name in ("Unity", "Unity/Library", ".work", "Builds", "native"):
            if (root / name).is_symlink():
                raise ValueError(f"缓存中存在符号链接 {root / name}")
        if (root / "Unity/Temp/UnityLockfile").exists():
            raise ValueError(f"编辑器仍在使用 {root / 'Unity'}")
        yield root
    finally:
        lock.rmdir()


def prepare(root, system, base):
    # Keep Library for incremental imports. Only replace managed inputs inside this build's own copy.
    assets = CLIENT / "Unity/Assets"
    if not (CLIENT / "Unity/Packages/com.code-philosophy.hybridclr/package.json").is_file():
        raise FileNotFoundError("请先执行 python3 tools/hybrid.py")
    if base:
        plugin = assets / "Plugins" / PLATFORMS[system].plugin
        if not plugin.is_file():
            raise FileNotFoundError(f"请先构建物理插件 {plugin}")
        if not all((assets / "GameFont/Resources" / font).is_file() for font in ("BootFont.otf", "BootKorean.ttf")):
            raise FileNotFoundError("请先执行 python3 tools/boot_font.py")
    for name in ("Builds", "Unity/Assets", "Unity/Packages", "Unity/ProjectSettings", "native", ".work/il2cpp"):
        path = root / name
        if path.is_symlink():
            raise ValueError(f"拒绝替换符号链接 {path}")
        if path.exists():
            shutil.rmtree(path)
    excluded = {"StreamingAssets", "HybridCLR", "HybridCLRGenerate"}
    excluded |= {name + ".meta" for name in excluded}
    shutil.copytree(assets, root / "Unity/Assets", ignore=lambda path, entries: excluded if Path(path) == assets else set())
    shutil.copytree(CLIENT / "Unity/Packages", root / "Unity/Packages")
    shutil.copytree(CLIENT / "Unity/ProjectSettings", root / "Unity/ProjectSettings",
                    ignore=shutil.ignore_patterns("HybridCLRSettings.asset"))
    if base:
        (root / "native").mkdir()
        for filename in ("kartclient.wasm", "wasm3-LICENSE"):
            shutil.copy2(CLIENT / "native" / filename, root / "native")
        if system in ("android", "ios"):
            shutil.copytree(CLIENT / ".work/il2cpp", root / ".work/il2cpp")


def invoke(root, unity, system, kind, args):
    platform = PLATFORMS[system]
    method = "ProjectSetup." + platform.build if kind == "base" else "HotBuild.Update"
    log = root / (kind + ".log")
    command = [str(unity), "-batchmode", "-quit", "-projectPath", str(root / "Unity"),
               "-buildTarget", platform.target, "-executeMethod", "KartClient.Editor." + method,
               "-logFile", str(log), "-accept-apiupdate", "-kart-serial", str(args.serial), "-kart-version", args.version]
    if args.development:
        command.append("-development")
    env = os.environ.copy()
    if sys.platform == "darwin":
        env.update(LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8")
        xcode = "/Applications/Xcode.app/Contents/Developer"
        if Path(xcode).is_dir():
            env.setdefault("DEVELOPER_DIR", xcode)
    print(f"{system} {kind}  {log}", flush=True)
    with log.with_suffix(".cli").open("wb") as console:
        result = subprocess.run(command, cwd=root, env=env, stdout=console, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"Unity 退出码 {result.returncode}，查看 {log} 和 {log.with_suffix('.cli')}")
    builds = root / "Builds"
    if kind == "base":
        binary = builds / platform.binary
        if not binary.exists():
            raise FileNotFoundError(f"未生成 {platform.binary}，查看 {log}")
        if system == "android":
            if not binary.is_file() or not zipfile.is_zipfile(binary):
                raise RuntimeError(f"未生成有效的 APK 文件，查看 {log}")
            with zipfile.ZipFile(binary) as apk:
                if "AndroidManifest.xml" not in apk.namelist():
                    raise RuntimeError(f"APK 缺少 AndroidManifest.xml，查看 {log}")
        return [Path(platform.binary).parts[0]]
    code = builds / "code" / system
    check_profile(code, args.development)
    if ((code / "serial.txt").read_text("utf-8-sig").strip() != str(args.serial)
            or not (code / "Kart.Game.dll").is_file() or not (code / "source.txt").is_file()
            or not (builds / "art" / system).is_file()):
        raise RuntimeError(f"更新输出不完整或序号不对，查看 {log}")
    return [f"code/{system}", f"art/{system}"]


def collect(root, outputs):
    """Only replace completed targets. Keep the former build, including any signed files the user added."""
    builds = CLIENT / "Builds"
    builds.mkdir(exist_ok=True)
    for parent in (builds, builds / "art", builds / "code", builds / ".previous"):
        if parent.is_symlink():
            raise ValueError(f"拒绝写入符号链接 {parent}")
    with tempfile.TemporaryDirectory(dir=builds, prefix=".staging-") as scratch:
        for name in outputs:
            stage = Path(scratch) / name
            stage.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(root / "Builds" / name), stage)
        previous = None
        for name in outputs:
            target = builds / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() or target.is_symlink():
                if previous is None:
                    (builds / ".previous").mkdir(exist_ok=True)
                    previous = Path(tempfile.mkdtemp(dir=builds / ".previous"))
                    print("已保留旧构建", previous)
                backup = previous / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                target.rename(backup)
            try:
                (Path(scratch) / name).rename(target)
            except OSError:
                if previous and (previous / name).exists():
                    (previous / name).rename(target)
                raise
            print(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--serial", required=True, type=int)
    parser.add_argument("--version")
    parser.add_argument("--development", action="store_true")
    parser.add_argument("--only", choices=("update", "base"))
    parser.add_argument("--systems", nargs="+", choices=PLATFORMS, default=tuple(PLATFORMS))
    parser.add_argument("--unity", type=Path)
    args = parser.parse_args()
    if not 0 < args.serial < 2**63:
        parser.error("更新序号必须是正整数")
    if not args.version:
        source = CLIENT / "Unity/ProjectSettings/ProjectSettings.asset"
        args.version = re.search(r"^  bundleVersion: (.+)$", source.read_text("utf-8"), re.M)[1].strip()
    if not re.fullmatch("[0-9A-Za-z][0-9A-Za-z._-]*", args.version):
        parser.error("版本号格式错误")
    unity = editor(args.unity)
    kinds = (args.only,) if args.only else ("update", "base")
    systems = tuple(dict.fromkeys(args.systems))
    targets = systems if "base" in kinds else ("wasm",)
    subprocess.run([sys.executable, str(CLIENT / "native/build.py"), "check", *targets], check=True,
                   env={k: v for k, v in os.environ.items() if k not in ("PLUGINS", "ENGINE")})
    for system in systems:
        with workspace(unity, system) as root:
            prepare(root, system, "base" in kinds)
            outputs = []
            for kind in kinds:
                outputs.extend(invoke(root, unity, system, kind, args))
            collect(root, outputs)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        raise SystemExit(f"构建未完成，{error}") from None
