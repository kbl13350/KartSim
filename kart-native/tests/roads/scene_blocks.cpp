// Prints what the optional blocks of scene files hold, one line of JSON a file, with a hash of every number read:
//   build/scene-blocks <file.kns> ...
// tests/roads/blocks.py compares the hashes with what a writer of its own put in.
#include "track.h"

#include <cstdio>

using namespace kart;

static void mixText(Digest& digest, const std::u16string& text) {
  digest.mix(static_cast<double>(text.size()));
  for (char16_t unit : text) digest.mix(static_cast<double>(unit));
}

static void mixChannel(Digest& digest, const PrsChannel& channel, bool range) {
  digest.mix(channel.present ? 1 : 0);
  if (!channel.present) return;
  digest.mix(channel.type);
  for (double value : channel.times) digest.mix(value);
  for (double value : channel.values) digest.mix(value);
  if (range) { digest.mix(channel.rangeStart); digest.mix(channel.rangeStop); }
}

static void print(const char* name, size_t count, const Digest& digest, bool last = false) {
  std::printf("\"%s\":[%zu,\"%08x%08x\"]%s", name, count, digest.a, digest.b, last ? "" : ",");
}

int main(int argc, char** argv) {
  for (int file = 1; file < argc; file++) {
    Scene scene;
    loadScene(argv[file], scene);
    Digest prs, nodes, roads, events, warp, traps, looks, bounds;
    for (const PrsTrack& track : scene.motion.tracks) {
      prs.mix(track.phaseWord); prs.mix(track.frequency); prs.mix(track.cycleMode);
      mixChannel(prs, track.position, true);
      prs.mix(track.rotationKind);
      if (track.rotationKind == 2) mixChannel(prs, track.quaternion, false);
      if (track.rotationKind == 3) for (const PrsScalarChannel& axis : track.axes) {
        prs.mix(axis.type);
        for (const std::vector<double>* list : { &axis.times, &axis.values, &axis.incoming, &axis.outgoing })
          for (double value : *list) prs.mix(value);
      }
      if (track.rotationKind != 0) { prs.mix(track.rotationStart); prs.mix(track.rotationStop); }
      mixChannel(prs, track.scale, true);
    }
    for (const ObstacleNode& node : scene.motion.nodes) {
      nodes.mix(node.parent); nodes.mix(node.prs);
      for (double value : node.position) nodes.mix(value);
      for (double value : node.scale) nodes.mix(value);
      for (const double (&row)[3] : node.basis) for (double value : row) nodes.mix(value);
    }
    for (const MovingRoadTriangle& t : scene.movingRoads) {
      roads.mix(t.node);
      for (const double (&point)[3] : t.local) for (double value : point) roads.mix(value);
      for (const Vec3* v : { &t.a, &t.b, &t.c, &t.normal, &t.auxiliaryDirection }) roads.mix(*v);
      roads.mix(t.roadDescriptor ? t.roadDescriptor->id : -1);
    }
    for (const EventModel& event : scene.events) {
      events.mix(event.root);
      for (const EventTriangleModel& t : event.triangles) {
        events.mix(t.node);
        for (const double (&point)[3] : t.local) for (double value : point) events.mix(value);
      }
      for (const EventPointModel& point : event.points) { events.mix(point.node); for (double value : point.local) events.mix(value); }
      events.mix(event.hasScalePercent); events.mix(event.scalePercent); events.mix(event.hasGravity); events.mix(event.gravity);
      events.mix(event.hasEffect); events.mix(event.effectTickMs); events.mix(event.rearmAnchorInitial);
      mixText(events, event.effectModel); mixText(events, event.soundName);
      events.mix(event.soundType); events.mix(event.soundDistance);
    }
    if (scene.hasWarp)
      for (double value : { scene.warp.inFairy ? 1.0 : 0.0, scene.warp.outFairy ? 1.0 : 0.0, scene.warp.outTime, scene.warp.outFovAdjust, scene.warp.outFovBase })
        warp.mix(value);
    const TrapField& field = scene.trapField;
    if (!field.traps.empty())
      for (double value : { field.cooldownMs, field.trapMs, field.escapeImmunityMs, field.knockbackMs }) traps.mix(value);
    for (const TrapModel& trap : field.traps) { traps.mix(trap.node); traps.mix(trap.kind); traps.mix(trap.radius); traps.mix(trap.position); }
    for (const RoadLook& look : scene.looks) { mixText(looks, look.sound); mixText(looks, look.dust); looks.mix(look.dustVelocity); }
    size_t obstacleNodes = 0, boxes = 0;
    for (const ObstacleModel& obstacle : scene.obstacles) {
      obstacleNodes += obstacle.nodes.size();
      boxes += obstacle.bounds.size();
      if (boxes == obstacle.bounds.size() && boxes > 0) for (double value : scene.sceneTurn) bounds.mix(value);
      for (const ObstacleNodeBounds& box : obstacle.bounds) {
        bounds.mix(box.traversal); bounds.mix(box.enabled);
        for (double value : box.low) bounds.mix(value);
        for (double value : box.high) bounds.mix(value);
      }
    }
    int warpSections = 0;
    for (const RouteSection& section : scene.sections) warpSections += section.kind == SurfaceKind::WarpNext;
    std::printf("{\"file\":\"%s\",\"triangles\":%zu,\"obstacles\":%zu,\"obstacleNodes\":%zu,\"warpSections\":%d,", argv[file], scene.triangles.size(),
      scene.obstacles.size(), obstacleNodes, warpSections);
    print("prs", scene.motion.tracks.size(), prs); print("nodes", scene.motion.nodes.size(), nodes);
    print("roads", scene.movingRoads.size(), roads); print("events", scene.events.size(), events);
    print("warp", scene.hasWarp ? 1 : 0, warp); print("traps", field.traps.size(), traps);
    print("looks", scene.looks.size(), looks); print("bounds", boxes, bounds, true);
    std::printf("}\n");
  }
  return 0;
}
