#!/usr/bin/env python3
"""V23 Phase 2: 135-d (123-d + 12-d T_goal) 8ms 8-Head Goal-Conditioned Rejoin Policy Trainer.

100% STRICT Scheme A (self-produced 0-ULP PB trajectories only; zero external references).

Core design (aligned with `v23_scheme_a_execution_plan.md` Module 3 & Phase 2):
  1. `compute_rejoin_goal_token_12d(...)`:
     Projects target 6-DoF manifold state `s*(p*)` into the vehicle body-local frame:
       g12 = [dx_local/4m, dz_local/20m, dy/2m, sin(d_yaw), cos(d_yaw)-1,
              (v_fwd - v_fwd*)/50, (v_lat - v_lat*)/30, (omega_y - omega_y*)/2,
              slip - slip*, (G - G*)/3740, n_nitro - n_nitro*, tau_rem]
     Concatenated with the 123-d V22.8/V23 obs (`122-d + raw_steer_sign`) -> `135-d`.
  2. `V23RejoinActorCritic` (`lite` preset, ~1.26M params):
     17 semantic tokens (16 V22.8 tokens + 17th `T_goal` 12-d projection) + `[STRAT]` CLS
     -> 2-layer Pre-LN SDPA Transformer (`d=64, h=4`) -> 32-d strategy vector + 135-d residual
     -> separate Pre-LN SiLU SimBa actor (`8-Head` `[L,R,Drift,Nitro,Exceed,SBoost_tap,RDown_L,RDown_R]`)
     and **strict FP32 Critic**, with `RunningObsNorm(135)` & BF16 `forward_actor_only` for Casher Stage 2B.
  3. Self-supervised short-horizon (`H = 188` ticks = `1.504s` @ `8ms`, `action_repeat=1`) On-Policy PPO:
     Replays our own `--ref-pb-json` to build `RefManifoldTable` + corner-exit snapshot bank,
     injects in-VRAM physical perturbations (`lat +/-3.5m`, `yaw +/-18 deg`, `spd +25/-15 km/h`,
     `slip +/-0.35 rad`, `gauge +/-1200`), and trains dense potential shaping + 6-DoF terminal hit bonus.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

_THIS_FILE = Path(__file__).resolve()
_RL_DIR = _THIS_FILE.parent
_WEBCLONE_DIR = _RL_DIR.parent
_GPU_DIR = _WEBCLONE_DIR / "bench" / "gpu"
for _p in (
    str(_WEBCLONE_DIR),
    str(_RL_DIR),
    str(_GPU_DIR / "m4"),
    str(_GPU_DIR / "cuda_native"),
    str(_GPU_DIR / "m3"),
    str(_GPU_DIR / "m2"),
    str(_GPU_DIR),
):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from v22_macro_transformer import (  # noqa: E402
    V22_ACTION_NAMES_RDOWN,
    V22_MODEL_PRESETS,
    V22_NUM_HEADS_RDOWN,
    V22_OBS_DIM_WITH_RAW_STEER,
    V22_T0_DIM,
    V22_T1_DIM,
    V22_T2_DIM,
    V22_T3_DIM,
    V22_TOKEN_PERM_INDICES_123,
    V22_WP_COUNT,
    V22_WP_DIM,
    PreLNTransformerBlock,
    RunningObsNorm,
    SimBaTrunk,
    _BaseV22ActorCritic,
    _is_autocast_active,
    _orthogonal_init,
    bernoulli_log_prob_and_entropy,
    count_parameters,
)
from train_macro_ppo import (  # noqa: E402
    assert_scheme_a_path,
    compute_gae_with_truncation,
    eval_batch_values_fp32,
)
from gpu_engine.policy_actions import compute_v22_action_valid_mask  # noqa: E402

# ---------------------------------------------------------------------------
# Locked V23 Rejoin ABI Constants (Rejoin v2: Gauge Schema v2 + Reachable Time Targets)
# ---------------------------------------------------------------------------
V23_REJOIN_BASE_OBS_DIM: int = V22_OBS_DIM_WITH_RAW_STEER  # 123
V23_REJOIN_GOAL_DIM: int = 12
V23_REJOIN_OBS_DIM: int = V23_REJOIN_BASE_OBS_DIM + V23_REJOIN_GOAL_DIM  # 135
V23_REJOIN_NUM_HEADS: int = V22_NUM_HEADS_RDOWN  # 8
V23_REJOIN_NUM_TOKENS: int = 18  # 1 [STRAT] CLS + 16 V22.8 semantic tokens + 1 T_goal token
V23_REJOIN_HORIZON_TICKS: int = 220  # 220 * 8ms = 1.760s (ample convergence margin for [60..140]t targets)
V23_REJOIN_TICK_S: float = 0.008
V23_REJOIN_CKPT_SCHEMA: str = "v23_rejoin_policy_ckpt_v1"
V23_REJOIN_GAUGE_SCHEMA: str = "v2"  # clamp(n_pack[3] + n_pack[2], 0, drift_max_gauge)
V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS: float = 250.0  # R-Link fires in ps==2; 250ms protects active nitro ps in {3,4,10}

# Default 6-DoF manifold hit thresholds (Rejoin v2)
V23_HIT_MAX_POS_M: float = 0.35
V23_HIT_MAX_YAW_DEG: float = 2.5
V23_HIT_MAX_SLIP_RAD: float = 0.08
V23_HIT_MAX_SPD_KMH: float = 3.0

# Ultra-tight manifold hit thresholds (for tight_hit_rate telemetry & [ACTIVE-SNAP] gating)
V23_TIGHT_HIT_MAX_POS_M: float = 0.12
V23_TIGHT_HIT_MAX_YAW_DEG: float = 0.8
V23_TIGHT_HIT_MAX_SLIP_RAD: float = 0.04
V23_TIGHT_HIT_MAX_SPD_KMH: float = 1.5


# ---------------------------------------------------------------------------
# STRICT Scheme A Metadata Guard
# ---------------------------------------------------------------------------
_EXTRA_FORBIDDEN_RE = re.compile(
    r"(?:competitor[_\-]?intel|omystico|_top6_dataset|ksv[\-_]ref|v18_exp_shards|id[=_\-]?(?:385|389|390))",
    re.IGNORECASE,
)


def assert_rejoin_scheme_a_clean(*paths_or_texts: str | Path | None) -> None:
    """Fail-closed STRICT Scheme A purity guard for all rejoin inputs/outputs."""
    for item in paths_or_texts:
        if item is None:
            continue
        s = str(item).strip()
        if not s:
            continue
        assert_scheme_a_path(s)
        if _EXTRA_FORBIDDEN_RE.search(s.replace("\\", "/")):
            raise ValueError(f"[SCHEME-A-BLOCK] Forbidden reference pattern detected: {s!r}")


# ---------------------------------------------------------------------------
# Coordinate Frame Math & 12-d Body-Local Goal Token `T_goal`
# ---------------------------------------------------------------------------
def wrap_angle_rad(delta: torch.Tensor) -> torch.Tensor:
    """Wrap angle difference cleanly into ``[-pi, pi]`` without branch discontinuities."""
    return torch.atan2(torch.sin(delta), torch.cos(delta))


def yaw_from_forward_xz(forward: torch.Tensor) -> torch.Tensor:
    """Compute KartSim Y-up heading angle ``psi = atan2(fx, fz)`` where ``psi=0 => fwd=(0,0,1)``."""
    return torch.atan2(forward[..., 0].float(), forward[..., 2].float())


def basis_xz_from_yaw(yaw: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    """Return horizontal orthonormal ``(forward_3d, right_3d)`` for KartSim Y-up yaw ``psi``."""
    s = torch.sin(yaw.float())
    c = torch.cos(yaw.float())
    z = torch.zeros_like(s)
    fwd = torch.stack((s, z, c), dim=-1)
    right = torch.stack((c, z, -s), dim=-1)
    return fwd, right


def _safe_clamp(x: torch.Tensor, lo: float, hi: float) -> torch.Tensor:
    return torch.nan_to_num(x.float(), nan=0.0, posinf=hi, neginf=lo).clamp(lo, hi)


def compute_rejoin_goal_token_12d(
    *,
    pos: torch.Tensor,
    pos_star: torch.Tensor,
    yaw: torch.Tensor | None = None,
    yaw_star: torch.Tensor,
    forward: torch.Tensor | None = None,
    right: torch.Tensor | None = None,
    fwd_spd: torch.Tensor,
    fwd_spd_star: torch.Tensor,
    lat_spd: torch.Tensor,
    lat_spd_star: torch.Tensor,
    omega_y: torch.Tensor,
    omega_y_star: torch.Tensor,
    slip: torch.Tensor,
    slip_star: torch.Tensor,
    gauge: torch.Tensor,
    gauge_star: torch.Tensor,
    nitro_slots: torch.Tensor,
    nitro_slots_star: torch.Tensor,
    tau_rem: torch.Tensor,
    gauge_scale: float = 3740.0,
) -> torch.Tensor:
    """Compute vectorized 12-d body-local target manifold residual token ``T_goal`` (``[..., 12]``).

    Exact formula (V23 Execution Spec Section 2 Module 3):
      ``[dx_local/4, dz_local/20, dy/2, sin(d_yaw), cos(d_yaw)-1,
         (v_fwd - v_fwd*)/50, (v_lat - v_lat*)/30, (omega_y - omega_y*)/2,
         slip - slip*, (G - G*)/3740, n_nitro - n_nitro*, tau_rem]``

    Coordinate projection:
      World displacement ``dp = pos_star - pos`` is projected onto the vehicle's horizontal
      orthonormal basis ``(right, forward)`` (either provided directly from ``live_device.s``
      or synthesized from ``yaw`` via ``forward=(sin(yaw),0,cos(yaw))``, ``right=(cos(yaw),0,-sin(yaw))``).
    """
    pos_f = pos.float()
    pos_s = pos_star.float()
    dp = pos_s - pos_f

    if forward is not None:
        fwd_f = forward.float()
        fh = torch.hypot(fwd_f[..., 0], fwd_f[..., 2])
        safe_fh = torch.where(fh > 1e-6, fh, torch.ones_like(fh))
        fx = torch.where(fh > 1e-6, fwd_f[..., 0] / safe_fh, torch.zeros_like(fh))
        fz = torch.where(fh > 1e-6, fwd_f[..., 2] / safe_fh, torch.ones_like(fh))
        if right is not None:
            right_f = right.float()
            rh = torch.hypot(right_f[..., 0], right_f[..., 2])
            safe_rh = torch.where(rh > 1e-6, rh, torch.ones_like(rh))
            rx = torch.where(rh > 1e-6, right_f[..., 0] / safe_rh, fz)
            rz = torch.where(rh > 1e-6, right_f[..., 2] / safe_rh, -fx)
        else:
            rx, rz = fz, -fx
        cur_yaw = torch.atan2(fx, fz) if yaw is None else yaw.float()
    else:
        if yaw is None:
            raise ValueError("compute_rejoin_goal_token_12d requires either `forward` or `yaw`")
        cur_yaw = yaw.float()
        fx = torch.sin(cur_yaw)
        fz = torch.cos(cur_yaw)
        rx = fz
        rz = -fx

    dx_local = dp[..., 0] * rx + dp[..., 2] * rz
    dz_local = dp[..., 0] * fx + dp[..., 2] * fz
    dy = dp[..., 1]

    d_yaw = wrap_angle_rad(yaw_star.float() - cur_yaw)
    g_scale = max(1.0, float(gauge_scale))

    cols = (
        _safe_clamp(dx_local / 4.0, -10.0, 10.0),
        _safe_clamp(dz_local / 20.0, -15.0, 15.0),
        _safe_clamp(dy / 2.0, -10.0, 10.0),
        _safe_clamp(torch.sin(d_yaw), -1.0, 1.0),
        _safe_clamp(torch.cos(d_yaw) - 1.0, -2.0, 0.0),
        _safe_clamp((fwd_spd.float() - fwd_spd_star.float()) / 50.0, -5.0, 5.0),
        _safe_clamp((lat_spd.float() - lat_spd_star.float()) / 30.0, -5.0, 5.0),
        _safe_clamp((omega_y.float() - omega_y_star.float()) / 2.0, -5.0, 5.0),
        _safe_clamp(slip.float() - slip_star.float(), -3.0, 3.0),
        _safe_clamp((gauge.float() - gauge_star.float()) / g_scale, -3.0, 3.0),
        _safe_clamp(nitro_slots.float() - nitro_slots_star.float(), -4.0, 4.0),
        _safe_clamp(tau_rem.float(), 0.0, 1.0),
    )
    return torch.stack(cols, dim=-1)


def concat_rejoin_obs_135(obs_123: torch.Tensor, goal_12: torch.Tensor) -> torch.Tensor:
    """Concatenate ``obs_123 [..., 123]`` and ``goal_12 [..., 12]`` into ``[..., 135]`` float32."""
    if int(obs_123.shape[-1]) != V23_REJOIN_BASE_OBS_DIM:
        raise ValueError(f"Expected 123-d base obs, got {int(obs_123.shape[-1])}")
    if int(goal_12.shape[-1]) != V23_REJOIN_GOAL_DIM:
        raise ValueError(f"Expected 12-d goal token, got {int(goal_12.shape[-1])}")
    return torch.cat((obs_123.float(), goal_12.float()), dim=-1)


# ---------------------------------------------------------------------------
# 6-DoF Manifold Hit Check, Dense Potential & Terminal Reward
# ---------------------------------------------------------------------------
def compute_perpendicular_manifold_error(
    pos: torch.Tensor,
    pos_star: torch.Tensor,
    ref_right: torch.Tensor,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Return ``(e_perp, e_lat_abs, e_y_abs)`` perpendicular to the reference horizontal tangent.

    Projects world displacement ``dp = pos - pos_star`` onto the reference horizontal right axis
    ``r_hat = ref_right_xz / ||ref_right_xz||`` and vertical Y axis, eliminating all longitudinal
    along-track bias so running faster than the reference tick never incurs position penalty.
    """
    dp = pos.float() - pos_star.float()
    rr = ref_right.float()
    rh = torch.hypot(rr[..., 0], rr[..., 2]).clamp(min=1e-6)
    e_lat_abs = (dp[..., 0] * (rr[..., 0] / rh) + dp[..., 2] * (rr[..., 2] / rh)).abs()
    e_y_abs = dp[..., 1].abs()
    e_perp = torch.hypot(e_lat_abs, e_y_abs)
    return e_perp, e_lat_abs, e_y_abs


