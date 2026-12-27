"""Development check: what karts show while they are driven, drawn with the web client's own code and with the native client
from the same states and cameras and with the same chance, and the differences measured.

    python3 tests/effects_look.py web|native [orders]    draws; what is there already is kept
    python3 tests/effects_look.py compare [orders]       .work/effects/compare.csv
    python3 tests/effects_look.py sheet <out.png> <order> [shots]     web above, native below

Orders: a kart's number (every effect at several moments of its life on an empty plane), my-<kart> (other moments, from the other side
and on the way from one state to another), dual-<kart>, blur-<kart>, others-<kart>, ghost-<kart>, dust-<track>,
cos-<kart>-<skid>-<lamp>-<flame> (what the garage puts on, by item or 0), coat-<kart>-<coating>-<1: tuned too>, stood-<kart> (a
drift over an obstacle), race, one minute of a recorded race at a picture per second (its states: .work/effects/race.bin, from
-dev-record), as-<kart> (another kart in that race, after each change of its state), and ready, the camera's flight to the kart
before its start.
"""
from __future__ import annotations

import csv
import json
import math
import queue
import struct
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kart_look  # noqa: E402  (sets the web client's folder)
from kart_look import BACK, HERE, REPOSITORY, measure, physics_scene, web_export  # noqa: E402

LOOK, PACKS, OWN = HERE / ".work" / "effects", REPOSITORY / "kart-client" / "Content", HERE / ".work" / "Content"
WIDTH, HEIGHT, RATE, COLUMNS, SEED = 960, 540, 60, 50, 20261224
KARTS = [55133, 255, 55194, 55423, 52003, 835, 51492, 880, 51491, 1306, 51901, 56456, 56442, 1587, 1524, 1501]
TRACKS = {"race": "village_R01"}


# ---- the states: columns as in DevEffects.cs, in Unity's frame

class Drive:
    """A kart on a wide circle; `play` lets it go on with some of its state changed, and names the pictures taken meanwhile."""

    def __init__(self, place=(0.0, 0.0, 0.0), heading=0.0, bend=1 / 150, camera=(2.2, 2.3, -5.6)):
        self.rows, self.shots, self.names, self.place, self.heading, self.bend, self.camera = [], [], [], list(place), heading, bend, camera
        self.landings = self.hits = 0

    def play(self, name, seconds, shots=(), speed=150, state=0, dual=0, exceed=0, drift=0.0, grounded=1, mode=0, draft=0, burst=0, charger=0, land=0, hit=0, stood=0, scale=(1, 1, 1)):
        self.landings += land
        self.hits += hit
        wanted = {round(at * RATE) for at in shots}
        for step in range(round(seconds * RATE)):
            if step in wanted:
                self.shots.append(len(self.rows))
                self.names.append(f"{name} {step / RATE:.2f}")
            v = speed / 3.6
            self.heading += v * self.bend / RATE
            ahead = np.array([math.sin(self.heading), 0, math.cos(self.heading)])
            for axis in range(3):
                self.place[axis] += ahead[axis] * v / RATE
            turned = self.heading + drift
            forward, right = np.array([math.sin(turned), 0, math.cos(turned)]), np.array([math.cos(turned), 0, -math.sin(turned)])
            place, up = np.array(self.place), np.array([0.0, 1, 0])
            eye = place + right * self.camera[0] + up * self.camera[1] + forward * self.camera[2]
            look = place + up * 0.6 + forward * 0.8 - eye
            look /= np.linalg.norm(look)
            side = np.cross(up, look)
            top = np.cross(look, side / np.linalg.norm(side))
            pressed = 0.62 if drift else 0.55
            web = [place, right, up, forward, ahead * v]
            row = [*np.concatenate([part * [-1, 1, 1] for part in web]), *scale, pressed, pressed, pressed, pressed, speed, v * math.cos(drift), state, dual, exceed, drift != 0, grounded, mode,
                   self.landings, self.hits, 15 if hit else 0, charger, 3750 if charger else 0, 0, draft, burst, stood, *(eye * [-1, 1, 1]), *(look * [-1, 1, 1]), *(top * [-1, 1, 1]), 50, 5000 + len(self.rows) * 1000 / RATE]
            assert len(row) == COLUMNS
            self.rows.append([float(value) for value in row])


