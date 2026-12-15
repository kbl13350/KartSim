#pragma once

#include <cuda_runtime.h>
#include <cstdint>

#include "kart_megakernel.h"

namespace kart_cuda {

// ============================================================================
// Pure-POD Device Descriptors & Optional Fused CUDA Kernel Hook Table
// (Safe to include in both host C++ and NVCC .cu translation units without
//  pulling <torch/extension.h> or Python headers into NVCC.)
// ============================================================================

// Device-resident integer config slot layout: d_cfg_i32[8]
enum OrchestratorCfgI32Slot : int32_t {
    ORCH_CFG_BASE_TICK = 0,
    ORCH_CFG_CHUNK_OFFSET = 1,
    ORCH_CFG_VALID_STEPS = 2,
    ORCH_CFG_MAX_WALL_HITS = 3,
    ORCH_CFG_MAX_RESCUES = 4,
    ORCH_CFG_MAX_AIRBORNE_STARTS = 5,
    ORCH_CFG_DEACTIVATE_DONE = 6,
    ORCH_CFG_DEACTIVATE_ON_FAIL = 7,
    ORCH_CFG_I32_COUNT = 8,
};

// Device-resident float config slot layout: d_cfg_f32[4]
enum OrchestratorCfgF32Slot : int32_t {
    ORCH_CFG_FINISH_LINE_PROG = 0,
    ORCH_CFG_HEAVY_WALL_SLAM_KMH = 1,
    ORCH_CFG_DECISION_DT_MS = 2,
    ORCH_CFG_RESERVED_F32 = 3,
    ORCH_CFG_F32_COUNT = 4,
};

struct SnapshotBankDeviceDesc {
    const int64_t* tensor_ptrs;  // [n_tensors] base device addresses of row-major tensors
    const int32_t* row_u32;      // [n_tensors] 32-bit int32 slots per env row in bank
    const int32_t* off_u32;      // [n_tensors] 32-bit int32 word offset within flat bank row
    const int32_t* row_bytes;    // [n_tensors] exact byte width per env row
    int32_t* n_pack_i32;         // nullable: [n_pack_rows, stride_env] viewed as int32
    int32_t* f_pack_i32;         // nullable: [f_pack_rows, stride_env] viewed as int32
    int32_t n_tensors;
    int32_t n_pack_rows;
    int32_t f_pack_rows;
    int32_t stride_env;
    int32_t n_pack_off;
    int32_t f_pack_off;
    int32_t total_u32;
    int32_t max_row_u32;
    int32_t envs;
};

struct RolloutMetricsConfig {
    int32_t base_tick = 0;
    float finish_line_prog = 0.0f;
    float heavy_wall_slam_kmh = 25.0f;
    int32_t max_wall_hits = -1;
    int32_t max_rescues = -1;
    int32_t max_airborne_starts = -1;
    uint8_t deactivate_done = 1;
    uint8_t deactivate_on_fail = 1;
    uint8_t audit_airborne = 1;
    uint8_t run_fast_tail = 1;
};

struct RolloutMetricsDeviceView {
    int32_t* active_cur;       // [B] i32: 1 if env is currently active, 0 if frozen/done/failed
    int32_t* step_active;      // [B] i32: active_cur & (step_in_chunk < d_cfg_i32[VALID_STEPS])
    int32_t* airborne_starts;  // [B] i32: count of airborne boost/exceed/sboost ignitions
    int32_t* wall_hits;        // [B] i32: count of wall-contact ticks
    int32_t* heavy_slams;      // [B] i32: count of wall hits with drop > heavy_wall_slam_kmh
    float* max_wall_drop_kmh;  // [B] f32: peak single-tick wall speed loss (km/h)
    int32_t* rescues_base;     // [B] i32: env.rescues[e] snapshot at rollout start
    int32_t* rescues;          // [B] i32: net rescues delta >= 0 during rollout
    int32_t* total_rescues;    // [B] i32: cumulative env.rescues[e]
    int32_t* finish_tick;      // [B] i32: 1-based global tick (base_tick + step) when ended == 1, else -1
    int32_t* done_step;        // [B] i32: 1-based rollout step (1..T, or 0 if pre-ended), else -1
    int32_t* done_outcome;     // [B] i32: 0=running, 1=finished, 2=fell, 3=stuck, -1=budget_failed
    float* race_ms;            // [B] f32: terminal or latest race_ms
    float* eff_ms;             // [B] f32: sub-tick interpolated finish time (ms), 999999.0f if unfinished
    float* prog_m;             // [B] f32: route_dist progress in metres (frozen upon deactivation)
    float* speed_kmh;          // [B] f32: n_pack[57] speed in km/h (frozen upon deactivation)
    float* spd_before;         // [B] f32: pre-tick speed scratch
    float* prev_prog;          // [B] f32: pre-tick route_dist scratch
    int32_t* ps2_ticks;        // [B] i32: drift-boost (ps == 2) tick count
    int32_t* rdown_ticks;      // [B] i32: #313 repeat_down steer tick count
};

struct SearchOrchestratorCudaHooks {
    void (*launch_snapshot_xfer)(
        const SnapshotBankDeviceDesc& desc,
        int32_t* bank_ptr,
        int32_t bank_cap,
        const int32_t* src_idx,
        const int32_t* dst_idx,
        int32_t count,
        bool is_restore,
        cudaStream_t stream
    ) = nullptr;

    void (*launch_bank_gather_scatter)(
        const int32_t* src_bank,
        int32_t src_cap,
        int32_t* dst_bank,
        int32_t dst_cap,
        const int32_t* src_idx,
        const int32_t* dst_idx,
        int32_t count,
        int32_t row_u32,
        cudaStream_t stream
    ) = nullptr;

    void (*launch_init_metrics)(
        const SimConfig& cfg,
        const EnvView& env,
        const RolloutMetricsDeviceView& mv,
        const int32_t* active_mask,
        const int32_t* d_cfg_i32,
        cudaStream_t stream
    ) = nullptr;

    void (*launch_pre_tick_audit)(
        const SimConfig& cfg,
        const EnvView& env,
        const RolloutMetricsDeviceView& mv,
        const int32_t* wk_step_i32,
        int32_t step_in_chunk,
        bool audit_airborne,
        const int32_t* d_cfg_i32,
        cudaStream_t stream
    ) = nullptr;

    void (*launch_post_tick_reduce)(
        const SimConfig& cfg,
        const EnvView& env,
        const RolloutMetricsDeviceView& mv,
        int32_t step_in_chunk,
        const int32_t* d_cfg_i32,
        const float* d_cfg_f32,
        cudaStream_t stream
    ) = nullptr;

    void (*launch_count_active)(
        const int32_t* active_cur,
        int32_t envs,
        int32_t* out_count,
        cudaStream_t stream
    ) = nullptr;
};

inline SearchOrchestratorCudaHooks& search_orchestrator_cuda_hooks() {
    static SearchOrchestratorCudaHooks hooks{};
    return hooks;
}

inline void register_search_orchestrator_cuda_kernels(const SearchOrchestratorCudaHooks& h) {
    search_orchestrator_cuda_hooks() = h;
}

}  // namespace kart_cuda

// ============================================================================
// Host C++ / LibTorch Orchestration Layer (compiled in kart_cuda_ext.cpp)
// ============================================================================
#if !defined(__CUDACC__) || defined(KART_SEARCH_ORCHESTRATOR_WITH_TORCH)

#include <torch/extension.h>
#include <ATen/ATen.h>
#include <c10/cuda/CUDAGuard.h>
#include <c10/cuda/CUDAStream.h>

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <map>
#include <memory>
#include <string>
#include <tuple>
#include <unordered_set>
#include <utility>
#include <vector>

namespace kart_cuda {

namespace py = pybind11;

#define KART_CUDA_CHECK(expr)                                                  \
    do {                                                                       \
        cudaError_t _err = (expr);                                             \
        TORCH_CHECK(_err == cudaSuccess, "CUDA error in ", #expr, ": ",        \
                    cudaGetErrorString(_err));                                 \
    } while (0)

// ----------------------------------------------------------------------------
// KartSnapshotBank: Pure-VRAM Flat Snapshot Save / Restore / Gather / Scatter
// (Map-agnostic & kart-agnostic; 0-ULP bitwise exact; zero Python loops)
// ----------------------------------------------------------------------------
class KartSnapshotBank {
public:
    KartSnapshotBank(
        const std::vector<at::Tensor>& row_major_tensors,
        int32_t envs,
        const c10::optional<at::Tensor>& n_pack = c10::nullopt,
        const c10::optional<at::Tensor>& f_pack = c10::nullopt
    ) {
        rebind(row_major_tensors, envs, n_pack, f_pack);
    }

    void rebind(
        const std::vector<at::Tensor>& row_major_tensors,
        int32_t envs,
        const c10::optional<at::Tensor>& n_pack = c10::nullopt,
        const c10::optional<at::Tensor>& f_pack = c10::nullopt
    ) {
        TORCH_CHECK(envs > 0, "KartSnapshotBank envs must be > 0, got ", envs);
        envs_ = envs;

        row_tensors_.clear();
        row_u32_host_.clear();
        off_u32_host_.clear();
        row_bytes_host_.clear();

        bool found_dev = false;
        std::unordered_set<uintptr_t> seen_ptrs;
        int32_t cur_off = 0;
        int32_t max_rw = 64;

        for (size_t idx = 0; idx < row_major_tensors.size(); ++idx) {
            const at::Tensor& t = row_major_tensors[idx];
            TORCH_CHECK(t.defined(), "KartSnapshotBank tensor[", idx, "] is undefined");
            TORCH_CHECK(t.is_cuda(), "KartSnapshotBank tensor[", idx, "] must be on CUDA");
            if (!found_dev) {
                device_index_ = t.get_device();
                found_dev = true;
            } else {
                TORCH_CHECK(t.get_device() == device_index_,
                            "KartSnapshotBank tensor[", idx, "] device mismatch");
            }
            TORCH_CHECK(t.dim() >= 1 && t.size(0) >= envs_,
                        "KartSnapshotBank tensor[", idx, "] size(0) < envs");
            at::Tensor t_slice = (t.size(0) == envs_) ? t : t.slice(0, 0, envs_);
            TORCH_CHECK(t_slice.is_contiguous(),
                        "KartSnapshotBank tensor[", idx, "] slice[:envs] must be contiguous");

            const uintptr_t raw_ptr = reinterpret_cast<uintptr_t>(t_slice.data_ptr());
            if (seen_ptrs.find(raw_ptr) != seen_ptrs.end()) {
                continue;
            }
            seen_ptrs.insert(raw_ptr);

            const int64_t elems_per_env = t_slice.numel() / envs_;
            const int64_t rb64 = elems_per_env * static_cast<int64_t>(t_slice.element_size());
            TORCH_CHECK(rb64 > 0 && rb64 <= INT32_MAX,
                        "Invalid per-env byte size in KartSnapshotBank tensor[", idx, "]");
            const int32_t rb = static_cast<int32_t>(rb64);
            const int32_t rw = (rb + 3) / 4;

            row_tensors_.push_back(t_slice);
            row_u32_host_.push_back(rw);
            off_u32_host_.push_back(cur_off);
            row_bytes_host_.push_back(rb);
            if (rw > max_rw) max_rw = rw;
            cur_off += rw;
        }

        has_n_pack_ = false;
        n_pack_rows_ = 0;
        stride_env_ = envs_;
        n_pack_off_ = cur_off;
        if (n_pack.has_value() && n_pack->defined()) {
            const at::Tensor& np = *n_pack;
            TORCH_CHECK(np.is_cuda(), "n_pack must be on CUDA");
            if (!found_dev) {
                device_index_ = np.get_device();
                found_dev = true;
            } else {
                TORCH_CHECK(np.get_device() == device_index_, "n_pack device mismatch");
            }
            TORCH_CHECK(np.dim() == 2 && np.size(1) >= envs_ && np.stride(1) == 1 && np.element_size() == 4,
                        "n_pack must be 2D 4-byte SoA with size(1) >= envs and stride(1) == 1");
            n_pack_t_ = np;
            has_n_pack_ = true;
            n_pack_rows_ = static_cast<int32_t>(np.size(0));
            stride_env_ = static_cast<int32_t>(np.stride(0));
            cur_off += n_pack_rows_;
        }

        has_f_pack_ = false;
        f_pack_rows_ = 0;
        f_pack_off_ = cur_off;
        if (f_pack.has_value() && f_pack->defined()) {
            const at::Tensor& fp = *f_pack;
            TORCH_CHECK(fp.is_cuda(), "f_pack must be on CUDA");
            if (!found_dev) {
                device_index_ = fp.get_device();
                found_dev = true;
            } else {
                TORCH_CHECK(fp.get_device() == device_index_, "f_pack device mismatch");
            }
            TORCH_CHECK(fp.dim() == 2 && fp.size(1) >= envs_ && fp.stride(1) == 1 && fp.element_size() == 4,
                        "f_pack must be 2D 4-byte SoA with size(1) >= envs and stride(1) == 1");
            if (has_n_pack_) {
                TORCH_CHECK(static_cast<int32_t>(fp.stride(0)) == stride_env_,
                            "n_pack and f_pack stride(0) mismatch");
            } else {
                stride_env_ = static_cast<int32_t>(fp.stride(0));
            }
            f_pack_t_ = fp;
            has_f_pack_ = true;
            f_pack_rows_ = static_cast<int32_t>(fp.size(0));
            cur_off += f_pack_rows_;
        }

        TORCH_CHECK(found_dev && cur_off > 0, "KartSnapshotBank requires at least one state tensor");
        total_u32_ = cur_off;
        max_row_u32_ = ((max_rw + 63) / 64) * 64;

        c10::cuda::CUDAGuard guard(device_index_);
        auto opts_i32 = at::TensorOptions().dtype(at::kInt).device(at::kCUDA, device_index_);
        auto opts_i64 = at::TensorOptions().dtype(at::kLong).device(at::kCUDA, device_index_);

        const int64_t nt = static_cast<int64_t>(row_tensors_.size());
        std::vector<int64_t> ptrs_host(row_tensors_.size());
        for (size_t i = 0; i < row_tensors_.size(); ++i) {
            ptrs_host[i] = static_cast<int64_t>(reinterpret_cast<uintptr_t>(row_tensors_[i].data_ptr()));
        }

        if (nt > 0) {
            ptrs_gpu_ = at::from_blob(ptrs_host.data(), {nt}, at::kLong).to(opts_i64).contiguous();
            row_u32_gpu_ = at::from_blob(row_u32_host_.data(), {nt}, at::kInt).to(opts_i32).contiguous();
            off_u32_gpu_ = at::from_blob(off_u32_host_.data(), {nt}, at::kInt).to(opts_i32).contiguous();
            row_bytes_gpu_ = at::from_blob(row_bytes_host_.data(), {nt}, at::kInt).to(opts_i32).contiguous();
        } else {
            ptrs_gpu_ = at::zeros({1}, opts_i64);
            row_u32_gpu_ = at::zeros({1}, opts_i32);
            off_u32_gpu_ = at::zeros({1}, opts_i32);
            row_bytes_gpu_ = at::zeros({1}, opts_i32);
        }

        arange_envs_i32_ = at::arange(envs_, opts_i32);
        arange_envs_i64_ = at::arange(envs_, opts_i64);
        zeros_envs_i32_ = at::zeros({envs_}, opts_i32);
        zeros_envs_i64_ = at::zeros({envs_}, opts_i64);
    }

