#pragma once

#include <cuda_runtime.h>
#include <algorithm>
#include <cstdint>

#include "../kart_megakernel.h"
#include "../search_orchestrator.h"

#if defined(__CUDACC__)

namespace kart_cuda {

namespace search_orch_kernels {

// ============================================================================
// 1. Single-Launch 0-ULP Bitwise SnapshotBank Pack / Unpack Kernel
//    Grid: (count, n_tensors + 2), Block: 64
// ============================================================================
template <bool IS_RESTORE>
__global__ __launch_bounds__(64, 8) void snapshot_bank_pack_unpack_kernel(
    const SnapshotBankDeviceDesc desc,
    int32_t* __restrict__ bank_ptr,
    const int32_t bank_cap,
    const int32_t* __restrict__ src_idx,
    const int32_t* __restrict__ dst_idx,
    const int32_t count
) {
    const int32_t m = static_cast<int32_t>(blockIdx.x);
    const int32_t k = static_cast<int32_t>(blockIdx.y);
    if (m >= count) return;

    const int32_t s_i = src_idx[m];
    const int32_t d_i = dst_idx[m];
    const int32_t env_i = IS_RESTORE ? d_i : s_i;
    const int32_t bank_i = IS_RESTORE ? s_i : d_i;
    if (env_i < 0 || env_i >= desc.envs || bank_i < 0 || bank_i >= bank_cap) return;

    const int64_t bank_base = static_cast<int64_t>(bank_i) * static_cast<int64_t>(desc.total_u32);
    const int32_t tid = static_cast<int32_t>(threadIdx.x);

    if (k < desc.n_tensors) {
        const int32_t rw = desc.row_u32[k];
        const int32_t rb = desc.row_bytes[k];
        const int64_t off_w = static_cast<int64_t>(desc.off_u32[k]);
        const uintptr_t raw_addr = static_cast<uintptr_t>(desc.tensor_ptrs[k]);

        if (rb == rw * 4) {
            int32_t* __restrict__ base_i32 = reinterpret_cast<int32_t*>(raw_addr);
            const int64_t env_base = static_cast<int64_t>(env_i) * static_cast<int64_t>(rw);
            const int64_t bk_base = bank_base + off_w;
            for (int32_t w = tid; w < rw; w += 64) {
                if constexpr (IS_RESTORE) {
                    base_i32[env_base + w] = bank_ptr[bk_base + w];
                } else {
                    bank_ptr[bk_base + w] = base_i32[env_base + w];
                }
            }
        } else {
            uint8_t* __restrict__ base_u8 = reinterpret_cast<uint8_t*>(raw_addr);
            uint8_t* __restrict__ bank_u8 = reinterpret_cast<uint8_t*>(bank_ptr + bank_base + off_w);
            const int64_t env_byte_base = static_cast<int64_t>(env_i) * static_cast<int64_t>(rb);
            if constexpr (!IS_RESTORE) {
                for (int32_t w = tid; w < rw; w += 64) {
                    bank_ptr[bank_base + off_w + w] = 0;
                }
                __syncthreads();
            }
            for (int32_t b = tid; b < rb; b += 64) {
                if constexpr (IS_RESTORE) {
                    base_u8[env_byte_base + b] = bank_u8[b];
                } else {
                    bank_u8[b] = base_u8[env_byte_base + b];
                }
            }
        }
    } else if (k == desc.n_tensors) {
        if (desc.n_pack_i32 == nullptr || desc.n_pack_rows <= 0) return;
        const int64_t bk_n = bank_base + static_cast<int64_t>(desc.n_pack_off);
        const int64_t se = static_cast<int64_t>(desc.stride_env);
        for (int32_t r = tid; r < desc.n_pack_rows; r += 64) {
            const int64_t soa_idx = static_cast<int64_t>(r) * se + env_i;
            if constexpr (IS_RESTORE) {
                desc.n_pack_i32[soa_idx] = bank_ptr[bk_n + r];
            } else {
                bank_ptr[bk_n + r] = desc.n_pack_i32[soa_idx];
            }
        }
    } else {
        if (desc.f_pack_i32 == nullptr || desc.f_pack_rows <= 0) return;
        const int64_t bk_f = bank_base + static_cast<int64_t>(desc.f_pack_off);
        const int64_t se = static_cast<int64_t>(desc.stride_env);
        for (int32_t r = tid; r < desc.f_pack_rows; r += 64) {
            const int64_t soa_idx = static_cast<int64_t>(r) * se + env_i;
            if constexpr (IS_RESTORE) {
                desc.f_pack_i32[soa_idx] = bank_ptr[bk_f + r];
            } else {
                bank_ptr[bk_f + r] = desc.f_pack_i32[soa_idx];
            }
        }
    }
}

// ============================================================================
// 2. Bank-to-Bank VRAM Gather / Scatter Kernel (non-aliased banks)
// ============================================================================
__global__ __launch_bounds__(256, 4) void snapshot_bank_gather_scatter_kernel(
    const int32_t* __restrict__ src_bank,
    const int32_t src_cap,
    int32_t* __restrict__ dst_bank,
    const int32_t dst_cap,
    const int32_t* __restrict__ src_idx,
    const int32_t* __restrict__ dst_idx,
    const int32_t count,
    const int32_t row_u32
) {
    const int32_t m = static_cast<int32_t>(blockIdx.x);
    if (m >= count) return;
    const int32_t s_i = src_idx[m];
    const int32_t d_i = dst_idx[m];
    if (s_i < 0 || s_i >= src_cap || d_i < 0 || d_i >= dst_cap) return;

    const int64_t s_base = static_cast<int64_t>(s_i) * static_cast<int64_t>(row_u32);
    const int64_t d_base = static_cast<int64_t>(d_i) * static_cast<int64_t>(row_u32);
    for (int32_t w = static_cast<int32_t>(blockIdx.y * blockDim.x + threadIdx.x);
         w < row_u32;
         w += static_cast<int32_t>(gridDim.y * blockDim.x)) {
        dst_bank[d_base + w] = src_bank[s_base + w];
    }
}

// ============================================================================
// 3. Rollout Metric Buffer Initialization Kernel
// ============================================================================
__global__ __launch_bounds__(128, 4) void orchestrator_init_metrics_kernel(
    const SimConfig cfg,
    const EnvView env,
    const RolloutMetricsDeviceView mv,
    const int32_t* __restrict__ active_mask,
    const int32_t* __restrict__ d_cfg_i32
) {
    const int32_t e = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    if (e >= cfg.envs) return;

    int32_t act = ((active_mask == nullptr) || (active_mask[e] != 0)) ? 1 : 0;
    const int64_t se = static_cast<int64_t>(cfg.stride_env);
    const int32_t ended0 = env.ended[e];
    const int32_t base_tick = d_cfg_i32[ORCH_CFG_BASE_TICK];
    const bool deact_done = (d_cfg_i32[ORCH_CFG_DEACTIVATE_DONE] != 0);

    mv.airborne_starts[e] = 0;
    mv.wall_hits[e] = 0;
    mv.heavy_slams[e] = 0;
    mv.max_wall_drop_kmh[e] = 0.0f;
    mv.rescues_base[e] = env.rescues[e];
    mv.rescues[e] = 0;
    mv.total_rescues[e] = env.rescues[e];
    mv.finish_tick[e] = -1;
    mv.done_step[e] = -1;
    mv.done_outcome[e] = 0;
    mv.race_ms[e] = env.race_ms[e];
    mv.eff_ms[e] = 999999.0f;
    mv.prog_m[e] = env.route_dist[e];
    mv.speed_kmh[e] = env.n_pack[57LL * se + e];
    mv.ps2_ticks[e] = 0;
    mv.rdown_ticks[e] = 0;

    if (deact_done && act != 0 && ended0 != 0) {
        mv.done_step[e] = 0;
        mv.done_outcome[e] = ended0;
        if (ended0 == 1) {
            mv.finish_tick[e] = base_tick;
            mv.eff_ms[e] = env.race_ms[e];
        }
        act = 0;
    }
    mv.active_cur[e] = act;
    mv.step_active[e] = 0;
}

// ============================================================================
// 4. Fused Pre-Tick 4-Wheel Grounded Airborne-Boost Audit Kernel (CUDA Graph Safe)
// ============================================================================
__global__ __launch_bounds__(128, 4) void orchestrator_pre_tick_audit_kernel(
    const SimConfig cfg,
    const EnvView env,
    const RolloutMetricsDeviceView mv,
    const int32_t* __restrict__ wk_step_i32,
    const int32_t step_in_chunk,
    const uint8_t audit_airborne,
    const int32_t* __restrict__ d_cfg_i32
) {
    const int32_t e = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    if (e >= cfg.envs) return;

    const int32_t valid_steps = d_cfg_i32[ORCH_CFG_VALID_STEPS];
    const int32_t is_active = ((step_in_chunk < valid_steps) && (mv.active_cur[e] != 0)) ? 1 : 0;
    mv.step_active[e] = is_active;
    if (is_active == 0) return;

    const int64_t se = static_cast<int64_t>(cfg.stride_env);
    const int64_t wk_off = static_cast<int64_t>(e) * 7;

    mv.spd_before[e] = env.n_pack[57LL * se + e];
    mv.prev_prog[e] = env.route_dist[e];

    const int32_t v0 = wk_step_i32[wk_off + 0];
    const int32_t v2 = wk_step_i32[wk_off + 2];
    const int32_t v3 = wk_step_i32[wk_off + 3];
    const int32_t v5 = wk_step_i32[wk_off + 5];
    const int32_t v6 = wk_step_i32[wk_off + 6];

    if ((v2 == 2) || (v3 == 2)) {
        mv.rdown_ticks[e] += 1;
    }

    if (audit_airborne != 0) {
        const int64_t h4 = static_cast<int64_t>(e) * 4;
        const bool grounded_4w =
            (env.hit[h4 + 0] > 0.5f) &&
            (env.hit[h4 + 1] > 0.5f) &&
            (env.hit[h4 + 2] > 0.5f) &&
            (env.hit[h4 + 3] > 0.5f);
        if (!grounded_4w) {
            const bool prev_h5 = (env.held_keys[wk_off + 5] != 0);
            const bool prev_h6 = (env.held_keys[wk_off + 6] != 0);
            const bool b50_pos = (env.n_pack[34LL * se + e] > 0.0f);
            const bool nitro_start = (v5 == 2) || (v5 == 3) || ((v5 == 1) && (!prev_h5));
            const bool exceed_start = (v6 == 2) || (v6 == 3) || ((v6 == 1) && (!prev_h6));
            const bool sboost_start = (v0 == 2) && b50_pos;
            if (nitro_start || exceed_start || sboost_start) {
                mv.airborne_starts[e] += 1;
            }
        }
    }
}

// ============================================================================
// 5. Fused Post-Tick Metric Reduction & Budget Deactivation Kernel (Strict IEEE-754)
// ============================================================================
__global__ __launch_bounds__(128, 4) void orchestrator_post_tick_reduce_kernel(
    const SimConfig cfg,
    const EnvView env,
    const RolloutMetricsDeviceView mv,
    const int32_t step_in_chunk,
    const int32_t* __restrict__ d_cfg_i32,
    const float* __restrict__ d_cfg_f32
) {
    const int32_t e = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
    if (e >= cfg.envs) return;
    if (mv.step_active[e] == 0) return;

    const int64_t se = static_cast<int64_t>(cfg.stride_env);
    const float cur_prog = env.route_dist[e];
    const float cur_spd = env.n_pack[57LL * se + e];
    const float cur_ps = env.n_pack[35LL * se + e];
    const float cur_rms = env.race_ms[e];

    mv.prog_m[e] = cur_prog;
    mv.speed_kmh[e] = cur_spd;
    mv.race_ms[e] = cur_rms;

    if (cur_ps == 2.0f) {
        mv.ps2_ticks[e] += 1;
    }

    const bool wall_hit =
        (env.dec_wall[e] != 0) ||
        (env.wall_flag[e] != 0) ||
        (env.f_pack[25LL * se + e] > 0.5f);
    if (wall_hit) {
        mv.wall_hits[e] += 1;
        const float wdrop = fmaxf(0.0f, __fsub_rn(mv.spd_before[e], cur_spd));
        if (wdrop > mv.max_wall_drop_kmh[e]) {
            mv.max_wall_drop_kmh[e] = wdrop;
        }
        if (wdrop > d_cfg_f32[ORCH_CFG_HEAVY_WALL_SLAM_KMH]) {
            mv.heavy_slams[e] += 1;
        }
    }

    const int32_t cur_tot_resc = env.rescues[e];
    if (cur_tot_resc > mv.total_rescues[e]) {
        mv.total_rescues[e] = cur_tot_resc;
    }
    int32_t delta_resc = cur_tot_resc - mv.rescues_base[e];
    if (delta_resc < 0) delta_resc = 0;
    if (delta_resc > mv.rescues[e]) {
        mv.rescues[e] = delta_resc;
    }

    const int32_t local_step_1b = d_cfg_i32[ORCH_CFG_CHUNK_OFFSET] + step_in_chunk + 1;
    const int32_t global_tick_1b = d_cfg_i32[ORCH_CFG_BASE_TICK] + local_step_1b;
    const int32_t ended_now = env.ended[e];

    if (ended_now != 0 && mv.done_step[e] < 0) {
        mv.done_step[e] = local_step_1b;
        mv.done_outcome[e] = ended_now;
        if (ended_now == 1) {
            mv.finish_tick[e] = global_tick_1b;
            const float fin_prog = d_cfg_f32[ORCH_CFG_FINISH_LINE_PROG];
            const float dt_ms = d_cfg_f32[ORCH_CFG_DECISION_DT_MS];
            const float dp = fmaxf(1e-6f, __fsub_rn(cur_prog, mv.prev_prog[e]));
            const float over = (fin_prog > 0.0f) ? fmaxf(0.0f, __fsub_rn(cur_prog, fin_prog)) : 0.0f;
            const float frac = fminf(1.0f, __fdiv_rn(over, dp));
            mv.eff_ms[e] = __fsub_rn(cur_rms, __fmul_rn(dt_ms, frac));
        }
        if (d_cfg_i32[ORCH_CFG_DEACTIVATE_DONE] != 0) {
            mv.active_cur[e] = 0;
        }
    }

    const int32_t max_wh = d_cfg_i32[ORCH_CFG_MAX_WALL_HITS];
    const int32_t max_rc = d_cfg_i32[ORCH_CFG_MAX_RESCUES];
    const int32_t max_ab = d_cfg_i32[ORCH_CFG_MAX_AIRBORNE_STARTS];
    const bool budget_failed =
        ((max_wh >= 0) && (mv.wall_hits[e] > max_wh)) ||
        ((max_rc >= 0) && (mv.rescues[e] > max_rc)) ||
        ((max_ab >= 0) && (mv.airborne_starts[e] > max_ab));

    if (budget_failed) {
        if (mv.done_step[e] < 0) {
            mv.done_step[e] = local_step_1b;
            mv.done_outcome[e] = -1;
        }
        if (d_cfg_i32[ORCH_CFG_DEACTIVATE_ON_FAIL] != 0) {
            mv.active_cur[e] = 0;
        }
    }
}

// ============================================================================
// 6. Warp-Cooperative Active Env Count Reduction Kernel (for Chunk Early-Stop)
// ============================================================================
__global__ __launch_bounds__(256, 4) void orchestrator_count_active_kernel(
    const int32_t* __restrict__ active_cur,
    const int32_t envs,
    int32_t* __restrict__ out_count
) {
    int32_t sum = 0;
    for (int32_t i = static_cast<int32_t>(blockIdx.x * blockDim.x + threadIdx.x);
         i < envs;
         i += static_cast<int32_t>(gridDim.x * blockDim.x)) {
        sum += (active_cur[i] != 0) ? 1 : 0;
    }
    #pragma unroll
    for (int offset = 16; offset > 0; offset >>= 1) {
        sum += __shfl_down_sync(0xFFFFFFFFu, sum, offset);
    }
    if ((threadIdx.x & 31u) == 0u && sum != 0) {
        atomicAdd(out_count, sum);
    }
}

// ============================================================================
// Host Launchers & Automatic Hook Registration
// ============================================================================
inline void host_launch_snapshot_xfer(
    const SnapshotBankDeviceDesc& desc,
    int32_t* bank_ptr,
    int32_t bank_cap,
    const int32_t* src_idx,
    const int32_t* dst_idx,
    int32_t count,
    bool is_restore,
    cudaStream_t stream
) {
    if (count <= 0) return;
    dim3 grid(static_cast<uint32_t>(count), static_cast<uint32_t>(desc.n_tensors + 2), 1u);
    if (is_restore) {
        snapshot_bank_pack_unpack_kernel<true><<<grid, 64, 0, stream>>>(
            desc, bank_ptr, bank_cap, src_idx, dst_idx, count
        );
    } else {
        snapshot_bank_pack_unpack_kernel<false><<<grid, 64, 0, stream>>>(
            desc, bank_ptr, bank_cap, src_idx, dst_idx, count
        );
    }
}

inline void host_launch_bank_gather_scatter(
    const int32_t* src_bank,
    int32_t src_cap,
    int32_t* dst_bank,
    int32_t dst_cap,
    const int32_t* src_idx,
    const int32_t* dst_idx,
    int32_t count,
    int32_t row_u32,
    cudaStream_t stream
) {
    if (count <= 0 || row_u32 <= 0) return;
    const uint32_t gy = static_cast<uint32_t>(std::min<int32_t>(64, (row_u32 + 255) / 256));
    dim3 grid(static_cast<uint32_t>(count), gy > 0 ? gy : 1u, 1u);
    snapshot_bank_gather_scatter_kernel<<<grid, 256, 0, stream>>>(
        src_bank, src_cap, dst_bank, dst_cap, src_idx, dst_idx, count, row_u32
    );
}

inline void host_launch_init_metrics(
    const SimConfig& cfg,
    const EnvView& env,
    const RolloutMetricsDeviceView& mv,
    const int32_t* active_mask,
    const int32_t* d_cfg_i32,
    cudaStream_t stream
) {
    if (cfg.envs <= 0) return;
    const int32_t grid = (cfg.envs + 127) / 128;
    orchestrator_init_metrics_kernel<<<grid, 128, 0, stream>>>(
        cfg, env, mv, active_mask, d_cfg_i32
    );
}

inline void host_launch_pre_tick_audit(
    const SimConfig& cfg,
    const EnvView& env,
    const RolloutMetricsDeviceView& mv,
    const int32_t* wk_step_i32,
    int32_t step_in_chunk,
    bool audit_airborne,
    const int32_t* d_cfg_i32,
    cudaStream_t stream
) {
    if (cfg.envs <= 0) return;
    const int32_t grid = (cfg.envs + 127) / 128;
    orchestrator_pre_tick_audit_kernel<<<grid, 128, 0, stream>>>(
        cfg, env, mv, wk_step_i32, step_in_chunk, audit_airborne ? 1u : 0u, d_cfg_i32
    );
}

inline void host_launch_post_tick_reduce(
    const SimConfig& cfg,
    const EnvView& env,
    const RolloutMetricsDeviceView& mv,
    int32_t step_in_chunk,
    const int32_t* d_cfg_i32,
    const float* d_cfg_f32,
    cudaStream_t stream
) {
    if (cfg.envs <= 0) return;
    const int32_t grid = (cfg.envs + 127) / 128;
    orchestrator_post_tick_reduce_kernel<<<grid, 128, 0, stream>>>(
        cfg, env, mv, step_in_chunk, d_cfg_i32, d_cfg_f32
    );
}

inline void host_launch_count_active(
    const int32_t* active_cur,
    int32_t envs,
    int32_t* out_count,
    cudaStream_t stream
) {
    cudaMemsetAsync(out_count, 0, sizeof(int32_t), stream);
    if (envs <= 0) return;
    const int32_t grid = std::min<int32_t>(64, (envs + 255) / 256);
    orchestrator_count_active_kernel<<<grid, 256, 0, stream>>>(active_cur, envs, out_count);
}

struct AutoRegisterSearchOrchestratorKernels {
    AutoRegisterSearchOrchestratorKernels() {
        SearchOrchestratorCudaHooks h{};
        h.launch_snapshot_xfer = &host_launch_snapshot_xfer;
        h.launch_bank_gather_scatter = &host_launch_bank_gather_scatter;
        h.launch_init_metrics = &host_launch_init_metrics;
        h.launch_pre_tick_audit = &host_launch_pre_tick_audit;
        h.launch_post_tick_reduce = &host_launch_post_tick_reduce;
        h.launch_count_active = &host_launch_count_active;
        register_search_orchestrator_cuda_kernels(h);
    }
};

static AutoRegisterSearchOrchestratorKernels g_auto_register_search_orchestrator_kernels{};

}  // namespace search_orch_kernels

}  // namespace kart_cuda

#endif  // defined(__CUDACC__)