def everything():
    d = Drive()
    d.play("roll", 0.4, [0.3], speed=100)
    d.play("drift", 1.2, [0.02, 0.1, 0.5, 1.1], speed=120, drift=0.45)
    d.play("after drift", 0.4, [0.05, 0.2], speed=130)
    for name, state in [("start", 1), ("drift boost", 2)]:
        d.play(name, 0.7, [0.05, 0.25, 0.6], state=state)
        d.play("rest", 0.1)
    d.play("booster", 2.0, [0.03, 0.15, 0.5, 1.2, 1.9], state=3, speed=240)
    d.play("dual idle", 0.8, [0.1, 0.6], state=3, dual=1, speed=240)
    d.play("dual", 1.4, [0.05, 0.3, 1.0], state=10, dual=3, speed=270)
    d.play("trails end", 1.0, [0.1, 0.5], speed=200)
    d.play("team", 1.4, [0.03, 0.15, 0.6, 1.3], state=4, speed=220)
    d.play("team dual idle", 0.7, [0.1, 0.5], state=4, dual=1, speed=220)
    d.play("team dual", 1.0, [0.1, 0.6], state=10, dual=3, speed=250)
    d.play("rest", 0.6)
    for name, state in [("state 5", 5), ("state 6", 6), ("state 8", 8), ("state 9", 9), ("state 12", 12), ("state 13", 13), ("state 14", 14), ("state 17", 17), ("play", 18), ("state 19", 19)]:
        d.play(name, 0.5, [0.1, 0.4], state=state)
        d.play("rest", 0.1)
    d.play("magnet", 0.8, [0.1, 0.6], state=16)
    d.play("exceed", 1.2, [0.05, 0.4, 1.1], exceed=1, speed=330)
    d.play("landing", 1.2, [0.05, 0.2, 0.5, 0.9], land=1, speed=60)
    d.play("crash", 0.5, [0.0, 0.05, 0.12, 0.25, 0.35], hit=1, speed=60)
    d.play("charger", 1.6, [0.1, 0.4, 0.9, 1.5], charger=1, speed=160)
    d.play("draft", 1.2, [0.1, 0.5, 1.1], draft=1, speed=160)
    d.play("draft burst", 0.8, [0.1, 0.3, 0.6], burst=1, speed=160)
    d.play("thrown", 0.6, [0.05, 0.3], mode=2, speed=60)
    d.play("drift 2", 0.6, [0.5], speed=100, drift=-0.5)
    return d


def mine():
    """Moments and ways from one state to another that everything() leaves out."""
    d = Drive(bend=-1 / 90, camera=(-1.6, 1.7, -4.8))
    d.play("roll", 0.3, speed=90)
    d.play("drift", 0.5, [0.25, 0.45], speed=95, drift=-0.35)
    d.play("booster in drift", 0.6, [0.02, 0.2, 0.55], state=3, speed=185, drift=-0.35)
    d.play("booster", 0.6, [0.1, 0.35], state=3, speed=230)
    d.play("dual idle", 0.3, [0.2], state=3, dual=1, speed=235)
    d.play("dual at once", 0.5, [0.0, 0.1, 0.4], state=10, dual=3, speed=260)
    d.play("booster again", 0.5, [0.05, 0.4], state=3, speed=230)
    d.play("team after it", 0.5, [0.05, 0.4], state=4, speed=220)
    d.play("none", 0.25, [0.05, 0.2], speed=190)
    d.play("drift boost", 0.35, [0.15], state=2, speed=150)
    d.play("start after it", 0.35, [0.15], state=1, speed=150)
    d.play("exceed in booster", 0.8, [0.1, 0.7], state=3, exceed=1, speed=310)
    d.play("exceed ends", 0.3, [0.1], state=3, speed=290)
    d.play("air", 0.5, [0.2], state=3, speed=230, grounded=0)
    d.play("landing", 0.6, [0.1, 0.35], land=1, state=3, speed=230)
    d.play("small", 0.6, [0.1, 0.5], state=3, speed=200, scale=(0.5, 0.5, 0.5))
    d.play("flat", 0.6, [0.3], state=3, speed=60, scale=(1.3, 0.3, 1.3))
    d.play("charger", 0.5, [0.2, 0.45], charger=1, speed=140)
    d.play("draft with booster", 0.5, [0.2, 0.45], draft=1, state=3, speed=240)
    d.play("slow", 1.2, speed=30)
    d.play("booster slow", 0.5, [0.3], state=3, speed=40)
    d.play("crash", 0.4, [0.03, 0.2], hit=1, state=3, speed=80)
    return d


def dressed():
    d = Drive(bend=0, camera=(1.6, 2.4, -5.0))
    d.play("roll", 0.2, speed=100)
    d.play("drift", 0.8, [0.7], speed=120, drift=0.4)
    d.play("booster", 1.4, [0.3, 1.3], state=3, speed=230)
    d.play("dual", 0.9, [0.8], state=10, dual=3, speed=250)
    return d


