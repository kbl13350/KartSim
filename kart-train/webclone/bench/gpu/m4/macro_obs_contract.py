"""V22.0 Shared 122-d / 17-Token Observation & 6-Head Action ABI Contract.

Single source of truth shared across:
  - ``bench/gpu/m4/k_obs.py`` (Triton GPU 122-d observation assembler & CPU ref)
  - ``bench/gpu/m4/macro_toggle_adapter.py`` (16ms ar=2 6-head direct/toggle adapter)
  - ``rl/v22_macro_transformer.py`` (17-Token Macro-Transformer + SimBa + FP32 Critic)
  - ``rl/train_macro_ppo.py`` & ``rl/training_gate.py``

Strictly read-only constants + pure NumPy / PyTorch slicing utilities (zero GPU init at import).
"""
from __future__ import annotations

from typing import Sequence

import numpy as np
import torch

# ---------------------------------------------------------------------------
# Locked V22.0 Observation Geometry & Tokenization Contract
# ---------------------------------------------------------------------------
V22_OBS_DIM: int = 122
V22_OBS_DIM_WITH_RAW_STEER: int = 123   # +[122] raw_steer_sign in {-1, 0, +1} -> appended to T3_prev_action
V22_OBS_DIM_WITH_ONE_DRIFT: int = 124   # +[122] raw_steer_sign, +[123] one_drift_flag (f_pack[2]!=0) -> appended to T1_boost_drift
V22_OBS_RAW_STEER_IDX: int = 122
V22_OBS_ONE_DRIFT_IDX: int = 123
V22_NUM_OBS_TOKENS: int = 16
V22_NUM_TOKENS_WITH_CLS: int = 17  # [STRAT] CLS + 16 semantic observation tokens

V22_LOOKAHEAD_M: tuple[float, ...] = (
    8.0,
    16.0,
    26.0,
    38.0,
    52.0,
    68.0,
    86.0,
    108.0,
    134.0,
    165.0,
    200.0,
    245.0,
)
V22_NUM_WAYPOINTS: int = len(V22_LOOKAHEAD_M)  # 12
V22_WAYPOINT_DIM: int = 4  # [local_x, local_z, heading_sin, elevation_y]

V22_WALL_RAY_DEG: tuple[float, ...] = (-90.0, -60.0, -30.0, 0.0, 30.0, 60.0, 90.0)
V22_WALL_RAY_RANGE_M: tuple[float, ...] = (35.0, 50.0, 70.0, 85.0, 70.0, 50.0, 35.0)
V22_WALL_RAY_HEIGHT_M: float = 0.55

V22_CURB_RAY_DEG: tuple[float, ...] = (-60.0, -30.0, 0.0, 30.0, 60.0)
V22_CURB_RAY_RANGE_M: tuple[float, ...] = (30.0, 45.0, 60.0, 45.0, 30.0)
V22_CURB_RAY_HEIGHT_M: float = 0.18

V22_NUM_WALL_RAYS: int = len(V22_WALL_RAY_DEG)  # 7
V22_NUM_CURB_RAYS: int = len(V22_CURB_RAY_DEG)  # 5
V22_TOTAL_RAYS: int = V22_NUM_WALL_RAYS + V22_NUM_CURB_RAYS  # 12

# Semantic token slice specifications: ordered tuple of (start, stop) slices per token.
# Concatenating obs[..., start:stop] along the last dim yields each token's exact vector.
V22_TOKEN_NAMES: tuple[str, ...] = (
    "T0_kinematics",
    "T1_boost_drift",
    "T2_wall_curb_lidar",
    "T3_prev_action",
    "T4_wp_8m",
    "T5_wp_16m",
    "T6_wp_26m",
    "T7_wp_38m",
    "T8_wp_52m",
    "T9_wp_68m",
    "T10_wp_86m",
    "T11_wp_108m",
    "T12_wp_134m",
    "T13_wp_165m",
    "T14_wp_200m",
    "T15_wp_245m",
)

V22_TOKEN_SLICES: dict[str, tuple[tuple[int, int], ...]] = {
    "T0_kinematics": ((0, 13), (38, 43), (106, 110)),       # 13 + 5 + 4 = 22
    "T1_boost_drift": ((13, 33), (86, 94), (115, 122)),     # 20 + 8 + 7 = 35
    "T2_wall_curb_lidar": ((79, 86), (110, 115)),           # 7 + 5 = 12
    "T3_prev_action": ((33, 38),),                          # 5
    "T4_wp_8m": ((43, 47),),
    "T5_wp_16m": ((47, 51),),
    "T6_wp_26m": ((51, 55),),
    "T7_wp_38m": ((55, 59),),
    "T8_wp_52m": ((59, 63),),
    "T9_wp_68m": ((63, 67),),
    "T10_wp_86m": ((67, 71),),
    "T11_wp_108m": ((71, 75),),
    "T12_wp_134m": ((75, 79),),
    "T13_wp_165m": ((94, 98),),
    "T14_wp_200m": ((98, 102),),
    "T15_wp_245m": ((102, 106),),
}

