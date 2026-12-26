// The drivers of a story race and of 挑战赛: each follows a line through the course at a speed of its own. A port of the
// numbers of the web's story/story-ai.ts (StoryAiRace: storyCircuit, bindRoute, tryRoute, advance, pose, bombLanding);
// when they slow down, boost or stand is decided in StoryRivals.cs. Every number in double, as there.
#pragma once

#include "solo.h"

#include <limits>
#include <stdexcept>
#include <vector>

namespace kart {

class StoryRival {
 public:
  static constexpr double NEVER = std::numeric_limits<double>::infinity();
  struct Pose { Vec3 position, forward, right, up; };

  std::vector<Vec3> path;
  std::vector<double> distances;
  size_t segment = 0, finishIndex = 0;
  double offset = 0, velocity = 0, finishMs = NEVER;
  bool alive = true;

  /** `line`: the chapter's own (a KAP file), or empty. */
  StoryRival(const Scene& scene, const Vehicle& nobody, std::vector<Vec3> line, double speed, double accel, int laps, int lane)
      : path(std::move(line)), scene(scene), nobody(nobody), speed(speed), accel(accel), laps(laps) {
    this->nobody.itemEffects = nullptr;
    if (path.size() > 2 && tryRoute()) return;
    path = circuit(lane);
    if (tryRoute()) return;
    path = circuit(0);
    if (!tryRoute()) throw std::runtime_error("故事 AI 行车路线未通过指定圈数的终点。");
  }

  void reset() { segment = 0; offset = velocity = 0; finishMs = NEVER; alive = true; }

  /** advance(): `factor` of its speed for so long, up to the time `elapsed` of the race. */
  void advance(double ms, double factor, double elapsed) {
    const double dt = ms / 1000, top = speed * factor;
    const double accelerating = js::min(dt, js::max(0, (top - velocity) / accel));
    const double next = js::min(top, velocity + accel * accelerating);
    offset += (velocity + next) / 2 * accelerating + next * (dt - accelerating);
    velocity = next;
    while (segment < finishIndex) {
      const double length = between(path[segment], path[segment + 1]);
      if (offset < length) break;
      offset -= length;
      segment++;
    }
    if (segment >= finishIndex) {
      finishMs = elapsed - offset * 1000 / next;
      offset = 0;
      alive = false;
    }
  }

  Pose pose() const {
    const std::vector<Vec3>& p = path;
    const size_t i = segment;
    const Vec3& start = p[i];
    const Vec3& next = i + 1 < p.size() ? p[i + 1] : start;
    const double length = between(start, next), t = offset / (length != 0 ? length : 1);
    const Vec3 incoming = unit(minus(next, p[i > 0 ? i - 1 : 0]));
    const Vec3 outgoing = unit(minus(p[i + 2 < p.size() ? i + 2 : p.size() - 1], start));
    Pose at;
    at.position = lerp(start, next, t);
    at.forward = unit(lerp(incoming, outgoing, t));
    at.right = unit(vec(at.forward.z, 0, -at.forward.x));
    at.up = cross(at.forward, at.right);
    return at;
  }

  /** How far along the route it is. */
  double distance() const {
    const double from = distances[segment];
    if (!alive) return from;
    return from + (distances[segment + 1] - from) * (offset / between(path[segment], path[segment + 1]));
  }

  /** Where its line leads after so many metres; no further than the finish. */
  Vec3 ahead(double metres) const {
    double remaining = offset + metres;
    for (size_t i = segment; i < finishIndex; i++) {
      const double length = between(path[i], path[i + 1]);
      if (length > 0 && remaining <= length) return lerp(path[i], path[i + 1], remaining / length);
      remaining -= length;
    }
    return path[finishIndex];
  }

 private:
  const Scene& scene;
  Vehicle nobody;
  const double speed, accel;
  const int laps;

