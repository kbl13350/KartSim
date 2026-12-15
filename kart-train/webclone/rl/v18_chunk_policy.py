"""V18.0 Action-Chunking (K=4, 32ms) + Causal 1D-Conv Temporal Policy (format: "v18").

Shared PyTorch module for Phase 2 (Off-Policy QR-SAC / IQN), Phase 3 (DAgger / BC),
and Phase 1/3 GPU search solvers (Beam / Go-Explore / Event-CMA-ES), with exact
FP32 parity against TypeScript `live/live-policy.ts` + `live/live-driver.ts`.

Contract (`[contract-v18-p3]`):
- Input: newest-first stacked `obs_v2 (176) x hist_frames (4)` = `704` floats
  `[obs_t, obs_{t-1}, obs_{t-2}, obs_{t-3}]`.
- Temporal encoder: chronological reorder `[t-3, t-2, t-1, t]` -> 2-layer causal
  1D-Conv (`k=2`, `k=3`, `conv_dim=128`, per-step LayerNorm + SiLU) -> final step
  `feat_t [B, 128]`.
- Backbone: `cat([x_cur (176), feat_t (128)]) -> [B, 304]` -> `inProj (304->512)`
  + LayerNorm + SiLU -> `n_blocks=2` Pre-LN SiLU residual blocks (`512->512->512`)
  -> `outNorm (512)`.
- Action-chunk head: `Linear(512 -> K * sum(heads))` -> `[B, K=4, L=14]` for
  `action_mode="joint"` (`heads=[8, 4, 2]`, `sd=3` no-Shift L+R masked to `-1e4`).
- Receding-horizon Temporal Ensembling (`TemporalEnsembleState`, default `decay=0.65`,
  `0.0` = pure `k=0`).
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

V18_FORMAT = "v18"
V18_ARCH = "v18_chunk4"
DEFAULT_OBS_DIM = 176
DEFAULT_HIST_FRAMES = 4
DEFAULT_HIDDEN = 512
DEFAULT_CONV_DIM = 128
DEFAULT_N_BLOCKS = 2
DEFAULT_CHUNK_STEPS = 4
DEFAULT_ENSEMBLE_DECAY = 0.65
DEFAULT_LN_EPS = 1e-5
JOINT_HEADS_4 = (8, 4, 2)
JOINT_HEADS_6 = (8, 6, 2)
FACTORIZED_HEADS = (4, 3, 2, 2, 2)


def _b64_f32(tensor: torch.Tensor) -> str:
    arr = np.ascontiguousarray(tensor.detach().cpu().numpy(), dtype="<f4")
    return base64.b64encode(arr.tobytes()).decode("ascii")


def _from_b64_f32(text: str, shape: tuple[int, ...] | None = None) -> torch.Tensor:
    raw = base64.b64decode(text)
    arr = np.frombuffer(raw, dtype="<f4").copy()
    t = torch.from_numpy(arr)
    return t.view(*shape) if shape is not None else t


def default_heads_for(action_mode: str, heads: list[int] | tuple[int, ...] | None = None) -> tuple[int, ...]:
    if heads is not None:
        h = tuple(int(x) for x in heads)
    elif action_mode == "joint":
        h = JOINT_HEADS_4
    elif action_mode == "factorized":
        h = FACTORIZED_HEADS
    else:
        raise ValueError(f"Unsupported action_mode={action_mode!r}")

    if action_mode == "joint":
        if len(h) != 3 or h[0] != 8 or h[1] not in (4, 6) or h[2] != 2:
            raise ValueError(f"Invalid joint heads={h}; expected (8, 4, 2) or (8, 6, 2)")
    elif action_mode == "factorized":
        if len(h) != 5 or h[0] not in (3, 4) or h[1:] != (3, 2, 2, 2):
            raise ValueError(f"Invalid factorized heads={h}; expected (4, 3, 2, 2, 2) or (3, 3, 2, 2, 2)")
    else:
        raise ValueError(f"Unsupported action_mode={action_mode!r}")
    return h


def encode_5head_to_flat_torch(act_5h: torch.Tensor) -> torch.Tensor:
    """Vectorized torch equivalent of `action-space.ts:encodeAction` (`0..95`)."""
    steer = act_5h[..., 0].to(torch.int64)
    accel = act_5h[..., 1].to(torch.int64)
    drift = act_5h[..., 2].to(torch.int64)
    boost = act_5h[..., 3].to(torch.int64)
    exceed = act_5h[..., 4].to(torch.int64)
    both = steer == 3
    normal = steer + 3 * accel + 9 * drift + 18 * boost + 36 * exceed
    chord = 72 + accel + 3 * drift + 6 * boost + 12 * exceed
    return torch.where(both, chord, normal)


def decode_joint_to_5head_torch(
    sd: torch.Tensor, ab: torch.Tensor, ex: torch.Tensor, *, ab_classes: int = 4
) -> torch.Tensor:
    """Decode joint `[sd, ab, ex]` indices into 5-head `[steer, accel, drift, boost, exceed]`."""
    steer = sd & 3
    drift = sd >> 2
    if ab_classes == 6:
        accel = ab % 3
        boost = torch.div(ab, 3, rounding_mode="floor")
    else:
        accel = ab & 1
        boost = ab >> 1
    return torch.stack((steer, accel, drift, boost, ex), dim=-1).to(torch.int64)


def encode_5head_to_joint_torch(act_5h: torch.Tensor, *, ab_classes: int = 4) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Encode 5-head `[steer, accel, drift, boost, exceed]` into joint `(sd, ab, ex)` targets."""
    steer = act_5h[..., 0].to(torch.int64).clamp(0, 3)
    accel = act_5h[..., 1].to(torch.int64).clamp(0, 2)
    drift = act_5h[..., 2].to(torch.int64).clamp(0, 1)
    boost = act_5h[..., 3].to(torch.int64).clamp(0, 1)
    exceed = act_5h[..., 4].to(torch.int64).clamp(0, 1)
    sd = steer + 4 * drift
    if ab_classes == 6:
        ab = accel + 3 * boost
    else:
        ab = (accel >= 1).to(torch.int64) + 2 * boost
    return sd, ab, exceed


