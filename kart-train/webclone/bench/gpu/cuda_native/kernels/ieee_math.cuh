#pragma once

// Single-responsibility module: Strict IEEE-754 0-ULP single-rounding math,
// FP32/FP64 lo-part dispatch, quaternion integrator, and route/basis algebra.

#include <cmath>
#include <cstdint>

#include "kart_megakernel.h"

namespace kart_cuda {

// ============================================================================
// Strict IEEE-754 Single-Rounding Primitives (0-ULP parity with ops.py & JS)
// ============================================================================
__device__ __forceinline__ float fadd(float a, float b) { return __fadd_rn(a, b); }
__device__ __forceinline__ float fsub(float a, float b) { return __fsub_rn(a, b); }
__device__ __forceinline__ float fmul(float a, float b) { return __fmul_rn(a, b); }
__device__ __forceinline__ float fdiv(float a, float b) { return __fdiv_rn(a, b); }
__device__ __forceinline__ float fsqrt(float a) { return __fsqrt_rn(a); }

__device__ __forceinline__ float exp64_f32(float a) {
    return __double2float_rn(::exp(static_cast<double>(a)));
}

__device__ __forceinline__ float add_f64_f32(double a, float b) {
    return __double2float_rn(__dadd_rn(a, static_cast<double>(b)));
}

__device__ __forceinline__ float mul_f64_f32(double a, float b) {
    return __double2float_rn(__dmul_rn(a, static_cast<double>(b)));
}

__device__ __forceinline__ float sq_f64_f32(double a) {
    return __double2float_rn(__dmul_rn(a, a));
}

__device__ __forceinline__ float div_f64_f32(double a, float b) {
    return __double2float_rn(__ddiv_rn(a, static_cast<double>(b)));
}

__device__ __forceinline__ uint32_t u32_from_f32(float x) {
    return static_cast<uint32_t>(static_cast<int64_t>(x) & 0xFFFFFFFFLL);
}

__device__ __forceinline__ float dot3_xzy(
    float x0, float y0, float z0,
    float x1, float y1, float z1
) {
    return fadd(fadd(fmul(x0, x1), fmul(z0, z1)), fmul(y0, y1));
}

__device__ __forceinline__ float dot3_xyz(
    float x0, float y0, float z0,
    float x1, float y1, float z1
) {
    return fadd(fadd(fmul(x0, x1), fmul(y0, y1)), fmul(z0, z1));
}

__device__ __forceinline__ void cross3(
    float ax, float ay, float az,
    float bx, float by, float bz,
    float& cx, float& cy, float& cz
) {
    cx = fsub(fmul(ay, bz), fmul(az, by));
    cy = fsub(fmul(az, bx), fmul(ax, bz));
    cz = fsub(fmul(ax, by), fmul(ay, bx));
}

__device__ __forceinline__ float length3_xzy(float x, float y, float z) {
    return fsqrt(dot3_xzy(x, y, z, x, y, z));
}

__device__ __forceinline__ void normalize3_xzy(
    float x, float y, float z,
    float& ox, float& oy, float& oz
) {
    float mag = length3_xzy(x, y, z);
    if (mag != 0.0f) {
        ox = fdiv(x, mag);
        oy = fdiv(y, mag);
        oz = fdiv(z, mag);
    } else {
        ox = 1.0f;
        oy = 1.0f;
        oz = 1.0f;
    }
}

__device__ __forceinline__ int32_t set_bits_i32(int32_t word, int32_t on_bit, int32_t off_bit, bool enabled) {
    return enabled ? ((word & (~off_bit)) | on_bit) : ((word & (~on_bit)) | off_bit);
}

__device__ __forceinline__ bool get_fbit(uint64_t bits, int idx) {
    return ((bits >> idx) & 1ULL) != 0ULL;
}

__device__ __forceinline__ void set_fbit(uint64_t& bits, int idx, bool val) {
    const uint64_t m = (1ULL << idx);
    bits = val ? (bits | m) : (bits & (~m));
}

// Quaternion orientation helpers (exact port of _q_matrix_from_q / _q_from_matrix / _q_integrate)
__device__ __forceinline__ float q_entry(
    float e00, float e01, float e02,
    float e10, float e11, float e12,
    float e20, float e21, float e22,
    int row, int col
) {
    float r0 = (col == 0) ? e00 : ((col == 1) ? e01 : e02);
    float r1 = (col == 0) ? e10 : ((col == 1) ? e11 : e12);
    float r2 = (col == 0) ? e20 : ((col == 1) ? e21 : e22);
    return (row == 0) ? r0 : ((row == 1) ? r1 : r2);
}

__device__ __forceinline__ void q_integrate(
    float m00, float m01, float m02,
    float m10, float m11, float m12,
    float m20, float m21, float m22,
    float wx, float wy, float wz, float seconds,
    float& o00, float& o01, float& o02,
    float& o10, float& o11, float& o12,
    float& o20, float& o21, float& o22
) {
    float trace = fadd(fadd(m00, m11), m22);
    float qw, qx, qy, qz;
    if (trace > 0.0f) {
        float root_pos = fsqrt(fadd(trace, 1.0f));
        float rec_pos = fdiv(0.5f, root_pos);
        qw = fmul(root_pos, 0.5f);
        qx = fmul(fsub(m21, m12), rec_pos);
        qy = fmul(fsub(m02, m20), rec_pos);
        qz = fmul(fsub(m10, m01), rec_pos);
    } else {
        float d0 = m00, d1 = m11, d2 = m22;
        int largest = (d1 > d0) ? 1 : 0;
        if (d2 > ((largest == 0) ? d0 : d1)) largest = 2;
        int nxt = (largest == 0) ? 1 : ((largest == 1) ? 2 : 0);
        int last = (largest == 0) ? 2 : ((largest == 1) ? 0 : 1);
        float dl = (largest == 0) ? d0 : ((largest == 1) ? d1 : d2);
        float dn = (nxt == 0) ? d0 : ((nxt == 1) ? d1 : d2);
        float ds = (last == 0) ? d0 : ((last == 1) ? d1 : d2);
        float root_neg = fsqrt(fadd(fsub(fsub(dl, dn), ds), 1.0f));
        float rec_neg = fdiv(0.5f, root_neg);
        float imag_l = fmul(root_neg, 0.5f);
        float e_nl = q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, nxt, largest);
        float e_ln = q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, largest, nxt);
        float e_sl = q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, last, largest);
        float e_ls = q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, largest, last);
        float e_sn = q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, last, nxt);
        float e_ns = q_entry(m00, m01, m02, m10, m11, m12, m20, m21, m22, nxt, last);
        float imag_n = fmul(fadd(e_nl, e_ln), rec_neg);
        float imag_s = fmul(fadd(e_sl, e_ls), rec_neg);
        qw = fmul(fsub(e_sn, e_ns), rec_neg);
        qx = (largest == 0) ? imag_l : ((nxt == 0) ? imag_n : imag_s);
        qy = (largest == 1) ? imag_l : ((nxt == 1) ? imag_n : imag_s);
        qz = (largest == 2) ? imag_l : ((nxt == 2) ? imag_n : imag_s);
    }

    float dw = fsub(0.0f, fmul(qx, wx));
    dw = fsub(dw, fmul(qy, wy));
    dw = fsub(dw, fmul(qz, wz));
    float dx = fmul(qw, wx);
    dx = fadd(dx, fmul(qy, wz));
    dx = fsub(dx, fmul(qz, wy));
    float dy = fmul(qw, wy);
    dy = fadd(dy, fmul(qz, wx));
    dy = fsub(dy, fmul(qx, wz));
    float dz = fmul(qw, wz);
    dz = fadd(dz, fmul(qx, wy));
    dz = fsub(dz, fmul(qy, wx));

    float half = fmul(seconds, 0.5f);
    float nw = fadd(qw, fmul(dw, half));
    float nx = fadd(qx, fmul(dx, half));
    float ny = fadd(qy, fmul(dy, half));
    float nz = fadd(qz, fmul(dz, half));
    float len = fsqrt(fadd(fadd(fadd(fmul(nw, nw), fmul(nx, nx)), fmul(ny, ny)), fmul(nz, nz)));
    float w = fdiv(nw, len);
    float x = fdiv(nx, len);
    float y = fdiv(ny, len);
    float z = fdiv(nz, len);

    float xx = fmul(x, x);
    float yy = fmul(y, y);
    float zz = fmul(z, z);
    float xy = fmul(x, y);
    float xz = fmul(x, z);
    float yz = fmul(y, z);
    float wx2 = fmul(w, x);
    float wy2 = fmul(w, y);
    float wz2 = fmul(w, z);
    o00 = fsub(1.0f, fmul(2.0f, fadd(yy, zz)));
    o01 = fmul(2.0f, fsub(xy, wz2));
    o02 = fmul(2.0f, fadd(xz, wy2));
    o10 = fmul(2.0f, fadd(xy, wz2));
    o11 = fsub(1.0f, fmul(2.0f, fadd(xx, zz)));
    o12 = fmul(2.0f, fsub(yz, wx2));
    o20 = fmul(2.0f, fsub(xz, wy2));
    o21 = fmul(2.0f, fadd(yz, wx2));
    o22 = fsub(1.0f, fmul(2.0f, fadd(xx, yy)));
}

