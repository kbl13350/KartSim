"""Read finish awareness and resource use without loading a model or inventing old metrics."""
import json
import math
import re
import statistics

RACE = re.compile(r"^RACE round=\d+ hours=[\d.]+ (\w+) ([\d.]+) s")
FIELDS = ("end_nitro", "end_gauge", "last_charge_remaining_m", "last_use_remaining_m", "final_500_s")


def training_mode(folder, job):
    try:
        config = json.loads((folder / "config.json").read_text("utf-8"))
        enabled = config.get("finish_aware", False)
        if isinstance(enabled, bool):
            return {"enabled": enabled, "source": "config"}
    except (OSError, ValueError, AttributeError):
        pass
    try:
        log = (folder / "log.txt").read_text("utf-8", "replace")
        dims = re.findall(r"\bobsDim=(76|78)\b", log)
        if dims:
            return {"enabled": dims[-1] == "78", "source": "log"}
    except OSError:
        pass
    flags = [arg for arg in job["args"] if arg in ("--finish-aware", "--no-finish-aware")]
    return {"enabled": flags[-1] == "--finish-aware" if flags else None,
            "source": "planned" if flags else "unknown"}


def resource_stats(log_path, recent=10):
    best = latest = best_time = None
    evaluations = []
    for line in log_path.read_text("utf-8", "replace").splitlines() if log_path.exists() else []:
        match = RACE.match(line)
        if not match:
            continue
        latest = {"outcome": match[1], **dict.fromkeys(FIELDS)}
        for key in FIELDS:
            found = re.search(rf"\b{key}=(\S+)", line)
            try:
                value = float(found[1]) if found else None
            except ValueError:
                value = None
            if value is not None and math.isfinite(value) and value >= 0:
                if key != "end_nitro" or value.is_integer():
                    latest[key] = int(value) if key == "end_nitro" else value
        evaluations.append(latest)
        if match[1] != "finished":
            continue
        seconds = float(match[2])
        exact = re.search(r"\|\s*best=([\d.]+)(?=\s|$)", line)
        if exact:
            carried = float(exact[1])
            if best_time is None or carried < best_time:
                best = latest if abs(seconds - carried) <= 0.00501 else None
                best_time = carried
        elif best_time is None or seconds < best_time:
            best_time, best = seconds, latest
    finished = [row for row in evaluations[-recent:] if row["outcome"] == "finished"]
    stocks = [row["end_nitro"] for row in finished if row["end_nitro"] is not None]
    times = [row["final_500_s"] for row in finished if row["final_500_s"] is not None]
    return {"best": best, "last": latest,
            "recent": {"recorded": len(stocks), "zero": stocks.count(0), "finished": len(finished),
                       "final_500_median": statistics.median(times) if times else None}}