    int32_t num_envs() const { return envs_; }
    int32_t row_u32() const { return total_u32_; }
    int32_t num_tensors() const { return static_cast<int32_t>(row_tensors_.size()); }
    int32_t device_index() const { return device_index_; }

    at::Tensor alloc_bank(int64_t capacity) const {
        TORCH_CHECK(capacity >= 0, "SnapshotBank capacity must be >= 0, got ", capacity);
        c10::cuda::CUDAGuard guard(device_index_);
        return at::empty({capacity, static_cast<int64_t>(total_u32_)},
                         at::TensorOptions().dtype(at::kInt).device(at::kCUDA, device_index_));
    }

    at::Tensor save(
        const c10::optional<at::Tensor>& bank_opt = c10::nullopt,
        const c10::optional<at::Tensor>& env_indices_opt = c10::nullopt,
        const c10::optional<at::Tensor>& bank_indices_opt = c10::nullopt
    ) {
        c10::cuda::CUDAGuard guard(device_index_);
        at::Tensor src_i64 = env_indices_opt.has_value() && env_indices_opt->defined()
            ? norm_idx_i64(*env_indices_opt)
            : arange_envs_i64_;
        const int64_t M = src_i64.numel();

        at::Tensor bank;
        at::Tensor dst_i64;
        if (!bank_opt.has_value() || !bank_opt->defined()) {
            bank = alloc_bank(M);
            dst_i64 = at::arange(M, at::TensorOptions().dtype(at::kLong).device(at::kCUDA, device_index_));
        } else {
            bank = *bank_opt;
            check_bank(bank, "bank");
            if (!bank_indices_opt.has_value() || !bank_indices_opt->defined()) {
                TORCH_CHECK(bank.size(0) >= M, "SnapshotBank capacity ", bank.size(0), " < ", M);
                dst_i64 = (M == envs_)
                    ? arange_envs_i64_
                    : at::arange(M, at::TensorOptions().dtype(at::kLong).device(at::kCUDA, device_index_));
            } else {
                dst_i64 = norm_idx_i64(*bank_indices_opt);
                TORCH_CHECK(dst_i64.numel() == M,
                            "bank_indices len ", dst_i64.numel(), " != env_indices len ", M);
            }
        }
        if (M <= 0) return bank;

        auto& hooks = search_orchestrator_cuda_hooks();
        if (hooks.launch_snapshot_xfer != nullptr) {
            at::Tensor src_i32 = src_i64.to(at::kInt).contiguous();
            at::Tensor dst_i32 = dst_i64.to(at::kInt).contiguous();
            cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
            hooks.launch_snapshot_xfer(
                make_device_desc(),
                bank.data_ptr<int32_t>(),
                static_cast<int32_t>(bank.size(0)),
                src_i32.data_ptr<int32_t>(),
                dst_i32.data_ptr<int32_t>(),
                static_cast<int32_t>(M),
                /*is_restore=*/false,
                stream
            );
            return bank;
        }

        const bool full_ident_src = (!env_indices_opt.has_value() || !env_indices_opt->defined()) && (M == envs_);
        const bool contig_prefix_dst = (!bank_indices_opt.has_value() || !bank_indices_opt->defined());

        at::Tensor stage = contig_prefix_dst
            ? bank.slice(0, 0, M)
            : at::empty({M, static_cast<int64_t>(total_u32_)}, bank.options());

        for (size_t k = 0; k < row_tensors_.size(); ++k) {
            const int32_t off_w = off_u32_host_[k];
            const int32_t rw = row_u32_host_[k];
            const int32_t rb = row_bytes_host_[k];
            at::Tensor dst_col = stage.slice(1, off_w, off_w + rw);
            at::Tensor src_rows = full_ident_src ? row_tensors_[k] : row_tensors_[k].index_select(0, src_i64);
            copy_rows_to_bank_slice(src_rows, dst_col, M, rw, rb);
        }

        if (has_n_pack_) {
            at::Tensor np_i32 = view_as_i32_2d_soa(n_pack_t_, n_pack_rows_);
            at::Tensor cols = full_ident_src ? np_i32.slice(1, 0, envs_) : np_i32.index_select(1, src_i64);
            stage.slice(1, n_pack_off_, n_pack_off_ + n_pack_rows_).copy_(cols.transpose(0, 1));
        }
        if (has_f_pack_) {
            at::Tensor fp_i32 = view_as_i32_2d_soa(f_pack_t_, f_pack_rows_);
            at::Tensor cols = full_ident_src ? fp_i32.slice(1, 0, envs_) : fp_i32.index_select(1, src_i64);
            stage.slice(1, f_pack_off_, f_pack_off_ + f_pack_rows_).copy_(cols.transpose(0, 1));
        }

        if (!contig_prefix_dst) {
            bank.index_copy_(0, dst_i64, stage);
        }
        return bank;
    }

    void restore(
        const at::Tensor& bank,
        const c10::optional<at::Tensor>& src_indices_opt = c10::nullopt,
        const c10::optional<at::Tensor>& dst_indices_opt = c10::nullopt
    ) {
        c10::cuda::CUDAGuard guard(device_index_);
        check_bank(bank, "bank");
        const int64_t snap_count = bank.size(0);

        const bool has_src = src_indices_opt.has_value() && src_indices_opt->defined();
        const bool has_dst = dst_indices_opt.has_value() && dst_indices_opt->defined();

        at::Tensor s_i64;
        at::Tensor d_i64;
        bool full_dst = false;

        if (!has_src && !has_dst) {
            full_dst = true;
            d_i64 = arange_envs_i64_;
            if (snap_count == envs_) {
                s_i64 = arange_envs_i64_;
            } else if (snap_count == 1) {
                s_i64 = zeros_envs_i64_;
            } else {
                TORCH_CHECK(false, "Snapshot size ", snap_count, " != env count ", envs_);
            }
        } else if (!has_dst) {
            full_dst = true;
            d_i64 = arange_envs_i64_;
            s_i64 = norm_idx_i64(*src_indices_opt);
            if (s_i64.numel() == 1 && envs_ > 1) {
                s_i64 = s_i64.expand({envs_}).contiguous();
            } else {
                TORCH_CHECK(s_i64.numel() == envs_,
                            "src_indices len ", s_i64.numel(), " != env count ", envs_);
            }
        } else if (!has_src) {
            d_i64 = norm_idx_i64(*dst_indices_opt);
            const int64_t M = d_i64.numel();
            if (snap_count == 1) {
                s_i64 = at::zeros({M}, d_i64.options());
            } else if (snap_count == M) {
                s_i64 = at::arange(M, d_i64.options());
            } else {
                TORCH_CHECK(false, "Snapshot size ", snap_count, " != dst_indices len ", M);
            }
        } else {
            d_i64 = norm_idx_i64(*dst_indices_opt);
            const int64_t M = d_i64.numel();
            s_i64 = norm_idx_i64(*src_indices_opt);
            if (s_i64.numel() == 1 && M > 1) {
                s_i64 = s_i64.expand({M}).contiguous();
            } else {
                TORCH_CHECK(s_i64.numel() == M,
                            "src_indices len ", s_i64.numel(), " != dst_indices len ", M);
            }
        }

        const int64_t M = d_i64.numel();
        if (M <= 0) return;

        auto& hooks = search_orchestrator_cuda_hooks();
        if (hooks.launch_snapshot_xfer != nullptr) {
            at::Tensor src_i32 = s_i64.to(at::kInt).contiguous();
            at::Tensor dst_i32 = d_i64.to(at::kInt).contiguous();
            cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
            hooks.launch_snapshot_xfer(
                make_device_desc(),
                const_cast<int32_t*>(bank.data_ptr<int32_t>()),
                static_cast<int32_t>(snap_count),
                src_i32.data_ptr<int32_t>(),
                dst_i32.data_ptr<int32_t>(),
                static_cast<int32_t>(M),
                /*is_restore=*/true,
                stream
            );
            return;
        }

        const bool direct_ident_bank = (!has_src && !has_dst && snap_count == envs_);
        at::Tensor rows = direct_ident_bank
            ? bank
            : ((!has_src && snap_count == 1 && full_dst)
                   ? bank.expand({envs_, static_cast<int64_t>(total_u32_)})
                   : bank.index_select(0, s_i64));

        for (size_t k = 0; k < row_tensors_.size(); ++k) {
            const int32_t off_w = off_u32_host_[k];
            const int32_t rw = row_u32_host_[k];
            const int32_t rb = row_bytes_host_[k];
            at::Tensor src_col = rows.slice(1, off_w, off_w + rw);
            restore_bank_slice_to_rows(src_col, row_tensors_[k], full_dst, d_i64, M, rw, rb);
        }

        if (has_n_pack_) {
            at::Tensor np_i32 = view_as_i32_2d_soa(n_pack_t_, n_pack_rows_);
            at::Tensor src_np = rows.slice(1, n_pack_off_, n_pack_off_ + n_pack_rows_).transpose(0, 1);
            if (full_dst) {
                np_i32.slice(1, 0, envs_).copy_(src_np);
            } else {
                np_i32.index_copy_(1, d_i64, src_np.contiguous());
            }
        }
        if (has_f_pack_) {
            at::Tensor fp_i32 = view_as_i32_2d_soa(f_pack_t_, f_pack_rows_);
            at::Tensor src_fp = rows.slice(1, f_pack_off_, f_pack_off_ + f_pack_rows_).transpose(0, 1);
            if (full_dst) {
                fp_i32.slice(1, 0, envs_).copy_(src_fp);
            } else {
                fp_i32.index_copy_(1, d_i64, src_fp.contiguous());
            }
        }
    }

