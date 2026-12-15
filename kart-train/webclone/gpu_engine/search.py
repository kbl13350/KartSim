"""Unified, composable map-agnostic & kart-agnostic GPU search suite built on ``KartCudaEngine``.

Unifies the search algorithms previously duplicated across ``gpu_v19_macro_beam.py``,
``gpu_v19_window_solver.py``, ``gpu_v20_kuaila_transplanter.py``, ``gpu_v20_corner_rebuilder.py``,
``gpu_v20_exceed_nitro_polish.py``, ``gpu_v20_sparse_bangbang_polish.py``,
``gpu_v21_multicorner_crossover.py``, ``gpu_v22_handoff_casher.py``,
``gpu_v23_bellman_dp_sweep.py``, and ``run_v23_stage1_macro_raceline.py``:

  1. ``WindowOptimizer``: Sliding/sector-clamped window search & sparse event-edge timing polish.
  2. ``MacroBeamSearcher``: 29-primitive receding-horizon macro beam search with ``grounded_4w`` gate.
  3. ``KuailaTransplanter``: Scrub-drift detection & symmetric ``#313 repeat_down`` low-slip transplant.
  4. ``CornerRebuilder``: Pure-geometry raceline corner-bleeding diagnosis & composite corner rebuild.
  5. ``HandoffCasher``: Closed-loop 3-way ``[ACTIVE-TRACK / SNAP+BRIDGE / RELAY->RL-SPRINT]`` casher
     with V23.1 causal action masking (``122|123|124-d``, ``6|8-head``, ``independent|ar6``, ``ar=1|2``).
  6. ``BellmanDPSweeper``: N-sector backward Bellman DP sweep with ``V23ConservativeValueEnsemble``
     Triple Anti-Hallucination Gate & monotonic ``0-ULP`` promotion.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import torch
import torch.nn as nn

from .engine import (
    KartCudaEngine,
    SnapshotPool,
    TrajectoryProfile,
    TripleAdmissionResult,
    compute_airborne_boost_starts_np,
    compute_body_yaw_rad,
    compute_final_held_7,
    compute_wk_sha256,
    edges_to_want_keys,
    export_8ms_fingering_json,
    load_seed_want_keys,
    sanitize_want_keys_sub,
    verify_triple_admission_gate,
    want_keys_to_edges,
)
from .policy import PolicyRuntime, load_policy_runtime
from .policy_actions import dual_nitro_sboost_protected
from .track_kart import (
    assert_scheme_a_clean,
    ensure_webclone_sys_path,
    is_scheme_a_clean,
)


def _handoff_chunk_to_numpy(telem: Any, count: int) -> np.ndarray:
    """Copy candidate outcome columns to host with one synchronization per chunk."""
    fields = (
        telem.finished,
        telem.rescues,
        telem.airborne_starts,
        telem.wall_ticks,
        telem.heavy_slams,
        telem.max_wall_drop_kmh,
        telem.effective_ms,
        telem.race_ms,
    )
    packed = torch.stack(tuple(field[:count].to(torch.float32) for field in fields), dim=1)
    return packed.detach().cpu().numpy()

# ---------------------------------------------------------------------------
# Unified 29-Macro Action Vocabulary & Constants (100% CUDA Megakernel ABI)
# ---------------------------------------------------------------------------
M_STRAIGHT = 0
M_NUDGE_L = 1
M_NUDGE_R = 2
M_TAP_L = 3
M_TAP_R = 4
M_STEER_L = 5
M_STEER_R = 6
M_DRIFT_L = 7
M_DRIFT_R = 8
M_CUT_L = 9
M_CUT_R = 10
M_DRIFT_POP_L = 11
M_DRIFT_POP_R = 12
M_KUAILA_L_TIGHT = 13
M_KUAILA_L_MID = 14
M_KUAILA_L_WIDE = 15
M_KUAILA_R_TIGHT = 16
M_KUAILA_R_MID = 17
M_KUAILA_R_WIDE = 18
M_KUAILA_STRAIGHT = 19
M_GATE_TRACK = 20
M_SEED_HINT = 21
M_SEED_KUAILA_RDOWN = 22
M_SEED_RLINK = 23
M_SEED_TRIM_L = 24
M_SEED_TRIM_R = 25
M_SEED_TRIM_S = 26
M_CORNER_KUAILA_RLINK_L = 27
M_CORNER_KUAILA_RLINK_R = 28

N_CORE_MACROS = 20
N_ALL_MACROS = 29
V19_NUM_MACROS = 29

OV_KEEP = 0
OV_NITRO = 1
OV_EXCEED = 2
OV_BOTH = 3

PD_TARGET_SLIP_MIN_RAD = 0.40
PD_TARGET_SLIP_MAX_RAD = 0.96
TOUPIA_TARGET_SLIP_MIN_RAD = 0.88

TURN_REGIME_STRAIGHT = 0
TURN_REGIME_LEFT = 1
TURN_REGIME_RIGHT = 2

HANDOFF_SCHEMA = "v205-window-handoff-v1"
MAX_WK_REC_BYTES = 4 * 1024 * 1024 * 1024
MAX_PHYSICAL_EXIT_SPEED_MPS = 95.0

MACRO_NAMES: tuple[str, ...] = (
    "STRAIGHT", "NUDGE_L", "NUDGE_R", "TAP_L", "TAP_R", "STEER_L", "STEER_R",
    "DRIFT_L", "DRIFT_R", "CUT_L", "CUT_R", "DRIFT_POP_L", "DRIFT_POP_R",
    "KUAILA_L_TIGHT", "KUAILA_L_MID", "KUAILA_L_WIDE",
    "KUAILA_R_TIGHT", "KUAILA_R_MID", "KUAILA_R_WIDE",
    "KUAILA_STRAIGHT", "GATE_TRACK", "SEED_HINT",
    "SEED_KUAILA_RDOWN", "SEED_RLINK", "SEED_TRIM_L", "SEED_TRIM_R", "SEED_TRIM_S",
    "CORNER_KUAILA_RLINK_L", "CORNER_KUAILA_RLINK_R",
)

DEFAULT_KUAILA_SLIP_LUT = np.array(
    [
        0.64, 0.64, 0.64, 0.64, 0.64, 0.64, 0.64,
        0.64, 0.64, 0.64, 0.64, 0.64, 0.64,
        0.48, 0.64, 0.91,
        0.48, 0.64, 0.91,
        0.44,
        0.64, 0.64,
        0.64, 0.64, 0.64, 0.64, 0.64,
        0.66, 0.66,
    ],
    dtype=np.float32,
)


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(dict(payload), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def classify_turn_regime(turn_curve: Any, thresh: float = 0.22) -> Any:
    """Map-agnostic curvature classifier matching KartSim ``+right == LEFT`` (``turn_curve > 0 -> LEFT``)."""
    if isinstance(turn_curve, torch.Tensor):
        return torch.where(
            turn_curve > float(thresh),
            torch.full_like(turn_curve, TURN_REGIME_LEFT, dtype=torch.int32),
            torch.where(
                turn_curve < -float(thresh),
                torch.full_like(turn_curve, TURN_REGIME_RIGHT, dtype=torch.int32),
                torch.zeros_like(turn_curve, dtype=torch.int32),
            ),
        )
    arr = np.asarray(turn_curve, dtype=np.float32)
    out = np.where(arr > float(thresh), TURN_REGIME_LEFT, np.where(arr < -float(thresh), TURN_REGIME_RIGHT, TURN_REGIME_STRAIGHT))
    return int(out) if np.ndim(turn_curve) == 0 else out.astype(np.int32)


def clamp_toupia_target_slip(macro_id: torch.Tensor, raw_slip: torch.Tensor) -> torch.Tensor:
    """Clamp macro target slip into legal PD/TouPia ranges ``[0.40, 0.96]`` rad."""
    clamped = raw_slip.clamp(PD_TARGET_SLIP_MIN_RAD, PD_TARGET_SLIP_MAX_RAD)
    is_toupia = (macro_id == M_KUAILA_L_WIDE) | (macro_id == M_KUAILA_R_WIDE)
    return torch.where(is_toupia, clamped.clamp_min(TOUPIA_TARGET_SLIP_MIN_RAD), clamped)


# ---------------------------------------------------------------------------
# Vectorized GPU Macro Controller (100% Isomorphic to CUDA v19_macro_step_inline)
# ---------------------------------------------------------------------------
@torch.inference_mode()
def compute_macro_want_keys_gpu(
    env: Any,
    *,
    macro_id: torch.Tensor,
    ov_id: torch.Tensor,
    rlink_on: torch.Tensor,
    rlink_b44: torch.Tensor,
    slip_jit: torch.Tensor,
    k_period: torch.Tensor,
    retap_tick: torch.Tensor,
    active: torch.Tensor,
    step_in_seg: torch.Tensor,
    seg_len: torch.Tensor,
    g_tick: int,
    last_rdown_step: torch.Tensor,
    last_rdown_dir: torch.Tensor,
    global_step: int,
    wk_out: torch.Tensor,
    finish_line_prog: float = 7000.0,
    min_exceed: float = 20.0,
    kuaila_slip_lut: torch.Tensor | None = None,
    seed_wk_gpu: torch.Tensor | None = None,
    seed_lead: torch.Tensor | None = None,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """100% GPU-vectorized macro action + Always-On 8ms Micro-Layer + ``grounded_4w`` boost gate."""
    ld = env.live_device
    n_pack = ld.n_pack
    f_pack = ld.f_pack
    obs = env.obs_buf
    dev = wk_out.device

    ps = n_pack[35]
    state_rem = n_pack[36]
    b44 = n_pack[33]
    b50 = n_pack[34]
    dual_st = n_pack[38]
    inst_g = n_pack[7]
    inst_act = f_pack[6] != 0.0
    drifting = (f_pack[0] != 0.0) | (f_pack[2] != 0.0) | (n_pack[30] > 0.0)
    slip = obs[:, 10]
    slip_abs = slip.abs()
    nit_now = env.nitro
    slot_dis0 = env.slot_dis[:, 0] != 0
    slot_ok = (nit_now >= 1) & (~slot_dis0) & ((ps == 0.0) | (ps == 18.0))
    held = env.held_keys
    held_up = held[:, 0] != 0
    held_bs = held[:, 5] != 0
    held_ex = held[:, 6] != 0
    rem_dist_m = (float(finish_line_prog) - env.route_dist).clamp_min(0.0)

    wk_out.zero_()
    wk_out[:, 0] = 1
    has_seed_now = (seed_wk_gpu is not None) and (int(seed_wk_gpu.shape[0]) > 0)
    if not has_seed_now:
        macro_id = torch.where(
            macro_id == M_SEED_KUAILA_RDOWN,
            torch.full_like(macro_id, M_KUAILA_STRAIGHT),
            torch.where((macro_id >= M_SEED_RLINK) & (macro_id <= M_SEED_TRIM_S), torch.zeros_like(macro_id), macro_id),
        )

    half_seg = (seg_len // 2).clamp_min(1)
    qtr_seg = (seg_len // 4).clamp_min(1)
    in_first_half = step_in_seg < half_seg
    in_first_qtr = step_in_seg < qtr_seg

    is_nudge_l = (macro_id == M_NUDGE_L) & in_first_half
    is_nudge_r = (macro_id == M_NUDGE_R) & in_first_half
    is_tap_l = (macro_id == M_TAP_L) & in_first_qtr
    is_tap_r = (macro_id == M_TAP_R) & in_first_qtr
    is_steer_l = macro_id == M_STEER_L
    is_steer_r = macro_id == M_STEER_R
    is_dr_l = (macro_id == M_DRIFT_L) | ((macro_id == M_DRIFT_POP_L) & in_first_half)
    is_dr_r = (macro_id == M_DRIFT_R) | ((macro_id == M_DRIFT_POP_R) & in_first_half)
    is_cut_l = (macro_id == M_CUT_L) | ((macro_id == M_DRIFT_POP_R) & (~in_first_half))
    is_cut_r = (macro_id == M_CUT_R) | ((macro_id == M_DRIFT_POP_L) & (~in_first_half))

    lt_val = (is_nudge_l | is_tap_l | is_steer_l | is_dr_l | is_cut_l).to(torch.int32)
    rt_val = (is_nudge_r | is_tap_r | is_steer_r | is_dr_r | is_cut_r).to(torch.int32)
    dr_val = (is_dr_l | is_dr_r).to(torch.int32)

    held_lt = held[:, 2] != 0
    held_rt = held[:, 3] != 0
    held_dr = held[:, 4] != 0
    both_held = held_lt & held_rt
    can_flip = (int(global_step) - last_rdown_step) >= k_period

    def _sym_kuaila_step(
        mask_k: torch.Tensor,
        entry_dir: torch.Tensor,
        want_dir: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        dr_nd = torch.where(held_dr, 0, 1).to(torch.int32)
        lt_nd = (entry_dir > 0).to(torch.int32)
        rt_nd = (entry_dir < 0).to(torch.int32)

        fire_rd = mask_k & drifting & both_held & can_flip & (want_dir != 0) & (want_dir != last_rdown_dir)
        lt_bh = torch.where(fire_rd & (want_dir > 0), 2, 1).to(torch.int32)
        rt_bh = torch.where(fire_rd & (want_dir < 0), 2, 1).to(torch.int32)

        add_lt = mask_k & drifting & (~both_held) & (want_dir > 0) & (~held_lt)
        add_rt = mask_k & drifting & (~both_held) & (want_dir < 0) & (~held_rt)
        lt_nbh = torch.where(add_lt, 1, held_lt.to(torch.int32)).to(torch.int32)
        rt_nbh = torch.where(add_rt, 1, held_rt.to(torch.int32)).to(torch.int32)

        lt_dr = torch.where(both_held, lt_bh, lt_nbh)
        rt_dr = torch.where(both_held, rt_bh, rt_nbh)

        out_lt = torch.where(drifting, lt_dr, lt_nd)
        out_rt = torch.where(drifting, rt_dr, rt_nd)
        out_dr = torch.where(drifting, torch.ones_like(dr_nd), dr_nd)
        did_upd = active & (fire_rd | add_lt | add_rt)
        new_dir = torch.where(
            fire_rd,
            want_dir,
            torch.where(add_lt, torch.ones_like(want_dir), torch.where(add_rt, -torch.ones_like(want_dir), torch.zeros_like(want_dir))),
        ).to(torch.int32)
        return out_lt, out_rt, out_dr, did_upd, new_dir

    is_k_l = (macro_id >= M_KUAILA_L_TIGHT) & (macro_id <= M_KUAILA_L_WIDE)
    is_k_r = (macro_id >= M_KUAILA_R_TIGHT) & (macro_id <= M_KUAILA_R_WIDE)
    is_k_st = macro_id == M_KUAILA_STRAIGHT
    is_ck_l = macro_id == M_CORNER_KUAILA_RLINK_L
    is_ck_r = macro_id == M_CORNER_KUAILA_RLINK_R
    is_ck = is_ck_l | is_ck_r
    in_ck_exit = ((seg_len >= 6) & (step_in_seg >= (seg_len - 4))) | ((~drifting) & (b50 > 0.0))
    is_ck_hold = is_ck & (~in_ck_exit)
    is_k_any = is_k_l | is_k_r | is_k_st | is_ck_hold

    lut = (
        kuaila_slip_lut.to(device=dev, dtype=torch.float32)
        if kuaila_slip_lut is not None
        else torch.as_tensor(DEFAULT_KUAILA_SLIP_LUT, device=dev, dtype=torch.float32)
    )
    m_clamped = macro_id.clamp(0, N_ALL_MACROS - 1).to(torch.long)
    target_slip = clamp_toupia_target_slip(
        macro_id,
        (lut.index_select(0, m_clamped) + slip_jit).clamp(PD_TARGET_SLIP_MIN_RAD, PD_TARGET_SLIP_MAX_RAD),
    )

    ddir_env = env.drift_dir
    g0_lat = obs[:, 34]
    g0_hdg = obs[:, 37]
    bias_dir = torch.where(
        is_k_l | is_ck_l,
        1,
        torch.where(is_k_r | is_ck_r, -1, torch.where((g0_lat + 0.5 * g0_hdg) >= 0.0, 1, -1)),
    ).to(torch.int32)
    ddir_eff = torch.where(drifting & (ddir_env != 0), ddir_env.to(torch.int32), bias_dir)

    k_too_wide = slip_abs > (target_slip + 0.032)
    k_too_tight = slip_abs < (target_slip - 0.032)
    k_want = torch.where(k_too_wide, -ddir_eff, torch.where(k_too_tight, ddir_eff, torch.zeros_like(ddir_eff)))
    alt_dir = torch.where(last_rdown_dir >= 0, -1, 1).to(torch.int32)
    k_want = torch.where(is_k_st & drifting & (k_want == 0), alt_dir, k_want)

    k_lt, k_rt, k_dr, did_k_rd, k_new_dir = _sym_kuaila_step(is_k_any, bias_dir, k_want)
    lt_val = torch.where(is_k_any, k_lt, lt_val)
    rt_val = torch.where(is_k_any, k_rt, rt_val)
    dr_val = torch.where(is_k_any, k_dr, dr_val)

    is_ck_ex = is_ck & in_ck_exit
    ck_cdir = torch.where(is_ck_l, 1, -1).to(torch.int32)
    ck_ex_lt = torch.where(drifting, (ck_cdir < 0).to(torch.int32), torch.zeros_like(lt_val))
    ck_ex_rt = torch.where(drifting, (ck_cdir > 0).to(torch.int32), torch.zeros_like(rt_val))
    lt_val = torch.where(is_ck_ex, ck_ex_lt, lt_val)
    rt_val = torch.where(is_ck_ex, ck_ex_rt, rt_val)
    dr_val = torch.where(is_ck_ex, torch.zeros_like(dr_val), dr_val)

    torch.where(did_k_rd, torch.full_like(last_rdown_step, int(global_step)), last_rdown_step, out=last_rdown_step)
    torch.where(
        did_k_rd,
        k_new_dir.to(last_rdown_dir.dtype),
        torch.where(~drifting, torch.zeros_like(last_rdown_dir), last_rdown_dir),
        out=last_rdown_dir,
    )

    # Gate-tracking macro (M_GATE_TRACK)
    is_gt = macro_id == M_GATE_TRACK
    g1_lat = obs[:, 39]
    g1_hdg = obs[:, 42]
    g2_hdg = obs[:, 47]
    turn_curve = g0_hdg + 0.75 * g1_hdg + 0.45 * g2_hdg
    lat_bias = (0.05 * turn_curve).clamp(-0.055, 0.055)
    u_gate = 2.6 * (g0_lat + lat_bias) + 1.8 * g0_hdg + 1.1 * (g1_lat + lat_bias) + 0.85 * g1_hdg
    gt_start_dr = is_gt & (~drifting) & (turn_curve.abs() > 0.44) & (obs[:, 0] > 0.55)
    gt_keep_dr = is_gt & drifting & (turn_curve.abs() > 0.22) & (slip_abs < 0.92)
    gt_ddir = torch.where(ddir_env != 0, ddir_env.to(torch.int32), torch.where(turn_curve >= 0.0, 1, -1).to(torch.int32))
    gt_want = torch.where(k_too_wide, -gt_ddir, torch.where(k_too_tight, gt_ddir, torch.zeros_like(gt_ddir)))
    gt_k_lt, gt_k_rt, gt_k_dr, did_gt_rd, gt_new_dir = _sym_kuaila_step(gt_keep_dr, gt_ddir, gt_want)
    torch.where(did_gt_rd, torch.full_like(last_rdown_step, int(global_step)), last_rdown_step, out=last_rdown_step)
    torch.where(did_gt_rd, gt_new_dir.to(last_rdown_dir.dtype), last_rdown_dir, out=last_rdown_dir)

    gt_dr = torch.where(gt_keep_dr, gt_k_dr, gt_start_dr.to(torch.int32))
    gt_lt = torch.where(gt_start_dr, (turn_curve > 0.0).to(torch.int32), torch.where(gt_keep_dr, gt_k_lt, (u_gate > 0.065).to(torch.int32)))
    gt_rt = torch.where(gt_start_dr, (turn_curve < 0.0).to(torch.int32), torch.where(gt_keep_dr, gt_k_rt, (u_gate < -0.065).to(torch.int32)))
    lt_val = torch.where(is_gt, gt_lt, lt_val)
    rt_val = torch.where(is_gt, gt_rt, rt_val)
    dr_val = torch.where(is_gt, gt_dr, dr_val)

    wk_out[:, 2] = lt_val
    wk_out[:, 3] = rt_val
    wk_out[:, 4] = dr_val

    # Optional STRICT Scheme-A own-PB SEED_HINT (21) & Seed-Residual micro-macros (22..26)
    is_sh = (macro_id == M_SEED_HINT) & has_seed_now
    if has_seed_now and seed_wk_gpu is not None:
        T_sd = int(seed_wk_gpu.shape[0])
        if seed_lead is not None:
            t_idx_vec = (int(g_tick) + seed_lead.to(torch.long)).clamp(0, T_sd - 1)
            seed_row = seed_wk_gpu.index_select(0, t_idx_vec)
        else:
            t_idx = max(0, min(T_sd - 1, int(g_tick)))
            seed_row = seed_wk_gpu[t_idx].unsqueeze(0).expand_as(wk_out)
        is_sres = (macro_id >= M_SEED_KUAILA_RDOWN) & (macro_id <= M_SEED_TRIM_S)
        s0, s1, s2, s3, s4, s5, s6 = (seed_row[:, c] for c in range(7))
        sr_k_dr = (macro_id == M_SEED_KUAILA_RDOWN) & drifting
        ddir_22 = torch.where(
            ddir_env != 0,
            ddir_env.to(torch.int32),
            torch.where((s3 != 0) & (s2 == 0), -1, torch.where((s2 != 0) & (s3 == 0), 1, torch.where(slip < 0.0, 1, -1))).to(torch.int32),
        )
        sr_want = torch.where(k_too_wide, -ddir_22, torch.where(k_too_tight, ddir_22, torch.zeros_like(ddir_22)))
        sr_lt, sr_rt, _, did_sr_rd, sr_new_dir = _sym_kuaila_step(sr_k_dr, ddir_22, sr_want)
        torch.where(did_sr_rd, torch.full_like(last_rdown_step, int(global_step)), last_rdown_step, out=last_rdown_step)
        torch.where(did_sr_rd, sr_new_dir.to(last_rdown_dir.dtype), last_rdown_dir, out=last_rdown_dir)

        sr_w0 = torch.where(s0 == 2, 2, 1).to(torch.int32)
        sr_w2 = torch.where(sr_k_dr, sr_lt, torch.where(macro_id == M_SEED_TRIM_L, 1, torch.where((macro_id == M_SEED_TRIM_R) | (macro_id == M_SEED_TRIM_S), 0, s2)))
        sr_w3 = torch.where(sr_k_dr, sr_rt, torch.where(macro_id == M_SEED_TRIM_R, 1, torch.where((macro_id == M_SEED_TRIM_L) | (macro_id == M_SEED_TRIM_S), 0, s3)))

        wk_out[:, 0] = torch.where(is_sh, s0, torch.where(is_sres, sr_w0, wk_out[:, 0]))
        wk_out[:, 1] = torch.where(is_sh | is_sres, s1, wk_out[:, 1])
        wk_out[:, 2] = torch.where(is_sh, s2, torch.where(is_sres, sr_w2, wk_out[:, 2]))
        wk_out[:, 3] = torch.where(is_sh, s3, torch.where(is_sres, sr_w3, wk_out[:, 3]))
        wk_out[:, 4] = torch.where(is_sh | is_sres, s4, wk_out[:, 4])
        wk_out[:, 5] = torch.where(is_sh | is_sres, s5, wk_out[:, 5])
        wk_out[:, 6] = torch.where(is_sh | is_sres, s6, wk_out[:, 6])

    # Always-On 8ms Deterministic Micro-Layer (skip exact SEED_HINT rows)
    micro_act = active & (~is_sh)
    if g_tick <= 20:
        do_start_retap = micro_act & (g_tick == retap_tick) & held_up
        wk_out[:, 0] = torch.where(do_start_retap, 2, wk_out[:, 0])

    rl_ok = micro_act & rlink_on & (g_tick >= 20) & held_up
    rlink_ps_ok = (ps == 0.0) | (ps == 18.0) | (((ps == 3.0) | (ps == 4.0) | (ps == 10.0)) & (state_rem <= 250.0))
    trig_idle = (b50 > 0.0) & rlink_ps_ok & (~drifting) & (wk_out[:, 4] == 0)
    trig_ref = (ps == 2.0) & (b50 > 0.0) & (b44 <= rlink_b44) & (slip_abs <= 0.88)
    do_rlink = rl_ok & (trig_idle | trig_ref)
    wk_out[:, 0] = torch.where(do_rlink, 2, wk_out[:, 0])

    dual_arm = micro_act & ((ps == 3.0) | (ps == 4.0)) & ((dual_st - 8.0).abs() < 0.5)
    wk_out[:, 5] = torch.where(dual_arm, torch.where(held_bs, 2, 3), wk_out[:, 5])

    want_nit = micro_act & ((ov_id == OV_NITRO) | (ov_id == OV_BOTH)) & (g_tick >= 24)
    wc_nit_ok = (nit_now >= 1) & (~slot_dis0) & (ps == 2.0) & (b44 <= 0.025) & (b50 <= 0.0)
    fire_nit = want_nit & (slot_ok | wc_nit_ok)
    fin_nit = micro_act & (rem_dist_m < 280.0) & (rem_dist_m > 4.0) & slot_ok
    do_nit = fire_nit | fin_nit
    wk_out[:, 5] = torch.where(do_nit, torch.where(held_bs, 2, 3), wk_out[:, 5])

    want_ex = micro_act & ((ov_id == OV_EXCEED) | (ov_id == OV_BOTH)) & (g_tick >= 24)
    fin_ex = micro_act & (rem_dist_m < 320.0) & (rem_dist_m > 4.0)
    ex_peak = (ps == 2.0) | (ps == 10.0) | (((ps == 3.0) | (ps == 4.0)) & (state_rem > 300.0)) | (inst_g >= (4.5 * float(min_exceed)))
    ex_ok = (~inst_act) & (inst_g >= float(min_exceed))
    do_ex = ((want_ex & ex_peak) | fin_ex) & ex_ok
    wk_out[:, 6] = torch.where(do_ex, torch.where(held_ex, 2, 3), wk_out[:, 6])

    # Four-wheel grounded boost-start gate (100% isomorphic to CUDA v19_macro_step_inline; exempts M_SEED_HINT == 21)
    hit_s = ld.s.get("hit") if isinstance(getattr(ld, "s", None), Mapping) else None
    if (
        isinstance(hit_s, torch.Tensor)
        and hit_s.ndim == 2
        and hit_s.shape[0] >= wk_out.shape[0]
        and hit_s.shape[1] >= 4
    ):
        grounded_4w = (hit_s[: wk_out.shape[0], :4] > 0.5).all(dim=1).to(device=dev)
    else:
        grounded_4w = torch.ones((wk_out.shape[0],), dtype=torch.bool, device=dev)
    air_gate = (~grounded_4w) & (macro_id != M_SEED_HINT)
    wk_out[:, 0] = torch.where(air_gate & (wk_out[:, 0] == 2), 1, wk_out[:, 0])
    air_nit_edge = air_gate & ((wk_out[:, 5] == 2) | (wk_out[:, 5] == 3) | ((wk_out[:, 5] == 1) & (~held_bs)))
    wk_out[:, 5] = torch.where(air_nit_edge, held_bs.to(torch.int32), wk_out[:, 5])
    air_ex_edge = air_gate & ((wk_out[:, 6] == 2) | (wk_out[:, 6] == 3) | ((wk_out[:, 6] == 1) & (~held_ex)))
    wk_out[:, 6] = torch.where(air_ex_edge, held_ex.to(torch.int32), wk_out[:, 6])

    emitted_up2 = active & (wk_out[:, 0] == 2) & held_up
    emitted_rdown = active & ((wk_out[:, 2] == 2) | (wk_out[:, 3] == 2))
    pre_ps_was2 = active & (ps == 2.0)
    return emitted_up2, emitted_rdown, pre_ps_was2


# ---------------------------------------------------------------------------
# 1. Window Optimization & Sparse Event-Edge Polish (WindowOptimizer)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SparseEventEdge:
    """Single discrete key transition or contiguous pulse/drift block inside ``[w_start, w_end)``."""

    tick: int
    end_tick: int
    col: int
    old_val: int
    new_val: int
    kind: str
    aux_tick: int = -1


def build_edge_polish_window_specs(
    total_ticks: int,
    *,
    window_ticks: int = 800,
    max_windows: int = 0,
    envs: int = 4096,
    start_tick_min: int = 0,
    end_tick_max: int = 0,
) -> list[tuple[int, int, bool]]:
    """Build backward-sweeping ``(ws, we, is_fin)`` windows strictly clamped inside ``[start_tick_min, end_tick_max]``."""
    T0 = int(total_ticks)
    if T0 < 20:
        return []
    req_w = max(20, int(window_ticks))
    win_w = max(320, (req_w // 20) * 20) if (T0 >= 400 and req_w >= 320) else max(20, min(T0, req_w))
    stride_w = max(160, (((win_w * 3) // 4) // 20) * 20) if win_w >= 320 else max(10, (win_w * 3) // 4)
    s_min = max(0, int(start_tick_min))
    e_max = max(0, int(end_tick_max))
    sector_bounded = (s_min > 0) or (e_max > 0)

    win_specs: list[tuple[int, int, bool]] = []
    if not sector_bounded:
        base_lo = 20 if T0 >= 200 else 0
        min_span = 120 if T0 >= 320 else 16
        fin_len = min(T0 - base_lo, max(win_w, 1000 if T0 >= 1200 else win_w))
        fin_start = max(base_lo, ((T0 - fin_len) // 20) * 20)
        win_specs.append((fin_start, T0, True))
        hi_cur = min(T0, fin_start + max(20, win_w // 4))
        while hi_cur > base_lo + min_span - 1:
            lo_cur = max(base_lo, ((hi_cur - win_w) // 20) * 20)
            if hi_cur - lo_cur >= min_span and (lo_cur, hi_cur, False) not in win_specs:
                win_specs.append((lo_cur, hi_cur, False))
            if lo_cur <= base_lo:
                break
            next_hi = max(base_lo, ((hi_cur - stride_w) // 20) * 20)
            if next_hi >= hi_cur:
                break
            hi_cur = next_hi
    else:
        lo_bound = ((s_min + 19) // 20) * 20 if s_min > 0 else (20 if T0 >= 200 else 0)
        hi_bound = min(T0, e_max) if e_max > 0 else T0
        if hi_bound - lo_bound < 16 and hi_bound - s_min >= 16:
            lo_bound = s_min
        min_span = 60 if (hi_bound - lo_bound) >= 120 else 16
        if hi_bound - lo_bound < min_span:
            return []
        if hi_bound >= T0:
            fin_len = min(T0 - lo_bound, max(win_w, 1000 if T0 >= 1200 else win_w))
            fin_start = max(lo_bound, ((T0 - fin_len) // 20) * 20)
            win_specs.append((fin_start, T0, True))
            hi_cur = min(T0, fin_start + max(20, win_w // 4))
        else:
            hi_cur = hi_bound
        while hi_cur > lo_bound:
            lo_cur = max(lo_bound, ((hi_cur - win_w) // 20) * 20 if win_w >= 60 else (hi_cur - win_w))
            if hi_cur - lo_cur >= min_span and (lo_cur, hi_cur, False) not in win_specs:
                win_specs.append((lo_cur, hi_cur, False))
            if lo_cur <= lo_bound:
                break
            next_hi = max(lo_bound, ((hi_cur - stride_w) // 20) * 20 if stride_w >= 40 else (hi_cur - stride_w))
            if next_hi >= hi_cur:
                break
            hi_cur = next_hi

    if int(max_windows) > 0:
        win_specs = win_specs[: int(max_windows)]
    elif int(envs) <= 256:
        win_specs = win_specs[:3]
    return win_specs


def extract_sparse_event_edges(
    base_wk: np.ndarray,
    w_start: int,
    w_end: int,
    *,
    max_edges: int = 160,
) -> list[SparseEventEdge]:
    """Extract discrete pulse, drift-block, and step-edge events inside ``[w_start, w_end)``."""
    sub = np.asarray(base_wk[w_start:w_end], dtype=np.int32)
    W = int(sub.shape[0])
    if W < 6:
        return []
    edges: list[SparseEventEdge] = []

    def _find_coupled_up2(rel_t: int) -> int:
        for k in range(rel_t, min(W, rel_t + 8)):
            if int(sub[k, 0]) == 2:
                return k
        return -1

    # 1. Contiguous drift blocks (col 4)
    t = 1
    while t < W:
        if int(sub[t, 4]) != 0 and int(sub[t - 1, 4]) == 0:
            e = t + 1
            while e < W and int(sub[e, 4]) != 0:
                e += 1
            edges.append(SparseEventEdge(tick=t, end_tick=e, col=4, old_val=0, new_val=1, kind="block_drift", aux_tick=_find_coupled_up2(e)))
            t = e
        else:
            t += 1

    # 2. One-shot pulses (UP_RETAP, repeat_down, boost, exceed) & steering transitions
    for i in range(1, W - 1):
        if int(sub[i, 0]) == 2:
            edges.append(SparseEventEdge(tick=i, end_tick=i + 1, col=0, old_val=int(sub[i - 1, 0]), new_val=2, kind="pulse_up2"))
        for col, kind in ((2, "pulse_rdown"), (3, "pulse_rdown")):
            if int(sub[i, col]) == 2:
                edges.append(SparseEventEdge(tick=i, end_tick=i + 1, col=col, old_val=int(sub[i - 1, col]), new_val=2, kind=kind))
        for col, kind in ((5, "pulse_boost"), (6, "pulse_exceed")):
            vc = int(sub[i, col])
            pc = int(sub[i - 1, col])
            if vc in (2, 3) or (vc == 1 and pc == 0):
                edges.append(SparseEventEdge(tick=i, end_tick=i + 1, col=col, old_val=pc, new_val=vc, kind=kind))
        for col in (0, 1, 2, 3, 4):
            if col == 0 and (int(sub[i, 0]) == 2 or int(sub[i - 1, 0]) == 2):
                continue
            vc = 1 if int(sub[i, col]) != 0 else 0
            pc = 1 if int(sub[i - 1, col]) != 0 else 0
            if vc != pc:
                edges.append(SparseEventEdge(tick=i, end_tick=i + 1, col=col, old_val=pc, new_val=vc, kind="step_edge"))

    edges.sort(key=lambda ev: (ev.tick, ev.col))
    return edges[: max(1, int(max_edges))]


def apply_event_edge_shifts(
    sub_wk: np.ndarray,
    edge: SparseEventEdge,
    shift_ticks: int,
    *,
    prev_row: np.ndarray | None = None,
) -> np.ndarray:
    """Shift a sparse event/pulse/drift-block by ``shift_ticks`` while preserving ``#313`` invariants."""
    out = np.asarray(sub_wk, dtype=np.int32).copy()
    W = int(out.shape[0])
    dt = int(shift_ticks)
    if dt == 0 or W < 4:
        return sanitize_want_keys_sub(out, prev_row=prev_row)

    new_t = max(1, min(W - 2, int(edge.tick) + dt))
    if edge.kind.startswith("pulse_"):
        fill_val = 1 if edge.col in (0, 2, 3) else 0
        out[edge.tick, edge.col] = fill_val
        out[new_t, edge.col] = edge.new_val
    elif edge.kind == "block_drift":
        dur = max(1, int(edge.end_tick) - int(edge.tick))
        new_end = min(W - 1, new_t + dur)
        out[edge.tick : edge.end_tick, 4] = 0
        out[new_t:new_end, 4] = 1
        if edge.aux_tick >= 0 and edge.aux_tick < W:
            out[edge.aux_tick, 0] = 1
            new_aux = min(W - 1, max(1, edge.aux_tick + dt))
            out[new_aux, 0] = 2
    elif edge.kind == "step_edge":
        if dt < 0:
            out[new_t : edge.tick, edge.col] = edge.new_val
        else:
            out[edge.tick : new_t, edge.col] = edge.old_val
    return sanitize_want_keys_sub(out, prev_row=prev_row)


