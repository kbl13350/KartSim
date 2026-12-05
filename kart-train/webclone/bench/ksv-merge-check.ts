import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ksvCompression } from "./src/codecs/ksv-compression";
import { decodeKsvFile, encodeKsvFile, type KsvRecording } from "./src/game/ghost/ksv-codec";
import { ghostZCeiling } from "./src/timeattack/ranked-race";
import { COLUMNS, readRace, S } from "./race-format.mjs";
import { mergeKsv, movingIndex, poseOf } from "./ksv-merge";

const fixture = process.argv[2];
if (!fixture) throw new Error("usage: ksv-merge-check.mjs result_r01.ksv");
const base = decodeKsvFile(readFileSync(fixture), ghostZCeiling("village_R01"), ksvCompression);
if (base.players.length < 8 || base.records.length < 8) throw new Error("fixture needs eight players");

function slice(start: number, count: number, bestTimeMs: number, prefix: string,
  trackName = "village_R01"): Uint8Array {
  const recording = {
    ...base,
    trackName,
    bestTimeMs,
    recordTitle: "",
    contestType: 9,
    players: base.players.slice(start, start + count).map((player, index) => ({
      ...player,
      playerName: `${prefix}${index + 1}`,
    })),
    records: base.records.slice(start, start + count),
  } as KsvRecording;
  return encodeKsvFile(recording, ghostZCeiling(trackName), ksvCompression);
}

function ninePlayers(): Uint8Array {
  const recording = {
    ...base,
    bestTimeMs: base.bestTimeMs,
    recordTitle: "",
    contestType: 9,
    players: [...base.players, { ...base.players[0]!, playerName: "Ninth" }],
    records: [...base.records, base.records[0]!],
  } as KsvRecording;
  return encodeKsvFile(recording, ghostZCeiling("village_R01"), ksvCompression);
}

function parkedPlayer(): Uint8Array {
  const source = base.records[0]!;
  const grid = source.stamps[0]!;
  const stamps = source.stamps.map(stamp => ({
    ...stamp, x: grid.x, y: grid.y, z: grid.z,
    w: grid.w, qx: grid.qx, qy: grid.qy, qz: grid.qz,
  }));
  const recording = {
    ...base,
    trackName: "village_R01",
    bestTimeMs: base.bestTimeMs,
    recordTitle: "",
    contestType: 9,
    players: [{ ...base.players[0]!, playerName: "Parked" }],
    records: [{ stamps }],
  } as KsvRecording;
  return encodeKsvFile(recording, ghostZCeiling("village_R01"), ksvCompression);
}

const firstBytes = slice(0, 8, base.bestTimeMs + 1234, "A");
const secondBytes = slice(0, 8, base.bestTimeMs, "B");
const thirdBytes = slice(2, 1, base.bestTimeMs + 500, "C");
const first = decodeKsvFile(firstBytes, ghostZCeiling("village_R01"), ksvCompression);
const second = decodeKsvFile(secondBytes, ghostZCeiling("village_R01"), ksvCompression);
const third = decodeKsvFile(thirdBytes, ghostZCeiling("village_R01"), ksvCompression);
const result = mergeKsv([
  { name: "first.ksv", bytes: firstBytes },
  { name: "second.ksv", bytes: secondBytes },
  { name: "third.ksv", bytes: thirdBytes },
], { laps: 2, trackName: "城镇高速公路" });
const merged = decodeKsvFile(result.merged, ghostZCeiling("village_R01"), ksvCompression);
assert.equal(merged.players.length, 17);
assert.equal(merged.records.length, 17);
assert.equal(merged.players[0]!.playerName, "A1");
assert.equal(merged.players[8]!.playerName, "B1");
assert.equal(merged.players[16]!.playerName, "C1");
assert.deepEqual(merged.players.map(player => player.equipment.startSlot),
  Array.from({ length: 17 }, (_, index) => index));
assert.equal(merged.contestType, 3);
assert.equal(merged.bestTimeMs, Math.min(first.bestTimeMs, second.bestTimeMs, third.bestTimeMs));
assert.equal(merged.trackName, "village_R01");
assert.match(merged.recordTitle, /17 人同场/);

