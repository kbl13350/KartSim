#!/usr/bin/env python3
"""Writes Unity/Assets/StreamingAssets/Game/room-games.json: what the web client and the services know of the rooms' other games.
   python3 tools/room_games.py
Tracks each game is played on, the days, tasks and channels of the rotation, the rules of the tier races."""
import json
import re

import physics_scene

SRC, SERVER = physics_scene.GAME / "src", physics_scene.GAME.parent / "server-go" / "internal" / "game" / "lobby"
OUT = physics_scene.HERE.parent / "Unity" / "Assets" / "StreamingAssets" / "Game" / "room-games.json"


def read(name):
    return json.loads((SRC / "multiplayer" / name).read_text("utf-8"))


def main():
    rotation, rp, tier = read("rotation.json"), read("rp.json"), read("tier.json")
    giant = re.search(r"giantTracks = \[\]string\{(.*?)\}", (SERVER / "modes.go").read_text("utf-8"), re.S).group(1)
    brawl = (SRC / "multiplayer" / "brawl-tracks.ts").read_text("utf-8")
    deathmatch = json.loads((SERVER / "deathmatch-tracks.json").read_text("utf-8"))["tracks"]
    games = {
        "tracks": {"giant": re.findall(r'"(\w+)"', giant), "brawl": re.findall(r'^\s+"(\w+)"', brawl, re.M), "deathmatch": [one["id"] for one in deathmatch],
                   "brave": ["village_R07"], "flagIndi": rotation["tracks"], "flagTeam": rotation["tracks"], **{mode: rp[mode]["tracks"] for mode in ("rpSpeed", "rpItem")}},
        "modes": rotation["modes"], "duoColors": rotation["duoColors"], "duoPoints": rotation["duoPoints"], "flagDropMs": rotation["drop"], "flagResetMs": rotation["reset"],
        "tier": tier,
    }
    OUT.write_text(json.dumps(games, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print({name: len(tracks) for name, tracks in games["tracks"].items()}, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
