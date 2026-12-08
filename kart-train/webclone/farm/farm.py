"""Train on other computers in the LAN.

This computer runs the hub. Every training computer runs worker.py, which asks the hub for work,
trains with a packed copy of rl/train.py, and sends logs and models back. Training computers only
make outgoing connections; the hub never runs anything a worker sends.

  python farm.py serve                      start the hub (keep it running)
  python farm.py pack [MAP ...]             refresh the training package from the current sources
  python farm.py workers                    who has connected
  python farm.py approve NAME               let that computer take work
  python farm.py forget NAME                drop a computer (it has to be approved again)
  python farm.py retire NAME                disable an idle old entry, keeping its history
  python farm.py profile NAME WORKERS ENVS THREADS
                                            save this computer's training defaults
                                            optionally append INFERENCE_THREADS
  python farm.py slots NAME COUNT           concurrent trainings in one window (1-4)
  python farm.py submit WORKER JOB -- <train.py arguments>
  python farm.py status                     one line per job
  python farm.py log JOB                    the timed races of a job
  python farm.py stop JOB
  python farm.py keep JOB                   put that job's best model into the package as JOB.pt;
                                            a later job continues from it with: --init JOB.pt

On a training computer (PowerShell):  irm http://<this computer>:8865/join | iex
One PowerShell per computer manages its independent trainings; hardware selects default slots.
On a macOS / Linux training computer (terminal):  curl -fsSL http://<this computer>:8865/join.sh | sh
Results arrive in farm/state/runs/<JOB>/ (log.txt, progress.csv, best.pt, last.pt, eval.pt).
"""
import hashlib
import hmac
import io
import json
import os
import re
import shutil
import socket
import sys
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import load_balance

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
import config

PACK = config.FARM_PACK
STATE = config.FARM_STATE
RUNS = config.FARM_RUNS
PORT = config.FARM_PORT
NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
UPLOADS = {"log.txt", "progress.csv", "config.json", "best.pt", "last.pt", "eval.pt", "farthest.pt"}
RECORD_UPLOAD = re.compile(r"^records/[A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:ksv|json)$")
MAX_UPLOAD = 64 << 20
ACTIVE = ("queued", "running", "stopping")
LOOPBACK = ("127.0.0.1", "::1")
# Temporary single-computer mode. Set KART_FARM_LOCAL_ONLY=0 only when the
# distributed worker path is intentionally being brought back.
LOCAL_ONLY = os.environ.get("KART_FARM_LOCAL_ONLY", "1").lower() not in ("0", "false", "no")


def is_local_worker(name, record):
    """Whether this record belongs to the panel host's own worker."""
    return name == socket.gethostname() and bool(
        record.get("local_worker") or record.get("address") in LOOPBACK)


def listen_host():
    return "127.0.0.1" if LOCAL_ONLY else "0.0.0.0"


def resource_info(record):
    """Normalize reported hardware equally for local and remote workers."""
    info = dict(record.get("info", {}))
    for key in ("cpus", "memory_mb"):
        value = info.get(key)
        value = value if type(value) is int and value > 0 else (4 if key == "cpus" else 0)
        info[key] = value
    return info


_TRAIN_HASH = {}


def train_hash():
    """Hash of the packed trainer, cached by mtime and size."""
    path = PACK / "train.py"
    try:
        stat = path.stat()
    except OSError:
        return ""
    key = [stat.st_mtime_ns, stat.st_size]
    if _TRAIN_HASH.get("key") != key:
        _TRAIN_HASH.update(key=key, value=hashlib.sha256(path.read_bytes()).hexdigest()[:16])
    return _TRAIN_HASH["value"]


def load_fingerprint(record):
    """Calibration stays valid while hardware, runtime, worker and trainer are unchanged."""
    runtime = record.get("python_runtime") or {}
    info = resource_info(record)
    return "|".join(str(value) for value in (
        runtime.get("torch", ""), runtime.get("device", ""), runtime.get("gpu", ""),
        info["cpus"], info["memory_mb"], info.get("worker_version", 0), train_hash()))


