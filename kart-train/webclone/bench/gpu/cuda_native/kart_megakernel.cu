#include "kart_megakernel.h"

#include "kernels/ieee_math.cuh"
#include "kernels/state_layout.cuh"
#include "kernels/obstacles.cuh"
#include "kernels/collision.cuh"
#include "kernels/frame_step.cuh"
#include "kernels/physics_step.cuh"
#include "kernels/route_step.cuh"
#include "kernels/simulation_step.cuh"
#include "kernels/macro_step.cuh"
#include "kernels/obs_rays.cuh"
#include "kernels/search_orchestrator.cuh"

namespace kart_cuda {

void launch_kart_step_ordered_events_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const int32_t*, const int32_t*, int32_t, const int32_t*, uint8_t, int32_t, cudaStream_t);
void launch_kart_step_want_keys_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const int32_t*, const int32_t*, uint8_t, int32_t, cudaStream_t);
void launch_kart_v22_step_1x8ms_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const uint8_t*, const int32_t*, bool, const int32_t*, float, int32_t*, float*, int32_t, cudaStream_t);
void launch_kart_v22_step_2x8ms_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const uint8_t*, const uint8_t*, const int32_t*, const int32_t*, bool, const int32_t*, float, int32_t*, float*, int32_t, cudaStream_t);
void launch_kart_rollout_want_keys_k_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const uint8_t*, int32_t, int32_t, int32_t, int32_t, const int32_t*, uint8_t, uint8_t, uint8_t, uint8_t, int32_t, cudaStream_t);
void launch_kart_rollout_macro_k_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const float*, int32_t, int32_t, int32_t, int32_t, int32_t, uint8_t, float, const int32_t*, int32_t, const int32_t*, uint8_t*, uint8_t, const int32_t*, uint8_t, uint8_t, uint8_t, uint8_t, int32_t, cudaStream_t);


// ============================================================================
// Host Launchers (B4: Compile-time FAST_SPEED_MODE dispatch + B7 V22 ray launcher)
// ============================================================================
static inline int32_t sanitize_block(int32_t block_threads) {
    return (block_threads == 32 || block_threads == 64) ? block_threads : 64;
}

static inline bool is_fast_speed_mode(const SceneView& scene, const SimConfig& cfg) {
    return (scene.has_special == 0) &&
           (scene.has_consumers == 0) &&
           (cfg.team_booster == 0) &&
           (cfg.item_mode == 0) &&
           (cfg.grip_mode == 0);
}

void launch_kart_step_ordered_events(
    const SceneView& scene, const RouteView& route, const SimConfig& cfg, const EnvView& env,
    const int32_t* events, const int32_t* lengths, int32_t event_cap,
    const int32_t* active_mask, bool run_fast_tail, int32_t block_threads, cudaStream_t stream
) {
    const int32_t blk = sanitize_block(block_threads);
    const int32_t grid = (cfg.envs + blk - 1) / blk;
    const uint8_t ft = run_fast_tail ? 1u : 0u;
    if (scene.has_obstacles != 0u && env.has_obstacles != 0u) {
        launch_kart_step_ordered_events_obstacles(scene, route, cfg, env, events, lengths, event_cap, active_mask, ft, blk, stream);
    } else if (is_fast_speed_mode(scene, cfg)) {
        kart_step_ordered_events_kernel<true, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, events, lengths, event_cap, active_mask, ft);
    } else {
        kart_step_ordered_events_kernel<false, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, events, lengths, event_cap, active_mask, ft);
    }
}

void launch_kart_step_want_keys(
    const SceneView& scene,
    const RouteView& route,
    const SimConfig& cfg,
    const EnvView& env,
    const int32_t* want_keys_in,
    const int32_t* active_mask,
    bool run_fast_tail,
    int32_t block_threads,
    cudaStream_t stream
) {
    const int32_t blk = sanitize_block(block_threads);
    const int32_t grid = (cfg.envs + blk - 1) / blk;
    const uint8_t ft = run_fast_tail ? 1u : 0u;
    if (scene.has_obstacles != 0u && env.has_obstacles != 0u) {
        launch_kart_step_want_keys_obstacles(scene, route, cfg, env, want_keys_in, active_mask, ft, blk, stream);
    } else if (is_fast_speed_mode(scene, cfg)) kart_step_want_keys_kernel<true, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, want_keys_in, active_mask, ft);
    else kart_step_want_keys_kernel<false, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, want_keys_in, active_mask, ft);
}