def check_rejoin_manifold_hit(
    *,
    pos: torch.Tensor,
    pos_star: torch.Tensor,
    yaw: torch.Tensor,
    yaw_star: torch.Tensor,
    slip: torch.Tensor,
    slip_star: torch.Tensor,
    spd_kmh: torch.Tensor,
    spd_star_kmh: torch.Tensor,
    nitro_slots: torch.Tensor,
    nitro_slots_star: torch.Tensor,
    rescues: torch.Tensor | None = None,
    heavy_slams: torch.Tensor | None = None,
    ref_right: torch.Tensor | None = None,
    max_pos_err_m: float = V23_HIT_MAX_POS_M,
    max_yaw_err_deg: float = V23_HIT_MAX_YAW_DEG,
    max_slip_err_rad: float = V23_HIT_MAX_SLIP_RAD,
    max_spd_err_kmh: float = V23_HIT_MAX_SPD_KMH,
) -> dict[str, torch.Tensor]:
    """Evaluate exact 6-DoF manifold alignment hit criteria (Rejoin v4).

    When ``ref_right`` is provided (default in Rejoin v4 training), position error is measured
    strictly perpendicular to the spatial-progress reference tangent ``e_perp = hypot(e_lat, e_y)``
    so longitudinal speed lead never causes false misses; when ``ref_right is None``, falls back
    to 3D Euclidean distance ``||pos - pos_star||_2`` for backward compatibility with Casher snap.

    Hit iff ALL hold simultaneously:
      - ``pos_err_m <= max_pos_err_m`` (perpendicular ``e_perp`` when ``ref_right`` given, else 3D)
      - ``e_yaw <= max_yaw_err_deg`` (wrapped absolute heading error)
      - ``|e_slip| <= max_slip_err_rad``
      - ``max(0, v* - v) <= max_spd_err_kmh`` (asymmetric under-speed only)
      - ``n_nitro >= n_nitro*`` (no nitro slot deficit)
      - ``rescues == 0`` and ``heavy_slams == 0`` (when provided)
    """
    pos_err_3d_m = torch.linalg.vector_norm(pos.float() - pos_star.float(), dim=-1)
    if ref_right is not None:
        pos_err_m, lat_err_m, y_err_m = compute_perpendicular_manifold_error(pos, pos_star, ref_right)
    else:
        pos_err_m = pos_err_3d_m
        lat_err_m = pos_err_3d_m
        y_err_m = (pos.float()[..., 1] - pos_star.float()[..., 1]).abs()
    yaw_err_rad = wrap_angle_rad(yaw.float() - yaw_star.float()).abs()
    yaw_err_deg = yaw_err_rad * (180.0 / math.pi)
    slip_err_rad = (slip.float() - slip_star.float()).abs()
    spd_err_kmh = (spd_kmh.float() - spd_star_kmh.float()).abs()
    # Asymmetric under-speed: faster than reference (v_cur > v_ref) is NEVER penalized or rejected!
    under_spd_kmh = torch.clamp(spd_star_kmh.float() - spd_kmh.float(), min=0.0)
    nitro_ok = nitro_slots.to(torch.float32) >= (nitro_slots_star.to(torch.float32) - 1e-4)

    hit = (
        (pos_err_m <= float(max_pos_err_m))
        & (yaw_err_deg <= float(max_yaw_err_deg))
        & (slip_err_rad <= float(max_slip_err_rad))
        & (under_spd_kmh <= float(max_spd_err_kmh))
        & nitro_ok
    )
    tight_hit = (
        (pos_err_m <= V23_TIGHT_HIT_MAX_POS_M)
        & (yaw_err_deg <= V23_TIGHT_HIT_MAX_YAW_DEG)
        & (slip_err_rad <= V23_TIGHT_HIT_MAX_SLIP_RAD)
        & (under_spd_kmh <= V23_TIGHT_HIT_MAX_SPD_KMH)
        & nitro_ok
    )
    if rescues is not None:
        hit = hit & (rescues <= 0)
        tight_hit = tight_hit & (rescues <= 0)
    if heavy_slams is not None:
        hit = hit & (heavy_slams <= 0)
        tight_hit = tight_hit & (heavy_slams <= 0)
    return {
        "hit": hit,
        "tight_hit": tight_hit,
        "pos_err_m": pos_err_m,
        "pos_err_3d_m": pos_err_3d_m,
        "lat_err_m": lat_err_m,
        "y_err_m": y_err_m,
        "yaw_err_rad": yaw_err_rad,
        "yaw_err_deg": yaw_err_deg,
        "slip_err_rad": slip_err_rad,
        "spd_err_kmh": spd_err_kmh,
        "under_spd_kmh": under_spd_kmh,
        "nitro_ok": nitro_ok,
    }


def compute_rejoin_potential(
    *,
    pos: torch.Tensor,
    pos_star: torch.Tensor,
    yaw: torch.Tensor,
    yaw_star: torch.Tensor,
    slip: torch.Tensor,
    slip_star: torch.Tensor,
    spd_kmh: torch.Tensor,
    spd_star_kmh: torch.Tensor,
    nitro_slots: torch.Tensor,
    nitro_slots_star: torch.Tensor,
    receding_mask: torch.Tensor | None = None,
    ref_right: torch.Tensor | None = None,
    w_spd: float = 0.35,
) -> torch.Tensor:
    """Smooth bounded dense potential ``Phi_rejoin(s) <= 0`` (0 at or faster than target manifold).

    Design invariants (Rejoin v5):
      - **Asymmetric speed penalty** (strengthened ``w_spd=0.35``): ONLY penalizes under-speed
        ``max(0, v* - v)``; arriving faster than ``v*`` incurs ZERO speed penalty (eliminates
        braking-to-match-old-seed hacking while strongly discouraging speed scrubbing).
      - **100% spatial-progress perpendicular manifold projection**: whenever ``ref_right`` is
        supplied, ALL envs (fixed-target AND receding) measure pure perpendicular cross-track +
        vertical offset ``e_perp = hypot(e_lat, e_y)`` against the reference tangent, completely
        eliminating longitudinal lead penalty (`receding_mask` retained for API compatibility).
    """
    _ = receding_mask
    if ref_right is not None:
        pos_err, _, _ = compute_perpendicular_manifold_error(pos, pos_star, ref_right)
        pos_err = pos_err.clamp(max=250.0)
    else:
        pos_err = torch.linalg.vector_norm(pos.float() - pos_star.float(), dim=-1).clamp(max=250.0)
    yaw_err = wrap_angle_rad(yaw.float() - yaw_star.float()).abs()
    slip_err = (slip.float() - slip_star.float()).abs().clamp(max=2.0)
    # Asymmetric under-speed only: v_cur >= v_ref => 0 penalty!
    under_spd_ms = torch.clamp(spd_star_kmh.float() - spd_kmh.float(), min=0.0).clamp(max=150.0) / 3.6
    nitro_def = torch.clamp(nitro_slots_star.float() - nitro_slots.float(), min=0.0, max=3.0)
    return -(
        0.12 * pos_err
        + 1.50 * yaw_err
        + 1.00 * slip_err
        + float(w_spd) * under_spd_ms
        + 0.60 * nitro_def
    )


def compute_rejoin_potential_shaping(
    phi_prev: torch.Tensor,
    phi_next: torch.Tensor,
    *,
    gamma: float,
    hit_mask: torch.Tensor,
    fail_mask: torch.Tensor,
) -> torch.Tensor:
    """PBRS term with all true terminal next-state potentials forced to exactly zero."""
    phi_n_eff = torch.where(hit_mask | fail_mask, torch.zeros_like(phi_next), phi_next)
    return float(gamma) * phi_n_eff - phi_prev


def compute_rejoin_reward(
    *,
    phi_prev: torch.Tensor,
    phi_next: torch.Tensor,
    gamma: float,
    hit_info: dict[str, torch.Tensor],
    wall_drop_kmh: torch.Tensor,
    hit_mask: torch.Tensor,
    fail_mask: torch.Tensor,
    dt_s: float = V23_REJOIN_TICK_S,
    slam_threshold_kmh: float = 25.0,
    slam_coef: float = 0.08,
    fail_penalty: float = 5.0,
    prog_delta_m: torch.Tensor | None = None,
    progress_coef: float = 0.06,
    spd_kmh: torch.Tensor | None = None,
    spd_star_kmh: torch.Tensor | None = None,
    spd_keep_coef: float = 0.04,
    spd_floor: float = 0.97,
) -> torch.Tensor:
    """Compute V23 Rejoin v5 dense shaping + progress/speed-keeping + terminal alignment reward:

      ``r_t = -dt + gamma * Phi(s_{t+1}) - Phi(s_t) + c_prog * dp - c_spd * max(0, spd_floor*v* - v)/50 - c_slam * max(0, wall_drop - 25)``
      ``R_term = I_hit * (20.0 - 8.0*e_pos - 4.0*e_psi - 3.0*e_slip - 2.0*e_v)``
    """
    shaping = compute_rejoin_potential_shaping(
        phi_prev, phi_next, gamma=gamma, hit_mask=hit_mask, fail_mask=fail_mask
    )
    slam_pen = float(slam_coef) * torch.clamp(wall_drop_kmh.float() - float(slam_threshold_kmh), min=0.0)
    step_r = -float(dt_s) + shaping - slam_pen

    if prog_delta_m is not None and float(progress_coef) != 0.0:
        step_r = step_r + float(progress_coef) * prog_delta_m.float().clamp(-2.0, 4.0)
    if spd_kmh is not None and spd_star_kmh is not None and float(spd_keep_coef) > 0.0:
        spd_floor_kmh = float(spd_floor) * spd_star_kmh.float().clamp(min=0.0)
        spd_deficit = torch.clamp(spd_floor_kmh - spd_kmh.float(), min=0.0) / 50.0
        step_r = step_r - float(spd_keep_coef) * spd_deficit

    e_pos = hit_info["pos_err_m"].float()
    e_psi = hit_info["yaw_err_rad"].float()
    e_slip = hit_info["slip_err_rad"].float()
    e_v = hit_info.get("under_spd_kmh", hit_info["spd_err_kmh"]).float() / 3.6
    raw_term = 20.0 - 8.0 * e_pos - 4.0 * e_psi - 3.0 * e_slip - 2.0 * e_v
    term_bonus = torch.where(hit_mask, raw_term.clamp(min=1.0), torch.zeros_like(raw_term))
    fail_pen = torch.where(fail_mask & (~hit_mask), torch.full_like(step_r, float(fail_penalty)), torch.zeros_like(step_r))
    return step_r + term_bonus - fail_pen


def compute_weighted_masked_entropy(
    head_ent: torch.Tensor,
    vmask: torch.Tensor,
    *,
    rdown_ent_scale: float = 0.25,
) -> torch.Tensor:
    """Compute masked multi-head PPO entropy with lower weight on `#313` RDown heads (`6, 7`) when `num_heads >= 8`.

    Avoids random exploration taps on `RDown_L / RDown_R` that scrub race speed while leaving
    6-head policies (`num_heads < 8`) untouched.
    """
    eff = head_ent * vmask
    n_heads = int(eff.shape[-1])
    if n_heads >= 8:
        scale = float(rdown_ent_scale)
        if scale != 1.0:
            weights = torch.ones(n_heads, device=eff.device, dtype=eff.dtype)
            weights[-2:] = scale
            eff = eff * weights
    return eff.sum(dim=-1).mean()


def compute_curriculum_scale(
    round_idx: int,
    total_rounds: int,
    curriculum_frac: float = 0.35,
    *,
    min_scale: float = 0.20,
) -> float:
    """Linearly ramp perturbation scale from `min_scale` (0.20x) to `1.0x` over the first `curriculum_frac` rounds."""
    cf = float(curriculum_frac)
    if cf <= 0.0 or int(total_rounds) <= 1:
        return 1.0
    ramp_rounds = max(1.0, float(total_rounds) * cf)
    t = max(0.0, min(1.0, float(max(0, int(round_idx) - 1)) / ramp_rounds))
    ms = max(0.0, min(1.0, float(min_scale)))
    return float(ms + (1.0 - ms) * t)


# ---------------------------------------------------------------------------
# Lightweight 135-d 8ms 8-Head Macro-Transformer Actor-Critic (~1.26M params)
# ---------------------------------------------------------------------------
class V23RejoinMacroEncoder(nn.Module):
    """135-d -> 17 Semantic Tokens (16 V22.8 + T_goal 12-d) + [STRAT] CLS -> 2-Layer Pre-LN Transformer -> 32-d."""

    def __init__(
        self,
        *,
        obs_dim: int = V23_REJOIN_OBS_DIM,
        d_model: int = 64,
        n_heads: int = 4,
        tf_layers: int = 2,
        tf_ffn_mult: int = 2,
        strat_dim: int = 32,
        ln_eps: float = 1e-5,
    ) -> None:
        super().__init__()
        if int(obs_dim) != V23_REJOIN_OBS_DIM:
            raise ValueError(f"V23RejoinMacroEncoder expects obs_dim={V23_REJOIN_OBS_DIM}, got {obs_dim}")
        self.obs_dim = int(obs_dim)
        self.t3_dim = V22_T3_DIM + 1  # 6 (5 prev_act + raw_steer_sign)
        self.t0123_dim = V22_T0_DIM + V22_T1_DIM + V22_T2_DIM + self.t3_dim  # 75
        self.goal_dim = V23_REJOIN_GOAL_DIM  # 12
        self.d_model = int(d_model)
        self.n_heads = int(n_heads)
        self.tf_layers = max(1, int(tf_layers))
        self.strat_dim = int(strat_dim)

        self.proj_t0 = nn.Linear(V22_T0_DIM, self.d_model)
        self.proj_t1 = nn.Linear(V22_T1_DIM, self.d_model)
        self.proj_t2 = nn.Linear(V22_T2_DIM, self.d_model)
        self.proj_t3 = nn.Linear(self.t3_dim, self.d_model)
        self.proj_wp = nn.Linear(V22_WP_DIM, self.d_model)
        self.proj_goal = nn.Linear(self.goal_dim, self.d_model)

        self.strat_token = nn.Parameter(torch.zeros(1, 1, self.d_model))
        self.pos_embed = nn.Parameter(torch.zeros(1, V23_REJOIN_NUM_TOKENS, self.d_model))
        nn.init.normal_(self.strat_token, std=0.02)
        nn.init.normal_(self.pos_embed, std=0.02)

        self.blocks = nn.ModuleList(
            [
                PreLNTransformerBlock(self.d_model, self.n_heads, tf_ffn_mult, ln_eps=ln_eps)
                for _ in range(self.tf_layers)
            ]
        )
        self.out_norm = nn.LayerNorm(self.d_model, eps=ln_eps)
        self.strat_proj = nn.Linear(self.d_model, self.strat_dim)

        for proj in (self.proj_t0, self.proj_t1, self.proj_t2, self.proj_t3, self.proj_wp, self.proj_goal):
            _orthogonal_init(proj, gain=1.0)
        _orthogonal_init(self.strat_proj, gain=1.0)

        self.register_buffer("_perm_idx_123", torch.tensor(V22_TOKEN_PERM_INDICES_123, dtype=torch.long), persistent=False)

    def forward(self, obs_norm_135: torch.Tensor) -> torch.Tensor:
        B = int(obs_norm_135.shape[0])
        base_123 = obs_norm_135[:, :V23_REJOIN_BASE_OBS_DIM]
        goal_12 = obs_norm_135[:, V23_REJOIN_BASE_OBS_DIM:V23_REJOIN_OBS_DIM]

        flat = base_123.index_select(-1, self._perm_idx_123)
        o0 = V22_T0_DIM
        o1 = o0 + V22_T1_DIM
        o2 = o1 + V22_T2_DIM
        o3 = o2 + self.t3_dim

        e0 = self.proj_t0(flat[:, :o0])
        e1 = self.proj_t1(flat[:, o0:o1])
        e2 = self.proj_t2(flat[:, o1:o2])
        e3 = self.proj_t3(flat[:, o2:o3])
        ewp = self.proj_wp(flat[:, o3:].view(B, V22_WP_COUNT, V22_WP_DIM))
        cls = self.strat_token.expand(B, 1, self.d_model)

        # 17-token Transformer over base 123-d state (exact 1:1 parity with V22MacroEncoder for Net2Wider!)
        tokens = torch.cat((cls, torch.stack((e0, e1, e2, e3), dim=1), ewp), dim=1)
        tokens = tokens + self.pos_embed[:, :17, :]
        for blk in self.blocks:
            tokens = blk(tokens)
        # Additive goal-token fusion: zero-init on Net2Wider => bit-exact step-0 parity, immediate step-1 grads!
        eg = self.proj_goal(goal_12) + self.pos_embed[0, 17, :].unsqueeze(0)
        strat_h = self.out_norm(tokens[:, 0, :]) + eg
        return self.strat_proj(strat_h)


