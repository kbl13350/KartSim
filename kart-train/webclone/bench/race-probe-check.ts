// Integration checks: requires real track resources and an installed upstream client.
import assert from "node:assert/strict";
import { KartEnv, isGlitchedRouteRewind } from "./kartenv";
import { RaceProbe, PackCatchup, PackSlipstreams, resolvePackCollisions } from "./race-probe-core";

const [track] = process.argv.slice(2);
if (!track) throw Error("usage: race-probe-check.mjs <track.1s>");
assert.equal(isGlitchedRouteRewind(2238.2, 2162.8, 1.4, 1.3), true,
  "a forward-moving kart must survive an overlapping gate's section-length rewind");
assert.equal(isGlitchedRouteRewind(2238.2, 2162.8, 1.4, -1.3), false,
  "a real reverse across a gate must still end the lap");
assert.equal(isGlitchedRouteRewind(100, 95, 1.4, 1.3), false,
  "small projection jitter stays with the trainer's tolerance");
const shared = new KartEnv({ track, param: "", laps: 2 });
const a = new RaceProbe(shared, false, false, false), b = new RaceProbe(shared, false, false, false);
assert.equal(new Set(a.envs.map(e => e.world)).size, 1);
assert.equal(new Set(a.envs.map(e => e.v)).size, 8);
assert.equal(new Set(a.envs.map(e => JSON.stringify(e.v.body.position))).size, 8);
const original = new KartEnv({ track: "", param: "", laps: 2, share: shared });
original.reset();
assert.deepEqual(original.obs(false), a.envs[0].obs(false));
for (let tick = 0; tick < 120; tick++) {
  const keys = Array.from({ length: 8 }, () => ({ up: true }));
  a.step(keys); b.step(keys); original.step(keys[0]);
}
assert.deepEqual(a.envs.map(e => e.obs(false)), b.envs.map(e => e.obs(false)));
assert.deepEqual(original.obs(false), a.envs[0].obs(false));
assert.equal(a.contacts, 0);
assert.equal(new Set(a.envs.map(e => e.now)).size, 1);
assert.throws(() => a.step([]), /exactly 8/);
const solo = new RaceProbe(shared, false, false, false, 1);
assert.equal(solo.envs.length, 1);
solo.step([{ up: true }]);
assert.throws(() => solo.step([{}, {}]), /exactly 1/);

// Force two cars into an approaching contact. Test actual impulse application, plus no-contact and
// finished-car exclusions; merely sharing a road or observing close cars cannot satisfy these checks.
const pair = new RaceProbe(shared);
const first = pair.envs[0], second = pair.envs[1];
const p = first.v.body.position, right = first.v.body.right;
second.v.body.position = { x: p.x + right.x * 0.5, y: p.y + right.y * 0.5, z: p.z + right.z * 0.5 };
Object.assign(first.v.body.linearVelocity, { x: right.x * 5, y: right.y * 5, z: right.z * 5 });
Object.assign(second.v.body.linearVelocity, { x: -right.x * 5, y: -right.y * 5, z: -right.z * 5 });
assert.ok(first.v.networkCollisionState().active);
const before = structuredClone(first.v.body.linearVelocity);
const initialMotion = [first, second].map(e => ({ velocity: structuredClone(e.v.body.linearVelocity),
  angular: structuredClone(e.v.body.angularVelocity) }));
const impactEvents: { slot: number; strength: number }[] = [];
assert.equal(resolvePackCollisions([first, second], true,
  (slot, strength) => impactEvents.push({ slot, strength })), 1);
assert.notDeepEqual(first.v.body.linearVelocity, before);
assert.equal(first.v.runtime.collisionMotionHit, true);
assert.equal(second.v.runtime.collisionMotionHit, true);
assert.deepEqual(impactEvents.map(event => event.slot), [0, 1]);
assert.ok(impactEvents.every(event => event.strength > 0), 'both contacts supply real solver impact strengths');
assert.equal(first.v.consumeCollisionAudioStrength(), 0,
  'native pair response does not supply wall audio; recording must retain pair impact events separately');
assert.ok(Number.isFinite(first.v.body.linearVelocity.x));
// The frozen pair snapshot makes collision response independent of which kart is visited first.
const forwardResult = [first, second].map(e => structuredClone(e.v.body.linearVelocity));
[first, second].forEach((env, i) => {
  Object.assign(env.v.body.linearVelocity, initialMotion[i].velocity);
  Object.assign(env.v.body.angularVelocity, initialMotion[i].angular);
});
assert.equal(resolvePackCollisions([second, first]), 1);
assert.deepEqual([first, second].map(e => e.v.body.linearVelocity), forwardResult);
second.done = "finished";
assert.equal(resolvePackCollisions([first, second]), 0);
second.done = "";
second.v.body.position = { x: p.x + 100, y: p.y, z: p.z + 100 };
assert.equal(resolvePackCollisions([first, second]), 0);

