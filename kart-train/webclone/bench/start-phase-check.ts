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
console.log(`PASS start phase ${START_OBSTACLE_PHASE_MS} ms over ${env.preStartTicks} warm-up ticks of 16 ms, ${fine.preStartTicks} of 8 ms`);
