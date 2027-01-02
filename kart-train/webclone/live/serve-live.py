"""The AI page: the offline web version built from source, with the trained driver wired in.

  python serve-live.py [--port 8895]      then open http://127.0.0.1:8895/

Serves one manual / AI / trajectory playback page built by `python live.py build` (webclone/KartSim-src/client/dist-ai), and everything else exactly
like the offline web version does (webclone/rl/serve-ai.py: the game files of webclone/site, the offline account,
the AI replays). On top of that, the driver files of webclone/live/drivers:
  /ai/drivers                 [{id, track, kart, name, laps, seconds, source}]
  /ai/driver/<id>.json        one driver; id is <track> or <track>-k<kart>
and /ai/race-export, the last race the page wrote down as a 指法 file. A finished race the player drove in the
page's 录制示范 mode is also kept in webclone/local/demos (rl/demos.py), where the training panel reads it.
The training panel launches this page on 8895. Legacy standalone servers remain available through their Python commands.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import mimetypes
import pathlib
import posixpath
import re
import sys
import threading
import urllib.parse
from http.server import ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
WEBCLONE = HERE.parent
sys.path.insert(0, str(WEBCLONE))
sys.path.insert(0, str(WEBCLONE / "rl"))
import config
import appearance
import demos
import fingering
import frequency
import race_options
_spec = importlib.util.spec_from_file_location("serve_ai", WEBCLONE / "rl" / "serve-ai.py")
serve_ai = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(serve_ai)

PAGE = WEBCLONE / "KartSim-src" / "client" / "dist-ai"
MIRROR = WEBCLONE / "KartSim-src" / "mirror"
SITE = WEBCLONE / "site"
DRIVERS = HERE / "drivers"
DRIVER = re.compile(r"/ai/driver/([A-Za-z0-9_\-]+)\.json")
EXPORT_LOCK = threading.Lock()
LATEST_EXPORT: bytes | None = None
MAX_EXPORT_BYTES = 32 * 1024 * 1024


def export_filename(data: dict) -> str:
    race = data.get("race") if isinstance(data, dict) else None
    race = race if isinstance(race, dict) else {}
    kart = race.get("kart") if isinstance(race.get("kart"), dict) else {}
    pet = race.get("flyingPet") if isinstance(race.get("flyingPet"), dict) else {}

    def safe_part(value, fallback):
        part = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "")).strip("_-")
        return part or fallback

    track = safe_part(race.get("trackId"), "unknown-map")
    kart_id = safe_part(kart.get("itemId", 0), "0")
    try:
        seconds = float(race.get("raceMs")) / 1000
    except (TypeError, ValueError):
        seconds = 0
    time_part = f"{seconds:.3f}" if math.isfinite(seconds) and seconds >= 0 else "unknown-time"
    pet_id = pet.get("itemId")
    pet_part = f"Pet{safe_part(pet_id, 'unknown')}" if pet.get("equipped") and pet_id is not None else \
        "Fly" if pet.get("equipped") else "NoFly"
    timing = data.get("timing") if isinstance(data, dict) else None
    timing = timing if isinstance(timing, dict) else {}
    try:
        repeat = int(timing.get("repeat", race.get("repeat", frequency.DEFAULT_REPEAT)))
    except (TypeError, ValueError):
        repeat = frequency.DEFAULT_REPEAT
    try:
        race_tag = race_options.tag(race.get("mode"), race.get("speedVersion"), race.get("speedTier"), race.get("build"))
    except ValueError:
        race_tag = ""
    return f"{track}_k{kart_id}_{pet_part}_{time_part}{race_tag.replace('-', '_')}{frequency.tag(repeat, '_')}.json"


def drivers() -> list[dict]:
    rows = []
    for path in sorted(DRIVERS.glob("*.json")):
        if path.name.endswith(("-ref.json", ".tmp.json")):
            continue
        file = json.loads(path.read_text("utf-8"))
        rows.append({"id": path.stem, "kart": file.get("kart", 0),
                     "repeat": int(file.get("repeat", frequency.DEFAULT_REPEAT)),
                     "mode": file.get("mode", race_options.DEFAULT_MODE),
                     "speedVersion": file.get("speedVersion", race_options.DEFAULT_VERSION),
                     "speedTier": file.get("speedTier", race_options.DEFAULT_TIER),
                     # only a driver of a built kart carries its garage build
                     **{key: file[key] for key in ("build", "buildLabel") if file.get(key)},
                     **{key: file[key] for key in ("track", "name", "laps", "seconds", "source")}})
    return rows


class Handler(serve_ai.Handler):
    def do_GET(self):
        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if path == "/ai/appearance":
            try:
                return self._json(200, {"settings": appearance.load()})
            except (OSError, ValueError) as error:
                return self._json(500, {"error": f"外观设置读取失败：{error}"})
        if path in ("/ai/race-export", "/ai/status"):
            with EXPORT_LOCK:
                payload = LATEST_EXPORT
            if path == "/ai/status":
                if payload is None:
                    return self._json(200, {"available": False})
                data = json.loads(payload)
                ticks = data.get("ticks")
                available = isinstance(ticks, list) and len(ticks) > 0
                return self._json(200, {"available": available, "race": data.get("race"), "timing": data.get("timing"),
                                        "exportedAt": data.get("exportedAt")})
            if payload is None:
                return self._json(404, {"error": "NO_RACE_EXPORT"})
            try:
                if not isinstance(json.loads(payload).get("ticks"), list) or not json.loads(payload).get("ticks"):
                    return self._json(404, {"error": "NO_RACE_EXPORT"})
            except (TypeError, ValueError):
                return self._json(404, {"error": "NO_RACE_EXPORT"})
            data = json.loads(payload)
            return self._send(200, payload, "application/json; charset=utf-8", {
                "Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{export_filename(data)}"'})
        if path == "/ai/ping":
            return self._json(200, {"server": "kart-ai-live", "driverIndexVersion": 2,
                                    "drivers": [row["id"] for row in drivers()]})
        if path == "/ai/drivers":
            return self._json(200, drivers())
        wanted = DRIVER.fullmatch(path)
        if wanted:
            file = DRIVERS / f"{wanted[1]}.json"
            if not file.is_file() or file.name.endswith(("-ref.json", ".tmp.json")):
                return self._json(404, {"error": "NO_SUCH_DRIVER"})
            return self._send(200, file.read_bytes(), "application/json; charset=utf-8", {"Cache-Control": "no-store"})
        return super().do_GET()

    def do_POST(self):
        global LATEST_EXPORT
        if urllib.parse.urlsplit(self.path).path != "/ai/race-export":
            return super().do_POST()
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if origin and origin not in (f"http://{host}", f"https://{host}"):
            return self._json(403, {"error": "LOCAL_ORIGIN_REQUIRED"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_EXPORT_BYTES or self.headers.get_content_type() != "application/json":
                raise ValueError("invalid export")
            body = json.loads(self.rfile.read(length))
            if (not isinstance(body, dict) or body.get("format") != "kart-ai-live-trajectory-v1"
                    or not isinstance(body.get("ticks"), list) or not body["ticks"]):
                raise ValueError("invalid export")
            fingering.physics_version(body)
            payload = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(payload) > MAX_EXPORT_BYTES:
                raise ValueError("export too large")
        except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
            return self._json(400, {"error": "INVALID_RACE_EXPORT"})
        with EXPORT_LOCK:
            LATEST_EXPORT = payload
        # 录制示范: a finished race the player drove also goes into the panel's 玩家示范 library, on disk.
        try:
            demo = demos.save(body)
        except OSError as error:
            print(f"玩家示范没有存下来：{error}", flush=True)
            demo = None
        return self._json(200, {"saved": True, "ticks": len(body["ticks"]), "demo": demo})

    def _static(self, path):
        clean = urllib.parse.unquote(path.split("?")[0])
        rel = posixpath.normpath("/index.html" if clean == "/" else clean).lstrip("/")
        if not rel.startswith(".."):
            # The page built from source first; then the stock code serves webclone/site; the source tree's own
            # resource mirror only for files the site does not have.
            for base in (PAGE, None, MIRROR):
                if base is None:
                    if (SITE / rel).is_file():
                        break
                    continue
                full = base / rel
                if full.is_file():
                    ctype = mimetypes.guess_type(full.name)[0] or "application/octet-stream"
                    if full.suffix in (".js", ".mjs"):
                        ctype = "text/javascript"
                    return self._send(200, full.read_bytes(), ctype, {"Cache-Control": "no-store"})
        return super()._static(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=config.LIVE_PORT)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    if not (PAGE / "index.html").is_file():
        raise SystemExit("AI 页面还没打包，改用：python live.py page（它会先打包再开）")
    print(f"AI 页面服务已启动（AI 司机 {len(drivers())} 个），下面是访问记录，不用管。", flush=True)
    print(f"地址：http://{args.host}:{args.port}/", flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
