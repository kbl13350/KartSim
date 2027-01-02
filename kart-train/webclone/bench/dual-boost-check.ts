// The dual booster (双喷) and the game's AI 榜: built and run by test-dual-boost.cjs.
//
// dual-boost-keys.json is the start of a 指法 file exported while the training environment still drove with the
// automatic dual booster and wrote no key presses for it. The game's AI 榜 turns the automatic dual booster off.
// Checked here, on the real track and kart:
//   the file driven under the AI 榜's rule misses dual boosters and ends up somewhere else (what went wrong);
//   with KartEnv "assist" the kart does on every tick what it did with the automatic dual booster;
//   the taps "assist" made, written into the file, make it drive the same under the AI 榜's rule.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { KartEnv, type DualBoost } from "./kartenv";
import { driveByEdges, dualBoostAuto, parseTrajectory, standardCore, standardProblems, type ReplayEdge } from "../live/live-trajectory";

const [client, fixture] = process.argv.slice(2);
if (!client || !fixture) throw Error("usage: dual-boost-check.mjs <client-directory> <dual-boost-keys.json>");
const file = JSON.parse(readFileSync(fixture, "utf8"));
assert.deepEqual(standardProblems(file), []);
assert.equal(dualBoostAuto(file), true, "an export of the training environment without the flag counts on the automatic dual booster");
assert.throws(() => standardCore(file), /自动双喷/, "its slimmed file would hide that, so there is none");
const trajectory = parseTrajectory(file);
assert.equal(trajectory.dualBoostAuto, true);

const shared = new KartEnv({ physicsVersion: trajectory.physicsVersion, track: join(client, `${trajectory.track}-track.1s`), trackId: trajectory.track, param: "",
  laps: trajectory.laps, kartItemId: trajectory.kart, speedGrade: trajectory.speed, version: trajectory.region });
assert.equal(shared.physicsVersion, 1, "unversioned recordings use legacy physics");
assert.equal(shared.world.physicsVersion, shared.physicsVersion);
assert.throws(() => new KartEnv({track: "", param: "", laps: 1, share: shared, physicsVersion: 2}), /physicsVersion/);
function replay(dualBoost: DualBoost, ticks: readonly ReplayEdge[][]) {
  const env: any = new KartEnv({ track: "", trackId: trajectory.track, param: "", laps: trajectory.laps, share: shared, dualBoost });
  assert.equal(env.physicsVersion, shared.physicsVersion);
  const drive = driveByEdges(env);
  env.reset();
  assert.equal(env.v.dualBoostAuto, dualBoost === "auto");
  const rows: number[][] = [], taps = new Map<number, ReplayEdge[]>();
  let duals = 0, state = 0;
  for (let tick = 0; tick < ticks.length; tick++) {
    drive.edges = ticks[tick]!;
    env.step(drive.held);
    if (env.lastTap) taps.set(tick, env.lastTap.map((edge: ReplayEdge) => ({ ...edge })));
    const v = env.v, p = v.body.position, u = v.body.linearVelocity;
    rows.push([p.x, p.y, p.z, u.x, u.y, u.z, v.state.boostGauge, v.state.nitro, v.runtime.physicsState, v.runtime.animationSlot]);
    if (v.runtime.physicsState !== state) { state = v.runtime.physicsState; if (state === 10) duals++; }
  }
  return { rows, taps, duals, tapped: env.taps as number };
}
const firstDifference = (a: number[][], b: number[][]) => a.findIndex((row, tick) => row.some((value, index) => value !== b[tick]![index]));

const keys = trajectory.ticks.map(tick => tick.edges!);
const recorded = replay("auto", keys);
assert.ok(recorded.duals >= 5, `the fixture should fire several dual boosters, fired ${recorded.duals}`);
assert.equal(recorded.taps.size, 0);

// What the AI 榜 did with the file as it was exported.
const ranked = replay("keys", keys);
const strayed = firstDifference(recorded.rows, ranked.rows);
assert.ok(ranked.duals < recorded.duals && strayed > 0,
  `under the AI 榜's rule the untouched file must miss dual boosters (${ranked.duals} of ${recorded.duals})`);

// The environment taps the booster key for the dual booster: the same race, tick for tick.
const assisted = replay("assist", keys);
assert.equal(firstDifference(recorded.rows, assisted.rows), -1, "assist must drive exactly as the automatic dual booster does");
assert.equal(assisted.duals, recorded.duals);
assert.ok(assisted.taps.size > 0 && assisted.taps.size <= recorded.duals && assisted.tapped === assisted.taps.size);
for (const tap of assisted.taps.values()) {
  assert.equal(tap.length, 2);
  assert.ok(tap.every(edge => edge.action === 5) && tap[0]!.down !== tap[1]!.down, "a tap is one press and one release of the booster key");
}