// ============================================================================
// Route & Basis Math Helpers (exact port of k_obs_rl.py)
// ============================================================================
__device__ __forceinline__ float route_dot(
    float ax, float ay, float az,
    float bx, float by, float bz
) {
    float x = fmul(ax, bx);
    float z = fmul(fsub(0.0f, az), fsub(0.0f, bz));
    float y = fmul(ay, by);
    return fadd(fadd(x, z), y);
}

__device__ __forceinline__ float route_len(float vx, float vy, float vz) {
    float x2 = fmul(vx, vx);
    float z2 = fmul(vz, vz);
    float y2 = fmul(vy, vy);
    return fsqrt(fadd(fadd(x2, z2), y2));
}

__device__ __forceinline__ void route_unit(
    float vx, float vy, float vz,
    float& ux, float& uy, float& uz
) {
    float l = route_len(vx, vy, vz);
    if (l == 0.0f) {
        ux = 1.0f;
        uy = 1.0f;
        uz = -1.0f;
    } else {
        float nz = fsub(0.0f, vz);
        ux = fdiv(vx, l);
        uy = fdiv(vy, l);
        uz = fsub(0.0f, fdiv(nz, l));
    }
}

__device__ __forceinline__ void cross_client(
    float ax, float ay, float az,
    float bx, float by, float bz,
    float& cx, float& cy, float& cz
) {
    float az_neg = fsub(0.0f, az);
    float bz_neg = fsub(0.0f, bz);
    cx = fsub(fmul(az_neg, by), fmul(ay, bz_neg));
    float enc_z = fsub(fmul(ay, bx), fmul(ax, by));
    cy = fsub(fmul(ax, bz_neg), fmul(az_neg, bx));
    cz = fsub(0.0f, enc_z);
}