    at::Tensor gather(
        const at::Tensor& src_bank,
        const at::Tensor& src_indices,
        const c10::optional<at::Tensor>& dst_bank_opt = c10::nullopt
    ) {
        c10::cuda::CUDAGuard guard(device_index_);
        check_bank(src_bank, "src_bank");
        at::Tensor s_i64 = norm_idx_i64(src_indices);
        const int64_t M = s_i64.numel();

        if (!dst_bank_opt.has_value() || !dst_bank_opt->defined()) {
            if (M == 0) return alloc_bank(0);
            return src_bank.index_select(0, s_i64).contiguous();
        }

        at::Tensor dst_bank = *dst_bank_opt;
        check_bank(dst_bank, "dst_bank");
        TORCH_CHECK(dst_bank.size(0) >= M, "dst_bank capacity ", dst_bank.size(0), " < ", M);
        if (M == 0) return dst_bank;

        at::Tensor gathered = src_bank.index_select(0, s_i64);
        dst_bank.slice(0, 0, M).copy_(gathered);
        return dst_bank;
    }

    at::Tensor scatter(
        const at::Tensor& src_bank,
        const at::Tensor& dst_bank_in,
        const c10::optional<at::Tensor>& src_indices_opt = c10::nullopt,
        const c10::optional<at::Tensor>& dst_indices_opt = c10::nullopt
    ) {
        c10::cuda::CUDAGuard guard(device_index_);
        at::Tensor dst_bank = dst_bank_in;
        check_bank(src_bank, "src_bank");
        check_bank(dst_bank, "dst_bank");

        const bool has_src = src_indices_opt.has_value() && src_indices_opt->defined();
        const bool has_dst = dst_indices_opt.has_value() && dst_indices_opt->defined();

        at::Tensor d_i64 = has_dst
            ? norm_idx_i64(*dst_indices_opt)
            : at::arange(dst_bank.size(0),
                         at::TensorOptions().dtype(at::kLong).device(at::kCUDA, device_index_));
        const int64_t M = d_i64.numel();
        if (M == 0) return dst_bank;

        at::Tensor s_i64;
        if (has_src) {
            s_i64 = norm_idx_i64(*src_indices_opt);
            if (s_i64.numel() == 1 && M > 1) {
                s_i64 = s_i64.expand({M}).contiguous();
            } else {
                TORCH_CHECK(s_i64.numel() == M,
                            "src_indices len ", s_i64.numel(), " != dst_indices len ", M);
            }
        } else {
            if (src_bank.size(0) == 1 && M > 1) {
                s_i64 = at::zeros({M}, d_i64.options());
            } else {
                TORCH_CHECK(src_bank.size(0) >= M,
                            "src_bank capacity ", src_bank.size(0), " < ", M);
                s_i64 = at::arange(M, d_i64.options());
            }
        }

        const bool aliased = (src_bank.data_ptr() == dst_bank.data_ptr());
        auto& hooks = search_orchestrator_cuda_hooks();
        if (!aliased && hooks.launch_bank_gather_scatter != nullptr) {
            at::Tensor src_i32 = s_i64.to(at::kInt).contiguous();
            at::Tensor dst_i32 = d_i64.to(at::kInt).contiguous();
            cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();
            hooks.launch_bank_gather_scatter(
                src_bank.data_ptr<int32_t>(),
                static_cast<int32_t>(src_bank.size(0)),
                dst_bank.data_ptr<int32_t>(),
                static_cast<int32_t>(dst_bank.size(0)),
                src_i32.data_ptr<int32_t>(),
                dst_i32.data_ptr<int32_t>(),
                static_cast<int32_t>(M),
                total_u32_,
                stream
            );
            return dst_bank;
        }

        // index_select allocates a fresh contiguous staging buffer, guaranteeing
        // race-free semantics even when src_bank aliases dst_bank with overlapping indices.
        at::Tensor staged = src_bank.index_select(0, s_i64).contiguous();
        if (!has_dst && M == dst_bank.size(0)) {
            dst_bank.copy_(staged);
        } else {
            dst_bank.index_copy_(0, d_i64, staged);
        }
        return dst_bank;
    }

    at::Tensor clone_slots(
        const at::Tensor& bank,
        const at::Tensor& src_indices,
        const at::Tensor& dst_indices
    ) {
        return scatter(bank, bank, src_indices, dst_indices);
    }

private:
    SnapshotBankDeviceDesc make_device_desc() const {
        SnapshotBankDeviceDesc d{};
        d.tensor_ptrs = ptrs_gpu_.data_ptr<int64_t>();
        d.row_u32 = row_u32_gpu_.data_ptr<int32_t>();
        d.off_u32 = off_u32_gpu_.data_ptr<int32_t>();
        d.row_bytes = row_bytes_gpu_.data_ptr<int32_t>();
        d.n_pack_i32 = has_n_pack_ ? reinterpret_cast<int32_t*>(n_pack_t_.data_ptr()) : nullptr;
        d.f_pack_i32 = has_f_pack_ ? reinterpret_cast<int32_t*>(f_pack_t_.data_ptr()) : nullptr;
        d.n_tensors = static_cast<int32_t>(row_tensors_.size());
        d.n_pack_rows = n_pack_rows_;
        d.f_pack_rows = f_pack_rows_;
        d.stride_env = stride_env_;
        d.n_pack_off = n_pack_off_;
        d.f_pack_off = f_pack_off_;
        d.total_u32 = total_u32_;
        d.max_row_u32 = max_row_u32_;
        d.envs = envs_;
        return d;
    }

    void check_bank(const at::Tensor& bank, const char* name) const {
        TORCH_CHECK(bank.defined() && bank.is_cuda() && bank.get_device() == device_index_,
                    name, " must be on CUDA device ", device_index_);
        TORCH_CHECK(bank.scalar_type() == at::kInt && bank.is_contiguous(),
                    name, " must be contiguous int32");
        TORCH_CHECK(bank.dim() == 2 && bank.size(1) == total_u32_,
                    name, " shape must be (*, ", total_u32_, "), got (",
                    bank.dim() >= 1 ? bank.size(0) : -1, ", ",
                    bank.dim() >= 2 ? bank.size(1) : -1, ")");
    }

    at::Tensor norm_idx_i64(const at::Tensor& idx) const {
        TORCH_CHECK(idx.defined(), "Index tensor must be defined");
        at::Tensor t = (idx.is_cuda() && idx.get_device() == device_index_ && idx.scalar_type() == at::kLong)
            ? idx
            : idx.to(at::TensorOptions().dtype(at::kLong).device(at::kCUDA, device_index_), /*non_blocking=*/idx.is_cuda());
        return (t.dim() == 0) ? t.unsqueeze(0).contiguous() : t.reshape({-1}).contiguous();
    }

    static at::Tensor view_as_i32_2d_soa(const at::Tensor& t, int32_t rows) {
        return at::from_blob(
            t.data_ptr(),
            {static_cast<int64_t>(rows), t.size(1)},
            {t.stride(0), 1},
            at::TensorOptions().dtype(at::kInt).device(t.device())
        );
    }

    static void copy_rows_to_bank_slice(
        const at::Tensor& src_rows,
        at::Tensor& dst_col,
        int64_t M,
        int32_t rw,
        int32_t rb
    ) {
        at::Tensor contig_src = src_rows.is_contiguous() ? src_rows : src_rows.contiguous();
        if (rb == rw * 4) {
            at::Tensor flat_i32 = at::from_blob(
                contig_src.data_ptr(),
                {M, static_cast<int64_t>(rw)},
                at::TensorOptions().dtype(at::kInt).device(contig_src.device())
            );
            dst_col.copy_(flat_i32);
        } else {
            dst_col.zero_();
            at::Tensor src_u8 = at::from_blob(
                contig_src.data_ptr(),
                {M, static_cast<int64_t>(rb)},
                at::TensorOptions().dtype(at::kByte).device(contig_src.device())
            );
            at::Tensor dst_contig = at::zeros({M, static_cast<int64_t>(rw * 4)}, src_u8.options());
            dst_contig.slice(1, 0, rb).copy_(src_u8);
            at::Tensor dst_as_i32 = at::from_blob(
                dst_contig.data_ptr(),
                {M, static_cast<int64_t>(rw)},
                at::TensorOptions().dtype(at::kInt).device(contig_src.device())
            );
            dst_col.copy_(dst_as_i32);
        }
    }

    static void restore_bank_slice_to_rows(
        const at::Tensor& src_col,
        at::Tensor& dst_rows,
        bool full_dst,
        const at::Tensor& d_i64,
        int64_t M,
        int32_t rw,
        int32_t rb
    ) {
        at::Tensor contig_col = src_col.is_contiguous() ? src_col : src_col.contiguous();
        if (rb == rw * 4) {
            at::Tensor dst_i32 = at::from_blob(
                dst_rows.data_ptr(),
                {dst_rows.size(0), static_cast<int64_t>(rw)},
                at::TensorOptions().dtype(at::kInt).device(dst_rows.device())
            );
            at::Tensor src_i32 = at::from_blob(
                contig_col.data_ptr(),
                {M, static_cast<int64_t>(rw)},
                at::TensorOptions().dtype(at::kInt).device(dst_rows.device())
            );
            if (full_dst) {
                dst_i32.copy_(src_i32);
            } else {
                dst_i32.index_copy_(0, d_i64, src_i32);
            }
        } else {
            at::Tensor src_u8_padded = at::from_blob(
                contig_col.data_ptr(),
                {M, static_cast<int64_t>(rw * 4)},
                at::TensorOptions().dtype(at::kByte).device(dst_rows.device())
            );
            at::Tensor src_u8 = src_u8_padded.slice(1, 0, rb).contiguous();
            at::Tensor dst_u8 = at::from_blob(
                dst_rows.data_ptr(),
                {dst_rows.size(0), static_cast<int64_t>(rb)},
                at::TensorOptions().dtype(at::kByte).device(dst_rows.device())
            );
            if (full_dst) {
                dst_u8.copy_(src_u8);
            } else {
                dst_u8.index_copy_(0, d_i64, src_u8);
            }
        }
    }

    int device_index_ = 0;
    int32_t envs_ = 0;
    int32_t total_u32_ = 0;
    int32_t max_row_u32_ = 64;
    int32_t n_pack_rows_ = 0;
    int32_t f_pack_rows_ = 0;
    int32_t stride_env_ = 0;
    int32_t n_pack_off_ = 0;
    int32_t f_pack_off_ = 0;
    bool has_n_pack_ = false;
    bool has_f_pack_ = false;

    std::vector<at::Tensor> row_tensors_;
    std::vector<int32_t> row_u32_host_;
    std::vector<int32_t> off_u32_host_;
    std::vector<int32_t> row_bytes_host_;

    at::Tensor n_pack_t_;
    at::Tensor f_pack_t_;
    at::Tensor ptrs_gpu_;
    at::Tensor row_u32_gpu_;
    at::Tensor off_u32_gpu_;
    at::Tensor row_bytes_gpu_;
    at::Tensor arange_envs_i32_;
    at::Tensor arange_envs_i64_;
    at::Tensor zeros_envs_i32_;
    at::Tensor zeros_envs_i64_;
};

// ----------------------------------------------------------------------------
// KartSearchOrchestrator: C++ Multi-Step Rollout + CUDA Graph + Early-Stop
// ----------------------------------------------------------------------------
template <typename ContextT>
class KartSearchOrchestratorT {
public:
    KartSearchOrchestratorT(
        ContextT* ctx,
        const py::dict& env_d,
        std::shared_ptr<KartSnapshotBank> snap_bank = nullptr
    ) {
        rebind(ctx, env_d, std::move(snap_bank));
    }

    ~KartSearchOrchestratorT() {
        destroy_cuda_resources();
    }

    KartSearchOrchestratorT(const KartSearchOrchestratorT&) = delete;
    KartSearchOrchestratorT& operator=(const KartSearchOrchestratorT&) = delete;

