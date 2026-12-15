#!/usr/bin/env python3
"""V22.1 Cloud 2-Minute Pre-Flight Gate & 5M-Step A/B Benchmark (`arch` & `key_mode`).

Runs three strictly Scheme-A gates on Blackwell G4 / A100 GPUs (and supports pure-CPU `--dry-run`
plus unit-testable helper APIs without touching CUDA on local Windows hosts):

  Gate 1 — `L+R` simultaneous keys + `SBoost_tap` + `V22ToggleEnvAdapter` -> canonical `strict=True`
           `8ms` fingering JSON -> `rl/fingering.py check` + official Node.js `0-ULP` replay parity
           (`expect_finish=False` for short probes) + four-wheel grounded boost audit (`airborne_starts == 0`).
  Gate 2 — `122-d` observation zero-NaN/Inf contract check + `envs=1024/2048` pure rollout SPS
           and real end-to-end PPO (rollout + 2-3 epoch updates + det eval) effective SPS.
  Gate 3 — Controlled 5M-step A/B comparison supporting `--ab-kind arch` (`simba` vs `macro_transformer`)
           and `--ab-kind key_mode` (`direct` vs `toggle`) with identical seed, track, kart, and step
           budget, emitting structured JSON + Markdown table (`det_dist_m @ 614k / 5M`, `peak_dist_m`,
           `explained_variance`, `best_det_s`, `best_clean_s`, `effective_sps`, `airborne_starts`).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

V22_OBS_DIM = 122
V22_NUM_HEADS = 6
V22_ACTION_REPEAT = 2  # 16ms decision period = 2 x 8ms native ticks
V22_DEFAULT_MILESTONES: tuple[int, ...] = (614_400, 5_000_000)

# V22.1 calibrated pure-time reward defaults (shared across Gate 2/3 & Supervisor)
V22_DEFAULT_PROG_REWARD_SCALE = 0.05
V22_DEFAULT_TIME_PENALTY = 0.045
V22_DEFAULT_FINISH_BONUS = 50.0
V22_DEFAULT_FAIL_PENALTY = 5.0
V22_DEFAULT_MILESTONE_STEPS = "25000000,60000000,120000000"

# STRICT Scheme A purity guard: NEVER reference or load competitor traces / legacy top6 datasets.
_SCHEME_A_FORBIDDEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"competitor[_\-]?intel", re.IGNORECASE),
    re.compile(r"omystico", re.IGNORECASE),
    re.compile(r"_top6_dataset", re.IGNORECASE),
    re.compile(r"ksv[\-_]ref[\-_]", re.IGNORECASE),
    re.compile(r"v18_exp_shards", re.IGNORECASE),
    re.compile(r"pure[\-_]cpp20[\-_]cuda[\-_]native", re.IGNORECASE),
    re.compile(r"(?:^|[/\\_\-.])(?:id[=_\-]?)?(?:390|389|385)(?:$|[/\\_\-.])", re.IGNORECASE),
)


def is_scheme_a_clean_text(text: str) -> bool:
    """Return True iff `text` contains zero forbidden Scheme-A patterns."""
    norm = str(text).replace("\\", "/")
    return not any(pat.search(norm) for pat in _SCHEME_A_FORBIDDEN_PATTERNS)


def assert_scheme_a_clean_path(path: Path | str) -> Path:
    """Raise ValueError if `path` violates STRICT Scheme A."""
    p = Path(path)
    if not is_scheme_a_clean_text(str(p)):
        raise ValueError(f"STRICT Scheme A violation in path: {p}")
    return p


def validate_v22_cli_scheme_a(cmd: Sequence[str]) -> None:
    """Fail closed if any CLI argument references forbidden competitor/legacy data."""
    joined = " ".join(str(x) for x in cmd)
    if not is_scheme_a_clean_text(joined):
        raise ValueError(f"STRICT Scheme A violation in CLI command: {joined}")


def detect_webclone_root(explicit: Path | None = None) -> Path:
    """Resolve `kart-train/webclone` root directory."""
    if explicit is not None:
        return Path(explicit).resolve()
    here = Path(__file__).resolve()
    for cand in (here.parent.parent, Path.cwd(), Path.cwd() / "kart-train" / "webclone"):
        if (cand / "rl").is_dir() and (cand / "bench").is_dir():
            return cand.resolve()
    return here.parent.parent


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


@dataclass
class GateResult:
    gate: str
    passed: bool
    elapsed_s: float
    summary: str
    details: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Gate 1 helpers: L+R simultaneous keys + SBoost_tap + Grounded Audit + JS 0-ULP
# ---------------------------------------------------------------------------

def build_gate1_probe_actions(num_steps: int = 240, *, key_mode: str = "direct") -> np.ndarray:
    """Build deterministic `(num_steps, 6)` uint8 actions exercising all V22 6-head mechanics.

    Action columns: `[L, R, Drift, Nitro, Exceed, SBoost_tap]`.
    Exercises:
      - Straight acceleration (`L=0, R=0`)
      - Right drift + counter-steer
      - Simultaneous `L=1 & R=1` (New-Cut / TokTok / double-drift)
      - `SBoost_tap=1` (mapped to 0ms `up=2` on sub-tick 0 and `up=1` on sub-tick 1)
      - `Nitro=1` and `Exceed=1` triggers
    In `key_mode="toggle"`, converts the desired held state `[L, R, Drift]` into edge toggles
    (XOR against previous desired held state) while keeping pulse heads `[Nitro, Exceed, SBoost_tap]` direct.
    """
    n = max(32, int(num_steps))
    desired = np.zeros((n, V22_NUM_HEADS), dtype=np.uint8)

    # Phase 1 [10..34]: right drift + nitro/sboost pulse
    desired[10:24, 1] = 1  # R
    desired[12:22, 2] = 1  # Drift
    desired[22:30, 0] = 1  # counter-steer L
    desired[26, 5] = 1     # SBoost_tap
    desired[28, 3] = 1     # Nitro

    # Phase 2 [40..84]: explicit simultaneous L=1 & R=1 (New-Cut / TokTok) with drift + SBoost_tap
    desired[40:56, 0] = 1
    desired[40:56, 1] = 1  # L+R simultaneous hold!
    desired[44:52, 2] = 1  # Drift while L+R held
    desired[56:64, 0] = 1
    desired[58, 5] = 1     # SBoost_tap
    desired[62, 3] = 1     # Nitro
    desired[66, 4] = 1     # Exceed

    # Phase 3 [90..min(n, 160)]: alternating L+R micro-taps + drift + boost pulses
    end3 = min(n, 160)
    for t in range(90, end3):
        phase = (t - 90) % 24
        if phase < 8:
            desired[t, 0] = 1
            desired[t, 2] = 1 if phase < 5 else 0
        elif phase < 14:
            desired[t, 0] = 1
            desired[t, 1] = 1  # L+R overlap
        elif phase < 20:
            desired[t, 1] = 1
        if phase == 16:
            desired[t, 5] = 1  # SBoost_tap
        if phase == 18:
            desired[t, 3] = 1  # Nitro
        if phase == 20:
            desired[t, 4] = 1  # Exceed

    if key_mode == "direct":
        return desired
    if key_mode == "toggle":
        out = desired.copy()
        prev = np.zeros((3,), dtype=np.uint8)
        for t in range(n):
            cur = desired[t, :3]
            out[t, :3] = np.bitwise_xor(cur, prev)
            prev = cur
        return out
    raise ValueError(f"Unsupported key_mode: {key_mode!r}")


def audit_airborne_boost_starts(
    export_meta: dict[str, Any] | None = None,
    telemetry: dict[str, Any] | None = None,
    *,
    require_explicit_metric: bool = True,
) -> dict[str, Any]:
    """Audit four-wheel grounded boost constraint (`airborne_starts == 0`).

    Searches `telemetry`, `export_meta`, `export_meta['v22_audit']`, `export_meta['race']['v22Audit']`,
    and `export_meta['audit']` for `airborne_starts` (or `airborneStarts`).
    """
    candidates: list[tuple[str, Any]] = []
    for src_name, src in (("telemetry", telemetry), ("export_meta", export_meta)):
        if not isinstance(src, dict):
            continue
        for key in ("airborne_starts", "airborneStarts"):
            if key in src and src[key] is not None:
                candidates.append((f"{src_name}.{key}", src[key]))
        for sub_key in ("v22_audit", "v22Audit", "audit"):
            sub = src.get(sub_key)
            if isinstance(sub, dict):
                for key in ("airborne_starts", "airborneStarts"):
                    if key in sub and sub[key] is not None:
                        candidates.append((f"{src_name}.{sub_key}.{key}", sub[key]))
        race = src.get("race")
        if isinstance(race, dict):
            for sub_key in ("v22_audit", "v22Audit", "audit"):
                sub = race.get(sub_key)
                if isinstance(sub, dict):
                    for key in ("airborne_starts", "airborneStarts"):
                        if key in sub and sub[key] is not None:
                            candidates.append((f"{src_name}.race.{sub_key}.{key}", sub[key]))
            for key in ("airborne_starts", "airborneStarts"):
                if key in race and race[key] is not None:
                    candidates.append((f"{src_name}.race.{key}", race[key]))

    if not candidates:
        return {
            "passed": not require_explicit_metric,
            "airborne_starts": None,
            "source": None,
            "reason": "airborne_starts metric missing (fail-closed)" if require_explicit_metric else "metric absent (allowed)",
        }

    src_label, raw_val = candidates[0]
    try:
        count = int(raw_val)
    except (TypeError, ValueError):
        return {
            "passed": False,
            "airborne_starts": None,
            "source": src_label,
            "reason": f"non-integer airborne_starts={raw_val!r}",
        }
    passed = count == 0
    return {
        "passed": passed,
        "airborne_starts": count,
        "source": src_label,
        "reason": "ok (airborne_starts == 0)" if passed else f"grounded boost violation: airborne_starts={count}",
    }


def _import_js_gate():
    webclone_str = str(Path(__file__).resolve().parent.parent)
    if webclone_str not in sys.path:
        sys.path.insert(0, webclone_str)
    from gpu_engine import js_gate as _js_gate  # noqa: PLC0415

    return _js_gate


_JS_GATE = _import_js_gate()
read_fingering_summary = _JS_GATE.read_fingering_summary
verify_js_replay = _JS_GATE.verify_js_replay
run_official_js_zero_ulp_check = _JS_GATE.run_official_js_zero_ulp_check


def _ensure_gpu_sys_path(webclone: Path) -> None:
    gpu_dir = webclone / "bench" / "gpu"
    for d in (
        gpu_dir / "m4",
        gpu_dir / "cuda_native",
        gpu_dir / "m3",
        gpu_dir / "m2",
        gpu_dir,
        webclone / "rl",
        webclone,
    ):
        s = str(d)
        if s not in sys.path:
            sys.path.insert(0, s)


def _build_ensure_assets_kwargs(*, track: str, kart: int, tick_ms: int = 8, laps: int = 2) -> dict[str, Any]:
    return {
        "track": str(track),
        "tick_ms": int(tick_ms),
        "kart": int(kart),
        "kart_explicit": True,
        "laps": int(laps),
    }


def _build_rl_options_kwargs(
    *,
    kart: int,
    max_steps: int,
    official_prob: float,
    seed: int,
    tick_ms: int = 8,
    laps: int = 2,
) -> dict[str, Any]:
    return {
        "repeat": 1,
        "tick_ms": int(tick_ms),
        "max_steps": int(max_steps),
        "official_prob": float(official_prob),
        "laps": int(laps),
        "seed": int(seed),
        "flying_start": False,
        "kart": int(kart),
        "finish_aware": True,
        "obs_v2": True,
        "hist_frames": 4,
    }


def _build_vec_env_kwargs(
    *,
    envs: int,
    device: str,
    auto_reset: bool,
    dual_boost_auto: bool,
) -> dict[str, Any]:
    return {
        "envs": int(envs),
        "device": str(device),
        "auto_reset": bool(auto_reset),
        "dual_boost_auto": bool(dual_boost_auto),
        "obs_v2": True,
        "hist_frames": 4,
    }


def _build_adapter_kwargs(
    *,
    key_mode: str,
    grounded_boost_guard: bool,
    auto_reset: bool,
    record_8ms: bool,
    track: str,
    kart: int,
) -> dict[str, Any]:
    return {
        "key_mode": str(key_mode),
        "grounded_boost_guard": bool(grounded_boost_guard),
        "pure_time_reward": True,
        "auto_reset": bool(auto_reset),
        "record_8ms": bool(record_8ms),
        "track": str(track),
        "kart": int(kart),
    }


def _make_v22_gpu_env_and_adapter(
    *,
    webclone: Path,
    track: str,
    kart: int,
    envs: int,
    max_steps: int,
    official_prob: float,
    seed: int,
    auto_reset: bool,
    dual_boost_auto: bool,
    key_mode: str,
    env_backend: str,
    record_8ms: bool,
    device: str = "cuda",
) -> tuple[Any, Any]:
    """Construct real `GpuVecEnv` + optional `attach_cuda_native` + `V22ToggleEnvAdapter` (aligned 1:1 with `test_cuda_native_rl_parity.py`)."""
    _ensure_gpu_sys_path(webclone)
    from gpu_assets import ensure_gpu_assets  # noqa: PLC0415
    from gpu_vec_env import GpuVecEnv  # noqa: PLC0415
    from rl_ref import RlOptions  # noqa: PLC0415
    from macro_toggle_adapter import V22ToggleEnvAdapter  # noqa: PLC0415

    assets = ensure_gpu_assets(**_build_ensure_assets_kwargs(track=track, kart=kart))
    opts = RlOptions(
        **_build_rl_options_kwargs(
            kart=kart,
            max_steps=max_steps,
            official_prob=official_prob,
            seed=seed,
        )
    )
    vec_env = GpuVecEnv.from_assets(
        assets,
        options=opts,
        **_build_vec_env_kwargs(
            envs=envs,
            device=device,
            auto_reset=auto_reset,
            dual_boost_auto=dual_boost_auto,
        ),
    )
    if env_backend == "cuda_native":
        from loader import attach_cuda_native  # noqa: PLC0415
        attach_cuda_native(vec_env)

    adapter = V22ToggleEnvAdapter(
        vec_env,
        **_build_adapter_kwargs(
            key_mode=key_mode,
            grounded_boost_guard=True,
            auto_reset=auto_reset,
            record_8ms=record_8ms,
            track=track,
            kart=kart,
        ),
    )
    return vec_env, adapter


def run_gate1_toggle_zero_ulp(
    *,
    webclone: Path,
    track: str,
    kart: int,
    key_mode: str,
    env_backend: str,
    out_dir: Path,
    probe_steps: int = 240,
    seed: int = 2201,
    py_bin: str = sys.executable,
    node_bin: str | None = None,
) -> GateResult:
    """Execute Gate 1 on a GPU node using `ensure_gpu_assets` + `GpuVecEnv.from_assets` + `V22ToggleEnvAdapter` + official JS `0-ULP` replay."""
    t0 = time.perf_counter()
    import torch  # noqa: PLC0415

    vec_env, adapter = _make_v22_gpu_env_and_adapter(
        webclone=webclone,
        track=track,
        kart=kart,
        envs=1,
        max_steps=max(600, int(probe_steps) * V22_ACTION_REPEAT + 64),
        official_prob=1.0,
        seed=seed,
        auto_reset=False,
        dual_boost_auto=False,
        key_mode=key_mode,
        env_backend=env_backend,
        record_8ms=True,
        device="cuda" if torch.cuda.is_available() else "cpu",
    )
    try:
        obs = adapter.reset(force_official=True)
        obs_check = check_v22_obs_finite(obs)
        if not obs_check["passed"]:
            return GateResult("gate1", False, time.perf_counter() - t0, f"reset obs invalid: {obs_check}", {"obs_check": obs_check})

        actions_np = build_gate1_probe_actions(probe_steps, key_mode=key_mode)
        dev = obs.device if isinstance(obs, torch.Tensor) else torch.device("cuda" if torch.cuda.is_available() else "cpu")
        actions_t = torch.from_numpy(actions_np).to(device=dev)
        lr_simultaneous_ticks = 0
        sboost_taps = 0
        for step_idx in range(actions_np.shape[0]):
            act_step = actions_t[step_idx : step_idx + 1]
            step_out = adapter.step(act_step)
            next_obs = step_out[0] if isinstance(step_out, tuple) else step_out
            if step_idx in (0, 45, actions_np.shape[0] - 1):
                oc = check_v22_obs_finite(next_obs)
                if not oc["passed"]:
                    return GateResult("gate1", False, time.perf_counter() - t0, f"step {step_idx} obs invalid: {oc}", {"obs_check": oc})
            if int(actions_np[step_idx, 0]) == 1 and int(actions_np[step_idx, 1]) == 1:
                lr_simultaneous_ticks += 1
            if int(actions_np[step_idx, 5]) == 1:
                sboost_taps += 1

        out_dir.mkdir(parents=True, exist_ok=True)
        probe_json = out_dir / f"v22_gate1_{track}_k{kart}_{key_mode}_8ms_fingering.json"
        export_meta = adapter.export_strict_8ms_json(
            probe_json,
            env_idx=0,
            track=track,
            kart=kart,
            strict=True,
        )
        telemetry = adapter.get_audit_stats()
    finally:
        adapter.close()
        del adapter, vec_env
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    airborne_audit = audit_airborne_boost_starts(export_meta=export_meta, telemetry=telemetry, require_explicit_metric=True)
    js_audit = run_official_js_zero_ulp_check(
        probe_json,
        track,
        webclone=webclone,
        py_bin=py_bin,
        node_bin=node_bin,
        expect_finish=False,
        check_states="auto",
    )
    passed = bool(airborne_audit["passed"] and js_audit["passed"])
    elapsed = time.perf_counter() - t0
    return GateResult(
        gate="gate1",
        passed=passed,
        elapsed_s=round(elapsed, 3),
        summary=(
            f"Gate1 {'PASS' if passed else 'FAIL'} | key_mode={key_mode} | L+R_steps={lr_simultaneous_ticks} "
            f"sboost={sboost_taps} | airborne={airborne_audit['airborne_starts']} | js={js_audit['stage']}"
        ),
        details={
            "probe_json": str(probe_json),
            "key_mode": key_mode,
            "lr_simultaneous_steps": lr_simultaneous_ticks,
            "sboost_taps": sboost_taps,
            "audit_stats": telemetry,
            "airborne_audit": airborne_audit,
            "js_audit": js_audit,
        },
    )


# ---------------------------------------------------------------------------
# Gate 2 helpers: 122-d finite obs check + Rollout & E2E PPO SPS
# ---------------------------------------------------------------------------

def check_v22_obs_finite(obs: Any, *, expected_dim: int = V22_OBS_DIM) -> dict[str, Any]:
    """Validate 122-d observation shape, dtype, and zero NaN/Inf values (NumPy or Torch)."""
    if hasattr(obs, "detach"):
        arr = obs.detach().cpu().numpy()
    else:
        arr = np.asarray(obs)

    if arr.ndim < 1 or arr.shape[-1] != expected_dim:
        return {
            "passed": False,
            "shape": list(arr.shape),
            "dtype": str(arr.dtype),
            "error": f"expected last dim {expected_dim}, got shape {tuple(arr.shape)}",
        }
    nan_count = int(np.isnan(arr).sum())
    inf_count = int(np.isinf(arr).sum())
    finite_mask = np.isfinite(arr)
    min_val = float(arr[finite_mask].min()) if finite_mask.any() else float("nan")
    max_val = float(arr[finite_mask].max()) if finite_mask.any() else float("nan")
    passed = nan_count == 0 and inf_count == 0 and arr.size > 0
    return {
        "passed": passed,
        "shape": list(arr.shape),
        "dtype": str(arr.dtype),
        "nan_count": nan_count,
        "inf_count": inf_count,
        "min_val": round(min_val, 6) if math.isfinite(min_val) else None,
        "max_val": round(max_val, 6) if math.isfinite(max_val) else None,
    }


def compute_sps_metrics(
    num_envs: int,
    decision_steps: int,
    elapsed_s: float,
    *,
    action_repeat: int = V22_ACTION_REPEAT,
) -> dict[str, float | int]:
    """Compute decision-step SPS and native 8ms tick SPS."""
    dt = max(1e-6, float(elapsed_s))
    total_dec = int(num_envs) * int(decision_steps)
    total_native = total_dec * int(action_repeat)
    return {
        "num_envs": int(num_envs),
        "decision_steps": int(decision_steps),
        "total_decision_steps": total_dec,
        "total_native_8ms_ticks": total_native,
        "elapsed_s": round(dt, 4),
        "decision_sps": round(total_dec / dt, 1),
        "native_8ms_ticks_sps": round(total_native / dt, 1),
    }


def run_gate2_obs_and_sps(
    *,
    webclone: Path,
    track: str,
    kart: int,
    envs_list: Sequence[int],
    rollout_steps: int,
    key_mode: str,
    env_backend: str,
    arch: str,
    out_dir: Path,
    seed: int = 2202,
    bf16: bool = True,
    compile_model: bool = False,
    py_bin: str = sys.executable,
) -> GateResult:
    """Execute Gate 2 on a GPU node: 122-d obs zero-NaN/Inf + pure rollout SPS + E2E PPO SPS."""
    t0 = time.perf_counter()
    import torch  # noqa: PLC0415

    rollout_results: dict[str, Any] = {}
    all_obs_ok = True
    for idx, n_envs in enumerate(envs_list):
        vec_env, adapter = _make_v22_gpu_env_and_adapter(
            webclone=webclone,
            track=track,
            kart=kart,
            envs=int(n_envs),
            max_steps=16000,
            official_prob=0.5,
            seed=seed + idx,
            auto_reset=True,
            dual_boost_auto=False,
            key_mode=key_mode,
            env_backend=env_backend,
            record_8ms=False,
            device="cuda" if torch.cuda.is_available() else "cpu",
        )
        try:
            obs = adapter.reset()
            oc0 = check_v22_obs_finite(obs)
            all_obs_ok = all_obs_ok and bool(oc0["passed"])
            dev = obs.device if isinstance(obs, torch.Tensor) else torch.device("cuda")
            rand_act = torch.randint(0, 2, (int(n_envs), V22_NUM_HEADS), dtype=torch.uint8, device=dev)
            # Warmup 4 decision steps
            for _ in range(4):
                adapter.step(rand_act, copy=False)
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            ts = time.perf_counter()
            last_obs = obs
            for _ in range(int(rollout_steps)):
                out = adapter.step(rand_act, copy=False)
                last_obs = out[0] if isinstance(out, tuple) else out
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            dt = time.perf_counter() - ts
            oc_end = check_v22_obs_finite(last_obs)
            all_obs_ok = all_obs_ok and bool(oc_end["passed"])
            rollout_results[str(n_envs)] = {
                **compute_sps_metrics(int(n_envs), int(rollout_steps), dt),
                "obs_reset_check": oc0,
                "obs_final_check": oc_end,
            }
        finally:
            adapter.close()
            del adapter, vec_env
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    # End-to-end PPO SPS check (2 rollout rounds + PPO updates + det eval)
    e2e_envs = int(envs_list[0])
    e2e_steps = e2e_envs * int(rollout_steps) * 2
    e2e_dir = out_dir / f"gate2_e2e_{arch}_e{e2e_envs}"
    e2e_cmd = build_v22_train_cmd(
        webclone=webclone,
        py_bin=py_bin,
        arch=arch,
        track=track,
        kart=kart,
        seed=2202,
        total_steps=e2e_steps,
        envs=e2e_envs,
        rollout_steps=rollout_steps,
        key_mode=key_mode,
        env_backend=env_backend,
        out_dir=e2e_dir,
        bf16=bf16,
        compile_model=compile_model,
    )
    t_e2e = time.perf_counter()
    proc = subprocess.run(e2e_cmd, cwd=str(webclone), capture_output=True, text=True, check=False)
    e2e_wall = time.perf_counter() - t_e2e
    csv_path = e2e_dir / "progress.csv"
    e2e_parsed = parse_v22_progress_csv(csv_path) if csv_path.is_file() else {}
    e2e_ok = proc.returncode == 0
    e2e_eff_sps = round(e2e_steps / max(1e-6, e2e_wall), 1) if e2e_ok else 0.0

    passed = bool(all_obs_ok and e2e_ok)
    elapsed = time.perf_counter() - t0
    return GateResult(
        gate="gate2",
        passed=passed,
        elapsed_s=round(elapsed, 3),
        summary=(
            f"Gate2 {'PASS' if passed else 'FAIL'} | obs_122d_finite={all_obs_ok} | "
            f"rollout_sps={ {k: v['decision_sps'] for k, v in rollout_results.items()} } | "
            f"e2e_ppo_sps={e2e_eff_sps}"
        ),
        details={
            "rollout_benchmarks": rollout_results,
            "e2e_cmd": e2e_cmd,
            "e2e_returncode": proc.returncode,
            "e2e_wall_s": round(e2e_wall, 3),
            "e2e_effective_sps": e2e_eff_sps,
            "e2e_progress": e2e_parsed,
            "e2e_stderr_tail": (proc.stderr or "").strip()[-400:],
        },
    )


# ---------------------------------------------------------------------------
# Gate 3 helpers: Controlled 5M-step A/B (`arch` or `key_mode`)
# ---------------------------------------------------------------------------

def build_v22_train_cmd(
    *,
    webclone: Path,
    py_bin: str = sys.executable,
    arch: str = "macro_transformer",
    track: str = "village_R01",
    kart: int = 1636,
    seed: int = 2201,
    total_steps: int = 5_000_000,
    envs: int = 1024,
    rollout_steps: int = 256,
    gamma: float = 0.998,
    gae_lambda: float = 0.95,
    ppo_epochs: int = 3,
    minibatch_size: int = 16384,
    key_mode: str = "direct",
    env_backend: str = "cuda_native",
    out_dir: Path,
    pure_time_reward: bool = True,
    prog_reward_scale: float | None = V22_DEFAULT_PROG_REWARD_SCALE,
    time_penalty: float | None = V22_DEFAULT_TIME_PENALTY,
    finish_bonus: float | None = V22_DEFAULT_FINISH_BONUS,
    fail_penalty: float | None = V22_DEFAULT_FAIL_PENALTY,
    eval_every: int | None = None,
    milestone_steps: str | None = None,
    bf16: bool = True,
    compile_model: bool = False,
    go_explore_frac: float = 0.0,
    sil_coef: float = 0.0,
    extra_args: Sequence[str] = (),
) -> list[str]:
    """Construct a STRICT Scheme-A CLI command for `rl/train_macro_ppo.py`."""
    if arch not in ("simba", "macro_transformer"):
        raise ValueError(f"Unsupported V22 arch: {arch!r}")
    if key_mode not in ("direct", "toggle"):
        raise ValueError(f"Unsupported V22 key_mode: {key_mode!r}")
    if env_backend not in ("triton", "cuda_native"):
        raise ValueError(f"Unsupported V22 env_backend: {env_backend!r}")

    assert_scheme_a_clean_path(out_dir)
    cmd = [
        str(py_bin),
        "-u",
        str(webclone / "rl" / "train_macro_ppo.py"),
        "--arch", arch,
        "--track", str(track),
        "--kart", str(int(kart)),
        "--seed", str(int(seed)),
        "--total-steps", str(int(total_steps)),
        "--envs", str(int(envs)),
        "--rollout-steps", str(int(rollout_steps)),
        "--gamma", f"{float(gamma):g}",
        "--gae-lambda", f"{float(gae_lambda):g}",
        "--ppo-epochs", str(int(ppo_epochs)),
        "--minibatch-size", str(int(minibatch_size)),
        "--key-mode", key_mode,
        "--env-backend", env_backend,
        "--out-dir", str(out_dir),
    ]
    if pure_time_reward:
        cmd.append("--pure-time-reward")
        if prog_reward_scale is not None:
            cmd.extend(["--prog-reward-scale", f"{float(prog_reward_scale):g}"])
        if time_penalty is not None:
            cmd.extend(["--time-penalty", f"{float(time_penalty):g}"])
        if finish_bonus is not None:
            cmd.extend(["--finish-bonus", f"{float(finish_bonus):g}"])
        if fail_penalty is not None:
            cmd.extend(["--fail-penalty", f"{float(fail_penalty):g}"])
    else:
        cmd.append("--no-pure-time-reward")
    if eval_every is not None:
        cmd.extend(["--eval-every", str(int(eval_every))])
    if milestone_steps is not None:
        cmd.extend(["--milestone-steps", str(milestone_steps)])
    if bf16:
        cmd.append("--bf16")
    if compile_model:
        cmd.append("--compile")
    if go_explore_frac > 0.0:
        cmd.extend(["--go-explore-frac", f"{float(go_explore_frac):g}"])
    if sil_coef > 0.0:
        cmd.extend(["--sil-coef", f"{float(sil_coef):g}"])
    if extra_args:
        cmd.extend(str(a) for a in extra_args)

    validate_v22_cli_scheme_a(cmd)
    return cmd


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in ("none", "nan", "inf", "-inf", "null"):
        return None
    try:
        x = float(s)
        return x if math.isfinite(x) else None
    except ValueError:
        return None


def _pick_first_float(row: dict[str, str], keys: Sequence[str]) -> float | None:
    for k in keys:
        if k in row:
            v = _safe_float(row[k])
            if v is not None:
                return v
    return None


def _milestone_label(steps: int) -> str:
    if steps >= 1_000_000 and steps % 1_000_000 == 0:
        return f"{steps // 1_000_000}M"
    if steps >= 1_000:
        return f"{steps // 1_000}k"
    return str(steps)


def parse_v22_progress_csv(
    csv_path: Path,
    *,
    milestones: Sequence[int] = V22_DEFAULT_MILESTONES,
) -> dict[str, Any]:
    """Parse V22 `progress.csv` into structured metrics for A/B comparison & supervisor status.

    Extracts:
      - `det_dist_m_at`: `{label: value}` for each requested step milestone (e.g. `614k`, `5M`),
        using linear interpolation between bracketing rows (or exact/nearest when at boundary).
      - `peak_dist_m`: maximum `det_dist_m` observed across all rows.
      - `best_det_s`, `best_sampled_s`, `best_clean_s`: best (minimum) lap times observed.
      - `effective_sps`: overall `final_steps / wall_s` when `wall_s > 0`, else mean reported `sps`.
      - `airborne_starts`: maximum/cumulative airborne boost starts reported.
    """
    if not csv_path.is_file():
        raise FileNotFoundError(f"progress.csv not found: {csv_path}")

    points: list[tuple[int, float]] = []
    peak_dist: float | None = None
    best_det_s: float | None = None
    best_sampled_s: float | None = None
    best_clean_s: float | None = None
    sps_samples: list[float] = []
    max_airborne = 0
    final_steps = 0
    final_wall_s = 0.0
    row_count = 0
    latest_ev: float | None = None
    last_row_metrics: dict[str, float | None] = {}

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            row_count += 1
            st_f = _pick_first_float(row, ("steps", "env_steps", "total_steps", "global_step"))
            steps = int(round(st_f)) if st_f is not None else 0
            if steps >= final_steps:
                final_steps = steps
            wall = _pick_first_float(row, ("wall_s", "elapsed_s", "time_s"))
            if wall is not None and wall >= final_wall_s:
                final_wall_s = wall
            dist = _pick_first_float(row, ("det_dist_m", "eval_det_dist_m", "dist_m"))
            if dist is not None:
                points.append((steps, dist))
                peak_dist = dist if peak_dist is None else max(peak_dist, dist)
            det_s = _pick_first_float(row, ("best_det_s", "det_s", "eval_det_s"))
            if det_s is not None and det_s > 0.0:
                best_det_s = det_s if best_det_s is None else min(best_det_s, det_s)
            smp_s = _pick_first_float(row, ("best_sampled_s", "sampled_s", "batch_best_s"))
            if smp_s is not None and smp_s > 0.0:
                best_sampled_s = smp_s if best_sampled_s is None else min(best_sampled_s, smp_s)
            cln_s = _pick_first_float(row, ("best_clean_s", "clean_s"))
            if cln_s is not None and cln_s > 0.0:
                best_clean_s = cln_s if best_clean_s is None else min(best_clean_s, cln_s)
            sps = _pick_first_float(row, ("effective_sps", "sps", "fps"))
            if sps is not None and sps > 0.0:
                sps_samples.append(sps)
            air = _pick_first_float(row, ("airborne_starts", "airborneStarts"))
            if air is not None:
                max_airborne = max(max_airborne, int(round(air)))
            ev = _pick_first_float(row, ("explained_variance", "ev"))
            if ev is not None:
                latest_ev = ev
            last_row_metrics = {
                "explained_variance": ev,
                "clipfrac": _pick_first_float(row, ("clipfrac", "clip_frac")),
                "approx_kl": _pick_first_float(row, ("approx_kl", "kl")),
                "ent_coef": _pick_first_float(row, ("ent_coef",)),
            }

    points.sort(key=lambda pair: pair[0])
    det_dist_m_at: dict[str, float | None] = {}
    for target in milestones:
        lbl = _milestone_label(int(target))
        if not points:
            det_dist_m_at[lbl] = None
            continue
        exact = [d for s, d in points if s == target]
        if exact:
            det_dist_m_at[lbl] = round(exact[-1], 3)
            continue
        prev_pt = None
        next_pt = None
        for s, d in points:
            if s < target:
                prev_pt = (s, d)
            elif s > target and next_pt is None:
                next_pt = (s, d)
                break
        if prev_pt is not None and next_pt is not None:
            s0, d0 = prev_pt
            s1, d1 = next_pt
            frac = (target - s0) / max(1, s1 - s0)
            det_dist_m_at[lbl] = round(d0 + frac * (d1 - d0), 3)
        elif prev_pt is not None:
            # Target beyond final recorded step: only accept if within 10% of target
            if prev_pt[0] >= 0.90 * target:
                det_dist_m_at[lbl] = round(prev_pt[1], 3)
            else:
                det_dist_m_at[lbl] = None
        elif next_pt is not None:
            # First recorded eval is slightly after target (within 15%)
            if next_pt[0] <= 1.15 * target:
                det_dist_m_at[lbl] = round(next_pt[1], 3)
            else:
                det_dist_m_at[lbl] = None

    effective_sps: float | None = None
    if final_wall_s > 0.0 and final_steps > 0:
        effective_sps = round(final_steps / final_wall_s, 1)
    elif sps_samples:
        effective_sps = round(sum(sps_samples) / len(sps_samples), 1)

    return {
        "rows": row_count,
        "final_steps": final_steps,
        "wall_s": round(final_wall_s, 3),
        "det_dist_m_at": det_dist_m_at,
        "peak_dist_m": round(peak_dist, 3) if peak_dist is not None else None,
        "best_det_s": round(best_det_s, 3) if best_det_s is not None else None,
        "best_sampled_s": round(best_sampled_s, 3) if best_sampled_s is not None else None,
        "best_clean_s": round(best_clean_s, 3) if best_clean_s is not None else None,
        "explained_variance": round(latest_ev, 4) if latest_ev is not None else None,
        "effective_sps": effective_sps,
        "airborne_starts": max_airborne,
        "last": last_row_metrics,
    }


def _delta_pair(
    base: float | None,
    cand: float | None,
    *,
    base_name: str = "simba",
    cand_name: str = "macro_transformer",
    lower_is_better: bool = False,
) -> dict[str, float | None]:
    if base is None or cand is None:
        return {base_name: base, cand_name: cand, "delta": None, "pct": None}
    delta = round(cand - base, 4)
    pct = round(((base - cand) / base * 100.0) if lower_is_better else ((cand - base) / base * 100.0), 2) if abs(base) > 1e-9 else None
    return {base_name: base, cand_name: cand, "delta": delta, "pct": pct}


def _extract_explained_variance(metrics: dict[str, Any]) -> float | None:
    ev = metrics.get("explained_variance")
    if ev is None and isinstance(metrics.get("last"), dict):
        ev = metrics["last"].get("explained_variance")
    return float(ev) if isinstance(ev, (int, float)) and math.isfinite(float(ev)) else None


def summarize_ab_comparison(
    simba_metrics: dict[str, Any],
    macro_metrics: dict[str, Any],
    *,
    base_name: str = "simba",
    cand_name: str = "macro_transformer",
    ab_kind: str = "arch",
    milestones: Sequence[int] = V22_DEFAULT_MILESTONES,
) -> dict[str, Any]:
    """Compare two controlled 5M-step A/B runs (`arch` or `key_mode`) and determine winner."""
    m_labels = [_milestone_label(int(m)) for m in milestones]
    milestone_cmp: dict[str, Any] = {}
    for lbl in m_labels:
        b_val = (simba_metrics.get("det_dist_m_at") or {}).get(lbl)
        c_val = (macro_metrics.get("det_dist_m_at") or {}).get(lbl)
        milestone_cmp[lbl] = _delta_pair(b_val, c_val, base_name=base_name, cand_name=cand_name, lower_is_better=False)

    peak_cmp = _delta_pair(
        simba_metrics.get("peak_dist_m"),
        macro_metrics.get("peak_dist_m"),
        base_name=base_name,
        cand_name=cand_name,
        lower_is_better=False,
    )
    det_s_cmp = _delta_pair(
        simba_metrics.get("best_det_s"),
        macro_metrics.get("best_det_s"),
        base_name=base_name,
        cand_name=cand_name,
        lower_is_better=True,
    )
    clean_s_cmp = _delta_pair(
        simba_metrics.get("best_clean_s"),
        macro_metrics.get("best_clean_s"),
        base_name=base_name,
        cand_name=cand_name,
        lower_is_better=True,
    )
    ev_cmp = _delta_pair(
        _extract_explained_variance(simba_metrics),
        _extract_explained_variance(macro_metrics),
        base_name=base_name,
        cand_name=cand_name,
        lower_is_better=False,
    )
    sps_cmp = _delta_pair(
        simba_metrics.get("effective_sps"),
        macro_metrics.get("effective_sps"),
        base_name=base_name,
        cand_name=cand_name,
        lower_is_better=False,
    )

    # Primary ranking: best_clean_s (if either finished cleanly) -> final milestone det_dist_m -> peak_dist_m
    winner = "tie"
    reason = "insufficient metric delta"
    b_cln, c_cln = simba_metrics.get("best_clean_s"), macro_metrics.get("best_clean_s")
    if b_cln is not None or c_cln is not None:
        if c_cln is not None and (b_cln is None or c_cln < b_cln - 0.02):
            winner = cand_name
            reason = f"faster best_clean_s ({c_cln:.3f}s vs {b_cln})"
        elif b_cln is not None and (c_cln is None or b_cln < c_cln - 0.02):
            winner = base_name
            reason = f"faster best_clean_s ({b_cln:.3f}s vs {c_cln})"
    if winner == "tie":
        final_lbl = m_labels[-1] if m_labels else None
        ref = milestone_cmp.get(final_lbl) if final_lbl else None
        if ref and ref["delta"] is not None and abs(ref["delta"]) >= 5.0:
            winner = cand_name if ref["delta"] > 0 else base_name
            reason = f"higher det_dist_m@{final_lbl} ({ref[cand_name]}m vs {ref[base_name]}m)"
        elif peak_cmp["delta"] is not None and abs(peak_cmp["delta"]) >= 5.0:
            winner = cand_name if peak_cmp["delta"] > 0 else base_name
            reason = f"higher peak_dist_m ({peak_cmp[cand_name]}m vs {peak_cmp[base_name]}m)"

    return {
        "schema_version": "v22_ab_summary_v1",
        "ab_kind": str(ab_kind),
        "arms": [base_name, cand_name],
        "milestones": milestone_cmp,
        "peak_dist_m": peak_cmp,
        "best_det_s": det_s_cmp,
        "best_clean_s": clean_s_cmp,
        "explained_variance": ev_cmp,
        "effective_sps": sps_cmp,
        "airborne_starts": {
            base_name: simba_metrics.get("airborne_starts"),
            cand_name: macro_metrics.get("airborne_starts"),
        },
        "winner": winner,
        "winner_reason": reason,
    }


def format_ab_markdown_table(summary: dict[str, Any]) -> str:
    """Render a concise Markdown comparison table for Gate 3 5M A/B output (`arch` or `key_mode`)."""
    arms = summary.get("arms") if isinstance(summary.get("arms"), list) and len(summary["arms"]) == 2 else ["simba", "macro_transformer"]
    base_name, cand_name = str(arms[0]), str(arms[1])

    def _fmt(v: float | int | None, suffix: str = "", prec: int | None = None) -> str:
        if v is None:
            return "N/A"
        if prec == 0:
            return f"{int(round(float(v)))}{suffix}"
        if prec is not None:
            return f"{float(v):.{prec}f}{suffix}"
        return f"{float(v):.3f}{suffix}" if suffix == "s" else f"{float(v):.1f}{suffix}"

    def _fmt_delta(entry: dict[str, Any], suffix: str = "", prec: int | None = None) -> str:
        d = entry.get("delta")
        p = entry.get("pct")
        if d is None:
            return "N/A"
        sign = "+" if d > 0 else ""
        pct_s = f" ({'+' if p > 0 else ''}{p:.1f}%)" if p is not None else ""
        if prec == 0:
            return f"{sign}{int(round(float(d)))}{suffix}{pct_s}"
        if prec is not None:
            return f"{sign}{float(d):.{prec}f}{suffix}{pct_s}"
        return f"{sign}{float(d):.3f}{suffix}{pct_s}" if suffix == "s" else f"{sign}{float(d):.1f}{suffix}{pct_s}"

    lines = [
        f"| Metric | `{base_name}` | `{cand_name}` | Delta ({cand_name} - {base_name}) |",
        "|---|---:|---:|---:|",
    ]
    for lbl, entry in (summary.get("milestones") or {}).items():
        lines.append(
            f"| `det_dist_m @ {lbl}` | {_fmt(entry.get(base_name), 'm')} | {_fmt(entry.get(cand_name), 'm')} | {_fmt_delta(entry, 'm')} |"
        )
    for key, label, suf, prec in (
        ("peak_dist_m", "`peak_dist_m`", "m", None),
        ("best_det_s", "`best_det_s`", "s", 3),
        ("best_clean_s", "`best_clean_s`", "s", 3),
        ("explained_variance", "`explained_variance`", "", 3),
        ("effective_sps", "`effective_sps`", "", 1),
    ):
        entry = summary.get(key) or {}
        lines.append(
            f"| {label} | {_fmt(entry.get(base_name), suf, prec)} | {_fmt(entry.get(cand_name), suf, prec)} | {_fmt_delta(entry, suf, prec)} |"
        )
    air = summary.get("airborne_starts") or {}
    air_b = air.get(base_name)
    air_c = air.get(cand_name)
    air_delta = {"delta": (int(air_c) - int(air_b)) if (air_b is not None and air_c is not None) else None, "pct": None}
    lines.append(
        f"| `airborne_starts` | {_fmt(air_b, '', 0)} | {_fmt(air_c, '', 0)} | {_fmt_delta(air_delta, '', 0)} |"
    )
    lines.append("")
    lines.append(f"**Winner**: `{summary.get('winner', 'tie')}` ({summary.get('winner_reason', '')})")
    return "\n".join(lines)


def run_gate3_ab_benchmark(
    *,
    webclone: Path,
    track: str,
    kart: int,
    seed: int,
    total_steps: int,
    envs: int,
    rollout_steps: int,
    key_mode: str = "direct",
    arch: str = "macro_transformer",
    ab_kind: str = "arch",
    env_backend: str = "cuda_native",
    out_dir: Path,
    eval_every: int = 4,
    bf16: bool = True,
    compile_model: bool = False,
    milestones: Sequence[int] = V22_DEFAULT_MILESTONES,
    py_bin: str = sys.executable,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> GateResult:
    """Run controlled back-to-back 5M-step A/B benchmark (`arch`: simba vs macro_transformer, or `key_mode`: direct vs toggle)."""
    if ab_kind not in ("arch", "key_mode"):
        raise ValueError(f"Unsupported ab_kind: {ab_kind!r}")
    t0 = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    run_fn = runner or subprocess.run
    arm_metrics: dict[str, dict[str, Any]] = {}
    arm_cmds: dict[str, list[str]] = {}
    arm_rc: dict[str, int] = {}

    if ab_kind == "arch":
        arm_specs: list[tuple[str, str, str, Path]] = [
            ("simba", "simba", key_mode, out_dir / f"ab_simba_s{seed}"),
            ("macro_transformer", "macro_transformer", key_mode, out_dir / f"ab_macro_transformer_s{seed}"),
        ]
        summary_json = out_dir / "v22_ab_summary.json"
        summary_md = out_dir / "v22_ab_table.md"
    else:
        arm_specs = [
            ("direct", arch, "direct", out_dir / f"ab_key_mode_direct_s{seed}"),
            ("toggle", arch, "toggle", out_dir / f"ab_key_mode_toggle_s{seed}"),
        ]
        summary_json = out_dir / "v22_ab_key_mode_summary.json"
        summary_md = out_dir / "v22_ab_key_mode_summary.md"

    for arm_name, arm_arch, arm_km, arm_dir in arm_specs:
        cmd = build_v22_train_cmd(
            webclone=webclone,
            py_bin=py_bin,
            arch=arm_arch,
            track=track,
            kart=kart,
            seed=seed,
            total_steps=total_steps,
            envs=envs,
            rollout_steps=rollout_steps,
            key_mode=arm_km,
            env_backend=env_backend,
            out_dir=arm_dir,
            eval_every=int(eval_every),
            bf16=bf16,
            compile_model=compile_model,
        )
        arm_cmds[arm_name] = cmd
        proc = run_fn(cmd, cwd=str(webclone), capture_output=True, text=True, check=False)
        arm_rc[arm_name] = int(proc.returncode)
        csv_path = arm_dir / "progress.csv"
        if proc.returncode == 0 and csv_path.is_file():
            arm_metrics[arm_name] = parse_v22_progress_csv(csv_path, milestones=milestones)
        else:
            arm_metrics[arm_name] = {
                "rows": 0,
                "final_steps": 0,
                "wall_s": 0.0,
                "det_dist_m_at": {_milestone_label(int(m)): None for m in milestones},
                "peak_dist_m": None,
                "best_det_s": None,
                "best_sampled_s": None,
                "best_clean_s": None,
                "explained_variance": None,
                "effective_sps": None,
                "airborne_starts": None,
                "error": (proc.stderr or proc.stdout or "").strip()[-400:],
            }

    base_name, cand_name = arm_specs[0][0], arm_specs[1][0]
    passed = all(rc == 0 for rc in arm_rc.values())
    ab_summary = summarize_ab_comparison(
        arm_metrics[base_name],
        arm_metrics[cand_name],
        base_name=base_name,
        cand_name=cand_name,
        ab_kind=ab_kind,
        milestones=milestones,
    )
    ab_summary["context"] = {
        "ab_kind": ab_kind,
        "track": track,
        "kart": int(kart),
        "seed": int(seed),
        "total_steps": int(total_steps),
        "envs": int(envs),
        "rollout_steps": int(rollout_steps),
        "eval_every": int(eval_every),
        "arch": arch if ab_kind == "key_mode" else "ab",
        "key_mode": key_mode if ab_kind == "arch" else "ab",
    }
    ab_md = format_ab_markdown_table(ab_summary)
    summary_json.write_text(json.dumps(ab_summary, indent=2) + "\n", encoding="utf-8")
    summary_md.write_text(ab_md + "\n", encoding="utf-8")

    return GateResult(
        gate="gate3_ab",
        passed=passed,
        elapsed_s=round(time.perf_counter() - t0, 3),
        summary=f"Gate3 A/B ({ab_kind}) {'PASS' if passed else 'FAIL'} | winner={ab_summary['winner']} ({ab_summary['winner_reason']})",
        details={
            "ab_kind": ab_kind,
            "returncodes": arm_rc,
            "cmds": arm_cmds,
            "summary": ab_summary,
            "markdown": ab_md,
            "summary_json": str(summary_json),
            "summary_md": str(summary_md),
        },
    )


# ---------------------------------------------------------------------------
# CLI & Dry-Run Plan
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="V22.1 Cloud 2-Minute Pre-Flight Gate & Controlled 5M A/B Benchmark",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument("--mode", choices=("all", "gate1", "gate2", "gate3", "ab"), default="all")
    ap.add_argument("--ab-kind", choices=("arch", "key_mode"), default="arch", help="Gate 3 A/B dimension: 'arch' (simba vs macro_transformer) or 'key_mode' (direct vs toggle)")
    ap.add_argument("--webclone", type=Path, default=None, help="Path to kart-train/webclone")
    ap.add_argument("--track", default="village_R01")
    ap.add_argument("--kart", type=int, default=1636)
    ap.add_argument("--seed", type=int, default=2201)
    ap.add_argument("--envs", type=int, default=1024, help="Primary env count for Gate 2 E2E & Gate 3 A/B")
    ap.add_argument("--gate2-envs", default="1024,2048", help="Comma-separated env counts for Gate 2 pure rollout SPS")
    ap.add_argument("--rollout-steps", type=int, default=256)
    ap.add_argument("--probe-steps", type=int, default=240, help="Decision steps for Gate 1 L+R/SBoost 0-ULP probe")
    ap.add_argument("--ab-steps", type=int, default=5_000_000, help="Step budget per arm for Gate 3 A/B")
    ap.add_argument("--ab-eval-every", type=int, default=4, help="Deterministic evaluation interval (rounds) for Gate 3 5M A/B")
    ap.add_argument("--ab-milestones", default="614400,5000000", help="Comma-separated step milestones for A/B table")
    ap.add_argument("--key-mode", choices=("direct", "toggle"), default="direct")
    ap.add_argument("--env-backend", choices=("cuda_native", "triton"), default="cuda_native")
    ap.add_argument("--arch", choices=("macro_transformer", "simba"), default="macro_transformer", help="Arch for Gate 2 E2E PPO check & Gate 3 key_mode A/B")
    ap.add_argument("--bf16", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--compile", action="store_true", default=False)
    ap.add_argument("--out-dir", type=Path, default=None, help="Output directory for gate artifacts & A/B reports")
    ap.add_argument("--node-bin", default=None, help="Explicit Node.js binary for official JS 0-ULP replay")
    ap.add_argument("--dry-run", action="store_true", default=False, help="Print full execution plan as JSON without running GPU")
    return ap


def build_dry_run_plan(args: argparse.Namespace) -> dict[str, Any]:
    webclone = detect_webclone_root(args.webclone)
    out_dir = Path(args.out_dir).resolve() if args.out_dir is not None else (webclone / "local" / "reports" / "v22_gate")
    assert_scheme_a_clean_path(out_dir)
    gate2_envs = [int(x.strip()) for x in str(args.gate2_envs).split(",") if x.strip()]
    milestones = [int(x.strip()) for x in str(args.ab_milestones).split(",") if x.strip()]
    mode = "gate3" if args.mode == "ab" else args.mode
    gates_selected = ["gate1", "gate2", "gate3"] if mode == "all" else [mode]
    ab_kind = str(getattr(args, "ab_kind", "arch"))
    ab_eval_every = int(getattr(args, "ab_eval_every", 4))

    plan: dict[str, Any] = {
        "schema_version": "v22_gpu_gate_plan_v1",
        "scheme_a_strict": True,
        "mode": args.mode,
        "ab_kind": ab_kind,
        "gates": gates_selected,
        "webclone": str(webclone),
        "out_dir": str(out_dir),
        "track": args.track,
        "kart": int(args.kart),
        "seed": int(args.seed),
        "arch": args.arch,
        "key_mode": args.key_mode,
        "env_backend": args.env_backend,
        "v22_obs_dim": V22_OBS_DIM,
        "v22_num_heads": V22_NUM_HEADS,
        "gate1_probe_steps": int(args.probe_steps),
        "gate2_envs": gate2_envs,
        "ab_steps": int(args.ab_steps),
        "ab_eval_every": ab_eval_every,
        "ab_milestones": milestones,
        "commands": {},
    }
    if "gate2" in gates_selected:
        e2e_envs = gate2_envs[0] if gate2_envs else int(args.envs)
        plan["commands"]["gate2_e2e_ppo"] = build_v22_train_cmd(
            webclone=webclone,
            arch=args.arch,
            track=args.track,
            kart=args.kart,
            seed=args.seed + 1,
            total_steps=e2e_envs * int(args.rollout_steps) * 2,
            envs=e2e_envs,
            rollout_steps=args.rollout_steps,
            key_mode=args.key_mode,
            env_backend=args.env_backend,
            out_dir=out_dir / f"gate2_e2e_{args.arch}_e{e2e_envs}",
            bf16=bool(args.bf16),
            compile_model=bool(args.compile),
        )
    if "gate3" in gates_selected:
        if ab_kind == "key_mode":
            plan["ab_arms"] = ["direct", "toggle"]
            plan["ab_summary_json"] = str(out_dir / "v22_ab_key_mode_summary.json")
            plan["ab_summary_md"] = str(out_dir / "v22_ab_key_mode_summary.md")
            for arm_km in ("direct", "toggle"):
                plan["commands"][f"gate3_ab_{arm_km}"] = build_v22_train_cmd(
                    webclone=webclone,
                    arch=args.arch,
                    track=args.track,
                    kart=args.kart,
                    seed=args.seed,
                    total_steps=int(args.ab_steps),
                    envs=int(args.envs),
                    rollout_steps=int(args.rollout_steps),
                    key_mode=arm_km,
                    env_backend=args.env_backend,
                    out_dir=out_dir / f"ab_key_mode_{arm_km}_s{args.seed}",
                    eval_every=ab_eval_every,
                    bf16=bool(args.bf16),
                    compile_model=bool(args.compile),
                )
        else:
            plan["ab_arms"] = ["simba", "macro_transformer"]
            plan["ab_summary_json"] = str(out_dir / "v22_ab_summary.json")
            plan["ab_summary_md"] = str(out_dir / "v22_ab_table.md")
            for arm_arch in ("simba", "macro_transformer"):
                plan["commands"][f"gate3_ab_{arm_arch}"] = build_v22_train_cmd(
                    webclone=webclone,
                    arch=arm_arch,
                    track=args.track,
                    kart=args.kart,
                    seed=args.seed,
                    total_steps=int(args.ab_steps),
                    envs=int(args.envs),
                    rollout_steps=int(args.rollout_steps),
                    key_mode=args.key_mode,
                    env_backend=args.env_backend,
                    out_dir=out_dir / f"ab_{arm_arch}_s{args.seed}",
                    eval_every=ab_eval_every,
                    bf16=bool(args.bf16),
                    compile_model=bool(args.compile),
                )
    return plan


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    plan = build_dry_run_plan(args)
    if args.dry_run:
        print(json.dumps(plan, indent=2))
        return 0

    webclone = Path(plan["webclone"])
    out_dir = Path(plan["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[GateResult] = []

    if "gate1" in plan["gates"]:
        results.append(
            run_gate1_toggle_zero_ulp(
                webclone=webclone,
                track=args.track,
                kart=args.kart,
                key_mode=args.key_mode,
                env_backend=args.env_backend,
                out_dir=out_dir,
                probe_steps=args.probe_steps,
                node_bin=args.node_bin,
            )
        )
    if "gate2" in plan["gates"]:
        results.append(
            run_gate2_obs_and_sps(
                webclone=webclone,
                track=args.track,
                kart=args.kart,
                envs_list=plan["gate2_envs"],
                rollout_steps=args.rollout_steps,
                key_mode=args.key_mode,
                env_backend=args.env_backend,
                arch=args.arch,
                out_dir=out_dir,
                bf16=bool(args.bf16),
                compile_model=bool(args.compile),
            )
        )
    if "gate3" in plan["gates"]:
        results.append(
            run_gate3_ab_benchmark(
                webclone=webclone,
                track=args.track,
                kart=args.kart,
                seed=args.seed,
                total_steps=args.ab_steps,
                envs=args.envs,
                rollout_steps=args.rollout_steps,
                key_mode=args.key_mode,
                arch=args.arch,
                ab_kind=args.ab_kind,
                env_backend=args.env_backend,
                out_dir=out_dir,
                eval_every=args.ab_eval_every,
                bf16=bool(args.bf16),
                compile_model=bool(args.compile),
                milestones=plan["ab_milestones"],
            )
        )

    report = {
        "schema_version": "v22_gpu_gate_report_v1",
        "all_passed": all(r.passed for r in results),
        "results": [asdict(r) for r in results],
    }
    report_path = out_dir / "v22_gate_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for r in results:
        print(f"[V22-GATE] {r.summary} ({r.elapsed_s:.2f}s)")
    if "gate3" in plan["gates"] and plan.get("ab_summary_md"):
        md_path = Path(plan["ab_summary_md"])
        if md_path.is_file():
            print("\n" + md_path.read_text(encoding="utf-8"))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