class V23RejoinActorCritic(_BaseV22ActorCritic):
    """Lightweight `135-d` `8ms` 8-Head Goal-Conditioned Rejoin Actor-Critic (`lite` ~1.26M params)."""

    arch_name: str = "v23_rejoin_macro_transformer"

    def __init__(
        self,
        *,
        obs_dim: int = V23_REJOIN_OBS_DIM,
        num_heads: int = V23_REJOIN_NUM_HEADS,
        hidden: int = 256,
        num_blocks: int = 2,
        ffn_mult: int = 2,
        d_model: int = 64,
        n_heads: int = 4,
        tf_layers: int = 2,
        tf_ffn_mult: int = 2,
        strat_dim: int = 32,
        logit_clamp: float = 12.0,
        obs_norm_clip: float = 10.0,
        use_obs_norm: bool = True,
    ) -> None:
        super().__init__(
            obs_dim=obs_dim,
            num_heads=num_heads,
            logit_clamp=logit_clamp,
            obs_norm_clip=obs_norm_clip,
            use_obs_norm=use_obs_norm,
            head_mode="independent",
        )
        self.hidden = int(hidden)
        self.num_blocks = int(num_blocks)
        self.ffn_mult = int(ffn_mult)
        self.d_model = int(d_model)
        self.n_heads = int(n_heads)
        self.tf_layers = int(tf_layers)
        self.tf_ffn_mult = int(tf_ffn_mult)
        self.strat_dim = int(strat_dim)

        self.macro_encoder = V23RejoinMacroEncoder(
            obs_dim=self.obs_dim,
            d_model=self.d_model,
            n_heads=self.n_heads,
            tf_layers=self.tf_layers,
            tf_ffn_mult=self.tf_ffn_mult,
            strat_dim=self.strat_dim,
        )
        trunk_in = self.obs_dim + self.strat_dim  # 135 + 32 = 167
        self.actor_trunk = SimBaTrunk(trunk_in, hidden=self.hidden, num_blocks=self.num_blocks, ffn_mult=self.ffn_mult)
        self.actor_head = nn.Linear(self.hidden, self.num_heads)
        _orthogonal_init(self.actor_head, gain=0.01)

        self.critic_trunk = SimBaTrunk(trunk_in, hidden=self.hidden, num_blocks=self.num_blocks, ffn_mult=self.ffn_mult)
        self.critic_head = nn.Linear(self.hidden, 1)
        _orthogonal_init(self.critic_head, gain=1.0)

    def _critic_fp32(self, critic_in: torch.Tensor) -> torch.Tensor:
        with torch.amp.autocast(device_type=critic_in.device.type, enabled=False):
            c_in = critic_in.float()
            h_c = self.critic_trunk(c_in)
            return self.critic_head(h_c).squeeze(-1).float()

    def _forward_actor_features_and_value(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        dev_type = obs_norm.device.type
        amp_on = bool((use_bf16 or _is_autocast_active(dev_type)) and (dev_type == "cuda" or dev_type == "cpu"))
        with torch.amp.autocast(device_type=dev_type, dtype=torch.bfloat16, enabled=amp_on):
            strat = self.macro_encoder(obs_norm)
            fused = torch.cat((obs_norm, strat), dim=-1)
            h_a = self.actor_trunk(fused)
        val_f32 = self._critic_fp32(torch.cat((obs_norm.float(), strat.float()), dim=-1))
        return h_a, val_f32

    def _forward_actor_features_only(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
    ) -> torch.Tensor:
        dev_type = obs_norm.device.type
        amp_on = bool((use_bf16 or _is_autocast_active(dev_type)) and (dev_type == "cuda" or dev_type == "cpu"))
        with torch.amp.autocast(device_type=dev_type, dtype=torch.bfloat16, enabled=amp_on):
            strat = self.macro_encoder(obs_norm)
            fused = torch.cat((obs_norm, strat), dim=-1)
            return self.actor_trunk(fused)

    def _forward_value_only(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
    ) -> torch.Tensor:
        dev_type = obs_norm.device.type
        with torch.amp.autocast(device_type=dev_type, enabled=False):
            obs_f = obs_norm.float()
            strat_f = self.macro_encoder(obs_f).float()
            return self._critic_fp32(torch.cat((obs_f, strat_f), dim=-1))


def build_v23_rejoin_model(
    *,
    preset: str = "lite",
    obs_dim: int = V23_REJOIN_OBS_DIM,
    num_heads: int = V23_REJOIN_NUM_HEADS,
    hidden: int = 0,
    num_blocks: int = 0,
    ffn_mult: int = 0,
    d_model: int = 0,
    n_heads: int = 0,
    tf_layers: int = 0,
    tf_ffn_mult: int = 0,
    strat_dim: int = 0,
    logit_clamp: float = 12.0,
    use_obs_norm: bool = True,
) -> V23RejoinActorCritic:
    if preset not in V22_MODEL_PRESETS:
        raise ValueError(f"Unsupported preset={preset!r}; expected one of {tuple(V22_MODEL_PRESETS)}")
    cfg = dict(V22_MODEL_PRESETS[preset])
    return V23RejoinActorCritic(
        obs_dim=int(obs_dim),
        num_heads=int(num_heads),
        hidden=int(hidden) if int(hidden) > 0 else cfg["hidden"],
        num_blocks=int(num_blocks) if int(num_blocks) > 0 else cfg["num_blocks"],
        ffn_mult=int(ffn_mult) if int(ffn_mult) > 0 else cfg["ffn_mult"],
        d_model=int(d_model) if int(d_model) > 0 else cfg["d_model"],
        n_heads=int(n_heads) if int(n_heads) > 0 else cfg["n_heads"],
        tf_layers=int(tf_layers) if int(tf_layers) > 0 else cfg["tf_layers"],
        tf_ffn_mult=int(tf_ffn_mult) if int(tf_ffn_mult) > 0 else cfg["tf_ffn_mult"],
        strat_dim=int(strat_dim) if int(strat_dim) > 0 else cfg["strat_dim"],
        logit_clamp=float(logit_clamp),
        use_obs_norm=bool(use_obs_norm),
    )


def rejoin_model_config_dict(
    model: V23RejoinActorCritic,
    *,
    sboost_protect_nitro_ms: float = V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS,
    gauge_schema: str = V23_REJOIN_GAUGE_SCHEMA,
) -> dict[str, Any]:
    raw = getattr(model, "_orig_mod", model)
    return {
        "arch": raw.arch_name,
        "obs_dim": int(raw.obs_dim),
        "num_heads": int(raw.num_heads),
        "hidden": int(raw.hidden),
        "num_blocks": int(raw.num_blocks),
        "ffn_mult": int(raw.ffn_mult),
        "d_model": int(raw.d_model),
        "n_heads": int(raw.n_heads),
        "tf_layers": int(raw.tf_layers),
        "tf_ffn_mult": int(raw.tf_ffn_mult),
        "strat_dim": int(raw.strat_dim),
        "logit_clamp": float(raw.logit_clamp),
        "use_obs_norm": bool(raw.use_obs_norm),
        "action_repeat": 1,
        "enable_rdown_action": True,
        "obs_include_raw_steer": True,
        "sboost_protect_nitro_ms": float(sboost_protect_nitro_ms),
        "gauge_schema": str(gauge_schema),
    }


def save_v23_rejoin_checkpoint(
    path: str | Path,
    model: V23RejoinActorCritic,
    *,
    optimizer: torch.optim.Optimizer | None = None,
    metrics: dict[str, Any] | None = None,
    args_dict: dict[str, Any] | None = None,
    sboost_protect_nitro_ms: float = V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS,
    gauge_schema: str = V23_REJOIN_GAUGE_SCHEMA,
) -> Path:
    p = Path(path)
    assert_rejoin_scheme_a_clean(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    raw = getattr(model, "_orig_mod", model)
    ad = dict(args_dict or {})
    sb_prot = float(ad.get("sboost_protect_nitro_ms", sboost_protect_nitro_ms))
    g_schema = str(ad.get("gauge_schema", gauge_schema) or V23_REJOIN_GAUGE_SCHEMA)
    ad["sboost_protect_nitro_ms"] = sb_prot
    ad["gauge_schema"] = g_schema
    payload: dict[str, Any] = {
        "schema": V23_REJOIN_CKPT_SCHEMA,
        "gauge_schema": g_schema,
        "sboost_protect_nitro_ms": sb_prot,
        "scheme_a_strict": True,
        "arch": raw.arch_name,
        "model_config": rejoin_model_config_dict(raw, sboost_protect_nitro_ms=sb_prot, gauge_schema=g_schema),
        "model_state_dict": raw.state_dict(),
        "metrics": dict(metrics or {}),
        "args": ad,
    }
    if optimizer is not None:
        payload["optimizer_state_dict"] = optimizer.state_dict()
    tmp = p.with_suffix(p.suffix + ".tmp")
    torch.save(payload, tmp)
    os.replace(tmp, p)
    return p


def load_v23_rejoin_policy(
    ckpt_path: str | Path,
    *,
    device: str | torch.device = "cpu",
    checkpoint_data: Mapping[str, Any] | None = None,
) -> tuple[V23RejoinActorCritic, dict[str, Any]]:
    """Standard loader for `rejoin_v23_best.pt` (directly reusable by `gpu_v22_handoff_casher.py` Stage 2B)."""
    p = Path(ckpt_path)
    assert_rejoin_scheme_a_clean(p)
    dev = torch.device(device)
    ckpt = (
        dict(checkpoint_data)
        if checkpoint_data is not None
        else torch.load(p, map_location=dev, weights_only=False)
    )
    if not isinstance(ckpt, dict) or "model_state_dict" not in ckpt:
        raise ValueError(f"Invalid V23 rejoin checkpoint at {p}")
    mcfg = dict(ckpt.get("model_config") or {})
    cargs = dict(ckpt.get("args") or {})
    sb_prot = float(
        ckpt.get(
            "sboost_protect_nitro_ms",
            mcfg.get("sboost_protect_nitro_ms", cargs.get("sboost_protect_nitro_ms", V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS)),
        )
    )
    g_schema = str(ckpt.get("gauge_schema") or mcfg.get("gauge_schema") or cargs.get("gauge_schema") or "v1")
    model = build_v23_rejoin_model(
        obs_dim=int(mcfg.get("obs_dim", V23_REJOIN_OBS_DIM)),
        num_heads=int(mcfg.get("num_heads", V23_REJOIN_NUM_HEADS)),
        hidden=int(mcfg.get("hidden", 256)),
        num_blocks=int(mcfg.get("num_blocks", 2)),
        ffn_mult=int(mcfg.get("ffn_mult", 2)),
        d_model=int(mcfg.get("d_model", 64)),
        n_heads=int(mcfg.get("n_heads", 4)),
        tf_layers=int(mcfg.get("tf_layers", 2)),
        tf_ffn_mult=int(mcfg.get("tf_ffn_mult", 2)),
        strat_dim=int(mcfg.get("strat_dim", 32)),
        logit_clamp=float(mcfg.get("logit_clamp", 12.0)),
        use_obs_norm=bool(mcfg.get("use_obs_norm", True)),
    ).to(dev)
    model.load_state_dict(ckpt["model_state_dict"], strict=True)
    model.eval()
    return model, {
        "schema": str(ckpt.get("schema", "")),
        "gauge_schema": g_schema,
        "sboost_protect_nitro_ms": sb_prot,
        "arch": str(ckpt.get("arch", mcfg.get("arch", "rejoin"))),
        "model_config": mcfg,
        "metrics": dict(ckpt.get("metrics") or {}),
        "args": cargs,
    }


@torch.no_grad()
def init_rejoin_model_from_rejoin_ckpt(
    model: V23RejoinActorCritic | None,
    ckpt_path: str | Path,
    device: str | torch.device = "cpu",
) -> tuple[V23RejoinActorCritic, dict[str, Any]]:
    """Exact 135-d Rejoin warm-start for short-horizon v5 fine-tuning (loads weights + `obs_norm`, fresh optimizer!).

    Does NOT restore old optimizer step counts or LR schedules so a trained Rejoin v4 checkpoint
    (e.g. `rejoin_v23_v4_best.pt`) can be fine-tuned immediately under Rejoin v5 speed-retention rewards
    with a fresh short LR schedule and `--perturb-min-scale 1.0`.
    """
    p = Path(ckpt_path)
    assert_rejoin_scheme_a_clean(p)
    dev = torch.device(device)
    ckpt = torch.load(p, map_location=dev, weights_only=False)
    if not isinstance(ckpt, dict) or "model_state_dict" not in ckpt:
        raise ValueError(f"Invalid V23 rejoin checkpoint at {p}")
    mcfg = dict(ckpt.get("model_config") or {})
    sd = dict(ckpt["model_state_dict"])
    src_obs_dim = int(mcfg.get("obs_dim", V23_REJOIN_OBS_DIM))
    if src_obs_dim != V23_REJOIN_OBS_DIM:
        raise ValueError(
            f"Checkpoint {p} has obs_dim={src_obs_dim} != {V23_REJOIN_OBS_DIM}; "
            "use --init-from-rl for 122/123-d RL Net2Wider warm-start"
        )
    if model is None:
        model = build_v23_rejoin_model(
            obs_dim=src_obs_dim,
            num_heads=int(mcfg.get("num_heads", V23_REJOIN_NUM_HEADS)),
            hidden=int(mcfg.get("hidden", 256)),
            num_blocks=int(mcfg.get("num_blocks", 2)),
            ffn_mult=int(mcfg.get("ffn_mult", 2)),
            d_model=int(mcfg.get("d_model", 64)),
            n_heads=int(mcfg.get("n_heads", 4)),
            tf_layers=int(mcfg.get("tf_layers", 2)),
            tf_ffn_mult=int(mcfg.get("tf_ffn_mult", 2)),
            strat_dim=int(mcfg.get("strat_dim", 32)),
            logit_clamp=float(mcfg.get("logit_clamp", 12.0)),
            use_obs_norm=bool(mcfg.get("use_obs_norm", True)),
        ).to(dev)
    else:
        model = model.to(dev)

    raw = getattr(model, "_orig_mod", model)
    raw.load_state_dict(sd, strict=True)

    has_obs_norm = bool(raw.use_obs_norm and ("obs_norm.mean_f64" in sd))
    extra_on = ckpt.get("obs_norm")
    if raw.use_obs_norm and isinstance(extra_on, dict):
        if "mean_f64" in extra_on and "var_f64" in extra_on:
            raw.obs_norm.mean_f64.copy_(torch.as_tensor(extra_on["mean_f64"], dtype=torch.float64, device=dev))
            raw.obs_norm.var_f64.copy_(torch.as_tensor(extra_on["var_f64"], dtype=torch.float64, device=dev))
            if "count_f64" in extra_on:
                raw.obs_norm.count_f64.copy_(torch.as_tensor(extra_on["count_f64"], dtype=torch.float64, device=dev))
            has_obs_norm = True
    if raw.use_obs_norm and hasattr(raw.obs_norm, "_sync_f32"):
        raw.obs_norm._sync_f32()

    metrics_d = dict(ckpt.get("metrics") or {})
    info = {
        "src_ckpt": str(p),
        "src_schema": str(ckpt.get("schema", "")),
        "obs_dim": int(raw.obs_dim),
        "num_heads": int(raw.num_heads),
        "has_obs_norm": bool(has_obs_norm),
        "src_round": int(metrics_d.get("round", 0) or 0),
        "src_hit_rate": float(metrics_d.get("hit_rate", 0.0) or 0.0),
    }
    return model, info


@torch.no_grad()
def init_rejoin_model_from_rl_ckpt(
    rl_ckpt_path: str | Path,
    *,
    model: V23RejoinActorCritic | None = None,
    device: str | torch.device = "cpu",
    preset_fallback: str = "lite",
) -> tuple[V23RejoinActorCritic, dict[str, Any]]:
    """Net2Wider warm-start: map a 122/123-d 6/8-head V22/V23 RL checkpoint cleanly into 135-d `V23RejoinActorCritic`.

    Guarantees exact step-0 behavioral preservation for the first `src_obs_dim` features and first
    `src_num_heads` actions:
      - `obs_norm`: copies `[:src_obs_dim]` stats; leaves `src_obs_dim..134` at `(mean=0, var=1, inv_std=1)`.
      - `macro_encoder`: copies `proj_t0..proj_t3` (zero-padding col 5 if 122->123), `proj_wp`,
        `strat_token`, `pos_embed[:, :17, :]`, `blocks`, `out_norm`, `strat_proj`; zeros `proj_goal` & `pos_embed[:, 17, :]`.
      - `actor_trunk` & `critic_trunk`: copies `in_proj[:, :src_obs_dim]` and `in_proj[:, 135:135+strat_dim]`,
        strictly zeros the 12 new `T_goal` columns (`[:, src_obs_dim:135]`), copies all residual `blocks` & `out_norm`.
      - `actor_head`: copies `[:min(src_num_heads, 8)]` from `actor_head` (or `actor_ar_head.base_head`);
        any newly added `RDown_L/R` heads (`6, 7`) initialize with `weight=0, bias=-4.0` (quiet at step 0).
    """
    p = Path(rl_ckpt_path)
    assert_rejoin_scheme_a_clean(p)
    dev = torch.device(device)
    ckpt = torch.load(p, map_location=dev, weights_only=False)
    if not isinstance(ckpt, dict) or "model_state_dict" not in ckpt:
        raise ValueError(f"Invalid RL checkpoint for --init-from-rl: {p}")
    sd = ckpt["model_state_dict"]
    mcfg = dict(ckpt.get("model_config") or {})

    src_obs_dim = int(mcfg.get("obs_dim", 0) or 0)
    if src_obs_dim <= 0 and isinstance(sd.get("obs_norm.mean_f64"), torch.Tensor):
        src_obs_dim = int(sd["obs_norm.mean_f64"].shape[0])
    if src_obs_dim <= 0:
        src_obs_dim = 123

    src_head_mode = str(mcfg.get("head_mode") or ("ar6" if "actor_ar_head.base_head.weight" in sd else "independent"))
    src_actor_w_key = "actor_head.weight" if "actor_head.weight" in sd else "actor_ar_head.base_head.weight"
    src_actor_b_key = "actor_head.bias" if "actor_head.bias" in sd else "actor_ar_head.base_head.bias"
    src_num_heads = int(mcfg.get("num_heads", 0) or (sd[src_actor_w_key].shape[0] if src_actor_w_key in sd else 6))

    if model is None:
        model = build_v23_rejoin_model(
            preset=str(preset_fallback),
            hidden=int(mcfg.get("hidden", 0) or 0),
            num_blocks=int(mcfg.get("num_blocks", 0) or 0),
            ffn_mult=int(mcfg.get("ffn_mult", 0) or 0),
            d_model=int(mcfg.get("d_model", 0) or 0),
            n_heads=int(mcfg.get("n_heads", 0) or 0),
            tf_layers=int(mcfg.get("tf_layers", 0) or 0),
            tf_ffn_mult=int(mcfg.get("tf_ffn_mult", 0) or 0),
            strat_dim=int(mcfg.get("strat_dim", 0) or 0),
            logit_clamp=float(mcfg.get("logit_clamp", 12.0)),
            use_obs_norm=bool(mcfg.get("use_obs_norm", True)),
        ).to(dev)
    else:
        model = model.to(dev)

    raw = getattr(model, "_orig_mod", model)
    copied_keys: list[str] = []

    # 1. RunningObsNorm (copy [:src_obs_dim], keep new dims neutral mean=0 / var=1 / inv_std=1)
    n_obs_copy = min(src_obs_dim, V23_REJOIN_BASE_OBS_DIM)
    if raw.use_obs_norm and "obs_norm.mean_f64" in sd:
        raw.obs_norm.mean_f64.zero_()
        raw.obs_norm.var_f64.fill_(1.0)
        raw.obs_norm.mean_f64[:n_obs_copy].copy_(sd["obs_norm.mean_f64"][:n_obs_copy].to(dev))
        raw.obs_norm.var_f64[:n_obs_copy].copy_(sd["obs_norm.var_f64"][:n_obs_copy].to(dev))
        if "obs_norm.count_f64" in sd:
            raw.obs_norm.count_f64.copy_(sd["obs_norm.count_f64"].to(dev))
        raw.obs_norm._sync_f32()
        copied_keys.append("obs_norm")

    # 2. Macro Encoder (exact copy for base 17 tokens; zero-init proj_goal & pos_embed[:, 17, :])
    dst_sd = raw.state_dict()
    for k, dst_t in dst_sd.items():
        if k.startswith("macro_encoder."):
            if k in ("macro_encoder.proj_goal.weight", "macro_encoder.proj_goal.bias"):
                dst_t.zero_()
                continue
            if k == "macro_encoder.pos_embed" and k in sd:
                src_pe = sd[k].to(dev)
                n_tok = min(int(src_pe.shape[1]), 17)
                dst_t.zero_()
                dst_t[:, :n_tok, :].copy_(src_pe[:, :n_tok, :])
                copied_keys.append(k)
                continue
            if k == "macro_encoder.proj_t3.weight" and k in sd:
                src_w = sd[k].to(dev)
                dst_t.zero_()
                c_in = min(int(src_w.shape[1]), int(dst_t.shape[1]))
                if int(src_w.shape[0]) == int(dst_t.shape[0]):
                    dst_t[:, :c_in].copy_(src_w[:, :c_in])
                    copied_keys.append(k)
                continue
            if k in sd and tuple(sd[k].shape) == tuple(dst_t.shape):
                dst_t.copy_(sd[k].to(dev))
                copied_keys.append(k)

    # 3. Actor & Critic SimBa trunks (Net2Wider in_proj: zero the 12 new T_goal columns!)
    # Note exact concat order difference:
    #   - Source `MacroTransformerSimBaActorCritic`: `cat((strat [strat_dim], obs_norm [src_obs_dim]))`
    #   - Target `V23RejoinActorCritic`:             `cat((obs_norm [135], strat [strat_dim]))`
    src_strat_dim = int(mcfg.get("strat_dim", raw.strat_dim) or raw.strat_dim)
    for prefix in ("actor_trunk", "critic_trunk"):
        w_key = f"{prefix}.in_proj.weight"
        b_key = f"{prefix}.in_proj.bias"
        if w_key in sd and w_key in dst_sd:
            src_w = sd[w_key].to(dev)
            dst_w = dst_sd[w_key]
            if int(src_w.shape[0]) == int(dst_w.shape[0]):
                dst_w.zero_()
                s_copy = min(src_strat_dim, int(raw.strat_dim), int(src_w.shape[1]))
                if s_copy > 0:
                    dst_w[:, V23_REJOIN_OBS_DIM : V23_REJOIN_OBS_DIM + s_copy].copy_(src_w[:, :s_copy])
                obs_avail = max(0, int(src_w.shape[1]) - src_strat_dim)
                o_copy = min(n_obs_copy, obs_avail)
                if o_copy > 0:
                    dst_w[:, :o_copy].copy_(src_w[:, src_strat_dim : src_strat_dim + o_copy])
                copied_keys.append(w_key)
        if b_key in sd and b_key in dst_sd and tuple(sd[b_key].shape) == tuple(dst_sd[b_key].shape):
            dst_sd[b_key].copy_(sd[b_key].to(dev))
            copied_keys.append(b_key)
        for k, dst_t in dst_sd.items():
            if k.startswith(f"{prefix}.") and k not in (w_key, b_key):
                if k in sd and tuple(sd[k].shape) == tuple(dst_t.shape):
                    dst_t.copy_(sd[k].to(dev))
                    copied_keys.append(k)

    # 4. Actor & Critic heads
    if src_actor_w_key in sd and "actor_head.weight" in dst_sd:
        src_aw = sd[src_actor_w_key].to(dev)
        dst_aw = dst_sd["actor_head.weight"]
        if int(src_aw.shape[1]) == int(dst_aw.shape[1]):
            n_h = min(int(src_aw.shape[0]), int(dst_aw.shape[0]))
            dst_aw.zero_()
            dst_aw[:n_h].copy_(src_aw[:n_h])
            copied_keys.append("actor_head.weight")
    if src_actor_b_key in sd and "actor_head.bias" in dst_sd:
        src_ab = sd[src_actor_b_key].to(dev)
        dst_ab = dst_sd["actor_head.bias"]
        n_h = min(int(src_ab.shape[0]), int(dst_ab.shape[0]))
        dst_ab.fill_(-4.0)  # any extra newly added RDown heads start quiet
        dst_ab[:n_h].copy_(src_ab[:n_h])
        copied_keys.append("actor_head.bias")

    for ck in ("critic_head.weight", "critic_head.bias"):
        if ck in sd and ck in dst_sd and tuple(sd[ck].shape) == tuple(dst_sd[ck].shape):
            dst_sd[ck].copy_(sd[ck].to(dev))
            copied_keys.append(ck)

    return raw, {
        "src_ckpt": str(p),
        "src_obs_dim": src_obs_dim,
        "src_num_heads": src_num_heads,
        "src_head_mode": src_head_mode,
        "copied_tensors": len(copied_keys),
    }


# ---------------------------------------------------------------------------
# Reference Manifold Table & Snapshot Bank (Self-Produced PB Only)
# ---------------------------------------------------------------------------
def compute_single_tube_drift_gauge(
    committed: torch.Tensor,
    pending: torch.Tensor,
    *,
    drift_max_gauge: float = 3740.0,
) -> torch.Tensor:
    """Exact single-tube drift gauge in `[0, drift_max_gauge]` matching `kart_megakernel.cu:2858`.

    `n_pack[2]` (`n2_pending`) is unclamped during long drifts and can exceed 10,000; on commit,
    `kart_megakernel.cu` clamps `committed + pending` to `drift_max_gauge` (`3740.0` for k1636).
    Shared by BOTH `train_rejoin_policy.py` and `gpu_v22_handoff_casher.py` (`gauge_schema="v2"`).
    """
    cap = max(1.0, float(drift_max_gauge))
    return (committed.float() + pending.float()).clamp(0.0, cap)


def extract_rejoin_env_state_batch(vec_env: Any, n: int) -> dict[str, torch.Tensor]:
    """Read live 6-DoF + exact boost-economy tensors from `vec_env` for envs `0..n-1` (zero D2H sync).

    Shared single source of truth for BOTH trainer (`train_rejoin_policy.py`) and casher
    (`gpu_v22_handoff_casher.py`), guaranteeing 0-drift parity on `gauge`, `nitro_slots`, `boost_ms`.
    """
    ld = vec_env.live_device
    s = ld.s
    n_pack = ld.n_pack
    pos = s["pos"][:n].float()
    if isinstance(getattr(vec_env, "pos_lo", None), torch.Tensor):
        pos = pos + vec_env.pos_lo[:n].float()
    fwd = s["forward"][:n].float()
    right = s["right"][:n].float()
    yaw = yaw_from_forward_xz(fwd)
    ang = s["ang"][:n].float()
    omega_y = ang[:, 1]

    fwd_spd = n_pack[52, :n].float()
    lat_spd = n_pack[53, :n].float()
    spd_kmh = n_pack[57, :n].float()
    slip = torch.atan2(lat_spd.double(), (fwd_spd.abs() + 1e-4).double()).float().clamp(-1.5, 1.5)

    gcap = max(1.0, float(getattr(vec_env, "drift_max_gauge", 3740.0) or 3740.0))
    gauge = compute_single_tube_drift_gauge(n_pack[3, :n], n_pack[2, :n], drift_max_gauge=gcap)
    nitro = vec_env.nitro[:n].float() if isinstance(getattr(vec_env, "nitro", None), torch.Tensor) else torch.zeros_like(yaw)
    ps_i = n_pack[35, :n].to(dtype=torch.int32)
    state_rem = n_pack[36, :n].float()
    boost_ms = torch.where((ps_i >= 1) & (ps_i <= 11), state_rem.clamp(min=0.0), torch.zeros_like(state_rem))
    prog = vec_env.route_dist[:n].float()
    return {
        "pos": pos,
        "forward": fwd,
        "right": right,
        "yaw": yaw,
        "fwd_spd": fwd_spd,
        "lat_spd": lat_spd,
        "spd_kmh": spd_kmh,
        "omega_y": omega_y,
        "slip": slip,
        "gauge": gauge,
        "gauge_cap": gcap,
        "nitro_slots": nitro,
        "boost_ms": boost_ms,
        "prog": prog,
    }


_extract_env_state_batch = extract_rejoin_env_state_batch


def build_rejoin_obs_135_from_state(
    obs_123: torch.Tensor,
    state_batch: dict[str, torch.Tensor],
    goal_ref: dict[str, torch.Tensor],
    tau_rem: torch.Tensor,
) -> torch.Tensor:
    """Shared 135-d observation builder (`obs_123 + T_goal_12`) used identically by trainer & casher."""
    gcap = float(state_batch.get("gauge_cap", 3740.0))
    goal_12 = compute_rejoin_goal_token_12d(
        pos=state_batch["pos"],
        pos_star=goal_ref["pos"],
        yaw=state_batch["yaw"],
        yaw_star=goal_ref["yaw"],
        forward=state_batch["forward"],
        right=state_batch["right"],
        fwd_spd=state_batch["fwd_spd"],
        fwd_spd_star=goal_ref["fwd_spd"],
        lat_spd=state_batch["lat_spd"],
        lat_spd_star=goal_ref["lat_spd"],
        omega_y=state_batch["omega_y"],
        omega_y_star=goal_ref["omega_y"],
        slip=state_batch["slip"],
        slip_star=goal_ref["slip"],
        gauge=state_batch["gauge"],
        gauge_star=goal_ref["gauge"],
        nitro_slots=state_batch["nitro_slots"],
        nitro_slots_star=goal_ref["nitro_slots"],
        tau_rem=tau_rem,
        gauge_scale=gcap,
    )
    return concat_rejoin_obs_135(obs_123, goal_12)


def lookup_receding_target_ticks(
    ref_table: "RefManifoldTable",
    prog: torch.Tensor,
    lookahead_ticks: int | torch.Tensor,
    *,
    pos: torch.Tensor | None = None,
    min_lookahead_ticks: int | torch.Tensor | None = None,
    lat_lo_m: float = 0.5,
    lat_hi_m: float = 2.5,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Find nearest reference tick ``idx_near`` for ``prog`` and receding target ``min(T_ref-1, idx_near + eff_la)``.

    Backward compatible with 3-arg calls ``(ref_table, prog, lookahead_ticks)`` from Casher.
    When ``pos`` and ``min_lookahead_ticks`` are supplied (Rejoin v4 adaptive lookahead annealing),
    linearly anneals the lookahead between ``min_lookahead_ticks`` (for ``|e_lat| <= lat_lo_m``,
    default ``0.5m`` -> ``12t`` ~9m hugging apex tangent) and ``lookahead_ticks`` (for
    ``|e_lat| >= lat_hi_m``, default ``2.5m`` -> ``60t`` smooth capture), eliminating 45m chord-cutting.
    """
    t_ref = int(ref_table.num_ticks)
    q = prog.to(device=ref_table.device, dtype=torch.float32)
    idx_hi = torch.searchsorted(ref_table.prog, q).clamp(0, t_ref - 1)
    idx_lo = (idx_hi - 1).clamp(min=0)
    err_hi = (ref_table.prog[idx_hi] - q).abs()
    err_lo = (q - ref_table.prog[idx_lo]).abs()
    idx_near = torch.where(err_lo < err_hi, idx_lo, idx_hi)
    if pos is not None and min_lookahead_ticks is not None:
        if isinstance(lookahead_ticks, torch.Tensor):
            la_max = lookahead_ticks.to(device=ref_table.device, dtype=torch.float32)
        else:
            la_max = torch.full_like(q, float(lookahead_ticks))
        if isinstance(min_lookahead_ticks, torch.Tensor):
            la_min = min_lookahead_ticks.to(device=ref_table.device, dtype=torch.float32)
        else:
            la_min = torch.full_like(q, float(min_lookahead_ticks))
        la_min = torch.minimum(la_min, la_max)
        _, e_lat, _ = compute_perpendicular_manifold_error(
            pos.to(device=ref_table.device, dtype=torch.float32),
            ref_table.pos[idx_near],
            ref_table.right[idx_near],
        )
        span = max(1e-6, float(lat_hi_m) - float(lat_lo_m))
        alpha = ((e_lat - float(lat_lo_m)) / span).clamp(0.0, 1.0)
        eff_la = torch.round(la_min + alpha * (la_max - la_min)).to(dtype=torch.long)
    elif isinstance(lookahead_ticks, torch.Tensor):
        eff_la = lookahead_ticks.to(device=ref_table.device, dtype=torch.long)
    else:
        eff_la = int(lookahead_ticks)
    t_goal = (idx_near + eff_la).clamp(0, t_ref - 1)
    return idx_near, t_goal


@dataclass
class RefManifoldTable:
    """Device-resident per-tick reference state table built from a STRICT Scheme A self-produced PB."""

    pos: torch.Tensor          # (T, 3) float32
    forward: torch.Tensor      # (T, 3) float32
    right: torch.Tensor        # (T, 3) float32
    yaw: torch.Tensor          # (T,) float32
    fwd_spd: torch.Tensor      # (T,) float32
    lat_spd: torch.Tensor      # (T,) float32
    spd_kmh: torch.Tensor      # (T,) float32
    omega_y: torch.Tensor      # (T,) float32
    slip: torch.Tensor         # (T,) float32
    gauge: torch.Tensor        # (T,) float32
    nitro_slots: torch.Tensor  # (T,) float32
    prog: torch.Tensor         # (T,) float32 (monotone non-decreasing copy used for searchsorted)
    elapsed_s: torch.Tensor    # (T,) float32

    @property
    def num_ticks(self) -> int:
        return int(self.prog.shape[0])

    @property
    def device(self) -> torch.device:
        return self.prog.device

    def to(self, device: str | torch.device) -> "RefManifoldTable":
        dev = torch.device(device)
        return RefManifoldTable(
            pos=self.pos.to(dev),
            forward=self.forward.to(dev),
            right=self.right.to(dev),
            yaw=self.yaw.to(dev),
            fwd_spd=self.fwd_spd.to(dev),
            lat_spd=self.lat_spd.to(dev),
            spd_kmh=self.spd_kmh.to(dev),
            omega_y=self.omega_y.to(dev),
            slip=self.slip.to(dev),
            gauge=self.gauge.to(dev),
            nitro_slots=self.nitro_slots.to(dev),
            prog=self.prog.to(dev),
            elapsed_s=self.elapsed_s.to(dev),
        )

    def lookup_by_tick(self, tick_idx: torch.Tensor) -> dict[str, torch.Tensor]:
        idx = tick_idx.to(device=self.device, dtype=torch.long).clamp(0, self.num_ticks - 1)
        return {
            "pos": self.pos[idx],
            "forward": self.forward[idx],
            "right": self.right[idx],
            "yaw": self.yaw[idx],
            "fwd_spd": self.fwd_spd[idx],
            "lat_spd": self.lat_spd[idx],
            "spd_kmh": self.spd_kmh[idx],
            "omega_y": self.omega_y[idx],
            "slip": self.slip[idx],
            "gauge": self.gauge[idx],
            "nitro_slots": self.nitro_slots[idx],
            "prog": self.prog[idx],
            "elapsed_s": self.elapsed_s[idx],
            "tick_idx": idx,
        }

    def lookup_by_prog(self, prog_q: torch.Tensor) -> dict[str, torch.Tensor]:
        q = prog_q.to(device=self.device, dtype=torch.float32)
        idx_hi = torch.searchsorted(self.prog, q).clamp(0, self.num_ticks - 1)
        idx_lo = (idx_hi - 1).clamp(min=0)
        err_hi = (self.prog[idx_hi] - q).abs()
        err_lo = (q - self.prog[idx_lo]).abs()
        idx_near = torch.where(err_lo < err_hi, idx_lo, idx_hi)
        return self.lookup_by_tick(idx_near)


def _merge_snapshot_list(snaps: list[dict[str, Any]]) -> dict[str, Any]:
    """Concatenate a list of single-env `capture_go_explore_snapshot` dicts into one batched bank."""
    if not snaps:
        raise ValueError("Cannot merge empty snapshot list")

    def _cat_recursive(objs: list[Any]) -> Any:
        first = objs[0]
        if isinstance(first, torch.Tensor):
            return torch.cat(objs, dim=0)
        if isinstance(first, dict):
            return {k: _cat_recursive([o[k] for o in objs]) for k in first}
        return first

    # Handle `env_snap` where `n_pack`/`f_pack` are `(90, K)` / `(34, K)` (dim=1),
    # `overflow`/`rl_global`/`layout_sig` are global non-batched state, and `size` is total row count.
    merged: dict[str, Any] = {}
    for k, v0 in snaps[0].items():
        if k == "size" and isinstance(v0, int):
            merged["size"] = sum(int(s["size"]) for s in snaps)
        elif k == "env_snap" and isinstance(v0, dict):
            es: dict[str, Any] = {}
            for ek, ev0 in v0.items():
                if ek == "size" and isinstance(ev0, int):
                    es["size"] = sum(int(s["env_snap"]["size"]) for s in snaps)
                elif ek in ("overflow", "rl_global", "layout_sig"):
                    es[ek] = ev0
                elif ek in ("n_pack", "f_pack") and isinstance(ev0, torch.Tensor) and ev0.ndim == 2:
                    es[ek] = torch.cat([s["env_snap"][ek] for s in snaps], dim=1)
                elif ek == "s" and isinstance(ev0, dict):
                    es["s"] = {sk: torch.cat([s["env_snap"]["s"][sk] for s in snaps], dim=0) for sk in ev0}
                elif isinstance(ev0, torch.Tensor):
                    es[ek] = torch.cat([s["env_snap"][ek] for s in snaps], dim=0)
                else:
                    es[ek] = ev0
            merged["env_snap"] = es
        else:
            merged[k] = _cat_recursive([s[k] for s in snaps])
    return merged


def build_ref_manifold_and_snapshot_bank(
    prof_adapter: Any,
    ref_pb_json: str | Path,
    *,
    num_bank_snapshots: int = 512,
    min_start_tick: int = 60,
    min_tail_margin_ticks: int = 240,
) -> tuple[RefManifoldTable, dict[str, Any], torch.Tensor]:
    """Replay our own STRICT Scheme A 8ms PB JSON on `prof_adapter` (`B=1`, `ar=1`) to build
    `(RefManifoldTable, merged_snap_bank, snap_ticks)`.
    """
    from gpu_vec_env import edges_to_want_keys  # noqa: PLC0415

    p = Path(ref_pb_json)
    assert_rejoin_scheme_a_clean(p)
    doc = json.loads(p.read_text(encoding="utf-8").lstrip("\ufeff"))
    assert_rejoin_scheme_a_clean(
        doc.get("source", ""),
        json.dumps(doc.get("meta", {}), ensure_ascii=False),
        json.dumps(doc.get("race", {}), ensure_ascii=False),
    )
    ticks = doc.get("ticks")
    if not isinstance(ticks, list) or len(ticks) < 10:
        raise ValueError(f"Invalid reference PB JSON {p}: missing ticks[]")
    wk_np = np.ascontiguousarray(edges_to_want_keys(ticks, strict=True), dtype=np.int32)
    T = int(wk_np.shape[0])

    vec_env = prof_adapter.vec_env
    dev = torch.device(prof_adapter.device)
    prof_adapter.reset(force_official=True)

    lo_t = min(max(0, int(min_start_tick)), max(0, T - 2))
    hi_t = max(lo_t + 1, T - max(1, int(min_tail_margin_ticks)))
    n_snaps = min(max(1, int(num_bank_snapshots)), hi_t - lo_t)
    capture_ticks = set(int(x) for x in np.linspace(lo_t, hi_t - 1, num=n_snaps, dtype=np.int64).tolist())

    wk_gpu = torch.as_tensor(wk_np, device=dev, dtype=torch.int32)
    step_buf = torch.empty((1, 7), device=dev, dtype=torch.int32)

    fields = ("pos", "forward", "right", "yaw", "fwd_spd", "lat_spd", "spd_kmh", "omega_y", "slip", "gauge", "nitro_slots", "prog")
    hist: dict[str, list[torch.Tensor]] = {k: [] for k in fields}
    elapsed_list: list[float] = []
    snaps: list[dict[str, Any]] = []
    snap_tick_list: list[int] = []

    for t in range(T):
        step_buf[0].copy_(wk_gpu[t])
        vec_env.step_want_keys(step_buf, copy=False, solver_fast=True)
        # Keep adapter held/prev state synchronized for exact 0-drift snapshot capture
        prof_adapter.held_3[0, 0] = 1 if int(wk_np[t, 2]) in (1, 2) else 0
        prof_adapter.held_3[0, 1] = 1 if int(wk_np[t, 3]) in (1, 2) else 0
        prof_adapter.held_3[0, 2] = 1 if int(wk_np[t, 4]) in (1, 2) else 0
        prof_adapter.held_up[0] = 1 if int(wk_np[t, 0]) in (1, 2) else 0
        prof_adapter.prev_route_dist[0].copy_(vec_env.route_dist[0])
        prof_adapter.decision_steps[0] = t + 1

        st = _extract_env_state_batch(vec_env, 1)
        for k in fields:
            hist[k].append(st[k][0].detach().clone())
        elapsed_list.append(float((t + 1) * V23_REJOIN_TICK_S))

        if t in capture_ticks and int(vec_env.ended[0].item()) == 0:
            snaps.append(prof_adapter.capture_go_explore_snapshot(env_indices=[0]))
            snap_tick_list.append(t)

        if int(vec_env.ended[0].item()) != 0:
            break

    if not snaps:
        raise RuntimeError(f"Failed to capture any non-terminal exit snapshots from {p}")

    prog_t = torch.stack(hist["prog"], dim=0)
    # Enforce monotone non-decreasing prog copy for safe torch.searchsorted
    prog_mono = torch.cummax(prog_t, dim=0).values

    table = RefManifoldTable(
        pos=torch.stack(hist["pos"], dim=0),
        forward=torch.stack(hist["forward"], dim=0),
        right=torch.stack(hist["right"], dim=0),
        yaw=torch.stack(hist["yaw"], dim=0),
        fwd_spd=torch.stack(hist["fwd_spd"], dim=0),
        lat_spd=torch.stack(hist["lat_spd"], dim=0),
        spd_kmh=torch.stack(hist["spd_kmh"], dim=0),
        omega_y=torch.stack(hist["omega_y"], dim=0),
        slip=torch.stack(hist["slip"], dim=0),
        gauge=torch.stack(hist["gauge"], dim=0),
        nitro_slots=torch.stack(hist["nitro_slots"], dim=0),
        prog=prog_mono,
        elapsed_s=torch.tensor(elapsed_list, device=dev, dtype=torch.float32),
    )
    merged_bank = _merge_snapshot_list(snaps)
    snap_ticks_t = torch.tensor(snap_tick_list, device=dev, dtype=torch.long)
    return table, merged_bank, snap_ticks_t


# ---------------------------------------------------------------------------
# In-VRAM Self-Supervised Physical State Perturbation
# ---------------------------------------------------------------------------
@torch.no_grad()
def apply_rejoin_state_perturbation(
    adapter: Any,
    *,
    max_lat_m: float = 3.5,
    max_yaw_deg: float = 18.0,
    spd_plus_kmh: float = 25.0,
    spd_minus_kmh: float = 15.0,
    max_slip_rad: float = 0.35,
    max_gauge_delta: float = 1200.0,
    clean_frac: float = 0.05,
    generator: torch.Generator | None = None,
) -> None:
    """Inject in-VRAM 6-DoF + gauge perturbations directly into `adapter.vec_env` and refresh `123-d` obs.

    Perturbation ranges (V23 Execution Spec Module 3):
      - Lateral displacement along vehicle `right`: ``[-3.5, +3.5] m``
      - Heading yaw rotation: ``[-18, +18] deg``
      - Speed delta: ``[-15, +25] km/h``
      - Residual slip angle: ``[-0.35, +0.35] rad``
      - Drift gauge delta: ``[-1200, +1200]``
      - Keeps `clean_frac` (default 5%) slots unperturbed for calibration stability.
    """
    vec_env = adapter.vec_env
    B = int(adapter.envs)
    dev = adapter.device
    ld = vec_env.live_device
    s = ld.s
    n_pack = ld.n_pack

    def _rand(shape: tuple[int, ...]) -> torch.Tensor:
        return torch.rand(shape, device=dev, dtype=torch.float32, generator=generator)

    # Mask: 1.0 = perturbed, 0.0 = clean identity anchor
    active = (_rand((B,)) >= float(clean_frac)).to(torch.float32)

    lat_shift = (_rand((B,)) * 2.0 - 1.0) * float(max_lat_m) * active
    d_yaw = (_rand((B,)) * 2.0 - 1.0) * (float(max_yaw_deg) * math.pi / 180.0) * active
    d_spd_kmh = (_rand((B,)) * (float(spd_plus_kmh) + float(spd_minus_kmh)) - float(spd_minus_kmh)) * active
    d_slip = (_rand((B,)) * 2.0 - 1.0) * float(max_slip_rad) * active
    d_gauge = (_rand((B,)) * 2.0 - 1.0) * float(max_gauge_delta) * active

    # 1. Lateral position shift along horizontal right axis
    right_cur = s["right"][:B].float()
    rh = torch.hypot(right_cur[:, 0], right_cur[:, 2]).clamp(min=1e-6)
    rx = right_cur[:, 0] / rh
    rz = right_cur[:, 2] / rh
    s["pos"][:B, 0].add_(rx * lat_shift)
    s["pos"][:B, 2].add_(rz * lat_shift)
    if isinstance(getattr(vec_env, "pos_lo", None), torch.Tensor):
        vec_env.pos_lo[:B].zero_()

    # 2. Rotate horizontal forward & right basis vectors by d_yaw around world +Y
    cos_y = torch.cos(d_yaw)
    sin_y = torch.sin(d_yaw)

    def _rot_y(vec3: torch.Tensor) -> torch.Tensor:
        vx = vec3[:, 0]
        vy = vec3[:, 1]
        vz = vec3[:, 2]
        nx = vx * cos_y + vz * sin_y
        nz = -vx * sin_y + vz * cos_y
        return torch.stack((nx, vy, nz), dim=-1)

    new_fwd = _rot_y(s["forward"][:B].float())
    new_fwd_n = new_fwd / torch.linalg.vector_norm(new_fwd, dim=-1, keepdim=True).clamp(min=1e-6)
    new_right = _rot_y(right_cur)
    new_right_n = new_right / torch.linalg.vector_norm(new_right, dim=-1, keepdim=True).clamp(min=1e-6)
    s["forward"][:B].copy_(new_fwd_n)
    s["right"][:B].copy_(new_right_n)

    # 3. Rotate & scale world velocity + apply residual slip angle, updating n_pack[52, 53, 57]
    cur_fwd = n_pack[52, :B].float()
    cur_lat = n_pack[53, :B].float()
    cur_spd_ms = torch.hypot(cur_fwd, cur_lat).clamp(min=5.0)
    cur_slip = torch.atan2(cur_lat, cur_fwd.abs() + 1e-4)
    new_spd_ms = (cur_spd_ms + d_spd_kmh / 3.6).clamp(min=10.0, max=110.0)
    new_slip = (cur_slip + d_slip).clamp(-1.2, 1.2)
    new_fwd_spd = new_spd_ms * torch.cos(new_slip)
    new_lat_spd = new_spd_ms * torch.sin(new_slip)

    s["vel"][:B, 0].copy_(new_fwd_n[:, 0] * new_fwd_spd + new_right_n[:, 0] * new_lat_spd)
    s["vel"][:B, 2].copy_(new_fwd_n[:, 2] * new_fwd_spd + new_right_n[:, 2] * new_lat_spd)
    if isinstance(getattr(vec_env, "vel_lo", None), torch.Tensor):
        vec_env.vel_lo[:B].zero_()
    n_pack[52, :B].copy_(new_fwd_spd)
    n_pack[53, :B].copy_(new_lat_spd)
    n_pack[57, :B].copy_(new_spd_ms * 3.6)

    # 4. Perturb committed drift gauge within [0, drift_max_gauge]
    max_g = float(getattr(vec_env, "drift_max_gauge", 3740.0) or 3740.0)
    n_pack[3, :B].copy_((n_pack[3, :B].float() + d_gauge).clamp(0.0, max_g))

    # 5. Refresh adapter's 123-d obs buffer in-place so step 0 sees the exact perturbed state
    adapter.prev_slip.copy_(new_slip)
    adapter.prev_route_dist.copy_(vec_env.route_dist[:B])
    adapter.assembler.compute(
        held_3=adapter.held_3,
        prev_act_6=adapter.prev_act_6,
        airborne_ticks=adapter.airborne_ticks,
        prev_slip=adapter.prev_slip,
        out=adapter._asm_obs_buf,
    )
    if adapter.obs_include_raw_steer:
        adapter.obs_buf[:, :122].copy_(adapter._asm_obs_buf)
        adapter.obs_buf[:, 122].copy_(adapter.raw_steer_sign)
    adapter.final_obs_buf.copy_(adapter.obs_buf)


# ---------------------------------------------------------------------------
# Short-Horizon (H=188 ticks = 1.504s) On-Policy PPO Training Loop
# ---------------------------------------------------------------------------
def train_rejoin_policy(
    *,
    ref_pb_json: str | Path,
    out_dir: str | Path,
    track: str = "village_R01",
    kart: int = 1636,
    laps: int = 2,
    backend: str = "cuda_native",
    device_str: str = "auto",
    envs: int = 1024,
    horizon_ticks: int = V23_REJOIN_HORIZON_TICKS,
    rounds: int = 3000,
    ppo_epochs: int = 3,
    minibatch_size: int = 16384,
    lr: float = 3e-4,
    lr_end_factor: float = 0.15,
    gamma: float = 0.995,
    gae_lambda: float = 0.95,
    clip_eps: float = 0.2,
    vf_coef: float = 0.5,
    ent_coef: float = 0.01,
    rdown_ent_scale: float = 0.25,
    max_grad_norm: float = 0.5,
    adv_std_floor: float = 0.05,
    sboost_protect_nitro_ms: float = V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS,
    goal_min_ticks: int = 60,
    goal_max_ticks: int = 140,
    receding_frac: float = 1.0,
    receding_lookahead_ticks: int = 60,
    receding_lookahead_lo: int | None = None,
    receding_lookahead_hi: int | None = None,
    receding_lookahead_min_ticks: int = 12,
    perturb_curriculum_frac: float = 0.35,
    perturb_min_scale: float = 0.20,
    lookahead_min_m: float = 0.0,
    lookahead_max_m: float = 0.0,
    max_lat_m: float = 2.0,
    max_yaw_deg: float = 10.0,
    spd_plus_kmh: float = 15.0,
    spd_minus_kmh: float = 15.0,
    max_slip_rad: float = 0.20,
    max_gauge_delta: float = 1000.0,
    num_bank_snapshots: int = 512,
    preset: str = "lite",
    init_from_rejoin: str | Path = "",
    init_from_rl: str | Path = "",
    bf16: bool = True,
    compile_model: bool = False,
    seed: int = 2301,
    log_every: int = 10,
    save_every: int = 50,
    # Pure-CPU dependency injection hooks for unit testing
    adapter: Any = None,
    ref_table: RefManifoldTable | None = None,
    snap_bank: dict[str, Any] | None = None,
    snap_ticks: torch.Tensor | None = None,
    model: V23RejoinActorCritic | None = None,
) -> dict[str, Any]:
    """Run Rejoin v5 self-supervised On-Policy PPO (reachable time targets + curriculum + receding tracking)."""
    assert_rejoin_scheme_a_clean(ref_pb_json, out_dir, init_from_rejoin, init_from_rl, track)

    out_p = Path(out_dir).resolve()
    out_p.mkdir(parents=True, exist_ok=True)
    best_ckpt_path = out_p / "rejoin_v23_best.pt"
    last_ckpt_path = out_p / "rejoin_v23_last.pt"
    csv_path = out_p / "rejoin_progress.csv"

    torch.manual_seed(int(seed))
    np.random.seed(int(seed))
    if device_str == "auto":
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(device_str)
    use_bf16 = bool(bf16) and (device.type == "cuda")

    owned_envs: list[Any] = []
    try:
        if adapter is None or ref_table is None or snap_bank is None or snap_ticks is None:
            from gpu_assets import ensure_gpu_assets  # noqa: PLC0415
            from gpu_vec_env import GpuVecEnv  # noqa: PLC0415
            from rl_ref import RlOptions  # noqa: PLC0415
            from macro_toggle_adapter import V22ToggleEnvAdapter  # noqa: PLC0415

            assets = ensure_gpu_assets(
                track=str(track),
                tick_ms=8,
                kart=int(kart),
                kart_explicit=True,
                laps=int(laps),
            )

            def _make_adp(num_e: int, *, use_graph: bool) -> Any:
                opts = RlOptions(
                    repeat=1,
                    tick_ms=8,
                    max_steps=18000,
                    official_prob=1.0,
                    laps=int(laps),
                    seed=int(seed),
                    flying_start=False,
                    kart=int(kart),
                    finish_aware=True,
                )
                vec = GpuVecEnv.from_assets(
                    assets,
                    options=opts,
                    envs=int(num_e),
                    device=str(device),
                    auto_reset=False,
                    dual_boost_auto=False,
                )
                if backend == "cuda_native":
                    from loader import attach_cuda_native  # noqa: PLC0415
                    attach_cuda_native(vec)
                owned_envs.append(vec)
                return V22ToggleEnvAdapter(
                    vec,
                    key_mode="direct",
                    action_repeat=1,
                    enable_rdown_action=True,
                    obs_include_raw_steer=True,
                    grounded_boost_guard=True,
                    sboost_protect_nitro_ms=float(sboost_protect_nitro_ms),
                    pure_time_reward=True,
                    auto_reset=False,
                    record_8ms=False,
                    use_cuda_graph=use_graph,
                    use_fused_2x8ms=(backend == "cuda_native"),
                    track=str(track),
                    kart=int(kart),
                )

            if ref_table is None or snap_bank is None or snap_ticks is None:
                prof_adp = _make_adp(1, use_graph=False)
                ref_table, snap_bank, snap_ticks = build_ref_manifold_and_snapshot_bank(
                    prof_adp,
                    ref_pb_json,
                    num_bank_snapshots=int(num_bank_snapshots),
                )
            if adapter is None:
                adapter = _make_adp(int(envs), use_graph=(device.type == "cuda"))

        assert ref_table is not None and snap_bank is not None and snap_ticks is not None
        ref_table = ref_table.to(device)
        snap_ticks = snap_ticks.to(device=device, dtype=torch.long)
        B = int(adapter.envs)
        H = max(2, int(horizon_ticks))
        n_bank = int(snap_ticks.shape[0])
        if n_bank <= 0:
            raise ValueError("Empty snapshot bank")

        if str(init_from_rejoin or "").strip():
            model, res_info = init_rejoin_model_from_rejoin_ckpt(model, init_from_rejoin, device)
            print(
                f"[V23-REJOIN-RESUME] Warm-start from 135-d Rejoin ckpt {Path(res_info['src_ckpt']).name} "
                f"(obs={res_info['obs_dim']}, heads={res_info['num_heads']}, obs_norm={res_info['has_obs_norm']}, "
                f"src_round={res_info['src_round']}, src_hit={res_info['src_hit_rate'] * 100.0:.1f}%, fresh_optimizer=True)",
                flush=True,
            )
        elif model is None:
            if str(init_from_rl or "").strip():
                model, init_info = init_rejoin_model_from_rl_ckpt(
                    init_from_rl, device=device, preset_fallback=str(preset)
                )
                print(
                    f"[V23-REJOIN-INIT] Net2Wider warm-start from {Path(init_info['src_ckpt']).name} "
                    f"(obs {init_info['src_obs_dim']}->135, heads {init_info['src_num_heads']}->8, "
                    f"mode={init_info['src_head_mode']}, copied={init_info['copied_tensors']})",
                    flush=True,
                )
            else:
                model = build_v23_rejoin_model(preset=str(preset)).to(device)
        else:
            model = model.to(device)
            if str(init_from_rl or "").strip():
                model, init_info = init_rejoin_model_from_rl_ckpt(
                    init_from_rl, model=model, device=device, preset_fallback=str(preset)
                )

        raw_model = model
        train_model: nn.Module = model
        if bool(compile_model) and hasattr(torch, "compile"):
            train_model = torch.compile(model)

        optimizer = torch.optim.AdamW(raw_model.parameters(), lr=float(lr), eps=1e-5, weight_decay=0.0)
        rng_gen = torch.Generator(device=device)
        rng_gen.manual_seed(int(seed) + 77)

        # Preallocated rollout buffers (zero per-round heap churn)
        obs_buf = torch.empty((H, B, V23_REJOIN_OBS_DIM), device=device, dtype=torch.float32)
        act_buf = torch.empty((H, B, V23_REJOIN_NUM_HEADS), device=device, dtype=torch.float32)
        logp_buf = torch.empty((H, B), device=device, dtype=torch.float32)
        rew_buf = torch.empty((H, B), device=device, dtype=torch.float32)
        done_buf = torch.empty((H, B), device=device, dtype=torch.int8)
        val_buf = torch.empty((H, B), device=device, dtype=torch.float32)
        valid_step_buf = torch.empty((H, B), device=device, dtype=torch.bool)
        final_obs_h = torch.empty((B, V23_REJOIN_OBS_DIM), device=device, dtype=torch.float32)
        dst_all = torch.arange(B, device=device, dtype=torch.long)

        # CSV header
        if not csv_path.is_file():
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow([
                    "round", "steps", "wall_s", "hit_rate", "tight_hit_rate", "mean_pos_err_m",
                    "mean_yaw_err_deg", "mean_slip_err_rad", "mean_spd_err_kmh",
                    "track_pos_err_m", "cur_scale", "pg_loss", "vf_loss", "entropy", "airborne_starts", "lr",
                ])

        t0 = time.perf_counter()
        total_env_steps = 0
        best_hit_rate = -1.0
        best_pos_err = 1e9
        full_scale_reached = False
        last_metrics: dict[str, Any] = {}
        n_rounds = max(1, int(rounds))
        t_ref_len = int(ref_table.num_ticks)
        g_min_t = max(1, int(goal_min_ticks))
        g_max_t = max(g_min_t, int(goal_max_ticks))
        rec_frac = max(0.0, min(1.0, float(receding_frac)))
        rec_la_t = max(1, int(receding_lookahead_ticks))
        if receding_lookahead_lo is None and receding_lookahead_hi is None:
            if rec_la_t == 60:
                rec_la_lo, rec_la_hi = 35, 100
            else:
                rec_la_lo, rec_la_hi = rec_la_t, rec_la_t
        else:
            rec_la_lo = max(1, int(35 if receding_lookahead_lo is None else receding_lookahead_lo))
            rec_la_hi = max(rec_la_lo, int(100 if receding_lookahead_hi is None else receding_lookahead_hi))
        rec_la_min_t = max(1, int(receding_lookahead_min_ticks))

        for r_idx in range(1, n_rounds + 1):
            frac = float(r_idx - 1) / float(max(1, n_rounds))
            cur_lr = float(lr) * (1.0 - frac * (1.0 - float(lr_end_factor)))
            for pg in optimizer.param_groups:
                pg["lr"] = cur_lr
            cur_scale = compute_curriculum_scale(
                r_idx, n_rounds, perturb_curriculum_frac, min_scale=float(perturb_min_scale)
            )

            # 1. Batch-reset all B envs from exit snapshot bank & inject curriculum-scaled physical perturbations
            bank_sel = torch.randint(0, n_bank, (B,), device=device, generator=rng_gen)
            adapter.restore_go_explore_snapshot(snap_bank, src_indices=bank_sel, dst_indices=dst_all)
            apply_rejoin_state_perturbation(
                adapter,
                max_lat_m=float(max_lat_m) * cur_scale,
                max_yaw_deg=float(max_yaw_deg) * cur_scale,
                spd_plus_kmh=float(spd_plus_kmh) * cur_scale,
                spd_minus_kmh=float(spd_minus_kmh) * cur_scale,
                max_slip_rad=float(max_slip_rad) * cur_scale,
                max_gauge_delta=float(max_gauge_delta) * cur_scale,
                generator=rng_gen,
            )

            # Rejoin v4: 100% receding by default with per-slot randomized max lookahead [35..100]t -> 12t
            # (matches Casher inference distribution {45,60,80,100} -> 12t) + 100% spatial-progress perpendicular eval!
            st_cur = extract_rejoin_env_state_batch(adapter.vec_env, B)
            is_receding = torch.rand((B,), device=device, generator=rng_gen) < rec_frac
            t_snap_b = snap_ticks[bank_sel]
            t_offset = torch.randint(g_min_t, g_max_t + 1, (B,), device=device, generator=rng_gen)
            t_fixed_star = (t_snap_b + t_offset).clamp(0, t_ref_len - 1)
            slot_la_hi = torch.randint(rec_la_lo, rec_la_hi + 1, (B,), device=device, generator=rng_gen)

            idx_near0, t_rec_goal0 = lookup_receding_target_ticks(
                ref_table,
                st_cur["prog"],
                slot_la_hi,
                pos=st_cur["pos"],
                min_lookahead_ticks=rec_la_min_t,
            )
            t_goal_cur = torch.where(is_receding, t_rec_goal0, t_fixed_star)
            goal_ref = ref_table.lookup_by_tick(t_goal_cur)
            eval_ref = ref_table.lookup_by_tick(idx_near0)
            tau_rec_cur = ((t_rec_goal0 - idx_near0).float() / float(max(1, H))).clamp(0.0, 1.0)

            phi_cur = compute_rejoin_potential(
                pos=st_cur["pos"], pos_star=eval_ref["pos"],
                yaw=st_cur["yaw"], yaw_star=eval_ref["yaw"],
                slip=st_cur["slip"], slip_star=eval_ref["slip"],
                spd_kmh=st_cur["spd_kmh"], spd_star_kmh=eval_ref["spd_kmh"],
                nitro_slots=st_cur["nitro_slots"], nitro_slots_star=eval_ref["nitro_slots"],
                receding_mask=is_receding, ref_right=eval_ref["right"],
            )

            alive = torch.ones((B,), device=device, dtype=torch.bool)
            ep_hit = torch.zeros((B,), device=device, dtype=torch.bool)
            ep_tight_hit = torch.zeros((B,), device=device, dtype=torch.bool)
            best_ep_pos = torch.full((B,), 999.0, device=device, dtype=torch.float32)
            best_ep_yaw = torch.full((B,), 180.0, device=device, dtype=torch.float32)
            best_ep_slip = torch.full((B,), 3.0, device=device, dtype=torch.float32)
            best_ep_spd = torch.full((B,), 300.0, device=device, dtype=torch.float32)
            track_pos_sum = torch.zeros((B,), device=device, dtype=torch.float32)
            track_steps = torch.zeros((B,), device=device, dtype=torch.float32)

            cur_obs_123 = adapter.obs_buf[:, :V23_REJOIN_BASE_OBS_DIM]
            raw_model.eval()
            with torch.no_grad():
                for t in range(H):
                    tau_fixed = torch.full((B,), float(H - t) / float(H), device=device, dtype=torch.float32)
                    tau_rem = torch.where(is_receding, tau_rec_cur, tau_fixed)

                    obs_135 = build_rejoin_obs_135_from_state(cur_obs_123, st_cur, goal_ref, tau_rem)
                    obs_buf[t].copy_(obs_135)
                    valid_step_buf[t].copy_(alive)

                    act_f, logp, _, _ = raw_model.sample_actions_and_logp(
                        obs_135, deterministic=False, use_bf16=use_bf16
                    )
                    act_buf[t].copy_(act_f)
                    logp_buf[t].copy_(logp)

                    prog_before = st_cur["prog"]
                    next_obs_123, _, tail = adapter.step(act_f.to(torch.uint8), copy=False)
                    st_next = extract_rejoin_env_state_batch(adapter.vec_env, B)
                    dp_m = st_next["prog"] - prog_before
                    telem = adapter.get_step_telemetry()
                    wall_drop = telem["wall_drop_kmh"].float().clamp(min=0.0)
                    resc_now = adapter.episode_rescues[:B]
                    slam_now = adapter.episode_heavy_wall_slams[:B]

                    idx_near_n, t_rec_goal_n = lookup_receding_target_ticks(
                        ref_table,
                        st_next["prog"],
                        slot_la_hi,
                        pos=st_next["pos"],
                        min_lookahead_ticks=rec_la_min_t,
                    )
                    t_goal_next = torch.where(is_receding, t_rec_goal_n, t_fixed_star)
                    goal_ref_next = ref_table.lookup_by_tick(t_goal_next)
                    eval_ref_next = ref_table.lookup_by_tick(idx_near_n)
                    tau_rec_next = ((t_rec_goal_n - idx_near_n).float() / float(max(1, H))).clamp(0.0, 1.0)

                    hit_info = check_rejoin_manifold_hit(
                        pos=st_next["pos"], pos_star=eval_ref_next["pos"],
                        yaw=st_next["yaw"], yaw_star=eval_ref_next["yaw"],
                        slip=st_next["slip"], slip_star=eval_ref_next["slip"],
                        spd_kmh=st_next["spd_kmh"], spd_star_kmh=eval_ref_next["spd_kmh"],
                        nitro_slots=st_next["nitro_slots"], nitro_slots_star=eval_ref_next["nitro_slots"],
                        rescues=resc_now, heavy_slams=slam_now,
                        ref_right=eval_ref_next["right"],
                    )
                    tight_hit_now = hit_info["tight_hit"]
                    phi_next = compute_rejoin_potential(
                        pos=st_next["pos"], pos_star=eval_ref_next["pos"],
                        yaw=st_next["yaw"], yaw_star=eval_ref_next["yaw"],
                        slip=st_next["slip"], slip_star=eval_ref_next["slip"],
                        spd_kmh=st_next["spd_kmh"], spd_star_kmh=eval_ref_next["spd_kmh"],
                        nitro_slots=st_next["nitro_slots"], nitro_slots_star=eval_ref_next["nitro_slots"],
                        receding_mask=is_receding, ref_right=eval_ref_next["right"],
                    )

                    env_outcome = tail[:, 2].round().to(torch.int8)
                    env_fail = (env_outcome == 2) | (env_outcome == 3) | (resc_now > 0)
                    # Fixed-target envs terminate on manifold hit with terminal bonus;
                    # receding-horizon envs keep tracking continuously through full H ticks!
                    just_hit = alive & (~is_receding) & hit_info["hit"]
                    just_fail = alive & env_fail & (~just_hit)
                    is_horizon = (t == H - 1)

                    r_step = compute_rejoin_reward(
                        phi_prev=phi_cur,
                        phi_next=phi_next,
                        gamma=gamma,
                        hit_info=hit_info,
                        wall_drop_kmh=wall_drop,
                        hit_mask=just_hit,
                        fail_mask=just_fail,
                        prog_delta_m=dp_m,
                        spd_kmh=st_next["spd_kmh"],
                        spd_star_kmh=eval_ref_next["spd_kmh"],
                    )
                    # Gentle live alignment bonus for receding envs staying inside the manifold tube
                    rec_tube_bonus = torch.where(
                        is_receding & hit_info["hit"],
                        torch.full_like(r_step, 0.25),
                        torch.zeros_like(r_step),
                    )
                    r_step = r_step + rec_tube_bonus
                    rew_buf[t].copy_(torch.where(alive, r_step, torch.zeros_like(r_step)))

                    d_code = torch.zeros((B,), device=device, dtype=torch.int8)
                    d_code = torch.where(just_hit | just_fail, torch.ones_like(d_code), d_code)
                    if is_horizon:
                        d_code = torch.where(alive & (d_code == 0), torch.full_like(d_code, 2), d_code)
                    done_buf[t].copy_(d_code)

                    # Track closest alignment achieved while alive (all envs) + mean tracking pos error (receding envs)
                    improved = alive & (hit_info["pos_err_m"] < best_ep_pos)
                    best_ep_pos = torch.where(improved, hit_info["pos_err_m"], best_ep_pos)
                    best_ep_yaw = torch.where(improved, hit_info["yaw_err_deg"], best_ep_yaw)
                    best_ep_slip = torch.where(improved, hit_info["slip_err_rad"], best_ep_slip)
                    best_ep_spd = torch.where(improved, hit_info["spd_err_kmh"], best_ep_spd)
                    ep_hit |= alive & hit_info["hit"]
                    ep_tight_hit |= alive & tight_hit_now
                    rec_alive = alive & is_receding
                    track_pos_sum = track_pos_sum + torch.where(rec_alive, hit_info["pos_err_m"], torch.zeros_like(track_pos_sum))
                    track_steps = track_steps + rec_alive.to(torch.float32)

                    alive = alive & (~just_hit) & (~just_fail)
                    st_cur = st_next
                    goal_ref = goal_ref_next
                    tau_rec_cur = tau_rec_next
                    phi_cur = phi_next
                    cur_obs_123 = next_obs_123[:, :V23_REJOIN_BASE_OBS_DIM]

                # Final bootstrap obs at t = H
                tau_final = torch.where(
                    is_receding,
                    tau_rec_cur,
                    torch.zeros((B,), device=device, dtype=torch.float32),
                )
                final_obs_h.copy_(build_rejoin_obs_135_from_state(cur_obs_123, st_cur, goal_ref, tau_final))

                # Decoupled chunked FP32 Critic evaluation BEFORE updating RunningObsNorm
                eval_batch_values_fp32(
                    raw_model,
                    obs_buf.reshape(H * B, V23_REJOIN_OBS_DIM),
                    chunk_size=32768,
                    out=val_buf.reshape(H * B),
                )
                next_val = raw_model.forward_critic_only(final_obs_h)
                adv_buf, ret_buf = compute_gae_with_truncation(
                    rew_buf,
                    val_buf,
                    done_buf,
                    next_val,
                    gamma=float(gamma),
                    gae_lambda=float(gae_lambda),
                )

            # 2. PPO Update (only on active pre-termination steps, rollout-scoped advantage norm)
            valid_idx = torch.nonzero(valid_step_buf.reshape(-1), as_tuple=False).squeeze(-1)
            n_valid = int(valid_idx.shape[0])
            total_env_steps += n_valid

            b_obs = obs_buf.reshape(H * B, V23_REJOIN_OBS_DIM)[valid_idx]
            b_act = act_buf.reshape(H * B, V23_REJOIN_NUM_HEADS)[valid_idx]
            b_old_logp = logp_buf.reshape(-1)[valid_idx]
            b_adv = adv_buf.reshape(-1)[valid_idx]
            b_ret = ret_buf.reshape(-1)[valid_idx]
            b_old_val = val_buf.reshape(-1)[valid_idx]

            adv_mean = b_adv.mean()
            adv_std = b_adv.std(unbiased=False).clamp(min=float(adv_std_floor))
            b_adv_norm = (b_adv - adv_mean) / adv_std

            raw_model.train()
            pg_acc = 0.0
            vf_acc = 0.0
            ent_acc = 0.0
            n_mb = 0
            mb_sz = min(max(1, int(minibatch_size)), max(1, n_valid))

            for _ep in range(max(1, int(ppo_epochs))):
                perm = torch.randperm(n_valid, device=device)
                for start in range(0, n_valid, mb_sz):
                    idx = perm[start : start + mb_sz]
                    mb_o = b_obs[idx]
                    mb_a = b_act[idx]
                    mb_olp = b_old_logp[idx]
                    mb_adv = b_adv_norm[idx]
                    mb_ret = b_ret[idx]
                    mb_ov = b_old_val[idx]

                    new_lp, _tot_ent, new_v, head_ent, _ = train_model.evaluate_actions(
                        mb_o, mb_a, use_bf16=use_bf16
                    )
                    vmask = compute_v22_action_valid_mask(
                        mb_o[:, :V23_REJOIN_BASE_OBS_DIM],
                        num_heads=V23_REJOIN_NUM_HEADS,
                        sboost_protect_nitro_ms=float(sboost_protect_nitro_ms),
                    )
                    masked_ent = compute_weighted_masked_entropy(
                        head_ent, vmask, rdown_ent_scale=float(rdown_ent_scale)
                    )

                    ratio = torch.exp((new_lp - mb_olp).clamp(-20.0, 20.0))
                    pg1 = -mb_adv * ratio
                    pg2 = -mb_adv * ratio.clamp(1.0 - float(clip_eps), 1.0 + float(clip_eps))
                    pg_loss = torch.maximum(pg1, pg2).mean()

                    v_pred = new_v.float()
                    v_clipped = mb_ov + (v_pred - mb_ov).clamp(-float(clip_eps), float(clip_eps))
                    vf_loss = 0.5 * torch.maximum(
                        (v_pred - mb_ret).square(),
                        (v_clipped - mb_ret).square(),
                    ).mean()

                    loss = pg_loss + float(vf_coef) * vf_loss - float(ent_coef) * masked_ent
                    optimizer.zero_grad(set_to_none=True)
                    loss.backward()
                    nn.utils.clip_grad_norm_(raw_model.parameters(), float(max_grad_norm))
                    optimizer.step()

                    pg_acc += float(pg_loss.detach().item())
                    vf_acc += float(vf_loss.detach().item())
                    ent_acc += float(masked_ent.detach().item())
                    n_mb += 1

            # Freeze observation normalization for sampling, GAE, and every PPO epoch/minibatch.
            # Advance statistics only after the full PPO update has consumed this rollout.
            active_flat = valid_step_buf.reshape(-1)
            obs_flat = obs_buf.reshape(H * B, V23_REJOIN_OBS_DIM)
            if active_flat.any():
                raw_model.update_obs_norm(obs_flat[active_flat])

            hit_rate = float(ep_hit.float().mean().item())
            tight_hit_rate = float(ep_tight_hit.float().mean().item())
            mean_pos = float(best_ep_pos.mean().item())
            mean_yaw = float(best_ep_yaw.mean().item())
            mean_slip = float(best_ep_slip.mean().item())
            mean_spd = float(best_ep_spd.mean().item())
            rec_denom = float(track_steps.sum().item())
            track_pos_err = float(track_pos_sum.sum().item() / rec_denom) if rec_denom > 0.0 else mean_pos
            airborne = int(getattr(adapter, "airborne_starts", 0))
            wall_s = time.perf_counter() - t0
            denom = max(1, n_mb)

            last_metrics = {
                "round": r_idx,
                "steps": total_env_steps,
                "wall_s": round(wall_s, 3),
                "hit_rate": round(hit_rate, 5),
                "tight_hit_rate": round(tight_hit_rate, 5),
                "mean_pos_err_m": round(mean_pos, 4),
                "mean_yaw_err_deg": round(mean_yaw, 4),
                "mean_slip_err_rad": round(mean_slip, 4),
                "mean_spd_err_kmh": round(mean_spd, 4),
                "track_pos_err_m": round(track_pos_err, 4),
                "cur_scale": round(cur_scale, 4),
                "pg_loss": round(pg_acc / denom, 6),
                "vf_loss": round(vf_acc / denom, 6),
                "entropy": round(ent_acc / denom, 5),
                "airborne_starts": airborne,
                "lr": cur_lr,
            }

            with csv_path.open("a", encoding="utf-8", newline="") as f:
                csv.writer(f).writerow([
                    r_idx, total_env_steps, f"{wall_s:.2f}", f"{hit_rate:.5f}", f"{tight_hit_rate:.5f}", f"{mean_pos:.4f}",
                    f"{mean_yaw:.4f}", f"{mean_slip:.4f}", f"{mean_spd:.4f}",
                    f"{track_pos_err:.4f}", f"{cur_scale:.4f}",
                    f"{pg_acc/denom:.6f}", f"{vf_acc/denom:.6f}", f"{ent_acc/denom:.5f}",
                    airborne, f"{cur_lr:.6g}",
                ])

            ckpt_args_meta = {
                "track": track,
                "kart": kart,
                "preset": preset,
                "horizon_ticks": H,
                "goal_min_ticks": g_min_t,
                "goal_max_ticks": g_max_t,
                "receding_frac": rec_frac,
                "receding_lookahead_ticks": rec_la_t,
                "receding_lookahead_lo": rec_la_lo,
                "receding_lookahead_hi": rec_la_hi,
                "receding_lookahead_min_ticks": rec_la_min_t,
                "sboost_protect_nitro_ms": float(sboost_protect_nitro_ms),
                "rdown_ent_scale": float(rdown_ent_scale),
                "init_from_rejoin": str(init_from_rejoin or ""),
                "gauge_schema": V23_REJOIN_GAUGE_SCHEMA,
            }
            # G4 curriculum lock-in fix: only score/promote `best.pt` once curriculum reaches full strength
            # (`cur_scale >= 0.999`); write a round-1 fallback file during ramp-up, and reset best trackers
            # on the FIRST full-scale round so easy early rounds NEVER lock out full-strength checkpoints!
            if cur_scale >= 0.999:
                if not full_scale_reached:
                    full_scale_reached = True
                    best_hit_rate = -1.0
                    best_pos_err = 1e9
                is_better = (hit_rate > best_hit_rate + 1e-6) or (
                    abs(hit_rate - best_hit_rate) <= 1e-6 and mean_pos < best_pos_err
                )
                if is_better and airborne == 0:
                    best_hit_rate = hit_rate
                    best_pos_err = mean_pos
                    save_v23_rejoin_checkpoint(
                        best_ckpt_path,
                        raw_model,
                        optimizer=optimizer,
                        metrics=last_metrics,
                        args_dict=ckpt_args_meta,
                        sboost_protect_nitro_ms=float(sboost_protect_nitro_ms),
                        gauge_schema=V23_REJOIN_GAUGE_SCHEMA,
                    )
            elif r_idx == 1 and airborne == 0 and (not best_ckpt_path.is_file()):
                save_v23_rejoin_checkpoint(
                    best_ckpt_path,
                    raw_model,
                    optimizer=optimizer,
                    metrics=last_metrics,
                    args_dict=ckpt_args_meta,
                    sboost_protect_nitro_ms=float(sboost_protect_nitro_ms),
                    gauge_schema=V23_REJOIN_GAUGE_SCHEMA,
                )

            if (r_idx % max(1, int(save_every))) == 0 or r_idx == n_rounds:
                save_v23_rejoin_checkpoint(
                    last_ckpt_path,
                    raw_model,
                    optimizer=optimizer,
                    metrics=last_metrics,
                    args_dict=ckpt_args_meta,
                    sboost_protect_nitro_ms=float(sboost_protect_nitro_ms),
                    gauge_schema=V23_REJOIN_GAUGE_SCHEMA,
                )

            if (r_idx % max(1, int(log_every))) == 0 or r_idx == 1 or r_idx == n_rounds:
                print(
                    f"[V23-REJOIN] r={r_idx:04d}/{n_rounds:04d} steps={total_env_steps} scale={cur_scale:.2f} "
                    f"hit={hit_rate*100:.1f}% tight={tight_hit_rate*100:.1f}% pos={mean_pos:.2f}m trk={track_pos_err:.2f}m "
                    f"yaw={mean_yaw:.2f}deg slip={mean_slip:.3f}rad spd={mean_spd:.1f}km/h | "
                    f"pg={pg_acc/denom:.4f} vf={vf_acc/denom:.4f} ent={ent_acc/denom:.3f} air={airborne}",
                    flush=True,
                )

        return {
            "best_ckpt": str(best_ckpt_path),
            "last_ckpt": str(last_ckpt_path),
            "csv_path": str(csv_path),
            "best_hit_rate": best_hit_rate,
            "best_pos_err_m": best_pos_err,
            "params": count_parameters(raw_model),
            "last_metrics": last_metrics,
        }
    finally:
        for e in owned_envs:
            try:
                if hasattr(e, "close"):
                    e.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="V23 Phase 2: 135-d 8ms 8-Head Goal-Conditioned Rejoin Policy Trainer (STRICT Scheme A)"
    )
    p.add_argument("--ref-pb-json", type=str, required=True, help="STRICT Scheme A self-produced 0-ULP 8ms PB JSON")
    p.add_argument("--out-dir", type=str, default="runs/v23_rejoin_k1636")
    p.add_argument("--track", type=str, default="village_R01")
    p.add_argument("--kart", type=int, default=1636)
    p.add_argument("--laps", type=int, default=2)
    p.add_argument("--backend", choices=("cuda_native", "triton"), default="cuda_native")
    p.add_argument("--device", type=str, default="auto")
    p.add_argument("--envs", type=int, default=1024)
    p.add_argument("--horizon-ticks", type=int, default=V23_REJOIN_HORIZON_TICKS)
    p.add_argument("--rounds", type=int, default=3000)
    p.add_argument("--ppo-epochs", type=int, default=3)
    p.add_argument("--minibatch-size", type=int, default=16384)
    p.add_argument("--lr", type=float, default=3e-4)
    p.add_argument("--lr-end-factor", type=float, default=0.15)
    p.add_argument("--gamma", type=float, default=0.995)
    p.add_argument("--gae-lambda", type=float, default=0.95)
    p.add_argument("--clip-eps", type=float, default=0.2)
    p.add_argument("--vf-coef", type=float, default=0.5)
    p.add_argument("--ent-coef", type=float, default=0.01)
    p.add_argument(
        "--rdown-ent-scale",
        type=float,
        default=0.25,
        help="Entropy weight multiplier for `#313` RDown heads (heads 6, 7 when num_heads >= 8; default 0.25)",
    )
    p.add_argument("--adv-std-floor", type=float, default=0.05)
    p.add_argument("--sboost-protect-nitro-ms", type=float, default=V23_REJOIN_DEFAULT_SBOOST_PROTECT_MS)
    p.add_argument("--goal-min-ticks", type=int, default=60, help="Min reachable time-offset target (8ms ticks)")
    p.add_argument("--goal-max-ticks", type=int, default=140, help="Max reachable time-offset target (8ms ticks)")
    p.add_argument("--receding-frac", type=float, default=1.0, help="Fraction of envs trained in receding-horizon tracking mode (default 1.0 in Rejoin v4)")
    p.add_argument("--receding-lookahead-ticks", type=int, default=60, help="Legacy fallback lookahead offset (ticks) when --receding-lookahead-lo/hi are omitted in Python API")
    p.add_argument("--receding-lookahead-lo", type=int, default=35, help="Lower bound of per-slot randomized max receding lookahead (ticks) for |e_lat| >= 2.5m")
    p.add_argument("--receding-lookahead-hi", type=int, default=100, help="Upper bound of per-slot randomized max receding lookahead (ticks) for |e_lat| >= 2.5m")
    p.add_argument("--receding-lookahead-min-ticks", type=int, default=12, help="Min annealed lookahead offset (ticks) when |e_lat| <= 0.5m (eliminates 45m chord-cutting)")
    p.add_argument("--perturb-curriculum-frac", type=float, default=0.35, help="Fraction of rounds to ramp perturbation 0.20x->1.0x")
    p.add_argument("--perturb-min-scale", type=float, default=0.20, help="Initial curriculum perturbation scale")
    p.add_argument("--max-lat-m", type=float, default=2.0)
    p.add_argument("--max-yaw-deg", type=float, default=10.0)
    p.add_argument("--spd-plus-kmh", type=float, default=15.0)
    p.add_argument("--spd-minus-kmh", type=float, default=15.0)
    p.add_argument("--max-slip-rad", type=float, default=0.20)
    p.add_argument("--max-gauge-delta", type=float, default=1000.0)
    p.add_argument("--num-bank-snapshots", type=int, default=512)
    p.add_argument("--preset", choices=("lite", "default"), default="lite")
    p.add_argument(
        "--init-from-rejoin",
        type=str,
        default="",
        help="Optional 135-d Rejoin checkpoint (e.g. rejoin_v23_v4_best.pt) for exact weight+obs_norm warm-start with fresh optimizer (takes priority over --init-from-rl)",
    )
    p.add_argument(
        "--init-from-rl",
        type=str,
        default="",
        help="Optional 122/123-d V22/V23 RL best.pt checkpoint for exact Net2Wider 123->135d warm-start",
    )
    p.add_argument("--bf16", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--compile", action=argparse.BooleanOptionalAction, default=False)
    p.add_argument("--seed", type=int, default=2301)
    p.add_argument("--log-every", type=int, default=10)
    p.add_argument("--save-every", type=int, default=50)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    train_rejoin_policy(
        ref_pb_json=args.ref_pb_json,
        out_dir=args.out_dir,
        track=args.track,
        kart=args.kart,
        laps=args.laps,
        backend=args.backend,
        device_str=args.device,
        envs=args.envs,
        horizon_ticks=args.horizon_ticks,
        rounds=args.rounds,
        ppo_epochs=args.ppo_epochs,
        minibatch_size=args.minibatch_size,
        lr=args.lr,
        lr_end_factor=args.lr_end_factor,
        gamma=args.gamma,
        gae_lambda=args.gae_lambda,
        clip_eps=args.clip_eps,
        vf_coef=args.vf_coef,
        ent_coef=args.ent_coef,
        rdown_ent_scale=args.rdown_ent_scale,
        adv_std_floor=args.adv_std_floor,
        sboost_protect_nitro_ms=args.sboost_protect_nitro_ms,
        goal_min_ticks=args.goal_min_ticks,
        goal_max_ticks=args.goal_max_ticks,
        receding_frac=args.receding_frac,
        receding_lookahead_ticks=args.receding_lookahead_ticks,
        receding_lookahead_lo=args.receding_lookahead_lo,
        receding_lookahead_hi=args.receding_lookahead_hi,
        receding_lookahead_min_ticks=args.receding_lookahead_min_ticks,
        perturb_curriculum_frac=args.perturb_curriculum_frac,
        perturb_min_scale=args.perturb_min_scale,
        max_lat_m=args.max_lat_m,
        max_yaw_deg=args.max_yaw_deg,
        spd_plus_kmh=args.spd_plus_kmh,
        spd_minus_kmh=args.spd_minus_kmh,
        max_slip_rad=args.max_slip_rad,
        max_gauge_delta=args.max_gauge_delta,
        num_bank_snapshots=args.num_bank_snapshots,
        preset=args.preset,
        init_from_rejoin=args.init_from_rejoin,
        init_from_rl=args.init_from_rl,
        bf16=bool(args.bf16),
        compile_model=bool(args.compile),
        seed=args.seed,
        log_every=args.log_every,
        save_every=args.save_every,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
