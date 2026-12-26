// See multi.h.
#include "multi.h"

#include <algorithm>
#include <cmath>

namespace kart {

// ---------------------------------------------------------------- the collision of two karts (generated/world.js)

static inline Vec3 plus(const Vec3& a, const Vec3& b) { return vec(f32(a.x + b.x), f32(a.y + b.y), f32(a.z + b.z)); }
static inline Vec3 minus(const Vec3& a, const Vec3& b) { return vec(f32(a.x - b.x), f32(a.y - b.y), f32(a.z - b.z)); }
static inline Vec3 times(const Vec3& a, double factor) { return vec(f32(a.x * factor), f32(a.y * factor), f32(a.z * factor)); }
static inline Vec3 over(const Vec3& a, double divisor) { return vec(f32(a.x / divisor), f32(a.y / divisor), f32(a.z / divisor)); }
/** In the order x, y, z of the wire frame (Dd, ot). */
static inline double wireDot(const Vec3& a, const Vec3& b) {
  return f32(f32(f32(a.x * b.x) + f32(a.y * b.y)) + f32(a.z * b.z));
}
static inline Vec3 wireCross(const Vec3& a, const Vec3& b) {
  return vec(f32(f32(a.y * b.z) - f32(a.z * b.y)), f32(f32(a.z * b.x) - f32(a.x * b.z)), f32(f32(a.x * b.y) - f32(a.y * b.x)));
}
static inline double wireLength(const Vec3& v) { return f32(js::sqrt(wireDot(v, v))); }
static Vec3 wireUnit(const Vec3& v) {
  const double length = wireLength(v);
  return length == 0 ? vec(1, 1, 1) : over(v, length);
}
static inline Mat3 columns(const Mat3& m) {
  Mat3 t;
  t.r[0] = vec(m.r[0].x, m.r[1].x, m.r[2].x);
  t.r[1] = vec(m.r[0].y, m.r[1].y, m.r[2].y);
  t.r[2] = vec(m.r[0].z, m.r[1].z, m.r[2].z);
  return t;
}
static inline Vec3 turned(const Mat3& m, const Vec3& v) { return vec(wireDot(m.r[0], v), wireDot(m.r[1], v), wireDot(m.r[2], v)); }
/** lE as the release has it: rows of the left with the columns of the right one. */
static Mat3 wireProduct(const Mat3& left, const Mat3& right) {
  const Mat3 t = columns(right);
  Mat3 result;
  for (int i = 0; i < 3; i++)
    result.r[i] = vec(wireDot(left.r[i], t.r[0]), wireDot(left.r[i], t.r[1]), wireDot(left.r[i], t.r[2]));
  return result;
}

namespace {
struct PairBox { Vec3 axes[3]; Vec3 position; double half[3]; };
}

static PairBox pairBox(const PairBody& body) {
  const Mat3 axes = columns(body.rotation);
  PairBox box;
  for (int i = 0; i < 3; i++) box.axes[i] = axes.r[i];
  box.position = plus(body.position, axes.r[2]);
  box.half[0] = f32(body.halfWidth * body.scaleX);
  box.half[1] = f32(body.halfLength * body.scaleY);
  box.half[2] = 1;
  return box;
}

static inline double sumOfThree(double a, double b, double c) { return f32(f32(a + b) + c); }

/** Li0: the separating axes of two oriented boxes. */
static bool boxesOverlap(const PairBox& n, const PairBox& e) {
  const Vec3 t = minus(e.position, n.position);
  double i[3][3], r[3][3], s[3];
  for (int a = 0; a < 3; a++) {
    for (int c = 0; c < 3; c++) { i[a][c] = wireDot(n.axes[a], e.axes[c]); r[a][c] = js::abs(i[a][c]); }
    s[a] = wireDot(n.axes[a], t);
  }
  const double parallelAbove = f32(0.99999899);
  bool parallel = false;
  for (int a = 0; a < 3; a++) {
    parallel = parallel || r[a][0] > parallelAbove || r[a][1] > parallelAbove || r[a][2] > parallelAbove;
    const double reach = sumOfThree(f32(e.half[0] * r[a][0]), f32(e.half[1] * r[a][1]), f32(e.half[2] * r[a][2]));
    if (js::abs(s[a]) > f32(n.half[a] + reach)) return false;
  }
  for (int a = 0; a < 3; a++) {
    const double reach = sumOfThree(f32(n.half[0] * r[0][a]), f32(n.half[1] * r[1][a]), f32(n.half[2] * r[2][a]));
    if (js::abs(wireDot(e.axes[a], t)) > f32(reach + e.half[a])) return false;
  }
  if (parallel) return true;
  for (int a = 0; a < 3; a++) {
    for (int c = 0; c < 3; c++) {
      const int l = (a + 1) % 3, u = (a + 2) % 3, h = (c + 1) % 3, d = (c + 2) % 3;
      const double distance = js::abs(f32(f32(s[u] * i[l][c]) - f32(s[l] * i[u][c])));
      const double own = f32(f32(n.half[l] * r[u][c]) + f32(n.half[u] * r[l][c]));
      const double other = f32(f32(e.half[h] * r[a][d]) + f32(e.half[d] * r[a][h]));
      if (distance > f32(own + other)) return false;
    }
  }
  return true;
}

/** uE */
static Mat3 inverseInertia(const PairBody& body) {
  const double e = f32(12 / f32(body.mass));
  Mat3 diagonal;
  diagonal.r[0] = vec(e, 0, 0);
  diagonal.r[1] = vec(0, e, 0);
  diagonal.r[2] = vec(0, 0, e);
  return wireProduct(wireProduct(body.rotation, diagonal), body.rotation);
}

bool kartPairResponse(const PairBody& n, const PairBody& e, double t, double i, double r, PairResponse* out) {
  if (!boxesOverlap(pairBox(n), pairBox(e))) return false;
  auto radius = [](const PairBody& body) {
    return f32(js::sqrt(f32(f32(body.halfWidth * body.halfWidth) + f32(body.halfLength * body.halfLength))));
  };
  const double o = radius(n), a = radius(e);
  const Vec3 c = over(plus(times(e.position, o), times(n.position, a)), f32(o + a));
  const Vec3 l = minus(c, n.position), u = minus(c, e.position);
  const Vec3 h = wireUnit(minus(l, u));
  const Vec3 d = minus(
    plus(n.velocity, wireCross(turned(n.rotation, n.angularVelocity), l)),
    plus(e.velocity, wireCross(turned(e.rotation, e.angularVelocity), u)));
  const double f = wireDot(d, h);
  if (f <= 0) return false;
  const Vec3 p = wireDot(d, d) >= 6.25 ? wireUnit(d) : h;
  const Mat3 v = inverseInertia(n), w = inverseInertia(e);
  const double g = js::abs(f32(
    wireDot(p, wireCross(turned(v, wireCross(l, p)), l)) + wireDot(p, wireCross(turned(w, wireCross(u, p)), u))));
  const double y = f32(f32(1 / f32(n.mass)) + f32(1 / f32(e.mass)));
  const double b = -f32(f32(f * f32(1.4)) / y);
  const double A = -f32(f32(wireDot(d, p) * f32(1.4)) / f32(y + g));
  Vec3 x = times(turned(v, wireCross(l, times(p, A))), f32(0.05));
  const double M = f32(1.570796);
  if (wireLength(x) > M) x = times(wireUnit(x), M);
  out->linear = times(times(times(over(times(h, b), f32(n.mass)), i), f32(t)), r);
  out->angular = times(times(times(x, i), f32(t)), r);
  out->strength = js::abs(f32(b / f32(n.mass)));
  return true;
}

// ---------------------------------------------------------------- the body's rotation on the wire

Mat3 wireRotation(const Vec3& right, const Vec3& forward, const Vec3& up) {
  Mat3 m;
  m.r[0] = vec(right.x, f32(-forward.x), up.x);
  m.r[1] = vec(f32(-right.z), forward.z, f32(-up.z));
  m.r[2] = vec(right.y, f32(-forward.y), up.y);
  return m;
}

Quaternion wireQuaternion(const Body& body) {
  const Mat3 n = wireRotation(body.right, body.forward, body.up);
  const double m[3][3] = {
    { n.r[0].x, n.r[0].y, n.r[0].z }, { n.r[1].x, n.r[1].y, n.r[1].z }, { n.r[2].x, n.r[2].y, n.r[2].z } };
  Quaternion q;
  const double trace = f32(f32(m[0][0] + m[1][1]) + m[2][2]);
  if (trace > 0) {
    const double b = f32(js::sqrt(f32(trace + f32(1))));
    const double a = f32(f32(0.5) / b);
    q.w = f32(b * f32(0.5));
    q.x = f32(f32(m[2][1] - m[1][2]) * a);
    q.y = f32(f32(m[0][2] - m[2][0]) * a);
    q.z = f32(f32(m[1][0] - m[0][1]) * a);
    return q;
  }
  int d = 0;
  if (m[1][1] > m[d][d]) d = 1;
  if (m[2][2] > m[d][d]) d = 2;
  const int f = (d + 1) % 3, p = (f + 1) % 3;
  const double w = f32(js::sqrt(f32(f32(f32(m[d][d] - m[f][f]) - m[p][p]) + f32(1))));
  const double g = f32(f32(0.5) / w);
  double y[3];
  y[d] = f32(w * f32(0.5));
  y[f] = f32(f32(m[f][d] + m[d][f]) * g);
  y[p] = f32(f32(m[p][d] + m[d][p]) * g);
  q.w = f32(f32(m[p][f] - m[f][p]) * g);
  q.x = y[0]; q.y = y[1]; q.z = y[2];
  return q;
}

Mat3 matrixFromQuaternion(const Quaternion& q) {
  const double w = q.w, x = q.x, y = q.y, z = q.z;
  const double xx = f32(x * x), yy = f32(y * y), zz = f32(z * z);
  const double xy = f32(x * y), xz = f32(x * z), yz = f32(y * z);
  const double wx = f32(w * x), wy = f32(w * y), wz = f32(w * z);
  const double two = f32(2);
  Mat3 m;
  m.r[0] = vec(f32(f32(1) - f32(two * f32(yy + zz))), f32(two * f32(xy - wz)), f32(two * f32(xz + wy)));
  m.r[1] = vec(f32(two * f32(xy + wz)), f32(f32(1) - f32(two * f32(xx + zz))), f32(two * f32(yz - wx)));
  m.r[2] = vec(f32(two * f32(xz - wy)), f32(two * f32(yz + wx)), f32(f32(1) - f32(two * f32(xx + yy))));
  return m;
}

// ---------------------------------------------------------------- world/reset-clearance.ts

namespace {

const double kFloor = 0.65, kLookahead = 3, kFacingDepth = 0.05, kSideDepth = 0.25;
const double kObstacleTimes[4] = { 0, 0.5, 1, 1.5 };
const double kAlong[8] = { 0, 2, 4, 6, 9, 12, 16, 20 };
const double kAcross[5] = { 0, 1.5, -1.5, 3, -3 };
const double kGroundProbe = 1.5, kGroundStep = 1, kEndMargin = 1;

struct Spot { double along, across, cost; int index; };

std::vector<Spot> makeCandidates() {
  std::vector<Spot> spots;
  for (double along : kAlong)
    for (double across : kAcross) {
      if (along == 0 && across == 0) continue;
      spots.push_back({ along, across, js::hypot(along, across * 1.5), static_cast<int>(spots.size()) });
    }
  std::sort(spots.begin(), spots.end(), [](const Spot& a, const Spot& b) {
    return a.cost != b.cost ? a.cost < b.cost : a.index < b.index;
  });
  return spots;
}

// Unlike the route's vectors these three are plain float64, as reset-clearance.ts has them.
double dot64(const Vec3& a, const Vec3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
Vec3 cross64(const Vec3& a, const Vec3& b) {
  return vec(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
}
bool unit64(const Vec3& v, Vec3* out) {
  const double length = js::hypot(v.x, v.y, v.z);
  if (!(length > 1e-6)) return false;
  *out = vec(v.x / length, v.y / length, v.z / length);
  return true;
}

struct KartSize { double halfWidth, halfLength, lift, halfHeight; };

bool kartSize(const Vehicle& vehicle, KartSize* size) {
  const double rawHeight = vehicle.rawHeight();
  size->halfWidth = vehicle.rawHalfWidth * vehicle.scaleX();
  size->halfLength = vehicle.rawHalfLength * vehicle.scaleY();
  size->lift = rawHeight > 1 ? 0.4 * rawHeight : rawHeight;
  size->halfHeight = 0.7 * size->lift;
  for (double value : { size->halfWidth, size->halfLength, size->lift, size->halfHeight })
    if (!js::isFinite(value) || !(value > 0)) return false;
  return true;
}

double support(const ObbBox& box, const Vec3& normal) {
  double sum = 0;
  for (int i = 0; i < 3; i++) sum = sum + box.halfExtents[i] * js::abs(dot64(box.axes[i], normal));
  return sum;
}
double boxDepth(const ObbBox& box, const Track::ObbContact& contact) {
  return support(box, contact.normal) - dot64(minus(box.center, contact.point), contact.normal);
}

ObbBox kartBox(const ResetPose& pose, const Vec3& right, const KartSize& size) {
  ObbBox box;
  box.center = plus(plus(pose.position, times(pose.up, size.lift)), times(pose.forward, kLookahead / 2));
  box.axes[0] = right; box.axes[1] = pose.forward; box.axes[2] = pose.up;
  box.halfExtents[0] = size.halfWidth;
  box.halfExtents[1] = size.halfLength + kLookahead / 2;
  box.halfExtents[2] = size.halfHeight;
  return box;
}

bool wallBlocks(const ObbBox& box, const ResetPose& pose, const Track::ObbContact& contact) {
  const double vertical = dot64(contact.normal, pose.up);
  if (vertical > kFloor || vertical < -kFloor) return false;
  const double facing = dot64(contact.normal, pose.forward);
  if (facing > 0.3) return false;
  return boxDepth(box, contact) > (facing < -0.3 ? kFacingDepth : kSideDepth);
}

bool obstacleBlocks(const ObstacleManager& obstacles, const ObbBox& box, const ResetPose& pose) {
  if (obstacles.states.empty()) return false;
  const double reach = js::hypot(box.halfExtents[0], box.halfExtents[1], box.halfExtents[2]);
  for (const ObstacleManager::State& state : obstacles.states) {
    const std::vector<ObstacleTriangle>& triangles = state.currentTriangles;
    if (triangles.empty()) continue;
    double speed = 0;
    for (const ObstacleTriangle& triangle : triangles)
      speed = js::max(speed, js::hypot(triangle.motion.x, triangle.motion.y, triangle.motion.z));
    if (state.radius > 0) {
      const double sweep = state.radius + reach + speed * kObstacleTimes[3];
      if (js::hypot(state.center.x - box.center.x, state.center.y - box.center.y, state.center.z - box.center.z) > sweep) continue;
    }
    for (double seconds : kObstacleTimes) {
      if (seconds > 0 && speed == 0) break;
      for (const ObstacleTriangle& triangle : triangles) {
        // The top of an obstacle is ground a kart may stand on.
        if (dot64(triangle.normal, pose.up) > kFloor) continue;
        if (seconds == 0) {
          if (triangleIntersectsOrientedBox(triangle.a, triangle.b, triangle.c, box)) return true;
          continue;
        }
        const Vec3 offset = times(triangle.motion, seconds);
        if (triangleIntersectsOrientedBox(plus(triangle.a, offset), plus(triangle.b, offset), plus(triangle.c, offset), box)) return true;
      }
    }
  }
  return false;
}

bool poseBlocked(Track& track, const ObstacleManager& obstacles, const ResetPose& pose, const KartSize& size) {
  Vec3 right;
  if (!unit64(cross64(pose.up, pose.forward), &right)) return false;
  const ObbBox box = kartBox(pose, right, size);
  for (const Track::ObbContact& contact : track.queryObbContacts(box))
    if (wallBlocks(box, pose, contact)) return true;
  return obstacleBlocks(obstacles, box, pose);
}

bool pathBlocked(Track& track, const Vec3& from, const Vec3& to, const Vec3& up, const KartSize& size, bool oneWay) {
  const Vec3 travel = minus(to, from);
  const double length = js::hypot(travel.x, travel.y, travel.z);
  if (length < 1e-3) return false;
  Vec3 direction, side;
  if (!unit64(travel, &direction) || !unit64(cross64(up, direction), &side)) return false;
  ObbBox box;
  box.center = plus(plus(from, times(travel, 0.5)), times(up, size.lift));
  box.axes[0] = side; box.axes[1] = direction; box.axes[2] = cross64(direction, side);
  box.halfExtents[0] = 0.3; box.halfExtents[1] = length / 2; box.halfExtents[2] = size.halfHeight;
  for (const Track::ObbContact& contact : track.queryObbContacts(box)) {
    const double vertical = dot64(contact.normal, up);
    if (vertical > kFloor || vertical < -kFloor) continue;
    const double along = dot64(contact.normal, direction);
    if (oneWay ? along < -0.5 : js::abs(along) > 0.5) return true;
  }
  return false;
}

bool groundOffset(Track& track, const Vec3& point, const Vec3& up, double* out) {
  const Vec3 origin = plus(point, times(up, kGroundProbe));
  const RayHit* hit = track.rayQuery(origin, times(up, -2 * kGroundProbe), false);
  if (!hit || hit->obstacleSource || dot64(hit->normal, up) <= kFloor) return false;
  *out = dot64(minus(hit->point, point), up);
  return true;
}

struct RouteSpot { Vec3 position, forward, up; std::vector<Vec3> path; };

bool routeSpot(const RouteSection& section, double distance, RouteSpot* spot) {
  const std::vector<RouteFrame>& frames = section.frames;
  spot->path.assign(1, frames[0].position);
  double remaining = distance;
  for (size_t index = 0; index + 1 < frames.size(); index++) {
    const RouteFrame& from = frames[index];
    const RouteFrame& to = frames[index + 1];
    const double length = routeFrameDistance(from.position, to.position);
    if (length <= 0) continue;
    if (remaining <= length) {
      spot->position = plus(from.position, times(minus(to.position, from.position), f32(remaining / length)));
      spot->forward = from.forward;
      spot->up = from.up;
      spot->path.push_back(spot->position);
      return true;
    }
    remaining -= length;
    spot->path.push_back(to.position);
  }
  return false;
}

double polylineLength(const RouteSection& section) {
  double length = 0;
  for (size_t index = 0; index + 1 < section.frames.size(); index++)
    length += routeFrameDistance(section.frames[index].position, section.frames[index + 1].position);
  return length;
}

/** /rail|warp/i */
bool exactSurface(const std::u16string& surface) {
  std::u16string lower = surface;
  for (char16_t& c : lower) if (c >= u'A' && c <= u'Z') c = static_cast<char16_t>(c - u'A' + u'a');
  return lower.find(u"rail") != std::u16string::npos || lower.find(u"warp") != std::u16string::npos;
}

}  // namespace

ResetPose clearResetPose(Track& track, const ObstacleManager& obstacles, const Vehicle& vehicle,
  const RouteSection& section, const ResetPose& pose) {
  KartSize size;
  if (!kartSize(vehicle, &size) || exactSurface(section.surface)) return pose;
  if (!poseBlocked(track, obstacles, pose, size)) return pose;
  double start;
  // A checkpoint in the air (a jump, a drop) has no road to slide along.
  if (!groundOffset(track, pose.position, pose.up, &start)) return pose;
  static const std::vector<Spot> candidates = makeCandidates();
  const double room = js::min(section.length, polylineLength(section)) - size.halfLength - kEndMargin;
  for (const Spot& candidate : candidates) {
    const double along = candidate.along, across = candidate.across;
    const double offset = f32(0.10000000149011612) + along;
    if (along > 0 && offset > room) continue;
    RouteSpot spot;
    if (along == 0) { spot.position = pose.position; spot.forward = pose.forward; spot.up = pose.up; }
    else if (!routeSpot(section, offset, &spot)) continue;
    Vec3 right;
    if (!unit64(cross64(spot.up, spot.forward), &right)) continue;
    Vec3 position = plus(spot.position, times(right, across));
    double ground;
    if (!groundOffset(track, position, spot.up, &ground) || js::abs(ground - start) > kGroundStep) continue;
    // Keep the checkpoint's height above its road.
    position = plus(position, times(spot.up, ground - start));
    ResetPose next;
    next.position = position; next.forward = spot.forward; next.up = spot.up;
    if (poseBlocked(track, obstacles, next, size)) continue;
    bool blocked = false;
    if (along != 0) {
      Vec3 from = pose.position;
      for (size_t index = 1; index < spot.path.size() && !blocked; index++) {
        blocked = pathBlocked(track, from, spot.path[index], spot.up, size, true);
        from = spot.path[index];
      }
    }
    if (blocked || (across != 0 && pathBlocked(track, spot.position, position, spot.up, size, false))) continue;
    return next;
  }
  return pose;
}

// ---------------------------------------------------------------- the race lifecycle (generated/library.js OQ, NR)

static inline double tick32(double value) { return js::toUint32(js::trunc(value)); }

void RaceLifecycle::scheduleStart(double atMs) {
  startAtMs = tick32(atMs);
  if (state == RacePhase::Ready) state = RacePhase::Countdown;
}

int RaceLifecycle::acceptFinishSignal(double atMs) {
  finishSignalAtMs = tick32(atMs);
  return state == RacePhase::Racing ? RaceEvent::FinishSignal : 0;
}

int RaceLifecycle::acceptRaceOver(double atMs) {
  raceOverAtMs = tick32(atMs);
  if (state != RacePhase::Racing) return 0;
  state = RacePhase::PostFinish;
  return RaceEvent::ForcedFinish;
}

int RaceLifecycle::update(double nowMs, double lap, double laps, bool ready) {
  const double now = tick32(nowMs);
  switch (state) {
    case RacePhase::Ready:
      return 0;
    case RacePhase::Countdown: {
      static const double before[5] = { 6000, 3000, 2000, 1000, 0 };
      static const int fired[5] = { RaceEvent::Prepare, RaceEvent::Three, RaceEvent::Two, RaceEvent::One, RaceEvent::Go };
      const int step = countdownStep;
      if (!(now >= tick32(startAtMs - before[step]))) return 0;
      if (step < 4) countdownStep = step + 1;
      else state = RacePhase::Racing;
      return fired[step];
    }
    case RacePhase::Racing:
      if (lap > lastAnnouncedLap && lap <= laps) {
        lastAnnouncedLap = lap;
        return lap == laps ? RaceEvent::FinalLap : RaceEvent::Lap;
      }
      if (countdownStep != 4 || !(now >= startAtMs) || lap <= laps) return 0;
      finishedElapsedMs = js::toUint32(now - startAtMs);
      state = RacePhase::PostFinish;
      return RaceEvent::Finish;
    case RacePhase::PostFinish:
      if (raceOverAtMs == 0 || !(now >= raceOverAtMs)) return 0;
      if (!raceOverShown) {
        raceOverAtMs = js::toUint32(raceOverAtMs + 3000);
        raceOverShown = true;
        return RaceEvent::RaceOver;
      }
      if (!ready) return 0;
      state = RacePhase::Result;
      return RaceEvent::Results;
    case RacePhase::Result:
      return RaceEvent::Results;
  }
  return 0;
}

// ---------------------------------------------------------------- what every race has: LocalRace

LocalRace::LocalRace(const Scene& s, bool others) : scene(&s), effects(v), withOthers(others) {
  track.scene = &s;
  track.listener = this;
  animation.clips = s.clipMs;
  s.frameRoute(others);
  motion.attach(s, track);
  // Every race of the process shares the loaded world; no obstacle is anywhere before this race's first tick.
  s.obstacleSurface.reset();
}

void MotionSequences::capture(const Runtime& runtime) {
  if (runtime.landingMotionTrigger) landing = js::toUint32(landing + 1);
  if (runtime.collisionMotionHit) {
    collision = js::toUint32(collision + 1);
    strength = runtime.collisionMotionStrength;
  }
}

bool LocalRace::resetVisible(double nowMs) const {
  if (reset.phase == 0 || reset.startMs == 0) return true;
  const double elapsed = js::max(0, tick32(nowMs) - js::toUint32(reset.startMs));
  return js::mod(js::floor(elapsed / 100), 2) == 0;
}

bool LocalRace::requestReset(bool playerRequested) {
  if (!resetAllowed() || reset.phase != 0 || resetRefused(playerRequested)) return false;
  if (!beginVehicleReset(v, playerRequested)) return false;
  reset.phase = 1;
  reset.startMs = 0;
  resets++;
  resetSoundPending = true;
  return true;
}

void LocalRace::checkLowHeightReset() {
  if (!racing() || !(v.body.position.y < -5)) return;
  prepareVehicleLowHeightReset(v);
  previousPosition = v.body.position;
  requestReset(false);
}

void LocalRace::checkAutomaticReset() {
  if (!racing()) return;
  // A kart held by an item is stopped on purpose; a crush asks only once and waits until the hold ends.
  if (effects.suppressesAutomaticReset()) {
    consumeVehicleAutomaticResetRequest(v);
    lowSpeedResetStartedAt = 0;
    return;
  }
  const bool crushed = effects.consumeCrushReset();
  if (consumeVehicleAutomaticResetRequest(v) || crushed) {
    requestReset(false);
    return;
  }
  if (!lowSpeedReset() || (withOthers && warp.blocksDriving()) || !isVehicleLowSpeedAutomaticResetActive(v, applied)) {
    lowSpeedResetStartedAt = 0;
    return;
  }
  if (lowSpeedResetStartedAt == 0) lowSpeedResetStartedAt = frameClock;
  if (lowSpeedResetStartedAt != 0 && js::toUint32(lowSpeedResetStartedAt + 2000) < frameClock) {
    lowSpeedResetStartedAt = 0;
    requestReset(false);
  }
}

/** vehicle.js wL and what advanceLocalRaceReset and advanceCheckpointReset do with its actions. */
void LocalRace::advanceReset() {
  if (reset.phase == 0) return;
  const double now = frameClock, start = js::toUint32(reset.startMs);
  if (start == 0) { reset.startMs = now; return; }
  if (now < start) {
    reset = ResetStage();
    restoreVehicleResetInteraction(v);
    v.runtime.fullPhysicsBypass = true;
    return;
  }
  if (reset.phase == 1) {
    if (!(now > js::toUint32(start + 500))) return;
    completeCheckpointPose();
    v.runtime.fullPhysicsBypass = true;
    reset.phase = 2;
  }
  if (reset.phase == 2) {
    if (!(now > js::toUint32(start + 1000))) return;
    v.runtime.fullPhysicsBypass = false;
    reset.phase = 3;
  }
  if (now > js::toUint32(start + 2000)) {
    restoreVehicleResetInteraction(v);
    reset = ResetStage();
  }
}

void LocalRace::completeCheckpointPose() {
  if (completeOwnPose()) return;
  restoreCheckpoint();
  RouteState& route = track.requireRouteState();
  const RouteSection& section = scene->sections[route.section];
  if (section.frames.empty()) return;
  const RouteFrame& first = section.frames[0];
  ResetPose pose;
  pose.position = plus(first.position, times(first.forward, f32(0.10000000149011612)));
  pose.forward = vec(f32(first.forward.x), f32(first.forward.y), f32(first.forward.z));
  pose.up = vec(f32(first.up.x), f32(first.up.y), f32(first.up.z));
  pose = clearResetPose(track, motion.obstacles, v, section, pose);
  route.resetAux68 = route.resetAux74 = route.resetAux80 = route.resetAux8C = 0;
  placeVehicleAtCheckpoint(v, pose.position, pose.forward, pose.up, true);
  previousPosition = v.body.position;
  if (section.surfaceIncludesRail) prepareVehicleRailCheckpointReentry(v);
  track.routeSurfaceTag(v, section.kind, true);
}

/** The tag warpnext:in:next, from the route pass or from a reset onto such a section. */
void LocalRace::enterWarpNext() {
  if (withOthers && !racing()) return;
  carryOut(warp.enter(track.warpNextDestination(), warpClock, scene->hasWarp ? &scene->warp : nullptr));
}

/** applyLocalRaceWarpActions, applyWarpNextAction; what is left out here is drawn. */
void LocalRace::carryOut(const WarpActions& actions) {
  Runtime& runtime = v.runtime;
  for (int i = 0; i < actions.count; i++) {
    const WarpAction& action = actions.items[i];
    if (action.kind == WarpAction::StartPresentation) {
      if (withOthers) effects.clear();
      runtime.automaticResetInteractionActive = runtime.interactionActive = false;
      runtime.pressProtected1C0 = true;
    } else if (action.kind == WarpAction::Teleport) {
      placeVehicleAtCheckpoint(v, action.frame.position, action.frame.forward, action.frame.up, action.clearMotion);
      runtime.pressProtected1C0 = false;
      // At once ("fairy") it happens inside the route pass, which has to end first.
      if (!action.clearMotion) warpLandingPending = true;
      else if (track.completeWarpNextRailLanding(v)) v.state.trackProgress = track.requireRouteState().distance;
      previousPosition = v.body.position;
      teleports++;
    } else if (action.kind == WarpAction::FinishPresentation) {
      runtime.fullPhysicsBypass = false;
      restoreVehicleResetInteraction(v);
    }
  }
}

void LocalRace::renderScene() {
  motion.renderTo(sceneClock);
  // The traps hang on nodes of the scene.
  for (size_t index = 0; index < traps.entries.size(); index++)
    traps.follow(index, motion.nodeMatrix(scene->trapField.traps[index].node));
}

void LocalRace::startCoordinator() {
  previousPosition = v.body.position;
  warpLandingPending = false;
}

/** Slot 12, slot 13 and the commit of everything the race has. */
void LocalRace::runCoordinator() {
  advanceVehicleFrame(v, frameClock, applied, track);
  motion.afterKart(frameClock, v.body.position);
  // Copies: a warp in the route pass moves the kart and the anchor, the pass goes on with where the tick led.
  const Vec3 previous = previousPosition, current = v.body.position;
  track.updateRoute(v, previous, current);
  if (warpLandingPending) {
    warpLandingPending = false;
    track.completeWarpNextRailLanding(v);
  }
  if (v.wheels.railContactDescriptor) track.completeRailContactLanding(v, v.body.position);
  v.state.trackProgress = track.requireRouteState().distance;
  meetOthers();
  motion.pairWithKart(frameClock, v.body.position);
  traps.meetKart(frameClock, v.body.position, racing() && reset.phase == 0 && !warp.blocksDriving(), effects);
  previousPosition = v.body.position;
  motion.commit();
}

/** What the drawn kart hands back: world/kart-presentation-view.ts update and kart-booster-effects.ts setState. */
void LocalRace::feedAnimation(double nowMs) {
  AnimationInput input;
  if (consumeVehicleKartAnimationInput(v, &input)) {
    const bool charging = (scene->isTransformAutoCharge && input.displaySpeedKmh > scene->autoChargeLowSpeed) ||
      (input.physicsState > 2 && input.physicsState < 12);
    setVehicleAnimationSlot(v, animation.update(nowMs, charging, scene->transformTime, input.dualMode, input.physicsState));
  } else {
    setVehicleAnimationSlot(v, animation.updateCurrent(nowMs));
  }
  const double physicsState = v.runtime.physicsState;
  if (physicsState != lastPhysicsState) {
    lastPhysicsState = physicsState;
    if (physicsState == 10 && v.runtime.dualBoosterMode == 3) setVehicleAnimationSlot(v, animation.enterDualUse());
  }
}

bool LocalRace::updateLapTiming(double nowMs, double* finishedMs) {
  const double lap = track.requireRouteState().lap;
  if (lap != timedLap + 1) return false;
  const bool finished = timedLap != 0;
  if (finished) {
    *finishedMs = js::toUint32(nowMs - lapStartedAtMs);
    bestLapMs = bestLapMs == 0 ? *finishedMs : js::min(bestLapMs, *finishedMs);
  }
  lapStartedAtMs = nowMs;
  timedLap = lap;
  return finished;
}

// ---------------------------------------------------------------- multiplayer/local-race-construction.ts

/** The race clock begins 6 s before GO (scheduleLocalRaceStart). */
static const double COUNTDOWN_MS = 6000;

MultiplayerRace::MultiplayerRace(const Scene& s, const MultiplayerOptions& chosen)
  : LocalRace(s, true), options(chosen) {
  if (options.slot < 0 || options.slot >= places()) fail("a start slot must be 0..7, in a brawl 0..49");
  const bool brave = options.mode == RaceMode::Brave;
  if (withoutCourse() && options.starts.size() != 8) fail("a race without a course needs its eight places");
  if (brave && options.starts.size() != 2) fail("a brave race needs both start lines");
  for (bool& hit : wasColliding) hit = false;
  newVehicle();
  for (const StartFrame& frame : options.starts) {
    resetVehicleFromRoute(v, frame.position, frame.forward);
    startBodies.push_back(v.body);
  }
  StartFrame own;
  own.position = s.start.position; own.forward = s.start.forward;
  if (options.mode == RaceMode::Deathmatch) own = options.starts[options.slot];
  if (options.mode == RaceMode::Flag) { own.position = startBodies[options.slot].position; own.forward = startBodies[options.slot].forward; }
  resetVehicleFromRoute(v, own.position, own.forward);
  startPose = v.body;
  if (!withoutCourse()) v.body.position = startPosition(options.slot);
  track.resetRouteState(v.body.position);
  v.state.trackProgress = track.requireRouteState().distance;
  v.runtime.raceMotionLocked = true;
  startCoordinator();
  motion.reset(0);
  // An item race has the items' own hazards, with their own rules (the caller's).
  if (!options.items) traps.attach(s.trapField);
}

void MultiplayerRace::newVehicle() {
  Tuning tuning = scene->tuning;
  if (options.items) {
    // physics/item-race-tuning.ts
    if (options.itemBoosterFactor > 0) tuning.boostAccelFactorOnlyItem = f32(options.itemBoosterFactor);
    else if (defined(scene->itemBoosterFactor)) tuning.boostAccelFactorOnlyItem = scene->itemBoosterFactor;
    if (options.itemBoosterBonusMs != 0) tuning.itemBoosterTime = f32(tuning.itemBoosterTime + options.itemBoosterBonusMs);
  }
  VehicleRace race;
  race.itemMode = options.items;
  race.externalTeamGauge = options.team && options.speed != 4;
  race.checkClientFramerate = options.adjustFramerate;
  race.itemEffects = &effects;
  race.gripRace = options.mode == RaceMode::Grip;
  if (options.mode == RaceMode::Giant) {
    race.giant = &giant;
    giant.local = true;
    giant.compensated = &v;
  }
  initializeVehicle(v, tuning, scene->rawHalfWidth, scene->rawHalfLength, scene->scaleX, scene->scaleY, scene->rawHeight,
    options.team, options.team && options.speed == 4, race);
  if (options.mode == RaceMode::City) { v.shapeScale = City::VEHICLE_SCALE; syncVehiclePresentation(v); }
  // The web never asks for this setting in a multiplayer race: there the dual booster always arms itself.
  if (!options.autoDualBoost) setVehicleDualBoostAuto(v, false, scene->kartItemId);
  track.hasRouteState = false;
}

const Body& MultiplayerRace::startBody(int slot) const {
  return withoutCourse() ? startBodies[slot] : options.mode == RaceMode::Brave ? startBodies[slot / 4] : startPose;
}

Vec3 MultiplayerRace::startPosition(int slot) {
  if (withoutCourse()) return startBodies[slot].position;
  const Body& line = startBody(slot);
  if (options.mode == RaceMode::Brave) slot %= 4;
  const int column = slot % 8;
  const double side = f32(f32(column & 1 ? -((column >> 1) + 1) : column >> 1) * f32(2));
  const double back = f32(js::floor(slot / 8.0) * 5);
  Vec3 heading;
  if (options.mode == RaceMode::Brawl) {
    // multiplayer/lobby-brawl-mode.ts brawlGridForward
    const double size = js::hypot(line.forward.x, line.forward.z);
    heading = size > 1e-6 ? vec(line.forward.x / size, 0, line.forward.z / size) : vec(0, 0, 1);
  }
  const Vec3 origin = line.position, right = line.right;
  const Vec3 position = vec(
    f32(f32(origin.x + f32(right.x * side)) - f32(heading.x * back)),
    f32(f32(origin.y + f32(right.y * side)) - f32(heading.y * back)),
    f32(f32(origin.z + f32(right.z * side)) - f32(heading.z * back)));
  const RayHit* road = track.rayQuery(vec(position.x, f32(position.y + 10), position.z), vec(0, -100, 0), false);
  return road ? road->point : position;
}

// ---------------------------------------------------------------- multiplayer/local-race-runtime.ts

bool MultiplayerRace::schedule(double startAtMs) {
  if (scheduled || !js::isFinite(startAtMs) || startAtMs < 0) return false;
  scheduled = true;
  clockOriginMs = js::trunc(startAtMs) - COUNTDOWN_MS;
  lifecycle.scheduleStart(COUNTDOWN_MS);
  sceneAnchor = js::trunc(startAtMs) - options.scenePhaseMs;
  motion.reset(sceneAnchor);
  return true;
}

void MultiplayerRace::acceptEnd(bool hasDeadline, double finishDeadlineMs, bool hasOver, double raceOverAtMs, bool results) {
  if (hasDeadline && !hasFinishDeadline) {
    hasFinishDeadline = true;
    pendingEvents |= lifecycle.acceptFinishSignal(finishDeadlineMs - clockOriginMs);
  }
  if (hasOver && !hasRaceOver) {
    if (racing() && hasDeadline) { forcedElapsedMs = elapsedMs(finishDeadlineMs); hasForcedElapsed = true; }
    hasRaceOver = true;
    pendingEvents |= lifecycle.acceptRaceOver(raceOverAtMs - clockOriginMs);
    v.runtime.raceMotionLocked = true;
  }
  resultsReady = results;
}

double MultiplayerRace::elapsedMs(double nowMs) const {
  if (!scheduled || lifecycle.state < RacePhase::Racing) return 0;
  if (lifecycle.state >= RacePhase::PostFinish) return hasForcedElapsed ? forcedElapsedMs : lifecycle.finishedElapsedMs;
  return js::max(0, js::trunc(nowMs) - clockOriginMs - lifecycle.startAtMs);
}

double MultiplayerRace::raceClockMs(double nowMs) const {
  if (!scheduled) return 0;
  if (lifecycle.state >= RacePhase::PostFinish) return elapsedMs(nowMs);
  return js::trunc(nowMs) - clockOriginMs - lifecycle.startAtMs;
}

void MultiplayerRace::setRemotes(const RemoteKart* karts, int count) {
  remotes.assign(karts, karts + count);
  std::stable_sort(remotes.begin(), remotes.end(), [](const RemoteKart& a, const RemoteKart& b) { return a.slot < b.slot; });
}

bool MultiplayerRace::resetRefused(bool playerRequested) {
  if (!playerRequested || options.mode != RaceMode::Runner) return false;
  pendingEvents |= RaceEvent::ResetRefused;
  return true;
}

bool MultiplayerRace::completeOwnPose() {
  if (options.mode != RaceMode::Flag) return false;
  const Body& start = startBodies[options.slot];
  placeVehicleAtCheckpoint(v, start.position, start.forward, start.up, true);
  track.resetRouteState(v.body.position);
  previousPosition = v.body.position;
  return true;
}

// ---------------------------------------------------------------- city/city-session.ts

CityPose MultiplayerRace::cityPose() const {
  const Vec3& p = v.body.position;
  const double degrees = js::atan2(v.body.forward.x, -v.body.forward.z) * 180 / City::PI;
  return { p.x - city.offsetX, p.y, p.z + city.offsetZ, js::mod(js::mod(degrees, 360) + 360, 360) };
}

/** The runtime was made anew in the middle of the race; what the drawn gauges count goes on. */
static void keepSequences(Runtime& runtime, const Runtime& before) {
  runtime.gaugeFullSequence = before.gaugeFullSequence;
  runtime.gaugePreserveSequence = before.gaugePreserveSequence;
  runtime.normalBoosterSequence = before.normalBoosterSequence;
}

void MultiplayerRace::teleport(const CityPose& pose) {
  const double x = pose.x + city.offsetX, z = pose.z - city.offsetZ;
  double ground = pose.y;
  City::groundHeightAt(track, x, z, pose.y, &ground);
  const Runtime before = v.runtime;
  resetVehicle(v, x, ground + 0.4, z, City::PI - pose.heading * City::PI / 180);
  keepSequences(v.runtime, before);
  previousPosition = v.body.position;
  track.resetRouteState(v.body.position);
  v.state.trackProgress = track.requireRouteState().distance;
}

bool MultiplayerRace::requestReset(bool playerRequested) {
  return options.mode == RaceMode::City ? resetToRoad(nullptr) : LocalRace::requestReset(playerRequested);
}

bool MultiplayerRace::resetToRoad(const CityRoad* road) {
  if (!racing() || reset.phase != 0) return false;
  const CityPose at = cityPose();
  if (!road) road = &city.nearestRoad(at.x, at.z);
  if (emptyTank && js::hypot(road->x - at.x, road->z - at.z) > 140) { pendingEvents |= RaceEvent::ResetRefused; return false; }
  respawn = { road->x, road->y, road->z, js::mod(js::atan2(road->tx, -road->tz) * 180 / City::PI + 360, 360) };
  teleport(respawn);
  resets++;
  resetSoundPending = true;
  return true;
}

void MultiplayerRace::checkCityReset() {
  const bool requested = consumeVehicleAutomaticResetRequest(v);
  const double y = v.body.position.y;
  const bool submerged = y < city.seaLevel - 1.5;
  if (!(y < -6) && !requested && !submerged) return;
  const CityPose at = cityPose();
  const CityRoad& road = city.nearestRoad(at.x, at.z);
  if (y < road.y - 6 || requested || submerged) resetToRoad(&road);
}

void MultiplayerRace::changeKart() {
  const FrameClock clock = v.clock;
  const Runtime before = v.runtime;
  newVehicle();
  keepSequences(v.runtime, before);
  v.clock = clock;
  animation = KartAnimation();
  animation.clips = scene->clipMs;
}

// ---------------------------------------------------------------- multiplayer/deathmatch-runtime.ts

void MultiplayerRace::setLife(bool alive, bool ended, double fallY, int respawnSlot) {
  if (options.mode != RaceMode::Deathmatch) return;
  life.alive = alive;
  life.ended = ended;
  life.fallY = fallY;
  if (respawnSlot >= 0 && respawnSlot < static_cast<int>(startBodies.size())) {
    life.pendingFall = false;
    const Body& start = startBodies[respawnSlot];
    placeVehicleAtCheckpoint(v, start.position, start.forward, start.up, true);
    track.resetRouteState(v.body.position);
    previousPosition = v.body.position;
  }
  lockLife();
}

void MultiplayerRace::updateLife() {
  if (options.mode != RaceMode::Deathmatch) return;
  life.racing = racing() && !life.ended;
  if (life.racing && life.alive && v.body.position.y <= life.fallY) life.pendingFall = true;
  lockLife();
}

void MultiplayerRace::lockLife() {
  if (!suspendedLife()) {
    v.runtime.fullPhysicsBypass = false;
    if (racing()) v.runtime.raceMotionLocked = false;
    return;
  }
  hardCancelVehicleControls(v);
  v.runtime.raceMotionLocked = true;
  v.runtime.fullPhysicsBypass = true;
}

/** world.js Di0: the karts are met in slot order, each with the velocity the last one left. */
void MultiplayerRace::meetOthers() {
  const bool withGiants = options.mode == RaceMode::Giant;
  if (withGiants) {
    giant.updateEffects(frameClock);
    for (GiantKart& other : giants) other.updateEffects(frameClock);
  }
  if (options.mode == RaceMode::Shadow || (options.mode == RaceMode::Deathmatch && (!life.racing || suspendedLife()))) return;
  if (remotes.empty() || !v.runtime.automaticResetInteractionActive) return;
  const double balance = v.runtime.chargerActive && scene->chargeAntiCollideBalance != 1
    ? scene->chargeAntiCollideBalance : scene->antiCollideBalance;
  const Body& body = v.body;
  const double scaleX = v.scaleX(), scaleY = v.scaleY();
  auto wire = [](const Vec3& n) { return vec(f32(n.x), f32(-n.z), f32(n.y)); };
  auto game = [](const Vec3& n) { return vec(n.x, n.z, f32(-n.y)); };
  for (RemoteKart& remote : remotes) {
    GiantKart* const other = withGiants && remote.slot >= 0 && remote.slot < 8 ? &giants[remote.slot] : nullptr;
    if (other) { remote.body.scaleX = other->mainScale.x; remote.body.scaleY = other->mainScale.y; }
    bool* hitBefore = remote.slot >= 0 && remote.slot < 64 ? &wasColliding[remote.slot] : nullptr;
    // CollisionFramerateHistory
    double factor = 1;
    if (options.adjustFramerate && hitBefore && *hitBefore)
      factor = clientFps < 30 ? 2 : clientFps < 60 ? f32(60 / clientFps) : clientFps == 60 || v.clock.rhythmTick ? 1 : 0;
    PairBody own;
    own.position = wire(body.position);
    own.rotation = wireRotation(body.right, body.forward, body.up);
    own.velocity = wire(body.linearVelocity);
    own.angularVelocity = wire(body.angularVelocity);
    own.mass = v.tuning.mass;
    own.halfWidth = v.rawHalfWidth;
    own.halfLength = v.rawHalfLength;
    own.scaleX = scaleX;
    own.scaleY = scaleY;
    PairResponse response;
    const bool hit = kartPairResponse(own, remote.body, balance, remote.collisionScale, factor, &response);
    if (hitBefore) *hitBefore = hit;
    if (!hit) continue;
    if (other) {
      const Vec3& n = remote.body.velocity;
      const double otherSpeed = f32(f32(js::sqrt(f32(f32(f32(n.x * n.x) + f32(n.y * n.y)) + f32(n.z * n.z)))) * f32(3.6));
      giant.processKartContact(*other, v.runtime.cachedDisplaySpeedKmh, otherSpeed, frameClock, v.runtime.pressProtected1C0);
      if (other->flattened()) continue;
    }
    applyVehicleKartPairResponse(v, game(response.linear), game(response.angular), response.strength);
    if (remote.slot >= 0 && remote.slot < 32) kartHits |= 1u << remote.slot;
    kartHitStrength = js::max(kartHitStrength, response.strength);
  }
}

void MultiplayerRace::updateRace(double nowMs) {
  const double relativeNow = js::trunc(nowMs) - clockOriginMs;
  if (!scheduled || relativeNow < 0) {
    updateVehicleLockedClock(v, frameClock);
    return;
  }
  warpClock = frameClock;
  if (racing() && consumeVehicleRailResetRequest(v)) requestReset(false);
  if (options.mode == RaceMode::Deathmatch) {
    if (racing()) { consumeVehicleAutomaticResetRequest(v); lowSpeedResetStartedAt = 0; }
  } else if (options.mode == RaceMode::City) {
    checkCityReset();
  } else {
    checkLowHeightReset();
    checkAutomaticReset();
  }
  advanceReset();
  double lapMs = 0;
  if (racing() && updateLapTiming(relativeNow, &lapMs)) lapTimes.push_back(lapMs);

  events |= pendingEvents;
  pendingEvents = 0;
  const int happened = lifecycle.update(relativeNow,
    withoutCourse() || options.mode == RaceMode::Blocker ? 0 : track.requireRouteState().lap, laps(), resultsReady);
  events |= happened;
  if (happened & RaceEvent::Finish) naturallyFinished = true;
  if (happened & RaceEvent::Go) {
    v.runtime.raceMotionLocked = false;
    synchronizeVehicleClock(v, frameClock);
  }

  if (!racing()) {
    giant.drivingActive = false;
    // Item effects end at the finish line (and never start before the race).
    effects.clear();
    v.runtime.raceMotionLocked = true;
    if (lifecycle.state == RacePhase::PostFinish) runCoordinator();
    else {
      if (lifecycle.state == RacePhase::Ready || lifecycle.state == RacePhase::Countdown) updateVehicleLockedClock(v, frameClock);
      else synchronizeVehicleClock(v, frameClock);
    }
    return;
  }
  updateLife();
  giant.drivingActive = !resetSuspended() && !warp.blocksDriving();
  runCoordinator();
  if (consumeVehicleRailResetRequest(v)) requestReset(false);
  carryOut(warp.tick(frameClock));
  if (updateVehicleModeInventory(v)) events |= RaceEvent::GaugeFull;
}

void MultiplayerRace::step(double nowMs) {
  if (!inputTaken) dispatchKeys(nowMs, nullptr, 0);
  inputTaken = false;
  events = 0;
  kartHits = 0;
  kartHitStrength = 0;
  frameClock = tick32(nowMs);
  lastNowMs = nowMs;
  beginScene();
  // race-frame-coordination.ts: the others first, then the own race, then the end of the giants.
  if (options.mode == RaceMode::Giant) for (GiantKart& other : giants) other.updateVehicle(nowMs);
  updateLife();
  updateRace(nowMs);
  updateLife();
  if (options.mode == RaceMode::Giant && !giantsCleared && (giantsOver || lifecycle.state == RacePhase::Result)) {
    giantsCleared = true;
    clearVehicleGiantRaceEffects(v);
    for (GiantKart& other : giants) other.clear();
  }
  // Before that moment, and while there is no start, the scene stands where it begins.
  sceneClock = scheduled ? js::max(frameClock, sceneAnchor) : 0;
  renderScene();
  if (resetSoundPending) { resetSoundPending = false; events |= RaceEvent::Reset; }
  // race-frame-coordination.ts captures after every update, also while the kart stands.
  sequences.capture(v.runtime);
  if (v.runtime.speedSlotReorderedEdge) { v.runtime.speedSlotReorderedEdge = false; events |= RaceEvent::SlotsSwapped; }
  if (consumeVehicleTeamGaugeFullAnimation(v)) {
    events |= RaceEvent::TeamGaugeFull;
    hasTeamGaugeFull = true;
    teamGaugeFullAtMs = frameClock;
  }
  feedAnimation(frameClock);
  if ((events & RaceEvent::Results) && !resultShown) { resultShown = true; cancelKeys(); }
}

// ---------------------------------------------------------------- multiplayer/race-session-update.ts

void MultiplayerRace::cancelKeys() {
  acc.cancel();
  hardCancelVehicleControls(v);
}

void MultiplayerRace::dispatchKeys(double nowMs, const InputEvent* transitions, int count) {
  commandNowMs = nowMs;
  if (v.itemMode) {
    acc.invertSteering = effects.steeringInverted();
    acc.swapForwardReverse = effects.forwardBackSwapped();
  }
  if (!resultShown && count > 0) {
    // input/item-input.ts ItemInputRouter.route; speed races: item/hazard-traps.ts pressTrapEscape.
    std::vector<InputEvent> driving;
    driving.reserve(static_cast<size_t>(count));
    const bool trapped = !v.itemMode && racing() && effects.has(ItemEffectKind::Trap);
    for (int i = 0; i < count; i++) {
      const InputEvent& event = transitions[i];
      const bool steering = event.action == DrivingAction::SteerLeft || event.action == DrivingAction::SteerRight;
      if (v.itemMode) {
        // The item keys belong to the item controller: use, swap, change.
        if (event.action >= DrivingAction::UseItemOrBooster && event.action <= DrivingAction::ReorderItems + 1) continue;
        if (event.down && steering) effects.escapePress();
        if (event.down && event.action >= DrivingAction::SteerLeft && event.action <= DrivingAction::Reverse)
          effects.directionPress(static_cast<ItemEffectDirection>(event.action));
      } else if (trapped && event.down && steering) {
        effects.escapePress();
      }
      driving.push_back(event);
    }
    if (!driving.empty()) acc.dispatch(driving.data(), static_cast<int>(driving.size()), *this);
  }
  applied = acc.snapshot();
  inputTaken = true;
}

bool MultiplayerRace::startBoosterWindow(double nowMs) const {
  if (!scheduled || lifecycle.startAtMs == 0) return false;
  const double t = tick32(js::trunc(nowMs) - clockOriginMs), start = lifecycle.startAtMs;
  return js::toUint32(start + 100) >= t && js::toUint32(start - 100) <= t;
}

void MultiplayerRace::routeEffect(Command command, double direction) {
  if (v.itemMode) {
    // input/item-input.ts itemReverseDrivingEffect
    const bool swapped = effects.forwardBackSwapped() && (command == Command::ForwardDown || command == Command::ForwardUp ||
      command == Command::ReverseDown || command == Command::ReverseUp);
    if (swapped) {
      command = command == Command::ForwardDown ? Command::ReverseDown : command == Command::ForwardUp ? Command::ReverseUp
        : command == Command::ReverseDown ? Command::ForwardDown : Command::ForwardUp;
    } else if (effects.steeringInverted() && command == Command::DriftStart) {
      direction = -direction;
    }
  }
  if (command == Command::Reset) { requestReset(true); return; }
  if (lifecycle.state == RacePhase::Result ||
    (!racing() && (command == Command::InstantAcceleration || command == Command::ReorderItems))) return;
  const DrivingInput snapshot = acc.snapshot();
  handleVehicleDrivingCommand(v, command, direction, snapshot);
  if (command == Command::ForwardDown || command == Command::ForwardUp) {
    if (startBoosterWindow(commandNowMs)) {
      startVehicleRaceBooster(v);
      if (v.itemMode && v.runtime.physicsState == 1) startBoosted = true;
    }
    if (command == Command::ForwardDown) startVehiclePlayBooster(v, snapshot);
  }
}

}  // namespace kart
