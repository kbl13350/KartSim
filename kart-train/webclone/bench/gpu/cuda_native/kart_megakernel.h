#pragma once

#include <cuda_runtime.h>
#include <cstdint>

#include "kernels/obstacles_abi.h"

namespace kart_cuda {

struct SceneView {
    const float* t_a;
    const float* t_b;
    const float* t_c;
    const float* t_ab;
    const float* t_ac;
    const float* t_ny;
    const float* t_miny;
    const float* t_maxy;
    const float* t_normal;
    const int32_t* t_surface;
    const float* t_factor;
    const int32_t* t_rail;
    const float* t_aux;
    const int32_t* t_rc_id;
    const int32_t* t_rc_kind;
    const float* t_rc_params;
    const int32_t* grid_off;
    const int32_t* grid_items;
    const int32_t* floor_grid_off;
    const int32_t* floor_grid_items;
    const float4* tri_f4_0;  // {ax, ay, az, ny}
    const float4* tri_f4_1;  // {abx, aby, abz, miny}
    const float4* tri_f4_2;  // {acx, acy, acz, maxy}
    const float4* obb_tri_f4_0;  // {ax, ay, az, miny} (0-ULP exact vertices for OBB SAT)
    const float4* obb_tri_f4_1;  // {bx, by, bz, maxy}
    const float4* obb_tri_f4_2;  // {cx, cy, cz, ny}
    const float* cell_min_y;     // [gw * gh] per-cell conservative min Y (+inf if empty)
    const float* cell_max_y;     // [gw * gh] per-cell conservative max Y (-inf if empty)
    int32_t gx0;
    int32_t gy0;
    int32_t gw;
    int32_t gh;
    int32_t ntri;
    int32_t cell_max;
    uint8_t physics_version;
    uint8_t has_special;
    uint8_t has_consumers;
    // Dynamic obstacle descriptors are embedded by value so all pointed-to
    // arrays remain device pointers in the kernel argument.  The static
    // HAS_OBSTACLES=false instantiation never reads these fields.
    uint8_t has_obstacles;
    kart_gpu::obstacles::ObstaclesSceneView obstacles_scene;
};

struct RouteView {
    int32_t n_sections;
    int32_t first_sec;
    int32_t lap_target;
    const float* sec_len;
    const int32_t* out_start;
    const int32_t* out_to;
    const int32_t* out_final;
    const float* out_norm;
    const float* out_tri;
    const int32_t* in_start;
    const int32_t* in_from;
    const float* in_norm;
    const float* in_tri;
    const int32_t* frame_start;
    const float* frame_pos;
    const float* frame_fwd;
    const float* frame_up;
    const float* frame_prefix;
    const double* gate_out_c;
    const double* gate_out_n;
    const int32_t* next_sec;
    const double* chord;
    const double* progress_metres;
    const int32_t* branch_start;
    const int32_t* branch_exits;
    const int32_t* shortcut_pref;
    uint8_t has_branch;
};

struct SimConfig {
    int32_t envs;
    int32_t stride_env;
    int32_t substeps_per_tick;
    int32_t repeat;
    int32_t tick_ms;
    int32_t slot_cap;
    int32_t env_laps;
    int32_t anim_max_state;

    int64_t visual_mode_stride;
    int64_t mode0_stride;
    int64_t item_mode_stride;

    float substep_dt;
    float raw_half_w;
    float raw_half_l;
    float raw_h;
    float scale_x;
    float scale_y;
    float wheel_pos;
    float obb_voff;
    float obb_hx;
    float obb_hy;
    float obb_hz;

    float drift_max_gauge;
    float drift_boost_tick;
    float normal_booster_time;
    float team_booster_time;
    float start_booster_time;
    float inst_gauge_len;
    float inst_min_usable;
    uint32_t inst_cooldown_u32;
    float inst_min_vel_loss;
    float charge_wall;
    float charge_wall_added;
    uint32_t charger_use_count_u32;
    float charger_use_time;
    float dual_trans_low;
    float dual_tick_min;
    float dual_tick_max;
    uint32_t wall_coll_cooldown_u32;
    float wall_max_loss;
    float wall_min_loss;
    double auto_charge_low_vis;
    double transform_time_vis;
    double shortcut_reward;
    double shortcut_penalty;

    uint8_t item_mode;
    uint8_t team_booster;
    uint8_t team_direct;
    uint8_t grip_mode;
    uint8_t dual_enabled;
    uint8_t dual_auto;
    uint8_t dual_auto_arm;
    uint8_t transform_auto;
    uint8_t js_parity;
    uint8_t zero_drop_v8;
    float substep_consts[45];  // passed by value -> hardware constant bank c[0x0], multi-kart & CUDA-Graph safe
};

struct EnvView {
    // LiveDevice body, wheel & runtime tensors
    float* pos;
    double* pos_lo;
    float* vel;
    double* vel_lo;
    float* ang;
    float* right;
    float* forward;
    float* up;

