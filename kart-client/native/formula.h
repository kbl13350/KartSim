// 极速方程: the 19 drivers on the route, their speeds and lanes, the player's energy and hits, and the standings.
// A port of the web's formula/formula-engine.ts (FormulaRaceEngine), formula-runtime.ts update() and formula-data.ts
// isFormulaPitPosition(); every number in double, as there. The speeds and pauses of the drivers come in as one table.
#pragma once

#include "solo.h"

#include <algorithm>
#include <limits>
#include <stdexcept>
#include <vector>

namespace js {

/** Math.acos, with the fused operations of jsmath.h. */
static inline double acos(double x) {
  using detail::MADD;
  static const double pi = 3.14159265358979311600e+00, pio2_hi = 1.57079632679489655800e+00, pio2_lo = 6.12323399573676603587e-17,
    pS0 = 1.66666666666666657415e-01, pS1 = -3.25565818622400915405e-01, pS2 = 2.01212532134862925881e-01,
    pS3 = -4.00555345006794114027e-02, pS4 = 7.91534994289814532176e-04, pS5 = 3.47933107596021167570e-05,
    qS1 = -2.40339491173441421878e+00, qS2 = 2.02094576023350569471e+00, qS3 = -6.88283971605453293030e-01, qS4 = 7.70381505559019352791e-02;
  const int32_t hx = highWord(x), ix = hx & 0x7fffffff;
  if (ix >= 0x3ff00000) {
    if (((ix - 0x3ff00000) | static_cast<int32_t>(lowWord(x))) == 0) return hx > 0 ? 0.0 : pi + 2.0 * pio2_lo;
    return std::nan("");
  }
  const auto ratio = [&](double z) {
    const double p = z * MADD(z, MADD(z, MADD(z, MADD(z, MADD(z, pS5, pS4), pS3), pS2), pS1), pS0);
    const double q = MADD(z, MADD(z, MADD(z, MADD(z, qS4, qS3), qS2), qS1), 1.0);
    return p / q;
  };
  if (ix < 0x3fe00000) {
    if (ix <= 0x3c600000) return pio2_hi + pio2_lo;
    const double r = ratio(x * x);
    return pio2_hi - (x - MADD(-x, r, pio2_lo));
  }
  if (hx < 0) {
    const double z = (1.0 + x) * 0.5, r = ratio(z), s = sqrt(z), w = MADD(r, s, -pio2_lo);
    return pi - 2.0 * (s + w);
  }
  const double z = (1.0 - x) * 0.5, s = sqrt(z), df = withWords(highWord(s), 0), c = MADD(-df, df, z) / (s + df);
  return 2.0 * (df + MADD(ratio(z), s, c));
}

}  // namespace js

namespace kart {

class Formula {
 public:
  static constexpr int NPCS = 19;
  static constexpr double LANE = 1.7;
  static constexpr double NONE = std::numeric_limits<double>::infinity();
  /** What a driver aims at while the player has a rank: speed, acceleration, the shortest and the longest pause between two boosts (s). */
  struct Tuning { double speed, accel, pause[2]; };
  struct Pose { Vec3 position, right, up, forward; };
  struct Npc { double distance, spawnDistance; Vec3 gridDelta; double speed, lane, boostUntil, nextBoost, stunUntil, lastHit, finishedMs; };
  struct Sample { Pose pose; double speedKmh; bool boosting, stunned; };
  /** id 0 is the player; finishedMs NONE: still under way. */
  struct Standing { int id; double distance, finishedMs; };
  struct Player { Vec3 position, forward; double progress, speedKmh; bool finished; double finishedMs; };
  struct Triangle { Vec3 a, b, c; };

  double time = 0, energy = 0, activeUntil = 0, deadline = NONE, playerFinish = NONE;
  int hits = 0, draftId = 0;
  bool pit = false, settled = false;
  std::vector<Npc> npcs;

