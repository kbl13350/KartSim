#!/usr/bin/env python3
"""Mirror kartweb.app into a self-contained local site (parallel curl backend).

Stages:
  sync       - recursively fetch text assets (html/js/css/json) with a parallel
               curl pool, including the resource manifest; record every
               referenced path in state.json.
  probe      - HEAD every pending binary and report total size.
  binaries   - download pending binaries (optionally capped with --max-mb).
  report     - summarize.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor

BASE = "https://kartweb.app"
ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(ROOT, "site")
STATE = os.path.join(ROOT, "state.json")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

TEXT_EXT = {".js", ".mjs", ".css", ".html", ".json", ".map", ".svg", ".txt", ".xml"}
BIN_EXT = {
    ".wasm", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".ico", ".bmp",
    ".ogg", ".mp3", ".wav", ".opus", ".mp4", ".webm", ".m4a",
    ".ktx2", ".dds", ".basis", ".glb", ".gltf", ".bin", ".dat",
    ".ttf", ".woff", ".woff2", ".otf", ".eot",
    ".rho5", ".rho", ".pk", ".zip", ".gz", ".br", ".zst", ".7z",
}
ALL_EXT = TEXT_EXT | BIN_EXT
# These required endpoints have no suffix and may be assembled dynamically by
# the client. The archive index is compressed binary, not a text asset.
RESOURCE_INDEX = "/__p3553/resources"
ARCHIVE_INDEX = "/__p3553/archive-index"
REQUIRED_INDEXES = {RESOURCE_INDEX, ARCHIVE_INDEX}
# Where the live site has the game's page: at /play/ since the official site took over /, at / before that. "/" stands
# for it everywhere here, and the mirror keeps it as index.html. A server may know /play/ only by the file's name.
GAME_PAGES = ("/play/", "/play/index.html", "/")
RE_GAME_ROOT = re.compile(r"""<main\s[^>]*id=["']app["']""")
RE_GAME_SCRIPT = re.compile(r"""<script\s[^>]*src=["']/assets/""")

RE_STR = re.compile(r"""["'`]([^"'`\s\\<>]{2,400})["'`]""")
RE_URL_CSS = re.compile(r"""url\(\s*['"]?([^'")\s]+)['"]?\s*\)""")
RE_IMPORT = re.compile(r"""(?:import|from)\s*\(?\s*["']([^"']+)["']""")
RE_HTML_ATTR = re.compile(r"""(?:src|href|content)\s*=\s*["']([^"']+)["']""")


def log(*a):
    print(*a, flush=True)


def ext_of(p: str) -> str:
    return os.path.splitext(p.split("?")[0].lower())[1]


def norm_url_path(p: str) -> str | None:
    p = p.strip()
    if not p or p.startswith(("data:", "blob:", "javascript:", "mailto:", "#", "//")):
        return None
    if p.startswith(BASE):
        p = p[len(BASE):] or "/"
    if p.startswith(("http://", "https://")):
        return None
    if p.startswith("./"):
        p = "/assets/" + p[2:]
    elif p.startswith("../"):
        return None
    elif not p.startswith("/"):
        if p.startswith("assets/"):
            p = "/" + p
        else:
            return None
    p = p.split("#")[0]
    return p or "/"


def looks_like_asset(p: str) -> bool:
    if "${" in p:  # a template in a script, not an address: only a site that answers everything with a page has it
        return False
    low = p.lower().split("?")[0]
    if low in REQUIRED_INDEXES:
        return True
    if os.path.splitext(low)[1] in ALL_EXT:
        return True
    return low.startswith(("/p3153/", "/p3553/", "/ui/", "/api/", "/assets/", "/audio/", "/sfx/", "/res/"))


def extract_refs(text: str) -> set[str]:
    out: set[str] = set()
    for rx in (RE_STR, RE_URL_CSS, RE_IMPORT, RE_HTML_ATTR):
        for m in rx.finditer(text):
            p = norm_url_path(m.group(1))
            if p and looks_like_asset(p):
                out.add(p)
    return out


def local_path(p: str) -> str:
    p = p.split("?")[0]
    rel = p.lstrip("/")
    if not rel or rel.endswith("/"):
        rel = (rel + "index.html").lstrip("/")
    return os.path.join(SITE, rel.replace("/", os.sep))


def is_game_page(file) -> bool:
    """Whether this file is the game's page. The site answers an address it does not know with a page too, and 200."""
    try:
        with open(file, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return False
    return bool(RE_GAME_ROOT.search(text) and RE_GAME_SCRIPT.search(text))


def ok(p: str) -> bool:
    d = local_path(p)
    if not os.path.exists(d) or os.path.getsize(d) == 0:
        return False
    # An interrupted download leaves a non-empty prefix behind. The index
    # endpoints therefore have to be decoded, not just checked for size.
    name = p.split("?")[0]
    try:
        if name == ARCHIVE_INDEX:
            with open(d, "rb") as f:
                zlib.decompress(f.read())
        elif name == RESOURCE_INDEX:
            with open(d, encoding="utf-8") as f:
                json.load(f)
        elif name == "/":
            return is_game_page(d)
    except (OSError, ValueError, zlib.error):
        return False
    return True


def load_state():
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    return {"refs": [], "done": {}, "failed": {}, "sizes": {}, "started": time.time()}


def save_state(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, ensure_ascii=False)
    os.replace(tmp, STATE)


def curl_batch(paths, workers: int = 16, to: str | None = None) -> None:
    """Download many paths in one parallel curl invocation (connection reuse); to: the file for a single path."""
    paths = [p for p in paths if p]
    if not paths:
        return
    with tempfile.TemporaryDirectory() as td:
        cfg = os.path.join(td, "curl.cfg")
        lines = [
            "silent",
            "show-error",
            "compressed",
            "fail",
            "location",
            "connect-timeout = 20",
            "max-time = 600",
            f'user-agent = "{UA}"',
            f'referer = "{BASE}/"',
        ]
        cookie = os.environ.get("KARTWEB_COOKIE")
        if cookie:
            lines.append(f'cookie = "{cookie}"')
        for p in paths:
            dest = (to or local_path(p)).replace(os.sep, "/")
            os.makedirs(os.path.dirname(dest) or SITE, exist_ok=True)
            url = BASE + urllib.parse.quote(p, safe="/%:@&=+$,;~()[]*!'")
            lines.append(f'url = "{url}"')
            lines.append(f'output = "{dest}"')
        with open(cfg, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        r = subprocess.run(
            ["curl", "--parallel", "--parallel-max", str(workers), "--config", cfg],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if r.stderr.strip():
            for ln in r.stderr.strip().splitlines()[:8]:
                log("   curl:", ln.strip())


def fetch_game_page() -> None:
    """Downloads the game's page to index.html; what is not the game's page is not kept."""
    page = local_path("/")
    part = page + ".part"
    for p in GAME_PAGES:
        curl_batch([p], to=part)
        if is_game_page(part):
            os.replace(part, page)
            return
        if os.path.exists(part):
            os.remove(part)


def is_html_error(p: str) -> bool:
    d = local_path(p)
    if not os.path.exists(d) or os.path.getsize(d) > 4096:
        return False
    try:
        with open(d, "rb") as f:
            head = f.read(200).lower()
        return head.lstrip().startswith(b"<html") or b"404 not found" in head
    except OSError:
        return False


def discover(workers: int = 16):
    os.makedirs(SITE, exist_ok=True)
    st = load_state()
    seen = {p for p in st["done"] if ok(p)}
    refs: set[str] = {r for r in st["refs"] if looks_like_asset(r)} | REQUIRED_INDEXES
    api_refs: set[str] = set(st.get("apis", []))
    frontier = ["/", "/sw.js", *refs]
    round_no = 0

    while frontier:
        batch = sorted({p for p in frontier if p not in seen
                        and ext_of(p) not in BIN_EXT and p.split("?")[0] != ARCHIVE_INDEX})
        for p in frontier:
            seen.add(p)
        if not batch:
            break
        round_no += 1
        log(f"[round {round_no}] fetching {len(batch)} text files")
        t0 = time.time()
        if "/" in batch:
            fetch_game_page()
        curl_batch([p for p in batch if p != "/"], workers)
        nbytes = 0
        new_refs: set[str] = set()
        for p in batch:
            if not ok(p) or is_html_error(p):
                st["failed"][p] = "missing-or-html"
                if ok(p) and is_html_error(p):
                    os.remove(local_path(p))
                continue
            d = local_path(p)
            size = os.path.getsize(d)
            nbytes += size
            st["done"][p] = {"bytes": size}
            st["failed"].pop(p, None)
            try:
                with open(d, encoding="utf-8", errors="replace") as source:
                    text = source.read()
            except OSError:
                continue
            for ref in extract_refs(text):
                if ref.startswith("/api/"):
                    api_refs.add(ref)
                    continue
                refs.add(ref)
                if ref not in seen:
                    new_refs.add(ref)
        st["apis"] = sorted(api_refs)
        st["refs"] = sorted(refs)
        save_state(st)
        dt = max(time.time() - t0, 0.01)
        log(f"           {nbytes / 1048576:.2f} MB in {dt:.1f}s ({nbytes / 1048576 / dt:.2f} MB/s), "
            f"{len(new_refs)} new refs")
        frontier = list(new_refs)

    pending = sorted(r for r in refs if not ok(r))
    log(f"\ntext files: {len(st['done'])}   failed: {len(st['failed'])}   pending binaries: {len(pending)}")
    # A failed entry can be stale: the file may have arrived through another
    # stage or a previous interrupted run. Keep only genuinely missing files.
    for p in list(st["failed"]):
        if ok(p):
            st["failed"].pop(p, None)
    # Persist required binary indexes even when all text assets were already
    # present, so upgrading an existing mirror still repairs missing indexes.
    st["refs"] = sorted(refs)
    save_state(st)
    return 1 if st["failed"] else 0


def probe():
    st = load_state()
    pending = sorted(r for r in st["refs"] if not ok(r))
    total = 0

    def head(p):
        req = urllib.request.Request(BASE + urllib.parse.quote(p, safe="/%"), method="HEAD",
                                     headers={"User-Agent": UA, "Referer": BASE + "/"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return p, int(r.headers.get("Content-Length") or 0), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            return p, -e.code, "ERR"
        except Exception as e:  # noqa: BLE001
            return p, -1, str(e)[:60]

    with ThreadPoolExecutor(max_workers=16) as ex:
        for p, size, ctype in ex.map(head, pending):
            st["sizes"][p] = {"size": size, "type": ctype}
            if size > 0:
                total += size
    save_state(st)
    log(f"pending binaries: {len(pending)}   total ~ {total / 1048576:.1f} MB")
    groups = {}
    for p in pending:
        key = "/".join(p.split("/")[:2])
        groups.setdefault(key, [0, 0])
        groups[key][0] += 1
        groups[key][1] += max(st["sizes"][p]["size"], 0)
    for k, (n, b) in sorted(groups.items(), key=lambda kv: -kv[1][1])[:15]:
        log(f"  {k:<28} {n:>5} files {b / 1048576:>9.1f} MB")


def binaries(max_mb: float | None = None, workers: int = 16):
    st = load_state()
    pending = sorted(r for r in st["refs"] if not ok(r))
    if max_mb is not None:
        pending = [p for p in pending if st["sizes"].get(p, {}).get("size", 0) <= max_mb * 1048576]
    log(f"downloading {len(pending)} binaries")
    CH = 24
    for i in range(0, len(pending), CH):
        chunk = pending[i:i + CH]
        t0 = time.time()
        curl_batch(chunk, workers)
        got = 0
        for p in chunk:
            if ok(p) and not is_html_error(p):
                st["done"][p] = {"bytes": os.path.getsize(local_path(p))}
                st["failed"].pop(p, None)
                got += os.path.getsize(local_path(p))
            else:
                st["failed"][p] = "missing"
                if ok(p) and is_html_error(p):
                    os.remove(local_path(p))
        save_state(st)
        log(f"  chunk {i // CH + 1}: {got / 1048576:.2f} MB in {time.time() - t0:.1f}s")
    missing = [p for p in pending if not ok(p)]
    if missing:
        log(f"failed downloads: {len(missing)} (run again to retry)")
    return 1 if missing else 0


def report():
    st = load_state()
    done, failed = st["done"], st["failed"]
    log(f"downloaded : {len(done)} files, {sum(v['bytes'] for v in done.values()) / 1048576:.2f} MB")
    log(f"failed     : {len(failed)}")
    pending = sorted(r for r in st["refs"] if not ok(r))
    log(f"pending    : {len(pending)}")
    for p in pending[:25]:
        log("   -", p, st["sizes"].get(p, {}).get("size", "?"))
    if failed:
        log("failures:")
        for k, v in list(failed.items())[:15]:
            log("   !", k, v)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "sync"
    w = 16
    if "--workers" in sys.argv:
        w = int(sys.argv[sys.argv.index("--workers") + 1])
    if cmd == "sync":
        sys.exit(discover(w))
    elif cmd == "probe":
        probe()
    elif cmd == "binaries":
        mb = None
        if "--max-mb" in sys.argv:
            mb = float(sys.argv[sys.argv.index("--max-mb") + 1])
        sys.exit(binaries(mb, w))
    elif cmd == "report":
        report()
    else:
        log(__doc__)
        sys.exit(1)
