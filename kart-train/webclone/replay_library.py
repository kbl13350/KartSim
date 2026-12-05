"""Local replay catalog shared by the workspace and the training panel."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import threading

HERE = Path(__file__).resolve().parent


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


race = _module("replay_library_race", HERE / "race-viewer/serve.py")


class ReplayLibrary:
    """Only explicit local library files are addressable; IDs reveal no paths."""

    def __init__(self, directory, node):
        self.directory, self.node = Path(directory).resolve(), node
        self.lock = threading.Lock()
        self.cache = {}

    def files(self):
        if not self.directory.is_dir():
            return {}
        return {hashlib.sha256(p.name.encode()).hexdigest()[:20]: p
                for p in sorted(self.directory.glob("*.json"))
                if p.is_file() and p.resolve().is_relative_to(self.directory)}

    def read(self, ident):
        path = self.files().get(ident)
        if path is None:
            raise KeyError("回放不存在")
        stamp = (path.stat().st_mtime_ns, path.stat().st_size)
        with self.lock:
            previous = self.cache.get(ident)
            if previous and previous[0] == stamp:
                return previous[1]
            raw = race.load_race(path, self.node)
            self.cache[ident] = (stamp, raw)
            return raw

    def delete(self, ident):
        path = self.files().get(ident)
        if path is None:
            raise KeyError("回放不存在")
        with self.lock:
            self.cache.pop(ident, None)
            path.unlink()
        return path

    def catalog(self):
        results = []
        for ident, path in self.files().items():
            try:
                data = json.loads(self.read(ident))
                meta = data["metadata"]
                standings = data.get("standings") or []
                winner = next((row for row in standings if row.get("raceMs") is not None), None)
                finished = bool(standings) and all(row.get("raceMs") is not None for row in standings)
                solo = standings[0] if len(standings) == 1 else {}
                duration = meta["ticks"] * meta["tickMs"] / 1000
                results.append({"id": ident, "name": path.stem,
                    "track": meta["track"], "kart": meta["kart"],
                    "participants": len(data["participants"]), "laps": meta["laps"],
                    "seconds": duration, "durationSeconds": duration,
                    "finished": finished, "raceMs": winner.get("raceMs") if winner else None,
                    "outcome": solo.get("outcome"), "distance": solo.get("distance"),
                    "lap": solo.get("lap"), "source": (meta.get("replay") or {}).get("source"),
                    "url": f"/race/?id={ident}"})
            except (ValueError, OSError) as error:
                results.append({"id": ident, "name": path.stem, "error": str(error)[:240]})
        return results
