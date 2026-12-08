// The loaded track (Scene, shared by every race in the process) and one race's view of it (Track).
// Ports of client/src/world/{static-track-surface,obstacle-surface,collision-routing,route,gates,route-state}.ts.
// Everything a track needs that is not computed per tick comes from the scene file written by
// tools/dump-scene.ts, which runs the JS engine's own loaders.
#pragma once

#include "obstacles.h"
#include "vehicle.h"

#include <cstdint>
#include <string>
#include <vector>

namespace kart {

struct Triangle {
  Vec3 a, b, c, normal, auxiliaryDirection;
  const RoadDesc* roadDescriptor = nullptr;
  double minX = 0, maxX = 0, minZ = 0, maxZ = 0, minY = 0, maxY = 0;
  /** f32(b - a) and f32(c - a): the first six operations of every ray test, done once when the scene loads. */
  Vec3 ab, ac;
};

struct RouteFrame { Vec3 position, forward, up; };
struct RouteGate { Vec3 triangles[2][3]; Vec3 normal; bool final = false; };
struct RouteEdge { RouteGate gate; int section = 0; };

/** routeSurfaceKind() of a section's label, as far as the kart reacts to it. */
enum class SurfaceKind { Other, Rail, RailRain, Unclosed };

struct RouteSection {
  std::vector<RouteFrame> frames;
  double length = 0;
  std::u16string surface;
  SurfaceKind kind = SurfaceKind::Other;
  bool surfaceIncludesRail = false;
  std::vector<RouteEdge> outgoing, incoming;
};

struct RouteState {
  int section = 0;
  double lap = 0, localDistance = 0, completedDistance = 0, distance = 0;
  double resetAux68 = 0, resetAux74 = 0, resetAux80 = 0, resetAux8C = 0;
};

struct RailRecord { bool hasId = false; std::u16string id; RailConfig config; };

struct TrackEvent { bool hasScalePercent = false; double scalePercent = 0; bool hasGravity = false; double gravity = 0; };

struct Gate { Vec3 c, n; };
struct StartPoint { int section = 0; Vec3 position, forward; };
struct BranchFork { int section = 0, preferred = 0; };

/** bench/kartrl.ts TrackInfo, computed by the JS engine. */
struct TrackInfo {
  std::vector<Gate> gateIn, gateOut;
  std::vector<int> next;
  std::vector<double> chord;
  double lapLength = 0;
  bool hasSectionDistance = false;
  std::vector<double> sectionDistance;
  bool hasLapDistance = false;
  double lapDistance = 0;
  std::vector<StartPoint> starts;
  std::vector<double> finishRegular, finishFinal;
  int finishFirst = 0;
  std::vector<BranchFork> shortcutForks;
  std::vector<StartPoint> shortcutStarts;
  bool hasJumpHint = false;
  std::vector<double> jumpHint;
  bool hasBranchProgress = false;
  std::vector<double> branchMetres;
  std::vector<std::vector<int>> branchExits;
};

struct KsvStart { double progress = 0, x = 0, y = 0, z = 0, fx = 0, fz = 0, speed = 0; int section = 0; double lap = 0; };

/** bench/ksv-reference.ts KsvReference after its constructor ran in the JS engine. */
struct KsvReference {
  bool present = false;
  std::u16string track;
  double timeMs = 0, finishProgress = 0, finishSpeed = 0;
  std::vector<double> times, progress, lineProgress, lineX, lineZ;
  std::vector<KsvStart> starts;
  std::vector<double> gapLo, gapHi;

  double progressAt(double ms) const;
  /** false for `null`. */
  bool pointAt(double progress, double* x, double* z) const;
  bool firstTimeAt(double progress, double* time) const;
  double distanceAt(double progress, double x, double z) const;
  double distanceNear(double progress, double x, double z, double window) const;
};

struct Scene {
  // ---- race the scene was dumped for
  std::u16string trackId;
  double laps = 0, tickMs = 16;
  bool booster = false;
  double speedGrade = 7;
  double kartItemId = 0;
  /** timeattack/lifecycle.ts START_OBSTACLE_PHASE_MS */
  double startObstaclePhaseMs = 464;
  bool supported = true;
  std::string unsupportedReason;

