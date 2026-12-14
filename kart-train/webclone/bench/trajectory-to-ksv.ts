import { readFileSync, writeFileSync } from "node:fs";
import { KartEnv } from "./kartenv";
import { GhostRecorder } from "./ksv";
import { driveByEdges, parseTrajectory } from "./live-trajectory";

const [sourcePath, lookPath, trackPath, outputPath] = process.argv.slice(2);
if (!sourcePath || !lookPath || !trackPath || !outputPath) throw new Error("缺少转换所需文件。");
const trajectory = parseTrajectory(JSON.parse(readFileSync(sourcePath, "utf8").replace(/^\uFEFF/, "")));
const hasEdges = trajectory.ticks.every(tick => tick.edges !== undefined);

const events = new Map<number, { action: number; down: boolean }[]>();
for (let i = 0; i < trajectory.ticks.length; i++) {
  const edges = trajectory.ticks[i]!.edges ?? [];
  if (edges.length) events.set(i * trajectory.tickMs, edges);
}
// The race the file names (conversion.sourceConfiguration); the solo 国服 standard race for a file older than the standard.
// The dual booster follows the file too: the AI 榜's rule (only the file's own taps arm it), or the automatic one
// for a file that was recorded with it and has not been through fingering-dual-boost.ts.
const env = new KartEnv({ track: trackPath, trackId: trajectory.track, param: "practiceV1-param.xml",
  laps: trajectory.laps, tickMs: trajectory.tickMs, kartItemId: trajectory.kart, kartBuild: trajectory.build,
  speedGrade: trajectory.speed, version: trajectory.region, booster: trajectory.booster === 1,
  dualBoost: trajectory.dualBoostAuto ? "auto" : "keys" });
const recorder = new GhostRecorder(trajectory.track);
const drive = hasEdges ? driveByEdges(env) : undefined;
env.reset();
recorder.capture(env.v, 0);
let consumed = 0;
for (let time = 0; time <= trajectory.raceMs; time += trajectory.tickMs) {
  const activeEdges = events.get(time) ?? [];
  consumed += activeEdges.length;
  const tick = trajectory.ticks[time / trajectory.tickMs];
  if (!tick) break;
  if (drive) drive.edges = activeEdges;
  const result = env.step(drive ? drive.held : tick.keys);
  recorder.capture(env.v, Math.max(0, env.now - env.startAt));
  if (result.done) break;
}
const edgeCount = trajectory.ticks.reduce((sum, tick) => sum + (tick.edges?.length ?? 0), 0);
if (consumed !== edgeCount) throw new Error(`只播放了 ${consumed}/${edgeCount} 个按键事件。`);
if (env.done !== "finished") throw new Error(`这段指法没有跑完（${env.done || "未完赛"}），无法生成游戏录像。`);
// The replay header uses the same completed-race clock as the AI result. The
// last simulated tick is already included in raceMs; subtracting it makes the
// server reject an otherwise valid replay as INVALID_AI_RESULT.
const elapsed = env.raceMs;
writeFileSync(outputPath, recorder.file(new Uint8Array(readFileSync(lookPath)), elapsed, "Yany",
  { kart: trajectory.kart }));
console.log(JSON.stringify({ track: trajectory.track, kart: trajectory.kart, laps: trajectory.laps,
  timeMs: elapsed, stamps: (recorder as any).recorder?.stamps?.length ?? 0, consumedEdges: consumed }));
