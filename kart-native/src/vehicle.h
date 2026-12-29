// The kart: its data and the functions of client/src/driving/*.ts, ported one for one.
//
// Rules of the port, so that every result has the bits the JS engine produces:
//  - every JS number is a double; Math.fround(x) is f32(x), written exactly where the TypeScript has it;
//  - operations stay in the order of the TypeScript source (the build forbids contraction and fast-math);
//  - a function keeps the name of the TypeScript export it mirrors, and the file comment names its source.
// LTE has no code here: the TypeScript branches that test `lteMotion` are the "absent" case. An item race (`itemMode`),
// a grip race (`gripRace`), a giant race (`giant`) and what only a multiplayer race does to a kart are here; a solo race
// leaves them false and null, and then every branch is the one it had before.
#pragma once

#include "jsmath.h"

#include <string>
#include <vector>

namespace kart {

using js::f32;

struct Vec3 { double x = 0, y = 0, z = 0; };
struct Mat3 { Vec3 r[3]; };

inline Vec3 vec(double x = 0, double y = 0, double z = 0) { Vec3 v; v.x = x; v.y = y; v.z = z; return v; }
inline void clearVector(Vec3& v) { v.x = 0; v.y = 0; v.z = 0; }
inline void setScaled(Vec3& target, const Vec3& source, double scalar) {
  const double x = f32(source.x * scalar), y = f32(source.y * scalar), z = f32(source.z * scalar);
  target.x = x; target.y = y; target.z = z;
}
inline void scaleBy(Vec3& v, double scalar) { v.x = f32(v.x * scalar); v.y = f32(v.y * scalar); v.z = f32(v.z * scalar); }
inline void addTo(Vec3& target, const Vec3& source) {
  target.x = f32(target.x + source.x); target.y = f32(target.y + source.y); target.z = f32(target.z + source.z);
}
inline void subFrom(Vec3& target, const Vec3& source) {
  target.x = f32(target.x - source.x); target.y = f32(target.y - source.y); target.z = f32(target.z - source.z);
}
inline Vec3 scaled(const Vec3& v, double factor) { return vec(f32(v.x * factor), f32(v.y * factor), f32(v.z * factor)); }
inline Vec3 subtracted(const Vec3& a, const Vec3& b) { return vec(f32(a.x - b.x), f32(a.y - b.y), f32(a.z - b.z)); }
/** The released dot product: x, then z, then y, rounded after each operation. */
inline double roadDot(const Vec3& a, const Vec3& b) {
  return f32(f32(f32(a.x * b.x) + f32(a.z * b.z)) + f32(a.y * b.y));
}
inline double roadLength(const Vec3& v) { return f32(js::sqrt(roadDot(v, v))); }
/** The x, y, z order used by the suspension stage. */
inline double dotXyz(const Vec3& a, const Vec3& b) {
  return f32(f32(f32(a.x * b.x) + f32(a.y * b.y)) + f32(a.z * b.z));
}
inline Vec3 crossed(const Vec3& a, const Vec3& b) {
  return vec(f32(f32(a.y * b.z) - f32(a.z * b.y)), f32(f32(a.z * b.x) - f32(a.x * b.z)), f32(f32(a.x * b.y) - f32(a.y * b.x)));
}

/** What the physics reads of a track road descriptor: the `surface` and `rail` attributes of its road node. */
struct RoadDesc {
  int id = -1;
  bool hasSurface = false;
  std::u16string surface;
  bool hasRail = false;
  std::u16string rail;
  bool surfaceIs(const char16_t* text) const { return hasSurface && surface == text; }
  /** `surface ?? ""` */
  const std::u16string& surfaceOrEmpty() const { static const std::u16string empty; return hasSurface ? surface : empty; }
  /** A rail attribute that JavaScript treats as true (not empty). */
  bool railTruthy() const { return hasRail && !rail.empty(); }
};
inline bool surfaceIs(const RoadDesc* d, const char16_t* text) { return d && d->surfaceIs(text); }

struct RayHit {
  Vec3 point, normal;
  double fraction = 0;
  const RoadDesc* roadDescriptor = nullptr;
  Vec3 auxiliaryDirection, surfaceVelocity;
  bool obstacleSource = false;
};
struct ObbBox { Vec3 center; Vec3 axes[3]; double halfExtents[3] = { 0, 0, 0 }; };
struct ObstacleHit { Vec3 normal, motion; double velFactor = 0; int pressMode = 0; /* 0 none, 1 hard-stop, 2 directional */ };
struct RouteSample { bool sampled = false; Vec3 point, direction, up; const std::u16string* surface = nullptr; };
struct RailConfig { double minVelocity = 0, maxVelocity = 0, accelFactor = 0, resistFactor = 0, gravityFactor = 0; };

/** The DrivingInputSnapshot the physics reads. */
struct DrivingInput {
  double forward = 0, reverse = 0, steer = 0, rawSteer = 0;
  bool steeringInverted = false, rawDriftHeld = false, derivedDriftHeld = false;
  double actionMarkerWord = 0;
  bool repeatedCountersteer = false;
};

// The 90 runtime numbers of driving/initial-state.ts, in index order.
#define KART_RUNTIME_NUMBERS(X) \
  X(triggerTimer) X(driftGaugeElapsed) X(pendingGauge) X(committedGauge) X(teamGaugeValue) X(teamGaugeTickMs) \
  X(teamGaugeCharge) X(instantGauge) X(instantWallPreSpeedKmh) X(instantWallCollisionAnchorMs) \
  X(instantWallCooldownAnchorMs) X(resetRefillInitial) X(resetRefillRemaining) X(resetRefillAnchorMs) \
  X(wallCollisionPreSpeedKmh) X(wallCollisionAnchorMs) X(resultCrashAnchorMs) X(resultCrashCount) \
  X(resultBoosterCount) X(currentUpdateMs) X(currentReverseSnapshot) X(lastCommittedPending) \
  X(reverseAccumulator) X(steeringEnvelope) X(steeringAngle) X(tireTransient) X(motorcycleDriftTimestampMs) \
  X(motorcycleTransientTorque) X(triggerRawSteer) X(roadTransient) X(driftDecay) X(tireEnvelope) \
  X(tireEnvelopeRate) X(driftLifecycleB44) X(driftLifecycleB50) X(physicsState) X(stateRemainingMs) \
  X(dualBoosterMode) X(dualBoosterState) X(driveScale) X(liveForwardAccel) X(liveDragFactor) \
  X(steeringExponentialScale) X(dragScale) X(gravityDivisor) X(gravityAnchorMs) X(chargerBoosterUses) \
  X(chargerActivations) X(chargerPendingUses) X(chargerExpiryMs) X(animationSlot) X(teamSlotWindowEndMs) \
  X(localForwardSpeed) X(localRightSpeed) X(localUpSpeed) X(bodySpeed) X(massGravityForce) \
  X(cachedDisplaySpeedKmh) X(landingShockAudioStrength) X(collisionMotionStrength) X(collisionAudioStrength) \
  X(steeringCollisionAudioGain) X(roadCooldown) X(motionMode) X(railCaptureTimeout) X(railCaptureDelay) \
  X(railEntryTimerA) X(railEntryTimerB) X(railReturnTimer) X(railBadGeometryTimer) X(railScalar0) \
  X(railScalar1) X(railScalar2) X(railEntryMarker) X(obstacleSuppressionRemainingMs) X(pressState) \
  X(automaticResetLowCollisionTime) X(automaticResetHighCollisionTime) X(automaticResetObstacleTime) \
  X(collisionResponseMagnitudeB6C) X(eventScaleAnchorMs) X(eventScaleDurationMs) X(eventScaleMode) \
  X(teamGaugeSettledAtMs) X(dualReadyRemainingMs) X(speedSlotReorderedAtMs) X(catchupDragScale) \
  X(catchupSteeringScale) X(draftAccelerationScale) X(chargerDurationScale)

// The 34 runtime flags, in index order.
#define KART_RUNTIME_FLAGS(X) \
  X(activeDrift) X(triggerPhase) X(oneSubstepDrift) X(delayedDriftRequest) X(driftGaugeWindow) \
  X(teamGaugeFullPending) X(instantAccelerationActive) X(tachometerIncGauge) X(tachometerGaugePreserveMarker) \
  X(driftTailLatch) X(forwardOneShot) X(dualBoosterTeam) X(raceMotionLocked) X(driveSteeringSuppressed) \
  X(fullPhysicsBypass) X(interactionActive) X(chargerEnabled) X(chargerActive) X(mrContact) X(hwContact) \
  X(contactWorking) X(contactRisingEdge) X(landingMotionTrigger) X(shockWaveRequest) X(freeOrientationLatch) \
  X(collisionMotionHit) X(strongLateralCollision) X(railResetRequest) X(obstacleSuppressionLatch) \
  X(pressProtected1C0) X(automaticResetRequest) X(visualScaleRestorePending) X(speedSlotReorderedEdge) \
  X(dualActiveSpeedLocked)

// Every tuning field the driving code reads. A field the kart does not have is NaN ("undefined").
#define KART_TUNING_FIELDS(X) \
  X(airFriction) X(animalBoosterTime) X(autoChargeLowSpeed) X(backwardAccel) X(boostAccelFactor) \
  X(boostAccelFactorOnlyItem) X(chargeBoostBySpeed) X(chargeBoostBySpeedAdded) X(chargeInstAccelGaugeByBoost) \
  X(chargeInstAccelGaugeByBoostAdded) X(chargeInstAccelGaugeByGrip) X(chargeInstAccelGaugeByWall) \
  X(chargeInstAccelGaugeByWallAdded) X(chargerEnabled) X(chargerSystemBoosterUseCount) X(chargerSystemUseTime) \
  X(cornerDrawFactor) X(dragFactor) X(draftMulAccelFactor) X(draftTick) X(driftBoostMulAccelFactor) \
  X(driftBoostTick) X(driftEscapeForce) X(driftGaguePreservePercent) X(driftGaugeFactor) X(driftGaugeReset) \
  X(driftLeanFactor) X(driftMaxGauge) X(driftSlipFactor) X(driftTrigFactor) X(driftTrigTime) \
  X(dualBoosterEnabled) X(dualBoosterTickMax) X(dualBoosterTickMin) X(dualMulAccelFactor) X(dualTransLowSpeed) \
  X(forwardAccel) X(frontGripFactor) X(gripBrake) X(instAccelFactor) X(instAccelGaugeCooldownTime) \
  X(instAccelGaugeLength) X(instAccelGaugeMinUsable) X(instAccelGaugeMinVelBound) X(instAccelGaugeMinVelLoss) \
  X(itemBoosterTime) X(itemSlotCapacity) X(mass) X(maxSteerDeg) X(motorcycleType) X(normalBoosterTime) \
  X(rearGripFactor) X(slipBrake) X(speedSlotCapacity) X(startBoosterTimeItem) X(startBoosterTimeSpeed) \
  X(startForwardAccelItem) X(startForwardAccelSpeed) X(steerConstraint) X(steerLeanFactor) X(superBoosterTime) \
  X(suspensionNegativeDamping) X(suspensionPositiveDamping) X(suspensionSpring) X(teamBoosterTime) \
  X(transAccelFactor) X(useExtendedAfterBooster) X(useExtendedAfterBoosterMore) X(useTransformBooster) \
  X(wallCollGaugeCooldownTime) X(wallCollGaugeMaxVelLoss) X(wallCollGaugeMinVelBound) \
  X(wallCollGaugeMinVelLoss) X(wheelPosition)

struct Tuning {
#define X(name) double name = std::nan("");
  KART_TUNING_FIELDS(X)
#undef X
};
/** JavaScript truthiness of a number or boolean field. */
inline bool truthy(double value) { return value != 0 && !js::isNaN(value); }
inline bool defined(double value) { return !js::isNaN(value); }

struct AnimationInput { double physicsState = 0, displaySpeedKmh = 0, dualMode = 0, dualBoosterState = 0, dualReadyRemainingMs = 0; };

constexpr int kMaxSpeedSlots = 8;
constexpr int kMaxTeamGaugeQueue = 64;

struct Runtime {
#define X(name) double name = 0;
  KART_RUNTIME_NUMBERS(X)
#undef X
#define X(name) bool name = false;
  KART_RUNTIME_FLAGS(X)
#undef X
  double teamGaugeQueue[kMaxTeamGaugeQueue];
  int teamGaugeQueueLength = 0;
  bool hasTachometerNormalBoosterDuration = false;
  double tachometerNormalBoosterDuration = 0;
  /** Not the web's: how often the gauge filled a booster, a collision kept the drift charge and a normal booster began,
      for the drawn gauges, which cannot see a one-tick edge. No physics reads them. */
  double gaugeFullSequence = 0, gaugePreserveSequence = 0, normalBoosterSequence = 0;
  double gaugePreservedAt = -1;
  /** NaN while undefined. */
  double suspensionSpring = std::nan(""), suspensionPositiveDamping = std::nan(""), suspensionNegativeDamping = std::nan("");
  bool hasAnimationInput = false;
  AnimationInput animationInput;
  double speedSlots[kMaxSpeedSlots];
  bool speedSlotDisabled[kMaxSpeedSlots];
  int speedSlotCount = 0;
  bool hasRailConfig = false;
  RailConfig railConfig;
  Vec3 gravity, specialNormal, railPoint;
  bool hasRailFrame = false;
  Mat3 railFrame;
  Mat3 railRelativeOrientation;
  Vec3 stagedExternalForce, stagedExternalTorque, integrationExtraForce;
  Vec3 visualScaleA;
  bool hasVisualScaleTransitionAnchorMs = false;
  double visualScaleTransitionAnchorMs = 0;
  Vec3 eventScalePrimary, eventScaleSecondary, eventScaleTarget, eventScaleStart;
  bool automaticResetInteractionActive = true;
  bool railDriftBoostPending = false;

