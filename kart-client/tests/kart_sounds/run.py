"""Is the same heard as in the web client? Drives the races of jobs.json with the web client's own time attack and its real sound owners (web.ts),
replays their keys in our game (DevSounds.cs) and compares every tick (compare.py).

  python3 tests/kart_sounds/run.py --web <web client> --modules <folder with node_modules> --tools <kart-native/tools> --site <site folder with /assets and the originals>
      --karts <folder with kart-profiles.json> --keys <recorded keys, one mask a line> --app <KartClient.app, a development build> [--address host:port of the packs] [--work folder] [names]
  … --wake heard …    only the wakes and last seconds of races with others, from files of -dev-sound-log (wake.ts)

The game runs without a window (-batchmode) and quits by itself."""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPEN = {"web": "generated/vehicle.js:trackMapOps,pv;generated/library.js:vh;generated/world.js:activeRaceCoordinatorDependencies,localRaceControllerDependencies,localRaceConstructionDependencies",
        "wake": "generated/world.js:vr0"}


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("web", "modules", "tools"):
        options.add_argument(f"--{name}", type=Path, required=True)
    for name in ("site", "karts", "keys", "app"):
        options.add_argument(f"--{name}", type=Path)
    options.add_argument("--address", default="")
    options.add_argument("--work", type=Path, default=HERE.parent.parent / ".work/sounds-test")
    options.add_argument("--wake", nargs="+")
    options.add_argument("names", nargs="*")
    given = options.parse_args()

    # The tools import each other, so ours have to lie beside them.
    tools, out = given.work / "tools", given.work / "out"
    shutil.copytree(given.tools, tools, dirs_exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    def tool(name, *arguments):
        shutil.copy(HERE / f"{name}.ts", tools)
        subprocess.run(["node", tools / "bundle-head.mjs", given.web, given.modules, tools / f"{name}.ts", given.work / f"{name}.mjs", OPEN[name]], check=True)
        return subprocess.run(["node", "--no-warnings", given.work / f"{name}.mjs", *arguments]).returncode

    if given.wake:
        return tool("wake", *given.wake)
    jobs = [job for job in json.loads((HERE / "jobs.json").read_text()) if not given.names or job["name"] in given.names]
    for job in jobs:
        if job.pop("keys", False):
            job["masks"] = str(given.keys.resolve())
    for old in out.iterdir():
        if old.suffix in (".keys", ".web", ".heard", ".txt"):
            old.unlink()
    (given.work / "jobs.json").write_text(json.dumps(jobs))
    if tool("web", given.site, given.karts, given.work / "jobs.json", out):
        return 1
    program = next((given.app / "Contents/MacOS").iterdir())
    subprocess.run([program, "-dev-files", str(HERE.parent.parent), "-batchmode", "-logFile", out / "player.log", "-dev-sounds", out, *(["-dev-address", given.address] if given.address else [])], timeout=900)
    if not (out / "done.txt").exists():
        print("our game did not get to the end: see", out / "player.log")
        return 1
    return subprocess.run([sys.executable, HERE / "compare.py", out]).returncode


if __name__ == "__main__":
    sys.exit(main())
