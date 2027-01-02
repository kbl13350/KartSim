#include "kart_client.h"

#include "formula.h"
#include "rivals.h"

#include <clocale>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <string>
#include <vector>

using namespace kart;

namespace kart {
// The engine's tick trace belongs to its command line program; the game never sets KartEnv::traceFile.
void traceRaceTick(void*, int, const void*) {}
}  // namespace kart

namespace {

std::string lastError;

/** Keeps what a frame's collisions sound like, which the solo race forgets before it returns. */
struct HeardSoloRace : SoloRace {
  using SoloRace::SoloRace;
  double crash = 0, scrape = 0;
 protected:
  void meetOthers() override { crash = v.runtime.collisionAudioStrength; scrape = v.runtime.steeringCollisionAudioGain; }
};

struct Race {
  Scene scene;
  std::unique_ptr<HeardSoloRace> solo;
  PhysicsVersion nextSoloPhysics = PhysicsVersion::Current;
  // Taken by the next kc_reset or kc_race_begin.
  bool autoDualBoost = true;
  double scenePhaseMs = SCENE_AT_GO_MS;
  /** Where a solo race's clock begins; any time will do, but 0 means "never" to some of the web's anchors. */
  double soloClockMs = 10000;
  std::vector<StartFrame> starts;
  // Set between kc_race_begin and the next kc_reset, kc_step or kc_step_events.
  std::unique_ptr<MultiplayerRace> multi;
  // The last kc_set_camera, for a race that begins after it.
  CameraAxes camera;
  bool hasCamera = false;
  // The keys kc_step and kc_race_keys last saw held.
  uint32_t soloKeys = 0, multiKeys = 0;
  int32_t crashes = 0;
  // kc_rescue in a solo race: the key goes behind the others of the next tick, as the web takes it.
  bool resetKey = false;
  int startSlot = 0;
  /** 极速方程 (kc_formula_begin): the solo race with 19 drivers. */
  std::unique_ptr<Formula> formula;
  /** kc_mission: what a race of the rider school or the story has of its own. */
  KcMission mission = {};
  /** The drivers of a story race (kc_rival_*). */
  std::vector<StoryRival> rivals;
  bool courseLaps = false;
  double ownLapTarget = 0;
  /** What the engine threw (kc_fault); empty while the race runs. */
  std::string fault;
  /** Recorded karts on the route: what a section does to a kart it does to one that nobody drives. */
  struct Follower { Track track; Vehicle nobody; Vec3 at; };
  std::map<int32_t, Follower> followers;

  /** Back to the solo race: the route has its frames for one kart again. */
  void endMulti() {
    if (!multi) return;
    multi.reset();
    scene.frameRoute(false);
  }

  LocalRace& local() { return multi ? static_cast<LocalRace&>(*multi) : *solo; }

  /** A tick of the solo race. `recorded`: its keys come from a recording, which the web plays one tick late: that lets
      the start boost's window reach further; and none of them breaks a trap's bubble. */
  void stepSolo(std::vector<InputEvent> keys, bool recorded, DrivingInputMode mode = DrivingInputMode::Player) {
    endMulti();
    if (resetKey) for (bool down : { true, false }) { InputEvent key; key.action = DrivingAction::Reset; key.down = down; keys.push_back(key); }
    resetKey = false;
    solo->options.keyLeadMs = recorded && !solo->options.autoDualBoost ? scene.tickMs : 0;
    solo->options.inputMode = recorded ? DrivingInputMode::AiV1 : mode;
    solo->options.keysEscape = !recorded;
    solo->crash = solo->scrape = 0;
    solo->frame(solo->frameClock + scene.tickMs, keys.data(), static_cast<int>(keys.size()));
    if (formula) formula->after(*solo);
  }
};

Race& of(void* race) { return *static_cast<Race*>(race); }

/** A part of the race. Where the web's code throws, the engine does, and as the web's loop then ends for good, nothing
    runs in this race any more (kc_fault): 0 for an answer. Every call that comes into the engine goes through here. */
template <typename Part> auto run(void* race, Part part) -> decltype(part(of(race))) {
  using Answer = decltype(part(of(race)));
  if (!race || !of(race).fault.empty()) return Answer();
  try { return part(of(race)); }
  catch (const std::exception& error) { of(race).fault = error.what(); }
  return Answer();
}

/** The same with a race of several; without one nothing happens. */
template <typename Part> auto runMulti(void* race, Part part) -> decltype(part(*of(race).multi)) {
  using Answer = decltype(part(*of(race).multi));
  return run(race, [&](Race& r) { return r.multi ? part(*r.multi) : Answer(); });
}

/** The presses and releases between two sets of held keys (up to 8).
    Resolve an unsampled switch as a release then a press. This keeps both
    steering directions symmetric and never invents a Shift + turn overlap. */
int edgesOf(uint32_t& held, uint32_t keys, InputEvent* events, bool aiV1 = false) {
  static const struct { uint32_t bit; int action; } order[] = {
    { KC_FORWARD, DrivingAction::Forward }, { KC_REVERSE, DrivingAction::Reverse }, { KC_LEFT, DrivingAction::SteerLeft },
    { KC_RIGHT, DrivingAction::SteerRight }, { KC_DRIFT, DrivingAction::Drift }, { KC_BOOST, DrivingAction::UseItemOrBooster },
    { KC_EXCEED, DrivingAction::GaugeState }, { KC_SWAP, DrivingAction::ReorderItems } };
  int count = 0;
  const auto emit = [&](uint32_t changed) {
    if (!changed) return;
    for (const auto& key : order)
      if (changed & key.bit) events[count++] = {key.action, (keys & key.bit) != 0};
  };
  if (aiV1) emit(keys ^ held);  // legacy mask recordings depend on the old order
  else {
    emit(held & ~keys);
    emit(keys & ~held);
  }
  held = keys;
  return count;
}

std::vector<InputEvent> playerEvents(uint32_t& held, uint32_t keys, const uint32_t* changes, int32_t count) {
  std::vector<InputEvent> events;
  const auto append = [&](uint32_t mask) {
    if (mask == held) return;
    InputEvent edges[8];
    const int n = edgesOf(held, mask, edges);
    events.insert(events.end(), edges, edges + n);
  };
  for (int32_t i = 0; i < count; ++i) append(changes[i]);
  append(keys);
  return events;
}

std::vector<InputEvent> eventsOf(const int32_t* pairs, int32_t count) {
  std::vector<InputEvent> events(static_cast<size_t>(count > 0 ? count : 0));
  for (size_t i = 0; i < events.size(); i++) { events[i].action = pairs[2 * i]; events[i].down = pairs[2 * i + 1] != 0; }
  return events;
}

/** Of the names in the original's files: Korean or ASCII, no surrogates. */
std::string utf8(const std::u16string& text) {
  std::string name;
  for (char16_t unit : text) {
    if (unit < 0x80) name += static_cast<char>(unit);
    else if (unit < 0x800) { name += static_cast<char>(0xc0 | unit >> 6); name += static_cast<char>(0x80 | (unit & 63)); }
    else { name += static_cast<char>(0xe0 | unit >> 12); name += static_cast<char>(0x80 | (unit >> 6 & 63)); name += static_cast<char>(0x80 | (unit & 63)); }
  }
  return name;
}

/** A uint32 count in the 4 bytes of an int32. */
int32_t counter(double value) { return static_cast<int32_t>(js::toUint32(value)); }

void copy(float* out, const Vec3& v) {
  out[0] = static_cast<float>(v.x); out[1] = static_cast<float>(v.y); out[2] = static_cast<float>(v.z);
}

}  // namespace

/** `held`: ms before GO and the keys held from then on, pair by pair, oldest first. */
static void beginSolo(Race& r, const int32_t* held, int32_t count) {
  r.endMulti();
  SoloOptions options;
  options.autoDualBoost = r.autoDualBoost;
  options.scenePhaseMs = r.scenePhaseMs;
  // The ticks of a recorded run, whose times are the ones players compare: tick n ends n times 16 ms after GO.
  options.restsAtGo = true;
  if (r.formula) { r.formula->reset(); options.startOffset = -Formula::LANE; }
  options.items = r.mission.items != 0;
  options.itemSlotCapacity = r.mission.slotCapacity == 1 ? 1 : 2;
  options.itemBoosterFactor = r.mission.itemBoosterFactor;
  options.itemBoosterBonusMs = r.mission.itemBoosterBonusMs;
  options.failsOffCourse = r.mission.failsOffCourse != 0;
  const auto version = r.nextSoloPhysics;
  r.nextSoloPhysics = PhysicsVersion::Current;
  r.solo.reset(new HeardSoloRace(r.scene, options));
  r.solo->track.physicsVersion = version;
  if (r.hasCamera) r.solo->motion.setCamera(r.camera);
  r.soloKeys = 0;
  std::vector<SoloRace::EarlyKey> keys;
  for (int32_t i = 0; i < count; i++) {
    InputEvent events[8];
    const int edges = edgesOf(r.soloKeys, static_cast<uint32_t>(held[2 * i + 1]), events);
    for (int edge = 0; edge < edges; edge++) keys.push_back({ static_cast<double>(held[2 * i]), events[edge] });
  }
  r.solo->restartAtGo(r.soloClockMs, r.scene.tickMs, r.startSlot, keys);
  if (r.formula) r.formula->after(*r.solo);
  // Nothing that is counted or heard comes from the countdown.
  Runtime& rt = r.solo->v.runtime;
  r.solo->sequences = MotionSequences();
  r.solo->crash = r.solo->scrape = 0;
  rt.gaugeFullSequence = rt.gaugePreserveSequence = rt.normalBoosterSequence = 0;
  r.crashes = -static_cast<int32_t>(rt.strongLateralCollision);  // the first kc_get_state takes it
  r.resetKey = false;
}

