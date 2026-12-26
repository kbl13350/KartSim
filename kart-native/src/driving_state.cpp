// Ports of client/src/driving/{collision-gauges,booster-state,team-gauge,visual-scale,vehicle-commands,tachometer,
// reset-runtime,rail-transitions,rail-capture,rail-frame,rail-dynamics}.ts
#include "vehicle.h"
#include "giant.h"
#include "item_effects.h"
#include "track.h"

namespace kart {

static inline double u32(double value) { return static_cast<double>(js::toUint32(value)); }

// ---------------------------------------------------------------- collision-gauges.ts

void publishVehicleGauge(Vehicle& vehicle) {
  vehicle.state.boostGauge = mainVehicleGaugeRatio(vehicle);
  vehicle.state.driftEnergy = vehicle.runtime.pendingGauge;
}

double mainVehicleGaugeRatio(const Vehicle& vehicle) {
  const double capacity = f32(js::max(vehicle.tuning.driftMaxGauge, 1));
  return f32(js::min(capacity, f32(vehicle.runtime.committedGauge + vehicle.runtime.pendingGauge)) / capacity);
}

void updateInstantAccelerationCharge(Vehicle& vehicle, double seconds) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  const double capacity = f32(tuning.instAccelGaugeLength);
  if (!(capacity > 0)) return;
  if (runtime.instantAccelerationActive) {
    runtime.instantGauge = f32(js::max(0, f32(runtime.instantGauge - f32(f32(1000) * seconds))));
    if (!(runtime.instantGauge > 0)) runtime.instantAccelerationActive = false;
    return;
  }
  if (!(f32(runtime.cachedDisplaySpeedKmh) >= f32(tuning.autoChargeLowSpeed))) return;
  double rate = runtime.physicsState == 0 ? tuning.chargeInstAccelGaugeByGrip : tuning.chargeInstAccelGaugeByBoost;
  if (runtime.physicsState != 0 && runtime.chargerEnabled && runtime.chargerActive)
    rate = f32(rate + tuning.chargeInstAccelGaugeByBoostAdded);
  const double charge = f32(f32(f32(rate) * seconds) * capacity);
  runtime.instantGauge = f32(js::min(capacity, f32(runtime.instantGauge + charge)));
}

void settleInstantWallCharge(Vehicle& vehicle, double nowMs) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  const double cooldown = u32(tuning.instAccelGaugeCooldownTime);
  const double capacity = f32(tuning.instAccelGaugeLength);
  if (cooldown == 0 || !(capacity > 0)) return;
  const double now = u32(nowMs);
  const double anchor = u32(runtime.instantWallCollisionAnchorMs);
  if (anchor == 0) {
    runtime.instantWallPreSpeedKmh = runtime.cachedDisplaySpeedKmh;
    return;
  }
  if (runtime.instantWallCooldownAnchorMs != 0 || now < u32(anchor + 500)) return;
  runtime.instantWallCollisionAnchorMs = 0;
  runtime.instantWallCooldownAnchorMs = now;
  if (f32(runtime.instantWallPreSpeedKmh - runtime.cachedDisplaySpeedKmh) < tuning.instAccelGaugeMinVelLoss) {
    runtime.instantWallCooldownAnchorMs = 0;
    return;
  }
  const double rate = runtime.chargerEnabled && runtime.chargerActive
    ? f32(tuning.chargeInstAccelGaugeByWall + tuning.chargeInstAccelGaugeByWallAdded)
    : tuning.chargeInstAccelGaugeByWall;
  const double charge = f32(f32(rate) * capacity);
  runtime.instantGauge = f32(js::min(capacity, f32(runtime.instantGauge + charge)));
}

void beginInstantWallChargeWindow(Vehicle& vehicle, double nowMs) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  const double cooldown = u32(tuning.instAccelGaugeCooldownTime);
  if (cooldown == 0 || !(tuning.instAccelGaugeLength > 0)
    || !(f32(runtime.cachedDisplaySpeedKmh) >= f32(tuning.instAccelGaugeMinVelBound))
    || runtime.instantWallCollisionAnchorMs != 0) return;
  const double now = u32(nowMs);
  if (now <= u32(runtime.instantWallCooldownAnchorMs + cooldown)) return;
  runtime.instantWallCooldownAnchorMs = 0;
  runtime.instantWallCollisionAnchorMs = now;
}

void advanceResetGaugeRefill(Vehicle& vehicle, double seconds, double nowMs) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  const double cooldown = u32(tuning.wallCollGaugeCooldownTime);
  if (cooldown == 0 || !(runtime.resetRefillRemaining > 0)) return;
  const double now = u32(nowMs);
  const double anchor = u32(runtime.resetRefillAnchorMs);
  if (!(now < u32(anchor + cooldown))) {
    clearWallGaugeRefund(vehicle);
    return;
  }
  const double capacity = f32(js::max(tuning.driftMaxGauge, 1));
  double amount;
  if (!(now < u32(anchor + 500))) {
    amount = f32(runtime.resetRefillRemaining * capacity);
    clearWallGaugeRefund(vehicle);
  } else {
    const double fraction = f32(f32(runtime.resetRefillInitial * seconds) * f32(2));
    const double remaining = runtime.resetRefillRemaining;
    if (fraction < remaining) {
      amount = f32(fraction * capacity);
      runtime.resetRefillRemaining = f32(remaining - fraction);
    } else {
      amount = f32(remaining * capacity);
      clearWallGaugeRefund(vehicle);
    }
  }
  runtime.committedGauge = f32(js::min(capacity, f32(runtime.committedGauge + amount)));
}

bool vehicleTachometerCollisionCrash(const Vehicle& vehicle) {
  const double speed = f32(vehicle.runtime.cachedDisplaySpeedKmh);
  const double minimumSpeed = f32(vehicle.tuning.wallCollGaugeMinVelBound);
  return !js::isNaN(speed) && !js::isNaN(minimumSpeed) && speed >= minimumSpeed;
}

void beginWallGaugeWindow(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  const double cooldown = u32(tuning.wallCollGaugeCooldownTime);
  const double capacity = f32(js::max(f32(tuning.driftMaxGauge), f32(1)));
  if (cooldown == 0 || !vehicleTachometerCollisionCrash(vehicle)
    || capacity == f32(1) || runtime.wallCollisionAnchorMs != 0) return;
  const double now = u32(runtime.currentUpdateMs);
  if (now <= u32(runtime.resetRefillAnchorMs + cooldown)) return;
  runtime.resetRefillAnchorMs = 0;
  runtime.wallCollisionAnchorMs = now;
}

void settleWallGaugeWindow(Vehicle& vehicle, double nowMs) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  if (!(js::toUint32(tuning.wallCollGaugeCooldownTime))) return;
  const double anchor = u32(runtime.wallCollisionAnchorMs);
  if (anchor == 0) {
    runtime.wallCollisionPreSpeedKmh = runtime.cachedDisplaySpeedKmh;
    return;
  }
  if (runtime.resetRefillAnchorMs != 0 || u32(nowMs) < u32(anchor + 500)) return;
  runtime.wallCollisionAnchorMs = 0;
  runtime.resetRefillAnchorMs = u32(nowMs);
  const double loss = f32(runtime.wallCollisionPreSpeedKmh - runtime.cachedDisplaySpeedKmh);
  const double maxLoss = f32(tuning.wallCollGaugeMaxVelLoss);
  const double minLoss = f32(tuning.wallCollGaugeMinVelLoss);
  if (js::isNaN(loss) || js::isNaN(minLoss)) {
    runtime.resetRefillAnchorMs = 0;
    return;
  }
  if (loss >= maxLoss) setWallGaugeRefund(vehicle, f32(1.01));
  else if (loss < minLoss) runtime.resetRefillAnchorMs = 0;
  else setWallGaugeRefund(vehicle, f32(f32(loss - minLoss) / f32(maxLoss - minLoss)));
}