  double* numbers() { return &triggerTimer; }
  const double* numbers() const { return &triggerTimer; }
  bool* flags() { return &activeDrift; }
  const bool* flags() const { return &activeDrift; }
};
constexpr int kRuntimeNumbers = 90, kRuntimeFlags = 34;

struct Body {
  Vec3 position, linearVelocity, angularVelocity;
  Vec3 right = vec(1, 0, 0), forward = vec(0, 0, 1), up = vec(0, 1, 0);
};

struct Wheels {
  bool hit[4] = { false, false, false, false };
  Vec3 normals[4];
  double compression[4] = { 0.5, 0.5, 0.5, 0.5 };
  double compressionDelta[4] = { 0, 0, 0, 0 };
  Vec3 averageNormal, surfaceVelocity;
  const RoadDesc* roadDescriptor = nullptr;
  const RoadDesc* railContactDescriptor = nullptr;
  Vec3 auxiliaryDirection = vec(0, 1, 0);
  bool grounded = false, obstacleRayHit = false;
};

struct State {
  double x = 0, y = 0, z = 0, vx = 0, vy = 0, vz = 0, heading = 0, yawRate = 0;
  Vec3 right = vec(1, 0, 0), forward = vec(0, 0, 1), up = vec(0, 1, 0), visualScale = vec(1, 1, 1);
  double motorcyclePresentation = 0;
  double wheelCompression[4] = { 0.5, 0.5, 0.5, 0.5 };
  double steering = 0;
  bool drifting = false;
  double driftDirection = 0, driftTime = 0, driftEnergy = 0, boostGauge = 0, nitro = 0, boostTime = 0;
  double trackProgress = 0, slipAngle = 0, forwardSpeed = 0, lateralSpeed = 0;
};

struct PrimaryResult { bool responseHit = false, lowHit = false; };

struct Scratch {
  Vec3 force, torque;
  Vec3 v0, v1, v2, v3, v4, v5, v6, v7, v8, v9, v10, v11;
  double oldCompression[4] = { 0, 0, 0, 0 };
  ObbBox obb;
  PrimaryResult primaryResult;
};

struct ClockSlices { double nowMs = 0, elapsedMs = 0; int count = 0; const double* slicesMs = nullptr; };

/** vehicle/frame-clock.ts */
struct FrameClock {
  double lastMs = 0;
  double rhythmAccumulator = 0;
  bool rhythmEnabled = false, rhythmTick = true;
  bool hasPendingRhythmPreviousMs = false;
  double pendingRhythmPreviousMs = 0;
  double slices[256];

