"""Turns the built apps in kart-client/Builds/ into the files behind the site's download page.

    python3 tools/release.py [--macos KartClient.app] [--android KartClient.apk] [--windows folder] [--ios KartClient.ipa] [--unsigned-ios] [--out folder] [--clean]

Writes into docker-data/download/, which the web server shows as /download/:
    KartSim-<version>-macOS-arm64.zip, KartSim-<version>-Android-arm64.apk, KartSim-<version>-Windows-x64.zip, KartSim-<version>-iOS-arm64.ipa
    latest.json   what the page offers. It is written last; a platform without a build is not in it.
Version, architecture and oldest system are read from the apps. Development builds and builds for a server without https are
refused. --clean deletes the packages of other versions afterwards. The macOS package can only be made on a Mac.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

CLIENT = Path(__file__).resolve().parent.parent
SETTINGS = CLIENT / "Unity" / "ProjectSettings"
BUILDS = {"macos": CLIENT / "Builds/macOS/KartClient.app", "windows": CLIENT / "Builds/Windows",
          "android": CLIENT / "Builds/Android/KartClient.apk", "ios": CLIENT / "Builds/iOS/KartClient.ipa"}
NAMES = {"macos": ("macOS", "zip"), "windows": ("Windows", "zip"), "android": ("Android", "apk"), "ios": ("iOS", "ipa")}
PACKAGE = re.compile(r"KartSim-.+-(?:macOS|Windows|Android|iOS)-[A-Za-z0-9_]+\.(?:zip|apk|ipa)")

ANDROID_VERSIONS = {26: "8.0", 27: "8.1", 28: "9", 29: "10", 30: "11", 31: "12", 32: "12L", 33: "13", 34: "14", 35: "15", 36: "16"}
MAC_CPUS = {0x0100000C: "arm64", 0x01000007: "x86_64"}
WINDOWS_CPUS = {0x8664: "x64", 0xAA64: "arm64", 0x014C: "x86"}
# Windows programs do not tell the oldest system they run on; this is Unity 6's own.
OLDEST_WINDOWS = "Windows 10"


@dataclass
class App:
    platform: str
    source: Path
    version: str
    arch: str
    requires: str
    warnings: list[str] = field(default_factory=list)
    signing: str | None = None

    @property
    def file(self):
        name, kind = NAMES[self.platform]
        return f"KartSim-{self.version}-{name}-{'arm64' if self.arch == 'arm64-v8a' else self.arch}.{kind}"


def stop(text):
    raise SystemExit("没有发布：" + text)


# --- reading the apps -------------------------------------------------------------------------------------------------

def is_development(boot_config):
    """Only a development build waits for the editor's profiler and debugger (its player-connection-debug may still be 0)."""
    return any(line.startswith("player-connection-") for line in boot_config.splitlines())


def servers(assembly):
    """The web addresses without a path among the texts of a C# assembly: Server.Home (Unity/Assets/Scripts/Server.cs)."""
    texts = (found.decode("utf-16-le") for found in re.findall(rb"h\0t\0t\0p\0(?:s\0)?:\0/\0/\0(?:[\x21-\x7e]\0)+", assembly))
    return {text for text in texts if re.fullmatch(r"https?://[^/]+/?", text)}


def mac_arch(program):
    magic, = struct.unpack_from(">I", program)
    if magic == 0xCAFEBABE:
        count, = struct.unpack_from(">I", program, 4)
        cpus = [struct.unpack_from(">I", program, 8 + 20 * index)[0] for index in range(count)]
    else:
        cpus = [struct.unpack_from("<I", program, 4)[0]]
    return "universal" if len(cpus) > 1 else MAC_CPUS[cpus[0]]


def windows_arch(program):
    header, = struct.unpack_from("<I", program, 0x3C)
    return WINDOWS_CPUS[struct.unpack_from("<H", program, header + 4)[0]]


def android_arch(names):
    found = sorted({name.split("/")[1] for name in names if re.fullmatch(r"lib/[^/]+/libunity\.so", name)})
    return found[0] if len(found) == 1 else "universal"


def android_requires(api):
    return "Android " + ANDROID_VERSIONS.get(api, f"API {api}")


def project_setting(key):
    return re.search(rf"^  {key}: (.+)$", (SETTINGS / "ProjectSettings.asset").read_text("utf-8"), re.M)[1].strip()


