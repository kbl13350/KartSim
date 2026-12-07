import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { applyAirborneForces, applySuspensionForce, type SurfaceForceContext } from '../driving/surface-forces';
import { applyLongitudinalForce, applyVelocityDrag, integrateVehicleVelocity,
  type ContinuousMotionContext } from '../driving/continuous-motion';
import { applySteeringTireForces, type SteeringTireContext } from '../driving/steering-tires';
import { accumulateDriftCharge, type DriftGaugeContext } from '../driving/drift-gauge';
import { resolveVehicleTrackCollision, applyHighContactAngularResponse,
  applyWallContactAngularResponse, type TrackCollisionContext } from '../driving/track-collision';
import { vehiclePhysicsParameters, type PhysicsParameterSpec } from '../driving/physics-parameters';
import { bundledVehicleSpecCatalog } from './bundled';

// Expected values are outputs of the CN client's own x86-64 code
// (tools/pc-physics/extract-cn-native-oracle.py), one call per case.
type Vec = [number, number, number];
interface Contact {
  label: string; normal: Vec; velocity: Vec; angularVelocity: Vec;
  right: Vec; up: Vec; forward: Vec; input: Vec; drifting: number;
  expectedVelocity: Vec; expectedAngularVelocity: Vec;
  expectedResponseHit: boolean; expectedLowHit: boolean;
}
interface Surface {
  label: string; mass: number; gravity: Vec; halfExtents: [number, number];
  up: Vec; force: Vec; torque: Vec; normals: Vec[]; hit: number[];
  compression: number[]; compressionDelta: number[]; seconds: number;
  expectedCoefficients: Vec; expectedMassGravityForce: number;
  expectedForce: Vec; expectedTorque: Vec;
}
interface Airborne {
  label: string; mass: number; gravity: Vec; gravityDivisor: number; motionMode: number;
  freeOrientationLatch: number; angularVelocity: Vec; up: Vec; right: Vec; forward: Vec;
  force: Vec; torque: Vec; expectedForce: Vec; expectedTorque: Vec;
}
interface Integration {
  label: string; mass: number; velocity: Vec; angularVelocity: Vec; force: Vec; torque: Vec;
  extraForce: Vec; seconds: number; expectedVelocity: Vec; expectedAngularVelocity: Vec;
}
interface Drive {
  label: string; seconds: number; input: { forward: number; reverse: number };
  right: Vec; up: Vec; forward: Vec; averageNormal: Vec; velocity: Vec; force: Vec;
  tuning: Record<string, number>; runtime: Record<string, number>;
  expectedForce: Vec; expectedVelocity: Vec; expectedReverseAccumulator: number;
}
interface Drag {
  label: string; airFriction: number; liveDragFactor: number; dragScale: number;
  velocity: Vec; angularVelocity: Vec; force: Vec; torque: Vec; grounded: number; full3DRail: number;
  expectedForce: Vec; expectedTorque: Vec;
}
interface Steer {
  label: string; seconds: number;
  input: { rawSteer: number; steeringInverted: number; forward: number };
  right: Vec; up: Vec; forward: Vec; angularVelocity: Vec; force: Vec; torque: Vec;
  tuning: Record<string, number>; runtime: Record<string, number>;
  expectedForce: Vec; expectedTorque: Vec; expectedRuntime: Record<string, number>;
}
interface Gauge {
  label: string; seconds: number; localRightSpeed: number; full3DRail: number;
  driftGaugeElapsed: number; pendingGauge: number; driftGaugeFactor: number;
  chargerEnabled: number; chargerActive: number;
  suppliedElapsed: number; expectedPendingGauge: number;
}
const fixture = JSON.parse(readFileSync(new URL('./fixtures/cn-native-kernels.json', import.meta.url), 'utf8')) as {
  gravity: number; contacts: Contact[]; surfaces: Surface[]; airborne: Airborne[];
  integrations: Integration[]; drives: Drive[]; drags: Drag[]; steers: Steer[]; gauges: Gauge[];
  tireRoadTable: number[];
};
const vector = ([x, y, z]: readonly number[] = [0, 0, 0]) => ({ x: x!, y: y!, z: z! });
const values = (v: { x: number; y: number; z: number }) => [v.x, v.y, v.z];
// A reflected coordinate can turn +0 into -0; they have identical motion.
const same = (actual: number[], expected: number[]) =>
  actual.every((n, index) => (n || 0) === (expected[index] || 0));
