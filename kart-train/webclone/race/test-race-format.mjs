import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { COLUMNS, INPUT_KEYS, S, readRace, importLegacyReplay, trackAssetPath } from './race-format.mjs';
import { loadLineup } from './race-lineup.mjs';
import { ReplaySource } from '../race-viewer/replay-source.mjs';

function fixture() {
  const a = Array(48).fill(0), b = a.slice(), c = a.slice();
  a[S.x] = 10; b[S.x] = 20; c[S.x] = 60;
  b[S.boosterState] = 3; c[S.boosterState] = 5;
  return { format: 'kart-race', version: 1,
    metadata: { track: { id: 'other_track', name: '另一张赛道', asset: 'track_/other_track/track.1s' },
      laps: 3, tickMs: 16, ticks: 5, presentationOffsetMs: 9000,
      kart: { id: 42, name: '测试车型', chargeBoostBySpeed: 350 },
      rules: { collisions: true, slipstream: { enabled: true, chargeMs: 2500, cooldownMs: 3000 } } },
    participants: [{ slot: 0, id: 'racer-a', name: '<旧模型 & A>' }, { slot: 1, id: 'racer-b', name: '新模型 B' }],
    state: { columns: [...COLUMNS] },
    frames: [{ tick: 0, cars: [a, a.slice()] }, { tick: 2, cars: [b, b.slice()] }, { tick: 5, cars: [c, c.slice()] }],
    standings: [{ rank: 1, slot: 1, outcome: 'finished', raceMs: 64 },
      { rank: 2, slot: 0, outcome: 'timeout', raceMs: null }],
    events: [{ type: 'slipstream-burst', slot: 1, timeMs: 48 }] };
}

const race = fixture(), source = new ReplaySource(race);
assert.equal(trackAssetPath('desert_R01'), 'track_/desert_R01/track.1s');
assert.equal(trackAssetPath('desert_R01_rvs'), 'track_/desert_R01/track_rvs.1s');
const reverseRace = fixture();
reverseRace.metadata.track = { id: 'desert_R01_rvs', name: '沙漠 旋转工地 反向',
  asset: trackAssetPath('desert_R01_rvs') };
assert.equal(readRace(reverseRace).metadata.track.asset, 'track_/desert_R01/track_rvs.1s');
reverseRace.metadata.track.asset = 'track_/desert_R01_rvs/track.1s';
assert.equal(readRace(reverseRace).metadata.track.id, 'desert_R01_rvs',
  'older merged replays with the mistaken reverse folder still load');
assert.equal(source.race.metadata.track.id, 'other_track');
assert.equal(source.race.metadata.laps, 3);
assert.equal(source.race.participants[0].name, '<旧模型 & A>');
assert.equal(source.sample(-3)[0][S.x], 10);
assert.equal(source.sample(.016)[0][S.x], 15);
assert.equal(source.sample(.016)[0][S.boosterState], 0, 'do not interpolate discrete effects');
assert.ok(Math.abs(source.sample(.048)[0][S.x] - (20 + 40 / 3)) < 1e-10);
assert.equal(source.sample(.08)[0][S.boosterState], 5, 'final odd tick uses its real timestamp');
assert.equal(source.sample(1e6)[0][S.x], 60);

const manyRace = count => {
  const result = fixture();
  result.participants = Array.from({ length: count }, (_, slot) =>
    ({ slot, id: `racer-${slot}`, name: `车手 ${slot + 1}` }));
  for (const frame of result.frames)
    frame.cars = Array.from({ length: count }, (_, slot) => frame.cars[slot % 2].slice());
  result.standings = Array.from({ length: count }, (_, slot) =>
    ({ rank: slot + 1, slot, outcome: 'finished', raceMs: slot % 80 }));
  return result;
};
assert.equal(readRace(manyRace(256)).participants.length, 256,
  'the web viewer accepts every start slot representable in a merged KSV');
assert.throws(() => readRace(manyRace(257)), /支持 1–256 个选手/);

