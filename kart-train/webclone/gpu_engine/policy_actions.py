"""Shared action-schema masks for model inference and training.

This module depends on observations and tensors only; it does not import a
trainer, simulator, or GPU backend.
"""
from __future__ import annotations

import torch


def dual_nitro_sboost_protected(
    physics_state: torch.Tensor,
    boost_rem_ms: torch.Tensor,
    one_drift: torch.Tensor,
    has_followup_nitro: torch.Tensor,
    gauge_fraction: torch.Tensor,
    *,
    sboost_protect_nitro_ms: float = 250.0,
    sboost_dual_rlink_ms: float = 0.0,
) -> torch.Tensor:
    """Share ps==10 SBoost cancellation semantics across policies and engine adapters."""
    ps = physics_state.float()
    rem = boost_rem_ms.float()
    drift = one_drift.to(device=ps.device, dtype=torch.bool)
    inventory = has_followup_nitro.to(device=ps.device, dtype=torch.bool)
    gauge = gauge_fraction.to(device=ps.device, dtype=torch.float32)
    protect_ms = float(sboost_protect_nitro_ms)
    dual_ms = float(sboost_dual_rlink_ms)

    if dual_ms > 0.0:
        no_inventory_tail_ms = min(protect_ms, 250.0) if protect_ms > 0.0 else 250.0
        handoff = drift & ((inventory & (rem <= dual_ms)) | (rem <= no_inventory_tail_ms))
    else:
        # Legacy mode permits the existing one-drift handoff contract.
        handoff = drift & (inventory | (rem <= 900.0) | (gauge >= 0.55))

    dual_active = ps == 10.0
    protected_before_tail = (~drift) & (rem > protect_ms)
    return dual_active & (protected_before_tail | (drift & ~handoff))


def compute_v22_action_valid_mask(
    obs: torch.Tensor,
    *,
    key_mode: str = "direct",
    num_heads: int = 6,
    sboost_protect_nitro_ms: float = 250.0,
    sboost_dual_rlink_ms: float = 0.0,
    actions: torch.Tensor | None = None,
) -> torch.Tensor:
    """Build the six/eight-head action-validity mask from the macro observation contract."""
    obs_f = obs.float()
    grounded_4w = obs_f[..., 116] > 0.5
    ones = torch.ones_like(grounded_4w, dtype=torch.float32)

    has_nitro = (obs_f[..., 24] > 0.5) | ((obs_f[..., 23] > 0.25) & (obs_f[..., 25] < 0.5))
    ps_is_nitro = obs_f[..., 19] > 0.5
    ps_is_dual = obs_f[..., 20] > 0.5
    can_start_nitro = has_nitro & (~(ps_is_nitro | ps_is_dual))
    can_arm_dual = ps_is_nitro & ((obs_f[..., 90] - 0.8).abs() < 0.06)
    valid_nitro = (grounded_4w & (can_start_nitro | can_arm_dual)).to(dtype=torch.float32)
    valid_exceed = (grounded_4w & (obs_f[..., 30] > 0.5) & (obs_f[..., 93] < 0.5)).to(dtype=torch.float32)

    b50_ready = (obs_f[..., 88] > 0.5) | (obs_f[..., 87] > 0.05)
    start_boost_ready = obs_f[..., 121] > 0.5
    prot_ms = float(sboost_protect_nitro_ms)
    dual_rlink_ms = float(sboost_dual_rlink_ms)
    if prot_ms > 0.0 or dual_rlink_ms > 0.0:
        rem_ms = obs_f[..., 22] * 3000.0
        prot_single = (ps_is_nitro & (rem_ms > prot_ms)) if prot_ms > 0.0 else torch.zeros_like(ps_is_nitro)
        has_followup_nitro = (obs_f[..., 23] >= 0.49) | (obs_f[..., 26] >= 0.95)
        one_drift = (obs_f[..., 123] > 0.5) if obs_f.shape[-1] > 123 else torch.zeros_like(ps_is_dual)
        prot_dual = dual_nitro_sboost_protected(
            ps_is_dual.to(dtype=torch.float32) * 10.0,
            rem_ms,
            one_drift,
            has_followup_nitro,
            obs_f[..., 26],
            sboost_protect_nitro_ms=prot_ms,
            sboost_dual_rlink_ms=dual_rlink_ms,
        )
        b50_allowed = b50_ready & (~(prot_single | prot_dual))
    else:
        b50_allowed = b50_ready
    valid_sboost = (grounded_4w & (b50_allowed | start_boost_ready)).to(dtype=torch.float32)

    heads = [ones, ones, ones, valid_nitro, valid_exceed, valid_sboost]
    if int(num_heads) == 8:
        rdown_phys = (obs_f[..., 13] > 0.5) & (obs_f[..., 11].abs() < 0.98)
        one_drift = (obs_f[..., 123] > 0.5) if obs_f.shape[-1] > 123 else torch.zeros_like(rdown_phys)
        if actions is not None and str(key_mode) == "direct":
            af = actions.float()
            drift_on = (af[..., 2] > 0.5) | one_drift
            valid_rl = (rdown_phys & drift_on).to(dtype=torch.float32)
            rl_active = (af[..., 6] > 0.5) & (rdown_phys & drift_on)
            valid_rr = (rdown_phys & drift_on & (~rl_active)).to(dtype=torch.float32)
            heads.extend((valid_rl, valid_rr))
        else:
            rdown_valid = rdown_phys.to(dtype=torch.float32)
            heads.extend((rdown_valid, rdown_valid))
    elif int(num_heads) > 6:
        heads.extend(ones for _ in range(int(num_heads) - 6))
    return torch.stack(heads, dim=-1)
