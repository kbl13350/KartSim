"""Standalone official JavaScript 0-ULP replay & fingering verification gate.

This module belongs to ``gpu_engine`` and depends only on the standard library
plus the upstream ``webclone/config.py``, ``rl/fingering.py``,
``rl/fingering_sim.py``, ``bench/kartenv.ts``, and ``live/live-trajectory.ts``
runtime files. It has zero dependency on experimental RL trainers.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from .track_kart import assert_scheme_a_clean


def read_fingering_summary(json_path: Path) -> dict[str, Any]:
    """Read basic timing/ticks/state coverage from an `8ms` fingering JSON."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {json_path}")
    ticks_list = data.get("ticks")
    if not isinstance(ticks_list, list) or not ticks_list:
        raise ValueError(f"Missing non-empty 'ticks' array in {json_path}")
    timing = data.get("timing") if isinstance(data.get("timing"), dict) else {}
    tick_ms = int(timing.get("tickMs", timing.get("tick_ms", 8)) or 8)
    n_ticks = len(ticks_list)
    race = data.get("race") if isinstance(data.get("race"), dict) else {}
    race_ms = race.get("raceMs")
    if race_ms is None:
        race_ms = n_ticks * tick_ms
    race_ms_i = int(round(float(race_ms)))
    has_states = all(
        isinstance(t, dict)
        and isinstance(t.get("state"), list)
        and len(t["state"]) >= 9
        and all(isinstance(v, (int, float)) and math.isfinite(float(v)) for v in t["state"][:9])
        for t in ticks_list
    )
    return {
        "ticks": n_ticks,
        "tick_ms": tick_ms,
        "race_ms": race_ms_i,
        "race_s": race_ms_i / 1000.0,
        "has_states": has_states,
        "raw": data,
    }


