"""Exports what drivers wear besides character and dye, for the Unity client.

    python3 tools/wear.py                       everything not exported yet
    python3 tools/wear.py goggle balloon-12     only these kinds or items, again

Writes into kart-client/Content/wear/:
    <kind>-<item id>.kpk    goggle, headBand, handGearL, aura, balloon and flyingPet, by the web client's names
    petFx.kpk               the puffs in which a flying pet goes and comes, and the glow over the heads of the grown ones
    petDriving.kpk          what each flying pet adds to the numbers its driver's kart drives with
    failed.json             what the web client's own loaders cannot open either, and why
An interrupted run goes on where it stopped. tools/export.py puts the packs into the catalogue.
"""
from __future__ import annotations

import gzip
import json
import sys
import time

import physics_scene
import web_export
from export import CONTENT, repack

WEAR = CONTENT / "wear"
KINDS = ("goggle", "headBand", "handGearL", "aura", "balloon", "flyingPet")
CHUNK = 80


def everything():
    path = physics_scene.WORK / "list.json"
    rows = json.loads(path.read_text("utf-8")) if path.exists() else {}
    if "goggles" not in rows:
        path.write_bytes(web_export.export("list.js", {}, "list"))
        rows = json.loads(path.read_text("utf-8"))
    return ["petFx", "petDriving", *(f"{row['kind']}-{row['itemId']}" for kind in KINDS for row in rows["equipment"] if row["kind"] == kind)]


def make(page, names, failed):
    script, begun, done = web_export.bundle(page), time.time(), 0
    WEAR.mkdir(parents=True, exist_ok=True)

    def receive(name, body):
        nonlocal done
        where, _, item = name.partition("/")
        if where not in ("item", "failed"):
            return
        waiting.remove(item)
        done += 1
        failed.pop(item, None)
        if where == "failed":
            failed[item] = body.decode("utf-8", "replace").split("\n")[0][:300]
            return
        found, data = repack(body)
        for warning in found["warnings"]:
            print(f"  {item}: {warning}", flush=True)
        part = WEAR / f"{item}.part"
        part.write_bytes(gzip.compress(data, 7, mtime=0))
        part.replace(WEAR / f"{item}.kpk")

    left = list(names)
    while left:
        waiting = left[:CHUNK]
        left = left[CHUNK:]
        try:
            web_export.session(page, script, {"list": ",".join(waiting)}, "done", receive, 120)
        except RuntimeError as error:  # the page died with the first of those left; the others get a new one
            if waiting:
                failed[waiting[0]] = str(error)[:300]
                left = waiting[1:] + left
        (WEAR / "failed.json").write_text(json.dumps(failed, ensure_ascii=False, indent=1), "utf-8")
        print(f"{done} of {len(names)} after {time.time() - begun:.0f} s", flush=True)


def main():
    asked = sys.argv[1:]
    record = WEAR / "failed.json"
    failed = json.loads(record.read_text("utf-8")) if record.exists() else {}
    names = [name for name in everything() if (name in asked or name.split("-")[0] in asked if asked else not (WEAR / f"{name}.kpk").exists() and name not in failed)]
    pets = [name for name in names if name.split("-")[0] in ("flyingPet", "petFx", "petDriving")]
    for page, mine in (("wear.js", [name for name in names if name not in pets]), ("pet.js", pets)):
        if mine:
            make(page, mine, failed)
    packs = list(WEAR.glob("*.kpk"))
    print(f"{len(packs)} packs, {sum(path.stat().st_size for path in packs) / 1e6:.1f} MB, {len(failed)} failed")


if __name__ == "__main__":
    main()
