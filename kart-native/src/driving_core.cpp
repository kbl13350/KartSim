// Ports of client/src/vehicle/frame-clock.ts and client/src/driving/{construct-vehicle,initial-state,frame-update,
// frame-pipeline,motion-state,drift-gauge,contact-preparation,surface-forces,continuous-motion}.ts
#include "vehicle.h"
#include "giant.h"
#include "item_effects.h"
#include "track.h"

#include <stdexcept>

namespace kart {

[[noreturn]] void fail(const char* message) {
  std::fprintf(stderr, "kart-native: %s\n", message);
  std::fflush(stderr);
  throw std::runtime_error(message);
}

// ---------------------------------------------------------------- vehicle/frame-clock.ts

static double normalizeVehicleTime(double value) {
  if (!js::isFinite(value)) fail("vehicle update time must be a finite millisecond value");
  return static_cast<double>(js::toUint32(js::max(0, js::trunc(value))));
}

ClockSlices FrameClock::advance(double inputMs) {
  const double now = normalizeVehicleTime(inputMs);
  const double rhythmPrevious = hasPendingRhythmPreviousMs ? pendingRhythmPreviousMs : lastMs;
  hasPendingRhythmPreviousMs = false;
  if (rhythmEnabled && rhythmPrevious != 0) {
    const double elapsed = static_cast<double>(js::toUint32(now - rhythmPrevious));
    const double seconds = f32(f32(elapsed) * f32(0.0010000000474974513));
    rhythmAccumulator = f32(rhythmAccumulator + seconds);
    if (rhythmAccumulator < 0) rhythmTick = false;
    else {
      rhythmAccumulator = f32(rhythmAccumulator - f32(0.01666666753590107));
      rhythmTick = true;
    }
  }
  const double elapsedMs = lastMs != 0 && now > lastMs ? js::min(now - lastMs, 500) : 0;
  lastMs = now;
  ClockSlices result;
  result.nowMs = now;
  result.elapsedMs = elapsedMs;
  result.slicesMs = slices;
  double remaining = elapsedMs;
  while (remaining != 0) {
    const double slice = js::min(remaining, 2);
    slices[result.count++] = slice;
    remaining -= slice;
  }
  return result;
}

void FrameClock::synchronize(double inputMs, bool preserveRhythm) {
  if (preserveRhythm && rhythmEnabled) {
    if (!hasPendingRhythmPreviousMs) { hasPendingRhythmPreviousMs = true; pendingRhythmPreviousMs = lastMs; }
  } else {
    hasPendingRhythmPreviousMs = false;
  }
  lastMs = normalizeVehicleTime(inputMs);
}

void FrameClock::reset(bool preserveRhythm) {
  lastMs = 0;
  hasPendingRhythmPreviousMs = false;
  if (!preserveRhythm) {
    rhythmAccumulator = 0;
    rhythmEnabled = false;
    rhythmTick = true;
  }
}

// ---------------------------------------------------------------- initial-state.ts, construct-vehicle.ts

Runtime createVehicleRuntime(const Tuning& tuning, bool itemMode) {
  Runtime runtime;
  runtime.specialNormal = vec(0, 0, -0.0);
  runtime.teamGaugeTickMs = -1;
  runtime.speedSlotReorderedAtMs = -1;
  runtime.resultCrashAnchorMs = 4294967295.0;
  runtime.interactionActive = true;
  runtime.driveScale = 1;
  runtime.liveForwardAccel = tuning.forwardAccel;
  runtime.liveDragFactor = tuning.dragFactor;
  runtime.suspensionSpring = defined(tuning.suspensionSpring) ? f32(tuning.suspensionSpring) : std::nan("");
  runtime.suspensionPositiveDamping = defined(tuning.suspensionPositiveDamping)
    ? f32(tuning.suspensionPositiveDamping) : std::nan("");
  runtime.suspensionNegativeDamping = defined(tuning.suspensionNegativeDamping)
    ? f32(tuning.suspensionNegativeDamping) : std::nan("");
  runtime.steeringExponentialScale = 1;
  runtime.dragScale = 1;
  runtime.catchupDragScale = 1;
  runtime.catchupSteeringScale = 1;
  runtime.draftAccelerationScale = 1;
  runtime.chargerDurationScale = 1;
  runtime.gravityDivisor = 1;
  runtime.chargerEnabled = truthy(tuning.chargerEnabled);
  const double slotCapacity = itemMode ? itemSlotCapacityFor(tuning) : tuning.speedSlotCapacity;
  if (!(slotCapacity >= 0) || slotCapacity > kMaxSpeedSlots || slotCapacity != js::trunc(slotCapacity))
    fail("speedSlotCapacity is outside what the native engine stores");
  runtime.speedSlotCount = static_cast<int>(slotCapacity);
  for (int i = 0; i < kMaxSpeedSlots; i++) { runtime.speedSlots[i] = -1; runtime.speedSlotDisabled[i] = false; }
  // Native TW 1.3570 uses 9.8 for grip (0xa1b970), 58.800003 for world gravity (0xa18df1).
  runtime.massGravityForce = f32(f32(tuning.mass) * f32(9.8));
  runtime.gravity = vec(0, f32(-58.80000305175781), 0);
  runtime.contactWorking = true;
  runtime.automaticResetHighCollisionTime = 0;
  runtime.visualScaleA = vec(1, 1, 1);
  runtime.eventScalePrimary = vec(1, 1, 1);
  runtime.eventScaleSecondary = vec(1, 1, 1);
  runtime.eventScaleTarget = vec(1, 1, 1);
  runtime.eventScaleStart = vec(1, 1, 1);
  runtime.railRelativeOrientation.r[0] = vec(1, 0, 0);
  runtime.railRelativeOrientation.r[1] = vec(0, 1, 0);
  runtime.railRelativeOrientation.r[2] = vec(0, 0, 1);
  return runtime;
}

void initializeVehicle(Vehicle& vehicle, const Tuning& tuning, double rawHalfWidth, double rawHalfLength,
  double scaleX, double scaleY, double rawHeight, bool teamBooster, bool teamBoosterDirect, const VehicleRace& race) {
  vehicle = Vehicle();
  vehicle.itemMode = race.itemMode;
  vehicle.gripRace = race.gripRace;
  vehicle.giant = race.giant;
  vehicle.itemEffects = race.itemEffects;
  vehicle.externalTeamGauge = race.externalTeamGauge;
  vehicle.checkClientFramerate = race.checkClientFramerate;
  vehicle.tuning = tuning;
  vehicle.teamBooster = teamBooster;
  vehicle.teamBoosterDirect = teamBoosterDirect;
  vehicle.runtime = createVehicleRuntime(tuning, race.itemMode);
  vehicle.rawHalfWidth = rawHalfWidth;
  vehicle.rawHalfLength = rawHalfLength;
  vehicle.runtime.eventScalePrimary = vec(f32(scaleX), f32(scaleY), f32(rawHeight));
  if (race.checkClientFramerate) vehicle.clock.rhythmEnabled = true;
}

// ---------------------------------------------------------------- frame-update.ts

ClockSlices advanceVehicleFrame(Vehicle& vehicle, double elapsedMilliseconds, const DrivingInput& input, Track& track) {
  const ClockSlices clock = vehicle.clock.advance(elapsedMilliseconds);
  Runtime& runtime = vehicle.runtime;
  runtime.currentUpdateMs = clock.nowMs;
  runtime.currentReverseSnapshot = f32(input.reverse);
  const double forwardAcceleration = runtime.liveForwardAccel;
  const double dragFactor = runtime.liveDragFactor;

  applyJumpRoadTuning(vehicle);
  runtime.collisionMotionHit = false;
  runtime.collisionMotionStrength = 0;
  runtime.landingMotionTrigger = false;
  runtime.landingShockAudioStrength = 0;
  updateVehicleEventGravity(vehicle, clock.nowMs);
  settleInstantWallCharge(vehicle, clock.nowMs);

  if (runtime.fullPhysicsBypass || (vehicle.giant && vehicle.giant->frozen)) {
    clearVector(vehicle.body.linearVelocity);
    clearVector(vehicle.body.angularVelocity);
    clearVector(vehicle.scratch.force);
    clearVector(vehicle.scratch.torque);
    clearVector(runtime.stagedExternalForce);
    clearVector(runtime.stagedExternalTorque);
    advanceStateTimerMilliseconds(vehicle, clock.elapsedMs);
    if (runtime.fullPhysicsBypass) for (int i = 0; i < clock.count; i++)
      advanceResetGaugeRefill(vehicle, f32(f32(clock.slicesMs[i]) * f32(0.001)), clock.nowMs);
    runtime.liveForwardAccel = forwardAcceleration;
    runtime.liveDragFactor = dragFactor;
    updateVehicleScaleMode(vehicle, clock.nowMs);
    publishVehicleGauge(vehicle);
    if (vehicle.itemEffects) vehicle.itemEffects->advanceWithoutPhysics(clock.elapsedMs);
  } else {
    advanceObstacleSuppression(vehicle, clock.elapsedMs);
    for (int i = 0; i < clock.count; i++) {
      const double seconds = f32(f32(clock.slicesMs[i]) * f32(0.001));
      // Item races: a trapped, launched or barricaded kart follows its effect path.
      if (vehicle.itemEffects && vehicle.itemEffects->holdsBody()) vehicle.itemEffects->stepHeldSlice(seconds);
      else advancePhysicsSubstep(vehicle, seconds, input, track);
      runtime.landingShockAudioStrength = js::max(runtime.landingShockAudioStrength, runtime.collisionResponseMagnitudeB6C);
    }
    runtime.liveForwardAccel = forwardAcceleration;
    runtime.liveDragFactor = dragFactor;
    updateVehicleScaleMode(vehicle, clock.nowMs);
  }

  expireVehicleCharger(vehicle, clock.nowMs);
  cacheDisplaySpeed(vehicle);
  updateVehicleDualBooster(vehicle);
  updateVehicleTeamGauge(vehicle, clock.nowMs);
  expireVehicleTeamSlotWindow(vehicle, clock.nowMs);
  settleWallGaugeWindow(vehicle, clock.nowMs);
  syncVehiclePresentation(vehicle);
  return clock;
}

// ---------------------------------------------------------------- frame-pipeline.ts

static const double MAX_SUBSTEP_SECONDS = f32(0.0020000000949949026);

void advancePhysicsSubstep(Vehicle& vehicle, double seconds, const DrivingInput& input, Track& track) {
  seconds = f32(seconds);
  if (!(seconds > 0) || seconds > MAX_SUBSTEP_SECONDS) fail("a physics substep must lie in (0, f32(0.002)] seconds");

  // The release chooses the full-3D path from the mode at substep entry.
  Runtime& runtime = vehicle.runtime;
  const bool full3DRail = runtime.motionMode == 2 || runtime.motionMode == 3;
  Vec3& force = vehicle.scratch.force;
  Vec3& torque = vehicle.scratch.torque;

  advanceStateTimerSeconds(vehicle, seconds);
  updateDriftWindows(vehicle, seconds);
  bool itemSpin = false;
  if (vehicle.itemEffects) {
    vehicle.itemEffects->beginSubstep(seconds);
    itemSpin = vehicle.itemEffects->suppressesDrive();
  }
  if (vehicle.nitroSeamlessRequest && tryConsumeVehicleNormalBooster(vehicle, input))
    vehicle.nitroSeamlessRequest = false;
  scanSpecialRoadSurfaces(vehicle, track);
  rebuildVehicleBodyState(vehicle, force, torque);
  probeVehicleWheels(vehicle, track, full3DRail);
  if (runtime.motionMode == 0 && vehicle.wheels.railContactDescriptor) enterVehicleRailMode(vehicle);
  requestResetRoad(vehicle);
  if (full3DRail) applyVehicleRailDynamics(vehicle, seconds, input, track, force, torque);

  if (vehicle.wheels.grounded || runtime.mrContact || runtime.hwContact) {
    if (!full3DRail) {
      if (runtime.hwContact && !vehicle.wheels.grounded) {
        const Vec3& normal = runtime.specialNormal;
        Vec3 hoverForce = vec(f32(normal.x * f32(-10)), f32(normal.y * f32(-10)), f32(normal.z * f32(-10)));
        const double factors[3] = { runtime.liveForwardAccel, runtime.driveScale, f32(1.5) };
        for (double factor : factors) {
          hoverForce.x = f32(hoverForce.x * factor);
          hoverForce.y = f32(hoverForce.y * factor);
          hoverForce.z = f32(hoverForce.z * factor);
        }
        addTo(force, hoverForce);
      }
      applySuspensionForce(vehicle, seconds, force, torque);
      if (!runtime.driveSteeringSuppressed && !itemSpin) applyLongitudinalForce(vehicle, seconds, input, force);
      if (runtime.delayedDriftRequest && !vehicle.gripRace) {
        runtime.delayedDriftRequest = false;
        if (runtime.driftDecay <= 0) {
          runtime.activeDrift = true;
          runtime.triggerPhase = true;
          runtime.driftTailLatch = runtime.localForwardSpeed > 0;
        }
      }
      if (!runtime.driveSteeringSuppressed && !itemSpin) applySteeringTireForces(vehicle, seconds, input, force, torque);
    }
    applyRoadSurfaceConsumers(vehicle, seconds, force);
    applyBoosterChargeRoad(vehicle);
  } else if (!full3DRail) {
    applyAirborneForces(vehicle, force, torque);
    runtime.activeDrift = false;
    runtime.oneSubstepDrift = false;
    runtime.triggerPhase = false;
    runtime.steeringEnvelope = 0;
  }

  updateSpeedChargeEligibility(vehicle, full3DRail);
  applyVelocityDrag(vehicle, force, torque, full3DRail);
  if (!full3DRail) {
    captureVehicleRail(vehicle, seconds, track);
    returnVehicleToRoad(vehicle, seconds, track);
  }
  integrateVehicleVelocity(vehicle, seconds, force, torque, runtime.integrationExtraForce);
  updateInstantAccelerationCharge(vehicle, seconds);
  accumulateDriftCharge(vehicle, seconds, full3DRail);
  accumulateSpeedCharge(vehicle, seconds, full3DRail);
  advanceResetGaugeRefill(vehicle, seconds, runtime.currentUpdateMs);

  if (full3DRail) {
    integrateVehicleRailOrientation(vehicle, seconds);
  } else {
    addTo(vehicle.body.linearVelocity, vehicle.wheels.surfaceVelocity);
    const PrimaryResult primaryCollision = resolveVehicleTrackCollision(vehicle, track, input);
    updatePrimaryCollisionResetTimers(vehicle, primaryCollision, seconds);
    const bool obstacleCollision = resolveVehicleObstacleCollisions(vehicle, track);
    updateObstacleCollisionResetTimer(vehicle, obstacleCollision, seconds);
    if (vehicle.giant && (primaryCollision.lowHit || vehicle.giantObstacleLowHit))
      vehicle.giant->processWallCollision(runtime.currentUpdateMs, runtime.physicsState, runtime.pressProtected1C0);
    resolveVehicleTrackEvents(vehicle, track);
    recoverUnconfirmedWheelContacts(vehicle, track);
    applySlipSurfaceAlignment(vehicle);
    integrateVehicleRoadOrientation(vehicle, seconds);
    updateVehicleCollisionGaugeOwners(vehicle, obstacleCollision);
    subFrom(vehicle.body.linearVelocity, vehicle.wheels.surfaceVelocity);
  }

  const bool drifting = runtime.activeDrift || runtime.driftDecay > 0 || runtime.oneSubstepDrift;
  vehicle.state.drifting = drifting;
  vehicle.state.driftTime = drifting ? f32(vehicle.state.driftTime + seconds) : 0;
  if (!drifting) vehicle.state.driftDirection = 0;
}

// ---------------------------------------------------------------- motion-state.ts

void beginRoadAction(Vehicle& vehicle, double physicsState, double milliseconds) {
  const double current = vehicle.runtime.physicsState;
  if (current >= 13 && current <= 16) return;
  vehicle.runtime.physicsState = physicsState;
  vehicle.runtime.stateRemainingMs = milliseconds;
  vehicle.state.boostTime = 0;
}

void advanceStateTimerSeconds(Vehicle& vehicle, double seconds) {
  advanceStateTimerMilliseconds(vehicle, js::round(seconds * 1000));
}

void advanceStateTimerMilliseconds(Vehicle& vehicle, double milliseconds) {
  Runtime& runtime = vehicle.runtime;
  if (runtime.stateRemainingMs <= 0) {
    if (runtime.physicsState != 0 && runtime.physicsState != 2) runtime.physicsState = 0;
    return;
  }
  runtime.stateRemainingMs = js::max(0, runtime.stateRemainingMs - milliseconds);
  if (runtime.stateRemainingMs == 0) runtime.physicsState = 0;
  vehicle.state.boostTime = runtime.physicsState >= 1 && runtime.physicsState <= 11
    ? runtime.stateRemainingMs * 0.001 : 0;
}

void accumulateSpeedCharge(Vehicle& vehicle, double seconds, bool full3DRail) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  if (!runtime.tachometerIncGauge || vehicle.itemMode) return;
  runtime.driftGaugeElapsed = f32(runtime.driftGaugeElapsed + seconds);
  double chargeRate = f32(tuning.chargeBoostBySpeed);
  if (runtime.chargerEnabled && runtime.chargerActive)
    chargeRate = f32(chargeRate + f32(tuning.chargeBoostBySpeedAdded));
  double gain = f32(seconds * chargeRate);
  if (full3DRail) gain = f32(gain * f32(2));
  const double updated = f32(runtime.committedGauge + gain);
  const double cap = f32(js::max(f32(tuning.driftMaxGauge), f32(1)));
  runtime.committedGauge = updated >= cap ? cap : updated;
}