for (const [index, source] of [...first.records, ...second.records, ...third.records].entries()) {
  const record = merged.records[index]!;
  const sourceMove = movingIndex(source.stamps);
  assert.ok(sourceMove >= 0);
  assert.equal(record.stamps.length, 70 + source.stamps.length - sourceMove);
  assert.equal(movingIndex(record.stamps), 70);
  const lastSource = source.stamps[source.stamps.length - 1]!;
  const lastMerged = record.stamps[record.stamps.length - 1]!;
  const sourceStart = source.stamps[sourceMove]!;
  assert.equal(lastMerged.time - 70, lastSource.time - sourceStart.time);
  const pose = poseOf(lastMerged);
  assert.ok(Number.isFinite(pose.position.x) && Number.isFinite(pose.position.y) && Number.isFinite(pose.position.z));
  assert.ok(Math.abs(Math.hypot(pose.right.x, pose.right.y, pose.right.z) - 1) < 1e-6);
  assert.ok(Math.abs(Math.hypot(pose.forward.x, pose.forward.y, pose.forward.z) - 1) < 1e-6);
  assert.ok(Math.abs(Math.hypot(pose.up.x, pose.up.y, pose.up.z) - 1) < 1e-6);
}

const race = readRace(result.race);
assert.equal(race.participants.length, 17);
assert.equal(race.standings.length, 17);
assert.equal(race.frames.length, race.metadata.ticks + 1);
assert.equal(race.frames[0]!.tick, 0);
assert.equal(race.frames[race.frames.length - 1]!.tick, race.metadata.ticks);
assert.equal(race.frames[0]!.cars.length, 17);
for (const car of race.frames[0]!.cars) {
  assert.equal(car.length, COLUMNS.length);
  assert.equal(car[S.kmh], 0);
}
assert.equal(race.frames[0]!.cars[0]![S.x], race.frames[0]!.cars[8]![S.x],
  "each KSV keeps its own recorded start position");
assert.equal(race.frames[0]!.cars[0]![S.z], race.frames[0]!.cars[8]![S.z],
  "the merger does not invent a grid offset");
assert.equal(result.summary.trackName, "village_R01");
assert.equal(result.summary.output.players, 17);
assert.equal(result.summary.startSlots.length, 17);
assert.equal(result.summary.inputs.length, 3);
assert.equal(result.summary.inputs[0]!.playerCount, 8);
assert.equal(result.summary.inputs[1]!.playerCount, 8);
assert.equal(result.summary.inputs[2]!.playerCount, 1);
assert.equal(result.summary.inputs[0]!.participants.length, 8);

const soloA = slice(0, 1, base.bestTimeMs + 1234, "SoloA");
const soloB = slice(1, 1, base.bestTimeMs, "SoloB");
const soloFirst = decodeKsvFile(soloA, ghostZCeiling("village_R01"), ksvCompression);
const soloSecond = decodeKsvFile(soloB, ghostZCeiling("village_R01"), ksvCompression);
const pair = mergeKsv([
  { name: "solo-a.ksv", bytes: soloA },
  { name: "solo-b.ksv", bytes: soloB },
], { laps: 2, trackName: "城镇高速公路", player1: "Alpha", player2: "Beta" });
const pairRace = readRace(pair.race);
assert.equal(pairRace.participants.length, 2);
assert.equal(pairRace.participants[0]!.name, "Alpha");
assert.equal(pairRace.participants[1]!.name, "Beta");
assert.equal(pairRace.frames[0]!.cars.length, 2);
assert.equal(pairRace.frames[0]!.cars[0]![S.x],
  poseOf(soloFirst.records[0]!.stamps[movingIndex(soloFirst.records[0]!.stamps)]!).position.x,
  "first solo recording keeps its recorded start position");
assert.equal(pairRace.frames[0]!.cars[1]![S.x],
  poseOf(soloSecond.records[0]!.stamps[movingIndex(soloSecond.records[0]!.stamps)]!).position.x,
  "second solo recording keeps its recorded start position");

assert.throws(() => mergeKsv([
  { name: "nine.ksv", bytes: ninePlayers() },
  { name: "second.ksv", bytes: secondBytes },
], { laps: 2 }), /每份 KSV 支持 1–8/);

const otherTrack = slice(0, 8, base.bestTimeMs, "Other", "china_R11");
assert.throws(() => mergeKsv([
  { name: "first.ksv", bytes: firstBytes },
  { name: "second.ksv", bytes: secondBytes },
  { name: "other.ksv", bytes: otherTrack },
], { laps: 2 }), /第 3 份 KSV 地图不同/);

const overLimit = Array.from({ length: 33 }, (_, index) =>
  ({ name: `many-${index + 1}.ksv`, bytes: firstBytes }));
assert.throws(() => mergeKsv(overLimit, { laps: 2 }), /最多支持 256 位/);