void setWallGaugeRefund(Vehicle& vehicle, double fraction) {
  vehicle.runtime.resetRefillInitial = f32(fraction);
  vehicle.runtime.resetRefillRemaining = f32(fraction);
}

void clearWallGaugeRefund(Vehicle& vehicle) {
  vehicle.runtime.resetRefillInitial = 0;
  vehicle.runtime.resetRefillRemaining = 0;
}

void cacheDisplaySpeed(Vehicle& vehicle) {
  const double squared = roadDot(vehicle.body.linearVelocity, vehicle.body.linearVelocity);
  const double speed = f32(js::sqrt(f32(squared)));
  vehicle.runtime.cachedDisplaySpeedKmh = f32(speed * f32(3.5999999046325684));
}

void syncVehiclePresentation(Vehicle& vehicle) {
  const Runtime& runtime = vehicle.runtime;
  const Body& body = vehicle.body;
  State& state = vehicle.state;
  const double forwardSpeed = runtime.localForwardSpeed;
  const double lateralSpeed = runtime.localRightSpeed;
  state.x = body.position.x;
  state.y = body.position.y;
  state.z = body.position.z;
  state.vx = body.linearVelocity.x;
  state.vy = body.linearVelocity.y;
  state.vz = body.linearVelocity.z;
  state.heading = js::atan2(body.forward.x, body.forward.z);
  state.yawRate = body.angularVelocity.y;
  state.right = body.right;
  state.forward = body.forward;
  state.up = body.up;
  state.visualScale = vec(
    f32(runtime.visualScaleA.x * vehicle.scaleX()),
    f32(runtime.visualScaleA.z * vehicle.rawHeight()),
    f32(runtime.visualScaleA.y * vehicle.scaleY()));
  state.forwardSpeed = forwardSpeed;
  state.lateralSpeed = lateralSpeed;
  state.slipAngle = js::atan2(lateralSpeed, js::abs(forwardSpeed) + 1e-4);
  state.steering = runtime.steeringAngle;
  for (int wheel = 0; wheel < 4; wheel++) state.wheelCompression[wheel] = vehicle.wheels.compression[wheel];
  publishVehicleGauge(vehicle);
}

// ---------------------------------------------------------------- booster-state.ts

static const double ordinaryBoosterSlot = 6;
static const double teamBoosterSlot = 14;

double countBoosterSlots(const Vehicle& vehicle) {
  double count = 0;
  for (int i = 0; i < vehicle.runtime.speedSlotCount; i++) {
    const double slot = vehicle.runtime.speedSlots[i];
    if (slot == ordinaryBoosterSlot || slot == teamBoosterSlot) count += 1;
  }
  return count;
}

bool startVehicleNormalBooster(Vehicle& vehicle, const DrivingInput& input) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  State& state = vehicle.state;
  if (vehicle.itemMode) return false;
  if ((runtime.physicsState != 0 && runtime.physicsState != 18) || input.forward <= 0) return false;
  // An empty slot store reads `undefined` in JavaScript: neither test below passes.
  if (runtime.speedSlotCount == 0) return false;
  const double firstSlot = runtime.speedSlots[0];
  if (runtime.speedSlotDisabled[0]) return false;
  const bool teamBoost = firstSlot == teamBoosterSlot && vehicle.teamBooster;
  if (firstSlot != ordinaryBoosterSlot && !teamBoost) return false;
  for (int i = 0; i + 1 < runtime.speedSlotCount; i++) {
    runtime.speedSlots[i] = runtime.speedSlots[i + 1];
    runtime.speedSlotDisabled[i] = runtime.speedSlotDisabled[i + 1];
  }
  runtime.speedSlots[runtime.speedSlotCount - 1] = -1;
  runtime.speedSlotDisabled[runtime.speedSlotCount - 1] = false;
  state.nitro = countBoosterSlots(vehicle);
  const double duration = js::max(0, js::trunc(teamBoost ? tuning.teamBoosterTime : tuning.normalBoosterTime));
  runtime.hasTachometerNormalBoosterDuration = true;
  runtime.tachometerNormalBoosterDuration = duration;
  runtime.normalBoosterSequence++;
  runtime.physicsState = teamBoost ? 4 : 3;
  runtime.dualActiveSpeedLocked = false;
  runtime.stateRemainingMs = duration;
  state.boostTime = duration * 0.001;
  if (!runtime.raceMotionLocked) {
    runtime.resultBoosterCount = u32(runtime.resultBoosterCount + 1);
    runtime.chargerBoosterUses += 1;
    if (runtime.chargerEnabled && !runtime.chargerActive) runtime.chargerPendingUses += 1;
    activateVehicleCharger(vehicle);
  }
  return true;
}

void activateVehicleCharger(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  const double usesPerCharge = u32(vehicle.tuning.chargerSystemBoosterUseCount);
  if (!runtime.chargerEnabled || usesPerCharge == 0 || runtime.chargerBoosterUses == 0
    || js::trunc(runtime.chargerBoosterUses / usesPerCharge) <= runtime.chargerActivations
    || runtime.chargerExpiryMs > runtime.currentUpdateMs || runtime.chargerActive
    || runtime.chargerPendingUses != usesPerCharge) return;
  runtime.chargerActive = true;
  runtime.chargerActivations += 1;
  runtime.chargerPendingUses = 0;
  const double duration = vehicleChargerDurationMs(vehicle);
  runtime.chargerExpiryMs = u32(runtime.currentUpdateMs + duration);
}

double vehicleChargerDurationMs(const Vehicle& vehicle) {
  return js::trunc(js::max(1, f32(f32(vehicle.tuning.chargerSystemUseTime) * vehicle.runtime.chargerDurationScale)));
}

void expireVehicleCharger(Vehicle& vehicle, double nowMs) {
  Runtime& runtime = vehicle.runtime;
  if (runtime.chargerExpiryMs == 0 || !runtime.chargerActive || !runtime.chargerEnabled
    || nowMs <= runtime.chargerExpiryMs) return;
  runtime.chargerActive = false;
  runtime.chargerExpiryMs = 0;
  runtime.chargerPendingUses = 0;
}

void updateVehicleDualBooster(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  runtime.hasAnimationInput = true;
  runtime.animationInput.physicsState = runtime.physicsState;
  runtime.animationInput.displaySpeedKmh = runtime.cachedDisplaySpeedKmh;
  runtime.animationInput.dualMode = runtime.dualBoosterMode;
  runtime.animationInput.dualBoosterState = runtime.dualBoosterState;
  runtime.animationInput.dualReadyRemainingMs = js::max(0, js::trunc(runtime.dualReadyRemainingMs));
  if (runtime.physicsState == 10) {
    if (f32(tuning.dualTransLowSpeed) > runtime.cachedDisplaySpeedKmh) {
      runtime.physicsState = runtime.dualBoosterTeam ? 4 : 3;
      runtime.dualBoosterState = 4;
      runtime.dualBoosterMode = 0;
      runtime.dualReadyRemainingMs = 0;
      runtime.dualActiveSpeedLocked = true;
      return;
    }
    runtime.dualBoosterMode = 3;
    runtime.dualReadyRemainingMs = 0;
    return;
  }
  double remaining = 0;
  if (refreshVehicleDualBoosterReady(vehicle, &remaining)) {
    if (vehicle.dualBoostAutoArm) runtime.dualBoosterState = 6;
    if (runtime.dualBoosterState == 6 && remaining <= 0) {
      runtime.dualBoosterTeam = runtime.physicsState == 4;
      runtime.physicsState = 10;
      runtime.dualBoosterState = 5;
      runtime.dualBoosterMode = 3;
      runtime.dualReadyRemainingMs = 0;
    }
  }
}

void armVehicleDualBooster(Vehicle& vehicle) {
  if (vehicle.runtime.physicsState != 3 && vehicle.runtime.physicsState != 4) return;
  double remaining = 0;
  if (refreshVehicleDualBoosterReady(vehicle, &remaining)) vehicle.runtime.dualBoosterState = 6;
}