class _PreLNResBlock(nn.Module):
    def __init__(self, hidden: int, ln_eps: float = DEFAULT_LN_EPS):
        super().__init__()
        self.ln = nn.LayerNorm(hidden, eps=ln_eps)
        self.fc1 = nn.Linear(hidden, hidden)
        self.fc2 = nn.Linear(hidden, hidden)

    def forward(self, h: torch.Tensor) -> torch.Tensor:
        return h + self.fc2(F.silu(self.fc1(self.ln(h))))


class TemporalEnsembleState:
    """Receding-horizon exponential temporal ensembling queue for K-step action chunks.

    Exact future-queue formulation (mathematically identical to age-weighted averaging):
    At decision step `t` with chunk prediction `chunk [B, K, L]`:
      1. `sum_buf[:, s] += (decay ** s) * chunk[:, s]`
         `w_buf[:, s]   += (decay ** s)`   for `s = 0..K-1` (`0.0 ** 0 == 1.0`)
      2. `step_logits = sum_buf[:, 0] / w_buf[:, 0]`
      3. Shift queue left by 1 (`buf[:, :-1] = buf[:, 1:]`, `buf[:, -1] = 0`).
    """

    def __init__(
        self,
        batch_size: int,
        chunk_steps: int = DEFAULT_CHUNK_STEPS,
        logits_dim: int = 14,
        decay: float = DEFAULT_ENSEMBLE_DECAY,
        device: str | torch.device = "cpu",
        dtype: torch.dtype = torch.float32,
    ):
        self.batch_size = int(batch_size)
        self.chunk_steps = max(1, int(chunk_steps))
        self.logits_dim = int(logits_dim)
        self.decay = float(decay)
        self.device = torch.device(device)
        self.dtype = dtype

        weights = [1.0 if s == 0 else (self.decay ** s) for s in range(self.chunk_steps)]
        self.step_weights = torch.tensor(weights, device=self.device, dtype=self.dtype)
        self.sum_buf = torch.zeros((self.batch_size, self.chunk_steps, self.logits_dim), device=self.device, dtype=self.dtype)
        self.w_buf = torch.zeros((self.batch_size, self.chunk_steps), device=self.device, dtype=self.dtype)

    def reset(self, mask: torch.Tensor | None = None) -> None:
        if mask is None:
            self.sum_buf.zero_()
            self.w_buf.zero_()
            return
        m = mask.to(device=self.device, dtype=torch.bool).view(-1)
        if m.numel() != self.batch_size:
            raise ValueError(f"Expected reset mask of length {self.batch_size}, got {m.numel()}")
        keep = ~m
        self.sum_buf.mul_(keep.view(-1, 1, 1).to(self.dtype))
        self.w_buf.mul_(keep.view(-1, 1).to(self.dtype))

    @torch.no_grad()
    def update(self, chunk_logits: torch.Tensor) -> torch.Tensor:
        """Ingest `chunk_logits [B, K, L]` and return ensembled `[B, L]` logits for current step."""
        squeeze = False
        if chunk_logits.ndim == 2:
            chunk = chunk_logits.unsqueeze(0)
            squeeze = True
        else:
            chunk = chunk_logits
        if chunk.shape != (self.batch_size, self.chunk_steps, self.logits_dim):
            raise ValueError(
                f"Expected chunk_logits shape {(self.batch_size, self.chunk_steps, self.logits_dim)}, got {tuple(chunk.shape)}"
            )
        c = chunk.to(device=self.device, dtype=self.dtype)
        if self.decay == 0.0 or self.chunk_steps == 1:
            self.sum_buf.zero_()
            self.w_buf.zero_()
            out = c[:, 0, :].clone()
            return out.squeeze(0) if squeeze else out

        w = self.step_weights  # (K,)
        self.sum_buf.add_(c * w.view(1, self.chunk_steps, 1))
        self.w_buf.add_(w.view(1, self.chunk_steps))
        out = self.sum_buf[:, 0, :] / self.w_buf[:, 0].unsqueeze(-1)
        # Shift queue left by 1
        self.sum_buf[:, :-1, :].copy_(self.sum_buf[:, 1:, :].clone())
        self.sum_buf[:, -1, :].zero_()
        self.w_buf[:, :-1].copy_(self.w_buf[:, 1:].clone())
        self.w_buf[:, -1].zero_()
        return out.squeeze(0) if squeeze else out


