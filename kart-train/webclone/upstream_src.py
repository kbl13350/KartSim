"""The game client sources this project builds on (kbl13350/KartSim, only its client folder), without git.

There are two places they can come from:

- Inside a KartSim checkout (this project is its kart-train folder): the client folder of that same checkout, as it is
  on disk. The trainer then runs the physics of the game it sits next to, and a change in client/ reaches the trainer
  the next time setup runs. Nothing is built in client/ itself: webclone/KartSim-src/client is a build copy of it.
- The stand-alone share package: the upstream repository has no license, so the sources are downloaded on the computer
  that uses them, from GitHub or a GitHub download proxy, whichever answers fastest. What arrives is checked against
  the git tree of the client folder at the pinned commit, so a proxy cannot hand over anything else.

The project's changes to those sources (upstream/*.patch) are applied to the build copy in both cases, again without git.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

# The stand-alone package's pin: the commit upstream/*.patch and the tests were last brought up to (the state of
# client/ this project was moved into the KartSim repository on). Inside the repository the pin is not used.
COMMIT = "6e76edd579ae7004d7cdaef8eb918183f0e1cb53"
CLIENT_TREE = "6d00fc497b4a88e959f768d8ab9a2cf5bc9020c3"
ARCHIVE = f"https://github.com/kbl13350/KartSim/archive/{COMMIT}.zip"
SOURCES = [ARCHIVE] + [proxy + ARCHIVE for proxy in ("https://gh-proxy.com/", "https://ghproxy.net/", "https://ghfast.top/")]
MARK = ".kartshare-upstream"
RESUMES = 5  # goes at one source for as long as each one adds to the partial download
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def _object(kind: bytes, data: bytes) -> bytes:
    return hashlib.sha1(kind + b" " + str(len(data)).encode() + b"\0" + data).digest()


def git_tree(files: dict[str, tuple[str, bytes]]) -> str:
    """The git tree id of {relative path: (mode, content)}, as git would compute it for that folder."""
    root: dict = {}
    for path, entry in files.items():
        *folders, name = path.split("/")
        node = root
        for folder in folders:
            node = node.setdefault(folder, {})
        node[name] = entry

    def tree(node: dict) -> bytes:
        entries = []
        for name, value in node.items():
            if isinstance(value, dict):
                entries.append((name + "/", b"40000 " + name.encode() + b"\0" + tree(value)))
            else:
                entries.append((name, value[0].encode() + b" " + name.encode() + b"\0" + _object(b"blob", value[1])))
        entries.sort(key=lambda entry: entry[0].encode())
        return _object(b"tree", b"".join(entry[1] for entry in entries))

    return tree(root).hex()


def client_files(archive: zipfile.ZipFile) -> dict[str, tuple[str, bytes]]:
    """The client folder of a GitHub source archive: {path inside client: (git mode, content)}."""
    files = {}
    for info in archive.infolist():
        top, _, rest = info.filename.partition("/")
        if info.is_dir() or not rest.startswith("client/"):
            continue
        mode = info.external_attr >> 16
        kind = "120000" if mode & 0o170000 == 0o120000 else "100755" if mode & 0o111 else "100644"
        files[rest[len("client/"):]] = (kind, archive.read(info))
    return files


def present(src: Path, source: Path | None = None) -> bool:
    """True when src/client holds the sources this project builds on.

    With source (the client folder of the KartSim checkout around this project): an up-to-date build copy of it.
    Without: the pinned sources (downloaded here, or an older git checkout of that commit)."""
    if not (src / "client").is_dir():
        return False
    mark = src / MARK
    if source is not None:
        return mark.is_file() and mark.read_text("utf-8").strip() == REPOSITORY + fingerprint(source)
    if mark.is_file() and mark.read_text("utf-8").strip() == COMMIT:
        return True
    head = src / ".git" / "HEAD"
    return head.is_file() and head.read_text("utf-8").strip() == COMMIT


REPOSITORY = "repository:"  # the mark of a build copy: this word and the fingerprint of the folder it was copied from
SYNCED = ".kartshare-synced"  # the paths the last sync copied, so a file deleted from client/ leaves the copy too
BUILT = {"node_modules", "dist", "dist-ai", "build", ".vite"}  # installed or built there: never part of the sources
WEBSITE = "site"  # client/site, the official site: no part of the game, and its pictures and films are large


def repository(project: Path) -> Path | None:
    """The client folder of the KartSim checkout that holds this project (<KartSim>/kart-train), or None.

    None is the stand-alone share package, which downloads the pinned commit instead."""
    client = project.parent / "client"
    owned = (client / "package.json").is_file() and (client / "src" / "physics").is_dir() \
        and (client / "src" / "timeattack").is_dir()
    return client if owned else None


def repository_files(client: Path) -> dict[str, tuple[str, bytes]]:
    """The checkout's client folder as it is on disk now: {path: (git mode, content)}.

    Uncommitted edits count; installed and built files and the official site do not. Read from disk rather than
    through git, so a copy of the repository made from a GitHub archive (no .git folder) works the same."""
    files = {}
    for folder, names, leaves in os.walk(client):
        names[:] = sorted(name for name in names if name not in BUILT and not (name == WEBSITE and Path(folder) == client))
        for leaf in leaves:
            if leaf == ".DS_Store" or leaf.endswith(".log"):
                continue
            path = Path(folder) / leaf
            mode = "100755" if os.name != "nt" and path.stat().st_mode & 0o111 else "100644"
            files[path.relative_to(client).as_posix()] = (mode, path.read_bytes())
    return files


def fingerprint(client: Path) -> str:
    """One id for everything repository_files() returns: it changes when any source file does."""
    return git_tree(repository_files(client))


def sync(client: Path, src: Path) -> tuple[str, int, int]:
    """Makes src/client the build copy of the checkout's client folder: (fingerprint, files written, files removed).

    Only what differs is written, so node_modules and an unchanged copy stay as they are. When a source did change,
    everything generated from the old sources goes too (the copied bench files, the bundles, unpacked tracks, kart
    profiles and the AI page, all of which sit at the top of the copy): setup and the trainer make them again, and
    nothing built on the old physics is left to be picked up by mistake."""
    files = repository_files(client)
    target, listing = src / "client", src / SYNCED
    target.mkdir(parents=True, exist_ok=True)
    try:
        previous = set(json.loads(listing.read_text("utf-8")))
    except (OSError, ValueError):
        previous = set()
    removed = 0
    for path in sorted(previous - set(files)):
        stale = target / path
        if stale.is_file():
            stale.unlink()
            removed += 1
    written = 0
    for path, (mode, data) in files.items():
        destination = target / path
        if destination.is_file() and destination.read_bytes() == data:
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        if os.name != "nt":
            destination.chmod(0o755 if mode == "100755" else 0o644)
        written += 1
    if previous and (written or removed):
        for entry in target.iterdir():
            if entry.is_file() and entry.name not in files:
                entry.unlink()
        shutil.rmtree(target / "dist-ai", ignore_errors=True)
    listing.write_text(json.dumps(sorted(files), ensure_ascii=False), "utf-8")
    mark = git_tree(files)
    (src / MARK).write_text(REPOSITORY + mark + "\n", "utf-8")
    return mark, written, removed


def _open(url: str, start: int = 0, timeout: float = 30):
    headers = {"User-Agent": UA}
    if start:
        headers["Range"] = f"bytes={start}-"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout)


def probe(url: str, seconds: float = 8, size: int = 1 << 20) -> float:
    """Bytes per second for the first megabyte of url; 0 when it does not answer in time."""
    started, got = time.monotonic(), 0
    try:
        with _open(url, timeout=seconds) as response:
            while got < size and time.monotonic() - started < seconds:
                chunk = response.read(65536)
                if not chunk:
                    break
                got += len(chunk)
    except (OSError, urllib.error.URLError, ValueError):
        return 0.0
    return got / max(time.monotonic() - started, 0.001)


def ranked(sources: list[str], say=print) -> list[str]:
    """All sources, fastest first: measured together, so this takes at most one probe's time."""
    speeds = {}
    threads = [threading.Thread(target=lambda url=url: speeds.__setitem__(url, probe(url)), daemon=True) for url in sources]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(12)
    order = sorted(sources, key=lambda url: -speeds.get(url, 0.0))
    say("测速：" + "，".join(f"{_name(url)} {speeds.get(url, 0.0) / 1048576:.1f} MB/s" for url in order))
    return order