bool refreshVehicleDualBoosterReady(Vehicle& vehicle, double* remainingOut) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  if (!truthy(tuning.dualBoosterEnabled) || vehicle.itemMode) {
    runtime.dualReadyRemainingMs = 0;
    return false;
  }
  if (runtime.dualActiveSpeedLocked && (runtime.physicsState == 3 || runtime.physicsState == 4)) {
    runtime.dualBoosterState = 4;
    runtime.dualBoosterMode = 0;
    runtime.dualReadyRemainingMs = 0;
    return false;
  }
  const bool teamBoost = runtime.physicsState == 4;
  if (runtime.physicsState != 3 && !teamBoost) {
    runtime.dualReadyRemainingMs = 0;
    clearVehicleDualBoosterReady(vehicle, runtime.physicsState == 0 ? 0 : 1);
    return false;
  }
  const double duration = js::max(0, js::trunc(teamBoost ? tuning.teamBoosterTime : tuning.normalBoosterTime));
  const double elapsed = duration - runtime.stateRemainingMs;
  const double tick = f32(f32(duration) / f32(100));
  const double minimum = js::trunc(f32(tick * f32(tuning.dualBoosterTickMin)));
  const double maximum = js::trunc(f32(tick * f32(tuning.dualBoosterTickMax)));
  runtime.dualBoosterState = classifyVehicleDualBoosterReady(vehicle, elapsed, minimum, maximum);
  if (runtime.dualBoosterState < 6) {
    runtime.dualReadyRemainingMs = 0;
    clearVehicleDualBoosterReady(vehicle, runtime.dualBoosterState);
    return false;
  }
  runtime.dualBoosterMode = 1;
  runtime.dualReadyRemainingMs = js::max(0, maximum - elapsed);
  *remainingOut = maximum - elapsed;
  return true;
}

double classifyVehicleDualBoosterReady(const Vehicle& vehicle, double elapsed, double minimum, double maximum) {
  if (elapsed > maximum + 50) return 3;
  if (elapsed < minimum) return 2;
  if (f32(vehicle.tuning.dualTransLowSpeed) > vehicle.runtime.cachedDisplaySpeedKmh) return 4;
  if (vehicle.runtime.dualBoosterState == 6) return 6;
  return vehicle.dualBoostAuto ? 7 : 8;
}

void clearVehicleDualBoosterReady(Vehicle& vehicle, double state) {
  vehicle.runtime.dualBoosterState = state;
  if (vehicle.runtime.dualBoosterMode == 1) vehicle.runtime.dualBoosterMode = 0;
}

// ---------------------------------------------------------------- team-gauge.ts

static const double gaugeChargeDivisor = f32(8000);
static const double gaugeTravelRate = f32(0.1);

void accumulateVehicleTeamGauge(Vehicle& vehicle, double amount) {
  if (vehicle.teamBooster && amount > 0) vehicle.runtime.teamGaugeCharge = amount;
}

static void pushTeamGaugeTarget(Runtime& runtime, double target) {
  if (runtime.teamGaugeQueueLength >= kMaxTeamGaugeQueue) fail("team gauge queue grew past what the native engine stores");
  runtime.teamGaugeQueue[runtime.teamGaugeQueueLength++] = target;
}

void updateVehicleTeamGauge(Vehicle& vehicle, double nowMs) {
  Runtime& runtime = vehicle.runtime;
  if (vehicle.itemMode || !vehicle.teamBooster) return;
  if (vehicle.teamBoosterDirect || vehicle.gripRace) {
    convertVehicleTeamBoosterSlots(vehicle, nowMs, false);
    if (!vehicle.gripRace) return;
  }
  const double charge = runtime.teamGaugeCharge;
  if (charge > 0 && !vehicle.externalTeamGauge && !vehicle.gripRace) {
    const double target = js::min(1, f32(f32(charge / gaugeChargeDivisor) + runtime.teamGaugeValue));
    pushTeamGaugeTarget(runtime, target);
    runtime.teamGaugeCharge = 0;
  }
  if (runtime.teamGaugeQueueLength == 0) return;
  if (runtime.teamGaugeTickMs < 0) {
    runtime.teamGaugeTickMs = nowMs;
    return;
  }
  const double increment = f32(f32(f32(nowMs - runtime.teamGaugeTickMs) / 1000) * gaugeTravelRate);
  const double target = runtime.teamGaugeQueue[0];
  const double next = f32(runtime.teamGaugeValue + increment);
  if (target >= next) {
    runtime.teamGaugeValue = next;
    return;
  }
  runtime.teamGaugeValue = target;
  runtime.teamGaugeTickMs = -1;
  for (int i = 0; i + 1 < runtime.teamGaugeQueueLength; i++) runtime.teamGaugeQueue[i] = runtime.teamGaugeQueue[i + 1];
  runtime.teamGaugeQueueLength -= 1;
  if (target >= 1) {
    runtime.teamGaugeFullPending = true;
    runtime.teamGaugeSettledAtMs = u32(nowMs);
    convertVehicleTeamBoosterSlots(vehicle, nowMs, true);
    runtime.teamGaugeValue = 0;
  }
}

double consumeVehicleTeamGaugeCharge(Vehicle& vehicle) {
  if (!vehicle.externalTeamGauge) return 0;
  const double amount = vehicle.runtime.teamGaugeCharge;
  vehicle.runtime.teamGaugeCharge = 0;
  return amount;
}

bool enqueueVehicleTeamGaugeTarget(Vehicle& vehicle, double fraction) {
  if (vehicle.itemMode || !vehicle.externalTeamGauge || !js::isFinite(fraction) || fraction < 0 || fraction > 1) return false;
  // The TypeScript queue has no end; a client must not be stopped by a flood of values.
  if (vehicle.runtime.teamGaugeQueueLength >= kMaxTeamGaugeQueue) return false;
  pushTeamGaugeTarget(vehicle.runtime, f32(fraction));
  return true;
}

bool consumeVehicleTeamGaugeFullAnimation(Vehicle& vehicle) {
  if (!vehicle.runtime.teamGaugeFullPending) return false;
  vehicle.runtime.teamGaugeFullPending = false;
  return true;
}

void convertVehicleTeamBoosterSlots(Vehicle& vehicle, double nowMs, bool temporary) {
  Runtime& runtime = vehicle.runtime;
  bool converted = false;
  for (int index = 0; index < runtime.speedSlotCount; index += 1) {
    if (runtime.speedSlots[index] == ordinaryBoosterSlot) {
      runtime.speedSlots[index] = teamBoosterSlot;
      if (temporary) runtime.speedSlotDisabled[index] = true;
      converted = true;
    }
  }
  if (converted) {
    vehicle.state.nitro = countBoosterSlots(vehicle);
    if (temporary) runtime.teamSlotWindowEndMs = nowMs + 1000;
  }
}

void expireVehicleTeamSlotWindow(Vehicle& vehicle, double nowMs) {
  Runtime& runtime = vehicle.runtime;
  const double end = runtime.teamSlotWindowEndMs;
  if (end == 0 || nowMs < end) return;
  runtime.teamSlotWindowEndMs = 0;
  for (int i = 0; i < runtime.speedSlotCount; i++) runtime.speedSlotDisabled[i] = false;
}

// ---------------------------------------------------------------- visual-scale.ts

static const double visualPulseKeyframes[7][4] = {
  { 0, 0.8999999761581421, 0.8999999761581421, 1.399999976158142 },
  { 100, 1.399999976158142, 1, 0.6000000238418579 },
  { 200, 0.699999988079071, 1, 1.2999999523162842 },
  { 300, 1.100000023841858, 1, 0.8999999761581421 },
  { 400, 0.800000011920929, 1, 1.2000000476837158 },
  { 500, 1.2000000476837158, 1, 0.800000011920929 },
  { 600, 1.2000000476837158, 1.2000000476837158, 1.2000000476837158 },
};
static const double eventScaleKeyframes[8][4] = {
  { 0, 1, 1, 1 }, { 400, 7, 7, 7 }, { 500, 9, 7, 5 },
  { 600, 5, 7, 9 }, { 700, 8, 7, 6 }, { 800, 6, 7, 8 },
  { 850, 7.5, 7, 6.5 }, { 900, 7, 7, 7 },
};

