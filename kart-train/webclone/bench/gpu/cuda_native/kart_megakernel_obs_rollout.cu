#include "kart_megakernel.h"
#include "kernels/ieee_math.cuh"
#include "kernels/state_layout.cuh"
#include "kernels/obstacles.cuh"
#include "kernels/collision.cuh"
#include "kernels/frame_step.cuh"
#include "kernels/physics_step.cuh"
#include "kernels/route_step.cuh"
#include "kernels/simulation_step.cuh"
#define KART_CUDA_OMIT_POST_TICK_ACCUM_KERNEL 1
#include "kernels/macro_step.cuh"

namespace kart_cuda {
static inline int32_t obstacle_block(int32_t n) { return (n == 32 || n == 64) ? n : 64; }
void launch_kart_rollout_want_keys_k_obstacles(const SceneView& scene, const RouteView& route, const SimConfig& cfg, const EnvView& env, const uint8_t* keys, int32_t total, int32_t start, int32_t count, int32_t tick, const int32_t* active, uint8_t init, uint8_t accum, uint8_t deactivate, uint8_t fast_tail, int32_t block_threads, cudaStream_t stream) {
    const int32_t block = obstacle_block(block_threads), grid = (cfg.envs + block - 1) / block;
    kart_rollout_want_keys_k_kernel<false, true><<<grid, block, 0, stream>>>(scene, route, cfg, env, keys, total, start, count, tick, active, init, accum, deactivate, fast_tail);
}
void launch_kart_rollout_macro_k_obstacles(const SceneView& scene, const RouteView& route, const SimConfig& cfg, const EnvView& env, const float* macro, int32_t total, int32_t start, int32_t count, int32_t tick, int32_t seg_step, uint8_t has_seed, float finish, const int32_t* seed, int32_t seed_len, const int32_t* shift, uint8_t* record, uint8_t record_enabled, const int32_t* active, uint8_t init, uint8_t accum, uint8_t deactivate, uint8_t fast_tail, int32_t block_threads, cudaStream_t stream) {
    const int32_t block = obstacle_block(block_threads), grid = (cfg.envs + block - 1) / block;
    kart_rollout_macro_k_kernel<false, true><<<grid, block, 0, stream>>>(scene, route, cfg, env, macro, total, start, count, tick, seg_step, has_seed, finish, seed, seed_len, shift, record, record_enabled, active, init, accum, deactivate, fast_tail);
}
}  // namespace kart_cuda
