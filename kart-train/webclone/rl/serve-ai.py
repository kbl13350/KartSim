"""The offline web version (webclone/serve.py, used as it is) plus the AI's replays.

  python serve-ai.py --port 8787        then open http://127.0.0.1:8787/

Every ghosts/<trackId>_<driver>_<milliseconds>.ksv file is listed in the game under 单人游戏 -> 回放 -> 联赛回放,
ahead of the replays the mirror captured from the live site, and can be watched there. The captured ones have no
replay file in the mirror; asking for one answers "no replay" here instead of an empty file.

A replay file names its kart by item number. The game files the practice kart as number 0, and this client
refuses to play number 0 back, so the replays here carry another kart's looks: the AI's are exported that way, and one
recorded by the game itself has to go through bench/ksv-relook first. The rows say so.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import threading
import urllib.parse
import uuid
import zlib
from http.server import ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import serve  # noqa: E402  (webclone/serve.py)

GHOSTS = HERE / "ghosts"
CAPTURED = pathlib.Path(serve.API_DUMP) / "api_timeattack_featured.json"
NAME = re.compile(r"(?P<track>.+)_(?P<driver>[^_]+)_(?P<ms>\d+)\.ksv", re.IGNORECASE)
REPLAY_LOCK = threading.RLock()


def captured_replays() -> list[dict]:
    try:
        return json.loads(CAPTURED.read_text("utf-8")).get("replays", [])
    except (OSError, ValueError):
        return []


def race_time(ms: int) -> str:
    """01:54:03, as the game writes a record."""
    return f"{ms // 60000:02d}:{ms // 1000 % 60:02d}:{ms % 1000 // 10:02d}"


def ai_replays() -> list[tuple[dict, pathlib.Path]]:
    """One 联赛回放 row per replay file in ghosts/, fastest first within a track."""
    track_names = {row.get("trackId", "").lower(): row.get("trackName", "") for row in captured_replays()}
    rows = []
    for file in GHOSTS.glob("*.ksv"):
        match = NAME.fullmatch(file.name)
        if not match:
            continue
        track, driver, ms = match["track"], match["driver"], int(match["ms"])
        track_name = track_names.get(track.lower(), "")
        kart = re.fullmatch(r"AI-k(\d+)", driver, re.IGNORECASE)
        probe_kart = re.fullmatch(r"AI-probe-k(\d+)", driver, re.IGNORECASE)
        probe = driver.lower().startswith("ai-probe")
        kart_name = f"车型 {(kart or probe_kart)[1]}" if kart or probe_kart else "练习用卡丁车 V1"
        note = (f"诊断回放（{kart_name}；最远进度，不计最快成绩）" if probe else
                f"AI 跑法（{kart_name}）" if kart else
                ("AI 跑法" if driver.upper() == "AI" else "游戏里录的跑法") + "（练习车 V1），画面里的车是借用外观")
        rows.append(({
            # The game asks for the file by this number, so it has to stay the same for a file.
            "id": 100000 + zlib.crc32(file.name.lower().encode()) % 900000,
            "title": f"{track_name or track} {driver} {race_time(ms)}",
            "note": note,
            "trackId": track, "trackName": track_name, "speed": 7, "booster": 0,
            "accountId": "ai", "nickname": driver, "kartName": kart_name, "bestMs": ms,
            "byteSize": file.stat().st_size, "createdBy": driver, "createdAt": int(file.stat().st_mtime * 1000),
            "deletable": True,
        }, file))
    return sorted(rows, key=lambda item: (item[0]["trackId"].lower(), item[0]["bestMs"]))


def delete_replay(ident: int) -> bool:
    """Archive only the selected recording, keeping every training checkpoint available for re-export."""
    with REPLAY_LOCK:
        local = next((file for row, file in ai_replays() if row["id"] == ident), None)
        captured = captured_replays()
        if local is None and not any(row.get("id") == ident for row in captured):
            return False
        archive = GHOSTS / "archive" / f"deleted-{uuid.uuid4().hex}"
        archive.mkdir(parents=True)
        if local is not None:
            # Both paths are derived from our own listing, never a path sent by the browser.
            source, target = local.resolve(), (archive / local.name).resolve()
            if source.parent != GHOSTS.resolve() or target.parent != archive.resolve():
                raise ValueError("invalid replay path")
            source.replace(target)
        else:
            original = CAPTURED.read_bytes()
            (archive / CAPTURED.name).write_bytes(original)
            payload = json.loads(original)
            payload["replays"] = [row for row in captured if row.get("id") != ident]
            temporary = CAPTURED.with_name(f"{CAPTURED.name}.{uuid.uuid4().hex}.tmp")
            temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", "utf-8")
            temporary.replace(CAPTURED)
        return True


class Handler(serve.Handler):
    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/ai/ping":
            return self._json(200, {"server": "kart-ai", "replays": len(ai_replays())})
        if url.path == "/api/timeattack/featured":
            with REPLAY_LOCK:
                return self._json(200, {"replays": [row for row, _ in ai_replays()]
                                   + [{**row, "deletable": True} for row in captured_replays()]})
        if url.path == "/api/timeattack/featured/replay":
            wanted = urllib.parse.parse_qs(url.query).get("id", [""])[0]
            with REPLAY_LOCK:
                for row, file in ai_replays():
                    if str(row["id"]) == wanted:
                        return self._send(200, file.read_bytes())
            return self._json(404, {"error": "REPLAY_NOT_FOUND"})
        return super().do_GET()

    def do_POST(self):
        if urllib.parse.urlsplit(self.path).path != "/api/timeattack/featured/delete":
            return super().do_POST()
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if origin and origin not in (f"http://{host}", f"https://{host}"):
            self.close_connection = True
            return self._json(403, {"error": "LOCAL_ORIGIN_REQUIRED"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError("invalid JSON request")
            body = json.loads(self.rfile.read(length))
            ident = body.get("id") if isinstance(body, dict) else None
            if type(ident) is not int or ident <= 0:
                raise ValueError("invalid replay id")
        except (ValueError, UnicodeError):
            self.close_connection = True
            return self._json(400, {"error": "INVALID_REPLAY_ID"})
        try:
            deleted = delete_replay(ident)
        except (OSError, ValueError):
            return self._json(500, {"error": "REPLAY_DELETE_FAILED"})
        return self._json(200, {"deleted": True}) if deleted else self._json(404, {"error": "REPLAY_NOT_FOUND"})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    print(f"offline web version with {len(ai_replays())} AI replay(s) from {GHOSTS}")
    print(f"open http://{args.host}:{args.port}/")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
