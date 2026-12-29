"""Build and check the signed tree served at /kart-client/. Run from kart-client.

    python3 tools/update.py keygen --key ~/.kart/updates.pem
    python3 tools/update.py export-key --key ~/.kart/updates.pem
    # Build the base and the updates with this public key.
    python3 tools/update.py publish --key ~/.kart/updates.pem --serial 101 --version 1.1 --base 1
    python3 tools/update.py verify

See UPDATES.md for the inputs, staging, and serving a build. Needs cryptography.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

try:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
except ImportError:
    raise SystemExit("请用当前 Python 安装依赖  python3 -m pip install cryptography")

CLIENT = Path(__file__).resolve().parent.parent
KEY_CS = Path("Unity/Assets/Base/UpdateKey.cs")
SYSTEMS = ("macos", "windows", "android", "ios")
DESKTOP = {"macos", "windows"}
FIRST = {"catalog.json", "languages.json", "locale-ui.pak", "items/catalog.json", "music/songs.json", "music/interface.kpk",
         "items.pak", "cards.pak", "gifts.pak", "names.json"}
INDEXES = {"catalog.json", "music/songs.json", "myroom.json"}
HASH = re.compile("[0-9a-f]{32}")
PREFIX = b"KARTUPDATE1 "


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(value):
    # Some game tables use insertion order for menus. Preserve the export's order.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def replace(path, data):
    """Never expose a partial file. mkstemp's default permissions are too restrictive for nginx."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, prefix=".writing-") as file:
        part = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            file.close()
            part.chmod(0o644)
            part.replace(path)
        finally:
            part.unlink(missing_ok=True)


def keygen(path):
    check(not path.exists(), f"{path} 已存在，保留原私钥")
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags, 0o600), "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    print("私钥只保存于", path)


def private_key(path):
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    check(isinstance(key, rsa.RSAPrivateKey) and key.key_size == 3072, "需要 3072 位 RSA 私钥")
    return key