def _name(url: str) -> str:
    return url.split("/")[2] if url == ARCHIVE or not url.endswith(ARCHIVE) else url[: -len(ARCHIVE)].split("/")[2]


def download(url: str, target: Path, say=print) -> None:
    """Downloads url to target, resuming a partial download of the same url; shows progress."""
    part, origin = target.with_name(target.name + ".part"), target.with_name(target.name + ".part.src")
    if not (origin.is_file() and origin.read_text("utf-8") == url):
        part.unlink(missing_ok=True)
        origin.write_text(url, "utf-8")
    start = part.stat().st_size if part.exists() else 0
    try:
        with _open(url, start) as response:
            if start and response.status != 206:
                start = 0  # the server ignored the range: start over
            total = response.headers.get("Content-Length")
            total = int(total) + start if total and total.isdigit() else None
            done, began, shown = start, time.monotonic(), 0.0
            with open(part, "ab" if start else "wb") as out:
                while chunk := response.read(1 << 20):
                    out.write(chunk)
                    done += len(chunk)
                    now = time.monotonic()
                    if now - shown >= 2:
                        shown = now
                        rate = (done - start) / 1048576 / max(now - began, 0.001)
                        size = f"/{total / 1048576:.0f}" if total else ""
                        print(f"\r     {done / 1048576:.0f}{size} MB  {rate:.1f} MB/s   ", end="", flush=True)
    except http.client.HTTPException as error:
        # IncompleteRead and its kin are not OSError. What arrived stays in the .part file for the next go.
        print()
        raise OSError(f"连接中断（{type(error).__name__}）") from error
    print()
    if total and done != total:
        raise OSError(f"只下载到 {done}/{total} 字节")
    part.replace(target)
    origin.unlink(missing_ok=True)