void launch_kart_rollout_want_keys_k(
    const SceneView& scene,
    const RouteView& route,
    const SimConfig& cfg,
    const EnvView& env,
    const uint8_t* wk_seq_k,
    int32_t k_total,
    int32_t step_start,
    int32_t step_count,
    int32_t base_tick,
    const int32_t* active_mask,
    bool init_accum,
    bool do_accum,
    bool deactivate_done,
    bool run_fast_tail,
    int32_t block_threads,
    cudaStream_t stream
) {
    const int32_t blk = sanitize_block(block_threads);
    const int32_t grid = (cfg.envs + blk - 1) / blk;
    const uint8_t ia = init_accum ? 1u : 0u;
    const uint8_t da = do_accum ? 1u : 0u;
    const uint8_t dd = deactivate_done ? 1u : 0u;
    const uint8_t ft = run_fast_tail ? 1u : 0u;
    if (scene.has_obstacles != 0u && env.has_obstacles != 0u) {
        launch_kart_rollout_want_keys_k_obstacles(scene, route, cfg, env, wk_seq_k, k_total, step_start, step_count, base_tick, active_mask, ia, da, dd, ft, blk, stream);
    } else if (is_fast_speed_mode(scene, cfg)) kart_rollout_want_keys_k_kernel<true, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, wk_seq_k, k_total, step_start, step_count, base_tick, active_mask, ia, da, dd, ft);
    else kart_rollout_want_keys_k_kernel<false, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, wk_seq_k, k_total, step_start, step_count, base_tick, active_mask, ia, da, dd, ft);
}

void launch_kart_rollout_macro_k(
    const SceneView& scene,
    const RouteView& route,
    const SimConfig& cfg,
    const EnvView& env,
    const float* macro_cfg,
    int32_t k_total,
    int32_t step_start,
    int32_t step_count,
    int32_t base_tick,
    int32_t base_seg_step,
    bool has_seed,
    float fin_prog,
    const int32_t* seed_wk_k,
    int32_t seed_k_len,
    const int32_t* seed_shift,
    uint8_t* record_wk_out,
    bool record_wk,
    const int32_t* active_mask,
    bool init_accum,
    bool do_accum,
    bool deactivate_done,
    bool run_fast_tail,
    int32_t block_threads,
    cudaStream_t stream
) {
    const int32_t blk = sanitize_block(block_threads);
    const int32_t grid = (cfg.envs + blk - 1) / blk;
    const uint8_t hs = has_seed ? 1u : 0u;
    const uint8_t rw = record_wk ? 1u : 0u;
    const uint8_t ia = init_accum ? 1u : 0u;
    const uint8_t da = do_accum ? 1u : 0u;
    const uint8_t dd = deactivate_done ? 1u : 0u;
    const uint8_t ft = run_fast_tail ? 1u : 0u;
    if (scene.has_obstacles != 0u && env.has_obstacles != 0u) {
        launch_kart_rollout_macro_k_obstacles(scene, route, cfg, env, macro_cfg, k_total, step_start, step_count, base_tick, base_seg_step, hs, fin_prog, seed_wk_k, seed_k_len, seed_shift, record_wk_out, rw, active_mask, ia, da, dd, ft, blk, stream);
    } else if (is_fast_speed_mode(scene, cfg)) kart_rollout_macro_k_kernel<true, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, macro_cfg, k_total, step_start, step_count, base_tick, base_seg_step, hs, fin_prog, seed_wk_k, seed_k_len, seed_shift, record_wk_out, rw, active_mask, ia, da, dd, ft);
    else kart_rollout_macro_k_kernel<false, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, macro_cfg, k_total, step_start, step_count, base_tick, base_seg_step, hs, fin_prog, seed_wk_k, seed_k_len, seed_shift, record_wk_out, rw, active_mask, ia, da, dd, ft);
}

void launch_kart_post_tick_accum(
    const SimConfig& cfg,
    const EnvView& env,
    const float* tail_buf,
    int32_t base_tick,
    int32_t step_i,
    bool solver_fast,
    bool deactivate_done,
    int32_t block_threads,
    cudaStream_t stream
) {
    const int32_t blk = (block_threads == 32 || block_threads == 64 || block_threads == 128) ? block_threads : 128;
    const int32_t grid = (cfg.envs + blk - 1) / blk;
    kart_post_tick_accum_kernel<<<grid, blk, 0, stream>>>(
        cfg, env, tail_buf, base_tick, step_i,
        solver_fast ? 1u : 0u,
        deactivate_done ? 1u : 0u
    );
}

void launch_query_v22_rays_fp32(
    const SceneView& scene,
    const float* origins,
    const float* dirs,
    const float* ranges,
    float* out_frac,
    const int32_t* env_mask,
    int32_t num_envs,
    int32_t block_threads,
    cudaStream_t stream
) {
    if (num_envs <= 0) return;
    const int32_t blk = (block_threads == 64 || block_threads == 128 || block_threads == 256) ? block_threads : 128;
    const int32_t total = num_envs * 12;
    const int32_t grid = (total + blk - 1) / blk;
    query_v22_rays_fp32_kernel<<<grid, blk, 0, stream>>>(
        scene, origins, dirs, ranges, out_frac, env_mask, num_envs
    );
}

