// The C++ side of tests/tracks/run.py: replays a script of tools/trace-track.ts or tools/trace-multi.ts and writes the
// same row of numbers after every tick (TRACE.md).   trace-track world|road|solo|formula|recorded|player|multi <scene.kns> <script> <out.bin>
// `multi` is tests/multi/trace_multi.cpp, through the plugin's C interface, with the columns `track` and `race` behind it.
namespace kart { struct LocalRace; }
namespace kart { struct LocalRace; struct WorldMotion; }
static void trackAndRace(const kart::LocalRace& race);
static void shownRace(void* race, double nowMs);
static void placeKart(kart::LocalRace& race, const char* line);
static void turnCamera(kart::WorldMotion& motion, const char* line);
#define KC_TRACKS 1
#define main traceMulti
#include "../multi/trace_multi.cpp"
#undef main
#include "../../src/motion.h"
#include "../../src/solo.h"

namespace {

void putHash(const Digest& digest) { put(digest.a); put(digest.b); }
void putNoHash() { put(0); put(0); }
void mix(Digest& digest, const std::u16string& text) { digest.mix(static_cast<double>(text.size())); for (char16_t unit : text) digest.mix(unit); }
void mix(Digest& digest, const RoadDesc* road) {
  static const std::u16string none;
  mix(digest, road && road->hasSurface ? road->surface : none);
  mix(digest, road && road->hasRail ? road->rail : none);
}
template <typename T> void corners(Digest& digest, const T& triangle) { digest.mix(triangle.a); digest.mix(triangle.b); digest.mix(triangle.c); }

// ---------------------------------------------------------------- the groups of columns, in the order of tools/web-race.ts

void traceTrack(const Scene& scene, const WorldMotion& motion, const HazardTraps& traps, bool withKart) {
  Digest roads, held, active;
  for (const MovingTrackSurface::Triangle& triangle : motion.roads.triangles) { corners(roads, triangle); roads.mix(triangle.normal); roads.mix(triangle.surfaceVelocity); }
  put(static_cast<double>(motion.roads.triangles.size())); putHash(roads); put(motion.roads.lastUpdateMs);
  double count, hashA, hashB;
  motion.obstacles.digest(&count, &hashA, &hashB);
  put(count); put(hashA); put(hashB);
  put(motion.obstacles.surface ? static_cast<double>(motion.obstacles.surface->triangles.size()) : 0);
  // A race without traps has none here; a scene without a kart shows where they are.
  for (const HazardTraps::Entry& entry : traps.entries) {
    held.mix(entry.position);
    if (withKart) { held.mix(entry.inside); held.mix(entry.triggered); held.mix(entry.triggeredAt); }
  }
  put(static_cast<double>(traps.entries.size())); putHash(held);
  for (int index : motion.events.active) active.mix(index);
  put(static_cast<double>(motion.events.active.size())); putHash(active);
  for (const TrackEvents::State& state : motion.events.states) {
    Digest shape;
    put(state.armed); put(state.anchor); put(state.residue); put(state.lastUpdateMs); put(state.center); put(state.radius);
    if (state.placed) for (const TrackEvents::Triangle& triangle : state.triangles) corners(shape, triangle);
    putHash(shape);
    put(state.effectTimesMs.empty() ? -1 : state.effectTimesMs.back()); put(static_cast<double>(state.effectTimesMs.size()));
  }
  (void)scene;
}

void traceKart(const LocalRace& race) {
  const Vehicle& v = race.v;
  const Runtime& rt = v.runtime;
  const State& st = v.state;
  put(v.body.position); put(v.body.linearVelocity); put(v.body.angularVelocity);
  put(v.body.right); put(v.body.forward); put(v.body.up);
  putList(rt.numbers(), kRuntimeNumbers); putList(rt.flags(), kRuntimeFlags);
  put(rt.gravity); put(rt.specialNormal); put(rt.visualScaleA);
  put(rt.eventScalePrimary); put(rt.eventScaleTarget); put(rt.eventScaleStart);
  put(rt.speedSlotCount);
  for (int i = 0; i < 3; i++) { put(i < rt.speedSlotCount ? rt.speedSlots[i] : -9); put(i < rt.speedSlotCount && rt.speedSlotDisabled[i]); }
  putList(v.wheels.compression, 4); putList(v.wheels.compressionDelta, 4); putList(v.wheels.hit, 4); put(v.wheels.grounded);
  put(v.wheels.averageNormal); put(v.wheels.obstacleRayHit);
  put(st.boostGauge); put(st.nitro); put(st.boostTime); put(st.drifting); put(st.driftDirection); put(st.driftTime);
  put(st.forwardSpeed); put(st.lateralSpeed); put(st.yawRate); put(st.steering); put(st.slipAngle); put(st.heading); put(st.trackProgress);
  put(st.visualScale);
  put(v.scratch.force); put(v.scratch.torque); put(rt.stagedExternalForce); put(rt.stagedExternalTorque);
  put(rt.teamGaugeQueueLength); put(rt.teamGaugeQueueLength > 0 ? rt.teamGaugeQueue[0] : 0);
  put(rt.automaticResetInteractionActive);
  put(v.clock.lastMs); put(v.clock.rhythmTick);
  const RouteState& route = race.track.route;
  put(route.section); put(route.lap); put(route.localDistance); put(route.completedDistance); put(route.distance);
  put(race.animation.state);
  const DrivingInput input = race.acc.snapshot();
  put(input.forward); put(input.reverse); put(input.steer); put(input.rawSteer); put(input.steeringInverted);
  put(input.rawDriftHeld); put(input.derivedDriftHeld); put(input.actionMarkerWord);
}

/** `brief`: without the columns that tests/multi has already. */
void traceRace(const LocalRace& race, bool brief) {
  const Vehicle& v = race.v;
  put(v.wheels.surfaceVelocity);
  if (v.wheels.roadDescriptor) { Digest surface; mix(surface, v.wheels.roadDescriptor); putHash(surface); } else putNoHash();
  const WarpNext& warp = race.warp;
  put(warp.phase); put(warp.startMs); put(warp.fairyFovFactor); put(warp.cameraResetPending); put(warp.finishNotified);
  put(race.warpLandingPending); put(race.teleports);
  if (!brief) {
    put(race.reset.phase); put(race.reset.startMs); put(race.lowSpeedResetStartedAt); put(race.resets);
    put(race.timedLap); put(race.bestLapMs); put(race.lapStartedAtMs);
  }
  const TrackEvents& events = race.motion.events;
  put(events.hits); put(events.last); put(events.lastEffect); put(events.effectAtMs);
  put(race.traps.hits); put(race.traps.last);
  if (brief) return;
  // The web makes the effects of a speed race's kart only on a track with traps.
  const bool made = v.itemEffects != nullptr;
  const ItemEffects none(const_cast<Vehicle&>(v));
  const ItemEffects& effects = made ? race.effects : none;
  put(effects.clockMs); put(effects.escapeShieldEndMs); put(effects.appliedDriveScale); put(effects.appliedDragScale);
  put(made && effects.immune()); put(made && effects.holdsBody());
  for (ItemEffectKind kind : { ItemEffectKind::Trap, ItemEffectKind::Knockback })
    put(effects.has(kind) ? js::max(1, std::ceil(effects.remainingMs(kind))) : 0);
}

// ---------------------------------------------------------------- the scripts

std::FILE* opened(const char* path, const char* mode) {
  std::FILE* file = std::fopen(path, mode);
  if (!file) { std::fprintf(stderr, "cannot open %s\n", path); std::exit(2); }
  return file;
}

struct Out {
  std::FILE* file;
  size_t width = 0, rows = 0;
  void write() {
    if (rows && row.size() != width) { std::fprintf(stderr, "rows differ in length\n"); std::exit(3); }
    width = row.size(); rows++;
    std::fwrite(row.data(), sizeof(double), width, file);
  }
};

/** The still camera of a new race, then the script's; a frame is drawn with its own, after the tick. */
std::string camera;

Vec3 point(Line& line) { const double x = line.number(), y = line.number(), z = line.number(); return vec(x, y, z); }

/** What stands still, as tools/trace-road.ts reckons it up: the route, the course and the static road. */
struct Still {
  Digest sections, course, road;
  explicit Still(const Scene& scene) {
    for (const RouteSection& section : scene.sections) {
      sections.mix(section.length); mix(sections, section.surface); sections.mix(static_cast<int>(section.kind)); sections.mix(static_cast<double>(section.frames.size()));
      for (const RouteFrame& frame : section.frames) { sections.mix(frame.position); sections.mix(frame.forward); sections.mix(frame.up); }
      for (const std::vector<RouteEdge>* edges : { &section.outgoing, &section.incoming }) {
        sections.mix(static_cast<double>(edges->size()));
        for (const RouteEdge& edge : *edges) {
          for (const auto& triangle : edge.gate.triangles) for (const Vec3& corner : triangle) sections.mix(corner);
          sections.mix(edge.gate.normal); sections.mix(edge.gate.final); sections.mix(edge.section);
        }
      }
    }
    course.mix(scene.firstSection); course.mix(scene.lastSection); course.mix(scene.lapTarget);
    course.mix(scene.start.position); course.mix(scene.start.forward); course.mix(scene.start.up);
    course.mix(scene.hasRailCaptureDistance ? scene.railCaptureDistanceValue : std::nan(""));
    const auto rail = [this](const RailConfig& config) {
      for (double value : { config.minVelocity, config.maxVelocity, config.accelFactor, config.resistFactor, config.gravityFactor }) course.mix(value);
    };
    course.mix(scene.hasRailConfig ? static_cast<double>(scene.railRecords.size()) : -1);
    for (const RailRecord& record : scene.railRecords) { mix(course, record.id); rail(record.config); }
    if (scene.hasRailConfig) rail(scene.railDefault);
    for (const Triangle& triangle : scene.triangles) { corners(road, triangle); road.mix(triangle.normal); road.mix(triangle.auxiliaryDirection); mix(road, triangle.roadDescriptor); }
  }
};

/** Mode `road`: one question to what stands still. */
void askRoad(const Scene& scene, Track& track, const ObstacleManager& obstacles, Vehicle& kart, char what, Line at) {
  RouteState& route = track.route;
  if (what == 'd') { static const Still still(scene); putHash(still.sections); putHash(still.course); putHash(still.road); return; }
  if (what == 'g') {
    route = RouteState(); track.hasRouteState = true;
    route.section = at.whole(); route.lap = at.whole(); route.completedDistance = route.distance = at.number();
    const Vec3 from = point(at), to = point(at);
    track.updateRoute(kart, from, to);
    put(route.section); put(route.lap); put(route.localDistance); put(route.completedDistance); put(route.distance);
    return;
  }
  if (what == 'a') { put(track.associateRoute(kart, point(at))); put(route.section); put(route.localDistance); put(route.distance); return; }
  const RouteSection& section = scene.sections[static_cast<size_t>(route.section = at.whole())];
  Digest digest;
  if (what == 's') {
    const double from = at.number(), ahead = at.number(), choice = at.whole();
    bool deadEnd = false;
    const RouteSample sample = sampleRouteOf(scene.sections, route.section, from, ahead, choice, &deadEnd);
    if (!deadEnd && sample.sampled) { digest.mix(sample.point); digest.mix(sample.direction); digest.mix(sample.up); }
    put(deadEnd ? -1 : sample.sampled);
  } else {
    const RouteFrame& first = section.frames[0];
    const Vec3 up = first.up, forward = first.forward;
    const Vec3 right = vec(up.y * forward.z - up.z * forward.y, up.z * forward.x - up.x * forward.z, up.x * forward.y - up.y * forward.x);
    const double ahead = f32(0.10000000149011612), aside = at.whole();
    const auto along = [&](double Vec3::*axis) { return f32(f32(first.position.*axis + f32(forward.*axis * ahead)) + f32(right.*axis * aside)); };
    const ResetPose clear = clearResetPose(track, obstacles, kart, section, { vec(along(&Vec3::x), along(&Vec3::y), along(&Vec3::z)), forward, up });
    digest.mix(clear.position); digest.mix(clear.forward); digest.mix(clear.up);
  }
  putHash(digest);
}

/** Modes `world` and `road`: the calls of the web's coordinator with a kart that is only a place; its questions are the script's. */
void playWorld(const Scene& scene, std::FILE* in, Out& out) {
  // Only its size counts here, for a reset's place.
  SoloRace kart(scene);
  Track track;
  track.scene = &scene;
  WorldMotion motion;
  motion.attach(scene, track);
  turnCamera(motion, nullptr);
  HazardTraps traps;
  std::vector<std::string> queries;
  double now = 0;
  Vec3 position;
  static char text[4096];
  while (std::fgets(text, sizeof(text), in)) {
    Line line = { text + 1 };
    switch (text[0]) {
      case 'Z': motion.reset(line.number()); traps.attach(scene.trapField); break;
      case 'T': now = line.number(); position = point(line); queries.clear(); break;
      case 'r': case 'b': case 'd': case 'g': case 'a': case 's': case 'c': queries.push_back(text); break;
      case 'O': camera = line.at; break;
      case '.': {
        row.clear();
        put(now);
        motion.beginTick(now);
        for (const std::string& query : queries) {
          Line at = { query.c_str() + 1 };
          if (query[0] == 'r') {
            const Vec3 from = point(at), move = point(at);
            const RayHit* hit = track.rayQuery(from, move, at.whole() != 0);
            put(hit ? hit->fraction : -1);
            put(!hit ? 0 : hit == &track.obstacleRayHit ? 3 : hit == &track.movingRayHit ? 2 : 1);
            if (!hit) { putNoHash(); continue; }
            Digest digest;
            digest.mix(hit->point); digest.mix(hit->normal); digest.mix(hit->auxiliaryDirection); digest.mix(hit->surfaceVelocity);
            mix(digest, hit->roadDescriptor);
            putHash(digest);
          } else if (query[0] != 'b') askRoad(scene, track, motion.obstacles, kart.v, query[0], at);
          else {
            ObbBox box;
            box.center = point(at);
            for (Vec3& axis : box.axes) axis = point(at);
            for (double& half : box.halfExtents) half = at.number();
            Digest road, obstacle, event;
            const std::vector<Track::ObbContact> roads = track.queryObbContacts(box);
            for (const Track::ObbContact& contact : roads) { road.mix(contact.point); road.mix(contact.normal); }
            put(static_cast<double>(roads.size())); putHash(road);
            const std::vector<ObstacleHit>& obstacles = track.queryObstacleObb(box);
            for (const ObstacleHit& hit : obstacles) { obstacle.mix(hit.normal); obstacle.mix(hit.motion); obstacle.mix(hit.velFactor); obstacle.mix(hit.pressMode); }
            put(static_cast<double>(obstacles.size())); putHash(obstacle);
            const std::vector<TrackEvent>& events = track.queryEventObb(box, now);
            for (const TrackEvent& hit : events) {
              event.mix(hit.hasScalePercent ? hit.scalePercent : std::nan("")); event.mix(hit.hasGravity ? hit.gravity : std::nan("")); event.mix(hit.effect);
            }
            put(static_cast<double>(events.size())); putHash(event);
          }
        }
        motion.afterKart(now, position);
        motion.pairWithKart(now, position);
        motion.commit();
        motion.renderTo(now);
        turnCamera(motion, camera.c_str());
        for (size_t index = 0; index < traps.entries.size(); index++) traps.follow(index, motion.nodeMatrix(scene.trapField.traps[index].node));
        traceTrack(scene, motion, traps, false);
        out.write();
        break;
      }
      default: std::fprintf(stderr, "unknown script line %s", text); std::exit(2);
    }
  }
}

/** The web's HUD goes with a warp and comes back when that ends; a restart in between leaves it away. */
struct Hud { bool warping = false, hidden = false; };

/** 极速方程, tools/trace-formula.ts row(). */
void formulaRow(Formula& formula) {
  const std::vector<Formula::Standing> rows = formula.standings();
  const auto place = [&](int id) { return static_cast<double>(std::find_if(rows.begin(), rows.end(), [&](const auto& row) { return row.id == id; }) - rows.begin()) + 1; };
  put(formula.time); put(formula.energy); put(formula.boosting()); put(formula.boostLeftMs()); put(formula.pit); put(formula.hits); put(place(0));
  put(static_cast<double>(std::count_if(rows.begin(), rows.end(), [](const auto& row) { return row.finishedMs != Formula::NONE; }))); put(formula.over());
  put(formula.draftId); put(formula.deadline);
  for (int index = 0; index < Formula::NPCS; index++) {
    const Formula::Sample at = formula.sample(index);
    put(formula.npcs[index].distance); put(at.speedKmh); put(at.boosting); put(at.stunned);
    Digest digest;
    digest.mix(at.pose.position); digest.mix(at.pose.right); digest.mix(at.pose.up); digest.mix(at.pose.forward);
    putHash(digest);
  }
  Digest table;
  for (size_t at = 0; at < rows.size(); at++) { table.mix(rows[at].id); table.mix(rows[at].distance); table.mix(rows[at].finishedMs); table.mix(rows[at].finishedMs == Formula::NONE ? 0 : 20 - static_cast<double>(at)); }
  putHash(table);
}

void soloRow(const Scene& scene, SoloRace& race, Hud& hud, Out& out, Formula* formula = nullptr, bool alone = true) {
  if (alone) row.clear();
  put(race.frameClock);
  traceKart(race);
  traceTrack(scene, race.motion, race.traps, true);
  traceRace(race, false);
  // The web has no table of laps, only the laps traced above: the table must have each of them once, the first from GO.
  double booked = 0;
  for (double ms : race.lapTimes) booked += ms;
  const bool counted = race.timedLap > 1;
  if (static_cast<double>(race.lapTimes.size()) != (counted ? race.timedLap - 1 : 0) || booked != (counted ? race.lapStartedAtMs - race.startAtMs : 0)) {
    std::fprintf(stderr, "%zu laps of %.0f ms in all are booked, the web counts up to lap %.0f from %.0f ms on\n", race.lapTimes.size(), booked, race.timedLap, race.lapStartedAtMs - race.startAtMs);
    std::exit(3);
  }
  put(static_cast<int>(race.phase)); put(race.countdownSubstate); put(race.startAtMs); put(race.finishAtMs); put(race.finishElapsedMs);
  put(race.resetVisible(race.frameClock) && race.warp.presentationVisible(race.warpClock));
  if (race.warp.blocksDriving()) hud.warping = hud.hidden = true;
  else if (hud.warping) hud.warping = hud.hidden = false;
  put(race.warp.phase == 2 || race.warp.phase == 3); put(hud.hidden);
  put(race.warp.blackBarRatio(race.warpClock));
  put((race.events & RaceEvent::SlotsSwapped) != 0); put((race.events & RaceEvent::GaugeFull) != 0);
  if (formula) formulaRow(*formula);
  out.write();
}

/** Modes `solo` and `formula`: the time attack on the script's clock, with the script's keys; an F line puts 极速方程 behind it. */
void playSolo(Scene& scene, std::FILE* in, Out& out) {
  std::unique_ptr<SoloRace> race;
  int slot = 0;
  double now = 0;
  bool keysLost = false;
  Hud hud;
  std::vector<InputEvent> keys;
  std::unique_ptr<Formula> formula;
  static char text[1 << 16];
  while (std::fgets(text, sizeof(text), in)) {
    Line line = { text + 1 };
    switch (text[0]) {
      case 'H':
        slot = line.whole();
        scene.booster = scene.teamBooster = line.whole() != 0;
        scene.speedGrade = line.whole(); scene.teamBoosterDirect = scene.speedGrade == 4;
        race.reset(new SoloRace(scene));
        turnCamera(race->motion, nullptr);
        break;
      case 'F': {
        const int round = line.whole();
        std::vector<Formula::Tuning> tunings(20 * Formula::NPCS);
        for (Formula::Tuning& one : tunings) { one.speed = line.number(); one.accel = line.number(); one.pause[0] = line.number(); one.pause[1] = line.number(); }
        std::vector<Formula::Triangle> pits(static_cast<size_t>(line.whole()));
        for (Formula::Triangle& pit : pits) { pit.a = point(line); pit.b = point(line); pit.c = point(line); }
        formula.reset(new Formula(scene, round, tunings, pits));
        race->options.startOffset = -Formula::LANE;
        break;
      }
      case 'A': if (race->phase == SoloPhase::Racing && formula->activate()) formula->boost(*race); break;
      case 'Z': if (formula) formula->reset(); race->restart(line.number(), slot); if (formula) formula->boost(*race); hud.warping = false; break;
      case 'T': now = line.number(); keys.clear(); keysLost = false; break;
      case 'P': placeKart(*race, line.at); break;
      case 'C': keysLost = true; break;
      case 'O': camera = line.at; break;
      case 'K':
        keys.resize(static_cast<size_t>(line.whole()));
        for (InputEvent& key : keys) { key.action = line.whole(); key.down = line.whole() != 0; }
        break;
      case '.':
        race->frame(now, keys.data(), static_cast<int>(keys.size()), keysLost);
        if (formula) formula->after(*race);
        turnCamera(race->motion, camera.c_str());
        soloRow(scene, *race, hud, out, formula.get());
        break;
      default: std::fprintf(stderr, "unknown script line %s", text); std::exit(2);
    }
  }
}

/** Mode `school`: a race with a task, driven in its three parts, with the plugin's item functions between them. */
void playSchool(const char* path, std::FILE* in, Out& out) {
  void* handle = kc_create(path);
  if (!handle) { std::fprintf(stderr, "%s\n", kc_last_error()); std::exit(2); }
  Race& game = of(handle);
  Hud hud;
  int slot = 0;
  double now = 0;
  bool keysLost = false;
  uint32_t opResults = 0;
  const auto result = [&](int32_t value) { opResults = opResults * 31u + (value ? 2u : 1u); };
  std::vector<InputEvent> keys;
  static char text[4096];
  while (std::fgets(text, sizeof(text), in)) {
    Line line = { text + 1 };
    SoloRace& race = *game.solo;
    switch (text[0]) {
      case 'H': {
        slot = line.whole();
        game.scene.booster = game.scene.teamBooster = line.whole() != 0;
        game.scene.speedGrade = line.whole(); game.scene.teamBoosterDirect = game.scene.speedGrade == 4;
        KcMission mission = {};
        mission.items = line.whole(); mission.slotCapacity = line.whole(); mission.laps = line.whole(); mission.failsOffCourse = line.whole();
        kc_mission(handle, &mission);
        kc_reset(handle);
        // The script's clock, and the web's frame at GO.
        SoloOptions options = game.solo->options;
        options.restsAtGo = false; options.scenePhaseMs = SCENE_AT_GO_MS; options.autoDualBoost = true;
        game.solo.reset(new HeardSoloRace(game.scene, options));
        turnCamera(game.solo->motion, nullptr);
        break;
      }
      case 'Z': race.restart(line.number(), slot); hud.warping = false; break;
      case 'T': now = line.number(); keys.clear(); keysLost = false; break;
      case 'C': keysLost = true; break;
      case 'O': camera = line.at; break;
      case 'K':
        keys.resize(static_cast<size_t>(line.whole()));
        for (InputEvent& key : keys) { key.action = line.whole(); key.down = line.whole() != 0; }
        break;
      case '(': race.begin(now, keys.data(), static_cast<int>(keys.size()), keysLost); break;
      case ')': race.run(); break;
      case '|': race.end(); break;
      case 'u': kc_mission_reset(handle); break;
      case 'f': if (!kc_mission_finish(handle, line.whole())) { std::fprintf(stderr, "the race did not end\n"); std::exit(3); } break;
      case 'c': kc_mission_checkpoint(handle, line.whole()); break;
      case 'V': {
        std::vector<int32_t> slots(static_cast<size_t>(line.whole()));
        for (int32_t& value : slots) value = line.whole();
        kc_item_slots(handle, slots.data(), static_cast<int32_t>(slots.size()));
        result(1);
        break;
      }
      case 'B': { const int kind = line.whole(); result(kc_item_booster(handle, kind, static_cast<float>(line.whole()))); break; }
      case 'Q': result(kc_item_cancel_booster(handle)); break;
      case 'X': { const int kind = line.whole(); result(kc_item_end(handle, kind, line.whole())); break; }
      case 'J': { const int delay = line.whole(); result(kc_item_escape_hold(handle, delay, line.whole())); break; }
      case 'Y':
        if (line.more()) { float at[3]; for (float& value : at) value = line.single(); kc_item_pull_target(handle, at); }
        else kc_item_pull_target(handle, nullptr);
        break;
      case 'I': {
        KcItemOptions o;
        kc_item_options(&o);
        const int kind = line.whole();
        const float duration = static_cast<float>(line.whole());
        o.elapsedMs = line.whole(); o.source = line.whole(); o.mode = line.whole(); o.quick = line.whole(); o.afterBoost = line.whole();
        o.escapeImmunityMs = line.whole(); o.escapeMinimumMs = line.whole(); o.direction = line.whole(); o.airMs = line.whole();
        o.turns = line.single(); o.height = line.single(); o.speed = line.single(); o.acceleration = line.single(); o.maximumSpeed = line.single();
        result(kc_item_apply(handle, kind, duration, &o));
        break;
      }
      case '.': {
        turnCamera(race.motion, camera.c_str());
        KcEntered entered[64];
        const int count = kc_mission_entered(handle, entered, 64);
        KcItemState items;
        kc_item_state(handle, &items);
        row.clear();
        put(opResults); put(kc_mission_result(handle)); put(count);
        put(count ? entered[count - 1].section * 1000 + entered[count - 1].lap * 2 + entered[count - 1].resetting : -1);
        for (int32_t left : items.leftMs) put(left);
        soloRow(game.scene, race, hud, out, nullptr, false);
        break;
      }
      default: std::fprintf(stderr, "unknown script line %s", text); std::exit(2);
    }
  }
  kc_destroy(handle);
}

/** Mode `rivals`: the plugin's story drivers. */
void playRivals(const char* path, std::FILE* in, Out& out) {
  void* handle = kc_create(path);
  if (!handle) { std::fprintf(stderr, "%s\n", kc_last_error()); std::exit(2); }
  int laps = 0, count = 0;
  static char text[1 << 22];
  while (std::fgets(text, sizeof(text), in)) {
    Line line = { text + 1 };
    switch (text[0]) {
      case 'H': {
        KcMission mission = {};
        laps = mission.laps = line.whole();
        line.whole();
        kc_mission(handle, &mission);
        kc_reset(handle);
        kc_rivals_clear(handle);
        break;
      }
      case 'L': {
        std::vector<float> points(static_cast<size_t>(3 * line.whole()));
        const double speed = line.number(), accel = line.number();
        for (float& value : points) value = static_cast<float>(line.number());
        if (!kc_rival_add(handle, points.data(), static_cast<int32_t>(points.size() / 3), speed, accel, laps)) { std::fprintf(stderr, "%s\n", kc_last_error()); std::exit(3); }
        count++;
        break;
      }
      case 'v': { const int which = line.whole(); const double ms = line.number(), factor = line.number(); kc_rival_advance(handle, which, ms, factor, line.number()); break; }
      case 'h': kc_rival_halt(handle, line.whole()); break;
      case '.':
        row.clear();
        for (int which = 0; which < count; which++) {
          KcRival rival;
          kc_rival_state(handle, which, &rival);
          for (double* at = rival.position; at <= &rival.finishMs; at++) put(*at);
          double ahead[3];
          kc_rival_ahead(handle, which, 211, ahead);  // ITEM_RULES.waterBombForwardDistance
          for (double value : ahead) put(value);
        }
        out.write();
        break;
      default: std::fprintf(stderr, "unknown script line %.60s", text); std::exit(2);
    }
  }
  kc_destroy(handle);
}

/** Mode `lines`: a driver without a line of his own; the first of a race through the plugin. */
void playLines(const char* path, std::FILE* in, Out& out) {
  void* handle = kc_create(path);
  if (!handle) { std::fprintf(stderr, "%s\n", kc_last_error()); std::exit(2); }
  const Race& race = of(handle);
  static char text[256];
  while (std::fgets(text, sizeof(text), in)) {
    Line line = { text + 1 };
    if (text[0] != 'l') { std::fprintf(stderr, "unknown script line %s", text); std::exit(2); }
    const int laps = line.whole(), lane = line.whole();
    std::string message;
    std::unique_ptr<StoryRival> rival;
    try { rival.reset(new StoryRival(race.scene, race.solo->v, {}, 30, 10, laps, lane)); } catch (const std::exception& error) { message = error.what(); }
    if (lane == 0) {
      kc_rivals_clear(handle);
      if (kc_rival_add(handle, nullptr, 0, 30, 10, laps) != !!rival || message != kc_last_error()) { std::fprintf(stderr, "kc_rival_add: %s\n", kc_last_error()); std::exit(3); }
    }
    Digest said, points, distances;
    if (!rival) for (unsigned char byte : message) said.mix(byte);
    else { for (const Vec3& at : rival->path) points.mix(at); for (double distance : rival->distances) distances.mix(distance); }
    row.clear();
    put(laps); put(lane); put(!!rival); putHash(said); put(rival ? static_cast<double>(rival->path.size()) : 0); put(rival ? static_cast<double>(rival->finishIndex) : 0); putHash(points); putHash(distances);
    out.write();
  }
  kc_destroy(handle);
}

/** Mode `ways`: the plugin's way along the course for karts that it does not drive. */
void playWays(const char* path, std::FILE* in, Out& out) {
  void* handle = kc_create(path);
  if (!handle) { std::fprintf(stderr, "%s\n", kc_last_error()); std::exit(2); }
  std::vector<float> distances;
  static char text[256];
  while (std::fgets(text, sizeof(text), in)) {
    Line line = { text + 1 };
    if (text[0] == '.') {
      row.clear();
      for (size_t which = 0; which < distances.size(); which++) { put(distances[which]); put(kc_follow_lap(handle, static_cast<int32_t>(which))); }
      out.write();
      continue;
    }
    const size_t which = static_cast<size_t>(line.whole());
    float point[3];
    for (float& value : point) value = static_cast<float>(line.number());
    if (distances.size() <= which) distances.resize(which + 1);
    if (text[0] == 'b') kc_follow_begin(handle, static_cast<int32_t>(which), point);
    distances[which] = kc_follow(handle, static_cast<int32_t>(which), point);
  }
  kc_destroy(handle);
}

/** Mode `recorded`: the plugin's solo race, its countdown and one kc_step_events per frame, from GO on. */
void playRecorded(const char* path, std::FILE* in, Out& out) {
  void* handle = nullptr;
  Hud hud;
  std::vector<int32_t> keys;
  static char text[4096];
  while (std::fgets(text, sizeof(text), in)) {
    Line line = { text + 1 };
    if (text[0] == 'H') {
      if (!(handle = kc_create(path))) { std::fprintf(stderr, "%s\n", kc_last_error()); std::exit(2); }
      Race& race = of(handle);
      line.whole();
      race.scene.booster = race.scene.teamBooster = line.whole() != 0;
      race.scene.speedGrade = line.whole(); race.scene.teamBoosterDirect = race.scene.speedGrade == 4;
      race.camera = { vec(1, 0, 0), vec(0, 0, 1), vec(0, -1, 0) }; race.hasCamera = true;
      kc_set_auto_dual_boost(handle, 0);
      kc_reset(handle);
      soloRow(race.scene, *race.solo, hud, out);
      continue;
    }
    Race& race = of(handle);
    switch (text[0]) {
      case 'T': keys.clear(); break;
      case 'P': placeKart(*race.solo, line.at); break;
      case 'O': camera = line.at; break;
      case 'K':
        keys.resize(2 * static_cast<size_t>(line.whole()));
        for (int32_t& key : keys) key = line.whole();
        break;
      case '.': case 'F': {
        // The reset key has a function of its own.
        if (keys.size() >= 4 && keys[keys.size() - 4] == DrivingAction::Reset) { keys.resize(keys.size() - 4); kc_rescue(handle); }
        kc_step_events(handle, keys.data(), static_cast<int32_t>(keys.size() / 2));
        turnCamera(race.solo->motion, camera.c_str());
        if (text[0] == '.') { soloRow(race.scene, *race.solo, hud, out); break; }
        // Of the last frame the time: the plugin shows a tick less than the web's AI race (kc_get_state).
        KcState state;
        kc_get_state(handle, &state);
        const int elapsed = line.whole();
        if (state.done != 1 || state.finishMs != elapsed - 16) {
          std::fprintf(stderr, "the finish: %d ms, done %d; the web's: %d ms\n", state.finishMs, state.done, elapsed); std::exit(3);
        }
        break;
      }
      default: std::fprintf(stderr, "unknown script line %s", text); std::exit(2);
    }
  }
  kc_destroy(handle);
}

/** What the client shows and sounds: shown() of tools/trace-player.ts. */
/** The columns of tools/shown-columns.ts; `events`: those of the race that the web's side has. */
void shownRow(void* handle, int events) {
  KcState s;
  KcTrackState t;
  KcSoundState heard;
  // In this order: a state is taken with every tick, and a crash is counted by it.
  kc_get_state(handle, &s); kc_track_state(handle, &t); kc_sound_state(handle, &heard);
  putList(s.position, 18); putList(s.wheelCompression, 4);
  for (float value : { s.steering, s.motorcyclePresentation, s.speedKmh, s.forwardSpeed, s.gaugeRatio, s.instantGaugeRatio, s.boostRemainingMs }) put(value);
  putList(s.wheelNormal, 3); putList(s.eventScaleSecondary, 3); put(s.reverseScalar); put(s.lapDistance);
  putList(&s.boosterSlots, 6); putList(&s.grounded, 7);
  for (int32_t value : { s.lap, s.laps, s.section, s.done, s.rescues, s.raceMs, s.finishMs }) put(value);
  put(s.chargeSpeedKmh); put(s.wallSpeedKmh); put(s.instantUsableRatio);
  putList(&s.wallCooldownMs, 5); putList(&s.chargerCount, 7); put(s.landingSequence); put(s.collisionSequence); put(s.collisionStrength);
  put(s.visualScaleMode); put(s.tireTransient); put(s.boosterUnlimited); put(s.skidBlocked); put(s.crashSequence); putList(&s.gaugeFullSequence, 3);
  put(t.warpPhase); put(t.warpAgeMs); put(t.warpFairy); put(t.warpFov); putList(&t.teleports, 10);
  put(heard.speed); put(heard.crash); put(heard.scrape); put(heard.landed); put(heard.landing);
  const std::vector<RoadLook>& looks = of(handle).scene.looks;
  Digest road;
  mix(road, heard.road < 0 ? std::u16string() : looks[static_cast<size_t>(heard.road)].sound);
  putHash(road);
  // The web's tachometer takes these with the picture.
  Runtime& runtime = of(handle).local().v.runtime;
  runtime.tachometerGaugePreserveMarker = runtime.hasTachometerNormalBoosterDuration = false;
  put(heard.animationState); put(heard.events & events); put(heard.backwards);
}

/** Mode `player`: the functions a player races with. */
void playPlayer(const char* path, std::FILE* in, Out& out) {
  void* handle = kc_create(path);
  if (!handle) { std::fprintf(stderr, "%s\n", kc_last_error()); std::exit(2); }
  Race& race = of(handle);
  Hud hud;
  static char text[4096];
  uint32_t held = 0;
  double effectsClock = 0;
  constexpr int SOLO = RaceEvent::Lap | RaceEvent::FinalLap | RaceEvent::Finish | RaceEvent::Results | RaceEvent::Reset;
  const auto write = [&] { row.clear(); shownRow(handle, SOLO); soloRow(race.scene, *race.solo, hud, out, nullptr, false); };
  while (std::fgets(text, sizeof(text), in)) {
    Line line = { text + 1 };
    switch (text[0]) {
      case 'H':
        kc_set_start_slot(handle, line.whole());
        race.scene.booster = race.scene.teamBooster = line.whole() != 0;
        race.scene.speedGrade = line.whole(); race.scene.teamBoosterDirect = race.scene.speedGrade == 4;
        kc_set_auto_dual_boost(handle, line.whole());
        race.camera = { vec(1, 0, 0), vec(0, 0, 1), vec(0, -1, 0) }; race.hasCamera = true;
        break;
      case 'S': {
        race.soloClockMs = line.number();
        std::vector<int32_t> early(2 * static_cast<size_t>(line.whole()));
        for (int32_t& value : early) value = line.whole();
        const double shieldEnd = race.solo->effects.immune() ? 0 : race.solo->effects.escapeShieldEndMs;
        kc_reset(handle);
        kc_start(handle, early.data(), static_cast<int32_t>(early.size() / 2));
        // The web's effects count on from the last race, those of the plugin's new kart from 0: only differences mean anything.
        race.solo->effects.clockMs += effectsClock; race.solo->effects.escapeShieldEndMs = shieldEnd;
        hud = Hud();
        write();
        break;
      }
      case 'T': break;
      case 'P': placeKart(*race.solo, line.at); break;
      case 'O': camera = line.at; break;
      case 'k':
        held = static_cast<uint32_t>(line.whole());
        if (line.whole()) kc_rescue(handle);
        break;
      case '.':
        kc_step(handle, held);
        effectsClock = race.solo->effects.clockMs;
        // As kc_set_camera, whose axes are floats; the next race begins with it.
        if (!camera.empty()) { Line at = { camera.c_str() }; const Vec3 right = point(at), up = point(at), back = point(at); race.camera = { right, up, back }; }
        race.solo->motion.setCamera(race.camera);
        write();
        break;
      default: std::fprintf(stderr, "unknown script line %s", text); std::exit(2);
    }
  }
  kc_destroy(handle);
}

}  // namespace

