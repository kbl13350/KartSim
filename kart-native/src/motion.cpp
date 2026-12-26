// See motion.h.
#include "motion.h"
#include "track.h"

namespace kart {

void WorldMotion::attach(const Scene& s, Track& track) {
  scene = &s;
  const std::vector<ObstacleNode>& nodes = s.motion.nodes;
  runtimes.assign(s.motion.tracks.size(), PrsRuntime());
  matrices.assign(nodes.size() * 16, 0.0);
  drawn = false;
  animated.clear();
  turning.clear();
  std::vector<char> moves(nodes.size(), 0), turns(nodes.size(), 0);
  faces.assign(nodes.size(), 0);
  for (int index : s.motion.facing) faces[static_cast<size_t>(index)] = 1;
  for (size_t index = 0; index < nodes.size(); index++) {
    const ObstacleNode& node = nodes[index];
    turns[index] = faces[index] || (node.parent >= 0 && turns[static_cast<size_t>(node.parent)]);
    if (turns[index]) turning.push_back(static_cast<int>(index));
    if (!turns[index] && node.prs < 0 && (node.parent < 0 || !moves[static_cast<size_t>(node.parent)])) continue;
    moves[index] = 1;
    animated.push_back(static_cast<int>(index));
  }
  roads.attach(s, moves);
  obstacles.attach(s);
  events.attach(s);
  track.movingRoads = roads.empty() ? nullptr : &roads;
  track.events = events.empty() ? nullptr : &events;
}

void WorldMotion::place(int node, double nowMs) {
  const size_t index = static_cast<size_t>(node);
  renderNode(matrices.data(), index, scene->motion.nodes, scene->motion.tracks, runtimes, nowMs);
  if (hasCamera && faces[index]) faceCamera(&matrices[index * 16], camera);
}

void WorldMotion::draw(double nowMs) {
  if (matrices.empty()) return;
  if (!drawn) for (size_t index = 0; index < scene->motion.nodes.size(); index++) place(static_cast<int>(index), nowMs);
  else for (int index : animated) place(index, nowMs);
  drawn = true;
  drawnAt = nowMs;
}

void WorldMotion::setCamera(const CameraAxes& axes) {
  camera = axes;
  hasCamera = true;
  if (drawn) for (int index : turning) place(index, drawnAt);
  if (!obstacles.empty()) obstacles.setCamera(axes);
}

void WorldMotion::reset(double nowMs) {
  for (PrsRuntime& runtime : runtimes) runtime = PrsRuntime();
  draw(nowMs);
  if (!roads.empty()) roads.rebase(matrices.data());
  if (!obstacles.empty()) obstacles.restartClock(nowMs);
  if (!events.empty()) events.reset();
}

void WorldMotion::beginTick(double nowMs) {
  if (!roads.empty()) roads.update(nowMs, matrices.data());
  if (!obstacles.empty()) obstacles.beforeStep();
}

void WorldMotion::afterKart(double nowMs, const Vec3& position) {
  obstacles.updateWorldObstacles(nowMs, position);
  if (!events.empty()) events.update(nowMs, matrices.data());
}

void WorldMotion::pairWithKart(double nowMs, const Vec3& position) {
  obstacles.registerWorldObstaclePair(position);
  if (!events.empty()) events.registerPairs(position, nowMs);
}

void WorldMotion::commit() {
  obstacles.commitWorldObstacleSnapshot();
  if (!events.empty()) events.commit();
}

void WorldMotion::renderTo(double nowMs) {
  draw(nowMs);
  if (!obstacles.empty()) obstacles.afterStep(nowMs);
}

}  // namespace kart
