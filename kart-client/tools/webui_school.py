"""The windows of 驾照考试 and 故事模式 for the desktop interface: Unity/DesktopOnly/webui/school, called by tools/webui.py;
"python3 tools/webui_school.py" makes only this folder anew. Source: .work/school-art (tools/school_content.py windows)."""
import json, shutil
from pathlib import Path
from webui_garage import frame, spelled

ROOT = Path(__file__).resolve().parent.parent

def pictures(art, folder, trees):
    """Each tree has its own pictures; those that another one has as well are kept once, others of the same name get the tree's name before theirs."""
    known = {}
    for tree in ["menu", *(name for name in trees if name != "menu")]:
        renamed = {}
        for file in sorted(art.glob(f"{tree}+*.png")):
            name, body = file.stem.partition("+")[2], file.read_bytes()
            if known.setdefault(name, body) != body: renamed[name] = f"{tree}-{name}"
            (folder / f"{renamed.get(name, name)}.png").write_bytes(body)
        if any(name.startswith("frame-") for name in renamed): raise SystemExit(f"{tree}: other frames than elsewhere: {renamed}")
        rename(trees[tree], renamed)

def rename(node, names):
    if "picture" in node: node["picture"] = names.get(node["picture"], node["picture"])
    if "series" in node: node["series"] = [names.get(name, name) for name in node["series"]]
    for part in node.get("parts", []): rename(part, names)

def natural(node, size):
    """The web client draws the X of these windows in the size of its picture, in the middle of its place."""
    if node.get("name") == "goBackButton" and node["series"][0] == "kick_1":
        x, y, wide, high = node["at"]
        node["at"] = [x + (wide - size) / 2, y + (high - size) / 2, size, size]
    for part in node.get("parts", []): natural(part, size)

def named(node, words, name):
    if node.get("text") == words: node["name"] = name
    for part in node.get("parts", []): named(part, words, name)

def make(out, art=ROOT / ".work/school-art"):
    folder = out / "school"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    found = json.loads((art / "windows.json").read_text("utf-8"))
    if found["missing"]: raise SystemExit(f"not found: {found['missing']}")
    trees = {name: spelled(tree) for name, tree in found["trees"].items()}
    pictures(art, folder, trees)
    # On the pages of the ordinary licences the web client writes the name of their own button there.
    named(trees["page"], "* 完成所有任务后，点击下方的“获得徽章”按钮。", "licenseInfo1")
    for tree in ("lesson", "ready"): natural(trees[tree], 26)
    data = {"trees": trees, "frames": {name: [frame(state) for state in states] for name, states in found["frames"].items()}, "words": {}}
    (folder / "school.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print(f"school: {len(list(folder.glob('*.png')))} pictures, {sum(file.stat().st_size for file in folder.iterdir()) / 1e6:.1f} MB")

if __name__ == "__main__": make(ROOT / "Unity/DesktopOnly/webui")
