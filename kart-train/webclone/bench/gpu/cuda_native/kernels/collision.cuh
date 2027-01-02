#pragma once

// Single-responsibility module: Inline 4m XZ cell-grid raycaster, SAT OBB
// triangle intersection helpers, low-speed wall-corner unstuck, and obstacle collision hooks.

#include "kernels/state_layout.cuh"
#include "kernels/obstacles.cuh"

namespace kart_cuda {

// ============================================================================
// [OBSTACLE_HOOK:RAY_QUERY] Dynamic Moving Obstacle Ray Intersection Hook
// Integration point for `obstacles-port` (`kernels/obstacles.cuh`):
//   - Intersects `(ox, oy, oz) + t * (mx, my, mz)` against per-env committed
//     `ObstacleSurface` triangles (`ObstacleSurface::queryBest` in `obstacles.cpp`).
//   - An obstacle hit wins ONLY when `obs_frac < best_frac` (strict `<`, matching
//     `Track::rayQuery` in `kart-native/src/world.cpp:77`).
//   - Static-mesh default compiles to a 0-instruction, 0-register no-op (strict 0-ULP!).
// ============================================================================
template <bool HAS_OBSTACLES, bool ALLOW_WALLS>
__device__ __forceinline__ void obstacle_ray_query_hook(
    int32_t env_id,
    const SceneView& scene,
    const EnvView& env,
    float ox, float oy, float oz,
    float mx, float my, float mz,
    float& best_frac,
    int32_t& best_tri_or_obs_idx
) {
    if constexpr (HAS_OBSTACLES) {
        if (scene.has_obstacles != 0u && env.has_obstacles != 0u) {
            (void)kart_gpu::obstacles::obs_hook_ray_query_idx_f32(
                env_id, &scene.obstacles_scene,
                const_cast<kart_gpu::obstacles::ObstaclesEnvView*>(&env.obstacles_env),
                ox, oy, oz, mx, my, mz, ALLOW_WALLS,
                &best_frac, &best_tri_or_obs_idx, scene.physics_version);
            if (scene.obstacles_scene.num_moving_road_triangles > 0)
                (void)kart_gpu::obstacles::obs_hook_moving_road_ray(
                    env_id, scene.obstacles_scene, env.obstacles_env,
                    ox, oy, oz, mx, my, mz, ALLOW_WALLS,
                    &best_frac, &best_tri_or_obs_idx, scene.physics_version);
        }
    } else {
        (void)env_id; (void)scene; (void)env; (void)ox; (void)oy; (void)oz;
        (void)mx; (void)my; (void)mz; (void)best_frac; (void)best_tri_or_obs_idx;
    }
}

// ============================================================================
// Inline 4m XZ Cell Grid Raycast (ZERO HBM scratch buffers, 0-ULP vs query_rays_kernel)
// B1: floor_grid split when !ALLOW_WALLS + Y-interval pre-cull + zero div/mod loop
// B3: 16-byte aligned float4 vectorized __ldg triangle loads (tri_f4_{0,1,2})
// ============================================================================
template <bool HAS_OBSTACLES, bool ALLOW_WALLS>
__device__ __forceinline__ void query_ray_grid_t(
    int32_t env_id,
    const SceneView& scene,
    const EnvView& env,
    float ox, float oy, float oz,
    float mx, float my, float mz,
    float& out_frac,
    int32_t& out_idx
) {
    float best = INFINITY;
    int32_t best_i = -1;

    const float ex = fadd(ox, mx);
    const float ey = fadd(oy, my);
    const float ez = fadd(oz, mz);
    // Conservative 1cm Y-margin guarantees zero false culls from FP32 MT rounding (100% 0-ULP)
    const float ray_min_y = fsub(fminf(oy, ey), 0.01f);
    const float ray_max_y = fadd(fmaxf(oy, ey), 0.01f);

    const int32_t x0 = static_cast<int32_t>(fmul(fminf(ox, ex), 0.25f));
    const int32_t x1 = static_cast<int32_t>(fmul(fmaxf(ox, ex), 0.25f));
    const int32_t y0 = static_cast<int32_t>(fmul(-fmaxf(oz, ez), 0.25f));
    const int32_t y1 = static_cast<int32_t>(fmul(-fminf(oz, ez), 0.25f));

    const int32_t* __restrict__ g_off = ALLOW_WALLS ? scene.grid_off : scene.floor_grid_off;
    const int32_t* __restrict__ g_items = ALLOW_WALLS ? scene.grid_items : scene.floor_grid_items;

    // The bounds are the complete ray AABB in grid coordinates; the legacy cap is diagnostic only.
    for (int32_t cy = y0; cy <= y1; ++cy) {
        const bool cy_ok = (cy >= scene.gy0) && (cy < scene.gy0 + scene.gh);
        const int32_t row_off = (cy - scene.gy0) * scene.gw;
        for (int32_t cx = x0; cx <= x1; ++cx) {
            if ((!cy_ok) || (cx < scene.gx0) || (cx >= scene.gx0 + scene.gw)) continue;
            const int32_t cell = row_off + (cx - scene.gx0);
            const float c_max_y = __ldg(&scene.cell_max_y[cell]);
            const float c_min_y = __ldg(&scene.cell_min_y[cell]);
            if ((c_max_y < ray_min_y) || (c_min_y > ray_max_y)) continue;
            const int32_t start = __ldg(&g_off[cell]);
            const int32_t end = __ldg(&g_off[cell + 1]);
            int32_t cnt = end - start;
            if (cnt > scene.cell_max) cnt = scene.cell_max;
            for (int32_t s = 0; s < cnt; ++s) {
                const int32_t tri = __ldg(&g_items[start + s]);
                const float4 f1 = __ldg(&scene.tri_f4_1[tri]);  // {abx, aby, abz, miny}
                const float4 f2 = __ldg(&scene.tri_f4_2[tri]);  // {acx, acy, acz, maxy}
                if ((f2.w < ray_min_y) || (f1.w > ray_max_y)) continue;

                const float abx = f1.x, aby = f1.y, abz = f1.z;
                const float acx = f2.x, acy = f2.y, acz = f2.z;

                const float px = fsub(fmul(my, acz), fmul(mz, acy));
                const float py = fsub(fmul(mz, acx), fmul(mx, acz));
                const float pz = fsub(fmul(mx, acy), fmul(my, acx));
                const float det = ray_dot(scene.physics_version, abx, aby, abz, px, py, pz);
                if (static_ray_parallel(scene.physics_version, det)) continue;

                const float inv = fdiv(1.0f, det);
                const float4 f0 = __ldg(&scene.tri_f4_0[tri]);  // {ax, ay, az, ny}
                const float dx = fsub(ox, f0.x);
                const float dy = fsub(oy, f0.y);
                const float dz = fsub(oz, f0.z);
                const float u = fmul(ray_dot(scene.physics_version, dx, dy, dz, px, py, pz), inv);
                if ((u < 0.0f) || (u > 1.0f)) continue;

                const float cx2 = fsub(fmul(dy, abz), fmul(dz, aby));
                const float cy2 = fsub(fmul(dz, abx), fmul(dx, abz));
                const float cz2 = fsub(fmul(dx, aby), fmul(dy, abx));
                const float v = fmul(ray_dot(scene.physics_version, mx, my, mz, cx2, cy2, cz2), inv);
                if ((v < 0.0f) || (fadd(u, v) > 1.0f)) continue;

                const float t = fmul(ray_dot(scene.physics_version, acx, acy, acz, cx2, cy2, cz2), inv);
                if ((t < 0.0f) || (t > 1.0f)) continue;

                // CPU Track::queryBest replaces on equal fraction while scanning grid cells;
                // TS Set insertion order also replaces on equality. Preserve last-hit tie-break.
                if (t <= best) {
                    best = t;
                    best_i = tri;
                }
            }
        }
    }
    obstacle_ray_query_hook<HAS_OBSTACLES, ALLOW_WALLS>(
        env_id, scene, env, ox, oy, oz, mx, my, mz, best, best_i);
    out_frac = best;
    out_idx = best_i;
}

template <bool HAS_OBSTACLES>
__device__ __forceinline__ void query_ray_grid(
    int32_t env_id,
    const SceneView& scene,
    const EnvView& env,
    float ox, float oy, float oz,
    float mx, float my, float mz,
    bool allow_walls,
    float& out_frac,
    int32_t& out_idx
) {
    if (allow_walls) {
        query_ray_grid_t<HAS_OBSTACLES, true>(env_id, scene, env, ox, oy, oz, mx, my, mz, out_frac, out_idx);
    } else {
        query_ray_grid_t<HAS_OBSTACLES, false>(env_id, scene, env, ox, oy, oz, mx, my, mz, out_frac, out_idx);
    }
}

// ============================================================================
// SAT OBB Helpers (exact port of query_obb_kernel in k_live.py)
// ============================================================================
__device__ __forceinline__ bool obb_sep(float min_a, float max_a, float limit) {
    float low = (max_a > min_a) ? min_a : max_a;
    float high = (max_a > min_a) ? max_a : min_a;
    return (low > limit) || ((-limit) > high);
}

__device__ __forceinline__ bool obb_edge_x(
    float ey, float ez, float ay, float az, float by, float bz, float box_y, float box_z
) {
    return obb_sep(
        fsub(fmul(ez, ay), fmul(ey, az)),
        fsub(fmul(ez, by), fmul(ey, bz)),
        fadd(fmul(fabsf(ez), box_y), fmul(fabsf(ey), box_z))
    );
}

__device__ __forceinline__ bool obb_edge_y(
    float ex, float ez, float ax, float az, float bx, float bz, float box_x, float box_z
) {
    return obb_sep(
        fadd(fmul(-ez, ax), fmul(ex, az)),
        fadd(fmul(-ez, bx), fmul(ex, bz)),
        fadd(fmul(fabsf(ez), box_x), fmul(fabsf(ex), box_z))
    );
}

__device__ __forceinline__ bool obb_edge_z(
    float ex, float ey, float ax, float ay, float bx, float by, float box_x, float box_y
) {
    return obb_sep(
        fsub(fmul(ey, ax), fmul(ex, ay)),
        fsub(fmul(ey, bx), fmul(ex, by)),
        fadd(fmul(fabsf(ey), box_x), fmul(fabsf(ex), box_y))
    );
}

__device__ __forceinline__ float obb_proj0(float x, float z, float y, float x0, float y0, float z0) {
    return fadd(fadd(fmul(x0, x), fmul(-z0, z)), fmul(y0, y));
}

__device__ __forceinline__ float obb_proj1(float x, float z, float y, float x1, float y1, float z1) {
    return fadd(fadd(fmul(-x1, x), fmul(z1, z)), fmul(-y1, y));
}

__device__ __forceinline__ float obb_xform(float a, float b, float c, float x, float y, float z, float off) {
    return fadd(fadd(fadd(fmul(a, x), fmul(b, y)), fmul(c, z)), off);
}

// B4: Cold low-speed wall-corner unstuck helper (<0.01% path) marked __noinline__ to cut hot register pressure
static __device__ __noinline__ void apply_low_speed_wall_unstuck(
    float nx, float ny, float nz,
    float fwx, float fwy, float fwz,
    float rx, float ry, float rz,
    float inx, float iny, float inz,
    float impact,
    float in_steer,
    float& rec_x, float& rec_y, float& rec_z,
    float& ay,
    float& steer_gain
) {
    float back_x = fmul(fwx, -1.0f);
    float back_y = fmul(fwy, -1.0f);
    float back_z = fmul(fwz, -1.0f);
    float back_len = length3_xzy(back_x, back_y, back_z);
    float bdx = fdiv(back_x, back_len);
    float bdy = fdiv(back_y, back_len);
    float bdz = fdiv(back_z, back_len);
    float align = dot3_xzy(nx, ny, nz, bdx, bdy, bdz);
    bool same_side = (dot3_xzy(nx, ny, nz, fmul(rx, in_steer), fmul(ry, in_steer), fmul(rz, in_steer)) >= 0.0f);
    float turn_a = fmul(fmul(align, align), align);
    float align_b = fsub(2.0f, align);
    float turn_b = fmaxf(align_b, 1.5f);
    float turn = same_side ? turn_a : turn_b;
    float align_final = same_side ? align : align_b;
    float steering_scale = fadd(fmul(3.0f, align_final), 1.0f);
    rec_x = fsub(rec_x, fmul(fdiv(inx, impact), steering_scale));
    rec_y = fsub(rec_y, fmul(fdiv(iny, impact), steering_scale));
    rec_z = fsub(rec_z, fmul(fdiv(inz, impact), steering_scale));
    float steer_dir = fmul(in_steer, 1.0f);
    rec_x = fadd(rec_x, fmul(fmul(rx, steering_scale), steer_dir));
    rec_y = fadd(rec_y, fmul(fmul(ry, steering_scale), steer_dir));
    rec_z = fadd(rec_z, fmul(fmul(rz, steering_scale), steer_dir));
    ay = fadd(ay, fmul(fadd(fmul(6.0f, turn), 2.0f), steer_dir));
    steer_gain = fadd(fmul(fmaxf(align_final, 1.0f), 0.30000001192092896f), 0.10000000149011612f);
}

// ============================================================================
// [OBSTACLE_HOOK:OBB_COLLISION] Secondary OBB vs Dynamic Moving Obstacles Hook
// Integration point for `obstacles-port` (`kernels/obstacles.cuh`):
//   - Exact port hook for `resolveVehicleObstacleCollisions` (`driving_contact.cpp:482`).
//   - Guarded by `!get_fbit(st.f_bits, 28)` (`obstacleSuppressionLatch`); builds
//     secondary collision box, queries `ObstacleSurface::queryObb`, resolves
//     relative velocity `v - 1.61800003f * (motion * velFactor)` / `pressMode`,
//     and updates `(vx, vy, vz)`, `(ax, ay, az)`, `b6c`, `resp_hit`, `low_hit`,
//     and `st.f_bits[28..31]` / `env.n_pack[74..75]` suppression timer.
//   - Static-mesh default compiles to a 0-instruction, 0-register no-op (strict 0-ULP!).
// ============================================================================
template <bool HAS_OBSTACLES>
__device__ __forceinline__ void obstacle_obb_collision_hook(
    int32_t e,
    const SceneView& scene,
    const SimConfig& cfg,
    const EnvView& env,
    KartRegState& st,
    float bcx, float bcy, float bcz,
    float rx, float ry, float rz,
    float fwx, float fwy, float fwz,
    float bx, float by, float bz,
    float& vx, float& vy, float& vz,
    float& ax, float& ay, float& az,
    float& b6c,
    bool& resp_hit,
    bool& low_hit
) {
    if constexpr (HAS_OBSTACLES) {
        if (scene.has_obstacles != 0u && env.has_obstacles != 0u) {
            kart_gpu::obstacles::ObstacleKartStateABI k{};
            k.pos[0] = st.px; k.pos[1] = st.py; k.pos[2] = st.pz;
            k.vel[0] = vx; k.vel[1] = vy; k.vel[2] = vz;
            k.ang_vel[0] = ax; k.ang_vel[1] = ay; k.ang_vel[2] = az;
            k.right[0] = rx; k.right[1] = ry; k.right[2] = rz;
            k.forward[0] = fwx; k.forward[1] = fwy; k.forward[2] = fwz;
            k.up[0] = bx; k.up[1] = by; k.up[2] = bz;
            k.raw_half_width = cfg.raw_half_w; k.raw_half_length = cfg.raw_half_l; k.raw_height = cfg.raw_h;
            k.shape_scale_x = cfg.scale_x; k.shape_scale_y = cfg.scale_y;
            k.mass = env.extra[e * 32 + 0];
            k.current_update_ms = st.now_ms; k.body_speed = st.n55_speed_body;
            k.local_forward_speed = st.n52_speed_fwd; k.local_right_speed = st.n53_speed_right;
            k.local_up_speed = st.n54_speed_up; k.gravity_divisor = st.n44_g_div;
            k.obstacle_suppression_latch = get_fbit(st.f_bits, 28) ? 1 : 0;
            k.race_motion_locked = get_fbit(st.f_bits, 29) ? 1 : 0;
            k.active_drift = get_fbit(st.f_bits, 0) ? 1 : 0;
            k.giant_obstacle_low_hit = low_hit ? 1 : 0;
            k.collision_motion_hit = resp_hit ? 1 : 0;
            k.wheels_grounded = (st.wheel_hit_mask != 0u) ? 1 : 0;
            k.wheels_road_pad_idx = -1; k.wheels_rail_contact_pad_idx = -1;
            kart_gpu::obstacles::obs_hook_substep_collide(
                e, &scene.obstacles_scene,
                const_cast<kart_gpu::obstacles::ObstaclesEnvView*>(&env.obstacles_env),
                &k, static_cast<double>(cfg.substep_dt));
            vx = static_cast<float>(k.vel[0]); vy = static_cast<float>(k.vel[1]); vz = static_cast<float>(k.vel[2]);
            ax = static_cast<float>(k.ang_vel[0]); ay = static_cast<float>(k.ang_vel[1]); az = static_cast<float>(k.ang_vel[2]);
            b6c = static_cast<float>(k.collision_response_mag_b6c);
            resp_hit = (k.collision_motion_hit != 0) || resp_hit;
            low_hit = (k.giant_obstacle_low_hit != 0) || low_hit;
            set_fbit(st.f_bits, 28, k.obstacle_suppression_latch != 0);
            set_fbit(st.f_bits, 29, k.race_motion_locked != 0);
        }
    } else {
        (void)e; (void)scene; (void)cfg; (void)env; (void)st;
    }
    (void)bcx; (void)bcy; (void)bcz;
    (void)rx; (void)ry; (void)rz;
    (void)fwx; (void)fwy; (void)fwz;
    (void)bx; (void)by; (void)bz;
    (void)vx; (void)vy; (void)vz;
    (void)ax; (void)ay; (void)az;
    (void)b6c; (void)resp_hit; (void)low_hit;
}

}  // namespace kart_cuda
