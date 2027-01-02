#pragma once

// Single-responsibility module: Pure-FP32 V22 12-ray 2D Amanatides-Woo DDA
// raycaster and warp-cooperative 122-d fused observation assembler __global__ kernels.

#include "kernels/state_layout.cuh"

namespace kart_cuda {

// ============================================================================
// B7 / V22.6: Native CUDA Pure-FP32 V22 12-Ray 2D Amanatides-Woo DDA
// + Single-Kernel Warp-Cooperative Fused 122-d Observation Assembler
// Handles StaticTrackSurface's Math.trunc(w * 0.25) 8m zero-cell seam (-4, +4) -> cell 0!
// ============================================================================
static __device__ __forceinline__ float dda_trunc_exit_bound(int32_t c, int32_t step) {
    if (step > 0) {
        return static_cast<float>((c >= 0) ? ((c + 1) * 4) : (c * 4));
    }
    return static_cast<float>((c > 0) ? (c * 4) : ((c - 1) * 4));
}

static __device__ __forceinline__ float trace_v22_ray_fp32_inline(
    const SceneView& scene,
    const float ox, const float oy, const float oz,
    const float dx, const float dy, const float dz,
    const float range
) {
    if (!(isfinite(ox) && isfinite(oy) && isfinite(oz) &&
          isfinite(dx) && isfinite(dy) && isfinite(dz) &&
          isfinite(range) && (range > 0.0f) &&
          (fabsf(ox) < 1e20f) && (fabsf(oy) < 1e20f) && (fabsf(oz) < 1e20f))) {
        return 1.0f;
    }

    const float mx = dx * range;
    const float my = dy * range;
    const float mz = dz * range;
    const float ou = -oz;
    const float mu = -mz;

    int32_t cx = static_cast<int32_t>(ox * 0.25f);
    int32_t cy = static_cast<int32_t>(ou * 0.25f);
    const int32_t end_cx = static_cast<int32_t>((ox + mx) * 0.25f);
    const int32_t end_cy = static_cast<int32_t>((ou + mu) * 0.25f);

    const int32_t step_x = (mx > 1e-12f) ? 1 : ((mx < -1e-12f) ? -1 : 0);
    const int32_t step_y = (mu > 1e-12f) ? 1 : ((mu < -1e-12f) ? -1 : 0);
    const float inv_mx = (step_x != 0) ? (1.0f / mx) : 0.0f;
    const float inv_mu = (step_y != 0) ? (1.0f / mu) : 0.0f;

    float t_max_x = (step_x != 0) ? ((dda_trunc_exit_bound(cx, step_x) - ox) * inv_mx) : 2.0f;
    float t_max_y = (step_y != 0) ? ((dda_trunc_exit_bound(cy, step_y) - ou) * inv_mu) : 2.0f;

    int32_t dx_cells = end_cx - cx;
    if (dx_cells < 0) dx_cells = -dx_cells;
    int32_t dy_cells = end_cy - cy;
    if (dy_cells < 0) dy_cells = -dy_cells;
    int32_t max_steps = dx_cells + dy_cells + 2;
    if (max_steps > 512) max_steps = 512;

    float best = 1.0f;
    float t_cur = 0.0f;
    const bool horiz_only = (my == 0.0f);
    const float h_min_y = oy - 0.02f;
    const float h_max_y = oy + 0.02f;

    for (int32_t iter = 0; iter < max_steps; ++iter) {
        const float t_next = fminf(t_max_x, t_max_y);
        if ((cx >= scene.gx0) && (cx < scene.gx0 + scene.gw) &&
            (cy >= scene.gy0) && (cy < scene.gy0 + scene.gh)) {
            const float t_cell_end = fminf(1.0f, t_next);
            float ray_min_y = h_min_y;
            float ray_max_y = h_max_y;
            if (!horiz_only) {
                const float y0_c = oy + my * t_cur;
                const float y1_c = oy + my * t_cell_end;
                ray_min_y = fminf(y0_c, y1_c) - 0.02f;
                ray_max_y = fmaxf(y0_c, y1_c) + 0.02f;
            }

            const int32_t cell = (cy - scene.gy0) * scene.gw + (cx - scene.gx0);
            const float c_min_y = __ldg(&scene.cell_min_y[cell]);
            const float c_max_y = __ldg(&scene.cell_max_y[cell]);
            if ((c_max_y >= ray_min_y) && (c_min_y <= ray_max_y)) {
                const int32_t start = __ldg(&scene.grid_off[cell]);
                const int32_t end = __ldg(&scene.grid_off[cell + 1]);
                for (int32_t s = start; s < end; ++s) {
                    const int32_t tri = __ldg(&scene.grid_items[s]);
                    const float4 f1 = __ldg(&scene.tri_f4_1[tri]);  // {abx, aby, abz, miny}
                    const float4 f2 = __ldg(&scene.tri_f4_2[tri]);  // {acx, acy, acz, maxy}
                    if ((f2.w < ray_min_y) || (f1.w > ray_max_y)) continue;

                    const float px = my * f2.z - mz * f2.y;
                    const float py = mz * f2.x - mx * f2.z;
                    const float pz = mx * f2.y - my * f2.x;
                    const float det = ray_dot(scene.physics_version, f1.x, f1.y, f1.z, px, py, pz);
                    if (static_ray_parallel(scene.physics_version, det)) continue;

                    const float inv = 1.0f / det;
                    const float4 f0 = __ldg(&scene.tri_f4_0[tri]);  // {ax, ay, az, ny}
                    const float sx = ox - f0.x;
                    const float sy = oy - f0.y;
                    const float sz = oz - f0.z;
                    const float u = ray_dot(scene.physics_version, sx, sy, sz, px, py, pz) * inv;
                    if ((u < 0.0f) || (u > 1.0f)) continue;

                    const float cx2 = sy * f1.z - sz * f1.y;
                    const float cy2 = sz * f1.x - sx * f1.z;
                    const float cz2 = sx * f1.y - sy * f1.x;
                    const float v = ray_dot(scene.physics_version, mx, my, mz, cx2, cy2, cz2) * inv;
                    if ((v < 0.0f) || (u + v > 1.0f)) continue;

                    const float t = ray_dot(scene.physics_version, f2.x, f2.y, f2.z, cx2, cy2, cz2) * inv;
                    if ((t >= 0.0f) && (t < best)) {
                        best = t;
                    }
                }
            }
        }

        // Independent per-ray early exit once next cell entry >= closest hit or > 1.0
        if ((t_next >= best) || (t_next > 1.0f)) break;

        t_cur = t_next;
        if (t_max_x < t_max_y) {
            cx += step_x;
            t_max_x = (dda_trunc_exit_bound(cx, step_x) - ox) * inv_mx;
        } else if (t_max_y < t_max_x) {
            cy += step_y;
            t_max_y = (dda_trunc_exit_bound(cy, step_y) - ou) * inv_mu;
        } else {
            if ((step_x == 0) && (step_y == 0)) break;
            if (step_x != 0) {
                cx += step_x;
                t_max_x = (dda_trunc_exit_bound(cx, step_x) - ox) * inv_mx;
            }
            if (step_y != 0) {
                cy += step_y;
                t_max_y = (dda_trunc_exit_bound(cy, step_y) - ou) * inv_mu;
            }
        }
    }

    return best;
}

__global__ __launch_bounds__(256, 2) void query_v22_rays_fp32_kernel(
    const SceneView scene,
    const float* __restrict__ origins,  // [B, 12, 3]
    const float* __restrict__ dirs,     // [B, 12, 3] unit directions
    const float* __restrict__ ranges,   // [12]
    float* __restrict__ out_frac,       // [B, 12]
    const int32_t* __restrict__ env_mask,  // optional [B] i32 (0 -> early exit, zero HBM write!)
    const int32_t num_envs
) {
    const int32_t tid = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    const int32_t total = num_envs * 12;
    if (tid >= total) return;

    const int32_t env_id = tid / 12;
    if ((env_mask != nullptr) && (env_mask[env_id] == 0)) return;

    const int32_t r = tid - env_id * 12;
    const int64_t o3 = static_cast<int64_t>(tid) * 3;
    const float ox = origins[o3 + 0];
    const float oy = origins[o3 + 1];
    const float oz = origins[o3 + 2];
    const float dx = dirs[o3 + 0];
    const float dy = dirs[o3 + 1];
    const float dz = dirs[o3 + 2];
    const float range = __ldg(&ranges[r]);

    out_frac[tid] = trace_v22_ray_fp32_inline(scene, ox, oy, oz, dx, dy, dz, range);
}

static __device__ __forceinline__ float v22_clamp_finite(float x, float lo, float hi) {
    const bool ok = (x == x) && (fabsf(x) < 1e20f);
    const float clamped = fminf(hi, fmaxf(lo, x));
    return ok ? clamped : 0.0f;
}

static __device__ __forceinline__ void sample_v22_lut_pos_fwd_inline(
    const float s_wrap,
    const float lap_len,
    const float n_bins_f,
    const int32_t n_bins_max,
    const float* __restrict__ lut_pos,
    const float* __restrict__ lut_fwd,
    float& wx, float& wy, float& wz,
    float& tx, float& tz
) {
    const float u = (s_wrap / lap_len) * n_bins_f;
    int32_t idx0 = static_cast<int32_t>(floorf(u));
    if (idx0 < 0) idx0 = 0;
    if (idx0 > n_bins_max) idx0 = n_bins_max;
    const float frac = fminf(1.0f, fmaxf(0.0f, u - static_cast<float>(idx0)));
    const int32_t idx1 = idx0 + 1;

    const int64_t i0 = static_cast<int64_t>(idx0) * 3;
    const int64_t i1 = static_cast<int64_t>(idx1) * 3;
    const float px0 = __ldg(&lut_pos[i0 + 0]);
    const float py0 = __ldg(&lut_pos[i0 + 1]);
    const float pz0 = __ldg(&lut_pos[i0 + 2]);
    const float px1 = __ldg(&lut_pos[i1 + 0]);
    const float py1 = __ldg(&lut_pos[i1 + 1]);
    const float pz1 = __ldg(&lut_pos[i1 + 2]);

    const float fx0 = __ldg(&lut_fwd[i0 + 0]);
    const float fz0 = __ldg(&lut_fwd[i0 + 2]);
    const float fx1 = __ldg(&lut_fwd[i1 + 0]);
    const float fz1 = __ldg(&lut_fwd[i1 + 2]);

    wx = px0 + (px1 - px0) * frac;
    wy = py0 + (py1 - py0) * frac;
    wz = pz0 + (pz1 - pz0) * frac;
    const float tx_raw = fx0 + (fx1 - fx0) * frac;
    const float tz_raw = fz0 + (fz1 - fz0) * frac;
    // Observation-space FP32 normalization; explicit RN intrinsics preserve the FP32 path.
    const float th = fsqrt(fadd(fmul(tx_raw, tx_raw), fmul(tz_raw, tz_raw)));
    if (th > 1e-6f) {
        tx = tx_raw / th;
        tz = tz_raw / th;
    } else {
        tx = 0.0f;
        tz = 1.0f;
    }
}

// ============================================================================
// V22.6 Single-Kernel Warp-Cooperative Fused 122-d Observation Assembler
// 16 threads / env (half-warp):
//   - Lanes 0..11 trace all 12 rays (7 wall + 5 curb) directly into out_obs (ZERO _ray_* HBM!)
//   - Half-warp __shfl_xor_sync reduces min_wall across lanes 0..6
//   - Lanes 0..11 sample all 12 lookahead centerline waypoints concurrently
//   - Lane 0 assembles remaining 62 scalar features + updates prev_slip[e]
//   - env_mask[e] == 0 exits immediately across all 16 lanes (ZERO HBM write!)
// ============================================================================
__global__ __launch_bounds__(256, 2) void v22_fused_obs_122_kernel(
    const SceneView scene,
    const SimConfig cfg,
    const EnvView env,
    const int32_t* __restrict__ held_3,
    const float* __restrict__ prev_act_6,
    const int32_t* __restrict__ airborne_ticks,
    float* __restrict__ prev_slip,
    const float* __restrict__ lut_pos,
    const float* __restrict__ lut_fwd,
    const float* __restrict__ sec_offset,
    const float* __restrict__ lookahead,
    const float* __restrict__ ray_cos,
    const float* __restrict__ ray_sin,
    const float* __restrict__ ray_height,
    const float* __restrict__ ray_range,
    const int32_t* __restrict__ env_mask,
    float* __restrict__ out_obs,
    const float drift_max_gauge,
    const float inst_gauge_len,
    const float inst_min_usable,
    const float charger_dur,
    const float lap_len,
    const float total_race_len,
    const float n_bins_f,
    const int32_t n_bins_max,
    const int32_t n_sections,
    const int32_t num_envs
) {
    const int32_t gtid = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    const int32_t e = gtid >> 4;
    const int32_t lane = static_cast<int32_t>(threadIdx.x) & 15;
    const uint32_t half_mask = ((threadIdx.x & 16) != 0u) ? 0xFFFF0000u : 0x0000FFFFu;

    if (e >= num_envs) return;
    if ((env_mask != nullptr) && (env_mask[e] == 0)) return;

    const int64_t e3 = static_cast<int64_t>(e) * 3;
    const int64_t base = static_cast<int64_t>(e) * 122;

    // 1. Common pose & horizontal heading basis (broadcast across all 16 lanes via L1)
    const float px = static_cast<float>(static_cast<double>(env.pos[e3 + 0]) + env.pos_lo[e3 + 0]);
    const float py = static_cast<float>(static_cast<double>(env.pos[e3 + 1]) + env.pos_lo[e3 + 1]);
    const float pz = static_cast<float>(static_cast<double>(env.pos[e3 + 2]) + env.pos_lo[e3 + 2]);

    const float fx0 = env.forward[e3 + 0];
    const float fy0 = env.forward[e3 + 1];
    const float fz0 = env.forward[e3 + 2];
    // Observation basis normalization remains FP32 and uses RN `fsqrt`.
    const float fh = fsqrt(fadd(fmul(fx0, fx0), fmul(fz0, fz0)));
    const float fx = (fh > 1e-6f) ? (fx0 / fh) : 0.0f;
    const float fz = (fh > 1e-6f) ? (fz0 / fh) : 1.0f;

    const float rx0 = env.right[e3 + 0];
    const float ry0 = env.right[e3 + 1];
    const float rz0 = env.right[e3 + 2];
    const float rh = fsqrt(fadd(fmul(rx0, rx0), fmul(rz0, rz0)));
    const float rx = (rh > 1e-6f) ? (rx0 / rh) : 1.0f;
    const float rz = (rh > 1e-6f) ? (rz0 / rh) : 0.0f;

    // 2. Concurrent 12-ray FP32 2D DDA (lanes 0..6 = wall rays, lanes 7..11 = curb rays)
    float rv = 1.0f;
    if (lane < 12) {
        const float rc = __ldg(&ray_cos[lane]);
        const float rs = __ldg(&ray_sin[lane]);
        const float ry_h = __ldg(&ray_height[lane]);
        const float rr = __ldg(&ray_range[lane]);
        const float rdx = fx * rc + rx * rs;
        const float rdz = fz * rc + rz * rs;
        const float rf = trace_v22_ray_fp32_inline(scene, px, py + ry_h, pz, rdx, 0.0f, rdz, rr);
        rv = (isfinite(rf) && (rf >= 0.0f) && (rf <= 1.0f)) ? rf : 1.0f;
        if (lane < 7) {
            out_obs[base + 79 + lane] = rv;
        } else {
            out_obs[base + 110 + (lane - 7)] = rv;
        }
    }

    // Half-warp butterfly min reduction over lanes 0..6 (lane 7 uses identity 1.0f)
    float min_wall = (lane < 7) ? rv : 1.0f;
    min_wall = fminf(min_wall, __shfl_xor_sync(half_mask, min_wall, 4, 16));
    min_wall = fminf(min_wall, __shfl_xor_sync(half_mask, min_wall, 2, 16));
    min_wall = fminf(min_wall, __shfl_xor_sync(half_mask, min_wall, 1, 16));

    // 3. Centerline current arclength `s_cur` & concurrent 12 lookahead waypoint LUT samples
    int32_t r_sec_cl = env.route_sec[e];
    if (r_sec_cl < 0) r_sec_cl = 0;
    if (r_sec_cl >= n_sections) r_sec_cl = n_sections - 1;
    const float r_loc = env.route_local[e];
    const float r_dist = env.route_dist[e];
    const float s_off = __ldg(&sec_offset[r_sec_cl]);
    const float s_raw = (s_off >= 0.0f) ? (s_off + r_loc) : r_dist;
    float s_cur = s_raw - floorf(s_raw / lap_len) * lap_len;
    s_cur = fminf(fmaxf(s_cur, 0.0f), lap_len - 1e-4f);

    float w_hsin_lane = 0.0f;
    if (lane < 12) {
        const float d_ahead = __ldg(&lookahead[lane]);
        float sq = s_cur + d_ahead;
        sq = sq - floorf(sq / lap_len) * lap_len;
        float wx, wy, wz, wtx, wtz;
        sample_v22_lut_pos_fwd_inline(sq, lap_len, n_bins_f, n_bins_max, lut_pos, lut_fwd, wx, wy, wz, wtx, wtz);
        const float ddx = wx - px;
        const float ddy = wy - py;
        const float ddz = wz - pz;
        const float loc_x = v22_clamp_finite((ddx * rx + ddz * rz) / 100.0f, -4.0f, 4.0f);
        const float loc_z = v22_clamp_finite((ddx * fx + ddz * fz) / 100.0f, -4.0f, 4.0f);
        w_hsin_lane = v22_clamp_finite(rx * wtx + rz * wtz, -1.0f, 1.0f);
        const float elev_y = v22_clamp_finite(ddy / 30.0f, -2.0f, 2.0f);
        const int64_t w_off = (lane < 9) ? (base + 43 + lane * 4) : (base + 94 + (lane - 9) * 4);
        out_obs[w_off + 0] = loc_x;
        out_obs[w_off + 1] = loc_z;
        out_obs[w_off + 2] = w_hsin_lane;
        out_obs[w_off + 3] = elev_y;
    }

    const float wp0_hsin = __shfl_sync(half_mask, w_hsin_lane, 0, 16);
    const float wp2_hsin = __shfl_sync(half_mask, w_hsin_lane, 2, 16);

    // 4. Lane 0 assembles remaining 62 scalar features + updates prev_slip[e]
    if (lane == 0) {
        const int64_t se = static_cast<int64_t>(cfg.stride_env);
        const int64_t e4 = static_cast<int64_t>(e) * 4;
        const int64_t e6 = static_cast<int64_t>(e) * 6;

        const float vy = env.vel[e3 + 1];
        const float ax = env.ang[e3 + 0];
        const float ay = env.ang[e3 + 1];
        const float az = env.ang[e3 + 2];

        const float fwd_spd = env.n_pack[52 * se + e];
        const float lat_spd = env.n_pack[53 * se + e];
        const float spd_kmh = env.n_pack[57 * se + e];
        const float steer_ang = env.n_pack[24 * se + e];
        const float grounded = env.grounded[e];
        const int32_t wall_flag = env.wall_flag[e];

        // Observation-only FP64 atan2 (platform libm reference); excludes physics state.
        const float slip = static_cast<float>(::atan2(
            static_cast<double>(lat_spd),
            static_cast<double>(fabsf(fwd_spd) + 1e-4f)
        ));
        const float prev_s = prev_slip[e];
        const float slip_cl = v22_clamp_finite(slip, -1.5f, 1.5f);
        const float slip_rate = v22_clamp_finite((slip - prev_s) * 10.0f, -3.0f, 3.0f);

        // [0:13] T0 Kinematics core (13)
        out_obs[base + 0] = v22_clamp_finite(fwd_spd / 60.0f, -3.0f, 3.0f);
        out_obs[base + 1] = v22_clamp_finite(lat_spd / 20.0f, -3.0f, 3.0f);
        out_obs[base + 2] = v22_clamp_finite(vy / 20.0f, -3.0f, 3.0f);
        out_obs[base + 3] = v22_clamp_finite(spd_kmh / 300.0f, 0.0f, 2.0f);
        out_obs[base + 4] = v22_clamp_finite(ax / 3.0f, -2.0f, 2.0f);
        out_obs[base + 5] = v22_clamp_finite(ay / 3.0f, -2.0f, 2.0f);
        out_obs[base + 6] = v22_clamp_finite(az / 3.0f, -2.0f, 2.0f);
        out_obs[base + 7] = (grounded > 0.5f) ? 1.0f : 0.0f;
        out_obs[base + 8] = (wall_flag != 0) ? 1.0f : 0.0f;
        out_obs[base + 9] = v22_clamp_finite(fy0 * 2.0f, -2.0f, 2.0f);
        out_obs[base + 10] = v22_clamp_finite(ry0 * 2.0f, -2.0f, 2.0f);
        out_obs[base + 11] = slip_cl;
        out_obs[base + 12] = v22_clamp_finite(steer_ang * 5.0f, -2.0f, 2.0f);

        // [13:33] T1 Boost & Drift Economy core (20)
        const bool act_dr = (env.f_pack[0 * se + e] != 0.0f);
        const bool one_dr = (env.f_pack[2 * se + e] != 0.0f);
        const float dr_dec = env.n_pack[30 * se + e];
        const bool drifting = act_dr || (dr_dec > 0.0f) || one_dr;
        const float dr_dir = static_cast<float>(env.drift_dir[e]);
        const float dr_time = env.drift_time[e];

        const int32_t ps_i = static_cast<int32_t>(env.n_pack[35 * se + e]);
        const float state_rem = env.n_pack[36 * se + e];
        const float boost_rem_s = ((ps_i >= 1) && (ps_i <= 11)) ? (state_rem * 1e-3f) : 0.0f;
        const int32_t anim_slot = static_cast<int32_t>(env.n_pack[50 * se + e]);
        const bool transformed = (anim_slot == 2) || (anim_slot == 4) || (anim_slot == 5) || (anim_slot == 6);

        const float nitro = static_cast<float>(env.nitro[e]);
        const int64_t sl0 = static_cast<int64_t>(e) * cfg.slot_cap;
        const int32_t s0 = env.speed_slots[sl0];
        const bool d0 = (env.slot_dis[sl0] != 0);
        bool slot0_ready = false;
        if (cfg.item_mode != 0) {
            slot0_ready = false;
        } else if (cfg.team_booster != 0) {
            slot0_ready = (!d0) && ((s0 == BOOSTER_SLOT) || (s0 == TEAM_BOOSTER_SLOT));
        } else {
            slot0_ready = (!d0) && (s0 == BOOSTER_SLOT);
        }

        const float comm = env.n_pack[3 * se + e];
        const float pend = env.n_pack[2 * se + e];
        const float inst_g = env.n_pack[7 * se + e];
        const bool inst_act = (env.f_pack[6 * se + e] != 0.0f);
        const bool ex_ready = (!inst_act) && (inst_gauge_len > 0.0f) && (inst_g >= inst_min_usable);
        const float ex_charge = (inst_gauge_len > 0.0f) ? (inst_g / inst_gauge_len) : 0.0f;

        const bool chg_en = (env.f_pack[16 * se + e] != 0.0f);
        const bool chg_act = chg_en && (env.f_pack[17 * se + e] != 0.0f);
        const double now_ms = env.now_ms[e];
        const double start_at = env.start_at[e];
        const double chg_exp = env.charger_exp[e];
        const double now_u32_f = static_cast<double>(static_cast<int64_t>(now_ms) & 0xFFFFFFFFLL);
        const float chg_rem = chg_act
            ? static_cast<float>(fmin(1.0, fmax(0.0, (chg_exp - now_u32_f) / static_cast<double>(charger_dur))))
            : 0.0f;

        out_obs[base + 13] = drifting ? 1.0f : 0.0f;
        out_obs[base + 14] = v22_clamp_finite(dr_dir, -1.0f, 1.0f);
        out_obs[base + 15] = v22_clamp_finite(dr_time / 2.0f, 0.0f, 1.5f);
        out_obs[base + 16] = v22_clamp_finite(dr_dec, 0.0f, 1.5f);
        out_obs[base + 17] = (ps_i == 1) ? 1.0f : 0.0f;
        out_obs[base + 18] = (ps_i == 2) ? 1.0f : 0.0f;
        out_obs[base + 19] = ((ps_i == 3) || (ps_i == 4)) ? 1.0f : 0.0f;
        out_obs[base + 20] = (ps_i == 10) ? 1.0f : 0.0f;
        out_obs[base + 21] = transformed ? 1.0f : 0.0f;
        out_obs[base + 22] = v22_clamp_finite(boost_rem_s / 3.0f, 0.0f, 1.5f);
        out_obs[base + 23] = v22_clamp_finite(nitro / 2.0f, 0.0f, 1.5f);
        out_obs[base + 24] = slot0_ready ? 1.0f : 0.0f;
        out_obs[base + 25] = d0 ? 1.0f : 0.0f;
        out_obs[base + 26] = v22_clamp_finite((comm + pend) / drift_max_gauge, 0.0f, 1.5f);
        out_obs[base + 27] = v22_clamp_finite(comm / drift_max_gauge, 0.0f, 1.5f);
        out_obs[base + 28] = v22_clamp_finite(pend / drift_max_gauge, 0.0f, 1.5f);
        out_obs[base + 29] = v22_clamp_finite(ex_charge, 0.0f, 1.5f);
        out_obs[base + 30] = ex_ready ? 1.0f : 0.0f;
        out_obs[base + 31] = chg_act ? 1.0f : 0.0f;
        out_obs[base + 32] = v22_clamp_finite(chg_rem, 0.0f, 1.0f);

        // [33:38] T3 Previous Action (5)
        out_obs[base + 33] = static_cast<float>(held_3[e3 + 0]);
        out_obs[base + 34] = static_cast<float>(held_3[e3 + 1]);
        out_obs[base + 35] = static_cast<float>(held_3[e3 + 2]);
        out_obs[base + 36] = prev_act_6[e6 + 3];
        out_obs[base + 37] = prev_act_6[e6 + 4];

        // [38:43] T0 Route Kinematics (5)
        float cx0, cy0, cz0, ctx0, ctz0;
        sample_v22_lut_pos_fwd_inline(s_cur, lap_len, n_bins_f, n_bins_max, lut_pos, lut_fwd, cx0, cy0, cz0, ctx0, ctz0);
        const float lat_off = (px - cx0) * (-ctz0) + (pz - cz0) * ctx0;
        const float hdg_cos = fx * ctx0 + fz * ctz0;
        const float hdg_sin = rx * ctx0 + rz * ctz0;
        const float lap_prog = s_cur / lap_len;
        const float tot_prog = r_dist / total_race_len;

        out_obs[base + 38] = v22_clamp_finite(lat_off / 20.0f, -3.0f, 3.0f);
        out_obs[base + 39] = v22_clamp_finite(hdg_sin, -1.0f, 1.0f);
        out_obs[base + 40] = v22_clamp_finite(hdg_cos, -1.0f, 1.0f);
        out_obs[base + 41] = v22_clamp_finite(lap_prog, 0.0f, 1.0f);
        out_obs[base + 42] = v22_clamp_finite(tot_prog, 0.0f, 1.5f);

        // [86:94] T1 Extended Boost & Drift Mechanics (8)
        const float b44 = env.n_pack[33 * se + e];
        const float b50 = env.n_pack[34 * se + e];
        const float dual_mode = env.n_pack[37 * se + e];
        const float dual_st = env.n_pack[38 * se + e];
        const float dual_rem = env.n_pack[84 * se + e];
        const float dr_elap = env.n_pack[1 * se + e];
        out_obs[base + 86] = v22_clamp_finite(b44, 0.0f, 1.0f);
        out_obs[base + 87] = v22_clamp_finite(b50, 0.0f, 1.0f);
        out_obs[base + 88] = (b50 > 0.0f) ? 1.0f : 0.0f;
        out_obs[base + 89] = v22_clamp_finite(dual_mode / 4.0f, 0.0f, 1.0f);
        out_obs[base + 90] = v22_clamp_finite(dual_st / 10.0f, 0.0f, 1.0f);
        out_obs[base + 91] = v22_clamp_finite(dual_rem / 1000.0f, 0.0f, 1.0f);
        out_obs[base + 92] = v22_clamp_finite(dr_elap, 0.0f, 1.5f);
        out_obs[base + 93] = inst_act ? 1.0f : 0.0f;

        // [106:110] T0 4-Wheel Independent Contact (4)
        const float w0 = (env.hit[e4 + 0] > 0.5f) ? 1.0f : 0.0f;
        const float w1 = (env.hit[e4 + 1] > 0.5f) ? 1.0f : 0.0f;
        const float w2 = (env.hit[e4 + 2] > 0.5f) ? 1.0f : 0.0f;
        const float w3 = (env.hit[e4 + 3] > 0.5f) ? 1.0f : 0.0f;
        out_obs[base + 106] = w0;
        out_obs[base + 107] = w1;
        out_obs[base + 108] = w2;
        out_obs[base + 109] = w3;

        // [115:122] T1 Extended Boost/Airborne/Geometry Context (7)
        const float all4 = ((w0 > 0.5f) && (w1 > 0.5f) && (w2 > 0.5f) && (w3 > 0.5f)) ? 1.0f : 0.0f;
        const float prev_sb = prev_act_6[e6 + 5];
        const float air_ticks = static_cast<float>(airborne_ticks[e]);
        const bool off_b = (env.official[e] != 0);
        const float sb_win = (off_b && ((now_ms - start_at) < 100.0)) ? 1.0f : 0.0f;
        const float near_curv = v22_clamp_finite(wp2_hsin - wp0_hsin, -2.0f, 2.0f);

        out_obs[base + 115] = prev_sb;
        out_obs[base + 116] = all4;
        out_obs[base + 117] = v22_clamp_finite(air_ticks / 64.0f, 0.0f, 2.0f);
        out_obs[base + 118] = v22_clamp_finite(min_wall, 0.0f, 1.0f);
        out_obs[base + 119] = slip_rate;
        out_obs[base + 120] = near_curv;
        out_obs[base + 121] = sb_win;

        // Update slip history in-place for next decision step
        prev_slip[e] = slip_cl;
    }
}

}  // namespace kart_cuda