V22_TOKEN_DIMS: tuple[int, ...] = tuple(
    sum(hi - lo for lo, hi in V22_TOKEN_SLICES[name]) for name in V22_TOKEN_NAMES
)

V22_TOKEN_INDEX_TUPLES: tuple[tuple[int, ...], ...] = tuple(
    tuple(idx for lo, hi in V22_TOKEN_SLICES[name] for idx in range(lo, hi))
    for name in V22_TOKEN_NAMES
)

# Contiguous waypoint ranges in the 122-d flat vector
V22_WP_NEAR_START: int = 43   # waypoints 0..8 -> [43:79] (36 floats)
V22_WP_FAR_START: int = 94    # waypoints 9..11 -> [94:106] (12 floats)
V22_WALL_LIDAR_START: int = 79   # [79:86] (7 floats)
V22_WHEEL_HIT_START: int = 106   # [106:110] (4 floats)
V22_CURB_LIDAR_START: int = 110  # [110:115] (5 floats)
V22_PREV_ACT_START: int = 33     # [33:38] (5 floats)
V22_AUX_ECON_START: int = 115    # [115:122] (7 floats)

# ---------------------------------------------------------------------------
# Locked V22.0 6-Head Independent Bernoulli Action Contract (16ms / ar=2)
# ---------------------------------------------------------------------------
V22_NUM_HEADS: int = 6
V22_DECISION_MS: int = 16
V22_SUBTICKS: int = 2
V22_TICK_MS: int = 8

V22_ACT_LEFT: int = 0
V22_ACT_RIGHT: int = 1
V22_ACT_DRIFT: int = 2
V22_ACT_NITRO: int = 3
V22_ACT_EXCEED: int = 4
V22_ACT_SBOOST: int = 5

V22_ACTION_NAMES: tuple[str, ...] = (
    "left",
    "right",
    "drift",
    "nitro",
    "exceed",
    "sboost_tap",
)

V22_KEY_MODES: tuple[str, ...] = ("direct", "toggle")

# Canonical feature names for all 122 dimensions (0..121)
V22_FEATURE_NAMES: tuple[str, ...] = (
    # [0:13] Kinematics core (13)
    "fwd_speed_norm",
    "lat_speed_norm",
    "vert_speed_norm",
    "speed_kmh_norm",
    "ang_vel_x_norm",
    "ang_vel_y_norm",
    "ang_vel_z_norm",
    "grounded_flag",
    "wall_hit_flag",
    "pitch_fy",
    "roll_ry",
    "slip_angle",
    "steer_angle",
    # [13:33] Boost & Drift Economy core (20)
    "drifting_flag",
    "drift_dir",
    "drift_time_norm",
    "drift_decay_norm",
    "ps_is_start",
    "ps_is_mini",
    "ps_is_nitro",
    "ps_is_dual",
    "transformed_flag",
    "boost_rem_s_norm",
    "nitro_count_norm",
    "slot0_ready_flag",
    "slot0_disabled_flag",
    "gauge_total_norm",
    "gauge_committed_norm",
    "gauge_pending_norm",
    "exceed_charge_norm",
    "exceed_ready_flag",
    "charger_active_flag",
    "charger_rem_norm",
    # [33:38] Previous Action (5)
    "held_left",
    "held_right",
    "held_drift",
    "prev_nitro",
    "prev_exceed",
    # [38:43] Route Kinematics (5)
    "centerline_lat_offset",
    "route_heading_sin",
    "route_heading_cos",
    "lap_progress",
    "total_progress",
    # [43:79] Near 9 Lookahead Waypoints (8..134m, 9 x 4 = 36)
    *(
        f"wp_{int(d)}m_{fld}"
        for d in V22_LOOKAHEAD_M[:9]
        for fld in ("local_x", "local_z", "heading_sin", "elevation_y")
    ),
    # [79:86] Wall Lidar 7 horizontal rays (7)
    *(f"wall_ray_{int(deg):+d}deg" for deg in V22_WALL_RAY_DEG),
    # [86:94] Extended Boost & Drift Mechanics (8)
    "b44_mini_active",
    "b50_mini_window",
    "b50_ready_flag",
    "dual_mode_norm",
    "dual_state_norm",
    "dual_rem_norm",
    "drift_elapsed_norm",
    "exceed_active_flag",
    # [94:106] Far 3 Lookahead Waypoints (165..245m, 3 x 4 = 12)
    *(
        f"wp_{int(d)}m_{fld}"
        for d in V22_LOOKAHEAD_M[9:]
        for fld in ("local_x", "local_z", "heading_sin", "elevation_y")
    ),
    # [106:110] 4-Wheel Independent Contact (4)
    "wheel_hit_fl",
    "wheel_hit_fr",
    "wheel_hit_rl",
    "wheel_hit_rr",
    # [110:115] Curb Lidar 5 rays at 0.18m height (5)
    *(f"curb_ray_{int(deg):+d}deg" for deg in V22_CURB_RAY_DEG),
    # [115:122] Extended Boost/Airborne/Geometry Context (7)
    "prev_sboost_tap",
    "all_4_wheels_grounded",
    "airborne_time_norm",
    "nearest_wall_dist",
    "slip_angle_rate",
    "near_turn_curvature",
    "start_boost_window",
)