  ClockSlices advance(double inputMs);
  void synchronize(double inputMs, bool preserveRhythm = false);
  void reset(bool preserveRhythm = false);
};

struct Track;
class ItemEffects;
class GiantKart;

struct Vehicle {
  bool externalTeamGauge = false, checkClientFramerate = false;
  /** Item race (item_effects.h); the effects, also those of a track's traps, belong to the race (LocalRace). */
  bool itemMode = false;
  ItemEffects* itemEffects = nullptr;
  /** `speedRaceMode.kind === "grip"`: no drifting. */
  bool gripRace = false;
  /** giant.h; belongs to the race. */
  GiantKart* giant = nullptr;
  State state;
  Body body;
  Tuning tuning;
  /** collisionShape.rawHalfWidth / rawHalfLength; its scaleX, scaleY and rawHeight are runtime.eventScalePrimary. */
  double rawHalfWidth = 0, rawHalfLength = 0;
  /** city/city-vehicle-scale.ts: the size of every kart in 卡丁城, over whatever the runtime's is. */
  double shapeScale = 1;
  bool teamBooster = false, teamBoosterDirect = false;
  Wheels wheels;
  FrameClock clock;
  bool dualBoostAuto = true, dualBoostAutoArm = true, nitroSeamlessRequest = false;
  Runtime runtime;
  Scratch scratch;
  bool giantObstacleLowHit = false;