KC_API int32_t kc_state_size() { return static_cast<int32_t>(sizeof(KcState)); }
KC_API const char* kc_last_error() { return lastError.c_str(); }

template <typename Read> static void* create(Read read) {
  lastError.clear();
  std::unique_ptr<Race> race(new Race());
  try {
    read(race->scene);
    if (!race->scene.supported) { lastError = "this track is not supported: " + race->scene.unsupportedReason; return nullptr; }
    beginSolo(*race, nullptr, 0);
  } catch (const std::exception& error) { lastError = error.what(); return nullptr; }
  return race.release();
}

KC_API void* kc_create(const char* path) {
#ifdef _WIN32
  std::setlocale(LC_CTYPE, ".UTF-8");  // fopen() takes the UTF-8 path Unity passes
#endif
  return create([&](Scene& scene) { readScene(path, scene); });
}

KC_API void* kc_create_from(const uint8_t* bytes, int32_t size) {
  return create([&](Scene& scene) { readScene(bytes, static_cast<size_t>(size > 0 ? size : 0), scene); });
}

KC_API void kc_destroy(void* race) { delete static_cast<Race*>(race); }

KC_API const char* kc_fault(void* race) { return of(race).fault.empty() ? nullptr : of(race).fault.c_str(); }

KC_API int32_t kc_set_physics_version(void* race, int32_t version) {
  const auto physics = static_cast<PhysicsVersion>(version);
  if (!race || (physics != PhysicsVersion::Legacy && physics != PhysicsVersion::Current)) return 0;
  of(race).nextSoloPhysics = physics;
  return 1;
}

KC_API void kc_reset(void* race) { kc_start(race, nullptr, 0); }
KC_API void kc_start(void* race, const int32_t* held, int32_t count) {
  of(race).fault.clear();
  run(race, [&](Race& r) { beginSolo(r, held, count); });
}

KC_API void kc_mission(void* race, const KcMission* mission) {
  Race& r = of(race);
  if (!r.courseLaps) { r.courseLaps = r.scene.hasLapTarget; r.ownLapTarget = r.scene.lapTarget; }
  r.mission = mission ? *mission : KcMission{};
  r.scene.hasLapTarget = r.courseLaps || r.mission.laps > 0;
  r.scene.lapTarget = r.mission.laps > 0 ? r.mission.laps : r.ownLapTarget;
}

KC_API void kc_mission_begin(void* race, uint32_t keys) {
  kc_mission_inputs(race, keys, nullptr, 0);
}

KC_API void kc_mission_inputs(void* race, uint32_t keys, const uint32_t* changes, int32_t count) {
  run(race, [&](Race& r) {
    auto events = playerEvents(r.soloKeys, keys, changes, count);
    if (r.resetKey) for (bool down : { true, false }) events.push_back({DrivingAction::Reset, down});
    r.resetKey = false;
    r.endMulti();
    r.solo->options.keyLeadMs = 0;
    r.solo->options.inputMode = DrivingInputMode::Player;
    r.solo->options.keysEscape = true;
    r.solo->crash = r.solo->scrape = 0;
    r.solo->begin(r.solo->frameClock + r.scene.tickMs, events.data(), static_cast<int>(events.size()));
  });
}
KC_API void kc_mission_run(void* race) { run(race, [](Race& r) { r.solo->run(); }); }
KC_API void kc_mission_end(void* race) { run(race, [](Race& r) { r.solo->end(); }); }
KC_API int32_t kc_mission_finish(void* race, int32_t failed) { return run(race, [&](Race& r) { return r.solo->forceFinish(failed != 0); }); }
KC_API int32_t kc_mission_result(void* race) { return of(race).solo->failed ? 2 : of(race).solo->cleared ? 1 : 0; }
KC_API int32_t kc_mission_reset(void* race) { return run(race, [](Race& r) { return r.solo->requestReset(false); }); }

KC_API int32_t kc_mission_entered(void* race, KcEntered* out, int32_t capacity) {
  const std::vector<SoloRace::Entered>& entered = of(race).solo->entered;
  int32_t count = 0;
  for (; count < capacity && count < static_cast<int32_t>(entered.size()); count++) {
    const SoloRace::Entered& one = entered[static_cast<size_t>(count)];
    out[count] = { one.route.section, static_cast<int32_t>(one.route.lap), one.resetting };
  }
  return count;
}

KC_API void kc_mission_checkpoint(void* race, int32_t entered) {
  run(race, [&](Race& r) {
    SoloRace& solo = *r.solo;
    if (entered >= static_cast<int32_t>(solo.entered.size())) return;
    if (entered >= 0) solo.checkpoint = solo.entered[static_cast<size_t>(entered)].route;
    else {
      solo.checkpoint = solo.track.requireRouteState();
      solo.checkpoint.section = r.scene.firstSection;
      solo.checkpoint.lap = 1;
      solo.checkpoint.localDistance = solo.checkpoint.distance = solo.checkpoint.completedDistance = 0;
    }
    solo.hasCheckpoint = true;
  });
}

/** Null: no such driver. */
static StoryRival* rivalOf(void* race, int32_t which) {
  std::vector<StoryRival>& rivals = of(race).rivals;
  return which >= 0 && which < static_cast<int32_t>(rivals.size()) ? &rivals[static_cast<size_t>(which)] : nullptr;
}

KC_API void kc_rivals_clear(void* race) { of(race).rivals.clear(); }

KC_API int32_t kc_rival_add(void* race, const float* points, int32_t count, double speed, double accel, int32_t laps) {
  Race& r = of(race);
  std::vector<Vec3> line;
  for (int32_t i = 0; i < count; i++) line.push_back(vec(points[3 * i], points[3 * i + 1], points[3 * i + 2]));
  lastError.clear();
  try { r.rivals.emplace_back(r.scene, r.solo->v, std::move(line), speed, accel, laps, static_cast<int>(r.rivals.size())); }
  catch (const std::exception& error) { lastError = error.what(); return 0; }
  return 1;
}

KC_API void kc_rival_reset(void* race, int32_t which) { if (StoryRival* rival = rivalOf(race, which)) rival->reset(); }
KC_API void kc_rival_halt(void* race, int32_t which) { if (StoryRival* rival = rivalOf(race, which)) rival->velocity = 0; }
KC_API void kc_rival_advance(void* race, int32_t which, double ms, double factor, double elapsedMs) {
  if (StoryRival* rival = rivalOf(race, which)) rival->advance(ms, factor, elapsedMs);
}

KC_API void kc_rival_state(void* race, int32_t which, KcRival* out) {
  std::memset(out, 0, sizeof(*out));
  const StoryRival* rival = rivalOf(race, which);
  if (!rival) return;
  const StoryRival::Pose at = rival->pose();
  const auto put = [](double* to, const Vec3& v) { to[0] = v.x; to[1] = v.y; to[2] = v.z; };
  put(out->position, at.position); put(out->right, at.right); put(out->up, at.up); put(out->forward, at.forward);
  out->distance = rival->distance();
  out->finishMs = rival->alive ? -1 : rival->finishMs;
}

KC_API void kc_rival_ahead(void* race, int32_t which, double metres, double* point) {
  const StoryRival* rival = rivalOf(race, which);
  const Vec3 at = rival ? rival->ahead(metres) : Vec3{ 0, 0, 0 };
  point[0] = at.x; point[1] = at.y; point[2] = at.z;
}

KC_API int32_t kc_first_section(void* race) { return of(race).scene.firstSection; }

KC_API const char* kc_section_surface(void* race, int32_t section) {
  static std::string name;
  const std::vector<RouteSection>& sections = of(race).scene.sections;
  if (section < 0 || section >= static_cast<int32_t>(sections.size())) return nullptr;
  name = utf8(sections[static_cast<size_t>(section)].surface);
  return name.c_str();
}

