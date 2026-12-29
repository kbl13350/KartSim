// See solo.h.
#include "solo.h"

namespace kart {

SoloRace::SoloRace(const Scene& s, const SoloOptions& chosen) : LocalRace(s, false), options(chosen) {
  VehicleRace race;
  // hazard-traps.ts gives a kart its effects only on a track with traps.
  race.itemEffects = s.trapField.traps.empty() && !options.items ? nullptr : &effects;
  race.itemMode = options.items;
  Tuning tuning = s.tuning;
  if (options.items) {
    // race-asset-builder.ts: itemRaceVehicleSpec and the lesson's own slots.
    tuning.itemSlotCapacity = options.itemSlotCapacity;
    if (options.itemBoosterFactor > 0) tuning.boostAccelFactorOnlyItem = f32(options.itemBoosterFactor);
    else if (defined(s.itemBoosterFactor)) tuning.boostAccelFactorOnlyItem = s.itemBoosterFactor;
    if (options.itemBoosterBonusMs != 0) tuning.itemBoosterTime = f32(tuning.itemBoosterTime + options.itemBoosterBonusMs);
  }
  initializeVehicle(v, tuning, s.rawHalfWidth, s.rawHalfLength, s.scaleX, s.scaleY, s.rawHeight, s.teamBooster,
    s.teamBoosterDirect, race);
  setVehicleDualBoostAuto(v, options.autoDualBoost, s.kartItemId);
  track.hasRouteState = false;
}

// ---------------------------------------------------------------- timeattack/race-reset.ts, start-grid.ts

void SoloRace::restart(double nowMs, int startSlot) {
  frameClock = js::toUint32(js::trunc(nowMs));
  lowSpeedResetStartedAt = 0;
  warpClock = 0;
  reset = ResetStage();
  acc.cancel();
  acc.invertSteering = acc.swapForwardReverse = false;
  applied = acc.snapshot();
  hardCancelVehicleControls(v);
  lastPhysicsState = 0;
  animation.state = animation.enteredAt = animation.overrideMs = 0;
  warp.reset();
  sceneClock = 0;
  motion.reset(0);
  placeAtStart(startSlot);
  startCoordinator();
  if (v.itemEffects) {
    effects.clear();
    effects.events.clear();
    if (!options.items) traps.attach(scene->trapField);
  }
  v.runtime.raceMotionLocked = true;

  phase = SoloPhase::Idle;
  countdownSubstate = 0;
  startAtMs = finishAtMs = finishElapsedMs = 0;
  bestLapMs = timedLap = lapStartedAtMs = 0;
  finalLapShown = false;
  events = 0;
  lapTimes.clear();
  entered.clear();
  hasCheckpoint = failed = cleared = false;
}

void SoloRace::placeAtStart(int slot) {
  resetVehicleFromRoute(v, scene->start.position, scene->start.forward);
  Body& body = v.body;
  const double offset = options.startOffset != 0 ? options.startOffset : f32(f32(slot & 1 ? -((slot >> 1) + 1) : slot >> 1) * f32(2));
  body.position = vec(
    f32(f32(body.right.x * offset) + body.position.x),
    f32(f32(body.right.y * offset) + body.position.y),
    f32(f32(body.right.z * offset) + body.position.z));
  const RayHit* ground = track.rayQuery(vec(body.position.x, f32(body.position.y + 10), body.position.z), vec(0, -100, 0), false);
  if (ground) body.position = ground->point;
  track.resetRouteState(body.position);
  v.state.trackProgress = track.requireRouteState().distance;
}

void SoloRace::restartAtGo(double nowMs, double tickMs, int startSlot, const std::vector<EarlyKey>& keys) {
  double now = js::trunc(nowMs);
  restart(now, startSlot);
  frame(now);
  size_t next = 0;
  std::vector<InputEvent> pressed;
  // ai-input-file.ts AIFrameClock: the last step is shorter, so that one ends at GO.
  while (phase == SoloPhase::Countdown) {
    now = js::min(now + tickMs, startAtMs);
    pressed.clear();
    for (; next < keys.size() && startAtMs - keys[next].beforeMs <= now; next++) pressed.push_back(keys[next].key);
    frame(now, pressed.data(), static_cast<int>(pressed.size()));
  }
}

// ---------------------------------------------------------------- timeattack/lifecycle.ts

void SoloRace::tickLifecycle() {
  const double now = frameClock;
  const double lap = track.requireRouteState().lap;
  switch (phase) {
    case SoloPhase::Idle:
      phase = SoloPhase::Countdown;
      startAtMs = js::toUint32(now + SOLO_COUNTDOWN_MS);
      return;
    case SoloPhase::Countdown: {
      static const double before[5] = { 6000, 3000, 2000, 1000, 0 };
      static const int fired[5] = { RaceEvent::Prepare, RaceEvent::Three, RaceEvent::Two, RaceEvent::One, RaceEvent::Go };
      const int step = countdownSubstate;
      if (!(now >= js::toUint32(startAtMs - before[step]))) return;
      events |= fired[step];
      if (step < 4) { countdownSubstate = step + 1; return; }
      phase = SoloPhase::Racing;
      v.runtime.raceMotionLocked = false;
      return;
    }
    case SoloPhase::Racing: {
      double lapMs = 0;
      const bool newLap = updateLapTiming(now, &lapMs);
      if (newLap) lapTimes.push_back(lapTimes.empty() ? now - startAtMs : lapMs);
      if (lap > laps() && finishAtMs == 0) {
        finishAtMs = now;
        finishElapsedMs = js::toUint32(now - startAtMs);
        events |= RaceEvent::Finish;
        v.runtime.raceMotionLocked = true;
        phase = SoloPhase::FinishAccepted;
      } else if (newLap && lap == laps()) {
        if (!finalLapShown) events |= RaceEvent::FinalLap;
        finalLapShown = true;
      } else if (newLap && lap > 1) {
        events |= RaceEvent::Lap;
      }
      return;
    }
    case SoloPhase::FinishAccepted:
      if (!(now > js::toUint32(finishAtMs + 3000))) return;
      phase = SoloPhase::Result;
      if (!failed) events |= RaceEvent::Results;
      return;
    case SoloPhase::Result:
      return;
  }
}

// ---------------------------------------------------------------- timeattack/stage-update.ts, driving-loop.ts

void SoloRace::frame(double nowMs, const InputEvent* keys, int count, bool keysLost) {
  begin(nowMs, keys, count, keysLost);
  if (restsNow()) synchronizeVehicleClock(v, frameClock);
  else run();
  end();
}

void SoloRace::begin(double nowMs, const InputEvent* keys, int count, bool keysLost) {
  const double now = js::toUint32(js::trunc(nowMs));
  // The browser adds its frames' lengths up; here they are the frames' whole milliseconds, as in a recorded run.
  warpClock += js::max(0, now - frameClock);
  frameClock = now;
  events = 0;
  entered.clear();
  if (phase == SoloPhase::Idle) {
    sceneAnchor = now + SOLO_COUNTDOWN_MS - options.scenePhaseMs;
    if (sceneAnchor != now) motion.reset(sceneAnchor);
  }
  sceneClock = js::max(now, sceneAnchor);
  beginScene();

  advanceReset();
  checkLowHeightReset();
  checkAutomaticReset();
  lapBefore = track.requireRouteState().lap;
  tickLifecycle();

  // driving-input-bridge.ts drainTimeAttackDrivingInput
  commandClock = frameClock > startAtMs ? frameClock - options.keyLeadMs : frameClock;
  if (keysLost) {
    acc.cancel();
    cancelVehicleControls(v);
  }
  if (options.items) {
    // input/item-input.ts ItemInputRouter.route: the item keys belong to the item controller.
    for (int i = 0; i < count; i++) {
      if (!keys[i].down || !racing() || keys[i].action < DrivingAction::SteerLeft || keys[i].action > DrivingAction::Reverse) continue;
      if (keys[i].action == DrivingAction::SteerLeft || keys[i].action == DrivingAction::SteerRight) effects.escapePress();
      effects.directionPress(static_cast<ItemEffectDirection>(keys[i].action));
    }
    std::vector<InputEvent> driving;
    for (int i = 0; i < count; i++)
      if (keys[i].action < DrivingAction::UseItemOrBooster || keys[i].action > DrivingAction::ReorderItems + 1) driving.push_back(keys[i]);
    if (!driving.empty()) acc.dispatch(driving.data(), static_cast<int>(driving.size()), *this, options.inputMode);
  } else {
    if (options.keysEscape && racing() && effects.has(ItemEffectKind::Trap)) {
      for (int i = 0; i < count; i++)
        if (keys[i].down && (keys[i].action == DrivingAction::SteerLeft || keys[i].action == DrivingAction::SteerRight)) effects.escapePress();
    }
    if (count > 0) acc.dispatch(keys, count, *this, options.inputMode);
  }
  applied = acc.snapshot();
  if (options.items) {
    // license-item-race.ts update(): what has the keys swapped now counts from the next frame's snapshot on.
    acc.invertSteering = effects.steeringInverted();
    acc.swapForwardReverse = effects.forwardBackSwapped();
  }
  if (!restsNow() && consumeVehicleRailResetRequest(v)) requestReset(false);
}

void SoloRace::run() { runCoordinator(); }

void SoloRace::end() {
  if (!restsNow()) {
    if (track.requireRouteState().lap != lapBefore) tickLifecycle();
    const bool resetRequested = consumeVehicleRailResetRequest(v);
    if (!(offCourse(resetRequested) && forceFinish(true)) && resetRequested) requestReset(false);
    if (v.runtime.speedSlotReorderedEdge) { v.runtime.speedSlotReorderedEdge = false; events |= RaceEvent::SlotsSwapped; }
    if (updateVehicleModeInventory(v)) events |= RaceEvent::GaugeFull;
    if (finishAtMs == 0) carryOut(warp.tick(warpClock));
  }
  renderScene();
  if (resetSoundPending) { resetSoundPending = false; events |= RaceEvent::Reset; }
  sequences.capture(v.runtime);
  feedAnimation(js::toUint32(js::trunc(warpClock)));
  // The kart's sounds take both in every frame.
  v.runtime.collisionAudioStrength = v.runtime.steeringCollisionAudioGain = 0;
}

bool SoloRace::offCourse(bool resetRequested) const {
  return options.failsOffCourse && racing() && (resetRequested || surfaceIs(v.wheels.roadDescriptor, u"retire") || surfaceIs(v.wheels.roadDescriptor, u"리셋"));
}

bool SoloRace::forceFinish(bool asFailed) {
  if (!racing() || finishAtMs != 0) return false;
  finishAtMs = frameClock;
  finishElapsedMs = js::toUint32(frameClock - startAtMs);
  (asFailed ? failed : cleared) = true;
  events |= RaceEvent::Finish;
  v.runtime.raceMotionLocked = true;
  phase = SoloPhase::FinishAccepted;
  return true;
}

void SoloRace::restoreCheckpoint() {
  if (!hasCheckpoint) return;
  track.requireRouteState() = checkpoint;
}

void SoloRace::enterSurface() {
  const RouteState& route = track.requireRouteState();
  if (!scene->sections[static_cast<size_t>(route.section)].surface.empty()) entered.push_back({ route, reset.phase != 0 });
}

// ---------------------------------------------------------------- timeattack/driving-input-bridge.ts

void SoloRace::pressForwardBeforeGo() {
  if (acc.forwardSource != 0) return;
  const InputEvent press = { DrivingAction::Forward, true };
  commandClock = js::max(0, startAtMs - 1000);
  acc.dispatch(&press, 1, *this);
  applied = acc.snapshot();
}

void SoloRace::routeEffect(Command command, double direction) {
  if (command == Command::Reset) {
    if (racing()) requestReset(true);
    return;
  }
  if (!racing() && (command == Command::InstantAcceleration || command == Command::ReorderItems)) return;
  if (options.items) {
    // input/item-input.ts itemReverseDrivingEffect
    if (effects.forwardBackSwapped() && command == Command::ForwardDown) command = Command::ReverseDown;
    else if (effects.forwardBackSwapped() && command == Command::ForwardUp) command = Command::ReverseUp;
    else if (effects.forwardBackSwapped() && command == Command::ReverseDown) command = Command::ForwardDown;
    else if (effects.forwardBackSwapped() && command == Command::ReverseUp) command = Command::ForwardUp;
    else if (effects.steeringInverted() && command == Command::DriftStart) direction = -direction;
  }
  const DrivingInput snapshot = acc.snapshot();
  handleVehicleDrivingCommand(v, command, direction, snapshot);
  if (command != Command::ForwardDown && command != Command::ForwardUp) return;
  if (startAtMs != 0 && js::toUint32(startAtMs + 100) >= commandClock && js::toUint32(startAtMs - 100) <= commandClock)
    startVehicleRaceBooster(v);
  if (command == Command::ForwardDown) startVehiclePlayBooster(v, snapshot);
}

}  // namespace kart
