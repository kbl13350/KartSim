"""Create a small, privacy-filtered support archive for the training panel."""
from __future__ import annotations

import ctypes
import datetime as _dt
import io
import json
import os
import platform
import re
import socket
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FARM_DIR = Path(__file__).resolve().parent / "farm"
if str(FARM_DIR) not in sys.path:
    sys.path.insert(0, str(FARM_DIR))
try:
    import farm
except Exception:  # pragma: no cover - the CLI still reports a useful archive
    farm = None

MAX_ZIP_BYTES = 20 * 1024 * 1024
LOG_LINES = 2000
TASK_LOG_LINES = 500
PROGRESS_LINES = 200
SENSITIVE = re.compile(r"(?:key|token|secret|password|credential|approval|approve|authorization|cookie)", re.I)
USER_PATH = re.compile(r"(?i)([A-Za-z]:\\Users\\)[^\\\s/'\"]+")


def _safe_text(value):
    return USER_PATH.sub(r"\1<user>", str(value)).replace(str(ROOT), "<project>")


def _redact(value, key=""):
    if SENSITIVE.search(key):
        return "***"
    if isinstance(value, dict):
        return {str(k): _redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        result, sensitive_next = [], False
        for item in value:
            if sensitive_next:
                result.append("***")
                sensitive_next = False
                continue
            result.append(_redact(item, key))
            sensitive_next = isinstance(item, str) and (SENSITIVE.search(item.lstrip("-")) is not None)
        return result
    if isinstance(value, str):
        return _safe_text(value)
    return value


def redact_data(value):
    """Return JSON-compatible data with credentials and user paths removed."""
    return _redact(value)


def _tail(path, lines, byte_limit=None, secrets=()):
    try:
        text = path.read_text("utf-8", errors="replace")
    except Exception as error:
        return f"无法读取：{_safe_text(error)}\n"
    rows = text.splitlines()
    result = "\n".join(rows[-lines:]) + ("\n" if rows else "")
    if byte_limit is not None and len(result.encode("utf-8")) > byte_limit:
        raw = result.encode("utf-8")[-byte_limit:]
        result = "（内容过长，已截短为尾部）\n" + raw.decode("utf-8", errors="replace")
    result = _safe_text(result)
    for secret in secrets:
        if secret:
            result = result.replace(secret, "***")
    return result


def _read_json(path):
    try:
        value = json.loads(path.read_text("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("内容不是 JSON 对象")
        return value
    except Exception as error:
        return {"无法读取": _safe_text(error)}


def _command(args, cwd=ROOT):
    try:
        result = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=30,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        output = (result.stdout or "") + (result.stderr or "")
        return output.rstrip() or f"退出码：{result.returncode}"
    except Exception as error:
        return f"无法读取：{_safe_text(error)}"


def _memory_mb():
    try:
        if os.name == "nt":
            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                            ("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong),
                            ("total_page", ctypes.c_ulonglong), ("free_page", ctypes.c_ulonglong),
                            ("total_virtual", ctypes.c_ulonglong), ("free_virtual", ctypes.c_ulonglong),
                            ("free_extended", ctypes.c_ulonglong)]
            status = Status()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status.total // (1024 * 1024)
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) // 1024
    except Exception:
        pass
    return None


def _gpu():
    try:
        output = _command(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"])
        if not output.startswith("无法读取") and output and not output.startswith("退出码"):
            return output.splitlines()[0].strip()
    except Exception:
        pass
    return "未知"


def _torch_info():
    try:
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
        gpu = torch.cuda.get_device_name(0) if device == "cuda" else "未知"
        return torch.__version__, device, gpu
    except Exception as error:
        return f"无法读取：{_safe_text(error)}", "未知", _gpu()


def _port(port):
    try:
        with socket.socket() as probe:
            probe.settimeout(0.3)
            return probe.connect_ex(("127.0.0.1", port)) == 0
    except OSError:
        return False


def _hub_path():
    return (farm.STATE / "hub.json") if farm else ROOT / "webclone" / "farm" / "state" / "hub.json"


def _status_lines(hub):
    now = _dt.datetime.now().timestamp()
    workers = hub.get("workers", {})
    jobs = hub.get("jobs", {})
    if not isinstance(workers, dict):
        workers = {}
    if not isinstance(jobs, dict):
        jobs = {}
    lines = ["训练电脑："]
    for name, worker in workers.items():
        if not isinstance(worker, dict):
            worker = {}
        seen = worker.get("seen")
        when = _dt.datetime.fromtimestamp(seen).isoformat(timespec="seconds") if isinstance(seen, (int, float)) else "未知"
        online = isinstance(seen, (int, float)) and now - seen < 120
        lines.append(f"- {name}：{'在线' if online else '离线'}；最后汇报 {when}；"
                     + balance_text(worker.get("load_balance")))
    lines.append("进行中和排队的任务：")
    active = [(name, job) for name, job in jobs.items() if job.get("status") in ("queued", "running", "stopping")]
    lines.extend(f"- {name}：{job.get('status', '未知')}；电脑 {job.get('worker', '未知')}" for name, job in active)
    if not active:
        lines.append("- 无")
    return lines


def balance_text(balance):
    """Current load-balance step if tasks run, plus the saved calibration table."""
    balance = balance if isinstance(balance, dict) else {}
    parts = []
    if balance.get("phase") and balance.get("workers"):
        parts.append(f"当前 phase={balance['phase']} workers={balance['workers']} reason={balance.get('reason', '未知')}")
    table = balance.get("table")
    best = table.get("best") if isinstance(table, dict) else None
    calibrated = []
    for key, workers in sorted((best or {}).items()):
        tasks = str(key).split("x", 1)[0]
        calibrated.append(f"{tasks} 个任务 → {workers} 档")
    parts.append("已标定：" + "、".join(calibrated) if calibrated else "尚未标定")
    return "负载 " + "；".join(parts)


def project_version(text, git):
    """VERSION.txt is filled in by git archive; a working copy still holds the placeholder."""
    text = (text or "").strip()
    if not text:
        return "未知"
    if "$Format:" in text:
        return f"开发版（git {git}）"
    return text


def collect_entries():
    """Collect archive entries as (name, bytes, is_log), without writing files."""
    hub = _read_json(_hub_path())
    torch_version, device, torch_gpu = _torch_info()
    try:
        version = (ROOT / "VERSION.txt").read_text("utf-8", errors="replace")
    except OSError:
        version = ""
    try:
        git = _command(["git", "rev-parse", "--short", "HEAD"])
        git = git if git and not git.startswith(("无法读取", "退出码")) else "未知"
    except Exception:
        git = "未知"
    version = project_version(version, git)
    summary = [
        "卡丁车项目诊断摘要", "=" * 24,
        f"项目版本：{version}；git：{git}", f"操作系统：{platform.platform()}",
        f"CPU 线程数：{os.cpu_count() or '未知'}", f"内存：{_memory_mb() or '未知'} MB",
        f"显卡：{torch_gpu if torch_gpu != '未知' else _gpu()}", f"Python：{platform.python_version()}",
        f"Torch：{torch_version}", f"训练设备：{device}", "", "setup_env.py --check：",
        _command([sys.executable, "webclone/setup_env.py", "--check"]), "", "端口：",
    ]
    try:
        import config
    except ImportError:  # downloaded standalone by a worker, where webclone/config.py is absent
        ports = (8865, 8890, 8892, 8895)
    else:
        ports = (config.FARM_PORT, config.PANEL_PORT, config.WORKER_DASHBOARD_PORT, config.LIVE_PORT)
    summary.extend(f"- {port}：{'正在监听' if _port(port) else '未监听'}" for port in ports)
    if "无法读取" in hub:
        summary.extend(["", f"派活程序状态：无法读取：{hub['无法读取']}"])
    summary.extend(["", *_status_lines(hub)])
    secrets = _secret_values(hub)
    summary_text = "\n".join(summary) + "\n"
    for secret in secrets:
        if secret:
            summary_text = summary_text.replace(secret, "***")
    entries = [("summary.txt", summary_text, False)]
    logs = ROOT / "logs"
    if logs.exists():
        for path in sorted(logs.glob("*")):
            if path.is_file():
                entries.append((f"logs/{path.name}", _tail(path, LOG_LINES, secrets=secrets), True))
    else:
        entries.append(("logs/README.txt", "无法读取：logs 文件夹不存在。\n", False))
    jobs = hub.get("jobs", {})
    if not isinstance(jobs, dict):
        jobs = {}
    selected = [(name, job) for name, job in jobs.items()
                if isinstance(job, dict) and job.get("status") in ("queued", "running", "stopping")]
    selected += sorted(((name, job) for name, job in jobs.items()
                        if isinstance(job, dict) and job.get("status") not in ("queued", "running", "stopping")),
                       key=lambda pair: pair[1].get("ended", 0), reverse=True)[:3]
    runs = (farm.RUNS if farm else ROOT / "webclone" / "farm" / "state" / "runs")
    for name, _job in selected:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(name)):
            continue
        folder = runs / name
        entries.append((f"tasks/{name}/log.txt", _tail(folder / "log.txt", TASK_LOG_LINES, secrets=secrets), True))
        for filename in ("config.json",):
            path = folder / filename
            if path.exists():
                try:
                    content = json.dumps(redact_data(json.loads(path.read_text("utf-8"))), ensure_ascii=False, indent=2) + "\n"
                except Exception:
                    content = _tail(path, 200, secrets=secrets)
            else:
                content = "无法读取：文件不存在。\n"
            entries.append((f"tasks/{name}/{filename}", content, False))
        entries.append((f"tasks/{name}/progress.csv", _tail(folder / "progress.csv", PROGRESS_LINES, secrets=secrets), True))
    entries.append(("hub.json", json.dumps(redact_data(hub), ensure_ascii=False, indent=2) + "\n", False))
    return entries


def collect_worker_entries(worker_dir):
    """Collect a worker-local support archive using the shared redaction rules."""
    worker_dir = Path(worker_dir)
    secrets = []
    try:
        key = (worker_dir / "key.txt").read_text("utf-8").strip()
        if key:
            secrets.append(key)
    except OSError:
        pass
    try:
        state = _read_json(worker_dir / "worker_dashboard_state.json")
    except Exception as error:
        state = {"无法读取": _safe_text(error)}
    version = "未知"
    try:
        version_text = (worker_dir / "pack" / "VERSION").read_text("utf-8", errors="replace")
        version = project_version(version_text, "未知")
    except OSError:
        pass
    runtime = {}
    try:
        runtime = _read_json(worker_dir / "python-runtime.json")
    except Exception:
        pass
    roots = [worker_dir, *sorted(worker_dir.glob("slot-*"))]
    runs = []
    secret_data = [state, runtime]
    for root in roots:
        for path in root.glob("pack/runs/*/config.json"):
            runs.append((root, path.parent.name, path.parent))
            try:
                secret_data.append(json.loads(path.read_text("utf-8")))
            except (OSError, ValueError):
                pass
    for value in secret_data:
        secrets.extend(_secret_values(value))
    summary = [
        "训练电脑诊断摘要", "=" * 24,
        f"电脑：{_safe_text(platform.node() or '未知')}", f"训练包版本：{version}",
        f"操作系统：{platform.platform()}", f"CPU 线程数：{os.cpu_count() or '未知'}",
        f"内存：{_memory_mb() or '未知'} MB", f"显卡：{_safe_text(runtime.get('gpu') or _gpu())}",
        f"Python：{_safe_text(runtime.get('python') or platform.python_version())}",
        f"Torch：{_safe_text(runtime.get('torch') or '未知')}",
        f"训练设备：{_safe_text(runtime.get('device') or '未知')}",
        "", "worker 状态：",
    ]
    if "无法读取" in state:
        summary.append(f"无法读取：{state['无法读取']}")
    else:
        active = state.get("active", [])
        if not isinstance(active, list):
            active = []
        summary.extend([f"状态页端口：{state.get('port', '未知')}",
                        f"活动任务：{', '.join(_safe_text(name) for name in active if isinstance(name, str)) or '无'}"])
    entries = [("summary.txt", "\n".join(summary) + "\n", False)]
    setup_log = worker_dir / "python-setup.log"
    entries.append(("logs/python-setup.log", _tail(setup_log, LOG_LINES, secrets=secrets), True))
    if "无法读取" not in state:
        active = state.get("active", [])
        active_names = {name for name in active if isinstance(name, str)} if isinstance(active, list) else set()
        run_by_name = {name: run for _root, name, run in runs}
        for name in sorted(active_names):
            if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
                continue
            run = run_by_name.get(name, worker_dir / "pack" / "runs" / name)
            entries.append((f"tasks/{name}/log.txt", _tail(run / "log.txt", TASK_LOG_LINES, secrets=secrets), True))
            for filename in ("config.json", "progress.csv"):
                path = run / filename
                if filename == "config.json":
                    try:
                        content = json.dumps(redact_data(json.loads(path.read_text("utf-8"))),
                                             ensure_ascii=False, indent=2) + "\n"
                    except Exception as error:
                        content = f"无法读取：{_safe_text(error)}\n"
                else:
                    content = _tail(path, PROGRESS_LINES, secrets=secrets)
                entries.append((f"tasks/{name}/{filename}", content, filename == "progress.csv"))
    return entries


def _secret_values(hub):
    values = []
    def visit(value, key=""):
        if isinstance(value, dict):
            for name, item in value.items():
                if SENSITIVE.search(str(name)) and isinstance(item, (str, int, float)):
                    values.append(str(item))
                visit(item, str(name))
        elif isinstance(value, list):
            sensitive_next = False
            for item in value:
                if sensitive_next and isinstance(item, (str, int, float)):
                    values.append(str(item))
                    sensitive_next = False
                    continue
                visit(item, key)
                sensitive_next = isinstance(item, str) and SENSITIVE.search(item.lstrip("-")) is not None
    visit(hub)
    for folder in (FARM_DIR / "local-worker",):
        key_file = folder / "key.txt"
        try:
            values.append(key_file.read_text("utf-8").strip())
        except OSError:
            pass
    return tuple(value for value in values if value)


def _archive(entries, log_limit=None):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content, is_log in entries:
            if isinstance(content, str):
                if log_limit and is_log:
                    raw = content.encode("utf-8")
                    if len(raw) > log_limit:
                        content = "（内容过长，已截短为尾部）\n" + raw[-log_limit:].decode("utf-8", errors="replace")
                content = content.encode("utf-8")
            archive.writestr(name, content)
    return output.getvalue()


def _create_archive(entries):
    data = _archive(entries)
    limit = 1 << 20
    while len(data) > MAX_ZIP_BYTES and limit >= 4096:
        entries = [(name, (content + "\n诊断包超过 20 MB，日志已截短。" if name == "summary.txt" else content), is_log)
                   for name, content, is_log in entries]
        data = _archive(entries, limit)
        limit //= 2
    if len(data) > MAX_ZIP_BYTES:
        entries = [(name, content, is_log) for name, content, is_log in entries if not is_log]
        data = _archive(entries)
    if len(data) > MAX_ZIP_BYTES:
        # A malformed or unexpectedly huge JSON source must not defeat the hard cap.
        clipped = []
        budget = max(1024, MAX_ZIP_BYTES // max(1, len(entries)))
        for name, content, is_log in entries:
            raw = content.encode("utf-8") if isinstance(content, str) else content
            clipped.append((name, raw[:budget], is_log))
        data = _archive(clipped)
    return data, filename()


def create_archive():
    return _create_archive(collect_entries())


def create_worker_archive(worker_dir):
    return _create_archive(collect_worker_entries(worker_dir))


def filename(now=None):
    now = now or _dt.datetime.now()
    host = re.sub(r"[^A-Za-z0-9_.-]+", "_", platform.node() or "computer").strip("._-") or "computer"
    return f"kart-diagnostics-{host}-{now:%Y%m%d-%H%M}.zip"


def generate(output_dir=ROOT, now=None):
    data, name = create_archive()
    path = Path(output_dir) / name
    path.write_bytes(data)
    return path


if __name__ == "__main__":
    print(generate())