KC_API void kc_set_auto_dual_boost(void* race, int32_t on) { of(race).autoDualBoost = on != 0; }
KC_API void kc_set_start_slot(void* race, int32_t slot) { of(race).startSlot = slot; }

KC_API void kc_follow_begin(void* race, int32_t which, const float* point) {
  Race& r = of(race);
  Race::Follower& one = r.followers[which];
  one.track = Track();
  one.track.scene = &r.scene;
  one.nobody = r.solo->v;
  one.nobody.itemEffects = nullptr;
  one.at = Vec3{ point[0], point[1], point[2] };
  one.track.resetRouteState(one.at);
}

KC_API float kc_follow(void* race, int32_t which, const float* point) {
  return run(race, [&](Race& r) {
    const auto found = r.followers.find(which);
    if (found == r.followers.end()) return 0.0f;
    Race::Follower& one = found->second;
    const Vec3 next{ point[0], point[1], point[2] };
    if (next.x != one.at.x || next.y != one.at.y || next.z != one.at.z) one.track.updateRoute(one.nobody, one.at, next);
    one.at = next;
    return static_cast<float>(one.track.requireRouteState().distance);
  });
}

KC_API int32_t kc_follow_lap(void* race, int32_t which) {
  const auto found = of(race).followers.find(which);
  return found == of(race).followers.end() ? 0 : static_cast<int32_t>(found->second.track.route.lap);
}

KC_API void kc_set_scene_phase(void* race, int32_t ms) { of(race).scenePhaseMs = ms > 0 ? ms : 0; }

KC_API void kc_set_camera(void* race, const float* axes) {
  Race& r = of(race);
  auto model = [axes](int at) { return Vec3{ axes[at], -static_cast<double>(axes[at + 2]), axes[at + 1] }; };
  r.camera = { model(0), model(3), model(6) };
  r.hasCamera = true;
  run(race, [](Race& r) { r.local().motion.setCamera(r.camera); });
}

KC_API void kc_hold_forward_before_go(void* race) {
  run(race, [](Race& r) {
    r.solo->pressForwardBeforeGo();
    r.soloKeys |= KC_FORWARD;
  });
}

KC_API void kc_step(void* race, uint32_t keys) {
  kc_step_inputs(race, keys, nullptr, 0);
}

KC_API void kc_step_inputs(void* race, uint32_t keys, const uint32_t* changes, int32_t count) {
  run(race, [&](Race& r) {
    if (!(keys & KC_AI_V1)) {
      r.stepSolo(playerEvents(r.soloKeys, keys, changes, count), false);
      return;
    }
    InputEvent events[8];
    const int n = edgesOf(r.soloKeys, keys & ~KC_AI_V1, events, true);
    r.stepSolo(std::vector<InputEvent>(events, events + n), false, DrivingInputMode::AiV1);
  });
}

KC_API void kc_rescue(void* race) {
  run(race, [](Race& r) {
    if (!r.multi) r.resetKey = true;
    else if (r.multi->racing()) r.multi->requestReset(true);
  });
}

KC_API float kc_tick_ms(void* race) { return static_cast<float>(of(race).scene.tickMs); }

static int32_t teamSlotsLeftMs(const Runtime& rt) {
  return rt.teamSlotWindowEndMs > 0 ? static_cast<int32_t>(js::max(0, rt.teamSlotWindowEndMs - rt.currentUpdateMs)) : 0;
}

KC_API void kc_get_state(void* race, KcState* out) {
  Race& r = of(race);
  LocalRace& local = r.local();
  MultiplayerRace* multi = r.multi.get();
  Vehicle& v = local.v;
  Runtime& rt = v.runtime;
  std::memset(out, 0, sizeof(*out));
  copy(out->position, v.body.position); copy(out->right, v.body.right); copy(out->up, v.body.up);
  copy(out->forward, v.body.forward); copy(out->velocity, v.body.linearVelocity); copy(out->visualScale, v.state.visualScale);
  for (int i = 0; i < 4; i++) out->wheelCompression[i] = static_cast<float>(v.state.wheelCompression[i]);
  out->steering = static_cast<float>(v.state.steering);
  out->motorcyclePresentation = static_cast<float>(v.state.motorcyclePresentation);
  out->speedKmh = static_cast<float>(rt.cachedDisplaySpeedKmh);
  out->forwardSpeed = static_cast<float>(v.state.forwardSpeed);
  out->gaugeRatio = static_cast<float>(mainVehicleGaugeRatio(v));
  out->instantGaugeRatio = v.tuning.instAccelGaugeLength > 0 ? static_cast<float>(rt.instantGauge / v.tuning.instAccelGaugeLength) : 0;
  out->boostRemainingMs = static_cast<float>(rt.stateRemainingMs);
  copy(out->wheelNormal, v.wheels.averageNormal); copy(out->eventScaleSecondary, rt.eventScaleSecondary);
  out->reverseScalar = static_cast<float>(rt.currentReverseSnapshot);
  out->boosterSlots = static_cast<int32_t>(countBoosterSlots(v));
  out->slotCapacity = rt.speedSlotCount;
  for (int i = 0; i < 3; ++i) {
    out->speedSlots[i] = -1;
    if (v.itemMode || i >= rt.speedSlotCount) continue;
    out->speedSlots[i] = static_cast<int32_t>(rt.speedSlots[i]);
    if (rt.speedSlotDisabled[i]) out->speedSlotDisabledMask |= 1 << i;
  }
  out->teamSlotsLeftMs = teamSlotsLeftMs(rt);
  out->physicsState = static_cast<int32_t>(rt.physicsState);
  out->dualBoosterState = static_cast<int32_t>(rt.dualBoosterState);
  out->dualBoosterMode = static_cast<int32_t>(rt.dualBoosterMode);
  out->motionMode = static_cast<int32_t>(rt.motionMode);
  out->grounded = v.wheels.grounded; out->drifting = v.state.drifting; out->exceedActive = rt.instantAccelerationActive;
  out->mrContact = rt.mrContact; out->hwContact = rt.hwContact;
  out->motorcycleType = truthy(v.tuning.motorcycleType); out->wallHit = rt.collisionMotionHit;
  const RouteState& route = local.track.route;
  out->lap = static_cast<int32_t>(route.lap); out->laps = static_cast<int32_t>(local.laps());
  out->lapsDone = static_cast<int32_t>(multi ? multi->lapTimes.size() : r.solo->lapTimes.size());
  out->section = route.section;
  out->lapDistance = static_cast<float>(route.distance);
  out->lapLength = static_cast<float>(r.scene.info.lapLength);
  out->rescues = static_cast<int32_t>(local.resets);
  if (multi) {
    out->done = multi->naturallyFinished ? static_cast<int32_t>(Done::Finished) : 0;
    out->raceMs = static_cast<int32_t>(multi->raceClockMs(multi->lastNowMs));
    out->finishMs = multi->naturallyFinished ? static_cast<int32_t>(multi->lifecycle.finishedElapsedMs) : 0;
  } else {
    const SoloRace& solo = *r.solo;
    const bool finished = solo.finishAtMs != 0;
    out->done = static_cast<int32_t>(finished ? Done::Finished : js::isFinite(v.body.position.x) ? Done::Running : Done::Fell);
    // A finished race's clock stops one tick before the tick that saw the line crossed, as the game reports it.
    out->finishMs = finished ? static_cast<int32_t>(solo.finishElapsedMs - r.scene.tickMs) : 0;
    out->raceMs = finished ? out->finishMs : static_cast<int32_t>(solo.raceTimeOf(solo.frameClock));
  }
  const Tuning& tuning = v.tuning;
  const auto number = [](double value) { return defined(value) ? static_cast<float>(value) : 0.0f; };
  const auto age = [&](double anchor) { return anchor > 0 ? static_cast<int32_t>(rt.currentUpdateMs - anchor) : -1; };
  out->chargeSpeedKmh = number(tuning.autoChargeLowSpeed); out->wallSpeedKmh = number(tuning.wallCollGaugeMinVelBound);
  out->instantUsableRatio = tuning.instAccelGaugeLength > 0 ? number(tuning.instAccelGaugeMinUsable) / number(tuning.instAccelGaugeLength) : 0;
  out->wallCooldownMs = static_cast<int32_t>(number(tuning.wallCollGaugeCooldownTime));
  out->wallAgeMs = age(rt.wallCollisionAnchorMs); out->refillAgeMs = age(rt.resetRefillAnchorMs);
  out->refilling = rt.resetRefillRemaining > 0; out->speedGauge = rt.tachometerIncGauge;
  out->chargerCount = static_cast<int32_t>(rt.chargerPendingUses);
  out->chargerCapacity = rt.chargerEnabled ? static_cast<int32_t>(number(tuning.chargerSystemBoosterUseCount)) : 0;
  out->chargerActive = rt.chargerActive;
  out->chargerLeftMs = rt.chargerActive ? static_cast<int32_t>(rt.chargerExpiryMs - rt.currentUpdateMs) : 0;
  // Longer for who is far behind in a race with others (chargerDurationMs of booster-state.ts).
  out->chargerLastsMs = static_cast<int32_t>(js::max(1, f32(f32(number(tuning.chargerSystemUseTime)) * rt.chargerDurationScale)));
  out->crashes = static_cast<int32_t>(rt.resultCrashCount); out->boosters = static_cast<int32_t>(rt.resultBoosterCount);
  const MotionSequences& sequences = local.sequences;
  out->landingSequence = counter(sequences.landing); out->collisionSequence = counter(sequences.collision);
  out->collisionStrength = static_cast<float>(sequences.strength);
  out->visualScaleMode = vehicleVisualScaleMode(v);
  out->tireTransient = static_cast<float>(rt.tireTransient);
  out->gaugeFullSequence = counter(rt.gaugeFullSequence); out->gaugePreserveSequence = counter(rt.gaugePreserveSequence);
  out->normalBoosterSequence = counter(rt.normalBoosterSequence);
  out->boosterUnlimited = js::max(f32(tuning.driftMaxGauge), 1) == 1;
  out->skidBlocked = v.wheels.obstacleRayHit || rt.fullPhysicsBypass;
  r.crashes += rt.strongLateralCollision;
  rt.strongLateralCollision = false;  // nothing else reads it
  out->crashSequence = r.crashes;
}

