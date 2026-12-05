"""Vectorised ``physref.frame_end``.

Everything here mirrors the scalar reference operation for operation, including
where ``f()`` (Math.fround) is applied.  ``check_frame_end.py`` compares the two
on every frame of a trace; nothing calls this module unvalidated.

``update_team_gauge`` is only implemented for the case where the team booster is
off (it is a no-op there); enabling it raises instead of guessing.
"""

from __future__ import annotations

import math

import numpy as np

F = np.float32

N = {
    "teamGaugeValue": 4, "teamGaugeTickMs": 5, "teamGaugeCharge": 6,
    "resetRefillInitial": 11, "resetRefillRemaining": 12, "resetRefillAnchorMs": 13,
    "wallCollisionPreSpeedKmh": 14, "wallCollisionAnchorMs": 15,
    "physicsState": 35, "stateRemainingMs": 36, "dualBoosterMode": 37,
    "dualBoosterState": 38, "chargerPendingUses": 48, "chargerExpiryMs": 49,
    "teamSlotWindowEndMs": 51, "cachedDisplaySpeedKmh": 57,
    "teamGaugeSettledAtMs": 83, "dualReadyRemainingMs": 84,
}
G = {
    "chargerActive": 17, "chargerEnabled": 16, "dualBoosterTeam": 11,
    "dualActiveSpeedLocked": 33, "teamGaugeFullPending": 5,
}


def u32(x):
    return np.int64(np.asarray(x, dtype=np.int64) & 0xFFFFFFFF)


def _u32_vec(x, n):
    arr = u32(x)
    return np.broadcast_to(arr, (n,)) if arr.ndim == 0 else arr


def cache_display_speed(num, vel):
    vx, vy, vz = vel[:, 0].astype(np.float64), vel[:, 1].astype(np.float64), vel[:, 2].astype(np.float64)
    a = np.float32(vx * vx)
    b = np.float32(vz * vz)
    c = np.float32(a + b)
    d = np.float32(vy * vy)
    e = np.float32(c + d)
    speed = np.float32(np.sqrt(e.astype(np.float64)))
    num[:, N["cachedDisplaySpeedKmh"]] = np.float32(speed * np.float32(3.5999999046325684))


def expire_charger(num, flg, now_ms):
    exp = num[:, N["chargerExpiryMs"]]
    m = ((exp != 0) & (flg[:, G["chargerActive"]] != 0)
         & (flg[:, G["chargerEnabled"]] != 0) & ~(now_ms <= exp))
    if m.any():
        flg[m, G["chargerActive"]] = 0
        num[m, N["chargerExpiryMs"]] = 0.0
        num[m, N["chargerPendingUses"]] = 0.0


class Dual:
    """The pieces of ``update_dual_booster`` that are not plain numbers."""

    def __init__(self, tuning, item_mode, auto, arm):
        self.enabled = bool(tuning.get("dualBoosterEnabled"))
        self.low = float(F(tuning.get("dualTransLowSpeed", 0.0)))
        self.tick_min = tuning.get("dualBoosterTickMin", 0.0)
        self.tick_max = tuning.get("dualBoosterTickMax", 0.0)
        self.normal = tuning.get("normalBoosterTime", 0)
        self.team = tuning.get("teamBoosterTime", 0)
        self.item_mode = item_mode
        self.auto = auto
        self.arm = arm

    def refresh(self, num, flg):
        """Mirrors _refresh_dual_booster_ready.  Returns (has_remaining, remaining)."""
        n = num.shape[0]
        ready = np.zeros(n, dtype=bool)
        remaining = np.zeros(n)
        if not self.enabled or self.item_mode:
            num[:, N["dualReadyRemainingMs"]] = 0.0
            return ready, remaining

        ps = num[:, N["physicsState"]]
        lock = ((flg[:, G["dualActiveSpeedLocked"]] != 0) & ((ps == 3) | (ps == 4)))
        if lock.any():
            num[lock, N["dualBoosterState"]] = 4.0
            num[lock, N["dualBoosterMode"]] = 0.0
            num[lock, N["dualReadyRemainingMs"]] = 0.0
        live = ~lock & ((ps == 3) | (ps == 4))
        dead = ~lock & ~live
        if dead.any():
            num[dead, N["dualReadyRemainingMs"]] = 0.0
            num[dead, N["dualBoosterState"]] = np.where(ps[dead] == 0, 0.0, 1.0)
            # _clear_dual_booster_ready only resets the mode when it is 1.
            num[dead, N["dualBoosterMode"]] = np.where(
                num[dead, N["dualBoosterMode"]] == 1, 0.0, num[dead, N["dualBoosterMode"]])
        if not live.any():
            return ready, remaining

        duration = np.where(ps[live] == 4, float(math.trunc(self.team)),
                            float(math.trunc(self.normal)))
        elapsed = duration - num[live, N["stateRemainingMs"]]
        tick = np.float32(np.float32(duration) / np.float32(100))
        minimum = np.trunc(np.float32(tick * np.float32(self.tick_min))).astype(np.float64)
        maximum = np.trunc(np.float32(tick * np.float32(self.tick_max))).astype(np.float64)
        speed = num[live, N["cachedDisplaySpeedKmh"]]
        cls = np.where(elapsed > maximum + 50, 3.0,
                       np.where(elapsed < minimum, 2.0,
                                np.where(self.low > speed, 4.0,
                                         np.where(num[live, N["dualBoosterState"]] == 6, 6.0,
                                                  np.where(self.auto, 7.0, 8.0)))))
        idx = np.where(live)[0]
        num[idx, N["dualBoosterState"]] = cls

        below = cls < 6
        if below.any():
            num[idx[below], N["dualReadyRemainingMs"]] = 0.0
            num[idx[below], N["dualBoosterMode"]] = np.where(
                num[idx[below], N["dualBoosterMode"]] == 1, 0.0,
                num[idx[below], N["dualBoosterMode"]])
        good = ~below
        if good.any():
            sel = idx[good]
            num[sel, N["dualBoosterMode"]] = 1.0
            rem = np.maximum(0.0, maximum[good] - elapsed[good])
            num[sel, N["dualReadyRemainingMs"]] = rem
            ready[sel] = True
            remaining[sel] = maximum[good] - elapsed[good]
        return ready, remaining

    def update(self, num, flg):
        """Mirrors update_dual_booster, returning the captured animation input."""
        ai = {
            "physicsState": num[:, N["physicsState"]].copy(),
            "displaySpeedKmh": num[:, N["cachedDisplaySpeedKmh"]].copy(),
            "dualMode": num[:, N["dualBoosterMode"]].copy(),
            "dualBoosterState": num[:, N["dualBoosterState"]].copy(),
        }
        ready, remaining = self.refresh(num, flg)
        ai["dualReadyRemainingMs"] = np.where(ready, remaining, np.nan)

        ps = num[:, N["physicsState"]]
        m10 = ps == 10
        low = self.low > num[:, N["cachedDisplaySpeedKmh"]]
        land = m10 & low
        if land.any():
            num[land, N["physicsState"]] = np.where(flg[land, G["dualBoosterTeam"]] != 0, 4.0, 3.0)
            num[land, N["dualBoosterState"]] = 4.0
            num[land, N["dualBoosterMode"]] = 0.0
            num[land, N["dualReadyRemainingMs"]] = 0.0
            flg[land, G["dualActiveSpeedLocked"]] = 1
        air = m10 & ~low
        if air.any():
            num[air, N["dualBoosterMode"]] = 3.0
            num[air, N["dualReadyRemainingMs"]] = 0.0

        if self.arm:
            num[ready, N["dualBoosterState"]] = 6.0
        fire = ready & (num[:, N["dualBoosterState"]] == 6) & (remaining <= 0)
        if fire.any():
            flg[fire, G["dualBoosterTeam"]] = np.where(num[fire, N["physicsState"]] == 4, 1, 0)
            num[fire, N["physicsState"]] = 10.0
            num[fire, N["dualBoosterState"]] = 5.0
            num[fire, N["dualBoosterMode"]] = 3.0
            num[fire, N["dualReadyRemainingMs"]] = 0.0
        return ai


