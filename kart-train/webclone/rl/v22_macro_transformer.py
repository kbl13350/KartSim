"""V22.0 17-Token Macro-Transformer + SimBa Actor-Critic & Strict FP32 Critic.

Implements the locked 122-d / 17-Token V22.0 shared ABI contract:
- ``V22_OBS_DIM = 122`` (float32):
  - ``T0 Kinematics (22-d)``: ``obs[0:13] + obs[38:43] + obs[106:110]``
  - ``T1 Boost & Drift Economy (35-d)``: ``obs[13:33] + obs[86:94] + obs[115:122]``
  - ``T2 Wall & Curb Lidar (12-d)``: ``obs[79:86] + obs[110:115]``
  - ``T3 Previous Action (5-d)``: ``obs[33:38]``
  - ``T4..T15 12 Lookahead Waypoints (12 x 4-d = 48-d)``: ``obs[43:79] (9x4) + obs[94:106] (3x4)``
- ``V22_NUM_HEADS = 6`` independent binary Bernoulli heads:
  ``[L_tog, R_tog, Drift_tog, Nitro, Exceed, SBoost_tap]`` (16ms / 62.5Hz; native ``L+R`` overlap).

Two calibrated architectures for controlled A/B benchmarking:
- ``--arch simba`` (``SimBaActorCritic``): ~4.34M params (default preset).
- ``--arch macro_transformer`` (``MacroTransformerSimBaActorCritic``): ~4.65M params (+7.3% delta):
  16 semantic tokens + learnable ``[STRAT]`` CLS -> 2-layer Pre-LN Transformer (``d=128, h=4``, SDPA)
  -> 32-d strategy vector concatenated with raw normalized 122-d residual (154-d) -> Pre-LN SiLU SimBa
  residual trunk + 6-head Bernoulli Actor + **strict FP32 Critic** (forces ``autocast(enabled=False)``
  and ``float32`` projection internally so bf16 never corrupts 5,500-step long-horizon value estimates).
"""

from __future__ import annotations

import math
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F

# ---------------------------------------------------------------------------
# Locked V22.0 122-d / 17-Token Shared ABI Contract
# ---------------------------------------------------------------------------

V22_OBS_DIM: int = 122
V22_OBS_DIM_WITH_RAW_STEER: int = 123
V22_OBS_DIM_WITH_ONE_DRIFT: int = 124
V22_VALID_OBS_DIMS: tuple[int, ...] = (V22_OBS_DIM, V22_OBS_DIM_WITH_RAW_STEER, V22_OBS_DIM_WITH_ONE_DRIFT)
V22_NUM_HEADS: int = 6
V22_NUM_HEADS_RDOWN: int = 8
V22_NUM_SEMANTIC_TOKENS: int = 16
V22_NUM_TOKENS: int = 17  # 1 learnable [STRAT] CLS + 16 semantic tokens
V22_ACTION_NAMES: tuple[str, ...] = ("left", "right", "drift", "nitro", "exceed", "sboost_tap")
V22_ACTION_NAMES_RDOWN: tuple[str, ...] = ("left", "right", "drift", "nitro", "exceed", "sboost_tap", "rdown_l", "rdown_r")
V22_TOGGLE_ACTION_LABELS: tuple[str, ...] = ("L_tog", "R_tog", "Drift_tog", "Nitro", "Exceed", "SBoost_tap")
V22_HEAD_MODES: tuple[str, ...] = ("independent", "ar6")
V22_LOOKAHEAD_M: tuple[int, ...] = (8, 16, 26, 38, 52, 68, 86, 108, 134, 165, 200, 245)

# Exact index slices covering 0..121 once each with zero overlap and zero gaps
V22_T0_KINEMATICS_SLICES: tuple[tuple[int, int], ...] = ((0, 13), (38, 43), (106, 110))       # 22-d
V22_T1_ECONOMY_SLICES: tuple[tuple[int, int], ...] = ((13, 33), (86, 94), (115, 122))         # 35-d
V22_T2_LIDAR_SLICES: tuple[tuple[int, int], ...] = ((79, 86), (110, 115))                     # 12-d
V22_T3_PREV_ACTION_SLICES: tuple[tuple[int, int], ...] = ((33, 38),)                          # 5-d
V22_WP_FIRST9_SLICE: tuple[int, int] = (43, 79)                                               # 9 x 4 = 36-d
V22_WP_LAST3_SLICE: tuple[int, int] = (94, 106)                                               # 3 x 4 = 12-d

V22_T0_DIM: int = 22
V22_T1_DIM: int = 35
V22_T2_DIM: int = 12
V22_T3_DIM: int = 5
V22_WP_COUNT: int = 12
V22_WP_DIM: int = 4
V22_T0123_DIM: int = V22_T0_DIM + V22_T1_DIM + V22_T2_DIM + V22_T3_DIM  # 74

# Exact 122-element permutation ordering obs into [T0(22) | T1(35) | T2(12) | T3(5) | WP(48)]
V22_TOKEN_PERM_INDICES: tuple[int, ...] = tuple(
    idx
    for sl_group in (
        V22_T0_KINEMATICS_SLICES,
        V22_T1_ECONOMY_SLICES,
        V22_T2_LIDAR_SLICES,
        V22_T3_PREV_ACTION_SLICES,
        (V22_WP_FIRST9_SLICE, V22_WP_LAST3_SLICE),
    )
    for lo, hi in sl_group
    for idx in range(lo, hi)
)

# Exact 123-element permutation appending raw_steer_sign (index 122) to T3: [T0(22) | T1(35) | T2(12) | T3(6) | WP(48)]
V22_TOKEN_PERM_INDICES_123: tuple[int, ...] = tuple(
    idx
    for sl_group in (
        V22_T0_KINEMATICS_SLICES,
        V22_T1_ECONOMY_SLICES,
        V22_T2_LIDAR_SLICES,
        (V22_T3_PREV_ACTION_SLICES[0], (122, 123)),
        (V22_WP_FIRST9_SLICE, V22_WP_LAST3_SLICE),
    )
    for lo, hi in sl_group
    for idx in range(lo, hi)
)

# Exact 124-element permutation appending one_drift (index 123) to T1 and raw_steer_sign (index 122) to T3:
# [T0(22) | T1(36) | T2(12) | T3(6) | WP(48)]
V22_TOKEN_PERM_INDICES_124: tuple[int, ...] = tuple(
    idx
    for sl_group in (
        V22_T0_KINEMATICS_SLICES,
        (*V22_T1_ECONOMY_SLICES, (123, 124)),
        V22_T2_LIDAR_SLICES,
        (V22_T3_PREV_ACTION_SLICES[0], (122, 123)),
        (V22_WP_FIRST9_SLICE, V22_WP_LAST3_SLICE),
    )
    for lo, hi in sl_group
    for idx in range(lo, hi)
)

# Calibrated architecture presets:
# - default: simba ~ 4.34M params, macro_transformer ~ 4.65M params (+7.3%)
# - lite:    simba ~ 1.13M params, macro_transformer ~ 1.22M params (+8.0%)
V22_MODEL_PRESETS: dict[str, dict[str, int]] = {
    "default": {
        "hidden": 512,
        "num_blocks": 2,
        "ffn_mult": 2,
        "d_model": 128,
        "n_heads": 4,
        "tf_layers": 2,
        "tf_ffn_mult": 2,
        "strat_dim": 32,
    },
    "lite": {
        "hidden": 256,
        "num_blocks": 2,
        "ffn_mult": 2,
        "d_model": 64,
        "n_heads": 4,
        "tf_layers": 2,
        "tf_ffn_mult": 2,
        "strat_dim": 32,
    },
}


def _verify_locked_abi() -> None:
    """Assert that semantic token slices partition [0 .. V22_OBS_DIM) exactly once."""
    seen: list[int] = []
    for sl_group in (
        V22_T0_KINEMATICS_SLICES,
        V22_T1_ECONOMY_SLICES,
        V22_T2_LIDAR_SLICES,
        V22_T3_PREV_ACTION_SLICES,
        (V22_WP_FIRST9_SLICE, V22_WP_LAST3_SLICE),
    ):
        for lo, hi in sl_group:
            seen.extend(range(lo, hi))
    assert len(seen) == V22_OBS_DIM and sorted(seen) == list(range(V22_OBS_DIM)), (
        f"V22 ABI partition mismatch: covered {len(seen)} indices"
    )
    assert len(V22_LOOKAHEAD_M) == V22_WP_COUNT
    assert len(V22_ACTION_NAMES) == V22_NUM_HEADS


_verify_locked_abi()