def check(name, boot_config, assembly=None):
    if is_development(boot_config):
        stop(f"{name}是开发版（Development Build），请重新打正式版")
    plain = sorted(server for server in servers(assembly or b"") if server.startswith("http:"))
    if plain:
        stop(f"{name}连接的服务器是 {plain[0]}，不是 https")


def desktop_code(data):
    folder = data / "Managed"
    names = [folder / name for name in ("Kart.Base.dll", "Kart.Game.dll", "Assembly-CSharp.dll")]
    if names[0].is_file() != names[1].is_file():
        stop(f"{folder} 需要同时包含 Kart.Base.dll 和 Kart.Game.dll")
    code = b"".join(path.read_bytes() for path in names if path.is_file())
    if not code:
        stop(f"{folder} 里没有游戏程序集")
    return code


def read_mac(path):
    info = plistlib.loads((path / "Contents/Info.plist").read_bytes())
    data = path / "Contents/Resources/Data"
    check("macOS 版", (data / "boot.config").read_text("utf-8"), desktop_code(data))
    app = App("macos", path, info["CFBundleShortVersionString"], mac_arch((path / "Contents/MacOS" / info["CFBundleExecutable"]).read_bytes()),
              "macOS " + info["LSMinimumSystemVersion"])
    if sys.platform != "darwin":
        stop("macOS 的压缩包只能在 Mac 上做")
    if "source=Notarized" not in run("spctl", "-a", "-t", "exec", "-vv", path)[1]:
        signed = "Authority=" in run("codesign", "-d", "--verbose=2", path)[1]
        app.warnings.append(f"macOS 版{'没有经过苹果公证' if signed else '只有临时签名（ad-hoc），也没有经过苹果公证'}："
                            "第一次打开会被系统拦下，玩家要到“系统设置 > 隐私与安全性”里点“仍要打开”")
    return app


def read_windows(path):
    folder = path if path.is_dir() else path.parent
    program = next((exe for exe in sorted(folder.glob("*.exe")) if (folder / f"{exe.stem}_Data").is_dir()), None)
    if not program:
        stop(f"{folder} 里没有 Unity 打出来的 Windows 版")
    data = folder / f"{program.stem}_Data"
    check("Windows 版", (data / "boot.config").read_text("utf-8"), desktop_code(data))
    # The .exe only has Unity's own version, and the game's stands without a name among the settings of the build.
    stamp = data / "StreamingAssets/base.json"
    version = json.loads(stamp.read_bytes())["version"] if stamp.exists() else project_setting("bundleVersion")
    if struct.pack("<I", len(version)) + version.encode() not in (data / "globalgamemanagers").read_bytes():
        stop(f"Windows 版不是用现在的版本号 {version} 打的，请重新打包")
    return App("windows", folder, version, windows_arch(program.read_bytes()), OLDEST_WINDOWS)


def read_android(path):
    with zipfile.ZipFile(path) as package:
        check("安卓版", package.read("assets/bin/Data/boot.config").decode("utf-8"))
        arch = android_arch(package.namelist())
        version = json.loads(package.read("assets/base.json"))["version"] if "assets/base.json" in package.namelist() else None
    tools, java = android_tools()
    if not tools:
        app = App("android", path, version or project_setting("bundleVersion"), arch, android_requires(int(project_setting("AndroidMinSdkVersion"))))
        app.warnings.append("没有找到 Unity 的 Android SDK，使用基础包或工程里的版本信息，签名和服务器地址没有检查")
        return app
    aapt2 = next(tools.glob("aapt2*"))
    badging = run(aapt2, "dump", "badging", path)[1]
    if "\napplication-debuggable" in badging:
        stop("安卓版可以被调试（debuggable），请重新打正式版")
    # Only a build for a server without https has this (Unity/Assets/Editor/AndroidHomeServer.cs).
    if re.search(r":usesCleartextTraffic\(\w+\)=true", run(aapt2, "dump", "xmltree", "--file", "AndroidManifest.xml", path)[1]):
        stop("安卓版连接的服务器不是 https")
    app = App("android", path, re.search(r" versionName='([^']*)'", badging)[1], arch,
              android_requires(int(re.search(r"^minSdkVersion:'(\d+)'", badging, re.M)[1])))
    if version and app.version != version:
        stop(f"APK 版本号 {app.version} 与基础包版本号 {version} 不符")
    failed, signature = run(java, "-jar", tools / "lib/apksigner.jar", "verify", "--print-certs", path)
    if failed:
        stop("安卓版的签名不对，手机会拒绝安装：\n" + signature)
    if "CN=Android Debug" in signature:
        app.warnings.append("安卓版用的是 Android 调试密钥：以后换成自己的密钥（或在别的电脑上打包）时，玩家要先卸载旧版才能装新版")
    return app


