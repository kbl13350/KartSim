import assert from "node:assert/strict";
import test from "node:test";

import { RacePeerCadence, type CadenceRace } from "./race-peer-cadence";

const equipment = { itemIds: Array(13).fill(0) };
const race: CadenceRace = { raceId: "race-1", roster: [
  { playerId: "me", slot: 0, equipment }, { playerId: "near", slot: 1, equipment },
  { playerId: "far", slot: 2, equipment }] };

/** Which of 32 beats (64 ms each) go to the near and to the far racer. */
function beats(everyBeat: boolean): { near: number; far: number } {
  const cadence = new RacePeerCadence(race, "me", false);
  cadence.everyBeat = everyBeat;
  cadence.updateRoom({ race: { raceId: "race-1", loadedIds: ["me", "near", "far"] }, members: race.roster });
  for (const [id, slot] of [["near", 1], ["far", 2]] as const)
    cadence.observe(id, { kind: "kinematic", routing: { observedSlot: slot, motionMode: 0 } });
  const sent = { near: 0, far: 0 };
  for (let beat = 1; beat <= 40; beat++) {
    const recipients = cadence.select(beat * 64, 0, false, { x: 0, y: 0, z: 0 },
      id => ({ x: id === "near" ? 30 : 300, y: 0, z: 0 }), () => false);
    // The first beats settle the distance tiers.
    if (beat <= 8) continue;
    if (recipients & 2) sent.near++;
    if (recipients & 4) sent.far++;
  }
  return sent;
}

test("races send every beat to distant racers too; the release thinned them out", () => {
  assert.deepEqual(beats(false), { near: 16, far: 4 });
  assert.deepEqual(beats(true), { near: 32, far: 32 });
});
