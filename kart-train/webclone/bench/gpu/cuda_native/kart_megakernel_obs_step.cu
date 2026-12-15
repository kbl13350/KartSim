#include "kart_megakernel.h"
#include "kernels/ieee_math.cuh"
#include "kernels/state_layout.cuh"
#include "kernels/obstacles.cuh"
#include "kernels/collision.cuh"
#include "kernels/frame_step.cuh"
#include "kernels/physics_step.cuh"
#include "kernels/route_step.cuh"
#include "kernels/simulation_step.cuh"

namespace kart_cuda {
static inline int32_t obstacle_block(int32_t n) { return (n == 32 || n == 64) ? n : 64; }

void launch_kart_step_ordered_events_obstacles(const SceneView& scene, const RouteView& route, const SimConfig& cfg, const EnvView& env, const int32_t* events, const int32_t* lengths, int32_t event_cap, const int32_t* active_mask, uint8_t fast_tail, int32_t block_threads, cudaStream_t stream) {
    const int32_t block = obstacle_block(block_threads), grid = (cfg.envs + block - 1) / block;
    kart_step_ordered_events_kernel<false, true><<<grid, block, 0, stream>>>(scene, route, cfg, env, events, lengths, event_cap, active_mask, fast_tail);
}
void launch_kart_step_want_keys_obstacles(const SceneView& scene, const RouteView& route, const SimConfig& cfg, const EnvView& env, const int32_t* keys, const int32_t* active_mask, uint8_t fast_tail, int32_t block_threads, cudaStream_t stream) {
    const int32_t block = obstacle_block(block_threads), grid = (cfg.envs + block - 1) / block;
    kart_step_want_keys_kernel<false, true><<<grid, block, 0, stream>>>(scene, route, cfg, env, keys, active_mask, fast_tail);
}
void launch_kart_v22_step_1x8ms_obstacles(const SceneView& scene, const RouteView& route, const SimConfig& cfg, const EnvView& env, const uint8_t* wk0_u8, const int32_t* wk0_i32, bool wk_is_u8, const int32_t* active_mask, float heavy_wall_slam_kmh, int32_t* out_i32, float* out_f32, int32_t block_threads, cudaStream_t stream) {
    const int32_t block = obstacle_block(block_threads), grid = (cfg.envs + block - 1) / block;
    kart_v22_step_1x8ms_kernel<false, true><<<grid, block, 0, stream>>>(scene, route, cfg, env, wk0_u8, wk0_i32, wk_is_u8, active_mask, heavy_wall_slam_kmh, out_i32, out_f32);
}
void launch_kart_v22_step_2x8ms_obstacles(const SceneView& scene, const RouteView& route, const SimConfig& cfg, const EnvView& env, const uint8_t* wk0_u8, const uint8_t* wk1_u8, const int32_t* wk0_i32, const int32_t* wk1_i32, bool wk_is_u8, const int32_t* active_mask, float heavy_wall_slam_kmh, int32_t* out_i32, float* out_f32, int32_t block_threads, cudaStream_t stream) {
    const int32_t block = obstacle_block(block_threads), grid = (cfg.envs + block - 1) / block;
    kart_v22_step_2x8ms_kernel<false, true><<<grid, block, 0, stream>>>(scene, route, cfg, env, wk0_u8, wk1_u8, wk0_i32, wk1_i32, wk_is_u8, active_mask, heavy_wall_slam_kmh, out_i32, out_f32);
}
}  // namespace kart_cuda
