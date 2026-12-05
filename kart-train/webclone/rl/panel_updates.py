"""Version notice support for the training panel."""
import json
import re
import subprocess
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import diagnostics

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / "webclone" / "local" / "update.json"
DAY = 24 * 60 * 60
_lock = threading.Lock()
_state = {"status": "idle", "current": "", "latest": "", "newer": False}
_current_cache = None
_git_cache = None
_git_lock = threading.Lock()
GUIDE = ROOT / "docs" / "guide.md"


def _git_info():
    global _git_cache
    if _git_cache is not None:
        return _git_cache
    with _git_lock:
        if _git_cache is not None:
            return _git_cache
        _git_cache = _read_git_info()
        return _git_cache


def _read_git_info():
    try:
        text = (ROOT / "VERSION.txt").read_text("utf-8", errors="replace")
    except OSError:
        text = ""
    try:
        result = subprocess.run(["git", "show", "-s", "--format=%h%x00%ci", "HEAD"], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3)
        git, _, date = result.stdout.strip().partition("\x00") if result.returncode == 0 else ("未知", "", "")
    except (OSError, subprocess.SubprocessError):
        git, date = "未知", ""
    return text, git, date


def current_version():
    global _current_cache
    if _current_cache is not None:
        return _current_cache
    text, git, _ = _git_info()
    _current_cache = diagnostics.project_version(text, git)
    return _current_cache


def _current_compare_version():
    text, git, date = _git_info()
    if "$Format:" in text and date:
        return f"made from commit {git} {date}"
    return text


def _version_parts(text):
    match = re.search(r"(?:made from commit\s+)?([0-9a-f]{7,40})\s+(\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2}:\d{2}(?:\s+[+-]\d{4})?)?)", text or "", re.I)
    if not match:
        return None
    try:
        stamp = match.group(2)
        fmt = "%Y-%m-%d %H:%M:%S %z" if re.search(r"[+-]\d{4}$", stamp) else \
            "%Y-%m-%d %H:%M:%S" if ":" in stamp else "%Y-%m-%d"
        return datetime.strptime(stamp, fmt), match.group(1).lower()
    except ValueError:
        return None


def is_newer(current, latest):
    old, new = _version_parts(current), _version_parts(latest)
    return bool(old and new and new[0] > old[0])


def load_settings():
    try:
        value = json.loads(SETTINGS.read_text("utf-8"))
        return {"version_url": value.get("version_url", "") if isinstance(value, dict) else ""}
    except (OSError, ValueError):
        return {"version_url": ""}


def update_guide():
    try:
        text = GUIDE.read_text("utf-8")
    except OSError:
        return {"title": "更新项目", "content": "暂时无法读取更新步骤。"}
    match = re.search(r"^## 更新项目\s*$", text, re.M)
    if not match:
        return {"title": "更新项目", "content": "暂时没有更新步骤。"}
    body = text[match.end():]
    next_section = re.search(r"^##\s+", body, re.M)
    if next_section:
        body = body[:next_section.start()]
    return {"title": "更新项目", "content": body.strip()}


def save_settings(value):
    url = value.get("version_url", "") if isinstance(value, dict) else ""
    if not isinstance(url, str):
        raise ValueError("请输入 http 或 https 开头的版本文件地址。")
    url = url.strip()
    if url and not re.match(r"^https?://", url, re.I):
        raise ValueError("请输入 http 或 https 开头的版本文件地址。")
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({"version_url": url}, ensure_ascii=False), "utf-8")
    with _lock:
        _state.update(status="idle", current="", latest="", newer=False)
    return {"version_url": url}


def _read_version(url):
    request = urllib.request.Request(url, headers={"User-Agent": "kart-share-panel"})
    with urllib.request.urlopen(request, timeout=3) as response:
        return response.read(16 * 1024).decode("utf-8", errors="replace").strip()


def _check(url, current, compare_current=None):
    try:
        latest = _read_version(url)
        result = {"status": "ready", "current": current, "latest": latest,
                  "newer": is_newer(compare_current or current, latest), "checked": time.time()}
    except Exception:
        result = {"status": "failed", "current": current, "latest": "", "newer": False, "checked": time.time()}
    with _lock:
        _state.update(result)


def status():
    current = current_version()
    settings = load_settings()
    url = settings["version_url"]
    with _lock:
        result = dict(_state)
    if not url:
        return {**result, "status": "disabled", "current": current, "latest": "", "newer": False,
                "settings": settings}
    compare_current = _current_compare_version()
    due = time.time() - result.get("checked", 0) >= DAY
    if result["current"] != current or result["status"] == "idle" or due:
        with _lock:
            _state.update(status="checking", current=current, latest="", newer=False, checked=time.time())
        threading.Thread(target=_check, args=(url, current, compare_current), daemon=True).start()
        result = {**result, "status": "checking", "current": current, "latest": "", "newer": False}
    return {**result, "settings": settings}
