// The native env server: the same command line and the same KRL1 protocol as bench/env-server.ts, in front of a
// scene file written by tools/dump-scene.ts.
//
//   kart-native-env <scene.kns> <track.1s> <param.xml> <numEnvs> <seed> <train|eval|bench> [repeat=2] [maxSteps=1000] ...
//   kart-native-env --trace <trace.txt> <actions.bin> <scene.kns> <track.1s> ...   every tick as text, for tests/
//   kart-native-env --replay <scene.kns> <edges.txt> <states.txt> [auto|keys|assist] [physicsVersion=1]
//   kart-native-env --info <scene.kns>                                              what the scene holds
//
// Protocol: on start the server writes a header ("KRL1", int32 numEnvs, int32 obsDim, int32 nActions, float32 lapLength).
//   'R'               -> float32[numEnvs*obsDim]                      (reset all)
//   'S' + numEnvs u8  -> float32[numEnvs*(2*obsDim + 6)]              (step all)
//   'T'               -> int32 count, float32[count]                  (telemetry of the first race's last episode)
//   'Q'               -> exit
#include "rl.h"

#include <chrono>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

using namespace kart;

namespace {

/** JavaScript Number(text) for the decimal strings a command line carries. */
double jsNumber(const char* text) {
  std::string s(text);
  size_t begin = 0, end = s.size();
  while (begin < end && (s[begin] == ' ' || (s[begin] >= 9 && s[begin] <= 13))) begin++;
  while (end > begin && (s[end - 1] == ' ' || (s[end - 1] >= 9 && s[end - 1] <= 13))) end--;
  s = s.substr(begin, end - begin);
  if (s.empty()) return 0;
  if (s == "Infinity" || s == "+Infinity") return HUGE_VAL;
  if (s == "-Infinity") return -HUGE_VAL;
  size_t i = 0;
  if (s[i] == '+' || s[i] == '-') i++;
  size_t digits = 0;
  while (i < s.size() && s[i] >= '0' && s[i] <= '9') { i++; digits++; }
  if (i < s.size() && s[i] == '.') { i++; while (i < s.size() && s[i] >= '0' && s[i] <= '9') { i++; digits++; } }
  if (digits == 0) return std::nan("");
  if (i < s.size() && (s[i] == 'e' || s[i] == 'E')) {
    i++;
    if (i < s.size() && (s[i] == '+' || s[i] == '-')) i++;
    size_t exponent = 0;
    while (i < s.size() && s[i] >= '0' && s[i] <= '9') { i++; exponent++; }
    if (exponent == 0) return std::nan("");
  }
  if (i != s.size()) return std::nan("");
  return std::strtod(s.c_str(), nullptr);
}

struct Args {
  std::vector<const char*> values;
  bool has(size_t index) const { return index < values.size(); }
  /** Number(arg ?? fallback) */
  double number(size_t index, double fallback) const { return has(index) ? jsNumber(values[index]) : fallback; }
  /** Number(arg || 0) */
  double numberOrZero(size_t index) const { return has(index) && values[index][0] ? jsNumber(values[index]) : 0; }
  bool is(size_t index, const char* text) const { return has(index) && std::strcmp(values[index], text) == 0; }
};

[[noreturn]] void refuse(const char* message) {
  std::fprintf(stderr, "kart-native: %s\n", message);
  std::exit(1);
}

PhysicsVersion parsePhysicsVersion(const char* value) {
  if (std::strcmp(value, "1") == 0) return PhysicsVersion::Legacy;
  if (std::strcmp(value, "2") == 0) return PhysicsVersion::Current;
  refuse("physicsVersion must be 1 or 2");
}

struct Server {
  Scene scene;
  Rng rng;
  WeakSpots weakSpots;
  bool hasWeakSpots = false;
  std::vector<RlEnv> envs;
  int N = 8;
  double repeat = 2;
  std::string mode;
  double weakStartProb = 0, ksvStartProb = 0;

