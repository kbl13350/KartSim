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

const shared = new KartEnv({ track: join(client, `${trajectory.track}-track.1s`), trackId: trajectory.track, param: "",
  laps: trajectory.laps, kartItemId: trajectory.kart, speedGrade: trajectory.speed, version: trajectory.region });
function replay(dualBoost: DualBoost, ticks: readonly ReplayEdge[][]) {
  const env: any = new KartEnv({ track: "", trackId: trajectory.track, param: "", laps: trajectory.laps, share: shared, dualBoost });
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

console.log(`PASS dual booster: ${recorded.duals} fired with the automatic one, ${ranked.duals} under the AI 榜's rule `
  + `(off the line from tick ${strayed + 1}), ${assisted.taps.size} taps make the file drive the same`);