function exact(actual: number[], expected: number[], label: string): void {
  assert.deepEqual(actual.map(n => n || 0), expected.map(n => n || 0), label);
}

test('wall, sloped contact and steering responses match 240 CN x86-64 executions', () => {
  assert.equal(fixture.contacts.length, 240);
  let pastYawCap = 0;
  for (const row of fixture.contacts) {
    const context: TrackCollisionContext = {
      collisionShape: { rawHeight: 1, rawHalfWidth: .98, rawHalfLength: 1.32, scaleX: 1, scaleY: 1 },
      body: { position: vector(), right: vector(row.right), up: vector(row.up), forward: vector(row.forward),
        linearVelocity: vector(row.velocity), angularVelocity: vector(row.angularVelocity) },
      wheels: { grounded: true },
      scratch: { v0: vector(), obb: { center: vector(), axes: [], halfExtents: [] },
        primaryResult: { responseHit: false, lowHit: false } },
      runtime: { steeringEnvelope: 0, mrContact: false, hwContact: false,
        collisionResponseMagnitudeB6C: 0, strongLateralCollision: false,
        collisionMotionHit: false, collisionMotionStrength: 0, collisionAudioStrength: 0,
        activeDrift: Boolean(row.drifting), steeringCollisionAudioGain: 0 },
      captureRail() {}, countOrdinaryResultCrash() {}, applyCollisionDriftGaugePreserve() {},
      applyHighObstacleAngularResponse(normal) { applyHighContactAngularResponse(this, normal); },
      applyWallObstacleAngularResponse(normal) { applyWallContactAngularResponse(this, normal); },
    };
    const result = resolveVehicleTrackCollision(context, { queryObb: () => [{ normal: vector(row.normal) }] },
      { forward: row.input[0], rawSteer: row.input[1], steeringInverted: Boolean(row.input[2]) });
    exact(values(context.body.linearVelocity), row.expectedVelocity, `${row.label}: linear velocity`);
    exact(values(context.body.angularVelocity), row.expectedAngularVelocity, `${row.label}: angular velocity`);
    assert.equal(result.responseHit, row.expectedResponseHit, `${row.label}: response hit`);
    assert.equal(result.lowHit, row.expectedLowHit, `${row.label}: low hit`);
    // The wall yaw impulse scale is half the wall-normal speed left after the
    // response, capped at 30. The 80 cases at up to 260 m/s per axis are there
    // to cross that cap, which no kart speed reaches.
    const velocity = context.body.linearVelocity;
    if (result.lowHit && Math.abs((row.normal[0] * velocity.x + row.normal[1] * velocity.y +
        row.normal[2] * velocity.z) * .5) > 30) pastYawCap += 1;
  }
  assert.ok(pastYawCap >= 4, 'the cases must cross the wall yaw cap');
});

test('56 CN airborne cases include gravity divisors and mode-4 orientation recovery', () => {
  assert.equal(fixture.airborne.length, 56);
  for (const row of fixture.airborne) {
    const context: SurfaceForceContext = {
      body: { up: vector(row.up), right: vector(row.right), forward: vector(row.forward),
        angularVelocity: vector(row.angularVelocity) },
      wheels: { hit: [], compression: [], compressionDelta: [], normals: [] },
      collisionShape: { rawHalfWidth: .98, rawHalfLength: 1.32 }, tuning: { mass: row.mass },
      runtime: { gravity: vector(row.gravity), gravityDivisor: row.gravityDivisor,
        freeOrientationLatch: Boolean(row.freeOrientationLatch), motionMode: row.motionMode },
      scratch: { v0: vector(), v1: vector(), v2: vector(), v3: vector(),
        v4: vector(), v5: vector(), v6: vector(), v7: vector() },
    };
    const force = vector(row.force), torque = vector(row.torque);
    applyAirborneForces(context, force, torque);
    exact(values(force), row.expectedForce, `${row.label}: airborne force`);
    exact(values(torque), row.expectedTorque, `${row.label}: recovery torque`);
  }
});

