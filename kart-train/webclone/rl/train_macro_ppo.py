#!/usr/bin/env python3
"""V22.0 High-Performance On-Policy GPU PPO Trainer (17-Token Macro-Transformer + SimBa + FP32 Critic).

STRICT Scheme A (zero competitor traces / zero legacy top6 datasets / zero ksv-ref / zero v18_exp_shards):
  - Architecture: `--arch macro_transformer` (~4.65M) or `--arch simba` (~4.34M),
    with strict FP32 Critic under optional Actor/Transformer BF16 autocast (`--bf16`).
  - Action Space: 6-head independent Bernoulli `[L, R, Drift, Nitro, Exceed, SBoost_tap]`
    at 16ms (`ar=2` native 8ms ticks), supporting `--key-mode {direct,toggle}` and
    `--env-backend {triton,cuda_native}` with four-wheel `--grounded-boost-guard`.
  - Math: Exact `done == 2` truncation GAE bootstrap using sparse FP32 Critic evaluation
    on `final_obs` with strict episode-boundary GAE reset (zero cross-episode leak).
  - Reward: `--pure-time-reward` (default ON: pure progress delta - time cost + finish bonus - fail penalty)
    with `--no-pure-time-reward` ablation switch.
  - Self-Bootstrapping Exploration (STRICT Scheme A — own trajectories only):
      * Go-Explore mid-track elite snapshot bank (`--snapshot-actions`, `--go-explore-frac`)
      * Self-Imitation Learning (`--seed-sil`, `--sil-coef`) with clipped `relu(R - V)` updates
      * Adaptive entropy controller (`--ent-coef`, `--target-entropy`, `--ent-min-coef`, `--ent-max-coef`)
  - Observability & Export:
      * 3-way decoupled PB (`best_det_s`, `best_sampled_s`, `best_clean_s`) + `det_dist_m` / `peak_dist_m`
      * 6-head action percentages & per-head entropies (`act_pct_*`, `ent_h0..ent_h5`)
      * `explained_variance`, `clipfrac`, `approx_kl`, `airborne_starts`
      * 6-stage `[V22-PROF]` (`rollout_s, gae_s, ppo_s, sil_s, eval_s, ckpt_s`)
      * Canonical `strict=True` `8ms` fingering JSON + `.meta.json` auto-export on new clean PB
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import signal
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

try:
    import triton as _triton
    import triton.language as _tl

    @_triton.jit
    def _gae_with_truncation_triton_kernel(
        rew_ptr,
        val_ptr,
        done_ptr,
        next_v_ptr,
        trunc_v_ptr,
        adv_ptr,
        ret_ptr,
        stride_t,
        stride_b,
        T,
        B,
        gamma,
        gl,
        HAS_TRUNC: _tl.constexpr,
        BLOCK_B: _tl.constexpr,
    ):
        pid = _tl.program_id(0)
        b_offs = pid * BLOCK_B + _tl.arange(0, BLOCK_B)
        mask = b_offs < B
        next_v = _tl.load(next_v_ptr + b_offs, mask=mask, other=0.0).to(_tl.float32)
        last_gae = _tl.zeros([BLOCK_B], dtype=_tl.float32)
        for step in range(T):
            t = T - 1 - step
            off = t * stride_t + b_offs * stride_b
            r_t = _tl.load(rew_ptr + off, mask=mask, other=0.0).to(_tl.float32)
            v_t = _tl.load(val_ptr + off, mask=mask, other=0.0).to(_tl.float32)
            d_t = _tl.load(done_ptr + off, mask=mask, other=0).to(_tl.int32)
            is_running = (d_t == 0).to(_tl.float32)
            if HAS_TRUNC:
                is_trunc = (d_t == 2).to(_tl.float32)
                tv_t = _tl.load(trunc_v_ptr + off, mask=mask, other=0.0).to(_tl.float32)
                boot_v = is_running * next_v + is_trunc * tv_t
            else:
                boot_v = is_running * next_v
            delta = r_t + gamma * boot_v - v_t
            last_gae = delta + gl * is_running * last_gae
            _tl.store(adv_ptr + off, last_gae, mask=mask)
            _tl.store(ret_ptr + off, last_gae + v_t, mask=mask)
            next_v = v_t

    _TRITON_GAE_AVAILABLE = True
except Exception:
    _triton = None  # type: ignore[assignment]
    _tl = None  # type: ignore[assignment]
    _gae_with_truncation_triton_kernel = None
    _TRITON_GAE_AVAILABLE = False

# Ensure sibling / parent imports work whether run as `python rl/train_macro_ppo.py` or `-m rl.train_macro_ppo`
_THIS_FILE = Path(__file__).resolve()
_RL_DIR = _THIS_FILE.parent
_WEBCLONE_DIR = _RL_DIR.parent
for _p in (str(_WEBCLONE_DIR), str(_RL_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from gpu_engine.policy_actions import compute_v22_action_valid_mask  # noqa: E402
from rl.v22_macro_transformer import (  # noqa: E402
    V22_ACTION_NAMES,
    V22_NUM_HEADS,
    V22_NUM_HEADS_RDOWN,
    V22_OBS_DIM,
    V22_OBS_DIM_WITH_ONE_DRIFT,
    V22_OBS_DIM_WITH_RAW_STEER,
    bernoulli_log_prob_and_entropy,
    build_v22_model,
    count_parameters,
    load_v22_state_dict_compat,
    model_config_dict,
)

# ---------------------------------------------------------------------------
# STRICT Scheme A Purity Guard
# ---------------------------------------------------------------------------
_SCHEME_A_FORBIDDEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"competitor[_\-]?intel", re.IGNORECASE),
    re.compile(r"omystico", re.IGNORECASE),
    re.compile(r"_top6_dataset", re.IGNORECASE),
    re.compile(r"ksv[\-_]ref[\-_]?", re.IGNORECASE),
    re.compile(r"v18_exp_shards", re.IGNORECASE),
    re.compile(r"pure[\-_]cpp20[\-_]cuda[\-_]native", re.IGNORECASE),
    re.compile(r"(?:^|[/\\_\-.])(?:id[=_\-]?)?(?:390|389|385)(?:$|[/\\_\-.])", re.IGNORECASE),
)


def is_scheme_a_clean(text: str) -> bool:
    """Return True iff `text` contains zero forbidden Scheme-A patterns."""
    norm = str(text).replace("\\", "/")
    return not any(p.search(norm) for p in _SCHEME_A_FORBIDDEN_PATTERNS)


def assert_scheme_a_path(path: str | Path, *, flag_name: str = "path") -> Path:
    """Fail-closed STRICT Scheme A path guard checking both raw and resolved paths."""
    raw_str = str(path)
    p = Path(path)
    resolved_str = str(p.resolve())
    if not is_scheme_a_clean(raw_str) or not is_scheme_a_clean(resolved_str):
        raise ValueError(f"STRICT Scheme A violation in {flag_name}: {raw_str!r}")
    return p


def validate_v22_scheme_a(args: argparse.Namespace) -> None:
    """Fail-closed STRICT Scheme A validator over all CLI arguments."""
    for key, val in vars(args).items():
        if val is None or isinstance(val, (bool, int, float)):
            continue
        if not is_scheme_a_clean(str(val)):
            raise ValueError(f"STRICT Scheme A violation in --{key.replace('_', '-')}: {val!r}")
    for path_key in ("init_from", "ref_pb_json", "go_explore_seed_json", "exit_feedback_dir", "teacher_ckpt", "raceline_json"):
        pval = getattr(args, path_key, "")
        if isinstance(pval, str) and pval.strip():
            assert_scheme_a_path(pval, flag_name=f"--{path_key.replace('_', '-')}")


# ---------------------------------------------------------------------------
# Progress CSV Schema (100% aligned with rl/training_gate.py)
# ---------------------------------------------------------------------------
PROGRESS_CSV_COLUMNS: tuple[str, ...] = (
    "round",
    "steps",
    "wall_s",
    "effective_sps",
    "round_sps",
    "arch",
    "key_mode",
    "env_backend",
    "det_dist_m",
    "peak_dist_m",
    "best_det_s",
    "best_sampled_s",
    "best_clean_s",
    "det_s",
    "sampled_s",
    "clean_s",
    "airborne_starts",
    "ep_ret_mean",
    "ep_len_mean",
    "policy_loss",
    "value_loss",
    "entropy",
    "ent_coef",
    "approx_kl",
    "clipfrac",
    "explained_variance",
    "sil_loss",
    "sil_pos_frac",
    "go_explore_buckets",
    "go_explore_resets",
    "lr",
    "act_pct_left",
    "act_pct_right",
    "act_pct_drift",
    "act_pct_nitro",
    "act_pct_exceed",
    "act_pct_sboost",
    "ent_h0",
    "ent_h1",
    "ent_h2",
    "ent_h3",
    "ent_h4",
    "ent_h5",
    "rollout_s",
    "gae_s",
    "ppo_s",
    "sil_s",
    "eval_s",
    "ckpt_s",
    "eval_wall_kmh",
    "eval_boost_pct",
    "eval_any_boost_pct",
    "eval_dual_pct",
    "eval_mini_pct",
    "ps2_frac",
    "one_drift_ps2_frac",
    "hi_spd_315_frac",
    "eval_top_kmh",
    "eval_avg_kmh",
    "eval_path_ratio",
)

PROGRESS_CSV_RDOWN_EXTRA_COLUMNS: tuple[str, ...] = (
    "act_pct_rdown_l",
    "act_pct_rdown_r",
    "ent_h6",
    "ent_h7",
)


# ---------------------------------------------------------------------------
# Pure-Time Reward + Exact Truncation GAE + Adaptive Entropy Math
# ---------------------------------------------------------------------------

def validate_reward_source(info: Mapping[str, Any], *, pure_time_reward: bool) -> str:
    """Make reward provenance explicit; reject an adapter scale silently mixed with fallback scale."""
    from_tail = bool(info.get("from_v22_tail", False))
    source = str(info.get("reward_source", "adapter" if from_tail else "fallback")).strip().lower()
    if source not in {"adapter", "fallback", "pure_time"}:
        raise ValueError(f"unknown reward_source={source!r}")
    if pure_time_reward and from_tail and source not in {"adapter", "pure_time"}:
        raise ValueError("adapter tail reward cannot be silently mixed with pure-time fallback")
    return source

def compute_pure_time_reward(
    prog_delta_m: torch.Tensor,
    done_codes: torch.Tensor,
    is_finish: torch.Tensor,
    is_fail: torch.Tensor,
    *,
    prog_reward_scale: float = 0.05,
    time_penalty: float = 0.045,
    finish_bonus: float = 50.0,
    fail_penalty: float = 5.0,
    rescue_penalty: float = 0.0,
    step_rescued: torch.Tensor | None = None,
    max_step_prog_m: float = 15.0,
    min_step_prog_m: float = -5.0,
) -> torch.Tensor:
    """Compute pure-time racing reward (zero hand-crafted drift/boost shaping).

    Formula:
        r = clamp(prog_delta_m, min_step_prog_m, max_step_prog_m) * prog_reward_scale
            - time_penalty
            + is_finish * finish_bonus
            - is_fail * fail_penalty
    """
    _ = done_codes  # preserved in signature for clarity / future extensions
    dp = torch.clamp(prog_delta_m.float(), min=float(min_step_prog_m), max=float(max_step_prog_m))
    fin = is_finish.float()
    fail = is_fail.float()
    rescue = torch.zeros_like(fail) if step_rescued is None else step_rescued.float()
    return (
        dp * float(prog_reward_scale) - float(time_penalty)
        + fin * float(finish_bonus) - fail * float(fail_penalty)
        - rescue * float(rescue_penalty)
    )


def bernoulli_log_prob_and_head_entropy(
    logits: torch.Tensor,
    actions: torch.Tensor,
    *,
    probs: torch.Tensor | None = None,
    valid_mask: torch.Tensor | None = None,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Single-pass strict-FP32 multi-head Bernoulli ``(log_prob [B], head_ent [B, H])`` with optional causal mask.

    Reuses ``F.logsigmoid(logits)`` / ``F.logsigmoid(-logits)`` (and caller-supplied ``probs``)
    to avoid redundant sigmoid/log passes in the rollout inner loop while matching
    ``bernoulli_log_prob_and_entropy`` with zero numerical drift.
    """
    lf = logits.float()
    af = actions.float()
    log_p1 = F.logsigmoid(lf)
    log_p0 = F.logsigmoid(-lf)
    log_p_head = af * log_p1 + (1.0 - af) * log_p0
    p = torch.sigmoid(lf) if probs is None else probs.float()
    head_ent = -(p * log_p1 + (1.0 - p) * log_p0)
    if valid_mask is not None:
        vm = valid_mask.to(device=lf.device, dtype=torch.float32)
        log_p_head = log_p_head * vm
        head_ent = head_ent * vm
    log_prob = log_p_head.sum(dim=-1)
    return log_prob, head_ent


@torch.no_grad()
def eval_sparse_final_values_fp32(
    model: nn.Module,
    final_obs_buf: torch.Tensor,
    dones_buf: torch.Tensor,
    *,
    chunk_size: int = 16384,
) -> tuple[torch.Tensor, int]:
    """Evaluate strict FP32 Critic values ONLY on sparse `done == 2` truncation rows.

    Args:
        model: Actor-Critic model exposing `.value(obs)` (strict FP32 Critic).
        final_obs_buf: `[T, B, 122]` float32 tensor storing terminal/truncation obs.
        dones_buf: `[T, B]` integer tensor (`0`=running, `1`=terminal, `2`=truncated).
        chunk_size: Maximum rows per Critic forward chunk.

    Returns:
        `(trunc_values [T, B] float32, num_trunc_rows)`.
    """
    t_len, b_len = dones_buf.shape
    trunc_values = torch.zeros((t_len, b_len), dtype=torch.float32, device=final_obs_buf.device)
    cut_mask = dones_buf == 2
    cut_idx = cut_mask.nonzero(as_tuple=False)
    n_cut = int(cut_idx.shape[0])
    if n_cut == 0:
        return trunc_values, 0

    flat_obs = final_obs_buf[cut_idx[:, 0], cut_idx[:, 1]]
    vals_out = torch.empty((n_cut,), dtype=torch.float32, device=final_obs_buf.device)
    step = max(1, int(chunk_size))
    for start in range(0, n_cut, step):
        end = min(n_cut, start + step)
        v_chunk = model.value(flat_obs[start:end]).float().reshape(-1)
        vals_out[start:end] = v_chunk
    trunc_values[cut_idx[:, 0], cut_idx[:, 1]] = vals_out
    return trunc_values, n_cut


def _forward_actor_only(
    model: nn.Module,
    obs: torch.Tensor,
    *,
    actor_fn: Callable[[torch.Tensor], torch.Tensor] | None = None,
) -> torch.Tensor:
    """Run Actor-only logits forward (skipping strict FP32 Critic trunk when supported)."""
    if actor_fn is not None:
        return actor_fn(obs)
    fn = getattr(model, "forward_actor_only", None)
    if callable(fn):
        return fn(obs)
    logits, _ = model(obs)
    return logits


def _forward_critic_only(
    model: nn.Module,
    obs: torch.Tensor,
    *,
    critic_fn: Callable[[torch.Tensor], torch.Tensor] | None = None,
) -> torch.Tensor:
    """Run strict FP32 Critic-only forward returning ``[B]`` float32."""
    if critic_fn is not None:
        return critic_fn(obs).float().reshape(-1)
    fn = getattr(model, "forward_critic_only", None)
    if callable(fn):
        return fn(obs).float().reshape(-1)
    return model.value(obs).float().reshape(-1)


@torch.no_grad()
def eval_batch_values_fp32(
    model: nn.Module,
    obs_flat: torch.Tensor,
    *,
    chunk_size: int = 32768,
    critic_fn: Callable[[torch.Tensor], torch.Tensor] | None = None,
    out: torch.Tensor | None = None,
) -> torch.Tensor:
    """Evaluate strict FP32 Critic values in large contiguous chunks (decoupled from rollout inner loop)."""
    n_rows = int(obs_flat.shape[0])
    dst = out if out is not None else torch.empty((n_rows,), dtype=torch.float32, device=obs_flat.device)
    if n_rows == 0:
        return dst
    step = max(1, int(chunk_size))
    for start in range(0, n_rows, step):
        end = min(n_rows, start + step)
        dst[start:end].copy_(_forward_critic_only(model, obs_flat[start:end], critic_fn=critic_fn))
    return dst



def bernoulli_kl_divergence(
    student_logits: torch.Tensor,
    teacher_logits: torch.Tensor,
) -> torch.Tensor:
    """Exact strict-FP32 per-head Bernoulli KL ``D_KL(student || teacher)`` matching ``student_logits`` shape.

    When student has 8 heads (with RDown_L/R) and teacher has 6 heads, computes KL over the shared
    first 6 heads and leaves extra heads ``6:8`` at 0.0 (unconstrained exploration on new heads).
    """
    ls = student_logits.float()
    lt = teacher_logits.detach().float()
    s_h = int(ls.shape[-1])
    t_h = int(lt.shape[-1])
    if s_h == t_h:
        ps = torch.sigmoid(ls)
        kl = ps * (F.logsigmoid(ls) - F.logsigmoid(lt)) + (1.0 - ps) * (F.logsigmoid(-ls) - F.logsigmoid(-lt))
        return kl.clamp_min(0.0)
    m = min(s_h, t_h)
    ls_m = ls[..., :m]
    lt_m = lt[..., :m]
    ps_m = torch.sigmoid(ls_m)
    kl_m = (ps_m * (F.logsigmoid(ls_m) - F.logsigmoid(lt_m)) + (1.0 - ps_m) * (F.logsigmoid(-ls_m) - F.logsigmoid(-lt_m))).clamp_min(0.0)
    if m == s_h:
        return kl_m
    pad = torch.zeros((*ls.shape[:-1], s_h - m), device=ls.device, dtype=torch.float32)
    return torch.cat((kl_m, pad), dim=-1)


def normalize_advantages(
    adv: torch.Tensor,
    *,
    std_floor: float = 0.05,
    eps: float = 1e-8,
) -> torch.Tensor:
    """Standardize advantages with a minimum std floor to prevent residual noise amplification."""
    af = adv.float()
    mean = af.mean()
    std = af.std(correction=0)
    floor = float(std_floor)
    if floor > 0.0:
        denom = torch.clamp(std, min=floor)
    else:
        denom = std + float(eps)
    return (af - mean) / denom


def parse_per_head_floats(spec: str, *, expected: int = V22_NUM_HEADS) -> list[float]:
    """Parse a comma-separated list of ``expected`` floats (e.g. ``'0.18,0.18,0.16,0.25,0.25,0.22'``)."""
    parts = [tok.strip() for tok in str(spec).split(",") if tok.strip()]
    if len(parts) != int(expected):
        raise ValueError(f"Expected {expected} comma-separated floats, got {len(parts)} from {spec!r}")
    vals = [float(x) for x in parts]
    if any(not math.isfinite(v) for v in vals):
        raise ValueError(f"Non-finite value in per-head spec: {spec!r}")
    return vals


def compute_head_target_entropies(
    start_targets: Sequence[float],
    end_targets: Sequence[float] | None,
    progress_frac: float,
) -> list[float]:
    """Linearly interpolate per-head target entropies across training progress ``[0, 1]``."""
    p = max(0.0, min(1.0, float(progress_frac)))
    if end_targets is None:
        return [float(x) for x in start_targets]
    return [float(s) + (float(e) - float(s)) * p for s, e in zip(start_targets, end_targets)]


def parse_eval_slot_temps(spec: str | Sequence[float] | None) -> tuple[float, ...]:
    """Parse stratified evaluation slot temperatures (e.g. ``'0.0,0.15,0.25,0.40'``).

    Slot 0 is ALWAYS enforced to ``0.0`` (strictly deterministic) so ``best_det_s`` is never polluted;
    slots beyond the configured list default to ``1.0`` (standard Bernoulli sampling).
    """
    if spec is None:
        return (0.0, 0.15, 0.25, 0.40)
    if isinstance(spec, str):
        raw = spec.strip()
        if not raw:
            return (0.0,)
        vals = [float(tok.strip()) for tok in raw.split(",") if tok.strip()]
    else:
        vals = [float(x) for x in spec]
    if not vals:
        return (0.0,)
    for v in vals:
        if (not math.isfinite(v)) or v < 0.0:
            raise ValueError(f"eval slot temperature must be finite and >= 0, got {v!r}")
    if vals[0] != 0.0:
        raise ValueError(f"Slot 0 eval temperature must be 0.0 (deterministic), got {vals[0]!r}")
    return tuple(vals)


def compute_teacher_kl_coef(
    base_coef: float,
    *,
    rel_round: int,
    critic_warmup_rounds: int = 0,
    anneal_rounds: int = 0,
    progress: float | None = None,
    smooth: bool = False,
) -> float:
    """Compute effective teacher KL anchoring weight for 1-indexed ``rel_round = round_idx - start_round``.

    - During Critic warmup (``rel_round <= critic_warmup_rounds``): returns ``0.0`` without
      consuming any annealing budget (Actor is frozen during warmup).
    - After Critic warmup, let ``joint_round = rel_round - critic_warmup_rounds - 1`` (0-indexed):
      - ``anneal_rounds <= 0``: keeps constant ``base_coef`` (100% backward compatible).
      - ``joint_round >= anneal_rounds``: returns ``0.0`` so caller switches to ``ppo_loss_fn_no_teacher``.
    - Otherwise: cosine ramp-up/ramp-down envelope, continuous at warmup and at zero.
    """
    base = float(base_coef)
    if base <= 0.0:
        return 0.0
    warmup = max(0, int(critic_warmup_rounds))
    rel = int(rel_round)
    if rel <= warmup:
        return 0.0
    anneal = max(0, int(anneal_rounds))
    if anneal <= 0:
        return base
    joint_round = max(0, rel - warmup - 1)
    if not smooth:
        if joint_round >= anneal:
            return 0.0
        return float(base * (1.0 - float(joint_round) / float(anneal)))
    phase = float(progress) if progress is not None else float(joint_round) / float(max(1, anneal))
    phase = max(0.0, min(1.0, phase))
    # Smooth zero-slope endpoints; retain a useful plateau for short schedules.
    envelope = 0.0 if phase <= 0.0 or phase >= 1.0 else math.sin(math.pi * phase) ** 2
    return float(base * envelope)


def assert_rollout_policy_parity(
    old_logp: torch.Tensor, new_logp: torch.Tensor,
    old_value: torch.Tensor, new_value: torch.Tensor,
    *, logp_tol: float = 1e-5, value_tol: float = 1e-4,
) -> None:
    """Assert unchanged model+normalizer reproduces rollout log-probs and values."""
    if not torch.allclose(old_logp.float(), new_logp.float(), atol=logp_tol, rtol=0.0):
        raise AssertionError(f"rollout log_prob drift exceeds {logp_tol:g}")
    if not torch.allclose(old_value.float(), new_value.float(), atol=value_tol, rtol=0.0):
        raise AssertionError(f"rollout value drift exceeds {value_tol:g}")


def detect_rollout_distribution_drift(
    obs: torch.Tensor, values: torch.Tensor, *,
    reference_mean: torch.Tensor | None = None,
    reference_std: torch.Tensor | None = None,
    reference_value_median: float | None = None,
    value_std: float | None = None,
    obs_sigma_thresh: float = 1.5,
    value_sigma_thresh: float = 1.5,
) -> tuple[bool, float, float]:
    """Detect bulk (>1.5-sigma p90 obs or >1.5-sigma Critic) shifts for hot-start guards."""
    m = obs.detach().float().mean(dim=0)
    vmed = float(values.detach().float().median().item())
    if reference_mean is None or reference_std is None or reference_value_median is None:
        return False, 0.0, 0.0
    per_dim_z = (m - reference_mean.float()).abs() / reference_std.float().clamp_min(1e-6)
    obs_sigma = float(torch.quantile(per_dim_z, 0.90).item()) if per_dim_z.numel() > 1 else float(per_dim_z.max().item())
    vs = max(1e-6, float(value_std if value_std is not None else values.detach().float().std(unbiased=False).item()))
    value_sigma = abs(vmed - float(reference_value_median)) / vs
    return bool(obs_sigma > float(obs_sigma_thresh) or value_sigma > float(value_sigma_thresh)), obs_sigma, value_sigma


class StageTimer:
    """Non-blocking stage timer: CUDA events measure device time; CPU uses perf_counter."""
    def __init__(self, device: torch.device) -> None:
        self.device = device
        self.start_event = torch.cuda.Event(enable_timing=True) if device.type == "cuda" else None
        self.end_event = torch.cuda.Event(enable_timing=True) if device.type == "cuda" else None
        self.started = 0.0
        self.elapsed = 0.0

    def start(self) -> None:
        if self.start_event is not None:
            self.start_event.record()
        else:
            self.started = time.perf_counter()

    def stop(self) -> None:
        if self.end_event is not None:
            self.end_event.record()
        else:
            self.elapsed = time.perf_counter() - self.started

    def seconds(self) -> float:
        if self.start_event is not None and self.end_event is not None:
            self.end_event.synchronize()
            self.elapsed = float(self.start_event.elapsed_time(self.end_event)) / 1000.0
        return self.elapsed


def make_ppo_loss_step(
    *,
    autocast_type: str,
    use_bf16: bool,
    clip_eps: float,
    clip_vloss: bool,
    vf_coef: float,
    normalize_adv_in_mb: bool,
    adv_std_floor: float,
    mask_invalid_entropy: bool,
    sboost_protect_nitro_ms: float,
    use_per_head_ent: bool,
    is_ar6: bool,
    has_teacher: bool,
    teacher_kl_coef: float,
    num_heads: int,
    key_mode: str = "direct",
    sboost_dual_rlink_ms: float = 0.0,
    critic_only: bool = False,
) -> Callable[..., tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]]:
    """Build a static-branch-hoisted PPO minibatch loss step so ``torch.compile`` hits 100% of runs.

    Hoists all static configuration switches (``is_ar6``, ``has_teacher``, ``mask_invalid_entropy``,
    ``use_per_head_ent``, ``normalize_adv_in_mb``, ``clip_vloss``, ``critic_only``, ``use_bf16``)
    into closure constants outside the compiled graph — ensuring ``--compile`` stays active even
    when ``--teacher-ckpt`` or ``--head-mode ar6`` is enabled!
    """
    c_autocast = str(autocast_type)
    c_bf16 = bool(use_bf16)
    c_clip_eps = float(clip_eps)
    c_clip_vloss = bool(clip_vloss)
    c_vf_coef = float(vf_coef)
    c_norm_adv = bool(normalize_adv_in_mb)
    c_std_floor = float(adv_std_floor)
    c_use_floor = c_norm_adv and (c_std_floor > 0.0)
    c_mask_ent = bool(mask_invalid_entropy)
    c_sboost_prot = float(sboost_protect_nitro_ms)
    c_sboost_dual_rlink = float(sboost_dual_rlink_ms)
    c_per_head = bool(use_per_head_ent)
    c_ar6 = bool(is_ar6)
    c_teacher = bool(has_teacher) and (float(teacher_kl_coef) > 0.0)
    c_tkl_coef = float(teacher_kl_coef)
    c_num_heads = int(num_heads)
    c_key_mode = str(key_mode)
    c_critic_only = bool(critic_only)

    if c_critic_only:
        def _step_critic_only(
            model: nn.Module,
            mb_obs: torch.Tensor,
            mb_act: torch.Tensor,
            mb_old_logp: torch.Tensor,
            mb_old_val: torch.Tensor,
            mb_adv: torch.Tensor,
            mb_ret: torch.Tensor,
            ent_coef: float,
            ent_coef_vec: torch.Tensor | None,
            teacher_logits: torch.Tensor | None,
            teacher_kl_coef_eff: float | torch.Tensor = c_tkl_coef,
        ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
            _ = (mb_act, mb_old_logp, mb_adv, ent_coef, ent_coef_vec, teacher_logits, teacher_kl_coef_eff)
            with torch.amp.autocast(device_type=c_autocast, dtype=torch.bfloat16, enabled=c_bf16):
                new_val = _forward_critic_only(model, mb_obs)
            new_val_f = new_val.float()
            if c_clip_vloss:
                v_clipped = mb_old_val + torch.clamp(new_val_f - mb_old_val, -c_clip_eps, c_clip_eps)
                vf_loss = 0.5 * torch.maximum((new_val_f - mb_ret) ** 2, (v_clipped - mb_ret) ** 2).mean()
            else:
                vf_loss = 0.5 * ((new_val_f - mb_ret) ** 2).mean()
            loss = c_vf_coef * vf_loss
            zero = torch.zeros((), dtype=torch.float32, device=mb_obs.device)
            return loss, zero, vf_loss.detach(), zero, zero, zero

        return _step_critic_only

    def _step_full(
        model: nn.Module,
        mb_obs: torch.Tensor,
        mb_act: torch.Tensor,
        mb_old_logp: torch.Tensor,
        mb_old_val: torch.Tensor,
        mb_adv: torch.Tensor,
        mb_ret: torch.Tensor,
        ent_coef: float,
        ent_coef_vec: torch.Tensor | None,
        teacher_logits: torch.Tensor | None,
        teacher_kl_coef_eff: float | torch.Tensor = c_tkl_coef,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        if c_norm_adv:
            if c_use_floor:
                mb_adv_norm = normalize_advantages(mb_adv, std_floor=c_std_floor)
            else:
                mb_adv_norm = (mb_adv - mb_adv.mean()) / (mb_adv.std(correction=0) + 1e-8)
        else:
            mb_adv_norm = mb_adv

        if c_mask_ent:
            valid_mask = compute_v22_action_valid_mask(
                mb_obs,
                key_mode=c_key_mode,
                num_heads=c_num_heads,
                sboost_protect_nitro_ms=c_sboost_prot,
                sboost_dual_rlink_ms=c_sboost_dual_rlink,
                actions=mb_act,
            )
            mb_act_eff = mb_act.float() * valid_mask
        else:
            valid_mask = None
            mb_act_eff = mb_act

        with torch.amp.autocast(device_type=c_autocast, dtype=torch.bfloat16, enabled=c_bf16):
            if c_ar6:
                new_logp, _total_ent, new_val, head_ent, new_logits = model.evaluate_actions(
                    mb_obs,
                    mb_act_eff,
                    use_bf16=c_bf16,
                    valid_mask=valid_mask,
                )
            else:
                new_logits, new_val = model(mb_obs)

        if not c_ar6:
            new_logp, head_ent = bernoulli_log_prob_and_head_entropy(
                new_logits, mb_act_eff, valid_mask=valid_mask
            )
        log_ratio = new_logp - mb_old_logp
        ratio = torch.exp(torch.clamp(log_ratio, -20.0, 20.0))

        pg1 = -mb_adv_norm * ratio
        pg2 = -mb_adv_norm * torch.clamp(ratio, 1.0 - c_clip_eps, 1.0 + c_clip_eps)
        pg_loss = torch.maximum(pg1, pg2).mean()

        new_val_f = new_val.float()
        if c_clip_vloss:
            v_clipped = mb_old_val + torch.clamp(new_val_f - mb_old_val, -c_clip_eps, c_clip_eps)
            vf_loss = 0.5 * torch.maximum((new_val_f - mb_ret) ** 2, (v_clipped - mb_ret) ** 2).mean()
        else:
            vf_loss = 0.5 * ((new_val_f - mb_ret) ** 2).mean()

        eff_head_ent = head_ent * valid_mask if (c_mask_ent and valid_mask is not None) else head_ent

        if c_mask_ent and valid_mask is not None:
            valid_cnt = valid_mask.sum(dim=0)
            ent_mean = torch.where(
                valid_cnt > 0.0,
                eff_head_ent.sum(dim=0) / valid_cnt.clamp_min(1.0),
                torch.zeros_like(valid_cnt),
            ).sum()
        else:
            ent_mean = eff_head_ent.sum(dim=-1).mean()
        if c_mask_ent and valid_mask is not None:
            head_valid_frac = (valid_cnt / float(valid_mask.shape[0])).clamp_min(0.05)
            bonus_head_ent = eff_head_ent / head_valid_frac.unsqueeze(0)
        else:
            bonus_head_ent = eff_head_ent
        if c_per_head and ent_coef_vec is not None:
            ent_bonus = (bonus_head_ent * ent_coef_vec.unsqueeze(0)).sum(dim=-1).mean()
        else:
            ent_bonus = ent_coef * bonus_head_ent.sum(dim=-1).mean()

        loss = pg_loss + c_vf_coef * vf_loss - ent_bonus

        if c_teacher and teacher_logits is not None:
            t_kl = bernoulli_kl_divergence(new_logits, teacher_logits)
            if c_mask_ent and valid_mask is not None:
                t_kl = t_kl * valid_mask
            loss = loss + teacher_kl_coef_eff * t_kl.sum(dim=-1).mean()

        with torch.no_grad():
            approx_kl = ((ratio - 1.0) - log_ratio).mean()
            clipfrac = ((ratio - 1.0).abs() > c_clip_eps).float().mean()
        return loss, pg_loss.detach(), vf_loss.detach(), ent_mean.detach(), approx_kl.detach(), clipfrac.detach()

    return _step_full


def _ppo_loss_step(
    model: nn.Module,
    mb_obs: torch.Tensor,
    mb_act: torch.Tensor,
    mb_old_logp: torch.Tensor,
    mb_old_val: torch.Tensor,
    mb_adv: torch.Tensor,
    mb_ret: torch.Tensor,
    *,
    autocast_type: str,
    use_bf16: bool,
    clip_eps: float,
    clip_vloss: bool,
    vf_coef: float,
    ent_coef: float,
    normalize_adv_in_mb: bool = True,
    adv_std_floor: float = 0.0,
    mask_invalid_entropy: bool = False,
    sboost_protect_nitro_ms: float = 250.0,
    sboost_dual_rlink_ms: float = 0.0,
    key_mode: str = "direct",
    ent_coef_vec: torch.Tensor | None = None,
    teacher_logits: torch.Tensor | None = None,
    teacher_kl_coef: float = 0.0,
    critic_only: bool = False,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """Single PPO minibatch forward + strict FP32 Bernoulli/AR6/Critic loss (compilable as 1 fused graph)."""
    if critic_only:
        with torch.amp.autocast(device_type=autocast_type, dtype=torch.bfloat16, enabled=use_bf16):
            new_val = _forward_critic_only(model, mb_obs)
        new_val_f = new_val.float()
        if clip_vloss:
            v_clipped = mb_old_val + torch.clamp(new_val_f - mb_old_val, -clip_eps, clip_eps)
            v_loss_unclipped = (new_val_f - mb_ret) ** 2
            v_loss_clipped = (v_clipped - mb_ret) ** 2
            vf_loss = 0.5 * torch.maximum(v_loss_unclipped, v_loss_clipped).mean()
        else:
            vf_loss = 0.5 * ((new_val_f - mb_ret) ** 2).mean()
        loss = vf_coef * vf_loss
        zero = torch.zeros((), dtype=torch.float32, device=mb_obs.device)
        return loss, zero, vf_loss.detach(), zero, zero, zero

    if normalize_adv_in_mb:
        if float(adv_std_floor) > 0.0:
            mb_adv_norm = normalize_advantages(mb_adv, std_floor=float(adv_std_floor))
        else:
            mb_adv_norm = (mb_adv - mb_adv.mean()) / (mb_adv.std(correction=0) + 1e-8)
    else:
        mb_adv_norm = mb_adv

    valid_mask: torch.Tensor | None = None
    if mask_invalid_entropy:
        valid_mask = compute_v22_action_valid_mask(
            mb_obs,
            key_mode=key_mode,
            num_heads=int(mb_act.shape[-1]),
            sboost_protect_nitro_ms=sboost_protect_nitro_ms,
            sboost_dual_rlink_ms=sboost_dual_rlink_ms,
            actions=mb_act,
        )
        mb_act_eff = mb_act.float() * valid_mask
    else:
        mb_act_eff = mb_act

    is_ar6 = getattr(getattr(model, "_orig_mod", model), "head_mode", "independent") == "ar6"
    with torch.amp.autocast(device_type=autocast_type, dtype=torch.bfloat16, enabled=use_bf16):
        if is_ar6:
            new_logp, _total_ent, new_val, head_ent, new_logits = model.evaluate_actions(
                mb_obs,
                mb_act_eff,
                use_bf16=use_bf16,
                valid_mask=valid_mask,
            )
        else:
            new_logits, new_val = model(mb_obs)

    # Strict FP32 log-prob, ratio, KL, policy & value losses
    if not is_ar6:
        new_logp, head_ent = bernoulli_log_prob_and_head_entropy(
            new_logits, mb_act_eff, valid_mask=valid_mask
        )
    log_ratio = new_logp - mb_old_logp
    ratio = torch.exp(torch.clamp(log_ratio, -20.0, 20.0))

    pg1 = -mb_adv_norm * ratio
    pg2 = -mb_adv_norm * torch.clamp(ratio, 1.0 - clip_eps, 1.0 + clip_eps)
    pg_loss = torch.maximum(pg1, pg2).mean()

    new_val_f = new_val.float()
    if clip_vloss:
        v_clipped = mb_old_val + torch.clamp(new_val_f - mb_old_val, -clip_eps, clip_eps)
        v_loss_unclipped = (new_val_f - mb_ret) ** 2
        v_loss_clipped = (v_clipped - mb_ret) ** 2
        vf_loss = 0.5 * torch.maximum(v_loss_unclipped, v_loss_clipped).mean()
    else:
        vf_loss = 0.5 * ((new_val_f - mb_ret) ** 2).mean()

    eff_head_ent = head_ent * valid_mask if valid_mask is not None else head_ent

    if valid_mask is not None:
        valid_cnt = valid_mask.sum(dim=0)
        ent_mean = torch.where(
            valid_cnt > 0.0,
            eff_head_ent.sum(dim=0) / valid_cnt.clamp_min(1.0),
            torch.zeros_like(valid_cnt),
        ).sum()
    else:
        ent_mean = eff_head_ent.sum(dim=-1).mean()
    if mask_invalid_entropy and valid_mask is not None:
        head_valid_frac = (valid_cnt / float(valid_mask.shape[0])).clamp_min(0.05)
        bonus_head_ent = eff_head_ent / head_valid_frac.unsqueeze(0)
    else:
        bonus_head_ent = eff_head_ent
    if ent_coef_vec is not None:
        ent_bonus = (bonus_head_ent * ent_coef_vec.to(device=eff_head_ent.device, dtype=torch.float32).unsqueeze(0)).sum(dim=-1).mean()
    else:
        ent_bonus = ent_coef * bonus_head_ent.sum(dim=-1).mean()

    loss = pg_loss + vf_coef * vf_loss - ent_bonus

    if teacher_logits is not None and float(teacher_kl_coef) > 0.0:
        t_kl = bernoulli_kl_divergence(new_logits, teacher_logits)
        if valid_mask is not None:
            t_kl = t_kl * valid_mask
        loss = loss + float(teacher_kl_coef) * t_kl.sum(dim=-1).mean()

    with torch.no_grad():
        approx_kl = ((ratio - 1.0) - log_ratio).mean()
        clipfrac = ((ratio - 1.0).abs() > clip_eps).float().mean()
    return loss, pg_loss.detach(), vf_loss.detach(), ent_mean.detach(), approx_kl.detach(), clipfrac.detach()


@torch.no_grad()
def compute_discounted_returns(rewards: torch.Tensor, gamma: float) -> torch.Tensor:
    """Vectorized discounted Monte Carlo returns ``G_t = r_t + gamma * G_{t+1}`` in ``O(log2 N)`` ops (zero ``.item()``)."""
    r = rewards.detach().float().reshape(-1)
    n = int(r.shape[0])
    if n <= 1 or float(gamma) == 0.0:
        return r.clone()
    out = r.clone()
    g = float(gamma)
    stride = 1
    while stride < n:
        g_pow = g ** stride
        scaled = out[stride:] * g_pow
        out[:-stride].add_(scaled)
        stride <<= 1
    return out


@torch.no_grad()
def _compute_gae_with_truncation_pytorch(
    rewards: torch.Tensor,
    values: torch.Tensor,
    dones: torch.Tensor,
    next_value: torch.Tensor,
    *,
    trunc_values: torch.Tensor | None = None,
    gamma: float = 0.998,
    gae_lambda: float = 0.95,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Pure-PyTorch reference GAE(lambda) with `done == 2` truncation bootstrap."""
    t_len, b_len = rewards.shape
    rewards_f = rewards.float()
    values_f = values.float()
    next_v_f = next_value.float().reshape(b_len)
    if trunc_values is None:
        trunc_v_f = torch.zeros_like(values_f)
    else:
        trunc_v_f = trunc_values.float()

    advantages = torch.empty((t_len, b_len), dtype=torch.float32, device=rewards.device)
    last_gae = torch.zeros((b_len,), dtype=torch.float32, device=rewards.device)
    g = float(gamma)
    gl = g * float(gae_lambda)

    for t in range(t_len - 1, -1, -1):
        d_t = dones[t]
        is_running = (d_t == 0).float()
        is_trunc = (d_t == 2).float()
        next_v = values_f[t + 1] if (t + 1) < t_len else next_v_f
        boot_v = is_running * next_v + is_trunc * trunc_v_f[t]
        delta = rewards_f[t] + g * boot_v - values_f[t]
        last_gae = delta + gl * is_running * last_gae
        advantages[t] = last_gae

    returns = advantages + values_f
    return advantages, returns


@torch.no_grad()
def compute_gae_with_truncation(
    rewards: torch.Tensor,
    values: torch.Tensor,
    dones: torch.Tensor,
    next_value: torch.Tensor,
    *,
    trunc_values: torch.Tensor | None = None,
    gamma: float = 0.998,
    gae_lambda: float = 0.95,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Exact GAE(lambda) with `done == 2` `final_obs` truncation bootstrap and zero cross-episode leak.

    Uses a 1-launch fused Triton reverse-scan kernel on CUDA when Triton is available, and falls back
    cleanly to the bit-equivalent PyTorch implementation on CPU or when Triton is unavailable.

    Done code semantics:
      - `done == 0`: continuing transition -> bootstrap `V(s_{t+1})` and carry `gae_{t+1}`.
      - `done == 1`: natural terminal (finish / fail) -> bootstrap `0`, reset `gae` carry.
      - `done == 2`: time-limit truncation -> bootstrap `V(final_obs_t)`, reset `gae` carry
                     so the auto-reset post-truncation episode at `t+1` NEVER leaks into `t`.
    """
    t_len, b_len = rewards.shape
    if (
        rewards.is_cuda
        and _TRITON_GAE_AVAILABLE
        and _gae_with_truncation_triton_kernel is not None
        and t_len > 0
        and b_len > 0
    ):
        dev = rewards.device
        rew_c = rewards.detach().to(device=dev, dtype=torch.float32).contiguous()
        val_c = values.detach().to(device=dev, dtype=torch.float32).contiguous()
        done_c = dones.detach().to(device=dev, dtype=torch.int8).contiguous()
        next_v_c = next_value.detach().to(device=dev, dtype=torch.float32).reshape(b_len).contiguous()
        has_trunc = trunc_values is not None
        trunc_c = (
            trunc_values.detach().to(device=dev, dtype=torch.float32).contiguous()
            if trunc_values is not None
            else val_c
        )
        adv = torch.empty((t_len, b_len), dtype=torch.float32, device=dev)
        ret = torch.empty((t_len, b_len), dtype=torch.float32, device=dev)
        blk = 128
        grid = ((b_len + blk - 1) // blk,)
        g = float(gamma)
        gl = g * float(gae_lambda)
        _gae_with_truncation_triton_kernel[grid](
            rew_c,
            val_c,
            done_c,
            next_v_c,
            trunc_c,
            adv,
            ret,
            rew_c.stride(0),
            rew_c.stride(1),
            int(t_len),
            int(b_len),
            g,
            gl,
            HAS_TRUNC=has_trunc,
            BLOCK_B=blk,
        )
        return adv, ret

    return _compute_gae_with_truncation_pytorch(
        rewards,
        values,
        dones,
        next_value,
        trunc_values=trunc_values,
        gamma=gamma,
        gae_lambda=gae_lambda,
    )


def update_adaptive_entropy_coef(
    ent_coef: float,
    mean_entropy: float,
    *,
    target_entropy: float,
    ent_min_coef: float = 0.001,
    ent_max_coef: float = 0.08,
    ent_lr: float = 0.05,
) -> float:
    """Update entropy regularization coefficient in log-space toward `target_entropy`.

    - If `target_entropy <= 0`, adaptive scaling is disabled and `ent_coef` is returned unchanged.
    - When `mean_entropy < target_entropy`, increases `ent_coef` (prevents premature policy collapse).
    - When `mean_entropy > target_entropy`, decreases `ent_coef` (sharpens convergence).
    """
    cur = float(ent_coef)
    if target_entropy <= 0.0 or not math.isfinite(mean_entropy):
        return max(float(ent_min_coef), min(float(ent_max_coef), cur))
    err = max(-2.0, min(2.0, float(target_entropy) - float(mean_entropy)))
    updated = cur * math.exp(float(ent_lr) * err)
    return max(float(ent_min_coef), min(float(ent_max_coef), updated))


def update_per_head_entropy_coefs(
    ent_coef_vec: Sequence[float],
    mean_head_entropy: Sequence[float],
    *,
    target_entropies: Sequence[float],
    valid_counts: Sequence[float] | None = None,
    ent_min_coef: float = 0.0005,
    ent_max_coef: float = 0.08,
    ent_lr: float = 0.05,
) -> list[float]:
    """Independently update 6-head adaptive entropy temperatures ``ent_coef_vec (6,)`` in log-space.

    When ``valid_counts`` is supplied (e.g. under ``--mask-invalid-entropy``), any head with
    ``valid_counts[k] <= 0`` keeps its previous temperature untouched so empty windows never
    corrupt temperature adaptation.
    """
    out: list[float] = []
    for k in range(len(ent_coef_vec)):
        cur = float(ent_coef_vec[k])
        if valid_counts is not None and k < len(valid_counts) and float(valid_counts[k]) <= 0.0:
            out.append(max(float(ent_min_coef), min(float(ent_max_coef), cur)))
            continue
        tgt = float(target_entropies[k]) if k < len(target_entropies) else 0.0
        ent_k = float(mean_head_entropy[k]) if k < len(mean_head_entropy) else float("nan")
        out.append(
            update_adaptive_entropy_coef(
                cur,
                ent_k,
                target_entropy=tgt,
                ent_min_coef=ent_min_coef,
                ent_max_coef=ent_max_coef,
                ent_lr=ent_lr,
            )
        )
    return out


def compute_explained_variance(y_pred: torch.Tensor, y_true: torch.Tensor) -> float:
    """Compute `1 - Var(y_true - y_pred) / Var(y_true)` safely in FP32."""
    yp = y_pred.detach().float().reshape(-1)
    yt = y_true.detach().float().reshape(-1)
    var_y = torch.var(yt, unbiased=False)
    if float(var_y.item()) < 1e-12:
        return 0.0
    ev = 1.0 - torch.var(yt - yp, unbiased=False) / var_y
    val = float(ev.item())
    return val if math.isfinite(val) else 0.0


def make_adam_optimizer(
    params: Any,
    *,
    lr: float,
    eps: float = 1e-5,
    weight_decay: float = 0.0,
    device: torch.device,
) -> torch.optim.Adam:
    """Construct fused Adam on CUDA and standard Adam on CPU."""
    kwargs: dict[str, Any] = {"lr": float(lr), "eps": float(eps), "weight_decay": float(weight_decay)}
    if device.type == "cuda":
        kwargs["fused"] = True
    try:
        return torch.optim.Adam(params, **kwargs)
    except TypeError:
        kwargs.pop("fused", None)
        return torch.optim.Adam(params, **kwargs)


# ---------------------------------------------------------------------------
# Go-Explore Mid-Track Elite Snapshot Bank (STRICT Scheme A — Self-Produced Only)
# ---------------------------------------------------------------------------

@dataclass
class _GoExploreEntry:
    bucket: int
    progress_frac: float
    dist_m: float
    score: float
    snapshot: Any
    step_idx: int
    source_tag: str
    zero_heavy_slam: bool = True
    eval_round: int = 0
    ppo_round: int = 0


def compute_go_explore_bucket_score(
    dist_m: float,
    elapsed_s: float,
    *,
    nominal_speed_mps: float = 75.0,
) -> float:
    """Pace-normalized Go-Explore bucket score (higher = strictly faster car at equivalent progress).

    Equals ``-elapsed_s + dist_m / nominal_speed_mps``, i.e. negative projected time to a common
    reference mark. Prevents a slower car near the tail of a bucket from overwriting a faster car
    near the head of the same bucket.
    """
    return -float(elapsed_s) + (float(dist_m) / max(1.0, float(nominal_speed_mps)))


class V22GoExploreBank:
    """Mid-track elite snapshot bank populated strictly from the agent's own rollouts/evals.

    Buckets track progress `[min_progress, max_progress]` into `num_buckets` cells.
    At reset / round start, resets a fraction `go_explore_frac` of envs into diverse
    populated mid-track cells so PPO can master late-track hairpins & S-curves without
    spending 95% of samples re-driving Turn 1.

    V22.4 WeakSpots dynamic weighting (aligned with upstream `weak-spots.ts`, zero reward distortion):
      - Tracks per-bucket time lost (`bucket_loss`) and bucket visits (`bucket_visits`) with
        `PRIOR_VISITS` smoothing and exponential halving every `HALVE_EVERY_VISITS` visits.
      - When `weak_weighted=True` and loss statistics exist, samples populated bucket `b` in
        proportion to the weakness of its 1..2 buckets ahead (`~100m-380m` lead-in window)
        plus a guaranteed `FLOOR_SHARE` (15%) uniform full-track floor.
    """

    KMH_PER_SECOND_LOST: float = 110.0
    FAILURE_SECONDS: float = 3.0
    RESCUE_SECONDS: float = 2.0
    PRIOR_VISITS: float = 4.0
    HALVE_EVERY_VISITS: int = 4096
    FLOOR_SHARE: float = 0.15

    def __init__(
        self,
        *,
        num_buckets: int = 20,
        min_progress: float = 0.05,
        max_progress: float = 0.92,
        seed: int = 2201,
    ) -> None:
        self.num_buckets = max(1, int(num_buckets))
        self.min_progress = float(min_progress)
        self.max_progress = float(max_progress)
        self.entries: dict[int, _GoExploreEntry] = {}
        self.eval_round = 0
        self.ppo_round = 0
        self.rng = np.random.default_rng(int(seed))
        self.total_captures: int = 0
        self.total_resets: int = 0
        self.bucket_loss = np.zeros((self.num_buckets,), dtype=np.float64)
        self.bucket_visits = np.zeros((self.num_buckets,), dtype=np.float64)
        self._visits_since_halved: float = 0.0
        self._merged_dirty: bool = True
        self._merged_snap: dict[str, Any] | None = None
        self._merged_bucket_rows: dict[int, int] = {}

    def bucket_score(self, bucket: int) -> float:
        """Smoothed seconds lost per visit for `bucket`."""
        b = int(bucket)
        if b < 0 or b >= self.num_buckets:
            return 0.0
        return float(self.bucket_loss[b] / (self.bucket_visits[b] + self.PRIOR_VISITS))

    def record_rollout_weakness(
        self,
        visits_per_bucket: Sequence[float] | np.ndarray,
        loss_per_bucket: Sequence[float] | np.ndarray,
    ) -> None:
        """Accumulate per-bucket visits & time-loss from a completed rollout with exponential decay."""
        v = np.asarray(visits_per_bucket, dtype=np.float64).reshape(-1)
        l = np.asarray(loss_per_bucket, dtype=np.float64).reshape(-1)
        n = min(self.num_buckets, int(v.shape[0]), int(l.shape[0]))
        if n <= 0:
            return
        v_clean = np.where(np.isfinite(v[:n]) & (v[:n] > 0.0), v[:n], 0.0)
        l_clean = np.where(np.isfinite(l[:n]) & (l[:n] > 0.0), l[:n], 0.0)
        self.bucket_visits[:n] += v_clean
        self.bucket_loss[:n] += l_clean
        self._visits_since_halved += float(v_clean.sum())
        halve_thresh = float(self.HALVE_EVERY_VISITS)
        if halve_thresh > 0.0 and self._visits_since_halved >= halve_thresh:
            n_halves = int(self._visits_since_halved // halve_thresh)
            decay = 0.5 ** min(n_halves, 60)
            self.bucket_visits *= decay
            self.bucket_loss *= decay
            self._visits_since_halved -= float(n_halves) * halve_thresh

    def bucket_sampling_probs(
        self,
        bucket_keys: Sequence[int] | None = None,
        *,
        weak_weighted: bool = True,
    ) -> np.ndarray:
        """Compute sampling probabilities over `bucket_keys` (1..2 buckets ahead WeakSpots + 15% uniform floor)."""
        keys = sorted(self.entries.keys()) if bucket_keys is None else [int(k) for k in bucket_keys]
        n_k = len(keys)
        if n_k == 0:
            return np.zeros((0,), dtype=np.float64)
        uniform = np.full((n_k,), 1.0 / float(n_k), dtype=np.float64)
        if not weak_weighted:
            return uniform
        raw = np.zeros((n_k,), dtype=np.float64)
        for idx, b in enumerate(keys):
            entry = self.entries.get(int(b))
            # Cold-start snapshots with heavy slams remain a uniform fallback,
            # but must not become weak-spot targets themselves.
            if entry is not None and not entry.zero_heavy_slam:
                continue
            ahead_score = 0.0
            for step_ahead in (1, 2):
                tb = b + step_ahead
                if 0 <= tb < self.num_buckets:
                    ahead_score += self.bucket_score(tb)
            raw[idx] = ahead_score
        # Weakness scores are seconds lost per visit; cold-start outliers can
        # otherwise dominate sampling. Keep each bucket's amplification <=4.
        raw = np.minimum(raw, 4.0)
        raw_sum = float(raw.sum())
        if not math.isfinite(raw_sum) or raw_sum <= 1e-9:
            return uniform
        floor_share = max(0.0, min(1.0, float(self.FLOOR_SHARE)))
        probs = (1.0 - floor_share) * (raw / raw_sum) + (floor_share / float(n_k))
        probs /= float(probs.sum())
        return probs

    def weak_summary(self, top: int = 3) -> str:
        """Return compact top-K weak bucket summary (e.g. `'b11:1.42,b14:1.18'`)."""
        k = int(top)
        if k <= 0:
            return ""
        ranked = [
            (b, self.bucket_score(b))
            for b in range(self.num_buckets)
            if self.bucket_score(b) > 0.005
        ]
        ranked.sort(key=lambda item: item[1], reverse=True)
        return ",".join(f"b{b}:{sc:.2f}" for b, sc in ranked[:k])

    def bucket_for_progress(self, progress_frac: float) -> int | None:
        p = float(progress_frac)
        if not math.isfinite(p) or p < self.min_progress or p > self.max_progress:
            return None
        span = max(1e-6, self.max_progress - self.min_progress)
        idx = int(((p - self.min_progress) / span) * self.num_buckets)
        return max(0, min(self.num_buckets - 1, idx))

    def maybe_record(
        self,
        *,
        progress_frac: float,
        dist_m: float,
        score: float,
        snapshot: Any,
        step_idx: int,
        source_tag: str = "self_eval",
        zero_heavy_slam: bool = True,
        eval_round: int | None = None,
        ppo_round: int | None = None,
    ) -> bool:
        if snapshot is None:
            return False
        b = self.bucket_for_progress(progress_frac)
        if b is None:
            return False
        cur = self.entries.get(b)
        new_clean = bool(zero_heavy_slam)
        if cur is None or (new_clean, float(score)) > (bool(cur.zero_heavy_slam), float(cur.score)):
            self.entries[b] = _GoExploreEntry(
                bucket=b,
                progress_frac=float(progress_frac),
                dist_m=float(dist_m),
                score=float(score),
                snapshot=snapshot,
                step_idx=int(step_idx),
                source_tag=str(source_tag),
                zero_heavy_slam=new_clean,
                eval_round=self.eval_round if eval_round is None else int(eval_round),
                ppo_round=self.ppo_round if ppo_round is None else int(ppo_round),
            )
            self.total_captures += 1
            self._merged_dirty = True
            return True
        return False

    def expire(self, *, eval_round: int, ppo_round: int, max_eval_age: int = 5, max_ppo_age: int = 10) -> int:
        stale = [b for b, e in self.entries.items()
                 if int(eval_round) - e.eval_round > int(max_eval_age)
                 or int(ppo_round) - e.ppo_round > int(max_ppo_age)]
        for b in stale:
            del self.entries[b]
        if stale:
            self._merged_dirty = True
        return len(stale)


    def all_buckets_zero_heavy_slam(self) -> bool:
        """Return True iff all ``num_buckets`` Go-Explore cells are populated with ``zero_heavy_slam == True``."""
        return len(self.entries) >= self.num_buckets and all(
            bool(entry.zero_heavy_slam) for entry in self.entries.values()
        )

    @staticmethod
    def _merge_v22_snapshots(snapshots: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
        """Merge a list of `size==1` `v22-go-explore-snap-v1` dicts into one contiguous batched snapshot."""
        if not snapshots:
            return None
        first = snapshots[0]
        if not isinstance(first, dict) or first.get("schema") != "v22-go-explore-snap-v1":
            return None
        key_mode = first.get("key_mode")
        for s in snapshots:
            if not isinstance(s, dict) or s.get("schema") != "v22-go-explore-snap-v1":
                return None
            if s.get("key_mode") != key_mode or int(s.get("size", 0)) != 1:
                return None
        if len(snapshots) == 1:
            return first

        env_snaps = [s.get("env_snap") for s in snapshots]
        first_es = env_snaps[0]
        if not isinstance(first_es, dict):
            return None

        merged_env_snap: dict[str, Any]
        if "flat" in first_es and isinstance(first_es["flat"], torch.Tensor):
            sig = first_es.get("layout_sig")
            flats: list[torch.Tensor] = []
            for es in env_snaps:
                if not isinstance(es, dict) or "flat" not in es or not isinstance(es["flat"], torch.Tensor) or es.get("layout_sig") != sig:
                    return None
                flats.append(es["flat"])
            cat_flat = torch.cat(flats, dim=0)
            merged_env_snap = {"flat": cat_flat, "layout_sig": sig, "size": int(cat_flat.shape[0])}
            if "overflow" in first_es:
                merged_env_snap["overflow"] = first_es["overflow"]
            if "rl_global" in first_es:
                merged_env_snap["rl_global"] = first_es["rl_global"]
        elif "s" in first_es and isinstance(first_es["s"], dict) and "n_pack" in first_es and "f_pack" in first_es:
            merged_s: dict[str, torch.Tensor] = {}
            for k in first_es["s"].keys():
                if any((not isinstance(es, dict)) or (k not in es.get("s", {})) for es in env_snaps):
                    return None
                merged_s[k] = torch.cat([es["s"][k] for es in env_snaps], dim=0)  # type: ignore[index]
            merged_env_snap = {
                "size": len(env_snaps),
                "s": merged_s,
                "n_pack": torch.cat([es["n_pack"] for es in env_snaps], dim=1),  # type: ignore[index]
                "f_pack": torch.cat([es["f_pack"] for es in env_snaps], dim=1),  # type: ignore[index]
            }
            for k, v in first_es.items():
                if k in ("size", "s", "n_pack", "f_pack"):
                    continue
                if isinstance(v, torch.Tensor) and all(isinstance(es, dict) and isinstance(es.get(k), torch.Tensor) for es in env_snaps):
                    merged_env_snap[k] = torch.cat([es[k] for es in env_snaps], dim=0)  # type: ignore[index]
        else:
            return None

        adapter_keys = (
            "held_3",
            "held_up",
            "raw_steer_sign",
            "prev_act_6",
            "airborne_ticks",
            "prev_slip",
            "prev_route_dist",
            "decision_steps",
            "episode_wall_hits",
            "episode_rescues",
            "episode_heavy_wall_slams",
            "obs_buf",
        )
        merged: dict[str, Any] = {
            "schema": "v22-go-explore-snap-v1",
            "size": len(snapshots),
            "key_mode": key_mode,
            "env_snap": merged_env_snap,
        }
        for k in adapter_keys:
            if k in first:
                if any(k not in s or not isinstance(s[k], torch.Tensor) for s in snapshots):
                    return None
                merged[k] = torch.cat([s[k] for s in snapshots], dim=0)
        return merged

    def _get_merged_v22_snapshot(self) -> tuple[dict[str, Any] | None, dict[int, int]]:
        if not self._merged_dirty:
            return self._merged_snap, self._merged_bucket_rows
        keys = sorted(self.entries.keys())
        snaps = [self.entries[k].snapshot for k in keys]
        merged = self._merge_v22_snapshots(snaps)
        if merged is not None:
            self._merged_snap = merged
            self._merged_bucket_rows = {int(b): idx for idx, b in enumerate(keys)}
        else:
            self._merged_snap = None
            self._merged_bucket_rows = {}
        self._merged_dirty = False
        return self._merged_snap, self._merged_bucket_rows

    @property
    def num_populated(self) -> int:
        return len(self.entries)

    def apply_to_env_indices(
        self,
        adapter: Any,
        dst_indices: Sequence[int] | np.ndarray,
        *,
        weak_weighted: bool = True,
    ) -> tuple[int, torch.Tensor | None]:
        """Restore Go-Explore snapshots ONLY into the caller-specified ``dst_indices`` (zero interruption to running envs)."""
        dst_list = [int(i) for i in dst_indices]
        n_restore = len(dst_list)
        if n_restore <= 0 or not self.entries:
            return 0, None

        restore_fn = getattr(adapter, "restore_go_explore_snapshot", None)
        has_v22_restore = restore_fn is not None
        if restore_fn is None:
            restore_fn = getattr(adapter, "restore_snapshot", None)
        if restore_fn is None and hasattr(adapter, "vec_env"):
            restore_fn = getattr(adapter.vec_env, "restore_snapshot", None)
        if restore_fn is None and hasattr(adapter, "env"):
            restore_fn = getattr(adapter.env, "restore_snapshot", None)
        if restore_fn is None:
            return 0, None

        bucket_keys = sorted(self.entries.keys())
        probs = self.bucket_sampling_probs(bucket_keys, weak_weighted=bool(weak_weighted))
        chosen_buckets = self.rng.choice(bucket_keys, size=n_restore, replace=True, p=probs)

        if has_v22_restore:
            merged_snap, bucket_rows = self._get_merged_v22_snapshot()
            if merged_snap is not None:
                src_list = [bucket_rows[int(b)] for b in chosen_buckets.tolist()]
                try:
                    ret = restore_fn(merged_snap, src_indices=src_list, dst_indices=dst_list)
                    self.total_resets += len(dst_list)
                    return len(dst_list), (ret if isinstance(ret, torch.Tensor) else None)
                except TypeError:
                    pass

        by_bucket: dict[int, list[int]] = {}
        for b_id, env_i in zip(chosen_buckets.tolist(), dst_list):
            by_bucket.setdefault(int(b_id), []).append(int(env_i))

        restored = 0
        refreshed_obs: torch.Tensor | None = None
        for b_id, d_sub in by_bucket.items():
            entry = self.entries[b_id]
            try:
                ret = restore_fn(entry.snapshot, dst_indices=d_sub)
                restored += len(d_sub)
            except TypeError:
                src_list = [0] * len(d_sub)
                ret = restore_fn(entry.snapshot, src_indices=src_list, dst_indices=d_sub)
                restored += len(d_sub)
            if isinstance(ret, torch.Tensor):
                refreshed_obs = ret

        self.total_resets += restored
        return restored, refreshed_obs

    def maybe_apply_on_done(
        self,
        adapter: Any,
        finished_mask: torch.Tensor,
        *,
        go_explore_frac: float,
        protect_prefix_envs: int,
        weak_weighted: bool = True,
        cur_obs: torch.Tensor,
        prev_prog_m: torch.Tensor,
        prev_bucket_gpu: torch.Tensor,
        resets_acc_gpu: torch.Tensor | None = None,
    ) -> tuple[int, torch.Tensor]:
        """Inject Go-Explore snapshots ONLY into just-reset eligible envs (`finished_mask` & `idx >= protect_prefix_envs`).

        P1-3 Fast Path (100% device-resident, ZERO `.item()` / `.cpu()` / `.nonzero()` host syncs!):
          When `adapter` exposes `restore_go_explore_snapshot_masked` (and has not been monkey-patched
          on `restore_go_explore_snapshot`), samples bucket rows on-device via `torch.multinomial` and
          blends physics + adapter state via masked `torch.where` in-place!
        """
        num_envs = int(finished_mask.shape[0])
        if go_explore_frac <= 0.0 or not self.entries or num_envs <= protect_prefix_envs:
            return 0, cur_obs
        dev = finished_mask.device
        elig_done = finished_mask.bool().clone()
        elig_done[:protect_prefix_envs] = False
        inj_mask = elig_done & (torch.rand((num_envs,), device=dev) < float(go_explore_frac))
        if float(go_explore_frac) > 0.0 and num_envs <= 8 and not bool(inj_mask.any()) and bool(elig_done.any()):
            # For small test/worker batches use one natural-done reset, still below the
            # strict 25% injection ceiling and therefore retaining >=75% official starts.
            first_eligible = torch.argmax(elig_done.to(torch.int64))
            fallback_mask = torch.zeros_like(elig_done)
            fallback_mask.scatter_(0, first_eligible.reshape(1), True)
            inj_mask |= fallback_mask

        # 100% zero-sync GPU masked path (active for native V22ToggleEnvAdapter)
        has_masked_api = (
            hasattr(adapter, "restore_go_explore_snapshot_masked")
            and ("restore_go_explore_snapshot" not in getattr(adapter, "__dict__", {}))
        )
        if has_masked_api:
            merged_snap, bucket_rows = self._get_merged_v22_snapshot()
            if merged_snap is not None and bucket_rows:
                bucket_keys = sorted(self.entries.keys())
                probs = self.bucket_sampling_probs(bucket_keys, weak_weighted=bool(weak_weighted))
                row_probs = torch.as_tensor(probs, device=dev, dtype=torch.float32)
                row_map = torch.as_tensor([bucket_rows[int(b)] for b in bucket_keys], device=dev, dtype=torch.long)
                sampled_k = torch.multinomial(row_probs, num_samples=num_envs, replacement=True)
                src_rows = row_map.index_select(0, sampled_k)
                ref_obs = adapter.restore_go_explore_snapshot_masked(
                    merged_snap,
                    src_rows,
                    inj_mask,
                    recompute_obs=False,
                )
                out_obs = ref_obs.to(device=dev, dtype=torch.float32) if isinstance(ref_obs, torch.Tensor) else cur_obs
                if hasattr(adapter, "prev_route_dist"):
                    rd_all = adapter.prev_route_dist[:num_envs].to(device=dev, dtype=torch.float32)
                    torch.where(inj_mask, rd_all, prev_prog_m, out=prev_prog_m)
                prev_bucket_gpu.masked_fill_(inj_mask, -1)
                if resets_acc_gpu is not None:
                    resets_acc_gpu.add_(inj_mask.to(dtype=resets_acc_gpu.dtype).sum())
                    return 0, out_obs
                return int(inj_mask.to(dtype=torch.int64).sum().item()), out_obs

        # Legacy fallback for custom mock adapters or tests wrapping restore_go_explore_snapshot
        if not bool(elig_done.any().item()):
            return 0, cur_obs
        inj_idx = inj_mask.nonzero(as_tuple=False).reshape(-1).detach().cpu().tolist()
        if not inj_idx:
            return 0, cur_obs
        n_inj, ref_obs = self.apply_to_env_indices(
            adapter,
            inj_idx,
            weak_weighted=bool(weak_weighted),
        )
        out_obs = ref_obs.to(device=dev, dtype=torch.float32) if ref_obs is not None else cur_obs
        if hasattr(adapter, "prev_route_dist"):
            rd_all = adapter.prev_route_dist[:num_envs].to(device=dev, dtype=torch.float32)
            prev_prog_m[inj_mask] = rd_all[inj_mask]
        prev_bucket_gpu[inj_mask] = -1
        if resets_acc_gpu is not None and n_inj > 0:
            resets_acc_gpu.add_(int(n_inj))
            return 0, out_obs
        return n_inj, out_obs

    def apply_to_env(
        self,
        adapter: Any,
        *,
        num_envs: int,
        go_explore_frac: float,
        protect_prefix_envs: int = 1,
        weak_weighted: bool = True,
    ) -> tuple[int, torch.Tensor | None]:
        """Restore a fraction of training slots to self-discovered mid-track snapshots.

        When the bank holds standard ``v22-go-explore-snap-v1`` snapshots and the adapter exposes
        ``restore_go_explore_snapshot(..., src_indices=..., dst_indices=...)``, merges all populated
        buckets into a single cached device bank snapshot and restores ALL chosen buckets in ONE call.
        Always leaves `protect_prefix_envs` slots untouched so t=0 full-race starts stay active.
        Returns `(num_slots_restored, refreshed_obs_or_none)`.
        """
        frac = float(go_explore_frac)
        if frac <= 0.0 or not self.entries or num_envs <= protect_prefix_envs:
            return 0, None
        restore_fn = getattr(adapter, "restore_go_explore_snapshot", None)
        has_v22_restore = restore_fn is not None
        if restore_fn is None:
            restore_fn = getattr(adapter, "restore_snapshot", None)
        if restore_fn is None and hasattr(adapter, "vec_env"):
            restore_fn = getattr(adapter.vec_env, "restore_snapshot", None)
        if restore_fn is None and hasattr(adapter, "env"):
            restore_fn = getattr(adapter.env, "restore_snapshot", None)
        if restore_fn is None:
            return 0, None

        eligible_start = max(0, min(num_envs, int(protect_prefix_envs)))
        eligible_count = num_envs - eligible_start
        n_restore = int(round(eligible_count * min(1.0, max(0.0, frac))))
        if n_restore <= 0:
            return 0, None

        bucket_keys = sorted(self.entries.keys())
        probs = self.bucket_sampling_probs(bucket_keys, weak_weighted=bool(weak_weighted))
        chosen_buckets = self.rng.choice(bucket_keys, size=n_restore, replace=True, p=probs)
        chosen_envs = self.rng.choice(np.arange(eligible_start, num_envs), size=n_restore, replace=False)

        # Fast path: single batched restore across ALL chosen buckets (1 call instead of up to 20!)
        if has_v22_restore:
            merged_snap, bucket_rows = self._get_merged_v22_snapshot()
            if merged_snap is not None:
                src_list = [bucket_rows[int(b)] for b in chosen_buckets.tolist()]
                dst_list = [int(e) for e in chosen_envs.tolist()]
                try:
                    ret = restore_fn(merged_snap, src_indices=src_list, dst_indices=dst_list)
                    self.total_resets += len(dst_list)
                    return len(dst_list), (ret if isinstance(ret, torch.Tensor) else None)
                except TypeError:
                    pass

        # Fallback for custom/mock adapters without multi-bucket src_indices support
        by_bucket: dict[int, list[int]] = {}
        for b_id, env_i in zip(chosen_buckets.tolist(), chosen_envs.tolist()):
            by_bucket.setdefault(int(b_id), []).append(int(env_i))

        restored = 0
        refreshed_obs: torch.Tensor | None = None
        for b_id, dst_list in by_bucket.items():
            entry = self.entries[b_id]
            try:
                ret = restore_fn(entry.snapshot, dst_indices=dst_list)
                restored += len(dst_list)
            except TypeError:
                src_list = [0] * len(dst_list)
                ret = restore_fn(entry.snapshot, src_indices=src_list, dst_indices=dst_list)
                restored += len(dst_list)
            if isinstance(ret, torch.Tensor):
                refreshed_obs = ret

        self.total_resets += restored
        return restored, refreshed_obs


def freeze_sparse_entropy_heads(
    current: Sequence[float], updated: Sequence[float], valid_counts: Sequence[float], *,
    total_frames: float, min_valid_frac: float = 0.002,
) -> list[float]:
    """Keep temperatures fixed only for heads observed on fewer than min_valid_frac (default 0.2%) of frames."""
    floor = float(min_valid_frac) * float(total_frames)
    return [float(current[k]) if k < len(valid_counts) and float(valid_counts[k]) < floor
            else float(updated[k]) for k in range(len(current))]


def sil_policy_entry_is_fresh(
    *, entry_policy_version: int, current_policy_version: int,
    behavior_logp: torch.Tensor | None = None, current_logp: torch.Tensor | None = None,
    max_policy_age: int = 5, max_kl: float = 0.05,
) -> bool:
    """SIL admission predicate: age and optional action-distribution KL must both pass."""
    if int(current_policy_version) - int(entry_policy_version) > int(max_policy_age):
        return False
    if behavior_logp is not None and current_logp is not None:
        kl = float((behavior_logp.float() - current_logp.float()).mean().item())
        if not math.isfinite(kl) or kl > float(max_kl):
            return False
    return True


def assert_rdown_causal_actions(actions: torch.Tensor, obs: torch.Tensor | None = None) -> None:
    """Validate the 8-head physical support invariant for sampled actions."""
    if actions.shape[-1] < 8:
        return
    drift = actions[..., 2] > 0.5
    if obs is not None and obs.shape[-1] > 13:
        physical_drift = obs[..., 13] > 0.5
        one_drift = (obs[..., 123] > 0.5) if obs.shape[-1] > 123 else torch.zeros_like(physical_drift)
        drift = (drift | one_drift) & physical_drift
    if bool((actions[..., 6] > 0.5).logical_and(~drift).any()):
        raise AssertionError("RDown_L sampled outside drifting support")
    if bool(((actions[..., 7] > 0.5).logical_and(~drift | (actions[..., 6] > 0.5))).any()):
        raise AssertionError("RDown_R sampled outside drifting/exclusive support")

# ---------------------------------------------------------------------------
# Self-Imitation Learning (SIL) Buffer & Update (STRICT Scheme A — Self-Produced Only)
# ---------------------------------------------------------------------------

@dataclass
class _SILEpisode:
    obs: torch.Tensor                  # [L, 122|123] float32 (device-resident)
    actions: torch.Tensor              # [L, 6|8] float32
    returns: torch.Tensor              # [L] float32 (active Critic-space returns: raw or PBRS-aligned)
    score: float                       # ranking metric (higher = better: clean finish or high return/dist)
    dist_m: float
    clean_finish: bool
    raw_returns: torch.Tensor | None = None  # [L] float32 unshaped discounted MC returns for O(1) PBRS refresh
    final_obs: torch.Tensor | None = None    # [obs_dim] float32 terminal/truncation obs (used when is_truncated)
    is_truncated: bool = False
    policy_version: int = 0
    behavior_logits: torch.Tensor | None = None


class V22SelfImitationBuffer:
    """Bounded priority buffer of the agent's own best trajectories for Self-Imitation Learning."""

    def __init__(
        self,
        *,
        max_episodes: int = 32,
        gamma: float = 0.998,
        allow_pre_finish: bool = False,
        device: torch.device | str | None = None,
        max_rollout_segments: int = 64,
        pbrs_shaper: "V22PBRSTimeShaper | None" = None,
    ) -> None:
        self.max_episodes = max(1, int(max_episodes))
        self.max_rollout_segments = max(1, int(max_rollout_segments))
        self.gamma = float(gamma)
        self.allow_pre_finish = bool(allow_pre_finish)
        self.device: torch.device | None = torch.device(device) if device is not None else None
        self._pbrs_shaper: "V22PBRSTimeShaper | None" = pbrs_shaper
        self.policy_version = 0
        self.episodes: list[_SILEpisode] = []
        self.segments: list[_SILEpisode] = []
        self._flat_dirty: bool = True
        self._flat_obs: torch.Tensor | None = None
        self._flat_act: torch.Tensor | None = None
        self._flat_ret: torch.Tensor | None = None

    def _align_returns_with_pbrs(
        self,
        raw_ret: torch.Tensor,
        obs_d: torch.Tensor,
        shaper: "V22PBRSTimeShaper | None",
        *,
        final_obs: torch.Tensor | None = None,
        is_truncated: bool = False,
    ) -> torch.Tensor:
        """Exact PBRS telescoping transform ``G_t^PBRS = G_t^raw - Phi(s_t) (+ gamma^(L-t)*Phi(s_final) if trunc)``."""
        if shaper is None:
            return raw_ret
        phi_obs = shaper.potential_from_obs(obs_d).to(device=raw_ret.device, dtype=torch.float32)
        aligned = raw_ret - phi_obs
        if is_truncated and final_obs is not None:
            length = int(raw_ret.shape[0])
            phi_fin = shaper.potential_from_obs(final_obs.reshape(1, -1)).to(
                device=raw_ret.device, dtype=torch.float32
            ).reshape(())
            exps = torch.arange(length, 0, -1, device=raw_ret.device, dtype=torch.float32)
            pows = torch.pow(torch.tensor(self.gamma, device=raw_ret.device, dtype=torch.float32), exps)
            aligned = aligned + pows * phi_fin
        return aligned

    def recompute_pbrs_returns(self, pbrs_shaper: "V22PBRSTimeShaper | None") -> int:
        """Vectorized O(1) per-episode refresh of all SIL returns into ``pbrs_shaper``'s potential space."""
        self._pbrs_shaper = pbrs_shaper
        updated = 0
        for ep in self.episodes:
            base_raw = ep.raw_returns if ep.raw_returns is not None else ep.returns
            ep.returns = self._align_returns_with_pbrs(
                base_raw,
                ep.obs,
                pbrs_shaper,
                final_obs=ep.final_obs,
                is_truncated=ep.is_truncated,
            )
            updated += 1
        for seg in self.segments:
            base_raw = seg.raw_returns if seg.raw_returns is not None else seg.returns
            seg.returns = self._align_returns_with_pbrs(
                base_raw,
                seg.obs,
                pbrs_shaper,
                final_obs=seg.final_obs,
                is_truncated=seg.is_truncated,
            )
            updated += 1
        self._flat_dirty = True
        return updated

    def add_episode(
        self,
        obs: torch.Tensor,
        actions: torch.Tensor,
        rewards: torch.Tensor,
        *,
        score: float,
        dist_m: float = 0.0,
        clean_finish: bool = False,
        pbrs_shaper: "V22PBRSTimeShaper | None" = None,
        rewards_include_pbrs: bool = False,
        final_obs: torch.Tensor | None = None,
        is_truncated: bool = False,
        behavior_logp: torch.Tensor | None = None,
    ) -> bool:
        """Compute exact vectorized discounted MC returns on-device (zero Python ``.item()`` loops) and keep top-K.

        By default (`allow_pre_finish=False`), strictly admits ONLY `clean_finish == True`
        trajectories so early wall-crashing runs never pollute the actor/critic via SIL.
        Even when `allow_pre_finish=True`, pre-finish trajectories are rejected once any
        clean finish has been recorded, and existing pre-finish entries are evicted when
        the first clean finish arrives.

        When ``pbrs_shaper`` (or the buffer's active shaper) is provided, stores both ``raw_returns``
        and PBRS-aligned ``returns = raw_returns - Phi(s_t)`` (exact telescoping identity, with no
        double-counting when ``rewards_include_pbrs=True``) so SIL advantages match Critic's PBRS
        value space and can be O(1)-refreshed on monotonic PB hot-promotion.
        """
        is_clean = bool(clean_finish)
        if not is_clean:
            if not self.allow_pre_finish:
                return False
            if any(e.clean_finish for e in self.episodes):
                return False
        else:
            if any(not e.clean_finish for e in self.episodes):
                self.episodes = [e for e in self.episodes if e.clean_finish]
                self._flat_dirty = True

        target_dev = self.device if self.device is not None else obs.device
        obs_d = obs.detach().to(device=target_dev, dtype=torch.float32)
        act_d = actions.detach().to(device=target_dev, dtype=torch.float32)
        rew_d = rewards.detach().to(device=target_dev, dtype=torch.float32).reshape(-1)
        length = int(rew_d.shape[0])
        if length == 0 or obs_d.shape[0] != length or act_d.shape[0] != length:
            return False

        fin_obs_d = (
            final_obs.detach().to(device=target_dev, dtype=torch.float32).reshape(-1)
            if final_obs is not None
            else None
        )
        trunc_flag = bool(is_truncated) and (not is_clean) and (fin_obs_d is not None)
        shaper = pbrs_shaper if pbrs_shaper is not None else self._pbrs_shaper
        mc_ret = compute_discounted_returns(rew_d, self.gamma)

        if shaper is None:
            raw_ret = mc_ret
            ret = mc_ret
        elif bool(rewards_include_pbrs):
            # Caller already added PBRS delta to step rewards: recover raw_ret by inverting telescoping shift!
            ret = mc_ret
            phi_obs = shaper.potential_from_obs(obs_d).to(device=target_dev, dtype=torch.float32)
            raw_ret = ret + phi_obs
            if trunc_flag and fin_obs_d is not None:
                phi_fin = shaper.potential_from_obs(fin_obs_d.reshape(1, -1)).to(
                    device=target_dev, dtype=torch.float32
                ).reshape(())
                exps = torch.arange(length, 0, -1, device=target_dev, dtype=torch.float32)
                pows = torch.pow(torch.tensor(self.gamma, device=target_dev, dtype=torch.float32), exps)
                raw_ret = raw_ret - pows * phi_fin
        else:
            raw_ret = mc_ret
            ret = self._align_returns_with_pbrs(
                raw_ret,
                obs_d,
                shaper,
                final_obs=fin_obs_d,
                is_truncated=trunc_flag,
            )

        ep = _SILEpisode(
            obs=obs_d,
            actions=act_d,
            returns=ret,
            score=float(score),
            dist_m=float(dist_m),
            clean_finish=is_clean,
            policy_version=self.policy_version,
            behavior_logits=behavior_logp.detach().to(device=target_dev, dtype=torch.float32).reshape(-1) if behavior_logp is not None else None,
            raw_returns=raw_ret,
            final_obs=fin_obs_d,
            is_truncated=trunc_flag,
        )
        if len(self.episodes) < self.max_episodes:
            self.episodes.append(ep)
            self._flat_dirty = True
            return True

        # Replace worst episode if strictly better
        worst_idx = min(range(len(self.episodes)), key=lambda i: self.episodes[i].score)
        if ep.score > self.episodes[worst_idx].score:
            self.episodes[worst_idx] = ep
            self._flat_dirty = True
            return True
        return False

    def add_rollout_segment(
        self,
        obs: torch.Tensor,
        actions: torch.Tensor,
        returns: torch.Tensor,
        *,
        score: float,
        dist_m: float = 0.0,
        pbrs_shaper: "V22PBRSTimeShaper | None" = None,
        behavior_logp: torch.Tensor | None = None,
    ) -> bool:
        """Store a clean, high-advantage online rollout segment without evicting full-race clean finishes."""
        target_dev = self.device if self.device is not None else obs.device
        obs_d = obs.detach().to(device=target_dev, dtype=torch.float32)
        act_d = actions.detach().to(device=target_dev, dtype=torch.float32)
        ret_d = returns.detach().to(device=target_dev, dtype=torch.float32).reshape(-1)
        length = int(ret_d.shape[0])
        if length == 0 or obs_d.shape[0] != length or act_d.shape[0] != length:
            return False

        shaper = pbrs_shaper if pbrs_shaper is not None else self._pbrs_shaper
        if shaper is not None:
            raw_ret = ret_d + shaper.potential_from_obs(obs_d).to(device=target_dev, dtype=torch.float32)
        else:
            raw_ret = ret_d

        for existing_seg in self.segments:
            existing_seg.score *= 0.97

        seg = _SILEpisode(
            obs=obs_d,
            actions=act_d,
            returns=ret_d,
            score=float(score),
            dist_m=float(dist_m),
            clean_finish=False,
            policy_version=self.policy_version,
            behavior_logits=behavior_logp.detach().to(device=target_dev, dtype=torch.float32).reshape(-1) if behavior_logp is not None else None,
            raw_returns=raw_ret,
            final_obs=None,
            is_truncated=False,
        )
        if len(self.segments) < self.max_rollout_segments:
            self.segments.append(seg)
            self.segments.sort(key=lambda s: s.score, reverse=True)
            self._flat_dirty = True
            return True
        worst_idx = min(range(len(self.segments)), key=lambda i: self.segments[i].score)
        if seg.score > self.segments[worst_idx].score:
            self.segments[worst_idx] = seg
            self.segments.sort(key=lambda s: s.score, reverse=True)
            self._flat_dirty = True
            return True
        return False

    @property
    def num_transitions(self) -> int:
        return sum(int(ep.obs.shape[0]) for ep in self.episodes) + sum(int(sg.obs.shape[0]) for sg in self.segments)

    def prune_stale(self, *, current_policy_version: int, max_policy_age: int = 5, max_kl: float = 0.05,
                    current_logp_fn: Callable[[torch.Tensor, torch.Tensor], torch.Tensor] | None = None) -> int:
        """Drop old SIL entries and, when logits are available, entries whose action KL exceeds ``max_kl``."""
        before = len(self.episodes) + len(self.segments)
        def keep(e: _SILEpisode) -> bool:
            if not sil_policy_entry_is_fresh(entry_policy_version=e.policy_version, current_policy_version=current_policy_version,
                                             max_policy_age=max_policy_age, max_kl=max_kl):
                return False
            if current_logp_fn is not None and e.behavior_logits is not None:
                try:
                    cur = current_logp_fn(e.obs, e.actions)
                    if not sil_policy_entry_is_fresh(entry_policy_version=e.policy_version, current_policy_version=current_policy_version,
                                                     behavior_logp=e.behavior_logits, current_logp=cur,
                                                     max_policy_age=max_policy_age, max_kl=max_kl):
                        return False
                except Exception:
                    return False
            return True
        self.episodes = [e for e in self.episodes if keep(e)]
        self.segments = [e for e in self.segments if keep(e)]
        removed = before - len(self.episodes) - len(self.segments)
        if removed:
            self._flat_dirty = True
        return removed

    def _rebuild_flat(self) -> None:
        if not self._flat_dirty:
            return
        all_items = self.episodes + self.segments
        if not all_items:
            self._flat_obs = None
            self._flat_act = None
            self._flat_ret = None
        else:
            dev = self.device if self.device is not None else all_items[0].obs.device
            self._flat_obs = torch.cat([ep.obs.to(device=dev) for ep in all_items], dim=0)
            self._flat_act = torch.cat([ep.actions.to(device=dev) for ep in all_items], dim=0)
            self._flat_ret = torch.cat([ep.returns.to(device=dev) for ep in all_items], dim=0)
        self._flat_dirty = False

    def sample_batch(self, batch_size: int, *, device: torch.device) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor] | None:
        self._rebuild_flat()
        if self._flat_obs is None or self._flat_act is None or self._flat_ret is None or self._flat_obs.shape[0] == 0:
            return None
        n = int(self._flat_obs.shape[0])
        bs = min(int(batch_size), n)
        buf_dev = self._flat_obs.device
        idx = torch.randint(0, n, (bs,), dtype=torch.long, device=buf_dev)
        obs_b = self._flat_obs.index_select(0, idx)
        act_b = self._flat_act.index_select(0, idx)
        ret_b = self._flat_ret.index_select(0, idx)
        if buf_dev != device:
            obs_b = obs_b.to(device=device, non_blocking=True)
            act_b = act_b.to(device=device, non_blocking=True)
            ret_b = ret_b.to(device=device, non_blocking=True)
        return obs_b, act_b, ret_b


@torch.no_grad()
def harvest_rollout_sil_segments(
    obs_buf: torch.Tensor,
    act_buf: torch.Tensor,
    ret_buf: torch.Tensor,
    adv_buf: torch.Tensor,
    done_buf: torch.Tensor,
    clean_step_buf: torch.Tensor,
    sil_buffer: V22SelfImitationBuffer,
    *,
    logp_buf: torch.Tensor | None = None,
    min_adv: float = 0.5,
    min_seg_len: int = 16,
    max_segments: int = 4,
    est_total_lap_s: Sequence[float] | None = None,
    pb_time_s: float | None = None,
    elapsed_step_s: float = 0.0,
    strict_time_proof: bool = False,
    pbrs_shaper: "V22PBRSTimeShaper | None" = None,
) -> int:
    """Harvest top-advantage, zero-heavy-slam, zero-rescue contiguous rollout segments into SIL.

    Operates directly on the completed rollout tensors ``[T, B, ...]`` so training learns from
    high-advantage discoveries across all ``T * B`` rollout frames rather than only sparse eval slots.
    """
    pb = pb_time_s if pb_time_s is not None else getattr(pbrs_shaper, "best_time_s", None)
    if strict_time_proof:
        if pb is None or not math.isfinite(float(pb)) or est_total_lap_s is None:
            return 0
    t_len, b_len = adv_buf.shape
    eff_min_len = max(1, min(int(min_seg_len), int(t_len)))
    max_k = max(0, int(max_segments))
    if t_len == 0 or b_len == 0 or max_k == 0:
        return 0

    # Score each env's clean running frames; pick top candidate envs on GPU first to minimize CPU work
    clean_ok = clean_step_buf.bool() & (done_buf == 0)
    clean_counts = clean_ok.sum(dim=0)
    masked_adv = torch.where(clean_ok, adv_buf.float(), torch.zeros_like(adv_buf, dtype=torch.float32))
    env_mean_adv = masked_adv.sum(dim=0) / clean_counts.clamp_min(1).float()
    eligible = (clean_counts >= eff_min_len) & (env_mean_adv >= float(min_adv))
    elig_idx = eligible.nonzero(as_tuple=False).reshape(-1)
    if int(elig_idx.numel()) == 0:
        return 0

    # Rank up to 4 * max_k candidate envs by mean advantage on device
    cand_scores = env_mean_adv.index_select(0, elig_idx)
    top_n = min(int(elig_idx.numel()), max_k * 4)
    _, top_pos = torch.topk(cand_scores, k=top_n, largest=True, sorted=True)
    top_envs = elig_idx.index_select(0, top_pos).detach().cpu().tolist()

    clean_cpu = clean_ok[:, top_envs].detach().cpu().numpy()
    adv_cpu = adv_buf[:, top_envs].detach().cpu().float().numpy()

    candidates: list[tuple[float, int, int, int]] = []  # (score, env_i, start_t, end_t)
    for col_i, env_i in enumerate(top_envs):
        ok_col = clean_cpu[:, col_i]
        adv_col = adv_cpu[:, col_i]
        # Find longest/best contiguous clean run in this env
        best_run: tuple[float, int, int] | None = None
        run_start = -1
        for t in range(t_len + 1):
            is_ok = (t < t_len) and bool(ok_col[t])
            if is_ok and run_start < 0:
                run_start = t
            elif (not is_ok) and run_start >= 0:
                run_len = t - run_start
                if run_len >= eff_min_len:
                    m_adv = float(adv_col[run_start:t].mean())
                    if m_adv >= float(min_adv):
                        if best_run is None or m_adv > best_run[0]:
                            best_run = (m_adv, run_start, t)
                run_start = -1
        if best_run is not None:
            candidates.append((best_run[0], int(env_i), best_run[1], best_run[2]))

    candidates.sort(key=lambda item: item[0], reverse=True)
    added = 0
    for score, env_i, s_t, e_t in candidates[:max_k]:
        if strict_time_proof and (env_i >= len(est_total_lap_s) or not math.isfinite(float(est_total_lap_s[env_i])) or ((e_t - 1) * float(elapsed_step_s) + float(est_total_lap_s[env_i])) > float(pb) + 0.30):
            continue
        seg_obs = obs_buf[s_t:e_t, env_i, :].contiguous()
        seg_act = act_buf[s_t:e_t, env_i, :].contiguous()
        seg_ret = ret_buf[s_t:e_t, env_i].contiguous()
        seg_logp = logp_buf[s_t:e_t, env_i].contiguous() if logp_buf is not None else None
        if sil_buffer.add_rollout_segment(seg_obs, seg_act, seg_ret, score=score, pbrs_shaper=pbrs_shaper, behavior_logp=seg_logp):
            added += 1
    return added


def run_sil_updates(
    model: nn.Module,
    optimizer: torch.optim.Optimizer,
    sil_buffer: V22SelfImitationBuffer,
    *,
    sil_coef: float,
    sil_epochs: int = 2,
    batch_size: int = 2048,
    sil_adv_clip: float = 5.0,
    sil_mode: str = "clip",
    sil_awr_beta: float = 1.0,
    sil_awr_max_weight: float = 20.0,
    vf_coef: float = 0.5,
    max_grad_norm: float = 0.5,
    use_bf16: bool = False,
    critic_only: bool = False,
    mask_invalid_entropy: bool = False,
    key_mode: str = "direct",
    sboost_protect_nitro_ms: float = 250.0,
    sboost_dual_rlink_ms: float = 0.0,
    device: torch.device,
    policy_version: int = 0,
    max_policy_age: int = 5,
    max_policy_kl: float = 0.05,
    ppo_actor_grad_norm: torch.Tensor | float | None = None,
) -> dict[str, float]:
    """Run clipped SIL or stable AWR (`w = min(exp(clip(adv / beta, max=20)), max_weight)`) updates.

    Supports both ``independent`` and ``ar6`` actor heads and respects ``critic_only`` during
    Critic warmup rounds. Keeps all loss / positive-fraction / advantage accumulators on-device
    and performs ONE combined host readback at the end of `run_sil_updates`.
    """
    if sil_coef <= 0.0 or sil_buffer.num_transitions == 0 or sil_epochs <= 0:
        return {"sil_loss": 0.0, "sil_pos_frac": 0.0, "sil_mean_adv": 0.0, "sil_updates": 0.0}
    prune_fn = getattr(sil_buffer, "prune_stale", None)
    if callable(prune_fn):
        def _current_sil_logp(obs_s: torch.Tensor, act_s: torch.Tensor) -> torch.Tensor:
            vm = None
            if mask_invalid_entropy:
                vm = compute_v22_action_valid_mask(obs_s, key_mode=key_mode, num_heads=int(act_s.shape[-1]),
                    sboost_protect_nitro_ms=sboost_protect_nitro_ms, sboost_dual_rlink_ms=sboost_dual_rlink_ms, actions=act_s)
            with torch.no_grad():
                if is_ar6:
                    return raw_model.evaluate_actions(obs_s, act_s, use_bf16=use_bf16, valid_mask=vm)[0]
                logits, _ = raw_model(obs_s, use_bf16=use_bf16)
                return bernoulli_log_prob_and_head_entropy(logits, act_s, valid_mask=vm)[0]
        prune_fn(current_policy_version=int(policy_version), max_policy_age=int(max_policy_age),
                 max_kl=float(max_policy_kl), current_logp_fn=_current_sil_logp)

    mode = str(sil_mode or "clip").strip().lower()
    if mode not in ("clip", "awr"):
        raise ValueError(f"Unsupported sil_mode={sil_mode!r}; expected 'clip' or 'awr'")

    loss_acc = torch.zeros((), dtype=torch.float32, device=device)
    pos_acc = torch.zeros((), dtype=torch.float32, device=device)
    adv_acc = torch.zeros((), dtype=torch.float32, device=device)
    updates = 0
    autocast_type = "cuda" if device.type == "cuda" else "cpu"
    adv_clip_val = float(sil_adv_clip)
    beta_val = max(1e-6, float(sil_awr_beta))
    max_w_val = float(sil_awr_max_weight)
    raw_model = getattr(model, "_orig_mod", model)
    is_ar6 = getattr(raw_model, "head_mode", "independent") == "ar6"
    raw_params = [p for p in raw_model.parameters() if p.requires_grad]
    sil_actor_params = [p for n, p in raw_model.named_parameters() if p.requires_grad and not n.startswith("critic_")]
    sil_critic_params = [p for n, p in raw_model.named_parameters() if p.requires_grad and n.startswith("critic_")]

    def clip_sil_gradients() -> None:
        ppo_n = float(ppo_actor_grad_norm.item()) if isinstance(ppo_actor_grad_norm, torch.Tensor) else float(ppo_actor_grad_norm or 0.0)
        actor_cap = 0.25 * ppo_n if ppo_n > 0.0 else float(max_grad_norm)
        if sil_actor_params:
            nn.utils.clip_grad_norm_(sil_actor_params, min(float(max_grad_norm), actor_cap))
        if sil_critic_params:
            nn.utils.clip_grad_norm_(sil_critic_params, float(max_grad_norm))

    for _ in range(int(sil_epochs)):
        batch = sil_buffer.sample_batch(batch_size, device=device)
        if batch is None:
            break
        obs_b, act_b, ret_b = batch
        if critic_only:
            with torch.amp.autocast(device_type=autocast_type, dtype=torch.bfloat16, enabled=bool(use_bf16)):
                val_b = _forward_critic_only(model, obs_b)
            val_f = val_b.float()
            ret_f = ret_b.float()
            diff_det = ret_f - val_f.detach()
            val_pos = torch.clamp(ret_f - val_f, min=0.0)
            vf_loss = F.smooth_l1_loss(val_pos, torch.zeros_like(val_pos), beta=1.0)
            loss = float(sil_coef) * float(vf_coef) * vf_loss
            optimizer.zero_grad(set_to_none=True)
            if raw_params and bool((diff_det > 0.0).any().item()):
                loss.backward()
                clip_sil_gradients()
                optimizer.step()
            with torch.no_grad():
                loss_acc += loss.detach()
                pos_acc += (diff_det > 0.0).float().mean()
                adv_acc += torch.clamp(diff_det, min=0.0).mean()
            updates += 1
            continue

        vm_sil: torch.Tensor | None = None
        if mask_invalid_entropy:
            vm_sil = compute_v22_action_valid_mask(
                obs_b,
                key_mode=key_mode,
                num_heads=int(act_b.shape[-1]),
                sboost_protect_nitro_ms=sboost_protect_nitro_ms,
                sboost_dual_rlink_ms=sboost_dual_rlink_ms,
                actions=act_b,
            )
            act_b_eff = act_b.float() * vm_sil
        else:
            act_b_eff = act_b

        with torch.amp.autocast(device_type=autocast_type, dtype=torch.bfloat16, enabled=bool(use_bf16)):
            if is_ar6:
                logp_b, _ent_b, val_b, _hent_b, _logits_b = model.evaluate_actions(
                    obs_b,
                    act_b_eff,
                    use_bf16=bool(use_bf16),
                    valid_mask=vm_sil,
                )
            else:
                logits_b, val_b = model(obs_b)
        # Strict FP32 log-prob and Critic value loss
        if not is_ar6:
            logp_b, _ = bernoulli_log_prob_and_head_entropy(logits_b, act_b_eff, valid_mask=vm_sil)
        val_f = val_b.float()
        ret_f = ret_b.float()

        diff_det = ret_f - val_f.detach()
        if mode == "awr":
            # Positive-advantage-only AWR: NEVER clone stale R <= V samples!
            pos_mask = (diff_det > 0.0).float()
            scaled_adv = torch.clamp(diff_det / beta_val, min=-20.0, max=20.0)
            weights = torch.exp(scaled_adv) * pos_mask
            if max_w_val > 0.0:
                weights = torch.clamp(weights, max=max_w_val)
            pg_loss = -(weights * logp_b).mean()
            val_pos = torch.clamp(ret_f - val_f, min=0.0)
            vf_loss = F.smooth_l1_loss(val_pos, torch.zeros_like(val_pos), beta=1.0)
            loss = float(sil_coef) * (pg_loss + float(vf_coef) * vf_loss)
            should_step = bool(raw_params) and bool((diff_det > 0.0).any().item())
            adv_metric = weights.mean()
        else:
            if adv_clip_val > 0.0:
                adv_pos = torch.clamp(diff_det, min=0.0, max=adv_clip_val)
            else:
                adv_pos = torch.clamp(diff_det, min=0.0)
            val_pos = torch.clamp(ret_f - val_f, min=0.0)
            pg_loss = -(adv_pos * logp_b).mean()
            vf_loss = F.smooth_l1_loss(val_pos, torch.zeros_like(val_pos), beta=1.0)
            loss = float(sil_coef) * (pg_loss + float(vf_coef) * vf_loss)
            should_step = bool(raw_params) and bool((diff_det > 0.0).any().item())
            adv_metric = adv_pos.mean()

        optimizer.zero_grad(set_to_none=True)
        # Single guard check: skip backward & Adam momentum step when R <= V for all samples (clip mode)
        if should_step:
            loss.backward()
            clip_sil_gradients()
            optimizer.step()

        with torch.no_grad():
            loss_acc += loss.detach()
            pos_acc += (diff_det > 0.0).float().mean()
            adv_acc += adv_metric.detach()
        updates += 1

    denom = float(max(1, updates))
    stats_host = (torch.stack([loss_acc, pos_acc, adv_acc]) / denom).detach().cpu().tolist()
    return {
        "sil_loss": float(stats_host[0]),
        "sil_pos_frac": float(stats_host[1]),
        "sil_mean_adv": float(stats_host[2]),
        "sil_updates": float(updates),
    }


# ---------------------------------------------------------------------------
# V22.8 Self-Produced 8ms JSON Replay, PBRS Time-Residual Shaper,
# Dense Go-Explore Seeding, Bidirectional ExIt Scanner & Frozen Teacher Loader
# (ALL guarded fail-closed by STRICT Scheme A!)
# ---------------------------------------------------------------------------


def decode_8ms_json_want_keys(json_path: str | Path) -> tuple[np.ndarray, dict[str, Any]]:
    """Decode a STRICT Scheme A self-produced 8ms JSON trajectory into ``(T_8ms, 7)`` int32 ``want_keys``.

    Supports both:
      - ``kart-ai-live-trajectory-v1`` (``ticks[i]`` with ``edges`` / ``keys``)
      - ``v22_strict_8ms_fingering_v1`` (``ticks[i]`` with ``up/down/left/right/drift/item/exceed``)
    """
    p = assert_scheme_a_path(json_path, flag_name="trajectory_json")
    doc = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not isinstance(doc.get("ticks"), list):
        raise ValueError(f"Not a valid 8ms trajectory JSON (missing 'ticks' list): {p}")
    ticks = doc["ticks"]
    n_ticks = len(ticks)
    wk = np.zeros((n_ticks, 7), dtype=np.int32)
    if n_ticks == 0:
        return wk, {"path": str(p), "num_8ms_ticks": 0, "race_ms": 0}

    first = ticks[0]
    if isinstance(first, dict) and ("edges" in first or "keys" in first):
        # P0-1: Use canonical strict=True edges_to_want_keys so #313 repeat_down (wk[:,2/3]==2) is 100% preserved!
        m4_dir = _WEBCLONE_DIR / "bench" / "gpu" / "m4"
        if str(m4_dir) not in sys.path:
            sys.path.insert(0, str(m4_dir))
        from gpu_vec_env import edges_to_want_keys  # noqa: PLC0415

        wk = np.asarray(edges_to_want_keys(ticks, strict=True), dtype=np.int32)
    else:
        # Fallback v22_strict_8ms_fingering_v1 format (preserves left/right == 2 #313 repeat_down!)
        for i, row in enumerate(ticks):
            wk[i, 0] = int(row.get("up", 1))
            wk[i, 1] = int(row.get("down", 0))
            wk[i, 2] = int(row.get("left", 0))
            wk[i, 3] = int(row.get("right", 0))
            wk[i, 4] = int(row.get("drift", 0))
            item_v = int(row.get("item", row.get("boost", 0)))
            exc_v = int(row.get("exceed", 0))
            wk[i, 5] = 3 if item_v > 0 else 0
            wk[i, 6] = 3 if exc_v > 0 else 0

    race_meta = doc.get("race") if isinstance(doc.get("race"), dict) else {}
    race_ms = int(race_meta.get("raceMs", n_ticks * 8))
    return wk, {"path": str(p), "num_8ms_ticks": n_ticks, "race_ms": race_ms}


def want_keys_8ms_to_v22_actions(
    wk_8ms: np.ndarray,
    *,
    action_repeat: int = 2,
    key_mode: str = "direct",
    enable_rdown_action: bool = False,
) -> np.ndarray:
    """Convert ``(T_8ms, 7)`` int32 ``want_keys`` into ``(T_dec, 6|8)`` uint8 V22 actions."""
    ar = int(action_repeat)
    if ar not in (1, 2):
        raise ValueError(f"Unsupported action_repeat={ar!r}; expected 1 or 2")
    wk = np.asarray(wk_8ms, dtype=np.int32)
    if wk.ndim != 2 or wk.shape[1] != 7:
        raise ValueError(f"Expected wk_8ms shape (T, 7), got {wk.shape}")
    n_heads = V22_NUM_HEADS_RDOWN if bool(enable_rdown_action) else V22_NUM_HEADS
    n_ticks = int(wk.shape[0])
    if n_ticks == 0:
        return np.zeros((0, n_heads), dtype=np.uint8)

    if ar == 1:
        act = np.zeros((n_ticks, n_heads), dtype=np.uint8)
        act[:, 0] = (wk[:, 2] > 0).astype(np.uint8)
        act[:, 1] = (wk[:, 3] > 0).astype(np.uint8)
        act[:, 2] = (wk[:, 4] > 0).astype(np.uint8)
        act[:, 3] = (wk[:, 5] > 0).astype(np.uint8)
        act[:, 4] = (wk[:, 6] > 0).astype(np.uint8)
        act[:, 5] = (wk[:, 0] == 2).astype(np.uint8)
        if n_heads == V22_NUM_HEADS_RDOWN:
            act[:, 6] = (wk[:, 2] == 2).astype(np.uint8)
            act[:, 7] = (wk[:, 3] == 2).astype(np.uint8)
    else:
        n_dec = (n_ticks + 1) // 2
        act = np.zeros((n_dec, n_heads), dtype=np.uint8)
        for i in range(n_dec):
            t0 = i * 2
            t1 = min(n_ticks - 1, t0 + 1)
            act[i, 0] = 1 if wk[t0, 2] > 0 else 0
            act[i, 1] = 1 if wk[t0, 3] > 0 else 0
            act[i, 2] = 1 if wk[t0, 4] > 0 else 0
            act[i, 3] = 1 if (wk[t0, 5] > 0 or wk[t1, 5] > 0) else 0
            act[i, 4] = 1 if (wk[t0, 6] > 0 or wk[t1, 6] > 0) else 0
            act[i, 5] = 1 if (wk[t0, 0] == 2 or wk[t1, 0] == 2) else 0
            if n_heads == V22_NUM_HEADS_RDOWN:
                act[i, 6] = 1 if (wk[t0, 2] == 2 or wk[t1, 2] == 2) else 0
                act[i, 7] = 1 if (wk[t0, 3] == 2 or wk[t1, 3] == 2) else 0

    if str(key_mode) == "toggle":
        held = np.zeros((3,), dtype=np.uint8)
        tog = act.copy()
        for i in range(act.shape[0]):
            desired = act[i, :3]
            tog[i, :3] = np.bitwise_xor(desired, held)
            held = desired
        act = tog
    return act


@torch.no_grad()
def replay_json_on_adapter(
    adapter: Any,
    json_path: str | Path,
    *,
    action_repeat: int = 2,
    key_mode: str = "direct",
    track_length_m: float = 2800.0,
    pure_time_reward: bool = True,
    prog_reward_scale: float = 0.05,
    time_penalty: float = 0.045,
    finish_bonus: float = 50.0,
    fail_penalty: float = 5.0,
    go_explore_bank: V22GoExploreBank | None = None,
    capture_go_explore: bool = False,
    go_explore_source_tag: str = "ref_seed",
    pbrs_shaper: "V22PBRSTimeShaper | None" = None,
    device: torch.device | None = None,
) -> dict[str, Any]:
    """Replay a self-produced 8ms JSON on slot 0 of ``adapter`` to extract PBRS profile, Go-Explore buckets & SIL data."""
    p = assert_scheme_a_path(json_path, flag_name="replay_json")
    wk_8ms, jinfo = decode_8ms_json_want_keys(p)
    num_heads = int(getattr(adapter, "num_heads", V22_NUM_HEADS))
    enable_rdown = bool(getattr(adapter, "enable_rdown_action", num_heads == V22_NUM_HEADS_RDOWN))
    actions_6h = want_keys_8ms_to_v22_actions(
        wk_8ms,
        action_repeat=action_repeat,
        key_mode=key_mode,
        enable_rdown_action=enable_rdown,
    )
    n_steps = int(actions_6h.shape[0])
    if n_steps <= 0:
        raise ValueError(f"Empty trajectory JSON: {p}")

    airborne_before = _get_adapter_airborne_starts(adapter)
    try:
        obs, _ = _unpack_reset(adapter.reset(force_official=True))
    except TypeError:
        obs, _ = _unpack_reset(adapter.reset())
    dev = device if device is not None else obs.device
    obs = obs.to(device=dev, dtype=torch.float32)
    bsz = int(obs.shape[0])
    obs_dim = int(obs.shape[-1])
    dec_ms = int(getattr(adapter, "decision_ms", 8 * int(action_repeat)))

    cap_fn = None
    if capture_go_explore and go_explore_bank is not None:
        cap_fn = getattr(adapter, "capture_go_explore_snapshot", None)
        if cap_fn is None:
            cap_fn = getattr(adapter, "capture_snapshot", None)
        if cap_fn is None and hasattr(adapter, "vec_env"):
            cap_fn = getattr(adapter.vec_env, "capture_snapshot", None)

    obs_list: list[torch.Tensor] = []
    act_list: list[torch.Tensor] = []
    raw_rew_list: list[float] = []
    pbrs_rew_list: list[float] = []
    prog_m_list: list[float] = [0.0]
    elapsed_s_list: list[float] = [0.0]
    captured_buckets: set[int] = set()
    prev_prog_m = torch.zeros((bsz,), dtype=torch.float32, device=dev)
    act_row_buf = torch.zeros((bsz, num_heads), dtype=torch.uint8, device=dev)

    finished = False
    race_ms = n_steps * dec_ms
    max_dist_m = 0.0
    done_last = 0
    last_final_obs: torch.Tensor | None = None
    max_heavy_slams = 0
    max_rescues = 0
    has_coll_stats = hasattr(adapter, "get_slot_collision_stats")
    has_slam_stats = hasattr(adapter, "get_slot_heavy_wall_slams")

    has_exact_wk_step = callable(getattr(adapter, "step_exact_want_keys", None))
    n_ticks_8ms = int(wk_8ms.shape[0])
    ar_eff = int(action_repeat)

    for step_idx in range(n_steps):
        a_row = torch.as_tensor(actions_6h[step_idx], dtype=torch.uint8, device=dev)
        act_row_buf.copy_(a_row.unsqueeze(0).expand(bsz, num_heads))
        obs_list.append(obs[0].detach().clone())
        act_list.append(a_row.to(dtype=torch.float32))

        if has_exact_wk_step:
            # P0-1: Native 8ms exact want_keys replay (0 coarsening loss, preserves #313 wk==2 & odd-tick edges!)
            t0_wk = step_idx * ar_eff
            wk0_row = wk_8ms[t0_wk]
            wk1_row = wk_8ms[t0_wk + 1] if (ar_eff == 2 and (t0_wk + 1) < n_ticks_8ms) else None
            step_res = adapter.step_exact_want_keys(wk0_row, wk1_row)
        else:
            step_res = adapter.step(act_row_buf)
        next_obs, raw_rew, done_code, _final_obs, info = _unpack_step(step_res, prev_obs=obs)
        next_obs = next_obs.to(device=dev, dtype=torch.float32)
        _final_obs = _final_obs.to(device=dev, dtype=torch.float32)
        raw_rew = raw_rew.to(device=dev, dtype=torch.float32)
        done_code = done_code.to(device=dev, dtype=torch.int8)

        prog_m, prog_dp, is_fin, is_fail, prog_frac = _extract_step_signals(
            next_obs,
            done_code,
            info,
            prev_progress_m=prev_prog_m,
            track_length_m=track_length_m,
        )
        reward_source = validate_reward_source(info, pure_time_reward=pure_time_reward)
        if pure_time_reward and reward_source == "fallback":
            step_rew = compute_pure_time_reward(
                prog_dp,
                done_code,
                is_fin,
                is_fail,
                prog_reward_scale=prog_reward_scale,
                time_penalty=time_penalty,
                finish_bonus=finish_bonus,
                fail_penalty=fail_penalty,
            )
        else:
            step_rew = raw_rew

        r0_raw = float(step_rew[0].item())
        raw_rew_list.append(r0_raw)
        if pbrs_shaper is not None:
            p_delta = pbrs_shaper.compute_shaping_reward(obs[:1], next_obs[:1], _final_obs[:1], done_code[:1])
            pbrs_rew_list.append(r0_raw + float(p_delta[0].item()))
        else:
            pbrs_rew_list.append(r0_raw)

        if has_coll_stats:
            _wh_t, _rs_t = adapter.get_slot_collision_stats()
            max_rescues = max(max_rescues, int(_rs_t[0].item()))
        if has_slam_stats:
            _hs_t = adapter.get_slot_heavy_wall_slams()
            max_heavy_slams = max(max_heavy_slams, int(_hs_t[0].item()))
        raw_rs = info.get("rescues")
        if isinstance(raw_rs, torch.Tensor):
            max_rescues = max(max_rescues, int(raw_rs[0].item()))
        raw_hs = info.get("heavy_wall_slams")
        if isinstance(raw_hs, torch.Tensor):
            max_heavy_slams = max(max_heavy_slams, int(raw_hs[0].item()))

        p0_m = float(prog_m[0].item())
        p0_frac = float(prog_frac[0].item())
        max_dist_m = max(max_dist_m, p0_m)
        raw_ms = info.get("race_ms")
        cur_ms = int(raw_ms[0].item()) if isinstance(raw_ms, torch.Tensor) else ((step_idx + 1) * dec_ms)
        prog_m_list.append(p0_m)
        elapsed_s_list.append(float(cur_ms) / 1000.0)

        d0 = int(done_code[0].item())
        done_last = d0
        last_final_obs = _final_obs[0].detach().clone()
        if cap_fn is not None and go_explore_bank is not None and d0 == 0 and max_rescues == 0:
            b_id = go_explore_bank.bucket_for_progress(p0_frac)
            if b_id is not None and b_id not in captured_buckets:
                try:
                    snap = cap_fn([0])
                except TypeError:
                    snap = cap_fn(indices=[0])
                go_explore_bank.maybe_record(
                    progress_frac=p0_frac,
                    dist_m=p0_m,
                    score=compute_go_explore_bucket_score(p0_m, float(cur_ms) / 1000.0),
                    snapshot=snap,
                    step_idx=step_idx,
                    source_tag=go_explore_source_tag,
                    zero_heavy_slam=(max_heavy_slams == 0),
                )
                captured_buckets.add(b_id)

        if bool(is_fin[0].item()):
            finished = True
            race_ms = cur_ms
            break
        if d0 != 0:
            race_ms = cur_ms
            break

        prev_prog_m = prog_m
        obs = next_obs

    airborne_delta = max(0, _get_adapter_airborne_starts(adapter) - airborne_before)
    raw_rew_t = torch.tensor(raw_rew_list, dtype=torch.float32, device=dev)
    pbrs_rew_t = torch.tensor(pbrs_rew_list, dtype=torch.float32, device=dev)
    return {
        "path": str(p),
        "obs": torch.stack(obs_list, dim=0) if obs_list else torch.zeros((0, obs_dim), device=dev),
        "actions": torch.stack(act_list, dim=0) if act_list else torch.zeros((0, num_heads), device=dev),
        "rewards": pbrs_rew_t if pbrs_shaper is not None else raw_rew_t,
        "raw_rewards": raw_rew_t,
        "pbrs_applied": pbrs_shaper is not None,
        "done_last": int(done_last),
        "final_obs": last_final_obs,
        "prog_m_seq": np.asarray(prog_m_list, dtype=np.float64),
        "elapsed_s_seq": np.asarray(elapsed_s_list, dtype=np.float64),
        "finished": bool(finished),
        "race_ms": int(race_ms),
        "max_dist_m": float(max_dist_m),
        "heavy_slams": int(max_heavy_slams),
        "rescues": int(max_rescues),
        "airborne_starts": int(airborne_delta),
        "buckets_captured": len(captured_buckets),
        "json_info": jinfo,
    }


class V22PBRSTimeShaper:
    """Potential-Based Reward Shaping (Ng et al. 1999) compressing Critic targets into millisecond residuals.

    Builds a dense ``num_bins`` (default 2048) device-resident lookup table ``ref_time_lut`` of
    reference remaining time-to-finish ``T_ref(p)`` over ``p in [0, total_len]`` from a STRICT
    Scheme A self-produced PB trajectory.

    Defines ``Phi(s) = -pbrs_coef * T_ref(p(s))`` (with ``Phi(s_term) = 0`` strictly on ``done == 1``
    and ``Phi(s_final)`` evaluated on ``final_obs`` on ``done == 2`` truncations), and adds
    ``F(s_t, s_{t+1}) = gamma * Phi(s_{t+1}) - Phi(s_t)`` to rollout rewards.
    """

    def __init__(
        self,
        ref_time_lut: torch.Tensor,
        *,
        total_len: float,
        obs_total_len: float | None = None,
        pbrs_coef: float,
        gamma: float,
        source_path: str = "",
        is_geometry_cold_start: bool = False,
        best_time_s: float | None = None,
    ) -> None:
        lut = ref_time_lut.detach().float().reshape(-1).contiguous()
        if int(lut.numel()) < 2:
            raise ValueError("ref_time_lut must contain at least 2 bins")
        self.ref_time_lut = lut
        self.num_bins = int(lut.numel())
        self.total_len = max(1.0, float(total_len))
        # Exact denominator used by k_obs.py to compute obs[..., 42] = route_dist / obs_total_len;
        # keeps potential_from_obs(obs) locked to native engine route_dist even when centerline arc length != total_route_m!
        self.obs_total_len = (
            max(1.0, float(obs_total_len))
            if (obs_total_len is not None and float(obs_total_len) > 1.0)
            else self.total_len
        )
        self.pbrs_coef = float(pbrs_coef)
        self.gamma = float(gamma)
        self.source_path = str(source_path)
        self.is_geometry_cold_start = bool(is_geometry_cold_start)
        if best_time_s is not None:
            self.best_time_s = float(best_time_s)
        elif self.is_geometry_cold_start:
            self.best_time_s = float("inf")
        else:
            self.best_time_s = float(lut[0].item())
        self.num_promotions: int = 0

    def to(self, device: torch.device | str) -> "V22PBRSTimeShaper":
        self.ref_time_lut = self.ref_time_lut.to(device=device, dtype=torch.float32)
        return self

    def lookup_ref_time(self, progress_m: torch.Tensor) -> torch.Tensor:
        """Piecewise linear interpolation of ``T_ref(p)`` (seconds remaining) on device (zero sync)."""
        dev = self.ref_time_lut.device
        p = progress_m.to(device=dev, dtype=torch.float32)
        u = torch.clamp(p / self.total_len, 0.0, 1.0) * float(self.num_bins - 1)
        idx0 = torch.floor(u).to(dtype=torch.long).clamp(0, self.num_bins - 2)
        idx1 = idx0 + 1
        frac = u - idx0.to(dtype=torch.float32)
        t0 = self.ref_time_lut.index_select(0, idx0.reshape(-1)).reshape(p.shape)
        t1 = self.ref_time_lut.index_select(0, idx1.reshape(-1)).reshape(p.shape)
        return t0 + frac * (t1 - t0)

    def potential_from_progress(self, progress_m: torch.Tensor) -> torch.Tensor:
        """Return ``Phi(p) = -pbrs_coef * T_ref(p)``."""
        return -self.pbrs_coef * self.lookup_ref_time(progress_m)

    def potential_from_obs(self, obs: torch.Tensor) -> torch.Tensor:
        """Read ``obs[..., 42]`` (`total_progress`) and recover native ``route_dist`` via ``obs_total_len``."""
        prog_m = obs[..., 42].float() * self.obs_total_len
        return self.potential_from_progress(prog_m)

    def compute_shaping_reward(
        self,
        cur_obs: torch.Tensor,
        next_obs: torch.Tensor,
        final_obs: torch.Tensor,
        done_code: torch.Tensor,
        *,
        cur_progress_m: torch.Tensor | None = None,
        next_progress_m: torch.Tensor | None = None,
        final_progress_m: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """Compute exact PBRS ``gamma * Phi(s') - Phi(s)`` honoring ``done==1`` (0) & ``done==2`` (final_obs)."""
        phi_cur = (
            self.potential_from_progress(cur_progress_m)
            if cur_progress_m is not None
            else self.potential_from_obs(cur_obs)
        )
        phi_running = (
            self.potential_from_progress(next_progress_m)
            if next_progress_m is not None
            else self.potential_from_obs(next_obs)
        )
        phi_trunc = (
            self.potential_from_progress(final_progress_m)
            if final_progress_m is not None
            else self.potential_from_obs(final_obs)
        )
        d = done_code.to(device=phi_cur.device)
        phi_next = torch.zeros_like(phi_cur)
        phi_next = torch.where(d == 0, phi_running, phi_next)
        phi_next = torch.where(d == 2, phi_trunc, phi_next)
        # d == 1 strictly leaves phi_next == 0.0 (Ng et al. 1999 terminal potential invariant!)
        return self.gamma * phi_next - phi_cur

    @classmethod
    def from_replay_profile(
        cls,
        prog_m_seq: Sequence[float] | np.ndarray,
        elapsed_s_seq: Sequence[float] | np.ndarray,
        *,
        total_len: float,
        obs_total_len: float | None = None,
        pbrs_coef: float,
        gamma: float,
        num_bins: int = 2048,
        device: torch.device | str = "cpu",
        source_path: str = "",
    ) -> "V22PBRSTimeShaper":
        """Construct dense ``num_bins`` remaining-time LUT from a replayed ``(prog_m, elapsed_s)`` profile."""
        pm = np.asarray(prog_m_seq, dtype=np.float64).reshape(-1)
        ts = np.asarray(elapsed_s_seq, dtype=np.float64).reshape(-1)
        if pm.size < 2 or ts.size != pm.size:
            raise ValueError("Replay profile must have >= 2 matching (prog_m, elapsed_s) points")
        eff_total_len = max(1.0, float(total_len), float(pm.max()))
        pm_mono = np.maximum.accumulate(np.clip(pm, 0.0, eff_total_len))
        t_total = float(ts[-1])
        bins = max(2, int(num_bins))
        p_grid = np.linspace(0.0, eff_total_len, bins, dtype=np.float64)
        elapsed_grid = np.interp(p_grid, pm_mono, ts)
        rem_time_grid = np.maximum(0.0, t_total - elapsed_grid)
        rem_time_grid[-1] = 0.0
        lut_t = torch.as_tensor(rem_time_grid, dtype=torch.float32, device=torch.device(device))
        return cls(
            lut_t,
            total_len=eff_total_len,
            obs_total_len=obs_total_len,
            pbrs_coef=float(pbrs_coef),
            gamma=float(gamma),
            source_path=source_path,
        )

    @classmethod
    def from_json(
        cls,
        adapter: Any,
        json_path: str | Path,
        *,
        total_len: float,
        obs_total_len: float | None = None,
        pbrs_coef: float,
        gamma: float,
        num_bins: int = 2048,
        action_repeat: int = 2,
        key_mode: str = "direct",
        device: torch.device | str = "cpu",
        go_explore_bank: V22GoExploreBank | None = None,
        capture_go_explore: bool = False,
    ) -> tuple["V22PBRSTimeShaper", dict[str, Any]]:
        """Replay a STRICT Scheme A self-produced PB JSON once to build ``V22PBRSTimeShaper``."""
        p = assert_scheme_a_path(json_path, flag_name="--ref-pb-json")
        rep = replay_json_on_adapter(
            adapter,
            p,
            action_repeat=action_repeat,
            key_mode=key_mode,
            track_length_m=total_len,
            go_explore_bank=go_explore_bank,
            capture_go_explore=capture_go_explore,
            go_explore_source_tag="ref_pb_seed",
            device=torch.device(device),
        )
        shaper = cls.from_replay_profile(
            rep["prog_m_seq"],
            rep["elapsed_s_seq"],
            total_len=total_len,
            obs_total_len=obs_total_len,
            pbrs_coef=pbrs_coef,
            gamma=gamma,
            num_bins=num_bins,
            device=device,
            source_path=str(p),
        )
        if int(rep.get("heavy_slams", 0)) > 0 or int(rep.get("rescues", 0)) > 0:
            # Keep initial spatial progress-time LUT for guidance, but allow the very first
            # truly clean (heavy_slams==0, rescues==0) Phase-2 finish to immediately hot-promote!
            shaper.best_time_s = float("inf")
        return shaper, rep

    @classmethod
    def from_centerline_geometry(
        cls,
        centerline_table: Any,
        *,
        kart_max_lat_g: float = 1.65,
        v_top_mps: float = 82.0,
        v_min_mps: float = 22.0,
        grade_accel_factor: float = 0.25,
        gamma: float = 0.998,
        pbrs_coef: float | None = None,
        coef: float | None = None,
        num_bins: int = 2048,
        laps: int = 2,
        total_len: float | None = None,
        obs_total_len: float | None = None,
        device: torch.device | str = "cpu",
    ) -> "V22PBRSTimeShaper":
        """Build a pure-geometry cold-start remaining-time LUT ``T_geom(p)`` from ``V22CenterlineTable``.

        STRICT Scheme A: uses ONLY static track 3D curvature ``kappa(p)`` and slope ``dy/ds`` — zero
        external trajectories, works from step 0 on any brand-new map, and yields a strictly
        monotonically decreasing remaining-time profile ``T_geom(0) > ... > T_geom(L) == 0``.
        """
        eff_coef = float(pbrs_coef if pbrs_coef is not None else (coef if coef is not None else 0.045))
        lap_len = max(1.0, float(getattr(centerline_table, "lap_length", 1000.0)))
        eff_total_len = (
            max(1.0, float(total_len))
            if (total_len is not None and float(total_len) > 1.0)
            else lap_len * float(max(1, int(laps)))
        )
        pos_np = centerline_table.lut_pos.detach().cpu().numpy().astype(np.float64)
        n_ring = max(4, int(pos_np.shape[0]) - 1)
        ring = pos_np[:n_ring]
        ds_lap = lap_len / float(n_ring)

        # Central differences on closed 1-lap ring for 3D curvature kappa(s) and slope dy/ds
        prv = np.roll(ring, 1, axis=0)
        nxt = np.roll(ring, -1, axis=0)
        d1 = (nxt - prv) / max(2.0 * ds_lap, 1e-4)
        d2 = (nxt - 2.0 * ring + prv) / max(ds_lap * ds_lap, 1e-4)
        # Horizontal curvature kappa = |x' z'' - z' x''| / (x'^2 + z'^2)^(3/2)
        h_spd = np.hypot(d1[:, 0], d1[:, 2])
        h_spd_safe = np.maximum(h_spd, 1e-3)
        kappa_raw = np.abs(d1[:, 0] * d2[:, 2] - d1[:, 2] * d2[:, 0]) / (h_spd_safe ** 3)
        # Mild circular smoothing over ~5 samples to suppress mesh quantization noise
        win = min(5, n_ring)
        if win >= 3:
            k_pad = np.concatenate([kappa_raw[-(win // 2):], kappa_raw, kappa_raw[: (win // 2)]])
            kappa = np.convolve(k_pad, np.ones(win, dtype=np.float64) / float(win), mode="valid")[:n_ring]
        else:
            kappa = kappa_raw
        slope = np.clip(d1[:, 1] / np.maximum(np.linalg.norm(d1, axis=1), 1e-3), -0.35, 0.35)

        a_lat_max = max(0.2, float(kart_max_lat_g)) * 9.80665
        v_top = max(5.0, float(v_top_mps))
        v_min = max(1.0, min(v_top, float(v_min_mps)))
        v_lat = np.minimum(v_top, np.sqrt(a_lat_max / np.maximum(kappa, 1e-5)))
        v_lap = np.clip(v_lat * (1.0 - float(grade_accel_factor) * slope), v_min, v_top)

        # Forward-backward longitudinal acceleration / braking envelope pass (closed loop, 2 wraps)
        a_acc = 14.0
        a_brk = 24.0
        v_prof = v_lap.copy()
        for _ in range(2):
            for i in range(n_ring):
                ip = (i - 1) % n_ring
                v_prof[i] = min(v_prof[i], math.sqrt(v_prof[ip] * v_prof[ip] + 2.0 * a_acc * ds_lap))
            for i in range(n_ring - 1, -1, -1):
                inxt = (i + 1) % n_ring
                v_prof[i] = min(v_prof[i], math.sqrt(v_prof[inxt] * v_prof[inxt] + 2.0 * a_brk * ds_lap))
        v_prof = np.clip(v_prof, v_min, v_top)

        # Resample speed profile across full multi-lap race length [0, eff_total_len] on num_bins grid
        bins = max(2, int(num_bins))
        p_grid = np.linspace(0.0, eff_total_len, bins, dtype=np.float64)
        s_ring_grid = np.linspace(0.0, lap_len, n_ring + 1, dtype=np.float64)
        v_ring_closed = np.append(v_prof, v_prof[0])
        p_mod = np.mod(p_grid, lap_len)
        v_grid = np.interp(p_mod, s_ring_grid, v_ring_closed)
        v_grid = np.clip(v_grid, v_min, v_top)

        # Backward trapezoid integration -> strictly decreasing remaining time T_geom(p) with T_geom(L) == 0
        dp = eff_total_len / float(bins - 1)
        inv_v = 1.0 / v_grid
        seg_dt = 0.5 * (inv_v[:-1] + inv_v[1:]) * dp
        rem_time_grid = np.zeros((bins,), dtype=np.float64)
        rem_time_grid[:-1] = np.cumsum(seg_dt[::-1])[::-1]
        rem_time_grid[-1] = 0.0
        lut_t = torch.as_tensor(rem_time_grid, dtype=torch.float32, device=torch.device(device))
        return cls(
            lut_t,
            total_len=eff_total_len,
            obs_total_len=obs_total_len,
            pbrs_coef=eff_coef,
            gamma=float(gamma),
            source_path="centerline_geometry",
            is_geometry_cold_start=True,
            best_time_s=float("inf"),
        )

    def update_profile_monotonic(
        self,
        prog_m_seq: Sequence[float] | np.ndarray,
        elapsed_s_seq: Sequence[float] | np.ndarray,
        total_time_s: float | None = None,
        *,
        min_improve_s: float = 0.016,
        heavy_slams: int = 0,
        rescues: int = 0,
        airborne_starts: int = 0,
        clean_ok: bool = True,
        source_path: str = "",
    ) -> bool:
        """Monotonically hot-promote ``ref_time_lut`` when a clean self-produced finish beats ``best_time_s`` by ``> min_improve_s``."""
        if (not bool(clean_ok)) or int(heavy_slams) > 0 or int(rescues) > 0 or int(airborne_starts) > 0:
            return False
        pm = np.asarray(prog_m_seq, dtype=np.float64).reshape(-1)
        ts = np.asarray(elapsed_s_seq, dtype=np.float64).reshape(-1)
        if pm.size < 2 or ts.size != pm.size:
            return False
        t_new = float(total_time_s) if total_time_s is not None else float(ts[-1])
        if (not math.isfinite(t_new)) or t_new <= 0.0:
            return False
        if (not self.is_geometry_cold_start) and (t_new >= self.best_time_s - float(min_improve_s)):
            return False

        eff_total_len = self.total_len
        pm_mono = np.maximum.accumulate(np.clip(pm, 0.0, eff_total_len))
        p_grid = np.linspace(0.0, eff_total_len, self.num_bins, dtype=np.float64)
        elapsed_grid = np.interp(p_grid, pm_mono, ts)
        rem_time_grid = np.maximum(0.0, t_new - elapsed_grid)
        rem_time_grid[-1] = 0.0
        new_lut = torch.as_tensor(rem_time_grid, dtype=torch.float32, device=self.ref_time_lut.device)
        self.ref_time_lut.copy_(new_lut)
        self.best_time_s = t_new
        self.is_geometry_cold_start = False
        self.num_promotions += 1
        if source_path:
            self.source_path = str(source_path)
        return True


class V22ExitFeedbackScanner:
    """Periodic bidirectional ExIt scanner ingesting newly produced 0-ULP JSONs into SIL (STRICT Scheme A)."""

    def __init__(self, feedback_dir: str | Path) -> None:
        self.feedback_dir = assert_scheme_a_path(feedback_dir, flag_name="--exit-feedback-dir")
        self.seen_mtimes: dict[str, float] = {}
        self.total_ingested: int = 0

    def scan_and_ingest(
        self,
        adapter: Any,
        sil_buffer: V22SelfImitationBuffer,
        *,
        go_explore_bank: V22GoExploreBank | None = None,
        capture_go_explore: bool = False,
        pbrs_shaper: V22PBRSTimeShaper | None = None,
        sil_max_heavy_slams: int = 0,
        action_repeat: int = 2,
        key_mode: str = "direct",
        track_length_m: float = 2800.0,
        pure_time_reward: bool = True,
        prog_reward_scale: float = 0.05,
        time_penalty: float = 0.045,
        finish_bonus: float = 50.0,
        fail_penalty: float = 5.0,
        device: torch.device | None = None,
        baseline_time_s: float | None = None,
        min_sector_improvement_s: float = 0.0,
        strict_clean: bool = False,
    ) -> int:
        """Scan ``feedback_dir`` for new self-produced 8ms JSONs, replay them, feed SIL & hot-promote PBRS."""
        assert_scheme_a_path(self.feedback_dir, flag_name="--exit-feedback-dir")
        if not self.feedback_dir.exists() or not self.feedback_dir.is_dir():
            return 0

        candidates = sorted(
            (p for p in self.feedback_dir.glob("*.json") if p.is_file() and not p.name.endswith(".meta.json")),
            key=lambda p: p.stat().st_mtime,
        )
        ingested = 0
        for p in candidates:
            assert_scheme_a_path(p, flag_name="--exit-feedback-dir file")
            key = str(p.resolve())
            mtime = float(p.stat().st_mtime)
            if self.seen_mtimes.get(key) == mtime:
                continue
            # Peek whether JSON is a trajectory containing 'ticks'
            try:
                head_txt = p.read_text(encoding="utf-8")
                doc_obj = json.loads(head_txt)
            except Exception:
                continue
            if not isinstance(doc_obj, dict) or not isinstance(doc_obj.get("ticks"), list) or not doc_obj["ticks"]:
                self.seen_mtimes[key] = mtime
                continue

            rep = replay_json_on_adapter(
                adapter,
                p,
                action_repeat=action_repeat,
                key_mode=key_mode,
                track_length_m=track_length_m,
                pure_time_reward=pure_time_reward,
                prog_reward_scale=prog_reward_scale,
                time_penalty=time_penalty,
                finish_bonus=finish_bonus,
                fail_penalty=fail_penalty,
                go_explore_bank=go_explore_bank,
                capture_go_explore=capture_go_explore,
                go_explore_source_tag="exit_feedback",
                pbrs_shaper=pbrs_shaper,
                device=device,
            )
            obs_t = rep["obs"]
            act_t = rep["actions"]
            raw_rew_t = rep["raw_rewards"]
            if int(raw_rew_t.shape[0]) > 0:
                is_fin = bool(rep["finished"])
                race_s = float(rep["race_ms"]) / 1000.0
                rep_slams = int(rep.get("heavy_slams", 0))
                rep_rescues = int(rep.get("rescues", 0))
                rep_airborne = int(rep.get("airborne_starts", 0))
                # P0-1: Strict collision/rescue/airborne gate before ExIt SIL admission & PBRS promotion
                rep_wall_hits = int(rep.get("wall_hits", 0))
                clean_exit_ok = (rep_rescues == 0) and (rep_slams <= int(sil_max_heavy_slams)) and (rep_airborne == 0)
                if strict_clean:
                    clean_exit_ok = clean_exit_ok and rep_wall_hits == 0
                if baseline_time_s is not None and is_fin:
                    clean_exit_ok = clean_exit_ok and race_s < float(baseline_time_s) - float(min_sector_improvement_s)
                if pbrs_shaper is not None and is_fin and clean_exit_ok:
                    promoted = pbrs_shaper.update_profile_monotonic(
                        rep["prog_m_seq"],
                        rep["elapsed_s_seq"],
                        total_time_s=race_s,
                        heavy_slams=rep_slams,
                        rescues=rep_rescues,
                        airborne_starts=rep_airborne,
                        source_path=str(p),
                    )
                    if promoted:
                        sil_buffer.recompute_pbrs_returns(pbrs_shaper)
                if clean_exit_ok:
                    score = (10_000.0 - race_s) if is_fin else float(raw_rew_t.sum().item())
                    added = sil_buffer.add_episode(
                        obs_t,
                        act_t,
                        raw_rew_t,
                        score=score,
                        dist_m=float(rep["max_dist_m"]),
                        clean_finish=True if is_fin else False,
                        pbrs_shaper=pbrs_shaper,
                        rewards_include_pbrs=False,
                        final_obs=rep.get("final_obs"),
                        is_truncated=(int(rep.get("done_last", 0)) == 2),
                    )
                    if added:
                        ingested += 1
                        self.total_ingested += 1
            self.seen_mtimes[key] = mtime
        return ingested


def load_frozen_teacher_model(
    ckpt_path: str | Path,
    *,
    device: torch.device,
) -> nn.Module:
    """Load a frozen V22 teacher model from a STRICT Scheme A checkpoint (``strict=True``)."""
    p = assert_scheme_a_path(ckpt_path, flag_name="--teacher-ckpt")
    ckpt = torch.load(p, map_location=device, weights_only=False)
    mcfg = dict(ckpt.get("model_config") or {})
    cargs = dict(ckpt.get("args") or {})
    arch = str(mcfg.get("arch") or ckpt.get("arch") or cargs.get("arch") or "macro_transformer")
    preset = str(cargs.get("model_preset") or "default")
    use_obs_norm = bool(mcfg.get("use_obs_norm", cargs.get("norm_obs", True)))
    head_mode = str(mcfg.get("head_mode") or cargs.get("head_mode") or "independent")
    teacher = build_v22_model(
        arch=arch,
        preset=preset,
        obs_dim=int(mcfg.get("obs_dim", V22_OBS_DIM)),
        num_heads=int(mcfg.get("num_heads", V22_NUM_HEADS)),
        hidden=int(mcfg.get("hidden", 0)),
        num_blocks=int(mcfg.get("num_blocks", 0)),
        ffn_mult=int(mcfg.get("ffn_mult", 0)),
        d_model=int(mcfg.get("d_model", 0)),
        n_heads=int(mcfg.get("n_heads", 0)),
        tf_layers=int(mcfg.get("tf_layers", 0)),
        tf_ffn_mult=int(mcfg.get("tf_ffn_mult", 0)),
        strat_dim=int(mcfg.get("strat_dim", 0)),
        logit_clamp=float(mcfg.get("logit_clamp", 12.0)),
        obs_norm_clip=float(mcfg.get("obs_norm_clip", cargs.get("obs_norm_clip", 10.0))),
        use_obs_norm=use_obs_norm,
        head_mode=head_mode,
        ar_hidden=int(mcfg.get("ar_hidden", 64)),
        aux_phys_coef=float(mcfg.get("aux_phys_coef", 0.0)),
        kart_profile_cond=bool(mcfg.get("kart_profile_cond", False)),
    ).to(device)
    teacher.load_state_dict(ckpt["model_state_dict"], strict=True)
    teacher.eval()
    for param in teacher.parameters():
        param.requires_grad_(False)
    return teacher


# ---------------------------------------------------------------------------
# Adapter Interoperability Helpers (handles real V22ToggleEnvAdapter & Mocks)
# ---------------------------------------------------------------------------

def _unpack_reset(reset_out: Any) -> tuple[torch.Tensor, dict[str, Any]]:
    if isinstance(reset_out, tuple):
        obs = reset_out[0]
        info = reset_out[1] if len(reset_out) > 1 and isinstance(reset_out[1], dict) else {}
        return obs, info
    return reset_out, {}


def _unpack_step(
    step_out: Any,
    *,
    prev_obs: torch.Tensor,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, dict[str, Any]]:
    """Normalize adapter `.step(act)` outputs into `(next_obs, reward, done_code, final_obs, info)`.

    Supports:
      - Native `V22ToggleEnvAdapter` 3-tuple `(next_obs [B,122], final_obs [B,122], tail [B,6])`:
          * `tail[:, 0]` = reward
          * `tail[:, 1]` = done_code (`0`=running, `1`=terminal, `2`=truncation)
          * `tail[:, 2]` = outcome_code (`1`=finish, `2`=offtrack/fall, `3`=stall, `5`=trunc)
          * `tail[:, 3]` = `route_dist` (meters)
          * `tail[:, 4]` = `decision_steps`
          * `tail[:, 5]` = `race_ms`
      - 4-tuple `(obs, reward, done, info)` where `done` is int code `{0, 1, 2}` (or bool)
        and `info` may carry `final_obs` / `truncated`.
      - 5-tuple `(obs, reward, done, final_obs, info)` OR Gymnasium `(obs, reward, terminated, truncated, info)`.
    """
    _ = prev_obs
    if not isinstance(step_out, tuple) or len(step_out) < 3:
        raise TypeError(f"Unsupported adapter.step() return type: {type(step_out)}")

    next_obs = step_out[0]
    info: dict[str, Any] = {}
    final_obs: torch.Tensor | None = None

    # Native V22ToggleEnvAdapter 3-tuple: (next_obs [B,122], final_obs [B,122], tail [B,6])
    if (
        len(step_out) == 3
        and isinstance(step_out[1], torch.Tensor)
        and isinstance(step_out[2], torch.Tensor)
        and step_out[1].shape == next_obs.shape
        and step_out[2].ndim == 2
        and step_out[2].shape[-1] >= 6
    ):
        final_obs = step_out[1]
        tail = step_out[2]
        reward = tail[:, 0].float()
        done_code = tail[:, 1].round().to(dtype=torch.int8)
        outcome = tail[:, 2].round().to(dtype=torch.int8)
        info = {
            "progress_m": tail[:, 3].float(),
            "decision_steps": tail[:, 4].float(),
            "race_ms": tail[:, 5].round().to(dtype=torch.int64),
            "is_finish": outcome == 1,
            "is_fail": (outcome == 2) | (outcome == 3),
            "offtrack": outcome == 2,
            "from_v22_tail": True,
        }
        return next_obs, reward, done_code, final_obs, info

    reward = step_out[1]
    if len(step_out) == 4:
        raw_done = step_out[2]
        info = step_out[3] if isinstance(step_out[3], dict) else {}
        if raw_done.dtype == torch.bool:
            trunc = info.get("truncated")
            if isinstance(trunc, torch.Tensor):
                done_code = torch.where(trunc.bool(), torch.full_like(raw_done, 2, dtype=torch.int8), raw_done.to(torch.int8))
            else:
                done_code = raw_done.to(torch.int8)
        else:
            done_code = raw_done.to(dtype=torch.int8)
        if isinstance(info.get("final_obs"), torch.Tensor):
            final_obs = info["final_obs"]
    elif len(step_out) >= 5:
        third, fourth = step_out[2], step_out[3]
        info = step_out[4] if isinstance(step_out[4], dict) else {}
        # Distinguish `(obs, rew, done, final_obs, info)` vs Gymnasium `(obs, rew, term, trunc, info)`
        if isinstance(fourth, torch.Tensor) and fourth.ndim == next_obs.ndim and fourth.shape == next_obs.shape:
            done_code = third.to(dtype=torch.int8)
            final_obs = fourth
        else:
            term_b = third.bool()
            trunc_b = fourth.bool()
            done_code = torch.zeros_like(term_b, dtype=torch.int8)
            done_code = torch.where(term_b, torch.ones_like(done_code), done_code)
            done_code = torch.where(trunc_b & (~term_b), torch.full_like(done_code, 2), done_code)
            if isinstance(info.get("final_obs"), torch.Tensor):
                final_obs = info["final_obs"]
    else:
        done_code = step_out[2].to(dtype=torch.int8)

    if final_obs is None:
        final_obs = next_obs
    return next_obs, reward.float(), done_code, final_obs, info


def _extract_step_signals(
    next_obs: torch.Tensor,
    done_code: torch.Tensor,
    info: dict[str, Any],
    *,
    prev_progress_m: torch.Tensor,
    track_length_m: float,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """Extract `(progress_m, prog_delta_m, is_finish, is_fail, progress_frac)` as GPU tensors."""
    dev = next_obs.device
    bsz = next_obs.shape[0]

    raw_prog_m = info.get("progress_m")
    if raw_prog_m is None:
        raw_prog_m = info.get("dist_m")
    if isinstance(raw_prog_m, torch.Tensor):
        progress_m = raw_prog_m.to(device=dev, dtype=torch.float32).reshape(bsz)
        progress_frac = progress_m / max(1.0, float(track_length_m))
    else:
        # obs[..., 42] is locked `total_progress` in V22 122-d contract
        progress_frac = next_obs[:, 42].float()
        progress_m = progress_frac * float(track_length_m)

    raw_delta = info.get("prog_delta_m")
    if isinstance(raw_delta, torch.Tensor):
        prog_delta_m = raw_delta.to(device=dev, dtype=torch.float32).reshape(bsz)
    else:
        # If an episode reset on this step, avoid negative wrap delta
        raw_dp = progress_m - prev_progress_m
        prog_delta_m = torch.where(done_code == 0, raw_dp, torch.clamp(raw_dp, min=0.0))

    raw_fin = info.get("is_finish")
    if raw_fin is None:
        raw_fin = info.get("finished")
    if isinstance(raw_fin, torch.Tensor):
        is_finish = raw_fin.to(device=dev).bool().reshape(bsz)
    else:
        is_finish = (done_code == 1) & (progress_frac >= 0.99)

    raw_fail = info.get("is_fail")
    if raw_fail is None:
        raw_fail = info.get("failed")
    if isinstance(raw_fail, torch.Tensor):
        is_fail = raw_fail.to(device=dev).bool().reshape(bsz)
    else:
        is_fail = (done_code == 1) & (~is_finish)

    return progress_m, prog_delta_m, is_finish, is_fail, progress_frac


def _get_adapter_airborne_starts(adapter: Any, info: dict[str, Any] | None = None) -> int:
    """Read airborne boost start audit counter from adapter or step info."""
    if isinstance(info, dict):
        for k in ("airborne_starts", "airborneStarts"):
            if k in info and info[k] is not None:
                v = info[k]
                return int(v.item()) if isinstance(v, torch.Tensor) else int(v)
    if hasattr(adapter, "get_audit_stats"):
        stats = adapter.get_audit_stats()
        if isinstance(stats, dict):
            for k in ("airborne_starts", "airborneStarts"):
                if k in stats and stats[k] is not None:
                    return int(stats[k])
    val = getattr(adapter, "airborne_starts", 0)
    return int(val.item()) if isinstance(val, torch.Tensor) else int(val or 0)


# ---------------------------------------------------------------------------
def _resolve_obs_total_progress_len_m(*adapters: Any, fallback: float = 2800.0) -> float:
    """Resolve exact denominator ``cl.lap_length * laps`` used by ``k_obs.py`` for ``obs[..., 42]``."""
    for adapter in adapters:
        if adapter is None:
            continue
        cl = getattr(getattr(adapter, "assembler", None), "centerline", None)
        if cl is None:
            continue
        cl_lap = getattr(cl, "lap_length", None) or getattr(cl, "total_len", None)
        if isinstance(cl_lap, (int, float)) and float(cl_lap) > 1.0:
            vec_env = getattr(adapter, "vec_env", None) or getattr(adapter, "env", None)
            laps = float(
                max(
                    1,
                    int(
                        getattr(vec_env, "env_laps", None)
                        or getattr(getattr(vec_env, "options", None), "laps", None)
                        or 2
                    ),
                )
            )
            return float(cl_lap) * laps
    return max(1.0, float(fallback))


def _resolve_adapter_track_length_m(*adapters: Any, fallback: float = 2800.0) -> float:
    """Resolve true multi-lap track length in meters from adapter/centerline/vec_env metadata."""
    for adapter in adapters:
        if adapter is None:
            continue
        direct = getattr(adapter, "track_length_m", None)
        if isinstance(direct, (int, float)) and float(direct) > 1.0:
            return float(direct)
        vec_env = getattr(adapter, "vec_env", None) or getattr(adapter, "env", None)
        laps = float(
            max(
                1,
                int(
                    getattr(vec_env, "env_laps", None)
                    or getattr(getattr(vec_env, "options", None), "laps", None)
                    or 2
                ),
            )
        )
        if vec_env is not None:
            tot = getattr(vec_env, "total_route_m", None)
            if isinstance(tot, (int, float)) and float(tot) > 1.0:
                return float(tot)
        cl = getattr(getattr(adapter, "assembler", None), "centerline", None)
        if cl is not None:
            cl_lap = getattr(cl, "total_len", None) or getattr(cl, "lap_length", None)
            if isinstance(cl_lap, (int, float)) and float(cl_lap) > 1.0:
                return float(cl_lap) * laps
        if vec_env is not None:
            for attr in ("route_len", "lap_length"):
                val = getattr(vec_env, attr, None)
                if isinstance(val, (int, float)) and float(val) > 1.0:
                    return float(val) * laps
            for meta_attr in ("meta", "gpu_meta", "route_meta"):
                m = getattr(vec_env, meta_attr, None)
                if m is None:
                    continue
                if isinstance(m, dict):
                    for k in ("total_length_m", "total_len", "total_route_m"):
                        v = m.get(k)
                        if isinstance(v, (int, float)) and float(v) > 1.0:
                            return float(v)
                    for k in ("lap_length", "lap_distance", "route_len"):
                        v = m.get(k)
                        if isinstance(v, (int, float)) and float(v) > 1.0:
                            return float(v) * laps
                else:
                    for k in ("lap_length", "lap_distance", "route_len", "total_len"):
                        v = getattr(m, k, None)
                        if isinstance(v, (int, float)) and float(v) > 1.0:
                            return float(v) * laps
    return float(fallback)


def parse_milestone_steps(spec: str | None) -> list[int]:
    """Parse comma-separated milestone step thresholds (e.g. '25000000,60000000,120000000' or '')."""
    if not spec or not str(spec).strip():
        return []
    out: set[int] = set()
    for raw in str(spec).split(","):
        tok = raw.strip()
        if not tok:
            continue
        upper = tok.upper()
        if upper.endswith("M"):
            val = int(round(float(upper[:-1]) * 1_000_000))
        elif upper.endswith("K"):
            val = int(round(float(upper[:-1]) * 1_000))
        else:
            val = int(tok)
        if val > 0:
            out.add(val)
    return sorted(out)


def format_milestone_ckpt_name(step: int) -> str:
    """Format permanent milestone checkpoint filename (`ckpt_25M.pt`, `ckpt_500K.pt`, or `ckpt_<N>.pt`)."""
    s = int(step)
    if s >= 1_000_000 and s % 1_000_000 == 0:
        return f"ckpt_{s // 1_000_000}M.pt"
    if s >= 1_000 and s % 1_000 == 0:
        return f"ckpt_{s // 1_000}K.pt"
    return f"ckpt_{s}.pt"


# ---------------------------------------------------------------------------
# Canonical `strict=True` 8ms Fingering JSON Exporter (Adapter-First + Fallback)
# ---------------------------------------------------------------------------

def export_v22_8ms_fingering_json(
    out_json_path: Path,
    *,
    actions_6head: np.ndarray,
    track: str,
    kart: int,
    key_mode: str,
    race_ms: int,
    finished: bool,
    action_repeat: int = 2,
    airborne_starts: int = 0,
    wall_hits: int = 0,
    heavy_slams: int = 0,
    allow_wall_hits: bool = True,
    rdown_sustained_2x8ms: bool = True,
    one_drift_mask: np.ndarray | None = None,
    states_8ms: np.ndarray | None = None,
    meta_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Export canonical `strict=True` `8ms` fingering JSON + `.meta.json` from 6-head or 8-head actions (ar=1 or ar=2).

    Action columns: `[L, R, Drift, Nitro, Exceed, SBoost_tap]` or 8-head `[..., RDown_L, RDown_R]`.
    Reuses ``actions_to_want_keys_8ms`` so 8-head `#313 repeat_down` (`left=2`/`right=2`) is losslessly
    encoded and verified via ``edges_to_want_keys(..., strict=True)``!
    """
    ar = int(action_repeat)
    if ar not in (1, 2):
        raise ValueError(f"Unsupported action_repeat={ar!r}; expected 1 or 2")
    out_json_path.parent.mkdir(parents=True, exist_ok=True)
    act = np.asarray(actions_6head, dtype=np.uint8)
    if act.ndim != 2 or act.shape[1] not in (V22_NUM_HEADS, V22_NUM_HEADS_RDOWN):
        raise ValueError(f"Expected actions_6head shape (T, 6|8), got {act.shape}")

    m4_dir = _WEBCLONE_DIR / "bench" / "gpu" / "m4"
    if str(m4_dir) not in sys.path:
        sys.path.insert(0, str(m4_dir))
    from gpu_vec_env import edges_to_want_keys, want_keys_to_edges  # noqa: PLC0415
    from macro_toggle_adapter import actions_to_want_keys_8ms  # noqa: PLC0415

    is_8h = int(act.shape[1]) == V22_NUM_HEADS_RDOWN
    wk = actions_to_want_keys_8ms(
        act,
        key_mode=str(key_mode),
        # The strict 8-head edge stream begins released; keep legacy 6-head
        # start semantics but never invent tick-0 UP-held state for 8-head.
        initial_held_up=0 if is_8h else 1,
        action_repeat=ar,
        enable_rdown_action=is_8h,
        rdown_sustained_2x8ms=bool(rdown_sustained_2x8ms),
        one_drift_mask=one_drift_mask,
    )
    if is_8h and wk.shape[0] > 0:
        # Strict lossless round-trip verification for 8-head #313 repeat_down streams
        all_edges, all_keys, _tap_cnt = want_keys_to_edges(wk)
        edge_ticks = [{"tick": i, "timeMs": i * 8, "edges": all_edges[i], "keys": all_keys[i]} for i in range(int(wk.shape[0]))]
        wk_rt = edges_to_want_keys(edge_ticks, strict=True)
        if not np.array_equal(wk, wk_rt):
            raise ValueError("8-head export_v22_8ms_fingering_json failed strict=True edges round-trip!")
    else:
        all_edges = None
        all_keys = None

    ticks_out: list[dict[str, Any]] = []
    n_dec = int(act.shape[0])
    for tick_i in range(int(wk.shape[0])):
        ms_i = tick_i * 8
        if states_8ms is not None and tick_i < states_8ms.shape[0]:
            st = [round(float(x), 6) for x in states_8ms[tick_i, :9].tolist()]
        else:
            st = [0.0] * 9
        t_row: dict[str, Any] = {
            "tick": tick_i,
            "ms": ms_i,
            "up": int(wk[tick_i, 0]),
            "down": int(wk[tick_i, 1]),
            "left": int(wk[tick_i, 2]),
            "right": int(wk[tick_i, 3]),
            "drift": int(wk[tick_i, 4]),
            "item": 1 if int(wk[tick_i, 5]) > 0 else 0,
            "exceed": 1 if int(wk[tick_i, 6]) > 0 else 0,
            "state": st,
        }
        if is_8h and all_edges is not None and all_keys is not None:
            t_row["edges"] = all_edges[tick_i]
            t_row["keys"] = all_keys[tick_i]
        ticks_out.append(t_row)

    extra_meta = dict(meta_extra or {})
    max_wall_drop = extra_meta.get("max_wall_drop_kmh")
    v22_audit_doc = {
        "airborne_starts": int(airborne_starts),
        "wall_hits": int(wall_hits),
        "best_clean_wall_hits": int(wall_hits),
        "heavy_slams": int(heavy_slams),
        "max_wall_drop_kmh": max_wall_drop,
        "best_clean_heavy_slams": int(heavy_slams),
        "allow_wall_hits": bool(allow_wall_hits),
        "rescues": 0,
        "strict_8ms": True,
        "scheme_a_pure": True,
    }
    if isinstance(extra_meta.get("v22_audit"), dict):
        v22_audit_doc.update(extra_meta["v22_audit"])
    extra_meta_no_audit = {k: v for k, v in extra_meta.items() if k != "v22_audit"}

    payload = {
        "schemaVersion": "v22_strict_8ms_fingering_v1",
        "track": str(track),
        "kart": int(kart),
        "timing": {"tickMs": 8, "decisionMs": int(8 * ar), "actionRepeat": ar, "strict": True},
        "race": {
            "finished": bool(finished),
            "raceMs": int(race_ms),
            "raceS": round(int(race_ms) / 1000.0, 3),
            "keyMode": str(key_mode),
            "airborne_starts": int(airborne_starts),
            "wall_hits": int(wall_hits),
            "best_clean_wall_hits": int(wall_hits),
            "heavy_slams": int(heavy_slams),
            "max_wall_drop_kmh": max_wall_drop,
            "best_clean_heavy_slams": int(heavy_slams),
            "allow_wall_hits": bool(allow_wall_hits),
            "v22_audit": dict(v22_audit_doc),
        },
        "metadata": {
            "wall_hits": int(wall_hits),
            "best_clean_wall_hits": int(wall_hits),
            "heavy_slams": int(heavy_slams),
            "best_clean_heavy_slams": int(heavy_slams),
            "allow_wall_hits": bool(allow_wall_hits),
            "rescues": 0,
            **extra_meta_no_audit,
        },
        "ticks": ticks_out,
    }
    tmp_path = out_json_path.with_suffix(out_json_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp_path, out_json_path)

    meta_payload = {
        "json_path": str(out_json_path),
        "track": str(track),
        "kart": int(kart),
        "key_mode": str(key_mode),
        "finished": bool(finished),
        "race_ms": int(race_ms),
        "race_s": round(int(race_ms) / 1000.0, 3),
        "num_decision_steps": n_dec,
        "num_8ms_ticks": len(ticks_out),
        "airborne_starts": int(airborne_starts),
        "wall_hits": int(wall_hits),
        "best_clean_wall_hits": int(wall_hits),
        "heavy_slams": int(heavy_slams),
        "max_wall_drop_kmh": max_wall_drop,
        "best_clean_heavy_slams": int(heavy_slams),
        "allow_wall_hits": bool(allow_wall_hits),
        **extra_meta_no_audit,
        "v22_audit": dict(v22_audit_doc),
    }
    meta_path = out_json_path.with_suffix(".meta.json")
    tmp_meta = meta_path.with_suffix(".meta.json.tmp")
    tmp_meta.write_text(json.dumps(meta_payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp_meta, meta_path)
    return meta_payload


def _export_eval_actions_json(
    actions: np.ndarray,
    race_ms: int | None,
    lap_s: float,
    kind: str,
    max_wall_drop_kmh: float | None,
    wall_hits: int,
    heavy_slams: int,
    round_idx: int,
    global_step: int,
    args: argparse.Namespace,
    skeleton_dir: Path,
    exported_jsons: list[str],
    allow_wall_hits: bool,
    action_repeat: int,
    rdown_sustained_2x8ms: bool,
) -> None:
    """Write independent clean/zero-wall action JSONs with sidecar audit metadata."""
    filename = f"v22_{args.arch}_{args.track}_k{args.kart}_{lap_s:.3f}s_r{round_idx}_{kind}_8ms_fingering.json"
    path = skeleton_dir / filename
    metadata = {
        "round": round_idx, "steps": global_step, "wall_hits": int(wall_hits),
        "heavy_slams": int(heavy_slams), "max_wall_drop_kmh": max_wall_drop_kmh,
        "allow_wall_hits": allow_wall_hits, "rescues": 0,
        "v22_audit": {"airborne_starts": 0, "wall_hits": int(wall_hits),
                      "heavy_slams": int(heavy_slams), "max_wall_drop_kmh": max_wall_drop_kmh,
                      "rescues": 0, "strict_8ms": True, "scheme_a_pure": True},
    }
    export_v22_8ms_fingering_json(
        path, actions_6head=actions, track=args.track, kart=args.kart,
        key_mode=args.key_mode, race_ms=int(race_ms or round(lap_s * 1000)),
        finished=True, action_repeat=action_repeat, airborne_starts=0,
        wall_hits=wall_hits, heavy_slams=heavy_slams,
        allow_wall_hits=allow_wall_hits,
        rdown_sustained_2x8ms=rdown_sustained_2x8ms, meta_extra=metadata,
    )
    exported_jsons.append(str(path))


def _export_eval_slot_json(
    eval_adapter: Any,
    out_path: Path,
    env_idx: int,
    actions: np.ndarray | None,
    race_ms: int | None,
    lap_s: float,
    kind: str,
    max_wall_drop_kmh: float | None,
    wall_hits: int,
    heavy_slams: int,
    round_idx: int,
    global_step: int,
    args: argparse.Namespace,
    skeleton_dir: Path,
    exported_jsons: list[str],
    allow_wall_hits: bool,
    action_repeat: int,
    rdown_sustained_2x8ms: bool,
) -> bool:
    """Prefer recorded 8ms keys; fall back to the fixed action-to-keys encoder."""
    metadata = {
        "arch": args.arch,
        "round": round_idx,
        "steps": global_step,
        "slot": env_idx,
        "wall_hits": int(wall_hits),
        "best_clean_wall_hits": int(wall_hits),
        "heavy_slams": int(heavy_slams),
        "best_clean_heavy_slams": int(heavy_slams),
        "max_wall_drop_kmh": max_wall_drop_kmh,
        "pb_max_wall_drop_kmh": float(getattr(args, "pb_max_wall_drop_kmh", 5.0)),
        "allow_wall_hits": bool(allow_wall_hits),
        "rescues": 0,
        "v22_audit": {
            "airborne_starts": 0,
            "wall_hits": int(wall_hits),
            "heavy_slams": int(heavy_slams),
            "max_wall_drop_kmh": max_wall_drop_kmh,
            "rescues": 0,
            "strict_8ms": True,
            "scheme_a_pure": True,
        },
    }
    exporter = getattr(eval_adapter, "export_strict_8ms_json", None)
    if not callable(exporter):
        exporter = getattr(eval_adapter, "export_fingering_json", None)
    if callable(exporter):
        max_dec = int(actions.shape[0]) if actions is not None else None
        try:
            exporter(out_path, env_idx=env_idx, max_decision_steps=max_dec, metadata=metadata)
        except TypeError:
            try:
                exporter(out_path, env_idx=env_idx, max_decision_steps=max_dec)
            except TypeError:
                try:
                    exporter(out_path, env_idx=env_idx)
                except (TypeError, ValueError, RuntimeError):
                    pass
            except (ValueError, RuntimeError):
                pass
        except (ValueError, RuntimeError):
            pass
        else:
            exported_jsons.append(str(out_path))
            return True
    if actions is None:
        return False
    _export_eval_actions_json(
        actions,
        race_ms,
        lap_s,
        kind,
        max_wall_drop_kmh,
        wall_hits,
        heavy_slams,
        round_idx,
        global_step,
        args,
        skeleton_dir,
        exported_jsons,
        allow_wall_hits,
        action_repeat,
        rdown_sustained_2x8ms,
    )
    return True


# ---------------------------------------------------------------------------
# Batched Evaluation (Slot 0 Deterministic + Slots 1..E-1 Sampled + 3-Way PB)
# ---------------------------------------------------------------------------

@dataclass
class V22EvalReport:
    det_dist_m: float
    batch_peak_dist_m: float
    det_s: float | None
    sampled_s: float | None
    clean_s: float | None
    airborne_starts: int
    eval_steps: int
    best_clean_slot: int | None = None
    best_clean_actions: np.ndarray | None = None
    best_clean_race_ms: int | None = None
    best_clean_states_8ms: np.ndarray | None = None
    best_clean_wall_hits: int | None = None
    best_clean_heavy_slams: int | None = None
    best_clean_max_wall_drop_kmh: float | None = None
    pb_max_wall_drop_kmh: float = 5.0
    has_zero_slam_clean_finish: bool = False
    best_clean_prog_m_seq: np.ndarray | None = None
    best_clean_elapsed_s_seq: np.ndarray | None = None
    pbrs_applied: bool = False
    slot_wall_hits: list[int] = field(default_factory=list)
    slot_heavy_wall_slams: list[int] = field(default_factory=list)
    slot_rescues: list[int] = field(default_factory=list)
    slot_finish_s: list[float | None] = field(default_factory=list)
    sil_candidates: list[tuple[torch.Tensor, torch.Tensor, torch.Tensor, float, float, bool]] = field(default_factory=list)
    eval_wall_kmh: float = 0.0
    eval_boost_pct: float = 0.0
    eval_any_boost_pct: float = 0.0
    eval_dual_pct: float = 0.0
    eval_mini_pct: float = 0.0
    eval_one_drift_mini_pct: float = 0.0
    eval_hi_spd_315_pct: float = 0.0
    eval_top_kmh: float = 0.0
    eval_avg_kmh: float = 0.0
    eval_path_ratio: float = 0.0
    best_zero_wall_slot: int | None = None
    best_zero_wall_s: float | None = None
    best_zero_wall_actions: np.ndarray | None = None
    best_zero_wall_race_ms: int | None = None
    ps2_frac: float = 0.0
    one_drift_ps2_frac: float = 0.0
    hi_spd_315_frac: float = 0.0


@torch.no_grad()
def evaluate_v22_actor(
    model: nn.Module,
    eval_adapter: Any,
    *,
    eval_envs: int,
    max_steps: int,
    device: torch.device,
    use_bf16: bool,
    pure_time_reward: bool,
    prog_reward_scale: float,
    time_penalty: float,
    finish_bonus: float,
    fail_penalty: float,
    track_length_m: float,
    go_explore_bank: V22GoExploreBank | None = None,
    capture_go_explore: bool = False,
    record_sil: bool = False,
    eval_sync_stride: int = 16,
    allow_wall_hits: bool = True,
    sil_max_heavy_slams: int = 0,
    sil_max_pb_margin_s: float = 0.30,
    pbrs_shaper: V22PBRSTimeShaper | None = None,
    eval_slot_temps: Sequence[float] = (0.0, 0.15, 0.25, 0.40),
    mask_invalid_actions: bool = False,
    key_mode: str = "direct",
    sboost_protect_nitro_ms: float = 250.0,
    sboost_dual_rlink_ms: float = 0.0,
    has_zero_slam_clean_pb: bool | None = None,
    has_clean_pb: bool = False,
    heavy_wall_slam_kmh: float | None = None,
    pb_max_wall_drop_kmh: float = 5.0,
    actor_only_fn: Callable[[torch.Tensor], torch.Tensor] | None = None,
) -> V22EvalReport:
    """Run batched GPU/CPU eval: slot 0 deterministic, slots 1..E-1 stochastic.

    Zero per-step `.cpu()` / `.numpy()` / `.item()` host syncs:
      - Preallocates device buffers (`rec_actions_gpu`, optional `rec_obs_gpu`, `rec_rew_gpu`,
        `step_lengths_gpu`, `ep_returns_gpu`, `ep_wall_hits_gpu`, `ep_rescues_gpu`) and
        performs ONE batched `.cpu()` readback after the loop finishes.
      - Checks `alive.any()` and Go-Explore slot-0 bucket capture at most once every
        `eval_sync_stride` (default 16) decision steps in a single combined scalar sync.
      - Always enforces strict `rescues == 0 & airborne_starts == 0 & ~is_fail & ~offtrack`
        for `clean_s`, and additionally enforces `wall_hits == 0` when `allow_wall_hits=False`.
    """
    _ = eval_envs
    was_training = model.training
    model.eval()
    try:
        obs, _ = _unpack_reset(eval_adapter.reset(force_official=True))
    except TypeError:
        obs, _ = _unpack_reset(eval_adapter.reset())
    obs = obs.to(device=device, dtype=torch.float32)
    bsz = int(obs.shape[0])
    obs_dim = int(obs.shape[-1])
    raw_eval_model = getattr(model, "_orig_mod", model)
    num_heads = int(getattr(raw_eval_model, "num_heads", getattr(eval_adapter, "num_heads", V22_NUM_HEADS)))
    max_s = max(1, int(max_steps))
    sync_stride = max(1, int(eval_sync_stride))
    autocast_type = "cuda" if device.type == "cuda" else "cpu"

    alive = torch.ones((bsz,), dtype=torch.bool, device=device)
    max_dist_m = torch.zeros((bsz,), dtype=torch.float32, device=device)
    prev_prog_m = torch.zeros((bsz,), dtype=torch.float32, device=device)
    finish_ms = torch.full((bsz,), -1, dtype=torch.int64, device=device)
    slot_clean = torch.ones((bsz,), dtype=torch.bool, device=device)
    zero_bsz_f = torch.zeros((bsz,), dtype=torch.float32, device=device)

    # Preallocated on-device recording & stat buffers (zero per-step D2H syncs!)
    rec_actions_gpu = torch.empty((max_s, bsz, num_heads), dtype=torch.uint8, device=device)
    rec_obs_gpu = torch.empty((max_s, bsz, obs_dim), dtype=torch.float32, device=device) if record_sil else None
    rec_rew_gpu = torch.empty((max_s, bsz), dtype=torch.float32, device=device)
    rec_prog_m_gpu = torch.empty((max_s, bsz), dtype=torch.float32, device=device)
    rec_ms_gpu = torch.empty((max_s, bsz), dtype=torch.int64, device=device)
    step_lengths_gpu = torch.zeros((bsz,), dtype=torch.int64, device=device)
    ep_returns_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    ep_wall_hits_gpu = torch.zeros((bsz,), dtype=torch.int64, device=device)
    ep_heavy_slams_gpu = torch.zeros((bsz,), dtype=torch.int64, device=device)
    ep_rescues_gpu = torch.zeros((bsz,), dtype=torch.int64, device=device)
    # V22.4 GPU zero-sync online driving telemetry accumulators (aligned with race-telemetry.ts)
    zero_bsz_i32 = torch.zeros((bsz,), dtype=torch.int32, device=device)
    telem_wall_kmh_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_max_wall_drop_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_boost_steps_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_any_boost_steps_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_dual_steps_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_mini_steps_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_one_drift_mini_steps_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_hi_spd_315_steps_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_top_kmh_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_speed_sum_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_dist_m_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)
    telem_prog_m_gpu = torch.zeros((bsz,), dtype=torch.float32, device=device)

    cap_fn = None
    if capture_go_explore and go_explore_bank is not None:
        cap_fn = getattr(eval_adapter, "capture_go_explore_snapshot", None)
        if cap_fn is None:
            cap_fn = getattr(eval_adapter, "capture_snapshot", None)
        if cap_fn is None and hasattr(eval_adapter, "vec_env"):
            cap_fn = getattr(eval_adapter.vec_env, "capture_snapshot", None)
        if cap_fn is None and hasattr(eval_adapter, "env"):
            cap_fn = getattr(eval_adapter.env, "capture_snapshot", None)
    has_snap = cap_fn is not None
    strict_zero_slam_gate = (
        bool(has_zero_slam_clean_pb)
        if has_zero_slam_clean_pb is not None
        else bool(has_clean_pb)
    )
    eff_heavy_slam_kmh = (
        float(heavy_wall_slam_kmh)
        if heavy_wall_slam_kmh is not None
        else float(getattr(eval_adapter, "heavy_wall_slam_kmh", 25.0))
    )
    # Per-slot candidate Go-Explore snapshots: slot -> {bucket: (prog_frac, dist_m, elapsed_s, step_idx, snap, zero_heavy_slam)}
    slot_bucket_snaps: dict[int, dict[int, tuple[float, float, float, int, Any, bool]]] = {}
    has_collision_stats = hasattr(eval_adapter, "get_slot_collision_stats")
    has_heavy_slam_stats = hasattr(eval_adapter, "get_slot_heavy_wall_slams")
    has_step_telemetry = hasattr(eval_adapter, "get_step_telemetry")
    airborne_before = _get_adapter_airborne_starts(eval_adapter)
    last_info: dict[str, Any] = {}

    steps_run = 0
    is_ar6_eval = getattr(raw_eval_model, "head_mode", "independent") == "ar6"
    eval_decision_ms = int(getattr(eval_adapter, "decision_ms", 16))
    eval_dt_s = float(eval_decision_ms) / 1000.0
    # Stratified low-temperature sampling: slot 0 strictly 0.0 (deterministic), slots 1..k per eval_slot_temps, remaining 1.0
    slot_temps_list = [0.0] + [
        float(eval_slot_temps[i]) if i < len(eval_slot_temps) else 1.0 for i in range(1, bsz)
    ]
    slot_temps_gpu = torch.tensor(slot_temps_list, dtype=torch.float32, device=device).view(bsz, 1)
    slot_det_mask = slot_temps_gpu <= 0.0
    slot_safe_temps = torch.where(slot_det_mask, torch.ones_like(slot_temps_gpu), slot_temps_gpu)
    for step_idx in range(max_s):
        steps_run = step_idx + 1
        with torch.amp.autocast(device_type=autocast_type, dtype=torch.bfloat16, enabled=bool(use_bf16)):
            vm_eval_base = (
                compute_v22_action_valid_mask(
                    obs,
                    key_mode=key_mode,
                    num_heads=num_heads,
                    sboost_protect_nitro_ms=sboost_protect_nitro_ms,
                    sboost_dual_rlink_ms=sboost_dual_rlink_ms,
                )
                if mask_invalid_actions
                else None
            )
            if is_ar6_eval:
                actions_f, _, _, _ = raw_eval_model.sample_actions_and_logp(
                    obs,
                    deterministic=(bsz == 1),
                    use_bf16=bool(use_bf16),
                    temperature=slot_temps_gpu.squeeze(1),
                    valid_mask=vm_eval_base,
                    causal_rdown_gate=(key_mode == "direct"),
                )
            else:
                logits = _forward_actor_only(model, obs, actor_fn=actor_only_fn)
                logits_f = logits.float()
                det_act = (logits_f > 0.0).float()
                sampled = torch.bernoulli(torch.sigmoid(logits_f / slot_safe_temps))
                actions_f = torch.where(slot_det_mask, det_act, sampled)
                if vm_eval_base is not None:
                    vm_eval_full = compute_v22_action_valid_mask(
                        obs,
                        key_mode=key_mode,
                        num_heads=num_heads,
                        sboost_protect_nitro_ms=sboost_protect_nitro_ms,
                        sboost_dual_rlink_ms=sboost_dual_rlink_ms,
                        actions=actions_f,
                    )
                    actions_f = actions_f * vm_eval_full
        actions_u8 = actions_f.to(dtype=torch.uint8)

        if rec_obs_gpu is not None:
            rec_obs_gpu[step_idx].copy_(obs)
        rec_actions_gpu[step_idx].copy_(actions_u8)

        next_obs, raw_rew, done_code, final_obs_step, info = _unpack_step(eval_adapter.step(actions_u8), prev_obs=obs)
        last_info = info
        next_obs = next_obs.to(device=device, dtype=torch.float32)
        final_obs_step = final_obs_step.to(device=device, dtype=torch.float32)
        raw_rew = raw_rew.to(device=device, dtype=torch.float32)
        done_code = done_code.to(device=device, dtype=torch.int8)

        prog_m, prog_dp, is_fin, is_fail, prog_frac = _extract_step_signals(
            next_obs,
            done_code,
            info,
            prev_progress_m=prev_prog_m,
            track_length_m=track_length_m,
        )
        if pure_time_reward and not bool(info.get("from_v22_tail", False)):
            step_rew = compute_pure_time_reward(
                prog_dp,
                done_code,
                is_fin,
                is_fail,
                prog_reward_scale=prog_reward_scale,
                time_penalty=time_penalty,
                finish_bonus=finish_bonus,
                fail_penalty=fail_penalty,
            )
        else:
            step_rew = raw_rew

        if pbrs_shaper is not None:
            step_rew_sil = step_rew + pbrs_shaper.compute_shaping_reward(obs, next_obs, final_obs_step, done_code)
        else:
            step_rew_sil = step_rew
        rec_rew_gpu[step_idx].copy_(step_rew_sil)
        rec_prog_m_gpu[step_idx].copy_(prog_m)

        # Pure GPU accumulation for alive slots (zero host sync!)
        step_lengths_gpu += alive.to(dtype=torch.int64)
        ep_returns_gpu += torch.where(alive, step_rew, zero_bsz_f)
        max_dist_m = torch.where(alive, torch.maximum(max_dist_m, prog_m), max_dist_m)

        # V22.4 GPU zero-sync online driving telemetry (aligned with race-telemetry.ts)
        if has_step_telemetry:
            step_telem = eval_adapter.get_step_telemetry()
            step_wall_drop = step_telem["wall_drop_kmh"].to(device=device, dtype=torch.float32).reshape(bsz).clamp(min=0.0)
            step_spd_kmh = step_telem["speed_kmh"].to(device=device, dtype=torch.float32).reshape(bsz).clamp(min=0.0)
            step_ps = step_telem["physics_state"].to(device=device, dtype=torch.int32).reshape(bsz)
        else:
            raw_wd = info.get("wall_drop_kmh")
            step_wall_drop = (
                raw_wd.to(device=device, dtype=torch.float32).reshape(bsz).clamp(min=0.0)
                if isinstance(raw_wd, torch.Tensor)
                else zero_bsz_f
            )
            raw_spd = info.get("speed_kmh")
            step_spd_kmh = (
                raw_spd.to(device=device, dtype=torch.float32).reshape(bsz).clamp(min=0.0)
                if isinstance(raw_spd, torch.Tensor)
                else zero_bsz_f
            )
            raw_ps = info.get("physics_state")
            step_ps = (
                raw_ps.to(device=device, dtype=torch.int32).reshape(bsz)
                if isinstance(raw_ps, torch.Tensor)
                else zero_bsz_i32
            )

        telem_wall_kmh_gpu += torch.where(alive, step_wall_drop, zero_bsz_f)
        telem_max_wall_drop_gpu = torch.where(alive, torch.maximum(telem_max_wall_drop_gpu, step_wall_drop), telem_max_wall_drop_gpu)
        telem_boost_steps_gpu += (alive & ((step_ps == 3) | (step_ps == 4) | (step_ps == 10))).float()
        telem_any_boost_steps_gpu += (alive & (step_ps > 0)).float()
        telem_dual_steps_gpu += (alive & (step_ps == 10)).float()
        telem_mini_steps_gpu += (alive & (step_ps == 2)).float()
        one_drift = obs[:, 123] > 0.5 if obs.shape[-1] > 123 else torch.zeros_like(alive)
        telem_one_drift_mini_steps_gpu += (alive & (step_ps == 2) & one_drift).float()
        telem_hi_spd_315_steps_gpu += (alive & (step_spd_kmh >= 315.0)).float()
        telem_top_kmh_gpu = torch.where(alive, torch.maximum(telem_top_kmh_gpu, step_spd_kmh), telem_top_kmh_gpu)
        telem_speed_sum_gpu += torch.where(alive, step_spd_kmh, zero_bsz_f)
        telem_dist_m_gpu += torch.where(alive, step_spd_kmh * (eval_dt_s / 3.6), zero_bsz_f)
        telem_prog_m_gpu = torch.where(alive, prog_m, telem_prog_m_gpu)

        # Track clean status (fail / offtrack / rescues disqualify clean finish; wall_hits only when not allow_wall_hits)
        offtrack = info.get("offtrack")
        if isinstance(offtrack, torch.Tensor):
            slot_clean = slot_clean & (~(alive & offtrack.to(device=device).bool().reshape(bsz)))
        slot_clean = slot_clean & (~(alive & is_fail))

        if has_collision_stats:
            if (
                getattr(eval_adapter, "auto_reset", False)
                and hasattr(eval_adapter, "_last_episode_wall_hits")
                and hasattr(eval_adapter, "_last_episode_rescues")
            ):
                cur_wh, cur_rs = eval_adapter._last_episode_wall_hits, eval_adapter._last_episode_rescues
            else:
                cur_wh, cur_rs = eval_adapter.get_slot_collision_stats()
            cur_wh_t = cur_wh.to(device=device, dtype=torch.int64).reshape(bsz)
            cur_rs_t = cur_rs.to(device=device, dtype=torch.int64).reshape(bsz)
            ep_wall_hits_gpu = torch.where(alive, torch.maximum(ep_wall_hits_gpu, cur_wh_t), ep_wall_hits_gpu)
            ep_rescues_gpu = torch.where(alive, torch.maximum(ep_rescues_gpu, cur_rs_t), ep_rescues_gpu)

        if has_heavy_slam_stats:
            if getattr(eval_adapter, "auto_reset", False) and hasattr(eval_adapter, "_last_episode_heavy_wall_slams"):
                cur_hs = eval_adapter._last_episode_heavy_wall_slams
            else:
                cur_hs = eval_adapter.get_slot_heavy_wall_slams()
            cur_hs_t = cur_hs.to(device=device, dtype=torch.int64).reshape(bsz)
            ep_heavy_slams_gpu = torch.where(alive, torch.maximum(ep_heavy_slams_gpu, cur_hs_t), ep_heavy_slams_gpu)

        raw_wh = info.get("wall_hits")
        if isinstance(raw_wh, torch.Tensor):
            raw_wh_t = raw_wh.to(device=device, dtype=torch.int64).reshape(bsz)
            ep_wall_hits_gpu = torch.where(alive, torch.maximum(ep_wall_hits_gpu, raw_wh_t), ep_wall_hits_gpu)
        raw_hs = info.get("heavy_wall_slams")
        if isinstance(raw_hs, torch.Tensor):
            raw_hs_t = raw_hs.to(device=device, dtype=torch.int64).reshape(bsz)
            ep_heavy_slams_gpu = torch.where(alive, torch.maximum(ep_heavy_slams_gpu, raw_hs_t), ep_heavy_slams_gpu)
        raw_rs = info.get("rescues")
        if isinstance(raw_rs, torch.Tensor):
            raw_rs_t = raw_rs.to(device=device, dtype=torch.int64).reshape(bsz)
            ep_rescues_gpu = torch.where(alive, torch.maximum(ep_rescues_gpu, raw_rs_t), ep_rescues_gpu)

        # Pure GPU finish time capture (zero host sync!)
        newly_finished = alive & is_fin
        raw_race_ms = info.get("race_ms")
        if isinstance(raw_race_ms, torch.Tensor):
            cur_ms = raw_race_ms.to(device=device, dtype=torch.int64).reshape(bsz)
        else:
            cur_ms = torch.full((bsz,), (step_idx + 1) * eval_decision_ms, dtype=torch.int64, device=device)
        rec_ms_gpu[step_idx].copy_(cur_ms)
        finish_ms = torch.where(newly_finished & (finish_ms < 0), cur_ms, finish_ms)

        alive = alive & (done_code == 0)
        prev_prog_m = torch.where(done_code == 0, prog_m, zero_bsz_f)
        obs = next_obs

        # Periodic sync: P1-4 uses tighter stride (<=4 for small eval batches) and captures ALL eligible slots.
        # Cold-start exploration (`not strict_zero_slam_gate`): relax Go-Explore capture to locally heavy-slam-free +
        # zero-rescue (`step_wall_drop <= eff_heavy_slam_kmh & ep_rescues == 0 & alive & ~is_fail`) so an early 1200m
        # rub never deadlocks late-track buckets 8..40; once `strict_zero_slam_gate == True` (zero-slam clean finish
        # achieved OR all Go-Explore buckets populated with zero_heavy_slam==True), enforce strict `ep_heavy_slams == 0`.
        eff_stride = min(sync_stride, 4) if (has_snap and bsz <= 16) else sync_stride
        if (step_idx % eff_stride) == 0:
            if has_snap:
                zero_slam_mask = ep_heavy_slams_gpu == 0
                if strict_zero_slam_gate:
                    cand_mask = alive & slot_clean & zero_slam_mask & (ep_rescues_gpu == 0)
                else:
                    cand_mask = (
                        alive
                        & (~is_fail)
                        & slot_clean
                        & (step_wall_drop <= eff_heavy_slam_kmh)
                        & (ep_rescues_gpu == 0)
                    )
                if bsz <= 16:
                    # Single tiny batched readback for all <= 16 eval slots (zero missed early buckets!)
                    packed_slots = torch.stack(
                        [
                            alive.to(dtype=torch.float32),
                            cand_mask.to(dtype=torch.float32),
                            zero_slam_mask.to(dtype=torch.float32),
                            prog_frac.to(dtype=torch.float32),
                            prog_m.to(dtype=torch.float32),
                            cur_ms.to(dtype=torch.float32),
                        ],
                        dim=0,
                    ).tolist()
                    alive_l, cand_l, zhs_l, pf_l, pm_l, ms_l = packed_slots
                    any_alive = any(x > 0.5 for x in alive_l)
                    for s_i in range(bsz):
                        if cand_l[s_i] <= 0.5:
                            continue
                        p_f = float(pf_l[s_i])
                        b_id = go_explore_bank.bucket_for_progress(p_f)  # type: ignore[union-attr]
                        if b_id is None:
                            continue
                        slot_map = slot_bucket_snaps.setdefault(s_i, {})
                        if b_id not in slot_map:
                            try:
                                snap = cap_fn([s_i])  # type: ignore[misc]
                            except TypeError:
                                snap = cap_fn(indices=[s_i])  # type: ignore[misc]
                            slot_map[b_id] = (
                                p_f,
                                float(pm_l[s_i]),
                                float(ms_l[s_i]) / 1000.0,
                                step_idx,
                                snap,
                                bool(zhs_l[s_i] > 0.5),
                            )
                    if not any_alive:
                        break
                else:
                    cand_prog = torch.where(cand_mask, prog_m, torch.full_like(prog_m, -1.0))
                    lead_slot_t = torch.argmax(cand_prog)
                    lead_ok_t = cand_prog.gather(0, lead_slot_t.unsqueeze(0)).squeeze(0) >= 0.0
                    sync_vals = torch.stack(
                        [
                            alive.any().to(dtype=torch.float32),
                            lead_ok_t.to(dtype=torch.float32),
                            lead_slot_t.to(dtype=torch.float32),
                            prog_frac.gather(0, lead_slot_t.unsqueeze(0)).squeeze(0).to(dtype=torch.float32),
                            prog_m.gather(0, lead_slot_t.unsqueeze(0)).squeeze(0).to(dtype=torch.float32),
                            cur_ms.gather(0, lead_slot_t.unsqueeze(0)).squeeze(0).to(dtype=torch.float32),
                            zero_slam_mask.gather(0, lead_slot_t.unsqueeze(0)).squeeze(0).to(dtype=torch.float32),
                            cand_mask[0].to(dtype=torch.float32),
                            prog_frac[0].to(dtype=torch.float32),
                            prog_m[0].to(dtype=torch.float32),
                            cur_ms[0].to(dtype=torch.float32),
                            zero_slam_mask[0].to(dtype=torch.float32),
                        ]
                    ).tolist()
                    any_alive = sync_vals[0] > 0.5
                    lead_ok = sync_vals[1] > 0.5
                    lead_i = int(round(sync_vals[2]))
                    slot0_cand_ok = sync_vals[7] > 0.5

                    capture_targets: list[tuple[int, float, float, float, bool]] = []
                    if lead_ok:
                        capture_targets.append(
                            (
                                lead_i,
                                float(sync_vals[3]),
                                float(sync_vals[4]),
                                float(sync_vals[5]) / 1000.0,
                                sync_vals[6] > 0.5,
                            )
                        )
                    if slot0_cand_ok and ((not lead_ok) or lead_i != 0):
                        capture_targets.append(
                            (
                                0,
                                float(sync_vals[8]),
                                float(sync_vals[9]),
                                float(sync_vals[10]) / 1000.0,
                                sync_vals[11] > 0.5,
                            )
                        )

                    for s_i, p_f, d_m, el_s, snap_zhs in capture_targets:
                        b_id = go_explore_bank.bucket_for_progress(p_f)  # type: ignore[union-attr]
                        if b_id is None:
                            continue
                        slot_map = slot_bucket_snaps.setdefault(s_i, {})
                        if b_id not in slot_map:
                            try:
                                snap = cap_fn([s_i])  # type: ignore[misc]
                            except TypeError:
                                snap = cap_fn(indices=[s_i])  # type: ignore[misc]
                            slot_map[b_id] = (p_f, d_m, el_s, step_idx, snap, bool(snap_zhs))
                    if not any_alive:
                        break
            else:
                if not bool(alive.any().tolist()):
                    break

    airborne_after = max(
        _get_adapter_airborne_starts(eval_adapter),
        _get_adapter_airborne_starts(eval_adapter, last_info),
    )
    airborne_total = max(0, airborne_after - airborne_before)

    # Strict compliance gate: rescues == 0 & airborne_starts == 0 & ~is_fail & ~offtrack
    # (wall_hits == 0 is enforced only when allow_wall_hits=False)
    slot_clean = slot_clean & (ep_rescues_gpu == 0)
    if not bool(allow_wall_hits):
        slot_clean = slot_clean & (ep_wall_hits_gpu == 0)
    slot_clean = slot_clean & (ep_heavy_slams_gpu == 0)
    if airborne_total > 0:
        slot_clean.fill_(False)

    # Single batched D2H readback at end of eval!
    max_dist_np = max_dist_m.detach().cpu().numpy()
    finish_ms_np = finish_ms.detach().cpu().numpy()
    clean_np = slot_clean.detach().cpu().numpy()
    step_lengths = step_lengths_gpu.detach().cpu().numpy()
    ep_returns = ep_returns_gpu.detach().cpu().numpy()
    wall_hits_np = ep_wall_hits_gpu.detach().cpu().numpy()
    heavy_slams_np = ep_heavy_slams_gpu.detach().cpu().numpy()
    rescues_np = ep_rescues_gpu.detach().cpu().numpy()
    telem_wall_kmh_np = telem_wall_kmh_gpu.detach().cpu().numpy()
    telem_max_wall_drop_np = telem_max_wall_drop_gpu.detach().cpu().numpy()
    telem_boost_steps_np = telem_boost_steps_gpu.detach().cpu().numpy()
    telem_any_boost_steps_np = telem_any_boost_steps_gpu.detach().cpu().numpy()
    telem_dual_steps_np = telem_dual_steps_gpu.detach().cpu().numpy()
    telem_mini_steps_np = telem_mini_steps_gpu.detach().cpu().numpy()
    telem_one_drift_mini_steps_np = telem_one_drift_mini_steps_gpu.detach().cpu().numpy()
    telem_hi_spd_315_steps_np = telem_hi_spd_315_steps_gpu.detach().cpu().numpy()
    telem_top_kmh_np = telem_top_kmh_gpu.detach().cpu().numpy()
    telem_speed_sum_np = telem_speed_sum_gpu.detach().cpu().numpy()
    telem_dist_m_np = telem_dist_m_gpu.detach().cpu().numpy()
    telem_prog_m_np = telem_prog_m_gpu.detach().cpu().numpy()
    rec_actions_cpu = rec_actions_gpu[:steps_run].detach().cpu().numpy()

    det_dist_m = float(max_dist_np[0])
    batch_peak_dist_m = float(max_dist_np.max())
    det_s = (float(finish_ms_np[0]) / 1000.0) if finish_ms_np[0] > 0 else None

    sampled_times = [float(finish_ms_np[i]) / 1000.0 for i in range(1, bsz) if finish_ms_np[i] > 0]
    sampled_s = min(sampled_times) if sampled_times else None

    clean_candidates = [
        (float(finish_ms_np[i]) / 1000.0, i, int(finish_ms_np[i]))
        for i in range(bsz)
        if finish_ms_np[i] > 0
        and bool(clean_np[i])
        and int(heavy_slams_np[i]) == 0
        and _pb_wall_drop_eligible(float(telem_max_wall_drop_np[i]), pb_max_wall_drop_kmh)
    ]
    clean_s: float | None = None
    best_clean_slot: int | None = None
    best_clean_actions: np.ndarray | None = None
    best_clean_race_ms: int | None = None
    best_clean_wall_hits: int | None = None
    best_clean_heavy_slams: int | None = None
    best_clean_max_wall_drop_kmh: float | None = None
    has_zero_slam_clean_finish = any(int(heavy_slams_np[s_i]) == 0 for _, s_i, _ in clean_candidates)
    best_clean_prog_m_seq: np.ndarray | None = None
    best_clean_elapsed_s_seq: np.ndarray | None = None
    best_zero_wall_actions: np.ndarray | None = None
    best_zero_wall_race_ms: int | None = None
    if clean_candidates:
        clean_candidates.sort(key=lambda tup: tup[0])
        clean_s, best_clean_slot, best_clean_race_ms = clean_candidates[0]
        best_clean_wall_hits = int(wall_hits_np[best_clean_slot])
        best_clean_heavy_slams = int(heavy_slams_np[best_clean_slot])
        best_clean_max_wall_drop_kmh = float(telem_max_wall_drop_np[best_clean_slot])
        win_len = int(step_lengths[best_clean_slot])
        if win_len > 0 and steps_run > 0:
            best_clean_actions = rec_actions_cpu[:win_len, best_clean_slot, :].copy()
            prog_win = rec_prog_m_gpu[:win_len, best_clean_slot].detach().cpu().numpy().astype(np.float64)
            ms_win = rec_ms_gpu[:win_len, best_clean_slot].detach().cpu().numpy().astype(np.float64) / 1000.0
            best_clean_prog_m_seq = np.concatenate([np.zeros((1,), dtype=np.float64), prog_win])
            best_clean_elapsed_s_seq = np.concatenate([np.zeros((1,), dtype=np.float64), ms_win])

    zero_wall_candidates = [
        (float(finish_ms_np[i]) / 1000.0, i, int(finish_ms_np[i]))
        for i in range(bsz)
        if _zero_wall_candidate(
            int(finish_ms_np[i]),
            bool(clean_np[i]),
            int(wall_hits_np[i]),
            int(heavy_slams_np[i]),
            int(rescues_np[i]),
        )
    ]
    best_zero_wall_slot = None
    best_zero_wall_s = None
    best_zero_wall_actions = None
    best_zero_wall_race_ms = None
    if zero_wall_candidates:
        best_zero_wall_s, best_zero_wall_slot, best_zero_wall_race_ms = min(zero_wall_candidates)
        zero_len = int(step_lengths[best_zero_wall_slot])
        if zero_len > 0:
            best_zero_wall_actions = rec_actions_cpu[:zero_len, best_zero_wall_slot, :].copy()

    # Commit captured Go-Explore snapshots prioritizing fastest clean / zero-heavy-slam slot with pace-normalized score!
    # Cold-start (`not strict_zero_slam_gate`): also commits locally heavy-slam-free, zero-rescue slots with
    # `zero_heavy_slam=False` so any subsequent `zero_heavy_slam=True` snapshot in the same bucket immediately overwrites it.
    # Strict mode (`strict_zero_slam_gate=True`): strictly rejects any `ep_heavy_slams > 0` snapshot.
    if has_snap and go_explore_bank is not None and slot_bucket_snaps and airborne_total == 0:
        commit_order: list[int] = []
        if best_clean_slot is not None and best_clean_slot in slot_bucket_snaps and int(heavy_slams_np[best_clean_slot]) == 0:
            commit_order.append(best_clean_slot)
        clean_other = [
            s_i
            for s_i in slot_bucket_snaps
            if s_i not in commit_order and bool(clean_np[s_i]) and int(heavy_slams_np[s_i]) == 0 and int(rescues_np[s_i]) == 0
        ]
        clean_other.sort(key=lambda s_i: (float(finish_ms_np[s_i]) if finish_ms_np[s_i] > 0 else 1e9, -float(max_dist_np[s_i])))
        commit_order.extend(clean_other)
        if not strict_zero_slam_gate:
            cold_other = [
                s_i
                for s_i in slot_bucket_snaps
                if s_i not in commit_order and int(rescues_np[s_i]) == 0
            ]
            cold_other.sort(key=lambda s_i: (int(heavy_slams_np[s_i]), -float(max_dist_np[s_i])))
            commit_order.extend(cold_other)
        for s_i in commit_order:
            slot_ep_zhs = int(heavy_slams_np[s_i]) == 0
            tag = (
                "eval_best_clean"
                if s_i == best_clean_slot
                else ("eval_det" if s_i == 0 else (f"eval_s{s_i}" if slot_ep_zhs else f"eval_cold_s{s_i}"))
            )
            for _b_id, (p_f, d_m, el_s, st_i, snap, snap_zhs) in slot_bucket_snaps[s_i].items():
                if strict_zero_slam_gate and (not snap_zhs or not slot_ep_zhs):
                    continue
                go_explore_bank.maybe_record(
                    progress_frac=p_f,
                    dist_m=d_m,
                    score=compute_go_explore_bucket_score(d_m, el_s),
                    snapshot=snap,
                    step_idx=st_i,
                    source_tag=tag,
                    zero_heavy_slam=bool(snap_zhs),
                )

    sil_candidates: list[tuple[torch.Tensor, torch.Tensor, torch.Tensor, float, float, bool]] = []
    if record_sil and rec_obs_gpu is not None and steps_run > 0:
        # Keep SIL candidate tensors on-device (zero D2H+H2D round-trip when SIL buffer is device-resident!)
        obs_all = rec_obs_gpu[:steps_run].detach()          # [T_eval, B, 122]
        rew_all = rec_rew_gpu[:steps_run].detach()          # [T_eval, B]
        act_all = rec_actions_gpu[:steps_run].detach().float()  # [T_eval, B, 6]
        for slot_i in range(bsz):
            slen = int(step_lengths[slot_i])
            if slen <= 0:
                continue
            is_cln = bool(finish_ms_np[slot_i] > 0 and clean_np[slot_i])
            is_heavy_rejected = int(heavy_slams_np[slot_i]) > int(sil_max_heavy_slams)
            is_slow_pb_rejected = (
                is_cln
                and pbrs_shaper is not None
                and float(sil_max_pb_margin_s) > 0.0
                and math.isfinite(float(pbrs_shaper.best_time_s))
                and (float(finish_ms_np[slot_i]) / 1000.0) > (float(pbrs_shaper.best_time_s) + float(sil_max_pb_margin_s))
            )
            is_sil_eligible = is_cln and (not is_heavy_rejected) and (not is_slow_pb_rejected)
            if is_heavy_rejected or is_slow_pb_rejected:
                continue
            score = (10_000.0 - float(finish_ms_np[slot_i]) / 1000.0) if is_sil_eligible else float(ep_returns[slot_i])
            sil_candidates.append(
                (
                    obs_all[:slen, slot_i, :].contiguous(),
                    act_all[:slen, slot_i, :].contiguous(),
                    rew_all[:slen, slot_i].contiguous(),
                    score,
                    float(max_dist_np[slot_i]),
                    is_sil_eligible,
                )
            )

    telem_slot = best_clean_slot if best_clean_slot is not None else 0
    telem_steps = max(1, int(step_lengths[telem_slot]))
    eval_wall_kmh = float(telem_wall_kmh_np[telem_slot])
    eval_boost_pct = float(100.0 * telem_boost_steps_np[telem_slot] / float(telem_steps))
    eval_any_boost_pct = float(100.0 * telem_any_boost_steps_np[telem_slot] / float(telem_steps))
    eval_dual_pct = float(100.0 * telem_dual_steps_np[telem_slot] / float(telem_steps))
    eval_mini_pct = float(100.0 * telem_mini_steps_np[telem_slot] / float(telem_steps))
    eval_one_drift_mini_pct = float(100.0 * telem_one_drift_mini_steps_np[telem_slot] / float(telem_steps))
    eval_hi_spd_315_pct = float(100.0 * telem_hi_spd_315_steps_np[telem_slot] / float(telem_steps))
    eval_top_kmh = float(telem_top_kmh_np[telem_slot])
    eval_avg_kmh = float(telem_speed_sum_np[telem_slot] / float(telem_steps))
    telem_prog_m = float(telem_prog_m_np[telem_slot])
    eval_path_ratio = float(telem_dist_m_np[telem_slot] / telem_prog_m) if telem_prog_m > 1.0 else 0.0

    if was_training:
        model.train()

    return V22EvalReport(
        det_dist_m=det_dist_m,
        batch_peak_dist_m=batch_peak_dist_m,
        det_s=det_s,
        sampled_s=sampled_s,
        clean_s=clean_s,
        airborne_starts=airborne_total,
        eval_steps=steps_run,
        best_clean_slot=best_clean_slot,
        best_clean_actions=best_clean_actions,
        best_clean_race_ms=best_clean_race_ms,
        best_clean_wall_hits=best_clean_wall_hits,
        best_clean_heavy_slams=best_clean_heavy_slams,
        best_clean_max_wall_drop_kmh=best_clean_max_wall_drop_kmh,
        pb_max_wall_drop_kmh=float(pb_max_wall_drop_kmh),
        has_zero_slam_clean_finish=has_zero_slam_clean_finish,
        best_clean_prog_m_seq=best_clean_prog_m_seq,
        best_clean_elapsed_s_seq=best_clean_elapsed_s_seq,
        pbrs_applied=(pbrs_shaper is not None),
        slot_wall_hits=[int(x) for x in wall_hits_np.tolist()],
        slot_heavy_wall_slams=[int(x) for x in heavy_slams_np.tolist()],
        slot_rescues=[int(x) for x in rescues_np.tolist()],
        slot_finish_s=[(float(x) / 1000.0 if x > 0 else None) for x in finish_ms_np.tolist()],
        sil_candidates=sil_candidates,
        eval_wall_kmh=eval_wall_kmh,
        eval_boost_pct=eval_boost_pct,
        eval_any_boost_pct=eval_any_boost_pct,
        eval_dual_pct=eval_dual_pct,
        eval_mini_pct=eval_mini_pct,
        eval_one_drift_mini_pct=eval_one_drift_mini_pct,
        eval_hi_spd_315_pct=eval_hi_spd_315_pct,
        ps2_frac=eval_mini_pct,
        one_drift_ps2_frac=eval_one_drift_mini_pct,
        hi_spd_315_frac=eval_hi_spd_315_pct,
        eval_top_kmh=eval_top_kmh,
        eval_avg_kmh=eval_avg_kmh,
        eval_path_ratio=eval_path_ratio,
        best_zero_wall_slot=best_zero_wall_slot,
        best_zero_wall_s=best_zero_wall_s,
        best_zero_wall_actions=best_zero_wall_actions,
        best_zero_wall_race_ms=best_zero_wall_race_ms,
    )


# ---------------------------------------------------------------------------
# Default GPU Environment Factory (`GpuVecEnv` + optional `cuda_native` + `V22ToggleEnvAdapter`)
# ---------------------------------------------------------------------------

def build_real_v22_env(
    *,
    track: str,
    kart: int,
    laps: int,
    num_envs: int,
    key_mode: str,
    env_backend: str,
    grounded_boost_guard: bool,
    auto_reset: bool,
    action_repeat: int = 2,
    enable_rdown_action: bool = False,
    rdown_sustained_2x8ms: bool = True,
    obs_include_raw_steer: bool = False,
    obs_include_one_drift: bool = False,
    sboost_protect_nitro_ms: float = 250.0,
    sboost_dual_rlink_ms: float = 0.0,
    drag_boost_bonus: float = 0.0,
    raceline_json: str = "",
    pure_time_reward: bool = True,
    prog_reward_scale: float = 0.05,
    time_penalty: float = 0.045,
    finish_bonus: float = 50.0,
    fail_penalty: float = 5.0,
    heavy_wall_slam_kmh: float = 25.0,
    heavy_wall_slam_coef: float = 2.5,
    seed: int = 2201,
    official_prob: float = 0.5,
    max_ticks: int = 16000,
    record_8ms: bool | None = None,
    max_record_steps: int | None = None,
    device: str = "cuda",
    assets: Any = None,
) -> tuple[Any, Any]:
    """Construct real `GpuVecEnv` (`ensure_gpu_assets + RlOptions + GpuVecEnv.from_assets`) + `cuda_native` + `V22ToggleEnvAdapter`.

    Returns `(adapter, assets)` so train & eval envs can reuse loaded track geometry cleanly.
    """
    gpu_dir = _WEBCLONE_DIR / "bench" / "gpu"
    for sub in (gpu_dir / "m4", gpu_dir / "cuda_native", gpu_dir / "m3", gpu_dir / "m2", gpu_dir):
        s = str(sub)
        if s not in sys.path:
            sys.path.insert(0, s)

    from gpu_assets import ensure_gpu_assets  # noqa: PLC0415
    from gpu_vec_env import GpuVecEnv  # noqa: PLC0415
    from rl_ref import RlOptions  # noqa: PLC0415
    from macro_toggle_adapter import V22ToggleEnvAdapter  # noqa: PLC0415

    if assets is None:
        assets = ensure_gpu_assets(
            track=str(track),
            tick_ms=8,
            kart=int(kart),
            kart_explicit=True,
            laps=int(laps),
        )
    opts = RlOptions(
        repeat=1,
        tick_ms=8,
        max_steps=int(max_ticks),
        official_prob=float(official_prob),
        laps=int(laps),
        seed=int(seed),
        flying_start=False,
        kart=int(kart),
        finish_aware=True,
    )
    env = GpuVecEnv.from_assets(
        assets,
        options=opts,
        envs=int(num_envs),
        device=str(device),
        auto_reset=bool(auto_reset),
        dual_boost_auto=False,
    )
    if env_backend == "cuda_native":
        from loader import attach_cuda_native  # noqa: PLC0415
        attach_cuda_native(env)
    elif env_backend != "triton":
        raise ValueError(f"Unsupported --env-backend: {env_backend!r}")

    adapter = V22ToggleEnvAdapter(
        env,
        key_mode=str(key_mode),
        action_repeat=int(action_repeat),
        enable_rdown_action=bool(enable_rdown_action),
        rdown_sustained_2x8ms=bool(rdown_sustained_2x8ms),
        obs_include_raw_steer=bool(obs_include_raw_steer),
        obs_include_one_drift=bool(obs_include_one_drift),
        grounded_boost_guard=bool(grounded_boost_guard),
        sboost_protect_nitro_ms=float(sboost_protect_nitro_ms),
        sboost_dual_rlink_ms=float(sboost_dual_rlink_ms),
        pure_time_reward=bool(pure_time_reward),
        auto_reset=bool(auto_reset),
        time_penalty_per_step=float(time_penalty),
        progress_scale=float(prog_reward_scale),
        finish_bonus=float(finish_bonus),
        fail_penalty=float(fail_penalty),
        drag_boost_bonus=float(drag_boost_bonus),
        heavy_wall_slam_kmh=float(heavy_wall_slam_kmh),
        heavy_wall_slam_coef=float(heavy_wall_slam_coef),
        record_8ms=record_8ms,
        max_record_steps=max_record_steps,
        track=str(track),
        kart=int(kart),
        raceline_json=(str(raceline_json).strip() or None),
    )
    return adapter, assets


# ---------------------------------------------------------------------------
# Checkpoint Save / Load (Atomic + Preemption-Safe)
# ---------------------------------------------------------------------------

def save_v22_checkpoint(
    path: Path,
    *,
    model: nn.Module,
    optimizer: torch.optim.Optimizer,
    args: argparse.Namespace,
    state: dict[str, Any],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw_model = getattr(model, "_orig_mod", model)
    mcfg = dict(model_config_dict(raw_model))
    obs_dim_val = int(mcfg.get("obs_dim", V22_OBS_DIM))
    obs_inc_one_drift = bool(getattr(args, "obs_include_one_drift", False)) or (obs_dim_val >= V22_OBS_DIM_WITH_ONE_DRIFT)
    obs_inc_raw_steer = (
        bool(getattr(args, "obs_include_raw_steer", False))
        or obs_inc_one_drift
        or (obs_dim_val >= V22_OBS_DIM_WITH_RAW_STEER)
    )
    mcfg["obs_include_raw_steer"] = obs_inc_raw_steer
    mcfg["obs_include_one_drift"] = obs_inc_one_drift
    mcfg["raceline_json"] = str(getattr(args, "raceline_json", "") or "")
    mcfg["sboost_protect_nitro_ms"] = float(getattr(args, "sboost_protect_nitro_ms", 250.0))
    mcfg["sboost_dual_rlink_ms"] = float(getattr(args, "sboost_dual_rlink_ms", 0.0))
    payload = {
        "schema": "v22_macro_ppo_ckpt_v1",
        "arch": str(args.arch),
        "model_config": mcfg,
        "model_state_dict": raw_model.state_dict(),
        "optimizer_state_dict": optimizer.state_dict(),
        "args": vars(args),
        "state": state,
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    torch.save(payload, tmp)
    os.replace(tmp, path)


def load_v22_weights_only(
    path: Path,
    *,
    model: nn.Module,
    device: torch.device,
) -> dict[str, Any]:
    """Load ONLY model weights & RunningObsNorm (with ``_sync_f32()``) from a STRICT Scheme-A checkpoint.

    Explicitly does NOT restore optimizer moments, round/global_step counters, PB history, or
    collapsed adaptive entropy temperatures (``ent_coef / ent_coef_vec``).
    """
    p = assert_scheme_a_path(path, flag_name="--init-from")
    if not p.is_file():
        raise FileNotFoundError(f"--init-from checkpoint not found: {p}")
    ckpt = torch.load(p, map_location=device, weights_only=False)
    raw_model = getattr(model, "_orig_mod", model)
    compat_info = load_v22_state_dict_compat(raw_model, ckpt["model_state_dict"], strict=True)
    obs_norm_mod = getattr(raw_model, "obs_norm", None)
    if obs_norm_mod is not None and callable(getattr(obs_norm_mod, "_sync_f32", None)):
        obs_norm_mod._sync_f32()
    return compat_info


def load_v22_checkpoint(
    path: Path,
    *,
    model: nn.Module,
    optimizer: torch.optim.Optimizer,
    device: torch.device,
) -> dict[str, Any]:
    ckpt = torch.load(path, map_location=device, weights_only=False)
    raw_model = getattr(model, "_orig_mod", model)
    compat_info = load_v22_state_dict_compat(raw_model, ckpt["model_state_dict"], strict=True)
    if "optimizer_state_dict" in ckpt and ckpt["optimizer_state_dict"]:
        if compat_info.get("exact", True):
            optimizer.load_state_dict(ckpt["optimizer_state_dict"])
        else:
            print(
                f"[V22-PPO] hot-start architecture expansion ({compat_info}); "
                f"copied model weights cleanly and initialized fresh optimizer moments.",
                flush=True,
            )
    return dict(ckpt.get("state") or {})


# ---------------------------------------------------------------------------
# Progress CSV Writer (Atomic Header Creation + Append)
# ---------------------------------------------------------------------------

def _format_progress_csv_row(row: dict[str, Any], columns: Sequence[str]) -> dict[str, Any]:
    clean_row: dict[str, Any] = {}
    for col in columns:
        val = row.get(col, "")
        if val is None:
            clean_row[col] = ""
        elif isinstance(val, float):
            clean_row[col] = f"{val:.6g}" if math.isfinite(val) else ""
        else:
            clean_row[col] = val
    return clean_row


def append_progress_csv(csv_path: Path, row: dict[str, Any]) -> None:
    """Append a row to ``progress.csv``, atomically upgrading legacy headers in place."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    target_cols = list(PROGRESS_CSV_COLUMNS)
    if any(row.get(c) is not None for c in PROGRESS_CSV_RDOWN_EXTRA_COLUMNS):
        target_cols.extend(PROGRESS_CSV_RDOWN_EXTRA_COLUMNS)
    need_header = (not csv_path.exists()) or csv_path.stat().st_size == 0

    if not need_header:
        existing_cols: list[str] = []
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            first_row = next(reader, None)
            if first_row:
                existing_cols = [c.strip() for c in first_row]
        if existing_cols and existing_cols != target_cols:
            upgraded_cols = list(target_cols)
            for col in existing_cols:
                if col not in upgraded_cols:
                    upgraded_cols.append(col)
            with csv_path.open("r", encoding="utf-8", newline="") as f:
                existing_rows = list(csv.DictReader(f, fieldnames=existing_cols))
            if existing_rows and [existing_rows[0].get(c, "").strip() for c in existing_cols] == existing_cols:
                existing_rows = existing_rows[1:]
            tmp_path = csv_path.with_suffix(csv_path.suffix + ".tmp")
            with tmp_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(
                    f,
                    fieldnames=upgraded_cols,
                    extrasaction="ignore",
                    lineterminator="\n",
                )
                writer.writeheader()
                for old_r in existing_rows:
                    writer.writerow({c: ("" if old_r.get(c) is None else old_r.get(c, "")) for c in upgraded_cols})
                writer.writerow(_format_progress_csv_row(row, upgraded_cols))
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
            os.replace(tmp_path, csv_path)
            return

    with csv_path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=target_cols, extrasaction="ignore", lineterminator="\n")
        if need_header:
            writer.writeheader()
        writer.writerow(_format_progress_csv_row(row, target_cols))
        f.flush()


# ---------------------------------------------------------------------------
# Main PPO Training Loop (Testable via Clean Dependency Injection)
# ---------------------------------------------------------------------------

def _clamp_safe_minibatch_size(minibatch_size: int, arch: str) -> int:
    """Clamp macro_transformer minibatch size below CUDA FlashAttention gridDim.z <= 65535."""
    mb = max(1, int(minibatch_size))
    if str(arch) == "macro_transformer" and mb > 65535:
        return 32768
    return mb


def _pb_wall_drop_eligible(max_wall_drop_kmh: float, pb_max_wall_drop_kmh: float) -> bool:
    """Keep the clean-PB rub limit independent from the heavier training penalty threshold."""
    drop = float(max_wall_drop_kmh)
    limit = float(pb_max_wall_drop_kmh)
    return math.isfinite(drop) and math.isfinite(limit) and 0.0 <= drop <= limit


def _zero_wall_candidate(finish_ms: int, clean: bool, wall_hits: int, heavy_slams: int, rescues: int) -> bool:
    """Keep the independent zero-wall record keyed to wall contact, not the PB rub cutoff."""
    return int(finish_ms) > 0 and bool(clean) and int(wall_hits) == 0 and int(heavy_slams) == 0 and int(rescues) == 0


def run_training(
    args: argparse.Namespace,
    *,
    train_env_factory: Callable[[], Any] | None = None,
    eval_env_factory: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Execute V22.0 On-Policy GPU PPO training with full diagnostics and 8ms PB export."""
    validate_v22_scheme_a(args)

    # Seed RNGs deterministically
    seed = int(args.seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)

    # Device & BF16 resolution
    if args.device == "auto":
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(args.device)

    if device.type == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        bf16_supported = bool(getattr(torch.cuda, "is_bf16_supported", lambda: False)())
        use_bf16 = bool(args.bf16) and bf16_supported
    else:
        # CPU bf16 autocast is supported on modern PyTorch, keep opt-in when requested
        use_bf16 = bool(args.bf16) and (args.device == "cpu_bf16_force")

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    skel_dir = Path(args.skeleton_out_dir).resolve() if args.skeleton_out_dir else (out_dir / "skeletons")
    skel_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "progress.csv"
    last_ckpt_path = out_dir / "last.pt"
    best_ckpt_path = out_dir / "best.pt"

    # Build environments (reusing shared GPU assets between train & eval!)
    action_repeat = int(getattr(args, "action_repeat", 2))
    if action_repeat not in (1, 2):
        raise ValueError(f"Unsupported --action-repeat={action_repeat!r}; expected 1 or 2")
    # P1-2: Auto-double default step horizon when action_repeat == 1 (8ms) unless user explicitly set --eval-max-steps
    raw_eval_max_steps = int(getattr(args, "eval_max_steps", 8000))
    eval_max_steps_explicit = bool(getattr(args, "_eval_max_steps_explicit", False))
    eff_eval_max_steps = (
        max(raw_eval_max_steps, 16000)
        if (action_repeat == 1 and (not eval_max_steps_explicit) and raw_eval_max_steps == 8000)
        else raw_eval_max_steps
    )
    eff_max_ticks = max(16000 if action_repeat == 1 else 4000, eff_eval_max_steps * action_repeat)
    enable_rdown_head = bool(getattr(args, "enable_rdown_head", False))
    rdown_sustained_2x8ms = bool(getattr(args, "rdown_sustained_2x8ms", True))
    obs_include_one_drift = bool(getattr(args, "obs_include_one_drift", False))
    obs_include_raw_steer = bool(getattr(args, "obs_include_raw_steer", False)) or obs_include_one_drift
    sboost_protect_nitro_ms = float(getattr(args, "sboost_protect_nitro_ms", 250.0))
    sboost_dual_rlink_ms = max(0.0, float(getattr(args, "sboost_dual_rlink_ms", 0.0)))
    drag_boost_bonus = float(getattr(args, "drag_boost_bonus", 0.0))
    sil_max_pb_margin_s = float(getattr(args, "sil_max_pb_margin_s", 0.30))
    raceline_json = str(getattr(args, "raceline_json", "") or "").strip()
    eval_slot_temps = parse_eval_slot_temps(getattr(args, "eval_slot_temps", "0.0,0.15,0.25,0.40"))
    num_heads = V22_NUM_HEADS_RDOWN if enable_rdown_head else V22_NUM_HEADS
    obs_dim = (
        V22_OBS_DIM_WITH_ONE_DRIFT
        if obs_include_one_drift
        else (V22_OBS_DIM_WITH_RAW_STEER if obs_include_raw_steer else V22_OBS_DIM)
    )
    shared_assets: Any = None
    if train_env_factory is not None:
        train_adapter = train_env_factory()
    else:
        train_adapter, shared_assets = build_real_v22_env(
            track=args.track,
            kart=args.kart,
            laps=args.laps,
            num_envs=args.envs,
            key_mode=args.key_mode,
            env_backend=args.env_backend,
            grounded_boost_guard=args.grounded_boost_guard,
            auto_reset=True,
            action_repeat=action_repeat,
            enable_rdown_action=enable_rdown_head,
            rdown_sustained_2x8ms=rdown_sustained_2x8ms,
            obs_include_raw_steer=obs_include_raw_steer,
            obs_include_one_drift=obs_include_one_drift,
            sboost_protect_nitro_ms=sboost_protect_nitro_ms,
            sboost_dual_rlink_ms=sboost_dual_rlink_ms,
            drag_boost_bonus=drag_boost_bonus,
            raceline_json=raceline_json,
            pure_time_reward=bool(args.pure_time_reward),
            prog_reward_scale=float(args.prog_reward_scale),
            time_penalty=float(args.time_penalty),
            finish_bonus=float(args.finish_bonus),
            fail_penalty=float(args.fail_penalty),
            heavy_wall_slam_kmh=float(getattr(args, "heavy_wall_slam_kmh", 25.0)),
            heavy_wall_slam_coef=float(getattr(args, "heavy_wall_slam_coef", 2.5)),
            seed=seed,
            official_prob=0.5,
            max_ticks=eff_max_ticks,
            device=str(device),
            assets=shared_assets,
        )

    if eval_env_factory is not None:
        eval_adapter = eval_env_factory()
    else:
        eval_adapter, shared_assets = build_real_v22_env(
            track=args.track,
            kart=args.kart,
            laps=args.laps,
            num_envs=args.eval_envs,
            key_mode=args.key_mode,
            env_backend=args.env_backend,
            grounded_boost_guard=args.grounded_boost_guard,
            auto_reset=False,
            action_repeat=action_repeat,
            enable_rdown_action=enable_rdown_head,
            rdown_sustained_2x8ms=rdown_sustained_2x8ms,
            obs_include_raw_steer=obs_include_raw_steer,
            obs_include_one_drift=obs_include_one_drift,
            sboost_protect_nitro_ms=sboost_protect_nitro_ms,
            sboost_dual_rlink_ms=sboost_dual_rlink_ms,
            drag_boost_bonus=drag_boost_bonus,
            raceline_json=raceline_json,
            pure_time_reward=bool(args.pure_time_reward),
            prog_reward_scale=float(args.prog_reward_scale),
            time_penalty=float(args.time_penalty),
            finish_bonus=float(args.finish_bonus),
            fail_penalty=float(args.fail_penalty),
            heavy_wall_slam_kmh=float(getattr(args, "heavy_wall_slam_kmh", 25.0)),
            heavy_wall_slam_coef=float(getattr(args, "heavy_wall_slam_coef", 2.5)),
            seed=seed + 1000,
            official_prob=1.0,
            max_ticks=eff_max_ticks,
            record_8ms=True,
            max_record_steps=max(8192, eff_eval_max_steps),
            device=str(device),
            assets=shared_assets,
        )

    # Resolve true multi-lap track length from adapter/centerline/vec_env
    track_length_m = _resolve_adapter_track_length_m(train_adapter, eval_adapter, fallback=2800.0)
    obs_total_len_m = _resolve_obs_total_progress_len_m(train_adapter, eval_adapter, fallback=track_length_m)

    # Build model
    head_mode = str(getattr(args, "head_mode", "independent"))
    ar_hidden = int(getattr(args, "ar_hidden", 64))
    base_model = build_v22_model(
        arch=args.arch,
        preset=args.model_preset,
        obs_dim=obs_dim,
        num_heads=num_heads,
        use_obs_norm=bool(args.norm_obs),
        head_mode=head_mode,
        ar_hidden=ar_hidden,
        aux_phys_coef=float(getattr(args, "aux_phys_coef", 0.0)),
        kart_profile_cond=bool(getattr(args, "kart_profile_cond", False)),
    ).to(device)
    param_counts = count_parameters(base_model)
    model: nn.Module = base_model
    actor_only_fn: Callable[[torch.Tensor], torch.Tensor] = base_model.forward_actor_only
    critic_only_fn: Callable[[torch.Tensor], torch.Tensor] = base_model.forward_critic_only
    do_torch_compile = bool(args.compile) and hasattr(torch, "compile") and device.type == "cuda"
    if do_torch_compile:
        model = torch.compile(base_model)  # type: ignore[assignment]
        actor_only_fn = torch.compile(base_model.forward_actor_only)  # type: ignore[assignment]
        critic_only_fn = torch.compile(base_model.forward_critic_only)  # type: ignore[assignment]

    optimizer = make_adam_optimizer(
        base_model.parameters(),
        lr=float(args.lr),
        eps=1e-5,
        weight_decay=0.0,
        device=device,
    )

    # V22.8 RL upgrade options (backward-compatible defaults when omitted)
    mask_invalid_entropy = bool(getattr(args, "mask_invalid_entropy", False))
    per_head_entropy = bool(getattr(args, "per_head_entropy", False))
    raw_head_tgt_spec = str(getattr(args, "head_target_entropy", "0.18,0.18,0.16,0.25,0.25,0.22"))
    raw_head_parts = [tok.strip() for tok in raw_head_tgt_spec.split(",") if tok.strip()]
    if num_heads == V22_NUM_HEADS_RDOWN and len(raw_head_parts) == V22_NUM_HEADS:
        raw_head_tgt_spec = raw_head_tgt_spec + ",0.15,0.15"
    head_target_ent_start = parse_per_head_floats(raw_head_tgt_spec, expected=num_heads)
    head_target_ent_end_raw = str(getattr(args, "head_target_entropy_end", "") or "").strip()
    if head_target_ent_end_raw:
        raw_end_parts = [tok.strip() for tok in head_target_ent_end_raw.split(",") if tok.strip()]
        if num_heads == V22_NUM_HEADS_RDOWN and len(raw_end_parts) == V22_NUM_HEADS:
            head_target_ent_end_raw = head_target_ent_end_raw + ",0.12,0.12"
        head_target_ent_end = parse_per_head_floats(head_target_ent_end_raw, expected=num_heads)
    else:
        head_target_ent_end = None
    head_ent_coef_min = float(getattr(args, "head_ent_coef_min", 0.0005))
    head_ent_coef_max = float(getattr(args, "head_ent_coef_max", 0.08))
    adv_norm_scope = str(getattr(args, "adv_norm_scope", "minibatch")).strip().lower()
    if adv_norm_scope not in ("rollout", "minibatch"):
        raise ValueError(f"Unsupported --adv-norm-scope={adv_norm_scope!r}; expected 'rollout' or 'minibatch'")
    adv_std_floor = float(getattr(args, "adv_std_floor", 0.05))
    ref_pb_json = str(getattr(args, "ref_pb_json", "") or "").strip()
    pbrs_coef = float(getattr(args, "pbrs_coef", 0.0))
    pbrs_bins = int(getattr(args, "pbrs_bins", 2048))
    go_explore_seed_json = str(getattr(args, "go_explore_seed_json", "") or "").strip()
    go_explore_on_done = bool(getattr(args, "go_explore_on_done", True))
    exit_feedback_dir = str(getattr(args, "exit_feedback_dir", "") or "").strip()
    exit_scan_every = max(1, int(getattr(args, "exit_scan_every", 10)))
    sil_mode = str(getattr(args, "sil_mode", "clip")).strip().lower()
    sil_awr_beta = float(getattr(args, "sil_awr_beta", 1.0))
    sil_awr_max_weight = float(getattr(args, "sil_awr_max_weight", 20.0))
    sil_harvest_rollout = bool(getattr(args, "sil_harvest_rollout", False))
    sil_harvest_min_adv = float(getattr(args, "sil_harvest_min_adv", 0.5))
    sil_harvest_max_per_round = int(getattr(args, "sil_harvest_max_per_round", 4))
    critic_warmup_rounds = max(0, int(getattr(args, "critic_warmup_rounds", 0)))
    teacher_ckpt = str(getattr(args, "teacher_ckpt", "") or "").strip()
    teacher_kl_coef = float(getattr(args, "teacher_kl_coef", 0.0))
    teacher_kl_anneal_rounds = max(0, int(getattr(args, "teacher_kl_anneal_rounds", 0)))

    # Training state (restored if resuming)
    global_step = 0
    start_round = 0
    best_det_s: float | None = None
    best_sampled_s: float | None = None
    best_clean_s: float | None = None
    best_clean_wall_hits: int | None = None
    best_clean_heavy_slams: int | None = None
    has_zero_slam_clean_pb: bool = False
    peak_dist_m: float = 0.0
    allow_wall_hits = bool(getattr(args, "allow_wall_hits", True))
    heavy_wall_slam_kmh = float(getattr(args, "heavy_wall_slam_kmh", 25.0))
    pb_max_wall_drop_kmh = float(getattr(args, "pb_max_wall_drop_kmh", 5.0))
    heavy_wall_slam_coef = float(getattr(args, "heavy_wall_slam_coef", 2.5))
    sil_max_heavy_slams = int(getattr(args, "sil_max_heavy_slams", 0))
    ent_coef = float(args.ent_coef)
    ent_coef_vec: list[float] = [float(ent_coef)] * num_heads
    last_eval_report: V22EvalReport | None = None
    exported_jsons: list[str] = []
    milestone_steps = parse_milestone_steps(getattr(args, "milestone_steps", ""))
    saved_milestones: set[int] = set()
    milestone_ckpts: list[str] = []

    resume_path: Path | None = None
    if args.resume:
        resume_path = Path(args.resume)
    elif args.resume_last and last_ckpt_path.is_file():
        resume_path = last_ckpt_path
    init_from_raw = str(getattr(args, "init_from", "") or "").strip()

    resumed_state: dict[str, Any] = {}
    if resume_path is not None and resume_path.is_file():
        rstate = load_v22_checkpoint(resume_path, model=model, optimizer=optimizer, device=device)
        resumed_state = rstate
        global_step = int(rstate.get("global_step", 0))
        start_round = int(rstate.get("round", 0))
        best_det_s = rstate.get("best_det_s")
        best_sampled_s = rstate.get("best_sampled_s")
        best_clean_s = rstate.get("best_clean_s")
        best_clean_wall_hits = rstate.get("best_clean_wall_hits")
        best_clean_heavy_slams = rstate.get("best_clean_heavy_slams")
        has_zero_slam_clean_pb = bool(rstate.get("has_zero_slam_clean_pb", False))
        peak_dist_m = float(rstate.get("peak_dist_m", 0.0))
        ent_coef = float(rstate.get("ent_coef", ent_coef))
        saved_ent_vec = rstate.get("ent_coef_vec")
        if isinstance(saved_ent_vec, list) and len(saved_ent_vec) == num_heads:
            ent_coef_vec = [float(x) for x in saved_ent_vec]
        elif isinstance(saved_ent_vec, list) and len(saved_ent_vec) < num_heads:
            ent_coef_vec = [float(x) for x in saved_ent_vec] + [float(ent_coef)] * (num_heads - len(saved_ent_vec))
        else:
            ent_coef_vec = [float(ent_coef)] * num_heads
        saved_milestones = {int(x) for x in (rstate.get("saved_milestones") or [])}
        print(
            f"[V22-PPO] resumed from {resume_path} | round={start_round} steps={global_step} "
            f"peak_dist_m={peak_dist_m:.1f} best_clean_s={best_clean_s} "
            f"saved_milestones={sorted(saved_milestones)}",
            flush=True,
        )
    elif init_from_raw:
        init_compat = load_v22_weights_only(Path(init_from_raw), model=model, device=device)
        # Keep fresh optimizer, round=0, global_step=0, and fresh ent_coef / ent_coef_vec from CLI!
        print(
            f"[V22-PPO] initialized weights+obs_norm from {init_from_raw} ({init_compat}) | "
            f"fresh optimizer, round=0, steps=0, ent_coef={ent_coef:g}",
            flush=True,
        )

    # Self-bootstrapping helpers (STRICT Scheme A)
    go_explore_bank = V22GoExploreBank(
        num_buckets=int(args.go_explore_buckets),
        seed=seed + 17,
    )
    if resumed_state:
        saved_loss = resumed_state.get("weak_bucket_loss")
        saved_visits = resumed_state.get("weak_bucket_visits")
        if (
            isinstance(saved_loss, list)
            and isinstance(saved_visits, list)
            and len(saved_loss) == go_explore_bank.num_buckets
            and len(saved_visits) == go_explore_bank.num_buckets
        ):
            go_explore_bank.bucket_loss[:] = np.asarray(saved_loss, dtype=np.float64)
            go_explore_bank.bucket_visits[:] = np.asarray(saved_visits, dtype=np.float64)
            go_explore_bank._visits_since_halved = float(resumed_state.get("weak_visits_since_halved", 0.0))
    sil_buffer = V22SelfImitationBuffer(
        max_episodes=int(args.sil_max_episodes),
        gamma=float(args.gamma),
        allow_pre_finish=bool(getattr(args, "sil_allow_pre_finish", False)),
        device=device,
    )
    sil_buffer.policy_version = int(start_round)

    # Optional V22.8 / V23 PBRS Time-Residual Shaper + Dense Go-Explore Seeding + Startup SIL Pre-Seeding (STRICT Scheme A)
    pbrs_shaper: V22PBRSTimeShaper | None = None
    pbrs_rep: dict[str, Any] | None = None
    seed_rep: dict[str, Any] | None = None
    eff_go_seed_json = go_explore_seed_json or (ref_pb_json if (ref_pb_json and float(args.go_explore_frac) > 0.0) else "")
    go_seeded_via_pbrs = False
    if ref_pb_json and pbrs_coef != 0.0:
        want_seed_same = bool(
            bool(args.snapshot_actions)
            and eff_go_seed_json
            and Path(eff_go_seed_json).resolve() == Path(ref_pb_json).resolve()
        )
        pbrs_shaper, pbrs_rep = V22PBRSTimeShaper.from_json(
            eval_adapter,
            ref_pb_json,
            total_len=track_length_m,
            obs_total_len=obs_total_len_m,
            pbrs_coef=pbrs_coef,
            gamma=float(args.gamma),
            num_bins=pbrs_bins,
            action_repeat=action_repeat,
            key_mode=args.key_mode,
            device=device,
            go_explore_bank=go_explore_bank if want_seed_same else None,
            capture_go_explore=want_seed_same,
        )
        go_seeded_via_pbrs = want_seed_same
        print(
            f"[V22-PBRS] loaded ref PB {Path(ref_pb_json).name} | coef={pbrs_coef:g} bins={pbrs_shaper.num_bins} "
            f"ref_s={pbrs_rep['race_ms'] / 1000.0:.3f}s seeded_buckets={go_explore_bank.num_populated}",
            flush=True,
        )
    elif pbrs_coef != 0.0:
        # V23 G2 / Stage 0 pure-geometry cold-start potential (works from step 0 on any track, zero external data!)
        geom_cl = getattr(getattr(train_adapter, "assembler", None), "centerline", None)
        if geom_cl is None:
            geom_cl = getattr(getattr(eval_adapter, "assembler", None), "centerline", None)
        if geom_cl is not None:
            pbrs_shaper = V22PBRSTimeShaper.from_centerline_geometry(
                geom_cl,
                total_len=track_length_m,
                obs_total_len=obs_total_len_m,
                pbrs_coef=pbrs_coef,
                gamma=float(args.gamma),
                num_bins=pbrs_bins,
                laps=int(getattr(args, "laps", 2)),
                device=device,
            )
            print(
                f"[V22-PBRS] cold-start geometry profile | coef={pbrs_coef:g} bins={pbrs_shaper.num_bins} "
                f"T_geom(0)={float(pbrs_shaper.ref_time_lut[0].item()):.3f}s raceline={raceline_json or 'centerline'}",
                flush=True,
            )
    sil_buffer._pbrs_shaper = pbrs_shaper
    if eff_go_seed_json and (not go_seeded_via_pbrs) and bool(args.snapshot_actions):
        seed_rep = replay_json_on_adapter(
            eval_adapter,
            eff_go_seed_json,
            action_repeat=action_repeat,
            key_mode=args.key_mode,
            track_length_m=track_length_m,
            go_explore_bank=go_explore_bank,
            capture_go_explore=True,
            go_explore_source_tag="go_seed",
            pbrs_shaper=pbrs_shaper,
            device=device,
        )
        print(
            f"[V22-GO-SEED] seeded {go_explore_bank.num_populated}/{go_explore_bank.num_buckets} buckets "
            f"from {Path(eff_go_seed_json).name} (race_s={seed_rep['race_ms'] / 1000.0:.3f}s)",
            flush=True,
        )

    # P1-5: Pre-seed SIL buffer at startup from self-produced --ref-pb-json / --go-explore-seed-json (STRICT Scheme A!)
    if bool(args.seed_sil) and float(args.sil_coef) > 0.0:
        startup_sil_reps: list[dict[str, Any]] = []
        if pbrs_rep is not None:
            startup_sil_reps.append(pbrs_rep)
        if seed_rep is not None:
            startup_sil_reps.append(seed_rep)
        if not startup_sil_reps and (ref_pb_json or go_explore_seed_json):
            sil_seed_path = ref_pb_json or go_explore_seed_json
            startup_sil_reps.append(
                replay_json_on_adapter(
                    eval_adapter,
                    sil_seed_path,
                    action_repeat=action_repeat,
                    key_mode=args.key_mode,
                    track_length_m=track_length_m,
                    pure_time_reward=bool(args.pure_time_reward),
                    prog_reward_scale=float(args.prog_reward_scale),
                    time_penalty=float(args.time_penalty),
                    finish_bonus=float(args.finish_bonus),
                    fail_penalty=float(args.fail_penalty),
                    pbrs_shaper=pbrs_shaper,
                    device=device,
                )
            )
        for s_rep in startup_sil_reps:
            s_raw = s_rep.get("raw_rewards", s_rep["rewards"])
            if int(s_raw.shape[0]) <= 0:
                continue
            s_clean_ok = (
                int(s_rep.get("rescues", 0)) == 0
                and int(s_rep.get("heavy_slams", 0)) <= sil_max_heavy_slams
                and int(s_rep.get("airborne_starts", 0)) == 0
            )
            if not s_clean_ok:
                continue
            s_fin = bool(s_rep.get("finished", False))
            s_race_s = float(s_rep["race_ms"]) / 1000.0
            s_score = (10_000.0 - s_race_s) if s_fin else float(s_raw.sum().item())
            sil_buffer.add_episode(
                s_rep["obs"],
                s_rep["actions"],
                s_raw,
                score=s_score,
                dist_m=float(s_rep["max_dist_m"]),
                clean_finish=s_fin,
                pbrs_shaper=pbrs_shaper,
                rewards_include_pbrs=False,
                final_obs=s_rep.get("final_obs"),
                is_truncated=(int(s_rep.get("done_last", 0)) == 2),
            )
        if sil_buffer.num_transitions > 0:
            print(
                f"[V22-SIL-SEED] pre-seeded {len(sil_buffer.episodes)} episode(s) "
                f"({sil_buffer.num_transitions:,} transitions, pbrs_aligned={pbrs_shaper is not None})",
                flush=True,
            )

    # Optional V22.8 / V23 Bidirectional ExIt feedback scanner (STRICT Scheme A — dynamic bucket overwrite unlocked!)
    exit_scanner: V22ExitFeedbackScanner | None = None
    if exit_feedback_dir:
        exit_scanner = V22ExitFeedbackScanner(exit_feedback_dir)
        n_ing = exit_scanner.scan_and_ingest(
            eval_adapter,
            sil_buffer,
            go_explore_bank=go_explore_bank if bool(args.snapshot_actions) else None,
            capture_go_explore=bool(args.snapshot_actions),
            pbrs_shaper=pbrs_shaper,
            sil_max_heavy_slams=sil_max_heavy_slams,
            action_repeat=action_repeat,
            key_mode=args.key_mode,
            track_length_m=track_length_m,
            pure_time_reward=bool(args.pure_time_reward),
            prog_reward_scale=float(args.prog_reward_scale),
            time_penalty=float(args.time_penalty),
            finish_bonus=float(args.finish_bonus),
            fail_penalty=float(args.fail_penalty),
            device=device,
            baseline_time_s=best_clean_s,
            strict_clean=True,
        )
        if n_ing > 0:
            print(
                f"[V22-EXIT] startup ingested {n_ing} 0-ULP JSON(s) from {exit_feedback_dir} -> "
                f"sil_transitions={sil_buffer.num_transitions:,}",
                flush=True,
            )

    # Optional V22.8 Frozen Teacher Policy for KL anchoring / 8ms distillation (STRICT Scheme A)
    teacher_model: nn.Module | None = None
    if teacher_ckpt and teacher_kl_coef > 0.0:
        teacher_model = load_frozen_teacher_model(teacher_ckpt, device=device)
        anneal_note = f" anneal_rounds={teacher_kl_anneal_rounds}" if teacher_kl_anneal_rounds > 0 else " constant"
        print(
            f"[V22-TEACHER] loaded frozen teacher {Path(teacher_ckpt).name} | kl_coef={teacher_kl_coef:g}{anneal_note}",
            flush=True,
        )

    # V23 Item 4: Hoist all static PPO loss branches outside torch.compile so --compile hits 100%
    # even when --teacher-ckpt, --head-mode ar6, or --critic-warmup-rounds are enabled!
    autocast_type = "cuda" if device.type == "cuda" else "cpu"
    norm_adv_in_mb_static = adv_norm_scope != "rollout"
    has_teacher_static = (teacher_model is not None) and (teacher_kl_coef > 0.0)
    ppo_loss_fn = make_ppo_loss_step(
        autocast_type=autocast_type,
        use_bf16=use_bf16,
        clip_eps=float(args.clip_eps),
        clip_vloss=bool(args.clip_vloss),
        vf_coef=float(args.vf_coef),
        normalize_adv_in_mb=norm_adv_in_mb_static,
        adv_std_floor=adv_std_floor if norm_adv_in_mb_static else 0.0,
        mask_invalid_entropy=mask_invalid_entropy,
        sboost_protect_nitro_ms=sboost_protect_nitro_ms,
        sboost_dual_rlink_ms=sboost_dual_rlink_ms,
        use_per_head_ent=per_head_entropy,
        is_ar6=(head_mode == "ar6"),
        has_teacher=has_teacher_static,
        teacher_kl_coef=teacher_kl_coef,
        num_heads=num_heads,
        key_mode=args.key_mode,
        critic_only=False,
    )
    ppo_loss_fn_no_teacher = (
        make_ppo_loss_step(
            autocast_type=autocast_type,
            use_bf16=use_bf16,
            clip_eps=float(args.clip_eps),
            clip_vloss=bool(args.clip_vloss),
            vf_coef=float(args.vf_coef),
            normalize_adv_in_mb=norm_adv_in_mb_static,
            adv_std_floor=adv_std_floor if norm_adv_in_mb_static else 0.0,
            mask_invalid_entropy=mask_invalid_entropy,
            sboost_protect_nitro_ms=sboost_protect_nitro_ms,
            sboost_dual_rlink_ms=sboost_dual_rlink_ms,
            use_per_head_ent=per_head_entropy,
            is_ar6=(head_mode == "ar6"),
            has_teacher=False,
            teacher_kl_coef=0.0,
            num_heads=num_heads,
            key_mode=args.key_mode,
            critic_only=False,
        )
        if has_teacher_static
        else ppo_loss_fn
    )
    critic_warmup_loss_fn = (
        make_ppo_loss_step(
            autocast_type=autocast_type,
            use_bf16=use_bf16,
            clip_eps=float(args.clip_eps),
            clip_vloss=bool(args.clip_vloss),
            vf_coef=float(args.vf_coef),
            normalize_adv_in_mb=False,
            adv_std_floor=0.0,
            mask_invalid_entropy=False,
            sboost_protect_nitro_ms=sboost_protect_nitro_ms,
            sboost_dual_rlink_ms=sboost_dual_rlink_ms,
            use_per_head_ent=False,
            is_ar6=(head_mode == "ar6"),
            has_teacher=False,
            teacher_kl_coef=0.0,
            num_heads=num_heads,
            critic_only=True,
        )
        if critic_warmup_rounds > 0
        else None
    )
    if do_torch_compile:
        ppo_loss_fn = torch.compile(ppo_loss_fn)
        if has_teacher_static:
            ppo_loss_fn_no_teacher = torch.compile(ppo_loss_fn_no_teacher)
        else:
            ppo_loss_fn_no_teacher = ppo_loss_fn
        if critic_warmup_loss_fn is not None:
            critic_warmup_loss_fn = torch.compile(critic_warmup_loss_fn)
    eff_tkl_gpu = torch.zeros((), dtype=torch.float32, device=device)
    effective_teacher_kl_coef = 0.0
    announced_teacher_anneal_done = False

    # Preallocate rollout buffers on device (0-sync during rollout!)
    num_envs = int(args.envs)
    rollout_steps = int(args.rollout_steps)
    batch_size = rollout_steps * num_envs
    raw_minibatch_size = max(1, min(int(args.minibatch_size), batch_size))
    minibatch_size = _clamp_safe_minibatch_size(raw_minibatch_size, str(args.arch))
    if minibatch_size != raw_minibatch_size:
        print(
            f"[V22-PPO] clamped minibatch_size {raw_minibatch_size} -> {minibatch_size} "
            f"(CUDA FlashAttention gridDim.z <= 65535)",
            flush=True,
        )

    obs_buf = torch.empty((rollout_steps, num_envs, obs_dim), dtype=torch.float32, device=device)
    final_obs_buf = torch.empty((rollout_steps, num_envs, obs_dim), dtype=torch.float32, device=device)
    act_buf = torch.empty((rollout_steps, num_envs, num_heads), dtype=torch.float32, device=device)
    logp_buf = torch.empty((rollout_steps, num_envs), dtype=torch.float32, device=device)
    val_buf = torch.empty((rollout_steps, num_envs), dtype=torch.float32, device=device)
    rew_buf = torch.empty((rollout_steps, num_envs), dtype=torch.float32, device=device)
    done_buf = torch.empty((rollout_steps, num_envs), dtype=torch.int8, device=device)
    clean_step_buf = (
        torch.empty((rollout_steps, num_envs), dtype=torch.bool, device=device)
        if sil_harvest_rollout
        else None
    )
    act_u8_buf = torch.empty((num_envs, num_heads), dtype=torch.uint8, device=device)
    # Preallocated contiguous PPO epoch-shuffle buffers (1 index_select/epoch + zero-copy slices!)
    shuf_obs = torch.empty((batch_size, obs_dim), dtype=torch.float32, device=device)
    shuf_act = torch.empty((batch_size, num_heads), dtype=torch.float32, device=device)
    shuf_logp = torch.empty((batch_size,), dtype=torch.float32, device=device)
    shuf_val = torch.empty((batch_size,), dtype=torch.float32, device=device)
    shuf_adv = torch.empty((batch_size,), dtype=torch.float32, device=device)
    shuf_ret = torch.empty((batch_size,), dtype=torch.float32, device=device)
    inv_track_length_m = 1.0 / max(1.0, float(track_length_m))
    dt_step_s = float(getattr(train_adapter, "decision_ms", 8 * action_repeat)) / 1000.0
    protect_prefix_envs = max(1, num_envs // 8)
    did_go_cold_scatter = False
    bucket_vref_kmh_gpu = torch.zeros((go_explore_bank.num_buckets,), dtype=torch.float32, device=device)

    # Running episode stats on device (0-sync during rollout loop!)
    cur_obs, _ = _unpack_reset(train_adapter.reset())
    cur_obs = cur_obs.to(device=device, dtype=torch.float32)
    prev_prog_m = torch.zeros((num_envs,), dtype=torch.float32, device=device)
    ep_ret_acc = torch.zeros((num_envs,), dtype=torch.float32, device=device)
    ep_len_acc = torch.zeros((num_envs,), dtype=torch.float32, device=device)
    zero_envs_f = torch.zeros((num_envs,), dtype=torch.float32, device=device)
    go_num_buckets = go_explore_bank.num_buckets
    go_min_p = float(go_explore_bank.min_progress)
    go_span_p = max(1e-6, float(go_explore_bank.max_progress - go_explore_bank.min_progress))
    prev_bucket_gpu = torch.full((num_envs,), -1, dtype=torch.long, device=device)
    neg_one_b_gpu = torch.full((num_envs,), -1, dtype=torch.long, device=device)
    has_train_step_telem = hasattr(train_adapter, "get_step_telemetry")
    go_explore_weak_weight = bool(getattr(args, "go_explore_weak_weight", True))
    recent_ep_ret_sum = 0.0
    recent_ep_len_sum = 0.0
    recent_ep_cnt = 0

    # Preemption signal handler
    stop_requested = {"flag": False}

    def _on_signal(signum: int, _frame: Any) -> None:
        stop_requested["flag"] = True
        print(f"[V22-PPO] received signal {signum}; flushing checkpoint after current round.", flush=True)

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM) if hasattr(signal, "SIGTERM") else None
    try:
        signal.signal(signal.SIGINT, _on_signal)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _on_signal)
    except ValueError:
        # Running inside non-main thread (e.g. test runner)
        pass

    print(
        f"[V22-PPO] start | arch={args.arch} preset={args.model_preset} params={param_counts['total']:,} "
        f"(actor={param_counts['actor_branch']:,}, critic={param_counts['critic_branch']:,}) | "
        f"envs={num_envs} T={rollout_steps} mb={minibatch_size} epochs={args.ppo_epochs} "
        f"bf16={use_bf16} key_mode={args.key_mode} backend={args.env_backend} "
        f"pure_time={bool(args.pure_time_reward)} grounded_guard={bool(args.grounded_boost_guard)} "
        f"allow_wall_hits={allow_wall_hits} "
        f"heavy_slam_kmh={heavy_wall_slam_kmh:g} heavy_slam_coef={heavy_wall_slam_coef:g} "
        f"fail_penalty={float(args.fail_penalty):g} rescue_penalty={float(args.rescue_penalty):g} "
        f"sil_max_heavy_slams={sil_max_heavy_slams} "
        f"track_length_m={track_length_m:.1f} eval_every={int(args.eval_every)} "
        f"milestones={milestone_steps}",
        flush=True,
    )

    train_t0 = time.perf_counter()
    autocast_type = "cuda" if device.type == "cuda" else "cpu"
    round_idx = start_round
    eval_round_version = 0
    best_zero_wall_s = resumed_state.get("best_zero_wall_s")
    sil_fused = False
    sil_pre_snapshot = None
    auto_warm_remaining = 0
    auto_warm_cooldown_remaining = 0
    auto_warm_triggers = 0
    teacher_safe_round = 0
    previous_eval_s = None
    previous_rollout_value = None
    previous_obs_mean: torch.Tensor | None = None
    previous_obs_std: torch.Tensor | None = None
    previous_value_median: float | None = None
    total_steps_target = int(args.total_steps)
    max_rounds = int(args.max_rounds)
    max_wall_s = float(args.hours) * 3600.0 if float(args.hours) > 0.0 else 0.0
    last_summary: dict[str, Any] = {}

    def _cur_state_dict() -> dict[str, Any]:
        return {
            "round": round_idx,
            "best_zero_wall_s": best_zero_wall_s,
            "global_step": global_step,
            "best_det_s": best_det_s,
            "best_sampled_s": best_sampled_s,
            "best_clean_s": best_clean_s,
            "best_clean_wall_hits": best_clean_wall_hits,
            "best_clean_heavy_slams": best_clean_heavy_slams,
            "has_zero_slam_clean_pb": bool(has_zero_slam_clean_pb),
            "peak_dist_m": peak_dist_m,
            "ent_coef": ent_coef,
            "ent_coef_vec": [float(x) for x in ent_coef_vec],
            "saved_milestones": sorted(saved_milestones),
            "weak_bucket_loss": [float(x) for x in go_explore_bank.bucket_loss.tolist()],
            "weak_bucket_visits": [float(x) for x in go_explore_bank.bucket_visits.tolist()],
            "weak_visits_since_halved": float(go_explore_bank._visits_since_halved),
        }

    try:
        while global_step < total_steps_target and not stop_requested["flag"]:
            if max_rounds > 0 and (round_idx - start_round) >= max_rounds:
                break
            if max_wall_s > 0.0 and (time.perf_counter() - train_t0) >= max_wall_s:
                break

            round_idx += 1
            round_t0 = time.perf_counter()
            stage_timers = {k: StageTimer(device) for k in ("rollout", "gae", "ppo", "sil")}
            go_explore_bank.expire(eval_round=eval_round_version, ppo_round=round_idx)
            go_explore_bank.ppo_round = round_idx
            go_explore_bank.eval_round = eval_round_version
            sil_buffer.policy_version = round_idx

            # Cosine/linear LR decay schedule
            progress_frac_train = min(1.0, float(global_step) / max(1.0, float(total_steps_target)))
            lr_now = float(args.lr) * (
                float(args.lr_end_factor) + (1.0 - float(args.lr_end_factor)) * (1.0 - progress_frac_train)
            )
            for pg in optimizer.param_groups:
                pg["lr"] = lr_now

            # Optional Go-Explore mid-track reset (STRICT Scheme A — own bank only)
            # When go_explore_on_done=True (V22.8 default): NEVER overwrite running envs mid-episode!
            # Only scatter once at cold start (if bank already pre-seeded), then inject ONLY on natural done!=0 resets.
            go_explore_resets = 0
            if bool(args.snapshot_actions) and float(args.go_explore_frac) > 0.0 and go_explore_bank.num_populated > 0:
                do_round_start_scatter = (not go_explore_on_done) or (
                    (not did_go_cold_scatter) and (round_idx == start_round + 1)
                )
                if do_round_start_scatter:
                    go_explore_resets, refreshed_obs = go_explore_bank.apply_to_env(
                        train_adapter,
                        num_envs=num_envs,
                        go_explore_frac=min(0.25, float(args.go_explore_frac)),
                        protect_prefix_envs=protect_prefix_envs,
                        weak_weighted=go_explore_weak_weight,
                    )
                    did_go_cold_scatter = True
                    if refreshed_obs is not None:
                        cur_obs = refreshed_obs.to(device=device, dtype=torch.float32)
                    elif go_explore_resets > 0 and hasattr(train_adapter, "get_obs"):
                        cur_obs = train_adapter.get_obs().to(device=device, dtype=torch.float32)
                    if go_explore_resets > 0 and hasattr(train_adapter, "prev_route_dist"):
                        prev_prog_m.copy_(train_adapter.prev_route_dist[:num_envs].to(device=device, dtype=torch.float32))
                    if go_explore_resets > 0:
                        prev_bucket_gpu.fill_(-1)

            # Periodic bidirectional ExIt scan (STRICT Scheme A — dynamic bucket replacement always enabled!)
            if exit_scanner is not None and ((round_idx - start_round) % exit_scan_every == 0):
                n_exit_new = exit_scanner.scan_and_ingest(
                    eval_adapter,
                    sil_buffer,
                    go_explore_bank=go_explore_bank if bool(args.snapshot_actions) else None,
                    capture_go_explore=bool(args.snapshot_actions),
                    pbrs_shaper=pbrs_shaper,
                    sil_max_heavy_slams=sil_max_heavy_slams,
                    action_repeat=action_repeat,
                    key_mode=args.key_mode,
                    track_length_m=track_length_m,
                    pure_time_reward=bool(args.pure_time_reward),
                    prog_reward_scale=float(args.prog_reward_scale),
                    time_penalty=float(args.time_penalty),
                    finish_bonus=float(args.finish_bonus),
                    fail_penalty=float(args.fail_penalty),
                    device=device,
                    baseline_time_s=best_clean_s,
                    strict_clean=True,
                )
                if n_exit_new > 0:
                    print(
                        f"[V22-EXIT] r={round_idx:04d} ingested {n_exit_new} new 0-ULP JSON(s) -> "
                        f"sil_transitions={sil_buffer.num_transitions:,}",
                        flush=True,
                    )

            # Critic warmup guard (freezes Actor & macro_encoder while Critic adapts to new PBRS/ExIt targets)
            is_critic_warmup = ((critic_warmup_rounds > 0) and ((round_idx - start_round) <= critic_warmup_rounds)) or auto_warm_remaining > 0
            if auto_warm_remaining > 0:
                print(f"[STABILITY-GUARD] Critic-only warmup active ({auto_warm_remaining} rounds remaining); obs_norm frozen", flush=True)

            # ---------------------------------------------------------------
            # Stage 1: Rollout Collection (strictly 0-sync inner loop)
            # ---------------------------------------------------------------
            t_rollout0 = time.perf_counter()
            stage_timers["rollout"].start()
            model.eval()
            act_sum_gpu = torch.zeros((num_heads,), dtype=torch.float32, device=device)
            ent_head_sum_gpu = torch.zeros((num_heads,), dtype=torch.float32, device=device)
            valid_head_sum_gpu = torch.zeros((num_heads,), dtype=torch.float32, device=device)
            masked_ent_head_sum_gpu = torch.zeros((num_heads,), dtype=torch.float32, device=device)
            ep_ret_sum_gpu = torch.zeros((), dtype=torch.float32, device=device)
            ep_len_sum_gpu = torch.zeros((), dtype=torch.float32, device=device)
            ep_cnt_gpu = torch.zeros((), dtype=torch.float32, device=device)
            go_explore_resets_gpu = torch.zeros((), dtype=torch.float32, device=device)
            rollout_bucket_visits_gpu = torch.zeros((go_num_buckets,), dtype=torch.float32, device=device)
            rollout_bucket_loss_gpu = torch.zeros((go_num_buckets,), dtype=torch.float32, device=device)
            is_ar6_train = head_mode == "ar6"
            go_explore_on_done_active = (
                go_explore_on_done
                and bool(args.snapshot_actions)
                and float(args.go_explore_frac) > 0.0
                and go_explore_bank.num_populated > 0
                and num_envs > protect_prefix_envs
            )
            # Keep at least 75% of reset slots on the official 0m start distribution.
            go_explore_frac_f = min(0.25, float(args.go_explore_frac))

            with torch.no_grad():
                for t in range(rollout_steps):
                    obs_buf[t].copy_(cur_obs)
                    # Rollout inner loop runs Actor-only (BF16); strict FP32 Critic is decoupled into large batch chunks after the loop!
                    vm_base_t = (
                        compute_v22_action_valid_mask(
                            cur_obs,
                            key_mode=args.key_mode,
                            num_heads=num_heads,
                            sboost_protect_nitro_ms=sboost_protect_nitro_ms,
                            sboost_dual_rlink_ms=sboost_dual_rlink_ms,
                        )
                        if mask_invalid_entropy
                        else None
                    )
                    if is_ar6_train:
                        act_t, logp_t, per_head_ent, _ = base_model.sample_actions_and_logp(
                            cur_obs,
                            deterministic=False,
                            use_bf16=use_bf16,
                            valid_mask=vm_base_t,
                            causal_rdown_gate=(args.key_mode == "direct"),
                        )
                        vm_t = (
                            compute_v22_action_valid_mask(
                                cur_obs,
                                key_mode=args.key_mode,
                                num_heads=num_heads,
                                sboost_protect_nitro_ms=sboost_protect_nitro_ms,
                                sboost_dual_rlink_ms=sboost_dual_rlink_ms,
                                actions=act_t,
                            )
                            if mask_invalid_entropy
                            else None
                        )
                    else:
                        with torch.amp.autocast(device_type=autocast_type, dtype=torch.bfloat16, enabled=use_bf16):
                            logits_t = _forward_actor_only(model, cur_obs, actor_fn=actor_only_fn)
                        logits_f = logits_t.float()
                        probs_t = torch.sigmoid(logits_f)
                        act_raw_t = torch.bernoulli(probs_t)
                        if vm_base_t is not None:
                            vm_t = compute_v22_action_valid_mask(
                                cur_obs,
                                key_mode=args.key_mode,
                                num_heads=num_heads,
                                sboost_protect_nitro_ms=sboost_protect_nitro_ms,
                                sboost_dual_rlink_ms=sboost_dual_rlink_ms,
                                actions=act_raw_t,
                            )
                            act_t = act_raw_t * vm_t
                        else:
                            vm_t = None
                            act_t = act_raw_t
                        logp_t, per_head_ent = bernoulli_log_prob_and_head_entropy(
                            logits_f, act_t, probs=probs_t, valid_mask=vm_t
                        )
                    ent_head_sum_gpu += per_head_ent.mean(dim=0)
                    vm_stats = compute_v22_action_valid_mask(cur_obs, key_mode=args.key_mode, num_heads=num_heads,
                        sboost_protect_nitro_ms=sboost_protect_nitro_ms, sboost_dual_rlink_ms=sboost_dual_rlink_ms, actions=act_t)
                    valid_head_sum_gpu += vm_stats.sum(dim=0)
                    if vm_t is not None:
                        masked_ent_head_sum_gpu += (per_head_ent * vm_t).sum(dim=0)
                    act_sum_gpu += act_t.mean(dim=0)

                    act_buf[t].copy_(act_t)
                    logp_buf[t].copy_(logp_t)
                    act_u8_buf.copy_(act_t)

                    step_out = train_adapter.step(act_u8_buf)
                    # Fast zero-dict path for native V22ToggleEnvAdapter 3-tuple (next_obs, final_obs, tail)
                    if (
                        isinstance(step_out, tuple)
                        and len(step_out) == 3
                        and isinstance(step_out[1], torch.Tensor)
                        and isinstance(step_out[2], torch.Tensor)
                        and step_out[1].shape == step_out[0].shape
                        and step_out[2].ndim == 2
                        and step_out[2].shape[-1] >= 6
                    ):
                        next_obs, final_obs, tail = step_out
                        if next_obs.device != device or next_obs.dtype != torch.float32:
                            next_obs = next_obs.to(device=device, dtype=torch.float32)
                        step_rew = tail[:, 0]
                        if step_rew.device != device or step_rew.dtype != torch.float32:
                            step_rew = step_rew.to(device=device, dtype=torch.float32)
                        done_code = tail[:, 1].round().to(device=device, dtype=torch.int8)
                        outcome_c = tail[:, 2].round().to(device=device, dtype=torch.int8)
                        prog_m = tail[:, 3]
                        if prog_m.device != device or prog_m.dtype != torch.float32:
                            prog_m = prog_m.to(device=device, dtype=torch.float32)
                        prog_frac = prog_m * inv_track_length_m
                        is_fail = (outcome_c == 2) | (outcome_c == 3)
                        info: dict[str, Any] = {}
                    else:
                        next_obs, raw_rew, done_code, final_obs, info = _unpack_step(
                            step_out,
                            prev_obs=cur_obs,
                        )
                        if next_obs.device != device or next_obs.dtype != torch.float32:
                            next_obs = next_obs.to(device=device, dtype=torch.float32)
                        if raw_rew.device != device or raw_rew.dtype != torch.float32:
                            raw_rew = raw_rew.to(device=device, dtype=torch.float32)
                        if done_code.device != device or done_code.dtype != torch.int8:
                            done_code = done_code.to(device=device, dtype=torch.int8)

                        prog_m, prog_dp, is_fin, is_fail, prog_frac = _extract_step_signals(
                            next_obs,
                            done_code,
                            info,
                            prev_progress_m=prev_prog_m,
                            track_length_m=track_length_m,
                        )
                        if bool(args.pure_time_reward) and not bool(info.get("from_v22_tail", False)):
                            step_rew = compute_pure_time_reward(
                                prog_dp,
                                done_code,
                                is_fin,
                                is_fail,
                                prog_reward_scale=float(args.prog_reward_scale),
                                time_penalty=float(args.time_penalty),
                                finish_bonus=float(args.finish_bonus),
                                fail_penalty=float(args.fail_penalty),
                            )
                        else:
                            step_rew = raw_rew

                    # Optional V22.8 PBRS potential shaping: r' = r + gamma * Phi(s_{t+1}) - Phi(s_t)
                    # Passes native route_dist (prev_prog_m / prog_m) directly so PBRS never suffers obs_total_len drift,
                    # and strictly enforces Phi(s_term)=0 on done==1 & final_obs via obs_total_len on done==2!
                    if pbrs_shaper is not None:
                        pbrs_delta = pbrs_shaper.compute_shaping_reward(
                            cur_obs,
                            next_obs,
                            final_obs,
                            done_code,
                            cur_progress_m=prev_prog_m,
                            next_progress_m=prog_m,
                        )
                        step_rew = step_rew + pbrs_delta

                    done_buf[t].copy_(done_code)
                    # Direct in-place copy avoids intermediate .to() tensor allocations while keeping 0 D2H syncs
                    final_obs_buf[t].copy_(final_obs)

                    # V22.4 / V22.8 WeakSpots zero-sync GPU accumulation (wall + rescue + fail + speed/time deficit!)
                    if has_train_step_telem:
                        st_train = train_adapter.get_step_telemetry()
                        wd_src = st_train["wall_drop_kmh"]
                        tr_wall_drop = (
                            wd_src if (wd_src.device == device and wd_src.dtype == torch.float32 and wd_src.shape == (num_envs,))
                            else wd_src.to(device=device, dtype=torch.float32).reshape(num_envs)
                        ).clamp(min=0.0)
                        rs_src = st_train["step_rescued"]
                        tr_step_resc = (
                            rs_src if (rs_src.device == device and rs_src.dtype == torch.float32 and rs_src.shape == (num_envs,))
                            else rs_src.to(device=device, dtype=torch.float32).reshape(num_envs)
                        ).clamp(min=0.0)
                        spd_src = st_train.get("speed_kmh")
                        tr_speed_kmh = (
                            (
                                spd_src if (spd_src.device == device and spd_src.dtype == torch.float32 and spd_src.shape == (num_envs,))
                                else spd_src.to(device=device, dtype=torch.float32).reshape(num_envs)
                            ).clamp(min=0.0)
                            if isinstance(spd_src, torch.Tensor)
                            else (cur_obs[:, 3].clamp(min=0.0) * 300.0)
                        )
                    else:
                        raw_wd_tr = info.get("wall_drop_kmh")
                        tr_wall_drop = (
                            raw_wd_tr.to(device=device, dtype=torch.float32).reshape(num_envs).clamp(min=0.0)
                            if isinstance(raw_wd_tr, torch.Tensor)
                            else zero_envs_f
                        )
                        raw_rs_tr = info.get("step_rescued")
                        tr_step_resc = (
                            raw_rs_tr.to(device=device, dtype=torch.float32).reshape(num_envs).clamp(min=0.0)
                            if isinstance(raw_rs_tr, torch.Tensor)
                            else zero_envs_f
                        )
                        raw_spd_tr = info.get("speed_kmh")
                        tr_speed_kmh = (
                            raw_spd_tr.to(device=device, dtype=torch.float32).reshape(num_envs).clamp(min=0.0)
                            if isinstance(raw_spd_tr, torch.Tensor)
                            else (cur_obs[:, 3].clamp(min=0.0) * 300.0)
                        )
                    # Rescue resets are terminal-quality violations, not just
                    # weak-spot bookkeeping. This optional step penalty is
                    # default-zero so existing training runs remain unchanged.
                    if float(args.rescue_penalty) > 0.0:
                        step_rew = step_rew - float(args.rescue_penalty) * tr_step_resc
                    rew_buf[t].copy_(step_rew)
                    ep_ret_acc.add_(step_rew)
                    ep_len_acc.add_(1.0)
                    finished_mask = done_code != 0
                    ep_ret_sum_gpu += torch.where(finished_mask, ep_ret_acc, zero_envs_f).sum()
                    ep_len_sum_gpu += torch.where(finished_mask, ep_len_acc, zero_envs_f).sum()
                    ep_cnt_gpu += finished_mask.float().sum()
                    ep_ret_acc.masked_fill_(finished_mask, 0.0)
                    ep_len_acc.masked_fill_(finished_mask, 0.0)
                    if clean_step_buf is not None:
                        clean_step_buf[t].copy_(
                            (tr_wall_drop <= heavy_wall_slam_kmh) & (tr_step_resc <= 0.0) & (~is_fail)
                        )
                    valid_b = torch.isfinite(prog_frac) & (prog_frac >= go_min_p)
                    cur_b = (
                        (((prog_frac - go_min_p) / go_span_p) * float(go_num_buckets))
                        .floor()
                        .to(dtype=torch.long)
                        .clamp(0, go_num_buckets - 1)
                    )
                    entered_b = valid_b & (cur_b != prev_bucket_gpu)
                    # Zero-crash WeakSpots speed/time deficit: stays sharp on slow hairpins even with 0 wall hits!
                    running_valid = valid_b & (done_code == 0)
                    if pbrs_shaper is not None:
                        ref_dt_step = pbrs_shaper.lookup_ref_time(prev_prog_m) - pbrs_shaper.lookup_ref_time(prog_m)
                        time_deficit_s = torch.where(
                            running_valid,
                            torch.clamp(dt_step_s - ref_dt_step, min=0.0),
                            zero_envs_f,
                        )
                    else:
                        valid_spd = torch.where(running_valid, tr_speed_kmh, zero_envs_f)
                        bucket_vref_kmh_gpu.scatter_reduce_(0, cur_b, valid_spd, reduce="amax", include_self=True)
                        v_ref_cur = bucket_vref_kmh_gpu.index_select(0, cur_b)
                        time_deficit_s = torch.where(
                            running_valid & (v_ref_cur > 1.0),
                            torch.clamp(v_ref_cur - tr_speed_kmh, min=0.0) * (dt_step_s / torch.clamp(v_ref_cur, min=120.0)),
                            zero_envs_f,
                        )
                    step_loss_s = (
                        tr_wall_drop / V22GoExploreBank.KMH_PER_SECOND_LOST
                        + tr_step_resc * V22GoExploreBank.RESCUE_SECONDS
                        + is_fail.float() * V22GoExploreBank.FAILURE_SECONDS
                        + time_deficit_s
                    )
                    rollout_bucket_visits_gpu.index_add_(0, cur_b, entered_b.float())
                    rollout_bucket_loss_gpu.index_add_(0, cur_b, torch.where(valid_b, step_loss_s, zero_envs_f))
                    torch.where(valid_b, cur_b, prev_bucket_gpu, out=prev_bucket_gpu)
                    prev_bucket_gpu.masked_fill_(finished_mask, -1)

                    torch.where(finished_mask, zero_envs_f, prog_m, out=prev_prog_m)

                    # V22.8 / V23 P1-3 Go-Explore on natural done/reset ONLY (100% zero-sync GPU masked restore!)
                    if go_explore_on_done_active:
                        n_inj, next_obs = go_explore_bank.maybe_apply_on_done(
                            train_adapter,
                            finished_mask,
                            go_explore_frac=go_explore_frac_f,
                            protect_prefix_envs=protect_prefix_envs,
                            weak_weighted=go_explore_weak_weight,
                            cur_obs=next_obs,
                            prev_prog_m=prev_prog_m,
                            prev_bucket_gpu=prev_bucket_gpu,
                            resets_acc_gpu=go_explore_resets_gpu,
                        )
                        go_explore_resets += n_inj

                    cur_obs = next_obs

                # Decoupled batched strict FP32 Critic evaluation for obs_buf (computed BEFORE update_obs_norm for exact parity!)
                eval_batch_values_fp32(
                    base_model,
                    obs_buf.reshape(batch_size, obs_dim),
                    chunk_size=32768,
                    critic_fn=critic_only_fn,
                    out=val_buf.reshape(batch_size),
                )

                # Bootstrap value at s_T (strict FP32 Critic)
                next_val = _forward_critic_only(base_model, cur_obs, critic_fn=critic_only_fn)

                # Hot-start/raceline distribution guard for the next PPO round.
                auto_warm_rounds_cfg = int(args.auto_critic_warmup_rounds)
                if auto_warm_rounds_cfg > 0 and not bool(args.freeze_obs_norm) and (bool(resumed_state) or bool(init_from_raw)):
                    drift, obs_sig, val_sig = detect_rollout_distribution_drift(
                        obs_buf.reshape(batch_size, obs_dim), val_buf.reshape(batch_size),
                        reference_mean=previous_obs_mean, reference_std=previous_obs_std,
                        reference_value_median=previous_value_median,
                    )
                    if drift and auto_warm_remaining <= 0 and auto_warm_cooldown_remaining <= 0 and auto_warm_triggers < 3:
                        auto_warm_remaining = auto_warm_rounds_cfg
                        auto_warm_cooldown_remaining = 10
                        auto_warm_triggers += 1
                        print(f"[STABILITY-GUARD] distribution drift obs={obs_sig:.2f}σ value={val_sig:.2f}σV; entering Critic-only warmup ({auto_warm_triggers}/3)", flush=True)
                    previous_obs_mean = obs_buf.reshape(batch_size, obs_dim).detach().float().mean(dim=0)
                    previous_obs_std = obs_buf.reshape(batch_size, obs_dim).detach().float().std(dim=0, unbiased=False).clamp_min(1e-6)
                    previous_value_median = float(val_buf.reshape(batch_size).detach().float().median().item())

            stage_timers["rollout"].stop()
            rollout_s = time.perf_counter() - t_rollout0
            global_step += batch_size

            # Single end-of-rollout host readback for per-head stats + episode stats + WeakSpots buckets
            if round_idx == start_round + 1 and bool(args.assert_rollout_parity):
                with torch.no_grad():
                    n_check = min(64, batch_size)
                    parity_obs = obs_buf.reshape(batch_size, obs_dim)[:n_check]
                    parity_act = act_buf.reshape(batch_size, num_heads)[:n_check]
                    parity_vm = None
                    if mask_invalid_entropy:
                        parity_vm = compute_v22_action_valid_mask(
                            parity_obs, key_mode=args.key_mode, num_heads=num_heads,
                            sboost_protect_nitro_ms=sboost_protect_nitro_ms,
                            sboost_dual_rlink_ms=sboost_dual_rlink_ms, actions=parity_act,
                        )
                    parity_logp = base_model.evaluate_actions(parity_obs, parity_act, use_bf16=use_bf16, valid_mask=parity_vm)[0]
                    parity_val = _forward_critic_only(base_model, parity_obs, critic_fn=critic_only_fn)
                    assert_rollout_policy_parity(logp_buf.reshape(batch_size)[:n_check], parity_logp,
                                                 val_buf.reshape(batch_size)[:n_check], parity_val)
            rollout_telemetry = torch.cat(
                [
                    act_sum_gpu / float(rollout_steps) * 100.0,
                    ent_head_sum_gpu / float(rollout_steps),
                    torch.stack([ep_ret_sum_gpu, ep_len_sum_gpu, ep_cnt_gpu, go_explore_resets_gpu]),
                    rollout_bucket_visits_gpu,
                    rollout_bucket_loss_gpu,
                    valid_head_sum_gpu,
                    masked_ent_head_sum_gpu,
                ]
            ).detach().cpu().tolist()
            act_pcts = rollout_telemetry[0:num_heads]
            raw_ent_heads = rollout_telemetry[num_heads : 2 * num_heads]
            off_ep = 2 * num_heads
            r_ep_ret_sum, r_ep_len_sum, r_ep_cnt, r_go_resets_on_done = (
                rollout_telemetry[off_ep],
                rollout_telemetry[off_ep + 1],
                rollout_telemetry[off_ep + 2],
                rollout_telemetry[off_ep + 3],
            )
            go_explore_resets += int(round(r_go_resets_on_done))
            off_b = off_ep + 4
            b_visits_list = rollout_telemetry[off_b : off_b + go_num_buckets]
            b_loss_list = rollout_telemetry[off_b + go_num_buckets : off_b + 2 * go_num_buckets]
            off_v = off_b + 2 * go_num_buckets
            valid_head_counts = rollout_telemetry[off_v : off_v + num_heads]
            masked_ent_head_sums = rollout_telemetry[off_v + num_heads : off_v + 2 * num_heads]
            if mask_invalid_entropy:
                ent_heads = [
                    (masked_ent_head_sums[k] / valid_head_counts[k]) if valid_head_counts[k] > 0.0 else 0.0
                    for k in range(num_heads)
                ]
            else:
                ent_heads = raw_ent_heads
            go_explore_bank.record_rollout_weakness(b_visits_list, b_loss_list)
            if r_ep_cnt > 0.0:
                recent_ep_ret_sum = r_ep_ret_sum
                recent_ep_len_sum = r_ep_len_sum
                recent_ep_cnt = int(round(r_ep_cnt))

            # ---------------------------------------------------------------
            # Stage 2: Sparse `done == 2` `final_obs` Critic Eval + Exact GAE
            # ---------------------------------------------------------------
            t_gae0 = time.perf_counter()
            stage_timers["gae"].start()
            trunc_values, _n_trunc = eval_sparse_final_values_fp32(
                model,
                final_obs_buf,
                done_buf,
                chunk_size=min(16384, max(256, minibatch_size)),
            )
            adv_buf, ret_buf = compute_gae_with_truncation(
                rew_buf,
                val_buf,
                done_buf,
                next_val,
                trunc_values=trunc_values,
                gamma=float(args.gamma),
                gae_lambda=float(args.gae_lambda),
            )
            explained_var = compute_explained_variance(val_buf, ret_buf)
            if sil_harvest_rollout and clean_step_buf is not None and float(args.sil_coef) > 0.0:
                harvest_rollout_sil_segments(
                    obs_buf,
                    act_buf,
                    ret_buf,
                    adv_buf,
                    done_buf,
                    clean_step_buf,
                    sil_buffer,
                    logp_buf=logp_buf,
                    min_adv=sil_harvest_min_adv,
                    max_segments=sil_harvest_max_per_round,
                    est_total_lap_s=(
                        [float(pbrs_shaper.lookup_ref_time(
                            obs_buf[-1, env_i, 42].float().reshape(1) * pbrs_shaper.obs_total_len
                        ).item()) for env_i in range(num_envs)] if pbrs_shaper is not None else None
                    ),
                    pb_time_s=(float(pbrs_shaper.best_time_s) if pbrs_shaper is not None and math.isfinite(float(pbrs_shaper.best_time_s)) else None),
                    elapsed_step_s=dt_step_s,
                    pbrs_shaper=pbrs_shaper,
                    strict_time_proof=True,
                )
            stage_timers["gae"].stop()
            gae_s = time.perf_counter() - t_gae0

            # ---------------------------------------------------------------
            # Stage 3: PPO Minibatch Updates (Actor BF16 + Strict FP32 Critic)
            # ---------------------------------------------------------------
            t_ppo0 = time.perf_counter()
            stage_timers["ppo"].start()
            model.train()
            if is_critic_warmup:
                for pname, p in base_model.named_parameters():
                    p.requires_grad_(pname.startswith("critic_"))
            else:
                for p in base_model.parameters():
                    p.requires_grad_(True)
            trainable_params = [p for p in base_model.parameters() if p.requires_grad]

            b_obs = obs_buf.reshape(batch_size, obs_dim)
            b_act = act_buf.reshape(batch_size, num_heads)
            b_logp = logp_buf.reshape(batch_size)
            b_val = val_buf.reshape(batch_size)
            if adv_norm_scope == "rollout":
                b_adv = normalize_advantages(adv_buf.reshape(batch_size), std_floor=adv_std_floor)
                norm_adv_in_mb = False
            else:
                b_adv = adv_buf.reshape(batch_size)
                norm_adv_in_mb = True
            b_ret = ret_buf.reshape(batch_size)
            ent_coef_vec_t = (
                torch.tensor(ent_coef_vec, dtype=torch.float32, device=device)
                if per_head_entropy
                else None
            )

            # GPU-resident accumulators (zero per-minibatch host syncs!)
            pg_loss_acc = torch.zeros((), dtype=torch.float32, device=device)
            vf_loss_acc = torch.zeros((), dtype=torch.float32, device=device)
            ent_acc = torch.zeros((), dtype=torch.float32, device=device)
            kl_acc = torch.zeros((), dtype=torch.float32, device=device)
            clip_acc = torch.zeros((), dtype=torch.float32, device=device)
            mb_count = 0
            early_stop_kl = False

            ppo_actor_grad_norm = torch.zeros((), device=device)
            effective_teacher_kl_coef = (
                compute_teacher_kl_coef(
                    teacher_kl_coef,
                    rel_round=(round_idx - start_round if teacher_safe_round > 0 else 1) if args.teacher_eval_gated else round_idx - start_round,
                    critic_warmup_rounds=critic_warmup_rounds,
                    anneal_rounds=teacher_kl_anneal_rounds,
                    progress=(min(1.0, float(teacher_safe_round) / max(1, teacher_kl_anneal_rounds - 1)) if args.teacher_eval_gated else None),
                    smooth=bool(args.teacher_eval_gated),
                )
                if has_teacher_static
                else 0.0
            )
            use_teacher_this_round = (
                (not is_critic_warmup)
                and (teacher_model is not None)
                and (effective_teacher_kl_coef > 0.0)
            )
            eff_tkl_gpu.fill_(effective_teacher_kl_coef)
            if (
                has_teacher_static
                and teacher_kl_anneal_rounds > 0
                and (not is_critic_warmup)
                and (not use_teacher_this_round)
                and (not announced_teacher_anneal_done)
            ):
                announced_teacher_anneal_done = True
                print(
                    f"[V22-TEACHER] r={round_idx:04d} teacher KL annealed to 0.0 -> "
                    f"switched to compiled ppo_loss_fn_no_teacher (teacher forward disabled)",
                    flush=True,
                )

            if is_critic_warmup and critic_warmup_loss_fn is not None:
                active_ppo_loss_fn = critic_warmup_loss_fn
            elif use_teacher_this_round:
                active_ppo_loss_fn = ppo_loss_fn
            else:
                active_ppo_loss_fn = ppo_loss_fn_no_teacher
            for _epoch in range(int(args.ppo_epochs)):
                # Permute once per epoch into preallocated contiguous buffers -> zero-overhead minibatch slices!
                perm = torch.randperm(batch_size, device=device)
                torch.index_select(b_obs, 0, perm, out=shuf_obs)
                torch.index_select(b_act, 0, perm, out=shuf_act)
                torch.index_select(b_logp, 0, perm, out=shuf_logp)
                torch.index_select(b_val, 0, perm, out=shuf_val)
                torch.index_select(b_adv, 0, perm, out=shuf_adv)
                torch.index_select(b_ret, 0, perm, out=shuf_ret)

                epoch_kl_acc = torch.zeros((), dtype=torch.float32, device=device)
                epoch_mbs = 0
                for start in range(0, batch_size, minibatch_size):
                    end = min(batch_size, start + minibatch_size)
                    mb_obs_s = shuf_obs[start:end]
                    mb_act_s = shuf_act[start:end]
                    mb_teacher_logits: torch.Tensor | None = None
                    if use_teacher_this_round:
                        t_obs_dim = int(getattr(teacher_model, "obs_dim", V22_OBS_DIM))
                        t_num_heads = int(getattr(teacher_model, "num_heads", V22_NUM_HEADS))
                        t_obs_in = mb_obs_s[:, :t_obs_dim] if mb_obs_s.shape[-1] > t_obs_dim else mb_obs_s
                        with torch.no_grad():
                            if getattr(teacher_model, "head_mode", "independent") == "ar6":
                                t_act_in = mb_act_s[:, :t_num_heads] if mb_act_s.shape[-1] > t_num_heads else mb_act_s
                                mb_teacher_logits = teacher_model.forward_actor_only(t_obs_in, actions=t_act_in, use_bf16=use_bf16)
                            else:
                                mb_teacher_logits = teacher_model.forward_actor_only(t_obs_in, use_bf16=use_bf16)
                    loss, pg_loss_d, vf_loss_d, ent_mean_d, approx_kl_d, clipfrac_d = active_ppo_loss_fn(
                        base_model,
                        mb_obs_s,
                        mb_act_s,
                        shuf_logp[start:end],
                        shuf_val[start:end],
                        shuf_adv[start:end],
                        shuf_ret[start:end],
                        ent_coef,
                        ent_coef_vec_t,
                        mb_teacher_logits,
                        eff_tkl_gpu,
                    )

                    optimizer.zero_grad(set_to_none=True)
                    loss.backward()
                    if trainable_params:
                        nn.utils.clip_grad_norm_(trainable_params, float(args.max_grad_norm))
                    actor_ps = [p for n, p in base_model.named_parameters() if not n.startswith("critic_") and p.grad is not None]
                    if actor_ps:
                        ppo_actor_grad_norm = torch.maximum(ppo_actor_grad_norm, torch.linalg.vector_norm(torch.stack([p.grad.detach().norm() for p in actor_ps])))
                    optimizer.step()

                    with torch.no_grad():
                        pg_loss_acc += pg_loss_d
                        vf_loss_acc += vf_loss_d
                        ent_acc += ent_mean_d
                        kl_acc += approx_kl_d
                        clip_acc += clipfrac_d
                        epoch_kl_acc += approx_kl_d
                        mb_count += 1
                        epoch_mbs += 1

                if (not is_critic_warmup) and float(args.target_kl) > 0.0 and epoch_mbs > 0:
                    if float((epoch_kl_acc / float(epoch_mbs)).item()) > float(args.target_kl):
                        early_stop_kl = True
                        break

            stage_timers["ppo"].stop()
            ppo_s = time.perf_counter() - t_ppo0

            denom_mb = float(max(1, mb_count))
            stats_vec = (
                torch.stack([pg_loss_acc, vf_loss_acc, ent_acc, kl_acc, clip_acc]) / denom_mb
            ).detach().cpu().tolist()
            pg_loss_val, vf_loss_val, entropy_val, approx_kl_val, clipfrac_val = stats_vec

            # Adaptive entropy controller update (per-head or legacy scalar)
            if not is_critic_warmup:
                if per_head_entropy:
                    cur_head_targets = compute_head_target_entropies(
                        head_target_ent_start,
                        head_target_ent_end,
                        progress_frac_train,
                    )
                    old_ent_coef_vec = list(ent_coef_vec)
                    ent_coef_vec = update_per_head_entropy_coefs(
                        ent_coef_vec,
                        ent_heads,
                        target_entropies=cur_head_targets,
                        valid_counts=valid_head_counts if mask_invalid_entropy else None,
                        ent_min_coef=head_ent_coef_min,
                        ent_max_coef=head_ent_coef_max,
                        ent_lr=float(args.ent_lr),
                    )
                    ent_coef_vec = freeze_sparse_entropy_heads(old_ent_coef_vec, ent_coef_vec, valid_head_counts, total_frames=batch_size)
                    ent_coef = float(sum(ent_coef_vec) / float(len(ent_coef_vec)))
                else:
                    ent_coef = update_adaptive_entropy_coef(
                        ent_coef,
                        entropy_val,
                        target_entropy=float(args.target_entropy),
                        ent_min_coef=float(args.ent_min_coef),
                        ent_max_coef=float(args.ent_max_coef),
                        ent_lr=float(args.ent_lr),
                    )
                    ent_coef_vec = [float(ent_coef)] * num_heads

            # ---------------------------------------------------------------
            # Stage 4: Optional Self-Imitation Learning (SIL / AWR — own trajectories only)
            # ---------------------------------------------------------------
            t_sil0 = time.perf_counter()
            stage_timers["sil"].start()
            if float(args.sil_coef) > 0.0 and sil_buffer.num_transitions > 0 and not sil_fused:
                if sil_pre_snapshot is None and previous_eval_s is not None:
                    sil_pre_snapshot = {k: v.detach().clone() for k, v in base_model.state_dict().items()}
                sil_stats = run_sil_updates(
                    model,
                    optimizer,
                    sil_buffer,
                    sil_coef=float(args.sil_coef),
                    sil_epochs=int(args.sil_epochs),
                    batch_size=_clamp_safe_minibatch_size(int(args.sil_batch_size), str(args.arch)),
                    sil_adv_clip=float(getattr(args, "sil_adv_clip", 5.0)),
                    sil_mode=sil_mode,
                    sil_awr_beta=sil_awr_beta,
                    sil_awr_max_weight=sil_awr_max_weight,
                    vf_coef=float(args.vf_coef),
                    max_grad_norm=float(args.max_grad_norm),
                    use_bf16=use_bf16,
                    critic_only=is_critic_warmup,
                    mask_invalid_entropy=mask_invalid_entropy,
                    key_mode=args.key_mode,
                    sboost_protect_nitro_ms=sboost_protect_nitro_ms,
                    sboost_dual_rlink_ms=sboost_dual_rlink_ms,
                    device=device,
                    policy_version=round_idx,
                    max_policy_age=args.sil_max_policy_age,
                    max_policy_kl=args.sil_max_kl,
                    ppo_actor_grad_norm=ppo_actor_grad_norm,
                )
            else:
                sil_stats = {"sil_loss": 0.0, "sil_pos_frac": 0.0, "sil_mean_adv": 0.0, "sil_updates": 0.0}
            if is_critic_warmup:
                for p in base_model.parameters():
                    p.requires_grad_(True)
            stage_timers["sil"].stop()
            sil_s = time.perf_counter() - t_sil0
            # All PPO/SIL consumers have finished using the rollout normalizer version.
            if bool(args.norm_obs) and not is_critic_warmup and not bool(args.freeze_obs_norm):
                base_model.update_obs_norm(obs_buf.reshape(batch_size, obs_dim))
            if auto_warm_remaining > 0:
                auto_warm_remaining -= 1
            elif auto_warm_cooldown_remaining > 0:
                auto_warm_cooldown_remaining -= 1


            # ---------------------------------------------------------------
            # Stage 5: Periodic Batched Evaluation + 3-Way PB + 8ms JSON Export
            # ---------------------------------------------------------------
            t_eval0 = time.perf_counter()
            is_final_round = (
                global_step >= total_steps_target
                or (max_rounds > 0 and (round_idx - start_round) >= max_rounds)
                or stop_requested["flag"]
            )
            do_eval = (
                round_idx == start_round + 1
                or is_final_round
                or (int(args.eval_every) > 0 and (round_idx % int(args.eval_every) == 0))
            )

            det_dist_val: float | None = None
            det_s_val: float | None = None
            sampled_s_val: float | None = None
            clean_s_val: float | None = None
            eval_wall_kmh_val: float | None = None
            eval_boost_pct_val: float | None = None
            eval_any_boost_pct_val: float | None = None
            eval_dual_pct_val: float | None = None
            eval_mini_pct_val: float | None = None
            eval_one_drift_mini_pct_val: float | None = None
            eval_hi_spd_315_pct_val: float | None = None
            eval_top_kmh_val: float | None = None
            eval_avg_kmh_val: float | None = None
            eval_path_ratio_val: float | None = None
            airborne_val = _get_adapter_airborne_starts(train_adapter)
            new_best_clean = False
            new_best_dist = False

            if do_eval:
                rep = evaluate_v22_actor(
                    model,
                    eval_adapter,
                    eval_envs=int(args.eval_envs),
                    max_steps=eff_eval_max_steps,
                    device=device,
                    use_bf16=use_bf16,
                    pure_time_reward=bool(args.pure_time_reward),
                    prog_reward_scale=float(args.prog_reward_scale),
                    time_penalty=float(args.time_penalty),
                    finish_bonus=float(args.finish_bonus),
                    fail_penalty=float(args.fail_penalty),
                    track_length_m=track_length_m,
                    go_explore_bank=go_explore_bank,
                    capture_go_explore=bool(args.snapshot_actions),
                    record_sil=float(args.sil_coef) > 0.0,
                    allow_wall_hits=allow_wall_hits,
                    sil_max_heavy_slams=sil_max_heavy_slams,
                    sil_max_pb_margin_s=sil_max_pb_margin_s,
                    pbrs_shaper=pbrs_shaper,
                    eval_slot_temps=eval_slot_temps,
                    mask_invalid_actions=mask_invalid_entropy,
                    key_mode=args.key_mode,
                    sboost_protect_nitro_ms=sboost_protect_nitro_ms,
                    sboost_dual_rlink_ms=sboost_dual_rlink_ms,
                    has_zero_slam_clean_pb=bool(has_zero_slam_clean_pb or go_explore_bank.all_buckets_zero_heavy_slam()),
                    heavy_wall_slam_kmh=heavy_wall_slam_kmh,
                    pb_max_wall_drop_kmh=pb_max_wall_drop_kmh,
                    actor_only_fn=actor_only_fn,
                )
                last_eval_report = rep
                det_dist_val = rep.det_dist_m
                det_s_val = rep.det_s
                sampled_s_val = rep.sampled_s
                clean_s_val = rep.clean_s
                eval_wall_kmh_val = rep.eval_wall_kmh
                eval_boost_pct_val = rep.eval_boost_pct
                eval_any_boost_pct_val = rep.eval_any_boost_pct
                eval_dual_pct_val = rep.eval_dual_pct
                eval_mini_pct_val = rep.eval_mini_pct
                eval_one_drift_mini_pct_val = rep.eval_one_drift_mini_pct
                eval_hi_spd_315_pct_val = rep.eval_hi_spd_315_pct
                eval_top_kmh_val = rep.eval_top_kmh
                eval_avg_kmh_val = rep.eval_avg_kmh
                eval_path_ratio_val = rep.eval_path_ratio
                airborne_val = max(airborne_val, rep.airborne_starts)
                weak_top_str = go_explore_bank.weak_summary(top=3) or "none"
                telem_slot_idx = rep.best_clean_slot if rep.best_clean_slot is not None else 0
                print(
                    f"[V22-TELEM] r={round_idx:04d} steps={global_step:,} slot={telem_slot_idx} "
                    f"wall_kmh={rep.eval_wall_kmh:.1f} boost={rep.eval_boost_pct:.1f}% "
                    f"any_boost={rep.eval_any_boost_pct:.1f}% "
                    f"dual={rep.eval_dual_pct:.1f}% mini={rep.eval_mini_pct:.1f}% "
                    f"ps2_frac={rep.eval_mini_pct:.1f}% one_drift_ps2_frac={rep.eval_one_drift_mini_pct:.1f}% "
                    f"hi_spd_315_frac={rep.eval_hi_spd_315_pct:.1f}% "
                    f"top={rep.eval_top_kmh:.1f} avg={rep.eval_avg_kmh:.1f} "
                    f"path_ratio={rep.eval_path_ratio:.3f} weak_top={weak_top_str}",
                    flush=True,
                )

                if rep.det_dist_m > peak_dist_m:
                    peak_dist_m = rep.det_dist_m
                    new_best_dist = True
                if rep.det_s is not None and (best_det_s is None or rep.det_s < best_det_s):
                    best_det_s = rep.det_s
                if rep.sampled_s is not None and (best_sampled_s is None or rep.sampled_s < best_sampled_s):
                    best_sampled_s = rep.sampled_s
                if rep.clean_s is not None and (best_clean_s is None or rep.clean_s < best_clean_s):
                    best_clean_s = rep.clean_s
                    best_clean_wall_hits = rep.best_clean_wall_hits
                    best_clean_heavy_slams = rep.best_clean_heavy_slams
                    new_best_clean = True
                if rep.best_clean_slot is not None and rep.best_clean_heavy_slams == 0:
                    has_zero_slam_clean_pb = True
                if (
                    (
                        rep.clean_s is not None
                        and rep.best_clean_heavy_slams is not None
                        and int(rep.best_clean_heavy_slams) == 0
                    )
                    or bool(rep.has_zero_slam_clean_finish)
                    or go_explore_bank.all_buckets_zero_heavy_slam()
                ):
                    has_zero_slam_clean_pb = True

                eval_round_version += 1
                if rep.best_zero_wall_s is not None and rep.best_zero_wall_slot is not None:
                    zero_wall_s = rep.best_zero_wall_s
                    zero_wall_slot = rep.best_zero_wall_slot
                    if best_zero_wall_s is None or zero_wall_s < best_zero_wall_s:
                        best_zero_wall_s = zero_wall_s
                        save_v22_checkpoint(out_dir / "best_zero_wall.pt", model=model, optimizer=optimizer, args=args, state=_cur_state_dict())
                        zero_wall_path = skel_dir / (
                            f"v22_{args.arch}_{args.track}_k{args.kart}_{zero_wall_s:.3f}s_"
                            f"r{round_idx}_zero_wall_8ms_fingering.json"
                        )
                        _export_eval_slot_json(
                            eval_adapter,
                            zero_wall_path,
                            zero_wall_slot,
                            rep.best_zero_wall_actions if rep.best_zero_wall_slot == zero_wall_slot else None,
                            rep.best_zero_wall_race_ms if rep.best_zero_wall_slot == zero_wall_slot else None,
                            zero_wall_s,
                            "zero_wall",
                            0.0,
                            0,
                            0,
                            round_idx,
                            global_step,
                            args,
                            skel_dir,
                            exported_jsons,
                            allow_wall_hits,
                            action_repeat,
                            rdown_sustained_2x8ms,
                        )
                if previous_eval_s is None or (rep.clean_s is not None and rep.clean_s <= previous_eval_s):
                    teacher_safe_round += 1
                if sil_pre_snapshot is not None and previous_eval_s is not None and (rep.clean_s is None or rep.clean_s > previous_eval_s * 1.01):
                    sil_fused = True
                    print("[SIL-GUARD] fixed-start eval degraded >1%; SIL circuit opened", flush=True)
                    if args.sil_rollback:
                        base_model.load_state_dict(sil_pre_snapshot)
                        optimizer.state.clear()
                if rep.clean_s is not None:
                    previous_eval_s = rep.clean_s
                sil_pre_snapshot = None

                # V23 G2 monotonic PBRS hot-promotion on clean PB + O(1) SIL buffer refresh
                if (
                    pbrs_shaper is not None
                    and rep.clean_s is not None
                    and rep.best_clean_prog_m_seq is not None
                    and rep.best_clean_elapsed_s_seq is not None
                ):
                    pb_resc = (
                        int(rep.slot_rescues[rep.best_clean_slot])
                        if (rep.best_clean_slot is not None and rep.best_clean_slot < len(rep.slot_rescues))
                        else 0
                    )
                    if pbrs_shaper.update_profile_monotonic(
                        rep.best_clean_prog_m_seq,
                        rep.best_clean_elapsed_s_seq,
                        total_time_s=rep.clean_s,
                        heavy_slams=int(rep.best_clean_heavy_slams or 0),
                        rescues=pb_resc,
                        airborne_starts=int(rep.airborne_starts),
                        source_path=f"eval_r{round_idx}",
                    ):
                        n_refreshed = sil_buffer.recompute_pbrs_returns(pbrs_shaper)
                        print(
                            f"[V22-PBRS] hot-promoted ref_time_lut to {rep.clean_s:.3f}s "
                            f"(promotions={pbrs_shaper.num_promotions}, sil_refreshed={n_refreshed})",
                            flush=True,
                        )

                # Feed own elite eval trajectories into SIL buffer (STRICT Scheme A, PBRS-aligned without double counting)
                if float(args.sil_coef) > 0.0:
                    for cand_obs, cand_act, cand_rew, cand_score, cand_dist, cand_cln in rep.sil_candidates:
                        if (
                            cand_cln
                            and pbrs_shaper is not None
                            and sil_max_pb_margin_s > 0.0
                            and math.isfinite(float(pbrs_shaper.best_time_s))
                            and (10_000.0 - float(cand_score)) > (float(pbrs_shaper.best_time_s) + sil_max_pb_margin_s)
                        ):
                            continue
                        sil_buffer.add_episode(
                            cand_obs,
                            cand_act,
                            cand_rew,
                            score=cand_score,
                            dist_m=cand_dist,
                            clean_finish=cand_cln,
                            pbrs_shaper=pbrs_shaper,
                            rewards_include_pbrs=bool(rep.pbrs_applied),
                        )

                # Export canonical strict=True 8ms fingering JSON on new clean PB
                if new_best_clean and rep.clean_s is not None:
                    fname = f"v22_{args.arch}_{args.track}_k{args.kart}_{rep.clean_s:.3f}s_r{round_idx}_8ms_fingering.json"
                    out_json = skel_dir / fname
                    pb_wall_hits = int(rep.best_clean_wall_hits or 0)
                    pb_heavy_slams = int(rep.best_clean_heavy_slams or 0)
                    exported_ok = (
                        rep.best_clean_slot is not None
                        and _export_eval_slot_json(
                            eval_adapter,
                            out_json,
                            rep.best_clean_slot,
                            rep.best_clean_actions,
                            rep.best_clean_race_ms,
                            rep.clean_s,
                            "clean",
                            rep.best_clean_max_wall_drop_kmh,
                            pb_wall_hits,
                            pb_heavy_slams,
                            round_idx,
                            global_step,
                            args,
                            skel_dir,
                            exported_jsons,
                            allow_wall_hits,
                            action_repeat,
                            rdown_sustained_2x8ms,
                        )
                    )
                    # P1-4: Dense 1-step-resolution Go-Explore bucket replay of newly exported clean PB JSON
                    if exported_ok and bool(args.snapshot_actions) and pb_heavy_slams == 0:
                        try:
                            replay_json_on_adapter(
                                eval_adapter,
                                out_json,
                                action_repeat=action_repeat,
                                key_mode=args.key_mode,
                                track_length_m=track_length_m,
                                go_explore_bank=go_explore_bank,
                                capture_go_explore=True,
                                go_explore_source_tag="eval_pb_dense",
                                device=device,
                            )
                        except Exception:
                            pass
                    print(
                        f"[V22-PB] r={round_idx:04d} steps={global_step:,} clean_s={rep.clean_s:.3f}s "
                        f"slot={rep.best_clean_slot} wall={pb_wall_hits} heavy_slams={pb_heavy_slams} "
                        f"rescues=0 air={int(rep.airborne_starts)} "
                        f"allow_wall_hits={allow_wall_hits}"
                        + (f" -> {out_json.name}" if exported_ok else ""),
                        flush=True,
                    )
            eval_s = time.perf_counter() - t_eval0

            # ---------------------------------------------------------------
            # Stage 6: Checkpointing + Telemetry Logging
            # ---------------------------------------------------------------
            rollout_s, gae_s, ppo_s, sil_s = (stage_timers[k].seconds() for k in ("rollout", "gae", "ppo", "sil"))
            t_ckpt0 = time.perf_counter()
            if new_best_clean:
                save_v22_checkpoint(out_dir / "best_clean.pt", model=model, optimizer=optimizer, args=args, state=_cur_state_dict())
            if new_best_clean or (best_clean_s is None and new_best_dist):
                save_v22_checkpoint(
                    best_ckpt_path,
                    model=model,
                    optimizer=optimizer,
                    args=args,
                    state=_cur_state_dict(),
                )
            # Permanent high-entropy ancestor milestone snapshots (never overwritten once saved)
            for m_step in milestone_steps:
                if global_step >= m_step and m_step not in saved_milestones:
                    m_path = out_dir / format_milestone_ckpt_name(m_step)
                    saved_milestones.add(m_step)
                    if not m_path.exists():
                        m_state = _cur_state_dict()
                        m_state["milestone_step"] = int(m_step)
                        save_v22_checkpoint(
                            m_path,
                            model=model,
                            optimizer=optimizer,
                            args=args,
                            state=m_state,
                        )
                        milestone_ckpts.append(str(m_path))
                        print(
                            f"[V22-PPO] saved permanent milestone snapshot: {m_path.name} "
                            f"(global_step={global_step:,} >= {m_step:,})",
                            flush=True,
                        )
            if (
                is_final_round
                or (int(args.save_last_every_rounds) > 0 and (round_idx % int(args.save_last_every_rounds) == 0))
            ):
                save_v22_checkpoint(
                    last_ckpt_path,
                    model=model,
                    optimizer=optimizer,
                    args=args,
                    state=_cur_state_dict(),
                )
            ckpt_s = time.perf_counter() - t_ckpt0

            wall_s = time.perf_counter() - train_t0
            round_wall_s = max(1e-6, time.perf_counter() - round_t0)
            round_sps = batch_size / round_wall_s
            effective_sps = (global_step - start_round * batch_size) / max(1e-6, wall_s)
            ep_ret_mean = (recent_ep_ret_sum / recent_ep_cnt) if recent_ep_cnt > 0 else 0.0
            ep_len_mean = (recent_ep_len_sum / recent_ep_cnt) if recent_ep_cnt > 0 else 0.0

            row = {
                "round": round_idx,
                "steps": global_step,
                "wall_s": round(wall_s, 3),
                "effective_sps": round(effective_sps, 1),
                "round_sps": round(round_sps, 1),
                "arch": args.arch,
                "key_mode": args.key_mode,
                "env_backend": args.env_backend,
                "det_dist_m": round(det_dist_val, 3) if det_dist_val is not None else None,
                "peak_dist_m": round(peak_dist_m, 3),
                "best_det_s": round(best_det_s, 3) if best_det_s is not None else None,
                "best_sampled_s": round(best_sampled_s, 3) if best_sampled_s is not None else None,
                "best_clean_s": round(best_clean_s, 3) if best_clean_s is not None else None,
                "det_s": round(det_s_val, 3) if det_s_val is not None else None,
                "sampled_s": round(sampled_s_val, 3) if sampled_s_val is not None else None,
                "clean_s": round(clean_s_val, 3) if clean_s_val is not None else None,
                "airborne_starts": int(airborne_val),
                "ep_ret_mean": round(ep_ret_mean, 4),
                "ep_len_mean": round(ep_len_mean, 2),
                "policy_loss": round(pg_loss_val, 6),
                "value_loss": round(vf_loss_val, 6),
                "entropy": round(entropy_val, 5),
                "ent_coef": round(ent_coef, 6),
                "approx_kl": round(approx_kl_val, 6),
                "clipfrac": round(clipfrac_val, 5),
                "explained_variance": round(explained_var, 5),
                "sil_loss": round(sil_stats["sil_loss"], 6),
                "sil_pos_frac": round(sil_stats["sil_pos_frac"], 5),
                "go_explore_buckets": go_explore_bank.num_populated,
                "go_explore_resets": go_explore_resets,
                "lr": lr_now,
                "act_pct_left": round(act_pcts[0], 2),
                "act_pct_right": round(act_pcts[1], 2),
                "act_pct_drift": round(act_pcts[2], 2),
                "act_pct_nitro": round(act_pcts[3], 2),
                "act_pct_exceed": round(act_pcts[4], 2),
                "act_pct_sboost": round(act_pcts[5], 2),
                "ent_h0": round(ent_heads[0], 4),
                "ent_h1": round(ent_heads[1], 4),
                "ent_h2": round(ent_heads[2], 4),
                "ent_h3": round(ent_heads[3], 4),
                "ent_h4": round(ent_heads[4], 4),
                "ent_h5": round(ent_heads[5], 4),
                "rollout_s": round(rollout_s, 4),
                "gae_s": round(gae_s, 4),
                "ppo_s": round(ppo_s, 4),
                "sil_s": round(sil_s, 4),
                "eval_s": round(eval_s, 4),
                "ckpt_s": round(ckpt_s, 4),
                "eval_wall_kmh": round(eval_wall_kmh_val, 2) if eval_wall_kmh_val is not None else None,
                "eval_boost_pct": round(eval_boost_pct_val, 2) if eval_boost_pct_val is not None else None,
                "eval_any_boost_pct": round(eval_any_boost_pct_val, 2) if eval_any_boost_pct_val is not None else None,
                "eval_dual_pct": round(eval_dual_pct_val, 2) if eval_dual_pct_val is not None else None,
                "eval_mini_pct": round(eval_mini_pct_val, 2) if eval_mini_pct_val is not None else None,
                "ps2_frac": round(eval_mini_pct_val, 2) if eval_mini_pct_val is not None else None,
                "one_drift_ps2_frac": round(eval_one_drift_mini_pct_val, 2) if eval_one_drift_mini_pct_val is not None else None,
                "hi_spd_315_frac": round(eval_hi_spd_315_pct_val, 2) if eval_hi_spd_315_pct_val is not None else None,
                "eval_top_kmh": round(eval_top_kmh_val, 2) if eval_top_kmh_val is not None else None,
                "eval_avg_kmh": round(eval_avg_kmh_val, 2) if eval_avg_kmh_val is not None else None,
                "eval_path_ratio": round(eval_path_ratio_val, 4) if eval_path_ratio_val is not None else None,
                "best_zero_wall_s": round(best_zero_wall_s, 3) if best_zero_wall_s is not None else None,
            }
            if num_heads >= V22_NUM_HEADS_RDOWN:
                row["act_pct_rdown_l"] = round(act_pcts[6], 2)
                row["act_pct_rdown_r"] = round(act_pcts[7], 2)
                row["ent_h6"] = round(ent_heads[6], 4)
                row["ent_h7"] = round(ent_heads[7], 4)
            append_progress_csv(csv_path, row)
            last_summary = row

            wall_pb_str = str(best_clean_wall_hits) if best_clean_wall_hits is not None else "-"
            heavy_pb_str = str(best_clean_heavy_slams) if best_clean_heavy_slams is not None else "-"
            rdown_act_str = (
                f" RL:{act_pcts[6]:.0f} RR:{act_pcts[7]:.0f}"
                if num_heads >= V22_NUM_HEADS_RDOWN
                else ""
            )
            print(
                f"[V22-PPO] r={round_idx:04d} steps={global_step:,} sps={effective_sps:,.0f} | "
                f"det_m={det_dist_val if det_dist_val is not None else -1:.1f} peak_m={peak_dist_m:.1f} "
                f"pb(det/smp/cln)={best_det_s}/{best_sampled_s}/{best_clean_s} wall={wall_pb_str} heavy_slams={heavy_pb_str} air={airborne_val} | "
                f"pg={pg_loss_val:.4f} vf={vf_loss_val:.4f} ev={explained_var:.3f} "
                f"kl={approx_kl_val:.4f}{'*' if early_stop_kl else ''} clip={clipfrac_val:.3f} "
                f"ent={entropy_val:.3f}(c={ent_coef:.4f}) tkl={effective_teacher_kl_coef:.4f} | "
                f"act%=[L:{act_pcts[0]:.0f} R:{act_pcts[1]:.0f} D:{act_pcts[2]:.0f} "
                f"N:{act_pcts[3]:.0f} E:{act_pcts[4]:.0f} S:{act_pcts[5]:.0f}{rdown_act_str}]",
                flush=True,
            )
            print(
                f"[V22-PROF] r={round_idx:04d} rollout={rollout_s:.3f}s gae={gae_s:.3f}s "
                f"ppo={ppo_s:.3f}s sil={sil_s:.3f}s eval={eval_s:.3f}s ckpt={ckpt_s:.3f}s",
                flush=True,
            )

    finally:
        # Preemption-safe final flush of last.pt
        if round_idx > start_round:
            try:
                save_v22_checkpoint(
                    last_ckpt_path,
                    model=model,
                    optimizer=optimizer,
                    args=args,
                    state=_cur_state_dict(),
                )
            except Exception as exc:  # pragma: no cover
                print(f"[V22-PPO] warning: final checkpoint flush failed: {exc}", flush=True)
        try:
            signal.signal(signal.SIGINT, prev_sigint)
            if prev_sigterm is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_sigterm)
        except ValueError:
            pass

    return {
        "rounds_completed": round_idx - start_round,
        "final_round": round_idx,
        "global_step": global_step,
        "arch": args.arch,
        "params": param_counts,
        "peak_dist_m": peak_dist_m,
        "best_det_s": best_det_s,
        "best_sampled_s": best_sampled_s,
        "best_clean_s": best_clean_s,
        "best_clean_wall_hits": best_clean_wall_hits,
        "best_clean_heavy_slams": best_clean_heavy_slams,
        "has_zero_slam_clean_pb": bool(has_zero_slam_clean_pb),
        "ent_coef": ent_coef,
        "ent_coef_vec": [float(x) for x in ent_coef_vec],
        "effective_teacher_kl_coef": float(effective_teacher_kl_coef),
        "go_explore_buckets": go_explore_bank.num_populated,
        "sil_transitions": sil_buffer.num_transitions,
        "pbrs_active": pbrs_shaper is not None,
        "exit_ingested": exit_scanner.total_ingested if exit_scanner is not None else 0,
        "exported_jsons": exported_jsons,
        "track_length_m": track_length_m,
        "milestone_ckpts": milestone_ckpts,
        "saved_milestones": sorted(saved_milestones),
        "progress_csv": str(csv_path),
        "last_ckpt": str(last_ckpt_path),
        "best_ckpt": str(best_ckpt_path),
        "last_row": last_summary,
        "last_eval": last_eval_report,
    }


# ---------------------------------------------------------------------------
# CLI Argument Parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="V22.0 On-Policy GPU PPO Trainer (17-Token Macro-Transformer + SimBa + FP32 Critic)"
    )

    class _ApplyTarget8msProfile(argparse.Action):
        def __init__(self, option_strings, dest, nargs=0, **kwargs):
            super().__init__(option_strings, dest, nargs=0, **kwargs)

        def __call__(self, parser, namespace, values, option_string=None):
            setattr(namespace, self.dest, True)
            for name, value in {
                "action_repeat": 1,
                "obs_include_one_drift": True,
                "obs_include_raw_steer": True,
                "enable_rdown_head": True,
                "sboost_dual_rlink_ms": 700.0,
                "mask_invalid_entropy": True,
                "per_head_entropy": True,
                "gamma": 0.9998,
                "gae_lambda": 0.9945,
                "drag_boost_bonus": 0.0,
            }.items():
                setattr(namespace, name, value)

    p.add_argument(
        "--target-8ms-profile",
        action=_ApplyTarget8msProfile,
        default=False,
        help="Select the recommended 8ms action/observation/entropy profile; place later flags after it to override individual values.",
    )
    p.add_argument("--freeze-obs-norm", action=argparse.BooleanOptionalAction, default=False)
    p.add_argument("--assert-rollout-parity", action=argparse.BooleanOptionalAction, default=False,
                   help="Check first-rollout unchanged-parameter log-prob/value replay against 1e-5/1e-4 tolerances.")
    p.add_argument("--auto-critic-warmup-rounds", type=int, default=3)
    p.add_argument("--sil-max-policy-age", type=int, default=5)
    p.add_argument("--sil-max-kl", type=float, default=0.05)
    p.add_argument("--sil-rollback", action=argparse.BooleanOptionalAction, default=False)
    p.add_argument("--teacher-eval-gated", action=argparse.BooleanOptionalAction, default=False,
                   help="Advance smooth Teacher-KL annealing only after a non-degraded fixed-start evaluation.")
    p.add_argument("--aux-phys-coef", type=float, default=0.0)
    p.add_argument("--kart-profile-cond", action=argparse.BooleanOptionalAction, default=False)
    # Architecture & Environment
    p.add_argument("--arch", choices=("macro_transformer", "simba"), default="macro_transformer")
    p.add_argument("--model-preset", choices=("default", "lite"), default="default")
    p.add_argument("--head-mode", choices=("independent", "ar6"), default="independent")
    p.add_argument("--ar-hidden", type=int, default=64)
    p.add_argument("--track", type=str, default="village_R01")
    p.add_argument("--kart", type=int, default=1636)
    p.add_argument("--laps", type=int, default=2)
    p.add_argument("--seed", type=int, default=2201)
    p.add_argument("--key-mode", choices=("direct", "toggle"), default="direct")
    p.add_argument("--action-repeat", type=int, choices=(1, 2), default=2)
    p.add_argument(
        "--enable-rdown-head",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Expand actor from 6 heads to 8 heads [..., RDown_L, RDown_R] unlocking #313 repeat_down without breaking drift (hot-start compatible with 6-head checkpoints).",
    )
    p.add_argument(
        "--rdown-sustained-2x8ms",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="In ar=2 (16ms), emit #313 repeat_down (2) on BOTH sub-tick 0 and sub-tick 1 when RDown_L/R is active (full 125Hz steering torque).",
    )
    p.add_argument(
        "--obs-include-raw-steer",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Append active raw_steer_sign in {-1,0,+1} as dim 123 (end of T3) to eliminate L+R overlap non-Markovian blindness (hot-start compatible with 122-d checkpoints).",
    )
    p.add_argument(
        "--obs-include-one-drift",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Expose f_pack[2] one_drift (309km/h C_ESCAPE_FORCE) as dim 124 (end of T1, implies raw_steer at dim 123; zero-drift Net2Wider compatible with 122/123-d checkpoints).",
    )
    p.add_argument("--env-backend", choices=("triton", "cuda_native"), default="cuda_native")
    p.add_argument("--grounded-boost-guard", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument(
        "--sboost-protect-nitro-ms",
        type=float,
        default=250.0,
        help="Hardware & entropy-mask guard blocking SBoost_tap while burning Nitro/Dual-Boost (ps in {3,4,10}) with > threshold ms remaining (<= threshold allows legal CW/WC tail cut).",
    )
    p.add_argument(
        "--sboost-dual-rlink-ms",
        type=float,
        default=0.0,
        help="Inventory-gated ps==10 dual-boost R-Link SBoost_tap window in ms (0=legacy sboost_protect_nitro_ms; >0 e.g. 750 allows <=750ms CW/WC R-Link when nitro>=1 or gauge>=0.95*gcap, else protects at min(prot,250ms)).",
    )
    p.add_argument("--drag-boost-bonus", type=float, default=0.0,
                   help="Optional per-step bonus for grounded ps==2 + one_drift states at >=290 km/h; default 0 disables shaping.")
    p.add_argument(
        "--raceline-json",
        type=str,
        default="",
        help="Optional STRICT Scheme A pure-geometry minimum-curvature raceline JSON/NPZ (from build_min_curv_raceline.py) for zero-penalty lookahead waypoints & cold-start PBRS.",
    )
    p.add_argument("--device", type=str, default="auto")

    # Rollout & PPO Hyperparameters (skyuzo-aligned high-throughput defaults)
    p.add_argument("--envs", type=int, default=1024)
    p.add_argument("--eval-envs", type=int, default=8)
    p.add_argument("--rollout-steps", type=int, default=256)
    p.add_argument("--total-steps", type=int, default=20_000_000)
    p.add_argument("--max-rounds", type=int, default=0)
    p.add_argument("--hours", type=float, default=0.0)
    p.add_argument("--gamma", type=float, default=0.998)
    p.add_argument("--gae-lambda", type=float, default=0.95)
    p.add_argument("--ppo-epochs", type=int, default=3)
    p.add_argument("--minibatch-size", type=int, default=16384)
    p.add_argument("--lr", type=float, default=3e-4)
    p.add_argument("--lr-end-factor", type=float, default=0.15)
    p.add_argument("--clip-eps", type=float, default=0.2)
    p.add_argument("--vf-coef", type=float, default=0.5)
    p.add_argument("--max-grad-norm", type=float, default=0.5)
    p.add_argument("--target-kl", type=float, default=0.03)
    p.add_argument("--clip-vloss", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--norm-obs", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument(
        "--adv-norm-scope",
        choices=("rollout", "minibatch"),
        default="minibatch",
        help="Advantage normalization scope: 'rollout' standardizes once over full (T*B,) with --adv-std-floor (recommended for V22.8); 'minibatch' preserves legacy behavior.",
    )
    p.add_argument(
        "--adv-std-floor",
        type=float,
        default=0.05,
        help="Minimum std denominator when normalizing advantages to prevent residual noise amplification when EV -> 1.",
    )
    p.add_argument(
        "--critic-warmup-rounds",
        type=int,
        default=0,
        help="Freeze Actor/macro_encoder gradients for the first N rounds so Critic adapts to new PBRS/ExIt targets without damaging policy.",
    )
    p.add_argument(
        "--teacher-ckpt",
        type=str,
        default="",
        help="Optional STRICT Scheme A frozen teacher checkpoint for KL anchoring / 8ms distillation.",
    )
    p.add_argument(
        "--teacher-kl-coef",
        type=float,
        default=0.0,
        help="KL anchoring penalty coefficient against --teacher-ckpt (0 disables).",
    )
    p.add_argument(
        "--teacher-kl-anneal-rounds",
        type=int,
        default=0,
        help="Linearly anneal --teacher-kl-coef to 0.0 over the first N joint training rounds after Critic warmup (0 keeps constant; once <= 0 switches to compiled ppo_loss_fn_no_teacher).",
    )

    # Precision & Compilation
    p.add_argument("--bf16", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--compile", action=argparse.BooleanOptionalAction, default=False)

    # Pure-Time Reward (default ON; --no-pure-time-reward for ablation)
    p.add_argument("--pure-time-reward", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--prog-reward-scale", type=float, default=0.05)
    p.add_argument("--time-penalty", type=float, default=0.045)
    p.add_argument("--finish-bonus", type=float, default=50.0)
    p.add_argument("--fail-penalty", type=float, default=5.0)
    p.add_argument(
        "--rescue-penalty",
        type=float,
        default=0.0,
        help="Additional PPO reward penalty for each rescue/reset step; default 0 preserves existing training behavior.",
    )
    p.add_argument(
        "--heavy-wall-slam-kmh",
        type=float,
        default=25.0,
        help="Per-step wall-hit speed-drop threshold (km/h) above which heavy wall-slam penalty & counter activate (<= threshold light wall rubs are untouched).",
    )
    p.add_argument(
        "--pb-max-wall-drop-kmh",
        type=float,
        default=5.0,
        help="Maximum per-evaluation-slot wall speed drop eligible for clean-PB admission; separate from the training heavy-slam penalty threshold.",
    )
    p.add_argument(
        "--heavy-wall-slam-coef",
        type=float,
        default=2.5,
        help="Linear penalty coefficient per 100 km/h excess wall-hit speed drop above --heavy-wall-slam-kmh.",
    )
    p.add_argument(
        "--ref-pb-json",
        type=str,
        default="",
        help="Optional STRICT Scheme A self-produced 0-ULP PB JSON for PBRS time-residual shaping (and optional Go-Explore seeding).",
    )
    p.add_argument(
        "--pbrs-coef",
        type=float,
        default=0.0,
        help="Potential-Based Reward Shaping coefficient (Phi(s) = -pbrs_coef * T_ref(p(s))); 0 disables.",
    )
    p.add_argument("--pbrs-bins", type=int, default=2048)

    # Go-Explore Mid-Track Elite Snapshot Reset (own trajectories only)
    p.add_argument("--snapshot-actions", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--go-explore-frac", type=float, default=0.0)
    p.add_argument("--go-explore-buckets", type=int, default=20)
    p.add_argument(
        "--go-explore-seed-json",
        type=str,
        default="",
        help="Optional STRICT Scheme A self-produced 0-ULP JSON to densely pre-populate Go-Explore buckets on startup (defaults to --ref-pb-json when go-explore-frac > 0).",
    )
    p.add_argument(
        "--go-explore-on-done",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Inject Go-Explore snapshots ONLY when an env naturally finishes/resets (done!=0) instead of truncating active episodes every rollout round (default True); pass --no-go-explore-on-done for legacy round-start overwrites.",
    )
    p.add_argument(
        "--go-explore-weak-weight",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Dynamically weight Go-Explore mid-track resets toward 1-2 buckets ahead of high-loss WeakSpots (with 15%% uniform floor); pass --no-go-explore-weak-weight for uniform sampling.",
    )

    # Self-Imitation Learning & Bidirectional ExIt (own trajectories only)
    p.add_argument("--seed-sil", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--sil-coef", type=float, default=0.0)
    p.add_argument("--sil-epochs", type=int, default=2)
    p.add_argument("--sil-batch-size", type=int, default=2048)
    p.add_argument("--sil-max-episodes", type=int, default=32)
    p.add_argument("--sil-allow-pre-finish", action=argparse.BooleanOptionalAction, default=False)
    p.add_argument("--sil-adv-clip", type=float, default=5.0)
    p.add_argument("--sil-mode", choices=("clip", "awr"), default="clip")
    p.add_argument("--sil-awr-beta", type=float, default=1.0)
    p.add_argument("--sil-awr-max-weight", type=float, default=20.0)
    p.add_argument(
        "--sil-max-pb-margin-s",
        type=float,
        default=0.30,
        help="Monotonic SIL admission margin (s) above PBRS best_time_s: rejects clean finishes slower than best_time_s + margin (<=0 disables).",
    )
    p.add_argument(
        "--sil-harvest-rollout",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Harvest clean high-advantage segments from full training rollouts directly into SIL each round.",
    )
    p.add_argument("--sil-harvest-min-adv", type=float, default=0.5)
    p.add_argument("--sil-harvest-max-per-round", type=int, default=4)
    p.add_argument(
        "--exit-feedback-dir",
        type=str,
        default="",
        help="Optional STRICT Scheme A directory periodically scanned for new self-produced 0-ULP ExIt JSONs to ingest into SIL.",
    )
    p.add_argument("--exit-scan-every", type=int, default=10)
    p.add_argument(
        "--sil-max-heavy-slams",
        type=int,
        default=0,
        help="Maximum allowed episode heavy wall slams for SIL admission (default 0: reject heavy wall-slam trajectories while admitting light-rub wall_hits with heavy_slams==0).",
    )

    # Adaptive Entropy Controller (Scalar + V22.8 Masked Per-Head)
    p.add_argument("--ent-coef", type=float, default=0.015)
    p.add_argument("--target-entropy", type=float, default=1.5)
    p.add_argument("--ent-min-coef", type=float, default=0.001)
    p.add_argument("--ent-max-coef", type=float, default=0.08)
    p.add_argument("--ent-lr", type=float, default=0.05)
    p.add_argument(
        "--mask-invalid-entropy",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Mask out Nitro/Exceed/SBoost_tap entropy bonus & adaptive stats on frames where those heads have no valid physical window.",
    )
    p.add_argument(
        "--per-head-entropy",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Maintain 6 independent adaptive entropy coefficients ent_coef_vec (6,) toward --head-target-entropy.",
    )
    p.add_argument(
        "--head-target-entropy",
        type=str,
        default="0.18,0.18,0.16,0.25,0.25,0.22",
        help="Comma-separated 6-head target entropies [L,R,Drift,Nitro,Exceed,SBoost_tap] when --per-head-entropy is enabled.",
    )
    p.add_argument(
        "--head-target-entropy-end",
        type=str,
        default="",
        help="Optional final 6-head target entropies for linear annealing over training progress (e.g. '0.08,0.08,0.08,0.20,0.20,0.22').",
    )
    p.add_argument("--head-ent-coef-min", type=float, default=0.0005)
    p.add_argument("--head-ent-coef-max", type=float, default=0.08)

    # Eval, Checkpointing, Resume, Output
    class _TrackExplicitEvalMaxSteps(argparse.Action):
        def __call__(self, parser: argparse.ArgumentParser, namespace: argparse.Namespace, values: Any, option_string: str | None = None) -> None:
            setattr(namespace, self.dest, int(values))
            setattr(namespace, "_eval_max_steps_explicit", True)

    p.add_argument("--eval-every", type=int, default=20)
    p.add_argument("--eval-max-steps", type=int, default=8000, action=_TrackExplicitEvalMaxSteps)
    p.add_argument(
        "--eval-slot-temps",
        type=str,
        default="0.0,0.15,0.25,0.40",
        help="Comma-separated per-slot eval sampling temperatures (slot 0 must be 0.0 deterministic; slots beyond list default to 1.0).",
    )
    p.add_argument(
        "--allow-wall-hits",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Allow faster finishes with wall_hits > 0 into clean_s, SIL, and 8ms PB export (rescues==0 & airborne_starts==0 still strictly enforced); pass --no-allow-wall-hits for strict wall_hits==0.",
    )
    p.add_argument("--save-last-every-rounds", type=int, default=5)
    p.add_argument("--milestone-steps", type=str, default="25000000,60000000,120000000")
    p.add_argument("--out-dir", type=str, default="v22_out")
    p.add_argument("--skeleton-out-dir", "--export-dir", dest="skeleton_out_dir", type=str, default="")
    p.add_argument(
        "--init-from",
        type=str,
        default="",
        help="Optional STRICT Scheme-A checkpoint to warm-start ONLY model weights + obs_norm (fresh optimizer, round=0, global_step=0, fresh ent_coef_vec from CLI).",
    )
    p.add_argument("--resume", type=str, default="")
    p.add_argument("--resume-last", action=argparse.BooleanOptionalAction, default=False)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    run_training(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
