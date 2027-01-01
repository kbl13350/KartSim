"""Exports the whole game's tracks, karts and riders for the Unity client, each into a pack of its own.

    python3 tools/content.py                      everything not exported yet
    python3 tools/content.py tracks village_R01   only these (tracks, karts or riders)
    python3 tools/content.py riders               also upgrades seated riders missing room actions

Writes into kart-client/Content/:
    tracks/<id>.kpk             scenery, what moves on it, collision and route
    karts/<item id>.kpk         a kart without its rider and its driving parameters (0: the practice kart)
    riders/<item id>-<pose>.kpk a character in its seat (pose 1: on the bikes)
    riders/uniform-<uniform>-<item id>-<pose>.kpk each supported outfit in both poses
    failed.json                 what could not be exported, and why
A pack is what tools/export.py's repack() makes, gzipped. An interrupted run goes on where it stopped; delete a pack to
have it made again. tools/export.py then makes the catalogue and chooses what goes into the app.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import physics_scene
import web_export
from export import CONTENT, document, repack

# How many pages run at a time, and how many things each exports before it is started anew (memory).
PAGES, CHUNK = 4, {"tracks": 8, "karts": 60, "riders": 24}
SMALL_TRACK = "village_R01"
SERVER_TRACKS = physics_scene.ROOT / "server-go" / "internal" / "data" / "economy" / "tracks.json"


def listing():
    path = physics_scene.WORK / "list.json"
    # Switching from the training mirror to the full client can add seasonal
    # costumes and pets even though the base game version stays the same.
    manifest = web_export.SITE / "__p3553" / "resources"
    revision = json.loads(manifest.read_text("utf-8"))["revision"] if manifest.is_file() else None
    if path.exists():
        rows = json.loads(path.read_text("utf-8"))
        if rows.get("revision") == revision and "doubles" in rows and "goggles" in rows and "uniforms" in rows:
            return rows
    rows = json.loads(web_export.export("list.js", {}, "list"))
    rows["revision"] = revision
    path.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), "utf-8")
    return rows


def needs_export(kind, item):
    path = CONTENT / kind / f"{item}.kpk"
    if not path.exists():
        return True
    # Packs exported before room chat animations only contain driving clips.
    return kind == "riders" and item.endswith("-0") and not item.startswith("linked-") and not document(path)["rider"].get("roomClips")


def everything():
    rows = listing()
    known = {row["id"].lower() for row in json.loads(SERVER_TRACKS.read_text("utf-8"))["tracks"]}
    # The web's track picker offers the city and the four islands to roam (99999 laps) like any other track.
    return {"tracks": [row["id"] for row in rows["tracks"] + rows["doubles"] if row["id"].lower() in known and (row.get("laps") or 0) > 0],
            "karts": [str(0 if row.get("systemKey") == "practiceKart" else row["itemId"]) for row in rows["karts"] if row["itemId"] or row.get("systemKey") == "practiceKart"],
            "riders": [f"{row['itemId']}-{pose}" for row in rows["characters"] for pose in (0, 1)]
                      + [f"uniform-{pair['uniform']}-{pair['character']}-{pose}" for pair in rows["uniforms"] for pose in (0, 1)]
                      + [f"linked-{item}-0" for item in sorted({row.get("linkCharacterId") or 0 for row in rows["karts"]} - {0})]}


def physics(kind, item):
    """The driving data of a kart that goes into its pack, by the name it has there."""
    if kind == "riders":
        return {}
    path = physics_scene.WORK / "scenes" / f"{kind}-{item}.kns"
    try:
        # A kart's part is for one speed level: 7, and 4 for the 无限 rooms.
        parts = {}
        for name, speed in (("physicsKart", 7), ("physicsKart4", 4)):
            physics_scene.write(SMALL_TRACK, int(item), 1, path, speed=speed)
            parts[name] = physics_scene.split(path.read_bytes())[1]
        return parts
    finally:
        path.unlink(missing_ok=True)


def tracks_physics(items):
    """The same for tracks, all at once (opening the game's resources takes longer than a track): by track the parts, or
    the reason why there are none, with the digest of the model they were made of."""
    folder, parts = physics_scene.WORK / "scenes", {}
    for item, result in physics_scene.write_tracks(items, folder).items():
        path = folder / f"{item}.kns"
        if isinstance(result, dict):
            data, head = path.read_bytes(), int(result["head"])
            parts[item] = ({"physicsHead": data[:head], "physicsTail": data[head:]}, result["model"])
            path.unlink()
        else:
            parts[item] = result
    return parts


def main():
    wanted = everything()
    if len(sys.argv) > 1:
        wanted = {sys.argv[1]: sys.argv[2:] or wanted[sys.argv[1]]}
    record = CONTENT / "failed.json"
    failed = json.loads(record.read_text("utf-8")) if record.exists() else {}
    if "tracks" in wanted or "karts" in wanted:
        physics_scene.prepare()
    scripts = {kind: web_export.bundle(f"{kind[:-1]}.js") for kind in wanted}
    lock, done, begun = threading.Lock(), [0], time.time()
    named = len(sys.argv) > 2

    def finish(kind, item, raw, driving, drawn):
        path = CONTENT / kind / f"{item}.kpk"
        try:
            if isinstance(raw, str):
                raise RuntimeError(raw)
            parts = driving.result()
            if kind == "tracks":
                if isinstance(parts[item], str):
                    raise RuntimeError(parts[item])
                parts, model = parts[item]
                if model != drawn.get(item):
                    raise RuntimeError("the scenery and the road come from two different models")
            _, data = repack(raw, parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_bytes(gzip.compress(data, 7, mtime=0))
            part.replace(path)
            problem = None
        except Exception as error:  # one bad item must not stop the rest
            problem = str(error).strip()
        with lock:
            done[0] += 1
            failed.pop(f"{kind}/{item}", None)
            if problem:
                failed[f"{kind}/{item}"] = problem[:600]
                print(f"  {kind}/{item}: {failed[f'{kind}/{item}']}", flush=True)

    def chunk(kind, items, driving=None):
        if driving:
            pass
        elif kind == "tracks":
            driving = dict.fromkeys(items, scenes.submit(tracks_physics, items))
        else:
            driving = {item: cores.submit(physics, kind, item) for item in items}
        waiting, jobs, drawn = list(items), [], {}

        def receive(name, body):
            where, _, item = name.partition("/")
            if where == "model":  # what the page draws, to be sure that the road under it is the same
                drawn[item] = hashlib.sha256(body).hexdigest()
            elif where in ("item", "failed"):
                waiting.remove(item)
                jobs.append(cores.submit(finish, kind, item, body if where == "item" else body.decode("utf-8", "replace"), driving[item], drawn))
        try:
            web_export.session(kind, scripts[kind], {"list": ",".join(items)}, "done", receive, 180)
        except RuntimeError as error:
            # The page died with the first of those left; the others get a new one.
            if waiting:
                finish(kind, waiting[0], str(error), driving[waiting[0]], drawn)
                if waiting[1:]:
                    chunk(kind, waiting[1:], driving)
        for job in jobs:
            job.result()
        with lock:
            print(f"{done[0]} done after {time.time() - begun:.0f} s", flush=True)
            CONTENT.mkdir(exist_ok=True)
            record.write_text(json.dumps(failed, ensure_ascii=False, indent=1, sort_keys=True), "utf-8")

    with ThreadPoolExecutor(6) as cores, ThreadPoolExecutor(PAGES) as scenes, ThreadPoolExecutor(PAGES) as pages:
        jobs = []
        for kind, items in wanted.items():
            left = [item for item in items if named or f"{kind}/{item}" not in failed and needs_export(kind, item)]
            print(f"{kind}: {len(left)} of {len(items)} to do", flush=True)
            jobs += [pages.submit(chunk, kind, left[at:at + CHUNK[kind]]) for at in range(0, len(left), CHUNK[kind])]
        for job in jobs:
            job.result()


if __name__ == "__main__":
    main()
