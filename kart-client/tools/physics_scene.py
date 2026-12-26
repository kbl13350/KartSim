"""Writes the driving physics' scene files (.kns) with the web game's own loaders.

Tracks come from kart-native/tools/dump-track.ts, which runs the newest web client's track loader; karts from
dump-scene.ts, which runs the trainer's copy of the web client on one small track. Both are bundled into
kart-client/.work/, nothing is written into either web client.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = next(folder for folder in HERE.parents if (folder / "server-go").is_dir())
WORK = HERE.parent / ".work"
TRAIN = ROOT / "kart-train"
CLIENT = Path(os.environ.get("KART_CLIENT") or TRAIN / "webclone" / "KartSim-src" / "client")
# The web client that is the model for everything a player sees and drives on: its newest code. It needs no node_modules, CLIENT has them.
GAME = Path(os.environ.get("KART_GAME_CLIENT") or next(folder for folder in (
    WORK / "head" / "client", ROOT / "kart-client" / ".work" / "head" / "client", ROOT / "client") if (folder / "src").is_dir()))
NATIVE = Path(os.environ.get("KART_NATIVE") or HERE.parent.parent / "kart-native")
# The game packs are in <here>/webclone/site; the variable names another folder when kart-train's copy is behind the repository.
RESOURCES = Path(os.environ.get("KART_RESOURCE_ROOT") or TRAIN)
MODELS = threading.Lock()


def run(command, cwd=None, timeout=300):
    env = {**os.environ, "NODE_NO_WARNINGS": "1", "KART_RESOURCE_ROOT": str(RESOURCES)}
    result = subprocess.run([str(part) for part in command], cwd=cwd, timeout=timeout, capture_output=True, text=True, env=env)
    if result.returncode:
        raise RuntimeError(f"{command[0]} {command[1]}: {(result.stderr or result.stdout).strip()[-1500:]}")
    return result.stdout


def bundle(source, name):
    out = WORK / name
    run(["node", NATIVE / "tools" / "bundle.mjs", CLIENT, source, out])
    return out


def remote_karts():
    """WORK/kart-remotes.json: every kart's mass and box as an opponent, which a scene file's MULT block carries for multiplayer
    races. Takes a minute or two; made again only when the resources have another revision."""
    out = WORK / "kart-remotes.json"
    site = RESOURCES.resolve() / "webclone" / "site"
    revision = json.loads((site / "__p3553" / "resources").read_text(encoding="utf-8"))["revision"]
    try:
        if json.loads(out.read_text(encoding="utf-8"))["revision"] == revision:
            return
    except (OSError, ValueError, KeyError):
        pass
    run(["node", bundle(NATIVE / "tools" / "kart-remotes.ts", "kart-remotes.mjs"), site, out], timeout=1800)


def prepare():
    """Builds the dumpers; once, before any write() or write_tracks()."""
    if not (CLIENT / "node_modules" / "esbuild").is_dir():
        raise SystemExit(f"the web client's build copy is missing: {CLIENT} (run kart-train's setup first)")
    WORK.mkdir(exist_ok=True)
    for name in ("kart-profiles.json", "kart-builds.json"):
        link = WORK / name
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(RESOURCES.resolve() / "webclone" / "KartSim-src" / "client" / name)
    remote_karts()
    bundle(NATIVE / "tools" / "dump-scene.ts", "dump-scene.mjs")
    run(["node", NATIVE / "tools" / "bundle-head.mjs", GAME, CLIENT, NATIVE / "tools" / "dump-track.ts", WORK / "dump-track.mjs"])


def write_tracks(tracks, folder, kart_part=None, models=False):
    """Writes folder/<track>.kns for every track that can be described and returns what the dumper says of each: a dict
    of its result, or the reason why there is none. With `kart_part` (split()[1] of any scene) the files are complete
    scenes; without it they are the two parts of split() side by side, the first `head` bytes long."""
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"{tracks[0]}.kart"
    if kart_part is not None:
        part.write_bytes(kart_part)
    try:
        output = run(["node", "--max-old-space-size=6144", WORK / "dump-track.mjs", RESOURCES / "webclone" / "site", folder,
                      "-" if kart_part is None else part, ",".join(tracks), *(["models"] if models else [])], timeout=60 + 60 * len(tracks))
    except RuntimeError as error:  # one track must not take the others with it
        if len(tracks) == 1:
            return {tracks[0]: str(error)}
        half = len(tracks) // 2
        return {**write_tracks(tracks[:half], folder, kart_part, models), **write_tracks(tracks[half:], folder, kart_part, models)}
    finally:
        part.unlink(missing_ok=True)
    results = {}
    for line in output.splitlines():
        what, _, rest = line.partition(" ")
        if what in ("RESULT", "FAILED"):
            track, _, rest = rest.partition(" ")
            results[track] = rest if what == "FAILED" else dict(field.split("=", 1) for field in shlex.split(rest))
    return {track: results.get(track, "the dumper said nothing about this track") for track in tracks}


def write(track, kart, laps, out, speed=7, version="国服"):
    """The scene of a kart, on any track. Safe to run for several karts at a time. The track's model is taken from
    WORK/<track>-track.1s and written there when it is missing."""
    model = WORK / f"{track}-track.1s"
    with MODELS:
        if not model.exists():
            write_tracks([track], WORK, models=True)
            (WORK / f"{track}.kns").unlink()
    # The argument positions are bench/env-server.ts's; only track, laps, kart, booster, speed and version matter here.
    args = [""] * 31
    args[0], args[1], args[2], args[3], args[4] = str(model), str(CLIENT / "practiceV1-param.xml"), "1", "1", "eval"
    args[8], args[13], args[28], args[29], args[30] = str(laps), str(kart), "0", str(speed), version
    out.parent.mkdir(parents=True, exist_ok=True)
    result = run(["node", WORK / "dump-scene.mjs", out, *args])
    line = next(row for row in result.splitlines() if row.startswith("RESULT"))
    if " native=yes" not in line:
        raise RuntimeError(f"not supported by the C++ physics: {line}")
    return line


def split(scene):
    """A scene file's bytes as (before the kart, the kart, after the kart). A track's outer two parts fit any kart's part."""
    vehicle = scene.index(b"VEHI")
    kart = vehicle - 16  # META ends with the kart's id and the obstacles' phase
    end = scene.index(b"DESC", vehicle)
    return scene[:kart], scene[kart:end], scene[end:]