    void rebind(
        ContextT* ctx,
        const py::dict& env_d,
        std::shared_ptr<KartSnapshotBank> snap_bank = nullptr
    ) {
        TORCH_CHECK(ctx != nullptr, "KartSearchOrchestrator requires a non-null KartCudaContext");
        reset_graphs();
        ctx_ = ctx;
        snap_bank_ = std::move(snap_bank);
        device_index_ = ctx_->device_index();
        envs_ = ctx_->cfg().envs;
        TORCH_CHECK(envs_ > 0, "KartSearchOrchestrator envs must be > 0");

        c10::cuda::CUDAGuard guard(device_index_);

        auto req_t = [&](const char* key) -> at::Tensor {
            TORCH_CHECK(env_d.contains(key), "KartSearchOrchestrator env_d missing key: ", key);
            at::Tensor t = env_d[key].cast<at::Tensor>();
            TORCH_CHECK(t.is_cuda() && t.get_device() == device_index_,
                        "env_d['", key, "'] device mismatch");
            return t;
        };

        env_route_dist_t_ = req_t("route_dist").slice(0, 0, envs_);
        env_race_ms_t_ = req_t("race_ms").slice(0, 0, envs_);
        env_ended_t_ = req_t("ended").slice(0, 0, envs_);
        env_dec_wall_t_ = req_t("dec_wall").slice(0, 0, envs_);
        env_wall_flag_t_ = req_t("wall_flag").slice(0, 0, envs_);
        env_rescues_t_ = req_t("rescues").slice(0, 0, envs_);
        env_held_keys_t_ = req_t("held_keys").slice(0, 0, envs_);
        env_hit_t_ = req_t("hit").slice(0, 0, envs_);
        env_n_pack_t_ = req_t("n_pack");
        env_f_pack_t_ = req_t("f_pack");
        env_k_acc_i32_t_ = req_t("k_acc_i32").slice(0, 0, envs_);
        env_k_acc_f32_t_ = req_t("k_acc_f32").slice(0, 0, envs_);
        env_macro_rdown_step_t_ = req_t("macro_rdown_step").slice(0, 0, envs_);
        env_macro_rdown_dir_t_ = req_t("macro_rdown_dir").slice(0, 0, envs_);

        TORCH_CHECK(env_n_pack_t_.size(0) > 57 && env_f_pack_t_.size(0) > 25,
                    "n_pack/f_pack row count insufficient for telemetry indices (need >57 / >25)");
        env_n34_b50_t_ = env_n_pack_t_.select(0, 34).slice(0, 0, envs_);
        env_n35_ps_t_ = env_n_pack_t_.select(0, 35).slice(0, 0, envs_);
        env_n57_spd_t_ = env_n_pack_t_.select(0, 57).slice(0, 0, envs_);
        env_f25_wall_t_ = env_f_pack_t_.select(0, 25).slice(0, 0, envs_);

        // Collect all unique tensors in env_d for 0-ULP state preservation across lazy graph warmup
        all_env_tensors_.clear();
        std::unordered_set<uintptr_t> seen;
        for (auto item : env_d) {
            if (py::isinstance<at::Tensor>(item.second)) {
                at::Tensor t = item.second.cast<at::Tensor>();
                if (t.defined() && t.is_cuda() && t.get_device() == device_index_ && t.numel() > 0) {
                    uintptr_t p = reinterpret_cast<uintptr_t>(t.data_ptr());
                    if (seen.insert(p).second) {
                        all_env_tensors_.push_back(t);
                    }
                }
            }
        }

        alloc_workspaces();
    }

    static bool has_fused_cuda_kernels() {
        const auto& h = search_orchestrator_cuda_hooks();
        return (h.launch_pre_tick_audit != nullptr) && (h.launch_post_tick_reduce != nullptr);
    }

    int32_t graph_cache_size() const {
        return static_cast<int32_t>(graph_cache_.size());
    }

    void reset_graphs() {
        if (!graph_cache_.empty()) {
            c10::cuda::CUDAGuard guard(device_index_);
            for (auto& kv : graph_cache_) {
                if (kv.second != nullptr) {
                    cudaGraphExecDestroy(kv.second);
                }
            }
            graph_cache_.clear();
        }
    }

    py::dict rollout_want_keys_batch(
        const at::Tensor& wk_seq,
        bool time_major = true,
        const c10::optional<at::Tensor>& active_mask = c10::nullopt,
        const c10::optional<at::Tensor>& restore_bank = c10::nullopt,
        const c10::optional<at::Tensor>& parent_indices = c10::nullopt,
        const c10::optional<at::Tensor>& capture_out_bank = c10::nullopt,
        const c10::optional<at::Tensor>& capture_bank_indices = c10::nullopt,
        int32_t base_tick = 0,
        float finish_line_prog = 0.0f,
        float heavy_wall_slam_kmh = 25.0f,
        int32_t max_wall_hits = -1,
        int32_t max_rescues = -1,
        int32_t max_airborne_starts = -1,
        bool deactivate_done = true,
        bool deactivate_on_fail = true,
        bool early_stop = true,
        bool audit_airborne = true,
        bool run_fast_tail = true,
        int32_t chunk_k = 40,
        bool use_cuda_graph = true,
        int32_t block_threads = 64,
        bool clone_outputs = false,
        int32_t early_stop_check_interval = 1
    ) {
        c10::cuda::CUDAGuard guard(device_index_);
        TORCH_CHECK(wk_seq.defined() && wk_seq.is_cuda() && wk_seq.get_device() == device_index_,
                    "wk_seq must be a CUDA tensor on device ", device_index_);
        TORCH_CHECK(wk_seq.scalar_type() == at::kByte || wk_seq.scalar_type() == at::kInt,
                    "wk_seq dtype must be uint8 or int32");
        TORCH_CHECK(wk_seq.dim() == 3 && wk_seq.size(2) == 7,
                    "wk_seq must be 3D with size(2) == 7");

        const int64_t T64 = time_major ? wk_seq.size(0) : wk_seq.size(1);
        const int64_t B_in = time_major ? wk_seq.size(1) : wk_seq.size(0);
        TORCH_CHECK(B_in == envs_, "wk_seq batch size ", B_in, " != envs ", envs_);
        TORCH_CHECK(T64 >= 0 && T64 <= INT32_MAX, "Invalid rollout horizon T=", T64);
        const int32_t T = static_cast<int32_t>(T64);
        TORCH_CHECK(early_stop_check_interval >= 0, "early_stop_check_interval must be >= 0");
        const int32_t eff_chunk_k = std::max<int32_t>(1, chunk_k);

        const int32_t* act_ptr = nullptr;
        at::Tensor act_contig;
        if (active_mask.has_value() && active_mask->defined()) {
            act_contig = prep_active_mask_i32(*active_mask);
            act_ptr = act_contig.data_ptr<int32_t>();
        }

        if (restore_bank.has_value() && restore_bank->defined()) {
            TORCH_CHECK(snap_bank_ != nullptr,
                        "restore_bank provided but KartSearchOrchestrator has no attached KartSnapshotBank");
            snap_bank_->restore(*restore_bank, parent_indices, c10::nullopt);
        }

        int32_t graph_ticks_dispatched = 0;
        int32_t steps_executed = 0;

        {
            py::gil_scoped_release release_gil;
            cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();

            // Zero-copy time-major view (T, B, 7); strided copy_ casts/transposes directly into chunk_wk_i32_
            at::Tensor wk_tm = time_major ? wk_seq : wk_seq.permute({1, 0, 2});

            ensure_chunk_workspace(eff_chunk_k);

            // Lazily capture fixed-K chunk CUDA Graph BEFORE initializing live rollout metrics
            // (warmup saves & restores 100% of live env_ state bit-for-bit!)
            cudaGraphExec_t graph_exec = nullptr;
            if (use_cuda_graph && T > 0 && !is_stream_capturing(stream)) {
                graph_exec = get_or_capture_chunk_graph(
                    eff_chunk_k, audit_airborne, deactivate_done, deactivate_on_fail,
                    run_fast_tail, block_threads, stream
                );
            }

            update_device_cfg(
                /*base_tick=*/base_tick,
                /*chunk_offset=*/0,
                /*valid_steps=*/0,
                max_wall_hits,
                max_rescues,
                max_airborne_starts,
                deactivate_done,
                deactivate_on_fail,
                finish_line_prog,
                heavy_wall_slam_kmh,
                stream
            );
            init_rollout_metrics_on_stream(act_ptr, deactivate_done, stream);

            bool stopped_early = false;
            for (int32_t t0 = 0; t0 < T; t0 += eff_chunk_k) {
                const int32_t k_cur = std::min<int32_t>(eff_chunk_k, T - t0);
                chunk_wk_i32_.slice(0, 0, k_cur).copy_(wk_tm.slice(0, t0, t0 + k_cur), /*non_blocking=*/true);

                update_device_cfg(
                    base_tick, t0, k_cur,
                    max_wall_hits, max_rescues, max_airborne_starts,
                    deactivate_done, deactivate_on_fail,
                    finish_line_prog, heavy_wall_slam_kmh,
                    stream
                );

                if (graph_exec != nullptr) {
                    KART_CUDA_CHECK(cudaGraphLaunch(graph_exec, stream));
                } else {
                    run_chunk_body_on_stream(
                        eff_chunk_k, audit_airborne, deactivate_done, deactivate_on_fail,
                        run_fast_tail, block_threads, stream
                    );
                }
                graph_ticks_dispatched += k_cur;

                const int32_t chunk_index = (t0 / eff_chunk_k) + 1;
                const bool check_interval = early_stop_check_interval == 1 ||
                    (early_stop_check_interval > 1 && (chunk_index % early_stop_check_interval) == 0);
                if (early_stop && check_interval && (t0 + k_cur < T)) {
                    const int32_t alive_now = count_active_sync(stream);
                    if (alive_now <= 0) {
                        stopped_early = true;
                        break;
                    }
                }
            }

            steps_executed = compute_effective_steps_executed(T, early_stop || stopped_early, stream);

            if (capture_out_bank.has_value() && capture_out_bank->defined()) {
                TORCH_CHECK(snap_bank_ != nullptr,
                            "capture_out_bank provided but KartSearchOrchestrator has no attached KartSnapshotBank");
                snap_bank_->save(capture_out_bank, c10::nullopt, capture_bank_indices);
            }
        }

        return pack_metrics_dict(steps_executed, graph_ticks_dispatched, clone_outputs, c10::nullopt);
    }

