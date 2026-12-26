#!/usr/bin/env python3
"""The tracks of the newest web client: its own code against the C++ engine, tick by tick, every value as raw bits.
  python3.12 tests/tracks/run.py --web <web client> --site <its built site> --modules <folder with node_modules>
      --karts <folder with kart-profiles.json, kart-builds.json> --remotes <kart-remotes.json> [--slot <slot.sh>]
      [--content <client's packs>] [--tracks id,id*,@file] [--list <list.json>] [--modes world,road,solo,surfaces,recorded,player,multi,room,items,kinds,rooms,speeds,formula,school,rivals,lines,ways]
      [--jobs 2] [--work <folder>] [--web-only] [--twice] [--keep] [--again] [--only <name>]
Eight kinds of runs per track (TRACE.md has the scripts and the columns): `world`, the moving things without a kart for a
minute; `road`, every triangle, section and gate that stands still; `solo`, the web's time attack, its kart brought to
every moving road, event, warp and trap, and in a second race through every gate of the route; `surfaces`, the time attack,
its kart put on every road with a name of its own (boosts, brakes, jumps, magnets); `recorded`, the time attack as the web
plays a recorded run, against the plugin's solo functions; `player`, the time attack with a player's keys, before GO too,
against the functions a player of the client races with and what they tell its pictures and sounds; `multi`, a race of three karts through the plugin's C interface,
a second one at speed level 4, the web's rooms of endless boosters, and on the tracks of the web's item rooms one with
items; `room`, one more such race, against everything the client of a room race shows, sounds and reports, with its own
function for the keys. `items`, on no track of the list, are the races of tests/multi/run.py with items or effects
of items; `kinds`, the races of the other rooms' games; `rooms`, both again as `room` has it, the city with a change of karts; `speeds`, a time attack at every speed level; `formula`, 极速方程 with its 19 drivers (wkc_R01, wkc_R03, wkc_R04);
`school`, on no track of the list, races with a task: items in a race against the clock, ground that ends it, checkpoints;
`rivals`, the drivers of the story (tests/tracks/rivals.json: every AiKart race of the story and one without items; campaign.json, the server's 挑战赛: every team).
`lines`, on every track, the line of such a driver whose chapter gives him none, or the web's refusal of it.
`ways`, how far the recorded rivals of the story's chases and knockouts have come (tests/tracks/ways.json: every one).
tools/trace-track.ts, trace-surfaces.ts, trace-recorded.ts, trace-player.ts, trace-formula.ts, trace-school.ts, trace-lines.ts, trace-multi.ts and trace-room.ts play them and write scripts and values, which
stay in <work>/web until those tools change; what a kart did not reach is tried again with other karts.
build/trace-track (tests/tracks/build.sh) replays the scripts on scenes of tools/dump-track.ts. So the first run takes
hours and every later one minutes. The work is handed out in pieces of a few minutes, each through --slot.
--list: every track the client offers (content.py's list.json), the second names of the web's picker too, instead of
those of tracks.json, which were the last to become raceable. --content: the karts of `surfaces`, `recorded`, `player`, `multi`
and `room` are not the usual five but all of the client's packs in turn, with the physics that stands in the packs. --web-only: no C++
side. --twice: the web's side once more, against itself. --keep: a different run stays in <work>/kept
as names.txt, script, js.bin, cpp.bin and scene.kns. --again: the web's side anew."""
import argparse, collections, concurrent.futures, fnmatch, gzip, hashlib, json, os, pathlib, re, shutil, subprocess, sys, threading, time, zlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "multi"))
from compare import compare
from run import kinds, scenarios

HERE = pathlib.Path(__file__).resolve().parents[2]
CAR, CAR2, WIDE, BIKE, BIKE2 = 1587, 1450, 1, 146, 353
KARTS = [CAR, BIKE, CAR2, WIDE, BIKE2]
EXPOSED = ("generated/vehicle.js:trackMapOps;generated/library.js:vh;"
           "generated/world.js:activeRaceCoordinatorDependencies,localRaceControllerDependencies,localRaceConstructionDependencies;generated/timeattack.js:nf0,LL,kL")
# The web has no camera for this track's warp and gives up the race there: other runs lend it one, to compare what comes after.
NO_CAMERA = {"facelift_desert_I10"}
CN = "国服"
SPEEDS = {CN: [7, 6, 4, 3, 0, 1, 2], "国服复古": [0, 1, 2, 3, 4, 5], "韩服复古": [0, 1, 2, 3, 4, 5]}
PIECE_SECONDS, PIECE_PLAYS, PIECE_REPLAYS = 260, 30, 400
KINDS = {"event": "events", "warp": "warps", "trap": "traps", "moving": "roads on the scene", "carried": "of them carried by", "gate": "gates of the route", "surface": "named kinds of road", "obstacle": "obstacles"}


STAMP_OF = {"rivals": "school", "ways": "school"}


def seed_of(name): return int(hashlib.sha256(name.encode()).hexdigest()[:6], 16)
def digest_of(*files): return hashlib.sha256(b"".join(hashlib.sha256(file.read_bytes()).digest() for file in files)).hexdigest()[:16]


def why(text):
    """Node puts the source line, which may be long, before the message."""
    at = re.search(r"^(\w*Error\b.*(?:\n +at .*){0,4})", text, flags=re.M)
    return at.group(1) if at else text.strip()[-1500:]


