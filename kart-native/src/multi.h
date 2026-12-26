// One player's part of a multiplayer race (speed or item): ports of client/src/multiplayer/local-race-runtime.ts,
// race-session-update.ts and outgoing-race-motion.ts, client/src/vehicle/{normal-race-coordinator,
// remote-vehicle-motion}.ts, client/src/world/reset-clearance.ts and, from client/src/generated/, the race lifecycle
// (library.js OQ, NR), the staged reset (vehicle.js mL, wL) and the collision of two karts (world.js Pi0, Di0).
// The other karts are bodies the caller predicts; the network, the items' rules and the drawing are the caller's too.
// Of the special modes (RaceMode) only what they change in the race itself; LTE is not here.
// LocalRace is what the time attack (solo.h) has of this as well.
#pragma once

#include "env.h"
#include "item_effects.h"
#include "motion.h"
#include "traps.h"
#include "warp.h"
#include "giant.h"
#include "city.h"

#include <vector>

namespace kart {

// ---------------------------------------------------------------- the collision of two karts (world.js)

/** A kart as the pair test sees it, in the wire frame: (x, -z, y) of the game's. */
struct PairBody {
  Vec3 position;
  Mat3 rotation;
  Vec3 velocity, angularVelocity;
  double mass = 100, halfWidth = 0, halfLength = 0, scaleX = 1, scaleY = 1;
};
struct PairResponse { Vec3 linear, angular; double strength = 0; };
/** Pi0: what `own` gets when it hits `other`; false when they do not touch or move apart. */
bool kartPairResponse(const PairBody& own, const PairBody& other, double balance, double collisionScale,
  double framerateFactor, PairResponse* out);

struct Quaternion { double w = 1, x = 0, y = 0, z = 0; };
/** RL: the body's axes as a matrix of the wire frame. */
Mat3 wireRotation(const Vec3& right, const Vec3& forward, const Vec3& up);
/** PL: the body's rotation in the wire frame. */
Quaternion wireQuaternion(const Body& body);
/** driving/orientation-math.ts matrixFromQuaternion */
Mat3 matrixFromQuaternion(const Quaternion& quaternion);

/** Another racer in the next step: what RemoteFleet.forEachCollisionBody hands to the collision. */
struct RemoteKart { int slot = 0; PairBody body; double collisionScale = 1; };

// ---------------------------------------------------------------- the race

/** vehicle.js pr, mL, wL: the staged reset. */
struct ResetStage { int phase = 0; double startMs = 0; };

/** vehicle/remote-vehicle-motion.ts VehicleMotionSender */
struct MotionSequences {
  double landing = 0, collision = 0, strength = 0;
  void capture(const Runtime& runtime);
};

/** The web's time attack begins the track's scene with its countdown. */
constexpr double SCENE_AT_GO_MS = 7000;

/**
 * One player's kart on its track, alone or with others: the coordinator's tick, the staged reset and what asks for it,
 * the warps, the traps, the transform animation and the lap times. The two kinds of race own the clocks and the phases.
 */
struct LocalRace : CommandSink, RouteListener {
  const Scene* scene;
  Track track;
  Vehicle v;
  /** Made for every race: outside an item race the water mines and springs of a track use it. */
  ItemEffects effects;
  WorldMotion motion;
  KartAnimation animation;
  DrivingInputAccumulator acc;
  ResetStage reset;
  WarpNext warp;
  HazardTraps traps;

  /** The clock of the tick, and the ones of the track's scene and of the warps in it. */
  double frameClock = 0, sceneClock = 0, warpClock = 0;
  /** The input the last tick drove with. */
  DrivingInput applied;
  /** Resets begun and jumps of warps done, since the race was made. */
  double resets = 0, teleports = 0;
  double bestLapMs = 0, timedLap = 0, lapStartedAtMs = 0;
  MotionSequences sequences;

  explicit LocalRace(const Scene& scene, bool withOthers);
  LocalRace(const LocalRace&) = delete;
  LocalRace& operator=(const LocalRace&) = delete;
  virtual ~LocalRace() = default;

  virtual bool racing() const = 0;
  /** Milliseconds since GO of a time on the frame clock. */
  virtual double raceTimeOf(double clockMs) const = 0;
  double laps() const { return scene->hasLapTarget ? scene->lapTarget : scene->laps; }
  /** false: a reset runs already, the race is over or the kart cannot be reset now. */
  virtual bool requestReset(bool playerRequested);
  bool resetSuspended() const { return reset.phase == 1 || reset.phase == 2; }
  bool resetVisible(double nowMs) const;