def validate_macro_obs_contract() -> None:
    """Assert mathematical completeness and zero-overlap of the 122-d / 16-token ABI."""
    if len(V22_FEATURE_NAMES) != V22_OBS_DIM:
        raise AssertionError(f"Expected {V22_OBS_DIM} feature names, got {len(V22_FEATURE_NAMES)}")
    if len(V22_TOKEN_NAMES) != V22_NUM_OBS_TOKENS:
        raise AssertionError(f"Expected {V22_NUM_OBS_TOKENS} tokens, got {len(V22_TOKEN_NAMES)}")

    seen: list[int] = []
    for name in V22_TOKEN_NAMES:
        for lo, hi in V22_TOKEN_SLICES[name]:
            if not (0 <= lo < hi <= V22_OBS_DIM):
                raise AssertionError(f"Out-of-bounds slice ({lo}, {hi}) in token {name}")
            seen.extend(range(lo, hi))
    if len(seen) != V22_OBS_DIM or sorted(seen) != list(range(V22_OBS_DIM)):
        raise AssertionError(
            f"Token slices must partition 0..{V22_OBS_DIM - 1} exactly; got count={len(seen)}, unique={len(set(seen))}"
        )
    expected_dims = (22, 35, 12, 5) + (4,) * 12
    if V22_TOKEN_DIMS != expected_dims:
        raise AssertionError(f"Token dims mismatch: expected {expected_dims}, got {V22_TOKEN_DIMS}")


def slice_v22_tokens_torch(obs: torch.Tensor) -> list[torch.Tensor]:
    """Slice ``(..., 122)`` torch tensor into the 16 ordered semantic token tensors."""
    if obs.shape[-1] != V22_OBS_DIM:
        raise ValueError(f"Expected trailing obs dim {V22_OBS_DIM}, got {tuple(obs.shape)}")
    out: list[torch.Tensor] = []
    for name in V22_TOKEN_NAMES:
        spans = V22_TOKEN_SLICES[name]
        if len(spans) == 1:
            lo, hi = spans[0]
            out.append(obs[..., lo:hi])
        else:
            out.append(torch.cat([obs[..., lo:hi] for lo, hi in spans], dim=-1))
    return out


def slice_v22_tokens_torch_dict(obs: torch.Tensor) -> dict[str, torch.Tensor]:
    """Slice ``(..., 122)`` torch tensor into ``{token_name: tensor}`` dict."""
    toks = slice_v22_tokens_torch(obs)
    return dict(zip(V22_TOKEN_NAMES, toks))


def slice_v22_tokens_numpy(obs: np.ndarray) -> list[np.ndarray]:
    """Slice ``(..., 122)`` numpy array into the 16 ordered semantic token arrays."""
    arr = np.asarray(obs)
    if arr.shape[-1] != V22_OBS_DIM:
        raise ValueError(f"Expected trailing obs dim {V22_OBS_DIM}, got {arr.shape}")
    out: list[np.ndarray] = []
    for name in V22_TOKEN_NAMES:
        spans = V22_TOKEN_SLICES[name]
        if len(spans) == 1:
            lo, hi = spans[0]
            out.append(arr[..., lo:hi])
        else:
            out.append(np.concatenate([arr[..., lo:hi] for lo, hi in spans], axis=-1))
    return out


def slice_v22_tokens_numpy_dict(obs: np.ndarray) -> dict[str, np.ndarray]:
    """Slice ``(..., 122)`` numpy array into ``{token_name: ndarray}`` dict."""
    toks = slice_v22_tokens_numpy(obs)
    return dict(zip(V22_TOKEN_NAMES, toks))


def v22_token_dim_map() -> dict[str, int]:
    """Return ``{token_name: feature_dim}`` mapping for all 16 observation tokens."""
    return dict(zip(V22_TOKEN_NAMES, V22_TOKEN_DIMS))


def v22_waypoint_offsets() -> tuple[int, ...]:
    """Return starting flat indices in ``obs[0:122]`` for each of the 12 lookahead waypoints."""
    return tuple(V22_WP_NEAR_START + i * 4 for i in range(9)) + tuple(
        V22_WP_FAR_START + i * 4 for i in range(3)
    )


def v22_feature_names() -> tuple[str, ...]:
    """Return canonical names for all 122 observation channels."""
    return V22_FEATURE_NAMES


def v22_check_obs_finite(obs: torch.Tensor | np.ndarray) -> bool:
    """Return True iff every element is finite (zero NaN / zero Inf)."""
    if isinstance(obs, torch.Tensor):
        return bool(torch.isfinite(obs).all().item())
    arr = np.asarray(obs)
    return bool(np.isfinite(arr).all())


validate_macro_obs_contract()