/** ui/wrong-way-warning.ts: facing and moving back down the course, not on rails or in a warp, which are no driving. */
static bool drivesBackwards(const Scene& scene, LocalRace& local) {
  const RouteState& place = local.track.route;
  bool deadEnd = false;
  const RouteSample route = sampleRouteOf(scene.sections, place.section, place.localDistance, 0, 0, &deadEnd);
  const auto on = [&](const char16_t* kind) { return route.surface && route.surface->find(kind) != std::u16string::npos; };
  if (deadEnd || !route.sampled || on(u"rail") || on(u"warp")) return false;
  const Vec3& way = route.direction;
  const double length = std::sqrt(way.x * way.x + way.y * way.y + way.z * way.z);
  const auto along = [&](const Vec3& of) { return (of.x * way.x + of.y * way.y + of.z * way.z) / length; };
  return length > 1e-6 && along(local.v.body.forward) <= -0.5 && along(local.v.body.linearVelocity) <= -20 / 3.6;
}

KC_API void kc_sound_state(void* race, KcSoundState* out) {
  Race& r = of(race);
  LocalRace& local = r.local();
  const Vehicle& v = local.v;
  const RoadDesc* road = v.wheels.roadDescriptor;
  out->crash = static_cast<float>(r.multi ? v.runtime.collisionAudioStrength : r.solo->crash);
  out->scrape = static_cast<float>(r.multi ? v.runtime.steeringCollisionAudioGain : r.solo->scrape);
  out->landed = v.runtime.landingMotionTrigger; out->landing = static_cast<float>(v.runtime.landingShockAudioStrength);
  out->speed = js::hypot(v.state.vx, v.state.vy, v.state.vz);
  out->road = road && !r.scene.looks.empty() ? static_cast<int32_t>(road - r.scene.descriptors.data()) : -1;
  out->animationState = static_cast<int32_t>(local.animation.state);
  out->chargesBySpeed = f32(v.tuning.chargeBoostBySpeed) != 0;
  out->events = r.multi ? r.multi->events : r.solo->events;
  out->backwards = !local.racing() ? -1 : drivesBackwards(r.scene, local);
}

KC_API const char* kc_road_sound(void* race, int32_t road) {
  static std::string name;
  const std::vector<RoadLook>& looks = of(race).scene.looks;
  if (road < 0 || road >= static_cast<int32_t>(looks.size())) return "";
  name = utf8(looks[static_cast<size_t>(road)].sound);
  return name.c_str();
}

KC_API int32_t kc_lap_times(void* race, int32_t* out, int32_t capacity) {
  const Race& r = of(race);
  int32_t count = 0;
  for (double ms : r.multi ? r.multi->lapTimes : r.solo->lapTimes) if (count < capacity) out[count++] = static_cast<int32_t>(ms);
  return count;
}

KC_API int32_t kc_best_lap(void* race) { return static_cast<int32_t>(of(race).local().bestLapMs); }

KC_API void kc_step_events(void* race, const int32_t* pairs, int32_t count) {
  run(race, [&](Race& r) { r.stepSolo(eventsOf(pairs, count), true); });
}

KC_API void kc_get_position64(void* race, double* xyz) {
  const Vec3& p = of(race).local().v.body.position;
  xyz[0] = p.x; xyz[1] = p.y; xyz[2] = p.z;
}

KC_API int32_t kc_formula_begin(void* race, int32_t round, const double* tunings, const double* pits, int32_t pitCount) {
  Race& r = of(race);
  std::vector<Formula::Tuning> drivers(20 * Formula::NPCS);
  for (Formula::Tuning& one : drivers) { one = { tunings[0], tunings[1], { tunings[2], tunings[3] } }; tunings += 4; }
  std::vector<Formula::Triangle> triangles(static_cast<size_t>(std::max(pitCount, 0)));
  for (Formula::Triangle& one : triangles) for (Vec3* corner : { &one.a, &one.b, &one.c }) { *corner = vec(pits[0], pits[1], pits[2]); pits += 3; }
  lastError.clear();
  try { r.formula.reset(new Formula(r.scene, round, std::move(drivers), std::move(triangles))); }
  catch (const std::exception& error) { lastError = error.what(); return 0; }
  kc_reset(race);
  return 1;
}

KC_API int32_t kc_formula_activate(void* race) {
  return run(race, [](Race& r) {
    if (!r.formula || r.solo->phase != SoloPhase::Racing || !r.formula->activate()) return 0;
    r.formula->boost(*r.solo);
    return 1;
  });
}

KC_API void kc_formula_end(void* race) { of(race).formula.reset(); }

KC_API void kc_formula_state(void* race, KcFormulaState* out, KcFormulaNpc* npcs, int32_t* ids, int32_t* finishedMs) {
  if (!of(race).formula) {
    std::memset(out, 0, sizeof(*out));
    std::memset(npcs, 0, Formula::NPCS * sizeof(*npcs));
    std::fill_n(ids, Formula::NPCS + 1, 0); std::fill_n(finishedMs, Formula::NPCS + 1, 0);
    return;
  }
  Formula& formula = *of(race).formula;
  const auto whole = [](double ms) { return ms == Formula::NONE ? -1 : static_cast<int32_t>(js::floor(ms)); };
  out->energy = static_cast<float>(formula.energy); out->boosting = formula.boosting(); out->inPit = formula.pit; out->hits = formula.hits;
  out->over = formula.over();
  out->leftMs = formula.deadline == Formula::NONE ? -1 : static_cast<int32_t>(std::ceil(js::max(0, formula.deadline - formula.time)));
  for (int index = 0; index < Formula::NPCS; index++) {
    const Formula::Sample at = formula.sample(index);
    KcFormulaNpc& npc = npcs[index];
    copy(npc.position, at.pose.position); copy(npc.right, at.pose.right); copy(npc.up, at.pose.up); copy(npc.forward, at.pose.forward);
    npc.speedKmh = static_cast<float>(at.speedKmh); npc.boosting = at.boosting; npc.stunned = at.stunned;
  }
  for (const Formula::Standing& one : formula.standings()) { *ids++ = one.id; *finishedMs++ = whole(one.finishedMs); }
}

KC_API float kc_solo_team_gauge(void* race) { return static_cast<float>(of(race).local().v.runtime.teamGaugeValue); }

KC_API void kc_track_state(void* race, KcTrackState* out) {
  LocalRace& local = of(race).local();
  const auto left = [&](ItemEffectKind kind) {
    return local.effects.has(kind) ? static_cast<int32_t>(js::max(1, js::ceil(local.effects.remainingMs(kind)))) : 0;
  };
  std::memset(out, 0, sizeof(*out));
  out->warpPhase = local.warp.phase;
  out->warpAgeMs = local.warp.phase != 0 ? static_cast<int32_t>(local.warp.ageMs(local.warpClock)) : -1;
  out->warpFairy = local.warp.phase == 6;
  out->warpFov = local.warp.phase == 6 ? static_cast<float>(local.warp.fairyFovFactor) : 1;
  out->teleports = counter(local.teleports);
  const TrackEvents& events = local.motion.events;
  out->events = counter(events.effects);
  out->lastEvent = events.lastEffect;
  out->lastEventAgeMs = events.lastEffect < 0 ? -1 : static_cast<int32_t>(js::max(0, local.frameClock - events.effectAtMs));
  out->traps = counter(local.traps.hits);
  out->lastTrap = local.traps.last;
  out->trapLeftMs = left(ItemEffectKind::Trap);
  out->knockbackLeftMs = left(ItemEffectKind::Knockback);
  out->resetPhase = local.reset.phase;
  out->resetAgeMs = local.reset.phase == 0 ? -1
    : local.reset.startMs != 0 ? static_cast<int32_t>(js::toUint32(local.frameClock - local.reset.startMs)) : 0;
  out->resetVisible = local.resetVisible(local.frameClock);
}