def compute_pure_kin_handoff_gain_ms(
    seed_time_ms: float,
    cand_time_ms: float,
    *,
    min_gain_ms: float = 15.0,
    stitch_gain_ms: float | None = None,
) -> tuple[float, bool]:
    """Evaluate window handoff admission via ``max(kin_gain_ms, stitch_gain_ms) >= min_gain_ms``."""
    kin_gain = float(seed_time_ms) - float(cand_time_ms)
    best_handoff_gain_ms = max(kin_gain, float(stitch_gain_ms)) if stitch_gain_ms is not None else kin_gain
    return best_handoff_gain_ms, bool(best_handoff_gain_ms >= float(min_gain_ms))


def save_window_handoff_npz(
    out_dir: str | Path,
    *,
    prefix_wk: np.ndarray,
    w_start: int,
    w_end: int,
    gain_ms: float,
    seed_race_ms: int,
    source: str = "window_optimizer",
    exit_obs: np.ndarray | None = None,
    extra_meta: Mapping[str, Any] | None = None,
) -> Path:
    """Persist a STRICT Scheme-A ``v205-window-handoff-v1`` ``.npz`` prefix candidate for ``HandoffCasher``."""
    d = Path(out_dir)
    assert_scheme_a_clean(d, source)
    d.mkdir(parents=True, exist_ok=True)
    clean_pre = sanitize_want_keys_sub(np.asarray(prefix_wk[: int(w_end)], dtype=np.int32))
    sha = compute_wk_sha256(clean_pre)[:12]
    fname = f"handoff_{source}_t{int(w_start):05d}_{int(w_end):05d}_g{int(round(gain_ms)):+05d}ms_{sha}.npz"
    out_p = d / fname
    meta = {
        "schema": HANDOFF_SCHEMA,
        "source": str(source),
        "w_start": int(w_start),
        "w_end": int(clean_pre.shape[0]),
        "stage1_gain_ms": float(gain_ms),
        "seed_race_ms": int(seed_race_ms),
        "prefix_sha256": compute_wk_sha256(clean_pre),
        "created_utc": _utc_now(),
        **(dict(extra_meta) if extra_meta else {}),
    }
    payload: dict[str, Any] = {
        "prefix_wk": clean_pre.astype(np.uint8),
        "meta_json": np.array(json.dumps(meta, ensure_ascii=False)),
    }
    if exit_obs is not None:
        payload["exit_obs"] = np.asarray(exit_obs, dtype=np.float32)
    np.savez_compressed(out_p, **payload)
    return out_p