void advanceObstacleSuppression(Vehicle& vehicle, double elapsedMs) {
  Runtime& runtime = vehicle.runtime;
  if (runtime.obstacleSuppressionRemainingMs <= 0) return;
  runtime.obstacleSuppressionRemainingMs = js::max(0,
    runtime.obstacleSuppressionRemainingMs - js::max(0, js::trunc(elapsedMs)));
  if (runtime.obstacleSuppressionRemainingMs != 0) return;
  if (!runtime.raceMotionLocked) runtime.pressProtected1C0 = false;
  runtime.pressState = 0;
  runtime.obstacleSuppressionLatch = false;
  if (vehicleVisualScaleMode(vehicle) != 0) runtime.visualScaleRestorePending = true;
}

int vehicleVisualScaleMode(const Vehicle& vehicle) {
  const Vec3& scale = vehicle.runtime.visualScaleA;
  return scale.y == f32(0.2) ? 3 : scale.x == f32(0.2) ? 2 : scale.z == f32(0.2) ? 1 : 0;
}

void setVehicleVisualScaleMode(Vehicle& vehicle, double mode) {
  vehicle.runtime.visualScaleA = mode == 1
    ? vec(f32(1.2), f32(1.2), f32(0.2))
    : vec(f32(0.2), f32(1.2), f32(1.2));
  if (vehicle.giant) vehicle.giant->flatten = vehicle.runtime.visualScaleA;
}

void updateVehicleVisualScale(Vehicle& vehicle, double nowMs) {
  Runtime& runtime = vehicle.runtime;
  if (runtime.visualScaleRestorePending ||
      (runtime.hasVisualScaleTransitionAnchorMs && runtime.visualScaleTransitionAnchorMs == 0)) {
    runtime.visualScaleRestorePending = false;
    runtime.hasVisualScaleTransitionAnchorMs = true;
    runtime.visualScaleTransitionAnchorMs = u32(nowMs);
  }
  if (!runtime.hasVisualScaleTransitionAnchorMs) return;
  const double anchor = runtime.visualScaleTransitionAnchorMs;
  const double elapsed = js::min(600, js::max(0, u32(nowMs) - anchor));
  int index = 0;
  while (index + 1 < 7 && elapsed > visualPulseKeyframes[index + 1][0]) index += 1;
  const double* start = visualPulseKeyframes[index];
  const double* end = visualPulseKeyframes[index + 1 < 6 ? index + 1 : 6];
  const double duration = end[0] - start[0];
  const double progress = duration == 0 ? 0 : f32(f32(elapsed - start[0]) / f32(duration));
  const double remaining = f32(1 - progress);
  runtime.visualScaleA = vec(
    f32(f32(end[1] * progress) + f32(start[1] * remaining)),
    f32(f32(end[2] * progress) + f32(start[2] * remaining)),
    f32(f32(end[3] * progress) + f32(start[3] * remaining)));
  if (runtime.visualScaleA.x >= 1 && runtime.visualScaleA.y >= 1 && runtime.visualScaleA.z >= 1) {
    runtime.visualScaleA = vec(1, 1, 1);
    runtime.hasVisualScaleTransitionAnchorMs = false;
  }
}

void updateVehicleScaleMode(Vehicle& vehicle, double nowMs) {
  if (vehicle.giant) {
    Runtime& runtime = vehicle.runtime;
    if (runtime.visualScaleRestorePending) {
      runtime.visualScaleRestorePending = false;
      vehicle.giant->requestRestore();
    }
    vehicle.giant->updateVehicle(nowMs);
    runtime.eventScalePrimary = vehicle.giant->mainScale;
    runtime.eventScaleSecondary = vehicle.giant->cameraScale;
    runtime.visualScaleA = vehicle.giant->published;
    return;
  }
  updateVehicleEventScale(vehicle, nowMs);
  updateVehicleVisualScale(vehicle, nowMs);
}

void compensateVehicleGiantBooster(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  for (int i = 0; i < runtime.speedSlotCount; i++)
    if (runtime.speedSlots[i] == -1 && !runtime.speedSlotDisabled[i]) { runtime.speedSlots[i] = ordinaryBoosterSlot; break; }
  vehicle.state.nitro = countBoosterSlots(vehicle);
}

void clearVehicleGiantRaceEffects(Vehicle& vehicle) {
  if (!vehicle.giant) return;
  vehicle.giant->clear();
  Runtime& runtime = vehicle.runtime;
  runtime.eventScalePrimary = runtime.eventScaleSecondary = runtime.visualScaleA = vec(1, 1, 1);
  runtime.visualScaleRestorePending = false;
  runtime.hasVisualScaleTransitionAnchorMs = false;
  runtime.obstacleSuppressionRemainingMs = 0;
  runtime.obstacleSuppressionLatch = false;
  runtime.pressState = 0;
  runtime.pressProtected1C0 = false;
  syncVehiclePresentation(vehicle);
}

static double eventScaleBlend(double from, double to, double firstWeight, double secondWeight, double progress, double remaining) {
  const double seventh = f32(f32(to - from) / f32(7));
  const double first = f32(f32(seventh * f32(firstWeight)) + from);
  const double second = f32(f32(seventh * f32(secondWeight)) + from);
  return f32(f32(second * progress) + f32(first * remaining));
}

void updateVehicleEventScale(Vehicle& vehicle, double nowMs) {
  Runtime& runtime = vehicle.runtime;
  if (runtime.eventScaleMode != 1) return;
  const double now = u32(nowMs);
  if (runtime.eventScaleAnchorMs == 0) {
    runtime.eventScaleAnchorMs = now;
    runtime.eventScaleDurationMs = 950;
    runtime.eventScaleStart = runtime.eventScalePrimary;
    runtime.eventScaleSecondary = runtime.eventScaleStart;
  }
  const double unsignedElapsed = u32(now - runtime.eventScaleAnchorMs);
  const double elapsed = unsignedElapsed > 950 ? 950 : js::max(0, now - runtime.eventScaleAnchorMs);
  const Vec3 target = runtime.eventScaleTarget;
  const Vec3 start = runtime.eventScaleStart;
  if (elapsed >= 950) {
    runtime.eventScalePrimary = target;
  } else {
    int index = 0;
    while (index + 1 < 8 && elapsed > eventScaleKeyframes[index + 1][0]) index += 1;
    static const double lastKeyframe[4] = { 950, 7, 7, 7 };
    const double* first = eventScaleKeyframes[index];
    const double* second = index + 1 < 8 ? eventScaleKeyframes[index + 1] : lastKeyframe;
    const double progress = f32(f32(elapsed - first[0]) / f32(second[0] - first[0]));
    const double remaining = f32(f32(1) - progress);
    runtime.eventScalePrimary = vec(
      eventScaleBlend(start.x, target.x, first[1], second[1], progress, remaining),
      eventScaleBlend(start.y, target.y, first[2], second[2], progress, remaining),
      eventScaleBlend(start.z, target.z, first[3], second[3], progress, remaining));
  }
  const double secondaryElapsed = js::min(elapsed, 600);
  const double secondaryProgress = f32(f32(secondaryElapsed) / f32(600));
  const double secondaryRemaining = f32(f32(1) - secondaryProgress);
  runtime.eventScaleSecondary = vec(
    f32(f32(target.x * secondaryProgress) + f32(start.x * secondaryRemaining)),
    f32(f32(target.y * secondaryProgress) + f32(start.y * secondaryRemaining)),
    f32(f32(target.z * secondaryProgress) + f32(start.z * secondaryRemaining)));
  if (!(unsignedElapsed <= 950)) {
    runtime.eventScaleAnchorMs = 0;
    runtime.eventScaleMode = 0;
  }
}

