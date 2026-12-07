import assert from "node:assert/strict";
import { join } from "node:path";
import { START_COUNTDOWN_MS, START_OBSTACLE_PHASE_MS } from "../KartSim-src/client/src/timeattack/lifecycle";
import { KartEnv } from "./kartenv";

assert.equal(START_COUNTDOWN_MS, 7_000);
assert.equal(START_OBSTACLE_PHASE_MS, 464);
assert.equal(START_OBSTACLE_PHASE_MS % 16, 0);

const client = process.argv[2];
if (!client) throw Error("usage: start-phase-check.mjs <client-directory>");
const env: any = new KartEnv({ track: join(client, "mine_R01-track.1s"), trackId: "mine_R01", param: "",
  laps: 1, kartItemId: 1636, speedGrade: 7, version: "国服" });
env.reset();
assert.equal(env.preStartTicks, 30);
assert.equal((env.preStartTicks - 1) * env.tickMs, START_OBSTACLE_PHASE_MS,
  "the last warm-up tick must leave obstacles at the page's countdown phase");
assert.equal(env.startAt - 10_000, env.preStartTicks * env.tickMs,
  "the countdown length is the warm-up tick count");
// 帧长: a race in 8 ms ticks (an 8 ms 指法) warms up over the same obstacle phase, in twice the ticks.
assert.equal(START_OBSTACLE_PHASE_MS % 8, 0);
const fine: any = new KartEnv({ track: "", trackId: "mine_R01", param: "", laps: 1, share: env, tickMs: 8 });
fine.reset();
assert.equal(fine.tickMs, 8);
assert.equal(fine.preStartTicks, 59);
assert.equal((fine.preStartTicks - 1) * fine.tickMs, START_OBSTACLE_PHASE_MS);
assert.equal(fine.startAt - 10_000, fine.preStartTicks * fine.tickMs);
const before = fine.now;
fine.step({});
assert.equal(fine.now - before, 8, "one step is one tick of the race's own length");
// 起步加速 window: a release of 前进 within 100 ms of START starts the start booster over; later it ends it.
// The page stamps a key with the tick it is read in. The AI 榜 stamps a 指法's tick one tick earlier (tick 0 is
// START itself), so under its rule the window reaches one tick further: a file that lets go of 前进 on that tick
// keeps its start booster on the AI 榜 and has to keep it here.
const stateAfterRelease = (dualBoost: "auto" | "keys", tickMs: number, tick: number): number => {
  const race: any = new KartEnv({ track: "", trackId: "mine_R01", param: "", laps: 1, share: env, tickMs, dualBoost });
  race.reset();
  for (let held = 0; held < tick; held++) race.step({ up: true });
  race.step({});
  return race.v.runtime.physicsState;
};
for (const [tickMs, last] of [[16, 5], [8, 11]] as const) {
  assert.equal(stateAfterRelease("auto", tickMs, last), 1, `page rule, ${tickMs} ms: tick ${last} is inside the window`);
  assert.equal(stateAfterRelease("auto", tickMs, last + 1), 0, `page rule, ${tickMs} ms: tick ${last + 1} is past the window`);
  assert.equal(stateAfterRelease("keys", tickMs, last + 1), 1, `AI 榜 rule, ${tickMs} ms: tick ${last + 1} is inside the window`);
  assert.equal(stateAfterRelease("keys", tickMs, last + 2), 0, `AI 榜 rule, ${tickMs} ms: tick ${last + 2} is past the window`);
}
console.log(`PASS start phase ${START_OBSTACLE_PHASE_MS} ms over ${env.preStartTicks} warm-up ticks of 16 ms, ${fine.preStartTicks} of 8 ms; `
  + "start-booster window one tick longer under the AI 榜 rule");