__device__ __forceinline__ void norm3_reset(
    float vx, float vy, float vz,
    float& ox, float& oy, float& oz
) {
    float lsq = fadd(fadd(fmul(vx, vx), fmul(vy, vy)), fmul(vz, vz));
    float l = fsqrt(lsq);
    if (l == 0.0f) {
        ox = 1.0f;
        oy = 1.0f;
        oz = 1.0f;
    } else {
        ox = fdiv(vx, l);
        oy = fdiv(vy, l);
        oz = fdiv(vz, l);
    }
}

__device__ __forceinline__ void reset_basis_from_forward(
    float ffx, float ffy, float ffz,
    float& body_rx, float& body_ry, float& body_rz,
    float& body_fx, float& body_fy, float& body_fz,
    float& body_ux, float& body_uy, float& body_uz
) {
    float fw_x = ffx;
    float fw_y = fsub(0.0f, ffz);
    float fw_z = ffy;
    float rv_x = fsub(0.0f, fw_x);
    float rv_y = fsub(0.0f, fw_y);
    float rv_z = fsub(0.0f, fw_z);
    float cr_x, cr_y, cr_z;
    cross3(rv_x, rv_y, rv_z, 0.0f, 0.0f, 1.0f, cr_x, cr_y, cr_z);
    float rt_x, rt_y, rt_z;
    norm3_reset(cr_x, cr_y, cr_z, rt_x, rt_y, rt_z);
    float cu_x, cu_y, cu_z;
    cross3(rt_x, rt_y, rt_z, rv_x, rv_y, rv_z, cu_x, cu_y, cu_z);
    float up_x, up_y, up_z;
    norm3_reset(cu_x, cu_y, cu_z, up_x, up_y, up_z);

    body_rx = rt_x;
    body_ry = rt_z;
    body_rz = fsub(0.0f, rt_y);
    body_fx = fsub(0.0f, rv_x);
    body_fy = fsub(0.0f, rv_z);
    body_fz = rv_y;
    body_ux = up_x;
    body_uy = up_z;
    body_uz = fsub(0.0f, up_y);
}

// B5: Strict 0-ULP FP32/FP64 dispatch helpers.
// When has_lo == false, a32 is exact float32; by IEEE-754 Figueroa's theorem (q=53 >= 2p+2=50),
// single-step float32(double(a32) op double(b)) is bit-for-bit 0-ULP identical to __fop_rn(a32, b).
__device__ __forceinline__ float add_lo_f32(bool has_lo, double a64, float a32, float b) {
    return has_lo ? add_f64_f32(a64, b) : fadd(a32, b);
}
__device__ __forceinline__ float mul_lo_f32(bool has_lo, double a64, float a32, float b) {
    return has_lo ? mul_f64_f32(a64, b) : fmul(a32, b);
}
__device__ __forceinline__ float sq_lo_f32(bool has_lo, double a64, float a32) {
    return has_lo ? sq_f64_f32(a64) : fmul(a32, a32);
}

}  // namespace kart_cuda
