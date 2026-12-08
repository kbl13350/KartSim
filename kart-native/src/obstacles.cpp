// Ports of client/src/resources/track-prs-animation.ts, resources/moving-obstacle.ts (MovingObstacleAnimator),
// world/obstacle-surface.ts, world/obstacle-lifecycle.ts and bench/obstacle-scene.ts.
#include "obstacles.h"
#include "track.h"

#include <cstring>
#include <limits>

namespace kart {

static const double kInfinity = std::numeric_limits<double>::infinity();

// ---------------------------------------------------------------- track-prs-animation.ts

/** The bits of the value as a float32. */
static inline uint32_t floatWord(double value) {
  const float single = static_cast<float>(f32(value));
  uint32_t bits;
  std::memcpy(&bits, &single, 4);
  return bits;
}

static double unsignedFloat(double value) {
  if (!js::isFinite(value) || value < 0 || value > 4294967296.0) fail("a track animation time does not fit 32 bits (Track PRS u32 conversion)");
  return js::toUint32(js::trunc(f32(value)));
}

/**
 * mapPrsTime for a runtime nobody has played, stopped or re-timed: obstacle-scene.ts only creates runtimes and
 * samples them, so frequencyOverride stays 1 and cycleModeOverride and frozenTime stay undefined.
 */
static double mapPrsTime(const PrsTrack& base, PrsRuntime& runtime, double time, double start, double stop) {
  if (runtime.anchor == 0 && time != 0) runtime.anchor = time;
  const double begin = js::toUint32(runtime.anchor + base.phaseWord);
  double elapsed = time < begin ? 0 : js::toUint32(time + base.phaseWord - runtime.anchor);
  const double frequency = base.frequency;
  if (floatWord(frequency) != 1065353216u) elapsed = unsignedFloat(f32(f32(elapsed) * frequency));
  const double span = unsignedFloat(f32(f32(js::toUint32(stop - start)) * frequency));
  if (span == 0) return elapsed;
  const double cycleMode = base.cycleMode;
  // Signed: a loop that starts before 0 maps its first frames below 0.
  if (cycleMode == 0) return js::toInt32(js::mod(elapsed, span) + start);
  if (cycleMode == 1) {
    const double cycle = js::toUint32(js::floor(elapsed / span));
    if (cycle != runtime.previousCycle) runtime.reverseHalf = !runtime.reverseHalf;
    runtime.previousCycle = cycle;
    const double offset = js::mod(elapsed, span);
    return runtime.reverseHalf ? js::toUint32(span - offset) : offset;
  }
  if (cycleMode == 2) return elapsed < start ? start : elapsed > stop ? stop : elapsed;
  return time;
}

static inline int keyIndex(const std::vector<double>& times, double time) {
  const int count = static_cast<int>(times.size());
  if (count == 0) fail("a track animation channel has no key");
  int index = 0;
  while (index + 1 < count && time > times[index + 1]) index++;
  return index;
}

static inline double keyRatio(double start, double stop, double time) {
  const double span = js::toUint32(stop - start);
  return span == 0 ? 0 : f32(f32(js::toUint32(time - start)) / f32(span));
}

static void sampleVec3(double* output, const PrsChannel& channel, double time) {
  const int count = static_cast<int>(channel.times.size());
  const int first = keyIndex(channel.times, time);
  const int second = first + 1 < count - 1 ? first + 1 : count - 1;
  const double* values = channel.values.data();
  if (first == second || channel.type == 3) {
    output[0] = values[first * 3];
    output[1] = values[first * 3 + 1];
    output[2] = values[first * 3 + 2];
    return;
  }
  const double ratio = keyRatio(channel.times[first], channel.times[second], time);
  const double complement = f32(1 - ratio);
  output[0] = f32(f32(values[first * 3] * complement) + f32(values[second * 3] * ratio));
  output[1] = f32(f32(values[first * 3 + 1] * complement) + f32(values[second * 3 + 1] * ratio));
  output[2] = f32(f32(values[first * 3 + 2] * complement) + f32(values[second * 3 + 2] * ratio));
}

static double sampleScalar(const PrsScalarChannel& channel, double time) {
  const int count = static_cast<int>(channel.times.size());
  const int first = keyIndex(channel.times, time);
  const int second = first + 1 < count - 1 ? first + 1 : count - 1;
  if (first == second || channel.type == 3) return channel.values[first];
  const double ratio = keyRatio(channel.times[first], channel.times[second], time);
  const double delta = f32(channel.values[second] - channel.values[first]);
  double cubic = f32(f32(f32(channel.outgoing[first] + channel.incoming[second]) - f32(2 * delta)));
  cubic = f32(f32(cubic * ratio) + f32(f32(3 * delta) - f32(f32(2 * channel.outgoing[first]) + channel.incoming[second])));
  cubic = f32(f32(cubic * ratio) + channel.outgoing[first]);
  return f32(f32(cubic * ratio) + channel.values[first]);
}

static inline double scaleQuaternionNorm(double norm, double estimate) {
  return f32(estimate * f32(f32(f32(f32(estimate * estimate) * norm) - f32(0.95906597)) * f32(-0.53251559) + f32(1.0214351)));
}

/** Release approximation for interpolating and normalizing quaternion keys. */
static void approximateQuaternion(double* output, const double* first, const double* second, double ratio) {
  const double a0 = first[0], a1 = first[1], a2 = first[2], a3 = first[3];
  const double b0 = second[0], b1 = second[1], b2 = second[2], b3 = second[3];
  const double dot = f32(f32(f32(f32(b1 * a1) + f32(b0 * a0)) + f32(a2 * b2)) + f32(a3 * b3));
  double adjustment = f32(1 - f32(dot * f32(0.82279688)));
  adjustment = f32(f32(adjustment * adjustment) * f32(0.58549219));
  double weight;
  if (ratio > 0.5) {
    const double reverse = f32(1 - ratio);
    weight = f32(1 - f32(f32(f32(f32(f32(reverse + reverse) - 3) * f32(adjustment * reverse)) + 1 + adjustment) * reverse));
  } else {
    weight = f32(f32(f32(f32(f32(ratio + ratio) - 3) * f32(adjustment * ratio)) + 1 + adjustment) * ratio);
  }
  output[0] = f32(f32(b0 - a0) * weight + a0);
  output[1] = f32(f32(b1 - a1) * weight + a1);
  output[2] = f32(f32(b2 - a2) * weight + a2);
  output[3] = f32(f32(b3 - a3) * weight + a3);
  const double norm = f32(f32(f32(output[0] * output[0] + output[1] * output[1]) + output[2] * output[2]) + output[3] * output[3]);
  double inverse = f32(f32(norm - f32(0.95906597)) * f32(-0.53251559) + f32(1.0214351));
  if (norm <= f32(0.91521198)) {
    inverse = scaleQuaternionNorm(norm, inverse);
    if (norm <= f32(0.6521197)) inverse = scaleQuaternionNorm(norm, inverse);
  }
  for (int index = 0; index < 4; index++) output[index] = f32(output[index] * inverse);
}

static void axisQuaternion(double* quaternion, double angle, int axis) {
  const double half = f32(angle * 0.5);
  quaternion[0] = f32(js::cos(half)); quaternion[1] = 0; quaternion[2] = 0; quaternion[3] = 0;
  quaternion[axis + 1] = f32(js::sin(half));
}

static void multiplyQuaternions(double* out, const double* left, const double* right) {
  const double a = left[0], b = left[1], c = left[2], d = left[3];
  const double e = right[0], f = right[1], g = right[2], h = right[3];
  out[0] = f32(f32(f32(f32(a * e) - f32(b * f)) - f32(c * g)) - f32(d * h));
  out[1] = f32(f32(f32(f32(a * f) + f32(b * e)) + f32(c * h)) - f32(d * g));
  out[2] = f32(f32(f32(f32(a * g) - f32(b * h)) + f32(c * e)) + f32(d * f));
  out[3] = f32(f32(f32(f32(a * h) + f32(b * g)) - f32(c * f)) + f32(d * e));
}

static void quaternionBasis(double output[3][3], const double* quaternion) {
  const double a = quaternion[0], b = quaternion[1], c = quaternion[2], d = quaternion[3];
  output[0][0] = f32(1 - f32(2 * f32(f32(c * c) + f32(d * d))));
  output[0][1] = f32(2 * f32(f32(b * c) - f32(a * d)));
  output[0][2] = f32(2 * f32(f32(b * d) + f32(a * c)));
  output[1][0] = f32(2 * f32(f32(b * c) + f32(a * d)));
  output[1][1] = f32(1 - f32(2 * f32(f32(b * b) + f32(d * d))));
  output[1][2] = f32(2 * f32(f32(c * d) - f32(a * b)));
  output[2][0] = f32(2 * f32(f32(b * d) - f32(a * c)));
  output[2][1] = f32(2 * f32(f32(c * d) + f32(a * b)));
  output[2][2] = f32(1 - f32(2 * f32(f32(b * b) + f32(c * c))));
}

static void sampleRotation(double output[3][3], const PrsTrack& track, double time) {
  if (track.rotationKind == 2) {
    const PrsChannel& channel = track.quaternion;
    const int count = static_cast<int>(channel.times.size());
    const int first = keyIndex(channel.times, time);
    const int second = first + 1 < count - 1 ? first + 1 : count - 1;
    double quaternion[4];
    if (first == second) {
      for (int index = 0; index < 4; index++) quaternion[index] = channel.values[first * 4 + index];
    } else {
      approximateQuaternion(quaternion, &channel.values[first * 4], &channel.values[second * 4],
        keyRatio(channel.times[first], channel.times[second], time));
    }
    quaternionBasis(output, quaternion);
    return;
  }
  const double x = sampleScalar(track.axes[0], time);
  const double y = sampleScalar(track.axes[1], time);
  const double z = sampleScalar(track.axes[2], time);
  double qz[4], qy[4], qx[4], zy[4], zyx[4];
  axisQuaternion(qz, z, 2);
  axisQuaternion(qy, y, 1);
  multiplyQuaternions(zy, qz, qy);
  axisQuaternion(qx, x, 0);
  multiplyQuaternions(zyx, zy, qx);
  quaternionBasis(output, zyx);
}

// ---------------------------------------------------------------- obstacle-scene.ts

/** localTransform() then composeMatrix(): the node's own column-major matrix at `timeMs`. */
static void localMatrix(double* m, const ObstacleNode& node, const PrsTrack* track, PrsRuntime* runtime, double timeMs) {
  double position[3] = { node.position[0], node.position[1], node.position[2] };
  double scale[3] = { node.scale[0], node.scale[1], node.scale[2] };
  double sampled[3][3];
  const double (*basis)[3] = node.basis;
  if (track) {
    // applyTrackPrs: one channel after the other, each mapping the tick through its own key range.
    const double tick = js::toUint32(js::trunc(timeMs));
    if (track->position.present)
      sampleVec3(position, track->position, mapPrsTime(*track, *runtime, tick, track->position.rangeStart, track->position.rangeStop));
    if (track->rotationKind != 0) {
      sampleRotation(sampled, *track, mapPrsTime(*track, *runtime, tick, track->rotationStart, track->rotationStop));
      basis = sampled;
    }
    if (track->scale.present)
      sampleVec3(scale, track->scale, mapPrsTime(*track, *runtime, tick, track->scale.rangeStart, track->scale.rangeStop));
  }
  const double sx = scale[0], sy = scale[1], sz = scale[2];
  m[0] = basis[0][0] * sx; m[1] = basis[1][0] * sx; m[2] = basis[2][0] * sx; m[3] = 0;
  m[4] = basis[0][1] * sy; m[5] = basis[1][1] * sy; m[6] = basis[2][1] * sy; m[7] = 0;
  m[8] = basis[0][2] * sz; m[9] = basis[1][2] * sz; m[10] = basis[2][2] * sz; m[11] = 0;
  m[12] = position[0]; m[13] = position[1]; m[14] = position[2]; m[15] = 1;
}

static void multiply(double* out, const double* a, const double* b) {
  for (int column = 0; column < 4; column++) {
    for (int row = 0; row < 4; row++) {
      out[column * 4 + row] = a[row] * b[column * 4]
        + a[4 + row] * b[column * 4 + 1]
        + a[8 + row] * b[column * 4 + 2]
        + a[12 + row] * b[column * 4 + 3];
    }
  }
}

void ObstacleManager::attach(const Scene& s) {
  scene = &s;
  states.clear();
  states.resize(s.obstacles.size());
  for (size_t index = 0; index < states.size(); index++) {
    const ObstacleModel& model = s.obstacles[index];
    State& state = states[index];
    state.bindings.assign(model.bindings.size(), Binding());
    state.runtimes.assign(model.tracks.size(), PrsRuntime());
    state.matrices.assign(model.nodes.size() * 16, 0.0);
  }
  surface.reset();
  paired = false;
  hasPending = false;
  pending.clear();
}

void ObstacleManager::render(double timeMs) {
  // The bounds obstacle-scene.ts also computes here are only tested for existence by the animator.
  for (size_t index = 0; index < states.size(); index++) {
    const ObstacleModel& model = scene->obstacles[index];
    State& state = states[index];
    double local[16];
    for (size_t n = 0; n < model.nodes.size(); n++) {
      const ObstacleNode& node = model.nodes[n];
      double* matrix = &state.matrices[n * 16];
      if (node.parent < 0) {
        localMatrix(matrix, node, node.prs < 0 ? nullptr : &model.tracks[node.prs],
          node.prs < 0 ? nullptr : &state.runtimes[node.prs], timeMs);
      } else {
        localMatrix(local, node, node.prs < 0 ? nullptr : &model.tracks[node.prs],
          node.prs < 0 ? nullptr : &state.runtimes[node.prs], timeMs);
        multiply(matrix, &state.matrices[static_cast<size_t>(node.parent) * 16], local);
      }
    }
  }
}

void ObstacleManager::reset(double timeMs) {
  surface.reset();
  paired = false;
  for (State& state : states) {
    // MovingObstacleAnimator.reset: forget the previous frame; centre, radius and the normals stay.
    state.lastUpdateMs = 0;
    state.currentTriangles.clear();
    for (Binding& binding : state.bindings) {
      binding.hasPreviousCenter = false;
      binding.motion = vec(0, 0, 0);
    }
    for (PrsRuntime& runtime : state.runtimes) runtime = PrsRuntime();
  }
  render(timeMs);
}

void ObstacleManager::beforeStep() {
  scene->obstacleSurface = surface;
  hasPending = false;
  pending.clear();
}

void ObstacleManager::afterStep(double timeMs) {
  surface = scene->obstacleSurface;
  render(timeMs);
}

// ---------------------------------------------------------------- moving-obstacle.ts

static inline double dot3Float32(double a, double x, double b, double y, double c, double z) {
  return f32(f32(f32(a * x) + f32(b * y)) + f32(c * z));
}

/** Convert the model's y-up matrix and vertices to the game's collision axes. */
static inline Vec3 transformObstaclePoint(const double* point, const double* matrix) {
  const double x = f32(dot3Float32(matrix[0], point[0], matrix[4], point[1], matrix[8], point[2]) + matrix[12]);
  const double y = f32(dot3Float32(matrix[1], point[0], matrix[5], point[1], matrix[9], point[2]) + matrix[13]);
  const double z = f32(dot3Float32(matrix[2], point[0], matrix[6], point[1], matrix[10], point[2]) + matrix[14]);
  return vec(x, z, f32(-y));
}

static inline double pointDistanceSquared(const Vec3& point, const Vec3& center) {
  const double dx = point.x - center.x;
  const double dy = point.y - center.y;
  const double dz = point.z - center.z;
  return dx * dx + dy * dy + dz * dz;
}

void ObstacleManager::updateTriangles(int index, double now) {
  const ObstacleModel& model = scene->obstacles[index];
  State& state = states[index];
  const double elapsed = js::toUint32(now - state.lastUpdateMs);
  const size_t count = model.bindings.size();
  state.currentTriangles.resize(count);
  const double third = f32(0.3333300054);
  for (size_t i = 0; i < count; i++) {
    const ObstacleBinding& source = model.bindings[i];
    Binding& binding = state.bindings[i];
    const double* matrix = &states[source.state].matrices[static_cast<size_t>(source.node) * 16];
    ObstacleTriangle& triangle = state.currentTriangles[i];
    const Vec3 a = transformObstaclePoint(source.a, matrix);
    const Vec3 b = transformObstaclePoint(source.b, matrix);
    const Vec3 c = transformObstaclePoint(source.c, matrix);
    // obstacleTriangleNormal; a degenerate triangle keeps the normal it had.
    const Vec3 ab = vec(f32(b.x - a.x), f32(b.y - a.y), f32(b.z - a.z));
    const Vec3 ac = vec(f32(c.x - a.x), f32(c.y - a.y), f32(c.z - a.z));
    const Vec3 cross = vec(
      f32(f32(ab.y * ac.z) - f32(ab.z * ac.y)),
      f32(f32(ab.z * ac.x) - f32(ab.x * ac.z)),
      f32(f32(ab.x * ac.y) - f32(ab.y * ac.x)));
    const double length = f32(js::sqrt(f32(f32(f32(cross.x * cross.x) + f32(cross.z * cross.z)) + f32(cross.y * cross.y))));
    if (length > 0) binding.normal = vec(f32(cross.x / length), f32(cross.y / length), f32(cross.z / length));
    // obstacleTriangleCenter
    const Vec3 center = vec(
      f32(f32(f32(a.x + b.x) + c.x) * third),
      f32(f32(f32(a.y + b.y) + c.y) * third),
      f32(f32(f32(a.z + b.z) + c.z) * third));
    if (binding.hasPreviousCenter && elapsed != 0) {
      binding.motion = vec(
        f32(f32(f32(center.x - binding.previousCenter.x) * 1e3) / f32(elapsed)),
        f32(f32(f32(center.y - binding.previousCenter.y) * 1e3) / f32(elapsed)),
        f32(f32(f32(center.z - binding.previousCenter.z) * 1e3) / f32(elapsed)));
    }
    binding.previousCenter = center;
    binding.hasPreviousCenter = true;
    triangle.a = a; triangle.b = b; triangle.c = c;
    triangle.normal = binding.normal;
    triangle.motion = binding.motion;
    triangle.ab = ab; triangle.ac = ac;
    triangle.velFactor = model.velFactor;
    triangle.pressMode = model.pressMode;
  }
  state.center = vec(0, 0, 0);
  if (count > 0) {
    const double total = f32(static_cast<double>(count));
    double x = 0, y = 0, z = 0;
    for (const Binding& binding : state.bindings) x = f32(x + binding.previousCenter.x);
    for (const Binding& binding : state.bindings) y = f32(y + binding.previousCenter.y);
    for (const Binding& binding : state.bindings) z = f32(z + binding.previousCenter.z);
    state.center = vec(f32(x / total), f32(y / total), f32(z / total));
  }
  state.lastUpdateMs = now;
}

/** MovingObstacleAnimator.update */
void ObstacleManager::updateAnimator(int index, double timeMs, const Vec3* camera) {
  State& state = states[index];
  const double now = js::toUint32(js::trunc(timeMs));
  const bool first = state.lastUpdateMs == 0;
  if (first) state.lastUpdateMs = now;
  if (!first && camera && js::toUint32(now - state.lastUpdateMs) < 333) {
    // shouldThrottle: a paired obstacle far from the kart keeps its triangles for up to a third of a second.
    const double range = f32(f32(state.radius * 4) + 10);
    const double dx = f32(state.center.x - camera->x);
    const double dy = f32(state.center.y - camera->y);
    const double dz = f32(state.center.z - camera->z);
    if (f32(f32(f32(dx * dx) + f32(dz * dz)) + f32(dy * dy)) > f32(range * range)) return;
  }
  updateTriangles(index, now);
  // obstacleTriangleRadius: plain doubles, so a ±1e38 sentinel cannot overflow.
  double squared = 0;
  for (const ObstacleTriangle& triangle : state.currentTriangles) {
    squared = js::max(js::max(js::max(squared, pointDistanceSquared(triangle.a, state.center)),
      pointDistanceSquared(triangle.b, state.center)), pointDistanceSquared(triangle.c, state.center));
  }
  state.radius = f32(js::sqrt(squared));
}

// ---------------------------------------------------------------- obstacle-lifecycle.ts (resourceVersion p3553)

void ObstacleManager::updateWorldObstacles(double timeMs, const Vec3& pairedPosition) {
  if (states.empty()) return;
  hasPending = false;
  pending.clear();
  for (size_t index = 0; index < states.size(); index++)
    updateAnimator(static_cast<int>(index), timeMs, paired ? &pairedPosition : nullptr);
}

/** Captures at most eight nearby animator triangle sets for the next frame. */
void ObstacleManager::registerWorldObstaclePair(const Vec3& position) {
  if (states.empty()) return;
  paired = true;
  hasPending = true;
  pending.clear();
  int registered = 0;
  for (size_t index = 0; index < states.size(); index++) {
    const State& state = states[index];
    const double radius = f32(state.radius * 4);
    const double dx = f32(state.center.x - position.x);
    const double dy = f32(state.center.y - position.y);
    const double dz = f32(state.center.z - position.z);
    const double distanceSquared = f32(f32(f32(dx * dx) + f32(dz * dz)) + f32(dy * dy));
    if (distanceSquared < f32(radius * radius) && registered < 8) {
      pending.push_back(static_cast<int>(index));
      registered += 1;
    }
  }
}

void ObstacleManager::commitWorldObstacleSnapshot() {
  if (states.empty()) return;
  size_t total = 0;
  if (hasPending) for (int index : pending) total += states[index].currentTriangles.size();
  if (total == 0) scene->obstacleSurface.reset();
  else {
    // The surface keeps the triangles of this tick: the animators overwrite theirs on the next one.
    std::shared_ptr<ObstacleSurface> next = std::make_shared<ObstacleSurface>();
    next->triangles.reserve(total);
    for (int index : pending) {
      const std::vector<ObstacleTriangle>& triangles = states[index].currentTriangles;
      next->triangles.insert(next->triangles.end(), triangles.begin(), triangles.end());
    }
    scene->obstacleSurface = std::move(next);
  }
  hasPending = false;
  pending.clear();
}

// ---------------------------------------------------------------- obstacle-surface.ts

double ObstacleSurface::queryBest(const Vec3& origin, const Vec3& movement, bool includeWalls, int* best) const {
  *best = -1;
  double bestFraction = kInfinity;
  const int count = static_cast<int>(triangles.size());
  for (int index = 0; index < count; index++) {
    const ObstacleTriangle& triangle = triangles[index];
    if (!includeWalls && js::abs(triangle.normal.y) < 0.6499999761581421) continue;
    double fraction;
    if (!rayTriangleFraction(triangle.a, triangle.ab, triangle.ac, origin, movement, &fraction) || fraction >= bestFraction) continue;
    *best = index;
    bestFraction = fraction;
  }
  return bestFraction;
}

void ObstacleSurface::buildHit(RayHit& hit, int best, const Vec3& origin, const Vec3& movement, double fraction) const {
  if (best < 0) fail("ObstacleSurface.buildHit has no best triangle");
  const ObstacleTriangle& triangle = triangles[best];
  hit.point.x = f32(origin.x + f32(movement.x * fraction));
  hit.point.y = f32(origin.y + f32(movement.y * fraction));
  hit.point.z = f32(origin.z + f32(movement.z * fraction));
  hit.normal = triangle.normal;
  hit.fraction = fraction;
  hit.roadDescriptor = nullptr;
  hit.auxiliaryDirection = vec(0, 1, 0);
  hit.surfaceVelocity = triangle.motion;
  hit.obstacleSource = true;
}

void ObstacleSurface::queryObb(const ObbBox& box, std::vector<ObstacleHit>& matches) const {
  for (const ObstacleTriangle& triangle : triangles) {
    if (!triangleIntersectsOrientedBox(triangle.a, triangle.b, triangle.c, box)) continue;
    ObstacleHit match;
    match.normal = triangle.normal;
    match.motion = triangle.motion;
    match.velFactor = triangle.velFactor;
    match.pressMode = triangle.pressMode;
    matches.push_back(match);
  }
}

// ---------------------------------------------------------------- parity trace

void ObstacleManager::digest(double* count, double* hashA, double* hashB) const {
  Digest digest;
  double triangles = 0;
  for (const State& state : states) {
    for (const ObstacleTriangle& triangle : state.currentTriangles) {
      digest.mix(triangle.a); digest.mix(triangle.b); digest.mix(triangle.c); digest.mix(triangle.normal); digest.mix(triangle.motion);
      digest.mix(triangle.velFactor);
      triangles += 1;
    }
  }
  *count = triangles;
  *hashA = digest.a;
  *hashB = digest.b;
}

}  // namespace kart
