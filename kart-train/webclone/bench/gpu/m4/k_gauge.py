"""Triton gauge/timer stages inside a physics substep.

pre_gauge:  road cooldown + booster-charge surface + speed-charge eligibility
post_gauge: instant acceleration gauge + drift gauge + speed gauge
            + wall-reset gauge refill
"""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, div, mul, sub


@triton.jit
def u32(x):
    return x.to(tl.int64) & 0xFFFFFFFF


@triton.jit
def pre_gauge_kernel(
    road_cooldown, seconds, active, surface_code, cached_kmh, contact, physics_state,
    drift_window, drift_max_gauge, charge_boost_by_speed, auto_charge_low,
    committed_gauge,
    out_road_cooldown, out_tach, out_committed,
    N: tl.constexpr,
):
    i = tl.arange(0, N)
    elapsed = tl.load(seconds + i)
    active_m = tl.load(active + i) != 0.0
    cooldown = tl.load(road_cooldown + i)
    cooldown = tl.where(active_m, tl.where(elapsed <= cooldown, sub(cooldown, elapsed), 0.0),
                        cooldown)

    committed = tl.load(committed_gauge + i)
    bcharge = tl.load(surface_code + i) == 5
    limit = tl.maximum(tl.load(drift_max_gauge + i), 1.0)
    committed = tl.where(active_m & bcharge,
                         tl.minimum(limit, add(committed, 1.600000023841858)), committed)

    maximum = tl.maximum(tl.load(drift_max_gauge + i), 1.0)
    tach = (tl.load(charge_boost_by_speed + i) != 0.0) & (maximum != 1.0) \
        & (tl.load(contact + i) != 0.0) & (tl.load(physics_state + i) == 0.0) \
        & (tl.load(drift_window + i) == 0.0) \
        & (tl.load(cached_kmh + i) >= tl.load(auto_charge_low + i))

    tl.store(out_road_cooldown + i, cooldown)
    tl.store(out_tach + i, tl.where(tach, 1.0, 0.0))
    tl.store(out_committed + i, committed)


