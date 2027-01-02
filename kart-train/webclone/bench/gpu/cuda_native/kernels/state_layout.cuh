#pragma once

// Single-responsibility module: Simulation constants, 45-float kart param indices,
// register-resident KartRegState layout, load/store diff-write, and Stage A key decode.

#include "kernels/ieee_math.cuh"

namespace kart_cuda {

// ============================================================================
// Constants (exact IEEE-754 float32 / float64 literals matching Triton & JS)
// ============================================================================
constexpr float WHEEL_HEIGHT_F32 = 0.5f;
constexpr float BODY_HALF_HEIGHT_F32 = 0.5f;
constexpr float RAY_WIDTH_F32 = 0.800000011920929f;
constexpr float WIDTH_INSET_F32 = 0.800000011920929f;
constexpr float ORIGIN_LIFT_F32 = 0.5f;
constexpr float PARALLEL_EPSILON_F32 = 0.00010000000474974513f;
// #27: the original client adds X, Z, Y in our Y-up coordinates. The
// positive static cutoff is double 0.0001, just above its binary32 rounding.
// Keep the previous GPU cutoff (0x38d1b718) for unversioned recordings.
__device__ __forceinline__ bool static_ray_parallel(uint8_t version, float det) {
    return version == 1
        ? (det > -PARALLEL_EPSILON_F32 && det < PARALLEL_EPSILON_F32)
        : (det > -0.0001f && det <= 0.0001f);
}

__device__ __forceinline__ float ray_dot(
    uint8_t version, float x, float y, float z, float a, float b, float c
) {
    return version == 1 ? dot3_xyz(x, y, z, a, b, c) : dot3_xzy(x, y, z, a, b, c);
}

constexpr float WALL_NORMAL_Y_F32 = 0.6499999761581421f;
constexpr float PHYSICS_SUBSTEP_F32 = 0.0020000000949949026f;

constexpr int32_t SURFACE_MR = 1;
constexpr int32_t SURFACE_HW = 2;
constexpr int32_t BOOSTER_SLOT = 6;
constexpr int32_t TEAM_BOOSTER_SLOT = 14;
constexpr int32_t RESCUE_LIMIT = 3;
constexpr double REWARD_PER_M = 0.05;

constexpr int32_t MAX_RAY_CELLS = 8;
constexpr int32_t MAX_OBB_CELLS = 16;
constexpr int32_t MAX_OBB_HITS = 16;


// 45-float packed kart constant indices (matching k_fused_substep.py)
constexpr int C_START_ACCEL = 0;
constexpr int C_TRANS_ACCEL = 1;
constexpr int C_BOOST_ACCEL = 2;
constexpr int C_DRIFT_MUL = 3;
constexpr int C_DUAL_MUL = 4;
constexpr int C_INST_FACTOR = 5;
constexpr int C_WALL_MIN_BOUND = 6;
constexpr int C_ESCAPE_FORCE = 7;
constexpr int C_BACKWARD_ACCEL = 8;
constexpr int C_GRIP_BRAKE = 9;
constexpr int C_SLIP_BRAKE = 10;
constexpr int C_USE_TRANSFORM = 11;

constexpr int C_MAX_STEER_DEG = 12;
constexpr int C_STEER_CONSTRAINT = 13;
constexpr int C_FRONT_GRIP = 14;
constexpr int C_REAR_GRIP = 15;
constexpr int C_DRIFT_TRIG_FACTOR = 16;
constexpr int C_DRIFT_TRIG_TIME = 17;
constexpr int C_DRIFT_SLIP_FACTOR = 18;
constexpr int C_DRIFT_LEAN_FACTOR = 19;
constexpr int C_STEER_LEAN_FACTOR = 20;
constexpr int C_CORNER_DRAW_FACTOR = 21;
constexpr int C_DRIFT_MAX_GAUGE = 22;
constexpr int C_MOTORCYCLE = 23;

constexpr int C_SPRING = 24;
constexpr int C_POSD = 25;
constexpr int C_NEGD = 26;
constexpr int C_HALF_W = 27;
constexpr int C_HALF_L = 28;
constexpr int C_MASS = 29;
constexpr int C_AIR = 30;

constexpr int C_CHARGE_BOOST_SPEED = 31;
constexpr int C_AUTO_CHARGE_LOW = 32;
constexpr int C_INST_LENGTH = 33;
constexpr int C_INST_GRIP = 34;
constexpr int C_INST_BOOST = 35;
constexpr int C_INST_BOOST_ADDED = 36;
constexpr int C_DRIFT_GAUGE_FACTOR = 37;
constexpr int C_CHARGE_BOOST_ADDED = 38;
constexpr int C_WALL_COOLDOWN = 39;
constexpr int C_DRIFT_GAUGE_RESET = 40;
constexpr int C_DRIFT_GAUGE_PRESERVE = 41;
constexpr int C_WALL_MIN_VEL = 42;
constexpr int C_INST_COOLDOWN = 43;
constexpr int C_INST_MIN_VEL = 44;

// Active f_pack indices managed in register bitmask f_bits (0..33)
constexpr uint64_t MANAGED_F_MASK =
    (1ULL << 0) | (1ULL << 1) | (1ULL << 2) | (1ULL << 3) | (1ULL << 4) |
    (1ULL << 5) | (1ULL << 6) | (1ULL << 7) | (1ULL << 8) | (1ULL << 9) |
    (1ULL << 10) | (1ULL << 11) | (1ULL << 12) | (1ULL << 13) | (1ULL << 16) |
    (1ULL << 17) | (1ULL << 18) | (1ULL << 19) | (1ULL << 20) | (1ULL << 21) |
    (1ULL << 22) | (1ULL << 23) | (1ULL << 24) | (1ULL << 25) | (1ULL << 26) |
    (1ULL << 27) | (1ULL << 28) | (1ULL << 29) | (1ULL << 30) | (1ULL << 31) |
    (1ULL << 33);

// ============================================================================
// Register-Resident Per-Environment Hot State
// ============================================================================
struct KartRegState {
    // High-precision body pose & velocity (B4/B5: px/py/pz f32; pos_lo/vel_lo fetched from VRAM only when non-zero)
    float px, py, pz;
    float vx, vy, vz;
    float ax, ay, az;
    float rx, ry, rz;
    float fx, fy, fz;
    float ux, uy, uz;
    float comp0, comp1, comp2, comp3;
    float staged_fx, staged_fy, staged_fz;
    float staged_tx, staged_ty, staged_tz;
    float snx, sny, snz;
    float grav_x, grav_y, grav_z;