    py::dict rollout_macro_batch(
        const at::Tensor& macro_cfg,
        const std::vector<int32_t>& segment_ticks,
        const c10::optional<at::Tensor>& active_mask = c10::nullopt,
        const c10::optional<at::Tensor>& restore_bank = c10::nullopt,
        const c10::optional<at::Tensor>& parent_indices = c10::nullopt,
        const c10::optional<at::Tensor>& capture_stage_bank = c10::nullopt,
        const c10::optional<at::Tensor>& capture_out_bank = c10::nullopt,
        const c10::optional<at::Tensor>& seed_wk_k = c10::nullopt,
        const c10::optional<at::Tensor>& seed_shift = c10::nullopt,
        bool record_wk = false,
        bool reset_rdown_state = false,
        int32_t base_tick = 0,
        int32_t base_seg_step = 0,
        float finish_line_prog = 0.0f,
        float heavy_wall_slam_kmh = 25.0f,
        int32_t max_wall_hits = -1,
        int32_t max_rescues = -1,
        bool deactivate_done = true,
        bool deactivate_on_fail = true,
        bool early_stop = true,
        bool run_fast_tail = true,
        int32_t block_threads = 64,
        bool clone_outputs = false,
        int32_t early_stop_check_interval = 1
    ) {
        c10::cuda::CUDAGuard guard(device_index_);
        TORCH_CHECK(!segment_ticks.empty(), "segment_ticks must be non-empty");
        const int64_t n_segs = static_cast<int64_t>(segment_ticks.size());
        TORCH_CHECK(early_stop_check_interval >= 0, "early_stop_check_interval must be >= 0");

        TORCH_CHECK(macro_cfg.defined() && macro_cfg.is_cuda() && macro_cfg.get_device() == device_index_,
                    "macro_cfg must be on CUDA device ", device_index_);
        TORCH_CHECK(macro_cfg.scalar_type() == at::kFloat, "macro_cfg must be float32");
        at::Tensor mcfg_3d;
        if (macro_cfg.dim() == 2) {
            TORCH_CHECK(macro_cfg.size(0) == envs_ && macro_cfg.size(1) == 10,
                        "2D macro_cfg shape must be (B, 10)");
            mcfg_3d = macro_cfg.unsqueeze(0).expand({n_segs, static_cast<int64_t>(envs_), 10}).contiguous();
        } else {
            TORCH_CHECK(macro_cfg.dim() == 3 && macro_cfg.size(0) == n_segs &&
                        macro_cfg.size(1) == envs_ && macro_cfg.size(2) == 10,
                        "3D macro_cfg shape must be (S, B, 10)");
            mcfg_3d = macro_cfg.is_contiguous() ? macro_cfg : macro_cfg.contiguous();
        }

        int32_t total_ticks = 0;
        for (int32_t st : segment_ticks) {
            TORCH_CHECK(st >= 0, "segment_ticks entries must be >= 0");
            total_ticks += st;
        }

        const int32_t* seed_ptr = nullptr;
        int32_t seed_len = 0;
        at::Tensor seed_contig;
        if (seed_wk_k.has_value() && seed_wk_k->defined()) {
            const at::Tensor& sk = *seed_wk_k;
            TORCH_CHECK(sk.is_cuda() && sk.get_device() == device_index_, "seed_wk_k device mismatch");
            TORCH_CHECK(sk.dim() == 2 && sk.size(0) >= 1 && sk.size(1) == 7, "seed_wk_k shape must be (>=1, 7)");
            seed_contig = (sk.scalar_type() == at::kInt) ? sk.contiguous() : sk.to(at::kInt).contiguous();
            seed_ptr = seed_contig.data_ptr<int32_t>();
            seed_len = static_cast<int32_t>(seed_contig.size(0));
        }

        const int32_t* shift_ptr = nullptr;
        at::Tensor shift_contig;
        if (seed_shift.has_value() && seed_shift->defined()) {
            const at::Tensor& ss = *seed_shift;
            TORCH_CHECK(ss.is_cuda() && ss.get_device() == device_index_, "seed_shift device mismatch");
            TORCH_CHECK(ss.dim() == 1 && ss.size(0) == envs_, "seed_shift shape must be (B,)");
            shift_contig = (ss.scalar_type() == at::kInt) ? ss.contiguous() : ss.to(at::kInt).contiguous();
            shift_ptr = shift_contig.data_ptr<int32_t>();
        }

        const int32_t* act_ptr = nullptr;
        at::Tensor act_contig;
        if (active_mask.has_value() && active_mask->defined()) {
            act_contig = prep_active_mask_i32(*active_mask);
            act_ptr = act_contig.data_ptr<int32_t>();
        }

        if (restore_bank.has_value() && restore_bank->defined()) {
            TORCH_CHECK(snap_bank_ != nullptr,
                        "restore_bank provided but KartSearchOrchestrator has no attached KartSnapshotBank");
            snap_bank_->restore(*restore_bank, parent_indices, c10::nullopt);
        }

        c10::optional<at::Tensor> rec_out_opt = c10::nullopt;
        if (record_wk && total_ticks > 0) {
            rec_out_opt = at::zeros(
                {static_cast<int64_t>(total_ticks), static_cast<int64_t>(envs_), 7},
                at::TensorOptions().dtype(at::kByte).device(at::kCUDA, device_index_)
            );
        }

        int32_t graph_ticks_dispatched = 0;
        int32_t steps_executed = 0;

        {
            py::gil_scoped_release release_gil;
            cudaStream_t stream = c10::cuda::getCurrentCUDAStream(device_index_).stream();

            if (reset_rdown_state) {
                env_macro_rdown_step_t_.fill_(-100);
                env_macro_rdown_dir_t_.zero_();
            }

            update_device_cfg(
                base_tick, 0, 0,
                max_wall_hits, max_rescues, /*max_airborne_starts=*/-1,
                deactivate_done, deactivate_on_fail,
                finish_line_prog, heavy_wall_slam_kmh,
                stream
            );
            init_rollout_metrics_on_stream(act_ptr, deactivate_done, stream);

            int32_t tick_cursor = 0;
            bool stopped_early = false;
            for (int64_t si = 0; si < n_segs; ++si) {
                const int32_t k_seg = segment_ticks[static_cast<size_t>(si)];
                if (k_seg > 0) {
                    at::Tensor seg_cfg = mcfg_3d.select(0, si);
                    uint8_t* seg_rec_ptr = nullptr;
                    at::Tensor seg_rec_buf;
                    if (record_wk && rec_out_opt.has_value()) {
                        seg_rec_buf = rec_out_opt->slice(0, tick_cursor, tick_cursor + k_seg);
                        seg_rec_ptr = seg_rec_buf.data_ptr<uint8_t>();
                    }

                    // Snapshot active mask right before segment so only active envs accumulate
                    step_active_t_.copy_(active_cur_t_);
                    at::ne_out(step_active_b_, step_active_t_, 0);

                    launch_kart_rollout_macro_k(
                        ctx_->scene(),
                        ctx_->route(),
                        ctx_->cfg(),
                        ctx_->env(),
                        seg_cfg.data_ptr<float>(),
                        k_seg,
                        /*step_start=*/0,
                        /*step_count=*/k_seg,
                        /*base_tick=*/base_tick + tick_cursor,
                        /*base_seg_step=*/base_seg_step + tick_cursor,
                        /*has_seed=*/(seed_ptr != nullptr),
                        finish_line_prog,
                        seed_ptr,
                        seed_len,
                        shift_ptr,
                        seg_rec_ptr,
                        record_wk,
                        step_active_t_.data_ptr<int32_t>(),
                        /*init_accum=*/true,
                        /*do_accum=*/true,
                        deactivate_done,
                        run_fast_tail,
                        block_threads,
                        stream
                    );

                    fold_macro_segment_accum(
                        base_tick, tick_cursor, k_seg,
                        finish_line_prog, heavy_wall_slam_kmh,
                        max_wall_hits, max_rescues,
                        deactivate_done, deactivate_on_fail
                    );
                    tick_cursor += k_seg;
                    graph_ticks_dispatched += k_seg;
                }

                if (si == 0 && capture_stage_bank.has_value() && capture_stage_bank->defined()) {
                    TORCH_CHECK(snap_bank_ != nullptr,
                                "capture_stage_bank provided without attached KartSnapshotBank");
                    snap_bank_->save(capture_stage_bank, c10::nullopt, c10::nullopt);
                }

                const bool check_interval = early_stop_check_interval == 1 ||
                    (early_stop_check_interval > 1 && ((si + 1) % early_stop_check_interval) == 0);
                if (early_stop && check_interval && (si + 1 < n_segs)) {
                    const int32_t alive_now = count_active_sync(stream);
                    if (alive_now <= 0) {
                        stopped_early = true;
                        break;
                    }
                }
            }

            steps_executed = compute_effective_steps_executed(
                total_ticks, early_stop || stopped_early, stream
            );

            if (capture_out_bank.has_value() && capture_out_bank->defined()) {
                TORCH_CHECK(snap_bank_ != nullptr,
                            "capture_out_bank provided without attached KartSnapshotBank");
                snap_bank_->save(capture_out_bank, c10::nullopt, c10::nullopt);
            }
        }

        return pack_metrics_dict(steps_executed, graph_ticks_dispatched, clone_outputs, rec_out_opt);
    }

private:
    using GraphKey = std::tuple<int32_t, bool, bool, bool, bool, int32_t, bool>;

    void destroy_cuda_resources() {
        reset_graphs();
        if (capture_stream_ != nullptr) {
            c10::cuda::CUDAGuard guard(device_index_);
            cudaStreamDestroy(capture_stream_);
            capture_stream_ = nullptr;
        }
    }

    static bool is_stream_capturing(cudaStream_t stream) {
        cudaStreamCaptureStatus status = cudaStreamCaptureStatusNone;
        cudaError_t err = cudaStreamIsCapturing(stream, &status);
        if (err != cudaSuccess) {
            cudaGetLastError();
            return false;
        }
        return status != cudaStreamCaptureStatusNone;
    }

    void alloc_workspaces() {
        auto opts_i32 = at::TensorOptions().dtype(at::kInt).device(at::kCUDA, device_index_);
        auto opts_i64 = at::TensorOptions().dtype(at::kLong).device(at::kCUDA, device_index_);
        auto opts_f32 = at::TensorOptions().dtype(at::kFloat).device(at::kCUDA, device_index_);
        auto opts_b = at::TensorOptions().dtype(at::kBool).device(at::kCUDA, device_index_);

        active_cur_t_ = at::zeros({envs_}, opts_i32);
        step_active_t_ = at::zeros({envs_}, opts_i32);
        airborne_starts_t_ = at::zeros({envs_}, opts_i32);
        wall_hits_t_ = at::zeros({envs_}, opts_i32);
        heavy_slams_t_ = at::zeros({envs_}, opts_i32);
        max_wall_drop_t_ = at::zeros({envs_}, opts_f32);
        rescues_base_t_ = at::zeros({envs_}, opts_i32);
        rescues_t_ = at::zeros({envs_}, opts_i32);
        total_rescues_t_ = at::zeros({envs_}, opts_i32);
        finish_tick_t_ = at::full({envs_}, -1, opts_i32);
        done_step_t_ = at::full({envs_}, -1, opts_i32);
        done_outcome_t_ = at::zeros({envs_}, opts_i32);
        race_ms_t_ = at::zeros({envs_}, opts_f32);
        eff_ms_t_ = at::full({envs_}, 999999.0f, opts_f32);
        prog_m_t_ = at::zeros({envs_}, opts_f32);
        speed_kmh_t_ = at::zeros({envs_}, opts_f32);
        spd_before_t_ = at::zeros({envs_}, opts_f32);
        prev_prog_t_ = at::zeros({envs_}, opts_f32);
        ps2_ticks_t_ = at::zeros({envs_}, opts_i32);
        rdown_ticks_t_ = at::zeros({envs_}, opts_i32);

        // Scratch buffers for zero-allocation CUDA-Graph-safe ATen _out ops
        zeros_i32_ = at::zeros({envs_}, opts_i32);
        ones_i32_ = at::ones({envs_}, opts_i32);
        neg_ones_i32_ = at::full({envs_}, -1, opts_i32);
        zeros_f32_ = at::zeros({envs_}, opts_f32);
        inf_eff_f32_ = at::full({envs_}, 999999.0f, opts_f32);

        active_cur_b_ = at::zeros({envs_}, opts_b);
        step_active_b_ = at::zeros({envs_}, opts_b);
        valid_step_b_ = at::zeros({1}, opts_b);
        tmp_b0_ = at::zeros({envs_}, opts_b);
        tmp_b1_ = at::zeros({envs_}, opts_b);
        tmp_b2_ = at::zeros({envs_}, opts_b);
        tmp_b3_ = at::zeros({envs_}, opts_b);
        tmp_1d_b0_ = at::zeros({1}, opts_b);
        tmp_i32_ = at::zeros({envs_}, opts_i32);
        tmp_i32_2_ = at::zeros({envs_}, opts_i32);
        tmp_f0_ = at::zeros({envs_}, opts_f32);
        tmp_f1_ = at::zeros({envs_}, opts_f32);

        cur_local_step_1d_ = at::zeros({1}, opts_i32);
        cur_global_tick_1d_ = at::zeros({1}, opts_i32);

        d_cfg_i32_ = at::zeros({ORCH_CFG_I32_COUNT}, opts_i32);
        d_cfg_f32_ = at::zeros({ORCH_CFG_F32_COUNT}, opts_f32);
        d_base_tick_t_ = d_cfg_i32_.slice(0, ORCH_CFG_BASE_TICK, ORCH_CFG_BASE_TICK + 1);
        d_chunk_offset_t_ = d_cfg_i32_.slice(0, ORCH_CFG_CHUNK_OFFSET, ORCH_CFG_CHUNK_OFFSET + 1);
        d_valid_steps_t_ = d_cfg_i32_.slice(0, ORCH_CFG_VALID_STEPS, ORCH_CFG_VALID_STEPS + 1);
        d_max_wall_t_ = d_cfg_i32_.slice(0, ORCH_CFG_MAX_WALL_HITS, ORCH_CFG_MAX_WALL_HITS + 1);
        d_max_resc_t_ = d_cfg_i32_.slice(0, ORCH_CFG_MAX_RESCUES, ORCH_CFG_MAX_RESCUES + 1);
        d_max_air_t_ = d_cfg_i32_.slice(0, ORCH_CFG_MAX_AIRBORNE_STARTS, ORCH_CFG_MAX_AIRBORNE_STARTS + 1);
        d_finish_prog_t_ = d_cfg_f32_.slice(0, ORCH_CFG_FINISH_LINE_PROG, ORCH_CFG_FINISH_LINE_PROG + 1);
        d_heavy_slam_kmh_t_ = d_cfg_f32_.slice(0, ORCH_CFG_HEAVY_WALL_SLAM_KMH, ORCH_CFG_HEAVY_WALL_SLAM_KMH + 1);

        d_active_count_i32_ = at::zeros({1}, opts_i32);
        d_active_count_i64_ = at::zeros({}, opts_i64);

        auto pinned_i32 = at::TensorOptions().dtype(at::kInt).device(at::kCPU).pinned_memory(true);
        auto pinned_i64 = at::TensorOptions().dtype(at::kLong).device(at::kCPU).pinned_memory(true);
        h_active_i32_pinned_ = at::zeros({1}, pinned_i32);
        h_active_i64_pinned_ = at::zeros({}, pinned_i64);

        chunk_k_cap_ = 0;
        step_idx_consts_.clear();
        step_idx_plus1_consts_.clear();
    }