  static Vec3 minus(const Vec3& a, const Vec3& b) { return vec(a.x - b.x, a.y - b.y, a.z - b.z); }
  static Vec3 cross(const Vec3& a, const Vec3& b) { return vec(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x); }
  static Vec3 lerp(const Vec3& a, const Vec3& b, double t) { return vec(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t); }
  static double between(const Vec3& a, const Vec3& b) {
    const double x = a.x - b.x, y = a.y - b.y, z = a.z - b.z;
    return std::sqrt(x * x + y * y + z * z);
  }
  static Vec3 unit(const Vec3& v) {
    const double length = std::sqrt(v.x * v.x + v.y * v.y + v.z * v.z), by = 1 / (length != 0 ? length : 1);
    return vec(v.x * by, v.y * by, v.z * by);
  }

  /** world/route.ts circuitIndices */
  bool walk(int index, std::vector<int>& order, std::vector<bool>& visiting) const {
    if (visiting[static_cast<size_t>(index)]) return false;
    visiting[static_cast<size_t>(index)] = true;
    order.push_back(index);
    const std::vector<RouteEdge>& outgoing = scene.sections[static_cast<size_t>(index)].outgoing;
    if (index == scene.lastSection) for (const RouteEdge& edge : outgoing) if (edge.section == scene.firstSection) return true;
    for (const RouteEdge& edge : outgoing) if (edge.section != scene.firstSection && walk(edge.section, order, visiting)) return true;
    order.pop_back();
    visiting[static_cast<size_t>(index)] = false;
    return false;
  }

  /** storyCircuit(): along the sections' frames, beside their middle by the lane. */
  std::vector<Vec3> circuit(int lane) const {
    std::vector<int> order;
    std::vector<bool> visiting(scene.sections.size());
    if (!walk(scene.firstSection, order, visiting)) throw std::runtime_error("需要从起点经终点闭合的比赛路线。");
    const double aside = lane == 0 ? 0 : (lane % 2 ? 1 : -1) * std::ceil(lane / 2.0) * 0.74;
    std::vector<Vec3> loop;
    for (int index : order) for (const RouteFrame& frame : scene.sections[static_cast<size_t>(index)].frames) {
      const Vec3 at = vec(frame.position.x + aside * frame.forward.z, frame.position.y, frame.position.z - aside * frame.forward.x);
      if (loop.empty() || between(loop.back(), at) > 0.05) loop.push_back(at);
    }
    while (loop.size() > 1 && between(loop.back(), loop[0]) < 0.05) loop.pop_back();
    if (loop.size() < 2) throw std::runtime_error("故事模式缺少有效路线");
    std::vector<Vec3> line = { lerp(loop.back(), loop[0], js::max(0, 1 - (6 + lane * 1.5) / between(loop.back(), loop[0]))) };
    for (int lap = 0; lap < laps; lap++) line.insert(line.end(), loop.begin(), loop.end());
    line.push_back(loop[0]);
    line.push_back(loop[1]);
    return line;
  }

  bool tryRoute() {
    Track track;
    track.scene = &scene;
    track.resetRouteState(path[0]);
    distances = { track.requireRouteState().distance };
    for (size_t i = 1; i < path.size(); i++) {
      const RouteState before = track.requireRouteState();
      const Vec3 start = path[i - 1];
      track.updateRoute(nobody, start, path[i]);
      const RouteState state = track.requireRouteState();
      distances.push_back(state.distance);
      if (!(state.lap > laps)) continue;
      // The finish lies somewhere on this piece of the line.
      Vec3 low = start, high = path[i];
      for (int n = 0; n < 12; n++) {
        const Vec3 middle = lerp(low, high, 0.5);
        track.requireRouteState() = before;
        track.updateRoute(nobody, start, middle);
        (track.requireRouteState().lap > laps ? high : low) = middle;
      }
      path[i] = high;
      distances[i] = state.completedDistance;
      finishIndex = i;
      return true;
    }
    return false;
  }
};

}  // namespace kart
