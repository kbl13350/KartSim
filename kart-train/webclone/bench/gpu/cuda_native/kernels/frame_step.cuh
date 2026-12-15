#pragma once

// Single-responsibility module: Stage B (frame_begin_inline & frame_begin_ordered_inline)
// and Stage D (frame_end_post_inline) 8ms frame boundary state transitions.

#include "kernels/state_layout.cuh"

namespace kart_cuda {

// ============================================================================
// Stage B: frame_begin_kernel (including #313 repeat_down 3-stage steering!)
// ============================================================================
template <bool FAST_SPEED_MODE>
__device__ __forceinline__ void frame_begin_inline(
    int32_t e,
    int32_t frame_idx,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st
) {
    constexpr bool GRIP_OFF = FAST_SPEED_MODE;
    constexpr bool ITEM_OFF = FAST_SPEED_MODE;
    constexpr bool TEAM_OFF = FAST_SPEED_MODE;
    const bool grip_mode = GRIP_OFF ? false : (cfg.grip_mode != 0);
    const bool item_mode = ITEM_OFF ? false : (cfg.item_mode != 0);
    const bool team_booster = TEAM_OFF ? false : (cfg.team_booster != 0);
    const int64_t se = static_cast<int64_t>(cfg.stride_env);
    const double tick_ms_f64 = static_cast<double>(cfg.tick_ms);
    const float tick_ms_f32 = static_cast<float>(cfg.tick_ms);
    st.now_ms += tick_ms_f64;

    bool left_held = ((st.acc_bits >> 0) & 1u) != 0u;
    bool right_held = ((st.acc_bits >> 1) & 1u) != 0u;
    bool raw_drift = ((st.acc_bits >> 2) & 1u) != 0u;
    bool der_drift = ((st.acc_bits >> 3) & 1u) != 0u;
    bool started_hold = ((st.acc_bits >> 4) & 1u) != 0u;

    int32_t fwd_src = st.fwd_src;
    int32_t rev_src = st.rev_src;
    int32_t raw_st = st.raw_st;
    int32_t marker = st.marker;
    int32_t press_cnt = st.press_cnt;
    int32_t drift_dir = st.drift_dir;

    float ps = st.n35_ps;
    float state_rem = st.n36_state_rem;
    float b44 = st.n33_b44;
    float b50 = st.n34_b50;
    const float drift_decay = st.n30_drift_decay;
    const float local_fwd = st.n52_speed_fwd;
    const float body_spd = st.n55_speed_body;
    float road_trans = st.n29_road_trans;
    float inst_gauge = st.n7_inst_gauge;
    float dual_mode = st.n37_dual_mode;
    float dual_state = st.n38_dual_state;
    float dual_rem = st.n84_dual_rem;
    const float speed_kmh = st.n57_cached_kmh;

    bool act_drift = get_fbit(st.f_bits, 0);
    bool trig_phase = get_fbit(st.f_bits, 1);
    bool del_drift = get_fbit(st.f_bits, 3);
    bool inst_act = get_fbit(st.f_bits, 6);
    bool tail_latch = get_fbit(st.f_bits, 9);
    bool fwd_oneshot = get_fbit(st.f_bits, 10);
    const bool race_locked = get_fbit(st.f_bits, 12);
    const bool chg_en = get_fbit(st.f_bits, 16);
    bool chg_act = get_fbit(st.f_bits, 17);
    const bool contact_wk = get_fbit(st.f_bits, 20);
    bool dual_spd_lock = get_fbit(st.f_bits, 33);
    const int32_t surf_code = st.surface_code;

    const int64_t now_u32 = static_cast<int64_t>(st.now_ms) & 0xFFFFFFFFLL;
    const int32_t snap_fwd_pre = fwd_src;

    // 0: UP (FORWARD) — supports native 0ms UP_RETAP (raw_w_up == 2 on frame_idx == 0 when h_up is True)
    const int32_t raw_w_up = st.wk_cur[0];
    const bool w_up = (raw_w_up != 0);
    const bool h_up = ((st.hk_bits >> 0) & 1u) != 0u;
    const bool pulse_up = (raw_w_up == 2) && (frame_idx == 0) && h_up;

    if (pulse_up && ((ps < 13.0f) || (ps > 16.0f))) {
        ps = 0.0f;
        state_rem = 0.0f;
    }
    double event_ms = st.now_ms;
    if (cfg.js_parity) {
        event_ms = cfg.dual_auto ? st.now_ms : ((st.now_ms <= st.start_at) ? st.now_ms : (st.now_ms - tick_ms_f64));
        if (pulse_up && (fabs(event_ms - st.start_at) <= 100.0) && (ps == 0.0f)) {
            ps = 1.0f;
            state_rem = cfg.start_booster_time;
        }
    }

    const bool ev_up = (w_up != h_up) || pulse_up;
    if (ev_up) {
        st.hk_bits = w_up ? (st.hk_bits | 1u) : (st.hk_bits & ~1u);
        fwd_src = w_up ? 1 : 0;
        marker = set_bits_i32(marker, 1, 2, w_up);
        if (w_up) {
            fwd_oneshot = true;
            if (!grip_mode && (b50 > 0.0f)) {
                b50 = 0.0f;
                b44 = cfg.drift_boost_tick;
                ps = 2.0f;
                state_rem = 0.0f;
            }
        }
    }
    if ((w_up != h_up) && (!w_up) && ((ps < 13.0f) || (ps > 16.0f))) {
        ps = 0.0f;
        state_rem = 0.0f;
    }
    if (cfg.js_parity) {
        if (ev_up && (fabs(event_ms - st.start_at) <= 100.0) && (ps == 0.0f)) {
            ps = 1.0f;
            state_rem = cfg.start_booster_time;
        }
    }

    // 1: DOWN (REVERSE)
    const bool w_dn = (st.wk_cur[1] != 0);
    const bool h_dn = ((st.hk_bits >> 1) & 1u) != 0u;
    if (w_dn != h_dn) {
        st.hk_bits = w_dn ? (st.hk_bits | 2u) : (st.hk_bits & ~2u);
        rev_src = w_dn ? 1 : 0;
        marker = set_bits_i32(marker, 4, 8, w_dn);
    }

    // 2a: LEFT normal edge (runs BEFORE RIGHT unless raw_w_lt == 2 on frame_idx == 0)
    const int32_t raw_w_lt = st.wk_cur[2];
    const bool w_lt = (raw_w_lt != 0);
    const bool h_lt = ((st.hk_bits >> 2) & 1u) != 0u;
    const bool rep_lt = (raw_w_lt == 2) && (frame_idx == 0);
    const bool ev_lt = (w_lt != h_lt) && (!rep_lt);
    if (ev_lt) {
        st.hk_bits = w_lt ? (st.hk_bits | 4u) : (st.hk_bits & ~4u);
        int32_t new_rs_lt = w_lt ? 1 : (right_held ? -1 : 0);
        left_held = w_lt;
        raw_st = new_rs_lt;
        int32_t m_pos = set_bits_i32(set_bits_i32(marker, 16, 32, true), 64, 128, false);
        int32_t m_neg = set_bits_i32(set_bits_i32(marker, 64, 128, true), 16, 32, false);
        int32_t m_zero = set_bits_i32(set_bits_i32(marker, 16, 32, false), 64, 128, false);
        marker = (raw_st > 0) ? m_pos : ((raw_st < 0) ? m_neg : m_zero);

        bool ds_lt = w_lt && raw_drift && (raw_st != 0) && (!started_hold);
        if (ds_lt) {
            started_hold = true;
            der_drift = true;
        } else if (!w_lt) {
            der_drift = raw_drift;
        }
        if (!grip_mode) {
            if (ds_lt && (drift_decay <= 0.0f)) {
                act_drift = true;
                trig_phase = true;
                tail_latch = (local_fwd > 0.0f);
                if (!contact_wk) del_drift = true;
            }
            if (ds_lt) {
                drift_dir = (raw_st > 0) ? 1 : -1;
            }
            if (!w_lt) {
                if ((surf_code == 3) && act_drift && (road_trans <= 0.0f)) {
                    float sf = fdiv(body_spd, 120.0f);
                    road_trans = fmul(10.0f, fmul(sf, sf));
                }
                act_drift = false;
                del_drift = false;
            }
        }
    }

    // 3: RIGHT (raw_w_rt == 2 on frame_idx == 0 dispatches {action: 1, down: true} without release)
    const int32_t raw_w_rt = st.wk_cur[3];
    const bool w_rt = (raw_w_rt != 0);
    const bool h_rt = ((st.hk_bits >> 3) & 1u) != 0u;
    const bool rep_rt = (raw_w_rt == 2) && (frame_idx == 0);
    const bool ev_rt = (w_rt != h_rt) || rep_rt;
    if (ev_rt) {
        st.hk_bits = w_rt ? (st.hk_bits | 8u) : (st.hk_bits & ~8u);
        int32_t new_rs_rt = w_rt ? -1 : (left_held ? 1 : 0);
        right_held = w_rt;
        raw_st = new_rs_rt;
        int32_t m_pos = set_bits_i32(set_bits_i32(marker, 16, 32, true), 64, 128, false);
        int32_t m_neg = set_bits_i32(set_bits_i32(marker, 64, 128, true), 16, 32, false);
        int32_t m_zero = set_bits_i32(set_bits_i32(marker, 16, 32, false), 64, 128, false);
        marker = (raw_st > 0) ? m_pos : ((raw_st < 0) ? m_neg : m_zero);

        bool ds_rt = w_rt && raw_drift && (raw_st != 0) && (!started_hold);
        if (ds_rt) {
            started_hold = true;
            der_drift = true;
        } else if (!w_rt) {
            der_drift = raw_drift;
        }
        if (!grip_mode) {
            if (ds_rt && (drift_decay <= 0.0f)) {
                act_drift = true;
                trig_phase = true;
                tail_latch = (local_fwd > 0.0f);
                if (!contact_wk) del_drift = true;
            }
            if (ds_rt) {
                drift_dir = (raw_st > 0) ? 1 : -1;
            }
            if (!w_rt) {
                if ((surf_code == 3) && act_drift && (road_trans <= 0.0f)) {
                    float sf = fdiv(body_spd, 120.0f);
                    road_trans = fmul(10.0f, fmul(sf, sf));
                }
                act_drift = false;
                del_drift = false;
            }
        }
    }

    // 2b: Deferred LEFT repeat_down / force-down LAST (#313 contract)
    if (rep_lt) {
        st.hk_bits |= 4u;
        left_held = true;
        raw_st = 1;
        marker = set_bits_i32(set_bits_i32(marker, 16, 32, true), 64, 128, false);
        bool ds_lt2 = raw_drift && (!started_hold);
        if (ds_lt2) {
            started_hold = true;
            der_drift = true;
            if (!grip_mode) {
                if (drift_decay <= 0.0f) {
                    act_drift = true;
                    trig_phase = true;
                    tail_latch = (local_fwd > 0.0f);
                    if (!contact_wk) del_drift = true;
                }
                drift_dir = 1;
            }
        }
    }

    // 4: DRIFT
    const bool w_dr = (st.wk_cur[4] != 0);
    const bool h_dr = ((st.hk_bits >> 4) & 1u) != 0u;
    if (w_dr != h_dr) {
        st.hk_bits = w_dr ? (st.hk_bits | 16u) : (st.hk_bits & ~16u);
        raw_drift = w_dr;
        if (w_dr) {
            press_cnt = (press_cnt + 1) & 0xFFFF;
        } else {
            started_hold = false;
        }
        bool ds_dr = w_dr && raw_drift && (raw_st != 0) && (!started_hold);
        if (ds_dr) {
            started_hold = true;
            der_drift = true;
        } else if (!w_dr) {
            der_drift = raw_drift;
        }
        if (!grip_mode) {
            if (ds_dr && (drift_decay <= 0.0f)) {
                act_drift = true;
                trig_phase = true;
                tail_latch = (local_fwd > 0.0f);
                if (!contact_wk) del_drift = true;
            }
            if (ds_dr) {
                drift_dir = (raw_st > 0) ? 1 : -1;
            }
            if (!w_dr) {
                if ((surf_code == 3) && act_drift && (road_trans <= 0.0f)) {
                    float sf = fdiv(body_spd, 120.0f);
                    road_trans = fmul(10.0f, fmul(sf, sf));
                }
                act_drift = false;
                del_drift = false;
            }
        }
    }

    // 5: BOOST (USE_ITEM)
    const int32_t raw_w_bs = st.wk_cur[5];
    const bool w_bs = (raw_w_bs == 1) || (raw_w_bs == 2);
    const bool h_bs = ((st.hk_bits >> 5) & 1u) != 0u;
    const bool ev_bs = (w_bs != h_bs);
    if (ev_bs) {
        st.hk_bits = w_bs ? (st.hk_bits | 32u) : (st.hk_bits & ~32u);
    }
    const bool pulse_bs = (((raw_w_bs == 2) && h_bs) || (raw_w_bs == 3)) && (frame_idx == 0);
    const bool held_bs = cfg.zero_drop_v8 && (frame_idx == 0) && w_bs && h_bs;
    const bool cand_bs = (ev_bs && w_bs) || pulse_bs || held_bs;

    if ((!item_mode) && cand_bs) {
        const int32_t fwd_for_boost = cfg.js_parity ? fwd_src : snap_fwd_pre;
        const int64_t sl_base = static_cast<int64_t>(e) * cfg.slot_cap;
        const int32_t s0 = env.speed_slots[sl_base + 0];
        const bool d0 = (env.slot_dis[sl_base + 0] != 0);
        const bool is_team = team_booster && (s0 == TEAM_BOOSTER_SLOT);
        const bool slot_ready_bs =
            ((ps == 0.0f) || (ps == 18.0f)) &&
            (fwd_for_boost > 0) &&
            (!d0) &&
            ((s0 == BOOSTER_SLOT) || is_team);
        const bool dual_arm_bs =
            (cfg.dual_enabled && (!cfg.dual_auto))
                ? (((ps == 3.0f) || (ps == 4.0f)) && (dual_state == 8.0f))
                : false;
        const bool fire_bs = (ev_bs && w_bs) || pulse_bs || (held_bs && (slot_ready_bs || dual_arm_bs));
        const bool can_start = fire_bs && slot_ready_bs;

        if (can_start) {
            for (int32_t si = 0; si < cfg.slot_cap - 1; ++si) {
                env.speed_slots[sl_base + si] = env.speed_slots[sl_base + si + 1];
                env.slot_dis[sl_base + si] = env.slot_dis[sl_base + si + 1];
            }
            env.speed_slots[sl_base + cfg.slot_cap - 1] = -1;
            env.slot_dis[sl_base + cfg.slot_cap - 1] = 0;

            int32_t cnt_n = 0;
            for (int32_t si = 0; si < cfg.slot_cap; ++si) {
                int32_t sv = env.speed_slots[sl_base + si];
                if ((sv == BOOSTER_SLOT) || (sv == TEAM_BOOSTER_SLOT)) cnt_n += 1;
            }
            st.nitro = cnt_n;

            float dur = is_team ? cfg.team_booster_time : cfg.normal_booster_time;
            ps = is_team ? 4.0f : 3.0f;
            dual_spd_lock = false;
            state_rem = dur;

            if (!race_locked) {
                float res_boost_cnt = env.n_pack[18 * se + e];
                res_boost_cnt = static_cast<float>((static_cast<int64_t>(res_boost_cnt) + 1LL) & 0xFFFFFFFFLL);
                env.n_pack[18 * se + e] = res_boost_cnt;

                float chg_uses = fadd(env.n_pack[46 * se + e], 1.0f);
                float chg_acts = env.n_pack[47 * se + e];
                float chg_pend = env.n_pack[48 * se + e];
                if (chg_en && (!chg_act)) {
                    chg_pend = fadd(chg_pend, 1.0f);
                }
                if (cfg.charger_use_count_u32 > 0u) {
                    int64_t cuc_i64 = static_cast<int64_t>(cfg.charger_use_count_u32);
                    int64_t safe_cuc = (cuc_i64 > 1LL) ? cuc_i64 : 1LL;
                    float q_uses = static_cast<float>(static_cast<int64_t>(chg_uses) / safe_cuc);
                    // Must read pre-frame now_i (before L1911 updates now_i to now_u32!)
                    int64_t cur_upd_u32 = st.now_i & 0xFFFFFFFFLL;
                    bool act_chg =
                        chg_en && (!chg_act) &&
                        (chg_uses != 0.0f) &&
                        (q_uses > chg_acts) &&
                        !(st.charger_exp > static_cast<double>(cur_upd_u32)) &&
                        (static_cast<int64_t>(chg_pend) == cuc_i64);
                    if (act_chg) {
                        chg_act = true;
                        chg_acts = fadd(chg_acts, 1.0f);
                        chg_pend = 0.0f;
                        float chg_scale = env.n_pack[89 * se + e];
                        int64_t dur_chg = static_cast<int64_t>(fmaxf(1.0f, fmul(cfg.charger_use_time, chg_scale)));
                        st.charger_exp = static_cast<double>((cur_upd_u32 + dur_chg) & 0xFFFFFFFFLL);
                        env.n_pack[49 * se + e] = static_cast<float>(st.charger_exp);
                    }
                }
                env.n_pack[46 * se + e] = chg_uses;
                env.n_pack[47 * se + e] = chg_acts;
                env.n_pack[48 * se + e] = chg_pend;
            }
        }

        // arm_dual_booster
        if (cfg.dual_enabled && fire_bs && ((ps == 3.0f) || (ps == 4.0f))) {
            if (dual_spd_lock) {
                dual_state = 4.0f;
                dual_mode = 0.0f;
                dual_rem = 0.0f;
            } else {
                float dur_d = (ps == 4.0f) ? cfg.team_booster_time : cfg.normal_booster_time;
                float el_d = fsub(dur_d, state_rem);
                float tk_d = fdiv(dur_d, 100.0f);
                float mn_d = static_cast<float>(static_cast<int32_t>(fmul(tk_d, cfg.dual_tick_min)));
                float mx_d = static_cast<float>(static_cast<int32_t>(fmul(tk_d, cfg.dual_tick_max)));
                float cls_d;
                if (el_d > fadd(mx_d, 50.0f)) {
                    cls_d = 3.0f;
                } else if (el_d < mn_d) {
                    cls_d = 2.0f;
                } else if (cfg.dual_trans_low > speed_kmh) {
                    cls_d = 4.0f;
                } else {
                    cls_d = (dual_state == 6.0f) ? 6.0f : (cfg.dual_auto ? 7.0f : 8.0f);
                }
                if (cls_d < 6.0f) {
                    dual_state = cls_d;
                    dual_rem = 0.0f;
                    if (dual_mode == 1.0f) dual_mode = 0.0f;
                } else {
                    dual_mode = 1.0f;
                    dual_rem = fmaxf(0.0f, fsub(mx_d, el_d));
                    dual_state = 6.0f;
                }
            }
        }
    }

    // 6: EXCEED (GAUGE_STATE)
    const int32_t raw_w_ex = st.wk_cur[6];
    const bool w_ex = (raw_w_ex == 1) || (raw_w_ex == 2);
    const bool h_ex = ((st.hk_bits >> 6) & 1u) != 0u;
    const bool ev_ex = (w_ex != h_ex);
    if (ev_ex) {
        st.hk_bits = w_ex ? (st.hk_bits | 64u) : (st.hk_bits & ~64u);
    }
    const bool allow_ex = cfg.js_parity ? (!race_locked) : true;
    const bool pulse_ex = (((raw_w_ex == 2) && h_ex) || (raw_w_ex == 3)) && (frame_idx == 0);
    const bool retap_ex = cfg.zero_drop_v8 && (frame_idx == 0) && w_ex && h_ex && (!inst_act);
    if (((ev_ex && w_ex) || pulse_ex || retap_ex) && allow_ex && (cfg.inst_gauge_len > 0.0f) && (inst_gauge >= cfg.inst_min_usable)) {
        inst_act = true;
    }

    // Save updated PageInput state into registers
    uint32_t acb = 0u;
    if (left_held) acb |= 1u;
    if (right_held) acb |= 2u;
    if (raw_drift) acb |= 4u;
    if (der_drift) acb |= 8u;
    if (started_hold) acb |= 16u;
    st.acc_bits = acb;
    st.fwd_src = fwd_src;
    st.rev_src = rev_src;
    st.raw_st = raw_st;
    st.marker = marker;
    st.press_cnt = press_cnt;
    st.drift_dir = drift_dir;

    st.fwd_in_f = static_cast<float>(fwd_src);
    st.rev_in_f = static_cast<float>(rev_src);
    st.raw_steer_f = static_cast<float>(raw_st);

    // Frame header + frame_pre
    st.now_i = now_u32;
    st.n19_now_f = static_cast<float>(now_u32);
    env.n_pack[20 * se + e] = static_cast<float>(rev_src);

    st.saved_accel_f = st.n40_live_accel;
    st.saved_drag_f = st.n41_live_drag;
    if (st.grounded_b && (surf_code == 6)) {
        st.n40_live_accel = 6000.0f;
        st.n41_live_drag = 0.5f;
    }

    // Clear frame motion flags
    set_fbit(st.f_bits, 25, false);
    st.n59_strength = 0.0f;
    set_fbit(st.f_bits, 22, false);
    st.n58_shock = 0.0f;

    // update_event_gravity
    if (st.n44_g_div != 1.0f) {
        float g_anc = env.n_pack[45 * se + e];
        if (g_anc == 0.0f) {
            env.n_pack[45 * se + e] = static_cast<float>(now_u32);
        } else {
            uint32_t g_anc_u32 = u32_from_f32(g_anc);
            bool within_1s = (static_cast<uint32_t>(static_cast<uint32_t>(now_u32) - g_anc_u32) <= 1000u);
            if ((!within_1s) && st.grounded_b) {
                env.n_pack[45 * se + e] = 0.0f;
                st.n44_g_div = 1.0f;
            }
        }
    }

    // settle_instant_wall_charge
    if ((cfg.inst_cooldown_u32 != 0u) && (cfg.inst_gauge_len > 0.0f)) {
        uint32_t iw_anc = u32_from_f32(st.n9_inst_a);
        float iw_cd = st.n10_inst_cd_a;
        float iw_pre = env.n_pack[8 * se + e];
        if (iw_anc == 0u) {
            iw_pre = speed_kmh;
        } else if ((iw_cd == 0.0f) && !(static_cast<uint32_t>(now_u32) < static_cast<uint32_t>(iw_anc + 500u))) {
            float loss = fsub(iw_pre, speed_kmh);
            st.n9_inst_a = 0.0f;
            if (!(loss < cfg.inst_min_vel_loss)) {
                st.n10_inst_cd_a = static_cast<float>(now_u32);
                float rate_w = (cfg.js_parity && chg_en && chg_act)
                    ? fadd(cfg.charge_wall, cfg.charge_wall_added)
                    : cfg.charge_wall;
                float chg_amt = fmul(rate_w, cfg.inst_gauge_len);
                inst_gauge = fminf(cfg.inst_gauge_len, fadd(inst_gauge, chg_amt));
            }
        }
        env.n_pack[8 * se + e] = iw_pre;
    }

    // advance_obstacle_suppression
    float obs_rem = env.n_pack[74 * se + e];
    if (obs_rem > 0.0f) {
        float obs_new = fmaxf(0.0f, fsub(obs_rem, tick_ms_f32));
        env.n_pack[74 * se + e] = obs_new;
        if (obs_new == 0.0f) {
            if (!race_locked) set_fbit(st.f_bits, 29, false);
            env.n_pack[75 * se + e] = 0.0f;
            set_fbit(st.f_bits, 28, false);
            set_fbit(st.f_bits, 31, true);
        }
    }

    env.n_pack[49 * se + e] = static_cast<float>(st.charger_exp);

    st.n7_inst_gauge = inst_gauge;
    st.n29_road_trans = road_trans;
    st.n33_b44 = b44;
    st.n34_b50 = b50;
    st.n35_ps = ps;
    st.n36_state_rem = state_rem;
    st.n37_dual_mode = dual_mode;
    st.n38_dual_state = dual_state;
    st.n84_dual_rem = dual_rem;

    set_fbit(st.f_bits, 0, act_drift);
    set_fbit(st.f_bits, 1, trig_phase);
    set_fbit(st.f_bits, 3, del_drift);
    set_fbit(st.f_bits, 6, inst_act);
    set_fbit(st.f_bits, 9, tail_latch);
    set_fbit(st.f_bits, 10, fwd_oneshot);
    set_fbit(st.f_bits, 17, chg_act);
    set_fbit(st.f_bits, 33, dual_spd_lock);
}

template <bool FAST_SPEED_MODE>
__device__ __forceinline__ void frame_begin_ordered_inline(
    int32_t e,
    int32_t frame_idx,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st, const int32_t* events, int32_t count, int32_t event_cap
) {
    const bool grip_mode = FAST_SPEED_MODE ? false : (cfg.grip_mode != 0);
    const bool item_mode = FAST_SPEED_MODE ? false : (cfg.item_mode != 0);
    const bool team_booster = FAST_SPEED_MODE ? false : (cfg.team_booster != 0);
    const int64_t se = static_cast<int64_t>(cfg.stride_env);
    const double tick_ms_f64 = static_cast<double>(cfg.tick_ms);
    const float tick_ms_f32 = static_cast<float>(cfg.tick_ms);
    st.now_ms += tick_ms_f64;

    bool left_held = ((st.acc_bits >> 0) & 1u) != 0u;
    bool right_held = ((st.acc_bits >> 1) & 1u) != 0u;
    bool raw_drift = ((st.acc_bits >> 2) & 1u) != 0u;
    bool der_drift = ((st.acc_bits >> 3) & 1u) != 0u;
    bool started_hold = ((st.acc_bits >> 4) & 1u) != 0u;

    int32_t fwd_src = st.fwd_src;
    int32_t rev_src = st.rev_src;
    int32_t raw_st = st.raw_st;
    int32_t marker = st.marker;
    int32_t press_cnt = st.press_cnt;
    int32_t drift_dir = st.drift_dir;

    float ps = st.n35_ps;
    float state_rem = st.n36_state_rem;
    float b44 = st.n33_b44;
    float b50 = st.n34_b50;
    const float drift_decay = st.n30_drift_decay;
    const float local_fwd = st.n52_speed_fwd;
    const float body_spd = st.n55_speed_body;
    float road_trans = st.n29_road_trans;
    float inst_gauge = st.n7_inst_gauge;
    float dual_mode = st.n37_dual_mode;
    float dual_state = st.n38_dual_state;
    float dual_rem = st.n84_dual_rem;
    const float speed_kmh = st.n57_cached_kmh;

    bool act_drift = get_fbit(st.f_bits, 0);
    bool trig_phase = get_fbit(st.f_bits, 1);
    bool del_drift = get_fbit(st.f_bits, 3);
    bool inst_act = get_fbit(st.f_bits, 6);
    bool tail_latch = get_fbit(st.f_bits, 9);
    bool fwd_oneshot = get_fbit(st.f_bits, 10);
    const bool race_locked = get_fbit(st.f_bits, 12);
    const bool chg_en = get_fbit(st.f_bits, 16);
    bool chg_act = get_fbit(st.f_bits, 17);
    const bool contact_wk = get_fbit(st.f_bits, 20);
    bool dual_spd_lock = get_fbit(st.f_bits, 33);
    const int32_t surf_code = st.surface_code;

    const int64_t now_u32 = static_cast<int64_t>(st.now_ms) & 0xFFFFFFFFLL;
    const int32_t snap_fwd_pre = fwd_src;

    double event_ms = cfg.dual_auto ? st.now_ms : ((st.now_ms <= st.start_at) ? st.now_ms : (st.now_ms - tick_ms_f64));
    const bool resync = env.ordered_valid[e] != 0 && env.ordered_rescues[e] != env.rescues[e];
    uint32_t driver_bits = st.hk_bits;
    if (resync) {
        driver_bits = 0;
        for (int k = 0; k < 7; ++k) if (env.ordered_held[e * 7LL + k]) driver_bits |= 1u << k;
    }
    const bool was_up = (driver_bits & 1u) != 0;
    bool released_up = false, retapped_up = false;
    for (int32_t ei = 0; ei < count; ++ei) {
        const int64_t off = (static_cast<int64_t>(e) * event_cap + ei) * 2;
        const int32_t action = events[off], down = events[off + 1];
        const int col = action == 2 ? 0 : action == 3 ? 1 : action == 0 ? 2 : action == 1 ? 3 : action == 4 ? 4 : action == 5 ? 5 : action == 8 ? 6 : -1;
        if (col >= 0) { const uint32_t bit = 1u << col; driver_bits = down ? driver_bits | bit : driver_bits & ~bit; }
        if (action == 2) { if (!down && was_up) released_up = true; if (down && released_up) retapped_up = true; }
    }
    for (int k = 0; k < 7; ++k) env.ordered_held[e * 7LL + k] = (driver_bits >> k) & 1u;
    env.ordered_rescues[e] = env.rescues[e];
    env.ordered_valid[e] = 1;
    const int32_t dispatch_count = resync ? 7 : count;
    for (int32_t ei = 0; ei < dispatch_count; ++ei) {
        const int64_t off = (static_cast<int64_t>(e) * event_cap + ei) * 2;
        const int32_t action = resync ? (ei == 0 ? 2 : ei == 1 ? 3 : ei == 2 ? 0 : ei == 3 ? 1 : ei == 4 ? 4 : ei == 5 ? 5 : 8) : events[off];
        const bool down = resync ? ((driver_bits >> ei) & 1u) != 0 : events[off + 1] != 0;
        if (resync && down == (((st.hk_bits >> ei) & 1u) != 0)) continue;
        if (action == 2) env.ordered_acc_meta[e * 2LL] = down ? 1 : 0;
        if (action == 4) env.ordered_acc_meta[e * 2LL + 1] = down ? 0 : 1;
        const int32_t col = action == 2 ? 0 : action == 3 ? 1 : action == 0 ? 2 : action == 1 ? 3 : action == 4 ? 4 : action == 5 ? 5 : 6;
        if (action == 0 || action == 1 || action == 2 || action == 3 || action == 4 || action == 5 || action == 8) {
            const uint32_t bit = 1u << col;
            st.hk_bits = down ? (st.hk_bits | bit) : (st.hk_bits & ~bit);
        }
        if (action == 2) {
            fwd_src = down ? 1 : 0;
            marker = set_bits_i32(marker, 1, 2, down);
            if (down) {
                fwd_oneshot = true;
                if ((!grip_mode) && b50 > 0.0f) {
                    b50 = 0.0f; b44 = cfg.drift_boost_tick; ps = 2.0f; state_rem = 0.0f;
                }
            } else if ((ps < 13.0f) || (ps > 16.0f)) { ps = 0.0f; state_rem = 0.0f; }
            if (cfg.js_parity && fabs(event_ms - st.start_at) <= 100.0 && ps == 0.0f) {
                ps = 1.0f; state_rem = cfg.start_booster_time;
            }
        } else if (action == 3) {
            rev_src = down ? 1 : 0; marker = set_bits_i32(marker, 4, 8, down);
        }
        if ((action == 0) || (action == 1) || (action == 4)) {
            if (action == 0) { left_held = down; raw_st = down ? 1 : (right_held ? -1 : 0); }
            if (action == 1) { right_held = down; raw_st = down ? -1 : (left_held ? 1 : 0); }
            if (action != 4) {
                marker = set_bits_i32(set_bits_i32(marker, 16, 32, raw_st > 0), 64, 128, raw_st < 0);
            } else {
                raw_drift = down;
                if (down) press_cnt = (press_cnt + 1) & 0xFFFF; else started_hold = false;
            }
            const bool ds = down && raw_drift && raw_st != 0 && (!started_hold);
            if (ds) { started_hold = true; der_drift = true; }
            else if (!down) der_drift = raw_drift;
            if (!grip_mode) {
                if (ds) {
                    if (drift_decay <= 0.0f) {
                        act_drift = true; trig_phase = true; tail_latch = local_fwd > 0.0f;
                        if (!contact_wk) del_drift = true;
                    }
                    drift_dir = raw_st > 0 ? 1 : -1;
                }
                if (!down) {
                    if ((surf_code == 3) && act_drift && road_trans <= 0.0f) {
                        const float sf = fdiv(body_spd, 120.0f); road_trans = fmul(10.0f, fmul(sf, sf));
                    }
                    act_drift = false; del_drift = false;
                }
            }
        }
        const bool ev_bs = (action == 5);
        const bool w_bs = down, pulse_bs = false, held_bs = false;
        const bool cand_bs = ev_bs && w_bs;
        if ((!item_mode) && cand_bs) {
            const int32_t fwd_for_boost = cfg.js_parity ? fwd_src : snap_fwd_pre;
            const int64_t sl_base = static_cast<int64_t>(e) * cfg.slot_cap;
            const int32_t s0 = env.speed_slots[sl_base + 0];
            const bool d0 = (env.slot_dis[sl_base + 0] != 0);
            const bool is_team = team_booster && (s0 == TEAM_BOOSTER_SLOT);
            const bool slot_ready_bs =
                ((ps == 0.0f) || (ps == 18.0f)) &&
                (fwd_for_boost > 0) &&
                (!d0) &&
                ((s0 == BOOSTER_SLOT) || is_team);
            const bool dual_arm_bs =
                (cfg.dual_enabled && (!cfg.dual_auto))
                    ? (((ps == 3.0f) || (ps == 4.0f)) && (dual_state == 8.0f))
                    : false;
            const bool fire_bs = (ev_bs && w_bs) || pulse_bs || (held_bs && (slot_ready_bs || dual_arm_bs));
            const bool can_start = fire_bs && slot_ready_bs;

            if (can_start) {
                for (int32_t si = 0; si < cfg.slot_cap - 1; ++si) {
                    env.speed_slots[sl_base + si] = env.speed_slots[sl_base + si + 1];
                    env.slot_dis[sl_base + si] = env.slot_dis[sl_base + si + 1];
                }
                env.speed_slots[sl_base + cfg.slot_cap - 1] = -1;
                env.slot_dis[sl_base + cfg.slot_cap - 1] = 0;

                int32_t cnt_n = 0;
                for (int32_t si = 0; si < cfg.slot_cap; ++si) {
                    int32_t sv = env.speed_slots[sl_base + si];
                    if ((sv == BOOSTER_SLOT) || (sv == TEAM_BOOSTER_SLOT)) cnt_n += 1;
                }
                st.nitro = cnt_n;

                float dur = is_team ? cfg.team_booster_time : cfg.normal_booster_time;
                env.ordered_tacho_ms[e] = static_cast<double>(dur);
                ps = is_team ? 4.0f : 3.0f;
                dual_spd_lock = false;
                state_rem = dur;

                if (!race_locked) {
                    float res_boost_cnt = env.n_pack[18 * se + e];
                    res_boost_cnt = static_cast<float>((static_cast<int64_t>(res_boost_cnt) + 1LL) & 0xFFFFFFFFLL);
                    env.n_pack[18 * se + e] = res_boost_cnt;

                    float chg_uses = fadd(env.n_pack[46 * se + e], 1.0f);
                    float chg_acts = env.n_pack[47 * se + e];
                    float chg_pend = env.n_pack[48 * se + e];
                    if (chg_en && (!chg_act)) {
                        chg_pend = fadd(chg_pend, 1.0f);
                    }
                    if (cfg.charger_use_count_u32 > 0u) {
                        int64_t cuc_i64 = static_cast<int64_t>(cfg.charger_use_count_u32);
                        int64_t safe_cuc = (cuc_i64 > 1LL) ? cuc_i64 : 1LL;
                        float q_uses = static_cast<float>(static_cast<int64_t>(chg_uses) / safe_cuc);
                        // Must read pre-frame now_i (before L1911 updates now_i to now_u32!)
                        int64_t cur_upd_u32 = st.now_i & 0xFFFFFFFFLL;
                        bool act_chg =
                            chg_en && (!chg_act) &&
                            (chg_uses != 0.0f) &&
                            (q_uses > chg_acts) &&
                            !(st.charger_exp > static_cast<double>(cur_upd_u32)) &&
                            (static_cast<int64_t>(chg_pend) == cuc_i64);
                        if (act_chg) {
                            chg_act = true;
                            chg_acts = fadd(chg_acts, 1.0f);
                            chg_pend = 0.0f;
                            float chg_scale = env.n_pack[89 * se + e];
                            int64_t dur_chg = static_cast<int64_t>(fmaxf(1.0f, fmul(cfg.charger_use_time, chg_scale)));
                            st.charger_exp = static_cast<double>((cur_upd_u32 + dur_chg) & 0xFFFFFFFFLL);
                            env.n_pack[49 * se + e] = static_cast<float>(st.charger_exp);
                        }
                    }
                    env.n_pack[46 * se + e] = chg_uses;
                    env.n_pack[47 * se + e] = chg_acts;
                    env.n_pack[48 * se + e] = chg_pend;
                }
            }

            // arm_dual_booster
            if (cfg.dual_enabled && fire_bs && ((ps == 3.0f) || (ps == 4.0f))) {
                if (dual_spd_lock) {
                    dual_state = 4.0f;
                    dual_mode = 0.0f;
                    dual_rem = 0.0f;
                } else {
                    float dur_d = (ps == 4.0f) ? cfg.team_booster_time : cfg.normal_booster_time;
                    float el_d = fsub(dur_d, state_rem);
                    float tk_d = fdiv(dur_d, 100.0f);
                    float mn_d = static_cast<float>(static_cast<int32_t>(fmul(tk_d, cfg.dual_tick_min)));
                    float mx_d = static_cast<float>(static_cast<int32_t>(fmul(tk_d, cfg.dual_tick_max)));
                    float cls_d;
                    if (el_d > fadd(mx_d, 50.0f)) {
                        cls_d = 3.0f;
                    } else if (el_d < mn_d) {
                        cls_d = 2.0f;
                    } else if (cfg.dual_trans_low > speed_kmh) {
                        cls_d = 4.0f;
                    } else {
                        cls_d = (dual_state == 6.0f) ? 6.0f : (cfg.dual_auto ? 7.0f : 8.0f);
                    }
                    if (cls_d < 6.0f) {
                        dual_state = cls_d;
                        dual_rem = 0.0f;
                        if (dual_mode == 1.0f) dual_mode = 0.0f;
                    } else {
                        dual_mode = 1.0f;
                        dual_rem = fmaxf(0.0f, fsub(mx_d, el_d));
                        dual_state = 6.0f;
                    }
                }
            }
        }
        if (action == 8 && down && !race_locked && cfg.inst_gauge_len > 0.0f && inst_gauge >= cfg.inst_min_usable) inst_act = true;
    }
    for (int k = 0; k < 7; ++k) st.wk_cur[k] = static_cast<uint8_t>((st.hk_bits >> k) & 1u);
    if (retapped_up && (st.hk_bits & 1u)) st.wk_cur[0] = 2u;

    // Save updated PageInput state into registers
    uint32_t acb = 0u;
    if (left_held) acb |= 1u;
    if (right_held) acb |= 2u;
    if (raw_drift) acb |= 4u;
    if (der_drift) acb |= 8u;
    if (started_hold) acb |= 16u;
    st.acc_bits = acb;
    st.fwd_src = fwd_src;
    st.rev_src = rev_src;
    st.raw_st = raw_st;
    st.marker = marker;
    st.press_cnt = press_cnt;
    st.drift_dir = drift_dir;

    st.fwd_in_f = static_cast<float>(fwd_src);
    st.rev_in_f = static_cast<float>(rev_src);
    st.raw_steer_f = static_cast<float>(raw_st);

    // Frame header + frame_pre
    st.now_i = now_u32;
    st.n19_now_f = static_cast<float>(now_u32);
    env.n_pack[20 * se + e] = static_cast<float>(rev_src);

    st.saved_accel_f = st.n40_live_accel;
    st.saved_drag_f = st.n41_live_drag;
    if (st.grounded_b && (surf_code == 6)) {
        st.n40_live_accel = 6000.0f;
        st.n41_live_drag = 0.5f;
    }

    // Clear frame motion flags
    set_fbit(st.f_bits, 25, false);
    st.n59_strength = 0.0f;
    set_fbit(st.f_bits, 22, false);
    st.n58_shock = 0.0f;

    // update_event_gravity
    if (st.n44_g_div != 1.0f) {
        float g_anc = env.n_pack[45 * se + e];
        if (g_anc == 0.0f) {
            env.n_pack[45 * se + e] = static_cast<float>(now_u32);
        } else {
            uint32_t g_anc_u32 = u32_from_f32(g_anc);
            bool within_1s = (static_cast<uint32_t>(static_cast<uint32_t>(now_u32) - g_anc_u32) <= 1000u);
            if ((!within_1s) && st.grounded_b) {
                env.n_pack[45 * se + e] = 0.0f;
                st.n44_g_div = 1.0f;
            }
        }
    }

    // settle_instant_wall_charge
    if ((cfg.inst_cooldown_u32 != 0u) && (cfg.inst_gauge_len > 0.0f)) {
        uint32_t iw_anc = u32_from_f32(st.n9_inst_a);
        float iw_cd = st.n10_inst_cd_a;
        float iw_pre = env.n_pack[8 * se + e];
        if (iw_anc == 0u) {
            iw_pre = speed_kmh;
        } else if ((iw_cd == 0.0f) && !(static_cast<uint32_t>(now_u32) < static_cast<uint32_t>(iw_anc + 500u))) {
            float loss = fsub(iw_pre, speed_kmh);
            st.n9_inst_a = 0.0f;
            if (!(loss < cfg.inst_min_vel_loss)) {
                st.n10_inst_cd_a = static_cast<float>(now_u32);
                float rate_w = (cfg.js_parity && chg_en && chg_act)
                    ? fadd(cfg.charge_wall, cfg.charge_wall_added)
                    : cfg.charge_wall;
                float chg_amt = fmul(rate_w, cfg.inst_gauge_len);
                inst_gauge = fminf(cfg.inst_gauge_len, fadd(inst_gauge, chg_amt));
            }
        }
        env.n_pack[8 * se + e] = iw_pre;
    }

    // advance_obstacle_suppression
    float obs_rem = env.n_pack[74 * se + e];
    if (obs_rem > 0.0f) {
        float obs_new = fmaxf(0.0f, fsub(obs_rem, tick_ms_f32));
        env.n_pack[74 * se + e] = obs_new;
        if (obs_new == 0.0f) {
            if (!race_locked) set_fbit(st.f_bits, 29, false);
            env.n_pack[75 * se + e] = 0.0f;
            set_fbit(st.f_bits, 28, false);
            set_fbit(st.f_bits, 31, true);
        }
    }

    env.n_pack[49 * se + e] = static_cast<float>(st.charger_exp);

    st.n7_inst_gauge = inst_gauge;
    st.n29_road_trans = road_trans;
    st.n33_b44 = b44;
    st.n34_b50 = b50;
    st.n35_ps = ps;
    st.n36_state_rem = state_rem;
    st.n37_dual_mode = dual_mode;
    st.n38_dual_state = dual_state;
    st.n84_dual_rem = dual_rem;

    set_fbit(st.f_bits, 0, act_drift);
    set_fbit(st.f_bits, 1, trig_phase);
    set_fbit(st.f_bits, 3, del_drift);
    set_fbit(st.f_bits, 6, inst_act);
    set_fbit(st.f_bits, 9, tail_latch);
    set_fbit(st.f_bits, 10, fwd_oneshot);
    set_fbit(st.f_bits, 17, chg_act);
    set_fbit(st.f_bits, 33, dual_spd_lock);
}

// ============================================================================
// Stage D: frame_end_post_kernel
// ============================================================================
template <bool FAST_SPEED_MODE>
__device__ __forceinline__ void frame_end_post_inline(
    int32_t e,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st
) {
    const bool item_mode = FAST_SPEED_MODE ? false : (cfg.item_mode != 0);
    const bool team_booster = FAST_SPEED_MODE ? false : (cfg.team_booster != 0);
    const bool grip_mode = FAST_SPEED_MODE ? false : (cfg.grip_mode != 0);
    const int64_t se = static_cast<int64_t>(cfg.stride_env);
    const int64_t now_u32 = static_cast<int64_t>(st.now_ms) & 0xFFFFFFFFLL;

    // Restore saved liveForwardAccel / liveDragFactor
    st.n40_live_accel = st.saved_accel_f;
    st.n41_live_drag = st.saved_drag_f;

    // expire_charger
    const bool chg_en = get_fbit(st.f_bits, 16);
    const bool chg_act = get_fbit(st.f_bits, 17);
    if ((st.charger_exp != 0.0) && chg_act && chg_en && !(st.now_ms <= st.charger_exp)) {
        set_fbit(st.f_bits, 17, false);
        env.n_pack[49 * se + e] = 0.0f;
        env.n_pack[48 * se + e] = 0.0f;
        st.charger_exp = 0.0;
    }

    // cache_display_speed
    float sq = fadd(fadd(fmul(st.vx, st.vx), fmul(st.vz, st.vz)), fmul(st.vy, st.vy));
    float spd = fmul(fsqrt(sq), 3.5999999046325684f);
    st.n57_cached_kmh = spd;

    // update_dual_booster (capturing animationInput)
    float ps = st.n35_ps;
    const float state_rem = st.n36_state_rem;
    float dual_mode = st.n37_dual_mode;
    float dual_state = st.n38_dual_state;
    float dual_rem = st.n84_dual_rem;
    bool dual_team = get_fbit(st.f_bits, 11);
    bool dual_lock = get_fbit(st.f_bits, 33);

    const float ai_ps = ps;
    const float ai_spd = spd;
    const float ai_dual_mode = dual_mode;

    bool ready = false;
    float rem_raw = 0.0f;
    if ((!cfg.dual_enabled) || item_mode) {
        dual_rem = 0.0f;
    } else {
        const bool lck = dual_lock && ((ps == 3.0f) || (ps == 4.0f));
        const bool live = (!lck) && ((ps == 3.0f) || (ps == 4.0f));
        const bool dead = (!lck) && (!live) && (ps != 10.0f);
        if (lck) {
            dual_state = 4.0f;
            dual_mode = 0.0f;
            dual_rem = 0.0f;
        } else if (dead) {
            dual_state = (ps == 0.0f) ? 0.0f : 1.0f;
            if (dual_mode == 1.0f) dual_mode = 0.0f;
            dual_rem = 0.0f;
        }
        if (live) {
            float dur = (ps == 4.0f) ? cfg.team_booster_time : cfg.normal_booster_time;
            float elapsed = fsub(dur, state_rem);
            float tick = fdiv(dur, 100.0f);
            float mn = static_cast<float>(static_cast<int32_t>(fmul(tick, cfg.dual_tick_min)));
            float mx = static_cast<float>(static_cast<int32_t>(fmul(tick, cfg.dual_tick_max)));
            float cls;
            if (elapsed > fadd(mx, 50.0f)) {
                cls = 3.0f;
            } else if (elapsed < mn) {
                cls = 2.0f;
            } else if (cfg.dual_trans_low > spd) {
                cls = 4.0f;
            } else {
                cls = (dual_state == 6.0f) ? 6.0f : (cfg.dual_auto ? 7.0f : 8.0f);
            }
            dual_state = cls;
            if (cls < 6.0f) {
                dual_rem = 0.0f;
                if (dual_mode == 1.0f) dual_mode = 0.0f;
            } else {
                dual_mode = 1.0f;
                rem_raw = fsub(mx, elapsed);
                dual_rem = fmaxf(0.0f, rem_raw);
                ready = true;
            }
        }
    }

    const bool m10 = (ps == 10.0f);
    if (m10) {
        dual_rem = 0.0f;
        if (cfg.dual_trans_low > spd) {
            ps = dual_team ? 4.0f : 3.0f;
            dual_state = 4.0f;
            dual_mode = 0.0f;
            dual_lock = true;
        } else {
            dual_mode = 3.0f;
        }
    } else if (ready) {
        if (cfg.dual_auto_arm) dual_state = 6.0f;
        if ((dual_state == 6.0f) && (rem_raw <= 0.0f)) {
            dual_team = (ps == 4.0f);
            ps = 10.0f;
            dual_state = 5.0f;
            dual_mode = 3.0f;
            dual_rem = 0.0f;
        }
    }

    st.n35_ps = ps;
    st.n37_dual_mode = dual_mode;
    st.n38_dual_state = dual_state;
    st.n84_dual_rem = dual_rem;
    set_fbit(st.f_bits, 11, dual_team);
    set_fbit(st.f_bits, 33, dual_lock);

    // update_team_gauge
    const int64_t sl_base = static_cast<int64_t>(e) * cfg.slot_cap;
    if (!FAST_SPEED_MODE && team_booster && (!item_mode)) {
        if (cfg.team_direct || grip_mode) {
            for (int32_t si = 0; si < cfg.slot_cap; ++si) {
                if (env.speed_slots[sl_base + si] == BOOSTER_SLOT) {
                    env.speed_slots[sl_base + si] = TEAM_BOOSTER_SLOT;
                }
            }
        }
        if (!(cfg.team_direct && (!grip_mode))) {
            float tg_val = env.n_pack[4 * se + e];
            double tg_tick = static_cast<double>(env.n_pack[5 * se + e]);
            float tg_chg = st.n6_tg_chg;
            int32_t q_len = env.team_q_len[e];
            const int64_t q_base = static_cast<int64_t>(e) * 32;

            if (!grip_mode) {
                if ((tg_chg > 0.0f) && (q_len < 32)) {
                    env.team_q[q_base + q_len] = fminf(1.0f, fadd(fdiv(tg_chg, 8000.0f), tg_val));
                    q_len += 1;
                }
                if (tg_chg > 0.0f) tg_chg = 0.0f;
            }
            if (q_len > 0) {
                if (tg_tick < 0.0) {
                    tg_tick = st.now_ms;
                } else {
                    float inc = fmul(fdiv(static_cast<float>(st.now_ms - tg_tick), 1000.0f), 0.10000000149011612f);
                    float tgt0 = env.team_q[q_base + 0];
                    float nxt_v = fadd(tg_val, inc);
                    if (tgt0 >= nxt_v) {
                        tg_val = nxt_v;
                    } else {
                        tg_val = tgt0;
                        tg_tick = -1.0;
                        for (int qi = 0; qi < 31; ++qi) {
                            env.team_q[q_base + qi] = env.team_q[q_base + qi + 1];
                        }
                        q_len -= 1;
                        if (tgt0 >= 1.0f) {
                            set_fbit(st.f_bits, 5, true);
                            env.n_pack[83 * se + e] = static_cast<float>(now_u32);
                            tg_val = 0.0f;
                            bool conv_f = false;
                            for (int32_t si = 0; si < cfg.slot_cap; ++si) {
                                if (env.speed_slots[sl_base + si] == BOOSTER_SLOT) {
                                    env.speed_slots[sl_base + si] = TEAM_BOOSTER_SLOT;
                                    env.slot_dis[sl_base + si] = 1;
                                    conv_f = true;
                                }
                            }
                            if (conv_f) {
                                env.team_win_end[e] = st.now_ms + 1000.0;
                                env.n_pack[51 * se + e] = static_cast<float>(st.now_ms + 1000.0);
                            }
                        }
                    }
                }
            }
            env.n_pack[4 * se + e] = tg_val;
            env.n_pack[5 * se + e] = static_cast<float>(tg_tick);
            st.n6_tg_chg = tg_chg;
            env.team_q_len[e] = q_len;
        }
    }

    // update_team_slot_window
    double tw_end = env.team_win_end[e];
    if ((tw_end != 0.0) && !(st.now_ms < tw_end)) {
        env.team_win_end[e] = 0.0;
        env.n_pack[51 * se + e] = 0.0f;
        for (int32_t si = 0; si < cfg.slot_cap; ++si) {
            env.slot_dis[sl_base + si] = 0;
        }
    }

    // settle_wall_gauge
    if (cfg.wall_coll_cooldown_u32 != 0u) {
        uint32_t wc_anc = u32_from_f32(st.n15_wall_a);
        float wc_pre = env.n_pack[14 * se + e];
        if (wc_anc == 0u) {
            wc_pre = spd;
        } else if ((st.n13_refill_a == 0.0f) && !(static_cast<uint32_t>(now_u32) < static_cast<uint32_t>(wc_anc + 500u))) {
            float loss_w = fsub(wc_pre, spd);
            bool bad_w = (loss_w != loss_w) || (cfg.wall_min_loss != cfg.wall_min_loss);
            bool high_w = (!bad_w) && (loss_w >= cfg.wall_max_loss);
            bool low_w = (!bad_w) && (loss_w < cfg.wall_min_loss);
            if ((!bad_w) && (!low_w)) {
                st.n13_refill_a = static_cast<float>(now_u32);
                float val_rr = high_w
                    ? 1.0099999904632568f
                    : fdiv(fsub(loss_w, cfg.wall_min_loss), fsub(cfg.wall_max_loss, cfg.wall_min_loss));
                st.n11_rr_init = val_rr;
                st.n12_rr_rem = val_rr;
            }
            st.n15_wall_a = 0.0f;
        }
        env.n_pack[14 * se + e] = wc_pre;
    }

    // update_mode_inventory
    if (cfg.js_parity && (!item_mode)) {
        float gmax = fmaxf(cfg.drift_max_gauge, 1.0f);
        if (st.n3_committed == gmax) {
            st.n11_rr_init = 0.0f;
            st.n12_rr_rem = 0.0f;
            st.n3_committed = fsub(st.n3_committed, gmax);
            bool placed = false;
            int32_t cnt_n = 0;
            for (int32_t si = 0; si < cfg.slot_cap; ++si) {
                int32_t sv = env.speed_slots[sl_base + si];
                if ((!placed) && (sv == -1)) {
                    sv = BOOSTER_SLOT;
                    env.speed_slots[sl_base + si] = sv;
                    placed = true;
                }
                if ((sv == BOOSTER_SLOT) || (sv == TEAM_BOOSTER_SLOT)) cnt_n += 1;
            }
            st.nitro = cnt_n;
            if (placed) st.dec_nitro_grants += 1;
        }
    }

    // post_frame (KartAnimation state machine)
    int32_t a_state = env.anim_state[e];
    double a_ent = env.anim_entered[e];
    double a_ovr = env.anim_override[e];
    float a_last_ps = env.anim_last_ps[e];

    bool charging = (ai_ps > 2.0f) && (ai_ps < 12.0f);
    if (cfg.transform_auto) {
        charging = charging || (static_cast<double>(ai_spd) > cfg.auto_charge_low_vis);
    }
    const bool dual12 = (ai_dual_mode == 1.0f) || (ai_dual_mode == 2.0f);
    const bool c4_ok = (4 <= cfg.anim_max_state) && (__ldg(&env.anim_has_clip[4]) != 0);
    const bool c6_ok = (6 <= cfg.anim_max_state) && (__ldg(&env.anim_has_clip[6]) != 0);
    const bool c1_ok = (1 <= cfg.anim_max_state) && (__ldg(&env.anim_has_clip[1]) != 0);
    const bool c3_ok = (3 <= cfg.anim_max_state) && (__ldg(&env.anim_has_clip[3]) != 0);

    if (c4_ok && dual12 && charging && (a_state == 2)) {
        a_state = 4;
        a_ent = st.now_ms;
        a_ovr = (cfg.transform_time_vis > 0.0) ? cfg.transform_time_vis : 0.0;
    }
    if (c6_ok && (!dual12) && (ai_ps != 10.0f) && ((a_state == 4) || (a_state == 5))) {
        a_state = 6;
        a_ent = st.now_ms;
        a_ovr = 0.0;
    }
    if (c1_ok && charging && ((a_state == 0) || (a_state == 3))) {
        a_state = 1;
        a_ent = st.now_ms;
        a_ovr = (cfg.transform_time_vis > 0.0) ? cfg.transform_time_vis : 0.0;
    }
    if (c3_ok && (!charging) && ((a_state == 1) || (a_state == 2))) {
        a_state = 3;
        a_ent = st.now_ms;
        a_ovr = 0.0;
    }
    if (a_ent == 0.0) a_ent = st.now_ms;

    int32_t sel = (a_state < 0) ? 0 : ((a_state > cfg.anim_max_state) ? cfg.anim_max_state : a_state);
    bool has_c = (__ldg(&env.anim_has_clip[sel]) != 0);
    int32_t nxt_s = __ldg(&env.anim_next[sel]);
    double clip_dur = __ldg(&env.anim_dur[sel]);
    double eff_dur = (a_ovr > 0.0) ? a_ovr : clip_dur;
    if (has_c && (nxt_s >= 0) && ((st.now_ms - a_ent) >= eff_dur)) {
        int32_t nxt_clamped = (nxt_s < 0) ? 0 : ((nxt_s > cfg.anim_max_state) ? cfg.anim_max_state : nxt_s);
        if (__ldg(&env.anim_has_clip[nxt_clamped]) != 0) {
            a_state = nxt_s;
            a_ent = st.now_ms;
            a_ovr = 0.0;
        }
    }

    if (ps != a_last_ps) {
        a_last_ps = ps;
        if ((ps == 10.0f) && (dual_mode == 3.0f) && (a_state < 4) && c4_ok) {
            a_state = 4;
            a_ent = 0.0;
            a_ovr = 1.0;
        }
    }

    env.anim_state[e] = a_state;
    env.anim_entered[e] = a_ent;
    env.anim_override[e] = a_ovr;
    env.anim_last_ps[e] = a_last_ps;
    st.n50_anim_slot = static_cast<float>(a_state);

    if (get_fbit(st.f_bits, 25)) st.dec_wall = 1;
}

}  // namespace kart_cuda