    void ensure_chunk_workspace(int32_t chunk_k) {
        if (chunk_k <= chunk_k_cap_) return;
        // Changing chunk_wk_i32_ address invalidates graphs referencing old pointer
        reset_graphs();
        auto opts_i32 = at::TensorOptions().dtype(at::kInt).device(at::kCUDA, device_index_);
        chunk_wk_i32_ = at::zeros({static_cast<int64_t>(chunk_k), static_cast<int64_t>(envs_), 7}, opts_i32);
        step_idx_consts_.resize(static_cast<size_t>(chunk_k));
        step_idx_plus1_consts_.resize(static_cast<size_t>(chunk_k));
        for (int32_t s = 0; s < chunk_k; ++s) {
            step_idx_consts_[static_cast<size_t>(s)] = at::full({1}, s, opts_i32);
            step_idx_plus1_consts_[static_cast<size_t>(s)] = at::full({1}, s + 1, opts_i32);
        }
        chunk_k_cap_ = chunk_k;
    }

    at::Tensor prep_active_mask_i32(const at::Tensor& am) const {
        TORCH_CHECK(am.dim() == 1 && am.size(0) == envs_,
                    "active_mask shape must be (", envs_, ",)");
        if (am.is_cuda() && am.get_device() == device_index_ &&
            am.scalar_type() == at::kInt && am.is_contiguous()) {
            return am;
        }
        return am.to(at::TensorOptions().dtype(at::kInt).device(at::kCUDA, device_index_),
                     /*non_blocking=*/am.is_cuda()).contiguous();
    }

    RolloutMetricsDeviceView make_metrics_view() const {
        RolloutMetricsDeviceView mv{};
        mv.active_cur = active_cur_t_.data_ptr<int32_t>();
        mv.step_active = step_active_t_.data_ptr<int32_t>();
        mv.airborne_starts = airborne_starts_t_.data_ptr<int32_t>();
        mv.wall_hits = wall_hits_t_.data_ptr<int32_t>();
        mv.heavy_slams = heavy_slams_t_.data_ptr<int32_t>();
        mv.max_wall_drop_kmh = max_wall_drop_t_.data_ptr<float>();
        mv.rescues_base = rescues_base_t_.data_ptr<int32_t>();
        mv.rescues = rescues_t_.data_ptr<int32_t>();
        mv.total_rescues = total_rescues_t_.data_ptr<int32_t>();
        mv.finish_tick = finish_tick_t_.data_ptr<int32_t>();
        mv.done_step = done_step_t_.data_ptr<int32_t>();
        mv.done_outcome = done_outcome_t_.data_ptr<int32_t>();
        mv.race_ms = race_ms_t_.data_ptr<float>();
        mv.eff_ms = eff_ms_t_.data_ptr<float>();
        mv.prog_m = prog_m_t_.data_ptr<float>();
        mv.speed_kmh = speed_kmh_t_.data_ptr<float>();
        mv.spd_before = spd_before_t_.data_ptr<float>();
        mv.prev_prog = prev_prog_t_.data_ptr<float>();
        mv.ps2_ticks = ps2_ticks_t_.data_ptr<int32_t>();
        mv.rdown_ticks = rdown_ticks_t_.data_ptr<int32_t>();
        return mv;
    }

    void update_device_cfg(
        int32_t base_tick,
        int32_t chunk_offset,
        int32_t valid_steps,
        int32_t max_wall_hits,
        int32_t max_rescues,
        int32_t max_airborne_starts,
        bool deactivate_done,
        bool deactivate_on_fail,
        float finish_line_prog,
        float heavy_wall_slam_kmh,
        cudaStream_t stream
    ) {
        // Stack-local pageable arrays (never called during stream capture):
        // CUDA stages 32B/16B pageable H2D synchronously into the command pushbuffer
        // before returning, preventing async pinned-buffer overwrite races across chunks.
        int32_t hi[ORCH_CFG_I32_COUNT];
        hi[ORCH_CFG_BASE_TICK] = base_tick;
        hi[ORCH_CFG_CHUNK_OFFSET] = chunk_offset;
        hi[ORCH_CFG_VALID_STEPS] = valid_steps;
        hi[ORCH_CFG_MAX_WALL_HITS] = max_wall_hits;
        hi[ORCH_CFG_MAX_RESCUES] = max_rescues;
        hi[ORCH_CFG_MAX_AIRBORNE_STARTS] = max_airborne_starts;
        hi[ORCH_CFG_DEACTIVATE_DONE] = deactivate_done ? 1 : 0;
        hi[ORCH_CFG_DEACTIVATE_ON_FAIL] = deactivate_on_fail ? 1 : 0;

        float hf[ORCH_CFG_F32_COUNT];
        hf[ORCH_CFG_FINISH_LINE_PROG] = finish_line_prog;
        hf[ORCH_CFG_HEAVY_WALL_SLAM_KMH] = heavy_wall_slam_kmh;
        hf[ORCH_CFG_DECISION_DT_MS] = static_cast<float>(ctx_->cfg().tick_ms * ctx_->cfg().repeat);
        hf[ORCH_CFG_RESERVED_F32] = 0.0f;

        KART_CUDA_CHECK(cudaMemcpyAsync(
            d_cfg_i32_.data_ptr<int32_t>(), hi,
            sizeof(hi),
            cudaMemcpyHostToDevice, stream
        ));
        KART_CUDA_CHECK(cudaMemcpyAsync(
            d_cfg_f32_.data_ptr<float>(), hf,
            sizeof(hf),
            cudaMemcpyHostToDevice, stream
        ));
    }

    void init_rollout_metrics_on_stream(
        const int32_t* active_mask_ptr,
        bool deactivate_done,
        cudaStream_t stream
    ) {
        auto& hooks = search_orchestrator_cuda_hooks();
        if (hooks.launch_init_metrics != nullptr) {
            hooks.launch_init_metrics(
                ctx_->cfg(), ctx_->env(), make_metrics_view(),
                active_mask_ptr, d_cfg_i32_.data_ptr<int32_t>(), stream
            );
            return;
        }

        if (active_mask_ptr != nullptr) {
            at::Tensor am_view = at::from_blob(
                const_cast<int32_t*>(active_mask_ptr), {envs_},
                at::TensorOptions().dtype(at::kInt).device(at::kCUDA, device_index_)
            );
            at::ne_out(tmp_b0_, am_view, 0);
            active_cur_t_.copy_(tmp_b0_);
        } else {
            active_cur_t_.fill_(1);
        }

        airborne_starts_t_.zero_();
        wall_hits_t_.zero_();
        heavy_slams_t_.zero_();
        max_wall_drop_t_.zero_();
        rescues_base_t_.copy_(env_rescues_t_);
        rescues_t_.zero_();
        total_rescues_t_.copy_(env_rescues_t_);
        finish_tick_t_.fill_(-1);
        done_step_t_.fill_(-1);
        done_outcome_t_.zero_();
        race_ms_t_.copy_(env_race_ms_t_);
        eff_ms_t_.fill_(999999.0f);
        prog_m_t_.copy_(env_route_dist_t_);
        speed_kmh_t_.copy_(env_n57_spd_t_);
        ps2_ticks_t_.zero_();
        rdown_ticks_t_.zero_();

        if (deactivate_done) {
            at::ne_out(active_cur_b_, active_cur_t_, 0);
            at::ne_out(tmp_b0_, env_ended_t_, 0);
            tmp_b0_.bitwise_and_(active_cur_b_);  // pre-ended active envs
            at::where_out(done_step_t_, tmp_b0_, zeros_i32_, done_step_t_);
            at::where_out(done_outcome_t_, tmp_b0_, env_ended_t_, done_outcome_t_);
            at::eq_out(tmp_b1_, env_ended_t_, 1);
            tmp_b1_.bitwise_and_(tmp_b0_);
            at::where_out(finish_tick_t_, tmp_b1_, d_base_tick_t_, finish_tick_t_);
            at::where_out(eff_ms_t_, tmp_b1_, env_race_ms_t_, eff_ms_t_);
            at::where_out(active_cur_t_, tmp_b0_, zeros_i32_, active_cur_t_);
        }
    }