// ---------------------------------------------------------------- drift-gauge.ts

void accumulateDriftCharge(Vehicle& vehicle, double seconds, bool full3DRail) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  if (vehicle.itemMode || vehicle.gripRace || (!vehicle.wheels.grounded && !full3DRail) || !runtime.driftGaugeWindow || runtime.localForwardSpeed < 0) return;
  if (tuning.driftMaxGauge == 1) {
    runtime.pendingGauge = 1;
    return;
  }
  double charge = f32(f32(runtime.localRightSpeed * runtime.localRightSpeed) * seconds);
  if (full3DRail) charge = f32(charge * f32(2));
  runtime.driftGaugeElapsed = f32(runtime.driftGaugeElapsed + seconds);
  double weightedCharge;
  if (runtime.driftGaugeElapsed < 0.2) weightedCharge = f32(3 * charge);
  else if (runtime.driftGaugeElapsed < 0.5) weightedCharge = f32(1.5 * charge);
  else weightedCharge = f32(charge / f32(2 * runtime.driftGaugeElapsed));
  if (runtime.chargerEnabled && runtime.chargerActive)
    weightedCharge = f32(weightedCharge * tuning.driftGaugeFactor);
  runtime.pendingGauge = f32(runtime.pendingGauge + weightedCharge);
}