  /** `tunings`: [player's rank 0…19][driver 0…18]. */
  Formula(const Scene& scene, int round, std::vector<Tuning> tunings, std::vector<Triangle> pits)
      : scene(scene), round(round), tunings(std::move(tunings)), pits(std::move(pits)) {
    ground.scene = &scene;
    std::vector<int> path;
    std::vector<bool> visiting(scene.sections.size());
    if (!walk(scene.firstSection, path, visiting)) throw std::runtime_error("需要从起点经终点闭合的比赛路线。");
    for (size_t order = 0; order < path.size(); order++) {
      const RouteSection& section = scene.sections[path[order]];
      const RouteSection& next = scene.sections[path[(order + 1) % path.size()]];
      if (section.frames.empty() || !(section.length > 0)) throw std::runtime_error("极速方程路线包含空路线段。");
      Part part = { lapLength, section.length, section.frames, { 0 } };
      if (!next.frames.empty() && size(minus(next.frames[0].position, part.frames.back().position)) > 0.001) part.frames.push_back(next.frames[0]);
      for (size_t i = 1; i < part.frames.size(); i++) part.lengths.push_back(part.lengths[i - 1] + size(minus(part.frames[i].position, part.frames[i - 1].position)));
      lapLength += section.length;
      circuit.push_back(std::move(part));
    }
    if (!(lapLength > 1)) throw std::runtime_error("极速方程比赛路线长度不足。");
    raceDistance = lapLength * scene.lapTarget;
    reset();
  }

  void reset() {
    time = energy = activeUntil = 0; hits = draftId = 0; playerFinish = deadline = NONE; pit = settled = false;
    const RouteSection& last = scene.sections[scene.lastSection];
    const double startDistance = js::min(0, projectSectionDistance(scene.start.position, last) - last.length);
    player = { scene.start.position, scene.start.forward, startDistance, 0, false, NONE };
    npcs.clear();
    for (int index = 0; index < NPCS; index++) {
      const int slot = index + 1, row = slot / 2;
      const double distance = startDistance - row * ROW, lane = (slot % 2 ? 1 : -1) * LANE;
      const Vec3 right = unit(cross(scene.start.up, scene.start.forward), vec(1, 0, 0));
      const Vec3 grid = plus(plus(scene.start.position, times(right, lane)), times(scene.start.forward, -row * ROW));
      npcs.push_back({ distance, distance, minus(grid, pose(distance, lane).position), 0, lane, 0, pause(index, 1, 0), 0, -NONE, NONE });
    }
  }

  bool over() const {
    if (settled || time >= LIMIT_MS || (deadline != NONE && time >= deadline)) return true;
    return playerFinish != NONE && std::all_of(npcs.begin(), npcs.end(), [](const Npc& npc) { return npc.finishedMs != NONE; });
  }
  bool boosting() const { return activeUntil > time && !over() && playerFinish == NONE; }
  double boostLeftMs() const { return over() || playerFinish != NONE ? 0 : js::max(0, activeUntil - time); }

  bool activate() {
    if (energy < 1 - 1e-8 || activeUntil > time || over() || playerFinish != NONE) return false;
    energy = 0; activeUntil = time + BOOST_MS;
    return true;
  }

  Sample sample(int index) {
    const Npc& npc = npcs[index];
    Pose at = npcPose(npc);
    if (const RayHit* hit = ground.rayQuery(vec(at.position.x, at.position.y + 5, at.position.z), vec(0, -12, 0), false)) at.position = hit->point;
    const bool stunned = npc.stunUntil > time;
    if (stunned) {
      const double recovery = clamp((time - npc.lastHit) / STUN_MS, 0, 1), angle = recovery * PI * 4;
      const Vec3 forward = plus(times(at.forward, js::cos(angle)), times(at.right, js::sin(angle)));
      at.right = plus(times(at.right, js::cos(angle)), times(at.forward, -js::sin(angle)));
      at.forward = forward;
      at.position = plus(at.position, times(at.up, js::sin(recovery * PI) * 0.35));
    }
    return { at, npc.speed * 3.6, npc.boostUntil > time && !stunned && npc.finishedMs == NONE, stunned };
  }

  std::vector<Standing> standings() const {
    std::vector<Standing> rows = { { 0, player.progress, playerFinish } };
    for (int index = 0; index < NPCS; index++) rows.push_back({ index + 1, npcs[index].distance, npcs[index].finishedMs });
    std::stable_sort(rows.begin(), rows.end(), [](const Standing& a, const Standing& b) {
      if (a.finishedMs != b.finishedMs) return a.finishedMs < b.finishedMs;
      return a.finishedMs == NONE && a.distance != b.distance ? a.distance > b.distance : a.id < b.id;
    });
    return rows;
  }