const singleBytes = slice(2, 1, base.bestTimeMs + 700, "Solo");
const single = mergeKsv([{ name: "solo.ksv", bytes: singleBytes }], { laps: 2 });
const singleRace = readRace(single.race);
const singleMerged = decodeKsvFile(single.merged, ghostZCeiling("village_R01"), ksvCompression);
assert.equal(singleRace.participants.length, 1);
assert.equal(singleRace.participants[0]!.name, "Solo1");
assert.equal(singleRace.metadata.replay?.inputs?.length, 1);
assert.equal(singleMerged.players.length, 1);
assert.equal(singleMerged.players[0]!.equipment.startSlot, 0);

// A recording stops on its last 100 ms stamp, a stamp or two before the finish time it declares. Each racer shows
// the time its own file declares: close records do not tie, and a record watched alone does not finish early.
const timed = (declaredMs: number, name: string) => ({ name: `${name}.ksv`, bytes: slice(2, 1, declaredMs, name) });
const recordedMs = readRace(mergeKsv([timed(1, "Short")], { laps: 2 }).race).metadata.ticks * 100;
const alone = readRace(mergeKsv([timed(recordedMs + 150, "Alone")], { laps: 2 }).race);
assert.equal(alone.standings[0]!.raceMs, recordedMs + 150, "a record watched alone keeps its declared time");
assert.equal(alone.metadata.ticks, recordedMs / 100 + 2, "the race lasts until the declared finish");
assert.equal(alone.frames.length, alone.metadata.ticks + 1);
assert.deepEqual(alone.frames[alone.frames.length - 1]!.cars[0]!.slice(0, 3),
  alone.frames[recordedMs / 100]!.cars[0]!.slice(0, 3), "the kart holds its last recorded pose until then");
const close = readRace(mergeKsv([timed(recordedMs + 150, "Slow"), timed(recordedMs + 50, "Fast"), timed(recordedMs - 300, "Faster")],
  { laps: 2 }).race);
assert.deepEqual(close.standings.map(row => [row.slot, row.raceMs]),
  [[2, recordedMs - 300], [1, recordedMs + 50], [0, recordedMs + 150]], "records a few hundredths apart keep their own times");
// A declared time far past the stamps does not describe the recording: it stays clipped to what can be shown.
const stale = readRace(mergeKsv([timed(recordedMs + 60_000, "Stale")], { laps: 2 }).race);
assert.equal(stale.metadata.ticks, recordedMs / 100 + 2);
assert.equal(stale.standings[0]!.raceMs, recordedMs + 200);

const parkedBytes = parkedPlayer();
const parked = mergeKsv([
  { name: "moving.ksv", bytes: singleBytes },
  { name: "parked.ksv", bytes: parkedBytes },
], { laps: 2 });
const parkedMerged = decodeKsvFile(parked.merged, ghostZCeiling("village_R01"), ksvCompression);
const parkedRecord = parkedMerged.records[1]!;
assert.equal(parkedMerged.players.length, 2);
assert.equal(movingIndex(parkedRecord.stamps), -1);
assert.ok(parkedRecord.stamps.every(stamp =>
  stamp.x === parkedRecord.stamps[0]!.x &&
  stamp.y === parkedRecord.stamps[0]!.y &&
  stamp.z === parkedRecord.stamps[0]!.z));

const forced = mergeKsv([{ name: "practice.ksv", bytes: singleBytes }], { laps: 2, kart: 0 });
const forcedRace = readRace(forced.race);
const forcedMerged = decodeKsvFile(forced.merged, ghostZCeiling("village_R01"), ksvCompression);
assert.equal(forcedMerged.players[0]!.equipment.kart, 0);
assert.equal(forcedRace.metadata.kart?.id, 0);
assert.equal(forcedRace.metadata.kart?.name, "练习用卡丁车 V1");
assert.equal(forcedRace.participants[0]!.kart?.id, 0);
assert.equal(forcedRace.participants[0]!.kart?.name, "练习用卡丁车 V1");
assert.equal(decodeKsvFile(single.merged, ghostZCeiling("village_R01"), ksvCompression)
  .players[0]!.equipment.kart, base.players[2]!.equipment.kart, "merge keeps each KSV's own kart by default");

const reverseBytes = slice(0, 1, base.bestTimeMs, "Reverse", "desert_R01_rvs");
const reverseRace = readRace(mergeKsv([
  { name: "reverse-a.ksv", bytes: reverseBytes },
  { name: "reverse-b.ksv", bytes: reverseBytes },
], { laps: 2 }).race);
assert.equal(reverseRace.metadata.track.id, "desert_R01_rvs");
assert.equal(reverseRace.metadata.track.asset, "track_/desert_R01/track_rvs.1s");

console.log(`PASS merged 8+8+1 racers and single KSV, ${first.records.length}+${second.records.length}+${third.records.length} records, ` +
  `${race.metadata.ticks + 1} viewer frames, start slots 0-16`);