void commitDriftCharge(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  const double charge = f32(runtime.committedGauge + runtime.pendingGauge);
  const double max = f32(vehicle.tuning.driftMaxGauge);
  runtime.committedGauge = charge < max ? charge : max;
  runtime.driftGaugeWindow = false;
  runtime.driftGaugeElapsed = 0;
  accumulateVehicleTeamGauge(vehicle, runtime.pendingGauge);
  runtime.lastCommittedPending = runtime.pendingGauge;
  runtime.pendingGauge = 0;
}

void updateDriftWindows(Vehicle& vehicle, double seconds) {
  Runtime& runtime = vehicle.runtime;
  if (runtime.driftLifecycleB50 > 0) {
    const double remaining = f32(runtime.driftLifecycleB50 - seconds);
    runtime.driftLifecycleB50 = f32(0) < remaining ? remaining : f32(0);
  }
  if (runtime.driftLifecycleB44 > 0 || runtime.physicsState == 2) {
    runtime.driftLifecycleB44 = f32(runtime.driftLifecycleB44 - seconds);
    if (runtime.driftLifecycleB44 <= 0) {
      runtime.driftLifecycleB44 = 0;
      if (runtime.physicsState == 2) runtime.physicsState = 0;
    }
  }
}

void preserveDriftChargeAfterCollision(Vehicle& vehicle, bool chargerCollision) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  if (!truthy(tuning.driftGaugeReset)) return;
  const double preserve = f32(tuning.driftGaguePreservePercent);
  if (preserve == 0) {
    runtime.driftTailLatch = false;
    runtime.driftGaugeWindow = false;
    runtime.driftGaugeElapsed = 0;
  }
  if (preserve != 0) {
    runtime.tachometerGaugePreserveMarker = runtime.pendingGauge > 0;
    // The web's gauge asks once per tick, behind the last of its collisions.
    const bool counted = runtime.gaugePreservedAt == runtime.currentUpdateMs, kept = runtime.tachometerGaugePreserveMarker;
    if (kept && !counted) { runtime.gaugePreserveSequence++; runtime.gaugePreservedAt = runtime.currentUpdateMs; }
    if (!kept && counted) { runtime.gaugePreserveSequence--; runtime.gaugePreservedAt = -1; }
  }
  const double factor = chargerCollision && runtime.chargerEnabled && runtime.chargerActive ? f32(100) : preserve;
  runtime.pendingGauge = f32(runtime.pendingGauge * factor);
}