def check_ios_binary(package, name, kind):
    """Both the simulator and a device may use arm64. Inspect the actual Mach-O platform."""
    with package.open(name) as binary:
        header = binary.read(32)
        if len(header) != 32:
            stop(f"IPA 中的程序不完整 {name}")
        magic, cpu, _, filetype, count, size, _, _ = struct.unpack("<8I", header)
        if magic != 0xFEEDFACF or cpu != 0x0100000C or filetype != kind:
            stop(f"IPA 需要 arm64 真机程序 {name}")
        if size > package.getinfo(name).file_size - 32 or count > size // 8:
            stop(f"IPA 中的程序头损坏 {name}")
        device = False
        for _ in range(count):
            head = binary.read(8)
            if len(head) != 8:
                stop(f"IPA 中的程序头不完整 {name}")
            cmd, length = struct.unpack("<II", head)
            if length < 8 or length > size or length % 8:
                stop(f"IPA 中的程序头损坏 {name}")
            if cmd == 0x1D:  # LC_CODE_SIGNATURE, including an ad-hoc signature
                stop(f"IPA 已带代码签名 {name}")
            if cmd == 0x32:  # LC_BUILD_VERSION, PLATFORM_IOS = 2, PLATFORM_IOSSIMULATOR = 7
                if length < 24 or binary.read(4) != struct.pack("<I", 2):
                    stop(f"IPA 需要 iOS 真机程序，不能用模拟器包 {name}")
                device = True
                binary.seek(length - 12, 1)
            else:
                binary.seek(length - 8, 1)
            size -= length
        if size or not device:
            stop(f"无法确认 IPA 的真机平台 {name}")


def check_unsigned_ios(package, root, info, boot):
    names = package.namelist()
    if len(set(names)) != len(names) or any(".." in name.split("/") or "\\" in name or name.startswith("/") for name in names):
        stop("IPA 中有重复或异常路径")
    if any("_CodeSignature" in name.split("/") or name.endswith("/embedded.mobileprovision") for name in names):
        stop("--unsigned-ios 只接受未签名且不带描述文件的 IPA")
    if info.get("CFBundleSupportedPlatforms") != ["iPhoneOS"] or info.get("DTPlatformName", "iphoneos") != "iphoneos":
        stop("IPA 必须是 iOS 真机版，不能用模拟器包")
    if not isinstance(info.get("MinimumOSVersion"), str) or not info["MinimumOSVersion"]:
        stop("IPA 缺少最低 iOS 版本号")
    if boot not in (root + "Data/boot.config", root + "Frameworks/UnityFramework.framework/Data/boot.config"):
        stop("IPA 中的 Unity boot.config 路径异常")
    transport = info.get("NSAppTransportSecurity", {})
    domains = transport.get("NSExceptionDomains", {}) if isinstance(transport, dict) else None
    if (not isinstance(domains, dict) or any(v for k, v in transport.items() if k.startswith("NSAllows"))
            or any(not isinstance(settings, dict) or any(v for k, v in settings.items() if k.endswith("AllowsInsecureHTTPLoads"))
                   for settings in domains.values())):
        stop("未签名 IPA 不能放宽网络传输设置，请检查 NSAppTransportSecurity")
    executable = info.get("CFBundleExecutable")
    if not isinstance(executable, str) or not executable or "/" in executable or root + executable not in names:
        stop("IPA 缺少主程序")
    check_ios_binary(package, root + executable, 2)  # MH_EXECUTE
    framework = root + "Frameworks/UnityFramework.framework/UnityFramework"
    if framework in names:
        check_ios_binary(package, framework, 6)  # MH_DYLIB
    raw = boot.removesuffix("boot.config") + "Raw/"
    if raw + "base.json" not in names:
        stop("IPA 缺少基础包信息 Data/Raw/base.json")
    try:
        base = json.loads(package.read(raw + "base.json"))
    except ValueError:
        stop("IPA 基础包信息无法解析")
    if (not isinstance(base, dict) or not isinstance(info.get("CFBundleShortVersionString"), str)
            or base.get("version") != info["CFBundleShortVersionString"]
            or any(type(base.get(k)) is not int or base[k] <= 0 for k in ("generation", "serial"))
            or any(not isinstance(base.get(k), str) or not re.fullmatch("[0-9a-f]{32}", base[k]) for k in ("code", "physics"))):
        stop("IPA 基础包信息不完整或版本不一致")
    aot = base.get("aot")
    if (not isinstance(aot, list) or not all(dll in aot for dll in ("mscorlib.dll", "Kart.Base.dll"))
            or any(not isinstance(dll, str) or "/" in dll or raw + "aot/" + dll + ".bytes" not in names
                   or not package.getinfo(raw + "aot/" + dll + ".bytes").file_size for dll in aot)):
        stop("IPA 缺少基础包 AOT 元数据")