// ---------------------------------------------------------------- a multiplayer race

namespace {

/** The bytes of a kart's driving data, read with every step checked: they may come from a download. */
struct KartReader {
  const uint8_t* data;
  size_t size, at = 0;
  bool good = true;

  bool take(void* out, size_t bytes) {
    if (!good || bytes > size - at) { good = false; return false; }
    std::memcpy(out, data + at, bytes);
    at += bytes;
    return true;
  }
  int32_t i32() { int32_t v = 0; take(&v, 4); return v; }
  double f64() { double v = 0; take(&v, 8); return v; }
  bool tag(const char* name) {
    if (!good || size - at < 4 || std::memcmp(data + at, name, 4) != 0) return false;
    at += 4;
    return true;
  }
  std::string name() {
    const int32_t length = i32();
    std::string text;
    if (length < 0 || length > 200) { good = false; return text; }
    for (int32_t i = 0; i < length; i++) { uint16_t unit = 0; if (!take(&unit, 2)) break; text.push_back(static_cast<char>(unit)); }
    return text;
  }
};

Vec3 vector(const float* v) { return vec(v[0], v[1], v[2]); }

/** The wire frame of a vector of the game's, as outgoing-race-motion.ts wireVector rounds it. */
void wire(float* out, const Vec3& v) {
  out[0] = static_cast<float>(v.x); out[1] = static_cast<float>(-v.z); out[2] = static_cast<float>(v.y);
}
void wireOrRest(float* out, const Vec3& v, bool rest) {
  if (rest) out[0] = out[1] = out[2] = 0;
  else wire(out, v);
}

/** Null, and nothing to do, outside a multiplayer race. */
MultiplayerRace* multiOf(void* race) { return race ? of(race).multi.get() : nullptr; }

/** The race whose kart carries items, while it runs: one with others or a mission. */
LocalRace* itemsOf(void* race) {
  if (!race || !of(race).fault.empty()) return nullptr;
  Race& r = of(race);
  return r.multi ? static_cast<LocalRace*>(r.multi.get()) : r.solo->options.items ? r.solo.get() : nullptr;
}

bool finite(const float* values, int count) {
  for (int i = 0; i < count; i++) if (!std::isfinite(values[i])) return false;
  return true;
}

/** Item race clocks: the effects count their own milliseconds, which run with the race's. */
int32_t itemRaceTime(const LocalRace& race, double atMs) {
  return static_cast<int32_t>(race.raceTimeOf(race.frameClock) - (race.effects.clockMs - atMs));
}

}  // namespace

KC_API int32_t kc_kart_parameters(const uint8_t* bytes, int32_t size, KcKartParameters* out) {
  if (!bytes || size < 8 || !out) return 0;
  KartReader r{ bytes, static_cast<size_t>(size) };
  // A kart part begins with the last 16 bytes of META; in a whole file the track's name could not hold the tag (UTF-16).
  while (r.at + 4 <= r.size && std::memcmp(bytes + r.at, "VEHI", 4) != 0) r.at++;
  if (!r.tag("VEHI")) return 0;
  double mass = std::nan(""), draftTick = 0, draftFactor = 1;
  const int32_t fields = r.i32();
  if (fields < 0 || fields > 10000) return 0;
  for (int32_t i = 0; i < fields && r.good; i++) {
    const std::string name = r.name();
    const double value = r.f64();
    if (name == "mass") mass = value;
    else if (name == "draftTick" && defined(value)) draftTick = value;
    else if (name == "draftMulAccelFactor" && defined(value)) draftFactor = value;
  }
  double halfWidth = r.f64(), halfLength = r.f64();
  r.f64(); r.f64(); r.f64(); r.i32(); r.i32();
  if (!r.tag("VISU")) return 0;
  r.f64(); r.i32(); r.f64();
  const int32_t clips = r.i32();
  if (clips < 0 || clips > 64) return 0;
  for (int32_t i = 0; i < clips; i++) { r.i32(); r.f64(); }
  if (r.good && r.tag("MULT")) {
    const int32_t count = r.i32();
    if (count < 0 || count > 1000) return 0;
    for (int32_t i = 0; i < count && r.good; i++) {
      const std::string name = r.name();
      const double value = r.f64();
      if (name == "remoteMass") mass = value;
      else if (name == "remoteHalfWidth") halfWidth = value;
      else if (name == "remoteHalfLength") halfLength = value;
    }
  }
  if (!r.good || !(mass > 0) || !(halfWidth > 0) || !(halfLength > 0)) return 0;
  out->mass = static_cast<float>(mass);
  out->halfWidth = static_cast<float>(halfWidth);
  out->halfLength = static_cast<float>(halfLength);
  out->draftTickMs = static_cast<float>(draftTick);
  out->draftFactor = static_cast<float>(draftFactor);
  return 1;
}

KC_API void kc_rotation_of(const float* wxyz, float* rotation9) {
  Quaternion q;
  q.w = wxyz[0]; q.x = wxyz[1]; q.y = wxyz[2]; q.z = wxyz[3];
  const Mat3 m = matrixFromQuaternion(q);
  for (int i = 0; i < 3; i++) copy(rotation9 + 3 * i, m.r[i]);
}

KC_API int32_t kc_race_begin(void* race, const KcRaceOptions* options) {
  lastError.clear();
  Race& r = of(race);
  if (!options || options->mode < KC_MODE_ORDINARY || options->mode > KC_MODE_CITY) { lastError = "no such kind of race"; return 0; }
  MultiplayerOptions chosen;
  chosen.mode = static_cast<RaceMode>(options->mode);
  chosen.starts.swap(r.starts);
  if (options->slot < 0 || options->slot >= (chosen.mode == RaceMode::Brawl ? 50 : 8)) { lastError = "there is no such start place"; return 0; }
  if (chosen.starts.size() != (chosen.mode == RaceMode::Flag || chosen.mode == RaceMode::Deathmatch ? 8u : chosen.mode == RaceMode::Brave ? 2u : 0u)) {
    lastError = "the start places do not belong to this kind of race"; return 0;
  }
  chosen.slot = options->slot;
  chosen.items = options->items != 0;
  chosen.team = options->team != 0;
  chosen.speed = options->speed;
  chosen.adjustFramerate = options->adjustFramerate != 0;
  chosen.itemBoosterFactor = options->itemBoosterFactor;
  chosen.itemBoosterBonusMs = options->itemBoosterBonusMs;
  chosen.autoDualBoost = options->autoDualBoost != 0;
  chosen.scenePhaseMs = of(race).scenePhaseMs;
  try {
    r.multi.reset(new MultiplayerRace(r.scene, chosen));
    if (r.hasCamera) r.multi->motion.setCamera(r.camera);
  } catch (const std::exception& error) {
    lastError = error.what();
    r.scene.frameRoute(r.multi != nullptr);
    return 0;
  }
  r.fault.clear();
  r.multiKeys = r.crashes = 0;
  return 1;
}

KC_API void kc_race_starts(void* race, const double* frames, int32_t count) {
  std::vector<StartFrame>& starts = of(race).starts;
  starts.clear();
  for (int32_t i = 0; i < count && i < 8; i++, frames += 6) {
    StartFrame frame;
    frame.position = vec(frames[0], frames[1], frames[2]);
    frame.forward = vec(frames[3], frames[4], frames[5]);
    starts.push_back(frame);
  }
}

KC_API int32_t kc_race_start_pose(void* race, int32_t slot, float* position, float* right, float* up, float* forward) {
  MultiplayerRace* multi = multiOf(race);
  if (!multi || slot < 0 || slot >= multi->places()) return 0;
  const Body& start = multi->startBody(slot);
  copy(position, multi->startPosition(slot));
  copy(right, start.right); copy(up, start.up); copy(forward, start.forward);
  return 1;
}

KC_API int32_t kc_ray(void* race, const float* origin, const float* movement, int32_t includeWalls, float* point, float* normal) {
  if (!finite(origin, 3) || !finite(movement, 3)) return 0;
  return run(race, [&](Race& r) {
    const RayHit* hit = r.local().track.rayQuery(vector(origin), vector(movement), includeWalls != 0);
    if (!hit) return 0;
    copy(point, hit->point);
    copy(normal, hit->normal);
    return 1;
  });
}