  void enterWarpNext() override;

 protected:
  /** The rules that differ in a race with others. */
  const bool withOthers;
  Vec3 previousPosition;
  /** The frame clock when the scene began; until then it stands there. */
  double sceneAnchor = 0;
  double lowSpeedResetStartedAt = 0, lastPhysicsState = 0;
  bool resetSoundPending = false;

  virtual bool resetAllowed() const = 0;
  /** The mode does not let the player reset now. */
  virtual bool resetRefused(bool) { return false; }
  virtual bool lowSpeedReset() const { return true; }
  /** true: the reset led to a place of the mode's own instead of the course. */
  virtual bool completeOwnPose() { return false; }
  /** Before a reset looks up its section. */
  virtual void restoreCheckpoint() {}
  /** The karts of the others, in the coordinator's turn. */
  virtual void meetOthers() {}
  void checkLowHeightReset();
  void checkAutomaticReset();
  void advanceReset();
  void completeCheckpointPose();
  void carryOut(const WarpActions& actions);
  /** vehicle/normal-race-coordinator.ts: a new one starts where the kart is. */
  void startCoordinator();
  void runCoordinator();
  /** First and last in every tick, also in one without physics. */
  void beginScene() { motion.beginTick(frameClock); }
  void renderScene();
  void feedAnimation(double nowMs);
  /** vehicle/normal-coordinator.ts LapTiming: true, and the lap's time, when one was finished. */
  bool updateLapTiming(double nowMs, double* finishedMs);

 private:
  bool warpLandingPending = false;
};

enum class RacePhase { Ready = 0, Countdown = 1, Racing = 2, PostFinish = 3, Result = 5 };

/** What happened in one tick; the bits are those of KcRaceEvent. */
namespace RaceEvent {
constexpr int Prepare = 1, Three = 2, Two = 4, One = 8, Go = 16, Lap = 32, FinalLap = 64, Finish = 128,
  ForcedFinish = 256, FinishSignal = 512, RaceOver = 1024, Results = 2048, Reset = 4096, GaugeFull = 8192,
  TeamGaugeFull = 16384, SlotsSwapped = 32768, ResetRefused = 65536;
}

/** library.js OQ: the phases of a race, on a clock that begins 6 s before GO. */
struct RaceLifecycle {
  RacePhase state = RacePhase::Ready;
  double startAtMs = 0, finishedElapsedMs = 0, finishSignalAtMs = 0, raceOverAtMs = 0;
  int countdownStep = 0;
  bool raceOverShown = false;
  double lastAnnouncedLap = 1;

  void scheduleStart(double atMs);
  /** Both return the event bits of what they started. */
  int acceptFinishSignal(double atMs);
  int acceptRaceOver(double atMs);
  int update(double nowMs, double lap, double laps, bool resultsReady);
};

/** generated/library.js vI, as far as a kind changes the race itself. A roadblock race is one for its runner and another for the rest. */
enum class RaceMode { Ordinary = 0, Grip = 1, Shadow = 2, Giant = 3, Runner = 4, Blocker = 5, Brawl = 6, Brave = 7, Flag = 8, Deathmatch = 9, City = 10 };

/** One of the places the service or the track gives (flag, deathmatch), or a team's start line (brave). */
struct StartFrame { Vec3 position, forward; };

struct MultiplayerOptions {
  RaceMode mode = RaceMode::Ordinary;
  /** Flag and deathmatch: the place of every slot. Brave: the line of the red team (slots 0-3) and of the blue one (4-7). */
  std::vector<StartFrame> starts;
  int slot = 0;
  bool items = false, team = false;
  int speed = 0;
  bool adjustFramerate = false;
  /** Item races: over the scene's own factor when > 0; ms added to the item booster. */
  double itemBoosterFactor = 0, itemBoosterBonusMs = 0;
  bool autoDualBoost = true;
  /** Where the track's scene stands at GO. The web's stands where each client's own first frame has put it. */
  double scenePhaseMs = SCENE_AT_GO_MS;
};

struct MultiplayerRace final : LocalRace {
  MultiplayerOptions options;
  RaceLifecycle lifecycle;
  /** In slot order. */
  std::vector<RemoteKart> remotes;
  double clientFps = 60;