  void setup(const char* scenePath, const Args& a) {
    loadScene(scenePath, scene);
    if (!scene.supported) {
      std::fprintf(stderr, "kart-native: this race needs the JS engine (%s)\n", scene.unsupportedReason.c_str());
      std::exit(3);
    }
    mode = a.has(4) ? a.values[4] : "";
    // The ghost file of an evaluation race (KART_KSV) is written by the JS env server only.
    if (mode == "eval" && std::getenv("KART_KSV") && std::getenv("KART_KSV")[0]) {
      std::fprintf(stderr, "kart-native: saving a ghost file (KART_KSV) needs the JS engine\n");
      std::exit(3);
    }
    const double n = a.number(2, 8);
    if (!(n >= 1 && n <= 4096) || n != js::trunc(n)) refuse("the number of races must be 1..4096");
    N = static_cast<int>(n);
    repeat = a.number(5, 2);
    const double maxSteps = a.number(6, 1000);
    const bool evalMode = mode == "eval";
    rng.seed = js::toUint32(a.number(3, 1) * 2654435761.0);
    const double ksvTimeReward = a.number(32, 0), ksvRouteReward = a.number(33, 0);
    if (!scene.ksv.present && (ksvTimeReward > 0 || ksvRouteReward > 0)) refuse("KSV reward weights were set without a reference file");
    ksvStartProb = a.numberOrZero(36);
    if (!(ksvStartProb >= 0 && ksvStartProb <= 1)) refuse("KSV start share must be between 0 and 1");
    if (ksvStartProb > 0 && (!scene.ksv.present || scene.ksv.starts.empty())) refuse("KSV starts were asked for, but the reference file has none");
    weakStartProb = a.numberOrZero(37);
    if (!(weakStartProb >= 0 && weakStartProb <= 1)) refuse("Weak-section start share must be between 0 and 1");
    if (!(repeat >= 1) || repeat != js::trunc(repeat)) refuse("repeat must be a whole number of ticks");
    hasWeakSpots = !evalMode;
    if (hasWeakSpots) weakSpots.init(static_cast<int>(scene.sections.size()), scene.info.starts, scene.info.next, scene.info.chord);

    RlOptions options;
    options.repeat = repeat;
    options.maxSteps = maxSteps;
    options.officialProb = evalMode ? 1 : a.number(7, 0.25);
    options.rng = &rng;
    options.finishAware = true;
    options.gaugeReward = a.number(9, 0);
    options.flyingStart = a.is(10, "1");
    options.hasWallPenalty = a.has(11);
    options.wallPenalty = a.has(11) ? jsNumber(a.values[11]) : 0;
    const double startSection = a.number(12, -1);
    options.hasStartSection = startSection >= 0;
    options.startSection = options.hasStartSection ? static_cast<int>(startSection) : 0;
    options.localWallPenalty = a.number(14, 0);
    options.localSectionStart = a.number(15, -1);
    options.localSectionEnd = a.number(16, -1);
    options.wallSpeedPenalty = a.number(18, 0);
    options.finishDriftGuard = !a.is(20, "0");
    options.miniBoostReward = a.number(21, 0);
    options.lowSpeedExceedReward = a.number(22, 0);
    options.reverseStart = a.is(23, "1");
    options.shortcutReward = a.number(24, 0);
    options.shortcutPenalty = a.number(25, 0);
    options.shortcutPractice = a.number(26, 0);
    options.ksvTimeReward = ksvTimeReward;
    options.ksvRouteReward = ksvRouteReward;
    options.ksvStartProb = ksvStartProb;
    options.weakStartProb = weakStartProb;
    options.weakSpots = hasWeakSpots ? &weakSpots : nullptr;
    options.noLink = a.is(38, "1");  // 禁止 Link（--no-link）
    if (a.has(39)) options.physicsVersion = parsePhysicsVersion(a.values[39]);
    envs.resize(N);
    for (RlEnv& env : envs) env.attach(scene, options);
  }

