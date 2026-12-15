"""Pillar 1 — Map-Agnostic Corner-by-Corner Physical Bleeding Audit (STRICT Scheme A, Pure-CPU Node.js).

Traces our OWN verified 8ms fingering JSON through official Node.js `KartEnv(dualBoost="keys")`
(ZERO local GPU, ZERO competitor files!) and partitions the 2-lap race into physical corners &
connectors using live route curvature (`turn_curve` from `Observer`).

For every corner & zone, computes:
  1. Path length & lateral excess (`actual_arc_m` vs `route_progress_m`, `mean/max |lat_offset_m|`,
     plus Lap 1 vs Lap 2 self-comparison at matched lap progress), converted to exact `path_bleed_ms`.
  2. Apex min speed, exit speed deficit, and `speed_bleed_ms` (time lost vs clean corner pace).
  3. `ps=2` (`R-Link/CWW`) coverage, longest non-`ps2` gap, nitro drought (`ps==0`, unboosted),
     missed `b50` windows, and `boost_bleed_ms`.
  4. Charge/gauge overflow (`nitro>=2 & gauge>=0.95` while drifting), over-slip (`|slip|>0.85`),
     and `rdown_L / rdown_R` counts (`charge_bleed_ms`).
  5. Composite `bleed_score_ms` ranking the Top-6 & Top-12 Bleeding Corners with exact
     `[start_tick, end_tick]`, `prog_m` span, `lap`, `turn_dir`, and `primary_cause` — structured
     for direct ingestion by `rl/gpu_v20_corner_rebuilder.py`.

Usage (pure CPU, < 5s):
    python rl/audit_corner_bleeding.py \
        --fingering local/reports/k1636_v192_pb_92.928s_8ms_fingering.json \
        --out local/reports/corner_bleeding_k1636_92928ms.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

RL_DIR = Path(__file__).resolve().parent
WEBCLONE_DIR = RL_DIR.parent
DEFAULT_CLIENT = WEBCLONE_DIR / "KartSim-src" / "client"
DEFAULT_FINGERING = WEBCLONE_DIR / "local" / "reports" / "k1636_v192_pb_92.928s_8ms_fingering.json"
DEFAULT_OUT = WEBCLONE_DIR / "local" / "reports" / "corner_bleeding_k1636_92928ms.json"

_FORBIDDEN_SCHEME_A = (
    re.compile(r"omystico", re.IGNORECASE),
    re.compile(r"competitor[_\-]?intel", re.IGNORECASE),
    re.compile(r"_top6_dataset", re.IGNORECASE),
    re.compile(r"top6[_\-]?ref[_\-]?tubes", re.IGNORECASE),
    re.compile(r"(?:^|[/\\_\-.])(?:id[=_\-]?)?(?:390|389|385)(?:$|[/\\_\-.])", re.IGNORECASE),
)

# Column order emitted by Node.js trace script (20 float64 columns per tick)
COLS = (
    "tick",          # 0
    "lap",           # 1
    "section",       # 2
    "local_m",       # 3
    "prog_m",        # 4
    "x",             # 5
    "z",             # 6
    "speed_kmh",     # 7  (env.v.displaySpeedKmh())
    "lat_offset_m",  # 8  (signed lateral offset to next gate center, m)
    "ps_mode",       # 9  (0=none, 1=start, 2=mini/R-Link, 3=nitro, 4=dual/team, 10=dual-boost)
    "b44",           # 10 (booster remaining time)
    "b50",           # 11 (mini-boost trigger window)
    "nitro_count",   # 12
    "gauge",         # 13 (boostGauge 0..1)
    "exceed_gauge",  # 14 (r.instantGauge)
    "drifting",      # 15 (0/1)
    "slip",          # 16 (signed slipAngle rad)
    "turn_curve",    # 17 (g0_hdg + 0.75*g1_hdg + 0.45*g2_hdg; >0 LEFT, <0 RIGHT)
    "wall",          # 18 (0/1)
    "exceed_active", # 19 (r.instantAccelerationActive ? 1 : 0)
)


def assert_scheme_a_clean(path: Path, doc: dict[str, Any] | None = None) -> None:
    norm = str(path.resolve()).replace("\\", "/")
    for pat in _FORBIDDEN_SCHEME_A:
        if pat.search(norm):
            raise ValueError(f"STRICT SCHEME A VIOLATION: forbidden path {norm!r}")
    if isinstance(doc, dict):
        blob = " | ".join(str(doc.get(k, "")) for k in ("source", "label", "notes", "seed", "origin"))
        for pat in _FORBIDDEN_SCHEME_A:
            if pat.search(blob):
                raise ValueError(f"STRICT SCHEME A VIOLATION: forbidden metadata in {path.name}")


def _resolve_track_file(client: Path, track: str) -> Path:
    for cand in (
        client / f"{track}-track.1s",
        client / "tracks" / f"{track}-track.1s",
        WEBCLONE_DIR / "KartSim-src" / "client" / f"{track}-track.1s",
        client / f"{track}-track.json",
    ):
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"Could not find {track}-track.1s under {client}")


def run_js_trace(
    fingering_path: Path,
    *,
    client: Path = DEFAULT_CLIENT,
    track: str = "village_R01",
    kart: int | None = None,
    laps: int = 2,
    tick_ms: int = 8,
    speed_grade: int = 7,
) -> tuple[np.ndarray, dict[str, Any], list[dict[str, Any]]]:
    """Run official Node.js `KartEnv(dualBoost='keys')` on our fingering JSON -> `(T, 19)` float64 trace."""
    doc = json.loads(fingering_path.read_text(encoding="utf-8"))
    assert_scheme_a_clean(fingering_path, doc)
    ticks_spec = doc.get("ticks") or []
    if not ticks_spec:
        raise ValueError(f"Empty ticks list in {fingering_path}")
    eff_kart = int(kart if kart is not None else (doc.get("kart") or doc.get("kartItemId") or 1636))
    eff_track = str(doc.get("track") or track)
    eff_laps = int(doc.get("laps") or laps)
    eff_tick_ms = int(doc.get("tickMs") or doc.get("tick_ms") or tick_ms)
    eff_speed = int(doc.get("speedGrade") or doc.get("raceSpeed") or speed_grade)
    track_file = _resolve_track_file(client, eff_track)

    observer_src = (WEBCLONE_DIR / "live" / "live-observe.ts").read_text(encoding="utf-8")
    for name in ("finish-context", "action-space"):
        observer_src = observer_src.replace(
            f'"./{name}"', json.dumps((WEBCLONE_DIR / "bench" / name).as_posix())
        )

    ts_source = "\n".join(
        [
            'import { readFileSync, writeFileSync } from "node:fs";',
            f'import {{ KartEnv }} from {json.dumps((WEBCLONE_DIR / "bench" / "kartenv").as_posix())};',
            f'import {{ driveByEdges }} from {json.dumps((WEBCLONE_DIR / "live" / "live-trajectory").as_posix())};',
            observer_src,
            "const [fingeringFile, trackFile, outBinFile, outMetaFile] = process.argv.slice(2);",
            'const doc = JSON.parse(readFileSync(fingeringFile, "utf8"));',
            "const ticks = doc.ticks || [];",
            f"const env: any = new KartEnv({{ track: trackFile, trackId: {json.dumps(eff_track)}, param: 'practiceV1-param.xml',",
            f"  laps: {eff_laps}, tickMs: {eff_tick_ms}, kartItemId: {eff_kart}, speedGrade: {eff_speed}, version: '国服', booster: false, dualBoost: 'keys' }});",
            "env.reset();",
            "const driver = driveByEdges(env);",
            "const liveTrack = buildLiveTrack(env.road.sections, env.world.surface, env.trackId, env.road.firstSection);",
            f"const observer = new Observer(env.world.surface, liveTrack, 176, {eff_laps}, false);",
            "const nTicks = ticks.length;",
            "const stride = 20;",
            "const buf = new Float64Array(nTicks * stride);",
            "let prev = [0, 0, 0, 0, 0];",
            "let actualTicks = 0;",
            "for (let i = 0; i < nTicks; i++) {",
            "  const tk = ticks[i];",
            "  const edges = tk.edges || [];",
            "  const wasUp = !!driver.held.up; let released = false, retap = false;",
            "  for (const e of edges) { if (e.action === 2) { if (!e.down && wasUp) released = true; if (e.down && released) retap = true; } }",
            "  driver.edges = edges;",
            "  const stepRes = env.step(driver.held);",
            "  const wall = !!stepRes.wall;",
            "  const h = driver.held, a = env.acc;",
            "  prev = [h.left && h.right ? -2 * a.rawSteer : h.left ? -1 : h.right ? 1 : 0, retap && h.up ? 0 : h.down ? -1 : h.up ? 1 : 0, +h.drift, +h.boost, +h.exceed];",
            "  const route = env.world.getRouteState(env.v);",
            "  observer.observe(env.v, route.section, wall, prev, env.now - env.startAt < 100, route);",
            "  const obs = observer.obs;",
            "  const r = env.v.runtime;",
            "  const b = env.v.body;",
            "  const st = env.v.state;",
            "  const drifting = (r.flags[0] || r.flags[2] || (r.numbers[30] || 0) > 0) ? 1 : 0;",
            "  const turnCurve = (obs[37] || 0) + 0.75 * (obs[42] || 0) + 0.45 * (obs[47] || 0);",
            "  const off = actualTicks * stride;",
            "  buf[off + 0] = i;",
            "  buf[off + 1] = route.lap || 1;",
            "  buf[off + 2] = route.section || 0;",
            "  buf[off + 3] = route.localDistance || 0;",
            "  buf[off + 4] = route.distance || 0;",
            "  buf[off + 5] = b.position.x || 0;",
            "  buf[off + 6] = b.position.z || 0;",
            "  buf[off + 7] = env.v.displaySpeedKmh() || r.numbers[57] || 0;",
            "  buf[off + 8] = (obs[34] || 0) * 100.0;",
            "  buf[off + 9] = r.physicsState ?? r.numbers[35] ?? 0;",
            "  buf[off + 10] = r.numbers[33] || 0;",
            "  buf[off + 11] = r.numbers[34] || 0;",
            "  buf[off + 12] = st.nitro || 0;",
            "  buf[off + 13] = st.boostGauge || 0;",
            "  buf[off + 14] = r.instantGauge ?? r.numbers[7] ?? 0;",
            "  buf[off + 15] = drifting;",
            "  buf[off + 16] = st.slipAngle || 0;",
            "  buf[off + 17] = turnCurve;",
            "  buf[off + 18] = wall ? 1 : 0;",
            "  buf[off + 19] = r.instantAccelerationActive ? 1 : 0;",
            "  actualTicks++;",
            "  if (env.done) break;",
            "}",
            "const trimmed = buf.subarray(0, actualTicks * stride);",
            "writeFileSync(outBinFile, Buffer.from(trimmed.buffer, trimmed.byteOffset, trimmed.byteLength));",
            "const secLens = env.road.sections.map((s: any) => s.length || 0);",
            "const lapLength = env.world.lapLength || secLens.reduce((a: number, b: number) => a + b, 0);",
            "const meta = {",
            "  track: env.trackId, kart: env.v.kartItemId || " + str(eff_kart) + ", laps: " + str(eff_laps) + ",",
            "  tick_ms: " + str(eff_tick_ms) + ", speed_grade: " + str(eff_speed) + ",",
            "  actual_ticks: actualTicks, done: env.done || '', race_ms: env.raceMs || 0,",
            "  lap_times_ms: env.lapTimes || [], rescues: env.rescues || 0,",
            "  lap_length_m: lapLength, n_sections: env.road.sections.length,",
            "};",
            "writeFileSync(outMetaFile, JSON.stringify(meta, null, 2));",
        ]
    )

    with tempfile.TemporaryDirectory(prefix="corner_bleeding_js_") as td_str:
        td = Path(td_str)
        ts_file = td / "trace.ts"
        bundle_file = td / "trace.mjs"
        bin_file = td / "trace.f64"
        meta_file = td / "meta.json"
        ts_file.write_text(ts_source, encoding="utf-8")

        profiles_src = next(
            (
                p
                for p in (
                    client / "kart-profiles.json",
                    WEBCLONE_DIR / "KartSim-src" / "client" / "kart-profiles.json",
                    WEBCLONE_DIR / "bench" / "kart-profiles.json",
                )
                if p.is_file()
            ),
            None,
        )
        if profiles_src is not None:
            profiles_dst = td / "kart-profiles.json"
            try:
                profiles_dst.symlink_to(profiles_src)
            except OSError:
                shutil.copy2(profiles_src, profiles_dst)

        subprocess.run(
            ["node", str(WEBCLONE_DIR / "bench" / "build-research.mjs"), str(client), str(ts_file), str(bundle_file)],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
        try:
            subprocess.run(
                ["node", str(bundle_file), str(fingering_path.resolve()), str(track_file.resolve()), str(bin_file), str(meta_file)],
                cwd=str(client),
                check=True,
                capture_output=True,
                text=True,
                timeout=180,
            )
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"Node.js trace failed (rc={exc.returncode}):\n{exc.stderr}\n{exc.stdout}") from exc
        raw = np.frombuffer(bin_file.read_bytes(), dtype=np.float64)
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        arr = raw.reshape(-1, len(COLS)).copy()
        return arr, meta, ticks_spec[: arr.shape[0]]


def extract_edge_events(ticks_spec: list[dict[str, Any]]) -> dict[str, np.ndarray]:
    """Count per-tick #313 repeat_down L/R, nitro taps, and exceed taps directly from fingering edges."""
    n = len(ticks_spec)
    held = {0: False, 1: False, 2: False, 3: False, 4: False, 5: False, 8: False}
    rdown_l = np.zeros(n, dtype=np.int32)
    rdown_r = np.zeros(n, dtype=np.int32)
    boost_ev = np.zeros(n, dtype=np.int32)
    exceed_ev = np.zeros(n, dtype=np.int32)
    up_retap = np.zeros(n, dtype=np.int32)

    for i, tk in enumerate(ticks_spec):
        was_up = held[2]
        rel_up = False
        for e in tk.get("edges") or ():
            act = int(e.get("action", -1))
            down = bool(e.get("down", False))
            if act == 0:
                if down and held[0]:
                    rdown_l[i] = 1
                held[0] = down
            elif act == 1:
                if down and held[1]:
                    rdown_r[i] = 1
                held[1] = down
            elif act == 2:
                if (not down) and was_up:
                    rel_up = True
                if down and rel_up:
                    up_retap[i] = 1
                held[2] = down
            elif act == 5:
                if down:
                    boost_ev[i] = 1
                held[5] = down
            elif act == 8:
                if down:
                    exceed_ev[i] = 1
                held[8] = down
            elif act in held:
                held[act] = down
    return {
        "rdown_l": rdown_l,
        "rdown_r": rdown_r,
        "boost_ev": boost_ev,
        "exceed_ev": exceed_ev,
        "up_retap": up_retap,
    }