  bool scheduled = false;
  double clockOriginMs = 0;
  bool naturallyFinished = false, startBoosted = false, resultsReady = false;
  bool hasFinishDeadline = false, hasRaceOver = false, hasForcedElapsed = false;
  double forcedElapsedMs = 0;
  std::vector<double> lapTimes;
  /** Of the last step: event bits, the slots hit (bit per slot below 32) and the hardest hit. */
  int events = 0;
  uint32_t kartHits = 0;
  double kartHitStrength = 0;
  double teamGaugeFullAtMs = 0;
  bool hasTeamGaugeFull = false;
  /** The kart on the start line before it moved to its place: the axes every racer starts with. */
  Body startPose;
  /** The caller's clock at the last step. */
  double lastNowMs = 0;
  /** Giant race: the own kart and, by slot, the others; `giantsOver` once the room is finished, `giantsCleared` after it. */
  GiantKart giant, giants[8];
  bool giantsOver = false, giantsCleared = false;
  /** multiplayer/deathmatch-runtime.ts, as far as it holds the kart. */
  struct { double fallY = 0; bool alive = true, ended = false, pendingFall = false, racing = false; } life;
  /** 卡丁城: the caller fills it in before the first step. `emptyTank`: a reset leads no farther than the node lets it. */
  City city;
  bool emptyTank = false;
  /** Where the last reset to a road put the kart, for the node; the event bit Reset says when. */
  CityPose respawn;

  MultiplayerRace(const Scene& scene, const MultiplayerOptions& options);

  /** vehicle/race-start-slots.ts raceStartPosition for this track: the release's single row of eight, in a brawl seven rows. */
  Vec3 startPosition(int slot);
  /** The axes of that place; a flag or deathmatch race has a place of its own for every slot. */
  const Body& startBody(int slot) const;
  int places() const { return options.mode == RaceMode::Brawl ? 50 : 8; }
  /** Without a course: the route tells neither a lap nor a rank. */
  bool withoutCourse() const { return options.mode == RaceMode::Flag || options.mode == RaceMode::Deathmatch; }
  bool suspendedLife() const { return life.pendingFall || !life.alive || life.ended; }
  /** city-session.ts localDesignPose, teleportLocal, resetToRoad (`road` null: the nearest) */
  CityPose cityPose() const;
  void teleport(const CityPose& pose);
  bool resetToRoad(const CityRoad* road);
  /** city-local-kart.ts retuneCityVehicle: the scene has another kart now. A teleport has to follow. */
  void changeKart();
  bool requestReset(bool playerRequested) override;
  /** The service's word on the own life; `respawnSlot` >= 0: a new one begins at that place. */
  void setLife(bool alive, bool ended, double fallY, int respawnSlot);

  /** scheduleLocalRaceStart; false when it was given before or is no time. */
  bool schedule(double startAtMs);
  /** acceptLocalRaceEndTiming; the times count once, `resultsReady` always. */
  void acceptEnd(bool hasDeadline, double finishDeadlineMs, bool hasOver, double raceOverAtMs, bool results);
  /** One input batch (updateRaceSession up to the snapshot); more than one per tick work as one. */
  void dispatchKeys(double nowMs, const InputEvent* events, int count);
  void cancelKeys();
  /** The karts of the next step; they stay until replaced. */
  void setRemotes(const RemoteKart* karts, int count);
  /** updateLocalRace, then what the drawing hands back to the physics and the sender's counters. */
  void step(double nowMs);

  bool racing() const override { return lifecycle.state == RacePhase::Racing; }
  double elapsedMs(double nowMs) const;
  /** Milliseconds since GO, negative before it; stands at the end of the own race. */
  double raceClockMs(double nowMs) const;
  double raceTimeOf(double clockMs) const override { return js::toInt32(clockMs - js::toUint32(clockOriginMs + 6000)); }

  void routeEffect(Command command, double direction) override;

 protected:
  bool resetAllowed() const override { return racing() && options.mode != RaceMode::Deathmatch; }
  bool resetRefused(bool playerRequested) override;
  bool lowSpeedReset() const override { return options.mode != RaceMode::Flag; }
  bool completeOwnPose() override;
  void meetOthers() override;

 private:
  double commandNowMs = 0;
  int pendingEvents = 0;
  bool wasColliding[64];
  bool inputTaken = false, resultShown = false;

  std::vector<Body> startBodies;

  void newVehicle();
  void checkCityReset();
  void updateLife();
  void lockLife();
  bool startBoosterWindow(double nowMs) const;
  void updateRace(double nowMs);
};

/** world/reset-clearance.ts clearResetPose */
struct ResetPose { Vec3 position, forward, up; };
ResetPose clearResetPose(Track& track, const ObstacleManager& obstacles, const Vehicle& vehicle,
  const RouteSection& section, const ResetPose& pose);

}  // namespace kart