void updateVehicleEventGravity(Vehicle& vehicle, double nowMs) {
  Runtime& runtime = vehicle.runtime;
  const double now = u32(nowMs);
  if (runtime.gravityDivisor != 1 && runtime.gravityAnchorMs == 0) {
    runtime.gravityAnchorMs = now;
    return;
  }
  if (u32(now - runtime.gravityAnchorMs) <= 1000 || runtime.gravityDivisor == 1 || !vehicle.wheels.grounded) return;
  runtime.gravityDivisor = 1;
  runtime.gravityAnchorMs = 0;
}

// ---------------------------------------------------------------- vehicle-commands.ts

void synchronizeVehicleClock(Vehicle& vehicle, double nowMs) {
  vehicle.clock.synchronize(nowMs, vehicle.checkClientFramerate);
}

void updateVehicleLockedClock(Vehicle& vehicle, double nowMs) {
  if (vehicle.checkClientFramerate) vehicle.clock.advance(nowMs);
  else vehicle.clock.synchronize(nowMs);
}

void setVehicleDualBoostAuto(Vehicle& vehicle, bool enabled, double kartId) {
  vehicle.dualBoostAuto = enabled;
  vehicle.dualBoostAutoArm = kartId == 1096 || kartId == 1106 || (kartId != 1097 && enabled);
}

/** The drift-exit instant boost: physics state 2 for `driftBoostTick` (0.5 s without one). */
static void startDriftInstantBoost(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  runtime.driftLifecycleB50 = 0;
  runtime.driftLifecycleB44 = truthy(vehicle.tuning.driftBoostTick)
    ? f32(f32(vehicle.tuning.driftBoostTick) / f32(1000)) : f32(0.5);
  runtime.physicsState = 2;
  runtime.stateRemainingMs = 0;
  vehicle.state.boostTime = 0;
}

void handleVehicleDrivingCommand(Vehicle& vehicle, Command command, double direction, const DrivingInput& input) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  State& state = vehicle.state;
  switch (command) {
    case Command::DriftStart:
      if (vehicle.gripRace) return;
      if (runtime.driftDecay <= 0) {
        runtime.activeDrift = true;
        runtime.triggerPhase = true;
        runtime.driftTailLatch = runtime.localForwardSpeed > 0;
        if (!runtime.contactWorking) runtime.delayedDriftRequest = true;
      }
      state.driftDirection = direction;
      return;
    case Command::DriftStop:
      if (vehicle.gripRace) return;
      stopVehicleDrift(vehicle);
      return;
    case Command::UseItemOrBooster:
      if (vehicle.itemMode) return;
      startVehicleNormalBooster(vehicle, input);
      armVehicleDualBooster(vehicle);
      return;
    case Command::ReorderItems:
      if (vehicle.itemMode) return;
      reorderVehicleSpeedSlots(vehicle);
      return;
    case Command::InstantAcceleration:
      if (tuning.instAccelGaugeLength > 0 && runtime.instantGauge >= tuning.instAccelGaugeMinUsable)
        runtime.instantAccelerationActive = true;
      return;
    case Command::ForwardDown:
      runtime.forwardOneShot = true;
      if (runtime.driftLifecycleB50 > 0 && !vehicle.gripRace) startDriftInstantBoost(vehicle);
      else if (vehicle.itemEffects && vehicle.itemEffects->consumeEscapeBoost()) startDriftInstantBoost(vehicle);
      return;
    case Command::ForwardUp:
      if (runtime.physicsState < 13 || runtime.physicsState > 16) {
        runtime.physicsState = 0;
        runtime.stateRemainingMs = 0;
        state.boostTime = 0;
      }
      return;
    case Command::ReverseDown:
    case Command::ReverseUp:
    case Command::Reset:
    case Command::UnsupportedAction:
      return;
  }
}

bool tryConsumeVehicleNormalBooster(Vehicle& vehicle, const DrivingInput& input) {
  const bool used = startVehicleNormalBooster(vehicle, input);
  if (used) armVehicleDualBooster(vehicle);
  return used;
}

bool consumeVehicleRailResetRequest(Vehicle& vehicle) {
  const bool requested = vehicle.runtime.railResetRequest;
  vehicle.runtime.railResetRequest = false;
  return requested;
}

bool consumeVehicleAutomaticResetRequest(Vehicle& vehicle) {
  const bool requested = vehicle.runtime.automaticResetRequest;
  vehicle.runtime.automaticResetRequest = false;
  return requested;
}

void startVehicleRaceBooster(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  if (runtime.physicsState != 0) return;
  const double duration = js::max(0, js::trunc(vehicle.itemMode && defined(vehicle.tuning.startBoosterTimeItem)
    ? vehicle.tuning.startBoosterTimeItem : vehicle.tuning.startBoosterTimeSpeed));
  runtime.physicsState = 1;
  runtime.stateRemainingMs = duration;
  vehicle.state.boostTime = duration * 0.001;
}

bool updateVehicleModeInventory(Vehicle& vehicle) {
  if (vehicle.itemMode) return false;
  Runtime& runtime = vehicle.runtime;
  const double gaugeMax = f32(js::max(vehicle.tuning.driftMaxGauge, 1));
  if (runtime.committedGauge != gaugeMax) return false;
  runtime.gaugeFullSequence++;
  clearWallGaugeRefund(vehicle);
  runtime.committedGauge = f32(runtime.committedGauge - gaugeMax);
  for (int i = 0; i < runtime.speedSlotCount; i++) {
    if (runtime.speedSlots[i] == -1) { runtime.speedSlots[i] = 6; break; }
  }
  vehicle.state.nitro = countBoosterSlots(vehicle);
  publishVehicleGauge(vehicle);
  return true;
}

void stopVehicleDrift(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  // The released helper skips the surface lookup when a road descriptor is absent.
  if (surfaceIs(vehicle.wheels.roadDescriptor, u"dirt") && runtime.activeDrift && runtime.roadTransient <= 0) {
    const double speedFraction = f32(runtime.bodySpeed / f32(120));
    runtime.roadTransient = f32(f32(10) * f32(speedFraction * speedFraction));
  }
  runtime.activeDrift = false;
  runtime.delayedDriftRequest = false;
}

bool triggerVehicleEventScale(Vehicle& vehicle, double percentage) {
  if (!(percentage == 60 || percentage == 100 || percentage == 180 || percentage == 320)) return false;
  const double scale = f32(f32(percentage) / f32(100));
  vehicle.runtime.eventScaleTarget = vec(scale, scale, scale);
  vehicle.runtime.eventScaleAnchorMs = 0;
  vehicle.runtime.eventScaleMode = 1;
  return true;
}

bool triggerVehicleEventGravity(Vehicle& vehicle, double divisor) {
  if (!(divisor == 1 || divisor == 1.5 || divisor == 2 || divisor == 3 || divisor == 3.2 || divisor == 5 || divisor == 9))
    return false;
  Body& body = vehicle.body;
  body.linearVelocity.x = f32(f32(body.linearVelocity.x) / f32(4));
  body.angularVelocity.x = f32(f32(body.angularVelocity.x) / f32(5));
  body.linearVelocity.y = f32(f32(body.linearVelocity.y) / f32(4));
  body.angularVelocity.y = f32(f32(body.angularVelocity.y) / f32(5));
  body.linearVelocity.z = f32(f32(body.linearVelocity.z) / f32(4));
  body.angularVelocity.z = f32(f32(body.angularVelocity.z) / f32(5));
  vehicle.runtime.gravityDivisor = f32(divisor);
  return true;
}

void setVehicleAnimationSlot(Vehicle& vehicle, double slot) {
  if (slot != js::trunc(slot) || slot < 0 || slot > 6) fail("a kart animation slot must be 0..6");
  vehicle.runtime.animationSlot = slot;
}