    // Ground/surface state carried across substeps & frames
    int32_t surface_code;
    bool grounded_b;
    bool has_pos_lo;
    bool has_vel_lo;
    bool pos_lo_dirty;
    bool vel_lo_dirty;
    bool staged_dirty;
    bool grav_was_std;
    bool rescued_any;
    uint8_t wheel_hit_mask;

    // Timestamps & substep inputs
    int64_t now_i;
    int64_t moto_i;
    float fwd_in_f;
    float rev_in_f;
    float raw_steer_f;
    float saved_accel_f;
    float saved_drag_f;

    // Packed 34 boolean f_pack flags (+ initial canonical snapshot for diff-write in store_env_state)
    uint64_t f_bits;
    uint64_t f_bits_init;

    // Hot n_pack numbers kept register-resident across all 4*K substeps
    float n0_trig_timer;
    float n1_gauge_elapsed;
    float n2_pending;
    float n3_committed;
    float n6_tg_chg;
    float n7_inst_gauge;
    float n9_inst_a;
    float n10_inst_cd_a;
    float n11_rr_init;
    float n12_rr_rem;
    float n13_refill_a;
    float n15_wall_a;
    float n16_crash_a;
    float n17_crash_n;
    float n19_now_f;
    float n21_last_pending;
    float n22_rev_acc;
    float n23_steer_env;
    float n24_steer_angle;
    float n25_tire_trans;
    float n26_moto_ts_f;
    float n27_moto_torque;
    float n28_trig_raw;
    float n29_road_trans;
    float n30_drift_decay;
    float n31_tire_env;
    float n32_tire_env_rate;
    float n33_b44;
    float n34_b50;
    float n35_ps;
    float n36_state_rem;
    float n37_dual_mode;
    float n38_dual_state;
    float n40_live_accel;
    float n41_live_drag;
    float n44_g_div;
    float n50_anim_slot;
    float n52_speed_fwd;
    float n53_speed_right;
    float n54_speed_up;
    float n55_speed_body;
    float n57_cached_kmh;
    float n58_shock;
    float n59_strength;
    float n60_audio;
    float n61_steer_gain;
    float n62_cooldown_rc;
    float n63_motion_mode;
    float n65_rail_delay;
    float n76_low_time;
    float n77_high_time;
    float n79_b6c;
    float n84_dual_rem;