// ---------------------------------------------------------------- contact-preparation.ts

void rebuildVehicleBodyState(Vehicle& vehicle, Vec3& force, Vec3& torque) {
  Body& body = vehicle.body;
  Runtime& runtime = vehicle.runtime;
  force = runtime.stagedExternalForce;
  torque = runtime.stagedExternalTorque;
  clearVector(runtime.stagedExternalForce);
  clearVector(runtime.stagedExternalTorque);
  clearVector(vehicle.wheels.surfaceVelocity);
  runtime.localForwardSpeed = roadDot(body.linearVelocity, body.forward);
  runtime.localRightSpeed = roadDot(body.linearVelocity, body.right);
  runtime.localUpSpeed = roadDot(body.linearVelocity, body.up);
  runtime.bodySpeed = f32(js::sqrt(roadDot(body.linearVelocity, body.linearVelocity)));
}

void applyBoosterChargeRoad(Vehicle& vehicle) {
  if (!surfaceIs(vehicle.wheels.roadDescriptor, u"bcharge")) return;
  const double limit = f32(js::max(vehicle.tuning.driftMaxGauge, 1));
  vehicle.runtime.committedGauge = f32(js::min(limit, f32(vehicle.runtime.committedGauge + f32(1.6))));
}

void updateSpeedChargeEligibility(Vehicle& vehicle, bool full3DRail) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  const double maximum = f32(js::max(f32(tuning.driftMaxGauge), f32(1)));
  runtime.tachometerIncGauge = f32(tuning.chargeBoostBySpeed) != 0 &&
    maximum != f32(1) &&
    (full3DRail || runtime.contactWorking) &&
    runtime.physicsState == 0 &&
    !runtime.driftGaugeWindow &&
    f32(runtime.cachedDisplaySpeedKmh) >= f32(tuning.autoChargeLowSpeed);
}

