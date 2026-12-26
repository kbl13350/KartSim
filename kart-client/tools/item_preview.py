"""The web client's items as pictures and numbers, for comparison with this client's:

    python3 tools/item_preview.py <folder> [track …]
    KartClient -dev-items all -dev-steps <folder>/steps.json -dev-out <other folder> -dev-address <server with the packs>
    KartClient -dev-items boxes -dev-steps <folder>/boxes.json -dev-out <other folder> -dev-address <server with the packs>

Without tracks it is the web client's item preview: <folder>/<scene>-<ms>.png and steps.json with what each scene does, which
models stand where, and the sounds. With tracks it is their item boxes and traps: <folder>/<track>-<view>-<ms>.png and
boxes.json with the cameras. DevItems.cs plays the same.
"""
import json
import sys
from pathlib import Path

import web_export

SHOTS = [96, 304, 608, 848, 1104, 1152, 1200, 1504, 2000, 2608, 3200, 4000, 5008, 6000]


def photograph(folder, tracks):
    told = []

    def receive(name, body):
        where, _, item = name.partition("/")
        if where == "picture":
            (folder / f"{item}.png").write_bytes(body)
        elif where == "track":
            told.append(json.loads(body))
            print(item, len(told[-1]["shots"]), "pictures,", told[-1]["boxes"], "boxes,", told[-1]["hazards"], "traps", *told[-1]["notes"])
        elif where == "failed":
            print(item, "failed:", body.decode())
    web_export.session("itemboxes.js", web_export.bundle("itemboxes.js"), {"list": ",".join(tracks), "times": "2000,5008,5600,7200", "taken": "5008"}, "done", receive, 240)
    (folder / "boxes.json").write_text(json.dumps({"tracks": told}))


def main():
    folder, tracks = Path(sys.argv[1]), sys.argv[2:]
    folder.mkdir(parents=True, exist_ok=True)

    if tracks:
        photograph(folder, tracks)
        return

    def receive(name, body):
        where, _, item = name.partition("/")
        (folder / ("steps.json" if where == "steps" else f"{item}.png")).write_bytes(body)
    web_export.session("itempreview.js", web_export.bundle("itempreview.js"), {"shots": ",".join(map(str, SHOTS))}, "steps", receive, 300)
    print(f"{len(list(folder.glob('*.png')))} pictures in {folder}")


if __name__ == "__main__":
    main()
