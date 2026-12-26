#!/usr/bin/env python3
"""Multiplayer parity: the web client's own race code against the plugin, tick by tick, every value as raw bits.
  python3 tests/multi/run.py --client <build copy>/client --profiles <folder with kart-profiles.json, kart-builds.json,
      kart-remotes.json> [--only name,name*] [--jobs 4] [--work <folder>] [--quick] [--keep name,name*]
Every scenario is one race of several karts. tools/trace-multi.ts plays it with ActiveRaceCoordinator, RemoteFleet and the
motion packets; build/trace-multi (tests/multi/build.sh) replays each racer through the C interface. A track without a
model in the client copy is made with its rho-extract.mjs into --tracks. The races with items need a client with
the item effects of b2e55a8 or later; over the newest web client they run by tests/tracks/run.py --modes items. KART_RESOURCE_ROOT names the folder with the game
packs (<it>/webclone/site), as for the dumper."""
import argparse, concurrent.futures, fnmatch, json, os, pathlib, subprocess, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from compare import compare

HERE = pathlib.Path(__file__).resolve().parents[2]
EXPOSED = ("generated/world.js:activeRaceCoordinatorDependencies,localRaceControllerDependencies,localRaceConstructionDependencies;"
           "generated/library.js:vh")
CAR, CAR2, WIDE, BIKE, BIKE2 = 1587, 1450, 1, 146, 353


