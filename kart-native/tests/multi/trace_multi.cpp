// The C++ side of the multiplayer parity check: drives one racer through the plugin's own C interface with the script
// tools/trace-multi.ts wrote (what the web client's race gave to this racer's physics) and writes the same row of
// numbers after every tick.   trace-multi <scene.kns> <racer.script> <out.bin>
//   trace-multi --clearance <scene.kns> <out.bin>     the reset clearance alone, for tests/multi/clearance.py
// The values come from the race itself and, for the net.* and fx.* fields, from the C structs the game reads.
#include <algorithm>
#include <cinttypes>
#include <clocale>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <memory>
#include <string>
#include <vector>
#ifndef KC_SOURCE
#define KC_SOURCE "../../../kart-client/native/kart_client.cpp"
#endif
#define private public
#define protected public
#include KC_SOURCE
#undef private
#undef protected

namespace {

std::vector<double> row;
/** The slots of the other racers of a giant race. */
std::vector<int> others;
/** 卡丁城 (tools/head-city.ts): its map, and the walker with his last step. */
struct { bool moved = false; double resets = 0; double head[3]; std::vector<double> roads; std::vector<int32_t> kerbs; bool made = false; double foot[4], speed = 0; int32_t step = 0; } town;
void put(double value) { row.push_back(value != value ? std::nan("") : value); }
void put(const Vec3& v) { put(v.x); put(v.y); put(v.z); }
template <typename T> void putList(const T* values, int count) { for (int i = 0; i < count; i++) put(static_cast<double>(values[i])); }

struct Hash {
  uint32_t a = 2166136261u, b = 0x9e3779b9u;
  void mix(double value) {
    uint32_t words[2] = { 0, 0x7ff80000u };
    if (value == value) std::memcpy(words, &value, 8);
    a = (a ^ words[0]) * 16777619u; a = (a ^ words[1]) * 16777619u;
    b = (b ^ words[1]) * 2246822519u; b = (b ^ words[0]) * 3266489917u;
  }
  void write() const { put(a); put(b); }
};

struct Line {
  const char* at;
  double number() { char* end; const uint64_t raw = std::strtoull(at, &end, 16); at = end; double v; std::memcpy(&v, &raw, 8); return v; }
  int whole() { char* end; const long v = std::strtol(at, &end, 10); at = end; return static_cast<int>(v); }
  bool more() { while (*at == ' ') at++; return *at && *at != '\n'; }
  float single() { return static_cast<float>(number()); }
};

/** What the client of a room race reads is part of every row (tools/trace-room.ts); then somebody hears the race, too. */
bool shown = false;

void trace(void* race, double now, bool hasEffects, double opResults, double teamCharge) {
  MultiplayerRace& m = *multiOf(race);
  const Vehicle& v = m.v;
  const Runtime& rt = v.runtime;
  const State& st = v.state;
  row.clear();
  put(now);
  put(v.body.position); put(v.body.linearVelocity); put(v.body.angularVelocity);
  put(v.body.right); put(v.body.forward); put(v.body.up);
  // The plugin forgets a collision's sound with every step; in the web's race, which nobody hears, the loudest crash and the last scrape stay.
  static std::map<const void*, std::pair<double, double>> sounds;
  auto& [loudest, scraped] = sounds[race];
  if (m.options.mode == RaceMode::City && (town.moved || town.resets != m.resets)) { loudest = scraped = 0; town.moved = false; town.resets = m.resets; }
  double numbers[kRuntimeNumbers];
  std::copy(rt.numbers(), rt.numbers() + kRuntimeNumbers, numbers);
  double &crash = numbers[&rt.collisionAudioStrength - rt.numbers()], &scrape = numbers[&rt.steeringCollisionAudioGain - rt.numbers()];
  if (!shown) {
    crash = loudest = std::max(loudest, crash);
    scrape = scraped = scrape != 0 ? scrape : scraped;
  }
  putList(numbers, kRuntimeNumbers); putList(rt.flags(), kRuntimeFlags);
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
  const RouteState& route = m.track.requireRouteState();
  put(route.section); put(route.lap); put(route.localDistance); put(route.completedDistance); put(route.distance);
  double triangles, hashA, hashB;
  m.motion.obstacles.digest(&triangles, &hashA, &hashB);
  put(triangles); put(hashA); put(hashB);
  put(m.animation.state);

  put(static_cast<int>(m.lifecycle.state)); put(m.lifecycle.countdownStep); put(m.lifecycle.startAtMs); put(m.lifecycle.finishedElapsedMs);
  put(m.reset.phase); put(m.reset.startMs); put(m.lowSpeedResetStartedAt); put(m.resets);
  put(m.naturallyFinished); put(m.startBoosted); put(m.elapsedMs(now)); put(m.resetVisible(now));
  put(m.timedLap); put(m.bestLapMs); put(m.lapStartedAtMs);
  put(m.lifecycle.finishSignalAtMs); put(m.lifecycle.raceOverAtMs); put(m.lifecycle.raceOverShown);
  put(m.events & (65536 | 4096 | 32768 | 8192 | 16384 | 128 | 2048)); put(m.kartHitStrength); put(opResults); put(teamCharge);
  const DrivingInput input = m.acc.snapshot();
  put(input.forward); put(input.reverse); put(input.steer); put(input.rawSteer); put(input.steeringInverted);
  put(input.rawDriftHeld); put(input.derivedDriftHeld); put(input.actionMarkerWord);

  KcNetwork net;
  kc_race_network(race, &net);
  putList(net.position, 3); putList(net.rotation, 4); putList(net.velocity, 3); putList(net.angularVelocity, 3);
  putList(net.force, 3); putList(net.torque, 3);
  put(net.forwardSpeed); put(net.rawSteer); put(net.tireTransient); put(net.collisionStrength); put(net.boosterState); put(net.visualScaleMode);
  put(static_cast<uint32_t>(net.landingSequence)); put(static_cast<uint32_t>(net.collisionSequence));
  put(net.frontLamp); put(net.rearLamp); put(net.motorcycle); put(net.instantAcceleration);
  put(net.collisionActive); put(net.collisionScaleX); put(net.collisionScaleY);
  put(net.physicsState); put(net.displaySpeedKmh); put(net.dualMode); put(net.dualBoosterState); put(net.dualReadyRemainingMs);
  put(net.dualTeam); put(net.chargerActive); put(net.motionMode); putList(net.visualScale, 3);
  put(net.resetStartedAt); put(net.lap); put(net.finishElapsedMs);

  float ahead[9] = {}, hit[6] = { 0, 0, 0, 0, 0, 0 };
  put(kc_route_ahead(race, 37.5f, ahead, ahead + 3, ahead + 6)); putList(ahead, 9);
  const float from[3] = { static_cast<float>(v.body.position.x), static_cast<float>(v.body.position.y + 1.5), static_cast<float>(v.body.position.z) };
  const float toward[3] = { static_cast<float>(v.body.forward.x * 12), -3, static_cast<float>(v.body.forward.z * 12) };
  static int calls = 0;
  put(kc_ray(race, from, toward, calls++ % 2, hit, hit + 3)); putList(hit, 6);

  const ItemEffects none(m.v);
  const ItemEffects& e = hasEffects ? m.effects : none;
  KcItemState items;
  kc_item_state(race, &items);
  if (!hasEffects) { items = KcItemState(); items.canUseItem = 1; }
  put(e.clockMs); put(e.escapeShieldEndMs); put(e.escapeBoostEndMs); put(e.appliedDriveScale); put(e.appliedDragScale);
  put(e.hasPendingImpact ? e.pendingImpactStrength : 0); put(e.crushResetRequested);
  put(items.immune); put(items.canUseItem); put(items.steeringInverted); put(items.forwardBackSwapped); put(items.held);
  put(items.escapeShieldLeftMs); put(items.escapeBoostLeftMs);
  for (int kind = 0; kind < kItemEffectKinds; kind++) {
    if (static_cast<ItemEffectKind>(kind) == ItemEffectKind::Hold) {
      size_t holds = 0;
      for (const ActiveItemEffect& effect : e.effects) if (effect.kind == ItemEffectKind::Hold) holds = effect.sources.size();
      put(static_cast<double>(holds));
    }
    put(items.leftMs[kind]);
    Hash hash;
    for (const ActiveItemEffect& effect : e.effects) {
      if (static_cast<int>(effect.kind) != kind) continue;
      // As the picture asks for them; the clock counts whole milliseconds, so nothing is lost.
      double since = 0, length = 0;
      kc_item_running(race, kind, &since, &length);
      for (double value : { e.clockMs - since, e.clockMs - since + length, effect.direction, effect.turns, effect.height, effect.airMs, effect.escapeImmunityMs,
        effect.escaped ? 1.0 : 0.0, effect.afterBoost ? 1.0 : 0.0, effect.manualEscape ? effect.escapeMinimumMs : std::nan(""), effect.anchor.x, effect.anchor.y, effect.anchor.z, effect.basis.right.x,
        effect.basis.forward.y, effect.basis.up.z, effect.acceleration, effect.maximumSpeed, effect.hasSpeed ? effect.speed : std::nan(""),
        static_cast<double>(effect.sources.size()) }) hash.mix(value);
      for (const ActiveItemEffect::Source& source : effect.sources) {
        hash.mix(source.key == kNoItemSource ? 0 : source.key); hash.mix(source.endMs); hash.mix(static_cast<int>(source.mode));
      }
    }
    hash.write();
  }
  Hash events, presses;
  for (const ItemEffectEvent& event : e.events) {
    events.mix(static_cast<int>(event.kind)); events.mix(event.end); events.mix(event.atMs); events.mix(static_cast<int>(event.reason));
  }
  for (const ItemDirectionPress& press : e.directionPresses) { presses.mix(static_cast<int>(press.direction)); presses.mix(press.atMs); }
  put(static_cast<double>(e.events.size())); events.write(); put(static_cast<double>(e.directionPresses.size())); presses.write();
#ifdef KC_TRACKS
  trackAndRace(m);
#endif
  if (m.options.mode == RaceMode::Giant) for (int slot = -1; slot < 8; slot++) {
    KcGiantState giant;
    const bool there = slot < 0 || std::any_of(others.begin(), others.end(), [&](int one) { return one == slot; });
    if (!there || !kc_giant_state(race, slot, &giant)) continue;
    put(giant.main); put(giant.extra); put(giant.frozen); put(giant.flattened);
    putList(giant.mainScale, 3); putList(giant.cameraScale, 3); putList(giant.visualScale, 3);
  }
  if (m.options.mode == RaceMode::Deathmatch) put(kc_race_fallen(race));
  if (m.options.mode == RaceMode::City) {
    double pose[4], ground = 0;
    for (int respawn : { 0, 1 }) { kc_city_pose(race, pose, respawn); putList(pose, 4); }
    putList(town.foot, 4); put(town.speed); put(town.step & 1); put(town.step >> 1);
    const Vec3& p = v.body.position;
    put(kc_city_ground(race, p.x + 3, p.z - 3, f32(p.y), &ground)); put(ground);
  }
}

/** The poses of tools/trace-clearance.ts. */
int clearance(const char* scenePath, const char* outPath) {
  Scene scene;
  loadScene(scenePath, scene);
  std::FILE* out = std::fopen(outPath, "wb");
  if (!scene.supported || !out) return 3;
  MultiplayerRace race(scene, MultiplayerOptions());
  double now = 10000;
  race.motion.obstacles.reset(10032);
  for (int round = 0; round < 3; round++) for (const RouteSection& section : scene.sections) {
    now += 1008 + 16 * round;
    if (section.frames.empty()) continue;
    const RouteFrame& first = section.frames[0];
    const Vec3 p = vec(first.position.x, f32(first.position.y + 0.5), first.position.z);
    if (!race.motion.obstacles.empty()) {
      race.motion.obstacles.beforeStep();
      race.motion.obstacles.updateWorldObstacles(now, p); race.motion.obstacles.registerWorldObstaclePair(p); race.motion.obstacles.commitWorldObstacleSnapshot();
      race.motion.obstacles.afterStep(now);
    }
    const Vec3 up = first.up, forward = first.forward;
    const Vec3 right = vec(up.y * forward.z - up.z * forward.y, up.z * forward.x - up.x * forward.z, up.x * forward.y - up.y * forward.x);
    const double ahead = f32(0.10000000149011612);
    for (double aside : { 0, 2, -2, 4, -4, 6, -6, 9, -9 }) {
      ResetPose pose;
      pose.position = vec(f32(f32(first.position.x + f32(forward.x * ahead)) + f32(right.x * aside)),
        f32(f32(first.position.y + f32(forward.y * ahead)) + f32(right.y * aside)),
        f32(f32(first.position.z + f32(forward.z * ahead)) + f32(right.z * aside)));
      pose.forward = forward; pose.up = up;
      const ResetPose clear = clearResetPose(race.track, race.motion.obstacles, race.v, section, pose);
      row.clear(); put(clear.position); put(clear.forward); put(clear.up);
      std::fwrite(row.data(), sizeof(double), row.size(), out);
    }
  }
  std::fclose(out);
  return 0;
}

}  // namespace

