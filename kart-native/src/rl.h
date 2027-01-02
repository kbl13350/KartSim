// The trainer's view of a race: ports of bench/kartrl.ts (RlEnv) and its helpers action-space.ts,
// finish-context.ts, exceed-reward.ts, reverse-guard.ts, weak-spots.ts, race-telemetry.ts and no-link.ts.
#pragma once

#include "env.h"

#include <map>
#include <set>
#include <string>
#include <utility>

namespace kart {

constexpr int N_ACTIONS = 96;
constexpr int N_GATES = 5;
constexpr int OBS_DIM = 82;
constexpr int TELEMETRY_FIELDS = 14;

namespace Outcome { constexpr int running = 0, finished = 1, fell = 2, stuck = 3, noProgress = 4, truncated = 5; }

/** The env server's random number generator (mulberry32), shared by every race of a process. */
struct Rng {
  uint32_t seed = 0;
  double next();
};

/** bench/weak-spots.ts */
struct WeakSpots {
  std::vector<double> loss, visits, cumulative;
  std::vector<std::vector<int>> windows;
  double total = 0;
  double picks = 0, sinceHalved = 0;

  void init(int sections, const std::vector<StartPoint>& starts, const std::vector<int>& next, const std::vector<double>& chord);
  void visit(int section);
  void lose(int section, double seconds);
  double score(int section) const;
  int pick(Rng& rng);
  std::string summary(int top = 5) const;

 private:
  void refresh();
};

/** bench/exceed-reward.ts */
struct ExceedRewardTracker {
  bool active = false;
  double windowSteps = 0, cooldownSteps = 0, startKmh = 0, peakKmh = 0;
  void reset(bool nowActive);
  double update(bool nowActive, double speedBeforeKmh, double speedAfterKmh, double repeat, double rewardPerKmh);
};

/** bench/no-link.ts: which key presses begin a Link drift, and the filter of the 禁止 Link switch. */
struct LinkGuard {
  /** The keys pressed for the last decision. */
  Keys held;
  /** The held drift key has begun a drift. */
  bool started = false;
  /** Link starts that were pressed, and drift presses the filter left out, since reset(). */
  double links = 0, blocked = 0;
  /** Whether the last next() pressed a Link start. */
  bool linked = false;

  void reset();
  /** The keys to press for the coming decision: `want`, or `want` without the drift key. */
  Keys next(const Keys& want, bool waiting, bool forbid);
};

/** bench/race-telemetry.ts */
struct RaceTelemetry {
  double ticks = 0, boostTicks = 0, dualTicks = 0, fullTicks = 0;
  double wallKmh = 0, distance = 0, speedSum = 0, top = 0;
  double startS = -1, startBoost = 0;
  double drifts = 0, driftTicks = 0;
  bool wasDrifting = false;
  double cutS = 0, lastState = 0, lastBoostTimeS = 0, progress = 0, links = 0;
  double speeds[160];

  RaceTelemetry() { reset(); }
  void reset();
  void update(double sampleTicks, double physicsState, double speedBeforeKmh, double speedKmh, bool wall, bool drifting,
    double boosters, double boosterCapacity, double boostTimeS, double progressM, double raceMs, bool official, bool linked);
  void values(double* out) const;
};

struct RlOptions {
  PhysicsVersion physicsVersion = PhysicsVersion::Current;
  bool reverseStart = false, finishAware = true, finishDriftGuard = true;
  /** 禁止 Link: the drift key of a Link start is not pressed (no-link.ts). */
  bool noLink = false;
  double repeat = 2, maxSteps = 1000, officialProb = 0.25;
  double gaugeReward = 0, miniBoostReward = 0, lowSpeedExceedReward = 0;
  bool hasWallPenalty = false;
  double wallPenalty = 0;
  bool flyingStart = false;
  bool hasStartSection = false;
  int startSection = 0;
  double localWallPenalty = 0, localSectionStart = -1, localSectionEnd = -1, wallSpeedPenalty = 0;
  double shortcutReward = 0, shortcutPenalty = 0, shortcutPractice = 0;
  double ksvTimeReward = 0, ksvRouteReward = 0, ksvStartProb = 0, weakStartProb = 0;
  Rng* rng = nullptr;
  /** The loss record weakStartProb draws from; one per env process, shared by its races. */
  WeakSpots* weakSpots = nullptr;
};

struct RlEnv {
  float obs[OBS_DIM];
  KartEnv env;
  double steps = 0, progress = 0, raceMs = 0, speedKmh = 0;
  int outcome = 0;
  /** Diagnostics only. */
  double ksvReward = 0;
  bool ksvPaceOn = false, ksvLineOn = false, ksvStarted = false, weakStarted = false;
  double ksvStartCount = 0, weakStartCount = 0;
  RaceTelemetry telemetry;
  /** The drift keys of this episode as no-link.ts sees them. */
  LinkGuard link;
  /** The action the last step() really drove with: after the finish drift guard and the Link guard. */
  int lastAction = 0;
  /** Lifetime shortcut diagnostics; intentionally survive episode resets. */
  std::map<int, double> shortcutEntries, shortcutChoices;

  void attach(const Scene& scene, const RlOptions& options);
  /** forceOfficial: -1 not given, 0 false, 1 true. */
  void reset(int forceOfficial = -1);
  /** Returns the reward; `done` gets 0 = running, 1 = terminated, 2 = time-limit truncated. */
  double step(int action, int* done);
  int actionFor(int action) const;

 private:
  const Scene* scene = nullptr;
  RlOptions options;
  double base = 0, potential = 0, start = 0, best = 0, bestStep = 0;
  int section = 0;
  bool official = false, wall = false;
  double prev[5] = { 0, 0, 0, 0, 0 };
  double gauge = 0, boosters = 0;
  bool miniBoostActive = false;
  double missingGroundSteps = 0, shortcutBonus = 0, lastRouteDistance = 0, lastRaceMs = 0;
  double rescuesSeen = 0, rescues = 0, bestDistance = 0, rescueGrace = 0, guardLap = 0;
  double creepStep = 0, creepProgress = 0;
  /** Practice-only ghost clock: reference time and env time at the same point. */
  double ksvAnchorMs = 0, ksvAnchorRaceMs = 0;
  std::map<int, int> shortcutPreferred;
  std::set<std::pair<double, int>> shortcutAwarded;
  bool exceeding = false;
  ExceedRewardTracker exceedReward;

  void stockForFlyingStart();
  bool resetOnReference();
  double local() const;
  void follow();
  double observe();
};

int encodeAction(const int* choice);
void decodeAction(int action, int* choice);

}  // namespace kart
