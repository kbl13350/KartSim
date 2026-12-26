#!/usr/bin/env python3
"""Does the multiplayer comparison notice a wrong engine? Builds copies of the engine with one small mistake each, replays
kept scenarios (run.py --keep) with them and expects a difference.
  python3 tests/multi/mutants.py <work folder of run.py> [name ...]"""
import concurrent.futures, json, os, pathlib, shutil, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from compare import compare
HERE = pathlib.Path(__file__).resolve().parents[2]
MUTANTS = [  # name, file, right, wrong
    ("pair-rounding", "multi.cpp", "out->strength = js::abs(f32(b / f32(n.mass)));", "out->strength = js::abs(b / f32(n.mass));"),
    ("pair-angular-limit", "multi.cpp", "if (wireLength(x) > M)", "if (wireLength(x) > 2 * M)"),
    ("pair-order", "multi.cpp", "return a.slot < b.slot; });", "return a.slot > b.slot; });"),
    ("pair-charger-balance", "multi.cpp", "v.runtime.chargerActive && scene->chargeAntiCollideBalance != 1", "false"),
    ("framerate-factor", "multi.cpp", "clientFps < 30 ? 2", "clientFps < 30 ? 1"),
    ("start-window-early", "multi.cpp", "js::toUint32(start - 100) <= t", "js::toUint32(start - 84) <= t"),
    ("start-window-late", "multi.cpp", "js::toUint32(start + 100) >= t", "js::toUint32(start + 116) >= t"),
    ("start-window-first-ms", "multi.cpp", "js::toUint32(start - 100) <= t", "js::toUint32(start - 100) < t"),
    ("start-window-last-ms", "multi.cpp", "js::toUint32(start + 100) >= t", "js::toUint32(start + 100) > t"),
    ("reset-wait", "multi.cpp", "now > js::toUint32(start + 500)", "now > js::toUint32(start + 516)"),
    ("reset-end", "multi.cpp", "now > js::toUint32(start + 2000)", "now > js::toUint32(start + 2016)"),
    ("spin-rounding", "item_effects.cpp", "body.linearVelocity.z = f32(body.linearVelocity.z * decay);", "body.linearVelocity.z = body.linearVelocity.z * decay;"),
    ("knockback-floor", "item_effects.cpp", "js::max(kKnockbackMinimumSpeed, js::abs(forwardSpeed) * kKnockbackRestitution)", "js::abs(forwardSpeed) * kKnockbackRestitution"),
    ("shield-start", "item_effects.cpp", "js::max(escapeShieldEndMs, effect.endMs + effect.escapeImmunityMs)", "js::max(escapeShieldEndMs, clockMs + effect.escapeImmunityMs)"),
    ("reverse-merge", "item_effects.cpp", "running->mode == source.mode ? source.mode : ItemReverseMode::All", "source.mode"),
    ("after-boost", "item_effects.cpp", "effect.endMs + kEscapeBoostWindowMs", "effect.endMs + kEscapeBoostWindowMs + 16"),
    ("special-bubble", "item_effects.cpp", "(options.extendedAfterBoost\n    ? truthy(vehicle.tuning.useExtendedAfterBoosterMore)", "(options.extendedAfterBoost\n    ? true"),
    ("escape-minimum", "item_effects.cpp", "if (trap->endMs <= minimumEnd) return false;", ""),
    ("holds-together", "item_effects.cpp", "for (const ActiveItemEffect::Source& other : hold->sources) hold->endMs = js::max(hold->endMs, other.endMs);", ""),
    ("holds-over", "item_effects.cpp", "if (sources[i].endMs <= clockMs) sources.erase", "if (false) sources.erase"),
    ("pull-goes-on", "item_effects.cpp", "    resumePullState();\n    applyPull", "    applyPull"),
    ("lap-timing", "multi.cpp", "lapStartedAtMs = nowMs;", "lapStartedAtMs = nowMs + 16;"),
    ("forced-elapsed", "multi.cpp", "forcedElapsedMs = elapsedMs(finishDeadlineMs)", "forcedElapsedMs = elapsedMs(raceOverAtMs)"),
    ("results", "multi.cpp", "raceOverAtMs = js::toUint32(raceOverAtMs + 3000);", "raceOverAtMs = js::toUint32(raceOverAtMs + 3016);"),
]

def main():
    work = pathlib.Path(sys.argv[1]).resolve()
    wanted = sys.argv[2:]
    folder = work / "mutants"
    replays = []
    for scenario in sorted(work.glob("*/scenario.json")):
        s = json.loads(scenario.read_text())
        track = pathlib.Path(s["track"]).name[:-len("-track.1s")]
        for i, player in enumerate(s["players"]):
            if (scenario.parent / f"{i}.js.bin").exists():
                replays.append((scenario.parent, i, work / "scenes" / f"{track}-{player['kart']}-{s['laps']}-{s.get('speed', 7)}.kns"))
    print(f"{len(replays)} kept racers")
    def test(mutant):
        name, file, right, wrong = mutant
        here = folder / name
        shutil.rmtree(here, ignore_errors=True)
        for part in ("src", "tests/multi"): shutil.copytree(HERE / part, here / part)
        shutil.copytree(HERE.parent / "kart-client" / "native", here / "api", ignore=shutil.ignore_patterns("build"))
        source = here / "src" / file
        text = source.read_text()
        if text.count(right) != 1: return name, None, f"the text stands {text.count(right)} times in {file}"
        source.write_text(text.replace(right, wrong))
        env = dict(os.environ, KC_SOURCE='"../../api/kart_client.cpp"')
        subprocess.run(["sh", here / "tests" / "multi" / "build.sh"], check=True, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        found, first = [], ""
        for where, i, scene in replays:
            subprocess.run([here / "build" / "trace-multi", scene, where / f"{i}.script", here / "out.bin"], check=True, stdout=subprocess.DEVNULL)
            same, text = compare(where / "names.txt", where / f"{i}.js.bin", here / "out.bin", 1)
            if not same: found.append(f"{where.name}/{i}"); first = first or text.replace("\n", " ")
        shutil.rmtree(here)
        return name, found, first
    missed = 0
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for name, found, first in pool.map(test, [m for m in MUTANTS if not wanted or m[0] in wanted]):
            missed += not found
            print(f"{'noticed' if found else 'NOT NOTICED'} {name}: {len(found or [])} racers, first {(found or ['-'])[0]}: {first}"); sys.stdout.flush()
    sys.exit(1 if missed else 0)

if __name__ == "__main__": main()
