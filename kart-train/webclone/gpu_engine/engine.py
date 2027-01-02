"""Unified map-agnostic & kart-agnostic GPU CUDA simulation engine (``KartCudaEngine``).

Consolidates:
  - ``CudaNativeEngine`` & optional ``CudaSearchOrchestrator`` C++/CUDA batch orchestration,
  - ``SnapshotPool`` in-VRAM state save / restore / gather / scatter,
  - Deterministic ``8ms`` (``1x8ms``) and ``16ms`` (``2x8ms``) batch stepping & K-tick rollouts,
  - ``#313 repeat_down`` lossless codec & anti-drift-break ``L+R+Shift`` latch,
  - Four-wheel grounded (``grounded_4w``) macro/boost-start gate & ``sboost_protect_nitro_ms`` guard,
  - Unified collision / boost / airborne / body-yaw telemetry & trajectory checkpoint profiler,
  - Official Node.js ``KartEnv(dualBoost='keys')`` ``0-ULP`` Triple Admission Gate bridge.
"""

from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import math
import os
import shutil
import subprocess
import sys
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import torch

from .policy_actions import dual_nitro_sboost_protected

from .track_kart import (
    WEBCLONE_DIR,
    ResolvedTrackKart,
    TrackKartCatalog,
    assert_scheme_a_clean,
    assert_scheme_a_json_doc,
    ensure_webclone_sys_path,
    is_scheme_a_clean,
)

# ---------------------------------------------------------------------------
# Canonical [contract-v19-repeat-down] (#313) Lossless Codec & Sanitizer
# ---------------------------------------------------------------------------
WANT_KEYS_COLS: tuple[str, ...] = ("up", "down", "left", "right", "drift", "boost", "exceed")
WANT_KEYS_COL_TO_ACT: tuple[int, ...] = (2, 3, 0, 1, 4, 5, 8)
WANT_KEYS_ACT_TO_COL: dict[int, int] = {act: col for col, act in enumerate(WANT_KEYS_COL_TO_ACT)}


def want_keys_to_edges(wk: np.ndarray) -> tuple[list[list[dict[str, Any]]], list[dict[str, bool]], int]:
    """Convert ``(T, 7)`` int32 ``want_keys`` -> exact ``(edges[], keys[], dual_tap_count)``."""
    arr = np.asarray(wk, dtype=np.int32)
    n = int(arr.shape[0])
    all_edges: list[list[dict[str, Any]]] = []
    all_keys: list[dict[str, bool]] = []
    held = [0] * 7
    tap_count = 0
    for t in range(n):
        row = arr[t]
        edges: list[dict[str, Any]] = []
        new_held = list(held)

        # 0: UP (action 2)
        v0 = int(row[0])
        if v0 == 2 and held[0] == 1:
            edges.append({"action": 2, "down": False})
            edges.append({"action": 2, "down": True})
            new_held[0] = 1
        else:
            w0 = 1 if v0 != 0 else 0
            if w0 != held[0]:
                edges.append({"action": 2, "down": bool(w0)})
                new_held[0] = w0

        # 1: DOWN (action 3)
        w1 = 1 if int(row[1]) != 0 else 0
        if w1 != held[1]:
            edges.append({"action": 3, "down": bool(w1)})
            new_held[1] = w1

        # 2a: LEFT normal (action 0, deferred if v2 == 2)
        v2 = int(row[2])
        if v2 != 2:
            w2 = 1 if v2 != 0 else 0
            if w2 != held[2]:
                edges.append({"action": 0, "down": bool(w2)})
                new_held[2] = w2

        # 3: RIGHT (action 1; v3 == 2 emits {1, true} without bogus release)
        v3 = int(row[3])
        if v3 == 2:
            edges.append({"action": 1, "down": True})
            new_held[3] = 1
        else:
            w3 = 1 if v3 != 0 else 0
            if w3 != held[3]:
                edges.append({"action": 1, "down": bool(w3)})
                new_held[3] = w3

        # 2b: LEFT repeat_down / force-down LAST (action 0; runs AFTER RIGHT)
        if v2 == 2:
            edges.append({"action": 0, "down": True})
            new_held[2] = 1

        # 4: DRIFT (action 4)
        w4 = 1 if int(row[4]) != 0 else 0
        if w4 != held[4]:
            edges.append({"action": 4, "down": bool(w4)})
            new_held[4] = w4

        # 5: BOOST (action 5) & 6: EXCEED (action 8)
        for c, act in ((5, 5), (6, 8)):
            vc = int(row[c])
            hc = held[c]
            if vc == 2 and hc == 1:
                edges.append({"action": act, "down": False})
                edges.append({"action": act, "down": True})
                new_held[c] = 1
                if c == 5:
                    tap_count += 1
            elif vc == 3:
                if hc == 1:
                    edges.append({"action": act, "down": False})
                edges.append({"action": act, "down": True})
                edges.append({"action": act, "down": False})
                new_held[c] = 0
                if c == 5:
                    tap_count += 1
            else:
                wc = 1 if vc in (1, 2) else 0
                if wc != hc:
                    edges.append({"action": act, "down": bool(wc)})
                    new_held[c] = wc

        held = new_held
        all_edges.append(edges)
        all_keys.append({WANT_KEYS_COLS[c]: bool(held[c]) for c in range(7)})
    return all_edges, all_keys, tap_count


def _validate_edge_encoding(ticks: Sequence[Mapping[str, Any]], wk: np.ndarray) -> None:
    """Reject ordered events that fixed-width ``want_keys`` would alter."""
    encoded_edges, encoded_keys, _ = want_keys_to_edges(wk)
    held = {name: False for name in WANT_KEYS_COLS}
    for t, tk in enumerate(ticks):
        edges = tk.get("edges") if isinstance(tk, Mapping) else None
        if not isinstance(edges, list):
            held = dict(encoded_keys[t])
            continue
        original: list[tuple[int, bool]] = []
        for edge in edges:
            action, down = int(edge["action"]), bool(edge["down"])
            col = WANT_KEYS_ACT_TO_COL.get(action)
            if col is None:
                raise ValueError(f"tick {t}: action {action} is not supported by GPU want_keys")
            held[WANT_KEYS_COLS[col]] = down
            if down or action not in (5, 8):
                original.append((action, down))
        canonical = [
            (edge["action"], edge["down"])
            for edge in encoded_edges[t]
            if edge["down"] or edge["action"] not in (5, 8)
        ]
        if original != canonical or held != encoded_keys[t]:
            raise ValueError(
                f"tick {t}: ordered edges are not losslessly representable by GPU want_keys; "
                "keep the original edges for JS replay (intra-tick releases, repeats or order would change)"
            )


def edges_to_want_keys(ticks: Sequence[Mapping[str, Any]], *, strict: bool = False) -> np.ndarray:
    """Convert fingering ``ticks[]`` (ordered ``edges`` or ``keys``) -> ``(T, 7)`` int32 ``want_keys``."""
    n = len(ticks)
    wk = np.zeros((n, 7), dtype=np.int32)
    held = [0] * 7
    for t, tk in enumerate(ticks):
        edges = tk.get("edges") if isinstance(tk, Mapping) else None
        if isinstance(edges, list):
            saw_down = [False] * 7
            saw_up = [False] * 7
            saw_repeat_down = [False] * 7
            last_pos = [-1] * 7
            cur = list(held)
            for pos_i, e in enumerate(edges):
                c = WANT_KEYS_ACT_TO_COL.get(int(e["action"]))
                if c is None:
                    continue
                if bool(e["down"]):
                    if cur[c] == 1:
                        saw_repeat_down[c] = True
                    saw_down[c] = True
                    cur[c] = 1
                else:
                    saw_up[c] = True
                    cur[c] = 0
                last_pos[c] = pos_i

            for c in range(7):
                if c == 0:
                    wk[t, 0] = 2 if (held[0] == 1 and saw_up[0] and saw_down[0] and cur[0] == 1) else cur[0]
                elif c == 2:
                    rt_after_lt = saw_down[3] and (last_pos[3] > last_pos[2])
                    lt_after_rt = saw_down[2] and (last_pos[3] >= 0) and (last_pos[2] > last_pos[3])
                    if cur[2] == 1 and ((saw_repeat_down[2] and not rt_after_lt) or lt_after_rt):
                        wk[t, 2] = 2
                    else:
                        wk[t, 2] = cur[2]
                elif c == 3:
                    wk[t, 3] = 2 if (cur[3] == 1 and saw_repeat_down[3]) else cur[3]
                elif c in (5, 6):
                    if held[c] == 1 and saw_up[c] and saw_down[c] and cur[c] == 1:
                        wk[t, c] = 2
                    elif saw_down[c] and saw_up[c] and cur[c] == 0:
                        wk[t, c] = 3
                    elif held[c] == 1 and saw_repeat_down[c] and cur[c] == 1:
                        wk[t, c] = 2
                    else:
                        wk[t, c] = cur[c]
                else:
                    wk[t, c] = cur[c]
            held = cur
        else:
            keys = (tk.get("keys") or {}) if isinstance(tk, Mapping) else {}
            cur = [1 if keys.get(k) else 0 for k in WANT_KEYS_COLS]
            wk[t] = cur
            held = cur
    if strict:
        _validate_edge_encoding(ticks, wk)
    return wk


def sanitize_want_keys_sub(
    sub: np.ndarray,
    prev_row: np.ndarray | None = None,
) -> np.ndarray:
    """Enforce exact ``[contract-v19-repeat-down]`` (``#313``) lossless ``want_keys`` invariants."""
    out = np.asarray(sub, dtype=np.int32).copy()
    if out.shape[-2] == 0:
        return out
    out[..., 0] = np.clip(out[..., 0], 0, 2)
    out[..., 1] = (out[..., 1] != 0).astype(out.dtype)
    out[..., 2] = np.clip(out[..., 2], 0, 2)
    out[..., 3] = np.clip(out[..., 3], 0, 2)
    out[..., 4] = (out[..., 4] != 0).astype(out.dtype)
    out[..., 5] = np.clip(out[..., 5], 0, 3)
    out[..., 6] = np.clip(out[..., 6], 0, 3)

    if prev_row is None:
        prev0 = np.zeros((*out.shape[:-2], 1, 7), dtype=out.dtype)
    else:
        pr = np.asarray(prev_row, dtype=out.dtype)
        prev0 = np.broadcast_to(pr.reshape((*((1,) * (out.ndim - 2)), 1, 7)), (*out.shape[:-2], 1, 7))
    prev = np.concatenate([prev0, out[..., :-1, :]], axis=-2)

    p_up = prev[..., 0] != 0
    out[..., 0] = np.where((out[..., 0] == 2) & (~p_up), 1, out[..., 0])

    p_rt = prev[..., 3] != 0
    rt_clean = np.where((out[..., 3] == 2) & (~p_rt), 1, out[..., 3])
    saw_rt_down = (rt_clean == 2) | ((rt_clean == 1) & (~p_rt))

    p_lt = prev[..., 2] != 0
    lt_clean = np.where((out[..., 2] == 2) & (~p_lt) & (~saw_rt_down), 1, out[..., 2])
    out[..., 2] = lt_clean
    out[..., 3] = rt_clean

    for c in (5, 6):
        p_c = (prev[..., c] == 1) | (prev[..., c] == 2)
        out[..., c] = np.where((out[..., c] == 2) & (~p_c), 1, out[..., c])
    return out


def compute_final_held_7(wk: np.ndarray, init_held: Sequence[int] | None = None) -> np.ndarray:
    """Compute exact 7-key held state after executing ``wk`` (``wk=3`` tap+release ends at ``0``)."""
    arr = np.asarray(wk, dtype=np.int32)
    held = np.zeros((7,), dtype=np.int32) if init_held is None else np.asarray(init_held, dtype=np.int32).reshape(7).copy()
    for t in range(int(arr.shape[0])):
        row = arr[t]
        for c in range(5):
            held[c] = 1 if int(row[c]) != 0 else 0
        for c in (5, 6):
            vc = int(row[c])
            held[c] = 0 if vc in (0, 3) else 1
    return held


def compute_wk_sha256(wk: np.ndarray) -> str:
    """Deterministic SHA-256 hex digest of a ``(T, 7)`` ``want_keys`` trajectory."""
    arr = np.ascontiguousarray(np.asarray(wk, dtype=np.int32))
    return hashlib.sha256(arr.tobytes()).hexdigest()