  /** FormulaRuntime.update(), after every tick of the race from GO on. */
  void after(SoloRace& race) {
    if (settled || race.phase < SoloPhase::Racing) return;
    const Body& body = race.v.body;
    const bool finished = race.finishElapsedMs > 0;
    update(js::max(0, race.frameClock - race.startAtMs), { body.position, body.forward, race.track.requireRouteState().distance,
      js::hypot(body.linearVelocity.x, body.linearVelocity.y, body.linearVelocity.z) * 3.6, finished, finished ? race.finishElapsedMs : NONE });
    boost(race);
    if (!over()) return;
    settled = true;
    // settle() ends the boost, the kart's own force stays as this frame left it.
    activeUntil = 0; draftId = 0;
    race.v.runtime.raceMotionLocked = true;
  }
  void boost(SoloRace& race) const { setVehicleMultiplayerDrivingScales(race.v, 1, 1, boosting() ? 2.2 : 1, 1); }

  void update(double elapsedMs, const Player& input) {
    if (elapsedMs < time || settled) return;
    const bool wasOver = over();
    const double target = js::min(elapsedMs, LIMIT_MS), beginning = time, duration = target - beginning;
    const Player from = player;
    while (time < target && !over()) {
      const double step = js::min(50, target - time, deadline - time);
      const double ratio = duration > 0 ? (time + step - beginning) / duration : 1;
      Player next = input;
      next.position = lerp(from.position, input.position, ratio);
      next.forward = unit(lerp(from.forward, input.forward, ratio), input.forward);
      next.progress = from.progress + (input.progress - from.progress) * ratio;
      advance(step, next);
    }
    player = input;
    if (!wasOver && input.finished && playerFinish == NONE && input.finishedMs <= time) {
      playerFinish = clamp(input.finishedMs, 0, time);
      player.progress = js::max(player.progress, raceDistance);
      startDeadline(playerFinish);
    }
  }

 private:
  static constexpr double ROW = 5, DRAFT_RANGE = 28, DRAFT_HALF_WIDTH = 3.2, DRAFT_CHARGE = 1.0 / 8, PIT_CHARGE = 1.0 / 2, BOOST_MS = 2400, STUN_MS = 2000,
    HIT_COOLDOWN_MS = 2500, COLLISION_RADIUS = 2.1, GRACE_MS = 30000, LIMIT_MS = 8 * 60000, NPC_BOOST_MS = 2400, PI = 3.141592653589793;
  struct Part { double start, span; std::vector<RouteFrame> frames; std::vector<double> lengths; };

  const Scene& scene;
  const int round;
  const std::vector<Tuning> tunings;
  const std::vector<Triangle> pits;
  Track ground;
  std::vector<Part> circuit;
  double lapLength = 0, raceDistance = 0;
  Player player;

