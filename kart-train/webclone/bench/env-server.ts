// Vectorised race server for training: hosts N races on one loaded track and talks to the
// trainer over stdin/stdout (binary). Run from webclone/KartSim-src/client:
//   node env-server.mjs <track.1s> <param.xml> <numEnvs> <seed> <train|eval|bench> [repeat=2] [maxSteps=1000] [officialProb=0.25] [laps=2] [gaugeReward=0] [flyingStart=0] [wallPenalty=0.4] [startSection=-1] [kart=0] [localWallPenalty=0] [localSectionStart=-1] [localSectionEnd=-1] [equalBranches=0] [wallSpeedPenalty=0] [finishAware=0] [miniBoostReward=0] [lowSpeedExceedReward=0] [reverseStart=0] [shortcutReward=0] [shortcutPenalty=0] [shortcutPractice=0] [shortcutWalls=0] [raceBooster=0] [raceSpeed=7] [raceVersion=国服] [ksvReference=] [ksvTimeReward=0] [ksvRouteReward=0] [virtualWalls=] [kartBuild=] [ksvStart=0] [weakStart=0] [arcWastePenalty=0] [driftOverflowPenalty=0] [nitroIdlePenalty=0]
// Protocol: on start the server writes a header ("KRL1", int32 numEnvs, int32 obsDim, int32 nActions, float32 lapLength).
//   'R'               -> float32[numEnvs*obsDim]                      (reset all)
//   'S' + numEnvs u8  -> float32[numEnvs*(2*obsDim + 6)]              (step all)
//        per block: next obs (after auto-reset), final obs (before reset), then per env
//        reward, done (0 run, 1 terminated, 2 truncated), outcome, episode progress m, episode steps, race ms
//   'T'               -> int32 count, float32[count]: 驾驶体检 of the first race's last finished episode
//                        (race-telemetry.ts TELEMETRY_FIELDS; count 0 before any episode ended)
//   'Q'               -> exit
import { readFileSync, readSync, writeFileSync, writeSync } from "node:fs";
import { KartEnv } from "./kartenv";
import { RlEnv, OBS_DIM, N_ACTIONS, buildTrackInfo } from "./kartrl";
import { GhostRecorder } from "./ksv";
import { encodeAction } from "./action-space";
import { FINISH_OBS_DIM, OBS_V2_DIM } from "./finish-context";
import { loadRailRegistry } from "./rail-config";
import { KsvReference } from "./ksv-reference";
import { WeakSpots } from "./weak-spots";

// kartArg: 0/absent = practice kart (original path); positive = ordinary kart's itemId from the CSV catalog.
const [track, param, nArg, seedArg, mode, repeatArg, maxArg, officialArg, lapsArg, gaugeArg, flyingArg, wallArg, startSectionArg, kartArg, localWallArg, localStartArg, localEndArg, equalBranchesArg, wallSpeedArg, finishArg, driftGuardArg, miniBoostRewardArg, lowSpeedExceedRewardArg, reverseStartArg, shortcutRewardArg, shortcutPenaltyArg, shortcutPracticeArg, shortcutWallsArg, raceBoosterArg, raceSpeedArg, raceVersionArg, ksvReferenceArg, ksvTimeRewardArg, ksvRouteRewardArg, virtualWallsArg, kartBuildArg, ksvStartArg, weakStartArg, arcWastePenaltyArg, driftOverflowPenaltyArg, nitroIdlePenaltyArg] = process.argv.slice(2);
const finishAware = true;
const obsV2 = process.env.KART_OBS_V2 === "1";
const histFrames = Math.max(1, Math.trunc(Number(process.env.KART_HIST_FRAMES || 1)) || 1);
const frameObsDim = obsV2 ? OBS_V2_DIM : FINISH_OBS_DIM;
const obsDim = frameObsDim * histFrames;
const N = Number(nArg ?? 8), repeat = Number(repeatArg ?? 2), maxSteps = Number(maxArg ?? 1000);
const evalMode = mode === "eval";
let seed = (Number(seedArg ?? 1) * 2654435761) >>> 0;
const rng = () => { seed = (seed + 0x6D2B79F5) >>> 0; let t = seed; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };

const railConfig = await loadRailRegistry(track!);
const trackId = track!.replace(/^.*[\\/]/, "").replace(/-track\.1s$/i, "");
const tickMs = Number(process.env.KART_TICK_MS || 16);
const tickSec = tickMs / 1000;
const shared = new KartEnv({ track: track!, trackId, tickMs,
  param: param!, laps: evalMode || finishAware ? Number(lapsArg ?? 2) : 1_000_000,
  kartItemId: Number(kartArg ?? 0), kartBuild: kartBuildArg || undefined, shortcutWalls: shortcutWallsArg === "1" && mode !== "eval",
  booster: raceBoosterArg === "1", speedGrade: Number(raceSpeedArg ?? 7), version: raceVersionArg || "国服",
  allowRouteSurfaces: (process.env.KART_EXPERIMENTAL_ROUTE_SURFACES ?? "").split(",").filter(Boolean), railConfig,
  virtualWalls: virtualWallsArg || undefined });
const ksvReference = ksvReferenceArg
  ? new KsvReference(JSON.parse(readFileSync(ksvReferenceArg, "utf8")))
  : undefined;
if (ksvReference && ksvReference.track.toLowerCase() !== trackId.toLowerCase())
  throw new Error(`KSV reference is for ${ksvReference.track}, not ${trackId}`);
const ksvTimeReward = Number(ksvTimeRewardArg ?? 0), ksvRouteReward = Number(ksvRouteRewardArg ?? 0);
if (!ksvReference && (ksvTimeReward > 0 || ksvRouteReward > 0))
  throw new Error("KSV reward weights were set without a reference file");
// Share of practice resets that begin in a moment of the reference run (0 = off).
const ksvStartProb = Number(ksvStartArg || 0);
if (!(ksvStartProb >= 0 && ksvStartProb <= 1)) throw new Error("KSV start share must be between 0 and 1");
if (ksvStartProb > 0 && !ksvReference?.starts.length)
  throw new Error("KSV starts were asked for, but the reference file has none");
if (process.env.KART_EXPERIMENTAL_ROUTE_SURFACES && mode !== "bench" && mode !== "experiment")
  throw new Error("experimental route surfaces require isolated bench or experiment mode");
const equalBranches = equalBranchesArg === "1";
if (equalBranches && !/(?:^|[\\/])village_I02-track\.1s$/i.test(track)) {
  throw new Error("Equal branch progress is currently enabled only for village_I02");
}
const info = buildTrackInfo(shared, equalBranches);
// Share of practice resets that start just before the sections where time is being lost (0 = off).
const weakStartProb = Number(weakStartArg || 0);
if (!(weakStartProb >= 0 && weakStartProb <= 1)) throw new Error("Weak-section start share must be between 0 and 1");
// The loss record is kept in every training process (it costs nothing and names the trouble spots in the log);
// it only steers the starts when weakStartProb is above 0.
const weakSpots = evalMode ? undefined : new WeakSpots(shared.road.sections.length, info.starts, info.next, info.chord);
const envs = Array.from({ length: N }, () => new RlEnv(shared, info,
    { repeat, maxSteps, officialProb: evalMode ? 1 : Number(officialArg ?? 0.25), rng, finishAware,
     gaugeReward: Number(gaugeArg ?? 0), flyingStart: flyingArg === "1", wallPenalty: wallArg === undefined ? undefined : Number(wallArg),
     startSection: Number(startSectionArg ?? -1) >= 0 ? Number(startSectionArg) : undefined,
     localWallPenalty: Number(localWallArg ?? 0), localSectionStart: Number(localStartArg ?? -1),
      localSectionEnd: Number(localEndArg ?? -1), wallSpeedPenalty: Number(wallSpeedArg ?? 0), finishDriftGuard: driftGuardArg !== "0",
      miniBoostReward: Number(miniBoostRewardArg ?? 0), lowSpeedExceedReward: Number(lowSpeedExceedRewardArg ?? 0),
      reverseStart: reverseStartArg === "1", shortcutReward: Number(shortcutRewardArg ?? 0),
      shortcutPenalty: Number(shortcutPenaltyArg ?? 0), shortcutPractice: Number(shortcutPracticeArg ?? 0),
      ksvReference, ksvTimeReward, ksvRouteReward, ksvStartProb, weakStartProb, weakSpots,
      arcWastePenalty: evalMode ? 0 : Number(arcWastePenaltyArg ?? 0),
      driftOverflowPenalty: evalMode ? 0 : Number(driftOverflowPenaltyArg ?? 0),
      nitroIdlePenalty: evalMode ? 0 : Number(nitroIdlePenaltyArg ?? 0),
      obsV2, histFrames }));