def update_team_gauge(num, flg, now_ms, cfg):
    if cfg.item_mode or not cfg.team_booster:
        return
    raise NotImplementedError("team booster control is not vectorised")


def update_team_slot_window(num, now_ms):
    end = num[:, N["teamSlotWindowEndMs"]]
    m = (end != 0) & ~(now_ms < end)
    if m.any():
        num[m, N["teamSlotWindowEndMs"]] = 0.0


def settle_wall_gauge(num, now_ms, tuning):
    if not (int(tuning.get("wallCollGaugeCooldownTime", 0)) & 0xFFFFFFFF):
        return
    speed = num[:, N["cachedDisplaySpeedKmh"]]
    anchor = u32(num[:, N["wallCollisionAnchorMs"]])
    idle = anchor == 0
    num[idle, N["wallCollisionPreSpeedKmh"]] = speed[idle]
    now = _u32_vec(now_ms, num.shape[0])
    hot = (~idle) & (num[:, N["resetRefillAnchorMs"]] == 0) & ~(now < u32(anchor + 500))
    if not hot.any():
        return
    num[hot, N["wallCollisionAnchorMs"]] = 0.0
    num[hot, N["resetRefillAnchorMs"]] = now[hot]
    loss = np.float32(num[hot, N["wallCollisionPreSpeedKmh"]] - speed[hot])
    mx = np.float32(tuning.get("wallCollGaugeMaxVelLoss", 0.0))
    mn = np.float32(tuning.get("wallCollGaugeMinVelLoss", 0.0))
    bad = np.isnan(loss) | np.isnan(mn)
    idx = np.where(hot)[0]
    if bad.any():
        num[idx[bad], N["resetRefillAnchorMs"]] = 0.0
    ok = ~bad
    high = ok & (loss >= mx)
    low = ok & (loss < mn)
    mid = ok & ~high & ~low
    if high.any():
        num[idx[high], N["resetRefillInitial"]] = 1.01
        num[idx[high], N["resetRefillRemaining"]] = 1.01
    if low.any():
        num[idx[low], N["resetRefillAnchorMs"]] = 0.0
    if mid.any():
        frac = np.float32(np.float32(loss[mid] - mn) / np.float32(mx - mn))
        num[idx[mid], N["resetRefillInitial"]] = frac
        num[idx[mid], N["resetRefillRemaining"]] = frac


def frame_end(num, flg, vel, now_ms, tuning, cfg):
    """In-place vectorised frame_end; returns the animation input arrays."""
    cache_display_speed(num, vel)
    expire_charger(num, flg, now_ms)
    ai = cfg.dual.update(num, flg)
    update_team_gauge(num, flg, now_ms, cfg)
    update_team_slot_window(num, now_ms)
    settle_wall_gauge(num, now_ms, tuning)
    return ai