def verify_js_replay(
    fingering_path: Path,
    track_id: str,
    expected_race_ms: int,
    *,
    expected_ticks: int | None = None,
    expect_finish: bool = True,
    check_states: bool = True,
    node_bin: str | None = None,
) -> dict[str, Any]:
    """Strict official JS `KartEnv(dualBoost='keys')` + `driveByEdges` replay parity verification.

    Pure CPU (zero PyTorch/Triton/CUDA imports):
      - `expect_finish=True` (default, full-race PB): requires `done == 'finished'`,
        `raceMs == expected_race_ms`, `ticks == expected_ticks`, `rescues == 0`,
        `strayedAtTick == -1`, and `maxPosErr == 0`.
      - `expect_finish=False` (short probe): does NOT require `done == 'finished'`;
        passes once all `expected_ticks` complete cleanly with `rescues == 0`,
        `strayedAtTick == -1`, and `maxPosErr == 0`.
    """
    webclone_dir = Path(__file__).resolve().parent.parent
    rl_dir = webclone_dir / "rl"
    for folder in (str(rl_dir), str(webclone_dir)):
        if folder not in sys.path:
            sys.path.insert(0, folder)

    import config as project_config  # noqa: PLC0415
    import fingering_sim as fingering_sim_mod  # noqa: PLC0415

    node_exe = (
        node_bin
        if (node_bin and Path(node_bin).is_file())
        else (fingering_sim_mod.node() or node_bin or shutil.which("node"))
    )
    if not node_exe:
        raise RuntimeError("Node.js not found for official JS KartEnv verification")

    client_dir = project_config.CLIENT
    track_file = fingering_sim_mod._track(track_id)
    fingering_sim_mod._program(node_exe)

    probe_ts = client_dir / f"_gpu_engine_verify_{os.getpid()}.ts"
    probe_mjs = client_dir / f"_gpu_engine_verify_{os.getpid()}.mjs"
    probe_src = """
import { readFileSync } from "node:fs";
import { KartEnv } from "./kartenv";
import { driveByEdges, parseTrajectory } from "./live-trajectory";
const [fp, trackFile] = process.argv.slice(2);
const raw = JSON.parse(readFileSync(fp, "utf8").replace(/^\\uFEFF/, ""));
const tr = parseTrajectory(raw);
const env = new KartEnv({
  physicsVersion: tr.physicsVersion,
  track: trackFile, trackId: tr.track, param: "practiceV1-param.xml",
  laps: tr.laps, tickMs: tr.tickMs, kartItemId: tr.kart, kartBuild: tr.build,
  speedGrade: tr.speed, version: tr.region, booster: tr.booster === 1, dualBoost: "keys",
});
const drv = driveByEdges(env);
env.reset();
let strayed = -1, maxPosErr = 0, played = 0;
for (let i = 0; i < tr.ticks.length && !env.done; i++, played++) {
  drv.edges = tr.ticks[i]!.edges!;
  env.step(drv.held);
  const kept = tr.ticks[i]!.state;
  if (kept && kept.length >= 9) {
    const p = env.v.body.position;
    const dx = Math.abs(p.x - kept[0]!) + Math.abs(p.y - kept[1]!) + Math.abs(p.z - kept[2]!);
    if (dx > maxPosErr) maxPosErr = dx;
    if (strayed < 0 && (dx > 1e-3 || env.v.state.nitro !== kept[7] || env.v.runtime.physicsState !== kept[8])) {
      strayed = i;
    }
  }
}
console.log(JSON.stringify({
  done: env.done || "unfinished",
  physicsVersion: env.physicsVersion,
  raceMs: env.raceMs,
  ticks: played,
  rescues: env.rescues,
  strayedAtTick: strayed,
  maxPosErr,
}));
""".lstrip()
    try:
        probe_ts.write_text(probe_src, encoding="utf-8")
        build = subprocess.run(
            [node_exe, "esbuild-bench.mjs", probe_ts.name, probe_mjs.name],
            cwd=client_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        if build.returncode != 0:
            raise RuntimeError(f"esbuild JS verifier failed:\n{build.stdout}\n{build.stderr}")
        run = subprocess.run(
            [node_exe, probe_mjs.name, str(fingering_path), track_file],
            cwd=client_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        if run.returncode != 0:
            raise RuntimeError(f"JS KartEnv replay failed:\n{run.stdout}\n{run.stderr}")
        summary = json.loads(run.stdout.strip().splitlines()[-1])
        eff_expected_ticks = int(expected_ticks) if expected_ticks is not None else int(expected_race_ms // 8)
        played_ticks = int(summary.get("ticks", -1))
        rescues = int(summary.get("rescues", -1))
        strayed_at = int(summary.get("strayedAtTick", -1))
        raw_err = summary.get("maxPosErr")
        max_pos_err = float(raw_err) if isinstance(raw_err, (int, float)) else float("nan")

        if expect_finish:
            if (
                summary.get("done") != "finished"
                or int(summary.get("raceMs", -1)) != int(expected_race_ms)
                or played_ticks != eff_expected_ticks
                or rescues != 0
            ):
                raise RuntimeError(
                    f"JS KartEnv replay mismatch: got {summary}, expected finished "
                    f"raceMs={expected_race_ms} ticks={eff_expected_ticks} rescues=0"
                )
        else:
            if played_ticks != eff_expected_ticks or rescues != 0:
                raise RuntimeError(
                    f"JS KartEnv short-probe mismatch: got {summary}, expected "
                    f"ticks={eff_expected_ticks} rescues=0"
                )

        if check_states and strayed_at >= 0:
            raise RuntimeError(
                f"JS KartEnv state divergence at tick {strayed_at} (maxPosErr={raw_err})"
            )
        if strayed_at != -1 or not math.isfinite(max_pos_err) or max_pos_err != 0.0:
            raise RuntimeError(
                f"JS KartEnv 0-ULP divergence: strayedAtTick={strayed_at}, maxPosErr={raw_err}"
            )
        return summary
    finally:
        probe_ts.unlink(missing_ok=True)
        probe_mjs.unlink(missing_ok=True)


def run_official_js_zero_ulp_check(
    fingering_json: Path,
    track: str,
    *,
    webclone: Path,
    py_bin: str = sys.executable,
    node_bin: str | None = None,
    expect_finish: bool = True,
    require_finished: bool | None = None,
    check_states: bool | str = "auto",
    timeout_s: int = 180,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Verify an exported `8ms` fingering JSON via `rl/fingering.py check` + official JS `0-ULP` replay.

    Always runs with `CUDA_VISIBLE_DEVICES=""` (pure CPU Node.js + Python).
    """
    eff_expect_finish = bool(expect_finish) if require_finished is None else bool(require_finished)
    assert_scheme_a_clean(fingering_json)
    if not fingering_json.is_file():
        return {"passed": False, "stage": "exists", "error": f"file not found: {fingering_json}"}

    rl_dir = webclone / "rl"
    run_fn = runner or subprocess.run
    cpu_env = {
        **os.environ,
        "CUDA_VISIBLE_DEVICES": "",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "PYTHONPATH": f"{rl_dir}{os.pathsep}{webclone / 'live'}{os.pathsep}{webclone}",
    }
    resolved_node = node_bin or shutil.which("node") or "node"
    if Path(resolved_node).is_file():
        cpu_env["PATH"] = f"{Path(resolved_node).parent}{os.pathsep}{cpu_env.get('PATH', '')}"

    try:
        info = read_fingering_summary(fingering_json)
    except Exception as exc:  # noqa: BLE001
        return {"passed": False, "stage": "read_json", "error": str(exc)}

    if info["tick_ms"] != 8:
        return {"passed": False, "stage": "timing", "error": f"expected tickMs=8, got {info['tick_ms']}"}
    eff_check_states = bool(info["has_states"]) if check_states == "auto" else bool(check_states)
    if check_states is True and not info["has_states"]:
        return {"passed": False, "stage": "states", "error": "missing finite 9-d per-tick reference states"}

    chk_cmd = [py_bin, str(rl_dir / "fingering.py"), "check", str(fingering_json)]
    try:
        chk = run_fn(chk_cmd, cwd=str(rl_dir), env=cpu_env, capture_output=True, text=True, timeout=60)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"passed": False, "stage": "fingering_check", "error": str(exc)}
    if chk.returncode != 0:
        return {
            "passed": False,
            "stage": "fingering_check",
            "returncode": chk.returncode,
            "error": (chk.stderr or chk.stdout or "").strip()[-400:],
        }

    expected_ticks = int(info["ticks"])
    expected_ms = int(expected_ticks * info["tick_ms"])
    js_code = (
        "import json, sys; from pathlib import Path; "
        f"sys.path.insert(0, {str(webclone)!r}); "
        "from gpu_engine.js_gate import verify_js_replay; "
        f"res = verify_js_replay(Path({str(fingering_json)!r}), {track!r}, {expected_ms}, "
        f"expected_ticks={expected_ticks!r}, expect_finish={eff_expect_finish!r}, "
        f"check_states={eff_check_states!r}, node_bin={node_bin!r}); "
        "print(json.dumps(res))"
    )
    js_cmd = [py_bin, "-u", "-c", js_code]
    try:
        js_proc = run_fn(js_cmd, cwd=str(webclone), env=cpu_env, capture_output=True, text=True, timeout=timeout_s)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"passed": False, "stage": "js_replay", "error": str(exc)}
    if js_proc.returncode != 0:
        return {
            "passed": False,
            "stage": "js_replay",
            "returncode": js_proc.returncode,
            "error": (js_proc.stderr or js_proc.stdout or "").strip()[-400:],
        }

    try:
        lines = [ln for ln in (js_proc.stdout or "").strip().splitlines() if ln.strip()]
        summary = json.loads(lines[-1])
    except Exception as exc:  # noqa: BLE001
        return {"passed": False, "stage": "js_parse", "error": f"failed parsing JS replay output: {exc}"}

    if not isinstance(summary, dict):
        return {"passed": False, "stage": "js_parse", "error": f"unexpected summary type: {type(summary).__name__}"}

    zero_ulp_ok = (
        summary.get("strayedAtTick") == -1
        and isinstance(summary.get("maxPosErr"), (int, float))
        and math.isfinite(float(summary["maxPosErr"]))
        and float(summary["maxPosErr"]) == 0.0
    )
    rescues_ok = summary.get("rescues") == 0
    ticks_ok = summary.get("ticks") == expected_ticks
    if eff_expect_finish:
        full_ok = (
            zero_ulp_ok
            and rescues_ok
            and ticks_ok
            and summary.get("done") == "finished"
            and summary.get("raceMs") == expected_ms
        )
    else:
        full_ok = zero_ulp_ok and rescues_ok and ticks_ok

    return {
        "passed": bool(full_ok),
        "stage": "done" if full_ok else "js_parity_mismatch",
        "expect_finish": eff_expect_finish,
        "expected_ms": expected_ms,
        "ticks": expected_ticks,
        "race_s": info["race_s"],
        "js_summary": summary,
    }


__all__ = [
    "read_fingering_summary",
    "verify_js_replay",
    "run_official_js_zero_ulp_check",
]