def load_seed_want_keys(
    seed_json: str | Path,
    *,
    strict: bool = True,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Load a STRICT Scheme-A fingering JSON and decode ``(T, 7)`` int32 ``want_keys`` losslessly."""
    p = Path(seed_json)
    assert_scheme_a_clean(p)
    doc = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"Expected JSON object in {p}")
    assert_scheme_a_json_doc(doc, source_path=p)
    ticks = doc.get("ticks")
    if not isinstance(ticks, list) or not ticks:
        raise ValueError(f"Trajectory {p} contains no ticks.")
    wk = edges_to_want_keys(ticks, strict=strict)
    return wk, doc


def export_8ms_fingering_json(
    out_path: str | Path,
    wk: np.ndarray,
    *,
    resolved: ResolvedTrackKart,
    race_ms: int | None = None,
    airborne_starts: int = 0,
    wall_ticks: int = 0,
    rescues: int = 0,
    heavy_slams: int = 0,
    max_wall_drop_kmh: float = 0.0,
    source: str = "gpu_engine_self_generated",
    extra_meta: Mapping[str, Any] | None = None,
) -> Path:
    """Atomically write a canonical ``rl/fingering.py check``-compliant 8ms trajectory JSON."""
    dst = Path(out_path)
    assert_scheme_a_clean(dst, source)
    clean_wk = sanitize_want_keys_sub(np.asarray(wk, dtype=np.int32))
    edges_list, _, tap_count = want_keys_to_edges(clean_wk)
    tick_ms = int(resolved.tick_ms)
    eff_race_ms = int(race_ms) if race_ms is not None else int(clean_wk.shape[0]) * tick_ms

    kart_doc: dict[str, Any] = {"itemId": int(resolved.kart.kart_id)}
    if resolved.kart.kart_build:
        kart_doc["build"] = str(resolved.kart.kart_build)

    doc: dict[str, Any] = {
        "format": "kart-ai-live-trajectory-v1",
        "physicsVersion": resolved.physics_version,
        "source": str(source),
        "timing": {"tickMs": tick_ms, "repeat": 1},
        "race": {
            "trackId": str(resolved.track.track_id),
            "raceMs": eff_race_ms,
            "laps": int(resolved.track.laps),
            "kart": kart_doc,
            "speedGrade": int(resolved.race_speed),
            "version": str(resolved.race_version),
            "booster": bool(resolved.race_booster),
            "dualBoostAuto": bool(resolved.dual_boost_auto),
        },
        "conversion": {
            "sourceConfiguration": {
                "track": str(resolved.track.track_id),
                "kart": int(resolved.kart.kart_id),
                "region": str(resolved.race_version),
                "resourceVersion": "p3553",
                "speed": int(resolved.race_speed),
                "personalNitro": not bool(resolved.race_booster),
                "startSlot": 0,
            }
        },
        "v22_audit": {
            "airborne_starts": int(airborne_starts),
            "wall_ticks": int(wall_ticks),
            "rescues": int(rescues),
            "heavy_slams": int(heavy_slams),
            "max_wall_drop_kmh": float(max_wall_drop_kmh),
            "dual_taps": int(tap_count),
            "wk_sha256": compute_wk_sha256(clean_wk),
        },
        "ticks": [{"tick": i, "timeMs": i * tick_ms, "edges": edges} for i, edges in enumerate(edges_list)],
    }
    if extra_meta:
        doc["engine_meta"] = dict(extra_meta)
    assert_scheme_a_json_doc(doc, source_path=dst)

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, dst)
    return dst


# ---------------------------------------------------------------------------
# `#313 repeat_down` Anti-Drift-Break Latch & 4-Wheel Grounded Boost Gate
# ---------------------------------------------------------------------------
def apply_repeat_down_latch(
    wk: torch.Tensor,
    prev_held_7: torch.Tensor,
    drifting: torch.Tensor,
    *,
    rdown_dir: torch.Tensor | None = None,
    sub_tick_index: int = 0,
    rdown_sustained_2x8ms: bool = False,
) -> torch.Tensor:
    """Enforce ``#313 repeat_down`` anti-drift-break ``L+R+Shift`` latch on ``(B, 7)`` ``want_keys``.

    Guarantees:
      - When ``rdown_dir != 0`` (``+1`` = Left repeat-down, ``-1`` = Right repeat-down) while ``drifting``:
          * If both ``L`` & ``R`` are already held (``prev_L == 1 & prev_R == 1``):
              - ``sub_tick_index == 0`` (or ``rdown_sustained_2x8ms``): emits ``(2, 1, 1)`` or ``(1, 2, 1)``.
              - ``sub_tick_index == 1`` (unsustained 16ms odd sub-tick): holds ``(1, 1, 1)`` so drift never breaks!
          * If only one steer side is held: NEVER releases the held steer key; adds the missing side (``0 -> 1``)
            with ``Shift == 1`` to enter ``L+R+Shift`` dual-hold cleanly with zero drift interruption.
      - Sanitizes invalid ``wk=2`` repeat-down codes whenever ``prev_held`` does not permit lossless encoding.
    """
    out = wk.clone()
    dev = out.device
    dt = out.dtype
    held = prev_held_7.to(device=dev)
    dr = drifting.to(device=dev, dtype=torch.bool).reshape(-1)

    prev_up = held[:, 0] != 0
    prev_lt = held[:, 2] != 0
    prev_rt = held[:, 3] != 0
    both_held = prev_lt & prev_rt

    if rdown_dir is not None:
        rd = rdown_dir.to(device=dev, dtype=torch.int32).reshape(-1)
        want_l = dr & (rd > 0)
        want_r = dr & (rd < 0)
        want_any = want_l | want_r

        emit_pulse = (int(sub_tick_index) == 0) or bool(rdown_sustained_2x8ms)
        pulse_val = 2 if emit_pulse else 1

        lt_bh = torch.where(want_l, torch.full_like(out[:, 2], pulse_val), torch.ones_like(out[:, 2]))
        rt_bh = torch.where(want_r, torch.full_like(out[:, 3], pulse_val), torch.ones_like(out[:, 3]))

        lt_nbh = torch.where(want_l & (~prev_lt), torch.ones_like(out[:, 2]), prev_lt.to(dt))
        rt_nbh = torch.where(want_r & (~prev_rt), torch.ones_like(out[:, 3]), prev_rt.to(dt))

        new_lt = torch.where(both_held, lt_bh, lt_nbh)
        new_rt = torch.where(both_held, rt_bh, rt_nbh)

        out[:, 2] = torch.where(want_any, new_lt, out[:, 2])
        out[:, 3] = torch.where(want_any, new_rt, out[:, 3])
        out[:, 4] = torch.where(want_any, torch.ones_like(out[:, 4]), out[:, 4])

    # Lossless #313 invariant clamp
    out[:, 0] = torch.where((out[:, 0] == 2) & (~prev_up), torch.ones_like(out[:, 0]), out[:, 0])
    out[:, 3] = torch.where((out[:, 3] == 2) & (~prev_rt), torch.ones_like(out[:, 3]), out[:, 3])
    saw_rt_down = (out[:, 3] == 2) | ((out[:, 3] == 1) & (~prev_rt))
    out[:, 2] = torch.where((out[:, 2] == 2) & (~prev_lt) & (~saw_rt_down), torch.ones_like(out[:, 2]), out[:, 2])

    for col in (5, 6):
        prev_c = held[:, col] != 0
        out[:, col] = torch.where((out[:, col] == 2) & (~prev_c), torch.ones_like(out[:, col]), out[:, col])
    return out


def apply_grounded_4w_gate(
    wk: torch.Tensor,
    grounded_4w: torch.Tensor,
    *,
    prev_held_7: torch.Tensor | None = None,
    b50_pre: torch.Tensor | None = None,
    exempt_mask: torch.Tensor | None = None,
    physics_state: torch.Tensor | None = None,
    boost_rem_ms: torch.Tensor | None = None,
    sboost_protect_nitro_ms: float = 0.0,
    sboost_dual_rlink_ms: float = 0.0,
    has_followup_nitro: torch.Tensor | None = None,
    one_drift: torch.Tensor | None = None,
    gauge_fraction: torch.Tensor | None = None,
) -> torch.Tensor:
    """Enforce 4-wheel grounded boost-start gate (100% isomorphic to ``v19_macro_step_inline`` & ``V22ToggleEnvAdapter``).

    Blocks SBoost (``wk0 == 2`` when ``b50 > 0``), Nitro start edges, and Exceed start edges whenever
    any wheel is airborne (``~grounded_4w``) and ``~exempt_mask``, plus optional active-nitro protection.
    """
    out = wk.clone()
    dev = out.device
    dt = out.dtype
    B = int(out.shape[0])

    g4 = grounded_4w.to(device=dev, dtype=torch.bool).reshape(B)
    air_gate = ~g4
    if exempt_mask is not None:
        air_gate = air_gate & (~exempt_mask.to(device=dev, dtype=torch.bool).reshape(B))

    held_bs = (
        (prev_held_7[:, 5].to(device=dev) != 0)
        if prev_held_7 is not None
        else torch.zeros((B,), dtype=torch.bool, device=dev)
    )
    held_ex = (
        (prev_held_7[:, 6].to(device=dev) != 0)
        if prev_held_7 is not None
        else torch.zeros((B,), dtype=torch.bool, device=dev)
    )

    if b50_pre is not None:
        has_b50 = b50_pre.to(device=dev, dtype=torch.float32).reshape(B) > 0.0
        block_up2 = air_gate & (out[:, 0] == 2) & has_b50
    else:
        block_up2 = air_gate & (out[:, 0] == 2)

    prot_ms = float(sboost_protect_nitro_ms)
    dual_rlink_ms = float(sboost_dual_rlink_ms)
    if (prot_ms > 0.0 or dual_rlink_ms > 0.0) and physics_state is not None and boost_rem_ms is not None:
        ps = physics_state.to(device=dev, dtype=torch.float32).reshape(B)
        rem = boost_rem_ms.to(device=dev, dtype=torch.float32).reshape(B)
        prot_single = (((ps == 3.0) | (ps == 4.0)) & (rem > prot_ms)) if prot_ms > 0.0 else torch.zeros((B,), dtype=torch.bool, device=dev)
        has_inv = (
            has_followup_nitro.to(device=dev, dtype=torch.bool).reshape(B)
            if has_followup_nitro is not None
            else torch.zeros((B,), dtype=torch.bool, device=dev)
        )
        drift_active = (
            one_drift.to(device=dev, dtype=torch.bool).reshape(B)
            if one_drift is not None
            else torch.zeros((B,), dtype=torch.bool, device=dev)
        )
        gauge_frac = (
            gauge_fraction.to(device=dev, dtype=torch.float32).reshape(B)
            if gauge_fraction is not None
            else torch.zeros((B,), dtype=torch.float32, device=dev)
        )
        prot_dual = dual_nitro_sboost_protected(
            ps,
            rem,
            drift_active,
            has_inv,
            gauge_frac,
            sboost_protect_nitro_ms=prot_ms,
            sboost_dual_rlink_ms=dual_rlink_ms,
        )
        in_nitro = prot_single | prot_dual
        if exempt_mask is not None:
            in_nitro = in_nitro & (~exempt_mask.to(device=dev, dtype=torch.bool).reshape(B))
        block_up2 = block_up2 | (in_nitro & (out[:, 0] == 2))

    out[:, 0] = torch.where(block_up2, torch.ones_like(out[:, 0]), out[:, 0])

    air_nit = air_gate & ((out[:, 5] == 2) | (out[:, 5] == 3) | ((out[:, 5] == 1) & (~held_bs)))
    out[:, 5] = torch.where(air_nit, held_bs.to(dt), out[:, 5])

    air_ex = air_gate & ((out[:, 6] == 2) | (out[:, 6] == 3) | ((out[:, 6] == 1) & (~held_ex)))
    out[:, 6] = torch.where(air_ex, held_ex.to(dt), out[:, 6])
    return out


def compute_airborne_boost_starts_np(
    wk: np.ndarray,
    grounded_4w: np.ndarray,
    b50_pre: np.ndarray | None = None,
    init_held: np.ndarray | None = None,
) -> int:
    """Count exact four-wheel grounded boost-start violations (``airborne_starts``) on ``(T, 7)`` 8ms ``want_keys``."""
    wk_a = np.asarray(wk, dtype=np.int32)
    if wk_a.ndim != 2 or wk_a.shape[0] == 0 or wk_a.shape[1] < 7:
        return 0
    T = int(wk_a.shape[0])
    g4 = np.asarray(grounded_4w, dtype=np.bool_).reshape(-1)
    if g4.shape[0] < T:
        pad = np.ones(T, dtype=np.bool_)
        pad[: g4.shape[0]] = g4
        g4 = pad
    else:
        g4 = g4[:T]

    airborne = ~g4
    if not bool(np.any(airborne)):
        return 0

    if b50_pre is not None:
        b50_raw = np.asarray(b50_pre, dtype=np.float32).reshape(-1)
        if b50_raw.shape[0] < T:
            b50 = np.zeros(T, dtype=np.float32)
            b50[: b50_raw.shape[0]] = b50_raw
        else:
            b50 = b50_raw[:T]
        sboost_start = (wk_a[:, 0] == 2) & (b50 > 0.0)
    else:
        sboost_start = wk_a[:, 0] == 2

    initial = np.zeros(7, dtype=np.int32) if init_held is None else np.asarray(init_held, dtype=np.int32).reshape(7)
    prev_n = np.concatenate(([initial[5]], wk_a[:-1, 5]))
    prev_e = np.concatenate(([initial[6]], wk_a[:-1, 6]))
    nitro_start = (wk_a[:, 5] == 2) | (wk_a[:, 5] == 3) | ((wk_a[:, 5] != 0) & (prev_n == 0))
    exceed_start = (wk_a[:, 6] == 2) | (wk_a[:, 6] == 3) | ((wk_a[:, 6] != 0) & (prev_e == 0))
    return int(np.sum(airborne & (sboost_start | nitro_start | exceed_start)))


def compute_airborne_boost_starts_torch(
    wk_seq: torch.Tensor,
    grounded_4w_seq: torch.Tensor,
    b50_pre_seq: torch.Tensor | None = None,
) -> torch.Tensor:
    """Vectorized device-side ``airborne_starts`` counter over ``(K, B, 7)`` or ``(T, 7)`` tensors."""
    if wk_seq.ndim == 2:
        cnt = compute_airborne_boost_starts_torch(
            wk_seq.unsqueeze(1),
            grounded_4w_seq.unsqueeze(1),
            b50_pre_seq.unsqueeze(1) if b50_pre_seq is not None else None,
        )
        return cnt[0]
    K, B, _ = wk_seq.shape
    g4 = grounded_4w_seq[:K, :B].to(dtype=torch.bool, device=wk_seq.device)
    airborne = ~g4
    if b50_pre_seq is not None:
        b50 = b50_pre_seq[:K, :B].to(dtype=torch.float32, device=wk_seq.device)
        sb = (wk_seq[:, :, 0] == 2) & (b50 > 0.0)
    else:
        sb = wk_seq[:, :, 0] == 2
    z_row = torch.zeros((1, B), dtype=wk_seq.dtype, device=wk_seq.device)
    prev_n = torch.cat([z_row, wk_seq[:-1, :, 5]], dim=0)
    prev_e = torch.cat([z_row, wk_seq[:-1, :, 6]], dim=0)
    nit = (wk_seq[:, :, 5] == 2) | (wk_seq[:, :, 5] == 3) | ((wk_seq[:, :, 5] != 0) & (prev_n == 0))
    exc = (wk_seq[:, :, 6] == 2) | (wk_seq[:, :, 6] == 3) | ((wk_seq[:, :, 6] != 0) & (prev_e == 0))
    return (airborne & (sb | nit | exc)).to(torch.int32).sum(dim=0)


def compute_body_yaw_rad(forward_xyz: torch.Tensor) -> torch.Tensor:
    """Compute true kart BODY yaw ``atan2(forward_x, forward_z)`` in radians (never velocity yaw)."""
    fx = forward_xyz[..., 0].to(torch.float32)
    fz = forward_xyz[..., 2].to(torch.float32)
    return torch.atan2(fx, fz)


def compute_velocity_yaw_rad(vel_xyz: torch.Tensor, fallback_forward_xyz: torch.Tensor | None = None) -> torch.Tensor:
    """Compute horizontal velocity yaw ``atan2(vel_x, vel_z)``, falling back to body yaw near rest."""
    vx = vel_xyz[..., 0].to(torch.float32)
    vz = vel_xyz[..., 2].to(torch.float32)
    vh = torch.hypot(vx, vz)
    vyaw = torch.atan2(vx, vz)
    if fallback_forward_xyz is not None:
        byaw = compute_body_yaw_rad(fallback_forward_xyz)
        return torch.where(vh > 1.0, vyaw, byaw)
    return vyaw


# ---------------------------------------------------------------------------
# SnapshotPool (Unified VRAM / CPU State Bank: Save / Restore / Gather / Scatter)
# ---------------------------------------------------------------------------
class SnapshotPool:
    """Unified state snapshot bank supporting ``save``, ``restore``, ``gather``, and ``scatter``.

    Automatically dispatches across:
      1. ``CudaSearchOrchestrator`` C++/CUDA ``SnapshotBank`` when available,
      2. ``GpuVecEnv`` Triton ``FlatSnapshotTable`` (``alloc_snapshot_bank`` / ``capture_into_bank`` / ``restore_from_bank``),
      3. Pure-PyTorch tensor bank fallback for CPU testing and mock environments.
    """

    def __init__(
        self,
        vec_env: Any,
        *,
        capacity: int = 0,
        orchestrator: Any = None,
        native_engine: Any = None,
    ) -> None:
        self.vec_env = vec_env
        self.orchestrator = orchestrator
        self.native_engine = native_engine if native_engine is not None else getattr(vec_env, "_cuda_native_engine", None)
        self.device = torch.device(getattr(vec_env, "device", "cpu"))
        self.envs = int(getattr(vec_env, "envs", 1))
        self.capacity = 0
        self.bank: torch.Tensor | None = None
        self._cpu_rows: list[dict[str, torch.Tensor] | None] = []
        self._dynamic_live = self._discover_dynamic_state_tensors()
        self._dynamic_snapshots: dict[str, torch.Tensor] = {}
        if int(capacity) > 0:
            self.allocate(int(capacity))

    def _discover_dynamic_state_tensors(self) -> dict[str, torch.Tensor]:
        """Find per-environment mutable obstacle and rail tensors for exact snapshots."""
        found: dict[str, torch.Tensor] = {}
        owners = (self.native_engine, self.vec_env)
        for owner_idx, owner in enumerate(owners):
            if owner is None:
                continue
            dynamic_fn = getattr(owner, "dynamic_state_tensors", None)
            if callable(dynamic_fn):
                try:
                    dynamic = dynamic_fn()
                except Exception as exc:  # noqa: BLE001
                    warnings.warn(f"Could not enumerate native dynamic state tensors: {exc}", RuntimeWarning)
                    dynamic = {}
                if isinstance(dynamic, Mapping):
                    for name, tensor in dynamic.items():
                        if isinstance(tensor, torch.Tensor) and tensor.ndim > 0 and tensor.shape[0] == self.envs:
                            found[f"dynamic:{name}"] = tensor

            bindings = getattr(owner, "_obstacle_env_bindings", None)
            if isinstance(bindings, Mapping):
                for name, tensor in bindings.items():
                    if isinstance(tensor, torch.Tensor) and tensor.ndim > 0 and tensor.shape[0] == self.envs:
                        found[f"bindings:{name}"] = tensor

            try:
                attributes = vars(owner)
            except TypeError:
                attributes = {}
            for name, tensor in attributes.items():
                low = str(name).lower()
                if not (low.startswith("obs_") or low.startswith("rail_")):
                    continue
                if isinstance(tensor, torch.Tensor) and tensor.ndim > 0 and tensor.shape[0] == self.envs:
                    found[f"attribute:{owner_idx}:{name}"] = tensor
        # Keep one snapshot path when multiple public views reference the same live tensor.
        unique: dict[str, torch.Tensor] = {}
        seen_ids: set[int] = set()
        for name, tensor in found.items():
            if id(tensor) not in seen_ids:
                unique[name] = tensor
                seen_ids.add(id(tensor))
        return unique

    @property
    def uses_flat_bank(self) -> bool:
        return hasattr(self.vec_env, "alloc_snapshot_bank") and hasattr(self.vec_env, "capture_into_bank")

    def allocate(self, capacity: int) -> None:
        """Allocate or resize snapshot bank to hold ``capacity`` state rows."""
        cap = max(1, int(capacity))
        old_dynamic = self._dynamic_snapshots
        self.capacity = cap
        if self.orchestrator is not None and hasattr(self.orchestrator, "alloc_snapshot_bank"):
            self.bank = self.orchestrator.alloc_snapshot_bank(cap)
        elif self.uses_flat_bank:
            self.bank = self.vec_env.alloc_snapshot_bank(cap)
        else:
            self.bank = None
            self._cpu_rows = [None for _ in range(cap)]
        new_dynamic: dict[str, torch.Tensor] = {}
        for name, live in self._dynamic_live.items():
            snap = torch.empty((cap, *live.shape[1:]), dtype=live.dtype, device=live.device)
            old = old_dynamic.get(name)
            if old is not None:
                keep = min(int(old.shape[0]), cap)
                snap[:keep].copy_(old[:keep])
            new_dynamic[name] = snap
        self._dynamic_snapshots = new_dynamic

    def _capture_dynamic(self, env_indices: torch.Tensor, slots: torch.Tensor) -> None:
        for name, live in self._dynamic_live.items():
            snapshot = self._dynamic_snapshots[name]
            env_idx = env_indices.to(device=live.device)
            slot_idx = slots.to(device=snapshot.device)
            snapshot.index_copy_(0, slot_idx, live.index_select(0, env_idx))

    def _restore_dynamic(self, slots: torch.Tensor, env_indices: torch.Tensor) -> None:
        for name, live in self._dynamic_live.items():
            snapshot = self._dynamic_snapshots[name]
            slot_idx = slots.to(device=snapshot.device)
            env_idx = env_indices.to(device=live.device)
            live.index_copy_(0, env_idx, snapshot.index_select(0, slot_idx))

    def _ensure_capacity(self, min_slot: int) -> None:
        if min_slot >= self.capacity:
            new_cap = max(min_slot + 1, max(8, self.capacity * 2))
            old_bank = self.bank
            old_rows = list(self._cpu_rows)
            self.allocate(new_cap)
            if old_bank is not None and self.bank is not None:
                n_old = int(old_bank.shape[0])
                self.bank[:n_old].copy_(old_bank)
            elif old_rows:
                self._cpu_rows[: len(old_rows)] = old_rows

    def _validate_indices(self, values: Sequence[int] | torch.Tensor, *, upper: int, name: str) -> torch.Tensor:
        """Normalize indices and reject invalid values before backend dispatch."""
        if isinstance(values, torch.Tensor):
            raw = values.reshape(-1)
            if raw.is_floating_point() and (not bool(torch.isfinite(raw).all().item()) or not bool(torch.equal(raw, raw.trunc()))):
                raise IndexError(f"{name} must contain integer indices")
            idx = raw.to(device=self.device, dtype=torch.long)
        else:
            vals = list(values)
            if any(not isinstance(v, (int, np.integer)) or isinstance(v, (bool, np.bool_)) for v in vals):
                raise IndexError(f"{name} must contain integer indices")
            idx = torch.tensor(vals, dtype=torch.long, device=self.device)
        if idx.numel() and bool(((idx < 0) | (idx >= int(upper))).any().item()):
            raise IndexError(f"{name} indices must satisfy 0 <= index < {int(upper)}")
        return idx

    def _extract_env_row_cpu(self, env_idx: int) -> dict[str, torch.Tensor]:
        if hasattr(self.vec_env, "_cpu_extract_row"):
            return self.vec_env._cpu_extract_row(int(env_idx))
        snap = self.vec_env.capture_snapshot([int(env_idx)])
        return {"snap": snap}

    def _inject_env_row_cpu(self, row: dict[str, torch.Tensor], dst_idx: int) -> None:
        if hasattr(self.vec_env, "_cpu_inject_row"):
            self.vec_env._cpu_inject_row(row, int(dst_idx))
            return
        self.vec_env.restore_snapshot(
            row["snap"],
            src_indices=torch.tensor([0], dtype=torch.long, device=self.device),
            dst_indices=torch.tensor([int(dst_idx)], dtype=torch.long, device=self.device),
        )

    def save(self, slot: int, env_idx: int = 0) -> None:
        """Save single environment ``env_idx`` into bank ``slot``."""
        self.gather([env_idx], [slot])

    def restore(self, slot: int, dst_indices: Sequence[int] | torch.Tensor | None = None) -> None:
        """Broadcast bank ``slot`` into ``dst_indices`` (or all ``0..envs-1`` when ``None``)."""
        if dst_indices is None:
            dst = torch.arange(self.envs, dtype=torch.long, device=self.device)
        elif isinstance(dst_indices, torch.Tensor):
            dst = dst_indices.to(device=self.device, dtype=torch.long).reshape(-1)
        else:
            dst = torch.tensor(list(dst_indices), dtype=torch.long, device=self.device)
        slot_idx = self._validate_indices([slot], upper=self.capacity, name="slot_idx")
        dst = self._validate_indices(dst, upper=self.envs, name="env_idx")
        src = slot_idx.expand(int(dst.shape[0]))
        self.scatter(src, dst)

    def gather(
        self,
        env_indices: Sequence[int] | torch.Tensor,
        dst_slots: Sequence[int] | torch.Tensor | None = None,
    ) -> None:
        """Gather selected live environment slots into ``dst_slots`` of the snapshot bank."""
        e_idx = self._validate_indices(env_indices, upper=self.envs, name="env_idx")
        n = int(e_idx.shape[0])
        if n == 0:
            return
        if dst_slots is None:
            b_idx = torch.arange(n, dtype=torch.long, device=self.device)
        elif isinstance(dst_slots, torch.Tensor):
            b_idx = dst_slots.to(device=self.device, dtype=torch.long).reshape(-1)
        else:
            b_idx = torch.tensor(list(dst_slots), dtype=torch.long, device=self.device)
        b_idx = self._validate_indices(b_idx, upper=self.capacity, name="slot_idx")
        if int(b_idx.shape[0]) != n:
            raise ValueError(f"gather dst_slots length {int(b_idx.shape[0])} != env_indices length {n}")

        if self.orchestrator is not None and hasattr(self.orchestrator, "capture_into_bank") and self.bank is not None:
            self.orchestrator.capture_into_bank(self.bank, env_indices=e_idx, bank_indices=b_idx)
        elif self.uses_flat_bank and self.bank is not None:
            self.vec_env.capture_into_bank(self.bank, env_indices=e_idx, bank_indices=b_idx)
        else:
            for ei, bi in zip(e_idx.cpu().tolist(), b_idx.cpu().tolist()):
                self._cpu_rows[int(bi)] = self._extract_env_row_cpu(int(ei))
        self._capture_dynamic(e_idx, b_idx)

    def scatter(
        self,
        src_slots: Sequence[int] | torch.Tensor,
        dst_indices: Sequence[int] | torch.Tensor | None = None,
    ) -> None:
        """Scatter arbitrary bank ``src_slots`` into ``dst_indices`` (or ``0..len(src_slots)-1``)."""
        s_idx = self._validate_indices(src_slots, upper=self.capacity, name="slot_idx")
        n = int(s_idx.shape[0])
        if n == 0:
            return
        if dst_indices is None:
            if n == 1 and self.envs > 1:
                d_idx = torch.arange(self.envs, dtype=torch.long, device=self.device)
                s_idx = s_idx.expand(self.envs)
            else:
                d_idx = torch.arange(n, dtype=torch.long, device=self.device)
        else:
            d_idx = self._validate_indices(dst_indices, upper=self.envs, name="env_idx")
        d_idx = self._validate_indices(d_idx, upper=self.envs, name="env_idx")
        if int(s_idx.shape[0]) == 1 and int(d_idx.shape[0]) > 1:
            s_idx = s_idx.expand(int(d_idx.shape[0]))
        if int(s_idx.shape[0]) != int(d_idx.shape[0]):
            raise ValueError(f"scatter src_slots length {int(s_idx.shape[0])} != dst_indices length {int(d_idx.shape[0])}")

        if self.orchestrator is not None and hasattr(self.orchestrator, "restore_snapshot") and self.bank is not None:
            self.orchestrator.restore_snapshot(self.bank, src_indices=s_idx, dst_indices=d_idx)
        elif self.uses_flat_bank and self.bank is not None:
            self.vec_env.restore_from_bank(self.bank, src_indices=s_idx, dst_indices=d_idx)
        else:
            for si, di in zip(s_idx.cpu().tolist(), d_idx.cpu().tolist()):
                row = self._cpu_rows[int(si)]
                if row is None:
                    raise RuntimeError(f"SnapshotPool slot {si} has not been populated")
                self._inject_env_row_cpu(row, int(di))
        self._restore_dynamic(s_idx, d_idx)

    def capture_dict(self, indices: Sequence[int] | torch.Tensor | None = None) -> dict[str, Any]:
        """Capture standalone dictionary snapshot compatible with ``GpuVecEnv.capture_snapshot``."""
        return self.vec_env.capture_snapshot(indices)

    def restore_dict(
        self,
        snap: Mapping[str, Any],
        *,
        src_indices: Sequence[int] | torch.Tensor | None = None,
        dst_indices: Sequence[int] | torch.Tensor | None = None,
    ) -> None:
        """Restore standalone dictionary snapshot compatible with ``GpuVecEnv.restore_snapshot``."""
        self.vec_env.restore_snapshot(dict(snap), src_indices=src_indices, dst_indices=dst_indices)


def _compute_subtick_eff_ms_f32(
    final_race_ms: int | float,
    *,
    cur_prog_m: float,
    prev_prog_m: float,
    finish_line_prog_m: float,
    tick_ms: int | float,
) -> float:
    """Compute exact IEEE-754 float32 sub-tick finish time matching ``search_orchestrator.cuh``."""
    fin_p = np.float32(finish_line_prog_m)
    rms_f = np.float32(final_race_ms)
    if not (fin_p > np.float32(0.0)):
        return float(rms_f)
    cur_p = np.float32(cur_prog_m)
    prev_p = np.float32(prev_prog_m)
    dt_f = np.float32(tick_ms)
    dp = np.float32(max(np.float32(1e-6), np.float32(cur_p - prev_p)))
    over = np.float32(max(np.float32(0.0), np.float32(cur_p - fin_p)))
    frac = np.float32(min(np.float32(1.0), np.float32(over / dp)))
    return float(np.float32(rms_f - np.float32(dt_f * frac)))


# ---------------------------------------------------------------------------
# Unified Rollout & Trajectory Telemetry Dataclasses
# ---------------------------------------------------------------------------
@dataclass
class RolloutTelemetry:
    """Fused batch rollout telemetry across ``B`` parallel environments."""

    finished: torch.Tensor          # [B] bool
    finish_tick: torch.Tensor       # [B] int32 (-1 if unfinished)
    race_ms: torch.Tensor           # [B] int32
    effective_ms: torch.Tensor      # [B] float32
    prog_m: torch.Tensor            # [B] float32
    speed_kmh: torch.Tensor         # [B] float32
    body_yaw_rad: torch.Tensor      # [B] float32 (atan2(forward_x, forward_z))
    vel_yaw_rad: torch.Tensor       # [B] float32 (atan2(vel_x, vel_z))
    slip_rad: torch.Tensor          # [B] float32
    grounded_4w: torch.Tensor       # [B] bool
    wall_ticks: torch.Tensor        # [B] int32
    heavy_slams: torch.Tensor       # [B] int32
    max_wall_drop_kmh: torch.Tensor # [B] float32
    rescues: torch.Tensor           # [B] int32
    airborne_starts: torch.Tensor   # [B] int32
    ps2_ticks: torch.Tensor         # [B] int32
    rdown_ticks: torch.Tensor       # [B] int32
    nitro_count: torch.Tensor | None = None
    drift_gauge: torch.Tensor | None = None
    recorded_wk: torch.Tensor | None = None  # [K, B, 7] uint8 when requested


@dataclass
class TrajectoryProfile:
    """Complete single-trajectory physics profile + strided checkpoint snapshot bank."""

    wk: np.ndarray                  # [T, 7] int32
    ticks: int
    tick_ms: int
    done: str                       # "finished" | "unfinished" | "failed"
    race_ms: int
    effective_ms: float
    prog_m: np.ndarray              # [T] float32
    pos_xyz: np.ndarray             # [T, 3] float32
    forward_xyz: np.ndarray         # [T, 3] float32
    right_xyz: np.ndarray           # [T, 3] float32
    vel_xyz: np.ndarray             # [T, 3] float32
    speed_kmh: np.ndarray           # [T] float32
    body_yaw_rad: np.ndarray        # [T] float32
    slip_rad: np.ndarray            # [T] float32
    grounded_4w: np.ndarray         # [T] bool
    physics_state: np.ndarray       # [T] int32
    boost_rem_ms: np.ndarray        # [T] float32
    b44: np.ndarray                 # [T] float32
    b50_pre: np.ndarray             # [T] float32
    dual_state: np.ndarray          # [T] int32
    drift_gauge: np.ndarray         # [T] float32
    nitro_count: np.ndarray         # [T] int32
    exceed_gauge: np.ndarray        # [T] float32
    wall_hit_t: np.ndarray          # [T] bool
    wall_ticks: int
    heavy_slams: int
    max_wall_drop: float
    min_spd_after_launch: float
    rescues: int
    airborne_starts: int
    ps2_ticks: int
    dual_ticks: int
    rdown_ticks: int
    snaps_bank: Any = None
    snap_tick_to_row: dict[int, int] = field(default_factory=dict)
    omega_y: np.ndarray | None = None

    def as_legacy_dict(self) -> dict[str, Any]:
        """Compatibility dict view for callers expecting legacy profile keys."""
        return {
            "wk": self.wk,
            "ticks": int(self.ticks),
            "tick_ms": int(self.tick_ms),
            "done": self.done,
            "race_ms": int(self.race_ms),
            "effective_ms": float(self.effective_ms),
            "prog_m": self.prog_m,
            "pos_xyz": self.pos_xyz,
            "speed_kmh": self.speed_kmh,
            "body_yaw_rad": self.body_yaw_rad,
            "slip_rad": self.slip_rad,
            "omega_y": self.omega_y,
            "grounded_4w": self.grounded_4w,
            "physics_state": self.physics_state,
            "boost_rem_ms": self.boost_rem_ms,
            "b44": self.b44,
            "b50_pre": self.b50_pre,
            "dual_state": self.dual_state,
            "drift_gauge": self.drift_gauge,
            "nitro_count": self.nitro_count,
            "exceed_gauge": self.exceed_gauge,
            "wall_ticks": int(self.wall_ticks),
            "heavy_slams": int(self.heavy_slams),
            "max_wall_drop": float(self.max_wall_drop),
            "min_spd_after_launch": float(self.min_spd_after_launch),
            "brake_ticks": int(np.sum(self.wk[:, 1] != 0)),
            "coast_ticks": int(np.sum(self.wk[:, 0] == 0)),
            "rescues": int(self.rescues),
            "airborne_starts": int(self.airborne_starts),
            "ps2_ticks": int(self.ps2_ticks),
            "dual_ticks": int(self.dual_ticks),
            "rdown_ticks": int(self.rdown_ticks),
            "snaps_bank": self.snaps_bank,
            "snap_tick_to_row": self.snap_tick_to_row,
        }


# ---------------------------------------------------------------------------
# Triple Admission Gate & Official Node.js 0-ULP Verification Bridge
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TripleAdmissionResult:
    """Result of the STRICT Scheme-A Triple Admission Gate."""

    passed: bool
    stage: str
    scheme_a_clean: bool
    airborne_starts: int
    wall_ticks: int
    rescues: int
    heavy_slams: int
    fingering_ok: bool
    js_zero_ulp: bool
    race_ms: int
    ticks: int
    js_summary: dict[str, Any] = field(default_factory=dict)
    reason: str = ""


def verify_triple_admission_gate(
    fingering_json: str | Path,
    *,
    track: str | None = None,
    webclone: Path | None = None,
    airborne_starts: int | None = None,
    wall_ticks: int = 0,
    max_wall_ticks: int = 24,
    max_wall_drop_kmh: float = 5.0,
    rescues: int = 0,
    heavy_slams: int = 0,
    max_heavy_slams: int = 0,
    expect_finish: bool = True,
    run_js: bool = True,
    py_bin: str = sys.executable,
    node_bin: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> TripleAdmissionResult:
    """Run the full STRICT Scheme-A Triple Admission Gate on an 8ms fingering JSON:

      1. STRICT Scheme-A path & metadata purity check,
      2. Physical safety audit: airborne/rescue/slam-free, with bounded wall ticks and speed loss,
      3. ``rl/fingering.py check`` structural & edge-order validation,
      4. Official Node.js ``KartEnv(dualBoost='keys')`` ``0-ULP`` replay parity.
    """
    root = ensure_webclone_sys_path(webclone)
    p = Path(fingering_json).expanduser()
    if not p.is_absolute() and not p.is_file():
        for base in (root, root.parent, root.parent.parent):
            cand = base / p
            if cand.is_file():
                p = cand
                break
    if not is_scheme_a_clean(p):
        return TripleAdmissionResult(
            passed=False,
            stage="scheme_a",
            scheme_a_clean=False,
            airborne_starts=-1,
            wall_ticks=int(wall_ticks),
            rescues=int(rescues),
            heavy_slams=int(heavy_slams),
            fingering_ok=False,
            js_zero_ulp=False,
            race_ms=0,
            ticks=0,
            reason=f"STRICT Scheme-A path violation: {p}",
        )
    if not p.is_file():
        return TripleAdmissionResult(
            passed=False,
            stage="file_missing",
            scheme_a_clean=True,
            airborne_starts=-1,
            wall_ticks=int(wall_ticks),
            rescues=int(rescues),
            heavy_slams=int(heavy_slams),
            fingering_ok=False,
            js_zero_ulp=False,
            race_ms=0,
            ticks=0,
            reason=f"Trajectory file not found: {p}",
        )
    # The official checker runs from the RL directory; pass it a stable path
    # so CLI callers may supply a Scheme-A-clean path relative to the repo root.
    p = p.resolve()

    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        assert_scheme_a_json_doc(doc, source_path=p)
    except Exception as exc:  # noqa: BLE001
        return TripleAdmissionResult(
            passed=False,
            stage="scheme_a_or_json",
            scheme_a_clean=False,
            airborne_starts=-1,
            wall_ticks=int(wall_ticks),
            rescues=int(rescues),
            heavy_slams=int(heavy_slams),
            fingering_ok=False,
            js_zero_ulp=False,
            race_ms=0,
            ticks=0,
            reason=str(exc),
        )

    race_blk = doc.get("race") if isinstance(doc.get("race"), Mapping) else {}
    audit_blk = doc.get("v22_audit") if isinstance(doc.get("v22_audit"), Mapping) else {}
    ticks_list = doc.get("ticks") if isinstance(doc.get("ticks"), list) else []
    eff_track = str(track or race_blk.get("trackId") or "").strip()
    eff_ticks = len(ticks_list)
    eff_race_ms = int(race_blk.get("raceMs") or (eff_ticks * 8))

    eff_air = (
        int(airborne_starts)
        if airborne_starts is not None
        else int(audit_blk.get("airborne_starts", 0))
    )
    eff_wall = max(int(wall_ticks), int(audit_blk.get("wall_ticks", 0)))
    eff_rescues = max(int(rescues), int(audit_blk.get("rescues", 0)))
    eff_slams = max(int(heavy_slams), int(audit_blk.get("heavy_slams", 0)))
    eff_wall_drop = max(float(audit_blk.get("max_wall_drop_kmh", audit_blk.get("max_wall_drop", 0.0))), 0.0)

    if eff_air != 0:
        return TripleAdmissionResult(
            passed=False,
            stage="airborne_gate",
            scheme_a_clean=True,
            airborne_starts=eff_air,
            wall_ticks=eff_wall,
            rescues=eff_rescues,
            heavy_slams=eff_slams,
            fingering_ok=False,
            js_zero_ulp=False,
            race_ms=eff_race_ms,
            ticks=eff_ticks,
            reason=f"airborne_starts={eff_air} != 0",
        )
    if eff_wall > int(max_wall_ticks):
        return TripleAdmissionResult(
            passed=False,
            stage="wall_gate",
            scheme_a_clean=True,
            airborne_starts=eff_air,
            wall_ticks=eff_wall,
            rescues=eff_rescues,
            heavy_slams=eff_slams,
            fingering_ok=False,
            js_zero_ulp=False,
            race_ms=eff_race_ms,
            ticks=eff_ticks,
            reason=f"wall_ticks={eff_wall} > max_wall_ticks={max_wall_ticks}",
        )
    if eff_wall_drop > float(max_wall_drop_kmh):
        return TripleAdmissionResult(
            passed=False, stage="wall_drop_gate", scheme_a_clean=True,
            airborne_starts=eff_air, wall_ticks=eff_wall, rescues=eff_rescues,
            heavy_slams=eff_slams, fingering_ok=False, js_zero_ulp=False,
            race_ms=eff_race_ms, ticks=eff_ticks,
            reason=f"max_wall_drop_kmh={eff_wall_drop} > threshold={max_wall_drop_kmh}",
        )
    if eff_rescues != 0:
        return TripleAdmissionResult(
            passed=False,
            stage="rescue_gate",
            scheme_a_clean=True,
            airborne_starts=eff_air,
            wall_ticks=eff_wall,
            rescues=eff_rescues,
            heavy_slams=eff_slams,
            fingering_ok=False,
            js_zero_ulp=False,
            race_ms=eff_race_ms,
            ticks=eff_ticks,
            reason=f"rescues={eff_rescues} != 0",
        )
    if eff_slams != 0 or eff_slams > int(max_heavy_slams):
        return TripleAdmissionResult(
            passed=False,
            stage="heavy_slam_gate",
            scheme_a_clean=True,
            airborne_starts=eff_air,
            wall_ticks=eff_wall,
            rescues=eff_rescues,
            heavy_slams=eff_slams,
            fingering_ok=False,
            js_zero_ulp=False,
            race_ms=eff_race_ms,
            ticks=eff_ticks,
            reason=f"heavy_slams={eff_slams} must be 0 (max_heavy_slams={max_heavy_slams})",
        )

    if not run_js:
        import fingering as fingering_mod  # noqa: PLC0415

        problems = fingering_mod.standard_problems(doc)
        if problems:
            return TripleAdmissionResult(
                passed=False,
                stage="fingering_check",
                scheme_a_clean=True,
                airborne_starts=eff_air,
                wall_ticks=eff_wall,
                rescues=eff_rescues,
                heavy_slams=eff_slams,
                fingering_ok=False,
                js_zero_ulp=False,
                race_ms=eff_race_ms,
                ticks=eff_ticks,
                reason="; ".join(problems),
            )
        return TripleAdmissionResult(
            passed=True,
            stage="ok_no_js",
            scheme_a_clean=True,
            airborne_starts=eff_air,
            wall_ticks=eff_wall,
            rescues=eff_rescues,
            heavy_slams=eff_slams,
            fingering_ok=True,
            js_zero_ulp=False,
            race_ms=eff_race_ms,
            ticks=eff_ticks,
        )

    if not eff_track:
        return TripleAdmissionResult(
            passed=False,
            stage="missing_track",
            scheme_a_clean=True,
            airborne_starts=eff_air,
            wall_ticks=eff_wall,
            rescues=eff_rescues,
            heavy_slams=eff_slams,
            fingering_ok=False,
            js_zero_ulp=False,
            race_ms=eff_race_ms,
            ticks=eff_ticks,
            reason="Track identifier required for official JS 0-ULP verification.",
        )

    from .js_gate import run_official_js_zero_ulp_check as _default_js_check  # noqa: PLC0415

    js_check_fn = _default_js_check
    loaded_gate_mod = sys.modules.get("training_gate")
    if loaded_gate_mod is not None:
        patched_fn = getattr(loaded_gate_mod, "run_official_js_zero_ulp_check", None)
        if callable(patched_fn) and patched_fn is not _default_js_check:
            js_check_fn = patched_fn

    eff_node = node_bin or shutil.which("node") or "node"
    js_res = js_check_fn(
        p,
        eff_track,
        webclone=root,
        py_bin=py_bin,
        node_bin=eff_node,
        expect_finish=bool(expect_finish),
        check_states="auto",
        runner=runner,
    )
    js_ok = bool(js_res.get("passed"))
    js_sum = dict(js_res.get("js_summary") or {})
    return TripleAdmissionResult(
        passed=js_ok,
        stage="ok" if js_ok else str(js_res.get("stage") or "js_failed"),
        scheme_a_clean=True,
        airborne_starts=eff_air,
        wall_ticks=eff_wall,
        rescues=eff_rescues,
        heavy_slams=eff_slams,
        fingering_ok=bool(js_res.get("stage") != "fingering_check"),
        js_zero_ulp=js_ok,
        race_ms=int(js_res.get("expected_ms") or eff_race_ms),
        ticks=int(js_res.get("ticks") or eff_ticks),
        js_summary=js_sum,
        reason="" if js_ok else str(js_res.get("error") or js_res.get("stage") or "JS parity check failed"),
    )


# ---------------------------------------------------------------------------
# Engine Configuration & Unified KartCudaEngine
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class EngineConfig:
    """Configuration for ``KartCudaEngine``."""

    envs: int = 1024
    backend: str = "cuda_native"      # "cuda_native" | "triton" | "cpu"
    device: str = "cuda"
    block_threads: int = 64
    auto_reset: bool = False
    want_keys_only: bool = True
    obs_v2: bool = True
    hist_frames: int = 4
    grounded_boost_guard: bool = True
    sboost_protect_nitro_ms: float = 250.0
    sboost_dual_rlink_ms: float = 0.0
    heavy_wall_slam_kmh: float = 25.0
    use_cpp_orchestrator: bool = True
    snapshot_capacity: int = 0
    seed: int = 1
    strict_native: bool = False


def _try_attach_cpp_orchestrator(
    vec_env: Any, native_engine: Any, device: torch.device
) -> tuple[Any | None, str | None]:
    """Discover and bind ``CudaSearchOrchestrator`` from ``bench.gpu.cuda_native.orchestrator`` when present."""
    mod = None
    import_errors: list[str] = []
    for mod_name in ("bench.gpu.cuda_native.orchestrator", "orchestrator"):
        try:
            mod = importlib.import_module(mod_name)
            break
        except Exception as exc:  # noqa: BLE001
            import_errors.append(f"{mod_name}: {type(exc).__name__}: {exc}")
            continue
    if mod is None:
        return None, "; ".join(import_errors) or "orchestrator module is unavailable"
    cls = getattr(mod, "CudaSearchOrchestrator", None)
    if cls is None:
        return None, f"{mod.__name__} does not expose CudaSearchOrchestrator"
    try:
        sig = inspect.signature(cls)
        params = sig.parameters
        kwargs: dict[str, Any] = {}
        candidates = {
            "vec_env": vec_env,
            "env": vec_env,
            "engine": native_engine if native_engine is not None else vec_env,
            "native_engine": native_engine,
            "ctx": getattr(native_engine, "ctx", None),
            "device": device,
            "envs": int(getattr(vec_env, "envs", 1)),
        }
        for k, v in candidates.items():
            if k in params and v is not None:
                kwargs[k] = v
        if kwargs:
            return cls(**kwargs), None
        return cls(vec_env), None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


class KartCudaEngine:
    """Single unified map-agnostic & kart-agnostic GPU CUDA simulation engine.

    Abstracts ``CudaNativeEngine`` + optional ``CudaSearchOrchestrator``, ``SnapshotPool`` in-VRAM
    gather/scatter, deterministic ``8ms`` / ``16ms`` batch stepping, ``#313 repeat_down`` latch,
    ``grounded_4w`` macro/boost gate, unified telemetry, and official JS ``0-ULP`` verification.
    """

    def __init__(
        self,
        resolved: ResolvedTrackKart,
        config: EngineConfig | None = None,
        *,
        vec_env: Any = None,
        webclone: str | Path | None = None,
        strict_native: bool | None = None,
    ) -> None:
        self.webclone = ensure_webclone_sys_path(Path(webclone) if webclone is not None else None)
        self.resolved = resolved
        self.config = config or EngineConfig()
        self.envs = max(1, int(self.config.envs))
        self.tick_ms = int(resolved.tick_ms)
        self.backend = str(self.config.backend).strip().lower()

        if vec_env is not None:
            self.vec_env = vec_env
            self.device = torch.device(getattr(vec_env, "device", "cpu"))
            self.envs = int(getattr(vec_env, "envs", self.envs))
            self.native_engine = getattr(vec_env, "_cuda_native_engine", None)
        else:
            self.device = torch.device("cpu" if self.backend == "cpu" else self.config.device)
            self.vec_env, self.native_engine = self._build_backend_env()

        self.orchestrator_attach_error: str | None = None
        strict_attach = self.config.strict_native if strict_native is None else bool(strict_native)
        if self.config.use_cpp_orchestrator:
            self.orchestrator, self.orchestrator_attach_error = _try_attach_cpp_orchestrator(
                self.vec_env, self.native_engine, self.device
            )
            if self.orchestrator_attach_error is not None:
                warnings.warn(
                    f"Native CUDA orchestrator attachment failed: {self.orchestrator_attach_error}",
                    RuntimeWarning,
                    stacklevel=2,
                )
                if strict_attach:
                    raise RuntimeError(
                        f"Native CUDA orchestrator attachment failed: {self.orchestrator_attach_error}"
                    )
        else:
            self.orchestrator = None
        self.snapshots = SnapshotPool(
            self.vec_env,
            capacity=int(self.config.snapshot_capacity),
            orchestrator=self.orchestrator,
            native_engine=self.native_engine,
        )
        self.obstacle_tensors: dict[str, torch.Tensor] = (
            self.resolved.obstacles.to_torch(self.device)
            if (self.resolved.obstacles is not None and not self.resolved.obstacles.is_empty and self.resolved.obstacles.arrays)
            else {}
        )

    @classmethod
    def from_track_kart(
        cls,
        track: str | Path | None = None,
        kart: int | str | None = None,
        *,
        seed_json: str | Path | None = None,
        laps: int | None = None,
        tick_ms: int | None = None,
        kart_build: str = "",
        config: EngineConfig | None = None,
        vec_env: Any = None,
        webclone: str | Path | None = None,
        **resolve_kwargs: Any,
    ) -> KartCudaEngine:
        """Construct ``KartCudaEngine`` generically for any track and kart (or seed JSON)."""
        cfg = config or EngineConfig()
        need_assets = (vec_env is None) and (str(cfg.backend).strip().lower() != "cpu")
        catalog = TrackKartCatalog(webclone)
        resolved = catalog.resolve(
            track=track,
            kart=kart,
            seed_json=seed_json,
            laps=laps,
            tick_ms=tick_ms,
            kart_build=kart_build,
            load_assets=need_assets,
            **resolve_kwargs,
        )
        return cls(resolved, cfg, vec_env=vec_env, webclone=webclone)

    def _build_backend_env(self) -> tuple[Any, Any]:
        if self.backend == "cpu":
            raise RuntimeError(
                "backend='cpu' requires passing a CPU mock/reference vec_env=... or running --dry-run."
            )
        if self.device.type != "cuda" or not torch.cuda.is_available():
            raise RuntimeError(
                f"KartCudaEngine backend={self.backend!r} requires an active CUDA GPU (CUDA_VISIBLE_DEVICES is empty or CUDA unavailable)."
            )

        assets = self.resolved.assets
        if assets is None:
            catalog = TrackKartCatalog(self.webclone)
            self.resolved = catalog.resolve(
                track=self.resolved.track.track_id,
                kart=self.resolved.kart.kart_id,
                laps=self.resolved.track.laps,
                tick_ms=self.resolved.tick_ms,
                physics_version=self.resolved.physics_version,
                kart_build=self.resolved.kart.kart_build,
                race_speed=self.resolved.race_speed,
                race_version=self.resolved.race_version,
                race_booster=self.resolved.race_booster,
                param=self.resolved.param,
                dual_boost_auto=self.resolved.dual_boost_auto,
                equal_branches=self.resolved.equal_branches,
                shortcut_walls=self.resolved.shortcut_walls,
                allow_route_surfaces=self.resolved.allow_route_surfaces,
                load_assets=True,
            )
            assets = self.resolved.assets

        from gpu_vec_env import GpuVecEnv  # noqa: PLC0415
        from rl_ref import RlOptions  # noqa: PLC0415

        opts = RlOptions(
            repeat=1,
            tick_ms=self.tick_ms,
            physics_version=self.resolved.physics_version,
            max_steps=max(16000, 300_000 // max(1, self.tick_ms)),
            official_prob=1.0,
            laps=int(self.resolved.track.laps),
            seed=int(self.config.seed),
            kart=int(self.resolved.kart.kart_id),
            kart_build=str(self.resolved.kart.kart_build),
            race_booster=bool(self.resolved.race_booster),
            race_speed=int(self.resolved.race_speed),
            race_version=str(self.resolved.race_version),
            finish_aware=True,
            finish_drift_guard=False,
            obs_v2=bool(self.config.obs_v2),
            hist_frames=int(self.config.hist_frames),
        )
        obstacle_tensors = (
            self.resolved.obstacles.to_torch(self.device)
            if self.resolved.obstacles is not None and not self.resolved.obstacles.is_empty and self.resolved.obstacles.arrays
            else {}
        )
        obstacle_bundle = self.resolved.obstacles
        env = GpuVecEnv.from_assets(
            assets,
            options=opts,
            envs=self.envs,
            device=str(self.device),
            auto_reset=bool(self.config.auto_reset),
            dual_boost_auto=bool(self.resolved.dual_boost_auto),
            want_keys_only=bool(self.config.want_keys_only),
            obs_v2=bool(self.config.obs_v2),
            hist_frames=int(self.config.hist_frames),
            obstacles_bundle=obstacle_bundle,
            rail_bundle=(obstacle_bundle if obstacle_bundle is not None and obstacle_bundle.has_rails else None),
            obstacle_tensors=obstacle_tensors,
            rail_tensors={
                name: tensor for name, tensor in obstacle_tensors.items()
                if "rail" in name.lower()
            },
        )
        env.reset(force_official=True)
        native_eng = None
        if self.backend == "cuda_native":
            from bench.gpu.cuda_native import attach_cuda_native  # noqa: PLC0415

            native_eng = attach_cuda_native(env, block_threads=int(self.config.block_threads))
        return env, native_eng

    @property
    def finish_line_prog_m(self) -> float:
        env = self.vec_env
        laps = float(getattr(env, "env_laps", self.resolved.track.laps) or self.resolved.track.laps)
        total_route_m = float(getattr(env, "total_route_m", 0.0) or 0.0)
        if total_route_m > 1.0:
            return total_route_m
        # route_dist is accumulated from GpuTrackMeta's calibrated route metric.
        # TrackMeta.lap_length is the legacy geometry perimeter and may differ
        # materially on branch-heavy courses (for example mine_R05).
        gpu_meta = getattr(env, "gpu_meta", None)
        if gpu_meta is not None:
            for attr in ("lap_distance", "lap_length", "route_len"):
                value = float(getattr(gpu_meta, attr, 0.0) or 0.0)
                if value > 1.0:
                    return value * laps
        lap_len = float(getattr(env, "lap_length", 0.0) or 0.0)
        if lap_len > 0.0:
            return lap_len * laps
        if self.resolved.track_meta is not None:
            return float(self.resolved.track_meta.lap_length) * float(self.resolved.track.laps)
        return 0.0

    def reset(self, *, force_official: bool = True) -> Any:
        """Reset all parallel environments to canonical starting grid state."""
        try:
            return self.vec_env.reset(force_official=force_official)
        except TypeError:
            return self.vec_env.reset()

    def read_grounded_4w(self) -> torch.Tensor:
        """Return ``[B]`` bool tensor indicating whether all 4 wheels are currently grounded."""
        ld = getattr(self.vec_env, "live_device", None)
        s = getattr(ld, "s", None)
        hit = s.get("hit") if isinstance(s, Mapping) else None
        if isinstance(hit, torch.Tensor) and hit.ndim == 2 and hit.shape[0] >= self.envs and hit.shape[1] >= 4:
            return (hit[: self.envs, :4] > 0.5).all(dim=1)
        return torch.ones((self.envs,), dtype=torch.bool, device=self.device)

    def read_drifting_mask(self) -> torch.Tensor:
        """Return ``[B]`` bool tensor indicating active physical drift or ``one_drift``."""
        ld = getattr(self.vec_env, "live_device", None)
        n_pack = getattr(ld, "n_pack", None)
        f_pack = getattr(ld, "f_pack", None)
        if isinstance(n_pack, torch.Tensor) and isinstance(f_pack, torch.Tensor):
            return (f_pack[0, : self.envs] != 0.0) | (f_pack[2, : self.envs] != 0.0) | (n_pack[30, : self.envs] > 0.0)
        return torch.zeros((self.envs,), dtype=torch.bool, device=self.device)

    def prepare_guarded_want_keys(
        self,
        wk: torch.Tensor | np.ndarray,
        *,
        rdown_dir: torch.Tensor | None = None,
        sub_tick_index: int = 0,
        rdown_sustained_2x8ms: bool = False,
        exempt_mask: torch.Tensor | None = None,
        apply_guards: bool | None = None,
    ) -> torch.Tensor:
        """Stage ``(B, 7)`` ``want_keys`` applying ``#313`` anti-drift-break latch & 4-wheel grounded gate."""
        if isinstance(wk, torch.Tensor):
            wk_t = wk.to(device=self.device, dtype=torch.int32)
        else:
            wk_t = torch.as_tensor(wk, device=self.device, dtype=torch.int32)
        if tuple(wk_t.shape) != (self.envs, 7):
            raise ValueError(f"Expected want_keys shape ({self.envs}, 7), got {tuple(wk_t.shape)}")

        held = getattr(self.vec_env, "held_keys", None)
        if isinstance(held, torch.Tensor):
            wk_t = apply_repeat_down_latch(
                wk_t,
                held[: self.envs],
                self.read_drifting_mask(),
                rdown_dir=rdown_dir,
                sub_tick_index=sub_tick_index,
                rdown_sustained_2x8ms=rdown_sustained_2x8ms,
            )

        guard_on = self.config.grounded_boost_guard if apply_guards is None else bool(apply_guards)
        if guard_on:
            ld = getattr(self.vec_env, "live_device", None)
            n_pack = getattr(ld, "n_pack", None)
            b50 = n_pack[34, : self.envs] if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 36 else None
            ps = n_pack[35, : self.envs] if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 36 else None
            rem = n_pack[36, : self.envs] if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 36 else None
            has_inv: torch.Tensor | None = None
            one_drift: torch.Tensor | None = None
            gauge_fraction: torch.Tensor | None = None
            if (
                float(self.config.sboost_protect_nitro_ms) > 0.0
                or float(self.config.sboost_dual_rlink_ms) > 0.0
            ) and isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 3:
                gcap = max(1.0, float(getattr(self.vec_env, "drift_max_gauge", 4000.0)))
                gauge = n_pack[3, : self.envs] + n_pack[2, : self.envs]
                gauge_ready = gauge >= (0.95 * gcap)
                gauge_fraction = gauge / gcap
                nitro_t = getattr(self.vec_env, "nitro", None)
                has_inv = ((nitro_t[: self.envs] >= 1) | gauge_ready) if isinstance(nitro_t, torch.Tensor) else gauge_ready
                f_pack = getattr(ld, "f_pack", None)
                if isinstance(f_pack, torch.Tensor) and f_pack.ndim == 2 and f_pack.shape[0] > 2:
                    one_drift = f_pack[2, : self.envs] != 0.0
            wk_t = apply_grounded_4w_gate(
                wk_t,
                self.read_grounded_4w(),
                prev_held_7=held[: self.envs] if isinstance(held, torch.Tensor) else None,
                b50_pre=b50,
                exempt_mask=exempt_mask,
                physics_state=ps,
                boost_rem_ms=rem,
                sboost_protect_nitro_ms=float(self.config.sboost_protect_nitro_ms),
                sboost_dual_rlink_ms=float(self.config.sboost_dual_rlink_ms),
                has_followup_nitro=has_inv,
                one_drift=one_drift,
                gauge_fraction=gauge_fraction,
            )
        return wk_t

    def step_8ms(
        self,
        wk: torch.Tensor | np.ndarray,
        *,
        active_mask: torch.Tensor | np.ndarray | None = None,
        rdown_dir: torch.Tensor | None = None,
        apply_guards: bool = False,
        solver_fast: bool = True,
    ) -> tuple[torch.Tensor | None, torch.Tensor | None]:
        """Execute 1 deterministic ``8ms`` tick across ``B`` environments."""
        wk_t = self.prepare_guarded_want_keys(wk, rdown_dir=rdown_dir, sub_tick_index=0, apply_guards=apply_guards)
        if solver_fast and hasattr(self.vec_env, "step_v22_1x8ms"):
            return self.vec_env.step_v22_1x8ms(
                wk_t,
                active_mask=active_mask,
                heavy_wall_slam_kmh=float(self.config.heavy_wall_slam_kmh),
            )
        self.vec_env.step_want_keys(wk_t, solver_fast=bool(solver_fast), active_mask=active_mask)
        return None, None

    def step_16ms(
        self,
        wk0: torch.Tensor | np.ndarray,
        wk1: torch.Tensor | np.ndarray,
        *,
        active_mask: torch.Tensor | np.ndarray | None = None,
        rdown_dir: torch.Tensor | None = None,
        rdown_sustained_2x8ms: bool = False,
        apply_guards: bool = False,
        solver_fast: bool = True,
    ) -> tuple[torch.Tensor | None, torch.Tensor | None]:
        """Execute 1 deterministic ``16ms`` (``2x8ms``) fused step across ``B`` environments."""
        wk0_t = self.prepare_guarded_want_keys(
            wk0,
            rdown_dir=rdown_dir,
            sub_tick_index=0,
            rdown_sustained_2x8ms=rdown_sustained_2x8ms,
            apply_guards=apply_guards,
        )
        if solver_fast and hasattr(self.vec_env, "step_v22_2x8ms") and not apply_guards and rdown_dir is None:
            wk1_t = (
                wk1.to(device=self.device, dtype=wk0_t.dtype)
                if isinstance(wk1, torch.Tensor)
                else torch.as_tensor(wk1, device=self.device, dtype=wk0_t.dtype)
            )
            return self.vec_env.step_v22_2x8ms(
                wk0_t,
                wk1_t,
                active_mask=active_mask,
                heavy_wall_slam_kmh=float(self.config.heavy_wall_slam_kmh),
            )
        self.step_8ms(wk0_t, active_mask=active_mask, apply_guards=False, solver_fast=solver_fast)
        wk1_t = self.prepare_guarded_want_keys(
            wk1,
            rdown_dir=rdown_dir,
            sub_tick_index=1,
            rdown_sustained_2x8ms=rdown_sustained_2x8ms,
            apply_guards=apply_guards,
        )
        return self.step_8ms(wk1_t, active_mask=active_mask, apply_guards=False, solver_fast=solver_fast)

    def read_live_telemetry(
        self,
        *,
        accum: Mapping[str, torch.Tensor] | None = None,
        recorded_wk: torch.Tensor | None = None,
    ) -> RolloutTelemetry:
        """Read unified physical & rollout telemetry across all ``B`` environments."""
        B = self.envs
        dev = self.device
        ld = getattr(self.vec_env, "live_device", None)
        s = getattr(ld, "s", {}) if ld is not None else {}
        n_pack = getattr(ld, "n_pack", None)

        pos = s.get("pos") if isinstance(s, Mapping) else None
        vel = s.get("vel") if isinstance(s, Mapping) else None
        fwd = s.get("forward") if isinstance(s, Mapping) else None

        if isinstance(vel, torch.Tensor):
            spd_mps = torch.linalg.vector_norm(vel[:B, :3].to(torch.float32), dim=-1)
            speed_kmh = spd_mps * 3.6
            vel_yaw = compute_velocity_yaw_rad(vel[:B, :3], fwd[:B, :3] if isinstance(fwd, torch.Tensor) else None)
        else:
            speed_kmh = torch.zeros((B,), dtype=torch.float32, device=dev)
            vel_yaw = torch.zeros((B,), dtype=torch.float32, device=dev)

        if isinstance(fwd, torch.Tensor):
            body_yaw = compute_body_yaw_rad(fwd[:B, :3])
        else:
            body_yaw = vel_yaw.clone()

        # Slip angle in [-pi, pi]
        raw_diff = vel_yaw - body_yaw
        slip_rad = torch.atan2(torch.sin(raw_diff), torch.cos(raw_diff))

        prog_m = (
            self.vec_env.route_dist[:B].to(torch.float32).clone()
            if hasattr(self.vec_env, "route_dist")
            else (pos[:B, 0].to(torch.float32).clone() if isinstance(pos, torch.Tensor) else torch.zeros((B,), device=dev))
        )
        race_ms = (
            self.vec_env.race_ms[:B].to(torch.int32).clone()
            if hasattr(self.vec_env, "race_ms")
            else torch.zeros((B,), dtype=torch.int32, device=dev)
        )
        ended = (
            self.vec_env.ended[:B].to(torch.int32)
            if hasattr(self.vec_env, "ended")
            else torch.zeros((B,), dtype=torch.int32, device=dev)
        )
        rescues = (
            self.vec_env.rescues[:B].to(torch.int32).clone()
            if hasattr(self.vec_env, "rescues")
            else torch.zeros((B,), dtype=torch.int32, device=dev)
        )

        accum_eff_ms: torch.Tensor | None = None
        if accum is not None and ("first_done_outcome" in accum or "done_outcome" in accum):
            out_col = accum["done_outcome"] if "done_outcome" in accum else accum["first_done_outcome"]
            finished = out_col[:B] == 1
            step_col = accum.get("finish_tick", accum.get("first_done_step", torch.full((B,), -1, dtype=torch.int32, device=dev)))
            finish_tick = step_col[:B].to(torch.int32)
            w_col = accum.get("wall_hits", accum.get("wall_ticks", torch.zeros((B,), dtype=torch.int32, device=dev)))
            wall_ticks = w_col[:B].to(torch.int32)
            wd_col = accum.get("max_wall_drop_kmh", accum.get("max_wall_drop", torch.zeros((B,), dtype=torch.float32, device=dev)))
            max_wdrop = wd_col[:B].to(torch.float32)
            ps2_ticks = accum.get("ps2_ticks", torch.zeros((B,), dtype=torch.int32, device=dev))[:B].to(torch.int32)
            rdown_ticks = accum.get("rdown_ticks", torch.zeros((B,), dtype=torch.int32, device=dev))[:B].to(torch.int32)
            air_starts = accum.get("airborne_starts", torch.zeros((B,), dtype=torch.int32, device=dev))[:B].to(torch.int32)
            if "heavy_slams" in accum:
                heavy_slams = accum["heavy_slams"][:B].to(torch.int32)
            else:
                heavy_slams = (max_wdrop > float(self.config.heavy_wall_slam_kmh)).to(torch.int32)
            if "total_rescues" in accum:
                rescues = accum["total_rescues"][:B].to(torch.int32)
            elif "rescues" in accum:
                rescues = accum["rescues"][:B].to(torch.int32)
            if "race_ms" in accum:
                race_ms = accum["race_ms"][:B].to(torch.int32)
            if "eff_ms" in accum:
                accum_eff_ms = accum["eff_ms"][:B].to(torch.float32)
            elif "effective_ms" in accum:
                accum_eff_ms = accum["effective_ms"][:B].to(torch.float32)
            if "prog_m" in accum:
                prog_m = accum["prog_m"][:B].to(torch.float32)
            if "speed_kmh" in accum:
                speed_kmh = accum["speed_kmh"][:B].to(torch.float32)
        else:
            finished = (ended == 1) & (race_ms > 0)
            steps_t = getattr(self.vec_env, "steps", torch.zeros((B,), dtype=torch.int32, device=dev))[:B].to(torch.int32)
            finish_tick = torch.where(finished, steps_t, torch.full_like(steps_t, -1))
            wall_ticks = getattr(self.vec_env, "dec_wall", torch.zeros((B,), dtype=torch.int32, device=dev))[:B].to(torch.int32)
            max_wdrop = torch.zeros((B,), dtype=torch.float32, device=dev)
            ps2_ticks = (
                (n_pack[35, :B] == 2.0).to(torch.int32)
                if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 35
                else torch.zeros((B,), dtype=torch.int32, device=dev)
            )
            rdown_ticks = torch.zeros((B,), dtype=torch.int32, device=dev)
            air_starts = torch.zeros((B,), dtype=torch.int32, device=dev)
            heavy_slams = torch.zeros((B,), dtype=torch.int32, device=dev)
            if hasattr(self.vec_env, "eff_ms") and isinstance(self.vec_env.eff_ms, torch.Tensor):
                accum_eff_ms = self.vec_env.eff_ms[:B].to(torch.float32)

        if accum_eff_ms is not None:
            fin_valid = finished & ((accum_eff_ms > 0.0) | (race_ms > 0))
            fin_eff = torch.where(accum_eff_ms > 0.0, accum_eff_ms, race_ms.to(torch.float32))
        else:
            fin_valid = finished & (race_ms > 0)
            fin_eff = race_ms.to(torch.float32)

        eff_ms = torch.where(
            fin_valid,
            fin_eff,
            torch.full((B,), 999999.0, dtype=torch.float32, device=dev) - prog_m,
        )

        return RolloutTelemetry(
            finished=finished,
            finish_tick=finish_tick,
            race_ms=race_ms,
            effective_ms=eff_ms,
            prog_m=prog_m,
            speed_kmh=speed_kmh,
            body_yaw_rad=body_yaw,
            vel_yaw_rad=vel_yaw,
            slip_rad=slip_rad,
            grounded_4w=self.read_grounded_4w(),
            wall_ticks=wall_ticks,
            heavy_slams=heavy_slams,
            max_wall_drop_kmh=max_wdrop,
            rescues=rescues,
            airborne_starts=air_starts,
            ps2_ticks=ps2_ticks,
            rdown_ticks=rdown_ticks,
            nitro_count=(self.vec_env.nitro[:B].to(torch.float32).clone() if isinstance(getattr(self.vec_env, "nitro", None), torch.Tensor) else None),
            drift_gauge=((n_pack[3, :B].to(torch.float32) + n_pack[2, :B].to(torch.float32).clamp(min=0.0)) if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 3 else None),
            recorded_wk=recorded_wk,
        )

    def rollout_batch_8ms(
        self,
        wk_seq_k: torch.Tensor | np.ndarray,
        *,
        active_mask: torch.Tensor | np.ndarray | None = None,
        start_tick: int = 0,
        solver_fast: bool = True,
        deactivate_done: bool = True,
        refresh_tail_obs: bool = False,
    ) -> RolloutTelemetry:
        """Roll out ``K`` consecutive ``8ms`` ticks ``(K, B, 7)`` via C++ orchestrator or CUDA megakernel."""
        if isinstance(wk_seq_k, torch.Tensor):
            wk_t = wk_seq_k.to(device=self.device, dtype=torch.uint8).contiguous()
        else:
            wk_t = torch.as_tensor(np.asarray(wk_seq_k, dtype=np.uint8), device=self.device).contiguous()
        if wk_t.ndim != 3 or wk_t.shape[1] != self.envs or wk_t.shape[2] != 7:
            raise ValueError(f"Expected wk_seq_k shape (K, {self.envs}, 7), got {tuple(wk_t.shape)}")

        if (
            self.orchestrator is not None
            and hasattr(self.orchestrator, "rollout_want_keys_batch")
            and solver_fast
            and not refresh_tail_obs
        ):
            orch_out = self.orchestrator.rollout_want_keys_batch(
                wk_t,
                time_major=True,
                active_mask=active_mask,
                base_tick=int(start_tick),
                finish_line_prog=self.finish_line_prog_m or None,
                heavy_wall_slam_kmh=float(self.config.heavy_wall_slam_kmh),
                deactivate_done=bool(deactivate_done),
                audit_airborne=True,
            )
            return self.read_live_telemetry(accum=orch_out if isinstance(orch_out, Mapping) else None, recorded_wk=wk_t)

        if hasattr(self.vec_env, "rollout_want_keys"):
            _, _, _, accum = self.vec_env.rollout_want_keys(
                wk_t,
                active_mask=active_mask,
                start_tick=int(start_tick),
                solver_fast=bool(solver_fast),
                deactivate_done=bool(deactivate_done),
                refresh_tail_obs=bool(refresh_tail_obs),
                return_accum=True,
            )
            return self.read_live_telemetry(accum=accum, recorded_wk=wk_t)

        if hasattr(self.vec_env, "rollout_want_keys_graph"):
            _, _, _, accum = self.vec_env.rollout_want_keys_graph(
                wk_t,
                active_mask=active_mask,
                start_tick=int(start_tick),
                solver_fast=bool(solver_fast),
                deactivate_done=bool(deactivate_done),
                refresh_tail_obs=bool(refresh_tail_obs),
                return_accum=True,
            )
            return self.read_live_telemetry(accum=accum, recorded_wk=wk_t)

        # Pure step-by-step fallback (CPU mock / generic vec_env)
        K = int(wk_t.shape[0])
        B = self.envs
        dev = self.device
        act = (
            torch.ones((B,), dtype=torch.bool, device=dev)
            if active_mask is None
            else torch.as_tensor(active_mask, device=dev, dtype=torch.bool).reshape(B).clone()
        )
        g4_hist = torch.ones((K, B), dtype=torch.bool, device=dev)
        b50_hist = torch.zeros((K, B), dtype=torch.float32, device=dev)
        wall_cnt = torch.zeros((B,), dtype=torch.int32, device=dev)
        max_wdrop = torch.zeros((B,), dtype=torch.float32, device=dev)
        ps2_cnt = torch.zeros((B,), dtype=torch.int32, device=dev)
        rdown_cnt = torch.zeros((B,), dtype=torch.int32, device=dev)
        first_done_out = torch.zeros((B,), dtype=torch.int32, device=dev)
        first_done_step = torch.full((B,), -1, dtype=torch.int32, device=dev)

        ld = getattr(self.vec_env, "live_device", None)
        n_pack = getattr(ld, "n_pack", None)

        for k in range(K):
            if not bool(act.any()):
                break
            g4_hist[k] = self.read_grounded_4w()
            if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 35:
                b50_hist[k] = n_pack[34, :B].to(torch.float32)
            prev_spd = (
                torch.linalg.vector_norm(ld.s["vel"][:B, :3].to(torch.float32), dim=-1) * 3.6
                if (ld is not None and isinstance(getattr(ld, "s", None), Mapping) and "vel" in ld.s)
                else torch.zeros((B,), dtype=torch.float32, device=dev)
            )
            wk_k = wk_t[k].to(torch.int32)
            rdown_cnt += (act & ((wk_k[:, 2] == 2) | (wk_k[:, 3] == 2))).to(torch.int32)
            self.step_8ms(wk_k, active_mask=act.to(torch.int32), apply_guards=False, solver_fast=solver_fast)

            cur_spd = (
                torch.linalg.vector_norm(ld.s["vel"][:B, :3].to(torch.float32), dim=-1) * 3.6
                if (ld is not None and isinstance(getattr(ld, "s", None), Mapping) and "vel" in ld.s)
                else torch.zeros((B,), dtype=torch.float32, device=dev)
            )
            w_hit = act & (getattr(self.vec_env, "dec_wall", torch.zeros((B,), dtype=torch.int32, device=dev))[:B] > 0)
            wall_cnt += w_hit.to(torch.int32)
            drop = torch.where(w_hit, (prev_spd - cur_spd).clamp_min(0.0), torch.zeros_like(cur_spd))
            max_wdrop = torch.maximum(max_wdrop, drop)
            if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 35:
                ps2_cnt += (act & (n_pack[35, :B] == 2.0)).to(torch.int32)

            ended_now = getattr(self.vec_env, "ended", torch.zeros((B,), dtype=torch.int32, device=dev))[:B]
            newly_done = act & (ended_now != 0) & (first_done_out == 0)
            if bool(newly_done.any()):
                first_done_out = torch.where(newly_done, ended_now.to(torch.int32), first_done_out)
                first_done_step = torch.where(
                    newly_done,
                    torch.full_like(first_done_step, int(start_tick) + k + 1),
                    first_done_step,
                )
                if deactivate_done:
                    act = act & (~newly_done)

        air_starts = compute_airborne_boost_starts_torch(wk_t.to(torch.int32), g4_hist, b50_hist)
        accum_fb = {
            "first_done_outcome": first_done_out,
            "first_done_step": first_done_step,
            "wall_ticks": wall_cnt,
            "max_wall_drop": max_wdrop,
            "ps2_ticks": ps2_cnt,
            "rdown_ticks": rdown_cnt,
            "airborne_starts": air_starts,
        }
        return self.read_live_telemetry(accum=accum_fb, recorded_wk=wk_t)

    def rollout_macro_batch_8ms(
        self,
        macro_cfg: torch.Tensor | np.ndarray,
        K: int,
        *,
        active_mask: torch.Tensor | np.ndarray | None = None,
        start_tick: int = 0,
        seg_offset: int = 0,
        finish_line_prog: float | None = None,
        seed_wk_k: torch.Tensor | np.ndarray | None = None,
        seed_shift: torch.Tensor | np.ndarray | None = None,
        record_wk: bool = True,
        reset_rdown_state: bool = False,
        solver_fast: bool = True,
        deactivate_done: bool = True,
    ) -> RolloutTelemetry:
        """Roll out ``K`` consecutive reactive macro + physics ``8ms`` ticks in 1 fused launch."""
        if (
            self.orchestrator is not None
            and hasattr(self.orchestrator, "rollout_macro_batch")
            and solver_fast
        ):
            orch_out = self.orchestrator.rollout_macro_batch(
                macro_cfg,
                int(K),
                active_mask=active_mask,
                seed_wk_k=seed_wk_k,
                seed_shift=seed_shift,
                record_wk=bool(record_wk),
                reset_rdown_state=bool(reset_rdown_state),
                base_tick=int(start_tick),
                base_seg_step=int(seg_offset),
                finish_line_prog=finish_line_prog,
                heavy_wall_slam_kmh=float(self.config.heavy_wall_slam_kmh),
                deactivate_done=bool(deactivate_done),
            )
            rec_wk = orch_out.get("recorded_wk") if isinstance(orch_out, Mapping) else None
            return self.read_live_telemetry(accum=orch_out if isinstance(orch_out, Mapping) else None, recorded_wk=rec_wk)

        if hasattr(self.vec_env, "rollout_macro"):
            _, _, _, accum = self.vec_env.rollout_macro(
                macro_cfg,
                int(K),
                active_mask=active_mask,
                start_tick=int(start_tick),
                seg_offset=int(seg_offset),
                finish_line_prog=finish_line_prog,
                seed_wk_k=seed_wk_k,
                seed_shift=seed_shift,
                record_wk_out=bool(record_wk),
                reset_rdown_state=bool(reset_rdown_state),
                solver_fast=bool(solver_fast),
                deactivate_done=bool(deactivate_done),
                return_accum=True,
            )
            rec_wk = getattr(self.vec_env, "last_macro_wk", None) if record_wk else None
            return self.read_live_telemetry(accum=accum, recorded_wk=rec_wk)

        if hasattr(self.vec_env, "rollout_macro_graph"):
            _, _, _, accum = self.vec_env.rollout_macro_graph(
                macro_cfg,
                int(K),
                active_mask=active_mask,
                start_tick=int(start_tick),
                seg_offset=int(seg_offset),
                finish_line_prog=finish_line_prog,
                seed_wk_k=seed_wk_k,
                seed_shift=seed_shift,
                record_wk_out=bool(record_wk),
                reset_rdown_state=bool(reset_rdown_state),
                solver_fast=bool(solver_fast),
                deactivate_done=bool(deactivate_done),
                return_accum=True,
            )
            rec_wk = getattr(self.vec_env, "last_macro_wk", None) if record_wk else None
            return self.read_live_telemetry(accum=accum, recorded_wk=rec_wk)

        raise RuntimeError("Underlying vec_env does not implement rollout_macro / rollout_macro_graph.")

    def profile_trajectory(
        self,
        wk: np.ndarray,
        *,
        snapshot_stride: int = 20,
        capture_snapshots: bool = True,
        env_slot: int = 0,
    ) -> TrajectoryProfile:
        """Replay a single ``(T, 7)`` trajectory on ``env_slot`` with zero per-tick GPU-CPU syncs."""
        wk_a = sanitize_want_keys_sub(np.asarray(wk, dtype=np.int32))
        T = int(wk_a.shape[0])
        slot = int(env_slot)
        dev = self.device
        self.reset(force_official=True)

        snap_pool: SnapshotPool | None = None
        snap_tick_to_row: dict[int, int] = {}
        if capture_snapshots and snapshot_stride > 0:
            n_snaps = (T // int(snapshot_stride)) + 2
            snap_pool = SnapshotPool(
                self.vec_env,
                capacity=n_snaps,
                orchestrator=self.orchestrator,
                native_engine=self.native_engine,
            )
            snap_pool.save(0, env_idx=slot)
            snap_tick_to_row[0] = 0
            next_row = 1
        else:
            next_row = 0

        # Pre-allocate device-resident telemetry buffers (eliminates ~175k per-tick GPU->CPU syncs)
        wk_dev = torch.as_tensor(wk_a, device=dev, dtype=torch.int32)
        prog_t = torch.zeros((T,), dtype=torch.float32, device=dev)
        pos_t = torch.zeros((T, 3), dtype=torch.float32, device=dev)
        fwd_t = torch.zeros((T, 3), dtype=torch.float32, device=dev)
        right_t = torch.zeros((T, 3), dtype=torch.float32, device=dev)
        vel_t = torch.zeros((T, 3), dtype=torch.float32, device=dev)
        omega_y_t = torch.zeros((T,), dtype=torch.float32, device=dev)
        g4_t = torch.ones((T,), dtype=torch.bool, device=dev)
        physics_state_t = torch.zeros((T,), dtype=torch.int32, device=dev)
        boost_rem_t = torch.zeros((T,), dtype=torch.float32, device=dev)
        b44_t = torch.zeros((T,), dtype=torch.float32, device=dev)
        b50_pre_t = torch.zeros((T,), dtype=torch.float32, device=dev)
        dual_state_t = torch.zeros((T,), dtype=torch.int32, device=dev)
        drift_gauge_t = torch.zeros((T,), dtype=torch.float32, device=dev)
        nitro_count_t = torch.zeros((T,), dtype=torch.int32, device=dev)
        exceed_gauge_t = torch.zeros((T,), dtype=torch.float32, device=dev)
        wall_hit_dev = torch.zeros((T,), dtype=torch.bool, device=dev)
        ended_hist_dev = torch.zeros((T,), dtype=torch.int32, device=dev)

        act_mask = torch.zeros((self.envs,), dtype=torch.int32, device=dev)
        act_mask[slot] = 1
        wk_batch = torch.zeros((self.envs, 7), dtype=torch.int32, device=dev)
        wk_batch[:, 0] = 1

        ld = getattr(self.vec_env, "live_device", None)
        s = getattr(ld, "s", {}) if ld is not None else {}
        s_is_map = isinstance(s, Mapping)
        has_pos = s_is_map and ("pos" in s)
        has_fwd = s_is_map and ("forward" in s)
        has_right = s_is_map and ("right" in s)
        has_vel = s_is_map and ("vel" in s)
        has_ang = s_is_map and ("ang" in s)
        n_pack = getattr(ld, "n_pack", None)
        has_npack_gauge = isinstance(n_pack, torch.Tensor) and int(n_pack.shape[0]) > 3
        has_npack_b50 = isinstance(n_pack, torch.Tensor) and int(n_pack.shape[0]) > 35
        has_npack_full = isinstance(n_pack, torch.Tensor) and int(n_pack.shape[0]) > 38
        gcap = max(1.0, float(getattr(self.vec_env, "drift_max_gauge", 3740.0) or 3740.0))

        route_dist_buf = getattr(self.vec_env, "route_dist", None)
        nitro_buf = getattr(self.vec_env, "nitro", None)
        dec_wall_buf = getattr(self.vec_env, "dec_wall", None)
        ended_buf = getattr(self.vec_env, "ended", None)
        has_route = isinstance(route_dist_buf, torch.Tensor)
        has_nitro = isinstance(nitro_buf, torch.Tensor)
        has_wall = isinstance(dec_wall_buf, torch.Tensor)
        has_ended = isinstance(ended_buf, torch.Tensor)
        init_prog_m = float(route_dist_buf[slot].item()) if has_route else 0.0

        check_stride = 64
        t_executed = 0

        for t in range(T):
            g4_t[t] = self.read_grounded_4w()[slot]
            if has_npack_b50:
                b50_pre_t[t] = n_pack[34, slot]

            wk_batch[slot].copy_(wk_dev[t])
            self.step_8ms(wk_batch, active_mask=act_mask, apply_guards=False, solver_fast=True)

            if has_pos:
                pos_t[t].copy_(s["pos"][slot, :3])
            if has_fwd:
                fwd_t[t].copy_(s["forward"][slot, :3])
            if has_right:
                right_t[t].copy_(s["right"][slot, :3])
            if has_vel:
                vel_t[t].copy_(s["vel"][slot, :3])
            if has_ang:
                omega_y_t[t] = s["ang"][slot, 1]

            if has_route:
                prog_t[t] = route_dist_buf[slot]
            if has_npack_gauge:
                # Exact V2 gauge schema: committed (n_pack[3]) + pending (n_pack[2]), clamped to [0, gcap]
                committed_g = n_pack[3, slot].to(dtype=torch.float32).clamp(0.0, gcap)
                pending_g = n_pack[2, slot].to(dtype=torch.float32).clamp(min=0.0)
                drift_gauge_t[t] = (committed_g + pending_g).clamp(0.0, gcap)
            if has_npack_full:
                exceed_gauge_t[t] = n_pack[7, slot]
                b44_t[t] = n_pack[33, slot]
                physics_state_t[t] = n_pack[35, slot].to(dtype=torch.int32)
                boost_rem_t[t] = n_pack[36, slot]
                dual_state_t[t] = n_pack[38, slot].to(dtype=torch.int32)
            if has_nitro:
                nitro_count_t[t] = nitro_buf[slot].to(dtype=torch.int32)
            if has_wall:
                wall_hit_dev[t] = dec_wall_buf[slot] > 0

            tick_after = t + 1
            t_executed = tick_after
            if snap_pool is not None and snapshot_stride > 0 and (tick_after % int(snapshot_stride) == 0):
                snap_pool.save(next_row, env_idx=slot)
                snap_tick_to_row[tick_after] = next_row
                next_row += 1

            if has_ended:
                e_cur = ended_buf[slot].to(dtype=torch.int32)
                ended_hist_dev[t] = e_cur
                # Freeze slot on-device immediately upon completion without host sync
                act_mask[slot] = (e_cur == 0).to(dtype=torch.int32)
                if ((tick_after % check_stride) == 0) or (tick_after == T):
                    if int(e_cur.item()) != 0:
                        break

        # Single batched device -> host transfer for all telemetry arrays
        ended_np = ended_hist_dev[:t_executed].detach().cpu().numpy()
        done_idxs = np.flatnonzero(ended_np != 0)
        done_str = "unfinished"
        final_race_ms = t_executed * self.tick_ms
        eff_ticks = t_executed
        if done_idxs.size > 0:
            first_done = int(done_idxs[0])
            eff_ticks = first_done + 1
            ended_val = int(ended_np[first_done])
            if ended_val == 1:
                done_str = "finished"
                if hasattr(self.vec_env, "race_ms"):
                    rm = int(self.vec_env.race_ms[slot].item())
                    final_race_ms = rm if rm > 0 else (eff_ticks * self.tick_ms)
            else:
                done_str = "failed"
        if snap_tick_to_row:
            snap_tick_to_row = {k: v for k, v in snap_tick_to_row.items() if k <= eff_ticks}

        prog_m = prog_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        pos_xyz = pos_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        fwd_xyz = fwd_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        right_xyz = right_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        vel_xyz = vel_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        grounded_4w = g4_t[:eff_ticks].detach().cpu().numpy().astype(np.bool_, copy=False)
        physics_state = physics_state_t[:eff_ticks].detach().cpu().numpy().astype(np.int32, copy=False)
        boost_rem_ms = boost_rem_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        b44 = b44_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        b50_pre = b50_pre_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        dual_state = dual_state_t[:eff_ticks].detach().cpu().numpy().astype(np.int32, copy=False)
        drift_gauge = drift_gauge_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        nitro_count = nitro_count_t[:eff_ticks].detach().cpu().numpy().astype(np.int32, copy=False)
        exceed_gauge = exceed_gauge_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        wall_hit_t = wall_hit_dev[:eff_ticks].detach().cpu().numpy().astype(np.bool_, copy=False)

        if has_vel and eff_ticks > 0:
            speed_kmh = (np.linalg.norm(vel_xyz, axis=-1) * 3.6).astype(np.float32)
        else:
            speed_kmh = np.zeros((eff_ticks,), dtype=np.float32)
        body_yaw = np.arctan2(fwd_xyz[:, 0], fwd_xyz[:, 2]).astype(np.float32) if eff_ticks > 0 else np.zeros((0,), dtype=np.float32)
        if eff_ticks > 0:
            vh = np.hypot(vel_xyz[:, 0], vel_xyz[:, 2])
            vyaw = np.where(vh > 1.0, np.arctan2(vel_xyz[:, 0], vel_xyz[:, 2]), body_yaw)
            raw_sl = vyaw - body_yaw
            slip_rad = np.arctan2(np.sin(raw_sl), np.cos(raw_sl)).astype(np.float32)
        else:
            slip_rad = np.zeros((0,), dtype=np.float32)

        if has_ang:
            omega_y_np = omega_y_t[:eff_ticks].detach().cpu().numpy().astype(np.float32, copy=False)
        elif eff_ticks > 1:
            dt_s = max(1e-4, float(self.tick_ms) * 1e-3)
            unwrapped = np.unwrap(body_yaw.astype(np.float64))
            omega_y_np = np.gradient(unwrapped, dt_s).astype(np.float32)
        else:
            omega_y_np = np.zeros((eff_ticks,), dtype=np.float32)

        if eff_ticks > 0:
            prev_spd_arr = np.empty_like(speed_kmh)
            prev_spd_arr[0] = 0.0
            if eff_ticks > 1:
                prev_spd_arr[1:] = speed_kmh[:-1]
            wall_drops = np.where(wall_hit_t, np.maximum(0.0, prev_spd_arr - speed_kmh), 0.0)
            max_wdrop = float(np.max(wall_drops))
            heavy_slams = int(np.sum(wall_drops > float(self.config.heavy_wall_slam_kmh)))
        else:
            max_wdrop = 0.0
            heavy_slams = 0

        wk_trim = wk_a[:eff_ticks]
        air_starts = compute_airborne_boost_starts_np(wk_trim, grounded_4w, b50_pre)
        rescues_total = int(getattr(self.vec_env, "rescues", torch.zeros((self.envs,), device=dev))[slot].item())
        launch_slice = speed_kmh[min(eff_ticks, 125) : eff_ticks]
        min_spd = float(np.min(launch_slice)) if launch_slice.size > 0 else float(np.max(speed_kmh, initial=0.0))
        sub_eff = (
            float(self.vec_env.eff_ms[slot].item())
            if (done_str == "finished" and hasattr(self.vec_env, "eff_ms") and isinstance(self.vec_env.eff_ms, torch.Tensor))
            else 0.0
        )
        if done_str == "finished" and sub_eff <= 0.0 and eff_ticks > 0 and has_route:
            sub_eff = _compute_subtick_eff_ms_f32(
                final_race_ms,
                cur_prog_m=float(prog_m[eff_ticks - 1]),
                prev_prog_m=float(prog_m[eff_ticks - 2]) if eff_ticks >= 2 else init_prog_m,
                finish_line_prog_m=self.finish_line_prog_m,
                tick_ms=self.tick_ms,
            )
        eff_ms = (
            sub_eff
            if (done_str == "finished" and sub_eff > 0.0)
            else (float(final_race_ms) if done_str == "finished" else float(999999.0 - float(prog_m[max(0, eff_ticks - 1)] if eff_ticks > 0 else 0.0)))
        )

        return TrajectoryProfile(
            wk=wk_trim,
            ticks=eff_ticks,
            tick_ms=self.tick_ms,
            done=done_str,
            race_ms=int(final_race_ms),
            effective_ms=eff_ms,
            prog_m=prog_m,
            pos_xyz=pos_xyz,
            forward_xyz=fwd_xyz,
            right_xyz=right_xyz,
            vel_xyz=vel_xyz,
            speed_kmh=speed_kmh,
            body_yaw_rad=body_yaw,
            slip_rad=slip_rad,
            grounded_4w=grounded_4w,
            physics_state=physics_state,
            boost_rem_ms=boost_rem_ms,
            b44=b44,
            b50_pre=b50_pre,
            dual_state=dual_state,
            drift_gauge=drift_gauge,
            nitro_count=nitro_count,
            exceed_gauge=exceed_gauge,
            wall_hit_t=wall_hit_t,
            wall_ticks=int(np.sum(wall_hit_t)),
            heavy_slams=int(heavy_slams),
            max_wall_drop=float(max_wdrop),
            min_spd_after_launch=min_spd,
            rescues=rescues_total,
            airborne_starts=air_starts,
            ps2_ticks=int(np.sum(physics_state == 2)),
            dual_ticks=int(np.sum(physics_state == 10)),
            rdown_ticks=int(np.sum((wk_trim[:, 2] == 2) | (wk_trim[:, 3] == 2))),
            snaps_bank=snap_pool.bank if (snap_pool is not None and snap_pool.bank is not None) else snap_pool,
            snap_tick_to_row=snap_tick_to_row,
            omega_y=omega_y_np,
        )

    def verify_trajectory(
        self,
        fingering_json: str | Path,
        *,
        max_wall_ticks: int = 24,
        max_wall_drop_kmh: float = 5.0,
        expect_finish: bool = True,
        run_js: bool = True,
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    ) -> TripleAdmissionResult:
        """Verify an exported 8ms trajectory JSON through the Triple Admission Gate."""
        return verify_triple_admission_gate(
            fingering_json,
            track=self.resolved.track.track_id,
            webclone=self.webclone,
            max_wall_ticks=max_wall_ticks,
            max_wall_drop_kmh=max_wall_drop_kmh,
            expect_finish=expect_finish,
            run_js=run_js,
            runner=runner,
        )

    def close(self) -> None:
        if hasattr(self.vec_env, "close"):
            self.vec_env.close()

    def __enter__(self) -> KartCudaEngine:
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()
