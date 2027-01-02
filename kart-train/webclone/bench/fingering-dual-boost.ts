// node fingering-dual-boost.mjs <source.json> <track.1s> <output.json>
//
// Puts the dual-booster taps into a 指法 file that counts on the automatic dual booster (自动双喷).
//
// The training environment and the offline page drive with the game's 自动双重加速 setting on, as a player has it
// by default: a burning booster arms its second stage by itself. The game's AI 榜 turns that setting off for every
// run (client/src/app/race-configuration.ts), where the second stage fires only after a tap on the booster key
// while the booster burns. A file recorded with the setting on has no such taps: on the AI 榜 the kart misses those
// dual boosters, is slower from then on and steers into the walls with keys timed for the faster kart.
//
// This replays the file twice on the same track, tick for tick: once with the setting on (how it was recorded),
// once under the AI 榜's rule with the environment tapping the booster key whenever the tap arms the dual booster
// (KartEnv "assist"). Both karts have to be in the same state after every tick; then the file with the taps
// written into it drives on the AI 榜 exactly as the original drove here. Nothing is written when they are not.
import { readFileSync, writeFileSync } from "node:fs";
import { KartEnv } from "./kartenv";
import { driveByEdges, parseTrajectory, standardProblems, upgradeTrajectory, type ReplayEdge } from "./live-trajectory";

const [sourcePath, trackPath, outputPath] = process.argv.slice(2);
if (!sourcePath || !trackPath || !outputPath) throw new Error("缺少转换所需文件。");
const fail = (message: string): never => { console.error(message); process.exit(1); };

// An export older than the standard gets its key events first; the file itself is not touched.
const source = upgradeTrajectory(JSON.parse(readFileSync(sourcePath, "utf8").replace(/^﻿/, "")));
const trajectory = parseTrajectory(source);
if (!trajectory.dualBoostAuto) fail("这份指法已经按 AI 榜的规则（关闭自动双喷）记录，不需要再补按键。");

const recorded = new KartEnv({ track: trackPath, trackId: trajectory.track, param: "practiceV1-param.xml",
  physicsVersion: trajectory.physicsVersion, laps: trajectory.laps, tickMs: trajectory.tickMs,
  kartItemId: trajectory.kart, kartBuild: trajectory.build,
  speedGrade: trajectory.speed, version: trajectory.region, booster: trajectory.booster === 1, dualBoost: "auto" });
const ranked = new KartEnv({ track: "", trackId: trajectory.track, param: "", laps: trajectory.laps, tickMs: trajectory.tickMs,
  share: recorded, dualBoost: "assist" });
/** Everything the page records about the kart per tick (live-hook.ts row()), without the driver's action id. */
const row = (env: KartEnv): number[] => {
  const v = env.v, p = v.body.position, u = v.body.linearVelocity;
  return [p.x, p.y, p.z, u.x, u.y, u.z, v.state.boostGauge, v.state.nitro, v.runtime.physicsState, v.runtime.animationSlot];
};
const same = (a: readonly number[], b: readonly number[]) => a.every((value, index) => value === b[index]);
const at = (tick: number) => `第 ${tick + 1} 帧（${(tick * trajectory.tickMs / 1000).toFixed(2)} 秒）`;

const driveRecorded = driveByEdges(recorded), driveRanked = driveByEdges(ranked);
recorded.reset(); ranked.reset();
if (!same(row(recorded), row(ranked))) fail("两次模拟的起步状态不同，无法转换。");
const taps = new Map<number, readonly ReplayEdge[]>();
// Where this replay first leaves the kart states the file itself recorded: the file was made by another version.
let strayed = -1, played = 0;
for (let tick = 0; tick < trajectory.ticks.length && !recorded.done; tick++, played++) {
  const edges = trajectory.ticks[tick]!.edges!;
  driveRecorded.edges = edges; recorded.step(driveRecorded.held);
  driveRanked.edges = edges; ranked.step(driveRanked.held);
  if (ranked.lastTap) taps.set(tick, ranked.lastTap);
  const state = row(recorded);
  if (!same(state, row(ranked)) || recorded.done !== ranked.done)
    fail(`${at(tick)}起，补上按键后的走线和原来不一样：这一处的双喷是车速刚过线的那一帧自动触发的，按键晚一帧。`
      + "请在训练面板的任务卡上重新导出这份指法（新导出的指法本身就按 AI 榜的规则跑）。");
  const kept = trajectory.ticks[tick]!.state;
  if (strayed < 0 && kept && !same(state, kept)) strayed = tick;
}

const notes = Array.isArray(source.race.notes) ? source.race.notes.filter((note: unknown) => typeof note === "string") : [];
notes.push(`自动双喷已换成按键：补了 ${taps.size} 次氮气键点按，按游戏 AI 榜的规则（关闭自动双喷）重放与原来逐帧相同`);
const result = { ...source, physicsVersion: trajectory.physicsVersion,
  race: { ...source.race, dualBoostAuto: false, dualBoostTaps: taps.size, notes },
  ticks: source.ticks.map((tick: any, index: number) => taps.has(index)
    ? { ...tick, edges: [...taps.get(index)!.map(edge => ({ ...edge })), ...tick.edges] } : tick) };
const problems = standardProblems(result);
if (problems.length) fail(`补上按键后的指法不符合指法标准：${problems.join("；")}`);
writeFileSync(outputPath, JSON.stringify(result));
console.log(JSON.stringify({ track: trajectory.track, kart: trajectory.kart, taps: taps.size, ticks: played,
  state: recorded.done || "unfinished", raceMs: recorded.done === "finished" ? recorded.raceMs - trajectory.tickMs : null,
  // null: the file carries no kart states to compare with
  strayedAtTick: trajectory.ticks[0]!.state ? strayed : null }));
