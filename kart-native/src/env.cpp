// Ports of bench/kartenv.ts, client/src/input/driving-input.ts, client/src/timeattack/start-grid.ts,
// client/src/vehicle/race-start-slots.ts and the solo path of client/src/vehicle/normal-race-coordinator.ts.
#include "env.h"

namespace kart {

// ---------------------------------------------------------------- input/driving-input.ts

static inline int setActionBits(int word, int onBit, int offBit, bool enabled) {
  return enabled ? (word & ~offBit) | onBit : (word & ~onBit) | offBit;
}

void DrivingInputAccumulator::dispatch(const InputEvent* events, int count, CommandSink& env, DrivingInputMode mode) {
  // Tyres only see the steering at the end of this batch. A whole chord pressed
  // and released between samples must not start decay with zero steering force.
  // Still dispatch every key, including stops, pedal taps and item commands.
  if (mode != DrivingInputMode::Player) clearPull();
  bool canSteer = true;
  if (mode == DrivingInputMode::Player && count > 1) {
    bool left = leftHeld, right = rightHeld;
    for (int i = 0; i < count; ++i) {
      const InputEvent& event = events[i];
      if (event.action == DrivingAction::SteerLeft) left = event.down;
      if (event.action == DrivingAction::SteerRight) right = event.down;
      if (event.action == DrivingAction::Forward && forwardBatchGate) break;
    }
    canSteer = left || right;
  }
  for (int i = 0; i < count; i++) {
    const InputEvent& event = events[i];
    if (event.action == DrivingAction::Forward) {
      forwardBatchDown = event.down;
      if (forwardBatchGate) {
        if (event.down) forwardBatchGate = false;
        else forwardBatchDown = true;
        break;
      }
    }
    dispatchOne(event, env, mode, canSteer);
  }
}

void DrivingInputAccumulator::cancel() {
  leftHeld = rightHeld = rawDriftHeld = derivedDriftHeld = aiDriftRequested = false;
  forwardSource = reverseSource = 0;
  clearPull();
  actionMarkerWord = setActionBits(actionMarkerWord, 1, 2, false);
  actionMarkerWord = setActionBits(actionMarkerWord, 4, 8, false);
  setRawSteer(0);
}

DrivingInput DrivingInputAccumulator::snapshot() const {
  DrivingInput view;
  view.forward = swapForwardReverse ? reverseSource : forwardSource;
  view.reverse = swapForwardReverse ? forwardSource : reverseSource;
  view.steer = rawSteer * (invertSteering ? -1 : 1);
  view.rawSteer = rawSteer;
  view.repeatedCountersteer = repeatedCountersteer;
  view.steeringInverted = invertSteering;
  view.rawDriftHeld = rawDriftHeld;
  view.derivedDriftHeld = derivedDriftHeld;
  view.actionMarkerWord = actionMarkerWord;
  return view;
}

void DrivingInputAccumulator::dispatchOne(const InputEvent& event, CommandSink& env, DrivingInputMode mode, bool canSteer) {
  switch (event.action) {
    case DrivingAction::SteerLeft:
      if (event.down) {
        if (leftHeld && mode == DrivingInputMode::Player) return;
        setRawSteer(1);
        leftHeld = true;
      } else {
        leftHeld = false;
        setRawSteer(rightHeld ? -1 : 0);
      }
      updateDriftChord(event.down, env, mode, canSteer);
      return;
    case DrivingAction::SteerRight:
      if (event.down) {
        if (rightHeld && mode == DrivingInputMode::Player) return;
        setRawSteer(-1);
        rightHeld = true;
      } else {
        rightHeld = false;
        setRawSteer(leftHeld ? 1 : 0);
      }
      updateDriftChord(event.down, env, mode, canSteer);
      return;
    case DrivingAction::Forward:
      forwardSource = event.down ? 1 : 0;
      if (!event.down) clearPull();
      actionMarkerWord = setActionBits(actionMarkerWord, 1, 2, event.down);
      env.routeEffect(event.down ? Command::ForwardDown : Command::ForwardUp, 0);
      return;
    case DrivingAction::Reverse:
      reverseSource = event.down ? 1 : 0;
      if (event.down) clearPull();
      actionMarkerWord = setActionBits(actionMarkerWord, 4, 8, event.down);
      env.routeEffect(event.down ? Command::ReverseDown : Command::ReverseUp, 0);
      return;
    case DrivingAction::Drift:
      if (event.down && rawDriftHeld && mode == DrivingInputMode::Player) return;
      rawDriftHeld = event.down;
      if (event.down) {
        driftPressCount = (driftPressCount + 1) & 0xffff;
        driftReleaseMarker = false;
      } else {
        driftReleaseMarker = true;
        aiDriftRequested = false;
      }
      updateDriftChord(event.down, env, mode, canSteer);
      return;
    case DrivingAction::UseItemOrBooster:
      if (event.down) env.routeEffect(Command::UseItemOrBooster, 0);
      return;
    case DrivingAction::ReorderItems:
      if (event.down) env.routeEffect(Command::ReorderItems, 0);
      return;
    case DrivingAction::Reset:
      if (event.down) {
        clearPull();
        env.routeEffect(Command::Reset, 0);
      }
      return;
    case DrivingAction::GaugeState:
      if (event.down) env.routeEffect(Command::InstantAcceleration, 0);
      return;
    default:
      env.routeEffect(Command::UnsupportedAction, 0);
  }
}

void DrivingInputAccumulator::updateDriftChord(bool pressed, CommandSink& env, DrivingInputMode mode, bool canSteer) {
  // Only a repeated same-side counter under uninterrupted throttle + Shift.
  repeatedCountersteer = false;
  if (mode != DrivingInputMode::Player || !rawDriftHeld || !forwardSource || reverseSource) {
    clearPull();
  } else if (pressed && leftHeld && rightHeld) {
    repeatedCountersteer = lastCounter == rawSteer;
    lastCounter = static_cast<int>(rawSteer);
  } else if (pressed && rawSteer == lastCounter) {
    lastCounter = 0;
  }
  if (pressed) {
    // A new direction while Shift stays down also requests a drift. The vehicle checks driftDecay.
    if (!rawDriftHeld || rawSteer == 0) return;
    if (mode == DrivingInputMode::AiV1) {
      // AI v1 recordings and training use one request per Shift hold, even if the vehicle rejected it.
      if (aiDriftRequested) return;
      aiDriftRequested = true;
    }
    derivedDriftHeld = true;
    if (canSteer) env.routeEffect(Command::DriftStart, rawSteer > 0 ? 1 : -1);
    return;
  }
  derivedDriftHeld = rawDriftHeld;
  env.routeEffect(Command::DriftStop, 0);
}

void DrivingInputAccumulator::setRawSteer(double direction) {
  rawSteer = direction;
  if (direction > 0) {
    actionMarkerWord = setActionBits(actionMarkerWord, 16, 32, true);
    actionMarkerWord = setActionBits(actionMarkerWord, 64, 128, false);
  } else if (direction < 0) {
    actionMarkerWord = setActionBits(actionMarkerWord, 64, 128, true);
    actionMarkerWord = setActionBits(actionMarkerWord, 16, 32, false);
  } else {
    actionMarkerWord = setActionBits(actionMarkerWord, 16, 32, false);
    actionMarkerWord = setActionBits(actionMarkerWord, 64, 128, false);
  }
}

// ---------------------------------------------------------------- bench/kartenv.ts KartAnimation

bool KartAnimation::has(double clip) const {
  return clip >= 0 && clip < 8 && clip == js::trunc(clip) && !js::isNaN(clips[static_cast<int>(clip)]);
}

void KartAnimation::enter(double clip, double time, double duration) {
  if (!has(clip)) return;
  state = clip;
  enteredAt = time;
  overrideMs = duration > 0 ? duration : 0;
}

double KartAnimation::update(double time, bool charging, double transformTime, double dualMode, double physicsState) {
  if (dualMode == 1 || dualMode == 2) {
    if (charging && state == 2) enter(4, time, transformTime);
  } else if (physicsState != 10 && (state == 4 || state == 5)) enter(6, time, 0);
  if (charging && (state == 0 || state == 3)) enter(1, time, transformTime);
  else if (!charging && (state == 1 || state == 2)) enter(3, time, 0);
  return updateCurrent(time);
}

double KartAnimation::updateCurrent(double time) {
  if (enteredAt == 0) enteredAt = time;
  // NEXT_STATE = { 1: 2, 6: 2, 3: 0, 4: 5 }
  const double next = state == 1 ? 2 : state == 6 ? 2 : state == 3 ? 0 : state == 4 ? 5 : -1;
  if (has(state) && next >= 0 && time - enteredAt >= (overrideMs > 0 ? overrideMs : clips[static_cast<int>(state)]))
    enter(next, time, 0);
  return state;
}

double KartAnimation::enterDualUse() {
  if (state < 4) enter(4, 0, 1);
  return state;
}

// ---------------------------------------------------------------- bench/kartenv.ts KartEnv

// One physics tick at this game's top speed cannot lose this much route distance. A bigger one-tick drop is the
// route graph reading a gate it was already past (overlapping sections), not reversing.
static const double ROUTE_REWIND_M = 20;

static bool isGlitchedRouteRewind(double beforeDistance, double afterDistance, double moved, double along) {
  const double lost = beforeDistance - afterDistance;
  return lost > ROUTE_REWIND_M && lost > moved + 5 && along > 0;
}

void KartEnv::attach(const Scene& s, DualBoost mode, PhysicsVersion physicsVersion) {
  scene = &s;
  track = Track();
  track.scene = &s;
  track.physicsVersion = physicsVersion;
  laps = s.laps;
  tickMs = s.tickMs;
  dualBoost = mode;
  animation.clips = s.clipMs;
  obstacles.attach(s);
}

void KartEnv::newVehicle() {
  const Scene& s = *scene;
  initializeVehicle(v, s.tuning, s.rawHalfWidth, s.rawHalfLength, s.scaleX, s.scaleY, s.rawHeight, s.teamBooster, s.teamBoosterDirect);
  // The game's own switch, with the kart exceptions it makes. "auto" leaves the vehicle as it is built.
  if (dualBoost != DualBoost::Auto) setVehicleDualBoostAuto(v, false, s.kartItemId);
  lastTapCount = 0;
  // A new vehicle has no route state until the caller makes one.
  track.hasRouteState = false;
}

/** What reset() and resetAt() share after the kart is placed and its route state exists. */
void KartEnv::beginRace() {
  v.runtime.raceMotionLocked = true;
  previousPosition = v.body.position;  // new NormalRaceCoordinator
  acc = DrivingInputAccumulator();
  held = Keys();
  done = Done::Running;
  raceMs = 0;
  lapTimes.clear();
  taps = 0;
  lowSpeedResetStartedAt = 0;
  animation.state = 0; animation.enteredAt = 0; animation.overrideMs = 0;
  lastPhysicsState = 0;
  now = 10000;
}

void KartEnv::reset(int startSlot) {
  const Scene& s = *scene;
  newVehicle();
  resetVehicleFromRoute(v, s.start.position, s.start.forward);
  auto traceGround = [this](const Vec3& origin, Vec3* point) {
    const RayHit* hit = track.rayQuery(origin, vec(0, -100, 0), false);
    if (hit) *point = hit->point;
    return hit != nullptr;
  };
  Body& body = v.body;
  if (startSlot < 0) {
    // timeattack/start-grid.ts placeAtStart with a slot offset of 0.
    const double offset = 0;
    body.position = vec(
      f32(f32(body.right.x * offset) + body.position.x),
      f32(f32(body.right.y * offset) + body.position.y),
      f32(f32(body.right.z * offset) + body.position.z));
    Vec3 ground;
    if (traceGround(vec(body.position.x, f32(body.position.y + 10), body.position.z), &ground)) body.position = ground;
  } else {
    // vehicle/race-start-slots.ts raceStartPosition without a start heading: the release's single row.
    if (startSlot > 7) fail("a start slot must be 0..7");
    const int column = startSlot % 8;
    const double side = f32(f32(column & 1 ? -((column >> 1) + 1) : column >> 1) * f32(2));
    const double back = f32(js::floor(startSlot / 8.0) * 5);
    const Vec3 origin = body.position, right = body.right;
    const Vec3 position = vec(
      f32(f32(origin.x + f32(right.x * side)) - f32(0 * back)),
      f32(f32(origin.y + f32(right.y * side)) - f32(0 * back)),
      f32(f32(origin.z + f32(right.z * side)) - f32(0 * back)));
    Vec3 ground;
    body.position = traceGround(vec(position.x, f32(position.y + 10), position.z), &ground) ? ground : position;
  }
  track.resetRouteState(body.position);
  v.state.trackProgress = track.requireRouteState().distance;

  beginRace();
  // The page re-anchors its track scene at START - START_OBSTACLE_PHASE_MS; the kart is locked either way.
  preStartTicks = js::round(s.startObstaclePhaseMs / tickMs) + 1;
  startAt = now + preStartTicks * tickMs;
  obstacles.reset(startAt + tickMs - s.startObstaclePhaseMs);
  // Countdown locks driving controls, while the page still runs wheel/suspension physics.
  for (int i = 0; i < preStartTicks; i++) {
    now += tickMs;
    runCoordinator();
  }
  v.runtime.raceMotionLocked = false;
  synchronizeVehicleClock(v, now);
  lastLap = track.requireRouteState().lap;
  lastLapAt = startAt;
}

void KartEnv::resetAt(int section, const Vec3& position, const Vec3& forward) {
  newVehicle();
  resetVehicleFromRoute(v, position, forward);
  track.resetRouteState(v.body.position);
  track.warpRouteToSection(section);
  track.requireRouteState().lap = 1;
  v.state.trackProgress = track.requireRouteState().distance;

  beginRace();
  obstacles.reset(now + tickMs);
  for (int i = 0; i < 5; i++) {
    now += tickMs;
    updateVehicleLockedClock(v, now);
  }
  startAt = now - 60000;
  v.runtime.raceMotionLocked = false;
  synchronizeVehicleClock(v, now);
  lastLap = 1;
  lastLapAt = now;
}

/** The time-attack low-height reset: re-enter at the current section's first clear frame. */
void KartEnv::resetFromCurrentSection() {
  const RouteState previous = track.requireRouteState();
  const double savedNow = now, savedStartAt = startAt, savedLastLap = lastLap, savedLastLapAt = lastLapAt;
  const std::vector<double> savedLapTimes = lapTimes;
  const int section = previous.section;
  const double savedTaps = taps;
  const RouteSection& routeSection = scene->sections[section];
  if (routeSection.frames.empty()) { done = Done::Fell; return; }
  const RouteFrame frame = routeSection.frames[0];
  resetAt(section, frame.position, frame.forward);
  RouteState& restored = track.requireRouteState();
  restored.lap = previous.lap;
  restored.completedDistance = previous.completedDistance;
  restored.distance = previous.distance;
  v.state.trackProgress = restored.distance;
  now = savedNow; startAt = savedStartAt; lastLap = savedLastLap; lastLapAt = savedLastLapAt;
  lapTimes = savedLapTimes; done = Done::Running; taps = savedTaps;
  synchronizeVehicleClock(v, now);
  rescues++;
}

/**
 * The time the game gives a key event of this tick, which decides whether a press or release of the forward key
 * is still inside the start-boost window (START ± 100 ms). A player's key, and a key of the kart that arms its
 * dual booster by itself, is stamped with this tick's time. The AI 榜 replays a 指法 one tick behind that, so
 * in the other two modes the window reaches one tick further.
 */
double KartEnv::commandTime() const {
  return dualBoost == DualBoost::Auto || now <= startAt ? now : now - tickMs;
}

void KartEnv::routeEffect(Command command, double direction) {
  const DrivingInput snapshot = acc.snapshot();
  switch (command) {
    case Command::DriftStart: case Command::DriftStop: case Command::ReverseDown: case Command::ReverseUp:
      handleVehicleDrivingCommand(v, command, direction, snapshot);
      return;
    case Command::ForwardDown: case Command::ForwardUp:
      handleVehicleDrivingCommand(v, command, direction, snapshot);
      if (js::abs(commandTime() - startAt) <= 100) startVehicleRaceBooster(v);
      return;
    case Command::UseItemOrBooster:
      handleVehicleDrivingCommand(v, command, direction, snapshot);
      return;
    case Command::InstantAcceleration:
      if (!v.runtime.raceMotionLocked) handleVehicleDrivingCommand(v, command, direction, snapshot);
      return;
    default:
      return;
  }
}

StepResult KartEnv::step(const Keys& keys) {
  lastTapCount = 0;
  if (done != Done::Running) {
    StepResult result;
    result.done = done;
    result.raceMs = raceMs;
    if (traceFile) traceRaceTick(traceFile, traceIndex, traceOwner);
    return result;
  }
  now += tickMs;
  if (dualBoost == DualBoost::Assist) tapDualBooster(keys);
  applyKeys(keys);
  const StepResult result = advance();
  if (traceFile) traceRaceTick(traceFile, traceIndex, traceOwner);
  return result;
}

StepResult KartEnv::stepEdges(const InputEvent* edges, int count, Keys& fileHeld, double& seenRescues) {
  lastTapCount = 0;
  if (done != Done::Running) {
    StepResult result;
    result.done = done;
    result.raceMs = raceMs;
    return result;
  }
  now += tickMs;
  // The JavaScript hands step() the held keys as the previous tick left them.
  if (dualBoost == DualBoost::Assist) tapDualBooster(fileHeld);
  for (int i = 0; i < count; i++) {
    const InputEvent& edge = edges[i];
    if (edge.action == DrivingAction::Reset && edge.down) fail("this fingering presses the reset key; the headless race has no manual reset");
    switch (edge.action) {
      case DrivingAction::SteerLeft: fileHeld.left = edge.down; break;
      case DrivingAction::SteerRight: fileHeld.right = edge.down; break;
      case DrivingAction::Forward: fileHeld.up = edge.down; break;
      case DrivingAction::Reverse: fileHeld.down = edge.down; break;
      case DrivingAction::Drift: fileHeld.drift = edge.down; break;
      case DrivingAction::UseItemOrBooster: fileHeld.boost = edge.down; break;
      case DrivingAction::GaugeState: fileHeld.exceed = edge.down; break;
      default: break;
    }
  }
  // After a rescue the race has forgotten the keyboard: the held keys are pressed again the way applyKeys does.
  if (rescues != seenRescues) { seenRescues = rescues; applyKeys(fileHeld); }
  else { acc.dispatch(edges, count, *this, DrivingInputMode::AiV1); held = fileHeld; }
  const StepResult result = advance();
  if (traceFile) traceRaceTick(traceFile, traceIndex, traceOwner);
  return result;
}

/**
 * "assist": tap the booster key when the tap arms the dual booster. Dual-booster state 8 says the booster has
 * burnt long enough, the kart is fast enough and nothing has armed it yet. A press of the booster key then arms
 * it and does nothing else: a burning booster cannot be started a second time.
 */
bool KartEnv::tapDualBooster(const Keys& keys) {
  const Runtime& runtime = v.runtime;
  if ((runtime.physicsState != 3 && runtime.physicsState != 4) || runtime.dualBoosterState != 8) return false;
  if (keys.boost && !held.boost) return false;  // the driver presses the key on this very tick
  // While the driver holds the key: let go and press again, so the key ends up held as the driver has it.
  lastTap[0].action = DrivingAction::UseItemOrBooster; lastTap[0].down = !held.boost;
  lastTap[1].action = DrivingAction::UseItemOrBooster; lastTap[1].down = held.boost;
  lastTapCount = 2;
  acc.dispatch(lastTap, 2, *this, DrivingInputMode::AiV1);
  taps++;
  return true;
}

void KartEnv::applyKeys(const Keys& keys) {
  InputEvent events[7];
  int count = 0;
  auto key = [&](bool want, bool& heldKey, int action) {
    if (want != heldKey) { events[count].action = action; events[count].down = want; count++; heldKey = want; }
  };
  key(keys.up, held.up, DrivingAction::Forward);
  key(keys.down, held.down, DrivingAction::Reverse);
  key(keys.left, held.left, DrivingAction::SteerLeft);
  key(keys.right, held.right, DrivingAction::SteerRight);
  key(keys.drift, held.drift, DrivingAction::Drift);
  key(keys.boost, held.boost, DrivingAction::UseItemOrBooster);
  key(keys.exceed, held.exceed, DrivingAction::GaugeState);
  if (count) acc.dispatch(events, count, *this, DrivingInputMode::AiV1);
}

StepResult KartEnv::advance() {
  const RouteState routeBefore = track.requireRouteState();
  const Vec3 positionBefore = v.body.position;
  const double rescuesBefore = rescues;
  runCoordinator();
  updateVehicleModeInventory(v);
  AnimationInput input;
  if (consumeVehicleKartAnimationInput(v, &input)) {
    // world/kart-presentation-view.ts updateAnimation
    const bool charging = (scene->isTransformAutoCharge && input.displaySpeedKmh > scene->autoChargeLowSpeed) ||
      (input.physicsState > 2 && input.physicsState < 12);
    setVehicleAnimationSlot(v, animation.update(now, charging, scene->transformTime, input.dualMode, input.physicsState));
  }
  // vehicle/kart-booster-effects.ts setState: changing into dual-booster use plays the dual transform.
  const double physicsState = v.runtime.physicsState;
  if (physicsState != lastPhysicsState) {
    lastPhysicsState = physicsState;
    if (physicsState == 10 && v.runtime.dualBoosterMode == 3) setVehicleAnimationSlot(v, animation.enterDualUse());
  }
  const bool wall = v.runtime.collisionMotionHit;
  const RouteState route = track.requireRouteState();
  if (route.lap != lastLap) {
    if (route.lap > lastLap && lastLap >= 1) {
      lapTimes.push_back(now - lastLapAt);
      lastLapAt = now;
    }
    lastLap = route.lap;
    if (route.lap > laps) { done = Done::Finished; raceMs = now - startAt; }
  }

  // The JavaScript keeps testing the vehicle this tick began with, also after a rescue replaced it. `kart`
  // follows that: it points at a copy of the old vehicle once the first rescue has built a new one.
  Vehicle* kart = &v;
  Vehicle replaced;
  bool wasReplaced = false;
  auto rescue = [&]() {
    if (!wasReplaced) { replaced = v; kart = &replaced; wasReplaced = true; }
    resetFromCurrentSection();
  };
  if (done == Done::Running && kart->body.position.y < -5) rescue();
  // The game consumes reset-surface requests after each physics step. The request is also used by off-course
  // reset planes, not only rail tracks.
  if (done == Done::Running && consumeVehicleRailResetRequest(*kart)) rescue();
  if (done == Done::Running && !js::isFinite(kart->body.position.x)) done = Done::Fell;
  if (done == Done::Running && consumeVehicleAutomaticResetRequest(*kart)) done = Done::Stuck;
  if (done == Done::Running) {
    const Vec3& velocity = kart->body.linearVelocity;
    const bool lowSpeedWithThrottle = (held.up || held.down) &&
      velocity.x * velocity.x + velocity.y * velocity.y + velocity.z * velocity.z <= 1;
    if (!lowSpeedWithThrottle) lowSpeedResetStartedAt = 0;
    else if (lowSpeedResetStartedAt == 0) lowSpeedResetStartedAt = now;
    else if (now - lowSpeedResetStartedAt > 2000) {
      lowSpeedResetStartedAt = 0;
      rescue();
    }
  }
  repairBackwardRouteJump(routeBefore, positionBefore, rescuesBefore);
  StepResult result;
  result.wall = wall;
  result.done = done;
  result.raceMs = raceMs;
  return result;
}

/** Undo a backwards section transition that contradicts the kart's own movement along the road. */
void KartEnv::repairBackwardRouteJump(const RouteState& before, const Vec3& positionBefore, double rescuesBefore) {
  if (done != Done::Running || rescues != rescuesBefore) return;
  const RouteState after = track.requireRouteState();
  if (after.lap != before.lap || before.distance - after.distance <= ROUTE_REWIND_M) return;
  const RouteSection& section = scene->sections[before.section];
  const RouteSample sample = sampleRouteOf(scene->sections, before.section, before.localDistance, 0, 0);
  if (!sample.sampled) return;
  const double dx = v.body.position.x - positionBefore.x;
  const double dy = v.body.position.y - positionBefore.y;
  const double dz = v.body.position.z - positionBefore.z;
  const double moved = js::hypot(dx, dy, dz);
  const double along = dx * sample.direction.x + dy * sample.direction.y + dz * sample.direction.z;
  // A section-length backward jump while the kart moved forwards along the route is the overlapping-gate false
  // positive; real reversing moves the kart backwards along that same direction.
  if (!isGlitchedRouteRewind(before.distance, after.distance, moved, along)) return;
  const double localDistance = js::min(section.length, before.localDistance + along);
  RouteState restored = before;
  restored.localDistance = localDistance;
  restored.distance = f32(before.completedDistance + localDistance);
  track.route = restored;
  v.state.trackProgress = restored.distance;
}

/**
 * NormalRaceCoordinator.run for a solo race, inside ObstacleManager.run when the track has moving obstacles.
 * Slot 12: the kart's frame, then the obstacles' update. Slot 13: the course's route pass over the kart, then
 * the obstacles' pairing with the kart. Commit: the position anchor, then the obstacle snapshot. The headless
 * world has no track events.
 */
void KartEnv::runCoordinator() {
  const bool moving = !obstacles.empty();
  if (moving) obstacles.beforeStep();
  const DrivingInput input = acc.snapshot();
  advanceVehicleFrame(v, now, input, track);
  if (moving) obstacles.updateWorldObstacles(now, v.body.position);
  const Vec3 current = v.body.position;
  track.updateRoute(v, previousPosition, current);
  if (v.wheels.railContactDescriptor) track.completeRailContactLanding(v, v.body.position);
  v.state.trackProgress = track.requireRouteState().distance;
  if (moving) obstacles.registerWorldObstaclePair(v.body.position);
  previousPosition = v.body.position;
  if (moving) {
    obstacles.commitWorldObstacleSnapshot();
    obstacles.afterStep(now);
  }
}

}  // namespace kart
