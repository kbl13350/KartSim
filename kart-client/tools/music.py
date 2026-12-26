"""Exports the music of the pages and races and the sounds of the interface for the Unity client.

    python3 tools/music.py

Writes into kart-client/Content/music/:
    <folder>-<name>.ogg   every song that a race may play or that can be chosen as 主界面音乐, the original's file as it is
    voice-<hash>.ogg      what the drivers in a room say with the expressions
    interface.kpk         clicks and the like
    songs.json            their titles, the songs of each theme, the theme of each track, the songs of the pages, the voices by character and motion
tools/export.py puts them into the catalogue and the songs of the pages into the app; the others are fetched when they are to be played.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import shutil

import web_export
from export import CONTENT, repack

MUSIC = CONTENT / "music"


def radio():
    """The songs of the radio in 卡丁城 (tools/city.py), by their ids."""
    return json.loads((MUSIC / "radio.json").read_text("utf-8")) if (MUSIC / "radio.json").exists() else {}


def into_app(folder):
    """The songs of the pages and the sounds of the interface, which come with the app, and a list of all songs."""
    about = json.loads((MUSIC / "songs.json").read_text("utf-8"))
    about["songs"].update(radio())
    inside = set(about["pages"].values())
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.ogg"):
        if old.stem not in inside:
            old.unlink()
    for file in ("interface.kpk", *(f"{song}.ogg" for song in inside)):
        shutil.copyfile(MUSIC / file, folder / file)

    def row(song):
        data = (MUSIC / f"{song}.ogg").read_bytes()
        return {"id": song, "title": about["songs"][song]["title"], "bytes": len(data), "hash": hashlib.sha256(data).hexdigest()[:32], "bundled": song in inside}
    choices = {}
    for choice in about["choices"]:
        label = choice["label"]
        while label in choices:  # two songs of the list have the same name
            label += " "
        choices[label] = choice["id"]
    (folder / "songs.json").write_text(json.dumps({"songs": [row(song) for song in about["songs"]], "themes": about["themes"], "tracks": about["tracks"], "choices": choices, "pages": about["pages"], "voices": about["voices"], "names": about["names"]},
                                                  ensure_ascii=False, separators=(",", ":")), "utf-8")


def main():
    MUSIC.mkdir(parents=True, exist_ok=True)
    result, voices = {}, {}

    def receive(name, body):
        kind, _, song = name.partition("/")
        if kind == "song":
            (MUSIC / f"{song}.ogg").write_bytes(body)
        elif kind == "voice":  # many characters speak alike
            name = hashlib.sha256(body).hexdigest()[:16]
            (MUSIC / f"voice-{name}.ogg").write_bytes(body)
            voices[song] = f"{len(body)} {name}"
        else:
            result[kind] = body
    web_export.session("music.js", web_export.bundle("music.js"), {}, "about", receive, 600)
    (MUSIC / "interface.kpk").write_bytes(gzip.compress(repack(result["sounds"])[1], 7, mtime=0))
    about = {**json.loads(result["about"]), "voices": voices}
    known = {*about["songs"], *radio(), *(f"voice-{row.split()[1]}" for row in voices.values())}
    for old in MUSIC.glob("*.ogg"):
        if old.stem not in known:
            old.unlink()
    (MUSIC / "songs.json").write_text(json.dumps(about, ensure_ascii=False, separators=(",", ":")), "utf-8")
    spoken = [file.stat().st_size for file in MUSIC.glob("voice-*.ogg")]
    size = sum(file.stat().st_size for file in MUSIC.glob("*.ogg")) - sum(spoken)
    print(f"{len(about['songs'])} songs of {len(about['themes'])} themes for {len(about['tracks'])} tracks, {size / 1e6:.1f} MB; without music: {about.get('without')}; not in these resources: {about['missing']}; "
          f"{len(voices)} voices in {len(spoken)} files, {sum(spoken) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
