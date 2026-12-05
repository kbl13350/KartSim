"""Triton substep prologue/epilogue scalar stages.

timer:    update_state_timer_seconds + update_drift_windows
post_pre: rail capture, reset-surface request, delayed drift, airborne flags, hover
shock:    landingShockAudioStrength = max(landingShock, responseB6C)
"""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, mul, sub


@triton.jit
def timer_kernel(
    seconds, state_remaining, physics_state, b44, b50,
    out_state_remaining, out_physics_state, out_b44, out_b50,
    N: tl.constexpr,
):
    i = tl.arange(0, N)
    dt = tl.load(seconds + i)
    ms = tl.floor(add(mul(dt, 1000.0), 0.5))
    remaining = tl.load(state_remaining + i)
    state = tl.load(physics_state + i)
    idle = remaining <= 0.0
    state = tl.where(idle & (state != 0.0) & (state != 2.0), 0.0, state)
    remaining = tl.where(idle, remaining, tl.maximum(0.0, sub(remaining, ms)))
    state = tl.where(~idle & (remaining == 0.0), 0.0, state)

    b50 = tl.load(b50 + i)
    b50 = tl.where(b50 > 0.0, tl.maximum(0.0, sub(b50, dt)), b50)
    b44 = tl.load(b44 + i)
    drift = (b44 > 0.0) | (state == 2.0)
    b44 = tl.where(drift, sub(b44, dt), b44)
    expired = drift & (b44 <= 0.0)
    b44 = tl.where(expired, 0.0, b44)
    state = tl.where(expired & (state == 2.0), 0.0, state)

    tl.store(out_state_remaining + i, remaining)
    tl.store(out_physics_state + i, state)
    tl.store(out_b44 + i, b44)
    tl.store(out_b50 + i, b50)


@triton.jit
def post_pre_kernel(
    grounded, mr, hw, full3d, rail, motion_mode, surface_code,
    delayed_drift, drift_decay, local_forward,
    active_drift, one_drift, trigger_phase, drift_tail, steering_env,
    special_normal, force_base, live_accel, drive_scale,
    out_motion_mode, out_rail_delay, out_rail_reset, out_delayed_drift,
    out_active_drift, out_trigger_phase, out_drift_tail, out_one_drift,
    out_steering_env, out_force,
    N: tl.constexpr,
):
    i = tl.arange(0, N)
    grounded_m = tl.load(grounded + i) != 0.0
    mr_m = tl.load(mr + i) != 0.0
    hw_m = tl.load(hw + i) != 0.0
    full = tl.load(full3d + i) != 0.0
    active = grounded_m | mr_m | hw_m

    mode = tl.load(motion_mode + i)
    rail_m = tl.load(rail + i) != 0.0
    capture = (mode == 0.0) & rail_m
    mode = tl.where(capture, 1.0, mode)
    delay = tl.where(capture, 0.009999999776482582, 0.0)
    reset = tl.load(surface_code + i) == 7

    delayed = tl.load(delayed_drift + i) != 0.0
    armed = active & ~full & delayed & (tl.load(drift_decay + i) <= 0.0)
    drift = tl.where(armed, tl.full((N,), 1, tl.int1), tl.load(active_drift + i) != 0.0)
    trigger = tl.where(armed, tl.full((N,), 1, tl.int1),
                       tl.load(trigger_phase + i) != 0.0)
    tail = tl.where(armed, tl.load(local_forward + i) > 0.0,
                    tl.load(drift_tail + i) != 0.0)
    cleared = ~active & ~full
    one = tl.where(cleared, tl.zeros((N,), tl.int1), tl.load(one_drift + i) != 0.0)
    env = tl.where(cleared, 0.0, tl.load(steering_env + i))

    nx = tl.load(special_normal + i * 3 + 0)
    ny = tl.load(special_normal + i * 3 + 1)
    nz = tl.load(special_normal + i * 3 + 2)
    factor = mul(mul(tl.load(live_accel + i), tl.load(drive_scale + i)), 1.5)
    hover = hw_m & ~grounded_m & ~full
    fx = tl.load(force_base + i * 3 + 0)
    fy = tl.load(force_base + i * 3 + 1)
    fz = tl.load(force_base + i * 3 + 2)
    fx = tl.where(hover, add(fx, mul(mul(mul(nx, -10.0), factor), 1.0)), fx)
    fy = tl.where(hover, add(fy, mul(mul(mul(ny, -10.0), factor), 1.0)), fy)
    fz = tl.where(hover, add(fz, mul(mul(mul(nz, -10.0), factor), 1.0)), fz)

    tl.store(out_motion_mode + i, mode)
    tl.store(out_rail_delay + i, delay)
    tl.store(out_rail_reset + i, tl.where(reset, 1.0, 0.0))
    tl.store(out_delayed_drift + i, tl.zeros((N,), tl.float32))
    tl.store(out_active_drift + i, tl.where(drift, 1.0, 0.0))
    tl.store(out_trigger_phase + i, tl.where(trigger, 1.0, 0.0))
    tl.store(out_drift_tail + i, tl.where(tail, 1.0, 0.0))
    tl.store(out_one_drift + i, tl.where(one, 1.0, 0.0))
    tl.store(out_steering_env + i, env)
    tl.store(out_force + i * 3 + 0, fx)
    tl.store(out_force + i * 3 + 1, fy)
    tl.store(out_force + i * 3 + 2, fz)


@triton.jit
def shock_kernel(landing_shock, response_b6c, out_landing_shock, N: tl.constexpr):
    i = tl.arange(0, N)
    tl.store(out_landing_shock + i,
             tl.maximum(tl.load(landing_shock + i), tl.load(response_b6c + i)))
