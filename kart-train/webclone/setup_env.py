"""Prepare a computer for the web line (offline web version, training panel, training, AI page). Windows / macOS / Linux.

  python setup_env.py            check everything and do the steps that are missing
  python setup_env.py --check    only report, change nothing
  python setup_env.py --venv     always put the Python packages into <project>/.venv
  python setup_env.py --no-venv  always put them into the Python that runs this

What it prepares:
  1. a validated CPU or CUDA runtime in <project>/.venv, using the same installer as remote workers.
     The launchers and local training worker reuse it.
  2. the game client sources this project builds on, in webclone/KartSim-src, plus the changes kept in
     upstream/*.patch. Inside a KartSim checkout (this project is its kart-train folder) they are a build copy of
     that checkout's own client folder, refreshed whenever client/ changes, so the trainer and the game run one
     physics. The stand-alone package downloads the client folder of the public repository at the commit it was
     developed against, as an archive from GitHub or a GitHub proxy (no git needed), checked against that commit.
  3. the npm packages of KartSim-src/client
  4. the two files the bundles expect next to the client sources
  5. the resource mirror webclone/site (4.5 GB): the web page files from kartweb.app, then the packs from kartweb.app,
     GitHub LFS or a GitHub proxy, fastest first, each checked against its sha256. Interrupted downloads resume.
Then it bundles the training environment and unpacks one track, which exercises all of the above.
Running it again is harmless: finished steps are skipped.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = HERE / "KartSim-src"
CLIENT = SRC / "client"
CACHE = ROOT / ".cache"
SITE = HERE / "site"
VENV = ROOT / ".venv"
MANIFEST = HERE / "probe2" / "___p3553_resources.json"
# nothing copies these next to the client sources by itself; the bundles are made and run there
PLACED = {"esbuild-bench.mjs": HERE / "bench" / "esbuild-bench.mjs", "practiceV1-param.xml": HERE / "evidence" / "practiceV1-param.xml",
          # kart/character look of exported ghosts (train.py --ksv-look default)
          "result_r01.ksv": HERE / "evidence" / "result_r01.ksv"}
CHECK_ONLY = "--check" in sys.argv
PROBLEMS = []
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "farm"))
import mirror as mirror_tool
import worker as runtime
import upstream_src


def say(mark, text):
    print(f"[{mark}] {text}", flush=True)


def problem(text):
    PROBLEMS.append(text)
    say("缺", text)


def quiet(command, cwd=None):
    """Runs a command without showing it: (exit code, what it printed)."""
    try:
        done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              shell=isinstance(command, str), env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"})
    except OSError as error:
        return 1, str(error)
    return done.returncode, (done.stdout + done.stderr).strip()


def shown(command, cwd=None):
    """Runs a long command with its own output on the screen. True when it worked."""
    say("做", command if isinstance(command, str) else " ".join(str(part) for part in command))
    # the pointer files of the 4.5 GB resource packs are enough here: git-lfs must not download the packs themselves
    return subprocess.run(command, cwd=cwd, shell=isinstance(command, str), env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"}).returncode == 0


def tools():
    if sys.version_info < (3, 10):
        problem(f"Python 太旧（{sys.version.split()[0]}）：请装 Python 3.11（python.org）。")
    else:
        say("好", f"Python {sys.version.split()[0]}")
    hints = {"node": "Node.js：到 nodejs.org 下载 LTS 版安装（22 或更新），装完重新开一个窗口。",
             "npm": "npm：随 Node.js 一起安装。"}
    for name, hint in hints.items():
        if not shutil.which(name):
            problem(f"没找到 {hint}")
            continue
        code, out = quiet(f"{name} --version")
        say("好", f"{name} {out.splitlines()[0] if code == 0 and out else ''}")
        if name == "node" and code == 0 and out.lstrip("v").split(".")[0].isdigit() and int(out.lstrip("v").split(".")[0]) < 22:
            problem(f"Node.js 太旧（{out}）：请装 22 或更新的 LTS 版。")
    return all(shutil.which(name) for name in hints)


def packages():
    """Prepare the runtime the shipped launchers use, with real device validation."""
    venv_python = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    in_place = "--no-venv" in sys.argv and "--venv" not in sys.argv
    target = Path(sys.executable) if in_place else venv_python
    if CHECK_ONLY:
        info = runtime.probe_python(target) if target.exists() else None
        if not info or (runtime.cuda_supported() and info["device"] != "cuda"):
            return problem("训练环境尚未通过设备校验，请运行 setup 自动安装/修复。")
    else:
        try:
            info = runtime.prepare_python(ROOT, in_place=in_place, reuse_current=False)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            return problem(f"训练环境安装失败：{error}；处理后重新运行 setup 即可。")
    say("好", f"训练环境：{info['device']} · Torch {info['torch']} · {info.get('gpu') or 'CPU'}（{info['python']}）")
    return Path(info["python"])


def upstream():
    """webclone/KartSim-src with upstream/*.patch applied: a build copy of the surrounding KartSim checkout's client
    folder, or (stand-alone package) the commit this project was developed against."""
    source = upstream_src.repository(ROOT)
    if source is not None:
        if not upstream_repository(source):
            return False
    elif not upstream_pinned():
        return False
    for patch in sorted((HERE / "upstream").glob("*.patch")):
        state = upstream_src.apply_patch(SRC, patch.read_text("utf-8"), check_only=CHECK_ONLY)
        if state == "applied":
            say("好", f"改动 {patch.name} 已经打上")
        elif state == "missing":
            problem(f"改动 {patch.name} 还没打上。")
        elif state == "done":
            say("好", f"改动 {patch.name} 已打上")
        elif source is not None:
            return problem(f"改动 {patch.name} 打不上：同仓库 client/ 里对应的代码变了，需要把 webclone/upstream/{patch.name} 改到能套在现在的 client/ 上。")
        else:
            return problem(f"改动 {patch.name} 打不上：KartSim-src/client 里对应的代码被改过。删掉 webclone/KartSim-src 再运行一次即可重新下载。")
    return True


def upstream_repository(source):
    """KartSim-src/client as an up-to-date build copy of the checkout's own client folder."""
    if upstream_src.present(SRC, source):
        return say("好", "游戏前端源码：同仓库 client/（构建副本 webclone/KartSim-src 是最新的）") or True
    if CHECK_ONLY:
        return problem("同仓库 client/ 的源码有变化，训练用的构建副本 webclone/KartSim-src 还没同步。")
    modules = None
    if CLIENT.is_dir() and not (SRC / upstream_src.SYNCED).is_file():
        # A copy that did not come from this checkout (the stand-alone package's download, say): keep it aside
        # rather than mixing files. Its npm packages move over when both want exactly the same ones.
        aside = SRC / f"client.old-{int(time.time())}"
        CLIENT.rename(aside)
        say("做", f"KartSim-src/client 不是从同仓库 client/ 同步来的，已改名为 {aside.name}")
        lock = aside / "package-lock.json"
        if (aside / "node_modules").is_dir() and lock.is_file() and lock.read_bytes() == (source / "package-lock.json").read_bytes():
            modules = aside / "node_modules"
    try:
        mark, written, removed = upstream_src.sync(source, SRC)
    except OSError as error:
        return problem(f"从同仓库 client/ 同步游戏前端源码没成功（{error}）。")
    if modules is not None and not (CLIENT / "node_modules").exists():
        modules.rename(CLIENT / "node_modules")
    say("好", f"游戏前端源码：已从同仓库 client/ 同步到 webclone/KartSim-src（{written} 个文件有变化，{removed} 个已删除，版本 {mark[:7]}）")
    return True


def upstream_pinned():
    """KartSim-src/client at the commit the stand-alone package was developed against."""
    commit = upstream_src.COMMIT[:7]
    if not upstream_src.present(SRC):
        if (SRC / ".git" / "HEAD").is_file() and CLIENT.is_dir():
            return problem(f"webclone/KartSim-src 是一份别的版本的 git 仓库（应为 {commit}），没有动它。")
        if CHECK_ONLY:
            return problem("游戏前端源码 webclone/KartSim-src 还没下载。")
        if CLIENT.is_dir():  # a copy of unknown version: keep it aside rather than mixing files
            aside = SRC / f"client.old-{int(time.time())}"
            CLIENT.rename(aside)
            say("做", f"KartSim-src/client 版本不明，已改名为 {aside.name}")
        try:
            upstream_src.fetch(SRC, CACHE, say=lambda text: say("做", text))
        except OSError as error:
            return problem(f"游戏前端源码没下载成（{error}）。网络好了再运行一次即可，下载到一半的会接着下。")
    say("好", f"游戏前端源码 KartSim-src @ {commit}（已核对内容）")
    return True


def npm_packages():
    if (CLIENT / "node_modules" / "esbuild" / "package.json").exists() and (CLIENT / "node_modules" / "vite" / "package.json").exists():
        return say("好", "npm 包已装（KartSim-src/client/node_modules）") or True
    if CHECK_ONLY:
        return problem("npm 包还没装（KartSim-src/client）。")
    if not (shown("npm ci", CLIENT) or shown("npm install", CLIENT)) or not (CLIENT / "node_modules" / "esbuild" / "package.json").exists():
        return problem("npm 包没装成，看上面 npm 的报错（多半是网络）。")
    say("好", "npm 包已装")
    return True


def placed():
    for name in placed_files(CLIENT):
        if CHECK_ONLY:
            return problem(f"KartSim-src/client 里还没有 {name}。")
        shutil.copyfile(PLACED[name], CLIENT / name)
    say("好", "打包脚本、练习车参数和回放外观模板已放进 KartSim-src/client")
    return True


def placed_files(client=CLIENT):
    """Names in PLACED that are missing or differ from their packaged source."""
    return [name for name, source in PLACED.items()
            if not (client / name).is_file() or (client / name).read_bytes() != source.read_bytes()]


def page_ok(path):
    """The page index files setup depends on; a truncated download must not count as present."""
    try:
        if not path.is_file() or path.stat().st_size == 0:
            return False
        if path.name == "archive-index":
            zlib.decompress(path.read_bytes())
        elif path.name == "resources" and path.parent.name == "__p3553":
            json.loads(path.read_text("utf-8"))
        elif path.name == "index.html":
            return mirror_tool.is_game_page(path)  # not the official site, which is at the root of kartweb.app
    except (OSError, ValueError, zlib.error):
        return False
    return True


def mirror():
    wanted = json.loads(MANIFEST.read_text("utf-8"))["files"]
    packs = SITE / "p3553"

    def missing():
        wrong = [f["name"] for f in wanted if not (packs / f["name"]).is_file() or (packs / f["name"]).stat().st_size != f["size"]]
        page = [name for name in ("index.html", "__p3553/archive-index", "__p3553/resources") if not page_ok(SITE / name)]
        return wrong, page

    def missing_assets():
        """Page assets discovered by mirror.py, which setup must not silently skip."""
        state = HERE / "state.json"
        if not state.is_file():
            return []
        try:
            refs = json.loads(state.read_text("utf-8")).get("refs", [])
        except (OSError, ValueError):
            return []
        return [ref for ref in refs if not mirror_tool.ok(ref) or mirror_tool.is_html_error(ref)]

    wrong, page = missing()
    assets = missing_assets()
    if (wrong or page or assets) and not CHECK_ONLY:
        size = sum(f["size"] for f in wanted if f["name"] in set(wrong)) / 1073741824
        say("做", f"下载游戏资源：网页文件{'' if page else '（已有）'}"
                  f"{f'、页面资源 {len(assets)} 个' if assets else ''}，资源包 {len(wrong)} 个约 {size:.1f} GB。"
                  "可以随时关掉窗口，再运行一次会接着下。")
        if page or assets:
            shown([sys.executable, str(HERE / "mirror.py"), "sync"], HERE)
            shown([sys.executable, str(HERE / "mirror.py"), "binaries"], HERE)
        if wrong:
            shown([sys.executable, str(HERE / "fetch_packs.py")], HERE)
        wrong, page = missing()
        assets = missing_assets()
    if not wrong and not page and not assets:
        say("好", f"资源镜像 webclone/site：{len(wanted)} 个资源包都在，大小都对（本工具下载的已逐个校验内容；从别处复制来的，要逐个校验请运行 python webclone/verify.py）")
        return True
    problem(f"资源镜像 webclone/site 不完整：缺 {len(wrong)}/{len(wanted)} 个资源包"
            + (f"，缺网页文件 {'、'.join(page)}" if page else "")
            + (f"，缺页面资源 {len(assets)} 个" if assets else "") + "。"
            + ("运行 setup 会自动下载。" if CHECK_ONLY else "多半是网络断了：再运行一次 setup，已下好的会跳过，下到一半的会接着下。"))


def exercise(python):
    """Bundles the training environment and unpacks one track: Python packages, node, the sources, the patch and the mirror together."""
    code, out = quiet([str(python), "-c", "import sys; sys.path.insert(0, sys.argv[1]); import train; print('TRACK', train.prepare('village_R01')[0])",
                       str(HERE / "rl")])
    if code == 0 and "TRACK village_R01-track.1s" in out:
        return say("好", "试跑：训练环境已打包，赛道“城镇 高速公路”取出来了")
    problem("试跑没通过（打包训练环境并取一条赛道）：\n" + out[-800:])


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    print(f"项目目录：{ROOT}\n" + ("（只检查，不改任何东西）\n" if CHECK_ONLY else ""), flush=True)
    marker = ROOT / '.cache' / 'setup-ok'
    if not CHECK_ONLY:
        marker.unlink(missing_ok=True)  # start.bat keeps installing until a run finishes cleanly
    have_tools = tools()
    python = packages()
    ready = have_tools and upstream() and npm_packages() and placed()
    have_mirror = mirror()
    if python and ready and have_mirror and not CHECK_ONLY:
        exercise(python)
    if os.name != "nt" and not CHECK_ONLY:  # a zip made on Windows loses the "can be double-clicked" mark of the Mac launchers
        for path in ROOT.glob("*.command"):
            path.chmod(path.stat().st_mode | 0o111)
    print()
    if PROBLEMS:
        print(f"还有 {len(PROBLEMS)} 项没好（上面标着 [缺] 的）。处理完再运行一次本脚本，做过的步骤会跳过。")
        raise SystemExit(1)
    if not CHECK_ONLY:
        marker.parent.mkdir(exist_ok=True)
        marker.write_text("ok", "utf-8")
    print("都好了。" + ("" if CHECK_ONLY else "以后双击 start（Mac：start.command）打开训练面板；离线驾驶在面板右上角启动。"))


if __name__ == "__main__":
    main()
