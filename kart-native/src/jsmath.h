// JavaScript number semantics for the native engine.
//
// Every JS number is a C++ double here. Math.fround is a round trip through
// float. The functions below reproduce what V8 (Node, Chrome) computes for the
// Math functions the game uses, so a formula ported operation by operation
// gives the same bits as the JS engine. The file must be compiled without
// floating-point contraction and without fast-math (see build.sh).
#pragma once

#include <cmath>
#include <cstdint>
#include <cstring>
#include <cstdlib>
#include <cstdio>

namespace js {

/** Math.fround */
static inline double f32(double x) { return static_cast<double>(static_cast<float>(x)); }

static inline uint64_t bitsOf(double x) { uint64_t b; std::memcpy(&b, &x, 8); return b; }
static inline double fromBits(uint64_t b) { double x; std::memcpy(&x, &b, 8); return x; }
static inline int32_t highWord(double x) { return static_cast<int32_t>(bitsOf(x) >> 32); }
static inline uint32_t lowWord(double x) { return static_cast<uint32_t>(bitsOf(x)); }
static inline double withWords(int32_t hi, uint32_t lo) {
  return fromBits((static_cast<uint64_t>(static_cast<uint32_t>(hi)) << 32) | lo);
}
static inline bool isNaN(double x) { return x != x; }
static inline bool isFinite(double x) { return std::isfinite(x); }
static inline bool signBit(double x) { return (bitsOf(x) >> 63) != 0; }

/** Math.max of two values: NaN wins, +0 is above -0. */
static inline double max(double a, double b) {
  if (isNaN(a) || isNaN(b)) return std::nan("");
  if (a > b) return a;
  if (b > a) return b;
  if (a == 0 && b == 0) return signBit(a) ? b : a;
  return a;
}
/** Math.min of two values: NaN wins, -0 is below +0. */
static inline double min(double a, double b) {
  if (isNaN(a) || isNaN(b)) return std::nan("");
  if (a < b) return a;
  if (b < a) return b;
  if (a == 0 && b == 0) return signBit(a) ? a : b;
  return a;
}
static inline double max(double a, double b, double c) { return max(max(a, b), c); }
static inline double min(double a, double b, double c) { return min(min(a, b), c); }

static inline double abs(double x) { return std::fabs(x); }
static inline double sqrt(double x) { return std::sqrt(x); }
static inline double floor(double x) { return std::floor(x); }
static inline double ceil(double x) { return std::ceil(x); }
static inline double trunc(double x) { return std::trunc(x); }

/** Math.round: half goes up; the sign of a zero result follows V8 (ceil, then step down). */
static inline double round(double x) {
  if (!isFinite(x)) return x;
  double r = std::ceil(x);
  if (r - 0.5 > x) r -= 1.0;
  return r;
}

/** ToInt32 / ToUint32 of the ECMAScript specification. */
static inline uint32_t toUint32(double x) {
  if (!isFinite(x)) return 0;
  double t = std::trunc(x);
  double m = std::fmod(t, 4294967296.0);
  if (m < 0) m += 4294967296.0;
  return static_cast<uint32_t>(m);
}
static inline int32_t toInt32(double x) { return static_cast<int32_t>(toUint32(x)); }
static inline int32_t imul(int32_t a, int32_t b) {
  return static_cast<int32_t>(static_cast<uint32_t>(a) * static_cast<uint32_t>(b));
}

/** The % operator on numbers. */
static inline double mod(double a, double b) { return std::fmod(a, b); }

// ---- fdlibm kernels as V8 carries them (src/base/ieee754.cc) ----------------
//
// V8 compiles these C++ sources with its platform compiler. Node's build leaves clang's default
// -ffp-contract=on in place, and on arm64 that turns every "a * b + c" written inside one expression into a fused
// multiply-add; on x86-64 there is no such instruction in the baseline and the same source rounds twice. The two
// give results one unit in the last place apart in about one call in 200 (measured against Node 26 on Apple
// silicon with tests/mathcheck). KART_MATH_FMA selects which one this build reproduces: fused on arm64, where it
// equals Node on the same machine, plain elsewhere. MADD marks exactly the operations clang fuses: for each + or -
// it takes the left operand if that is a product, otherwise the right one.
#ifndef KART_MATH_FMA
#  if defined(__aarch64__) || defined(_M_ARM64)
#    define KART_MATH_FMA 1
#  else
#    define KART_MATH_FMA 0
#  endif
#endif

namespace detail {

static inline double MADD(double a, double b, double c) {
#if KART_MATH_FMA
  return std::fma(a, b, c);
#else
  return a * b + c;
#endif
}

static inline double kernelSin(double x, double y, int iy) {
  static const double half = 5.00000000000000000000e-01,
    S1 = -1.66666666666666324348e-01, S2 = 8.33333333332248946124e-03,
    S3 = -1.98412698298579493134e-04, S4 = 2.75573137070700676789e-06,
    S5 = -2.50507602534068634195e-08, S6 = 1.58969099521155010221e-10;
  int32_t ix = highWord(x) & 0x7fffffff;
  if (ix < 0x3e400000) {
    if (static_cast<int>(x) == 0) return x;
  }
  double z = x * x;
  double v = z * x;
  // r = S2 + z * (S3 + z * (S4 + z * (S5 + z * S6)))
  double r = MADD(z, MADD(z, MADD(z, MADD(z, S6, S5), S4), S3), S2);
  // x + v * (S1 + z * r)
  if (iy == 0) return MADD(v, MADD(z, r, S1), x);
  // x - ((z * (half * y - v * r) - y) - v * S1)
  const double inner = MADD(half, y, -(v * r));
  const double middle = MADD(z, inner, -y);
  return x - MADD(-v, S1, middle);
}

static inline double kernelCos(double x, double y) {
  static const double one = 1.0,
    C1 = 4.16666666666666019037e-02, C2 = -1.38888888888741095749e-03,
    C3 = 2.48015872894767294178e-05, C4 = -2.75573143513906633035e-07,
    C5 = 2.08757232129817482790e-09, C6 = -1.13596475577881948265e-11;
  int32_t ix = highWord(x) & 0x7fffffff;
  if (ix < 0x3e400000) {
    if (static_cast<int>(x) == 0) return one;
  }
  double z = x * x;
  // r = z * (C1 + z * (C2 + z * (C3 + z * (C4 + z * (C5 + z * C6)))))
  double r = z * MADD(z, MADD(z, MADD(z, MADD(z, MADD(z, C6, C5), C4), C3), C2), C1);
  // one - (0.5 * z - (z * r - x * y))
  if (ix < 0x3FD33333) return one - MADD(0.5, z, -MADD(z, r, -(x * y)));
  double qx;
  if (ix > 0x3fe90000) qx = 0.28125;
  else qx = withWords(ix - 0x00200000, 0);
  double iz = MADD(0.5, z, -qx);
  double a = one - qx;
  return a - (iz - MADD(z, r, -(x * y)));
}

/** fdlibm's __kernel_rem_pio2 with 53 bits, for |x| from 2^19 * pi/2 on: x[0..nx) are 24-bit pieces of it, times 2^e0.
    Every product here is one of 24-bit numbers and so exact: fused or not, the bits are the same. */
static inline int remPio2Large(const double* x, double* y, int e0, int nx) {
  static const int32_t ipio2[] = {  // 2/pi in pieces of 24 bits
    0xA2F983, 0x6E4E44, 0x1529FC, 0x2757D1, 0xF534DD, 0xC0DB62, 0x95993C, 0x439041, 0xFE5163, 0xABDEBB, 0xC561B7,
    0x246E3A, 0x424DD2, 0xE00649, 0x2EEA09, 0xD1921C, 0xFE1DEB, 0x1CB129, 0xA73EE8, 0x8235F5, 0x2EBB44, 0x84E99C,
    0x7026B4, 0x5F7E41, 0x3991D6, 0x398353, 0x39F49C, 0x845F8B, 0xBDF928, 0x3B1FF8, 0x97FFDE, 0x05980F, 0xEF2F11,
    0x8B5A0A, 0x6D1F6D, 0x367ECF, 0x27CB09, 0xB74F46, 0x3F669E, 0x5FEA2D, 0x7527BA, 0xC7EBE5, 0xF17B3D, 0x0739F7,
    0x8A5292, 0xEA6BFB, 0x5FB11F, 0x8D5D08, 0x560330, 0x46FC7B, 0x6BABF0, 0xCFBC20, 0x9AF436, 0x1DA9E3, 0x91615E,
    0xE61B08, 0x659985, 0x5F14A0, 0x68408D, 0xFFD880, 0x4D7327, 0x310606, 0x1556CA, 0x73A8C9, 0x60E27B, 0xC08C6B,
  };
  static const double PIo2[] = {
    1.570796251296997, 7.549789415861596e-08, 5.390302529957765e-15, 3.282003415807913e-22,
    1.270655753080676e-29, 1.2293330898111133e-36, 2.7337005381646456e-44, 2.1674168387780482e-51,
  };
  static const double two24 = 16777216, twon24 = 1.0 / 16777216;
  const int jk = 4, jx = nx - 1;
  int jv = (e0 - 3) / 24;
  if (jv < 0) jv = 0;
  int q0 = e0 - 24 * (jv + 1);
  double f[20], fq[20], q[20];
  int32_t iq[20];
  for (int i = 0, j = jv - jx; i <= jx + jk; i++, j++) f[i] = j < 0 ? 0 : static_cast<double>(ipio2[j]);
  auto product = [&](int i) { double fw = 0; for (int j = 0; j <= jx; j++) fw += x[j] * f[jx + i - j]; q[i] = fw; };
  for (int i = 0; i <= jk; i++) product(i);
  int jz = jk, n, ih;
  double z;
  for (;;) {
    z = q[jz];
    for (int i = 0, j = jz; j > 0; i++, j--) {
      double fw = static_cast<double>(static_cast<int32_t>(twon24 * z));
      iq[i] = static_cast<int32_t>(z - two24 * fw);
      z = q[j - 1] + fw;
    }
    z = std::scalbn(z, q0);
    z -= 8.0 * std::floor(z * 0.125);
    n = static_cast<int>(z);
    z -= static_cast<double>(n);
    ih = 0;
    if (q0 > 0) {
      int i = iq[jz - 1] >> (24 - q0);
      n += i;
      iq[jz - 1] -= i << (24 - q0);
      ih = iq[jz - 1] >> (23 - q0);
    } else if (q0 == 0) ih = iq[jz - 1] >> 23;
    else if (z >= 0.5) ih = 2;
    if (ih > 0) {
      n += 1;
      bool carry = false;
      for (int i = 0; i < jz; i++) {
        int32_t j = iq[i];
        if (carry) iq[i] = 0xffffff - j;
        else if (j != 0) { carry = true; iq[i] = 0x1000000 - j; }
      }
      if (q0 == 1) iq[jz - 1] &= 0x7fffff;
      else if (q0 == 2) iq[jz - 1] &= 0x3fffff;
      if (ih == 2) { z = 1.0 - z; if (carry) z -= std::scalbn(1.0, q0); }
    }
    if (z != 0) break;
    int32_t rest = 0;
    for (int i = jz - 1; i >= jk; i--) rest |= iq[i];
    if (rest != 0) break;
    // All bits cancelled: more of 2/pi.
    int k = 1;
    while (jk >= k && iq[jk - k] == 0) k++;
    for (int i = jz + 1; i <= jz + k; i++) { f[jx + i] = static_cast<double>(ipio2[jv + i]); product(i); }
    jz += k;
  }
  if (z == 0) {
    jz -= 1; q0 -= 24;
    while (iq[jz] == 0) { jz--; q0 -= 24; }
  } else {
    z = std::scalbn(z, -q0);
    if (z >= two24) {
      double fw = static_cast<double>(static_cast<int32_t>(twon24 * z));
      iq[jz] = static_cast<int32_t>(z - two24 * fw);
      jz += 1; q0 += 24;
      iq[jz] = static_cast<int32_t>(fw);
    } else iq[jz] = static_cast<int32_t>(z);
  }
  double fw = std::scalbn(1.0, q0);
  for (int i = jz; i >= 0; i--) { q[i] = fw * static_cast<double>(iq[i]); fw *= twon24; }
  for (int i = jz; i >= 0; i--) {
    fw = 0;
    for (int k = 0; k <= jk && k <= jz - i; k++) fw += PIo2[k] * q[i + k];
    fq[jz - i] = fw;
  }
  fw = 0;
  for (int i = jz; i >= 0; i--) fw += fq[i];
  y[0] = ih == 0 ? fw : -fw;
  fw = fq[0] - fw;
  for (int i = 1; i <= jz; i++) fw += fq[i];
  y[1] = ih == 0 ? fw : -fw;
  return n & 7;
}

/** Argument reduction by pi/2 (fdlibm's __ieee754_rem_pio2). */
static inline int remPio2(double x, double* y) {
  static const int32_t npio2_hw[] = {
    0x3FF921FB, 0x400921FB, 0x4012D97C, 0x401921FB, 0x401F6A7A, 0x4022D97C,
    0x4025FDBB, 0x402921FB, 0x402C463A, 0x402F6A7A, 0x4031475C, 0x4032D97C,
    0x40346B9C, 0x4035FDBB, 0x40378FDB, 0x403921FB, 0x403AB41B, 0x403C463A,
    0x403DD85A, 0x403F6A7A, 0x40407E4C, 0x4041475C, 0x4042106C, 0x4042D97C,
    0x4043A28C, 0x40446B9C, 0x404534AC, 0x4045FDBB, 0x4046C6CB, 0x40478FDB,
    0x404858EB, 0x404921FB,
  };
  static const double half = 0.5,
    invpio2 = 6.36619772367581382433e-01, pio2_1 = 1.57079632673412561417e+00,
    pio2_1t = 6.07710050650619224932e-11, pio2_2 = 6.07710050630396597660e-11,
    pio2_2t = 2.02226624879595063154e-21, pio2_3 = 2.02226624871116645580e-21,
    pio2_3t = 8.47842766036889956997e-32;
  int32_t hx = highWord(x);
  int32_t ix = hx & 0x7fffffff;
  if (ix <= 0x3fe921fb) { y[0] = x; y[1] = 0; return 0; }
  double z, w, t, r, fn;
  if (ix < 0x4002d97c) {
    if (hx > 0) {
      z = x - pio2_1;
      if (ix != 0x3ff921fb) { y[0] = z - pio2_1t; y[1] = (z - y[0]) - pio2_1t; }
      else { z -= pio2_2; y[0] = z - pio2_2t; y[1] = (z - y[0]) - pio2_2t; }
      return 1;
    }
    z = x + pio2_1;
    if (ix != 0x3ff921fb) { y[0] = z + pio2_1t; y[1] = (z - y[0]) + pio2_1t; }
    else { z += pio2_2; y[0] = z + pio2_2t; y[1] = (z - y[0]) + pio2_2t; }
    return -1;
  }
  if (ix <= 0x413921fb) {
    t = std::fabs(x);
    int n = static_cast<int>(MADD(t, invpio2, half));
    fn = static_cast<double>(n);
    r = MADD(-fn, pio2_1, t);
    w = fn * pio2_1t;
    if (n < 32 && ix != npio2_hw[n - 1]) {
      y[0] = r - w;
    } else {
      int j = ix >> 20;
      y[0] = r - w;
      int i = j - ((highWord(y[0]) >> 20) & 0x7ff);
      if (i > 16) {
        t = r;
        w = fn * pio2_2;
        r = t - w;
        w = MADD(fn, pio2_2t, -((t - r) - w));
        y[0] = r - w;
        i = j - ((highWord(y[0]) >> 20) & 0x7ff);
        if (i > 49) {
          t = r;
          w = fn * pio2_3;
          r = t - w;
          w = MADD(fn, pio2_3t, -((t - r) - w));
          y[0] = r - w;
        }
      }
    }
    y[1] = (r - y[0]) - w;
    if (hx < 0) { y[0] = -y[0]; y[1] = -y[1]; return -n; }
    return n;
  }
  if (ix >= 0x7ff00000) { y[0] = y[1] = x - x; return 0; }
  double tx[3];
  int e0 = (ix >> 20) - 1046;
  z = withWords(ix - static_cast<int32_t>(static_cast<uint32_t>(e0) << 20), lowWord(x));
  for (int i = 0; i < 2; i++) { tx[i] = static_cast<double>(static_cast<int32_t>(z)); z = (z - tx[i]) * 16777216.0; }
  tx[2] = z;
  int nx = 3;
  while (tx[nx - 1] == 0) nx--;
  int n = remPio2Large(tx, y, e0, nx);
  if (hx < 0) { y[0] = -y[0]; y[1] = -y[1]; return -n; }
  return n;
}

static inline double fdAtan(double x) {
  static const double atanhi[] = {
    4.63647609000806093515e-01, 7.85398163397448278999e-01,
    9.82793723247329054082e-01, 1.57079632679489655800e+00,
  };
  static const double atanlo[] = {
    2.26987774529616870924e-17, 3.06161699786838301793e-17,
    1.39033110312309984516e-17, 6.12323399573676603587e-17,
  };
  static const double aT[] = {
    3.33333333333329318027e-01, -1.99999999998764832476e-01,
    1.42857142725034663711e-01, -1.11111104054623557880e-01,
    9.09088713343650656196e-02, -7.69187620504482999495e-02,
    6.66107313738753120669e-02, -5.83357013379057348645e-02,
    4.97687799461593236017e-02, -3.65315727442169155270e-02,
    1.62858201153657823623e-02,
  };
  static const double one = 1.0, huge = 1.0e300;
  int32_t hx = highWord(x);
  int32_t ix = hx & 0x7fffffff;
  int id;
  if (ix >= 0x44100000) {
    if (ix > 0x7ff00000 || (ix == 0x7ff00000 && lowWord(x) != 0)) return x + x;
    if (hx > 0) return atanhi[3] + atanlo[3];
    return -atanhi[3] - atanlo[3];
  }
  if (ix < 0x3fdc0000) {
    if (ix < 0x3e200000) {
      if (huge + x > one) return x;
    }
    id = -1;
  } else {
    x = std::fabs(x);
    if (ix < 0x3ff30000) {
      if (ix < 0x3fe60000) { id = 0; x = MADD(2.0, x, -one) / (2.0 + x); }
      else { id = 1; x = (x - one) / (x + one); }
    } else {
      if (ix < 0x40038000) { id = 2; x = (x - 1.5) / MADD(1.5, x, one); }
      else { id = 3; x = -1.0 / x; }
    }
  }
  double z = x * x;
  double w = z * z;
  // s1 = z * (aT[0] + w * (aT[2] + w * (aT[4] + w * (aT[6] + w * (aT[8] + w * aT[10])))))
  double s1 = z * MADD(w, MADD(w, MADD(w, MADD(w, MADD(w, aT[10], aT[8]), aT[6]), aT[4]), aT[2]), aT[0]);
  // s2 = w * (aT[1] + w * (aT[3] + w * (aT[5] + w * (aT[7] + w * aT[9]))))
  double s2 = w * MADD(w, MADD(w, MADD(w, MADD(w, aT[9], aT[7]), aT[5]), aT[3]), aT[1]);
  // x - x * (s1 + s2)
  if (id < 0) return MADD(-x, s1 + s2, x);
  // atanhi[id] - ((x * (s1 + s2) - atanlo[id]) - x)
  z = atanhi[id] - (MADD(x, s1 + s2, -atanlo[id]) - x);
  return (hx < 0) ? -z : z;
}

}  // namespace detail

/** Math.sin */
static inline double sin(double x) {
  double y[2];
  int32_t ix = highWord(x) & 0x7fffffff;
  if (ix <= 0x3fe921fb) return detail::kernelSin(x, 0.0, 0);
  if (ix >= 0x7ff00000) return x - x;
  int n = detail::remPio2(x, y);
  switch (n & 3) {
    case 0: return detail::kernelSin(y[0], y[1], 1);
    case 1: return detail::kernelCos(y[0], y[1]);
    case 2: return -detail::kernelSin(y[0], y[1], 1);
    default: return -detail::kernelCos(y[0], y[1]);
  }
}

/** Math.cos */
static inline double cos(double x) {
  double y[2];
  int32_t ix = highWord(x) & 0x7fffffff;
  if (ix <= 0x3fe921fb) return detail::kernelCos(x, 0.0);
  if (ix >= 0x7ff00000) return x - x;
  int n = detail::remPio2(x, y);
  switch (n & 3) {
    case 0: return detail::kernelCos(y[0], y[1]);
    case 1: return -detail::kernelSin(y[0], y[1], 1);
    case 2: return -detail::kernelCos(y[0], y[1]);
    default: return detail::kernelSin(y[0], y[1], 1);
  }
}

/** Math.atan2 */
static inline double atan2(double y, double x) {
  static const double tiny = 1.0e-300, zero = 0.0,
    pi_o_4 = 7.8539816339744827900E-01, pi_o_2 = 1.5707963267948965580E+00,
    pi = 3.1415926535897931160E+00, pi_lo = 1.2246467991473531772E-16;
  int32_t hx = highWord(x), ix = hx & 0x7fffffff;
  uint32_t lx = lowWord(x);
  int32_t hy = highWord(y), iy = hy & 0x7fffffff;
  uint32_t ly = lowWord(y);
  if (((static_cast<uint32_t>(ix) | ((lx | (0u - lx)) >> 31)) > 0x7ff00000u) ||
      ((static_cast<uint32_t>(iy) | ((ly | (0u - ly)) >> 31)) > 0x7ff00000u))
    return x + y;
  if (hx == 0x3ff00000 && lx == 0) return detail::fdAtan(y);
  int m = ((hy >> 31) & 1) | ((hx >> 30) & 2);
  if ((static_cast<uint32_t>(iy) | ly) == 0) {
    switch (m) {
      case 0: case 1: return y;
      case 2: return pi + tiny;
      case 3: return -pi - tiny;
    }
  }
  if ((static_cast<uint32_t>(ix) | lx) == 0) return (hy < 0) ? -pi_o_2 - tiny : pi_o_2 + tiny;
  if (ix == 0x7ff00000) {
    if (iy == 0x7ff00000) {
      switch (m) {
        case 0: return pi_o_4 + tiny;
        case 1: return -pi_o_4 - tiny;
        case 2: return 3.0 * pi_o_4 + tiny;
        case 3: return -3.0 * pi_o_4 - tiny;
      }
    } else {
      switch (m) {
        case 0: return zero;
        case 1: return -zero;
        case 2: return pi + tiny;
        case 3: return -pi - tiny;
      }
    }
  }
  if (iy == 0x7ff00000) return (hy < 0) ? -pi_o_2 - tiny : pi_o_2 + tiny;
  double z;
  int k = (iy - ix) >> 20;
  if (k > 60) { z = pi_o_2 + 0.5 * pi_lo; m &= 1; }
  else if (hx < 0 && k < -60) z = 0.0;
  else z = detail::fdAtan(std::fabs(y / x));
  switch (m) {
    case 0: return z;
    case 1: return -z;
    case 2: return pi - (z - pi_lo);
    default: return (z - pi_lo) - pi;
  }
}

/** Math.exp */
static inline double exp(double x) {
  static const double one = 1.0, halF[2] = { 0.5, -0.5 }, huge = 1.0e+300,
    twom1000 = 9.33263618503218878990e-302, two1023 = 8.988465674311579539e307,
    o_threshold = 7.09782712893383973096e+02, u_threshold = -7.45133219101941108420e+02,
    ln2HI[2] = { 6.93147180369123816490e-01, -6.93147180369123816490e-01 },
    ln2LO[2] = { 1.90821492927058770002e-10, -1.90821492927058770002e-10 },
    invln2 = 1.44269504088896338700e+00,
    P1 = 1.66666666666666019037e-01, P2 = -2.77777777770155933842e-03,
    P3 = 6.61375632143793436117e-05, P4 = -1.65339022054652515390e-06,
    P5 = 4.13813679705723846039e-08, E = 2.718281828459045;
  double y, hi = 0.0, lo = 0.0, c, t, twopk;
  int32_t k = 0, xsb;
  uint32_t hx = static_cast<uint32_t>(highWord(x));
  xsb = (hx >> 31) & 1;
  hx &= 0x7fffffff;
  if (hx >= 0x40862E42) {
    if (hx >= 0x7ff00000) {
      uint32_t lx = lowWord(x);
      if (((hx & 0xfffff) | lx) != 0) return x + x;
      return (xsb == 0) ? x : 0.0;
    }
    if (x > o_threshold) return huge * huge;
    if (x < u_threshold) return twom1000 * twom1000;
  }
  if (hx > 0x3fd62e42) {
    if (hx < 0x3FF0A2B2) {
      // V8 returns the constant e for an argument of exactly 1.
      if (x == 1.0) return E;
      hi = x - ln2HI[xsb];
      lo = ln2LO[xsb];
      k = 1 - xsb - xsb;
    } else {
      k = static_cast<int32_t>(detail::MADD(invln2, x, halF[xsb]));
      t = k;
      hi = detail::MADD(-t, ln2HI[0], x);
      lo = t * ln2LO[0];
    }
    x = hi - lo;
  } else if (hx < 0x3e300000) {
    if (huge + x > one) return one + x;
    k = 0;
  } else {
    k = 0;
  }
  t = x * x;
  if (k >= -1021) twopk = withWords(0x3ff00000 + static_cast<int32_t>(static_cast<uint32_t>(k) << 20), 0);
  else twopk = withWords(0x3ff00000 + static_cast<int32_t>(static_cast<uint32_t>(k + 1000) << 20), 0);
  // c = x - t * (P1 + t * (P2 + t * (P3 + t * (P4 + t * P5))))
  c = detail::MADD(-t, detail::MADD(t, detail::MADD(t, detail::MADD(t, detail::MADD(t, P5, P4), P3), P2), P1), x);
  if (k == 0) return one - ((x * c) / (c - 2.0) - x);
  y = one - ((lo - (x * c) / (2.0 - c)) - hi);
  if (k >= -1021) {
    if (k == 1024) return y * 2.0 * two1023;
    return y * twopk;
  }
  return y * twopk * twom1000;
}

/** Math.hypot as V8 computes it: scale by the largest magnitude, Kahan-sum the squares. */
static inline double hypotN(const double* values, int length) {
  if (length == 0) return 0;
  double absValues[4];
  bool oneArgIsNaN = false;
  double maximum = 0;
  for (int i = 0; i < length; i++) {
    absValues[i] = 0;
    const double value = values[i];
    if (isNaN(value)) {
      oneArgIsNaN = true;
    } else {
      const double a = std::fabs(value);
      absValues[i] = a;
      if (a > maximum) maximum = a;
    }
  }
  if (maximum == HUGE_VAL) return HUGE_VAL;
  if (oneArgIsNaN) return std::nan("");
  if (maximum == 0) return 0;
  double sum = 0, compensation = 0;
  for (int i = 0; i < length; i++) {
    const double n = absValues[i] / maximum;
    const double summand = (n * n) - compensation;
    const double preliminary = sum + summand;
    compensation = (preliminary - sum) - summand;
    sum = preliminary;
  }
  return std::sqrt(sum) * maximum;
}
static inline double hypot(double a, double b) { const double v[2] = { a, b }; return hypotN(v, 2); }
static inline double hypot(double a, double b, double c) { const double v[3] = { a, b, c }; return hypotN(v, 3); }

/**
 * Number.parseFloat over UTF-16 text: the longest prefix that is a decimal literal, NaN when there is none.
 * The digits go through strtod, which rounds correctly like the JS conversion does.
 */
static inline double parseFloat(const char16_t* text, size_t length) {
  size_t i = 0;
  auto isSpace = [](char16_t c) {
    return c == 0x20 || (c >= 0x09 && c <= 0x0d) || c == 0xa0 || c == 0xfeff || c == 0x2028 || c == 0x2029 ||
      c == 0x1680 || (c >= 0x2000 && c <= 0x200a) || c == 0x202f || c == 0x205f || c == 0x3000;
  };
  while (i < length && isSpace(text[i])) i++;
  char buffer[512];
  size_t n = 0;
  size_t start = i;
  if (i < length && (text[i] == u'+' || text[i] == u'-')) buffer[n++] = static_cast<char>(text[i++]);
  static const char16_t infinity[] = u"Infinity";
  if (length - i >= 8) {
    bool match = true;
    for (int k = 0; k < 8; k++) if (text[i + k] != infinity[k]) { match = false; break; }
    if (match) return (n == 1 && buffer[0] == '-') ? -HUGE_VAL : HUGE_VAL;
  }
  size_t digits = 0;
  while (i < length && text[i] >= u'0' && text[i] <= u'9' && n < 480) { buffer[n++] = static_cast<char>(text[i++]); digits++; }
  if (i < length && text[i] == u'.') {
    size_t save = i, saveN = n;
    buffer[n++] = '.'; i++;
    size_t fraction = 0;
    while (i < length && text[i] >= u'0' && text[i] <= u'9' && n < 480) { buffer[n++] = static_cast<char>(text[i++]); fraction++; }
    if (digits == 0 && fraction == 0) { i = save; n = saveN; }
    digits += fraction;
  }
  if (digits == 0) { (void)start; return std::nan(""); }
  if (i < length && (text[i] == u'e' || text[i] == u'E')) {
    size_t save = i, saveN = n;
    buffer[n++] = 'e'; i++;
    if (i < length && (text[i] == u'+' || text[i] == u'-')) buffer[n++] = static_cast<char>(text[i++]);
    size_t exponent = 0;
    while (i < length && text[i] >= u'0' && text[i] <= u'9' && n < 500) { buffer[n++] = static_cast<char>(text[i++]); exponent++; }
    if (exponent == 0) { i = save; n = saveN; }
  }
  buffer[n] = 0;
  return std::strtod(buffer, nullptr);
}

}  // namespace js