def slice_v22_tokens(
    obs: torch.Tensor,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """Slice ``obs [..., 122]`` into exact V22.0 semantic tokens.

    Returns:
        ``(t0 [..., 22], t1 [..., 35], t2 [..., 12], t3 [..., 5], wp [..., 12, 4])``
    """
    if int(obs.shape[-1]) != V22_OBS_DIM:
        raise ValueError(f"Expected V22 obs dim {V22_OBS_DIM}, got {int(obs.shape[-1])}")
    lead = obs.shape[:-1]
    t0 = torch.cat((obs[..., 0:13], obs[..., 38:43], obs[..., 106:110]), dim=-1)
    t1 = torch.cat((obs[..., 13:33], obs[..., 86:94], obs[..., 115:122]), dim=-1)
    t2 = torch.cat((obs[..., 79:86], obs[..., 110:115]), dim=-1)
    t3 = obs[..., 33:38]
    wp9 = obs[..., 43:79].reshape(*lead, 9, 4)
    wp3 = obs[..., 94:106].reshape(*lead, 3, 4)
    wp = torch.cat((wp9, wp3), dim=-2)
    return t0, t1, t2, t3, wp


def _orthogonal_init(module: nn.Module, gain: float = math.sqrt(2.0)) -> None:
    if isinstance(module, nn.Linear):
        nn.init.orthogonal_(module.weight, gain=gain)
        if module.bias is not None:
            nn.init.zeros_(module.bias)


# ---------------------------------------------------------------------------
# Running Observation Normalizer (Chan's Parallel Variance in FP64 -> FP32)
# ---------------------------------------------------------------------------


class RunningObsNorm(nn.Module):
    """Online Chan's parallel-variance normalizer persisted cleanly in ``state_dict``."""

    def __init__(self, obs_dim: int = V22_OBS_DIM, *, clip: float = 10.0, eps: float = 1e-6) -> None:
        super().__init__()
        self.obs_dim = int(obs_dim)
        self.clip = float(clip)
        self.eps = float(eps)
        self.register_buffer("mean_f64", torch.zeros(self.obs_dim, dtype=torch.float64))
        self.register_buffer("var_f64", torch.ones(self.obs_dim, dtype=torch.float64))
        self.register_buffer("count_f64", torch.tensor(0.0, dtype=torch.float64))
        self.register_buffer("mean_f32", torch.zeros(self.obs_dim, dtype=torch.float32))
        self.register_buffer("inv_std_f32", torch.ones(self.obs_dim, dtype=torch.float32))

    @property
    def mean(self) -> torch.Tensor:
        return self.mean_f64

    @property
    def var(self) -> torch.Tensor:
        return self.var_f64

    @torch.no_grad()
    def _sync_f32(self) -> None:
        self.mean_f32.copy_(self.mean_f64.to(torch.float32))
        inv_std = torch.rsqrt(self.var_f64.clamp_min(self.eps)).to(torch.float32)
        self.inv_std_f32.copy_(inv_std)

    @torch.no_grad()
    def set_stats(self, mean_f64: torch.Tensor, var_f64: torch.Tensor, count: float) -> None:
        self.mean_f64.copy_(mean_f64.to(device=self.mean_f64.device, dtype=torch.float64))
        self.var_f64.copy_(var_f64.to(device=self.var_f64.device, dtype=torch.float64).clamp_min(self.eps))
        self.count_f64.fill_(max(0.0, float(count)))
        self._sync_f32()

    @torch.no_grad()
    def update(self, x: torch.Tensor, *, chunk_rows: int = 4096) -> None:
        """Merge batch ``x [N, obs_dim]`` using chunked zero-sync Chan's parallel variance.

        Processes ``chunk_rows`` rows at a time (default 4096 -> ~4 MB peak FP64 temp buffer
        instead of ~256 MB for 262,144 x 122) with zero host ``.item()`` synchronization while
        preserving exact FP64 Chan precision.
        """
        flat = x.detach().reshape(-1, self.obs_dim)
        total_rows = int(flat.shape[0])
        if total_rows <= 0:
            return
        dev = self.mean_f64.device
        step = max(1, int(chunk_rows))
        n_a = self.count_f64
        mean_a = self.mean_f64
        var_a = self.var_f64
        for start in range(0, total_rows, step):
            chunk = flat[start : start + step].to(device=dev, dtype=torch.float64)
            n_b = float(chunk.shape[0])
            mean_b = chunk.mean(dim=0)
            var_b = chunk.var(dim=0, correction=0)
            tot = n_a + n_b
            delta = mean_b - mean_a
            new_mean = mean_a + delta * (n_b / tot)
            m2 = var_a * n_a + var_b * n_b + delta.square() * (n_a * n_b / tot)
            new_var = (m2 / tot).clamp_min(self.eps)
            is_empty = n_a <= 0.0
            mean_a = torch.where(is_empty, mean_b, new_mean)
            var_a = torch.where(is_empty, var_b.clamp_min(self.eps), new_var)
            n_a = tot
        self.mean_f64.copy_(mean_a)
        self.var_f64.copy_(var_a)
        self.count_f64.copy_(n_a)
        self._sync_f32()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = (x.float() - self.mean_f32) * self.inv_std_f32
        if self.clip > 0.0:
            out = out.clamp(-self.clip, self.clip)
        return out

    def normalize(self, x: torch.Tensor) -> torch.Tensor:
        return self.forward(x)


# ---------------------------------------------------------------------------
# Building Blocks: Pre-LN SiLU SimBa Residual Trunk & Pre-LN Transformer
# ---------------------------------------------------------------------------


class SimBaResidualBlock(nn.Module):
    """Pre-LN + Linear(d, ffn) + SiLU + Linear(ffn, d) residual block (SimBa architecture)."""

    def __init__(self, hidden: int, ffn_dim: int, *, ln_eps: float = 1e-5) -> None:
        super().__init__()
        self.norm = nn.LayerNorm(hidden, eps=ln_eps)
        self.fc1 = nn.Linear(hidden, ffn_dim)
        self.fc2 = nn.Linear(ffn_dim, hidden)
        _orthogonal_init(self.fc1, gain=math.sqrt(2.0))
        _orthogonal_init(self.fc2, gain=math.sqrt(2.0))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + self.fc2(F.silu(self.fc1(self.norm(x))))


class SimBaTrunk(nn.Module):
    """Input projection + stacked Pre-LN SiLU SimBa residual blocks + output LayerNorm."""

    def __init__(
        self,
        in_dim: int,
        hidden: int = 512,
        num_blocks: int = 2,
        ffn_mult: int = 2,
        *,
        ln_eps: float = 1e-5,
    ) -> None:
        super().__init__()
        self.in_dim = int(in_dim)
        self.hidden = int(hidden)
        self.num_blocks = max(1, int(num_blocks))
        ffn_dim = max(hidden, int(hidden * ffn_mult))
        self.in_proj = nn.Linear(self.in_dim, self.hidden)
        _orthogonal_init(self.in_proj, gain=math.sqrt(2.0))
        self.blocks = nn.ModuleList(
            [SimBaResidualBlock(self.hidden, ffn_dim, ln_eps=ln_eps) for _ in range(self.num_blocks)]
        )
        self.out_norm = nn.LayerNorm(self.hidden, eps=ln_eps)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.in_proj(x)
        for blk in self.blocks:
            h = blk(h)
        return self.out_norm(h)


class PreLNTransformerBlock(nn.Module):
    """Pre-LN Multi-Head Self-Attention (``F.scaled_dot_product_attention``) + SiLU FFN."""

    def __init__(
        self,
        d_model: int = 128,
        n_heads: int = 4,
        ffn_mult: int = 2,
        *,
        ln_eps: float = 1e-5,
    ) -> None:
        super().__init__()
        if d_model % n_heads != 0:
            raise ValueError(f"d_model={d_model} must be divisible by n_heads={n_heads}")
        self.d_model = int(d_model)
        self.n_heads = int(n_heads)
        self.head_dim = self.d_model // self.n_heads
        ffn_dim = max(self.d_model, int(self.d_model * ffn_mult))

        self.norm1 = nn.LayerNorm(self.d_model, eps=ln_eps)
        self.qkv = nn.Linear(self.d_model, 3 * self.d_model)
        self.out_proj = nn.Linear(self.d_model, self.d_model)
        self.norm2 = nn.LayerNorm(self.d_model, eps=ln_eps)
        self.fc1 = nn.Linear(self.d_model, ffn_dim)
        self.fc2 = nn.Linear(ffn_dim, self.d_model)

        _orthogonal_init(self.qkv, gain=1.0)
        _orthogonal_init(self.out_proj, gain=1.0)
        _orthogonal_init(self.fc1, gain=math.sqrt(2.0))
        _orthogonal_init(self.fc2, gain=1.0)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        B, S, D = x.shape
        qkv = self.qkv(self.norm1(x)).view(B, S, 3, self.n_heads, self.head_dim)
        q = qkv[:, :, 0].transpose(1, 2)  # [B, H, S, Dh]
        k = qkv[:, :, 1].transpose(1, 2)
        v = qkv[:, :, 2].transpose(1, 2)
        attn = F.scaled_dot_product_attention(q, k, v, is_causal=False)
        attn = attn.transpose(1, 2).contiguous().view(B, S, D)
        x = x + self.out_proj(attn)
        x = x + self.fc2(F.silu(self.fc1(self.norm2(x))))
        return x


class MacroTransformerEncoder(nn.Module):
    """122-d -> 16 Semantic Tokens + ``[STRAT]`` CLS -> 2-Layer Pre-LN Transformer -> 32-d Strategy Vector."""

    def __init__(
        self,
        *,
        obs_dim: int = V22_OBS_DIM,
        d_model: int = 128,
        n_heads: int = 4,
        tf_layers: int = 2,
        tf_ffn_mult: int = 2,
        strat_dim: int = 32,
        ln_eps: float = 1e-5,
    ) -> None:
        super().__init__()
        if int(obs_dim) not in V22_VALID_OBS_DIMS:
            raise ValueError(
                f"MacroTransformerEncoder expects obs_dim in {V22_VALID_OBS_DIMS}, got {obs_dim}"
            )
        self.obs_dim = int(obs_dim)
        self.t1_dim = V22_T1_DIM + (1 if self.obs_dim >= V22_OBS_DIM_WITH_ONE_DRIFT else 0)
        self.t3_dim = V22_T3_DIM + (1 if self.obs_dim >= V22_OBS_DIM_WITH_RAW_STEER else 0)
        self.t0123_dim = V22_T0_DIM + self.t1_dim + V22_T2_DIM + self.t3_dim
        self.d_model = int(d_model)
        self.n_heads = int(n_heads)
        self.tf_layers = max(1, int(tf_layers))
        self.strat_dim = int(strat_dim)

        self.proj_t0 = nn.Linear(V22_T0_DIM, self.d_model)
        self.proj_t1 = nn.Linear(self.t1_dim, self.d_model)
        self.proj_t2 = nn.Linear(V22_T2_DIM, self.d_model)
        self.proj_t3 = nn.Linear(self.t3_dim, self.d_model)
        self.proj_wp = nn.Linear(V22_WP_DIM, self.d_model)

        self.strat_token = nn.Parameter(torch.zeros(1, 1, self.d_model))
        self.pos_embed = nn.Parameter(torch.zeros(1, V22_NUM_TOKENS, self.d_model))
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

        for proj in (self.proj_t0, self.proj_t1, self.proj_t2, self.proj_t3, self.proj_wp):
            _orthogonal_init(proj, gain=1.0)
        _orthogonal_init(self.strat_proj, gain=1.0)

        # Non-persistent permutation index & inference fused-weight cache (ZERO state_dict impact!)
        if self.obs_dim == V22_OBS_DIM_WITH_ONE_DRIFT:
            perm_src = V22_TOKEN_PERM_INDICES_124
        elif self.obs_dim == V22_OBS_DIM_WITH_RAW_STEER:
            perm_src = V22_TOKEN_PERM_INDICES_123
        else:
            perm_src = V22_TOKEN_PERM_INDICES
        self.register_buffer("_perm_idx", torch.tensor(perm_src, dtype=torch.long), persistent=False)
        self._fused_infer_cache: tuple[tuple[Any, ...], torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor] | None = None

    def _get_fused_t0123_infer_params(self) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        """Return cached ``(W_0123 [4D, 74|75], b_0123 [4D], cls_pos [1, 1, D], pos_wp [1, 12, D])`` for no_grad inference."""
        w0, b0 = self.proj_t0.weight, self.proj_t0.bias
        w1, b1 = self.proj_t1.weight, self.proj_t1.bias
        w2, b2 = self.proj_t2.weight, self.proj_t2.bias
        w3, b3 = self.proj_t3.weight, self.proj_t3.bias
        ver_key = (
            w0._version,
            b0._version if b0 is not None else -1,
            w1._version,
            b1._version if b1 is not None else -1,
            w2._version,
            b2._version if b2 is not None else -1,
            w3._version,
            b3._version if b3 is not None else -1,
            self.strat_token._version,
            self.pos_embed._version,
            w0.device,
            w0.dtype,
        )
        cached = self._fused_infer_cache
        if cached is not None and cached[0] == ver_key:
            return cached[1], cached[2], cached[3], cached[4]

        D = self.d_model
        w_fused = torch.zeros((4 * D, self.t0123_dim), device=w0.device, dtype=w0.dtype)
        c0 = V22_T0_DIM
        c1 = c0 + self.t1_dim
        c2 = c1 + V22_T2_DIM
        w_fused[0:D, 0:c0].copy_(w0)
        w_fused[D : 2 * D, c0:c1].copy_(w1)
        w_fused[2 * D : 3 * D, c1:c2].copy_(w2)
        w_fused[3 * D : 4 * D, c2:self.t0123_dim].copy_(w3)

        b_fused = torch.zeros((4 * D,), device=w0.device, dtype=w0.dtype)
        if b0 is not None:
            b_fused[0:D].copy_(b0)
        if b1 is not None:
            b_fused[D : 2 * D].copy_(b1)
        if b2 is not None:
            b_fused[2 * D : 3 * D].copy_(b2)
        if b3 is not None:
            b_fused[3 * D : 4 * D].copy_(b3)
        b_fused.add_(self.pos_embed[0, 1:5, :].reshape(4 * D).to(dtype=w0.dtype))

        cls_pos = (self.strat_token + self.pos_embed[:, 0:1, :]).contiguous()
        pos_wp = self.pos_embed[:, 5:, :].contiguous()
        self._fused_infer_cache = (ver_key, w_fused, b_fused, cls_pos, pos_wp)
        return w_fused, b_fused, cls_pos, pos_wp

    def encode_tokens(self, obs_norm: torch.Tensor) -> torch.Tensor:
        """Build ``[B, 17, d_model]`` token sequence with ``[STRAT]`` CLS at position 0.

        Uses 1 single ``index_select`` permutation (replacing 4 ``torch.cat`` calls), and under
        ``torch.no_grad()`` fuses ``proj_t0..proj_t3`` + ``pos_embed`` into 1 block-diagonal GEMM
        with version-checked caching (100% ``state_dict`` compatible with legacy checkpoints).
        """
        if int(obs_norm.shape[-1]) != self.obs_dim:
            raise ValueError(f"Expected V22 obs dim {self.obs_dim}, got {int(obs_norm.shape[-1])}")
        B = int(obs_norm.shape[0])
        perm = obs_norm.index_select(-1, self._perm_idx)
        is_compiling = bool(getattr(getattr(torch, "compiler", None), "is_compiling", lambda: False)())
        if (not torch.is_grad_enabled()) and (not is_compiling):
            w_fused, b_fused, cls_pos, pos_wp = self._get_fused_t0123_infer_params()
            tok0123 = F.linear(perm[:, :self.t0123_dim], w_fused, b_fused).view(B, 4, self.d_model)
            wp = perm[:, self.t0123_dim:].reshape(B, V22_WP_COUNT, V22_WP_DIM)
            tok_wp = self.proj_wp(wp) + pos_wp
            cls = cls_pos.expand(B, 1, self.d_model)
            return torch.cat((cls, tok0123, tok_wp), dim=1)

        t0, t1, t2, t3, wp_flat = perm.split(
            (V22_T0_DIM, self.t1_dim, V22_T2_DIM, self.t3_dim, V22_WP_COUNT * V22_WP_DIM),
            dim=-1,
        )
        tok0 = self.proj_t0(t0).unsqueeze(1)  # [B, 1, D]
        tok1 = self.proj_t1(t1).unsqueeze(1)  # [B, 1, D]
        tok2 = self.proj_t2(t2).unsqueeze(1)  # [B, 1, D]
        tok3 = self.proj_t3(t3).unsqueeze(1)  # [B, 1, D]
        tok_wp = self.proj_wp(wp_flat.reshape(B, V22_WP_COUNT, V22_WP_DIM))  # [B, 12, D]
        cls = self.strat_token.expand(B, 1, self.d_model)
        seq = torch.cat((cls, tok0, tok1, tok2, tok3, tok_wp), dim=1)  # [B, 17, D]
        return seq + self.pos_embed

    def forward(self, obs_norm: torch.Tensor) -> torch.Tensor:
        h = self.encode_tokens(obs_norm)
        for blk in self.blocks:
            h = blk(h)
        h = self.out_norm(h)
        return self.strat_proj(h[:, 0, :])  # [B, strat_dim]


# ---------------------------------------------------------------------------
# Lightweight 6-Step Causal Autoregressive Head (V22.8 optional --head-mode ar6)
# ---------------------------------------------------------------------------


class Autoregressive6Head(nn.Module):
    """Lightweight 6-step causal autoregressive binary head over ``[L, R, Drift, Nitro, Exceed, SBoost_tap]``.

    Models the joint distribution ``pi(a_0..a_5 | s) = prod_k pi_k(a_k | s, a_{<k})`` so the policy
    natively captures state-dependent action couplings such as ``L+R+Drift`` overlaps and
    ``Drift release -> SBoost_tap`` sequences.
    """

    def __init__(
        self,
        hidden: int,
        num_heads: int = V22_NUM_HEADS,
        *,
        ar_hidden: int = 64,
    ) -> None:
        super().__init__()
        self.hidden = int(hidden)
        self.num_heads = int(num_heads)
        self.ar_hidden = max(16, int(ar_hidden))

        self.base_head = nn.Linear(self.hidden, self.num_heads)
        self.ctx_proj = nn.Linear(self.hidden, self.ar_hidden)
        self.act_in = nn.Linear(self.num_heads, self.ar_hidden, bias=False)
        self.head_embed = nn.Parameter(torch.zeros(1, self.num_heads, self.ar_hidden))
        self.ar_out = nn.Linear(self.ar_hidden, 1)

        _orthogonal_init(self.base_head, gain=0.01)
        _orthogonal_init(self.ctx_proj, gain=math.sqrt(2.0))
        _orthogonal_init(self.act_in, gain=1.0)
        nn.init.normal_(self.head_embed, std=0.02)
        _orthogonal_init(self.ar_out, gain=0.01)

        causal_mask = torch.tril(torch.ones((self.num_heads, self.num_heads), dtype=torch.float32), diagonal=-1)
        self.register_buffer("_causal_mask", causal_mask, persistent=False)

    def forward_given_actions(
        self,
        h_a: torch.Tensor,
        actions: torch.Tensor,
        *,
        valid_mask: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """Teacher-forced conditional logits ``[B, H]`` in strict FP32 (single vectorized pass).

        When ``valid_mask`` is supplied, zeroes out invalid upstream action bits (``af * valid_mask``)
        before projecting into causal ``act_ctx`` so invalid No-Op heads never pollute downstream heads.
        """
        dev_type = h_a.device.type
        with torch.amp.autocast(device_type=dev_type, enabled=False):
            hf = h_a.float()
            af = actions.float()
            if valid_mask is not None:
                af = af * valid_mask.to(device=af.device, dtype=torch.float32)
            base = self.base_head(hf)  # [B, H]
            ctx = self.ctx_proj(hf).unsqueeze(1)  # [B, 1, C]
            # masked_a[b, k, j] = a[b, j] if j < k else 0.0 (strictly causal)
            masked_a = af.unsqueeze(1) * self._causal_mask.unsqueeze(0)  # [B, H, H]
            h_ar = F.silu(ctx + self.act_in(masked_a) + self.head_embed)  # [B, H, C]
            delta = self.ar_out(h_ar).squeeze(-1)  # [B, H]
            return base + delta

    def sample(
        self,
        h_a: torch.Tensor,
        *,
        deterministic: bool = False,
        logit_clamp: float = 12.0,
        temperature: float | torch.Tensor = 1.0,
        valid_mask: torch.Tensor | None = None,
        causal_rdown_gate: bool = True,
        physical_drift: torch.Tensor | None = None,
        one_drift: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        """Sequential causal sampling returning ``(actions_f32 [B,H], log_prob [B], head_ent [B,H], logits_f32 [B,H])``.

        When ``valid_mask`` (shape ``[B, H]``) is supplied:
          - For ``k == 6`` (``RDown_L``) under ``causal_rdown_gate=True``: gates by physical drift and ``(a_2 > 0.5 | one_drift)``.
          - For ``k == 7`` (``RDown_R``) under ``causal_rdown_gate=True``: uses the same gate and requires ``a_6 < 0.5``.
          - Whenever ``vm_k == 0``: forces ``a_k = 0.0`` (preventing downstream ``act_ctx`` pollution) and
            zeroes both ``logp_k`` and ``ent_k`` (100% pure-tensor, ``torch.compile``-safe).
        """
        dev_type = h_a.device.type
        with torch.amp.autocast(device_type=dev_type, enabled=False):
            hf = h_a.float()
            bsz = int(hf.shape[0])
            base = self.base_head(hf)  # [B, H]
            ctx = self.ctx_proj(hf)  # [B, C]
            act_ctx = torch.zeros((bsz, self.ar_hidden), device=hf.device, dtype=torch.float32)

            temp_vec: torch.Tensor | None = None
            det_rows: torch.Tensor | None = None
            safe_temp_vec: torch.Tensor | None = None
            if not deterministic:
                if isinstance(temperature, torch.Tensor):
                    temp_vec = temperature.to(device=hf.device, dtype=torch.float32).reshape(bsz)
                    det_rows = temp_vec <= 0.0
                    safe_temp_vec = torch.where(det_rows, torch.ones_like(temp_vec), temp_vec)
                elif float(temperature) <= 0.0:
                    deterministic = True
                elif float(temperature) != 1.0:
                    safe_temp_vec = torch.full((bsz,), float(temperature), device=hf.device, dtype=torch.float32)
                    det_rows = torch.zeros((bsz,), device=hf.device, dtype=torch.bool)

            vm_f = valid_mask.to(device=hf.device, dtype=torch.float32) if valid_mask is not None else None
            use_rdown_gate = bool(causal_rdown_gate) and (self.num_heads >= V22_NUM_HEADS_RDOWN)

            acts: list[torch.Tensor] = []
            logits_list: list[torch.Tensor] = []
            logp_sum = torch.zeros((bsz,), device=hf.device, dtype=torch.float32)
            head_ents: list[torch.Tensor] = []

            w_act = self.act_in.weight  # [C, H]
            clamp_val = float(logit_clamp)

            for k in range(self.num_heads):
                h_k = F.silu(ctx + act_ctx + self.head_embed[:, k, :])  # [B, C]
                logit_k = base[:, k] + self.ar_out(h_k).squeeze(-1)  # [B]
                if clamp_val > 0.0:
                    logit_k = logit_k.clamp(-clamp_val, clamp_val)
                probs_k = torch.sigmoid(logit_k)
                if deterministic:
                    a_k = (logit_k > 0.0).to(torch.float32)
                elif safe_temp_vec is not None and det_rows is not None:
                    probs_samp = torch.sigmoid(logit_k / safe_temp_vec)
                    a_samp = torch.bernoulli(probs_samp)
                    a_det = (logit_k > 0.0).to(torch.float32)
                    a_k = torch.where(det_rows, a_det, a_samp)
                else:
                    a_k = torch.bernoulli(probs_k)
                log_p1 = F.logsigmoid(logit_k)
                log_p0 = F.logsigmoid(-logit_k)
                # Physical causality is independent of the optional entropy/action mask.
                # RDown is legal only while drifting; the right side is exclusive with left.
                causal_valid = torch.ones((bsz,), device=hf.device, dtype=torch.float32)
                if use_rdown_gate and k == 6:
                    drift_ok = (physical_drift > 0.5) if physical_drift is not None else torch.ones((bsz,), device=hf.device, dtype=torch.bool)
                    one_drift_ok = (one_drift > 0.5) if one_drift is not None else torch.zeros_like(drift_ok)
                    causal_valid = (drift_ok & ((acts[2] > 0.5) | one_drift_ok)).to(torch.float32)
                elif use_rdown_gate and k == 7:
                    drift_base = (physical_drift > 0.5) if physical_drift is not None else torch.ones((bsz,), device=hf.device, dtype=torch.bool)
                    one_drift_ok = (one_drift > 0.5) if one_drift is not None else torch.zeros_like(drift_base)
                    drift_ok = drift_base & ((acts[2] > 0.5) | one_drift_ok)
                    causal_valid = (drift_ok & (acts[6] < 0.5)).to(torch.float32)
                vm_k = causal_valid
                if vm_f is not None:
                    vm_k = vm_k * vm_f[:, k]
                if vm_f is not None or (use_rdown_gate and k >= 6):
                    a_k = a_k * vm_k
                    logp_k = (a_k * log_p1 + (1.0 - a_k) * log_p0) * vm_k
                    ent_k = -(probs_k * log_p1 + (1.0 - probs_k) * log_p0) * vm_k
                else:
                    a_k = a_k * causal_valid
                    logp_k = a_k * log_p1 + (1.0 - a_k) * log_p0
                    ent_k = -(probs_k * log_p1 + (1.0 - probs_k) * log_p0)

                acts.append(a_k)
                logits_list.append(logit_k)
                logp_sum = logp_sum + logp_k
                head_ents.append(ent_k)
                if k + 1 < self.num_heads:
                    act_ctx = act_ctx + a_k.unsqueeze(-1) * w_act[:, k].unsqueeze(0)

            actions_f = torch.stack(acts, dim=-1)  # [B, H]
            logits_f = torch.stack(logits_list, dim=-1)  # [B, H]
            head_ent = torch.stack(head_ents, dim=-1)  # [B, H]
            return actions_f, logp_sum, head_ent, logits_f


# ---------------------------------------------------------------------------
# Base 6-Head Independent / AR6 Bernoulli Actor-Critic (Strict FP32 Critic)
# ---------------------------------------------------------------------------


def _is_autocast_active(dev_type: str) -> bool:
    if hasattr(torch, "is_autocast_enabled"):
        try:
            return bool(torch.is_autocast_enabled(dev_type))
        except TypeError:
            if dev_type == "cpu" and hasattr(torch, "is_autocast_cpu_enabled"):
                return bool(torch.is_autocast_cpu_enabled())
            return bool(torch.is_autocast_enabled())
    return False


def bernoulli_log_prob_and_entropy(
    logits: torch.Tensor,
    actions: torch.Tensor,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Exact strict-FP32 6-head independent Bernoulli ``(log_prob [B], total_ent [B])``."""
    lf = logits.float()
    af = actions.float()
    log_p_head = -F.binary_cross_entropy_with_logits(lf, af, reduction="none")
    log_prob = log_p_head.sum(dim=-1)
    probs = torch.sigmoid(lf)
    log_p1 = F.logsigmoid(lf)
    log_p0 = F.logsigmoid(-lf)
    total_ent = -(probs * log_p1 + (1.0 - probs) * log_p0).sum(dim=-1)
    return log_prob, total_ent


class _BaseV22ActorCritic(nn.Module):
    """Shared 6-head independent Bernoulli policy + strict FP32 value API."""

    arch_name: str = "base"

    def __init__(
        self,
        *,
        obs_dim: int = V22_OBS_DIM,
        num_heads: int = V22_NUM_HEADS,
        logit_clamp: float = 12.0,
        obs_norm_clip: float = 10.0,
        use_obs_norm: bool = True,
        head_mode: str = "independent",
        ar_hidden: int = 64,
        aux_phys_coef: float = 0.0,
        kart_profile_cond: bool = False,
    ) -> None:
        super().__init__()
        hm = str(head_mode or "independent").strip().lower()
        if hm not in V22_HEAD_MODES:
            raise ValueError(f"Unsupported head_mode={head_mode!r}; expected one of {V22_HEAD_MODES}")
        self.obs_dim = int(obs_dim)
        self.num_heads = int(num_heads)
        self.logit_clamp = float(logit_clamp)
        self.use_obs_norm = bool(use_obs_norm)
        self.head_mode = hm
        self.ar_hidden = int(ar_hidden)
        self.aux_phys_coef = float(aux_phys_coef)
        self.kart_profile_cond = bool(kart_profile_cond)
        self.obs_norm = RunningObsNorm(self.obs_dim, clip=obs_norm_clip)

    @torch.no_grad()
    def update_obs_norm(self, x: torch.Tensor) -> None:
        if self.use_obs_norm:
            self.obs_norm.update(x)

    def _norm_obs(self, obs: torch.Tensor) -> torch.Tensor:
        return self.obs_norm(obs) if self.use_obs_norm else obs.float()

    def _forward_actor_features_and_value(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        raise NotImplementedError

    def _forward_actor_features_only(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
    ) -> torch.Tensor:
        raise NotImplementedError

    def aux_phys_predict(self, obs: torch.Tensor, *, use_bf16: bool = False) -> torch.Tensor | None:
        """Optional zero-impact physics targets: remaining lap time, next boost window, charge delta."""
        head = getattr(self, "aux_phys_head", None)
        if head is None:
            return None
        h = self._forward_actor_features_only(self._norm_obs(obs), use_bf16=use_bf16)
        return head(h.float())

    def kart_profile_offset(self, profile: torch.Tensor) -> torch.Tensor | None:
        """Return the optional profile embedding; zero initialization guarantees no cold-start offset."""
        proj = getattr(self, "profile_cond_proj", None)
        if proj is None:
            return None
        return proj(profile.float().reshape(-1, 1))

    def _logits_from_actor_features(
        self,
        h_a: torch.Tensor,
        actions: torch.Tensor | None = None,
        *,
        valid_mask: torch.Tensor | None = None,
    ) -> torch.Tensor:
        if self.head_mode == "ar6":
            ar_head: Autoregressive6Head = getattr(self, "actor_ar_head")
            if actions is None:
                actions = torch.zeros((h_a.shape[0], self.num_heads), device=h_a.device, dtype=torch.float32)
            return ar_head.forward_given_actions(h_a, actions, valid_mask=valid_mask)
        actor_head: nn.Linear = getattr(self, "actor_head")
        return actor_head(h_a)

    def _forward_logits_and_value(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
        actions: torch.Tensor | None = None,
        valid_mask: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        h_a, val_f32 = self._forward_actor_features_and_value(obs_norm, use_bf16=use_bf16)
        return self._logits_from_actor_features(h_a, actions=actions, valid_mask=valid_mask), val_f32

    def _forward_logits_only(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
        actions: torch.Tensor | None = None,
        valid_mask: torch.Tensor | None = None,
    ) -> torch.Tensor:
        h_a = self._forward_actor_features_only(obs_norm, use_bf16=use_bf16)
        return self._logits_from_actor_features(h_a, actions=actions, valid_mask=valid_mask)

    def _forward_value_only(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
    ) -> torch.Tensor:
        raise NotImplementedError

    def _clamp_logits(self, logits: torch.Tensor) -> torch.Tensor:
        lf = logits.float()
        if self.logit_clamp > 0.0:
            lf = lf.clamp(-self.logit_clamp, self.logit_clamp)
        return lf

    @staticmethod
    def bernoulli_log_prob_and_entropy(
        logits_f32: torch.Tensor,
        actions: torch.Tensor,
        *,
        valid_mask: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Exact FP32 multi-head Bernoulli ``(log_prob [B], total_ent [B], head_ent [B, H])`` with optional action mask."""
        act_f = actions.float()
        # Numerically stable binary cross-entropy: log p(a|l) = -softplus(l) + a * l
        log_p_head = -F.binary_cross_entropy_with_logits(logits_f32, act_f, reduction="none")
        probs = torch.sigmoid(logits_f32)
        log_p1 = F.logsigmoid(logits_f32)
        log_p0 = F.logsigmoid(-logits_f32)
        head_ent = -(probs * log_p1 + (1.0 - probs) * log_p0)
        if valid_mask is not None:
            vm = valid_mask.to(device=logits_f32.device, dtype=torch.float32)
            log_p_head = log_p_head * vm
            head_ent = head_ent * vm
        log_prob = log_p_head.sum(dim=-1)
        total_ent = head_ent.sum(dim=-1)
        return log_prob, total_ent, head_ent

    def forward(
        self,
        obs: torch.Tensor,
        *,
        use_bf16: bool = False,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        obs_n = self._norm_obs(obs)
        logits, val_f32 = self._forward_logits_and_value(obs_n, use_bf16=use_bf16)
        return self._clamp_logits(logits), val_f32

    def forward_actor_only(
        self,
        obs: torch.Tensor,
        actions: torch.Tensor | None = None,
        *,
        use_bf16: bool = False,
        valid_mask: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """Actor-only forward pass returning clamped FP32 logits ``[B, H]`` (skips FP32 Critic trunk)."""
        obs_n = self._norm_obs(obs)
        logits = self._forward_logits_only(obs_n, use_bf16=use_bf16, actions=actions, valid_mask=valid_mask)
        return self._clamp_logits(logits)

    def sample_actions_and_logp(
        self,
        obs: torch.Tensor,
        *,
        deterministic: bool = False,
        use_bf16: bool = False,
        temperature: float | torch.Tensor = 1.0,
        valid_mask: torch.Tensor | None = None,
        causal_rdown_gate: bool = True,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        """Actor-only action sampling returning ``(act_f32 [B,H], log_prob [B], head_ent [B,H], logits_f32 [B,H])``."""
        obs_n = self._norm_obs(obs)
        if self.head_mode == "ar6":
            h_a = self._forward_actor_features_only(obs_n, use_bf16=use_bf16)
            ar_head: Autoregressive6Head = getattr(self, "actor_ar_head")
            return ar_head.sample(
                h_a,
                deterministic=deterministic,
                logit_clamp=self.logit_clamp,
                temperature=temperature,
                valid_mask=valid_mask,
                causal_rdown_gate=causal_rdown_gate,
                physical_drift=(obs[..., 13] if obs.shape[-1] > 13 else None),
                one_drift=(obs[..., 123] if obs.shape[-1] > 123 else None),
            )
        logits_f32 = self._clamp_logits(self._forward_logits_only(obs_n, use_bf16=use_bf16))
        if deterministic:
            act_f = (logits_f32 > 0.0).to(torch.float32)
        elif isinstance(temperature, torch.Tensor):
            t_col = temperature.to(device=logits_f32.device, dtype=torch.float32).reshape(logits_f32.shape[0], 1)
            det_m = t_col <= 0.0
            safe_t = torch.where(det_m, torch.ones_like(t_col), t_col)
            act_s = torch.bernoulli(torch.sigmoid(logits_f32 / safe_t))
            act_d = (logits_f32 > 0.0).to(torch.float32)
            act_f = torch.where(det_m, act_d, act_s)
        elif float(temperature) <= 0.0:
            act_f = (logits_f32 > 0.0).to(torch.float32)
        elif float(temperature) != 1.0:
            act_f = torch.bernoulli(torch.sigmoid(logits_f32 / float(temperature)))
        else:
            act_f = torch.bernoulli(torch.sigmoid(logits_f32))
        eff_vm: torch.Tensor | None = None
        if bool(causal_rdown_gate) and self.num_heads >= V22_NUM_HEADS_RDOWN:
            physical_drift = (obs[..., 13] > 0.5) if obs.shape[-1] > 13 else torch.ones_like(act_f[:, 2], dtype=torch.bool)
            one_drift = (obs[..., 123] > 0.5) if obs.shape[-1] > 123 else torch.zeros_like(physical_drift)
            drift_on = (physical_drift & ((act_f[:, 2] > 0.5) | one_drift)).to(torch.float32)
            vm6 = drift_on
            a6 = act_f[:, 6] * vm6
            vm7 = drift_on * (a6 < 0.5).to(torch.float32)
            eff_vm = torch.cat((torch.ones_like(act_f[:, :6]), vm6.unsqueeze(-1), vm7.unsqueeze(-1)), dim=-1)
        if valid_mask is not None:
            vm_valid = valid_mask.to(device=logits_f32.device, dtype=torch.float32)
            eff_vm = vm_valid if eff_vm is None else eff_vm * vm_valid
            act_f = act_f * eff_vm
        log_prob, _, head_ent = self.bernoulli_log_prob_and_entropy(logits_f32, act_f, valid_mask=eff_vm)
        return act_f, log_prob, head_ent, logits_f32

    def forward_critic_only(
        self,
        obs: torch.Tensor,
        *,
        use_bf16: bool = False,
    ) -> torch.Tensor:
        """Strict FP32 Critic-only forward pass returning ``[B]`` (guaranteed ``torch.float32``)."""
        obs_n = self._norm_obs(obs)
        return self._forward_value_only(obs_n, use_bf16=use_bf16)

    def value(self, obs: torch.Tensor, *, use_bf16: bool = False) -> torch.Tensor:
        """Strictly FP32 value estimate ``[B]`` (guaranteed ``torch.float32`` even under outer bf16 autocast)."""
        return self.forward_critic_only(obs, use_bf16=use_bf16)

    @torch.no_grad()
    def act(
        self,
        obs: torch.Tensor,
        *,
        deterministic: bool = False,
        use_bf16: bool = False,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        """Sample or argmax 6-head binary actions: returns ``(act_u8 [B,6], log_prob [B], val_f32 [B], head_ent [B,6])``."""
        if self.head_mode == "ar6":
            obs_n = self._norm_obs(obs)
            h_a, val_f32 = self._forward_actor_features_and_value(obs_n, use_bf16=use_bf16)
            ar_head: Autoregressive6Head = getattr(self, "actor_ar_head")
            act_f, log_prob, head_ent, _ = ar_head.sample(
                h_a,
                deterministic=deterministic,
                logit_clamp=self.logit_clamp,
                physical_drift=(obs[..., 13] if obs.shape[-1] > 13 else None),
                one_drift=(obs[..., 123] if obs.shape[-1] > 123 else None),
            )
            return act_f.to(torch.uint8), log_prob, val_f32, head_ent
        logits_f32, val_f32 = self.forward(obs, use_bf16=use_bf16)
        probs = torch.sigmoid(logits_f32)
        if deterministic:
            act_f = (logits_f32 > 0.0).to(torch.float32)
        else:
            act_f = torch.bernoulli(probs)
        log_prob, _, head_ent = self.bernoulli_log_prob_and_entropy(logits_f32, act_f)
        return act_f.to(torch.uint8), log_prob, val_f32, head_ent

    def evaluate_actions(
        self,
        obs: torch.Tensor,
        actions: torch.Tensor,
        *,
        use_bf16: bool = False,
        valid_mask: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        """Evaluate ``(log_prob [B], total_ent [B], val_f32 [B], head_ent [B,H], logits_f32 [B,H])`` with optional causal mask."""
        eff_actions = (
            actions.float() * valid_mask.to(device=actions.device, dtype=torch.float32)
            if valid_mask is not None
            else actions
        )
        effective_mask = valid_mask
        if self.num_heads >= V22_NUM_HEADS_RDOWN:
            # Caller passes sampled actions here; enforce the same physical causal support
            # in policy evaluation when entropy masking is disabled.
            physical_drift = (obs[..., 13] > 0.5) if obs.shape[-1] > 13 else torch.ones_like(eff_actions[..., 2], dtype=torch.bool)
            one_drift = (obs[..., 123] > 0.5) if obs.shape[-1] > 123 else torch.zeros_like(physical_drift)
            drift = physical_drift & ((eff_actions[..., 2] > 0.5) | one_drift)
            eff_actions = eff_actions.clone()
            mask = torch.ones_like(eff_actions, dtype=torch.float32) if valid_mask is None else valid_mask.to(device=eff_actions.device, dtype=torch.float32).clone()
            mask[..., 6] = mask[..., 6] * drift.to(mask.dtype)
            eff_actions[..., 6] = eff_actions[..., 6] * mask[..., 6]
            mask[..., 7] = mask[..., 7] * (drift & (eff_actions[..., 6] < 0.5)).to(mask.dtype)
            eff_actions[..., 7] = eff_actions[..., 7] * mask[..., 7]
            effective_mask = mask
        if self.head_mode == "ar6":
            obs_n = self._norm_obs(obs)
            logits_raw, val_f32 = self._forward_logits_and_value(
                obs_n, use_bf16=use_bf16, actions=eff_actions, valid_mask=effective_mask
            )
            logits_f32 = self._clamp_logits(logits_raw)
        else:
            logits_f32, val_f32 = self.forward(obs, use_bf16=use_bf16)
        log_prob, total_ent, head_ent = self.bernoulli_log_prob_and_entropy(
            logits_f32, eff_actions, valid_mask=effective_mask
        )
        return log_prob, total_ent, val_f32, head_ent, logits_f32

    def parameter_count(self) -> int:
        return sum(int(p.numel()) for p in self.parameters())


class SimBaActorCritic(_BaseV22ActorCritic):
    """``--arch simba`` baseline (~4.34M params at default preset) with strict FP32 Critic."""

    arch_name: str = "simba"

    def __init__(
        self,
        *,
        obs_dim: int = V22_OBS_DIM,
        num_heads: int = V22_NUM_HEADS,
        hidden: int = 512,
        num_blocks: int = 2,
        ffn_mult: int = 2,
        logit_clamp: float = 12.0,
        obs_norm_clip: float = 10.0,
        use_obs_norm: bool = True,
        head_mode: str = "independent",
        ar_hidden: int = 64,
        aux_phys_coef: float = 0.0,
        kart_profile_cond: bool = False,
    ) -> None:
        super().__init__(
            obs_dim=obs_dim,
            num_heads=num_heads,
            logit_clamp=logit_clamp,
            obs_norm_clip=obs_norm_clip,
            use_obs_norm=use_obs_norm,
            head_mode=head_mode,
            ar_hidden=ar_hidden,
            aux_phys_coef=aux_phys_coef,
            kart_profile_cond=kart_profile_cond,
        )
        self.hidden = int(hidden)
        self.num_blocks = int(num_blocks)
        self.ffn_mult = int(ffn_mult)

        self.actor_trunk = SimBaTrunk(self.obs_dim, hidden=self.hidden, num_blocks=self.num_blocks, ffn_mult=self.ffn_mult)
        if self.head_mode == "ar6":
            self.actor_ar_head = Autoregressive6Head(self.hidden, self.num_heads, ar_hidden=self.ar_hidden)
        else:
            self.actor_head = nn.Linear(self.hidden, self.num_heads)
            _orthogonal_init(self.actor_head, gain=0.01)

        # Separate strict FP32 Critic trunk + scalar value head
        self.critic_trunk = SimBaTrunk(self.obs_dim, hidden=self.hidden, num_blocks=self.num_blocks, ffn_mult=self.ffn_mult)
        self.critic_head = nn.Linear(self.hidden, 1)
        _orthogonal_init(self.critic_head, gain=1.0)
        if self.aux_phys_coef != 0.0:
            self.aux_phys_head = nn.Linear(self.hidden, 3)
        if self.kart_profile_cond:
            self.profile_cond_proj = nn.Linear(1, self.hidden)
            nn.init.zeros_(self.profile_cond_proj.weight)
            nn.init.zeros_(self.profile_cond_proj.bias)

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
            h_a = self.actor_trunk(obs_norm)
        val_f32 = self._critic_fp32(obs_norm)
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
            return self.actor_trunk(obs_norm)

    def _forward_logits_and_value(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
        actions: torch.Tensor | None = None,
        valid_mask: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        dev_type = obs_norm.device.type
        amp_on = bool((use_bf16 or _is_autocast_active(dev_type)) and (dev_type == "cuda" or dev_type == "cpu"))
        with torch.amp.autocast(device_type=dev_type, dtype=torch.bfloat16, enabled=amp_on):
            h_a = self.actor_trunk(obs_norm)
            logits = self._logits_from_actor_features(h_a, actions=actions, valid_mask=valid_mask)
        val_f32 = self._critic_fp32(obs_norm)
        return logits, val_f32

    def _forward_logits_only(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
        actions: torch.Tensor | None = None,
        valid_mask: torch.Tensor | None = None,
    ) -> torch.Tensor:
        dev_type = obs_norm.device.type
        amp_on = bool((use_bf16 or _is_autocast_active(dev_type)) and (dev_type == "cuda" or dev_type == "cpu"))
        with torch.amp.autocast(device_type=dev_type, dtype=torch.bfloat16, enabled=amp_on):
            h_a = self.actor_trunk(obs_norm)
            return self._logits_from_actor_features(h_a, actions=actions, valid_mask=valid_mask)

    def _forward_value_only(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
    ) -> torch.Tensor:
        return self._critic_fp32(obs_norm)


class MacroTransformerSimBaActorCritic(_BaseV22ActorCritic):
    """``--arch macro_transformer`` (~4.65M params at default preset): 17-Token Macro-Transformer + SimBa + Strict FP32 Critic."""

    arch_name: str = "macro_transformer"

    def __init__(
        self,
        *,
        obs_dim: int = V22_OBS_DIM,
        num_heads: int = V22_NUM_HEADS,
        hidden: int = 512,
        num_blocks: int = 2,
        ffn_mult: int = 2,
        d_model: int = 128,
        n_heads: int = 4,
        tf_layers: int = 2,
        tf_ffn_mult: int = 2,
        strat_dim: int = 32,
        logit_clamp: float = 12.0,
        obs_norm_clip: float = 10.0,
        use_obs_norm: bool = True,
        head_mode: str = "independent",
        ar_hidden: int = 64,
        aux_phys_coef: float = 0.0,
        kart_profile_cond: bool = False,
    ) -> None:
        super().__init__(
            obs_dim=obs_dim,
            num_heads=num_heads,
            logit_clamp=logit_clamp,
            obs_norm_clip=obs_norm_clip,
            use_obs_norm=use_obs_norm,
            head_mode=head_mode,
            ar_hidden=ar_hidden,
            aux_phys_coef=aux_phys_coef,
            kart_profile_cond=kart_profile_cond,
        )
        self.hidden = int(hidden)
        self.num_blocks = int(num_blocks)
        self.ffn_mult = int(ffn_mult)
        self.d_model = int(d_model)
        self.n_heads = int(n_heads)
        self.tf_layers = int(tf_layers)
        self.tf_ffn_mult = int(tf_ffn_mult)
        self.strat_dim = int(strat_dim)

        self.macro_encoder = MacroTransformerEncoder(
            obs_dim=self.obs_dim,
            d_model=self.d_model,
            n_heads=self.n_heads,
            tf_layers=self.tf_layers,
            tf_ffn_mult=self.tf_ffn_mult,
            strat_dim=self.strat_dim,
        )
        trunk_in_dim = self.obs_dim + self.strat_dim  # 122 + 32 = 154

        self.actor_trunk = SimBaTrunk(trunk_in_dim, hidden=self.hidden, num_blocks=self.num_blocks, ffn_mult=self.ffn_mult)
        if self.head_mode == "ar6":
            self.actor_ar_head = Autoregressive6Head(self.hidden, self.num_heads, ar_hidden=self.ar_hidden)
        else:
            self.actor_head = nn.Linear(self.hidden, self.num_heads)
            _orthogonal_init(self.actor_head, gain=0.01)

        # Separate strict FP32 Critic trunk + scalar value head (receives [strat_32, obs_122] in strict fp32!)
        self.critic_trunk = SimBaTrunk(trunk_in_dim, hidden=self.hidden, num_blocks=self.num_blocks, ffn_mult=self.ffn_mult)
        self.critic_head = nn.Linear(self.hidden, 1)
        _orthogonal_init(self.critic_head, gain=1.0)
        if self.aux_phys_coef != 0.0:
            self.aux_phys_head = nn.Linear(self.hidden, 3)
        if self.kart_profile_cond:
            self.profile_cond_proj = nn.Linear(1, self.hidden)
            nn.init.zeros_(self.profile_cond_proj.weight)
            nn.init.zeros_(self.profile_cond_proj.bias)

    def _critic_fp32(self, strat_vec: torch.Tensor, obs_norm: torch.Tensor) -> torch.Tensor:
        with torch.amp.autocast(device_type=obs_norm.device.type, enabled=False):
            c_in = torch.cat((strat_vec.float(), obs_norm.float()), dim=-1)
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
            fused = torch.cat((strat, obs_norm.to(dtype=strat.dtype)), dim=-1)
            h_a = self.actor_trunk(fused)
        val_f32 = self._critic_fp32(strat, obs_norm)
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
            fused = torch.cat((strat, obs_norm.to(dtype=strat.dtype)), dim=-1)
            return self.actor_trunk(fused)

    def _forward_logits_and_value(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
        actions: torch.Tensor | None = None,
        valid_mask: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        dev_type = obs_norm.device.type
        amp_on = bool((use_bf16 or _is_autocast_active(dev_type)) and (dev_type == "cuda" or dev_type == "cpu"))
        with torch.amp.autocast(device_type=dev_type, dtype=torch.bfloat16, enabled=amp_on):
            strat = self.macro_encoder(obs_norm)
            fused = torch.cat((strat, obs_norm.to(dtype=strat.dtype)), dim=-1)
            h_a = self.actor_trunk(fused)
            logits = self._logits_from_actor_features(h_a, actions=actions, valid_mask=valid_mask)
        val_f32 = self._critic_fp32(strat, obs_norm)
        return logits, val_f32

    def _forward_logits_only(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
        actions: torch.Tensor | None = None,
        valid_mask: torch.Tensor | None = None,
    ) -> torch.Tensor:
        dev_type = obs_norm.device.type
        amp_on = bool((use_bf16 or _is_autocast_active(dev_type)) and (dev_type == "cuda" or dev_type == "cpu"))
        with torch.amp.autocast(device_type=dev_type, dtype=torch.bfloat16, enabled=amp_on):
            strat = self.macro_encoder(obs_norm)
            fused = torch.cat((strat, obs_norm.to(dtype=strat.dtype)), dim=-1)
            h_a = self.actor_trunk(fused)
            return self._logits_from_actor_features(h_a, actions=actions, valid_mask=valid_mask)

    def _forward_value_only(
        self,
        obs_norm: torch.Tensor,
        *,
        use_bf16: bool = False,
    ) -> torch.Tensor:
        dev_type = obs_norm.device.type
        amp_on = bool((use_bf16 or _is_autocast_active(dev_type)) and (dev_type == "cuda" or dev_type == "cpu"))
        with torch.amp.autocast(device_type=dev_type, dtype=torch.bfloat16, enabled=amp_on):
            strat = self.macro_encoder(obs_norm)
        return self._critic_fp32(strat, obs_norm)


def count_parameters(model: nn.Module) -> dict[str, int]:
    """Return structured parameter breakdown for V22 models."""
    total = sum(int(p.numel()) for p in model.parameters())
    actor_branch = 0
    critic_branch = 0
    macro_enc = 0
    for name, p in model.named_parameters():
        n = int(p.numel())
        if name.startswith("macro_encoder"):
            macro_enc += n
        elif name.startswith("actor_"):
            actor_branch += n
        elif name.startswith("critic_"):
            critic_branch += n
    return {
        "total": total,
        "macro_encoder": macro_enc,
        "actor_branch": actor_branch,
        "critic_branch": critic_branch,
    }


def build_v22_model(
    arch: str = "macro_transformer",
    *,
    preset: str = "default",
    obs_dim: int = V22_OBS_DIM,
    num_heads: int = V22_NUM_HEADS,
    hidden: int = 0,
    num_blocks: int = 0,
    ffn_mult: int = 0,
    d_model: int = 0,
    n_heads: int = 0,
    tf_layers: int = 0,
    tf_ffn_mult: int = 0,
    strat_dim: int = 0,
    logit_clamp: float = 12.0,
    obs_norm_clip: float = 10.0,
    use_obs_norm: bool = True,
    head_mode: str = "independent",
    ar_hidden: int = 64,
    aux_phys_coef: float = 0.0,
    kart_profile_cond: bool = False,
) -> _BaseV22ActorCritic:
    """Factory for ``simba`` (~4.34M) and ``macro_transformer`` (~4.65M) V22.0 models."""
    p_key = str(preset or "default").strip().lower()
    if p_key not in V22_MODEL_PRESETS:
        raise ValueError(f"Unknown preset={preset!r}; expected one of {tuple(V22_MODEL_PRESETS)}")
    cfg = dict(V22_MODEL_PRESETS[p_key])
    if hidden > 0:
        cfg["hidden"] = int(hidden)
    if num_blocks > 0:
        cfg["num_blocks"] = int(num_blocks)
    if ffn_mult > 0:
        cfg["ffn_mult"] = int(ffn_mult)
    if d_model > 0:
        cfg["d_model"] = int(d_model)
    if n_heads > 0:
        cfg["n_heads"] = int(n_heads)
    if tf_layers > 0:
        cfg["tf_layers"] = int(tf_layers)
    if tf_ffn_mult > 0:
        cfg["tf_ffn_mult"] = int(tf_ffn_mult)
    if strat_dim > 0:
        cfg["strat_dim"] = int(strat_dim)

    a_key = str(arch or "macro_transformer").strip().lower()
    if a_key == "simba":
        return SimBaActorCritic(
            obs_dim=obs_dim,
            num_heads=num_heads,
            hidden=cfg["hidden"],
            num_blocks=cfg["num_blocks"],
            ffn_mult=cfg["ffn_mult"],
            logit_clamp=logit_clamp,
            obs_norm_clip=obs_norm_clip,
            use_obs_norm=use_obs_norm,
            head_mode=head_mode,
            ar_hidden=ar_hidden,
            aux_phys_coef=aux_phys_coef,
            kart_profile_cond=kart_profile_cond,
        )
    if a_key == "macro_transformer":
        return MacroTransformerSimBaActorCritic(
            obs_dim=obs_dim,
            num_heads=num_heads,
            hidden=cfg["hidden"],
            num_blocks=cfg["num_blocks"],
            ffn_mult=cfg["ffn_mult"],
            d_model=cfg["d_model"],
            n_heads=cfg["n_heads"],
            tf_layers=cfg["tf_layers"],
            tf_ffn_mult=cfg["tf_ffn_mult"],
            strat_dim=cfg["strat_dim"],
            logit_clamp=logit_clamp,
            obs_norm_clip=obs_norm_clip,
            use_obs_norm=use_obs_norm,
            head_mode=head_mode,
            ar_hidden=ar_hidden,
        aux_phys_coef=aux_phys_coef,
        kart_profile_cond=kart_profile_cond,
        )
    raise ValueError(f"Unknown V22 arch={arch!r}; expected 'simba' or 'macro_transformer'")


def load_v22_state_dict_compat(
    model: _BaseV22ActorCritic,
    state_dict: dict[str, torch.Tensor],
    *,
    strict: bool = True,
    rdown_init_bias: float = -3.0,
) -> dict[str, Any]:
    """Load a V22 state_dict with exact ``strict=True`` for matching shapes AND zero-drift hot-start expansion.

    Supports seamless hot-start upgrades from legacy ``(obs_dim=122, num_heads=6)`` checkpoints (e.g. ``93.808s``):
      - ``6 -> 8`` heads (``--enable-rdown-head``): copies all backbone + first 6 heads exactly,
        zero-initializes rows ``6:8`` weights and initializes rows ``6:8`` biases to ``rdown_init_bias`` (default ``-3.0``).
      - ``122 -> 123`` obs (``--obs-include-raw-steer``): zero-pads col 5 of ``macro_encoder.proj_t3.weight``,
        zero-pads last input col of ``actor_trunk.in_proj.weight`` & ``critic_trunk.in_proj.weight``, and pads
        ``obs_norm`` with ``mean=0, var=1, inv_std=1`` so initial logits & value are bit-identical to legacy 122-d!
    """
    dst_sd = model.state_dict()
    exact_match = (
        set(state_dict.keys()) == set(dst_sd.keys())
        and all(state_dict[k].shape == dst_sd[k].shape for k in dst_sd)
    )
    if exact_match:
        model.load_state_dict(state_dict, strict=strict)
        return {"expanded_heads": False, "expanded_obs": False, "exact": True}

    adapted: dict[str, torch.Tensor] = {}
    expanded_heads = False
    expanded_obs = False
    upgraded_ar6 = False
    consumed_src_keys: set[str] = set()

    indep_to_ar6 = (
        "actor_head.weight" in state_dict
        and "actor_head.bias" in state_dict
        and "actor_ar_head.base_head.weight" in dst_sd
        and "actor_ar_head.base_head.weight" not in state_dict
    )
    _AR6_ZERO_INIT_KEYS = frozenset({"actor_ar_head.ar_out.weight", "actor_ar_head.ar_out.bias"})
    _AR6_FRESH_INIT_KEYS = frozenset(
        {
            "actor_ar_head.ctx_proj.weight",
            "actor_ar_head.ctx_proj.bias",
            "actor_ar_head.act_in.weight",
            "actor_ar_head.head_embed",
        }
    )

    for k, dst_t in dst_sd.items():
        if k not in state_dict:
            if k.startswith("aux_phys_head.") or k.startswith("profile_cond_proj."):
                # Optional auxiliary modules are absent from legacy checkpoints.
                adapted[k] = torch.zeros_like(dst_t)
                continue
            if indep_to_ar6 and k == "actor_ar_head.base_head.weight":
                src_t = state_dict["actor_head.weight"].to(device=dst_t.device, dtype=dst_t.dtype)
                consumed_src_keys.add("actor_head.weight")
                upgraded_ar6 = True
                if src_t.shape == dst_t.shape:
                    adapted[k] = src_t
                    continue
                if src_t.ndim == 2 and dst_t.ndim == 2 and src_t.shape[1] == dst_t.shape[1] and src_t.shape[0] < dst_t.shape[0]:
                    out = torch.zeros_like(dst_t)
                    out[: src_t.shape[0]].copy_(src_t)
                    adapted[k] = out
                    expanded_heads = True
                    continue
            if indep_to_ar6 and k == "actor_ar_head.base_head.bias":
                src_t = state_dict["actor_head.bias"].to(device=dst_t.device, dtype=dst_t.dtype)
                consumed_src_keys.add("actor_head.bias")
                upgraded_ar6 = True
                if src_t.shape == dst_t.shape:
                    adapted[k] = src_t
                    continue
                if src_t.ndim == 1 and dst_t.ndim == 1 and src_t.shape[0] < dst_t.shape[0]:
                    out = torch.full_like(dst_t, float(rdown_init_bias))
                    out[: src_t.shape[0]].copy_(src_t)
                    adapted[k] = out
                    expanded_heads = True
                    continue
            if indep_to_ar6 and k in _AR6_ZERO_INIT_KEYS:
                adapted[k] = torch.zeros_like(dst_t)
                upgraded_ar6 = True
                continue
            if indep_to_ar6 and k in _AR6_FRESH_INIT_KEYS:
                adapted[k] = dst_t.clone()
                upgraded_ar6 = True
                continue
            if strict:
                raise RuntimeError(f"Missing key {k!r} in checkpoint state_dict during compatible load")
            adapted[k] = dst_t.clone()
            continue
        src_t = state_dict[k].to(device=dst_t.device, dtype=dst_t.dtype)
        if src_t.shape == dst_t.shape:
            adapted[k] = src_t
            continue

        # Case 1: 6 -> 8 head expansion on actor_head (independent) or actor_ar_head (ar6)
        if k in ("actor_head.weight", "actor_ar_head.base_head.weight") and src_t.ndim == 2 and dst_t.ndim == 2:
            if src_t.shape[1] == dst_t.shape[1] and src_t.shape[0] < dst_t.shape[0]:
                out = torch.zeros_like(dst_t)
                out[: src_t.shape[0]].copy_(src_t)
                adapted[k] = out
                expanded_heads = True
                continue
        if k in ("actor_head.bias", "actor_ar_head.base_head.bias") and src_t.ndim == 1 and dst_t.ndim == 1:
            if src_t.shape[0] < dst_t.shape[0]:
                out = torch.full_like(dst_t, float(rdown_init_bias))
                out[: src_t.shape[0]].copy_(src_t)
                adapted[k] = out
                expanded_heads = True
                continue
        if k == "actor_ar_head.act_in.weight" and src_t.ndim == 2 and dst_t.ndim == 2:
            if src_t.shape[0] == dst_t.shape[0] and src_t.shape[1] < dst_t.shape[1]:
                out = torch.zeros_like(dst_t)
                out[:, : src_t.shape[1]].copy_(src_t)
                adapted[k] = out
                expanded_heads = True
                continue
        if k == "actor_ar_head.head_embed" and src_t.ndim == 3 and dst_t.ndim == 3:
            if src_t.shape[0] == dst_t.shape[0] and src_t.shape[2] == dst_t.shape[2] and src_t.shape[1] < dst_t.shape[1]:
                out = torch.zeros_like(dst_t)
                out[:, : src_t.shape[1], :].copy_(src_t)
                adapted[k] = out
                expanded_heads = True
                continue

        # Case 2: Net2Wider obs expansion (122 -> 123 raw_steer, 122 -> 124 or 123 -> 124 with one_drift)
        if k in ("obs_norm.mean_f64", "obs_norm.mean_f32") and src_t.ndim == 1 and dst_t.ndim == 1:
            delta_obs = dst_t.shape[0] - src_t.shape[0]
            if delta_obs in (1, 2):
                out = torch.zeros_like(dst_t)
                out[: src_t.shape[0]].copy_(src_t)
                adapted[k] = out
                expanded_obs = True
                continue
        if k in ("obs_norm.var_f64", "obs_norm.inv_std_f32") and src_t.ndim == 1 and dst_t.ndim == 1:
            delta_obs = dst_t.shape[0] - src_t.shape[0]
            if delta_obs in (1, 2):
                out = torch.ones_like(dst_t)
                out[: src_t.shape[0]].copy_(src_t)
                adapted[k] = out
                expanded_obs = True
                continue
        if k in (
            "macro_encoder.proj_t1.weight",
            "macro_encoder.proj_t3.weight",
            "actor_trunk.in_proj.weight",
            "critic_trunk.in_proj.weight",
        ):
            if src_t.ndim == 2 and dst_t.ndim == 2 and src_t.shape[0] == dst_t.shape[0]:
                delta_in = dst_t.shape[1] - src_t.shape[1]
                max_delta = 1 if k.startswith("macro_encoder.proj_") else 2
                if 1 <= delta_in <= max_delta:
                    out = torch.zeros_like(dst_t)
                    out[:, : src_t.shape[1]].copy_(src_t)
                    adapted[k] = out
                    expanded_obs = True
                    continue

        raise RuntimeError(
            f"Incompatible tensor shape for key {k!r}: checkpoint={tuple(src_t.shape)} vs model={tuple(dst_t.shape)}"
        )

    extra_keys = set(state_dict.keys()) - set(dst_sd.keys()) - consumed_src_keys
    if strict and extra_keys:
        raise RuntimeError(f"Unexpected key(s) in checkpoint state_dict: {sorted(extra_keys)}")
    model.load_state_dict(adapted, strict=True)
    obs_norm_mod = getattr(model, "obs_norm", None)
    if obs_norm_mod is not None and callable(getattr(obs_norm_mod, "_sync_f32", None)):
        obs_norm_mod._sync_f32()
    return {
        "expanded_heads": expanded_heads,
        "expanded_obs": expanded_obs,
        "upgraded_ar6": upgraded_ar6,
        "exact": False,
    }


def model_config_dict(model: _BaseV22ActorCritic) -> dict[str, Any]:
    """Serialize architecture metadata for checkpoint save/resume verification."""
    cfg: dict[str, Any] = {
        "arch": model.arch_name,
        "obs_dim": model.obs_dim,
        "num_heads": model.num_heads,
        "head_mode": getattr(model, "head_mode", "independent"),
        "logit_clamp": model.logit_clamp,
        "aux_phys_coef": float(getattr(model, "aux_phys_coef", 0.0)),
        "kart_profile_cond": bool(getattr(model, "kart_profile_cond", False)),
        "hidden": getattr(model, "hidden", 512),
        "num_blocks": getattr(model, "num_blocks", 2),
        "ffn_mult": getattr(model, "ffn_mult", 2),
        "params": model.parameter_count(),
    }
    if getattr(model, "head_mode", "independent") == "ar6":
        cfg["ar_hidden"] = int(getattr(model, "ar_hidden", 64))
    if isinstance(model, MacroTransformerSimBaActorCritic):
        cfg.update({
            "d_model": model.d_model,
            "n_heads": model.n_heads,
            "tf_layers": model.tf_layers,
            "tf_ffn_mult": model.tf_ffn_mult,
            "strat_dim": model.strat_dim,
        })
    return cfg
