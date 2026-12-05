"""Build and run the experimental 1–8 kart arena with an installed KartSim client.

python webclone/bench/race_probe.py --driver webclone/live/drivers/village_R01.json
python webclone/bench/race_probe.py --client D:/other-checkout/webclone/KartSim-src/client --check
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
VIRTUAL = re.compile(r"^(.+)-vw-([A-Za-z0-9_-]{1,32})$")
WALLS = ROOT / "webclone" / "rl" / "virtual-walls"


def main():
    # Keep Chinese CLI help/results readable in Windows redirected terminals.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="实验性 1–8 车同场验证（尚未接入多人训练或浏览器联机）")
    parser.add_argument("--client", type=Path, default=HERE.parent / "KartSim-src" / "client")
    drivers = parser.add_mutually_exclusive_group()
    drivers.add_argument("--driver", type=Path, help="已导出的 82 维 AI 司机 JSON，同一个模型控制多车")
    drivers.add_argument("--lineup", type=Path, help="kart-lineup v1 名单，每个位置分别指定模型和名字")
    parser.add_argument("--racers", type=int, default=8, help="1–8；--driver 时重复同一个模型的人数")
    parser.add_argument("--track", default="village_R01", help="--check 使用的赛道；比赛从司机文件读取")
    parser.add_argument("--seconds", type=float, default=180)
    parser.add_argument("--no-collisions", action="store_true", help="关闭车车碰撞，作为对照")
    parser.add_argument("--no-slipstream", action="store_true", help="关闭尾流，作为对照；默认使用原版尾流规则")
    parser.add_argument("--no-catchup", action="store_true", help="关闭落后减阻/转向补偿，作为对照；默认开启原版落后补偿")
    parser.add_argument("--faithful", action="store_true",
                        help="单人回放使用训练评测的同一套观测、动作解码和停滞判定")
    parser.add_argument("--check", action="store_true", help="运行实际赛道、同步和碰撞集成检查")
    parser.add_argument("--out", type=Path, help="比赛 JSON 轨迹文件；默认写到 webclone/local/race-probe")
    parser.add_argument("--trajectory", type=Path,
                        help="配合 --faithful：另存这一场的逐 tick 指法 JSON（离线驾驶“指法重放”可导入的格式）")
    args = parser.parse_args()
    if not args.check and args.driver is None and args.lineup is None:
        parser.error("请传入 --driver、--lineup 或 --check")
    if args.trajectory and not (args.faithful and args.driver):
        parser.error("--trajectory 需要和 --driver、--faithful 一起使用")
    node = shutil.which("node")
    bundled = ROOT / ".tools" / "node" / "node.exe"
    if bundled.is_file():
        node = str(bundled)
    if not node:
        parser.error("找不到 Node.js，请先完成项目安装")
    client = args.client.resolve()
    if not (client / "src" / "generated" / "world.js").is_file():
        parser.error(f"游戏源码未安装：{client}；请先安装，或通过 --client 指定已有客户端")
    if not (client / "node_modules").is_dir() or not (client / "kart-profiles.json").is_file():
        parser.error("该客户端缺少依赖或车型配置；请先完成项目训练环境准备")
    driver = (args.driver or args.lineup).resolve() if args.driver or args.lineup else None
    if driver and not driver.is_file():
        parser.error(f"找不到司机文件：{driver}")
    try:
        model_path = driver
        if args.lineup:
            roster = json.loads(driver.read_text("utf-8"))
            if roster.get("format") != "kart-lineup" or roster.get("version") != 1 or not 1 <= len(roster.get("participants", [])) <= 8:
                parser.error("需要 kart-lineup v1 的 1–8 人比赛名单")
            model_path = (driver.parent / roster["participants"][0]["driver"]).resolve()
            args.racers = len(roster["participants"])
        track_id = json.loads(model_path.read_text("utf-8"))["track"] if model_path else args.track
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(f"读取模型或名单失败：{error}")
    if not isinstance(track_id, str) or not track_id or any(c not in
            "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in track_id):
        parser.error("赛道 ID 无效")
    # A virtual map reuses its base track's .1s; the walls are extra collision
    # triangles.  The logical track ID stays virtual so the driver, the wall
    # validator and the replay metadata all name the same map.
    virtual = VIRTUAL.fullmatch(track_id)
    base_id = virtual[1] if virtual else track_id
    wall_file = WALLS / f"{track_id}.json" if virtual else None
    if wall_file is not None and not wall_file.is_file():
        parser.error(f"找不到虚拟地图 {track_id} 的墙体文件：{wall_file}")
    track = client / f"{base_id}-track.1s"
    if not track.is_file():
        parser.error(f"尚未解包赛道：{track}；请先在已安装的训练面板准备该地图")
    if not 1 <= args.racers <= 8:
        parser.error("--racers 需要 1–8")
    output_dir = HERE.parent / "local" / "race-probe"
    subprocess.run([node, str(HERE / "build-race-probe.mjs"), str(client), str(output_dir)], check=True)
    if args.check:
        subprocess.run([node, str(output_dir / "race-probe-check.mjs"), str(track)], check=True)
    if driver:
        output = (args.out or output_dir / f"{track_id}-{'ghost' if args.no_collisions else 'collision'}.json").resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([node, str(output_dir / "race-probe.mjs"), str(track), str(driver), str(output),
                        str(args.seconds), "0" if args.no_collisions else "1",
                        "0" if args.no_slipstream else "1", "0" if args.no_catchup else "1",
                        str(args.racers), "1" if args.faithful else "0",
                        track_id, str(wall_file) if wall_file else "",
                        str(args.trajectory.resolve()) if args.trajectory else ""], check=True)
        print(f"轨迹已保存：{output}")


if __name__ == "__main__":
    main()