int main(int argc, char** argv) {
  if (argc == 4 && std::strcmp(argv[1], "--clearance") == 0) return clearance(argv[2], argv[3]);
  if (argc < 4) { std::fprintf(stderr, "usage: trace-multi <scene.kns> <racer.script> <out.bin>\n"); return 2; }
  void* race = kc_create(argv[1]);
  if (!race) { std::fprintf(stderr, "%s\n", kc_last_error()); return 3; }
  std::FILE* in = std::fopen(argv[2], "r");
  std::FILE* out = std::fopen(argv[3], "wb");
  if (!in || !out) { std::fprintf(stderr, "cannot open the script or the output\n"); return 2; }
  static char text[65536];
  double now = 0;
  uint32_t opResults = 0;
  bool hasEffects = false, takeCharge = false, takeEvents = false;
  std::string camera;
  std::vector<KcPeer> peers;
  std::vector<double> starts;
  int behind = 0;
  size_t width = 0, rows = 0;
  const auto result = [&](int32_t value) { opResults = opResults * 31u + (value ? 2u : 1u); };
  while (std::fgets(text, sizeof(text), in)) {
    Line line = { text + 1 };
    switch (text[0]) {
      case 'H': {
        KcRaceOptions options = {};
        options.slot = line.whole(); options.items = line.whole(); options.team = line.whole(); options.speed = line.whole();
        options.adjustFramerate = line.whole(); hasEffects = line.whole() != 0; options.itemBoosterBonusMs = line.whole();
        options.autoDualBoost = 1;
        if (line.more()) options.mode = line.whole();
        if (!starts.empty()) kc_race_starts(race, starts.data(), static_cast<int32_t>(starts.size() / 6));
#ifndef KC_TRACKS
        // Where trace-multi.ts puts the obstacles of the trainer's web client at GO: START_OBSTACLE_PHASE_MS less a tick.
        kc_set_scene_phase(race, 448);
#endif
        if (!kc_race_begin(race, &options)) { std::fprintf(stderr, "%s\n", kc_last_error()); return 3; }
#ifdef KC_TRACKS
        turnCamera(multiOf(race)->motion, nullptr);
#endif
        break;
      }
      case 'N': for (int left = 6 * line.whole(); left > 0; left--) starts.push_back(line.number()); break;
      case 'g': {
        const int slot = line.whole(), main = line.whole(), extra = line.whole(), status = line.whole();
        if (!kc_giant_receive(race, slot, main, extra, status, line.number())) { std::fprintf(stderr, "a giant's state was refused\n"); return 3; }
        break;
      }
      case 'f': { const int slot = line.whole(); kc_giant_flatten(race, slot, line.whole()); break; }
      case 'b': behind = line.whole(); kc_giant_behind(race, behind > 0); break;
      case 'o': kc_giant_over(race); break;
      case 'm': for (double& value : town.head) value = line.number(); break;
      case 'j': for (int left = 5 * line.whole(); left > 0; left--) town.roads.push_back(line.number()); break;
      case 'k': for (int left = line.whole(); left > 0; left--) town.kerbs.push_back(line.whole()); break;
      case 't': {
        if (!town.made) kc_city_map(race, town.head[0], town.head[1], town.head[2], town.roads.data(), static_cast<int32_t>(town.roads.size() / 5), town.kerbs.data(), static_cast<int32_t>(town.kerbs.size()));
        town.made = true;
        double pose[4];
        for (double& value : pose) value = line.number();
        kc_city_teleport(race, pose);
        town.moved = true;
        break;
      }
      case 'l': kc_city_lock(race, line.whole()); break;
      case 'e': kc_city_tank(race, line.whole()); break;
      case 'h': kc_city_release(race); break;
      case 'q': {
        if (!line.more()) { multiOf(race)->changeKart(); break; }
        // The other kart's part of a scene file lies beside the script.
        const std::string part = std::string(argv[2], std::strrchr(argv[2], '/') + 1) + std::to_string(line.whole()) + ".part";
        std::FILE* file = std::fopen(part.c_str(), "rb");
        std::vector<uint8_t> bytes(1 << 20);
        if (file) { bytes.resize(std::fread(bytes.data(), 1, bytes.size(), file)); std::fclose(file); }
        if (!file || !kc_city_kart(race, bytes.data(), static_cast<int32_t>(bytes.size()))) { std::fprintf(stderr, "%s: %s\n", part.c_str(), kc_last_error()); return 3; }
        break;
      }
      case 'u': for (double& value : town.foot) value = line.number(); break;
      case 'w': {
        const double forward = line.number(), turn = line.number();
        const int run = line.whole();
        town.step = kc_city_foot(race, town.foot, forward, turn, run, line.number(), &town.speed);
        break;
      }
      case 'M': for (int left = line.whole(); left > 0; left--) others.push_back(line.whole()); break;
      case 'd': { const int alive = line.whole(), ended = line.whole(); const double fallY = line.number(); kc_race_life(race, alive, ended, fallY, line.whole()); break; }
      case 'T': now = line.number(); peers.clear(); break;
      case 'S': if (!kc_race_schedule(race, line.number())) { std::fprintf(stderr, "the start time was refused\n"); return 3; } break;
      case 'E': {
        const double deadline = line.number(), over = line.number();
        kc_race_end(race, deadline == deadline ? deadline : -1, over == over ? over : -1, line.whole());
        break;
      }
      case 'G': kc_team_gauge(race, line.single()); break;
      case 'F': kc_race_framerate(race, line.single()); break;
      case 'Y': takeCharge = true; break;
      case 'C': kc_race_cancel_keys(race); break;
      case 'K': {
        std::vector<int32_t> pairs(static_cast<size_t>(2 * line.whole()));
        for (int32_t& value : pairs) value = line.whole();
        kc_race_key_events(race, now, pairs.data(), static_cast<int32_t>(pairs.size() / 2));
        break;
      }
      case 'y': kc_race_keys(race, now, static_cast<uint32_t>(line.whole())); break;
      case 's': shown = true; break;
      case 'R': kc_rescue(race); break;
      case 'P': {
        KcPeer peer;
        peer.slot = line.whole();
        for (float* value = peer.position; value <= &peer.collisionScale; value++) *value = line.single();
        peers.push_back(peer);
        break;
      }
      case 'L': {
        const float drag = line.single(), steering = line.single(), draft = line.single(), charger = line.single();
        kc_race_scales(race, drag, steering, draft, charger);
        break;
      }
      case 'V': {
        std::vector<int32_t> slots(static_cast<size_t>(line.whole()));
        for (int32_t& value : slots) value = line.whole();
        kc_item_slots(race, slots.data(), static_cast<int32_t>(slots.size()));
        result(1);
        break;
      }
      case 'B': { const int kind = line.whole(); result(kc_item_booster(race, kind, static_cast<float>(line.whole()))); break; }
      case 'U': multiOf(race)->effects.requestCrushReset(); break;
      case 'Q': result(kc_item_cancel_booster(race)); break;
      case 'X': { const int kind = line.whole(); result(kc_item_end(race, kind, line.whole())); break; }
      case 'J': { const int delay = line.whole(); result(kc_item_escape_hold(race, delay, line.whole())); break; }
      case 'D': {
        KcItemEvent events[64]; KcItemPress presses[64];
        while (kc_item_events(race, events, 64) == 64) {}
        while (kc_item_presses(race, presses, 64) == 64) {}
        break;
      }
#ifdef KC_TRACKS
      case 'A': placeKart(*multiOf(race), line.at); break;
      case 'O': camera = line.at; break;
#endif
      // In this tick the picture takes the item events, as it does for the traps of a track.
      case 'W': takeEvents = true; break;
      case 'Z':
        if (line.more()) { float at[3]; for (float& value : at) value = line.single(); kc_item_pull_target(race, at); }
        else kc_item_pull_target(race, nullptr);
        break;
      case 'I': {
        KcItemOptions o;
        kc_item_options(&o);
        const int kind = line.whole();
        const float duration = static_cast<float>(line.whole());
        o.elapsedMs = line.whole(); o.source = line.whole(); o.mode = line.whole(); o.quick = line.whole(); o.afterBoost = line.whole();
        o.escapeImmunityMs = line.whole(); o.escapeMinimumMs = line.whole(); o.direction = line.whole(); o.airMs = line.whole();
        o.turns = line.single(); o.height = line.single(); o.speed = line.single(); o.acceleration = line.single(); o.maximumSpeed = line.single();
        result(kc_item_apply(race, kind, duration, &o));
        break;
      }
      case '.':
        kc_race_peers(race, peers.data(), static_cast<int32_t>(peers.size()));
        kc_race_step(race, now);
        // The web gives up here, too, and says why (tools/trace-room.ts).
        if (const char* fault = kc_fault(race)) {
          std::string told = std::fgets(text, sizeof(text), in) ? text : "";
          if (!told.empty() && told.back() == '\n') told.pop_back();
          if (told == std::string("x ") + fault) break;
          std::fprintf(stderr, "the engine gave up after %zu rows: %s; the web: %s\n", rows, fault, told.c_str());
          return 3;
        }
        if (takeEvents) { KcItemEvent events[64]; while (kc_item_events(race, events, 64) == 64) {} takeEvents = false; }
#ifdef KC_TRACKS
        turnCamera(multiOf(race)->motion, camera.c_str());
#endif
        trace(race, now, hasEffects, opResults, takeCharge ? kc_team_charge(race) : 0);
#ifdef KC_TRACKS
        if (shown) shownRace(race, now);
#endif
        takeCharge = false;
        if (rows && row.size() != width) { std::fprintf(stderr, "rows differ in length\n"); return 3; }
        width = row.size(); rows++;
        std::fwrite(row.data(), sizeof(double), width, out);
        break;
      case 'x': std::fprintf(stderr, "only the web gave up after %zu rows: %s", rows, text + 2); return 3;
      default: std::fprintf(stderr, "unknown script line %s", text); return 2;
    }
  }
  std::fclose(in); std::fclose(out);
  std::printf("rows=%zu width=%zu\n", rows, width);
  kc_destroy(race);
  return 0;
}
