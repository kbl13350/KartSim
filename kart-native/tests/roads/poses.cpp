// Moves the TREE and the obstacles of scene files with WorldMotion beside the web's own matrices and radii:
//   node check-track.mjs <site> <id>,… 40 <folder>      writes <folder>/<id>.kns and <id>.poses
//   build/poses <folder>/<id> ...
#define private public
#include "motion.h"
#undef private
#include "track.h"

#include <cstdio>
#include <cstring>

using namespace kart;

int main(int argc, char** argv) {
  int failed = 0;
  for (int file = 1; file < argc; file++) {
    const std::string name = argv[file];
    Scene scene;
    loadScene((name + ".kns").c_str(), scene);
    Track track;
    track.scene = &scene;
    WorldMotion motion;
    motion.attach(scene, track);
    const size_t nodes = scene.motion.nodes.size(), obstacles = scene.obstacles.size(), width = 10 + 16 * nodes + obstacles;
    std::vector<double> row(width);
    std::FILE* poses = std::fopen((name + ".poses").c_str(), "rb");
    if (!poses) { std::fprintf(stderr, "no %s.poses\n", name.c_str()); return 2; }
    size_t frames = 0, wrong = 0;
    while (std::fread(row.data(), 8, width, poses) == width) {
      if (frames == 0) motion.reset(row[0]); else motion.renderTo(row[0]);
      motion.setCamera({ { row[1], row[2], row[3] }, { row[4], row[5], row[6] }, { row[7], row[8], row[9] } });
      for (size_t i = 0; i < 16 * nodes; i++) if (!(motion.matrices[i] == row[10 + i])) {
        if (!wrong++) std::printf("%s: %g ms, node %zu, element %zu: %.17g, web %.17g\n", name.c_str(), row[0], i / 16, i % 16, motion.matrices[i], row[10 + i]);
      }
      for (size_t i = 0; i < obstacles; i++) {
        const double radius = motion.obstacles.states[i].boundsRadius, web = row[10 + 16 * nodes + i];
        if (!(radius == web) && !(radius != radius && web != web) && !wrong++) std::printf("%s: %g ms, obstacle %zu: radius %.17g, web %.17g\n", name.c_str(), row[0], i, radius, web);
      }
      frames++;
    }
    std::fclose(poses);
    if (wrong || !frames) failed++;
    size_t faces = scene.motion.facing.size();
    for (const ObstacleModel& obstacle : scene.obstacles) for (char face : obstacle.faces) faces += face ? 1 : 0;
    std::printf("%s %s: %zu nodes, %zu obstacles, %zu nodes that turn, %zu frames, %zu wrong numbers\n", wrong || !frames ? "DIFFERENT" : "OK", name.c_str(), nodes, obstacles, faces, frames, wrong);
  }
  return failed ? 1 : 0;
}