function shortcutSummary(): string {
  const entries = new Map<number, number>(), choices = new Map<number, number>();
  for (const env of envs) {
    for (const [section, count] of env.shortcutEntries) entries.set(section, (entries.get(section) ?? 0) + count);
    for (const [section, count] of env.shortcutChoices) choices.set(section, (choices.get(section) ?? 0) + count);
  }
  if (!choices.size) return "";
  const forks = new Map((info.shortcutForks ?? []).map(fork => [fork.section, fork.preferred]));
  return [...choices].map(([section, count]) =>
    `${section}>${forks.get(section)}:${entries.get(section) ?? 0}/${count}`).join(",");
}

if (mode === "bench") {
  console.log(`RESULT track=${track} sections=${shared.road.sections.length} lapLength=${info.lapLength.toFixed(0)} m validStarts=${info.starts.length} obsDim=${obsDim}`);
  if (ksvReference) console.log(`KSVREF track=${ksvReference.track} time=${(ksvReference.timeMs / 1000).toFixed(3)} s finish=${ksvReference.finishProgress.toFixed(0)} m pace=${ksvReference.finishSpeed.toFixed(1)} m/s`);
  if (info.shortcutForks?.length)
    console.log(`SHORTCUTS ${info.shortcutForks.map(fork => `${fork.section}>${fork.preferred}`).join(",")}`);
  const lo = new Float32Array(obsDim).fill(Infinity), hi = new Float32Array(obsDim).fill(-Infinity);
  const outcomes = [0, 0, 0, 0, 0, 0];
  let steps = 0, episodes = 0, progress = 0, bad = 0, ksvSum = 0, ksvPace = 0, ksvLine = 0, ksvEpisodes = 0, ksvProgress = 0;
  for (const e of envs) e.reset();
  const t0 = performance.now();
  while (performance.now() - t0 < 8000) {
    for (const e of envs) {
      // Mostly forward with random steering: enough to exercise every code path.
      const steer = Math.floor(rng() * 4), accel = rng() < 0.85 ? 1 : Math.floor(rng() * 3);
      const [reward, done] = e.step(encodeAction([steer, accel, rng() < 0.1 ? 1 : 0, rng() < 0.05 ? 1 : 0,
        rng() < 0.03 ? 1 : 0]));
      steps++;
      ksvSum += e.ksvReward;
      ksvPace += e.ksvPaceOn ? 1 : 0; ksvLine += e.ksvLineOn ? 1 : 0;
      if (!Number.isFinite(reward)) bad++;
      for (let i = 0; i < obsDim; i++) { const x = e.obs[i]!; if (!Number.isFinite(x)) bad++; if (x < lo[i]!) lo[i] = x; if (x > hi[i]!) hi[i] = x; }
      if (done) { outcomes[e.outcome]!++; episodes++; progress += e.progress; if (e.ksvStarted) { ksvEpisodes++; ksvProgress += e.progress; } e.reset(); }
    }
  }
  const sec = (performance.now() - t0) / 1000;
  console.log(`RESULT decisions=${steps} in ${sec.toFixed(1)} s = ${(steps / sec).toFixed(0)}/s (${(steps / sec * repeat * tickSec).toFixed(0)}x real time) episodes=${episodes} meanProgress=${(progress / Math.max(1, episodes)).toFixed(0)} m nonFinite=${bad}`);
  if (ksvReference) console.log(`KSVREWARD mean=${(ksvSum / Math.max(1, steps)).toFixed(5)} per decision  pace=${(100 * ksvPace / Math.max(1, steps)).toFixed(1)}% line=${(100 * ksvLine / Math.max(1, steps)).toFixed(1)}%`);
  if (weakStartProb > 0) console.log(`WEAKSTART episodes=${envs.reduce((sum, e) => sum + e.weakStartCount, 0)}/${episodes} worst=${weakSpots?.summary() || "none"}`);
  if (ksvStartProb > 0) console.log(`KSVSTART moments=${ksvReference!.starts.length} episodes=${ksvEpisodes}/${episodes} meanProgress=${(ksvProgress / Math.max(1, ksvEpisodes)).toFixed(0)} m`);
  console.log(`RESULT outcomes finished/fell/stuck/noProgress/truncated=${outcomes.slice(1).join("/")}`);
  const shortcuts = shortcutSummary();
  if (shortcuts) console.log(`RESULT shortcutEntries=${shortcuts}`);
  console.log(`obs min: ${[...lo].map(x => x.toFixed(2)).join(" ")}`);
  console.log(`obs max: ${[...hi].map(x => x.toFixed(2)).join(" ")}`);
  if (info.starts.length) {
    // What a practice start looks like, then after one second of holding forward.
    const e = envs[0]!, line = () => `${e.env.v.displaySpeedKmh().toFixed(0)} km/h gauge=${e.env.v.state.boostGauge.toFixed(2)} boosters=${e.env.v.state.nitro}`;
    for (let k = 0; k < 6; k++) {
      e.reset(false);
      e.step(3);
      const before = line();
      let wall = 0;
      for (let i = 0; i < Math.round(1000 / (repeat * tickMs)); i++) { e.step(3); wall += e.env.obs(false).wall ? 1 : 0; }
      const mid = line();
      for (let i = 0; i < 3; i++) e.step(3 + 18);
      console.log(`RESULT practice start ${k}: ${before} -> after 1 s forward: ${mid} wallSteps=${wall} -> booster key: state=${e.env.v.runtime.physicsState} boosters=${e.env.v.state.nitro}`);
    }
  }
  process.exit(0);
}