// Follow an actual moving peer trail long enough to activate the original controller.
const drafting = new RaceProbe(shared, false, true), pack = new PackSlipstreams();
drafting.envs.forEach((env, slot) => { if (slot > 1) env.done = "finished"; });
for (let tick = 0; tick < 210; tick++) {
  drafting.envs.slice(0, 2).forEach((env, slot) => {
    env.now = 10480 + tick * 16;
    Object.assign(env.v.body.position, { x: tick * .64 + slot * 12.8, y: 0, z: 0 });
    Object.assign(env.v.body.forward, { x: 1, y: 0, z: 0 });
    Object.assign(env.v.body.linearVelocity, { x: 40, y: 0, z: 0 });
  });
  pack.update(drafting.envs, tick * 16, true);
}
assert.equal(pack.counts[0], 1, "following the peer trail must trigger one burst");
assert.equal(pack.counts[1], 0, "the leader cannot draft the follower");
assert.equal(pack.states[0].windowActive, true);
assert.equal(drafting.envs[0].v.runtime.draftAccelerationScale,
  Math.fround(drafting.envs[0].v.tuning.draftMulAccelFactor));
assert.ok(drafting.envs[0].v.runtime.draftAccelerationScale > 1);
// Keep following continuously: cooldown cannot be skipped, and charging must restart afterwards.
let cooldownAt: number | undefined, rechargeAt: number | undefined;
for (let tick = 210; tick < 900 && pack.counts[0] < 2; tick++) {
  drafting.envs.slice(0, 2).forEach((env, slot) => {
    env.now = 10480 + tick * 16;
    Object.assign(env.v.body.position, { x: tick * .64 + slot * 12.8, y: 0, z: 0 });
  });
  pack.update(drafting.envs, tick * 16, true);
  const state = pack.states[0], now = drafting.envs[0].now + 16;
  if (state.cooldownStart !== undefined) {
    cooldownAt ??= state.cooldownStart;
    if (now < cooldownAt + 3000) {
      assert.equal(state.windowActive, false, "cannot burst during cooldown");
      assert.equal(state.chargeStart, undefined, "cannot charge during cooldown");
      assert.equal(drafting.envs[0].v.runtime.draftAccelerationScale, 1);
    } else if (state.chargeStart !== undefined) rechargeAt ??= state.chargeStart;
  }
}
assert.equal(pack.counts[0], 2, "continuous following can burst again after cooldown and recharge");
assert.ok(cooldownAt !== undefined && rechargeAt !== undefined && rechargeAt >= cooldownAt + 3000);
assert.ok(pack.states[0].activeStart! > rechargeAt + 2500, "full charge is required again");
assert.ok(pack.events[1].raceMs - pack.events[0].raceMs >= 7500,
  "same-car burst starts need duration + cooldown + full charge");
pack.update(drafting.envs, pack.events[1].raceMs, true,
  Array.from({ length: 8 }, () => ({ drag: Math.fround(.9), steering: Math.fround(.95) })));
assert.equal(drafting.envs[0].v.runtime.catchupDragScale, Math.fround(.9));
assert.ok(drafting.envs[0].v.runtime.draftAccelerationScale > 1,
  "catchup and active draft must coexist without overwriting each other");
drafting.envs[0].done = "finished";
pack.update(drafting.envs, 3400, true);
assert.equal(pack.states[0].windowActive, false);
assert.equal(drafting.envs[0].v.runtime.draftAccelerationScale, 1);
assert.equal(pack.states[1].history.has("0"), false, "finished peers leave the draft history");
pack.update(drafting.envs, 3416, false);
assert.equal(pack.states[1].history.size, 0);

// Verify the multiplier changes real physics, beyond the visual flag or controller state.
const boostOn = new KartEnv({ track: "", param: "", laps: 2, share: shared });
const boostOff = new KartEnv({ track: "", param: "", laps: 2, share: shared });
boostOn.reset(); boostOff.reset();
boostOn.v.setMultiplayerDrivingScales({ catchupDrag: 1, catchupSteering: 1,
  draftAcceleration: Math.fround(boostOn.v.tuning.draftMulAccelFactor), chargerDuration: 1 });
for (let tick = 0; tick < 30; tick++) { boostOn.step({ up: true }); boostOff.step({ up: true }); }
assert.ok(boostOn.v.displaySpeedKmh() > boostOff.v.displaySpeedKmh(), "draft must increase real speed");