@triton.jit
def post_gauge_kernel(
    seconds, full3d, item_mode, grounded, local_forward, local_right,
    cached_kmh, physics_state, charger_enabled, charger_active,
    drift_window, tach, drift_max_gauge, auto_charge_low,
    inst_length, inst_grip, inst_boost, inst_boost_added,
    drift_factor, boost_rate, boost_rate_added,
    wall_cooldown, reset_initial, reset_remaining, reset_anchor, now_ms,
    instant_gauge, instant_active, pending, drift_elapsed, committed,
    out_instant_gauge, out_instant_active, out_pending, out_drift_elapsed,
    out_committed, out_reset_initial, out_reset_remaining,
    N: tl.constexpr,
):
    i = tl.arange(0, N)
    dt = tl.load(seconds + i)
    full = tl.load(full3d + i) != 0
    item = tl.load(item_mode + i) != 0
    charged = (tl.load(charger_enabled + i) != 0) & (tl.load(charger_active + i) != 0)
    state = tl.load(physics_state + i)
    speed = tl.load(cached_kmh + i)

    # ---- update_instant_acceleration_charge ------------------------------
    capacity = tl.load(inst_length + i)
    instant = tl.load(instant_gauge + i)
    active = tl.load(instant_active + i) != 0
    drain = tl.maximum(0.0, sub(instant, mul(1000.0, dt)))
    drain_off = ~(drain > 0.0)
    rate = tl.where(state == 0.0, tl.load(inst_grip + i), tl.load(inst_boost + i))
    rate = tl.where((state != 0.0) & charged, add(rate, tl.load(inst_boost_added + i)), rate)
    charge = mul(mul(rate, dt), capacity)
    gain = tl.minimum(capacity, add(instant, charge))
    cap_on = capacity > 0.0
    can_charge = cap_on & ~active & (speed >= tl.load(auto_charge_low + i))
    instant = tl.where(cap_on, tl.where(active, drain, tl.where(can_charge, gain, instant)), instant)
    active = tl.where(cap_on, tl.where(active, drain > 0.0, active), active)

    # ---- accumulate_drift_gauge ------------------------------------------
    window = tl.load(drift_window + i) != 0
    eligible = ~item & ((tl.load(grounded + i) != 0.0) | full) & window \
        & (tl.load(local_forward + i) >= 0.0)
    maximum = tl.load(drift_max_gauge + i)
    right = tl.load(local_right + i)
    base = mul(mul(right, right), dt)
    base = tl.where(full, mul(base, 2.0), base)
    elapsed = add(tl.load(drift_elapsed + i), tl.where(eligible, dt, 0.0))
    weighted = tl.where(elapsed < 0.20000000298023224, mul(3.0, base),
               tl.where(elapsed < 0.5, mul(1.5, base),
                        div(base, mul(2.0, elapsed))))
    weighted = tl.where(charged, mul(weighted, tl.load(drift_factor + i)), weighted)
    limited = eligible & (maximum == 1.0)
    pending = tl.load(pending + i)
    pending = tl.where(limited, 1.0,
                       tl.where(eligible & ~limited, add(pending, weighted), pending))

    # ---- accumulate_speed_gauge ------------------------------------------
    tach_on = tl.load(tach + i) != 0.0
    speed_eligible = tach_on & ~item
    elapsed = tl.where(speed_eligible, add(elapsed, dt), elapsed)
    rate_b = tl.load(boost_rate + i)
    rate_b = tl.where(charged, add(rate_b, tl.load(boost_rate_added + i)), rate_b)
    gain_b = mul(dt, rate_b)
    gain_b = tl.where(full, mul(gain_b, 2.0), gain_b)
    committed = tl.load(committed + i)
    updated = add(committed, tl.where(speed_eligible, gain_b, 0.0))
    cap = tl.maximum(maximum, 1.0)
    committed = tl.where(speed_eligible, tl.where(updated >= cap, cap, updated), committed)

    # ---- advance_reset_gauge_refill --------------------------------------
    cooldown = u32(tl.load(wall_cooldown + i))
    initial = tl.load(reset_initial + i)
    remaining = tl.load(reset_remaining + i)
    on = (cooldown != 0) & (remaining > 0.0)
    now = u32(tl.load(now_ms + i))
    anchor = u32(tl.load(reset_anchor + i))
    expired = ~(now < ((anchor + cooldown) & 0xFFFFFFFF))
    initial = tl.where(on & expired, 0.0, initial)
    remaining = tl.where(on & expired, 0.0, remaining)
    late = ~(now < ((anchor + 500) & 0xFFFFFFFF))
    amount_late = mul(remaining, cap)
    fraction = mul(mul(initial, dt), 2.0)
    amount_frac = mul(fraction, cap)
    amount_rest = mul(remaining, cap)
    amount = tl.where(late, amount_late, tl.where(fraction < remaining, amount_frac, amount_rest))
    late_m = on & ~expired & late
    frac_m = on & ~expired & ~late & (fraction < remaining)
    rest_m = on & ~expired & ~late & ~(fraction < remaining)
    initial = tl.where(expired | late_m | rest_m, 0.0, initial)
    remaining = tl.where(frac_m, sub(remaining, fraction),
                         tl.where(expired | late_m | rest_m, 0.0, remaining))
    committed = tl.where(on & ~expired, tl.minimum(cap, add(committed, amount)), committed)

    tl.store(out_instant_gauge + i, instant)
    tl.store(out_instant_active + i, tl.where(active, 1.0, 0.0))
    tl.store(out_pending + i, pending)
    tl.store(out_drift_elapsed + i, elapsed)
    tl.store(out_committed + i, committed)
    tl.store(out_reset_initial + i, initial)
    tl.store(out_reset_remaining + i, remaining)
