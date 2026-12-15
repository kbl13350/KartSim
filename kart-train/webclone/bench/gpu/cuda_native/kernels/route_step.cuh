#pragma once

// Single-responsibility module: Stage E (route_and_check_inline: gate crossings,
// polyline progress, fall/rail/stall rescue, jump repair, follow) and Stage F (solver_fast_tail_inline).

#include "kernels/state_layout.cuh"

namespace kart_cuda {

// ============================================================================
// Stage E: route_and_check_kernel (gate crossings, polyline, rescue, repair, follow)
// ============================================================================
__device__ __forceinline__ bool crosses_tri(
    const float* tri_ptr, int32_t edge_idx, int32_t tri_offset,
    float sx, float sy, float sz, float mx, float my, float mz
) {
    const int32_t base = edge_idx * 18 + tri_offset;
    float p0x = __ldg(&tri_ptr[base + 0]);
    float p0y = __ldg(&tri_ptr[base + 1]);
    float p0z = __ldg(&tri_ptr[base + 2]);
    float p1x = __ldg(&tri_ptr[base + 3]);
    float p1y = __ldg(&tri_ptr[base + 4]);
    float p1z = __ldg(&tri_ptr[base + 5]);
    float p2x = __ldg(&tri_ptr[base + 6]);
    float p2y = __ldg(&tri_ptr[base + 7]);
    float p2z = __ldg(&tri_ptr[base + 8]);

    float eax = fsub(p1x, p0x), eay = fsub(p1y, p0y), eaz = fsub(p1z, p0z);
    float ebx = fsub(p2x, p0x), eby = fsub(p2y, p0y), ebz = fsub(p2z, p0z);
    float px, py, pz;
    cross_client(mx, my, mz, ebx, eby, ebz, px, py, pz);
    float div_val = route_dot(eax, eay, eaz, px, py, pz);
    if ((div_val > -PARALLEL_EPSILON_F32) && (div_val < PARALLEL_EPSILON_F32)) return false;
    float rcp = fdiv(1.0f, div_val);

    float fx = fsub(sx, p0x), fy = fsub(sy, p0y), fz = fsub(sz, p0z);
    float u = fmul(route_dot(fx, fy, fz, px, py, pz), rcp);
    if (!((u >= 0.0f) && (u <= 1.0f))) return false;

    float cx, cy, cz;
    cross_client(fx, fy, fz, eax, eay, eaz, cx, cy, cz);
    float v = fmul(route_dot(mx, my, mz, cx, cy, cz), rcp);
    if (!((v >= 0.0f) && (fadd(u, v) <= 1.0f))) return false;
    float frac = fmul(route_dot(ebx, eby, ebz, cx, cy, cz), rcp);
    return (frac >= 0.0f) && (frac <= 1.0f);
}

__device__ __forceinline__ int32_t gate_crossing(
    const float* tri_ptr, const float* norm_ptr, int32_t edge_idx,
    float prev_x, float prev_y, float prev_z,
    float cur_x, float cur_y, float cur_z
) {
    float mx = fsub(cur_x, prev_x);
    float my = fsub(cur_y, prev_y);
    float mz = fsub(cur_z, prev_z);
    bool hit = crosses_tri(tri_ptr, edge_idx, 0, prev_x, prev_y, prev_z, mx, my, mz);
    if (!hit) {
        hit = crosses_tri(tri_ptr, edge_idx, 9, prev_x, prev_y, prev_z, mx, my, mz);
    }
    if (!hit) return 0;
    float nx = __ldg(&norm_ptr[edge_idx * 3 + 0]);
    float ny = __ldg(&norm_ptr[edge_idx * 3 + 1]);
    float nz = __ldg(&norm_ptr[edge_idx * 3 + 2]);
    return (route_dot(mx, my, mz, nx, ny, nz) >= 0.0f) ? 1 : -1;
}

__device__ __forceinline__ float project_sec_dist(
    float px, float py, float pz, int32_t sec, const RouteView& route
) {
    int32_t f0 = __ldg(&route.frame_start[sec]);
    int32_t f1 = __ldg(&route.frame_start[sec + 1]);
    int32_t nf = f1 - f0;
    if (nf <= 0) return 0.0f;

    int32_t after = nf;
    for (int32_t k = 0; k < nf; ++k) {
        int32_t idx = f0 + k;
        float fpx = __ldg(&route.frame_pos[idx * 3 + 0]);
        float fpy = __ldg(&route.frame_pos[idx * 3 + 1]);
        float fpz = __ldg(&route.frame_pos[idx * 3 + 2]);
        float ffx = __ldg(&route.frame_fwd[idx * 3 + 0]);
        float ffy = __ldg(&route.frame_fwd[idx * 3 + 1]);
        float ffz = __ldg(&route.frame_fwd[idx * 3 + 2]);
        if (route_dot(fsub(px, fpx), fsub(py, fpy), fsub(pz, fpz), ffx, ffy, ffz) < 0.0f) {
            after = k;
            break;
        }
    }
    if (after <= 0) return 0.0f;

    int32_t before_idx = f0 + ((after - 1 > 0) ? (after - 1) : 0);
    int32_t after_idx = f0 + ((after < nf - 1) ? after : (nf - 1));
    float dist_base = __ldg(&route.frame_prefix[before_idx]);

    float bpx = __ldg(&route.frame_pos[before_idx * 3 + 0]);
    float bpy = __ldg(&route.frame_pos[before_idx * 3 + 1]);
    float bpz = __ldg(&route.frame_pos[before_idx * 3 + 2]);
    float bfx = __ldg(&route.frame_fwd[before_idx * 3 + 0]);
    float bfy = __ldg(&route.frame_fwd[before_idx * 3 + 1]);
    float bfz = __ldg(&route.frame_fwd[before_idx * 3 + 2]);
    float apx = __ldg(&route.frame_pos[after_idx * 3 + 0]);
    float apy = __ldg(&route.frame_pos[after_idx * 3 + 1]);
    float apz = __ldg(&route.frame_pos[after_idx * 3 + 2]);

    float rel_x = fsub(px, bpx), rel_y = fsub(py, bpy), rel_z = fsub(pz, bpz);
    float fwd_dot = route_dot(rel_x, rel_y, rel_z, bfx, bfy, bfz);
    float seg_x = fsub(apx, bpx), seg_y = fsub(apy, bpy), seg_z = fsub(apz, bpz);
    float seg_l = route_len(seg_x, seg_y, seg_z);
    float ux, uy, uz;
    route_unit(seg_x, seg_y, seg_z, ux, uy, uz);
    float seg_dot = fmaxf(0.0f, route_dot(rel_x, rel_y, rel_z, ux, uy, uz));

    bool use_seg = (after != nf) && (seg_l > 0.10000000149011612f);
    float total = fadd(dist_base, use_seg ? seg_dot : fwd_dot);
    float slen = __ldg(&route.sec_len[sec]);
    return (total > slen) ? slen : total;
}

// B4: Cold rescue reset (<0.1% path) marked __noinline__ to avoid bloating hot register allocation
static __device__ __noinline__ void apply_fresh_rescue_js(
    int32_t e,
    float rpx, float rpy, float rpz,
    float rfx, float rfy, float rfz,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st
) {
    const int64_t e3 = static_cast<int64_t>(e) * 3;
    const int64_t e4 = static_cast<int64_t>(e) * 4;
    const int64_t e12 = static_cast<int64_t>(e) * 12;
    const int64_t se = static_cast<int64_t>(cfg.stride_env);
    const float* fv = env.fresh_vec;
    const float* fn = env.fresh_num;
    const float* ff = env.fresh_flg;

    // Reset cold VRAM tensors from fresh template
    #pragma unroll
    for (int c = 0; c < 3; ++c) {
        env.avg_n[e3 + c] = fv[42 + c];
        env.sv[e3 + c] = fv[45 + c];
        env.aux[e3 + c] = fv[48 + c];
    }
    uint8_t whm_r = 0u;
    #pragma unroll
    for (int w = 0; w < 4; ++w) {
        env.hit[e4 + w] = fv[18 + w];
        env.delta[e4 + w] = fv[38 + w];
        if (fv[18 + w] > 0.5f) whm_r |= static_cast<uint8_t>(1u << w);
    }
    st.wheel_hit_mask = whm_r;
    st.rescued_any = true;
    st.staged_dirty = true;
    #pragma unroll
    for (int wn = 0; wn < 12; ++wn) {
        env.normals[e12 + wn] = fv[22 + wn];
    }
    env.obstacle[e] = fv[52];
    env.road_factor[e] = fv[54];
    env.rail[e] = fv[55];
    env.rail_id[e] = 0;

    for (int ni = 0; ni < 90; ++ni) {
        env.n_pack[ni * se + e] = fn[ni];
    }
    for (int fi = 0; fi < 34; ++fi) {
        env.f_pack[fi * se + e] = ff[fi];
    }

    // Reset hot register state from fresh template + new section basis
    float brx, bry, brz, bfx, bfy, bfz, bux, buy, buz;
    reset_basis_from_forward(rfx, rfy, rfz, brx, bry, brz, bfx, bfy, bfz, bux, buy, buz);

    st.px = rpx;
    st.py = rpy;
    st.pz = rpz;
    st.has_pos_lo = false;
    st.pos_lo_dirty = true;
    st.vx = fv[3];
    st.vy = fv[4];
    st.vz = fv[5];
    st.has_vel_lo = false;
    st.vel_lo_dirty = true;
    st.ax = fv[6];
    st.ay = fv[7];
    st.az = fv[8];
    st.rx = brx; st.ry = bry; st.rz = brz;
    st.fx = bfx; st.fy = bfy; st.fz = bfz;
    st.ux = bux; st.uy = buy; st.uz = buz;

    st.comp0 = fv[34];
    st.comp1 = fv[35];
    st.comp2 = fv[36];
    st.comp3 = fv[37];
    st.grounded_b = (fv[51] > 0.0f);
    st.surface_code = static_cast<int32_t>(fv[53]);
    st.grav_x = fv[56]; st.grav_y = fv[57]; st.grav_z = fv[58];
    st.snx = fv[59]; st.sny = fv[60]; st.snz = fv[61];
    st.staged_fx = fv[62]; st.staged_fy = fv[63]; st.staged_fz = fv[64];
    st.staged_tx = fv[65]; st.staged_ty = fv[66]; st.staged_tz = fv[67];

    uint64_t fb = 0ULL;
    #pragma unroll
    for (int fi = 0; fi < 34; ++fi) {
        if ((MANAGED_F_MASK >> fi) & 1ULL) {
            if (ff[fi] != 0.0f) fb |= (1ULL << fi);
        }
    }
    set_fbit(fb, 12, false);  // f_pack[12] = 0.0
    st.f_bits = fb;
    st.f_bits_init = ~fb;  // Force full f_pack flush on store_env_state after rescue

    const int64_t now_u32 = static_cast<int64_t>(st.now_ms) & 0xFFFFFFFFLL;
    st.now_i = now_u32;
    st.moto_i = static_cast<int64_t>(fn[26]) & 0xFFFFFFFFLL;

    st.n0_trig_timer = fn[0];
    st.n1_gauge_elapsed = fn[1];
    st.n2_pending = fn[2];
    st.n3_committed = fn[3];
    st.n6_tg_chg = fn[6];
    st.n7_inst_gauge = fn[7];
    st.n9_inst_a = fn[9];
    st.n10_inst_cd_a = fn[10];
    st.n11_rr_init = fn[11];
    st.n12_rr_rem = fn[12];
    st.n13_refill_a = fn[13];
    st.n15_wall_a = fn[15];
    st.n16_crash_a = fn[16];
    st.n17_crash_n = fn[17];
    // JS synchronizeClock(now) syncs vehicle clock (now_i) only; runtime.numbers[19] stays fn[19] (0.0f)
    st.n19_now_f = fn[19];
    st.n21_last_pending = fn[21];
    st.n22_rev_acc = fn[22];
    st.n23_steer_env = fn[23];
    st.n24_steer_angle = fn[24];
    st.n25_tire_trans = fn[25];
    st.n26_moto_ts_f = fn[26];
    st.n27_moto_torque = fn[27];
    st.n28_trig_raw = fn[28];
    st.n29_road_trans = fn[29];
    st.n30_drift_decay = fn[30];
    st.n31_tire_env = fn[31];
    st.n32_tire_env_rate = fn[32];
    st.n33_b44 = fn[33];
    st.n34_b50 = fn[34];
    st.n35_ps = fn[35];
    st.n36_state_rem = fn[36];
    st.n37_dual_mode = fn[37];
    st.n38_dual_state = fn[38];
    st.n40_live_accel = fn[40];
    st.n41_live_drag = fn[41];
    st.n44_g_div = fn[44];
    st.n50_anim_slot = fn[50];
    st.n52_speed_fwd = fn[52];
    st.n53_speed_right = fn[53];
    st.n54_speed_up = fn[54];
    st.n55_speed_body = fn[55];
    st.n57_cached_kmh = fn[57];
    st.n58_shock = fn[58];
    st.n59_strength = fn[59];
    st.n60_audio = fn[60];
    st.n61_steer_gain = fn[61];
    st.n62_cooldown_rc = fn[62];
    st.n63_motion_mode = fn[63];
    st.n65_rail_delay = fn[65];
    st.n76_low_time = fn[76];
    st.n77_high_time = fn[77];
    st.n79_b6c = fn[79];
    st.n84_dual_rem = fn[84];

    st.hk_bits = 0u;
    st.acc_bits = 0u;
    st.fwd_src = 0;
    st.rev_src = 0;
    st.raw_st = 0;
    st.marker = 0;
    st.press_cnt = 0;
    const int64_t sl_base = static_cast<int64_t>(e) * cfg.slot_cap;
    for (int32_t si = 0; si < cfg.slot_cap; ++si) {
        env.speed_slots[sl_base + si] = -1;
        env.slot_dis[sl_base + si] = 0;
    }
    st.nitro = 0;
    env.team_q_len[e] = 0;
    env.team_win_end[e] = 0.0;
    st.charger_exp = 0.0;
    st.drift_time = 0.0f;
    st.drift_dir = 0;
    env.anim_state[e] = 0;
    env.anim_entered[e] = 0.0;
    env.anim_override[e] = 0.0;
    env.anim_last_ps[e] = 0.0f;
    env.low_spd_at[e] = 0.0;
}

// B4: Cold backward-route-jump repair (<0.01% path) marked __noinline__ to keep hot loop lean
static __device__ __noinline__ void repair_backward_route_jump(
    const RouteView& route,
    float prev_x, float prev_y, float prev_z,
    float cur_x, float cur_y, float cur_z,
    int32_t before_sec, int32_t before_lap,
    float before_local, float before_comp, float before_dist,
    int32_t& sec_idx, int32_t& lap,
    float& comp, float& local, float& dist
) {
    int32_t f0_b = __ldg(&route.frame_start[before_sec]);
    int32_t f1_b = __ldg(&route.frame_start[before_sec + 1]);
    int32_t nf_b = f1_b - f0_b;
    bool sampled = false;
    float dir_x = 0.0f, dir_y = 0.0f, dir_z = 0.0f;
    for (int32_t bi = 0; bi + 1 < nf_b; ++bi) {
        float p0_d = __ldg(&route.frame_prefix[f0_b + bi]);
        float p1_d = __ldg(&route.frame_prefix[f0_b + bi + 1]);
        if ((before_local >= p0_d) && (before_local <= p1_d)) {
            float seg_len = fsub(p1_d, p0_d);
            float fr = (seg_len > 0.0f) ? fdiv(fsub(before_local, p0_d), seg_len) : 0.0f;
            int32_t b0_3 = (f0_b + bi) * 3;
            int32_t b1_3 = (f0_b + bi + 1) * 3;
            float c_fx = __ldg(&route.frame_fwd[b0_3 + 0]);
            float c_fy = __ldg(&route.frame_fwd[b0_3 + 1]);
            float c_fz = __ldg(&route.frame_fwd[b0_3 + 2]);
            float n_fx = __ldg(&route.frame_fwd[b1_3 + 0]);
            float n_fy = __ldg(&route.frame_fwd[b1_3 + 1]);
            float n_fz = __ldg(&route.frame_fwd[b1_3 + 2]);
            dir_x = fadd(c_fx, fmul(fsub(n_fx, c_fx), fr));
            dir_y = fadd(c_fy, fmul(fsub(n_fy, c_fy), fr));
            dir_z = fadd(c_fz, fmul(fsub(n_fz, c_fz), fr));
            sampled = true;
            break;
        }
    }
    if (sampled) {
        double dx_m = static_cast<double>(cur_x) - static_cast<double>(prev_x);
        double dy_m = static_cast<double>(cur_y) - static_cast<double>(prev_y);
        double dz_m = static_cast<double>(cur_z) - static_cast<double>(prev_z);
        // Preserve the existing FP64 distance expression; only make sqrt's rounding explicit.
        // 0-ULP guard: keep the original FP64 expression/order; RN round sqrt only.
        double moved = __dsqrt_rn(dx_m * dx_m + dy_m * dy_m + dz_m * dz_m);
        double along = dx_m * static_cast<double>(dir_x) + dy_m * static_cast<double>(dir_y) + dz_m * static_cast<double>(dir_z);
        double lost = static_cast<double>(before_dist) - static_cast<double>(dist);
        if ((lost > 20.0) && (lost > moved + 5.0) && (along > 0.0)) {
            double bs_len = static_cast<double>(__ldg(&route.sec_len[before_sec]));
            float rep_loc = static_cast<float>(fmin(bs_len, static_cast<double>(before_local) + along));
            float rep_dist = static_cast<float>(static_cast<double>(before_comp) + static_cast<double>(rep_loc));
            sec_idx = before_sec;
            lap = before_lap;
            comp = before_comp;
            local = rep_loc;
            dist = rep_dist;
        }
    }
}

__device__ __forceinline__ void route_and_check_inline(
    int32_t e,
    const RouteView& route,
    const SimConfig& cfg,
    const SceneView& scene,
    const EnvView& env,
    KartRegState& st
) {
    const int64_t e3 = static_cast<int64_t>(e) * 3;
    const float prev_x = st.last_px, prev_y = st.last_py, prev_z = st.last_pz;
    const float cur_x = st.has_pos_lo ? static_cast<float>(static_cast<double>(st.px) + env.pos_lo[e3 + 0]) : st.px;
    const float cur_y = st.has_pos_lo ? static_cast<float>(static_cast<double>(st.py) + env.pos_lo[e3 + 1]) : st.py;
    const float cur_z = st.has_pos_lo ? static_cast<float>(static_cast<double>(st.pz) + env.pos_lo[e3 + 2]) : st.pz;

    const int32_t before_sec = st.route_sec;
    const int32_t before_lap = st.route_lap;
    const float before_local = st.route_local;
    const float before_comp = st.route_comp;
    const float before_dist = st.route_dist;
    auto* warp = (scene.has_obstacles != 0u && scene.obstacles_scene.has_warpnext != 0 &&
                  env.has_obstacles != 0u && env.obstacles_env.warp_states)
        ? &const_cast<EnvView&>(env).obstacles_env.warp_states[e] : nullptr;

    int32_t sec_idx = before_sec;
    int32_t lap = before_lap;
    float comp = before_comp;
    bool moved_fwd = false;
    const int32_t max_trans = route.n_sections * 2;

    // 1. Forward gate transitions
    for (int32_t trans = 0; trans <= max_trans; ++trans) {
        int32_t es = __ldg(&route.out_start[sec_idx]);
        int32_t ee = __ldg(&route.out_start[sec_idx + 1]);
        bool crossed = false;
        bool self_loop = false;
        for (int32_t edge_id = es; edge_id < ee; ++edge_id) {
            bool cr = (gate_crossing(route.out_tri, route.out_norm, edge_id, prev_x, prev_y, prev_z, cur_x, cur_y, cur_z) > 0);
            int32_t to_sec = __ldg(&route.out_to[edge_id]);
            if (!cr) {
                int32_t fs = __ldg(&route.out_start[to_sec]);
                int32_t fe = __ldg(&route.out_start[to_sec + 1]);
                for (int32_t fid = fs; fid < fe; ++fid) {
                    int32_t fto = __ldg(&route.out_to[fid]);
                    if (fto != sec_idx) {
                        if (gate_crossing(route.out_tri, route.out_norm, fid, prev_x, prev_y, prev_z, cur_x, cur_y, cur_z) > 0) {
                            cr = true;
                            break;
                        }
                    }
                }
            }
            if (cr) {
                if (warp && sec_idx >= 0 && sec_idx < route.n_sections &&
                    scene.obstacles_scene.rail_sections[sec_idx].surface_kind == kart_gpu::obstacles::KART_ROUTE_SURF_WARPNEXT) {
                    kart_gpu::obstacles::obs_warp_enter(scene.obstacles_scene, *warp, sec_idx);
                    if (warp->phase == 6) {
                        st.px = kart_gpu::obstacles::obs_to_f32(warp->dest_pos[0]);
                        st.py = kart_gpu::obstacles::obs_to_f32(warp->dest_pos[1]);
                        st.pz = kart_gpu::obstacles::obs_to_f32(warp->dest_pos[2]);
                        st.fx = kart_gpu::obstacles::obs_to_f32(warp->dest_fwd[0]);
                        st.fy = kart_gpu::obstacles::obs_to_f32(warp->dest_fwd[1]);
                        st.fz = kart_gpu::obstacles::obs_to_f32(warp->dest_fwd[2]);
                        st.ux = kart_gpu::obstacles::obs_to_f32(warp->dest_up[0]);
                        st.uy = kart_gpu::obstacles::obs_to_f32(warp->dest_up[1]);
                        st.uz = kart_gpu::obstacles::obs_to_f32(warp->dest_up[2]);
                        st.pos_lo_dirty = true;
                        st.has_pos_lo = false;
                        st.route_sec = warp->dest_section;
                        st.route_local = 0.0f;
                        st.route_comp = fadd(comp, __ldg(&route.sec_len[sec_idx]));
                        st.route_dist = st.route_comp;
                    }
                }
                comp = fadd(comp, __ldg(&route.sec_len[sec_idx]));
                bool is_fin = (__ldg(&route.out_final[edge_id]) != 0);
                bool inc_lap = (to_sec == route.first_sec) || (is_fin && (route.lap_target >= 0) && (before_lap == route.lap_target));
                if (inc_lap) lap += 1;
                self_loop = (to_sec == sec_idx);
                sec_idx = to_sec;
                moved_fwd = true;
                crossed = true;
                break;
            }
        }
        if ((!crossed) || self_loop) break;
    }

    // 2. Reverse gate transitions
    if (!moved_fwd) {
        for (int32_t trans = 0; trans <= max_trans; ++trans) {
            int32_t es = __ldg(&route.in_start[sec_idx]);
            int32_t ee = __ldg(&route.in_start[sec_idx + 1]);
            bool crossed = false;
            bool self_loop = false;
            for (int32_t edge_id = es; edge_id < ee; ++edge_id) {
                if (gate_crossing(route.in_tri, route.in_norm, edge_id, prev_x, prev_y, prev_z, cur_x, cur_y, cur_z) < 0) {
                    int32_t from_sec = __ldg(&route.in_from[edge_id]);
                    comp = fsub(comp, __ldg(&route.sec_len[from_sec]));
                    if (sec_idx == route.first_sec) {
                        lap = (lap > 0) ? (lap - 1) : 0;
                    }
                    self_loop = (sec_idx == from_sec);
                    sec_idx = from_sec;
                    crossed = true;
                    break;
                }
            }
            if ((!crossed) || self_loop) break;
        }
    }

    // 3. Project onto active section polyline
    float local = project_sec_dist(cur_x, cur_y, cur_z, sec_idx, route);
    float dist = fadd(comp, local);

    const bool fairy_warped = warp && warp->active != 0 && warp->phase == 6;
    st.last_px = fairy_warped ? st.px : cur_x;
    st.last_py = fairy_warped ? st.py : cur_y;
    st.last_pz = fairy_warped ? st.pz : cur_z;

    // 4. Termination & Rescue checks
    int32_t ended = 0;
    bool rescued_now = false;
    if (lap > cfg.env_laps) {
        ended = 1;
        st.race_ms = static_cast<float>(st.now_ms - st.start_at);
    }

    bool still = (ended == 0);
    if ((!cfg.js_parity) && still) {
        if (get_fbit(st.f_bits, 30)) {
            set_fbit(st.f_bits, 30, false);
            ended = 3;
            still = false;
        }
    }

    bool fall_y = still && (cur_y < -5.0f);
    bool rail_req = false;
    if (cfg.js_parity && still && (!fall_y)) {
        if (get_fbit(st.f_bits, 27)) {
            set_fbit(st.f_bits, 27, false);
            rail_req = true;
        }
    }
    bool do_rescue = fall_y || rail_req;

    if (still && (!do_rescue)) {
        bool pos_ok = (cur_x == cur_x) && (cur_y == cur_y) && (cur_z == cur_z) &&
                      (fabsf(cur_x) < 1e30f) && (fabsf(cur_y) < 1e30f) && (fabsf(cur_z) < 1e30f);
        if (!pos_ok) {
            ended = 2;
        } else if (cfg.js_parity) {
            if (get_fbit(st.f_bits, 30)) {
                set_fbit(st.f_bits, 30, false);
                ended = 3;
            } else {
                bool h_up = ((st.hk_bits >> 0) & 1u) != 0u;
                bool h_dn = ((st.hk_bits >> 1) & 1u) != 0u;
                double vx_d = static_cast<double>(st.vx);
                double vy_d = static_cast<double>(st.vy);
                double vz_d = static_cast<double>(st.vz);
                bool low_thr = (h_up || h_dn) && ((vx_d * vx_d + vy_d * vy_d + vz_d * vz_d) <= 1.0);
                double ls_at = env.low_spd_at[e];
                if (!low_thr) {
                    ls_at = 0.0;
                } else if (ls_at == 0.0) {
                    ls_at = st.now_ms;
                } else if ((st.now_ms - ls_at) > 2000.0) {
                    ls_at = 0.0;
                    do_rescue = true;
                }
                env.low_spd_at[e] = ls_at;
            }
        }
    }

    if (do_rescue) {
        int32_t f0_r = __ldg(&route.frame_start[sec_idx]);
        int32_t f1_r = __ldg(&route.frame_start[sec_idx + 1]);
        if (!(f1_r > f0_r)) {
            ended = 2;
        } else {
            rescued_now = true;
            float rpx = __ldg(&route.frame_pos[f0_r * 3 + 0]);
            float rpy = __ldg(&route.frame_pos[f0_r * 3 + 1]);
            float rpz = __ldg(&route.frame_pos[f0_r * 3 + 2]);
            float rfx = __ldg(&route.frame_fwd[f0_r * 3 + 0]);
            float rfy = __ldg(&route.frame_fwd[f0_r * 3 + 1]);
            float rfz = __ldg(&route.frame_fwd[f0_r * 3 + 2]);

            if (cfg.js_parity) {
                apply_fresh_rescue_js(e, rpx, rpy, rpz, rfx, rfy, rfz, cfg, env, st);
                local = 0.0f;
            } else {
                double fh = ::hypot(static_cast<double>(rfx), static_cast<double>(rfz));
                if (fh == 0.0) fh = 1.0;
                float ufx = static_cast<float>(static_cast<double>(rfx) / fh);
                float ufz = static_cast<float>(static_cast<double>(rfz) / fh);
                st.px = rpx;
                st.py = rpy;
                st.pz = rpz;
                st.has_pos_lo = false;
                st.pos_lo_dirty = true;
                st.vx = 0.0f; st.vy = 0.0f; st.vz = 0.0f;
                st.has_vel_lo = false;
                st.vel_lo_dirty = true;
                st.ax = 0.0f; st.ay = 0.0f; st.az = 0.0f;
                st.fx = ufx; st.fy = 0.0f; st.fz = ufz;
                st.ux = 0.0f; st.uy = 1.0f; st.uz = 0.0f;
                st.rx = ufz; st.ry = 0.0f; st.rz = fsub(0.0f, ufx);
                local = project_sec_dist(rpx, rpy, rpz, sec_idx, route);
                dist = fadd(comp, local);
            }

            st.last_px = rpx;
            st.last_py = rpy;
            st.last_pz = rpz;
            int32_t resc_cnt = env.rescues[e] + 1;
            env.rescues[e] = resc_cnt;
            st.dec_rescued += 1;
            if (!cfg.js_parity) {
                env.rescue_grace[e] = 3;
                if (resc_cnt >= RESCUE_LIMIT) ended = 2;
            }
        }
    }

    // 5. repairBackwardRouteJump
    if (cfg.js_parity && (ended == 0) && (!rescued_now) &&
        (lap == before_lap) && ((static_cast<double>(before_dist) - static_cast<double>(dist)) > 20.0)) {
        repair_backward_route_jump(
            route, prev_x, prev_y, prev_z, cur_x, cur_y, cur_z,
            before_sec, before_lap, before_local, before_comp, before_dist,
            sec_idx, lap, comp, local, dist
        );
    }

    st.route_sec = sec_idx;
    st.route_lap = lap;
    st.route_local = local;
    st.route_comp = comp;
    st.route_dist = dist;
    if (warp && warp->active != 0 && warp->phase == 6) {
        st.route_sec = warp->dest_section;
        st.route_local = 0.0f;
        st.route_comp = comp;
        st.route_dist = comp;
    }
    if (warp && warp->pending_rail_landing != 0 && env.obstacles_env.rail_states) {
        auto& rail = const_cast<EnvView&>(env).obstacles_env.rail_states[e];
        if (kart_gpu::obstacles::obs_complete_warp_next_rail_landing(scene.obstacles_scene, *warp, rail)) {
            st.route_sec = rail.route_section;
            st.route_local = static_cast<float>(rail.route_distance);
        }
    }
    if (warp && warp->active != 0) {
        warp->elapsed_ms = __fadd_rn(warp->elapsed_ms, cfg.tick_ms);
        if (warp->phase == 1 && warp->elapsed_ms >= 500.0f) warp->phase = 2;
        else if (warp->phase == 2 && warp->elapsed_ms >= 2500.0f) warp->phase = 3;
        else if (warp->phase == 3 && warp->elapsed_ms >= 3000.0f) {
            warp->phase = 4;
            kart_gpu::obstacles::RailEnvStateABI& rail = const_cast<EnvView&>(env).obstacles_env.rail_states[e];
            kart_gpu::obstacles::ObstacleKartStateABI kart{};
            kart.pos[0] = st.px; kart.pos[1] = st.py; kart.pos[2] = st.pz;
            kart.forward[0] = st.fx; kart.forward[1] = st.fy; kart.forward[2] = st.fz;
            kart.up[0] = st.ux; kart.up[1] = st.uy; kart.up[2] = st.uz;
            kart.vel[0] = st.vx; kart.vel[1] = st.vy; kart.vel[2] = st.vz;
            kart.ang_vel[0] = st.ax; kart.ang_vel[1] = st.ay; kart.ang_vel[2] = st.az;
            kart_gpu::obstacles::obs_warp_teleport(scene.obstacles_scene, *warp, rail, kart, true);
            st.px = static_cast<float>(kart.pos[0]); st.py = static_cast<float>(kart.pos[1]); st.pz = static_cast<float>(kart.pos[2]);
            st.last_px = st.px; st.last_py = st.py; st.last_pz = st.pz;
            st.fx = static_cast<float>(kart.forward[0]); st.fy = static_cast<float>(kart.forward[1]); st.fz = static_cast<float>(kart.forward[2]);
            st.ux = static_cast<float>(kart.up[0]); st.uy = static_cast<float>(kart.up[1]); st.uz = static_cast<float>(kart.up[2]);
            st.vx = st.vy = st.vz = 0.0f; st.ax = st.ay = st.az = 0.0f;
            st.route_sec = rail.route_section; st.route_local = static_cast<float>(rail.route_distance);
        } else if (warp->phase == 4 && warp->elapsed_ms >= 4375.0f) {
            warp->active = 0; warp->phase = 0; warp->blocks_driving = 0; warp->warp_presentation_active = 0;
            warp->warp_press_protected = 0;
        } else if (warp->phase == 6 && scene.obstacles_scene.warp_config->out_type == 1 &&
                   warp->elapsed_ms > scene.obstacles_scene.warp_config->out_time) {
            warp->active = 0; warp->phase = 0;
        }
        warp->blocks_driving = kart_gpu::obstacles::obs_warp_blocks_driving(*warp);
    }

    // 6. follow()
    if (sec_idx != st.rl_sec) {
        const int32_t old_rl = st.rl_sec;
        double rl_base = st.rl_base;
        if (route.has_branch) {
            bool fwd_hit = false;
            int32_t bs0 = __ldg(&route.branch_start[old_rl]);
            int32_t be0 = __ldg(&route.branch_start[old_rl + 1]);
            for (int32_t bi = bs0; bi < be0; ++bi) {
                if (__ldg(&route.branch_exits[bi]) == sec_idx) {
                    fwd_hit = true;
                    break;
                }
            }
            if (fwd_hit) {
                rl_base += __ldg(&route.progress_metres[old_rl]);
            } else {
                bool bwd_hit = false;
                int32_t bs1 = __ldg(&route.branch_start[sec_idx]);
                int32_t be1 = __ldg(&route.branch_start[sec_idx + 1]);
                for (int32_t bi = bs1; bi < be1; ++bi) {
                    if (__ldg(&route.branch_exits[bi]) == old_rl) {
                        bwd_hit = true;
                        break;
                    }
                }
                if (bwd_hit) {
                    rl_base -= __ldg(&route.progress_metres[sec_idx]);
                }
            }
        } else {
            if (__ldg(&route.next_sec[old_rl]) == sec_idx) {
                rl_base += __ldg(&route.chord[old_rl]);
            } else if (__ldg(&route.next_sec[sec_idx]) == old_rl) {
                rl_base -= __ldg(&route.chord[sec_idx]);
            }
        }

        int32_t pref = __ldg(&route.shortcut_pref[old_rl]);
        if (pref >= 0) {
            atomicAdd(&env.shortcut_choices[old_rl], 1);
            if (pref == sec_idx) atomicAdd(&env.shortcut_entries[old_rl], 1);
            int32_t base_lap = env.shortcut_base_lap[e];
            int32_t rel_lap = lap - base_lap + 2;
            if ((rel_lap >= 0) && (rel_lap < 62)) {
                int64_t aw_idx = static_cast<int64_t>(e) * route.n_sections + old_rl;
                int64_t aw_mask = env.shortcut_awarded[aw_idx];
                int64_t bit = 1LL << static_cast<int64_t>(rel_lap);
                if ((aw_mask & bit) == 0LL) {
                    env.shortcut_awarded[aw_idx] = aw_mask | bit;
                    double delta_sc = (pref == sec_idx)
                        ? (REWARD_PER_M * cfg.shortcut_reward)
                        : (-REWARD_PER_M * cfg.shortcut_penalty);
                    env.shortcut_bonus[e] += delta_sc;
                }
            }
        }
        st.rl_base = rl_base;
        st.rl_sec = sec_idx;
    }

    if (ended != 0) {
        st.ended = ended;
        st.act_active = 0;
    }
}

// ============================================================================
// Stage F: solver_fast_tail_kernel (exact steps / wall_flag / prev_act update)
// ============================================================================
__device__ __forceinline__ void solver_fast_tail_inline(
    int32_t e,
    const EnvView& env,
    const KartRegState& st
) {
    env.steps[e] += 1;
    env.wall_flag[e] = (st.dec_wall != 0) ? 1 : 0;

    const int64_t p_off = static_cast<int64_t>(e) * 5;
    float prev0 = env.prev_act[p_off + 0];
    int32_t steer = dec_steer(st.dec_bits);
    int32_t accel = dec_accel(st.dec_bits);
    float st_normal = (steer == 1) ? -1.0f : ((steer == 2) ? 1.0f : 0.0f);
    float st_both = (prev0 == 1.0f) ? -2.0f : ((fabsf(prev0) == 2.0f) ? prev0 : 2.0f);
    env.prev_act[p_off + 0] = (steer != 3) ? st_normal : st_both;
    env.prev_act[p_off + 1] = (accel == 1) ? 1.0f : ((accel == 2) ? -1.0f : 0.0f);
    env.prev_act[p_off + 2] = static_cast<float>(dec_drift(st.dec_bits));
    env.prev_act[p_off + 3] = static_cast<float>(dec_boost(st.dec_bits));
    env.prev_act[p_off + 4] = static_cast<float>(dec_exceed(st.dec_bits));
}

}  // namespace kart_cuda