void applyJumpRoadTuning(Vehicle& vehicle) {
  if (!vehicle.wheels.grounded || !surfaceIs(vehicle.wheels.roadDescriptor, u"점프")) return;  // "점프"
  vehicle.runtime.liveForwardAccel = f32(6000);
  vehicle.runtime.liveDragFactor = f32(0.5);
}

void requestResetRoad(Vehicle& vehicle) {
  if (surfaceIs(vehicle.wheels.roadDescriptor, u"리셋")) vehicle.runtime.railResetRequest = true;  // "리셋"
}

// ---------------------------------------------------------------- surface-forces.ts

static const double WHEEL_OFFSETS[4][2] = { { 1, 1 }, { -1, 1 }, { 1, -1 }, { -1, -1 } };

void applySuspensionForce(Vehicle& vehicle, double seconds, Vec3& force, Vec3& torque) {
  const double spring = vehicle.runtime.suspensionSpring;
  const double positiveDamping = vehicle.runtime.suspensionPositiveDamping;
  const double negativeDamping = vehicle.runtime.suspensionNegativeDamping;
  if (!defined(spring) || !defined(positiveDamping) || !defined(negativeDamping))
    fail("suspension coefficients are missing");

  Scratch& scratch = vehicle.scratch;
  Vec3& worldForce = scratch.v0;
  Vec3& worldTorque = scratch.v1;
  Vec3& worldUp = scratch.v2;
  worldForce.x = force.x;
  worldForce.y = f32(-force.z);
  worldForce.z = force.y;
  worldTorque.x = torque.x;
  worldTorque.y = f32(-torque.z);
  worldTorque.z = torque.y;
  worldUp.x = vehicle.body.up.x;
  worldUp.y = f32(-vehicle.body.up.z);
  worldUp.z = vehicle.body.up.y;

  Vec3& normal = scratch.v3;
  Vec3& projectedForce = scratch.v4;
  Vec3& wheelOffset = scratch.v5;
  Vec3& wheelForce = scratch.v6;
  Vec3& torqueContribution = scratch.v7;
  for (int wheel = 0; wheel < 4; wheel += 1) {
    double springForce = f32(0);
    if (vehicle.wheels.hit[wheel]) {
      const double compressionDelta = vehicle.wheels.compressionDelta[wheel];
      const double damping = compressionDelta > 0 ? positiveDamping : negativeDamping;
      springForce = f32(f32(spring * vehicle.wheels.compression[wheel]) + f32(f32(compressionDelta / seconds) * damping));
    }
    double verticalForce = f32(0);
    if (springForce > 0) {
      const Vec3& wheelNormal = vehicle.wheels.normals[wheel];
      normal.x = wheelNormal.x;
      normal.y = f32(-wheelNormal.z);
      normal.z = wheelNormal.y;
      verticalForce = f32(dotXyz(normal, worldUp) * springForce);
    }
    setScaled(projectedForce, worldUp, verticalForce);
    addTo(worldForce, projectedForce);
    const double side = WHEEL_OFFSETS[wheel][0], front = WHEEL_OFFSETS[wheel][1];
    wheelOffset.x = f32(vehicle.rawHalfWidth * side);
    wheelOffset.y = f32(f32(-vehicle.rawHalfLength) * front);
    wheelOffset.z = f32(0);
    wheelForce.x = f32(0);
    wheelForce.y = f32(0);
    wheelForce.z = verticalForce;
    torqueContribution = crossed(wheelOffset, wheelForce);
    const double leverage = f32(0.10000000149011612);
    torqueContribution.x = f32(torqueContribution.x * leverage);
    torqueContribution.y = f32(torqueContribution.y * leverage);
    torqueContribution.z = f32(torqueContribution.z * leverage);
    addTo(worldTorque, torqueContribution);
  }
  const Vec3& gravity = vehicle.runtime.gravity;
  wheelForce.x = gravity.x;
  wheelForce.y = f32(-gravity.z);
  wheelForce.z = gravity.y;
  setScaled(torqueContribution, wheelForce, f32(vehicle.tuning.mass));
  addTo(worldForce, torqueContribution);
  force.x = worldForce.x;
  force.y = worldForce.z;
  force.z = f32(-worldForce.y);
  torque.x = worldTorque.x;
  torque.y = worldTorque.z;
  torque.z = f32(-worldTorque.y);
}

