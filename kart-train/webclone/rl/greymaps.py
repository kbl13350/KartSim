"""灰色的图（训练环境还加载不了的图）按“被什么挡住”分组。用法和背景见 docs/灰色地图-要做的准备.md。

  python greymaps.py         分组计数（竞速图、道具图）
  python greymaps.py --md    把灰色的竞速图逐张列成 Markdown 表格

It runs bench/track-survey.ts (the page's own track reader) over the local mirror and joins the result with the map
list of newmap.py. Nothing is changed; the survey's output is track-survey.json next to the game client.
"""
import argparse
import collections
import json
import shutil

import newmap
import train

# route surface kinds (src/world/route-tag.ts) the kart's physics does nothing with (driving/vehicle-commands.ts
# handleVehicleRouteSurfaceTag acts on rails only; the stage does the warp): weather, camera and light effects
COSMETIC = {"rain", "snow", "lensflare", "flash", "shake", "wave", "zoom", "noop", "empty"}
LABELS = {"cosmetic": "只影响画面的路面标记", "rail": "滑轨", "warpnext": "传送", "rider-school": "驾照考试的提示点",
          "unclosed": "网页版也没做完的路面标记", "moving": "会动的路面", "obstacle": "会动的障碍物（网页版会跑）",
          "object-known": "机关（网页版认识这一类）",
          "object-unknown": "机关（网页版没有对应的处理）", "error": "赛道文件读不出来", "no-laps": "游戏的赛道表里没有它的圈数"}


def survey():
    for name in ("kart-profile.ts", "kart-build.ts", "route-shortcuts.ts", "stationary-roads.ts", "rail-config.ts",
                 "kartenv.ts", "track-survey.ts", "obstacle-scene.ts",
                 "virtual-walls.mjs"):  # other bundles are rebuilt when a shared source is newer
        if not (train.CLIENT / name).exists() or (train.BENCH / name).read_bytes() != (train.CLIENT / name).read_bytes():
            shutil.copyfile(train.BENCH / name, train.CLIENT / name)
    train.run(["node", "esbuild-bench.mjs", "track-survey.ts", "track-survey.mjs"], train.CLIENT)
    train.run(["node", "track-survey.mjs", "track-survey.json"], train.CLIENT)
    return {row["track"]: row for row in json.loads((train.CLIENT / "track-survey.json").read_text("utf-8"))}


def features(row, found):
    """What is in the way on this map, as keys of LABELS in their order."""
    if found.get("error"):
        return ("error",)
    kinds = set(found.get("surfaceKinds", {}))
    has = {"rail" if kind == "rail-rain" else kind for kind in kinds - COSMETIC}
    if kinds & COSMETIC:
        has.add("cosmetic")
    if found.get("movingTriangles") or found.get("roadIssues"):
        has.add("moving")
    if found.get("obstacles"):
        has.add("obstacle")
    for key in found.get("runtime", {}):
        has.add("object-known" if key.endswith("known-type-not-admitted") else "object-unknown")
    if not row["laps"]:
        has.add("no-laps")
    return tuple(key for key in LABELS if key in has)


def main():
    ap = argparse.ArgumentParser(description="group the maps the training environment cannot load by what is in the way")
    ap.add_argument("--md", action="store_true", help="list the grey speed maps one by one as a Markdown table")
    args = ap.parse_args()
    found, maps = survey(), newmap.maps()
    if args.md:
        print("| 图 | 编号 | 圈数 | 被什么挡住 |\n|---|---|---|---|")
        grey = [row for row in maps if row["gameType"] == "speed" and not row["trainable"]]
        for row in sorted(grey, key=lambda row: (features(row, found.get(row["track"], {})), row["track"])):
            print(f"| {row['name']} | {row['track']} | {row['laps']} | {'、'.join(LABELS[key] for key in features(row, found.get(row['track'], {})))} |")
        return
    for kind, title in (("speed", "竞速图"), ("item", "道具图")):
        rows = [row for row in maps if row["gameType"] == kind]
        grey = [(row, features(row, found.get(row["track"], {}))) for row in rows if not row["trainable"]]
        print(f"{title}：共 {len(rows)} 张，能练 {len(rows) - len(grey)} 张，灰色 {len(grey)} 张")
        each = collections.Counter(key for _, has in grey for key in has)
        for key in LABELS:
            if each[key]:
                print(f"  有{LABELS[key]}的：{each[key]} 张")
        print("  按组合分（一张图只算进一组）：")
        for combo, n in collections.Counter(has for _, has in grey).most_common():
            names = [row["track"] for row, has in grey if has == combo]
            print(f"    {n:3d} 张  {' + '.join(LABELS[key] for key in combo) or '（没查出原因）'}：{'、'.join(names[:8])}{' …' if n > 8 else ''}")
        print()
    others = collections.Counter(row["gameType"] or "不在游戏的赛道表里" for row in maps if row["gameType"] not in ("speed", "item"))
    print("其余的图（不是竞速图也不是道具图）：" + "，".join(f"{name} {n} 张" for name, n in others.most_common()))


if __name__ == "__main__":
    main()