  std::string shortcutSummary() const {
    std::map<int, double> entries, choices;
    for (const RlEnv& env : envs) {
      for (const auto& entry : env.shortcutEntries) entries[entry.first] += entry.second;
      for (const auto& entry : env.shortcutChoices) choices[entry.first] += entry.second;
    }
    if (choices.empty()) return "";
    std::string out;
    for (const auto& choice : choices) {
      int preferred = -1;
      for (const BranchFork& fork : scene.info.shortcutForks) if (fork.section == choice.first) preferred = fork.preferred;
      char buffer[96];
      std::snprintf(buffer, sizeof buffer, "%s%d>%d:%.0f/%.0f", out.empty() ? "" : ",", choice.first, preferred,
        entries.count(choice.first) ? entries[choice.first] : 0.0, choice.second);
      out += buffer;
    }
    return out;
  }

  double weakStarts() const { double sum = 0; for (const RlEnv& env : envs) sum += env.weakStartCount; return sum; }

  void farewell() const {
    const std::string shortcuts = shortcutSummary();
    std::fprintf(stderr, "RESULT shortcutEntries=%s\n", shortcuts.empty() ? "none" : shortcuts.c_str());
    if (hasWeakSpots) {
      const std::string weak = weakSpots.summary();
      std::fprintf(stderr, "RESULT weakSections=%s weakStarts=%.0f\n", weak.empty() ? "none" : weak.c_str(), weakStarts());
    }
  }
};

bool readExact(void* buffer, size_t n) { return std::fread(buffer, 1, n, stdin) == n; }
void writeAll(const void* buffer, size_t n) {
  if (std::fwrite(buffer, 1, n, stdout) != n) std::exit(0);  // the trainer went away
  std::fflush(stdout);
}

int serve(Server& server) {
  const int N = server.N;
  unsigned char header[20];
  std::memcpy(header, "KRL1", 4);
  const int32_t n32 = N, obsDim = OBS_DIM, actions = N_ACTIONS;
  const float lapLength = static_cast<float>(server.scene.info.lapLength);
  std::memcpy(header + 4, &n32, 4); std::memcpy(header + 8, &obsDim, 4);
  std::memcpy(header + 12, &actions, 4); std::memcpy(header + 16, &lapLength, 4);
  writeAll(header, 20);

  std::vector<float> resetOut(static_cast<size_t>(N) * OBS_DIM);
  std::vector<float> stepOut(static_cast<size_t>(N) * (2 * OBS_DIM + 6));
  std::vector<unsigned char> actionBytes(N);
  double lastTelemetry[TELEMETRY_FIELDS];
  int telemetryCount = 0;
  for (;;) {
    unsigned char command;
    if (!readExact(&command, 1) || command == 0x51) break;
    if (command == 0x52) {
      for (int i = 0; i < N; i++) {
        server.envs[i].reset();
        std::memcpy(&resetOut[static_cast<size_t>(i) * OBS_DIM], server.envs[i].obs, sizeof(float) * OBS_DIM);
      }
      writeAll(resetOut.data(), resetOut.size() * sizeof(float));
    } else if (command == 0x53) {
      if (!readExact(actionBytes.data(), static_cast<size_t>(N))) break;
      const size_t tail = static_cast<size_t>(N) * 2 * OBS_DIM;
      for (int i = 0; i < N; i++) {
        RlEnv& e = server.envs[i];
        if (actionBytes[i] >= N_ACTIONS) refuse("the trainer sent an action outside 0..95");
        int done = 0;
        const double reward = e.step(actionBytes[i], &done);
        std::memcpy(&stepOut[static_cast<size_t>(N + i) * OBS_DIM], e.obs, sizeof(float) * OBS_DIM);
        const size_t t = tail + static_cast<size_t>(i) * 6;
        stepOut[t] = static_cast<float>(reward); stepOut[t + 1] = static_cast<float>(done);
        stepOut[t + 2] = static_cast<float>(e.outcome); stepOut[t + 3] = static_cast<float>(e.progress);
        stepOut[t + 4] = static_cast<float>(e.steps); stepOut[t + 5] = static_cast<float>(e.raceMs);
        if (done) {
          if (i == 0) { e.telemetry.values(lastTelemetry); telemetryCount = TELEMETRY_FIELDS; }
          e.reset();
        }
        std::memcpy(&stepOut[static_cast<size_t>(i) * OBS_DIM], e.obs, sizeof(float) * OBS_DIM);
      }
      writeAll(stepOut.data(), stepOut.size() * sizeof(float));
    } else if (command == 0x54) {
      std::vector<unsigned char> out(4 + 4 * static_cast<size_t>(telemetryCount));
      const int32_t count = telemetryCount;
      std::memcpy(out.data(), &count, 4);
      for (int index = 0; index < telemetryCount; index++) {
        const float value = js::isFinite(lastTelemetry[index]) ? static_cast<float>(lastTelemetry[index]) : -1.0f;
        std::memcpy(out.data() + 4 + 4 * index, &value, 4);
      }
      writeAll(out.data(), out.size());
    }
  }
  server.farewell();
  return 0;
}

/** Mostly forward with random steering, like env-server's bench: enough to exercise every code path. */
int bench(Server& server, const char* trackArg) {
  const Scene& scene = server.scene;
  std::printf("RESULT track=%s sections=%zu lapLength=%.0f m validStarts=%zu obsDim=%d engine=native\n", trackArg,
    scene.sections.size(), scene.info.lapLength, scene.info.starts.size(), OBS_DIM);
  double outcomes[6] = { 0, 0, 0, 0, 0, 0 };
  double steps = 0, episodes = 0, progress = 0, bad = 0;
  for (RlEnv& e : server.envs) e.reset();
  const auto t0 = std::chrono::steady_clock::now();
  auto elapsed = [&t0]() { return std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count(); };
  Rng& rng = server.rng;
  while (elapsed() < 8) {
    for (RlEnv& e : server.envs) {
      int choice[5];
      choice[0] = static_cast<int>(js::floor(rng.next() * 4));
      choice[1] = rng.next() < 0.85 ? 1 : static_cast<int>(js::floor(rng.next() * 3));
      choice[2] = rng.next() < 0.1 ? 1 : 0;
      choice[3] = rng.next() < 0.05 ? 1 : 0;
      choice[4] = rng.next() < 0.03 ? 1 : 0;
      int done = 0;
      const double reward = e.step(encodeAction(choice), &done);
      steps++;
      if (!js::isFinite(reward)) bad++;
      for (int i = 0; i < OBS_DIM; i++) if (!js::isFinite(e.obs[i])) bad++;
      if (done) { outcomes[e.outcome]++; episodes++; progress += e.progress; e.reset(); }
    }
  }
  const double seconds = elapsed();
  std::printf("RESULT decisions=%.0f in %.1f s = %.0f/s (%.0fx real time) episodes=%.0f meanProgress=%.0f m nonFinite=%.0f\n",
    steps, seconds, steps / seconds, steps / seconds * server.repeat * 0.016, episodes, progress / js::max(1, episodes), bad);
  std::printf("RESULT outcomes finished/fell/stuck/noProgress/truncated=%.0f/%.0f/%.0f/%.0f/%.0f\n",
    outcomes[1], outcomes[2], outcomes[3], outcomes[4], outcomes[5]);
  return 0;
}

// ---- trace: every tick of every race as text, in the layout tests/trace-js.ts writes ----------------------------

void hex(std::FILE* out, double value) { std::fprintf(out, " %016llx", static_cast<unsigned long long>(js::bitsOf(value))); }
void hexVec(std::FILE* out, const Vec3& v) { hex(out, v.x); hex(out, v.y); hex(out, v.z); }

void traceTick(std::FILE* out, int index, const RlEnv& rl) {
  const KartEnv& env = rl.env;
  const Vehicle& v = env.v;
  std::fprintf(out, "K %d", index);
  hex(out, env.now);
  hexVec(out, v.body.position); hexVec(out, v.body.linearVelocity); hexVec(out, v.body.angularVelocity);
  hexVec(out, v.body.right); hexVec(out, v.body.forward); hexVec(out, v.body.up);
  const double* numbers = v.runtime.numbers();
  for (int i = 0; i < kRuntimeNumbers; i++) hex(out, numbers[i]);
  const bool* flags = v.runtime.flags();
  for (int i = 0; i < kRuntimeFlags; i++) hex(out, flags[i] ? 1 : 0);
  hexVec(out, v.runtime.gravity); hexVec(out, v.runtime.specialNormal);
  hexVec(out, v.runtime.visualScaleA); hexVec(out, v.runtime.eventScalePrimary);
  for (int i = 0; i < 2; i++) hex(out, i < v.runtime.speedSlotCount ? v.runtime.speedSlots[i] : -9);
  for (int i = 0; i < 4; i++) hex(out, v.wheels.compression[i]);
  for (int i = 0; i < 4; i++) hex(out, v.wheels.compressionDelta[i]);
  for (int i = 0; i < 4; i++) hex(out, v.wheels.hit[i] ? 1 : 0);
  hex(out, v.wheels.grounded ? 1 : 0);
  hexVec(out, v.wheels.averageNormal);
  const State& st = v.state;
  hex(out, st.boostGauge); hex(out, st.nitro); hex(out, st.boostTime); hex(out, st.drifting ? 1 : 0);
  hex(out, st.driftDirection); hex(out, st.driftTime); hex(out, st.forwardSpeed); hex(out, st.lateralSpeed);
  hex(out, st.yawRate); hex(out, st.steering); hex(out, st.slipAngle); hex(out, st.heading); hex(out, st.trackProgress);
  const RouteState& route = env.track.route;
  hex(out, route.section); hex(out, route.lap); hex(out, route.localDistance);
  hex(out, route.completedDistance); hex(out, route.distance);
  hex(out, static_cast<int>(env.done)); hex(out, env.rescues); hex(out, env.animation.state);
  // Moving obstacles: every animator's triangles (count and two hashes) and the size of the world's surface.
  double triangles = 0, hashA = 0, hashB = 0;
  env.obstacles.digest(&triangles, &hashA, &hashB);
  hex(out, triangles); hex(out, hashA); hex(out, hashB);
  hex(out, env.scene->obstacleSurface ? static_cast<double>(env.scene->obstacleSurface->triangles.size()) : 0);
  hex(out, v.wheels.obstacleRayHit ? 1 : 0);
  std::fputc('\n', out);
}

void traceObs(std::FILE* out, const RlEnv& rl) { for (int i = 0; i < OBS_DIM; i++) hex(out, rl.obs[i]); }

int trace(const char* tracePath, const char* actionsPath, Server& server) {
  std::FILE* actions = std::fopen(actionsPath, "rb");
  if (!actions) refuse("cannot open the actions file");
  std::FILE* out = std::fopen(tracePath, "w");
  if (!out) refuse("cannot write the trace file");
  const int N = server.N;
  for (int i = 0; i < N; i++) {
    server.envs[i].reset();
    std::fprintf(out, "R %d", i); traceObs(out, server.envs[i]); std::fputc('\n', out);
  }
  std::vector<unsigned char> row(N);
  while (std::fread(row.data(), 1, static_cast<size_t>(N), actions) == static_cast<size_t>(N)) {
    for (int i = 0; i < N; i++) {
      RlEnv& e = server.envs[i];
      // One decision is `repeat` ticks; the tick lines come from the race itself through this hook.
      e.env.traceFile = out;
      e.env.traceIndex = i;
      e.env.traceOwner = &e;
      int done = 0;
      const double reward = e.step(row[i] % N_ACTIONS, &done);
      e.env.traceFile = nullptr;
      std::fprintf(out, "D %d", i);
      hex(out, reward); hex(out, done); hex(out, e.outcome); hex(out, e.progress); hex(out, e.steps); hex(out, e.raceMs);
      hex(out, e.lastAction); hex(out, e.link.links); hex(out, e.link.blocked);
      traceObs(out, e); std::fputc('\n', out);
      if (done) {
        e.reset();
        std::fprintf(out, "R %d", i); traceObs(out, e); std::fputc('\n', out);
      }
    }
  }
  std::fclose(out);
  std::fclose(actions);
  return 0;
}

/**
 * Replays a 指法 file's key events on the scene's race and writes the kart state after every tick, in the layout
 * of the file's own `state` rows (live-hook.ts row()). tests/replay-check.mjs prepares the events and compares.
 */
int replay(const char* scenePath, const char* edgesPath, const char* outPath, const char* modeText, PhysicsVersion physicsVersion) {
  static Scene scene;
  loadScene(scenePath, scene);
  if (!scene.supported) { std::fprintf(stderr, "kart-native: this race needs the JS engine (%s)\n", scene.unsupportedReason.c_str()); return 3; }
  const DualBoost mode = std::strcmp(modeText, "keys") == 0 ? DualBoost::Keys
    : std::strcmp(modeText, "assist") == 0 ? DualBoost::Assist : DualBoost::Auto;
  std::FILE* in = std::fopen(edgesPath, "r");
  if (!in) refuse("cannot open the key events file");
  std::FILE* out = std::fopen(outPath, "w");
  if (!out) refuse("cannot write the replay states file");
  static KartEnv env;
  env.attach(scene, mode, physicsVersion);
  env.reset();
  int ticks = 0;
  if (std::fscanf(in, "%d", &ticks) != 1 || ticks < 0) refuse("the key events file has no tick count");
  Keys held;
  double seenRescues = env.rescues;
  std::vector<InputEvent> edges;
  int played = 0;
  for (int tick = 0; tick < ticks && env.done == Done::Running; tick++, played++) {
    int count = 0;
    if (std::fscanf(in, "%d", &count) != 1 || count < 0 || count > 4096) refuse("the key events file is damaged");
    edges.resize(static_cast<size_t>(count));
    for (InputEvent& edge : edges) {
      int action = 0, down = 0;
      if (std::fscanf(in, "%d %d", &action, &down) != 2) refuse("the key events file is damaged");
      edge.action = action; edge.down = down != 0;
    }
    env.stepEdges(edges.data(), count, held, seenRescues);
    const Vehicle& v = env.v;
    std::fprintf(out, "S");
    hexVec(out, v.body.position); hexVec(out, v.body.linearVelocity);
    hex(out, v.state.boostGauge); hex(out, v.state.nitro); hex(out, v.runtime.physicsState); hex(out, v.runtime.animationSlot);
    hex(out, static_cast<int>(env.done)); hex(out, env.lastTapCount);
    std::fputc('\n', out);
  }
  std::fprintf(out, "E %d %d %.17g %.17g %.17g\n", played, static_cast<int>(env.done), env.raceMs, env.taps, env.rescues);
  std::fclose(out);
  std::fclose(in);
  return 0;
}

// ---- obstacles: the track's moving obstacles animated without a kart, in the layout tools/trace-obstacles.ts writes

int traceObstacles(const char* outPath, const char* ticksArg, const char* scenePath, PhysicsVersion physicsVersion) {
  static Scene scene;
  loadScene(scenePath, scene);
  std::FILE* out = std::fopen(outPath, "w");
  if (!out) refuse("cannot write the obstacle trace file");
  const int ticks = std::atoi(ticksArg);
  ObstacleManager manager;
  manager.attach(scene);
  Track track;
  track.scene = &scene;
  track.physicsVersion = physicsVersion;
  std::vector<const RouteFrame*> frames;
  for (const RouteSection& section : scene.sections) for (const RouteFrame& frame : section.frames) frames.push_back(&frame);
  if (frames.empty()) refuse("the route has no frames");
  ObbBox box;
  box.axes[0] = vec(1, 0, 0); box.axes[1] = vec(0, 0, 1); box.axes[2] = vec(0, 1, 0);
  box.halfExtents[0] = 3; box.halfExtents[1] = 3; box.halfExtents[2] = 2;
  double now = 10000;
  manager.reset(10032);
  for (int k = 0; k < ticks; k++) {
    now += 16;
    // A re-anchored scene, as a rescue does it in the middle of a race.
    if (k > 0 && k % 7001 == 0) manager.reset(now + 16);
    const RouteFrame& frame = *frames[static_cast<size_t>(k / 6) % frames.size()];
    const Vec3 p = vec(frame.position.x, f32(frame.position.y + 0.5), frame.position.z);
    std::fprintf(out, "O %d", k);
    hex(out, now);
    if (!manager.empty()) manager.beforeStep();
    // What a kart's frame asks the surface the last tick committed.
    const RayHit* down = track.rayQuery(vec(p.x, f32(p.y + 10), p.z), vec(0, -100, 0), false);
    hex(out, down ? down->fraction : -1); hex(out, down && down->obstacleSource ? 1 : 0); hex(out, down ? down->point.y : 0);
    hex(out, down ? down->normal.y : 0);
    hex(out, down ? down->surfaceVelocity.x : 0); hex(out, down ? down->surfaceVelocity.y : 0); hex(out, down ? down->surfaceVelocity.z : 0);
    const RayHit* ahead = track.rayQuery(vec(p.x, f32(p.y + 1), p.z), vec(f32(frame.forward.x * 30), 0, f32(frame.forward.z * 30)), true);
    hex(out, ahead ? ahead->fraction : -1); hex(out, ahead && ahead->obstacleSource ? 1 : 0);
    box.center = vec(p.x, f32(p.y + 0.5), p.z);
    const std::vector<ObstacleHit>& overlaps = track.queryObstacleObb(box);
    Digest boxDigest;
    for (const ObstacleHit& overlap : overlaps) {
      boxDigest.mix(overlap.normal); boxDigest.mix(overlap.motion); boxDigest.mix(overlap.velFactor); boxDigest.mix(overlap.pressMode);
    }
    hex(out, static_cast<double>(overlaps.size())); hex(out, boxDigest.a); hex(out, boxDigest.b);
    manager.updateWorldObstacles(now, p);
    manager.registerWorldObstaclePair(p);
    manager.commitWorldObstacleSnapshot();
    if (!manager.empty()) manager.afterStep(now);
    double triangles = 0, hashA = 0, hashB = 0;
    manager.digest(&triangles, &hashA, &hashB);
    hex(out, triangles); hex(out, hashA); hex(out, hashB);
    hex(out, scene.obstacleSurface ? static_cast<double>(scene.obstacleSurface->triangles.size()) : 0);
    std::fputc('\n', out);
  }
  std::fclose(out);
  std::printf("RESULT obstacles=%zu ticks=%d\n", scene.obstacles.size(), ticks);
  return 0;
}

}  // namespace