void applyAirborneForces(Vehicle& vehicle, Vec3& force, Vec3& torque) {
  const double mass = f32(vehicle.tuning.mass);
  const Runtime& runtime = vehicle.runtime;
  {
    const double gravityForce = f32(runtime.gravity.x * mass);
    force.x = f32(force.x + f32(gravityForce / runtime.gravityDivisor));
  }
  {
    const double gravityForce = f32(runtime.gravity.y * mass);
    force.y = f32(force.y + f32(gravityForce / runtime.gravityDivisor));
  }
  {
    const double gravityForce = f32(runtime.gravity.z * mass);
    force.z = f32(force.z + f32(gravityForce / runtime.gravityDivisor));
  }
  setScaled(vehicle.scratch.v0, vehicle.body.angularVelocity, f32(30));
  subFrom(torque, vehicle.scratch.v0);
  // Native TW 1.3570 0xa26d71 also recovers orientation in return mode 4.
  if (!runtime.freeOrientationLatch && runtime.motionMode != 4 && runtime.motionMode != 6) return;

  const double upY = f32(vehicle.body.up.y);
  if (upY < f32(0.5)) {
    const double correction = f32(f32(f32(1) - upY) * (vehicle.body.right.y > 0 ? f32(90) : f32(-90)));
    torque.z = f32(torque.z - correction);
  }
  const double forwardY = f32(vehicle.body.forward.y);
  if (forwardY > f32(0.5)) torque.x = f32(torque.x + f32(f32(forwardY + f32(1)) * f32(90)));
  else if (forwardY < f32(-0.5)) torque.x = f32(torque.x - f32(f32(f32(1) - forwardY) * f32(90)));
}

// ---------------------------------------------------------------- continuous-motion.ts

static void normalizeInto(Vec3& target, const Vec3& source) {
  const double magnitude = roadLength(source);
  if (magnitude > 0) {
    const double x = f32(source.x / magnitude), y = f32(source.y / magnitude), z = f32(source.z / magnitude);
    target.x = x; target.y = y; target.z = z;
  } else {
    target.x = 1; target.y = 1; target.z = 1;
  }
}