function readExact(n: number): Buffer | null {
  const buf = Buffer.allocUnsafe(n);
  let off = 0;
  while (off < n) {
    let got = 0;
    try { got = readSync(0, buf, off, n - off, null); }
    catch (error: any) { if (error.code === "EAGAIN") continue; if (error.code === "EOF") return null; throw error; }
    if (got === 0) return null;
    off += got;
  }
  return buf;
}
function writeAll(buf: Uint8Array): void {
  let off = 0;
  while (off < buf.length) {
    try { off += writeSync(1, buf, off, buf.length - off); }
    catch (error: any) { if (error.code !== "EAGAIN") throw error; }
  }
}

const header = Buffer.alloc(20);
header.write("KRL1", 0, "latin1"); header.writeInt32LE(N, 4); header.writeInt32LE(obsDim, 8); header.writeInt32LE(N_ACTIONS, 12); header.writeFloatLE(info.lapLength, 16);
writeAll(header);

// KART_KSV=<file> in eval mode: save the first race (finished or partial) as a ghost file for the web client. KART_KSV_LOOK is any
// ghost file of the game (the kart and character shown are taken from it); KART_KSV_NAME is the driver name shown.
let ghostFile = evalMode ? process.env.KART_KSV : undefined, ghost: GhostRecorder | undefined;
const ghostEquipment: Record<string, number> = {};
for (const [name, key] of [["KART_KSV_KART", "kart"], ["KART_KSV_CHARACTER", "character"],
  ["KART_KSV_KART_PAINT", "kartPaint"], ["KART_KSV_CHARACTER_COLOR", "characterColor"],
  ["KART_KSV_PLATE", "plate"]] as const) {
  const raw = process.env[name];
  const value = Number(raw);
  if (raw && Number.isInteger(value) && value >= 0) ghostEquipment[key] = value;
}
function startGhost(): void {
  if (!ghostFile) return;
  ghost = new GhostRecorder(track!.replace(/-track\.1s$/, ""));
  ghost.capture(envs[0]!.env.v, 0);
}
function recordGhost(e: RlEnv, done: number): void {
  if (!ghostFile || !ghost) return;
  const elapsedMs = Math.max(0, e.env.now - e.env.startAt);
  ghost.capture(e.env.v, elapsedMs);
  if (!done) return;
  if (e.env.done !== "finished" && process.env.KART_KSV_PARTIAL !== "1") {
    ghostFile = undefined;
    return;
  }
  writeFileSync(ghostFile, ghost.file(readFileSync(process.env.KART_KSV_LOOK!), elapsedMs,
    process.env.KART_KSV_NAME || "AI", ghostEquipment));
  console.error(`RESULT ghost saved: ${ghostFile} (${(elapsedMs / 1000).toFixed(3)} s)`);
  console.error(`RESULT ghost outcome: ${e.env.done || "unknown"}`);
  ghostFile = undefined;
}

