"""The windows of the quests of 卡丁城 for the desktop interface: Unity/DesktopOnly/webui/city, called by tools/webui.py; alone:
python3 tools/webui_city.py. Source: .work/city-art, which tools/city.py takes out of the web client."""
import json, shutil
from pathlib import Path
from webui_garage import frame, spelled

ART, DESKTOP = Path(__file__).resolve().parent.parent / ".work/city-art", Path(__file__).resolve().parent.parent / "Unity/DesktopOnly/webui"

def make(art, out):
    shutil.rmtree(out / "city", ignore_errors=True)
    (out / "city").mkdir(parents=True)
    for file in art.glob("w-*.png"): shutil.copy(file, out / "city" / file.name[2:])
    found = json.loads((art / "windows.json").read_text("utf-8"))
    (out / "city/city.json").write_text(json.dumps({"trees": {name: spelled(tree) for name, tree in found["trees"].items()}, "frames": {name: [frame(state) for state in states] for name, states in found["frames"].items()}, "words": found["words"]}, ensure_ascii=False, separators=(",", ":")))

if __name__ == "__main__": make(ART, DESKTOP)
