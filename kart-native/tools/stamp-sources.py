#!/usr/bin/env python3
"""Records which version of the JS engine the C++ engine was ported from, and tells when they have drifted apart.

    python3 tools/stamp-sources.py <client build copy>            write ported-sources.json
    python3 tools/stamp-sources.py <client build copy> --check    list the ported sources that changed since
    ... --races                                                   the same for what only the races of kart-client run (ported-races.json)

The files of kart-train's webclone/bench (kartenv.ts, kartrl.ts, ...) are read from that folder when the build
copy sits in a kart-train checkout: train.prepare copies them next to the client sources only when a training starts.

The native engine is a hand port: a change to one of the files below changes the JS engine and not the C++ one.
kart-train (rl/native_engine.py) compares the build copy with ported-sources.json before every training and uses
the JS engine when a ported file differs. So after porting a change: run tests/run-parity.py, and when the engines
agree again, run this script to record the new versions.
"""
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAMP = HERE.parent / "ported-sources.json"
DRIVING = ("automatic-reset booster-state collision-events collision-gauges collision-geometry construct-vehicle "
           "contact-preparation continuous-motion drift-gauge frame-pipeline frame-update initial-state motion-state "
           "orientation-integration orientation-math rail-capture rail-dynamics rail-frame rail-transitions reset-runtime "
           "road-consumers slip-alignment special-road steering-tires surface-forces tachometer team-gauge track-collision "
           "vehicle-commands visual-scale wheel-probe wheel-recovery").split()
# Every file whose per-tick logic has a C++ counterpart in src/. The loaders (track files, kart tables, speed
# tiers, garage builds) are not here: tools/dump-scene.ts runs them in the JS engine itself.
PORTED = [
    *(f"src/driving/{name}.ts" for name in DRIVING),
    "src/generated/driving.js",
    "src/vehicle/frame-clock.ts", "src/vehicle/normal-race-coordinator.ts", "src/vehicle/normal-coordinator.ts",
    "src/vehicle/race-start-slots.ts",
    "src/input/driving-input.ts",
    "src/world/physics-version.ts", "src/world/static-track-surface.ts", "src/world/obstacle-surface.ts", "src/world/collision-routing.ts",
    "src/world/route.ts", "src/world/gates.ts", "src/world/route-state.ts", "src/world/route-tag.ts",
    "src/world/install.ts", "src/world/event-queue.ts", "src/world/obstacle-lifecycle.ts",
    "src/timeattack/start-grid.ts", "src/timeattack/lifecycle.ts",
    # moving obstacles: the animation sampling and the animator (src/obstacles.cpp)
    "src/resources/track-prs-animation.ts", "src/resources/moving-obstacle.ts",
    # bench/*.ts, as train.prepare copies them next to the client sources
    "kartenv.ts", "kartrl.ts", "env-server.ts", "action-space.ts", "finish-context.ts", "exceed-reward.ts",
    "reverse-guard.ts", "weak-spots.ts", "race-telemetry.ts", "no-link.ts", "ksv-reference.ts", "ray-grid.ts", "obstacle-scene.ts",
]
# What only the races of kart-client run besides, ported from the newest web client. Training never comes here and stays
# native when one of these changes; tests/multi/run.py and tests/tracks/run.py tell what a change means.
RACES = HERE.parent / "ported-races.json"
RACE_SOURCES = [
    *(f"src/multiplayer/{name}.ts" for name in ("local-race-construction", "local-race-runtime", "race-session-update", "outgoing-race-motion")),
    *(f"src/timeattack/{name}.ts" for name in ("lifecycle", "driving-loop", "driving-input-bridge", "automatic-reset", "race-reset", "start-grid",
                                               "stage-update", "stage-lifecycle", "action-dispatch", "route-surface-listener", "race-hazard-traps", "ai-race")),
    "src/driving/item-effects.ts", "src/driving/item-mode.ts", "src/driving/collision-events.ts",
    "src/item/hazard-traps.ts", "src/item/item-hazards.ts", "src/item/item-race-rules.ts",
    "src/vehicle/normal-race-coordinator.ts", "src/vehicle/remote-vehicle-motion.ts", "src/vehicle/warp-next-controller.ts",
    *(f"src/vehicle/{name}.ts" for name in ("moving-track-event", "event-geometry", "event-collision-latch", "track-event-owner")),
    *(f"src/world/{name}.ts" for name in ("physics-version", "moving-track-surface", "collision-routing", "render-lifecycle", "event-queue", "obstacle-lifecycle",
                                          "obstacle-surface", "route-state", "reset-clearance")),
    "src/world/kart-presentation-view.ts",
    "src/resources/track-prs-animation.ts", "src/resources/moving-obstacle.ts", "src/resources/billboard-orientation.ts",
]


def fingerprint(path):
    """sha256 of the file's text with Windows line ends removed; None when the file is missing."""
    try:
        return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return None


def located(client, name):
    """Where a ported source is: bench files come from webclone/bench when the build copy is in a kart-train checkout."""
    client = Path(client)
    bench = client.parent.parent / "bench"
    return bench / name if "/" not in name and (bench / "kartenv.ts").is_file() else client / name


def changed(client, stamp=STAMP, names=PORTED):
    """The ported sources of `client` that are not the versions recorded in the stamp file."""
    try:
        recorded = json.loads(Path(stamp).read_text("utf-8"))["files"]
    except (OSError, ValueError, KeyError):
        return [Path(stamp).name]
    return [name for name in names if fingerprint(located(client, name)) != recorded.get(name)]


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    client = Path(sys.argv[1])
    stamp, sources = (RACES, RACE_SOURCES) if "--races" in sys.argv[2:] else (STAMP, PORTED)
    if "--check" in sys.argv[2:]:
        names = changed(client, stamp, sources)
        print("\n".join(names) if names else "the C++ engine matches every ported JS source")
        return 1 if names else 0
    files = {name: fingerprint(located(client, name)) for name in sources}
    missing = [name for name, digest in files.items() if digest is None]
    if missing:
        raise SystemExit("these ported sources are not in the build copy (run a training's prepare first): " + ", ".join(missing))
    stamp.write_text(json.dumps({"files": files}, indent=1) + "\n", "utf-8")
    print(f"recorded {len(files)} ported sources in {stamp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