  static double clamp(double n, double low, double high) { return js::min(high, js::max(low, n)); }
  static Vec3 plus(const Vec3& a, const Vec3& b) { return vec(a.x + b.x, a.y + b.y, a.z + b.z); }
  static Vec3 minus(const Vec3& a, const Vec3& b) { return vec(a.x - b.x, a.y - b.y, a.z - b.z); }
  static Vec3 times(const Vec3& v, double n) { return vec(v.x * n, v.y * n, v.z * n); }
  static double dot(const Vec3& a, const Vec3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
  static double size(const Vec3& v) { return js::hypot(v.x, v.y, v.z); }
  static Vec3 cross(const Vec3& a, const Vec3& b) { return vec(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x); }
  static Vec3 unit(const Vec3& v, const Vec3& fallback) { const double length = size(v); return length > 1e-7 ? times(v, 1 / length) : fallback; }
  static Vec3 lerp(const Vec3& a, const Vec3& b, double t) { return plus(a, times(minus(b, a), t)); }

  /** world/route.ts circuitIndices(). */
  bool walk(int index, std::vector<int>& path, std::vector<bool>& visiting) const {
    if (visiting[index]) return false;
    visiting[index] = true; path.push_back(index);
    const std::vector<RouteEdge>& outgoing = scene.sections[index].outgoing;
    if (index == scene.lastSection && std::any_of(outgoing.begin(), outgoing.end(), [&](const RouteEdge& edge) { return edge.section == scene.firstSection; })) return true;
    for (const RouteEdge& edge : outgoing) if (edge.section != scene.firstSection && walk(edge.section, path, visiting)) return true;
    path.pop_back(); visiting[index] = false;
    return false;
  }

  const Tuning& tuning(int index, int playerRank) const { return tunings[(playerRank - 1) * NPCS + index]; }

  double pause(int index, int playerRank, double now) const {
    const double* range = tuning(index, playerRank).pause;
    const double seed = js::mod(js::abs(js::sin((index + 1) * 12.9898 + round * 78.233 + js::floor(now / 1000) * 3.17)), 1);
    return (range[0] + (range[1] - range[0]) * seed) * 1000;
  }

  Pose pose(double distance, double lane = 0) const {
    const double local = js::mod(js::mod(distance, lapLength) + lapLength, lapLength);
    size_t low = 0, high = circuit.size() - 1;
    while (low < high) { const size_t mid = (low + high + 1) / 2; if (circuit[mid].start <= local) low = mid; else high = mid - 1; }
    const Part& part = circuit[low];
    const double target = clamp((local - part.start) / part.span, 0, 1) * part.lengths.back();
    size_t frame = 0;
    while (frame + 1 < part.lengths.size() - 1 && part.lengths[frame + 1] < target) frame++;
    const RouteFrame& a = part.frames[frame];
    const bool more = frame + 1 < part.frames.size();
    const RouteFrame& b = more ? part.frames[frame + 1] : a;
    const double segment = (more ? part.lengths[frame + 1] : 0) - part.lengths[frame];
    const double t = segment > 1e-7 ? (target - part.lengths[frame]) / segment : 0;
    Pose at;
    at.forward = unit(lerp(a.forward, b.forward, t), unit(minus(b.position, a.position), a.forward));
    at.right = unit(cross(lerp(a.up, b.up, t), at.forward), vec(1, 0, 0));
    at.up = unit(cross(at.forward, at.right), vec(0, 1, 0));
    at.position = plus(lerp(a.position, b.position, t), times(at.right, lane));
    return at;
  }

  /** From its place in the grid onto the course within 25 metres. */
  Pose npcPose(const Npc& npc) const {
    Pose at = pose(npc.distance + (npc.finishedMs == NONE ? 0 : 0.2), npc.lane);
    const double t = clamp((npc.distance - npc.spawnDistance) / 25, 0, 1);
    at.position = plus(at.position, times(npc.gridDelta, 1 - t));
    at.forward = unit(lerp(scene.start.forward, at.forward, t), at.forward);
    at.right = unit(cross(at.up, at.forward), at.right);
    at.up = unit(cross(at.forward, at.right), at.up);
    return at;
  }

  bool inPit(const Vec3& position) const {
    for (const Triangle& triangle : pits) {
      const Vec3 &a = triangle.a, &b = triangle.b, &c = triangle.c;
      const double denominator = (b.z - c.z) * (a.x - c.x) + (c.x - b.x) * (a.z - c.z);
      if (js::abs(denominator) < 1e-10) continue;
      const double u = ((b.z - c.z) * (position.x - c.x) + (c.x - b.x) * (position.z - c.z)) / denominator;
      const double v = ((c.z - a.z) * (position.x - c.x) + (a.x - c.x) * (position.z - c.z)) / denominator;
      const double w = 1 - u - v;
      if (u < -1e-8 || v < -1e-8 || w < -1e-8) continue;
      if (js::abs(position.y - (u * a.y + v * b.y + w * c.y)) <= 2) return true;
    }
    return false;
  }

  void startDeadline(double finishedMs) { deadline = js::min(deadline, finishedMs + GRACE_MS); }

  void stun(Npc& npc) {
    if (activeUntil <= time || over() || playerFinish != NONE || npc.finishedMs != NONE || time - npc.lastHit < HIT_COOLDOWN_MS) return;
    npc.stunUntil = time + STUN_MS; npc.lastHit = time;
    npc.speed *= 0.12; npc.boostUntil = 0; hits++;
  }

  void drive(int index, double dtMs, int playerRank) {
    Npc& npc = npcs[index];
    const double dt = dtMs / 1000;
    const Tuning& aim = tuning(index, playerRank);
    const bool stunned = npc.stunUntil > time;
    if (!stunned && time >= npc.nextBoost) { npc.boostUntil = time + NPC_BOOST_MS; npc.nextBoost = time + pause(index, playerRank, time); }
    const Pose here = pose(npc.distance), ahead = pose(npc.distance + js::max(14, npc.speed * 0.65));
    const double bend = js::acos(clamp(dot(here.forward, ahead.forward), -1, 1)), curve = clamp(1 - bend * 0.64, 0.36, 1);
    double targetSpeed = js::max(12, aim.speed) * curve;
    if (npc.boostUntil > time) targetSpeed *= 1.24;
    if (stunned) targetSpeed = 2.5;
    const Npc* inFront = nullptr;
    for (const Npc& other : npcs)
      if (&other != &npc && other.distance > npc.distance && other.distance - npc.distance < 9 && js::abs(other.lane - npc.lane) < 1.9) { inFront = &other; break; }
    const double baseLane = (index + 1) % 2 ? LANE : -LANE, their = inFront && inFront->lane != 0 ? inFront->lane : baseLane;
    const double targetLane = inFront ? (their > 0 ? -LANE : LANE) : baseLane;
    npc.lane += clamp(targetLane - npc.lane, -dt * 2, dt * 2);
    if (inFront && js::abs(inFront->lane - npc.lane) < 1.5) targetSpeed = js::min(targetSpeed, inFront->speed + 1);
    npc.speed = js::max(0, npc.speed + clamp(targetSpeed - npc.speed, -dt * 38, dt * js::max(5, aim.accel)));
    const double previous = npc.distance;
    npc.distance = js::min(raceDistance, npc.distance + npc.speed * dt);
    if (npc.distance >= raceDistance) {
      npc.finishedMs = time + dtMs * clamp((raceDistance - previous) / js::max(1e-6, npc.speed * dt), 0, 1);
      npc.speed = 0; npc.boostUntil = 0; startDeadline(npc.finishedMs);
    }
  }

  void advance(double dtMs, const Player& next) {
    const double dt = dtMs / 1000, endTime = time + dtMs;
    const std::vector<Standing> rows = standings();
    const int playerRank = static_cast<int>(std::find_if(rows.begin(), rows.end(), [](const Standing& row) { return row.id == 0; }) - rows.begin()) + 1;
    std::vector<Vec3> before;
    for (const Npc& npc : npcs) before.push_back(npcPose(npc).position);
    for (int index = 0; index < NPCS; index++) if (npcs[index].finishedMs == NONE) drive(index, dtMs, playerRank);
    time = endTime;
    draftId = 0;
    pit = inPit(next.position);
    if (playerFinish == NONE && !next.finished && !over()) {
      const Vec3 forward = unit(next.forward, vec(0, 0, -1));
      double closest = NONE;
      for (int index = 0; index < NPCS; index++) {
        Npc& npc = npcs[index];
        if (npc.finishedMs != NONE) continue;
        const Pose at = npcPose(npc);
        const Vec3 delta = minus(at.position, next.position);
        const double ahead = dot(delta, forward), lateral = size(minus(delta, times(forward, ahead)));
        if (next.speedKmh >= 25 && ahead > 2 && ahead <= DRAFT_RANGE && lateral < DRAFT_HALF_WIDTH && dot(forward, at.forward) > 0.65 && js::abs(delta.y) < 3 && ahead < closest) {
          draftId = index + 1; closest = ahead;
        }
        if (activeUntil > time) {
          const Vec3 oldDelta = minus(before[index], player.position), movement = minus(delta, oldDelta);
          const bool continuous = size(minus(next.position, player.position)) <= 100 * dt + 3;
          const double t = continuous && dot(movement, movement) > 1e-8 ? clamp(-dot(oldDelta, movement) / dot(movement, movement), 0, 1) : 1;
          const Vec3 contact = lerp(oldDelta, delta, t);
          if (size(contact) <= COLLISION_RADIUS && js::abs(contact.y) < 2.2) stun(npc);
        }
      }
      if (activeUntil <= time) energy = clamp(energy + dt * ((draftId ? DRAFT_CHARGE : 0) + (pit ? PIT_CHARGE : 0)), 0, 1);
    }
    player = next;
  }
};

}  // namespace kart