// The taps written in front of each tick's own events: now the file itself carries its dual boosters.
const withTaps = keys.map((edges, tick) => [...(assisted.taps.get(tick) ?? []), ...edges]);
assert.equal(firstDifference(recorded.rows, replay("keys", withTaps).rows), -1, "with the taps the file drives the same under the AI 榜's rule");
// They change nothing where the dual booster is automatic (the offline page with the player's own setting).
assert.equal(firstDifference(recorded.rows, replay("auto", withTaps).rows), -1);
// A tap leaves the key as the driver holds it, so the held keys a file lists beside its events stay true.
const converted = { ...file, race: { ...file.race, dualBoostAuto: false },
  ticks: file.ticks.map((tick: any, index: number) => ({ ...tick, edges: withTaps[index] })) };
assert.equal(parseTrajectory(converted).dualBoostAuto, false);
assert.equal(standardCore(converted).ticks.length, keys.length);


// 帧长 (FINGERING_STANDARD.md): a file is driven in its own tick length. The same key events at the same instants,
// driven in 8 ms ticks instead of 16, are another race: the kart's physics runs in 2 ms slices either way, but the
// game does part of its work once per tick. So a 16 ms file is never re-timed, and an 8 ms file needs its own keys.
function replayAt(tickMs: number, dualBoost: DualBoost, ticks: readonly ReplayEdge[][] = keys) {
  const env: any = new KartEnv({ track: "", trackId: trajectory.track, param: "", laps: trajectory.laps, share: shared, tickMs, dualBoost });
  assert.equal(new KartEnv({ track: "", trackId: trajectory.track, param: "", laps: trajectory.laps, share: env }).tickMs, tickMs,
    "a race on a shared track keeps that track's tick length");
  const drive = driveByEdges(env), per = 16 / tickMs;
  env.reset();
  const rows: number[][] = [], taps = new Map<number, ReplayEdge[]>();
  // One 16 ms window of the file: its events before the first tick of the window, then the rest of the window.
  for (let tick = 0; tick < ticks.length; tick++) for (let part = 0; part < per; part++) {
    drive.edges = part === 0 ? ticks[tick]! : [];
    env.step(drive.held);
    if (env.lastTap) taps.set(tick * per + part, env.lastTap.map((edge: ReplayEdge) => ({ ...edge })));
    const v = env.v, p = v.body.position, u = v.body.linearVelocity;
    if (part === per - 1) rows.push([p.x, p.y, p.z, u.x, u.y, u.z, v.state.boostGauge, v.state.nitro, v.runtime.physicsState, v.runtime.animationSlot]);
  }
  return { rows, taps, per };
}
assert.equal(firstDifference(recorded.rows, replayAt(16, "auto").rows), -1, "16 ms is the tick length a race has when it names none");
const fine = replayAt(8, "auto"), leaves = firstDifference(recorded.rows, fine.rows);
assert.ok(leaves > 10, `in 8 ms ticks the kart does the same for as long as only its physics is at work (differs from tick ${leaves})`);
assert.equal(firstDifference(fine.rows, replayAt(8, "auto").rows), -1, "a race in 8 ms ticks is as repeatable as one in 16 ms ticks");
// The dual booster in 8 ms ticks: the environment's taps, written into the 8 ms timeline, drive the same under the AI 榜's rule.
const fineAssisted = replayAt(8, "assist");
assert.equal(firstDifference(fine.rows, fineAssisted.rows), -1, "assist drives as the automatic dual booster does in 8 ms ticks too");
assert.ok(fineAssisted.taps.size > 0);
{
  const env: any = new KartEnv({ track: "", trackId: trajectory.track, param: "", laps: trajectory.laps, share: shared, tickMs: 8, dualBoost: "keys" });
  const drive = driveByEdges(env);
  env.reset();
  for (let tick = 0; tick < keys.length * 2; tick++) {
    drive.edges = [...(fineAssisted.taps.get(tick) ?? []), ...(tick % 2 === 0 ? keys[tick / 2]! : [])];
    env.step(drive.held);
    if (tick % 2 === 0) continue;
    const v = env.v, p = v.body.position, u = v.body.linearVelocity, row = fine.rows[(tick - 1) / 2]!;
    assert.deepEqual([p.x, p.y, p.z, u.x, u.y, u.z], row.slice(0, 6), `8 ms tick ${tick}: with the taps the keys drive the same under the AI 榜's rule`);
  }
}
console.log(`PASS dual booster (16 ms ticks, and 8 ms ticks: off the 16 ms line from tick ${leaves}): ${recorded.duals} fired with the automatic one, ${ranked.duals} under the AI 榜's rule `
  + `(off the line from tick ${strayed + 1}), ${assisted.taps.size} taps make the file drive the same`);
