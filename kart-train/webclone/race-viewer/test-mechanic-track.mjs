import assert from 'node:assert/strict';
import { S } from '../race/race-format.mjs';
import { buildMechanicTrack, mechanicFlags, miniWindowAt, motionOf, segmentAt } from './mechanic-track.mjs';

const row = () => Array(48).fill(0);
const put = (value, name, number) => { value[S[name]] = number; return value; };

{
  const value = put(put(put(put(put(row(), 'boosterState', 2), 'drifting', 1),
    'instantAccelerationActive', 1), 'draftCharging', 1), 'dualMode', 1);
  const flags = mechanicFlags(value);
  assert.equal(flags.mini, true);
  assert.equal(flags.drift, true);
  assert.equal(flags.exceed, true);
  assert.equal(flags.draftCharge, true);
  assert.equal(flags.dualReady, true);
  assert.equal(flags.boost, false, '小喷 is not grouped with normal boost');
}

{
  const velocity = put(put(put(row(), 'vx', 2), 'vz', 10), 'forwardZ', 1);
  put(velocity, 'rightX', 1);
  const motion = motionOf(velocity);
  assert.ok(Math.abs(motion.slipAngle - 11.3099) < 0.001, 'slip angle is lateral over forward speed');
  assert.equal(motion.forwardSpeed, 10);
  assert.equal(motion.lateralSpeed, 2);
}

{
  const previous = put(put(row(), 'forwardZ', 1), 'kmh', 100);
  const current = put(put(put(row(), 'forwardX', 1), 'kmh', 120), 'rightX', 1);
  const motion = motionOf(current, previous, 0.5);
  assert.ok(Math.abs(motion.yawRate - 180) < 1e-9, 'heading change is reported in degrees per second');
  assert.equal(motion.acceleration, 40);
}

{
  const frames = [];
  const frame = (tick, boosterState, drifting = 0, extra = {}) => {
    const value = put(put(row(), 'boosterState', boosterState), 'drifting', drifting);
    for (const [name, number] of Object.entries(extra)) value[S[name]] = number;
    frames.push({ tick, cars: [value] });
  };
  frame(0, 0);
  frame(2, 0, 1);
  frame(6, 0, 1); // drift ends at 0.8 s; the mini window opens here.
  frame(8, 0, 0);
  frame(9, 2);
  frame(12, 0);
  frame(13, 0, 0, { dualMode: 1 });
  frame(15, 0);
  frame(16, 0, 0, { draftCharging: 1 });
  frame(18, 0);
  frame(19, 0, 0, { draftBurst: 1 });
  frame(20, 0);
  const race = {
    metadata: { tickMs: 100, ticks: 20 },
    frames,
    events: [
      { type: 'collision', kind: 'wall', slot: 0, timeMs: 1200, strength: 3 },
      { type: 'collision', kind: 'wall', slot: 0, timeMs: 1210, strength: 3 },
      { type: 'slipstream-burst', slot: 0, timeMs: 1000 },
    ],
  };
  const track = buildMechanicTrack(race, 0);
  assert.deepEqual(track.lanes.drift, [{ start: 0.2, end: 0.8 }]);
  assert.deepEqual(track.lanes.mini, [{ start: 0.9, end: 1.2 }]);
  assert.equal(track.events.filter(event => event.kind === 'mini').length, 1);
  assert.equal(track.events.filter(event => event.kind === 'miniReady').length, 1);
  assert.deepEqual(track.lanes.dualReady, [{ start: 1.3, end: 1.5 }]);
  assert.deepEqual(track.lanes.draftCharge, [{ start: 1.6, end: 1.8 }]);
  assert.deepEqual(track.lanes.draftBurst, [{ start: 1.9, end: 2 }]);
  assert.equal(track.events.filter(event => event.kind === 'wall').length, 1);
  assert.equal(track.events.filter(event => event.kind === 'draft').length, 2);
  assert.equal(track.miniOpportunities.length, 1);
  assert.deepEqual(track.miniOpportunities[0],
    { start: 0.8, end: 0.9, triggered: true, trigger: 0.9 });
  assert.equal(track.lanes.miniOpportunity[0].triggered, true);
  assert.deepEqual(segmentAt(track.lanes.drift, 0.5), { start: 0.2, end: 0.8 });
  assert.equal(segmentAt(track.lanes.drift, 1), undefined);
  assert.deepEqual(miniWindowAt(track, 0.85),
    { start: 0.8, end: 0.9, triggered: true, trigger: 0.9 });
}

{
  const frames = [];
  const frame = (tick, drifting) => {
    frames.push({ tick, cars: [put(row(), 'drifting', drifting)] });
  };
  frame(0, 0);
  frame(2, 1);
  frame(6, 1);
  frame(8, 0);
  frame(12, 0);
  const track = buildMechanicTrack({
    metadata: { tickMs: 100, ticks: 12 },
    frames,
    events: [],
  }, 0);
  assert.deepEqual(track.miniOpportunities, [{
    start: 0.8, end: 1.2, triggered: false, trigger: null,
  }]);
  assert.deepEqual(miniWindowAt(track, 1.0), {
    start: 0.8, end: 1.2, triggered: false, trigger: null,
  });
}

{
  const frames = [];
  const frame = (tick, mini) => {
    frames.push({ tick, cars: [put(row(), 'boosterState', mini ? 2 : 0)] });
  };
  frame(0, 0);
  frame(2, 1);
  frame(7, 0);
  frame(8, 1);
  frame(9, 0);
  const track = buildMechanicTrack({
    metadata: { tickMs: 100, ticks: 10 },
    frames,
    events: [],
  }, 0);
  assert.deepEqual(track.miniOpportunities, [{
    start: 0, end: 0.2, triggered: true, trigger: 0.2,
  }], 'a chained mini-boost must not invent an opportunity during an active mini');
}

console.log('mechanic track tests passed');