    float* hit;
    float* normals;
    float* comp;
    float* delta;
    float* avg_n;
    float* sv;
    float* aux;
    float* grounded;
    float* obstacle;
    int32_t* surface;
    float* road_factor;
    float* rail;
    int32_t* rail_id;
    int32_t* rc_id;

    float* gravity;
    float* special_n;
    float* staged_f;
    float* staged_t;
    float* force;
    float* torque;
    const float* extra;

    float* n_pack;
    float* f_pack;
    int64_t* now_i;
    int64_t* moto_i;

    float* fwd_in;
    float* rev_in;
    float* raw_steer;
    float* inverted;

    const int32_t* visual_mode;
    const int32_t* mode0;
    const int32_t* item_mode_t;
    const float* substep_consts;  // 45 float32s

    // Templates & KartAnimation tables
    const float* fresh_vec;  // 71
    const float* fresh_num;  // 90
    const float* fresh_flg;  // 34
    const int32_t* anim_has_clip;
    const double* anim_dur;
    const int32_t* anim_next;

    // GpuVecEnv RL & control tensors
    int32_t* held_keys;    // (B, 7)
    int32_t* ordered_held; // raw driver keys survive automatic rescue
    int32_t* ordered_rescues;
    int32_t* ordered_valid;
    int32_t* ordered_acc_meta;
    double* ordered_tacho_ms;
    int32_t* want_keys;    // (B, 7)
    int32_t* decoded;      // (B, 5)
    int32_t* acc_i32;      // (B, 10)
    float* drift_time;     // (B,)
    int32_t* drift_dir;    // (B,)
    int32_t* speed_slots;  // (B, slot_cap)
    int32_t* slot_dis;     // (B, slot_cap)
    int32_t* nitro;        // (B,)
    float* team_q;         // (B, 32)
    int32_t* team_q_len;   // (B,)
    double* team_win_end;  // (B,)

    int32_t* anim_state;     // (B,)
    double* anim_entered;    // (B,)
    double* anim_override;   // (B,)
    float* anim_last_ps;     // (B,)

    float* saved_accel;      // (B,)
    float* saved_drag;       // (B,)

    float* last_pos;         // (B, 3)
    int32_t* route_sec;      // (B,)
    int32_t* route_lap;      // (B,)
    float* route_local;      // (B,)
    float* route_comp;       // (B,)
    float* route_dist;       // (B,)

    int32_t* rl_sec;         // (B,)
    double* rl_base;         // (B,)
    int32_t* sec_before;     // (B,)
    int32_t* steps;          // (B,)
    int32_t* wall_flag;      // (B,)
    const int32_t* official; // (B,)
    float* prev_act;         // (B, 5)

    double* now_ms;          // (B,)
    const double* start_at;  // (B,)
    float* race_ms;          // (B,)
    double* charger_exp;     // (B,)
    double* low_spd_at;      // (B,)

    double* shortcut_bonus;        // (B,)
    int64_t* shortcut_awarded;     // (B, max(1, n_sections))
    const int32_t* shortcut_base_lap;  // (B,)
    int32_t* shortcut_choices;     // (max(1, n_sections),)
    int32_t* shortcut_entries;     // (max(1, n_sections),)

    int32_t* rescues;           // (B,)
    int32_t* rescue_grace;      // (B,)
    int32_t* act_active;        // (B,)
    int32_t* ended;             // (B,)
    int32_t* dec_wall;          // (B,)
    int32_t* dec_rescued;       // (B,)
    int32_t* dec_nitro_grants;  // (B,)

    // V19/V20 multi-tick macro & telemetry buffers
    int32_t* macro_rdown_step;  // (B,)
    int32_t* macro_rdown_dir;   // (B,)
    int32_t* k_running;         // (B,)
    float* k_pre_ps;            // (B,)
    int32_t* k_acc_i32;         // (B, 6)
    float* k_acc_f32;           // (B, 8)

    // Optional mutable dynamic-obstacle workspace.  It is zero-initialized
    // for legacy/static callers and only consumed by HAS_OBSTACLES=true.
    uint8_t has_obstacles;
    kart_gpu::obstacles::ObstaclesEnvView obstacles_env;
};

// Host kernel launchers (implemented in kart_megakernel.cu)
void launch_kart_step_ordered_events(
    const SceneView& scene, const RouteView& route, const SimConfig& cfg, const EnvView& env,
    const int32_t* events, const int32_t* lengths, int32_t event_cap,
    const int32_t* active_mask, bool run_fast_tail, int32_t block_threads, cudaStream_t stream
);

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
);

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
);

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
);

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
);