static void trackAndRace(const LocalRace& race) {
  traceTrack(*race.scene, race.motion, race.traps, true);
  traceRace(race, true);
}

/** The columns of tools/trace-room.ts. */
static void shownRace(void* handle, double nowMs) {
  shownRow(handle, ~0);
  KcTrackState t;
  KcRaceState s;
  kc_track_state(handle, &t); kc_race_state(handle, nowMs, &s);
  put(t.resetVisible);
  putList(&s.phase, 8); put(s.distance); putList(&s.resetPhase, 7); put(s.teamGauge); putList(&s.teamSlotsLeftMs, 4); put(s.kartHitStrength);
  put(kc_race_distance64(handle));
  int32_t laps[256];
  const int32_t count = kc_lap_times(handle, laps, 256);
  Digest times;
  for (int32_t i = 0; i < count; i++) times.mix(laps[i]);
  put(count); putHash(times);
  int32_t packets[3 * 64];
  const int32_t sent = kc_giant_packets(handle, packets, 64);
  Digest all;
  for (int32_t i = 0; i < 3 * sent; i++) all.mix(packets[i]);
  put(sent); putHash(all);
  int32_t drawn = 0;
  all = Digest();
  for (size_t giant = 0; giant <= others.size(); giant++) {
    KcGiantVisual visuals[64];
    const int32_t some = kc_giant_visuals(handle, giant ? others[giant - 1] : -1, visuals, 64);
    for (int32_t i = 0; i < some; i++) for (double value : { static_cast<double>(giant), static_cast<double>(visuals[i].kind), static_cast<double>(visuals[i].cells), static_cast<double>(visuals[i].raceMs) }) all.mix(value);
    drawn += some;
  }
  put(drawn); putHash(all);
}

