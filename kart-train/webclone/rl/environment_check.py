"""面板环境检查：每项独立失败，便于在页面上说明怎么处理。"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
import config


def item(name, status, detail, fix=False):
    return {"name": name, "status": status, "detail": detail, "fix": bool(fix)}


def _command(command, timeout=30):
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return result.returncode, (result.stdout + result.stderr).strip()
    except (OSError, subprocess.SubprocessError) as error:
        return 1, str(error)


def _runtime(root):
    executable = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not executable.exists():
        return item("训练环境", "bad", "没有找到 .venv 的 Python；点击“修复”运行安装。", True)
    script = ("import json,sys\n"
              "try:\n import torch\n\n"
              "except Exception as e:\n print(json.dumps({'error':str(e)})); raise SystemExit(1)\n"
              "cuda=torch.cuda.is_available()\n"
              "print(json.dumps({'python':sys.version.split()[0],'torch':torch.__version__,"
              "'device':'cuda' if cuda else 'cpu','gpu':torch.cuda.get_device_name(0) if cuda else ''}))")
    code, output = _command([executable, "-c", script])
    if code:
        return item("训练环境", "bad", f".venv 里的 Python/Torch 不能运行：{output[-300:]}；点击“修复”。", True)
    try:
        info = json.loads(output.splitlines()[-1])
        device = info.get("device", "cpu")
        gpu = f" · {info.get('gpu')}" if info.get("gpu") else ""
        return item("训练环境", "ok", f"Python {info.get('python', '?')} · Torch {info.get('torch', '?')} · {device}{gpu}")
    except (ValueError, IndexError):
        return item("训练环境", "bad", "Torch 版本读取失败；点击“修复”重新安装训练环境。", True)


def _upstream(root, setup):
    src = root / "webclone" / "KartSim-src"
    try:
        if not setup.upstream_src.present(src):
            return item("游戏前端源码和补丁", "bad", "游戏前端源码未准备好；点击“修复”运行安装。", True)
        for patch in sorted((root / "webclone" / "upstream").glob("*.patch")):
            state = setup.upstream_src.apply_patch(src, patch.read_text("utf-8"), check_only=True)
            if state not in ("done", "applied"):
                return item("游戏前端源码和补丁", "bad", f"补丁 {patch.name} 未正确应用；点击“修复”。", True)
        return item("游戏前端源码和补丁", "ok", f"已核对固定版本 {setup.upstream_src.COMMIT[:7]} 和补丁")
    except Exception as error:
        return item("游戏前端源码和补丁", "bad", f"无法读取：{error}；点击“修复”。", True)


def _placed(root, setup):
    try:
        client = root / "webclone" / "KartSim-src" / "client"
        missing = setup.placed_files(client) if hasattr(setup, "placed_files") else [name for name, source in setup.PLACED.items()
                   if not (client / name).is_file() or (client / name).read_bytes() != source.read_bytes()]
        if missing:
            return item("安装文件", "bad", f"缺少或内容不一致：{'、'.join(missing)}；点击“修复”。", True)
        return item("安装文件", "ok", f"已核对 {len(setup.PLACED)} 个文件（包括 result_r01.ksv）")
    except Exception as error:
        return item("安装文件", "bad", f"无法读取：{error}；点击“修复”。", True)


def _mirror(root, setup):
    try:
        wanted = json.loads(setup.MANIFEST.read_text("utf-8"))["files"]
        packs = setup.SITE / "p3553"
        wrong = [entry for entry in wanted if not (packs / entry["name"]).is_file()
                 or (packs / entry["name"]).stat().st_size != entry["size"]]
        page_ok = setup.page_ok if hasattr(setup, "page_ok") else Path.is_file
        page = [name for name in ("index.html", "__p3553/archive-index", "__p3553/resources") if not page_ok(setup.SITE / name)]
        if wrong or page:
            return item("资源镜像", "bad", f"缺少或大小不对：资源 {len(wrong)}/{len(wanted)}，网页文件 {len(page)}；点击“修复”。", True)
        total = sum(entry["size"] for entry in wanted)
        return item("资源镜像", "ok", f"{len(wanted)} 个资源文件，{total / 1073741824:.1f} GB（按大小核对）")
    except Exception as error:
        return item("资源镜像", "bad", f"无法读取：{error}；点击“修复”。", True)


def _ports(root, ports, listening, hub_reader, service_probe, hub_port=config.FARM_PORT):
    rows = []
    for port in ports:
        try:
            occupied = bool(listening(port))
            if occupied:
                own_home = False
                home = ""
                if port == hub_port:
                    try:
                        home = hub_reader()
                        own_home = bool(home) and Path(home).resolve() == root / "webclone" / "farm"
                    except Exception:
                        pass
                if port == hub_port and own_home:
                    rows.append(item(f"端口 {port}", "ok", "本项目派活程序正在使用"))
                else:
                    identity = service_probe(port) if service_probe else ""
                    if identity:
                        rows.append(item(f"端口 {port}", "ok", identity))
                    else:
                        detail = f"已被另一份项目占用：{home}" if home else "已被占用，无法确认是否为本项目服务；如面板功能异常，请关闭冲突程序。"
                        rows.append(item(f"端口 {port}", "warn", detail))
            else:
                rows.append(item(f"端口 {port}", "ok", "空闲"))
        except Exception as error:
            rows.append(item(f"端口 {port}", "warn", f"无法读取：{error}"))
    return rows


def collect(root, setup, listening, hub_reader, worker_online, disk_usage=None, setup_output="", service_probe=None,
            ports=(config.FARM_PORT, config.WORKER_DASHBOARD_PORT, config.LIVE_PORT)):
    """纯粹按输入依赖收集结果；外部函数可在测试中替换。"""
    rows = [_runtime(root), _upstream(root, setup), _placed(root, setup), _mirror(root, setup)]
    rows.extend(_ports(Path(root).resolve(), ports, listening, hub_reader, service_probe, ports[0]))
    try:
        free = (disk_usage or shutil.disk_usage)(root).free
        gb = free / 1073741824
        rows.append(item("磁盘剩余空间", "bad" if gb < 2 else "warn" if gb < 10 else "ok", f"剩余 {gb:.1f} GB"))
    except Exception as error:
        rows.append(item("磁盘剩余空间", "warn", f"无法读取：{error}"))
    rows.append(item("本机 worker", "ok" if worker_online else "warn", "在线" if worker_online else "不在线；请打开 start.bat 让面板重新接入"))
    return {"items": rows, "setup": setup_output, "updated": time.time()}