  // ---- kart
  Tuning tuning;
  double rawHalfWidth = 0, rawHalfLength = 0, scaleX = 1, scaleY = 1, rawHeight = 1;
  bool teamBooster = false, teamBoosterDirect = false;
  double autoChargeLowSpeed = 0, transformTime = 0;
  bool isTransformAutoCharge = false;
  /** Length of each kart animation clip in ms; NaN for a clip the model does not have. */
  double clipMs[8];

  // ---- collision surface
  std::vector<RoadDesc> descriptors;
  std::vector<Triangle> triangles;
  int gridX0 = 0, gridY0 = 0, gridWidth = 0, gridHeight = 0;
  std::vector<int> cellStart, cellItems, floorStart, floorItems;
  std::vector<double> cellMinY, cellMaxY;
  mutable std::vector<uint32_t> rayStamp, obbStamp;
  mutable uint32_t rayMark = 0, obbMark = 0;

  // ---- route
  std::vector<RouteSection> sections;
  int firstSection = 0, lastSection = 0;
  bool hasLapTarget = false;
  double lapTarget = 0;
  RouteFrame start;
  bool hasRailCaptureDistance = false;
  double railCaptureDistanceValue = 0;
  bool hasRailConfig = false;
  std::vector<RailRecord> railRecords;
  RailConfig railDefault;

  // ---- moving obstacles
  std::vector<ObstacleModel> obstacles;
  /**
   * world.obstacleSurface. Every race of the process drives on the one loaded world, so this is the surface of
   * whichever race ran last; a race installs its own before each tick. Only a start placement reads it in between.
   */
  mutable std::shared_ptr<ObstacleSurface> obstacleSurface;

  // ---- trainer view
  TrackInfo info;
  KsvReference ksv;

  /** StaticTrackSurface.queryBest: the smallest hit fraction, +Infinity for none; `best` gets the triangle. */
  double queryBest(const Vec3& origin, const Vec3& movement, bool includeWalls, int* best) const;
};

/** Reads a scene file; stops the process with a message when the file is not one. */
void loadScene(const char* path, Scene& scene);

/** One race on a scene: the kart's route state and the scratch space of its queries. */
struct Track {
  const Scene* scene = nullptr;
  bool hasRouteState = false;
  RouteState route;

  RayHit hit, obstacleRayHit;
  std::vector<Vec3> obbNormals;
  std::vector<int> obbCandidates;
  std::vector<ObstacleHit> obstacleHits;
  std::vector<TrackEvent> eventHits;
  double obbClientBounds[6] = { 0, 0, 0, 0, 0, 0 };

  // ---- world/collision-routing.ts
  const RayHit* rayQuery(const Vec3& origin, const Vec3& movement, bool includeWalls);
  const std::vector<Vec3>& queryObb(const ObbBox& box);
  const std::vector<ObstacleHit>& queryObstacleObb(const ObbBox& box);
  const std::vector<TrackEvent>& queryEventObb(const ObbBox& box, double nowMs);

  // ---- world/route-state.ts, route.ts
  RouteState& requireRouteState();
  void resetRouteState(const Vec3& position);
  void refreshRouteProjection(Vehicle& vehicle, const Vec3& position);
  void warpRouteToSection(int sectionIndex);
  void updateRoute(Vehicle& vehicle, const Vec3& previousPosition, const Vec3& currentPosition);
  bool associateRoute(Vehicle& vehicle, const Vec3& position);
  bool completeRailContactLanding(Vehicle& vehicle, const Vec3& position);
  RouteSample sampleRoute(Vehicle& vehicle, double lookahead, double outgoingChoice);
  bool railCaptureDistance(double* out) const;
  RailConfig lookupRailConfig(const std::u16string& id) const;
};

RouteSample sampleRouteOf(const std::vector<RouteSection>& sections, int section, double localDistance,
  double lookahead, double outgoingChoice);
double projectSectionDistance(const Vec3& position, const RouteSection& section);

}  // namespace kart
