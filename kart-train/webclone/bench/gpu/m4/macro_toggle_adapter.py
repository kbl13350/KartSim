"""V22.0 16ms (ar=2) 6-Head Direct/Toggle-Key Environment Adapter for GpuVecEnv & cuda_native.

Bridges the locked V22.0 interface (``122-d`` obs, ``6`` independent binary Bernoulli heads
``[L, R, Drift, Nitro, Exceed, SBoost_tap]``, ``16ms / 62.5Hz`` decision rate) onto KartSim's
``8ms`` ``GpuVecEnv`` (both Triton and ``attach_cuda_native`` backends) with:
  - **2x 8ms sub-tick execution**: sub-tick 0 runs ``solver_fast=True`` (skipping legacy
    160/176-d obs & 165-probe lidar); sub-tick 1 executes masked for surviving envs, then
    assembles the compact 122-d observation ONCE via ``V22ObsAssembler``.
  - **Native ``L=1 & R=1`` simultaneous hold**: zero mutual-exclusion clamping in either
    ``direct`` or ``toggle`` mode (enabling New-Cut / TokTok / 2-drift-3-boost).
  - **0ms ``SBoost_tap``**: maps ``SBoost_tap=1`` -> ``up=2`` on sub-tick 0 (when UP is held)
    and cleanly restores ``up=1`` on sub-tick 1.
  - **4-Wheel Grounded Conservative Boost Audit** (``grounded_boost_guard=True``): prevents
    new Nitro / Exceed / SBoost ignition when fewer than all 4 wheels are grounded, while
    maintaining exact ``airborne_starts`` and ``airborne_blocked`` telemetry counters.
  - **Go-Explore GPU Snapshot Save/Restore**: captures & batch-restores BOTH full physics +
    route + inventory VRAM snapshots AND all V22 adapter held-key / history state (0 drift).
  - **Canonical ``8ms`` Edge JSON Export** with ``edges_to_want_keys(..., strict=True)``
    lossless verification for official JS ``0-ULP`` verification and ``8ms`` GPU search.
"""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import torch

_WEBCLONE_DIR = str(Path(__file__).resolve().parents[3])
if _WEBCLONE_DIR not in sys.path:
    sys.path.insert(0, _WEBCLONE_DIR)

from gpu_engine.policy_actions import dual_nitro_sboost_protected

try:
    import triton
    import triton.language as tl

    @triton.jit
    def _v22_adapter_masked_reset_kernel(
        done_mask_ptr,
        route_dist_ptr,
        held_3_ptr,
        held_up_ptr,
        prev_act_6_ptr,
        airborne_ticks_ptr,
        prev_slip_ptr,
        decision_steps_ptr,
        wall_hits_ptr,
        rescues_ptr,
        heavy_slams_ptr,
        prev_route_dist_ptr,
        B,
        BLOCK: tl.constexpr,
    ):
        pid = tl.program_id(0)
        offs = pid * BLOCK + tl.arange(0, BLOCK)
        in_b = offs < B
        done = tl.load(done_mask_ptr + offs, mask=in_b, other=0)
        m = in_b & (done != 0)

        h3_base = offs * 3
        tl.store(held_3_ptr + h3_base + 0, 0, mask=m)
        tl.store(held_3_ptr + h3_base + 1, 0, mask=m)
        tl.store(held_3_ptr + h3_base + 2, 0, mask=m)

        tl.store(held_up_ptr + offs, 0, mask=m)

        pa_base = offs * 6
        tl.store(prev_act_6_ptr + pa_base + 0, 0.0, mask=m)
        tl.store(prev_act_6_ptr + pa_base + 1, 0.0, mask=m)
        tl.store(prev_act_6_ptr + pa_base + 2, 0.0, mask=m)
        tl.store(prev_act_6_ptr + pa_base + 3, 0.0, mask=m)
        tl.store(prev_act_6_ptr + pa_base + 4, 0.0, mask=m)
        tl.store(prev_act_6_ptr + pa_base + 5, 0.0, mask=m)

        tl.store(airborne_ticks_ptr + offs, 0, mask=m)
        tl.store(prev_slip_ptr + offs, 0.0, mask=m)
        tl.store(decision_steps_ptr + offs, 0, mask=m)
        tl.store(wall_hits_ptr + offs, 0, mask=m)
        tl.store(rescues_ptr + offs, 0, mask=m)
        tl.store(heavy_slams_ptr + offs, 0, mask=m)

        rd = tl.load(route_dist_ptr + offs, mask=m, other=0.0)
        tl.store(prev_route_dist_ptr + offs, rd, mask=m)

    _TRITON_RESET_AVAILABLE = True
except Exception:
    triton = None  # type: ignore[assignment]
    tl = None  # type: ignore[assignment]
    _v22_adapter_masked_reset_kernel = None
    _TRITON_RESET_AVAILABLE = False

M4_DIR = Path(__file__).resolve().parent
if str(M4_DIR) not in sys.path:
    sys.path.insert(0, str(M4_DIR))

from k_obs import V22CenterlineTable, V22ObsAssembler  # noqa: E402
from macro_obs_contract import (  # noqa: E402
    V22_ACT_DRIFT,
    V22_ACT_EXCEED,
    V22_ACT_LEFT,
    V22_ACT_NITRO,
    V22_ACT_RIGHT,
    V22_ACT_SBOOST,
    V22_DECISION_MS,
    V22_KEY_MODES,
    V22_NUM_HEADS,
    V22_OBS_DIM,
    V22_SUBTICKS,
    V22_TICK_MS,
)


# ---------------------------------------------------------------------------
# Pure Functional 6-Head -> 8ms want_keys & Canonical Edge JSON Export
# ---------------------------------------------------------------------------
def actions_to_want_keys_8ms(
    actions_6h: np.ndarray | torch.Tensor,
    *,
    key_mode: str = "direct",
    initial_held_3: tuple[int, int, int] = (0, 0, 0),
    initial_held_up: int = 0,
    grounded_4w_mask: np.ndarray | None = None,
    grounded_boost_guard: bool = False,
    action_repeat: int = V22_SUBTICKS,
    enable_rdown_action: bool = False,
    rdown_sustained_2x8ms: bool = True,
    one_drift_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Convert a single-episode ``(T_dec, 6|8)`` binary action sequence into ``(action_repeat * T_dec, 7)`` int32 ``8ms`` ``want_keys``.

    Supports ``action_repeat=2`` (16ms / 62.5Hz, default) and ``action_repeat=1`` (8ms / 125Hz native single-tick),
    plus optional 8-head ``#313 repeat_down`` actions ``[..., RDown_L, RDown_R]`` (when ``enable_rdown_action=True``
    or ``actions_6h.shape[1] == 8``). Preserves ``left=1 & right=1`` simultaneous holds losslessly and maps
    ``SBoost_tap=1`` to ``up=2`` on sub-tick 0 (when ``held_up == 1``) and ``up=1`` on sub-tick 1 (when ``action_repeat=2``).
    ``one_drift_mask`` enables repeat-down while Shift is released only on physics-confirmed one_drift ticks.
    """
    if key_mode not in V22_KEY_MODES:
        raise ValueError(f"Unsupported key_mode={key_mode!r}; expected one of {V22_KEY_MODES}")
    ar = int(action_repeat)
    if ar not in (1, 2):
        raise ValueError(f"Unsupported action_repeat={ar!r}; expected 1 or 2")
    arr = actions_6h.detach().cpu().numpy() if isinstance(actions_6h, torch.Tensor) else np.asarray(actions_6h)
    has_rdown = bool(enable_rdown_action) or (arr.ndim == 2 and arr.shape[1] == 8)
    expected_cols = 8 if has_rdown else V22_NUM_HEADS
    if arr.ndim != 2 or arr.shape[1] != expected_cols:
        raise ValueError(f"Expected actions_6h of shape (T, {expected_cols}), got {arr.shape}")
    T = int(arr.shape[0])
    act = (arr > 0.5).astype(np.int32)
    one_drift = np.zeros((T,), dtype=np.bool_) if one_drift_mask is None else np.asarray(one_drift_mask, dtype=np.bool_).reshape(-1)
    if one_drift.shape != (T,):
        raise ValueError(f"Expected one_drift_mask with shape ({T},), got {one_drift.shape}")
    wk = np.zeros((T * ar, 7), dtype=np.int32)

    held = [int(bool(initial_held_3[0])), int(bool(initial_held_3[1])), int(bool(initial_held_3[2]))]
    held_up = int(bool(initial_held_up))
    raw_st = 1 if (held[0] and not held[1]) else (-1 if (held[1] and not held[0]) else 0)

    for t in range(T):
        prev_l, prev_r = held[0], held[1]
        if key_mode == "direct":
            held[0] = int(act[t, V22_ACT_LEFT])
            held[1] = int(act[t, V22_ACT_RIGHT])
            held[2] = int(act[t, V22_ACT_DRIFT])
        else:
            held[0] ^= int(act[t, V22_ACT_LEFT])
            held[1] ^= int(act[t, V22_ACT_RIGHT])
            held[2] ^= int(act[t, V22_ACT_DRIFT])

        # V23.1 Stateless dual-hold anti-drift-break latch (enable_rdown_action=True):
        # kart_megakernel.cu:1277/1321 breaks drift (act_drift=false) on ANY 1->0 L/R release during dual-hold;
        # keep L=1 & R=1 while Shift (held[2]) stays pressed, naturally releasing on Shift=0 or reset.
        if has_rdown and prev_l == 1 and prev_r == 1 and held[2] == 1:
            held[0] = 1
            held[1] = 1

        rdown_l_eff = 0
        rdown_r_eff = 0
        if has_rdown and (held[2] == 1 or one_drift[t]):
            req_rl = int(act[t, 6])
            req_rr = int(act[t, 7])
            if req_rl and req_rr:
                # Mutually exclusive tie-break: flip opposite to current raw_st
                if raw_st <= 0:
                    req_rr = 0
                else:
                    req_rl = 0
            if req_rl:
                held[0] = 1
                held[1] = 1
                rdown_l_eff = 1
            elif req_rr:
                held[0] = 1
                held[1] = 1
                rdown_r_eff = 1

        allow_boost = True
        if grounded_boost_guard and grounded_4w_mask is not None and t < len(grounded_4w_mask):
            allow_boost = bool(grounded_4w_mask[t])

        nitro = int(act[t, V22_ACT_NITRO]) if allow_boost else 0
        exceed = int(act[t, V22_ACT_EXCEED]) if allow_boost else 0
        sboost = int(act[t, V22_ACT_SBOOST]) if allow_boost else 0

        # Sub-tick 0 (8ms): exact #313 lossless encoding for RDown_L/R + UP=2 SBoost + Nitro/Exceed pulse=3
        t0 = t * ar
        # UP_RETAP is only reversible when UP was already held on the prior
        # tick. A released-key start must encode a normal UP down, never 2.
        wk[t0, 0] = 2 if (sboost and held_up == 1) else 1
        wk[t0, 1] = 0
        wk[t0, 2] = 2 if (rdown_l_eff and (prev_l == 1 or prev_r == 0)) else held[0]
        wk[t0, 3] = 2 if (rdown_r_eff and prev_r == 1) else held[1]
        wk[t0, 4] = held[2]
        wk[t0, 5] = 3 if nitro else 0
        wk[t0, 6] = 3 if exceed else 0
        held_up = 1

        # Exact kart_megakernel.cu raw_st transition (2a: left normal -> 3: right -> 2b: left repeat_down last)
        cur_l = prev_l
        v2, v3 = int(wk[t0, 2]), int(wk[t0, 3])
        if v2 != 2:
            w_l = 1 if v2 != 0 else 0
            if w_l != prev_l:
                raw_st = 1 if w_l else (-1 if prev_r else 0)
                cur_l = w_l
        w_r = 1 if v3 != 0 else 0
        if (w_r != prev_r) or (v3 == 2):
            raw_st = -1 if w_r else (1 if cur_l else 0)
        if v2 == 2:
            raw_st = 1

        if ar == 2:
            # Sub-tick 1 (8ms): restore UP=1, keep held L/R/Drift, clear pulses.
            # When rdown_sustained_2x8ms=True and RDown_L/R is active, also emit #313 repeat_down (2)
            # on sub-tick 1 (L=1 & R=1 & Drift=1 are guaranteed held after sub-tick 0 -> 100% lossless strict=True!).
            t1 = t0 + 1
            wk[t1, 0] = 1
            wk[t1, 1] = 0
            wk[t1, 2] = 2 if (has_rdown and rdown_sustained_2x8ms and rdown_l_eff) else held[0]
            wk[t1, 3] = 2 if (has_rdown and rdown_sustained_2x8ms and rdown_r_eff) else held[1]
            wk[t1, 4] = held[2]
            wk[t1, 5] = 0
            wk[t1, 6] = 0

    return wk


def export_8ms_replay_json(
    want_keys_8ms: np.ndarray | torch.Tensor,
    *,
    track: str = "village_R01",
    kart: int = 1636,
    laps: int = 2,
    tick_ms: int = V22_TICK_MS,
    decision_ms: int | None = None,
    dual_boost_auto: bool = False,
    speed: int = 7,
    region: str = "国服",
    resource_version: str = "p3553",
    physics_version: int = 2,
    personal_nitro: bool = True,
    start_slot: int = 0,
    strict: bool = True,
    out_path: str | Path | None = None,
    audit: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Export canonical ``kart-ai-live-trajectory-v1`` ``8ms`` edge JSON with ``strict=True`` verification.

    Passes ``rl/fingering.py check`` (zero standard/ranking problems), ``edges_to_want_keys(..., strict=True)``,
    and official JS ``0-ULP`` verification out of the box.
    """
    from gpu_vec_env import edges_to_want_keys, want_keys_to_edges

    if isinstance(physics_version, bool) or physics_version not in (1, 2):
        raise ValueError(f"Invalid physicsVersion {physics_version!r}")

    wk = want_keys_8ms.detach().cpu().numpy() if isinstance(want_keys_8ms, torch.Tensor) else np.asarray(want_keys_8ms)
    wk = np.asarray(wk, dtype=np.int32)
    if wk.ndim != 2 or wk.shape[1] != 7:
        raise ValueError(f"Expected want_keys_8ms of shape (T, 7), got {wk.shape}")

    all_edges, all_keys, tap_count = want_keys_to_edges(wk)
    tms = int(tick_ms)
    ticks = [
        {"tick": int(i), "timeMs": int(i * tms), "edges": all_edges[i], "keys": all_keys[i]}
        for i in range(int(wk.shape[0]))
    ]
    if strict:
        wk_roundtrip = edges_to_want_keys(ticks, strict=True)
        if not np.array_equal(wk, wk_roundtrip):
            diff_idx = np.argwhere(wk != wk_roundtrip)
            first_t, first_c = int(diff_idx[0, 0]), int(diff_idx[0, 1])
            raise ValueError(
                f"Non-lossless 8ms edge round-trip at tick={first_t} col={first_c}: "
                f"src={int(wk[first_t, first_c])} vs rt={int(wk_roundtrip[first_t, first_c])}"
            )

    doc: dict[str, Any] = {
        "format": "kart-ai-live-trajectory-v1",
        "physicsVersion": physics_version,
        "timing": {"tickMs": tms, "decisionMs": int(V22_DECISION_MS if decision_ms is None else decision_ms)},
        "race": {
            "trackId": str(track),
            "kart": {"itemId": int(kart)},
            "laps": int(laps),
            "dualBoostAuto": bool(dual_boost_auto),
        },
        "conversion": {
            "sourceConfiguration": {
                "track": str(track),
                "kart": int(kart),
                "region": str(region),
                "speed": int(speed),
                "resourceVersion": str(resource_version),
                "personalNitro": bool(personal_nitro),
                "startSlot": int(start_slot),
            }
        },
        "numTicks": int(wk.shape[0]),
        "dualTapCount": int(tap_count),
        "strictVerified": bool(strict),
        "ticks": ticks,
    }
    if audit is not None:
        doc["audit"] = dict(audit)
    if metadata:
        doc["meta"] = dict(metadata)

    if out_path is not None:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return doc


