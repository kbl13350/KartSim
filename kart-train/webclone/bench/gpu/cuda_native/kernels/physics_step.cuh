#pragma once

// Single-responsibility module: Stage C 2ms 13-stage register-resident physics substep
// (wheel/special probes, suspension, drive/steering/tires, consumers, drag, SAT OBB, orientation).

#include "kernels/collision.cuh"

namespace kart_cuda {

// ============================================================================
// [OBSTACLE_HOOK:FRAME_LIFECYCLE] Per-Frame Obstacle Surface & Animator Hooks
// Integration points for `obstacles-port` (`kernels/obstacles.cuh`):
//   - `obstacle_before_frame_hook`: `ObstacleManager::beforeStep()` — commits
//     current tick's active obstacle triangle snapshot before 4x2ms substeps.
//   - `obstacle_after_frame_hook`: `ObstacleManager::afterStep(st.now_ms)` —
//     advances PRS obstacle node transforms & motion vectors at `st.now_ms`.
//   - `obstacle_rail_motion_hook`: Rail spline capture & grind motion state
//     override (`st.n63_motion_mode` / `rail_id` / `st.n65_rail_delay`).
//   - Static-mesh defaults compile to 0-instruction, 0-register no-ops (strict 0-ULP!).
// ============================================================================
template <bool HAS_OBSTACLES>
__device__ __forceinline__ void obstacle_before_frame_hook(
    int32_t e,
    const SceneView& scene,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st
) {
    if constexpr (HAS_OBSTACLES) {
        if (scene.has_obstacles != 0u && env.has_obstacles != 0u) {
            auto* obs_env = const_cast<kart_gpu::obstacles::ObstaclesEnvView*>(&env.obstacles_env);
            kart_gpu::obstacles::obs_before_step(e, *obs_env);
            // `st.now_ms` is the synchronized effective race clock used by the client frame update.
            if (scene.obstacles_scene.num_moving_road_triangles > 0)
                kart_gpu::obstacles::obs_update_moving_roads(
                    e, scene.obstacles_scene, *obs_env, st.now_ms, false);
            if (st.rescued_any) {
                kart_gpu::obstacles::obs_hook_env_reset(
                    e, &scene.obstacles_scene, obs_env,
                    st.now_ms + static_cast<double>(cfg.tick_ms));
            }
        }
    } else {
        (void)e; (void)scene; (void)cfg; (void)env; (void)st;
    }
}

template <bool HAS_OBSTACLES>
__device__ __forceinline__ void obstacle_after_frame_hook(
    int32_t e,
    const SceneView& scene,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st
) {
    if constexpr (HAS_OBSTACLES) {
        if (scene.has_obstacles != 0u && env.has_obstacles != 0u) {
            kart_gpu::obstacles::obs_hook_tick_advance_f32(
                e, &scene.obstacles_scene,
                const_cast<kart_gpu::obstacles::ObstaclesEnvView*>(&env.obstacles_env),
                st.now_ms, st.px, st.py, st.pz);
        }
    } else {
        (void)e; (void)scene; (void)cfg; (void)env; (void)st;
    }
}

template <bool HAS_OBSTACLES>
__device__ __forceinline__ void obstacle_hazard_frame_hook(
    int32_t e, const SceneView& scene, const SimConfig& cfg, const EnvView& env, KartRegState& st,
    double elapsed_ms) {
    if constexpr (HAS_OBSTACLES) {
        if (scene.has_obstacles == 0u || env.has_obstacles == 0u || scene.obstacles_scene.num_hazards <= 0) return;
        auto* obs_env = const_cast<kart_gpu::obstacles::ObstaclesEnvView*>(&env.obstacles_env);
        kart_gpu::obstacles::HazardVehicleState kart{};
        kart.pos[0] = st.px; kart.pos[1] = st.py; kart.pos[2] = st.pz;
        kart.vel[0] = st.vx; kart.vel[1] = st.vy; kart.vel[2] = st.vz;
        kart.ang_vel[0] = st.ax; kart.ang_vel[1] = st.ay; kart.ang_vel[2] = st.az;
        kart.forward[0] = st.fx; kart.forward[1] = st.fy; kart.forward[2] = st.fz;
        kart.up[0] = st.ux; kart.up[1] = st.uy; kart.up[2] = st.uz;
        kart.local_forward_speed = st.n52_speed_fwd; kart.local_right_speed = st.n53_speed_right;
        kart.local_up_speed = st.n54_speed_up; kart.body_speed = st.n55_speed_body;
        kart.physics_state = st.n35_ps;
        kart.drift_lifecycle_b44 = st.n33_b44; kart.drift_lifecycle_b50 = st.n34_b50;
        kart.staged_ext_force[0] = st.staged_fx; kart.staged_ext_force[1] = st.staged_fy; kart.staged_ext_force[2] = st.staged_fz;
        const int32_t steer_mask = (st.wk_cur[2] ? 1 : 0) | (st.wk_cur[3] ? 2 : 0);
        kart_gpu::obstacles::obs_update_track_hazards(e, scene.obstacles_scene, *obs_env, kart,
            st.now_ms, elapsed_ms, cfg.item_mode != 0, steer_mask);
        st.px = static_cast<float>(kart.pos[0]); st.py = static_cast<float>(kart.pos[1]); st.pz = static_cast<float>(kart.pos[2]);
        st.vx = static_cast<float>(kart.vel[0]); st.vy = static_cast<float>(kart.vel[1]); st.vz = static_cast<float>(kart.vel[2]);
        st.ax = static_cast<float>(kart.ang_vel[0]); st.ay = static_cast<float>(kart.ang_vel[1]); st.az = static_cast<float>(kart.ang_vel[2]);
        st.n52_speed_fwd = static_cast<float>(kart.local_forward_speed); st.n53_speed_right = static_cast<float>(kart.local_right_speed);
        st.n54_speed_up = static_cast<float>(kart.local_up_speed); st.n55_speed_body = static_cast<float>(kart.body_speed);
        st.n35_ps = static_cast<float>(kart.physics_state);
        st.n33_b44 = static_cast<float>(kart.drift_lifecycle_b44); st.n34_b50 = static_cast<float>(kart.drift_lifecycle_b50);
        const bool hazard_hold = kart_gpu::obstacles::obs_hazard_holds_vehicle(e, scene.obstacles_scene, *obs_env);
        const bool hazard_knockback = kart_gpu::obstacles::obs_hazard_knockback_active(e, scene.obstacles_scene, *obs_env);
        if (hazard_hold || hazard_knockback) {
            st.n36_state_rem = 0.0f;
            st.staged_fx = st.staged_fy = st.staged_fz = 0.0f;
            st.staged_tx = st.staged_ty = st.staged_tz = 0.0f;
            st.fwd_src = st.rev_src = st.raw_st = 0;
            st.fwd_in_f = st.rev_in_f = st.raw_steer_f = 0.0f;
            const uint32_t steer_held = static_cast<uint32_t>(steer_mask & 3);
            st.hk_bits = (steer_held << 2);
            st.acc_bits = steer_held;
            st.wk_cur[0] = st.wk_cur[1] = st.wk_cur[4] = st.wk_cur[5] = st.wk_cur[6] = 0;
            st.wk_cur[2] = (steer_held & 1) ? 1 : 0;
            st.wk_cur[3] = (steer_held & 2) ? 1 : 0;
            st.dec_bits = pack_dec_bits(0, 0, 0, 0, 0);
            st.f_bits &= ~((1ull << 0) | (1ull << 1) | (1ull << 2) | (1ull << 3) | (1ull << 9));
            st.drift_time = 0.0f; st.drift_dir = 0;
            st.press_cnt = 0;
            if (obs_env->decoded) obs_env->decoded[static_cast<int64_t>(e) * 5] = 0;
        }
    } else { (void)e; (void)scene; (void)cfg; (void)env; (void)st; (void)elapsed_ms; }
}

template <bool HAS_OBSTACLES>
__device__ __forceinline__ void obstacle_rail_motion_hook(
    int32_t e,
    const SceneView& scene,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st,
    bool rail_contact,
    int32_t rail_id,
    int32_t rail_pad_idx,
    int32_t road_pad_idx,
    float& vx_f, float& vy_f, float& vz_f,
    double& vx64, double& vy64, double& vz64,
    bool& has_vel_lo,
    float& frx, float& fry, float& frz,
    float& tqx, float& tqy, float& tqz,
    bool& rail_full,
    bool basis_only,
    float prev_px, float prev_py, float prev_pz
) {
    if constexpr (HAS_OBSTACLES) {
        if (!basis_only) rail_full = false;
        if (scene.obstacles_scene.num_rail_sections <= 0 || env.has_obstacles == 0u || !env.obstacles_env.rail_states) return;

        auto* obs_env = const_cast<kart_gpu::obstacles::ObstaclesEnvView*>(&env.obstacles_env);
        auto& rail = obs_env->rail_states[e];
        if (!basis_only) {
            // The client selects its full-3D slice from the mode at entry; a capture
            // that completes below switches paths only on the next substep.
            rail_full = rail.motion_mode == kart_gpu::obstacles::KART_RAIL_MODE_LOCKED_ENTRY ||
                rail.motion_mode == kart_gpu::obstacles::KART_RAIL_MODE_LOCKED_CRUISE;
        }
        if (st.route_sec >= 0 && st.route_sec < scene.obstacles_scene.num_rail_sections) {
            rail.route_section = st.route_sec;
            rail.route_distance = static_cast<double>(st.route_local);
        }
        if (basis_only) {
            kart_gpu::obstacles::ObstacleKartStateABI basis_kart{};
            basis_kart.right[0] = st.rx; basis_kart.right[1] = st.ry; basis_kart.right[2] = st.rz;
            basis_kart.forward[0] = st.fx; basis_kart.forward[1] = st.fy; basis_kart.forward[2] = st.fz;
            basis_kart.up[0] = st.ux; basis_kart.up[1] = st.uy; basis_kart.up[2] = st.uz;
            basis_kart.ang_vel[0] = st.ax; basis_kart.ang_vel[1] = st.ay; basis_kart.ang_vel[2] = st.az;
            basis_kart.pos[0] = st.px; basis_kart.pos[1] = st.py; basis_kart.pos[2] = st.pz;
            basis_kart.wheels_grounded = st.grounded_b ? 1 : 0;
            basis_kart.wheels_road_pad_idx = road_pad_idx;
            basis_kart.wheels_rail_contact_pad_idx = rail_pad_idx;
            kart_gpu::obstacles::obs_update_route_sections(
                scene.obstacles_scene, rail, basis_kart,
                kart_gpu::obstacles::obs_vec(prev_px, prev_py, prev_pz),
                kart_gpu::obstacles::obs_vec(st.px, st.py, st.pz));
            kart_gpu::obstacles::obs_return_vehicle_to_road(
                scene.obstacles_scene, rail, basis_kart, false, false,
                static_cast<double>(cfg.substep_dt));
            if (basis_kart.rail_reset_request != 0) set_fbit(st.f_bits, 27, true);
            if (rail_full) {
                kart_gpu::obstacles::obs_integrate_vehicle_rail_basis(
                    rail, basis_kart, static_cast<double>(cfg.substep_dt));
            }
            st.n63_motion_mode = static_cast<float>(rail.motion_mode);
            st.n65_rail_delay = static_cast<float>(rail.rail_return_delay);
            st.route_sec = rail.route_section;
            st.route_local = static_cast<float>(rail.route_distance);
            st.staged_fx = static_cast<float>(basis_kart.staged_ext_force[0]);
            st.staged_fy = static_cast<float>(basis_kart.staged_ext_force[1]);
            st.staged_fz = static_cast<float>(basis_kart.staged_ext_force[2]);
            st.rx = static_cast<float>(basis_kart.right[0]); st.ry = static_cast<float>(basis_kart.right[1]); st.rz = static_cast<float>(basis_kart.right[2]);
            st.fx = static_cast<float>(basis_kart.forward[0]); st.fy = static_cast<float>(basis_kart.forward[1]); st.fz = static_cast<float>(basis_kart.forward[2]);
            st.ux = static_cast<float>(basis_kart.up[0]); st.uy = static_cast<float>(basis_kart.up[1]); st.uz = static_cast<float>(basis_kart.up[2]);
            return;
        }
        const float* c = cfg.substep_consts;
        kart_gpu::obstacles::ObstacleKartStateABI kart{};
        kart.pos[0] = st.px; kart.pos[1] = st.py; kart.pos[2] = st.pz;
        kart.vel[0] = vx_f; kart.vel[1] = vy_f; kart.vel[2] = vz_f;
        kart.ang_vel[0] = st.ax; kart.ang_vel[1] = st.ay; kart.ang_vel[2] = st.az;
        kart.right[0] = st.rx; kart.right[1] = st.ry; kart.right[2] = st.rz;
        kart.forward[0] = st.fx; kart.forward[1] = st.fy; kart.forward[2] = st.fz;
        kart.up[0] = st.ux; kart.up[1] = st.uy; kart.up[2] = st.uz;
        kart.raw_half_width = cfg.raw_half_w;
        kart.raw_half_length = cfg.raw_half_l;
        kart.raw_height = cfg.raw_h;
        kart.shape_scale_x = cfg.scale_x;
        kart.shape_scale_y = cfg.scale_y;
        kart.mass = c[C_MASS];
        kart.drift_trig_time = c[C_DRIFT_TRIG_TIME];
        kart.drift_boost_tick = c[C_CHARGE_BOOST_SPEED];
        kart.max_steer_deg = c[C_MAX_STEER_DEG];
        kart.boost_accel_factor = c[C_BOOST_ACCEL];
        kart.trans_accel_factor = c[C_TRANS_ACCEL];
        kart.grip_brake = c[C_GRIP_BRAKE];
        kart.drift_max_gauge = c[C_DRIFT_MAX_GAUGE];
        kart.use_transform_booster = c[C_USE_TRANSFORM];
        kart.current_update_ms = st.now_ms;
        kart.body_speed = st.n55_speed_body;
        kart.local_forward_speed = st.n52_speed_fwd;
        kart.local_right_speed = st.n53_speed_right;
        kart.local_up_speed = st.n54_speed_up;
        kart.live_forward_accel = st.n40_live_accel;
        kart.physics_state = st.n35_ps;
        kart.animation_slot = st.n50_anim_slot;
        kart.steering_envelope = st.n23_steer_env;
        kart.drift_lifecycle_b50 = st.n34_b50;
        kart.drift_lifecycle_b44 = st.n33_b44;
        kart.drift_gauge_elapsed = st.n1_gauge_elapsed;
        kart.pending_gauge = st.n2_pending;
        kart.committed_gauge = st.n3_committed;
        kart.last_committed_pending = st.n21_last_pending;
        kart.gravity_divisor = st.n44_g_div;
        kart.gravity[0] = st.grav_x; kart.gravity[1] = st.grav_y; kart.gravity[2] = st.grav_z;
        kart.staged_ext_force[0] = frx; kart.staged_ext_force[1] = fry; kart.staged_ext_force[2] = frz;
        kart.wheels_grounded = st.grounded_b ? 1 : 0;
        kart.active_drift = get_fbit(st.f_bits, 0) ? 1 : 0;
        kart.one_substep_drift = get_fbit(st.f_bits, 2) ? 1 : 0;
        kart.trigger_phase = get_fbit(st.f_bits, 1) ? 1 : 0;
        kart.delayed_drift_request = get_fbit(st.f_bits, 3) ? 1 : 0;
        kart.drift_tail_latch = get_fbit(st.f_bits, 9) ? 1 : 0;
        kart.drift_gauge_window = get_fbit(st.f_bits, 4) ? 1 : 0;
        kart.race_motion_locked = get_fbit(st.f_bits, 29) ? 1 : 0;
        const auto* warp_state = (scene.obstacles_scene.has_warpnext != 0 && obs_env->warp_states)
            ? &obs_env->warp_states[e] : nullptr;
        kart.press_protected_1c0 = (get_fbit(st.f_bits, 13) ||
            (warp_state && warp_state->warp_press_protected != 0)) ? 1 : 0;
        kart.wheels_road_pad_idx = road_pad_idx;
        kart.wheels_rail_contact_pad_idx = rail_pad_idx;
        if (rail.route_section < 0 || rail.route_section >= scene.obstacles_scene.num_rail_sections) {
            int32_t initial_route = scene.obstacles_scene.first_section;
            if (initial_route < 0 || initial_route >= scene.obstacles_scene.num_rail_sections) initial_route = 0;
            rail.route_section = (st.route_sec >= 0 && st.route_sec < scene.obstacles_scene.num_rail_sections)
                ? st.route_sec : initial_route;
        }
        const auto route_pos = kart_gpu::obstacles::obs_vec(kart.pos[0], kart.pos[1], kart.pos[2]);
        kart_gpu::obstacles::obs_update_route_sections(
            scene.obstacles_scene, rail, kart, route_pos, route_pos);

        if (rail_contact && rail.motion_mode == kart_gpu::obstacles::KART_RAIL_MODE_ROAD) {
            kart.body_speed = st.n55_speed_body;
            kart_gpu::obstacles::obs_enter_vehicle_rail_mode(rail, kart);
        }
        if (rail.motion_mode == kart_gpu::obstacles::KART_RAIL_MODE_CAPTURE_WAIT) {
            kart.drift_trig_time = c[C_DRIFT_TRIG_TIME];
            kart_gpu::obstacles::obs_capture_vehicle_rail(e, scene.obstacles_scene, *obs_env, kart, cfg.substep_dt);
        }
        if (rail_full) {
            kart.team_booster_enabled = (cfg.team_booster != 0) ? 1 : 0;
            const double staged_fx_before = kart.staged_ext_force[0];
            const double staged_fy_before = kart.staged_ext_force[1];
            const double staged_fz_before = kart.staged_ext_force[2];
            kart_gpu::obstacles::ObsVec3 force = kart_gpu::obstacles::obs_vec(frx, fry, frz);
            kart_gpu::obstacles::ObsVec3 torque = kart_gpu::obstacles::obs_vec(tqx, tqy, tqz);
            kart_gpu::obstacles::obs_apply_vehicle_rail_dynamics(
                scene.obstacles_scene, rail, kart, static_cast<double>(cfg.substep_dt),
                static_cast<double>(st.fwd_in_f), static_cast<double>(st.rev_in_f),
                static_cast<double>(st.raw_steer_f), force, torque);
            kart_gpu::obstacles::obs_return_vehicle_to_road(
                scene.obstacles_scene, rail, kart, false, false,
                static_cast<double>(cfg.substep_dt));
            frx = static_cast<float>(force.x); fry = static_cast<float>(force.y); frz = static_cast<float>(force.z);
            if (kart.staged_ext_force[0] != staged_fx_before ||
                kart.staged_ext_force[1] != staged_fy_before ||
                kart.staged_ext_force[2] != staged_fz_before) {
                frx = static_cast<float>(kart.staged_ext_force[0]);
                fry = static_cast<float>(kart.staged_ext_force[1]);
                frz = static_cast<float>(kart.staged_ext_force[2]);
            }
            tqx = static_cast<float>(torque.x); tqy = static_cast<float>(torque.y); tqz = static_cast<float>(torque.z);
            vx_f = static_cast<float>(kart.vel[0]); vy_f = static_cast<float>(kart.vel[1]); vz_f = static_cast<float>(kart.vel[2]);
            vx64 = static_cast<double>(vx_f); vy64 = static_cast<double>(vy_f); vz64 = static_cast<double>(vz_f);
            has_vel_lo = false;
            st.n2_pending = static_cast<float>(kart.pending_gauge);
            st.n3_committed = static_cast<float>(kart.committed_gauge);
            st.n6_tg_chg = static_cast<float>(kart.team_gauge_charge);
            st.n1_gauge_elapsed = static_cast<float>(kart.drift_gauge_elapsed);
            st.n21_last_pending = static_cast<float>(kart.last_committed_pending);
            st.n34_b50 = static_cast<float>(kart.drift_lifecycle_b50);
            set_fbit(st.f_bits, 0, kart.active_drift != 0);
            set_fbit(st.f_bits, 1, kart.trigger_phase != 0);
            set_fbit(st.f_bits, 2, kart.one_substep_drift != 0);
            set_fbit(st.f_bits, 3, kart.delayed_drift_request != 0);
            set_fbit(st.f_bits, 4, kart.drift_gauge_window != 0);
            set_fbit(st.f_bits, 9, kart.drift_tail_latch != 0);
        }
        if (kart.rail_reset_request != 0) set_fbit(st.f_bits, 27, true);
        st.n63_motion_mode = static_cast<float>(rail.motion_mode);
        st.n65_rail_delay = static_cast<float>(rail.rail_return_delay);
    } else {
        (void)e; (void)scene; (void)cfg; (void)env; (void)st; (void)rail_contact; (void)rail_id; (void)rail_pad_idx; (void)road_pad_idx;
        (void)vx_f; (void)vy_f; (void)vz_f; (void)vx64; (void)vy64; (void)vz64; (void)has_vel_lo;
        (void)frx; (void)fry; (void)frz; (void)tqx; (void)tqy; (void)tqz; (void)rail_full;
        (void)basis_only; (void)prev_px; (void)prev_py; (void)prev_pz;
    }
}

// ============================================================================
// Stage C: Full 2ms Physics Substep (inline rays + OBB + 13 stages in registers)
// ============================================================================
template <bool FAST_SPEED_MODE, bool HAS_OBSTACLES = false>
__device__ __forceinline__ void substep_inline(
    int32_t e,
    const SceneView& scene,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st,
    bool write_diag
) {
    const bool has_special = FAST_SPEED_MODE ? false : (scene.has_special != 0);
    const bool has_consumers = FAST_SPEED_MODE ? false : (scene.has_consumers != 0);
    const bool grip_mode = FAST_SPEED_MODE ? false : (cfg.grip_mode != 0);
    const bool team_booster = FAST_SPEED_MODE ? false : (cfg.team_booster != 0);

    const int64_t e3 = static_cast<int64_t>(e) * 3;
    const int64_t e4 = static_cast<int64_t>(e) * 4;
    const int64_t e12 = static_cast<int64_t>(e) * 12;
    const int64_t se = static_cast<int64_t>(cfg.stride_env);
    // B4: Read substep_consts directly from constant bank c[0x0] via by-value SimConfig (multi-kart & Graph safe)
    const float* c = cfg.substep_consts;
    const float dt = cfg.substep_dt;
    const float neg_zero = fmul(0.0f, -1.0f);

    // ------------------------------------------------------------------------
    // 1. live_timer_kernel
    // ------------------------------------------------------------------------
    const float ms = static_cast<float>(__float2int_rd(fadd(fmul(dt, 1000.0f), 0.5f)));
    float state_rem = st.n36_state_rem;
    float ps = st.n35_ps;
    if (state_rem <= 0.0f) {
        if ((ps != 0.0f) && (ps != 2.0f)) ps = 0.0f;
    } else {
        state_rem = fmaxf(0.0f, fsub(state_rem, ms));
        if (state_rem == 0.0f) ps = 0.0f;
    }

    float b50 = st.n34_b50;
    if (b50 > 0.0f) b50 = fmaxf(0.0f, fsub(b50, dt));
    float b44 = st.n33_b44;
    if ((b44 > 0.0f) || (ps == 2.0f)) {
        b44 = fsub(b44, dt);
        if (b44 <= 0.0f) {
            b44 = 0.0f;
            if (ps == 2.0f) ps = 0.0f;
        }
    }

    // ------------------------------------------------------------------------
    // 2. Special MR/HW Probe + Samples + Basis + live_pre_kernel
    // ------------------------------------------------------------------------
    const bool has_pos_lo = st.has_pos_lo;
    const float px_f = st.px, py_f = st.py, pz_f = st.pz;
    const float prev_px = px_f, prev_py = py_f, prev_pz = pz_f;
    const double px64 = has_pos_lo ? (static_cast<double>(px_f) + env.pos_lo[e3 + 0]) : 0.0;
    const double py64 = has_pos_lo ? (static_cast<double>(py_f) + env.pos_lo[e3 + 1]) : 0.0;
    const double pz64 = has_pos_lo ? (static_cast<double>(pz_f) + env.pos_lo[e3 + 2]) : 0.0;
    float rx = st.rx, ry = st.ry, rz = st.rz;
    float fwx = st.fx, fwy = st.fy, fwz = st.fz;
    float bx = st.ux, by = st.uy, bz = st.uz;
    bool has_vel_lo = st.has_vel_lo;
    float vx_f = st.vx, vy_f = st.vy, vz_f = st.vz;
    double vx64 = has_vel_lo ? (static_cast<double>(vx_f) + env.vel_lo[e3 + 0]) : 0.0;
    double vy64 = has_vel_lo ? (static_cast<double>(vy_f) + env.vel_lo[e3 + 1]) : 0.0;
    double vz64 = has_vel_lo ? (static_cast<double>(vz_f) + env.vel_lo[e3 + 2]) : 0.0;

    float frx = st.staged_fx, fry = st.staged_fy, frz = st.staged_fz;
    float tqx = st.staged_tx, tqy = st.staged_ty, tqz = st.staged_tz;
    st.staged_fx = 0.0f;
    st.staged_fy = 0.0f;
    st.staged_fz = 0.0f;
    st.staged_tx = 0.0f;
    st.staged_ty = 0.0f;
    st.staged_tz = 0.0f;

    bool rail_full = false;

    const float cached_kmh = st.n57_cached_kmh;
    bool mr = false;
    bool hw = false;
    bool special_c = false;
    float snx = 0.0f, sny = 0.0f, snz = 0.0f;
    float gravity_x = 0.0f, gravity_y = -58.80000305175781f, gravity_z = neg_zero;

    if (!FAST_SPEED_MODE && has_special) {
        float half_up_x = fmul(bx, BODY_HALF_HEIGHT_F32);
        float half_up_y = fmul(by, BODY_HALF_HEIGHT_F32);
        float half_up_z = fmul(bz, BODY_HALF_HEIGHT_F32);
        float tmp_x = fmul(fmul(fwx, cfg.raw_half_l), RAY_WIDTH_F32);
        float tmp_y = fmul(fmul(fwy, cfg.raw_half_l), RAY_WIDTH_F32);
        float tmp_z = fmul(fmul(fwz, cfg.raw_half_l), RAY_WIDTH_F32);
        float pr_ox = fadd(add_lo_f32(has_pos_lo, px64, px_f, tmp_x), half_up_x);
        float pr_oy = fadd(add_lo_f32(has_pos_lo, py64, py_f, tmp_y), half_up_y);
        float pr_oz = fadd(add_lo_f32(has_pos_lo, pz64, pz_f, tmp_z), half_up_z);
        float pr_mx = fmul(half_up_x, -2.0f);
        float pr_my = fmul(half_up_y, -2.0f);
        float pr_mz = fmul(half_up_z, -2.0f);

        float p_frac = INFINITY;
        int32_t p_idx = -1;
        query_ray_grid_t<HAS_OBSTACLES, true>(e, scene, env, pr_ox, pr_oy, pr_oz, pr_mx, pr_my, pr_mz, p_frac, p_idx);
        bool p_moving_road = false;
        int32_t p_moving_road_idx = -1;
        if constexpr (HAS_OBSTACLES) {
            if (scene.obstacles_scene.num_moving_road_triangles > 0) {
                p_moving_road = kart_gpu::obstacles::obs_is_moving_road_ray_idx(p_idx);
                if (p_moving_road)
                    p_moving_road_idx = kart_gpu::obstacles::obs_decode_moving_road_ray_idx(p_idx);
            }
        }
        if ((p_frac < INFINITY) && (p_idx >= 0 || p_moving_road)) {
            int32_t s_code = p_moving_road
                ? scene.obstacles_scene.moving_road_triangles[p_moving_road_idx].surface_code
                : __ldg(&scene.t_surface[p_idx]);
            mr = (s_code == SURFACE_MR);
            hw = (!mr) && (s_code == SURFACE_HW);
        }
        special_c = mr || hw;

        gravity_x = mr ? st.grav_x : 0.0f;
        gravity_y = mr ? st.grav_y : -58.80000305175781f;
        gravity_z = mr ? st.grav_z : neg_zero;
        snx = special_c ? 0.0f : st.snx;
        sny = special_c ? 0.0f : st.sny;
        snz = special_c ? neg_zero : st.snz;

        if (special_c) {
            int32_t count = (cached_kmh <= 50.0f) ? 25 : ((cached_kmh <= 100.0f) ? 18 : ((cached_kmh <= 180.0f) ? 14 : 10));
            float step = fdiv(2.0f, fsub(static_cast<float>(count), 1.0f));
            float half_w_x = fmul(fmul(rx, cfg.raw_half_w), RAY_WIDTH_F32);
            float half_w_y = fmul(fmul(ry, cfg.raw_half_w), RAY_WIDTH_F32);
            float half_w_z = fmul(fmul(rz, cfg.raw_half_w), RAY_WIDTH_F32);
            float half_l_x = fmul(fmul(fwx, cfg.raw_half_l), RAY_WIDTH_F32);
            float half_l_y = fmul(fmul(fwy, cfg.raw_half_l), RAY_WIDTH_F32);
            float half_l_z = fmul(fmul(fwz, cfg.raw_half_l), RAY_WIDTH_F32);
            float center_x = add_lo_f32(has_pos_lo, px64, px_f, half_up_x);
            float center_y = add_lo_f32(has_pos_lo, py64, py_f, half_up_y);
            float center_z = add_lo_f32(has_pos_lo, pz64, pz_f, half_up_z);
            float sp_mul = mr ? -2.0f : -10.0f;
            float sp_mx = fmul(half_up_x, sp_mul);
            float sp_my = fmul(half_up_y, sp_mul);
            float sp_mz = fmul(half_up_z, sp_mul);

            float sum_x = 0.0f, sum_y = 0.0f, sum_z = 0.0f;
            int32_t hits_sp = 0;
            for (int32_t s = 0; s < count; ++s) {
                float along = fmul(step, static_cast<float>(s));
                float fw_w = fadd(fmul(along, -1.0f), 1.0f);
                float sw_w = ((s % 2) == 0) ? fsub(along, 1.0f) : fw_w;
                float sox = fadd(fadd(center_x, fmul(half_l_x, fw_w)), fmul(half_w_x, sw_w));
                float soy = fadd(fadd(center_y, fmul(half_l_y, fw_w)), fmul(half_w_y, sw_w));
                float soz = fadd(fadd(center_z, fmul(half_l_z, fw_w)), fmul(half_w_z, sw_w));
                float sfr = INFINITY;
                int32_t six = -1;
                query_ray_grid_t<HAS_OBSTACLES, true>(e, scene, env, sox, soy, soz, sp_mx, sp_my, sp_mz, sfr, six);
                if ((sfr < INFINITY) && (six >= 0)) {
                    sum_x = fadd(sum_x, __ldg(&scene.t_normal[six * 3 + 0]));
                    sum_y = fadd(sum_y, __ldg(&scene.t_normal[six * 3 + 1]));
                    sum_z = fadd(sum_z, __ldg(&scene.t_normal[six * 3 + 2]));
                    hits_sp += 1;
                }
            }
            if (hits_sp != 0) {
                float denom = static_cast<float>(hits_sp);
                snx = fdiv(sum_x, denom);
                sny = fdiv(sum_y, denom);
                snz = fdiv(sum_z, denom);
                bx = snx;
                by = sny;
                bz = snz;
                cross3(rx, ry, rz, bx, by, bz, fwx, fwy, fwz);
                if (hw) {
                    float nrx, nry, nrz;
                    cross3(bx, by, bz, fwx, fwy, fwz, nrx, nry, nrz);
                    normalize3_xzy(nrx, nry, nrz, rx, ry, rz);
                }
                gravity_x = fmul(fmul(snx, -9.800000190734863f), 6.0f);
                gravity_y = fmul(fmul(sny, -9.800000190734863f), 6.0f);
                gravity_z = fmul(fmul(snz, -9.800000190734863f), 6.0f);
            }
        }
        st.snx = snx;
        st.sny = sny;
        st.snz = snz;
    }
    st.grav_x = gravity_x;
    st.grav_y = gravity_y;
    st.grav_z = gravity_z;

    const float speed_forward = fadd(fadd(mul_lo_f32(has_vel_lo, vx64, vx_f, fwx), mul_lo_f32(has_vel_lo, vz64, vz_f, fwz)), mul_lo_f32(has_vel_lo, vy64, vy_f, fwy));
    const float speed_right = fadd(fadd(mul_lo_f32(has_vel_lo, vx64, vx_f, rx), mul_lo_f32(has_vel_lo, vz64, vz_f, rz)), mul_lo_f32(has_vel_lo, vy64, vy_f, ry));
    const float speed_up = fadd(fadd(mul_lo_f32(has_vel_lo, vx64, vx_f, bx), mul_lo_f32(has_vel_lo, vz64, vz_f, bz)), mul_lo_f32(has_vel_lo, vy64, vy_f, by));
    const float speed_body = fsqrt(fadd(fadd(sq_lo_f32(has_vel_lo, vx64, vx_f), sq_lo_f32(has_vel_lo, vz64, vz_f)), sq_lo_f32(has_vel_lo, vy64, vy_f)));

    // Cast 4 wheel rays inline
    const bool unscaled = (cfg.scale_x == 1.0f) && (cfg.scale_y == 1.0f) && (cfg.raw_h == 1.0f);
    const float wp_scaled = unscaled ? cfg.wheel_pos : fmul(cfg.wheel_pos, cfg.scale_y);
    const float side_x = fmul(fmul(rx, cfg.raw_half_w), wp_scaled);
    const float side_y = fmul(fmul(ry, cfg.raw_half_w), wp_scaled);
    const float side_z = fmul(fmul(rz, cfg.raw_half_w), wp_scaled);
    const float ahead_x = fmul(fmul(fwx, cfg.raw_half_l), wp_scaled);
    const float ahead_y = fmul(fmul(fwy, cfg.raw_half_l), wp_scaled);
    const float ahead_z = fmul(fmul(fwz, cfg.raw_half_l), wp_scaled);
    const float lift_x = fmul(bx, WHEEL_HEIGHT_F32);
    const float lift_y = fmul(by, WHEEL_HEIGHT_F32);
    const float lift_z = fmul(bz, WHEEL_HEIGHT_F32);
    const float wheel_o_x = add_lo_f32(has_pos_lo, px64, px_f, lift_x);
    const float wheel_o_y = add_lo_f32(has_pos_lo, py64, py_f, lift_y);
    const float wheel_o_z = add_lo_f32(has_pos_lo, pz64, pz_f, lift_z);
    const float wheel_m_x = fmul(bx, -2.0f * WHEEL_HEIGHT_F32);
    const float wheel_m_y = fmul(by, -2.0f * WHEEL_HEIGHT_F32);
    const float wheel_m_z = fmul(bz, -2.0f * WHEEL_HEIGHT_F32);

    const bool was_working = get_fbit(st.f_bits, 20) || special_c;
    const bool mode1 = (__ldg(&env.visual_mode[static_cast<int64_t>(e) * cfg.visual_mode_stride]) == 1);
    const bool full = (__ldg(&env.mode0[static_cast<int64_t>(e) * cfg.mode0_stride]) != 0);
    const bool item = FAST_SPEED_MODE ? false : (__ldg(&env.item_mode_t[static_cast<int64_t>(e) * cfg.item_mode_stride]) != 0);

    float sum_nx = 0.0f, sum_ny = 0.0f, sum_nz = 0.0f;
    int32_t contacts = 0;
    uint32_t w_hit_mask = 0u;
    bool grounded = false;
    int32_t surface_out = 0;
    int32_t rc_out = 0;
    float road_factor_out = 1.0f;
    float aux_x = 0.0f, aux_y = 1.0f, aux_z = 0.0f;
    float moving_surface_vx = 0.0f, moving_surface_vy = 0.0f, moving_surface_vz = 0.0f;
    bool rail_out = false;
    int32_t rail_id = 0;
    int32_t rail_pad_idx = -1;
    int32_t road_pad_idx = -1;
    bool rail_set = false;
    bool road_set = false;
    const float base_dot_position = fsub(
        fadd(fadd(mul_lo_f32(has_pos_lo, px64, px_f, bx), mul_lo_f32(has_pos_lo, pz64, pz_f, bz)), mul_lo_f32(has_pos_lo, py64, py_f, by)),
        0.5f
    );

    const float sp_c = c[C_SPRING];
    const float pd_c = c[C_POSD];
    const float nd_c = c[C_NEGD];
    const float hw_c = c[C_HALF_W];
    const float hl_c = c[C_HALF_L];
    const float mass_v = c[C_MASS];

    float w_comp[4], w_delta[4], w_nx[4], w_ny[4], w_nz[4];

    #pragma unroll
    for (int wheel = 0; wheel < 4; ++wheel) {
        const float side_sign = ((wheel % 2) == 0) ? 1.0f : -1.0f;
        const float ahead_sign = (wheel < 2) ? 1.0f : -1.0f;
        float ox = fadd(fadd(wheel_o_x, fmul(side_x, side_sign)), fmul(ahead_x, ahead_sign));
        float oy = fadd(fadd(wheel_o_y, fmul(side_y, side_sign)), fmul(ahead_y, ahead_sign));
        float oz = fadd(fadd(wheel_o_z, fmul(side_z, side_sign)), fmul(ahead_z, ahead_sign));

        float fw_r = INFINITY;
        int32_t iw_r = -1;
        if (FAST_SPEED_MODE) {
            query_ray_grid_t<HAS_OBSTACLES, false>(e, scene, env, ox, oy, oz, wheel_m_x, wheel_m_y, wheel_m_z, fw_r, iw_r);
        } else {
            query_ray_grid<HAS_OBSTACLES>(e, scene, env, ox, oy, oz, wheel_m_x, wheel_m_y, wheel_m_z, special_c, fw_r, iw_r);
        }
        bool moving_road_hit = false;
        int32_t moving_road_idx = -1;
        if constexpr (HAS_OBSTACLES) {
            if (scene.obstacles_scene.num_moving_road_triangles > 0) {
                moving_road_hit = kart_gpu::obstacles::obs_is_moving_road_ray_idx(iw_r);
                if (moving_road_hit)
                    moving_road_idx = kart_gpu::obstacles::obs_decode_moving_road_ray_idx(iw_r);
            }
        }
        const bool valid = (fw_r < INFINITY) && (iw_r >= 0 || moving_road_hit);

        float old_c = (wheel == 0) ? st.comp0 : ((wheel == 1) ? st.comp1 : ((wheel == 2) ? st.comp2 : st.comp3));
        float wnx = 0.0f, wny = 0.0f, wnz = 0.0f;
        float compression = 0.0f;
        float delta_w = 0.0f;

        if (valid) {
            w_hit_mask |= (1u << wheel);
            float wx = fadd(ox, fmul(wheel_m_x, fw_r));
            float wy = fadd(oy, fmul(wheel_m_y, fw_r));
            float wz = fadd(oz, fmul(wheel_m_z, fw_r));
            const auto* moving_tri = moving_road_hit ?
                &env.obstacles_env.moving_road_tris[static_cast<int64_t>(e) * scene.obstacles_scene.num_moving_road_triangles + moving_road_idx] : nullptr;
            wnx = moving_road_hit ? moving_tri->normal[0] : __ldg(&scene.t_normal[iw_r * 3 + 0]);
            wny = moving_road_hit ? moving_tri->normal[1] : __ldg(&scene.t_normal[iw_r * 3 + 1]);
            wnz = moving_road_hit ? moving_tri->normal[2] : __ldg(&scene.t_normal[iw_r * 3 + 2]);
            float penetration = fsub(dot3_xzy(wx, wy, wz, bx, by, bz), base_dot_position);
            float adjusted = mode1 ? fadd(penetration, 0.0010000000474974513f) : penetration;
            compression = fminf(fmaxf(adjusted, 0.0f), 1.0f);
            delta_w = fsub(compression, old_c);

            grounded = true;
            contacts += 1;
            sum_nx = fadd(sum_nx, wnx);
            sum_ny = fadd(sum_ny, wny);
            sum_nz = fadd(sum_nz, wnz);

            if (!road_set) {
                if (moving_road_hit) {
                    const auto& road = scene.obstacles_scene.moving_road_triangles[moving_road_idx];
                    surface_out = road.surface_code;
                    road_factor_out = road.road_factor;
                    aux_x = static_cast<float>(road.auxiliary[0]);
                    aux_y = static_cast<float>(road.auxiliary[1]);
                    aux_z = static_cast<float>(road.auxiliary[2]);
                    road_pad_idx = road.pad_consumer_idx;
                } else {
                    surface_out = __ldg(&scene.t_surface[iw_r]);
                    if (!FAST_SPEED_MODE && has_consumers) rc_out = __ldg(&scene.t_rc_id[iw_r]);
                    road_factor_out = __ldg(&scene.t_factor[iw_r]);
                    aux_x = __ldg(&scene.t_aux[iw_r * 3 + 0]);
                    aux_y = __ldg(&scene.t_aux[iw_r * 3 + 1]);
                    aux_z = __ldg(&scene.t_aux[iw_r * 3 + 2]);
                }
                if (!moving_road_hit && scene.obstacles_scene.static_tri_to_pad != nullptr &&
                    iw_r >= 0 && iw_r < scene.obstacles_scene.num_static_tri_pad_map) {
                    road_pad_idx = __ldg(&scene.obstacles_scene.static_tri_to_pad[iw_r]);
                }
                road_set = true;
            }
            if constexpr (HAS_OBSTACLES) if (wheel == 0 && moving_road_hit && moving_tri) {
                moving_surface_vx = moving_tri->motion[0];
                moving_surface_vy = moving_tri->motion[1];
                moving_surface_vz = moving_tri->motion[2];
            }
            int32_t w_rail_val = moving_road_hit
                ? scene.obstacles_scene.moving_road_triangles[moving_road_idx].rail_id
                : __ldg(&scene.t_rail[iw_r]);
            if (w_rail_val != 0) {
                if (!rail_set) {
                    rail_id = w_rail_val;
                    rail_set = true;
                    if (scene.obstacles_scene.static_tri_to_pad != nullptr &&
                        iw_r >= 0 && iw_r < scene.obstacles_scene.num_static_tri_pad_map) {
                        rail_pad_idx = __ldg(&scene.obstacles_scene.static_tri_to_pad[iw_r]);
                    }
                }
                rail_out = true;
            }
        }

        w_comp[wheel] = compression;
        w_delta[wheel] = delta_w;
        w_nx[wheel] = wnx;
        w_ny[wheel] = wny;
        w_nz[wheel] = wnz;

        if (wheel == 0) st.comp0 = compression;
        else if (wheel == 1) st.comp1 = compression;
        else if (wheel == 2) st.comp2 = compression;
        else st.comp3 = compression;

        if (write_diag) {
            env.hit[e4 + wheel] = valid ? 1.0f : 0.0f;
            env.delta[e4 + wheel] = delta_w;
            env.normals[e12 + wheel * 3 + 0] = wnx;
            env.normals[e12 + wheel * 3 + 1] = wny;
            env.normals[e12 + wheel * 3 + 2] = wnz;
        }
    }
    st.wheel_hit_mask = static_cast<uint8_t>(w_hit_mask);

    const float count_f = static_cast<float>(contacts);
    const float avg_nx = (contacts > 0) ? fdiv(sum_nx, count_f) : 0.0f;
    const float avg_ny = (contacts > 0) ? fdiv(sum_ny, count_f) : 0.0f;
    const float avg_nz = (contacts > 0) ? fdiv(sum_nz, count_f) : 0.0f;

    const bool rising = grounded && (!was_working);
    const bool landing = get_fbit(st.f_bits, 22) || rising;
    const bool shock_f = get_fbit(st.f_bits, 23) || rising;
    bool free_latch = get_fbit(st.f_bits, 24);
    if (contacts > 2) free_latch = false;
    const bool contact_working = grounded || special_c;

    st.n52_speed_fwd = speed_forward;
    st.n53_speed_right = speed_right;
    st.n54_speed_up = speed_up;
    st.n55_speed_body = speed_body;
    st.grounded_b = grounded;
    st.surface_code = surface_out;
    set_fbit(st.f_bits, 20, contact_working);
    set_fbit(st.f_bits, 18, mr);
    set_fbit(st.f_bits, 19, hw);
    set_fbit(st.f_bits, 21, rising);
    set_fbit(st.f_bits, 22, landing);
    set_fbit(st.f_bits, 23, shock_f);
    set_fbit(st.f_bits, 24, free_latch);

    if (write_diag) {
        env.avg_n[e3 + 0] = avg_nx;
        env.avg_n[e3 + 1] = avg_ny;
        env.avg_n[e3 + 2] = avg_nz;
        env.sv[e3 + 0] = moving_surface_vx;
        env.sv[e3 + 1] = moving_surface_vy;
        env.sv[e3 + 2] = moving_surface_vz;
        env.aux[e3 + 0] = aux_x;
        env.aux[e3 + 1] = aux_y;
        env.aux[e3 + 2] = aux_z;
        if (!FAST_SPEED_MODE && has_consumers) env.rc_id[e] = rc_out;
        env.road_factor[e] = road_factor_out;
        env.rail[e] = rail_out ? 1.0f : 0.0f;
        env.rail_id[e] = rail_id;
        env.obstacle[e] = 0.0f;
    }

    // ------------------------------------------------------------------------
    // 3. live_post_pre_kernel
    // ------------------------------------------------------------------------
    const bool active_c = grounded || mr || hw;
    float motion_mode = st.n63_motion_mode;
    if ((motion_mode == 0.0f) && rail_out) {
        motion_mode = 1.0f;
        st.n65_rail_delay = 0.009999999776482582f;
    }
    st.n63_motion_mode = motion_mode;
    obstacle_rail_motion_hook<HAS_OBSTACLES>(
        e, scene, cfg, env, st, rail_out, rail_id, rail_pad_idx, road_pad_idx,
        vx_f, vy_f, vz_f, vx64, vy64, vz64, has_vel_lo,
        frx, fry, frz, tqx, tqy, tqz, rail_full, false, prev_px, prev_py, prev_pz);
    const bool full_physics = full || rail_full;
    if (surface_out == 7) set_fbit(st.f_bits, 27, true);

    const bool delayed_d = get_fbit(st.f_bits, 3);
    const bool can_arm_delayed = (!grip_mode) && active_c && (!full_physics) && delayed_d;
    const float drift_decay = st.n30_drift_decay;
    const bool armed = can_arm_delayed && (drift_decay <= 0.0f);
    const bool cleared_pp = (!active_c) && (!full_physics);

    bool active_drift = cleared_pp ? false : (armed ? true : get_fbit(st.f_bits, 0));
    bool trigger_phase = cleared_pp ? false : (armed ? true : get_fbit(st.f_bits, 1));
    bool drift_tail = armed ? (speed_forward > 0.0f) : get_fbit(st.f_bits, 9);
    bool one_drift = cleared_pp ? false : get_fbit(st.f_bits, 2);
    float steer_env = cleared_pp ? 0.0f : st.n23_steer_env;

    const float live_accel = st.n40_live_accel;
    const float drive_scale = __ldg(&env.n_pack[39 * se + e]);
    if (!FAST_SPEED_MODE && has_special && hw && (!grounded) && (!full_physics)) {
        float factor_hw = fmul(fmul(live_accel, drive_scale), 1.5f);
        frx = fadd(frx, fmul(fmul(snx, -10.0f), factor_hw));
        fry = fadd(fry, fmul(fmul(sny, -10.0f), factor_hw));
        frz = fadd(frz, fmul(fmul(snz, -10.0f), factor_hw));
    }
    set_fbit(st.f_bits, 3, can_arm_delayed ? false : delayed_d);

    // ------------------------------------------------------------------------
    // 4. live_suspension_air_kernel
    // ------------------------------------------------------------------------
    const float wux = bx, wuy = -bz, wuz = by;
    float wfx = frx, wfy = -frz, wfz = fry;
    float wtx = tqx, wty = -tqz, wtz = tqy;

    #pragma unroll
    for (int wheel = 0; wheel < 4; ++wheel) {
        const bool w_valid = ((w_hit_mask >> wheel) & 1u) != 0u;
        float d_val = w_delta[wheel];
        float raw_sp = fadd(
            fmul(sp_c, w_comp[wheel]),
            fmul(fdiv(d_val, dt), (d_val > 0.0f) ? pd_c : nd_c)
        );
        float spring_force = w_valid ? raw_sp : 0.0f;
        float dot_w = fadd(fadd(fmul(w_nx[wheel], wux), fmul(-w_nz[wheel], wuy)), fmul(w_ny[wheel], wuz));
        float vertical = (spring_force > 0.0f) ? fmul(dot_w, spring_force) : 0.0f;

        wfx = fadd(wfx, fmul(wux, vertical));
        wfy = fadd(wfy, fmul(wuy, vertical));
        wfz = fadd(wfz, fmul(wuz, vertical));

        float side_w = 1.0f - 2.0f * static_cast<float>(wheel % 2);
        float front_w = 1.0f - 2.0f * static_cast<float>(wheel / 2);
        float ox_w = fmul(hw_c, side_w);
        float oy_w = fmul(-hl_c, front_w);
        float cx_w = fsub(fmul(oy_w, vertical), 0.0f);
        float cy_w = fsub(0.0f, fmul(ox_w, vertical));
        wtx = fadd(wtx, fmul(cx_w, 0.10000000149011612f));
        wty = fadd(wty, fmul(cy_w, 0.10000000149011612f));
    }

    wfx = fadd(wfx, fmul(gravity_x, mass_v));
    wfy = fadd(wfy, fmul(-gravity_z, mass_v));
    wfz = fadd(wfz, fmul(gravity_y, mass_v));
    const float susp_fx = wfx, susp_fy = wfz, susp_fz = -wfy;
    const float susp_tx = wtx, susp_ty = wtz, susp_tz = -wty;

    float ax = st.ax, ay = st.ay, az = st.az;
    if (!full_physics) {
        if (active_c) {
            frx = susp_fx;
            fry = susp_fy;
            frz = susp_fz;
            tqx = susp_tx;
            tqy = susp_ty;
            tqz = susp_tz;
        } else {
            const float gdiv = st.n44_g_div;
            float air_fx = fadd(frx, fdiv(fmul(gravity_x, mass_v), gdiv));
            float air_fy = fadd(fry, fdiv(fmul(gravity_y, mass_v), gdiv));
            float air_fz = fadd(frz, fdiv(fmul(gravity_z, mass_v), gdiv));
            float air_tx = fsub(tqx, fmul(ax, 30.0f));
            float air_ty = fsub(tqy, fmul(ay, 30.0f));
            float air_tz = fsub(tqz, fmul(az, 30.0f));
            bool free_air = free_latch || (motion_mode == 4.0f) || (motion_mode == 6.0f);
            if (free_air) {
                if (by < 0.5f) {
                    float corr_z = fmul(fsub(1.0f, by), (ry > 0.0f) ? 90.0f : -90.0f);
                    air_tz = fsub(air_tz, corr_z);
                }
                if (fwy > 0.5f) {
                    air_tx = fadd(air_tx, fmul(fadd(fwy, 1.0f), 90.0f));
                } else if (fwy < -0.5f) {
                    air_tx = fsub(air_tx, fmul(fsub(1.0f, fwy), 90.0f));
                }
            }
            frx = air_fx;
            fry = air_fy;
            frz = air_fz;
            tqx = air_tx;
            tqy = air_ty;
            tqz = air_tz;
        }
    }

    // ------------------------------------------------------------------------
    // 5. live_longitudinal_kernel & 6. live_steering_kernel
    // ------------------------------------------------------------------------
    const bool suppressed = get_fbit(st.f_bits, 13);
    const bool write_drive = active_c && (!full_physics) && (!suppressed);
    const float drift_max_g = c[C_DRIFT_MAX_GAUGE];
    bool gauge_window = get_fbit(st.f_bits, 4);
    float committed = st.n3_committed;

    if (write_drive) {
        const float lv = -rz;
        const float rv_n = -avg_nz;
        float fax = fsub(fmul(lv, avg_ny), fmul(ry, rv_n));
        float fax_vert = fsub(fmul(ry, avg_nx), fmul(rx, avg_ny));
        float fay = fsub(fmul(rx, rv_n), fmul(lv, avg_nx));
        float faz = -fax_vert;
        if (!FAST_SPEED_MODE && has_special && hw && (!grounded)) {
            fax = fmul(snx, -10.0f);
            fay = fmul(sny, -10.0f);
            faz = fmul(snz, -10.0f);
        }

        const auto* warp_state = (HAS_OBSTACLES && scene.has_obstacles != 0u &&
            env.has_obstacles != 0u && scene.obstacles_scene.has_warpnext != 0 &&
            env.obstacles_env.warp_states) ? &env.obstacles_env.warp_states[e] : nullptr;
        const bool warp_blocks_drive = warp_state &&
            kart_gpu::obstacles::obs_warp_blocks_driving(*warp_state);
        const bool locked = get_fbit(st.f_bits, 12) || get_fbit(st.f_bits, 29) || warp_blocks_drive;
        const float fwd_input = st.fwd_in_f;
        const float rev_input = st.rev_in_f;
        const bool drive = (fwd_input > 0.0f) && (!locked);
        const float mg = __ldg(&env.n_pack[56 * se + e]);

        if (drive) {
            const float anim_slot = st.n50_anim_slot;
            const bool in_boost = (ps >= 1.0f) && (ps <= 11.0f);
            const bool transform_b = (ps != 2.0f) &&
                ((anim_slot == 2.0f) || (anim_slot == 4.0f) || (anim_slot == 5.0f) || (anim_slot == 6.0f));
            const bool use_tb = (c[C_USE_TRANSFORM] != 0.0f) && transform_b;
            float booster = in_boost ? (use_tb ? c[C_TRANS_ACCEL] : c[C_BOOST_ACCEL]) : 1.0f;
            if (!grip_mode && (ps == 2.0f)) {
                booster = fmul(booster, c[C_DRIFT_MUL]);
            }
            booster = fmul(booster, __ldg(&env.n_pack[88 * se + e]));
            if (ps == 10.0f) {
                booster = fmul(booster, c[C_DUAL_MUL]);
            }
            if (get_fbit(st.f_bits, 6)) {
                float inst_f = c[C_INST_FACTOR];
                float inst_mul = (c[C_WALL_MIN_BOUND] > cached_kmh) ? fmul(inst_f, 2.0f) : inst_f;
                booster = fmul(booster, inst_mul);
            }

            float drive_force = fmul(live_accel, drive_scale);
            if (ps == 1.0f) drive_force = c[C_START_ACCEL];
            if (one_drift) drive_force = c[C_ESCAPE_FORCE];
            float dx_f = fmul(fmul(fmul(fax, drive_force), fwd_input), booster);
            float dy_f = fmul(fmul(fmul(fay, drive_force), fwd_input), booster);
            float dz_f = fmul(fmul(fmul(faz, drive_force), fwd_input), booster);
            float dfx = fadd(frx, dx_f);
            float dfy = fadd(fry, dy_f);
            float dfz = fadd(frz, dz_f);

            bool drifting_l = active_drift || one_drift;
            float recovery_l = (speed_forward < 0.0f) ? (drifting_l ? speed_body : fminf(5.0f, speed_body)) : 0.0f;
            frx = fadd(dfx, fmul(fmul(fwx, recovery_l), mg));
            fry = fadd(dfy, fmul(fmul(fwy, recovery_l), mg));
            frz = fadd(dfz, fmul(fmul(fwz, recovery_l), mg));
            st.n22_rev_acc = 0.0f;
        } else {
            float rev_acc = st.n22_rev_acc;
            const bool wants_brake = (rev_input > 0.0f) || locked;
            bool braking = wants_brake;
            const bool slow_l = (speed_forward < 0.5f);
            if (wants_brake && slow_l) {
                rev_acc = fadd(rev_acc, dt);
                if (speed_forward < -0.5f) rev_acc = 1.0f;
            }
            const bool reverse_ready = (rev_acc > 0.2f);
            const bool can_reverse = reverse_ready && wants_brake && slow_l && (!locked);
            float bfx = frx, bfy = fry, bfz = frz;
            if (can_reverse) {
                float rforce = -fmul(c[C_BACKWARD_ACCEL], drive_scale);
                bfx = fadd(frx, fmul(fmul(fax, rforce), rev_input));
                bfy = fadd(fry, fmul(fmul(fay, rforce), rev_input));
                bfz = fadd(frz, fmul(fmul(faz, rforce), rev_input));
                braking = false;
            }
            const bool clear_v = braking && slow_l &&
                (((!reverse_ready) && (fabsf(speed_right) < 0.2f)) ||
                 (reverse_ready && locked && (speed_forward >= -0.5f)));
            if (clear_v) {
                braking = false;
                vx_f = 0.0f; vy_f = 0.0f; vz_f = 0.0f;
                vx64 = 0.0; vy64 = 0.0; vz64 = 0.0;
                has_vel_lo = false;
            }
            if ((!wants_brake) && (speed_forward >= -0.5f) && (speed_forward <= 0.5f)) {
                rev_acc = fadd(rev_acc, dt);
            }
            if (braking) {
                float mag_v = fsqrt(fadd(fadd(sq_lo_f32(has_vel_lo, vx64, vx_f), sq_lo_f32(has_vel_lo, vz64, vz_f)), sq_lo_f32(has_vel_lo, vy64, vy_f)));
                double bvx64 = has_vel_lo ? vx64 : static_cast<double>(vx_f);
                double bvy64 = has_vel_lo ? vy64 : static_cast<double>(vy_f);
                double bvz64 = has_vel_lo ? vz64 : static_cast<double>(vz_f);
                float tx_b = (mag_v > 0.0f) ? div_f64_f32(bvx64, mag_v) : 1.0f;
                float ty_b = (mag_v > 0.0f) ? div_f64_f32(bvy64, mag_v) : 1.0f;
                float tz_b = (mag_v > 0.0f) ? div_f64_f32(bvz64, mag_v) : 1.0f;
                float updot_b = fadd(fadd(fmul(tx_b, bx), fmul(tz_b, bz)), fmul(ty_b, by));
                tx_b = fsub(tx_b, fmul(bx, updot_b));
                ty_b = fsub(ty_b, fmul(by, updot_b));
                tz_b = fsub(tz_b, fmul(bz, updot_b));
                float fdot2 = fadd(fadd(fmul(tx_b, fax), fmul(tz_b, faz)), fmul(ty_b, fay));
                float brake_force = (fdot2 > 0.800000011920929f) ? c[C_GRIP_BRAKE] : c[C_SLIP_BRAKE];
                bfx = fsub(bfx, fmul(tx_b, brake_force));
                bfy = fsub(bfy, fmul(ty_b, brake_force));
                bfz = fsub(bfz, fmul(tz_b, brake_force));
            }
            frx = bfx;
            fry = bfy;
            frz = bfz;
            st.n22_rev_acc = rev_acc;
        }

        // 6. live_steering_kernel
        const bool motorcycle_ = (c[C_MOTORCYCLE] != 0.0f);
        const float gs = fsqrt(fadd(fmul(speed_forward, speed_forward), fmul(speed_right, speed_right)));
        const float direction = (speed_forward > 0.0f) ? 1.0f : -1.0f;
        const float raw = st.raw_steer_f;
        const float steer = fmul(raw, 1.0f);  // inverted is always 0.0 in GpuVecEnv
        const float max_steer = fdiv(fmul(3.141592025756836f, c[C_MAX_STEER_DEG]), 180.0f);
        float angle = fmul(steer, max_steer);
        float constraint = fdiv(speed_forward, c[C_STEER_CONSTRAINT]);
        constraint = fmul(constraint, __ldg(&env.n_pack[42 * se + e]));
        constraint = fmul(constraint, __ldg(&env.n_pack[87 * se + e]));
        constraint = fabsf(constraint);
        angle = fmul(exp64_f32(fmul(constraint, -1.0f)), angle);

        float env_s = steer_env;
        if ((fwd_input != 0.0f) && (fmul(env_s, angle) > 0.0f) && (fabsf(env_s) < fabsf(angle))) {
            angle = env_s;
        } else {
            env_s = angle;
        }

        const bool drifting_at_entry = active_drift || one_drift;
        bool one_s = false;
        bool active_s = active_drift;
        bool trigger_s = trigger_phase;
        float road_now = (surface_out == 3) ? 1.0f : ((surface_out == 4) ? 2.0f : 0.0f);

        const bool ground_high = (gs > 5.0f);
        const float front_yaw = fdiv(fmul(ay, 0.5f), gs);
        const float rear_yaw = front_yaw;
        float lateral_ratio = fdiv(speed_right, gs);
        const float tt_init = st.n25_tire_trans;
        if (motorcycle_) {
            float transient = fminf(fmul(fabsf(tt_init), 2.0f), 0.9900000095367432f);
            float denom_m = fadd(fmul(0.9000000357627869f, transient), 1.1399999856948853f);
            lateral_ratio = fdiv(lateral_ratio, denom_m);
        }

        const bool special_rd = (road_now > 0.0f) && get_fbit(st.f_bits, 10);
        if ((!grip_mode) && special_rd && (fabsf(lateral_ratio) > 0.6000000238418579f) && !(b44 > 0.0f)) {
            road_now = 0.0f;
            b50 = 0.0f;
            b44 = 0.5f;
            ps = 2.0f;
            state_rem = 0.0f;
        }

        if ((!active_drift) && (!trigger_s) && (fabsf(speed_right) > fmul(fabsf(speed_forward), 1.2f)) && (gs > 15.0f)) {
            one_s = true;
        }

        const bool in_trigger = ground_high && trigger_s;
        float tire_env_now = st.n31_tire_env;
        float tire_env_rate_now = st.n32_tire_env_rate;
        float drift_decay_s = drift_decay;
        float trigger_timer_now = st.n0_trig_timer;
        float trigger_raw_now = st.n28_trig_raw;
        bool gauge_window_now = gauge_window;
        float gauge_elapsed_now = st.n1_gauge_elapsed;
        float pending_now = st.n2_pending;
        float committed_now = committed;
        float last_pending_now = st.n21_last_pending;
        float road_transient_now = st.n29_road_trans;
        bool drift_tail_s = drift_tail;
        int64_t moto_ts_now = st.moto_i;
        float moto_torque_now = st.n27_moto_torque;

        float grip_front = 0.0f;
        float grip_rear = 0.0f;
        float lean = 0.0f;
        float frx_s = frx, fry_s = fry, frz_s = frz;

        const float fg_factor = c[C_FRONT_GRIP];
        const float rg_factor = c[C_REAR_GRIP];
        const float ds_factor = c[C_DRIFT_SLIP_FACTOR];

        float tire_transient_now = tt_init;
        if (in_trigger) {
            tire_env_now = 0.0f;
            tire_env_rate_now = 0.0f;
            grip_front = 0.0f;
            float trig_rear = fmul(
                fmul(fmul(mg, -1.0f), fg_factor),
                fmul(c[C_DRIFT_TRIG_FACTOR], fmul(steer, max_steer))
            );
            if (motorcycle_) trig_rear = fmul(trig_rear, 1.0800000429153442f);
            grip_rear = trig_rear;

            if (trigger_timer_now > 0.0f) {
                float dec_timer = fsub(trigger_timer_now, dt);
                trigger_timer_now = dec_timer;
                if (!(dec_timer > 0.0f)) {
                    trigger_timer_now = 0.0f;
                    trigger_s = false;
                    if (!gauge_window_now) {
                        gauge_window_now = true;
                        gauge_elapsed_now = 0.0f;
                        pending_now = 0.0f;
                    }
                }
                if ((fabsf(tire_transient_now) < 0.6599999666213989f) && motorcycle_) {
                    tire_transient_now = fadd(tire_transient_now, fmul(0.0020000000949949026f, trigger_raw_now));
                }
            } else {
                float trig_time_c = c[C_DRIFT_TRIG_TIME];
                trigger_timer_now = trig_time_c;
                drift_decay_s = fmul(trig_time_c, 2.0f);
                trigger_raw_now = raw;
            }
        }

        const bool decay_group = ground_high && (!in_trigger) &&
            (active_s || (drift_decay_s > 0.0f) || one_s || (road_transient_now > 0.0f));
        if (decay_group) {
            moto_ts_now = st.now_i;
            const bool dirt = (road_now == 1.0f);
            if (dirt && active_s) {
                float sf_d = fdiv(gs, 120.0f);
                float blend_d = fminf(fmul(sf_d, sf_d), 1.0f);
                tire_env_now = fadd(fmul(fmul(fsub(1.0f, tire_env_now), 1e-6f), blend_d), tire_env_now);
                tire_env_rate_now = fadd(fmul(fmul(fsub(1.0f, tire_env_rate_now), 5e-3f), 1.0f), tire_env_rate_now);
                float scale_d = fsub(1.0f, tire_env_rate_now);
                frx_s = fmul(frx, scale_d);
                fry_s = fmul(fry, scale_d);
                frz_s = fmul(frz, scale_d);
                if (tire_env_now > 1.0f) tire_env_now = 1.0f;

                float angle_dirt = fmul(fmul(steer, max_steer), 1.0f);
                float front_factor = fadd(fg_factor, 0.0f);
                float rear_factor = fsub(fadd(rg_factor, 0.0f), tire_env_rate_now);
                float dfront = fmul(fmul(mg, front_factor), fsub(fsub(fmul(angle_dirt, direction), lateral_ratio), front_yaw));
                float drear = fmul(fmul(mg, rear_factor), fadd(fmul(lateral_ratio, -1.0f), rear_yaw));
                grip_front = fmul(fmul(ds_factor, tire_env_now), dfront);
                grip_rear = fmul(fmul(ds_factor, tire_env_now), drear);
                road_transient_now = fmaxf(fsub(road_transient_now, dt), 0.0f);
            } else if (dirt && (!active_s)) {
                tire_env_now = fadd(fmul(fsub(1.0f, tire_env_now), 1e-3f), tire_env_now);
                tire_env_rate_now = 0.0f;
                float angle_dirt2 = fmul(angle, 1.0f);
                float dfront2 = fmul(fmul(mg, fadd(fg_factor, 0.0f)), fsub(fsub(fmul(angle_dirt2, direction), lateral_ratio), front_yaw));
                float drear2 = fmul(fmul(mg, fadd(rg_factor, 0.0f)), fadd(fmul(lateral_ratio, -1.0f), rear_yaw));
                grip_front = fmul(fmul(ds_factor, 1.0f), dfront2);
                grip_rear = fmul(fmul(ds_factor, 1.0f), drear2);
                road_transient_now = fmaxf(fsub(road_transient_now, dt), 0.0f);
            } else if ((!dirt) && active_s) {
                float v_r = (road_now == 0.0f) ? 0.0f : -2.0f;
                float afront = fmul(fmul(mg, fadd(fg_factor, v_r)), fsub(fsub(fmul(fmul(steer, max_steer), direction), lateral_ratio), front_yaw));
                float arear = fmul(fmul(mg, fadd(rg_factor, v_r)), fadd(fmul(lateral_ratio, -1.0f), rear_yaw));
                grip_front = fmul(fmul(ds_factor, 1.0f), afront);
                grip_rear = fmul(fmul(ds_factor, 1.0f), arear);
            } else {
                float pfront = fmul(fmul(mg, fg_factor), fsub(fsub(fmul(angle, direction), lateral_ratio), front_yaw));
                float prear = fmul(fmul(mg, rg_factor), fadd(fmul(lateral_ratio, -1.0f), rear_yaw));
                grip_front = fmul(ds_factor, pfront);
                grip_rear = fmul(ds_factor, prear);
            }

            if (motorcycle_ && (fabsf(tire_transient_now) < 0.6599999666213989f)) {
                tire_transient_now = fadd(tire_transient_now, fmul(0.0020000000949949026f, trigger_raw_now));
            }
            lean = fmul(fmul(fadd(grip_front, grip_rear), -1.0f), c[C_DRIFT_LEAN_FACTOR]);
            if (!(speed_body > 10.0f)) lean = fmul(lean, 0.5f);
            if (motorcycle_) {
                lean = fmul(lean, -0.3499999940395355f);
                moto_torque_now = fabsf(lean);
            }
            drift_decay_s = fmaxf(fsub(drift_decay_s, dt), 0.0f);
        }

        const bool ordinary = ground_high && (!in_trigger) && (!decay_group);
        if (ordinary) {
            float tt = tt_init;
            if (tt > 0.0f) tt = fmaxf(fsub(tt, 0.002f), 0.0f);
            if (tt < 0.0f) tt = fminf(fadd(tt, 0.002f), 0.0f);
            tire_transient_now = tt;

            if ((road_now == 1.0f) || (road_now == 2.0f)) {
                float road_speed = (road_now == 1.0f) ? 340.0f : 180.0f;
                float ofrac = fdiv(gs, road_speed);
                float oblend = fminf(fadd(fmul(fmul(2.0f, ofrac), ofrac), 0.5f), 1.0f);
                float surface_angle = (road_now == 2.0f) ? fmul(fmul(steer, max_steer), oblend) : fmul(fadd(1.0f, oblend), angle);
                float road_mult = (road_now == 2.0f) ? 0.5f : 1.0f;
                float rfront = fmul(fmul(mg, fg_factor), fsub(fsub(fmul(surface_angle, direction), lateral_ratio), front_yaw));
                float rrear = fmul(fmul(mg, rg_factor), fadd(fmul(lateral_ratio, -1.0f), rear_yaw));
                grip_front = fmul(fmul(ds_factor, road_mult), rfront);
                grip_rear = fmul(fmul(ds_factor, road_mult), rrear);
            } else if (road_now == 0.0f) {
                grip_front = fmul(fmul(mg, fg_factor), fsub(fsub(fmul(angle, direction), lateral_ratio), front_yaw));
                grip_rear = fmul(fmul(mg, rg_factor), fadd(fmul(lateral_ratio, -1.0f), rear_yaw));
            }
            lean = fmul(fmul(fadd(grip_front, grip_rear), -1.0f), c[C_STEER_LEAN_FACTOR]);
            if (motorcycle_) {
                uint32_t elapsed_m = static_cast<uint32_t>(st.now_i) - static_cast<uint32_t>(moto_ts_now);
                lean = (elapsed_m > 700u) ? fmul(lean, -4.0f) : 0.0f;
                moto_torque_now = 0.0f;
            }
        }

        const bool low_s = !ground_high;
        if (low_s) {
            float tt = tt_init;
            if (tt > 0.0f) tt = fmaxf(fsub(tt, 0.004f), 0.0f);
            if (tt < 0.0f) tt = fminf(fadd(tt, 0.004f), 0.0f);
            tire_transient_now = tt;
            active_s = false;
            trigger_timer_now = 0.0f;
            drift_decay_s = 0.0f;
            trigger_s = false;
            drift_tail_s = false;
            if (motorcycle_) moto_torque_now = 0.0f;
            float front_yaw_low = fdiv(fmul(ay, 0.5f), 5.0f);
            float lr_low = fdiv(speed_right, 5.0f);
            float near_stop = (gs < 0.5f) ? 0.0f : fmul(angle, direction);
            grip_front = fmul(fmul(mg, fg_factor), fsub(fsub(near_stop, lr_low), front_yaw_low));
            grip_rear = fmul(fmul(mg, rg_factor), fadd(fmul(lr_low, -1.0f), front_yaw_low));
        }

        if (gauge_window_now && (low_s || ordinary)) {
            if (!FAST_SPEED_MODE && team_booster && (pending_now > 0.0f)) {
                st.n6_tg_chg = pending_now;
            }
            float charge_g = fadd(committed_now, pending_now);
            committed_now = (charge_g < drift_max_g) ? charge_g : drift_max_g;
            gauge_window_now = false;
            gauge_elapsed_now = 0.0f;
            last_pending_now = pending_now;
            pending_now = 0.0f;
        }

        const float total_g = fadd(grip_front, grip_rear);
        const float yaw_s = fsub(fmul(0.5f, grip_front), fmul(0.5f, grip_rear));
        const float corner_d = ordinary ? fmul(fmul(fabsf(total_g), -1.0f), c[C_CORNER_DRAW_FACTOR]) : 0.0f;
        frx = fadd(frx_s, fadd(fadd(fmul(rx, total_g), fmul(fmul(fwx, -1.0f), corner_d)), 0.0f));
        fry = fadd(fry_s, fadd(fadd(fmul(ry, total_g), fmul(fmul(fwy, -1.0f), corner_d)), 0.0f));
        frz = fadd(frz_s, fadd(fadd(fmul(rz, total_g), fmul(fmul(fwz, -1.0f), corner_d)), 0.0f));
        tqy = fadd(tqy, yaw_s);
        tqz = fsub(tqz, lean);

        if (drift_tail_s && drifting_at_entry && (!active_s) && (!one_s) && (b50 == 0.0f)) {
            drift_tail_s = (speed_forward > 0.0f);
            b50 = 0.5f;
        }

        steer_env = env_s;
        one_drift = one_s;
        active_drift = active_s;
        trigger_phase = trigger_s;
        drift_tail = drift_tail_s;
        gauge_window = gauge_window_now;
        committed = committed_now;

        st.n24_steer_angle = angle;
        st.n25_tire_trans = tire_transient_now;
        st.n0_trig_timer = trigger_timer_now;
        set_fbit(st.f_bits, 4, gauge_window_now);
        st.n1_gauge_elapsed = gauge_elapsed_now;
        st.n2_pending = pending_now;
        st.n21_last_pending = last_pending_now;
        st.n30_drift_decay = drift_decay_s;
        st.n28_trig_raw = trigger_raw_now;
        st.n31_tire_env = tire_env_now;
        st.n32_tire_env_rate = tire_env_rate_now;
        st.n29_road_trans = road_transient_now;
        st.moto_i = moto_ts_now;
        st.n27_moto_torque = moto_torque_now;
        st.n26_moto_ts_f = static_cast<float>(moto_ts_now);
    }

    st.n23_steer_env = steer_env;
    set_fbit(st.f_bits, 0, active_drift);
    set_fbit(st.f_bits, 1, trigger_phase);
    set_fbit(st.f_bits, 2, one_drift);
    set_fbit(st.f_bits, 9, drift_tail);
    st.n33_b44 = b44;
    st.n34_b50 = b50;

    // ------------------------------------------------------------------------
    // 7. live_pre_gauge_kernel (road consumers + surface==5 + tach)
    // ------------------------------------------------------------------------
    float cooldown_rc = st.n62_cooldown_rc;
    if (!FAST_SPEED_MODE && has_consumers && active_c) {
        int32_t kind = (rc_out > 0) ? __ldg(&scene.t_rc_kind[rc_out]) : 0;
        if ((kind == 1) || (kind == 2) || (kind == 3)) {
            float p0 = __ldg(&scene.t_rc_params[rc_out * 4 + 0]);
            float p1 = __ldg(&scene.t_rc_params[rc_out * 4 + 1]);
            float p2 = __ldg(&scene.t_rc_params[rc_out * 4 + 2]);
            float p3 = __ldg(&scene.t_rc_params[rc_out * 4 + 3]);
            float px_c = has_pos_lo ? static_cast<float>(px64) : px_f;
            float py_c = has_pos_lo ? static_cast<float>(py64) : py_f;
            float pz_c = has_pos_lo ? static_cast<float>(pz64) : pz_f;
            float vx_c = has_vel_lo ? static_cast<float>(vx64) : vx_f;
            float vy_c = has_vel_lo ? static_cast<float>(vy64) : vy_f;
            float vz_c = has_vel_lo ? static_cast<float>(vz64) : vz_f;

            if (kind == 1) {
                float ox_bh = fsub(p1, px_c);
                float oy_bh = fsub(p2, py_c);
                float oz_bh = fsub(p3, pz_c);
                float dist_bh = fsqrt(fadd(fadd(fmul(ox_bh, ox_bh), fmul(oz_bh, oz_bh)), fmul(oy_bh, oy_bh)));
                float ux_bh = (dist_bh != 0.0f) ? fdiv(ox_bh, dist_bh) : ox_bh;
                float uz_bh = (dist_bh != 0.0f) ? fdiv(oz_bh, dist_bh) : oz_bh;
                vx_c = fadd(vx_c, fmul(fdiv(ux_bh, dist_bh), p0));
                vz_c = fadd(vz_c, fmul(fdiv(uz_bh, dist_bh), p0));
                vx_f = vx_c; vy_f = vy_c; vz_f = vz_c;
                vx64 = static_cast<double>(vx_c);
                vy64 = static_cast<double>(vy_c);
                vz64 = static_cast<double>(vz_c);
                has_vel_lo = false;
            } else if (kind == 2) {
                vx_c = fmul(fsub(p1, px_c), p0);
                vy_c = 0.0f;
                vz_c = fmul(fsub(p3, pz_c), p0);
                if (!((ps >= 13.0f) && (ps <= 16.0f))) {
                    ps = 16.0f;
                    state_rem = 3000.0f;
                }
                vx_f = vx_c; vy_f = vy_c; vz_f = vz_c;
                vx64 = static_cast<double>(vx_c);
                vy64 = static_cast<double>(vy_c);
                vz64 = static_cast<double>(vz_c);
                has_vel_lo = false;
            } else {
                float spd_bs = fsqrt(fadd(fadd(sq_lo_f32(has_vel_lo, vx64, vx_f), sq_lo_f32(has_vel_lo, vz64, vz_f)), sq_lo_f32(has_vel_lo, vy64, vy_f)));
                double cvx64 = has_vel_lo ? vx64 : static_cast<double>(vx_f);
                double cvy64 = has_vel_lo ? vy64 : static_cast<double>(vy_f);
                double cvz64 = has_vel_lo ? vz64 : static_cast<double>(vz_f);
                float cdx = (spd_bs > 0.0f) ? div_f64_f32(cvx64, spd_bs) : 0.0f;
                float cdy = (spd_bs > 0.0f) ? div_f64_f32(cvy64, spd_bs) : 0.0f;
                float cdz = (spd_bs > 0.0f) ? div_f64_f32(cvz64, spd_bs) : 0.0f;
                constexpr float ret = 0.699999988079071f;
                frx = fsub(fmul(aux_x, p0), fmul(fmul(cdx, p0), ret));
                fry = fsub(fmul(aux_y, p0), fmul(fmul(cdy, p0), ret));
                frz = fsub(fmul(aux_z, p0), fmul(fmul(cdz, p0), ret));
                if (!((ps >= 13.0f) && (ps <= 16.0f))) {
                    ps = 13.0f;
                    state_rem = 1000.0f;
                }
            }
        }
        cooldown_rc = (dt <= cooldown_rc) ? fsub(cooldown_rc, dt) : 0.0f;
        if ((cooldown_rc == 0.0f) && ((kind == 4) || (kind == 5))) {
            float jp0 = __ldg(&scene.t_rc_params[rc_out * 4 + 0]);
            float jp1 = __ldg(&scene.t_rc_params[rc_out * 4 + 1]);
            float jp2 = __ldg(&scene.t_rc_params[rc_out * 4 + 2]);
            float jvx = has_vel_lo ? static_cast<float>(vx64) : vx_f;
            float jvy = has_vel_lo ? static_cast<float>(vy64) : vy_f;
            float jvz = has_vel_lo ? static_cast<float>(vz64) : vz_f;
            if (kind == 4) {
                jvx = fadd(jvx, fadd(0.0f, fmul(aux_x, jp1)));
                jvy = fadd(jvy, fadd(jp0, fmul(aux_y, jp1)));
                jvz = fadd(jvz, fadd(0.0f, fmul(aux_z, jp1)));
            } else {
                jvx = jp0;
                jvy = jp1;
                jvz = jp2;
            }
            vx_f = jvx; vy_f = jvy; vz_f = jvz;
            vx64 = static_cast<double>(jvx);
            vy64 = static_cast<double>(jvy);
            vz64 = static_cast<double>(jvz);
            has_vel_lo = false;
            cooldown_rc = 0.30000001192092896f;
            if (!((ps >= 13.0f) && (ps <= 16.0f))) {
                ps = (kind == 4) ? 14.0f : 15.0f;
                state_rem = 1000.0f;
            }
        }
    } else if (active_c) {
        cooldown_rc = (dt <= cooldown_rc) ? fsub(cooldown_rc, dt) : 0.0f;
    }

    const float maximum_g = fmaxf(drift_max_g, 1.0f);
    if (active_c && (surface_out == 5)) {
        committed = fminf(maximum_g, fadd(committed, 1.600000023841858f));
    }
    const bool tach =
        (c[C_CHARGE_BOOST_SPEED] != 0.0f) &&
        (maximum_g != 1.0f) &&
        contact_working &&
        (ps == 0.0f) &&
        (!gauge_window) &&
        (cached_kmh >= c[C_AUTO_CHARGE_LOW]);

    st.n62_cooldown_rc = cooldown_rc;
    set_fbit(st.f_bits, 7, tach);
    st.n35_ps = ps;
    st.n36_state_rem = state_rem;
    if (write_diag) {
        env.force[e3 + 0] = frx;
        env.force[e3 + 1] = fry;
        env.force[e3 + 2] = frz;
        env.torque[e3 + 0] = tqx;
        env.torque[e3 + 1] = tqy;
        env.torque[e3 + 2] = tqz;
    }

    // ------------------------------------------------------------------------
    // 8. live_drag_integrate_kernel
    // ------------------------------------------------------------------------
    const float airf = c[C_AIR];
    float lin_x = fsub(0.0f, mul_lo_f32(has_vel_lo, vx64, vx_f, airf));
    float lin_y = fsub(0.0f, mul_lo_f32(has_vel_lo, vy64, vy_f, airf));
    float lin_z = fsub(0.0f, mul_lo_f32(has_vel_lo, vz64, vz_f, airf));
    const float ang_x = fsub(0.0f, fmul(ax, airf));
    const float ang_y = fsub(0.0f, fmul(ay, airf));
    const float ang_z = fsub(0.0f, fmul(az, airf));

    if (grounded || full_physics) {
        const float speed_d = fsqrt(fadd(fadd(sq_lo_f32(has_vel_lo, vx64, vx_f), sq_lo_f32(has_vel_lo, vz64, vz_f)), sq_lo_f32(has_vel_lo, vy64, vy_f)));
        const float ld_v = st.n41_live_drag;
        const float ds_v = __ldg(&env.n_pack[43 * se + e]);
        const float cd_v = __ldg(&env.n_pack[86 * se + e]);
        lin_x = fsub(lin_x, fmul(fmul(fmul(fmul(mul_lo_f32(has_vel_lo, vx64, vx_f, speed_d), ld_v), ds_v), cd_v), road_factor_out));
        lin_y = fsub(lin_y, fmul(fmul(fmul(fmul(mul_lo_f32(has_vel_lo, vy64, vy_f, speed_d), ld_v), ds_v), cd_v), road_factor_out));
        lin_z = fsub(lin_z, fmul(fmul(fmul(fmul(mul_lo_f32(has_vel_lo, vz64, vz_f, speed_d), ld_v), ds_v), cd_v), road_factor_out));
    }

    frx = fadd(fadd(frx, lin_x), __ldg(&env.extra[e3 + 0]));
    fry = fadd(fadd(fry, lin_y), __ldg(&env.extra[e3 + 1]));
    frz = fadd(fadd(frz, lin_z), __ldg(&env.extra[e3 + 2]));
    tqx = fadd(tqx, ang_x);
    tqy = fadd(tqy, ang_y);
    tqz = fadd(tqz, ang_z);

    if (!(isfinite(frx) && isfinite(fry) && isfinite(frz))) {
        vx_f = 0.0f; vy_f = 0.0f; vz_f = 0.0f;
        vx64 = 0.0; vy64 = 0.0; vz64 = 0.0;
        has_vel_lo = false;
    }

    float vx = add_lo_f32(has_vel_lo, vx64, vx_f, fmul(fdiv(frx, mass_v), dt));
    float vy = add_lo_f32(has_vel_lo, vy64, vy_f, fmul(fdiv(fry, mass_v), dt));
    float vz = add_lo_f32(has_vel_lo, vz64, vz_f, fmul(fdiv(frz, mass_v), dt));
    st.has_vel_lo = false;
    st.vel_lo_dirty = true;

    const float inverse = fdiv(12.0f, mass_v);
    const float ix = fmul(inverse, ax);
    const float iy = fmul(inverse, ay);
    const float iz = fmul(inverse, az);
    const float gx_i = fsub(fmul(ay, iz), fmul(az, iy));
    const float gy_i = fsub(fmul(az, ix), fmul(ax, iz));
    const float gz_i = fsub(fmul(ax, iy), fmul(ay, ix));
    ax = fadd(ax, fmul(fmul(inverse, fsub(tqx, gx_i)), dt));
    ay = fadd(ay, fmul(fmul(inverse, fsub(tqy, gy_i)), dt));
    az = fadd(az, fmul(fmul(inverse, fsub(tqz, gz_i)), dt));

    // ------------------------------------------------------------------------
    // 9. live_post_gauge_kernel
    // ------------------------------------------------------------------------
    const bool charged = get_fbit(st.f_bits, 16) && get_fbit(st.f_bits, 17);
    const float inst_cap = c[C_INST_LENGTH];
    float instant_v = st.n7_inst_gauge;
    bool inst_act = get_fbit(st.f_bits, 6);
    if (inst_cap > 0.0f) {
        if (inst_act) {
            float drain = fmaxf(0.0f, fsub(instant_v, fmul(1000.0f, dt)));
            instant_v = drain;
            inst_act = (drain > 0.0f);
        } else if (cached_kmh >= c[C_AUTO_CHARGE_LOW]) {
            float rate_i = (ps == 0.0f) ? c[C_INST_GRIP] : c[C_INST_BOOST];
            if ((ps != 0.0f) && charged) rate_i = fadd(rate_i, c[C_INST_BOOST_ADDED]);
            instant_v = fminf(inst_cap, fadd(instant_v, fmul(fmul(rate_i, dt), inst_cap)));
        }
    }

    bool window = gauge_window;
    const bool eligible = (!grip_mode) && (!item) && (grounded || full_physics) && window && (speed_forward >= 0.0f);
    float elapsed = fadd(st.n1_gauge_elapsed, eligible ? dt : 0.0f);
    float pending = st.n2_pending;
    if (eligible) {
        if (drift_max_g == 1.0f) {
            pending = 1.0f;
        } else {
            float base_g = fmul(fmul(speed_right, speed_right), dt);
            if (full_physics) base_g = fmul(base_g, 2.0f);
            float weighted = (elapsed < 0.20000000298023224f)
                ? fmul(3.0f, base_g)
                : ((elapsed < 0.5f) ? fmul(1.5f, base_g) : fdiv(base_g, fmul(2.0f, elapsed)));
            if (charged) weighted = fmul(weighted, c[C_DRIFT_GAUGE_FACTOR]);
            pending = fadd(pending, weighted);
        }
    }

    if (tach && (!item)) {
        elapsed = fadd(elapsed, dt);
        float rate_b = c[C_CHARGE_BOOST_SPEED];
        if (charged) rate_b = fadd(rate_b, c[C_CHARGE_BOOST_ADDED]);
        float gain_b = fmul(dt, rate_b);
        if (full_physics) gain_b = fmul(gain_b, 2.0f);
        float updated_c = fadd(committed, gain_b);
        committed = (updated_c >= maximum_g) ? maximum_g : updated_c;
    }

    const uint32_t w_cd_u32 = u32_from_f32(c[C_WALL_COOLDOWN]);
    float r_initial = st.n11_rr_init;
    float r_remaining = st.n12_rr_rem;
    float refill_a = st.n13_refill_a;
    const uint32_t now_u = u32_from_f32(st.n19_now_f);
    const uint32_t anc_u = u32_from_f32(refill_a);
    const bool r_on = (w_cd_u32 != 0u) && (r_remaining > 0.0f);
    const bool r_expired = !(now_u < static_cast<uint32_t>(anc_u + w_cd_u32));
    if (r_expired) {
        r_initial = 0.0f;
        r_remaining = 0.0f;
    } else if (r_on) {
        const bool r_late = !(now_u < static_cast<uint32_t>(anc_u + 500u));
        const float fraction = fmul(fmul(r_initial, dt), 2.0f);
        float amount;
        if (r_late) {
            amount = fmul(r_remaining, maximum_g);
            r_initial = 0.0f;
            r_remaining = 0.0f;
        } else if (fraction < r_remaining) {
            amount = fmul(fraction, maximum_g);
            r_remaining = fsub(r_remaining, fraction);
        } else {
            amount = fmul(r_remaining, maximum_g);
            r_initial = 0.0f;
            r_remaining = 0.0f;
        }
        committed = fminf(maximum_g, fadd(committed, amount));
    }

    st.n7_inst_gauge = instant_v;
    set_fbit(st.f_bits, 6, inst_act);
    st.n3_committed = committed;
    st.n11_rr_init = r_initial;
    st.n12_rr_rem = r_remaining;

    // ------------------------------------------------------------------------
    // 10. Inline SAT OBB Query + Streaming Collision Response + Recovery Rays
    // ------------------------------------------------------------------------
    // Wheel zero carries the queried platform velocity through collision and position integration;
    // the stored kart velocity is rebased to kart-relative motion below.
    if constexpr (HAS_OBSTACLES) {
        if (scene.obstacles_scene.num_moving_road_triangles > 0) {
            vx = fadd(vx, moving_surface_vx); vy = fadd(vy, moving_surface_vy); vz = fadd(vz, moving_surface_vz);
        } else {
            vx = fadd(vx, 0.0f); vy = fadd(vy, 0.0f); vz = fadd(vz, 0.0f);
        }
    } else {
        vx = fadd(vx, 0.0f); vy = fadd(vy, 0.0f); vz = fadd(vz, 0.0f);
    }

    float env_c = st.n23_steer_env;
    float b6c = st.n79_b6c;
    float strength = st.n59_strength;
    float audio = st.n60_audio;
    float steer_gain = st.n61_steer_gain;
    bool tail = drift_tail;
    bool marker_f = get_fbit(st.f_bits, 8);
    bool strong = get_fbit(st.f_bits, 26);
    bool hit_motion = get_fbit(st.f_bits, 25);
    const bool locked_c = get_fbit(st.f_bits, 12);
    const bool one_shot = get_fbit(st.f_bits, 10);
    const bool reset_flag = (c[C_DRIFT_GAUGE_RESET] != 0.0f);
    const float preserve = c[C_DRIFT_GAUGE_PRESERVE];
    float crash_a = st.n16_crash_a;
    float crash_n = st.n17_crash_n;
    bool resp_hit = false;
    bool low_hit = false;

    // Build OBB bounds in world space
    const float voff = cfg.obb_voff;
    const float hx = cfg.obb_hx;
    const float hy = cfg.obb_hy;
    const float hz = cfg.obb_hz;
    const float bcx = add_lo_f32(has_pos_lo, px64, px_f, fmul(bx, voff));
    const float bcy = add_lo_f32(has_pos_lo, py64, py_f, fmul(by, voff));
    const float bcz = add_lo_f32(has_pos_lo, pz64, pz_f, fmul(bz, voff));

    const float center_x = bcx, center_y = -bcz, center_z = bcy;
    const float xX = rx, xY = -fwx, xZ = bx;
    const float yX = -rz, yY = fwz, yZ = -bz;
    const float zX = ry, zY = -fwy, zZ = by;

    float b0 = obb_xform(xX, xY, xZ, -hx, -hy, -hz, center_x);
    float b1 = obb_xform(yX, yY, yZ, -hx, -hy, -hz, center_y);
    float b2 = obb_xform(zX, zY, zZ, -hx, -hy, -hz, center_z);
    float b3 = b0, b4 = b1, b5 = b2;
    #pragma unroll
    for (int corner = 1; corner < 8; ++corner) {
        float cx_c = ((corner & 4) != 0) ? hx : -hx;
        float cy_c = ((corner & 2) != 0) ? hy : -hy;
        float cz_c = ((corner & 1) != 0) ? hz : -hz;
        float wx = obb_xform(xX, xY, xZ, cx_c, cy_c, cz_c, center_x);
        float wy = obb_xform(yX, yY, yZ, cx_c, cy_c, cz_c, center_y);
        float wz = obb_xform(zX, zY, zZ, cx_c, cy_c, cz_c, center_z);
        if (b0 > wx) b0 = wx;
        if (b1 > wy) b1 = wy;
        if (b2 > wz) b2 = wz;
        if (wx > b3) b3 = wx;
        if (wy > b4) b4 = wy;
        if (wz > b5) b5 = wz;
    }

    const int32_t ox0 = static_cast<int32_t>(fmul(b0, 0.25f));
    const int32_t ox1 = static_cast<int32_t>(fmul(b3, 0.25f));
    const int32_t oy0 = static_cast<int32_t>(fmul(b1, 0.25f));
    const int32_t oy1 = static_cast<int32_t>(fmul(b4, 0.25f));

    // Track.queryObb returns moving roads before static roads. Keep that order and
    // use the same contact response as the static road SAT stream below.
    if constexpr (HAS_OBSTACLES) if (scene.has_obstacles != 0u && env.has_obstacles != 0u &&
        scene.obstacles_scene.num_moving_road_triangles > 0 && env.obstacles_env.moving_road_tris != nullptr) {
        kart_gpu::obstacles::ObsObbBox road_box{};
        road_box.center = kart_gpu::obstacles::obs_vec(bcx, bcy, bcz);
        road_box.axes[0] = kart_gpu::obstacles::obs_vec(rx, ry, rz);
        road_box.axes[1] = kart_gpu::obstacles::obs_vec(fwx, fwy, fwz);
        road_box.axes[2] = kart_gpu::obstacles::obs_vec(bx, by, bz);
        road_box.half_extents[0] = hx; road_box.half_extents[1] = hy; road_box.half_extents[2] = hz;
        const auto* road_tris = env.obstacles_env.moving_road_tris +
            static_cast<int64_t>(e) * scene.obstacles_scene.num_moving_road_triangles;
        const auto* road_bounds = env.obstacles_env.moving_road_bind_states +
            static_cast<int64_t>(e) * scene.obstacles_scene.num_moving_road_triangles;
        for (int32_t road_i = 0; road_i < scene.obstacles_scene.num_moving_road_triangles; ++road_i) {
            const auto& road_tri = road_tris[road_i];
            if (!kart_gpu::obstacles::obs_moving_road_bounds_overlap_obb(road_bounds[road_i], road_box) ||
                !kart_gpu::obstacles::obs_triangle_intersects_obb(
                road_tri.a, road_tri.b, road_tri.c, road_box)) continue;
            const float nx = road_tri.normal[0], ny = road_tri.normal[1], nz = road_tri.normal[2];
            const float incident = dot3_xzy(nx, ny, nz, vx, vy, vz);
            if (!(incident < 0.0f)) continue;
            const float inx = fmul(nx, incident), iny = fmul(ny, incident), inz = fmul(nz, incident);
            const float lat_x = fsub(vx, inx), lat_y = fsub(vy, iny), lat_z = fsub(vz, inz);
            resp_hit = true;
            env_c = 0.0f;
            if ((ny > 0.6499999761581421f) || mr || hw) {
                const float rebound = fmul(0.699999988079071f,
                    fabsf(dot3_xzy(fwx, fwy, fwz, nx, ny, nz)));
                vx = fsub(lat_x, fmul(inx, rebound));
                vy = fsub(lat_y, fmul(iny, rebound));
                vz = fsub(lat_z, fmul(inz, rebound));
                b6c = length3_xzy(inx, iny, inz);
                float axis_x, axis_y, axis_z;
                cross3(nx, ny, nz, bx, by, bz, axis_x, axis_y, axis_z);
                ax = fsub(ax, fmul(dot3_xzy(axis_x, axis_y, axis_z, rx, ry, rz), 0.10000000149011612f));
                az = fsub(az, fmul(dot3_xzy(axis_x, axis_y, axis_z, fwx, fwy, fwz), 0.10000000149011612f));
            } else {
                low_hit = true;
                const uint32_t anchor_c = u32_from_f32(crash_a);
                const bool recent = (crash_a != 4294967295.0f) &&
                    (static_cast<uint32_t>(now_u - anchor_c) <= 2000u);
                if ((!locked_c) && (!recent)) {
                    crash_n = static_cast<float>((static_cast<int64_t>(crash_n) + 1LL) & 0xFFFFFFFFLL);
                    crash_a = static_cast<float>(now_u);
                }
                if (reset_flag) {
                    if (preserve == 0.0f) {
                        tail = false;
                        window = false;
                        elapsed = 0.0f;
                    } else {
                        marker_f = (pending > 0.0f);
                    }
                    pending = fmul(pending, charged ? 100.0f : preserve);
                }
                const float impact = length3_xzy(inx, iny, inz);
                if (impact > 10.0f) strong = true;
                hit_motion = true;
                strength = fmaxf(strength, impact);
                audio = fmaxf(audio, impact);
                const float slide_speed = length3_xzy(lat_x, lat_y, lat_z);
                const float lateral_recoil = fminf(fmul(1.5f, impact),
                    fmul(0.6000000238418579f, slide_speed));
                const float slide_x = (slide_speed > 0.0f) ? fdiv(lat_x, slide_speed) : 0.0f;
                const float slide_z = (slide_speed > 0.0f) ? fdiv(lat_z, slide_speed) : 0.0f;
                float rec_x = fsub(fmul(inx, -1.5f), fmul(slide_x, lateral_recoil));
                float rec_y = 0.0f;
                float rec_z = fsub(fmul(inz, -1.5f), fmul(slide_z, lateral_recoil));
                const float speed_sq = dot3_xzy(vx, vy, vz, vx, vy, vz);
                const float in_forward = st.fwd_in_f;
                const float in_steer = st.raw_steer_f;
                if ((speed_sq < 100.0f) && (!active_drift) && grounded &&
                    (in_forward == 1.0f) && ((in_steer == 1.0f) || (in_steer == -1.0f))) {
                    apply_low_speed_wall_unstuck(
                        nx, ny, nz, fwx, fwy, fwz, rx, ry, rz,
                        inx, iny, inz, impact, in_steer,
                        rec_x, rec_y, rec_z, ay, steer_gain);
                }
                vx = fadd(vx, rec_x);
                vy = fadd(vy, rec_y);
                vz = fadd(vz, rec_z);
                const float fc = dot3_xzy(nx, ny, nz, fwx, fwy, fwz);
                const float rc_d = dot3_xzy(nx, ny, nz, rx, ry, rz);
                const float half_impact = fabsf(fmul(dot3_xzy(nx, ny, nz, vx, vy, vz), 0.5f));
                const float impulse_scale = fminf(30.0f, fmaxf(1.0f, half_impact));
                const float yaw_a = fmul(fmul(fc, (rc_d <= 0.0f) ? 1.0f : -1.0f), impulse_scale);
                const float yaw_b = fmul(fmul(rc_d, (fc <= 0.0f) ? -1.0f : 1.0f), impulse_scale);
                const float wall_yaw = (fabsf(fmul(fc, 0.800000011920929f)) <= fabsf(rc_d)) ? yaw_a : yaw_b;
                if (fmul(wall_yaw, ay) <= 1.0f) ay = fadd(ay, wall_yaw);
            }
        }
    }

    // Stream each intersecting triangle once, deduplicating by deterministic cell order
    // against the bounded triangle index range without a local-memory hit cache.

    // B1/B2/V22.6: Zero div/mod cell loop (exact visit order & MAX_OBB_CELLS cap) +
    // conservative cell_min_y/max_y pre-culling (+-0.01m) + 128-bit float4 OBB vertex loads (0-ULP!)
    const float obb_y_lo_pad = fsub(b2, 0.01f);
    const float obb_y_hi_pad = fadd(b5, 0.01f);
    for (int32_t cy = oy0; cy <= oy1; ++cy) {
        const bool cy_ok = (cy >= scene.gy0) && (cy < scene.gy0 + scene.gh);
        const int32_t row_off = (cy - scene.gy0) * scene.gw;
        for (int32_t cx = ox0; cx <= ox1; ++cx) {
            if ((!cy_ok) || (cx < scene.gx0) || (cx >= scene.gx0 + scene.gw)) continue;
            const int32_t cell = row_off + (cx - scene.gx0);
            const float c_max_y = __ldg(&scene.cell_max_y[cell]);
            const float c_min_y = __ldg(&scene.cell_min_y[cell]);
            if ((c_max_y < obb_y_lo_pad) || (obb_y_hi_pad < c_min_y)) continue;
            const int32_t start = __ldg(&scene.grid_off[cell]);
            const int32_t end = __ldg(&scene.grid_off[cell + 1]);
            int32_t cnt = end - start;
            if (cnt > scene.cell_max) cnt = scene.cell_max;
            for (int32_t s = 0; s < cnt; ++s) {
                int32_t tri_i = __ldg(&scene.grid_items[start + s]);
                const float4 oa = __ldg(&scene.obb_tri_f4_0[tri_i]);  // {ax, ay, az, miny}
                const float4 ob = __ldg(&scene.obb_tri_f4_1[tri_i]);  // {bx, by, bz, maxy}
                if ((ob.w < b2) || (b5 < oa.w)) continue;
                const float4 oc = __ldg(&scene.obb_tri_f4_2[tri_i]);  // {cx, cy, cz, ny}

                const int32_t t3 = tri_i * 3;
                float tax = fsub(oa.x, bcx);
                float tay = fsub(oa.y, bcy);
                float taz = fsub(-oa.z, -bcz);
                float tbx = fsub(ob.x, bcx);
                float tby = fsub(ob.y, bcy);
                float tbz = fsub(-ob.z, -bcz);
                float tcx = fsub(oc.x, bcx);
                float tcy = fsub(oc.y, bcy);
                float tcz = fsub(-oc.z, -bcz);

                // B2: Hoist the 6 cheap OBB local-axis separation checks (vertical azp first -> axp -> ayp) before 9 edge-cross SAT axes (0-ULP!)
                float azp = obb_proj0(tax, taz, tay, bx, by, bz);
                float bzp = obb_proj0(tbx, tbz, tby, bx, by, bz);
                float czp = obb_proj0(tcx, tcz, tcy, bx, by, bz);
                if ((fminf(fminf(azp, bzp), czp) > hz) || ((-hz) > fmaxf(fmaxf(azp, bzp), czp))) continue;

                float axp = obb_proj0(tax, taz, tay, rx, ry, rz);
                float bxp = obb_proj0(tbx, tbz, tby, rx, ry, rz);
                float cxp = obb_proj0(tcx, tcz, tcy, rx, ry, rz);
                if ((fminf(fminf(axp, bxp), cxp) > hx) || ((-hx) > fmaxf(fmaxf(axp, bxp), cxp))) continue;

                float ayp = obb_proj1(tax, taz, tay, fwx, fwy, fwz);
                float byp = obb_proj1(tbx, tbz, tby, fwx, fwy, fwz);
                float cyp = obb_proj1(tcx, tcz, tcy, fwx, fwy, fwz);
                if ((fminf(fminf(ayp, byp), cyp) > hy) || ((-hy) > fmaxf(fmaxf(ayp, byp), cyp))) continue;

                float abx = fsub(bxp, axp), aby = fsub(byp, ayp), abz = fsub(bzp, azp);
                float bc_x = fsub(cxp, bxp), bc_y = fsub(cyp, byp), bc_z = fsub(czp, bzp);
                float cax = fsub(axp, cxp), cay = fsub(ayp, cyp), caz = fsub(azp, czp);

                bool sep =
                    obb_edge_x(aby, abz, ayp, azp, cyp, czp, hy, hz) ||
                    obb_edge_y(abx, abz, axp, azp, cxp, czp, hx, hz) ||
                    obb_edge_z(abx, aby, bxp, byp, cxp, cyp, hx, hy) ||
                    obb_edge_x(bc_y, bc_z, ayp, azp, cyp, czp, hy, hz) ||
                    obb_edge_y(bc_x, bc_z, axp, azp, cxp, czp, hx, hz) ||
                    obb_edge_z(bc_x, bc_y, axp, ayp, bxp, byp, hx, hy) ||
                    obb_edge_x(cay, caz, ayp, azp, byp, bzp, hy, hz) ||
                    obb_edge_y(cax, caz, axp, azp, bxp, bzp, hx, hz) ||
                    obb_edge_z(cax, cay, bxp, byp, cxp, cyp, hx, hy);
                if (sep) continue;

                float pnx = fsub(fmul(aby, bc_z), fmul(abz, bc_y));
                float pny = fsub(fmul(abz, bc_x), fmul(abx, bc_z));
                float pnz = fsub(fmul(abx, bc_y), fmul(aby, bc_x));
                float plane = -dot3_xyz(pnx, pny, pnz, axp, ayp, azp);
                float nrx = (pnx > 0.0f) ? -hx : hx;
                float nry = (pny > 0.0f) ? -hy : hy;
                float nrz = (pnz > 0.0f) ? -hz : hz;
                float front = fadd(dot3_xyz(pnx, pny, pnz, nrx, nry, nrz), plane);
                float back = fadd(dot3_xyz(pnx, pny, pnz, -nrx, -nry, -nrz), plane);
                if ((front > 0.0f) || !(back >= 0.0f)) continue;

                bool dup = false;
                for (int32_t prior_y = oy0; prior_y <= cy && !dup; ++prior_y) {
                    const int32_t prior_y_off = (prior_y - scene.gy0) * scene.gw;
                    const int32_t prior_x_end = (prior_y == cy) ? cx : ox1;
                    for (int32_t prior_x = ox0; prior_x <= prior_x_end && !dup; ++prior_x) {
                        if (prior_y < scene.gy0 || prior_y >= scene.gy0 + scene.gh ||
                            prior_x < scene.gx0 || prior_x >= scene.gx0 + scene.gw) continue;
                        const int32_t prior_cell = prior_y_off + (prior_x - scene.gx0);
                        const int32_t prior_start = __ldg(&scene.grid_off[prior_cell]);
                        const int32_t prior_end = __ldg(&scene.grid_off[prior_cell + 1]);
                        int32_t prior_cnt = prior_end - prior_start;
                        if (prior_cnt > scene.cell_max) prior_cnt = scene.cell_max;
                        const int32_t prior_s_end = (prior_y == cy && prior_x == cx)
                            ? s : prior_cnt;
                        for (int32_t prior_s = 0; prior_s < prior_s_end; ++prior_s) {
                            if (__ldg(&scene.grid_items[prior_start + prior_s]) == tri_i) { dup = true; break; }
                        }
                    }
                }
                if (dup) continue;

                // Stream unique hit immediately into exact collision response!
                float nx = __ldg(&scene.t_normal[t3 + 0]);
                float ny = __ldg(&scene.t_normal[t3 + 1]);
                float nz = __ldg(&scene.t_normal[t3 + 2]);
                float incident = dot3_xzy(nx, ny, nz, vx, vy, vz);
                if (!(incident < 0.0f)) continue;

                float inx = fmul(nx, incident);
                float iny = fmul(ny, incident);
                float inz = fmul(nz, incident);
                float lat_x = fsub(vx, inx);
                float lat_y = fsub(vy, iny);
                float lat_z = fsub(vz, inz);
                resp_hit = true;
                env_c = 0.0f;

                bool high = (ny > 0.6499999761581421f) || mr || hw;
                if (high) {
                    float rebound = fmul(0.699999988079071f, fabsf(dot3_xzy(fwx, fwy, fwz, nx, ny, nz)));
                    vx = fsub(lat_x, fmul(inx, rebound));
                    vy = fsub(lat_y, fmul(iny, rebound));
                    vz = fsub(lat_z, fmul(inz, rebound));
                    b6c = length3_xzy(inx, iny, inz);
                    float axis_x, axis_y, axis_z;
                    cross3(nx, ny, nz, bx, by, bz, axis_x, axis_y, axis_z);
                    ax = fsub(ax, fmul(dot3_xzy(axis_x, axis_y, axis_z, rx, ry, rz), 0.10000000149011612f));
                    az = fsub(az, fmul(dot3_xzy(axis_x, axis_y, axis_z, fwx, fwy, fwz), 0.10000000149011612f));
                } else {
                    low_hit = true;
                    uint32_t anchor_c = u32_from_f32(crash_a);
                    bool recent = (crash_a != 4294967295.0f) && (static_cast<uint32_t>(now_u - anchor_c) <= 2000u);
                    if ((!locked_c) && (!recent)) {
                        crash_n = static_cast<float>((static_cast<int64_t>(crash_n) + 1LL) & 0xFFFFFFFFLL);
                        crash_a = static_cast<float>(now_u);
                    }
                    if (reset_flag) {
                        if (preserve == 0.0f) {
                            tail = false;
                            window = false;
                            elapsed = 0.0f;
                        } else {
                            marker_f = (pending > 0.0f);
                        }
                        pending = fmul(pending, charged ? 100.0f : preserve);
                    }
                    float impact = length3_xzy(inx, iny, inz);
                    if (impact > 10.0f) strong = true;
                    hit_motion = true;
                    strength = fmaxf(strength, impact);
                    audio = fmaxf(audio, impact);

                    float slide_speed = length3_xzy(lat_x, lat_y, lat_z);
                    float lateral_recoil = fminf(fmul(1.5f, impact), fmul(0.6000000238418579f, slide_speed));
                    float slide_x = (slide_speed > 0.0f) ? fdiv(lat_x, slide_speed) : 0.0f;
                    float slide_z = (slide_speed > 0.0f) ? fdiv(lat_z, slide_speed) : 0.0f;
                    float rec_x = fsub(fmul(inx, -1.5f), fmul(slide_x, lateral_recoil));
                    float rec_y = 0.0f;
                    float rec_z = fsub(fmul(inz, -1.5f), fmul(slide_z, lateral_recoil));

                    float speed_sq = dot3_xzy(vx, vy, vz, vx, vy, vz);
                    const float in_forward = st.fwd_in_f;
                    const float in_steer = st.raw_steer_f;
                    if ((speed_sq < 100.0f) && (!active_drift) && grounded &&
                        (in_forward == 1.0f) && ((in_steer == 1.0f) || (in_steer == -1.0f))) {
                        apply_low_speed_wall_unstuck(
                            nx, ny, nz, fwx, fwy, fwz, rx, ry, rz,
                            inx, iny, inz, impact, in_steer,
                            rec_x, rec_y, rec_z, ay, steer_gain
                        );
                    }
                    vx = fadd(vx, rec_x);
                    vy = fadd(vy, rec_y);
                    vz = fadd(vz, rec_z);

                    float fc = dot3_xzy(nx, ny, nz, fwx, fwy, fwz);
                    float rc_d = dot3_xzy(nx, ny, nz, rx, ry, rz);
                    float half_impact = fabsf(fmul(dot3_xzy(nx, ny, nz, vx, vy, vz), 0.5f));
                    float impulse_scale = fminf(30.0f, fmaxf(1.0f, half_impact));
                    float yaw_a = fmul(fmul(fc, (rc_d <= 0.0f) ? 1.0f : -1.0f), impulse_scale);
                    float yaw_b = fmul(fmul(rc_d, (fc <= 0.0f) ? -1.0f : 1.0f), impulse_scale);
                    float wall_yaw = (fabsf(fmul(fc, 0.800000011920929f)) <= fabsf(rc_d)) ? yaw_a : yaw_b;
                    if (dot3_xzy(0.0f, wall_yaw, 0.0f, 0.0f, ay, 0.0f) <= 1.0f) {
                        ay = fadd(ay, wall_yaw);
                    }
                }
            }
        }
    }

    obstacle_obb_collision_hook<HAS_OBSTACLES>(
        e, scene, cfg, env, st,
        bcx, bcy, bcz, rx, ry, rz, fwx, fwy, fwz, bx, by, bz,
        vx, vy, vz, ax, ay, az, b6c, resp_hit, low_hit
    );

    // Supplemental wheel recovery rays (cast ONLY when 0 < contacts < 4!)
    if (grounded && (contacts > 0) && (contacts < 4)) {
        #pragma unroll
        for (int w = 0; w < 4; ++w) {
            if ((w_hit_mask & (1u << w)) == 0u) {
                float side_sign = ((w % 2) == 0) ? 1.0f : -1.0f;
                float ahead_sign = (w < 2) ? 1.0f : -1.0f;
                float rox = add_lo_f32(has_pos_lo, px64, px_f, fmul(fmul(fmul(rx, cfg.raw_half_w), side_sign), WIDTH_INSET_F32));
                float roy = add_lo_f32(has_pos_lo, py64, py_f, fmul(fmul(fmul(ry, cfg.raw_half_w), side_sign), WIDTH_INSET_F32));
                float roz = add_lo_f32(has_pos_lo, pz64, pz_f, fmul(fmul(fmul(rz, cfg.raw_half_w), side_sign), WIDTH_INSET_F32));
                rox = fadd(rox, fmul(fmul(fmul(fwx, cfg.raw_half_l), ahead_sign), WIDTH_INSET_F32));
                roy = fadd(roy, fmul(fmul(fmul(fwy, cfg.raw_half_l), ahead_sign), WIDTH_INSET_F32));
                roz = fadd(roz, fmul(fmul(fmul(fwz, cfg.raw_half_l), ahead_sign), WIDTH_INSET_F32));
                rox = fadd(rox, fmul(bx, ORIGIN_LIFT_F32));
                roy = fadd(fadd(roy, fmul(by, ORIGIN_LIFT_F32)), 1.0f);
                roz = fadd(roz, fmul(bz, ORIGIN_LIFT_F32));
                float rfr = INFINITY;
                int32_t rix = -1;
                query_ray_grid_t<HAS_OBSTACLES, false>(e, scene, env, rox, roy, roz, 0.0f, -2.0f, neg_zero, rfr, rix);
                if ((rfr < INFINITY) && (rix >= 0)) {
                    contacts += 1;
                }
            }
        }
        if (contacts == 4) {
            vy = fadd(vy, 0.18000000715255737f);
        }
    }

    // Slip road one-shot impulse
    if (one_shot && (surface_out == 4) && (b44 > 0.0f)) {
        float r2x = rx, r2y = fmul(rz, -1.0f), r2z = ry;
        float n2x = avg_nx, n2y = fmul(avg_nz, -1.0f), n2z = avg_ny;
        float tx_s = fsub(fmul(r2y, n2z), fmul(r2z, n2y));
        float ty_s = fsub(fmul(r2x, n2y), fmul(r2y, n2x));
        float tz_s = fmul(fsub(fmul(r2z, n2x), fmul(r2x, n2z)), -1.0f);
        float mag_s = length3_xzy(vx, vy, vz);
        vx = fadd(fmul(vx, 0.5f), fmul(fmul(tx_s, mag_s), 0.5f));
        vy = fadd(fmul(vy, 0.5f), fmul(fmul(ty_s, mag_s), 0.5f));
        vz = fadd(fmul(vz, 0.5f), fmul(fmul(tz_s, mag_s), 0.5f));
    }

    // Automatic stuck reset timers & wall/instant collision gauge anchors
    bool auto_r = get_fbit(st.f_bits, 30);
    if ((!resp_hit) || (!low_hit)) {
        st.n76_low_time = 0.0f;
    } else {
        float next_low = fadd(st.n76_low_time, dt);
        st.n76_low_time = next_low;
        if (next_low > 1.0f) auto_r = true;
    }
    if ((!resp_hit) || low_hit) {
        st.n77_high_time = 0.0f;
    } else {
        float next_high = fadd(st.n77_high_time, dt);
        st.n77_high_time = next_high;
        if (next_high > 1.0f) auto_r = true;
    }

    float wall_a = st.n15_wall_a;
    if ((w_cd_u32 != 0u) && (cached_kmh >= c[C_WALL_MIN_VEL]) &&
        (maximum_g != 1.0f) && (wall_a == 0.0f) && hit_motion) {
        if (now_u > static_cast<uint32_t>(u32_from_f32(refill_a) + w_cd_u32)) {
            refill_a = 0.0f;
            wall_a = static_cast<float>(now_u);
        }
    }

    const uint32_t inst_cd_u32 = u32_from_f32(c[C_INST_COOLDOWN]);
    float inst_a = st.n9_inst_a;
    float inst_cd_a = st.n10_inst_cd_a;
    if ((inst_cd_u32 != 0u) && (inst_cap > 0.0f) &&
        (cached_kmh >= c[C_INST_MIN_VEL]) && (inst_a == 0.0f) && hit_motion) {
        if (now_u > static_cast<uint32_t>(u32_from_f32(inst_cd_a) + inst_cd_u32)) {
            inst_cd_a = 0.0f;
            inst_a = static_cast<float>(now_u);
        }
    }

    float stored_vx = vx, stored_vy = vy, stored_vz = vz;
    if constexpr (HAS_OBSTACLES) if (scene.obstacles_scene.num_moving_road_triangles > 0) {
        stored_vx = fsub(vx, moving_surface_vx);
        stored_vy = fsub(vy, moving_surface_vy);
        stored_vz = fsub(vz, moving_surface_vz);
    } else {
        stored_vx = fsub(vx, 0.0f);
        stored_vy = fsub(vy, 0.0f);
        stored_vz = fsub(vz, 0.0f);
    }
    st.vx = stored_vx;
    st.vy = stored_vy;
    st.vz = stored_vz;
    st.n23_steer_env = env_c;
    st.n79_b6c = b6c;
    st.n59_strength = strength;
    st.n60_audio = audio;
    st.n61_steer_gain = steer_gain;
    st.n2_pending = pending;
    st.n1_gauge_elapsed = elapsed;
    set_fbit(st.f_bits, 9, tail);
    set_fbit(st.f_bits, 4, window);
    set_fbit(st.f_bits, 8, marker_f);
    set_fbit(st.f_bits, 26, strong);
    set_fbit(st.f_bits, 25, hit_motion);
    set_fbit(st.f_bits, 10, false);
    st.n16_crash_a = crash_a;
    st.n17_crash_n = crash_n;
    st.n13_refill_a = refill_a;
    st.n15_wall_a = wall_a;
    st.n9_inst_a = inst_a;
    st.n10_inst_cd_a = inst_cd_a;
    set_fbit(st.f_bits, 30, auto_r);

    // ------------------------------------------------------------------------
    // 11. live_orientation_kernel
    // ------------------------------------------------------------------------
    const float px_o = add_lo_f32(has_pos_lo, px64, px_f, fmul(vx, dt));
    const float py_o = add_lo_f32(has_pos_lo, py64, py_f, fmul(vy, dt));
    const float pz_o = add_lo_f32(has_pos_lo, pz64, pz_f, fmul(vz, dt));
    st.px = px_o;
    st.py = py_o;
    st.pz = pz_o;
    st.has_pos_lo = false;
    st.pos_lo_dirty = true;

    if (mode1) {
        ax = 0.0f;
        az = neg_zero;
    }
    st.ax = ax;
    st.ay = ay;
    st.az = az;
    obstacle_rail_motion_hook<HAS_OBSTACLES>(
        e, scene, cfg, env, st, false, -1, rail_pad_idx, road_pad_idx,
        vx_f, vy_f, vz_f, vx64, vy64, vz64, has_vel_lo,
        frx, fry, frz, tqx, tqy, tqz, rail_full, true, prev_px, prev_py, prev_pz);

    const bool free_o = free_latch || (st.n63_motion_mode == 6.0f);
    if (!rail_full) {
        float m00 = rx, m01 = -fwx, m02 = bx;
        float m10 = -rz, m11 = fwz, m12 = -bz;
        float m20 = ry, m21 = -fwy, m22 = by;
        float wx_o = ax, wy_o = -az, wz_o = ay;

        #pragma unroll
        for (int attempt = 0; attempt < 5; ++attempt) {
            float c00, c01, c02, c10, c11, c12, c20, c21, c22;
            q_integrate(m00, m01, m02, m10, m11, m12, m20, m21, m22, wx_o, wy_o, wz_o, dt,
                        c00, c01, c02, c10, c11, c12, c20, c21, c22);
            if (free_o || (c22 >= 0.5f) || (attempt == 4)) {
                m00 = c00; m01 = c01; m02 = c02;
                m10 = c10; m11 = c11; m12 = c12;
                m20 = c20; m21 = c21; m22 = c22;
                break;
            }
            if (attempt < 3) {
                ax = fmul(ax, 0.1f);
                az = fmul(az, 0.1f);
            } else {
                ax = 0.0f;
                az = neg_zero;
            }
            wx_o = ax;
            wy_o = -az;
            wz_o = ay;
        }

        st.ax = ax;
        st.ay = ay;
        st.az = az;
        st.rx = m00;
        st.ry = m20;
        st.rz = -m10;
        st.fx = -m01;
        st.fy = -m21;
        st.fz = m11;
        st.ux = m02;
        st.uy = m22;
        st.uz = -m12;
    }

    // ------------------------------------------------------------------------
    // 12. live_shock_kernel & 13. substep_drift_time_kernel
    // ------------------------------------------------------------------------
    st.n58_shock = fmaxf(st.n58_shock, b6c);
    if (st.act_active != 0) {
        bool drifting_dt = active_drift || (st.n30_drift_decay > 0.0f) || one_drift;
        if (drifting_dt) {
            st.drift_time = fadd(st.drift_time, PHYSICS_SUBSTEP_F32);
        } else {
            st.drift_time = 0.0f;
            st.drift_dir = 0;
        }
    }
}

}  // namespace kart_cuda