def coated():
    """Before a start, the chips of a tuned kart with it, and while it opens and drives."""
    d = Drive(bend=1 / 60, camera=(1.8, 1.6, -4.2))
    d.play("stands", 2.8, [0.1, 0.6, 1.15, 1.25, 1.4, 1.7, 2.3, 2.7], speed=0)
    d.play("drives", 1.0, [0.3, 0.9], speed=100)
    d.play("booster", 1.2, [0.2, 0.6, 1.1], state=3, speed=200)
    d.play("dual", 0.8, [0.7], state=10, dual=3, speed=250)
    return d


def stood():
    d = Drive(bend=1 / 60, camera=(-2.6, 2.6, -5.2))
    d.play("drives", 0.3, speed=90)
    d.play("drift", 0.7, [0.6], speed=90, drift=0.4)
    d.play("on an obstacle", 0.5, [0.05, 0.4], speed=90, drift=0.4, stood=1)
    d.play("on the road again", 0.6, [0.1, 0.5], speed=90, drift=0.4)
    return d


def duals():
    """A dual booster with and without the waiting flame before it, and out of the team's booster."""
    d = Drive(bend=0, camera=(1.6, 2.4, -5.0))
    times = [0.05, 0.3, 0.6, 0.8, 1.0, 1.3]
    d.play("roll", 0.2, speed=100)
    d.play("booster", 0.8, state=3, speed=230)
    d.play("direct", 1.5, times, state=10, dual=3, speed=250)
    d.play("rest", 0.5, speed=100)
    d.play("booster", 0.8, state=3, speed=230)
    d.play("idle", 0.4, state=3, dual=1, speed=230)
    d.play("after idle", 1.5, times, state=10, dual=3, speed=250)
    d.play("rest", 0.5, speed=100)
    d.play("team", 0.8, state=4, speed=230)
    d.play("after team", 1.5, times, state=10, dual=3, speed=250)
    d.play("rest", 0.5, speed=100)
    d.play("without booster", 1.5, times, state=10, dual=3, speed=250)
    return d


def other():
    d = Drive()
    d.play("drift", 0.8, [0.7], speed=200, drift=0.45)
    d.play("booster", 1.0, [0.1, 0.8], state=3, speed=240)
    d.play("landing", 0.4, [0.2], land=1, hit=1, speed=60)
    d.play("charger", 1.0, [0.3, 0.9], charger=1, speed=160)
    d.play("draft", 0.5, [0.4], draft=1, burst=1, speed=160)
    return d


def blurred():
    d = Drive()
    d.play("roll", 0.4, speed=170)
    d.play("booster", 3.0, [0.05, 0.2, 0.45, 1.0, 1.5, 2.5, 2.95], state=3, speed=240)
    d.play("after", 1.2, [0.1, 0.5, 1.0], speed=200)
    d.play("slow", 0.8, [0.1, 0.3, 0.45, 0.7], speed=120)
    return d


def dusty(track):
    """Along a road that raises something: over its triangle with the most room."""
    found = next(json.loads(path.read_text()) for path in [HERE / ".work" / "driving" / f"roads-{track}.json"])
    d = Drive(bend=0)
    for kind in found["kinds"]:
        corners = np.array(kind["corners"]).reshape(-1, 3, 3)
        normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        flat = np.abs(normals[:, 1]) / np.maximum(np.linalg.norm(normals, axis=1), 1e-6)
        best = int(np.argmax(np.where(flat > 0.98, np.linalg.norm(normals, axis=1), 0)))
        middle = corners[best].mean(0)
        d.place = [middle[0], middle[1] + 0.3, middle[2]]
        # The place stands still while the kart claims its speed: only what is under it matters.
        for name, at in [("before", 0.2), (kind["dust"] or "slip", 1.5)]:
            begun = len(d.rows)
            d.play(name, at, [] if name == "before" else [0.1, 0.4, 0.8, 1.4], speed=0.001, drift=0.4 if kind["slip"] else 0)
            for row in d.rows[begun:]:
                row[22] = row[23] = 0 if name == "before" else max(60, kind["speed"] + 20)
    return d