def scenarios(profiles):
    out = []
    def add(name, track, players, **more):
        out.append(dict({"name": name, "track": track, "laps": 2, "ticks": 5000, "seed": len(out) + 11,
                         "players": [p if isinstance(p, dict) else {"kart": p} for p in players]}, **more))
    ram = lambda *karts: [{"kart": k, "style": "ram"} for k in karts]
    pack = lambda *karts: [{"kart": k, "style": "pack"} for k in karts]
    wild = lambda *karts: [{"kart": k, "style": "wild"} for k in karts]
    # b) karts driven into each other, 64 ms packets
    add("ram-2", "village_R01", ram(CAR, CAR))
    add("ram-4", "village_R01", ram(CAR, WIDE, BIKE, CAR2))
    add("ram-8", "village_R01", ram(CAR, CAR, CAR2, BIKE) + wild(CAR, WIDE, BIKE2, CAR2), ticks=4000)
    add("ram-desert", "desert_I05", ram(CAR, CAR2, BIKE) + [{"kart": WIDE, "style": "stop"}], latency=[60, 260], loss=0.1)
    add("ram-rails", "mine_R01", ram(CAR, CAR2) + [CAR, BIKE])
    add("ram-obstacles", "world_R06", ram(CAR, WIDE, BIKE) + [CAR2])
    add("ram-framerate", "village_R01", pack(CAR, CAR2, BIKE, CAR, CAR2) + ram(BIKE), adjustCollision=True)
    # With infinite boosters the chargers run most of the time; 1527 and 1566 then push nobody (balance 0), 1525 and 1587 less.
    add("ram-charger", "village_R01", pack(CAR, 1525, 1527, 1566) + ram(CAR, 1525), speed=4)
    # c) the driving scales, team gauge and team booster
    add("team", "village_R01", [CAR, CAR] + ram(CAR2, BIKE), team=True)
    add("team-desert", "desert_I05", [CAR, CAR2, BIKE] + wild(CAR), team=True, latency=[40, 200])
    add("team-infinite", "village_R01", [CAR, CAR2] + ram(CAR, BIKE), team=True, speed=4)
    add("solo-infinite", "village_R01", [CAR, CAR2] + ram(CAR), speed=4)
    add("slow-speed", "village_R01", [CAR, CAR2] + ram(BIKE), speed=1)
    # d) every item effect
    for kart, word in ((CAR, "car"), (BIKE, "bike")):
        add(f"items-each-{word}", "village_R01", [kart, {"kart": kart, "petId": 0}], items=True, effects="each", ticks=9000)
        add(f"items-mixed-{word}", "village_R01", [kart, kart] + ram(kart), items=True, effects="mixed")
    add("items-team", "desert_I05", [CAR, BIKE] + ram(CAR2, WIDE), items=True, team=True, effects="mixed")
    add("items-obstacles", "world_R06", [CAR, BIKE] + ram(CAR2), items=True, effects="mixed")
    add("items-rails", "mine_R01", [CAR2, BIKE2] + wild(CAR), items=True, effects="mixed")
    add("items-resets", "village_R01", [CAR, BIKE] + ram(CAR), items=True, effects="mixed", resetEvery=9000, cancelEvery=9000)
    add("hazards", "village_R01", [{"kart": CAR, "hazards": True}, {"kart": BIKE, "hazards": True, "style": "ram"}], effects="mixed")
    add("items-crush", "factory_I07", [CAR, BIKE, CAR2, CAR, BIKE, CAR2], items=True, effects="mixed", crushEvery=6000)
    # e) resets, start, finish, clocks
    add("resets", "village_R01", [CAR, BIKE] + ram(CAR2), resetEvery=5000, cancelEvery=12000)
    add("resets-desert", "desert_I05", [CAR, BIKE] + ram(CAR2), resetEvery=5000)
    add("resets-rails", "mine_R01", [CAR, BIKE, CAR2], resetEvery=4000)
    add("resets-obstacles", "world_R06", [CAR, BIKE, CAR2], resetEvery=4000)
    # Up to 2^32 ms, across 2^31; the web client's own RemoteFleet stops with an error when its clock passes 2^32.
    clocks = [0.37, 2147483648 - 90000, 4294967296 - 400000 - 0.25, 777777.625]
    add("clocks", "village_R01", [{"kart": CAR, "clockOffset": c, "style": "ram"} for c in clocks], resetEvery=9000)
    # 11 moments of pressing forward around the start window (GO -100 to +100 ms), with ticks exactly on its edges and beside them.
    for i, after in enumerate([6316, 6308, 6309, 6307, 6315, 6317, 6300, 6312]):
        add(f"start-{i}", "village_R01", [CAR, BIKE, CAR2, WIDE, CAR, CAR2], ticks=700, seed=100 + i, items=i % 2 == 1, startAfter=after,
            startPresses=True)
    add("finish", "village_R01", [CAR, CAR2] + ram(CAR), laps=1, ticks=9000, finishWindow=10000)
    add("finish-team", "desert_I05", [CAR, CAR2, BIKE], laps=1, ticks=9000, team=True, finishWindow=3000)
    add("finish-items", "village_R01", [CAR, BIKE], laps=1, ticks=14000, items=True, effects="mixed", calm=14, finishWindow=4000)
    add("finish-laps", "village_R01", [CAR, CAR2], laps=2, ticks=13000, finishWindow=10000)
    # A racer who only hears of the start when it is near or over.
    add("late-start", "village_R01", [CAR, BIKE, CAR2], ticks=2000, startAfter=1500)
    add("late-start-items", "desert_I05", [CAR, BIKE], ticks=2000, startAfter=-4000, items=True, effects="mixed")
    # Other karts: charger (with its own collision balance), exceed, transforming, item karts, and a spread over all of them.
    add("karts-charger", "village_R01", ram(1566, 1527, 1525, 56498), ticks=8000)
    add("karts-special", "desert_I05", ram(56460, 55880, 56288, 56342), team=True)
    add("karts-items", "village_R01", ram(56432, 56436, 56439, 56300, 55451), items=True, effects="mixed")
    spread = [150, 230, 430, 647, 853, 1011, 1192, 1332, 1610, 50376, 51479, 52001, 53007, 54100, 55098, 55363, 55622, 56013]
    known = json.loads((pathlib.Path(profiles) / "kart-remotes.json").read_text())["karts"]
    ids = sorted(int(k) for k in known)
    spread = [min(ids, key=lambda k: abs(k - wanted)) for wanted in spread]
    for i in range(3):
        add(f"karts-{i}", ["village_R01", "desert_I05", "mine_R01"][i], ram(*spread[i * 6:i * 6 + 6]), ticks=3000,
            items=i == 1, team=i == 2, effects="mixed" if i == 1 else None)
    # Other tracks (made with rho-extract when the client copy has no model).
    for i, track in enumerate(["desert_I11", "china_I08", "forest_I01", "ice_I01", "gold_I04", "factory_I07"]):
        add(f"track-{track}", track, ram(CAR, BIKE) + [CAR2], ticks=4000, items=i % 2 == 1, team=i % 3 == 2,
            effects="mixed" if i % 2 else None, resetEvery=12000)
    # Karts that boost after every bubble, also the special ones (useExtendedAfterBoosterMore), beside one that does not.
    add("items-bubbles", "village_R01", [1409, 1345, CAR] + ram(1409), items=True, effects="mixed", ticks=8000)
    return out


