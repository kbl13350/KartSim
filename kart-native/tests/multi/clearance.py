#!/usr/bin/env python3
"""The place of a staged reset (world/reset-clearance.ts) at every checkpoint of many tracks, JS against C++, bit for bit.
  python3 tests/multi/clearance.py --client <build copy>/client --profiles <folder> --maps a,b,c [--karts 1587,146] [--jobs 4] [--work <folder>]"""
import argparse, concurrent.futures, json, os, pathlib, subprocess, sys
HERE = pathlib.Path(__file__).resolve().parents[2]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client", required=True); ap.add_argument("--profiles", required=True); ap.add_argument("--maps", required=True)
    ap.add_argument("--karts", default="1587,146"); ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--work", default=str(HERE / "work" / "clearance"))
    args = ap.parse_args()
    client, work = pathlib.Path(args.client).resolve(), pathlib.Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    for name in ("kart-profiles.json", "kart-builds.json", "kart-remotes.json"):
        link = work / name
        if link.is_symlink() or link.exists(): link.unlink()
        link.symlink_to(pathlib.Path(args.profiles).resolve() / name)
    for tool in ("dump-scene", "trace-clearance"):
        subprocess.run(["node", HERE / "tools" / "bundle.mjs", client, HERE / "tools" / f"{tool}.ts", work / f"{tool}.mjs"], check=True)
    env = dict(os.environ, NODE_NO_WARNINGS="1")

    def check(track):
        model, lines = work / f"{track}-track.1s", []
        run = lambda *command, **more: subprocess.run([str(c) for c in command], env=env, capture_output=True, text=True, **more)
        made = run("node", "rho-extract.mjs", track, "track.1s", model, cwd=client)
        if made.returncode: return track, None, "no model: " + made.stderr.strip()[-160:], 0, 0
        poses = moved = 0
        for kart in args.karts.split(","):
            scene, js, cpp = (work / f"{track}-{kart}.{end}" for end in ("kns", "js", "cpp"))
            values = [""] * 31
            values[0:6] = [scene, model, client / "practiceV1-param.xml", "1", "1", "eval"]
            values[9], values[14], values[29], values[30] = "1", kart, "0", "7"
            dumped = run("node", work / "dump-scene.mjs", *values, "国服")
            if " native=yes" not in dumped.stdout:
                model.unlink()
                return track, None, "not exportable: " + (dumped.stderr or dumped.stdout).strip().split("Error: ")[-1].splitlines()[0][:160], 0, 0
            a = run("node", work / "trace-clearance.mjs", js, model, kart)
            b = run(HERE / "build" / "trace-multi", "--clearance", scene, cpp)
            if a.returncode or b.returncode: return track, False, (a.stderr + b.stderr)[-400:], poses, moved
            info = json.loads(a.stdout.split("RESULT ")[1])
            poses += info["poses"]; moved += info["moved"]
            if js.read_bytes() != cpp.read_bytes(): return track, False, f"kart {kart} differs", poses, moved
            for file in (scene, js, cpp): file.unlink()
        model.unlink()
        return track, True, "", poses, moved

    total = [0, 0, 0, 0, 0]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for track, same, text, poses, moved in pool.map(check, args.maps.split(",")):
            total[0 if same else 2 if same is None else 1] += 1; total[3] += poses; total[4] += moved
            print(f"{'IDENTICAL' if same else 'SKIPPED' if same is None else 'DIFFERENT'} {track}: {poses} poses, {moved} moved {text}"); sys.stdout.flush()
    print(f"{total[0]} tracks identical, {total[1]} different, {total[2]} skipped; {total[3]} poses, {total[4]} of them moved to a clear place")
    sys.exit(1 if total[1] else 0)

if __name__ == "__main__": main()