// Use native cumulative route distance, not position or ordinal rank. Includes a lap-sized gap.
const chasing = new RaceProbe(shared, false, false);
const gaps = [0, 20, 40, 50, 299.99, 300, 800, 900];
chasing.envs.forEach((env, slot) => env.world.routeStates.set(env.v,
  { ...env.world.getRouteState(env.v), distance: 1000 - gaps[slot] }));
chasing.catchup.update(chasing.envs, true);
assert.deepEqual(chasing.catchup.states.map(state => state.drag),
  [1, .95, .9, .9, .9, .88125, .85, .85].map(Math.fround));
assert.equal(chasing.catchup.states[0].steering, 1, "leader gets no steering assistance");
assert.equal(chasing.catchup.states[3].steering, Math.fround(.95));
const ordered = structuredClone(chasing.catchup.states);
const reversed = new PackCatchup();
reversed.update([...chasing.envs].reverse(), true);
assert.deepEqual(reversed.states.slice(0, 8).reverse(), ordered, "progress calculation is order independent");
chasing.envs[0].done = "finished";
chasing.catchup.update(chasing.envs, true);
assert.deepEqual(chasing.catchup.states[0], { gap: 0, drag: 1, steering: 1 });
assert.equal(chasing.catchup.states[1].drag, 1, "finished former leader cannot boost remaining racers");
chasing.envs[1].done = "stuck";
chasing.catchup.update(chasing.envs, true);
assert.equal(chasing.catchup.states[2].drag, 1, "retired former leader cannot boost remaining racers");
chasing.envs[0].done = ""; chasing.envs[1].done = "";
const invalid = chasing.envs[7], savedRoute = { ...invalid.world.getRouteState(invalid.v) };
for (const distance of [NaN, -1, Infinity]) {
  invalid.world.routeStates.set(invalid.v, { ...savedRoute, distance });
  chasing.catchup.update(chasing.envs, true);
  assert.deepEqual(chasing.catchup.states[7], { gap: 0, drag: 1, steering: 1 });
  assert.equal(chasing.catchup.states[0].drag, 1, "invalid peer cannot become leader");
}
invalid.world.routeStates.set(invalid.v, savedRoute);
// One real shared step must retain the pre-step gaps, although each route changes while stepping.
chasing.step(Array.from({ length: 8 }, () => ({ up: true })));
assert.deepEqual(chasing.catchup.states, ordered, "all karts receive the same pre-step progress snapshot");
assert.equal(chasing.envs[1].v.runtime.catchupDragScale, Math.fround(.95));
assert.equal(chasing.envs[1].v.runtime.draftAccelerationScale, 1,
  "catchup must work when slipstream is disabled");
assert.equal(chasing.envs[1].v.runtime.chargerDurationScale, 1, "charger-duration compensation stays neutral");
chasing.catchup.update(chasing.envs, false);
chasing.draft.update(chasing.envs, 32, false, chasing.catchup.states);
assert.ok(chasing.envs.every(env => env.v.runtime.catchupDragScale === 1 &&
  env.v.runtime.catchupSteeringScale === 1), "disable clears installed scales");
chasing.envs[1].done = "finished";
chasing.step(Array.from({ length: 8 }, () => ({})));
assert.equal(chasing.envs[1].v.runtime.catchupDragScale, 1, "finish clears scales in the shared loop");
const falling = new RaceProbe(shared, false, false);
const fallingEnv = falling.envs[0], fallingVehicle = fallingEnv.v;
fallingVehicle.body.position.y = -50;
falling.step(Array.from({ length: 8 }, () => ({})));
assert.notEqual(fallingEnv.v, fallingVehicle, "native off-course reset replaces the vehicle");
assert.equal(fallingEnv.v.runtime.catchupDragScale, 1, "replacement vehicle has no stale catchup");
assert.deepEqual(falling.catchup.states[0], { gap: 0, drag: 1, steering: 1 });

// Identical native karts, speed and throttle: reduced drag must actually change speed.
boostOn.reset(); boostOff.reset();
for (const env of [boostOn, boostOff]) {
  const forward = env.v.body.forward;
  Object.assign(env.v.body.linearVelocity, { x: forward.x * 50, y: forward.y * 50, z: forward.z * 50 });
}
boostOn.v.setMultiplayerDrivingScales({ catchupDrag: ordered[2].drag,
  catchupSteering: ordered[2].steering, draftAcceleration: 1, chargerDuration: 1 });
for (let tick = 0; tick < 30; tick++) { boostOn.step({ up: true }); boostOff.step({ up: true }); }
assert.ok(boostOn.v.displaySpeedKmh() > boostOff.v.displaySpeedKmh(), "catchup must increase real speed without draft");
console.log("PASS shared race, solo parity, collision impulse, exclusions, slipstream cooldown + recharge, catchup thresholds/order/finish/disable and real speed gain");