def kinds():
    """Races of the other rooms' games (trace-multi.ts `kind`); they need the newest web client: tests/tracks/run.py --modes kinds."""
    out = []
    def add(kind, track, players, name="", **more):
        out.append(dict({"name": f"{kind}{name}", "kind": kind, "track": track, "laps": 0, "ticks": 5000, "seed": len(out) + 211, "players": players}, **more))
    ram = lambda *karts, **more: [dict({"kart": k, "style": "ram"}, **more) for k in karts]
    plain = lambda *karts: [{"kart": k} for k in karts]
    add("grip", "village_R01", plain(CAR, BIKE) + ram(CAR2))
    add("grip", "desert_I05", plain(CAR, WIDE) + ram(CAR, BIKE2), "-team", team=True, resetEvery=9000)
    add("grip", "mine_R01", plain(CAR2, 1566) + ram(CAR), "-rails", speed=4)
    add("shadow", "village_R01", plain(CAR) + ram(CAR2, BIKE), resetEvery=9000)
    add("shadow", "desert_I05", plain(CAR, BIKE) + ram(CAR2, WIDE), "-team", team=True)
    add("giant", "village_R01", ram(CAR, CAR2, BIKE, WIDE), ticks=11000)
    add("giant", "desert_I05", ram(CAR, CAR, CAR2) + plain(BIKE), "-resets", ticks=9000, resetEvery=9000, latency=[60, 260], loss=0.1)
    add("giant", "village_R01", ram(CAR, CAR2), "-end", ticks=4000, endAfter=40000)
    add("roadblock", "village_R01", plain(1137) + ram(CAR, CAR2, BIKE, WIDE), resetEvery=7000)
    add("roadblock", "desert_I05", plain(1137) + ram(CAR, CAR, CAR2, BIKE), "-end", ticks=4000, endAfter=30000)
    add("brawl", "village_R01", [dict(kart=k, slot=slot, style=style) for k, slot, style in ((CAR, 0, "ram"), (CAR2, 9, "ram"), (BIKE, 23, ""), (WIDE, 49, "ram"), (CAR, 41, ""))])
    add("brawl", "desert_I05", [dict(kart=k, slot=slot, style="ram") for k, slot in ((CAR, 7), (BIKE, 8), (CAR2, 31))], "-resets", resetEvery=8000)
    sides = lambda *karts: [dict(kart=k, slot=slot, team=team, style=style) for k, (slot, team, style) in zip(karts, ((0, 1, "ram"), (4, 2, "ram"), (1, 1, ""), (5, 2, "")))]
    add("brave", "village_R07", sides(CAR, CAR2, BIKE, WIDE), team=True)
    add("brave", "village_R07", sides(CAR, BIKE), "-resets", team=True, resetEvery=7000)
    add("flagIndi", "forest_F01", ram(CAR, BIKE, CAR2), items=True, effects="mixed", resetEvery=8000)
    add("flagTeam", "ice_F01", ram(CAR, CAR2) + plain(BIKE, WIDE), items=True, team=True, effects="mixed", endAfter=50000)
    # 卡丁城: everybody for himself, seven seconds after the start (tools/head-city.ts).
    for i, kart in enumerate((CAR, BIKE, CAR2, WIDE)): add("city", "kartcity", [{"kart": kart, "style": "race"}], f"-{i}", laps=99999, ticks=9000, startAfter=-7000, resetEvery=20000, cancelEvery=30000)
    for i, track in enumerate(["ice_D01", "factory_D01", "god_D01", "northeu_D01", "wkc_D01"]):
        add("deathmatch", track, ram(CAR, CAR2, BIKE, WIDE), f"-{track}", team=True, ticks=4000, fallBelow=[None, 0.5, None, 2, 0.5][i], downEvery=9000, endAfter=[None, 45000][i % 2])
    return out


