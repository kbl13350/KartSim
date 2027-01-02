// The headless race: ports of bench/kartenv.ts (KartEnv, KartAnimation), client/src/input/driving-input.ts
// and the parts of client/src/vehicle/normal-race-coordinator.ts a solo race runs.
#pragma once

#include "track.h"

namespace kart {

/** Six digital keys plus the instant-acceleration key, exactly what a keyboard player has. */
struct Keys { bool up = false, down = false, left = false, right = false, drift = false, boost = false, exceed = false; };

enum class Done { Running, Finished, Fell, Stuck };

/** Who arms the dual booster; see bench/kartenv.ts DualBoost. */
enum class DualBoost { Auto, Keys, Assist };

namespace DrivingAction {
constexpr int SteerLeft = 0, SteerRight = 1, Forward = 2, Reverse = 3, Drift = 4, UseItemOrBooster = 5,
  ReorderItems = 6, GaugeState = 8, Reset = 11;
}

struct InputEvent { int action = 0; bool down = false; };
enum class DrivingInputMode { Player, AiV1 };

/** What the accumulator reports its effects to: the race (`DrivingInputReporter`). */
struct CommandSink {
  virtual void routeEffect(Command command, double direction) = 0;
 protected:
  ~CommandSink() = default;
};

/** input/driving-input.ts DrivingInputAccumulator */
struct DrivingInputAccumulator {
  bool leftHeld = false, rightHeld = false, rawDriftHeld = false, derivedDriftHeld = false;
  double forwardSource = 0, reverseSource = 0, rawSteer = 0;
  bool swapForwardReverse = false, invertSteering = false;
  int actionMarkerWord = 0;
  bool forwardBatchGate = false, forwardBatchDown = false;
  int driftPressCount = 0;
  bool driftReleaseMarker = false;

  void dispatch(const InputEvent* events, int count, CommandSink& env, DrivingInputMode mode = DrivingInputMode::Player);
  /** Lets go of every key; the counters and marks of the drift key stay. */
  void cancel();
  DrivingInput snapshot() const;

 private:
  bool aiDriftRequested = false;
  int lastCounter = 0;
  bool repeatedCountersteer = false;
  void clearPull() { lastCounter = 0; repeatedCountersteer = false; }
  void dispatchOne(const InputEvent& event, CommandSink& env, DrivingInputMode mode, bool canSteer);
  void updateDriftChord(bool pressed, CommandSink& env, DrivingInputMode mode, bool canSteer);
  void setRawSteer(double direction);
};

/** bench/kartenv.ts KartAnimation: the kart model's transform animation, which feeds back into physics. */
struct KartAnimation {
  double state = 0, enteredAt = 0, overrideMs = 0;
  const double* clips = nullptr;  // 8 entries, NaN where the model has no clip

  double update(double time, bool charging, double transformTime, double dualMode, double physicsState);
  double enterDualUse();
  /** updateCurrentState: a frame without a driving sample only lets the running clip go on to the next. */
  double updateCurrent(double time);

 private:
  bool has(double clip) const;
  void enter(double clip, double time, double duration);
};

struct StepResult { bool wall = false; Done done = Done::Running; double raceMs = 0; };

struct KartEnv : CommandSink {
  const Scene* scene = nullptr;
  Track track;
  Vehicle v;
  double laps = 0, tickMs = 16, preStartTicks = 0;
  double now = 0, startAt = 0;
  Keys held;
  Done done = Done::Running;
  double raceMs = 0;
  /** Lifetime count of forced resets (fall rescue, rail reset, stall rescue). */
  double rescues = 0;
  DualBoost dualBoost = DualBoost::Auto;
  /** "assist": the key events the environment put in front of the driver's own in the last step(), if any. */
  InputEvent lastTap[2];
  int lastTapCount = 0;
  double taps = 0;
  std::vector<double> lapTimes;

  DrivingInputAccumulator acc;
  KartAnimation animation;
  /** The track's moving obstacles as this race sees them (bench/obstacle-scene.ts); empty on most tracks. */
  ObstacleManager obstacles;

  /** Set by the server's --trace mode: every tick is written to this file (see traceRaceTick). */
  void* traceFile = nullptr;
  int traceIndex = 0;
  const void* traceOwner = nullptr;

  void attach(const Scene& scene, DualBoost dualBoost = DualBoost::Auto, PhysicsVersion physicsVersion = PhysicsVersion::Current);
  /** Official start: countdown with motion locked, then GO. `startSlot` < 0 is the single start place. */
  void reset(int startSlot = -1);
  /** Standing start at an arbitrary pose inside a route section: no countdown, no start boost. */
  void resetAt(int section, const Vec3& position, const Vec3& forward);
  StepResult step(const Keys& keys);
  /**
   * One tick driven by a 指法 file's ordered key events instead of held keys, so pulses inside one tick survive
   * (live/live-trajectory.ts driveByEdges). `fileHeld` is what the events have left pressed and `seenRescues` the
   * rescue count the caller last saw; both are the caller's and are updated here.
   */
  StepResult stepEdges(const InputEvent* edges, int count, Keys& fileHeld, double& seenRescues);
  /** The input accumulator's reporter (KartEnv.route). */
  void routeEffect(Command command, double direction) override;
  /** The time-attack reset: back onto the track at the current section (also the game client's reset key). */
  void resetFromCurrentSection();
  double displaySpeedKmh() const { return v.runtime.cachedDisplaySpeedKmh; }

 private:
  Vec3 previousPosition;
  double lowSpeedResetStartedAt = 0, lastLap = 0, lastLapAt = 0, lastPhysicsState = 0;

  void newVehicle();
  void beginRace();
  bool tapDualBooster(const Keys& keys);
  double commandTime() const;
  void applyKeys(const Keys& keys);
  StepResult advance();
  void repairBackwardRouteJump(const RouteState& before, const Vec3& positionBefore, double rescuesBefore);
  void runCoordinator();
};

/** Writes one race tick as text; defined by the server, which knows the trainer's view of the race. */
void traceRaceTick(void* file, int index, const void* owner);

}  // namespace kart