void launch_kart_v22_step_1x8ms(
    const SceneView& scene, const RouteView& route, const SimConfig& cfg, const EnvView& env,
    const uint8_t* wk0_u8, const int32_t* wk0_i32, bool wk_is_u8,
    const int32_t* active_mask, float heavy_wall_slam_kmh,
    int32_t* out_i32, float* out_f32, int32_t block_threads, cudaStream_t stream
) {
    if (cfg.envs <= 0) return;
    const int32_t blk = sanitize_block(block_threads);
    const int32_t grid = (cfg.envs + blk - 1) / blk;
    if (scene.has_obstacles != 0u && env.has_obstacles != 0u) {
        launch_kart_v22_step_1x8ms_obstacles(scene, route, cfg, env, wk0_u8, wk0_i32, wk_is_u8, active_mask, heavy_wall_slam_kmh, out_i32, out_f32, blk, stream);
    } else if (is_fast_speed_mode(scene, cfg)) {
        kart_v22_step_1x8ms_kernel<true, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, wk0_u8, wk0_i32, wk_is_u8, active_mask, heavy_wall_slam_kmh, out_i32, out_f32);
    } else {
        kart_v22_step_1x8ms_kernel<false, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, wk0_u8, wk0_i32, wk_is_u8, active_mask, heavy_wall_slam_kmh, out_i32, out_f32);
    }
}

void launch_kart_v22_step_2x8ms(
    const SceneView& scene, const RouteView& route, const SimConfig& cfg, const EnvView& env,
    const uint8_t* wk0_u8, const uint8_t* wk1_u8,
    const int32_t* wk0_i32, const int32_t* wk1_i32, bool wk_is_u8,
    const int32_t* active_mask, float heavy_wall_slam_kmh,
    int32_t* out_i32, float* out_f32, int32_t block_threads, cudaStream_t stream
) {
    if (cfg.envs <= 0) return;
    const int32_t blk = sanitize_block(block_threads);
    const int32_t grid = (cfg.envs + blk - 1) / blk;
    if (scene.has_obstacles != 0u && env.has_obstacles != 0u) {
        launch_kart_v22_step_2x8ms_obstacles(scene, route, cfg, env, wk0_u8, wk1_u8, wk0_i32, wk1_i32, wk_is_u8, active_mask, heavy_wall_slam_kmh, out_i32, out_f32, blk, stream);
    } else if (is_fast_speed_mode(scene, cfg)) {
        kart_v22_step_2x8ms_kernel<true, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, wk0_u8, wk1_u8, wk0_i32, wk1_i32, wk_is_u8, active_mask, heavy_wall_slam_kmh, out_i32, out_f32);
    } else {
        kart_v22_step_2x8ms_kernel<false, false><<<grid, blk, 0, stream>>>(scene, route, cfg, env, wk0_u8, wk1_u8, wk0_i32, wk1_i32, wk_is_u8, active_mask, heavy_wall_slam_kmh, out_i32, out_f32);
    }
}

void launch_v22_fused_obs_122(
    const SceneView& scene,
    const SimConfig& cfg,
    const EnvView& env,
    const int32_t* held_3,
    const float* prev_act_6,
    const int32_t* airborne_ticks,
    float* prev_slip,
    const float* lut_pos,
    const float* lut_fwd,
    const float* sec_offset,
    const float* lookahead,
    const float* ray_cos,
    const float* ray_sin,
    const float* ray_height,
    const float* ray_range,
    const int32_t* env_mask,
    float* out_obs,
    float drift_max_gauge,
    float inst_gauge_len,
    float inst_min_usable,
    float charger_dur,
    float lap_len,
    float total_race_len,
    float n_bins_f,
    int32_t n_bins_max,
    int32_t n_sections,
    int32_t num_envs,
    int32_t block_threads,
    cudaStream_t stream
) {
    if (num_envs <= 0) return;
    const int32_t blk = (block_threads == 64 || block_threads == 128 || block_threads == 256) ? block_threads : 128;
    const int32_t total_threads = num_envs * 16;
    const int32_t grid = (total_threads + blk - 1) / blk;
    v22_fused_obs_122_kernel<<<grid, blk, 0, stream>>>(
        scene, cfg, env,
        held_3, prev_act_6, airborne_ticks, prev_slip,
        lut_pos, lut_fwd, sec_offset, lookahead,
        ray_cos, ray_sin, ray_height, ray_range,
        env_mask, out_obs,
        drift_max_gauge, inst_gauge_len, inst_min_usable, charger_dur,
        lap_len, total_race_len, n_bins_f, n_bins_max, n_sections, num_envs
    );
}

}  // namespace kart_cuda