def automatic_parallel_settings(info, slots=None):
    """Use the same CPU/RAM budget for every computer, divided between its tasks."""
    cpus = info.get("cpus")
    cpus = cpus if type(cpus) is int and cpus > 0 else 4
    memory_mb = info.get("memory_mb")
    memory_mb = memory_mb if type(memory_mb) is int and memory_mb > 0 else 0
    if slots is None:
        slots = max(1, min(4, cpus // 4, memory_mb // 6000))
    else:
        slots = max(1, slots)
    budget = max(1, min(12, cpus * 3 // 4 // slots))
    workers = max(n for n in (1, 2, 3, 4, 6, 8, 12) if n <= budget)
    return slots, {"workers": workers, "envs": max(1, 192 // workers),
                   "torch_threads": 2, "inference_threads": 2}


def capacity(record):
    """Old workers keep their single-job protocol until they reconnect with v3+."""
    if record.get("info", {}).get("worker_version", 0) < 3:
        return 1
    return record.get("slots", automatic_parallel_settings(resource_info(record))[0])


def training_profile(record):
    if record.get("info", {}).get("worker_version", 0) >= 6:
        return automatic_parallel_settings(resource_info(record), record.get("active_tasks", 1))[1]
    if "profile" in record:
        return record["profile"]
    if record.get("info", {}).get("worker_version", 0) >= 3:
        return automatic_parallel_settings(resource_info(record), capacity(record))[1]
    return {}


def learner_threads(record, tasks):
    """GPU learners need few CPU threads. CPU-only PPO updates were measured on
    the 32-thread E5 at 12.4k fps with 16 threads versus about 8-9k with 2."""
    if (record.get("python_runtime") or {}).get("device") != "cpu":
        return 2
    cpus = resource_info(record).get("cpus") or 4
    return max(2, min(16, cpus // 2 // max(1, tasks)))


def replace_profile(args, profile):
    """An explicit machine mode owns queued jobs' resource options at dispatch."""
    flags = {"--" + key.replace("_", "-") for key in profile}
    result, index = [], 0
    while index < len(args):
        arg = args[index]
        if arg.split("=", 1)[0] in flags:
            index += 1 if "=" in arg else 2
        else:
            result.append(arg)
            index += 1
    return result + [arg for key, value in profile.items()
                     for arg in ("--" + key.replace("_", "-"), str(value))]

# HTTP charset handles UTF-8; a BOM survives `irm` and breaks `iex` on the first line.
JOIN = """$dir = Join-Path $env:USERPROFILE 'kart-farmDASH'
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $dir | Out-Null
function Fail($reason) {
  Write-Host "加入训练电脑失败：$reason"
  Write-Host '请手动安装 Python 3.11 和 Node.js 22 或更新的 LTS 版（建议勾选加入 PATH），重新打开 PowerShell 后再运行这条加入命令。'
  Write-Host '需要排查时，请回主机面板点“导出诊断包”；面板打不开可在主机项目目录运行 python webclone/diagnostics.py。'
  return
}
WORKERS_LINE
THREADS_LINE
try {
  $cache = Join-Path $dir '.cache'
  $pythonPathFile = Join-Path $cache 'python-path.txt'
  $nodePathFile = Join-Path $cache 'node-path.txt'
  $node = if (Test-Path $nodePathFile) { (Get-Content $nodePathFile -Raw -Encoding UTF8).Trim() } else { Join-Path $dir '.tools/node/node.exe' }
  $python = if (Test-Path $pythonPathFile) { (Get-Content $pythonPathFile -Raw -Encoding UTF8).Trim() } else { '' }
  $ready = (Test-Path (Join-Path $cache 'setup-ok')) -and (Test-Path $python) -and (Test-Path $node)
  if ($ready) {
    & $python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
    $ready = $LASTEXITCODE -eq 0
    $nodeVersion = & $node --version 2>$null
    $ready = $ready -and $LASTEXITCODE -eq 0 -and "$nodeVersion" -match '^v(\d+)\.' -and [int]$Matches[1] -ge 22
  }
  if (-not $ready) {
    $bootstrapDir = Join-Path $dir 'webclone'
    New-Item -ItemType Directory -Force $bootstrapDir | Out-Null
    Invoke-WebRequest 'http://HUB/bootstrap.ps1' -OutFile (Join-Path $bootstrapDir 'bootstrap.ps1') -UseBasicParsing
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $bootstrapDir 'bootstrap.ps1')
    if ($LASTEXITCODE -ne 0) { throw '自动安装 Python 或 Node.js 失败。' }
    $python = if (Test-Path $pythonPathFile) { (Get-Content $pythonPathFile -Raw -Encoding UTF8).Trim() } else { '' }
    $node = if (Test-Path $nodePathFile) { (Get-Content $nodePathFile -Raw -Encoding UTF8).Trim() } else { $node }
    if (-not (Test-Path $python) -or -not (Test-Path $node)) { throw '安装完成后没有找到 Python 或 Node.js。' }
    New-Item -ItemType Directory -Force $cache | Out-Null
    New-Item -ItemType File -Force (Join-Path $cache 'setup-ok') | Out-Null
  }
  $env:PATH = (Split-Path -Parent $node) + ";$env:PATH"
  Invoke-WebRequest 'http://HUB/worker.py' -OutFile (Join-Path $dir 'worker.py') -UseBasicParsing
  Invoke-WebRequest 'http://HUB/worker_dashboard.py' -OutFile (Join-Path $dir 'worker_dashboard.py') -UseBasicParsing
  & $python (Join-Path $dir 'worker.py') 'http://HUB' $dir TAG
} catch {
  Fail $_.Exception.Message
  return
}
"""
# The same for a macOS / Linux training computer:  curl -fsSL http://<this computer>:8865/join.sh | sh
JOIN_SH = """dir="$HOME/kart-farmDASH"
mkdir -p "$dir"
if ! command -v python3 >/dev/null 2>&1; then
  echo 'python3 not found. Install Python 3.11 from python.org, open a new terminal and run this line again.'
  exit 1
fi
WORKERS_LINE
THREADS_LINE
curl -fsSL 'http://HUB/worker.py' -o "$dir/worker.py" || exit 1
curl -fsSL 'http://HUB/worker_dashboard.py' -o "$dir/worker_dashboard.py" || exit 1
exec python3 "$dir/worker.py" 'http://HUB' "$dir" TAG
"""


def join_script(path, host, query):
    """Render a platform join script from validated query values."""
    tag = query.get("n", [""])[0]
    tag = tag if re.fullmatch(r"[0-9]", tag) else ""
    workers = query.get("workers", [""])[0]
    threads = query.get("threads", [""])[0]
    template, assign = (JOIN, "$env:{} = '{}'") if path == "/join" else (JOIN_SH, "export {}='{}'")
    workers_line = assign.format("KART_FARM_WORKERS", workers) if re.fullmatch(r"[1-9][0-9]?", workers) else ""
    threads_line = assign.format("KART_FARM_TORCH_THREADS", threads) if re.fullmatch(r"[1-9][0-9]?", threads) else ""
    return (template.replace("DASH", f"-{tag}" if tag else "")
            .replace("TAG", tag).replace("HUB", host)
            .replace("WORKERS_LINE", workers_line).replace("THREADS_LINE", threads_line))


class Hub:
    def __init__(self):
        STATE.mkdir(exist_ok=True)
        self.lock = threading.Lock()
        self.path = STATE / "hub.json"
        self.data = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {"workers": {}, "jobs": {}}
        self.packed = (None, "", b"")
        self.stopping = False

    def save(self):
        # On Windows a reader (the panel, diagnostics, a backup tool) can hold
        # hub.json open for a few milliseconds. MoveFileEx then fails with
        # PermissionError even though our in-process lock serializes writers,
        # so retry briefly.
        payload = json.dumps(self.data, indent=1, ensure_ascii=False)
        tmp = self.path.with_name(f"hub.{os.getpid()}.{threading.get_ident()}.tmp")
        for attempt in range(50):
            try:
                tmp.write_text(payload, "utf-8")
                os.replace(tmp, self.path)
                return
            except PermissionError:
                if attempt == 49:
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    raise
                time.sleep(0.02)

    def package(self):
        """(version, zip bytes) of farm/pack, rebuilt when a file changes."""
        files = sorted(p for p in PACK.iterdir() if p.is_file()) if PACK.exists() else []
        stamp = [(p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in files]
        if stamp != self.packed[0]:
            buffer, digest = io.BytesIO(), hashlib.sha256()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                for p in files:
                    content = p.read_bytes()
                    digest.update(p.name.encode() + b"\0" + content)
                    archive.writestr(p.name, content)
            self.packed = (stamp, digest.hexdigest()[:16] if files else "", buffer.getvalue())
        return self.packed[1], self.packed[2]

    def worker(self, name, key):
        """The approved worker record for these credentials, else None."""
        record = self.data["workers"].get(name or "")
        if not record or not record["approved"] or record.get("retired"):
            return None
        return record if hmac.compare_digest(record["key"], hashlib.sha256((key or "").encode()).hexdigest()) else None

    def hello(self, name, key, info, address):
        if not NAME.match(name or "") or not key:
            return 400, {"error": "bad name"}
        if LOCAL_ONLY and (address not in LOOPBACK or name != socket.gethostname()):
            return 403, {"error": "external training computers are disabled"}
        digest = hashlib.sha256(key.encode()).hexdigest()
        record = self.data["workers"].get(name)
        if LOCAL_ONLY and (record is None or not record.get("local_worker")):
            return 403, {"error": "only the local worker may connect"}
        if record is None:
            record = self.data["workers"][name] = {"key": digest, "approved": False, "joined": time.time()}
            print(f"new computer {name} ({address}) is waiting for approval", flush=True)
        elif not hmac.compare_digest(record["key"], digest):
            return 403, {"error": "this name is taken by another computer; ask the hub to forget it"}
        if record.get("retired"):
            return 403, {"error": "this entry is retired; connect using the computer's main entry"}
        record.update(info=info, address=address, seen=time.time())
        self.save()
        return 200, {"approved": record["approved"], "protocol": 4}

    def poll(self, name, body):
        record = self.data["workers"][name]
        record["seen"] = time.time()
        jobs = self.data["jobs"]
        multiple = isinstance(body.get("jobs"), list)
        finished = body.get("finished") or []
        if isinstance(finished, dict):
            finished = [finished]
        for result in finished:
            job = jobs.get(result.get("job"), {})
            if job.get("worker") == name and job["status"] in ("running", "stopping"):
                job.update(status="stopped" if job["status"] == "stopping" else "done" if result.get("exit") == 0 else "failed",
                           exit=result.get("exit"), ended=time.time())
                if result.get("error"):
                    job["error"] = str(result["error"])[:400]
                else:
                    job.pop("error", None)
        mine = {job_name: job for job_name, job in jobs.items() if job["worker"] == name and job["status"] in ACTIVE}
        running = set(body["jobs"]) if multiple else {body["job"]} if body.get("job") else set()
        for job_name, job in mine.items():
            if job["status"] != "queued" and job_name not in running:
                # The worker process changed while the job was active, so its
                # trainer was killed rather than failing on its own.
                job.update(status="killed", exit="worker restarted", ended=time.time(),
                           error="任务进程被强制终止（本机 worker 重启）；已保存的模型仍可继续训练。")
        active = {n for n in running if n in mine and mine[n]["status"] in ("running", "stopping")}
        for job_name in active:
            mine[job_name]["report"] = time.time()
        stop = [n for n in active if mine[n]["status"] == "stopping"]
        count = capacity(record) if multiple else 1
        # Clear persisted wait messages from the former local-only reserve policy.
        record.pop("resource_wait", None)
        python_wait = body.get("python_wait")
        if isinstance(python_wait, str) and python_wait:
            record["resource_wait"] = python_wait[:2000]
        if body.get("python_state") in ("unknown", "preparing", "ready", "failed"):
            record["python_setup_state"] = body["python_state"]
        setup_request = record.get("python_setup_request", 0)
        ack = body.get("python_request", 0)
        ack = ack if type(ack) is int else 0
        record["python_setup_ack"] = min(setup_request, max(0, ack))
        python_pending = setup_request > record["python_setup_ack"]
        if python_pending:
            record["resource_wait"] = "已收到环境安装请求，等待当前训练结束后准备。" if active else "已发送训练环境安装请求，等待 worker 响应。"
        runtime = body.get("python_runtime")
        if isinstance(runtime, dict) and runtime:
            record["python_runtime"] = {key: str(runtime.get(key, ""))[:500]
                                        for key in ("python", "torch", "device", "gpu")}
        start_count = max(0, count - len(active))
        queued = sorted((job["submitted"], job_name) for job_name, job in mine.items() if job["status"] == "queued")
        starting = queued[:0 if body.get("draining") or python_wait or python_pending or self.stopping else start_count]
        managed = [n for n in sorted(active) if mine[n]["status"] != "stopping"
                   and "--auto-load" in mine[n]["args"]]
        managed += [n for _, n in starting if load_balance.supported(mine[n]["args"])]
        profiles = {}
        if record.get("info", {}).get("worker_version", 0) >= 6:
            record["active_tasks"] = len(managed)
            reports = body.get("load_reports")
            reports = reports if isinstance(reports, dict) else {}
            info = resource_info(record)
            total_tasks = len(active) + len(starting)
            if managed and total_tasks > len(managed):
                # Fixed-topology or pre-upgrade jobs also consume machine CPU.
                info["cpus"] = max(1, info["cpus"] * len(managed) // total_tasks)
            record["load_balance"], request = load_balance.balance(
                record.get("load_balance"), managed, info, reports,
                time.time(), body.get("available_memory_mb"), load_fingerprint(record))
            if request:
                profiles = {n: request for n in managed}
        assigned = []
        for _, job_name in starting:
            if job_name in profiles:
                jobs[job_name]["args"] = replace_profile(jobs[job_name]["args"], {
                    "workers": profiles[job_name]["workers"], "envs": profiles[job_name]["envs"],
                    "torch_threads": learner_threads(record, len(managed)), "inference_threads": 2})
                if "--auto-load" not in jobs[job_name]["args"]:
                    jobs[job_name]["args"].append("--auto-load")
            elif record.get("info", {}).get("worker_version", 0) < 6 and record.get("mode") in ("full", "parallel"):
                jobs[job_name]["args"] = replace_profile(jobs[job_name]["args"], training_profile(record))
            jobs[job_name].update(status="running", started=time.time(), report=time.time())
            assigned.append({"name": job_name, "args": jobs[job_name]["args"], "reserve_percent": 0})
        reply = ({"package": self.package()[0], "jobs": assigned, "stop": stop, "slots": count,
                  "resource_wait": record.get("resource_wait", ""), "load_profiles": profiles}
                 if multiple else {"package": self.package()[0], "job": assigned[0] if assigned else None, "stop": bool(stop)})
        if self.stopping and name == socket.gethostname():
            reply["shutdown"] = True
        if python_pending and multiple:
            reply["prepare_python"] = setup_request
        self.save()
        return reply

    def admin(self, body):
        workers, jobs, command = self.data["workers"], self.data["jobs"], body.get("cmd")
        now = time.time()
        if command == "stop-services":
            local = socket.gethostname()
            remote = [j for j in jobs.values() if j["worker"] != local and j["status"] in ("running", "stopping")]
            if remote:
                return {"error": f"其他电脑还有 {len(remote)} 个任务运行中，请等它们结束后再停止后台服务。"}
            record = workers.get(local, {})
            if now - record.get("seen", 0) < 120 and record.get("info", {}).get("worker_version", 0) < 5:
                return {"error": "本机 worker 需要重启升级后，才能从面板安全停止。"}
            self.stopping = True
            for job in jobs.values():
                if job["worker"] == local and job["status"] == "running":
                    job["status"] = "stopping"
            self.save()
            return {"lines": ["正在停止本机 worker，保存并回传训练结果…"]}
        if command == "cancel-stop-services":
            self.stopping = False
            return {"lines": ["已恢复派活程序；已停止的任务不会自动重跑。"]}
        if command == "shutdown":
            if not self.stopping or any(j["status"] in ("running", "stopping") for j in jobs.values()):
                return {"error": "仍有任务未结束，派活程序保持运行。"}
            self.save()
            return {"lines": ["派活程序已停止。"], "shutdown": True}
        if command == "local-worker":
            # /admin is loopback-only. Only the panel host's own identity may be enrolled automatically.
            name, key = body.get("name"), body.get("key")
            if name != socket.gethostname() or not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
                return {"error": "invalid local worker identity"}
            digest = hashlib.sha256(key.encode()).hexdigest()
            record = workers.get(name)
            if record and not hmac.compare_digest(record["key"], digest) and now - record.get("seen", 0) < 120:
                return {"error": "本机还有使用其他凭据的 worker 在线，请先关闭旧 worker 再重新打开面板。"}
            if record is None:
                record = workers[name] = {"joined": now}
            record.update(key=digest, approved=True, retired=False, local_worker=True)
            self.save()
            return {"lines": [f"本机训练电脑已准备：{name}"]}
        if command == "workers":
            return {"home": str(HERE),
                    "lines": [f"{name}: {'retired' if w.get('retired') else 'approved' if w['approved'] else 'WAITING FOR APPROVAL'}, {w.get('address')}, "
                              f"seen {now - w.get('seen', 0):.0f} s ago, {json.dumps(w.get('info', {}), ensure_ascii=False)}, "
                              f"automatic load balance, slots={capacity(w)} (configured {w.get('slots', 'auto')}), profile={json.dumps(training_profile(w))}"
                              for name, w in workers.items()] or ["no computer has connected yet"]}
        if command == "prepare-python":
            record = workers.get(body.get("name"))
            if not record or not record.get("approved") or record.get("retired"):
                return {"error": "请先批准这台训练电脑。"}
            if LOCAL_ONLY and not is_local_worker(body.get("name"), record):
                return {"error": "外部训练电脑已停用，只能准备本机 worker。"}
            if now - record.get("seen", 0) >= 120:
                return {"error": "训练电脑已离线，无法发送安装请求。"}
            if record.get("info", {}).get("worker_version", 0) < 7:
                return {"error": "旧版 worker 不支持面板安装环境，请在训练结束后退出并重新执行加入命令一次。"}
            if self.stopping:
                return {"error": "后台服务正在停止，暂时不能安装训练环境。"}
            pending = record.get("python_setup_request", 0) > record.get("python_setup_ack", 0)
            if pending or record.get("python_setup_state") == "preparing":
                return {"lines": ["这台电脑已有环境准备请求，请等待完成。"]}
            record["python_setup_request"] = record.get("python_setup_request", 0) + 1
            record["resource_wait"] = "已发送训练环境安装请求；如有训练任务，将等待其结束。"
            self.save()
            return {"lines": [f"已向 {body['name']} 发送环境安装/检查请求；当前训练会继续，结束后自动准备。"]}
        if command in ("approve", "forget", "retire", "profile", "slots", "mode"):
            if body.get("name") not in workers:
                return {"error": f"unknown computer {body.get('name')}"}
            record = workers[body["name"]]
            if command == "approve":
                if LOCAL_ONLY and not is_local_worker(body["name"], record):
                    return {"error": "外部训练电脑已停用，只能批准本机 worker。"}
                record.update(approved=True, retired=False)
            elif command == "forget":
                del workers[body["name"]]
            elif command == "retire":
                if any(j["worker"] == body["name"] and j["status"] in ACTIVE for j in jobs.values()):
                    return {"error": "this computer still has active jobs; wait for them to finish first"}
                record.update(approved=False, retired=True)
            elif command == "mode":
                if body.get("mode") not in ("full", "parallel"):
                    return {"error": "mode must be full or parallel"}
                # Legacy CLI requests no longer create a single-task mode.
                record["mode"] = "parallel"
            elif command == "slots":
                if type(body.get("slots")) is not int or not 1 <= body["slots"] <= 4:
                    return {"error": "slots must be an integer from 1 to 4"}
                record["slots"] = body["slots"]
            else:
                profile = body.get("profile", {})
                if (not isinstance(profile, dict) or not {"workers", "envs", "torch_threads"} <= set(profile)
                        or set(profile) - {"workers", "envs", "torch_threads", "inference_threads"}
                        or any(type(v) is not int or not 1 <= v <= 256 for v in profile.values())):
                    return {"error": "profile needs workers, envs and torch_threads; optional inference_threads (integers from 1 to 256)"}
                record["profile"] = profile
            self.save()
            return {"lines": [f"{command}: {body['name']}"]}
        if command == "submit":
            if self.stopping:
                return {"error": "后台服务正在停止，暂时不能派发新任务。"}
            worker, job = body.get("worker"), body.get("job")
            if worker not in workers or not workers[worker]["approved"] or workers[worker].get("retired"):
                return {"error": f"{worker} is not an approved computer"}
            if LOCAL_ONLY and not is_local_worker(worker, workers[worker]):
                return {"error": "外部训练电脑已停用，只能向本机 worker 派活。"}
            if not NAME.match(job or "") or job in jobs:
                return {"error": f"job name {job} is invalid or already used"}
            args = [str(a) for a in body.get("args", [])]
            # Explicit job options (including benchmarks) override the machine defaults.
            for key, value in training_profile(workers[worker]).items():
                flag = "--" + key.replace("_", "-")
                if not any(arg == flag or arg.startswith(flag + "=") for arg in args):
                    args += [flag, str(value)]
            jobs[job] = {"worker": worker, "args": args, "status": "queued", "submitted": now}
            self.save()
            return {"lines": [f"queued {job} on {worker}"]}
        if command == "stop":
            job = jobs.get(body.get("job"))
            if not job or job["status"] not in ACTIVE:
                return {"error": f"{body.get('job')} is not an active job"}
            job["status"] = "stopped" if job["status"] == "queued" else "stopping"
            self.save()
            return {"lines": [f"{body['job']}: {job['status']}"]}
        if command == "status":
            lines = []
            for name, job in jobs.items():
                log = RUNS / name / "log.txt"
                text = log.read_text("utf-8", "replace").splitlines() if log.exists() else []
                races = [line for line in text if line.startswith("RACE")]
                age = f"reported {now - job['report']:.0f} s ago" if job.get("report") and job["status"] in ACTIVE else f"exit={job.get('exit')}"
                lines.append(f"{name} on {job['worker']}: {job['status']}, {age}\n    {races[-1] if races else '(no timed race yet)'}"
                             f"\n    {text[-1][:150] if text else '(no log yet)'}")
            return {"lines": lines or ["no jobs"]}
        return {"error": f"unknown command {command}"}


class Handler(BaseHTTPRequestHandler):
    hub: Hub

    def log_message(self, *args):
        pass

    def reply(self, code, payload, kind="application/json"):
        data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_UPLOAD:
            raise ValueError("too large")
        return self.rfile.read(length)

    def credentials(self):
        return self.headers.get("X-Worker"), self.headers.get("X-Key")

    def do_GET(self):
        url, hub = urlparse(self.path), self.hub
        if url.path in ("/join", "/join.sh"):
            if LOCAL_ONLY:
                return self.reply(404, {"error": "external training computers are disabled"})
            query = parse_qs(url.query)
            script = join_script(url.path, self.headers.get("Host", ""), query)
            data = script.encode("utf-8")
            return self.reply(200, data, "text/plain; charset=utf-8")
        if url.path == "/bootstrap.ps1":
            if LOCAL_ONLY:
                return self.reply(404, {"error": "external training computers are disabled"})
            return self.reply(200, (HERE.parent / "bootstrap.ps1").read_bytes(), "text/plain; charset=utf-8")
        if url.path == "/worker.py":
            return self.reply(200, (HERE / "worker.py").read_bytes(), "text/plain; charset=utf-8")
        if url.path == "/worker_dashboard.py":
            return self.reply(200, (HERE / "worker_dashboard.py").read_bytes(), "text/plain; charset=utf-8")
        if url.path == "/diagnostics.py":
            return self.reply(200, (HERE.parent / "diagnostics.py").read_bytes(), "text/plain; charset=utf-8")
        if url.path == "/package":
            with hub.lock:
                allowed, data = hub.worker(*self.credentials()), hub.package()[1]
            return self.reply(200, data, "application/zip") if allowed else self.reply(403, {"error": "not approved"})
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        url, hub = urlparse(self.path), self.hub
        try:
            raw = self.body()
        except ValueError:
            return self.reply(413, {"error": "too large"})
        name, key = self.credentials()
        if url.path == "/admin":
            if (self.client_address[0] not in ("127.0.0.1", "::1") or self.headers.get("Origin")
                    or "application/json" not in self.headers.get("Content-Type", "")):
                return self.reply(403, {"error": "only from the hub computer"})
            with hub.lock:
                result = hub.admin(json.loads(raw or b"{}"))
            self.reply(200, result)
            if result.get("shutdown"):
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if url.path == "/hello":
            with hub.lock:
                code, payload = hub.hello(name, key, json.loads(raw or b"{}"), self.client_address[0])
            return self.reply(code, payload)
        with hub.lock:
            if not hub.worker(name, key):
                return self.reply(403, {"error": "not approved"})
            if url.path == "/poll":
                return self.reply(200, hub.poll(name, json.loads(raw or b"{}")))
            if url.path == "/upload":
                query = parse_qs(url.query)
                job, file = query.get("job", [""])[0], query.get("file", [""])[0]
                if hub.data["jobs"].get(job, {}).get("worker") != name \
                        or (file not in UPLOADS and not RECORD_UPLOAD.fullmatch(file)):
                    return self.reply(403, {"error": "not your job or not an expected file"})
                folder = RUNS / job
                folder.mkdir(parents=True, exist_ok=True)
                tmp = folder / (file + ".part")
                tmp.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(raw)
                tmp.replace(folder / file)
                return self.reply(200, {"ok": True})
        self.reply(404, {"error": "not found"})


# Python modules the packed trainer imports next to train.py.
PACK_PYTHON = ("action_space.py", "race_options.py", "kart_build.py", "farm_benchmark.py", "virtual_walls.py",
               "native_engine.py")


def pack(maps):
    """Copy what a training computer needs into farm/pack (the env server is bundled by rl/train.py)."""
    sys.path.insert(0, str(HERE.parent / "rl"))
    import train
    PACK.mkdir(exist_ok=True)
    # Maps packed earlier stay in the package, and their files are refreshed with the rest.
    maps = sorted({*maps, *(p.name[:-len("-track.1s")] for p in PACK.glob("*-track.1s"))})
    names = ["env-server.mjs", "practiceV1-param.xml", "kart-profiles.json"]
    if (train.CLIENT / "result_r01.ksv").is_file():
        names.append("result_r01.ksv")
    for map_id in maps:
        base_id = train.virtual_walls.base_track(map_id)
        names += [train.prepare(map_id)[0], f"{base_id}-track.json"]
    for name in names:
        shutil.copyfile(train.CLIENT / name, PACK / name)
    for name in PACK_PYTHON:
        shutil.copyfile(HERE.parent / "rl" / name, PACK / name)
    # The C++ env server and its scene dumper, when this computer has them (rl/native_engine.py). A pack
    # without them trains with the JS engine whatever a job asks for.
    try:
        train.native_engine.pack(train.CLIENT, PACK, (train.CLIENT / "env-server.mjs").stat().st_mtime)
    except OSError as error:
        print(f"WARNING the native engine was not packed: {error}", flush=True)
    # Virtual maps are data, not code: one small JSON per wall set.  The pack
    # is flat because workers reject archives that contain directories, so the
    # wall files sit next to train.py under their map ID.
    walls = HERE.parent / "rl" / "virtual-walls"
    stale = PACK / "virtual-walls"
    if stale.is_dir():
        shutil.rmtree(stale)
    for path in (walls.glob("*.json") if walls.is_dir() else ()):
        shutil.copyfile(path, PACK / path.name)
    shutil.copyfile(HERE.parent / "rl" / "sim-relay.mjs", PACK / "sim-relay.mjs")
    # Publish the importing trainer after its helper; an already-running hub may serve the package meanwhile.
    shutil.copyfile(HERE.parent / "rl" / "train.py", PACK / "train.py")
    print(f"RESULT packed {', '.join(sorted(p.name for p in PACK.iterdir()))}")


def ask(body):
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}/admin", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            answer = json.loads(response.read())
    except OSError as error:
        raise SystemExit(f"the hub is not running on this computer (python farm.py serve): {error}")
    if "error" in answer:
        raise SystemExit("ERROR " + answer["error"])
    print("\n".join(answer["lines"]))


def main():
    args = sys.argv[1:]
    command = args[0] if args else ""
    if command == "serve":
        Handler.hub = Hub()
        server = ThreadingHTTPServer((listen_host(), PORT), Handler)
        print(f"hub listening on port {PORT}; state in {STATE}", flush=True)
        server.serve_forever()
        server.server_close()
    elif command == "pack":
        pack(args[1:] or ["village_R01"])
    elif command in ("workers", "status"):
        ask({"cmd": command})
    elif command in ("approve", "forget", "retire") and len(args) == 2:
        ask({"cmd": command, "name": args[1]})
    elif command == "mode" and len(args) == 3:
        ask({"cmd": command, "name": args[1], "mode": args[2]})
    elif command == "profile" and len(args) in (5, 6):
        try:
            profile = dict(zip(("workers", "envs", "torch_threads", "inference_threads"), map(int, args[2:])))
        except ValueError:
            raise SystemExit("workers, envs and threads must be integers")
        ask({"cmd": command, "name": args[1], "profile": profile})
    elif command == "slots" and len(args) == 3:
        try:
            count = int(args[2])
        except ValueError:
            raise SystemExit("slots must be an integer")
        ask({"cmd": command, "name": args[1], "slots": count})
    elif command == "stop" and len(args) == 2:
        ask({"cmd": "stop", "job": args[1]})
    elif command == "submit" and len(args) >= 3:
        ask({"cmd": "submit", "worker": args[1], "job": args[2], "args": [a for a in args[3:] if a != "--"]})
    elif command == "keep" and len(args) == 2:
        shutil.copyfile(RUNS / args[1] / "best.pt", PACK / f"{args[1]}.pt")
        print(f"RESULT {args[1]}.pt is in the training package; continue from it with: --init {args[1]}.pt")
    elif command == "log" and len(args) == 2:
        log = RUNS / args[1] / "log.txt"
        lines = log.read_text("utf-8", "replace").splitlines() if log.exists() else []
        print("\n".join([line for line in lines if line.startswith(("RACE", "RESULT", "map="))] + lines[-1:]) or "no log yet")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
