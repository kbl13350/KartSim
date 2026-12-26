"""Checks where the client shows the cars and lights of 卡丁城 against the web client's own code.

    python3 tools/city/traffic.py make <folder>       made-up frames of a node, and where the web client shows their cars
    python3 tools/city/traffic.py check <folder>      against the client's, from the step "city traffic <folder>/script.txt <folder>/client.txt"

Set the variables of the exporters. "make" anew before each run: the frames bear the time of their making.
"""
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from physics_scene import CLIENT, GAME, NATIVE, RESOURCES, WORK, run

folder = Path(sys.argv[2])
if sys.argv[1] == "make":
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK) as made:
        source, tool = Path(made, "traffic.ts"), Path(made, "traffic.mjs")
        source.write_text((Path(__file__).parent / "traffic.ts").read_text("utf-8").replace("@native", str(NATIVE / "tools")), "utf-8")
        run(["node", NATIVE / "tools" / "bundle-head.mjs", GAME, CLIENT, source, tool])
        subprocess.run(["node", tool, RESOURCES / "webclone" / "site", str(int(time.time() * 1000)), folder / "script.txt", folder / "web.txt"], check=True)
else:
    web, own = ((folder / name).read_text().rstrip("\n").split("\n") for name in ("web.txt", "client.txt"))
    assert len(web) == len(own), f"{len(web)} lines and {len(own)}"
    names, worst, lights = "id x y z forward.x forward.y forward.z speed steering brakes".split(), [0.0] * 10, 0
    for a, b in zip(web, own):
        if a.startswith("lights"):
            assert a == b, f"other lights: {a} {b}"
            lights += len(a) - 7
        else:
            worst = [max(w, abs(float(x) - float(y))) for w, x, y in zip(worst, a.split(), b.split())]
    print(f"{sum(not line.startswith('lights') for line in web)} places of cars, {lights} lights; largest difference " + ", ".join(f"{name} {value:.3g}" for name, value in zip(names, worst)))