def first_jobs(track, modes, packs=(), for_items=False):
    """packs: the three karts of the client that are this track's."""
    seed, jobs, client = seed_of(track), [], dict(packs=True) if packs else {}
    if "world" in modes: jobs.append(dict(name=f"{track}.world", mode="world", track=track, seed=seed, ticks=3750))
    if "road" in modes: jobs.append(dict(name=f"{track}.road", mode="road", track=track, seed=seed + 3, ticks=0))
    if "solo" in modes:
        # The second goes through every gate, so to every section, of the route.
        jobs += [solo_job(track, 0), dict(solo_job(track, 7), name=f"{track}.gates", ticks=30000, gates=True)]
    if "surfaces" in modes: jobs.append(surface_job(track, 0, packs[2:]))
    if "recorded" in modes:
        jobs.append(dict(name=f"{track}.recorded", mode="recorded", track=track, seed=seed + 7, ticks=4000, kart=packs[1] if packs else KARTS[(seed + 1) % 5],
                         booster=seed % 5 == 1, speed=4 if seed % 2 else 7, **client))
    if "player" in modes:
        jobs.append(dict(name=f"{track}.player", mode="player", track=track, seed=seed + 13, ticks=5000, kart=packs[0] if packs else KARTS[(seed + 2) % 5], slot=seed // 3 % 9,
                         booster=seed % 4 == 1, speed=4 if seed % 5 == 2 else 7, **client))
    if "lines" in modes: jobs.append(dict(name=f"{track}.lines", mode="lines", track=track, seed=0, ticks=0))
    if "speeds" in modes:
        # Every speed level of the web's settings, alone and with the team's gauge.
        ways = [(version, speed, booster) for version, speeds in SPEEDS.items() for speed in speeds for booster in (False, True)]
        jobs += [dict(name=f"{track}.speed{i}", mode="solo", track=track, seed=seed + i, ticks=6000, kart=KARTS[(seed + i) % 5], slot=0, booster=booster, speed=speed, version=version)
                 for i, (version, speed, booster) in enumerate(ways)]
    if "formula" in modes:
        # 极速方程: the web runs it on three tracks, in rounds 1 to 3; here every one of them in every difficulty.
        jobs += [dict(name=f"{track}.formula{i}", mode="formula", track=track, seed=seed + 20 + i, ticks=20000, kart=KARTS[(seed + i) % 5], slot=0, booster=False, speed=7,
                      formula=dict(difficulty=difficulty, round=i % 3 + 1, **({"restarts": True} if i == 1 else {"stops": True} if i == 2 else {})))
                 for i, difficulty in enumerate(("veasy", "easy", "normal", "hard"))]
    if {"multi", "room"} & {*modes}:
        usual = [KARTS[(seed + i) % 5] for i in (1, 2, 3)]
        def race(kind, karts, team, **more):
            jobs.append(dict(name=f"{track}.{kind}", mode="multi", track=track, laps=0, seed=seed % 100000, ticks=3000, team=team,
                             players=[{"kart": karts[0]}, {"kart": karts[1], "style": "ram"}, {"kart": karts[2]}], **more))
            # Here the start is known before the scene's clock begins to run.
            if seed % 7 == 0: jobs[-1]["startAfter"] = 9000
    if "multi" in modes:
        race("multi", packs or usual, seed % 3 == 0, **client)
        race("endless", packs or usual, seed % 2 == 0, speed=4, **client)
        if for_items: race("items", usual, seed % 2 == 1, items=True, itemMap=True, effects="mixed")
    if "room" in modes:
        # Each of the three kinds of races, over the tracks; the drivers have other ways and keys than in `multi`.
        kind = dict(items=True, itemMap=True, effects="mixed") if for_items and seed % 2 else dict(speed=4, **client) if seed % 5 == 2 else client
        race("room", usual if "items" in kind else packs or usual, seed % 4 < 2, **kind)
        jobs[-1].update(mode="room", seed=(seed + 17) % 100000)
    if track in NO_CAMERA: jobs += [dict(job, name=f"{job['name']}.lent", lentCamera=True) for job in jobs if job["mode"] not in ("world", "road")]
    return jobs


def item_jobs(remotes): return [dict(race, mode="multi") for race in scenarios(pathlib.Path(remotes).parent) if race.get("items") or race.get("effects")]


def kind_jobs(): return [dict(race, mode="multi") for race in kinds()]


def room_jobs(remotes):
    """In the city the player has more than one kart."""
    return [dict(race, name=f"room.{race['name']}", mode="room", **(dict(changes=[kart for kart in KARTS if kart != race["players"][0]["kart"]]) if race.get("kind") == "city" else {}))
            for race in item_jobs(remotes) + kind_jobs()] + [
        # At the start line of tomb_F01 the web's route turns round and round; it gives up the race with a message, and so does the plugin.
        dict(name="room.over-the-corner", mode="room", track="tomb_F01", laps=0, seed=1, ticks=9000, players=[{"kart": CAR}],
             over={"section": 2, "from": dict(x=501.0598, y=154.0039, z=-505.0025), "to": dict(x=500.4124, y=154.0022, z=-505.9078)})]