KC_API int32_t kc_route_ahead(void* race, float metres, float* point, float* direction, float* up) {
  if (!std::isfinite(metres)) return 0;
  return run(race, [&](Race& r) {
    const RouteState& route = r.local().track.requireRouteState();
    bool deadEnd = false;
    const RouteSample sample = sampleRouteOf(r.scene.sections, route.section, route.localDistance, metres, 0, &deadEnd);
    if (deadEnd || !sample.sampled) return 0;
    copy(point, sample.point);
    if (direction) copy(direction, sample.direction);
    if (up) copy(up, sample.up);
    return 1;
  });
}

KC_API int32_t kc_race_schedule(void* race, double startAtMs) {
  return runMulti(race, [&](MultiplayerRace& multi) { return multi.schedule(startAtMs); });
}

KC_API void kc_race_end(void* race, double finishDeadlineMs, double raceOverAtMs, int32_t resultsReady) {
  MultiplayerRace* multi = multiOf(race);
  if (!multi) return;
  const auto known = [](double value) { return std::isfinite(value) && value >= 0; };
  multi->acceptEnd(known(finishDeadlineMs), finishDeadlineMs, known(raceOverAtMs), raceOverAtMs, resultsReady != 0);
}

KC_API void kc_race_keys(void* race, double nowMs, uint32_t keys) {
  kc_race_inputs(race, nowMs, keys, nullptr, 0);
}

KC_API void kc_race_inputs(void* race, double nowMs, uint32_t keys, const uint32_t* changes, int32_t count) {
  runMulti(race, [&](MultiplayerRace& multi) {
    const auto events = playerEvents(of(race).multiKeys, keys, changes, count);
    multi.dispatchKeys(nowMs, events.data(), static_cast<int>(events.size()));
  });
}

KC_API void kc_race_key_events(void* race, double nowMs, const int32_t* pairs, int32_t count) {
  runMulti(race, [&](MultiplayerRace& multi) {
    const std::vector<InputEvent> events = eventsOf(pairs, count);
    multi.dispatchKeys(nowMs, events.data(), static_cast<int>(events.size()));
  });
}

KC_API void kc_race_cancel_keys(void* race) {
  runMulti(race, [&](MultiplayerRace& multi) {
    multi.cancelKeys();
    of(race).multiKeys = 0;
  });
}

KC_API void kc_race_peers(void* race, const KcPeer* peers, int32_t count) {
  MultiplayerRace* multi = multiOf(race);
  if (!multi) return;
  std::vector<RemoteKart> karts;
  for (int32_t i = 0; i < count; i++) {
    const KcPeer& peer = peers[i];
    // One bad number would stay in the own kart for the rest of the race.
    if (!finite(peer.position, 24) || !(peer.mass > 0)) continue;
    RemoteKart kart;
    kart.slot = peer.slot;
    kart.body.position = vector(peer.position);
    for (int row = 0; row < 3; row++) kart.body.rotation.r[row] = vector(peer.rotation + 3 * row);
    kart.body.velocity = vector(peer.velocity);
    kart.body.angularVelocity = vector(peer.angularVelocity);
    kart.body.mass = peer.mass; kart.body.halfWidth = peer.halfWidth; kart.body.halfLength = peer.halfLength;
    kart.body.scaleX = peer.scaleX; kart.body.scaleY = peer.scaleY;
    kart.collisionScale = peer.collisionScale;
    karts.push_back(kart);
  }
  multi->setRemotes(karts.data(), static_cast<int>(karts.size()));
}

KC_API int32_t kc_race_scales(void* race, float catchupDrag, float catchupSteering, float draftAcceleration, float chargerDuration) {
  MultiplayerRace* multi = multiOf(race);
  return multi && setVehicleMultiplayerDrivingScales(multi->v, catchupDrag, catchupSteering, draftAcceleration, chargerDuration);
}

KC_API void kc_race_framerate(void* race, float fps) {
  MultiplayerRace* multi = multiOf(race);
  if (multi && std::isfinite(fps)) multi->clientFps = fps;
}

KC_API int32_t kc_race_step(void* race, double nowMs) {
  if (!std::isfinite(nowMs) || nowMs < 0) return 0;
  return runMulti(race, [&](MultiplayerRace& multi) {
    multi.v.runtime.collisionAudioStrength = multi.v.runtime.steeringCollisionAudioGain = 0;  // only kc_sound_state reads them
    multi.step(nowMs);
    return multi.lifecycle.state == RacePhase::Racing || multi.lifecycle.state == RacePhase::PostFinish;
  });
}

KC_API void kc_race_state(void* race, double nowMs, KcRaceState* out) {
  std::memset(out, 0, sizeof(*out));
  MultiplayerRace* multi = multiOf(race);
  if (!multi) return;
  const Runtime& rt = multi->v.runtime;
  const RouteState& route = multi->track.route;
  const auto whole = [](double value) { return static_cast<int32_t>(value); };
  const auto since = [&](double clockMs) { return whole(js::toInt32(js::trunc(nowMs) - clockMs)); };
  out->phase = static_cast<int32_t>(multi->lifecycle.state);
  out->countdownStep = multi->lifecycle.countdownStep;
  out->events = multi->events;
  out->raceMs = whole(multi->raceClockMs(nowMs));
  out->finished = multi->naturallyFinished;
  out->finishMs = multi->lifecycle.state >= RacePhase::PostFinish ? whole(multi->elapsedMs(nowMs)) : 0;
  out->lap = multi->withoutCourse() ? 0 : whole(route.lap); out->laps = whole(multi->laps());
  out->distance = multi->withoutCourse() ? 0 : static_cast<float>(route.distance);
  out->resetPhase = multi->reset.phase;
  out->resetVisible = multi->resetVisible(nowMs);
  out->suspended = multi->reset.phase != 0;
  out->startBoosted = multi->startBoosted;
  out->boosterCount = whole(rt.resultBoosterCount);
  out->bestLapMs = whole(multi->bestLapMs);
  out->lapStartMs = multi->timedLap != 0 ? whole(multi->lapStartedAtMs - multi->lifecycle.startAtMs) : 0;
  out->teamGauge = static_cast<float>(rt.teamGaugeValue);
  out->teamSlotsLeftMs = teamSlotsLeftMs(rt);
  out->teamGaugeFullAgeMs = multi->hasTeamGaugeFull ? since(multi->teamGaugeFullAtMs) : -1;
  out->resetAgeMs = multi->reset.phase != 0 ? (multi->reset.startMs != 0 ? since(multi->reset.startMs) : 0) : -1;
  out->kartHits = static_cast<int32_t>(multi->kartHits);
  out->kartHitStrength = static_cast<float>(multi->kartHitStrength);
}

KC_API double kc_race_distance64(void* race) {
  const MultiplayerRace* multi = multiOf(race);
  return multi && multi->withoutCourse() ? 0 : of(race).local().track.route.distance;
}

// ---------------------------------------------------------------- giants and lives

namespace {
MultiplayerRace* giantsOf(void* race) {
  MultiplayerRace* multi = multiOf(race);
  return multi && multi->options.mode == RaceMode::Giant ? multi : nullptr;
}
/** Null: no such racer. */
GiantKart* giantOf(void* race, int32_t slot) {
  MultiplayerRace* multi = giantsOf(race);
  return !multi || slot < -1 || slot > 7 ? nullptr : slot < 0 ? &multi->giant : &multi->giants[slot];
}
}  // namespace

KC_API int32_t kc_giant_receive(void* race, int32_t slot, int32_t main, int32_t extra, int32_t status, double nowMs) {
  GiantKart* giant = slot < 0 ? nullptr : giantOf(race, slot);
  if (!giant) return 0;
  if (multiOf(race)->giantsCleared) return 1;
  const GiantPacket packet = { main, extra, status };
  if (!giant->follows(packet)) return 0;
  giant->receive(packet, nowMs);
  return 1;
}

KC_API void kc_giant_flatten(void* race, int32_t slot, int32_t mode) {
  GiantKart* giant = slot < 0 ? nullptr : giantOf(race, slot);
  if (giant && !multiOf(race)->giantsCleared) giant->nativeFlattenMode(mode);
}

KC_API void kc_giant_behind(void* race, int32_t behind) { if (GiantKart* giant = giantOf(race, -1)) giant->behind = behind != 0; }
KC_API void kc_giant_over(void* race) { if (MultiplayerRace* multi = giantsOf(race)) multi->giantsOver = true; }

KC_API int32_t kc_giant_state(void* race, int32_t slot, KcGiantState* out) {
  std::memset(out, 0, sizeof(*out));
  const GiantKart* giant = giantOf(race, slot);
  if (!giant) return 0;
  out->main = giant->main; out->extra = giant->extra;
  out->frozen = giant->frozen; out->flattened = giant->flattened();
  copy(out->mainScale, giant->mainScale); copy(out->cameraScale, giant->cameraScale); copy(out->visualScale, giant->publishedScale);
  return 1;
}

