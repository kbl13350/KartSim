"""Machine-wide throughput tuning; all tasks keep their PPO batch size.

The hub owns the controller. Workers report completed training rounds and apply
the requested profile at a round boundary. Each machine is calibrated once per
hardware/runtime fingerprint and task count; the result is stored in a table and
reused, so steady training is never interrupted by periodic re-probing. State
consists only of JSON-compatible values.
"""
import math
import statistics

COUNTS = (1, 2, 3, 4, 6, 8, 12, 16, 24)
WARMUP = 3
SAMPLES = 5
MIN_SECONDS = 30
GAIN = 1.03
SLOW = 0.8
SLOW_SAMPLES = 12
LOW_MEMORY_MB = 1024
MEMORY_BACKOFF_SECONDS = 60
MEMORY_RECOVER_SECONDS = 300


def supported(args):
    """Exclude fixed topologies, evaluation and diagnostic learners."""
    flags = {arg.split("=", 1)[0] for arg in args}
    return not flags.intersection({"--race", "--sim-for", "--remote-workers", "--benchmark-copies"})


def _collect(state, names, reports):
    """Return (failed workers or None, summed fps of one fresh round or None)."""
    fresh = []
    for name in names:
        report = reports.get(name, {})
        report = report if isinstance(report, dict) else {}
        if report.get("failed") and report.get("generation") == state["generation"]:
            workers = report.get("workers")
            return (workers if type(workers) is int and workers > 0 else 0), None
        fps, stamp, age = report.get("fps"), report.get("sample"), report.get("age")
        if (report.get("generation") != state["generation"]
                or report.get("workers") != state["workers"]
                or report.get("envs") != 192 // state["workers"]
                or report.get("evaluating") or type(stamp) not in (int, float)
                or not math.isfinite(stamp) or type(age) not in (int, float)
                or not math.isfinite(age) or not 0 <= age <= 45
                or type(fps) not in (int, float) or not math.isfinite(fps) or fps <= 0
                or stamp <= state["seen"].get(name, -1)):
            return None, None
        fresh.append((name, stamp, fps))
    state["seen"].update({name: stamp for name, stamp, _ in fresh})
    state["warmup"] += 1
    if state["warmup"] <= WARMUP:
        return None, None
    return None, sum(fps for _, _, fps in fresh)


