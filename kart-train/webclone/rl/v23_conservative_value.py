#!/usr/bin/env python3
"""V23 Phase 3: 123-d K=4 Conservative Value Ensemble (Randomized Priors) + Triple Anti-Hallucination Gate.

100% STRICT Scheme A (self-produced 0-ULP trajectories only; zero external references).

Mathematical contract (aligned with `v23_scheme_a_execution_plan.md` Section 2 Module 4):
  1. Remaining-time cost ``J_k(s)`` (ms, LOWER is faster) with Osband et al. Randomized Prior Functions:
       ``J_k(s) = T_self_best(p(s)) + delta_f_k^theta(s) + alpha_prior * f_k^prior(s)``
     where ``alpha_prior = 15.0 ms`` and all ``K=4`` prior heads ``f_k^prior`` are permanently frozen
     (``requires_grad=False``). On in-distribution states, ``delta_f_k^theta`` learns to cancel the
     prior and fit true remaining-time residuals so ``sigma_J(s) -> 0``; on OOD states, the ``K=4``
     frozen priors diverge so ``sigma_J(s)`` stays high (``> 18 ms``).
  2. Strict sign convention (LCB on Gain == UCB on Cost):
       ``delta_V_LCB(s) = (mu_J(s_ref) - mu_J(s)) - beta * sigma_J(s)``   (default ``beta = 1.5``)
  3. Triple Anti-Hallucination Gate (`score_candidates_with_triple_gate`):
       - Gate 1 (Kinematic pre-gate):
           * If ``dt_kin_ms < -3.0 ms`` -> VETO (``bonus = 0.0``, never promote physically slower lines).
           * If ``sigma_J > 10.0 ms`` and ``dt_kin_ms < +2.0 ms`` -> VETO (``bonus = 0.0``).
       - Gate 2 (Uncertainty circuit-breaker & hard clip):
           * If ``sigma_J > sigma_max (18.0 ms)`` -> ``bonus = 0.0``.
           * Else ``bonus = clip(w_val * delta_V_LCB, -25.0, +25.0)`` (default ``w_val = 0.25``).
       - Gate 3 (Real finish-line verification + online Bootstrap calibration `online_calibrate_step`):
           * Only true 0-ULP finishers enter online Bootstrap Huber calibration (``m_k ~ Bernoulli(0.75)``).
"""

from __future__ import annotations

import math
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F

_THIS_FILE = Path(__file__).resolve()
_RL_DIR = _THIS_FILE.parent
if str(_RL_DIR) not in sys.path:
    sys.path.insert(0, str(_RL_DIR))

from v22_macro_transformer import (  # noqa: E402
    V22_OBS_DIM,
    V22_OBS_DIM_WITH_RAW_STEER,
    RunningObsNorm,
    _is_autocast_active,
    _orthogonal_init,
)
from train_macro_ppo import assert_scheme_a_path  # noqa: E402

# ---------------------------------------------------------------------------
# Constants & STRICT Scheme A Guard
# ---------------------------------------------------------------------------
V23_VALUE_ENSEMBLE_SCHEMA: str = "v23_conservative_value_ensemble_v1"
V23_DEFAULT_K: int = 4
V23_DEFAULT_HIDDEN: int = 256
V23_DEFAULT_LAYERS: int = 3
V23_DEFAULT_PRIOR_SCALE_MS: float = 15.0
V23_DEFAULT_BETA: float = 1.5
V23_DEFAULT_W_VAL: float = 0.25
V23_DEFAULT_KIN_VETO_MS: float = -3.0
V23_DEFAULT_HIGH_SIGMA_MS: float = 10.0
V23_DEFAULT_HIGH_SIGMA_MIN_KIN_MS: float = 2.0
V23_DEFAULT_SIGMA_MAX_MS: float = 18.0
V23_DEFAULT_BONUS_CLIP_MS: float = 25.0
V23_DEFAULT_MIN_CALIBRATION_SAMPLES: int = 20
V23_DEFAULT_MIN_COVERAGE: float = 0.90