test('gravity, spring setup and the wheel-force function match 40 CN x86-64 executions', () => {
  assert.equal(fixture.gravity, -58.80000305175781);
  assert.equal(fixture.surfaces.length, 40);
  const base = bundledVehicleSpecCatalog().lookup(1336, 7).spec;
  for (const row of fixture.surfaces) {
    const tuning = vehiclePhysicsParameters({ ...base, mass: row.mass } as unknown as PhysicsParameterSpec,
      { autoChargeLowSpeed: 100, driftGaugeReset: true, wheelPosition: .85 }, 5);
    exact([tuning.suspensionSpring!, tuning.suspensionPositiveDamping!, tuning.suspensionNegativeDamping!],
      row.expectedCoefficients, `${row.label}: spring coefficients`);
    assert.equal(Math.fround(row.mass * Math.fround(9.8)), row.expectedMassGravityForce);
    const context: SurfaceForceContext = {
      body: { up: vector(row.up), right: vector([1, 0, 0]), forward: vector([0, 0, -1]), angularVelocity: vector() },
      wheels: { hit: row.hit.map(Boolean), compression: row.compression,
        compressionDelta: row.compressionDelta, normals: row.normals.map(vector) },
      collisionShape: { rawHalfWidth: row.halfExtents[0], rawHalfLength: row.halfExtents[1] },
      tuning: { mass: row.mass },
      runtime: { suspensionSpring: tuning.suspensionSpring, suspensionPositiveDamping: tuning.suspensionPositiveDamping,
        suspensionNegativeDamping: tuning.suspensionNegativeDamping, gravity: vector(row.gravity),
        gravityDivisor: 1, freeOrientationLatch: false, motionMode: 0 },
      scratch: { v0: vector(), v1: vector(), v2: vector(), v3: vector(),
        v4: vector(), v5: vector(), v6: vector(), v7: vector() },
    };
    const force = vector(row.force), torque = vector(row.torque);
    applySuspensionForce(context, row.seconds, force, torque);
    exact(values(force), row.expectedForce, `${row.label}: force`);
    exact(values(torque), row.expectedTorque, `${row.label}: torque`);
  }
});

test('velocity integration matches 80 CN x86-64 executions', () => {
  assert.equal(fixture.integrations.length, 80);
  for (const row of fixture.integrations) {
    const context = {
      body: { linearVelocity: vector(row.velocity), angularVelocity: vector(row.angularVelocity) },
      tuning: { mass: row.mass },
      scratch: { v0: vector(), v1: vector(), v2: vector(), v3: vector() },
    } as unknown as ContinuousMotionContext;
    integrateVehicleVelocity(context, row.seconds, vector(row.force), vector(row.torque), vector(row.extraForce));
    exact(values(context.body.linearVelocity), row.expectedVelocity, `${row.label}: linear velocity`);
    exact(values(context.body.angularVelocity), row.expectedAngularVelocity, `${row.label}: angular velocity`);
  }
});

