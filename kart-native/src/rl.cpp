// Ports of bench/{kartrl,action-space,finish-context,exceed-reward,reverse-guard,weak-spots,race-telemetry,no-link}.ts
#include "rl.h"

#include <algorithm>
#include <limits>

namespace kart {

static const double kInfinity = std::numeric_limits<double>::infinity();
static const double kNaN = std::numeric_limits<double>::quiet_NaN();

// ---------------------------------------------------------------- env-server.ts rng

double Rng::next() {
  seed = seed + 0x6D2B79F5u;
  uint32_t t = seed;
  t = (t ^ (t >> 15)) * (t | 1u);
  t ^= t + (t ^ (t >> 7)) * (t | 61u);
  return static_cast<double>(t ^ (t >> 14)) / 4294967296.0;
}

// ---------------------------------------------------------------- action-space.ts

int encodeAction(const int* choice) {
  const int steer = choice[0], accel = choice[1], drift = choice[2], boost = choice[3], exceed = choice[4];
  return steer == 3
    ? 72 + accel + 3 * drift + 6 * boost + 12 * exceed
    : steer + 3 * accel + 9 * drift + 18 * boost + 36 * exceed;
}

void decodeAction(int action, int* choice) {
  if (action < 0 || action >= N_ACTIONS) fail("invalid driving action");
  if (action >= 72) {
    const int chord = action - 72;
    choice[0] = 3; choice[1] = chord % 3; choice[2] = (chord / 3) % 2; choice[3] = (chord / 6) % 2; choice[4] = (chord / 12) % 2;
    return;
  }
  choice[0] = action % 3; choice[1] = (action / 3) % 3; choice[2] = (action / 9) % 2;
  choice[3] = (action / 18) % 2; choice[4] = (action / 36) % 2;
}

/** The previous input observation: -1 left, +1 right; +-2 both held with that side pressed last. */
static double steerObservation(int steer, double previous) {
  if (steer != 3) return steer == 1 ? -1 : steer == 2 ? 1 : 0;
  return previous == 1 ? -2 : js::abs(previous) == 2 ? previous : 2;
}

// ---------------------------------------------------------------- finish-context.ts

static void finishContext(const TrackInfo& info, const RouteState& route, double laps, double* lastOut, double* metresOut) {
  if (route.lap > laps) { *lastOut = 0; *metresOut = 0; return; }
  const bool last = route.lap == laps;
  const double current = (last ? info.finishFinal : info.finishRegular)[route.section] - route.localDistance;
  const double regularFirst = info.finishRegular[info.finishFirst];
  const double remaining = last ? current
    : current + js::max(0, laps - route.lap - 1) * regularFirst + info.finishFinal[info.finishFirst];
  *lastOut = last ? 1 : 0;
  // `regular[first] || 0`: NaN and 0 read as 0.
  const double fallback = (regularFirst != 0 && !js::isNaN(regularFirst)) ? regularFirst : 0;
  *metresOut = js::isFinite(remaining) ? js::max(0, remaining)
    : js::max(0, fallback) * js::max(1, laps - route.lap + 1);
}

// ---------------------------------------------------------------- exceed-reward.ts

void ExceedRewardTracker::reset(bool nowActive) {
  active = nowActive;
  windowSteps = 0;
  cooldownSteps = 0;
  startKmh = 0;
  peakKmh = 0;
}

double ExceedRewardTracker::update(bool nowActive, double speedBeforeKmh, double speedAfterKmh, double repeat, double rewardPerKmh) {
  const double decisionSeconds = js::max(0.016, repeat * 0.016);
  if (nowActive && !active && cooldownSteps == 0) {
    windowSteps = js::max(1, js::ceil(0.4 / decisionSeconds));
    cooldownSteps = js::ceil(1 / decisionSeconds);
    startKmh = speedBeforeKmh;
    peakKmh = speedAfterKmh;
  } else if (windowSteps > 0) {
    peakKmh = js::max(peakKmh, speedAfterKmh);
  }

  if (cooldownSteps > 0) cooldownSteps--;
  if (windowSteps > 0) windowSteps--;

  double reward = 0;
  if (windowSteps == 0 && peakKmh > 0) {
    const double usefulGain = js::min(80, js::max(0, peakKmh - startKmh - 8));
    reward = rewardPerKmh * usefulGain;
    peakKmh = 0;
  }
  active = nowActive;
  return reward;
}

// ---------------------------------------------------------------- weak-spots.ts

static const double KMH_PER_SECOND_LOST = 110, FAILURE_SECONDS = 3, RESCUE_SECONDS = 2;
static const double WINDOW_FROM_M = 60, WINDOW_TO_M = 360;
static const double PRIOR_VISITS = 4, HALVE_EVERY_VISITS = 4096, REFRESH_EVERY_PICKS = 32, FLOOR_SHARE = 0.15;

void WeakSpots::init(int sections, const std::vector<StartPoint>& starts, const std::vector<int>& next, const std::vector<double>& chord) {
  loss.assign(sections, 0);
  visits.assign(sections, 0);
  cumulative.assign(starts.size(), 0);
  windows.clear();
  for (const StartPoint& start : starts) {
    std::vector<int> ahead;
    int section = start.section;
    double distance = 0;
    for (int guard = 0; guard <= sections && distance < WINDOW_TO_M; guard++) {
      if (distance >= WINDOW_FROM_M) ahead.push_back(section);
      distance += js::max(chord[section], 1);
      const int following = next[section];
      if (following == section) break;
      section = following;
    }
    windows.push_back(ahead);
  }
}

void WeakSpots::visit(int section) {
  if (!(section >= 0 && section < static_cast<int>(visits.size()))) return;
  visits[section] += 1;
  if (++sinceHalved >= HALVE_EVERY_VISITS) {
    sinceHalved = 0;
    for (size_t i = 0; i < loss.size(); i++) { loss[i] *= 0.5; visits[i] *= 0.5; }
  }
}

void WeakSpots::lose(int section, double seconds) {
  if (!(section >= 0 && section < static_cast<int>(loss.size())) || !(seconds > 0)) return;
  loss[section] += seconds;
}

double WeakSpots::score(int section) const { return loss[section] / (visits[section] + PRIOR_VISITS); }

void WeakSpots::refresh() {
  double sum = 0;
  std::vector<double> raw(windows.size());
  for (size_t i = 0; i < windows.size(); i++) {
    double weight = 0;
    for (int section : windows[i]) weight += score(section);
    sum += weight;
    raw[i] = weight;
  }
  const double floor = !raw.empty() ? FLOOR_SHARE * sum / static_cast<double>(raw.size()) : 0;
  double running = 0;
  for (size_t index = 0; index < raw.size(); index++) { running += raw[index] + floor; cumulative[index] = running; }
  total = sum > 1e-9 ? running : 0;
}

int WeakSpots::pick(Rng& rng) {
  const double pickIndex = picks++;
  if (js::mod(pickIndex, REFRESH_EVERY_PICKS) == 0) refresh();
  if (!(total > 0)) return -1;
  const double target = rng.next() * total;
  int low = 0, high = static_cast<int>(cumulative.size()) - 1;
  while (low < high) {
    const int middle = (low + high) >> 1;
    if (cumulative[middle] > target) high = middle; else low = middle + 1;
  }
  return low;
}

std::string WeakSpots::summary(int top) const {
  std::vector<std::pair<double, int>> ranked;
  for (int section = 0; section < static_cast<int>(loss.size()); section++) {
    const double value = score(section);
    if (value > 0.005) ranked.push_back(std::make_pair(value, section));
  }
  std::stable_sort(ranked.begin(), ranked.end(),
    [](const std::pair<double, int>& a, const std::pair<double, int>& b) { return a.first > b.first; });
  std::string out;
  for (int i = 0; i < static_cast<int>(ranked.size()) && i < top; i++) {
    char buffer[64];
    std::snprintf(buffer, sizeof buffer, "%s%d:%.2f", i ? "," : "", ranked[i].second, ranked[i].first);
    out += buffer;
  }
  return out;
}

// ---------------------------------------------------------------- no-link.ts

void LinkGuard::reset() { held = Keys(); started = false; links = 0; blocked = 0; linked = false; }

Keys LinkGuard::next(const Keys& want, bool waiting, bool forbid) {
  // 前进 down before and still down: a fresh press would fire the waiting 小喷 before the drift begins.
  const bool linking = waiting && want.up && held.up;
  Keys keys = want;
  if (forbid && want.drift && !held.drift) {
    const bool begins = want.left || want.right;
    if (!begins || linking) {
      keys.drift = false;
      if (begins) blocked++;
    }
  }
  // The game's drift chord, in the order one tick's keys are dispatched: directions, then the drift key.
  bool begins = false;
  if (held.drift && !started && ((keys.left && !held.left) || (keys.right && !held.right))) {
    started = true; begins = true;
  }
  if (keys.drift && !held.drift) {
    if (keys.left || keys.right) { started = true; begins = true; }
  } else if (!keys.drift && held.drift) {
    started = false;
  }
  linked = begins && linking;
  if (linked) links++;
  held = keys;
  return keys;
}

// ---------------------------------------------------------------- race-telemetry.ts

static const double TELEMETRY_TICK_S = 0.016, SPEED_BIN_KMH = 4, START_M = 200, SETTLED_MS = 5000;
static const int SPEED_BINS = 160;
static inline bool boostingState(double state) { return state == 3 || state == 4 || state == 10; }

void RaceTelemetry::reset() {
  ticks = boostTicks = dualTicks = fullTicks = 0;
  wallKmh = distance = speedSum = top = 0;
  startS = -1; startBoost = 0;
  drifts = driftTicks = 0; wasDrifting = false;
  cutS = 0; lastState = 0; lastBoostTimeS = 0;
  progress = 0; links = 0;
  for (double& bin : speeds) bin = 0;
}

void RaceTelemetry::update(double sampleTicks, double state, double speedBeforeKmh, double speedKmh, bool wall, bool drifting,
  double boosters, double boosterCapacity, double boostTimeS, double progressM, double raceMs, bool official, bool linked) {
  const double seconds = sampleTicks * TELEMETRY_TICK_S;
  ticks += sampleTicks;
  if (boostingState(state)) boostTicks += sampleTicks;
  if (state == 10) dualTicks += sampleTicks;
  if (boosterCapacity > 0 && boosters >= boosterCapacity) fullTicks += sampleTicks;
  if (wall) wallKmh += js::max(0, speedBeforeKmh - speedKmh);
  // Mean of the two ends of the decision: close enough to the path length at 16-64 ms per decision.
  const double speed = js::max(0, (speedBeforeKmh + speedKmh) / 2);
  distance += speed / 3.6 * seconds;
  speedSum += speed * sampleTicks;
  top = js::max(top, speedKmh);
  if (raceMs > SETTLED_MS) {
    const double bin = js::min(SPEED_BINS - 1, js::floor(speedKmh / SPEED_BIN_KMH));
    // A NaN or negative index writes nothing in JavaScript.
    if (bin >= 0) speeds[static_cast<int>(bin)] += sampleTicks;
  }
  if (official) {
    if (state == 1) startBoost = 1;
    if (startS < 0 && progressM >= START_M) startS = raceMs / 1000;
  }
  if (drifting) {
    driftTicks += sampleTicks;
    if (!wasDrifting) drifts++;
  }
  wasDrifting = drifting;
  // A booster that stops with time left was cut short; one decision of slack covers its natural end.
  if (boostingState(lastState) && !boostingState(state) && lastBoostTimeS > seconds * 1.5) cutS += lastBoostTimeS - seconds;
  lastState = state; lastBoostTimeS = boostTimeS;
  progress = progressM;
  if (linked) links++;
}

void RaceTelemetry::values(double* out) const {
  const double safeTicks = js::max(1, ticks);
  double settled = 0;
  for (double count : speeds) settled += count;
  double median = 0;
  double seen = 0;
  for (int bin = 0; bin < SPEED_BINS; bin++) {
    seen += speeds[bin];
    if (seen * 2 >= settled) { median = (bin + 0.5) * SPEED_BIN_KMH; break; }
  }
  double slow = 0;
  for (int bin = 0; bin < SPEED_BINS && (bin + 1) * SPEED_BIN_KMH <= median * 0.6; bin++) slow += speeds[bin];
  out[0] = 100 * boostTicks / safeTicks;
  out[1] = 100 * dualTicks / safeTicks;
  out[2] = wallKmh;
  out[3] = slow * TELEMETRY_TICK_S;
  out[4] = progress > 1 ? distance / progress : 0;
  out[5] = startS;
  out[6] = startBoost;
  out[7] = drifts;
  out[8] = drifts != 0 ? driftTicks * TELEMETRY_TICK_S / drifts : 0;
  out[9] = fullTicks * TELEMETRY_TICK_S;
  out[10] = cutS;
  out[11] = top;
  out[12] = speedSum / safeTicks;
  out[13] = links;
}

// ---------------------------------------------------------------- kartrl.ts

static const double RAY_DEG[11] = { -90, -60, -40, -25, -12, 0, 12, 25, 40, 60, 90 };
static const double RAY_STEPS[15] = { 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 8, 8, 8 };
static double RAY_COS[11], RAY_SIN[11], RAY_RANGE[11];
static const bool rayTablesReady = [] {
  static const double PI = 3.141592653589793;
  for (int i = 0; i < 11; i++) {
    RAY_COS[i] = js::cos(RAY_DEG[i] * PI / 180);
    RAY_SIN[i] = js::sin(RAY_DEG[i] * PI / 180);
    RAY_RANGE[i] = js::abs(RAY_DEG[i]) >= 60 ? 30 : 80;
  }
  return true;
}();

static const double REWARD_PER_M = 0.05, WALL_PENALTY_M = 0.4, FALL_PENALTY = 5, STALL_PENALTY = 3;
// A fall that the game rescues is charged, and the episode ends once a kart keeps falling at the same place.
static const double RESCUE_PENALTY_M = 2.5, RESCUE_LIMIT = 3;
// Reversing a little is how a stuck kart recovers; reversing far is not.
static const double REVERSE_LIMIT_M = 40;
// Time limits are physics ticks (16 ms) so they mean the same game time at any decision rhythm.
static const double STALL_TICKS = 300, FALL_PROBE_M = 30;
static const double CREEP_TICKS = 600, CREEP_MIN_M = 20;
static const double MISSING_GROUND_GRACE_TICKS = 120;
// Wall penalties were tuned per 32 ms decision; they are charged per 2 ticks of contact at any rhythm.
static const double PENALTY_TICKS = 2;
/** The engine's id for an ordinary booster in a speed slot. */
static const double BOOSTER_SLOT = 6;
static const double RESCUE_GRACE_STEPS = 3;

/** Decisions that cover `ticks` physics ticks when each decision holds its keys for `repeat` ticks. */
static double decisionsFor(double ticks, double repeat) { return js::ceil(ticks / js::max(1, repeat)); }

static double floorY(const Track& track, double x, double yTop, double z, double depth) {
  int best;
  const double f = track.scene->queryBest(vec(x, yTop, z), vec(0, -depth, 0), false, &best, track.physicsVersion);
  return f <= 1 ? yTop - depth * f : kNaN;
}

void RlEnv::attach(const Scene& s, const RlOptions& o) {
  (void)rayTablesReady;
  scene = &s;
  options = o;
  env.attach(s, DualBoost::Auto, options.physicsVersion);
  for (float& value : obs) value = 0;
  shortcutPreferred.clear();
  for (const BranchFork& fork : s.info.shortcutForks) shortcutPreferred[fork.section] = fork.preferred;
}

void RlEnv::reset(int forceOfficial) {
  Rng& rng = *options.rng;
  const TrackInfo& info = scene->info;
  const std::vector<StartPoint>& starts = info.starts;
  official = forceOfficial >= 0 ? forceOfficial != 0 : (starts.empty() || rng.next() < options.officialProb);
  ksvStarted = false; weakStarted = false;
  if (official) env.reset();
  else if (resetOnReference()) { ksvStarted = true; ksvStartCount++; }
  else {
    // A pinned practice section narrows the pool to that section's start (if it has one).
    const bool shortcutPractice = !options.hasStartSection && truthy(options.shortcutPractice) &&
      !info.shortcutStarts.empty() && rng.next() < options.shortcutPractice;
    std::vector<StartPoint> pinned;
    const std::vector<StartPoint>* pool;
    if (!options.hasStartSection) pool = shortcutPractice ? &info.shortcutStarts : &starts;
    else {
      for (const StartPoint& p : starts) if (p.section == options.startSection) pinned.push_back(p);
      pool = &pinned;
    }
    const std::vector<StartPoint>& use = !pool->empty() ? *pool : starts;
    // Weak-section practice: no draw at all unless the option is on, so runs without it keep their random sequence.
    const int weak = truthy(options.weakStartProb) && options.weakSpots && !options.hasStartSection &&
      !shortcutPractice && rng.next() < options.weakStartProb ? options.weakSpots->pick(rng) : -1;
    if (weak >= 0) { weakStarted = true; weakStartCount++; }
    const double useLength = static_cast<double>(use.size());
    const StartPoint& s = weak >= 0 ? starts[weak]
      : use[static_cast<size_t>(js::mod(js::floor(rng.next() * useLength), useLength))];
    const double side = (rng.next() * 2 - 1) * 2.5, turn = (rng.next() * 2 - 1) * 0.15;
    const double rx = s.forward.z, rz = -s.forward.x;
    double x = s.position.x + rx * side, z = s.position.z + rz * side;
    double y = floorY(env.track, x, s.position.y + 3, z, 7);
    if (js::isNaN(y)) { x = s.position.x; z = s.position.z; y = s.position.y; }
    const double c = js::cos(turn), sn = js::sin(turn);
    const double direction = options.reverseStart ? -1 : 1;
    const Vec3 forward = vec(direction * (s.forward.x * c + rx * sn), 0, direction * (s.forward.z * c + rz * sn));
    env.resetAt(s.section, vec(x, y, z), forward);
    if (options.finishAware) {
      // Cover all race phases, including the final lap, without fabricating a finish.
      env.track.requireRouteState().lap = 1 + js::floor(rng.next() * env.laps);
    }
    if (options.flyingStart) {
      const double speed = (120 + rng.next() * 100) / 3.6;
      Vec3& velocity = env.v.body.linearVelocity;
      velocity.x = forward.x * speed; velocity.y = 0; velocity.z = forward.z * speed;
      stockForFlyingStart();
    }
  }
  const RouteState& route = env.track.requireRouteState();
  section = route.section;
  base = 0; steps = 0; outcome = 0; raceMs = 0; wall = false; missingGroundSteps = 0;
  ksvReward = 0;
  shortcutBonus = 0; shortcutAwarded.clear();
  ksvAnchorMs = kNaN; ksvAnchorRaceMs = kNaN;
  rescuesSeen = env.rescues; rescues = 0;
  rescueGrace = 0;
  creepStep = 0; creepProgress = 0;
  for (double& value : prev) value = 0;
  gauge = js::min(env.v.state.boostGauge, 1); boosters = env.v.state.nitro;
  miniBoostActive = env.v.runtime.physicsState == 2;
  exceeding = env.v.runtime.instantAccelerationActive;
  exceedReward.reset(exceeding);
  potential = start = best = local(); bestStep = 0; progress = 0;
  lastRouteDistance = route.distance;
  bestDistance = route.distance;
  guardLap = route.lap;
  lastRaceMs = env.now - env.startAt;
  telemetry.reset();
  link.reset();
  observe();
}

/** Mid-race stock for a moving start: some gauge and up to two boosters. */
void RlEnv::stockForFlyingStart() {
  Rng& rng = *options.rng;
  Vehicle& v = env.v;
  // The gauge and the booster stock live in the runtime; state.* only mirrors them.
  v.runtime.committedGauge = f32(rng.next() * 0.95 * js::max(v.tuning.driftMaxGauge, 1));
  for (double k = js::floor(rng.next() * 3); k > 0; k--) {
    for (int i = 0; i < v.runtime.speedSlotCount; i++) {
      if (v.runtime.speedSlots[i] == -1) { v.runtime.speedSlots[i] = BOOSTER_SLOT; break; }
    }
  }
  v.state.boostGauge = mainVehicleGaugeRatio(v);
  double ordinary = 0;
  for (int i = 0; i < v.runtime.speedSlotCount; i++) if (v.runtime.speedSlots[i] == BOOSTER_SLOT) ordinary += 1;
  v.state.nitro = ordinary;
}

/**
 * Begin a practice episode in a moment of the reference run: on its line, heading its way, at its speed and on
 * its lap. Returns false (having placed nothing) when the option is off, the draw goes the other way, or the
 * moment has no road under it in this track build.
 */
bool RlEnv::resetOnReference() {
  const double share = options.ksvStartProb;
  const std::vector<KsvStart>& moments = scene->ksv.starts;
  if (!(share > 0) || !scene->ksv.present || moments.empty()) return false;
  Rng& rng = *options.rng;
  if (rng.next() >= share) return false;
  const double count = static_cast<double>(moments.size());
  const KsvStart& s = moments[static_cast<size_t>(js::mod(js::floor(rng.next() * count), count))];
  // A little spread around the recorded moment, so the policy learns the neighbourhood of the line.
  const double side = (rng.next() * 2 - 1) * 0.75, turn = (rng.next() * 2 - 1) * 0.05, pace = 0.92 + rng.next() * 0.08;
  if (s.section >= static_cast<int>(scene->info.gateIn.size())) return false;
  const double rx = s.fz, rz = -s.fx;
  double x = s.x + rx * side, z = s.z + rz * side;
  double y = floorY(env.track, x, s.y + 3, z, 8);
  if (js::isNaN(y)) { x = s.x; z = s.z; y = floorY(env.track, x, s.y + 3, z, 8); }
  if (js::isNaN(y)) return false;
  const double c = js::cos(turn), sn = js::sin(turn);
  const Vec3 forward = vec(s.fx * c + rx * sn, 0, s.fz * c + rz * sn);
  env.resetAt(s.section, vec(x, y, z), forward);
  env.track.requireRouteState().lap = js::max(1, js::min(env.laps, s.lap));
  const double speed = s.speed * pace;
  Vec3& velocity = env.v.body.linearVelocity;
  velocity.x = forward.x * speed; velocity.y = 0; velocity.z = forward.z * speed;
  stockForFlyingStart();
  return true;
}

double RlEnv::local() const {
  const TrackInfo& info = scene->info;
  const int s = section;
  const Vec3& p = env.v.body.position;
  const Gate& gi = info.gateIn[s];
  const Gate& go = info.gateOut[s];
  const double a = js::max(0, (p.x - gi.c.x) * gi.n.x + (p.y - gi.c.y) * gi.n.y + (p.z - gi.c.z) * gi.n.z);
  const double b = js::max(0, (go.c.x - p.x) * go.n.x + (go.c.y - p.y) * go.n.y + (go.c.z - p.z) * go.n.z);
  const double metres = info.hasBranchProgress ? info.branchMetres[s] : info.chord[s];
  return a + b > 1e-6 ? metres * a / (a + b) : 0;
}

void RlEnv::follow() {
  const TrackInfo& info = scene->info;
  const RouteState& route = env.track.requireRouteState();
  const int s = route.section;
  if (s == section) return;
  const int from = section;
  auto includes = [](const std::vector<int>& list, int value) {
    return std::find(list.begin(), list.end(), value) != list.end();
  };
  if (info.hasBranchProgress) {
    if (includes(info.branchExits[section], s)) base += info.branchMetres[section];
    else if (includes(info.branchExits[s], section)) base -= info.branchMetres[s];
  } else if (info.next[section] == s) base += info.chord[section];
  else if (info.next[s] == section) base -= info.chord[s];
  const std::pair<double, int> shortcutKey(route.lap, from);
  const auto preferred = shortcutPreferred.find(from);
  const bool known = preferred != shortcutPreferred.end();
  if (known) shortcutChoices[from] += 1;
  if (known && preferred->second == s) shortcutEntries[from] += 1;
  if (known && !shortcutAwarded.count(shortcutKey)) {
    shortcutAwarded.insert(shortcutKey);
    if (preferred->second == s) {
      if (truthy(options.shortcutReward)) shortcutBonus += REWARD_PER_M * options.shortcutReward;
    } else if (truthy(options.shortcutPenalty)) {
      shortcutBonus -= REWARD_PER_M * options.shortcutPenalty;
    }
  }
  section = s;
  if (options.weakSpots) options.weakSpots->visit(s);
}

int RlEnv::actionFor(int action) const {
  if (!(options.finishDriftGuard && options.finishAware)) return action;
  // finish-context.ts applyFinishDriftDistanceGuard on the 82-value observation
  if (obs[80] != 1) return action;
  const double remaining = js::max(0, static_cast<double>(obs[81]) * 1000);
  const double range = js::max(0, env.displaySpeedKmh()) / 3.6 * js::max(0, env.v.tuning.normalBoosterTime) / 1000;
  if (remaining > range * 0.9) return action;
  int decoded[5];
  decodeAction(action, decoded);
  if (decoded[2] == 0) return action;
  decoded[2] = 0;
  return encodeAction(decoded);
}

double RlEnv::step(int action, int* doneOut) {
  const TrackInfo& info = scene->info;
  action = actionFor(action);
  int choice[5];
  decodeAction(action, choice);
  const int steer = choice[0], accel = choice[1], wantDrift = choice[2], boost = choice[3], exceed = choice[4];
  Keys wanted;
  wanted.left = steer == 1 || steer == 3; wanted.right = steer == 2 || steer == 3;
  wanted.up = accel == 1; wanted.down = accel == 2;
  wanted.drift = wantDrift == 1; wanted.boost = boost == 1; wanted.exceed = exceed == 1;
  // 禁止 Link: the keys really pressed are the wanted ones, or the wanted ones without the drift key.
  const Keys keys = link.next(wanted, env.v.runtime.driftLifecycleB50 > 0, options.noLink);
  const int drift = keys.drift ? 1 : 0;
  const bool linked = link.linked;
  if (drift == wantDrift) lastAction = action;
  else { const int driven[5] = { steer, accel, drift, boost, exceed }; lastAction = encodeAction(driven); }
  const int sectionBefore = section;
  bool wallNow = false;
  Done ended = Done::Running;
  for (int i = 0; i < options.repeat; i++) {
    const StepResult o = env.step(keys);
    wallNow = wallNow || o.wall;
    follow();
    if (o.done != Done::Running) { ended = o.done; raceMs = o.raceMs; break; }
  }
  steps++;
  wall = wallNow;
  const double previousSteer = steerObservation(steer, prev[0]);
  prev[0] = previousSteer; prev[1] = accel == 1 ? 1 : accel == 2 ? -1 : 0; prev[2] = drift; prev[3] = boost; prev[4] = exceed;
  const double potentialNow = base + local();
  double rescued = 0;
  if (env.rescues > rescuesSeen) {
    rescued = env.rescues - rescuesSeen;
    rescuesSeen = env.rescues;
    rescues += rescued;
  }
  const RouteState route = env.track.requireRouteState();
  const double routeDistance = route.distance;
  // Practice starts warp onto a section after resetRouteState, so their route.distance is still measured from
  // the start line, not the current section. Use the main-loop cumulative distance for the KSV line there.
  double routeProgress = routeDistance;
  if (!official && info.hasSectionDistance) {
    const double sectionBase = info.sectionDistance[section];
    routeProgress = js::isFinite(sectionBase)
      ? sectionBase + route.localDistance + js::max(0, route.lap - 1) * (info.hasLapDistance ? info.lapDistance : info.lapLength)
      : kNaN;
  }
  const double raceMsNow = env.now - env.startAt;
  const double localStart = options.localSectionStart, localEnd = options.localSectionEnd;
  const bool localWall = wallNow && localStart >= 0 && localEnd >= localStart &&
    ((sectionBefore >= localStart && sectionBefore <= localEnd) || (section >= localStart && section <= localEnd));
  const double wallPenalty = ((options.hasWallPenalty ? options.wallPenalty : WALL_PENALTY_M) +
    (localWall ? options.localWallPenalty : 0)) * options.repeat / PENALTY_TICKS;
  double reward = REWARD_PER_M * (potentialNow - potential) - (wallNow ? REWARD_PER_M * wallPenalty : 0);
  if (rescued != 0) {
    reward -= REWARD_PER_M * RESCUE_PENALTY_M * rescued;
    // The rescue teleports the kart back to the section start; that jump is the game's, not reversing.
    best = potentialNow; bestStep = steps;
    bestDistance = routeDistance;
    rescueGrace = 3;
    creepStep = steps;
  }
  // reverse-guard.ts advanceReverseGuard: a new lap resets route.distance, which is not reversing.
  bool reversed;
  {
    double guardBest = bestDistance, guardGrace = rescueGrace;
    if (rescued != 0) { guardBest = routeDistance; guardGrace = RESCUE_GRACE_STEPS; }
    const bool lapChanged = route.lap != guardLap;
    if (lapChanged) guardBest = routeDistance;
    if (guardGrace > 0) { guardGrace--; guardBest = routeDistance; }
    else if (!lapChanged && routeDistance > guardBest) guardBest = routeDistance;
    reversed = !lapChanged && guardGrace == 0 && routeDistance < guardBest - REVERSE_LIMIT_M;
    bestDistance = guardBest; rescueGrace = guardGrace;
    if (lapChanged) guardLap = route.lap;
  }
  // speedKmh is still the speed before this decision (observe() below refreshes it).
  const double speedBeforeKmh = speedKmh;
  const double lostKmh = wallNow ? js::max(0, speedBeforeKmh - env.displaySpeedKmh()) : 0;
  if (wallNow && truthy(options.wallSpeedPenalty)) reward -= REWARD_PER_M * options.wallSpeedPenalty * lostKmh;
  WeakSpots* weakSpots = options.weakSpots;
  if (weakSpots) {
    if (lostKmh > 0) weakSpots->lose(section, lostKmh / KMH_PER_SECOND_LOST);
    if (rescued != 0) weakSpots->lose(sectionBefore, RESCUE_SECONDS * rescued);
  }
  ksvReward = 0;
  ksvPaceOn = false; ksvLineOn = false;
  if (scene->ksv.present) {
    const KsvReference& ref = scene->ksv;
    // One decision can cover at most repeat * 16 ms at 432 km/h. A larger route jump is a reset, not driving.
    const double cap = options.repeat * 0.016 * 120;
    const double aiDelta = js::max(-cap, js::min(cap, routeDistance - lastRouteDistance));
    if (truthy(options.ksvTimeReward) && !official && js::isNaN(ksvAnchorMs)) {
      // Practice resets have no race clock to compare. Once the kart is rolling, line the ghost clock up with
      // the moment the reference passed this spot.
      const double speed = env.displaySpeedKmh();
      if (aiDelta > 0 && speed >= 50 && routeProgress >= 0 && routeProgress <= ref.finishProgress) {
        double at;
        ksvAnchorMs = ref.firstTimeAt(routeProgress, &at) ? at : kInfinity;
        ksvAnchorRaceMs = raceMsNow;
      }
    }
    if (truthy(options.ksvTimeReward) && (official || js::isFinite(ksvAnchorMs))) {
      const double rawDelta = official
        ? ref.progressAt(raceMsNow) - ref.progressAt(lastRaceMs)
        : ref.progressAt(ksvAnchorMs + raceMsNow - ksvAnchorRaceMs) - ref.progressAt(ksvAnchorMs + lastRaceMs - ksvAnchorRaceMs);
      // A shortcut join jumps the reference hundreds of metres in one sample.
      const double refDelta = js::max(-cap, js::min(cap, rawDelta));
      const double extra = REWARD_PER_M * options.ksvTimeReward * (aiDelta - refDelta);
      reward += extra;
      ksvReward += extra;
      ksvPaceOn = true;
    }
    if (truthy(options.ksvRouteReward) && aiDelta > 0 && routeProgress >= 0 && routeProgress <= ref.finishProgress) {
      const Vec3& p = env.v.body.position;
      // Compare with the line within ten metres of this progress.
      const double distance = ref.distanceNear(routeProgress, p.x, p.z, 10);
      if (js::isFinite(distance)) {
        // Signed line score: +1 on the line, 0 about 4.7 m away, -1 far off.
        const double closeness = 2 * js::exp(-(distance * distance) / (2 * 4 * 4)) - 1;
        const double extra = REWARD_PER_M * options.ksvRouteReward * aiDelta * closeness;
        reward += extra;
        ksvReward += extra;
        ksvLineOn = true;
      }
    }
  }
  if (truthy(options.gaugeReward)) {
    // A gauge that fills turns into a booster (no net change); spending a booster is not a loss.
    const double gaugeNow = js::min(env.v.state.boostGauge, 1), boostersNow = env.v.state.nitro;
    reward += REWARD_PER_M * options.gaugeReward * (gaugeNow - gauge + js::max(0, boostersNow - boosters));
    gauge = gaugeNow; boosters = boostersNow;
  }
  const bool miniBoostNow = env.v.runtime.physicsState == 2;
  if (truthy(options.miniBoostReward) && miniBoostNow && !miniBoostActive) reward += REWARD_PER_M * options.miniBoostReward;
  miniBoostActive = miniBoostNow;
  const bool exceedingNow = env.v.runtime.instantAccelerationActive;
  reward += REWARD_PER_M * exceedReward.update(exceedingNow, speedKmh, env.displaySpeedKmh(), options.repeat, options.lowSpeedExceedReward);
  exceeding = exceedingNow;
  reward += shortcutBonus;
  shortcutBonus = 0;
  potential = potentialNow;
  lastRouteDistance = routeDistance;
  lastRaceMs = raceMsNow;
  progress = potentialNow - start;
  if (rescued != 0) creepProgress = progress;
  const double creepWindow = decisionsFor(CREEP_TICKS, options.repeat);
  const bool creeped = steps - creepStep >= creepWindow && progress - creepProgress < CREEP_MIN_M;
  if (steps - creepStep >= creepWindow) { creepStep = steps; creepProgress = progress; }
  if (potentialNow > best + 1) { best = potentialNow; bestStep = steps; }
  const double below = observe();
  missingGroundSteps = below <= 1 ? 0 : missingGroundSteps + 1;
  int done = 0;
  if (ended == Done::Finished) { outcome = Outcome::finished; done = 1; }
  else if (ended == Done::Fell || missingGroundSteps > decisionsFor(MISSING_GROUND_GRACE_TICKS, options.repeat)) {
    outcome = Outcome::fell; reward -= FALL_PENALTY; done = 1;
  }
  else if (rescued != 0 && rescues >= RESCUE_LIMIT) {
    // Three rescues means the kart is looping into the same hole.
    outcome = Outcome::fell; reward -= FALL_PENALTY; done = 1;
  }
  else if (reversed) { outcome = Outcome::stuck; reward -= STALL_PENALTY; done = 1; }
  else if (ended == Done::Stuck) { outcome = Outcome::stuck; reward -= STALL_PENALTY; done = 1; }
  else if (steps - bestStep > decisionsFor(STALL_TICKS, options.repeat)) { outcome = Outcome::noProgress; reward -= STALL_PENALTY; done = 1; }
  else if (creeped) {
    // Grinding a wall at walking pace is not driving.
    outcome = Outcome::noProgress; reward -= STALL_PENALTY; done = 1;
  }
  else if (steps >= (options.finishAware && official
    ? js::max(options.maxSteps, js::trunc(300 / (options.repeat * 0.016)))
    : options.maxSteps)) { outcome = Outcome::truncated; done = 2; }
  if (done == 1 && outcome != Outcome::finished && weakSpots) weakSpots->lose(section, FAILURE_SECONDS);
  const Vehicle& vehicle = env.v;
  telemetry.update(options.repeat, vehicle.runtime.physicsState, speedBeforeKmh, speedKmh, wallNow, vehicle.state.drifting,
    vehicle.state.nitro, vehicle.runtime.speedSlotCount, vehicle.state.boostTime, progress,
    ended == Done::Finished ? raceMs : raceMsNow, official, linked);
  *doneOut = done;
  return reward;
}

/** Fills obs; returns the floor-probe fraction under the car (Infinity = nothing below). */
double RlEnv::observe() {
  const TrackInfo& info = scene->info;
  const Vehicle& v = env.v;
  const State& st = v.state;
  const Body& body = v.body;
  const Vec3& p = body.position;
  float* o = obs;
  double fx = body.forward.x, fz = body.forward.z, h = js::hypot(fx, fz);
  if (h == 0 || js::isNaN(h)) h = 1;
  fx /= h; fz /= h;
  double rx = body.right.x, rz = body.right.z;
  h = js::hypot(rx, rz);
  if (h == 0 || js::isNaN(h)) h = 1;
  rx /= h; rz /= h;
  Vec3 a = vec(p.x, p.y + 1, p.z), b;
  const Vec3 down7 = vec(0, -7, 0), downFall = vec(0, -FALL_PROBE_M, 0);
  int bestTriangle;
  const double below = scene->queryBest(a, downFall, false, &bestTriangle, env.track.physicsVersion);
  const double ground = below <= 1 ? p.y + 1 - FALL_PROBE_M * below : p.y;
  speedKmh = env.displaySpeedKmh();
  int i = 0;
  auto put = [&](double value) { o[i++] = static_cast<float>(value); };
  put(st.forwardSpeed / 60); put(st.lateralSpeed / 20); put(body.linearVelocity.y / 20);
  put(js::max(-2, js::min(2, st.yawRate / 3))); put(body.forward.y * 2); put(body.right.y * 2);
  put(st.steering * 5); put(st.drifting ? 1 : 0); put(st.driftDirection);
  put(js::min(st.driftTime, 2) / 2); put(js::max(-1.5, js::min(1.5, st.slipAngle)));
  put(js::min(st.boostGauge, 1.5)); put(st.nitro / 2); put(js::min(st.boostTime, 3) / 3);
  const double phase = v.runtime.physicsState, exceedCapacity = v.tuning.instAccelGaugeLength;
  put(phase == 1 ? 1 : 0); put(wall ? 1 : 0);
  // drift boost, booster, dual booster; transformed karts push harder while boosting
  put(phase == 2 ? 1 : 0); put(phase == 3 || phase == 4 ? 1 : 0); put(phase == 10 ? 1 : 0);
  const double slot = v.runtime.animationSlot;
  put(slot == 2 || slot == 4 || slot == 5 || slot == 6 ? 1 : 0);
  put(exceedCapacity > 0 ? v.runtime.instantGauge / exceedCapacity : 0);
  put(v.runtime.instantAccelerationActive ? 1 : 0);
  const double chargerCapacity = static_cast<double>(js::toUint32(v.tuning.chargerSystemBoosterUseCount));
  const bool chargerEnabled = v.runtime.chargerEnabled && chargerCapacity > 0;
  put(chargerEnabled ? 1 : 0);
  put(chargerEnabled ? js::min(1, static_cast<double>(js::toUint32(v.runtime.chargerPendingUses)) / chargerCapacity) : 0);
  put(chargerEnabled && v.runtime.chargerActive ? 1 : 0);
  const double useTime = js::isNaN(v.tuning.chargerSystemUseTime) || v.tuning.chargerSystemUseTime == 0 ? 0 : v.tuning.chargerSystemUseTime;
  const double chargerDuration = js::max(1, useTime);
  const double chargerRemaining = chargerEnabled && v.runtime.chargerActive
    ? js::max(0, js::min(1, (v.runtime.chargerExpiryMs - v.runtime.currentUpdateMs) / chargerDuration)) : 0;
  put(chargerRemaining);
  put(official && env.now - env.startAt < 100 ? 1 : 0);
  put(prev[0]); put(prev[1]); put(prev[2]); put(prev[3]);
  put(prev[4]);
  const double airborne = js::min(1, js::max(0, (p.y - ground) / 5));
  put(js::max(airborne, info.hasJumpHint ? info.jumpHint[section] : 0));
  for (int g = 0, s = section; g < N_GATES; g++, s = info.next[s]) {
    const Gate& gate = info.gateOut[s];
    const double dx = gate.c.x - p.x, dz = gate.c.z - p.z;
    put(js::max(-4, js::min(4, (dx * fx + dz * fz) / 100)));
    put(js::max(-4, js::min(4, (dx * rx + dz * rz) / 100)));
    put(js::max(-2, js::min(2, (gate.c.y - p.y) / 30)));
    put(gate.n.x * fx + gate.n.z * fz); put(gate.n.x * rx + gate.n.z * rz);
  }
  const int rays = 11;
  for (int k = 0; k < rays; k++) {
    const double dx = fx * RAY_COS[k] + rx * RAY_SIN[k], dz = fz * RAY_COS[k] + rz * RAY_SIN[k], range = RAY_RANGE[k];
    double x = p.x, z = p.z, y = ground, dist = 0, hit = range, drop = 0;
    for (double step : RAY_STEPS) {
      if (dist >= range) break;
      const double nx = x + dx * step, nz = z + dz * step;
      a.x = nx; a.y = y + 3; a.z = nz;
      const double f = scene->queryBest(a, down7, false, &bestTriangle, env.track.physicsVersion);
      if (!(f <= 1)) {
        // Road ends inside this step: a wall in between counts as a wall, otherwise locate the edge.
        a.x = x; a.y = y + 0.6; a.z = z; b.x = nx - x; b.y = 0; b.z = nz - z;
        const double w = scene->queryBest(a, b, true, &bestTriangle, env.track.physicsVersion);
        if (w <= 1) { hit = dist + step * w; break; }
        double lo = 0, hiEdge = 1;
        for (int r = 0; r < 3; r++) {
          const double mid = (lo + hiEdge) / 2;
          a.x = x + dx * step * mid; a.y = y + 3; a.z = z + dz * step * mid;
          if (scene->queryBest(a, down7, false, &bestTriangle, env.track.physicsVersion) <= 1) lo = mid; else hiEdge = mid;
        }
        hit = dist + step * lo; drop = 1; break;
      }
      const double ny = y + 3 - 7 * f;
      a.x = x; a.y = y + 0.6; a.z = z; b.x = nx - x; b.y = ny - y; b.z = nz - z;
      const double w = scene->queryBest(a, b, true, &bestTriangle, env.track.physicsVersion);
      if (w <= 1) { hit = dist + step * w; break; }
      x = nx; z = nz; y = ny; dist += step;
    }
    o[i + k] = static_cast<float>(js::min(hit, range) / 80);
    o[i + rays + k] = static_cast<float>(drop);
  }
  double last, metres;
  finishContext(info, env.track.requireRouteState(), env.laps, &last, &metres);
  o[80] = static_cast<float>(last);
  o[81] = static_cast<float>(metres / 1000);
  return below;
}

}  // namespace kart
