import assert from 'node:assert/strict';
import { COLUMNS, S } from '../race/race-format.mjs';
import { CRASH_IMPACT, KartEvents, RESTING_WHEEL_COMPRESSION, RouteFollower, fillVehicleContext, vehicleContext } from './extras-state.mjs';

const row = values => { const made = COLUMNS.map(() => 0); for (const [name, value] of Object.entries(values)) made[S[name]] = value; return made; };
const road = { roadDescriptor: { road: { attributes: [{ name: 'dust', value: 'desertdust' }] } } };

// A race recorded from the simulation: the wheels' own compression, the recorded speeds and the drift flag.
const native = fillVehicleContext(vehicleContext(), row({ x: 1, y: 2, z: 3, rightX: 1, upY: 1, forwardZ: 1, vx: 4, vy: 5, vz: 6, kmh: 180,
  forwardSpeed: 50, drifting: 1, wheel0: 0.4, wheel1: 0.45, wheel2: 0.62, wheel3: 0.58, scaleX: 1, scaleY: 1, scaleZ: 1 }), road);
assert.deepEqual(native.body.position, { x: 1, y: 2, z: 3 });
assert.deepEqual([native.body.right.x, native.body.up.y, native.body.forward.z], [1, 1, 1]);
assert.deepEqual(native.body.linearVelocity, { x: 4, y: 5, z: 6 });
assert.deepEqual(native.wheels.compression, [0.4, 0.45, 0.62, 0.58]);
assert.equal(native.wheels.roadDescriptor, road.roadDescriptor, 'the road under the kart, for its surface and its dust');
assert.deepEqual([native.state.drifting, native.runtime.contactWorking, native.runtime.cachedDisplaySpeedKmh, native.runtime.localForwardSpeed],
  [true, true, 180, 50]);
// The same kart off the ground: no contact, so no marks, smoke or dust.
assert.equal(fillVehicleContext(vehicleContext(), row({ wheel2: 0.1, wheel3: 0.1, drifting: 1 }), undefined).runtime.contactWorking, false);

// A KSV recording has no wheel data. On the ground it gets the resting compression, which is the baseline the
// game's skid marks compare with, so a drift leaves marks; in the air it stays at zero and leaves none.
const ksv = fillVehicleContext(vehicleContext(), row({ drifting: 1, kmh: 200, forwardSpeed: 200 }), road);
assert.deepEqual(ksv.wheels.compression, Array(4).fill(RESTING_WHEEL_COMPRESSION));
assert.equal(ksv.driftVisualView.wheelCompressionBaseline, RESTING_WHEEL_COMPRESSION);
assert.deepEqual(fillVehicleContext(vehicleContext(), row({ drifting: 1 }), undefined).wheels.compression, [0, 0, 0, 0]);
assert.deepEqual(ksv.state.visualScale, { x: 1, y: 1, z: 1 }, 'a row without a scale is a kart of ordinary size');
// One context is reused: a later row replaces everything the earlier one set.
const reused = fillVehicleContext(native, row({ x: 9 }), undefined);
assert.equal(reused, native);
assert.deepEqual([reused.body.position.x, reused.state.drifting, reused.wheels.roadDescriptor, reused.runtime.contactWorking], [9, false, undefined, false]);

// One-shot events come from the replay's counters: each landing and each hard wall hit once.
const events = new KartEvents();
assert.deepEqual(events.read(row({ landingSequence: 3, collisionSequence: 2, collisionStrength: 40 })), { landed: false, crashed: false },
  'the first row after a start or a seek only sets the counters');
assert.deepEqual(events.read(row({ landingSequence: 3, collisionSequence: 2, collisionStrength: 40 })), { landed: false, crashed: false });
assert.deepEqual(events.read(row({ landingSequence: 4, collisionSequence: 2 })), { landed: true, crashed: false });
assert.deepEqual(events.read(row({ landingSequence: 4, collisionSequence: 3, collisionStrength: CRASH_IMPACT + 0.5 })), { landed: false, crashed: true });
assert.deepEqual(events.read(row({ landingSequence: 4, collisionSequence: 4, collisionStrength: CRASH_IMPACT })), { landed: false, crashed: false },
  'a wall brushed no harder than the game\'s threshold throws no sparks');
