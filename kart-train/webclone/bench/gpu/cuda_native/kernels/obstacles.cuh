#pragma once
// ============================================================================
// obstacles.cuh — Strict 0-ULP IEEE-754 Dual `__host__ __device__` Port of
// Dynamic Obstacles, Crushers, Boost/Jump Pads, 3D Rails & Dynamic Triggers.
//
// Ported operation-for-operation from:
//   - kart-native/src/obstacles.cpp & obstacles.h
//   - kart-native/src/jsmath.h (V8 fdlibm sin/cos, ToUint32/ToInt32, fround)
//   - kart-native/src/driving_contact.cpp (ray/OBB, obstacle & event response)
//   - kart-native/src/driving_state.cpp (suppression, visual/event scale, rails)
//   - kart-native/src/driving_tires.cpp (road pad consumers, rail orientation)
//   - kart-native/src/world.cpp (ray tie-break, route projection & rail landing)
//
// ZERO FMA CONTRACTION:
//   Every binary32 and binary64 arithmetic step uses explicit IEEE-754
//   round-to-nearest-even intrinsics (`__fadd_rn`, `__fsub_rn`, `__fmul_rn`,
//   `__fdiv_rn`, `__fsqrt_rn`, `__dadd_rn`, `__dsub_rn`, `__dmul_rn`,
//   `__ddiv_rn`, `__dsqrt_rn`) under CUDA, and `FP_CONTRACT OFF` on host C++.
//
// ============================================================================
// EXACT 3-LINE MEGAKERNEL INTEGRATION HOOKS (aligned 1-to-1 with `cuda-split`
// `kernels/collision.cuh` & `kernels/physics_step.cuh` `[OBSTACLE_HOOK:*]`):
//
//   // [1] In `collision.cuh::obstacle_ray_query_hook<ALLOW_WALLS>` (encodes obs hit as `-(obs_idx + 2)`):
//   kart_gpu::obstacles::obs_hook_ray_query_idx_f32(
//       env_id, obs_scene, obs_env, ox, oy, oz, mx, my, mz, ALLOW_WALLS, &best_frac, &best_tri_or_obs_idx);
//
//   // [2] In `collision.cuh::obstacle_obb_collision_hook` (after primary track SAT OBB):
//   kart_gpu::obstacles::obs_hook_substep_collide(
//       e, obs_scene, obs_env, &kart_obs_state, static_cast<double>(cfg.substep_dt));
//
//   // [3] In `physics_step.cuh::obstacle_after_frame_hook` (at end of 8ms / 16ms tick):
//   kart_gpu::obstacles::obs_hook_tick_advance_f32(
//       e, obs_scene, obs_env, static_cast<double>(st.now_ms), st.px, st.py, st.pz);
//
//   (Plus `obs_hook_env_reset(e, obs_scene, obs_env, reset_phase_ms)` on reset/rescue,
//    `obs_before_step(e, *obs_env)` in `obstacle_before_frame_hook`, and
//    `obs_enter_vehicle_rail_mode` / `obs_apply_vehicle_rail_dynamics` in `obstacle_rail_motion_hook`.)
// ============================================================================

#if !defined(__CUDACC__)
#pragma STDC FP_CONTRACT OFF
#endif

#include "obstacles_abi.h"

#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>

#ifdef __CUDACC__
#define KART_OBS_HD __host__ __device__
#define KART_OBS_INLINE inline
#define KART_OBS_NOINLINE __noinline__ inline
#else
#define KART_OBS_HD
#if defined(_MSC_VER)
#define KART_OBS_INLINE __forceinline
#elif defined(__GNUC__) || defined(__clang__)
#define KART_OBS_INLINE inline __attribute__((always_inline))
#else
#define KART_OBS_INLINE inline
#endif
#define KART_OBS_NOINLINE inline
#endif

namespace kart_gpu { namespace obstacles {
KART_OBS_HD KART_OBS_INLINE double obs_f32(double x);

KART_OBS_HD KART_OBS_INLINE bool obs_warp_blocks_driving(const KartWarpRuntimeState& s) {
  return s.active != 0 && s.phase >= 1 && s.phase <= 4;
}
KART_OBS_HD KART_OBS_INLINE void obs_warp_enter(
    const ObstaclesSceneView& scene, KartWarpRuntimeState& s, int32_t section) {
  if (scene.has_warpnext == 0 || s.active != 0 || section < 0 ||
      section >= scene.num_rail_sections) return;
  const KartWarpSectionTarget& d = scene.warp_sections[section];
  if (d.dest_section < 0) return;
  s.active = 1; s.phase = scene.warp_config->in_type == 1 ? 6 : 1;
  s.elapsed_ms = 0.0f; s.dest_section = d.dest_section;
  for (int i = 0; i < 3; ++i) { s.dest_pos[i] = d.position[i]; s.dest_fwd[i] = d.forward[i]; s.dest_up[i] = d.up[i]; }
  s.blocks_driving = s.phase >= 1 && s.phase <= 4;
  s.warp_presentation_active = s.phase != 6;
  s.warp_press_protected = s.phase != 6;
  s.pending_rail_landing = 0;
}
KART_OBS_HD KART_OBS_INLINE void obs_warp_teleport(
    const ObstaclesSceneView& scene, KartWarpRuntimeState& s,
    RailEnvStateABI& rail, ObstacleKartStateABI& kart, bool clear_motion) {
  if (scene.has_warpnext == 0 || s.active == 0) return;
  for (int i = 0; i < 3; ++i) { kart.pos[i] = obs_f32(s.dest_pos[i]); kart.forward[i] = obs_f32(s.dest_fwd[i]); kart.up[i] = obs_f32(s.dest_up[i]); }
  if (clear_motion) {
    for (int i = 0; i < 3; ++i) { kart.vel[i] = 0.0; kart.ang_vel[i] = 0.0; }
    if (s.dest_section >= 0 && s.dest_section < scene.num_rail_sections) {
      rail.route_section = s.dest_section; rail.route_distance = 0.0;
    }
    s.pending_rail_landing = 0;
  } else s.pending_rail_landing = 1;
}
KART_OBS_HD KART_OBS_INLINE bool obs_complete_warp_next_rail_landing(
    const ObstaclesSceneView& scene, KartWarpRuntimeState& s, RailEnvStateABI& rail) {
  if (scene.has_warpnext == 0 || s.pending_rail_landing == 0 || s.dest_section < 0 ||
      s.dest_section >= scene.num_rail_sections) return false;
  const RailSectionABI& target = scene.rail_sections[s.dest_section];
  if (target.surface_includes_rail == 0) return false;
  s.pending_rail_landing = 0; rail.route_section = s.dest_section; rail.route_distance = 0.0;
  return true;
}
}}

namespace kart_gpu {
namespace obstacles {


// ============================================================================
// Section 1: Strict IEEE-754 Single-Rounding Math & V8 fdlibm Primitives
// ============================================================================

KART_OBS_HD KART_OBS_INLINE float obs_fadd_rn(float a, float b) {
#if defined(__CUDA_ARCH__)
  return __fadd_rn(a, b);
#else
  volatile float r = a + b;
  return r;
#endif
}

KART_OBS_HD KART_OBS_INLINE float obs_fsub_rn(float a, float b) {
#if defined(__CUDA_ARCH__)
  return __fsub_rn(a, b);
#else
  volatile float r = a - b;
  return r;
#endif
}

KART_OBS_HD KART_OBS_INLINE float obs_fmul_rn(float a, float b) {
#if defined(__CUDA_ARCH__)
  return __fmul_rn(a, b);
#else
  volatile float r = a * b;
  return r;
#endif
}

KART_OBS_HD KART_OBS_INLINE float obs_fdiv_rn(float a, float b) {
#if defined(__CUDA_ARCH__)
  return __fdiv_rn(a, b);
#else
  volatile float r = a / b;
  return r;
#endif
}

KART_OBS_HD KART_OBS_INLINE float obs_fsqrt_rn(float a) {
#if defined(__CUDA_ARCH__)
  return __fsqrt_rn(a);
#else
  volatile float r = std::sqrt(a);
  return r;
#endif
}

KART_OBS_HD KART_OBS_INLINE double obs_dadd_rn(double a, double b) {
#if defined(__CUDA_ARCH__)
  return __dadd_rn(a, b);
#else
  volatile double r = a + b;
  return r;
#endif
}

KART_OBS_HD KART_OBS_INLINE double obs_dsub_rn(double a, double b) {
#if defined(__CUDA_ARCH__)
  return __dsub_rn(a, b);
#else
  volatile double r = a - b;
  return r;
#endif
}

KART_OBS_HD KART_OBS_INLINE double obs_dmul_rn(double a, double b) {
#if defined(__CUDA_ARCH__)
  return __dmul_rn(a, b);
#else
  volatile double r = a * b;
  return r;
#endif
}

KART_OBS_HD KART_OBS_INLINE double obs_ddiv_rn(double a, double b) {
#if defined(__CUDA_ARCH__)
  return __ddiv_rn(a, b);
#else
  volatile double r = a / b;
  return r;
#endif
}

KART_OBS_HD KART_OBS_INLINE double obs_dsqrt_rn(double a) {
#if defined(__CUDA_ARCH__)
  return __dsqrt_rn(a);
#else
  volatile double r = std::sqrt(a);
  return r;
#endif
}

// Exact JS `Math.fround(x)`: binary64 -> binary32 round-to-nearest-even -> binary64.
KART_OBS_HD KART_OBS_INLINE float obs_to_f32(double x) {
#if defined(__CUDA_ARCH__)
  return __double2float_rn(x);
#else
  volatile float f = static_cast<float>(x);
  return f;
#endif
}

KART_OBS_HD KART_OBS_INLINE double obs_f32(double x) {
  return static_cast<double>(obs_to_f32(x));
}

// Binary32 operations taking/returning `double` (exact for binary32-valued doubles).
KART_OBS_HD KART_OBS_INLINE double obs_f32_add(double a, double b) {
  return static_cast<double>(obs_fadd_rn(obs_to_f32(a), obs_to_f32(b)));
}
KART_OBS_HD KART_OBS_INLINE double obs_f32_sub(double a, double b) {
  return static_cast<double>(obs_fsub_rn(obs_to_f32(a), obs_to_f32(b)));
}
KART_OBS_HD KART_OBS_INLINE double obs_f32_mul(double a, double b) {
  return static_cast<double>(obs_fmul_rn(obs_to_f32(a), obs_to_f32(b)));
}
KART_OBS_HD KART_OBS_INLINE double obs_f32_div(double a, double b) {
  return static_cast<double>(obs_fdiv_rn(obs_to_f32(a), obs_to_f32(b)));
}
KART_OBS_HD KART_OBS_INLINE double obs_f32_sqrt(double a) {
  return static_cast<double>(obs_fsqrt_rn(obs_to_f32(a)));
}

// Mixed binary64-then-fround helpers for inputs that may carry >24-bit mantissas
// (e.g. 4x4 node world matrix entries, PRS frequency/span, key ratios).
KART_OBS_HD KART_OBS_INLINE double obs_d2f_add(double a, double b) {
  return obs_f32(obs_dadd_rn(a, b));
}
KART_OBS_HD KART_OBS_INLINE double obs_d2f_sub(double a, double b) {
  return obs_f32(obs_dsub_rn(a, b));
}
KART_OBS_HD KART_OBS_INLINE double obs_d2f_mul(double a, double b) {
  return obs_f32(obs_dmul_rn(a, b));
}
KART_OBS_HD KART_OBS_INLINE double obs_d2f_div(double a, double b) {
  return obs_f32(obs_ddiv_rn(a, b));
}

KART_OBS_HD KART_OBS_INLINE uint64_t obs_bits_of(double x) {
#if defined(__CUDA_ARCH__)
  return static_cast<uint64_t>(__double_as_longlong(x));
#else
  uint64_t b = 0;
  std::memcpy(&b, &x, sizeof(double));
  return b;
#endif
}

KART_OBS_HD KART_OBS_INLINE double obs_from_bits(uint64_t b) {
#if defined(__CUDA_ARCH__)
  return __longlong_as_double(static_cast<long long>(b));
#else
  double x = 0.0;
  std::memcpy(&x, &b, sizeof(double));
  return x;
#endif
}

KART_OBS_HD KART_OBS_INLINE uint32_t obs_float_word(double value) {
  const float single = obs_to_f32(value);
#if defined(__CUDA_ARCH__)
  return static_cast<uint32_t>(__float_as_int(single));
#else
  uint32_t bits = 0;
  std::memcpy(&bits, &single, sizeof(float));
  return bits;
#endif
}

KART_OBS_HD KART_OBS_INLINE double obs_float_from_bits(uint32_t bits) {
#if defined(__CUDA_ARCH__)
  return static_cast<double>(__int_as_float(static_cast<int>(bits)));
#else
  float v = 0.0f;
  std::memcpy(&v, &bits, sizeof(float));
  return static_cast<double>(v);
#endif
}

KART_OBS_HD KART_OBS_INLINE int32_t obs_high_word(double x) {
  return static_cast<int32_t>(obs_bits_of(x) >> 32);
}
KART_OBS_HD KART_OBS_INLINE uint32_t obs_low_word(double x) {
  return static_cast<uint32_t>(obs_bits_of(x));
}
KART_OBS_HD KART_OBS_INLINE double obs_with_words(int32_t hi, uint32_t lo) {
  return obs_from_bits((static_cast<uint64_t>(static_cast<uint32_t>(hi)) << 32) | lo);
}

KART_OBS_HD KART_OBS_INLINE bool obs_isnan(double x) { return x != x; }
KART_OBS_HD KART_OBS_INLINE bool obs_isfinite(double x) {
  return (obs_bits_of(x) & 0x7ff0000000000000ull) != 0x7ff0000000000000ull;
}
KART_OBS_HD KART_OBS_INLINE bool obs_signbit(double x) {
  return (obs_bits_of(x) >> 63) != 0;
}
KART_OBS_HD KART_OBS_INLINE double obs_infinity() {
  return obs_from_bits(0x7ff0000000000000ull);
}
KART_OBS_HD KART_OBS_INLINE double obs_qnan() {
  return obs_from_bits(0x7ff8000000000000ull);
}

KART_OBS_HD KART_OBS_INLINE double obs_abs(double x) { return std::fabs(x); }
KART_OBS_HD KART_OBS_INLINE double obs_floor(double x) { return std::floor(x); }
KART_OBS_HD KART_OBS_INLINE double obs_trunc(double x) { return std::trunc(x); }
KART_OBS_HD KART_OBS_INLINE double obs_mod(double a, double b) { return std::fmod(a, b); }

// JS Math.max / Math.min (NaN propagates, +0.0 > -0.0).
KART_OBS_HD KART_OBS_INLINE double obs_max(double a, double b) {
  if (obs_isnan(a) || obs_isnan(b)) return obs_qnan();
  if (a > b) return a;
  if (b > a) return b;
  if (a == 0.0 && b == 0.0) return obs_signbit(a) ? b : a;
  return a;
}
KART_OBS_HD KART_OBS_INLINE double obs_min(double a, double b) {
  if (obs_isnan(a) || obs_isnan(b)) return obs_qnan();
  if (a < b) return a;
  if (b < a) return b;
  if (a == 0.0 && b == 0.0) return obs_signbit(a) ? a : b;
  return a;
}
KART_OBS_HD KART_OBS_INLINE double obs_max3(double a, double b, double c) {
  return obs_max(obs_max(a, b), c);
}
KART_OBS_HD KART_OBS_INLINE double obs_min3(double a, double b, double c) {
  return obs_min(obs_min(a, b), c);
}

// ECMAScript ToUint32 / ToInt32 (`jsmath.h:66-73`).
KART_OBS_HD KART_OBS_INLINE uint32_t obs_to_uint32(double x) {
  if (!obs_isfinite(x)) return 0u;
  const double t = obs_trunc(x);
  double m = obs_mod(t, 4294967296.0);
  if (m < 0.0) m = obs_dadd_rn(m, 4294967296.0);
  return static_cast<uint32_t>(m);
}
KART_OBS_HD KART_OBS_INLINE int32_t obs_to_int32(double x) {
  return static_cast<int32_t>(obs_to_uint32(x));
}

// V8 fdlibm `Math.sin` / `Math.cos` (`jsmath.h:100-302` with `KART_MATH_FMA == 0`:
// strictly unfused `obs_dadd_rn(obs_dmul_rn(a, b), c)` matching x86-64 Node/Chrome & CUDA `--fmad=false`).
namespace detail {

KART_OBS_HD KART_OBS_INLINE double obs_madd_nofma(double a, double b, double c) {
  return obs_dadd_rn(obs_dmul_rn(a, b), c);
}

KART_OBS_HD KART_OBS_INLINE double obs_kernel_sin(double x, double y, int iy) {
  const double half = 5.00000000000000000000e-01;
  const double S1 = -1.66666666666666324348e-01;
  const double S2 = 8.33333333332248946124e-03;
  const double S3 = -1.98412698298579493134e-04;
  const double S4 = 2.75573137070700676789e-06;
  const double S5 = -2.50507602534068634195e-08;
  const double S6 = 1.58969099521155010221e-10;
  const int32_t ix = obs_high_word(x) & 0x7fffffff;
  if (ix < 0x3e400000) {
    if (static_cast<int>(x) == 0) return x;
  }
  const double z = obs_dmul_rn(x, x);
  const double v = obs_dmul_rn(z, x);
  const double r = obs_madd_nofma(
      z, obs_madd_nofma(z, obs_madd_nofma(z, obs_madd_nofma(z, S6, S5), S4), S3), S2);
  if (iy == 0) return obs_madd_nofma(v, obs_madd_nofma(z, r, S1), x);
  const double inner = obs_madd_nofma(half, y, -obs_dmul_rn(v, r));
  const double middle = obs_madd_nofma(z, inner, -y);
  return obs_dsub_rn(x, obs_madd_nofma(-v, S1, middle));
}

KART_OBS_HD KART_OBS_INLINE double obs_kernel_cos(double x, double y) {
  const double one = 1.0;
  const double C1 = 4.16666666666666019037e-02;
  const double C2 = -1.38888888888741095749e-03;
  const double C3 = 2.48015872894767294178e-05;
  const double C4 = -2.75573143513906633035e-07;
  const double C5 = 2.08757232129817482790e-09;
  const double C6 = -1.13596475577881948265e-11;
  const int32_t ix = obs_high_word(x) & 0x7fffffff;
  if (ix < 0x3e400000) {
    if (static_cast<int>(x) == 0) return one;
  }
  const double z = obs_dmul_rn(x, x);
  const double r = obs_dmul_rn(
      z, obs_madd_nofma(
             z, obs_madd_nofma(z, obs_madd_nofma(z, obs_madd_nofma(z, obs_madd_nofma(z, C6, C5), C4), C3), C2),
             C1));
  if (ix < 0x3FD33333) {
    return obs_dsub_rn(one, obs_madd_nofma(0.5, z, -obs_madd_nofma(z, r, -obs_dmul_rn(x, y))));
  }
  const double qx = (ix > 0x3fe90000) ? 0.28125 : obs_with_words(ix - 0x00200000, 0u);
  const double iz = obs_madd_nofma(0.5, z, -qx);
  const double a = obs_dsub_rn(one, qx);
  return obs_dsub_rn(a, obs_dsub_rn(iz, obs_madd_nofma(z, r, -obs_dmul_rn(x, y))));
}

KART_OBS_HD KART_OBS_INLINE int32_t obs_npio2_hw(int idx) {
  switch (idx) {
    case 0: return 0x3FF921FB;
    case 1: return 0x400921FB;
    case 2: return 0x4012D97C;
    case 3: return 0x401921FB;
    case 4: return 0x401F6A7A;
    case 5: return 0x4022D97C;
    case 6: return 0x4025FDBB;
    case 7: return 0x402921FB;
    case 8: return 0x402C463A;
    case 9: return 0x402F6A7A;
    case 10: return 0x4031475C;
    case 11: return 0x4032D97C;
    case 12: return 0x40346B9C;
    case 13: return 0x4035FDBB;
    case 14: return 0x40378FDB;
    case 15: return 0x403921FB;
    case 16: return 0x403AB41B;
    case 17: return 0x403C463A;
    case 18: return 0x403DD85A;
    case 19: return 0x403F6A7A;
    case 20: return 0x40407E4C;
    case 21: return 0x4041475C;
    case 22: return 0x4042106C;
    case 23: return 0x4042D97C;
    case 24: return 0x4043A28C;
    case 25: return 0x40446B9C;
    case 26: return 0x404534AC;
    case 27: return 0x4045FDBB;
    case 28: return 0x4046C6CB;
    case 29: return 0x40478FDB;
    case 30: return 0x404858EB;
    default: return 0x404921FB;
  }
}

KART_OBS_HD KART_OBS_NOINLINE int obs_rem_pio2(double x, double& y0, double& y1) {
  const double half = 0.5;
  const double invpio2 = 6.36619772367581382433e-01;
  const double pio2_1 = 1.57079632673412561417e+00;
  const double pio2_1t = 6.07710050650619224932e-11;
  const double pio2_2 = 6.07710050630396597660e-11;
  const double pio2_2t = 2.02226624879595063154e-21;
  const double pio2_3 = 2.02226624871116645580e-21;
  const double pio2_3t = 8.47842766036889956997e-32;
  int32_t hx = obs_high_word(x);
  int32_t ix = hx & 0x7fffffff;
  if (ix > 0x413921fb) {
    x = obs_mod(x, 6.28318530717958647692);
    hx = obs_high_word(x);
    ix = hx & 0x7fffffff;
  }
  if (ix <= 0x3fe921fb) {
    y0 = x;
    y1 = 0.0;
    return 0;
  }
  if (ix < 0x4002d97c) {
    if (hx > 0) {
      double z = obs_dsub_rn(x, pio2_1);
      if (ix != 0x3ff921fb) {
        y0 = obs_dsub_rn(z, pio2_1t);
        y1 = obs_dsub_rn(obs_dsub_rn(z, y0), pio2_1t);
      } else {
        z = obs_dsub_rn(z, pio2_2);
        y0 = obs_dsub_rn(z, pio2_2t);
        y1 = obs_dsub_rn(obs_dsub_rn(z, y0), pio2_2t);
      }
      return 1;
    }
    double z = obs_dadd_rn(x, pio2_1);
    if (ix != 0x3ff921fb) {
      y0 = obs_dadd_rn(z, pio2_1t);
      y1 = obs_dadd_rn(obs_dsub_rn(z, y0), pio2_1t);
    } else {
      z = obs_dadd_rn(z, pio2_2);
      y0 = obs_dadd_rn(z, pio2_2t);
      y1 = obs_dadd_rn(obs_dsub_rn(z, y0), pio2_2t);
    }
    return -1;
  }
  double t = obs_abs(x);
  const int n = static_cast<int>(obs_madd_nofma(t, invpio2, half));
  const double fn = static_cast<double>(n);
  double r = obs_madd_nofma(-fn, pio2_1, t);
  double w = obs_dmul_rn(fn, pio2_1t);
  if (n < 32 && ix != obs_npio2_hw(n - 1)) {
    y0 = obs_dsub_rn(r, w);
  } else {
    const int j = ix >> 20;
    y0 = obs_dsub_rn(r, w);
    int i = j - ((obs_high_word(y0) >> 20) & 0x7ff);
    if (i > 16) {
      t = r;
      w = obs_dmul_rn(fn, pio2_2);
      r = obs_dsub_rn(t, w);
      w = obs_madd_nofma(fn, pio2_2t, -obs_dsub_rn(obs_dsub_rn(t, r), w));
      y0 = obs_dsub_rn(r, w);
      i = j - ((obs_high_word(y0) >> 20) & 0x7ff);
      if (i > 49) {
        t = r;
        w = obs_dmul_rn(fn, pio2_3);
        r = obs_dsub_rn(t, w);
        w = obs_madd_nofma(fn, pio2_3t, -obs_dsub_rn(obs_dsub_rn(t, r), w));
        y0 = obs_dsub_rn(r, w);
      }
    }
  }
  y1 = obs_dsub_rn(obs_dsub_rn(r, y0), w);
  if (hx < 0) {
    y0 = -y0;
    y1 = -y1;
    return -n;
  }
  return n;
}

}  // namespace detail

KART_OBS_HD KART_OBS_NOINLINE double obs_js_sin(double x) {
  const int32_t ix = obs_high_word(x) & 0x7fffffff;
  if (ix <= 0x3fe921fb) return detail::obs_kernel_sin(x, 0.0, 0);
  if (ix >= 0x7ff00000) return obs_dsub_rn(x, x);
  double y0 = 0.0, y1 = 0.0;
  const int n = detail::obs_rem_pio2(x, y0, y1);
  switch (n & 3) {
    case 0: return detail::obs_kernel_sin(y0, y1, 1);
    case 1: return detail::obs_kernel_cos(y0, y1);
    case 2: return -detail::obs_kernel_sin(y0, y1, 1);
    default: return -detail::obs_kernel_cos(y0, y1);
  }
}

KART_OBS_HD KART_OBS_NOINLINE double obs_js_cos(double x) {
  const int32_t ix = obs_high_word(x) & 0x7fffffff;
  if (ix <= 0x3fe921fb) return detail::obs_kernel_cos(x, 0.0);
  if (ix >= 0x7ff00000) return obs_dsub_rn(x, x);
  double y0 = 0.0, y1 = 0.0;
  const int n = detail::obs_rem_pio2(x, y0, y1);
  switch (n & 3) {
    case 0: return detail::obs_kernel_cos(y0, y1);
    case 1: return -detail::obs_kernel_sin(y0, y1, 1);
    case 2: return -detail::obs_kernel_cos(y0, y1);
    default: return detail::obs_kernel_sin(y0, y1, 1);
  }
}

// Lightweight Vec3 / Mat3 / OBB value types for device registers.
struct ObsVec3 {
  double x;
  double y;
  double z;
};

struct ObsMat3 {
  ObsVec3 r[3];
};

struct ObsQuat {
  double w;
  double x;
  double y;
  double z;
};

struct ObsObbBox {
  ObsVec3 center;
  ObsVec3 axes[3];
  double half_extents[3];
};

KART_OBS_HD KART_OBS_INLINE ObsVec3 obs_vec(double x = 0.0, double y = 0.0, double z = 0.0) {
  ObsVec3 v;
  v.x = x;
  v.y = y;
  v.z = z;
  return v;
}

// Road dot product (`vehicle.h:39`): `(x*bx + z*bz) + y*by` rounded in binary32 at each step.
KART_OBS_HD KART_OBS_INLINE double obs_road_dot(const ObsVec3& a, const ObsVec3& b) {
  return obs_f32_add(obs_f32_add(obs_d2f_mul(a.x, b.x), obs_d2f_mul(a.z, b.z)), obs_d2f_mul(a.y, b.y));
}

KART_OBS_HD KART_OBS_INLINE double obs_road_length(const ObsVec3& v) {
  return obs_f32_sqrt(obs_road_dot(v, v));
}

// Physics dot product (`world.cpp:424`): `(x*bx + y*by) + z*bz` rounded in binary32 at each step.
KART_OBS_HD KART_OBS_INLINE double obs_physics_dot(const ObsVec3& a, const ObsVec3& b) {
  return obs_f32_add(obs_f32_add(obs_d2f_mul(a.x, b.x), obs_d2f_mul(a.y, b.y)), obs_d2f_mul(a.z, b.z));
}

// Route dot product (`world.cpp:148`): `(x*bx + (-z)*(-bz)) + y*by`.
KART_OBS_HD KART_OBS_INLINE double obs_route_dot(const ObsVec3& a, const ObsVec3& b) {
  const double x = obs_d2f_mul(a.x, b.x);
  const double z = obs_f32_mul(obs_f32(-a.z), obs_f32(-b.z));
  const double y = obs_d2f_mul(a.y, b.y);
  return obs_f32_add(obs_f32_add(x, z), y);
}

KART_OBS_HD KART_OBS_INLINE ObsVec3 obs_add(const ObsVec3& a, const ObsVec3& b) {
  return obs_vec(obs_d2f_add(a.x, b.x), obs_d2f_add(a.y, b.y), obs_d2f_add(a.z, b.z));
}

KART_OBS_HD KART_OBS_INLINE ObsVec3 obs_sub(const ObsVec3& a, const ObsVec3& b) {
  return obs_vec(obs_d2f_sub(a.x, b.x), obs_d2f_sub(a.y, b.y), obs_d2f_sub(a.z, b.z));
}

KART_OBS_HD KART_OBS_INLINE ObsVec3 obs_scale(const ObsVec3& v, double s) {
  return obs_vec(obs_d2f_mul(v.x, s), obs_d2f_mul(v.y, s), obs_d2f_mul(v.z, s));
}

KART_OBS_HD KART_OBS_INLINE ObsVec3 obs_cross(const ObsVec3& a, const ObsVec3& b) {
  return obs_vec(
      obs_f32_sub(obs_d2f_mul(a.y, b.z), obs_d2f_mul(a.z, b.y)),
      obs_f32_sub(obs_d2f_mul(a.z, b.x), obs_d2f_mul(a.x, b.z)),
      obs_f32_sub(obs_d2f_mul(a.x, b.y), obs_d2f_mul(a.y, b.x)));
}

// Parity trace `Digest` (`obstacles.h:99-108` & `trace-obstacles.ts:36-46`).
struct ObsDigest {
  uint32_t a;
  uint32_t b;

