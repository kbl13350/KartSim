// Replays a file of fuzz.ts with traps.cpp: every trap must say the same after every step.   traps-fuzz <file>
// Springs without a duration start no effect, so nothing but the field decides.
#include "traps.h"

#include <cstdio>
#include <cstdlib>

using namespace kart;

int main(int argc, char** argv) {
  std::FILE* in = argc > 1 ? std::fopen(argv[1], "rb") : nullptr;
  if (!in) { std::fprintf(stderr, "usage: traps-fuzz <file of fuzz.ts>\n"); return 2; }
  const auto next = [in](double* value) { return std::fread(value, sizeof(double), 1, in) == 1; };
  const auto read = [&next] { double value; if (!next(&value)) { std::fprintf(stderr, "the file is too short\n"); std::exit(2); } return value; };
  TrapField field;
  field.traps.resize(static_cast<size_t>(read()));
  field.cooldownMs = read();
  field.knockbackMs = 0;
  for (TrapModel& trap : field.traps) { trap.kind = 1; trap.radius = read(); }
  Vehicle vehicle;
  ItemEffects effects(vehicle);
  HazardTraps traps;
  const auto carry = [&] {
    for (size_t i = 0; i < traps.entries.size(); i++) {
      double matrix[16] = {};
      for (int axis = 12; axis < 15; axis++) matrix[axis] = read();
      traps.follow(i, matrix);
    }
  };
  long steps = 0;
  double first;
  while (next(&first)) {
    const double now = read(), x = read(), y = read(), z = read(), may = read();
    if (first) { traps.attach(field); carry(); }
    traps.meetKart(now, vec(x, y, z), may != 0, effects);
    for (const HazardTraps::Entry& entry : traps.entries) {
      const double inside = read(), triggered = read(), at = read();
      if (entry.inside == (inside != 0) && entry.triggered == (triggered != 0) && entry.triggeredAt == at) continue;
      std::printf("DIFFERENT step %ld trap %d: inside %d %g, triggered %d %g, at %.17g %.17g\n", steps, static_cast<int>(&entry - traps.entries.data()),
        entry.inside, inside, entry.triggered, triggered, entry.triggeredAt, at);
      return 1;
    }
    carry();
    steps++;
  }
  std::printf("IDENTICAL %ld steps\n", steps);
  return 0;
}