let lastTelemetry: number[] = [];
const resetOut = new Float32Array(N * obsDim);
const stepOut = new Float32Array(N * (2 * obsDim + 6));
const bytes = (a: Float32Array) => new Uint8Array(a.buffer, a.byteOffset, a.byteLength);
for (;;) {
  const cmd = readExact(1);
  if (!cmd || cmd[0] === 0x51) break;
  if (cmd[0] === 0x52) {
    envs.forEach((e, i) => resetOut.set(e.reset(), i * obsDim));
    startGhost();
    writeAll(bytes(resetOut));
  } else if (cmd[0] === 0x53) {
    const actions = readExact(N);
    if (!actions) break;
    const tail = N * 2 * obsDim;
    envs.forEach((e, i) => {
      const [reward, done] = e.step(actions[i]!);
      if (i === 0) recordGhost(e, done);
      stepOut.set(e.obs, (N + i) * obsDim);
      const t = tail + i * 6;
      stepOut[t] = reward; stepOut[t + 1] = done; stepOut[t + 2] = e.outcome; stepOut[t + 3] = e.progress; stepOut[t + 4] = e.steps; stepOut[t + 5] = e.raceMs;
      if (done) {
        if (i === 0) lastTelemetry = e.telemetry.values();
        e.reset();
        if (i === 0) startGhost();
      }
      stepOut.set(e.obs, i * obsDim);
    });
    writeAll(bytes(stepOut));
  } else if (cmd[0] === 0x54) {
    const out = Buffer.alloc(4 + 4 * lastTelemetry.length);
    out.writeInt32LE(lastTelemetry.length, 0);
    lastTelemetry.forEach((value, index) => out.writeFloatLE(Number.isFinite(value) ? value : -1, 4 + 4 * index));
    writeAll(out);
  }
}
const shortcuts = shortcutSummary();
console.error(`RESULT shortcutEntries=${shortcuts || "none"}`);
if (weakSpots) console.error(`RESULT weakSections=${weakSpots.summary() || "none"} weakStarts=${envs.reduce((sum, e) => sum + e.weakStartCount, 0)}`);