void launch_query_v22_rays_fp32(
    const SceneView& scene,
    const float* origins,      // [B, 12, 3] f32
    const float* dirs,         // [B, 12, 3] f32 (unit dirs)
    const float* ranges,       // [12] f32
    float* out_frac,           // [B, 12] f32
    const int32_t* env_mask,   // optional [B] i32 (nullable; 0 -> early return, zero HBM write)
    int32_t num_envs,
    int32_t block_threads,
    cudaStream_t stream
);

void launch_kart_v22_step_1x8ms(
    const SceneView& scene,
    const RouteView& route,
    const SimConfig& cfg,
    const EnvView& env,
    const uint8_t* wk0_u8,     // [B, 7] u8 (non-null if wk_is_u8)
    const int32_t* wk0_i32,    // [B, 7] i32 (non-null if !wk_is_u8)
    bool wk_is_u8,
    const int32_t* active_mask,  // optional [B] i32 (nullable)
    float heavy_wall_slam_kmh,
    int32_t* out_i32,          // [B, 8] i32 telemetry (same contract as 2x8ms)
    float* out_f32,            // [B, 4] f32 telemetry (same contract as 2x8ms)
    int32_t block_threads,
    cudaStream_t stream
);

void launch_kart_v22_step_2x8ms(
    const SceneView& scene,
    const RouteView& route,
    const SimConfig& cfg,
    const EnvView& env,
    const uint8_t* wk0_u8,     // [B, 7] u8 (non-null if wk_is_u8)
    const uint8_t* wk1_u8,     // [B, 7] u8 (non-null if wk_is_u8)
    const int32_t* wk0_i32,    // [B, 7] i32 (non-null if !wk_is_u8)
    const int32_t* wk1_i32,    // [B, 7] i32 (non-null if !wk_is_u8)
    bool wk_is_u8,
    const int32_t* active_mask,  // optional [B] i32 (nullable)
    float heavy_wall_slam_kmh,
    int32_t* out_i32,          // [B, 8] i32 telemetry
    float* out_f32,            // [B, 4] f32 telemetry
    int32_t block_threads,
    cudaStream_t stream
);

void launch_v22_fused_obs_122(
    const SceneView& scene,
    const SimConfig& cfg,
    const EnvView& env,
    const int32_t* held_3,         // [B, 3] i32
    const float* prev_act_6,       // [B, 6] f32
    const int32_t* airborne_ticks, // [B] i32
    float* prev_slip,              // [B] f32 (read & updated in-place for active envs)
    const float* lut_pos,          // [n_bins + 1, 3] f32
    const float* lut_fwd,          // [n_bins + 1, 3] f32
    const float* sec_offset,       // [n_sections] f32
    const float* lookahead,        // [12] f32
    const float* ray_cos,          // [12] f32
    const float* ray_sin,          // [12] f32
    const float* ray_height,       // [12] f32
    const float* ray_range,        // [12] f32
    const int32_t* env_mask,       // optional [B] i32 (nullable; 0 -> early return, zero HBM write)
    float* out_obs,                // [B, 122] f32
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
);


// Dynamic-obstacle launch entrypoints are implemented in independent CUDA translation units.
void launch_kart_step_ordered_events_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const int32_t*, const int32_t*, int32_t, const int32_t*, uint8_t, int32_t, cudaStream_t);
void launch_kart_step_want_keys_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const int32_t*, const int32_t*, uint8_t, int32_t, cudaStream_t);
void launch_kart_v22_step_1x8ms_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const uint8_t*, const int32_t*, bool, const int32_t*, float, int32_t*, float*, int32_t, cudaStream_t);
void launch_kart_v22_step_2x8ms_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const uint8_t*, const uint8_t*, const int32_t*, const int32_t*, bool, const int32_t*, float, int32_t*, float*, int32_t, cudaStream_t);
void launch_kart_rollout_want_keys_k_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const uint8_t*, int32_t, int32_t, int32_t, int32_t, const int32_t*, uint8_t, uint8_t, uint8_t, uint8_t, int32_t, cudaStream_t);
void launch_kart_rollout_macro_k_obstacles(const SceneView&, const RouteView&, const SimConfig&, const EnvView&, const float*, int32_t, int32_t, int32_t, int32_t, int32_t, uint8_t, float, const int32_t*, int32_t, const int32_t*, uint8_t*, uint8_t, const int32_t*, uint8_t, uint8_t, uint8_t, uint8_t, int32_t, cudaStream_t);

}  // namespace kart_cuda