    void run_chunk_body_on_stream(
        int32_t chunk_k,
        bool audit_airborne,
        bool deactivate_done,
        bool deactivate_on_fail,
        bool run_fast_tail,
        int32_t block_threads,
        cudaStream_t stream
    ) {
        auto& hooks = search_orchestrator_cuda_hooks();
        const bool use_fused = (hooks.launch_pre_tick_audit != nullptr) &&
                               (hooks.launch_post_tick_reduce != nullptr);

        if (use_fused) {
            RolloutMetricsDeviceView mv = make_metrics_view();
            for (int32_t s = 0; s < chunk_k; ++s) {
                const int32_t* wk_s_ptr =
                    chunk_wk_i32_.data_ptr<int32_t>() + static_cast<int64_t>(s) * envs_ * 7;
                hooks.launch_pre_tick_audit(
                    ctx_->cfg(), ctx_->env(), mv,
                    wk_s_ptr, s, audit_airborne,
                    d_cfg_i32_.data_ptr<int32_t>(), stream
                );
                launch_kart_step_want_keys(
                    ctx_->scene(), ctx_->route(), ctx_->cfg(), ctx_->env(),
                    wk_s_ptr, mv.step_active,
                    run_fast_tail, block_threads, stream
                );
                hooks.launch_post_tick_reduce(
                    ctx_->cfg(), ctx_->env(), mv,
                    s, d_cfg_i32_.data_ptr<int32_t>(), d_cfg_f32_.data_ptr<float>(),
                    stream
                );
            }
            return;
        }

        // Zero-allocation, zero-D2H-sync ATen _out CUDA pipeline (100% CUDA-Graph safe!)
        const float decision_dt_ms = static_cast<float>(ctx_->cfg().tick_ms * ctx_->cfg().repeat);
        for (int32_t s = 0; s < chunk_k; ++s) {
            at::lt_out(valid_step_b_, step_idx_consts_[static_cast<size_t>(s)], d_valid_steps_t_);
            at::ne_out(active_cur_b_, active_cur_t_, 0);
            at::bitwise_and_out(step_active_b_, active_cur_b_, valid_step_b_);
            step_active_t_.copy_(step_active_b_);

            at::Tensor wk_s = chunk_wk_i32_.select(0, s);
            const int32_t* wk_s_ptr = wk_s.data_ptr<int32_t>();

            spd_before_t_.copy_(env_n57_spd_t_);
            prev_prog_t_.copy_(env_route_dist_t_);

            // #313 repeat_down counter: (wk[2] == 2) || (wk[3] == 2)
            at::eq_out(tmp_b0_, wk_s.select(1, 2), 2);
            at::eq_out(tmp_b1_, wk_s.select(1, 3), 2);
            tmp_b0_.bitwise_or_(tmp_b1_);
            tmp_b0_.bitwise_and_(step_active_b_);
            tmp_i32_.copy_(tmp_b0_);
            rdown_ticks_t_.add_(tmp_i32_);

            if (audit_airborne) {
                at::gt_out(tmp_b0_, env_hit_t_.select(1, 0), 0.5f);
                at::gt_out(tmp_b1_, env_hit_t_.select(1, 1), 0.5f);
                tmp_b0_.bitwise_and_(tmp_b1_);
                at::gt_out(tmp_b1_, env_hit_t_.select(1, 2), 0.5f);
                tmp_b0_.bitwise_and_(tmp_b1_);
                at::gt_out(tmp_b1_, env_hit_t_.select(1, 3), 0.5f);
                tmp_b0_.bitwise_and_(tmp_b1_);
                tmp_b0_.logical_not_();
                tmp_b0_.bitwise_and_(step_active_b_);  // air_active

                at::Tensor v5 = wk_s.select(1, 5);
                at::eq_out(tmp_b1_, v5, 2);
                at::eq_out(tmp_b2_, v5, 3);
                tmp_b1_.bitwise_or_(tmp_b2_);
                at::eq_out(tmp_b2_, v5, 1);
                at::eq_out(tmp_b3_, env_held_keys_t_.select(1, 5), 0);
                tmp_b2_.bitwise_and_(tmp_b3_);
                tmp_b1_.bitwise_or_(tmp_b2_);

                at::Tensor v6 = wk_s.select(1, 6);
                at::eq_out(tmp_b2_, v6, 2);
                tmp_b1_.bitwise_or_(tmp_b2_);
                at::eq_out(tmp_b2_, v6, 3);
                tmp_b1_.bitwise_or_(tmp_b2_);
                at::eq_out(tmp_b2_, v6, 1);
                at::eq_out(tmp_b3_, env_held_keys_t_.select(1, 6), 0);
                tmp_b2_.bitwise_and_(tmp_b3_);
                tmp_b1_.bitwise_or_(tmp_b2_);

                at::eq_out(tmp_b2_, wk_s.select(1, 0), 2);
                at::gt_out(tmp_b3_, env_n34_b50_t_, 0.0f);
                tmp_b2_.bitwise_and_(tmp_b3_);
                tmp_b1_.bitwise_or_(tmp_b2_);

                tmp_b0_.bitwise_and_(tmp_b1_);
                tmp_i32_.copy_(tmp_b0_);
                airborne_starts_t_.add_(tmp_i32_);
            }

            launch_kart_step_want_keys(
                ctx_->scene(), ctx_->route(), ctx_->cfg(), ctx_->env(),
                wk_s_ptr, step_active_t_.data_ptr<int32_t>(),
                run_fast_tail, block_threads, stream
            );

            // Post-tick updates on active envs
            at::where_out(prog_m_t_, step_active_b_, env_route_dist_t_, prog_m_t_);
            at::where_out(speed_kmh_t_, step_active_b_, env_n57_spd_t_, speed_kmh_t_);
            at::where_out(race_ms_t_, step_active_b_, env_race_ms_t_, race_ms_t_);

            at::eq_out(tmp_b0_, env_n35_ps_t_, 2.0f);
            tmp_b0_.bitwise_and_(step_active_b_);
            tmp_i32_.copy_(tmp_b0_);
            ps2_ticks_t_.add_(tmp_i32_);

            // Wall hit & wall speed drop
            at::ne_out(tmp_b0_, env_dec_wall_t_, 0);
            at::ne_out(tmp_b1_, env_wall_flag_t_, 0);
            tmp_b0_.bitwise_or_(tmp_b1_);
            at::gt_out(tmp_b1_, env_f25_wall_t_, 0.5f);
            tmp_b0_.bitwise_or_(tmp_b1_);
            tmp_b0_.bitwise_and_(step_active_b_);
            tmp_i32_.copy_(tmp_b0_);
            wall_hits_t_.add_(tmp_i32_);

            at::sub_out(tmp_f0_, spd_before_t_, env_n57_spd_t_);
            tmp_f0_.clamp_min_(0.0f);
            at::where_out(tmp_f0_, tmp_b0_, tmp_f0_, zeros_f32_);
            at::maximum_out(max_wall_drop_t_, max_wall_drop_t_, tmp_f0_);
            at::gt_out(tmp_b1_, tmp_f0_, d_heavy_slam_kmh_t_);
            tmp_b1_.bitwise_and_(tmp_b0_);
            tmp_i32_.copy_(tmp_b1_);
            heavy_slams_t_.add_(tmp_i32_);

            // Rescues delta & total
            at::where_out(tmp_i32_, step_active_b_, env_rescues_t_, total_rescues_t_);
            at::maximum_out(total_rescues_t_, total_rescues_t_, tmp_i32_);
            at::sub_out(tmp_i32_, env_rescues_t_, rescues_base_t_);
            tmp_i32_.clamp_min_(0);
            at::where_out(tmp_i32_2_, step_active_b_, tmp_i32_, rescues_t_);
            at::maximum_out(rescues_t_, rescues_t_, tmp_i32_2_);

            // Finish / terminal state detection
            at::add_out(cur_local_step_1d_, d_chunk_offset_t_, step_idx_plus1_consts_[static_cast<size_t>(s)]);
            at::add_out(cur_global_tick_1d_, d_base_tick_t_, cur_local_step_1d_);

            at::lt_out(tmp_b0_, done_step_t_, 0);
            at::ne_out(tmp_b1_, env_ended_t_, 0);
            tmp_b1_.bitwise_and_(step_active_b_);
            tmp_b1_.bitwise_and_(tmp_b0_);  // just_ended

            at::where_out(done_step_t_, tmp_b1_, cur_local_step_1d_, done_step_t_);
            at::where_out(done_outcome_t_, tmp_b1_, env_ended_t_, done_outcome_t_);

            at::eq_out(tmp_b2_, env_ended_t_, 1);
            tmp_b2_.bitwise_and_(tmp_b1_);  // just_finished
            at::where_out(finish_tick_t_, tmp_b2_, cur_global_tick_1d_, finish_tick_t_);

            at::sub_out(tmp_f0_, env_route_dist_t_, prev_prog_t_);
            tmp_f0_.clamp_min_(1e-6f);
            at::gt_out(tmp_1d_b0_, d_finish_prog_t_, 0.0f);
            at::sub_out(tmp_f1_, env_route_dist_t_, d_finish_prog_t_);
            tmp_f1_.clamp_min_(0.0f);
            at::where_out(tmp_f1_, tmp_1d_b0_, tmp_f1_, zeros_f32_);
            at::div_out(tmp_f1_, tmp_f1_, tmp_f0_);
            tmp_f1_.clamp_max_(1.0f);
            tmp_f1_.mul_(decision_dt_ms);
            at::sub_out(tmp_f0_, env_race_ms_t_, tmp_f1_);
            at::where_out(eff_ms_t_, tmp_b2_, tmp_f0_, eff_ms_t_);

            if (deactivate_done) {
                at::where_out(active_cur_t_, tmp_b1_, zeros_i32_, active_cur_t_);
            }

            // Budget violation fail-fast check (max_wall_hits, max_rescues, max_airborne_starts)
            at::ge_out(tmp_1d_b0_, d_max_wall_t_, 0);
            at::gt_out(tmp_b0_, wall_hits_t_, d_max_wall_t_);
            tmp_b0_.bitwise_and_(tmp_1d_b0_);

            at::ge_out(tmp_1d_b0_, d_max_resc_t_, 0);
            at::gt_out(tmp_b1_, rescues_t_, d_max_resc_t_);
            tmp_b1_.bitwise_and_(tmp_1d_b0_);
            tmp_b0_.bitwise_or_(tmp_b1_);

            at::ge_out(tmp_1d_b0_, d_max_air_t_, 0);
            at::gt_out(tmp_b1_, airborne_starts_t_, d_max_air_t_);
            tmp_b1_.bitwise_and_(tmp_1d_b0_);
            tmp_b0_.bitwise_or_(tmp_b1_);

            tmp_b0_.bitwise_and_(step_active_b_);  // budget_failed on this step

            at::lt_out(tmp_b1_, done_step_t_, 0);
            tmp_b1_.bitwise_and_(tmp_b0_);  // newly failed budget
            at::where_out(done_step_t_, tmp_b1_, cur_local_step_1d_, done_step_t_);
            at::where_out(done_outcome_t_, tmp_b1_, neg_ones_i32_, done_outcome_t_);

            if (deactivate_on_fail) {
                at::where_out(active_cur_t_, tmp_b0_, zeros_i32_, active_cur_t_);
            }
        }
    }

    cudaGraphExec_t get_or_capture_chunk_graph(
        int32_t chunk_k,
        bool audit_airborne,
        bool deactivate_done,
        bool deactivate_on_fail,
        bool run_fast_tail,
        int32_t block_threads,
        cudaStream_t caller_stream
    ) {
        const bool fused = has_fused_cuda_kernels();
        GraphKey key{chunk_k, audit_airborne, deactivate_done, deactivate_on_fail,
                     run_fast_tail, block_threads, fused};
        auto it = graph_cache_.find(key);
        if (it != graph_cache_.end()) {
            return it->second;
        }

        if (capture_stream_ == nullptr) {
            KART_CUDA_CHECK(cudaStreamCreateWithFlags(&capture_stream_, cudaStreamNonBlocking));
        }

        // Synchronize caller stream before saving live state for 0-ULP warmup isolation
        KART_CUDA_CHECK(cudaStreamSynchronize(caller_stream));
        std::vector<at::Tensor> saved_env;
        saved_env.reserve(all_env_tensors_.size());
        for (const auto& t : all_env_tensors_) {
            saved_env.push_back(t.clone());
        }
        KART_CUDA_CHECK(cudaStreamSynchronize(caller_stream));

        cudaGraphExec_t exec = nullptr;
        cudaGraph_t graph = nullptr;
        try {
            c10::cuda::CUDAStream ext_stream =
                c10::cuda::getStreamFromExternal(capture_stream_, device_index_);
            c10::cuda::CUDAStreamGuard stream_guard(ext_stream);

            // Warmup 1 pass on capture_stream_ so lazy CUDA/ATen kernels initialize outside capture
            chunk_wk_i32_.zero_();
            active_cur_t_.zero_();
            update_device_cfg(0, 0, 0, -1, -1, -1,
                              deactivate_done, deactivate_on_fail,
                              0.0f, 25.0f, capture_stream_);
            run_chunk_body_on_stream(
                chunk_k, audit_airborne, deactivate_done, deactivate_on_fail,
                run_fast_tail, block_threads, capture_stream_
            );
            KART_CUDA_CHECK(cudaStreamSynchronize(capture_stream_));

            // Capture fixed-K chunk graph (zero D2H sync inside capture!)
            cudaError_t b_err = cudaStreamBeginCapture(capture_stream_, cudaStreamCaptureModeThreadLocal);
            if (b_err == cudaSuccess) {
                run_chunk_body_on_stream(
                    chunk_k, audit_airborne, deactivate_done, deactivate_on_fail,
                    run_fast_tail, block_threads, capture_stream_
                );
                cudaError_t e_err = cudaStreamEndCapture(capture_stream_, &graph);
                if (e_err == cudaSuccess && graph != nullptr) {
                    cudaError_t i_err = cudaGraphInstantiate(&exec, graph, nullptr, nullptr, 0);
                    if (i_err != cudaSuccess) {
                        cudaGetLastError();
                        exec = nullptr;
                    }
                } else {
                    cudaGetLastError();
                }
            } else {
                cudaGetLastError();
            }
        } catch (...) {
            if (graph != nullptr) cudaGraphDestroy(graph);
            for (size_t i = 0; i < all_env_tensors_.size(); ++i) {
                all_env_tensors_[i].copy_(saved_env[i]);
            }
            KART_CUDA_CHECK(cudaStreamSynchronize(caller_stream));
            throw;
        }

        if (graph != nullptr) {
            cudaGraphDestroy(graph);
        }
        // Restore 100% of live env_ state bit-for-bit after warmup
        for (size_t i = 0; i < all_env_tensors_.size(); ++i) {
            all_env_tensors_[i].copy_(saved_env[i]);
        }
        KART_CUDA_CHECK(cudaStreamSynchronize(caller_stream));

        graph_cache_[key] = exec;
        return exec;
    }

