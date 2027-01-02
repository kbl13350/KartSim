// The roads of a track that follow a node of its scene: a port of client/src/world/moving-track-surface.ts. What moves
// is described by the block TREE of the scene file and shared with the events and the traps; motion.h owns the matrices.
#pragma once

#include "obstacles.h"
#include "vehicle.h"

#include <vector>

namespace kart {

struct Scene;

// ---------------------------------------------------------------- scene data (read-only, shared by every race)

/** One forest for moving roads, events and traps; parents come before their children. */
struct MotionTree {
  std::vector<PrsTrack> tracks;
  std::vector<ObstacleNode> nodes;
  /** Nodes that turn to the camera with collision below them (block FACE). */
  std::vector<int> facing;
};

/** A road triangle with `movable=true`, whether its node moves or stands still. */
struct MovingRoadTriangle {
  int node = 0;
  /** In the space of the node, in the order the extraction turned them to. */
  double local[3][3] = { { 0, 0, 0 }, { 0, 0, 0 }, { 0, 0, 0 } };
  /** As extracted, in the pose the track is stored in. */
  Vec3 a, b, c, normal, auxiliaryDirection;
  const RoadDesc* roadDescriptor = nullptr;
};

// ---------------------------------------------------------------- per-race state

/** world/moving-track-surface.ts MovingTrackSurface; the triangles are those of Scene::movingRoads, in their order. */
struct MovingTrackSurface {
  struct Triangle {
    Vec3 a, b, c, normal, surfaceVelocity;
    /** f32(b - a) and f32(c - a), the first operations of the ray test. */
    Vec3 ab, ac;
    Vec3 previousCenter;
  };

  const Scene* scene = nullptr;
  std::vector<Triangle> triangles;
  double lastUpdateMs = 0;

  /** The roads as extracted, before any update; `moves`: per node, whether it or a node above it is animated. */
  void attach(const Scene& scene, const std::vector<char>& moves);
  bool empty() const { return triangles.empty(); }
  /** `matrices`: 16 numbers per node, column-major, as the last frame left them. */
  void update(double timeMs, const double* matrices);
  void rebase(const double* matrices);

  /** The smallest hit fraction, +Infinity for none; `best` gets the triangle. A tie goes to the last triangle. */
  double queryBest(const Vec3& origin, const Vec3& movement, bool includeWalls, int* best, PhysicsVersion physicsVersion) const;
  void buildHit(RayHit& hit, int best, const Vec3& origin, const Vec3& movement, double fraction) const;

 private:
  /** The triangles on moving nodes; the others stay as their first placing left them. */
  std::vector<int> moving;
  bool placed = false;

  void place(Triangle& triangle, const MovingRoadTriangle& source, const double* matrices);
  template <typename Visit> void eachToPlace(Visit visit);
};

}  // namespace kart