class WindowOptimizer:
    """Unified sliding-window & sparse event-edge optimizer on ``KartCudaEngine``."""

    def __init__(
        self,
        engine: KartCudaEngine | None = None,
        *,
        max_wall_ticks: int = 24,
        max_wall_drop_kmh: float = 5.0,
        max_wall_drop: float | None = None,
        min_spd_kmh: float = 185.0,
        handoff_min_gain_ms: float = 15.0,
    ) -> None:
        self.engine = engine
        self.max_wall_ticks = int(max_wall_ticks)
        self.max_wall_drop_kmh = float(max_wall_drop_kmh if max_wall_drop is None else max_wall_drop)
        self.max_wall_drop = self.max_wall_drop_kmh
        self.min_spd_kmh = float(min_spd_kmh)
        self.handoff_min_gain_ms = float(handoff_min_gain_ms)
        self.device = engine.device if engine is not None else torch.device("cpu")
        self.envs = engine.envs if engine is not None else 512

    def replay_and_profile(self, wk: np.ndarray) -> dict[str, Any]:
        if self.engine is None:
            raise RuntimeError("WindowOptimizer.replay_and_profile requires an attached KartCudaEngine.")
        return self.engine.profile_trajectory(wk).as_legacy_dict()

    def _restore_window_start_state(self, base_prof: Mapping[str, Any], w_start: int, n_eff: int) -> None:
        assert self.engine is not None
        B = self.engine.envs
        ws = max(0, int(w_start))
        snap_map = base_prof.get("snap_tick_to_row") or {}
        snaps_bank = base_prof.get("snaps_bank")

        snap_t = -1
        if snaps_bank is not None and snap_map:
            le_ticks = [int(t) for t in snap_map.keys() if int(t) <= ws]
            if le_ticks:
                snap_t = max(le_ticks)

        if snap_t >= 0 and snaps_bank is not None:
            row_idx = int(snap_map[snap_t])
            if hasattr(snaps_bank, "restore"):
                snaps_bank.restore(row_idx)
            elif isinstance(snaps_bank, torch.Tensor):
                src = torch.full((B,), row_idx, dtype=torch.long, device=self.engine.device)
                dst = torch.arange(B, dtype=torch.long, device=self.engine.device)
                orch = getattr(self.engine, "orchestrator", None)
                orch_sb = getattr(orch, "snapshot_bank", None) if orch is not None else None
                orch_matches = (
                    orch is not None
                    and hasattr(orch, "restore_snapshot")
                    and (
                        orch_sb is None
                        or (snaps_bank.ndim == 2 and int(snaps_bank.shape[1]) == int(getattr(orch_sb, "row_u32", -1)))
                    )
                )
                if orch_matches:
                    orch.restore_snapshot(snaps_bank, src_indices=src, dst_indices=dst)
                elif self.engine.snapshots.uses_flat_bank:
                    self.engine.vec_env.restore_from_bank(snaps_bank, src_indices=src, dst_indices=dst)
                else:
                    self.engine.reset(force_official=True)
                    snap_t = 0
            else:
                self.engine.reset(force_official=True)
                snap_t = 0
        else:
            self.engine.reset(force_official=True)
            snap_t = 0

        if snap_t < ws and "wk" in base_prof:
            base_wk = np.asarray(base_prof["wk"], dtype=np.uint8)
            rem = ws - snap_t
            if rem > 0 and ws <= int(base_wk.shape[0]):
                catch_wk = np.zeros((rem, B, 7), dtype=np.uint8)
                catch_wk[:, :, 0] = 1
                catch_wk[:, :n_eff, :] = base_wk[snap_t:ws, None, :]
                catch_act = np.zeros((B,), dtype=np.int32)
                catch_act[:n_eff] = 1
                self.engine.rollout_batch_8ms(
                    catch_wk,
                    active_mask=catch_act,
                    start_tick=int(snap_t),
                    solver_fast=True,
                    deactivate_done=False,
                )

    def rollout_candidates_gpu(
        self,
        *,
        base_prof: Mapping[str, Any],
        w_start: int,
        cand_list_wk: Sequence[np.ndarray],
        to_finish: bool = True,
    ) -> dict[str, torch.Tensor]:
        """Evaluate a batch of window ``want_keys`` candidates starting from ``w_start`` snapshot."""
        if self.engine is None:
            raise RuntimeError("WindowOptimizer.rollout_candidates_gpu requires an attached KartCudaEngine.")
        n_cands = len(cand_list_wk)
        B = self.engine.envs
        n_eff = min(n_cands, B)
        self._restore_window_start_state(base_prof, int(w_start), n_eff)

        K = max(int(c.shape[0]) for c in cand_list_wk)
        wk_batch = np.zeros((K, B, 7), dtype=np.uint8)
        wk_batch[:, :, 0] = 1
        act_mask = np.zeros((B,), dtype=np.int32)
        for i in range(n_eff):
            ci = np.asarray(cand_list_wk[i], dtype=np.uint8)
            wk_batch[: ci.shape[0], i, :] = ci
            act_mask[i] = 1

        telem = self.engine.rollout_batch_8ms(
            wk_batch,
            active_mask=act_mask,
            start_tick=int(w_start),
            solver_fast=True,
            deactivate_done=bool(to_finish),
        )
        pk = torch.zeros((n_eff, 8), dtype=torch.float32, device=self.engine.device)
        clean_m = (
            (telem.rescues[:n_eff] == 0)
            & (telem.airborne_starts[:n_eff] == 0)
            & (telem.wall_ticks[:n_eff] <= int(self.max_wall_ticks))
            & (telem.max_wall_drop_kmh[:n_eff] <= float(self.max_wall_drop))
            & ((telem.speed_kmh[:n_eff] / 3.6) <= float(MAX_PHYSICAL_EXIT_SPEED_MPS))
        )
        pk[:, 0] = telem.prog_m[:n_eff]
        pk[:, 1] = telem.speed_kmh[:n_eff]
        pk[:, 2] = telem.rdown_ticks[:n_eff].to(torch.float32)
        pk[:, 3] = clean_m.to(torch.float32)
        pk[:, 4] = (clean_m & telem.finished[:n_eff]).to(torch.float32)
        pk[:, 5] = telem.heavy_slams[:n_eff].to(torch.float32)
        pk[:, 6] = telem.effective_ms[:n_eff]
        pk[:, 7] = telem.finish_tick[:n_eff].clamp_min(0).to(torch.float32)
        return {
            "packed": pk,
            "rec_wk_i8": torch.as_tensor(wk_batch[:, :n_eff, :], dtype=torch.int8, device=self.engine.device),
        }

    def eval_and_accept_micro_batch(
        self,
        best_prof: Mapping[str, Any],
        *,
        w_start: int,
        w_end: int,
        cand_list_wk: Sequence[np.ndarray],
        reac_overrides: Sequence[Mapping[str, Any]] | None = None,
        to_finish: bool = True,
        reactive_end_step: int = 0,
        handoff_dir: str | Path | None = None,
        handoff_source: str = "window_optimizer",
        seed_race_ms: int | None = None,
        max_handoffs_per_batch: int = 4,
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        """Evaluate micro-polish candidates and accept ONLY clean ``airborne_starts == 0`` winners.

        When ``to_finish=False`` (mid-track window/sector), ranks clean candidates at ``w_end`` by
        kinematic lead ``kin_gain_ms`` against ``best_prof``, exports top prefixes with
        ``kin_gain_ms >= handoff_min_gain_ms`` to ``handoff_dir`` via ``save_window_handoff_npz``,
        and additionally updates ``best_prof`` whenever open-loop stitch cleanly beats ``base_eff``.
        """
        _ = (reac_overrides, reactive_end_step)
        if not cand_list_wk:
            return None, {"accepted": False, "reason": "empty_batch", "handoffs": []}

        res = self.rollout_candidates_gpu(
            base_prof=best_prof,
            w_start=int(w_start),
            cand_list_wk=cand_list_wk,
            to_finish=bool(to_finish),
        )
        pk = res["packed"].detach().cpu().numpy()
        rec_wk = res["rec_wk_i8"].detach().cpu().numpy()
        base_eff = float(best_prof.get("effective_ms", best_prof.get("race_ms", 999999.0)))
        base_wk = np.asarray(best_prof["wk"], dtype=np.int32)
        eff_seed_rms = int(seed_race_ms if seed_race_ms is not None else best_prof.get("race_ms", 0))
        seed_min_spd = (
            float(best_prof["min_spd_after_launch"])
            if "min_spd_after_launch" in best_prof
            else float(self.min_spd_kmh)
        )
        eff_min_spd = min(float(self.min_spd_kmh), seed_min_spd * 0.98)
        exported_handoffs: list[str] = []

        if not bool(to_finish):
            prog_arr = np.asarray(best_prof.get("prog_m", []), dtype=np.float32).reshape(-1)
            spd_arr = np.asarray(best_prof.get("speed_kmh", []), dtype=np.float32).reshape(-1)
            we_idx = max(0, min(int(w_end) - 1, int(prog_arr.size) - 1)) if prog_arr.size > 0 else 0
            seed_prog_wend = float(prog_arr[we_idx]) if prog_arr.size > 0 else 0.0
            seed_spd_wend_mps = (float(spd_arr[min(we_idx, spd_arr.size - 1)]) / 3.6) if spd_arr.size > 0 else 50.0
            denom_mps = max(30.0, seed_spd_wend_mps)

            kin_gains = np.full((pk.shape[0],), -1e9, dtype=np.float64)
            for idx in range(pk.shape[0]):
                if pk[idx, 3] < 0.5 or pk[idx, 5] >= 0.5:
                    continue
                cand_prog = float(pk[idx, 0])
                cand_spd_mps = float(pk[idx, 1]) / 3.6
                if cand_spd_mps > float(MAX_PHYSICAL_EXIT_SPEED_MPS):
                    continue
                kin_gains[idx] = (
                    1000.0
                    * ((cand_prog - seed_prog_wend) + 0.20 * (cand_spd_mps - seed_spd_wend_mps))
                    / denom_mps
                )

            order = np.argsort(-kin_gains)
            prev_r = base_wk[int(w_start) - 1] if int(w_start) > 0 else None
            seg_len = min(int(rec_wk.shape[0]), max(1, int(w_end) - int(w_start)))

            # 1. Capture exit_obs & export top clean kinematic prefixes BEFORE replay_and_profile mutates vec_env
            export_slots: list[int] = []
            export_prefixes: list[np.ndarray] = []
            export_gains: list[float] = []
            for idx_i in order:
                idx = int(idx_i)
                kg = float(kin_gains[idx])
                if kg < float(self.handoff_min_gain_ms):
                    break
                seg = sanitize_want_keys_sub(rec_wk[:seg_len, idx, :].astype(np.int32), prev_row=prev_r)
                pre_cand = np.concatenate([base_wk[: int(w_start)], seg], axis=0)
                export_slots.append(idx)
                export_prefixes.append(pre_cand)
                export_gains.append(kg)
                if len(export_slots) >= max(1, int(max_handoffs_per_batch)):
                    break

            exported_slot_set: set[int] = set()
            if handoff_dir is not None and export_slots:
                exit_obs_list: list[Any] = [None] * len(export_slots)
                if self.engine is not None:
                    try:
                        ensure_webclone_sys_path(self.engine.webclone)
                        from v23_conservative_value import capture_exit_obs_123_from_env  # noqa: PLC0415

                        exit_obs_list = capture_exit_obs_123_from_env(
                            self.engine.vec_env,
                            export_slots,
                            prefix_wks=export_prefixes,
                        )
                    except Exception:  # noqa: BLE001
                        exit_obs_list = [None] * len(export_slots)
                for k_e, idx in enumerate(export_slots):
                    hp = save_window_handoff_npz(
                        handoff_dir,
                        prefix_wk=export_prefixes[k_e],
                        w_start=int(w_start),
                        w_end=int(export_prefixes[k_e].shape[0]),
                        gain_ms=export_gains[k_e],
                        seed_race_ms=eff_seed_rms,
                        source=handoff_source,
                        exit_obs=exit_obs_list[k_e] if k_e < len(exit_obs_list) else None,
                    )
                    exported_handoffs.append(str(hp))
                    exported_slot_set.add(idx)

            # Collect top clean sub-window elites for multi-generation evolutionary crossover
            elite_sub_wks: list[np.ndarray] = []
            for idx_i in order:
                idx = int(idx_i)
                if pk[idx, 3] < 0.5 or pk[idx, 5] >= 0.5:
                    continue
                seg_e = sanitize_want_keys_sub(rec_wk[:seg_len, idx, :].astype(np.int32), prev_row=prev_r)
                elite_sub_wks.append(seg_e)
                if len(elite_sub_wks) >= 12:
                    break

            # 2. Test open-loop stitch on top clean positive-lead candidates to promote immediate full-lap gains
            stitch_checked = 0
            for idx_i in order:
                idx = int(idx_i)
                kg = float(kin_gains[idx])
                if pk[idx, 3] < 0.5 or pk[idx, 5] >= 0.5 or kg <= 0.0:
                    break
                if stitch_checked >= 4:
                    break
                stitch_checked += 1

                seg = sanitize_want_keys_sub(rec_wk[:seg_len, idx, :].astype(np.int32), prev_row=prev_r)
                stitched = np.concatenate([base_wk[: int(w_start)], seg, base_wk[int(w_end) :]], axis=0)
                stitched[int(w_start) :] = sanitize_want_keys_sub(stitched[int(w_start) :], prev_row=prev_r)

                cand_prof = self.replay_and_profile(stitched)
                is_clean_ok = (
                    cand_prof.get("done") == "finished"
                    and int(cand_prof.get("rescues", 1)) == 0
                    and int(cand_prof.get("airborne_starts", 0)) == 0
                    and int(cand_prof.get("heavy_slams", 0)) == 0
                    and int(cand_prof.get("wall_ticks", 999)) <= int(self.max_wall_ticks)
                    and float(cand_prof.get("max_wall_drop", 999.0)) <= float(self.max_wall_drop)
                    and float(cand_prof.get("min_spd_after_launch", 0.0)) >= eff_min_spd
                    and float(cand_prof.get("effective_ms", 999999.0)) < base_eff - 1e-3
                )
                if is_clean_ok:
                    stitch_gain = float(base_eff) - float(cand_prof.get("effective_ms", base_eff))
                    best_gain, admit_ho = compute_pure_kin_handoff_gain_ms(
                        0.0,
                        -kg,
                        min_gain_ms=self.handoff_min_gain_ms,
                        stitch_gain_ms=stitch_gain,
                    )
                    if handoff_dir is not None and admit_ho and idx not in exported_slot_set:
                        pre_cand = np.concatenate([base_wk[: int(w_start)], seg], axis=0)
                        hp = save_window_handoff_npz(
                            handoff_dir,
                            prefix_wk=pre_cand,
                            w_start=int(w_start),
                            w_end=int(pre_cand.shape[0]),
                            gain_ms=best_gain,
                            seed_race_ms=eff_seed_rms,
                            source=handoff_source,
                        )
                        exported_handoffs.append(str(hp))
                    return cand_prof, {
                        "accepted": True,
                        "winner_idx": idx,
                        "new_race_ms": int(cand_prof["race_ms"]),
                        "new_effective_ms": float(cand_prof["effective_ms"]),
                        "kin_gain_ms": kg,
                        "handoffs": exported_handoffs,
                        "elite_sub_wks": elite_sub_wks,
                    }

            best_kin = float(np.max(kin_gains)) if kin_gains.size > 0 else -1e9
            return None, {
                "accepted": False,
                "reason": "handoff_exported" if exported_handoffs else "no_clean_improvement",
                "best_kin_gain_ms": best_kin if best_kin > -1e8 else 0.0,
                "handoffs": exported_handoffs,
                "elite_sub_wks": elite_sub_wks,
            }

        order = np.argsort(pk[:, 6])
        elite_fin_subs: list[np.ndarray] = []
        for idx_i in order:
            idx = int(idx_i)
            if pk[idx, 3] < 0.5 or pk[idx, 5] >= 0.5:
                continue
            if to_finish and pk[idx, 4] < 0.5:
                continue
            elite_fin_subs.append(
                sanitize_want_keys_sub(rec_wk[:, idx, :].astype(np.int32), prev_row=base_wk[int(w_start) - 1] if int(w_start) > 0 else None)
            )
            if len(elite_fin_subs) >= 12:
                break

        for idx_i in order:
            idx = int(idx_i)
            if pk[idx, 3] < 0.5:
                continue
            if to_finish and pk[idx, 4] < 0.5:
                continue
            if float(pk[idx, 6]) >= base_eff - 1e-3:
                continue

            seg = rec_wk[:, idx, :].astype(np.int32)
            stitched = np.concatenate([base_wk[: int(w_start)], seg, base_wk[int(w_end) :]], axis=0)
            prev_r = base_wk[int(w_start) - 1] if int(w_start) > 0 else None
            stitched[int(w_start) :] = sanitize_want_keys_sub(stitched[int(w_start) :], prev_row=prev_r)

            cand_prof = self.replay_and_profile(stitched)
            is_clean_ok = (
                cand_prof.get("done") == "finished"
                and int(cand_prof.get("rescues", 1)) == 0
                and int(cand_prof.get("airborne_starts", 0)) == 0
                and int(cand_prof.get("heavy_slams", 0)) == 0
                and int(cand_prof.get("wall_ticks", 999)) <= int(self.max_wall_ticks)
                and float(cand_prof.get("max_wall_drop", 999.0)) <= float(self.max_wall_drop)
                and float(cand_prof.get("min_spd_after_launch", 0.0)) >= eff_min_spd
                and float(cand_prof.get("effective_ms", 999999.0)) < base_eff
            )
            if is_clean_ok:
                stitch_gain = float(base_eff) - float(cand_prof.get("effective_ms", base_eff))
                if handoff_dir is not None and stitch_gain >= float(self.handoff_min_gain_ms):
                    we_cap = min(int(cand_prof["wk"].shape[0]), int(w_end))
                    hp = save_window_handoff_npz(
                        handoff_dir,
                        prefix_wk=np.asarray(cand_prof["wk"], dtype=np.int32)[:we_cap],
                        w_start=int(w_start),
                        w_end=we_cap,
                        gain_ms=stitch_gain,
                        seed_race_ms=eff_seed_rms,
                        source=handoff_source,
                    )
                    exported_handoffs.append(str(hp))
                return cand_prof, {
                    "accepted": True,
                    "winner_idx": idx,
                    "new_race_ms": int(cand_prof["race_ms"]),
                    "new_effective_ms": float(cand_prof["effective_ms"]),
                    "handoffs": exported_handoffs,
                    "elite_sub_wks": elite_fin_subs,
                }
        return None, {
            "accepted": False,
            "reason": "no_clean_improvement",
            "handoffs": exported_handoffs,
            "elite_sub_wks": elite_fin_subs,
        }

    _eval_and_accept_micro_batch = eval_and_accept_micro_batch

    @staticmethod
    def build_combinatorial_edge_candidates(
        sub: np.ndarray,
        edges: Sequence[SparseEventEdge],
        *,
        shifts: Sequence[int] = (-4, -2, -1, 1, 2, 4),
        max_candidates: int = 2048,
        prev_row: np.ndarray | None = None,
        elite_subs: Sequence[np.ndarray] | None = None,
        rng: np.random.Generator | None = None,
    ) -> list[np.ndarray]:
        """Generate deduplicated single + pairwise + multi-edge + evolutionary crossover candidates up to ``max_candidates``."""
        cap = max(1, int(max_candidates))
        sub_i32 = np.asarray(sub, dtype=np.int32)
        W = int(sub_i32.shape[0])
        cands: list[np.ndarray] = [sub_i32.copy()]
        seen: set[bytes] = {cands[0].tobytes()}

        def _try_add(arr: np.ndarray) -> bool:
            if len(cands) >= cap:
                return False
            clean = sanitize_want_keys_sub(arr, prev_row=prev_row)
            sig = clean.tobytes()
            if sig in seen:
                return False
            seen.add(sig)
            cands.append(clean)
            return True

        has_drag = bool(np.any(sub_i32[:, 1] != 0) or np.any(sub_i32[:, 0] == 0))
        if has_drag and len(cands) < cap:
            bang = sub_i32.copy()
            bang[:, 1] = 0
            bang[:, 0] = np.maximum(bang[:, 0], 1)
            _try_add(bang)

        nz_shifts = [int(s) for s in shifts if int(s) != 0]
        if not nz_shifts:
            nz_shifts = [-2, -1, 1, 2]
        n_e = len(edges)
        gen_rng = rng if rng is not None else np.random.default_rng(1903 + W)

        # 1. Single-edge shifts (full coverage of base shifts + fine ±3, ±6 extensions)
        ext_shifts = list(dict.fromkeys(nz_shifts + [-6, -3, 3, 6]))
        for sh in ext_shifts:
            for ev in edges:
                if len(cands) >= cap:
                    break
                _try_add(apply_event_edge_shifts(sub_i32, ev, int(sh), prev_row=prev_row))
            if len(cands) >= cap:
                break

        # 2. Evolutionary 1-point & 2-point crossover across top surviving elites (Gen >= 1)
        valid_elites = [np.asarray(e, dtype=np.int32) for e in (elite_subs or ()) if np.asarray(e).shape == sub_i32.shape]
        if len(valid_elites) >= 2 and len(cands) < cap:
            cut_pts = sorted({int(ev.tick) for ev in edges if 2 <= int(ev.tick) <= W - 2})
            if not cut_pts and W >= 8:
                cut_pts = [W // 4, W // 2, (3 * W) // 4]
            for i in range(len(valid_elites)):
                for j in range(i + 1, len(valid_elites)):
                    if len(cands) >= cap:
                        break
                    p1, p2 = valid_elites[i], valid_elites[j]
                    for cp in cut_pts[:6]:
                        child_a = np.concatenate([p1[:cp], p2[cp:]], axis=0)
                        _try_add(child_a)
                        child_b = np.concatenate([p2[:cp], p1[cp:]], axis=0)
                        _try_add(child_b)
                        if len(cands) >= cap:
                            break
                    if len(cut_pts) >= 2 and len(cands) < cap:
                        c1 = cut_pts[0]
                        c2 = cut_pts[-1]
                        if c2 > c1:
                            ch2 = p1.copy()
                            ch2[c1:c2] = p2[c1:c2]
                            _try_add(ch2)
                if len(cands) >= cap:
                    break

        # 3. Pairwise simultaneous edge shifts (captures coupled entry/apex/exit interactions)
        if n_e >= 2 and len(cands) < cap:
            pair_shifts = nz_shifts[:4]
            max_pair_e = min(n_e, 24)
            for i in range(max_pair_e):
                ev_i = edges[i]
                for j in range(i + 1, max_pair_e):
                    ev_j = edges[j]
                    if abs(int(ev_j.tick) - int(ev_i.tick)) < 3 and ev_i.col == ev_j.col:
                        continue
                    for si in pair_shifts:
                        tmp = apply_event_edge_shifts(sub_i32, ev_i, si, prev_row=prev_row)
                        for sj in pair_shifts:
                            if len(cands) >= cap:
                                break
                            _try_add(apply_event_edge_shifts(tmp, ev_j, sj, prev_row=prev_row))
                        if len(cands) >= cap:
                            break
                    if len(cands) >= cap:
                        break
                if len(cands) >= cap:
                    break

        # 4. Stochastic 3..5-way combinatorial edge shifts + elite mutations to saturate B slots
        if n_e >= 2 and len(cands) < cap:
            pool_bases = [sub_i32] + valid_elites[:6]
            max_trials = max(64, (cap - len(cands)) * 3)
            for _ in range(max_trials):
                if len(cands) >= cap:
                    break
                base_pick = pool_bases[int(gen_rng.integers(0, len(pool_bases)))]
                k_mut = int(gen_rng.integers(2, min(n_e, 5) + 1))
                chosen_idxs = gen_rng.choice(n_e, size=k_mut, replace=False)
                cur = base_pick.copy()
                for ei in chosen_idxs:
                    sh = int(ext_shifts[int(gen_rng.integers(0, len(ext_shifts)))])
                    cur = apply_event_edge_shifts(cur, edges[int(ei)], sh, prev_row=prev_row)
                _try_add(cur)

        return cands

    def run_event_edge_timing_polish(
        self,
        cur_prof: Mapping[str, Any],
        *,
        window_ticks: int = 800,
        max_windows: int = 0,
        shifts: Sequence[int] = (-4, -2, -1, 1, 2, 4),
        start_tick_min: int = 0,
        end_tick_max: int = 0,
        handoff_dir: str | Path | None = None,
        seed_race_ms: int | None = None,
        handoffs_out: list[str] | None = None,
        evo_generations: int = 2,
    ) -> dict[str, Any]:
        """Sweep combinatorial multi-edge shifts & evolutionary crossover inside ``[start_tick_min, end_tick_max]``."""
        best = dict(cur_prof)
        eff_seed_rms = int(seed_race_ms if seed_race_ms is not None else best.get("race_ms", 0))
        specs = build_edge_polish_window_specs(
            int(best["ticks"]),
            window_ticks=int(window_ticks),
            max_windows=int(max_windows),
            envs=int(self.envs),
            start_tick_min=int(start_tick_min),
            end_tick_max=int(end_tick_max),
        )
        n_gens = max(1, int(evo_generations))
        for ws, we, is_fin in specs:
            elites: list[np.ndarray] = []
            for gen_idx in range(n_gens):
                base_wk = np.asarray(best["wk"], dtype=np.int32)
                we_eff = min(int(base_wk.shape[0]), int(we))
                if we_eff - ws < 4:
                    break
                sub = base_wk[ws:we_eff]
                prev_r = base_wk[ws - 1] if ws > 0 else None
                edges = extract_sparse_event_edges(base_wk, ws, we_eff)
                has_drag = bool(np.any(sub[:, 1] != 0) or np.any(sub[:, 0] == 0))
                if not edges and not has_drag:
                    break
                cands = self.build_combinatorial_edge_candidates(
                    sub,
                    edges,
                    shifts=shifts,
                    max_candidates=int(self.envs),
                    prev_row=prev_r,
                    elite_subs=elites if gen_idx > 0 else None,
                    rng=np.random.default_rng(1903 + ws * 31 + gen_idx * 997),
                )
                if len(cands) <= 1:
                    break
                tail = base_wk[we_eff:]
                full_cands = [np.concatenate([c, tail], axis=0) if is_fin and tail.shape[0] > 0 else c for c in cands]
                upd, st = self.eval_and_accept_micro_batch(
                    best,
                    w_start=ws,
                    w_end=int(best["ticks"]) if is_fin else we_eff,
                    cand_list_wk=full_cands,
                    to_finish=is_fin,
                    handoff_dir=handoff_dir,
                    handoff_source="window_optimizer",
                    seed_race_ms=eff_seed_rms,
                )
                if handoffs_out is not None and st.get("handoffs"):
                    handoffs_out.extend(st["handoffs"])
                raw_elites = st.get("elite_sub_wks") or []
                elites = [e[: (we_eff - ws)] for e in raw_elites if isinstance(e, np.ndarray) and e.shape[0] >= (we_eff - ws)]
                if upd is not None and st.get("accepted"):
                    best = upd
                elif len(edges) < 2 or not elites:
                    break
        return best

    def run(
        self,
        seed_json: str | Path,
        *,
        out_json: str | Path,
        handoff_dir: str | Path | None = None,
        window_ticks: int = 800,
        max_windows: int = 0,
        micro_polish: bool = True,
        start_tick_min: int = 0,
        end_tick_max: int = 0,
        verify_js: bool = False,
        base_prof: TrajectoryProfile | None = None,
    ) -> dict[str, Any]:
        """Run complete window + event-edge optimization pass on ``seed_json``."""
        assert_scheme_a_clean(seed_json, out_json, handoff_dir)
        if base_prof is not None:
            prof = base_prof.as_legacy_dict()
        else:
            seed_wk, _ = load_seed_want_keys(seed_json, strict=True)
            prof = self.replay_and_profile(seed_wk)
        init_ms = int(prof["race_ms"])
        handoffs_written: list[str] = []
        if micro_polish:
            prof = self.run_event_edge_timing_polish(
                prof,
                window_ticks=window_ticks,
                max_windows=max_windows,
                start_tick_min=start_tick_min,
                end_tick_max=end_tick_max,
                handoff_dir=handoff_dir,
                seed_race_ms=init_ms,
                handoffs_out=handoffs_written,
            )

        assert self.engine is not None
        out_p = export_8ms_fingering_json(
            out_json,
            prof["wk"],
            resolved=self.engine.resolved,
            race_ms=int(prof["race_ms"]),
            airborne_starts=int(prof["airborne_starts"]),
            wall_ticks=int(prof["wall_ticks"]),
            rescues=int(prof["rescues"]),
            heavy_slams=int(prof.get("heavy_slams", 0)),
            source="gpu_engine_window_optimizer",
        )
        gate_res: TripleAdmissionResult | None = None
        if verify_js:
            gate_res = self.engine.verify_trajectory(out_p, max_wall_ticks=self.max_wall_ticks)
            if not gate_res.passed:
                raise RuntimeError(f"WindowOptimizer Triple Admission Gate failed: {gate_res.reason}")

        gain_ms = float(init_ms - int(prof["race_ms"]))
        if (
            handoff_dir is not None
            and not handoffs_written
            and gain_ms >= self.handoff_min_gain_ms
            and int(prof["airborne_starts"]) == 0
        ):
            we_eff = int(end_tick_max) if int(end_tick_max) > 0 else int(prof["ticks"])
            hp = save_window_handoff_npz(
                handoff_dir,
                prefix_wk=prof["wk"],
                w_start=int(start_tick_min),
                w_end=min(int(prof["ticks"]), we_eff),
                gain_ms=gain_ms,
                seed_race_ms=init_ms,
            )
            handoffs_written.append(str(hp))
        handoff_saved: str | None = handoffs_written[0] if handoffs_written else None

        return {
            "seed_race_ms": init_ms,
            "final_race_ms": int(prof["race_ms"]),
            "gain_ms": gain_ms,
            "airborne_starts": int(prof["airborne_starts"]),
            "wall_ticks": int(prof["wall_ticks"]),
            "rescues": int(prof["rescues"]),
            "out_json": str(out_p),
            "handoff_npz": handoff_saved,
            "handoffs": handoffs_written,
            "js_zero_ulp": bool(gate_res.js_zero_ulp) if gate_res is not None else None,
        }


# ---------------------------------------------------------------------------
# 2. Receding-Horizon Macro Beam Search (MacroBeamSearcher)
# ---------------------------------------------------------------------------
def compute_earliest_diff_tick(cand_wk: np.ndarray, seed_wk: np.ndarray) -> int:
    a = np.asarray(cand_wk, dtype=np.int32)
    b = np.asarray(seed_wk, dtype=np.int32)
    n = min(int(a.shape[0]), int(b.shape[0]))
    diffs = np.flatnonzero(np.any(a[:n] != b[:n], axis=1))
    return int(diffs[0]) if diffs.size > 0 else n


def qualifies_for_skeleton_export(
    *,
    cand_race_ms: int,
    cand_ps2_ticks: int,
    cand_rdown_ticks: int,
    cand_wall_ticks: int,
    cand_max_wall_drop_kmh: float = 0.0,
    cand_rescues: int,
    seed_race_ms: int,
    seed_ps2_ticks: int,
    seed_rdown_ticks: int,
    max_slack_ms: float = 150.0,
    is_new_pb: bool = False,
    earliest_diff_tick: int | None = None,
    total_ticks: int | None = None,
    min_tail_margin_ticks: int = 800,
    max_wall_ticks: int = 24,
    max_wall_drop_kmh: float = 5.0,
) -> bool:
    """Admit high-mechanism clean (``wall==0, rescues==0``) skeletons within ``max_slack_ms`` of PB."""
    if (is_new_pb or int(cand_wall_ticks) > int(max_wall_ticks)
            or float(cand_max_wall_drop_kmh) > float(max_wall_drop_kmh)
            or int(cand_rescues) != 0 or int(cand_race_ms) <= 0):
        return False
    if float(cand_race_ms - seed_race_ms) > float(max_slack_ms):
        return False
    if earliest_diff_tick is not None and total_ticks is not None:
        if int(total_ticks) - int(earliest_diff_tick) < int(min_tail_margin_ticks):
            return False
    cand_mech = int(cand_ps2_ticks) + 3 * int(cand_rdown_ticks)
    seed_mech = int(seed_ps2_ticks) + 3 * int(seed_rdown_ticks)
    return cand_mech > seed_mech + 15


def decide_finisher_detailed_profiles(
    batch_profs: Sequence[Mapping[str, Any]],
    *,
    seed_race_ms: float,
    seed_eff_ms: float,
    seed_ps2_ticks: int,
    seed_rdown_ticks: int,
    best_finished_eff: float,
    best_mech_score: float,
    max_wall_ticks: int,
    max_wall_drop: float,
    batch_max_wall_drop: Sequence[float] | None = None,
    skeleton_out_dir: str = "",
    skeleton_max_slack_ms: float = 150.0,
    emit_tie_json: bool = False,
    seed_wk: np.ndarray | None = None,
    min_tail_margin_ticks: int = 800,
) -> dict[str, Any]:
    """Select at most 2 clean ``airborne_starts == 0`` finishers for detailed replay."""
    best_fast_idx: int | None = None
    best_fast_eff = float(best_finished_eff)
    best_fast_is_pb = False
    best_mech_idx: int | None = None
    best_mech_sc = float(best_mech_score)
    has_seed = float(seed_race_ms) > 0.0
    want_skel = bool(str(skeleton_out_dir or "").strip()) and has_seed
    wall_drops = np.zeros((len(batch_profs),), dtype=np.float32) if batch_max_wall_drop is None else np.asarray(batch_max_wall_drop, dtype=np.float32).reshape(-1)

    for idx, prof in enumerate(batch_profs):
        if (
            prof.get("done") != "finished"
            or int(prof.get("rescues", 1)) != 0
            or int(prof.get("airborne_starts", 0)) != 0
        ):
            continue
        w_t = int(prof.get("wall_ticks", 999))
        w_d = float(prof.get("max_wall_drop", 999.0))
        r_ms = int(prof.get("race_ms", 0))
        e_ms = float(prof.get("effective_ms", 999999.0))
        if w_t <= int(max_wall_ticks) and w_d <= float(max_wall_drop) and int(prof.get("heavy_slams", 0)) == 0 and e_ms < best_fast_eff:
            best_fast_eff = e_ms
            best_fast_idx = idx
            best_fast_is_pb = (not has_seed) or (r_ms < int(round(seed_race_ms))) or (e_ms < float(seed_eff_ms) - 0.12)

    if want_skel:
        for idx, prof in enumerate(batch_profs):
            if (
                prof.get("done") != "finished"
                or int(prof.get("rescues", 1)) != 0
                or int(prof.get("airborne_starts", 0)) != 0
            ):
                continue
            w_t = int(prof.get("wall_ticks", 999))
            w_d = float(prof.get("max_wall_drop", 999.0))
            if w_t > int(max_wall_ticks) or w_d > float(max_wall_drop) or int(prof.get("heavy_slams", 0)) != 0:
                continue
            is_pb_i = bool(best_fast_idx == idx and best_fast_is_pb)
            ed_tick: int | None = None
            tot_t: int | None = None
            if seed_wk is not None and prof.get("wk") is not None:
                ed_tick = compute_earliest_diff_tick(prof["wk"], seed_wk)
                tot_t = int(prof.get("ticks") or len(prof["wk"]))
            if not qualifies_for_skeleton_export(
                cand_race_ms=int(prof.get("race_ms", 0)),
                cand_ps2_ticks=int(prof.get("ps2_ticks", 0)),
                cand_rdown_ticks=int(prof.get("rdown_ticks", 0)),
                cand_wall_ticks=w_t,
                cand_max_wall_drop_kmh=float(prof.get("max_wall_drop_kmh", prof.get("max_wall_drop", wall_drops[idx] if idx < len(wall_drops) else 0.0))),
                cand_rescues=int(prof.get("rescues", 0)),
                seed_race_ms=int(round(seed_race_ms)),
                seed_ps2_ticks=int(seed_ps2_ticks),
                seed_rdown_ticks=int(seed_rdown_ticks),
                max_slack_ms=float(skeleton_max_slack_ms),
                is_new_pb=is_pb_i,
                earliest_diff_tick=ed_tick,
                total_ticks=tot_t,
                min_tail_margin_ticks=int(min_tail_margin_ticks),
                max_wall_ticks=int(max_wall_ticks), max_wall_drop_kmh=float(max_wall_drop),
            ):
                continue
            m_sc = float(int(prof.get("ps2_ticks", 0)) + 3 * int(prof.get("rdown_ticks", 0)))
            if m_sc > best_mech_sc:
                best_mech_sc = m_sc
                best_mech_idx = idx

    best_fast_needs_detail = bool(best_fast_idx is not None and (best_fast_is_pb or bool(emit_tie_json)))
    need_detailed: list[int] = []
    if best_fast_needs_detail and best_fast_idx is not None:
        need_detailed.append(best_fast_idx)
    if best_mech_idx is not None and best_mech_idx not in need_detailed:
        need_detailed.append(best_mech_idx)

    return {
        "best_fast_idx": best_fast_idx,
        "best_fast_is_pb": best_fast_is_pb,
        "best_fast_needs_detail": best_fast_needs_detail,
        "best_mech_idx": best_mech_idx,
        "need_detailed_idxs": need_detailed,
    }


class MacroBeamSearcher:
    """Receding-horizon 29-primitive macro beam searcher built on ``KartCudaEngine``."""

    def __init__(
        self,
        engine: KartCudaEngine | None = None,
        *,
        segment_ticks: int = 40,
        beam_width: int = 64,
        max_wall_ticks: int = 24,
        max_wall_drop_kmh: float = 5.0,
        min_exceed: float = 20.0,
    ) -> None:
        self.engine = engine
        self.env = engine.vec_env if engine is not None else None
        self.segment_ticks = max(8, int(segment_ticks))
        self.beam_width = max(1, int(beam_width))
        self.max_wall_ticks = int(max_wall_ticks)
        self.max_wall_drop_kmh = float(max_wall_drop_kmh)
        self.max_wall_drop = self.max_wall_drop_kmh
        self.min_exceed = float(min_exceed)
        self.finish_line_prog = engine.finish_line_prog_m if engine is not None else 7000.0
        dev = engine.device if engine is not None else torch.device("cpu")
        self._kuaila_slip_lut = torch.as_tensor(DEFAULT_KUAILA_SLIP_LUT, device=dev, dtype=torch.float32)
        self.seed_wk_gpu: torch.Tensor | None = None

    def _compute_macro_want_keys_gpu(self, **kwargs: Any) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        return compute_macro_want_keys_gpu(
            self.env,
            finish_line_prog=self.finish_line_prog,
            min_exceed=self.min_exceed,
            kuaila_slip_lut=self._kuaila_slip_lut,
            seed_wk_gpu=self.seed_wk_gpu,
            **kwargs,
        )

    def build_macro_cfg_batch(
        self,
        n_envs: int,
        *,
        has_seed: bool,
        rng: np.random.Generator,
        device: torch.device,
    ) -> torch.Tensor:
        """Build ``(B, 10)`` macro configuration matrix matching ``macro_step.cuh`` / ``V19_MACRO_CFG_DIM == 10``.

        Column schema:
        ``[0: macro_id, 1: cfg_slip, 2: rlink_en, 3: rlink_b44, 4: dual_en,
           5: ov_id, 6: k_period, 7: retap_tick, 8: seg_len, 9: fin_burn_dist]``.
        """
        B = int(n_envs)
        cfg = np.zeros((B, 10), dtype=np.float32)
        pool = list(range(N_ALL_MACROS)) if has_seed else list(range(N_CORE_MACROS + 1)) + [27, 28]
        m1 = rng.choice(pool, size=B)
        if has_seed:
            m1[0] = M_SEED_HINT
        else:
            m1[0] = M_GATE_TRACK
        is_non_seed = (m1 != M_SEED_HINT).astype(np.float32)
        cfg[:, 0] = m1
        cfg[:, 1] = rng.choice([0.0, 0.36, 0.42, 0.48, 0.56, 0.68, 0.88], size=B).astype(np.float32) * is_non_seed
        cfg[:, 2] = is_non_seed
        cfg[:, 3] = rng.choice([0.025, 0.035, 0.045, 0.060], size=B).astype(np.float32)
        cfg[:, 4] = is_non_seed
        cfg[:, 5] = rng.choice([OV_KEEP, OV_NITRO, OV_EXCEED, OV_BOTH], size=B).astype(np.float32) * is_non_seed
        cfg[:, 6] = rng.choice([2, 3, 4], size=B).astype(np.float32)
        cfg[:, 7] = 0.0
        cfg[:, 8] = float(self.segment_ticks)
        cfg[:, 9] = rng.choice([0.0, 180.0, 260.0, 340.0], size=B).astype(np.float32) * is_non_seed
        cfg[0, 1] = 0.0
        cfg[0, 2] = 0.0 if has_seed else 1.0
        cfg[0, 3] = 0.045
        cfg[0, 4] = 0.0 if has_seed else 1.0
        cfg[0, 5] = float(OV_KEEP)
        cfg[0, 6] = 2.0
        cfg[0, 7] = 0.0
        cfg[0, 8] = float(self.segment_ticks)
        cfg[0, 9] = 0.0
        joint = build_joint_rlink_kuaila_candidates(ddir=1, enable=True) + build_joint_rlink_kuaila_candidates(ddir=-1, enable=True)
        if B > 1 and joint:
            n_joint = min(B - 1, max(1, B // 8))
            for i in range(n_joint):
                family = joint[i % len(joint)]
                row = i + 1
                cfg[row, 0] = float(family["rlink_macro"])
                cfg[row, 1] = 0.42 if (i % 2 == 0) else 0.52
                cfg[row, 2] = 1.0
                cfg[row, 3] = 0.045
                cfg[row, 4] = 1.0
                cfg[row, 5] = float(OV_NITRO if family["first_nitro"] else OV_KEEP)
                cfg[row, 6] = float(family["repeat_duty"])
                cfg[row, 7] = 0.0
                cfg[row, 8] = float(self.segment_ticks)
                cfg[row, 9] = 280.0
        return torch.as_tensor(cfg, device=device, dtype=torch.float32)

    def run(
        self,
        *,
        out_dir: str | Path,
        seed_json: str | Path | None = None,
        max_steps: int = 320,
        verify_js: bool = False,
        seed: int = 1901,
    ) -> dict[str, Any]:
        """Execute receding-horizon macro beam search with ``SnapshotPool`` scatter & ``0-ULP`` verification."""
        if self.engine is None:
            raise RuntimeError("MacroBeamSearcher.run requires an attached KartCudaEngine.")
        out_root = Path(out_dir)
        assert_scheme_a_clean(out_root, seed_json)
        out_root.mkdir(parents=True, exist_ok=True)

        seed_wk: np.ndarray | None = None
        seed_prof: TrajectoryProfile | None = None
        if seed_json is not None and str(seed_json).strip():
            seed_wk, _ = load_seed_want_keys(seed_json, strict=True)
            seed_prof = self.engine.profile_trajectory(seed_wk, capture_snapshots=False)
            self.seed_wk_gpu = torch.as_tensor(seed_wk, device=self.engine.device, dtype=torch.int32)

        B = self.engine.envs
        W = min(self.beam_width, B)
        rng = np.random.default_rng(int(seed))
        self.engine.reset(force_official=True)
        self.engine.snapshots.allocate(W)
        self.engine.snapshots.save(0, env_idx=0)
        active_parents = [0]
        parent_wks: list[list[np.ndarray]] = [[]]

        best_wk = seed_wk.copy() if seed_wk is not None else None
        best_prof = seed_prof
        best_race_ms = int(seed_prof.race_ms) if seed_prof is not None else 999_999_999

        K = self.segment_ticks
        for seg_idx in range(int(max_steps)):
            parent_assign = [active_parents[i % len(active_parents)] for i in range(B)]
            self.engine.snapshots.scatter(parent_assign)
            cfg = self.build_macro_cfg_batch(B, has_seed=(seed_wk is not None), rng=rng, device=self.engine.device)
            start_t = seg_idx * K
            seed_slice = seed_wk[start_t : start_t + K + 64] if (seed_wk is not None and start_t < len(seed_wk)) else None
            telem = self.engine.rollout_macro_batch_8ms(
                cfg,
                K,
                start_tick=start_t,
                finish_line_prog=self.finish_line_prog or None,
                seed_wk_k=seed_slice,
                record_wk=True,
                reset_rdown_state=(seg_idx == 0),
                solver_fast=True,
                deactivate_done=True,
            )
            rec_np = telem.recorded_wk.detach().cpu().numpy() if telem.recorded_wk is not None else np.ones((K, B, 7), dtype=np.uint8)
            fin_np = telem.finished.detach().cpu().numpy()

            # Check clean finishers on-device; only winning indices/telemetry cross to CPU.
            clean_t = (telem.rescues == 0) & (telem.airborne_starts == 0) & (telem.heavy_slams == 0) & (telem.wall_ticks <= self.max_wall_ticks) & (telem.max_wall_drop_kmh <= self.max_wall_drop_kmh)
            fin_idxs = torch.nonzero(telem.finished & clean_t, as_tuple=False).reshape(-1).detach().cpu().tolist()
            if fin_idxs:
                eff_np = telem.effective_ms.detach().cpu().numpy()
                best_i = int(fin_idxs[int(np.argmin(eff_np[np.asarray(fin_idxs, dtype=np.int64)]))])
                cand_chunks = [*parent_wks[best_i % len(parent_wks)], rec_np[:, best_i, :].astype(np.int32)]
                cand_full = sanitize_want_keys_sub(np.concatenate(cand_chunks, axis=0))
                prof = self.engine.profile_trajectory(cand_full, capture_snapshots=False)
                if (
                    prof.done == "finished"
                    and prof.rescues == 0
                    and prof.airborne_starts == 0
                    and prof.wall_ticks <= self.max_wall_ticks
                    and prof.max_wall_drop <= self.max_wall_drop_kmh
                    and prof.heavy_slams == 0
                    and prof.race_ms < best_race_ms
                ):
                    best_race_ms = int(prof.race_ms)
                    best_wk = prof.wk.copy()
                    best_prof = prof
                if bool(torch.all(telem.finished | (~clean_t)).item()):
                    break

            ended_now = getattr(self.engine.vec_env, "ended", None)
            failed_t = (
                (ended_now[:B].to(device=self.engine.device, dtype=torch.int32) != 0) & (~telem.finished)
                if isinstance(ended_now, torch.Tensor)
                else torch.zeros((B,), device=self.engine.device, dtype=torch.bool)
            )
            alive_t = (~telem.finished) & (~failed_t) & clean_t
            if not bool(alive_t.any().item()):
                break
            score_t = telem.prog_m + 0.08 * telem.speed_kmh
            chosen_t, _ = packed_clean_topk(score_t, alive_t, top_k=W)
            chosen_envs = chosen_t.detach().cpu().tolist()
            self.engine.snapshots.gather(chosen_envs, list(range(len(chosen_envs))))
            new_histories: list[list[np.ndarray]] = []
            for e_i in chosen_envs:
                p_hist = parent_wks[e_i % len(parent_wks)]
                new_histories.append([*p_hist, rec_np[:, int(e_i), :].astype(np.int32)])
            parent_wks = new_histories
            active_parents = list(range(len(chosen_envs)))

        out_json = out_root / "macro_beam_best_8ms_fingering.json"
        if best_wk is not None:
            export_8ms_fingering_json(
                out_json,
                best_wk,
                resolved=self.engine.resolved,
                race_ms=best_race_ms,
                airborne_starts=0,
                wall_ticks=int(best_prof.wall_ticks),
                max_wall_drop_kmh=float(best_prof.max_wall_drop),
                rescues=0,
                source="gpu_engine_macro_beam",
            )
            if verify_js:
                gate = self.engine.verify_trajectory(out_json, max_wall_ticks=self.max_wall_ticks)
                if not gate.passed:
                    raise RuntimeError(f"MacroBeamSearcher Triple Admission Gate failed: {gate.reason}")

        summary = {
            "best_race_ms": best_race_ms if best_wk is not None else None,
            "out_json": str(out_json) if best_wk is not None else None,
            "airborne_starts": 0,
        }
        _atomic_write_json(out_root / "macro_beam_summary.json", summary)
        return summary


# ---------------------------------------------------------------------------
# 3. Kuaila Low-Slip Transplant & 4. Corner Rebuilder + Pure-Geom Raceline
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ScrubDriftBlock:
    """Detected high-slip non-Kuaila scrub drift block eligible for ``#313`` transplant."""

    block_id: int
    start_tick: int
    end_tick: int
    direction: int          # +1 = left, -1 = right
    peak_slip_rad: float
    mean_slip_rad: float
    speed_drop_kmh: float
    rdown_count: int


def detect_scrub_drift_blocks(
    prof: TrajectoryProfile,
    *,
    min_ticks: int = 12,
    min_peak_slip_rad: float = 0.52,
    max_existing_rdown: int = -1,
    start_tick_min: int = 0,
    end_tick_max: int = 0,
) -> list[ScrubDriftBlock]:
    """Detect scrub-heavy drift blocks eligible for ``#313 repeat_down`` Kuaila optimization.

    ``max_existing_rdown < 0`` (default) does not filter out hairpins that already contain
    ``>= 3`` ``#313`` pulses; pass a non-negative integer to enforce an explicit upper cap.
    """
    wk = prof.wk
    T = int(prof.ticks)
    lo = max(20, int(start_tick_min))
    hi = min(T, int(end_tick_max)) if int(end_tick_max) > 0 else T
    blocks: list[ScrubDriftBlock] = []
    bid = 0
    t = lo
    while t < hi:
        is_dr = (int(wk[t, 4]) != 0) or (abs(float(prof.slip_rad[t])) > 0.35)
        if not is_dr:
            t += 1
            continue
        e = t + 1
        while e < hi and ((int(wk[e, 4]) != 0) or (abs(float(prof.slip_rad[e])) > 0.32)):
            e += 1
        if e - t >= int(min_ticks):
            sl = np.abs(prof.slip_rad[t:e])
            peak_sl = float(np.max(sl))
            rd_cnt = int(np.sum((wk[t:e, 2] == 2) | (wk[t:e, 3] == 2)))
            rdown_ok = (int(max_existing_rdown) < 0) or (rd_cnt <= int(max_existing_rdown))
            if peak_sl >= float(min_peak_slip_rad) and rdown_ok:
                l_votes = int(np.sum((wk[t:e, 2] != 0) & (wk[t:e, 3] == 0)))
                r_votes = int(np.sum((wk[t:e, 3] != 0) & (wk[t:e, 2] == 0)))
                ddir = 1 if l_votes >= r_votes else -1
                spd_drop = max(0.0, float(prof.speed_kmh[t]) - float(np.min(prof.speed_kmh[t:e])))
                blocks.append(
                    ScrubDriftBlock(
                        block_id=bid,
                        start_tick=t,
                        end_tick=e,
                        direction=ddir,
                        peak_slip_rad=peak_sl,
                        mean_slip_rad=float(np.mean(sl)),
                        speed_drop_kmh=spd_drop,
                        rdown_count=rd_cnt,
                    )
                )
                bid += 1
        t = e
    blocks.sort(key=lambda b: b.speed_drop_kmh * (b.end_tick - b.start_tick), reverse=True)
    return blocks


def evaluate_beam_exit_validity_and_gains(
    *,
    p_prog: np.ndarray,
    p_spd: np.ndarray,
    p_en: np.ndarray,
    p_walls: np.ndarray,
    p_rescues: np.ndarray,
    p_crossed: np.ndarray,
    p_cross_time: np.ndarray,
    p_cross_spd: np.ndarray,
    p_cross_en: np.ndarray,
    elapsed_ms: float,
    seed_time_500_ms: float,
    seed_cross_t: int,
    w_end_common: int,
    seed_prog_at_wend: float,
    seed_spd_at_wend_mps: float,
    steps_done: int,
    last_clean_count: int,
    p_wall_drop_kmh: np.ndarray | None = None,
    p_heavy_slams: np.ndarray | None = None,
    max_exit_spd_mps: float = MAX_PHYSICAL_EXIT_SPEED_MPS,
    max_wall_ticks: int = 24,
    max_wall_drop_kmh: float = 5.0,
) -> dict[str, np.ndarray]:
    """Graded wall-rub / zero-rescue / physical-speed exit gate + apples-to-apples gain."""
    prog_a = np.asarray(p_prog, dtype=np.float32)
    spd_a = np.asarray(p_spd, dtype=np.float32)
    en_a = np.asarray(p_en, dtype=np.float32)
    walls_a = np.asarray(p_walls, dtype=np.int32)
    wall_drop_a = np.zeros_like(walls_a, dtype=np.float32) if p_wall_drop_kmh is None else np.asarray(p_wall_drop_kmh, dtype=np.float32)
    heavy_a = np.zeros_like(walls_a, dtype=np.int32) if p_heavy_slams is None else np.asarray(p_heavy_slams, dtype=np.int32)
    res_a = np.asarray(p_rescues, dtype=np.int32)
    cr_a = np.asarray(p_crossed, dtype=np.bool_)
    ct_a = np.asarray(p_cross_time, dtype=np.float32)
    cs_a = np.asarray(p_cross_spd, dtype=np.float32)
    ce_a = np.asarray(p_cross_en, dtype=np.float32)
    n = int(prog_a.shape[0])

    both_crossed = cr_a & (int(seed_cross_t) <= int(w_end_common))
    ref_wend_spd = max(30.0, float(seed_spd_at_wend_mps))
    same_tick_gain_ms = (
        1000.0 * ((prog_a - float(seed_prog_at_wend)) + 0.20 * (spd_a - float(seed_spd_at_wend_mps))) / ref_wend_spd
    ).astype(np.float32)
    cross_gain_ms = (float(seed_time_500_ms) - ct_a).astype(np.float32)
    stage1_gain_ms = np.where(both_crossed, cross_gain_ms, same_tick_gain_ms).astype(np.float32)

    fin_time = np.where(both_crossed, ct_a, float(elapsed_ms) - same_tick_gain_ms).astype(np.float32)
    fin_spd = np.where(both_crossed, cs_a, spd_a).astype(np.float32)
    fin_en = np.where(both_crossed, ce_a, en_a).astype(np.float32)

    if int(steps_done) <= 0 or int(last_clean_count) <= 0 or n == 0:
        val_p = np.zeros(n, dtype=np.bool_)
    else:
        val_p = (
            (walls_a <= int(max_wall_ticks))
            & (wall_drop_a <= float(max_wall_drop_kmh))
            & (heavy_a == 0)
            & (res_a == 0)
            & (spd_a <= float(max_exit_spd_mps))
            & (fin_spd <= float(max_exit_spd_mps))
            & np.isfinite(prog_a)
            & np.isfinite(spd_a)
            & np.isfinite(fin_time)
        )
    return {
        "val_p": val_p,
        "fin_time": fin_time,
        "fin_spd": fin_spd,
        "fin_en": fin_en,
        "stage1_gain_ms": stage1_gain_ms,
        "both_crossed": both_crossed,
    }


def validate_wk_rec_budget(n_envs: int, horizon_ticks: int, *, max_bytes: int = MAX_WK_REC_BYTES) -> int:
    """Validate uint8 ``wk_rec`` VRAM budget without silent zero-filling."""
    needed = int(n_envs) * int(horizon_ticks) * 7
    if needed <= 0 or needed > int(max_bytes):
        raise RuntimeError(
            f"wk_rec buffer ({n_envs} x {horizon_ticks} x 7 = {needed / (1024**3):.2f} GiB) "
            f"exceeds MAX_WK_REC_BYTES ({max_bytes / (1024**3):.2f} GiB)."
        )
    return needed


def compute_chunk_rem_in_stage(s0: int, e1: Any, e2: Any, e3: Any, hor: int) -> Any:
    """Compute remaining ticks in each env's active corner stage at chunk start ``s0``."""
    if isinstance(e1, torch.Tensor):
        in1 = s0 < e1
        in2 = (~in1) & (s0 < e2)
        in3 = (~in1) & (~in2) & (s0 < e3)
        stage_end = torch.where(in1, e1, torch.where(in2, e2, torch.where(in3, e3, torch.full_like(e1, int(hor)))))
        return (stage_end - int(s0)).clamp_min(1)
    e1_a = np.asarray(e1, dtype=np.int32)
    e2_a = np.asarray(e2, dtype=np.int32)
    e3_a = np.asarray(e3, dtype=np.int32)
    in1 = s0 < e1_a
    in2 = (~in1) & (s0 < e2_a)
    in3 = (~in1) & (~in2) & (s0 < e3_a)
    stage_end = np.where(in1, e1_a, np.where(in2, e2_a, np.where(in3, e3_a, int(hor))))
    return np.maximum(1, stage_end - int(s0)).astype(np.int32)


def select_best_direct_finisher_indices(
    direct_fin: np.ndarray,
    direct_fin_step: np.ndarray,
    direct_fin_eff_ms: np.ndarray,
    walls: np.ndarray,
    rescues: np.ndarray,
    ps2_ticks: np.ndarray,
    rdown_ticks: np.ndarray,
    *,
    max_wall_drop_kmh: np.ndarray | None = None,
    heavy_slams: np.ndarray | None = None,
    max_fast: int = 6,
    max_mech: int = 2,
    max_wall_ticks: int = 24,
    max_wall_drop: float = 5.0,
) -> list[int]:
    """Select top clean direct mid-rollout finishers (``wall==0, rescues==0``)."""
    df = np.asarray(direct_fin, dtype=np.bool_).reshape(-1)
    st = np.asarray(direct_fin_step, dtype=np.int32).reshape(-1)
    eff = np.asarray(direct_fin_eff_ms, dtype=np.float64).reshape(-1)
    wl = np.asarray(walls, dtype=np.int32).reshape(-1)
    rs = np.asarray(rescues, dtype=np.int32).reshape(-1)
    wd = np.zeros_like(wl, dtype=np.float32) if max_wall_drop_kmh is None else np.asarray(max_wall_drop_kmh, dtype=np.float32).reshape(-1)
    sl = np.zeros_like(wl, dtype=np.int32) if heavy_slams is None else np.asarray(heavy_slams, dtype=np.int32).reshape(-1)
    p2 = np.asarray(ps2_ticks, dtype=np.int32).reshape(-1)
    rd = np.asarray(rdown_ticks, dtype=np.int32).reshape(-1)

    ok = df & (st > 0) & (wl <= int(max_wall_ticks)) & (wd <= float(max_wall_drop)) & (sl == 0) & (rs == 0) & np.isfinite(eff)
    idxs = np.flatnonzero(ok)
    if len(idxs) == 0:
        return []
    fast_ord = idxs[np.argsort(eff[idxs])][: max(1, int(max_fast))].tolist()
    mech_ord = idxs[np.argsort(-(p2[idxs].astype(np.float64) + 3.0 * rd[idxs].astype(np.float64)))][: max(0, int(max_mech))].tolist()
    chosen: list[int] = []
    for i in fast_ord + mech_ord:
        if int(i) not in chosen:
            chosen.append(int(i))
    return chosen


def synthesize_kuaila_block_variants(
    base_sub: np.ndarray,
    direction: int,
    *,
    num_variants: int,
    prev_row: np.ndarray | None = None,
    drift_start_offset: int = 0,
    drift_end_offset: int | None = None,
    jitter_radius: int = 4,
    seed: int = 2025,
) -> list[np.ndarray]:
    """Synthesize deduplicated sustained counter-steer ``#313 repeat_down`` Kuaila schedules.

    Strictly confines Shift/``#313`` mutations to ``[drift_start_offset, drift_end_offset)``
    (with bounded ``±jitter_radius`` start/end tuning), leaving surrounding straight-line
    padding ``[0:s_lo)`` and ``[s_hi:W)`` untouched.
    """
    base_i32 = np.asarray(base_sub, dtype=np.int32)
    W = int(base_i32.shape[0])
    cap = max(1, int(num_variants))
    cands: list[np.ndarray] = [base_i32.copy()]
    seen: set[bytes] = {cands[0].tobytes()}
    if W < 6 or cap <= 1:
        return cands

    d0 = max(0, min(W - 4, int(drift_start_offset)))
    d1 = W if drift_end_offset is None else max(d0 + 4, min(W, int(drift_end_offset)))
    jit_r = max(0, int(jitter_radius))
    rng = np.random.default_rng(int(seed) + d0 * 17 + d1 * 31)
    primary_col = 2 if int(direction) > 0 else 3
    counter_col = 3 if int(direction) > 0 else 2

    def _try_add(arr: np.ndarray) -> bool:
        if len(cands) >= cap:
            return False
        clean = sanitize_want_keys_sub(arr, prev_row=prev_row)
        sig = clean.tobytes()
        if sig in seen:
            return False
        seen.add(sig)
        cands.append(clean)
        return True

    def _build_schedule(
        s_jit: int,
        e_jit: int,
        entry_hold: int,
        exit_cut: int,
        c_burst: int,
        p_trim: int,
        duty_mode: int,
        retap_delay: int,
    ) -> np.ndarray:
        arr = base_i32.copy()
        s_lo = max(0, min(W - 4, d0 + int(s_jit)))
        s_hi = max(s_lo + 4, min(W, d1 + int(e_jit)))
        span = s_hi - s_lo
        if span < 4:
            return arr
        # Preserve straight padding strictly outside [s_lo, s_hi)
        if s_lo > d0:
            arr[d0:s_lo, 4] = 0
        if s_hi < d1:
            arr[s_hi:d1, 4] = 0

        arr[s_lo:s_hi, 0] = np.where(arr[s_lo:s_hi, 0] == 2, 2, 1)
        arr[s_lo:s_hi, 1] = 0
        arr[s_lo:s_hi, 4] = 1

        eh = max(1, min(span - 2, int(entry_hold)))
        ec = max(0, min(span - eh - 1, int(exit_cut)))
        lock_s = s_lo + eh
        lock_e = max(lock_s + 1, s_hi - ec)

        # Entry initiation on primary steer
        arr[s_lo:lock_s, primary_col] = 1
        arr[s_lo:lock_s, counter_col] = 0

        # Sustained #313 counter-steer slip-lock phase (L+R+Shift held, counter_col=2 sustained)
        arr[lock_s:lock_e, 2] = 1
        arr[lock_s:lock_e, 3] = 1
        if duty_mode == 0:
            # Pure continuous sustained counter-steer lock
            arr[lock_s:lock_e, counter_col] = 2
        elif duty_mode == 1:
            # Sustained counter-steer bursts with brief neutral/primary slip trim
            cb = max(3, int(c_burst))
            pt = max(0, int(p_trim))
            cyc = cb + max(1, pt)
            for k in range(lock_e - lock_s):
                rem = k % cyc
                if rem < cb:
                    arr[lock_s + k, counter_col] = 2
                elif pt > 0:
                    arr[lock_s + k, primary_col] = 2
        else:
            # Two-stage lock: strong initial counter-lock followed by high-duty hold
            mid = lock_s + max(1, (lock_e - lock_s) // 2)
            arr[lock_s:mid, counter_col] = 2
            cb = max(4, int(c_burst))
            pt = max(1, int(p_trim))
            cyc = cb + pt
            for k in range(lock_e - mid):
                if (k % cyc) < cb:
                    arr[mid + k, counter_col] = 2
                else:
                    arr[mid + k, primary_col] = 1

        # Clean drift release & exit counter-cut strictly inside [lock_e, s_hi)
        if lock_e < s_hi:
            arr[lock_e:s_hi, 4] = 0
            arr[lock_e:s_hi, primary_col] = 0
            arr[lock_e:s_hi, counter_col] = 1
        if retap_delay >= 0:
            rt = lock_e + int(retap_delay)
            if rt < min(W, s_hi + 2):
                arr[rt, 0] = 2
        return arr

    # Structured sweep over sustained counter-steer & duty-cycle schedules first
    s_jits = [0] if jit_r == 0 else [0, -2, 2, -4, 4, -1, 1, -3, 3]
    s_jits = [j for j in s_jits if abs(j) <= jit_r]
    e_jits = [0] if jit_r == 0 else [0, -2, 2, -4, 4, -1, 1]
    e_jits = [j for j in e_jits if abs(j) <= jit_r]
    entry_holds = [2, 4, 6, 8, 10, 12, 3, 5, 1, 14]
    exit_cuts = [2, 4, 6, 8, 1, 3, 0, 10]
    c_bursts = [6, 10, 14, 18, 4, 8, 12]
    p_trims = [1, 2, 0, 3]

    duty_modes = [0, 1, 2]
    rng.shuffle(duty_modes)
    rng.shuffle(entry_holds)
    rng.shuffle(exit_cuts)
    rng.shuffle(s_jits)
    rng.shuffle(e_jits)
    rng.shuffle(c_bursts)
    for duty_mode in duty_modes:
        for eh in entry_holds:
            for ec in exit_cuts:
                for sj in s_jits[:5]:
                    for ej in e_jits[:5]:
                        for cb in c_bursts[:4]:
                            pt = int(rng.choice(p_trims))
                            rd = 1 if (eh + ec) % 2 == 0 else 0
                            _try_add(_build_schedule(sj, ej, eh, ec, cb, pt, duty_mode, rd))
                            if len(cands) >= cap:
                                return cands

    # Randomized rich fill to saturate B=2048 unique schedules
    max_trials = max(256, (cap - len(cands)) * 4)
    for _ in range(max_trials):
        if len(cands) >= cap:
            break
        sj = int(rng.integers(-jit_r, jit_r + 1)) if jit_r > 0 else 0
        ej = int(rng.integers(-jit_r, jit_r + 1)) if jit_r > 0 else 0
        eh = int(rng.integers(1, min(16, max(3, (d1 - d0) // 2))))
        ec = int(rng.integers(0, min(14, max(2, (d1 - d0) // 2))))
        cb = int(rng.integers(4, 22))
        pt = int(rng.integers(0, 5))
        dm = int(rng.integers(0, 3))
        rd = int(rng.choice([-1, 0, 1, 2, 3]))
        _try_add(_build_schedule(sj, ej, eh, ec, cb, pt, dm, rd))
    return cands


class KuailaTransplanter:
    """Unified low-slip ``#313 repeat_down`` Kuaila transplanter on ``KartCudaEngine``."""

    def __init__(self, engine: KartCudaEngine, *, handoff_min_gain_ms: float = 12.0) -> None:
        self.engine = engine
        self.handoff_min_gain_ms = float(handoff_min_gain_ms)

    def run(
        self,
        seed_json: str | Path,
        *,
        out_dir: str | Path,
        handoff_dir: str | Path | None = None,
        top_blocks: int = 8,
        start_tick_min: int = 0,
        end_tick_max: int = 0,
        max_existing_rdown: int = -1,
        verify_js: bool = False,
        base_prof: TrajectoryProfile | None = None,
    ) -> dict[str, Any]:
        out_root = Path(out_dir)
        assert_scheme_a_clean(seed_json, out_root, handoff_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        if base_prof is not None:
            prof = base_prof
        else:
            seed_wk, _ = load_seed_want_keys(seed_json, strict=True)
            prof = self.engine.profile_trajectory(seed_wk, snapshot_stride=20, capture_snapshots=True)
        blocks = detect_scrub_drift_blocks(
            prof,
            max_existing_rdown=int(max_existing_rdown),
            start_tick_min=int(start_tick_min),
            end_tick_max=int(end_tick_max),
        )[: max(1, int(top_blocks))]

        opt = WindowOptimizer(self.engine, max_wall_ticks=24, max_wall_drop_kmh=5.0, handoff_min_gain_ms=self.handoff_min_gain_ms)
        cur_dict = prof.as_legacy_dict()
        handoffs_written: list[str] = []

        for blk in blocks:
            ws = max(0, (blk.start_tick // 20) * 20)
            we_lim = int(end_tick_max) if int(end_tick_max) > 0 else int(cur_dict["ticks"])
            we = min(int(cur_dict["ticks"]), we_lim, blk.end_tick + 16)
            if we - ws < 8:
                continue
            base_wk = np.asarray(cur_dict["wk"], dtype=np.int32)
            prev_r = base_wk[ws - 1] if ws > 0 else None
            sub_variants = synthesize_kuaila_block_variants(
                base_wk[ws:we],
                blk.direction,
                num_variants=min(self.engine.envs, 2048),
                prev_row=prev_r,
                drift_start_offset=max(0, int(blk.start_tick) - ws),
                drift_end_offset=min(we - ws, max(4, int(blk.end_tick) - ws)),
            )
            sub_variants.extend(materialize_joint_rlink_kuaila(base_wk[ws:we], ddir=blk.direction, limit=24))
            upd, st = opt.eval_and_accept_micro_batch(
                cur_dict,
                w_start=ws,
                w_end=we,
                cand_list_wk=sub_variants,
                to_finish=False,
                handoff_dir=handoff_dir,
                handoff_source="kuaila_transplanter",
                seed_race_ms=int(prof.race_ms),
            )
            if st.get("handoffs"):
                handoffs_written.extend(st["handoffs"])
            if upd is not None and st.get("accepted"):
                cur_dict = upd

        out_json = out_root / "kuaila_best_8ms_fingering.json"
        export_8ms_fingering_json(
            out_json,
            cur_dict["wk"],
            resolved=self.engine.resolved,
            race_ms=int(cur_dict["race_ms"]),
            airborne_starts=int(cur_dict["airborne_starts"]),
            wall_ticks=int(cur_dict["wall_ticks"]),
            rescues=int(cur_dict["rescues"]),
            source="gpu_engine_kuaila_transplanter",
        )
        if verify_js and int(cur_dict["race_ms"]) < int(prof.race_ms):
            gate = self.engine.verify_trajectory(out_json, max_wall_ticks=24, max_wall_drop_kmh=5.0)
            if not gate.passed:
                raise RuntimeError(f"KuailaTransplanter Triple Admission Gate failed: {gate.reason}")

        summary = {
            "blocks_detected": len(blocks),
            "seed_race_ms": int(prof.race_ms),
            "final_race_ms": int(cur_dict["race_ms"]),
            "airborne_starts": int(cur_dict["airborne_starts"]),
            "handoffs": handoffs_written,
            "out_json": str(out_json),
        }
        _atomic_write_json(out_root / "kuaila_summary.json", summary)
        return summary


@dataclass(frozen=True)
class PureGeomRaceline:
    """STRICT Scheme-A pure-geometry minimum-curvature raceline descriptor."""

    track_id: str
    s_m: np.ndarray
    pos_xz: np.ndarray
    kappa: np.ndarray
    half_width_m: np.ndarray
    lap_length_m: float


def _npz_scalar_str(arr: Any, default: str) -> str:
    try:
        v = arr.item() if hasattr(arr, "item") else arr
        if isinstance(v, bytes):
            return v.decode("utf-8", errors="ignore")
        s = str(v).strip()
        return s if s else default
    except Exception:
        return default


def _extract_raceline_arrays_from_mapping(
    src: Any,
    keys: Sequence[str],
    *,
    manifest_doc: Mapping[str, Any] | None = None,
    fallback_track_id: str,
) -> PureGeomRaceline:
    key_set = set(keys)

    def _pick_arr(candidates: Sequence[str]) -> np.ndarray | None:
        for k in candidates:
            if k in key_set:
                val = src[k]
                if val is not None:
                    return np.asarray(val, dtype=np.float32)
        return None

    pos_raw = _pick_arr(("pos_xz", "pos", "opt_xyz", "opt_xz", "center_xz"))
    if pos_raw is None or pos_raw.ndim != 2 or pos_raw.shape[1] < 2:
        raise KeyError(
            f"Raceline missing position array (expected one of pos_xz/pos/opt_xyz/opt_xz/center_xz; got {sorted(key_set)})"
        )
    pos_xz = pos_raw[:, [0, 2]].astype(np.float32, copy=False) if pos_raw.shape[1] >= 3 else pos_raw[:, :2].astype(np.float32, copy=False)

    s_m = _pick_arr(("s_m", "geom_route_s_m", "geom_s_m", "route_s_m"))
    if s_m is None:
        raise KeyError(
            f"Raceline missing arc-length array (expected one of s_m/geom_route_s_m/geom_s_m/route_s_m; got {sorted(key_set)})"
        )
    s_m = s_m.reshape(-1).astype(np.float32, copy=False)

    kappa = _pick_arr(("kappa", "geom_curv", "curv"))
    kappa = np.zeros_like(s_m, dtype=np.float32) if kappa is None else kappa.reshape(-1).astype(np.float32, copy=False)

    hw = _pick_arr(("half_width_m",))
    if hw is not None:
        hw = hw.reshape(-1).astype(np.float32, copy=False)
    else:
        hw_l = _pick_arr(("geom_half_w_left_m", "geom_safe_left_m", "safe_left_m"))
        hw_r = _pick_arr(("geom_half_w_right_m", "geom_safe_right_m", "safe_right_m"))
        if hw_l is not None and hw_r is not None and hw_l.size == s_m.size and hw_r.size == s_m.size:
            hw = (0.5 * (hw_l.reshape(-1) + hw_r.reshape(-1))).astype(np.float32, copy=False)
        else:
            hw = np.full_like(s_m, 6.0, dtype=np.float32)

    lap_len: float | None = None
    for lk in ("lap_length_m", "route_lap_len_m", "geom_lap_len_m", "lapLength"):
        if lk in key_set and src[lk] is not None:
            lap_len = float(np.asarray(src[lk]).reshape(-1)[0])
            break
    if lap_len is None and manifest_doc is not None:
        for lk in ("lap_length_m", "route_lap_len_m", "geom_lap_len_m", "lapLength"):
            if manifest_doc.get(lk) is not None:
                lap_len = float(manifest_doc[lk])
                break
    if lap_len is None:
        lap_len = float(s_m[-1]) if s_m.size else 1.0

    tid = ""
    if "track_id" in key_set and src["track_id"] is not None:
        tid = _npz_scalar_str(src["track_id"], "")
    elif "trackId" in key_set and src["trackId"] is not None:
        tid = _npz_scalar_str(src["trackId"], "")
    if not tid and manifest_doc is not None:
        tid = str(manifest_doc.get("track_id") or manifest_doc.get("trackId") or "").strip()
    if not tid:
        tid = fallback_track_id
    assert_scheme_a_clean(tid)
    return PureGeomRaceline(
        track_id=tid,
        s_m=s_m,
        pos_xz=pos_xz,
        kappa=kappa,
        half_width_m=hw,
        lap_length_m=float(lap_len),
    )


def _resolve_manifest_raceline_npz(json_path: Path, doc: Mapping[str, Any]) -> Path | None:
    """Resolve sibling `.npz` cross-platform (handles Windows `npz_path` inside JSON when running on Linux)."""
    candidates: list[Path] = [json_path.with_suffix(".npz")]
    raw_npz = str(doc.get("npz_path") or "").strip()
    if raw_npz:
        norm_npz = raw_npz.replace("\\", "/")
        npz_name = Path(norm_npz).name
        if npz_name:
            candidates.append(json_path.parent / npz_name)
        candidates.append(Path(norm_npz))
        candidates.append(Path(raw_npz))
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def load_pure_geom_raceline(path: str | Path) -> PureGeomRaceline:
    """Load a pure-geometry minimum-curvature raceline JSON/NPZ (zero external trajectories).

    Supports BOTH inline JSON/NPZ schemas (`s_m / pos_xz / kappa / half_width_m`) AND
    `build_min_curv_raceline.py` manifests (`schema: v210_min_curv_raceline_v1` + sibling `.npz`
    with `opt_xz / geom_route_s_m / geom_curv / geom_half_w_left_m / geom_half_w_right_m`).
    """
    p = Path(path)
    assert_scheme_a_clean(p)
    if not p.is_file():
        raise FileNotFoundError(f"Raceline file not found: {p}")
    if p.suffix.lower() == ".npz":
        with np.load(p, allow_pickle=False) as z:
            return _extract_raceline_arrays_from_mapping(z, z.files, fallback_track_id=p.stem)

    doc = json.loads(p.read_text(encoding="utf-8"))
    assert_scheme_a_clean(doc.get("source"), doc.get("schema"), doc.get("track_id"))
    pts = doc.get("points") or doc.get("samples") or doc.get("waypoints")
    if isinstance(pts, list) and pts:
        s_m = np.array([float(r.get("s", r.get("s_m", i))) for i, r in enumerate(pts)], dtype=np.float32)
        pos_xz = np.array([[float(r.get("x", r["pos"][0])), float(r.get("z", r["pos"][-1]))] for r in pts], dtype=np.float32)
        kappa = np.array([float(r.get("kappa", r.get("curvature", 0.0))) for r in pts], dtype=np.float32)
        hw = np.array([float(r.get("half_width", r.get("half_width_m", 6.0))) for r in pts], dtype=np.float32)
        lap_len = float(
            doc.get("lap_length_m")
            or doc.get("route_lap_len_m")
            or doc.get("geom_lap_len_m")
            or doc.get("lapLength")
            or (float(s_m[-1]) if s_m.size else 1.0)
        )
        return PureGeomRaceline(
            track_id=str(doc.get("track_id") or doc.get("trackId") or p.stem),
            s_m=s_m,
            pos_xz=pos_xz,
            kappa=kappa,
            half_width_m=hw,
            lap_length_m=lap_len,
        )

    has_inline_s = any(k in doc for k in ("s_m", "geom_route_s_m", "geom_s_m", "route_s_m"))
    if not has_inline_s:
        npz_p = _resolve_manifest_raceline_npz(p, doc)
        if npz_p is not None:
            assert_scheme_a_clean(npz_p)
            with np.load(npz_p, allow_pickle=False) as z:
                return _extract_raceline_arrays_from_mapping(
                    z, z.files, manifest_doc=doc, fallback_track_id=str(doc.get("track_id") or p.stem)
                )
        raise FileNotFoundError(
            f"Raceline manifest {p} has no inline 's_m' and sibling .npz was not found (npz_path={doc.get('npz_path')!r})"
        )

    return _extract_raceline_arrays_from_mapping(doc, list(doc.keys()), manifest_doc=doc, fallback_track_id=p.stem)


def diagnose_trace_against_raceline(
    pos_xyz: np.ndarray,
    speed_kmh: np.ndarray,
    raceline: PureGeomRaceline,
    *,
    outer_throw_thresh_m: float = 1.6,
    min_corner_kappa: float = 0.012,
    min_corner_ticks: int = 20,
) -> list[dict[str, Any]]:
    """Diagnose corner apex outer-throw & speed-bleed spans against a pure-geometry raceline."""
    pos_a = np.asarray(pos_xyz, dtype=np.float32)
    spd_a = np.asarray(speed_kmh, dtype=np.float32)
    T = int(pos_a.shape[0])
    if T == 0 or raceline.pos_xz.shape[0] == 0:
        return []
    pxz = pos_a[:, [0, 2]] if pos_a.shape[1] >= 3 else pos_a[:, :2]
    diff = pxz[:, None, :] - raceline.pos_xz[None, :, :]
    dist2 = np.sum(diff * diff, axis=-1)
    near_idx = np.argmin(dist2, axis=1)
    lat_err = np.sqrt(dist2[np.arange(T), near_idx])
    kap = np.abs(raceline.kappa[near_idx])

    bleed_mask = (kap >= float(min_corner_kappa)) & (lat_err >= float(outer_throw_thresh_m))
    corners: list[dict[str, Any]] = []
    t = 0
    while t < T:
        if not bool(bleed_mask[t]):
            t += 1
            continue
        e = t + 1
        while e < T and (bool(bleed_mask[e]) or (e - t < 120 and float(kap[e]) >= float(min_corner_kappa) * 0.6)):
            e += 1
        if e - t >= int(min_corner_ticks):
            max_err = float(np.max(lat_err[t:e]))
            spd_loss = max(0.0, float(spd_a[max(0, t - 8)]) - float(np.min(spd_a[t:e])))
            corners.append(
                {
                    "start_tick": max(0, t - 20),
                    "end_tick": min(T, e + 24),
                    "max_lat_err_m": max_err,
                    "speed_bleed_kmh": spd_loss,
                    "bleed_score": max_err * (1.0 + 0.1 * spd_loss),
                }
            )
        t = e
    corners.sort(key=lambda c: float(c["bleed_score"]), reverse=True)
    return corners


def select_corner_pareto_candidates(
    *,
    exit_gain_ms: np.ndarray,
    apex_lat_err_m: np.ndarray,
    arc_len_m: np.ndarray,
    valid_mask: np.ndarray,
    raceline_arc_weight: float = 2.5,
    top_k: int = 128,
) -> list[int]:
    """Select Pareto-optimal corner rebuild candidates over ``(exit_gain_ms, -apex_lat_err_m, -arc_len_m)``.

    Non-dominated Pareto front members are ranked first, followed by composite scalarized
    utility ``exit_gain_ms - raceline_arc_weight * apex_lat_err_m - 0.15 * (arc_len_m - min_arc)``.
    """
    gain_a = np.asarray(exit_gain_ms, dtype=np.float64).reshape(-1)
    lat_a = np.asarray(apex_lat_err_m, dtype=np.float64).reshape(-1)
    arc_a = np.asarray(arc_len_m, dtype=np.float64).reshape(-1)
    val_a = np.asarray(valid_mask, dtype=np.bool_).reshape(-1)
    valid_idxs = np.flatnonzero(val_a & np.isfinite(gain_a) & np.isfinite(lat_a) & np.isfinite(arc_a))
    if valid_idxs.size == 0:
        return []

    cap = max(1, int(top_k))
    min_arc = float(np.min(arc_a[valid_idxs]))
    w_rl = max(0.0, float(raceline_arc_weight))
    scalar = gain_a[valid_idxs] - w_rl * lat_a[valid_idxs] - 0.15 * (arc_a[valid_idxs] - min_arc)

    # Sort valid pool by scalar utility first so Pareto dominance scan is bounded & fast
    order_local = np.argsort(-scalar)
    pool = valid_idxs[order_local[: min(valid_idxs.size, max(256, cap * 2))]]

    # 3D Pareto non-dominated frontier: maximize gain, minimize apex_lat_err, minimize arc_len
    front: list[int] = []
    rest: list[int] = []
    for idx in pool.tolist():
        g_i, l_i, a_i = gain_a[idx], lat_a[idx], arc_a[idx]
        dominated = False
        for jdx in pool.tolist():
            if jdx == idx:
                continue
            if (
                gain_a[jdx] >= g_i
                and lat_a[jdx] <= l_i
                and arc_a[jdx] <= a_i
                and (gain_a[jdx] > g_i or lat_a[jdx] < l_i or arc_a[jdx] < a_i)
            ):
                dominated = True
                break
        if not dominated:
            front.append(idx)
        else:
            rest.append(idx)
    return (front + rest)[:cap]


def synthesize_corner_multistage_candidates(
    base_sub: np.ndarray,
    direction: int,
    *,
    num_variants: int,
    prev_row: np.ndarray | None = None,
    seed: int = 2041,
) -> list[np.ndarray]:
    """Synthesize deduplicated 3-stage Entry -> Apex -> Exit corner rebuild schedules (CPU/fallback bank)."""
    base_i32 = np.asarray(base_sub, dtype=np.int32)
    W = int(base_i32.shape[0])
    cap = max(1, int(num_variants))
    cands: list[np.ndarray] = [base_i32.copy()]
    seen: set[bytes] = {cands[0].tobytes()}
    if W < 12 or cap <= 1:
        return cands

    prim = 2 if int(direction) > 0 else 3
    cntr = 3 if int(direction) > 0 else 2
    rng = np.random.default_rng(int(seed) + W * 29 + (1 if direction > 0 else 2))

    def _try_add(arr: np.ndarray) -> bool:
        if len(cands) >= cap:
            return False
        clean = sanitize_want_keys_sub(arr, prev_row=prev_row)
        sig = clean.tobytes()
        if sig in seen:
            return False
        seen.add(sig)
        cands.append(clean)
        return True

    max_trials = max(128, cap * 4)
    for _ in range(max_trials):
        if len(cands) >= cap:
            break
        arr = base_i32.copy()
        # Entry / Apex / Exit phase boundaries
        e1 = int(rng.integers(max(2, int(0.18 * W)), max(4, int(0.42 * W))))
        e2 = int(rng.integers(max(e1 + 3, int(0.55 * W)), max(e1 + 4, int(0.84 * W))))
        e1 = min(e1, W - 4)
        e2 = min(max(e1 + 2, e2), W - 2)

        # Stage 1 (Entry): pure steer-in, early drift, or delayed tap-in
        entry_mode = int(rng.integers(0, 4))
        arr[:e1, 0] = np.where(arr[:e1, 0] == 2, 2, 1)
        arr[:e1, 1] = 0
        if entry_mode == 0:
            # Pure turn-in without drift -> tight apex entry
            arr[:e1, prim] = 1
            arr[:e1, cntr] = 0
            arr[:e1, 4] = 0
        elif entry_mode == 1:
            # Late-entry drift initiation
            d_on = int(rng.integers(max(0, e1 // 3), max(1, e1 - 1)))
            arr[:e1, prim] = 1
            arr[:e1, cntr] = 0
            arr[:d_on, 4] = 0
            arr[d_on:e1, 4] = 1
        elif entry_mode == 2:
            # Early outside-to-inside setup then drift
            setup = int(rng.integers(1, max(2, e1 // 2)))
            arr[:setup, cntr] = 1
            arr[:setup, prim] = 0
            arr[:setup, 4] = 0
            arr[setup:e1, prim] = 1
            arr[setup:e1, cntr] = 0
            arr[setup:e1, 4] = 1
        # entry_mode == 3 preserves base entry trajectory

        # Stage 2 (Apex): sustained #313 counter-lock, tight cut, or feathered drift
        apex_mode = int(rng.integers(0, 4))
        arr[e1:e2, 0] = np.where(arr[e1:e2, 0] == 2, 2, 1)
        arr[e1:e2, 1] = 0
        if apex_mode == 0:
            # Sustained #313 slip-lock hugging inner apex
            arr[e1:e2, 4] = 1
            arr[e1:e2, 2] = 1
            arr[e1:e2, 3] = 1
            arr[e1:e2, cntr] = 2
        elif apex_mode == 1:
            # Asymmetric duty-cycle counter-lock with periodic primary tighten
            arr[e1:e2, 4] = 1
            arr[e1:e2, 2] = 1
            arr[e1:e2, 3] = 1
            cb = int(rng.integers(4, 14))
            pt = int(rng.integers(1, 4))
            cyc = cb + pt
            for k in range(e2 - e1):
                arr[e1 + k, cntr if (k % cyc) < cb else prim] = 2
        elif apex_mode == 2:
            # Tight inner cut (primary steer + drift, then early release)
            rel = e1 + max(1, int((e2 - e1) * float(rng.uniform(0.45, 0.85))))
            arr[e1:rel, prim] = 1
            arr[e1:rel, cntr] = 0
            arr[e1:rel, 4] = 1
            arr[rel:e2, prim] = 1
            arr[rel:e2, cntr] = 0
            arr[rel:e2, 4] = 0
        else:
            # Grip apex (zero-drift full-speed turn)
            arr[e1:e2, prim] = 1
            arr[e1:e2, cntr] = 0
            arr[e1:e2, 4] = 0

        # Stage 3 (Exit): counter-cut straighten + immediate R-Link UP_RETAP + straight acceleration
        exit_mode = int(rng.integers(0, 3))
        arr[e2:, 0] = np.where(arr[e2:, 0] == 2, 2, 1)
        arr[e2:, 1] = 0
        arr[e2:, 4] = 0
        cut_len = int(rng.integers(0, max(1, min(10, W - e2))))
        if exit_mode == 0 and cut_len > 0:
            arr[e2 : e2 + cut_len, prim] = 0
            arr[e2 : e2 + cut_len, cntr] = 1
            arr[e2 + cut_len :, 2] = 0
            arr[e2 + cut_len :, 3] = 0
        elif exit_mode == 1:
            arr[e2:, 2] = 0
            arr[e2:, 3] = 0
        # exit_mode == 2 keeps base exit steering while applying clean drift release
        retap_off = int(rng.choice([-1, 0, 1, 2, 3]))
        if retap_off >= 0 and e2 + retap_off < W:
            arr[e2 + retap_off, 0] = 2
        _try_add(arr)

    return cands


class CornerRebuilder:
    """Unified multi-stage Entry->Apex->Exit 29-macro corner rebuilder with PureGeomRaceline Pareto selection."""

    def __init__(
        self,
        engine: KartCudaEngine,
        *,
        handoff_min_gain_ms: float = 15.0,
        raceline_arc_weight: float = 2.5,
    ) -> None:
        self.engine = engine
        self.handoff_min_gain_ms = float(handoff_min_gain_ms)
        self.raceline_arc_weight = float(raceline_arc_weight)

    def _supports_macro_rollout(self) -> bool:
        ve = self.engine.vec_env
        orch = self.engine.orchestrator
        orch_native = bool(
            orch is not None
            and hasattr(orch, "rollout_macro_batch")
            and bool(getattr(orch, "native_available", getattr(orch, "use_native", getattr(orch, "_native_ready", False))))
        )
        return bool(
            orch_native
            or hasattr(ve, "rollout_macro")
            or hasattr(ve, "rollout_macro_graph")
        )

    @staticmethod
    def _compute_raceline_lat_err_batch(pos_xyz: np.ndarray, raceline: PureGeomRaceline | None) -> np.ndarray:
        """Compute minimum XZ lateral distance from each ``(N, 3)`` position to ``raceline``."""
        p = np.asarray(pos_xyz, dtype=np.float32)
        n = int(p.shape[0])
        if raceline is None or raceline.pos_xz.shape[0] == 0 or n == 0:
            return np.zeros((n,), dtype=np.float32)
        pxz = p[:, [0, 2]] if p.shape[1] >= 3 else p[:, :2]
        diff = pxz[:, None, :] - raceline.pos_xz[None, :, :]
        dist2 = np.sum(diff * diff, axis=-1)
        return np.sqrt(np.min(dist2, axis=1)).astype(np.float32)

    def _search_corner_multistage_29macro(
        self,
        opt: WindowOptimizer,
        cur_dict: Mapping[str, Any],
        *,
        ws: int,
        we: int,
        ddir: int,
        raceline: PureGeomRaceline | None,
        rng: np.random.Generator,
    ) -> list[np.ndarray]:
        """Run 3-stage Entry->Apex->Exit 29-macro rollout (or CPU multi-stage fallback) & Pareto rank."""
        base_wk = np.asarray(cur_dict["wk"], dtype=np.int32)
        W = int(we - ws)
        B = int(self.engine.envs)
        prev_r = base_wk[ws - 1] if ws > 0 else None
        seed_prog_arr = np.asarray(cur_dict["prog_m"], dtype=np.float32)
        seed_spd_arr = np.asarray(cur_dict["speed_kmh"], dtype=np.float32)
        seed_pos_arr = np.asarray(cur_dict["pos_xyz"], dtype=np.float32)
        idx_we = min(int(seed_prog_arr.shape[0]) - 1, max(0, we - 1))
        idx_ws = min(int(seed_pos_arr.shape[0]) - 1, max(0, ws))
        seed_prog_we = float(seed_prog_arr[idx_we])
        seed_spd_we_mps = float(seed_spd_arr[idx_we]) / 3.6
        start_pos = seed_pos_arr[idx_ws]

        if self._supports_macro_rollout():
            # True 3-stage Entry -> Apex -> Exit fused 29-macro GPU rollout
            opt._restore_window_start_state(cur_dict, ws, B)
            e1_len = max(4, int(round(0.30 * W)))
            e2_len = max(4, int(round(0.42 * W)))
            e3_len = max(4, W - e1_len - e2_len)
            stage_lens = (e1_len, e2_len, e3_len)

            if int(ddir) > 0:
                entry_pool = [M_DRIFT_L, M_DRIFT_POP_L, M_STEER_L, M_TAP_L, M_CORNER_KUAILA_RLINK_L, M_SEED_HINT, M_SEED_TRIM_L, M_SEED_TRIM_S]
                apex_pool = [M_KUAILA_L_TIGHT, M_KUAILA_L_MID, M_KUAILA_L_WIDE, M_CUT_L, M_CORNER_KUAILA_RLINK_L, M_SEED_KUAILA_RDOWN, M_SEED_HINT]
            else:
                entry_pool = [M_DRIFT_R, M_DRIFT_POP_R, M_STEER_R, M_TAP_R, M_CORNER_KUAILA_RLINK_R, M_SEED_HINT, M_SEED_TRIM_R, M_SEED_TRIM_S]
                apex_pool = [M_KUAILA_R_TIGHT, M_KUAILA_R_MID, M_KUAILA_R_WIDE, M_CUT_R, M_CORNER_KUAILA_RLINK_R, M_SEED_KUAILA_RDOWN, M_SEED_HINT]
            exit_pool = [M_KUAILA_STRAIGHT, M_STRAIGHT, M_GATE_TRACK, M_SEED_RLINK, M_SEED_HINT, M_NUDGE_L, M_NUDGE_R]

            e1_vec = np.full((B,), e1_len, dtype=np.int32)
            e2_vec = np.full((B,), e1_len + e2_len, dtype=np.int32)
            e3_vec = np.full((B,), W, dtype=np.int32)

            rec_chunks: list[np.ndarray] = []
            tot_walls = np.zeros((B,), dtype=np.int32)
            tot_resc = np.zeros((B,), dtype=np.int32)
            tot_air = np.zeros((B,), dtype=np.int32)
            tot_slams = np.zeros((B,), dtype=np.int32)
            tot_wall_drop = np.zeros((B,), dtype=np.float32)
            apex_pos = np.tile(start_pos[None, :], (B, 1))
            arc_len = np.zeros((B,), dtype=np.float32)
            prev_stage_pos = np.tile(start_pos[None, :], (B, 1))
            s0_cur = 0
            last_telem = None

            for st_i, (st_len, st_pool) in enumerate(zip(stage_lens, (entry_pool, apex_pool, exit_pool))):
                _ = compute_chunk_rem_in_stage(s0_cur, e1_vec, e2_vec, e3_vec, W)
                cfg = np.zeros((B, 10), dtype=np.float32)
                m1 = rng.choice(st_pool, size=B)
                m1[0] = M_SEED_HINT
                is_non_seed = (m1 != M_SEED_HINT).astype(np.float32)
                cfg[:, 0] = m1
                cfg[:, 1] = rng.choice([0.0, 0.36, 0.42, 0.48, 0.56, 0.68, 0.88], size=B).astype(np.float32) * is_non_seed
                cfg[:, 2] = is_non_seed
                cfg[:, 3] = rng.choice([0.025, 0.035, 0.045, 0.060], size=B).astype(np.float32)
                cfg[:, 4] = is_non_seed
                cfg[:, 5] = rng.choice([OV_KEEP, OV_NITRO, OV_EXCEED, OV_BOTH], size=B).astype(np.float32) * is_non_seed
                cfg[:, 6] = rng.choice([2, 3, 4], size=B).astype(np.float32)
                cfg[:, 7] = 0.0
                cfg[:, 8] = float(max(1, int(st_len)))
                cfg[:, 9] = rng.choice([0.0, 180.0, 260.0, 340.0], size=B).astype(np.float32) * is_non_seed
                cfg[0, 1:] = [0.0, 0.0, 0.045, 0.0, float(OV_KEEP), 2.0, 0.0, float(max(1, int(st_len))), 0.0]

                seed_slice = base_wk[ws + s0_cur : min(int(base_wk.shape[0]), ws + s0_cur + st_len + 16)]
                last_telem = self.engine.rollout_macro_batch_8ms(
                    torch.as_tensor(cfg, device=self.engine.device, dtype=torch.float32),
                    int(st_len),
                    start_tick=ws + s0_cur,
                    seg_offset=s0_cur,
                    finish_line_prog=self.engine.finish_line_prog_m or None,
                    seed_wk_k=seed_slice if seed_slice.shape[0] > 0 else None,
                    record_wk=True,
                    reset_rdown_state=(st_i == 0),
                    solver_fast=True,
                    deactivate_done=False,
                )
                if last_telem.recorded_wk is not None:
                    rec_chunks.append(last_telem.recorded_wk[:st_len, :B, :].detach().cpu().numpy().astype(np.int32))
                tot_walls += last_telem.wall_ticks[:B].detach().cpu().numpy().astype(np.int32)
                tot_resc += last_telem.rescues[:B].detach().cpu().numpy().astype(np.int32)
                tot_air += last_telem.airborne_starts[:B].detach().cpu().numpy().astype(np.int32)
                tot_slams += last_telem.heavy_slams[:B].detach().cpu().numpy().astype(np.int32)
                tot_wall_drop = np.maximum(tot_wall_drop, last_telem.max_wall_drop_kmh[:B].detach().cpu().numpy())
                ld = getattr(self.engine.vec_env, "live_device", None)
                s_map = getattr(ld, "s", {}) if ld is not None else {}
                if isinstance(s_map, Mapping) and "pos" in s_map:
                    cur_p = s_map["pos"][:B, :3].detach().cpu().numpy().astype(np.float32)
                    arc_len += np.linalg.norm(cur_p - prev_stage_pos, axis=-1).astype(np.float32)
                    if st_i == 1:
                        apex_pos = cur_p.copy()
                    prev_stage_pos = cur_p
                s0_cur += st_len

            if not rec_chunks or last_telem is None:
                return [base_wk[ws:we].copy()]
            full_rec = np.concatenate(rec_chunks, axis=0)[:W]  # [W, B, 7]
            p_prog = last_telem.prog_m[:B].detach().cpu().numpy().astype(np.float32)
            p_spd = (last_telem.speed_kmh[:B].detach().cpu().numpy() / 3.6).astype(np.float32)
            p_en = np.zeros((B,), dtype=np.float32)
            exit_gate = evaluate_beam_exit_validity_and_gains(
                p_prog=p_prog,
                p_spd=p_spd,
                p_en=p_en,
                p_walls=tot_walls,
                p_wall_drop_kmh=tot_wall_drop,
                p_heavy_slams=tot_slams,
                p_rescues=tot_resc,
                p_crossed=np.zeros((B,), dtype=np.bool_),
                p_cross_time=np.zeros((B,), dtype=np.float32),
                p_cross_spd=p_spd,
                p_cross_en=p_en,
                elapsed_ms=float(W * self.engine.tick_ms),
                seed_time_500_ms=0.0,
                seed_cross_t=W + 1,
                w_end_common=W,
                seed_prog_at_wend=seed_prog_we,
                seed_spd_at_wend_mps=seed_spd_we_mps,
                steps_done=W,
                last_clean_count=int(np.sum((tot_walls <= 24) & (tot_wall_drop <= 5.0) & (tot_slams == 0) & (tot_resc == 0))),
                max_exit_spd_mps=MAX_PHYSICAL_EXIT_SPEED_MPS,
            )
            valid = exit_gate["val_p"] & (tot_air == 0) & (tot_slams == 0)
            apex_lat = self._compute_raceline_lat_err_batch(apex_pos, raceline)
            chosen_idxs = select_corner_pareto_candidates(
                exit_gain_ms=exit_gate["stage1_gain_ms"],
                apex_lat_err_m=apex_lat,
                arc_len_m=arc_len,
                valid_mask=valid,
                raceline_arc_weight=self.raceline_arc_weight,
                top_k=min(B, 256),
            )
            out_cands: list[np.ndarray] = [base_wk[ws:we].copy()]
            seen_s: set[bytes] = {out_cands[0].tobytes()}
            for ci in chosen_idxs:
                arr_c = sanitize_want_keys_sub(full_rec[:, ci, :], prev_row=prev_r)
                sig = arr_c.tobytes()
                if sig not in seen_s:
                    seen_s.add(sig)
                    out_cands.append(arr_c)
            return out_cands

        # Path B (CPU mock / non-macro vec_env): genuine 3-stage Entry->Apex->Exit schedule synthesis + Pareto filter
        raw_cands = synthesize_corner_multistage_candidates(
            base_wk[ws:we],
            ddir,
            num_variants=min(B, 256),
            prev_row=prev_r,
            seed=2041 + ws * 13,
        )
        n_c = len(raw_cands)
        if n_c <= 1:
            return raw_cands
        opt._restore_window_start_state(cur_dict, ws, n_c)
        wk_batch = np.zeros((W, B, 7), dtype=np.uint8)
        wk_batch[:, :, 0] = 1
        act_mask = np.zeros((B,), dtype=np.int32)
        for j, c_wk in enumerate(raw_cands):
            wk_batch[:, j, :] = c_wk.astype(np.uint8)
            act_mask[j] = 1
        mid_k = max(1, int(round(0.62 * W)))
        t_mid = self.engine.rollout_batch_8ms(
            wk_batch[:mid_k],
            active_mask=act_mask,
            start_tick=ws,
            solver_fast=True,
            deactivate_done=False,
        )
        ld = getattr(self.engine.vec_env, "live_device", None)
        s_map = getattr(ld, "s", {}) if ld is not None else {}
        if isinstance(s_map, Mapping) and "pos" in s_map:
            apex_pos = s_map["pos"][:n_c, :3].detach().cpu().numpy().astype(np.float32)
        else:
            apex_pos = np.tile(start_pos[None, :], (n_c, 1))
        arc_mid = np.linalg.norm(apex_pos - start_pos[None, :], axis=-1).astype(np.float32)

        t_end = self.engine.rollout_batch_8ms(
            wk_batch[mid_k:],
            active_mask=act_mask,
            start_tick=ws + mid_k,
            solver_fast=True,
            deactivate_done=False,
        )
        if isinstance(s_map, Mapping) and "pos" in s_map:
            exit_pos = s_map["pos"][:n_c, :3].detach().cpu().numpy().astype(np.float32)
        else:
            exit_pos = apex_pos.copy()
        arc_len = arc_mid + np.linalg.norm(exit_pos - apex_pos, axis=-1).astype(np.float32)

        tot_walls = (t_mid.wall_ticks[:n_c] + t_end.wall_ticks[:n_c]).detach().cpu().numpy().astype(np.int32)
        tot_resc = np.maximum(
            t_mid.rescues[:n_c].detach().cpu().numpy().astype(np.int32),
            t_end.rescues[:n_c].detach().cpu().numpy().astype(np.int32),
        )
        tot_air = (t_mid.airborne_starts[:n_c] + t_end.airborne_starts[:n_c]).detach().cpu().numpy().astype(np.int32)
        tot_slams = (t_mid.heavy_slams[:n_c] + t_end.heavy_slams[:n_c]).detach().cpu().numpy().astype(np.int32)
        p_prog = t_end.prog_m[:n_c].detach().cpu().numpy().astype(np.float32)
        p_spd = (t_end.speed_kmh[:n_c].detach().cpu().numpy() / 3.6).astype(np.float32)
        p_en = np.zeros((n_c,), dtype=np.float32)
        exit_gate = evaluate_beam_exit_validity_and_gains(
            p_prog=p_prog,
            p_spd=p_spd,
            p_en=p_en,
            p_walls=tot_walls,
            p_wall_drop_kmh=(t_mid.max_wall_drop_kmh[:n_c] + t_end.max_wall_drop_kmh[:n_c]).detach().cpu().numpy(),
            p_heavy_slams=tot_slams,
            p_rescues=tot_resc,
            p_crossed=np.zeros((n_c,), dtype=np.bool_),
            p_cross_time=np.zeros((n_c,), dtype=np.float32),
            p_cross_spd=p_spd,
            p_cross_en=p_en,
            elapsed_ms=float(W * self.engine.tick_ms),
            seed_time_500_ms=0.0,
            seed_cross_t=W + 1,
            w_end_common=W,
            seed_prog_at_wend=seed_prog_we,
            seed_spd_at_wend_mps=seed_spd_we_mps,
            steps_done=W,
            last_clean_count=int(np.sum((tot_walls <= 24) & ((t_mid.max_wall_drop_kmh[:n_c] + t_end.max_wall_drop_kmh[:n_c]).detach().cpu().numpy() <= 5.0) & (tot_slams == 0) & (tot_resc == 0))),
            max_exit_spd_mps=MAX_PHYSICAL_EXIT_SPEED_MPS,
        )
        valid = exit_gate["val_p"] & (tot_air == 0) & (tot_slams == 0)
        apex_lat = self._compute_raceline_lat_err_batch(apex_pos, raceline)
        chosen_idxs = select_corner_pareto_candidates(
            exit_gain_ms=exit_gate["stage1_gain_ms"],
            apex_lat_err_m=apex_lat,
            arc_len_m=arc_len,
            valid_mask=valid,
            raceline_arc_weight=self.raceline_arc_weight,
            top_k=min(n_c, 128),
        )
        ranked: list[np.ndarray] = [raw_cands[0]]
        for ci in chosen_idxs:
            if ci != 0:
                ranked.append(raw_cands[ci])
        return ranked

    def run(
        self,
        seed_json: str | Path,
        *,
        out_dir: str | Path,
        raceline_json: str | Path | None = None,
        handoff_dir: str | Path | None = None,
        top_corners: int = 6,
        start_tick_min: int = 0,
        end_tick_max: int = 0,
        verify_js: bool = False,
        base_prof: TrajectoryProfile | None = None,
    ) -> dict[str, Any]:
        out_root = Path(out_dir)
        assert_scheme_a_clean(seed_json, out_root, raceline_json, handoff_dir)
        out_root.mkdir(parents=True, exist_ok=True)

        if base_prof is not None:
            prof = base_prof
        else:
            seed_wk, _ = load_seed_want_keys(seed_json, strict=True)
            prof = self.engine.profile_trajectory(seed_wk, snapshot_stride=20, capture_snapshots=True)

        rl: PureGeomRaceline | None = None
        targets: list[tuple[int, int, int]] = []
        if raceline_json is not None and str(raceline_json).strip():
            rl = load_pure_geom_raceline(raceline_json)
            diag = diagnose_trace_against_raceline(prof.pos_xyz, prof.speed_kmh, rl)
            for row in diag:
                cs, ce = int(row["start_tick"]), int(row["end_tick"])
                if int(start_tick_min) > 0 and ce <= int(start_tick_min):
                    continue
                if int(end_tick_max) > 0 and cs >= int(end_tick_max):
                    continue
                sl_mean = float(np.mean(prof.slip_rad[cs:ce]))
                targets.append((max(int(start_tick_min), cs), min(int(end_tick_max) or prof.ticks, ce), 1 if sl_mean >= 0.0 else -1))

        if not targets:
            for blk in detect_scrub_drift_blocks(prof, start_tick_min=start_tick_min, end_tick_max=end_tick_max):
                we_cap = int(end_tick_max) if int(end_tick_max) > 0 else prof.ticks
                targets.append((max(0, blk.start_tick - 16), min(prof.ticks, we_cap, blk.end_tick + 24), blk.direction))

        targets = targets[: max(1, int(top_corners))]
        opt = WindowOptimizer(self.engine, max_wall_ticks=24, max_wall_drop_kmh=5.0, handoff_min_gain_ms=self.handoff_min_gain_ms)
        cur_dict = prof.as_legacy_dict()
        handoffs_written: list[str] = []
        rng = np.random.default_rng(2041 + int(start_tick_min))

        for cs, ce, ddir in targets:
            ws = max(0, (cs // 20) * 20)
            we_lim = int(end_tick_max) if int(end_tick_max) > 0 else int(cur_dict["ticks"])
            we = min(int(cur_dict["ticks"]), we_lim, ce)
            if we - ws < 12:
                continue
            cands = self._search_corner_multistage_29macro(
                opt,
                cur_dict,
                ws=ws,
                we=we,
                ddir=ddir,
                raceline=rl,
                rng=rng,
            )
            cands.extend(materialize_joint_rlink_kuaila(cur_dict["wk"][ws:we], ddir=ddir, limit=24))
            cands = list({cand.tobytes(): cand for cand in cands}.values())
            upd, st = opt.eval_and_accept_micro_batch(
                cur_dict,
                w_start=ws,
                w_end=we,
                cand_list_wk=cands,
                to_finish=False,
                handoff_dir=handoff_dir,
                handoff_source="corner_rebuilder",
                seed_race_ms=int(prof.race_ms),
            )
            if st.get("handoffs"):
                handoffs_written.extend(st["handoffs"])
            if upd is not None and st.get("accepted"):
                cur_dict = upd

        out_json = out_root / "corner_rebuilder_best_8ms_fingering.json"
        export_8ms_fingering_json(
            out_json,
            cur_dict["wk"],
            resolved=self.engine.resolved,
            race_ms=int(cur_dict["race_ms"]),
            airborne_starts=int(cur_dict["airborne_starts"]),
            wall_ticks=int(cur_dict["wall_ticks"]),
            rescues=int(cur_dict["rescues"]),
            source="gpu_engine_corner_rebuilder",
        )
        if verify_js and int(cur_dict["race_ms"]) < int(prof.race_ms):
            gate = self.engine.verify_trajectory(out_json, max_wall_ticks=24, max_wall_drop_kmh=5.0)
            if not gate.passed:
                raise RuntimeError(f"CornerRebuilder Triple Admission Gate failed: {gate.reason}")

        summary = {
            "corners_targeted": len(targets),
            "seed_race_ms": int(prof.race_ms),
            "final_race_ms": int(cur_dict["race_ms"]),
            "airborne_starts": int(cur_dict["airborne_starts"]),
            "handoffs": handoffs_written,
            "out_json": str(out_json),
        }
        _atomic_write_json(out_root / "corner_rebuilder_summary.json", summary)
        return summary


# ---------------------------------------------------------------------------
# 5. Closed-Loop 3-Way Rejoin / RL Handoff Casher (V23.1 Causal Masking)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class HandoffItem:
    """Canonical handoff prefix candidate loaded from ``.npz``."""

    path: Path
    source: str
    w_start: int
    w_end: int
    stage1_gain_ms: float
    seed_race_ms: int
    prefix_wk: np.ndarray
    prefix_sha256: str
    exit_obs: np.ndarray | None = None


def load_and_sort_handoffs(
    handoff_dir: str | Path,
    *,
    total_seed_ticks: int = 12000,
    min_gain_ms: float = 5.0,
    max_stale_ms: int = 250,
    current_best_race_ms: int = 0,
    max_items: int = 64,
) -> list[HandoffItem]:
    """Load ``v205-window-handoff-v1`` ``.npz`` candidates ordered backward by ``w_end`` (Bellman order)."""
    d = Path(handoff_dir)
    assert_scheme_a_clean(d)
    if not d.is_dir():
        return []
    items: list[HandoffItem] = []
    seen_sha: set[str] = set()
    for p in sorted(d.glob("*.npz")):
        if not is_scheme_a_clean(p):
            continue
        try:
            z = np.load(p, allow_pickle=False)
            if "prefix_wk" not in z:
                continue
            pre = sanitize_want_keys_sub(np.asarray(z["prefix_wk"], dtype=np.int32))
            meta: dict[str, Any] = {}
            if "meta_json" in z:
                meta = json.loads(str(z["meta_json"].item()))
            assert_scheme_a_clean(meta.get("source"), meta.get("seed_path"))
            gain = float(meta.get("stage1_gain_ms", meta.get("gain_ms", 0.0)))
            if gain < float(min_gain_ms):
                continue
            s_rms = int(meta.get("seed_race_ms", 0) or 0)
            if int(current_best_race_ms) > 0 and s_rms > 0 and (s_rms - int(current_best_race_ms)) > int(max_stale_ms):
                continue
            we = int(meta.get("w_end") or pre.shape[0])
            ws = int(meta.get("w_start") or max(0, we - 400))
            if we <= 0 or we > int(total_seed_ticks) + 400:
                continue
            sha = str(meta.get("prefix_sha256") or compute_wk_sha256(pre))
            if sha in seen_sha:
                continue
            seen_sha.add(sha)
            exit_obs_arr = np.asarray(z["exit_obs"], dtype=np.float32) if "exit_obs" in z else None
            items.append(
                HandoffItem(
                    path=p,
                    source=str(meta.get("source") or "window_optimizer"),
                    w_start=ws,
                    w_end=we,
                    stage1_gain_ms=gain,
                    seed_race_ms=s_rms,
                    prefix_wk=pre[:we],
                    prefix_sha256=sha,
                    exit_obs=exit_obs_arr,
                )
            )
        except Exception:  # noqa: BLE001
            continue

    items.sort(key=lambda it: (it.w_end, it.stage1_gain_ms), reverse=True)
    return items[: max(1, int(max_items))]


def concat_prefix_and_rl_suffix_8ms(prefix_wk: np.ndarray, suffix_wk: np.ndarray) -> np.ndarray:
    """Losslessly splice an 8ms ``prefix_wk`` and ``suffix_wk`` respecting boundary ``held_keys``."""
    pre = sanitize_want_keys_sub(np.asarray(prefix_wk, dtype=np.int32))
    if suffix_wk.shape[0] == 0:
        return pre
    boundary_held = compute_final_held_7(pre)
    suf = sanitize_want_keys_sub(np.asarray(suffix_wk, dtype=np.int32), prev_row=boundary_held)
    return np.concatenate([pre, suf], axis=0)


def compute_phase_shift_k0(cand_prog_m: float, seed_prog_m: np.ndarray, w_end: int) -> int:
    """Find spatial progress-matched tick offset ``k0 = t_match - w_end`` along ``seed_prog_m``."""
    arr = np.asarray(seed_prog_m, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return 0
    idx = int(np.argmin(np.abs(arr - float(cand_prog_m))))
    return idx - int(w_end)


def build_phase_shifted_suffixes(
    prefix_wk: np.ndarray,
    seed_wk: np.ndarray,
    w_end: int,
    k0: int,
    *,
    offsets: Sequence[int] = (-6, -4, -3, -2, -1, 0, 1, 2, 3, 4, 6, 8, 12),
) -> list[np.ndarray]:
    """Build boundary-sanitized open-loop phase-shifted full trajectories around ``w_end + k0``."""
    T = int(seed_wk.shape[0])
    out: list[np.ndarray] = []
    for off in offsets:
        t_m = max(1, min(T - 1, int(w_end) + int(k0) + int(off)))
        out.append(concat_prefix_and_rl_suffix_8ms(prefix_wk, seed_wk[t_m:]))
    return out


def load_v22_rl_policy(
    ckpt_path: str | Path,
    *,
    device: torch.device | str = "cpu",
    webclone: Path | None = None,
    checkpoint_data: Mapping[str, Any] | None = None,
) -> tuple[nn.Module, dict[str, Any]]:
    """Load V22/V23 RL checkpoint supporting ``122|123|124-d``, ``6|8-head``, ``independent|ar6``, ``ar=1|2``."""
    ensure_webclone_sys_path(webclone)
    try:
        from v22_macro_transformer import V22_NUM_HEADS, V22_OBS_DIM, build_v22_model  # noqa: PLC0415
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "Optional RL policy loader 'macro_ppo' requires v22_macro_transformer.py; "
            "core GPU simulation and pure-physics search do not depend on RL trainer modules."
        ) from exc

    p = Path(ckpt_path)
    assert_scheme_a_clean(p)
    dev = torch.device(device)
    ckpt = (
        dict(checkpoint_data)
        if checkpoint_data is not None
        else torch.load(p, map_location=dev, weights_only=False)
    )
    mcfg = dict(ckpt.get("model_config") or {})
    ckpt_args = dict(ckpt.get("args") or {})
    sd = ckpt["model_state_dict"]

    arch = str(mcfg.get("arch") or ckpt.get("arch") or ckpt_args.get("arch") or "macro_transformer")
    preset = str(ckpt_args.get("model_preset") or "default")
    use_obs_norm = bool(mcfg.get("use_obs_norm", ckpt_args.get("norm_obs", True)))

    obs_dim = int(mcfg.get("obs_dim", 0) or 0)
    if obs_dim <= 0:
        for norm_key in ("obs_norm.mean_f64", "obs_norm.mean_f32", "obs_norm.mean"):
            t_norm = sd.get(norm_key)
            if isinstance(t_norm, torch.Tensor) and t_norm.ndim >= 1 and int(t_norm.shape[0]) > 0:
                obs_dim = int(t_norm.shape[0])
                break
    if obs_dim <= 0:
        if bool(ckpt_args.get("obs_include_one_drift", False)):
            obs_dim = V22_OBS_DIM + 2
        elif bool(ckpt_args.get("obs_include_raw_steer", False)):
            obs_dim = V22_OBS_DIM + 1
        else:
            obs_dim = V22_OBS_DIM

    head_mode = str(mcfg.get("head_mode") or ckpt_args.get("head_mode") or "").strip().lower()
    if not head_mode:
        head_mode = "ar6" if ("actor_ar_head.base_head.weight" in sd or "ar_head.base_head.weight" in sd) else "independent"

    num_heads = int(mcfg.get("num_heads", 0) or 0)
    if num_heads <= 0:
        if isinstance(sd.get("actor_ar_head.base_head.weight"), torch.Tensor):
            num_heads = int(sd["actor_ar_head.base_head.weight"].shape[0])
        elif isinstance(sd.get("ar_head.base_head.weight"), torch.Tensor):
            num_heads = int(sd["ar_head.base_head.weight"].shape[0])
        elif isinstance(sd.get("actor_head.weight"), torch.Tensor):
            num_heads = int(sd["actor_head.weight"].shape[0])
        else:
            num_heads = 8 if bool(ckpt_args.get("enable_rdown_head", ckpt_args.get("enable_rdown_action", False))) else V22_NUM_HEADS

    ar_hidden = int(mcfg.get("ar_hidden", 0) or ckpt_args.get("ar_hidden", 0) or 0)
    if ar_hidden <= 0 and isinstance(sd.get("actor_ar_head.ctx_proj.weight"), torch.Tensor):
        ar_hidden = int(sd["actor_ar_head.ctx_proj.weight"].shape[0])
    if ar_hidden <= 0 and isinstance(sd.get("ar_head.ctx_proj.weight"), torch.Tensor):
        ar_hidden = int(sd["ar_head.ctx_proj.weight"].shape[0])
    if ar_hidden <= 0:
        ar_hidden = 64

    obs_norm_clip = float(mcfg.get("obs_norm_clip", ckpt_args.get("obs_norm_clip", 10.0)))
    action_repeat = int(ckpt_args.get("action_repeat", mcfg.get("action_repeat", 2)) or 2)
    sboost_protect_nitro_ms = float(ckpt_args.get("sboost_protect_nitro_ms", mcfg.get("sboost_protect_nitro_ms", 250.0)))
    sboost_dual_rlink_ms = float(ckpt_args.get("sboost_dual_rlink_ms", mcfg.get("sboost_dual_rlink_ms", 0.0)))
    rdown_sustained_2x8ms = bool(ckpt_args.get("rdown_sustained_2x8ms", True))
    mask_invalid_actions = bool(
        ckpt_args.get("mask_invalid_entropy", ckpt_args.get("mask_invalid_actions", mcfg.get("mask_invalid_actions", False)))
    )

    model = build_v22_model(
        arch=arch,
        preset=preset,
        obs_dim=obs_dim,
        num_heads=num_heads,
        hidden=int(mcfg.get("hidden", 0)),
        num_blocks=int(mcfg.get("num_blocks", 0)),
        ffn_mult=int(mcfg.get("ffn_mult", 0)),
        d_model=int(mcfg.get("d_model", 0)),
        n_heads=int(mcfg.get("n_heads", 0)),
        tf_layers=int(mcfg.get("tf_layers", 0)),
        tf_ffn_mult=int(mcfg.get("tf_ffn_mult", 0)),
        strat_dim=int(mcfg.get("strat_dim", 0)),
        logit_clamp=float(mcfg.get("logit_clamp", 12.0)),
        obs_norm_clip=obs_norm_clip,
        use_obs_norm=use_obs_norm,
        head_mode=head_mode,
        ar_hidden=ar_hidden,
    ).to(dev)
    model.load_state_dict(sd, strict=True)
    model.eval()
    return model, {
        "arch": arch,
        "key_mode": str(ckpt_args.get("key_mode", "direct")),
        "obs_dim": obs_dim,
        "num_heads": num_heads,
        "head_mode": head_mode,
        "ar_hidden": ar_hidden,
        "action_repeat": action_repeat,
        "obs_include_raw_steer": bool(obs_dim > V22_OBS_DIM),
        "obs_include_one_drift": bool(obs_dim >= V22_OBS_DIM + 2),
        "enable_rdown_action": bool(num_heads > V22_NUM_HEADS),
        "sboost_protect_nitro_ms": sboost_protect_nitro_ms,
        "sboost_dual_rlink_ms": sboost_dual_rlink_ms,
        "rdown_sustained_2x8ms": rdown_sustained_2x8ms,
        "mask_invalid_actions": mask_invalid_actions,
        "raceline_json": str(mcfg.get("raceline_json") or ckpt_args.get("raceline_json") or ""),
        "state": dict(ckpt.get("state") or {}),
    }


def sync_adapter_from_handoff_state(
    rl_adapter: Any,
    handoff_state: Mapping[str, Any],
    *,
    max_extra_dec_steps: int = 8000,
) -> torch.Tensor:
    """Broadcast ``handoff_state`` into ``rl_adapter`` in-place preserving static ``data_ptr()``s (`122|123|124-d`)."""
    V22_OBS_DIM = 122
    B = int(rl_adapter.envs)
    dev = rl_adapter.device
    ar = int(getattr(rl_adapter, "action_repeat", 2))
    if hasattr(rl_adapter.vec_env, "auto_reset"):
        rl_adapter.vec_env.auto_reset = False
    snap_obj = handoff_state["snap_env"]
    if hasattr(snap_obj, "restore") and callable(snap_obj.restore):
        snap_obj.restore(0)
    else:
        src_idx = torch.zeros((B,), dtype=torch.long, device=dev)
        dst_idx = torch.arange(B, dtype=torch.long, device=dev)
        rl_adapter.vec_env.restore_snapshot(snap_obj, src_indices=src_idx, dst_indices=dst_idx)

    init_dec = int(handoff_state["init_dec_steps_ar1"] if (ar == 1 and "init_dec_steps_ar1" in handoff_state) else handoff_state["init_dec_steps"])
    needed_steps = init_dec + max(100, int(max_extra_dec_steps))
    if rl_adapter.official_max_decision_steps < needed_steps:
        rl_adapter.official_max_decision_steps = needed_steps
    if rl_adapter.max_decision_steps < needed_steps:
        rl_adapter.max_decision_steps = needed_steps

    h3_t = torch.as_tensor(handoff_state["init_held_3"], device=dev, dtype=torch.int32).view(1, 3)
    pa6_src = handoff_state["init_prev_act_6_ar1"] if (ar == 1 and "init_prev_act_6_ar1" in handoff_state) else handoff_state["init_prev_act_6"]
    pa6_t = torch.as_tensor(pa6_src, device=dev, dtype=torch.float32).view(1, 6)
    init_air = int(handoff_state["init_airborne_ticks_ar1"] if (ar == 1 and "init_airborne_ticks_ar1" in handoff_state) else handoff_state["init_airborne_ticks"])
    init_slip = float(handoff_state["init_prev_slip_ar1"] if (ar == 1 and "init_prev_slip_ar1" in handoff_state) else handoff_state["init_prev_slip"])

    rl_adapter.held_3.copy_(h3_t.expand(B, 3))
    rl_adapter.held_up.fill_(int(handoff_state["init_held_up"]))
    if hasattr(rl_adapter, "raw_steer_sign") and isinstance(rl_adapter.raw_steer_sign, torch.Tensor):
        rl_adapter.raw_steer_sign.fill_(float(handoff_state.get("init_raw_steer_sign", 0.0)))
    rl_adapter.prev_act_6.copy_(pa6_t.expand(B, 6))
    rl_adapter.airborne_ticks.fill_(init_air)
    rl_adapter.prev_slip.fill_(init_slip)
    rl_adapter.prev_route_dist.copy_(rl_adapter.vec_env.route_dist[:B])
    rl_adapter.decision_steps.fill_(init_dec)
    rl_adapter.episode_wall_hits.fill_(int(handoff_state["prefix_wall_hits"]))
    rl_adapter.episode_rescues.fill_(int(handoff_state["prefix_rescues"]))
    rl_adapter.episode_heavy_wall_slams.fill_(int(handoff_state["prefix_heavy_slams"]))
    rl_adapter._last_episode_wall_hits.copy_(rl_adapter.episode_wall_hits)
    rl_adapter._last_episode_rescues.copy_(rl_adapter.episode_rescues)
    rl_adapter._last_episode_heavy_wall_slams.copy_(rl_adapter.episode_heavy_wall_slams)
    rl_adapter.last_wall_drop_kmh.zero_()
    rl_adapter.last_speed_kmh.zero_()
    rl_adapter.last_physics_state.zero_()
    rl_adapter.last_step_rescued.zero_()
    rl_adapter.tail_buf.zero_()
    for attr_z in ("_done_0", "_done_mask_i32", "_ended_0", "_ended_any", "_wk_sub0", "_wk_sub1"):
        t_z = getattr(rl_adapter, attr_z, None)
        if isinstance(t_z, torch.Tensor):
            t_z.zero_()
    sub1_t = getattr(rl_adapter, "_sub1_active", None)
    if isinstance(sub1_t, torch.Tensor):
        sub1_t.fill_(1)
    wk_env_t = getattr(rl_adapter.vec_env, "want_keys", None)
    if isinstance(wk_env_t, torch.Tensor):
        wk_env_t.zero_()
    rl_adapter._rec_len = 0
    rl_adapter.reset_audit_counters()

    asm_out = getattr(rl_adapter, "_asm_obs_buf", rl_adapter.obs_buf)
    rl_adapter.assembler.compute(
        held_3=rl_adapter.held_3,
        prev_act_6=rl_adapter.prev_act_6,
        airborne_ticks=rl_adapter.airborne_ticks,
        prev_slip=rl_adapter.prev_slip,
        out=asm_out,
    )
    obs_cols = int(rl_adapter.obs_buf.shape[1])
    if bool(getattr(rl_adapter, "obs_include_raw_steer", False)) or obs_cols > V22_OBS_DIM:
        fill_extra = getattr(rl_adapter, "_fill_extra_obs_dims_into", None)
        if callable(fill_extra):
            fill_extra(asm_out, rl_adapter.obs_buf)
        else:
            rl_adapter.obs_buf[:, :V22_OBS_DIM].copy_(asm_out)
            if obs_cols > V22_OBS_DIM:
                rl_adapter.obs_buf[:, V22_OBS_DIM].copy_(rl_adapter.raw_steer_sign[:B])
            if obs_cols >= V22_OBS_DIM + 2:
                fp = getattr(getattr(rl_adapter.vec_env, "live_device", None), "f_pack", None)
                if isinstance(fp, torch.Tensor) and fp.ndim == 2 and fp.shape[0] > 2:
                    rl_adapter.obs_buf[:, V22_OBS_DIM + 1].copy_((fp[2, :B] != 0.0).to(dtype=torch.float32))
                else:
                    rl_adapter.obs_buf[:, V22_OBS_DIM + 1].zero_()
    elif asm_out.data_ptr() != rl_adapter.obs_buf.data_ptr():
        rl_adapter.obs_buf.copy_(asm_out)
    rl_adapter.final_obs_buf.copy_(rl_adapter.obs_buf)
    return rl_adapter.obs_buf


def sample_v22_policy_actions_into(
    rl_model: nn.Module,
    obs: torch.Tensor,
    temp_vec: torch.Tensor,
    out_act_u8: torch.Tensor,
    *,
    autocast_type: str = "cpu",
    bf16_on: bool = False,
    per_slot_det: bool = False,
    mask_invalid_actions: bool = False,
    key_mode: str = "direct",
    sboost_protect_nitro_ms: float = 250.0,
    sboost_dual_rlink_ms: float = 0.0,
) -> None:
    """Sample ``independent`` or ``ar6`` (6/8-head) actions with V23.1 causal action masking.

    When ``mask_invalid_actions=True``, applies ``compute_v22_action_valid_mask`` (including causal
    ``h6: Shift==1`` and ``h7: Shift==1 & h6==0``) BEFORE writing ``out_act_u8`` and BEFORE feeding
    ``a_k`` into ``ar6`` downstream ``act_ctx`` (zero future/non-causal leakage).
    """
    V22_OBS_DIM = 122
    B = int(obs.shape[0])
    n_h_out = int(out_act_u8.shape[1])
    km_str = str(key_mode or "direct")
    vmask_base: torch.Tensor | None = None
    if bool(mask_invalid_actions):
        from .policy_actions import compute_v22_action_valid_mask  # noqa: PLC0415

        vmask_base = compute_v22_action_valid_mask(
            # Keep the optional one_drift feature at obs[..., 123] available
            # to the RDown causal mask; the physical mask only reads the
            # established raw fields through index 121.
            obs,
            key_mode=km_str,
            num_heads=n_h_out,
            sboost_protect_nitro_ms=float(sboost_protect_nitro_ms),
            sboost_dual_rlink_ms=float(sboost_dual_rlink_ms),
        )

    head_mode = str(getattr(rl_model, "head_mode", "independent")).strip().lower()
    ar_head = getattr(rl_model, "actor_ar_head", None) or getattr(rl_model, "ar_head", None)
    if head_mode == "ar6" and ar_head is not None and hasattr(rl_model, "_forward_actor_features_only"):
        if hasattr(rl_model, "_norm_obs"):
            obs_n = rl_model._norm_obs(obs)
        elif hasattr(rl_model, "normalize_obs"):
            obs_n = rl_model.normalize_obs(obs)
        else:
            obs_n = obs.float()
        h_a = rl_model._forward_actor_features_only(obs_n, use_bf16=bf16_on)
        clamp_val = float(getattr(rl_model, "logit_clamp", 12.0))
        with torch.amp.autocast(device_type=autocast_type, enabled=False):
            hf = h_a.float()
            base = ar_head.base_head(hf)
            ctx = ar_head.ctx_proj(hf)
            act_ctx = torch.zeros((B, int(ar_head.ar_hidden)), device=hf.device, dtype=torch.float32)
            w_act = ar_head.act_in.weight
            n_h = min(int(ar_head.num_heads), n_h_out)
            a2_f: torch.Tensor | None = None
            a6_f: torch.Tensor | None = None
            is_det = (temp_vec[:, 0] <= 0.0) if per_slot_det else None
            t_safe = temp_vec[:, 0].clamp(min=1e-4) if per_slot_det else (temp_vec[1:, 0].clamp(min=1e-4) if B > 1 else None)
            for k in range(n_h):
                h_k = torch.nn.functional.silu(ctx + act_ctx + ar_head.head_embed[:, k, :])
                logit_k = base[:, k] + ar_head.ar_out(h_k).squeeze(-1)
                if clamp_val > 0.0:
                    logit_k = logit_k.clamp(-clamp_val, clamp_val)
                if per_slot_det and is_det is not None and t_safe is not None:
                    det_k = (logit_k > 0.0).to(dtype=torch.float32)
                    samp_k = torch.bernoulli(torch.sigmoid(logit_k / t_safe))
                    a_k = torch.where(is_det, det_k, samp_k)
                else:
                    a0 = (logit_k[:1] > 0.0).to(dtype=torch.float32)
                    if B > 1 and t_safe is not None:
                        a_s = torch.bernoulli(torch.sigmoid(logit_k[1:] / t_safe))
                        a_k = torch.cat([a0, a_s], dim=0)
                    else:
                        a_k = a0
                if vmask_base is not None:
                    vm_k = vmask_base[:, k]
                    if km_str == "direct":
                        one_drift = (obs[:, 123] > 0.5) if obs.shape[-1] > 123 else torch.zeros((B,), dtype=torch.bool, device=obs.device)
                        if k == 6 and a2_f is not None:
                            vm_k = vm_k * ((a2_f > 0.5) | one_drift).to(dtype=torch.float32)
                        elif k == 7 and a2_f is not None and a6_f is not None:
                            vm_k = vm_k * (((a2_f > 0.5) | one_drift) & (a6_f < 0.5)).to(dtype=torch.float32)
                    a_k = a_k * vm_k
                if k == 2:
                    a2_f = a_k
                elif k == 6:
                    a6_f = a_k
                out_act_u8[:, k].copy_(a_k.to(dtype=torch.uint8))
                if k + 1 < n_h:
                    act_ctx = act_ctx + a_k.unsqueeze(-1) * w_act[:, k].unsqueeze(0)
        return

    with torch.amp.autocast(device_type=autocast_type, dtype=torch.bfloat16, enabled=bf16_on):
        logits, _ = rl_model(obs)
    lf = logits.float()
    n_h = min(int(lf.shape[1]), n_h_out)
    if per_slot_det:
        is_det = (temp_vec[:, 0] <= 0.0).unsqueeze(-1)
        t_safe = temp_vec[:, :1].clamp(min=1e-4)
        det_a = (lf[:, :n_h] > 0.0).to(dtype=torch.float32)
        samp_a = torch.bernoulli(torch.sigmoid(lf[:, :n_h] / t_safe))
        acts_f = torch.where(is_det, det_a, samp_a)
    else:
        a0 = (lf[:1, :n_h] > 0.0).to(dtype=torch.float32)
        if B > 1:
            a_s = torch.bernoulli(torch.sigmoid(lf[1:, :n_h] / temp_vec[1:, :1].clamp(min=1e-4)))
            acts_f = torch.cat([a0, a_s], dim=0)
        else:
            acts_f = a0

    if vmask_base is not None:
        acts_f = acts_f * vmask_base[:, :n_h]
        if km_str == "direct":
            one_drift = (obs[:, 123] > 0.5) if obs.shape[-1] > 123 else torch.zeros((B,), dtype=torch.bool, device=obs.device)
            if n_h > 6:
                acts_f[:, 6] = acts_f[:, 6] * ((acts_f[:, 2] > 0.5) | one_drift).to(dtype=torch.float32)
            if n_h > 7:
                acts_f[:, 7] = acts_f[:, 7] * (((acts_f[:, 2] > 0.5) | one_drift) & (acts_f[:, 6] < 0.5)).to(dtype=torch.float32)
    out_act_u8[:, :n_h].copy_(acts_f.to(dtype=torch.uint8))


def partition_three_way_casher_queues(num_envs: int, *, relay_enabled: bool) -> dict[str, int]:
    """Compute V23.1 3-way Active-Track queue partition ``[0..q1) / [q1..q2) / [q2..B)``."""
    B = max(1, int(num_envs))
    if not relay_enabled:
        q1, q2 = B, B
    elif B >= 4:
        q1, q2 = B // 4, B // 2
    elif B >= 2:
        q1, q2 = 0, B // 2
    else:
        q1, q2 = 0, 0
    return {
        "q1_track": q1,
        "q2_relay": q2,
        "pure_track_slots": q1,
        "pure_bridge_slots": max(0, q2 - q1),
        "relay_slots": max(0, B - q2),
    }


def soft_bridge_envelope_match(
    cand_pos_xyz: np.ndarray, ref_pos_xyz: np.ndarray, cand_forward_xyz: np.ndarray, ref_forward_xyz: np.ndarray,
    cand_speed_kmh: float, ref_speed_kmh: float, *, max_pos_err_m: float = 2.2,
    max_body_yaw_err_deg: float = 10.0, max_speed_err_kmh: float = 8.0,
) -> dict[str, Any]:
    """Loose rejoin-to-bridge window; every proposed splice still requires full trajectory replay."""
    pos_err = float(np.linalg.norm(np.asarray(cand_pos_xyz, dtype=np.float32)[:3] - np.asarray(ref_pos_xyz, dtype=np.float32)[:3]))
    cy = math.atan2(float(cand_forward_xyz[0]), float(cand_forward_xyz[2]))
    ry = math.atan2(float(ref_forward_xyz[0]), float(ref_forward_xyz[2]))
    yaw = abs(math.degrees(math.atan2(math.sin(cy - ry), math.cos(cy - ry))))
    speed = abs(float(cand_speed_kmh) - float(ref_speed_kmh))
    return {"matched": pos_err <= max_pos_err_m and yaw <= max_body_yaw_err_deg and speed <= max_speed_err_kmh,
            "pos_err_m": pos_err, "body_yaw_err_deg": yaw, "speed_err_kmh": speed}


def build_micro_steer_bridge(*, lateral_error_m: float, yaw_error_deg: float, speed_error_kmh: float,
                             ticks: int = 32, nitro: bool = False, base_wk: np.ndarray | None = None,
                             drifting: bool = False) -> np.ndarray:
    """Overlay signed PD steering onto reference actions without changing boost/drift rhythm."""
    n = max(1, int(ticks))
    if base_wk is None:
        out = np.zeros((n, 7), dtype=np.int32)
        out[:, 0] = 1
        if nitro and n >= 1:
            out[0, 5] = 2
            if n > 1:
                out[1:, 5] = 1
    else:
        base = np.asarray(base_wk, dtype=np.int32)
        if base.ndim != 2 or base.shape[1] != 7 or len(base) < n:
            raise ValueError("base_wk must contain at least ticks rows with seven action columns")
        out = base[:n].copy()
    if not drifting:
        u_right = 0.8 * float(lateral_error_m) + 1.8 * math.radians(float(yaw_error_deg))
        for i in range(n):
            if int(out[i, 4]) != 0:
                continue
            if u_right > 0.08:
                out[i, 2], out[i, 3] = 0, 1
            elif u_right < -0.08:
                out[i, 2], out[i, 3] = 1, 0
    return out


def sanitize_open_loop_grounded_boosts(
    wk: np.ndarray, grounded_4w: np.ndarray, *, max_pending_ticks: int = 12,
    init_held: np.ndarray | None = None,
) -> np.ndarray:
    """Delay airborne boost starts until the first grounded frame, dropping starts that time out."""
    actions = np.asarray(wk, dtype=np.int32)
    if actions.ndim != 2 or actions.shape[1] != 7:
        raise ValueError("wk must have shape (T, 7)")
    grounded = np.asarray(grounded_4w, dtype=bool).reshape(-1)
    limit = max(0, int(max_pending_ticks))
    out = actions.copy()
    initial = np.zeros(7, dtype=np.int32) if init_held is None else np.asarray(init_held, dtype=np.int32).reshape(7)
    held = [bool(initial[0]), bool(initial[5]), bool(initial[6])]
    columns = (0, 5, 6)
    if len(out) and len(grounded) and not bool(grounded[0]):
        for stream, col in enumerate(columns):
            if held[stream]:
                out[0, col] = 1
    pending: list[tuple[int, int] | None] = [None, None, None]
    for tick in range(len(out)):
        is_grounded = tick >= len(grounded) or bool(grounded[tick])
        for stream, col in enumerate(columns):
            value = int(actions[tick, col])
            starts = value in (2, 3) if col == 0 else (value in (2, 3) or (value == 1 and not held[stream]))
            queued = pending[stream]
            if not is_grounded and held[stream] and queued is None:
                out[tick, col] = 1
                continue
            if not is_grounded and starts:
                if queued is None:
                    pending[stream] = (value, limit)
                out[tick, col] = 1 if held[stream] else 0
                continue
            if queued is not None:
                if is_grounded:
                    out[tick, col] = queued[0]
                    pending[stream] = None
                elif queued[1] <= 1:
                    pending[stream] = None
                    out[tick, col] = 1 if held[stream] else 0
                    continue
                else:
                    pending[stream] = (queued[0], queued[1] - 1)
                    out[tick, col] = 1 if held[stream] else 0
                    continue
            held[stream] = int(out[tick, col]) != 0
    cleaned = sanitize_want_keys_sub(out, prev_row=initial)
    if len(cleaned) and len(grounded) and not bool(grounded[0]):
        for stream, col in enumerate(columns):
            if held[stream]:
                cleaned[0, col] = 1
    return cleaned


def build_prefix_profile_cache(engine: KartCudaEngine, items: Sequence["HandoffItem"], *,
                               capture_obs_fn: Callable[..., list[Any]] | None = None) -> dict[str, dict[str, Any]]:
    """Profile prefixes once and retain endpoint snapshot/profile/obs for gate and casher reuse.

    Engine backends without a multi-profile telemetry API use the exact single-prefix replay;
    this preserves 0-ULP semantics while avoiding any second replay in HandoffCasher.
    """
    cache: dict[str, dict[str, Any]] = {}
    for item in items:
        key = str(item.prefix_sha256)
        if key in cache:
            continue
        prof = engine.profile_trajectory(item.prefix_wk, capture_snapshots=False, env_slot=0)
        snap = None
        if hasattr(engine.vec_env, "capture_snapshot"):
            try:
                snap = engine.vec_env.capture_snapshot([0])
            except (TypeError, RuntimeError, AttributeError):
                snap = None
        obs = item.exit_obs
        if obs is None and capture_obs_fn is not None:
            got = capture_obs_fn(engine.vec_env, [0], prefix_wks=[item.prefix_wk])
            obs = got[0] if got else None
        cache[key] = {"profile": prof, "snapshot": snap, "obs": obs}
    return cache


def check_6dof_body_yaw_bridge_match(
    *,
    cand_pos_xyz: np.ndarray,
    ref_pos_xyz: np.ndarray,
    cand_forward_xyz: np.ndarray,
    ref_forward_xyz: np.ndarray,
    cand_speed_kmh: float,
    ref_speed_kmh: float,
    cand_slip_rad: float,
    ref_slip_rad: float,
    max_pos_err_m: float = 0.12,
    max_body_yaw_err_deg: float = 0.6,
    max_slip_err_rad: float = 0.045,
    max_under_spd_kmh: float = 0.8,
    cand_physics_state: int | None = None,
    ref_physics_state: int | None = None,
    cand_boost_rem_ms: float | None = None,
    ref_boost_rem_ms: float | None = None,
    max_boost_rem_deficit_ms: float = 120.0,
    cand_dual_state: int | None = None,
    ref_dual_state: int | None = None,
    cand_drift_gauge: float | None = None,
    ref_drift_gauge: float | None = None,
    max_gauge_deficit: float = 450.0,
) -> dict[str, Any]:
    """Strict 6-DoF + boost/nitro splice gate using true BODY yaw ``atan2(forward_x, forward_z)``."""
    pos_err = float(np.linalg.norm(np.asarray(cand_pos_xyz, dtype=np.float32)[:3] - np.asarray(ref_pos_xyz, dtype=np.float32)[:3]))
    c_yaw = float(math.atan2(float(cand_forward_xyz[0]), float(cand_forward_xyz[2])))
    r_yaw = float(math.atan2(float(ref_forward_xyz[0]), float(ref_forward_xyz[2])))
    yaw_diff_rad = abs(math.atan2(math.sin(c_yaw - r_yaw), math.cos(c_yaw - r_yaw)))
    yaw_err_deg = math.degrees(yaw_diff_rad)
    slip_err = abs(math.atan2(math.sin(float(cand_slip_rad) - float(ref_slip_rad)), math.cos(float(cand_slip_rad) - float(ref_slip_rad))))
    under_spd = max(0.0, float(ref_speed_kmh) - float(cand_speed_kmh))

    boost_ok = True
    boost_rem_deficit_ms = 0.0
    gauge_deficit = 0.0
    if cand_physics_state is not None and ref_physics_state is not None:
        r_ps = int(ref_physics_state)
        c_ps = int(cand_physics_state)
        if r_ps in (3, 4, 10) and c_ps not in (3, 4, 10):
            boost_ok = False
        elif r_ps == 2 and c_ps not in (2, 3, 4, 10):
            boost_ok = False
    if cand_boost_rem_ms is not None and ref_boost_rem_ms is not None:
        boost_rem_deficit_ms = max(0.0, float(ref_boost_rem_ms) - float(cand_boost_rem_ms))
        if boost_rem_deficit_ms > float(max_boost_rem_deficit_ms):
            boost_ok = False
    if cand_dual_state is not None and ref_dual_state is not None:
        if int(ref_dual_state) > 0 and int(cand_dual_state) <= 0:
            boost_ok = False
    if cand_drift_gauge is not None and ref_drift_gauge is not None:
        gauge_deficit = max(0.0, float(ref_drift_gauge) - float(cand_drift_gauge))
        if gauge_deficit > float(max_gauge_deficit):
            boost_ok = False

    matched = (
        pos_err <= float(max_pos_err_m)
        and yaw_err_deg <= float(max_body_yaw_err_deg)
        and slip_err <= float(max_slip_err_rad)
        and under_spd <= float(max_under_spd_kmh)
        and boost_ok
    )
    return {
        "matched": bool(matched),
        "pos_err_m": pos_err,
        "body_yaw_err_deg": yaw_err_deg,
        "slip_err_rad": slip_err,
        "under_spd_kmh": under_spd,
        "boost_ok": bool(boost_ok),
        "boost_rem_deficit_ms": boost_rem_deficit_ms,
        "gauge_deficit": gauge_deficit,
    }


class _LightweightObsAssembler:
    """Backend-agnostic 122-d V22 observation assembler for CPU/mock & generic ``KartCudaEngine`` envs."""

    def __init__(self, engine: KartCudaEngine) -> None:
        self.engine = engine
        self.vec_env = engine.vec_env

    def compute(
        self,
        *,
        held_3: torch.Tensor,
        prev_act_6: torch.Tensor,
        airborne_ticks: torch.Tensor,
        prev_slip: torch.Tensor,
        out: torch.Tensor | None = None,
        env_mask: torch.Tensor | None = None,
    ) -> torch.Tensor:
        _ = (airborne_ticks, prev_slip, env_mask)
        B = self.engine.envs
        dev = self.engine.device
        buf = out if isinstance(out, torch.Tensor) else torch.zeros((B, 122), dtype=torch.float32, device=dev)
        buf.zero_()

        raw_ob = getattr(self.vec_env, "obs_buf", None)
        if isinstance(raw_ob, torch.Tensor) and raw_ob.ndim == 2 and int(raw_ob.shape[0]) >= B:
            n_cp = min(122, int(raw_ob.shape[1]))
            buf[:, :n_cp].copy_(raw_ob[:B, :n_cp].to(device=dev, dtype=torch.float32))

        ld = getattr(self.vec_env, "live_device", None)
        s = getattr(ld, "s", {}) if ld is not None else {}
        n_pack = getattr(ld, "n_pack", None)
        f_pack = getattr(ld, "f_pack", None)

        if isinstance(s, Mapping) and "vel" in s and "forward" in s:
            vel = s["vel"][:B, :3].to(device=dev, dtype=torch.float32)
            fwd = s["forward"][:B, :3].to(device=dev, dtype=torch.float32)
            spd_mps = torch.linalg.vector_norm(vel, dim=-1)
            byaw = torch.atan2(fwd[:, 0], fwd[:, 2])
            vh = torch.hypot(vel[:, 0], vel[:, 2])
            vyaw = torch.where(vh > 1.0, torch.atan2(vel[:, 0], vel[:, 2]), byaw)
            slip = torch.atan2(torch.sin(vyaw - byaw), torch.cos(vyaw - byaw))
            buf[:, 0] = (spd_mps * 3.6) / 300.0
            buf[:, 11] = slip
        if isinstance(s, Mapping) and "pos" in s:
            pos = s["pos"][:B, :3].to(device=dev, dtype=torch.float32)
            buf[:, 2] = pos[:, 0] / 20.0
            buf[:, 3] = pos[:, 1] / 10.0
            buf[:, 4] = pos[:, 2] / 100.0

        g4 = self.engine.read_grounded_4w()
        buf[:, 116] = g4.to(dtype=torch.float32)

        drifting = held_3[:B, 2] != 0
        if isinstance(f_pack, torch.Tensor) and f_pack.shape[0] > 0:
            drifting = drifting | (f_pack[0, :B] > 0.5)
        buf[:, 13] = drifting.to(dtype=torch.float32)

        if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 38:
            ps = n_pack[35, :B]
            rem_ms = n_pack[36, :B]
            b50 = n_pack[34, :B]
            ex_g = n_pack[7, :B]
            dual_s = n_pack[38, :B]
            buf[:, 19] = ((ps == 3.0) | (ps == 4.0)).to(dtype=torch.float32)
            buf[:, 20] = (ps == 10.0).to(dtype=torch.float32)
            buf[:, 22] = rem_ms / 3000.0
            buf[:, 30] = (ex_g >= 100.0).to(dtype=torch.float32)
            buf[:, 87] = b50.clamp(0.0, 100.0) / 100.0
            buf[:, 88] = (b50 > 0.0).to(dtype=torch.float32)
            buf[:, 90] = torch.where(dual_s > 0.0, torch.full_like(dual_s, 0.8), torch.zeros_like(dual_s))

        nitro = getattr(self.vec_env, "nitro", None)
        if isinstance(nitro, torch.Tensor):
            nc = nitro[:B].to(device=dev, dtype=torch.float32)
            buf[:, 23] = nc / 2.0
            buf[:, 24] = (nc >= 1.0).to(dtype=torch.float32)

        buf[:, 110:116] = prev_act_6[:B, :6].to(device=dev, dtype=torch.float32)
        return buf


class _EngineClosedLoopAdapter:
    """Unified closed-loop V22/V23 policy stepping adapter directly on ``KartCudaEngine``."""

    def __init__(
        self,
        engine: KartCudaEngine,
        *,
        obs_dim: int = 123,
        num_heads: int = 8,
        action_repeat: int = 1,
        key_mode: str = "direct",
        enable_rdown_action: bool = True,
        rdown_sustained_2x8ms: bool = True,
        sboost_protect_nitro_ms: float = 250.0,
        sboost_dual_rlink_ms: float = 0.0,
        grounded_boost_guard: bool = True,
        raceline_json: str = "",
        rl_raceline_json: str | None = None,
    ) -> None:
        self.engine = engine
        self.vec_env = engine.vec_env
        self.envs = engine.envs
        self.device = engine.device
        self.obs_dim = max(122, int(obs_dim))
        self.num_heads = max(6, int(num_heads))
        self.action_repeat = 2 if int(action_repeat) >= 2 else 1
        self.key_mode = str(key_mode or "direct")
        self.enable_rdown_action = bool(enable_rdown_action) and (self.num_heads >= 8)
        self.rdown_sustained_2x8ms = bool(rdown_sustained_2x8ms)
        self.sboost_protect_nitro_ms = float(sboost_protect_nitro_ms)
        self.sboost_dual_rlink_ms = max(0.0, float(sboost_dual_rlink_ms))
        self.grounded_boost_guard = bool(grounded_boost_guard)
        self.obs_include_raw_steer = self.obs_dim > 122
        self.obs_include_one_drift = self.obs_dim >= 124
        self.raceline_json = str(raceline_json or "").strip()
        self.rl_raceline_json = str(rl_raceline_json if rl_raceline_json is not None else self.raceline_json).strip()

        B = self.envs
        dev = self.device
        self.official_max_decision_steps = 16000
        self.max_decision_steps = 16000

        self.held_3 = torch.zeros((B, 3), dtype=torch.int32, device=dev)
        self.held_up = torch.ones((B,), dtype=torch.int32, device=dev)
        self.raw_steer_sign = torch.zeros((B,), dtype=torch.float32, device=dev)
        self.prev_act_6 = torch.zeros((B, 6), dtype=torch.float32, device=dev)
        self.airborne_ticks = torch.zeros((B,), dtype=torch.int32, device=dev)
        self.prev_slip = torch.zeros((B,), dtype=torch.float32, device=dev)
        self.prev_route_dist = torch.zeros((B,), dtype=torch.float32, device=dev)
        self.decision_steps = torch.zeros((B,), dtype=torch.int32, device=dev)
        self.episode_wall_hits = torch.zeros((B,), dtype=torch.int32, device=dev)
        self.episode_rescues = torch.zeros((B,), dtype=torch.int32, device=dev)
        self.episode_heavy_wall_slams = torch.zeros((B,), dtype=torch.int32, device=dev)
        self._last_episode_wall_hits = torch.zeros((B,), dtype=torch.int32, device=dev)
        self._last_episode_rescues = torch.zeros((B,), dtype=torch.int32, device=dev)
        self._last_episode_heavy_wall_slams = torch.zeros((B,), dtype=torch.int32, device=dev)
        self.last_wall_drop_kmh = torch.zeros((B,), dtype=torch.float32, device=dev)
        self.last_speed_kmh = torch.zeros((B,), dtype=torch.float32, device=dev)
        self.last_physics_state = torch.zeros((B,), dtype=torch.int32, device=dev)
        self.last_step_rescued = torch.zeros((B,), dtype=torch.int32, device=dev)
        self.tail_buf = torch.zeros((B, 6), dtype=torch.float32, device=dev)

        self._asm_obs_buf = torch.zeros((B, 122), dtype=torch.float32, device=dev)
        self.obs_buf = torch.zeros((B, self.obs_dim), dtype=torch.float32, device=dev)
        self.final_obs_buf = torch.zeros((B, self.obs_dim), dtype=torch.float32, device=dev)
        self._wk_sub0 = torch.zeros((B, 7), dtype=torch.int32, device=dev)
        self._wk_sub1 = torch.zeros((B, 7), dtype=torch.int32, device=dev)
        self._sub1_active = torch.ones((B,), dtype=torch.int32, device=dev)
        self._rec_len = 0

        def _build_assembler(rl_path: str) -> Any:
            if getattr(self.vec_env, "is_cuda_native", False) or getattr(self.vec_env, "gpu_meta", None) is not None:
                try:
                    ensure_webclone_sys_path(self.engine.webclone)
                    from k_obs import V22ObsAssembler  # noqa: PLC0415

                    try:
                        return V22ObsAssembler(self.vec_env, raceline_json=rl_path)
                    except TypeError:
                        return V22ObsAssembler(self.vec_env)
                except Exception:  # noqa: BLE001
                    return None
            return None

        self.assembler: Any = _build_assembler(self.raceline_json)
        if self.assembler is None:
            self.assembler = _LightweightObsAssembler(self.engine)

        # Dual coordinate-frame support when RL policy & Rejoin policy use different raceline frames
        self.rl_assembler: Any = None
        self._rl_asm_obs_buf: torch.Tensor | None = None
        self.rl_obs_buf: torch.Tensor = self.obs_buf
        if self.rl_raceline_json != self.raceline_json:
            alt_asm = _build_assembler(self.rl_raceline_json)
            if alt_asm is not None:
                self.rl_assembler = alt_asm
                self._rl_asm_obs_buf = torch.zeros((B, 122), dtype=torch.float32, device=dev)
                self.rl_obs_buf = torch.zeros((B, self.obs_dim), dtype=torch.float32, device=dev)

    def _fill_extra_obs_dims_into(self, asm_122: torch.Tensor, dst_obs: torch.Tensor) -> None:
        B = self.envs
        dst_obs[:, :122].copy_(asm_122)
        if self.obs_dim > 122:
            dst_obs[:, 122].copy_(self.raw_steer_sign[:B])
        if self.obs_dim >= 124:
            ld = getattr(self.vec_env, "live_device", None)
            fp = getattr(ld, "f_pack", None)
            if isinstance(fp, torch.Tensor) and fp.ndim == 2 and fp.shape[0] > 2:
                dst_obs[:, 123].copy_((fp[2, :B] != 0.0).to(dtype=torch.float32))
            else:
                dst_obs[:, 123].zero_()

    def refresh_secondary_rl_obs(self) -> None:
        if self.rl_assembler is not None and self._rl_asm_obs_buf is not None:
            self.rl_assembler.compute(
                held_3=self.held_3,
                prev_act_6=self.prev_act_6,
                airborne_ticks=self.airborne_ticks,
                prev_slip=self.prev_slip,
                out=self._rl_asm_obs_buf,
            )
            self._fill_extra_obs_dims_into(self._rl_asm_obs_buf, self.rl_obs_buf)

    def reset_audit_counters(self) -> None:
        self._rec_len = 0

    def _read_speed_kmh(self) -> torch.Tensor:
        ld = getattr(self.vec_env, "live_device", None)
        s = getattr(ld, "s", {}) if ld is not None else {}
        if isinstance(s, Mapping) and "vel" in s:
            return torch.linalg.vector_norm(s["vel"][: self.envs, :3].to(torch.float32), dim=-1) * 3.6
        return torch.zeros((self.envs,), dtype=torch.float32, device=self.device)

    def step_policy_actions(
        self,
        act_u8: torch.Tensor,
        *,
        active_mask: torch.Tensor,
    ) -> list[torch.Tensor]:
        """Translate ``(B, H)`` policy actions into 1 or 2 ``8ms`` ``want_keys`` sub-ticks and step ``engine``."""
        B = self.envs
        dev = self.device
        act_b = act_u8[:B] != 0
        act_i3 = act_b[:, :3].to(dtype=torch.int32)
        prev_l = self.held_3[:, 0] != 0
        prev_r = self.held_3[:, 1] != 0

        if self.key_mode == "direct":
            self.held_3.copy_(act_i3)
        else:
            self.held_3.bitwise_xor_(act_i3)

        if self.enable_rdown_action:
            latch = prev_l & prev_r & (self.held_3[:, 2] != 0)
            self.held_3[:, 0].masked_fill_(latch, 1)
            self.held_3[:, 1].masked_fill_(latch, 1)

        rdown_l_eff = torch.zeros((B,), dtype=torch.bool, device=dev)
        rdown_r_eff = torch.zeros((B,), dtype=torch.bool, device=dev)
        rdown_l_w2 = torch.zeros((B,), dtype=torch.bool, device=dev)
        rdown_r_w2 = torch.zeros((B,), dtype=torch.bool, device=dev)
        if self.enable_rdown_action and act_b.shape[1] >= 8:
            drift_on = self.held_3[:, 2] != 0
            req_rl = act_b[:, 6]
            req_rr = act_b[:, 7]
            prefer_l = (~req_rr) | (self.raw_steer_sign <= 0.0)
            rdown_l_eff = req_rl & drift_on & prefer_l
            rdown_r_eff = req_rr & drift_on & (~rdown_l_eff)
            any_rd = rdown_l_eff | rdown_r_eff
            self.held_3[:, 0].masked_fill_(any_rd, 1)
            self.held_3[:, 1].masked_fill_(any_rd, 1)
            rdown_l_w2 = rdown_l_eff & (prev_l | (~prev_r))
            rdown_r_w2 = rdown_r_eff & prev_r

        g4 = self.engine.read_grounded_4w()
        self.airborne_ticks = torch.where(g4, torch.zeros_like(self.airborne_ticks), self.airborne_ticks + 1)

        eff_nitro = act_b[:, 3] & g4 if self.grounded_boost_guard else act_b[:, 3]
        eff_exceed = act_b[:, 4] & g4 if self.grounded_boost_guard else act_b[:, 4]
        eff_sboost = act_b[:, 5] & g4 if self.grounded_boost_guard else act_b[:, 5]

        ld = getattr(self.vec_env, "live_device", None)
        n_pack = getattr(ld, "n_pack", None)
        if (self.sboost_protect_nitro_ms > 0.0 or self.sboost_dual_rlink_ms > 0.0) and isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 36:
            ps_cur = n_pack[35, :B]
            rem_cur = n_pack[36, :B]
            prot_single = (
                ((ps_cur == 3.0) | (ps_cur == 4.0)) & (rem_cur > self.sboost_protect_nitro_ms)
                if self.sboost_protect_nitro_ms > 0.0
                else torch.zeros((B,), dtype=torch.bool, device=dev)
            )
            gcap = max(1.0, float(getattr(self.vec_env, "drift_max_gauge", 4000.0)))
            gauge = n_pack[3, :B] + n_pack[2, :B]
            gauge_ready = gauge >= (0.95 * gcap)
            nitro_t = getattr(self.vec_env, "nitro", None)
            has_inv = ((nitro_t[:B] >= 1) | gauge_ready) if isinstance(nitro_t, torch.Tensor) else gauge_ready
            f_pack = getattr(ld, "f_pack", None)
            one_drift = (f_pack[2, :B] > 0.5) if isinstance(f_pack, torch.Tensor) and f_pack.shape[0] > 2 else torch.zeros_like(has_inv)
            prot_dual = dual_nitro_sboost_protected(
                ps_cur,
                rem_cur,
                one_drift,
                has_inv,
                gauge / gcap,
                sboost_protect_nitro_ms=self.sboost_protect_nitro_ms,
                sboost_dual_rlink_ms=self.sboost_dual_rlink_ms,
            )
            # Nitro protection is state/timer based. A zero b50 mini-boost
            # timer must not reopen SBoost and truncate a burning Nitro.
            prot = prot_single | prot_dual
            eff_sboost = eff_sboost & (~prot)

        wk0 = self._wk_sub0
        wk0[:, 0] = torch.where((self.held_up != 0) & eff_sboost, torch.full((B,), 2, dtype=torch.int32, device=dev), torch.ones((B,), dtype=torch.int32, device=dev))
        wk0[:, 1].zero_()
        wk0[:, 2:5].copy_(self.held_3)
        if self.enable_rdown_action:
            wk0[:, 2].masked_fill_(rdown_l_w2, 2)
            wk0[:, 3].masked_fill_(rdown_r_w2, 2)
        wk0[:, 5] = torch.where(eff_nitro, torch.full((B,), 3, dtype=torch.int32, device=dev), torch.zeros((B,), dtype=torch.int32, device=dev))
        wk0[:, 6] = torch.where(eff_exceed, torch.full((B,), 3, dtype=torch.int32, device=dev), torch.zeros((B,), dtype=torch.int32, device=dev))

        # Exact raw_steer_sign state update (2a left normal -> 3 right -> 2b left repeat_down last)
        w_l = wk0[:, 2] != 0
        ev_l = (w_l != prev_l) & (~rdown_l_w2)
        rs_l = torch.where(w_l, torch.ones_like(self.raw_steer_sign), torch.where(prev_r, -torch.ones_like(self.raw_steer_sign), torch.zeros_like(self.raw_steer_sign)))
        self.raw_steer_sign = torch.where(ev_l, rs_l, self.raw_steer_sign)
        cur_l = torch.where(ev_l, w_l, prev_l)

        w_r = wk0[:, 3] != 0
        ev_r = (w_r != prev_r) | rdown_r_w2
        rs_r = torch.where(w_r, -torch.ones_like(self.raw_steer_sign), torch.where(cur_l, torch.ones_like(self.raw_steer_sign), torch.zeros_like(self.raw_steer_sign)))
        self.raw_steer_sign = torch.where(ev_r, rs_r, self.raw_steer_sign)
        if self.enable_rdown_action:
            self.raw_steer_sign.masked_fill_(rdown_l_w2, 1.0)

        self.prev_act_6[:, 0] = self.held_3[:, 0].to(torch.float32)
        self.prev_act_6[:, 1] = self.held_3[:, 1].to(torch.float32)
        self.prev_act_6[:, 2] = self.held_3[:, 2].to(torch.float32)
        self.prev_act_6[:, 3] = eff_nitro.to(torch.float32)
        self.prev_act_6[:, 4] = eff_exceed.to(torch.float32)
        self.prev_act_6[:, 5] = eff_sboost.to(torch.float32)

        sub_wks: list[torch.Tensor] = [wk0.to(torch.uint8).clone()]
        act_b_mask = active_mask.to(dtype=torch.bool)
        self._step_one_subtick(wk0, act_b_mask)
        self.held_up.fill_(1)

        if self.action_repeat == 2:
            ended_now = getattr(self.vec_env, "ended", torch.zeros((B,), dtype=torch.int32, device=dev))[:B]
            act_sub1 = act_b_mask & (ended_now == 0)
            wk1 = self._wk_sub1
            wk1[:, 0].fill_(1)
            wk1[:, 1].zero_()
            wk1[:, 2:5].copy_(self.held_3)
            if self.enable_rdown_action and self.rdown_sustained_2x8ms:
                wk1[:, 2].masked_fill_(rdown_l_eff, 2)
                wk1[:, 3].masked_fill_(rdown_r_eff, 2)
            wk1[:, 5].zero_()
            wk1[:, 6].zero_()
            sub_wks.append(wk1.to(torch.uint8).clone())
            if bool(act_sub1.any()):
                self._step_one_subtick(wk1, act_sub1)

        self.decision_steps.add_(act_b_mask.to(torch.int32))
        if hasattr(self.vec_env, "route_dist"):
            self.prev_route_dist.copy_(self.vec_env.route_dist[:B])

        # Refresh obs_buf (and secondary RL coordinate-frame obs if distinct)
        self.assembler.compute(
            held_3=self.held_3,
            prev_act_6=self.prev_act_6,
            airborne_ticks=self.airborne_ticks,
            prev_slip=self.prev_slip,
            out=self._asm_obs_buf,
        )
        self._fill_extra_obs_dims_into(self._asm_obs_buf, self.obs_buf)
        self.refresh_secondary_rl_obs()
        self.prev_slip.copy_(self.obs_buf[:, 11])
        return sub_wks

    def _step_one_subtick(self, wk: torch.Tensor, act_mask: torch.Tensor) -> None:
        B = self.envs
        dev = self.device
        spd_before = self._read_speed_kmh()
        resc_before = getattr(self.vec_env, "rescues", torch.zeros((B,), dtype=torch.int32, device=dev))[:B].to(torch.int32).clone()
        self.engine.step_8ms(wk, active_mask=act_mask.to(torch.int32), apply_guards=False, solver_fast=True)
        spd_after = self._read_speed_kmh()
        w_hit = act_mask & (getattr(self.vec_env, "dec_wall", torch.zeros((B,), dtype=torch.int32, device=dev))[:B] > 0)
        self.episode_wall_hits.add_(w_hit.to(torch.int32))
        drop = torch.where(w_hit, (spd_before - spd_after).clamp_min(0.0), torch.zeros_like(spd_after))
        self.last_wall_drop_kmh.copy_(drop)
        self.episode_heavy_wall_slams.add_((w_hit & (drop > float(self.engine.config.heavy_wall_slam_kmh))).to(torch.int32))
        resc_after = getattr(self.vec_env, "rescues", torch.zeros((B,), dtype=torch.int32, device=dev))[:B].to(torch.int32)
        self.episode_rescues.add_((resc_after - resc_before).clamp_min(0))
        self.last_speed_kmh.copy_(spd_after)


def _build_handoff_state_dict(
    prefix_wk: np.ndarray,
    pre_prof: TrajectoryProfile,
    w_end_snap: SnapshotPool,
    *,
    webclone: Path | None = None,
) -> dict[str, Any]:
    """Assemble ``handoff_state`` dictionary at ``w_end`` for ``sync_adapter_from_handoff_state``."""
    pre = np.asarray(prefix_wk, dtype=np.int32)
    we = int(pre.shape[0])
    held7 = compute_final_held_7(pre)
    init_held_3 = [int(held7[2]), int(held7[3]), int(held7[4])]
    init_held_up = int(held7[0])
    last = pre[-1] if we > 0 else np.array([1, 0, 0, 0, 0, 0, 0], dtype=np.int32)
    prev2 = pre[-2] if we > 1 else last
    pa6_ar1 = [
        float(init_held_3[0]),
        float(init_held_3[1]),
        float(init_held_3[2]),
        1.0 if int(last[5]) > 0 else 0.0,
        1.0 if int(last[6]) > 0 else 0.0,
        1.0 if int(last[0]) == 2 else 0.0,
    ]
    pa6_ar2 = [
        float(init_held_3[0]),
        float(init_held_3[1]),
        float(init_held_3[2]),
        1.0 if (int(last[5]) > 0 or int(prev2[5]) > 0) else 0.0,
        1.0 if (int(last[6]) > 0 or int(prev2[6]) > 0) else 0.0,
        1.0 if (int(last[0]) == 2 or int(prev2[0]) == 2) else 0.0,
    ]
    air_ticks = 0
    for k in range(int(pre_prof.grounded_4w.size) - 1, -1, -1):
        if bool(pre_prof.grounded_4w[k]):
            break
        air_ticks += 1
    init_slip = float(pre_prof.slip_rad[-1]) if pre_prof.slip_rad.size > 0 else 0.0
    raw_st = 0.0
    try:
        ensure_webclone_sys_path(webclone)
        from v23_conservative_value import compute_final_raw_steer_sign_np  # noqa: PLC0415

        raw_st = float(compute_final_raw_steer_sign_np(pre))
    except Exception:  # noqa: BLE001
        raw_st = float(1 if (init_held_3[0] and not init_held_3[1]) else (-1 if (init_held_3[1] and not init_held_3[0]) else 0))

    return {
        "snap_env": w_end_snap,
        "init_dec_steps_ar1": we,
        "init_dec_steps": we // 2,
        "init_held_3": init_held_3,
        "init_held_up": init_held_up,
        "init_raw_steer_sign": raw_st,
        "init_prev_act_6_ar1": pa6_ar1,
        "init_prev_act_6": pa6_ar2,
        "init_airborne_ticks_ar1": air_ticks,
        "init_airborne_ticks": (air_ticks + 1) // 2,
        "init_prev_slip_ar1": init_slip,
        "init_prev_slip": init_slip,
        "prefix_wall_hits": int(pre_prof.wall_ticks),
        "prefix_rescues": int(pre_prof.rescues),
        "prefix_heavy_slams": int(pre_prof.heavy_slams),
    }


def resolve_slot_policy_hyperparams(rl_meta: Mapping[str, Any] | None, rejoin_meta: Mapping[str, Any] | None) -> dict[str, float]:
    """Return isolated per-policy protection values; no slot inherits the other policy's metadata."""
    rl = rl_meta or {}
    rj = rejoin_meta or {}
    return {
        "rl_sb_prot": float(rl.get("sboost_protect_nitro_ms", 250.0)),
        "rj_sb_prot": float(rj.get("sboost_protect_nitro_ms", 250.0)),
        "rl_sb_dual": float(rl.get("sboost_dual_rlink_ms", 0.0)),
        "rj_sb_dual": float(rj.get("sboost_dual_rlink_ms", 0.0)),
    }


def empty_handoff_channel_diagnostics() -> dict[str, dict[str, Any]]:
    return {name: {"candidates": 0, "hits": 0, "wall_kill": 0, "air_kill": 0, "promoted": 0, "best_ms": None,
                   "pos_err_samples": [], "yaw_err_samples": [], "first_wall_offsets": []}
            for name in ("PHASE-SHIFT", "ACTIVE-TRACK", "ACTIVE-BRIDGE", "6-DOF-BRIDGE", "RL-SPRINT")}


class HandoffCasher:
    """Unified closed-loop 3-way Active-Track + Phase-Shift handoff casher built on ``KartCudaEngine``."""

    def __init__(
        self,
        engine: KartCudaEngine,
        *,
        rl_ckpt: str | Path | None = None,
        rejoin_ckpt: str | Path | None = None,
        mask_invalid_actions: bool = True,
        max_wall_ticks: int = 24,
        max_wall_drop_kmh: float = 5.0,
        rl_sprint_temps: Sequence[float] = (0.15, 0.30, 0.45, 0.65, 0.75),
        enable_active_bridge: bool = True,
        active_bridge_ticks: int = 32,
        bridge_pos_err_m: float = 0.45,
        bridge_yaw_err_deg: float = 2.5,
        bridge_speed_err_kmh: float = 8.0,
        skip_full_tail_ticks: int = 2400,
    ) -> None:
        self.engine = engine
        self.rl_ckpt = Path(rl_ckpt) if (rl_ckpt is not None and str(rl_ckpt).strip()) else None
        self.rejoin_ckpt = Path(rejoin_ckpt) if (rejoin_ckpt is not None and str(rejoin_ckpt).strip()) else None
        if self.rl_ckpt is not None:
            assert_scheme_a_clean(self.rl_ckpt)
        if self.rejoin_ckpt is not None:
            assert_scheme_a_clean(self.rejoin_ckpt)
        self.mask_invalid_actions = bool(mask_invalid_actions)
        self.max_wall_ticks = int(max_wall_ticks)
        self.max_wall_drop_kmh = float(max_wall_drop_kmh)
        temps_clean = tuple(max(0.0, float(t)) for t in rl_sprint_temps)
        self.rl_sprint_temps: tuple[float, ...] = temps_clean if temps_clean else (0.15, 0.30, 0.45, 0.65, 0.75)
        self.enable_active_bridge = bool(enable_active_bridge)
        self.active_bridge_ticks = max(1, int(active_bridge_ticks))
        self.bridge_pos_err_m = float(bridge_pos_err_m)
        self.bridge_yaw_err_deg = float(bridge_yaw_err_deg)
        self.bridge_speed_err_kmh = float(bridge_speed_err_kmh)
        self.skip_full_tail_ticks = max(0, int(skip_full_tail_ticks))
        self._rl_policy_cache: tuple[tuple[str, str], PolicyRuntime] | None = None
        self._rejoin_policy_cache: tuple[tuple[str, str], PolicyRuntime] | None = None
        self.channel_diagnostics = empty_handoff_channel_diagnostics()

    def _eval_open_loop_phase_shifts_batched(
        self,
        item: HandoffItem,
        w_end_snap: SnapshotPool,
        spliced_cands: Sequence[np.ndarray],
        best_race_ms: int,
        best_eff_ms: float,
    ) -> TrajectoryProfile | None:
        """Evaluate all open-loop phase-shifted suffixes in batched ``rollout_batch_8ms`` call(s)."""
        if not spliced_cands:
            return None
        phase_diag = self.channel_diagnostics["PHASE-SHIFT"]
        phase_diag["candidates"] += len(spliced_cands)
        B = self.engine.envs
        we = int(item.prefix_wk.shape[0])
        suffixes = [np.asarray(c[we:], dtype=np.uint8) for c in spliced_cands]
        winner_indices: list[tuple[float, int]] = []

        for chunk_start in range(0, len(suffixes), B):
            chunk = suffixes[chunk_start : chunk_start + B]
            n_c = len(chunk)
            k_max = max((int(s.shape[0]) for s in chunk), default=0)
            if k_max <= 0:
                continue
            w_end_snap.restore(0)
            wk_batch = np.zeros((k_max, B, 7), dtype=np.uint8)
            wk_batch[:, :, 0] = 1
            act_mask = np.zeros((B,), dtype=np.int32)
            for j, suf in enumerate(chunk):
                if suf.shape[0] > 0:
                    wk_batch[: suf.shape[0], j, :] = suf
                act_mask[j] = 1

            telem = self.engine.rollout_batch_8ms(
                wk_batch,
                active_mask=act_mask,
                start_tick=we,
                solver_fast=True,
                deactivate_done=True,
            )
            chunk_np = _handoff_chunk_to_numpy(telem, n_c)
            fin_np, resc_np, air_np, wall_np, slam_np, drop_np, eff_np, rms_np = chunk_np.T
            for j in range(n_c):
                if (
                    bool(fin_np[j])
                    and int(resc_np[j]) == 0
                    and int(air_np[j]) == 0
                    and (int(wall_np[j]) <= int(self.max_wall_ticks))
                    and float(drop_np[j]) <= self.max_wall_drop_kmh
                    and int(slam_np[j]) == 0
                    and (int(rms_np[j]) < int(best_race_ms) or float(eff_np[j]) < float(best_eff_ms) - 0.1)
                ):
                    winner_indices.append((float(eff_np[j]), chunk_start + j))
                    phase_diag["hits"] += 1

        winner_indices.sort(key=lambda t: t[0])
        for _, win_idx in winner_indices:
            c_prof = self.engine.profile_trajectory(spliced_cands[win_idx], capture_snapshots=False)
            if (
                c_prof.done == "finished"
                and c_prof.rescues == 0
                and c_prof.airborne_starts == 0
                and c_prof.wall_ticks <= self.max_wall_ticks
                and c_prof.max_wall_drop <= self.max_wall_drop_kmh
                and c_prof.heavy_slams == 0
                and (c_prof.race_ms < best_race_ms or (c_prof.race_ms == best_race_ms and c_prof.effective_ms < best_eff_ms - 0.1))
            ):
                phase_diag["promoted"] += 1
                phase_diag["best_ms"] = c_prof.race_ms if phase_diag["best_ms"] is None else min(int(phase_diag["best_ms"]), int(c_prof.race_ms))
                return c_prof
        return None

    def _assemble_rejoin_obs_135(
        self,
        base_obs: torch.Tensor,
        best_prof: TrajectoryProfile,
        step_idx: int,
        horizon_ticks: int,
        compute_goal_fn: Callable[..., torch.Tensor],
        *,
        max_lookahead_ticks: int = 60,
        min_lookahead_ticks: int = 12,
    ) -> torch.Tensor:
        """Assemble ``(B, 135)`` rejoin obs with real ``omega_y`` & adaptive ``60t -> 12t`` lookahead."""
        _ = step_idx
        B = self.engine.envs
        dev = self.engine.device
        obs_123 = torch.zeros((B, 123), dtype=torch.float32, device=dev)
        n_cp = min(123, int(base_obs.shape[1]))
        obs_123[:, :n_cp].copy_(base_obs[:B, :n_cp])

        ld = getattr(self.engine.vec_env, "live_device", None)
        s = getattr(ld, "s", {}) if ld is not None else {}
        n_pack = getattr(ld, "n_pack", None)
        pos = s["pos"][:B, :3].to(device=dev, dtype=torch.float32) if "pos" in s else torch.zeros((B, 3), device=dev)
        fwd = s["forward"][:B, :3].to(device=dev, dtype=torch.float32) if "forward" in s else torch.tensor([[0.0, 0.0, 1.0]], device=dev).expand(B, 3)
        right = s["right"][:B, :3].to(device=dev, dtype=torch.float32) if "right" in s else torch.tensor([[1.0, 0.0, 0.0]], device=dev).expand(B, 3)
        vel = s["vel"][:B, :3].to(device=dev, dtype=torch.float32) if "vel" in s else torch.zeros((B, 3), device=dev)
        omega_y = s["ang"][:B, 1].to(device=dev, dtype=torch.float32) if "ang" in s else torch.zeros((B,), dtype=torch.float32, device=dev)
        fwd_spd = torch.sum(vel * fwd, dim=-1)
        lat_spd = torch.sum(vel * right, dim=-1)
        slip = obs_123[:, 11]
        if isinstance(n_pack, torch.Tensor) and n_pack.shape[0] > 3:
            gcap = max(1.0, float(getattr(self.engine.vec_env, "drift_max_gauge", 3740.0) or 3740.0))
            committed = n_pack[3, :B].to(device=dev, dtype=torch.float32).clamp(0.0, gcap)
            pending = n_pack[2, :B].to(device=dev, dtype=torch.float32).clamp(min=0.0)
            gauge = (committed + pending).clamp(0.0, gcap)
        else:
            gauge = torch.zeros((B,), device=dev)
        nitro_s = getattr(self.engine.vec_env, "nitro", torch.zeros((B,), device=dev))[:B].to(device=dev, dtype=torch.float32)

        T_ref = max(1, int(best_prof.ticks))
        cur_prog = getattr(self.engine.vec_env, "route_dist", torch.zeros((B,), device=dev))[:B].detach().cpu().numpy()
        ref_prog_mono = np.maximum.accumulate(best_prof.prog_m) if best_prof.prog_m.size > 0 else np.zeros((1,), dtype=np.float32)
        idx_near = np.clip(np.searchsorted(ref_prog_mono, cur_prog), 0, T_ref - 1)

        # Adaptive annealed lookahead: 60t when far (>=3.0m), smoothly annealed down to 12t when close (<=0.35m)
        pos_np = pos.detach().cpu().numpy()
        near_pos_np = best_prof.pos_xyz[idx_near]
        pos_err_m = np.linalg.norm(pos_np - near_pos_np, axis=-1)
        alpha = np.clip((pos_err_m - 0.35) / (3.0 - 0.35), 0.0, 1.0)
        lo_t = max(1, int(min_lookahead_ticks))
        hi_t = max(lo_t, int(max_lookahead_ticks))
        la_ticks = np.rint(lo_t + (hi_t - lo_t) * alpha).astype(np.int64)
        t_stars = np.clip(idx_near + la_ticks, 0, T_ref - 1)

        pos_star = torch.as_tensor(best_prof.pos_xyz[t_stars], dtype=torch.float32, device=dev)
        yaw_star = torch.as_tensor(best_prof.body_yaw_rad[t_stars], dtype=torch.float32, device=dev)
        vel_star_np = best_prof.vel_xyz[t_stars]
        fwd_star_np = best_prof.forward_xyz[t_stars]
        right_star_np = best_prof.right_xyz[t_stars]
        fwd_spd_star = torch.as_tensor(np.sum(vel_star_np * fwd_star_np, axis=-1), dtype=torch.float32, device=dev)
        lat_spd_star = torch.as_tensor(np.sum(vel_star_np * right_star_np, axis=-1), dtype=torch.float32, device=dev)
        if best_prof.omega_y is not None and best_prof.omega_y.shape[0] >= T_ref:
            omega_y_star_np = best_prof.omega_y[t_stars]
        elif T_ref > 1:
            dt_s = max(1e-4, float(best_prof.tick_ms) * 1e-3)
            unwrapped_y = np.unwrap(best_prof.body_yaw_rad.astype(np.float64))
            omega_y_star_np = np.gradient(unwrapped_y, dt_s).astype(np.float32)[t_stars]
        else:
            omega_y_star_np = np.zeros((B,), dtype=np.float32)
        omega_y_star = torch.as_tensor(omega_y_star_np, dtype=torch.float32, device=dev)
        slip_star = torch.as_tensor(best_prof.slip_rad[t_stars], dtype=torch.float32, device=dev)
        gauge_star = torch.as_tensor(best_prof.drift_gauge[t_stars], dtype=torch.float32, device=dev)
        nitro_star = torch.as_tensor(best_prof.nitro_count[t_stars], dtype=torch.float32, device=dev)
        tau_rem_np = np.clip((t_stars - idx_near).astype(np.float32) / max(1.0, float(horizon_ticks)), 0.0, 1.0)
        tau_rem = torch.as_tensor(tau_rem_np, dtype=torch.float32, device=dev)

        goal_12 = compute_goal_fn(
            pos=pos,
            pos_star=pos_star,
            forward=fwd,
            right=right,
            yaw_star=yaw_star,
            fwd_spd=fwd_spd,
            fwd_spd_star=fwd_spd_star,
            lat_spd=lat_spd,
            lat_spd_star=lat_spd_star,
            omega_y=omega_y,
            omega_y_star=omega_y_star,
            slip=slip,
            slip_star=slip_star,
            gauge=gauge,
            gauge_star=gauge_star,
            nitro_slots=nitro_s,
            nitro_slots_star=nitro_star,
            tau_rem=tau_rem,
        )
        return torch.cat([obs_123, goal_12.to(device=dev, dtype=torch.float32)], dim=-1)

    @torch.no_grad()
    def _eval_closed_loop_3way_rollout(
        self,
        item: HandoffItem,
        pre_prof: TrajectoryProfile,
        w_end_snap: SnapshotPool,
        best_prof: TrajectoryProfile,
        best_race_ms: int,
        best_eff_ms: float,
        queues: Mapping[str, int],
        *,
        rl_policy: PolicyRuntime | None,
        rejoin_policy: PolicyRuntime | None,
    ) -> TrajectoryProfile | None:
        """Execute V23.1 3-way ``[0..q1) Pure Active-Track / [q1..q2) 6-DoF Bridge / [q2..B) Relay->RL-Sprint`` rollout."""
        rl_model = getattr(rl_policy, "model", None)
        rl_meta = rl_policy.metadata if rl_policy is not None else None
        rejoin_model = getattr(rejoin_policy, "model", None)
        rejoin_meta = rejoin_policy.metadata if rejoin_policy is not None else None
        compute_goal_fn = getattr(rejoin_policy, "compute_goal_fn", None)
        if rl_model is None and rejoin_model is None:
            return None

        B = self.engine.envs
        dev = self.engine.device
        we = int(item.prefix_wk.shape[0])
        rem_seed_ticks = max(0, len(best_prof.wk) - we)
        bridge_only_mode = bool(
            rejoin_model is not None and rem_seed_ticks > self.skip_full_tail_ticks
        )

        obs_dim = int(rl_meta["obs_dim"]) if rl_meta is not None else 123
        num_heads = max(
            int(rl_meta["num_heads"]) if rl_meta is not None else 8,
            int(rejoin_meta.get("num_heads", 8)) if rejoin_meta is not None else 6,
        )
        ar = 1 if (rejoin_model is not None and (rl_model is None or bridge_only_mode)) else int(rl_meta.get("action_repeat", 1) if rl_meta is not None else 1)
        key_mode = str(rl_meta.get("key_mode", "direct")) if rl_meta is not None else "direct"
        slot_params = resolve_slot_policy_hyperparams(rl_meta, rejoin_meta)
        rl_sb_prot = slot_params["rl_sb_prot"]
        rj_sb_prot = slot_params["rj_sb_prot"]
        sb_prot = rl_sb_prot
        rl_sb_dual = slot_params["rl_sb_dual"]
        rj_sb_dual = slot_params["rj_sb_dual"]
        sb_dual = rl_sb_dual
        rl_mask_inv = bool(self.mask_invalid_actions and (rl_meta.get("mask_invalid_actions", True) if rl_meta is not None else True))
        rj_args_d = rejoin_meta.get("args") if (isinstance(rejoin_meta, Mapping) and isinstance(rejoin_meta.get("args"), Mapping)) else {}
        rj_mask_inv = bool(
            rejoin_meta.get("mask_invalid_actions", rj_args_d.get("mask_invalid_entropy", False))
            if rejoin_meta is not None
            else False
        )
        rdown_2x = bool(rl_meta.get("rdown_sustained_2x8ms", True)) if rl_meta is not None else True
        rl_raceline = str(rl_meta.get("raceline_json", "") or "") if rl_meta is not None else ""
        rj_raceline = str(rejoin_meta.get("raceline_json", rj_args_d.get("raceline_json", "")) or "") if rejoin_meta is not None else ""
        primary_raceline = rj_raceline if rejoin_model is not None else rl_raceline

        adapter = _EngineClosedLoopAdapter(
            self.engine,
            obs_dim=max(123 if rejoin_model is not None else 122, obs_dim),
            num_heads=num_heads,
            action_repeat=ar,
            key_mode=key_mode,
            enable_rdown_action=(num_heads >= 8),
            rdown_sustained_2x8ms=rdown_2x,
            sboost_protect_nitro_ms=sb_prot,
            sboost_dual_rlink_ms=sb_dual,
            grounded_boost_guard=True,
            raceline_json=primary_raceline,
            rl_raceline_json=rl_raceline if rl_model is not None else primary_raceline,
        )
        h_state = _build_handoff_state_dict(item.prefix_wk, pre_prof, w_end_snap, webclone=self.engine.webclone)
        max_rem_8ms = max(120, int(best_prof.ticks) - we + 200)
        max_dec_steps = (max_rem_8ms + ar - 1) // ar
        sync_adapter_from_handoff_state(adapter, h_state, max_extra_dec_steps=max_dec_steps + 64)
        adapter.refresh_secondary_rl_obs()

        q1 = int(queues["q1_track"])
        q2 = int(queues["q2_relay"])
        if bridge_only_mode:
            q1, q2 = 0, B
        temps = np.linspace(0.05, 0.35, B, dtype=np.float32)
        if q1 > 0:
            temps[:q1] = np.linspace(0.0, 0.16, q1, dtype=np.float32)
            temps[0] = 0.0
        if q2 > q1:
            temps[q1:q2] = np.linspace(0.08, 0.30, q2 - q1, dtype=np.float32)
        if q2 < B:
            n_rel = B - q2
            n_det = min(4, n_rel)
            temps[q2 : q2 + n_det] = 0.0
            n_stoch = n_rel - n_det
            if n_stoch > 0:
                sp_grid = self.rl_sprint_temps
                for k_s in range(n_stoch):
                    temps[q2 + n_det + k_s] = float(sp_grid[k_s % len(sp_grid)])
        temp_vec = torch.as_tensor(temps, dtype=torch.float32, device=dev).unsqueeze(-1)

        act_u8 = torch.zeros((B, num_heads), dtype=torch.uint8, device=dev)
        act_rejoin_u8 = torch.zeros((B, 8), dtype=torch.uint8, device=dev)
        active = torch.ones((B,), dtype=torch.bool, device=dev)
        rec_subticks: list[torch.Tensor] = []
        bridge_cands: list[tuple[tuple[float, ...], np.ndarray]] = []

        def add_bridge_candidate(candidate: np.ndarray, rank: tuple[float, ...]) -> None:
            bridge_cands.append((rank, candidate))
            bridge_cands.sort(key=lambda row: row[0])
            del bridge_cands[64:]
        spliced_slots: set[int] = set()

        bridge_horizon_8ms = min(220, max_rem_8ms)
        relay_horizon_8ms = 48 if (rejoin_model is not None and rl_model is not None) else 0
        ref_prog_mono = np.maximum.accumulate(best_prof.prog_m) if best_prof.prog_m.size > 0 else np.zeros((1,), dtype=np.float32)
        ld = getattr(self.engine.vec_env, "live_device", None)
        s_map = getattr(ld, "s", {}) if ld is not None else {}
        n_pack = getattr(ld, "n_pack", None)
        has_npack_full = isinstance(n_pack, torch.Tensor) and int(n_pack.shape[0]) > 38
        gcap = max(1.0, float(getattr(self.engine.vec_env, "drift_max_gauge", 3740.0) or 3740.0))

        elapsed_8ms = 0
        for dec_idx in range(max_dec_steps):
            if not bool(active.any()):
                break
            act_u8.zero_()

            # [0..q1) Pure Active-Track stays driven by rejoin_model all the way to finish (NEVER cut off at 220t!)
            use_rejoin_track = (rejoin_model is not None) and (q1 > 0) and bool(active[:q1].any())
            use_rejoin_bridge = (rejoin_model is not None) and (elapsed_8ms < bridge_horizon_8ms) and (q2 > q1)
            use_rejoin_relay = (rejoin_model is not None) and (elapsed_8ms < relay_horizon_8ms) and (q2 < B)

            if rl_model is not None and not bridge_only_mode:
                rl_obs_dim = int(rl_meta["obs_dim"]) if rl_meta is not None else 122
                rl_heads = int(rl_meta["num_heads"]) if rl_meta is not None else 6
                rl_act_buf = torch.zeros((B, rl_heads), dtype=torch.uint8, device=dev)
                assert rl_policy is not None
                rl_policy.sample_actions_into(
                    adapter.rl_obs_buf[:, :rl_obs_dim],
                    temp_vec,
                    rl_act_buf,
                    mask_invalid_actions=rl_mask_inv,
                )
                act_u8[:, :rl_heads].copy_(rl_act_buf)

            if (use_rejoin_track or use_rejoin_bridge or use_rejoin_relay) and rejoin_model is not None and compute_goal_fn is not None:
                obs_135 = self._assemble_rejoin_obs_135(
                    adapter.obs_buf,
                    best_prof,
                    elapsed_8ms,
                    bridge_horizon_8ms,
                    compute_goal_fn,
                )
                act_rejoin_u8.zero_()
                assert rejoin_policy is not None
                rejoin_policy.sample_actions_into(
                    obs_135,
                    temp_vec,
                    act_rejoin_u8,
                    mask_invalid_actions=rj_mask_inv,
                )
                h_cp = min(num_heads, 8)
                if use_rejoin_track:
                    act_u8[:q1, :h_cp].copy_(act_rejoin_u8[:q1, :h_cp])
                if use_rejoin_bridge:
                    act_u8[q1:q2, :h_cp].copy_(act_rejoin_u8[q1:q2, :h_cp])
                if use_rejoin_relay:
                    act_u8[q2:, :h_cp].copy_(act_rejoin_u8[q2:, :h_cp])

            step_wks = adapter.step_policy_actions(act_u8, active_mask=active)
            for sw in step_wks:
                rec_subticks.append(sw.detach().cpu())
            elapsed_8ms += len(step_wks)

            ended_now = getattr(self.engine.vec_env, "ended", torch.zeros((B,), dtype=torch.int32, device=dev))[:B]
            dirty_now = (
                (adapter.episode_rescues > 0)
                | ((adapter.episode_wall_hits > int(self.max_wall_ticks))
                   | (adapter.last_wall_drop_kmh > float(self.max_wall_drop_kmh)))
                | (adapter.episode_heavy_wall_slams > 0)
            )
            active = active & (ended_now == 0) & (~dirty_now)

            # Check strict splice first, then retain soft-envelope states for replay-verified micro-steer bridges.
            # Cap by distinct matched slots (not expanded bridge_cands, since one soft hit adds up to 25 variants).
            if q2 > 0 and 4 <= elapsed_8ms <= bridge_horizon_8ms and len(spliced_slots) < 32 and "pos" in s_map and "forward" in s_map:
                pos_np = s_map["pos"][:q2, :3].detach().cpu().numpy()
                fwd_np = s_map["forward"][:q2, :3].detach().cpu().numpy()
                spd_np = adapter.last_speed_kmh[:q2].detach().cpu().numpy()
                slip_np = adapter.obs_buf[:q2, 11].detach().cpu().numpy()
                prog_np = getattr(self.engine.vec_env, "route_dist", torch.zeros((B,), device=dev))[:q2].detach().cpu().numpy()
                act_np = active[:q2].detach().cpu().numpy()
                if has_npack_full:
                    ps_np = n_pack[35, :q2].detach().cpu().numpy().astype(np.int32)
                    brem_np = n_pack[36, :q2].detach().cpu().numpy().astype(np.float32)
                    dual_np = n_pack[38, :q2].detach().cpu().numpy().astype(np.int32)
                    g_comb = (
                        n_pack[3, :q2].to(dtype=torch.float32).clamp(0.0, gcap)
                        + n_pack[2, :q2].to(dtype=torch.float32).clamp(min=0.0)
                    ).clamp(0.0, gcap)
                    gauge_np = g_comb.detach().cpu().numpy().astype(np.float32)
                else:
                    ps_np = brem_np = dual_np = gauge_np = None

                for si in range(q2):
                    if not bool(act_np[si]) or si in spliced_slots:
                        continue
                    t_ref = int(np.clip(np.searchsorted(ref_prog_mono, float(prog_np[si])), 1, max(1, best_prof.ticks - 2)))
                    if t_ref < we + elapsed_8ms:
                        continue
                    m_info = check_6dof_body_yaw_bridge_match(
                        cand_pos_xyz=pos_np[si],
                        ref_pos_xyz=best_prof.pos_xyz[t_ref],
                        cand_forward_xyz=fwd_np[si],
                        ref_forward_xyz=best_prof.forward_xyz[t_ref],
                        cand_speed_kmh=float(spd_np[si]),
                        ref_speed_kmh=float(best_prof.speed_kmh[t_ref]),
                        cand_slip_rad=float(slip_np[si]),
                        ref_slip_rad=float(best_prof.slip_rad[t_ref]),
                        cand_physics_state=int(ps_np[si]) if ps_np is not None else None,
                        ref_physics_state=int(best_prof.physics_state[t_ref]) if ps_np is not None else None,
                        cand_boost_rem_ms=float(brem_np[si]) if brem_np is not None else None,
                        ref_boost_rem_ms=float(best_prof.boost_rem_ms[t_ref]) if brem_np is not None else None,
                        cand_dual_state=int(dual_np[si]) if dual_np is not None else None,
                        ref_dual_state=int(best_prof.dual_state[t_ref]) if dual_np is not None else None,
                        cand_drift_gauge=float(gauge_np[si]) if gauge_np is not None else None,
                        ref_drift_gauge=float(best_prof.drift_gauge[t_ref]) if gauge_np is not None else None,
                    )
                    if bool(m_info["matched"]):
                        self.channel_diagnostics["6-DOF-BRIDGE"]["hits"] += 1
                        spliced_slots.add(si)
                        bridge_wk = torch.stack(rec_subticks, dim=0)[:, si, :].numpy().astype(np.int32)
                        pre_bridge = concat_prefix_and_rl_suffix_8ms(item.prefix_wk, bridge_wk)
                        add_bridge_candidate(
                            concat_prefix_and_rl_suffix_8ms(pre_bridge, best_prof.wk[t_ref:]),
                            (0.0, float(m_info["pos_err_m"]), float(m_info["body_yaw_err_deg"]),
                             float(m_info["slip_err_rad"]), float(m_info["under_spd_kmh"]), 0.0),
                        )
                        if si >= q1:
                            active[si] = False
                    elif self.enable_active_bridge:
                        soft = soft_bridge_envelope_match(
                            pos_np[si], best_prof.pos_xyz[t_ref], fwd_np[si], best_prof.forward_xyz[t_ref],
                            float(spd_np[si]), float(best_prof.speed_kmh[t_ref]),
                            max_pos_err_m=self.bridge_pos_err_m, max_body_yaw_err_deg=self.bridge_yaw_err_deg,
                            max_speed_err_kmh=self.bridge_speed_err_kmh,
                        )
                        if soft["matched"]:
                            bridge_diag = self.channel_diagnostics["ACTIVE-BRIDGE"]
                            bridge_diag["hits"] += 1
                            bridge_wk = torch.stack(rec_subticks, dim=0)[:, si, :].numpy().astype(np.int32)
                            dx = float(pos_np[si, 0] - best_prof.pos_xyz[t_ref, 0])
                            dz = float(pos_np[si, 2] - best_prof.pos_xyz[t_ref, 2])
                            lateral = dx * float(best_prof.right_xyz[t_ref, 0]) + dz * float(best_prof.right_xyz[t_ref, 2])
                            cur_yaw = math.atan2(float(fwd_np[si, 0]), float(fwd_np[si, 2]))
                            ref_yaw = math.atan2(float(best_prof.forward_xyz[t_ref, 0]), float(best_prof.forward_xyz[t_ref, 2]))
                            e_yaw_left_deg = math.degrees(math.atan2(math.sin(cur_yaw - ref_yaw), math.cos(cur_yaw - ref_yaw)))
                            bridge_diag["pos_err_samples"].append(float(soft["pos_err_m"]))
                            bridge_diag["yaw_err_samples"].append(float(soft["body_yaw_err_deg"]))
                            pre_bridge = concat_prefix_and_rl_suffix_8ms(item.prefix_wk, bridge_wk)
                            # Keep a direct splice and several short PD bridges in
                            # the pool.  Small suffix shifts absorb the one-tick
                            # progress quantisation without committing to a long
                            # open-loop correction.
                            for shift in (0, -2, 2, -1, 1):
                                t_suffix = int(np.clip(t_ref + shift, we + elapsed_8ms, len(best_prof.wk)))
                                quality = (
                                    float(soft["pos_err_m"]), float(soft["body_yaw_err_deg"]),
                                    abs(float(slip_np[si]) - float(best_prof.slip_rad[t_ref])),
                                    max(0.0, float(best_prof.speed_kmh[t_ref]) - float(spd_np[si])),
                                )
                                add_bridge_candidate(
                                    concat_prefix_and_rl_suffix_8ms(pre_bridge, best_prof.wk[t_suffix:]),
                                    (*quality, 0.0, float(abs(shift))),
                                )
                                for bridge_len in (8, 16, 24, 32):
                                    if t_suffix >= len(best_prof.wk):
                                        break
                                    n_bridge = min(bridge_len, len(best_prof.wk) - t_suffix)
                                    if n_bridge <= 0:
                                        continue
                                    micro = build_micro_steer_bridge(
                                        lateral_error_m=lateral, yaw_error_deg=e_yaw_left_deg,
                                        speed_error_kmh=float(spd_np[si] - best_prof.speed_kmh[t_ref]),
                                        ticks=n_bridge, base_wk=best_prof.wk[t_suffix : t_suffix + n_bridge],
                                    )
                                    bridged = concat_prefix_and_rl_suffix_8ms(pre_bridge, micro)
                                    add_bridge_candidate(
                                        concat_prefix_and_rl_suffix_8ms(bridged, best_prof.wk[t_suffix + n_bridge:]),
                                        (*quality, float(n_bridge), float(abs(shift))),
                                    )
                            spliced_slots.add(si)

            if elapsed_8ms >= bridge_horizon_8ms:
                # End the bridge queue at its horizon; bridge-only mode covers the full batch.
                if q2 > q1:
                    active[q1:q2] = False
                if rl_model is None and q2 < B:
                    active[q2:] = False
                if bridge_only_mode:
                    break

        if not rec_subticks and not bridge_cands:
            return None

        candidate_full_wks: list[tuple[float, np.ndarray, str, tuple[float, ...]]] = []
        self.channel_diagnostics["ACTIVE-TRACK"]["candidates"] += int(q1)
        self.channel_diagnostics["ACTIVE-BRIDGE"]["candidates"] += max(0, int(q2 - q1))
        self.channel_diagnostics["RL-SPRINT"]["candidates"] += max(0, int(B - q2))
        if rec_subticks:
            rec_all = torch.stack(rec_subticks, dim=0).numpy().astype(np.int32)  # [K_rec, B, 7]
            ended_f = getattr(self.engine.vec_env, "ended", torch.zeros((B,), dtype=torch.int32, device=dev))[:B].detach().cpu().numpy()
            rms_f = getattr(self.engine.vec_env, "race_ms", torch.zeros((B,), dtype=torch.int32, device=dev))[:B].detach().cpu().numpy()
            resc_f = adapter.episode_rescues.detach().cpu().numpy()
            wall_f = adapter.episode_wall_hits.detach().cpu().numpy()
            slam_f = adapter.episode_heavy_wall_slams.detach().cpu().numpy()
            steps_f = getattr(self.engine.vec_env, "steps", torch.zeros((B,), dtype=torch.int32, device=dev))[:B].detach().cpu().numpy()

            for si in range(B):
                if (
                    int(ended_f[si]) == 1
                    and int(resc_f[si]) == 0
                    and int(wall_f[si]) <= int(self.max_wall_ticks)
                    and float(getattr(adapter, "last_wall_drop_kmh", torch.zeros((B,), device=dev))[si]) <= self.max_wall_drop_kmh
                    and int(slam_f[si]) == 0
                    and int(rms_f[si]) > 0
                    and int(rms_f[si]) <= int(best_race_ms)
                ):
                    k_used = max(1, min(int(rec_all.shape[0]), int(steps_f[si]) - we if int(steps_f[si]) > we else int(rec_all.shape[0])))
                    full_wk = concat_prefix_and_rl_suffix_8ms(item.prefix_wk, rec_all[:k_used, si, :])
                    channel = "RL-SPRINT" if si >= q2 else ("ACTIVE-TRACK" if si < q1 else "ACTIVE-BRIDGE")
                    candidate_full_wks.append((float(rms_f[si]), full_wk, channel, (float(rms_f[si]),)))

        for bridge_rank, bw in bridge_cands:
            est_ms = float(bw.shape[0] * self.engine.tick_ms)
            channel = "ACTIVE-BRIDGE" if bw.shape[0] >= we + self.active_bridge_ticks else "6-DOF-BRIDGE"
            candidate_full_wks.append((est_ms, bw, channel, bridge_rank))

        # Evaluate the tightest geometric bridges first; estimated length alone can
        # otherwise select a large-error splice that is guaranteed to hit the wall.
        candidate_full_wks.sort(key=lambda t: (0, t[3]) if t[2] in ("ACTIVE-BRIDGE", "6-DOF-BRIDGE") else (1, t[0]))
        return self._evaluate_candidate_batch(
            candidate_full_wks[:max(8, int(self.engine.envs))],
            best_race_ms=best_race_ms,
            best_eff_ms=best_eff_ms,
            prefix_ticks=we,
        )

    def _evaluate_candidate_batch(
        self,
        candidates: Sequence[tuple[float, np.ndarray, str, tuple[float, ...]]],
        *,
        best_race_ms: int,
        best_eff_ms: float,
        prefix_ticks: int = 0,
    ) -> TrajectoryProfile | None:
        """Screen candidate trajectories in vector batches; profile only clean PB contenders."""
        if not candidates:
            return None
        batch_eval = getattr(self.engine, "rollout_batch_8ms", None)
        if not callable(batch_eval):
            # Keep compatibility with small third-party/mock engines lacking vector replay.
            for _, wk, channel, _rank in candidates:
                diag = self.channel_diagnostics[channel]
                diag["candidates"] += 1
                if channel not in ("ACTIVE-BRIDGE", "6-DOF-BRIDGE"):
                    diag["hits"] += 1
                prof = self.engine.profile_trajectory(wk, capture_snapshots=False)
                if (
                    int(prof.wall_ticks) > int(self.max_wall_ticks)
                    or int(prof.heavy_slams) > 0
                    or float(getattr(prof, "max_wall_drop", 0.0)) > self.max_wall_drop_kmh
                    or int(prof.rescues) > 0
                ):
                    diag["wall_kill"] += 1
                    wall_arr = np.flatnonzero(np.asarray(getattr(prof, "wall_hit_t", []), dtype=bool))
                    if wall_arr.size:
                        diag["first_wall_offsets"].append(int(wall_arr[0]) - int(prefix_ticks))
                if prof.airborne_starts > 0:
                    diag["air_kill"] += 1
                if self._candidate_is_better(prof, best_race_ms, best_eff_ms, self.max_wall_ticks, self.max_wall_drop_kmh):
                    diag["promoted"] += 1
                    diag["best_ms"] = prof.race_ms if diag["best_ms"] is None else min(int(diag["best_ms"]), int(prof.race_ms))
                    return prof
            return None

        envs = max(1, int(self.engine.envs))
        eligible: list[tuple[float, np.ndarray, str, tuple[float, ...]]] = []
        airborne_fast: list[tuple[float, np.ndarray, str, tuple[float, ...]]] = []
        for offset in range(0, len(candidates), envs):
            chunk = candidates[offset : offset + envs]
            n_real = len(chunk)
            max_ticks = max(int(np.asarray(row[1]).shape[0]) for row in chunk)
            wk_batch = np.zeros((max_ticks, envs, 7), dtype=np.uint8)
            wk_batch[:, :, 0] = 1
            active = np.zeros((envs,), dtype=np.int32)
            for slot, (_, wk, _, _) in enumerate(chunk):
                arr = np.asarray(wk, dtype=np.uint8)
                wk_batch[: len(arr), slot] = arr
                if len(arr) < max_ticks:
                    wk_batch[len(arr) :, slot, :] = 0
                active[slot] = 1
            self.engine.reset(force_official=True)
            telem = batch_eval(wk_batch, active_mask=active, start_tick=0, solver_fast=True, deactivate_done=True)
            fields = {}
            for name, fallback in (("finished", False), ("race_ms", 0), ("effective_ms", 0.0),
                                   ("wall_ticks", 0), ("rescues", 0), ("airborne_starts", 0),
                                   ("heavy_slams", 0), ("max_wall_drop_kmh", 0.0)):
                value = getattr(telem, name, None)
                if value is None:
                    fields[name] = np.full((n_real,), fallback)
                elif isinstance(value, torch.Tensor):
                    fields[name] = value[:n_real].detach().cpu().numpy()
                else:
                    fields[name] = np.asarray(value)[:n_real]
            for slot, (_, wk, channel, rank) in enumerate(chunk):
                diag = self.channel_diagnostics[channel]
                diag["candidates"] += 1
                if channel not in ("ACTIVE-BRIDGE", "6-DOF-BRIDGE"):
                    diag["hits"] += 1
                wall = int(fields["wall_ticks"][slot])
                rescue = int(fields["rescues"][slot])
                air = int(fields["airborne_starts"][slot])
                slam = int(fields["heavy_slams"][slot])
                max_wall_drop = float(fields["max_wall_drop_kmh"][slot])
                if (
                    wall > int(self.max_wall_ticks)
                    or slam > 0
                    or max_wall_drop > self.max_wall_drop_kmh
                    or rescue > 0
                ):
                    diag["wall_kill"] += 1
                if air > 0:
                    diag["air_kill"] += 1
                finished = bool(fields["finished"][slot])
                race = int(fields["race_ms"][slot])
                effective = float(fields["effective_ms"][slot])
                if (finished and race > 0 and wall <= int(self.max_wall_ticks)
                        and float(fields["max_wall_drop_kmh"][slot]) <= self.max_wall_drop_kmh
                        and rescue == 0 and slam == 0):
                    if race < best_race_ms or (race == best_race_ms and effective < best_eff_ms - 0.1):
                        row = (float(race), np.asarray(wk, dtype=np.uint8), channel, rank)
                        if air > 0:
                            airborne_fast.append(row)
                        else:
                            eligible.append(row)
        eligible.sort(key=lambda row: (row[0], row[3]))
        airborne_fast.sort(key=lambda row: (row[0], row[3]))
        finalists = sorted(eligible[:8] + airborne_fast[:3], key=lambda row: (row[0], row[3]))[:8]
        for _, wk, channel, _rank in finalists:
            diag = self.channel_diagnostics[channel]
            prof = self.engine.profile_trajectory(wk, capture_snapshots=False)
            if prof.airborne_starts > 0 and hasattr(prof, "grounded_4w"):
                wk = sanitize_open_loop_grounded_boosts(wk, prof.grounded_4w)
                prof = self.engine.profile_trajectory(wk, capture_snapshots=False)
            if prof.wall_ticks > 0 or prof.rescues > 0:
                wall_arr = np.flatnonzero(np.asarray(getattr(prof, "wall_hit_t", []), dtype=bool))
                if wall_arr.size:
                    diag["first_wall_offsets"].append(int(wall_arr[0]) - int(prefix_ticks))
            if self._candidate_is_better(prof, best_race_ms, best_eff_ms, self.max_wall_ticks, self.max_wall_drop_kmh):
                diag["promoted"] += 1
                diag["best_ms"] = prof.race_ms if diag["best_ms"] is None else min(int(diag["best_ms"]), int(prof.race_ms))
                return prof
        return None

    @staticmethod
    def _candidate_is_better(prof: TrajectoryProfile, best_race_ms: int, best_eff_ms: float,
                             max_wall_ticks: int = 24, max_wall_drop_kmh: float = 5.0) -> bool:
        return bool(
            prof.done == "finished" and prof.rescues == 0 and prof.airborne_starts == 0
            and prof.wall_ticks <= int(max_wall_ticks) and float(getattr(prof, "max_wall_drop", 0.0)) <= float(max_wall_drop_kmh)
            and prof.heavy_slams == 0
            and (prof.race_ms < best_race_ms or (prof.race_ms == best_race_ms and prof.effective_ms < best_eff_ms - 0.1))
        )

    def run(
        self,
        seed_json: str | Path,
        handoff_dir: str | Path,
        *,
        out_json: str | Path,
        max_handoffs: int = 32,
        verify_js: bool = False,
        handoff_items: Sequence[HandoffItem] | None = None,
        base_prof: TrajectoryProfile | None = None,
        prefix_cache: Mapping[str, Mapping[str, Any]] | None = None,
        diagnostics_json: str | Path | None = None,
    ) -> dict[str, Any]:
        """Cash handoff prefixes in reverse Bellman order with strict ``airborne_starts == 0`` promotion."""
        assert_scheme_a_clean(seed_json, handoff_dir, out_json)
        # Diagnostics are scoped to one handoff/sector run; each JSON file is self-contained.
        self.channel_diagnostics = empty_handoff_channel_diagnostics()
        if base_prof is not None:
            seed_prof = base_prof
        else:
            seed_wk, _ = load_seed_want_keys(seed_json, strict=True)
            seed_prof = self.engine.profile_trajectory(seed_wk, capture_snapshots=False)
        best_prof = seed_prof
        best_wk = seed_prof.wk.copy()
        best_race_ms = int(seed_prof.race_ms)
        best_eff_ms = float(seed_prof.effective_ms)
        best_prog = seed_prof.prog_m.copy()

        items = (
            list(handoff_items)[: max(1, int(max_handoffs))]
            if handoff_items is not None
            else load_and_sort_handoffs(
                handoff_dir,
                total_seed_ticks=int(seed_prof.ticks),
                current_best_race_ms=best_race_ms,
                max_items=int(max_handoffs),
            )
        )

        rl_policy: PolicyRuntime | None = None
        if self.rl_ckpt is not None:
            cache_key = (str(self.rl_ckpt.resolve()), str(torch.device(self.engine.device)))
            cached_rl = self._rl_policy_cache
            if cached_rl is None or cached_rl[0] != cache_key:
                loaded_runtime = load_policy_runtime(
                    self.rl_ckpt,
                    device=self.engine.device,
                    webclone=self.engine.webclone,
                )
                cached_rl = (cache_key, loaded_runtime)
                self._rl_policy_cache = cached_rl
            rl_policy = cached_rl[1]

        rejoin_policy: PolicyRuntime | None = None
        if self.rejoin_ckpt is not None:
            cache_key = (str(self.rejoin_ckpt.resolve()), str(torch.device(self.engine.device)))
            cached_rejoin = self._rejoin_policy_cache
            if cached_rejoin is None or cached_rejoin[0] != cache_key:
                loaded_runtime = load_policy_runtime(
                    self.rejoin_ckpt,
                    device=self.engine.device,
                    webclone=self.engine.webclone,
                )
                cached_rejoin = (cache_key, loaded_runtime)
                self._rejoin_policy_cache = cached_rejoin
            rejoin_policy = cached_rejoin[1]

        queues = partition_three_way_casher_queues(self.engine.envs, relay_enabled=(rl_policy is not None))
        promotions = 0
        closed_loop_promotions = 0

        for item_idx, item in enumerate(items, start=1):
            print(
                f"[HandoffCasher] handoff {item_idx}/{len(items)} start "
                f"w={item.w_start}:{item.w_end} source={item.source}",
                flush=True,
            )
            cached = (prefix_cache or {}).get(str(item.prefix_sha256), {})
            pre_prof = cached.get("profile") or self.engine.profile_trajectory(item.prefix_wk, capture_snapshots=False)
            if (
                pre_prof.rescues != 0
                or pre_prof.airborne_starts != 0
                or pre_prof.wall_ticks > self.max_wall_ticks
                or pre_prof.heavy_slams != 0
            ):
                print(f"[HandoffCasher] handoff {item_idx}/{len(items)} skipped dirty_prefix", flush=True)
                continue

            if pre_prof.done == "finished":
                if pre_prof.race_ms < best_race_ms or (
                    pre_prof.race_ms == best_race_ms and pre_prof.effective_ms < best_eff_ms - 0.1
                ):
                    best_prof = pre_prof
                    best_race_ms = int(pre_prof.race_ms)
                    best_eff_ms = float(pre_prof.effective_ms)
                    best_wk = pre_prof.wk.copy()
                    best_prog = pre_prof.prog_m.copy()
                    promotions += 1
                print(
                    f"[HandoffCasher] handoff {item_idx}/{len(items)} prefix_finished "
                    f"race={pre_prof.race_ms} promoted={promotions}", flush=True,
                )
                continue

            w_end_snap = SnapshotPool(self.engine.vec_env, capacity=1, orchestrator=self.engine.orchestrator)
            if cached.get("snapshot") is not None and hasattr(self.engine.vec_env, "restore_snapshot"):
                self.engine.vec_env.restore_snapshot(cached["snapshot"], src_indices=torch.tensor([0], device=self.engine.device),
                                                     dst_indices=torch.tensor([0], device=self.engine.device))
                w_end_snap.save(0, env_idx=0)
            else:
                w_end_snap.save(0, env_idx=0)

            # Stage A: Batched open-loop phase-shifted suffix evaluation from w_end snapshot
            cand_end_prog = float(pre_prof.prog_m[-1]) if pre_prof.prog_m.size > 0 else 0.0
            k0 = compute_phase_shift_k0(cand_end_prog, best_prog, item.w_end)
            spliced_cands = build_phase_shifted_suffixes(item.prefix_wk, best_wk, item.w_end, k0)
            ol_win = self._eval_open_loop_phase_shifts_batched(item, w_end_snap, spliced_cands, best_race_ms, best_eff_ms)
            if ol_win is not None:
                best_prof = ol_win
                best_race_ms = int(ol_win.race_ms)
                best_eff_ms = float(ol_win.effective_ms)
                best_wk = ol_win.wk.copy()
                best_prog = ol_win.prog_m.copy()
                promotions += 1

            # Stage B: Closed-loop 3-way [Active-Track / 6-DoF Bridge / Relay -> RL-Sprint] rollout
            if rl_policy is not None or rejoin_policy is not None:
                cl_win = self._eval_closed_loop_3way_rollout(
                    item,
                    pre_prof,
                    w_end_snap,
                    best_prof,
                    best_race_ms,
                    best_eff_ms,
                    queues,
                    rl_policy=rl_policy,
                    rejoin_policy=rejoin_policy,
                )
                if cl_win is not None:
                    best_prof = cl_win
                    best_race_ms = int(cl_win.race_ms)
                    best_eff_ms = float(cl_win.effective_ms)
                    best_wk = cl_win.wk.copy()
                    best_prog = cl_win.prog_m.copy()
                    promotions += 1
                    closed_loop_promotions += 1
            print(
                f"[HandoffCasher] handoff {item_idx}/{len(items)} done "
                f"promotions={promotions} bridge_hits={self.channel_diagnostics['ACTIVE-BRIDGE']['hits']} "
                f"bridge_wall_kill={self.channel_diagnostics['ACTIVE-BRIDGE']['wall_kill']}",
                flush=True,
            )

        out_p = export_8ms_fingering_json(
            out_json,
            best_wk,
            resolved=self.engine.resolved,
            race_ms=best_race_ms,
            airborne_starts=int(best_prof.airborne_starts),
            wall_ticks=int(best_prof.wall_ticks),
            rescues=int(best_prof.rescues),
            heavy_slams=int(best_prof.heavy_slams),
            source="gpu_engine_handoff_casher",
        )
        def _summarize_diag(diag: dict[str, Any]) -> dict[str, Any]:
            out = dict(diag)
            for key, name in (("pos_err_samples", "median_pos_err"), ("yaw_err_samples", "median_yaw_err")):
                vals = out.pop(key, [])
                out[name] = float(np.median(vals)) if vals else None
            wall_offsets = out.pop("first_wall_offsets", [])
            out["first_wall_offset_ticks"] = float(np.median(wall_offsets)) if wall_offsets else None
            return out

        summarized_channels = {name: _summarize_diag(diag) for name, diag in self.channel_diagnostics.items()}
        if diagnostics_json is not None:
            _atomic_write_json(Path(diagnostics_json), {"channels": summarized_channels})
        print("[HandoffCasher] channels " + json.dumps(summarized_channels, sort_keys=True), flush=True)
        if verify_js:
            gate = self.engine.verify_trajectory(out_p, max_wall_ticks=self.max_wall_ticks)
            if not gate.passed:
                raise RuntimeError(f"HandoffCasher Triple Admission Gate failed: {gate.reason}")

        return {
            "handoffs_evaluated": len(items),
            "promotions": promotions,
            "closed_loop_promotions": closed_loop_promotions,
            "closed_loop_enabled": bool(rl_policy is not None or rejoin_policy is not None),
            "seed_race_ms": int(seed_prof.race_ms),
            "final_race_ms": best_race_ms,
            "gain_ms": int(seed_prof.race_ms) - best_race_ms,
            "airborne_starts": int(best_prof.airborne_starts),
            "queues": queues,
            "channel_diagnostics": summarized_channels,
            "mask_invalid_actions": self.mask_invalid_actions,
            "out_json": str(out_p),
        }


# ---------------------------------------------------------------------------
# 6. Sector Backward Bellman DP Sweep with Conservative Value Triple-Gate
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SectorSpec:
    """Single overlapping Bellman DP sector ``[start_tick, end_tick)``."""

    sector_id: int
    num_sectors: int
    core_start_tick: int
    core_end_tick: int
    start_tick: int
    end_tick: int
    is_finish_sector: bool

    @property
    def label(self) -> str:
        return f"S{self.sector_id:02d}"


def build_bellman_sectors(
    total_ticks: int,
    *,
    num_sectors: int = 16,
    overlap_ticks: int = 80,
    start_sector: int | None = None,
    end_sector: int = 1,
    parity: str = "all",
) -> list[SectorSpec]:
    """Partition ``[0, total_ticks)`` into ``num_sectors`` overlapping sectors in reverse Bellman order."""
    T = int(total_ticks)
    N = int(num_sectors)
    if T <= 0:
        raise ValueError("total_ticks must be positive")
    if N <= 0:
        raise ValueError("num_sectors must be positive")
    N = min(N, T)
    ov = max(0, int(overlap_ticks))
    s_hi = N if start_sector is None else min(N, max(1, int(start_sector)))
    s_lo = min(s_hi, max(1, int(end_sector)))
    par = str(parity or "all").strip().lower()
    if par not in ("all", "even", "odd"):
        raise ValueError(f"Unsupported sector parity={parity!r}; expected 'all', 'even', or 'odd'")

    edges = [int(round(i * T / N)) for i in range(N + 1)]
    edges[0] = 0
    edges[-1] = T

    specs: list[SectorSpec] = []
    for k in range(s_hi, s_lo - 1, -1):
        if par == "even" and (k % 2) != 0:
            continue
        if par == "odd" and (k % 2) == 0:
            continue
        c0 = edges[k - 1]
        c1 = max(c0 + 1, edges[k]) if c0 < T else T
        st = max(0, c0 - ov)
        en = min(T, c1 + ov)
        specs.append(
            SectorSpec(
                sector_id=k,
                num_sectors=N,
                core_start_tick=c0,
                core_end_tick=c1,
                start_tick=st,
                end_tick=en,
                is_finish_sector=(k == N),
            )
        )
    return specs


def should_promote_monotonic(
    *,
    cand_race_ms: int,
    cand_eff_ms: float,
    best_race_ms: int,
    best_eff_ms: float,
    js_zero_ulp: bool,
    airborne_starts: int,
    rescues: int = 0,
    heavy_slams: int = 0,
    eff_eps_ms: float = 0.1,
) -> bool:
    """Strict monotonic non-degradation promotion gate for backward Bellman DP."""
    if not bool(js_zero_ulp):
        return False
    if int(airborne_starts) != 0 or int(rescues) != 0 or int(heavy_slams) != 0:
        return False
    c_rm = int(cand_race_ms)
    b_rm = int(best_race_ms)
    if c_rm <= 0:
        return False
    if c_rm < b_rm:
        return True
    if c_rm == b_rm and float(cand_eff_ms) < float(best_eff_ms) - float(eff_eps_ms):
        return True
    return False


def filter_handoff_candidates_triple_gate(
    candidates: Sequence[Mapping[str, Any]],
    *,
    ensemble: Any = None,
    ref_obs: torch.Tensor | None = None,
    ref_rem_ms: float = 0.0,
    top_k: int = 64,
    beta: float = 1.5,
    w_val: float = 0.25,
    kin_veto_ms: float = -3.0,
    high_sigma_ms: float = 10.0,
    high_sigma_min_kin_ms: float = 2.0,
    sigma_max_ms: float = 18.0,
    bonus_clip_ms: float = 25.0,
    use_bf16: bool = False,
) -> list[dict[str, Any]]:
    """Rank & filter sector handoff candidates via ``v23_conservative_value`` Triple Anti-Hallucination Gate."""
    if not candidates:
        return []
    ensure_webclone_sys_path()
    try:
        from v23_conservative_value import score_candidates_with_triple_gate  # noqa: PLC0415
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "Optional value-ensemble gating requires v23_conservative_value.py; "
            "run without --value-ckpt to use the standalone GPU physics search engine."
        ) from exc

    dt_kin = torch.tensor([float(c.get("dt_kin_ms", 0.0)) for c in candidates], dtype=torch.float32)

    if ensemble is not None and all(c.get("obs") is not None for c in candidates):
        dev = next(ensemble.parameters()).device
        obs_b = torch.stack([torch.as_tensor(c["obs"], dtype=torch.float32, device=dev) for c in candidates], dim=0)
        rem_b = torch.tensor([float(c.get("ref_rem_ms", ref_rem_ms)) for c in candidates], dtype=torch.float32, device=dev)
        ensemble.eval()
        with torch.no_grad():
            mu_c, sig_c, _ = ensemble(obs_b, rem_b, use_bf16=use_bf16)
            if ref_obs is not None:
                ref_o = ref_obs.to(device=dev, dtype=torch.float32)
                if ref_o.ndim == 1:
                    ref_o = ref_o.unsqueeze(0)
                mu_r, _, _ = ensemble(ref_o, float(ref_rem_ms), use_bf16=use_bf16)
                mu_r_val: torch.Tensor | float = mu_r[0].cpu()
            else:
                mu_r_val = rem_b.cpu()
        mu_c = mu_c.cpu()
        sig_c = sig_c.cpu()
    elif all(("mu_j_ms" in c and "std_j_ms" in c) for c in candidates):
        mu_c = torch.tensor([float(c["mu_j_ms"]) for c in candidates], dtype=torch.float32)
        sig_c = torch.tensor([float(c["std_j_ms"]) for c in candidates], dtype=torch.float32)
        mu_r_val = torch.tensor([float(c.get("mu_j_ref_ms", ref_rem_ms)) for c in candidates], dtype=torch.float32)
    else:
        scored = [
            {**dict(c), "total_score_ms": float(c.get("dt_kin_ms", 0.0)), "bonus_val_ms": 0.0, "vetoed": False}
            for c in candidates
            if float(c.get("dt_kin_ms", 0.0)) >= float(kin_veto_ms)
        ]
        scored.sort(key=lambda x: x["total_score_ms"], reverse=True)
        return select_dp_gate_diverse(scored, top_k=top_k)[0]

    gate = score_candidates_with_triple_gate(
        dt_kin_ms=dt_kin,
        mu_j_cand_ms=mu_c,
        std_j_cand_ms=sig_c,
        mu_j_ref_ms=mu_r_val,
        beta=beta,
        w_val=w_val,
        kin_veto_ms=kin_veto_ms,
        high_sigma_ms=high_sigma_ms,
        high_sigma_min_kin_ms=high_sigma_min_kin_ms,
        sigma_max_ms=sigma_max_ms,
        bonus_clip_ms=bonus_clip_ms,
    )

    kept: list[dict[str, Any]] = []
    for i, c in enumerate(candidates):
        if bool(gate["vetoed"][i].item()):
            continue
        row = dict(c)
        row["delta_v_lcb_ms"] = float(gate["delta_v_lcb_ms"][i].item())
        row["bonus_val_ms"] = float(gate["bonus_val_ms"][i].item())
        row["total_score_ms"] = float(gate["total_score_ms"][i].item())
        row["sigma_tripped"] = bool(gate["sigma_tripped"][i].item())
        row["vetoed"] = False
        kept.append(row)

    kept.sort(key=lambda x: (x["total_score_ms"], float(x.get("dt_kin_ms", 0.0))), reverse=True)
    return select_dp_gate_diverse(kept, top_k=top_k)[0]


def materialize_joint_rlink_kuaila(base_wk: np.ndarray, *, ddir: int = 1, enable: bool = True,
                                    limit: int = 24) -> list[np.ndarray]:
    """Build deterministic action schedules from joint R-Link/ps2/#313 parameter tuples."""
    base = sanitize_want_keys_sub(np.asarray(base_wk, dtype=np.int32))
    if not enable or base.shape[0] < 8:
        return []
    out: list[np.ndarray] = []
    for family in build_joint_rlink_kuaila_candidates(ddir=ddir, enable=True)[:max(0, int(limit))]:
        cand = base.copy()
        n = len(cand)
        a = min(n - 1, int(family["start_tick"]))
        b = min(n, a + max(4, int(family["repeat_duty"]) * 3))
        steer = 2 if int(ddir) >= 0 else 3
        counter = 3 if int(ddir) >= 0 else 2
        cand[a:b, steer] = 1
        cand[a:b, 4] = 1
        # The family carries ps=2, represented by true repeat-down pulses (never booleanized).
        for t in range(a + 2, b, max(2, int(family["repeat_duty"]))):
            cand[t, steer] = 2
        cut_start = min(n, b + max(1, int(family["exit_countersteer"] == M_STRAIGHT)))
        cand[cut_start:min(n, cut_start + 3), counter] = 1
        if int(family["first_nitro"]) and b < n:
            # Launch on the first released-drift frame; the former ``a:b`` search
            # could never succeed because the family marks every frame there drifting.
            cand[b, 0] = 2
        out.append(sanitize_want_keys_sub(cand))
    return out


def packed_clean_topk(scores: torch.Tensor, clean_mask: torch.Tensor, *, top_k: int) -> tuple[torch.Tensor, torch.Tensor]:
    """Select clean candidate indices on-device; stable sort preserves original tie ordering."""
    scores = scores.reshape(-1)
    clean = clean_mask.to(device=scores.device, dtype=torch.bool).reshape(-1)
    if scores.numel() != clean.numel():
        raise ValueError("scores and clean_mask must have the same length")
    idx = torch.arange(scores.numel(), device=scores.device)
    order = torch.argsort(torch.where(clean, scores, torch.full_like(scores, -torch.inf)), descending=True, stable=True)
    order = order[clean[order]][:max(0, int(top_k))]
    return order, scores[order]


def select_dp_gate_diverse(
    candidates: Sequence[Mapping[str, Any]], *, top_k: int = 32, elite_k: int | None = None, edge_sample_k: int = 0,
    rng: np.random.Generator | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep score elites plus best representatives across exit-speed/nitro/lateral bins.

    Returns selected rows and sampled edge rows (the latter are included in selected).
    Stable ordering preserves input order on exact score ties.
    """
    if not candidates or top_k <= 0:
        return [], []
    rows = [dict(c) for c in candidates if not bool(c.get("vetoed", False))]
    rows.sort(key=lambda r: (-float(r.get("total_score_ms", r.get("dt_kin_ms", 0.0))), -float(r.get("dt_kin_ms", 0.0))))
    k = min(int(top_k), len(rows))
    elite = min(k, max(0, int(elite_k if elite_k is not None else k // 2)))
    picked = rows[:elite]
    keys = set(id(r) for r in picked)
    remaining = [r for r in rows if id(r) not in keys]
    rng = rng or np.random.default_rng(0)
    edge_count = min(max(0, int(edge_sample_k)), len(remaining), max(0, k - len(picked)))
    edge = [remaining[i] for i in (rng.choice(len(remaining), size=edge_count, replace=False).tolist() if edge_count else [])]
    picked.extend(edge)
    keys.update(id(r) for r in edge)
    buckets: dict[tuple[int, int, int], dict[str, Any]] = {}
    for row in rows:
        speed = float(row.get("exit_speed_kmh", row.get("speed_kmh", 0.0)))
        nitro = float(row.get("nitro", row.get("nitro_gauge", 0.0)))
        lateral = float(row.get("lateral_m", row.get("lateral", 0.0)))
        key = (int(speed // 20), int(nitro // 500), int((lateral + 20.0) // 2.0))
        buckets.setdefault(key, row)
    for row in buckets.values():
        if len(picked) >= k:
            break
        if id(row) not in keys:
            picked.append(row); keys.add(id(row))
    for row in rows:
        if len(picked) >= k:
            break
        if id(row) not in keys:
            picked.append(row); keys.add(id(row))
    return picked, edge


def build_joint_rlink_kuaila_candidates(*, ddir: int = 1, enable: bool = True) -> list[dict[str, int]]:
    """Enumerate valid R-Link/ps=2/#313 joint macro parameter families (actions remain v22 ids)."""
    if not enable:
        return []
    rlink = M_CORNER_KUAILA_RLINK_L if int(ddir) >= 0 else M_CORNER_KUAILA_RLINK_R
    kuaila = M_KUAILA_L_TIGHT if int(ddir) >= 0 else M_KUAILA_R_TIGHT
    return [
        {"rlink_macro": rlink, "rlink_cycle": cycle, "ps": 2, "kuaila_macro": kuaila,
         "start_tick": start, "repeat_duty": duty, "exit_countersteer": counter, "first_nitro": first_nitro}
        for cycle in (1, 2) for start in (0, 4, 8) for duty in (2, 3, 4)
        for counter in (M_STEER_L if int(ddir) >= 0 else M_STEER_R, M_STRAIGHT)
        for first_nitro in (0, 1)
    ]


class BellmanDPSweeper:
    """Unified N-sector backward Bellman DP sweeper built directly on ``KartCudaEngine``."""

    def __init__(
        self,
        engine: KartCudaEngine | None = None,
        *,
        num_sectors: int = 16,
        overlap_ticks: int = 80,
        rl_ckpt: str | Path | None = None,
        rejoin_ckpt: str | Path | None = None,
        raceline_json: str | Path | None = None,
        value_ckpt: str | Path | None = None,
    ) -> None:
        self.engine = engine
        self.num_sectors = max(1, int(num_sectors))
        self.overlap_ticks = max(0, int(overlap_ticks))
        self.rl_ckpt = rl_ckpt
        self.rejoin_ckpt = rejoin_ckpt
        self.raceline_json = raceline_json
        self.value_ckpt = value_ckpt
        assert_scheme_a_clean(rl_ckpt, rejoin_ckpt, raceline_json, value_ckpt)

    def run(
        self,
        seed_json: str | Path,
        *,
        work_dir: str | Path,
        start_sector: int | None = None,
        end_sector: int = 1,
        parity: str = "all",
        verify_js: bool = True,
        js_runner: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        """Run backward Bellman DP across sectors with monotonic ``0-ULP`` + ``airborne_starts==0`` lock-in."""
        if self.engine is None:
            raise RuntimeError("BellmanDPSweeper.run requires an attached KartCudaEngine.")
        wdir = Path(work_dir)
        assert_scheme_a_clean(seed_json, wdir)
        wdir.mkdir(parents=True, exist_ok=True)

        cur_seed_path = Path(seed_json).resolve()
        seed_wk, _ = load_seed_want_keys(cur_seed_path, strict=True)
        cur_prof = self.engine.profile_trajectory(seed_wk, snapshot_stride=20, capture_snapshots=True)
        cur_seed_sha = compute_wk_sha256(cur_prof.wk)
        best_race_ms = int(cur_prof.race_ms)
        best_eff_ms = float(cur_prof.effective_ms)

        sectors = build_bellman_sectors(
            int(cur_prof.ticks),
            num_sectors=self.num_sectors,
            overlap_ticks=self.overlap_ticks,
            start_sector=start_sector,
            end_sector=end_sector,
            parity=parity,
        )

        val_ensemble: Any = None
        capture_obs_123_fn: Callable[..., list[Any]] | None = None
        if self.value_ckpt is not None and str(self.value_ckpt).strip():
            ensure_webclone_sys_path(self.engine.webclone)
            try:
                from v23_conservative_value import (  # noqa: PLC0415
                    capture_exit_obs_123_from_env,
                    load_v23_value_ensemble,
                )
            except ModuleNotFoundError as exc:
                raise RuntimeError(
                    "Optional value-ensemble gating requires v23_conservative_value.py; "
                    "omit --value-ckpt to run BellmanDPSweeper without RL trainer modules."
                ) from exc

            val_ensemble, _ = load_v23_value_ensemble(self.value_ckpt, device=self.engine.device)
            capture_obs_123_fn = capture_exit_obs_123_from_env

        win_opt = WindowOptimizer(self.engine, max_wall_ticks=24, max_wall_drop_kmh=5.0)
        kuaila_opt = KuailaTransplanter(self.engine)
        rebuilder = CornerRebuilder(self.engine)
        casher = HandoffCasher(
            self.engine,
            rl_ckpt=self.rl_ckpt,
            rejoin_ckpt=self.rejoin_ckpt,
            mask_invalid_actions=True,
            max_wall_ticks=24,
            max_wall_drop_kmh=5.0,
        )

        sector_reports: list[dict[str, Any]] = []
        promotions = 0
        t_dp_start = time.perf_counter()
        print(
            f"[V24-DP] start | seed={cur_seed_path.name} race={best_race_ms}ms eff={best_eff_ms:.1f}ms "
            f"ticks={cur_prof.ticks} sectors={len(sectors)} ({sectors[0].label}..{sectors[-1].label}) "
            f"val_ens={'ON' if val_ensemble is not None else 'OFF'} "
            f"rl={'ON' if self.rl_ckpt else 'OFF'} rejoin={'ON' if self.rejoin_ckpt else 'OFF'}",
            flush=True,
        )

        for sec in sectors:
            t_sec0 = time.perf_counter()
            sec_dir = wdir / sec.label
            ho_dir = sec_dir / "handoffs"
            ho_dir.mkdir(parents=True, exist_ok=True)
            print(
                f"[V24-DP] {sec.label} [{sec.start_tick}:{sec.end_tick}] start | best={best_race_ms}ms eff={best_eff_ms:.1f}ms",
                flush=True,
            )

            t_s = time.perf_counter()
            win_out = sec_dir / f"win_{sec.label}_8ms.json"
            win_res = win_opt.run(
                cur_seed_path,
                out_json=win_out,
                handoff_dir=ho_dir,
                start_tick_min=sec.start_tick,
                end_tick_max=sec.end_tick,
                verify_js=False,
                base_prof=cur_prof,
            )
            print(
                f"[V24-DP] {sec.label}/window done in {time.perf_counter() - t_s:.1f}s | "
                f"final={win_res.get('final_race_ms', best_race_ms)}ms ho={len(win_res.get('handoffs') or [])} "
                f"best={best_race_ms}ms eff={best_eff_ms:.1f}ms",
                flush=True,
            )

            t_s = time.perf_counter()
            kl_res = kuaila_opt.run(
                cur_seed_path,
                out_dir=sec_dir / "kuaila",
                handoff_dir=ho_dir,
                start_tick_min=sec.start_tick,
                end_tick_max=sec.end_tick,
                verify_js=False,
                base_prof=cur_prof,
            )
            print(
                f"[V24-DP] {sec.label}/kuaila done in {time.perf_counter() - t_s:.1f}s | "
                f"blocks={kl_res.get('blocks_detected', 0)} ho={len(kl_res.get('handoffs') or [])} "
                f"best={best_race_ms}ms eff={best_eff_ms:.1f}ms",
                flush=True,
            )

            t_s = time.perf_counter()
            rb_res = rebuilder.run(
                cur_seed_path,
                out_dir=sec_dir / "rebuild",
                raceline_json=self.raceline_json,
                handoff_dir=ho_dir,
                start_tick_min=sec.start_tick,
                end_tick_max=sec.end_tick,
                verify_js=False,
                base_prof=cur_prof,
            )
            print(
                f"[V24-DP] {sec.label}/rebuild done in {time.perf_counter() - t_s:.1f}s | "
                f"corners={rb_res.get('corners_targeted', rb_res.get('corners_found', 0))} ho={len(rb_res.get('handoffs') or [])} "
                f"best={best_race_ms}ms eff={best_eff_ms:.1f}ms",
                flush=True,
            )

            t_s = time.perf_counter()
            raw_handoffs = load_and_sort_handoffs(
                ho_dir,
                total_seed_ticks=int(cur_prof.ticks),
                current_best_race_ms=best_race_ms,
                min_gain_ms=-3.0,
                max_items=128,
            )
            vetted_handoffs: list[HandoffItem] = raw_handoffs
            prefix_cache: dict[str, dict[str, Any]] = {}
            if raw_handoffs:
                ref_we = min(int(cur_prof.ticks), max(1, int(sec.end_tick)))
                ref_rem_ms = max(0.0, float(best_race_ms - ref_we * self.engine.tick_ms))
                ref_obs_t: torch.Tensor | None = None
                if val_ensemble is not None and capture_obs_123_fn is not None:
                    self.engine.profile_trajectory(cur_prof.wk[:ref_we], capture_snapshots=False)
                    ref_obs_list = capture_obs_123_fn(self.engine.vec_env, [0], prefix_wks=[cur_prof.wk[:ref_we]])
                    if ref_obs_list:
                        ref_obs_t = torch.as_tensor(ref_obs_list[0], dtype=torch.float32)

                prefix_cache = build_prefix_profile_cache(self.engine, raw_handoffs, capture_obs_fn=(capture_obs_123_fn if val_ensemble is not None else None))
                cand_rows: list[dict[str, Any]] = []
                for item in raw_handoffs:
                    obs_vec = prefix_cache.get(str(item.prefix_sha256), {}).get("obs")
                    if obs_vec is None:
                        obs_vec = item.exit_obs
                    cand_rows.append(
                        {
                            "handoff_item": item,
                            "dt_kin_ms": float(item.stage1_gain_ms),
                            "obs": obs_vec,
                            "ref_rem_ms": max(0.0, float(best_race_ms - item.w_end * self.engine.tick_ms)),
                        }
                    )
                ranked_rows = filter_handoff_candidates_triple_gate(
                    cand_rows,
                    ensemble=val_ensemble,
                    ref_obs=ref_obs_t,
                    ref_rem_ms=ref_rem_ms,
                    top_k=32,
                )
                vetted_handoffs = [r["handoff_item"] for r in ranked_rows]
            print(
                f"[V24-DP] {sec.label}/gate done in {time.perf_counter() - t_s:.1f}s | "
                f"raw_ho={len(raw_handoffs)} kept_ho={len(vetted_handoffs)} "
                f"best={best_race_ms}ms eff={best_eff_ms:.1f}ms",
                flush=True,
            )

            t_s = time.perf_counter()
            cash_out = sec_dir / f"cashed_{sec.label}_8ms.json"
            cash_res = casher.run(
                cur_seed_path,
                ho_dir,
                out_json=cash_out,
                verify_js=False,
                handoff_items=vetted_handoffs,
                base_prof=cur_prof,
                prefix_cache=prefix_cache if raw_handoffs else None,
                diagnostics_json=sec_dir / "casher_channels.json",
            )
            print(
                f"[V24-DP] {sec.label}/cash done in {time.perf_counter() - t_s:.1f}s | "
                f"eval={cash_res.get('handoffs_evaluated', 0)} prom={cash_res.get('promotions', 0)} "
                f"final={cash_res.get('final_race_ms', best_race_ms)}ms best={best_race_ms}ms eff={best_eff_ms:.1f}ms",
                flush=True,
            )

            promoted_this_sec = False
            cand_paths = [
                win_out,
                Path(str(kl_res.get("out_json", ""))) if kl_res.get("out_json") else None,
                Path(str(rb_res.get("out_json", ""))) if rb_res.get("out_json") else None,
                cash_out,
            ]
            for cand_p in cand_paths:
                if cand_p is None or not cand_p.is_file():
                    continue
                c_wk, _ = load_seed_want_keys(cand_p, strict=True)
                if compute_wk_sha256(c_wk) == cur_seed_sha:
                    continue
                c_prof = self.engine.profile_trajectory(c_wk, capture_snapshots=False)
                if c_prof.done != "finished":
                    continue
                gate = verify_triple_admission_gate(
                    cand_p,
                    track=self.engine.resolved.track.track_id,
                    webclone=self.engine.webclone,
                    airborne_starts=c_prof.airborne_starts,
                    wall_ticks=c_prof.wall_ticks,
                    max_wall_ticks=24,
                    max_wall_drop_kmh=5.0,
                    rescues=c_prof.rescues,
                    heavy_slams=c_prof.heavy_slams,
                    run_js=bool(verify_js),
                    runner=js_runner,
                )
                js_ok = gate.js_zero_ulp if verify_js else gate.passed
                if should_promote_monotonic(
                    cand_race_ms=c_prof.race_ms,
                    cand_eff_ms=c_prof.effective_ms,
                    best_race_ms=best_race_ms,
                    best_eff_ms=best_eff_ms,
                    js_zero_ulp=js_ok,
                    airborne_starts=c_prof.airborne_starts,
                    rescues=c_prof.rescues,
                    heavy_slams=c_prof.heavy_slams,
                ):
                    best_race_ms = int(c_prof.race_ms)
                    best_eff_ms = float(c_prof.effective_ms)
                    cur_prof = self.engine.profile_trajectory(c_prof.wk, snapshot_stride=20, capture_snapshots=True)
                    cur_seed_sha = compute_wk_sha256(cur_prof.wk)
                    locked_p = wdir / f"dp_{sec.label}_{best_race_ms}ms_8ms_fingering.json"
                    export_8ms_fingering_json(
                        locked_p,
                        c_prof.wk,
                        resolved=self.engine.resolved,
                        race_ms=best_race_ms,
                        airborne_starts=0,
                        wall_ticks=int(c_prof.wall_ticks),
                        max_wall_drop_kmh=float(c_prof.max_wall_drop),
                        rescues=0,
                        source=f"gpu_engine_bellman_dp_{sec.label}",
                    )
                    cur_seed_path = locked_p
                    promotions += 1
                    promoted_this_sec = True

            print(
                f"[V24-DP] {sec.label} finished in {time.perf_counter() - t_sec0:.1f}s | "
                f"{'PROMOTED' if promoted_this_sec else 'keep'} best={best_race_ms}ms eff={best_eff_ms:.1f}ms "
                f"(raw_ho={len(raw_handoffs)}, kept_ho={len(vetted_handoffs)})",
                flush=True,
            )
            sector_reports.append(
                {
                    "sector": sec.label,
                    "start_tick": sec.start_tick,
                    "end_tick": sec.end_tick,
                    "handoffs_raw": len(raw_handoffs),
                    "handoffs_triple_gate_kept": len(vetted_handoffs),
                    "value_ensemble_active": bool(val_ensemble is not None),
                    "promoted": promoted_this_sec,
                    "best_race_ms": best_race_ms,
                }
            )

        print(
            f"[V24-DP] done in {time.perf_counter() - t_dp_start:.1f}s | "
            f"promotions={promotions}/{len(sectors)} best={best_race_ms}ms eff={best_eff_ms:.1f}ms "
            f"seed={cur_seed_path.name}",
            flush=True,
        )

        summary = {
            "num_sectors": len(sectors),
            "promotions": promotions,
            "value_ensemble_active": bool(val_ensemble is not None),
            "best_race_ms": best_race_ms,
            "best_seed_json": str(cur_seed_path),
            "sectors": sector_reports,
        }
        _atomic_write_json(wdir / "bellman_dp_summary.json", summary)
        return summary
