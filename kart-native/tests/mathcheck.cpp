// Compares src/jsmath.h with the records written by mathcheck.mjs, bit for bit (any NaN equals any NaN).
#include "../src/jsmath.h"
#include <cstdio>
#include <vector>

int main() {
  static const char* names[] = { "sin", "cos", "atan2", "exp", "hypot2", "hypot3", "round", "max", "min", "toUint32", "toInt32", "mod", "fround" };
  long total[13] = {0}, bad[13] = {0};
  double record[5];
  while (std::fread(record, 8, 5, stdin) == 5) {
    const int id = static_cast<int>(record[0]);
    const double a = record[1], b = record[2], c = record[3], want = record[4];
    double got = 0;
    switch (id) {
      case 0: got = js::isFinite(a) && js::abs(a) > 8e5 ? std::nan("") : js::sin(a); break;
      case 1: got = js::isFinite(a) && js::abs(a) > 8e5 ? std::nan("") : js::cos(a); break;
      case 2: got = js::atan2(a, b); break;
      case 3: got = js::exp(a); break;
      case 4: got = js::hypot(a, b); break;
      case 5: got = js::hypot(a, b, c); break;
      case 6: got = js::round(a); break;
      case 7: got = js::max(a, b); break;
      case 8: got = js::min(a, b); break;
      case 9: got = static_cast<double>(js::toUint32(a)); break;
      case 10: got = static_cast<double>(js::toInt32(a)); break;
      case 11: got = js::mod(a, b); break;
      case 12: got = js::f32(a); break;
      default: std::fprintf(stderr, "unknown function id %d\n", id); return 2;
    }
    total[id]++;
    const bool same = (js::isNaN(got) && js::isNaN(want)) || js::bitsOf(got) == js::bitsOf(want);
    if (!same) {
      if (bad[id]++ < 5) std::fprintf(stderr, "MISMATCH %s(%.17g, %.17g, %.17g): js %.17g native %.17g\n", names[id], a, b, c, want, got);
    }
  }
  long failures = 0;
  for (int i = 0; i < 13; i++) { std::printf("%-9s %9ld checked, %ld different\n", names[i], total[i], bad[i]); failures += bad[i]; }
  return failures ? 1 : 0;
}
