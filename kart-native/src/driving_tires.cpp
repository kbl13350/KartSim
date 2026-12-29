// Ports of client/src/driving/{steering-tires,road-consumers,slip-alignment,orientation-math,
// orientation-integration}.ts
#include "vehicle.h"
#include "track.h"

namespace kart {

// ---------------------------------------------------------------- steering-tires.ts

static const double HALF_WHEELBASE = f32(0.5);
static const double RELEASE_PI = f32(3.141592025756836);
static const double PHYSICS_SUBSTEP = f32(0.0020000000949949026);
static const double ROAD_BLEND[2] = { f32(2), f32(0.5) };
static const double TIRE_ROAD_TABLE[6][11] = {
  { 120, 0, 0, 1, 0, 0, 1, 1, 1, 1, 1 },
  { 120, 0, 0, 1, 0, 0, 1, 1, 1, 1, 1 },
  { 340, -1, -1, 1, 0, 0, 1, 0.6, 1, 1, 1 },
  { 120, 0, 0, 1, 0, 0, 1, 0.85, 1, 1, 1 },
  { 180, 0, 0, 0.5, 0, 0, 1, 0.6, 1, 1, 1 },
  { 120, -2, -2, 1, 0, 0, 1, 1, 1, 1, 1 },
};

// These retain the release's NaN comparisons, unlike Math.min/Math.max.
static inline double minimum(double limit, double value) { return value < limit ? value : limit; }
static inline double maximum(double limit, double value) { return limit < value ? value : limit; }

void applySteeringTireForces(Vehicle& vehicle, double seconds, const DrivingInput& input, Vec3& force, Vec3& torque) {
  Runtime& runtime = vehicle.runtime;
  const Tuning& tuning = vehicle.tuning;
  Body& body = vehicle.body;
  if (runtime.driveSteeringSuppressed) return;
  const bool motorcycle = truthy(tuning.motorcycleType);
  const double gravityForce = runtime.massGravityForce;
  const double forwardSpeed = runtime.localForwardSpeed;
  const double lateralSpeed = runtime.localRightSpeed;
  const double groundSpeed = f32(js::sqrt(f32(f32(forwardSpeed * forwardSpeed) + f32(lateralSpeed * lateralSpeed))));
  const double direction = forwardSpeed > 0 ? f32(1) : f32(-1);
  // Player input assist, before the CN tyre response. On repeated four-key
  // pulls, coast the steering if current yaw alone would cross the travel
  // direction before decay ends. Never change the trigger impulse or timers.
  const double requested = f32(input.rawSteer);
  const double yaw = body.angularVelocity.y * requested;
  const bool coast = input.repeatedCountersteer && input.forward > 0 && !input.reverse &&
    !input.steeringInverted && !motorcycle &&
    runtime.activeDrift && !runtime.triggerPhase && runtime.driftDecay > 0 &&
    requested * runtime.triggerRawSteer < 0 && forwardSpeed > 0 && yaw > 0 &&
    lateralSpeed * requested < forwardSpeed * yaw * runtime.driftDecay;
  const double rawSteer = coast ? 0 : requested;
  const double steer = f32(rawSteer * (input.steeringInverted ? f32(-1) : f32(1)));
  const double maxSteerRadians = f32(f32(RELEASE_PI * f32(tuning.maxSteerDeg)) / f32(180));
  double steeringAngle = f32(steer * maxSteerRadians);
  const double speedConstraint = f32(js::abs(f32(f32(
    f32(forwardSpeed / f32(tuning.steerConstraint)) *
    f32(runtime.steeringExponentialScale)) * f32(runtime.catchupSteeringScale))));
  steeringAngle = f32(f32(js::exp(f32(-speedConstraint))) * steeringAngle);
  if (input.forward != 0 && f32(runtime.steeringEnvelope * steeringAngle) > 0 &&
      js::abs(runtime.steeringEnvelope) < js::abs(steeringAngle))
    steeringAngle = runtime.steeringEnvelope;
  else
    runtime.steeringEnvelope = steeringAngle;
  runtime.steeringAngle = steeringAngle;

  double frontGrip = f32(0);
  double rearGrip = f32(0);
  double leanTorque = f32(0);
  bool ordinaryTurn = false;
  const RoadDesc* descriptor = vehicle.wheels.roadDescriptor;
  int road = surfaceIs(descriptor, u"dirt") ? 1 : surfaceIs(descriptor, u"slip") ? 2 : 0;
  const bool firstDriftSlice = runtime.oneSubstepDrift;
  const bool driftingAtEntry = runtime.activeDrift || firstDriftSlice;
  runtime.oneSubstepDrift = false;

  if (groundSpeed > f32(5)) {
    const double frontYaw = f32(f32(body.angularVelocity.y * HALF_WHEELBASE) / groundSpeed);
    const double rearYaw = f32(f32(body.angularVelocity.y * HALF_WHEELBASE) / groundSpeed);
    double lateralRatio = f32(lateralSpeed / groundSpeed);
    if (motorcycle) {
      const double transient = minimum(f32(js::abs(runtime.tireTransient) * f32(2)), f32(0.9900000095367432));
      lateralRatio = f32(lateralRatio / f32(f32(f32(0.9000000357627869) * transient) + f32(1.1399999856948853)));
    }
    if (road > 0 && runtime.forwardOneShot) {
      const double* roadValues = TIRE_ROAD_TABLE[road * 2];
      if (js::abs(lateralRatio) > f32(roadValues[7]) && !(runtime.driftLifecycleB44 > 0) && !vehicle.gripRace) {
        road = 0;
        runtime.driftLifecycleB50 = 0;
        runtime.driftLifecycleB44 = f32(0.5);
        runtime.physicsState = 2;
        runtime.stateRemainingMs = 0;
      }
    }
    if (!runtime.activeDrift && !runtime.triggerPhase &&
        js::abs(lateralSpeed) > f32(js::abs(forwardSpeed) * f32(1.2)) &&
        groundSpeed > f32(15)) runtime.oneSubstepDrift = true;

    if (runtime.triggerPhase) {
      runtime.tireEnvelope = 0;
      runtime.tireEnvelopeRate = 0;
      frontGrip = 0;
      // Product order of the CN client: the trigger factor multiplies the steering term first.
      rearGrip = f32(f32(-gravityForce * f32(tuning.frontGripFactor)) *
        f32(f32(tuning.driftTrigFactor) * f32(steer * maxSteerRadians)));
      if (motorcycle) rearGrip = f32(rearGrip * f32(1.0800000429153442));
      const bool timerActive = runtime.triggerTimer > 0;
      if (timerActive) {
        runtime.triggerTimer = f32(runtime.triggerTimer - seconds);
        if (!(runtime.triggerTimer > 0)) {
          runtime.triggerTimer = 0;
          runtime.triggerPhase = false;
          if (!runtime.driftGaugeWindow) {
            runtime.driftGaugeWindow = true;
            runtime.driftGaugeElapsed = 0;
            runtime.pendingGauge = 0;
          }
        }
      } else {
        runtime.triggerTimer = f32(tuning.driftTrigTime);
        runtime.driftDecay = f32(runtime.triggerTimer * f32(2));
        runtime.triggerRawSteer = rawSteer;
      }
      if (motorcycle && timerActive && js::abs(runtime.tireTransient) < f32(f32(6) * f32(0.10999999940395355)))
        runtime.tireTransient = f32(runtime.tireTransient + f32(PHYSICS_SUBSTEP * runtime.triggerRawSteer));
    } else if (runtime.activeDrift || runtime.driftDecay > 0 || runtime.oneSubstepDrift || runtime.roadTransient > 0) {
      runtime.motorcycleDriftTimestampMs = static_cast<double>(js::toUint32(runtime.currentUpdateMs));
      if (road == 1) {
        const double* roadValues = TIRE_ROAD_TABLE[3];
        const double speedFraction = f32(groundSpeed / f32(roadValues[0]));
        const double blend = minimum(f32(speedFraction * speedFraction), f32(1));
        if (runtime.activeDrift) {
          runtime.tireEnvelope = f32(f32(f32(f32(f32(1) - runtime.tireEnvelope) * f32(1e-6)) * blend) + runtime.tireEnvelope);
          runtime.tireEnvelopeRate = f32(f32(f32(f32(1) - runtime.tireEnvelopeRate) * f32(0.005)) + runtime.tireEnvelopeRate);
          force.x = f32(force.x * f32(f32(1) - runtime.tireEnvelopeRate));
          force.y = f32(force.y * f32(f32(1) - runtime.tireEnvelopeRate));
          force.z = f32(force.z * f32(f32(1) - runtime.tireEnvelopeRate));
          if (runtime.tireEnvelope > f32(1)) runtime.tireEnvelope = f32(1);
          const double frontAngle = f32(f32(steer * maxSteerRadians) * f32(roadValues[9]));
          const double frontFactor = f32(f32(tuning.frontGripFactor) + f32(roadValues[1]));
          const double rearFactor = f32(f32(tuning.rearGripFactor) + f32(roadValues[2]) - runtime.tireEnvelopeRate);
          frontGrip = f32(f32(gravityForce * frontFactor) * f32(f32(f32(frontAngle * direction) - lateralRatio) - frontYaw));
          rearGrip = f32(f32(gravityForce * rearFactor) * f32(f32(-lateralRatio) + rearYaw));
          frontGrip = f32(f32(f32(tuning.driftSlipFactor) * runtime.tireEnvelope) * frontGrip);
          rearGrip = f32(f32(f32(tuning.driftSlipFactor) * runtime.tireEnvelope) * rearGrip);
        } else {
          runtime.tireEnvelope = f32(f32(f32(1) - runtime.tireEnvelope) * f32(0.001) + runtime.tireEnvelope);
          runtime.tireEnvelopeRate = 0;
          const double frontAngle = f32(steeringAngle * f32(roadValues[10]));
          frontGrip = f32(f32(gravityForce * f32(f32(tuning.frontGripFactor) + f32(roadValues[4]))) *
            f32(f32(f32(frontAngle * direction) - lateralRatio) - frontYaw));
          rearGrip = f32(f32(gravityForce * f32(f32(tuning.rearGripFactor) + f32(roadValues[5]))) *
            f32(f32(-lateralRatio) + rearYaw));
          frontGrip = f32(f32(f32(tuning.driftSlipFactor) * f32(roadValues[6])) * frontGrip);
          rearGrip = f32(f32(f32(tuning.driftSlipFactor) * f32(roadValues[6])) * rearGrip);
        }
        runtime.roadTransient = maximum(f32(runtime.roadTransient - seconds), f32(0));
      } else if (runtime.activeDrift) {
        const double* roadValues = TIRE_ROAD_TABLE[road * 2 + 1];
        frontGrip = f32(f32(gravityForce * f32(f32(tuning.frontGripFactor) + f32(roadValues[1]))) *
          f32(f32(f32(f32(steer * maxSteerRadians) * direction) - lateralRatio) - frontYaw));
        rearGrip = f32(f32(gravityForce * f32(f32(tuning.rearGripFactor) + f32(roadValues[2]))) *
          f32(f32(-lateralRatio) + rearYaw));
        frontGrip = f32(f32(f32(tuning.driftSlipFactor) * f32(roadValues[3])) * frontGrip);
        rearGrip = f32(f32(f32(tuning.driftSlipFactor) * f32(roadValues[3])) * rearGrip);
      } else {
        frontGrip = f32(f32(gravityForce * f32(tuning.frontGripFactor)) *
          f32(f32(f32(steeringAngle * direction) - lateralRatio) - frontYaw));
        rearGrip = f32(f32(gravityForce * f32(tuning.rearGripFactor)) * f32(f32(-lateralRatio) + rearYaw));
        frontGrip = f32(f32(tuning.driftSlipFactor) * frontGrip);
        rearGrip = f32(f32(tuning.driftSlipFactor) * rearGrip);
      }
      leanTorque = f32(f32(-f32(frontGrip + rearGrip)) * f32(tuning.driftLeanFactor));
      if (!(runtime.bodySpeed > f32(10))) leanTorque = f32(leanTorque * f32(0.5));
      if (motorcycle) {
        if (js::abs(runtime.tireTransient) < f32(f32(6) * f32(0.10999999940395355)))
          runtime.tireTransient = f32(runtime.tireTransient + f32(PHYSICS_SUBSTEP * runtime.triggerRawSteer));
        leanTorque = f32(leanTorque * f32(-0.3499999940395355));
        runtime.motorcycleTransientTorque = f32(js::abs(leanTorque));
      }
      runtime.driftDecay = maximum(f32(runtime.driftDecay - seconds), f32(0));
    } else {
      ordinaryTurn = true;
      if (runtime.tireTransient > 0) runtime.tireTransient = maximum(f32(0), f32(runtime.tireTransient - f32(0.002)));
      else if (runtime.tireTransient < 0) runtime.tireTransient = minimum(f32(0), f32(runtime.tireTransient + f32(0.002)));
      if (road > 0) {
        const double* roadValues = TIRE_ROAD_TABLE[road * 2];
        const double speedFraction = f32(groundSpeed / f32(roadValues[0]));
        const double blend = minimum(f32(f32(f32(ROAD_BLEND[0] * speedFraction) * speedFraction) + ROAD_BLEND[1]), f32(1));
        const double surfaceAngle = f32(road == 2
          ? f32(steer * maxSteerRadians) * blend
          : f32(f32(1) + blend) * steeringAngle);
        frontGrip = f32(f32(gravityForce * f32(tuning.frontGripFactor)) *
          f32(f32(f32(surfaceAngle * direction) - lateralRatio) - frontYaw));
        rearGrip = f32(f32(gravityForce * f32(tuning.rearGripFactor)) * f32(f32(-lateralRatio) + rearYaw));
        frontGrip = f32(f32(f32(tuning.driftSlipFactor) * f32(roadValues[3])) * frontGrip);
        rearGrip = f32(f32(f32(tuning.driftSlipFactor) * f32(roadValues[3])) * rearGrip);
      } else {
        frontGrip = f32(f32(gravityForce * f32(tuning.frontGripFactor)) *
          f32(f32(f32(steeringAngle * direction) - lateralRatio) - frontYaw));
        rearGrip = f32(f32(gravityForce * f32(tuning.rearGripFactor)) * f32(f32(-lateralRatio) + rearYaw));
      }
      leanTorque = f32(f32(-f32(frontGrip + rearGrip)) * f32(tuning.steerLeanFactor));
      if (motorcycle) {
        const uint32_t elapsed = js::toUint32(static_cast<double>(js::toUint32(runtime.currentUpdateMs)) -
          runtime.motorcycleDriftTimestampMs);
        leanTorque = elapsed > 700 ? f32(leanTorque * f32(-4)) : f32(0);
        runtime.motorcycleTransientTorque = 0;
      }
      if (runtime.driftGaugeWindow) commitDriftCharge(vehicle);
    }
  } else {
    if (runtime.tireTransient > 0) runtime.tireTransient = maximum(f32(0), f32(runtime.tireTransient - f32(0.004)));
    else if (runtime.tireTransient < 0) runtime.tireTransient = minimum(f32(0), f32(runtime.tireTransient + f32(0.004)));
    runtime.activeDrift = false;
    runtime.triggerTimer = 0;
    runtime.driftDecay = 0;
    runtime.triggerPhase = false;
    runtime.driftTailLatch = false;
    runtime.motorcycleTransientTorque = 0;
    if (runtime.driftGaugeWindow) commitDriftCharge(vehicle);
    const double frontYaw = f32(f32(body.angularVelocity.y * HALF_WHEELBASE) / f32(5));
    const double rearYaw = f32(f32(body.angularVelocity.y * HALF_WHEELBASE) / f32(5));
    const double lateralRatio = f32(lateralSpeed / f32(5));
    const double nearStopAngle = groundSpeed < f32(0.5) ? 0 : f32(steeringAngle * direction);
    frontGrip = f32(f32(gravityForce * f32(tuning.frontGripFactor)) * f32(f32(nearStopAngle - lateralRatio) - frontYaw));
    rearGrip = f32(f32(gravityForce * f32(tuning.rearGripFactor)) * f32(f32(-lateralRatio) + rearYaw));
  }

  const double totalGrip = f32(frontGrip + rearGrip);
  const double yawTorque = f32(f32(HALF_WHEELBASE * frontGrip) - f32(HALF_WHEELBASE * rearGrip));
  const double cornerDrag = f32(ordinaryTurn ? f32(-js::abs(totalGrip)) * f32(tuning.cornerDrawFactor) : 0);
  Vec3& transverseForce = vehicle.scratch.v0;
  transverseForce.x = f32(f32(f32(body.right.x * totalGrip) + f32(f32(-body.forward.x) * cornerDrag)) + f32(body.up.x * f32(0)));
  force.x = f32(force.x + transverseForce.x);
  transverseForce.y = f32(f32(f32(body.right.y * totalGrip) + f32(f32(-body.forward.y) * cornerDrag)) + f32(body.up.y * f32(0)));
  force.y = f32(force.y + transverseForce.y);
  transverseForce.z = f32(f32(f32(body.right.z * totalGrip) + f32(f32(-body.forward.z) * cornerDrag)) + f32(body.up.z * f32(0)));
  force.z = f32(force.z + transverseForce.z);
  torque.y = f32(torque.y + yawTorque);
  torque.z = f32(torque.z - leanTorque);
  if (motorcycle)
    vehicle.state.motorcyclePresentation = f32(f32(runtime.tireTransient * f32(-0.5)) * f32(6));
  if (runtime.driftTailLatch && driftingAtEntry && !runtime.activeDrift &&
      !runtime.oneSubstepDrift && runtime.driftLifecycleB50 == 0) {
    runtime.driftTailLatch = forwardSpeed > 0;
    runtime.driftLifecycleB50 = f32(0.5);
  }
}

// ---------------------------------------------------------------- road-consumers.ts

static const double JUMP_COOLDOWN = f32(0.30000001192092896);

/** String.prototype.slice for non-negative arguments. */
static std::u16string sliceText(const std::u16string& text, size_t begin, size_t end) {
  if (begin > text.length()) begin = text.length();
  if (end > text.length()) end = text.length();
  if (end <= begin) return std::u16string();
  return text.substr(begin, end - begin);
}
static bool charIs(const std::u16string& text, size_t index, char16_t wanted) {
  return index < text.length() && text[index] == wanted;
}
static bool startsWith(const std::u16string& text, char16_t first, char16_t second) {
  return text.length() >= 2 && text[0] == first && text[1] == second;
}
static double parseFloat32(const std::u16string& value) {
  const double parsed = js::parseFloat(value.data(), value.length());
  return js::isFinite(parsed) ? f32(parsed) : 0;
}
static double pairMagnitude(const std::u16string& text, size_t tensIndex, size_t unitsIndex) {
  const double tens = f32(f32(static_cast<double>(text[tensIndex]) - 48) * f32(20));
  const double units = f32(f32(static_cast<double>(text[unitsIndex]) - 48) * f32(2));
  return f32(tens + units);
}

void applyRoadSurfaceConsumers(Vehicle& vehicle, double seconds, Vec3& force) {
  static const std::u16string empty;
  const RoadDesc* descriptor = vehicle.wheels.roadDescriptor;
  const std::u16string& tag = descriptor ? descriptor->surfaceOrEmpty() : empty;
  Body& body = vehicle.body;
  Scratch& scratch = vehicle.scratch;
  Runtime& runtime = vehicle.runtime;
  if (startsWith(tag, u'B', u'H') && charIs(tag, 4, u'.')) {
    const double strength = parseFloat32(sliceText(tag, 3, 6));
    Vec3& target = scratch.v0;
    target.x = parseFloat32(sliceText(tag, 7, 10));
    target.y = parseFloat32(sliceText(tag, 15, 18));
    target.z = f32(-parseFloat32(sliceText(tag, 11, 14)));
    Vec3& offset = scratch.v1;
    offset = subtracted(target, body.position);
    const double distance = roadLength(offset);
    Vec3& unit = scratch.v2;
    if (distance != 0) {
      unit.x = f32(offset.x / distance);
      unit.y = f32(offset.y / distance);
      unit.z = f32(offset.z / distance);
    } else {
      unit.x = offset.x; unit.y = offset.y; unit.z = offset.z;
    }
    Vec3& inverseDistance = scratch.v3;
    inverseDistance.x = f32(unit.x / distance);
    inverseDistance.y = f32(unit.y / distance);
    inverseDistance.z = f32(unit.z / distance);
    Vec3& acceleration = scratch.v4;
    setScaled(acceleration, inverseDistance, f32(strength * f32(25)));
    acceleration.y = 0;
    addTo(body.linearVelocity, acceleration);
  }
  if (startsWith(tag, u'M', u'Z') && charIs(tag, 4, u'.')) {
    const double strength = parseFloat32(sliceText(tag, 3, 6));
    const Vec3 target = vec(parseFloat32(sliceText(tag, 7, 10)), 0, f32(-parseFloat32(sliceText(tag, 11, 14))));
    Vec3 offset = vec(f32(target.x - body.position.x), f32(target.y - body.position.y), f32(target.z - body.position.z));
    offset.y = 0;
    body.linearVelocity = vec(f32(offset.x * strength), f32(offset.y * strength), f32(offset.z * strength));
    beginRoadAction(vehicle, 16, 3000);
  }
  if (tag.length() == 5 && startsWith(tag, u'B', u'S') && charIs(tag, 3, u'.')) {
    const double high = f32(f32(static_cast<double>(tag[2]) - 48) * f32(10000));
    const double low = f32(f32(static_cast<double>(tag[4]) - 48) * f32(1000));
    const double strength = f32(f32(high + low) * f32(3));
    const double speed = roadLength(body.linearVelocity);
    Vec3& currentDirection = scratch.v0;
    if (speed > 0) {
      currentDirection.x = f32(body.linearVelocity.x / speed);
      currentDirection.y = f32(body.linearVelocity.y / speed);
      currentDirection.z = f32(body.linearVelocity.z / speed);
    } else {
      currentDirection.x = 0; currentDirection.y = 0; currentDirection.z = 0;
    }
    Vec3& wanted = scratch.v1;
    setScaled(wanted, vehicle.wheels.auxiliaryDirection, strength);
    Vec3& current = scratch.v2;
    setScaled(current, currentDirection, strength);
    const double retention = f32(0.699999988079071);
    current.x = f32(current.x * retention);
    current.y = f32(current.y * retention);
    current.z = f32(current.z * retention);
    Vec3& difference = scratch.v3;
    difference = subtracted(wanted, current);
    force.x = difference.x; force.y = difference.y; force.z = difference.z;
    beginRoadAction(vehicle, 13, 1000);
  }

  const double elapsed = f32(seconds);
  runtime.roadCooldown = elapsed <= runtime.roadCooldown ? f32(runtime.roadCooldown - elapsed) : 0;
  if (runtime.roadCooldown != 0) return;
  if (tag.length() >= 5 && startsWith(tag, u'J', u'M')) {
    bool known = false;
    double vertical = 0, directional = 0;
    if (tag.length() == 9 && charIs(tag, 3, u'.') && charIs(tag, 5, u'/') && charIs(tag, 7, u'.')) {
      vertical = pairMagnitude(tag, 2, 4);
      directional = pairMagnitude(tag, 6, 8);
      known = true;
    } else if (charIs(tag, 3, u'.')) {
      vertical = pairMagnitude(tag, 2, 4);
      directional = vertical;
      known = true;
    }
    if (known) {
      const Vec3 up = vec(0, 1, 0);
      setScaled(scratch.v0, up, vertical);
      setScaled(scratch.v1, vehicle.wheels.auxiliaryDirection, directional);
      addTo(scratch.v0, scratch.v1);
      addTo(body.linearVelocity, scratch.v0);
      runtime.roadCooldown = JUMP_COOLDOWN;
      beginRoadAction(vehicle, 14, 1000);
      requestVehicleMotionMode(vehicle, false, 6);
    }
    return;
  }
  if (startsWith(tag, u'D', u'J')) {
    // tag.slice(2).split("/")
    std::vector<std::u16string> parts;
    std::u16string rest = sliceText(tag, 2, tag.length());
    size_t begin = 0;
    for (;;) {
      const size_t at = rest.find(u'/', begin);
      if (at == std::u16string::npos) { parts.push_back(rest.substr(begin)); break; }
      parts.push_back(rest.substr(begin, at - begin));
      begin = at + 1;
    }
    if (parts.size() < 3) return;
    const double first = parseFloat32(parts[0]), second = parseFloat32(parts[1]), third = parseFloat32(parts[2]);
    body.linearVelocity = vec(first, third, f32(-second));
    runtime.roadCooldown = JUMP_COOLDOWN;
    beginRoadAction(vehicle, 15, 1000);
    requestVehicleMotionMode(vehicle, false, 6);
  }
}

// ---------------------------------------------------------------- slip-alignment.ts

void applySlipSurfaceAlignment(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  Body& body = vehicle.body;
  if (runtime.forwardOneShot && surfaceIs(vehicle.wheels.roadDescriptor, u"slip") && runtime.driftLifecycleB44 > 0) {
    Vec3& tangent = vehicle.scratch.v0;
    const Vec3& right = body.right;
    const Vec3& normal = vehicle.wheels.averageNormal;
    const double rightX = right.x, rightY = f32(-right.z), rightZ = right.y;
    const double normalX = normal.x, normalY = f32(-normal.z), normalZ = normal.y;
    tangent.x = f32(f32(rightY * normalZ) - f32(rightZ * normalY));
    tangent.y = f32(f32(rightX * normalY) - f32(rightY * normalX));
    tangent.z = f32(-f32(f32(rightZ * normalX) - f32(rightX * normalZ)));
    const double magnitude = roadLength(body.linearVelocity);
    tangent.x = f32(tangent.x * magnitude);
    tangent.x = f32(tangent.x * f32(0.5));
    body.linearVelocity.x = f32(body.linearVelocity.x * f32(0.5));
    body.linearVelocity.x = f32(body.linearVelocity.x + tangent.x);
    tangent.y = f32(tangent.y * magnitude);
    tangent.y = f32(tangent.y * f32(0.5));
    body.linearVelocity.y = f32(body.linearVelocity.y * f32(0.5));
    body.linearVelocity.y = f32(body.linearVelocity.y + tangent.y);
    tangent.z = f32(tangent.z * magnitude);
    tangent.z = f32(tangent.z * f32(0.5));
    body.linearVelocity.z = f32(body.linearVelocity.z * f32(0.5));
    body.linearVelocity.z = f32(body.linearVelocity.z + tangent.z);
  }
  runtime.forwardOneShot = false;
}

// ---------------------------------------------------------------- orientation-math.ts

struct Quaternion { double w, x, y, z; };

static double floatFromBits(uint32_t bits) {
  float value;
  std::memcpy(&value, &bits, 4);
  return static_cast<double>(value);
}

// Float32 constants used by the released normalized quaternion interpolation.
static const double interpolationShape = floatFromBits(1062380241u);
static const double interpolationScale = floatFromBits(1058398929u);
static const double normOffset = floatFromBits(1064666457u);
static const double normSlope = floatFromBits(3204993777u);
static const double normBias = floatFromBits(1065533027u);
static const double normFirstThreshold = floatFromBits(1063930709u);
static const double normSecondThreshold = floatFromBits(1059516753u);

Mat3 bodyBasisMatrix(const Body& body) {
  const Vec3& right = body.right; const Vec3& forward = body.forward; const Vec3& up = body.up;
  Mat3 m;
  m.r[0] = vec(right.x, f32(-forward.x), up.x);
  m.r[1] = vec(f32(-right.z), forward.z, f32(-up.z));
  m.r[2] = vec(right.y, f32(-forward.y), up.y);
  return m;
}

void setBodyBasis(Body& body, const Mat3& matrix) {
  body.right = vec(matrix.r[0].x, matrix.r[2].x, f32(-matrix.r[1].x));
  body.forward = vec(f32(-matrix.r[0].y), f32(-matrix.r[2].y), matrix.r[1].y);
  body.up = vec(matrix.r[0].z, matrix.r[2].z, f32(-matrix.r[1].z));
}

Vec3 angularVelocityInRouteBasis(const Vec3& velocity) { return vec(velocity.x, f32(-velocity.z), velocity.y); }

Mat3 transposeMatrix(const Mat3& matrix) {
  Mat3 m;
  m.r[0] = vec(matrix.r[0].x, matrix.r[1].x, matrix.r[2].x);
  m.r[1] = vec(matrix.r[0].y, matrix.r[1].y, matrix.r[2].y);
  m.r[2] = vec(matrix.r[0].z, matrix.r[1].z, matrix.r[2].z);
  return m;
}

Mat3 multiplyMatrices(const Mat3& left, const Mat3& right) {
  auto row = [&right](const Vec3& vector) {
    return vec(
      f32(f32(f32(vector.x * right.r[0].x) + f32(vector.y * right.r[1].x)) + f32(vector.z * right.r[2].x)),
      f32(f32(f32(vector.x * right.r[0].y) + f32(vector.y * right.r[1].y)) + f32(vector.z * right.r[2].y)),
      f32(f32(f32(vector.x * right.r[0].z) + f32(vector.y * right.r[1].z)) + f32(vector.z * right.r[2].z)));
  };
  Mat3 m;
  m.r[0] = row(left.r[0]); m.r[1] = row(left.r[1]); m.r[2] = row(left.r[2]);
  return m;
}

static Quaternion quaternionFromMatrix(const Mat3& matrix) {
  const Vec3& first = matrix.r[0]; const Vec3& second = matrix.r[1]; const Vec3& third = matrix.r[2];
  const double diagonal[3] = { first.x, second.y, third.z };
  const double trace = f32(f32(first.x + second.y) + third.z);
  if (trace > 0) {
    const double root = f32(js::sqrt(f32(trace + f32(1))));
    const double reciprocal = f32(f32(0.5) / root);
    Quaternion q;
    q.w = f32(root * f32(0.5));
    q.x = f32(f32(third.y - second.z) * reciprocal);
    q.y = f32(f32(first.z - third.x) * reciprocal);
    q.z = f32(f32(second.x - first.y) * reciprocal);
    return q;
  }
  int largest = 0;
  if (diagonal[1] > diagonal[largest]) largest = 1;
  if (diagonal[2] > diagonal[largest]) largest = 2;
  const int next = (largest + 1) % 3;
  const int last = (next + 1) % 3;
  const double entries[3][3] = {
    { first.x, first.y, first.z },
    { second.x, second.y, second.z },
    { third.x, third.y, third.z },
  };
  const double root = f32(js::sqrt(f32(f32(f32(diagonal[largest] - diagonal[next]) - diagonal[last]) + f32(1))));
  const double reciprocal = f32(f32(0.5) / root);
  double imaginary[3] = { 0, 0, 0 };
  imaginary[largest] = f32(root * f32(0.5));
  imaginary[next] = f32(f32(entries[next][largest] + entries[largest][next]) * reciprocal);
  imaginary[last] = f32(f32(entries[last][largest] + entries[largest][last]) * reciprocal);
  Quaternion q;
  q.w = f32(f32(entries[last][next] - entries[next][last]) * reciprocal);
  q.x = imaginary[0]; q.y = imaginary[1]; q.z = imaginary[2];
  return q;
}

static Mat3 matrixFromQuaternion(const Quaternion& quaternion) {
  const double w = quaternion.w, x = quaternion.x, y = quaternion.y, z = quaternion.z;
  const double xx = f32(x * x), yy = f32(y * y), zz = f32(z * z);
  const double xy = f32(x * y), xz = f32(x * z), yz = f32(y * z);
  const double wx = f32(w * x), wy = f32(w * y), wz = f32(w * z);
  const double two = f32(2);
  Mat3 m;
  m.r[0] = vec(f32(f32(1) - f32(two * f32(yy + zz))), f32(two * f32(xy - wz)), f32(two * f32(xz + wy)));
  m.r[1] = vec(f32(two * f32(xy + wz)), f32(f32(1) - f32(two * f32(xx + zz))), f32(two * f32(yz - wx)));
  m.r[2] = vec(f32(two * f32(xz - wy)), f32(two * f32(yz + wx)), f32(f32(1) - f32(two * f32(xx + yy))));
  return m;
}

static double quaternionDot(const Quaternion& left, const Quaternion& right) {
  return f32(f32(f32(f32(left.x * right.x) + f32(left.w * right.w)) + f32(left.y * right.y)) + f32(left.z * right.z));
}

static Quaternion scaleQuaternion(const Quaternion& quaternion, double scale) {
  Quaternion q;
  q.w = f32(quaternion.w * scale); q.x = f32(quaternion.x * scale);
  q.y = f32(quaternion.y * scale); q.z = f32(quaternion.z * scale);
  return q;
}

/** Released approximation of normalized quaternion blending. */
static Quaternion blendQuaternions(const Quaternion& from, const Quaternion& to, double proportion) {
  const double alignment = quaternionDot(to, from);
  const double shape = f32(f32(1) - f32(alignment * interpolationShape));
  const double curve = f32(f32(shape * shape) * interpolationScale);
  auto ease = [curve](double position) {
    return f32(f32(f32(f32(f32(f32(position + position) - f32(3)) * f32(curve * position)) + f32(1)) + curve) * position);
  };
  const double weight = proportion > f32(0.5) ? f32(f32(1) - ease(f32(f32(1) - proportion))) : f32(ease(proportion));
  Quaternion mixed;
  mixed.w = f32(f32(f32(to.w - from.w) * weight) + from.w);
  mixed.x = f32(f32(f32(to.x - from.x) * weight) + from.x);
  mixed.y = f32(f32(f32(to.y - from.y) * weight) + from.y);
  mixed.z = f32(f32(f32(to.z - from.z) * weight) + from.z);
  const double squaredLength = f32(f32(f32(f32(mixed.w * mixed.w) + f32(mixed.x * mixed.x)) + f32(mixed.y * mixed.y)) + f32(mixed.z * mixed.z));
  auto improveNorm = [squaredLength](double estimate) {
    return f32(f32(f32(f32(f32(estimate * estimate) * squaredLength) - normOffset) * normSlope) + normBias);
  };
  double reciprocalLength = f32(f32(f32(squaredLength - normOffset) * normSlope) + normBias);
  if (squaredLength <= normFirstThreshold) {
    reciprocalLength = f32(reciprocalLength * improveNorm(reciprocalLength));
    if (squaredLength <= normSecondThreshold) reciprocalLength = f32(reciprocalLength * improveNorm(reciprocalLength));
  }
  return scaleQuaternion(mixed, reciprocalLength);
}

Mat3 relaxMatrixTowardIdentity(const Mat3& matrix, double proportion) {
  Quaternion current = quaternionFromMatrix(matrix);
  Quaternion identity; identity.w = 1; identity.x = 0; identity.y = 0; identity.z = 0;
  if (quaternionDot(identity, current) < 0) current = scaleQuaternion(current, f32(-1));
  return matrixFromQuaternion(blendQuaternions(current, identity, proportion));
}

Mat3 integrateOrientation(const Mat3& matrix, const Vec3& angularVelocity, double seconds) {
  const Quaternion quaternion = quaternionFromMatrix(matrix);
  double derivativeW = f32(0);
  derivativeW = f32(derivativeW - f32(quaternion.x * angularVelocity.x));
  derivativeW = f32(derivativeW - f32(quaternion.y * angularVelocity.y));
  derivativeW = f32(derivativeW - f32(quaternion.z * angularVelocity.z));
  double derivativeX = f32(quaternion.w * angularVelocity.x);
  derivativeX = f32(derivativeX + f32(quaternion.y * angularVelocity.z));
  derivativeX = f32(derivativeX - f32(quaternion.z * angularVelocity.y));
  double derivativeY = f32(quaternion.w * angularVelocity.y);
  derivativeY = f32(derivativeY + f32(quaternion.z * angularVelocity.x));
  derivativeY = f32(derivativeY - f32(quaternion.x * angularVelocity.z));
  double derivativeZ = f32(quaternion.w * angularVelocity.z);
  derivativeZ = f32(derivativeZ + f32(quaternion.x * angularVelocity.y));
  derivativeZ = f32(derivativeZ - f32(quaternion.y * angularVelocity.x));
  const double halfSlice = f32(seconds * f32(0.5));
  Quaternion next;
  next.w = f32(quaternion.w + f32(derivativeW * halfSlice));
  next.x = f32(quaternion.x + f32(derivativeX * halfSlice));
  next.y = f32(quaternion.y + f32(derivativeY * halfSlice));
  next.z = f32(quaternion.z + f32(derivativeZ * halfSlice));
  const double length = f32(js::sqrt(f32(f32(f32(f32(next.w * next.w) + f32(next.x * next.x)) + f32(next.y * next.y)) + f32(next.z * next.z))));
  Quaternion unit;
  unit.w = f32(next.w / length); unit.x = f32(next.x / length);
  unit.y = f32(next.y / length); unit.z = f32(next.z / length);
  return matrixFromQuaternion(unit);
}

// ---------------------------------------------------------------- orientation-integration.ts

static void integratePosition(Body& body, double seconds) {
  body.position.x = f32(body.position.x + f32(body.linearVelocity.x * seconds));
  body.position.y = f32(body.position.y + f32(body.linearVelocity.y * seconds));
  body.position.z = f32(body.position.z + f32(body.linearVelocity.z * seconds));
}

void integrateVehicleRailOrientation(Vehicle& vehicle, double seconds) {
  integratePosition(vehicle.body, seconds);
  Runtime& runtime = vehicle.runtime;
  Body& body = vehicle.body;
  if (!runtime.hasRailFrame) fail("full3D integration has no valid rail frame");
  const Mat3 railFrame = runtime.railFrame;
  const Vec3 angularVelocity = angularVelocityInRouteBasis(body.angularVelocity);
  if (runtime.motionMode == 3) {
    runtime.railRelativeOrientation = integrateOrientation(runtime.railRelativeOrientation, angularVelocity, seconds);
    setBodyBasis(body, multiplyMatrices(railFrame, runtime.railRelativeOrientation));
    return;
  }
  const Mat3 worldOrientation = integrateOrientation(bodyBasisMatrix(body), angularVelocity, seconds);
  setBodyBasis(body, worldOrientation);
  runtime.railRelativeOrientation = multiplyMatrices(transposeMatrix(railFrame), worldOrientation);
}

void integrateVehicleRoadOrientation(Vehicle& vehicle, double seconds) {
  Runtime& runtime = vehicle.runtime;
  Body& body = vehicle.body;
  integratePosition(body, seconds);
  if (vehicleVisualScaleMode(vehicle) == 1) {
    body.angularVelocity.x = 0;
    body.angularVelocity.z = -0.0;
  }
  // Native TW 1.3570 0xa297cb–0xa297f7 allows free rotation in modes 4 and 6.
  const bool freeOrientation = runtime.freeOrientationLatch || runtime.motionMode == 4 || runtime.motionMode == 6;
  const Mat3 originalBasis = bodyBasisMatrix(body);
  for (int attempt = 0; attempt < 5; attempt += 1) {
    const Mat3 candidate = integrateOrientation(originalBasis, angularVelocityInRouteBasis(body.angularVelocity), seconds);
    if (freeOrientation || candidate.r[2].z >= f32(0.5) || attempt == 4) {
      setBodyBasis(body, candidate);
      return;
    }
    if (attempt < 3) {
      body.angularVelocity.x = f32(body.angularVelocity.x * f32(0.1));
      body.angularVelocity.z = f32(body.angularVelocity.z * f32(0.1));
    } else {
      body.angularVelocity.x = 0;
      body.angularVelocity.z = -0.0;
    }
  }
}

}  // namespace kart
