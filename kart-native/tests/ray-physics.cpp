// #27. Run by build.sh check. These are the very inputs of the wheel on village_R01 triangle 1716.
#include "../src/obstacles.h"

#include <cassert>
#include <cstring>

using namespace kart;

static uint32_t bits(float value) {
  uint32_t word;
  std::memcpy(&word, &value, sizeof(word));
  return word;
}

int main() {
  const Vec3 a = vec(320.05035f, 26.849836f, -1116.332f);
  const Vec3 ab = subtracted(vec(320.03f, 26.849836f, -1086.332f), a);
  const Vec3 ac = subtracted(vec(400.0489f, 46.84984f, -1116.2775f), a);
  const Vec3 origin = vec(328.1436f, 29.667374f, -1108.2222f);
  const Vec3 movement = vec(-0.095013484f, -0.98609227f, 0.13636135f);
  for (bool road : { false, true }) {
    for (auto version : { PhysicsVersion::Current, PhysicsVersion::Legacy }) {
      const bool legacy = version == PhysicsVersion::Legacy;
      double t;
      assert(rayTriangleFraction(a, ab, ac, origin, movement, &t, version, road));
      assert(bits(t) == (legacy ? 0x3f52e633u : 0x3f52e631u));
      assert(bits(origin.y + f32(movement.y * t)) == (legacy ? 0x41e6d70du : 0x41e6d70eu));

      // Both cutoffs round to float on moving roads and obstacles. Static roads retain a double only on +epsilon.
      for (double d : { f32(0.0001), f32(-0.0001) }) {
        const bool hit = rayTriangleFraction(vec(), vec(0, 0, 1), vec(1, 0, 0), vec(0.25, d / 2, 0.25),
          vec(0, -d, 0), &t, version, road);
        assert(hit == (legacy || !road || d < 0));
        if (hit) assert(t == 0.5);
      }
    }
  }
}