def order(name):
    kind, _, rest = name.partition("-")
    base = {"name": name, "track": "", "trackId": "", "width": WIDTH, "height": HEIGHT, "back": BACK, "seed": SEED, "blur": kind == "blur", "others": kind in ("others", "ghost"), "ghost": kind == "ghost", "worn": [int(item) for item in rest.split("-")[1:]] if kind == "cos" else [0, 0, 0], "shadow": False, "ready": kind == "ready", "dusts": [], "coat": 0, "build": "", "countdown": 0}
    if kind == "race":
        states = (LOOK / "race.bin").read_bytes()
        rows = np.frombuffer(states, np.float32).reshape(-1, COLUMNS)
        waits = np.flatnonzero(rows[:, 49] < 0)  # the countdown; the start page is before it
        rows, begin = rows[waits[0]:], len(waits)
        # race: one picture a second; race-12.5: twelve pictures in a row from there.
        shots = range(begin + 30, begin + 60 * RATE, RATE) if not rest else range(begin + round(float(rest) * RATE), begin + round(float(rest) * RATE) + 12)
        states, shots = rows.tobytes(), [at for at in shots if at < len(rows)]
        kart, track, names = 1587, TRACKS["race"], [f"{(at - begin) / RATE:.2f} s" for at in shots]
    elif kind == "as":
        rows = np.frombuffer((LOOK / "race.bin").read_bytes(), np.float32).reshape(-1, COLUMNS)
        rows = rows[np.flatnonzero(rows[:, 49] < 0)[0]:][:70 * RATE]
        its = rows[:, 24].astype(int)
        begins = [at for at in range(1, len(its)) if its[at] != its[at - 1] and its[at]]
        shots = sorted({at + more for at in begins for more in (3, 9) if at + more < len(rows) and its[at + more] == its[at]})[:30]
        states, kart, track, names = rows.tobytes(), int(rest), TRACKS["race"], [f"state {its[at]} at {at / RATE:.2f}" for at in shots]
    elif kind == "ready":
        first = np.frombuffer((LOOK / "race.bin").read_bytes(), np.float32).reshape(-1, COLUMNS)
        first = first[np.flatnonzero(first[:, 49] < 0)[0]]
        shots = [0, 1, *range(20, 241, 20)]
        states, kart, track, names = np.tile(first, (241, 1)).tobytes(), 1587, TRACKS["race"], [f"{at / RATE:.2f} s" for at in shots]
    else:
        d = {"blur": blurred, "others": other, "ghost": mine, "my": mine, "dual": duals, "cos": dressed, "coat": coated, "stood": stood}.get(kind, everything)() if kind != "dust" else dusty(rest)
        kart, track, shots, names = (1587 if kind == "dust" else int((rest or kind).split("-")[0])), rest if kind == "dust" else "", d.shots, d.names
        states = struct.pack(f"<{len(d.rows) * COLUMNS}f", *(value for row in d.rows for value in row))
    if kind == "coat":
        coat, tuned = map(int, rest.split("-")[1:])
        # The grade tells which of the two a kart has.
        base |= {"coat": coat} | ({"countdown": 72, "build": json.dumps({"progression": {"kind": "xun", "level": 5, "skills": []}, "factory": {"active": True}})} if tuned else {})
    if track:
        if kind == "dust":
            base["dusts"] = [found["dust"] for found in json.loads((HERE / ".work" / "driving" / f"roads-{track}.json").read_text())["kinds"] if found["dust"]]
        base |= {"track": str(PACKS / "tracks" / f"{track}.kpk"), "trackId": track, "shadow": True}
    return base | {"kart": kart, "pack": str(PACKS / "karts" / f"{kart}.kpk"), "shots": shots}, states, names


# ---- the two sides

