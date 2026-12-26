// Everything on a track that moves by the scene's clock, for one race: the moving roads, the obstacles and the events
// behind the calls that the web's frame makes (vehicle/normal-race-coordinator.ts, multiplayer/local-race-runtime.ts,
// world/{moving-track-surface,render-lifecycle,obstacle-lifecycle,event-queue}.ts). It needs no vehicle.
//
// A frame: beginTick, which poses the roads as the LAST frame drew them; the kart; afterKart; the other karts;
// pairWithKart; commit; and renderTo, which draws this frame, that is computes the matrices the next one starts from.
// The coordinator's part between beginTick and renderTo runs only while there is a race.
#pragma once

#include "events.h"
#include "moving.h"
#include "obstacles.h"

#include <vector>

namespace kart {

struct Scene;
struct Track;

struct WorldMotion {
  MovingTrackSurface roads;
  ObstacleManager obstacles;
  TrackEvents events;

  /** A freshly loaded track; from then on the track's queries know the roads and the events. */
  void attach(const Scene& scene, Track& track);
  /** resetTrackRender. The obstacles' clocks begin anew but they keep their triangles, as in the web. */
  void reset(double nowMs);

  /** updateMovingRoads; it also installs this race's obstacle surface in the shared scene. */
  void beginTick(double nowMs);
  // ---- the coordinator, at the kart's position after its step
  void afterKart(double nowMs, const Vec3& position);
  void pairWithKart(double nowMs, const Vec3& position);
  void commit();
  /** updateRender */
  void renderTo(double nowMs);
  /** The camera of the frame that renderTo drew, before the next beginTick. Without one a node keeps its pose of the model. */
  void setCamera(const CameraAxes& axes);

  /** The 16 numbers of a node of Scene::motion as last drawn, column-major. */
  const double* nodeMatrix(int node) const { return &matrices[static_cast<size_t>(node) * 16]; }

 private:
  const Scene* scene = nullptr;
  std::vector<PrsRuntime> runtimes;
  std::vector<double> matrices;
  /** The nodes that move or lie below one that does; the others are computed once. */
  std::vector<int> animated;
  /** Those that turn to the camera and those below them. */
  std::vector<int> turning;
  std::vector<char> faces;
  CameraAxes camera;
  bool hasCamera = false, drawn = false;
  double drawnAt = 0;

  void draw(double nowMs);
  void place(int node, double nowMs);
};

}  // namespace kart
