import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { applyAirborneForces, applySuspensionForce, type SurfaceForceContext } from '../driving/surface-forces';
import { returnVehicleToRoad, type RailTransitionContext } from '../driving/rail-transitions';
import { integrateVehicleRoadOrientation, type OrientationIntegrationContext } from '../driving/orientation-integration';
import { resolveVehicleTrackCollision, applyHighContactAngularResponse,
  applyWallContactAngularResponse, type TrackCollisionContext } from '../driving/track-collision';
import { vehiclePhysicsParameters, type PhysicsParameterSpec } from '../driving/physics-parameters';
import { bundledVehicleSpecCatalog } from './bundled';

type Vec = [number, number, number];
interface Contact {
  label: string; normal: Vec; velocity: Vec; angularVelocity: Vec;
  right: Vec; up: Vec; forward: Vec; input: Vec; drifting: number;
  expectedVelocity: Vec; expectedAngularVelocity: Vec;
}
interface Surface {
  label: string; mass: number; gravity: Vec; halfExtents: [number, number];
  up: Vec; force: Vec; torque: Vec; normals: Vec[]; hit: number[];
  compression: number[]; compressionDelta: number[]; seconds: number;
  expectedCoefficients: Vec; expectedMassGravityForce: number;
  expectedForce: Vec; expectedTorque: Vec;
}
interface PairBody {
  mass: number; halfWidth: number; halfLength: number; scaleX: number; scaleY: number;
  position: Vec; velocity: Vec; angularVelocity: Vec; rotation: Vec[];
}
interface Pair {
  label: string; a: PairBody; b: PairBody; expectedLinear: Vec; expectedAngular: Vec; expectedStrength: number;
}
interface Airborne {
  label: string; mass: number; gravity: Vec; gravityDivisor: number; motionMode: number;
  freeOrientationLatch: number; angularVelocity: Vec; up: Vec; right: Vec; forward: Vec;
  force: Vec; torque: Vec; expectedForce: Vec; expectedTorque: Vec;
}
interface RoadReturn {
  mode: number; timer: number; seconds: number; ordinaryRoad: boolean;
  expectedMode: number; expectedTimer: number; expectedReset: boolean;
}
const fixture = JSON.parse(readFileSync(new URL('./fixtures/pc-native-kernels.json', import.meta.url), 'utf8')) as {
  gravity: number; contacts: Contact[]; surfaces: Surface[]; pairs: Pair[];
  airborne: Airborne[]; roadReturns: RoadReturn[];
};
const vector = ([x, y, z]: readonly number[] = [0, 0, 0]) => ({ x: x!, y: y!, z: z! });
const values = (v: { x: number; y: number; z: number }) => [v.x, v.y, v.z];
function exact(actual: number[], expected: number[], label: string): void {
  // A reflected coordinate can turn +0 into -0; they have identical motion.
  assert.deepEqual(actual.map(n => n || 0), expected.map(n => n || 0), label);
}

test('wall, sloped contact and steering responses match 160 original x86 executions', () => {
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
    resolveVehicleTrackCollision(context, { queryObb: () => [{ normal: vector(row.normal) }] },
      { forward: row.input[0], rawSteer: row.input[1], steeringInverted: Boolean(row.input[2]) });
    exact(values(context.body.linearVelocity), row.expectedVelocity, `${row.label}: linear velocity`);
    exact(values(context.body.angularVelocity), row.expectedAngularVelocity, `${row.label}: angular velocity`);
  }
});

test('56 native airborne cases include gravity divisors and mode-4 orientation recovery', () => {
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

test('native return-mode handling restores mode 4 and waits for the same road/timer conditions', () => {
  for (const row of fixture.roadReturns) {
    const context: RailTransitionContext = {
      body: { position: vector(), up: vector([0, 1, 0]) },
      wheels: { grounded: true, roadDescriptor: row.ordinaryRoad ? { road: { attributes: [] } } : undefined },
      runtime: { motionMode: row.mode, bodySpeed: 0, railCaptureDelay: 0, railCaptureTimeout: 0,
        railRelativeOrientation: [], railScalar0: 0, railScalar1: 0, railScalar2: 0,
        railBadGeometryTimer: 0, stagedExternalForce: vector(), railReturnTimer: row.timer, railResetRequest: false },
    };
    returnVehicleToRoad(context, row.seconds, { rayQuery: () => undefined });
    assert.equal(context.runtime.motionMode, row.expectedMode, JSON.stringify(row));
    assert.equal(context.runtime.railReturnTimer, row.expectedTimer, JSON.stringify(row));
    assert.equal(context.runtime.railResetRequest, row.expectedReset, JSON.stringify(row));
  }
});

test('native mode-4 free rotation survives road integration until the return reset', () => {
  const scenario = (mode: number): OrientationIntegrationContext => ({
    body: { position: vector(), linearVelocity: vector([2, 3, 4]),
      right: vector([-1, 0, 0]), up: vector([0, -1, 0]), forward: vector([0, 0, -1]),
      angularVelocity: vector([1.2, .3, -.7]) },
    runtime: { motionMode: mode, railRelativeOrientation: [vector([1, 0, 0]), vector([0, 1, 0]), vector([0, 0, 1])],
      freeOrientationLatch: false },
    visualScaleMode: () => 0,
  });
  const mode4 = scenario(4), mode6 = scenario(6), ordinary = scenario(0);
  for (const context of [mode4, mode6, ordinary]) integrateVehicleRoadOrientation(context, Math.fround(.002));
  assert.deepEqual(mode4.body, mode6.body);
  assert.deepEqual(mode4.body.angularVelocity, vector([1.2, .3, -.7]));
  assert.notDeepEqual(mode4.body.angularVelocity, ordinary.body.angularVelocity);
});

test('car-pair linear and angular impulses match 40 original x86 executions', () => {
  const world = readFileSync(new URL('../generated/world.js', import.meta.url), 'utf8');
  const start = world.indexOf('const m2 = Math.fround,');
  const end = world.indexOf('const Nd =', start);
  assert.ok(start > 0 && end > start);
  // Compare the actual runtime kernel; both sides receive an established
  // overlap, so geometry detection is excluded from this arithmetic oracle.
  const impulse = new Function('Li0', `${world.slice(start, end)}\nreturn Pi0;`)(() => true);
  const body = (row: PairBody) => ({ ...row, position: vector(row.position), velocity: vector(row.velocity),
    angularVelocity: vector(row.angularVelocity), rotation: row.rotation.map(vector) });
  for (const row of fixture.pairs) {
    const actual = impulse(body(row.a), body(row.b), 1);
    assert.ok(actual, row.label);
    exact(values(actual.linear), row.expectedLinear, `${row.label}: linear impulse`);
    exact(values(actual.angular), row.expectedAngular, `${row.label}: angular impulse`);
    assert.equal(actual.strength, row.expectedStrength, `${row.label}: strength`);
  }
});

test('gravity, spring setup and full wheel-force method match 40 original x86 executions', () => {
  assert.equal(fixture.gravity, -58.80000305175781);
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