def draw(side, names):
    folder = LOOK / side
    folder.mkdir(parents=True, exist_ok=True)
    orders = {name: order(name) for name in names if not (folder / f"{name}.png").exists()}
    waiting, shots, failed = queue.Queue(), {}, []
    for name in orders:
        waiting.put(name)
    print(f"{side}: {len(orders)} to draw", flush=True)
    if not orders:
        return

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def answer(self, body=b"", status=200):
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/next":
                return self.answer(b"" if waiting.empty() else json.dumps(orders[waiting.get()][0]).encode())
            if self.path.startswith("/states/"):
                return self.answer(orders[self.path[8:]][1])
            pack = OWN / self.path.removeprefix("/kart-client/")
            return self.answer(pack.read_bytes()) if self.path.startswith("/kart-client/driving/") and pack.is_file() else self.answer(status=404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            _, kind, name, *number = self.path.split("/")
            if kind == "shot":
                shots.setdefault(name, {})[int(number[0])] = np.frombuffer(body, np.uint8).reshape(HEIGHT, WIDTH, 4)[::-1, :, :3]
            elif kind == "ready":
                taken = shots.pop(name, {})
                Image.fromarray(np.concatenate([taken[at] for at in sorted(taken)], 0)).save(folder / f"{name}.png", compress_level=3)
                print(f"  {name}: {len(taken)} pictures", flush=True)
            else:
                shots.pop(name, None)
                failed.append(name)
                print(f"  {name} failed: {body.decode('utf-8', 'replace')[:900]}", flush=True)
            self.answer()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_address[1]}"
    if side == "web":
        script = HERE / ".work" / "effects-look.bundle.js"
        physics_scene.run(["node", HERE / "tools" / "export" / "build.mjs", web_export.GAME, physics_scene.CLIENT, HERE / "tests" / "look" / "effects.js", script])
        web_export.session("effects.js", script, {"data": address}, "done", lambda *_: None, 280)
    else:
        program = next((HERE / "Builds" / "macOS" / "KartClient.app" / "Contents" / "MacOS").iterdir())
        subprocess.run(["perl", "-e", "alarm shift; exec @ARGV", "280", str(program), "-dev-files", str(HERE), "-screen-width", "640", "-screen-height", "360", "-screen-fullscreen", "0",
                        "-logFile", str(LOOK / "native.log"), "-dev-effects", address], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server.shutdown()
    print(f"{waiting.qsize()} left, {len(failed)} failed: {' '.join(failed)}" if failed or not waiting.empty() else "all drawn", flush=True)


def pictures(name):
    sides = [LOOK / side / f"{name}.png" for side in ("web", "native")]
    if not all(path.exists() for path in sides):
        return None
    Image.MAX_IMAGE_PIXELS = None
    return [np.asarray(Image.open(path)).reshape(-1, HEIGHT, WIDTH, 3) for path in sides]


def compare(names):
    """Per picture as kart_look measures, on tracks (no empty background) only the colours of the whole picture; `block`: the worst mean difference of a block of 24 pixels."""
    rows = []
    for name in names:
        if not (both := pictures(name)):
            continue
        labels, track = order(name)[2], order(name)[0]["track"] != ""
        for at, (web, native) in enumerate(zip(*both)):
            delta = np.abs(web.astype(np.float32) - native.astype(np.float32)).mean(2)
            block = delta[:HEIGHT // 24 * 24, :WIDTH // 24 * 24].reshape(HEIGHT // 24, 24, WIDTH // 24, 24).mean((1, 3)).max()
            silhouette, colour, spots, worst = (0, delta.mean(), (delta > 40).mean(), np.percentile(delta, 99.5)) if track else measure(web, native)
            rows.append([name, at, labels[at], *(round(float(value), 4) for value in (silhouette, colour, spots, worst, block))])
    with (LOOK / "compare.csv").open("w", newline="") as file:
        csv.writer(file).writerows([["order", "shot", "moment", "silhouette", "colour", "spots", "worst", "block"], *rows])
    print(f"{len(rows)} pictures")
    for name in dict.fromkeys(row[0] for row in rows):
        table = np.array([row[3:] for row in rows if row[0] == name])
        last = max((row for row in rows if row[0] == name), key=lambda row: row[7])
        print(f"  {name:16} n {len(table):3}  median {np.round(np.median(table, 0), 3)}  max {np.round(table.max(0), 3)}  worst block: {last[1]} {last[2]}")
    return rows


def sheet(out, name, shots, cell=320):
    both, labels = pictures(name), order(name)[2]
    shots = [int(shot) for shot in shots] or list(range(len(labels)))
    across, tall = min(len(shots), 6), cell * HEIGHT // WIDTH
    page = Image.new("RGB", (across * cell, -(-len(shots) // across) * (tall * 2 + 14)), (255, 255, 255))
    for at, shot in enumerate(shots):
        x, y = at % across * cell, at // across * (tall * 2 + 14)
        ImageDraw.Draw(page).text((x + 3, y + 1), f"{shot}: {labels[shot]}", fill=(0, 0, 0))
        for row, side in enumerate(both):
            page.paste(Image.fromarray(side[shot]).resize((cell, tall), Image.LANCZOS), (x, y + 14 + row * tall))
    page.save(out)


if __name__ == "__main__":
    what, *rest = sys.argv[1:]
    if what == "sheet":
        sheet(rest[0], rest[1], rest[2:])
    elif what == "compare":
        compare(rest or sorted({path.stem for path in (LOOK / "native").glob("*.png")}))
    else:
        draw(what, rest or [str(kart) for kart in KARTS])