test('drive, boost, reverse and brake force match 400 CN x86-64 executions', () => {
  assert.equal(fixture.drives.length, 400);
  let changed = 0;
  for (const row of fixture.drives) {
    const context = {
      body: { linearVelocity: vector(row.velocity), angularVelocity: vector(),
        forward: vector(row.forward), right: vector(row.right), up: vector(row.up) },
      wheels: { grounded: true, averageNormal: vector(row.averageNormal) },
      tuning: { ...row.tuning, airFriction: 3 },
      runtime: { ...row.runtime, hwContact: false, specialNormal: vector(),
        raceMotionLocked: false, pressProtected1C0: false, liveDragFactor: .7, dragScale: 1, catchupDragScale: 1,
        instantAccelerationActive: Boolean(row.runtime.instantAccelerationActive),
        oneSubstepDrift: Boolean(row.runtime.oneSubstepDrift), activeDrift: Boolean(row.runtime.activeDrift),
        massGravityForce: Math.fround(row.tuning.mass! * Math.fround(9.8)) },
      scratch: { v0: vector(), v1: vector(), v2: vector(), v3: vector() },
      speedRaceMode: { kind: 'speed' },
    } as unknown as ContinuousMotionContext;
    const force = vector(row.force);
    applyLongitudinalForce(context, row.seconds, row.input, force);
    exact(values(force), row.expectedForce, `${row.label}: force`);
    exact(values(context.body.linearVelocity), row.expectedVelocity, `${row.label}: velocity`);
    assert.equal(context.runtime.reverseAccumulator, row.expectedReverseAccumulator, `${row.label}: reverse timer`);
    if (!same(row.expectedForce, row.force)) changed += 1;
  }
  assert.ok(changed > 300, 'the cases must exercise the force');
});

test('air and road drag match 120 CN x86-64 executions', () => {
  assert.equal(fixture.drags.length, 120);
  for (const row of fixture.drags) {
    const context = {
      body: { linearVelocity: vector(row.velocity), angularVelocity: vector(row.angularVelocity) },
      wheels: { grounded: Boolean(row.grounded) }, tuning: { airFriction: row.airFriction },
      // The CN function has one drag scale; the catch-up scale exists only here.
      runtime: { liveDragFactor: row.liveDragFactor, dragScale: row.dragScale, catchupDragScale: 1 },
      scratch: { v0: vector(), v1: vector(), v2: vector(), v3: vector() },
    } as unknown as ContinuousMotionContext;
    const force = vector(row.force), torque = vector(row.torque);
    applyVelocityDrag(context, force, torque, Boolean(row.full3DRail));
    exact(values(force), row.expectedForce, `${row.label}: force`);
    exact(values(torque), row.expectedTorque, `${row.label}: torque`);
  }
});