events.reset();
assert.deepEqual(events.read(row({ landingSequence: 9, collisionSequence: 9, collisionStrength: 99 })), { landed: false, crashed: false });

// The camera's shake and wave follow the stretch of track the watched kart is on.
const effect = () => ({ active: 0, log: [], enter() { this.active++; this.log.push('enter'); }, leave() { this.active = 0; this.log.push('leave'); } });
function track(surfaces) {
  // Sections along x, ten metres each; a tag is emitted on every change of surface, as the game's updateRoute does.
  const states = new Map(), at = position => Math.max(0, Math.min(surfaces.length - 1, Math.floor(position.x / 10)));
  return { states, fail: false,
    resetRouteState(key, position) { states.set(key, { section: surfaces.length - 1 }); },
    associateRoute(key, position) { states.get(key).section = at(position); return true; },
    currentRouteSurface(key) { return surfaces[states.get(key).section]; },
    updateRoute(key, previous, current, onTag) {
      if (this.fail) { this.fail = false; throw new Error('route cycle'); }
      const state = states.get(key), next = at(current), direction = next >= state.section ? 'next' : 'prev';
      while (state.section !== next) {
        const from = surfaces[state.section];
        state.section += next > state.section ? 1 : -1;
        const to = surfaces[state.section];
        if (from !== to && from) onTag(`${from}:out:${direction}`);
        if (from !== to && to) onTag(`${to}:in:${direction}`);
      }
    } };
}
const family = tag => tag.replace(/:(?:in|out):(?:next|prev)$/, '');
const shake = effect(), wave = effect();
const world = track(['', 'shake3,2100', 'shake3,2100', '', 'wave0,130,8,0', 'zoomOut20.100']);
const route = new RouteFollower(world, shake, wave, family);
assert.equal(route.update({ x: 5, y: 0, z: 0 }), '', 'the first position finds the kart on the track');
assert.equal(shake.active + wave.active, 0);
assert.equal(route.update({ x: 15, y: 0, z: 0 }), 'shake3,2100');
assert.equal(shake.active, 1, 'driving into a shake stretch starts the shake');
assert.equal(route.update({ x: 25, y: 0, z: 0 }), 'shake3,2100');
assert.equal(shake.active, 1, 'the next section of the same stretch does not start it again');
assert.equal(route.update({ x: 35, y: 0, z: 0 }), '');
assert.equal(shake.active, 0, 'and leaving it ends it');
assert.equal(route.update({ x: 45, y: 0, z: 0 }), 'wave0,130,8,0');
assert.deepEqual([shake.active, wave.active], [0, 1]);
assert.equal(route.update({ x: 55, y: 0, z: 0 }), 'zoomOut20.100', 'other labels are passed on for the camera\'s zoom stretches');
assert.equal(wave.active, 0);
// A seek or another watched kart: start again where the kart is. Inside a stretch the effect is already on.
assert.equal(route.reset({ x: 22, y: 0, z: 0 }), 'shake3,2100');
assert.deepEqual([shake.active, wave.active], [1, 0]);
assert.equal(route.reset({ x: 2, y: 0, z: 0 }), '');
assert.equal(shake.active, 0);
// A recorded jump the route cannot follow: the kart is found again instead of the replay stopping.
world.fail = true;
assert.equal(route.update({ x: 44, y: 0, z: 0 }), 'wave0,130,8,0');
assert.equal(wave.active, 1);
// A track whose route cannot place the kart at all: no effect, no error.
const lost = new RouteFollower({ resetRouteState() { throw new Error('no sections'); } }, effect(), effect(), family);
assert.equal(lost.update({ x: 0, y: 0, z: 0 }), '');
console.log('PASS replay rows become what the game\'s drift, dust, landing, crash and camera effects ask for');