# ---------------------------------------------------------------------------
# V22ToggleEnvAdapter (16ms ar=2 6-Head Adapter for GpuVecEnv & cuda_native)
# ---------------------------------------------------------------------------
class V22ToggleEnvAdapter:
    """High-throughput V22.0 environment adapter wrapping ``GpuVecEnv`` (Triton or ``cuda_native``).

    Exposes:
      - ``obs_dim = 122``, ``num_heads = 6``, ``envs = vec_env.envs``
      - ``reset(force_official=None) -> obs (N, 122)``
      - ``step(actions_6h, *, copy=False) -> (next_obs, final_obs, tail)``
      - ``capture_go_explore_snapshot(env_indices=None)`` / ``restore_go_explore_snapshot(...)``
      - ``airborne_starts`` & ``airborne_blocked`` 4-wheel grounded boost audit telemetry
      - ``last_want_keys_sub0`` / ``last_want_keys_sub1`` for live 8ms rollout recording
    """

    def __init__(
        self,
        vec_env: Any,
        *,
        key_mode: str = "direct",
        action_repeat: int = V22_SUBTICKS,
        enable_rdown_action: bool = False,
        rdown_sustained_2x8ms: bool = True,
        obs_include_raw_steer: bool = False,
        obs_include_one_drift: bool = False,
        grounded_boost_guard: bool = True,
        sboost_protect_nitro_ms: float = 250.0,
        sboost_dual_rlink_ms: float = 0.0,
        pure_time_reward: bool = True,
        max_decision_steps: int | None = None,
        auto_reset: bool | None = None,
        time_penalty_per_step: float = 0.045,
        progress_scale: float = 0.05,
        finish_bonus: float = 50.0,
        fail_penalty: float = 5.0,
        drag_boost_bonus: float = 0.0,
        heavy_wall_slam_kmh: float = 25.0,
        heavy_wall_slam_coef: float = 2.5,
        record_8ms: bool | None = None,
        max_record_steps: int | None = None,
        use_cuda_graph: bool = True,
        use_fused_2x8ms: bool = True,
        track: str | None = None,
        kart: int | None = None,
        centerline: V22CenterlineTable | None = None,
        raceline_json: str | Path | None = None,
        obs_fp32: bool = False,
    ) -> None:
        if key_mode not in V22_KEY_MODES:
            raise ValueError(f"Unsupported key_mode={key_mode!r}; expected one of {V22_KEY_MODES}")
        ar = int(action_repeat)
        if ar not in (1, 2):
            raise ValueError(f"Unsupported action_repeat={ar!r}; expected 1 or 2")

        self.vec_env = vec_env
        self.obs_fp32 = bool(obs_fp32) or str(os.environ.get("KART_OBS_FP32", "0")).strip().lower() in ("1", "true", "yes", "on")
        self.envs = int(vec_env.envs)
        self.n = self.envs
        self.device = torch.device(vec_env.device)
        self.enable_rdown_action = bool(enable_rdown_action)
        self.rdown_sustained_2x8ms = bool(rdown_sustained_2x8ms)
        self.obs_include_one_drift = bool(obs_include_one_drift)
        # 124-d layout appends raw_steer_sign at col 122 and one_drift_flag (f_pack[2]!=0) at col 123
        self.obs_include_raw_steer = bool(obs_include_raw_steer) or self.obs_include_one_drift
        self.obs_dim = (
            V22_OBS_DIM + 2
            if self.obs_include_one_drift
            else ((V22_OBS_DIM + 1) if self.obs_include_raw_steer else V22_OBS_DIM)
        )
        self.num_heads = 8 if self.enable_rdown_action else V22_NUM_HEADS
        self.key_mode = str(key_mode)
        self.action_repeat = ar
        self.decision_ms = int(V22_TICK_MS * ar)
        self.grounded_boost_guard = bool(grounded_boost_guard)
        self.sboost_protect_nitro_ms = max(0.0, float(sboost_protect_nitro_ms))
        self.sboost_dual_rlink_ms = max(0.0, float(sboost_dual_rlink_ms))
        self.raceline_json = str(raceline_json).strip() if raceline_json is not None else ""
        self.pure_time_reward = bool(pure_time_reward)
        self.auto_reset = bool(getattr(vec_env, "auto_reset", True) if auto_reset is None else auto_reset)
        self.time_penalty_per_step = float(time_penalty_per_step)
        self.progress_scale = float(progress_scale)
        self.finish_bonus = float(finish_bonus)
        self.fail_penalty = float(fail_penalty)
        self.drag_boost_bonus = float(drag_boost_bonus)
        self.heavy_wall_slam_kmh = float(heavy_wall_slam_kmh)
        self.heavy_wall_slam_coef = float(heavy_wall_slam_coef)

        base_max_ticks = int(getattr(vec_env, "max_steps", 4000))
        self._max_decision_steps = int(
            max(1, base_max_ticks // self.action_repeat) if max_decision_steps is None else max(1, int(max_decision_steps))
        )
        base_off_ticks = int(getattr(vec_env, "official_max_steps", max(base_max_ticks, 37500)))
        self._official_max_decision_steps = max(self._max_decision_steps, base_off_ticks // self.action_repeat)

        # Adapter owns auto-reset at decision boundaries so sub-tick 0 terminations
        # never wipe pre-reset final_obs before sub-tick 1 completes.
        self._orig_vec_auto_reset = bool(getattr(vec_env, "auto_reset", True))
        vec_env.auto_reset = False

        self._explicit_centerline = (centerline is not None) or bool(self.raceline_json)
        self.assembler = V22ObsAssembler(vec_env, centerline=centerline, raceline_json=raceline_json, obs_fp32=self.obs_fp32)
        self._track_length_m = self._resolve_track_length_m()
        self._asm_obs_buf = self.assembler.obs_buf
        self._asm_final_obs_buf = self.assembler.final_obs_buf
        if self.obs_include_raw_steer:
            self.obs_buf = torch.zeros((self.envs, self.obs_dim), device=self.device, dtype=torch.float32)
            self.final_obs_buf = torch.zeros((self.envs, self.obs_dim), device=self.device, dtype=torch.float32)
        else:
            self.obs_buf = self.assembler.obs_buf
            self.final_obs_buf = self.assembler.final_obs_buf
        self.tail_buf = torch.zeros((self.envs, 6), device=self.device, dtype=torch.float32)

        # Persistent per-env V22 state buffers (zero per-step allocations)
        B = self.envs
        dev = self.device
        self.held_3 = torch.zeros((B, 3), device=dev, dtype=torch.int32)
        self.held_up = torch.zeros((B,), device=dev, dtype=torch.int32)
        self.raw_steer_sign = torch.zeros((B,), device=dev, dtype=torch.float32)
        self.prev_act_6 = torch.zeros((B, V22_NUM_HEADS), device=dev, dtype=torch.float32)
        self.airborne_ticks = torch.zeros((B,), device=dev, dtype=torch.int32)
        self.prev_slip = torch.zeros((B,), device=dev, dtype=torch.float32)
        self.prev_route_dist = torch.zeros((B,), device=dev, dtype=torch.float32)
        self.decision_steps = torch.zeros((B,), device=dev, dtype=torch.int32)
        self.episode_wall_hits = torch.zeros((B,), device=dev, dtype=torch.int32)
        self.episode_rescues = torch.zeros((B,), device=dev, dtype=torch.int32)
        self.episode_heavy_wall_slams = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._last_episode_wall_hits = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._last_episode_rescues = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._last_episode_heavy_wall_slams = torch.zeros((B,), device=dev, dtype=torch.int32)
        self.last_wall_drop_kmh = torch.zeros((B,), device=dev, dtype=torch.float32)
        self.last_speed_kmh = torch.zeros((B,), device=dev, dtype=torch.float32)
        self.last_physics_state = torch.zeros((B,), device=dev, dtype=torch.int32)
        self.last_step_rescued = torch.zeros((B,), device=dev, dtype=torch.int32)

        self._wk_sub0 = torch.zeros((B, 7), device=dev, dtype=torch.int32)
        self._wk_sub1 = torch.zeros((B, 7), device=dev, dtype=torch.int32)
        self._v22_2x8ms_i32 = torch.zeros((B, 8), device=dev, dtype=torch.int32)
        self._v22_2x8ms_f32 = torch.zeros((B, 4), device=dev, dtype=torch.float32)
        self._sub1_active = torch.ones((B,), device=dev, dtype=torch.int32)
        self._done_mask_i32 = torch.zeros((B,), device=dev, dtype=torch.int32)

        # Static input, preallocated scratch & constant buffers (zero per-step allocations, CUDA Graph safe)
        self._act_in_u8 = torch.zeros((B, self.num_heads), device=dev, dtype=torch.uint8)
        self._act_b = torch.zeros((B, self.num_heads), device=dev, dtype=torch.bool)
        self._act_i3 = torch.zeros((B, 3), device=dev, dtype=torch.int32)
        self._prev_held_l = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._prev_held_r = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._cur_l_b = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._rdown_l_eff = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._rdown_r_eff = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._rdown_l_w2 = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._rdown_r_w2 = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._rs_tmp = torch.zeros((B,), device=dev, dtype=torch.float32)
        self._c_pos1_f32 = torch.tensor(1.0, device=dev, dtype=torch.float32)
        self._c_neg1_f32 = torch.tensor(-1.0, device=dev, dtype=torch.float32)
        self._c_zero_f32 = torch.tensor(0.0, device=dev, dtype=torch.float32)
        self._wheel_gt = torch.zeros((B, 4), device=dev, dtype=torch.bool)
        self._all4_grounded = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._eff_nitro = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._eff_exceed = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._eff_sboost = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._sboost_nitro_prot_b = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._sboost_ps34_b = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._sboost_ps10_b = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._sboost_has_inv_b = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._sboost_prot_thr_f32 = torch.tensor(self.sboost_protect_nitro_ms, device=dev, dtype=torch.float32)
        self._sboost_dual_rlink_thr_f32 = torch.tensor(self.sboost_dual_rlink_ms, device=dev, dtype=torch.float32)
        raw_gcap = getattr(
            getattr(self, "assembler", None),
            "drift_max_gauge",
            getattr(vec_env, "drift_max_gauge", 3740.0),
        )
        try:
            _gcap_val = float(raw_gcap)
        except (TypeError, ValueError):
            _gcap_val = 3740.0
        if not math.isfinite(_gcap_val) or _gcap_val <= 0.0:
            _gcap_val = 3740.0
        self._sboost_gcap_95_f32 = torch.tensor(0.95 * _gcap_val, device=dev, dtype=torch.float32)
        self._c3_f32 = torch.tensor(3.0, device=dev, dtype=torch.float32)
        self._c4_f32 = torch.tensor(4.0, device=dev, dtype=torch.float32)
        self._c10_f32 = torch.tensor(10.0, device=dev, dtype=torch.float32)
        self._air_attempt = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._tmp_b0 = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._tmp_b1 = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._prog_before = torch.zeros((B,), device=dev, dtype=torch.float32)
        self._prog_after = torch.zeros((B,), device=dev, dtype=torch.float32)
        self._spd_before = torch.zeros((B,), device=dev, dtype=torch.float32)
        self._spd_mid = torch.zeros((B,), device=dev, dtype=torch.float32)
        self._spd_after = torch.zeros((B,), device=dev, dtype=torch.float32)
        self._ps_mid = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._ps_after = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._rescues_before = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._wall0 = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._wall1 = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._any_wall = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._ended_0 = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._ended_any = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._done_0 = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._sub1_active_b = torch.ones((B,), device=dev, dtype=torch.bool)
        self._is_official = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._eff_max_steps = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._c_term = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._c_trunc = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._done_code = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._outcome_code = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._done_b = torch.zeros((B,), device=dev, dtype=torch.bool)
        self._rew_buf = torch.zeros((B,), device=dev, dtype=torch.float32)
        self._tmp_f32 = torch.zeros((B,), device=dev, dtype=torch.float32)
        self._tmp_i32 = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._scalar_i64 = torch.zeros((), device=dev, dtype=torch.int64)

        self._zeros_i32 = torch.zeros((B,), device=dev, dtype=torch.int32)
        self._ones_i32 = torch.ones((B,), device=dev, dtype=torch.int32)
        self._zeros_f32 = torch.zeros((B,), device=dev, dtype=torch.float32)
        self._c1 = torch.tensor(1, device=dev, dtype=torch.int32)
        self._c2 = torch.tensor(2, device=dev, dtype=torch.int32)
        self._c3 = torch.tensor(3, device=dev, dtype=torch.int32)
        self._c5 = torch.tensor(5, device=dev, dtype=torch.int32)
        self._max_dec_i32 = torch.full((B,), self._max_decision_steps, device=dev, dtype=torch.int32)
        self._off_max_dec_i32 = torch.full((B,), self._official_max_decision_steps, device=dev, dtype=torch.int32)

        # Telemetry accumulators (on-device int64, read only on demand via properties!)
        self._airborne_starts_t = torch.zeros((), device=dev, dtype=torch.int64)
        self._airborne_blocked_t = torch.zeros((), device=dev, dtype=torch.int64)
        self._sboost_nitro_blocked_t = torch.zeros((), device=dev, dtype=torch.int64)
        self._dual_lr_steps_t = torch.zeros((), device=dev, dtype=torch.int64)
        self._rdown_l_steps_t = torch.zeros((), device=dev, dtype=torch.int64)
        self._rdown_r_steps_t = torch.zeros((), device=dev, dtype=torch.int64)

        # Auto-enable zero-sync 8ms recording on small eval/probe envs (envs <= 8); off on large train batches
        # Uses preallocated static device buffers so CUDA Graph replay stays enabled even with record_8ms=True!
        self._record_8ms = (self.envs <= 8) if record_8ms is None else bool(record_8ms)
        self._rec_default_cap = max(
            1,
            int(max_record_steps)
            if max_record_steps is not None
            else max(self._official_max_decision_steps, self._max_decision_steps, 8192),
        )
        self._rec_cap: int = 0
        self._rec_len: int = 0
        self._rec_wk0_buf: torch.Tensor | None = None
        self._rec_wk1_buf: torch.Tensor | None = None
        self._rec_done0_buf: torch.Tensor | None = None
        if self._record_8ms:
            self._ensure_record_buffers(self._rec_default_cap)
        self._track_name = str(track or getattr(vec_env, "track_id", None) or getattr(getattr(vec_env, "trace", None), "get", lambda *_: None)("track") or "village_R01")
        self._kart_id = int(kart if kart is not None else getattr(getattr(vec_env, "options", None), "kart", 1636) or 1636)

        env_graph_flag = str(os.environ.get("KART_V22_STEP_GRAPH", "1")).strip().lower() not in ("0", "false", "no", "off")
        self.use_cuda_graph = bool(use_cuda_graph) and env_graph_flag
        env_fused_2x8ms_flag = str(os.environ.get("KART_V22_FUSED_2X8MS", "1")).strip().lower() not in ("0", "false", "no", "off")
        self.use_fused_2x8ms = bool(use_fused_2x8ms) and env_fused_2x8ms_flag
        self._step_graph: Any = None
        self._step_graph_attempted: bool = False
        self._step_graph_failed: bool = False

        self.last_want_keys_sub0 = self._wk_sub0
        self.last_want_keys_sub1 = self._wk_sub1

    @property
    def max_decision_steps(self) -> int:
        return int(self._max_decision_steps)

    @max_decision_steps.setter
    def max_decision_steps(self, value: int) -> None:
        self._max_decision_steps = max(1, int(value))
        self._max_dec_i32.fill_(self._max_decision_steps)

    @property
    def official_max_decision_steps(self) -> int:
        return int(self._official_max_decision_steps)

    @official_max_decision_steps.setter
    def official_max_decision_steps(self, value: int) -> None:
        self._official_max_decision_steps = max(self._max_decision_steps, int(value))
        self._off_max_dec_i32.fill_(self._official_max_decision_steps)

    # ------------------------------------------------------------------
    # Telemetry & Inspection Properties
    # ------------------------------------------------------------------
    @property
    def airborne_starts(self) -> int:
        return int(self._airborne_starts_t.item())

    @property
    def airborne_blocked(self) -> int:
        return int(self._airborne_blocked_t.item())

    @property
    def sboost_nitro_blocked(self) -> int:
        return int(self._sboost_nitro_blocked_t.item())

    @property
    def dual_lr_steps(self) -> int:
        return int(self._dual_lr_steps_t.item())

    @property
    def rdown_l_steps(self) -> int:
        return int(self._rdown_l_steps_t.item())

    @property
    def rdown_r_steps(self) -> int:
        return int(self._rdown_r_steps_t.item())

    @property
    def dual_boost_auto(self) -> bool:
        return bool(getattr(self.vec_env, "dual_boost_auto", getattr(self.vec_env, "dual_auto", True)))

    def _resolve_track_length_m(self) -> float:
        """Resolve true full-race track length in meters (never silently falling back to 2800m)."""
        env = self.vec_env
        laps = float(
            max(
                1,
                int(
                    getattr(env, "env_laps", None)
                    or getattr(getattr(env, "options", None), "laps", None)
                    or 2
                ),
            )
        )
        tot = getattr(env, "total_route_m", None)
        if isinstance(tot, (int, float)) and float(tot) > 1.0:
            return float(tot)

        # The runtime route metadata is authoritative for calibrated tracks;
        # centerline LUT length may include a different sampling perimeter.
        gpu_meta = getattr(env, "gpu_meta", None)
        meta_lap = gpu_meta.get("lap_distance") if isinstance(gpu_meta, dict) else getattr(gpu_meta, "lap_distance", None)
        if isinstance(meta_lap, (int, float)) and float(meta_lap) > 0.0:
            return float(meta_lap) * laps

        cl = getattr(getattr(self, "assembler", None), "centerline", None)
        cl_is_real = bool(self._explicit_centerline or getattr(env, "gpu_meta", None) is not None)
        if cl is not None and cl_is_real:
            cl_lap = getattr(cl, "total_len", None) or getattr(cl, "lap_length", None)
            if isinstance(cl_lap, (int, float)) and float(cl_lap) > 1.0:
                return float(cl_lap) * laps

        for attr in ("route_len", "lap_length"):
            val = getattr(env, attr, None)
            if isinstance(val, (int, float)) and float(val) > 1.0:
                return float(val) * laps

        for meta_attr in ("meta", "gpu_meta", "route_meta"):
            m = getattr(env, meta_attr, None)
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

        if cl is not None:
            cl_lap = getattr(cl, "total_len", None) or getattr(cl, "lap_length", None)
            if isinstance(cl_lap, (int, float)) and float(cl_lap) > 1.0:
                return float(cl_lap) * laps

        raise RuntimeError("Unable to resolve track_length_m from centerline, vec_env, or route metadata")

    @property
    def track_length_m(self) -> float:
        return float(self._track_length_m)

    def get_slot_collision_stats(self) -> tuple[torch.Tensor, torch.Tensor]:
        """Return per-slot `(episode_wall_hits, episode_rescues)` tensors (zero D2H sync)."""
        return self.episode_wall_hits, self.episode_rescues

    def get_slot_heavy_wall_slams(self) -> torch.Tensor:
        """Return per-slot `episode_heavy_wall_slams` int32 tensor (zero D2H sync)."""
        return self.episode_heavy_wall_slams

    def get_step_telemetry(self) -> dict[str, torch.Tensor]:
        """Return read-only device tensor views for the latest decision step (zero copy, zero D2H sync)."""
        return {
            "wall_drop_kmh": self.last_wall_drop_kmh,
            "speed_kmh": self.last_speed_kmh,
            "physics_state": self.last_physics_state,
            "step_rescued": self.last_step_rescued,
        }

    def _read_speed_kmh_into(self, dst: torch.Tensor) -> torch.Tensor:
        """Read per-slot speed in km/h from `live_device.n_pack[57]` into `dst` (zero alloc, zero sync)."""
        ld = getattr(self.vec_env, "live_device", None)
        n_pack = getattr(ld, "n_pack", None)
        if isinstance(n_pack, torch.Tensor) and n_pack.ndim == 2 and n_pack.shape[0] > 57:
            dst.copy_(n_pack[57, : self.envs])
        else:
            dst.zero_()
        return dst

    def _read_speed_kmh(self) -> torch.Tensor:
        """Read per-slot speed in km/h from `live_device.n_pack[57]` with safe zero fallback (zero sync)."""
        return self._read_speed_kmh_into(self._tmp_f32).clone()

    def _read_physics_state_into(self, dst: torch.Tensor) -> torch.Tensor:
        """Read per-slot physicsState from `live_device.n_pack[35]` into `dst` (zero alloc, zero sync)."""
        ld = getattr(self.vec_env, "live_device", None)
        n_pack = getattr(ld, "n_pack", None)
        if isinstance(n_pack, torch.Tensor) and n_pack.ndim == 2 and n_pack.shape[0] > 35:
            torch.round(n_pack[35, : self.envs], out=self._tmp_f32)
            dst.copy_(self._tmp_f32)
        else:
            dst.zero_()
        return dst

    def _read_physics_state(self) -> torch.Tensor:
        """Read per-slot physicsState from `live_device.n_pack[35]` with safe zero fallback (zero sync)."""
        return self._read_physics_state_into(self._tmp_i32).clone()

    def _read_subtick_wall_hit_into(self, dst: torch.Tensor) -> torch.Tensor:
        """Read per-slot wall collision boolean mask into `dst` (zero alloc, zero sync)."""
        env = self.vec_env
        B = self.envs
        dst.zero_()
        w_flag = getattr(env, "wall_flag", None)
        if isinstance(w_flag, torch.Tensor):
            torch.ne(w_flag[:B], 0, out=self._tmp_b0)
            dst.bitwise_or_(self._tmp_b0)
        w_dec = getattr(env, "dec_wall", None)
        if isinstance(w_dec, torch.Tensor):
            torch.ne(w_dec[:B], 0, out=self._tmp_b0)
            dst.bitwise_or_(self._tmp_b0)
        ld = getattr(env, "live_device", None)
        f_pack = getattr(ld, "f_pack", None)
        if isinstance(f_pack, torch.Tensor) and f_pack.ndim == 2 and f_pack.shape[0] > 25:
            torch.gt(f_pack[25, :B], 0.5, out=self._tmp_b0)
            dst.bitwise_or_(self._tmp_b0)
        return dst

    def _read_subtick_wall_hit(self) -> torch.Tensor:
        """Read per-slot wall collision boolean mask for the just-executed 8ms sub-tick (zero sync)."""
        return self._read_subtick_wall_hit_into(self._tmp_b1).clone()

    def _accumulate_subtick_collisions(
        self,
        active_mask: torch.Tensor | None = None,
        *,
        wall_hit: torch.Tensor | None = None,
    ) -> None:
        """Accumulate per-slot wall hits and rescues without any host sync or heap allocations."""
        env = self.vec_env
        B = self.envs
        if wall_hit is None:
            w_hit = self._read_subtick_wall_hit_into(self._tmp_b1)
        else:
            w_hit = wall_hit
        if active_mask is not None:
            torch.ne(active_mask[:B], 0, out=self._tmp_b0)
            torch.bitwise_and(w_hit, self._tmp_b0, out=self._tmp_b1)
            self._tmp_i32.copy_(self._tmp_b1)
        else:
            self._tmp_i32.copy_(w_hit)
        self.episode_wall_hits.add_(self._tmp_i32)
        env_wh = getattr(env, "wall_hits", None)
        if isinstance(env_wh, torch.Tensor):
            src_wh = env_wh[:B]
            if src_wh.device != self.device or src_wh.dtype != torch.int32:
                self._tmp_i32.copy_(src_wh)
                src_wh = self._tmp_i32
            torch.maximum(self.episode_wall_hits, src_wh, out=self.episode_wall_hits)

        env_resc = getattr(env, "rescues", None)
        if isinstance(env_resc, torch.Tensor):
            src_r = env_resc[:B]
            if src_r.device != self.device or src_r.dtype != torch.int32:
                self._tmp_i32.copy_(src_r)
                src_r = self._tmp_i32
            torch.maximum(self.episode_rescues, src_r, out=self.episode_rescues)
        else:
            dec_r = getattr(env, "dec_rescued", None)
            if isinstance(dec_r, torch.Tensor):
                self._tmp_i32.copy_(dec_r[:B])
                self._tmp_i32.clamp_(min=0)
                if active_mask is not None:
                    torch.eq(active_mask[:B], 0, out=self._tmp_b0)
                    self._tmp_i32.masked_fill_(self._tmp_b0, 0)
                self.episode_rescues.add_(self._tmp_i32)

    def get_audit_stats(self) -> dict[str, int]:
        """Return explicit four-wheel grounded boost, anti-nitro-cut, L+R & #313 repeat_down audit counters."""
        return {
            "airborne_starts": self.airborne_starts,
            "airborne_blocked": self.airborne_blocked,
            "sboost_nitro_blocked": self.sboost_nitro_blocked,
            "dual_lr_steps": self.dual_lr_steps,
            "rdown_l_steps": self.rdown_l_steps,
            "rdown_r_steps": self.rdown_r_steps,
        }

    def reset_audit_counters(self) -> None:
        self._airborne_starts_t.zero_()
        self._airborne_blocked_t.zero_()
        self._sboost_nitro_blocked_t.zero_()
        self._dual_lr_steps_t.zero_()
        self._rdown_l_steps_t.zero_()
        self._rdown_r_steps_t.zero_()

    def _ensure_record_buffers(self, min_cap: int) -> None:
        """Allocate or grow static device 8ms recording buffers (uint8/bool, CUDA Graph friendly)."""
        need = max(1, int(min_cap))
        if self._rec_wk0_buf is not None and self._rec_cap >= need:
            return
        new_cap = max(need, self._rec_cap * 2 if self._rec_cap > 0 else self._rec_default_cap)
        wk0_new = torch.empty((new_cap, self.envs, 7), device=self.device, dtype=torch.uint8)
        wk1_new = torch.empty((new_cap, self.envs, 7), device=self.device, dtype=torch.uint8)
        done0_new = torch.empty((new_cap, self.envs), device=self.device, dtype=torch.bool)
        if self._rec_len > 0 and self._rec_wk0_buf is not None and self._rec_wk1_buf is not None and self._rec_done0_buf is not None:
            n = self._rec_len
            wk0_new[:n].copy_(self._rec_wk0_buf[:n])
            wk1_new[:n].copy_(self._rec_wk1_buf[:n])
            done0_new[:n].copy_(self._rec_done0_buf[:n])
        self._rec_wk0_buf = wk0_new
        self._rec_wk1_buf = wk1_new
        self._rec_done0_buf = done0_new
        self._rec_cap = new_cap

    def _append_recorded_step(self) -> None:
        """Record the just-executed step's static `_wk_sub0`/`_wk_sub1`/`_done_0` into preallocated device slots."""
        idx = self._rec_len
        if self._rec_wk0_buf is None or idx >= self._rec_cap:
            self._ensure_record_buffers(idx + 1)
        assert self._rec_wk0_buf is not None and self._rec_wk1_buf is not None and self._rec_done0_buf is not None
        self._rec_wk0_buf[idx].copy_(self._wk_sub0)
        self._rec_wk1_buf[idx].copy_(self._wk_sub1)
        self._rec_done0_buf[idx].copy_(self._done_0)
        self._rec_len = idx + 1

    def export_strict_8ms_json(
        self,
        out_path: str | Path | None = None,
        *,
        env_idx: int = 0,
        track: str | None = None,
        kart: int | None = None,
        strict: bool = True,
        metadata: dict[str, Any] | None = None,
        max_decision_steps: int | None = None,
    ) -> dict[str, Any]:
        """Export recorded ``8ms`` trajectory for ``env_idx`` to canonical ``kart-ai-live-trajectory-v1`` JSON."""
        if self._rec_len <= 0 or self._rec_wk0_buf is None or self._rec_wk1_buf is None or self._rec_done0_buf is None:
            raise RuntimeError(
                "No 8ms ticks recorded; construct V22ToggleEnvAdapter with record_8ms=True (auto-enabled for envs <= 8) and call step()."
            )
        ei = int(env_idx)
        n_steps = self._rec_len if max_decision_steps is None else min(self._rec_len, max(0, int(max_decision_steps)))
        if n_steps <= 0:
            wk_8ms = np.zeros((0, 7), dtype=np.int32)
        elif self.action_repeat == 1:
            # Native 8ms (ar=1): 1:1 direct export from _rec_wk0_buf with single batched D2H transfer
            wk_8ms = self._rec_wk0_buf[:n_steps, ei, :].detach().cpu().numpy().astype(np.int32, copy=False)
        else:
            # Single batched D2H transfer for the entire episode (zero per-step .cpu()/.numpy()/.item()!)
            wk0_np = self._rec_wk0_buf[:n_steps, ei, :].detach().cpu().numpy().astype(np.int32, copy=False)
            wk1_np = self._rec_wk1_buf[:n_steps, ei, :].detach().cpu().numpy().astype(np.int32, copy=False)
            done0_np = self._rec_done0_buf[:n_steps, ei].detach().cpu().numpy()
            pair = np.empty((n_steps, 2, 7), dtype=np.int32)
            pair[:, 0, :] = wk0_np
            pair[:, 1, :] = wk1_np
            keep = np.ones((n_steps, 2), dtype=bool)
            keep[:, 1] = ~done0_np
            wk_8ms = pair[keep]
        return export_8ms_replay_json(
            wk_8ms,
            track=str(track or self._track_name),
            kart=int(self._kart_id if kart is None else kart),
            laps=int(getattr(self.vec_env, "env_laps", 2)),
            tick_ms=V22_TICK_MS,
            physics_version=getattr(self.vec_env, "physics_version", 2),
            decision_ms=self.decision_ms,
            dual_boost_auto=self.dual_boost_auto,
            strict=strict,
            out_path=out_path,
            audit=self.get_audit_stats(),
            metadata=metadata,
        )

    export_fingering_json = export_strict_8ms_json

    # ------------------------------------------------------------------
    # Reset & 16ms (2x 8ms) Step
    # ------------------------------------------------------------------
    def _fill_extra_obs_dims_into(self, asm_src: torch.Tensor, dst: torch.Tensor) -> None:
        """Zero-alloc, CUDA-Graph-safe copy of base 122-d obs + optional [122]=raw_steer_sign & [123]=one_drift."""
        if not self.obs_include_raw_steer:
            return
        dst[:, :V22_OBS_DIM].copy_(asm_src)
        dst[:, V22_OBS_DIM].copy_(self.raw_steer_sign)
        if self.obs_include_one_drift:
            fp = self.vec_env.live_device.f_pack
            torch.ne(fp[2, : self.envs], self._c_zero_f32, out=self._tmp_b0)
            dst[:, V22_OBS_DIM + 1].copy_(self._tmp_b0)

    def reset(self, force_official: bool | None = None) -> torch.Tensor:
        """Reset all envs and return fresh ``(envs, obs_dim)`` float32 observations."""
        self.vec_env.reset(force_official=force_official)
        self.held_3.zero_()
        self.held_up.zero_()
        self.raw_steer_sign.zero_()
        self.prev_act_6.zero_()
        self.airborne_ticks.zero_()
        self.prev_slip.zero_()
        self.decision_steps.zero_()
        self.episode_wall_hits.zero_()
        self.episode_rescues.zero_()
        self.episode_heavy_wall_slams.zero_()
        self._last_episode_wall_hits.zero_()
        self._last_episode_rescues.zero_()
        self._last_episode_heavy_wall_slams.zero_()
        self.last_wall_drop_kmh.zero_()
        self.last_speed_kmh.zero_()
        self.last_physics_state.zero_()
        self.last_step_rescued.zero_()
        self.prev_route_dist.copy_(self.vec_env.route_dist)
        self.tail_buf.zero_()
        self._rec_len = 0
        self.assembler.compute(
            held_3=self.held_3,
            prev_act_6=self.prev_act_6,
            airborne_ticks=self.airborne_ticks,
            prev_slip=self.prev_slip,
            out=self._asm_obs_buf,
        )
        self._fill_extra_obs_dims_into(self._asm_obs_buf, self.obs_buf)
        self.final_obs_buf.copy_(self.obs_buf)
        return self.obs_buf.clone()

    def _stage_action_u8(self, actions_6h: torch.Tensor | np.ndarray) -> None:
        """Stage caller's 6-head (or 8-head with repeat_down) binary actions into static `self._act_in_u8`."""
        if isinstance(actions_6h, torch.Tensor):
            t = actions_6h if actions_6h.device == self.device else actions_6h.to(device=self.device, non_blocking=True)
        else:
            t = torch.as_tensor(actions_6h, device=self.device)
        if t.ndim != 2 or t.shape != (self.envs, self.num_heads):
            raise ValueError(f"Expected actions of shape ({self.envs}, {self.num_heads}), got {tuple(t.shape)}")
        if t.dtype == torch.uint8:
            if t.data_ptr() != self._act_in_u8.data_ptr():
                self._act_in_u8.copy_(t)
        elif t.is_floating_point():
            torch.gt(t, 0.5, out=self._act_b)
            self._act_in_u8.copy_(self._act_b)
        else:
            torch.ne(t, 0, out=self._act_b)
            self._act_in_u8.copy_(self._act_b)

    def _compute_pure_time_reward_into(
        self,
        prog_before: torch.Tensor,
        prog_after: torch.Tensor,
        ended_code: torch.Tensor,
        out: torch.Tensor,
    ) -> torch.Tensor:
        """In-place pure progress/time differential reward + terminal finish/fail signals (zero alloc)."""
        torch.sub(prog_after, prog_before, out=out)
        out.clamp_(-20.0, 40.0)
        out.mul_(self.progress_scale)
        out.sub_(self.time_penalty_per_step)
        torch.eq(ended_code, 1, out=self._tmp_b0)
        torch.add(out, self.finish_bonus, out=self._tmp_f32)
        torch.where(self._tmp_b0, self._tmp_f32, out, out=out)
        torch.eq(ended_code, 2, out=self._tmp_b0)
        torch.eq(ended_code, 3, out=self._tmp_b1)
        self._tmp_b0.bitwise_or_(self._tmp_b1)
        torch.sub(out, self.fail_penalty, out=self._tmp_f32)
        torch.where(self._tmp_b0, self._tmp_f32, out, out=out)
        return out

    def _adapter_state_tensors(self) -> dict[str, torch.Tensor]:
        d = {
            "held_3": self.held_3,
            "held_up": self.held_up,
            "raw_steer_sign": self.raw_steer_sign,
            "prev_act_6": self.prev_act_6,
            "airborne_ticks": self.airborne_ticks,
            "prev_slip": self.prev_slip,
            "prev_route_dist": self.prev_route_dist,
            "decision_steps": self.decision_steps,
            "episode_wall_hits": self.episode_wall_hits,
            "episode_rescues": self.episode_rescues,
            "episode_heavy_wall_slams": self.episode_heavy_wall_slams,
            "_last_episode_wall_hits": self._last_episode_wall_hits,
            "_last_episode_rescues": self._last_episode_rescues,
            "_last_episode_heavy_wall_slams": self._last_episode_heavy_wall_slams,
            "last_wall_drop_kmh": self.last_wall_drop_kmh,
            "last_speed_kmh": self.last_speed_kmh,
            "last_physics_state": self.last_physics_state,
            "last_step_rescued": self.last_step_rescued,
            "obs_buf": self.obs_buf,
            "final_obs_buf": self.final_obs_buf,
            "tail_buf": self.tail_buf,
            "_wk_sub0": self._wk_sub0,
            "_wk_sub1": self._wk_sub1,
            "_v22_2x8ms_i32": self._v22_2x8ms_i32,
            "_v22_2x8ms_f32": self._v22_2x8ms_f32,
            "_sub1_active": self._sub1_active,
            "_done_mask_i32": self._done_mask_i32,
            "_airborne_starts_t": self._airborne_starts_t,
            "_airborne_blocked_t": self._airborne_blocked_t,
            "_sboost_nitro_blocked_t": self._sboost_nitro_blocked_t,
            "_dual_lr_steps_t": self._dual_lr_steps_t,
            "_rdown_l_steps_t": self._rdown_l_steps_t,
            "_rdown_r_steps_t": self._rdown_r_steps_t,
            "_act_in_u8": self._act_in_u8,
        }
        if self.obs_include_raw_steer:
            d["_asm_obs_buf"] = self._asm_obs_buf
            d["_asm_final_obs_buf"] = self._asm_final_obs_buf
        return d

    def _can_use_step_graph(self, ray_frac_override: torch.Tensor | None) -> bool:
        return bool(
            self.use_cuda_graph
            and self.device.type == "cuda"
            and (ray_frac_override is None)
            and (not self._step_graph_failed)
        )

    def _capture_step_graph(self) -> Any:
        """Lazily capture the full 16ms decision step (static `_act_in_u8` -> outputs) into 1 CUDA Graph."""
        if self._step_graph_attempted:
            return self._step_graph
        self._step_graph_attempted = True
        env = self.vec_env
        use_graph_state_api = hasattr(env, "_save_graph_capture_state") and hasattr(env, "_restore_graph_capture_state")
        use_snap_api = hasattr(env, "capture_snapshot") and hasattr(env, "restore_snapshot")
        if not (use_graph_state_api or use_snap_api):
            self._step_graph_failed = True
            return None

        adapter_tensors = self._adapter_state_tensors()
        with torch.inference_mode(False), torch.no_grad():
            env_saved = env._save_graph_capture_state() if use_graph_state_api else env.capture_snapshot()
            adapter_saved = {k: t.clone() for k, t in adapter_tensors.items()}
            try:
                self._act_in_u8.zero_()
                stream = torch.cuda.Stream(device=self.device)
                stream.wait_stream(torch.cuda.current_stream(self.device))
                with torch.cuda.stream(stream):
                    for _ in range(2):
                        self._step_core(ray_frac_override=None, for_graph=True)
                torch.cuda.current_stream(self.device).wait_stream(stream)

                # Restore exact clean state before graph capture so warmup side-effects never leak
                if use_graph_state_api:
                    env._restore_graph_capture_state(env_saved)
                else:
                    env.restore_snapshot(env_saved)
                for k, saved_t in adapter_saved.items():
                    adapter_tensors[k].copy_(saved_t)
                self._act_in_u8.zero_()

                graph = torch.cuda.CUDAGraph()
                with torch.cuda.graph(graph):
                    self._step_core(ray_frac_override=None, for_graph=True)
                self._step_graph = graph
            except RuntimeError:
                self._step_graph = None
                self._step_graph_failed = True
            finally:
                if use_graph_state_api:
                    env._restore_graph_capture_state(env_saved)
                else:
                    env.restore_snapshot(env_saved)
                for k, saved_t in adapter_saved.items():
                    adapter_tensors[k].copy_(saved_t)
                del adapter_saved, env_saved
        return self._step_graph

    def _call_vec_step_wk(
        self,
        wk: torch.Tensor,
        *,
        active_mask: torch.Tensor | None,
        for_graph: bool,
    ) -> None:
        env = self.vec_env
        if for_graph and not getattr(env, "is_cuda_native", False):
            try:
                if active_mask is None:
                    env.step_want_keys(wk, copy=False, solver_fast=True, use_graph=False)
                else:
                    env.step_want_keys(wk, copy=False, solver_fast=True, active_mask=active_mask, use_graph=False)
                return
            except TypeError:
                pass
        if active_mask is None:
            env.step_want_keys(wk, copy=False, solver_fast=True)
        else:
            env.step_want_keys(wk, copy=False, solver_fast=True, active_mask=active_mask)

    def _step_core(
        self,
        *,
        ray_frac_override: torch.Tensor | None = None,
        for_graph: bool = False,
    ) -> None:
        """Zero-allocation, in-place 16ms (2x 8ms) decision step reading static `self._act_in_u8`."""
        env = self.vec_env
        ld = env.live_device
        B = self.envs
        torch.ne(self._act_in_u8, 0, out=self._act_b)
        self._act_i3.copy_(self._act_b[:, :3])

        # 1. Snapshot previous L/R held flags, update persistent L / R / Drift held states (L+R natively allowed!)
        torch.ne(self.held_3[:, 0], 0, out=self._prev_held_l)
        torch.ne(self.held_3[:, 1], 0, out=self._prev_held_r)
        if self.key_mode == "direct":
            self.held_3.copy_(self._act_i3)
        else:
            self.held_3.bitwise_xor_(self._act_i3)

        # 1a. V23.1 Stateless dual-hold anti-drift-break latch (enable_rdown_action=True):
        #     kart_megakernel.cu:1277/1321 breaks drift on ANY 1->0 L/R release during dual-hold (L&R).
        #     Preserve L=1 & R=1 while Shift (held_3[:, 2]) remains held if previous step was dual-held;
        #     naturally releases the instant Shift goes 0 or on reset (zero-alloc, CUDA-Graph safe).
        if self.enable_rdown_action:
            torch.bitwise_and(self._prev_held_l, self._prev_held_r, out=self._tmp_b0)
            torch.ne(self.held_3[:, 2], 0, out=self._tmp_b1)
            self._tmp_b0.bitwise_and_(self._tmp_b1)
            self.held_3[:, 0].masked_fill_(self._tmp_b0, 1)
            self.held_3[:, 1].masked_fill_(self._tmp_b0, 1)

        # 1b. Optional #313 repeat_down (8-head: col 6=RDown_L, col 7=RDown_R while Shift or one_drift is active)
        self._rdown_l_eff.zero_()
        self._rdown_r_eff.zero_()
        self._rdown_l_w2.zero_()
        self._rdown_r_w2.zero_()
        if self.enable_rdown_action:
            torch.ne(self.held_3[:, 2], 0, out=self._tmp_b0)  # held_drift == 1
            if isinstance(getattr(ld, "f_pack", None), torch.Tensor) and ld.f_pack.ndim == 2 and ld.f_pack.shape[0] > 2:
                torch.ne(ld.f_pack[2, :B], self._c_zero_f32, out=self._tmp_b1)
                self._tmp_b0.bitwise_or_(self._tmp_b1)
            req_rl = self._act_b[:, 6]
            req_rr = self._act_b[:, 7]
            # Mutually exclusive tie-break when both requested: flip opposite to current raw_steer_sign
            torch.le(self.raw_steer_sign, 0.0, out=self._tmp_b1)
            torch.logical_not(req_rr, out=self._rdown_l_eff)
            self._rdown_l_eff.bitwise_or_(self._tmp_b1)
            self._rdown_l_eff.bitwise_and_(req_rl)
            self._rdown_l_eff.bitwise_and_(self._tmp_b0)

            torch.logical_not(self._rdown_l_eff, out=self._rdown_r_eff)
            self._rdown_r_eff.bitwise_and_(req_rr)
            self._rdown_r_eff.bitwise_and_(self._tmp_b0)

            # Force L=1 & R=1 while keeping Drift=1 on any active repeat_down so drift never breaks!
            torch.bitwise_or(self._rdown_l_eff, self._rdown_r_eff, out=self._tmp_b1)
            self.held_3[:, 0].masked_fill_(self._tmp_b1, 1)
            self.held_3[:, 1].masked_fill_(self._tmp_b1, 1)

            # Exact #313 lossless strict=True want_keys==2 conditions:
            #   - wk0[:,2]=2 iff rdown_l_eff & (prev_l | ~prev_r)
            #   - wk0[:,3]=2 iff rdown_r_eff & prev_r
            torch.logical_not(self._prev_held_r, out=self._tmp_b1)
            self._tmp_b1.bitwise_or_(self._prev_held_l)
            torch.bitwise_and(self._rdown_l_eff, self._tmp_b1, out=self._rdown_l_w2)
            torch.bitwise_and(self._rdown_r_eff, self._prev_held_r, out=self._rdown_r_w2)

            torch.sum(self._rdown_l_eff, dim=0, out=self._scalar_i64)
            self._rdown_l_steps_t.add_(self._scalar_i64)
            torch.sum(self._rdown_r_eff, dim=0, out=self._scalar_i64)
            self._rdown_r_steps_t.add_(self._scalar_i64)

        torch.ne(self.held_3[:, 0], 0, out=self._tmp_b0)
        torch.ne(self.held_3[:, 1], 0, out=self._tmp_b1)
        self._tmp_b0.bitwise_and_(self._tmp_b1)
        torch.sum(self._tmp_b0, dim=0, out=self._scalar_i64)
        self._dual_lr_steps_t.add_(self._scalar_i64)

        # 2. 4-wheel grounded conservative boost audit BEFORE sub-tick 0 ignition
        torch.gt(ld.s["hit"][:B, :4], 0.5, out=self._wheel_gt)
        torch.all(self._wheel_gt, dim=1, out=self._all4_grounded)
        self.airborne_ticks.add_(1)
        self.airborne_ticks.masked_fill_(self._all4_grounded, 0)

        req_nitro = self._act_b[:, V22_ACT_NITRO]
        req_exceed = self._act_b[:, V22_ACT_EXCEED]
        req_sboost = self._act_b[:, V22_ACT_SBOOST]

        # Detect genuine airborne boost-start attempts (Nitro / Exceed / SBoost while b50 window active)
        torch.gt(ld.n_pack[34, :B], 0.0, out=self._tmp_b0)
        torch.bitwise_and(req_sboost, self._tmp_b0, out=self._air_attempt)
        self._air_attempt.bitwise_or_(req_nitro)
        self._air_attempt.bitwise_or_(req_exceed)
        torch.logical_not(self._all4_grounded, out=self._tmp_b0)
        self._air_attempt.bitwise_and_(self._tmp_b0)
        torch.sum(self._air_attempt, dim=0, out=self._scalar_i64)
        if self.grounded_boost_guard:
            self._airborne_blocked_t.add_(self._scalar_i64)
            torch.bitwise_and(req_nitro, self._all4_grounded, out=self._eff_nitro)
            torch.bitwise_and(req_exceed, self._all4_grounded, out=self._eff_exceed)
            torch.bitwise_and(req_sboost, self._all4_grounded, out=self._eff_sboost)
        else:
            self._airborne_starts_t.add_(self._scalar_i64)
            self._eff_nitro.copy_(req_nitro)
            self._eff_exceed.copy_(req_exceed)
            self._eff_sboost.copy_(req_sboost)

        # Protect single Nitro through its configured timer. Dual Nitro may
        # hand off only during one_drift with inventory, <=900ms remaining, or
        # >=55% gauge; a straight-line cancellation stays blocked above 250ms.
        if self.sboost_protect_nitro_ms > 0.0 or self.sboost_dual_rlink_ms > 0.0:
            ps_cur = ld.n_pack[35, :B]
            rem_cur = ld.n_pack[36, :B]
            b50_cur = ld.n_pack[34, :B]
            if self.sboost_protect_nitro_ms > 0.0:
                torch.eq(ps_cur, self._c3_f32, out=self._sboost_ps34_b)
                torch.eq(ps_cur, self._c4_f32, out=self._tmp_b0)
                self._sboost_ps34_b.bitwise_or_(self._tmp_b0)
                torch.gt(rem_cur, self._sboost_prot_thr_f32, out=self._tmp_b0)
                self._sboost_ps34_b.bitwise_and_(self._tmp_b0)
            else:
                self._sboost_ps34_b.zero_()

            torch.eq(ps_cur, self._c10_f32, out=self._sboost_ps10_b)
            nitro_t = getattr(env, "nitro", None)
            if isinstance(nitro_t, torch.Tensor):
                torch.ge(nitro_t[:B], 1, out=self._sboost_has_inv_b)
            else:
                self._sboost_has_inv_b.zero_()
            torch.add(ld.n_pack[3, :B], ld.n_pack[2, :B], out=self._tmp_f32)
            torch.ge(self._tmp_f32, self._sboost_gcap_95_f32, out=self._tmp_b0)
            self._sboost_has_inv_b.bitwise_or_(self._tmp_b0)
            if isinstance(getattr(ld, "f_pack", None), torch.Tensor) and ld.f_pack.ndim == 2 and ld.f_pack.shape[0] > 2:
                torch.ne(ld.f_pack[2, :B], self._c_zero_f32, out=self._tmp_b1)
            else:
                self._tmp_b1.zero_()
            torch.add(ld.n_pack[3, :B], ld.n_pack[2, :B], out=self._tmp_f32)
            self._tmp_f32.div_(float(getattr(env, "drift_max_gauge", 4000.0) or 4000.0))
            self._sboost_ps10_b.copy_(dual_nitro_sboost_protected(
                ps_cur,
                rem_cur,
                self._tmp_b1,
                self._sboost_has_inv_b,
                self._tmp_f32,
                sboost_protect_nitro_ms=self.sboost_protect_nitro_ms,
                sboost_dual_rlink_ms=self.sboost_dual_rlink_ms,
            ))

            torch.bitwise_or(self._sboost_ps34_b, self._sboost_ps10_b, out=self._sboost_nitro_prot_b)
            torch.gt(b50_cur, self._c_zero_f32, out=self._tmp_b0)
            self._sboost_nitro_prot_b.bitwise_and_(self._tmp_b0)
            torch.bitwise_and(self._eff_sboost, self._sboost_nitro_prot_b, out=self._tmp_b1)
            torch.sum(self._tmp_b1, dim=0, out=self._scalar_i64)
            self._sboost_nitro_blocked_t.add_(self._scalar_i64)
            torch.logical_not(self._sboost_nitro_prot_b, out=self._tmp_b0)
            self._eff_sboost.bitwise_and_(self._tmp_b0)

        # 3. Stage sub-tick 0 & sub-tick 1 (N, 7) want_keys (zero heap allocations)
        wk0 = self._wk_sub0
        torch.ne(self.held_up, 0, out=self._tmp_b0)
        self._tmp_b0.bitwise_and_(self._eff_sboost)
        wk0[:, 0].fill_(1)
        wk0[:, 0].masked_fill_(self._tmp_b0, 2)
        wk0[:, 1].zero_()
        wk0[:, 2:5].copy_(self.held_3)
        if self.enable_rdown_action:
            wk0[:, 2].masked_fill_(self._rdown_l_w2, 2)
            wk0[:, 3].masked_fill_(self._rdown_r_w2, 2)
        wk0[:, 5].zero_()
        wk0[:, 5].masked_fill_(self._eff_nitro, 3)
        wk0[:, 6].zero_()
        wk0[:, 6].masked_fill_(self._eff_exceed, 3)

        # 3b. Exact kart_megakernel.cu / official JS active steer tracking: raw_steer_sign in {-1, 0, +1}
        # Dispatch order: 2a left normal (wk0[:,2]!=2) -> 3 right (wk0[:,3]) -> 2b left repeat_down (wk0[:,2]==2)
        # Step 2a: left normal
        torch.ne(wk0[:, 2], 0, out=self._tmp_b0)  # w_l
        torch.ne(self._tmp_b0, self._prev_held_l, out=self._tmp_b1)
        if self.enable_rdown_action:
            torch.logical_not(self._rdown_l_w2, out=self._cur_l_b)
            self._tmp_b1.bitwise_and_(self._cur_l_b)  # ev_l
        torch.where(self._prev_held_r, self._c_neg1_f32, self._c_zero_f32, out=self._rs_tmp)
        torch.where(self._tmp_b0, self._c_pos1_f32, self._rs_tmp, out=self._rs_tmp)
        torch.where(self._tmp_b1, self._rs_tmp, self.raw_steer_sign, out=self.raw_steer_sign)
        torch.where(self._tmp_b1, self._tmp_b0, self._prev_held_l, out=self._cur_l_b)
        # Step 3: right (normal edge OR wk0[:,3]==2)
        torch.ne(wk0[:, 3], 0, out=self._tmp_b0)  # w_r
        torch.ne(self._tmp_b0, self._prev_held_r, out=self._tmp_b1)
        if self.enable_rdown_action:
            self._tmp_b1.bitwise_or_(self._rdown_r_w2)  # ev_r
        torch.where(self._cur_l_b, self._c_pos1_f32, self._c_zero_f32, out=self._rs_tmp)
        torch.where(self._tmp_b0, self._c_neg1_f32, self._rs_tmp, out=self._rs_tmp)
        torch.where(self._tmp_b1, self._rs_tmp, self.raw_steer_sign, out=self.raw_steer_sign)
        # Step 2b: deferred left repeat_down (wk0[:,2]==2) LAST
        if self.enable_rdown_action:
            self.raw_steer_sign.masked_fill_(self._rdown_l_w2, 1.0)

        wk1 = self._wk_sub1
        wk1[:, 0].fill_(1)
        wk1[:, 1].zero_()
        wk1[:, 2:5].copy_(self.held_3)
        if self.enable_rdown_action and self.rdown_sustained_2x8ms:
            wk1[:, 2].masked_fill_(self._rdown_l_eff, 2)
            wk1[:, 3].masked_fill_(self._rdown_r_eff, 2)
        wk1[:, 5].zero_()
        wk1[:, 6].zero_()

        self._prog_before.copy_(self.prev_route_dist)
        fused_1x8ms_fn = (
            getattr(env, "_cuda_native_v22_step_1x8ms", None)
            if (self.action_repeat == 1 and self.use_fused_2x8ms)
            else None
        )
        fused_2x8ms_fn = (
            getattr(env, "_cuda_native_v22_step_2x8ms", None)
            if (self.action_repeat == 2 and self.use_fused_2x8ms)
            else None
        )
        if self.action_repeat == 1 and callable(fused_1x8ms_fn):
            # 4 (Fused Native 8ms ar=1): 1 register-resident 1x8ms CUDA megakernel launch + telemetry writeback (0-ULP!)
            fused_1x8ms_fn(
                wk0,
                active_mask=None,
                heavy_wall_slam_kmh=self.heavy_wall_slam_kmh,
                out_i32=self._v22_2x8ms_i32,
                out_f32=self._v22_2x8ms_f32,
            )
            self.held_up.fill_(1)
            oi = self._v22_2x8ms_i32
            of = self._v22_2x8ms_f32
            self.episode_wall_hits.add_(oi[:, 0])
            env_wh = getattr(env, "wall_hits", None)
            if isinstance(env_wh, torch.Tensor):
                src_wh = env_wh[:B]
                if src_wh.device != self.device or src_wh.dtype != torch.int32:
                    self._tmp_i32.copy_(src_wh)
                    src_wh = self._tmp_i32
                torch.maximum(self.episode_wall_hits, src_wh, out=self.episode_wall_hits)
            self.episode_heavy_wall_slams.add_(oi[:, 1])
            torch.ne(oi[:, 2], 0, out=self._done_0)
            self._sub1_active.zero_()
            self._ended_0.copy_(oi[:, 7])
            self._ended_any.copy_(oi[:, 3])
            self.last_physics_state.copy_(oi[:, 4])
            self.last_step_rescued.copy_(oi[:, 5])
            self.episode_rescues.add_(oi[:, 5])
            env_resc = getattr(env, "rescues", None)
            if isinstance(env_resc, torch.Tensor):
                src_r = env_resc[:B]
                if src_r.device != self.device or src_r.dtype != torch.int32:
                    self._tmp_i32.copy_(src_r)
                    src_r = self._tmp_i32
                torch.maximum(self.episode_rescues, src_r, out=self.episode_rescues)
            self.last_wall_drop_kmh.copy_(of[:, 0])
            self.last_speed_kmh.copy_(of[:, 2])
        elif self.action_repeat == 1:
            # 4 (Native 8ms ar=1 fallback): single 8ms sub-tick execution + single-tick collision telemetry
            self._read_speed_kmh_into(self._spd_before)
            self._rescues_before.copy_(self.episode_rescues)

            self._call_vec_step_wk(wk0, active_mask=None, for_graph=for_graph)
            self.held_up.fill_(1)
            self._read_subtick_wall_hit_into(self._wall0)
            self._read_speed_kmh_into(self._spd_mid)
            self._read_physics_state_into(self._ps_mid)
            self._accumulate_subtick_collisions(None, wall_hit=self._wall0)
            self._ended_0.copy_(env.ended[:B])
            torch.ne(self._ended_0, 0, out=self._done_0)
            self._sub1_active.zero_()
            self._ended_any.copy_(self._ended_0)

            self._any_wall.copy_(self._wall0)
            self.last_speed_kmh.copy_(self._spd_mid)
            self.last_physics_state.copy_(self._ps_mid)
            torch.sub(self._spd_before, self._spd_mid, out=self.last_wall_drop_kmh)
            self.last_wall_drop_kmh.clamp_(min=0.0)
            torch.logical_not(self._any_wall, out=self._tmp_b0)
            self.last_wall_drop_kmh.masked_fill_(self._tmp_b0, 0.0)
            torch.sub(self.episode_rescues, self._rescues_before, out=self.last_step_rescued)
            self.last_step_rescued.clamp_(min=0)

            torch.gt(self.last_wall_drop_kmh, self.heavy_wall_slam_kmh, out=self._tmp_b0)
            self._tmp_b0.bitwise_and_(self._any_wall)
            self._tmp_i32.copy_(self._tmp_b0)
            self.episode_heavy_wall_slams.add_(self._tmp_i32)
        elif callable(fused_2x8ms_fn):
            # 4+5 (Fused): Single register-resident 2x8ms CUDA megakernel launch + telemetry writeback
            # (wk0/wk1 are fully determined before sub-tick 0; wk1 has up=1, nitro=0, exceed=0 so 4w boost guard is 100% preserved)
            fused_2x8ms_fn(
                wk0,
                wk1,
                active_mask=None,
                heavy_wall_slam_kmh=self.heavy_wall_slam_kmh,
                out_i32=self._v22_2x8ms_i32,
                out_f32=self._v22_2x8ms_f32,
            )
            self.held_up.fill_(1)
            oi = self._v22_2x8ms_i32
            of = self._v22_2x8ms_f32
            self.episode_wall_hits.add_(oi[:, 0])
            env_wh = getattr(env, "wall_hits", None)
            if isinstance(env_wh, torch.Tensor):
                src_wh = env_wh[:B]
                if src_wh.device != self.device or src_wh.dtype != torch.int32:
                    self._tmp_i32.copy_(src_wh)
                    src_wh = self._tmp_i32
                torch.maximum(self.episode_wall_hits, src_wh, out=self.episode_wall_hits)
            self.episode_heavy_wall_slams.add_(oi[:, 1])
            torch.ne(oi[:, 2], 0, out=self._done_0)
            torch.logical_not(self._done_0, out=self._sub1_active)
            self._ended_0.copy_(oi[:, 7])
            self._ended_any.copy_(oi[:, 3])
            self.last_physics_state.copy_(oi[:, 4])
            self.last_step_rescued.copy_(oi[:, 5])
            self.episode_rescues.add_(oi[:, 5])
            env_resc = getattr(env, "rescues", None)
            if isinstance(env_resc, torch.Tensor):
                src_r = env_resc[:B]
                if src_r.device != self.device or src_r.dtype != torch.int32:
                    self._tmp_i32.copy_(src_r)
                    src_r = self._tmp_i32
                torch.maximum(self.episode_rescues, src_r, out=self.episode_rescues)
            self.last_wall_drop_kmh.copy_(of[:, 0])
            self.last_speed_kmh.copy_(of[:, 2])
        else:
            self._read_speed_kmh_into(self._spd_before)
            self._rescues_before.copy_(self.episode_rescues)

            # 4. Execute sub-tick 0 (8ms, solver_fast=True -> skips obs/lidar!)
            self._call_vec_step_wk(wk0, active_mask=None, for_graph=for_graph)
            self.held_up.fill_(1)
            self._read_subtick_wall_hit_into(self._wall0)
            self._read_speed_kmh_into(self._spd_mid)
            self._read_physics_state_into(self._ps_mid)
            self._accumulate_subtick_collisions(None, wall_hit=self._wall0)
            self._ended_0.copy_(env.ended[:B])
            torch.ne(self._ended_0, 0, out=self._done_0)
            torch.logical_not(self._done_0, out=self._sub1_active)

            # 5. Execute sub-tick 1 (8ms, solver_fast=True, masked so sub-tick 0 finishers stay frozen!)
            self._call_vec_step_wk(wk1, active_mask=self._sub1_active, for_graph=for_graph)
            torch.ne(self._sub1_active, 0, out=self._sub1_active_b)
            self._read_subtick_wall_hit_into(self._wall1)
            self._wall1.bitwise_and_(self._sub1_active_b)
            self._read_speed_kmh_into(self._spd_after)
            self._read_physics_state_into(self._ps_after)
            self._accumulate_subtick_collisions(self._sub1_active, wall_hit=self._wall1)

            torch.bitwise_or(self._wall0, self._wall1, out=self._any_wall)
            torch.minimum(self._spd_mid, self._spd_after, out=self._tmp_f32)
            torch.where(self._sub1_active_b, self._tmp_f32, self._spd_mid, out=self._tmp_f32)
            torch.where(self._sub1_active_b, self._spd_after, self._spd_mid, out=self.last_speed_kmh)
            torch.where(self._sub1_active_b, self._ps_after, self._ps_mid, out=self.last_physics_state)
            torch.sub(self._spd_before, self._tmp_f32, out=self.last_wall_drop_kmh)
            self.last_wall_drop_kmh.clamp_(min=0.0)
            torch.logical_not(self._any_wall, out=self._tmp_b0)
            self.last_wall_drop_kmh.masked_fill_(self._tmp_b0, 0.0)
            torch.sub(self.episode_rescues, self._rescues_before, out=self.last_step_rescued)
            self.last_step_rescued.clamp_(min=0)

            torch.gt(self.last_wall_drop_kmh, self.heavy_wall_slam_kmh, out=self._tmp_b0)
            self._tmp_b0.bitwise_and_(self._any_wall)
            self._tmp_i32.copy_(self._tmp_b0)
            self.episode_heavy_wall_slams.add_(self._tmp_i32)
            torch.where(self._done_0, self._ended_0, env.ended[:B], out=self._ended_any)

        # Track executed actions for T3 prev_action & T1 prev_sboost
        # P2-2: Clear raw_steer_sign on non-terminal rescue so steering state matches post-rescue physics
        torch.gt(self.last_step_rescued, 0, out=self._tmp_b0)
        self.raw_steer_sign.masked_fill_(self._tmp_b0, 0.0)
        self.prev_act_6[:, :3].copy_(self.held_3)
        self.prev_act_6[:, 3].copy_(self._eff_nitro)
        self.prev_act_6[:, 4].copy_(self._eff_exceed)
        self.prev_act_6[:, 5].copy_(self._eff_sboost)

        # 6. Decision-step counters, termination/truncation (done==1 vs done==2), and reward
        self.decision_steps.add_(1)
        self._prog_after.copy_(env.route_dist[:B])
        self.prev_route_dist.copy_(self._prog_after)

        torch.ne(env.official[:B], 0, out=self._is_official)
        torch.where(self._is_official, self._off_max_dec_i32, self._max_dec_i32, out=self._eff_max_steps)
        torch.ne(self._ended_any, 0, out=self._c_term)
        torch.ge(self.decision_steps, self._eff_max_steps, out=self._c_trunc)
        torch.logical_not(self._c_term, out=self._tmp_b0)
        self._c_trunc.bitwise_and_(self._tmp_b0)

        self._done_code.zero_()
        self._done_code.masked_fill_(self._c_trunc, 2)
        self._done_code.masked_fill_(self._c_term, 1)

        self._outcome_code.zero_()
        self._outcome_code.masked_fill_(self._c_trunc, 5)
        torch.eq(self._ended_any, 3, out=self._tmp_b0)
        self._outcome_code.masked_fill_(self._tmp_b0, 3)
        torch.eq(self._ended_any, 2, out=self._tmp_b0)
        self._outcome_code.masked_fill_(self._tmp_b0, 2)
        torch.eq(self._ended_any, 1, out=self._tmp_b0)
        self._outcome_code.masked_fill_(self._tmp_b0, 1)

        if self.pure_time_reward:
            self._compute_pure_time_reward_into(self._prog_before, self._prog_after, self._ended_any, self._rew_buf)
            if self.heavy_wall_slam_coef > 0.0:
                torch.sub(self.last_wall_drop_kmh, self.heavy_wall_slam_kmh, out=self._tmp_f32)
                self._tmp_f32.div_(100.0)
                self._tmp_f32.clamp_(min=0.0)
                self._tmp_f32.mul_(self.heavy_wall_slam_coef)
                self._rew_buf.sub_(self._tmp_f32)
        else:
            self._rew_buf.copy_(env.tail_buf[:B, 0])

        if self.drag_boost_bonus != 0.0:
            ld = env.live_device
            torch.eq(self.last_physics_state, 2, out=self._tmp_b0)
            torch.ne(ld.f_pack[2, :B], self._c_zero_f32, out=self._tmp_b1)
            self._tmp_b0.bitwise_and_(self._tmp_b1)
            torch.ge(self.last_speed_kmh, 290.0, out=self._tmp_b1)
            self._tmp_b0.bitwise_and_(self._tmp_b1)
            self._tmp_b0.bitwise_and_(self._all4_grounded)
            torch.eq(self._ended_any, 0, out=self._tmp_b1)
            self._tmp_b0.bitwise_and_(self._tmp_b1)
            self._rew_buf.add_(self._tmp_b0, alpha=self.drag_boost_bonus)

        self.tail_buf[:, 0].copy_(self._rew_buf)
        self.tail_buf[:, 1].copy_(self._done_code)
        self.tail_buf[:, 2].copy_(self._outcome_code)
        self.tail_buf[:, 3].copy_(self._prog_after)
        self.tail_buf[:, 4].copy_(self.decision_steps)
        self.tail_buf[:, 5].copy_(env.race_ms[:B])

        # 7. Assemble 122-d (or 123-d with raw_steer_sign) PRE-RESET observation ONCE -> final_obs_buf & obs_buf
        self.assembler.compute(
            held_3=self.held_3,
            prev_act_6=self.prev_act_6,
            airborne_ticks=self.airborne_ticks,
            prev_slip=self.prev_slip,
            out=self._asm_final_obs_buf,
            ray_frac_override=ray_frac_override,
        )
        self._fill_extra_obs_dims_into(self._asm_final_obs_buf, self.final_obs_buf)
        self.obs_buf.copy_(self.final_obs_buf)

        self._last_episode_wall_hits.copy_(self.episode_wall_hits)
        self._last_episode_rescues.copy_(self.episode_rescues)
        self._last_episode_heavy_wall_slams.copy_(self.episode_heavy_wall_slams)

        # 8. Auto-reset done (done==1 or done==2) envs in-place and refresh ONLY reset rows' post-reset obs
        if self.auto_reset:
            torch.ne(self._done_code, 0, out=self._done_b)
            self._done_mask_i32.copy_(self._done_b)
            try:
                env._run_reset_And_observe(self._done_mask_i32, None, observe=False, clear_ordered=False)
            except TypeError:
                try:
                    env._run_reset_And_observe(self._done_mask_i32, None, observe=False)
                except TypeError:
                    env._run_reset_And_observe(self._done_mask_i32, None)
            self._reset_done_adapter_state()

            # Masked in-place refresh of ONLY reset rows (zero D2H sync, zero ray work & zero prev_slip mutation on running envs!)
            if self.obs_include_raw_steer:
                self._asm_obs_buf.copy_(self._asm_final_obs_buf)
            self.assembler.compute(
                held_3=self.held_3,
                prev_act_6=self.prev_act_6,
                airborne_ticks=self.airborne_ticks,
                prev_slip=self.prev_slip,
                out=self._asm_obs_buf,
                env_mask=self._done_mask_i32,
                ray_frac_override=ray_frac_override,
            )
            self._fill_extra_obs_dims_into(self._asm_obs_buf, self.obs_buf)

    def _reset_done_adapter_state(self) -> None:
        """Reset all 10 per-env adapter state tensors for done rows in 1 Triton launch (CUDA) or PyTorch fallback (CPU)."""
        B = self.envs
        rd_src = self.vec_env.route_dist[:B]
        if (
            self.device.type == "cuda"
            and _TRITON_RESET_AVAILABLE
            and _v22_adapter_masked_reset_kernel is not None
            and isinstance(rd_src, torch.Tensor)
            and rd_src.device == self.device
            and rd_src.dtype == torch.float32
            and rd_src.is_contiguous()
        ):
            blk = 128
            grid = ((B + blk - 1) // blk,)
            _v22_adapter_masked_reset_kernel[grid](
                self._done_mask_i32,
                rd_src,
                self.held_3,
                self.held_up,
                self.prev_act_6,
                self.airborne_ticks,
                self.prev_slip,
                self.decision_steps,
                self.episode_wall_hits,
                self.episode_rescues,
                self.episode_heavy_wall_slams,
                self.prev_route_dist,
                B,
                BLOCK=blk,
            )
            self.raw_steer_sign.masked_fill_(self._done_b, 0.0)
            return

        self.held_3.masked_fill_(self._done_b.unsqueeze(1), 0)
        self.held_up.masked_fill_(self._done_b, 0)
        self.raw_steer_sign.masked_fill_(self._done_b, 0.0)
        self.prev_act_6.masked_fill_(self._done_b.unsqueeze(1), 0.0)
        self.airborne_ticks.masked_fill_(self._done_b, 0)
        self.prev_slip.masked_fill_(self._done_b, 0.0)
        self.decision_steps.masked_fill_(self._done_b, 0)
        self.episode_wall_hits.masked_fill_(self._done_b, 0)
        self.episode_rescues.masked_fill_(self._done_b, 0)
        self.episode_heavy_wall_slams.masked_fill_(self._done_b, 0)
        self._tmp_f32.copy_(rd_src)
        torch.where(self._done_b, self._tmp_f32, self.prev_route_dist, out=self.prev_route_dist)

    def step(
        self,
        actions_6h: torch.Tensor | np.ndarray,
        *,
        copy: bool = False,
        ray_frac_override: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Execute 1 decision step (16ms = 2x 8ms sub-ticks) and return ``(next_obs, final_obs, tail)``.

        - Sub-tick 0 runs ``solver_fast=True`` (ZERO legacy obs / ZERO 165-probe lidar).
        - Sub-tick 1 runs ``solver_fast=True`` masked to envs still alive after sub-tick 0.
        - Assembles the compact 122-d observation ONCE at the decision boundary.
        - Preserves exact PRE-RESET 122-d ``final_obs`` on ``done==1`` / ``done==2`` rows before
          auto-resetting done envs into ``next_obs`` with ``observe=False`` (skipping legacy lidar).
        - When ``use_cuda_graph=True`` on CUDA (and ``ray_frac_override is None``), lazily captures a
          1-replay CUDA Graph after 2 warmups and replays in 1 launch per step (compatible with ``record_8ms=True``
          via post-replay static buffer slices).
        """
        if self._can_use_step_graph(ray_frac_override):
            graph = self._step_graph
            if graph is None and not self._step_graph_attempted:
                graph = self._capture_step_graph()
            self._stage_action_u8(actions_6h)
            if graph is not None:
                graph.replay()
            else:
                self._step_core(ray_frac_override=ray_frac_override, for_graph=False)
        else:
            self._stage_action_u8(actions_6h)
            self._step_core(ray_frac_override=ray_frac_override, for_graph=False)

        if self._record_8ms:
            self._append_recorded_step()

        if copy:
            return self.obs_buf.clone(), self.final_obs_buf.clone(), self.tail_buf.clone()
        return self.obs_buf, self.final_obs_buf, self.tail_buf

    def _update_raw_steer_from_wk(self, wk: torch.Tensor) -> None:
        """Update ``self.raw_steer_sign`` in-place from ``self.held_3[:, :2]`` and ``wk[:, 2:4]`` (exact megakernel order)."""
        torch.ne(self.held_3[:, 0], 0, out=self._prev_held_l)
        torch.ne(self.held_3[:, 1], 0, out=self._prev_held_r)
        torch.eq(wk[:, 2], 2, out=self._rdown_l_w2)
        torch.eq(wk[:, 3], 2, out=self._rdown_r_w2)

        # 2a: left normal (wk[:,2] != 2)
        torch.ne(wk[:, 2], 0, out=self._tmp_b0)
        torch.ne(self._tmp_b0, self._prev_held_l, out=self._tmp_b1)
        torch.logical_not(self._rdown_l_w2, out=self._cur_l_b)
        self._tmp_b1.bitwise_and_(self._cur_l_b)
        torch.where(self._prev_held_r, self._c_neg1_f32, self._c_zero_f32, out=self._rs_tmp)
        torch.where(self._tmp_b0, self._c_pos1_f32, self._rs_tmp, out=self._rs_tmp)
        torch.where(self._tmp_b1, self._rs_tmp, self.raw_steer_sign, out=self.raw_steer_sign)
        torch.where(self._tmp_b1, self._tmp_b0, self._prev_held_l, out=self._cur_l_b)

        # 3: right (normal edge OR wk[:,3]==2)
        torch.ne(wk[:, 3], 0, out=self._tmp_b0)
        torch.ne(self._tmp_b0, self._prev_held_r, out=self._tmp_b1)
        self._tmp_b1.bitwise_or_(self._rdown_r_w2)
        torch.where(self._cur_l_b, self._c_pos1_f32, self._c_zero_f32, out=self._rs_tmp)
        torch.where(self._tmp_b0, self._c_neg1_f32, self._rs_tmp, out=self._rs_tmp)
        torch.where(self._tmp_b1, self._rs_tmp, self.raw_steer_sign, out=self.raw_steer_sign)

        # 2b: deferred left repeat_down (wk[:,2]==2) LAST
        self.raw_steer_sign.masked_fill_(self._rdown_l_w2, 1.0)

        # Update persistent held_3 & held_up
        torch.ne(wk[:, 2:5], 0, out=self._act_b[:, :3])
        self.held_3.copy_(self._act_b[:, :3])
        torch.ne(wk[:, 0], 0, out=self._tmp_b0)
        self.held_up.copy_(self._tmp_b0)

    def step_exact_want_keys(
        self,
        wk_sub0: torch.Tensor | np.ndarray,
        wk_sub1: torch.Tensor | np.ndarray | None = None,
        *,
        copy: bool = False,
        ray_frac_override: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Execute exact 8ms ``want_keys`` (1 or 2 sub-ticks) without ar=2 coarsening loss (preserves #313 wk==2!).

        Used by PBRS profile replay, Go-Explore dense seeding, and ExIt JSON ingestion so exact
        ``edges_to_want_keys(..., strict=True)`` streams replay with 0 key/timing distortion.
        """
        env = self.vec_env
        ld = env.live_device
        B = self.envs

        def _as_wk(src: torch.Tensor | np.ndarray, dst: torch.Tensor) -> torch.Tensor:
            t = src if isinstance(src, torch.Tensor) else torch.as_tensor(src, device=self.device)
            t = t.to(device=self.device, dtype=torch.int32)
            if t.ndim == 1 and t.shape[0] == 7:
                t = t.unsqueeze(0).expand(B, 7)
            if t.ndim != 2 or t.shape != (B, 7):
                raise ValueError(f"Expected want_keys of shape ({B}, 7) or (7,), got {tuple(t.shape)}")
            dst.copy_(t)
            return dst

        wk0 = _as_wk(wk_sub0, self._wk_sub0)
        has_sub1 = wk_sub1 is not None
        wk1 = _as_wk(wk_sub1, self._wk_sub1) if has_sub1 else self._wk_sub1

        # 4-wheel grounded audit before sub-tick 0
        torch.gt(ld.s["hit"][:B, :4], 0.5, out=self._wheel_gt)
        torch.all(self._wheel_gt, dim=1, out=self._all4_grounded)
        self.airborne_ticks.add_(1)
        self.airborne_ticks.masked_fill_(self._all4_grounded, 0)

        # Count airborne boost attempts if any
        torch.gt(ld.n_pack[34, :B], 0.0, out=self._tmp_b0)
        torch.eq(wk0[:, 0], 2, out=self._eff_sboost)
        torch.bitwise_and(self._eff_sboost, self._tmp_b0, out=self._air_attempt)
        torch.gt(wk0[:, 5], 0, out=self._eff_nitro)
        torch.gt(wk0[:, 6], 0, out=self._eff_exceed)
        self._air_attempt.bitwise_or_(self._eff_nitro)
        self._air_attempt.bitwise_or_(self._eff_exceed)
        torch.logical_not(self._all4_grounded, out=self._tmp_b0)
        self._air_attempt.bitwise_and_(self._tmp_b0)
        torch.sum(self._air_attempt, dim=0, out=self._scalar_i64)
        self._airborne_starts_t.add_(self._scalar_i64)

        self._prog_before.copy_(self.prev_route_dist)
        self._read_speed_kmh_into(self._spd_before)
        self._rescues_before.copy_(self.episode_rescues)

        # Sub-tick 0
        self._update_raw_steer_from_wk(wk0)
        self._call_vec_step_wk(wk0, active_mask=None, for_graph=False)
        self._read_subtick_wall_hit_into(self._wall0)
        self._read_speed_kmh_into(self._spd_mid)
        self._read_physics_state_into(self._ps_mid)
        self._accumulate_subtick_collisions(None, wall_hit=self._wall0)
        self._ended_0.copy_(env.ended[:B])
        torch.ne(self._ended_0, 0, out=self._done_0)

        if has_sub1:
            torch.logical_not(self._done_0, out=self._sub1_active)
            torch.ne(self._sub1_active, 0, out=self._sub1_active_b)
            # Only advance adapter held/raw_steer for envs still alive on sub-tick 1
            prev_h3 = self.held_3.clone()
            prev_hu = self.held_up.clone()
            prev_rs = self.raw_steer_sign.clone()
            self._update_raw_steer_from_wk(wk1)
            torch.where(self._sub1_active_b.unsqueeze(1), self.held_3, prev_h3, out=self.held_3)
            torch.where(self._sub1_active_b, self.held_up, prev_hu, out=self.held_up)
            torch.where(self._sub1_active_b, self.raw_steer_sign, prev_rs, out=self.raw_steer_sign)

            self._call_vec_step_wk(wk1, active_mask=self._sub1_active, for_graph=False)
            self._read_subtick_wall_hit_into(self._wall1)
            self._wall1.bitwise_and_(self._sub1_active_b)
            self._read_speed_kmh_into(self._spd_after)
            self._read_physics_state_into(self._ps_after)
            self._accumulate_subtick_collisions(self._sub1_active, wall_hit=self._wall1)

            torch.bitwise_or(self._wall0, self._wall1, out=self._any_wall)
            torch.minimum(self._spd_mid, self._spd_after, out=self._tmp_f32)
            torch.where(self._sub1_active_b, self._tmp_f32, self._spd_mid, out=self._tmp_f32)
            torch.where(self._sub1_active_b, self._spd_after, self._spd_mid, out=self.last_speed_kmh)
            torch.where(self._sub1_active_b, self._ps_after, self._ps_mid, out=self.last_physics_state)
            torch.sub(self._spd_before, self._tmp_f32, out=self.last_wall_drop_kmh)
            self.last_wall_drop_kmh.clamp_(min=0.0)
            torch.logical_not(self._any_wall, out=self._tmp_b0)
            self.last_wall_drop_kmh.masked_fill_(self._tmp_b0, 0.0)
            torch.where(self._done_0, self._ended_0, env.ended[:B], out=self._ended_any)
            torch.gt(wk1[:, 5], 0, out=self._tmp_b0)
            self._eff_nitro.bitwise_or_(self._tmp_b0 & self._sub1_active_b)
            torch.gt(wk1[:, 6], 0, out=self._tmp_b0)
            self._eff_exceed.bitwise_or_(self._tmp_b0 & self._sub1_active_b)
            torch.eq(wk1[:, 0], 2, out=self._tmp_b0)
            self._eff_sboost.bitwise_or_(self._tmp_b0 & self._sub1_active_b)
        else:
            self._sub1_active.zero_()
            self._ended_any.copy_(self._ended_0)
            self._any_wall.copy_(self._wall0)
            self.last_speed_kmh.copy_(self._spd_mid)
            self.last_physics_state.copy_(self._ps_mid)
            torch.sub(self._spd_before, self._spd_mid, out=self.last_wall_drop_kmh)
            self.last_wall_drop_kmh.clamp_(min=0.0)
            torch.logical_not(self._any_wall, out=self._tmp_b0)
            self.last_wall_drop_kmh.masked_fill_(self._tmp_b0, 0.0)

        torch.sub(self.episode_rescues, self._rescues_before, out=self.last_step_rescued)
        self.last_step_rescued.clamp_(min=0)
        torch.gt(self.last_step_rescued, 0, out=self._tmp_b0)
        self.raw_steer_sign.masked_fill_(self._tmp_b0, 0.0)

        torch.gt(self.last_wall_drop_kmh, self.heavy_wall_slam_kmh, out=self._tmp_b0)
        self._tmp_b0.bitwise_and_(self._any_wall)
        self._tmp_i32.copy_(self._tmp_b0)
        self.episode_heavy_wall_slams.add_(self._tmp_i32)

        self.prev_act_6[:, :3].copy_(self.held_3)
        self.prev_act_6[:, 3].copy_(self._eff_nitro)
        self.prev_act_6[:, 4].copy_(self._eff_exceed)
        self.prev_act_6[:, 5].copy_(self._eff_sboost)

        self.decision_steps.add_(1)
        self._prog_after.copy_(env.route_dist[:B])
        self.prev_route_dist.copy_(self._prog_after)

        torch.ne(env.official[:B], 0, out=self._is_official)
        torch.where(self._is_official, self._off_max_dec_i32, self._max_dec_i32, out=self._eff_max_steps)
        torch.ne(self._ended_any, 0, out=self._c_term)
        torch.ge(self.decision_steps, self._eff_max_steps, out=self._c_trunc)
        torch.logical_not(self._c_term, out=self._tmp_b0)
        self._c_trunc.bitwise_and_(self._tmp_b0)

        self._done_code.zero_()
        self._done_code.masked_fill_(self._c_trunc, 2)
        self._done_code.masked_fill_(self._c_term, 1)

        self._outcome_code.zero_()
        self._outcome_code.masked_fill_(self._c_trunc, 5)
        torch.eq(self._ended_any, 3, out=self._tmp_b0)
        self._outcome_code.masked_fill_(self._tmp_b0, 3)
        torch.eq(self._ended_any, 2, out=self._tmp_b0)
        self._outcome_code.masked_fill_(self._tmp_b0, 2)
        torch.eq(self._ended_any, 1, out=self._tmp_b0)
        self._outcome_code.masked_fill_(self._tmp_b0, 1)

        if self.pure_time_reward:
            self._compute_pure_time_reward_into(self._prog_before, self._prog_after, self._ended_any, self._rew_buf)
            if self.heavy_wall_slam_coef > 0.0:
                torch.sub(self.last_wall_drop_kmh, self.heavy_wall_slam_kmh, out=self._tmp_f32)
                self._tmp_f32.div_(100.0)
                self._tmp_f32.clamp_(min=0.0)
                self._tmp_f32.mul_(self.heavy_wall_slam_coef)
                self._rew_buf.sub_(self._tmp_f32)
        else:
            self._rew_buf.copy_(env.tail_buf[:B, 0])

        self.tail_buf[:, 0].copy_(self._rew_buf)
        self.tail_buf[:, 1].copy_(self._done_code)
        self.tail_buf[:, 2].copy_(self._outcome_code)
        self.tail_buf[:, 3].copy_(self._prog_after)
        self.tail_buf[:, 4].copy_(self.decision_steps)
        self.tail_buf[:, 5].copy_(env.race_ms[:B])

        self.assembler.compute(
            held_3=self.held_3,
            prev_act_6=self.prev_act_6,
            airborne_ticks=self.airborne_ticks,
            prev_slip=self.prev_slip,
            out=self._asm_final_obs_buf,
            ray_frac_override=ray_frac_override,
        )
        self._fill_extra_obs_dims_into(self._asm_final_obs_buf, self.final_obs_buf)
        self.obs_buf.copy_(self.final_obs_buf)

        self._last_episode_wall_hits.copy_(self.episode_wall_hits)
        self._last_episode_rescues.copy_(self.episode_rescues)
        self._last_episode_heavy_wall_slams.copy_(self.episode_heavy_wall_slams)

        if self._record_8ms:
            self._append_recorded_step()
        if copy:
            return self.obs_buf.clone(), self.final_obs_buf.clone(), self.tail_buf.clone()
        return self.obs_buf, self.final_obs_buf, self.tail_buf

    # ------------------------------------------------------------------
    # Go-Explore GPU Snapshot Save & Batch Restore (0-Drift)
    # ------------------------------------------------------------------
    def _norm_idx(self, indices: Any, limit: int) -> torch.Tensor | None:
        if indices is None:
            return None
        t = indices if isinstance(indices, torch.Tensor) else torch.as_tensor(indices, device=self.device)
        return t.to(device=self.device, dtype=torch.long).view(-1)

    def capture_go_explore_snapshot(self, env_indices: Any = None) -> dict[str, Any]:
        """Capture full physics + route + inventory + V22 held-key/adapter state for Go-Explore."""
        idx = self._norm_idx(env_indices, self.envs)
        env_snap = self.vec_env.capture_snapshot(indices=idx)

        def _pick(t: torch.Tensor) -> torch.Tensor:
            return t.clone() if idx is None else t.index_select(0, idx).clone()

        size = self.envs if idx is None else int(idx.shape[0])
        return {
            "schema": "v22-go-explore-snap-v1",
            "size": size,
            "key_mode": self.key_mode,
            "env_snap": env_snap,
            "held_3": _pick(self.held_3),
            "held_up": _pick(self.held_up),
            "raw_steer_sign": _pick(self.raw_steer_sign),
            "prev_act_6": _pick(self.prev_act_6),
            "airborne_ticks": _pick(self.airborne_ticks),
            "prev_slip": _pick(self.prev_slip),
            "prev_route_dist": _pick(self.prev_route_dist),
            "decision_steps": _pick(self.decision_steps),
            "episode_wall_hits": _pick(self.episode_wall_hits),
            "episode_rescues": _pick(self.episode_rescues),
            "episode_heavy_wall_slams": _pick(self.episode_heavy_wall_slams),
            "obs_buf": _pick(self.obs_buf),
        }

    def restore_go_explore_snapshot(
        self,
        snapshot: dict[str, Any],
        *,
        src_indices: Any = None,
        dst_indices: Any = None,
        recompute_obs: bool = False,
        ray_frac_override: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """Batch-restore Go-Explore snapshots into arbitrary ``dst_indices`` with 0 held-key/physics drift."""
        snap_size = int(snapshot["size"])
        s_idx = self._norm_idx(src_indices, snap_size)
        d_idx = self._norm_idx(dst_indices, self.envs)
        if s_idx is None and d_idx is not None and snap_size == 1 and d_idx.shape[0] > 1:
            s_idx = torch.zeros_like(d_idx)

        self.vec_env.restore_snapshot(snapshot["env_snap"], src_indices=s_idx, dst_indices=d_idx)

        def _restore_tensor(dst: torch.Tensor, key: str) -> None:
            src = snapshot[key].to(device=self.device)
            if s_idx is not None:
                src = src.index_select(0, s_idx)
            if d_idx is None:
                if src.shape[0] == 1 and dst.shape[0] > 1:
                    dst.copy_(src.expand_as(dst))
                else:
                    dst.copy_(src)
            else:
                if src.shape[0] == 1 and d_idx.shape[0] > 1:
                    src = src.expand((d_idx.shape[0],) + src.shape[1:])
                dst.index_copy_(0, d_idx, src)

        for k, dst_t in (
            ("held_3", self.held_3),
            ("held_up", self.held_up),
            ("raw_steer_sign", self.raw_steer_sign),
            ("prev_act_6", self.prev_act_6),
            ("airborne_ticks", self.airborne_ticks),
            ("prev_slip", self.prev_slip),
            ("prev_route_dist", self.prev_route_dist),
            ("decision_steps", self.decision_steps),
            ("episode_wall_hits", self.episode_wall_hits),
            ("episode_rescues", self.episode_rescues),
            ("episode_heavy_wall_slams", self.episode_heavy_wall_slams),
            ("obs_buf", self.obs_buf),
        ):
            if k in snapshot:
                _restore_tensor(dst_t, k)

        if recompute_obs:
            mask = None
            if d_idx is not None:
                mask = torch.zeros((self.envs,), device=self.device, dtype=torch.int32)
                mask.index_fill_(0, d_idx, 1)
            self.assembler.compute(
                held_3=self.held_3,
                prev_act_6=self.prev_act_6,
                airborne_ticks=self.airborne_ticks,
                prev_slip=self.prev_slip,
                out=self._asm_obs_buf,
                env_mask=mask,
                ray_frac_override=ray_frac_override,
            )
            self._fill_extra_obs_dims_into(self._asm_obs_buf, self.obs_buf)
        return self.obs_buf

    def restore_go_explore_snapshot_masked(
        self,
        snapshot: dict[str, Any],
        src_indices_t: torch.Tensor,
        mask_bool: torch.Tensor,
        *,
        recompute_obs: bool = False,
        ray_frac_override: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """100% device-resident, ZERO host-sync masked Go-Explore restore (no ``.item()``/``.cpu()``/``.nonzero()``!).

        For every slot ``i`` where ``mask_bool[i]`` is True, restores full physics + adapter state
        from row ``src_indices_t[i]`` of ``snapshot``; slots where ``mask_bool[i]`` is False stay
        bit-for-bit untouched.
        """
        B = self.envs
        dev = self.device
        m_b = mask_bool.to(device=dev, dtype=torch.bool).view(B)
        s_idx = src_indices_t.to(device=dev, dtype=torch.long).view(B)

        # 1. Restore underlying vec_env state purely on device via torch.where (zero host sync!)
        env = self.vec_env
        env_snap = snapshot["env_snap"]
        if isinstance(env_snap, dict) and "flat" in env_snap and hasattr(env, "_get_snap_table"):
            tbl = env._get_snap_table()
            cur_flat = tbl.capture(None)
            src_flat = env_snap["flat"].to(device=dev).index_select(0, s_idx)
            blended_flat = torch.where(m_b.unsqueeze(1), src_flat, cur_flat)
            tbl.restore(blended_flat, src_indices=None, dst_indices=None)
        elif isinstance(env_snap, dict):
            ld = getattr(env, "live_device", None)
            if ld is not None and "s" in env_snap and isinstance(env_snap["s"], dict):
                for k, src_v in env_snap["s"].items():
                    dst_v = ld.s[k]
                    sel = src_v.to(device=dev).index_select(0, s_idx)
                    mv = m_b.view((B,) + (1,) * (dst_v.ndim - 1))
                    torch.where(mv, sel, dst_v, out=dst_v)
            if ld is not None and "n_pack" in env_snap:
                dst_np = ld.n_pack
                sel_np = env_snap["n_pack"].to(device=dev).index_select(1, s_idx)
                torch.where(m_b.unsqueeze(0), sel_np, dst_np, out=dst_np)
            if ld is not None and "f_pack" in env_snap:
                dst_fp = ld.f_pack
                sel_fp = env_snap["f_pack"].to(device=dev).index_select(1, s_idx)
                torch.where(m_b.unsqueeze(0), sel_fp, dst_fp, out=dst_fp)
            for name, src_v in env_snap.items():
                if name in ("size", "s", "n_pack", "f_pack", "layout_sig", "overflow", "rl_global"):
                    continue
                if isinstance(src_v, torch.Tensor) and hasattr(env, name):
                    dst_v = getattr(env, name)
                    if isinstance(dst_v, torch.Tensor) and dst_v.shape[0] == B:
                        sel = src_v.to(device=dev).index_select(0, s_idx)
                        mv = m_b.view((B,) + (1,) * (dst_v.ndim - 1))
                        torch.where(mv, sel, dst_v, out=dst_v)

        # 2. Restore all persistent V22 adapter state tensors purely on device via torch.where
        for k, dst_t in (
            ("held_3", self.held_3),
            ("held_up", self.held_up),
            ("raw_steer_sign", self.raw_steer_sign),
            ("prev_act_6", self.prev_act_6),
            ("airborne_ticks", self.airborne_ticks),
            ("prev_slip", self.prev_slip),
            ("prev_route_dist", self.prev_route_dist),
            ("decision_steps", self.decision_steps),
            ("episode_wall_hits", self.episode_wall_hits),
            ("episode_rescues", self.episode_rescues),
            ("episode_heavy_wall_slams", self.episode_heavy_wall_slams),
            ("obs_buf", self.obs_buf),
        ):
            if k in snapshot:
                src_t = snapshot[k].to(device=dev).index_select(0, s_idx)
                mv = m_b.view((B,) + (1,) * (dst_t.ndim - 1))
                torch.where(mv, src_t, dst_t, out=dst_t)

        if recompute_obs:
            env_mask_i32 = m_b.to(dtype=torch.int32)
            self.assembler.compute(
                held_3=self.held_3,
                prev_act_6=self.prev_act_6,
                airborne_ticks=self.airborne_ticks,
                prev_slip=self.prev_slip,
                out=self._asm_obs_buf,
                env_mask=env_mask_i32,
                ray_frac_override=ray_frac_override,
            )
            if self.obs_include_raw_steer:
                torch.where(m_b.unsqueeze(1), self._asm_obs_buf, self.obs_buf[:, :V22_OBS_DIM], out=self.obs_buf[:, :V22_OBS_DIM])
                torch.where(m_b, self.raw_steer_sign, self.obs_buf[:, V22_OBS_DIM], out=self.obs_buf[:, V22_OBS_DIM])
                if self.obs_include_one_drift:
                    fp = self.vec_env.live_device.f_pack
                    torch.ne(fp[2, :B], self._c_zero_f32, out=self._tmp_b0)
                    self._tmp_f32.copy_(self._tmp_b0)
                    torch.where(m_b, self._tmp_f32, self.obs_buf[:, V22_OBS_DIM + 1], out=self.obs_buf[:, V22_OBS_DIM + 1])
        return self.obs_buf

    @staticmethod
    def merge_go_explore_snapshots(snapshots: list[dict[str, Any]] | tuple[dict[str, Any], ...]) -> dict[str, Any] | None:
        """Merge a sequence of single- or multi-row ``v22-go-explore-snap-v1`` dicts into ONE batched snapshot.

        Returns ``None`` if any snapshot is incompatible (e.g. legacy mock dict), allowing callers to fall back safely.
        """
        if not snapshots:
            return None
        first = snapshots[0]
        if not isinstance(first, dict) or first.get("schema") != "v22-go-explore-snap-v1":
            return None
        key_mode = first.get("key_mode")
        if len(snapshots) == 1:
            return first

        env_snaps: list[Any] = []
        for s in snapshots:
            if not isinstance(s, dict) or s.get("schema") != "v22-go-explore-snap-v1" or s.get("key_mode") != key_mode:
                return None
            es = s.get("env_snap")
            if not isinstance(es, dict):
                return None
            env_snaps.append(es)

        first_es = env_snaps[0]
        merged_env_snap: dict[str, Any]
        if "flat" in first_es and isinstance(first_es["flat"], torch.Tensor):
            sig = first_es.get("layout_sig")
            flats: list[torch.Tensor] = []
            for es in env_snaps:
                if "flat" not in es or not isinstance(es["flat"], torch.Tensor) or es.get("layout_sig") != sig:
                    return None
                flats.append(es["flat"])
            cat_flat = torch.cat(flats, dim=0)
            merged_env_snap = {
                "flat": cat_flat,
                "layout_sig": sig,
                "size": int(cat_flat.shape[0]),
            }
            if "overflow" in first_es:
                merged_env_snap["overflow"] = first_es["overflow"]
            if "rl_global" in first_es:
                merged_env_snap["rl_global"] = first_es["rl_global"]
        elif "s" in first_es and isinstance(first_es["s"], dict) and "n_pack" in first_es and "f_pack" in first_es:
            # Pure-CPU _MockV22VecEnv dict snapshot layout
            s_keys = list(first_es["s"].keys())
            merged_s: dict[str, torch.Tensor] = {}
            for k in s_keys:
                if any(k not in es.get("s", {}) for es in env_snaps):
                    return None
                merged_s[k] = torch.cat([es["s"][k] for es in env_snaps], dim=0)
            merged_env_snap = {
                "size": int(sum(int(es.get("size", 0)) for es in env_snaps)),
                "s": merged_s,
                "n_pack": torch.cat([es["n_pack"] for es in env_snaps], dim=1),
                "f_pack": torch.cat([es["f_pack"] for es in env_snaps], dim=1),
            }
            for k, v in first_es.items():
                if k in ("size", "s", "n_pack", "f_pack"):
                    continue
                if isinstance(v, torch.Tensor) and all(isinstance(es.get(k), torch.Tensor) for es in env_snaps):
                    merged_env_snap[k] = torch.cat([es[k] for es in env_snaps], dim=0)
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
            "size": int(sum(int(s.get("size", 0)) for s in snapshots)),
            "key_mode": key_mode,
            "env_snap": merged_env_snap,
        }
        for k in adapter_keys:
            if k in first:
                if any(k not in s or not isinstance(s[k], torch.Tensor) for s in snapshots):
                    return None
                merged[k] = torch.cat([s[k] for s in snapshots], dim=0)
        return merged

    def close(self) -> None:
        self._step_graph = None
        self.vec_env.auto_reset = self._orig_vec_auto_reset
        if hasattr(self.vec_env, "close"):
            self.vec_env.close()