bool consumeVehicleKartAnimationInput(Vehicle& vehicle, AnimationInput* out) {
  if (!vehicle.runtime.hasAnimationInput) return false;
  *out = vehicle.runtime.animationInput;
  vehicle.runtime.hasAnimationInput = false;
  return true;
}

void applyVehicleKartPairResponse(Vehicle& vehicle, const Vec3& linearImpulse, const Vec3& angularImpulse, double strength) {
  addTo(vehicle.body.linearVelocity, linearImpulse);
  addTo(vehicle.body.angularVelocity, angularImpulse);
  vehicle.runtime.collisionMotionHit = true;
  vehicle.runtime.collisionMotionStrength = js::max(vehicle.runtime.collisionMotionStrength, strength);
}

void startVehiclePlayBooster(Vehicle& vehicle, const DrivingInput& input) {
  Runtime& runtime = vehicle.runtime;
  if (!runtime.raceMotionLocked || !input.rawDriftHeld) return;
  runtime.physicsState = 18;
  runtime.stateRemainingMs = 1000;
  vehicle.state.boostTime = 0;
}

void restoreVehicleResetInteraction(Vehicle& vehicle) {
  vehicle.runtime.automaticResetInteractionActive = true;
  vehicle.runtime.interactionActive = true;
}

bool isVehicleLowSpeedAutomaticResetActive(const Vehicle& vehicle, const DrivingInput& input) {
  if (!(f32(input.forward) > 0 || f32(input.reverse) > 0)
    || !vehicle.runtime.automaticResetInteractionActive || vehicle.runtime.fullPhysicsBypass) return false;
  const Vec3& velocity = vehicle.body.linearVelocity;
  const double speedSquared = f32(f32(f32(velocity.x * velocity.x) + f32(velocity.z * velocity.z))
    + f32(velocity.y * velocity.y));
  return !(speedSquared > f32(1));
}

void cancelVehicleControls(Vehicle& vehicle) {
  stopVehicleDrift(vehicle);
  vehicle.nitroSeamlessRequest = false;
}

void hardCancelVehicleControls(Vehicle& vehicle) {
  cancelVehicleControls(vehicle);
  vehicle.runtime.triggerPhase = false;
  vehicle.runtime.oneSubstepDrift = false;
  vehicle.state.drifting = false;
  vehicle.state.driftDirection = 0;
}

void prepareVehicleRailCheckpointReentry(Vehicle& vehicle) {
  if (vehicle.runtime.motionMode == 2 || vehicle.runtime.motionMode == 3) vehicle.runtime.motionMode = 0;
  vehicle.runtime.hasRailFrame = false;
}

bool setVehicleMultiplayerDrivingScales(Vehicle& vehicle, double catchupDrag, double catchupSteering,
  double draftAcceleration, double chargerDuration) {
  const bool hasCharger = !(chargerDuration <= 0);
  if (!js::isFinite(catchupDrag) || catchupDrag < f32(0.85) || catchupDrag > 1
    || !js::isFinite(catchupSteering) || catchupSteering < f32(0.95) || catchupSteering > 1
    || !js::isFinite(draftAcceleration) || draftAcceleration < 1 || draftAcceleration > 4
    || (hasCharger && !(chargerDuration == 1 || chargerDuration == f32(1.2) || chargerDuration == f32(1.4)
      || chargerDuration == f32(1.8)))) return false;
  Runtime& runtime = vehicle.runtime;
  if (hasCharger) runtime.chargerDurationScale = f32(chargerDuration);
  runtime.catchupDragScale = f32(catchupDrag);
  runtime.catchupSteeringScale = f32(catchupSteering);
  runtime.draftAccelerationScale = f32(draftAcceleration);
  return true;
}

// ---------------------------------------------------------------- tachometer.ts

static const double SLOT_REORDER_COOLDOWN_MS = 350;

bool canReorderVehicleSpeedSlots(const Vehicle& vehicle) {
  const Runtime& runtime = vehicle.runtime;
  if (!vehicle.teamBooster || runtime.speedSlotCount < 2) return false;
  const double lastReordered = runtime.speedSlotReorderedAtMs;
  if (lastReordered >= 0 && runtime.currentUpdateMs - lastReordered <= SLOT_REORDER_COOLDOWN_MS) return false;
  const double first = runtime.speedSlots[0], second = runtime.speedSlots[1];
  return first != -1 && second != -1 && first != second;
}

bool reorderVehicleSpeedSlots(Vehicle& vehicle) {
  if (!canReorderVehicleSpeedSlots(vehicle)) return false;
  Runtime& runtime = vehicle.runtime;
  const double slot = runtime.speedSlots[0];
  runtime.speedSlots[0] = runtime.speedSlots[1];
  runtime.speedSlots[1] = slot;
  const bool disabled = runtime.speedSlotDisabled[0];
  runtime.speedSlotDisabled[0] = runtime.speedSlotDisabled[1];
  runtime.speedSlotDisabled[1] = disabled;
  runtime.speedSlotReorderedEdge = true;
  runtime.speedSlotReorderedAtMs = runtime.currentUpdateMs;
  return true;
}

// ---------------------------------------------------------------- reset-runtime.ts

static Vec3 normalizeXyz(const Vec3& vector) {
  const double lengthSquared = f32(f32(f32(vector.x * vector.x) + f32(vector.y * vector.y)) + f32(vector.z * vector.z));
  const double length = f32(js::sqrt(lengthSquared));
  return length == 0 ? vec(1, 1, 1) : vec(f32(vector.x / length), f32(vector.y / length), f32(vector.z / length));
}

void resetVehicle(Vehicle& vehicle, double x, double y, double z, double heading) {
  vehicle.body = Body();
  vehicle.body.position = vec(x, y, z);
  vehicle.body.right = vec(js::cos(heading), 0, -js::sin(heading));
  vehicle.body.forward = vec(js::sin(heading), 0, js::cos(heading));
  vehicle.body.up = vec(0, 1, 0);
  vehicle.state = State();
  // Object.assign over the wheel runtime leaves a rail contact descriptor it does not list in place.
  const RoadDesc* railContactDescriptor = vehicle.wheels.railContactDescriptor;
  vehicle.wheels = Wheels();
  vehicle.wheels.railContactDescriptor = railContactDescriptor;
  vehicle.runtime = createVehicleRuntime(vehicle.tuning, vehicle.itemMode);
  if (vehicle.itemEffects) vehicle.itemEffects->resetState();
  clearVector(vehicle.scratch.force);
  clearVector(vehicle.scratch.torque);
  vehicle.nitroSeamlessRequest = false;
  vehicle.clock.reset(vehicle.checkClientFramerate);
  syncVehiclePresentation(vehicle);
}

void resetVehicleFromRoute(Vehicle& vehicle, const Vec3& position, const Vec3& frameForward) {
  resetVehicle(vehicle, position.x, position.y, position.z, 0);
  const Vec3 forward = vec(frameForward.x, f32(-frameForward.z), frameForward.y);
  const Vec3 reverse = vec(f32(-forward.x), f32(-forward.y), f32(-forward.z));
  const Vec3 right = normalizeXyz(crossed(reverse, vec(0, 0, 1)));
  const Vec3 up = normalizeXyz(crossed(right, reverse));
  Mat3 basis;
  basis.r[0] = vec(right.x, reverse.x, up.x);
  basis.r[1] = vec(right.y, reverse.y, up.y);
  basis.r[2] = vec(right.z, reverse.z, up.z);
  setBodyBasis(vehicle.body, basis);
  syncVehiclePresentation(vehicle);
}

