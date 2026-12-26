"""Holds the client's gauges against the web client's own in the made-up race of tacho_steps.json.
  python3 tools/tacho_check.py web [gauge,gauge]    the web client's pictures (tools/export/tacho-check.js) -> .work/tacho/web
  KartClient -dev-tacho tools/tacho_steps.json -dev-out .work/tacho/ours    ours
  python3 tools/tacho_check.py [gauge,gauge]        compares, writes the worst pairs to .work/tacho/pairs"""
import json
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image, ImageDraw

import web_export
from physics_scene import HERE, WORK

OUT = WORK / "tacho"
normal = lambda text: unicodedata.normalize("NFC", text)

def keep(name, body):
    path = OUT / ("web.json" if name == "done" else f"web/{normal(name)}.png")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)

def compare(pair):
    """How far apart: the mean of all pixels that belong to the gauge in either, and the share that is clearly different
    even when it may lie a pixel beside its place."""
    web, ours = (np.asarray(Image.open(path).convert("RGB")).astype(np.int16) for path in pair)
    ground = np.array([0x4f, 0x6f, 0x8f])
    on = (np.abs(web - ground).max(2) > 6) | (np.abs(ours - ground).max(2) > 6)
    if not on.any(): return 0, 0, 0
    apart = np.abs(web - ours).max(2)
    near = apart.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1): near = np.minimum(near, np.abs(web - np.roll(ours, (dy, dx), (0, 1))).max(2))
    return float(apart[on].mean()), float((near[on] > 40).mean()), int((near > 40).sum())

def main():
    if sys.argv[1:2] == ["web"]:
        query = {"steps": (HERE / "tacho_steps.json").read_text(), **({"only": sys.argv[2]} if len(sys.argv) > 2 else {})}
        return web_export.session("tacho-check.js", web_export.bundle("tacho-check.js"), query, "done", keep, 600)
    wanted = sys.argv[1].split(",") if len(sys.argv) > 1 else None
    kinds = sorted(path for path in (OUT / "web").iterdir() if path.is_dir() and (not wanted or normal(path.name) in wanted))
    pairs = [(path, OUT / "ours" / normal(path.parent.name) / path.name) for kind in kinds for path in sorted(kind.glob("*.png"))]
    missing = [str(ours.relative_to(OUT)) for _, ours in pairs if not ours.exists()]
    if missing: raise SystemExit(f"{len(missing)} pictures of ours missing, first {missing[:5]}")
    with ProcessPoolExecutor(2) as pool: found = list(pool.map(compare, pairs, chunksize=16))
    (OUT / "pairs").mkdir(exist_ok=True)
    for kind in kinds:
        rows = [(score, pair) for score, pair in zip(found, pairs) if pair[0].parent == kind]
        worst = sorted(rows, key=lambda row: -row[0][2])
        print(f"{normal(kind.name):32} {len(rows):4} pictures  mean {np.mean([r[0][0] for r in rows]):6.2f}  worst: " + "  ".join(f"{pair[0].stem} {score[0]:.1f}/{score[1]:.1%}/{score[2]}" for score, pair in worst[:5]))
        sheet = Image.new("RGB", (2 * 560 + 10, 6 * 204))
        for i, (score, pair) in enumerate(worst[:6]):
            for j, path in enumerate(pair): sheet.paste(Image.open(path).convert("RGB").resize((560, 180), Image.LANCZOS), (j * 570, i * 204 + 22))
            ImageDraw.Draw(sheet).text((4, i * 204 + 4), f"{pair[0].stem}   web | ours   {score[0]:.1f} {score[1]:.1%}", fill="white")
        sheet.save(OUT / "pairs" / f"{normal(kind.name)}.png")

if __name__ == "__main__": main()