  double scaleX() const { return shaped(runtime.eventScalePrimary.x); }
  double scaleY() const { return shaped(runtime.eventScalePrimary.y); }
  double rawHeight() const { return shaped(runtime.eventScalePrimary.z); }
  double shaped(double scale) const { return shapeScale == 1 ? scale : f32(scale * shapeScale); }
};

/** `boostAccelFactor`, or in an item race the factor of the item boosters when the kart has one. */
inline double vehicleBoostAccelFactor(const Vehicle& vehicle) {
  return vehicle.itemMode && defined(vehicle.tuning.boostAccelFactorOnlyItem)
    ? vehicle.tuning.boostAccelFactorOnlyItem : vehicle.tuning.boostAccelFactor;
}

/** What a multiplayer race adds to the construction of a kart; a solo race passes nothing. */
struct VehicleRace {
  bool itemMode = false, externalTeamGauge = false, checkClientFramerate = false;
  /** The web gives a speed race this object only on tracks with water mines or springs; unused it changes nothing. */
  ItemEffects* itemEffects = nullptr;
  bool gripRace = false;
  GiantKart* giant = nullptr;
};

/** The command effects of input/driving-input.ts. */
enum class Command {
  ForwardDown, ForwardUp, ReverseDown, ReverseUp, DriftStart, DriftStop, UseItemOrBooster, ReorderItems, Reset,
  InstantAcceleration, UnsupportedAction,
};

// ---- construction (driving/construct-vehicle.ts, initial-state.ts) ----
/** `new AL(tuning, dimensions, teamBooster, teamBoosterDirect)` */
void initializeVehicle(Vehicle& vehicle, const Tuning& tuning, double rawHalfWidth, double rawHalfLength,
  double scaleX, double scaleY, double rawHeight, bool teamBooster, bool teamBoosterDirect,
  const VehicleRace& race = VehicleRace());
Runtime createVehicleRuntime(const Tuning& tuning, bool itemMode = false);

// ---- frame and substep (frame-update.ts, frame-pipeline.ts) ----
ClockSlices advanceVehicleFrame(Vehicle& vehicle, double elapsedMilliseconds, const DrivingInput& input, Track& track);
void advancePhysicsSubstep(Vehicle& vehicle, double seconds, const DrivingInput& input, Track& track);

// ---- motion-state.ts ----
void beginRoadAction(Vehicle& vehicle, double physicsState, double milliseconds);
void advanceStateTimerSeconds(Vehicle& vehicle, double seconds);
void advanceStateTimerMilliseconds(Vehicle& vehicle, double milliseconds);
void accumulateSpeedCharge(Vehicle& vehicle, double seconds, bool full3DRail);

// ---- drift-gauge.ts ----
void accumulateDriftCharge(Vehicle& vehicle, double seconds, bool full3DRail);
void commitDriftCharge(Vehicle& vehicle);
void updateDriftWindows(Vehicle& vehicle, double seconds);
void preserveDriftChargeAfterCollision(Vehicle& vehicle, bool chargerCollision);

// ---- contact-preparation.ts ----
void rebuildVehicleBodyState(Vehicle& vehicle, Vec3& force, Vec3& torque);
void applyBoosterChargeRoad(Vehicle& vehicle);
void updateSpeedChargeEligibility(Vehicle& vehicle, bool full3DRail);
void applyJumpRoadTuning(Vehicle& vehicle);
void requestResetRoad(Vehicle& vehicle);

// ---- surface-forces.ts ----
void applySuspensionForce(Vehicle& vehicle, double seconds, Vec3& force, Vec3& torque);
void applyAirborneForces(Vehicle& vehicle, Vec3& force, Vec3& torque);

// ---- continuous-motion.ts ----
void applyLongitudinalForce(Vehicle& vehicle, double seconds, const DrivingInput& input, Vec3& force);
void applyVelocityDrag(Vehicle& vehicle, Vec3& force, Vec3& torque, bool full3DRail);
void integrateVehicleVelocity(Vehicle& vehicle, double seconds, Vec3& force, Vec3& torque, const Vec3& extraForce);

// ---- steering-tires.ts, road-consumers.ts, slip-alignment.ts ----
void applySteeringTireForces(Vehicle& vehicle, double seconds, const DrivingInput& input, Vec3& force, Vec3& torque);
void applyRoadSurfaceConsumers(Vehicle& vehicle, double seconds, Vec3& force);
void applySlipSurfaceAlignment(Vehicle& vehicle);

// ---- orientation-math.ts, orientation-integration.ts ----
Mat3 bodyBasisMatrix(const Body& body);
void setBodyBasis(Body& body, const Mat3& matrix);
Vec3 angularVelocityInRouteBasis(const Vec3& velocity);
Mat3 transposeMatrix(const Mat3& matrix);
Mat3 multiplyMatrices(const Mat3& left, const Mat3& right);
Mat3 relaxMatrixTowardIdentity(const Mat3& matrix, double proportion);
Mat3 integrateOrientation(const Mat3& matrix, const Vec3& angularVelocity, double seconds);
void integrateVehicleRailOrientation(Vehicle& vehicle, double seconds);
void integrateVehicleRoadOrientation(Vehicle& vehicle, double seconds);

// ---- wheel-probe.ts, wheel-recovery.ts, special-road.ts ----
void probeVehicleWheels(Vehicle& vehicle, Track& track, bool roadOnly);
void recoverUnconfirmedWheelContacts(Vehicle& vehicle, Track& track);
void scanSpecialRoadSurfaces(Vehicle& vehicle, Track& track);
bool scanSpecialRoadStrip(Vehicle& vehicle, Track& track, bool magnet, double rayLength);

// ---- collision-geometry.ts ----
bool triangleIntersectsOrientedBox(const Vec3& a, const Vec3& b, const Vec3& c, const ObbBox& box);
void orientedBoxBounds(const ObbBox& box, double* bounds);

// ---- track-collision.ts, collision-events.ts, automatic-reset.ts ----
PrimaryResult resolveVehicleTrackCollision(Vehicle& vehicle, Track& track, const DrivingInput& input);
bool resolveVehicleObstacleCollisions(Vehicle& vehicle, Track& track);
void applyHighContactAngularResponse(Vehicle& vehicle, const Vec3& normal);
void applyWallContactAngularResponse(Vehicle& vehicle, const Vec3& normal);
void countVehicleResultCrash(Vehicle& vehicle);
void resolveVehicleTrackEvents(Vehicle& vehicle, Track& track);
ObbBox& makeSecondaryCollisionBox(Vehicle& vehicle);
void updateVehicleCollisionGaugeOwners(Vehicle& vehicle, bool contactHit);
void updatePrimaryCollisionResetTimers(Vehicle& vehicle, const PrimaryResult& collision, double seconds);
void updateObstacleCollisionResetTimer(Vehicle& vehicle, bool collided, double seconds);
double advanceCollisionResetTimer(Vehicle& vehicle, double elapsed, bool interrupted, double seconds, double threshold);
void activateDirectionalCollisionPress(Vehicle& vehicle, double mode);
void activateHardCollisionPress(Vehicle& vehicle);

// ---- collision-gauges.ts ----
void publishVehicleGauge(Vehicle& vehicle);
double mainVehicleGaugeRatio(const Vehicle& vehicle);
void updateInstantAccelerationCharge(Vehicle& vehicle, double seconds);
void settleInstantWallCharge(Vehicle& vehicle, double nowMs);
void beginInstantWallChargeWindow(Vehicle& vehicle, double nowMs);
void advanceResetGaugeRefill(Vehicle& vehicle, double seconds, double nowMs);
void beginWallGaugeWindow(Vehicle& vehicle);
void settleWallGaugeWindow(Vehicle& vehicle, double nowMs);
void setWallGaugeRefund(Vehicle& vehicle, double fraction);
void clearWallGaugeRefund(Vehicle& vehicle);
void cacheDisplaySpeed(Vehicle& vehicle);
void syncVehiclePresentation(Vehicle& vehicle);

// ---- booster-state.ts, team-gauge.ts ----
bool startVehicleNormalBooster(Vehicle& vehicle, const DrivingInput& input);
void activateVehicleCharger(Vehicle& vehicle);
double vehicleChargerDurationMs(const Vehicle& vehicle);
void expireVehicleCharger(Vehicle& vehicle, double nowMs);
void updateVehicleDualBooster(Vehicle& vehicle);
void armVehicleDualBooster(Vehicle& vehicle);
/** Returns false for `undefined`; otherwise writes the remaining milliseconds. */
bool refreshVehicleDualBoosterReady(Vehicle& vehicle, double* remaining);
double classifyVehicleDualBoosterReady(const Vehicle& vehicle, double elapsed, double minimum, double maximum);
void clearVehicleDualBoosterReady(Vehicle& vehicle, double state);
void accumulateVehicleTeamGauge(Vehicle& vehicle, double amount);
void updateVehicleTeamGauge(Vehicle& vehicle, double nowMs);
void convertVehicleTeamBoosterSlots(Vehicle& vehicle, double nowMs, bool temporary);
void expireVehicleTeamSlotWindow(Vehicle& vehicle, double nowMs);
double consumeVehicleTeamGaugeCharge(Vehicle& vehicle);
/** False when the target is refused: not a team race, not in 0..1, or the queue is full. */
bool enqueueVehicleTeamGaugeTarget(Vehicle& vehicle, double fraction);
bool consumeVehicleTeamGaugeFullAnimation(Vehicle& vehicle);

// ---- visual-scale.ts ----
void advanceObstacleSuppression(Vehicle& vehicle, double elapsedMs);
int vehicleVisualScaleMode(const Vehicle& vehicle);
void setVehicleVisualScaleMode(Vehicle& vehicle, double mode);
void updateVehicleVisualScale(Vehicle& vehicle, double nowMs);
void updateVehicleScaleMode(Vehicle& vehicle, double nowMs);
/** The own giant fell back to its first size: one empty slot gets a booster. */
void compensateVehicleGiantBooster(Vehicle& vehicle);
void clearVehicleGiantRaceEffects(Vehicle& vehicle);
void updateVehicleEventScale(Vehicle& vehicle, double nowMs);
void updateVehicleEventGravity(Vehicle& vehicle, double nowMs);

// ---- vehicle-commands.ts, tachometer.ts ----
void synchronizeVehicleClock(Vehicle& vehicle, double nowMs);
void updateVehicleLockedClock(Vehicle& vehicle, double nowMs);
void setVehicleDualBoostAuto(Vehicle& vehicle, bool enabled, double kartId);
void handleVehicleDrivingCommand(Vehicle& vehicle, Command command, double direction, const DrivingInput& input);
bool tryConsumeVehicleNormalBooster(Vehicle& vehicle, const DrivingInput& input);
bool consumeVehicleRailResetRequest(Vehicle& vehicle);
bool consumeVehicleAutomaticResetRequest(Vehicle& vehicle);
void startVehicleRaceBooster(Vehicle& vehicle);
bool updateVehicleModeInventory(Vehicle& vehicle);
void stopVehicleDrift(Vehicle& vehicle);
bool triggerVehicleEventScale(Vehicle& vehicle, double percentage);
bool triggerVehicleEventGravity(Vehicle& vehicle, double divisor);
void setVehicleAnimationSlot(Vehicle& vehicle, double slot);
bool consumeVehicleKartAnimationInput(Vehicle& vehicle, AnimationInput* out);
bool canReorderVehicleSpeedSlots(const Vehicle& vehicle);
bool reorderVehicleSpeedSlots(Vehicle& vehicle);
bool vehicleTachometerCollisionCrash(const Vehicle& vehicle);
// What only a multiplayer race calls.
void applyVehicleKartPairResponse(Vehicle& vehicle, const Vec3& linearImpulse, const Vec3& angularImpulse, double strength);
void startVehiclePlayBooster(Vehicle& vehicle, const DrivingInput& input);
void restoreVehicleResetInteraction(Vehicle& vehicle);
bool isVehicleLowSpeedAutomaticResetActive(const Vehicle& vehicle, const DrivingInput& input);
void cancelVehicleControls(Vehicle& vehicle);
void hardCancelVehicleControls(Vehicle& vehicle);
void prepareVehicleRailCheckpointReentry(Vehicle& vehicle);
/** False when the values are refused (the TypeScript throws). A charger duration of 0 or less is "not given". */
bool setVehicleMultiplayerDrivingScales(Vehicle& vehicle, double catchupDrag, double catchupSteering,
  double draftAcceleration, double chargerDuration);
/** Number of booster slots (ordinary or team) in the speed slots. */
double countBoosterSlots(const Vehicle& vehicle);

// ---- reset-runtime.ts ----
void resetVehicle(Vehicle& vehicle, double x, double y, double z, double heading);
void resetVehicleFromRoute(Vehicle& vehicle, const Vec3& position, const Vec3& forward);
bool beginVehicleReset(Vehicle& vehicle, bool immediate);
void prepareVehicleLowHeightReset(Vehicle& vehicle);
void placeVehicleAtCheckpoint(Vehicle& vehicle, const Vec3& position, const Vec3& forward, const Vec3& up, bool clearMotion);

// ---- rail-transitions.ts, rail-capture.ts, rail-frame.ts, rail-dynamics.ts ----
void enterVehicleRailMode(Vehicle& vehicle);
void requestVehicleMotionMode(Vehicle& vehicle, bool liftFromRail, double nextMode);
void returnVehicleToRoad(Vehicle& vehicle, double seconds, Track& track);
void captureVehicleRail(Vehicle& vehicle, double seconds, Track& track);
bool produceVehicleRailFrame(Vehicle& vehicle, double seconds, Track& track);
void applyVehicleRailDynamics(Vehicle& vehicle, double seconds, const DrivingInput& input, Track& track, Vec3& force, Vec3& torque);

/** A condition the JS engine answers with `throw`: said on stderr and thrown, so a program that does not catch it ends there. */
[[noreturn]] void fail(const char* message);

}  // namespace kart