// Road-space vectors use (x, -z, y) before taking a cross product.
static void crossRoadSpace(Vec3& target, const Vec3& left, const Vec3& right) {
  const double leftVertical = f32(-left.z);
  const double rightVertical = f32(-right.z);
  const double x = f32(f32(leftVertical * right.y) - f32(left.y * rightVertical));
  const double vertical = f32(f32(left.y * right.x) - f32(left.x * right.y));
  const double y = f32(f32(left.x * rightVertical) - f32(leftVertical * right.x));
  target.x = x; target.y = y; target.z = f32(-vertical);
}

static bool transformAnimationSlot(double slot) { return slot == 2 || slot == 4 || slot == 5 || slot == 6; }

void applyLongitudinalForce(Vehicle& vehicle, double seconds, const DrivingInput& input, Vec3& force) {
  Body& body = vehicle.body;
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  Scratch& scratch = vehicle.scratch;
  const double forwardSpeed = runtime.localForwardSpeed;
  const double rightSpeed = runtime.localRightSpeed;
  Vec3& forwardAxis = scratch.v0;
  if (runtime.hwContact && !vehicle.wheels.grounded) setScaled(forwardAxis, runtime.specialNormal, f32(-10));
  else crossRoadSpace(forwardAxis, body.right, vehicle.wheels.averageNormal);
  const bool controlsLocked = runtime.raceMotionLocked || runtime.pressProtected1C0;
  const double giantBonus = vehicle.giant ? vehicle.giant->forceBonus() : 0;

  if (input.forward > 0 && !controlsLocked) {
    double driveForce = f32(f32(runtime.liveForwardAccel + giantBonus) * f32(runtime.driveScale));
    if (runtime.physicsState == 1)
      driveForce = f32(vehicle.itemMode && defined(tuning.startForwardAccelItem)
        ? tuning.startForwardAccelItem : tuning.startForwardAccelSpeed);
    double boosterFactor = f32(1);
    if (runtime.physicsState >= 1 && runtime.physicsState <= 11) {
      const bool transformAnimation = runtime.physicsState != 2 && transformAnimationSlot(runtime.animationSlot);
      boosterFactor = truthy(tuning.useTransformBooster) && transformAnimation
        ? f32(tuning.transAccelFactor) : f32(vehicleBoostAccelFactor(vehicle));
    }
    if (runtime.physicsState == 2 && !vehicle.gripRace) boosterFactor = f32(boosterFactor * f32(tuning.driftBoostMulAccelFactor));
    boosterFactor = f32(boosterFactor * f32(runtime.draftAccelerationScale));
    if (runtime.physicsState == 10) boosterFactor = f32(boosterFactor * f32(tuning.dualMulAccelFactor));
    if (runtime.instantAccelerationActive) {
      double instantFactor = f32(tuning.instAccelFactor);
      if (f32(tuning.wallCollGaugeMinVelBound) > runtime.cachedDisplaySpeedKmh) instantFactor = f32(instantFactor * f32(2));
      boosterFactor = f32(boosterFactor * instantFactor);
    }
    if (runtime.oneSubstepDrift) driveForce = f32(tuning.driftEscapeForce);
    Vec3& driveVector = scratch.v1;
    setScaled(driveVector, forwardAxis, driveForce);
    scaleBy(driveVector, input.forward);
    scaleBy(driveVector, boosterFactor);
    addTo(force, driveVector);
    if (forwardSpeed < 0) {
      const double recoverySpeed = runtime.activeDrift || runtime.oneSubstepDrift
        ? runtime.bodySpeed : js::min(f32(5), runtime.bodySpeed);
      setScaled(driveVector, body.forward, recoverySpeed);
      scaleBy(driveVector, runtime.massGravityForce);
      addTo(force, driveVector);
    }
    runtime.reverseAccumulator = 0;
    return;
  }

  bool braking = controlsLocked;
  if (input.reverse > 0 || controlsLocked) {
    braking = true;
    if (forwardSpeed < 0.5) {
      runtime.reverseAccumulator = f32(runtime.reverseAccumulator + seconds);
      if (forwardSpeed < -0.5) runtime.reverseAccumulator = 1;
      if (runtime.reverseAccumulator > 0.2 && !controlsLocked) {
        Vec3& reverseVector = scratch.v1;
        setScaled(reverseVector, forwardAxis, f32(-f32(f32(tuning.backwardAccel + giantBonus) * f32(runtime.driveScale))));
        scaleBy(reverseVector, input.reverse);
        addTo(force, reverseVector);
        braking = false;
      }
      const bool reverseReady = runtime.reverseAccumulator > 0.2;
      if (braking && ((!reverseReady && js::abs(rightSpeed) < 0.2) ||
        (reverseReady && controlsLocked && forwardSpeed >= -0.5))) {
        clearVector(body.linearVelocity);
        braking = false;
      }
    }
  } else if (forwardSpeed >= -0.5 && forwardSpeed <= 0.5) {
    runtime.reverseAccumulator = f32(runtime.reverseAccumulator + seconds);
  }
  if (!braking) return;

  Vec3& travelDirection = scratch.v2;
  normalizeInto(travelDirection, body.linearVelocity);
  setScaled(scratch.v3, body.up, roadDot(travelDirection, body.up));
  subFrom(travelDirection, scratch.v3);
  const double brakeForce = roadDot(travelDirection, forwardAxis) > f32(0.800000011920929)
    ? f32(tuning.gripBrake) : f32(tuning.slipBrake);
  setScaled(scratch.v3, travelDirection, brakeForce);
  subFrom(force, scratch.v3);
}

