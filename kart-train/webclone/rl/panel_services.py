"""Start the panel's hub and local worker inside the panel process lifetime."""
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import farm
import worker

LOCAL_FOLDER = farm.HERE / "local-worker"
LOGS = farm.HERE.parents[1] / "logs"


def admin(body):
    request = urllib.request.Request(f"http://127.0.0.1:{farm.PORT}/admin", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=3) as response:
        result = json.load(response)
    if "error" in result:
        raise RuntimeError(result["error"])
    if not isinstance(result.get("lines"), list):
        raise RuntimeError("派活端口返回了无法识别的内容。")
    return result


def spawn(script, args, log_name):
    LOGS.mkdir(parents=True, exist_ok=True)
    options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} \
        if os.name == "nt" else {"start_new_session": True}
    with (LOGS / log_name).open("ab") as output:
        return subprocess.Popen([sys.executable, "-u", "-X", "utf8", str(script), *args], cwd=script.parent,
                                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, **options)


def check_hub_home():
    """Refuse a hub that answers on our port but belongs to another copy of the project."""
    home = admin({"cmd": "workers"}).get("home")
    if not home or Path(home).resolve() != farm.HERE:
        raise RuntimeError(f"端口 {farm.PORT} 被另一份项目的派活程序占用（{home or '旧版本，路径未知'}）。"
                           "请先在那份项目的面板里点“停止后台服务”，或结束它的 farm.py 进程，再重新打开本面板。")


def ensure_hub():
    try:
        check_hub_home()
        return
    except OSError:
        # Do not mistake a different service on the port for a working farm hub.
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", farm.PORT)) == 0:
                raise RuntimeError(f"端口 {farm.PORT} 已被占用，但不是可用的派活程序。")
    child = spawn(farm.HERE / "farm.py", ["serve"], "panel-hub.log")
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError("派活程序启动失败，请查看 logs/panel-hub.log。")
        try:
            check_hub_home()
            return
        except OSError:
            time.sleep(.2)
    raise RuntimeError("派活程序启动超时，请查看 logs/panel-hub.log。")


def local_key(data):
    """Keep the old machine's credentials when migrating from the manual join command."""
    LOCAL_FOLDER.mkdir(parents=True, exist_ok=True)
    destination = LOCAL_FOLDER / "key.txt"
    record = data.get("workers", {}).get(socket.gethostname(), {})
    candidates = [destination, Path.home() / "kart-farm" / "key.txt", farm.HERE / "key.txt"]
    for path in candidates:
        try:
            key = path.read_text("utf-8").strip()
        except OSError:
            continue
        if hashlib.sha256(key.encode()).hexdigest() == record.get("key"):
            if path != destination:
                destination.write_text(key, "utf-8")
            return key
    try:
        with destination.open("x", encoding="utf-8") as output:
            output.write(secrets.token_hex(16))
    except FileExistsError:
        pass
    return destination.read_text("utf-8").strip()


def worker_running(hub_urls):
    # Check the worker's real OS lock, rather than relying on a heartbeat left by a closed window.
    for url in set(hub_urls):
        try:
            handle = worker.instance_lock(url)
        except SystemExit:
            return True
        handle.close()
    return False


def local_worker_running(lan_address):
    return worker_running([f"http://{host}:{farm.PORT}" for host in
                           ("127.0.0.1", "localhost", lan_address(), socket.gethostname())])


def stop_services(lan_address):
    """Drain only this machine; keep the hub alive until final uploads are acknowledged."""
    try:
        admin({"cmd": "stop-services"})
    except RuntimeError as error:
        if "unknown command" in str(error):
            raise RuntimeError("当前派活程序仍是旧进程，需要重启后台服务后才能使用停止按钮。") from error
        raise
    except OSError:
        if local_worker_running(lan_address):
            raise RuntimeError("派活程序无法连接，本机 worker 尚在运行；请先恢复派活程序再停止。")
        return "派活程序和本机 worker 已停止。"
    try:
        deadline = time.monotonic() + 180
        while local_worker_running(lan_address):
            if time.monotonic() >= deadline:
                raise RuntimeError("本机 worker 尚未退出，派活程序保持运行。请查看 logs/panel-local-worker.log 后重试。")
            time.sleep(.5)
        admin({"cmd": "shutdown"})
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", farm.PORT)) != 0:
                    return "派活程序和本机 worker 已停止；排队任务已保留。"
            time.sleep(.2)
        raise RuntimeError("派活程序尚未退出，请查看 logs/panel-hub.log。")
    except Exception:
        try:
            admin({"cmd": "cancel-stop-services"})
        except (OSError, RuntimeError):
            pass
        raise


def ensure_services(data_reader, lan_address):
    """Return only after an actual worker heartbeat; no training is submitted here."""
    ensure_hub()
    hub = f"http://127.0.0.1:{farm.PORT}"
    aliases = [hub, f"http://localhost:{farm.PORT}", f"http://{lan_address()}:{farm.PORT}",
               f"http://{socket.gethostname()}:{farm.PORT}"]
    data = data_reader()
    if worker_running(aliases):
        # An existing worker may have used a legacy tag. Keep its credentials and running jobs untouched.
        record = data.get("workers", {}).get(socket.gethostname())
        if record:
            key = local_key(data) if record.get("key") else ""
            if key and hashlib.sha256(key.encode()).hexdigest() == record["key"]:
                # Mark LAN-connected legacy local workers too, without rotating credentials.
                admin({"cmd": "local-worker", "name": socket.gethostname(), "key": key})
            elif not record.get("approved"):
                admin({"cmd": "approve", "name": socket.gethostname()})
        return "派活程序和本机 worker 已运行，已复用。"
    key = local_key(data)
    admin({"cmd": "local-worker", "name": socket.gethostname(), "key": key})
    started = time.time()
    child = spawn(farm.HERE / "worker.py", [hub, str(LOCAL_FOLDER)], "panel-local-worker.log")
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError("本机 worker 启动失败，请查看 logs/panel-local-worker.log。")
        machine = data_reader().get("workers", {}).get(socket.gethostname(), {})
        if machine.get("approved") and machine.get("seen", 0) >= started:
            return f"派活程序和本机训练电脑 {socket.gethostname()} 已自动启动。"
        time.sleep(.5)
    raise RuntimeError("本机 worker 尚未完成接入，请查看 logs/panel-local-worker.log。")