def read_ios(path, unsigned=False):
    """Copy the original IPA unchanged. Only explicitly opted-in files may require user signing."""
    with zipfile.ZipFile(path) as package:
        names = package.namelist()
        plists = [name for name in names if re.fullmatch(r"Payload/[^/]+\.app/Info.plist", name)]
        if len(plists) != 1:
            stop("IPA 中需要一个 iOS 应用")
        root = plists[0][:-len("Info.plist")]
        info = plistlib.loads(package.read(plists[0]))
        if "iPhoneOS" not in info.get("CFBundleSupportedPlatforms", []):
            stop("需要真机 iOS 版，不能用模拟器包")
        if not unsigned and root + "_CodeSignature/CodeResources" not in names:
            stop("IPA 缺少签名文件")
        boot = next((name for name in names if name.startswith(root) and name.endswith("/Data/boot.config")), None)
        if not boot:
            stop("IPA 中缺少 Unity 的 boot.config")
        check("iOS 版", package.read(boot).decode("utf-8"))
        if unsigned:
            check_unsigned_ios(package, root, info, boot)
            return App("ios", path, info["CFBundleShortVersionString"], "arm64", "iOS " + info["MinimumOSVersion"],
                       ["IPA 未签名，需要用户自行签名后安装"], signing="user")
        if info.get("NSAppTransportSecurity", {}).get("NSAllowsArbitraryLoads"):
            stop("iOS 版允许普通 http，请重新打正式版")
        return App("ios", path, info["CFBundleShortVersionString"], "arm64", "iOS " + info["MinimumOSVersion"],
                   ["IPA 保留原签名。这里只检查包结构，未验证签名和设备安装资格"])


READERS = {"macos": read_mac, "windows": read_windows, "android": read_android, "ios": read_ios}


