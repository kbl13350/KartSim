#pragma once

// Single-responsibility module: Per-tick physics+route driver and single-step /
// V22/V23 fused 1x8ms & 2x8ms & ordered-event __global__ megakernels.

#include "kernels/frame_step.cuh"
#include "kernels/physics_step.cuh"
#include "kernels/route_step.cuh"

namespace kart_cuda {

template <bool FAST_SPEED_MODE, bool HAS_OBSTACLES = false>
__device__ __forceinline__ void run_tick_physics_and_route(
    int32_t e,
    const SceneView& scene,
    const RouteView& route,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st,
    bool run_fast_tail,
    bool is_last_tick
) {
    decode_want_keys_inline(st);
    for (int32_t frame_idx = 0; frame_idx < cfg.repeat; ++frame_idx) {
        if (st.act_active == 0) break;
        obstacle_before_frame_hook<HAS_OBSTACLES>(e, scene, cfg, env, st);
        frame_begin_inline<FAST_SPEED_MODE>(e, frame_idx, cfg, env, st);
        obstacle_hazard_frame_hook<HAS_OBSTACLES>(e, scene, cfg, env, st, 0.0);
        const bool hazard_holds = HAS_OBSTACLES && scene.has_obstacles != 0u && env.has_obstacles != 0u &&
            kart_gpu::obstacles::obs_hazard_holds_vehicle(e, scene.obstacles_scene, env.obstacles_env);
        if (!hazard_holds) {
            for (int32_t sub = 0; sub < cfg.substeps_per_tick; ++sub) {
                const bool write_diag = is_last_tick && (sub + 1 == cfg.substeps_per_tick);
                substep_inline<FAST_SPEED_MODE, HAS_OBSTACLES>(e, scene, cfg, env, st, write_diag);
            }
        }
        frame_end_post_inline<FAST_SPEED_MODE>(e, cfg, env, st);
        obstacle_hazard_frame_hook<HAS_OBSTACLES>(e, scene, cfg, env, st, static_cast<double>(cfg.tick_ms));
        obstacle_after_frame_hook<HAS_OBSTACLES>(e, scene, cfg, env, st);
        route_and_check_inline(e, route, cfg, scene, env, st);
    }
    if (run_fast_tail) {
        solver_fast_tail_inline(e, env, st);
    }
}

// ============================================================================
// Global Megakernel 1: 1-Tick step_want_keys (1 thread = 1 env)
// ============================================================================
template <bool FAST_SPEED_MODE, bool HAS_OBSTACLES = false>
__global__ __launch_bounds__(64, 4) void kart_step_want_keys_kernel(
    const SceneView scene,
    const RouteView route,
    const SimConfig cfg,
    const EnvView env,
    const int32_t* __restrict__ want_keys_in,
    const int32_t* __restrict__ active_mask,
    const uint8_t run_fast_tail
) {
    const int32_t e = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    if (e >= cfg.envs) return;
    if ((active_mask != nullptr) && (active_mask[e] == 0)) return;

    KartRegState st;
    load_env_state(e, cfg, env, st);

    const int64_t wk_off = static_cast<int64_t>(e) * 7;
    #pragma unroll
    for (int k = 0; k < 7; ++k) {
        st.wk_cur[k] = static_cast<uint8_t>(want_keys_in[wk_off + k]);
    }

    run_tick_physics_and_route<FAST_SPEED_MODE, HAS_OBSTACLES>(e, scene, route, cfg, env, st, run_fast_tail != 0, true);
    store_env_state<FAST_SPEED_MODE>(e, cfg, env, st);
}

// ============================================================================
// ============================================================================
// Global Megakernel 1a (V23): Fused 1x8ms Decision-Step Megakernel (0-ULP!)
// Dedicated native 8ms (action_repeat == 1) single-launch kernel packing exact
// per-step collision / heavy-slam / speed / physics_state / rescue telemetry
// into the shared (B, 8) i32 + (B, 4) f32 buffers (eliminating 6 Python tensor reads).
// ============================================================================
template <bool FAST_SPEED_MODE, bool HAS_OBSTACLES = false>
__global__ __launch_bounds__(64, 4) void kart_v22_step_1x8ms_kernel(
    const SceneView scene,
    const RouteView route,
    const SimConfig cfg,
    const EnvView env,
    const uint8_t* __restrict__ wk0_u8,
    const int32_t* __restrict__ wk0_i32,
    const bool wk_is_u8,
    const int32_t* __restrict__ active_mask,
    const float heavy_wall_slam_kmh,
    int32_t* __restrict__ out_i32,
    float* __restrict__ out_f32
) {
    const int32_t e = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    if (e >= cfg.envs) return;

    const int64_t oi = static_cast<int64_t>(e) * 8;
    const int64_t of = static_cast<int64_t>(e) * 4;
    if ((active_mask != nullptr) && (active_mask[e] == 0)) {
        #pragma unroll
        for (int i = 0; i < 8; ++i) out_i32[oi + i] = 0;
        #pragma unroll
        for (int i = 0; i < 4; ++i) out_f32[of + i] = 0.0f;
        return;
    }

    KartRegState st;
    load_env_state(e, cfg, env, st);

    const float spd_before = st.n57_cached_kmh;
    const int32_t rescues_before = env.rescues[e];
    const int64_t wk_off = static_cast<int64_t>(e) * 7;

    // Single 8ms tick (solver_fast=True, flush final diag writes so env.hit matches step_want_keys 0-ULP)
    #pragma unroll
    for (int k = 0; k < 7; ++k) {
        const int32_t key = wk_is_u8 ? static_cast<int32_t>(wk0_u8[wk_off + k]) : wk0_i32[wk_off + k];
        st.wk_cur[k] = static_cast<uint8_t>(key);
    }
    run_tick_physics_and_route<FAST_SPEED_MODE, HAS_OBSTACLES>(e, scene, route, cfg, env, st, true, true);
    store_env_state<FAST_SPEED_MODE>(e, cfg, env, st);

    const bool wall0 = (st.dec_wall != 0) || get_fbit(st.f_bits, 25);
    const float spd_after = st.n57_cached_kmh;
    const int32_t ps_after = static_cast<int32_t>(rintf(st.n35_ps));
    const int32_t ended0 = st.ended;
    const bool done0 = (ended0 != 0);
    const float wall_drop = wall0 ? fmaxf(0.0f, fsub(spd_before, spd_after)) : 0.0f;
    const int32_t heavy_slam = (wall0 && (wall_drop > heavy_wall_slam_kmh)) ? 1 : 0;
    int32_t step_rescued = env.rescues[e] - rescues_before;
    if (step_rescued < 0) step_rescued = 0;
    const int32_t grounded_4w_after = ((st.wheel_hit_mask & 0x0Fu) == 0x0Fu) ? 1 : 0;

    out_i32[oi + 0] = wall0 ? 1 : 0;
    out_i32[oi + 1] = heavy_slam;
    out_i32[oi + 2] = done0 ? 1 : 0;
    out_i32[oi + 3] = ended0;
    out_i32[oi + 4] = ps_after;
    out_i32[oi + 5] = step_rescued;
    out_i32[oi + 6] = grounded_4w_after;
    out_i32[oi + 7] = ended0;

    out_f32[of + 0] = wall_drop;
    out_f32[of + 1] = wall_drop;
    out_f32[of + 2] = spd_after;
    out_f32[of + 3] = spd_before;
}

// Global Megakernel 1b (V22.6): Fused 2x8ms Decision-Step Megakernel (0-ULP!)
// 1 load_env_state -> tick 0 in registers -> tick 1 in registers (if ended0 == 0)
// -> 1 store_env_state + 2-tick telemetry pack (ZERO intermediate HBM round-trip!)
// ============================================================================
template <bool FAST_SPEED_MODE, bool HAS_OBSTACLES = false>
__global__ __launch_bounds__(64, 4) void kart_v22_step_2x8ms_kernel(
    const SceneView scene,
    const RouteView route,
    const SimConfig cfg,
    const EnvView env,
    const uint8_t* __restrict__ wk0_u8,
    const uint8_t* __restrict__ wk1_u8,
    const int32_t* __restrict__ wk0_i32,
    const int32_t* __restrict__ wk1_i32,
    const bool wk_is_u8,
    const int32_t* __restrict__ active_mask,
    const float heavy_wall_slam_kmh,
    int32_t* __restrict__ out_i32,
    float* __restrict__ out_f32
) {
    const int32_t e = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    if (e >= cfg.envs) return;

    const int64_t oi = static_cast<int64_t>(e) * 8;
    const int64_t of = static_cast<int64_t>(e) * 4;
    if ((active_mask != nullptr) && (active_mask[e] == 0)) {
        #pragma unroll
        for (int i = 0; i < 8; ++i) out_i32[oi + i] = 0;
        #pragma unroll
        for (int i = 0; i < 4; ++i) out_f32[of + i] = 0.0f;
        return;
    }

    KartRegState st;
    load_env_state(e, cfg, env, st);

    const float spd_before = st.n57_cached_kmh;
    const int32_t rescues_before = env.rescues[e];
    const int64_t wk_off = static_cast<int64_t>(e) * 7;

    // Sub-tick 0 (8ms, solver_fast=True, skip intermediate diag writes)
    #pragma unroll
    for (int k = 0; k < 7; ++k) {
        const int32_t key = wk_is_u8 ? static_cast<int32_t>(wk0_u8[wk_off + k]) : wk0_i32[wk_off + k];
        st.wk_cur[k] = static_cast<uint8_t>(key);
    }
    run_tick_physics_and_route<FAST_SPEED_MODE, HAS_OBSTACLES>(e, scene, route, cfg, env, st, true, false);

    const bool wall0 = (st.dec_wall != 0) || get_fbit(st.f_bits, 25);
    const float spd_mid = st.n57_cached_kmh;
    const int32_t ps_mid = static_cast<int32_t>(rintf(st.n35_ps));
    const int32_t ended0 = st.ended;
    const bool done0 = (ended0 != 0);

    bool wall1 = false;
    float spd_after = spd_mid;
    int32_t ps_after = ps_mid;
    int32_t ended_any = ended0;

    if (!done0) {
        // Sub-tick 1 (8ms, solver_fast=True, flush final diag writes)
        #pragma unroll
        for (int k = 0; k < 7; ++k) {
            const int32_t key = wk_is_u8 ? static_cast<int32_t>(wk1_u8[wk_off + k]) : wk1_i32[wk_off + k];
            st.wk_cur[k] = static_cast<uint8_t>(key);
        }
        run_tick_physics_and_route<FAST_SPEED_MODE, HAS_OBSTACLES>(e, scene, route, cfg, env, st, true, true);
        wall1 = (st.dec_wall != 0) || get_fbit(st.f_bits, 25);
        spd_after = st.n57_cached_kmh;
        ps_after = static_cast<int32_t>(rintf(st.n35_ps));
        ended_any = st.ended;
    } else {
        // Sub-tick 0 ended early: freeze terminal state (skip sub-tick 1) and flush 4-wheel hit mask for final_obs
        const int64_t e4 = static_cast<int64_t>(e) * 4;
        env.hit[e4 + 0] = (st.wheel_hit_mask & 1u) ? 1.0f : 0.0f;
        env.hit[e4 + 1] = (st.wheel_hit_mask & 2u) ? 1.0f : 0.0f;
        env.hit[e4 + 2] = (st.wheel_hit_mask & 4u) ? 1.0f : 0.0f;
        env.hit[e4 + 3] = (st.wheel_hit_mask & 8u) ? 1.0f : 0.0f;
    }

    store_env_state<FAST_SPEED_MODE>(e, cfg, env, st);

    const bool any_wall = wall0 || wall1;
    const int32_t wall_hit_count = (wall0 ? 1 : 0) + (wall1 ? 1 : 0);
    const float min_spd = done0 ? spd_mid : fminf(spd_mid, spd_after);
    const float last_spd = done0 ? spd_mid : spd_after;
    const int32_t last_ps = done0 ? ps_mid : ps_after;
    const float wall_drop = any_wall ? fmaxf(0.0f, fsub(spd_before, min_spd)) : 0.0f;
    const float w0_drop = wall0 ? fmaxf(0.0f, fsub(spd_before, spd_mid)) : 0.0f;
    const float w1_drop = wall1 ? fmaxf(0.0f, fsub(spd_mid, spd_after)) : 0.0f;
    const float max_wall_drop = fmaxf(w0_drop, w1_drop);
    const int32_t heavy_slam = (any_wall && (wall_drop > heavy_wall_slam_kmh)) ? 1 : 0;
    int32_t step_rescued = env.rescues[e] - rescues_before;
    if (step_rescued < 0) step_rescued = 0;
    const int32_t grounded_4w_after = ((st.wheel_hit_mask & 0x0Fu) == 0x0Fu) ? 1 : 0;

    out_i32[oi + 0] = wall_hit_count;
    out_i32[oi + 1] = heavy_slam;
    out_i32[oi + 2] = done0 ? 1 : 0;
    out_i32[oi + 3] = ended_any;
    out_i32[oi + 4] = last_ps;
    out_i32[oi + 5] = step_rescued;
    out_i32[oi + 6] = grounded_4w_after;
    out_i32[oi + 7] = ended0;

    out_f32[of + 0] = wall_drop;
    out_f32[of + 1] = max_wall_drop;
    out_f32[of + 2] = last_spd;
    out_f32[of + 3] = spd_before;
}

// ============================================================================
// Ordered input: retain event order before the same physics/route stages.
// ============================================================================
template <bool FAST_SPEED_MODE, bool HAS_OBSTACLES = false>
__global__ __launch_bounds__(64, 4) void kart_step_ordered_events_kernel(
    const SceneView scene, const RouteView route, const SimConfig cfg, const EnvView env,
    const int32_t* events, const int32_t* lengths, int32_t event_cap,
    const int32_t* active_mask, const uint8_t run_fast_tail
) {
    const int32_t e = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    if (e >= cfg.envs || (active_mask != nullptr && active_mask[e] == 0)) return;
    KartRegState st;
    load_env_state(e, cfg, env, st);
    decode_want_keys_inline(st);
    obstacle_before_frame_hook<HAS_OBSTACLES>(e, scene, cfg, env, st);
    frame_begin_ordered_inline<FAST_SPEED_MODE>(e, 0, cfg, env, st, events, lengths[e], event_cap);
    // decoded fields describe final held state, while dispatch above kept every edge.
    decode_want_keys_inline(st);
    if (st.wk_cur[0] == 2u) {
        st.dec_bits &= ~(3u << 2);  // dec_5h[1] = 0
    }
    obstacle_hazard_frame_hook<HAS_OBSTACLES>(e, scene, cfg, env, st, 0.0);
    const bool hazard_holds = HAS_OBSTACLES && scene.has_obstacles != 0u && env.has_obstacles != 0u &&
        kart_gpu::obstacles::obs_hazard_holds_vehicle(e, scene.obstacles_scene, env.obstacles_env);
    if (!hazard_holds)
        for (int32_t sub = 0; sub < cfg.substeps_per_tick; ++sub)
            substep_inline<FAST_SPEED_MODE, HAS_OBSTACLES>(e, scene, cfg, env, st, sub + 1 == cfg.substeps_per_tick);
    frame_end_post_inline<FAST_SPEED_MODE>(e, cfg, env, st);
    obstacle_hazard_frame_hook<HAS_OBSTACLES>(e, scene, cfg, env, st, static_cast<double>(cfg.tick_ms));
    obstacle_after_frame_hook<HAS_OBSTACLES>(e, scene, cfg, env, st);
    route_and_check_inline(e, route, cfg, scene, env, st);
    if (env.rescues[e] != env.ordered_rescues[e]) {
        env.ordered_acc_meta[e * 2LL] = 0;
        env.ordered_acc_meta[e * 2LL + 1] = 0;
        env.ordered_tacho_ms[e] = NAN;
    }
    if (run_fast_tail) solver_fast_tail_inline(e, env, st);
    if (run_fast_tail && dec_steer(st.dec_bits) == 3) env.prev_act[static_cast<int64_t>(e) * 5] = -2.0f * static_cast<float>(st.raw_st);
    store_env_state<FAST_SPEED_MODE>(e, cfg, env, st);
}

}  // namespace kart_cuda