def matches(name, patterns): return any(fnmatch.fnmatch(name, p) for p in patterns.split(","))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client", required=True); ap.add_argument("--profiles", required=True)
    ap.add_argument("--only", default="*"); ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--work", default=str(HERE / "work" / "multi")); ap.add_argument("--tracks", default="")
    ap.add_argument("--quick", action="store_true"); ap.add_argument("--keep", default="")
    args = ap.parse_args()
    client, work = pathlib.Path(args.client).resolve(), pathlib.Path(args.work).resolve()
    tracks = pathlib.Path(args.tracks or work / "tracks").resolve()
    tools = work / "tools"
    for folder in (work, tracks, tools): folder.mkdir(parents=True, exist_ok=True)
    for name in ("kart-profiles.json", "kart-builds.json", "kart-remotes.json"):
        link = tools / name
        if link.is_symlink() or link.exists(): link.unlink()
        link.symlink_to(pathlib.Path(args.profiles).resolve() / name)
    for tool in ("dump-scene", "trace-multi"):
        subprocess.run(["node", HERE / "tools" / "bundle.mjs", client, HERE / "tools" / f"{tool}.ts", tools / f"{tool}.mjs",
                        EXPOSED if tool == "trace-multi" else ""], check=True)
    env = dict(os.environ, NODE_NO_WARNINGS="1")
    chosen = [s for s in scenarios(args.profiles) if matches(s["name"], args.only)]
    if args.quick:
        for s in chosen: s["ticks"] = min(s["ticks"], 1500)

    def model(track):
        for folder in (client, tracks):
            if (folder / f"{track}-track.1s").exists(): return folder / f"{track}-track.1s"
        subprocess.run(["node", "rho-extract.mjs", track, "track.1s", str(tracks / f"{track}-track.1s")], cwd=client, check=True, env=env)
        return tracks / f"{track}-track.1s"

    def scene(track, kart, laps, speed):
        out = work / "scenes" / f"{track}-{kart}-{laps}-{speed}.kns"
        if not out.exists():
            out.parent.mkdir(exist_ok=True)
            temporary = out.with_suffix(f".{os.getpid()}")
            values = [""] * 31
            values[0:8] = [str(temporary), str(model(track)), str(client / "practiceV1-param.xml"), "1", "1", "eval", "", ""]
            values[9], values[14], values[29], values[30] = str(laps), str(kart), "0", str(speed)
            made = subprocess.run(["node", tools / "dump-scene.mjs", *values, "国服"], env=env, capture_output=True, text=True)
            if made.returncode or " native=yes" not in made.stdout:
                raise SystemExit(f"no scene for {track} with kart {kart}: {(made.stderr or made.stdout).strip()[-700:]}")
            temporary.rename(out)
        return out

    wanted = sorted({(s["track"], p["kart"], s["laps"], s.get("speed", 7)) for s in chosen for p in s["players"]})
    for track in {w[0] for w in wanted}: model(track)

    def play(s):
        begun, folder = time.time(), work / s["name"]
        folder.mkdir(exist_ok=True)
        (folder / "scenario.json").write_text(json.dumps(dict(s, track=str(model(s["track"])))))
        done = subprocess.run(["node", tools / "trace-multi.mjs", folder / "scenario.json", folder], env=env, capture_output=True, text=True)
        if done.returncode: return s, False, ["the JS side failed: " + done.stderr[-1500:]], {}
        info = json.loads(done.stdout.split("RESULT ")[1])
        lines, good = [done.stderr.strip()] if done.stderr.strip() else [], True
        for i, player in enumerate(s["players"]):
            js, cpp = folder / f"{i}.js.bin", folder / f"{i}.cpp.bin"
            ran = subprocess.run([HERE / "build" / "trace-multi", scene(s["track"], player["kart"], s["laps"], s.get("speed", 7)),
                                  folder / f"{i}.script", cpp], capture_output=True, text=True)
            if ran.returncode: good = False; lines.append(f"racer {i}: the C++ side failed: {ran.stderr[-600:]}"); continue
            same, text = compare(folder / "names.txt", js, cpp)
            if not same: good = False; lines.append(f"racer {i} (kart {player['kart']}): {text}")
            elif not matches(s["name"], args.keep): js.unlink(); cpp.unlink(); (folder / f"{i}.script").unlink()
        info["seconds"] = round(time.time() - begun)
        return s, good, lines, info

    failed = rows = 0
    coverage = {}
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(lambda w: scene(*w), wanted))
        for s, good, lines, info in pool.map(play, chosen):
            failed += not good
            count = s["ticks"] * len(s["players"])
            rows += count
            print(f"{'IDENTICAL' if good else 'DIFFERENT'} {s['name']}: {count} kart ticks  " +
                  json.dumps({k: info[k] for k in ("pairTicks", "resets", "lap", "finished", "boosters", "startBoosted", "itemBoosts", "notFloat", "seconds") if k in info}))
            for key, value in info.get("coverage", {}).items(): coverage.setdefault(key, []).append(value)
            if s.get("effects") and info: print("    effects [started, refused]: " + json.dumps(info["applied"]))
            for line in lines: print("  " + line)
            sys.stdout.flush()
    # What the races went through: the values seen (states), or in how many kart ticks / of how many calls (counts).
    print("coverage: " + json.dumps({key: sorted({x for one in values for x in one}) if key in ("physicsState", "dualMode", "motionMode", "phases", "resetPhases")
                                     else sum(sum(one) if isinstance(one, list) else one for one in values) for key, values in coverage.items()}))
    print(f"{len(chosen) - failed} of {len(chosen)} scenarios identical, {rows} kart ticks compared")
    sys.exit(1 if failed else 0)


if __name__ == "__main__": main()
