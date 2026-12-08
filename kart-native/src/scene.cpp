// Reads the scene file written by tools/dump-scene.ts. The two must change together (SCENE_VERSION).
#include "track.h"

#include <cstdio>
#include <cstring>
#include <limits>
#include <unordered_map>

namespace kart {

namespace {

constexpr int kSceneVersion = 2;

struct Reader {
  std::vector<unsigned char> data;
  size_t at = 0;
  const char* path = "";

  [[noreturn]] void bad(const char* what) const {
    std::fprintf(stderr, "kart-native: scene file %s is not readable (%s at byte %zu); write it again with tools/dump-scene\n", path, what, at);
    std::exit(2);
  }
  void need(size_t bytes) const { if (at + bytes > data.size()) bad("truncated"); }
  void tag(const char* name) {
    need(4);
    if (std::memcmp(&data[at], name, 4) != 0) bad(name);
    at += 4;
  }
  int32_t i32() { need(4); int32_t v; std::memcpy(&v, &data[at], 4); at += 4; return v; }
  bool flag() { return i32() != 0; }
  double f64() { need(8); double v; std::memcpy(&v, &data[at], 8); at += 8; return v; }
  int count(int limit = 50000000) { const int32_t n = i32(); if (n < 0 || n > limit) bad("count"); return n; }
  std::u16string str() {
    const int length = count();
    need(2 * static_cast<size_t>(length));
    std::u16string text(static_cast<size_t>(length), u'\0');
    for (int i = 0; i < length; i++) { uint16_t unit; std::memcpy(&unit, &data[at + 2 * i], 2); text[i] = static_cast<char16_t>(unit); }
    at += 2 * static_cast<size_t>(length);
    return text;
  }
  Vec3 vec3() { Vec3 v; v.x = f64(); v.y = f64(); v.z = f64(); return v; }
  void f64s(std::vector<double>& out, int n) { out.resize(n); for (int i = 0; i < n; i++) out[i] = f64(); }
};

std::string ascii(const std::u16string& text) {
  std::string out;
  for (char16_t unit : text) out.push_back(unit < 128 ? static_cast<char>(unit) : '?');
  return out;
}

void readEdges(Reader& r, std::vector<RouteEdge>& edges) {
  const int n = r.count(100000);
  edges.resize(n);
  for (RouteEdge& edge : edges) {
    for (int t = 0; t < 2; t++) for (int p = 0; p < 3; p++) edge.gate.triangles[t][p] = r.vec3();
    edge.gate.normal = r.vec3();
    edge.gate.final = r.flag();
    edge.section = r.i32();
  }
}

/** Position or scale keys of a node animation (three values a key), or quaternion keys (four). */
void readChannel(Reader& r, PrsChannel& channel, int width) {
  channel.width = width;
  channel.type = r.i32();
  const int keys = r.count(10000000);
  if (keys == 0) r.bad("animation channel without keys");
  r.f64s(channel.times, keys);
  r.f64s(channel.values, keys * width);
}

void readObstacles(Reader& r, std::vector<ObstacleModel>& obstacles) {
  obstacles.resize(r.count(1000000));
  for (ObstacleModel& model : obstacles) {
    model.velFactor = r.f64();
    model.pressMode = r.i32();
    if (model.pressMode < 0 || model.pressMode > 2) r.bad("obstacle press mode");
    model.tracks.resize(r.count(1000000));
    for (PrsTrack& track : model.tracks) {
      track.phaseWord = r.f64(); track.frequency = r.f64(); track.cycleMode = r.f64();
      auto vec3Channel = [&r](PrsChannel& channel) {
        channel.present = r.flag();
        if (!channel.present) return;
        readChannel(r, channel, 3);
        if (channel.type != 0 && channel.type != 1 && channel.type != 3) r.bad("animation key type");
        channel.rangeStart = r.f64(); channel.rangeStop = r.f64();
      };
      vec3Channel(track.position);
      track.rotationKind = r.i32();
      if (track.rotationKind == 2) {
        track.quaternion.present = true;
        readChannel(r, track.quaternion, 4);
      } else if (track.rotationKind == 3) {
        for (PrsScalarChannel& axis : track.axes) {
          axis.type = r.i32();
          if (axis.type != 0 && axis.type != 3) r.bad("rotation axis key type");
          const int keys = r.count(10000000);
          if (keys == 0) r.bad("rotation axis without keys");
          r.f64s(axis.times, keys); r.f64s(axis.values, keys); r.f64s(axis.incoming, keys); r.f64s(axis.outgoing, keys);
        }
      } else if (track.rotationKind != 0) r.bad("rotation kind");
      if (track.rotationKind != 0) { track.rotationStart = r.f64(); track.rotationStop = r.f64(); }
      vec3Channel(track.scale);
    }
    const int tracks = static_cast<int>(model.tracks.size());
    model.nodes.resize(r.count(10000000));
    if (model.nodes.empty()) r.bad("obstacle without nodes");
    for (size_t index = 0; index < model.nodes.size(); index++) {
      ObstacleNode& node = model.nodes[index];
      node.parent = r.i32();
      node.prs = r.i32();
      if (node.parent < -1 || node.parent >= static_cast<int>(index)) r.bad("obstacle node parent");
      if (node.prs < -1 || node.prs >= tracks) r.bad("obstacle node animation");
      for (double& value : node.position) value = r.f64();
      for (double& value : node.scale) value = r.f64();
      for (int row = 0; row < 3; row++) for (int column = 0; column < 3; column++) node.basis[row][column] = r.f64();
    }
    model.bindings.resize(r.count(50000000));
    if (model.bindings.empty()) r.bad("obstacle without triangles");
    for (ObstacleBinding& binding : model.bindings) {
      binding.state = r.i32(); binding.node = r.i32();
      for (double& value : binding.a) value = r.f64();
      for (double& value : binding.b) value = r.f64();
      for (double& value : binding.c) value = r.f64();
    }
  }
  const int count = static_cast<int>(obstacles.size());
  for (const ObstacleModel& model : obstacles) {
    for (const ObstacleBinding& binding : model.bindings) {
      if (binding.state < 0 || binding.state >= count) r.bad("obstacle triangle owner");
      if (binding.node < 0 || binding.node >= static_cast<int>(obstacles[binding.state].nodes.size())) r.bad("obstacle triangle node");
    }
  }
}

void readStart(Reader& r, StartPoint& start) { start.section = r.i32(); start.position = r.vec3(); start.forward = r.vec3(); }

}  // namespace

void loadScene(const char* path, Scene& scene) {
  Reader r;
  r.path = path;
  std::FILE* file = std::fopen(path, "rb");
  if (!file) { std::fprintf(stderr, "kart-native: cannot open scene file %s\n", path); std::exit(2); }
  std::fseek(file, 0, SEEK_END);
  const long size = std::ftell(file);
  std::fseek(file, 0, SEEK_SET);
  r.data.resize(size > 0 ? static_cast<size_t>(size) : 0);
  if (size > 0 && std::fread(r.data.data(), 1, static_cast<size_t>(size), file) != static_cast<size_t>(size)) r.bad("read");
  std::fclose(file);

  r.tag("KNS1");
  if (r.i32() != kSceneVersion) r.bad("version");

  r.tag("META");
  scene.trackId = r.str();
  scene.laps = r.f64();
  scene.tickMs = r.f64();
  scene.booster = r.flag();
  scene.speedGrade = r.f64();
  scene.kartItemId = r.f64();
  scene.startObstaclePhaseMs = r.f64();

  r.tag("VEHI");
  {
    std::unordered_map<std::string, double*> fields;
#define X(name) fields[#name] = &scene.tuning.name;
    KART_TUNING_FIELDS(X)
#undef X
    const int n = r.count(10000);
    for (int i = 0; i < n; i++) {
      const std::string name = ascii(r.str());
      const double value = r.f64();
      auto found = fields.find(name);
      if (found != fields.end()) *found->second = value;
    }
  }
  scene.rawHalfWidth = r.f64(); scene.rawHalfLength = r.f64();
  scene.scaleX = r.f64(); scene.scaleY = r.f64(); scene.rawHeight = r.f64();
  scene.teamBooster = r.flag(); scene.teamBoosterDirect = r.flag();

  r.tag("VISU");
  scene.autoChargeLowSpeed = r.f64();
  scene.isTransformAutoCharge = r.flag();
  scene.transformTime = r.f64();
  for (double& clip : scene.clipMs) clip = std::nan("");
  {
    const int n = r.count(64);
    for (int i = 0; i < n; i++) {
      const int state = r.i32();
      const double ms = r.f64();
      if (state < 0 || state >= 8) r.bad("clip state");
      scene.clipMs[state] = ms;
    }
  }

  r.tag("DESC");
  {
    const int n = r.count(1000000);
    scene.descriptors.resize(n);
    for (int i = 0; i < n; i++) {
      RoadDesc& d = scene.descriptors[i];
      d.id = i;
      d.hasSurface = r.flag(); d.surface = r.str();
      d.hasRail = r.flag(); d.rail = r.str();
    }
  }

  r.tag("TRIS");
  {
    const int n = r.count();
    if (n == 0) r.bad("no collision triangles");
    scene.triangles.resize(n);
    for (Triangle& t : scene.triangles) {
      t.a = r.vec3(); t.b = r.vec3(); t.c = r.vec3(); t.normal = r.vec3(); t.auxiliaryDirection = r.vec3();
      const int descriptor = r.i32();
      if (descriptor >= static_cast<int>(scene.descriptors.size())) r.bad("descriptor index");
      t.roadDescriptor = descriptor < 0 ? nullptr : &scene.descriptors[descriptor];
      t.minX = r.f64(); t.maxX = r.f64(); t.minZ = r.f64(); t.maxZ = r.f64(); t.minY = r.f64(); t.maxY = r.f64();
      t.ab = vec(f32(t.b.x - t.a.x), f32(t.b.y - t.a.y), f32(t.b.z - t.a.z));
      t.ac = vec(f32(t.c.x - t.a.x), f32(t.c.y - t.a.y), f32(t.c.z - t.a.z));
    }
    scene.rayStamp.assign(n, 0u);
    scene.obbStamp.assign(n, 0u);
  }

  r.tag("CELL");
  {
    struct Cell { int x, y; double minY, maxY; std::vector<int> occupants; };
    const int n = r.count();
    std::vector<Cell> cells(n);
    int x0 = std::numeric_limits<int>::max(), y0 = x0, x1 = std::numeric_limits<int>::min(), y1 = x1;
    const int triangleCount = static_cast<int>(scene.triangles.size());
    for (Cell& cell : cells) {
      cell.x = r.i32(); cell.y = r.i32(); cell.minY = r.f64(); cell.maxY = r.f64();
      const int occupants = r.count();
      cell.occupants.resize(occupants);
      for (int& index : cell.occupants) { index = r.i32(); if (index < 0 || index >= triangleCount) r.bad("cell occupant"); }
      if (cell.x < x0) x0 = cell.x;
      if (cell.y < y0) y0 = cell.y;
      if (cell.x > x1) x1 = cell.x;
      if (cell.y > y1) y1 = cell.y;
    }
    if (n == 0) r.bad("no cells");
    const long long width = static_cast<long long>(x1) - x0 + 1, height = static_cast<long long>(y1) - y0 + 1;
    if (width * height > 200000000LL) r.bad("cell grid too large");
    scene.gridX0 = x0; scene.gridY0 = y0; scene.gridWidth = static_cast<int>(width); scene.gridHeight = static_cast<int>(height);
    const size_t total = static_cast<size_t>(width * height);
    // An empty cell never passes the height test: its range is inverted.
    scene.cellMinY.assign(total, std::numeric_limits<double>::infinity());
    scene.cellMaxY.assign(total, -std::numeric_limits<double>::infinity());
    scene.cellStart.assign(total + 1, 0);
    scene.floorStart.assign(total + 1, 0);
    auto isWall = [&scene](int index) { return js::abs(scene.triangles[index].normal.y) < 0.6499999761581421; };
    for (const Cell& cell : cells) {
      const size_t at = static_cast<size_t>(cell.y - y0) * static_cast<size_t>(width) + static_cast<size_t>(cell.x - x0);
      scene.cellStart[at + 1] = static_cast<int>(cell.occupants.size());
      int floors = 0;
      for (int index : cell.occupants) if (!isWall(index)) floors++;
      scene.floorStart[at + 1] = floors;
      scene.cellMinY[at] = cell.minY;
      scene.cellMaxY[at] = cell.maxY;
    }
    for (size_t i = 1; i <= total; i++) {
      scene.cellStart[i] += scene.cellStart[i - 1];
      scene.floorStart[i] += scene.floorStart[i - 1];
    }
    scene.cellItems.resize(static_cast<size_t>(scene.cellStart[total]));
    scene.floorItems.resize(static_cast<size_t>(scene.floorStart[total]));
    for (const Cell& cell : cells) {
      const size_t at = static_cast<size_t>(cell.y - y0) * static_cast<size_t>(width) + static_cast<size_t>(cell.x - x0);
      int item = scene.cellStart[at], floor = scene.floorStart[at];
      for (int index : cell.occupants) {
        scene.cellItems[item++] = index;
        if (!isWall(index)) scene.floorItems[floor++] = index;
      }
    }
  }

  r.tag("SECT");
  {
    const int n = r.count(1000000);
    if (n == 0) r.bad("no route sections");
    scene.sections.resize(n);
    for (RouteSection& section : scene.sections) {
      section.length = r.f64();
      section.surface = r.str();
      const int kind = r.i32();
      section.kind = kind == 1 ? SurfaceKind::Rail : kind == 2 ? SurfaceKind::RailRain : kind == 3 ? SurfaceKind::Unclosed : SurfaceKind::Other;
      section.surfaceIncludesRail = section.surface.find(u"rail") != std::u16string::npos;
      const int frames = r.count(1000000);
      section.frames.resize(frames);
      for (RouteFrame& frame : section.frames) { frame.position = r.vec3(); frame.forward = r.vec3(); frame.up = r.vec3(); }
      readEdges(r, section.outgoing);
      readEdges(r, section.incoming);
    }
    for (const RouteSection& section : scene.sections) {
      for (const RouteEdge& edge : section.outgoing) if (edge.section < 0 || edge.section >= n) r.bad("edge target");
      for (const RouteEdge& edge : section.incoming) if (edge.section < 0 || edge.section >= n) r.bad("edge target");
    }
  }

  r.tag("WRLD");
  {
    const int n = static_cast<int>(scene.sections.size());
    scene.firstSection = r.i32(); scene.lastSection = r.i32();
    if (scene.firstSection < 0 || scene.firstSection >= n || scene.lastSection < 0 || scene.lastSection >= n) r.bad("first/last section");
    scene.hasLapTarget = r.flag(); scene.lapTarget = r.f64();
    scene.start.position = r.vec3(); scene.start.forward = r.vec3(); scene.start.up = r.vec3();
    scene.hasRailCaptureDistance = r.flag(); scene.railCaptureDistanceValue = r.f64();
    scene.hasRailConfig = r.flag();
    auto readRail = [&r](RailConfig& config) {
      config.minVelocity = r.f64(); config.maxVelocity = r.f64(); config.accelFactor = r.f64();
      config.resistFactor = r.f64(); config.gravityFactor = r.f64();
    };
    const int records = r.count(100000);
    scene.railRecords.resize(records);
    for (RailRecord& record : scene.railRecords) { record.hasId = r.flag(); record.id = r.str(); readRail(record.config); }
    if (scene.hasRailConfig) readRail(scene.railDefault);
  }

  r.tag("OBST");
  readObstacles(r, scene.obstacles);

  r.tag("INFO");
  {
    TrackInfo& info = scene.info;
    const int n = r.count(1000000);
    if (n != static_cast<int>(scene.sections.size())) r.bad("track info size");
    info.gateIn.resize(n); info.gateOut.resize(n);
    for (Gate& gate : info.gateIn) { gate.c = r.vec3(); gate.n = r.vec3(); }
    for (Gate& gate : info.gateOut) { gate.c = r.vec3(); gate.n = r.vec3(); }
    info.next.resize(n);
    for (int& next : info.next) { next = r.i32(); if (next < 0 || next >= n) r.bad("next section"); }
    r.f64s(info.chord, n);
    info.lapLength = r.f64();
    info.hasSectionDistance = r.flag();
    if (info.hasSectionDistance) r.f64s(info.sectionDistance, n);
    info.hasLapDistance = r.flag(); info.lapDistance = r.f64();
    info.starts.resize(r.count(1000000));
    for (StartPoint& start : info.starts) readStart(r, start);
    r.f64s(info.finishRegular, n); r.f64s(info.finishFinal, n); info.finishFirst = r.i32();
    if (info.finishFirst < 0 || info.finishFirst >= n) r.bad("finish first section");
    info.shortcutForks.resize(r.count(1000000));
    for (BranchFork& fork : info.shortcutForks) { fork.section = r.i32(); fork.preferred = r.i32(); }
    info.shortcutStarts.resize(r.count(1000000));
    for (StartPoint& start : info.shortcutStarts) readStart(r, start);
    info.hasJumpHint = r.flag();
    if (info.hasJumpHint) r.f64s(info.jumpHint, n);
    info.hasBranchProgress = r.flag();
    if (info.hasBranchProgress) {
      r.f64s(info.branchMetres, n);
      info.branchExits.resize(n);
      for (std::vector<int>& exits : info.branchExits) { exits.resize(r.count(100000)); for (int& exit : exits) exit = r.i32(); }
    }
  }

  r.tag("KSVR");
  scene.ksv.present = r.flag();
  if (scene.ksv.present) {
    KsvReference& ksv = scene.ksv;
    ksv.track = r.str(); ksv.timeMs = r.f64(); ksv.finishProgress = r.f64(); ksv.finishSpeed = r.f64();
    const int samples = r.count();
    r.f64s(ksv.times, samples); r.f64s(ksv.progress, samples);
    const int line = r.count();
    r.f64s(ksv.lineProgress, line); r.f64s(ksv.lineX, line); r.f64s(ksv.lineZ, line);
    ksv.starts.resize(r.count());
    for (KsvStart& s : ksv.starts) {
      s.progress = r.f64(); s.x = r.f64(); s.y = r.f64(); s.z = r.f64(); s.fx = r.f64(); s.fz = r.f64();
      s.speed = r.f64(); s.section = static_cast<int>(r.f64()); s.lap = r.f64();
    }
    const int gaps = r.count();
    ksv.gapLo.resize(gaps); ksv.gapHi.resize(gaps);
    for (int i = 0; i < gaps; i++) { ksv.gapLo[i] = r.f64(); ksv.gapHi[i] = r.f64(); }
  }

  r.tag("SUPP");
  scene.supported = r.flag();
  scene.unsupportedReason = ascii(r.str());
  r.tag("END!");
}

}  // namespace kart