def _segment_lap_zones(
    lap_mask: np.ndarray,
    spd_kmh: np.ndarray,
    turn_curve: np.ndarray,
    drifting: np.ndarray,
    *,
    ref_boost_kmh: float = 288.0,
    min_sep_ticks: int = 180,
    half_win_max: int = 160,
    launch_skip_ticks: int = 160,
) -> list[dict[str, Any]]:
    """Map-agnostic individual-corner segmentation centered on physical speed valleys / curvature peaks.

    Each corner is bounded cleanly by the local speed maxima between adjacent apex valleys
    (clamped to `±half_win_max` ticks = `±1.28s`), avoiding multi-corner merging so downstream
    single-corner rebuilders (`gpu_v20_corner_rebuilder.py`) get exact `[start_tick, end_tick]` targets.
    """
    idxs = np.flatnonzero(lap_mask)
    if idxs.size < 40:
        return []
    t_lo, t_hi = int(idxs[0]), int(idxs[-1]) + 1
    eval_lo = max(t_lo, launch_skip_ticks) if t_lo < launch_skip_ticks else t_lo

    k_sm = np.ones(25, dtype=np.float64) / 25.0
    sm_spd = np.convolve(spd_kmh[t_lo:t_hi], k_sm, mode="same")
    sm_tc = np.convolve(turn_curve[t_lo:t_hi], k_sm, mode="same")
    n_lp = t_hi - t_lo

    # Collect candidate corner apexes (local minima of smoothed speed with real speed drop or turn curvature)
    raw_valleys: list[int] = []
    start_rel = max(30, eval_lo - t_lo)
    for r in range(start_rel, n_lp - 30):
        w0, w1 = max(0, r - 60), min(n_lp, r + 61)
        if sm_spd[r] <= np.min(sm_spd[w0:w1]) + 1e-9:
            is_corner = (sm_spd[r] < ref_boost_kmh - 6.0) or (abs(sm_tc[r]) >= 0.45) or (drifting[t_lo + r] > 0.5)
            if is_corner:
                raw_valleys.append(r)

    # Non-maximum suppression: keep deepest speed valley within min_sep_ticks
    valleys: list[int] = []
    for r in sorted(raw_valleys, key=lambda idx: float(sm_spd[idx])):
        if all(abs(r - v) >= min_sep_ticks for v in valleys):
            valleys.append(r)
    valleys.sort()

    # Bound each apex cleanly between adjacent local speed maxima (capped to ±half_win_max)
    corners: list[list[int]] = []
    for k, vr in enumerate(valleys):
        left_lim = max(0, vr - half_win_max)
        right_lim = min(n_lp, vr + half_win_max)
        if k > 0:
            prev_v = valleys[k - 1]
            pk_l = prev_v + int(np.argmax(sm_spd[prev_v : vr + 1]))
            left_lim = max(left_lim, pk_l)
        if k + 1 < len(valleys):
            next_v = valleys[k + 1]
            pk_r = vr + int(np.argmax(sm_spd[vr : next_v + 1]))
            right_lim = min(right_lim, pk_r)
        if corners and left_lim < corners[-1][1]:
            mid = (corners[-1][1] + left_lim) // 2
            corners[-1][1] = mid
            left_lim = mid
        if right_lim - left_lim >= 40:
            corners.append([left_lim, right_lim])

    # Interleave connectors/straights so the whole lap is partitioned
    zones: list[dict[str, Any]] = []
    cur = 0
    c_num = 0
    s_num = 0
    for cs, ce in corners:
        if cs - cur >= 30:
            s_num += 1
            zones.append({"kind": "straight", "local_idx": s_num, "start_tick": t_lo + cur, "end_tick": t_lo + cs})
        elif zones and cs > cur:
            zones[-1]["end_tick"] = t_lo + cs
        c_num += 1
        zones.append({"kind": "corner", "local_idx": c_num, "start_tick": t_lo + cs, "end_tick": t_lo + ce})
        cur = ce
    if (n_lp - cur) >= 30:
        s_num += 1
        zones.append({"kind": "straight", "local_idx": s_num, "start_tick": t_lo + cur, "end_tick": t_hi})
    elif zones and cur < n_lp:
        zones[-1]["end_tick"] = t_hi
    return zones