def export_key(key):
    def number(value):
        return base64.b64encode(value.to_bytes((value.bit_length() + 7) // 8, "big")).decode("ascii")
    public = key.public_key().public_numbers()
    code = f"""// Generated with tools/update.py export-key. Empty keys are rejected.
namespace KartBase
{{
    internal static class UpdateKey
    {{
        internal const string Modulus = "{number(public.n)}";
        internal const string Exponent = "{number(public.e)}";
    }}
}}
"""
    replace(CLIENT / KEY_CS, code.encode())
    print(f"公钥已写入 {KEY_CS}，分发前用该公钥构建基础包")


def trusted_key():
    code = (CLIENT / KEY_CS).read_text("utf-8")

    def number(name):
        match = re.search(rf'const string {name}\s*=\s*"([^"]+)"', code)
        check(match, f"{KEY_CS} 缺少公钥，请先运行 export-key")
        return int.from_bytes(base64.b64decode(match[1], validate=True), "big")

    key = rsa.RSAPublicNumbers(number("Exponent"), number("Modulus")).public_key()
    check(key.key_size == 3072, "基础包公钥长度不符")
    return key


def verified(data, public):
    check(len(data) <= 4 * 1024 * 1024, "清单超过客户端的 4 MiB 限制")
    header, _, body = data.partition(b"\n")
    check(header.startswith(PREFIX) and body, "不是 KARTUPDATE1 清单")
    try:
        public.verify(base64.b64decode(header[len(PREFIX):], validate=True), body, padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, ValueError):
        raise ValueError("更新清单签名不对，检查基础包公钥及清单内容") from None
    doc = json.loads(body)
    check(doc["format"] == 1 and doc["systems"] and set(doc["systems"]) <= set(SYSTEMS), "清单格式或平台列表不对")
    return doc


def digest(data):
    return hashlib.sha256(data).hexdigest()[:32]


def blob(out, ident):
    check(HASH.fullmatch(ident), f"错误的文件摘要 {ident!r}")
    return out / "files" / ident[:2] / ident


class Store:
    def __init__(self, out):
        self.out = out
        self.seen = {}
        self.added = 0

    def fetch(self, entry):
        ident, size = entry["hash"], entry["bytes"]
        path = blob(self.out, ident)
        if ident not in self.seen:
            total = hashlib.sha256()
            with path.open("rb") as source:
                while block := source.read(1 << 20):
                    total.update(block)
                self.seen[ident] = source.tell()
            check(total.hexdigest()[:32] == ident, f"更新文件损坏 {path}")
        check(size > 0 and self.seen[ident] == size, f"更新文件大小不对 {path}")
        return path

    def add(self, data):
        check(data, "更新内容不应为空文件")
        ident = digest(data)
        entry = {"hash": ident, "bytes": len(data)}
        path = blob(self.out, ident)
        if not path.exists():
            replace(path, data)
            self.added += len(data)
        self.fetch(entry)
        return entry

    def pack(self, path, entry):
        # A catalogue is authoritative. If an object exists in a previous release it can be reused
        # without a local copy. Otherwise the source must still match the export, byte for byte.
        ident = entry["hash"]
        if not blob(self.out, ident).exists():
            data = path.read_bytes()
            check(digest(data) == ident and len(data) == entry["bytes"], f"{path} 与资源索引不符，需重新导出")
            self.add(data)
        self.fetch(entry)


def packs(index):
    """Find every object requested by Content.Download, not just those in the track list."""
    for group in ("tracks", "doubles", "karts", "riders", "items", "itemTracks", "wear", "driving", "sounds", "solo"):
        folder = {"doubles": "tracks", "itemTracks": "items/tracks"}.get(group, group)
        for item in index["catalog.json"].get(group, []):
            item["bundled"] = False
            yield f"{folder}/{item['id']}.kpk", item
    rooms = index["myroom.json"]
    for room in rooms["rooms"]:
        yield f"rooms/{room['id']}.kpk", room["pack"]
        yield f"rooms/walk-{room['id']}.kpk", room["walk"]
    yield "rooms/walk.kpk", rooms["walk"]
    music = index["music/songs.json"]
    for song in music["songs"]:
        song["bundled"] = False
        yield f"music/{song['id']}.ogg", song
    for row in set(music.get("voices", {}).values()):
        size, ident = row.split()
        yield f"music/voice-{ident}.ogg", {"bytes": int(size), "hash": ident}


def game_files(store, content):
    game = CLIENT / "Game"
    index = {name: json.loads((game / name).read_bytes()) for name in INDEXES}
    check(index["catalog.json"]["tracks"], "资源索引里没有赛道")
    # Old voice filenames and their catalogue rows used 16 digits. Only the published
    # copy needs the 32-digit object address. Leave the source export untouched.
    voices = index["music/songs.json"].get("voices", {})
    converted = {}
    for name, row in voices.items():
        size, ident = row.split()
        if not HASH.fullmatch(ident):
            check(re.fullmatch("[0-9a-f]{16}", ident), f"错误的语音摘要 {ident!r}")
            if ident not in converted:
                data = (content / "music" / f"voice-{ident}.ogg").read_bytes()
                check(digest(data).startswith(ident), f"语音文件与索引不符 {ident}")
                converted[ident] = store.add(data)["hash"]
            voices[name] = size + " " + converted[ident]
    for name, entry in packs(index):
        check(all(re.fullmatch(r"[\w~@.-]+", part) and not part.startswith(".") for part in name.split("/")), f"资源路径不对 {name}")
        path = content / name
        if name.startswith("music/voice-") and not path.is_file():
            path = path.with_name(f"voice-{entry['hash'][:16]}.ogg")
        store.pack(path, entry)

    files = []
    for path in sorted(game.rglob("*")):
        if path.is_dir() or path.name == ".DS_Store":
            continue
        name = path.relative_to(game).as_posix()
        check(not path.is_symlink() and re.fullmatch(r"(?:[\w-]+/)*[\w.-]+\.(?:json|pak|kpk)", name),
              f"Game 中有未识别的文件 {name}")
        data = encode(index[name]) if name in index else path.read_bytes()
        files.append(dict(store.add(data), name=name, start=name in FIRST))
    # Old launchers cannot see the resources built into a newer player. Ship
    # each image by its own hash so a new livery need not replace the whole set.
    assets = CLIENT / "Unity/Assets"
    if (assets / "Scripts/DriftLoading.cs").is_file():
        for stem in ("Kart", "Circuit", "Racer", "Wordmark"):
            image = assets / "Base/Resources/Boot" / (stem + ".png")
            check(image.is_file() and not image.is_symlink(), f"缺少漂移加载图 {image}")
            raw = image.read_bytes()
            check(raw.startswith(b"\x89PNG\r\n\x1a\n"), f"漂移加载图格式错误 {image}")
            files.append(dict(store.add(raw), name="drift/" + image.name, start=True))
    missing = (FIRST | {"locale-cards.pak"}) - {item["name"] for item in files}
    check(not missing, f"缺少启动资源或剧情语言包 {sorted(missing)}")
    check(len({item["name"].casefold() for item in files}) == len(files), "Game 中有忽略大小写后重名的文件")
    return files


def desktop_folders(store):
    root = CLIENT / "Unity/DesktopOnly/webui"
    check((root / "webui.json").is_file(), f"缺少桌面资源 {root}")
    for language in ("en", "ko"):
        check((root / language / "solo/settings0.png").is_file(),
              f"缺少 {language} 设置图片，请先运行 python3 tools/webui_languages.py")
    groups = {}
    for path in sorted(root.rglob("*")):
        check(not path.is_symlink(), f"界面目录有符号链接 {path}")
        if path.is_dir() or path.name == ".DS_Store":
            continue
        parts = path.relative_to(root).parts
        folder, name = (parts[0], "/".join(parts[1:])) if len(parts) > 1 else (".", path.name)
        check(all(re.fullmatch(r"[\w.@~-]+", part) and not part.startswith(".") for part in parts), f"界面路径不对 {path}")
        groups.setdefault(folder, []).append((name, path))
    result = []
    for folder, entries in sorted(groups.items()):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            for name, path in entries:
                # Stable ordering, timestamp, permissions and host platform even on Windows.
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
        result.append(dict(store.add(buf.getvalue()), name=f"webui/{folder}"))
    return result


def build_systems(store, names, serial):
    systems = {}
    for name in names:
        folder = CLIENT / "Builds/code" / name
        source = (folder / "source.txt").read_text("utf-8-sig").strip()
        check(HASH.fullmatch(source), f"{name} 的代码源摘要不对")
        stamp = (folder / "serial.txt").read_text("utf-8-sig").strip()
        dll = (folder / "Kart.Game.dll").read_bytes()
        check(stamp == str(serial) and dll.startswith(b"MZ") and f"Kart.Game.U{serial}\0".encode() in dll,
              f"{name} 的程序集与更新序号 {serial} 不符，请重新编译")
        art = (CLIENT / "Builds/art" / name).read_bytes()
        check(art.startswith(b"UnityFS\0"), f"{name} 的美术资源不是 Unity AssetBundle")
        systems[name] = {"code": dict(store.add(dll), source=source), "art": store.add(art), "folders": []}
    check(len({s["code"]["source"] for s in systems.values()}) == 1, "各平台的代码不是同一份源文件")
    if DESKTOP.intersection(names):
        folders = desktop_folders(store)
        for name in DESKTOP.intersection(names):
            systems[name]["folders"] = folders
    return systems


def verify(store, doc):
    store.fetch(doc["physics"])
    for system in doc["systems"].values():
        store.fetch(system["art"])
        store.fetch(system["code"])
        for folder in system["folders"]:
            store.fetch(folder)
    index = {}
    for entry in doc["files"]:
        path = store.fetch(entry)
        if entry["name"] in INDEXES:
            index[entry["name"]] = json.loads(path.read_bytes())
    for _, pack in packs(index):
        store.fetch(pack)


def newer(latest, public, serial, base, systems):
    check(0 < serial < 2**63 and 0 < base < 2**31, "请使用正整数的更新序号和基础包代数")
    if latest.exists():
        previous = verified(latest.read_bytes(), public)
        check(serial > previous["serial"], f"更新序号必须大于 {previous['serial']}")
        check(base >= previous["base"], "基础包代数不能降低")
        check(set(previous["systems"]) <= set(systems), "本次缺少上次发布的平台，请补齐或另选空目录测试")


def sign(store, public, args):
    # verify/activate run on a server that only needs this script and the public key.
    if __package__:
        from .build_hot import check_profile
    else:
        from build_hot import check_profile

    key = private_key(args.key)
    check(key.public_key().public_numbers() == public.public_numbers(), f"签名私钥与 {KEY_CS} 不匹配")
    check(re.fullmatch("[0-9A-Za-z][0-9A-Za-z._-]*", args.version), "版本号格式错误")
    newer(store.out / "latest", public, args.serial, args.base, args.systems)
    for name in args.systems:
        check_profile(CLIENT / "Builds/code" / name, args.development)
    subprocess.run([sys.executable, str(CLIENT / "native/build.py"), "check", "wasm"], check=True,
                   env={k: v for k, v in os.environ.items() if k not in ("PLUGINS", "ENGINE")})
    physics = (CLIENT / "native/kartclient.wasm").read_bytes()
    check(physics.startswith(b"\0asm\1\0\0\0"), "物理模块格式错误")
    systems = build_systems(store, args.systems, args.serial)
    files = game_files(store, args.content)
    doc = {"format": 1, "serial": args.serial, "version": args.version, "base": args.base, "notes": args.notes,
           "physics": store.add(physics), "systems": systems, "files": files}
    body = encode(doc)
    signature = key.sign(body, padding.PKCS1v15(), hashes.SHA256())
    return PREFIX + base64.b64encode(signature) + b"\n" + body


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest="action", required=True)
    for command in ("keygen", "export-key", "publish", "verify", "activate"):
        sub = actions.add_parser(command)
        if command in ("keygen", "export-key", "publish"):
            sub.add_argument("--key", required=True, type=Path)
        if command == "activate":
            sub.add_argument("--manifest", required=True, type=Path)
            sub.add_argument("--out", required=True, type=Path)
        if command in ("publish", "verify"):
            sub.add_argument("--out", type=Path, default=CLIENT / "Builds/update/kart-client")
        if command == "publish":
            sub.add_argument("--serial", type=int, required=True)
            sub.add_argument("--version", required=True)
            sub.add_argument("--base", type=int, default=1)
            sub.add_argument("--notes", default="")
            sub.add_argument("--development", action="store_true", help="仅接受开发版程序集，默认仅接受正式版")
            sub.add_argument("--systems", nargs="+", choices=SYSTEMS, default=SYSTEMS)
            sub.add_argument("--content", type=Path, default=Path(os.environ.get("KARTSIM_CONTENT") or CLIENT / "Content"))
    args = parser.parse_args()
    if hasattr(args, "key"):
        args.key = args.key.expanduser().resolve()
        check(not any((folder / ".git").exists() for folder in args.key.parents), "请把私钥放到仓库以外")
    if args.action == "keygen":
        return keygen(args.key)
    if args.action == "export-key":
        return export_key(private_key(args.key))
    public = trusted_key()
    store = Store(args.out.resolve())
    if args.action == "verify":
        doc = verified((store.out / "latest").read_bytes(), public)
        verify(store, doc)
    else:
        if args.action == "publish":
            check(store.out not in args.key.parents, "签名私钥不能放在发布目录")
        store.out.mkdir(parents=True, exist_ok=True)
        lock = store.out / ".publishing"
        lock.mkdir()  # Concurrent publishers must never overwrite a newer latest with an older one.
        try:
            data = sign(store, public, args) if args.action == "publish" else args.manifest.read_bytes()
            doc = verified(data, public)
            latest = store.out / "latest"
            newer(latest, public, doc["serial"], doc["base"], doc["systems"])
            verify(store, doc)
            replace(latest, data)  # Only switch after all direct and indirect objects have been verified.
        finally:
            lock.rmdir()
    print(f"{store.out}  {doc['version']}  序号 {doc['serial']}  平台 {', '.join(doc['systems'])}")
    print(f"已核验 {len(store.seen)} 个文件，共 {sum(store.seen.values()) / 1e6:.1f} MB，新增 {store.added / 1e6:.1f} MB")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"未完成，{error}") from None