    void fold_macro_segment_accum(
        int32_t base_tick,
        int32_t tick_cursor,
        int32_t k_seg,
        float finish_line_prog,
        float heavy_wall_slam_kmh,
        int32_t max_wall_hits,
        int32_t max_rescues,
        bool deactivate_done,
        bool deactivate_on_fail
    ) {
        // Fold megakernel per-segment k_acc_i32 / k_acc_f32 into unified rollout metrics
        at::Tensor wt = env_k_acc_i32_t_.select(1, 0);
        at::Tensor ps2 = env_k_acc_i32_t_.select(1, 1);
        at::Tensor rd = env_k_acc_i32_t_.select(1, 2);
        at::Tensor fd_step = env_k_acc_i32_t_.select(1, 4);
        at::Tensor fd_out = env_k_acc_i32_t_.select(1, 5);

        at::Tensor fd_rms = env_k_acc_f32_t_.select(1, 0);
        at::Tensor mw = env_k_acc_f32_t_.select(1, 2);
        at::Tensor fd_prog = env_k_acc_f32_t_.select(1, 4);
        at::Tensor fd_pprog = env_k_acc_f32_t_.select(1, 5);

        at::where_out(tmp_i32_, step_active_b_, wt, zeros_i32_);
        wall_hits_t_.add_(tmp_i32_);

        at::where_out(tmp_i32_, step_active_b_, ps2, zeros_i32_);
        ps2_ticks_t_.add_(tmp_i32_);

        at::where_out(tmp_i32_, step_active_b_, rd, zeros_i32_);
        rdown_ticks_t_.add_(tmp_i32_);

        at::where_out(tmp_f0_, step_active_b_, mw, zeros_f32_);
        tmp_f0_.clamp_min_(0.0f);
        at::maximum_out(max_wall_drop_t_, max_wall_drop_t_, tmp_f0_);
        at::gt_out(tmp_b0_, tmp_f0_, heavy_wall_slam_kmh);
        tmp_b0_.bitwise_and_(step_active_b_);
        tmp_i32_.copy_(tmp_b0_);
        heavy_slams_t_.add_(tmp_i32_);

        at::where_out(prog_m_t_, step_active_b_, env_route_dist_t_, prog_m_t_);
        at::where_out(speed_kmh_t_, step_active_b_, env_n57_spd_t_, speed_kmh_t_);
        at::where_out(race_ms_t_, step_active_b_, env_race_ms_t_, race_ms_t_);

        at::where_out(tmp_i32_, step_active_b_, env_rescues_t_, total_rescues_t_);
        at::maximum_out(total_rescues_t_, total_rescues_t_, tmp_i32_);
        at::sub_out(tmp_i32_, env_rescues_t_, rescues_base_t_);
        tmp_i32_.clamp_min_(0);
        at::where_out(tmp_i32_2_, step_active_b_, tmp_i32_, rescues_t_);
        at::maximum_out(rescues_t_, rescues_t_, tmp_i32_2_);

        // Done / finish inside segment: 1 <= fd_step <= k_seg
        at::gt_out(tmp_b0_, fd_step, 0);
        at::le_out(tmp_b1_, fd_step, k_seg);
        tmp_b0_.bitwise_and_(tmp_b1_);
        tmp_b0_.bitwise_and_(step_active_b_);
        at::lt_out(tmp_b1_, done_step_t_, 0);
        tmp_b0_.bitwise_and_(tmp_b1_);  // just_ended in segment

        at::add_out(tmp_i32_, fd_step, tick_cursor);
        at::where_out(done_step_t_, tmp_b0_, tmp_i32_, done_step_t_);
        at::where_out(done_outcome_t_, tmp_b0_, fd_out, done_outcome_t_);
        at::where_out(race_ms_t_, tmp_b0_, fd_rms, race_ms_t_);

        at::eq_out(tmp_b2_, fd_out, 1);
        tmp_b2_.bitwise_and_(tmp_b0_);  // just_finished
        at::add_out(tmp_i32_2_, tmp_i32_, base_tick);
        at::where_out(finish_tick_t_, tmp_b2_, tmp_i32_2_, finish_tick_t_);

        const float decision_dt_ms = static_cast<float>(ctx_->cfg().tick_ms * ctx_->cfg().repeat);
        at::sub_out(tmp_f0_, fd_prog, fd_pprog);
        tmp_f0_.clamp_min_(1e-6f);
        if (finish_line_prog > 0.0f) {
            at::sub_out(tmp_f1_, fd_prog, finish_line_prog);
            tmp_f1_.clamp_min_(0.0f);
        } else {
            tmp_f1_.zero_();
        }
        at::div_out(tmp_f1_, tmp_f1_, tmp_f0_);
        tmp_f1_.clamp_max_(1.0f);
        tmp_f1_.mul_(decision_dt_ms);
        at::sub_out(tmp_f0_, fd_rms, tmp_f1_);
        at::where_out(eff_ms_t_, tmp_b2_, tmp_f0_, eff_ms_t_);

        if (deactivate_done) {
            at::where_out(active_cur_t_, tmp_b0_, zeros_i32_, active_cur_t_);
        }

        // Budget violations
        tmp_b0_.zero_();
        if (max_wall_hits >= 0) {
            at::gt_out(tmp_b1_, wall_hits_t_, max_wall_hits);
            tmp_b0_.bitwise_or_(tmp_b1_);
        }
        if (max_rescues >= 0) {
            at::gt_out(tmp_b1_, rescues_t_, max_rescues);
            tmp_b0_.bitwise_or_(tmp_b1_);
        }
        tmp_b0_.bitwise_and_(step_active_b_);
        at::lt_out(tmp_b1_, done_step_t_, 0);
        tmp_b1_.bitwise_and_(tmp_b0_);
        tmp_i32_.fill_(tick_cursor + k_seg);
        at::where_out(done_step_t_, tmp_b1_, tmp_i32_, done_step_t_);
        at::where_out(done_outcome_t_, tmp_b1_, neg_ones_i32_, done_outcome_t_);
        if (deactivate_on_fail) {
            at::where_out(active_cur_t_, tmp_b0_, zeros_i32_, active_cur_t_);
        }
    }

    int32_t count_active_sync(cudaStream_t stream) {
        auto& hooks = search_orchestrator_cuda_hooks();
        if (hooks.launch_count_active != nullptr) {
            hooks.launch_count_active(
                active_cur_t_.data_ptr<int32_t>(), envs_,
                d_active_count_i32_.data_ptr<int32_t>(), stream
            );
            KART_CUDA_CHECK(cudaMemcpyAsync(
                h_active_i32_pinned_.data_ptr<int32_t>(),
                d_active_count_i32_.data_ptr<int32_t>(),
                sizeof(int32_t), cudaMemcpyDeviceToHost, stream
            ));
            KART_CUDA_CHECK(cudaStreamSynchronize(stream));
            return *h_active_i32_pinned_.data_ptr<int32_t>();
        }
        at::sum_out(d_active_count_i64_, active_cur_t_, at::IntArrayRef{0}, false, at::kLong);
        KART_CUDA_CHECK(cudaMemcpyAsync(
            h_active_i64_pinned_.data_ptr<int64_t>(),
            d_active_count_i64_.data_ptr<int64_t>(),
            sizeof(int64_t), cudaMemcpyDeviceToHost, stream
        ));
        KART_CUDA_CHECK(cudaStreamSynchronize(stream));
        return static_cast<int32_t>(*h_active_i64_pinned_.data_ptr<int64_t>());
    }

    int32_t compute_effective_steps_executed(
        int32_t total_T,
        bool check_early_done,
        cudaStream_t stream
    ) {
        if (total_T <= 0) return 0;
        if (!check_early_done) return total_T;
        const int32_t alive_end = count_active_sync(stream);
        if (alive_end > 0) return total_T;
        // Every active env terminated at its done_step <= total_T (inactive envs have done_step == -1 or 0)
        at::Tensor max_done = at::amax(done_step_t_);
        int32_t md = max_done.item<int32_t>();
        return std::max<int32_t>(0, std::min<int32_t>(total_T, md));
    }

    py::dict pack_metrics_dict(
        int32_t steps_executed,
        int32_t graph_ticks_dispatched,
        bool clone_outputs,
        const c10::optional<at::Tensor>& recorded_wk
    ) const {
        auto maybe_clone = [&](const at::Tensor& t) -> at::Tensor {
            return clone_outputs ? t.clone() : t;
        };
        at::Tensor finished_b = done_outcome_t_.eq(1);
        at::Tensor failed_b = done_outcome_t_.ne(0).bitwise_and_(done_outcome_t_.ne(1));
        at::Tensor clean_b = airborne_starts_t_.eq(0)
            .bitwise_and_(wall_hits_t_.eq(0))
            .bitwise_and_(rescues_t_.eq(0))
            .bitwise_and_(failed_b.logical_not());

        py::dict out;
        out["airborne_starts"] = maybe_clone(airborne_starts_t_);
        out["wall_hits"] = maybe_clone(wall_hits_t_);
        out["heavy_slams"] = maybe_clone(heavy_slams_t_);
        out["max_wall_drop_kmh"] = maybe_clone(max_wall_drop_t_);
        out["rescues"] = maybe_clone(rescues_t_);
        out["total_rescues"] = maybe_clone(total_rescues_t_);
        out["finish_tick"] = maybe_clone(finish_tick_t_);
        out["done_step"] = maybe_clone(done_step_t_);
        out["done_outcome"] = maybe_clone(done_outcome_t_);
        out["finished"] = finished_b;
        out["failed"] = failed_b;
        out["clean"] = clean_b;
        out["race_ms"] = maybe_clone(race_ms_t_);
        out["eff_ms"] = maybe_clone(eff_ms_t_);
        out["prog_m"] = maybe_clone(prog_m_t_);
        out["speed_kmh"] = maybe_clone(speed_kmh_t_);
        out["ps2_ticks"] = maybe_clone(ps2_ticks_t_);
        out["rdown_ticks"] = maybe_clone(rdown_ticks_t_);
        out["active_mask_out"] = maybe_clone(active_cur_t_);
        out["steps_executed"] = steps_executed;
        out["graph_ticks_dispatched"] = graph_ticks_dispatched;
        if (recorded_wk.has_value() && recorded_wk->defined()) {
            out["recorded_wk"] = *recorded_wk;
        }
        return out;
    }

    ContextT* ctx_ = nullptr;
    std::shared_ptr<KartSnapshotBank> snap_bank_;
    int device_index_ = 0;
    int32_t envs_ = 0;

    // Live zero-copy env views
    at::Tensor env_route_dist_t_;
    at::Tensor env_race_ms_t_;
    at::Tensor env_ended_t_;
    at::Tensor env_dec_wall_t_;
    at::Tensor env_wall_flag_t_;
    at::Tensor env_rescues_t_;
    at::Tensor env_held_keys_t_;
    at::Tensor env_hit_t_;
    at::Tensor env_n_pack_t_;
    at::Tensor env_f_pack_t_;
    at::Tensor env_n34_b50_t_;
    at::Tensor env_n35_ps_t_;
    at::Tensor env_n57_spd_t_;
    at::Tensor env_f25_wall_t_;
    at::Tensor env_k_acc_i32_t_;
    at::Tensor env_k_acc_f32_t_;
    at::Tensor env_macro_rdown_step_t_;
    at::Tensor env_macro_rdown_dir_t_;
    std::vector<at::Tensor> all_env_tensors_;

    // Pre-allocated persistent metric & scratch buffers (fixed addresses for CUDA Graphs)
    at::Tensor active_cur_t_;
    at::Tensor step_active_t_;
    at::Tensor airborne_starts_t_;
    at::Tensor wall_hits_t_;
    at::Tensor heavy_slams_t_;
    at::Tensor max_wall_drop_t_;
    at::Tensor rescues_base_t_;
    at::Tensor rescues_t_;
    at::Tensor total_rescues_t_;
    at::Tensor finish_tick_t_;
    at::Tensor done_step_t_;
    at::Tensor done_outcome_t_;
    at::Tensor race_ms_t_;
    at::Tensor eff_ms_t_;
    at::Tensor prog_m_t_;
    at::Tensor speed_kmh_t_;
    at::Tensor spd_before_t_;
    at::Tensor prev_prog_t_;
    at::Tensor ps2_ticks_t_;
    at::Tensor rdown_ticks_t_;

    at::Tensor zeros_i32_;
    at::Tensor ones_i32_;
    at::Tensor neg_ones_i32_;
    at::Tensor zeros_f32_;
    at::Tensor inf_eff_f32_;

    at::Tensor active_cur_b_;
    at::Tensor step_active_b_;
    at::Tensor valid_step_b_;
    at::Tensor tmp_b0_;
    at::Tensor tmp_b1_;
    at::Tensor tmp_b2_;
    at::Tensor tmp_b3_;
    at::Tensor tmp_1d_b0_;
    at::Tensor tmp_i32_;
    at::Tensor tmp_i32_2_;
    at::Tensor tmp_f0_;
    at::Tensor tmp_f1_;
    at::Tensor cur_local_step_1d_;
    at::Tensor cur_global_tick_1d_;

    at::Tensor d_cfg_i32_;
    at::Tensor d_cfg_f32_;
    at::Tensor d_base_tick_t_;
    at::Tensor d_chunk_offset_t_;
    at::Tensor d_valid_steps_t_;
    at::Tensor d_max_wall_t_;
    at::Tensor d_max_resc_t_;
    at::Tensor d_max_air_t_;
    at::Tensor d_finish_prog_t_;
    at::Tensor d_heavy_slam_kmh_t_;

    at::Tensor d_active_count_i32_;
    at::Tensor d_active_count_i64_;
    at::Tensor h_active_i32_pinned_;
    at::Tensor h_active_i64_pinned_;

    int32_t chunk_k_cap_ = 0;
    at::Tensor chunk_wk_i32_;
    std::vector<at::Tensor> step_idx_consts_;
    std::vector<at::Tensor> step_idx_plus1_consts_;

    cudaStream_t capture_stream_ = nullptr;
    std::map<GraphKey, cudaGraphExec_t> graph_cache_;
};

#undef KART_CUDA_CHECK

}  // namespace kart_cuda

#endif  // !defined(__CUDACC__) || defined(KART_SEARCH_ORCHESTRATOR_WITH_TORCH)
