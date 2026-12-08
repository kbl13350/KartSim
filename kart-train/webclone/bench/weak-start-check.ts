// 弱点路段多练 (RlOptions.weakStartProb) and 驾驶体检 (RaceTelemetry), on a real track.
import assert from "node:assert/strict";
import { join } from "node:path";
import { KartEnv } from "./kartenv";
import { RlEnv, buildTrackInfo, type RlOptions } from "./kartrl";
import { WeakSpots } from "./weak-spots";
import { RaceTelemetry, TELEMETRY_FIELDS } from "./race-telemetry";

const client = process.argv[2];
if (!client) throw Error("usage: weak-start-check.mjs <client-directory>");

function seeded(seed: number): () => number {
  return () => { seed = (seed + 0x6D2B79F5) >>> 0; let t = seed; t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

// A ring of ten 100 m sections with a start on each: trouble in section 5 is reached from starts 2, 3 and 4.
const ring = Array.from({ length: 10 }, (_, section) => ({ section }));
const ringNext = ring.map((_, section) => (section + 1) % 10), ringChord = ring.map(() => 100);
const spots = new WeakSpots(10, ring, ringNext, ringChord);
assert.equal(spots.pick(seeded(1)), -1, "with nothing lost yet the caller picks evenly");
for (let lap = 0; lap < 20; lap++) for (let section = 0; section < 10; section++) spots.visit(section);
spots.lose(5, 30);
spots.lose(-1, 5); spots.lose(99, 5); spots.lose(3, -2); spots.lose(3, NaN);
assert.ok(spots.score(5) > 1 && spots.score(4) === 0);
const counts = new Array(10).fill(0), draw = seeded(3);
const fresh = new WeakSpots(10, ring, ringNext, ringChord);
for (let lap = 0; lap < 20; lap++) for (let section = 0; section < 10; section++) fresh.visit(section);
fresh.lose(5, 30);
for (let i = 0; i < 4000; i++) counts[fresh.pick(draw)]++;
const before = counts[2] + counts[3] + counts[4];
assert.ok(before > 4000 * 0.75, `starts before the weak section got ${before} of 4000 draws`);
assert.ok(counts[5] < 4000 * 0.08, "a start inside the weak section is not favoured");
assert.ok(counts.every(count => count > 0), "every start keeps a small share");
assert.match(fresh.summary(), /^5:\d/);
// Old trouble fades once the driver stops losing time there.
for (let i = 0; i < 4096 * 12; i++) fresh.visit(i % 10);
assert.ok(fresh.score(5) < 0.01, "a loss that is not repeated is forgotten");

const shared: any = new KartEnv({ track: join(client, "mine_R01-track.1s"), trackId: "mine_R01", param: "",
  laps: 2, kartItemId: 1636, speedGrade: 7, version: "国服" });
const info = buildTrackInfo(shared);
assert.ok(info.starts.length >= 12, "the track needs practice starts");
const make = (extra: Partial<RlOptions>, seed = 7): any => new RlEnv(shared, info,
  { repeat: 2, maxSteps: 1000, officialProb: 0, rng: seeded(seed), finishAware: true, ...extra });
const place = (env: any) => { const p = env.env.v.body.position; return `${p.x.toFixed(3)},${p.z.toFixed(3)}`; };
const sectionOf = (env: any) => env.env.world.getRouteState(env.env.v).section as number;

// Off (0 or absent) leaves the practice starts exactly as they were, with or without a loss record.
const plain = make({}), zero = make({ weakStartProb: 0, weakSpots: new WeakSpots(shared.road.sections.length, info.starts, info.next, info.chord) });
for (let i = 0; i < 40; i++) { plain.reset(); zero.reset(); assert.equal(place(zero), place(plain)); assert.equal(zero.weakStarted, false); }

// On: resets gather on the starts whose road ahead holds the trouble.
const troubled = info.starts[Math.floor(info.starts.length / 2)]!.section;
const record = new WeakSpots(shared.road.sections.length, info.starts, info.next, info.chord);
for (let lap = 0; lap < 10; lap++) for (const start of info.starts) record.visit(start.section);
record.lose(troubled, 40);
const reaches = (from: number) => {
  let section = from, distance = 0;
  for (let guard = 0; guard < info.next.length && distance < 360; guard++) {
    if (distance >= 60 && section === troubled) return true;
    distance += Math.max(info.chord[section]!, 1); section = info.next[section]!;
  }
  return false;
};
const leading = new Set(info.starts.filter(start => reaches(start.section)).map(start => start.section));
assert.ok(leading.size >= 1 && leading.size < info.starts.length / 2, `starts leading to the weak section: ${leading.size}`);
const always = make({ weakStartProb: 1, weakSpots: record });
let onTarget = 0;
for (let i = 0; i < 200; i++) {
  const obs = always.reset();
  assert.ok(always.weakStarted, "share 1 always asks the record");
  if (leading.has(sectionOf(always))) onTarget++;
  assert.ok(obs.every((value: number) => Number.isFinite(value)));
}
assert.ok(onTarget > 200 * 0.7, `${onTarget} of 200 practice starts lead to the weak section`);
assert.equal(always.weakStartCount, 200);
always.reset(true);
assert.equal(always.weakStarted, false, "a race from the official grid never uses the record");
// A pinned practice section wins over the record, and an empty record falls back to the even draw.
const pinned = make({ weakStartProb: 1, weakSpots: record, startSection: info.starts[0]!.section });
pinned.reset();
assert.equal(pinned.weakStarted, false);
assert.equal(sectionOf(pinned), info.starts[0]!.section);
const empty = make({ weakStartProb: 1, weakSpots: new WeakSpots(shared.road.sections.length, info.starts, info.next, info.chord) });
empty.reset();
assert.equal(empty.weakStarted, false);

// Driving fills the record: holding forward into the walls of a mine leaves losses and visits behind.
const learning = new WeakSpots(shared.road.sections.length, info.starts, info.next, info.chord);
const driver = make({ weakStartProb: 0.5, weakSpots: learning, flyingStart: true }, 11);
driver.reset();
let ended = 0;
for (let i = 0; i < 6000; i++) { const [reward, done] = driver.step(3); assert.ok(Number.isFinite(reward)); if (done) { ended++; driver.reset(); } }
assert.ok(ended > 0 && learning.summary().length > 0, "walls and stalls are written to the record");

// 驾驶体检: one race from the grid, forward only.
assert.equal(new RaceTelemetry().values().length, TELEMETRY_FIELDS.length);
const racer = make({ officialProb: 1 }, 5);
racer.reset(true);
let finalValues: number[] = [];
for (let i = 0; i < 1500; i++) {
  const [, done] = racer.step(3);
  finalValues = racer.telemetry.values();
  if (done) break;
}
const value = (name: (typeof TELEMETRY_FIELDS)[number]) => finalValues[TELEMETRY_FIELDS.indexOf(name)]!;
assert.equal(finalValues.length, TELEMETRY_FIELDS.length);
assert.ok(finalValues.every(entry => Number.isFinite(entry)), `telemetry ${finalValues}`);
assert.equal(value("start_boost"), 1, "forward held on START fires the start booster");
assert.ok(value("top_kmh") > 100 && value("avg_kmh") > 20 && value("avg_kmh") <= value("top_kmh"));
assert.ok(value("boost_pct") >= 0 && value("boost_pct") <= 100 && value("dual_pct") <= value("boost_pct"));
assert.ok(value("path_ratio") > 0.8 && value("path_ratio") < 3, `path ratio ${value("path_ratio")}`);
assert.ok(value("wall_kmh") >= 0 && value("slow_s") >= 0 && value("full_s") >= 0 && value("cut_s") >= 0);
racer.reset(true);
assert.equal(racer.telemetry.values()[TELEMETRY_FIELDS.indexOf("top_kmh")], 0, "a new race starts its telemetry from zero");

// The pieces of the telemetry that need a scripted input.
const scripted = new RaceTelemetry(), base = { ticks: 2, speedBeforeKmh: 200, speedKmh: 200, wall: false, drifting: false,
  boosters: 0, boosterCapacity: 2, boostTimeS: 0, progressM: 0, raceMs: 0, official: true };
for (let i = 0; i < 100; i++) scripted.update({ ...base, physicsState: 3, boostTimeS: 5 - i * 0.032, raceMs: 6000 + i * 32, progressM: i * 2 });
scripted.update({ ...base, physicsState: 0, raceMs: 9300, progressM: 201 });  // let go with about 1.8 s of booster left
scripted.update({ ...base, physicsState: 0, wall: true, speedBeforeKmh: 200, speedKmh: 80, boosters: 2, drifting: true, raceMs: 9332, progressM: 203 });
scripted.update({ ...base, physicsState: 0, speedKmh: 80, speedBeforeKmh: 80, drifting: true, raceMs: 9364, progressM: 204 });
scripted.update({ ...base, physicsState: 0, raceMs: 9396, progressM: 205 });
const told = Object.fromEntries(TELEMETRY_FIELDS.map((name, index) => [name, scripted.values()[index]!]));
assert.ok(told.cut_s > 1.6 && told.cut_s < 2, `cut ${told.cut_s}`);
assert.equal(told.wall_kmh, 120);
assert.equal(told.drifts, 1);
assert.ok(Math.abs(told.drift_s - 0.064) < 1e-9);
assert.ok(Math.abs(told.full_s - 0.032) < 1e-9);
assert.ok(Math.abs(told.start_s - 9.3) < 1e-9);
assert.ok(Math.abs(told.slow_s - 0.064) < 1e-9, `slow ${told.slow_s}`);  // the two decisions that ended at 80 km/h
assert.ok(told.boost_pct > 90);

console.log(`PASS weak starts ${onTarget}/200 before section ${troubled} (${leading.size} of ${info.starts.length} starts lead there); ` +
  `telemetry ${TELEMETRY_FIELDS.map((name, index) => `${name}=${finalValues[index]!.toFixed(2)}`).join(" ")}`);
