"""Vectorised ``physref.frame_pre``.

Mirrors ``apply_jump_surface_tuning``, ``update_event_gravity``,
``advance_obstacle_suppression`` and ``settle_instant_wall_charge`` for N
environments.  ``run_frame --gate-frame-pre`` compares it against the scalar
reference on every frame before this module is used by the batch loop.
"""

from __future__ import annotations

import math

import numpy as np

F = np.float32

N = {
    "instantGauge": 7, "instantWallPreSpeedKmh": 8, "instantWallCollisionAnchorMs": 9,
    "instantWallCooldownAnchorMs": 10, "pressState": 75,
    "gravityDivisor": 44, "gravityAnchorMs": 45,
    "obstacleSuppressionRemainingMs": 74,
    "liveForwardAccel": 40, "liveDragFactor": 41, "cachedDisplaySpeedKmh": 57,
    "landingShockAudioStrength": 58, "collisionMotionStrength": 59,
}
G = {
    "raceMotionLocked": 12, "pressProtected1C0": 29,
    "obstacleSuppressionLatch": 28, "visualScaleRestorePending": 31,
    "landingMotionTrigger": 22, "collisionMotionHit": 25,
}


def u32(x):
    return np.int64(np.asarray(x, dtype=np.int64) & 0xFFFFFFFF)


def _u32_vec(x, n):
    arr = u32(x)
    return np.broadcast_to(arr, (n,)) if arr.ndim == 0 else arr


def apply_jump_surface_tuning(num, grounded, on_jump):
    m = grounded & on_jump
    if m.any():
        num[m, N["liveForwardAccel"]] = 6000.0
        num[m, N["liveDragFactor"]] = 0.5


def update_event_gravity(num, flg, now_ms, grounded):
    div = num[:, N["gravityDivisor"]]
    anchor = num[:, N["gravityAnchorMs"]]
    start = (div != 1) & (anchor == 0)
    now = _u32_vec(now_ms, num.shape[0])
    if start.any():
        num[start, N["gravityAnchorMs"]] = now[start]
    done = (~start) & ~((now - u32(anchor)) <= 1000) & (div != 1) & grounded
    if done.any():
        num[done, N["gravityDivisor"]] = 1.0
        num[done, N["gravityAnchorMs"]] = 0.0


def advance_obstacle_suppression(num, flg, elapsed_ms):
    remaining = num[:, N["obstacleSuppressionRemainingMs"]]
    active = remaining > 0
    if not active.any():
        return
    step = max(0.0, float(math.trunc(elapsed_ms)))
    new = np.maximum(0.0, remaining - step)
    num[active, N["obstacleSuppressionRemainingMs"]] = new[active]
    done = active & (new == 0)
    if not done.any():
        return
    unlocked = done & (flg[:, G["raceMotionLocked"]] == 0)
    flg[unlocked, G["pressProtected1C0"]] = 0
    num[done, N["pressState"]] = 0.0
    flg[done, G["obstacleSuppressionLatch"]] = 0
    flg[done, G["visualScaleRestorePending"]] = 1


def settle_instant_wall_charge(num, now_ms, tuning):
    cooldown = int(tuning.get("instAccelGaugeCooldownTime", 0)) & 0xFFFFFFFF
    capacity = float(F(tuning.get("instAccelGaugeLength", 0.0)))
    if cooldown == 0 or not capacity > 0:
        return
    speed = num[:, N["cachedDisplaySpeedKmh"]]
    anchor = u32(num[:, N["instantWallCollisionAnchorMs"]])
    idle = anchor == 0
    num[idle, N["instantWallPreSpeedKmh"]] = speed[idle]
    now = _u32_vec(now_ms, num.shape[0])
    hot = (~idle) & (num[:, N["instantWallCooldownAnchorMs"]] == 0) & ~(now < u32(anchor + 500))
    if not hot.any():
        return
    num[hot, N["instantWallCollisionAnchorMs"]] = 0.0
    num[hot, N["instantWallCooldownAnchorMs"]] = now[hot]
    loss = np.float32(num[hot, N["instantWallPreSpeedKmh"]] - speed[hot])
    weak = loss < tuning.get("instAccelGaugeMinVelLoss", 0.0)
    idx = np.where(hot)[0]
    num[idx[weak], N["instantWallCooldownAnchorMs"]] = 0.0
    ok = ~weak
    if ok.any():
        charge = float(F(float(F(tuning.get("chargeInstAccelGaugeByWall", 0.0))) * capacity))
        sel = idx[ok]
        num[sel, N["instantGauge"]] = np.minimum(
            capacity, np.float32(num[sel, N["instantGauge"]] + charge))


def frame_pre(num, flg, now_ms, elapsed_ms, grounded, on_jump, tuning):
    apply_jump_surface_tuning(num, grounded, on_jump)
    # advanceVehicleFrame clears the landing/collision motion report before
    # the event systems run.
    flg[:, G["collisionMotionHit"]] = 0
    num[:, N["collisionMotionStrength"]] = 0.0
    flg[:, G["landingMotionTrigger"]] = 0
    num[:, N["landingShockAudioStrength"]] = 0.0
    update_event_gravity(num, flg, now_ms, grounded)
    advance_obstacle_suppression(num, flg, elapsed_ms)
    settle_instant_wall_charge(num, now_ms, tuning)
