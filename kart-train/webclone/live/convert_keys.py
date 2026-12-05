"""独立转换有序按键边沿 JSON 为本地可导入的逐 tick 记录（含真实本地模拟状态）。

python webclone/live/convert_keys.py "输入.json" [--output "输出.json"] [--duration-ms 92320]
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLIENT = HERE.parent / "KartSim-src" / "client"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--duration-ms", type=int, help="原记录结束时间；默认解析中文文件名，否则为最后事件+16ms")
    parser.add_argument("--laps", type=int, default=0, help="默认使用本地赛道圈数")
    args = parser.parse_args()
    if args.duration_ms is not None and args.duration_ms <= 0:
        parser.error("--duration-ms 必须为正整数")
    if args.laps < 0:
        parser.error("--laps 不能为负数")
    source = args.input.resolve()
    output = (args.output or source.with_name(source.stem + "-本地重放.json")).resolve()
    if source == output or output.exists():
        parser.error("输出已存在或与输入相同，请另选 --output（不覆盖文件）")
    data = json.loads(source.read_text(encoding="utf-8-sig"))
    track = data.get("configuration", {}).get("track", "")
    if not isinstance(track, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", track):
        parser.error("输入缺少有效 configuration.track")
    duration = args.duration_ms
    if duration is None:
        match = re.search(r"(\d+)分(\d+)秒(\d{3})", source.stem)
        if match:
            minutes, seconds, millis = map(int, match.groups())
            duration = (minutes * 60 + seconds) * 1000 + millis
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=CLIENT, text=True).strip()
    if data.get("configuration", {}).get("gameRevision") != revision:
        parser.error("记录游戏源码版本与本地不同，无法生成可信状态")
    sys.path.insert(0, str(HERE.parent / "rl"))
    import train
    train.prepare(track)
    for name in ("convert-key-edges.ts", "live-trajectory.ts"):
        shutil.copyfile(HERE / name, CLIENT / name)
    shutil.copyfile(HERE.parent / "bench" / "action-space.ts", CLIENT / "action-space.ts")
    subprocess.run(["node", "esbuild-bench.mjs", "convert-key-edges.ts", "convert-key-edges.mjs"], cwd=CLIENT, check=True)
    # The converter validates fully before the final output is installed; never overwrite source/output.
    with tempfile.TemporaryDirectory(prefix="kart-key-convert-") as scratch:
        temporary = Path(scratch) / "converted.json"
        subprocess.run(["node", "convert-key-edges.mjs", str(source), str(temporary), str(duration or 0),
                        str(args.laps), source.name, revision], cwd=CLIENT, check=True)
        with output.open("xb") as stream:
            stream.write(temporary.read_bytes())
    print(f"已转换：{output}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"转换失败：{error}") from error