const reusable = source.sample(.016), firstRow = reusable[0];
assert.equal(source.sample(.048, reusable), reusable);
assert.equal(reusable[0], firstRow, 'viewer can reuse sampled rows without per-frame allocations');
assert.deepEqual(reusable, source.sample(.048));
assert.equal(race.frames[0].cars[0][S.x], 10, 'sampling does not mutate recorded physics');
const retained = source.sample(.016); source.sample(.08);
assert.equal(retained[0][S.x], 15, 'default callers still get independent snapshots');
assert.equal(source.finished(1, .063), false);
assert.equal(source.finished(1, .064), true);
assert.equal(source.finished(0, 1e6), false);
assert.equal(source.catchupAt(0, .032), undefined, 'old recordings have no fabricated catchup');
const assisted = fixture();
assisted.metadata.rules.catchup = true;
for (const frame of assisted.frames)
  frame.catchup = [{ gap: 20, drag: Math.fround(.95), steering: Math.fround(.98) },
    { gap: 0, drag: 1, steering: 1 }];
assisted.frames[2].catchup[0] = { gap: 0, drag: 1, steering: 1 };
const assistance = new ReplaySource(assisted);
assert.equal(assistance.catchupAt(0, .048).drag, Math.fround(.95));
assert.equal(assistance.catchupAt(0, .08).drag, 1, 'catchup uses last physics snapshot without interpolation');
for (const mutate of [
  r => { r.metadata.rules.catchup = 'on'; },
  r => { r.frames[0].catchup.pop(); },
  r => { r.frames[0].catchup[0].gap = NaN; },
  r => { r.frames[0].catchup[0].drag = .8; },
  r => { r.frames[0].catchup[0].steering = 1.1; },
  r => { r.metadata.rules.catchup = false; },
]) {
  const invalid = structuredClone(assisted); mutate(invalid);
  assert.throws(() => readRace(invalid), /比赛数据无效/);
}
assert.equal(source.collisionsBetween(0, 0, 1), undefined, 'old files keep their state-column audio fallback');
const withCollisions = fixture();
withCollisions.metadata.audio = { collisionEvents: true };
withCollisions.events.push({ type: 'collision', kind: 'wall', slot: 0, timeMs: 16, strength: 8 },
  { type: 'collision', kind: 'kart', slot: 1, timeMs: 32, strength: 5 },
  { type: 'collision', kind: 'kart', slot: 0, timeMs: 64, strength: 2 });
const sounds = new ReplaySource(withCollisions);
assert.equal(sounds.sample(.032)[0][S.collisionStrength], 0, 'visual frame can have no impact strength');
assert.deepEqual(sounds.collisionsBetween(0, 0, .048).map(e => e.timeMs), [16],
  'preserve the odd-tick wall impact even when render skips a visual frame');
assert.deepEqual(sounds.collisionsBetween(0, .016, .064).map(e => e.timeMs), [64],
  'include the end, exclude the start, filter other cars');
assert.deepEqual(sounds.collisionsBetween(0, .064, .064), [], 'no repeat on equal playback time');
assert.equal(await ReplaySource.load('/race', async url => {
  assert.equal(url, '/race'); return { ok: true, json: async () => race };
}).then(s => s.durationSeconds), .08);
await assert.rejects(() => ReplaySource.load('/race', async () => ({ ok: false, status: 404 })), /HTTP 404/);
for (const mutate of [
  r => { r.version = 2; }, r => { r.metadata.track.asset = '../bad'; },
  r => { r.participants[1].id = r.participants[0].id; }, r => { r.participants[0].slot = 2; },
  r => { r.state.columns.reverse(); }, r => { r.state.columns = [COLUMNS.join(',')]; },
  r => { r.frames[1].tick = 0; },
  r => { r.frames[1].cars.pop(); }, r => { r.frames[1].cars[0][0] = NaN; },
  r => { r.frames[2].tick = 4; }, r => { r.standings[1].slot = 1; },
  r => { r.standings[0].raceMs = 81; }, r => { r.events[0].slot = 2; },
  r => { r.events.push({ type: 'collision', kind: 'wall', slot: 0, timeMs: 16, strength: 0 }); },
  r => { r.events.push({ type: 'collision', kind: 'other', slot: 0, timeMs: 16, strength: 8 }); },
  r => { r.metadata.audio = { collisionEvents: 'yes' }; },
]) {
  const broken = structuredClone(race); mutate(broken);
  assert.throws(() => readRace(broken), /比赛数据无效/);
}