def balance(previous, names, info, reports, now, available=None, fingerprint=None):
    """Return (persistent controller state, per-task request) for one machine."""
    cpus = info.get("cpus")
    cpus = cpus if type(cpus) is int and cpus > 0 else 4
    names = sorted(names)
    state = previous or {}
    table = state.get("table")
    if not isinstance(table, dict) or table.get("fingerprint") != fingerprint:
        table = {"fingerprint": fingerprint, "best": {}, "scores": {}}
    if not names:
        return {"table": table, "generation": state.get("generation", 0)}, None
    # Use a common 192-env batch so changing workers doesn't change learning.
    choices = [n for n in COUNTS if n <= max(1, cpus // len(names))]
    key = f"{len(names)}x{cpus}"
    signature = [names, cpus, info.get("memory_mb"), fingerprint]
    low_memory = type(available) is int and available < LOW_MEMORY_MB

    def request(workers, reason):
        state.update(workers=workers, generation=state.get("generation", 0) + 1,
                     started=now, seen={}, samples=[], warmup=0, slow=0, reason=reason)

    def known():
        workers = table["best"].get(key)
        return workers if workers in choices else None

    def adopt(workers, reason):
        state.update(phase="steady", target=workers)
        if state.get("workers") == workers:
            state.update(reason=reason, slow=0, samples=[])
        else:
            request(workers, reason)

    def calibrate():
        state.update(phase="baseline", scores={}, best=None)
        budget = max(1, cpus * 3 // 4 // len(names))
        request(max(n for n in choices if n <= budget), "首次标定：比较模拟进程数")

    def finish():
        table["best"][key] = state["best"]
        table["scores"][key] = dict(state["scores"])
        adopt(state["best"], "标定完成，已保存并采用最快配置")

    if state.get("signature") != signature:
        state = {"signature": signature, "generation": state.get("generation", 0),
                 "workers": state.get("workers"), "started": now, "seen": {},
                 "samples": [], "warmup": 0, "slow": 0}
        if known():
            adopt(known(), "使用已标定配置")
        else:
            calibrate()
    state["table"] = table

    if low_memory:
        state["memory_ok_since"] = None
        if state["workers"] > choices[0] and now >= state.get("memory_backoff_at", 0):
            # Step down one level per cooldown. A brief dip (game/panel on the same
            # machine) must not collapse all 192 environments into one process.
            lower = max(n for n in choices if n < state["workers"])
            state.update(phase="steady", memory_hold=True,
                         memory_backoff_at=now + MEMORY_BACKOFF_SECONDS)
            request(lower, "内存紧张，减少一档模拟进程")
    elif state.get("memory_hold"):
        if state.get("memory_ok_since") is None:
            state["memory_ok_since"] = now
        elif now - state["memory_ok_since"] >= MEMORY_RECOVER_SECONDS:
            state.update(memory_hold=False, memory_ok_since=None)
            if known():
                adopt(known(), "内存恢复，回到已标定配置")
            else:
                calibrate()

    if state.get("memory_hold"):
        pass
    elif state["phase"] in ("baseline", "up", "down"):
        failed, total = _collect(state, names, reports)
        if failed is not None:
            state["best"] = failed if failed in choices else choices[0]
            finish()
        elif total is not None:
            state["samples"].append(total)
            if len(state["samples"]) >= SAMPLES and now - state["started"] >= MIN_SECONDS:
                score = statistics.median(state["samples"])
                state["scores"][str(state["workers"])] = score
                best = state["best"]
                improved = best is None or score > state["scores"][str(best)] * GAIN
                if improved:
                    state["best"] = state["workers"]
                index = choices.index(state["workers"])
                if state["phase"] in ("baseline", "up") and improved and index + 1 < len(choices):
                    state["phase"] = "up"
                    request(choices[index + 1], "标定中：比较更多模拟进程")
                else:
                    # Probe below the best as well: more processes aren't always faster.
                    best_index = choices.index(state["best"])
                    lower = choices[best_index - 1] if best_index else None
                    if lower is not None and str(lower) not in state["scores"]:
                        state["phase"] = "down"
                        request(lower, "标定中：比较更少模拟进程")
                    else:
                        finish()
    elif state["phase"] == "check":
        failed, total = _collect(state, names, reports)
        if failed is not None:
            adopt(state["target"], "少一档应用失败，恢复已标定配置")
        elif total is not None:
            state["samples"].append(total)
            if len(state["samples"]) >= SAMPLES and now - state["started"] >= MIN_SECONDS:
                score = statistics.median(state["samples"])
                if score > state["slow_score"] * GAIN:
                    table["best"][key] = state["workers"]
                    table["scores"].setdefault(key, {})[str(state["workers"])] = score
                    adopt(state["workers"], "持续变慢，已改用少一档的配置")
                else:
                    adopt(state["target"], "少一档没有更快，恢复已标定配置")
    else:
        failed, total = _collect(state, names, reports)
        expected = table["scores"].get(key, {}).get(str(state["workers"]))
        if failed is not None:
            adopt(failed if failed in choices else choices[0], "配置应用失败，保留当前配置")
        elif total is not None and expected:
            if total < expected * SLOW:
                state["slow"] += 1
                state["samples"].append(total)
            else:
                state.update(slow=0, samples=[])
            if (state["slow"] >= SLOW_SAMPLES and not state.get("checked")
                    and state["workers"] in choices):
                state["checked"] = True
                index = choices.index(state["workers"])
                if index:
                    state.update(phase="check", target=state["workers"],
                                 slow_score=statistics.median(state["samples"]))
                    request(choices[index - 1], "持续变慢，试少一档模拟进程")
    return state, {"generation": state["generation"], "workers": state["workers"],
                   "envs": 192 // state["workers"], "tasks": len(names),
                   "reason": state["reason"]}
