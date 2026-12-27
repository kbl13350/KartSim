// The plugin with one function more, for Online/DevTrackShow.cs: puts the kart before a warp, an event or a trap, as
// tests/tracks/web_show.js does in the web client. Never for the app that players get.
// In a disposable development copy, rename kart_client.cpp to kart_client.inc and replace it with:
//   #define PLUGIN "../../native/kart_client.inc"
//   #include "../tests/tracks/plugin_with_places.cpp"
// Append the kc_test_place declaration below to kart_client.h so build.sh includes it in the gateway.
// Build both mac and wasm in that copy.
#include PLUGIN

namespace {

struct Anchored : LocalRace { static Vec3& previous(LocalRace& race) { return race.*&Anchored::previousPosition; } };

struct Spot { int section = 0; Vec3 position, forward; };

Spot nearest(const Scene& scene, const Vec3& to) {
  Spot best;
  double distance = 1e30;
  for (size_t i = 0; i < scene.sections.size(); i++)
    for (const RouteFrame& frame : scene.sections[i].frames) {
      const double far = std::hypot(frame.position.x - to.x, frame.position.y - to.y, frame.position.z - to.z);
      if (far < distance) { distance = far; best.section = static_cast<int>(i); best.position = frame.position; best.forward = frame.forward; }
    }
  return best;
}

}  // namespace

/** kind 0: the warp `index` of the track, 1: an event, 2: a trap; `away` metres before it at `speed` m/s. 0: there is none. */
KC_API int32_t kc_test_place(void* handle, int32_t kind, int32_t index, float away, float speed) {
  LocalRace& race = of(handle).local();
  const Scene& scene = *race.scene;
  Spot spot;
  Vec3 at, way;
  if (kind == 0) {
    int target = -1;
    for (size_t i = 0; i < scene.sections.size() && target < 0; i++)
      if (scene.sections[i].kind == SurfaceKind::WarpNext && !scene.sections[i].incoming.empty() && index-- == 0) target = static_cast<int>(i);
    if (target < 0) return 0;
    spot.section = scene.sections[target].incoming[0].section;
    const RouteSection& before = scene.sections[spot.section];
    if (before.frames.empty()) return 0;
    const RouteFrame& last = before.frames.back();
    at = scene.sections[target].frames.empty() ? last.position : scene.sections[target].frames[0].position;
    for (const RouteEdge& edge : before.outgoing)
      if (edge.section == target) {
        at = Vec3();
        for (const auto& triangle : edge.gate.triangles) for (const Vec3& p : triangle) { at.x += p.x / 6; at.y += p.y / 6; at.z += p.z / 6; }
      }
    way = last.forward;
    at.y = js::max(last.position.y, at.y - 3);
  } else {
    if (index < 0 || index >= static_cast<int32_t>(kind == 1 ? race.motion.events.states.size() : race.traps.entries.size())) return 0;
    at = kind == 1 ? race.motion.events.states[index].center : race.traps.entries[index].position;
    spot = nearest(scene, at);
    way = spot.forward;
  }
  Vec3 from = at;
  from.x -= way.x * away; from.y -= way.y * away; from.z -= way.z * away;
  Vec3 above = from, down;
  above.y += 4; down.y = -40;
  if (kind == 0 || away >= 4)
    if (const RayHit* hit = race.track.rayQuery(above, down, false)) from.y = hit->point.y + 0.05;
  if (kind != 0) { way.x = at.x - from.x; way.z = at.z - from.z; }
  const double flat = std::hypot(way.x, way.z);
  Vec3 forward, up, velocity;
  forward.x = way.x / flat; forward.z = way.z / flat; up.y = 1;
  velocity.x = forward.x * speed; velocity.z = forward.z * speed;
  race.track.warpRouteToSection(spot.section);
  placeVehicleAtCheckpoint(race.v, from, forward, up, true);
  restoreVehicleResetInteraction(race.v);
  race.v.body.linearVelocity = velocity;
  Anchored::previous(race) = race.v.body.position;
  std::printf("kc_test_place %d: section %d at %.2f %.2f %.2f towards %.3f %.3f\n", kind, spot.section, from.x, from.y, from.z, forward.x, forward.z);
  return 1;
}
