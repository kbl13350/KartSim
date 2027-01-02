#!/usr/bin/env python3
"""Runs the same races in the JS engine and in the native engine and compares every value of every tick.

    python3 tests/run-parity.py --client <client build copy> --maps village_R01,mine_R01 --kart 1587

For each map: the track file is taken from the client build copy (or extracted from the local resource mirror into
the work folder), tools/dump-scene.ts writes the scene, tests/make-actions.mjs writes a list of actions, the JS
engine (tools/trace-js.ts) and build/kart-native-env --trace each run it, and tests/parity.py compares the two.
Nothing is written into the client build copy. Exit code 0 means every compared map was identical.
"""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def run(cmd, cwd=None, check=True, env=None):
    result = subprocess.run([str(part) for part in cmd], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", env=env)
    if check and result.returncode != 0:
        raise SystemExit(f"command failed: {' '.join(str(part) for part in cmd)}\n{result.stdout}\n{result.stderr}")
    return result


def race_args(track, options):
    """The argument list of bench/env-server.ts, by position."""
    args = [track, "practiceV1-param.xml", options.races, options.seed, options.mode, options.repeat, options.max_steps,
            options.official, options.laps, options.gauge_reward, int(options.flying), options.wall_penalty, -1, options.kart,
            0, -1, -1, 0, options.wall_speed_penalty, 1, int(options.drift_guard), options.mini_boost_reward,
            options.exceed_reward, int(options.reverse_start), 0, 0, 0, 0, int(options.team), options.speed, options.version,
            options.ksv_reference, options.ksv_time_reward, options.ksv_route_reward, "", options.kart_build]
    if options.ksv_start > 0 or options.weak_start > 0:
        args.append(options.ksv_start if options.ksv_start > 0 else "")
    if options.weak_start > 0 or options.no_link:
        args.append(options.weak_start if options.weak_start > 0 else "")
    if options.no_link:
        # 禁止 Link is the slot after weakStart; the two before it are filled so that it lands in its own place.
        args += [""] * (38 - len(args))
        args.append(1)
    if options.physics_version:
        args += [""] * (39 - len(args))
        args.append(options.physics_version)
    return [str(arg) for arg in args]


def obstacle_check(work, map_id, scene, args, options, client):
    """Animates the track's moving obstacles alone in both engines and compares every value of every tick."""
    js_out, native_out = work / f"{map_id}-obstacles-js.txt", work / f"{map_id}-obstacles-native.txt"
    traced = run(["node", work / "native-obstacles.mjs", js_out, options.obstacle_ticks, *args], cwd=client, check=False)
    if traced.returncode != 0:
        return f"JS FAILED: {traced.stderr.strip().splitlines()[-1][:300] if traced.stderr.strip() else '?'}"
    native = run([options.binary, "--obstacles", native_out, options.obstacle_ticks, scene, options.physics_version or 2], cwd=client, check=False)
    if native.returncode != 0:
        return f"NATIVE ENGINE STOPPED: {native.stderr.strip()[:300]}"
    names = ["now", "down.fraction", "down.obstacle", "down.point.y", "down.normal.y", "down.velocity.x", "down.velocity.y",
             "down.velocity.z", "ahead.fraction", "ahead.obstacle", "box.overlaps", "box.hashA", "box.hashB", "triangles",
             "hashA", "hashB", "surface"]
    ticks = on_obstacle = overlaps = surfaces = 0
    with open(js_out) as js, open(native_out) as native_file:
        for js_line in js:
            a, b = js_line.split(), native_file.readline().split()
            if a != b:
                where = next((i for i in range(max(len(a), len(b))) if i >= len(a) or i >= len(b) or a[i] != b[i]), 0)
                label = names[where - 2] if 2 <= where < len(names) + 2 else f"field {where}"
                return f"FIRST DIFFERENCE at tick {a[1] if len(a) > 1 else '?'}, {label} (after {ticks} ticks that agreed)"
            ticks += 1
            on_obstacle += a[4] != "0000000000000000" or a[11] != "0000000000000000"
            overlaps += a[12] != "0000000000000000"
            surfaces += a[18] != "0000000000000000"
        if native_file.readline():
            return "the native trace has more lines than the JS trace"
    js_out.unlink()
    native_out.unlink()
    return (f"IDENTICAL: {ticks} ticks ({ticks * 16 // 1000} s of animation), {obstacles_text(traced.stdout)}; "
            f"a surface near the probe on {surfaces} ticks, a ray on an obstacle on {on_obstacle}, a box overlap on {overlaps}")


def obstacles_text(stdout):
    line = next((text for text in stdout.splitlines() if text.startswith("RESULT obstacles=")), "")
    return f"{line.split('=')[1].split()[0]} obstacles" if line else "? obstacles"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--client", required=True, help="the client build copy (kart-train/webclone/KartSim-src/client)")
    parser.add_argument("--maps", required=True, help="comma-separated track ids")
    parser.add_argument("--work", help="folder for scenes and traces (a temporary one when absent)")
    parser.add_argument("--binary", default=str(ROOT / "build" / "kart-native-env"))
    parser.add_argument("--kart", type=int, default=1587)
    parser.add_argument("--kart-build", default="")
    parser.add_argument("--races", type=int, default=4)
    parser.add_argument("--decisions", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--action-seed", type=int, default=1)
    parser.add_argument("--style", default="mixed", choices=["mixed", "forward"])
    parser.add_argument("--mode", default="train", choices=["train", "eval"])
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=1000)
    parser.add_argument("--official", type=float, default=0.25)
    parser.add_argument("--laps", type=int, default=2)
    parser.add_argument("--gauge-reward", type=float, default=100)
    parser.add_argument("--flying", action="store_true", help="practice starts begin moving with boosters in stock")
    parser.add_argument("--wall-penalty", type=float, default=10)
    parser.add_argument("--wall-speed-penalty", type=float, default=10)
    parser.add_argument("--drift-guard", action="store_true")
    parser.add_argument("--mini-boost-reward", type=float, default=50)
    parser.add_argument("--exceed-reward", type=float, default=10)
    parser.add_argument("--reverse-start", action="store_true")
    parser.add_argument("--team", action="store_true", help="team race (组队): the team booster gauge is on")
    parser.add_argument("--speed", type=int, default=7)
    parser.add_argument("--version", default="国服")
    parser.add_argument("--ksv-reference", default="")
    parser.add_argument("--ksv-time-reward", type=float, default=0)
    parser.add_argument("--ksv-route-reward", type=float, default=0)
    parser.add_argument("--ksv-start", type=float, default=0)
    parser.add_argument("--weak-start", type=float, default=0)
    parser.add_argument("--physics-version", choices=(1, 2), type=int, help="force legacy or current ray tests in both engines")
    parser.add_argument("--no-link", action="store_true", help="禁止 Link: the drift key of a Link start is not pressed")
    parser.add_argument("--coverage", action="store_true", help="also print what the races exercised")
    parser.add_argument("--obstacle-ticks", type=int, default=0,
                        help="on a track with moving obstacles, also animate them alone for this many ticks in both engines")
    options = parser.parse_args()

    client = Path(options.client).resolve()
    # Track files extracted into the work folder are away from the resource mirror; rail-config.ts and
    # rho-extract.ts find it through this variable (the folder that holds webclone/site).
    if "KART_RESOURCE_ROOT" not in os.environ and (client.parent.parent / "site").is_dir():
        os.environ["KART_RESOURCE_ROOT"] = str(client.parent.parent.parent)
    work = Path(options.work).resolve() if options.work else Path(tempfile.mkdtemp(prefix="kart-parity-"))
    (work / "tracks").mkdir(parents=True, exist_ok=True)
    for tool, out in (("dump-scene.ts", "native-dump.mjs"), ("trace-js.ts", "native-trace.mjs"),
                      ("trace-obstacles.ts", "native-obstacles.mjs")):
        run(["node", ROOT / "tools" / "bundle.mjs", client, ROOT / "tools" / tool, work / out])
    for name in ("kart-profiles.json", "kart-builds.json"):
        link = work / name
        if not link.exists() and (client / name).exists():
            os.symlink(client / name, link)
    actions = work / f"actions-{options.decisions}x{options.races}-{options.action_seed}-{options.style}.bin"
    run(["node", HERE / "make-actions.mjs", actions, options.decisions, options.races, options.action_seed, options.style])

    failed = skipped = identical = 0
    for map_id in [name.strip() for name in options.maps.split(",") if name.strip()]:
        track = client / f"{map_id}-track.1s"
        if not track.exists():
            track = work / "tracks" / f"{map_id}-track.1s"
            if not track.exists():
                extracted = run(["node", "rho-extract.mjs", map_id, "track.1s", track], cwd=client, check=False)
                if extracted.returncode != 0 or not track.exists():
                    print(f"{map_id}: SKIPPED, no track file ({(extracted.stdout + extracted.stderr).strip()[:160]})", flush=True)
                    skipped += 1
                    continue
        args = race_args(track, options)
        scene = work / f"{map_id}.kns"
        dumped = run(["node", work / "native-dump.mjs", scene, *args], cwd=client, check=False)
        line = next((text for text in dumped.stdout.splitlines() if text.startswith("RESULT")), "")
        if dumped.returncode != 0 or not line:
            reason = (dumped.stderr.strip().splitlines() or ["?"])
            reason = next((text for text in reason if "Error" in text), reason[-1])
            print(f"{map_id}: SKIPPED, the JS engine does not load it ({reason[:200]})", flush=True)
            skipped += 1
            continue
        features = " ".join(part for part in line.split() if part.split("=")[0] in ("triangles", "roadSurfaces", "railDescriptors", "routeSurfaces"))
        if "native=yes" not in line:
            print(f"{map_id}: SKIPPED, needs the JS engine: {line.split('native=', 1)[1]} [{features}]", flush=True)
            skipped += 1
            continue
        obstacles = next((int(part.split("=")[1]) for part in line.split() if part.startswith("obstacles=")), 0)
        if options.obstacle_ticks > 0 and obstacles > 0:
            verdict = obstacle_check(work, map_id, scene, args, options, client)
            print(f"{map_id}: obstacles alone: {verdict}", flush=True)
            if not verdict.startswith("IDENTICAL"):
                failed += 1
                continue
        js_trace, native_trace = work / f"{map_id}-js.txt", work / f"{map_id}-native.txt"
        traced = run(["node", work / "native-trace.mjs", js_trace, actions, *args], cwd=client, check=False)
        if traced.returncode != 0:
            print(f"{map_id}: JS TRACE FAILED: {traced.stderr.strip().splitlines()[-1][:300] if traced.stderr.strip() else '?'}", flush=True)
            failed += 1
            continue
        native = run([options.binary, "--trace", native_trace, actions, scene, *args], cwd=client, check=False)
        if native.returncode != 0:
            print(f"{map_id}: NATIVE ENGINE STOPPED: {native.stderr.strip()[:300]} [{features}]", flush=True)
            failed += 1
            continue
        verdict = run([sys.executable, HERE / "parity.py", js_trace, native_trace], check=False)
        text = verdict.stdout.strip().splitlines()
        print(f"{map_id}: {text[0] if text else '?'} [{features}]", flush=True)
        for extra in text[1:]:
            print(f"    {extra}", flush=True)
        if options.coverage:
            for extra in run([sys.executable, HERE / "coverage.py", js_trace]).stdout.strip().splitlines():
                print(f"    {extra}", flush=True)
        if verdict.returncode == 0:
            identical += 1
            js_trace.unlink()
            native_trace.unlink()
        else:
            failed += 1
    print(f"SUMMARY identical={identical} different={failed} skipped={skipped} work={work}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