    // Control & RL hot fields
    uint32_t hk_bits;   // bits 0..6 = held_keys[0..6]
    uint32_t acc_bits;  // bits 0..4 = left_held, right_held, raw_drift, der_drift, started_hold
    int32_t fwd_src;
    int32_t rev_src;
    int32_t raw_st;
    int32_t marker;
    int32_t press_cnt;
    float drift_time;
    int32_t drift_dir;
    int32_t nitro;

    double now_ms;
    double start_at;
    double charger_exp;
    float race_ms;

    // Route hot state
    float last_px, last_py, last_pz;
    int32_t route_sec;
    int32_t route_lap;
    float route_local;
    float route_comp;
    float route_dist;
    int32_t rl_sec;
    double rl_base;

    // Per-tick decision flags (B4: dec_5h packed into dec_bits; wk_cur packed as uint8_t[7])
    int32_t sec_before;
    int32_t act_active;
    int32_t ended;
    int32_t dec_wall;
    int32_t dec_rescued;
    int32_t dec_nitro_grants;
    uint32_t dec_bits;   // [0:2]=steer(0..3), [2:4]=accel(0..2), [4]=drift, [5]=boost, [6]=exceed
    uint8_t wk_cur[7];
};

__device__ __forceinline__ int32_t dec_steer(uint32_t dec_bits) { return static_cast<int32_t>(dec_bits & 3u); }
__device__ __forceinline__ int32_t dec_accel(uint32_t dec_bits) { return static_cast<int32_t>((dec_bits >> 2) & 3u); }
__device__ __forceinline__ int32_t dec_drift(uint32_t dec_bits) { return static_cast<int32_t>((dec_bits >> 4) & 1u); }
__device__ __forceinline__ int32_t dec_boost(uint32_t dec_bits) { return static_cast<int32_t>((dec_bits >> 5) & 1u); }
__device__ __forceinline__ int32_t dec_exceed(uint32_t dec_bits) { return static_cast<int32_t>((dec_bits >> 6) & 1u); }
__device__ __forceinline__ uint32_t pack_dec_bits(int32_t d0, int32_t d1, int32_t d2, int32_t d3, int32_t d4) {
    return (static_cast<uint32_t>(d0) & 3u) |
           ((static_cast<uint32_t>(d1) & 3u) << 2) |
           ((static_cast<uint32_t>(d2) & 1u) << 4) |
           ((static_cast<uint32_t>(d3) & 1u) << 5) |
           ((static_cast<uint32_t>(d4) & 1u) << 6);
}

__device__ __forceinline__ void load_env_state(
    int32_t e,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st
) {
    const int64_t e3 = static_cast<int64_t>(e) * 3;
    const int64_t e4 = static_cast<int64_t>(e) * 4;
    const int64_t se = static_cast<int64_t>(cfg.stride_env);

    st.px = env.pos[e3 + 0];
    st.py = env.pos[e3 + 1];
    st.pz = env.pos[e3 + 2];
    st.has_pos_lo = (env.pos_lo[e3 + 0] != 0.0) || (env.pos_lo[e3 + 1] != 0.0) || (env.pos_lo[e3 + 2] != 0.0);
    st.vx = env.vel[e3 + 0];
    st.vy = env.vel[e3 + 1];
    st.vz = env.vel[e3 + 2];
    st.has_vel_lo = (env.vel_lo[e3 + 0] != 0.0) || (env.vel_lo[e3 + 1] != 0.0) || (env.vel_lo[e3 + 2] != 0.0);
    st.pos_lo_dirty = false;
    st.vel_lo_dirty = false;

    st.ax = env.ang[e3 + 0];
    st.ay = env.ang[e3 + 1];
    st.az = env.ang[e3 + 2];
    st.rx = env.right[e3 + 0];
    st.ry = env.right[e3 + 1];
    st.rz = env.right[e3 + 2];
    st.fx = env.forward[e3 + 0];
    st.fy = env.forward[e3 + 1];
    st.fz = env.forward[e3 + 2];
    st.ux = env.up[e3 + 0];
    st.uy = env.up[e3 + 1];
    st.uz = env.up[e3 + 2];

    st.comp0 = env.comp[e4 + 0];
    st.comp1 = env.comp[e4 + 1];
    st.comp2 = env.comp[e4 + 2];
    st.comp3 = env.comp[e4 + 3];

    st.staged_fx = env.staged_f[e3 + 0];
    st.staged_fy = env.staged_f[e3 + 1];
    st.staged_fz = env.staged_f[e3 + 2];
    st.staged_tx = env.staged_t[e3 + 0];
    st.staged_ty = env.staged_t[e3 + 1];
    st.staged_tz = env.staged_t[e3 + 2];
    st.staged_dirty =
        (__float_as_uint(st.staged_fx) != 0u) ||
        (__float_as_uint(st.staged_fy) != 0u) ||
        (__float_as_uint(st.staged_fz) != 0u) ||
        (__float_as_uint(st.staged_tx) != 0u) ||
        (__float_as_uint(st.staged_ty) != 0u) ||
        (__float_as_uint(st.staged_tz) != 0u);
    st.snx = env.special_n[e3 + 0];
    st.sny = env.special_n[e3 + 1];
    st.snz = env.special_n[e3 + 2];
    st.grav_x = env.gravity[e3 + 0];
    st.grav_y = env.gravity[e3 + 1];
    st.grav_z = env.gravity[e3 + 2];
    st.grav_was_std =
        (__float_as_uint(st.grav_x) == 0u) &&
        (__float_as_uint(st.grav_y) == __float_as_uint(-58.80000305175781f)) &&
        (__float_as_uint(st.grav_z) == 0x80000000u);
    st.rescued_any = false;

    uint8_t whm_init = 0u;
    if (env.hit[e4 + 0] > 0.5f) whm_init |= 1u;
    if (env.hit[e4 + 1] > 0.5f) whm_init |= 2u;
    if (env.hit[e4 + 2] > 0.5f) whm_init |= 4u;
    if (env.hit[e4 + 3] > 0.5f) whm_init |= 8u;
    st.wheel_hit_mask = whm_init;

    st.grounded_b = (env.grounded[e] > 0.0f);
    st.surface_code = env.surface[e];
    st.now_i = env.now_i[e];
    st.moto_i = env.moto_i[e];
    st.fwd_in_f = env.fwd_in[e];
    st.rev_in_f = env.rev_in[e];
    st.raw_steer_f = env.raw_steer[e];
    st.saved_accel_f = env.saved_accel[e];
    st.saved_drag_f = env.saved_drag[e];

    uint64_t fb = 0ULL;
    uint64_t fb_clean = 0ULL;
    #pragma unroll
    for (int fi = 0; fi < 34; ++fi) {
        if ((MANAGED_F_MASK >> fi) & 1ULL) {
            const float fv_i = env.f_pack[fi * se + e];
            const bool b = (fv_i != 0.0f);
            if (b) {
                fb |= (1ULL << fi);
            }
            const float canon = b ? 1.0f : 0.0f;
            if (__float_as_uint(fv_i) == __float_as_uint(canon)) {
                fb_clean |= (1ULL << fi);
            }
        }
    }
    st.f_bits = fb;
    st.f_bits_init = (fb & fb_clean) | ((~fb) & (~fb_clean));

    st.n0_trig_timer = env.n_pack[0 * se + e];
    st.n1_gauge_elapsed = env.n_pack[1 * se + e];
    st.n2_pending = env.n_pack[2 * se + e];
    st.n3_committed = env.n_pack[3 * se + e];
    st.n6_tg_chg = env.n_pack[6 * se + e];
    st.n7_inst_gauge = env.n_pack[7 * se + e];
    st.n9_inst_a = env.n_pack[9 * se + e];
    st.n10_inst_cd_a = env.n_pack[10 * se + e];
    st.n11_rr_init = env.n_pack[11 * se + e];
    st.n12_rr_rem = env.n_pack[12 * se + e];
    st.n13_refill_a = env.n_pack[13 * se + e];
    st.n15_wall_a = env.n_pack[15 * se + e];
    st.n16_crash_a = env.n_pack[16 * se + e];
    st.n17_crash_n = env.n_pack[17 * se + e];
    st.n19_now_f = env.n_pack[19 * se + e];
    st.n21_last_pending = env.n_pack[21 * se + e];
    st.n22_rev_acc = env.n_pack[22 * se + e];
    st.n23_steer_env = env.n_pack[23 * se + e];
    st.n24_steer_angle = env.n_pack[24 * se + e];
    st.n25_tire_trans = env.n_pack[25 * se + e];
    st.n26_moto_ts_f = env.n_pack[26 * se + e];
    st.n27_moto_torque = env.n_pack[27 * se + e];
    st.n28_trig_raw = env.n_pack[28 * se + e];
    st.n29_road_trans = env.n_pack[29 * se + e];
    st.n30_drift_decay = env.n_pack[30 * se + e];
    st.n31_tire_env = env.n_pack[31 * se + e];
    st.n32_tire_env_rate = env.n_pack[32 * se + e];
    st.n33_b44 = env.n_pack[33 * se + e];
    st.n34_b50 = env.n_pack[34 * se + e];
    st.n35_ps = env.n_pack[35 * se + e];
    st.n36_state_rem = env.n_pack[36 * se + e];
    st.n37_dual_mode = env.n_pack[37 * se + e];
    st.n38_dual_state = env.n_pack[38 * se + e];
    st.n40_live_accel = env.n_pack[40 * se + e];
    st.n41_live_drag = env.n_pack[41 * se + e];
    st.n44_g_div = env.n_pack[44 * se + e];
    st.n50_anim_slot = env.n_pack[50 * se + e];
    st.n52_speed_fwd = env.n_pack[52 * se + e];
    st.n53_speed_right = env.n_pack[53 * se + e];
    st.n54_speed_up = env.n_pack[54 * se + e];
    st.n55_speed_body = env.n_pack[55 * se + e];
    st.n57_cached_kmh = env.n_pack[57 * se + e];
    st.n58_shock = env.n_pack[58 * se + e];
    st.n59_strength = env.n_pack[59 * se + e];
    st.n60_audio = env.n_pack[60 * se + e];
    st.n61_steer_gain = env.n_pack[61 * se + e];
    st.n62_cooldown_rc = env.n_pack[62 * se + e];
    st.n63_motion_mode = env.n_pack[63 * se + e];
    st.n65_rail_delay = env.n_pack[65 * se + e];
    st.n76_low_time = env.n_pack[76 * se + e];
    st.n77_high_time = env.n_pack[77 * se + e];
    st.n79_b6c = env.n_pack[79 * se + e];
    st.n84_dual_rem = env.n_pack[84 * se + e];

    uint32_t hkb = 0u;
    const int64_t hk_off = static_cast<int64_t>(e) * 7;
    #pragma unroll
    for (int k = 0; k < 7; ++k) {
        if (env.held_keys[hk_off + k] != 0) hkb |= (1u << k);
    }
    st.hk_bits = hkb;

    const int64_t ac_off = static_cast<int64_t>(e) * 10;
    uint32_t acb = 0u;
    #pragma unroll
    for (int k = 0; k < 5; ++k) {
        if (env.acc_i32[ac_off + k] != 0) acb |= (1u << k);
    }
    st.acc_bits = acb;
    st.fwd_src = env.acc_i32[ac_off + 5];
    st.rev_src = env.acc_i32[ac_off + 6];
    st.raw_st = env.acc_i32[ac_off + 7];
    st.marker = env.acc_i32[ac_off + 8];
    st.press_cnt = env.acc_i32[ac_off + 9];

    st.drift_time = env.drift_time[e];
    st.drift_dir = env.drift_dir[e];
    st.nitro = env.nitro[e];

    st.now_ms = env.now_ms[e];
    st.start_at = env.start_at[e];
    st.charger_exp = env.charger_exp[e];
    st.race_ms = env.race_ms[e];

    st.last_px = env.last_pos[e3 + 0];
    st.last_py = env.last_pos[e3 + 1];
    st.last_pz = env.last_pos[e3 + 2];
    st.route_sec = env.route_sec[e];
    st.route_lap = env.route_lap[e];
    st.route_local = env.route_local[e];
    st.route_comp = env.route_comp[e];
    st.route_dist = env.route_dist[e];
    st.rl_sec = env.rl_sec[e];
    st.rl_base = env.rl_base[e];

    st.sec_before = env.sec_before[e];
    st.act_active = env.act_active[e];
    st.ended = env.ended[e];
    st.dec_wall = env.dec_wall[e];
    st.dec_rescued = env.dec_rescued[e];
    st.dec_nitro_grants = env.dec_nitro_grants[e];
    st.dec_bits = 0u;
    #pragma unroll
    for (int k = 0; k < 7; ++k) st.wk_cur[k] = 0u;
}

template <bool FAST_SPEED_MODE>
__device__ __forceinline__ void store_env_state(
    int32_t e,
    const SimConfig& cfg,
    const EnvView& env,
    const KartRegState& st
) {
    const int64_t e3 = static_cast<int64_t>(e) * 3;
    const int64_t e4 = static_cast<int64_t>(e) * 4;
    const int64_t se = static_cast<int64_t>(cfg.stride_env);

    if (st.pos_lo_dirty) {
        env.pos[e3 + 0] = st.px;
        env.pos[e3 + 1] = st.py;
        env.pos[e3 + 2] = st.pz;
        env.pos_lo[e3 + 0] = 0.0;
        env.pos_lo[e3 + 1] = 0.0;
        env.pos_lo[e3 + 2] = 0.0;
    }
    env.vel[e3 + 0] = st.vx;
    env.vel[e3 + 1] = st.vy;
    env.vel[e3 + 2] = st.vz;
    if (st.vel_lo_dirty) {
        env.vel_lo[e3 + 0] = 0.0;
        env.vel_lo[e3 + 1] = 0.0;
        env.vel_lo[e3 + 2] = 0.0;
    }

    env.ang[e3 + 0] = st.ax;
    env.ang[e3 + 1] = st.ay;
    env.ang[e3 + 2] = st.az;
    env.right[e3 + 0] = st.rx;
    env.right[e3 + 1] = st.ry;
    env.right[e3 + 2] = st.rz;
    env.forward[e3 + 0] = st.fx;
    env.forward[e3 + 1] = st.fy;
    env.forward[e3 + 2] = st.fz;
    env.up[e3 + 0] = st.ux;
    env.up[e3 + 1] = st.uy;
    env.up[e3 + 2] = st.uz;

    env.comp[e4 + 0] = st.comp0;
    env.comp[e4 + 1] = st.comp1;
    env.comp[e4 + 2] = st.comp2;
    env.comp[e4 + 3] = st.comp3;

    if (st.staged_dirty) {
        env.staged_f[e3 + 0] = st.staged_fx;
        env.staged_f[e3 + 1] = st.staged_fy;
        env.staged_f[e3 + 2] = st.staged_fz;
        env.staged_t[e3 + 0] = st.staged_tx;
        env.staged_t[e3 + 1] = st.staged_ty;
        env.staged_t[e3 + 2] = st.staged_tz;
    }
    if ((!FAST_SPEED_MODE) || st.rescued_any) {
        env.special_n[e3 + 0] = st.snx;
        env.special_n[e3 + 1] = st.sny;
        env.special_n[e3 + 2] = st.snz;
    }
    if ((!FAST_SPEED_MODE) || st.rescued_any || (!st.grav_was_std)) {
        env.gravity[e3 + 0] = st.grav_x;
        env.gravity[e3 + 1] = st.grav_y;
        env.gravity[e3 + 2] = st.grav_z;
    }

    env.grounded[e] = st.grounded_b ? 1.0f : 0.0f;
    env.surface[e] = st.surface_code;
    env.now_i[e] = st.now_i;
    env.moto_i[e] = st.moto_i;
    env.fwd_in[e] = st.fwd_in_f;
    env.rev_in[e] = st.rev_in_f;
    env.raw_steer[e] = st.raw_steer_f;
    env.inverted[e] = 0.0f;
    env.saved_accel[e] = st.saved_accel_f;
    env.saved_drag[e] = st.saved_drag_f;

    // Diff-write f_pack: only flush flag bits that changed or were non-canonical (0-ULP exact!)
    const uint64_t f_diff = st.f_bits ^ st.f_bits_init;
    if (f_diff != 0ULL) {
        #pragma unroll
        for (int fi = 0; fi < 34; ++fi) {
            if ((MANAGED_F_MASK >> fi) & 1ULL) {
                if ((f_diff >> fi) & 1ULL) {
                    env.f_pack[fi * se + e] = get_fbit(st.f_bits, fi) ? 1.0f : 0.0f;
                }
            }
        }
    }

    env.n_pack[0 * se + e] = st.n0_trig_timer;
    env.n_pack[1 * se + e] = st.n1_gauge_elapsed;
    env.n_pack[2 * se + e] = st.n2_pending;
    env.n_pack[3 * se + e] = st.n3_committed;
    if ((!FAST_SPEED_MODE) || st.rescued_any) {
        env.n_pack[6 * se + e] = st.n6_tg_chg;
    }
    env.n_pack[7 * se + e] = st.n7_inst_gauge;
    env.n_pack[9 * se + e] = st.n9_inst_a;
    env.n_pack[10 * se + e] = st.n10_inst_cd_a;
    env.n_pack[11 * se + e] = st.n11_rr_init;
    env.n_pack[12 * se + e] = st.n12_rr_rem;
    env.n_pack[13 * se + e] = st.n13_refill_a;
    env.n_pack[15 * se + e] = st.n15_wall_a;
    env.n_pack[16 * se + e] = st.n16_crash_a;
    env.n_pack[17 * se + e] = st.n17_crash_n;
    env.n_pack[19 * se + e] = st.n19_now_f;
    env.n_pack[21 * se + e] = st.n21_last_pending;
    env.n_pack[22 * se + e] = st.n22_rev_acc;
    env.n_pack[23 * se + e] = st.n23_steer_env;
    env.n_pack[24 * se + e] = st.n24_steer_angle;
    env.n_pack[25 * se + e] = st.n25_tire_trans;
    env.n_pack[26 * se + e] = st.n26_moto_ts_f;
    if ((cfg.substep_consts[C_MOTORCYCLE] != 0.0f) || st.rescued_any) {
        env.n_pack[27 * se + e] = st.n27_moto_torque;
    }
    env.n_pack[28 * se + e] = st.n28_trig_raw;
    env.n_pack[29 * se + e] = st.n29_road_trans;
    env.n_pack[30 * se + e] = st.n30_drift_decay;
    env.n_pack[31 * se + e] = st.n31_tire_env;
    env.n_pack[32 * se + e] = st.n32_tire_env_rate;
    env.n_pack[33 * se + e] = st.n33_b44;
    env.n_pack[34 * se + e] = st.n34_b50;
    env.n_pack[35 * se + e] = st.n35_ps;
    env.n_pack[36 * se + e] = st.n36_state_rem;
    env.n_pack[37 * se + e] = st.n37_dual_mode;
    env.n_pack[38 * se + e] = st.n38_dual_state;
    env.n_pack[40 * se + e] = st.n40_live_accel;
    env.n_pack[41 * se + e] = st.n41_live_drag;
    env.n_pack[44 * se + e] = st.n44_g_div;
    env.n_pack[50 * se + e] = st.n50_anim_slot;
    env.n_pack[52 * se + e] = st.n52_speed_fwd;
    env.n_pack[53 * se + e] = st.n53_speed_right;
    env.n_pack[54 * se + e] = st.n54_speed_up;
    env.n_pack[55 * se + e] = st.n55_speed_body;
    env.n_pack[57 * se + e] = st.n57_cached_kmh;
    env.n_pack[58 * se + e] = st.n58_shock;
    env.n_pack[59 * se + e] = st.n59_strength;
    env.n_pack[60 * se + e] = st.n60_audio;
    env.n_pack[61 * se + e] = st.n61_steer_gain;
    env.n_pack[62 * se + e] = st.n62_cooldown_rc;
    env.n_pack[63 * se + e] = st.n63_motion_mode;
    env.n_pack[65 * se + e] = st.n65_rail_delay;
    env.n_pack[76 * se + e] = st.n76_low_time;
    env.n_pack[77 * se + e] = st.n77_high_time;
    env.n_pack[78 * se + e] = 0.0f;
    env.n_pack[79 * se + e] = st.n79_b6c;
    env.n_pack[84 * se + e] = st.n84_dual_rem;

    const int64_t hk_off = static_cast<int64_t>(e) * 7;
    const int64_t wk_off = static_cast<int64_t>(e) * 7;
    #pragma unroll
    for (int k = 0; k < 7; ++k) {
        env.held_keys[hk_off + k] = ((st.hk_bits >> k) & 1u) ? 1 : 0;
        env.want_keys[wk_off + k] = static_cast<int32_t>(st.wk_cur[k]);
    }

    const int64_t dc_off = static_cast<int64_t>(e) * 5;
    env.decoded[dc_off + 0] = dec_steer(st.dec_bits);
    env.decoded[dc_off + 1] = dec_accel(st.dec_bits);
    env.decoded[dc_off + 2] = dec_drift(st.dec_bits);
    env.decoded[dc_off + 3] = dec_boost(st.dec_bits);
    env.decoded[dc_off + 4] = dec_exceed(st.dec_bits);

    const int64_t ac_off = static_cast<int64_t>(e) * 10;
    #pragma unroll
    for (int k = 0; k < 5; ++k) {
        env.acc_i32[ac_off + k] = ((st.acc_bits >> k) & 1u) ? 1 : 0;
    }
    env.acc_i32[ac_off + 5] = st.fwd_src;
    env.acc_i32[ac_off + 6] = st.rev_src;
    env.acc_i32[ac_off + 7] = st.raw_st;
    env.acc_i32[ac_off + 8] = st.marker;
    env.acc_i32[ac_off + 9] = st.press_cnt;

    env.drift_time[e] = st.drift_time;
    env.drift_dir[e] = st.drift_dir;
    env.nitro[e] = st.nitro;

    env.now_ms[e] = st.now_ms;
    env.charger_exp[e] = st.charger_exp;
    env.race_ms[e] = st.race_ms;

    env.last_pos[e3 + 0] = st.last_px;
    env.last_pos[e3 + 1] = st.last_py;
    env.last_pos[e3 + 2] = st.last_pz;
    env.route_sec[e] = st.route_sec;
    env.route_lap[e] = st.route_lap;
    env.route_local[e] = st.route_local;
    env.route_comp[e] = st.route_comp;
    env.route_dist[e] = st.route_dist;
    env.rl_sec[e] = st.rl_sec;
    env.rl_base[e] = st.rl_base;

    env.sec_before[e] = st.sec_before;
    env.act_active[e] = st.act_active;
    env.ended[e] = st.ended;
    env.dec_wall[e] = st.dec_wall;
    env.dec_rescued[e] = st.dec_rescued;
    env.dec_nitro_grants[e] = st.dec_nitro_grants;
}

// ============================================================================
// Stage A: Decode want_keys -> 5-head decoded + reset per-tick latches
// ============================================================================
__device__ __forceinline__ void decode_want_keys_inline(KartRegState& st) {
    const int32_t up = static_cast<int32_t>(st.wk_cur[0]);
    const int32_t dn = static_cast<int32_t>(st.wk_cur[1]);
    const bool lt = (st.wk_cur[2] != 0u);
    const bool rt = (st.wk_cur[3] != 0u);
    const bool dr = (st.wk_cur[4] != 0u);
    const int32_t bs = static_cast<int32_t>(st.wk_cur[5]);
    const int32_t ex = static_cast<int32_t>(st.wk_cur[6]);

    st.dec_bits = pack_dec_bits(
        (lt && rt) ? 3 : (lt ? 1 : (rt ? 2 : 0)),
        (dn != 0) ? 2 : ((up != 0) ? 1 : 0),
        dr ? 1 : 0,
        ((bs == 1) || (bs == 2)) ? 1 : 0,
        ((ex == 1) || (ex == 2)) ? 1 : 0
    );

    st.sec_before = st.rl_sec;
    st.act_active = 1;
    st.ended = 0;
    st.dec_wall = 0;
    st.dec_rescued = 0;
    st.dec_nitro_grants = 0;
}

}  // namespace kart_cuda