namespace kart {
void traceRaceTick(void* file, int index, const void* owner) {
  traceTick(static_cast<std::FILE*>(file), index, *static_cast<const RlEnv*>(owner));
}
}  // namespace kart

int main(int argc, char** argv) {
#ifdef _WIN32
  _setmode(_fileno(stdin), _O_BINARY);
  _setmode(_fileno(stdout), _O_BINARY);
#endif
  if (argc >= 3 && std::strcmp(argv[1], "--info") == 0) {
    Scene scene;
    loadScene(argv[2], scene);
    std::printf("triangles=%zu sections=%zu laps=%.0f kart=%.0f native=%s%s%s\n", scene.triangles.size(), scene.sections.size(),
      scene.laps, scene.kartItemId, scene.supported ? "yes" : "no", scene.supported ? "" : " ", scene.unsupportedReason.c_str());
    return scene.supported ? 0 : 3;
  }
  if (argc >= 5 && std::strcmp(argv[1], "--obstacles") == 0) return traceObstacles(argv[2], argv[3], argv[4],
    argc >= 6 ? parsePhysicsVersion(argv[5]) : PhysicsVersion::Current);
  if (argc >= 5 && std::strcmp(argv[1], "--replay") == 0) return replay(argv[2], argv[3], argv[4], argc >= 6 ? argv[5] : "auto",
    argc >= 7 ? parsePhysicsVersion(argv[6]) : PhysicsVersion::Legacy);
  const bool tracing = argc >= 2 && std::strcmp(argv[1], "--trace") == 0;
  const int first = tracing ? 4 : 1;
  if (argc < first + 2) {
    std::fprintf(stderr, "usage: kart-native-env <scene.kns> <track.1s> <param.xml> <numEnvs> <seed> <train|eval|bench> ...\n");
    return 2;
  }
  Args args;
  for (int i = first + 1; i < argc; i++) args.values.push_back(argv[i]);
  static Server server;
  server.setup(argv[first], args);
  if (tracing) return trace(argv[2], argv[3], server);
  if (server.mode == "bench") return bench(server, args.values[0]);
  return serve(server);
}
