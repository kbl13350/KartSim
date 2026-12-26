// The event objects of a track (a change of the kart's scale or gravity, an effect): ports of client/src/vehicle/
// {moving-track-event,event-geometry,event-collision-latch,track-event-owner}.ts and world/event-queue.ts.
// An event is noticed in one tick and answers the kart's body from the next one on (pending, then active).
#pragma once

#include "moving.h"

#include <string>
#include <vector>

namespace kart {

struct TrackEvent;

// ---------------------------------------------------------------- scene data (read-only, shared by every race)

struct EventTriangleModel { int node = 0; double local[3][3] = { { 0, 0, 0 }, { 0, 0, 0 }, { 0, 0, 0 } }; };
struct EventPointModel { int node = 0; double local[3] = { 0, 0, 0 }; };

/** One event object; the nodes are those of Scene::motion. */
struct EventModel {
  int root = 0;
  std::vector<EventTriangleModel> triangles;
  /** Every vertex of the model, for its radius. */
  std::vector<EventPointModel> points;
  bool hasScalePercent = false, hasGravity = false, hasEffect = false;
  double scalePercent = 0, gravity = 0, effectTickMs = 0;
  /** TrackEventProjection.rearmAnchorInitial; -1: "uninitialized-target-heap". */
  double rearmAnchorInitial = -1;
  std::u16string effectModel, soundName;
  int soundType = -1;
  double soundDistance = -1;
};

// ---------------------------------------------------------------- per-race state

/** The events of one race; `states` are in the order of Scene::events. */
struct TrackEvents {
  struct Triangle { Vec3 a, b, c; };
  struct State {
    // EventCollisionLatch; anchor -1: "uninitialized-target-heap", residue -1: undefined.
    bool armed = true;
    double anchor = -1, residue = -1;
    // MovingTrackEvent: `placed` is false while its list of triangles is still empty.
    double lastUpdateMs = 0, radius = 0;
    Vec3 center;
    bool placed = false;
    std::vector<Triangle> triangles;
    // TrackEventOwner
    bool hasKart = false;
    Vec3 kartPosition;
    std::vector<double> effectTimesMs;
  };

  const Scene* scene = nullptr;
  std::vector<State> states;
  std::vector<int> pending, active;

  /** For the drawing, counted since the race was made: events that fired, and those of them that started their effect. */
  int hits = 0, last = -1, effects = 0, lastEffect = -1;
  double effectAtMs = 0;

  void attach(const Scene& scene);
  bool empty() const { return states.empty(); }
  void reset();
  // ---- world/event-queue.ts
  /** updateWorldEvents: the latch and the pose of every event, from the last frame's matrices. */
  void update(double timeMs, const double* matrices);
  void registerPairs(const Vec3& position, double timeMs);
  void expireEffects(double timeMs);
  void commit();
  /** queryWorldEventObb: the events the box fires; each fires once and stays shut until it is armed again. */
  void queryObb(const ObbBox& box, double nowMs, std::vector<TrackEvent>& fired);

 private:
  bool throttled(const State& state, double now) const;
  static void stepLatch(State& state, double now);
  static bool startEffect(State& state, const EventModel& model, double nowMs);
  void place(State& state, const EventModel& model, const double* matrices);
};

/** event-geometry.ts eventTriangleOverlapsBox: a separating axis test of its own, not the roads'. */
bool eventTriangleOverlapsBox(const TrackEvents::Triangle& triangle, const ObbBox& box);

}  // namespace kart
