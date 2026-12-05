"""Vectorised ``physref.post_frame`` (the animation-slot state machine).

``run_frame --gate-post-frame`` compares the animation slot — and the machine's
internal state — against the scalar reference on every frame.
"""

from __future__ import annotations

import numpy as np

from physref import NEXT_ANIM_STATE

SLOT = 50
DUAL_MODE = 37
PHYSICS = 35


class Anim:
    def __init__(self, vehicle, envs):
        self.clips = {int(k): v for k, v in (vehicle.animation.clips or {}).items()}
        self.state = np.full(envs, int(vehicle.animation.state), dtype=np.int64)
        self.entered = np.full(envs, float(vehicle.animation.entered_at))
        self.override = np.full(envs, float(vehicle.animation.override))
        self.last_physics = np.full(envs, float(vehicle.last_physics_state))
        self.max_state = max(self.clips) if self.clips else 0
        self.durations = np.zeros(self.max_state + 1)
        for k, v in self.clips.items():
            self.durations[k] = v
        self.next_state = np.full(self.max_state + 1, -1, dtype=np.int64)
        for k, v in NEXT_ANIM_STATE.items():
            if k <= self.max_state:
                self.next_state[k] = v
        self.has_clip = np.zeros(self.max_state + 1, dtype=bool)
        for k in self.clips:
            self.has_clip[k] = True

    def _enter(self, mask, state, time_ms, duration):
        if not mask.any():
            return
        if state > self.max_state or not self.has_clip[state]:
            return
        self.state[mask] = state
        time_values = np.asarray(time_ms)
        self.entered[mask] = time_values[mask] if time_values.ndim else time_ms
        self.override[mask] = (np.where(np.asarray(duration) > 0, duration, 0.0)[mask]
                               if np.ndim(duration) else (duration if duration > 0 else 0.0))

    def advance(self, mask, now_ms, charging, transform, dual_mode, physics_state, num):
        dual12 = mask & ((dual_mode == 1) | (dual_mode == 2))
        self._enter(dual12 & charging & (self.state == 2), 4, now_ms, transform)
        self._enter(mask & ~dual12 & (physics_state != 10)
                    & ((self.state == 4) | (self.state == 5)), 6, now_ms, 0)
        self._enter(mask & charging & ((self.state == 0) | (self.state == 3)), 1, now_ms, transform)
        self._enter(mask & ~charging & ((self.state == 1) | (self.state == 2)), 3, now_ms, 0)

        zero = mask & (self.entered == 0)
        now_values = np.asarray(now_ms)
        self.entered[zero] = now_values[zero] if now_values.ndim else now_ms

        sel = np.minimum(self.state, self.max_state)
        nxt = self.next_state[sel]
        dur = np.where(self.override > 0, self.override, self.durations[sel])
        ready = mask & self.has_clip[sel] & (nxt >= 0) & ((now_ms - self.entered) >= dur)
        if ready.any():
            tgt = nxt[ready]
            self.state[ready] = tgt
            self.entered[ready] = now_values[ready] if now_values.ndim else now_ms
            self.override[ready] = 0.0

        slots = np.where(mask, self.state.astype(np.float64), num[:, SLOT])
        num[:, SLOT] = slots

        ps = num[:, PHYSICS]
        changed = ps != self.last_physics
        self.last_physics = np.where(changed, ps, self.last_physics)
        dual_use = changed & (ps == 10) & (num[:, DUAL_MODE] == 3)
        if dual_use.any():
            self._enter(dual_use & (self.state < 4), 4, 0.0, 1)
            num[dual_use, SLOT] = self.state[dual_use].astype(np.float64)


def post_frame(num, anim, ai, now_ms, cfg, mask=None):
    """Mirrors physref.post_frame for the animation slot."""
    ps = ai["physicsState"]
    if cfg.transform_auto_charge:
        charging = ai["displaySpeedKmh"] > cfg.auto_charge_low_speed
    else:
        charging = np.zeros(num.shape[0], dtype=bool)
    charging = charging | ((ps > 2) & (ps < 12))
    if mask is None:
        mask = np.ones(num.shape[0], dtype=bool)
    anim.advance(mask, now_ms, charging, cfg.transform_time,
                 ai["dualMode"], ps, num)