def school_jobs():
    def job(name, track, turn, laps=1, **school): return dict(name=f"school.{name}", mode="school", track=track, seed=seed_of(name) + turn, ticks=9000, kart=KARTS[turn % 5], slot=0, speed=7, school=dict(laps=laps, **school))
    items = lambda count, *slots, targets=3, **more: dict(slotCount=count, slots=list(slots), targets=targets, **more)
    gates = lambda track, rule, laps, turn, **more: job(track + "." + rule["kind"] + str(turn), track, turn, laps, course=rule, **more)
    jobs = [job(track, track, turn) for turn, track in enumerate(["village_C005", "village_L04_01", "village_L04_03", "ice_C001", "village_L03_03_short", "village_L01_04"])]
    jobs += [job(track + ".items", track, turn, items=chosen) for turn, (track, chosen) in enumerate([
        ("village_L01_02", items(1, cubeItem="booster")), ("village_C005", items(1, "rocket", nonLimitItem=True)), ("village_C107", items(2, "timeBomb", "magnet", oneTime=True)),
        ("village_L02_03", items(1, "shield")), ("village_C108", items(1, "waterBomb")), ("village_L03_04", items(2)), ("village_L03_02", items(2)), ("village_L04_02", items(1, cubeItem="rocket")), ("village_C114", items(1, "booster"))])]
    jobs += [job(f"{track}.items{turn}", track, turn, laps, items=items(1 + turn % 2, "rocket", cubeItem="booster")) for turn, (track, laps) in enumerate([("village_R01", 1), ("ice_R01", 1), ("factory_R01", 2), ("nemo_R01", 2), ("desert_R01", 1)])]
    shots = dict(kind="ItemAttackCheckPoint", times=[3000] * 40, target="target_gate", rockets=0)
    jobs += [gates(track, shots, 1, turn, items=items(1, cubeItem="rocket", targets=40)) for turn, track in enumerate(["panda_S01", "fengshen_S03", "maple_S03", "tomb_S02"])]
    jobs += [gates(track, dict(kind="TimeCheckPoint", times=[2000] * 40), laps, turn, timeLimitMs=limit) for turn, (track, laps, limit) in enumerate([("village_S01", 1, 60000), ("forest_S02", 2, 0), ("tomb_S03", 1, 60000)])]
    return jobs


def rival_jobs(): return [dict(name=f"rivals.{one['name']}", mode="rivals", track=one["track"], seed=seed_of(one["name"]), ticks=40000, kart=CAR, speed=7, rivals=dict(ai=one["ai"], laps=one["laps"]))
                         for one in json.loads((pathlib.Path(__file__).parent / "rivals.json").read_text())] + battle_jobs()


def way_jobs():
    """The recorded rivals of every 追击, 逃脱 and 淘汰赛."""
    return [dict(name=f"ways.{one['chapter']}-{one['step']}", mode="ways", track=one["track"], seed=seed_of(one["chapter"]) + one["step"], ticks=30000, kart=CAR, speed=7, way=one)
            for one in json.loads((pathlib.Path(__file__).parent / "ways.json").read_text())]


def battle_jobs():
    """挑战赛 against every team, on its courses in turn."""
    campaign = json.loads((pathlib.Path(__file__).parent / "campaign.json").read_text())
    courses = campaign["courses"]
    return [dict(name=f"rivals.battle.{team['name']}", mode="rivals", track=courses[i % len(courses)]["id"], seed=seed_of(team["name"]), ticks=40000, kart=CAR, speed=7,
                 rivals=dict(campaign=campaign, run=dict(team=team["id"], difficulty=i % 3, level=i * 7 % 30, start=max(team["from"], 1)), laps=courses[i % len(courses)]["laps"]))
            for i, team in enumerate(campaign["teams"])]


def scene_of(job, i):
    """In a brave race the second team drives the course the other way round."""
    return job["track"] + ("@brave" if job.get("kind") == "brave" and job["players"][i]["slot"] > 3 else "")