bool beginVehicleReset(Vehicle& vehicle, bool immediate) {
  Runtime& runtime = vehicle.runtime;
  if (immediate && runtime.fullPhysicsBypass) return false;
  if (vehicle.itemEffects) vehicle.itemEffects->clear();
  runtime.fullPhysicsBypass = true;
  runtime.automaticResetInteractionActive = false;
  runtime.interactionActive = false;
  if (js::toUint32(vehicle.tuning.wallCollGaugeCooldownTime) == 0) return true;
  runtime.wallCollisionAnchorMs = 0;
  if (immediate) {
    clearWallGaugeRefund(vehicle);
    return true;
  }
  if (runtime.driftGaugeWindow) commitDriftCharge(vehicle);
  runtime.resetRefillAnchorMs = runtime.currentUpdateMs;
  if (runtime.committedGauge != f32(vehicle.tuning.driftMaxGauge)) {
    runtime.resetRefillInitial = f32(1.01);
    runtime.resetRefillRemaining = f32(1.01);
  } else {
    clearWallGaugeRefund(vehicle);
  }
  return true;
}

void prepareVehicleLowHeightReset(Vehicle& vehicle) {
  vehicle.body.position.y = 0;
  clearVector(vehicle.body.linearVelocity);
  clearVector(vehicle.body.angularVelocity);
  syncVehiclePresentation(vehicle);
}

void placeVehicleAtCheckpoint(Vehicle& vehicle, const Vec3& position, const Vec3& frameForward, const Vec3& frameUp,
  bool clearMotion) {
  Body& body = vehicle.body;
  body.position = position;
  body.forward = frameForward;
  body.up = frameUp;
  const Vec3 forward = vec(frameForward.x, f32(-frameForward.z), frameForward.y);
  const Vec3 up = vec(frameUp.x, f32(-frameUp.z), frameUp.y);
  const Vec3 side = crossed(forward, up);
  const Vec3 reverseSide = vec(f32(-side.x), f32(-side.y), f32(-side.z));
  body.right = vec(reverseSide.x, reverseSide.z, f32(-reverseSide.y));
  if (clearMotion) {
    clearVector(body.linearVelocity);
    clearVector(body.angularVelocity);
  }
  syncVehiclePresentation(vehicle);
}

// ---------------------------------------------------------------- rail-transitions.ts

static const double halfHeight = f32(0.5);

void enterVehicleRailMode(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  if (runtime.motionMode == 2 || runtime.motionMode == 3) return;
  runtime.motionMode = 1;
  runtime.railCaptureDelay = f32(0.009999999776482582);
  runtime.railCaptureTimeout = f32(1.6180000305175781);
  const double speedKmh = f32(runtime.bodySpeed * f32(3.5999999046325684));
  if (speedKmh < 100) {
    const double difference = f32(f32(100) - speedKmh);
    runtime.railCaptureTimeout = f32(runtime.railCaptureTimeout + f32(f32(difference * difference) / f32(1000)));
  }
  runtime.railRelativeOrientation.r[0] = vec(1, 0, 0);
  runtime.railRelativeOrientation.r[1] = vec(0, 1, 0);
  runtime.railRelativeOrientation.r[2] = vec(0, 0, 1);
  runtime.railScalar0 = 0;
  runtime.railScalar1 = 0;
  runtime.railScalar2 = 0;
  runtime.railBadGeometryTimer = 0;
}

void requestVehicleMotionMode(Vehicle& vehicle, bool liftFromRail, double nextMode) {
  Runtime& runtime = vehicle.runtime;
  const double previousMode = runtime.motionMode;
  if (liftFromRail && (previousMode == 2 || previousMode == 3)) {
    runtime.stagedExternalForce = vec(
      f32(vehicle.body.up.x * f32(600000)),
      f32(vehicle.body.up.y * f32(600000)),
      f32(vehicle.body.up.z * f32(600000)));
  }
  if (previousMode != 0) {
    runtime.railReturnTimer = f32(nextMode == 5 ? 1 : 0.10000000149011612);
    runtime.motionMode = nextMode;
  }
}

static const RoadDesc* roadBelowBody(Vehicle& vehicle, Track& track, bool includeRoad, bool* found) {
  const Body& body = vehicle.body;
  const Vec3 halfUp = vec(f32(body.up.x * halfHeight), f32(body.up.y * halfHeight), f32(body.up.z * halfHeight));
  const RayHit* hit = track.rayQuery(
    vec(f32(body.position.x + halfUp.x), f32(body.position.y + halfUp.y), f32(body.position.z + halfUp.z)),
    vec(f32(halfUp.x * f32(-2)), f32(halfUp.y * f32(-2)), f32(halfUp.z * f32(-2))), includeRoad);
  *found = hit != nullptr;
  return hit ? hit->roadDescriptor : nullptr;
}

void returnVehicleToRoad(Vehicle& vehicle, double seconds, Track& track) {
  Runtime& runtime = vehicle.runtime;
  // Native TW 1.3570 0xa218d9 accepts 4/5/6; mode 4 requests a reset on return.
  if (runtime.motionMode != 4 && runtime.motionMode != 5 && runtime.motionMode != 6) return;
  const RoadDesc* road = vehicle.wheels.roadDescriptor;
  if (!vehicle.wheels.grounded) {
    bool found = false;
    road = roadBelowBody(vehicle, track, false, &found);
  }
  if (!road || road->railTruthy()) return;
  runtime.railReturnTimer = f32(runtime.railReturnTimer - seconds);
  if (runtime.railReturnTimer < 0) {
    if (runtime.motionMode == 4 || (runtime.motionMode == 5 && !track.associateRoute(vehicle, vehicle.body.position)))
      runtime.railResetRequest = true;
    runtime.motionMode = 0;
  }
}

// ---------------------------------------------------------------- rail-capture.ts

static double distanceBetween(const Vec3& left, const Vec3& right) {
  const Vec3 d = vec(f32(left.x - right.x), f32(left.y - right.y), f32(left.z - right.z));
  return f32(js::sqrt(roadDot(d, d)));
}

void captureVehicleRail(Vehicle& vehicle, double seconds, Track& track) {
  Runtime& runtime = vehicle.runtime;
  Wheels& wheels = vehicle.wheels;
  Body& body = vehicle.body;
  if (runtime.motionMode != 1) return;
  const RoadDesc* road = nullptr;
  if (wheels.grounded) {
    road = wheels.railContactDescriptor ? wheels.railContactDescriptor : wheels.roadDescriptor;
  } else {
    bool found = false;
    road = roadBelowBody(vehicle, track, true, &found);
  }
  if (!road || !road->railTruthy()) {
    runtime.railCaptureTimeout = f32(runtime.railCaptureTimeout - seconds);
    if (runtime.railCaptureTimeout < 0) requestVehicleMotionMode(vehicle, false, 5);
    return;
  }

  runtime.railCaptureDelay = f32(runtime.railCaptureDelay - seconds);
  if (!(runtime.railCaptureDelay < 0)) return;
  const RouteSample sample = track.sampleRoute(vehicle, 0, 0);
  double captureDistance = 0;
  if (!track.railCaptureDistance(&captureDistance)) fail("rail capture has no theme capture distance");
  if (sample.sampled && distanceBetween(body.position, sample.point) < captureDistance &&
      sample.point.y < f32(body.position.y + f32(1))) {
    if (produceVehicleRailFrame(vehicle, 0, track)) {
      runtime.hasRailConfig = true;
      runtime.railConfig = track.lookupRailConfig(road->rail);
      runtime.railEntryTimerA = f32(f32(vehicle.tuning.driftTrigTime * runtime.bodySpeed) / f32(20));
      runtime.railEntryTimerB = f32(vehicle.tuning.driftTrigTime * f32(0.5));
      const bool unfinishedDrift = runtime.driftTailLatch &&
        (runtime.activeDrift || runtime.oneSubstepDrift || runtime.driftGaugeWindow) &&
        !(runtime.driftLifecycleB50 > 0) && !(runtime.driftLifecycleB44 > 0);
      runtime.railDriftBoostPending = unfinishedDrift;
      runtime.motionMode = 2;
    }
  }
}

// ---------------------------------------------------------------- rail-frame.ts

static bool includesRail(const std::u16string* surface) {
  return surface && surface->find(u"rail") != std::u16string::npos;
}