def analyze_bleeding(
    trace: np.ndarray,
    meta: dict[str, Any],
    ev: dict[str, np.ndarray],
) -> dict[str, Any]:
    """Compute exact corner-by-corner physical bleeding metrics & Top-6 / Top-12 ranking."""
    tick_ms = float(meta["tick_ms"])
    dt_s = tick_ms / 1000.0
    lap_len_m = float(meta["lap_length_m"])
    T = int(trace.shape[0])

    lap = trace[:, 1].astype(np.int32)
    sec = trace[:, 2].astype(np.int32)
    prog_m = trace[:, 4]
    x = trace[:, 5]
    z = trace[:, 6]
    spd_kmh = trace[:, 7]
    lat_m = trace[:, 8]
    ps = trace[:, 9].astype(np.int32)
    b50 = trace[:, 11]
    nitro = trace[:, 12].astype(np.int32)
    gauge = trace[:, 13]
    drifting = trace[:, 15]
    slip = trace[:, 16]
    turn_curve = trace[:, 17]
    wall = trace[:, 18].astype(np.int32)
    exceed_act = trace[:, 19].astype(np.int32)

    # Per-tick XZ arc step
    dx = np.diff(x, prepend=x[0])
    dz = np.diff(z, prepend=z[0])
    arc_step_m = np.hypot(dx, dz)

    # Own-trajectory physical reference speeds (100% map- & kart-agnostic, ZERO competitor data!)
    post_launch = spd_kmh[min(200, T // 10) :]
    boosted_mask = (ps == 2) | (ps == 3) | (ps == 4)
    ref_boost_kmh = float(np.percentile(spd_kmh[boosted_mask], 75)) if np.any(boosted_mask) else float(np.percentile(post_launch, 80))
    ref_ps2_kmh = float(np.percentile(spd_kmh[ps == 2], 70)) if np.any(ps == 2) else ref_boost_kmh
    ref_corner_kmh = float(np.percentile(post_launch, 65))
    ref_boost_mps = max(20.0, ref_boost_kmh / 3.6)

    # Detect missed b50 windows: b50 transitions >0 -> <=0 without ps becoming 2
    b50_missed = np.zeros(T, dtype=np.int32)
    for i in range(1, T):
        if b50[i - 1] > 0.0 and b50[i] <= 0.0 and ps[i] != 2 and ps[i - 1] != 2:
            b50_missed[i] = 1

    # Segment each lap cleanly into individual physical corners & connectors
    dprog_step = np.diff(prog_m, prepend=prog_m[0])
    all_zones: list[dict[str, Any]] = []
    for lp in sorted(set(int(v) for v in lap)):
        lmask = lap == lp
        zones_lp = _segment_lap_zones(lmask, spd_kmh, turn_curve, drifting, ref_boost_kmh=ref_boost_kmh)
        for zinfo in zones_lp:
            s, e = int(zinfo["start_tick"]), int(zinfo["end_tick"])
            if e <= s + 2:
                continue
            sl = slice(s, e)
            n_t = e - s
            dur_ms = n_t * tick_ms
            is_launch_zone = (lp == 1 and s < 120)

            # 1) Path length & lateral excess (ignore route-projection pauses on jump/shortcut ticks where dprog <= 0.1*arc)
            p_start = float(prog_m[s])
            p_end = float(prog_m[e - 1])
            route_d_m = max(0.0, p_end - p_start)
            actual_arc_m = float(np.sum(arc_step_m[s + 1 : e]))
            arc_z = arc_step_m[s + 1 : e]
            dp_z = dprog_step[s + 1 : e]
            valid_proj = (arc_z > 1e-3) & (dp_z > 0.25 * arc_z) & (dp_z < 2.5 * arc_z)
            extra_arc_m = float(np.sum(np.maximum(0.0, arc_z[valid_proj] - dp_z[valid_proj]))) if np.any(valid_proj) else 0.0
            mean_spd_kmh = float(np.mean(spd_kmh[sl]))
            mean_spd_mps = max(15.0, mean_spd_kmh / 3.6)
            path_bleed_ms = (extra_arc_m / mean_spd_mps) * 1000.0
            mean_abs_lat_m = float(np.mean(np.abs(lat_m[sl])))
            max_abs_lat_m = float(np.max(np.abs(lat_m[sl])))

            # 2) Apex min speed & exit speed deficit
            apex_min_kmh = float(np.min(spd_kmh[sl]))
            apex_tick = s + int(np.argmin(spd_kmh[sl]))
            exit_slice = slice(max(s, e - 16), e)
            exit_kmh = float(np.mean(spd_kmh[exit_slice]))
            if is_launch_zone:
                # Standing-start acceleration is physically unavoidable; exclude first 150t from speed bleed
                eval_sl = slice(min(e, max(s, 150)), e)
            else:
                eval_sl = sl
            if eval_sl.stop > eval_sl.start:
                v_arr = np.maximum(10.0, spd_kmh[eval_sl])
                # Time lost from speed dipping below own-PB reference corner pace (ref_corner_kmh)
                spd_def_frac = np.maximum(0.0, (ref_corner_kmh - v_arr) / ref_corner_kmh)
                apex_time_loss_ms = float(np.sum(spd_def_frac) * tick_ms)
            else:
                apex_time_loss_ms = 0.0
            # Exit momentum carryover loss if exiting below own boosted cruise
            exit_def_kmh = max(0.0, ref_boost_kmh - exit_kmh)
            exit_carry_ms = (exit_def_kmh / max(100.0, ref_boost_kmh)) * 120.0 if not is_launch_zone else 0.0
            speed_bleed_ms = apex_time_loss_ms + exit_carry_ms

            # 3) ps=2 coverage, longest non-ps2 gap, nitro drought (ps==0)
            ps_sl = ps[sl]
            ps2_t = int(np.sum(ps_sl == 2))
            ps2_frac = ps2_t / max(1, n_t)
            # Longest contiguous non-ps2 gap
            non_ps2_run = 0
            max_non_ps2_run = 0
            for pv in ps_sl:
                if pv == 2:
                    non_ps2_run = 0
                else:
                    non_ps2_run += 1
                    if non_ps2_run > max_non_ps2_run:
                        max_non_ps2_run = non_ps2_run
            non_ps2_gap_ms = max_non_ps2_run * tick_ms

            # Nitro drought: completely unboosted (`ps == 0`), excluding standing launch
            drought_mask = (ps[eval_sl] == 0) if (eval_sl.stop > eval_sl.start) else np.zeros(0, dtype=bool)
            drought_t = int(np.sum(drought_mask))
            drought_ms = drought_t * tick_ms
            if drought_t > 0:
                v_dr = np.maximum(15.0, spd_kmh[eval_sl][drought_mask])
                drought_loss_ms = float(np.sum(np.maximum(0.0, 1.0 - v_dr / ref_boost_kmh)) * tick_ms)
            else:
                drought_loss_ms = 0.0
            # Bonus penalty for missed b50 R-Link opportunities & low ps=2 inside corners
            missed_b50_cnt = int(np.sum(b50_missed[sl]))
            ps2_gap_loss_ms = (
                max(0.0, (0.35 - ps2_frac)) * dur_ms * 0.08
                if (zinfo["kind"] == "corner" and not is_launch_zone)
                else 0.0
            ) + missed_b50_cnt * 18.0
            boost_bleed_ms = drought_loss_ms + ps2_gap_loss_ms

            # 4) Charge/gauge overflow, severe over-slip (>0.95 rad = 54.4 deg scrub!), wasted drift, rdown L/R
            dr_sl = drifting[sl] > 0.5
            dr_t = int(np.sum(dr_sl))
            ovf_t = int(np.sum(dr_sl & (nitro[sl] >= 2) & (gauge[sl] >= 0.95)))
            overslip_t = int(np.sum(dr_sl & (np.abs(slip[sl]) > 0.95)))
            straight_dr_t = int(np.sum(dr_sl & (np.abs(turn_curve[sl]) < 0.10)))
            charge_bleed_ms = (ovf_t * 2.0) + (overslip_t * 0.9) + (straight_dr_t * 0.6)

            rd_l = int(np.sum(ev["rdown_l"][sl]))
            rd_r = int(np.sum(ev["rdown_r"][sl]))
            rdown_total = rd_l + rd_r
            bs_cnt = int(np.sum(ev["boost_ev"][sl]))
            ex_cnt = int(np.sum(ev["exceed_ev"][sl]))
            exceed_t = int(np.sum(exceed_act[sl] > 0))
            below_220_t = int(np.sum(spd_kmh[sl] < 220.0))
            wall_t = int(np.sum(wall[sl]))

            # Turn direction from signed turn_curve mean
            tc_mean = float(np.mean(turn_curve[sl]))
            tc_peak = float(turn_curve[s + int(np.argmax(np.abs(turn_curve[sl])))])
            if zinfo["kind"] == "straight":
                tdir = "S"
            elif tc_mean >= 0.05:
                tdir = "L"
            elif tc_mean <= -0.05:
                tdir = "R"
            else:
                tdir = "L" if tc_peak >= 0.0 else "R"

            # Composite physical bleeding score (ms) + primary cause
            bleed_components = {
                "path": round(path_bleed_ms, 2),
                "apex_speed": round(speed_bleed_ms, 2),
                "nitro_drought": round(drought_loss_ms, 2),
                "ps2_gap": round(ps2_gap_loss_ms, 2),
                "charge_waste": round(charge_bleed_ms, 2),
            }
            primary_cause = max(bleed_components.items(), key=lambda kv: kv[1])[0]
            bleed_score_ms = float(path_bleed_ms + speed_bleed_ms + boost_bleed_ms + charge_bleed_ms)

            lap_prog_start = max(0.0, p_start - (lp - 1) * lap_len_m)
            lap_prog_end = max(0.0, p_end - (lp - 1) * lap_len_m)
            zone_id = f"L{lp}_{'C' if zinfo['kind'] == 'corner' else 'S'}{zinfo['local_idx']:02d}_{tdir}"
            all_zones.append(
                {
                    "zone_id": zone_id,
                    "kind": zinfo["kind"],
                    "lap": lp,
                    "turn_dir": tdir,
                    "start_tick": s,
                    "end_tick": e,
                    "duration_ticks": n_t,
                    "duration_ms": round(dur_ms, 1),
                    "sec_start": int(sec[s]),
                    "sec_end": int(sec[e - 1]),
                    "prog_start_m": round(p_start, 2),
                    "prog_end_m": round(p_end, 2),
                    "lap_prog_start_m": round(lap_prog_start, 2),
                    "lap_prog_end_m": round(lap_prog_end, 2),
                    "route_dist_m": round(route_d_m, 2),
                    "arc_len_m": round(actual_arc_m, 2),
                    "actual_arc_m": round(actual_arc_m, 2),
                    "extra_arc_m": round(extra_arc_m, 2),
                    "mean_abs_lat_m": round(mean_abs_lat_m, 2),
                    "max_abs_lat_m": round(max_abs_lat_m, 2),
                    "min_speed_kmh": round(apex_min_kmh, 2),
                    "mean_speed_kmh": round(mean_spd_kmh, 2),
                    "ticks_below_220kmh": below_220_t,
                    "apex_min_kmh": round(apex_min_kmh, 2),
                    "apex_tick": apex_tick,
                    "exit_kmh": round(exit_kmh, 2),
                    "ps2_ticks": ps2_t,
                    "ps2_frac": round(ps2_frac, 4),
                    "max_non_ps2_gap_ms": round(non_ps2_gap_ms, 1),
                    "nitro_drought_ticks": drought_t,
                    "nitro_drought_ms": round(drought_ms, 1),
                    "missed_b50_windows": missed_b50_cnt,
                    "drift_ticks": dr_t,
                    "gauge_overflow_ticks": ovf_t,
                    "overslip_ticks": overslip_t,
                    "straight_drift_ticks": straight_dr_t,
                    "rdown_ticks": rdown_total,
                    "rdown_l": rd_l,
                    "rdown_r": rd_r,
                    "boost_events": bs_cnt,
                    "exceed_ticks": exceed_t,
                    "exceed_events": ex_cnt,
                    "wall_ticks": wall_t,
                    "turn_curve_peak": round(tc_peak, 3),
                    "bleed_components_ms": bleed_components,
                    "bleed_score_ms": round(bleed_score_ms, 2),
                    "primary_cause": primary_cause,
                }
            )

    # Lap 1 vs Lap 2 self-comparison at matched lap progress (pure Scheme A!)
    def _elapsed_for_lap_prog_span(lp_target: int, p0: float, p1: float) -> float | None:
        m = lap == lp_target
        idxs = np.flatnonzero(m)
        if idxs.size < 2:
            return None
        lp_p = prog_m[idxs] - (lp_target - 1) * lap_len_m
        i0 = int(np.searchsorted(lp_p, p0))
        i1 = int(np.searchsorted(lp_p, p1))
        if i0 >= idxs.size or i1 >= idxs.size or i1 <= i0:
            return None
        return float((idxs[i1] - idxs[i0]) * tick_ms)

    for z in all_zones:
        other_lp = 2 if z["lap"] == 1 else 1
        other_ms = _elapsed_for_lap_prog_span(other_lp, z["lap_prog_start_m"], z["lap_prog_end_m"])
        if other_ms is not None:
            z["other_lap_ms"] = round(other_ms, 1)
            z["vs_other_lap_delta_ms"] = round(z["duration_ms"] - other_ms, 1)  # >0 means THIS lap was slower!
        else:
            z["other_lap_ms"] = None
            z["vs_other_lap_delta_ms"] = None

    corners_only = [z for z in all_zones if z["kind"] == "corner"]
    corners_ranked = sorted(corners_only, key=lambda z: z["bleed_score_ms"], reverse=True)
    all_ranked = sorted(all_zones, key=lambda z: z["bleed_score_ms"], reverse=True)

    # Global summary stats
    global_summary = {
        "race_ms": float(meta["race_ms"]),
        "lap_times_ms": meta.get("lap_times_ms", []),
        "actual_ticks": T,
        "lap_length_m": round(lap_len_m, 2),
        "total_route_dist_m": round(float(prog_m[-1] - prog_m[0]), 2),
        "total_actual_arc_m": round(float(np.sum(arc_step_m[1:])), 2),
        "total_extra_arc_m": round(max(0.0, float(np.sum(arc_step_m[1:]) - (prog_m[-1] - prog_m[0]))), 2),
        "ref_boost_kmh": round(ref_boost_kmh, 2),
        "ref_ps2_kmh": round(ref_ps2_kmh, 2),
        "ref_corner_kmh": round(ref_corner_kmh, 2),
        "ps2_ticks": int(np.sum(ps == 2)),
        "ps2_frac": round(float(np.mean(ps == 2)), 4),
        "nitro_drought_ticks": int(np.sum(ps[min(150, T) :] == 0)),
        "nitro_drought_ms": round(float(np.sum(ps[min(150, T) :] == 0)) * tick_ms, 1),
        "missed_b50_windows": int(np.sum(b50_missed)),
        "gauge_overflow_ticks": int(np.sum((drifting > 0.5) & (nitro >= 2) & (gauge >= 0.95))),
        "overslip_ticks": int(np.sum((drifting > 0.5) & (np.abs(slip) > 0.95))),
        "rdown_ticks_total": int(np.sum(ev["rdown_l"]) + np.sum(ev["rdown_r"])),
        "rdown_l_total": int(np.sum(ev["rdown_l"])),
        "rdown_r_total": int(np.sum(ev["rdown_r"])),
        "exceed_ticks_total": int(np.sum(exceed_act > 0)),
        "ticks_below_220kmh_post_launch": int(np.sum(spd_kmh[min(150, T) :] < 220.0)),
        "wall_ticks": int(np.sum(wall)),
        "rescues": int(meta.get("rescues", 0)),
        "num_corners": len(corners_only),
        "num_zones": len(all_zones),
        "sum_corner_bleed_ms": round(sum(z["bleed_score_ms"] for z in corners_only), 1),
    }

    return {
        "schema": "v208-corner-bleeding-v1",
        "scheme_a_verified": True,
        "meta": meta,
        "global_summary": global_summary,
        "top_corners": corners_ranked[:12],
        "top6_corners": corners_ranked[:6],
        "all_zones_ranked": all_ranked,
        "zones_chronological": all_zones,
    }


def format_markdown_table(report: dict[str, Any], top_n: int = 12) -> str:
    rows = report["top_corners"][:top_n]
    lines = [
        "| Rank | Zone | Lap | Dir | Ticks `[s..e]` | Prog (m) | Bleed (ms) | Primary | ExtraArc (m) | Apex/Exit (km/h) | `ps=2`% | Drought (ms) | L/R rdown | vs Other Lap |",
        "|---:|---|---:|:---:|---|---:|---:|---|---:|---:|---:|---:|:---:|---:|",
    ]
    for rank, z in enumerate(rows, 1):
        delta_s = f"{z['vs_other_lap_delta_ms']:+.0f}ms" if z["vs_other_lap_delta_ms"] is not None else "n/a"
        lines.append(
            f"| {rank} | `{z['zone_id']}` | L{z['lap']} | {z['turn_dir']} | `{z['start_tick']}..{z['end_tick']}` | "
            f"`{z['prog_start_m']:.0f}..{z['prog_end_m']:.0f}` | **{z['bleed_score_ms']:.1f}** | `{z['primary_cause']}` | "
            f"{z['extra_arc_m']:.2f} | {z['apex_min_kmh']:.1f}/{z['exit_kmh']:.1f} | "
            f"{z['ps2_frac'] * 100:.1f}% | {z['nitro_drought_ms']:.0f} | {z['rdown_l']}/{z['rdown_r']} | {delta_s} |"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Pillar 1: Corner-by-Corner Physical Bleeding Audit (Pure-CPU Node.js, Scheme A)")
    ap.add_argument("--fingering", type=Path, default=DEFAULT_FINGERING, help="Path to own 8ms fingering JSON")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output structured JSON report path")
    ap.add_argument("--client", type=Path, default=DEFAULT_CLIENT, help="KartSim-src/client directory")
    ap.add_argument("--track", default="village_R01", help="Track ID")
    ap.add_argument("--kart", type=int, default=None, help="Override kartItemId")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    t0 = time.perf_counter()
    fingering_path = args.fingering.resolve()
    trace, meta, ticks_spec = run_js_trace(fingering_path, client=args.client, track=args.track, kart=args.kart)
    ev = extract_edge_events(ticks_spec)
    report = analyze_bleeding(trace, meta, ev)
    report["fingering_path"] = str(fingering_path)
    report["fingering_sha256"] = hashlib.sha256(fingering_path.read_bytes()).hexdigest()[:16]
    report["audit_wall_s"] = round(time.perf_counter() - t0, 2)

    out_path = args.out.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(f".{out_path.name}.{int(time.time())}.tmp")
    tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(out_path)

    gs = report["global_summary"]
    print(
        f"[BLEEDING AUDIT] race_ms={gs['race_ms']:.1f} laps={gs['lap_times_ms']} ticks={gs['actual_ticks']} "
        f"extra_arc={gs['total_extra_arc_m']:.1f}m ps2={gs['ps2_frac']*100:.1f}% drought={gs['nitro_drought_ms']:.0f}ms "
        f"missed_b50={gs['missed_b50_windows']} ovf={gs['gauge_overflow_ticks']}t overslip={gs['overslip_ticks']}t "
        f"rdown_L/R={gs['rdown_l_total']}/{gs['rdown_r_total']} ({report['audit_wall_s']:.2f}s) -> {out_path}",
        flush=True,
    )
    print(format_markdown_table(report, top_n=12), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