  KART_OBS_HD KART_OBS_INLINE void init() {
    a = 2166136261u;
    b = 0x9e3779b9u;
  }

  KART_OBS_HD KART_OBS_INLINE void mix(double value) {
    const uint64_t bits = (value != value) ? 0x7ff8000000000000ull : obs_bits_of(value);
    const uint32_t lo = static_cast<uint32_t>(bits);
    const uint32_t hi = static_cast<uint32_t>(bits >> 32);
    a = (a ^ lo) * 16777619u;
    a = (a ^ hi) * 16777619u;
    b = (b ^ hi) * 2246822519u;
    b = (b ^ lo) * 3266489917u;
  }

  KART_OBS_HD KART_OBS_INLINE void mix_f32_vec(const float v[3]) {
    mix(static_cast<double>(v[0]));
    mix(static_cast<double>(v[1]));
    mix(static_cast<double>(v[2]));
  }
};

// ============================================================================
// Section 2: PRS Keyframe Evaluation & Hierarchical Node World Matrices
//            (`obstacles.cpp:15-221`)
// ============================================================================

KART_OBS_HD KART_OBS_INLINE double obs_unsigned_float(double value) {
  if (!obs_isfinite(value) || value < 0.0 || value > 4294967296.0) return 0.0;
  return static_cast<double>(obs_to_uint32(obs_trunc(obs_f32(value))));
}

KART_OBS_HD KART_OBS_INLINE double obs_map_prs_time(
    const PrsTrackABI& base, PrsRuntimeABI& runtime, double time, double start, double stop) {
  if (runtime.anchor == 0.0 && time != 0.0) runtime.anchor = time;
  const double begin = static_cast<double>(obs_to_uint32(obs_dadd_rn(runtime.anchor, base.phase_word)));
  double elapsed = (time < begin)
      ? 0.0
      : static_cast<double>(obs_to_uint32(obs_dsub_rn(obs_dadd_rn(time, base.phase_word), runtime.anchor)));
  const double frequency = base.frequency;
  if (obs_float_word(frequency) != 1065353216u) {
    elapsed = obs_unsigned_float(obs_d2f_mul(obs_f32(elapsed), frequency));
  }
  const double raw_span = static_cast<double>(obs_to_uint32(obs_dsub_rn(stop, start)));
  const double span = obs_unsigned_float(obs_d2f_mul(obs_f32(raw_span), frequency));
  if (span == 0.0) return elapsed;

  const double cycle_mode = base.cycle_mode;
  if (cycle_mode == 0.0) {
    return static_cast<double>(obs_to_int32(obs_dadd_rn(obs_mod(elapsed, span), start)));
  }
  if (cycle_mode == 1.0) {
    const double cycle = static_cast<double>(obs_to_uint32(obs_floor(obs_ddiv_rn(elapsed, span))));
    if (cycle != runtime.previous_cycle) runtime.reverse_half = runtime.reverse_half ? 0 : 1;
    runtime.previous_cycle = cycle;
    const double offset = obs_mod(elapsed, span);
    return runtime.reverse_half ? static_cast<double>(obs_to_uint32(obs_dsub_rn(span, offset))) : offset;
  }
  if (cycle_mode == 2.0) {
    return (elapsed < start) ? start : ((elapsed > stop) ? stop : elapsed);
  }
  return time;
}

KART_OBS_HD KART_OBS_INLINE int32_t obs_key_index(const double* times, int32_t count, double time) {
  if (count <= 0) return 0;
  int32_t index = 0;
  while (index + 1 < count && time > times[index + 1]) index++;
  return index;
}

KART_OBS_HD KART_OBS_INLINE double obs_key_ratio(double start, double stop, double time) {
  const double span = static_cast<double>(obs_to_uint32(obs_dsub_rn(stop, start)));
  if (span == 0.0) return 0.0;
  const double num = obs_f32(static_cast<double>(obs_to_uint32(obs_dsub_rn(time, start))));
  const double den = obs_f32(span);
  return obs_f32_div(num, den);
}

KART_OBS_HD KART_OBS_INLINE void obs_sample_vec3(
    double output[3], const PrsChannelABI& ch, const double* pool, double time) {
  if (ch.key_count <= 0) return;
  const double* times = pool + ch.key_offset;
  const double* values = pool + ch.val_offset;
  const int32_t first = obs_key_index(times, ch.key_count, time);
  const int32_t second = (first + 1 < ch.key_count - 1) ? (first + 1) : (ch.key_count - 1);
  if (first == second || ch.type == 3) {
    output[0] = values[first * 3];
    output[1] = values[first * 3 + 1];
    output[2] = values[first * 3 + 2];
    return;
  }
  const double ratio = obs_key_ratio(times[first], times[second], time);
  const double complement = obs_f32_sub(1.0, ratio);
  output[0] = obs_f32_add(obs_d2f_mul(values[first * 3], complement), obs_d2f_mul(values[second * 3], ratio));
  output[1] = obs_f32_add(obs_d2f_mul(values[first * 3 + 1], complement), obs_d2f_mul(values[second * 3 + 1], ratio));
  output[2] = obs_f32_add(obs_d2f_mul(values[first * 3 + 2], complement), obs_d2f_mul(values[second * 3 + 2], ratio));
}

KART_OBS_HD KART_OBS_INLINE double obs_sample_scalar(
    const PrsScalarAxisABI& ax, const double* pool, double time) {
  if (ax.key_count <= 0) return 0.0;
  const double* times = pool + ax.key_offset;
  const double* values = pool + ax.val_offset;
  const int32_t first = obs_key_index(times, ax.key_count, time);
  const int32_t second = (first + 1 < ax.key_count - 1) ? (first + 1) : (ax.key_count - 1);
  if (first == second || ax.type == 3) return values[first];
  const double ratio = obs_key_ratio(times[first], times[second], time);
  if (ax.type != 0) {
    const double complement = obs_f32_sub(1.0, ratio);
    return obs_f32_add(obs_d2f_mul(values[first], complement), obs_d2f_mul(values[second], ratio));
  }
  const double* incoming = pool + ax.in_offset;
  const double* outgoing = pool + ax.out_offset;
  const double delta = obs_d2f_sub(values[second], values[first]);
  double cubic = obs_f32_sub(obs_d2f_add(outgoing[first], incoming[second]), obs_f32_mul(2.0, delta));
  const double term2 = obs_f32_sub(
      obs_f32_mul(3.0, delta), obs_d2f_add(obs_d2f_mul(2.0, outgoing[first]), incoming[second]));
  cubic = obs_f32_add(obs_f32_mul(cubic, ratio), term2);
  cubic = obs_d2f_add(obs_f32_mul(cubic, ratio), outgoing[first]);
  return obs_d2f_add(obs_f32_mul(cubic, ratio), values[first]);
}

KART_OBS_HD KART_OBS_INLINE double obs_scale_quat_norm(double norm, double estimate) {
  const double c_off = obs_f32(0.95906597);
  const double c_slp = obs_f32(-0.53251559);
  const double c_bia = obs_f32(1.0214351);
  const double e2 = obs_f32_mul(estimate, estimate);
  const double inner = obs_f32_sub(obs_f32_mul(e2, norm), c_off);
  // Note `obstacles.cpp:99`: `f32(f32(...) * f32(-0.53251559) + f32(1.0214351))` (addition in f64 before outer f32).
  const double factor = obs_d2f_add(obs_f32_mul(inner, c_slp), c_bia);
  return obs_f32_mul(estimate, factor);
}

KART_OBS_HD KART_OBS_NOINLINE void obs_approximate_quaternion(
    double output[4], const double* first, const double* second, double ratio) {
  const double a0 = first[0], a1 = first[1], a2 = first[2], a3 = first[3];
  const double b0 = second[0], b1 = second[1], b2 = second[2], b3 = second[3];
  const double dot = obs_f32_add(
      obs_f32_add(obs_f32_add(obs_d2f_mul(b1, a1), obs_d2f_mul(b0, a0)), obs_d2f_mul(a2, b2)),
      obs_d2f_mul(a3, b3));
  double adjustment = obs_f32_sub(1.0, obs_f32_mul(dot, obs_f32(0.82279688)));
  adjustment = obs_f32_mul(obs_f32_mul(adjustment, adjustment), obs_f32(0.58549219));
  double weight;
  if (ratio > 0.5) {
    const double rev = obs_f32_sub(1.0, ratio);
    const double p = obs_f32_mul(obs_f32_sub(obs_f32_add(rev, rev), 3.0), obs_f32_mul(adjustment, rev));
    // Matches `obstacles.cpp:112`: `f32(f32(...) + 1 + adjustment)` (two f64 adds then f32).
    const double poly = obs_f32(obs_dadd_rn(obs_dadd_rn(p, 1.0), adjustment));
    weight = obs_f32_sub(1.0, obs_f32_mul(poly, rev));
  } else {
    const double p = obs_f32_mul(obs_f32_sub(obs_f32_add(ratio, ratio), 3.0), obs_f32_mul(adjustment, ratio));
    const double poly = obs_f32(obs_dadd_rn(obs_dadd_rn(p, 1.0), adjustment));
    weight = obs_f32_mul(poly, ratio);
  }
  // Matches `obstacles.cpp:116-121` exact f64-product/sum -> f32 rounding order.
  output[0] = obs_d2f_add(obs_dmul_rn(obs_d2f_sub(b0, a0), weight), a0);
  output[1] = obs_d2f_add(obs_dmul_rn(obs_d2f_sub(b1, a1), weight), a1);
  output[2] = obs_d2f_add(obs_dmul_rn(obs_d2f_sub(b2, a2), weight), a2);
  output[3] = obs_d2f_add(obs_dmul_rn(obs_d2f_sub(b3, a3), weight), a3);

  const double n01 = obs_f32(obs_dadd_rn(obs_dmul_rn(output[0], output[0]), obs_dmul_rn(output[1], output[1])));
  const double n012 = obs_f32(obs_dadd_rn(n01, obs_dmul_rn(output[2], output[2])));
  const double norm = obs_f32(obs_dadd_rn(n012, obs_dmul_rn(output[3], output[3])));

  double inverse = obs_d2f_add(
      obs_dmul_rn(obs_d2f_sub(norm, obs_f32(0.95906597)), obs_f32(-0.53251559)), obs_f32(1.0214351));
  if (norm <= obs_f32(0.91521198)) {
    inverse = obs_scale_quat_norm(norm, inverse);
    if (norm <= obs_f32(0.6521197)) {
      inverse = obs_scale_quat_norm(norm, inverse);
    }
  }
  #pragma unroll
  for (int i = 0; i < 4; ++i) output[i] = obs_f32_mul(output[i], inverse);
}

KART_OBS_HD KART_OBS_INLINE void obs_axis_quaternion(double q[4], double angle, int axis) {
  const double half = obs_d2f_mul(angle, 0.5);
  const double s = obs_f32(obs_js_sin(half));
  q[0] = obs_f32(obs_js_cos(half));
  q[1] = (axis == 0) ? s : 0.0;
  q[2] = (axis == 1) ? s : 0.0;
  q[3] = (axis == 2) ? s : 0.0;
}

KART_OBS_HD KART_OBS_INLINE void obs_multiply_quaternions(
    double out[4], const double left[4], const double right[4]) {
  const double a = left[0], b = left[1], c = left[2], d = left[3];
  const double e = right[0], f = right[1], g = right[2], h = right[3];
  out[0] = obs_f32_sub(obs_f32_sub(obs_f32_sub(obs_f32_mul(a, e), obs_f32_mul(b, f)), obs_f32_mul(c, g)), obs_f32_mul(d, h));
  out[1] = obs_f32_sub(obs_f32_add(obs_f32_add(obs_f32_mul(a, f), obs_f32_mul(b, e)), obs_f32_mul(c, h)), obs_f32_mul(d, g));
  out[2] = obs_f32_add(obs_f32_add(obs_f32_sub(obs_f32_mul(a, g), obs_f32_mul(b, h)), obs_f32_mul(c, e)), obs_f32_mul(d, f));
  out[3] = obs_f32_add(obs_f32_sub(obs_f32_add(obs_f32_mul(a, h), obs_f32_mul(b, g)), obs_f32_mul(c, f)), obs_f32_mul(d, e));
}

KART_OBS_HD KART_OBS_INLINE void obs_quaternion_basis(double out_basis[9], const double q[4]) {
  const double a = q[0], b = q[1], c = q[2], d = q[3];
  out_basis[0] = obs_f32_sub(1.0, obs_f32_mul(2.0, obs_f32_add(obs_d2f_mul(c, c), obs_d2f_mul(d, d))));
  out_basis[1] = obs_f32_mul(2.0, obs_f32_sub(obs_d2f_mul(b, c), obs_d2f_mul(a, d)));
  out_basis[2] = obs_f32_mul(2.0, obs_f32_add(obs_d2f_mul(b, d), obs_d2f_mul(a, c)));
  out_basis[3] = obs_f32_mul(2.0, obs_f32_add(obs_d2f_mul(b, c), obs_d2f_mul(a, d)));
  out_basis[4] = obs_f32_sub(1.0, obs_f32_mul(2.0, obs_f32_add(obs_d2f_mul(b, b), obs_d2f_mul(d, d))));
  out_basis[5] = obs_f32_mul(2.0, obs_f32_sub(obs_d2f_mul(c, d), obs_d2f_mul(a, b)));
  out_basis[6] = obs_f32_mul(2.0, obs_f32_sub(obs_d2f_mul(b, d), obs_d2f_mul(a, c)));
  out_basis[7] = obs_f32_mul(2.0, obs_f32_add(obs_d2f_mul(c, d), obs_d2f_mul(a, b)));
  out_basis[8] = obs_f32_sub(1.0, obs_f32_mul(2.0, obs_f32_add(obs_d2f_mul(b, b), obs_d2f_mul(c, c))));
}

KART_OBS_HD KART_OBS_NOINLINE void obs_sample_rotation(
    double out_basis[9], const PrsTrackABI& track, const double* pool, double time) {
  if (track.rotation_kind == KART_PRS_ROT_QUATERNION) {
    const PrsChannelABI& ch = track.quaternion;
    const double* times = pool + ch.key_offset;
    const double* values = pool + ch.val_offset;
    const int32_t first = obs_key_index(times, ch.key_count, time);
    const int32_t second = (first + 1 < ch.key_count - 1) ? (first + 1) : (ch.key_count - 1);
    double q[4];
    if (first == second) {
      #pragma unroll
      for (int i = 0; i < 4; ++i) q[i] = values[first * 4 + i];
    } else {
      obs_approximate_quaternion(
          q, values + first * 4, values + second * 4, obs_key_ratio(times[first], times[second], time));
    }
    obs_quaternion_basis(out_basis, q);
    return;
  }
  if (track.rotation_kind == KART_PRS_ROT_SINGLE_AXIS) {
    const int axis = (track.rotation_axis >= 0 && track.rotation_axis <= 2) ? track.rotation_axis : 0;
    const double angle = (axis == 0)
        ? obs_sample_scalar(track.axes[0], pool, time)
        : ((axis == 1) ? obs_sample_scalar(track.axes[1], pool, time)
                       : obs_sample_scalar(track.axes[2], pool, time));
    double q[4];
    obs_axis_quaternion(q, angle, axis);
    obs_quaternion_basis(out_basis, q);
    return;
  }
  const double x = obs_sample_scalar(track.axes[0], pool, time);
  const double y = obs_sample_scalar(track.axes[1], pool, time);
  const double z = obs_sample_scalar(track.axes[2], pool, time);
  double qz[4], qy[4], qx[4], zy[4], zyx[4];
  obs_axis_quaternion(qz, z, 2);
  obs_axis_quaternion(qy, y, 1);
  obs_multiply_quaternions(zy, qz, qy);
  obs_axis_quaternion(qx, x, 0);
  obs_multiply_quaternions(zyx, zy, qx);
  obs_quaternion_basis(out_basis, zyx);
}

// Column-major 4x4 local matrix (`obstacles.cpp:188-210`).
KART_OBS_HD KART_OBS_NOINLINE void obs_local_matrix(
    double m[16],
    const ObstacleNodeABI& node,
    const PrsTrackABI* track,
    PrsRuntimeABI* runtime,
    const double* pool,
    double time_ms) {
  double position[3] = {node.base_pos[0], node.base_pos[1], node.base_pos[2]};
  double scale[3] = {node.base_scale[0], node.base_scale[1], node.base_scale[2]};
  double sampled_basis[9] = {
      node.base_basis[0], node.base_basis[1], node.base_basis[2],
      node.base_basis[3], node.base_basis[4], node.base_basis[5],
      node.base_basis[6], node.base_basis[7], node.base_basis[8],
  };
  if (track && runtime) {
    const double tick = static_cast<double>(obs_to_uint32(obs_trunc(time_ms)));
    if (track->position.present) {
      const double t_pos = obs_map_prs_time(
          *track, *runtime, tick, track->position.range_start, track->position.range_stop);
      obs_sample_vec3(position, track->position, pool, t_pos);
    }
    if (track->rotation_kind != KART_PRS_ROT_NONE) {
      const double t_rot = obs_map_prs_time(
          *track, *runtime, tick, track->rotation_start, track->rotation_stop);
      obs_sample_rotation(sampled_basis, *track, pool, t_rot);
    }
    if (track->scale.present) {
      const double t_scl = obs_map_prs_time(
          *track, *runtime, tick, track->scale.range_start, track->scale.range_stop);
      obs_sample_vec3(scale, track->scale, pool, t_scl);
    }
  }
  const double sx = scale[0], sy = scale[1], sz = scale[2];
  m[0] = obs_dmul_rn(sampled_basis[0], sx);
  m[1] = obs_dmul_rn(sampled_basis[3], sx);
  m[2] = obs_dmul_rn(sampled_basis[6], sx);
  m[3] = 0.0;
  m[4] = obs_dmul_rn(sampled_basis[1], sy);
  m[5] = obs_dmul_rn(sampled_basis[4], sy);
  m[6] = obs_dmul_rn(sampled_basis[7], sy);
  m[7] = 0.0;
  m[8] = obs_dmul_rn(sampled_basis[2], sz);
  m[9] = obs_dmul_rn(sampled_basis[5], sz);
  m[10] = obs_dmul_rn(sampled_basis[8], sz);
  m[11] = 0.0;
  m[12] = position[0];
  m[13] = position[1];
  m[14] = position[2];
  m[15] = 1.0;
}

// Column-major 4x4 matrix multiply `out = a * b` in strict IEEE-754 binary64 (`obstacles.cpp:212-221`).
KART_OBS_HD KART_OBS_INLINE void obs_mat4_mul(double out[16], const double a[16], const double b[16]) {
  #pragma unroll
  for (int col = 0; col < 4; ++col) {
    #pragma unroll
    for (int row = 0; row < 4; ++row) {
      const double p0 = obs_dmul_rn(a[row], b[col * 4]);
      const double p1 = obs_dmul_rn(a[4 + row], b[col * 4 + 1]);
      const double p2 = obs_dmul_rn(a[8 + row], b[col * 4 + 2]);
      const double p3 = obs_dmul_rn(a[12 + row], b[col * 4 + 3]);
      out[col * 4 + row] = obs_dadd_rn(obs_dadd_rn(obs_dadd_rn(p0, p1), p2), p3);
    }
  }
}

// Evaluates a contiguous preorder node range `[node_start, node_start + node_count)` for one env.
KART_OBS_HD KART_OBS_NOINLINE void obs_render_node_range(
    int32_t env_id,
    const ObstaclesSceneView& scene,
    ObstaclesEnvView& env,
    int32_t node_start,
    int32_t node_count,
    double time_ms) {
  if (node_count <= 0 || !env.node_matrices) return;
  double* env_mats = env.node_matrices + static_cast<size_t>(env_id) * scene.num_nodes * 16;
  PrsRuntimeABI* env_rts = env.prs_runtimes
      ? (env.prs_runtimes + static_cast<size_t>(env_id) * scene.num_prs_tracks)
      : nullptr;
  double local[16];
  for (int32_t i = 0; i < node_count; ++i) {
    const int32_t nid = node_start + i;
    const ObstacleNodeABI& node = scene.nodes[nid];
    const PrsTrackABI* trk = (node.prs_idx >= 0) ? &scene.prs_tracks[node.prs_idx] : nullptr;
    PrsRuntimeABI* rt = (node.prs_idx >= 0 && env_rts) ? &env_rts[node.prs_idx] : nullptr;
    double* dst = env_mats + static_cast<size_t>(nid) * 16;
    if (node.parent_idx < 0) {
      obs_local_matrix(dst, node, trk, rt, scene.prs_f64_pool, time_ms);
    } else {
      obs_local_matrix(local, node, trk, rt, scene.prs_f64_pool, time_ms);
      const double* parent_mat = env_mats + static_cast<size_t>(node.parent_idx) * 16;
      obs_mat4_mul(dst, parent_mat, local);
    }
  }
}

KART_OBS_HD KART_OBS_NOINLINE void obs_render_all_models(
    int32_t env_id, const ObstaclesSceneView& scene, ObstaclesEnvView& env, double time_ms) {
  for (int32_t m = 0; m < scene.num_models; ++m) {
    const ObstacleModelABI& model = scene.models[m];
    obs_render_node_range(env_id, scene, env, model.node_start, model.node_count, time_ms);
  }
  for (int32_t t = 0; t < scene.num_triggers; ++t) {
    const DynamicTriggerABI& trig = scene.triggers[t];
    obs_render_node_range(env_id, scene, env, trig.node_start, trig.node_count, time_ms);
  }
  if (scene.num_hazards > 0)
    for (int32_t n = 0; n < scene.num_nodes; ++n)
      if (scene.nodes[n].flags == 2) obs_render_node_range(env_id, scene, env, n, 1, time_ms);
}

KART_OBS_HD KART_OBS_INLINE ObsVec3 obs_hazard_position(
    int32_t env_id, const ObstaclesSceneView& scene, const ObstaclesEnvView& env,
    const HazardDescriptorABI& hazard, double time_ms) {
  if (hazard.anchor_node_idx >= 0 && hazard.anchor_node_idx < scene.num_nodes && env.node_matrices) {
    const double* matrices = env.node_matrices + static_cast<size_t>(env_id) * scene.num_nodes * 16;
    const double* matrix = matrices + static_cast<size_t>(hazard.anchor_node_idx) * 16;
    return obs_vec(matrix[12], matrix[14], -matrix[13]);
  }
  return obs_vec(hazard.client_pos[0], hazard.client_pos[2], -hazard.client_pos[1]);
}

KART_OBS_HD KART_OBS_INLINE bool obs_segment_hits_sphere(
    const double from[3], const double to[3], const ObsVec3& center, double radius) {
  const double dx = obs_dsub_rn(to[0], from[0]);
  const double dy = obs_dsub_rn(to[1], from[1]);
  const double dz = obs_dsub_rn(to[2], from[2]);
  const double px = obs_dsub_rn(from[0], center.x);
  const double py = obs_dsub_rn(from[1], center.y);
  const double pz = obs_dsub_rn(from[2], center.z);
  const double len2 = obs_dadd_rn(obs_dadd_rn(obs_dmul_rn(dx, dx), obs_dmul_rn(dy, dy)), obs_dmul_rn(dz, dz));
  double t = len2 > 0.0 ? -(obs_dadd_rn(obs_dadd_rn(obs_dmul_rn(px, dx), obs_dmul_rn(py, dy)), obs_dmul_rn(pz, dz)) / len2) : 0.0;
  t = t < 0.0 ? 0.0 : (t > 1.0 ? 1.0 : t);
  const double qx = obs_dadd_rn(px, obs_dmul_rn(dx, t));
  const double qy = obs_dadd_rn(py, obs_dmul_rn(dy, t));
  const double qz = obs_dadd_rn(pz, obs_dmul_rn(dz, t));
  const double d2 = obs_dadd_rn(obs_dadd_rn(obs_dmul_rn(qx, qx), obs_dmul_rn(qy, qy)), obs_dmul_rn(qz, qz));
  return d2 <= obs_dmul_rn(radius, radius);
}

struct HazardVehicleState {
  double pos[3]; double vel[3]; double ang_vel[3]; double forward[3]; double up[3];
  double local_forward_speed; double local_right_speed; double local_up_speed; double body_speed;
  double physics_state; double drift_lifecycle_b44; double drift_lifecycle_b50;
  double staged_ext_force[3];
};

KART_OBS_HD KART_OBS_NOINLINE void obs_update_track_hazards(
    int32_t env_id, const ObstaclesSceneView& scene, ObstaclesEnvView& env,
    HazardVehicleState& kart, double now_ms, double dt_ms, bool item_game_mode, int32_t steer_mask) {
  if (scene.num_hazards <= 0 || !env.hazard_states) return;
  HazardEnvStateABI* states = env.hazard_states + static_cast<size_t>(env_id) * scene.num_hazards;
  double pos[3] = {kart.pos[0], kart.pos[1], kart.pos[2]};
  const double dt = dt_ms;
  for (int32_t i = 0; i < scene.num_hazards; ++i) {
    const HazardDescriptorABI& hazard = scene.hazards[i];
    HazardEnvStateABI& state = states[i];
    const bool carried = (hazard.flags & KART_HAZARD_CARRIED) != 0;
    const bool supported_kind = hazard.kind == KART_HAZARD_WATER_MINE || hazard.kind == KART_HAZARD_FORCE_ZONE;
    const bool item_kind = supported_kind || hazard.kind == KART_HAZARD_BANANA ||
        hazard.kind == KART_HAZARD_MINE || hazard.kind == KART_HAZARD_MINE_HIDDEN;
    const bool active = (item_game_mode && item_kind) || (carried && supported_kind);
    if (hazard.anchor_node_idx >= 0 && hazard.anchor_node_idx < scene.num_nodes &&
        scene.nodes[hazard.anchor_node_idx].flags == 2)
      obs_render_node_range(env_id, scene, env, hazard.anchor_node_idx, 1, now_ms);
    const ObsVec3 center = obs_hazard_position(env_id, scene, env, hazard, now_ms);
    state.anchor_pos[0] = center.x; state.anchor_pos[1] = center.y; state.anchor_pos[2] = center.z;
    if (state.knockback_remaining_ms > 0.0) {
      state.knockback_remaining_ms = obs_dsub_rn(state.knockback_remaining_ms, dt);
      if (state.knockback_remaining_ms < 0.0) state.knockback_remaining_ms = 0.0;
      const double decay = exp(-2.0 * dt / 1000.0);
      kart.vel[0] = obs_d2f_mul(kart.vel[0], decay);
      kart.vel[2] = obs_d2f_mul(kart.vel[2], decay);
      kart.ang_vel[1] = 0.0;
    }
    if (state.spin_remaining_ms > 0.0) {
      state.spin_remaining_ms = obs_dsub_rn(state.spin_remaining_ms, dt);
      if (state.spin_remaining_ms < 0.0) state.spin_remaining_ms = 0.0;
      const double decay = exp(-1.5 * dt / 1000.0);
      kart.vel[0] = obs_d2f_mul(kart.vel[0], decay);
      kart.vel[2] = obs_d2f_mul(kart.vel[2], decay);
      kart.ang_vel[0] = kart.ang_vel[1] = kart.ang_vel[2] = 0.0;
    }
    if (state.launch_remaining_ms > 0.0) {
      state.launch_remaining_ms = obs_dsub_rn(state.launch_remaining_ms, dt);
      if (state.launch_remaining_ms < 0.0) state.launch_remaining_ms = 0.0;
      pos[0] = state.prev_pos[0]; pos[1] = state.prev_pos[1]; pos[2] = state.prev_pos[2];
      kart.vel[0] = kart.vel[1] = kart.vel[2] = 0.0;
      kart.ang_vel[0] = kart.ang_vel[1] = kart.ang_vel[2] = 0.0;
      kart.local_forward_speed = kart.local_right_speed = kart.local_up_speed = 0.0;
      kart.body_speed = 0.0;
      kart.pos[0] = pos[0]; kart.pos[1] = pos[1]; kart.pos[2] = pos[2];
      kart.physics_state = 0.0; kart.drift_lifecycle_b44 = kart.drift_lifecycle_b50 = 0.0;
      kart.staged_ext_force[0] = kart.staged_ext_force[1] = kart.staged_ext_force[2] = 0.0;
    }
    if (state.trap_remaining_ms > 0.0) {
      pos[0] = state.prev_pos[0]; pos[1] = state.prev_pos[1]; pos[2] = state.prev_pos[2];
      const int32_t new_presses = steer_mask & ~state.escape_held;
      if (new_presses & 1) {
        const double floor_ms = fmax(0.0, 500.0 - state.trap_elapsed_ms);
        state.trap_remaining_ms = fmax(floor_ms, state.trap_remaining_ms - 120.0);
      }
      if (new_presses & 2) {
        const double floor_ms = fmax(0.0, 500.0 - state.trap_elapsed_ms);
        state.trap_remaining_ms = fmax(floor_ms, state.trap_remaining_ms - 120.0);
      }
      state.trap_remaining_ms = obs_dsub_rn(state.trap_remaining_ms, dt);
      state.trap_elapsed_ms = obs_dadd_rn(state.trap_elapsed_ms, dt);
      if (state.trap_remaining_ms <= 0.0) {
        const double overshoot = -state.trap_remaining_ms;
        state.trap_remaining_ms = 0.0;
        state.escape_shield_remaining_ms = fmax(0.0, hazard.escape_shield_ms - overshoot);
      }
      kart.vel[0] = kart.vel[1] = kart.vel[2] = 0.0;
      kart.ang_vel[0] = kart.ang_vel[1] = kart.ang_vel[2] = 0.0;
      kart.local_forward_speed = kart.local_right_speed = kart.local_up_speed = 0.0;
      kart.body_speed = 0.0;
      kart.pos[0] = pos[0]; kart.pos[1] = pos[1]; kart.pos[2] = pos[2];
      kart.physics_state = 0.0; kart.drift_lifecycle_b44 = kart.drift_lifecycle_b50 = 0.0;
      kart.staged_ext_force[0] = kart.staged_ext_force[1] = kart.staged_ext_force[2] = 0.0;
    } else if (state.escape_shield_remaining_ms > 0.0) {
      state.escape_shield_remaining_ms = obs_dsub_rn(state.escape_shield_remaining_ms, dt);
      if (state.escape_shield_remaining_ms < 0.0) state.escape_shield_remaining_ms = 0.0;
    }
    const double dx = obs_dsub_rn(pos[0], center.x), dy = obs_dsub_rn(pos[1], center.y), dz = obs_dsub_rn(pos[2], center.z);
    const double d2 = obs_dadd_rn(obs_dadd_rn(obs_dmul_rn(dx, dx), obs_dmul_rn(dy, dy)), obs_dmul_rn(dz, dz));
    const bool inside = d2 <= obs_dmul_rn(hazard.radius, hazard.radius);
    const double move_dx = obs_dsub_rn(pos[0], state.prev_pos[0]);
    const double move_dy = obs_dsub_rn(pos[1], state.prev_pos[1]);
    const double move_dz = obs_dsub_rn(pos[2], state.prev_pos[2]);
    const double move_sq = obs_dadd_rn(obs_dadd_rn(obs_dmul_rn(move_dx, move_dx), obs_dmul_rn(move_dy, move_dy)), obs_dmul_rn(move_dz, move_dz));
    const double sweep_limit = 120.0 * dt_ms / 1000.0 + 1.0;
    const bool sweep_valid = state.has_prev && obs_dsqrt_rn(move_sq) <= sweep_limit;
    const bool entered = !state.inside && (inside || (sweep_valid && obs_segment_hits_sphere(state.prev_pos, pos, center, hazard.radius)));
    state.inside = inside ? 1 : 0;
    if (state.trap_remaining_ms <= 0.0 && state.launch_remaining_ms <= 0.0 &&
        state.spin_remaining_ms <= 0.0 && active && entered && state.escape_shield_remaining_ms <= 0.0 &&
        (state.triggered == 0 || now_ms - state.triggered_at_ms >= hazard.cooldown_ms)) {
      state.triggered = 1; state.triggered_at_ms = now_ms;
      if (hazard.kind == KART_HAZARD_FORCE_ZONE) {
        const double heading_length = obs_dsqrt_rn(obs_dadd_rn(
            obs_dmul_rn(kart.forward[0], kart.forward[0]),
            obs_dmul_rn(kart.forward[2], kart.forward[2])));
        const double heading_x = heading_length > 1e-6 ? kart.forward[0] / heading_length : 0.0;
        const double heading_z = heading_length > 1e-6 ? kart.forward[2] / heading_length : 1.0;
        const double forward_speed = obs_dadd_rn(
            obs_dmul_rn(kart.vel[0], heading_x), obs_dmul_rn(kart.vel[2], heading_z));
        const double half_speed = obs_abs(forward_speed) * 0.5;
        const double push = half_speed > 25.0 ? 25.0 : (half_speed < 8.0 ? 8.0 : half_speed);
        kart.vel[0] = -heading_x * push; kart.vel[2] = -heading_z * push;
        kart.ang_vel[0] = kart.ang_vel[1] = kart.ang_vel[2] = 0.0;
        kart.physics_state = 0.0;
        kart.drift_lifecycle_b44 = kart.drift_lifecycle_b50 = 0.0;
        kart.staged_ext_force[0] = kart.staged_ext_force[1] = kart.staged_ext_force[2] = 0.0;
        state.knockback_remaining_ms = hazard.effect_ms;
      } else if (hazard.kind == KART_HAZARD_WATER_MINE) {
        state.trap_remaining_ms = hazard.effect_ms;
        state.trap_elapsed_ms = 0.0;
        state.escape_shield_remaining_ms = 0.0;
        kart.vel[0] = kart.vel[1] = kart.vel[2] = 0.0;
        kart.ang_vel[0] = kart.ang_vel[1] = kart.ang_vel[2] = 0.0;
        kart.physics_state = 0.0; kart.drift_lifecycle_b44 = kart.drift_lifecycle_b50 = 0.0;
        kart.staged_ext_force[0] = kart.staged_ext_force[1] = kart.staged_ext_force[2] = 0.0;
      } else if (hazard.kind == KART_HAZARD_BANANA) {
        state.spin_remaining_ms = hazard.effect_ms;
      } else {
        state.launch_remaining_ms = hazard.effect_ms;
        state.prev_pos[0] = pos[0]; state.prev_pos[1] = pos[1]; state.prev_pos[2] = pos[2];
      }
    }
    state.prev_pos[0] = pos[0]; state.prev_pos[1] = pos[1]; state.prev_pos[2] = pos[2]; state.has_prev = 1;
    state.escape_held = steer_mask;
  }
}

KART_OBS_HD KART_OBS_INLINE bool obs_hazard_holds_vehicle(
    int32_t env_id, const ObstaclesSceneView& scene, const ObstaclesEnvView& env) {
  if (scene.num_hazards <= 0 || !env.hazard_states) return false;
  const HazardEnvStateABI* states = env.hazard_states + static_cast<size_t>(env_id) * scene.num_hazards;
  for (int32_t h = 0; h < scene.num_hazards; ++h)
    if (states[h].trap_remaining_ms > 0.0 || states[h].launch_remaining_ms > 0.0) return true;
  return false;
}

KART_OBS_HD KART_OBS_INLINE bool obs_hazard_knockback_active(
    int32_t env_id, const ObstaclesSceneView& scene, const ObstaclesEnvView& env) {
  if (scene.num_hazards <= 0 || !env.hazard_states) return false;
  const HazardEnvStateABI* states = env.hazard_states + static_cast<size_t>(env_id) * scene.num_hazards;
  for (int32_t h = 0; h < scene.num_hazards; ++h)
    if (states[h].knockback_remaining_ms > 0.0 || states[h].spin_remaining_ms > 0.0) return true;
  return false;
}

// ============================================================================
// Section 3: MovingObstacleAnimator & ObstacleManager Lifecycle
//            (`obstacles.cpp:261-437`, works for both `dt=8ms` and `dt=16ms`)
// ============================================================================

KART_OBS_HD KART_OBS_INLINE double obs_dot3_f32(
    double a, double x, double b, double y, double c, double z) {
  return obs_f32_add(obs_f32_add(obs_d2f_mul(a, x), obs_d2f_mul(b, y)), obs_d2f_mul(c, z));
}

// Model y-up -> game collision frame `(x, z, f32(-y))` (`obstacles.cpp:295-300`).
KART_OBS_HD KART_OBS_INLINE ObsVec3 obs_transform_point(const double point[3], const double matrix[16]) {
  const double x = obs_d2f_add(
      obs_dot3_f32(matrix[0], point[0], matrix[4], point[1], matrix[8], point[2]), matrix[12]);
  const double y = obs_d2f_add(
      obs_dot3_f32(matrix[1], point[0], matrix[5], point[1], matrix[9], point[2]), matrix[13]);
  const double z = obs_d2f_add(
      obs_dot3_f32(matrix[2], point[0], matrix[6], point[1], matrix[10], point[2]), matrix[14]);
  return obs_vec(x, z, obs_f32(-y));
}

KART_OBS_HD KART_OBS_INLINE double obs_point_dist_sq_f64_xyz(
    float px, float py, float pz, const double center[3]) {
  const double dx = obs_dsub_rn(static_cast<double>(px), center[0]);
  const double dy = obs_dsub_rn(static_cast<double>(py), center[1]);
  const double dz = obs_dsub_rn(static_cast<double>(pz), center[2]);
  return obs_dadd_rn(obs_dadd_rn(obs_dmul_rn(dx, dx), obs_dmul_rn(dy, dy)), obs_dmul_rn(dz, dz));
}

KART_OBS_HD KART_OBS_INLINE double obs_point_dist_sq_f64(const float pt[3], const double center[3]) {
  return obs_point_dist_sq_f64_xyz(pt[0], pt[1], pt[2], center);
}

// Resets one environment's obstacle, rail, and trigger runtime state (`obstacles.cpp:261-275`).
// Note: `anim.center`, `anim.radius`, and `bind.normal` persist across `reset()`, matching JS/C++!
KART_OBS_HD KART_OBS_NOINLINE void obs_update_moving_roads(
    int32_t env_id, const ObstaclesSceneView& scene, ObstaclesEnvView& env,
    double time_ms, bool rebase);

KART_OBS_HD KART_OBS_NOINLINE void obs_reset_env(
    int32_t env_id, const ObstaclesSceneView& scene, ObstaclesEnvView& env, double reset_time_ms) {
  if (env_id < 0 || env_id >= env.num_envs) return;

  if (env.committed_tri_count) env.committed_tri_count[env_id] = 0;
  if (scene.num_hazards > 0 && env.hazard_states) {
    HazardEnvStateABI* states = env.hazard_states + static_cast<size_t>(env_id) * scene.num_hazards;
    for (int32_t h = 0; h < scene.num_hazards; ++h) states[h] = HazardEnvStateABI{};
  }
  if (env.paired_flag) env.paired_flag[env_id] = 0;
  if (env.has_pending_flag) env.has_pending_flag[env_id] = 0;
  if (env.pending_count) env.pending_count[env_id] = 0;

  if (scene.num_models > 0 && env.anim_states) {
    ObstacleAnimStateABI* anims = env.anim_states + static_cast<size_t>(env_id) * scene.num_models;
    for (int32_t m = 0; m < scene.num_models; ++m) {
      anims[m].last_update_ms = 0.0;
      anims[m].current_tri_count = 0;
    }
  }
  if (scene.num_bindings > 0 && env.bind_states) {
    ObstacleBindStateABI* binds = env.bind_states + static_cast<size_t>(env_id) * scene.num_bindings;
    for (int32_t b = 0; b < scene.num_bindings; ++b) {
      binds[b].has_prev_center = 0;
      binds[b].motion[0] = 0.0;
      binds[b].motion[1] = 0.0;
      binds[b].motion[2] = 0.0;
    }
  }
  if (scene.num_prs_tracks > 0 && env.prs_runtimes) {
    PrsRuntimeABI* rts = env.prs_runtimes + static_cast<size_t>(env_id) * scene.num_prs_tracks;
    for (int32_t p = 0; p < scene.num_prs_tracks; ++p) {
      rts[p].anchor = 0.0;
      rts[p].previous_cycle = 0.0;
      rts[p].reverse_half = 0;
      rts[p].reserved0 = 0;
    }
  }
  if (env.rail_states) {
    RailEnvStateABI& rs = env.rail_states[env_id];
    rs.motion_mode = KART_RAIL_MODE_ROAD;
    rs.has_rail_config = 0;
    rs.active_rail_cfg_idx = -1;
    rs.has_rail_frame = 0;
    rs.rail_contact_cfg_idx = -1;
    rs.rail_drift_boost_pending = 0;
    rs.route_section = (scene.num_rail_sections > 0) ? (scene.num_rail_sections - 1) : 0;
    rs.route_confirmed = 1;
    rs.route_distance = 0.0;
    rs.route_branch_choice = 0.0;
    rs.rail_capture_delay = 0.0;
    rs.rail_capture_timeout = 0.0;
    rs.rail_bad_geometry_timer = 0.0;
    rs.rail_return_delay = 0.0;
    rs.rail_return_elapsed = 0.0;
    rs.rail_scalar_0 = 0.0;
    rs.rail_scalar_1 = 0.0;
    rs.rail_scalar_2 = 0.0;
    #pragma unroll
    for (int i = 0; i < 3; ++i) rs.rail_point[i] = 0.0;
    #pragma unroll
    for (int i = 0; i < 9; ++i) {
      rs.rail_frame[i] = (i == 0 || i == 4 || i == 8) ? 1.0 : 0.0;
      rs.rail_rel_orient[i] = (i == 0 || i == 4 || i == 8) ? 1.0 : 0.0;
    }
  }
  if (scene.num_triggers > 0 && env.trigger_states) {
    TriggerEnvStateABI* ts = env.trigger_states + static_cast<size_t>(env_id) * scene.num_triggers;
    for (int32_t t = 0; t < scene.num_triggers; ++t) {
      ts[t].rearm_anchor_ms = 0.0;
      ts[t].last_update_ms = 0.0;
      ts[t].center[0] = 0.0;
      ts[t].center[1] = 0.0;
      ts[t].center[2] = 0.0;
      ts[t].radius = 0.0;
      ts[t].armed = 1;
      ts[t].has_rearm_anchor = 0;
      ts[t].active_tri_count = 0;
      ts[t].fire_count = 0;
    }
    if (scene.num_trigger_bindings > 0 && env.trigger_bind_states) {
      ObstacleBindStateABI* tbs =
          env.trigger_bind_states + static_cast<size_t>(env_id) * scene.num_trigger_bindings;
      for (int32_t b = 0; b < scene.num_trigger_bindings; ++b) {
        tbs[b].normal[0] = 0.0;
        tbs[b].normal[1] = 0.0;
        tbs[b].normal[2] = 0.0;
        tbs[b].motion[0] = 0.0;
        tbs[b].motion[1] = 0.0;
        tbs[b].motion[2] = 0.0;
        tbs[b].has_prev_center = 0;
      }
    }
  }
  if (scene.num_hazards > 0 && env.hazard_states) {
    HazardEnvStateABI* states = env.hazard_states + static_cast<size_t>(env_id) * scene.num_hazards;
    for (int32_t h = 0; h < scene.num_hazards; ++h) states[h] = HazardEnvStateABI{};
  }

  if (scene.num_models > 0 || scene.num_triggers > 0 || scene.num_hazards > 0) {
    obs_render_all_models(env_id, scene, env, reset_time_ms);
  }
  obs_update_moving_roads(env_id, scene, env, reset_time_ms, true);
}

KART_OBS_HD KART_OBS_NOINLINE void obs_update_model_triangles(
    int32_t env_id,
    int32_t model_idx,
    const ObstaclesSceneView& scene,
    ObstaclesEnvView& env,
    double now_u32) {
  const ObstacleModelABI& model = scene.models[model_idx];
  ObstacleAnimStateABI& anim =
      env.anim_states[static_cast<size_t>(env_id) * scene.num_models + model_idx];
  const double* env_mats = env.node_matrices + static_cast<size_t>(env_id) * scene.num_nodes * 16;
  ObstacleBindStateABI* env_binds =
      env.bind_states + static_cast<size_t>(env_id) * scene.num_bindings;
  ObstacleTriangleABI* env_tris =
      env.current_tris + static_cast<size_t>(env_id) * scene.num_bindings;

  const double elapsed = static_cast<double>(obs_to_uint32(obs_dsub_rn(now_u32, anim.last_update_ms)));
  const int32_t count = model.bind_count;
  const double third = obs_f32(0.3333300054);

  for (int32_t i = 0; i < count; ++i) {
    const int32_t bid = model.bind_start + i;
    const ObstacleBindingABI& src = scene.bindings[bid];
    ObstacleBindStateABI& bstate = env_binds[bid];
    ObstacleTriangleABI& tri = env_tris[bid];
    const double* mat = env_mats + static_cast<size_t>(src.global_node_idx) * 16;

    const ObsVec3 a = obs_transform_point(src.local_a, mat);
    const ObsVec3 b = obs_transform_point(src.local_b, mat);
    const ObsVec3 c = obs_transform_point(src.local_c, mat);

    const ObsVec3 ab = obs_sub(b, a);
    const ObsVec3 ac = obs_sub(c, a);
    const ObsVec3 cr = obs_cross(ab, ac);
    const double len = obs_f32_sqrt(
        obs_f32_add(obs_f32_add(obs_f32_mul(cr.x, cr.x), obs_f32_mul(cr.z, cr.z)), obs_f32_mul(cr.y, cr.y)));
    if (len > 0.0) {
      bstate.normal[0] = obs_f32_div(cr.x, len);
      bstate.normal[1] = obs_f32_div(cr.y, len);
      bstate.normal[2] = obs_f32_div(cr.z, len);
    }

    const double cx = obs_f32_mul(obs_f32_add(obs_f32_add(a.x, b.x), c.x), third);
    const double cy = obs_f32_mul(obs_f32_add(obs_f32_add(a.y, b.y), c.y), third);
    const double cz = obs_f32_mul(obs_f32_add(obs_f32_add(a.z, b.z), c.z), third);

    if (bstate.has_prev_center && elapsed != 0.0) {
      const double inv_dt = obs_f32(elapsed);
      bstate.motion[0] = obs_f32_div(obs_f32_mul(obs_f32_sub(cx, bstate.prev_center[0]), 1000.0), inv_dt);
      bstate.motion[1] = obs_f32_div(obs_f32_mul(obs_f32_sub(cy, bstate.prev_center[1]), 1000.0), inv_dt);
      bstate.motion[2] = obs_f32_div(obs_f32_mul(obs_f32_sub(cz, bstate.prev_center[2]), 1000.0), inv_dt);
    }
    bstate.prev_center[0] = cx;
    bstate.prev_center[1] = cy;
    bstate.prev_center[2] = cz;
    bstate.has_prev_center = 1;

    tri.a[0] = obs_to_f32(a.x);
    tri.a[1] = obs_to_f32(a.y);
    tri.a[2] = obs_to_f32(a.z);
    tri.b[0] = obs_to_f32(b.x);
    tri.b[1] = obs_to_f32(b.y);
    tri.b[2] = obs_to_f32(b.z);
    tri.c[0] = obs_to_f32(c.x);
    tri.c[1] = obs_to_f32(c.y);
    tri.c[2] = obs_to_f32(c.z);
    tri.ab[0] = obs_to_f32(ab.x);
    tri.ab[1] = obs_to_f32(ab.y);
    tri.ab[2] = obs_to_f32(ab.z);
    tri.ac[0] = obs_to_f32(ac.x);
    tri.ac[1] = obs_to_f32(ac.y);
    tri.ac[2] = obs_to_f32(ac.z);
    tri.normal[0] = obs_to_f32(bstate.normal[0]);
    tri.normal[1] = obs_to_f32(bstate.normal[1]);
    tri.normal[2] = obs_to_f32(bstate.normal[2]);
    tri.motion[0] = obs_to_f32(bstate.motion[0]);
    tri.motion[1] = obs_to_f32(bstate.motion[1]);
    tri.motion[2] = obs_to_f32(bstate.motion[2]);
    tri.vel_factor = model.vel_factor;
    tri.press_mode = model.press_mode;
  }

  anim.center[0] = 0.0;
  anim.center[1] = 0.0;
  anim.center[2] = 0.0;
  if (count > 0) {
    const double total = obs_f32(static_cast<double>(count));
    double sx = 0.0, sy = 0.0, sz = 0.0;
    for (int32_t i = 0; i < count; ++i) sx = obs_f32_add(sx, env_binds[model.bind_start + i].prev_center[0]);
    for (int32_t i = 0; i < count; ++i) sy = obs_f32_add(sy, env_binds[model.bind_start + i].prev_center[1]);
    for (int32_t i = 0; i < count; ++i) sz = obs_f32_add(sz, env_binds[model.bind_start + i].prev_center[2]);
    anim.center[0] = obs_f32_div(sx, total);
    anim.center[1] = obs_f32_div(sy, total);
    anim.center[2] = obs_f32_div(sz, total);
  }
  anim.current_tri_count = count;
  anim.last_update_ms = now_u32;
}

KART_OBS_HD KART_OBS_NOINLINE void obs_update_moving_roads(
    int32_t env_id, const ObstaclesSceneView& scene, ObstaclesEnvView& env,
    double time_ms, bool rebase) {
  if (env_id < 0 || env_id >= env.num_envs || scene.num_moving_road_triangles <= 0 || !env.moving_road_tris ||
      !env.moving_road_bind_states || !env.moving_road_last_update_ms) return;
  const double now = static_cast<double>(obs_to_uint32(obs_trunc(time_ms)));
  const double previous = env.moving_road_last_update_ms[env_id];
  const uint32_t timestamp = obs_to_uint32(now);
  const uint32_t previous_timestamp = obs_to_uint32(previous);
  MovingRoadRuntimeStateABI* history = env.moving_road_bind_states +
      static_cast<size_t>(env_id) * scene.num_moving_road_triangles;
  const uint32_t elapsed = (!rebase && history[0].has_prev_center)
      ? timestamp - previous_timestamp : 0u;
  const double elapsed_f32 = obs_f32(static_cast<double>(elapsed));
  double* matrices = env.node_matrices + static_cast<size_t>(env_id) * scene.num_nodes * 16;
  for (int32_t g = 0; g < scene.num_moving_road_groups; ++g) {
    const MovingRoadGroupABI& group = scene.moving_road_groups[g];
    obs_render_node_range(env_id, scene, env, group.node_start, group.node_count, now);
  }
  ObstacleTriangleABI* output = env.moving_road_tris +
      static_cast<size_t>(env_id) * scene.num_moving_road_triangles;
  const double third = obs_f32(0.3333300054);
  for (int32_t i = 0; i < scene.num_moving_road_triangles; ++i) {
    const MovingRoadTriangleABI& source = scene.moving_road_triangles[i];
    const double* matrix = matrices + static_cast<size_t>(source.node_idx) * 16;
    const ObsVec3 a = obs_transform_point(source.local_a, matrix);
    const ObsVec3 b = obs_transform_point(source.local_b, matrix);
    const ObsVec3 c = obs_transform_point(source.local_c, matrix);
    const ObsVec3 ab = obs_sub(b, a), ac = obs_sub(c, a), cr = obs_cross(ab, ac);
    const double length = obs_f32_sqrt(obs_f32_add(obs_f32_add(
        obs_f32_mul(cr.x, cr.x), obs_f32_mul(cr.z, cr.z)), obs_f32_mul(cr.y, cr.y)));
    if (length != 0.0) {
      history[i].normal[0] = obs_f32_div(cr.x, length);
      history[i].normal[1] = obs_f32_div(cr.y, length);
      history[i].normal[2] = obs_f32_div(cr.z, length);
    } else {
      history[i].normal[0] = history[i].normal[1] = history[i].normal[2] = 1.0;
    }
    const double cx = obs_f32_mul(obs_f32_add(obs_f32_add(a.x, b.x), c.x), third);
    const double cy = obs_f32_mul(obs_f32_add(obs_f32_add(a.y, b.y), c.y), third);
    const double cz = obs_f32_mul(obs_f32_add(obs_f32_add(a.z, b.z), c.z), third);
    if (!rebase && history[i].has_prev_center && elapsed != 0u) {
      history[i].motion[0] = obs_d2f_div(obs_f32_mul(obs_f32_sub(cx, history[i].prev_center[0]), 1000.0), elapsed_f32);
      history[i].motion[1] = obs_d2f_div(obs_f32_mul(obs_f32_sub(cy, history[i].prev_center[1]), 1000.0), elapsed_f32);
      history[i].motion[2] = obs_d2f_div(obs_f32_mul(obs_f32_sub(cz, history[i].prev_center[2]), 1000.0), elapsed_f32);
    } else if (rebase || !history[i].has_prev_center) {
      history[i].motion[0] = history[i].motion[1] = history[i].motion[2] = 0.0;
    }
    history[i].prev_center[0] = cx; history[i].prev_center[1] = cy; history[i].prev_center[2] = cz;
    history[i].has_prev_center = 1;
    history[i].bounds_min[0] = obs_to_f32(obs_min(a.x, obs_min(b.x, c.x)));
    history[i].bounds_min[1] = obs_to_f32(obs_min(a.y, obs_min(b.y, c.y)));
    history[i].bounds_min[2] = obs_to_f32(obs_min(a.z, obs_min(b.z, c.z)));
    history[i].bounds_max[0] = obs_to_f32(obs_max(a.x, obs_max(b.x, c.x)));
    history[i].bounds_max[1] = obs_to_f32(obs_max(a.y, obs_max(b.y, c.y)));
    history[i].bounds_max[2] = obs_to_f32(obs_max(a.z, obs_max(b.z, c.z)));
    ObstacleTriangleABI& tri = output[i];
    tri.a[0] = obs_to_f32(a.x); tri.a[1] = obs_to_f32(a.y); tri.a[2] = obs_to_f32(a.z);
    tri.b[0] = obs_to_f32(b.x); tri.b[1] = obs_to_f32(b.y); tri.b[2] = obs_to_f32(b.z);
    tri.c[0] = obs_to_f32(c.x); tri.c[1] = obs_to_f32(c.y); tri.c[2] = obs_to_f32(c.z);
    tri.ab[0] = obs_to_f32(ab.x); tri.ab[1] = obs_to_f32(ab.y); tri.ab[2] = obs_to_f32(ab.z);
    tri.ac[0] = obs_to_f32(ac.x); tri.ac[1] = obs_to_f32(ac.y); tri.ac[2] = obs_to_f32(ac.z);
    tri.normal[0] = obs_to_f32(history[i].normal[0]);
    tri.normal[1] = obs_to_f32(history[i].normal[1]);
    tri.normal[2] = obs_to_f32(history[i].normal[2]);
    tri.motion[0] = obs_to_f32(history[i].motion[0]);
    tri.motion[1] = obs_to_f32(history[i].motion[1]);
    tri.motion[2] = obs_to_f32(history[i].motion[2]);
    tri.vel_factor = 1.0; tri.press_mode = KART_OBS_PRESS_NONE;
  }
  env.moving_road_last_update_ms[env_id] = now;
}

KART_OBS_HD KART_OBS_INLINE void obs_update_animator(
    int32_t env_id,
    int32_t model_idx,
    const ObstaclesSceneView& scene,
    ObstaclesEnvView& env,
    double time_ms,
    const ObsVec3* camera) {
  ObstacleAnimStateABI& anim =
      env.anim_states[static_cast<size_t>(env_id) * scene.num_models + model_idx];
  const double now = static_cast<double>(obs_to_uint32(obs_trunc(time_ms)));
  const bool first = (anim.last_update_ms == 0.0);
  if (first) anim.last_update_ms = now;
  if (!first && camera && obs_to_uint32(obs_dsub_rn(now, anim.last_update_ms)) < 333u) {
    const double range = obs_f32_add(obs_d2f_mul(anim.radius, 4.0), 10.0);
    const double dx = obs_d2f_sub(anim.center[0], camera->x);
    const double dy = obs_d2f_sub(anim.center[1], camera->y);
    const double dz = obs_d2f_sub(anim.center[2], camera->z);
    const double dist2 = obs_f32_add(obs_f32_add(obs_f32_mul(dx, dx), obs_f32_mul(dz, dz)), obs_f32_mul(dy, dy));
    if (dist2 > obs_f32_mul(range, range)) return;
  }

  obs_update_model_triangles(env_id, model_idx, scene, env, now);

  const ObstacleModelABI& model = scene.models[model_idx];
  const ObstacleTriangleABI* env_tris =
      env.current_tris + static_cast<size_t>(env_id) * scene.num_bindings;
  double squared = 0.0;
  for (int32_t i = 0; i < anim.current_tri_count; ++i) {
    const ObstacleTriangleABI& tri = env_tris[model.bind_start + i];
    squared = obs_max(squared, obs_point_dist_sq_f64(tri.a, anim.center));
    squared = obs_max(squared, obs_point_dist_sq_f64(tri.b, anim.center));
    squared = obs_max(squared, obs_point_dist_sq_f64(tri.c, anim.center));
  }
  anim.radius = obs_f32(obs_dsqrt_rn(squared));
}

KART_OBS_HD KART_OBS_INLINE void obs_before_step(int32_t env_id, ObstaclesEnvView& env) {
  if (env.has_pending_flag) env.has_pending_flag[env_id] = 0;
  if (env.pending_count) env.pending_count[env_id] = 0;
}

KART_OBS_HD KART_OBS_INLINE void obs_update_world_obstacles(
    int32_t env_id,
    const ObstaclesSceneView& scene,
    ObstaclesEnvView& env,
    double time_ms,
    const ObsVec3& paired_position) {
  if (scene.num_models <= 0) return;
  env.has_pending_flag[env_id] = 0;
  env.pending_count[env_id] = 0;
  const ObsVec3* cam = (env.paired_flag[env_id] != 0) ? &paired_position : nullptr;
  for (int32_t m = 0; m < scene.num_models; ++m) {
    obs_update_animator(env_id, m, scene, env, time_ms, cam);
  }
}

KART_OBS_HD KART_OBS_INLINE void obs_register_world_obstacle_pair(
    int32_t env_id,
    const ObstaclesSceneView& scene,
    ObstaclesEnvView& env,
    const ObsVec3& position) {
  if (scene.num_models <= 0) return;
  env.paired_flag[env_id] = 1;
  env.has_pending_flag[env_id] = 1;
  int32_t registered = 0;
  int32_t* pending = env.pending_models + static_cast<size_t>(env_id) * KART_MAX_PAIRED_OBSTACLES;
  const ObstacleAnimStateABI* anims =
      env.anim_states + static_cast<size_t>(env_id) * scene.num_models;
  for (int32_t m = 0; m < scene.num_models; ++m) {
    const ObstacleAnimStateABI& st = anims[m];
    const double r4 = obs_d2f_mul(st.radius, 4.0);
    const double dx = obs_d2f_sub(st.center[0], position.x);
    const double dy = obs_d2f_sub(st.center[1], position.y);
    const double dz = obs_d2f_sub(st.center[2], position.z);
    const double dist2 = obs_f32_add(obs_f32_add(obs_f32_mul(dx, dx), obs_f32_mul(dz, dz)), obs_f32_mul(dy, dy));
    if (dist2 < obs_f32_mul(r4, r4) && registered < KART_MAX_PAIRED_OBSTACLES) {
      pending[registered++] = m;
    }
  }
  env.pending_count[env_id] = registered;
}

KART_OBS_HD KART_OBS_INLINE void obs_commit_world_obstacle_snapshot(
    int32_t env_id, const ObstaclesSceneView& scene, ObstaclesEnvView& env) {
  if (scene.num_models <= 0) return;
  int32_t total = 0;
  const int32_t pcount = (env.has_pending_flag[env_id] != 0) ? env.pending_count[env_id] : 0;
  const int32_t* pending = env.pending_models + static_cast<size_t>(env_id) * KART_MAX_PAIRED_OBSTACLES;
  const ObstacleAnimStateABI* anims =
      env.anim_states + static_cast<size_t>(env_id) * scene.num_models;
  const ObstacleTriangleABI* cur_tris =
      env.current_tris + static_cast<size_t>(env_id) * scene.num_bindings;
  ObstacleTriangleABI* snap_tris =
      env.committed_tris + static_cast<size_t>(env_id) * env.max_committed_tris;

  for (int32_t p = 0; p < pcount; ++p) {
    const int32_t m = pending[p];
    const ObstacleModelABI& model = scene.models[m];
    const int32_t tcount = anims[m].current_tri_count;
    for (int32_t i = 0; i < tcount && total < env.max_committed_tris; ++i) {
      snap_tris[total++] = cur_tris[model.bind_start + i];
    }
  }
  env.committed_tri_count[env_id] = total;
  env.has_pending_flag[env_id] = 0;
  env.pending_count[env_id] = 0;
}

KART_OBS_HD KART_OBS_INLINE void obs_after_step(
    int32_t env_id, const ObstaclesSceneView& scene, ObstaclesEnvView& env, double time_ms) {
  if (scene.num_models <= 0 && scene.num_triggers <= 0 && scene.num_hazards <= 0) return;
  obs_render_all_models(env_id, scene, env, time_ms);
}

// Parity digest across all animators' `currentTriangles` (`ObstacleManager::digest`).
KART_OBS_HD KART_OBS_INLINE void obs_digest_current_triangles(
    int32_t env_id,
    const ObstaclesSceneView& scene,
    const ObstaclesEnvView& env,
    double* out_count,
    uint32_t* out_hash_a,
    uint32_t* out_hash_b) {
  ObsDigest d;
  d.init();
  int32_t count = 0;
  if (scene.num_models > 0 && env.anim_states && env.current_tris) {
    const ObstacleAnimStateABI* anims =
        env.anim_states + static_cast<size_t>(env_id) * scene.num_models;
    const ObstacleTriangleABI* cur_tris =
        env.current_tris + static_cast<size_t>(env_id) * scene.num_bindings;
    for (int32_t m = 0; m < scene.num_models; ++m) {
      const ObstacleModelABI& model = scene.models[m];
      const int32_t tc = anims[m].current_tri_count;
      for (int32_t i = 0; i < tc; ++i) {
        const ObstacleTriangleABI& tri = cur_tris[model.bind_start + i];
        d.mix_f32_vec(tri.a);
        d.mix_f32_vec(tri.b);
        d.mix_f32_vec(tri.c);
        d.mix_f32_vec(tri.normal);
        d.mix_f32_vec(tri.motion);
        d.mix(tri.vel_factor);
        count += 1;
      }
    }
  }
  *out_count = static_cast<double>(count);
  *out_hash_a = d.a;
  *out_hash_b = d.b;
}

// ============================================================================
// Section 4: ObstacleSurface Ray & OBB Queries (`obstacles.h:73`, `obstacles.cpp:441-480`)
// ============================================================================

KART_OBS_HD KART_OBS_INLINE float obs_ray_sum(float x, float y, float z, int physics_version) {
  return physics_version == 1 ? obs_fadd_rn(obs_fadd_rn(x, y), z)
                              : obs_fadd_rn(obs_fadd_rn(x, z), y);
}

KART_OBS_HD KART_OBS_INLINE bool obs_ray_triangle_fraction(
    const float a[3],
    const float ab[3],
    const float ac[3],
    const ObsVec3& origin,
    const ObsVec3& movement,
    double* out_fraction, int physics_version = 2) {
  const float eps = obs_to_f32(0.0001);
  const float mx = obs_to_f32(movement.x);
  const float my = obs_to_f32(movement.y);
  const float mz = obs_to_f32(movement.z);

  const float px = obs_fsub_rn(obs_fmul_rn(my, ac[2]), obs_fmul_rn(mz, ac[1]));
  const float py = obs_fsub_rn(obs_fmul_rn(mz, ac[0]), obs_fmul_rn(mx, ac[2]));
  const float pz = obs_fsub_rn(obs_fmul_rn(mx, ac[1]), obs_fmul_rn(my, ac[0]));
  const float det = obs_ray_sum(obs_fmul_rn(ab[0], px), obs_fmul_rn(ab[1], py), obs_fmul_rn(ab[2], pz), physics_version);
  if (static_cast<double>(det) > -static_cast<double>(eps) &&
      static_cast<double>(det) < static_cast<double>(eps)) {
    return false;
  }
  const float inv_det = obs_to_f32(obs_ddiv_rn(1.0, static_cast<double>(det)));
  const float ox = obs_fsub_rn(obs_to_f32(origin.x), a[0]);
  const float oy = obs_fsub_rn(obs_to_f32(origin.y), a[1]);
  const float oz = obs_fsub_rn(obs_to_f32(origin.z), a[2]);

  const float u = obs_fmul_rn(
      obs_ray_sum(obs_fmul_rn(ox, px), obs_fmul_rn(oy, py), obs_fmul_rn(oz, pz), physics_version), inv_det);
  if (u < 0.0f || u > 1.0f) return false;

  const float cx = obs_fsub_rn(obs_fmul_rn(oy, ab[2]), obs_fmul_rn(oz, ab[1]));
  const float cy = obs_fsub_rn(obs_fmul_rn(oz, ab[0]), obs_fmul_rn(ox, ab[2]));
  const float cz = obs_fsub_rn(obs_fmul_rn(ox, ab[1]), obs_fmul_rn(oy, ab[0]));

  const float v = obs_fmul_rn(
      obs_ray_sum(obs_fmul_rn(mx, cx), obs_fmul_rn(my, cy), obs_fmul_rn(mz, cz), physics_version), inv_det);
  if (v < 0.0f || obs_fadd_rn(u, v) > 1.0f) return false;

  const float frac = obs_fmul_rn(
      obs_ray_sum(obs_fmul_rn(ac[0], cx), obs_fmul_rn(ac[1], cy), obs_fmul_rn(ac[2], cz), physics_version), inv_det);
  if (frac >= 0.0f && frac <= 1.0f) {
    *out_fraction = static_cast<double>(frac);
    return true;
  }
  return false;
}

KART_OBS_HD KART_OBS_INLINE double obs_surface_query_best(
    int32_t env_id,
    const ObstaclesEnvView& env,
    const ObsVec3& origin,
    const ObsVec3& movement,
    bool include_walls,
    int32_t* out_best_idx, int physics_version = 2) {
  *out_best_idx = -1;
  if (!env.committed_tri_count || !env.committed_tris) return obs_infinity();
  const int32_t count = env.committed_tri_count[env_id];
  if (count <= 0) return obs_infinity();
  const ObstacleTriangleABI* tris =
      env.committed_tris + static_cast<size_t>(env_id) * env.max_committed_tris;
  double best_fraction = obs_infinity();
  for (int32_t i = 0; i < count; ++i) {
    const ObstacleTriangleABI& tri = tris[i];
    if (!include_walls && obs_abs(static_cast<double>(tri.normal[1])) < 0.6499999761581421) continue;
    double frac = 0.0;
    if (!obs_ray_triangle_fraction(tri.a, tri.ab, tri.ac, origin, movement, &frac, physics_version) || frac >= best_fraction) {
      continue;
    }
    *out_best_idx = i;
    best_fraction = frac;
  }
  return best_fraction;
}

// 13-axis Separating Axis Theorem OBB vs Triangle (`driving_contact.cpp:245-339`).
namespace sat_detail {

KART_OBS_HD KART_OBS_INLINE double project_vertex(
    double x, double z, double y, const ObsVec3& axis, bool flip_second) {
  const double ax = obs_f32(flip_second ? -axis.x : axis.x);
  const double az = obs_f32(flip_second ? axis.z : -axis.z);
  const double ay = obs_f32(flip_second ? -axis.y : axis.y);
  return obs_f32_add(obs_f32_add(obs_f32_mul(ax, x), obs_f32_mul(az, z)), obs_f32_mul(ay, y));
}

KART_OBS_HD KART_OBS_INLINE bool intervals_separated(double min_a, double max_a, double limit) {
  const double low = (max_a > min_a) ? min_a : max_a;
  const double high = (max_a > min_a) ? max_a : min_a;
  return (low > limit) || (-limit > high);
}

KART_OBS_HD KART_OBS_INLINE bool edge_x(
    double ey, double ez, double ay, double az, double by, double bz, double box_y, double box_z) {
  return intervals_separated(
      obs_f32_sub(obs_f32_mul(ez, ay), obs_f32_mul(ey, az)),
      obs_f32_sub(obs_f32_mul(ez, by), obs_f32_mul(ey, bz)),
      obs_f32_add(obs_f32_mul(obs_abs(ez), box_y), obs_f32_mul(obs_abs(ey), box_z)));
}

KART_OBS_HD KART_OBS_INLINE bool edge_y(
    double ex, double ez, double ax, double az, double bx, double bz, double box_x, double box_z) {
  return intervals_separated(
      obs_f32_add(obs_f32_mul(-ez, ax), obs_f32_mul(ex, az)),
      obs_f32_add(obs_f32_mul(-ez, bx), obs_f32_mul(ex, bz)),
      obs_f32_add(obs_f32_mul(obs_abs(ez), box_x), obs_f32_mul(obs_abs(ex), box_z)));
}

KART_OBS_HD KART_OBS_INLINE bool edge_z(
    double ex, double ey, double ax, double ay, double bx, double by, double box_x, double box_y) {
  return intervals_separated(
      obs_f32_sub(obs_f32_mul(ey, ax), obs_f32_mul(ex, ay)),
      obs_f32_sub(obs_f32_mul(ey, bx), obs_f32_mul(ex, by)),
      obs_f32_add(obs_f32_mul(obs_abs(ey), box_x), obs_f32_mul(obs_abs(ex), box_y)));
}

KART_OBS_HD KART_OBS_INLINE double dot_f32(
    double x, double y, double z, double ox, double oy, double oz) {
  return obs_f32_add(obs_f32_add(obs_f32_mul(x, ox), obs_f32_mul(y, oy)), obs_f32_mul(z, oz));
}

}  // namespace sat_detail

KART_OBS_HD KART_OBS_INLINE bool obs_triangle_intersects_obb(
    const float a_in[3], const float b_in[3], const float c_in[3], const ObsObbBox& box) {
  const double cx0 = obs_f32(box.center.x);
  const double cy0 = obs_f32(box.center.y);
  const double cz0 = obs_f32(-box.center.z);

  const double ax = obs_f32_sub(obs_f32(a_in[0]), cx0);
  const double az = obs_f32_sub(obs_f32(-static_cast<double>(a_in[2])), cz0);
  const double ay = obs_f32_sub(obs_f32(a_in[1]), cy0);

  const double bx = obs_f32_sub(obs_f32(b_in[0]), cx0);
  const double bz = obs_f32_sub(obs_f32(-static_cast<double>(b_in[2])), cz0);
  const double by = obs_f32_sub(obs_f32(b_in[1]), cy0);

  const double cx = obs_f32_sub(obs_f32(c_in[0]), cx0);
  const double cz = obs_f32_sub(obs_f32(-static_cast<double>(c_in[2])), cz0);
  const double cy = obs_f32_sub(obs_f32(c_in[1]), cy0);

  const double hx = obs_f32(box.half_extents[0]);
  const double hy = obs_f32(box.half_extents[1]);
  const double hz = obs_f32(box.half_extents[2]);

  const double fa = sat_detail::project_vertex(ax, az, ay, box.axes[0], false);
  const double fb = sat_detail::project_vertex(bx, bz, by, box.axes[0], false);
  const double fc = sat_detail::project_vertex(cx, cz, cy, box.axes[0], false);
  if (obs_min3(fa, fb, fc) > hx || -hx > obs_max3(fa, fb, fc)) return false;

  const double sa = sat_detail::project_vertex(ax, az, ay, box.axes[1], true);
  const double sb = sat_detail::project_vertex(bx, bz, by, box.axes[1], true);
  const double sc = sat_detail::project_vertex(cx, cz, cy, box.axes[1], true);
  if (obs_min3(sa, sb, sc) > hy || -hy > obs_max3(sa, sb, sc)) return false;

  const double ta = sat_detail::project_vertex(ax, az, ay, box.axes[2], false);
  const double tb = sat_detail::project_vertex(bx, bz, by, box.axes[2], false);
  const double tc = sat_detail::project_vertex(cx, cz, cy, box.axes[2], false);
  if (obs_min3(ta, tb, tc) > hz || -hz > obs_max3(ta, tb, tc)) return false;

  const double e_ab_x = obs_f32_sub(fb, fa), e_ab_y = obs_f32_sub(sb, sa), e_ab_z = obs_f32_sub(tb, ta);
  const double e_bc_x = obs_f32_sub(fc, fb), e_bc_y = obs_f32_sub(sc, sb), e_bc_z = obs_f32_sub(tc, tb);
  const double e_ca_x = obs_f32_sub(fa, fc), e_ca_y = obs_f32_sub(sa, sc), e_ca_z = obs_f32_sub(ta, tc);

  if (sat_detail::edge_x(e_ab_y, e_ab_z, sa, ta, sc, tc, hy, hz) ||
      sat_detail::edge_y(e_ab_x, e_ab_z, fa, ta, fc, tc, hx, hz) ||
      sat_detail::edge_z(e_ab_x, e_ab_y, fb, sb, fc, sc, hx, hy) ||
      sat_detail::edge_x(e_bc_y, e_bc_z, sa, ta, sc, tc, hy, hz) ||
      sat_detail::edge_y(e_bc_x, e_bc_z, fa, ta, fc, tc, hx, hz) ||
      sat_detail::edge_z(e_bc_x, e_bc_y, fa, sa, fb, sb, hx, hy) ||
      sat_detail::edge_x(e_ca_y, e_ca_z, sa, ta, sb, tb, hy, hz) ||
      sat_detail::edge_y(e_ca_x, e_ca_z, fa, ta, fb, tb, hx, hz) ||
      sat_detail::edge_z(e_ca_x, e_ca_y, fb, sb, fc, sc, hx, hy) ||
      obs_min3(fa, fb, fc) > hx || -hx > obs_max3(fa, fb, fc) ||
      obs_min3(sa, sb, sc) > hy || -hy > obs_max3(sa, sb, sc) ||
      obs_min3(ta, tb, tc) > hz || -hz > obs_max3(ta, tb, tc)) {
    return false;
  }

  const double nx = obs_f32_sub(obs_f32_mul(e_ab_y, e_bc_z), obs_f32_mul(e_ab_z, e_bc_y));
  const double ny = obs_f32_sub(obs_f32_mul(e_ab_z, e_bc_x), obs_f32_mul(e_ab_x, e_bc_z));
  const double nz = obs_f32_sub(obs_f32_mul(e_ab_x, e_bc_y), obs_f32_mul(e_ab_y, e_bc_x));
  const double plane_offset = -sat_detail::dot_f32(nx, ny, nz, fa, sa, ta);
  const double near_x = (nx > 0.0) ? -hx : hx;
  const double near_y = (ny > 0.0) ? -hy : hy;
  const double near_z = (nz > 0.0) ? -hz : hz;
  if (obs_f32_add(sat_detail::dot_f32(nx, ny, nz, near_x, near_y, near_z), plane_offset) > 0.0) {
    return false;
  }
  return obs_f32_add(sat_detail::dot_f32(nx, ny, nz, -near_x, -near_y, -near_z), plane_offset) >= 0.0;
}

constexpr int32_t KART_MOVING_ROAD_RAY_TAG_BASE = -2000000;
KART_OBS_HD KART_OBS_INLINE bool obs_is_moving_road_ray_idx(int32_t idx) {
  return idx <= KART_MOVING_ROAD_RAY_TAG_BASE;
}
KART_OBS_HD KART_OBS_INLINE int32_t obs_decode_moving_road_ray_idx(int32_t idx) {
  return KART_MOVING_ROAD_RAY_TAG_BASE - idx;
}

KART_OBS_HD KART_OBS_INLINE bool obs_moving_road_bounds_overlap_obb(
    const MovingRoadRuntimeStateABI& state, const ObsObbBox& box) {
  const double margin = obs_f32(0.01);
  const double ex = obs_f32_add(obs_f32_add(
      obs_f32_mul(obs_abs(box.axes[0].x), box.half_extents[0]),
      obs_f32_mul(obs_abs(box.axes[1].x), box.half_extents[1])),
      obs_f32_mul(obs_abs(box.axes[2].x), box.half_extents[2]));
  const double ey = obs_f32_add(obs_f32_add(
      obs_f32_mul(obs_abs(box.axes[0].y), box.half_extents[0]),
      obs_f32_mul(obs_abs(box.axes[1].y), box.half_extents[1])),
      obs_f32_mul(obs_abs(box.axes[2].y), box.half_extents[2]));
  const double ez = obs_f32_add(obs_f32_add(
      obs_f32_mul(obs_abs(box.axes[0].z), box.half_extents[0]),
      obs_f32_mul(obs_abs(box.axes[1].z), box.half_extents[1])),
      obs_f32_mul(obs_abs(box.axes[2].z), box.half_extents[2]));
  return !(state.bounds_max[0] < box.center.x - ex - margin || box.center.x + ex + margin < state.bounds_min[0] ||
           state.bounds_max[1] < box.center.y - ey - margin || box.center.y + ey + margin < state.bounds_min[1] ||
           state.bounds_max[2] < box.center.z - ez - margin || box.center.z + ez + margin < state.bounds_min[2]);
}

KART_OBS_HD KART_OBS_NOINLINE bool obs_hook_moving_road_ray(
    int32_t env_id, const ObstaclesSceneView& scene, const ObstaclesEnvView& env,
    float ox, float oy, float oz, float mx, float my, float mz, bool include_walls,
    float* best_fraction, int32_t* best_index, int physics_version = 2) {
  if (scene.num_moving_road_triangles <= 0 || !env.moving_road_tris ||
      !env.moving_road_bind_states || !best_fraction || !best_index)
    return false;
  const ObstacleTriangleABI* tris = env.moving_road_tris +
      static_cast<size_t>(env_id) * scene.num_moving_road_triangles;
  const MovingRoadRuntimeStateABI* bounds = env.moving_road_bind_states +
      static_cast<size_t>(env_id) * scene.num_moving_road_triangles;
  const ObsVec3 origin = obs_vec(ox, oy, oz), movement = obs_vec(mx, my, mz);
  const double end_x = obs_f32_add(ox, mx), end_y = obs_f32_add(oy, my), end_z = obs_f32_add(oz, mz);
  const double margin = obs_f32(0.01);
  const double ray_min_x = obs_f32_sub(obs_min(ox, end_x), margin);
  const double ray_min_y = obs_f32_sub(obs_min(oy, end_y), margin);
  const double ray_min_z = obs_f32_sub(obs_min(oz, end_z), margin);
  const double ray_max_x = obs_f32_add(obs_max(ox, end_x), margin);
  const double ray_max_y = obs_f32_add(obs_max(oy, end_y), margin);
  const double ray_max_z = obs_f32_add(obs_max(oz, end_z), margin);
  double best = obs_isfinite(*best_fraction) ? static_cast<double>(*best_fraction) : obs_infinity();
  int32_t best_road = -1;
  for (int32_t i = 0; i < scene.num_moving_road_triangles; ++i) {
    if (bounds[i].bounds_max[0] < ray_min_x || ray_max_x < bounds[i].bounds_min[0] ||
        bounds[i].bounds_max[1] < ray_min_y || ray_max_y < bounds[i].bounds_min[1] ||
        bounds[i].bounds_max[2] < ray_min_z || ray_max_z < bounds[i].bounds_min[2]) continue;
    const ObstacleTriangleABI& tri = tris[i];
    if (!include_walls && obs_abs(static_cast<double>(tri.normal[1])) < 0.6499999761581421) continue;
    double fraction = 0.0;
    if (!obs_ray_triangle_fraction(tri.a, tri.ab, tri.ac, origin, movement, &fraction, physics_version) || fraction > best)
      continue;
    best = fraction;
    best_road = i;
  }
  if (best_road < 0) return false;
  *best_fraction = obs_to_f32(best);
  *best_index = KART_MOVING_ROAD_RAY_TAG_BASE - best_road;
  return true;
}

KART_OBS_HD KART_OBS_INLINE bool obs_moving_road_overlaps_obb(
    int32_t env_id, const ObstaclesSceneView& scene, const ObstaclesEnvView& env,
    const ObsObbBox& box, int32_t* out_hits) {
  if (out_hits) *out_hits = 0;
  if (scene.num_moving_road_triangles <= 0 || !env.moving_road_tris ||
      !env.moving_road_bind_states) return false;
  const ObstacleTriangleABI* tris = env.moving_road_tris +
      static_cast<size_t>(env_id) * scene.num_moving_road_triangles;
  const MovingRoadRuntimeStateABI* bounds = env.moving_road_bind_states +
      static_cast<size_t>(env_id) * scene.num_moving_road_triangles;
  int32_t hits = 0;
  for (int32_t i = 0; i < scene.num_moving_road_triangles; ++i)
    if (obs_moving_road_bounds_overlap_obb(bounds[i], box) &&
        obs_triangle_intersects_obb(tris[i].a, tris[i].b, tris[i].c, box)) ++hits;
  if (out_hits) *out_hits = hits;
  return hits > 0;
}

// Parity trace helper for `world.queryObstacleObb(box)` (`trace-obstacles.ts:67-74`).
KART_OBS_HD KART_OBS_INLINE void obs_digest_obb_overlaps(
    int32_t env_id,
    const ObstaclesEnvView& env,
    const ObsObbBox& box,
    double* out_overlaps,
    uint32_t* out_hash_a,
    uint32_t* out_hash_b) {
  ObsDigest d;
  d.init();
  int32_t count = 0;
  if (env.committed_tri_count && env.committed_tris) {
    const int32_t n = env.committed_tri_count[env_id];
    const ObstacleTriangleABI* tris =
        env.committed_tris + static_cast<size_t>(env_id) * env.max_committed_tris;
    for (int32_t i = 0; i < n; ++i) {
      const ObstacleTriangleABI& tri = tris[i];
      if (!obs_triangle_intersects_obb(tri.a, tri.b, tri.c, box)) continue;
      d.mix_f32_vec(tri.normal);
      d.mix_f32_vec(tri.motion);
      d.mix(tri.vel_factor);
      d.mix(static_cast<double>(tri.press_mode));
      count += 1;
    }
  }
  *out_overlaps = static_cast<double>(count);
  *out_hash_a = d.a;
  *out_hash_b = d.b;
}

// ============================================================================
// Section 5: Kart-vs-Obstacle Collision Response, Crushers, Scale & Pads
//            (`driving_contact.cpp:482-660`, `driving_state.cpp:439-570`)
// ============================================================================

KART_OBS_HD KART_OBS_INLINE int32_t obs_visual_scale_mode(const ObstacleKartStateABI& kart) {
  const double c02 = obs_f32(0.2);
  if (kart.visual_scale_a[1] == c02) return 3;
  if (kart.visual_scale_a[0] == c02) return 2;
  if (kart.visual_scale_a[2] == c02) return 1;
  return 0;
}

KART_OBS_HD KART_OBS_INLINE void obs_set_visual_scale_mode(ObstacleKartStateABI& kart, double mode) {
  const double c12 = obs_f32(1.2);
  const double c02 = obs_f32(0.2);
  if (mode == 1.0) {
    kart.visual_scale_a[0] = c12;
    kart.visual_scale_a[1] = c12;
    kart.visual_scale_a[2] = c02;
  } else {
    kart.visual_scale_a[0] = c02;
    kart.visual_scale_a[1] = c12;
    kart.visual_scale_a[2] = c12;
  }
}

KART_OBS_HD KART_OBS_INLINE double obs_kart_scale_x(const ObstacleKartStateABI& kart) {
  return obs_d2f_mul(kart.shape_scale_x, kart.event_scale_primary[0]);
}
KART_OBS_HD KART_OBS_INLINE double obs_kart_scale_y(const ObstacleKartStateABI& kart) {
  return obs_d2f_mul(kart.shape_scale_y, kart.event_scale_primary[1]);
}
KART_OBS_HD KART_OBS_INLINE double obs_kart_raw_height(const ObstacleKartStateABI& kart) {
  return obs_d2f_mul(kart.raw_height, kart.event_scale_primary[2]);
}

KART_OBS_HD KART_OBS_INLINE ObsObbBox obs_make_secondary_collision_box(const ObstacleKartStateABI& kart) {
  const double height = obs_f32(obs_kart_raw_height(kart));
  const ObsVec3 up = obs_vec(kart.up[0], kart.up[1], kart.up[2]);
  const ObsVec3 v0 = obs_scale(up, height);
  ObsObbBox box;
  box.center = obs_vec(
      obs_d2f_add(kart.pos[0], v0.x),
      obs_d2f_add(kart.pos[1], v0.y),
      obs_d2f_add(kart.pos[2], v0.z));
  box.axes[0] = obs_vec(kart.right[0], kart.right[1], kart.right[2]);
  box.axes[1] = obs_vec(kart.forward[0], kart.forward[1], kart.forward[2]);
  box.axes[2] = up;
  box.half_extents[0] = obs_d2f_mul(kart.raw_half_width, obs_kart_scale_x(kart));
  box.half_extents[1] = obs_d2f_mul(kart.raw_half_length, obs_kart_scale_y(kart));
  box.half_extents[2] = obs_f32_mul(obs_f32(0.699999988079071), height);
  return box;
}

KART_OBS_HD KART_OBS_INLINE void obs_preserve_drift_charge(ObstacleKartStateABI& kart, bool charger_collision) {
  (void)charger_collision;
  if (kart.drift_gauge_reset == 0.0 || obs_isnan(kart.drift_gauge_reset)) return;
  const double preserve = obs_f32(kart.drift_gauge_preserve_pct);
  if (preserve == 0.0) {
    kart.drift_tail_latch = 0;
    kart.drift_gauge_window = 0;
    kart.drift_gauge_elapsed = 0.0;
  } else {
    kart.tacho_gauge_preserve_marker = (kart.pending_gauge > 0.0) ? 1 : 0;
  }
  kart.pending_gauge = obs_d2f_mul(kart.pending_gauge, preserve);
}

KART_OBS_HD KART_OBS_INLINE ObsVec3 obs_wall_recoil(
    ObstacleKartStateABI& kart, const ObsVec3& incoming, const ObsVec3& lateral_vel) {
  const double impact = obs_road_length(incoming);
  if (impact > obs_f32(10.0)) kart.strong_lateral_collision = 1;
  kart.collision_motion_hit = 1;
  kart.collision_motion_strength = obs_max(kart.collision_motion_strength, impact);
  kart.collision_audio_strength = obs_max(kart.collision_audio_strength, impact);
  const double slide_speed = obs_road_length(lateral_vel);
  const double lat_recoil = obs_min(
      obs_f32_mul(obs_f32(1.5), impact),
      obs_f32_mul(obs_f32(0.6000000238418579), slide_speed));
  const ObsVec3 slide_dir = (slide_speed > 0.0)
      ? obs_vec(
            obs_f32_div(lateral_vel.x, slide_speed),
            obs_f32_div(lateral_vel.y, slide_speed),
            obs_f32_div(lateral_vel.z, slide_speed))
      : obs_vec(0.0, 0.0, 0.0);
  ObsVec3 recoil = obs_sub(obs_scale(incoming, obs_f32(-1.5)), obs_scale(slide_dir, lat_recoil));
  recoil.y = 0.0;
  return recoil;
}

KART_OBS_HD KART_OBS_INLINE void obs_apply_high_contact_angular(
    ObstacleKartStateABI& kart, const ObsVec3& normal) {
  const ObsVec3 up = obs_vec(kart.up[0], kart.up[1], kart.up[2]);
  const ObsVec3 right = obs_vec(kart.right[0], kart.right[1], kart.right[2]);
  const ObsVec3 fwd = obs_vec(kart.forward[0], kart.forward[1], kart.forward[2]);
  const ObsVec3 axis = obs_cross(normal, up);
  const double c01 = obs_f32(0.1);
  kart.ang_vel[0] = obs_d2f_sub(kart.ang_vel[0], obs_f32_mul(obs_road_dot(axis, right), c01));
  kart.ang_vel[2] = obs_d2f_sub(kart.ang_vel[2], obs_f32_mul(obs_road_dot(axis, fwd), c01));
}

KART_OBS_HD KART_OBS_INLINE void obs_apply_wall_contact_angular(
    ObstacleKartStateABI& kart, const ObsVec3& normal) {
  const ObsVec3 fwd = obs_vec(kart.forward[0], kart.forward[1], kart.forward[2]);
  const ObsVec3 right = obs_vec(kart.right[0], kart.right[1], kart.right[2]);
  const ObsVec3 vel = obs_vec(kart.vel[0], kart.vel[1], kart.vel[2]);
  const double fwd_contact = obs_road_dot(normal, fwd);
  const double right_contact = obs_road_dot(normal, right);
  const double half_impact = obs_abs(obs_f32_mul(obs_road_dot(normal, vel), obs_f32(0.5)));
  const double impulse_scale = obs_min(obs_f32(30.0), obs_max(obs_f32(1.0), half_impact));
  const double yaw = (obs_abs(obs_f32_mul(fwd_contact, obs_f32(0.8))) <= obs_abs(right_contact))
      ? obs_f32_mul(obs_f32_mul(fwd_contact, (right_contact <= 0.0) ? 1.0 : -1.0), impulse_scale)
      : obs_f32_mul(obs_f32_mul(right_contact, (fwd_contact <= 0.0) ? -1.0 : 1.0), impulse_scale);
  const ObsVec3 impulse = obs_vec(0.0, yaw, 0.0);
  const ObsVec3 ang = obs_vec(kart.ang_vel[0], kart.ang_vel[1], kart.ang_vel[2]);
  if (obs_road_dot(impulse, ang) <= 1.0) {
    kart.ang_vel[0] = obs_d2f_add(kart.ang_vel[0], impulse.x);
    kart.ang_vel[1] = obs_d2f_add(kart.ang_vel[1], impulse.y);
    kart.ang_vel[2] = obs_d2f_add(kart.ang_vel[2], impulse.z);
  }
}

KART_OBS_HD KART_OBS_INLINE void obs_activate_hard_press(ObstacleKartStateABI& kart) {
  kart.press_state = 1.0;
  obs_set_visual_scale_mode(kart, 1.0);
  kart.obstacle_suppression_rem_ms = 500.0;
  kart.press_protected_1c0 = 1;
  kart.vel[0] = 0.0;
  kart.vel[1] = 0.0;
  kart.vel[2] = 0.0;
  kart.ang_vel[0] = 0.0;
  kart.ang_vel[1] = 0.0;
  kart.ang_vel[2] = 0.0;
  kart.collision_response_mag_b6c = 0.0;
  kart.obstacle_suppression_latch = 1;
}

KART_OBS_HD KART_OBS_INLINE void obs_activate_directional_press(ObstacleKartStateABI& kart, double mode) {
  kart.press_state = mode;
  obs_set_visual_scale_mode(kart, mode);
  kart.obstacle_suppression_rem_ms = 2000.0;
  kart.automatic_reset_request = 1;
}

// Forward declaration for high-contact rail capture call (`driving_contact.cpp:521`).
KART_OBS_HD KART_OBS_INLINE void obs_capture_vehicle_rail(
    int32_t env_id,
    const ObstaclesSceneView& scene,
    ObstaclesEnvView& env,
    ObstacleKartStateABI& kart,
    double seconds);

// Resolves kart secondary OBB against committed `ObstacleSurface` (`driving_contact.cpp:482-548`).
KART_OBS_HD KART_OBS_NOINLINE bool obs_resolve_vehicle_obstacle_collisions(
    int32_t env_id,
    const ObstaclesSceneView& scene,
    ObstaclesEnvView& env,
    ObstacleKartStateABI& kart) {
  kart.giant_obstacle_low_hit = 0;
  if (kart.obstacle_suppression_latch != 0) return false;
  if (!env.committed_tri_count || !env.committed_tris) return false;
  const int32_t count = env.committed_tri_count[env_id];
  if (count <= 0) return false;

  const ObsObbBox box = obs_make_secondary_collision_box(kart);
  const ObstacleTriangleABI* tris =
      env.committed_tris + static_cast<size_t>(env_id) * env.max_committed_tris;

  bool response_hit = false;
  bool positive_dir = false;
  bool negative_dir = false;

  for (int32_t i = 0; i < count; ++i) {
    const ObstacleTriangleABI& obstacle = tris[i];
    if (!obs_triangle_intersects_obb(obstacle.a, obstacle.b, obstacle.c, box)) continue;

    const ObsVec3 normal = obs_scale(
        obs_vec(obstacle.normal[0], obstacle.normal[1], obstacle.normal[2]), 1.0);
    const ObsVec3 motion = obs_scale(
        obs_vec(obstacle.motion[0], obstacle.motion[1], obstacle.motion[2]),
        obs_f32(obstacle.vel_factor));
    const bool driven_into_surface =
        obs_f32_add(obs_f32_mul(motion.x, normal.x), obs_f32_mul(motion.z, normal.z)) < -0.7;
    const ObsVec3 velocity = obs_vec(kart.vel[0], kart.vel[1], kart.vel[2]);

    bool resolved = false;
    ObsVec3 incoming = obs_vec();
    ObsVec3 lateral_vel = obs_vec();

    if (driven_into_surface) {
      if (obs_road_dot(normal, velocity) < 0.0) {
        const ObsVec3 half_vel = obs_scale(velocity, 0.5);
        incoming = obs_scale(normal, obs_road_dot(normal, half_vel));
        lateral_vel = obs_sub(half_vel, incoming);
        resolved = true;
      }
    } else {
      const ObsVec3 rel_vel = obs_sub(velocity, obs_scale(motion, 1.6180000305175781));
      if (obs_road_dot(normal, rel_vel) < 0.0) {
        incoming = obs_scale(normal, obs_road_dot(normal, rel_vel));
        lateral_vel = obs_sub(velocity, incoming);
        resolved = true;
      }
    }

    if (resolved) {
      response_hit = true;
      if (normal.y > 0.6499999761581421) {
        const ObsVec3 fwd = obs_vec(kart.forward[0], kart.forward[1], kart.forward[2]);
        const double rebound = obs_f32_mul(obs_f32(0.699999988079071), obs_abs(obs_road_dot(normal, fwd)));
        const ObsVec3 next_v = obs_sub(lateral_vel, obs_scale(incoming, rebound));
        kart.vel[0] = next_v.x;
        kart.vel[1] = next_v.y;
        kart.vel[2] = next_v.z;
        kart.collision_response_mag_b6c = obs_road_length(incoming);
        obs_apply_high_contact_angular(kart, normal);
        if (env.rail_states) obs_capture_vehicle_rail(env_id, scene, env, kart, 0.0);
      } else {
        kart.giant_obstacle_low_hit = 1;
        obs_preserve_drift_charge(kart, false);
        const ObsVec3 recoil = obs_wall_recoil(kart, incoming, lateral_vel);
        kart.vel[0] = obs_d2f_add(kart.vel[0], recoil.x);
        kart.vel[1] = obs_d2f_add(kart.vel[1], recoil.y);
        kart.vel[2] = obs_d2f_add(kart.vel[2], recoil.z);
        obs_apply_wall_contact_angular(kart, normal);
      }
      kart.steering_envelope = 0.0;
    }

    if (obstacle.press_mode == KART_OBS_PRESS_HARD_STOP) {
      obs_activate_hard_press(kart);
      continue;
    }
    if (obstacle.press_mode == KART_OBS_PRESS_DIRECTIONAL) {
      if ((motion.z > 0.0 && motion.x == 0.0 && motion.y == 0.0) ||
          (motion.x < 0.0 && motion.z == 0.0 && motion.y == 0.0)) {
        positive_dir = true;
      }
      if ((motion.z < 0.0 && motion.x == 0.0 && motion.y == 0.0) ||
          (motion.x > 0.0 && motion.z == 0.0 && motion.y == 0.0)) {
        negative_dir = true;
      }
      if (motion.y < -50.0 && motion.x < obs_f32(0.01) && motion.z == 0.0) {
        if (obs_visual_scale_mode(kart) == 0) obs_activate_directional_press(kart, 1.0);
      } else if ((obs_abs(motion.x) > 0.0 || obs_abs(motion.z) > 0.0) &&
                 positive_dir && negative_dir && obs_visual_scale_mode(kart) == 0) {
        obs_activate_directional_press(kart, 2.0);
      }
    }
  }
  return response_hit;
}

KART_OBS_HD KART_OBS_INLINE void obs_update_obstacle_reset_timer(
    ObstacleKartStateABI& kart, bool collided, double seconds) {
  if (!collided) {
    kart.auto_reset_obstacle_time = 0.0;
    return;
  }
  const double next = obs_d2f_add(kart.auto_reset_obstacle_time, seconds);
  if (next > obs_f32(0.4)) kart.automatic_reset_request = 1;
  kart.auto_reset_obstacle_time = next;
}

KART_OBS_HD KART_OBS_INLINE void obs_advance_obstacle_suppression(
    ObstacleKartStateABI& kart, double elapsed_ms) {
  if (kart.obstacle_suppression_rem_ms <= 0.0) return;
  kart.obstacle_suppression_rem_ms = obs_max(
      0.0, obs_dsub_rn(kart.obstacle_suppression_rem_ms, obs_max(0.0, obs_trunc(elapsed_ms))));
  if (kart.obstacle_suppression_rem_ms != 0.0) return;
  if (kart.race_motion_locked == 0) kart.press_protected_1c0 = 0;
  kart.press_state = 0.0;
  kart.obstacle_suppression_latch = 0;
  if (obs_visual_scale_mode(kart) != 0) kart.visual_scale_restore_pending = 1;
}

KART_OBS_HD KART_OBS_INLINE double obs_event_scale_blend(
    double from, double to, double w0, double w1, double progress, double remaining) {
  const double seventh = obs_f32_div(obs_d2f_sub(to, from), 7.0);
  const double first = obs_d2f_add(obs_f32_mul(seventh, obs_f32(w0)), from);
  const double second = obs_d2f_add(obs_f32_mul(seventh, obs_f32(w1)), from);
  return obs_f32_add(obs_f32_mul(second, progress), obs_f32_mul(first, remaining));
}

KART_OBS_HD KART_OBS_INLINE void obs_load_event_scale_kf(
    int idx, double& kt, double& kx, double& ky, double& kz) {
  switch (idx) {
    case 0: kt = 0.0; kx = 1.0; ky = 1.0; kz = 1.0; return;
    case 1: kt = 400.0; kx = 7.0; ky = 7.0; kz = 7.0; return;
    case 2: kt = 500.0; kx = 9.0; ky = 7.0; kz = 5.0; return;
    case 3: kt = 600.0; kx = 5.0; ky = 7.0; kz = 9.0; return;
    case 4: kt = 700.0; kx = 8.0; ky = 7.0; kz = 6.0; return;
    case 5: kt = 800.0; kx = 6.0; ky = 7.0; kz = 8.0; return;
    case 6: kt = 850.0; kx = 7.5; ky = 7.0; kz = 6.5; return;
    case 7: kt = 900.0; kx = 7.0; ky = 7.0; kz = 7.0; return;
    default: kt = 950.0; kx = 7.0; ky = 7.0; kz = 7.0; return;
  }
}

KART_OBS_HD KART_OBS_INLINE void obs_load_visual_pulse_kf(
    int idx, double& kt, double& kx, double& ky, double& kz) {
  switch (idx) {
    case 0: kt = 0.0; kx = 0.8999999761581421; ky = 0.8999999761581421; kz = 1.399999976158142; return;
    case 1: kt = 100.0; kx = 1.399999976158142; ky = 1.0; kz = 0.6000000238418579; return;
    case 2: kt = 200.0; kx = 0.699999988079071; ky = 1.0; kz = 1.2999999523162842; return;
    case 3: kt = 300.0; kx = 1.100000023841858; ky = 1.0; kz = 0.8999999761581421; return;
    case 4: kt = 400.0; kx = 0.800000011920929; ky = 1.0; kz = 1.2000000476837158; return;
    case 5: kt = 500.0; kx = 1.2000000476837158; ky = 1.0; kz = 0.800000011920929; return;
    default: kt = 600.0; kx = 1.2000000476837158; ky = 1.2000000476837158; kz = 1.2000000476837158; return;
  }
}

KART_OBS_HD KART_OBS_NOINLINE void obs_update_vehicle_scale_mode(
    ObstacleKartStateABI& kart, double now_ms) {
  const double now = static_cast<double>(obs_to_uint32(now_ms));

  // 1. `updateVehicleEventScale` (`driving_state.cpp:517-557`)
  if (kart.event_scale_mode == 1) {
    if (kart.event_scale_anchor_ms == 0.0) {
      kart.event_scale_anchor_ms = now;
      kart.event_scale_duration_ms = 950.0;
      #pragma unroll
      for (int a = 0; a < 3; ++a) {
        kart.event_scale_start[a] = kart.event_scale_primary[a];
        kart.event_scale_secondary[a] = kart.event_scale_start[a];
      }
    }
    const double u_elapsed = static_cast<double>(obs_to_uint32(obs_dsub_rn(now, kart.event_scale_anchor_ms)));
    const double elapsed = (u_elapsed > 950.0) ? 950.0 : obs_max(0.0, obs_dsub_rn(now, kart.event_scale_anchor_ms));
    if (elapsed >= 950.0) {
      #pragma unroll
      for (int a = 0; a < 3; ++a) kart.event_scale_primary[a] = kart.event_scale_target[a];
    } else {
      int idx = 0;
      if (elapsed > 400.0) idx = 1;
      if (elapsed > 500.0) idx = 2;
      if (elapsed > 600.0) idx = 3;
      if (elapsed > 700.0) idx = 4;
      if (elapsed > 800.0) idx = 5;
      if (elapsed > 850.0) idx = 6;
      if (elapsed > 900.0) idx = 7;
      double f0 = 0.0, f1 = 1.0, f2 = 1.0, f3 = 1.0;
      double s0 = 950.0, s1 = 7.0, s2 = 7.0, s3 = 7.0;
      obs_load_event_scale_kf(idx, f0, f1, f2, f3);
      obs_load_event_scale_kf((idx + 1 < 8) ? (idx + 1) : 8, s0, s1, s2, s3);
      const double progress = obs_f32_div(obs_d2f_sub(elapsed, f0), obs_d2f_sub(s0, f0));
      const double remaining = obs_f32_sub(1.0, progress);
      kart.event_scale_primary[0] = obs_event_scale_blend(
          kart.event_scale_start[0], kart.event_scale_target[0], f1, s1, progress, remaining);
      kart.event_scale_primary[1] = obs_event_scale_blend(
          kart.event_scale_start[1], kart.event_scale_target[1], f2, s2, progress, remaining);
      kart.event_scale_primary[2] = obs_event_scale_blend(
          kart.event_scale_start[2], kart.event_scale_target[2], f3, s3, progress, remaining);
    }
    const double sec_elapsed = obs_min(elapsed, 600.0);
    const double sec_prog = obs_f32_div(obs_f32(sec_elapsed), 600.0);
    const double sec_rem = obs_f32_sub(1.0, sec_prog);
    #pragma unroll
    for (int a = 0; a < 3; ++a) {
      kart.event_scale_secondary[a] = obs_f32_add(
          obs_d2f_mul(kart.event_scale_target[a], sec_prog),
          obs_d2f_mul(kart.event_scale_start[a], sec_rem));
    }
    if (!(u_elapsed <= 950.0)) {
      kart.event_scale_anchor_ms = 0.0;
      kart.event_scale_mode = 0;
    }
  }

  // 2. `updateVehicleVisualScale` (`driving_state.cpp:477-503`)
  if (kart.visual_scale_restore_pending != 0 ||
      (kart.has_visual_scale_anchor != 0 && kart.visual_scale_anchor_ms == 0.0)) {
    kart.visual_scale_restore_pending = 0;
    kart.has_visual_scale_anchor = 1;
    kart.visual_scale_anchor_ms = now;
  }
  if (kart.has_visual_scale_anchor == 0) return;
  const double elapsed = obs_min(600.0, obs_max(0.0, obs_dsub_rn(now, kart.visual_scale_anchor_ms)));
  int idx = 0;
  if (elapsed > 100.0) idx = 1;
  if (elapsed > 200.0) idx = 2;
  if (elapsed > 300.0) idx = 3;
  if (elapsed > 400.0) idx = 4;
  if (elapsed > 500.0) idx = 5;
  if (elapsed > 600.0) idx = 6;
  double st0 = 0.0, st1 = 1.0, st2 = 1.0, st3 = 1.0;
  double en0 = 600.0, en1 = 1.0, en2 = 1.0, en3 = 1.0;
  obs_load_visual_pulse_kf(idx, st0, st1, st2, st3);
  obs_load_visual_pulse_kf((idx + 1 < 6) ? (idx + 1) : 6, en0, en1, en2, en3);
  const double dur = obs_dsub_rn(en0, st0);
  const double prog = (dur == 0.0) ? 0.0 : obs_f32_div(obs_d2f_sub(elapsed, st0), obs_f32(dur));
  const double rem = obs_f32_sub(1.0, prog);
  kart.visual_scale_a[0] = obs_f32_add(obs_d2f_mul(en1, prog), obs_d2f_mul(st1, rem));
  kart.visual_scale_a[1] = obs_f32_add(obs_d2f_mul(en2, prog), obs_d2f_mul(st2, rem));
  kart.visual_scale_a[2] = obs_f32_add(obs_d2f_mul(en3, prog), obs_d2f_mul(st3, rem));
  if (kart.visual_scale_a[0] >= 1.0 && kart.visual_scale_a[1] >= 1.0 && kart.visual_scale_a[2] >= 1.0) {
    kart.visual_scale_a[0] = 1.0;
    kart.visual_scale_a[1] = 1.0;
    kart.visual_scale_a[2] = 1.0;
    kart.has_visual_scale_anchor = 0;
  }
}

KART_OBS_HD KART_OBS_INLINE void obs_update_vehicle_event_gravity(
    ObstacleKartStateABI& kart, double now_ms) {
  const double now = static_cast<double>(obs_to_uint32(now_ms));
  if (kart.gravity_divisor != 1.0 && kart.gravity_anchor_ms == 0.0) {
    kart.gravity_anchor_ms = now;
    return;
  }
  if (obs_to_uint32(obs_dsub_rn(now, kart.gravity_anchor_ms)) <= 1000u ||
      kart.gravity_divisor == 1.0 || kart.wheels_grounded == 0) {
    return;
  }
  kart.gravity_divisor = 1.0;
  kart.gravity_anchor_ms = 0.0;
}

// Forward declaration for pad jump release -> rail mode 6.
KART_OBS_HD KART_OBS_INLINE void obs_request_vehicle_motion_mode(
    RailEnvStateABI* rail, ObstacleKartStateABI& kart, bool lift_from_rail, int32_t next_mode);

// Boost / Jump / Pull road pad consumer evaluation (`driving_tires.cpp:264-377`, `driving_core.cpp:396`).
// `PadConsumerABI::params` convention packed by `obstacles_pack.py`:
//   - BS: `params[0] = strength` (`f32((high + low) * 3)`)
//   - JM: `params[0] = vertical`, `params[1] = directional`
//   - DJ: `params[0..2] = (vx, vz_game, -vy_game)`
//   - BH: `params[0] = strength`, `params[1..3] = target.(x, y, z)`
//   - MZ: `params[0] = strength`, `params[1..3] = target.(x, 0, z)`
KART_OBS_HD KART_OBS_NOINLINE void obs_apply_pad_consumer(
    const PadConsumerABI& pad,
    RailEnvStateABI* rail_state,
    ObstacleKartStateABI& kart,
    double seconds,
    ObsVec3& inout_force) {
  if (pad.kind == KART_PAD_BCHARGE) {
    const double limit = obs_f32(obs_max(kart.drift_max_gauge, 1.0));
    kart.committed_gauge = obs_f32(obs_min(limit, obs_d2f_add(kart.committed_gauge, obs_f32(1.6))));
    return;
  }
  if (pad.kind == KART_PAD_RESET_KR) {
    kart.automatic_reset_request = 1;
    return;
  }
  if (pad.kind == KART_PAD_BH) {
    const double strength = obs_f32(pad.params[0]);
    const ObsVec3 target = obs_vec(pad.params[1], pad.params[2], pad.params[3]);
    const ObsVec3 offset = obs_sub(target, obs_vec(kart.pos[0], kart.pos[1], kart.pos[2]));
    const double dist = obs_road_length(offset);
    const ObsVec3 unit = (dist != 0.0)
        ? obs_vec(obs_f32_div(offset.x, dist), obs_f32_div(offset.y, dist), obs_f32_div(offset.z, dist))
        : offset;
    const ObsVec3 inv_d = obs_vec(obs_f32_div(unit.x, dist), obs_f32_div(unit.y, dist), obs_f32_div(unit.z, dist));
    ObsVec3 acc = obs_scale(inv_d, obs_f32_mul(strength, 25.0));
    acc.y = 0.0;
    kart.vel[0] = obs_d2f_add(kart.vel[0], acc.x);
    kart.vel[1] = obs_d2f_add(kart.vel[1], acc.y);
    kart.vel[2] = obs_d2f_add(kart.vel[2], acc.z);
  } else if (pad.kind == KART_PAD_MZ) {
    const double strength = obs_f32(pad.params[0]);
    ObsVec3 offset = obs_sub(
        obs_vec(pad.params[1], 0.0, pad.params[3]),
        obs_vec(kart.pos[0], kart.pos[1], kart.pos[2]));
    offset.y = 0.0;
    kart.vel[0] = obs_f32_mul(offset.x, strength);
    kart.vel[1] = obs_f32_mul(offset.y, strength);
    kart.vel[2] = obs_f32_mul(offset.z, strength);
    kart.road_action_code = 16;
  } else if (pad.kind == KART_PAD_BS) {
    const double strength = obs_f32(pad.params[0]);
    const ObsVec3 vel = obs_vec(kart.vel[0], kart.vel[1], kart.vel[2]);
    const double speed = obs_road_length(vel);
    const ObsVec3 cur_dir = (speed > 0.0)
        ? obs_vec(obs_f32_div(vel.x, speed), obs_f32_div(vel.y, speed), obs_f32_div(vel.z, speed))
        : obs_vec(0.0, 0.0, 0.0);
    const ObsVec3 aux = obs_vec(kart.wheels_aux_dir[0], kart.wheels_aux_dir[1], kart.wheels_aux_dir[2]);
    const ObsVec3 wanted = obs_scale(aux, strength);
    const ObsVec3 cur = obs_scale(obs_scale(cur_dir, strength), obs_f32(0.699999988079071));
    inout_force = obs_sub(wanted, cur);
    kart.road_action_code = 13;
  }

  const double elapsed = obs_f32(seconds);
  kart.road_cooldown = (elapsed <= kart.road_cooldown) ? obs_d2f_sub(kart.road_cooldown, elapsed) : 0.0;
  if (kart.road_cooldown != 0.0) return;

  const double jump_cd = obs_f32(0.30000001192092896);
  if (pad.kind == KART_PAD_JM) {
    const ObsVec3 aux = obs_vec(kart.wheels_aux_dir[0], kart.wheels_aux_dir[1], kart.wheels_aux_dir[2]);
    const ObsVec3 dv = obs_add(obs_scale(obs_vec(0.0, 1.0, 0.0), pad.params[0]), obs_scale(aux, pad.params[1]));
    kart.vel[0] = obs_d2f_add(kart.vel[0], dv.x);
    kart.vel[1] = obs_d2f_add(kart.vel[1], dv.y);
    kart.vel[2] = obs_d2f_add(kart.vel[2], dv.z);
    kart.road_cooldown = jump_cd;
    kart.road_action_code = 14;
    obs_request_vehicle_motion_mode(rail_state, kart, false, KART_RAIL_MODE_RELEASE_6);
  } else if (pad.kind == KART_PAD_DJ) {
    kart.vel[0] = obs_f32(pad.params[0]);
    kart.vel[1] = obs_f32(pad.params[1]);
    kart.vel[2] = obs_f32(pad.params[2]);
    kart.road_cooldown = jump_cd;
    kart.road_action_code = 15;
    obs_request_vehicle_motion_mode(rail_state, kart, false, KART_RAIL_MODE_RELEASE_6);
  }
}

// ============================================================================
// Section 6: Complete 3D Rails & Spline State Machine
//            (`world.cpp:175-535`, `driving_state.cpp:804-1055`, `driving_tires.cpp:429-610`)
// ============================================================================

struct ObsRouteSample {
  bool sampled;
  int32_t section_idx;
  int32_t surface_includes_rail;
  ObsVec3 point;
  ObsVec3 direction;
  ObsVec3 up;
};

KART_OBS_HD KART_OBS_INLINE double obs_route_length(const ObsVec3& v) {
  const double x2 = obs_d2f_mul(v.x, v.x);
  const double z2 = obs_d2f_mul(v.z, v.z);
  const double y2 = obs_d2f_mul(v.y, v.y);
  return obs_f32_sqrt(obs_f32_add(obs_f32_add(x2, z2), y2));
}

KART_OBS_HD KART_OBS_INLINE ObsVec3 obs_route_unit(const ObsVec3& v) {
  const double len = obs_route_length(v);
  if (len == 0.0) return obs_vec(1.0, 1.0, -1.0);
  const double neg_z = obs_f32(-v.z);
  return obs_vec(obs_d2f_div(v.x, len), obs_d2f_div(v.y, len), obs_f32(-obs_f32_div(neg_z, len)));
}

KART_OBS_HD KART_OBS_INLINE double obs_project_section_distance(
    const ObsVec3& pos, const ObstaclesSceneView& scene, int32_t sec_idx) {
  if (sec_idx < 0 || sec_idx >= scene.num_rail_sections) return 0.0;
  const RailSectionABI& sec = scene.rail_sections[sec_idx];
  const int32_t count = sec.frame_count;
  if (count <= 0) return 0.0;
  const RailFrameABI* frames = scene.rail_frames + sec.frame_start;

  int32_t after = 0;
  while (after < count) {
    const ObsVec3 fp = obs_vec(frames[after].position[0], frames[after].position[1], frames[after].position[2]);
    const ObsVec3 ff = obs_vec(frames[after].forward[0], frames[after].forward[1], frames[after].forward[2]);
    if (obs_route_dot(obs_sub(pos, fp), ff) < 0.0) break;
    after += 1;
  }
  if (after == 0) return 0.0;

  double distance = 0.0;
  int32_t before = 0;
  while (before + 1 < after) {
    const ObsVec3 p0 = obs_vec(frames[before].position[0], frames[before].position[1], frames[before].position[2]);
    const ObsVec3 p1 = obs_vec(frames[before + 1].position[0], frames[before + 1].position[1], frames[before + 1].position[2]);
    distance = obs_f32_add(distance, obs_f32(obs_route_length(obs_sub(p1, p0))));
    before += 1;
  }

  const ObsVec3 pb = obs_vec(frames[before].position[0], frames[before].position[1], frames[before].position[2]);
  const ObsVec3 fb = obs_vec(frames[before].forward[0], frames[before].forward[1], frames[before].forward[2]);
  double local = 0.0;
  if (after == count) {
    local = obs_route_dot(obs_sub(pos, pb), fb);
  } else {
    const ObsVec3 pa = obs_vec(frames[after].position[0], frames[after].position[1], frames[after].position[2]);
    const ObsVec3 seg = obs_sub(pa, pb);
    if (obs_route_length(seg) > obs_f32(0.10000000149011612)) {
      local = obs_route_dot(obs_sub(pos, pb), obs_route_unit(seg));
      if (local < 0.0) local = 0.0;
    } else {
      local = obs_route_dot(obs_sub(pos, pb), fb);
    }
  }
  distance = obs_f32_add(distance, obs_f32(local));
  return (distance > sec.length) ? sec.length : distance;
}

KART_OBS_HD KART_OBS_INLINE ObsRouteSample obs_sample_route(
    const ObstaclesSceneView& scene,
    int32_t start_sec,
    double start_local_dist,
    double lookahead,
    double outgoing_choice) {
  ObsRouteSample res;
  res.sampled = false;
  res.section_idx = start_sec;
  res.surface_includes_rail = 0;
  res.point = obs_vec();
  res.direction = obs_vec();
  res.up = obs_vec(0.0, 1.0, 0.0);
  if (start_sec < 0 || start_sec >= scene.num_rail_sections) return res;

  int32_t sec_idx = start_sec;
  double local_dist = start_local_dist;
  double remaining = obs_f32(obs_max(0.0, lookahead));
  int32_t guard = 0;
  while (remaining > 0.0 && guard++ < scene.num_rail_sections * 2 + 4) {
    const RailSectionABI& sec = scene.rail_sections[sec_idx];
    if (obs_d2f_add(local_dist, remaining) <= sec.length) break;
    const double rem_sec = obs_d2f_sub(sec.length, local_dist);
    remaining = obs_f32_sub(remaining, rem_sec);
    if (sec.out_edge_count <= 0) {
      remaining = 0.0;
      break;
    }
    const uint32_t choice = obs_to_uint32(outgoing_choice) % static_cast<uint32_t>(sec.out_edge_count);
    sec_idx = scene.rail_out_edges[sec.out_edge_start + static_cast<int32_t>(choice)].target_section;
    local_dist = 0.0;
  }
  local_dist = obs_d2f_add(local_dist, remaining);
  const RailSectionABI& sec = scene.rail_sections[sec_idx];
  res.section_idx = sec_idx;
  res.surface_includes_rail = sec.surface_includes_rail;
  const RailFrameABI* frames = scene.rail_frames + sec.frame_start;
  double preceding = 0.0;
  for (int32_t i = 0; i + 1 < sec.frame_count; ++i) {
    const ObsVec3 p0 = obs_vec(frames[i].position[0], frames[i].position[1], frames[i].position[2]);
    const ObsVec3 p1 = obs_vec(frames[i + 1].position[0], frames[i + 1].position[1], frames[i + 1].position[2]);
    const double seg_len = obs_route_length(obs_sub(p1, p0));
    const double end_dist = obs_f32_add(preceding, seg_len);
    if (local_dist >= preceding && local_dist <= end_dist) {
      const double frac = (seg_len > 0.0) ? obs_f32_div(obs_d2f_sub(local_dist, preceding), seg_len) : 0.0;
      const ObsVec3 f0 = obs_vec(frames[i].forward[0], frames[i].forward[1], frames[i].forward[2]);
      const ObsVec3 f1 = obs_vec(frames[i + 1].forward[0], frames[i + 1].forward[1], frames[i + 1].forward[2]);
      const ObsVec3 u0 = obs_vec(frames[i].up[0], frames[i].up[1], frames[i].up[2]);
      const ObsVec3 u1 = obs_vec(frames[i + 1].up[0], frames[i + 1].up[1], frames[i + 1].up[2]);
      res.sampled = true;
      res.point = obs_add(p0, obs_scale(obs_sub(p1, p0), frac));
      res.direction = obs_add(f0, obs_scale(obs_sub(f1, f0), frac));
      res.up = obs_add(u0, obs_scale(obs_sub(u1, u0), frac));
      return res;
    }
    preceding = end_dist;
  }
  return res;
}

KART_OBS_HD KART_OBS_INLINE bool obs_associate_route(
    const ObstaclesSceneView& scene, RailEnvStateABI& rail, const ObsVec3& pos) {
  const double rail_step = obs_f32(0.20000000298023224);
  const double route_tol = obs_f32(0.10000000149011612);
  int32_t selected = -1;
  double best_sq = 999999.0;

  for (int32_t s = 0; s < scene.num_rail_sections; ++s) {
    const RailSectionABI& sec = scene.rail_sections[s];
    const RailFrameABI* frames = scene.rail_frames + sec.frame_start;
    for (int32_t i = 0; i + 1 < sec.frame_count; ++i) {
      const ObsVec3 sp = obs_vec(frames[i].position[0], frames[i].position[1], frames[i].position[2]);
      const ObsVec3 ep = obs_vec(frames[i + 1].position[0], frames[i + 1].position[1], frames[i + 1].position[2]);
      const ObsVec3 su = obs_vec(frames[i].up[0], frames[i].up[1], frames[i].up[2]);
      const ObsVec3 eu = obs_vec(frames[i + 1].up[0], frames[i + 1].up[1], frames[i + 1].up[2]);
      const ObsVec3 rev = obs_sub(sp, ep);
      const ObsVec3 from_end = obs_sub(pos, ep);
      const double along_end = obs_physics_dot(rev, from_end);
      if (along_end < 0.0) {
        const double sq = obs_physics_dot(from_end, from_end);
        if (sq < best_sq && obs_physics_dot(eu, obs_add(from_end, obs_scale(eu, rail_step))) > -route_tol) {
          best_sq = sq;
          selected = -1;
        }
        continue;
      }
      const ObsVec3 from_start = obs_sub(pos, sp);
      if (obs_physics_dot(obs_scale(rev, -1.0), from_start) < 0.0) {
        const double sq = obs_physics_dot(from_start, from_start);
        if (sq < best_sq && obs_physics_dot(su, obs_add(from_start, obs_scale(su, rail_step))) > -route_tol) {
          best_sq = sq;
          selected = -1;
        }
        continue;
      }
      const double frac = obs_ddiv_rn(along_end, obs_physics_dot(rev, rev));
      const ObsVec3 foot = obs_add(ep, obs_scale(rev, frac));
      const ObsVec3 delta = obs_sub(pos, foot);
      const double sq = obs_physics_dot(delta, delta);
      if (sq < best_sq && obs_physics_dot(eu, obs_add(delta, obs_scale(eu, rail_step))) > -route_tol) {
        best_sq = sq;
        selected = s;
      }
    }
  }
  if (selected < 0) return false;
  rail.route_section = selected;
  rail.route_distance = obs_project_section_distance(pos, scene, selected);
  return true;
}

KART_OBS_HD KART_OBS_NOINLINE void obs_enter_vehicle_rail_mode(
    RailEnvStateABI& rail, const ObstacleKartStateABI& kart) {
  if (rail.motion_mode == KART_RAIL_MODE_LOCKED_ENTRY ||
      rail.motion_mode == KART_RAIL_MODE_LOCKED_CRUISE) {
    return;
  }
  rail.motion_mode = KART_RAIL_MODE_CAPTURE_WAIT;
  rail.rail_capture_delay = obs_f32(0.009999999776482582);
  rail.rail_capture_timeout = obs_f32(1.6180000305175781);
  const double speed_kmh = obs_d2f_mul(kart.body_speed, obs_f32(3.5999999046325684));
  if (speed_kmh < 100.0) {
    const double diff = obs_f32_sub(100.0, speed_kmh);
    rail.rail_capture_timeout = obs_f32_add(
        rail.rail_capture_timeout, obs_f32_div(obs_f32_mul(diff, diff), 1000.0));
  }
  #pragma unroll
  for (int i = 0; i < 9; ++i) rail.rail_rel_orient[i] = (i == 0 || i == 4 || i == 8) ? 1.0 : 0.0;
  rail.rail_scalar_0 = 0.0;
  rail.rail_scalar_1 = 0.0;
  rail.rail_scalar_2 = 0.0;
  rail.rail_bad_geometry_timer = 0.0;
}

KART_OBS_HD KART_OBS_INLINE void obs_request_vehicle_motion_mode(
    RailEnvStateABI* rail, ObstacleKartStateABI& kart, bool lift_from_rail, int32_t next_mode) {
  if (!rail) return;
  const int32_t prev = rail->motion_mode;
  if (lift_from_rail &&
      (prev == KART_RAIL_MODE_LOCKED_ENTRY || prev == KART_RAIL_MODE_LOCKED_CRUISE)) {
    kart.staged_ext_force[0] = obs_d2f_mul(kart.up[0], 600000.0);
    kart.staged_ext_force[1] = obs_d2f_mul(kart.up[1], 600000.0);
    kart.staged_ext_force[2] = obs_d2f_mul(kart.up[2], 600000.0);
  }
  if (prev != KART_RAIL_MODE_ROAD) {
    rail->rail_return_delay = obs_f32((next_mode == KART_RAIL_MODE_RELEASE_5) ? 1.0 : 0.10000000149011612);
    rail->motion_mode = next_mode;
  }
}

KART_OBS_HD KART_OBS_INLINE void obs_return_vehicle_to_road(
    const ObstaclesSceneView& scene,
    RailEnvStateABI& rail,
    ObstacleKartStateABI& kart,
    bool road_below_present,
    bool road_below_is_rail,
    double seconds) {
  if (rail.motion_mode != KART_RAIL_MODE_RELEASE_4 &&
      rail.motion_mode != KART_RAIL_MODE_RELEASE_5 &&
      rail.motion_mode != KART_RAIL_MODE_RELEASE_6) {
    return;
  }
  bool has_road = false;
  bool is_rail = false;
  if (kart.wheels_grounded != 0) {
    if (kart.wheels_road_pad_idx >= 0 && kart.wheels_road_pad_idx < scene.num_pad_consumers) {
      has_road = true;
      is_rail = (scene.pad_consumers[kart.wheels_road_pad_idx].rail_cfg_idx >= 0);
    }
  } else {
    has_road = road_below_present;
    is_rail = road_below_is_rail;
  }
  if (!has_road || is_rail) return;

  rail.rail_return_delay = obs_d2f_sub(rail.rail_return_delay, seconds);
  if (rail.rail_return_delay < 0.0) {
    const ObsVec3 pos = obs_vec(kart.pos[0], kart.pos[1], kart.pos[2]);
    if (rail.motion_mode == KART_RAIL_MODE_RELEASE_4 ||
        (rail.motion_mode == KART_RAIL_MODE_RELEASE_5 && !obs_associate_route(scene, rail, pos))) {
      kart.rail_reset_request = 1;
    }
    rail.motion_mode = KART_RAIL_MODE_ROAD;
  }
}

KART_OBS_HD KART_OBS_INLINE bool obs_produce_vehicle_rail_frame(
    const ObstaclesSceneView& scene,
    RailEnvStateABI& rail,
    ObstacleKartStateABI& kart,
    double seconds) {
  const ObsVec3 pos = obs_vec(kart.pos[0], kart.pos[1], kart.pos[2]);
  rail.route_distance = obs_project_section_distance(pos, scene, rail.route_section);
  const ObsRouteSample sample = obs_sample_route(scene, rail.route_section, rail.route_distance, 1.0, 0.0);
  if (!sample.sampled) return false;
  rail.rail_point[0] = sample.point.x;
  rail.rail_point[1] = sample.point.y;
  rail.rail_point[2] = sample.point.z;
  if (sample.surface_includes_rail == 0) {
    obs_request_vehicle_motion_mode(&rail, kart, true, KART_RAIL_MODE_RELEASE_6);
    return false;
  }
  const ObsVec3 disp = obs_sub(sample.point, pos);
  if (obs_road_length(disp) < obs_f32(0.30000001192092896) ||
      obs_road_dot(disp, sample.direction) < 0.0) {
    rail.rail_bad_geometry_timer = obs_d2f_add(rail.rail_bad_geometry_timer, seconds);
    if (rail.rail_bad_geometry_timer > obs_f32(0.5)) kart.rail_reset_request = 1;
    return false;
  }
  rail.rail_bad_geometry_timer = 0.0;
  const ObsVec3 rev = obs_scale(sample.direction, -1.0);
  const ObsVec3 r_right = obs_cross(rev, sample.up);
  const ObsVec3 r_up = obs_cross(r_right, rev);
  rail.has_rail_frame = 1;
  rail.rail_frame[0] = r_right.x;
  rail.rail_frame[1] = obs_f32(-sample.direction.x);
  rail.rail_frame[2] = r_up.x;
  rail.rail_frame[3] = obs_f32(-r_right.z);
  rail.rail_frame[4] = sample.direction.z;
  rail.rail_frame[5] = obs_f32(-r_up.z);
  rail.rail_frame[6] = r_right.y;
  rail.rail_frame[7] = obs_f32(-sample.direction.y);
  rail.rail_frame[8] = r_up.y;
  return true;
}

KART_OBS_HD KART_OBS_INLINE void obs_capture_vehicle_rail(
    int32_t env_id,
    const ObstaclesSceneView& scene,
    ObstaclesEnvView& env,
    ObstacleKartStateABI& kart,
    double seconds) {
  if (!env.rail_states) return;
  RailEnvStateABI& rail = env.rail_states[env_id];
  if (rail.motion_mode != KART_RAIL_MODE_CAPTURE_WAIT) return;

  int32_t cfg_idx = -1;
  if (kart.wheels_rail_contact_pad_idx >= 0 &&
      kart.wheels_rail_contact_pad_idx < scene.num_pad_consumers) {
    cfg_idx = scene.pad_consumers[kart.wheels_rail_contact_pad_idx].rail_cfg_idx;
  } else if (kart.wheels_road_pad_idx >= 0 &&
             kart.wheels_road_pad_idx < scene.num_pad_consumers) {
    cfg_idx = scene.pad_consumers[kart.wheels_road_pad_idx].rail_cfg_idx;
  } else if (rail.rail_contact_cfg_idx >= 0) {
    cfg_idx = rail.rail_contact_cfg_idx;
  }

  if (cfg_idx < 0 || cfg_idx >= scene.num_rail_configs) {
    rail.rail_capture_timeout = obs_d2f_sub(rail.rail_capture_timeout, seconds);
    if (rail.rail_capture_timeout < 0.0) {
      obs_request_vehicle_motion_mode(&rail, kart, false, KART_RAIL_MODE_RELEASE_5);
    }
    return;
  }

  rail.rail_capture_delay = obs_d2f_sub(rail.rail_capture_delay, seconds);
  if (!(rail.rail_capture_delay < 0.0)) return;
  if (scene.has_rail_capture_dist == 0) return;

  const ObsVec3 pos = obs_vec(kart.pos[0], kart.pos[1], kart.pos[2]);
  const ObsRouteSample sample = obs_sample_route(scene, rail.route_section, rail.route_distance, 0.0, 0.0);
  const double dist = obs_road_length(obs_sub(pos, sample.point));
  if (sample.sampled && dist < scene.rail_capture_distance &&
      sample.point.y < obs_d2f_add(pos.y, 1.0)) {
    if (obs_produce_vehicle_rail_frame(scene, rail, kart, 0.0)) {
      rail.has_rail_config = 1;
      rail.active_rail_cfg_idx = cfg_idx;
      rail.active_rail_cfg = scene.rail_configs[cfg_idx];
      // `railEntryTimerA` & `railEntryTimerB` share `rail_return_delay` / `rail_return_elapsed` while locked.
      rail.rail_return_delay = obs_f32_div(obs_d2f_mul(kart.drift_trig_time, kart.body_speed), 20.0);
      rail.rail_return_elapsed = obs_d2f_mul(kart.drift_trig_time, 0.5);
      const bool unfinished_drift = (kart.drift_tail_latch != 0) &&
          (kart.active_drift != 0 || kart.one_substep_drift != 0 || kart.drift_gauge_window != 0) &&
          !(kart.drift_lifecycle_b50 > 0.0) && !(kart.drift_lifecycle_b44 > 0.0);
      rail.rail_drift_boost_pending = unfinished_drift ? 1 : 0;
      rail.motion_mode = KART_RAIL_MODE_LOCKED_ENTRY;
    }
  }
}

// 3x3 & Quaternion helpers for 3D rail orientation (`driving_tires.cpp:429-610`).
namespace rail_orient {

KART_OBS_HD KART_OBS_INLINE ObsMat3 load_mat3(const double m[9]) {
  ObsMat3 r;
  r.r[0] = obs_vec(m[0], m[1], m[2]);
  r.r[1] = obs_vec(m[3], m[4], m[5]);
  r.r[2] = obs_vec(m[6], m[7], m[8]);
  return r;
}

KART_OBS_HD KART_OBS_INLINE void store_mat3(double dst[9], const ObsMat3& m) {
  dst[0] = m.r[0].x; dst[1] = m.r[0].y; dst[2] = m.r[0].z;
  dst[3] = m.r[1].x; dst[4] = m.r[1].y; dst[5] = m.r[1].z;
  dst[6] = m.r[2].x; dst[7] = m.r[2].y; dst[8] = m.r[2].z;
}

KART_OBS_HD KART_OBS_INLINE ObsMat3 body_basis(const ObstacleKartStateABI& k) {
  ObsMat3 m;
  m.r[0] = obs_vec(k.right[0], obs_f32(-k.forward[0]), k.up[0]);
  m.r[1] = obs_vec(obs_f32(-k.right[2]), k.forward[2], obs_f32(-k.up[2]));
  m.r[2] = obs_vec(k.right[1], obs_f32(-k.forward[1]), k.up[1]);
  return m;
}

KART_OBS_HD KART_OBS_INLINE void set_body_basis(ObstacleKartStateABI& k, const ObsMat3& m) {
  k.right[0] = m.r[0].x; k.right[1] = m.r[2].x; k.right[2] = obs_f32(-m.r[1].x);
  k.forward[0] = obs_f32(-m.r[0].y); k.forward[1] = obs_f32(-m.r[2].y); k.forward[2] = m.r[1].y;
  k.up[0] = m.r[0].z; k.up[1] = m.r[2].z; k.up[2] = obs_f32(-m.r[1].z);
}

KART_OBS_HD KART_OBS_INLINE ObsMat3 transpose_mat3(const ObsMat3& m) {
  ObsMat3 t;
  t.r[0] = obs_vec(m.r[0].x, m.r[1].x, m.r[2].x);
  t.r[1] = obs_vec(m.r[0].y, m.r[1].y, m.r[2].y);
  t.r[2] = obs_vec(m.r[0].z, m.r[1].z, m.r[2].z);
  return t;
}

KART_OBS_HD KART_OBS_INLINE ObsMat3 mul_mat3(const ObsMat3& l, const ObsMat3& r) {
  ObsMat3 m;
  #pragma unroll
  for (int i = 0; i < 3; ++i) {
    const ObsVec3& v = l.r[i];
    m.r[i] = obs_vec(
        obs_f32_add(obs_f32_add(obs_d2f_mul(v.x, r.r[0].x), obs_d2f_mul(v.y, r.r[1].x)), obs_d2f_mul(v.z, r.r[2].x)),
        obs_f32_add(obs_f32_add(obs_d2f_mul(v.x, r.r[0].y), obs_d2f_mul(v.y, r.r[1].y)), obs_d2f_mul(v.z, r.r[2].y)),
        obs_f32_add(obs_f32_add(obs_d2f_mul(v.x, r.r[0].z), obs_d2f_mul(v.y, r.r[1].z)), obs_d2f_mul(v.z, r.r[2].z)));
  }
  return m;
}

KART_OBS_HD KART_OBS_INLINE ObsQuat quat_from_mat3(const ObsMat3& m) {
  const double d0 = m.r[0].x, d1 = m.r[1].y, d2 = m.r[2].z;
  const double trace = obs_f32_add(obs_d2f_add(d0, d1), d2);
  ObsQuat q;
  if (trace > 0.0) {
    const double root = obs_f32_sqrt(obs_f32_add(trace, 1.0));
    const double recip = obs_f32_div(0.5, root);
    q.w = obs_f32_mul(root, 0.5);
    q.x = obs_f32_mul(obs_d2f_sub(m.r[2].y, m.r[1].z), recip);
    q.y = obs_f32_mul(obs_d2f_sub(m.r[0].z, m.r[2].x), recip);
    q.z = obs_f32_mul(obs_d2f_sub(m.r[1].x, m.r[0].y), recip);
    return q;
  }
  int largest = 0;
  double d_max = d0;
  if (d1 > d_max) {
    largest = 1;
    d_max = d1;
  }
  if (d2 > d_max) {
    largest = 2;
  }
  if (largest == 0) {
    const double root = obs_f32_sqrt(obs_f32_add(obs_d2f_sub(obs_d2f_sub(d0, d1), d2), 1.0));
    const double recip = obs_f32_div(0.5, root);
    q.x = obs_f32_mul(root, 0.5);
    q.y = obs_f32_mul(obs_d2f_add(m.r[1].x, m.r[0].y), recip);
    q.z = obs_f32_mul(obs_d2f_add(m.r[2].x, m.r[0].z), recip);
    q.w = obs_f32_mul(obs_d2f_sub(m.r[2].y, m.r[1].z), recip);
  } else if (largest == 1) {
    const double root = obs_f32_sqrt(obs_f32_add(obs_d2f_sub(obs_d2f_sub(d1, d2), d0), 1.0));
    const double recip = obs_f32_div(0.5, root);
    q.y = obs_f32_mul(root, 0.5);
    q.z = obs_f32_mul(obs_d2f_add(m.r[2].y, m.r[1].z), recip);
    q.x = obs_f32_mul(obs_d2f_add(m.r[0].y, m.r[1].x), recip);
    q.w = obs_f32_mul(obs_d2f_sub(m.r[0].z, m.r[2].x), recip);
  } else {
    const double root = obs_f32_sqrt(obs_f32_add(obs_d2f_sub(obs_d2f_sub(d2, d0), d1), 1.0));
    const double recip = obs_f32_div(0.5, root);
    q.z = obs_f32_mul(root, 0.5);
    q.x = obs_f32_mul(obs_d2f_add(m.r[0].z, m.r[2].x), recip);
    q.y = obs_f32_mul(obs_d2f_add(m.r[1].z, m.r[2].y), recip);
    q.w = obs_f32_mul(obs_d2f_sub(m.r[1].x, m.r[0].y), recip);
  }
  return q;
}

KART_OBS_HD KART_OBS_INLINE ObsMat3 mat3_from_quat(const ObsQuat& q) {
  const double xx = obs_f32_mul(q.x, q.x), yy = obs_f32_mul(q.y, q.y), zz = obs_f32_mul(q.z, q.z);
  const double xy = obs_f32_mul(q.x, q.y), xz = obs_f32_mul(q.x, q.z), yz = obs_f32_mul(q.y, q.z);
  const double wx = obs_f32_mul(q.w, q.x), wy = obs_f32_mul(q.w, q.y), wz = obs_f32_mul(q.w, q.z);
  ObsMat3 m;
  m.r[0] = obs_vec(
      obs_f32_sub(1.0, obs_f32_mul(2.0, obs_f32_add(yy, zz))),
      obs_f32_mul(2.0, obs_f32_sub(xy, wz)),
      obs_f32_mul(2.0, obs_f32_add(xz, wy)));
  m.r[1] = obs_vec(
      obs_f32_mul(2.0, obs_f32_add(xy, wz)),
      obs_f32_sub(1.0, obs_f32_mul(2.0, obs_f32_add(xx, zz))),
      obs_f32_mul(2.0, obs_f32_sub(yz, wx)));
  m.r[2] = obs_vec(
      obs_f32_mul(2.0, obs_f32_sub(xz, wy)),
      obs_f32_mul(2.0, obs_f32_add(yz, wx)),
      obs_f32_sub(1.0, obs_f32_mul(2.0, obs_f32_add(xx, yy))));
  return m;
}

KART_OBS_HD KART_OBS_INLINE double quat_blend_ease(double curve, double p) {
  const double a = obs_f32_sub(obs_f32_add(p, p), 3.0);
  const double b = obs_f32_add(obs_f32_add(obs_f32_mul(a, obs_f32_mul(curve, p)), 1.0), curve);
  return obs_f32_mul(b, p);
}

KART_OBS_HD KART_OBS_INLINE double quat_improve_norm(
    double sq, double norm_off, double norm_slp, double norm_bia, double est) {
  return obs_f32_add(
      obs_f32_mul(obs_f32_sub(obs_f32_mul(obs_f32_mul(est, est), sq), norm_off), norm_slp),
      norm_bia);
}

KART_OBS_HD KART_OBS_INLINE ObsMat3 relax_toward_identity(const ObsMat3& mat, double proportion) {
  ObsQuat cur = quat_from_mat3(mat);
  if (cur.w < 0.0) {
    cur.w = obs_f32_mul(cur.w, -1.0);
    cur.x = obs_f32_mul(cur.x, -1.0);
    cur.y = obs_f32_mul(cur.y, -1.0);
    cur.z = obs_f32_mul(cur.z, -1.0);
  }
  const double interp_shape = obs_float_from_bits(1062380241u);
  const double interp_scale = obs_float_from_bits(1058398929u);
  const double norm_off = obs_float_from_bits(1064666457u);
  const double norm_slp = obs_float_from_bits(3204993777u);
  const double norm_bia = obs_float_from_bits(1065533027u);
  const double norm_t1 = obs_float_from_bits(1063930709u);
  const double norm_t2 = obs_float_from_bits(1059516753u);

  const double shape = obs_f32_sub(1.0, obs_f32_mul(cur.w, interp_shape));
  const double curve = obs_f32_mul(obs_f32_mul(shape, shape), interp_scale);
  const double weight = (proportion > 0.5)
      ? obs_f32_sub(1.0, quat_blend_ease(curve, obs_f32_sub(1.0, proportion)))
      : quat_blend_ease(curve, proportion);
  ObsQuat mixed;
  mixed.w = obs_f32_add(obs_f32_mul(obs_f32_sub(1.0, cur.w), weight), cur.w);
  mixed.x = obs_f32_add(obs_f32_mul(obs_f32_sub(0.0, cur.x), weight), cur.x);
  mixed.y = obs_f32_add(obs_f32_mul(obs_f32_sub(0.0, cur.y), weight), cur.y);
  mixed.z = obs_f32_add(obs_f32_mul(obs_f32_sub(0.0, cur.z), weight), cur.z);

  const double sq = obs_f32_add(
      obs_f32_add(obs_f32_add(obs_f32_mul(mixed.w, mixed.w), obs_f32_mul(mixed.x, mixed.x)),
                  obs_f32_mul(mixed.y, mixed.y)),
      obs_f32_mul(mixed.z, mixed.z));
  double recip = obs_f32_add(obs_f32_mul(obs_f32_sub(sq, norm_off), norm_slp), norm_bia);
  if (sq <= norm_t1) {
    recip = obs_f32_mul(recip, quat_improve_norm(sq, norm_off, norm_slp, norm_bia, recip));
    if (sq <= norm_t2) {
      recip = obs_f32_mul(recip, quat_improve_norm(sq, norm_off, norm_slp, norm_bia, recip));
    }
  }
  mixed.w = obs_f32_mul(mixed.w, recip);
  mixed.x = obs_f32_mul(mixed.x, recip);
  mixed.y = obs_f32_mul(mixed.y, recip);
  mixed.z = obs_f32_mul(mixed.z, recip);
  return mat3_from_quat(mixed);
}

KART_OBS_HD KART_OBS_INLINE ObsMat3 integrate_orient(
    const ObsMat3& mat, const ObsVec3& w_route, double seconds) {
  const ObsQuat q = quat_from_mat3(mat);
  double dw = obs_f32_sub(0.0, obs_f32_mul(q.x, w_route.x));
  dw = obs_f32_sub(dw, obs_f32_mul(q.y, w_route.y));
  dw = obs_f32_sub(dw, obs_f32_mul(q.z, w_route.z));
  double dx = obs_f32_mul(q.w, w_route.x);
  dx = obs_f32_add(dx, obs_f32_mul(q.y, w_route.z));
  dx = obs_f32_sub(dx, obs_f32_mul(q.z, w_route.y));
  double dy = obs_f32_mul(q.w, w_route.y);
  dy = obs_f32_add(dy, obs_f32_mul(q.z, w_route.x));
  dy = obs_f32_sub(dy, obs_f32_mul(q.x, w_route.z));
  double dz = obs_f32_mul(q.w, w_route.z);
  dz = obs_f32_add(dz, obs_f32_mul(q.x, w_route.y));
  dz = obs_f32_sub(dz, obs_f32_mul(q.y, w_route.x));

  const double half_dt = obs_d2f_mul(seconds, 0.5);
  ObsQuat next;
  next.w = obs_f32_add(q.w, obs_f32_mul(dw, half_dt));
  next.x = obs_f32_add(q.x, obs_f32_mul(dx, half_dt));
  next.y = obs_f32_add(q.y, obs_f32_mul(dy, half_dt));
  next.z = obs_f32_add(q.z, obs_f32_mul(dz, half_dt));
  const double len = obs_f32_sqrt(obs_f32_add(
      obs_f32_add(obs_f32_add(obs_f32_mul(next.w, next.w), obs_f32_mul(next.x, next.x)),
                  obs_f32_mul(next.y, next.y)),
      obs_f32_mul(next.z, next.z)));
  next.w = obs_f32_div(next.w, len);
  next.x = obs_f32_div(next.x, len);
  next.y = obs_f32_div(next.y, len);
  next.z = obs_f32_div(next.z, len);
  return mat3_from_quat(next);
}

}  // namespace rail_orient

// Full 3D rail substep force/torque/velocity dynamics (`driving_state.cpp:950-1055`).
KART_OBS_HD KART_OBS_NOINLINE void obs_apply_vehicle_rail_dynamics(
    const ObstaclesSceneView& scene,
    RailEnvStateABI& rail,
    ObstacleKartStateABI& kart,
    double seconds,
    double input_forward,
    double input_reverse,
    double input_steer,
    ObsVec3& inout_force,
    ObsVec3& inout_torque) {
  if (!obs_produce_vehicle_rail_frame(scene, rail, kart, seconds)) return;
  if (rail.has_rail_config == 0) return;

  const RailConfigABI& cfg = rail.active_rail_cfg;
  const ObsVec3 target = obs_vec(
      obs_d2f_add(rail.rail_point[0], obs_d2f_mul(kart.up[0], rail.rail_scalar_0)),
      obs_d2f_add(rail.rail_point[1], obs_d2f_mul(kart.up[1], rail.rail_scalar_0)),
      obs_d2f_add(rail.rail_point[2], obs_d2f_mul(kart.up[2], rail.rail_scalar_0)));
  const ObsVec3 pos = obs_vec(kart.pos[0], kart.pos[1], kart.pos[2]);
  const ObsVec3 disp = obs_sub(target, pos);
  const double len_sq = obs_road_dot(disp, disp);
  const double dist = obs_road_length(disp);
  const ObsVec3 dir = (len_sq > 0.0)
      ? obs_vec(obs_f32_div(disp.x, dist), obs_f32_div(disp.y, dist), obs_f32_div(disp.z, dist))
      : obs_vec(kart.forward[0], kart.forward[1], kart.forward[2]);

  const double speed = obs_road_length(obs_vec(kart.vel[0], kart.vel[1], kart.vel[2]));
  const double bounded_speed = (speed < cfg.min_velocity)
      ? cfg.min_velocity
      : ((speed > cfg.max_velocity) ? cfg.max_velocity : speed);
  const ObsVec3 new_vel = obs_scale(dir, bounded_speed);
  kart.vel[0] = new_vel.x;
  kart.vel[1] = new_vel.y;
  kart.vel[2] = new_vel.z;

  if (rail.motion_mode == KART_RAIL_MODE_LOCKED_CRUISE &&
      kart.race_motion_locked == 0 && kart.press_protected_1c0 == 0) {
    if (input_forward > 0.0) {
      bool has_boost = false;
      double boost_factor = 0.0;
      if (kart.physics_state >= 1.0 && kart.physics_state <= 11.0) {
        const double slot = kart.animation_slot;
        const bool transformed = (kart.use_transform_booster != 0.0) &&
            (slot == 2.0 || slot == 4.0 || slot == 5.0 || slot == 6.0);
        boost_factor = obs_f32(transformed ? kart.trans_accel_factor : kart.boost_accel_factor);
        has_boost = true;
      }
      ObsVec3 df = obs_scale(dir, input_forward);
      df = obs_scale(df, cfg.accel_factor);
      df = obs_scale(df, kart.live_forward_accel);
      if (has_boost) df = obs_scale(df, boost_factor);
      inout_force = obs_add(inout_force, df);
    } else if (input_reverse != 0.0) {
      ObsVec3 bf = obs_scale(obs_scale(dir, cfg.accel_factor), kart.grip_brake);
      inout_force = obs_sub(inout_force, bf);
    }
  }

  if (obs_d2f_add(rail.rail_scalar_0, rail.rail_scalar_1) < 0.0) {
    rail.rail_scalar_0 = 0.0;
    rail.rail_scalar_1 = 0.0;
  } else if (rail.rail_scalar_2 < 0.0) {
    const double pull = obs_f32_mul(
        obs_d2f_mul(rail.rail_scalar_0, rail.rail_scalar_0), obs_f32(-9999999747378752e-21));
    rail.rail_scalar_1 = obs_d2f_add(rail.rail_scalar_1, pull);
    rail.rail_scalar_0 = obs_d2f_add(rail.rail_scalar_0, rail.rail_scalar_1);
  } else {
    rail.rail_scalar_2 = obs_d2f_sub(rail.rail_scalar_2, seconds);
  }

  const double release_pi = obs_f32(3.141592025756836);
  const double max_steer_rad = obs_f32_div(obs_f32_mul(release_pi, obs_f32(kart.max_steer_deg)), 180.0);

  if (rail.motion_mode == KART_RAIL_MODE_LOCKED_ENTRY) {
    if (kart.drift_gauge_window == 0) {
      kart.drift_gauge_window = 1;
      kart.drift_gauge_elapsed = 0.0;
      kart.pending_gauge = 0.0;
    }
    inout_torque.y = obs_f32_add(
        inout_torque.y, obs_f32_mul(obs_d2f_mul(input_steer, max_steer_rad), 600.0));
    rail.rail_return_delay = obs_d2f_sub(rail.rail_return_delay, seconds);
    if (obs_d2f_mul(kart.local_forward_speed, obs_f32(0.2)) > obs_abs(kart.local_right_speed)) {
      rail.rail_return_elapsed = obs_d2f_sub(rail.rail_return_elapsed, seconds);
      if (rail.rail_return_delay < 0.0 && rail.rail_return_elapsed < 0.0) {
        rail.motion_mode = KART_RAIL_MODE_LOCKED_CRUISE;
        // Commit drift charge (`driving_core.cpp:340-348`)
        const double charge = obs_d2f_add(kart.committed_gauge, kart.pending_gauge);
        const double max_g = obs_f32(kart.drift_max_gauge);
        kart.committed_gauge = (charge < max_g) ? charge : max_g;
        kart.drift_gauge_window = 0;
        kart.drift_gauge_elapsed = 0.0;
        if (kart.team_booster_enabled != 0 && kart.pending_gauge > 0.0) {
          kart.team_gauge_charge = kart.pending_gauge;
        }
        kart.last_committed_pending = kart.pending_gauge;
        kart.pending_gauge = 0.0;

        if (rail.rail_drift_boost_pending != 0) {
          rail.rail_drift_boost_pending = 0;
          if (kart.drift_tail_latch != 0 &&
              !(kart.drift_lifecycle_b50 > 0.0) && !(kart.drift_lifecycle_b44 > 0.0) &&
              kart.physics_state != 2.0 && kart.local_forward_speed > 0.0 &&
              kart.race_motion_locked == 0 && kart.press_protected_1c0 == 0) {
            kart.drift_lifecycle_b50 = obs_f32(0.5);
          }
          kart.active_drift = 0;
          kart.one_substep_drift = 0;
          kart.trigger_phase = 0;
          kart.delayed_drift_request = 0;
          kart.drift_tail_latch = 0;
        }
      }
    } else {
      inout_torque.y = obs_f32_add(inout_torque.y, obs_d2f_mul(kart.local_right_speed, obs_f32(1.6)));
      inout_torque.x = obs_f32_add(
          inout_torque.x,
          obs_d2f_mul(kart.local_up_speed, (kart.local_forward_speed > 0.0) ? -2.0 : 2.0));
      inout_torque = obs_sub(
          inout_torque, obs_scale(obs_vec(kart.ang_vel[0], kart.ang_vel[1], kart.ang_vel[2]), 20.0));
    }
  } else if (rail.motion_mode == KART_RAIL_MODE_LOCKED_CRUISE) {
    inout_torque.z = obs_f32_sub(
        inout_torque.z, obs_f32_mul(obs_d2f_mul(input_steer, max_steer_rad), 200.0));
    inout_torque = obs_sub(
        inout_torque, obs_scale(obs_vec(kart.ang_vel[0], kart.ang_vel[1], kart.ang_vel[2]), 30.0));
    const ObsMat3 rel = rail_orient::relax_toward_identity(
        rail_orient::load_mat3(rail.rail_rel_orient), obs_min(obs_d2f_mul(seconds, 3.0), 1.0));
    rail_orient::store_mat3(rail.rail_rel_orient, rel);
  }

  const ObsVec3 g_force = obs_scale(
      obs_scale(obs_vec(kart.gravity[0], kart.gravity[1], kart.gravity[2]), kart.mass),
      cfg.gravity_factor);
  inout_force = obs_add(inout_force, g_force);
}

// Integrates position & orientation while locked on a 3D rail (`driving_tires.cpp:595-610`).
KART_OBS_HD KART_OBS_INLINE void obs_integrate_vehicle_rail_orientation(
    RailEnvStateABI& rail, ObstacleKartStateABI& kart, double seconds) {
  kart.pos[0] = obs_d2f_add(kart.pos[0], obs_d2f_mul(kart.vel[0], seconds));
  kart.pos[1] = obs_d2f_add(kart.pos[1], obs_d2f_mul(kart.vel[1], seconds));
  kart.pos[2] = obs_d2f_add(kart.pos[2], obs_d2f_mul(kart.vel[2], seconds));
  if (rail.has_rail_frame == 0) return;

  const ObsMat3 rf = rail_orient::load_mat3(rail.rail_frame);
  const ObsVec3 w_route = obs_vec(kart.ang_vel[0], obs_f32(-kart.ang_vel[2]), kart.ang_vel[1]);
  if (rail.motion_mode == KART_RAIL_MODE_LOCKED_CRUISE) {
    const ObsMat3 next_rel = rail_orient::integrate_orient(
        rail_orient::load_mat3(rail.rail_rel_orient), w_route, seconds);
    rail_orient::store_mat3(rail.rail_rel_orient, next_rel);
    rail_orient::set_body_basis(kart, rail_orient::mul_mat3(rf, next_rel));
    return;
  }
  const ObsMat3 world_or = rail_orient::integrate_orient(rail_orient::body_basis(kart), w_route, seconds);
  rail_orient::set_body_basis(kart, world_or);
  const ObsMat3 rel = rail_orient::mul_mat3(rail_orient::transpose_mat3(rf), world_or);
  rail_orient::store_mat3(rail.rail_rel_orient, rel);
}

// Integrate only the body basis after the generic velocity/position integrator
// has run.  The position is intentionally not touched here: the megakernel's
// single position update is the authoritative high-precision path.
KART_OBS_HD KART_OBS_INLINE void obs_integrate_vehicle_rail_basis(
    RailEnvStateABI& rail, ObstacleKartStateABI& kart, double seconds) {
  if (rail.has_rail_frame == 0) return;
  const ObsMat3 rf = rail_orient::load_mat3(rail.rail_frame);
  const ObsVec3 w_route = obs_vec(kart.ang_vel[0], obs_f32(-kart.ang_vel[2]), kart.ang_vel[1]);
  if (rail.motion_mode == KART_RAIL_MODE_LOCKED_CRUISE) {
    const ObsMat3 next_rel = rail_orient::integrate_orient(
        rail_orient::load_mat3(rail.rail_rel_orient), w_route, seconds);
    rail_orient::store_mat3(rail.rail_rel_orient, next_rel);
    rail_orient::set_body_basis(kart, rail_orient::mul_mat3(rf, next_rel));
    return;
  }
  const ObsMat3 world_or = rail_orient::integrate_orient(rail_orient::body_basis(kart), w_route, seconds);
  rail_orient::set_body_basis(kart, world_or);
  const ObsMat3 rel = rail_orient::mul_mat3(rail_orient::transpose_mat3(rf), world_or);
  rail_orient::store_mat3(rail.rail_rel_orient, rel);
}

// Client-convention cross product & gate crossing (`world.cpp:256-418`).
KART_OBS_HD KART_OBS_INLINE ObsVec3 obs_client_cross(const ObsVec3& a, const ObsVec3& b) {
  const double ax = a.x, az = obs_f32(-a.z), ay = a.y;
  const double bx = b.x, bz = obs_f32(-b.z), by = b.y;
  const double x = obs_f32_sub(obs_d2f_mul(az, by), obs_d2f_mul(ay, bz));
  const double ez = obs_f32_sub(obs_d2f_mul(ay, bx), obs_d2f_mul(ax, by));
  const double y = obs_f32_sub(obs_d2f_mul(ax, bz), obs_d2f_mul(az, bx));
  return obs_vec(x, y, obs_f32(-ez));
}

KART_OBS_HD KART_OBS_INLINE bool obs_gate_crosses_tri(
    const double tri9[9], const ObsVec3& start, const ObsVec3& motion) {
  const double lo_lim = obs_f32(0.0001);
  const double hi_lim = 0.0001;
  const ObsVec3 p0 = obs_vec(tri9[0], tri9[1], tri9[2]);
  const ObsVec3 p1 = obs_vec(tri9[3], tri9[4], tri9[5]);
  const ObsVec3 p2 = obs_vec(tri9[6], tri9[7], tri9[8]);
  const ObsVec3 ea = obs_sub(p1, p0);
  const ObsVec3 eb = obs_sub(p2, p0);
  const ObsVec3 perp = obs_client_cross(motion, eb);
  const double div = obs_route_dot(ea, perp);
  if (div > -lo_lim && div < hi_lim) return false;
  const double recip = obs_d2f_div(1.0, div);
  const ObsVec3 from0 = obs_sub(start, p0);
  const double u = obs_f32_mul(obs_route_dot(from0, perp), recip);
  if (u < 0.0 || u > 1.0) return false;
  const ObsVec3 cr = obs_client_cross(from0, ea);
  const double v = obs_f32_mul(obs_route_dot(motion, cr), recip);
  if (v < 0.0 || obs_f32_add(u, v) > 1.0) return false;
  const double frac = obs_f32_mul(obs_route_dot(eb, cr), recip);
  return frac >= 0.0 && frac <= 1.0;
}

KART_OBS_HD KART_OBS_INLINE int32_t obs_route_gate_crossing(
    const RailEdgeABI& edge, const ObsVec3& prev_pos, const ObsVec3& cur_pos) {
  const ObsVec3 motion = obs_sub(cur_pos, prev_pos);
  if (!obs_gate_crosses_tri(edge.tri0, prev_pos, motion) &&
      !obs_gate_crosses_tri(edge.tri1, prev_pos, motion)) {
    return 0;
  }
  const ObsVec3 n = obs_vec(edge.normal[0], edge.normal[1], edge.normal[2]);
  return (obs_route_dot(motion, n) >= 0.0) ? 1 : -1;
}

// Updates route section across forward/reverse gates & triggers rail surface enter/exit (`world.cpp:333-418`).
KART_OBS_HD KART_OBS_NOINLINE void obs_update_route_sections(
    const ObstaclesSceneView& scene,
    RailEnvStateABI& rail,
    ObstacleKartStateABI& kart,
    const ObsVec3& prev_pos,
    const ObsVec3& cur_pos) {
  if (scene.num_rail_sections <= 0 ||
      rail.route_section < 0 || rail.route_section >= scene.num_rail_sections) {
    return;
  }
  int32_t sec_idx = rail.route_section;
  bool moved_forward = false;
  int32_t transitions = 0;
  const int32_t max_trans = scene.num_rail_sections * 2;

  for (;;) {
    bool crossed = false;
    bool self_loop = false;
    const RailSectionABI& sec = scene.rail_sections[sec_idx];
    for (int32_t e = 0; e < sec.out_edge_count; ++e) {
      const RailEdgeABI& edge = scene.rail_out_edges[sec.out_edge_start + e];
      bool crossing = (obs_route_gate_crossing(edge, prev_pos, cur_pos) > 0);
      if (!crossing && edge.target_section >= 0 && edge.target_section < scene.num_rail_sections) {
        const RailSectionABI& fol = scene.rail_sections[edge.target_section];
        for (int32_t f = 0; f < fol.out_edge_count; ++f) {
          const RailEdgeABI& fe = scene.rail_out_edges[fol.out_edge_start + f];
          if (fe.target_section == sec_idx) continue;
          if (obs_route_gate_crossing(fe, prev_pos, cur_pos) > 0) {
            crossing = true;
            break;
          }
        }
      }
      if (!crossing) continue;
      const int32_t from = sec_idx;
      const int32_t to = edge.target_section;
      const RailSectionABI& old_s = scene.rail_sections[from];
      const RailSectionABI& new_s = scene.rail_sections[to];
      const bool surf_changed = (old_s.surface_kind != new_s.surface_kind) ||
                                (old_s.surface_includes_rail != new_s.surface_includes_rail);
      if (surf_changed &&
          (old_s.surface_kind == KART_ROUTE_SURF_RAIL ||
           old_s.surface_kind == KART_ROUTE_SURF_RAIL_RAIN)) {
        obs_request_vehicle_motion_mode(&rail, kart, true, KART_RAIL_MODE_RELEASE_6);
      }
      sec_idx = to;
      rail.route_section = sec_idx;
      rail.route_distance = 0.0;
      if (surf_changed &&
          (new_s.surface_kind == KART_ROUTE_SURF_RAIL ||
           new_s.surface_kind == KART_ROUTE_SURF_RAIL_RAIN)) {
        obs_enter_vehicle_rail_mode(rail, kart);
      }
      moved_forward = true;
      crossed = true;
      if (from == sec_idx) self_loop = true;
      break;
    }
    if (!crossed || self_loop || transitions++ > max_trans) break;
  }

  if (!moved_forward) {
    for (;;) {
      bool crossed = false;
      bool self_loop = false;
      const RailSectionABI& sec = scene.rail_sections[sec_idx];
      for (int32_t e = 0; e < sec.in_edge_count; ++e) {
        const RailEdgeABI& edge = scene.rail_in_edges[sec.in_edge_start + e];
        if (obs_route_gate_crossing(edge, prev_pos, cur_pos) >= 0) continue;
        const int32_t from = sec_idx;
        sec_idx = edge.target_section;
        rail.route_section = sec_idx;
        rail.route_distance = 0.0;
        crossed = true;
        if (from == sec_idx) self_loop = true;
        break;
      }
      if (!crossed || self_loop || transitions++ > max_trans) break;
    }
  }
  rail.route_distance = obs_project_section_distance(cur_pos, scene, sec_idx);
}

// Completes jump-to-rail contact landing onto an outgoing rail section (`world.cpp:488-530`).
KART_OBS_HD KART_OBS_NOINLINE bool obs_complete_rail_contact_landing(
    const ObstaclesSceneView& scene, RailEnvStateABI& rail, ObstacleKartStateABI& kart) {
  if (rail.route_section < 0 || rail.route_section >= scene.num_rail_sections) return false;
  const RailSectionABI& cur_sec = scene.rail_sections[rail.route_section];
  if (cur_sec.surface_includes_rail != 0 || scene.has_rail_capture_dist == 0) return false;

  bool any_rail = false;
  for (int32_t e = 0; e < cur_sec.out_edge_count; ++e) {
    const int32_t tgt = scene.rail_out_edges[cur_sec.out_edge_start + e].target_section;
    if (tgt >= 0 && tgt < scene.num_rail_sections &&
        scene.rail_sections[tgt].surface_includes_rail != 0) {
      any_rail = true;
      break;
    }
  }
  if (!any_rail) return false;

  const ObsVec3 pos = obs_vec(kart.pos[0], kart.pos[1], kart.pos[2]);
  double best_sq = obs_d2f_mul(scene.rail_capture_distance, scene.rail_capture_distance);
  int32_t best_target = -1;

  for (int32_t e = 0; e < cur_sec.out_edge_count; ++e) {
    const int32_t tgt = scene.rail_out_edges[cur_sec.out_edge_start + e].target_section;
    if (tgt < 0 || tgt >= scene.num_rail_sections) continue;
    const RailSectionABI& rsec = scene.rail_sections[tgt];
    if (rsec.surface_includes_rail == 0) continue;
    const RailFrameABI* frames = scene.rail_frames + rsec.frame_start;
    for (int32_t i = 0; i + 1 < rsec.frame_count; ++i) {
      const ObsVec3 sp = obs_vec(frames[i].position[0], frames[i].position[1], frames[i].position[2]);
      const ObsVec3 ep = obs_vec(frames[i + 1].position[0], frames[i + 1].position[1], frames[i + 1].position[2]);
      const ObsVec3 seg = obs_sub(ep, sp);
      const double len_sq = obs_physics_dot(seg, seg);
      const double frac = (len_sq > 0.0)
          ? obs_max(0.0, obs_min(1.0, obs_ddiv_rn(obs_physics_dot(obs_sub(pos, sp), seg), len_sq)))
          : 0.0;
      const ObsVec3 off = obs_sub(pos, obs_add(sp, obs_scale(seg, frac)));
      const double d2 = obs_physics_dot(off, off);
      if (d2 < best_sq) {
        best_sq = d2;
        best_target = tgt;
      }
    }
  }
  if (best_target < 0) return false;

  if (cur_sec.surface_kind == KART_ROUTE_SURF_RAIL ||
      cur_sec.surface_kind == KART_ROUTE_SURF_RAIL_RAIN) {
    obs_request_vehicle_motion_mode(&rail, kart, true, KART_RAIL_MODE_RELEASE_6);
  }
  rail.route_section = best_target;
  rail.route_distance = obs_project_section_distance(pos, scene, best_target);
  const RailSectionABI& next_sec = scene.rail_sections[best_target];
  if (next_sec.surface_kind == KART_ROUTE_SURF_RAIL ||
      next_sec.surface_kind == KART_ROUTE_SURF_RAIL_RAIN) {
    obs_enter_vehicle_rail_mode(rail, kart);
  }
  return true;
}

// ============================================================================
// Section 7: Dynamic `TrackEvent` OBB Triggers (`scalePercent` & `gravity`)
//            (`moving-track-event.ts`, `event-collision-latch.ts`, `driving_state.cpp:697-718`)
// ============================================================================

KART_OBS_HD KART_OBS_INLINE bool obs_trigger_vehicle_event_scale(
    ObstacleKartStateABI& kart, double percentage) {
  if (!(percentage == 60.0 || percentage == 100.0 || percentage == 180.0 || percentage == 320.0)) {
    return false;
  }
  const double scale = obs_f32_div(obs_f32(percentage), 100.0);
  kart.event_scale_target[0] = scale;
  kart.event_scale_target[1] = scale;
  kart.event_scale_target[2] = scale;
  kart.event_scale_anchor_ms = 0.0;
  kart.event_scale_mode = 1;
  return true;
}

KART_OBS_HD KART_OBS_INLINE bool obs_trigger_vehicle_event_gravity(
    ObstacleKartStateABI& kart, double divisor) {
  if (!(divisor == 1.0 || divisor == 1.5 || divisor == 2.0 || divisor == 3.0 ||
        divisor == 3.2 || divisor == 5.0 || divisor == 9.0)) {
    return false;
  }
  kart.vel[0] = obs_f32_div(obs_f32(kart.vel[0]), 4.0);
  kart.ang_vel[0] = obs_f32_div(obs_f32(kart.ang_vel[0]), 5.0);
  kart.vel[1] = obs_f32_div(obs_f32(kart.vel[1]), 4.0);
  kart.ang_vel[1] = obs_f32_div(obs_f32(kart.ang_vel[1]), 5.0);
  kart.vel[2] = obs_f32_div(obs_f32(kart.vel[2]), 4.0);
  kart.ang_vel[2] = obs_f32_div(obs_f32(kart.ang_vel[2]), 5.0);
  kart.gravity_divisor = obs_f32(divisor);
  return true;
}

// Updates animated trigger poses (with the same `<333ms` distance throttle as `MovingTrackEvent`).
KART_OBS_HD KART_OBS_NOINLINE void obs_update_dynamic_triggers(
    int32_t env_id,
    const ObstaclesSceneView& scene,
    ObstaclesEnvView& env,
    double time_ms,
    const ObsVec3* kart_pos) {
  if (scene.num_triggers <= 0 || !env.trigger_states || !env.trigger_tris) return;
  const double now = static_cast<double>(obs_to_uint32(obs_trunc(time_ms)));
  const double* env_mats = env.node_matrices + static_cast<size_t>(env_id) * scene.num_nodes * 16;
  TriggerEnvStateABI* tstates = env.trigger_states + static_cast<size_t>(env_id) * scene.num_triggers;
  ObstacleBindStateABI* tbinds =
      env.trigger_bind_states + static_cast<size_t>(env_id) * scene.num_trigger_bindings;
  ObstacleTriangleABI* ttris =
      env.trigger_tris + static_cast<size_t>(env_id) * scene.num_trigger_bindings;
  const double third = obs_f32(0.3333300054);

  for (int32_t t = 0; t < scene.num_triggers; ++t) {
    const DynamicTriggerABI& desc = scene.triggers[t];
    TriggerEnvStateABI& st = tstates[t];
    const bool first = (st.last_update_ms == 0.0);
    if (!first && kart_pos && obs_to_uint32(obs_dsub_rn(now, st.last_update_ms)) < 333u) {
      const double range = obs_f32_add(obs_d2f_mul(st.radius, 4.0), 10.0);
      const double dx = obs_d2f_sub(st.center[0], kart_pos->x);
      const double dy = obs_d2f_sub(st.center[1], kart_pos->y);
      const double dz = obs_d2f_sub(st.center[2], kart_pos->z);
      const double d2 = obs_f32_add(obs_f32_add(obs_f32_mul(dx, dx), obs_f32_mul(dz, dz)), obs_f32_mul(dy, dy));
      if (d2 > obs_f32_mul(range, range)) continue;
    }

    const double prev_ms = first ? now : st.last_update_ms;
    const double delta_ms = static_cast<double>(obs_to_uint32(obs_dsub_rn(now, prev_ms)));
    for (int32_t i = 0; i < desc.bind_count; ++i) {
      const int32_t bid = desc.bind_start + i;
      const ObstacleBindingABI& src = scene.trigger_bindings[bid];
      ObstacleBindStateABI& bs = tbinds[bid];
      ObstacleTriangleABI& tri = ttris[bid];
      const double* mat = env_mats + static_cast<size_t>(src.global_node_idx) * 16;

      const ObsVec3 a = obs_transform_point(src.local_a, mat);
      const ObsVec3 b = obs_transform_point(src.local_b, mat);
      const ObsVec3 c = obs_transform_point(src.local_c, mat);
      const ObsVec3 ab = obs_sub(b, a);
      const ObsVec3 ac = obs_sub(c, a);
      const ObsVec3 cr = obs_cross(ab, ac);
      const double len = obs_f32_sqrt(
          obs_f32_add(obs_f32_add(obs_f32_mul(cr.x, cr.x), obs_f32_mul(cr.z, cr.z)), obs_f32_mul(cr.y, cr.y)));
      if (len > 0.0) {
        bs.normal[0] = obs_f32_div(cr.x, len);
        bs.normal[1] = obs_f32_div(cr.y, len);
        bs.normal[2] = obs_f32_div(cr.z, len);
      }
      const double cx = obs_f32_mul(obs_f32_add(obs_f32_add(a.x, b.x), c.x), third);
      const double cy = obs_f32_mul(obs_f32_add(obs_f32_add(a.y, b.y), c.y), third);
      const double cz = obs_f32_mul(obs_f32_add(obs_f32_add(a.z, b.z), c.z), third);
      if (bs.has_prev_center && delta_ms != 0.0) {
        const double inv_dt = obs_f32(delta_ms);
        bs.motion[0] = obs_f32_div(obs_f32_mul(obs_f32_sub(cx, bs.prev_center[0]), 1000.0), inv_dt);
        bs.motion[1] = obs_f32_div(obs_f32_mul(obs_f32_sub(cy, bs.prev_center[1]), 1000.0), inv_dt);
        bs.motion[2] = obs_f32_div(obs_f32_mul(obs_f32_sub(cz, bs.prev_center[2]), 1000.0), inv_dt);
      }
      bs.prev_center[0] = cx;
      bs.prev_center[1] = cy;
      bs.prev_center[2] = cz;
      bs.has_prev_center = 1;

      tri.a[0] = obs_to_f32(a.x); tri.a[1] = obs_to_f32(a.y); tri.a[2] = obs_to_f32(a.z);
      tri.b[0] = obs_to_f32(b.x); tri.b[1] = obs_to_f32(b.y); tri.b[2] = obs_to_f32(b.z);
      tri.c[0] = obs_to_f32(c.x); tri.c[1] = obs_to_f32(c.y); tri.c[2] = obs_to_f32(c.z);
      tri.ab[0] = obs_to_f32(ab.x); tri.ab[1] = obs_to_f32(ab.y); tri.ab[2] = obs_to_f32(ab.z);
      tri.ac[0] = obs_to_f32(ac.x); tri.ac[1] = obs_to_f32(ac.y); tri.ac[2] = obs_to_f32(ac.z);
      tri.normal[0] = obs_to_f32(bs.normal[0]);
      tri.normal[1] = obs_to_f32(bs.normal[1]);
      tri.normal[2] = obs_to_f32(bs.normal[2]);
      tri.motion[0] = obs_to_f32(bs.motion[0]);
      tri.motion[1] = obs_to_f32(bs.motion[1]);
      tri.motion[2] = obs_to_f32(bs.motion[2]);
      tri.vel_factor = 1.0;
      tri.press_mode = 0;
    }

    st.center[0] = 0.0; st.center[1] = 0.0; st.center[2] = 0.0;
    if (desc.bind_count > 0) {
      const double total = obs_f32(static_cast<double>(desc.bind_count));
      double sx = 0.0, sy = 0.0, sz = 0.0;
      for (int32_t i = 0; i < desc.bind_count; ++i) sx = obs_f32_add(sx, tbinds[desc.bind_start + i].prev_center[0]);
      for (int32_t i = 0; i < desc.bind_count; ++i) sy = obs_f32_add(sy, tbinds[desc.bind_start + i].prev_center[1]);
      for (int32_t i = 0; i < desc.bind_count; ++i) sz = obs_f32_add(sz, tbinds[desc.bind_start + i].prev_center[2]);
      st.center[0] = obs_f32_div(sx, total);
      st.center[1] = obs_f32_div(sy, total);
      st.center[2] = obs_f32_div(sz, total);
    }

    double sq = 0.0;
    if (desc.point_count > 0 && scene.trigger_points) {
      for (int32_t p = 0; p < desc.point_count; ++p) {
        const TriggerPointABI& tp = scene.trigger_points[desc.point_start + p];
        const ObsVec3 wp = obs_transform_point(tp.local_pos, env_mats + static_cast<size_t>(tp.global_node_idx) * 16);
        sq = obs_max(
            sq,
            obs_point_dist_sq_f64_xyz(obs_to_f32(wp.x), obs_to_f32(wp.y), obs_to_f32(wp.z), st.center));
      }
    } else {
      for (int32_t i = 0; i < desc.bind_count; ++i) {
        const ObstacleTriangleABI& tri = ttris[desc.bind_start + i];
        sq = obs_max(sq, obs_point_dist_sq_f64(tri.a, st.center));
        sq = obs_max(sq, obs_point_dist_sq_f64(tri.b, st.center));
        sq = obs_max(sq, obs_point_dist_sq_f64(tri.c, st.center));
      }
    }
    st.radius = obs_f32(obs_dsqrt_rn(sq));
    st.active_tri_count = desc.bind_count;
    st.last_update_ms = now;
  }
}

// Evaluates secondary OBB against dynamic triggers with 3000ms `EventCollisionLatch`.
KART_OBS_HD KART_OBS_NOINLINE void obs_resolve_vehicle_track_events(
    int32_t env_id,
    const ObstaclesSceneView& scene,
    ObstaclesEnvView& env,
    ObstacleKartStateABI& kart) {
  if (scene.num_triggers <= 0 || !env.trigger_states || !env.trigger_tris) return;
  const double now = static_cast<double>(obs_to_uint32(obs_trunc(kart.current_update_ms)));
  const ObsObbBox box = obs_make_secondary_collision_box(kart);
  TriggerEnvStateABI* tstates = env.trigger_states + static_cast<size_t>(env_id) * scene.num_triggers;
  const ObstacleTriangleABI* ttris =
      env.trigger_tris + static_cast<size_t>(env_id) * scene.num_trigger_bindings;

  for (int32_t t = 0; t < scene.num_triggers; ++t) {
    const DynamicTriggerABI& desc = scene.triggers[t];
    TriggerEnvStateABI& st = tstates[t];
    const double rearm_window = (desc.rearm_ms > 0.0) ? desc.rearm_ms : KART_TRIGGER_REARM_MS;

    // Registration radius check (`isInsideRegistrationRadius`)
    const double r4 = obs_d2f_mul(st.radius, 4.0);
    const double dx = obs_d2f_sub(st.center[0], kart.pos[0]);
    const double dy = obs_d2f_sub(st.center[1], kart.pos[1]);
    const double dz = obs_d2f_sub(st.center[2], kart.pos[2]);
    const double d2 = obs_f32_add(obs_f32_add(obs_f32_mul(dx, dx), obs_f32_mul(dz, dz)), obs_f32_mul(dy, dy));
    bool overlaps = false;
    if (d2 < obs_f32_mul(r4, r4)) {
      for (int32_t i = 0; i < st.active_tri_count; ++i) {
        const ObstacleTriangleABI& tri = ttris[desc.bind_start + i];
        if (obs_triangle_intersects_obb(tri.a, tri.b, tri.c, box)) {
          overlaps = true;
          break;
        }
      }
    }

    // `EventCollisionLatch`: rearms once `toUint32(now - anchor) >= 3000` and non-overlapping.
    if (st.armed == 0 && st.has_rearm_anchor != 0) {
      if (!overlaps &&
          static_cast<double>(obs_to_uint32(obs_dsub_rn(now, st.rearm_anchor_ms))) >= rearm_window) {
        st.armed = 1;
        st.has_rearm_anchor = 0;
      }
    }

    if (overlaps && st.armed != 0) {
      st.armed = 0;
      st.has_rearm_anchor = 1;
      st.rearm_anchor_ms = now;
      st.fire_count += 1;
      if (desc.has_scale != 0) obs_trigger_vehicle_event_scale(kart, desc.scale_percent);
      if (desc.has_gravity != 0) obs_trigger_vehicle_event_gravity(kart, desc.gravity_divisor);
    }
  }
}

// ============================================================================
// Section 8: Public 3-Line Megakernel Integration Hooks (Zero-Cost Static Guard)
// ============================================================================

KART_OBS_HD KART_OBS_INLINE bool obs_scene_is_empty(const ObstaclesSceneView* scene) {
  return !scene ||
         (scene->num_models <= 0 && scene->num_rail_sections <= 0 &&
          scene->num_triggers <= 0 && scene->num_pad_consumers <= 0 && scene->num_hazards <= 0);
}

// [Reset Hook] Call on episode reset (`startAt + tickMs - 464.0`) or section rescue (`now_ms + tick_ms`).
KART_OBS_HD KART_OBS_NOINLINE void obs_hook_env_reset(
    int32_t env_id,
    const ObstaclesSceneView* scene,
    ObstaclesEnvView* env,
    double reset_phase_ms) {
  if (!scene || !env || obs_scene_is_empty(scene)) return;
  obs_reset_env(env_id, *scene, *env, reset_phase_ms);
}

// Encodes/decodes a committed `ObstacleSurface` triangle index inside a signed
// `best_tri_or_obs_idx` slot where `-1` = miss and `>= 0` = static mesh triangle.
KART_OBS_HD KART_OBS_INLINE int32_t obs_encode_ray_idx(int32_t obs_tri_idx) {
  return -(obs_tri_idx + 2);
}
KART_OBS_HD KART_OBS_INLINE bool obs_is_encoded_ray_idx(int32_t idx) {
  return idx <= -2;
}
KART_OBS_HD KART_OBS_INLINE int32_t obs_decode_ray_idx(int32_t idx) {
  return (-idx) - 2;
}

// Direct adapter for `collision.cuh::obstacle_ray_query_hook<ALLOW_WALLS>`:
// updates `*inout_best_frac` and sets `*inout_best_idx = -(obs_best + 2)` iff `obs_frac < static_frac`.
KART_OBS_HD KART_OBS_NOINLINE bool obs_hook_ray_query_idx_f32(
    int32_t env_id,
    const ObstaclesSceneView* scene,
    const ObstaclesEnvView* env,
    float ox, float oy, float oz,
    float mx, float my, float mz,
    bool allow_walls,
    float* inout_best_frac,
    int32_t* inout_best_idx, int physics_version = 2) {
  if (!scene || !env || scene->num_models <= 0 || !env->committed_tri_count) return false;
  if (env->committed_tri_count[env_id] <= 0) return false;
  int32_t obs_best = -1;
  const double obs_frac = obs_surface_query_best(
      env_id, *env, obs_vec(ox, oy, oz), obs_vec(mx, my, mz), allow_walls, &obs_best, physics_version);
  if (obs_best < 0 || !obs_isfinite(obs_frac)) return false;
  const double static_frac = obs_isfinite(static_cast<double>(*inout_best_frac))
      ? static_cast<double>(*inout_best_frac)
      : obs_infinity();
  if (!(static_frac == obs_infinity() || obs_frac < static_frac)) return false;
  *inout_best_frac = obs_to_f32(obs_frac);
  if (inout_best_idx) *inout_best_idx = obs_encode_ray_idx(obs_best);
  return true;
}

// [Hook 1 / 3] Substep Ray Override (`world.cpp:71-82` tie-break: obstacle wins iff
// `static_best_t == +inf || obs_t < static_best_t`). Fast no-op when `committed_tri_count == 0`.
KART_OBS_HD KART_OBS_INLINE bool obs_hook_ray_override_f32(
    int32_t env_id,
    const ObstaclesSceneView* scene,
    const ObstaclesEnvView* env,
    float ox, float oy, float oz,
    float dx, float dy, float dz,
    bool include_walls,
    float* inout_best_t,
    float* out_nx, float* out_ny, float* out_nz,
    float* out_svx, float* out_svy, float* out_svz,
    int32_t* out_is_obstacle_hit, int physics_version = 2) {
  if (out_is_obstacle_hit) *out_is_obstacle_hit = 0;
  if (!scene || !env || scene->num_models <= 0 || !env->committed_tri_count) return false;
  if (env->committed_tri_count[env_id] <= 0) return false;

  int32_t obs_best = -1;
  const ObsVec3 origin = obs_vec(ox, oy, oz);
  const ObsVec3 movement = obs_vec(dx, dy, dz);
  const double obs_frac = obs_surface_query_best(env_id, *env, origin, movement, include_walls, &obs_best, physics_version);
  if (obs_best < 0 || !obs_isfinite(obs_frac)) return false;

  const double static_frac = obs_isfinite(static_cast<double>(*inout_best_t))
      ? static_cast<double>(*inout_best_t)
      : obs_infinity();
  if (!(static_frac == obs_infinity() || obs_frac < static_frac)) return false;

  const ObstacleTriangleABI& tri =
      env->committed_tris[static_cast<size_t>(env_id) * env->max_committed_tris + obs_best];
  *inout_best_t = obs_to_f32(obs_frac);
  if (out_nx) *out_nx = tri.normal[0];
  if (out_ny) *out_ny = tri.normal[1];
  if (out_nz) *out_nz = tri.normal[2];
  if (out_svx) *out_svx = tri.motion[0];
  if (out_svy) *out_svy = tri.motion[1];
  if (out_svz) *out_svz = tri.motion[2];
  if (out_is_obstacle_hit) *out_is_obstacle_hit = 1;
  return true;
}

// [Hook 2 / 3] Substep Secondary-OBB Obstacle, Crusher & Dynamic Trigger Resolution
// (`driving_core.cpp:257-263`). Call once per 2ms substep immediately after primary track OBB.
KART_OBS_HD KART_OBS_NOINLINE bool obs_hook_substep_collide(
    int32_t env_id,
    const ObstaclesSceneView* scene,
    ObstaclesEnvView* env,
    ObstacleKartStateABI* kart,
    double substep_dt_s) {
  if (!scene || !env || !kart) return false;
  bool obs_hit = false;
  if (scene->num_models > 0) {
    obs_hit = obs_resolve_vehicle_obstacle_collisions(env_id, *scene, *env, *kart);
    obs_update_obstacle_reset_timer(*kart, obs_hit, substep_dt_s);
  }
  if (scene->num_triggers > 0) {
    obs_resolve_vehicle_track_events(env_id, *scene, *env, *kart);
  }
  if (kart->collision_motion_hit != 0 || obs_hit) {
    kart->wall_gauge_window_triggered = 1;
    kart->instant_wall_window_triggered = 1;
  }
  return obs_hit;
}

// [Hook 3 / 3] End-of-Tick (`8ms` or `16ms`) Animator Pose Update, 8-Animator Pairing,
// Snapshot Commit & Next-Tick PRS Matrix Evaluation (`env.cpp:518-524`).
KART_OBS_HD KART_OBS_NOINLINE void obs_hook_tick_advance_f32(
    int32_t env_id,
    const ObstaclesSceneView* scene,
    ObstaclesEnvView* env,
    double now_ms,
    float kart_x, float kart_y, float kart_z) {
  if (!scene || !env || (scene->num_models <= 0 && scene->num_triggers <= 0 && scene->num_hazards <= 0)) return;
  const ObsVec3 pos = obs_vec(kart_x, kart_y, kart_z);
  obs_before_step(env_id, *env);
  if (scene->num_models > 0) {
    obs_update_world_obstacles(env_id, *scene, *env, now_ms, pos);
    obs_register_world_obstacle_pair(env_id, *scene, *env, pos);
    obs_commit_world_obstacle_snapshot(env_id, *scene, *env);
  }
  if (scene->num_triggers > 0) {
    const ObsVec3* cam = (env->paired_flag && env->paired_flag[env_id] != 0) ? &pos : nullptr;
    obs_update_dynamic_triggers(env_id, *scene, *env, now_ms, cam);
  }
  if (scene->num_hazards > 0)
    for (int32_t n = 0; n < scene->num_nodes; ++n)
      if (scene->nodes[n].flags == 2) obs_render_node_range(env_id, *scene, *env, n, 1, now_ms);
  obs_after_step(env_id, *scene, *env, now_ms);
}

}  // namespace obstacles
}  // namespace kart_gpu
