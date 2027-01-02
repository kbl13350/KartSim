// Ports of client/src/world/{static-track-surface,obstacle-surface,collision-routing,route,gates,route-state}.ts
// and bench/ksv-reference.ts (its query methods).
#include "track.h"

#include <limits>

namespace kart {

static const double kInfinity = std::numeric_limits<double>::infinity();

// ---------------------------------------------------------------- static-track-surface.ts, obstacle-surface.ts

static const double HEIGHT_EPSILON = 0.01;

static inline double cellCoordinate(double value) { return js::trunc(f32(value * f32(0.25))); }

/** Clamps a cell range to the grid; false when it misses the grid or is not a number. */
static inline bool clampRange(double low, double high, int origin, int size, int* first, int* last) {
  if (js::isNaN(low) || js::isNaN(high)) return false;
  const double lowest = origin, highest = static_cast<double>(origin) + size - 1;
  if (high < lowest || low > highest) return false;
  if (low < lowest) low = lowest;
  if (high > highest) high = highest;
  *first = static_cast<int>(low) - origin;
  *last = static_cast<int>(high) - origin;
  return *first <= *last;
}

double Scene::queryBest(const Vec3& origin, const Vec3& movement, bool includeWalls, int* best, PhysicsVersion physicsVersion) const {
  *best = -1;
  const double endX = f32(origin.x + movement.x);
  const double endZ = f32(origin.z + movement.z);
  const double endY = f32(origin.y + movement.y);
  const double rayMinY = js::min(origin.y, endY) - HEIGHT_EPSILON;
  const double rayMaxY = js::max(origin.y, endY) + HEIGHT_EPSILON;
  int minX, maxX, minY, maxY;
  if (!clampRange(cellCoordinate(js::min(origin.x, endX)), cellCoordinate(js::max(origin.x, endX)), gridX0, gridWidth, &minX, &maxX) ||
      !clampRange(cellCoordinate(-js::max(origin.z, endZ)), cellCoordinate(-js::min(origin.z, endZ)), gridY0, gridHeight, &minY, &maxY))
    return kInfinity;
  if (++rayMark == 0xffffffffu) {
    std::fill(rayStamp.begin(), rayStamp.end(), 0u);
    rayMark = 1;
  }
  const uint32_t mark = rayMark;
  const std::vector<int>& start = includeWalls ? cellStart : floorStart;
  const std::vector<int>& items = includeWalls ? cellItems : floorItems;
  double bestFraction = kInfinity;
  for (int y = minY; y <= maxY; y += 1) {
    for (int x = minX; x <= maxX; x += 1) {
      const int cell = y * gridWidth + x;
      if (cellMaxY[cell] < rayMinY || rayMaxY < cellMinY[cell]) continue;
      for (int j = start[cell], end = start[cell + 1]; j < end; j++) {
        const int index = items[j];
        if (rayStamp[index] == mark) continue;
        rayStamp[index] = mark;
        const Triangle& triangle = triangles[index];
        if (triangle.maxY < rayMinY || rayMaxY < triangle.minY) continue;
        double fraction;
        if (!rayTriangleFraction(triangle.a, triangle.ab, triangle.ac, origin, movement, &fraction, physicsVersion, true) || fraction > bestFraction) continue;
        *best = index;
        bestFraction = fraction;
      }
    }
  }
  return bestFraction;
}

// ---------------------------------------------------------------- collision-routing.ts

/** queryTrackRay: a moving road wins a tie with a static one, an obstacle must be strictly nearer than both. */
const RayHit* Track::rayQuery(const Vec3& origin, const Vec3& movement, bool includeWalls) {
  int movingBest = -1;
  const double movingFraction = movingRoads ? movingRoads->queryBest(origin, movement, includeWalls, &movingBest, physicsVersion) : kInfinity;
  int best = -1;
  const double staticFraction = scene->queryBest(origin, movement, includeWalls, &best, physicsVersion);
  const ObstacleSurface* obstacle = scene->obstacleSurface.get();
  int obstacleBest = -1;
  const double obstacleFraction = obstacle ? obstacle->queryBest(origin, movement, includeWalls, &obstacleBest, physicsVersion) : kInfinity;
  const bool staticWins = !movingRoads || staticFraction < movingFraction;
  const double roadFraction = staticWins ? staticFraction : movingFraction;
  if (roadFraction == kInfinity || obstacleFraction < roadFraction) {
    if (!obstacle || obstacleFraction == kInfinity) return nullptr;
    // The obstacle surface answers with a hit object of its own, not the static surface's.
    obstacle->buildHit(obstacleRayHit, obstacleBest, origin, movement, obstacleFraction);
    return &obstacleRayHit;
  }
  if (!staticWins) {
    movingRoads->buildHit(movingRayHit, movingBest, origin, movement, movingFraction);
    return &movingRayHit;
  }
  const double fraction = staticFraction;
  const Triangle& triangle = scene->triangles[best];
  hit.point.x = f32(origin.x + f32(movement.x * fraction));
  hit.point.y = f32(origin.y + f32(movement.y * fraction));
  hit.point.z = f32(origin.z + f32(movement.z * fraction));
  hit.normal = triangle.normal;
  hit.fraction = fraction;
  hit.roadDescriptor = triangle.roadDescriptor;
  hit.auxiliaryDirection = triangle.auxiliaryDirection;
  hit.surfaceVelocity = vec(0, 0, 0);
  hit.obstacleSource = false;
  return &hit;
}

/** queryTrackObb: the moving roads' triangles come first. */
const std::vector<Vec3>& Track::queryObb(const ObbBox& box) {
  const Scene& s = *scene;
  obbNormals.clear();
  if (movingRoads) {
    for (const MovingTrackSurface::Triangle& triangle : movingRoads->triangles)
      if (triangleIntersectsOrientedBox(triangle.a, triangle.b, triangle.c, box)) obbNormals.push_back(triangle.normal);
  }
  orientedBoxBounds(box, obbClientBounds);
  int minX, maxX, minY, maxY;
  if (!clampRange(cellCoordinate(obbClientBounds[0]), cellCoordinate(obbClientBounds[3]), s.gridX0, s.gridWidth, &minX, &maxX) ||
      !clampRange(cellCoordinate(obbClientBounds[1]), cellCoordinate(obbClientBounds[4]), s.gridY0, s.gridHeight, &minY, &maxY))
    return obbNormals;
  obbCandidates.clear();
  if (++s.obbMark == Scene::NO_BOX) {
    for (uint32_t& stamp : s.obbStamp) if (stamp != Scene::NO_BOX) stamp = 0;
    s.obbMark = 1;
  }
  const uint32_t mark = s.obbMark;
  for (int y = minY; y <= maxY; y += 1) {
    for (int x = minX; x <= maxX; x += 1) {
      const int cell = y * s.gridWidth + x;
      for (int j = s.cellStart[cell], end = s.cellStart[cell + 1]; j < end; j++) {
        const int index = s.cellItems[j];
        if (s.obbStamp[index] >= mark) continue;  // met already, or NO_BOX
        const Triangle& triangle = s.triangles[index];
        if (triangle.maxY < obbClientBounds[2] || obbClientBounds[5] < triangle.minY) continue;
        s.obbStamp[index] = mark;
        obbCandidates.push_back(index);
      }
    }
  }
  for (size_t i = 0; i < obbCandidates.size(); i++) {
    const Triangle& triangle = s.triangles[obbCandidates[i]];
    if (!triangleIntersectsOrientedBox(triangle.a, triangle.b, triangle.c, box)) continue;
    obbNormals.push_back(triangle.normal);
  }
  return obbNormals;
}

/** static-track-surface.ts p3553TriangleCentroid, beside the normal. */
static Track::ObbContact obbContact(const Vec3& a, const Vec3& b, const Vec3& c, const Vec3& normal) {
  const double third = f32(0.3333300054073334);
  Track::ObbContact contact;
  contact.point = vec(
    f32(f32(f32(f32(a.x) + f32(b.x)) + f32(c.x)) * third),
    f32(f32(f32(f32(a.y) + f32(b.y)) + f32(c.y)) * third),
    f32(-f32(f32(f32(f32(-a.z) + f32(-b.z)) + f32(-c.z)) * third)));
  contact.normal = normal;
  return contact;
}

std::vector<Track::ObbContact> Track::queryObbContacts(const ObbBox& box) {
  std::vector<ObbContact> contacts;
  if (movingRoads) {
    for (const MovingTrackSurface::Triangle& triangle : movingRoads->triangles)
      if (triangleIntersectsOrientedBox(triangle.a, triangle.b, triangle.c, box))
        contacts.push_back(obbContact(triangle.a, triangle.b, triangle.c, triangle.normal));
  }
  obbCandidates.clear();
  queryObb(box);
  for (int index : obbCandidates) {
    const Triangle& triangle = scene->triangles[index];
    if (!triangleIntersectsOrientedBox(triangle.a, triangle.b, triangle.c, box)) continue;
    contacts.push_back(obbContact(triangle.a, triangle.b, triangle.c, triangle.normal));
  }
  return contacts;
}

const std::vector<ObstacleHit>& Track::queryObstacleObb(const ObbBox& box) {
  obstacleHits.clear();
  if (scene->obstacleSurface) scene->obstacleSurface->queryObb(box, obstacleHits);
  return obstacleHits;
}

/** Empty in KartEnv's race: the JS harness gives the world no event animators. */
const std::vector<TrackEvent>& Track::queryEventObb(const ObbBox& box, double nowMs) {
  eventHits.clear();
  if (events) events->queryObb(box, nowMs, eventHits);
  return eventHits;
}

// ---------------------------------------------------------------- route.ts

static inline Vec3 routeAdd(const Vec3& a, const Vec3& b) { return vec(f32(a.x + b.x), f32(a.y + b.y), f32(a.z + b.z)); }
static inline Vec3 routeSubtract(const Vec3& a, const Vec3& b) { return vec(f32(a.x - b.x), f32(a.y - b.y), f32(a.z - b.z)); }
static inline Vec3 routeScale(const Vec3& a, double factor) { return vec(f32(a.x * factor), f32(a.y * factor), f32(a.z * factor)); }

/** The release adds x, z, then y after rounding each product to float32. */
static inline double routeDot(const Vec3& a, const Vec3& b) {
  const double x = f32(a.x * b.x);
  const double z = f32(f32(-a.z) * f32(-b.z));
  const double y = f32(a.y * b.y);
  return f32(f32(x + z) + y);
}

static inline double routeLength(const Vec3& vector) {
  const double x2 = f32(vector.x * vector.x);
  const double z2 = f32(vector.z * vector.z);
  const double y2 = f32(vector.y * vector.y);
  return f32(js::sqrt(f32(f32(x2 + z2) + y2)));
}

static inline double frameDistance(const Vec3& a, const Vec3& b) { return routeLength(routeSubtract(b, a)); }

double routeFrameDistance(const Vec3& a, const Vec3& b) { return frameDistance(a, b); }

static Vec3 routeUnit(const Vec3& vector) {
  const double length = routeLength(vector);
  if (length == 0) return vec(1, 1, -1);
  const double negativeZ = f32(-vector.z);
  return vec(f32(vector.x / length), f32(vector.y / length), f32(-f32(negativeZ / length)));
}

static inline Vec3 interpolate(const Vec3& a, const Vec3& b, double fraction) {
  return routeAdd(a, routeScale(routeSubtract(b, a), fraction));
}

double projectSectionDistance(const Vec3& position, const RouteSection& section) {
  const std::vector<RouteFrame>& frames = section.frames;
  const size_t count = frames.size();
  if (count == 0) return 0;
  size_t after = 0;
  while (after < count && !(routeDot(routeSubtract(position, frames[after].position), frames[after].forward) < 0)) after += 1;
  if (after == 0) return 0;
  double distance = 0;
  size_t before = 0;
  while (before + 1 < after) {
    distance = f32(distance + f32(frameDistance(frames[before].position, frames[before + 1].position)));
    before += 1;
  }
  double local;
  if (after == count) {
    local = routeDot(routeSubtract(position, frames[before].position), frames[before].forward);
  } else {
    const Vec3 segment = routeSubtract(frames[after].position, frames[before].position);
    if (routeLength(segment) > f32(0.10000000149011612)) {
      local = routeDot(routeSubtract(position, frames[before].position), routeUnit(segment));
      if (local < 0) local = 0;
    } else {
      local = routeDot(routeSubtract(position, frames[before].position), frames[before].forward);
    }
  }
  distance = f32(distance + f32(local));
  return distance > section.length ? section.length : distance;
}

RouteSample sampleRouteOf(const std::vector<RouteSection>& sections, int startSection, double startLocalDistance,
  double lookahead, double outgoingChoice, bool* deadEnd) {
  int sectionIndex = startSection;
  double localDistance = startLocalDistance;
  double remaining = f32(js::max(0, lookahead));
  std::vector<int> zeroProgressVisited;
  while (remaining > 0) {
    const RouteSection& section = sections[sectionIndex];
    if (f32(localDistance + remaining) <= section.length) break;
    const double sectionRemainder = f32(section.length - localDistance);
    const double nextRemaining = f32(remaining - sectionRemainder);
    if (nextRemaining < remaining) zeroProgressVisited.clear();
    else {
      for (int visited : zeroProgressVisited)
        if (visited == sectionIndex) {
          if (deadEnd) { *deadEnd = true; return RouteSample(); }
          fail("rail route lookahead 遇到无距离进展的循环。");
        }
      zeroProgressVisited.push_back(sectionIndex);
    }
    remaining = nextRemaining;
    if (section.outgoing.empty()) {
      if (deadEnd) { *deadEnd = true; return RouteSample(); }
      fail("rail route lookahead 缺少 outgoing edge。");
    }
    sectionIndex = section.outgoing[js::toUint32(outgoingChoice) % section.outgoing.size()].section;
    localDistance = 0;
  }
  localDistance = f32(localDistance + remaining);
  const RouteSection& section = sections[sectionIndex];
  RouteSample sample;
  sample.surface = &section.surface;
  double precedingDistance = 0;
  for (size_t i = 0; i + 1 < section.frames.size(); i += 1) {
    const RouteFrame& current = section.frames[i];
    const RouteFrame& next = section.frames[i + 1];
    const double segmentLength = frameDistance(current.position, next.position);
    const double endDistance = f32(precedingDistance + segmentLength);
    if (localDistance >= precedingDistance && localDistance <= endDistance) {
      const double fraction = f32(f32(localDistance - precedingDistance) / segmentLength);
      sample.sampled = true;
      sample.point = interpolate(current.position, next.position, fraction);
      sample.direction = interpolate(current.forward, next.forward, fraction);
      sample.up = interpolate(current.up, next.up, fraction);
      return sample;
    }
    precedingDistance = endDistance;
  }
  sample.sampled = false;
  return sample;
}

// ---------------------------------------------------------------- gates.ts

static const double lowerParallelLimit = f32(0.0001);
static const double upperParallelLimit = 0.0001;

/** Cross product in the client coordinate convention (negative stored z). */
static Vec3 clientCross(const Vec3& a, const Vec3& b) {
  const double ax = a.x;
  const double az = f32(-a.z);
  const double ay = a.y;
  const double bx = b.x;
  const double bz = f32(-b.z);
  const double by = b.y;
  const double x = f32(f32(az * by) - f32(ay * bz));
  const double encodedZ = f32(f32(ay * bx) - f32(ax * by));
  const double y = f32(f32(ax * bz) - f32(az * bx));
  return vec(x, y, f32(-encodedZ));
}

static bool crossesTriangle(const Vec3* triangle, const Vec3& start, const Vec3& motion) {
  const Vec3& first = triangle[0];
  const Vec3 edgeA = routeSubtract(triangle[1], first);
  const Vec3 edgeB = routeSubtract(triangle[2], first);
  const Vec3 perpendicular = clientCross(motion, edgeB);
  const double divisor = routeDot(edgeA, perpendicular);
  if (divisor > -lowerParallelLimit && divisor < upperParallelLimit) return false;
  const double reciprocal = f32(1 / divisor);
  const Vec3 fromFirst = routeSubtract(start, first);
  const double u = f32(routeDot(fromFirst, perpendicular) * reciprocal);
  if (u < 0 || u > 1) return false;
  const Vec3 cross = clientCross(fromFirst, edgeA);
  const double v = f32(routeDot(motion, cross) * reciprocal);
  if (v < 0 || f32(u + v) > 1) return false;
  const double fraction = f32(routeDot(edgeB, cross) * reciprocal);
  return fraction >= 0 && fraction <= 1;
}

/** 1 = forward, -1 = reverse, 0 = no gate crossing. */
static int routeGateCrossing(const RouteGate& gate, const Vec3& previous, const Vec3& current) {
  const Vec3 motion = routeSubtract(current, previous);
  if (!crossesTriangle(gate.triangles[0], previous, motion) && !crossesTriangle(gate.triangles[1], previous, motion)) return 0;
  return routeDot(motion, gate.normal) >= 0 ? 1 : -1;
}

// ---------------------------------------------------------------- route-state.ts

RouteState& Track::requireRouteState() {
  if (!hasRouteState) fail("the vehicle has no route state yet");
  return route;
}

void Track::resetRouteState(const Vec3& position) {
  const RouteSection& last = scene->sections[scene->lastSection];
  const double localDistance = projectSectionDistance(position, last);
  RouteState state;
  state.section = scene->lastSection;
  state.lap = 0;
  state.localDistance = localDistance;
  state.completedDistance = -last.length;
  state.distance = f32(-last.length + localDistance);
  route = state;
  hasRouteState = true;
}

void Track::refreshRouteProjection(Vehicle&, const Vec3& position) {
  RouteState& previous = requireRouteState();
  const double localDistance = projectSectionDistance(position, scene->sections[previous.section]);
  previous.localDistance = localDistance;
  previous.distance = f32(previous.completedDistance + localDistance);
}

void Track::warpRouteToSection(int sectionIndex) {
  if (sectionIndex < 0 || sectionIndex >= static_cast<int>(scene->sections.size())) fail("route section does not exist");
  RouteState& state = requireRouteState();
  state.section = sectionIndex;
  state.localDistance = 0;
  state.distance = f32(state.completedDistance);
}

/**
 * vehicle.handleRouteSurfaceTag for a tag `${label}:out:next` (leaving) or `${label}:in:next` (entering), then the
 * race's own listener: rail labels move the kart between motion modes, a warp begins.
 */
void Track::routeSurfaceTag(Vehicle& vehicle, SurfaceKind kind, bool entering) {
  if (entering && listener) listener->enterSurface();
  if (kind == SurfaceKind::WarpNext && entering && listener) listener->enterWarpNext();
  if (kind != SurfaceKind::Rail && kind != SurfaceKind::RailRain) return;
  if (entering) enterVehicleRailMode(vehicle);
  else requestVehicleMotionMode(vehicle, true, 6);
}

void Track::updateRoute(Vehicle& vehicle, const Vec3& previousPosition, const Vec3& currentPosition) {
  const Scene& s = *scene;
  const RouteState initial = requireRouteState();
  int sectionIndex = initial.section;
  double lap = initial.lap;
  double completedDistance = initial.completedDistance;
  bool movedForward = false;
  size_t transitions = 0;
  bool selfLoop = false;

  for (;;) {
    bool crossed = false;
    const RouteSection& section = s.sections[sectionIndex];
    for (const RouteEdge& edge : section.outgoing) {
      bool crossing = routeGateCrossing(edge.gate, previousPosition, currentPosition) > 0;
      if (!crossing) {
        const std::vector<RouteEdge>& following = s.sections[edge.section].outgoing;
        for (size_t i = 0; i < following.size(); i += 1) {
          // On a two-section course the next section's way out leads straight back here through the gate just
          // crossed into this one; counting it again would bounce between the two sections forever.
          if (following[i].section == sectionIndex) continue;
          if (routeGateCrossing(following[i].gate, previousPosition, currentPosition) > 0) {
            crossing = true;
            break;
          }
        }
      }
      if (!crossing) continue;
      completedDistance = f32(completedDistance + section.length);
      const int from = sectionIndex;
      const int to = edge.section;
      const RouteSection& oldSection = s.sections[from];
      const RouteSection& newSection = s.sections[to];
      const bool surfaceChanged = oldSection.surface != newSection.surface;
      if (surfaceChanged && !oldSection.surface.empty()) routeSurfaceTag(vehicle, oldSection.kind, false);
      sectionIndex = to;
      if (to == s.firstSection || (edge.gate.final && s.hasLapTarget && initial.lap == s.lapTarget)) lap += 1;
      route = initial;
      route.section = sectionIndex; route.lap = lap; route.localDistance = 0;
      route.completedDistance = completedDistance; route.distance = completedDistance;
      if (surfaceChanged && !newSection.surface.empty()) routeSurfaceTag(vehicle, newSection.kind, true);
      movedForward = true;
      crossed = true;
      if (from == sectionIndex) selfLoop = true;
      break;
    }
    if (!crossed || selfLoop) break;
    if (transitions++ > s.sections.size() * 2) fail("route forward transition cycle 未收敛。");
  }

  if (!movedForward) {
    for (;;) {
      bool crossed = false;
      const RouteSection& section = s.sections[sectionIndex];
      for (const RouteEdge& edge : section.incoming) {
        if (routeGateCrossing(edge.gate, previousPosition, currentPosition) >= 0) continue;
        const int from = sectionIndex;
        const int to = edge.section;
        // The ":out:prev" and ":in:prev" tags never move the kart between motion modes.
        sectionIndex = to;
        completedDistance = f32(completedDistance - s.sections[to].length);
        if (from == s.firstSection) lap = lap > 0 ? lap - 1 : 0;
        route = initial;
        route.section = sectionIndex; route.lap = lap; route.localDistance = 0;
        route.completedDistance = completedDistance; route.distance = completedDistance;
        crossed = true;
        if (from == sectionIndex) selfLoop = true;
        break;
      }
      if (!crossed || selfLoop) break;
      if (transitions++ > s.sections.size() * 2) fail("route reverse transition cycle 未收敛。");
    }
  }

  const double localDistance = projectSectionDistance(currentPosition, s.sections[sectionIndex]);
  route = initial;
  route.section = sectionIndex; route.lap = lap; route.localDistance = localDistance;
  route.completedDistance = completedDistance;
  route.distance = f32(completedDistance + localDistance);
}

static const double railStep = f32(0.20000000298023224);
static const double routeTolerance = f32(0.10000000149011612);

/** Physics vector product; unlike routeDot, this accumulates x, y, then z. */
static inline double physicsDot(const Vec3& a, const Vec3& b) {
  return f32(f32(f32(a.x * b.x) + f32(a.y * b.y)) + f32(a.z * b.z));
}

bool Track::associateRoute(Vehicle&, const Vec3& position) {
  const Scene& s = *scene;
  const RouteState state = requireRouteState();
  int selected = -1;
  double bestSquared = 999999;
  auto rejectOutsideSegment = [&](double squared, const Vec3& up, const Vec3& delta) {
    if (squared < bestSquared && physicsDot(up, routeAdd(delta, routeScale(up, railStep))) > -routeTolerance) {
      bestSquared = squared;
      selected = -1;
    }
  };
  for (size_t sectionIndex = 0; sectionIndex < s.sections.size(); sectionIndex++) {
    const RouteSection& section = s.sections[sectionIndex];
    for (size_t index = 0; index + 1 < section.frames.size(); index += 1) {
      const RouteFrame& start = section.frames[index];
      const RouteFrame& end = section.frames[index + 1];
      const Vec3 reverseSegment = routeSubtract(start.position, end.position);
      const Vec3 fromEnd = routeSubtract(position, end.position);
      const double alongEnd = physicsDot(reverseSegment, fromEnd);
      if (alongEnd < 0) {
        rejectOutsideSegment(physicsDot(fromEnd, fromEnd), end.up, fromEnd);
        continue;
      }
      const Vec3 fromStart = routeSubtract(position, start.position);
      if (physicsDot(routeScale(reverseSegment, -1), fromStart) < 0) {
        rejectOutsideSegment(physicsDot(fromStart, fromStart), start.up, fromStart);
        continue;
      }
      const double fraction = alongEnd / physicsDot(reverseSegment, reverseSegment);
      const Vec3 foot = routeAdd(end.position, routeScale(reverseSegment, fraction));
      const Vec3 delta = routeSubtract(position, foot);
      const double squared = physicsDot(delta, delta);
      if (squared < bestSquared && physicsDot(end.up, routeAdd(delta, routeScale(end.up, railStep))) > -routeTolerance) {
        bestSquared = squared;
        selected = static_cast<int>(sectionIndex);
      }
    }
  }
  if (selected < 0) return false;
  const double localDistance = projectSectionDistance(position, s.sections[selected]);
  route = state;
  route.section = selected;
  route.localDistance = localDistance;
  route.distance = f32(state.completedDistance + localDistance);
  return true;
}

bool Track::railCaptureDistance(double* out) const {
  if (!scene->hasRailCaptureDistance) return false;
  *out = scene->railCaptureDistanceValue;
  return true;
}

RailConfig Track::lookupRailConfig(const std::u16string& id) const {
  if (!scene->hasRailConfig) fail("a rail descriptor has no rail.bml registry");
  for (const RailRecord& record : scene->railRecords)
    if (record.hasId && record.id == id) return record.config;
  return scene->railDefault;
}

bool Track::completeRailContactLanding(Vehicle& vehicle, const Vec3& position) {
  const Scene& s = *scene;
  const RouteState state = requireRouteState();
  const RouteSection& section = s.sections[state.section];
  if (section.surfaceIncludesRail) return false;
  double capture = 0;
  bool anyRail = false;
  for (const RouteEdge& edge : section.outgoing) if (s.sections[edge.section].surfaceIncludesRail) { anyRail = true; break; }
  if (!anyRail) return false;
  if (!railCaptureDistance(&capture)) fail("rail capture distance is not installed");
  const RouteEdge* selected = nullptr;
  double bestSquared = f32(capture * capture);
  for (const RouteEdge& edge : section.outgoing) {
    if (!s.sections[edge.section].surfaceIncludesRail) continue;
    const std::vector<RouteFrame>& frames = s.sections[edge.section].frames;
    for (size_t index = 0; index + 1 < frames.size(); index += 1) {
      const Vec3& start = frames[index].position;
      const Vec3 segment = routeSubtract(frames[index + 1].position, start);
      const double lengthSquared = physicsDot(segment, segment);
      const double fraction = lengthSquared > 0
        ? js::max(0, js::min(1, physicsDot(routeSubtract(position, start), segment) / lengthSquared)) : 0;
      const Vec3 offset = routeSubtract(position, routeAdd(start, routeScale(segment, fraction)));
      const double distanceSquared = physicsDot(offset, offset);
      if (distanceSquared < bestSquared) {
        bestSquared = distanceSquared;
        selected = &edge;
      }
    }
  }
  if (!selected) return false;
  const RouteSection& rail = s.sections[selected->section];
  if (!section.surface.empty()) routeSurfaceTag(vehicle, section.kind, false);
  const double completedDistance = f32(state.completedDistance + section.length);
  const double localDistance = projectSectionDistance(position, rail);
  const double lap = selected->section == s.firstSection ||
    (selected->gate.final && s.hasLapTarget && state.lap == s.lapTarget) ? state.lap + 1 : state.lap;
  route = state;
  route.section = selected->section; route.lap = lap; route.localDistance = localDistance;
  route.completedDistance = completedDistance;
  route.distance = f32(completedDistance + localDistance);
  routeSurfaceTag(vehicle, rail.kind, true);
  return true;
}

RouteFrame Track::warpNextDestination() {
  const RouteSection& section = scene->sections[requireRouteState().section];
  if (section.kind != SurfaceKind::WarpNext) fail("a warp's destination was asked for on another section");
  if (section.outgoing.empty()) fail("a warp section leads nowhere");
  const RouteSection& next = scene->sections[section.outgoing[0].section];
  if (next.frames.empty()) fail("the section behind a warp has no frame");
  RouteFrame frame = next.frames[0];
  const Vec3 first = frame.position;
  frame.position = routeSubtract(first, routeScale(frame.forward, railStep));
  frame.position.z = f32(-f32(f32(-first.z) - f32(f32(-frame.forward.z) * railStep)));
  return frame;
}

bool Track::completeWarpNextRailLanding(Vehicle& vehicle) {
  const Scene& s = *scene;
  const RouteState state = requireRouteState();
  const RouteSection& section = s.sections[state.section];
  if (section.kind != SurfaceKind::WarpNext) return false;
  if (section.outgoing.empty()) fail("a warp section leads nowhere");
  const RouteEdge& edge = section.outgoing[0];
  const RouteSection& next = s.sections[edge.section];
  if (!next.surfaceIncludesRail) return false;
  routeSurfaceTag(vehicle, section.kind, false);
  const double completedDistance = f32(state.completedDistance + section.length);
  route = state;
  route.section = edge.section;
  route.lap = edge.section == s.firstSection || (edge.gate.final && s.hasLapTarget && state.lap == s.lapTarget)
    ? state.lap + 1 : state.lap;
  route.localDistance = 0;
  route.completedDistance = route.distance = completedDistance;
  routeSurfaceTag(vehicle, next.kind, true);
  return true;
}

RouteSample Track::sampleRoute(Vehicle&, double lookahead, double outgoingChoice) {
  const RouteState& state = requireRouteState();
  return sampleRouteOf(scene->sections, state.section, state.localDistance, lookahead, outgoingChoice);
}

// ---------------------------------------------------------------- bench/ksv-reference.ts

double KsvReference::progressAt(double ms) const {
  if (ms <= 0) return 0;
  if (ms >= timeMs) {
    const double extra = (ms - timeMs) / 1000;
    return finishProgress + finishSpeed * extra;
  }
  int lo = 0, hi = static_cast<int>(times.size()) - 1;
  while (hi - lo > 1) {
    const int mid = (lo + hi) >> 1;
    if (times[mid] <= ms) lo = mid;
    else hi = mid;
  }
  const double t0 = times[lo], t1 = times[hi];
  const double p0 = progress[lo], p1 = progress[hi];
  if (t1 <= t0) return p1;
  return p0 + (p1 - p0) * ((ms - t0) / (t1 - t0));
}

bool KsvReference::pointAt(double at, double* x, double* z) const {
  if (at < 0 || at > finishProgress) return false;
  int lo = 0, hi = static_cast<int>(lineProgress.size()) - 1;
  if (at <= lineProgress[0]) { *x = lineX[0]; *z = lineZ[0]; return true; }
  if (at >= lineProgress[hi]) { *x = lineX[hi]; *z = lineZ[hi]; return true; }
  while (hi - lo > 1) {
    const int mid = (lo + hi) >> 1;
    if (lineProgress[mid] <= at) lo = mid;
    else hi = mid;
  }
  const double p0 = lineProgress[lo], p1 = lineProgress[hi];
  if (p1 <= p0) { *x = lineX[hi]; *z = lineZ[hi]; return true; }
  const double f = (at - p0) / (p1 - p0);
  *x = lineX[lo] + (lineX[hi] - lineX[lo]) * f;
  *z = lineZ[lo] + (lineZ[hi] - lineZ[lo]) * f;
  return true;
}

bool KsvReference::firstTimeAt(double at, double* time) const {
  if (at < 0 || at > finishProgress) return false;
  if (at <= progress[0]) { *time = times[0]; return true; }
  int lo = 0, hi = static_cast<int>(progress.size()) - 1;
  while (hi - lo > 1) {
    const int mid = (lo + hi) >> 1;
    if (progress[mid] < at) lo = mid;
    else hi = mid;
  }
  const double p0 = progress[lo], p1 = progress[hi];
  const double t0 = times[lo], t1 = times[hi];
  if (p1 <= p0) { *time = t1; return true; }
  *time = t0 + (t1 - t0) * ((at - p0) / (p1 - p0));
  return true;
}

double KsvReference::distanceAt(double at, double x, double z) const {
  double px, pz;
  return pointAt(at, &px, &pz) ? js::hypot(x - px, z - pz) : kInfinity;
}

double KsvReference::distanceNear(double at, double x, double z, double window) const {
  for (size_t i = 0; i < gapLo.size(); i++) if (at >= gapLo[i] && at <= gapHi[i]) return kInfinity;
  const double lo = at - window, hi = at + window;
  int low = 0, high = static_cast<int>(lineProgress.size());
  while (low < high) {
    const int mid = (low + high) >> 1;
    if (lineProgress[mid] < lo) low = mid + 1;
    else high = mid;
  }
  double best = kInfinity;
  bool seen = false;
  for (int i = low; i < static_cast<int>(lineProgress.size()) && lineProgress[i] <= hi; i++) {
    seen = true;
    best = js::min(best, js::hypot(x - lineX[i], z - lineZ[i]));
  }
  if (js::isFinite(best)) return best;
  // No point in the window at all: past the ends of the reference line.
  return seen ? kInfinity : distanceAt(at, x, z);
}

}  // namespace kart