def unpack(archive_path: Path, src: Path) -> None:
    """Puts the client folder of the archive into src/client after checking it is exactly the pinned tree."""
    with zipfile.ZipFile(archive_path) as archive:
        files = client_files(archive)
    tree = git_tree(files)
    if tree != CLIENT_TREE:
        raise ValueError(f"内容和项目用的版本不一致（client tree {tree[:7]}，应为 {CLIENT_TREE[:7]}）")
    staging = src / "client.unpacking"
    shutil.rmtree(staging, ignore_errors=True)
    for path, (mode, data) in files.items():
        target = staging / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if mode == "100755" and os.name != "nt":
            target.chmod(0o755)
    staging.replace(src / "client")
    (src / MARK).write_text(COMMIT + "\n", "utf-8")


def fetch(src: Path, cache: Path, say=print, sources: list[str] | None = None) -> None:
    """Downloads and unpacks the pinned client sources into src/client, trying the fastest source first."""
    src.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / f"KartSim-{COMMIT[:7]}.zip"
    errors = []
    if archive.is_file():
        try:
            return unpack(archive, src)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            errors.append(f"已下载的压缩包：{error}")
            archive.unlink(missing_ok=True)
    part = archive.with_name(archive.name + ".part")
    for url in ranked(sources or SOURCES, say):
        say(f"从 {_name(url)} 下载游戏前端源码（约 250 MB，只取其中 client 文件夹）")
        for attempt in range(RESUMES):
            had = part.stat().st_size if part.exists() else 0
            try:
                download(url, archive, say)
                unpack(archive, src)
                archive.unlink(missing_ok=True)
                return
            except (ValueError, zipfile.BadZipFile) as error:  # the wrong content: asking again would bring the same
                problem = error
            except (OSError, urllib.error.URLError) as error:
                problem = error
                # A connection that dropped mid-file: carry on from where it stopped, as long as that gets further.
                if attempt + 1 < RESUMES and (part.stat().st_size if part.exists() else 0) > had:
                    say(f"{_name(url)} 的连接断了（{error}），从断点接着下")
                    continue
            errors.append(f"{_name(url)}：{problem}")
            say(f"{_name(url)} 没成功（{problem}），换下一个")
            archive.unlink(missing_ok=True)
            break
    raise OSError("；".join(errors))


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_patch(text: str) -> list[tuple[str, list[tuple[int, list[str], list[str]]]]]:
    """[(path, [(old start, old lines, new lines)])] of a git diff that only changes existing text files."""
    files, lines, index = [], text.splitlines(), 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if line.startswith("+++ "):
            path = line[4:].strip()
            files.append((path[2:] if path.startswith("b/") else path, []))
        elif (match := HUNK.match(line)) and files:
            old_left, new_left = int(match[2] or 1), int(match[4] or 1)
            old, new = [], []
            while (old_left or new_left) and index < len(lines):
                body = lines[index]
                index += 1
                if body.startswith("\\"):
                    continue
                mark, rest = body[:1] or " ", body[1:]
                if mark in " -":
                    old.append(rest)
                    old_left -= 1
                if mark in " +":
                    new.append(rest)
                    new_left -= 1
            files[-1][1].append((int(match[1]), old, new))
    return files


def _apply(lines: list[str], hunks, reverse: bool) -> list[str] | None:
    result, shift = list(lines), 0
    for start, old, new in hunks:
        if reverse:
            old, new = new, old
        expected = max(start - 1 + shift, 0)
        spots = [at for at in range(len(result) - len(old) + 1) if result[at:at + len(old)] == old]
        if not spots:
            return None
        at = min(spots, key=lambda spot: abs(spot - expected))
        result[at:at + len(old)] = new
        shift += len(new) - len(old)
    return result


def apply_patch(root: Path, text: str, check_only: bool = False) -> str:
    """'applied' (already there), 'done' (applied now), 'missing' (check_only and not there) or 'conflict'.

    Works on files with either line ending (a git checkout on Windows has CRLF) and keeps the ending they had."""
    patched, forward_ok, reverse_ok = {}, True, True
    for path, hunks in parse_patch(text):
        target = root / path
        if not target.is_file():
            return "conflict"
        raw = target.read_bytes().decode("utf-8")
        lines = raw.replace("\r\n", "\n").split("\n")
        reverse_ok = reverse_ok and _apply(lines, hunks, reverse=True) is not None
        forward = _apply(lines, hunks, reverse=False)
        forward_ok = forward_ok and forward is not None
        if forward is not None:
            patched[target] = ("\r\n" if "\r\n" in raw else "\n").join(forward)
    if reverse_ok:
        return "applied"
    if not forward_ok:
        return "conflict"
    if check_only:
        return "missing"
    for target, content in patched.items():
        target.write_bytes(content.encode("utf-8"))
    return "done"
