"""What the living cards of 我的物品 need besides the packs of what is on them, out of the game packs into .work/garage-art; tools/webui_garage.py
puts it into the desktop interface.

    python3 tools/garage_cards.py

cards.json: which movement each character has on its card, each kart's own paint and the camera before each kind of thing; cards.kpk: those movements;
faces.kpk: the faces in them that the characters' own packs (Content/riders) do not have; skidMark-<id>.kpk: the tyre marks' own models.
"""
import gzip, json, struct
from export import CONTENT, repack
from web_export import WORK, bundle, session

ART = WORK / "garage-art"

def document(path):
    data = gzip.decompress(path.read_bytes())
    return json.loads(data[8:8 + struct.unpack_from("<I", data, 4)[0]])

def main():
    ART.mkdir(exist_ok=True)
    def receive(name, body):
        kind, _, item = name.partition("/")
        if kind == "item": (ART / f"{item}.kpk").write_bytes(gzip.compress(repack(body)[1], 7, mtime=0))
        elif kind == "cards": (ART / "cards.json").write_bytes(body)
        elif kind == "failed": print(item, body.decode("utf-8", "replace").split("\n")[0])
    session("garage.js", bundle("garage.js"), {"part": "cards"}, "done", receive, 400)
    about = json.loads((ART / "cards.json").read_text("utf-8"))
    clips, wanted = document(ART / "cards.kpk")["rider"]["clips"], {}
    for character, clip in about["of"].items():
        if new := set(clips[clip]["faces"]) - {one["face"] for one in document(CONTENT / "riders" / f"{character}-0.kpk")["rider"]["faces"]}: wanted[character] = sorted(new)
    session("garage.js", WORK / "garage.bundle.js", {"part": "faces", "list": ",".join(f"{character}-{'.'.join(map(str, numbers))}" for character, numbers in wanted.items())}, "done", receive, 400)
    session("wear.js", bundle("wear.js"), {"list": ",".join(f"skidMark-{item}" for item in about["skidMarks"])}, "done", receive, 200)
    packs = [*ART.glob("skidMark-*.kpk"), ART / "cards.kpk", ART / "faces.kpk"]
    print(f"{len(about['of'])} characters, {len(set(about['of'].values()))} movements, {len(wanted)} with other faces, {len(packs) - 2} tyre marks, {sum(path.stat().st_size for path in packs) / 1e6:.2f} MB; failed: {about['failed']}")

if __name__ == "__main__": main()