// Optional recorded keys: a change list per racer, absent in KSV imports and older replays.
const keyed = fixture();
keyed.inputs = { keys: [...INPUT_KEYS], slots: [{ repeat: 2, changes: [[0, 1], [2, 21], [5, 0]] }, null] };
assert.deepEqual(readRace(keyed).inputs.slots[0].changes, [[0, 1], [2, 21], [5, 0]]);
assert.equal(readRace(keyed).inputs.slots[1], null, 'a racer without a key record stays explicit');
assert.equal(readRace(fixture()).inputs, undefined);
for (const mutate of [
  r => { r.inputs.keys.reverse(); }, r => { r.inputs.keys.pop(); }, r => { r.inputs.slots.pop(); },
  r => { r.inputs.slots[1] = undefined; }, r => { r.inputs.slots[0].repeat = 0; },
  r => { r.inputs.slots[0].changes = 'up'; }, r => { r.inputs.slots[0].changes[1][0] = 0; },
  r => { r.inputs.slots[0].changes[2][0] = 6; }, r => { r.inputs.slots[0].changes[1][1] = 128; },
  r => { r.inputs.slots[0].changes[1][1] = -1; }, r => { r.inputs.slots[0].changes[1].push(0); },
  r => { r.inputs = null; },
]) {
  const broken = structuredClone(keyed); mutate(broken);
  assert.throws(() => readRace(broken), /比赛数据无效：按键记录/);
}

const old = { track: 'village_R01', tickMs: 16, ticks: 5, kart: 0, audio: { chargeBoostBySpeed: 350 },
  collisions: true, slipstream: { enabled: false, events: [] },
  replay: { sampleMs: 32, columns: COLUMNS.join(','),
    frames: [0, 2, 4, 5].map(() => Array.from({ length: 8 }, () => Array(48).fill(0))) },
  standings: Array.from({ length: 8 }, (_, slot) => ({ slot, rank: slot + 1, outcome: 'timeout', raceMs: null })) };
const imported = readRace(old);
assert.deepEqual(imported.frames.map(f => f.tick), [0, 2, 4, 5]);
assert.deepEqual(imported.frames.map(f => f.cars), old.replay.frames, 'legacy state values stay exact');
assert.equal(importLegacyReplay(old).participants[7].name, 'AI 8');

const tempRoot = path.resolve(os.tmpdir()), temp = mkdtempSync(path.join(tempRoot, 'kart-lineup-'));
try {
  for (let i = 0; i < 2; i++) writeFileSync(path.join(temp, `model-${i}.json`), JSON.stringify({ track: 'test', identity: i }));
  const lineup = { format: 'kart-lineup', version: 1, participants: Array.from({ length: 8 }, (_, slot) =>
    ({ id: `p${slot}`, name: `版本 ${slot % 2}`, driver: `model-${slot % 2}.json` })) };
  const input = path.join(temp, 'lineup.json'); writeFileSync(input, JSON.stringify(lineup));
  const loaded = loadLineup(input);
  assert.equal(loaded[0].file.identity, 0); assert.equal(loaded[1].file.identity, 1);
  assert.notEqual(loaded[0].sha256, loaded[1].sha256);
  assert.equal(loaded[7].name, '版本 1');
  assert.equal(loadLineup(path.join(temp, 'model-0.json')).length, 8);
  const solo = loadLineup(path.join(temp, 'model-0.json'), 1);
  assert.equal(solo.length, 1); assert.equal(solo[0].slot, 0);
  const soloInput = path.join(temp, 'solo.json');
  writeFileSync(soloInput, JSON.stringify({ format: 'kart-lineup', version: 1,
    participants: [{ id: 'solo', name: '我的车', driver: 'model-0.json' }] }));
  assert.equal(loadLineup(soloInput).length, 1);
  assert.equal(loadLineup(soloInput)[0].name, '我的车');
  lineup.participants[1].id = 'p0'; writeFileSync(input, JSON.stringify(lineup));
  assert.throws(() => loadLineup(input), /选手无效/);
} finally {
  assert.ok(temp.startsWith(tempRoot + path.sep));
  rmSync(temp, { recursive: true, force: true });
}
console.log('PASS race contract: validation, legacy parity, irregular ticks, discrete state, results, two-model lineup, solo lineup');
