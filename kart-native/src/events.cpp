// See events.h.
#include "events.h"
#include "track.h"

namespace kart {

// ---------------------------------------------------------------- event-geometry.ts

static inline double squaredDistance(const Vec3& a, const Vec3& b) {
  const double x = f32(a.x - b.x), y = f32(a.y - b.y), z = f32(a.z - b.z);
  return f32(f32(x * x) + f32(f32(y * y) + f32(z * z)));
}

static inline double radiusThreshold(double radius, double padding) {
  const double diameter = f32(f32(radius) * f32(2));
  const double threshold = f32(diameter + f32(padding));
  return f32(threshold * threshold);
}

static inline double dot(const double* a, const double* b) {
  return f32(f32(f32(a[0] * b[0]) + f32(a[1] * b[1])) + f32(a[2] * b[2]));
}
static inline void subtract(double* out, const double* a, const double* b) {
  for (int i = 0; i < 3; i++) out[i] = f32(a[i] - b[i]);
}
static inline void cross(double* out, const double* a, const double* b) {
  out[0] = f32(f32(a[1] * b[2]) - f32(a[2] * b[1]));
  out[1] = f32(f32(a[2] * b[0]) - f32(a[0] * b[2]));
  out[2] = f32(f32(a[0] * b[1]) - f32(a[1] * b[0]));
}

static bool separatesAxis(const double points[3][3], const double* axis, const double* half) {
  const double p0 = dot(points[0], axis), p1 = dot(points[1], axis), p2 = dot(points[2], axis);
  const double reach = f32(f32(half[0] * js::abs(axis[0])) + f32(f32(half[1] * js::abs(axis[1])) + f32(half[2] * js::abs(axis[2]))));
  return js::min(p0, p1, p2) > reach || -reach > js::max(p0, p1, p2);
}

bool eventTriangleOverlapsBox(const TrackEvents::Triangle& triangle, const ObbBox& box) {
  // The corners in the box's own axes.
  double points[3][3], edges[3][3];
  const Vec3* corners[3] = { &triangle.a, &triangle.b, &triangle.c };
  for (int p = 0; p < 3; p++) {
    const double offset[3] = {
      f32(corners[p]->x - box.center.x), f32(corners[p]->y - box.center.y), f32(corners[p]->z - box.center.z) };
    for (int i = 0; i < 3; i++) {
      const double axis[3] = { box.axes[i].x, box.axes[i].y, box.axes[i].z };
      points[p][i] = dot(offset, axis);
    }
  }
  for (int e = 0; e < 3; e++) subtract(edges[e], points[(e + 1) % 3], points[e]);
  static const double boxAxes[3][3] = { { 1, 0, 0 }, { 0, 1, 0 }, { 0, 0, 1 } };
  for (const double (&edge)[3] : edges) {
    for (const double (&boxAxis)[3] : boxAxes) {
      double axis[3];
      cross(axis, edge, boxAxis);
      if (separatesAxis(points, axis, box.halfExtents)) return false;
    }
  }
  for (int i = 0; i < 3; i++) {
    if (js::min(points[0][i], points[1][i], points[2][i]) > box.halfExtents[i] ||
      -box.halfExtents[i] > js::max(points[0][i], points[1][i], points[2][i])) return false;
  }
  // intersectsTrianglePlane
  double normal[3], side[3], nearest[3], farthest[3];
  subtract(side, points[2], points[0]);
  cross(normal, edges[0], side);
  const double offset = f32(-dot(normal, points[0]));
  for (int i = 0; i < 3; i++) {
    nearest[i] = normal[i] >= 0 ? -box.halfExtents[i] : box.halfExtents[i];
    farthest[i] = -nearest[i];
  }
  return f32(dot(normal, nearest) + offset) <= 0 && f32(dot(normal, farthest) + offset) >= 0;
}

// ---------------------------------------------------------------- moving-track-event.ts

void TrackEvents::attach(const Scene& s) {
  scene = &s;
  states.assign(s.events.size(), State());
  for (size_t index = 0; index < states.size(); index++) {
    states[index].triangles.resize(s.events[index].triangles.size());
    states[index].effectTimesMs.reserve(4);
  }
  pending.reserve(8);
  active.reserve(8);
  reset();
  hits = effects = 0;
  last = lastEffect = -1;
  effectAtMs = 0;
}

void TrackEvents::reset() {
  for (size_t index = 0; index < states.size(); index++) {
    State& state = states[index];
    state.armed = true;
    state.anchor = scene->events[index].rearmAnchorInitial;
    state.residue = -1;
    state.lastUpdateMs = 0;
    state.radius = 0;
    state.center = vec(0, 0, 0);
    state.placed = false;
    state.hasKart = false;
    state.effectTimesMs.clear();
  }
  pending.clear();
  active.clear();
}

bool TrackEvents::throttled(const State& state, double now) const {
  if (!state.hasKart || js::toUint32(now - state.lastUpdateMs) >= 333) return false;
  return squaredDistance(state.center, state.kartPosition) > radiusThreshold(state.radius, 10);
}

/** update(), without the normals and motions of the triangles, which nothing reads. */
void TrackEvents::place(State& state, const EventModel& model, const double* matrices) {
  const size_t count = model.triangles.size();
  const double third = f32(0.3333300054);
  Vec3 total;
  for (size_t index = 0; index < count; index++) {
    const EventTriangleModel& source = model.triangles[index];
    const double* matrix = matrices + static_cast<size_t>(source.node) * 16;
    Triangle& triangle = state.triangles[index];
    const Vec3 a = triangle.a = transformObstaclePoint(source.local[0], matrix);
    const Vec3 b = triangle.b = transformObstaclePoint(source.local[1], matrix);
    const Vec3 c = triangle.c = transformObstaclePoint(source.local[2], matrix);
    total.x = f32(total.x + f32(f32(f32(a.x + b.x) + c.x) * third));
    total.y = f32(total.y + f32(f32(f32(a.y + b.y) + c.y) * third));
    total.z = f32(total.z + f32(f32(f32(a.z + b.z) + c.z) * third));
  }
  const double number = f32(static_cast<double>(count));
  state.center = count == 0 ? vec(0, 0, 0) : vec(f32(total.x / number), f32(total.y / number), f32(total.z / number));
  state.placed = true;
  // modelBoundingRadius: half the diagonal of the box around every vertex.
  if (model.points.empty()) { state.radius = 0; return; }
  Vec3 low, high;
  bool first = true;
  for (const EventPointModel& source : model.points) {
    const Vec3 point = transformObstaclePoint(source.local, matrices + static_cast<size_t>(source.node) * 16);
    if (first) { low = high = point; first = false; continue; }
    low = vec(js::min(low.x, point.x), js::min(low.y, point.y), js::min(low.z, point.z));
    high = vec(js::max(high.x, point.x), js::max(high.y, point.y), js::max(high.z, point.z));
  }
  const double width = f32(high.x - low.x), height = f32(high.y - low.y), depth = f32(high.z - low.z);
  const double squared = f32(f32(width * width) + f32(f32(height * height) + f32(depth * depth)));
  state.radius = f32(f32(js::sqrt(squared)) * f32(0.5));
}

// ---------------------------------------------------------------- event-collision-latch.ts

/** slot21 of an event that is not throttled. */
void TrackEvents::stepLatch(State& state, double now) {
  if (state.anchor == -1) {
    if (state.residue == -1) { state.residue = now; return; }
    if (js::toUint32(now - state.residue) <= 3000) return;
    state.anchor = 0;
    state.residue = -1;
    return;
  }
  if (state.anchor == 0) {
    if (!state.armed) state.anchor = now;
    return;
  }
  if (js::toUint32(now - state.anchor) <= 3000) return;
  state.armed = true;
  state.anchor = 0;
}

// ---------------------------------------------------------------- track-event-owner.ts, event-queue.ts

void TrackEvents::update(double timeMs, const double* matrices) {
  const double now = js::toUint32(js::trunc(timeMs));
  for (size_t index = 0; index < states.size(); index++) {
    State& state = states[index];
    // Far from the kart nothing at all happens for up to a third of a second, the latch's clock included.
    if (throttled(state, now)) continue;
    stepLatch(state, now);
    place(state, scene->events[index], matrices);
    state.lastUpdateMs = now;
  }
}

/** At most eight events answer in the next tick; all of them learn where the kart is. */
void TrackEvents::registerPairs(const Vec3& position, double timeMs) {
  pending.clear();
  for (size_t index = 0; index < states.size(); index++) {
    State& state = states[index];
    state.kartPosition = position;
    state.hasKart = true;
    if (squaredDistance(state.center, position) < radiusThreshold(state.radius, 0) && pending.size() < 8)
      pending.push_back(static_cast<int>(index));
  }
  expireEffects(timeMs);
}

void TrackEvents::expireEffects(double timeMs) {
  const double now = js::toUint32(js::trunc(timeMs));
  for (size_t index = 0; index < states.size(); index++) {
    const double tickMs = scene->events[index].effectTickMs;
    std::vector<double>& times = states[index].effectTimesMs;
    size_t kept = 0;
    for (double start : times) if (now <= js::toUint32(start + tickMs)) times[kept++] = start;
    times.resize(kept);
  }
}

void TrackEvents::commit() {
  active.swap(pending);
  pending.clear();
}

void TrackEvents::queryObb(const ObbBox& box, double nowMs, std::vector<TrackEvent>& fired) {
  for (int index : active) {
    State& state = states[static_cast<size_t>(index)];
    const EventModel& model = scene->events[static_cast<size_t>(index)];
    if (state.anchor == -1 || !state.armed || !state.placed) continue;
    bool overlaps = false;
    for (const Triangle& triangle : state.triangles) if (eventTriangleOverlapsBox(triangle, box)) { overlaps = true; break; }
    if (!overlaps) continue;
    state.armed = false;
    hits++;
    last = index;
    TrackEvent event;
    event.hasScalePercent = model.hasScalePercent; event.scalePercent = model.scalePercent;
    event.hasGravity = model.hasGravity; event.gravity = model.gravity;
    if (model.hasEffect && startEffect(state, model, nowMs)) {
      event.effect = true;
      effects++;
      lastEffect = index;
      effectAtMs = state.effectTimesMs.back();
    }
    fired.push_back(event);
  }
}

/** consumeEffect: an effect that still runs is not started again. */
bool TrackEvents::startEffect(State& state, const EventModel& model, double nowMs) {
  const double now = js::toUint32(js::trunc(nowMs)), duration = js::toUint32(js::trunc(model.effectTickMs));
  for (double start : state.effectTimesMs) if (js::toUint32(now - start) < duration) return false;
  state.effectTimesMs.push_back(now);
  return true;
}

}  // namespace kart