def run(*command):
    done = subprocess.run([str(part) for part in command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    return done.returncode, done.stdout


def android_tools():
    """Unity's own Android build tools and Java, or nothing."""
    version = re.search(r"^m_EditorVersion: (\S+)", (SETTINGS / "ProjectVersion.txt").read_text("utf-8"), re.M)[1]
    places = [Path("/Applications/Unity/Hub/Editor") / version / "PlaybackEngines",
              CLIENT / ".work/mobile-root" / version / "PlaybackEngines",
              Path("C:/Program Files/Unity/Hub/Editor") / version / "Editor/Data/PlaybackEngines"]
    if os.environ.get("UNITY"):  # as for build_android.sh: the editor's program
        unity = Path(os.environ["UNITY"])
        places[:0] = [folder / "PlaybackEngines" for folder in (*unity.parents[:4], unity.parent / "Data")]
    for place in places:
        tools = [folder for folder in place.glob("AndroidPlayer/SDK/build-tools/*") if (folder / "lib/apksigner.jar").exists()]
        java = place / "AndroidPlayer/OpenJDK/bin" / ("java.exe" if os.name == "nt" else "java")
        if tools and java.is_file():
            return max(tools, key=lambda folder: [int(part) for part in re.findall(r"\d+", folder.name)]), java
    return None, None


# --- making the packages ----------------------------------------------------------------------------------------------

def pack_mac(app, target):
    # Without extended attributes: they are this Mac's own notes and would put a second file beside each of the app's.
    failed, said = run("ditto", "-c", "-k", "--norsrc", "--noextattr", "--noqtn", "--noacl", "--keepParent", app.source, target)
    if failed:
        stop("压缩 macOS 版失败：\n" + said)
    # A signature that does not hold makes the system call the downloaded app damaged, with no way to open it.
    with tempfile.TemporaryDirectory() as folder:
        failed, said = run("ditto", "-x", "-k", target, folder)
        if not failed:
            failed, said = run("codesign", "--verify", "--deep", "--strict", Path(folder) / app.source.name)
        if failed:
            stop("macOS 版解压后签名不对：\n" + said)


def windows_files(folder):
    """What belongs to the game: not the folders that Unity marks as not for shipping."""
    for path in sorted(folder.rglob("*")):
        parts = path.relative_to(folder).parts
        if path.is_file() and path.name != ".DS_Store" and not re.search(r"DoNotShip$|DontShipItWithYourGame$", parts[0]):
            yield path


def pack_windows(app, target):
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as package:
        for path in windows_files(app.source):
            package.write(path, f"KartSim-{app.version}/{path.relative_to(app.source).as_posix()}")


def copy_mobile(app, target):
    shutil.copyfile(app.source, target)


PACKERS = {"macos": pack_mac, "windows": pack_windows, "android": copy_mobile, "ios": copy_mobile}


def write(target, make):
    """Puts a file in its place only when it is whole: players may be downloading from this folder."""
    part = target.with_name(target.name + ".part")
    try:
        make(part)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)


def digest(path):
    total = hashlib.sha256()
    with path.open("rb") as source:
        while block := source.read(1 << 20):
            total.update(block)
    return total.hexdigest()


def release(apps, out, released, clean=False):
    versions = {app.version for app in apps}
    if len(versions) != 1:
        stop("各平台的版本号不同：" + "，".join(f"{NAMES[app.platform][0]} {app.version}" for app in apps))
    version, = versions
    if not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._-]*", version):
        stop(f"版本号 {version!r} 不能用在文件名里")
    out.mkdir(parents=True, exist_ok=True)
    packages = {}
    for app in apps:
        target = out / app.file
        write(target, lambda part: PACKERS[app.platform](app, part))
        packages[app.platform] = {"file": app.file, "bytes": target.stat().st_size, "sha256": digest(target), "arch": app.arch, "requires": app.requires}
        if app.signing:
            packages[app.platform]["signing"] = app.signing
        print(f"{target}  {packages[app.platform]['bytes'] / 1e6:.0f} MB", flush=True)
    latest = {"version": version, "released": released, "packages": packages}
    write(out / "latest.json", lambda part: part.write_text(json.dumps(latest, ensure_ascii=False, indent=2) + "\n", "utf-8"))
    print(out / "latest.json")
    if clean:
        for path in sorted(out.iterdir()):
            if PACKAGE.fullmatch(path.name) and path.name not in {app.file for app in apps}:
                path.unlink()
                print("已删除旧版", path.name)
    return latest


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    for platform in BUILDS:
        parser.add_argument("--" + platform, type=Path)
    parser.add_argument("--out", type=Path, default=CLIENT.parent / "docker-data" / "download")
    parser.add_argument("--clean", action="store_true")
    parser.add_argument("--unsigned-ios", action="store_true", help="仅接受未签名的 arm64 真机 IPA，标记为用户自行签名")
    args = parser.parse_args()
    apps = []
    for platform, usual in BUILDS.items():
        path = (getattr(args, platform) or usual).resolve()
        if path.exists():
            apps.append(read_ios(path, unsigned=True) if platform == "ios" and args.unsigned_ios else READERS[platform](path))
        elif getattr(args, platform) or (platform == "ios" and args.unsigned_ios):
            stop(f"没有 {path}")
        else:
            print(f"没有 {NAMES[platform][0]} 版（{path}），这次不发布它")
    if not apps:
        stop("还没有打好的包，见 README.md 的“打包”")
    release(apps, args.out.resolve(), datetime.date.today().isoformat(), args.clean)
    for app in apps:
        for warning in app.warnings:
            print("注意：" + warning)


if __name__ == "__main__":
    main()