def solo_job(track, turn, targets=None):
    seed = seed_of(track) + 101 * turn
    job = dict(name=f"{track}.solo{turn or ''}", mode="solo", track=track, seed=seed, ticks=12000, kart=KARTS[seed % 5], slot=seed // 5 % 8, booster=seed % 3 == 1, speed=7)
    return dict(job, targets=targets, **({"lentCamera": True} if track in NO_CAMERA else {})) if targets else job


def surface_job(track, turn, packs=(), targets=None):
    seed = seed_of(track) + 101 * turn + 11
    return dict(name=f"{track}.surfaces{turn or ''}", mode="surfaces", track=track, seed=seed, ticks=60000, kart=packs[0] if packs else KARTS[seed % 5], slot=seed // 5 % 8, booster=seed % 3 == 1, speed=7,
                **({"packs": True} if packs else {}), **({"targets": targets} if targets else {}), **({"lentCamera": True} if targets and track in NO_CAMERA else {}))


def program_mode(job): return {"surfaces": "solo", "room": "multi"}.get(job["mode"], job["mode"])


def several(job): return job["mode"] in ("multi", "room")
def parts_of(job): return [(kart, job.get("speed", 7)) for kart in karts_of(job) + job.get("changes", [])]
def karts_of(job): return [player["kart"] for player in job["players"]] if several(job) else [job.get("kart", CAR)]


def part_of(job, kart, scenes, content):
    """The kart's part of a run's scene file: that of the pack the client loads, or our own."""
    speed = job.get("speed", 7)
    if not job.get("packs"): return part_file(scenes, kart, speed, job.get("version", CN)).read_bytes()
    raw = gzip.decompress((pathlib.Path(content) / "karts" / f"{kart}.kpk").read_bytes())
    length = int.from_bytes(raw[4:8], "little")
    at = json.loads(raw[8:8 + length])["physicsKart4" if speed == 4 else "physicsKart"]
    return raw[8 + length + at["at"]:8 + length + at["at"] + at["bytes"]]


def parts_beside(job, scenes, folder):
    """The karts a city changes to, for the script."""
    for kart in job.get("changes", []): shutil.copyfile(part_file(scenes, kart, job.get("speed", 7)), folder / f"{kart}.part")


def part_file(scenes, kart, speed=7, version=CN): return scenes / f"{kart}{'' if version == CN else '-' + version}{'' if (speed, version) == (7, CN) else f'-{speed}'}.part"


# Rows hardly change from tick to tick: each is stored as the bits in which it differs from the one before.
def pack(data, width):
    value = int.from_bytes(data, "little")
    return zlib.compress(((value ^ value << 8 * width) & (1 << 8 * len(data)) - 1).to_bytes(len(data), "little"), 1)


def unpack(data, width):
    data, row, rows = zlib.decompress(data), 0, []
    for at in range(0, len(data), width):
        row ^= int.from_bytes(data[at:at + width], "little")
        rows.append(row.to_bytes(width, "little"))
    return b"".join(rows)


class Runner:
    def __init__(self, args):
        self.args, self.work, self.stamps = args, pathlib.Path(args.work).resolve(), getattr(args, "stamps", {})
        self.tools, self.web, self.results, self.scenes, self.runs = (self.work / name for name in ("tools", "web", "results", "scenes", "runs"))
        for folder in (self.tools, self.web, self.results, self.scenes, self.runs): folder.mkdir(parents=True, exist_ok=True)
        self.env = dict(os.environ, NODE_NO_WARNINGS="1", KART_HEAD_SITE=str(pathlib.Path(args.site).resolve()),
                        KART_ARENAS=str(pathlib.Path(args.web).resolve().parent / "server-go/internal/game/lobby/deathmatch-tracks.json"))
        self.program = self.tools / "trace-track"

    # ---------------------------------------------------------------- before the first piece
    def prepare(self, modes):
        args = self.args
        for path in (pathlib.Path(args.karts) / "kart-profiles.json", pathlib.Path(args.karts) / "kart-builds.json", pathlib.Path(args.remotes)):
            link = self.tools / path.name
            if link.is_symlink() or link.exists(): link.unlink()
            link.symlink_to(path.resolve())
        for tool in ("trace-track", "trace-surfaces", "trace-recorded", "trace-player", "trace-formula", "trace-school", "trace-multi", "trace-room", "trace-lines", "item-tracks") + (() if args.web_only else ("dump-track",)):
            self.run(["node", HERE / "tools" / "bundle-head.mjs", args.web, args.modules, HERE / "tools" / f"{tool}.ts", self.tools / f"{tool}.mjs", EXPOSED])
        self.stamps = args.stamps = {mode: self.stamp(mode) for mode in ({"items": "multi", "kinds": "multi", "rooms": "room", "speeds": "solo", "rivals": "school", "ways": "school"}.get(mode, mode) for mode in modes)}
        self.for_items = set(self.run(["node", self.tools / "item-tracks.mjs", self.env["KART_HEAD_SITE"]]).split())
        if args.web_only: return
        # A copy, so that a new build does not change a run that is under way.
        shutil.copy2(HERE / "build" / "trace-track", self.program)
        self.stamps["program"], self.stamps["scene"] = digest_of(self.program), self.stamp("scene")
        self.kart_parts([(kart, 7) for kart in KARTS] + [part for jobs in ([item_jobs(args.remotes)] if "items" in modes else []) + ([kind_jobs()] if "kinds" in modes else []) + ([room_jobs(args.remotes)] if "rooms" in modes else []) for job in jobs for part in parts_of(job)]
                        + ([(kart, 4) for kart in KARTS] if {"multi", "room", "recorded", "player"} & {*modes} and not args.content else [])
                        + ([(kart, speed, version) for version, speeds in SPEEDS.items() for speed in speeds for kart in KARTS] if "speeds" in modes else []))

    def stamp(self, mode):
        """Of all the code a mode runs; esbuild names every module in a comment before it."""
        text = (self.tools / {"multi": "trace-multi.mjs", "room": "trace-room.mjs", "lines": "trace-lines.mjs", "scene": "dump-track.mjs", "recorded": "trace-recorded.mjs", "player": "trace-player.mjs", "surfaces": "trace-surfaces.mjs", "formula": "trace-formula.mjs", "school": "trace-school.mjs"}.get(mode, "trace-track.mjs")).read_text()
        for other in {"world": ("trace-solo", "track-plan", "trace-road"), "road": ("trace-solo", "track-plan"), "solo": ("trace-world", "trace-road")}.get(mode, ()):
            text = re.sub(rf"^// (?:\S*/)?tools/{other}\.ts\n.*?(?=^// \S+\.\w+$|\Z)", "", text, flags=re.M | re.S)
        # esbuild writes some of the `"use strict";` or not as it likes, and the paths from the folder it was started in.
        text = re.sub(r'^// \S+$|^ *"use strict";$', "", text, flags=re.M)
        text = re.sub(r'"(?:[^"\s]*/)?(?:src|node_modules|tools|generated)/([^"\s]+\.\w+)"', r'"\1"', text)
        text = re.sub(r"\n+", "\n", text)
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    def kart_parts(self, wanted):
        """The kart's part of a scene file comes from dump-scene.ts, over the trainer's copy of the web client."""
        missing = [way for way in dict.fromkeys(wanted) if not part_file(self.scenes, *way).exists()]
        if not missing: return
        sys.path.insert(0, str(HERE.parent / "kart-client" / "tools"))
        os.environ["KART_GAME_CLIENT"], os.environ["KART_RESOURCE_ROOT"] = str(pathlib.Path(self.args.web).resolve()), str(pathlib.Path(self.args.karts).resolve().parents[2])
        import physics_scene
        physics_scene.CLIENT = pathlib.Path(self.args.modules).resolve()
        physics_scene.prepare()
        for way in missing:
            scene = self.scenes / f"part-{way[0]}.kns"
            physics_scene.write("village_R01", way[0], 2, scene, *way[1:])
            part_file(self.scenes, *way).write_bytes(physics_scene.split(scene.read_bytes())[1])
            scene.unlink()

    def run(self, command):
        done = subprocess.run([str(part) for part in command], capture_output=True, text=True, env=self.env)
        if done.returncode: raise SystemExit(f"{' '.join(map(str, command))[:300]}\n{(done.stderr or done.stdout).strip()[-1500:]}")
        return done.stdout

    # ---------------------------------------------------------------- what is there already
    def read(self, folder, job, stamp):
        file = folder / f"{job['name']}.json"
        if not file.exists(): return None
        found = json.loads(file.read_text())
        return found if found["job"] == job and found["stamp"] == stamp else None

    def played(self, job): return self.read(self.web, job, self.stamps[STAMP_OF.get(job["mode"], job["mode"])])
    def result(self, job): return self.read(self.results, job, self.result_stamp(job))
    def result_stamp(self, job): return " ".join([self.stamps[STAMP_OF.get(job["mode"], job["mode"])], *(["twice"] if self.args.twice else [self.stamps["program"], self.stamps["scene"]])])
    def done(self, job): return self.played(job) if self.args.web_only and not self.args.twice else self.result(job)

    def keep(self, folder, job, stamp, **found):
        temporary = folder / f"{job['name']}.{os.getpid()}"
        temporary.write_text(json.dumps(dict(job=job, stamp=stamp, **found)))
        temporary.rename(folder / f"{job['name']}.json")

    # ---------------------------------------------------------------- one piece, inside its place on the machine
    def piece(self, jobs):
        self.begun = time.time()
        # A folder of its own: another piece may play the same names.
        folder = self.runs / str(os.getpid()); folder.mkdir()
        try:
            for job, info in self.play([job for job in jobs if not self.played(job)], folder): self.store(job, info, folder)
            if self.args.twice:
                for job, info in self.play([job for job in jobs if self.played(job)], folder): self.again(job, info, folder)
            elif not self.args.web_only:
                ready = [job for job in jobs if self.played(job)]
                self.dump_scenes({scene_of(job, i) for job in ready if "ticks" in self.played(job)["info"] for i in range(len(karts_of(job)))})
                for job in ready:
                    if job is not ready[0] and self.late(1): break
                    self.compare(job, folder)
        finally: shutil.rmtree(folder)

    def late(self, share): return time.time() - self.begun > PIECE_SECONDS * share

    def play(self, jobs, folder):
        """The web's side, as many runs as there is time for: each job with what the tool says of it."""
        before = 0
        for tool, modes in (("trace-track", ("world", "road", "solo")), ("trace-surfaces", ("surfaces",)), ("trace-recorded", ("recorded",)), ("trace-player", ("player",)), ("trace-formula", ("formula",)), ("trace-school", ("school", "rivals", "ways")), ("trace-lines", ("lines",))):
            alone = [job for job in jobs if job["mode"] in modes]
            if not alone or (before and self.late(0.6)): continue
            (folder / "jobs.json").write_text(json.dumps(alone))
            done = subprocess.run(["node", "--max-old-space-size=6144", self.tools / f"{tool}.mjs", self.env["KART_HEAD_SITE"], self.tools, folder / "jobs.json", folder, str(PIECE_SECONDS * 0.6)],
                                  capture_output=True, text=True, env=self.env)
            said = {}
            for line in done.stdout.splitlines():
                word, _, rest = line.partition(" ")
                if word in ("RESULT", "FAILED"): info = json.loads(rest); said[info["name"]] = info
            if done.returncode and not any("error" in info for info in said.values()):
                # It died in the first run it did not speak of.
                silent = next(job for job in alone if job["name"] not in said); said[silent["name"]] = {"error": why(done.stderr)}
            for job in alone:
                if job["name"] in said: before += 1; yield job, said[job["name"]]
        for job in jobs:
            if not several(job): continue
            if before and self.late(0.6): break
            before += 1
            out = folder / job["name"]; out.mkdir(exist_ok=True)
            (out / "scenario.json").write_text(json.dumps(job))
            done = subprocess.run(["node", "--max-old-space-size=6144", self.tools / f"trace-{job['mode']}.mjs", out / "scenario.json", out], capture_output=True, text=True, env=self.env)
            refused = re.search(r"^REFUSED (.*)", done.stdout, re.M)
            yield job, {"refused": refused.group(1)} if refused else {"error": why(done.stderr)} if done.returncode else json.loads(done.stdout.split("RESULT ")[1])

    def files(self, job, folder):
        """The names, and per kart the script and the values, as the tools write them."""
        if several(job): return folder / job["name"] / "names.txt", [(folder / job["name"] / f"{i}.script", folder / job["name"] / f"{i}.js.bin") for i in range(len(job["players"]))]
        return folder / f"{job['name']}.names.txt", [(folder / f"{job['name']}.script", folder / f"{job['name']}.js.bin")]

    def stored(self, job, i, what): return self.web / f"{job['name']}.{i}.{what}"

    def store(self, job, info, folder):
        if "ticks" in info:
            names, karts = self.files(job, folder)
            shutil.copyfile(names, self.web / f"{job['name']}.names")
            width = 8 * len(names.read_text().split())
            for i, (script, values) in enumerate(karts):
                self.stored(job, i, "script").write_bytes(zlib.compress(script.read_bytes(), 1)); self.stored(job, i, "rows").write_bytes(pack(values.read_bytes(), width))
                script.unlink(); values.unlink()
        self.keep(self.web, job, self.stamps[STAMP_OF.get(job["mode"], job["mode"])], info=info)

    def again(self, job, info, folder):
        first, lines = self.played(job)["info"], []
        if "refused" in info and info == first: pass
        elif "ticks" not in info or "ticks" not in first: lines.append("the web's side failed: " + str(info.get("error", first.get("error", ""))))
        else:
            names, karts = self.files(job, folder)
            width = 8 * len(names.read_text().split())
            for i, (script, values) in enumerate(karts):
                (folder / "first.bin").write_bytes(unpack(self.stored(job, i, "rows").read_bytes(), width))
                same, text = compare(names, folder / "first.bin", values)
                if script.read_bytes() != zlib.decompress(self.stored(job, i, "script").read_bytes()): same, text = False, "the scripts differ; " + text
                if not same: lines.append(f"kart {i}, twice the web's side: {text}")
                script.unlink(); values.unlink()
        self.keep(self.results, job, self.result_stamp(job), good=not lines, lines=lines)

    def compare(self, job, folder):
        """The C++ side of a run against the stored values of the web's."""
        info, lines = self.played(job)["info"], []
        if "error" in info: lines.append("the web's side failed: " + info["error"])
        elif "ticks" in info:
            parts = [self.dump(scene_of(job, i)) for i in range(len(karts_of(job)))]
            missing = [part for part in parts if isinstance(part, str)]
            if missing: lines.append("no scene file: " + missing[0])
            else:
                names, script, web, other, scene = (folder / name for name in ("names.txt", "script", "js.bin", "cpp.bin", "scene.kns"))
                shutil.copyfile(self.web / f"{job['name']}.names", names)
                parts_beside(job, self.scenes, folder)
                for i, kart in enumerate(karts_of(job)):
                    web.write_bytes(unpack(self.stored(job, i, "rows").read_bytes(), 8 * len(names.read_text().split())))
                    script.write_bytes(zlib.decompress(self.stored(job, i, "script").read_bytes()))
                    whole = parts[i]
                    scene.write_bytes(whole[0] + part_of(job, kart, self.scenes, self.args.content) + whole[1])
                    ran = subprocess.run([self.program, program_mode(job), scene, script, other], capture_output=True, text=True)
                    same, text = (False, f"the C++ side failed ({ran.returncode}): {ran.stderr.strip()[-600:]}") if ran.returncode else compare(names, web, other)
                    if same: continue
                    lines.append((f"kart {i} ({kart}): " if several(job) else "") + text)
                    if self.args.keep:
                        kept = self.work / "kept" / f"{job['name']}.{i}"; kept.mkdir(parents=True, exist_ok=True)
                        for file in (names, script, web, other, scene):
                            if file.exists(): shutil.copyfile(file, kept / file.name)
        self.keep(self.results, job, self.result_stamp(job), good=not lines, lines=lines)

    def dump_scenes(self, tracks):
        folder = self.scenes / self.stamps["scene"]; folder.mkdir(exist_ok=True)
        tracks = sorted(track for track in tracks if not (folder / f"{track}.txt").exists())
        if not tracks: return
        out = folder / f"part.{os.getpid()}"; out.mkdir()
        text = self.run(["node", "--max-old-space-size=6144", self.tools / "dump-track.mjs", self.env["KART_HEAD_SITE"], out, "-", ",".join(tracks)])
        for line in text.splitlines():
            track = line.split()[1] if re.match("(RESULT|FAILED) ", line) else ""
            if track not in tracks: continue
            if (out / f"{track}.kns").exists(): (out / f"{track}.kns").rename(folder / f"{track}.kns")
            (folder / f"{track}.txt").write_text(line)
        shutil.rmtree(out)

    def dump(self, track):
        """A track's two parts of a scene file, between which the kart's belongs, or the reason why there is none."""
        scene, said = (self.scenes / self.stamps["scene"] / f"{track}{end}" for end in (".kns", ".txt"))
        self.dump_scenes([track])
        head = re.search(r"^RESULT .*\bhead=(\d+)", said.read_text(), re.M)
        if not head: return said.read_text().strip()
        whole, head = scene.read_bytes(), int(head.group(1))
        return whole[:head], whole[head:]

    # ---------------------------------------------------------------- all pieces
    def main(self, tracks, modes):
        args = self.args
        self.prepare(modes)
        packs = sorted(int(pack.stem) for pack in (pathlib.Path(args.content) / "karts").glob("*.kpk")) if args.content else []
        mine = lambda track: [packs[(3 * args.known.index(track) + i) % len(packs)] for i in range(3)] if packs and track in args.known else []
        jobs, rounds = [job for track in tracks for job in first_jobs(track, modes, mine(track), track in self.for_items)] + (item_jobs(args.remotes) if "items" in modes else []) + (kind_jobs() if "kinds" in modes else []) + (room_jobs(args.remotes) if "rooms" in modes else []) + (school_jobs() if "school" in modes else []) + (rival_jobs() if "rivals" in modes else []) + (way_jobs() if "ways" in modes else []), 0
        jobs = [job for job in jobs if fnmatch.fnmatch(job["name"], args.only)]
        everything, queue, before = list(jobs), jobs, 0
        while queue:
            if args.again:
                for job in queue:
                    for folder in (self.web, self.results): (folder / f"{job['name']}.json").unlink(missing_ok=True)
            fresh = [job for job in queue if not self.done(job)]
            before += sum(job not in fresh and "refused" not in self.played(job)["info"] for job in queue)
            self.hand_out(fresh)
            # What no kart has reached yet, with other karts.
            rounds += 1
            queue = []
            if rounds <= args.rounds:
                for track in tracks:
                    missing = self.missing(track, everything)
                    names, places = ([one for one in missing if one.startswith(("surface ", "obstacle ")) == which] for which in (True, False))
                    if "solo" in modes and places: queue.append(solo_job(track, rounds, places))
                    if "surfaces" in modes and names: queue.append(surface_job(track, rounds, mine(track)[:1], names))
            everything += queue
        bad, refused, short, ticks = [], [], [], 0
        for job in everything:
            played, found = self.played(job), self.done(job)
            good = found and (found["good"] if "good" in found else "error" not in found["info"])
            if not good: bad.append(job["name"])
            if played and "refused" in played["info"]: refused.append(job["name"])
            if played and self.stops(played["info"]): short.append(job["name"])
            if played: ticks += played["info"].get("ticks", 0) * len(karts_of(job))
        lent = [job["name"] for job in everything if job.get("lentCamera")]
        report = self.report(tracks, everything)
        (self.work / "coverage.txt").write_text(report + "\n")
        print(report)
        # A refused race has nothing to compare: it is no identical one.
        count = len(everything) - len(refused)
        print(f"{count - len(bad)} of {count} runs {'played' if args.web_only and not args.twice else 'identical'}, {ticks} kart ticks" + (f" ({before} known from before, same tools and engine)" if before else "")
              + (f"; refused by the web itself, not compared: {' '.join(refused)}" if refused else "")
              + (f"; given up by the web itself on the way, equal up to there: {' '.join(short)}" if short else "")
              + (f"; with a warp camera lent to the web: {' '.join(lent)}" if lent else "") + (f"; not: {' '.join(bad)}" if bad else ""))
        return bool(bad)

    def hand_out(self, jobs):
        # Neighbours are of one track; what only the C++ side has to do goes in larger pieces.
        waiting = {True: collections.deque(job for job in jobs if self.played(job) and not self.args.twice), False: collections.deque(job for job in jobs if not self.played(job) or self.args.twice)}
        lock = threading.Lock()

        def worker():
            while True:
                with lock:
                    line = waiting[True] or waiting[False]
                    some = [line.popleft() for _ in range(min(len(line), PIECE_REPLAYS if line is waiting[True] else PIECE_PLAYS))]
                if not some: return
                file = self.runs / f"piece-{os.getpid()}-{threading.get_ident()}.json"
                file.write_text(json.dumps(dict(vars(self.args), jobs_of_piece=some)))
                done = subprocess.run([str(part) for part in (["bash", self.args.slot] if self.args.slot else []) + [sys.executable, __file__, "--piece", file]], capture_output=True, text=True)
                file.unlink()
                left = [job for job in some if not self.done(job)]
                for job in some:
                    if job not in left: self.say(job)
                if len(left) == len(some):
                    print(f"FAILED {some[0]['name']}, its piece came to nothing: {(done.stderr or done.stdout).strip()[-1500:]}", flush=True)
                    left = left[1:]
                with lock:
                    for job in reversed(left): waiting[bool(self.played(job)) and not self.args.twice].appendleft(job)

        with concurrent.futures.ThreadPoolExecutor(self.args.jobs) as pool:
            for one in [pool.submit(worker) for _ in range(self.args.jobs)]: one.result()

    def stops(self, info): return [one["stopped"] for one in info.get("tracks", [info.get("coverage")]) if one and one.get("stopped")]

    def say(self, job):
        info, found = self.played(job)["info"], self.done(job)
        lines = found.get("lines", ["the web's side failed: " + info["error"]] if "error" in info else [])
        stops = self.stops(info)
        word = "DIFFERENT" if lines else "REFUSED" if "refused" in info else "PLAYED" if "good" not in found else "IDENTICAL"
        print(f"{word} {job['name']}: {info.get('ticks', 0) * len(karts_of(job))} kart ticks" + (f" (the web's side took {info['runMs'] / 1000:.0f} s)" if "runMs" in info else ""))
        if "refused" in info: lines = lines + [f"(the web itself does not load this track: {info['refused']})"]
        for line in lines + [f"(the web itself stops this race in {stop})" for stop in stops]: print("  " + line)
        sys.stdout.flush()

    # ---------------------------------------------------------------- what the runs reached
    def reached(self, track, jobs):
        """Per kind of place: the track's ones, those a kart reached, and the numbers beside them."""
        wanted, reached, sums = {}, collections.defaultdict(set), collections.Counter()
        for job in jobs:
            played = self.played(job) if job["track"] == track else None
            if not played or "ticks" not in played["info"]: continue
            info = played["info"]
            if job["mode"] == "road": continue
            if job["mode"] == "world":
                seen = info["coverage"]
                sums.update({"world events": seen["events"], "world events hit": len(seen["eventsHit"]), "world rays": seen["movingWithVelocity"], "world traps moved": seen["trapsMoved"]})
                continue
            for one in info["tracks"] if several(job) else [info["coverage"]]:
                # The other modes only go to a track's largest roads.
                for kind, numbers in one.get("wanted", {}).items(): wanted[kind] = sorted({*wanted.get(kind, []), *numbers})
                for kind, numbers in one["reached"].items(): reached[kind] |= set(numbers)
                wanted["covered"] = one.get("covered", wanted.get("covered"))
                wanted.update({key: one[key] for key in ("under", "walls", "deep", "crowded", "buried") if one.get(key)})
                sums.update({key: one[key] for key in ("movingWithVelocity", "eventHits", "teleports", "trapHits", "resets") if key in one})
        return wanted, reached, sums

    def missing(self, track, jobs):
        wanted, reached, _ = self.reached(track, jobs)
        return [f"{kind} {number}" for kind in KINDS for number in wanted.get(kind, []) if number not in reached[kind] and not (kind == "carried" and number not in reached["moving"])]

    def report(self, tracks, jobs):
        lines = ["what the karts reached (places reached/places of the track, then how often):"]
        for track in tracks:
            wanted, reached, sums = self.reached(track, jobs)
            missing = self.missing(track, jobs)
            parts = [f"{word} {len(reached[kind] & set(wanted[kind]))}/{len(wanted[kind])}" for kind, word in KINDS.items() if wanted.get(kind)] or ["nothing that moves, fires, warps or traps"]
            if wanted.get("covered"): parts.append(f"{len(wanted['covered'])} of the roads lie under the static one, the kart was put in between")
            for key, text in (("under", "lie wholly under another road"), ("walls", "are walls"), ("deep", "lie where a kart is reset")):
                if wanted.get(key): parts.append(f"{len(wanted[key])} kinds {text} ({', '.join(wanted[key])})")
            if wanted.get("buried"): parts.append(f"{len(wanted['buried'])} obstacles under the road or below the height of a reset")
            if wanted.get("crowded"): parts.append(f"{len(wanted['crowded'])} obstacles behind eight others, which the web leaves out")
            if wanted.get("carried"): parts.append(f"{sums['movingWithVelocity']} ticks carried")
            parts += [f"{sums[key]} {word}" for key, word in (("eventHits", "event hits"), ("teleports", "teleports"), ("trapHits", "traps sprung"), ("resets", "resets")) if sums[key]]
            if sums["world events"]: parts.append(f"without a kart: events hit {sums['world events hit']}/{sums['world events']}")
            if sums["world rays"]: parts.append(f"without a kart: {sums['world rays']} rays on moving roads")
            lines.append(f"  {track}: {', '.join(parts)}" + (f"; NOT REACHED: {', '.join(missing)}" if missing else ""))
        return "\n".join(lines)


def main():
    if sys.argv[1:2] == ["--piece"]:
        given = json.loads(pathlib.Path(sys.argv[2]).read_text())
        jobs = given.pop("jobs_of_piece")
        return Runner(argparse.Namespace(**given)).piece(jobs)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("web", "site", "modules", "karts", "remotes"): ap.add_argument(f"--{name}", required=True)
    ap.add_argument("--tracks", default="*"); ap.add_argument("--list"); ap.add_argument("--content"); ap.add_argument("--modes", default="world,road,solo,surfaces,recorded,player,multi"); ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--only", default="*"); ap.add_argument("--slot", default=""); ap.add_argument("--work", default=str(HERE / "work" / "tracks")); ap.add_argument("--rounds", type=int, default=3)
    for name in ("web-only", "twice", "keep", "again"): ap.add_argument(f"--{name}", action="store_true")
    args = ap.parse_args()
    known, tracks = json.loads((pathlib.Path(__file__).parent / "tracks.json").read_text()), []
    if args.list: known = [row["id"] for track in json.loads(pathlib.Path(args.list).read_text())["tracks"] for row in [track, *track.get("duplicateAliases", [])]]
    for pattern in args.tracks.split(","):
        some = pathlib.Path(pattern[1:]).read_text().split() if pattern.startswith("@") else [track for track in known if fnmatch.fnmatch(track, pattern)] or [pattern]
        tracks += [track for track in some if track not in tracks]
    args.known = known
    sys.exit(Runner(args).main(tracks, args.modes.split(",")))


if __name__ == "__main__": main()
