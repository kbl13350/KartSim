// Reads the scene file written by tools/dump-scene.ts and tools/dump-track.ts. They must change together (SCENE_VERSION).
#include "track.h"

#include <cstdio>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <unordered_map>

namespace kart {

namespace {

constexpr int kSceneVersion = 2;

struct Reader {
  std::vector<unsigned char> data;
  size_t at = 0;
  const char* path = "";

  [[noreturn]] void bad(const char* what) const {
    throw std::runtime_error("scene file " + std::string(path) + " is not readable (" + what + " at byte " + std::to_string(at) + "); write it again with tools/dump-scene");
  }
  void need(size_t bytes) const { if (at + bytes > data.size()) bad("truncated"); }
  void tag(const char* name) {
    need(4);
    if (std::memcmp(&data[at], name, 4) != 0) bad(name);
    at += 4;
  }
  bool peek(const char* name) const { need(4); return std::memcmp(&data[at], name, 4) == 0; }
  int32_t i32() { need(4); int32_t v; std::memcpy(&v, &data[at], 4); at += 4; return v; }
  bool flag() { return i32() != 0; }
  double f64() { need(8); double v; std::memcpy(&v, &data[at], 8); at += 8; return v; }
  /** How many things follow, each of at least so many bytes: a damaged file gets no memory for more than it can hold. */
  int count(size_t bytes) { const int32_t n = i32(); if (n < 0 || static_cast<size_t>(n) > (data.size() - at) / bytes) bad("count"); return n; }
  std::u16string str() {
    const int length = count(2);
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
  const int n = r.count(176);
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
  const int keys = r.count(8 + 8 * static_cast<size_t>(width));
  if (keys == 0) r.bad("animation channel without keys");
  r.f64s(channel.times, keys);
  r.f64s(channel.values, keys * width);
}

void readPrs(Reader& r, PrsTrack& track) {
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
      const int keys = r.count(32);
      if (keys == 0) r.bad("rotation axis without keys");
      r.f64s(axis.times, keys); r.f64s(axis.values, keys); r.f64s(axis.incoming, keys); r.f64s(axis.outgoing, keys);
    }
  } else if (track.rotationKind != 0) r.bad("rotation kind");
  if (track.rotationKind != 0) { track.rotationStart = r.f64(); track.rotationStop = r.f64(); }
  vec3Channel(track.scale);
}

/** A node tree: its animations, then its nodes, parents first. */
void readTree(Reader& r, std::vector<PrsTrack>& tracks, std::vector<ObstacleNode>& nodes) {
  tracks.resize(r.count(36));
  for (PrsTrack& track : tracks) readPrs(r, track);
  const int count = static_cast<int>(tracks.size());
  nodes.resize(r.count(128));
  for (size_t index = 0; index < nodes.size(); index++) {
    ObstacleNode& node = nodes[index];
    node.parent = r.i32();
    node.prs = r.i32();
    if (node.parent < -1 || node.parent >= static_cast<int>(index)) r.bad("node parent");
    if (node.prs < -1 || node.prs >= count) r.bad("node animation");
    for (double& value : node.position) value = r.f64();
    for (double& value : node.scale) value = r.f64();
    for (int row = 0; row < 3; row++) for (int column = 0; column < 3; column++) node.basis[row][column] = r.f64();
  }
}

void readObstacles(Reader& r, std::vector<ObstacleModel>& obstacles) {
  obstacles.resize(r.count(24));
  for (ObstacleModel& model : obstacles) {
    model.velFactor = r.f64();
    model.pressMode = r.i32();
    if (model.pressMode < 0 || model.pressMode > 2) r.bad("obstacle press mode");
    readTree(r, model.tracks, model.nodes);
    if (model.nodes.empty()) r.bad("obstacle without nodes");
    // One without triangles stops nobody, but near the kart it still takes one of the eight places.
    model.bindings.resize(r.count(80));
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

/** The blocks a track has only when it needs them, always in this order; a file without them is an older or a simpler one. */
void readTrackBlocks(Reader& r, Scene& scene) {
  auto node = [&r, &scene]() {
    const int index = r.i32();
    if (index < 0 || index >= static_cast<int>(scene.motion.nodes.size())) r.bad("node of the motion tree");
    return index;
  };
  auto corners = [&r](double local[3][3]) { for (int p = 0; p < 3; p++) for (int i = 0; i < 3; i++) local[p][i] = r.f64(); };

  if (r.peek("TREE")) {
    r.tag("TREE");
    readTree(r, scene.motion.tracks, scene.motion.nodes);
  }
  if (r.peek("MOVE")) {
    r.tag("MOVE");
    scene.movingRoads.resize(r.count(200));
    for (MovingRoadTriangle& t : scene.movingRoads) {
      t.node = node();
      corners(t.local);
      t.a = r.vec3(); t.b = r.vec3(); t.c = r.vec3(); t.normal = r.vec3(); t.auxiliaryDirection = r.vec3();
      const int descriptor = r.i32();
      if (descriptor < -1 || descriptor >= static_cast<int>(scene.descriptors.size())) r.bad("moving road descriptor");
      t.roadDescriptor = descriptor < 0 ? nullptr : &scene.descriptors[descriptor];
    }
  }
  if (r.peek("EVNT")) {
    r.tag("EVNT");
    scene.events.resize(r.count(76));
    for (EventModel& event : scene.events) {
      event.root = node();
      event.triangles.resize(r.count(76));
      for (EventTriangleModel& triangle : event.triangles) { triangle.node = node(); corners(triangle.local); }
      event.points.resize(r.count(28));
      for (EventPointModel& point : event.points) { point.node = node(); for (double& value : point.local) value = r.f64(); }
      event.hasScalePercent = r.flag(); event.scalePercent = r.f64();
      event.hasGravity = r.flag(); event.gravity = r.f64();
      event.hasEffect = r.flag(); event.effectTickMs = r.f64();
      event.rearmAnchorInitial = r.f64();
      event.effectModel = r.str(); event.soundName = r.str();
      event.soundType = r.i32(); event.soundDistance = r.f64();
    }
  }
  if (r.peek("WARP")) {
    r.tag("WARP");
    scene.hasWarp = true;
    scene.warp.inFairy = r.flag(); scene.warp.outFairy = r.flag();
    scene.warp.outTime = r.f64(); scene.warp.outFovAdjust = r.f64(); scene.warp.outFovBase = r.f64();
  }
  if (r.peek("TRAP")) {
    r.tag("TRAP");
    TrapField& field = scene.trapField;
    field.cooldownMs = r.f64(); field.trapMs = r.f64(); field.escapeImmunityMs = r.f64(); field.knockbackMs = r.f64();
    field.traps.resize(r.count(40));
    for (TrapModel& trap : field.traps) {
      trap.node = node();
      trap.kind = r.i32();
      if (trap.kind < 0 || trap.kind > 1) r.bad("trap kind");
      trap.radius = r.f64(); trap.position = r.vec3();
    }
  }
  if (r.peek("LOOK")) {
    r.tag("LOOK");
    if (r.count(16) != static_cast<int>(scene.descriptors.size())) r.bad("look count");
    scene.looks.resize(scene.descriptors.size());
    for (RoadLook& look : scene.looks) { look.sound = r.str(); look.dust = r.str(); look.dustVelocity = r.f64(); }
  }
  if (r.peek("BNDS")) {
    r.tag("BNDS");
    for (double& value : scene.sceneTurn) value = r.f64();
    for (ObstacleModel& obstacle : scene.obstacles) {
      obstacle.bounds.resize(obstacle.nodes.size());
      for (ObstacleNodeBounds& bounds : obstacle.bounds) {
        bounds.traversal = r.i32();
        if (bounds.traversal < 0 || bounds.traversal > 3) r.bad("obstacle bounds mode");
        bounds.enabled = r.i32() != 0;
        for (double& value : bounds.low) value = r.f64();
        for (double& value : bounds.high) value = r.f64();
      }
      for (size_t index = obstacle.nodes.size(); index-- > 0;) {
        const int parent = obstacle.nodes[index].parent;
        if (parent < 0) continue;
        ObstacleNodeBounds& above = obstacle.bounds[static_cast<size_t>(parent)];
        obstacle.bounds[index].nextSibling = above.firstChild;
        above.firstChild = static_cast<int>(index);
      }
    }
  }
  if (r.peek("FACO")) {
    r.tag("FACO");
    for (int left = r.count(12); left > 0; left--) {
      const int owner = r.i32(), index = r.i32();
      if (owner < 0 || owner >= static_cast<int>(scene.obstacles.size())) r.bad("obstacle that turns to the camera");
      ObstacleModel& obstacle = scene.obstacles[static_cast<size_t>(owner)];
      if (index < 0 || index >= static_cast<int>(obstacle.nodes.size()) || obstacle.bounds.empty()) r.bad("obstacle node that turns to the camera");
      if (r.i32() != 4) r.bad("orientation mode of a node that turns to the camera");
      obstacle.faces.resize(obstacle.nodes.size(), 0);
      obstacle.faces[static_cast<size_t>(index)] = 1;
    }
  }
  if (r.peek("FACE")) {
    r.tag("FACE");
    scene.motion.facing.resize(r.count(8));
    for (int& index : scene.motion.facing) {
      index = node();
      if (r.i32() != 4) r.bad("orientation mode of a node that turns to the camera");
    }
  }
  if (r.peek("MFRM")) {
    r.tag("MFRM");
    scene.raceFrames.resize(r.count(80));
    for (Scene::RaceFrame& entry : scene.raceFrames) {
      entry.section = r.i32(); entry.frame = r.i32();
      if (entry.section < 0 || entry.section >= static_cast<int>(scene.sections.size())) r.bad("section of a race's frame");
      const std::vector<RouteFrame>& frames = scene.sections[static_cast<size_t>(entry.section)].frames;
      if (entry.frame < 0 || entry.frame >= static_cast<int>(frames.size())) r.bad("race's frame");
      entry.solo = frames[static_cast<size_t>(entry.frame)];
      entry.race.position = r.vec3(); entry.race.forward = r.vec3(); entry.race.up = r.vec3();
    }
  }
}

void readStart(Reader& r, StartPoint& start) { start.section = r.i32(); start.position = r.vec3(); start.forward = r.vec3(); }

/** What of the file belongs to the kart. */
void readKart(Reader& r, Scene& scene) {
  scene.kartItemId = r.f64();
  scene.startObstaclePhaseMs = r.f64();

  r.tag("VEHI");
  {
    std::unordered_map<std::string, double*> fields;
#define X(name) fields[#name] = &scene.tuning.name;
    KART_TUNING_FIELDS(X)
#undef X
    const int n = r.count(12);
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
    const int n = r.count(12);
    for (int i = 0; i < n; i++) {
      const int state = r.i32();
      const double ms = r.f64();
      if (state < 0 || state >= 8) r.bad("clip state");
      scene.clipMs[state] = ms;
    }
  }

  // Written only by newer dumps, and not known to older readers of this file: the kart in a multiplayer race.
  scene.remoteMass = scene.tuning.mass;
  scene.remoteHalfWidth = scene.rawHalfWidth;
  scene.remoteHalfLength = scene.rawHalfLength;
  if (r.peek("MULT")) {
    r.tag("MULT");
    scene.hasMultiplayer = true;
    const int n = r.count(12);
    for (int i = 0; i < n; i++) {
      const std::string name = ascii(r.str());
      const double value = r.f64();
      if (name == "remoteMass") scene.remoteMass = value;
      else if (name == "remoteHalfWidth") scene.remoteHalfWidth = value;
      else if (name == "remoteHalfLength") scene.remoteHalfLength = value;
      else if (name == "antiCollideBalance") scene.antiCollideBalance = value;
      else if (name == "chargeAntiCollideBalance") scene.chargeAntiCollideBalance = value;
      else if (name == "itemBoosterFactor") scene.itemBoosterFactor = value;
    }
  }
}

}  // namespace

void readSceneKart(const unsigned char* bytes, size_t size, Scene& scene) {
  Reader r;
  r.path = "of a kart";
  r.data.assign(bytes, bytes + size);
  readKart(r, scene);
}

static void readScene(Reader& r, Scene& scene);

void readScene(const char* path, Scene& scene) {
  Reader r;
  r.path = path;
  std::FILE* file = std::fopen(path, "rb");
  if (!file) throw std::runtime_error("cannot open scene file " + std::string(path));
  std::fseek(file, 0, SEEK_END);
  const long size = std::ftell(file);
  std::fseek(file, 0, SEEK_SET);
  r.data.resize(size > 0 ? static_cast<size_t>(size) : 0);
  const size_t got = std::fread(r.data.data(), 1, r.data.size(), file);
  std::fclose(file);
  if (got != r.data.size()) r.bad("read");
  readScene(r, scene);
}

void readScene(const unsigned char* bytes, size_t size, Scene& scene) {
  Reader r;
  r.path = "in memory";
  r.data.assign(bytes, bytes + size);
  readScene(r, scene);
}

static void readScene(Reader& r, Scene& scene) {
  r.tag("KNS1");
  if (r.i32() != kSceneVersion) r.bad("version");

  r.tag("META");
  scene.trackId = r.str();
  scene.laps = r.f64();
  scene.tickMs = r.f64();
  // Loops step by it. All tracks have 16.
  if (!(scene.tickMs >= 1 && scene.tickMs <= 1000) || scene.tickMs != js::trunc(scene.tickMs)) r.bad("length of a tick");
  scene.booster = r.flag();
  scene.speedGrade = r.f64();
  readKart(r, scene);

  r.tag("DESC");
  {
    const int n = r.count(16);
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
    const int n = r.count(172);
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
    const int n = r.count(28);
    std::vector<Cell> cells(n);
    int x0 = std::numeric_limits<int>::max(), y0 = x0, x1 = std::numeric_limits<int>::min(), y1 = x1;
    const int triangleCount = static_cast<int>(scene.triangles.size());
    for (Cell& cell : cells) {
      cell.x = r.i32(); cell.y = r.i32(); cell.minY = r.f64(); cell.maxY = r.f64();
      const int occupants = r.count(4);
      cell.occupants.resize(occupants);
      for (int& index : cell.occupants) { index = r.i32(); if (index < 0 || index >= triangleCount) r.bad("cell occupant"); }
      if (cell.x < x0) x0 = cell.x;
      if (cell.y < y0) y0 = cell.y;
      if (cell.x > x1) x1 = cell.x;
      if (cell.y > y1) y1 = cell.y;
    }
    if (n == 0) r.bad("no cells");
    const long long width = static_cast<long long>(x1) - x0 + 1, height = static_cast<long long>(y1) - y0 + 1;
    // The largest of all tracks (kartcity) has 825299. Two cells far apart must not be multiplied.
    if (width > (1LL << 24) / height) r.bad("cell grid too large");
    scene.gridX0 = x0; scene.gridY0 = y0; scene.gridWidth = static_cast<int>(width); scene.gridHeight = static_cast<int>(height);
    const size_t total = static_cast<size_t>(width * height);
    // An empty cell never passes the height test: its range is inverted.
    scene.cellMinY.assign(total, std::numeric_limits<double>::infinity());
    scene.cellMaxY.assign(total, -std::numeric_limits<double>::infinity());
    scene.cellStart.assign(total + 1, 0);
    scene.floorStart.assign(total + 1, 0);
    auto isWall = [&scene](int index) { return js::abs(scene.triangles[index].normal.y) < 0.6499999761581421; };
    std::vector<bool> taken(total);
    for (const Cell& cell : cells) {
      const size_t at = static_cast<size_t>(cell.y - y0) * static_cast<size_t>(width) + static_cast<size_t>(cell.x - x0);
      if (taken[at]) r.bad("two cells at one place");
      taken[at] = true;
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
    const int n = r.count(28);
    if (n == 0) r.bad("no route sections");
    scene.sections.resize(n);
    for (RouteSection& section : scene.sections) {
      section.length = r.f64();
      section.surface = r.str();
      const int kind = r.i32();
      section.kind = kind == 1 ? SurfaceKind::Rail : kind == 2 ? SurfaceKind::RailRain : kind == 3 ? SurfaceKind::Unclosed
        : kind == 4 ? SurfaceKind::WarpNext : SurfaceKind::Other;
      section.surfaceIncludesRail = section.surface.find(u"rail") != std::u16string::npos;
      const int frames = r.count(72);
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
    const int records = r.count(48);
    scene.railRecords.resize(records);
    for (RailRecord& record : scene.railRecords) { record.hasId = r.flag(); record.id = r.str(); readRail(record.config); }
    if (scene.hasRailConfig) readRail(scene.railDefault);
  }

  r.tag("OBST");
  readObstacles(r, scene.obstacles);
  readTrackBlocks(r, scene);

  r.tag("INFO");
  {
    TrackInfo& info = scene.info;
    const int n = r.count(100);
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
    info.starts.resize(r.count(52));
    for (StartPoint& start : info.starts) readStart(r, start);
    r.f64s(info.finishRegular, n); r.f64s(info.finishFinal, n); info.finishFirst = r.i32();
    if (info.finishFirst < 0 || info.finishFirst >= n) r.bad("finish first section");
    info.shortcutForks.resize(r.count(8));
    for (BranchFork& fork : info.shortcutForks) { fork.section = r.i32(); fork.preferred = r.i32(); }
    info.shortcutStarts.resize(r.count(52));
    for (StartPoint& start : info.shortcutStarts) readStart(r, start);
    info.hasJumpHint = r.flag();
    if (info.hasJumpHint) r.f64s(info.jumpHint, n);
    info.hasBranchProgress = r.flag();
    if (info.hasBranchProgress) {
      r.f64s(info.branchMetres, n);
      info.branchExits.resize(n);
      for (std::vector<int>& exits : info.branchExits) { exits.resize(r.count(4)); for (int& exit : exits) exit = r.i32(); }
    }
  }

  r.tag("KSVR");
  scene.ksv.present = r.flag();
  if (scene.ksv.present) {
    KsvReference& ksv = scene.ksv;
    ksv.track = r.str(); ksv.timeMs = r.f64(); ksv.finishProgress = r.f64(); ksv.finishSpeed = r.f64();
    const int samples = r.count(16);
    r.f64s(ksv.times, samples); r.f64s(ksv.progress, samples);
    const int line = r.count(24);
    r.f64s(ksv.lineProgress, line); r.f64s(ksv.lineX, line); r.f64s(ksv.lineZ, line);
    ksv.starts.resize(r.count(72));
    for (KsvStart& s : ksv.starts) {
      s.progress = r.f64(); s.x = r.f64(); s.y = r.f64(); s.z = r.f64(); s.fx = r.f64(); s.fz = r.f64();
      s.speed = r.f64(); s.section = static_cast<int>(r.f64()); s.lap = r.f64();
    }
    const int gaps = r.count(16);
    ksv.gapLo.resize(gaps); ksv.gapHi.resize(gaps);
    for (int i = 0; i < gaps; i++) { ksv.gapLo[i] = r.f64(); ksv.gapHi[i] = r.f64(); }
  }

  r.tag("SUPP");
  scene.supported = r.flag();
  scene.unsupportedReason = ascii(r.str());
  r.tag("END!");
}

void loadScene(const char* path, Scene& scene) {
  try { readScene(path, scene); }
  catch (const std::exception& error) { std::fprintf(stderr, "kart-native: %s\n", error.what()); std::exit(2); }
}

}  // namespace kart
