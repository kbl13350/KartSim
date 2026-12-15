#pragma once

// Single-responsibility module: V19.3/V20 reactive macro controller, telemetry
// accumulator registers, and multi-tick K-step rollout __global__ megakernels.

#include "kernels/simulation_step.cuh"

namespace kart_cuda {

// ============================================================================
// Inline V19.3 Reactive Macro Controller + Telemetry Accumulator
// ============================================================================
__device__ __forceinline__ void v19_slip_from_regs(
    const KartRegState& st,
    float& out_slip,
    float& out_spd_n
) {
    double fwd_spd = static_cast<double>(st.n52_speed_fwd);
    double lat_spd = static_cast<double>(st.n53_speed_right);
    double slip = ::atan2(lat_spd, ::fabs(fwd_spd) + 1e-4);
    out_slip = static_cast<float>(fmin(1.5, fmax(-1.5, slip)));
    out_spd_n = static_cast<float>(fwd_spd / 60.0);
}

__device__ __forceinline__ void v19_gate_feats_from_regs(
    int32_t e,
    const EnvView& env,
    const KartRegState& st,
    const RouteView& route,
    float& g0_lat, float& g0_hdg,
    float& g1_lat, float& g1_hdg,
    float& g2_hdg
) {
    const int64_t e3 = static_cast<int64_t>(e) * 3;
    double px = static_cast<double>(st.px) + (st.has_pos_lo ? env.pos_lo[e3 + 0] : 0.0);
    double pz = static_cast<double>(st.pz) + (st.has_pos_lo ? env.pos_lo[e3 + 2] : 0.0);
    double rx0 = static_cast<double>(st.rx);
    double rz0 = static_cast<double>(st.rz);
    double rh = ::hypot(rx0, rz0);
    if (rh == 0.0) rh = 1.0;
    double rx = rx0 / rh;
    double rz = rz0 / rh;

    int32_t s0 = st.rl_sec;
    double g0cx = __ldg(&route.gate_out_c[s0 * 3 + 0]);
    double g0cz = __ldg(&route.gate_out_c[s0 * 3 + 2]);
    double g0nx = __ldg(&route.gate_out_n[s0 * 3 + 0]);
    double g0nz = __ldg(&route.gate_out_n[s0 * 3 + 2]);
    g0_lat = static_cast<float>(fmin(4.0, fmax(-4.0, ((g0cx - px) * rx + (g0cz - pz) * rz) / 100.0)));
    g0_hdg = static_cast<float>(g0nx * rx + g0nz * rz);

    int32_t s1 = __ldg(&route.next_sec[s0]);
    double g1cx = __ldg(&route.gate_out_c[s1 * 3 + 0]);
    double g1cz = __ldg(&route.gate_out_c[s1 * 3 + 2]);
    double g1nx = __ldg(&route.gate_out_n[s1 * 3 + 0]);
    double g1nz = __ldg(&route.gate_out_n[s1 * 3 + 2]);
    g1_lat = static_cast<float>(fmin(4.0, fmax(-4.0, ((g1cx - px) * rx + (g1cz - pz) * rz) / 100.0)));
    g1_hdg = static_cast<float>(g1nx * rx + g1nz * rz);

    int32_t s2 = __ldg(&route.next_sec[s1]);
    double g2nx = __ldg(&route.gate_out_n[s2 * 3 + 0]);
    double g2nz = __ldg(&route.gate_out_n[s2 * 3 + 2]);
    g2_hdg = static_cast<float>(g2nx * rx + g2nz * rz);
}

struct MacroCfgReg {
    int32_t macro_id;
    float cfg_slip;
    bool rlink_en;
    float rlink_b44;
    bool dual_en;
    int32_t ov_id;
    int32_t k_period;
    int32_t retap_tick;
    int32_t seg_len;
    float fin_burn_dist;
};

__device__ __forceinline__ void v19_kuaila_drift_step_inline(
    int32_t want,
    int32_t ddir_eff,
    bool held_lt,
    bool held_rt,
    bool both_held,
    bool can_flip,
    int32_t prev_rd_dir,
    int32_t& out_lt,
    int32_t& out_rt,
    bool& did_upd,
    int32_t& upd_dir
) {
    const bool fire_rd = both_held && can_flip && (want != 0) && (want != prev_rd_dir);
    const int32_t bh_lt = (fire_rd && (want > 0)) ? 2 : 1;
    const int32_t bh_rt = (fire_rd && (want < 0)) ? 2 : 1;

    const bool nb_fire_l = (!both_held) && (want > 0) && (!held_lt) && ((!held_rt) || can_flip);
    const bool nb_fire_r = (!both_held) && (want < 0) && (!held_rt) && ((!held_lt) || can_flip);
    const bool neither = (!held_lt) && (!held_rt);
    const int32_t nb_lt = (held_lt || nb_fire_l || (neither && (want == 0) && (ddir_eff > 0))) ? 1 : 0;
    const int32_t nb_rt = (held_rt || nb_fire_r || (neither && (want == 0) && (ddir_eff < 0))) ? 1 : 0;

    out_lt = both_held ? bh_lt : nb_lt;
    out_rt = both_held ? bh_rt : nb_rt;
    did_upd = fire_rd || nb_fire_l || nb_fire_r;
    upd_dir = fire_rd ? want : (nb_fire_l ? 1 : (nb_fire_r ? -1 : 0));
}

__device__ __forceinline__ void v19_macro_step_inline(
    int32_t e,
    const MacroCfgReg& mcfg,
    const RouteView& route,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st,
    int32_t& last_rd_step,
    int32_t& last_rd_dir,
    int32_t g_tick,
    int32_t seg_step,
    int32_t step_i,
    bool has_seed,
    float fin_prog,
    const int32_t* seed_wk_k,
    int32_t seed_k_len,
    int32_t seed_shift_e,
    uint8_t* record_wk_out,
    bool record_wk,
    float& out_pre_ps
) {
    const float ps = st.n35_ps;
    const float state_rem = st.n36_state_rem;
    const float b44 = st.n33_b44;
    const float b50 = st.n34_b50;
    const float dual_st = st.n38_dual_state;
    const float inst_g = st.n7_inst_gauge;
    const float dr_dec = st.n30_drift_decay;
    const bool inst_act = get_fbit(st.f_bits, 6);
    const bool act_drift = get_fbit(st.f_bits, 0);
    const bool trig_phase = get_fbit(st.f_bits, 1);
    const bool one_drift = get_fbit(st.f_bits, 2);
    const bool drifting = act_drift || one_drift || (dr_dec > 0.0f);
    out_pre_ps = ps;

    float slip = 0.0f, obs_spd_n = 0.0f;
    v19_slip_from_regs(st, slip, obs_spd_n);
    const float slip_abs = fabsf(slip);
    const float yaw_ay = st.ay;
    // V20.9 RC-A: Physical signed slip direction (LEFT drift: slip < 0 -> +1; RIGHT drift: slip > 0 -> -1)
    const int32_t slip_dir = (slip > 0.0f) ? -1 : 1;
    const bool has_slip_dir = (slip_abs > 0.12f);

    // 0) V20.2 fallback when !has_seed (22 -> 19 M_KUAILA_STRAIGHT, 23..26 -> 0 M_STRAIGHT)
    const int32_t raw_mid = mcfg.macro_id;
    const int32_t mid = ((!has_seed) && (raw_mid == 22))
        ? 19
        : (((!has_seed) && (raw_mid >= 23) && (raw_mid <= 26)) ? 0 : raw_mid);

    float g0_lat = 0.0f, g0_hdg = 0.0f, g1_lat = 0.0f, g1_hdg = 0.0f, g2_hdg = 0.0f;
    if ((mid == 19) || (mid == 20)) {
        v19_gate_feats_from_regs(e, env, st, route, g0_lat, g0_hdg, g1_lat, g1_hdg, g2_hdg);
    }

    const int32_t nit_now = st.nitro;
    const bool slot_dis0 = (env.slot_dis[static_cast<int64_t>(e) * cfg.slot_cap + 0] != 0);
    const bool slot_ok = (nit_now >= 1) && (!slot_dis0) && ((ps == 0.0f) || (ps == 18.0f));

    const bool held_up = ((st.hk_bits >> 0) & 1u) != 0u;
    const bool held_lt = ((st.hk_bits >> 2) & 1u) != 0u;
    const bool held_rt = ((st.hk_bits >> 3) & 1u) != 0u;
    const bool held_dr = ((st.hk_bits >> 4) & 1u) != 0u;
    const bool held_bs = ((st.hk_bits >> 5) & 1u) != 0u;
    const bool held_ex = ((st.hk_bits >> 6) & 1u) != 0u;
    const bool both_held = held_lt && held_rt;
    const float rem_dist_m = fmaxf(0.0f, fsub(fin_prog, st.route_dist));

    const int32_t half_seg = (mcfg.seg_len / 2 > 1) ? (mcfg.seg_len / 2) : 1;
    const int32_t qtr_seg = (mcfg.seg_len / 4 > 1) ? (mcfg.seg_len / 4) : 1;
    const bool in_first_half = (seg_step < half_seg);
    const bool in_first_qtr = (seg_step < qtr_seg);

    const bool is_nudge_l = (mid == 1) && in_first_half;
    const bool is_nudge_r = (mid == 2) && in_first_half;
    const bool is_tap_l = (mid == 3) && in_first_qtr;
    const bool is_tap_r = (mid == 4) && in_first_qtr;
    const bool is_steer_l = (mid == 5);
    const bool is_steer_r = (mid == 6);
    const bool is_dr_l = (mid == 7) || ((mid == 11) && in_first_half);
    const bool is_dr_r = (mid == 8) || ((mid == 12) && in_first_half);
    const bool is_cut_l = (mid == 9) || ((mid == 12) && (!in_first_half));
    const bool is_cut_r = (mid == 10) || ((mid == 11) && (!in_first_half));

    int32_t lt_val = (is_nudge_l || is_tap_l || is_steer_l || is_dr_l || is_cut_l) ? 1 : 0;
    int32_t rt_val = (is_nudge_r || is_tap_r || is_steer_r || is_dr_r || is_cut_r) ? 1 : 0;
    int32_t dr_val = (is_dr_l || is_dr_r) ? 1 : 0;

    // 2) V20.9/V20.13 Signed-Slip + Yaw-Rate PD #313 Kuaila (13,14,16,17,19) & M_TOUPIA One-Drift Glide (15,18)
    const bool is_k_l = (mid >= 13) && (mid <= 15);
    const bool is_k_r = (mid >= 16) && (mid <= 18);
    const bool is_k_st = (mid == 19);
    const bool is_k_any = is_k_l || is_k_r || is_k_st;
    const bool is_toupia = (mid == 15) || (mid == 18);

    float def_slip = ((mid == 13) || (mid == 16)) ? 0.38f :
                     (((mid == 15) || (mid == 18)) ? 0.91f : ((mid == 19) ? 0.35f : 0.46f));
    float raw_slip = (mcfg.cfg_slip > 0.0f) ? mcfg.cfg_slip : def_slip;
    float target_slip = fminf(0.98f, fmaxf(0.30f, raw_slip));

    int32_t bias_dir = is_k_l ? 1 : (is_k_r ? -1 : ((fadd(g0_lat, fmul(0.5f, g0_hdg)) >= 0.0f) ? 1 : -1));
    // RC-A: When |slip| > 0.12 rad, lock ctrl_dir to physical slip_dir (NEVER trust flipped ddir_env!)
    int32_t ddir_eff = has_slip_dir ? slip_dir : bias_dir;

    const int32_t prev_rd_step = last_rd_step;
    const int32_t prev_rd_dir = last_rd_dir;
    bool can_flip = ((g_tick - prev_rd_step) >= mcfg.k_period);
    const float k_cd_f = static_cast<float>(ddir_eff);
    const float k_signed_slip = fmul(-slip, k_cd_f);
    const float k_pred_slip = fadd(k_signed_slip, fmul(0.16f, fmul(yaw_ay, k_cd_f)));
    bool k_too_wide = (k_pred_slip > fadd(target_slip, 0.025f));
    bool k_too_tight = (k_pred_slip < fsub(target_slip, 0.025f));
    int32_t k_want = k_too_wide ? (-ddir_eff) : (k_too_tight ? ddir_eff : 0);
    int32_t alt_dir = (prev_rd_dir != 0) ? (-prev_rd_dir) :
                      ((held_lt && (!held_rt)) ? -1 : ((held_rt && (!held_lt)) ? 1 : (-ddir_eff)));
    // RC-D: Forbid M_KUAILA_STRAIGHT (19) blind L2/R2 chatter when ~act_drift or pred_slip > 0.45!
    if (is_k_st && act_drift && (k_want == 0) && (k_pred_slip <= 0.45f)) k_want = alt_dir;

    int32_t new_rd_step = prev_rd_step;
    int32_t new_rd_dir = (!act_drift) ? 0 : prev_rd_dir;

    if (is_k_any) {
        if (is_toupia) {
            // V20.13 Upgrade A: M_TOUPIA_L/R (15/18) unlocks 2.139x C_ESCAPE_FORCE one_drift (Shift=0, |slip| > 50.2 deg)
            const float tp_target = fmaxf(0.88f, target_slip);
            const float tp_pred = fadd(k_signed_slip, fmul(0.20f, fmul(yaw_ay, k_cd_f)));
            const bool tp_glide = one_drift || (k_signed_slip >= 0.89f) || ((act_drift || (dr_dec > 0.0f)) && (!trig_phase) && (tp_pred >= tp_target));
            if (tp_glide) {
                const bool tp_too_wide = (tp_pred > fadd(tp_target, 0.02f)) || (k_signed_slip > 0.96f);
                const bool tp_too_tight = (tp_pred < fsub(tp_target, 0.02f)) && (k_signed_slip < 0.90f);
                const int32_t tp_want = tp_too_wide ? (-ddir_eff) : (tp_too_tight ? ddir_eff : 0);
                lt_val = (tp_want > 0) ? 1 : 0;
                rt_val = (tp_want < 0) ? 1 : 0;
                dr_val = 0;
            } else if (act_drift) {
                lt_val = (bias_dir > 0) ? 1 : 0;
                rt_val = (bias_dir < 0) ? 1 : 0;
                dr_val = 1;
            } else {
                const bool k_block_ign = (dr_dec > 0.0f) || one_drift || k_too_wide || (has_slip_dir && (slip_dir != bias_dir));
                if (k_block_ign) {
                    lt_val = (k_want > 0) ? 1 : 0;
                    rt_val = (k_want < 0) ? 1 : 0;
                    dr_val = 0;
                } else {
                    lt_val = (bias_dir > 0) ? 1 : 0;
                    rt_val = (bias_dir < 0) ? 1 : 0;
                    dr_val = held_dr ? 0 : 1;
                }
            }
        } else if (act_drift) {
            int32_t kd_lt = 0, kd_rt = 0, kd_dir = 0;
            bool kd_upd = false;
            v19_kuaila_drift_step_inline(
                k_want, ddir_eff, held_lt, held_rt, both_held, can_flip, prev_rd_dir,
                kd_lt, kd_rt, kd_upd, kd_dir
            );
            lt_val = kd_lt;
            rt_val = kd_rt;
            dr_val = 1;
            if (kd_upd) {
                new_rd_step = g_tick;
                new_rd_dir = kd_dir;
            }
        } else {
            // RC-B: When ~act_drift, NEVER press Shift=1 while dr_dec > 0, one_drift, too_wide, or opposite slip!
            const bool k_block_ign = (dr_dec > 0.0f) || one_drift || k_too_wide || (has_slip_dir && (slip_dir != bias_dir));
            if (k_block_ign) {
                lt_val = (k_want > 0) ? 1 : 0;
                rt_val = (k_want < 0) ? 1 : 0;
                dr_val = 0;
            } else {
                lt_val = (bias_dir > 0) ? 1 : 0;
                rt_val = (bias_dir < 0) ? 1 : 0;
                dr_val = held_dr ? 0 : 1;
            }
        }
    }

    // 3) Map-agnostic onboard Gate-Tracking macro (M_GATE_TRACK == 20) with inside-apex bias & PD #313 Kuaila
    if (mid == 20) {
        float turn_curve = fadd(fadd(g0_hdg, fmul(0.75f, g1_hdg)), fmul(0.45f, g2_hdg));
        // V20.13b Upgrade B: Safe inside-apex racing line bias (+/-5.5m, strictly < 6.26m narrowest net half-width!)
        float lat_bias = fminf(0.055f, fmaxf(-0.055f, fmul(0.05f, turn_curve)));
        float u_gate = fadd(fadd(fadd(fmul(2.6f, fadd(g0_lat, lat_bias)), fmul(1.8f, g0_hdg)), fmul(1.1f, fadd(g1_lat, lat_bias))), fmul(0.85f, g1_hdg));
        const int32_t gt_turn_dir = (turn_curve >= 0.0f) ? 1 : -1;
        bool gt_start_dr = (!act_drift) && (dr_dec <= 0.0f) && (!one_drift) &&
            (fabsf(turn_curve) > 0.44f) && (obs_spd_n > 0.55f) &&
            ((!has_slip_dir) || (slip_dir == gt_turn_dir));
        bool gt_keep_dr = act_drift && (fabsf(turn_curve) > 0.22f) && (slip_abs < 0.92f);
        if (gt_start_dr) {
            lt_val = (turn_curve > 0.0f) ? 1 : 0;
            rt_val = (turn_curve < 0.0f) ? 1 : 0;
            dr_val = held_dr ? 0 : 1;
        } else if (gt_keep_dr) {
            const int32_t gt_ddir = has_slip_dir ? slip_dir : gt_turn_dir;
            const float gt_cd_f = static_cast<float>(gt_ddir);
            const float gt_pred_slip = fadd(fmul(-slip, gt_cd_f), fmul(0.16f, fmul(yaw_ay, gt_cd_f)));
            const bool gt_too_wide = (gt_pred_slip > fadd(target_slip, 0.025f));
            const bool gt_too_tight = (gt_pred_slip < fsub(target_slip, 0.025f));
            const int32_t gt_want = gt_too_wide ? (-gt_ddir) : (gt_too_tight ? gt_ddir : 0);
            int32_t gk_lt = 0, gk_rt = 0, gk_dir = 0;
            bool gk_upd = false;
            v19_kuaila_drift_step_inline(
                gt_want, gt_ddir, held_lt, held_rt, both_held, can_flip, prev_rd_dir,
                gk_lt, gk_rt, gk_upd, gk_dir
            );
            lt_val = gk_lt;
            rt_val = gk_rt;
            dr_val = 1;
            if (gk_upd) {
                new_rd_step = g_tick;
                new_rd_dir = gk_dir;
            }
        } else {
            lt_val = (u_gate > 0.065f) ? 1 : 0;
            rt_val = (u_gate < -0.065f) ? 1 : 0;
            dr_val = 0;
        }
    }

    // 3b) V20.9/V20.13 Atomic Fast-Apex Corner Composite Macros: 27=M_CORNER_KUAILA_RLINK_L, 28=M_CORNER_KUAILA_RLINK_R
    // When target_slip >= 0.88f, upgrades smoothly to TouPia one_drift glide + clean ck_tail exit into b50 -> ps=2!
    if ((mid == 27) || (mid == 28)) {
        const int32_t c_dir = (mid == 27) ? 1 : -1;
        const int32_t ck_tail = (mcfg.seg_len >= 24) ? 12 : ((mcfg.seg_len >= 12) ? 6 : 4);
        const bool ck_exit = (((mcfg.seg_len >= 6) && (seg_step >= (mcfg.seg_len - ck_tail))) || ((!act_drift) && (b50 > 0.0f)));
        const bool ck_is_tp = (target_slip >= 0.88f);
        const int32_t ck_ddir = has_slip_dir ? slip_dir : c_dir;
        const float ck_cd_f = static_cast<float>(ck_ddir);
        const float ck_signed_slip = fmul(-slip, ck_cd_f);
        const float ck_pred_slip = fadd(ck_signed_slip, fmul(0.16f, fmul(yaw_ay, ck_cd_f)));
        const bool ck_too_wide = (ck_pred_slip > fadd(target_slip, 0.025f));
        const bool ck_too_tight = (ck_pred_slip < fsub(target_slip, 0.025f));
        const int32_t ck_want = ck_too_wide ? (-ck_ddir) : (ck_too_tight ? ck_ddir : 0);
        if (ck_exit) {
            const bool ck_exit_cs = drifting && (ck_pred_slip > 0.28f);
            lt_val = (ck_exit_cs && (ck_ddir < 0)) ? 1 : 0;
            rt_val = (ck_exit_cs && (ck_ddir > 0)) ? 1 : 0;
            dr_val = 0;
        } else if (ck_is_tp) {
            const float ck_tp_pred = fadd(ck_signed_slip, fmul(0.20f, fmul(yaw_ay, ck_cd_f)));
            const bool ck_tp_glide = one_drift || (ck_signed_slip >= 0.89f) || ((act_drift || (dr_dec > 0.0f)) && (!trig_phase) && (ck_tp_pred >= target_slip));
            if (ck_tp_glide) {
                const bool ck_tp_wide = (ck_tp_pred > fadd(target_slip, 0.02f)) || (ck_signed_slip > 0.96f);
                const bool ck_tp_tight = (ck_tp_pred < fsub(target_slip, 0.02f)) && (ck_signed_slip < 0.90f);
                const int32_t ck_tp_want = ck_tp_wide ? (-ck_ddir) : (ck_tp_tight ? ck_ddir : 0);
                lt_val = (ck_tp_want > 0) ? 1 : 0;
                rt_val = (ck_tp_want < 0) ? 1 : 0;
                dr_val = 0;
            } else if (act_drift) {
                lt_val = (c_dir > 0) ? 1 : 0;
                rt_val = (c_dir < 0) ? 1 : 0;
                dr_val = 1;
            } else {
                const bool ck_block_ign = (dr_dec > 0.0f) || one_drift || ck_too_wide || (has_slip_dir && (slip_dir != c_dir));
                if (ck_block_ign) {
                    lt_val = (ck_want > 0) ? 1 : 0;
                    rt_val = (ck_want < 0) ? 1 : 0;
                    dr_val = 0;
                } else {
                    lt_val = (c_dir > 0) ? 1 : 0;
                    rt_val = (c_dir < 0) ? 1 : 0;
                    dr_val = held_dr ? 0 : 1;
                }
            }
        } else if (act_drift) {
            int32_t ck_lt = 0, ck_rt = 0, ck_dir = 0;
            bool ck_upd = false;
            v19_kuaila_drift_step_inline(
                ck_want, ck_ddir, held_lt, held_rt, both_held, can_flip, prev_rd_dir,
                ck_lt, ck_rt, ck_upd, ck_dir
            );
            lt_val = ck_lt;
            rt_val = ck_rt;
            dr_val = 1;
            if (ck_upd) {
                new_rd_step = g_tick;
                new_rd_dir = ck_dir;
            }
        } else {
            const bool ck_block_ign = (dr_dec > 0.0f) || one_drift || ck_too_wide || (has_slip_dir && (slip_dir != c_dir));
            if (ck_block_ign) {
                lt_val = (ck_want > 0) ? 1 : 0;
                rt_val = (ck_want < 0) ? 1 : 0;
                dr_val = 0;
            } else {
                lt_val = (c_dir > 0) ? 1 : 0;
                rt_val = (c_dir < 0) ? 1 : 0;
                dr_val = held_dr ? 0 : 1;
            }
        }
    }

    int32_t wk0 = 1;
    int32_t wk1 = 0;
    int32_t wk2 = lt_val;
    int32_t wk3 = rt_val;
    int32_t wk4 = dr_val;
    int32_t wk5 = 0;
    int32_t wk6 = 0;

    // 4) Scheme-A Own-PB SEED_HINT anchor (21) & V20.2 Seed-Residual Micro-Macros (22..26)
    const bool seed_valid = has_seed && (seed_k_len > 0);
    const bool is_sh = (mid == 21) && seed_valid;
    const bool is_sres = (mid >= 22) && (mid <= 26) && seed_valid;
    if (is_sh || is_sres) {
        int32_t s_idx = step_i + seed_shift_e;
        if (s_idx < 0) s_idx = 0;
        if (s_idx >= seed_k_len) s_idx = seed_k_len - 1;
        const int64_t s_off = static_cast<int64_t>(s_idx) * 7;
        const int32_t s0 = __ldg(&seed_wk_k[s_off + 0]);
        const int32_t s1 = __ldg(&seed_wk_k[s_off + 1]);
        const int32_t s2 = __ldg(&seed_wk_k[s_off + 2]);
        const int32_t s3 = __ldg(&seed_wk_k[s_off + 3]);
        const int32_t s4 = __ldg(&seed_wk_k[s_off + 4]);
        const int32_t s5 = __ldg(&seed_wk_k[s_off + 5]);
        const int32_t s6 = __ldg(&seed_wk_k[s_off + 6]);

        if (is_sh) {
            wk0 = s0;
            wk1 = s1;
            wk2 = s2;
            wk3 = s3;
            wk4 = s4;
            wk5 = s5;
            wk6 = s6;
        } else {
            const bool sr_k_on = (mid == 22) && act_drift;
            int32_t sr_lt = 0, sr_rt = 0;
            if (sr_k_on) {
                const int32_t seed_dir_22 = (((s3 != 0) && (s2 == 0)) ? -1 : (((s2 != 0) && (s3 == 0)) ? 1 : slip_dir));
                const int32_t ddir_22 = has_slip_dir ? slip_dir : seed_dir_22;
                const float sr_cd_f = static_cast<float>(ddir_22);
                const float sr_pred_slip = fadd(fmul(-slip, sr_cd_f), fmul(0.16f, fmul(yaw_ay, sr_cd_f)));
                const bool sr_too_wide = (sr_pred_slip > fadd(target_slip, 0.025f));
                const bool sr_too_tight = (sr_pred_slip < fsub(target_slip, 0.025f));
                const int32_t sr_want = sr_too_wide ? (-ddir_22) : (sr_too_tight ? ddir_22 : 0);
                int32_t sr_dir = 0;
                bool sr_upd = false;
                v19_kuaila_drift_step_inline(
                    sr_want, ddir_22, held_lt, held_rt, both_held, can_flip, prev_rd_dir,
                    sr_lt, sr_rt, sr_upd, sr_dir
                );
                if (sr_upd) {
                    new_rd_step = g_tick;
                    new_rd_dir = sr_dir;
                }
            }

            const int32_t s2_clean = (s2 != 0) ? 1 : 0;
            const int32_t s3_clean = (s3 != 0) ? 1 : 0;
            wk0 = (s0 == 2) ? 2 : 1;
            wk1 = s1;
            wk2 = sr_k_on ? sr_lt : ((mid == 22) ? s2_clean : ((mid == 24) ? 1 : (((mid == 25) || (mid == 26)) ? 0 : s2)));
            wk3 = sr_k_on ? sr_rt : ((mid == 22) ? s3_clean : ((mid == 25) ? 1 : (((mid == 24) || (mid == 26)) ? 0 : s3)));
            wk4 = s4;
            wk5 = s5;
            wk6 = s6;
        }
    }
    last_rd_step = new_rd_step;
    last_rd_dir = new_rd_dir;

    if (!is_sh) {
        // 5) Always-On 8ms Deterministic Micro-Layer (skipped on SEED_HINT; upgrades only on 22..26)
        if ((mcfg.retap_tick > 0) && (g_tick == mcfg.retap_tick) && (g_tick <= 20) && held_up) {
            wk0 = 2;
        }
        // V20.13 Upgrade C: Non-Cancelling ps=2 (2.18x) R-Link Auto-Chainer
        if (mcfg.rlink_en && (g_tick >= 20) && held_up) {
            bool rlink_ps_ok = (ps == 0.0f) || (ps == 18.0f) || (((ps == 3.0f) || (ps == 4.0f) || (ps == 10.0f)) && (state_rem <= 250.0f));
            bool trig_idle = (b50 > 0.0f) && rlink_ps_ok && (!drifting) && (wk4 == 0);
            bool trig_ref = (ps == 2.0f) && (b50 > 0.0f) && (b44 <= mcfg.rlink_b44) && (slip_abs <= 0.88f);
            if (trig_idle || trig_ref) wk0 = 2;
        }
        int32_t bs_pulse = held_bs ? 2 : 3;
        if (mcfg.dual_en && ((ps == 3.0f) || (ps == 4.0f)) && (fabsf(fsub(dual_st, 8.0f)) < 0.5f)) {
            wk5 = bs_pulse;
        }
        bool want_nit = ((mcfg.ov_id == 1) || (mcfg.ov_id == 3)) && (g_tick >= 24);
        bool wc_nit_ok = (nit_now >= 1) && (!slot_dis0) && (ps == 2.0f) && (b44 <= 0.025f) && (b50 <= 0.0f);
        bool fire_nit = want_nit && (slot_ok || wc_nit_ok);
        bool fin_nit = (mcfg.fin_burn_dist > 0.0f) && (rem_dist_m < mcfg.fin_burn_dist) && (rem_dist_m > 4.0f) && slot_ok;
        if (fire_nit || fin_nit) wk5 = bs_pulse;

        // V20.13 Upgrade D: Peak-Stacking Exceed (1.29x stacked on ps=2/10/3/4, or anti-overflow >=90% cap = 4.5*min_exceed)
        bool want_ex = ((mcfg.ov_id == 2) || (mcfg.ov_id == 3)) && (g_tick >= 24);
        bool fin_ex = (mcfg.fin_burn_dist > 0.0f) && (rem_dist_m < fadd(mcfg.fin_burn_dist, 40.0f)) && (rem_dist_m > 4.0f);
        float inst_cap_90 = fmul(cfg.inst_min_usable, 4.5f);
        bool ex_peak = (ps == 2.0f) || (ps == 10.0f) || (((ps == 3.0f) || (ps == 4.0f)) && (state_rem > 300.0f)) || (inst_g >= inst_cap_90);
        if (((want_ex && ex_peak) || fin_ex) && (!inst_act) && (inst_g >= cfg.inst_min_usable)) {
            wk6 = held_ex ? 2 : 3;
        }
    }

    // Round-8 P0-2: Native four-wheel grounded boost-start gate (0-ULP; exempts M_SEED_HINT mid==21)
    const bool grounded_4w = ((st.wheel_hit_mask & 0x0Fu) == 0x0Fu);
    if ((!grounded_4w) && (mid != 21)) {
        if (wk0 == 2) wk0 = 1;
        if ((wk5 == 2) || (wk5 == 3) || ((wk5 == 1) && (!held_bs))) wk5 = held_bs ? 1 : 0;
        if ((wk6 == 2) || (wk6 == 3) || ((wk6 == 1) && (!held_ex))) wk6 = held_ex ? 1 : 0;
    }

    st.wk_cur[0] = static_cast<uint8_t>(wk0);
    st.wk_cur[1] = static_cast<uint8_t>(wk1);
    st.wk_cur[2] = static_cast<uint8_t>(wk2);
    st.wk_cur[3] = static_cast<uint8_t>(wk3);
    st.wk_cur[4] = static_cast<uint8_t>(wk4);
    st.wk_cur[5] = static_cast<uint8_t>(wk5);
    st.wk_cur[6] = static_cast<uint8_t>(wk6);

    if (record_wk) {
        const int64_t rec_base = (static_cast<int64_t>(step_i) * cfg.envs + e) * 7;
        record_wk_out[rec_base + 0] = static_cast<uint8_t>(wk0);
        record_wk_out[rec_base + 1] = static_cast<uint8_t>(wk1);
        record_wk_out[rec_base + 2] = static_cast<uint8_t>(wk2);
        record_wk_out[rec_base + 3] = static_cast<uint8_t>(wk3);
        record_wk_out[rec_base + 4] = static_cast<uint8_t>(wk4);
        record_wk_out[rec_base + 5] = static_cast<uint8_t>(wk5);
        record_wk_out[rec_base + 6] = static_cast<uint8_t>(wk6);
    }
}

struct AccumReg {
    int32_t wall_ticks;
    int32_t ps2_ticks;
    int32_t rdown_ticks;
    int32_t low_slip_k_ticks;
    int32_t first_done_step;
    int32_t first_done_outcome;
    float first_done_race_ms;
    float min_spd;
    float max_wdrop;
    float prev_spd;
    float first_done_prog;
    float first_done_prev_prog;
    float prev_prog;
    float misfire_retaps;
};

__device__ __forceinline__ void init_accum_regs(const KartRegState& st, AccumReg& acc) {
    acc.wall_ticks = 0;
    acc.ps2_ticks = 0;
    acc.rdown_ticks = 0;
    acc.low_slip_k_ticks = 0;
    acc.first_done_step = -1;
    acc.first_done_outcome = 0;
    acc.first_done_race_ms = 0.0f;
    acc.min_spd = 999.0f;
    acc.max_wdrop = 0.0f;
    acc.prev_spd = st.n57_cached_kmh;
    acc.first_done_prog = 0.0f;
    acc.first_done_prev_prog = 0.0f;
    acc.prev_prog = st.route_dist;
    acc.misfire_retaps = 0.0f;
}

__device__ __forceinline__ void load_accum_regs(int32_t e, const EnvView& env, AccumReg& acc) {
    const int64_t ib = static_cast<int64_t>(e) * 6;
    const int64_t fb = static_cast<int64_t>(e) * 8;
    acc.wall_ticks = env.k_acc_i32[ib + 0];
    acc.ps2_ticks = env.k_acc_i32[ib + 1];
    acc.rdown_ticks = env.k_acc_i32[ib + 2];
    acc.low_slip_k_ticks = env.k_acc_i32[ib + 3];
    acc.first_done_step = env.k_acc_i32[ib + 4];
    acc.first_done_outcome = env.k_acc_i32[ib + 5];
    acc.first_done_race_ms = env.k_acc_f32[fb + 0];
    acc.min_spd = env.k_acc_f32[fb + 1];
    acc.max_wdrop = env.k_acc_f32[fb + 2];
    acc.prev_spd = env.k_acc_f32[fb + 3];
    acc.first_done_prog = env.k_acc_f32[fb + 4];
    acc.first_done_prev_prog = env.k_acc_f32[fb + 5];
    acc.prev_prog = env.k_acc_f32[fb + 6];
    acc.misfire_retaps = env.k_acc_f32[fb + 7];
}

__device__ __forceinline__ void store_accum_regs(int32_t e, const EnvView& env, const AccumReg& acc) {
    const int64_t ib = static_cast<int64_t>(e) * 6;
    const int64_t fb = static_cast<int64_t>(e) * 8;
    env.k_acc_i32[ib + 0] = acc.wall_ticks;
    env.k_acc_i32[ib + 1] = acc.ps2_ticks;
    env.k_acc_i32[ib + 2] = acc.rdown_ticks;
    env.k_acc_i32[ib + 3] = acc.low_slip_k_ticks;
    env.k_acc_i32[ib + 4] = acc.first_done_step;
    env.k_acc_i32[ib + 5] = acc.first_done_outcome;
    env.k_acc_f32[fb + 0] = acc.first_done_race_ms;
    env.k_acc_f32[fb + 1] = acc.min_spd;
    env.k_acc_f32[fb + 2] = acc.max_wdrop;
    env.k_acc_f32[fb + 3] = acc.prev_spd;
    env.k_acc_f32[fb + 4] = acc.first_done_prog;
    env.k_acc_f32[fb + 5] = acc.first_done_prev_prog;
    env.k_acc_f32[fb + 6] = acc.prev_prog;
    env.k_acc_f32[fb + 7] = acc.misfire_retaps;
}

__device__ __forceinline__ bool post_tick_accum_inline(
    const KartRegState& st,
    AccumReg& acc,
    float pre_ps,
    int32_t g_tick,
    int32_t step_i
) {
    if (acc.first_done_step != -1) return false;

    const int32_t wk0 = static_cast<int32_t>(st.wk_cur[0]);
    const int32_t wk2 = static_cast<int32_t>(st.wk_cur[2]);
    const int32_t wk3 = static_cast<int32_t>(st.wk_cur[3]);
    const float cur_ps = st.n35_ps;
    const float cur_spd = st.n57_cached_kmh;
    const bool cur_dr = get_fbit(st.f_bits, 0) || get_fbit(st.f_bits, 2) || (st.n30_drift_decay > 0.0f);

    const float cur_prog = st.route_dist;
    const bool cur_wall = (st.dec_wall != 0);

    if (cur_wall) acc.wall_ticks += 1;
    if (cur_ps == 2.0f) acc.ps2_ticks += 1;
    if ((wk2 == 2) || (wk3 == 2)) acc.rdown_ticks += 1;
    // B5: Only invoke FP64 ::atan2 when cur_dr && (wk2 != 0) && (wk3 != 0) (100% 0-ULP!)
    if (cur_dr && (wk2 != 0) && (wk3 != 0)) {
        float cur_slip = 0.0f, spd_n_unused = 0.0f;
        v19_slip_from_regs(st, cur_slip, spd_n_unused);
        const float cur_slip_abs = fabsf(cur_slip);
        if ((cur_slip_abs >= 0.30f) && (cur_slip_abs <= 0.84f)) {
            acc.low_slip_k_ticks += 1;
        }
    }

    if (cur_spd < acc.min_spd) acc.min_spd = cur_spd;
    float wdrop = cur_wall ? fmaxf(0.0f, fsub(acc.prev_spd, cur_spd)) : 0.0f;
    if (wdrop > acc.max_wdrop) acc.max_wdrop = wdrop;
    float prev_prog = acc.prev_prog;

    bool emitted_up2 = (wk0 == 2) && (g_tick > 14);
    bool good_retap = (cur_ps == 2.0f) || ((pre_ps == 2.0f) && ((cur_ps == 3.0f) || (cur_ps == 4.0f)));
    if (emitted_up2 && (!good_retap)) acc.misfire_retaps += 1.0f;

    acc.prev_spd = cur_spd;
    acc.prev_prog = cur_prog;

    if (st.ended != 0) {
        acc.first_done_step = step_i + 1;
        acc.first_done_outcome = st.ended;
        acc.first_done_race_ms = st.race_ms;
        acc.first_done_prog = cur_prog;
        acc.first_done_prev_prog = prev_prog;
        return true;
    }
    return false;
}

__device__ __forceinline__ void init_inactive_accum_vram(
    int32_t e,
    const SimConfig& cfg,
    const EnvView& env
) {
    const int64_t se = static_cast<int64_t>(cfg.stride_env);
    const int64_t ib = static_cast<int64_t>(e) * 6;
    const int64_t fb = static_cast<int64_t>(e) * 8;
    env.k_running[e] = 0;
    env.k_acc_i32[ib + 0] = 0;
    env.k_acc_i32[ib + 1] = 0;
    env.k_acc_i32[ib + 2] = 0;
    env.k_acc_i32[ib + 3] = 0;
    env.k_acc_i32[ib + 4] = -1;
    env.k_acc_i32[ib + 5] = 0;
    env.k_acc_f32[fb + 0] = 0.0f;
    env.k_acc_f32[fb + 1] = 999.0f;
    env.k_acc_f32[fb + 2] = 0.0f;
    env.k_acc_f32[fb + 3] = env.n_pack[57 * se + e];
    env.k_acc_f32[fb + 4] = 0.0f;
    env.k_acc_f32[fb + 5] = 0.0f;
    env.k_acc_f32[fb + 6] = env.route_dist[e];
    env.k_acc_f32[fb + 7] = 0.0f;
}

// ============================================================================
// Global Megakernel 2: K-Tick rollout_want_keys (1 launch, register-resident)
// ============================================================================
template <bool FAST_SPEED_MODE, bool HAS_OBSTACLES = false>
__global__ __launch_bounds__(64, 4) void kart_rollout_want_keys_k_kernel(
    const SceneView scene,
    const RouteView route,
    const SimConfig cfg,
    const EnvView env,
    const uint8_t* __restrict__ wk_seq_k,
    const int32_t k_total,
    const int32_t step_start,
    const int32_t step_count,
    const int32_t base_tick,
    const int32_t* __restrict__ active_mask,
    const uint8_t init_accum,
    const uint8_t do_accum,
    const uint8_t deactivate_done,
    const uint8_t run_fast_tail
) {
    const int32_t e = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    if (e >= cfg.envs) return;

    int32_t running;
    if (init_accum != 0) {
        bool act = (active_mask == nullptr) || (active_mask[e] != 0);
        if (!act) {
            init_inactive_accum_vram(e, cfg, env);
            return;
        }
        running = 1;
    } else {
        running = (active_mask != nullptr) ? ((active_mask[e] != 0) ? 1 : 0) : env.k_running[e];
        if (running == 0) return;
    }

    if (step_count <= 0) {
        if (init_accum != 0) {
            KartRegState st0;
            st0.n57_cached_kmh = env.n_pack[57LL * cfg.stride_env + e];
            st0.route_dist = env.route_dist[e];
            AccumReg acc0;
            init_accum_regs(st0, acc0);
            store_accum_regs(e, env, acc0);
            env.k_running[e] = running;
        }
        return;
    }

    KartRegState st;
    load_env_state(e, cfg, env, st);

    AccumReg acc;
    if (init_accum != 0) {
        init_accum_regs(st, acc);
    } else if (do_accum != 0) {
        load_accum_regs(e, env, acc);
    }

    float last_pre_ps = st.n35_ps;
    const int32_t step_end = (step_start + step_count < k_total) ? (step_start + step_count) : k_total;
    for (int32_t step_i = step_start; step_i < step_end; ++step_i) {
        const int64_t src_off = (static_cast<int64_t>(step_i) * cfg.envs + e) * 7;
        #pragma unroll
        for (int k = 0; k < 7; ++k) {
            st.wk_cur[k] = wk_seq_k[src_off + k];
        }
        last_pre_ps = st.n35_ps;
        const bool is_last_tick = (step_i + 1 == step_end);

        run_tick_physics_and_route<FAST_SPEED_MODE, HAS_OBSTACLES>(e, scene, route, cfg, env, st, run_fast_tail != 0, is_last_tick);

        if (do_accum != 0) {
            bool just_done = post_tick_accum_inline(st, acc, last_pre_ps, base_tick + step_i, step_i);
            if (just_done && (deactivate_done != 0)) {
                running = 0;
                break;
            }
        }
    }

    store_env_state<FAST_SPEED_MODE>(e, cfg, env, st);
    env.k_pre_ps[e] = last_pre_ps;
    env.k_running[e] = running;
    if ((init_accum != 0) || (do_accum != 0)) {
        store_accum_regs(e, env, acc);
    }
}

// ============================================================================
// Global Megakernel 3: K-Tick rollout_macro (1 launch, inline V19 macro + physics)
// ============================================================================
template <bool FAST_SPEED_MODE, bool HAS_OBSTACLES = false>
__global__ __launch_bounds__(64, 4) void kart_rollout_macro_k_kernel(
    const SceneView scene,
    const RouteView route,
    const SimConfig cfg,
    const EnvView env,
    const float* __restrict__ macro_cfg,
    const int32_t k_total,
    const int32_t step_start,
    const int32_t step_count,
    const int32_t base_tick,
    const int32_t base_seg_step,
    const uint8_t has_seed,
    const float fin_prog,
    const int32_t* __restrict__ seed_wk_k,
    const int32_t seed_k_len,
    const int32_t* __restrict__ seed_shift,
    uint8_t* __restrict__ record_wk_out,
    const uint8_t record_wk,
    const int32_t* __restrict__ active_mask,
    const uint8_t init_accum,
    const uint8_t do_accum,
    const uint8_t deactivate_done,
    const uint8_t run_fast_tail
) {
    const int32_t e = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    if (e >= cfg.envs) return;

    int32_t running;
    if (init_accum != 0) {
        bool act = (active_mask == nullptr) || (active_mask[e] != 0);
        if (!act) {
            init_inactive_accum_vram(e, cfg, env);
            return;
        }
        running = 1;
    } else {
        running = (active_mask != nullptr) ? ((active_mask[e] != 0) ? 1 : 0) : env.k_running[e];
        if (running == 0) return;
    }

    if (step_count <= 0) {
        if (init_accum != 0) {
            KartRegState st0;
            st0.n57_cached_kmh = env.n_pack[57LL * cfg.stride_env + e];
            st0.route_dist = env.route_dist[e];
            AccumReg acc0;
            init_accum_regs(st0, acc0);
            store_accum_regs(e, env, acc0);
            env.k_running[e] = running;
        }
        return;
    }

    // Load 10-float per-env macro configuration once into registers
    const int64_t cb = static_cast<int64_t>(e) * 10;
    MacroCfgReg mcfg;
    mcfg.macro_id = static_cast<int32_t>(macro_cfg[cb + 0]);
    mcfg.cfg_slip = macro_cfg[cb + 1];
    mcfg.rlink_en = (macro_cfg[cb + 2] > 0.5f);
    float cfg_b44 = macro_cfg[cb + 3];
    mcfg.rlink_b44 = (cfg_b44 > 0.0f) ? cfg_b44 : 0.045f;
    mcfg.dual_en = (macro_cfg[cb + 4] > 0.5f);
    mcfg.ov_id = static_cast<int32_t>(macro_cfg[cb + 5]);
    int32_t cfg_kp = static_cast<int32_t>(macro_cfg[cb + 6]);
    mcfg.k_period = (cfg_kp > 0) ? cfg_kp : 2;
    mcfg.retap_tick = static_cast<int32_t>(macro_cfg[cb + 7]);
    int32_t cfg_seg = static_cast<int32_t>(macro_cfg[cb + 8]);
    mcfg.seg_len = (cfg_seg > 0) ? cfg_seg : k_total;
    mcfg.fin_burn_dist = macro_cfg[cb + 9];

    KartRegState st;
    load_env_state(e, cfg, env, st);
    int32_t last_rd_step = env.macro_rdown_step[e];
    int32_t last_rd_dir = env.macro_rdown_dir[e];

    AccumReg acc;
    if (init_accum != 0) {
        init_accum_regs(st, acc);
    } else if (do_accum != 0) {
        load_accum_regs(e, env, acc);
    }

    const int32_t seed_shift_e = (seed_shift != nullptr) ? seed_shift[e] : 0;
    const bool has_seed_eff = (has_seed != 0) && (seed_k_len > 0);
    float last_pre_ps = st.n35_ps;
    const int32_t step_end = (step_start + step_count < k_total) ? (step_start + step_count) : k_total;
    for (int32_t step_i = step_start; step_i < step_end; ++step_i) {
        v19_macro_step_inline(
            e, mcfg, route, cfg, env, st,
            last_rd_step, last_rd_dir,
            base_tick + step_i, base_seg_step + step_i, step_i,
            has_seed_eff, fin_prog, seed_wk_k, seed_k_len, seed_shift_e,
            record_wk_out, record_wk != 0,
            last_pre_ps
        );
        const bool is_last_tick = (step_i + 1 == step_end);

        run_tick_physics_and_route<FAST_SPEED_MODE, HAS_OBSTACLES>(e, scene, route, cfg, env, st, run_fast_tail != 0, is_last_tick);

        if (do_accum != 0) {
            bool just_done = post_tick_accum_inline(st, acc, last_pre_ps, base_tick + step_i, step_i);
            if (just_done && (deactivate_done != 0)) {
                running = 0;
                break;
            }
        }
    }

    store_env_state<FAST_SPEED_MODE>(e, cfg, env, st);
    env.macro_rdown_step[e] = last_rd_step;
    env.macro_rdown_dir[e] = last_rd_dir;
    env.k_pre_ps[e] = last_pre_ps;
    env.k_running[e] = running;
    if ((init_accum != 0) || (do_accum != 0)) {
        store_accum_regs(e, env, acc);
    }
}

// ============================================================================
// Helper Kernel 4: Standalone post-tick accumulator (used on refresh_tail_obs / full obs ticks)
// ============================================================================
#ifndef KART_CUDA_OMIT_POST_TICK_ACCUM_KERNEL
__global__ __launch_bounds__(128, 2) void kart_post_tick_accum_kernel(
    const SimConfig cfg,
    const EnvView env,
    const float* __restrict__ tail_buf,
    const int32_t base_tick,
    const int32_t step_i,
    const uint8_t solver_fast,
    const uint8_t deactivate_done
) {
    const int32_t e = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    if (e >= cfg.envs) return;
    if (env.k_running[e] == 0) return;

    const int64_t ib = static_cast<int64_t>(e) * 6;
    if (env.k_acc_i32[ib + 4] != -1) return;

    const int64_t se = static_cast<int64_t>(cfg.stride_env);
    const int64_t wk_off = static_cast<int64_t>(e) * 7;
    const int32_t wk0 = env.want_keys[wk_off + 0];
    const int32_t wk2 = env.want_keys[wk_off + 2];
    const int32_t wk3 = env.want_keys[wk_off + 3];

    const float pre_ps = env.k_pre_ps[e];
    const float cur_ps = env.n_pack[35 * se + e];
    const float cur_spd = env.n_pack[57 * se + e];
    const float dr_dec = env.n_pack[30 * se + e];
    const bool cur_dr = (env.f_pack[0 * se + e] != 0.0f) || (env.f_pack[2 * se + e] != 0.0f) || (dr_dec > 0.0f);

    const float cur_prog = env.route_dist[e];
    const bool cur_wall = (env.dec_wall[e] != 0);

    bool done_b;
    int32_t out_i;
    float race_ms;
    if (solver_fast != 0) {
        int32_t ended_v = env.ended[e];
        done_b = (ended_v != 0);
        out_i = ended_v;
        race_ms = env.race_ms[e];
    } else {
        const int64_t tb = static_cast<int64_t>(e) * 6;
        done_b = (tail_buf[tb + 1] != 0.0f);
        out_i = static_cast<int32_t>(tail_buf[tb + 2]);
        race_ms = tail_buf[tb + 5];
    }

    if (cur_wall) env.k_acc_i32[ib + 0] += 1;
    if (cur_ps == 2.0f) env.k_acc_i32[ib + 1] += 1;
    if ((wk2 == 2) || (wk3 == 2)) env.k_acc_i32[ib + 2] += 1;
    // B5: Only invoke FP64 ::atan2 when cur_dr && (wk2 != 0) && (wk3 != 0) (100% 0-ULP!)
    if (cur_dr && (wk2 != 0) && (wk3 != 0)) {
        const double fwd_spd = static_cast<double>(env.n_pack[52 * se + e]);
        const double lat_spd = static_cast<double>(env.n_pack[53 * se + e]);
        const float cur_slip = static_cast<float>(fmin(1.5, fmax(-1.5, ::atan2(lat_spd, ::fabs(fwd_spd) + 1e-4))));
        const float cur_slip_abs = fabsf(cur_slip);
        if ((cur_slip_abs >= 0.30f) && (cur_slip_abs <= 0.84f)) {
            env.k_acc_i32[ib + 3] += 1;
        }
    }

    const int64_t fb = static_cast<int64_t>(e) * 8;
    float min_spd = fminf(env.k_acc_f32[fb + 1], cur_spd);
    float prev_spd = env.k_acc_f32[fb + 3];
    float wdrop = cur_wall ? fmaxf(0.0f, fsub(prev_spd, cur_spd)) : 0.0f;
    float max_wdrop = fmaxf(env.k_acc_f32[fb + 2], wdrop);
    float prev_prog = env.k_acc_f32[fb + 6];

    bool emitted_up2 = (wk0 == 2) && ((base_tick + step_i) > 14);
    bool good_retap = (cur_ps == 2.0f) || ((pre_ps == 2.0f) && ((cur_ps == 3.0f) || (cur_ps == 4.0f)));
    if (emitted_up2 && (!good_retap)) env.k_acc_f32[fb + 7] += 1.0f;

    env.k_acc_f32[fb + 1] = min_spd;
    env.k_acc_f32[fb + 2] = max_wdrop;
    env.k_acc_f32[fb + 3] = cur_spd;
    env.k_acc_f32[fb + 6] = cur_prog;

    if (done_b) {
        env.k_acc_i32[ib + 4] = step_i + 1;
        env.k_acc_i32[ib + 5] = out_i;
        env.k_acc_f32[fb + 0] = race_ms;
        env.k_acc_f32[fb + 4] = cur_prog;
        env.k_acc_f32[fb + 5] = prev_prog;
        if (deactivate_done != 0) env.k_running[e] = 0;
    }
}
#endif

}  // namespace kart_cuda