bool produceVehicleRailFrame(Vehicle& vehicle, double seconds, Track& track) {
  track.refreshRouteProjection(vehicle, vehicle.body.position);
  const RouteSample sample = track.sampleRoute(vehicle, 1, 0);
  if (!sample.sampled) fail("full3D rail route sample 没有相邻 frame。");
  vehicle.runtime.railPoint = sample.point;
  if (!includesRail(sample.surface)) {
    requestVehicleMotionMode(vehicle, true, 6);
    return false;
  }
  const Vec3 displacement = vec(
    f32(sample.point.x - vehicle.body.position.x),
    f32(sample.point.y - vehicle.body.position.y),
    f32(sample.point.z - vehicle.body.position.z));
  if (roadLength(displacement) < f32(0.30000001192092896) || roadDot(displacement, sample.direction) < 0) {
    vehicle.runtime.railBadGeometryTimer = f32(vehicle.runtime.railBadGeometryTimer + seconds);
    if (vehicle.runtime.railBadGeometryTimer > f32(0.5)) vehicle.runtime.railResetRequest = true;
    return false;
  }
  vehicle.runtime.railBadGeometryTimer = 0;
  const Vec3 reverse = vec(f32(sample.direction.x * f32(-1)), f32(sample.direction.y * f32(-1)), f32(sample.direction.z * f32(-1)));
  const Vec3 railRight = crossed(reverse, sample.up);
  const Vec3 railUp = crossed(railRight, reverse);
  vehicle.runtime.hasRailFrame = true;
  vehicle.runtime.railFrame.r[0] = vec(railRight.x, f32(-sample.direction.x), railUp.x);
  vehicle.runtime.railFrame.r[1] = vec(f32(-railRight.z), sample.direction.z, f32(-railUp.z));
  vehicle.runtime.railFrame.r[2] = vec(railRight.y, f32(-sample.direction.y), railUp.y);
  return true;
}

// ---------------------------------------------------------------- rail-dynamics.ts

void applyVehicleRailDynamics(Vehicle& vehicle, double seconds, const DrivingInput& input, Track& track, Vec3& force, Vec3& torque) {
  Body& body = vehicle.body;
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  if (!produceVehicleRailFrame(vehicle, seconds, track)) {
    if (!runtime.hasRailFrame) fail("full3D rail has no valid first frame");
    return;
  }
  if (!runtime.hasRailConfig) fail("full3D rail has no rail.bml config installed");
  const RailConfig config = runtime.railConfig;
  const Vec3 target = vec(
    f32(runtime.railPoint.x + f32(body.up.x * runtime.railScalar0)),
    f32(runtime.railPoint.y + f32(body.up.y * runtime.railScalar0)),
    f32(runtime.railPoint.z + f32(body.up.z * runtime.railScalar0)));
  const Vec3 displacement = vec(f32(target.x - body.position.x), f32(target.y - body.position.y), f32(target.z - body.position.z));
  const double lengthSquared = roadDot(displacement, displacement);
  const double distance = roadLength(displacement);
  const Vec3 direction = lengthSquared > 0
    ? vec(f32(displacement.x / distance), f32(displacement.y / distance), f32(displacement.z / distance))
    : body.forward;
  const double speed = roadLength(body.linearVelocity);
  const double boundedSpeed = speed < config.minVelocity ? config.minVelocity
    : speed > config.maxVelocity ? config.maxVelocity : speed;
  body.linearVelocity = scaled(direction, boundedSpeed);

  if (runtime.motionMode == 3 && !runtime.raceMotionLocked && !runtime.pressProtected1C0) {
    if (input.forward > 0) {
      bool hasBoostFactor = false;
      double boostFactor = 0;
      if (runtime.physicsState >= 1 && runtime.physicsState <= 11) {
        const double slot = runtime.animationSlot;
        const bool transformed = truthy(tuning.useTransformBooster) && (slot == 2 || slot == 4 || slot == 5 || slot == 6);
        boostFactor = f32(transformed ? tuning.transAccelFactor : vehicleBoostAccelFactor(vehicle));
        hasBoostFactor = true;
      }
      Vec3 driveForce = scaled(direction, input.forward);
      scaleBy(driveForce, config.accelFactor);
      scaleBy(driveForce, runtime.liveForwardAccel);
      if (hasBoostFactor) scaleBy(driveForce, boostFactor);
      addTo(force, driveForce);
    } else if (input.reverse != 0) {
      Vec3 brakeForce = scaled(direction, config.accelFactor);
      scaleBy(brakeForce, tuning.gripBrake);
      subFrom(force, brakeForce);
    }
  }

  if (f32(runtime.railScalar0 + runtime.railScalar1) < 0) {
    runtime.railScalar0 = 0;
    runtime.railScalar1 = 0;
  } else if (runtime.railScalar2 < 0) {
    const double pull = f32(f32(runtime.railScalar0 * runtime.railScalar0) * f32(-9999999747378752e-21));
    runtime.railScalar1 = f32(runtime.railScalar1 + pull);
    runtime.railScalar0 = f32(runtime.railScalar0 + runtime.railScalar1);
  } else {
    runtime.railScalar2 = f32(runtime.railScalar2 - seconds);
  }

  static const double releasePi = f32(3.141592025756836);
  const double maximumSteerRadians = f32(f32(releasePi * f32(tuning.maxSteerDeg)) / f32(180));
  if (runtime.motionMode == 2) {
    if (!runtime.driftGaugeWindow) {
      runtime.driftGaugeWindow = true;
      runtime.driftGaugeElapsed = 0;
      runtime.pendingGauge = 0;
    }
    torque.y = f32(torque.y + f32(f32(input.steer * maximumSteerRadians) * f32(600)));
    runtime.railEntryTimerA = f32(runtime.railEntryTimerA - seconds);
    if (f32(runtime.localForwardSpeed * f32(0.2)) > js::abs(runtime.localRightSpeed)) {
      runtime.railEntryTimerB = f32(runtime.railEntryTimerB - seconds);
      if (runtime.railEntryTimerA < 0 && runtime.railEntryTimerB < 0) {
        runtime.motionMode = 3;
        runtime.railEntryMarker = f32(0.5);
        commitDriftCharge(vehicle);
        // Ordinary tire processing is skipped on rails, so finish the captured road drift here and open its
        // usual one-shot 0.5-second boost window.
        if (runtime.railDriftBoostPending) {
          runtime.railDriftBoostPending = false;
          if (runtime.driftTailLatch && !vehicle.gripRace &&
              !(runtime.driftLifecycleB50 > 0) && !(runtime.driftLifecycleB44 > 0) &&
              runtime.physicsState != 2 && runtime.localForwardSpeed > 0 &&
              !runtime.raceMotionLocked && !runtime.pressProtected1C0) {
            runtime.driftLifecycleB50 = f32(0.5);
          }
          runtime.activeDrift = false;
          runtime.oneSubstepDrift = false;
          runtime.triggerPhase = false;
          runtime.delayedDriftRequest = false;
          runtime.driftTailLatch = false;
        }
      }
    } else {
      torque.y = f32(torque.y + f32(runtime.localRightSpeed * f32(1.6)));
      torque.x = f32(torque.x + f32(runtime.localUpSpeed * (runtime.localForwardSpeed > 0 ? f32(-2) : f32(2))));
      subFrom(torque, scaled(body.angularVelocity, f32(20)));
    }
  } else if (runtime.motionMode == 3) {
    torque.z = f32(torque.z - f32(f32(input.steer * maximumSteerRadians) * f32(200)));
    subFrom(torque, scaled(body.angularVelocity, f32(30)));
    runtime.railRelativeOrientation = relaxMatrixTowardIdentity(runtime.railRelativeOrientation,
      js::min(f32(seconds * f32(3)), f32(1)));
  }
  Vec3 gravityForce = scaled(runtime.gravity, tuning.mass);
  scaleBy(gravityForce, config.gravityFactor);
  addTo(force, gravityForce);
}

}  // namespace kart
