// A port of client/src/world/moving-track-surface.ts.
#include "moving.h"
#include "track.h"

#include <limits>

namespace kart {

static Vec3 centroid(const Vec3& a, const Vec3& b, const Vec3& c) {
  const double third = f32(0.3333300054);
  return vec(
    f32(f32(f32(a.x + b.x) + c.x) * third),
    f32(f32(f32(a.y + b.y) + c.y) * third),
    f32(f32(f32(a.z + b.z) + c.z) * third));
}

static inline Vec3 between(const Vec3& a, const Vec3& b) { return vec(f32(b.x - a.x), f32(b.y - a.y), f32(b.z - a.z)); }

void MovingTrackSurface::attach(const Scene& s, const std::vector<char>& moves) {
  scene = &s;
  lastUpdateMs = 0;
  placed = false;
  moving.clear();
  triangles.assign(s.movingRoads.size(), Triangle());
  for (size_t index = 0; index < triangles.size(); index++) {
    const MovingRoadTriangle& source = s.movingRoads[index];
    Triangle& triangle = triangles[index];
    triangle.a = source.a; triangle.b = source.b; triangle.c = source.c;
    triangle.normal = source.normal;
    triangle.ab = between(source.a, source.b); triangle.ac = between(source.a, source.c);
    triangle.previousCenter = centroid(source.a, source.b, source.c);
    if (moves[static_cast<size_t>(source.node)]) moving.push_back(static_cast<int>(index));
  }
}

/** currentVertices and publishVertices; nothing reads the surface between the two. */
void MovingTrackSurface::place(Triangle& triangle, const MovingRoadTriangle& source, const double* matrices) {
  const double* matrix = matrices + static_cast<size_t>(source.node) * 16;
  triangle.a = transformObstaclePoint(source.local[0], matrix);
  triangle.b = transformObstaclePoint(source.local[1], matrix);
  triangle.c = transformObstaclePoint(source.local[2], matrix);
  const Vec3 ab = triangle.ab = between(triangle.a, triangle.b);
  const Vec3 ac = triangle.ac = between(triangle.a, triangle.c);
  // Crossed in client axes (x, -z, y) and scaled by a rounded 1/length, unlike an obstacle's normal.
  const double ax = ab.x, ay = f32(-ab.z), az = ab.y;
  const double bx = ac.x, by = f32(-ac.z), bz = ac.y;
  const double x = f32(f32(ay * bz) - f32(az * by));
  const double y = f32(f32(az * bx) - f32(ax * bz));
  const double z = f32(f32(ax * by) - f32(ay * bx));
  const Vec3 cross = vec(x, z, f32(-y));
  const double length = f32(js::hypot(cross.x, cross.y, cross.z));
  if (!(length > 0)) return;
  const double inverse = f32(1 / length);
  triangle.normal = vec(f32(cross.x * inverse), f32(cross.y * inverse), f32(cross.z * inverse));
}

template <typename Visit> void MovingTrackSurface::eachToPlace(Visit visit) {
  if (placed) {
    for (int index : moving) visit(triangles[static_cast<size_t>(index)], scene->movingRoads[static_cast<size_t>(index)]);
    return;
  }
  for (size_t index = 0; index < triangles.size(); index++) visit(triangles[index], scene->movingRoads[index]);
  placed = true;
}

void MovingTrackSurface::update(double timeMs, const double* matrices) {
  const double now = js::toUint32(js::trunc(timeMs));
  const double elapsed = js::toUint32(now - (lastUpdateMs == 0 ? now : lastUpdateMs));
  const double span = f32(elapsed), thousand = f32(1000);
  eachToPlace([&](Triangle& triangle, const MovingRoadTriangle& source) {
    place(triangle, source, matrices);
    const Vec3 center = centroid(triangle.a, triangle.b, triangle.c);
    if (elapsed != 0) {
      const Vec3 way = between(triangle.previousCenter, center);
      triangle.surfaceVelocity = vec(
        f32(f32(way.x * thousand) / span), f32(f32(way.y * thousand) / span), f32(f32(way.z * thousand) / span));
    }
    triangle.previousCenter = center;
  });
  lastUpdateMs = now;
}

void MovingTrackSurface::rebase(const double* matrices) {
  lastUpdateMs = 0;
  eachToPlace([&](Triangle& triangle, const MovingRoadTriangle& source) {
    place(triangle, source, matrices);
    triangle.previousCenter = centroid(triangle.a, triangle.b, triangle.c);
    triangle.surfaceVelocity = vec(0, 0, 0);
  });
}

double MovingTrackSurface::queryBest(const Vec3& origin, const Vec3& movement, bool includeWalls, int* best, PhysicsVersion physicsVersion) const {
  *best = -1;
  double bestFraction = std::numeric_limits<double>::infinity();
  const int count = static_cast<int>(triangles.size());
  for (int index = 0; index < count; index++) {
    const Triangle& triangle = triangles[static_cast<size_t>(index)];
    if (!includeWalls && js::abs(triangle.normal.y) < 0.6499999761581421) continue;
    double fraction;
    if (!rayTriangleFraction(triangle.a, triangle.ab, triangle.ac, origin, movement, &fraction, physicsVersion) || fraction > bestFraction) continue;
    *best = index;
    bestFraction = fraction;
  }
  return bestFraction;
}

void MovingTrackSurface::buildHit(RayHit& hit, int best, const Vec3& origin, const Vec3& movement, double fraction) const {
  if (best < 0) fail("MovingTrackSurface.buildHit has no best triangle");
  const Triangle& triangle = triangles[static_cast<size_t>(best)];
  const MovingRoadTriangle& source = scene->movingRoads[static_cast<size_t>(best)];
  hit.point.x = f32(origin.x + f32(movement.x * fraction));
  hit.point.y = f32(origin.y + f32(movement.y * fraction));
  hit.point.z = f32(origin.z + f32(movement.z * fraction));
  hit.normal = triangle.normal;
  hit.fraction = fraction;
  hit.roadDescriptor = source.roadDescriptor;
  // Of the stored pose: a plate that turns still pushes the way it was built.
  hit.auxiliaryDirection = source.auxiliaryDirection;
  hit.surfaceVelocity = triangle.surfaceVelocity;
  hit.obstacleSource = false;
}

}  // namespace kart
