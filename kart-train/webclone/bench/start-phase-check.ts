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
console.log(`PASS start phase ${START_OBSTACLE_PHASE_MS} ms over ${env.preStartTicks} warm-up ticks`);