KC_API int32_t kc_giant_packets(void* race, int32_t* out, int32_t capacity) {
  GiantKart* giant = giantOf(race, -1);
  if (!giant) return 0;
  const int32_t count = std::min(capacity, static_cast<int32_t>(giant->packets.size()));
  for (int32_t i = 0; i < count; i++) { *out++ = giant->packets[i].main; *out++ = giant->packets[i].extra; *out++ = giant->packets[i].status; }
  giant->packets.erase(giant->packets.begin(), giant->packets.begin() + count);
  return count;
}

KC_API int32_t kc_giant_visuals(void* race, int32_t slot, KcGiantVisual* out, int32_t capacity) {
  GiantKart* giant = giantOf(race, slot);
  if (!giant) return 0;
  const int32_t count = std::min(capacity, static_cast<int32_t>(giant->visuals.size()));
  for (int32_t i = 0; i < count; i++)
    out[i] = { static_cast<int32_t>(giant->visuals[i].kind), giant->visuals[i].cells, static_cast<int32_t>(multiOf(race)->raceTimeOf(giant->visuals[i].atMs)) };
  giant->visuals.erase(giant->visuals.begin(), giant->visuals.begin() + count);
  return count;
}

KC_API void kc_race_life(void* race, int32_t alive, int32_t ended, double fallY, int32_t respawnSlot) {
  if (std::isfinite(fallY)) runMulti(race, [&](MultiplayerRace& multi) { multi.setLife(alive != 0, ended != 0, fallY, respawnSlot); });
}

KC_API int32_t kc_race_fallen(void* race) {
  const MultiplayerRace* multi = multiOf(race);
  return multi && multi->life.pendingFall;
}

KC_API void kc_race_network(void* race, KcNetwork* out) {
  std::memset(out, 0, sizeof(*out));
  MultiplayerRace* multi = multiOf(race);
  if (!multi) return;
  const Vehicle& v = multi->v;
  const Runtime& rt = v.runtime;
  // outgoing-race-motion.ts captureOutgoingMotion
  const bool rest = multi->resetSuspended() || multi->lifecycle.state < RacePhase::Racing;
  const bool special = rt.motionMode != 0;
  wire(out->position, v.body.position);
  const Quaternion q = wireQuaternion(v.body);
  out->rotation[0] = static_cast<float>(q.w); out->rotation[1] = static_cast<float>(q.x);
  out->rotation[2] = static_cast<float>(q.y); out->rotation[3] = static_cast<float>(q.z);
  wireOrRest(out->velocity, v.body.linearVelocity, rest);
  wireOrRest(out->angularVelocity, v.body.angularVelocity, rest);
  wireOrRest(out->force, v.scratch.force, rest || special);
  wireOrRest(out->torque, v.scratch.torque, rest || special);
  // vehicle.js B40, R40 and remote-vehicle-motion.ts VehicleMotionSender
  out->forwardSpeed = static_cast<float>(v.state.forwardSpeed);
  out->rawSteer = static_cast<float>(multi->applied.rawSteer);
  out->tireTransient = static_cast<float>(rt.tireTransient);
  out->collisionStrength = static_cast<float>(multi->sequences.strength);
  out->boosterState = static_cast<int32_t>(rt.physicsState);
  out->visualScaleMode = vehicleVisualScaleMode(v);
  out->landingSequence = counter(multi->sequences.landing);
  out->collisionSequence = counter(multi->sequences.collision);
  out->frontLamp = multi->applied.forward != 0;
  out->rearLamp = multi->applied.reverse != 0;
  out->motorcycle = truthy(v.tuning.motorcycleType);
  out->instantAcceleration = rt.instantAccelerationActive;
  out->lap = multi->withoutCourse() ? 0 : static_cast<int32_t>(multi->track.route.lap);
  out->finished = multi->naturallyFinished;
  out->finishElapsedMs = multi->naturallyFinished ? js::toUint32(multi->lifecycle.finishedElapsedMs) : 0;
  out->resetting = multi->reset.phase != 0 && multi->reset.startMs != 0;
  out->resetStartedAt = out->resetting ? js::toUint32(multi->reset.startMs) : 0;
  out->collisionActive = rt.automaticResetInteractionActive;
  out->collisionScaleX = static_cast<float>(v.scaleX());
  out->collisionScaleY = static_cast<float>(v.scaleY());
  out->physicsState = static_cast<int32_t>(rt.physicsState);
  out->dualMode = static_cast<int32_t>(rt.dualBoosterMode);
  out->dualBoosterState = static_cast<int32_t>(rt.dualBoosterState);
  out->dualTeam = rt.physicsState == 4 || (rt.physicsState == 10 && rt.dualBoosterTeam);
  out->chargerActive = rt.chargerActive;
  out->displaySpeedKmh = static_cast<float>(rt.cachedDisplaySpeedKmh);
  out->dualReadyRemainingMs = static_cast<float>(js::max(0, js::trunc(rt.dualReadyRemainingMs)));
  out->motionMode = static_cast<int32_t>(rt.motionMode);
  copy(out->visualScale, v.state.visualScale);
}

KC_API float kc_team_charge(void* race) {
  MultiplayerRace* multi = multiOf(race);
  return multi ? static_cast<float>(consumeVehicleTeamGaugeCharge(multi->v)) : 0;
}

KC_API void kc_team_gauge(void* race, float target) {
  MultiplayerRace* multi = multiOf(race);
  if (multi) enqueueVehicleTeamGaugeTarget(multi->v, target);
}

// ---------------------------------------------------------------- items

KC_API void kc_item_options(KcItemOptions* out) {
  std::memset(out, 0, sizeof(*out));
  out->afterBoost = 1;
  out->escapeImmunityMs = -1;
  out->escapeMinimumMs = -1;
  out->airMs = -1;
  out->turns = out->height = out->speed = out->acceleration = out->maximumSpeed = std::nanf("");
}

KC_API int32_t kc_item_slots(void* race, const int32_t* items, int32_t count) {
  LocalRace* local = itemsOf(race);
  return local && local->v.itemMode && setVehicleItemSlots(local->v, items, count);
}

KC_API int32_t kc_item_apply(void* race, int32_t kind, float durationMs, const KcItemOptions* given) {
  LocalRace* local = itemsOf(race);
  if (!local || kind < 0 || kind >= KC_EFFECT_KINDS) return 0;
  KcItemOptions options;
  kc_item_options(&options);
  if (given) options = *given;
  ItemEffectOptions chosen;
  chosen.elapsedMs = options.elapsedMs;
  if (options.source != 0) chosen.source = options.source;
  chosen.mode = options.mode == 1 ? ItemReverseMode::ForwardBack : options.mode == 2 ? ItemReverseMode::All : ItemReverseMode::Steering;
  chosen.quick = options.quick != 0;
  chosen.afterBoost = options.afterBoost != 0;
  chosen.extendedAfterBoost = options.afterBoost == 2;
  if (options.escapeImmunityMs >= 0) chosen.escapeImmunityMs = options.escapeImmunityMs;
  if (options.escapeMinimumMs >= 0) chosen.escapeMinimumMs = options.escapeMinimumMs;
  chosen.manualEscape = options.escapeMinimumMs >= -1;
  if (options.direction != 0) chosen.direction = options.direction;
  if (options.airMs >= 0) chosen.airMs = options.airMs;
  chosen.turns = options.turns;
  chosen.height = options.height;
  chosen.speed = options.speed;
  chosen.acceleration = options.acceleration;
  chosen.maximumSpeed = options.maximumSpeed;
  return local->effects.apply(static_cast<ItemEffectKind>(kind), durationMs, chosen);
}

KC_API void kc_item_pull_target(void* race, const float* position) {
  LocalRace* local = itemsOf(race);
  if (!local) return;
  local->effects.hasPullTarget = position && finite(position, 3);
  if (local->effects.hasPullTarget) local->effects.pullTarget = vector(position);
}

KC_API int32_t kc_item_end(void* race, int32_t kind, int32_t source) {
  LocalRace* local = itemsOf(race);
  if (!local || kind < 0 || kind >= KC_EFFECT_KINDS) return 0;
  return source ? local->effects.end(static_cast<ItemEffectKind>(kind), source, true) : local->effects.end(static_cast<ItemEffectKind>(kind));
}

KC_API int32_t kc_item_has_source(void* race, int32_t kind, int32_t source) {
  LocalRace* local = itemsOf(race);
  return local && kind >= 0 && kind < KC_EFFECT_KINDS && local->effects.hasSource(static_cast<ItemEffectKind>(kind), source);
}

KC_API int32_t kc_item_running(void* race, int32_t kind, double* sinceMs, double* lengthMs) {
  const ItemEffects& effects = of(race).local().effects;
  for (const ActiveItemEffect& effect : effects.effects) {
    if (static_cast<int32_t>(effect.kind) != kind) continue;
    *sinceMs = effects.clockMs - effect.startMs;
    *lengthMs = effect.endMs - effect.startMs;
    return 1;
  }
  return 0;
}