class V23ValueCalibrationStats:
    """Online empirical error calibration, stratified by progress, speed, and lateral error.

    `update` receives normalized progress (0..1), speed (km/h), absolute lateral error (m),
    model predictions, and verified remaining-time targets (ms). Bucket boundaries are coarse.
    """

    def __init__(
        self,
        *,
        min_samples: int = V23_DEFAULT_MIN_CALIBRATION_SAMPLES,
        min_coverage: float = V23_DEFAULT_MIN_COVERAGE,
    ) -> None:
        self.min_samples = max(1, int(min_samples))
        self.min_coverage = min(1.0, max(0.0, float(min_coverage)))
        self._rows: dict[tuple[int, int, int], list[tuple[float, float]]] = {}
        self._head_errors: dict[tuple[int, int, int], list[list[float]]] = {}
        self.fallback_count = 0

    @staticmethod
    def _bucket(progress: float, speed: float, lateral_error: float) -> tuple[int, int, int]:
        return (
            int(max(0.0, min(0.999999, progress)) * 5),
            int(max(0.0, speed) // 20),
            int(abs(lateral_error) // 2),
        )

    def update(
        self,
        *,
        progress: Any,
        speed: Any,
        lateral_error: Any,
        predictions_ms: Any,
        targets_ms: Any,
        sigma_ms: Any,
        head_predictions_ms: Any = None,
    ) -> None:
        import numpy as np

        values = [np.asarray(x, dtype=np.float64).reshape(-1) for x in
                  (progress, speed, lateral_error, predictions_ms, targets_ms, sigma_ms)]
        n = min(map(len, values))
        heads = None if head_predictions_ms is None else np.asarray(head_predictions_ms, dtype=np.float64)
        if heads is not None:
            heads = heads.reshape(n, -1)
        for p, v, lat, pred, target, sigma in zip(*(x[:n] for x in values)):
            key = self._bucket(float(p), float(v), float(lat))
            self._rows.setdefault(key, []).append((float(pred - target), max(0.0, float(sigma))))
            if len(self._rows[key]) > 512:
                self._rows[key].pop(0)
        if heads is not None:
            for i, (p, v, lat, target) in enumerate(zip(values[0][:n], values[1][:n], values[2][:n], values[4][:n])):
                key = self._bucket(float(p), float(v), float(lat))
                self._head_errors.setdefault(key, []).append([float(x - target) for x in heads[i]])
                if len(self._head_errors[key]) > 512:
                    self._head_errors[key].pop(0)

    def diagnostics(self) -> dict[str, Any]:
        strata: dict[str, dict[str, float | int]] = {}
        errs: list[float] = []
        covered = total = 0
        same_direction_bias = False
        for key, rows in self._rows.items():
            if not rows:
                continue
            e = [x[0] for x in rows]
            coverage = sum(abs(err) <= 1.96 * sig for err, sig in rows) / len(rows)
            item = {"n": len(rows), "mae_ms": sum(abs(x) for x in e) / len(e),
                    "bias_ms": sum(e) / len(e), "coverage_95": coverage}
            strata["progress_speed_lateral:" + ",".join(map(str, key))] = item
            errs.extend(e)
            covered += sum(abs(err) <= 1.96 * sig for err, sig in rows)
            total += len(rows)
            if len(rows) >= self.min_samples:
                hrows = self._head_errors.get(key, [])
                if hrows:
                    hmeans = [sum(col) / len(col) for col in zip(*hrows)]
                    same_direction_bias = same_direction_bias or (
                        all(x >= 5.0 for x in hmeans) or all(x <= -5.0 for x in hmeans)
                    )
        global_coverage = covered / total if total else None
        global_bias = sum(errs) / len(errs) if errs else 0.0
        return {"strata": strata, "global_coverage_95": global_coverage,
                "global_mae_ms": sum(abs(x) for x in errs) / len(errs) if errs else None,
                "global_bias_ms": global_bias, "samples": total,
                "same_direction_bias": same_direction_bias}

_FORBIDDEN_RE = re.compile(
    r"(?:competitor[_\-]?intel|omystico|_top6_dataset|ksv[\-_]ref|v18_exp_shards|id[=_\-]?(?:385|389|390))",
    re.IGNORECASE,
)


def assert_v23_value_scheme_a_clean(*paths_or_texts: str | Path | None) -> None:
    """Fail-closed STRICT Scheme A purity guard for V23 value ensemble files."""
    for item in paths_or_texts:
        if item is None:
            continue
        s = str(item).strip()
        if not s:
            continue
        assert_scheme_a_path(s)
        if _FORBIDDEN_RE.search(s.replace("\\", "/")):
            raise ValueError(f"[SCHEME-A-BLOCK] Forbidden reference pattern detected: {s!r}")


# ---------------------------------------------------------------------------
# Pre-LN SiLU ResMLP Residual Head & Permanently Frozen Randomized Prior Head
# ---------------------------------------------------------------------------
class _PreLNResBlock(nn.Module):
    """Pre-LN SiLU residual block ``x + fc2(SiLU(fc1(LN(x))))``."""

    def __init__(self, hidden: int, *, ln_eps: float = 1e-5) -> None:
        super().__init__()
        self.norm = nn.LayerNorm(hidden, eps=ln_eps)
        self.fc1 = nn.Linear(hidden, hidden)
        self.fc2 = nn.Linear(hidden, hidden)
        _orthogonal_init(self.fc1, gain=math.sqrt(2.0))
        _orthogonal_init(self.fc2, gain=1.0)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + self.fc2(F.silu(self.fc1(self.norm(x))))


class _TrainableResidualHead(nn.Module):
    """3-Layer Pre-LN SiLU ResMLP (d=256) + trainable linear skip predicting ms residual ``delta_f_k(s)``."""

    def __init__(
        self,
        obs_dim: int,
        hidden_dim: int = V23_DEFAULT_HIDDEN,
        num_layers: int = V23_DEFAULT_LAYERS,
        *,
        ln_eps: float = 1e-5,
    ) -> None:
        super().__init__()
        self.in_proj = nn.Linear(obs_dim, hidden_dim)
        _orthogonal_init(self.in_proj, gain=math.sqrt(2.0))
        self.blocks = nn.ModuleList([_PreLNResBlock(hidden_dim, ln_eps=ln_eps) for _ in range(max(1, int(num_layers)))])
        self.out_norm = nn.LayerNorm(hidden_dim, eps=ln_eps)
        self.out_proj = nn.Linear(hidden_dim, 1)
        _orthogonal_init(self.out_proj, gain=0.01)
        # Direct linear skip enables rapid exact cancellation of randomized prior on in-distribution states
        self.linear_skip = nn.Linear(obs_dim, 1)
        nn.init.zeros_(self.linear_skip.weight)
        nn.init.zeros_(self.linear_skip.bias)

    def forward(self, z: torch.Tensor) -> torch.Tensor:
        h = self.in_proj(z)
        for blk in self.blocks:
            h = blk(h)
        return (self.out_proj(self.out_norm(h)) + self.linear_skip(z)).squeeze(-1)


class _FrozenRandomizedPriorHead(nn.Module):
    """Permanently frozen randomized prior network ``f_k^prior(z)`` (Osband et al.).

    Combines a frozen random nonlinear 2-layer SiLU projection with a frozen random linear skip
    so that:
      - At standard normal in-distribution inputs ``z ~ N(0, I)``, output std is ~O(1.2), giving
        ``~18-22 ms`` prior spread before calibration;
      - At out-of-distribution inputs ``||z|| >> sqrt(d)``, the unnormalized linear + SiLU branches
        diverge strongly across the ``K=4`` independently initialized heads (``sigma_J >> 18 ms``),
        guaranteeing robust epistemic uncertainty detection!
    """

    def __init__(self, obs_dim: int, prior_hidden: int = 128) -> None:
        super().__init__()
        h = max(32, int(prior_hidden))
        self.fc1 = nn.Linear(obs_dim, h)
        self.fc2 = nn.Linear(h, 1)
        self.lin_skip = nn.Linear(obs_dim, 1)
        # Independent Gaussian init calibrated to unit variance at z ~ N(0, I)
        nn.init.normal_(self.fc1.weight, mean=0.0, std=1.0 / math.sqrt(float(obs_dim)))
        nn.init.normal_(self.fc1.bias, mean=0.0, std=0.25)
        nn.init.normal_(self.fc2.weight, mean=0.0, std=math.sqrt(2.0 / float(h)))
        nn.init.zeros_(self.fc2.bias)
        nn.init.normal_(self.lin_skip.weight, mean=0.0, std=1.0 / math.sqrt(float(obs_dim)))
        nn.init.zeros_(self.lin_skip.bias)
        for p in self.parameters():
            p.requires_grad_(False)

    def forward(self, z: torch.Tensor) -> torch.Tensor:
        h = F.silu(self.fc1(z))
        return (self.fc2(h) + self.lin_skip(z)).squeeze(-1)


# ---------------------------------------------------------------------------
# V23ConservativeValueEnsemble (122/123-d, K=4, BF16 TensorCore Ready)
# ---------------------------------------------------------------------------
class V23ConservativeValueEnsemble(nn.Module):
    """K=4 Randomized-Prior Conservative Remaining-Time Residual Ensemble (`122/123-d`).

    Predicts remaining time to finish ``J_k(s)`` in milliseconds:
      ``J_k(s) = ref_rem_ms + clamp(delta_f_k(z), -residual_clip, +residual_clip) + alpha_prior * f_k^prior(z)``
    """

    def __init__(
        self,
        *,
        obs_dim: int = V22_OBS_DIM_WITH_RAW_STEER,
        num_heads_k: int = V23_DEFAULT_K,
        hidden_dim: int = V23_DEFAULT_HIDDEN,
        num_layers: int = V23_DEFAULT_LAYERS,
        prior_hidden: int = 128,
        prior_scale_ms: float = V23_DEFAULT_PRIOR_SCALE_MS,
        residual_clip_ms: float = 500.0,
        obs_norm_clip: float = 20.0,
        use_obs_norm: bool = True,
        init_seed: int = 2303,
        calibration_min_samples: int = V23_DEFAULT_MIN_CALIBRATION_SAMPLES,
        calibration_min_coverage: float = V23_DEFAULT_MIN_COVERAGE,
    ) -> None:
        super().__init__()
        od = int(obs_dim)
        if od not in (V22_OBS_DIM, V22_OBS_DIM_WITH_RAW_STEER):
            raise ValueError(f"Expected obs_dim in ({V22_OBS_DIM}, {V22_OBS_DIM_WITH_RAW_STEER}), got {od}")
        K = max(2, int(num_heads_k))
        self.obs_dim = od
        self.num_heads_k = K
        self.hidden_dim = int(hidden_dim)
        self.num_layers = int(num_layers)
        self.prior_hidden = int(prior_hidden)
        self.prior_scale_ms = float(prior_scale_ms)
        self.residual_clip_ms = float(residual_clip_ms)
        self.obs_norm_clip = float(obs_norm_clip)
        self.use_obs_norm = bool(use_obs_norm)
        self.calibration_stats = V23ValueCalibrationStats(
            min_samples=calibration_min_samples, min_coverage=calibration_min_coverage
        )
        self.calibration_diagnostics: dict[str, Any] = {}
        self.calibration_fallback_count = 0
        self._calibration_fallback_active = False

        self.obs_norm = RunningObsNorm(od, clip=self.obs_norm_clip)

        # Deterministic distinct initialization per head & per frozen prior
        gen_state = torch.get_rng_state()
        try:
            heads: list[nn.Module] = []
            priors: list[nn.Module] = []
            for k in range(K):
                torch.manual_seed(int(init_seed) + k * 997 + 11)
                heads.append(_TrainableResidualHead(od, self.hidden_dim, self.num_layers))
                torch.manual_seed(int(init_seed) + k * 997 + 503)
                priors.append(_FrozenRandomizedPriorHead(od, self.prior_hidden))
            self.heads = nn.ModuleList(heads)
            self.priors = nn.ModuleList(priors)
        finally:
            torch.set_rng_state(gen_state)

        # Double-ensure every prior parameter is strictly frozen
        for p in self.priors.parameters():
            p.requires_grad_(False)

    def trainable_parameters(self) -> list[nn.Parameter]:
        """Return only trainable parameters of the K residual heads (never frozen priors)."""
        return [p for p in self.heads.parameters() if p.requires_grad]

    @torch.no_grad()
    def update_obs_norm(self, obs: torch.Tensor) -> None:
        if self.use_obs_norm:
            self.obs_norm.update(obs)

    def _norm_obs(self, obs: torch.Tensor) -> torch.Tensor:
        if int(obs.shape[-1]) != self.obs_dim:
            raise ValueError(f"Expected obs dim {self.obs_dim}, got {int(obs.shape[-1])}")
        return self.obs_norm(obs) if self.use_obs_norm else obs.float().clamp(-self.obs_norm_clip, self.obs_norm_clip)

    def forward(
        self,
        obs: torch.Tensor,
        ref_rem_ms: torch.Tensor | float,
        *,
        use_bf16: bool = False,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Evaluate ensemble remaining-time cost ``(mean_j_ms [B], std_j_ms [B], per_head_j_ms [B, K])``."""
        z = self._norm_obs(obs)
        dev_type = z.device.type
        amp_on = bool((use_bf16 or _is_autocast_active(dev_type)) and (dev_type == "cuda"))

        if isinstance(ref_rem_ms, (int, float)):
            ref_t = torch.full((z.shape[0],), float(ref_rem_ms), device=z.device, dtype=torch.float32)
        else:
            ref_t = ref_rem_ms.to(device=z.device, dtype=torch.float32)
            if ref_t.ndim == 0:
                ref_t = ref_t.expand(z.shape[0])

        head_preds: list[torch.Tensor] = []
        with torch.amp.autocast(device_type=dev_type, dtype=torch.bfloat16, enabled=amp_on):
            for k in range(self.num_heads_k):
                delta_k = self.heads[k](z)
                with torch.no_grad():
                    prior_k = self.priors[k](z)
                res_k = delta_k.float()
                if self.residual_clip_ms > 0.0:
                    res_k = res_k.clamp(-self.residual_clip_ms, self.residual_clip_ms)
                j_k = ref_t + res_k + self.prior_scale_ms * prior_k.float()
                head_preds.append(j_k)

        per_head_j_ms = torch.stack(head_preds, dim=-1)  # [B, K] float32
        mean_j_ms = per_head_j_ms.mean(dim=-1)
        std_j_ms = per_head_j_ms.std(dim=-1, unbiased=True)
        # Existing search callers already honor sigma_max; propagate calibration failure
        # through that circuit breaker without changing the tuple API or their call sites.
        diag = self.calibration_stats.diagnostics()
        active = [s for s in diag["strata"].values() if s["n"] >= self.calibration_stats.min_samples]
        reasons: list[str] = []
        if diag["samples"] >= self.calibration_stats.min_samples and diag["global_coverage_95"] < self.calibration_stats.min_coverage:
            reasons.append("global_coverage_below_threshold")
        if any(s["coverage_95"] < self.calibration_stats.min_coverage for s in active):
            reasons.append("active_stratum_coverage_below_threshold")
        if diag["same_direction_bias"]:
            reasons.append("four_head_same_direction_bias")
        bad = bool(reasons)
        self.calibration_diagnostics = {**diag, "kinematic_fallback": bad, "fallback_reasons": reasons}
        if bad and not self.training:
            self.calibration_fallback_count += 1
            self.calibration_diagnostics["fallback_count"] = self.calibration_fallback_count
            if not self._calibration_fallback_active:
                logging.getLogger(__name__).warning("V23_VALUE_CALIBRATION_FALLBACK %s", self.calibration_diagnostics)
            self._calibration_fallback_active = True
            std_j_ms = torch.full_like(std_j_ms, float("inf"))
        elif not bad:
            self._calibration_fallback_active = False
        return mean_j_ms, std_j_ms, per_head_j_ms

    def config_dict(self) -> dict[str, Any]:
        return {
            "obs_dim": int(self.obs_dim),
            "num_heads_k": int(self.num_heads_k),
            "hidden_dim": int(self.hidden_dim),
            "num_layers": int(self.num_layers),
            "prior_hidden": int(self.prior_hidden),
            "prior_scale_ms": float(self.prior_scale_ms),
            "residual_clip_ms": float(self.residual_clip_ms),
            "obs_norm_clip": float(self.obs_norm_clip),
            "use_obs_norm": bool(self.use_obs_norm),
            "calibration_min_samples": int(self.calibration_stats.min_samples),
            "calibration_min_coverage": float(self.calibration_stats.min_coverage),
        }


# ---------------------------------------------------------------------------
# Triple Anti-Hallucination Gate (Strict Sign Convention, V20.13-Proof)
# ---------------------------------------------------------------------------
def score_candidates_with_triple_gate(
    *,
    dt_kin_ms: torch.Tensor,
    mu_j_cand_ms: torch.Tensor,
    std_j_cand_ms: torch.Tensor,
    mu_j_ref_ms: torch.Tensor | float,
    beta: float = V23_DEFAULT_BETA,
    w_val: float = V23_DEFAULT_W_VAL,
    kin_veto_ms: float = V23_DEFAULT_KIN_VETO_MS,
    high_sigma_ms: float = V23_DEFAULT_HIGH_SIGMA_MS,
    high_sigma_min_kin_ms: float = V23_DEFAULT_HIGH_SIGMA_MIN_KIN_MS,
    sigma_max_ms: float = V23_DEFAULT_SIGMA_MAX_MS,
    bonus_clip_ms: float = V23_DEFAULT_BONUS_CLIP_MS,
    calibration_stats: V23ValueCalibrationStats | None = None,
    min_coverage: float = V23_DEFAULT_MIN_COVERAGE,
) -> dict[str, Any]:
    """Apply the V23 Triple Anti-Hallucination Gate to candidate states.

    Sign convention (strict):
      - ``mu_j_cand_ms``, ``mu_j_ref_ms``: remaining time to finish in ms (LOWER is faster).
      - ``dt_kin_ms``: kinematic time gain in ms (HIGHER is faster).
      - ``delta_v_lcb_ms = (mu_j_ref_ms - mu_j_cand_ms) - beta * std_j_cand_ms`` (pessimistic gain LCB).

    Gates:
      1. Kinematic veto:
         - ``dt_kin_ms < -3.0 ms`` -> vetoed (``bonus_val_ms = 0.0``).
         - ``std_j_cand_ms > 10.0 ms`` and ``dt_kin_ms < +2.0 ms`` -> vetoed (``bonus_val_ms = 0.0``).
      2. Uncertainty circuit-breaker & amplitude clip:
         - ``std_j_cand_ms > sigma_max_ms (18.0 ms)`` -> ``sigma_tripped = True``, ``bonus_val_ms = 0.0``.
         - Otherwise ``bonus_val_ms = clip(w_val * delta_v_lcb_ms, -25.0, +25.0)``.
      3. Combined ranking score:
         - ``total_score_ms = dt_kin_ms + bonus_val_ms`` (vetoed candidates receive zero neural lift).
    """
    kin = dt_kin_ms.float()
    mu_c = mu_j_cand_ms.float()
    sig_c = std_j_cand_ms.float().clamp(min=0.0)
    if isinstance(mu_j_ref_ms, (int, float)):
        mu_r = torch.full_like(mu_c, float(mu_j_ref_ms))
    else:
        mu_r = mu_j_ref_ms.to(device=mu_c.device, dtype=torch.float32)

    delta_v_lcb_ms = (mu_r - mu_c) - float(beta) * sig_c

    # Gate 1: Physical kinematics pre-gate (one-vote veto against physically slower trajectories)
    veto_kin = kin < float(kin_veto_ms)
    veto_uncertain_weak = (sig_c > float(high_sigma_ms)) & (kin < float(high_sigma_min_kin_ms))
    vetoed = veto_kin | veto_uncertain_weak

    # Gate 2: Epistemic uncertainty circuit-breaker + hard clip
    sigma_tripped = sig_c > float(sigma_max_ms)
    clip_lim = max(0.0, float(bonus_clip_ms))
    raw_bonus = (float(w_val) * delta_v_lcb_ms).clamp(-clip_lim, clip_lim)
    blocked = vetoed | sigma_tripped
    bonus_val_ms = torch.where(blocked, torch.zeros_like(raw_bonus), raw_bonus)

    total_score_ms = kin + bonus_val_ms
    diagnostics = calibration_stats.diagnostics() if calibration_stats is not None else {}
    reasons: list[str] = []
    if diagnostics:
        if diagnostics["samples"] >= calibration_stats.min_samples and diagnostics["global_coverage_95"] < float(min_coverage):
            reasons.append("global_coverage_below_threshold")
        active = [s for s in diagnostics["strata"].values() if s["n"] >= calibration_stats.min_samples]
        if any(s["coverage_95"] < float(min_coverage) for s in active):
            reasons.append("active_stratum_coverage_below_threshold")
        if diagnostics["same_direction_bias"]:
            reasons.append("four_head_same_direction_bias")
    fallback = bool(reasons)
    if fallback:
        calibration_stats.fallback_count += 1
        bonus_val_ms = torch.zeros_like(kin)
        total_score_ms = kin
    result: dict[str, Any] = {
        "delta_v_lcb_ms": delta_v_lcb_ms,
        "bonus_val_ms": bonus_val_ms,
        "total_score_ms": total_score_ms,
        "vetoed": vetoed,
        "sigma_tripped": sigma_tripped,
        "gate_passed": ~blocked & (not fallback),
        "kinematic_fallback": torch.full_like(vetoed, fallback),
    }
    # Keep tensor output compatible while exposing structured telemetry to existing dict consumers.
    result["calibration_diagnostics"] = diagnostics  # type: ignore[assignment]
    result["fallback_reasons"] = reasons  # type: ignore[assignment]
    result["fallback_count"] = int(fallback)  # type: ignore[assignment]
    result["fallback_total_count"] = calibration_stats.fallback_count if calibration_stats is not None else 0  # type: ignore[assignment]
    return result


# ---------------------------------------------------------------------------
# Online Bootstrap Calibration & Checkpoint I/O
# ---------------------------------------------------------------------------
def online_calibrate_step(
    ensemble: V23ConservativeValueEnsemble,
    optimizer: torch.optim.Optimizer,
    *,
    obs: torch.Tensor,
    ref_rem_ms: torch.Tensor,
    true_rem_ms: torch.Tensor,
    bootstrap_p: float = 0.75,
    huber_beta_ms: float = 25.0,
    max_grad_norm: float = 5.0,
    update_norm: bool = True,
    use_bf16: bool = False,
    generator: torch.Generator | None = None,
    progress: torch.Tensor | None = None,
    speed: torch.Tensor | None = None,
    lateral_error: torch.Tensor | None = None,
) -> dict[str, float]:
    """Perform one online Bootstrap Huber calibration step on verified 0-ULP finisher samples.

    Each head ``k in 0..K-1`` receives an independent mask ``m_k ~ Bernoulli(bootstrap_p)`` so
    ensemble diversity is preserved while in-distribution epistemic std collapses rapidly.
    """
    dev = obs.device
    if update_norm:
        ensemble.update_obs_norm(obs)

    ensemble.train()
    mean_j, std_j, per_head_j = ensemble(obs, ref_rem_ms, use_bf16=use_bf16)
    # Pre-update predictions only: never evaluate calibration on already-fitted targets.
    # Explicit physical features avoid guessing the observation ABI's scaling.
    if progress is not None and speed is not None and lateral_error is not None:
        ensemble.calibration_stats.update(
            progress=progress.detach().cpu(), speed=speed.detach().cpu(), lateral_error=lateral_error.detach().cpu(),
            predictions_ms=mean_j.detach().cpu(), targets_ms=true_rem_ms.detach().cpu(), sigma_ms=std_j.detach().cpu(),
            head_predictions_ms=per_head_j.detach().cpu())
    target = true_rem_ms.to(device=dev, dtype=torch.float32).unsqueeze(-1).expand_as(per_head_j)

    p_b = min(1.0, max(0.05, float(bootstrap_p)))
    mask = (torch.rand(per_head_j.shape, device=dev, generator=generator) < p_b).to(torch.float32)
    # Guarantee at least 1 active sample if batch is tiny
    if float(mask.sum().item()) <= 0.0:
        mask = torch.ones_like(mask)

    elem_loss = F.smooth_l1_loss(per_head_j, target, beta=float(huber_beta_ms), reduction="none")
    loss = (elem_loss * mask).sum() / mask.sum().clamp(min=1.0)

    optimizer.zero_grad(set_to_none=True)
    loss.backward()
    nn.utils.clip_grad_norm_(ensemble.trainable_parameters(), float(max_grad_norm))
    optimizer.step()

    with torch.no_grad():
        mae_ms = (mean_j - true_rem_ms.to(device=dev, dtype=torch.float32)).abs().mean().item()
        mean_std_ms = std_j.mean().item()
    return {
        "loss": float(loss.detach().item()),
        "mae_ms": float(mae_ms),
        "mean_std_ms": float(mean_std_ms),
    }


def save_v23_value_ensemble(
    path: str | Path,
    ensemble: V23ConservativeValueEnsemble,
    *,
    optimizer: torch.optim.Optimizer | None = None,
    metadata: dict[str, Any] | None = None,
) -> Path:
    p = Path(path)
    assert_v23_value_scheme_a_clean(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "schema": V23_VALUE_ENSEMBLE_SCHEMA,
        "scheme_a_strict": True,
        "config": ensemble.config_dict(),
        "state_dict": ensemble.state_dict(),
        "metadata": dict(metadata or {}),
    }
    if optimizer is not None:
        payload["optimizer_state_dict"] = optimizer.state_dict()
    tmp = p.with_suffix(p.suffix + ".tmp")
    torch.save(payload, tmp)
    os.replace(tmp, p)
    return p


def load_v23_value_ensemble(
    path: str | Path,
    *,
    device: str | torch.device = "cpu",
) -> tuple[V23ConservativeValueEnsemble, dict[str, Any]]:
    p = Path(path)
    assert_v23_value_scheme_a_clean(p)
    dev = torch.device(device)
    ckpt = torch.load(p, map_location=dev, weights_only=False)
    if not isinstance(ckpt, dict) or "state_dict" not in ckpt:
        raise ValueError(f"Invalid V23 value ensemble checkpoint at {p}")
    cfg = dict(ckpt.get("config") or {})
    ens = V23ConservativeValueEnsemble(
        obs_dim=int(cfg.get("obs_dim", V22_OBS_DIM_WITH_RAW_STEER)),
        num_heads_k=int(cfg.get("num_heads_k", V23_DEFAULT_K)),
        hidden_dim=int(cfg.get("hidden_dim", V23_DEFAULT_HIDDEN)),
        num_layers=int(cfg.get("num_layers", V23_DEFAULT_LAYERS)),
        prior_hidden=int(cfg.get("prior_hidden", 128)),
        prior_scale_ms=float(cfg.get("prior_scale_ms", V23_DEFAULT_PRIOR_SCALE_MS)),
        residual_clip_ms=float(cfg.get("residual_clip_ms", 500.0)),
        obs_norm_clip=float(cfg.get("obs_norm_clip", 20.0)),
        use_obs_norm=bool(cfg.get("use_obs_norm", True)),
        calibration_min_samples=int(cfg.get("calibration_min_samples", V23_DEFAULT_MIN_CALIBRATION_SAMPLES)),
        calibration_min_coverage=float(cfg.get("calibration_min_coverage", V23_DEFAULT_MIN_COVERAGE)),
    ).to(dev)
    ens.load_state_dict(ckpt["state_dict"], strict=True)
    ens.eval()
    return ens, {
        "schema": str(ckpt.get("schema", "")),
        "config": cfg,
        "metadata": dict(ckpt.get("metadata") or {}),
        "optimizer_state_dict": ckpt.get("optimizer_state_dict"),
    }


def compute_final_raw_steer_sign_np(prefix_wk: Any) -> float:
    """Compute exact 3-step active steer sign `(-1/0/+1)` at the end of a `(T, 7)` 8ms want_keys prefix."""
    import numpy as np  # noqa: PLC0415

    arr = np.asarray(prefix_wk, dtype=np.int32)
    if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] < 4:
        return 0.0
    r_sign = 0.0
    prev_l = False
    prev_r = False
    for t in range(int(arr.shape[0])):
        wk_l = int(arr[t, 2])
        wk_r = int(arr[t, 3])
        w_l = wk_l != 0
        rdown_l = wk_l == 2
        ev_l = (w_l != prev_l) and (not rdown_l)
        if ev_l:
            r_sign = 1.0 if w_l else (-1.0 if prev_r else 0.0)
        cur_l = w_l if ev_l else prev_l

        w_r = wk_r != 0
        rdown_r = wk_r == 2
        ev_r = (w_r != prev_r) or rdown_r
        if ev_r:
            r_sign = -1.0 if w_r else (1.0 if cur_l else 0.0)
        if rdown_l:
            r_sign = 1.0
        prev_l, prev_r = w_l, w_r
    return float(r_sign)


@torch.no_grad()
def capture_exit_obs_123_from_env(
    vec_env: Any,
    slot_indices: list[int] | Any,
    *,
    prefix_wks: list[Any] | None = None,
) -> list[Any]:
    """Best-effort 123-d (`122-d V22 + raw_steer_sign`) endpoint observation capture for handoff `.npz` export.

    Returns a list of `(123,)` float32 numpy arrays (one per slot in `slot_indices`). Uses `V22ObsAssembler`
    with `env_mask` so only the `<= 16` exit slots compute rays (<0.5 ms), with a safe fallback to
    `vec_env.obs_buf[:, :123]` when `V22ObsAssembler` is unavailable (e.g. lightweight CPU mocks).
    """
    import numpy as np  # noqa: PLC0415

    slots = [int(i) for i in slot_indices]
    if not slots:
        return []
    dev = torch.device(getattr(vec_env, "device", "cpu"))
    B = int(getattr(vec_env, "envs", max(slots) + 1))

    def _raw_sign(k: int) -> float:
        if prefix_wks is not None and k < len(prefix_wks) and prefix_wks[k] is not None:
            return compute_final_raw_steer_sign_np(prefix_wks[k])
        return 0.0

    try:
        m4_dir = str(_RL_DIR.parent / "bench" / "gpu" / "m4")
        if m4_dir not in sys.path:
            sys.path.insert(0, m4_dir)
        from k_obs import V22ObsAssembler  # noqa: PLC0415

        asm = getattr(vec_env, "_v23_handoff_obs_asm", None)
        if asm is None:
            asm = V22ObsAssembler(vec_env)
            setattr(vec_env, "_v23_handoff_obs_asm", asm)
        mask = torch.zeros((B,), dtype=torch.int32, device=dev)
        held_3 = torch.zeros((B, 3), dtype=torch.int32, device=dev)
        prev_act_6 = torch.zeros((B, 6), dtype=torch.float32, device=dev)
        airborne_ticks = torch.zeros((B,), dtype=torch.int32, device=dev)
        prev_slip = torch.zeros((B,), dtype=torch.float32, device=dev)
        for k, si in enumerate(slots):
            if 0 <= si < B:
                mask[si] = 1
                if prefix_wks is not None and k < len(prefix_wks) and prefix_wks[k] is not None:
                    pw = np.asarray(prefix_wks[k], dtype=np.int32)
                    if pw.ndim == 2 and pw.shape[0] > 0 and pw.shape[1] >= 7:
                        last = pw[-1]
                        held_3[si, 0] = 1 if int(last[2]) != 0 else 0
                        held_3[si, 1] = 1 if int(last[3]) != 0 else 0
                        held_3[si, 2] = 1 if int(last[4]) != 0 else 0
                        prev_act_6[si, 0] = float(held_3[si, 0])
                        prev_act_6[si, 1] = float(held_3[si, 1])
                        prev_act_6[si, 2] = float(held_3[si, 2])
                        prev_act_6[si, 3] = 1.0 if int(last[5]) > 0 else 0.0
                        prev_act_6[si, 4] = 1.0 if int(last[6]) > 0 else 0.0
                        prev_act_6[si, 5] = 1.0 if int(last[0]) == 2 else 0.0
        obs_122 = asm.compute(
            held_3=held_3,
            prev_act_6=prev_act_6,
            airborne_ticks=airborne_ticks,
            prev_slip=prev_slip,
            env_mask=mask,
        )
        idx_t = torch.as_tensor(slots, dtype=torch.long, device=dev)
        rows_122 = obs_122.index_select(0, idx_t).detach().cpu().numpy().astype(np.float32)
        out: list[Any] = []
        for k in range(len(slots)):
            v = np.zeros((V22_OBS_DIM_WITH_RAW_STEER,), dtype=np.float32)
            v[:V22_OBS_DIM] = np.nan_to_num(rows_122[k, :V22_OBS_DIM], nan=0.0, posinf=0.0, neginf=0.0)
            v[V22_OBS_DIM] = float(_raw_sign(k))
            out.append(v)
        return out
    except Exception:
        ob = getattr(vec_env, "obs_buf", None)
        out = []
        for k, si in enumerate(slots):
            v = np.zeros((V22_OBS_DIM_WITH_RAW_STEER,), dtype=np.float32)
            if isinstance(ob, torch.Tensor) and ob.ndim == 2 and 0 <= si < int(ob.shape[0]):
                row = ob[si].detach().cpu().numpy().astype(np.float32)
                n_copy = min(V22_OBS_DIM, int(row.shape[0]))
                v[:n_copy] = np.nan_to_num(row[:n_copy], nan=0.0, posinf=0.0, neginf=0.0)
            v[V22_OBS_DIM] = float(_raw_sign(k))
            out.append(v)
        return out