class V18ChunkPolicy(nn.Module):
    """Causal 1D-Conv + Pre-LN ResMLP-512 Action-Chunking Policy (`format: "v18"`)."""

    def __init__(
        self,
        obs_dim: int = DEFAULT_OBS_DIM,
        hist_frames: int = DEFAULT_HIST_FRAMES,
        hidden: int = DEFAULT_HIDDEN,
        conv_dim: int = DEFAULT_CONV_DIM,
        n_blocks: int = DEFAULT_N_BLOCKS,
        chunk_steps: int = DEFAULT_CHUNK_STEPS,
        action_mode: str = "joint",
        heads: list[int] | tuple[int, ...] | None = None,
        ensemble_decay: float = DEFAULT_ENSEMBLE_DECAY,
        ln_eps: float = DEFAULT_LN_EPS,
        mask_no_shift_lr: bool = True,
        k1: int = 2,
        k2: int = 3,
    ):
        super().__init__()
        self.obs_dim = int(obs_dim)
        self.hist_frames = max(1, int(hist_frames))
        self.input_dim = self.obs_dim * self.hist_frames
        self.hidden = int(hidden)
        self.conv_dim = int(conv_dim)
        self.n_blocks = int(n_blocks)
        self.chunk_steps = max(1, int(chunk_steps))
        self.action_mode = str(action_mode)
        self.heads = default_heads_for(self.action_mode, heads)
        self.logits_per_step = int(sum(self.heads))
        self.ensemble_decay = float(ensemble_decay)
        self.ln_eps = float(ln_eps)
        self.mask_no_shift_lr = bool(mask_no_shift_lr)
        self.k1 = int(k1)
        self.k2 = int(k2)

        # Observation normalizer (compatible with train.py / train_v150_dagger_oracle.py)
        self.register_buffer("obs_mean", torch.zeros(self.input_dim, dtype=torch.float32))
        self.register_buffer("obs_var", torch.ones(self.input_dim, dtype=torch.float32))
        self.register_buffer("obs_count", torch.tensor(1e-4, dtype=torch.float64))
        self._loaded_scale: torch.Tensor | None = None

        # 2-layer causal 1D-Conv temporal encoder over chronological [t-(H-1)..t]
        self.conv1 = nn.Conv1d(self.obs_dim, self.conv_dim, kernel_size=self.k1)
        self.conv1_ln = nn.LayerNorm(self.conv_dim, eps=self.ln_eps)
        self.conv2 = nn.Conv1d(self.conv_dim, self.conv_dim, kernel_size=self.k2)
        self.conv2_ln = nn.LayerNorm(self.conv_dim, eps=self.ln_eps)

        # Pre-LN SiLU ResMLP trunk on cat([x_cur, feat_t])
        self.trunk_in_dim = self.obs_dim + self.conv_dim
        self.in_lin = nn.Linear(self.trunk_in_dim, self.hidden)
        self.in_ln = nn.LayerNorm(self.hidden, eps=self.ln_eps)
        self.blocks = nn.ModuleList([_PreLNResBlock(self.hidden, ln_eps=self.ln_eps) for _ in range(self.n_blocks)])
        self.out_ln = nn.LayerNorm(self.hidden, eps=self.ln_eps)
        self.head = nn.Linear(self.hidden, self.chunk_steps * self.logits_per_step)

        self._init_weights()

    def _init_weights(self) -> None:
        nn.init.orthogonal_(self.conv1.weight, gain=np.sqrt(2.0))
        nn.init.zeros_(self.conv1.bias)
        nn.init.orthogonal_(self.conv2.weight, gain=np.sqrt(2.0))
        nn.init.zeros_(self.conv2.bias)
        nn.init.orthogonal_(self.in_lin.weight, gain=np.sqrt(2.0))
        nn.init.zeros_(self.in_lin.bias)
        for blk in self.blocks:
            nn.init.orthogonal_(blk.fc1.weight, gain=np.sqrt(2.0))
            nn.init.zeros_(blk.fc1.bias)
            nn.init.orthogonal_(blk.fc2.weight, gain=0.5)
            nn.init.zeros_(blk.fc2.bias)
        nn.init.orthogonal_(self.head.weight, gain=0.01)
        nn.init.zeros_(self.head.bias)

    def obs_scale(self) -> torch.Tensor:
        if self._loaded_scale is not None:
            return self._loaded_scale.to(device=self.obs_mean.device, dtype=torch.float32)
        return self.obs_var.float().sqrt() + 1e-6

    def norm(self, obs: torch.Tensor) -> torch.Tensor:
        x = obs.float()
        mean = self.obs_mean.float()
        scale = self.obs_scale()
        if mean.shape[0] == self.obs_dim and x.shape[-1] == self.input_dim:
            mean = mean.repeat(self.hist_frames)
            scale = scale.repeat(self.hist_frames)
        return ((x - mean) / scale).clamp(-8.0, 8.0)

    @torch.no_grad()
    def update_norm(self, obs: torch.Tensor) -> None:
        self._loaded_scale = None
        x = obs.detach().reshape(-1, self.input_dim).to(torch.float64)
        n = float(x.shape[0])
        if n <= 0:
            return
        b_mean = x.mean(dim=0)
        b_var = x.var(dim=0, unbiased=False)
        old_n = float(self.obs_count.item())
        tot = old_n + n
        old_m = self.obs_mean.to(torch.float64)
        old_v = self.obs_var.to(torch.float64)
        delta = b_mean - old_m
        new_m = old_m + delta * (n / tot)
        m_a = old_v * old_n
        m_b = b_var * n
        new_v = (m_a + m_b + delta.square() * (old_n * n / tot)) / tot
        self.obs_mean.copy_(new_m.to(torch.float32))
        self.obs_var.copy_(new_v.clamp_min(1e-6).to(torch.float32))
        self.obs_count.fill_(tot)

    def encode_features_normed(self, x_flat: torch.Tensor) -> torch.Tensor:
        """Encode already-normalized `[B, input_dim]` observations -> `[B, hidden]` post-`out_ln`."""
        B = x_flat.shape[0]
        F_dim = self.obs_dim
        H = self.hist_frames
        x_cur = x_flat[:, :F_dim]
        # Newest-first [t, t-1, ..., t-(H-1)] -> chronological [t-(H-1), ..., t]
        seq = x_flat.view(B, H, F_dim).flip(1)  # [B, H, F]
        # Causal conv1 (left pad k1-1) -> per-step LayerNorm -> SiLU
        u1 = F.conv1d(F.pad(seq.transpose(1, 2), (self.k1 - 1, 0)), self.conv1.weight, self.conv1.bias)
        u1 = F.silu(self.conv1_ln(u1.transpose(1, 2)))  # [B, H, C]
        # Causal conv2 (left pad k2-1) -> per-step LayerNorm -> SiLU -> take causal last step H-1
        u2 = F.conv1d(F.pad(u1.transpose(1, 2), (self.k2 - 1, 0)), self.conv2.weight, self.conv2.bias)
        feat_t = F.silu(self.conv2_ln(u2[:, :, -1]))  # [B, C]
        trunk_in = torch.cat((x_cur, feat_t), dim=-1)  # [B, F + C]
        h = F.silu(self.in_ln(self.in_lin(trunk_in)))
        for blk in self.blocks:
            h = blk(h)
        return self.out_ln(h)

    def encode_features(self, obs: torch.Tensor) -> torch.Tensor:
        """Normalize raw `[B, input_dim]` (or `[input_dim]`) obs and return `[B, hidden]` trunk features."""
        squeeze = obs.ndim == 1
        x_in = obs.unsqueeze(0) if squeeze else obs
        feat = self.encode_features_normed(self.norm(x_in))
        return feat.squeeze(0) if squeeze else feat

    def forward_chunk_logits(
        self,
        obs: torch.Tensor,
        *,
        already_normed: bool = False,
        apply_mask: bool = True,
    ) -> torch.Tensor:
        """Return chunk logits of shape `[B, K, L]` (or `[K, L]` for 1D input)."""
        squeeze = obs.ndim == 1
        x_in = obs.unsqueeze(0) if squeeze else obs
        x_norm = x_in if already_normed else self.norm(x_in)
        feat = self.encode_features_normed(x_norm)
        raw = self.head(feat).view(x_in.shape[0], self.chunk_steps, self.logits_per_step)
        if apply_mask and self.mask_no_shift_lr and self.action_mode == "joint":
            # Mask sd=3 (no-Shift L+R grip-lock) cleanly without mutating autograd input in-place
            mask_col = torch.zeros(self.logits_per_step, device=raw.device, dtype=torch.bool)
            mask_col[3] = True
            raw = raw.masked_fill(mask_col.view(1, 1, -1), -1e4)
        return raw.squeeze(0) if squeeze else raw

    def forward(self, obs: torch.Tensor) -> torch.Tensor:
        return self.forward_chunk_logits(obs)

    def decode_logits_to_5head(
        self, step_logits: torch.Tensor, *, deterministic: bool = True, temperature: float = 1.0
    ) -> torch.Tensor:
        """Decode per-step logits `[..., L]` -> 5-head int64 `[..., 5]`."""
        splits = torch.split(step_logits, self.heads, dim=-1)
        picks = []
        inv_t = 1.0 / max(float(temperature), 1e-6)
        for part in splits:
            if deterministic:
                picks.append(part.argmax(dim=-1))
            else:
                probs = F.softmax(part.float() * inv_t, dim=-1)
                flat_p = probs.reshape(-1, part.shape[-1])
                drawn = torch.multinomial(flat_p, 1).squeeze(-1).view(part.shape[:-1])
                picks.append(drawn)
        if self.action_mode == "joint":
            return decode_joint_to_5head_torch(picks[0], picks[1], picks[2], ab_classes=self.heads[1])
        return torch.stack(picks, dim=-1).to(torch.int64)

    def decode_logits_to_flat(
        self, step_logits: torch.Tensor, *, deterministic: bool = True, temperature: float = 1.0
    ) -> torch.Tensor:
        return encode_5head_to_flat_torch(
            self.decode_logits_to_5head(step_logits, deterministic=deterministic, temperature=temperature)
        )

    @torch.no_grad()
    def act_step(
        self,
        obs: torch.Tensor,
        ensemble: TemporalEnsembleState | None = None,
        *,
        deterministic: bool = True,
        temperature: float = 1.0,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        """Run one receding-horizon decision step.

        Returns `(act_5h, flat_act, step_logits, chunk_logits)`.
        """
        chunk_logits = self.forward_chunk_logits(obs, apply_mask=True)
        if ensemble is not None:
            step_logits = ensemble.update(chunk_logits)
        else:
            step_logits = chunk_logits[..., 0, :]
        act_5h = self.decode_logits_to_5head(step_logits, deterministic=deterministic, temperature=temperature)
        flat_act = encode_5head_to_flat_torch(act_5h)
        return act_5h, flat_act, step_logits, chunk_logits

    def make_ensemble_state(
        self,
        batch_size: int,
        *,
        decay: float | None = None,
        device: str | torch.device | None = None,
        dtype: torch.dtype = torch.float32,
    ) -> TemporalEnsembleState:
        dev = self.obs_mean.device if device is None else torch.device(device)
        dec = self.ensemble_decay if decay is None else float(decay)
        return TemporalEnsembleState(
            batch_size=batch_size,
            chunk_steps=self.chunk_steps,
            logits_dim=self.logits_per_step,
            decay=dec,
            device=dev,
            dtype=dtype,
        )


def export_v18_driver_json(
    model: V18ChunkPolicy,
    out_path: str | os.PathLike | None = None,
    *,
    track: str = "village_R01",
    name: str = "v180_chunk4",
    kart: int = 1587,
    laps: int = 2,
    seconds: float = 92.0,
    tick_ms: int = 8,
    repeat: int = 1,
    source: str = "v180_chunk4",
    finish_drift_guard: bool = False,
    ensemble_decay: float | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialize a `V18ChunkPolicy` to the locked `format: "v18"` driver JSON schema."""
    head_w = model.head.weight.detach().float().cpu().clone()
    head_b = model.head.bias.detach().float().cpu().clone()
    if model.mask_no_shift_lr and model.action_mode == "joint":
        L = model.logits_per_step
        for k in range(model.chunk_steps):
            head_w[k * L + 3].zero_()
            head_b[k * L + 3] = -1e4

    scale = model.obs_scale().detach().float().cpu()
    mean = model.obs_mean.detach().float().cpu()
    blocks_doc = []
    for blk in model.blocks:
        blocks_doc.append({
            "lnW": _b64_f32(blk.ln.weight),
            "lnB": _b64_f32(blk.ln.bias),
            "fc1": {
                "rows": int(blk.fc1.weight.shape[0]),
                "cols": int(blk.fc1.weight.shape[1]),
                "w": _b64_f32(blk.fc1.weight),
                "b": _b64_f32(blk.fc1.bias),
            },
            "fc2": {
                "rows": int(blk.fc2.weight.shape[0]),
                "cols": int(blk.fc2.weight.shape[1]),
                "w": _b64_f32(blk.fc2.weight),
                "b": _b64_f32(blk.fc2.bias),
            },
        })

    doc: dict[str, Any] = {
        "format": V18_FORMAT,
        "track": str(track),
        "name": str(name),
        "kart": int(kart),
        "kartName": "光明骑士 迅" if int(kart) == 1636 else "疾影 迅",
        "laps": int(laps),
        "seconds": round(float(seconds), 3),
        "tickMs": int(tick_ms),
        "repeat": int(repeat),
        "speed": 7,
        "speedVersion": "国服",
        "speedTier": "标准",
        "mode": "个人",
        "booster": 0,
        "finishDriftGuard": bool(finish_drift_guard),
        "obsDim": int(model.obs_dim),
        "histFrames": int(model.hist_frames),
        "arch": V18_ARCH,
        "hidden": int(model.hidden),
        "convDim": int(model.conv_dim),
        "chunkSteps": int(model.chunk_steps),
        "ensembleDecay": float(model.ensemble_decay if ensemble_decay is None else ensemble_decay),
        "actionMode": str(model.action_mode),
        "heads": [int(x) for x in model.heads],
        "lnEps": float(model.ln_eps),
        "source": str(source),
        "mean": _b64_f32(mean),
        "scale": _b64_f32(scale),
        "tconv": {
            "conv1": {
                "outCh": int(model.conv1.weight.shape[0]),
                "inCh": int(model.conv1.weight.shape[1]),
                "kernel": int(model.conv1.weight.shape[2]),
                "w": _b64_f32(model.conv1.weight),
                "b": _b64_f32(model.conv1.bias),
                "lnW": _b64_f32(model.conv1_ln.weight),
                "lnB": _b64_f32(model.conv1_ln.bias),
            },
            "conv2": {
                "outCh": int(model.conv2.weight.shape[0]),
                "inCh": int(model.conv2.weight.shape[1]),
                "kernel": int(model.conv2.weight.shape[2]),
                "w": _b64_f32(model.conv2.weight),
                "b": _b64_f32(model.conv2.bias),
                "lnW": _b64_f32(model.conv2_ln.weight),
                "lnB": _b64_f32(model.conv2_ln.bias),
            },
        },
        "inProj": {
            "rows": int(model.in_lin.weight.shape[0]),
            "cols": int(model.in_lin.weight.shape[1]),
            "w": _b64_f32(model.in_lin.weight),
            "b": _b64_f32(model.in_lin.bias),
            "lnW": _b64_f32(model.in_ln.weight),
            "lnB": _b64_f32(model.in_ln.bias),
        },
        "blocks": blocks_doc,
        "outNorm": {
            "w": _b64_f32(model.out_ln.weight),
            "b": _b64_f32(model.out_ln.bias),
        },
        "head": {
            "rows": int(head_w.shape[0]),
            "cols": int(head_w.shape[1]),
            "w": _b64_f32(head_w),
            "b": _b64_f32(head_b),
        },
    }
    if extra:
        doc.update(extra)

    if out_path is not None:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f"{out.name}.tmp.{os.getpid()}")
        tmp.write_text(json.dumps(doc), encoding="utf-8")
        os.replace(tmp, out)
    return doc


def load_v18_driver_json(path_or_doc: str | os.PathLike | dict[str, Any], device: str | torch.device = "cpu") -> V18ChunkPolicy:
    """Load a `format: "v18"` driver JSON into a `V18ChunkPolicy` with exact weight/scale fidelity."""
    if isinstance(path_or_doc, dict):
        doc = path_or_doc
    else:
        doc = json.loads(Path(path_or_doc).read_text(encoding="utf-8"))
    if doc.get("format") != V18_FORMAT:
        raise ValueError(f"Expected format={V18_FORMAT!r}, got {doc.get('format')!r}")

    obs_dim = int(doc["obsDim"])
    hist_frames = int(doc.get("histFrames", DEFAULT_HIST_FRAMES))
    c1 = doc["tconv"]["conv1"]
    c2 = doc["tconv"]["conv2"]
    in_p = doc["inProj"]
    blocks_doc = doc["blocks"]
    hd = doc["head"]
    hidden = int(in_p["rows"])
    conv_dim = int(c1["outCh"])
    chunk_steps = int(doc.get("chunkSteps", DEFAULT_CHUNK_STEPS))
    action_mode = str(doc.get("actionMode", "joint"))
    heads = [int(x) for x in doc["heads"]]
    ensemble_decay = float(doc.get("ensembleDecay", DEFAULT_ENSEMBLE_DECAY))
    ln_eps = float(doc.get("lnEps", DEFAULT_LN_EPS))

    model = V18ChunkPolicy(
        obs_dim=obs_dim,
        hist_frames=hist_frames,
        hidden=hidden,
        conv_dim=conv_dim,
        n_blocks=len(blocks_doc),
        chunk_steps=chunk_steps,
        action_mode=action_mode,
        heads=heads,
        ensemble_decay=ensemble_decay,
        ln_eps=ln_eps,
        mask_no_shift_lr=(action_mode == "joint"),
        k1=int(c1["kernel"]),
        k2=int(c2["kernel"]),
    )

    with torch.no_grad():
        mean_t = _from_b64_f32(doc["mean"])
        scale_t = _from_b64_f32(doc["scale"])
        if mean_t.numel() == obs_dim:
            mean_t = mean_t.repeat(hist_frames)
            scale_t = scale_t.repeat(hist_frames)
        model.obs_mean.copy_(mean_t)
        model.obs_var.copy_((scale_t - 1e-6).clamp_min(0.0).square())
        model._loaded_scale = scale_t.clone()

        model.conv1.weight.copy_(_from_b64_f32(c1["w"], (c1["outCh"], c1["inCh"], c1["kernel"])))
        model.conv1.bias.copy_(_from_b64_f32(c1["b"], (c1["outCh"],)))
        model.conv1_ln.weight.copy_(_from_b64_f32(c1["lnW"], (c1["outCh"],)))
        model.conv1_ln.bias.copy_(_from_b64_f32(c1["lnB"], (c1["outCh"],)))

        model.conv2.weight.copy_(_from_b64_f32(c2["w"], (c2["outCh"], c2["inCh"], c2["kernel"])))
        model.conv2.bias.copy_(_from_b64_f32(c2["b"], (c2["outCh"],)))
        model.conv2_ln.weight.copy_(_from_b64_f32(c2["lnW"], (c2["outCh"],)))
        model.conv2_ln.bias.copy_(_from_b64_f32(c2["lnB"], (c2["outCh"],)))

        model.in_lin.weight.copy_(_from_b64_f32(in_p["w"], (in_p["rows"], in_p["cols"])))
        model.in_lin.bias.copy_(_from_b64_f32(in_p["b"], (in_p["rows"],)))
        model.in_ln.weight.copy_(_from_b64_f32(in_p["lnW"], (in_p["rows"],)))
        model.in_ln.bias.copy_(_from_b64_f32(in_p["lnB"], (in_p["rows"],)))

        for blk, bdoc in zip(model.blocks, blocks_doc):
            blk.ln.weight.copy_(_from_b64_f32(bdoc["lnW"], (hidden,)))
            blk.ln.bias.copy_(_from_b64_f32(bdoc["lnB"], (hidden,)))
            blk.fc1.weight.copy_(_from_b64_f32(bdoc["fc1"]["w"], (bdoc["fc1"]["rows"], bdoc["fc1"]["cols"])))
            blk.fc1.bias.copy_(_from_b64_f32(bdoc["fc1"]["b"], (bdoc["fc1"]["rows"],)))
            blk.fc2.weight.copy_(_from_b64_f32(bdoc["fc2"]["w"], (bdoc["fc2"]["rows"], bdoc["fc2"]["cols"])))
            blk.fc2.bias.copy_(_from_b64_f32(bdoc["fc2"]["b"], (bdoc["fc2"]["rows"],)))

        if "outNorm" in doc and doc["outNorm"] is not None:
            model.out_ln.weight.copy_(_from_b64_f32(doc["outNorm"]["w"], (hidden,)))
            model.out_ln.bias.copy_(_from_b64_f32(doc["outNorm"]["b"], (hidden,)))

        model.head.weight.copy_(_from_b64_f32(hd["w"], (hd["rows"], hd["cols"])))
        model.head.bias.copy_(_from_b64_f32(hd["b"], (hd["rows"],)))

    model.to(torch.device(device))
    if model._loaded_scale is not None:
        model._loaded_scale = model._loaded_scale.to(torch.device(device))
    model.eval()
    return model
