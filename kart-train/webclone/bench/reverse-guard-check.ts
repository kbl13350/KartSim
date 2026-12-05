import assert from "node:assert/strict";
import { advanceReverseGuard, RESCUE_GRACE_STEPS } from "./reverse-guard";

const LIMIT = 40;
const start = () => ({ bestDistance: 1000, rescueGrace: 0, guardLap: 1 });

// Plain forward driving then a genuine 41 m backward step ends the episode.
let guard = advanceReverseGuard({ ...start(), bestDistance: 1000 }, 1050, 1, 0, LIMIT);
assert.equal(guard.reversed, false);
assert.equal(guard.bestDistance, 1050);
guard = advanceReverseGuard(guard, 1009, 1, 0, LIMIT);
assert.equal(guard.reversed, true, "a real reverse beyond the limit must still stop");

// A rescue that happens exactly on the lap crossing: distance restarts at the
// new lap, and the three-step rescue grace must survive the guardLap reset.
guard = advanceReverseGuard({ bestDistance: 6200, rescueGrace: 0, guardLap: 1 }, 4, 2, 1, LIMIT);
assert.equal(guard.reversed, false);
assert.equal(guard.guardLap, 2);
assert.equal(guard.rescueGrace, RESCUE_GRACE_STEPS - 1,
  "the crossing decision itself spends one grace step");
assert.equal(guard.bestDistance, 4);
guard = advanceReverseGuard(guard, 2, 2, 0, LIMIT);
assert.equal(guard.reversed, false);
assert.equal(guard.rescueGrace, RESCUE_GRACE_STEPS - 2);
guard = advanceReverseGuard(guard, 1, 2, 0, LIMIT);
assert.equal(guard.reversed, false);
assert.equal(guard.rescueGrace, 0);
// After the grace is gone the guard compares against post-rescue progress, not
// the pre-lap distance.
guard = advanceReverseGuard(guard, 80, 2, 0, LIMIT);
assert.equal(guard.reversed, false);
assert.equal(guard.bestDistance, 80);
guard = advanceReverseGuard(guard, 39, 2, 0, LIMIT);
assert.equal(guard.reversed, true);
assert.equal(guard.bestDistance, 80);

// A rescue that does not cross the lap line also protects the teleport back to
// the section start.
guard = advanceReverseGuard({ bestDistance: 300, rescueGrace: 0, guardLap: 1 }, 120, 1, 1, LIMIT);
assert.equal(guard.reversed, false);
assert.equal(guard.rescueGrace, RESCUE_GRACE_STEPS - 1);

// Lap crossing without a rescue resets the baseline, so the lap reset is not a
// reverse.
guard = advanceReverseGuard({ bestDistance: 6200, rescueGrace: 0, guardLap: 1 }, 3, 2, 0, LIMIT);
assert.equal(guard.reversed, false);
assert.equal(guard.bestDistance, 3);
assert.equal(guard.guardLap, 2);

// Small projection jitter inside the limit stays with the trainer's tolerance.
guard = advanceReverseGuard({ bestDistance: 1000, rescueGrace: 0, guardLap: 1 }, 970, 1, 0, LIMIT);
assert.equal(guard.reversed, false);
assert.equal(guard.bestDistance, 1000);

console.log("PASS reverse guard keeps lap-crossing rescues and still stops real reversing");
