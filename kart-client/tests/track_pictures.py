"""Pictures of every track from the web client and from the native one, seen by the same cameras, and how far they differ.

    python3 tests/track_pictures.py web [ids]        the web client's pictures and the cameras   (.work/tracks/web, cameras)
    python3 tests/track_pictures.py web-close ids    close to what moves, turns to the camera or has an outline (web-close, cameras-close)
    python3 tests/track_pictures.py native-close ids the Mac client's of those                   (.work/tracks/native-close)
    python3 tests/track_pictures.py native-flat ids  the Mac client's with the web's blur at flat angles (.work/tracks/native-flat)
    python3 tests/track_pictures.py native [ids]     the Mac client's with the same cameras      (.work/tracks/native)

What is there already is not made again unless its id is given. Then tests/track_measure.py compares them.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import physics_scene  # noqa: E402
import web_export  # noqa: E402

OUT = HERE.parent / ".work" / "tracks"
CONTENT = physics_scene.ROOT / "kart-client" / "Content" / "tracks"
OWN = Path(os.environ.get("KART_TRACKS") or HERE.parent / ".work" / "Content" / "tracks")  # packs exported anew stand before the others
APP, NATIVE = Path(os.environ.get("KART_APP") or HERE.parent / "Builds" / "macOS" / "KartClient.app"), OUT / "native"
CHUNK = {"web": 12, "native": 40}
ADDRESS = os.environ.get("KART_PACKS")  # a server of tools/serve_content.py: then the items on carriers are in the native pictures too


def page():
    script = OUT / "web.bundle.js"
    physics_scene.run(["node", physics_scene.HERE / "export" / "build.mjs", physics_scene.GAME, physics_scene.CLIENT, HERE / "tracks" / "web.js", script])
    return script


def web(ids, folder="web", more={}):
    script, failures = page(), OUT / "web-failed.json"
    failed = json.loads(failures.read_text("utf-8")) if failures.exists() else {}

    def receive(name, body):
        kind, _, rest = name.partition("/")
        if kind == "picture":
            path = OUT / folder / f"{rest}.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        elif kind == "track":
            (OUT / folder.replace("web", "cameras") / f"{rest}.json").write_bytes(body)
            waiting.remove(rest)
            failed.pop(rest, None)
        elif kind == "failed":
            waiting.remove(rest)
            failed[rest] = body.decode("utf-8", "replace")[:800]
            print(f"  {rest}: {failed[rest][:200]}", flush=True)
        elif kind == "info":
            print(rest, body.decode(), flush=True)

    todo = list(ids)
    while todo:
        waiting, todo = todo[:CHUNK["web"]], todo[CHUNK["web"]:]
        begun = time.time()
        try:
            web_export.session("web.js", script, {"list": ",".join(waiting), **more}, "done", receive, 240)
        except RuntimeError as error:
            if waiting:
                failed[waiting[0]] = str(error)[:800]
                print(f"  {waiting[0]}: {error}", flush=True)
                todo = waiting[1:] + todo
        failures.write_text(json.dumps(failed, ensure_ascii=False, indent=1), "utf-8")
        print(f"web: {len(todo)} left, {time.time() - begun:.0f} s", flush=True)


def native(ids, kind=""):
    folder, cameras = OUT / f"native{kind}", OUT / ("cameras-close" if kind == "-close" else "cameras")
    app = next((APP / "Contents" / "MacOS").iterdir())
    for at in range(0, len(ids), CHUNK["native"]):
        some, begun = ids[at:at + CHUNK["native"]], time.time()
        jobs = [f"{next(path for path in (OWN / f'{one}.kpk', CONTENT / f'{one}.kpk') if path.exists())}\t{cameras / f'{one}.json'}\t{folder / one}" for one in some]
        listing = OUT / f"{folder.name}-jobs.txt"
        listing.write_text("\n".join(jobs), "utf-8")
        log = OUT / f"{folder.name}.log"
        try:
            subprocess.run([app, "-dev-files", str(HERE.parent), "-batchmode", "-logFile", log, "-dev-tracks", listing, *(["-dev-flat"] if kind == "-flat" else []), *(["-dev-address", ADDRESS] if ADDRESS else [])], timeout=60 + 30 * len(some), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            print("  the client hung", flush=True)
        with (OUT / f"{folder.name}-times.txt").open("a", encoding="utf-8") as times:
            for line in log.read_text("utf-8", "replace").splitlines():
                if line.startswith("Dev track "):
                    times.write(line[10:] + "\n")
                elif line.startswith("Dev warp "):
                    print("  " + line, flush=True)
                elif "Exception" in line:
                    print("  " + line, flush=True)
        print(f"native: {max(0, len(ids) - at - len(some))} left, {time.time() - begun:.0f} s", flush=True)


def main():
    side, named = sys.argv[1], sys.argv[2:]
    for folder in (OUT / "web", OUT / "cameras", OUT / "cameras-close", NATIVE):
        folder.mkdir(parents=True, exist_ok=True)
    everything = sorted(path.stem for path in CONTENT.glob("*.kpk"))
    if side == "web":
        web(named or [one for one in everything if not (OUT / "cameras" / f"{one}.json").exists()])
    elif side == "web-close":
        web(named, side, {"close": 1})
    elif side in ("native-close", "native-flat"):
        native(named, side.removeprefix("native"))
    else:
        have = [one for one in named or everything if (OUT / "cameras" / f"{one}.json").exists()]
        native([one for one in have if named or not (NATIVE / one / "done.txt").exists()])


if __name__ == "__main__":
    os.nice(5)
    main()
