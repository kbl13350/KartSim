// Ports of client/src/driving/{wheel-probe,wheel-recovery,special-road,collision-geometry,track-collision,
// collision-events,automatic-reset}.ts
#include "vehicle.h"
#include "item_effects.h"
#include "track.h"

namespace kart {

static const double wheelCorners[4][2] = { { 1, 1 }, { -1, 1 }, { 1, -1 }, { -1, -1 } };

// ---------------------------------------------------------------- wheel-probe.ts

static const double wheelHeight = f32(0.5);

void probeVehicleWheels(Vehicle& vehicle, Track& track, bool roadOnly) {
  Runtime& runtime = vehicle.runtime;
  Wheels& wheels = vehicle.wheels;
  Scratch& scratch = vehicle.scratch;
  Body& body = vehicle.body;
  const bool wasWorkingContact = runtime.contactWorking;
  for (int wheel = 0; wheel < 4; wheel += 1) scratch.oldCompression[wheel] = wheels.compression[wheel];
  runtime.contactWorking = false;
  wheels.grounded = false;
  for (int wheel = 0; wheel < 4; wheel += 1) wheels.hit[wheel] = false;
  wheels.averageNormal.x = 0;
  wheels.averageNormal.y = 0;
  wheels.averageNormal.z = 0;
  wheels.roadDescriptor = nullptr;
  wheels.railContactDescriptor = nullptr;
  wheels.auxiliaryDirection = vec(0, 1, 0);
  wheels.obstacleRayHit = false;

  int contacts = 0;
  const bool unscaledShape = vehicle.scaleX() == 1 && vehicle.scaleY() == 1 && vehicle.rawHeight() == 1;
  const double wheelPosition = f32(unscaledShape
    ? vehicle.tuning.wheelPosition
    : f32(vehicle.tuning.wheelPosition) * f32(vehicle.scaleY()));
  Vec3& side = scratch.v0;
  setScaled(scratch.v4, body.right, f32(vehicle.rawHalfWidth));
  setScaled(side, scratch.v4, wheelPosition);
  Vec3& forward = scratch.v1;
  setScaled(scratch.v4, body.forward, f32(vehicle.rawHalfLength));
  setScaled(forward, scratch.v4, wheelPosition);

  for (int wheel = 0; wheel < 4; wheel += 1) {
    const double sideSign = wheelCorners[wheel][0], forwardSign = wheelCorners[wheel][1];
    Vec3& origin = scratch.v2;
    setScaled(scratch.v4, body.up, wheelHeight);
    origin.x = f32(body.position.x + scratch.v4.x);
    origin.y = f32(body.position.y + scratch.v4.y);
    origin.z = f32(body.position.z + scratch.v4.z);
    setScaled(scratch.v4, side, sideSign);
    addTo(origin, scratch.v4);
    setScaled(scratch.v4, forward, forwardSign);
    addTo(origin, scratch.v4);
    Vec3& direction = scratch.v3;
    setScaled(direction, body.up, f32(-2 * wheelHeight));
    const bool specialContact = runtime.mrContact || runtime.hwContact;
    const RayHit* hit = track.rayQuery(origin, direction, specialContact ? !roadOnly : roadOnly);
    if (!hit) {
      wheels.compression[wheel] = 0;
      wheels.compressionDelta[wheel] = 0;
      wheels.normals[wheel] = vec(0, 0, 0);
      continue;
    }

    wheels.hit[wheel] = true;
    wheels.grounded = true;
    runtime.contactWorking = true;
    wheels.obstacleRayHit = hit->obstacleSource == true;
    contacts += 1;
    wheels.normals[wheel] = hit->normal;
    addTo(wheels.averageNormal, hit->normal);
    if (!wheels.railContactDescriptor && hit->roadDescriptor && hit->roadDescriptor->railTruthy())
      wheels.railContactDescriptor = hit->roadDescriptor;
    if (!wheels.roadDescriptor) {
      wheels.roadDescriptor = hit->roadDescriptor;
      wheels.auxiliaryDirection = hit->auxiliaryDirection;
    }
    const double penetration = f32(roadDot(hit->point, body.up) - f32(roadDot(body.position, body.up) - wheelHeight));
    const double adjusted = vehicleVisualScaleMode(vehicle) == 1 ? f32(penetration + f32(0.001)) : penetration;
    const double compression = js::min(f32(2 * wheelHeight), js::max(0, adjusted));
    wheels.compression[wheel] = compression;
    wheels.compressionDelta[wheel] = f32(compression - scratch.oldCompression[wheel]);
    if (wheel == 0) addTo(wheels.surfaceVelocity, hit->surfaceVelocity);
  }

  if (contacts > 0) {
    wheels.averageNormal.x = f32(wheels.averageNormal.x / f32(contacts));
    wheels.averageNormal.y = f32(wheels.averageNormal.y / f32(contacts));
    wheels.averageNormal.z = f32(wheels.averageNormal.z / f32(contacts));
  }
  runtime.contactRisingEdge = wheels.grounded && !wasWorkingContact;
  runtime.landingMotionTrigger = runtime.landingMotionTrigger || runtime.contactRisingEdge;
  runtime.shockWaveRequest = runtime.shockWaveRequest || runtime.contactRisingEdge;
  if (contacts > 2) runtime.freeOrientationLatch = false;
}

// ---------------------------------------------------------------- wheel-recovery.ts

static const double widthInset = f32(0.800000011920929);
static const double originLift = f32(0.5);
static const double restoredVerticalSpeed = f32(0.18000000715255737);

void recoverUnconfirmedWheelContacts(Vehicle& vehicle, Track& track) {
  if (!vehicle.wheels.grounded) return;
  int contacts = 0;
  for (int wheel = 0; wheel < 4; wheel += 1) if (vehicle.wheels.hit[wheel]) contacts += 1;
  if (contacts == 0 || contacts == 4) return;

  Vec3& origin = vehicle.scratch.v0;
  Vec3& offset = vehicle.scratch.v1;
  Vec3& direction = vehicle.scratch.v2;
  direction.x = 0;
  direction.y = f32(-2);
  direction.z = -0.0;

  for (int wheel = 0; wheel < 4; wheel += 1) {
    if (vehicle.wheels.hit[wheel]) continue;
    const double widthSign = wheelCorners[wheel][0], lengthSign = wheelCorners[wheel][1];
    origin.x = vehicle.body.position.x;
    origin.y = vehicle.body.position.y;
    origin.z = vehicle.body.position.z;
    setScaled(offset, vehicle.body.right, vehicle.rawHalfWidth);
    scaleBy(offset, widthSign);
    scaleBy(offset, widthInset);
    addTo(origin, offset);
    setScaled(offset, vehicle.body.forward, vehicle.rawHalfLength);
    scaleBy(offset, lengthSign);
    scaleBy(offset, widthInset);
    addTo(origin, offset);
    setScaled(offset, vehicle.body.up, originLift);
    addTo(origin, offset);
    origin.y = f32(origin.y + f32(1));
    if (track.rayQuery(origin, direction, false)) contacts += 1;
  }

  if (contacts == 4)
    vehicle.body.linearVelocity.y = f32(vehicle.body.linearVelocity.y + restoredVerticalSpeed);
}

// ---------------------------------------------------------------- special-road.ts

static const double bodyHalfHeight = f32(0.5);
static const double rayWidth = f32(0.800000011920929);
static const double standardGravity = f32(-58.80000305175781);
static const double roadGravity = f32(-9.800000190734863);

static void sumInto(Vec3& target, const Vec3& left, const Vec3& right) {
  const double x = f32(left.x + right.x), y = f32(left.y + right.y), z = f32(left.z + right.z);
  target.x = x; target.y = y; target.z = z;
}

static Vec3 normalizedOrOnes(const Vec3& value) {
  const double magnitude = roadLength(value);
  return magnitude == 0 ? vec(1, 1, 1) : vec(f32(value.x / magnitude), f32(value.y / magnitude), f32(value.z / magnitude));
}

void scanSpecialRoadSurfaces(Vehicle& vehicle, Track& track) {
  if (!scanSpecialRoadStrip(vehicle, track, true, f32(-2))) scanSpecialRoadStrip(vehicle, track, false, f32(-10));
}

/** `magnet` true scans the "MR" prefix, false the "HW" prefix. */
bool scanSpecialRoadStrip(Vehicle& vehicle, Track& track, bool magnet, double rayLength) {
  Body& body = vehicle.body;
  Wheels& wheels = vehicle.wheels;
  Runtime& runtime = vehicle.runtime;
  Scratch& scratch = vehicle.scratch;
  Vec3& right = scratch.v0; Vec3& forward = scratch.v1; Vec3& up = scratch.v2;
  right = body.right;
  forward = body.forward;
  up = body.up;
  Vec3& halfUp = scratch.v3;
  setScaled(halfUp, up, bodyHalfHeight);
  Vec3& probeOrigin = scratch.v4;
  setScaled(scratch.v11, forward, vehicle.rawHalfLength);
  setScaled(scratch.v11, scratch.v11, rayWidth);
  sumInto(probeOrigin, body.position, scratch.v11);
  addTo(probeOrigin, halfUp);
  Vec3& initialRay = scratch.v10;
  setScaled(initialRay, halfUp, f32(-2));
  const RayHit* initialHit = track.rayQuery(probeOrigin, initialRay, true);
  if (initialHit) wheels.roadDescriptor = initialHit->roadDescriptor;
  const RoadDesc* descriptor = wheels.roadDescriptor;
  const char16_t first = magnet ? u'M' : u'H', second = magnet ? u'R' : u'W';
  const bool matches = descriptor && descriptor->hasSurface && descriptor->surface.length() >= 2 &&
    descriptor->surface[0] == first && descriptor->surface[1] == second;
  if (!matches) {
    if (magnet) runtime.mrContact = false;
    else runtime.hwContact = false;
    runtime.gravity = vec(0, standardGravity, -0.0);
    return false;
  }

  runtime.contactWorking = true;
  if (magnet) runtime.mrContact = true;
  else runtime.hwContact = true;
  runtime.specialNormal = vec(0, 0, -0.0);
  const int sampleCount = runtime.cachedDisplaySpeedKmh <= 50 ? 25
    : runtime.cachedDisplaySpeedKmh <= 100 ? 18
      : runtime.cachedDisplaySpeedKmh <= 180 ? 14 : 10;
  Vec3& halfWidth = scratch.v5;
  setScaled(halfWidth, right, vehicle.rawHalfWidth);
  setScaled(halfWidth, halfWidth, rayWidth);
  Vec3& halfLength = scratch.v6;
  setScaled(halfLength, forward, vehicle.rawHalfLength);
  setScaled(halfLength, halfLength, rayWidth);
  Vec3& center = scratch.v7;
  sumInto(center, body.position, halfUp);
  Vec3& samplingRay = scratch.v8;
  setScaled(samplingRay, halfUp, rayLength);
  const double increment = f32(f32(2) / f32(sampleCount - 1));
  int hits = 0;
  for (int sample = 0; sample < sampleCount; sample += 1) {
    const double along = f32(increment * f32(sample));
    const double forwardWeight = f32(f32(along * f32(-1)) + f32(1));
    const double sideWeight = sample % 2 == 0 ? f32(along - f32(1)) : forwardWeight;
    Vec3& sampleOrigin = scratch.v9;
    setScaled(scratch.v10, halfLength, forwardWeight);
    sumInto(sampleOrigin, center, scratch.v10);
    setScaled(scratch.v11, halfWidth, sideWeight);
    addTo(sampleOrigin, scratch.v11);
    const RayHit* hit = track.rayQuery(sampleOrigin, samplingRay, true);
    if (hit) {
      addTo(runtime.specialNormal, hit->normal);
      hits += 1;
    }
  }
  if (hits != 0) {
    runtime.specialNormal.x = f32(runtime.specialNormal.x / f32(hits));
    runtime.specialNormal.y = f32(runtime.specialNormal.y / f32(hits));
    runtime.specialNormal.z = f32(runtime.specialNormal.z / f32(hits));
    body.up = runtime.specialNormal;
    body.forward = crossed(right, runtime.specialNormal);
    if (!magnet) body.right = normalizedOrOnes(crossed(runtime.specialNormal, body.forward));
    runtime.gravity = vec(
      f32(f32(runtime.specialNormal.x * roadGravity) * f32(6)),
      f32(f32(runtime.specialNormal.y * roadGravity) * f32(6)),
      f32(f32(runtime.specialNormal.z * roadGravity) * f32(6)));
  }
  return true;
}

// ---------------------------------------------------------------- collision-geometry.ts

static inline double projectVertex(double x, double z, double y, const Vec3& axis, bool flipSecondAxis) {
  const double ax = f32(flipSecondAxis ? -axis.x : axis.x);
  const double az = f32(flipSecondAxis ? axis.z : -axis.z);
  const double ay = f32(flipSecondAxis ? -axis.y : axis.y);
  return f32(f32(f32(ax * x) + f32(az * z)) + f32(ay * y));
}

static inline bool intervalsSeparated(double minA, double maxA, double limit) {
  const double low = maxA > minA ? minA : maxA;
  const double high = maxA > minA ? maxA : minA;
  return low > limit || -limit > high;
}

static inline bool edgeAgainstX(double edgeY, double edgeZ, double ay, double az, double by, double bz, double boxY, double boxZ) {
  return intervalsSeparated(
    f32(f32(edgeZ * ay) - f32(edgeY * az)),
    f32(f32(edgeZ * by) - f32(edgeY * bz)),
    f32(f32(js::abs(edgeZ) * boxY) + f32(js::abs(edgeY) * boxZ)));
}

static inline bool edgeAgainstY(double edgeX, double edgeZ, double ax, double az, double bx, double bz, double boxX, double boxZ) {
  return intervalsSeparated(
    f32(f32(-edgeZ * ax) + f32(edgeX * az)),
    f32(f32(-edgeZ * bx) + f32(edgeX * bz)),
    f32(f32(js::abs(edgeZ) * boxX) + f32(js::abs(edgeX) * boxZ)));
}

static inline bool edgeAgainstZ(double edgeX, double edgeY, double ax, double ay, double bx, double by, double boxX, double boxY) {
  return intervalsSeparated(
    f32(f32(edgeY * ax) - f32(edgeX * ay)),
    f32(f32(edgeY * bx) - f32(edgeX * by)),
    f32(f32(js::abs(edgeY) * boxX) + f32(js::abs(edgeX) * boxY)));
}

static inline double dotF32(double x, double y, double z, double otherX, double otherY, double otherZ) {
  return f32(f32(f32(x * otherX) + f32(y * otherY)) + f32(z * otherZ));
}

static bool projectedTriangleIntersectsBox(
  double ax, double ay, double az, double bx, double by, double bz, double cx, double cy, double cz,
  double halfX, double halfY, double halfZ) {
  const double edgeAbX = f32(bx - ax), edgeAbY = f32(by - ay), edgeAbZ = f32(bz - az);
  const double edgeBcX = f32(cx - bx), edgeBcY = f32(cy - by), edgeBcZ = f32(cz - bz);
  const double edgeCaX = f32(ax - cx), edgeCaY = f32(ay - cy), edgeCaZ = f32(az - cz);
  if (
    edgeAgainstX(edgeAbY, edgeAbZ, ay, az, cy, cz, halfY, halfZ) ||
    edgeAgainstY(edgeAbX, edgeAbZ, ax, az, cx, cz, halfX, halfZ) ||
    edgeAgainstZ(edgeAbX, edgeAbY, bx, by, cx, cy, halfX, halfY) ||
    edgeAgainstX(edgeBcY, edgeBcZ, ay, az, cy, cz, halfY, halfZ) ||
    edgeAgainstY(edgeBcX, edgeBcZ, ax, az, cx, cz, halfX, halfZ) ||
    edgeAgainstZ(edgeBcX, edgeBcY, ax, ay, bx, by, halfX, halfY) ||
    edgeAgainstX(edgeCaY, edgeCaZ, ay, az, by, bz, halfY, halfZ) ||
    edgeAgainstY(edgeCaX, edgeCaZ, ax, az, bx, bz, halfX, halfZ) ||
    edgeAgainstZ(edgeCaX, edgeCaY, bx, by, cx, cy, halfX, halfY) ||
    js::min(ax, bx, cx) > halfX || -halfX > js::max(ax, bx, cx) ||
    js::min(ay, by, cy) > halfY || -halfY > js::max(ay, by, cy) ||
    js::min(az, bz, cz) > halfZ || -halfZ > js::max(az, bz, cz)
  ) return false;
  const double normalX = f32(f32(edgeAbY * edgeBcZ) - f32(edgeAbZ * edgeBcY));
  const double normalY = f32(f32(edgeAbZ * edgeBcX) - f32(edgeAbX * edgeBcZ));
  const double normalZ = f32(f32(edgeAbX * edgeBcY) - f32(edgeAbY * edgeBcX));
  const double planeOffset = -dotF32(normalX, normalY, normalZ, ax, ay, az);
  const double nearX = normalX > 0 ? -halfX : halfX;
  const double nearY = normalY > 0 ? -halfY : halfY;
  const double nearZ = normalZ > 0 ? -halfZ : halfZ;
  return f32(dotF32(normalX, normalY, normalZ, nearX, nearY, nearZ) + planeOffset) > 0
    ? false
    : f32(dotF32(normalX, normalY, normalZ, -nearX, -nearY, -nearZ) + planeOffset) >= 0;
}

bool triangleIntersectsOrientedBox(const Vec3& a, const Vec3& b, const Vec3& c, const ObbBox& box) {
  const Vec3& firstAxis = box.axes[0]; const Vec3& secondAxis = box.axes[1]; const Vec3& thirdAxis = box.axes[2];
  const double centerX = f32(box.center.x), centerY = f32(box.center.y), centerZ = f32(-box.center.z);
  const double ax = f32(f32(a.x) - centerX), az = f32(f32(-a.z) - centerZ), ay = f32(f32(a.y) - centerY);
  const double bx = f32(f32(b.x) - centerX), bz = f32(f32(-b.z) - centerZ), by = f32(f32(b.y) - centerY);
  const double cx = f32(f32(c.x) - centerX), cz = f32(f32(-c.z) - centerZ), cy = f32(f32(c.y) - centerY);
  const double halfX = f32(box.halfExtents[0]), halfY = f32(box.halfExtents[1]), halfZ = f32(box.halfExtents[2]);
  // The JavaScript tests thirteen separating axes joined by ||, none with a side effect, so their order does not
  // change the answer. The three on the box's own axes are tried here first, one axis at a time: they are the
  // cheapest and they dismiss nearly every triangle that is not next to the kart.
  const double firstA = projectVertex(ax, az, ay, firstAxis, false);
  const double firstB = projectVertex(bx, bz, by, firstAxis, false);
  const double firstC = projectVertex(cx, cz, cy, firstAxis, false);
  if (js::min(firstA, firstB, firstC) > halfX || -halfX > js::max(firstA, firstB, firstC)) return false;
  const double secondA = projectVertex(ax, az, ay, secondAxis, true);
  const double secondB = projectVertex(bx, bz, by, secondAxis, true);
  const double secondC = projectVertex(cx, cz, cy, secondAxis, true);
  if (js::min(secondA, secondB, secondC) > halfY || -halfY > js::max(secondA, secondB, secondC)) return false;
  const double thirdA = projectVertex(ax, az, ay, thirdAxis, false);
  const double thirdB = projectVertex(bx, bz, by, thirdAxis, false);
  const double thirdC = projectVertex(cx, cz, cy, thirdAxis, false);
  if (js::min(thirdA, thirdB, thirdC) > halfZ || -halfZ > js::max(thirdA, thirdB, thirdC)) return false;
  return projectedTriangleIntersectsBox(firstA, secondA, thirdA, firstB, secondB, thirdB, firstC, secondC, thirdC,
    halfX, halfY, halfZ);
}

static inline double transformedCoordinate(double a, double b, double c, double x, double y, double z, double offset) {
  return f32(f32(f32(f32(a * x) + f32(b * y)) + f32(c * z)) + offset);
}

void orientedBoxBounds(const ObbBox& box, double* bounds) {
  const Vec3& axisX = box.axes[0]; const Vec3& axisY = box.axes[1]; const Vec3& axisZ = box.axes[2];
  const double halfX = f32(box.halfExtents[0]);
  const double halfY = f32(box.halfExtents[1]);
  const double halfZ = f32(box.halfExtents[2]);
  const double centerX = f32(box.center.x);
  const double centerY = f32(-box.center.z);
  const double centerZ = f32(box.center.y);
  const double xX = f32(axisX.x), xY = f32(-axisY.x), xZ = f32(axisZ.x);
  const double yX = f32(-axisX.z), yY = f32(axisY.z), yZ = f32(-axisZ.z);
  const double zX = f32(axisX.y), zY = f32(-axisY.y), zZ = f32(axisZ.y);
  for (int corner = 0; corner < 8; corner++) {
    const double x = corner & 4 ? halfX : -halfX;
    const double y = corner & 2 ? halfY : -halfY;
    const double z = corner & 1 ? halfZ : -halfZ;
    const double worldX = transformedCoordinate(xX, xY, xZ, x, y, z, centerX);
    const double worldY = transformedCoordinate(yX, yY, yZ, x, y, z, centerY);
    const double worldZ = transformedCoordinate(zX, zY, zZ, x, y, z, centerZ);
    if (corner == 0) {
      bounds[0] = bounds[3] = worldX;
      bounds[1] = bounds[4] = worldY;
      bounds[2] = bounds[5] = worldZ;
    } else {
      if (bounds[0] > worldX) bounds[0] = worldX;
      if (bounds[1] > worldY) bounds[1] = worldY;
      if (bounds[2] > worldZ) bounds[2] = worldZ;
      if (worldX > bounds[3]) bounds[3] = worldX;
      if (worldY > bounds[4]) bounds[4] = worldY;
      if (worldZ > bounds[5]) bounds[5] = worldZ;
    }
  }
}

// ---------------------------------------------------------------- track-collision.ts

static void fillPrimaryBox(Vehicle& vehicle, double verticalOffset) {
  Body& body = vehicle.body;
  Scratch& scratch = vehicle.scratch;
  ObbBox& box = scratch.obb;
  scratch.v0.x = f32(body.up.x * verticalOffset);
  scratch.v0.y = f32(body.up.y * verticalOffset);
  scratch.v0.z = f32(body.up.z * verticalOffset);
  box.center.x = f32(body.position.x + scratch.v0.x);
  box.center.y = f32(body.position.y + scratch.v0.y);
  box.center.z = f32(body.position.z + scratch.v0.z);
  box.axes[0] = body.right;
  box.axes[1] = body.forward;
  box.axes[2] = body.up;
  box.halfExtents[0] = f32(vehicle.rawHalfWidth * vehicle.scaleX());
  box.halfExtents[1] = f32(vehicle.rawHalfLength * vehicle.scaleY());
  box.halfExtents[2] = f32(f32(0.699999988079071) * verticalOffset);
}

/** The low wall response shared by the track and the obstacle resolver, up to and including `recoil.y = 0`. */
static Vec3 wallRecoil(Runtime& runtime, const Vec3& incoming, const Vec3& lateralVelocity, double* impactOut) {
  const double impact = roadLength(incoming);
  if (impact > f32(10)) runtime.strongLateralCollision = true;
  runtime.collisionMotionHit = true;
  runtime.collisionMotionStrength = js::max(runtime.collisionMotionStrength, impact);
  runtime.collisionAudioStrength = js::max(runtime.collisionAudioStrength, impact);
  const double slideSpeed = roadLength(lateralVelocity);
  const double lateralRecoil = js::min(f32(f32(1.5) * impact), f32(f32(0.6000000238418579) * slideSpeed));
  const Vec3 slideDirection = slideSpeed > 0
    ? vec(f32(lateralVelocity.x / slideSpeed), f32(lateralVelocity.y / slideSpeed), f32(lateralVelocity.z / slideSpeed))
    : vec();
  Vec3 recoil = subtracted(scaled(incoming, f32(-1.5)), scaled(slideDirection, lateralRecoil));
  recoil.y = 0;
  *impactOut = impact;
  return recoil;
}

PrimaryResult resolveVehicleTrackCollision(Vehicle& vehicle, Track& track, const DrivingInput& input) {
  bool responseHit = false;
  bool lowHit = false;
  Body& body = vehicle.body;
  Runtime& runtime = vehicle.runtime;
  const double rawHeight = vehicle.rawHeight();
  const double verticalOffset = rawHeight > 1 ? f32(f32(0.4) * rawHeight) : rawHeight;
  fillPrimaryBox(vehicle, verticalOffset);

  const std::vector<Vec3>& hits = track.queryObb(vehicle.scratch.obb);
  for (size_t index = 0; index < hits.size(); index++) {
    const Vec3 normal = scaled(hits[index], 1);
    const double incidentSpeed = roadDot(normal, body.linearVelocity);
    if (incidentSpeed >= 0) continue;
    const Vec3 incoming = scaled(normal, incidentSpeed);
    const Vec3 lateralVelocity = subtracted(body.linearVelocity, incoming);
    responseHit = true;
    runtime.steeringEnvelope = 0;
    if (normal.y > f32(0.65) || runtime.mrContact || runtime.hwContact) {
      const double rebound = f32(f32(0.699999988079071) * js::abs(roadDot(body.forward, normal)));
      body.linearVelocity = subtracted(lateralVelocity, scaled(incoming, rebound));
      runtime.collisionResponseMagnitudeB6C = roadLength(incoming);
      applyHighContactAngularResponse(vehicle, normal);
      captureVehicleRail(vehicle, 0, track);
      continue;
    }

    lowHit = true;
    countVehicleResultCrash(vehicle);
    preserveDriftChargeAfterCollision(vehicle, true);
    double impact = 0;
    Vec3 recoil = wallRecoil(runtime, incoming, lateralVelocity, &impact);

    if (roadDot(body.linearVelocity, body.linearVelocity) < f32(100) &&
        !runtime.activeDrift && vehicle.wheels.grounded && input.forward == 1 &&
        (input.rawSteer == 1 || input.rawSteer == -1)) {
      const Vec3 backward = scaled(body.forward, -1);
      const double backwardLength = roadLength(backward);
      const Vec3 backwardDirection = vec(f32(backward.x / backwardLength),
        f32(backward.y / backwardLength), f32(backward.z / backwardLength));
      double alignment = roadDot(normal, backwardDirection);
      double turnAmplifier;
      if (roadDot(normal, scaled(body.right, input.rawSteer)) >= 0) {
        turnAmplifier = f32(f32(alignment * alignment) * alignment);
      } else {
        alignment = f32(2 - alignment);
        turnAmplifier = js::max(alignment, f32(1.5));
      }
      const double steeringScale = f32(f32(f32(3) * alignment) + f32(1));
      const Vec3 incomingDirection = vec(f32(incoming.x / impact), f32(incoming.y / impact), f32(incoming.z / impact));
      subFrom(recoil, scaled(incomingDirection, steeringScale));
      const double steer = input.rawSteer * (input.steeringInverted ? -1 : 1);
      addTo(recoil, scaled(scaled(body.right, steeringScale), steer));
      body.angularVelocity.y = f32(body.angularVelocity.y + f32(f32(f32(f32(6) * turnAmplifier) + f32(2)) * steer));
      runtime.steeringCollisionAudioGain = f32(
        f32(js::max(alignment, f32(1)) * f32(0.30000001192092896)) + f32(0.10000000149011612));
    }
    addTo(body.linearVelocity, recoil);
    applyWallContactAngularResponse(vehicle, normal);
  }
  PrimaryResult& result = vehicle.scratch.primaryResult;
  result.responseHit = responseHit;
  result.lowHit = lowHit;
  return result;
}

bool resolveVehicleObstacleCollisions(Vehicle& vehicle, Track& track) {
  vehicle.giantObstacleLowHit = false;
  Runtime& runtime = vehicle.runtime;
  if (runtime.obstacleSuppressionLatch) return false;
  ObbBox& box = makeSecondaryCollisionBox(vehicle);
  bool responseHit = false;
  bool positiveDirection = false;
  bool negativeDirection = false;
  const std::vector<ObstacleHit>& hits = track.queryObstacleObb(box);
  for (size_t index = 0; index < hits.size(); index++) {
    const ObstacleHit& obstacle = hits[index];
    const Vec3 normal = scaled(obstacle.normal, 1);
    const Vec3 motion = scaled(obstacle.motion, f32(obstacle.velFactor));
    const bool drivenIntoSurface = f32(f32(motion.x * normal.x) + f32(motion.z * normal.z)) < -0.7;
    const Vec3 velocity = vehicle.body.linearVelocity;
    bool resolved = false;
    Vec3 incoming, lateralVelocity;
    if (drivenIntoSurface) {
      if (roadDot(normal, velocity) < 0) {
        const Vec3 halfVelocity = scaled(velocity, 0.5);
        incoming = scaled(normal, roadDot(normal, halfVelocity));
        lateralVelocity = subtracted(halfVelocity, incoming);
        resolved = true;
      }
    } else {
      const Vec3 relativeVelocity = subtracted(velocity, scaled(motion, 1.6180000305175781));
      if (roadDot(normal, relativeVelocity) < 0) {
        incoming = scaled(normal, roadDot(normal, relativeVelocity));
        lateralVelocity = subtracted(velocity, incoming);
        resolved = true;
      }
    }
    if (resolved) {
      responseHit = true;
      if (normal.y > 0.6499999761581421) {
        const double rebound = f32(f32(0.699999988079071) * js::abs(roadDot(normal, vehicle.body.forward)));
        vehicle.body.linearVelocity = subtracted(lateralVelocity, scaled(incoming, rebound));
        runtime.collisionResponseMagnitudeB6C = roadLength(incoming);
        applyHighContactAngularResponse(vehicle, normal);
        captureVehicleRail(vehicle, 0, track);
      } else {
        vehicle.giantObstacleLowHit = true;
        preserveDriftChargeAfterCollision(vehicle, false);
        double impact = 0;
        const Vec3 recoil = wallRecoil(runtime, incoming, lateralVelocity, &impact);
        addTo(vehicle.body.linearVelocity, recoil);
        applyWallContactAngularResponse(vehicle, normal);
      }
      runtime.steeringEnvelope = 0;
    }
    if (obstacle.pressMode == 1) {
      activateHardCollisionPress(vehicle);
      continue;
    }
    if (obstacle.pressMode == 2) {
      if ((motion.z > 0 && motion.x == 0 && motion.y == 0) || (motion.x < 0 && motion.z == 0 && motion.y == 0)) positiveDirection = true;
      if ((motion.z < 0 && motion.x == 0 && motion.y == 0) || (motion.x > 0 && motion.z == 0 && motion.y == 0)) negativeDirection = true;
      if (motion.y < -50 && motion.x < f32(0.01) && motion.z == 0) {
        if (vehicleVisualScaleMode(vehicle) == 0) activateDirectionalCollisionPress(vehicle, 1);
      } else if ((js::abs(motion.x) > 0 || js::abs(motion.z) > 0) &&
                 positiveDirection && negativeDirection && vehicleVisualScaleMode(vehicle) == 0) {
        activateDirectionalCollisionPress(vehicle, 2);
      }
    }
  }
  return responseHit;
}

void applyHighContactAngularResponse(Vehicle& vehicle, const Vec3& normal) {
  const Vec3& up = vehicle.body.up;
  const Vec3 axis = vec(
    f32(f32(normal.y * up.z) - f32(normal.z * up.y)),
    f32(f32(normal.z * up.x) - f32(normal.x * up.z)),
    f32(f32(normal.x * up.y) - f32(normal.y * up.x)));
  vehicle.body.angularVelocity.x = f32(vehicle.body.angularVelocity.x - f32(roadDot(axis, vehicle.body.right) * f32(0.1)));
  vehicle.body.angularVelocity.z = f32(vehicle.body.angularVelocity.z - f32(roadDot(axis, vehicle.body.forward) * f32(0.1)));
}

void applyWallContactAngularResponse(Vehicle& vehicle, const Vec3& normal) {
  const double forwardContact = roadDot(normal, vehicle.body.forward);
  const double rightContact = roadDot(normal, vehicle.body.right);
  const double halfImpact = js::abs(f32(roadDot(normal, vehicle.body.linearVelocity) * f32(0.5)));
  // The CN client caps this at 30; the web release had 50.
  const double impulseScale = js::min(f32(30), js::max(f32(1), halfImpact));
  const double yaw = js::abs(f32(forwardContact * f32(0.8))) <= js::abs(rightContact)
    ? f32(f32(forwardContact * (rightContact <= 0 ? f32(1) : f32(-1))) * impulseScale)
    : f32(f32(rightContact * (forwardContact <= 0 ? f32(-1) : f32(1))) * impulseScale);
  const Vec3 impulse = vec(0, yaw, 0);
  if (roadDot(impulse, vehicle.body.angularVelocity) <= 1) addTo(vehicle.body.angularVelocity, impulse);
}

// ---------------------------------------------------------------- collision-events.ts

void countVehicleResultCrash(Vehicle& vehicle) {
  Runtime& runtime = vehicle.runtime;
  if (runtime.raceMotionLocked) return;
  const double now = static_cast<double>(js::toUint32(runtime.currentUpdateMs));
  if (runtime.resultCrashAnchorMs != 4294967295.0 &&
      static_cast<double>(js::toUint32(now - runtime.resultCrashAnchorMs)) <= 2000) return;
  runtime.resultCrashCount = static_cast<double>(js::toUint32(runtime.resultCrashCount + 1));
  runtime.resultCrashAnchorMs = now;
}

void resolveVehicleTrackEvents(Vehicle& vehicle, Track& track) {
  const double now = static_cast<double>(js::toUint32(js::trunc(vehicle.runtime.currentUpdateMs)));
  const std::vector<TrackEvent>& events = track.queryEventObb(makeSecondaryCollisionBox(vehicle), now);
  for (size_t index = 0; index < events.size(); index++) {
    const TrackEvent& event = events[index];
    if (event.hasScalePercent && !triggerVehicleEventScale(vehicle, event.scalePercent))
      fail("a track event scale is outside the proven set");
    if (event.hasGravity && !triggerVehicleEventGravity(vehicle, event.gravity))
      fail("a track event gravity is outside the proven set");
  }
}

ObbBox& makeSecondaryCollisionBox(Vehicle& vehicle) {
  const double height = f32(vehicle.rawHeight());
  Body& body = vehicle.body;
  Scratch& scratch = vehicle.scratch;
  scratch.v0.x = f32(body.up.x * height);
  scratch.v0.y = f32(body.up.y * height);
  scratch.v0.z = f32(body.up.z * height);
  ObbBox& box = scratch.obb;
  box.center.x = f32(body.position.x + scratch.v0.x);
  box.center.y = f32(body.position.y + scratch.v0.y);
  box.center.z = f32(body.position.z + scratch.v0.z);
  box.axes[0] = body.right;
  box.axes[1] = body.forward;
  box.axes[2] = body.up;
  box.halfExtents[0] = f32(vehicle.rawHalfWidth * vehicle.scaleX());
  box.halfExtents[1] = f32(vehicle.rawHalfLength * vehicle.scaleY());
  box.halfExtents[2] = f32(f32(0.699999988079071) * height);
  return box;
}

void updateVehicleCollisionGaugeOwners(Vehicle& vehicle, bool contactHit) {
  if (!vehicle.runtime.collisionMotionHit && !contactHit) return;
  beginWallGaugeWindow(vehicle);
  beginInstantWallChargeWindow(vehicle, vehicle.runtime.currentUpdateMs);
}

// ---------------------------------------------------------------- automatic-reset.ts

void updatePrimaryCollisionResetTimers(Vehicle& vehicle, const PrimaryResult& collision, double seconds) {
  vehicle.runtime.automaticResetLowCollisionTime = advanceCollisionResetTimer(vehicle,
    vehicle.runtime.automaticResetLowCollisionTime, !collision.responseHit || !collision.lowHit, seconds, f32(1));
  vehicle.runtime.automaticResetHighCollisionTime = advanceCollisionResetTimer(vehicle,
    vehicle.runtime.automaticResetHighCollisionTime, !collision.responseHit || collision.lowHit, seconds, f32(1));
}

void updateObstacleCollisionResetTimer(Vehicle& vehicle, bool collided, double seconds) {
  vehicle.runtime.automaticResetObstacleTime = advanceCollisionResetTimer(vehicle,
    vehicle.runtime.automaticResetObstacleTime, !collided, seconds, f32(0.4));
}

double advanceCollisionResetTimer(Vehicle& vehicle, double elapsed, bool interrupted, double seconds, double threshold) {
  if (interrupted) return 0;
  const double next = f32(elapsed + seconds);
  if (next > threshold) vehicle.runtime.automaticResetRequest = true;
  return next;
}

void activateDirectionalCollisionPress(Vehicle& vehicle, double mode) {
  vehicle.runtime.pressState = mode;
  setVehicleVisualScaleMode(vehicle, mode);
  vehicle.runtime.obstacleSuppressionRemainingMs = 2000;
  vehicle.runtime.automaticResetRequest = true;
  if (vehicle.itemEffects) vehicle.itemEffects->requestCrushReset();
}

void activateHardCollisionPress(Vehicle& vehicle) {
  vehicle.runtime.pressState = 1;
  setVehicleVisualScaleMode(vehicle, 1);
  vehicle.runtime.obstacleSuppressionRemainingMs = 500;
  vehicle.runtime.pressProtected1C0 = true;
  clearVector(vehicle.body.linearVelocity);
  clearVector(vehicle.body.angularVelocity);
  vehicle.runtime.collisionResponseMagnitudeB6C = 0;
  vehicle.runtime.obstacleSuppressionLatch = true;
}

}  // namespace kart
