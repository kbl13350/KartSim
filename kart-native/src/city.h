// client/src/city: what 卡丁城 changes in the race its driving runs as (RaceMode::City). The city's design coordinates
// are x east, z south, y up; they lie in the game's frame at an offset.
#pragma once

#include "track.h"

#include <limits>
#include <vector>

namespace kart {

/** city-coordinates.ts RoadSample, in design coordinates. */
struct CityRoad { double x = 0, z = 0, y = 0, tx = 0, tz = 0; };
/** Design coordinates; heading in degrees, 0 north, clockwise. */
struct CityPose { double x = 0, y = 0, z = 0, heading = 0; };

struct City {
  /** city-vehicle-scale.ts */
  static constexpr double VEHICLE_SCALE = 0.5;
  static constexpr double PI = 3.141592653589793;

  double offsetX = 0, offsetZ = 0, seaLevel = 0;
  std::vector<CityRoad> roads;

  /** nearestRoadPoint */
  const CityRoad& nearestRoad(double x, double z) const {
    if (roads.empty()) fail("the city has no roads");
    const CityRoad* best = &roads[0];
    double bestDistance = std::numeric_limits<double>::infinity();
    for (const CityRoad& road : roads) {
      const double dx = road.x - x, dz = road.z - z, distance = dx * dx + dz * dz;
      if (distance < bestDistance) { bestDistance = distance; best = &road; }
    }
    return *best;
  }

  /** city-ground.ts groundHeightAt, in the game's frame. */
  static bool groundHeightAt(Track& track, double x, double z, double hintY, double* y) {
    const double flat = f32(0.65), bottom = hintY - 2;
    double from = hintY + 1;
    for (int i = 0; i < 8 && from > bottom; i++) {
      const RayHit* hit = track.rayQuery(vec(x, from, z), vec(0, bottom - from, 0), false);
      if (!hit) break;
      if (hit->normal.y >= flat || js::abs(hit->point.y - hintY) <= 0.3) { *y = hit->point.y; return true; }
      from = hit->point.y - 0.05;
    }
    bool any = false, above = false;
    double low = 0, high = 0, top = js::max(800, hintY + 100);
    for (int i = 0; i < 8 && top > -40; i++) {
      const RayHit* hit = track.rayQuery(vec(x, top, z), vec(0, -(top + 40), 0), false);
      if (!hit) break;
      const double height = hit->point.y;
      if (hit->normal.y >= flat) {
        high = any ? js::max(high, height) : height;
        any = true;
        if (height >= hintY - 2) { low = above ? js::min(low, height) : height; above = true; }
      }
      top = height - 0.05;
    }
    if (any) *y = above ? low : high;
    return any;
  }

  // ---- city-foot-motion.ts and city-onfoot.ts world(): a rider on foot, in the game's frame; yaw 0 faces +z
  struct Foot { double x = 0, y = 0, z = 0, yaw = 0, speed = 0; bool moving = false, running = false; };

  /** A wall between two points at knee height: its horizontal normal. */
  static bool footWall(Track& track, const Foot& from, double toX, double toZ, double* nx, double* nz) {
    const double dx = toX - from.x, dz = toZ - from.z, length = js::hypot(dx, dz);
    if (length < 1e-6) return false;
    const double reach = (length + 0.18) / length;
    const RayHit* hit = track.rayQuery(vec(from.x, from.y + 0.25, from.z), vec(dx * reach, 0, dz * reach), true);
    if (!hit || js::abs(hit->normal.y) >= 0.65) return false;
    const double size = js::hypot(hit->normal.x, hit->normal.z), n = size == 0 ? 1 : size;
    *nx = hit->normal.x / n;
    *nz = hit->normal.z / n;
    return true;
  }

  static bool footGround(Track& track, double x, double z, double hintY, double* y) {
    const RayHit* hit = track.rayQuery(vec(x, hintY, z), vec(0, -3, 0), false);
    if (hit && hit->normal.y >= 0.65) { *y = hit->point.y; return true; }
    return groundHeightAt(track, x, z, hintY, y);
  }

  /** stepFoot: `forward` and `turn` -1..1. */
  void stepFoot(Track& track, Foot& foot, double forward, double turn, bool run, double dt) const {
    const double WALK = 0.95, RUN = 2.4, TURN = 2.8, STEP_UP = 0.3, BACK = 0.6;
    foot.yaw = foot.yaw - turn * TURN * dt;
    forward = js::max(-1, js::min(1, forward));
    const bool running = run && forward > 0;
    const double speed = forward >= 0 ? forward * (running ? RUN : WALK) : forward * WALK * BACK;
    foot.moving = foot.running = false;
    foot.speed = 0;
    if (js::abs(speed) < 1e-6 || dt <= 0) return;
    double dx = js::sin(foot.yaw) * speed * dt, dz = js::cos(foot.yaw) * speed * dt, nx, nz;
    if (footWall(track, foot, foot.x + dx, foot.z + dz, &nx, &nz)) {
      const double into = dx * nx + dz * nz;
      if (into < 0) { dx -= into * nx; dz -= into * nz; }
      if (footWall(track, foot, foot.x + dx, foot.z + dz, &nx, &nz)) dx = dz = 0;
    }
    const double x = foot.x + dx, z = foot.z + dz;
    double ground;
    if (!footGround(track, x, z, foot.y + 0.6, &ground) || ground - foot.y > STEP_UP || ground < seaLevel - 0.2 || js::hypot(dx, dz) < 1e-6) return;
    foot.x = x; foot.y = ground; foot.z = z;
    foot.moving = true; foot.running = running;
    foot.speed = js::hypot(dx, dz) / dt;
  }
};

}  // namespace kart
