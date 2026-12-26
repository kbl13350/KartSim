// Moving obstacles (动态机关): the animated collision meshes of a track.
// Ports of client/src/resources/track-prs-animation.ts (sampling), resources/moving-obstacle.ts
// (MovingObstacleAnimator), world/obstacle-surface.ts, world/obstacle-lifecycle.ts and bench/obstacle-scene.ts.
// Which meshes are obstacles, their node trees and their animation keys come from the scene file: the JS engine's
// own admitMovingObstacle() decides that in tools/dump-scene.ts.
#pragma once

#include "vehicle.h"

#include <memory>
#include <vector>

namespace kart {

struct Scene;

// ---------------------------------------------------------------- scene data (read-only, shared by every race)

/** Vec3 keys (width 3) or quaternion keys (width 4) of one PRS channel, as compileTrack() lays them out. */
struct PrsChannel {
  bool present = false;
  int type = 0, width = 3;
  std::vector<double> times, values;
  double rangeStart = 0, rangeStop = 0;
};

/** One Euler axis of a composite (type 4) rotation. */
struct PrsScalarChannel {
  int type = 0;
  std::vector<double> times, values, incoming, outgoing;
};

/** A node's position/rotation/scale animation. */
struct PrsTrack {
  double phaseWord = 0, frequency = 1, cycleMode = 0;
  PrsChannel position, scale;
  /** 0 none, 2 quaternion keys, 3 three scalar axes. */
  int rotationKind = 0;
  PrsChannel quaternion;
  PrsScalarChannel axes[3];
  double rotationStart = 0, rotationStop = 0;
};

/** A node of an obstacle's model tree; parents come before their children. */
struct ObstacleNode {
  int parent = -1;
  /** Index into ObstacleModel::tracks, -1 for a node that does not move by itself. */
  int prs = -1;
  double position[3] = { 0, 0, 0 }, scale[3] = { 1, 1, 1 };
  double basis[3][3] = { { 1, 0, 0 }, { 0, 1, 0 }, { 0, 0, 1 } };
};

/** A collision triangle in the space of one node. `state`/`node` name the node whose matrix moves it. */
struct ObstacleBinding {
  int state = 0, node = 0;
  double a[3] = { 0, 0, 0 }, b[3] = { 0, 0, 0 }, c[3] = { 0, 0, 0 };
};

/** What the web scene's culling knows of a node: the box of its root is the obstacle's radius there. */
struct ObstacleNodeBounds {
  int traversal = 0;
  bool enabled = true;
  double low[3] = { 0, 0, 0 }, high[3] = { 0, 0, 0 };
  /** The node's children in order, from the parents of the nodes; -1 ends them. */
  int firstChild = -1, nextSibling = -1;
};

/** The axes of the camera's pose, unit vectors in the space of the track's model: game (x, y, z) is model (x, -z, y). */
struct CameraAxes { Vec3 right, up, back; };

/** resources/billboard-orientation.ts orientTrackBillboard with mode 4: the parent's axes and scales, turned to the camera. */
void faceCamera(double* matrix, const CameraAxes& camera);

/** One admitted obstacle object. */
struct ObstacleModel {
  double velFactor = 1;
  /** 0 none, 1 hard-stop (press100), 2 directional (press). */
  int pressMode = 0;
  std::vector<ObstacleNode> nodes;
  std::vector<PrsTrack> tracks;
  std::vector<ObstacleBinding> bindings;
  /** One per node, or empty: the file has no such block and the radius comes from the triangles. */
  std::vector<ObstacleNodeBounds> bounds;
  /** Per node, whether it turns to the camera (block FACO); empty if none does. Only the radius hangs on them. */
  std::vector<char> faces;
};

/**
 * world/obstacle-surface.ts rayTriangleFraction, the released triangle ray test with its float32 rounding at each
 * stage. `ab` and `ac` are f32(b - a) and f32(c - a), which the callers keep per triangle. false for `undefined`.
 */
inline bool rayTriangleFraction(const Vec3& a, const Vec3& ab, const Vec3& ac, const Vec3& origin, const Vec3& movement, double* out) {
  static const double PARALLEL_EPSILON = f32(0.0001);
  const double abx = ab.x, aby = ab.y, abz = ab.z;
  const double acx = ac.x, acy = ac.y, acz = ac.z;
  const double px = f32(f32(movement.y * acz) - f32(movement.z * acy));
  const double py = f32(f32(movement.z * acx) - f32(movement.x * acz));
  const double pz = f32(f32(movement.x * acy) - f32(movement.y * acx));
  const double determinant = f32(f32(f32(abx * px) + f32(aby * py)) + f32(abz * pz));
  if (determinant > -PARALLEL_EPSILON && determinant < PARALLEL_EPSILON) return false;
  const double inverseDeterminant = f32(1 / determinant);
  const double ox = f32(origin.x - a.x);
  const double oy = f32(origin.y - a.y);
  const double oz = f32(origin.z - a.z);
  const double barycentricU = f32(f32(f32(f32(ox * px) + f32(oy * py)) + f32(oz * pz)) * inverseDeterminant);
  if (barycentricU < 0 || barycentricU > 1) return false;
  const double cx = f32(f32(oy * abz) - f32(oz * aby));
  const double cy = f32(f32(oz * abx) - f32(ox * abz));
  const double cz = f32(f32(ox * aby) - f32(oy * abx));
  const double barycentricV = f32(f32(f32(f32(movement.x * cx) + f32(movement.y * cy)) + f32(movement.z * cz)) * inverseDeterminant);
  if (barycentricV < 0 || f32(barycentricU + barycentricV) > 1) return false;
  const double fraction = f32(f32(f32(f32(acx * cx) + f32(acy * cy)) + f32(acz * cz)) * inverseDeterminant);
  if (fraction >= 0 && fraction <= 1) { *out = fraction; return true; }
  return false;
}

/** Two 32-bit hashes over the float64 bits of a list of numbers, for the parity traces (any NaN is one NaN). */
struct Digest {
  uint32_t a = 2166136261u, b = 0x9e3779b9u;
  void mix(double value) {
    const uint64_t bits = value != value ? 0x7ff8000000000000ull : js::bitsOf(value);
    const uint32_t lo = static_cast<uint32_t>(bits), hi = static_cast<uint32_t>(bits >> 32);
    a = (a ^ lo) * 16777619u; a = (a ^ hi) * 16777619u;
    b = (b ^ hi) * 2246822519u; b = (b ^ lo) * 3266489917u;
  }
  void mix(const Vec3& v) { mix(v.x); mix(v.y); mix(v.z); }
};

// ---------------------------------------------------------------- per-race state

struct ObstacleTriangle {
  Vec3 a, b, c, normal, motion;
  /** f32(b - a) and f32(c - a), the first operations of the ray test. */
  Vec3 ab, ac;
  double velFactor = 1;
  int pressMode = 0;
};

/** world/obstacle-surface.ts ObstacleSurface: the triangles of the obstacles near the kart, as of one tick. */
struct ObstacleSurface {
  std::vector<ObstacleTriangle> triangles;