KC_API int32_t kc_item_escape_hold(void* race, int32_t delayMs, int32_t useId) {
  LocalRace* local = itemsOf(race);
  return local && local->effects.escapeHold(delayMs, useId ? useId : kNoItemSource);
}

KC_API int32_t kc_item_booster(void* race, int32_t kind, float durationMs) {
  LocalRace* local = itemsOf(race);
  if (!local || !local->v.itemMode || kind < 0 || kind > 2) return 0;
  return startVehicleItemBooster(local->v, static_cast<ItemBoosterKind>(kind), durationMs >= 0, durationMs);
}

KC_API int32_t kc_item_cancel_booster(void* race) {
  LocalRace* local = itemsOf(race);
  return local && local->v.itemMode && cancelVehicleItemBooster(local->v);
}

KC_API void kc_item_state(void* race, KcItemState* out) {
  std::memset(out, 0, sizeof(*out));
  for (int32_t& slot : out->slots) slot = -1;
  const LocalRace& local = of(race).local();
  const Runtime& rt = local.v.runtime;
  const ItemEffects& effects = local.effects;
  if (local.v.itemMode) {
    out->slotCapacity = rt.speedSlotCount;
    for (int i = 0; i < 3 && i < rt.speedSlotCount; i++) out->slots[i] = static_cast<int32_t>(rt.speedSlots[i]);
  }
  out->immune = effects.immune();
  out->canUseItem = effects.canUseItem();
  out->escapeShieldLeftMs = static_cast<int32_t>(js::ceil(effects.escapeShieldRemainingMs()));
  out->escapeBoostLeftMs = static_cast<int32_t>(js::ceil(effects.escapeBoostRemainingMs()));
  for (int kind = 0; kind < KC_EFFECT_KINDS; kind++) {
    const ItemEffectKind effect = static_cast<ItemEffectKind>(kind);
    // At least 1 while it runs: 0 says "not running".
    out->leftMs[kind] = effects.has(effect) ? static_cast<int32_t>(js::max(1, js::ceil(js::min(effects.remainingMs(effect), 1e9)))) : 0;
  }
  out->steeringInverted = effects.steeringInverted();
  out->forwardBackSwapped = effects.forwardBackSwapped();
  out->held = effects.holdsBody();
  out->physicsState = static_cast<int32_t>(rt.physicsState);
  if (const ItemEffectBasis* basis = effects.cameraBasis()) {
    out->hasCameraBasis = 1;
    copy(out->cameraRight, basis->right);
    copy(out->cameraForward, basis->forward);
    copy(out->cameraUp, basis->up);
  }
}

KC_API int32_t kc_item_events(void* race, KcItemEvent* out, int32_t capacity) {
  LocalRace& local = of(race).local();
  std::vector<ItemEffectEvent>& events = local.effects.events;
  int32_t count = 0;
  for (; count < capacity && count < static_cast<int32_t>(events.size()); count++) {
    const ItemEffectEvent& event = events[static_cast<size_t>(count)];
    out[count].kind = static_cast<int32_t>(event.kind);
    out[count].phase = event.end;
    out[count].atMs = itemRaceTime(local, event.atMs);
    out[count].reason = static_cast<int32_t>(event.reason);
  }
  events.erase(events.begin(), events.begin() + count);
  return count;
}

KC_API int32_t kc_item_presses(void* race, KcItemPress* out, int32_t capacity) {
  LocalRace& local = of(race).local();
  std::vector<ItemDirectionPress>& presses = local.effects.directionPresses;
  int32_t count = 0;
  for (; count < capacity && count < static_cast<int32_t>(presses.size()); count++) {
    out[count].direction = static_cast<int32_t>(presses[static_cast<size_t>(count)].direction);
    out[count].atMs = itemRaceTime(local, presses[static_cast<size_t>(count)].atMs);
  }
  presses.erase(presses.begin(), presses.begin() + count);
  return count;
}

// ---------------------------------------------------------------- 卡丁城

static CityPose cityPoseOf(const double* pose) { return { pose[0], pose[1], pose[2], pose[3] }; }

/** runMulti in the city; nothing in another race. */
template <typename Part> static auto runCity(void* race, Part part) -> decltype(part(*of(race).multi)) {
  using Answer = decltype(part(*of(race).multi));
  return runMulti(race, [&](MultiplayerRace& multi) { return multi.options.mode == RaceMode::City ? part(multi) : Answer(); });
}

KC_API void kc_city_map(void* race, double offsetX, double offsetZ, double seaLevel, const double* roads, int32_t roadCount, const int32_t* kerbs, int32_t kerbCount) {
  runCity(race, [&](MultiplayerRace& multi) {
    City& city = multi.city;
    city.offsetX = offsetX; city.offsetZ = offsetZ; city.seaLevel = seaLevel;
    city.roads.clear();
    for (int32_t i = 0; i < roadCount; i++, roads += 5) city.roads.push_back({ roads[0], roads[1], roads[2], roads[3], roads[4] });
    std::vector<uint32_t>& stamps = of(race).scene.obbStamp;
    for (int32_t i = 0; i < kerbCount; i++) if (kerbs[i] >= 0 && static_cast<size_t>(kerbs[i]) < stamps.size()) stamps[static_cast<size_t>(kerbs[i])] = Scene::NO_BOX;
  });
}

KC_API void kc_city_teleport(void* race, const double* pose) { runCity(race, [&](MultiplayerRace& multi) { multi.teleport(cityPoseOf(pose)); }); }

KC_API void kc_city_pose(void* race, double* pose, int32_t respawn) {
  const MultiplayerRace* multi = multiOf(race);
  const CityPose at = !multi || multi->options.mode != RaceMode::City ? CityPose() : respawn ? multi->respawn : multi->cityPose();
  pose[0] = at.x; pose[1] = at.y; pose[2] = at.z; pose[3] = at.heading;
}

KC_API void kc_city_lock(void* race, int32_t locked) { runCity(race, [&](MultiplayerRace& multi) { multi.v.runtime.raceMotionLocked = locked != 0; }); }
KC_API void kc_city_tank(void* race, int32_t empty) { runCity(race, [&](MultiplayerRace& multi) { multi.emptyTank = empty != 0; }); }
KC_API void kc_city_release(void* race) { runCity(race, [](MultiplayerRace& multi) { hardCancelVehicleControls(multi.v); }); }

KC_API int32_t kc_city_kart(void* race, const uint8_t* part, int32_t size) {
  lastError.clear();
  const int32_t changed = runCity(race, [&](MultiplayerRace& multi) {
    try {
      // Read through before the city's own scene is touched.
      const size_t bytes = static_cast<size_t>(std::max(size, 0));
      Scene other;
      readSceneKart(part, bytes, other);
      readSceneKart(part, bytes, of(race).scene);
    } catch (const std::exception& error) { lastError = error.what(); return 0; }
    multi.changeKart();
    return 1;
  });
  if (!changed && lastError.empty()) lastError = of(race).fault.empty() ? "there is no city" : of(race).fault;
  return changed;
}

KC_API int32_t kc_city_ground(void* race, double x, double z, double hintY, double* y) {
  return run(race, [&](Race& r) { return City::groundHeightAt(r.local().track, x, z, hintY, y); });
}

KC_API int32_t kc_city_foot(void* race, double* state, double forward, double turn, int32_t run, double seconds, double* speed) {
  *speed = 0;
  return runCity(race, [&](MultiplayerRace& multi) {
    City::Foot foot;
    foot.x = state[0]; foot.y = state[1]; foot.z = state[2]; foot.yaw = state[3];
    multi.city.stepFoot(multi.track, foot, forward, turn, run != 0, seconds);
    state[0] = foot.x; state[1] = foot.y; state[2] = foot.z; state[3] = foot.yaw;
    *speed = foot.speed;
    return foot.moving ? foot.running ? 3 : 1 : 0;
  });
}

KC_API int32_t kc_struct_size(int32_t index) {
  static const size_t sizes[] = { sizeof(KcState), sizeof(KcRaceOptions), sizeof(KcKartParameters), sizeof(KcPeer), sizeof(KcRaceState),
    sizeof(KcNetwork), sizeof(KcItemOptions), sizeof(KcItemState), sizeof(KcItemEvent), sizeof(KcItemPress), sizeof(KcTrackState),
    sizeof(KcGiantState), sizeof(KcGiantVisual), sizeof(KcSoundState), sizeof(KcFormulaState), sizeof(KcFormulaNpc), sizeof(KcMission), sizeof(KcEntered), sizeof(KcRival) };
  return index >= 0 && index < 19 ? static_cast<int32_t>(sizes[index]) : 0;
}
