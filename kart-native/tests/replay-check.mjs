// Replays a 指法 file (kart-ai-live-trajectory-v1) in the native engine and compares the kart state after every
// tick with the states the file itself recorded (the JS engine's, written when the file was exported).
//   node tests/replay-check.mjs <fingering.json> <scene.kns> [kart-native-env]
// The scene must have been dumped for the file's race (track, kart, laps, speed). Exit 0 = every tick equal.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const [filePath, scenePath, binaryArg] = process.argv.slice(2);
if (!filePath || !scenePath) { console.error("usage: node tests/replay-check.mjs <fingering.json> <scene.kns> [kart-native-env]"); process.exit(2); }
const binary = binaryArg ?? path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "build", "kart-native-env");
const file = JSON.parse(readFileSync(filePath, "utf8").replace(/^﻿/, ""));
if (file.format !== "kart-ai-live-trajectory-v1" || !Array.isArray(file.ticks)) throw new Error("not a 指法 file of the standard format");
if (file.ticks.some(tick => !Array.isArray(tick.edges))) throw new Error("this 指法 file has no key events (edges); export it again");
const { physicsVersion = 1 } = file;
if (physicsVersion !== 1 && physicsVersion !== 2) throw new Error("physicsVersion must be 1 or 2");
// A file without the flag from one of these sources was recorded with the automatic dual booster on.
const auto = file.race?.dualBoostAuto ?? ["training-model", "web-live", "converted-key-edges"].includes(file.source);
const mode = auto ? "auto" : "keys";
const work = mkdtempSync(path.join(tmpdir(), "kart-replay-"));
const edgesPath = path.join(work, "edges.txt"), statesPath = path.join(work, "states.txt");
writeFileSync(edgesPath, `${file.ticks.length}\n` + file.ticks.map(tick =>
  [tick.edges.length, ...tick.edges.flatMap(edge => [edge.action, edge.down ? 1 : 0])].join(" ")).join("\n") + "\n");
execFileSync(binary, ["--replay", scenePath, edgesPath, statesPath, mode, String(physicsVersion)], { stdio: "inherit" });

const cell = new Float64Array(1), bits = new BigUint64Array(cell.buffer);
const number = token => { bits[0] = BigInt("0x" + token); return cell[0]; };
const lines = readFileSync(statesPath, "utf8").trim().split("\n");
const end = lines.pop().split(" ");
const played = Number(end[1]), done = ["running", "finished", "fell", "stuck"][Number(end[2])], raceMs = Number(end[3]);
const names = ["x", "y", "z", "vx", "vy", "vz", "boostGauge", "nitro", "physicsState", "animationSlot"];
let compared = 0, first = "";
for (let tick = 0; tick < lines.length; tick++) {
  const kept = file.ticks[tick].state;
  if (!Array.isArray(kept)) continue;
  const row = lines[tick].split(" ").slice(1, 11).map(number);
  compared++;
  const at = row.findIndex((value, index) => !Object.is(value, kept[index]) && !(value === kept[index]));
  if (at >= 0 && !first) first = `tick ${tick} (${(tick * file.race.tickMs / 1000).toFixed(2)} s): ${names[at]} file ${kept[at]} native ${row[at]}`;
}
const tickMs = file.race?.tickMs ?? 16;
const nativeMs = done === "finished" ? raceMs - tickMs : null;
console.log(`file: ${file.race?.trackId} kart ${file.race?.kart?.itemId} ${file.ticks.length} ticks, ${file.race?.state}, ${file.race?.raceMs} ms, dual booster by ${mode === "auto" ? "the kart itself" : "key taps"}`);
console.log(`native: ${played} ticks played, ${done}, ${nativeMs === null ? "no finish time" : nativeMs + " ms"}`);
console.log(first ? `FIRST DIFFERENCE at ${first}` : `IDENTICAL: ${compared} recorded kart states equal the native engine's, every value`);
const timeOk = file.race?.state !== "finished" || nativeMs === file.race.raceMs;
if (!timeOk) console.log(`FINISH TIME DIFFERS: file ${file.race.raceMs} ms, native ${nativeMs} ms`);
process.exit(first || !timeOk || compared === 0 ? 1 : 0);
