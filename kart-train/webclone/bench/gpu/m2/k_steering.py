"""Triton port of apply_steering_and_tires."""

from __future__ import annotations

import triton
import triton.language as tl

from ops import add, div, exp64, mul, sqrt, sub


@triton.jit
def steering_kernel(
    force, torque, right, forward,
    sec, raw_steer, inverted, forward_in, ang_y, road,
    fspeed, rspeed, body_speed, gravity_force,
    steer_exp_scale, catchup_steer_scale,
    steering_env, steering_angle, one_drift, active_drift, tire_transient,
    forward_one_shot, b44, b50, physics_state, state_remaining_ms,
    trigger_phase, trigger_timer, gauge_window, gauge_elapsed,
    pending_gauge, committed_gauge, last_committed_pending,
    drift_decay, trigger_raw_steer, tire_env, tire_env_rate, road_transient,
    drift_tail_latch, drive_suppressed, now_ms, moto_ts_ms, moto_torque, moto_presentation,
    max_steer_deg, steer_constraint, front_grip_factor, rear_grip_factor,
    drift_trig_factor, drift_trig_time, drift_slip_factor,
    drift_lean_factor, steer_lean_factor, corner_draw_factor,
    drift_max_gauge, motorcycle,
    out_force, out_torque,
    out_steering_angle, out_steering_env,
    out_one_drift, out_active_drift, out_tire_transient,
    out_b44, out_b50, out_physics_state, out_state_remaining_ms,
    out_trigger_phase, out_trigger_timer, out_gauge_window, out_gauge_elapsed,
    out_pending, out_committed, out_last_pending, out_drift_decay,
    out_trigger_raw_steer, out_tire_env, out_tire_env_rate, out_road_transient,
    out_drift_tail_latch, out_moto_ts, out_moto_torque, out_moto_presentation,
    active_mask, out_moto_number,
    N: tl.constexpr,
):
    i = tl.arange(0, N)

    fx = tl.load(force + i * 3 + 0)
    fy = tl.load(force + i * 3 + 1)
    fz = tl.load(force + i * 3 + 2)
    tx = tl.load(torque + i * 3 + 0)
    ty = tl.load(torque + i * 3 + 1)
    tz = tl.load(torque + i * 3 + 2)
    rx = tl.load(right + i * 3 + 0)
    ry = tl.load(right + i * 3 + 1)
    rz = tl.load(right + i * 3 + 2)
    fwx = tl.load(forward + i * 3 + 0)
    fwy = tl.load(forward + i * 3 + 1)
    fwz = tl.load(forward + i * 3 + 2)

    s = tl.load(sec + i)
    suppressed = tl.load(drive_suppressed + i) != 0
    fs = tl.load(fspeed + i)
    ls = tl.load(rspeed + i)
    gravity = tl.load(gravity_force + i)
    motorcycle_ = tl.load(motorcycle + i) != 0

    # ---- steering angle ----
    gs = sqrt(add(mul(fs, fs), mul(ls, ls)))
    direction = tl.where(fs > 0, 1.0, -1.0)
    raw = tl.load(raw_steer + i)
    steer = mul(raw, tl.where(tl.load(inverted + i) != 0, -1.0, 1.0))
    max_steer = div(mul(3.141592025756836, tl.load(max_steer_deg + i)), 180.0)
    angle = mul(steer, max_steer)
    constraint = div(fs, tl.load(steer_constraint + i))
    constraint = mul(constraint, tl.load(steer_exp_scale + i))
    constraint = mul(constraint, tl.load(catchup_steer_scale + i))
    constraint = tl.abs(constraint)
    angle = mul(exp64(mul(constraint, -1.0)), angle)

    env = tl.load(steering_env + i)
    env_clip = (tl.load(forward_in + i) != 0) & (mul(env, angle) > 0) & (tl.abs(env) < tl.abs(angle))
    angle = tl.where(env_clip, env, angle)
    env = tl.where(env_clip, env, angle)

    one0 = tl.load(one_drift + i)
    active0 = tl.load(active_drift + i)
    drifting_at_entry = (active0 != 0) | (one0 != 0)
    one = tl.zeros((N,), tl.int1)
    active = active0 != 0
    trigger = tl.load(trigger_phase + i) != 0
    road0 = tl.load(road + i)
    road_now = road0
    b44_now = tl.load(b44 + i)
    b50_now = tl.load(b50 + i)
    physics_now = tl.load(physics_state + i)
    state_remaining_now = tl.load(state_remaining_ms + i)

    ground_high = gs > 5.0
    front_yaw = div(mul(tl.load(ang_y + i), 0.5), gs)
    rear_yaw = front_yaw
    lateral_ratio = div(ls, gs)
    transient = tl.minimum(mul(tl.abs(tl.load(tire_transient + i)), 2.0), 0.9900000095367432)
    denom = add(mul(0.9000000357627869, transient), 1.1399999856948853)
    lateral_ratio = tl.where(motorcycle_, div(lateral_ratio, denom), lateral_ratio)

    # road=1/2 and forwardOneShot: bail out of the special surface.
    special = (road_now > 0) & (tl.load(forward_one_shot + i) != 0)
    # TIRE_ROAD_TABLE[2 * road][7] is 0.6 for both dirt and slip.
    limit = 0.6000000238418579
    drop = special & (tl.abs(lateral_ratio) > limit) & ~(b44_now > 0)
    road_now = tl.where(drop, 0, road_now)
    b50_now = tl.where(drop, 0.0, b50_now)
    b44_now = tl.where(drop, 0.5, b44_now)
    physics_now = tl.where(drop, 2.0, physics_now)
    state_remaining_now = tl.where(drop, 0.0, state_remaining_now)

    one = one | ((active0 == 0) & ~trigger & (tl.abs(ls) > mul(tl.abs(fs), 1.2))
                 & (gs > 15.0))

    # ---- branch 1: trigger phase ----
    in_trigger = ground_high & trigger
    tire_env_now = tl.load(tire_env + i)
    tire_env_rate_now = tl.load(tire_env_rate + i)
    drift_decay_now = tl.load(drift_decay + i)
    trigger_timer_now = tl.load(trigger_timer + i)
    trigger_raw_now = tl.load(trigger_raw_steer + i)
    gauge_window_now = tl.load(gauge_window + i) != 0
    gauge_elapsed_now = tl.load(gauge_elapsed + i)
    pending_now = tl.load(pending_gauge + i)
    committed_now = tl.load(committed_gauge + i)
    last_pending_now = tl.load(last_committed_pending + i)
    road_transient_now = tl.load(road_transient + i)
    drift_tail_now = tl.load(drift_tail_latch + i) != 0
    moto_ts_now = tl.load(moto_ts_ms + i)
    moto_torque_now = tl.load(moto_torque + i)
    moto_pres_now = tl.load(moto_presentation + i)

    grip_front = tl.zeros((N,), tl.float32)
    grip_rear = tl.zeros((N,), tl.float32)
    lean = tl.zeros((N,), tl.float32)
    ordinary = tl.zeros((N,), tl.int1)

    # trigger entry resets these unconditionally within the branch.
    tire_env_now = tl.where(in_trigger, 0.0, tire_env_now)
    tire_env_rate_now = tl.where(in_trigger, 0.0, tire_env_rate_now)
    grip_front = tl.where(in_trigger, 0.0, grip_front)
    # CN client product order (see client/src/driving/steering-tires.ts).
    trig_rear = mul(mul(mul(gravity, -1.0), tl.load(front_grip_factor + i)),
                    mul(tl.load(drift_trig_factor + i), mul(steer, max_steer)))
    trig_rear = tl.where(motorcycle_, mul(trig_rear, 1.0800000429153442), trig_rear)
    grip_rear = tl.where(in_trigger, trig_rear, grip_rear)

    timer_active = trigger_timer_now > 0
    dec_timer = sub(trigger_timer_now, s)
    expired = timer_active & ~(dec_timer > 0)
    trigger_timer_now = tl.where(in_trigger & timer_active, dec_timer, trigger_timer_now)
    trigger_timer_now = tl.where(in_trigger & expired, 0.0, trigger_timer_now)
    trigger = tl.where(in_trigger & expired, False, trigger)
    start_window = in_trigger & expired & ~gauge_window_now
    gauge_window_now = tl.where(start_window, True, gauge_window_now)
    gauge_elapsed_now = tl.where(start_window, 0.0, gauge_elapsed_now)
    pending_now = tl.where(start_window, 0.0, pending_now)
    start_trigger = in_trigger & ~timer_active
    trigger_timer_now = tl.where(start_trigger, tl.load(drift_trig_time + i), trigger_timer_now)
    drift_decay_now = tl.where(start_trigger, mul(tl.load(drift_trig_time + i), 2.0),
                               drift_decay_now)
    trigger_raw_now = tl.where(start_trigger, raw, trigger_raw_now)
    tire_transient_now = tl.load(tire_transient + i)
    mt = (in_trigger & timer_active
          & (tl.abs(tire_transient_now) < 0.6599999666213989) & motorcycle_)
    tire_transient_now = tl.where(
        mt, add(tire_transient_now, mul(0.0020000000949949026, trigger_raw_now)),
        tire_transient_now)

    # ---- branch 2: active/drift decay/one substep/road transient ----
    decay_group = ground_high & ~in_trigger & (
        active | (drift_decay_now > 0) | one | (road_transient_now > 0))
    moto_ts_now = tl.where(decay_group, tl.load(now_ms + i), moto_ts_now)

    dirt = road_now == 1
    # road==1 active drift envelope path
    dirt_active = decay_group & dirt & active
    sf = div(gs, 120.0)
    blend = tl.minimum(mul(sf, sf), 1.0)
    te = add(mul(mul(sub(1.0, tire_env_now), 1e-6), blend), tire_env_now)
    ter = add(mul(mul(sub(1.0, tire_env_rate_now), 5e-3), 1.0), tire_env_rate_now)
    tire_env_now = tl.where(dirt_active, te, tire_env_now)
    tire_env_rate_now = tl.where(dirt_active, ter, tire_env_rate_now)
    scale = sub(1.0, tire_env_rate_now)
    fx = tl.where(dirt_active, mul(fx, scale), fx)
    fy = tl.where(dirt_active, mul(fy, scale), fy)
    fz = tl.where(dirt_active, mul(fz, scale), fz)
    tire_env_now = tl.where(dirt_active & (tire_env_now > 1.0), 1.0, tire_env_now)

    angle_dirt = mul(mul(steer, max_steer), 1.0)
    front_factor = add(tl.load(front_grip_factor + i), 0.0)
    rear_factor = sub(add(tl.load(rear_grip_factor + i), 0.0), tire_env_rate_now)
    dfront = mul(mul(gravity, front_factor),
                 sub(sub(mul(angle_dirt, direction), lateral_ratio), front_yaw))
    drear = mul(mul(gravity, rear_factor), add(mul(lateral_ratio, -1.0), rear_yaw))
    dfront = mul(mul(tl.load(drift_slip_factor + i), tire_env_now), dfront)
    drear = mul(mul(tl.load(drift_slip_factor + i), tire_env_now), drear)
    grip_front = tl.where(dirt_active, dfront, grip_front)
    grip_rear = tl.where(dirt_active, drear, grip_rear)

    # road==1 non-active path
    dirt_idle = decay_group & dirt & ~active
    te2 = add(mul(sub(1.0, tire_env_now), 1e-3), tire_env_now)
    tire_env_now = tl.where(dirt_idle, te2, tire_env_now)
    tire_env_rate_now = tl.where(dirt_idle, 0.0, tire_env_rate_now)
    angle_dirt2 = mul(angle, 1.0)
    dfront2 = mul(mul(gravity, add(tl.load(front_grip_factor + i), 0.0)),
                  sub(sub(mul(angle_dirt2, direction), lateral_ratio), front_yaw))
    drear2 = mul(mul(gravity, add(tl.load(rear_grip_factor + i), 0.0)),
                 add(mul(lateral_ratio, -1.0), rear_yaw))
    dfront2 = mul(mul(tl.load(drift_slip_factor + i), 1.0), dfront2)
    drear2 = mul(mul(tl.load(drift_slip_factor + i), 1.0), drear2)
    grip_front = tl.where(dirt_idle, dfront2, grip_front)
    grip_rear = tl.where(dirt_idle, drear2, grip_rear)
    road_transient_now = tl.where(
        dirt_active | dirt_idle, tl.maximum(sub(road_transient_now, s), 0.0),
        road_transient_now)

    # active drift, road != 1
    active_other = decay_group & ~dirt & active
    v1 = tl.where(road_now == 0, 0.0, -2.0)
    v2 = tl.where(road_now == 0, 0.0, -2.0)
    v3 = tl.where(road_now == 0, 1.0, 1.0)
    afront = mul(mul(gravity, add(tl.load(front_grip_factor + i), v1)),
                 sub(sub(mul(mul(steer, max_steer), direction), lateral_ratio), front_yaw))
    arear = mul(mul(gravity, add(tl.load(rear_grip_factor + i), v2)),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    afront = mul(mul(tl.load(drift_slip_factor + i), v3), afront)
    arear = mul(mul(tl.load(drift_slip_factor + i), v3), arear)
    grip_front = tl.where(active_other, afront, grip_front)
    grip_rear = tl.where(active_other, arear, grip_rear)

    # decay group without active drift
    plain_drift = decay_group & ~active
    pfront = mul(mul(gravity, tl.load(front_grip_factor + i)),
                 sub(sub(mul(angle, direction), lateral_ratio), front_yaw))
    prear = mul(mul(gravity, tl.load(rear_grip_factor + i)),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    pfront = mul(tl.load(drift_slip_factor + i), pfront)
    prear = mul(tl.load(drift_slip_factor + i), prear)
    grip_front = tl.where(plain_drift, pfront, grip_front)
    grip_rear = tl.where(plain_drift, prear, grip_rear)

    lean = tl.where(decay_group,
                    mul(mul(add(grip_front, grip_rear), -1.0),
                        tl.load(drift_lean_factor + i)), lean)
    lean = tl.where(decay_group & ~(tl.load(body_speed + i) > 10.0), mul(lean, 0.5), lean)
    lean = tl.where(decay_group & motorcycle_, mul(lean, -0.3499999940395355), lean)
    moto_torque_now = tl.where(decay_group & motorcycle_, tl.abs(lean), moto_torque_now)
    drift_decay_now = tl.where(
        decay_group, tl.maximum(sub(drift_decay_now, s), 0.0), drift_decay_now)

    # ---- branch 3: ordinary turn ----
    ordinary = ground_high & ~in_trigger & ~decay_group
    tt = tl.load(tire_transient + i)
    tt = tl.where(ordinary & (tt > 0), tl.maximum(sub(tt, 0.002), 0.0), tt)
    tt = tl.where(ordinary & (tt < 0), tl.minimum(add(tt, 0.002), 0.0), tt)
    tire_transient_now = tt

    ord_dirt = ordinary & (road_now == 1)
    ord_slip = ordinary & (road_now == 2)
    # TIRE_ROAD_TABLE[2 * road][0]: dirt 340, slip 180.
    road_speed = tl.where(road_now == 1, 340.0, 180.0)
    ofrac = div(gs, road_speed)
    oblend = add(mul(mul(2.0, ofrac), ofrac), 0.5)
    oblend = tl.minimum(oblend, 1.0)
    surface_angle = tl.where(road_now == 2, mul(mul(steer, max_steer), oblend),
                             mul(add(1.0, oblend), angle))
    road_mult = tl.where(road_now == 2, 0.5, 1.0)
    rfront = mul(mul(gravity, tl.load(front_grip_factor + i)),
                 sub(sub(mul(surface_angle, direction), lateral_ratio), front_yaw))
    rrear = mul(mul(gravity, tl.load(rear_grip_factor + i)),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    rfront = mul(mul(tl.load(drift_slip_factor + i), road_mult), rfront)
    rrear = mul(mul(tl.load(drift_slip_factor + i), road_mult), rrear)
    grip_front = tl.where(ord_dirt | ord_slip, rfront, grip_front)
    grip_rear = tl.where(ord_dirt | ord_slip, rrear, grip_rear)

    ofront = mul(mul(gravity, tl.load(front_grip_factor + i)),
                 sub(sub(mul(angle, direction), lateral_ratio), front_yaw))
    orear = mul(mul(gravity, tl.load(rear_grip_factor + i)),
                add(mul(lateral_ratio, -1.0), rear_yaw))
    grip_front = tl.where(ordinary & (road_now == 0), ofront, grip_front)
    grip_rear = tl.where(ordinary & (road_now == 0), orear, grip_rear)
    lean = tl.where(ordinary,
                    mul(mul(add(grip_front, grip_rear), -1.0),
                        tl.load(steer_lean_factor + i)), lean)
    elapsed = (tl.load(now_ms + i) - moto_ts_now) & 4294967295
    lean = tl.where(ordinary & motorcycle_,
                    tl.where(elapsed > 700, mul(lean, -4.0), 0.0), lean)
    moto_torque_now = tl.where(ordinary & motorcycle_, 0.0, moto_torque_now)

    # ---- low speed ----
    low = ~ground_high
    tt = tl.load(tire_transient + i)
    tt = tl.where(low & (tt > 0), tl.maximum(sub(tt, 0.004), 0.0), tt)
    tt = tl.where(low & (tt < 0), tl.minimum(add(tt, 0.004), 0.0), tt)
    tire_transient_now = tl.where(low, tt, tire_transient_now)
    active = tl.where(low, False, active)
    trigger_timer_now = tl.where(low, 0.0, trigger_timer_now)
    drift_decay_now = tl.where(low, 0.0, drift_decay_now)
    trigger = tl.where(low, False, trigger)
    drift_tail_now = tl.where(low, False, drift_tail_now)
    moto_torque_now = tl.where(low & motorcycle_, 0.0, moto_torque_now)
    front_yaw_low = div(mul(tl.load(ang_y + i), 0.5), 5.0)
    rear_yaw_low = front_yaw_low
    lr_low = div(ls, 5.0)
    near_stop = tl.where(gs < 0.5, 0.0, mul(angle, direction))
    lfront = mul(mul(gravity, tl.load(front_grip_factor + i)),
                 sub(sub(near_stop, lr_low), front_yaw_low))
    lrear = mul(mul(gravity, tl.load(rear_grip_factor + i)),
                add(mul(lr_low, -1.0), rear_yaw_low))
    grip_front = tl.where(low, lfront, grip_front)
    grip_rear = tl.where(low, lrear, grip_rear)

    # ---- commit drift charge ----
    commit = ~suppressed & gauge_window_now & (low | ordinary)
    charge = add(committed_now, pending_now)
    cap = tl.load(drift_max_gauge + i)
    new_committed = tl.where(charge < cap, charge, cap)
    committed_now = tl.where(commit, new_committed, committed_now)
    gauge_window_now = tl.where(commit, False, gauge_window_now)
    gauge_elapsed_now = tl.where(commit, 0.0, gauge_elapsed_now)
    last_pending_now = tl.where(commit, pending_now, last_pending_now)
    pending_now = tl.where(commit, 0.0, pending_now)

    # ---- apply grip / drag / torque ----
    total = add(grip_front, grip_rear)
    yaw = sub(mul(0.5, grip_front), mul(0.5, grip_rear))
    corner = tl.where(ordinary, mul(mul(tl.abs(total), -1.0),
                                    tl.load(corner_draw_factor + i)), 0.0)
    fx = add(fx, add(add(mul(rx, total), mul(mul(fwx, -1.0), corner)), mul(0.0, 0.0)))
    fy = add(fy, add(add(mul(ry, total), mul(mul(fwy, -1.0), corner)), mul(0.0, 0.0)))
    fz = add(fz, add(add(mul(rz, total), mul(mul(fwz, -1.0), corner)), mul(0.0, 0.0)))
    ty = add(ty, yaw)
    tz = sub(tz, lean)

    # ---- drift tail latch ----
    tail_set = drift_tail_now & drifting_at_entry & ~active & ~one & (b50_now == 0)
    drift_tail_now = tl.where(tail_set, fs > 0, drift_tail_now)
    b50_now = tl.where(tail_set, 0.5, b50_now)

    write = ~suppressed & (tl.load(active_mask + i) != 0)
    moto_pres_now = tl.where(
        write & motorcycle_, mul(mul(tire_transient_now, -0.5), 6.0), moto_pres_now)

    # suppressed calls leave everything untouched
    tl.store(out_force + i * 3 + 0, tl.where(write, fx, tl.load(force + i * 3 + 0)))
    tl.store(out_force + i * 3 + 1, tl.where(write, fy, tl.load(force + i * 3 + 1)))
    tl.store(out_force + i * 3 + 2, tl.where(write, fz, tl.load(force + i * 3 + 2)))
    tl.store(out_torque + i * 3 + 0, tl.where(write, tx, tl.load(torque + i * 3 + 0)))
    tl.store(out_torque + i * 3 + 1, tl.where(write, ty, tl.load(torque + i * 3 + 1)))
    tl.store(out_torque + i * 3 + 2, tl.where(write, tz, tl.load(torque + i * 3 + 2)))
    tl.store(out_steering_angle + i, tl.where(write, angle, tl.load(steering_angle + i)))
    tl.store(out_steering_env + i, tl.where(write, env, tl.load(steering_env + i)))
    tl.store(out_one_drift + i, tl.where(write, one.to(tl.float32), one0))
    tl.store(out_active_drift + i, tl.where(write, active.to(tl.float32), active0.to(tl.float32)))
    tl.store(out_tire_transient + i, tl.where(write, tire_transient_now,
                                              tl.load(tire_transient + i)))
    tl.store(out_b44 + i, tl.where(write, b44_now, tl.load(b44 + i)))
    tl.store(out_b50 + i, tl.where(write, b50_now, tl.load(b50 + i)))
    tl.store(out_physics_state + i, tl.where(write, physics_now, tl.load(physics_state + i)))
    tl.store(out_state_remaining_ms + i, tl.where(write, state_remaining_now,
                                                 tl.load(state_remaining_ms + i)))
    tl.store(out_trigger_phase + i, tl.where(write, trigger.to(tl.float32),
                                             tl.load(trigger_phase + i).to(tl.float32)))
    tl.store(out_trigger_timer + i, tl.where(write, trigger_timer_now,
                                             tl.load(trigger_timer + i)))
    tl.store(out_gauge_window + i, tl.where(write, gauge_window_now.to(tl.float32),
                                            tl.load(gauge_window + i).to(tl.float32)))
    tl.store(out_gauge_elapsed + i, tl.where(write, gauge_elapsed_now,
                                             tl.load(gauge_elapsed + i)))
    tl.store(out_pending + i, tl.where(write, pending_now, tl.load(pending_gauge + i)))
    tl.store(out_committed + i, tl.where(write, committed_now, tl.load(committed_gauge + i)))
    tl.store(out_last_pending + i, tl.where(write, last_pending_now,
                                            tl.load(last_committed_pending + i)))
    tl.store(out_drift_decay + i, tl.where(write, drift_decay_now, tl.load(drift_decay + i)))
    tl.store(out_trigger_raw_steer + i, tl.where(write, trigger_raw_now,
                                                 tl.load(trigger_raw_steer + i)))
    tl.store(out_tire_env + i, tl.where(write, tire_env_now, tl.load(tire_env + i)))
    tl.store(out_tire_env_rate + i, tl.where(write, tire_env_rate_now,
                                             tl.load(tire_env_rate + i)))
    tl.store(out_road_transient + i, tl.where(write, road_transient_now,
                                              tl.load(road_transient + i)))
    tl.store(out_drift_tail_latch + i, tl.where(write, drift_tail_now.to(tl.float32),
                                                tl.load(drift_tail_latch + i).to(tl.float32)))
    tl.store(out_moto_ts + i, tl.where(write, moto_ts_now.to(tl.float32),
                                      tl.load(moto_ts_ms + i).to(tl.float32)))
    tl.store(out_moto_torque + i, tl.where(write, moto_torque_now, tl.load(moto_torque + i)))
    tl.store(out_moto_presentation + i, tl.where(write, moto_pres_now,
                                                 tl.load(moto_presentation + i)))
    tl.store(out_moto_number + i, tl.where(write, moto_ts_now.to(tl.float32),
                                           tl.load(out_moto_number + i)))