  /** The smallest hit fraction, +Infinity for none; `best` gets the triangle. A tie keeps the first triangle. */
  double queryBest(const Vec3& origin, const Vec3& movement, bool includeWalls, int* best) const;
  void buildHit(RayHit& hit, int best, const Vec3& origin, const Vec3& movement, double fraction) const;
  void queryObb(const ObbBox& box, std::vector<ObstacleHit>& matches) const;
};

struct PrsRuntime { double anchor = 0, previousCycle = 0; bool reverseHalf = false; };

/** The matrices of a node tree at `timeMs`, 16 numbers per node, column-major; `runtimes`: one per track. */
void renderNodes(double* matrices, const std::vector<ObstacleNode>& nodes, const std::vector<PrsTrack>& tracks,
  std::vector<PrsRuntime>& runtimes, double timeMs);
/** The one matrix; `matrices` holds those of its parents. */
void renderNode(double* matrices, size_t index, const std::vector<ObstacleNode>& nodes,
  const std::vector<PrsTrack>& tracks, std::vector<PrsRuntime>& runtimes, double timeMs);

/** moving-obstacle.ts transformObstaclePoint: the model's y-up matrix and point to the game's collision axes. */
inline Vec3 transformObstaclePoint(const double* point, const double* matrix) {
  const double x = f32(f32(f32(f32(matrix[0] * point[0]) + f32(matrix[4] * point[1])) + f32(matrix[8] * point[2])) + matrix[12]);
  const double y = f32(f32(f32(f32(matrix[1] * point[0]) + f32(matrix[5] * point[1])) + f32(matrix[9] * point[2])) + matrix[13]);
  const double z = f32(f32(f32(f32(matrix[2] * point[0]) + f32(matrix[6] * point[1])) + f32(matrix[10] * point[2])) + matrix[14]);
  return vec(x, z, f32(-y));
}

/** bench/obstacle-scene.ts buildObstacleManager for one race. */
struct ObstacleManager {
  struct Binding { Vec3 normal, motion, previousCenter; bool hasPreviousCenter = false; };
  /** One obstacle: its MovingObstacleAnimator and the matrices of its node tree. */
  struct State {
    double lastUpdateMs = 0, radius = 0;
    Vec3 center;
    std::vector<ObstacleTriangle> currentTriangles;
    std::vector<Binding> bindings;
    std::vector<PrsRuntime> runtimes;   // one per PrsTrack
    std::vector<double> matrices;       // 16 per node, column-major
    std::vector<double> drawn;          // the same below the scene's own turn, only with ObstacleModel::bounds
    double boundsRadius = 0;            // of the last render, only with ObstacleModel::bounds
  };

  const Scene* scene = nullptr;
  std::vector<State> states;
  /** The surface this race's last tick committed (the manager's own `surface`). */
  std::shared_ptr<ObstacleSurface> surface;
  /** obstacleKartPairs holds every animator once the kart has been paired with the obstacles. */
  bool paired = false;
  bool hasPending = false;
  std::vector<int> pending;

  void attach(const Scene& scene);
  bool empty() const { return states.empty(); }
  void reset(double timeMs);
  /** The web's restart: only the animations begin anew, the animators keep what they have. */
  void restartClock(double timeMs);
  /** The camera of the frame that was drawn last: the boxes of what turns to it. */
  void setCamera(const CameraAxes& axes);
  /** run(): what it does before and after the coordinator's step. */
  void beforeStep();
  void afterStep(double timeMs);
  // ---- world/obstacle-lifecycle.ts
  void updateWorldObstacles(double timeMs, const Vec3& pairedPosition);
  void registerWorldObstaclePair(const Vec3& position);
  void commitWorldObstacleSnapshot();

  /** For the parity trace: every animator's current triangles, hashed, and how many there are. */
  void digest(double* count, double* hashA, double* hashB) const;

 private:
  CameraAxes camera;
  bool hasCamera = false;
  double renderedAt = 0;

  void render(double timeMs);
  double sceneBoundsRadius(int index, double timeMs);
  void updateAnimator(int index, double timeMs, const Vec3* camera);
  void updateTriangles(int index, double now);
};

}  // namespace kart