void applyVelocityDrag(Vehicle& vehicle, Vec3& force, Vec3& torque, bool full3DRail) {
  Body& body = vehicle.body;
  const Runtime& runtime = vehicle.runtime;
  Scratch& scratch = vehicle.scratch;
  const double airFriction = f32(vehicle.tuning.airFriction);
  Vec3& linearDrag = scratch.v0;
  Vec3& angularDrag = scratch.v1;
  Vec3& scaledVector = scratch.v2;
  clearVector(linearDrag);
  clearVector(angularDrag);
  setScaled(scaledVector, body.linearVelocity, airFriction);
  subFrom(linearDrag, scaledVector);
  setScaled(scaledVector, body.angularVelocity, airFriction);
  subFrom(angularDrag, scaledVector);
  if (full3DRail || vehicle.wheels.grounded) {
    const RoadDesc* descriptor = vehicle.wheels.roadDescriptor;
    static const std::u16string empty;
    const std::u16string& surface = descriptor ? descriptor->surfaceOrEmpty() : empty;
    const double roadFactor = surface.length() == 5 && surface[0] == u'D' && surface[1] == u'F' && surface[3] == u'.'
      ? f32(f32(static_cast<double>(surface[2]) - 48) + f32(f32(static_cast<double>(surface[4]) - 48) * f32(0.1)))
      : f32(1);
    setScaled(scaledVector, body.linearVelocity, roadLength(body.linearVelocity));
    scaleBy(scaledVector, f32(runtime.liveDragFactor));
    scaleBy(scaledVector, f32(runtime.dragScale));
    scaleBy(scaledVector, f32(runtime.catchupDragScale));
    scaleBy(scaledVector, roadFactor);
    subFrom(linearDrag, scaledVector);
  }
  addTo(force, linearDrag);
  addTo(torque, angularDrag);
}

void integrateVehicleVelocity(Vehicle& vehicle, double seconds, Vec3& force, Vec3& torque, const Vec3& extraForce) {
  Body& body = vehicle.body;
  Scratch& scratch = vehicle.scratch;
  addTo(force, extraForce);
  if (!(js::isFinite(force.x) && js::isFinite(force.y) && js::isFinite(force.z))) clearVector(body.linearVelocity);
  const double mass = f32(vehicle.tuning.mass);
  body.linearVelocity.x = f32(body.linearVelocity.x + f32(f32(force.x / mass) * seconds));
  body.linearVelocity.y = f32(body.linearVelocity.y + f32(f32(force.y / mass) * seconds));
  body.linearVelocity.z = f32(body.linearVelocity.z + f32(f32(force.z / mass) * seconds));
  const double inverseInertia = f32(f32(12) / mass);
  Vec3& inertiaVelocity = scratch.v0;
  Vec3& gyroscopicTorque = scratch.v1;
  Vec3& angularChange = scratch.v2;
  // This mirrors the release's diagonal inertia matrix multiplication.
  inertiaVelocity.x = f32(f32(f32(inverseInertia * body.angularVelocity.x) + f32(0 * body.angularVelocity.y)) + f32(0 * body.angularVelocity.z));
  inertiaVelocity.y = f32(f32(f32(0 * body.angularVelocity.x) + f32(inverseInertia * body.angularVelocity.y)) + f32(0 * body.angularVelocity.z));
  inertiaVelocity.z = f32(f32(f32(0 * body.angularVelocity.x) + f32(0 * body.angularVelocity.y)) + f32(inverseInertia * body.angularVelocity.z));
  gyroscopicTorque = crossed(body.angularVelocity, inertiaVelocity);
  angularChange.x = f32(torque.x - gyroscopicTorque.x);
  angularChange.y = f32(torque.y - gyroscopicTorque.y);
  angularChange.z = f32(torque.z - gyroscopicTorque.z);
  // The released helper scales an aliased input and output in place.
  const double deltaX = f32(f32(f32(inverseInertia * angularChange.x) + f32(0 * angularChange.y)) + f32(0 * angularChange.z));
  const double deltaY = f32(f32(f32(0 * angularChange.x) + f32(inverseInertia * angularChange.y)) + f32(0 * angularChange.z));
  const double deltaZ = f32(f32(f32(0 * angularChange.x) + f32(0 * angularChange.y)) + f32(inverseInertia * angularChange.z));
  angularChange.x = deltaX;
  angularChange.y = deltaY;
  angularChange.z = deltaZ;
  scaleBy(angularChange, seconds);
  addTo(body.angularVelocity, angularChange);
}

}  // namespace kart
