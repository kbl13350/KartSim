// Practice episodes that begin in a moment of a reference run (RlOptions.ksvStartProb), on a real track.
import assert from "node:assert/strict";
import { join } from "node:path";
import { KartEnv } from "./kartenv";
import { RlEnv, buildTrackInfo, type RlOptions } from "./kartrl";
import { KsvReference } from "./ksv-reference";

const client = process.argv[2];
if (!client) throw Error("usage: ksv-start-check.mjs <client-directory>");
const shared: any = new KartEnv({ track: join(client, "mine_R01-track.1s"), trackId: "mine_R01", param: "",
  laps: 2, kartItemId: 1636, speedGrade: 7, version: "国服" });
const info = buildTrackInfo(shared);
assert.ok(info.starts.length >= 12, "the track needs practice starts to borrow positions from");

// Moments on real road: the track's own practice positions, each with its own speed and lap.
const moments = info.starts.slice(0, 12).map((start, index) => [100 + index, start.position.x, start.position.y,
  start.position.z, start.forward.x, start.forward.z, 60 + index, start.section, 1 + index % 2]);
const data = { format: "kart-ksv-reference-v1", track: "mine_R01", timeMs: 1000, finishProgress: 100, finishSpeed: 10,
  samples: [[0, 0], [1000, 100]], line: [[0, 0, 0], [100, 1, 0]] };
const reference = new KsvReference({ ...data, starts: moments });
assert.equal(reference.starts.length, 12);
assert.equal(new KsvReference(data).starts.length, 0, "a reference made before practice starts existed still loads");
assert.throws(() => new KsvReference({ ...data, starts: [[1, 2, 3]] }), /start 0 is invalid/);
assert.throws(() => new KsvReference({ ...data, starts: [[1, 0, 0, 0, 0, 0, 50, 3, 1]] }), /start 0 is out of range/);

function seeded(seed: number): () => number {
  return () => { seed = (seed + 0x6D2B79F5) >>> 0; let t = seed; t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
const make = (extra: Partial<RlOptions>, seed = 7): any => new RlEnv(shared, info,
  { repeat: 2, maxSteps: 1000, officialProb: 0, rng: seeded(seed), finishAware: true, ...extra });
const pose = (env: any) => { const v = env.env.v, p = v.body.position, s = v.body.linearVelocity;
  return { x: p.x, y: p.y, z: p.z, vx: s.x, vz: s.z, lap: env.env.world.getRouteState(v).lap as number,
    section: env.env.world.getRouteState(v).section as number, gauge: v.state.boostGauge as number, nitro: v.state.nitro as number }; };

// Every practice reset lands on one of the moments: beside it, heading its way, at its speed, on its lap.
const always = make({ ksvReference: reference, ksvStartProb: 1 });
const used = new Set<number>();
for (let i = 0; i < 80; i++) {
  const obs = always.reset();
  assert.ok(always.ksvStarted, "a practice reset with share 1 begins on the reference");
  const p = pose(always);
  const index = reference.starts.findIndex(m => Math.hypot(m.x - p.x, m.z - p.z) <= 0.76);
  assert.ok(index >= 0, `reset ${i} is not beside any moment`);
  const moment = reference.starts[index]!, speed = Math.hypot(p.vx, p.vz);
  used.add(index);
  assert.ok(speed >= moment.speed * 0.92 - 1e-6 && speed <= moment.speed + 1e-6, `reset ${i} speed ${speed} for ${moment.speed}`);
  assert.ok((p.vx * moment.fx + p.vz * moment.fz) / speed >= Math.cos(0.051), `reset ${i} does not head the moment's way`);
  assert.equal(p.lap, moment.lap);
  assert.equal(p.section, moment.section);
  assert.ok(Math.abs(p.y - moment.y) < 1.5, `reset ${i} is not on the moment's road level`);
  assert.ok(p.gauge >= 0 && p.gauge <= 1 && p.nitro >= 0 && p.nitro <= 2);
  assert.ok(obs.every((value: number) => Number.isFinite(value)));
  const [reward] = always.step(3);
  assert.ok(Number.isFinite(reward));
}
assert.ok(used.size >= 8, "the draws spread over the moments");
assert.equal(always.ksvStartCount, 80);
always.reset(true);
assert.equal(always.ksvStarted, false, "a race from the official grid never uses a moment");

// Share 0, or a reference without moments, leaves practice resets exactly as they were (same draws, same poses).
const plain = make({}), off = make({ ksvReference: reference, ksvStartProb: 0 });
const empty = make({ ksvReference: new KsvReference(data), ksvStartProb: 1 });
for (let i = 0; i < 20; i++) {
  plain.reset(); off.reset(); empty.reset();
  assert.deepEqual(pose(off), pose(plain));
  assert.deepEqual(pose(empty), pose(plain));
  assert.equal(off.ksvStarted || empty.ksvStarted, false);
}

// A share in between mixes both kinds of practice start.
const half = make({ ksvReference: reference, ksvStartProb: 0.5 }, 11);
for (let i = 0; i < 200; i++) half.reset();
assert.ok(half.ksvStartCount > 60 && half.ksvStartCount < 140, `half share gave ${half.ksvStartCount} of 200`);

// A moment with no road under it (wrong height) falls back to an ordinary practice start.
const first = moments[0]!;
const hole = make({ ksvReference: new KsvReference({ ...data,
  starts: [[first[0]!, first[1]!, first[2]! + 500, first[3]!, first[4]!, first[5]!, first[6]!, first[7]!, first[8]!]] }), ksvStartProb: 1 });
hole.reset();
assert.equal(hole.ksvStarted, false);
console.log(`PASS ksv practice starts: ${used.size} of ${moments.length} moments used in 80 resets, half share ${half.ksvStartCount}/200`);