test('steering, tire grip and drift transitions match 600 CN x86-64 executions', () => {
  assert.equal(fixture.steers.length, 600);
  // The six tire rows as the CN constructor writes them.
  assert.deepEqual(fixture.tireRoadTable.map(Math.fround), [
    120, 0, 0, 1, 0, 0, 1, 1, 1, 1, 1, 120, 0, 0, 1, 0, 0, 1, 1, 1, 1, 1,
    340, -1, -1, 1, 0, 0, 1, .6, 1, 1, 1, 120, 0, 0, 1, 0, 0, 1, .85, 1, 1, 1,
    180, 0, 0, .5, 0, 0, 1, .6, 1, 1, 1, 120, -2, -2, 1, 0, 0, 1, 1, 1, 1, 1].map(Math.fround));
  let triggerCases = 0;
  for (const row of fixture.steers) {
    const start = row.runtime;
    const context = {
      tuning: { ...row.tuning, motorcycleType: 0 },
      runtime: { driveSteeringSuppressed: false, massGravityForce: Math.fround(row.tuning.mass! * Math.fround(9.8)),
        localForwardSpeed: start.localForwardSpeed, localRightSpeed: start.localRightSpeed,
        // The CN function has one steering scale; the catch-up scale exists only here.
        steeringExponentialScale: start.steeringExponentialScale, catchupSteeringScale: 1,
        steeringEnvelope: start.steeringEnvelope, steeringAngle: 0,
        oneSubstepDrift: Boolean(start.oneSubstepDrift), activeDrift: Boolean(start.activeDrift),
        triggerPhase: Boolean(start.triggerPhase), triggerTimer: start.triggerTimer,
        triggerRawSteer: start.triggerRawSteer, driftDecay: start.driftDecay,
        driftTailLatch: false, driftGaugeWindow: false, driftGaugeElapsed: 0, pendingGauge: 0,
        driftLifecycleB50: 0, driftLifecycleB44: 0, physicsState: 0, stateRemainingMs: 0,
        tireTransient: 0, tireEnvelope: 0, tireEnvelopeRate: 0, roadTransient: 0,
        currentUpdateMs: 100000, motorcycleDriftTimestampMs: 0, motorcycleTransientTorque: 0,
        bodySpeed: start.bodySpeed, forwardOneShot: false },
      body: { angularVelocity: vector(row.angularVelocity), right: vector(row.right),
        forward: vector(row.forward), up: vector(row.up) },
      wheels: {}, scratch: { v0: vector() }, state: { motorcyclePresentation: 0 },
      speedRaceMode: { kind: 'speed' }, commitDriftGauge() {},
    } as unknown as SteeringTireContext;
    const force = vector(row.force), torque = vector(row.torque);
    applySteeringTireForces(context, row.seconds, { rawSteer: row.input.rawSteer,
      steeringInverted: Boolean(row.input.steeringInverted), forward: row.input.forward }, force, torque);
    const expected = row.expectedRuntime, runtime = context.runtime;
    assert.equal(runtime.steeringAngle, expected.steeringAngle, `${row.label}: steering angle`);
    assert.equal(runtime.steeringEnvelope, expected.steeringEnvelope, `${row.label}: steering envelope`);
    assert.equal(Number(runtime.oneSubstepDrift), expected.oneSubstepDrift, `${row.label}: first drift slice`);
    assert.equal(Number(runtime.activeDrift), expected.activeDrift, `${row.label}: active drift`);
    assert.equal(Number(runtime.triggerPhase), expected.triggerPhase, `${row.label}: trigger phase`);
    assert.equal(runtime.triggerTimer, expected.triggerTimer, `${row.label}: trigger timer`);
    assert.equal(runtime.triggerRawSteer, expected.triggerRawSteer, `${row.label}: trigger steer`);
    assert.equal(runtime.driftDecay, expected.driftDecay, `${row.label}: drift decay`);
    exact(values(force), row.expectedForce, `${row.label}: force`);
    exact(values(torque), row.expectedTorque, `${row.label}: torque`);
    if (start.triggerPhase) triggerCases += 1;
  }
  // The trigger phase is where the product order of the rear grip matters.
  assert.equal(triggerCases, 200);
});

test('drift gauge weighting and accumulation match 200 CN x86-64 executions', () => {
  assert.equal(fixture.gauges.length, 200);
  for (const row of fixture.gauges) {
    const context = {
      wheels: { grounded: true }, speedRaceMode: { kind: 'speed' },
      tuning: { driftMaxGauge: 3000, driftGaugeFactor: row.driftGaugeFactor, driftGaugeReset: true,
        driftGaguePreservePercent: .6 },
      runtime: { driftGaugeWindow: true, localForwardSpeed: 30, localRightSpeed: row.localRightSpeed,
        pendingGauge: row.pendingGauge, committedGauge: 0, driftGaugeElapsed: row.driftGaugeElapsed,
        chargerEnabled: Boolean(row.chargerEnabled), chargerActive: Boolean(row.chargerActive),
        driftTailLatch: false, tachometerGaugePreserveMarker: false, lastCommittedPending: 0,
        driftLifecycleB50: 0, driftLifecycleB44: 0, physicsState: 0 },
      accumulateTeamGauge() {},
    } as unknown as DriftGaugeContext;
    accumulateDriftCharge(context, row.seconds, Boolean(row.full3DRail));
    // The slip charge and this window time come from a virtualized block of
    // the CN function that is not on disk; the extractor supplied them.
    assert.equal(context.runtime.driftGaugeElapsed, row.suppliedElapsed, `${row.label}: window time`);
    assert.equal(context.runtime.pendingGauge, row.expectedPendingGauge, `${row.label}: pending gauge`);
  }
});