/** `line`: right, up and back; without one the camera of a new race, which stands along the axes. */
static void turnCamera(WorldMotion& motion, const char* line) {
  Line at = { line };
  if (line && *line) { const Vec3 right = point(at), up = point(at), back = point(at); motion.setCamera({ right, up, back }); }
  else if (!line) motion.setCamera({ vec(1, 0, 0), vec(0, 0, 1), vec(0, -1, 0) });
}

/** warpRouteToSection, the lap and the way behind the kart, then completeCheckpointPose as a reset does it. */
static void placeKart(LocalRace& race, const char* rest) {
  Line line = { rest };
  RouteFrame frame;
  const int section = line.whole();
  frame.position = point(line); frame.forward = point(line); frame.up = point(line);
  const Vec3 velocity = point(line);
  const double lap = line.whole(), completed = f32(line.number());
  race.track.warpRouteToSection(section);
  RouteState& route = race.track.route;
  route.lap = lap; route.completedDistance = route.distance = completed;
  placeVehicleAtCheckpoint(race.v, frame.position, frame.forward, frame.up, true);
  restoreVehicleResetInteraction(race.v);
  race.v.body.linearVelocity = velocity;
  race.previousPosition = race.v.body.position;
}

int main(int argc, char** argv) {
  if (argc < 5) { std::fprintf(stderr, "usage: trace-track world|road|solo|formula|recorded|player|school|rivals|ways|lines|multi <scene.kns> <script> <out.bin>\n"); return 2; }
  const std::string mode = argv[1];
  if (mode == "multi") return traceMulti(argc - 1, argv + 1);
  std::FILE* in = opened(argv[3], "r");
  Out out = { opened(argv[4], "wb") };
  Scene scene;
  if (mode == "recorded") playRecorded(argv[2], in, out);
  else if (mode == "player") playPlayer(argv[2], in, out);
  else if (mode == "school") playSchool(argv[2], in, out);
  else if (mode == "rivals") playRivals(argv[2], in, out);
  else if (mode == "ways") playWays(argv[2], in, out);
  else if (mode == "lines") playLines(argv[2], in, out);
  else {
    loadScene(argv[2], scene);
    if (mode == "world" || mode == "road") playWorld(scene, in, out);
    else playSolo(scene, in, out);
  }
  std::fclose(in);
  if (std::fclose(out.file)) { std::fprintf(stderr, "cannot write %s\n", argv[4]); return 2; }
  std::printf("rows=%zu width=%zu\n", out.rows, out.width);
  return 0;
}
