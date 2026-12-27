"""Development check: draws every kart with the web client's own code and with the native client from the same cameras
and measures the differences.

    python3 tests/kart_look.py web [ids]        the web client's pictures
    python3 tests/kart_look.py native [ids]     the native client's; needs a development build
    python3 tests/kart_look.py compare          .work/karts.csv
    python3 tests/kart_look.py sheet <out.png> <ids>   web left, native right

Pictures go to .work/look/<side>/<id>.png (all views in a row, reduced 3:1). What is there already is kept: delete it to have
it drawn again. Options: --paint 1, --around 1 (shadow on a floor at height 0, lamps), --drive 1 (half a
second at 36 km/h with turned wheels), --around 2 with it (the exhaust's smoke, but for its chance), --packs <folder>, --tag <name> (another set), --outline 0, --size, --views.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import queue
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent.parent
REPOSITORY = Path(os.environ.get("KARTSIM", Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(HERE / "tools"))
import physics_scene  # noqa: E402

physics_scene.ROOT, physics_scene.TRAIN = REPOSITORY, REPOSITORY / "kart-train"
WEB = HERE / ".work" / "client"  # links of one's own, for another web client: src, node_modules
if WEB.exists(): physics_scene.CLIENT = WEB
else: WEB = physics_scene.GAME
import web_export  # noqa: E402

LOOK = HERE / ".work" / "look"
BACK = 0xC800C8
# yaw, pitch, seconds since the kart opened (0: at rest)
VIEWS = "35,18,0;215,18,0;125,10,1.6"
REDUCE = 3


def reduced(raw, size):
    picture = np.frombuffer(raw, np.uint8).reshape(size, size, 4)[::-1, :, :3].astype(np.uint16)
    small = size // REDUCE
    return ((picture.reshape(small, REDUCE, small, REDUCE, 3).sum((1, 3)) + REDUCE * REDUCE // 2) // (REDUCE * REDUCE)).astype(np.uint8)


class Side:
    """Collects the pictures of one side."""

    def __init__(self, name, options):
        self.folder, self.size, self.shots = LOOK / f"{name}{options.tag}", options.size, {}
        self.folder.mkdir(parents=True, exist_ok=True)
        self.failed = self.folder / "failed.json"
        self.problems = json.loads(self.failed.read_text()) if self.failed.exists() else {}
        self.count, self.begun = 0, time.time()

    def left(self, ids):
        return [item for item in ids if not (self.folder / f"{item}.png").exists()]

    def shot(self, item, number, raw):
        self.shots.setdefault(item, {})[number] = reduced(raw, self.size)

    def done(self, item, problem=None):
        shots = self.shots.pop(item, {})
        self.problems.pop(item, None)
        if problem or not shots:
            self.problems[item] = (problem or "no picture")[:800]
            print(f"  {item}: {self.problems[item][:200]}", flush=True)
        else:
            Image.fromarray(np.concatenate([shots[key] for key in sorted(shots)], 1)).save(self.folder / f"{item}.png")
        self.count += 1
        if self.count % 50 == 0:
            print(f"{self.count} after {time.time() - self.begun:.0f} s", flush=True)
            self.save()

    def save(self):
        self.failed.write_text(json.dumps(self.problems, ensure_ascii=False, indent=1))


def web(ids, options):
    side = Side("web", options)
    script = HERE / ".work" / "karts-look.bundle.js"
    physics_scene.run(["node", HERE / "tools" / "export" / "build.mjs", WEB, physics_scene.CLIENT, HERE / "tests" / "look" / "karts.js", script])
    left = side.left(ids)
    if options.again:
        left = [item for item in left if item in side.problems]
    print(f"web: {len(left)} to draw", flush=True)

    def receive(name, body):
        kind, _, rest = name.partition("/")
        if kind == "shot":
            item, number = rest.split("/")
            side.shot(item, int(number), body)
        elif kind == "frames":
            (side.folder / f"{rest}.json").write_bytes(body)
            side.done(rest)
        elif kind == "failed":
            side.done(rest, body.decode())

    for at in range(0, len(left), 60):
        part = left[at:at + 60]
        try:
            web_export.session("karts.js", script, {"list": ",".join(part), "size": options.size, "paint": options.paint, "views": options.views,
                                                    "back": BACK, "outline": options.outline, "around": options.around, "drive": options.drive}, "done", receive, 120)
        except RuntimeError as error:
            print("page:", str(error)[:500], flush=True)
    side.save()


def native(ids, options):
    side, frames = Side("native", options), LOOK / f"web{options.webtag if options.webtag is not None else options.tag}"
    packs = [Path(options.packs).resolve()] if options.packs else []
    packs.append(REPOSITORY / "kart-client" / "Content" / "karts")
    left = [item for item in side.left(ids) if (frames / f"{item}.json").exists()]
    print(f"native: {len(left)} to draw", flush=True)
    waiting, finished = queue.Queue(), threading.Event()
    for item in left:
        waiting.put(item)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def answer(self, body=b""):
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            order = {}
            while not waiting.empty():
                item = waiting.get()
                pack = next((folder / f"{item}.kpk" for folder in packs if (folder / f"{item}.kpk").exists()), None)
                if pack:
                    order = {"id": item, "pack": str(pack), "size": options.size, "paint": options.paint, "back": BACK, "around": options.around, "drive": bool(options.drive),
                             "frames": json.loads((frames / f"{item}.json").read_text())["frames"]}
                    break
                side.done(item, "no pack")
            if not order:
                finished.set()
            self.answer(json.dumps(order).encode() if order else b"")

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            _, kind, item, *number = self.path.split("/")
            if kind == "shot":
                side.shot(item, int(number[0]), body)
            else:
                side.done(item, None if kind == "ready" else body.decode("utf-8", "replace"))
            self.answer()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    program = HERE / "Builds" / "macOS" / "KartClient.app" / "Contents" / "MacOS"
    program = next(program.iterdir())
    if left:
        subprocess.run(["perl", "-e", "alarm shift; exec @ARGV", str(options.limit), str(program), "-dev-files", str(HERE), "-screen-width", "640", "-screen-height", "360",
                        "-screen-fullscreen", "0", "-logFile", str(LOOK / "native.log"), "-dev-portraits", f"http://127.0.0.1:{server.server_address[1]}"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server.shutdown()
    side.save()
    print("all drawn" if finished.is_set() or not left else "the game stopped early", flush=True)


def blurred(picture):
    """A 3x3 binomial blur over the last axes (height, width, colour)."""
    for axis in (0, 1):
        first, last = np.take(picture, [0], axis), np.take(picture, [-1], axis)
        padded = np.concatenate([first, picture, last], axis)
        n = picture.shape[axis]
        picture = (np.take(padded, range(0, n), axis) + 2 * np.take(padded, range(1, n + 1), axis) + np.take(padded, range(2, n + 2), axis)) / 4
    return picture


def measure(left, right):
    """silhouette: differing share of the kart's area; colour: mean difference over the kart where both have it (0-255);
    spots: share of its area with a difference above 40; worst: the 99.5th percentile of the difference."""
    back = np.array([BACK >> 16 & 255, BACK >> 8 & 255, BACK & 255], np.float32)
    a, b = blurred(left.astype(np.float32)), blurred(right.astype(np.float32))
    in_a, in_b = np.abs(a - back).max(2) > 48, np.abs(b - back).max(2) > 48
    area = max(1, in_a.sum())
    both, delta = in_a & in_b, np.abs(a - b).max(2)
    inside = delta[both] if both.any() else np.array([255.0 if in_a.any() or in_b.any() else 0.0])
    return (in_a ^ in_b).sum() / area, inside.mean(), (delta > 40).sum() / area, np.percentile(inside, 99.5)


def compare(options):
    rows, webs, natives = [], LOOK / f"web{options.webtag if options.webtag is not None else options.tag}", LOOK / f"native{options.tag}"
    for path in sorted(webs.glob("*.png"), key=lambda path: int(path.stem)):
        other = natives / path.name
        if not other.exists():
            continue
        a, b = np.asarray(Image.open(path)), np.asarray(Image.open(other))
        views = min(a.shape[1], b.shape[1]) // a.shape[0]
        values = np.array([measure(a[:, at * a.shape[0]:(at + 1) * a.shape[0]], b[:, at * a.shape[0]:(at + 1) * a.shape[0]]) for at in range(views)])
        top = values.max(0)
        rows.append([int(path.stem), views, *(round(float(value), 4) for value in top), *(round(float(value), 4) for value in values.flatten())])
    out = HERE / ".work" / f"karts{options.tag}.csv"
    with out.open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["id", "views", "silhouette", "colour", "spots", "worst"] + [f"{name}{view}" for view in range(1, 4) for name in ("silhouette", "colour", "spots", "worst")])
        writer.writerows(rows)
    table = np.array([row[2:6] for row in rows])
    print(f"{len(rows)} karts → {out}")
    for name, column in zip(("silhouette", "colour", "spots", "worst"), table.T):
        print(f"  {name:10} median {np.median(column):.4f}  90% {np.percentile(column, 90):.4f}  99% {np.percentile(column, 99):.4f}  max {column.max():.4f}")
    return rows


def sheet(out, ids, options):
    webs, natives = LOOK / f"web{options.webtag if options.webtag is not None else options.tag}", LOOK / f"native{options.tag}"
    cell, pairs = options.cell, []
    for item in ids:
        a, b = webs / f"{item}.png", natives / f"{item}.png"
        if not a.exists():
            continue
        left = Image.open(a)
        right = Image.open(b) if b.exists() else Image.new("RGB", left.size, (60, 60, 60))
        views = left.width // left.height
        size = left.height
        tile = Image.new("RGB", (views * cell * 2, cell + 14), (255, 255, 255))
        for view in range(views):
            for place, picture in enumerate((left, right)):
                tile.paste(picture.crop((view * size, 0, (view + 1) * size, size)).resize((cell, cell), Image.LANCZOS), ((view * 2 + place) * cell, 14))
        ImageDraw.Draw(tile).text((3, 1), str(item), fill=(0, 0, 0))
        pairs.append(tile)
    if not pairs:
        return
    width = max(tile.width for tile in pairs)
    across = max(1, options.across // width)
    height = cell + 14
    page = Image.new("RGB", (across * (width + 6), -(-len(pairs) // across) * height), (255, 255, 255))
    for at, tile in enumerate(pairs):
        page.paste(tile, (at % across * (width + 6), at // across * height))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    page.save(out)


def everything():
    rows = json.loads((REPOSITORY / "kart-client" / ".work" / "list.json").read_text("utf-8"))
    return [str(0 if row.get("systemKey") == "practiceKart" else row["itemId"]) for row in rows["karts"] if row["itemId"] or row.get("systemKey") == "practiceKart"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=["web", "native", "compare", "sheet"])
    parser.add_argument("ids", nargs="*")
    for name, value in {"--tag": "", "--webtag": None, "--packs": None, "--views": VIEWS, "--outline": "1"}.items():
        parser.add_argument(name, default=value)
    for name, value in {"--size": 1080, "--paint": 1, "--limit": 3000, "--around": 0, "--drive": 0, "--cell": 180, "--across": 1620}.items():
        parser.add_argument(name, type=int, default=value)
    parser.add_argument("--again", action="store_true")
    options = parser.parse_args()
    if options.what == "sheet":
        return sheet(options.ids[0], options.ids[1:], options)
    if options.what == "compare":
        compare(options)
        return
    {"web": web, "native": native}[options.what](options.ids or everything(), options)


if __name__ == "__main__":
    main()
