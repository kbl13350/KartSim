#!/usr/bin/env python3
"""Which lines of the engine does the comparison of the tracks never run? A build that counts replays the web's runs that
run.py has stored; what stays at 0 rests on reading the web's code alone. Needs Xcode's llvm-profdata and llvm-cov.
  python3 tests/tracks/lines.py <work folder of run.py> [--content <client's packs, if run.py had them>] [--runs a*,*.multi] [--jobs 2]"""
import argparse, concurrent.futures, fnmatch, importlib.util, json, os, pathlib, re, shutil, subprocess, threading, zlib

spec = importlib.util.spec_from_file_location("tracks_run", pathlib.Path(__file__).resolve().with_name("run.py"))
tracks_run = importlib.util.module_from_spec(spec); spec.loader.exec_module(tracks_run)
HERE = tracks_run.HERE
FILES = "driving_core driving_tires driving_contact driving_state item_effects world obstacles moving events motion scene warp traps multi solo".split()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work"); ap.add_argument("--content"); ap.add_argument("--runs", default="*"); ap.add_argument("--jobs", type=int, default=2)
    args = ap.parse_args()
    work = pathlib.Path(args.work).resolve()
    web, folder, scenes = work / "web", work / "lines", work / "scenes"
    shutil.rmtree(folder, ignore_errors=True); folder.mkdir()
    dumps = max((path for path in scenes.iterdir() if path.is_dir()), key=lambda path: (len(list(path.glob("*.kns"))), path.stat().st_mtime))
    program, tool = folder / "trace-track", lambda name, *rest: subprocess.run(["xcrun", name, *map(str, rest)], check=True, capture_output=True, text=True).stdout
    sources = [path for path in sorted((HERE / "src").glob("*.cpp")) if path.name not in ("server.cpp", "rl.cpp")]
    subprocess.run(["clang++", f"-I{HERE / 'src'}", *"-std=c++17 -O1 -ffp-contract=off -fno-fast-math -fprofile-instr-generate -fcoverage-mapping -o".split(),
                    program, HERE / "tests" / "tracks" / "trace_track.cpp", *sources], check=True)
    env = dict(os.environ, LLVM_PROFILE_FILE=str(folder / "%4m.profraw"))
    jobs = [job for file in sorted(web.glob("*.json")) for found in [json.loads(file.read_text())] for job in [found["job"]]
            if "ticks" in found["info"] and any(fnmatch.fnmatch(job["name"], one) for one in args.runs.split(","))]

    def replay(job):
        here = folder / str(threading.get_ident()); here.mkdir(exist_ok=True)
        for i, kart in enumerate(tracks_run.karts_of(job)):
            track = tracks_run.scene_of(job, i)
            whole, head = (dumps / f"{track}.kns").read_bytes(), int((dumps / f"{track}.txt").read_text().split(" head=")[1].split()[0])
            (here / "scene.kns").write_bytes(whole[:head] + tracks_run.part_of(job, kart, scenes, args.content) + whole[head:])
            tracks_run.parts_beside(job, scenes, here)
            (here / "script").write_bytes(zlib.decompress((web / f"{job['name']}.{i}.script").read_bytes()))
            ran = subprocess.run([program, tracks_run.program_mode(job), here / "scene.kns", here / "script", "/dev/null"], env=env, capture_output=True, text=True)
            if ran.returncode: print(f"FAILED {job['name']}.{i}: {ran.stderr.strip()[-300:]}")

    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool: list(pool.map(replay, jobs))
    tool("llvm-profdata", "merge", "-sparse", *folder.glob("*.profraw"), "-o", folder / "all")
    print(f"{len(jobs)} runs replayed; never run:")
    shown = [HERE / "src" / f"{name}.cpp" for name in FILES] + [HERE.parent / "kart-client" / "native" / "kart_client.cpp"]
    for path in shown:
        text = tool("llvm-cov", "show", program, f"-instr-profile={folder / 'all'}", path)
        never = [(int(at), line) for at, count, line in re.findall(r"^ *(\d+)\| *([0-9.kMGE]+)\|(.*)$", text, re.M) if count == "0"]
        counted = len(re.findall(r"^ *\d+\| *[0-9.kMGE]+\|", text, re.M))
        print(f"{path.name}: {len(never)} of {counted} lines")
        for at, line in never: print(f"  {at}: {line}")
    shutil.rmtree(folder)


if __name__ == "__main__": main()
