// The time attack: one kart against the clock, as the web client runs it. Ports of client/src/timeattack/{lifecycle,
// driving-loop,driving-input-bridge,automatic-reset,race-reset,start-grid}.ts and of the parts of stage-update.ts that
// act on the physics. The kart itself is LocalRace (multi.h). KartEnv (env.h) is the trainer's race, not this one.
// The missions of the rider school and the story decide in the caller, which may act between the parts of a frame
// (begin, run, end). Not here: the pause (the caller stops the frames), ghosts and the ranked time limit.
#pragma once

#include "multi.h"

#include <vector>

namespace kart {

/** GO comes so long after a restart's first frame. */
constexpr double SOLO_COUNTDOWN_MS = SCENE_AT_GO_MS;

struct SoloOptions {
  bool autoDualBoost = true;
  /** Where the track's scene stands at GO. In the web its clock begins with the restart's first frame. */
  double scenePhaseMs = SCENE_AT_GO_MS;
  /** As the web plays a recorded run: the frame at GO only sets the kart's clock, the first tick begins there. */
  bool restsAtGo = false;
  /** A key counts so long before its frame (asked only by the start boost's window). A recorded run: one tick. */
  double keyLeadMs = 0;
  DrivingInputMode inputMode = DrivingInputMode::Player;
  /** Left and right break a trap's bubble sooner; the keys of a recorded run do not. */
  bool keysEscape = true;
  /** 极速方程: the kart stands so far beside the middle of the start line, in no slot. */
  double startOffset = 0;
  /** A mission with items (license-item-race.ts): the kart and its keys are those of an item race, the track's own traps are off. */
  bool items = false;
  /** 1 or 2. The factor counts over the scene's own when > 0; ms added to the item booster. */
  double itemSlotCapacity = 2, itemBoosterFactor = 0, itemBoosterBonusMs = 0;
  /** A mission course: retire and 리셋 ground end the race as failed (license-mission.ts failLicenseCourseOut). */
  bool failsOffCourse = false;
};

enum class SoloPhase { Idle = 0, Countdown = 1, Racing = 2, FinishAccepted = 3, Result = 4 };

struct SoloRace : LocalRace {
  SoloOptions options;
  // ---- timeattack/lifecycle.ts TimeAttackLifecycle
  SoloPhase phase = SoloPhase::Idle;
  int countdownSubstate = 0;
  double startAtMs = 0, finishAtMs = 0, finishElapsedMs = 0;
  bool finalLapShown = false;
  /** RaceEvent bits of the last frame. */
  int events = 0;
  /** The game's own table: the web's laps, each counted once, but the first from GO. The web's own (LocalRace::bestLapMs) go from line to line. */
  std::vector<double> lapTimes;
  /** Sections with a surface the route came onto in the last frame, each with the state it had there; `resetting`: during a reset. */
  struct Entered { RouteState route; bool resetting; };
  std::vector<Entered> entered;
  /** Where the next resets lead instead of the kart's own section (story-course.ts restoreStoryCheckpoint). */
  bool hasCheckpoint = false;
  RouteState checkpoint;
  /** forceFinish(): the race was decided before the finish line. */
  bool failed = false, cleared = false;

  explicit SoloRace(const Scene& scene, const SoloOptions& options = SoloOptions());

  /** restartTimeAttackRace: the kart in its place, everything else as before the countdown. */
  void restart(double nowMs, int startSlot = 0);
  /** One frame: the keys lost since the last one (the window's focus), then its presses in their order. */
  void frame(double nowMs, const InputEvent* keys = nullptr, int count = 0, bool keysLost = false);
  /** The parts of a frame: up to its keys, the physics and the route, laps and what follows. No frame at GO with restsAtGo. */
  void begin(double nowMs, const InputEvent* keys, int count, bool keysLost = false);
  void run();
  void end();
  /** lifecycle.ts forceFinish; false when the race does not run. */
  bool forceFinish(bool asFailed);
  /** A key of the countdown, so many ms before GO. */
  struct EarlyKey { double beforeMs; InputEvent key; };
  /** restart() and the countdown with these keys, oldest first, up to and with the frame at GO; ends a tick there as well. */
  void restartAtGo(double nowMs, double tickMs, int startSlot = 0, const std::vector<EarlyKey>& keys = {});
  /** Forward was held long before GO: the key is down, without the start boost. */
  void pressForwardBeforeGo();

  bool racing() const override { return phase == SoloPhase::Racing; }
  double raceTimeOf(double clockMs) const override { return js::toInt32(clockMs - startAtMs); }

  void routeEffect(Command command, double direction) override;
  void enterSurface() override;

 protected:
  bool resetAllowed() const override { return finishAtMs == 0; }
  void restoreCheckpoint() override;

 private:
  double commandClock = 0, lapBefore = 0;

  void placeAtStart(int slot);
  void tickLifecycle();
  bool restsNow() const { return options.restsAtGo && racing() && frameClock == startAtMs; }
  bool offCourse(bool resetRequested) const;
};

}  // namespace kart
