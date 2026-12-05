import assert from "node:assert/strict";
import { KsvReference } from "./ksv-reference";

const reference = new KsvReference({
  format: "kart-ksv-reference-v1",
  track: "test",
  timeMs: 1000,
  finishProgress: 100,
  finishSpeed: 10,
  samples: [[0, 0], [500, 50], [1000, 100]],
  line: [[0, 0, 0], [50, 50, 0], [100, 100, 0]],
});

assert.equal(reference.progressAt(-1), 0);
assert.equal(reference.progressAt(0), 0);
assert.equal(reference.progressAt(500), 50);
assert.equal(reference.progressAt(1000), 100);
assert.equal(reference.progressAt(1500), 105);
// The ghost never parks at the finish line: a beaten reference keeps running
// at its own average pace, so the pace reward stays comparable forever.
assert.equal(reference.progressAt(10_000), 190);
assert.deepEqual(reference.pointAt(50), { x: 50, z: 0 });
assert.equal(reference.distanceAt(50, 55, 0), 5);
assert.equal(reference.pointAt(101), null);
assert.equal(reference.distanceAt(101, 0, 0), Infinity);

const straight = new KsvReference({
  format: "kart-ksv-reference-v1",
  track: "test",
  timeMs: 1000,
  finishProgress: 100,
  finishSpeed: 100,
  samples: [[0, 0], [1000, 100]],
  line: Array.from({ length: 51 }, (_, i) => [i * 2, i * 2, 0]),
});
// Position (54, 6) is 7.2 m from the line at its own progress but only 6 m
// from the point 4 m ahead, and the +/-10 m window finds that point.
assert.ok(Math.abs(straight.distanceAt(50, 54, 6) - Math.hypot(4, 6)) < 1e-9);
assert.equal(straight.distanceNear(50, 54, 6, 10), 6);
assert.equal(straight.distanceNear(50, 54, 6, 1), Math.hypot(4, 6));
assert.equal(straight.firstTimeAt(0), 0);
assert.equal(straight.firstTimeAt(50), 500);
assert.equal(straight.firstTimeAt(100), 1000);
assert.equal(straight.firstTimeAt(101), null);
assert.equal(straight.firstTimeAt(-1), null);

const jumping = new KsvReference({
  format: "kart-ksv-reference-v1",
  track: "test",
  timeMs: 5000,
  finishProgress: 100,
  finishSpeed: 20,
  samples: [[0, 0], [5000, 100]],
  line: [[0, 0, 0], [2, 2, 0], [4, 4, 0], [6, 6, 0], [40, 60, 0], [44, 64, 0],
         [46, 66, 0], [48, 68, 0], [50, 70, 0], [52, 72, 0]],
});
// A shortcut join jumps the line 54 m in two metres of progress; that stretch
// is not road and the route reward must not steer the kart into the gap.
assert.equal(jumping.distanceNear(20, 60, 0, 10), Infinity);
assert.equal(jumping.distanceNear(52, 72, 0, 10), 0);

// mine_R01's shortcut join also leaves the recorded position parked on one
// point while progress keeps counting: the line jumps 60 m, then 28 m of
// progress sit at (90, 30) before the road resumes.  The skip span must cover
// that frozen stretch, not only the two points either side of the jump.
const frozenLine: number[][] = [];
for (let p = 0; p <= 30; p += 2) frozenLine.push([p, p, 0]);
for (let p = 32; p <= 60; p += 2) frozenLine.push([p, 90, 30]);
for (let p = 62; p <= 100; p += 2) frozenLine.push([p, 90 + (p - 60), 30 + (p - 60)]);
const frozen = new KsvReference({
  format: "kart-ksv-reference-v1",
  track: "test",
  timeMs: 5000,
  finishProgress: 100,
  finishSpeed: 20,
  samples: [[0, 0], [5000, 100]],
  line: frozenLine,
});
assert.equal(frozen.distanceNear(16, 16, 0, 10), 0);
assert.equal(frozen.distanceNear(45, 300, 300, 10), Infinity);
assert.equal(frozen.distanceNear(60, 300, 300, 10), Infinity);
assert.equal(frozen.distanceNear(80, 110, 50, 10), 0);

// The same recording parks before a jump too (the 3714 m shortcut is approached
// by 30 m of parked points, then jumps 40 m), so the span has to grow backwards
// as well: 20..52 must all be skipped.
const approachLine: number[][] = [];
for (let p = 0; p <= 30; p += 2) approachLine.push([p, p, 0]);
for (let p = 32; p <= 40; p += 2) approachLine.push([p, 30.2, 0]);
for (let p = 42; p <= 100; p += 2) approachLine.push([p, 70 + (p - 42), 0]);
const approach = new KsvReference({
  format: "kart-ksv-reference-v1",
  track: "test",
  timeMs: 5000,
  finishProgress: 100,
  finishSpeed: 20,
  samples: [[0, 0], [5000, 100]],
  line: approachLine,
});
assert.equal(approach.distanceNear(12, 12, 0, 10), 0);
assert.equal(approach.distanceNear(36, 300, 300, 10), Infinity);
assert.equal(approach.distanceNear(60, 88, 0, 10), 0);

assert.throws(() => new KsvReference({
  format: "kart-ksv-reference-v1",
  track: "test",
  timeMs: 1000,
  finishProgress: 100,
  finishSpeed: 10,
  samples: [[100, 10], [0, 0]],
  line: [[0, 0, 0], [100, 100, 0]],
}), /not sorted/);

console.log("PASS KSV reference time interpolation, line lookup, nearby lookup, finish extension and frozen-span skip");
