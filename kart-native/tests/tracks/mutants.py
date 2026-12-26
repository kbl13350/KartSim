#!/usr/bin/env python3
"""Does the comparison of the tracks notice a wrong engine? Copies of trace-track with one small mistake each replay the web's
runs that run.py has stored, until one of them differs.
  python3 tests/tracks/mutants.py <work folder of run.py> [--content <client's packs, if run.py had them>] [--tracks a,b*] [--only name,name*] [--jobs 2]"""
import argparse, concurrent.futures, fnmatch, importlib.util, json, os, pathlib, shutil, subprocess, sys, zlib

# Under a name of its own: run.py takes something from tests/multi/run.py.
spec = importlib.util.spec_from_file_location("tracks_run", pathlib.Path(__file__).resolve().with_name("run.py"))
tracks_run = importlib.util.module_from_spec(spec); spec.loader.exec_module(tracks_run)
HERE, compare, karts_of, unpack = tracks_run.HERE, tracks_run.compare, tracks_run.karts_of, tracks_run.unpack

# Few tracks that have everything between them; the first ones notice most. A trap crossed between two frames is tests/traps'.
TRACKS = "nemo_R01,panda_R02,abyss_I02,abyss_R01,factory_I02_old,tomb_I11,fairy_I01,nemo_R03,ice_R01_wtf,northeu_I07,panda_S01,village_C005,camelot_I01,gold_I04,abyss_I03,fengshen_R02"
MUTANTS = [  # name, file, right, wrong
    ("road-normal", "moving.cpp", "f32(cross.x * inverse)", "f32(cross.x / length)"),
    ("road-velocity", "moving.cpp", "f32(f32(way.x * thousand) / span)", "f32(way.x * f32(thousand / span))"),
    ("road-third", "moving.cpp", "f32(0.3333300054)", "f32(1.0 / 3)"),
    ("road-nearest", "moving.cpp", "fraction > bestFraction) continue;", "fraction >= bestFraction) continue;"),
    ("road-restart", "moving.cpp", "    triangle.surfaceVelocity = vec(0, 0, 0);\n", ""),
    ("road-side", "moving.cpp", "hit.surfaceVelocity = triangle.surfaceVelocity;", "hit.surfaceVelocity = vec(0, 0, 0);"),
    ("event-rest", "events.cpp", "if (js::toUint32(now - state.anchor) <= 3000) return;", "if (js::toUint32(now - state.anchor) <= 3016) return;"),
    ("event-first-rest", "events.cpp", "if (js::toUint32(now - state.residue) <= 3000) return;", "if (js::toUint32(now - state.residue) <= 2984) return;"),
    ("event-far", "events.cpp", ">= 333) return false;", ">= 350) return false;"),
    ("event-radius", "events.cpp", "radiusThreshold(state.radius, 10)", "radiusThreshold(state.radius, 0)"),
    ("event-again", "events.cpp", "if (js::toUint32(now - start) < duration) return false;", "if (false) return false;"),
    ("scene-late", "motion.cpp", "  if (!roads.empty()) roads.update(nowMs, matrices.data());\n", "  draw(nowMs);\n  if (!roads.empty()) roads.update(nowMs, matrices.data());\n"),
    ("camera", "obstacles.cpp", "{ -camera.right.x, -camera.right.y, -camera.right.z }", "camera.right"),
    ("warp-freeze", "warp.cpp", "phase == 1 && elapsed >= 500", "phase == 1 && elapsed >= 516"),
    ("warp-teleport", "warp.cpp", "phase == 3 && elapsed >= 3000", "phase == 3 && elapsed >= 3016"),
    ("warp-motion", "warp.cpp", "actions.items[0].clearMotion = true;", "actions.items[0].clearMotion = false;"),
    ("warp-end", "warp.cpp", "elapsed >= FINISH_MS && !finishNotified", "elapsed >= FINISH_MS + 16 && !finishNotified"),
    ("warp-blink", "warp.cpp", "js::floor(elapsed / 100), 2) == 0", "js::floor(elapsed / 100), 2) == 1"),
    ("warp-bars", "warp.cpp", "1 - (elapsed - FINISH_MS) / FADE_MS", "(FINISH_MS + FADE_MS - elapsed) / FADE_MS"),
    ("fairy-end", "warp.cpp", "if (elapsed > config->outTime)", "if (elapsed > config->outTime + 16)"),
    ("trap-immune", "traps.cpp", "canTrigger && !effects.immune()", "canTrigger"),
    ("trap-leave", "traps.cpp", "    entry.inside = inside;\n    if (!entered || !allowed) continue;", "    if (!entered || !allowed) continue;\n    entry.inside = inside;"),
    ("trap-axes", "traps.cpp", "vec(x, z, -y)", "vec(x, z, y)"),
    ("solo-grid", "solo.cpp", "f32(f32(slot & 1 ? -((slot >> 1) + 1) : slot >> 1) * f32(2))", "f32(f32(slot & 1 ? -((slot >> 1) + 1) : slot >> 1) * f32(1.5))"),
    ("solo-rests", "solo.cpp", "  if (restsNow()) synchronizeVehicleClock(v, frameClock);\n  else run();", "  run();"),
    ("solo-escape", "solo.cpp", "options.keysEscape && racing()", "racing()"),
    ("solo-results", "solo.cpp", "now > js::toUint32(finishAtMs + 3000)", "now > js::toUint32(finishAtMs + 3016)"),
    ("solo-early", "solo.cpp", "startAtMs - keys[next].beforeMs <= now", "startAtMs - keys[next].beforeMs <= now + tickMs"),
    ("solo-arms", "solo.cpp", "  setVehicleDualBoostAuto(v, options", "  if (!options.autoDualBoost) setVehicleDualBoostAuto(v, options"),
    ("player-speed", "kart_client.cpp", "js::hypot(v.state.vx, v.state.vy, v.state.vz)", "js::hypot(v.body.linearVelocity.x, v.body.linearVelocity.y, v.body.linearVelocity.z)"),
    ("player-crash", "kart_client.cpp", "  rt.strongLateralCollision = false;", "  //"),
    ("player-finish", "kart_client.cpp", "solo.finishElapsedMs - r.scene.tickMs", "solo.finishElapsedMs"),
    ("route-back", "world.cpp", "f32(completedDistance - s.sections[to].length)", "f32(completedDistance - s.sections[from].length)"),
    ("route-two", "world.cpp", "          if (following[i].section == sectionIndex) continue;\n", ""),
    ("route-beside", "world.cpp", "        rejectOutsideSegment(physicsDot(fromEnd, fromEnd), end.up, fromEnd);\n", ""),
    ("route-ahead", "world.cpp", "f32(f32(localDistance - precedingDistance) / segmentLength)", "f32((localDistance - precedingDistance) / segmentLength)"),
    ("reset-height", "multi.cpp", "    position = plus(position, times(spot.up, ground - start));\n", ""),
    ("reset-step", "multi.cpp", "js::abs(ground - start) > kGroundStep", "js::abs(ground - start) > kGroundStep * 2"),
    ("multi-clock", "multi.cpp", "  motion.reset(sceneAnchor);", "  motion.reset(frameClock);"),
    ("obstacle-speed", "driving_contact.cpp", "subtracted(velocity, scaled(motion, 1.6180000305175781))", "subtracted(velocity, scaled(motion, 1.618))"),
    ("obstacle-hard", "driving_contact.cpp", "if (obstacle.pressMode == 1) {", "if (obstacle.pressMode == 3) {"),
    ("obstacle-down", "driving_contact.cpp", "motion.x < f32(0.01) && motion.z == 0", "motion.x < f32(0.01) && motion.z != 0"),
    ("obstacle-sides", "driving_contact.cpp", "positiveDirection && negativeDirection && vehicleVisualScaleMode", "positiveDirection && vehicleVisualScaleMode"),
    ("obstacle-eight", "obstacles.cpp", "registered < 8) {", "registered < 9) {"),
    ("room-keys", "kart_client.cpp", "    const int count = edgesOf(of(race).multiKeys, keys, events);\n    multi", "    const int count = edgesOf(of(race).multiKeys, keys, events);\n    std::reverse(events, events + count);\n    multi"),
    ("room-clock", "kart_client.cpp", "out->lapStartMs = multi->timedLap != 0 ?", "out->lapStartMs = multi->timedLap > 1 ?"),
    ("room-hits", "multi.cpp", "kartHits |= 1u << remote.slot;", "kartHits |= 2u << remote.slot;"),
    ("room-countdown", "kart_client.cpp", "  out->countdownStep = multi->lifecycle.countdownStep;\n", ""),
    ("room-full-age", "kart_client.cpp", "multi->hasTeamGaugeFull ? since(multi->teamGaugeFullAtMs) : -1", "since(multi->teamGaugeFullAtMs)"),
    ("slip-spin", "driving_tires.cpp", "        runtime.driftLifecycleB44 = f32(0.5);", "        runtime.driftLifecycleB44 = f32(0.4);"),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work"); ap.add_argument("--content"); ap.add_argument("--tracks", default=TRACKS); ap.add_argument("--only", default="*"); ap.add_argument("--jobs", type=int, default=2)
    args = ap.parse_args()
    work = pathlib.Path(args.work).resolve()
    web, folder = work / "web", work / "mutants"
    shutil.rmtree(folder, ignore_errors=True)
    scenes = max((path for path in (work / "scenes").iterdir() if path.is_dir()), key=lambda path: (len(list(path.glob("*.kns"))), path.stat().st_mtime))
    shape = (folder / "whole" / "kart-native", folder / "whole" / "kart-client" / "native")
    for part in ("src", "tests"): shutil.copytree(HERE / part, shape[0] / part)
    shutil.copytree(HERE.parent / "kart-client" / "native", shape[1], ignore=shutil.ignore_patterns("build"))
    flags = [f"-I{shape[0] / 'src'}", *"-std=c++17 -O2 -ffp-contract=off -fno-fast-math".split()]
    build = lambda *rest: subprocess.run([os.environ.get("CXX", "clang++"), *flags, *map(str, rest)], check=True)

    replays = {}
    for pattern in args.tracks.split(","):
        for file in sorted(web.glob("*.json")):
            found = json.loads(file.read_text()); job = found["job"]
            if "ticks" in found["info"] and fnmatch.fnmatch(job["track"], pattern) and (scenes / f"{job['track']}.kns").exists():
                for i, kart in enumerate(karts_of(job)): replays.setdefault(f"{job['name']}.{i}", (job, i, kart))
    print(f"{len(replays)} stored karts")

    sources = [path for path in sorted((shape[0] / "src").glob("*.cpp")) if path.name not in ("server.cpp", "rl.cpp")] + [shape[0] / "tests" / "tracks" / "trace_track.cpp"]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool: list(pool.map(lambda path: build("-c", "-o", folder / f"{path.stem}.o", path), sources))

    def replay(program, here, job, i, kart):
        """Unpacked for each: all of them together are some gigabytes."""
        here.mkdir(exist_ok=True)
        whole, said, names = (scenes / f"{job['track']}.kns").read_bytes(), (scenes / f"{job['track']}.txt").read_text(), web / f"{job['name']}.names"
        head = int(said.split(" head=")[1].split()[0])
        (here / "scene.kns").write_bytes(whole[:head] + tracks_run.part_of(job, kart, work / "scenes", args.content) + whole[head:])
        tracks_run.parts_beside(job, work / "scenes", here)
        (here / "script").write_bytes(zlib.decompress((web / f"{job['name']}.{i}.script").read_bytes()))
        (here / "js.bin").write_bytes(unpack((web / f"{job['name']}.{i}.rows").read_bytes(), 8 * len(names.read_text().split())))
        ran = subprocess.run([program, tracks_run.program_mode(job), here / "scene.kns", here / "script", here / "cpp.bin"], capture_output=True, text=True)
        return (False, f"it stopped ({ran.returncode})") if ran.returncode else compare(names, here / "js.bin", here / "cpp.bin")

    def test(mutant):
        name, file, right, wrong = mutant
        plugin = file == "kart_client.cpp"
        if file:
            text = ((shape[1] if plugin else shape[0] / "src") / file).read_text()
            if text.count(right) != 1: return name, f"FAILED, its text stands {text.count(right)} times in {file}"
            # Beside the right one, for its #include lines.
            changed = (shape[1] if plugin else shape[0] / "src") / f"{name}.{file}"; changed.write_text(text.replace(right, wrong))
            if plugin: build("-c", "-o", folder / f"{name}.o", f'-DKC_SOURCE="{changed}"', shape[0] / "tests" / "tracks" / "trace_track.cpp")
            else: build("-c", "-o", folder / f"{name}.o", changed)
        program, here = folder / name, folder / f"{name}.run"
        build("-o", program, *[folder / (f"{name}.o" if path.name == ("trace_track.cpp" if plugin else file) else f"{path.stem}.o") for path in sources])
        noticed = None
        # The right engine need not go through everything here: run.py does.
        for run, kart in list(replays.items())[:None if file else 12]:
            same, text = replay(program, here, *kart)
            if not same: noticed = f"{run}: " + " ".join(text.split("\n")[:2]); break
        shutil.rmtree(here, ignore_errors=True)
        return name, noticed

    name, noticed = test(("right", None, None, None))
    if noticed: print(f"the right engine differs already in {noticed}"); return 1
    bad = 0
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for name, noticed in pool.map(test, [mutant for mutant in MUTANTS if any(fnmatch.fnmatch(mutant[0], one) for one in args.only.split(","))]):
            wrong = noticed is None or noticed.startswith("FAILED"); bad += wrong
            print(f"{name}: {'NOT NOTICED' if noticed is None else noticed}", flush=True)
    shutil.rmtree(folder)
    return bool(bad)


if __name__ == "__main__": sys.exit(main())
