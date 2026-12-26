// The web's side of the track tests (tests/tracks/run.py): a track of the newest web client in Node, with its own scene,
// moving roads, obstacles, events, traps and, with a kart, its own time attack stage. Writes what happened as a script
// and every value after every tick as a trace; tests/tracks/trace_track.cpp runs the script through the C++ engine.
// The columns and the scripts are described in TRACE.md.
//   node trace-track.mjs <site folder> <folder with kart-profiles.json> <jobs.json> <out folder> [seconds]
// seconds: no further job begins after so many. jobs.json: a list of { name, mode: "world" | "road" | "solo", track, seed, ticks, kart, slot, booster, speed }.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { openLibrary } from "./head-track";
import { openWebTrack } from "./web-race";
import { WorldRun } from "./trace-world";
import { RoadRun } from "./trace-road";
import { SoloRun } from "./trace-solo";

export interface Job {
  name: string; mode: "world" | "road" | "solo" | "formula"; track: string; seed: number; ticks: number;
  kart?: number; slot?: number; booster?: boolean; speed?: number;
  /** Only these places, as "event 3". */
  targets?: string[];
  /** Through every gate of the route instead of the other places. */
  gates?: boolean;
  /** With the scene's meshes and textures; the values are the same. */
  drawn?: boolean;
  /** head-track.ts */
  lentCamera?: boolean;
  /** Mode "formula", trace-formula.ts: one round of 极速方程, started over once, or with a kart that is not set further after a minute. */
  formula?: { difficulty: string; round: number; restarts?: boolean; stops?: boolean };
}

const [site, karts, jobsPath, outFolder, seconds = "1e9"] = process.argv.slice(2);
if (!outFolder) { console.error("usage: node trace-track.mjs <site folder> <karts folder> <jobs.json> <out folder> [seconds]"); process.exit(2); }
const jobs: Job[] = JSON.parse(readFileSync(jobsPath!, "utf8"));
mkdirSync(outFolder, { recursive: true });
const library = await openLibrary(site!);
let failed = 0;
for (const job of jobs) {
  const begun = performance.now();
  if (job !== jobs[0] && begun > Number(seconds) * 1000) break;
  try {
    const track = await openWebTrack(library, job.track, "time-attack", !job.drawn, job.lentCamera);
    const loaded = performance.now();
    const run = job.mode === "world" ? new WorldRun(track, job) : job.mode === "road" ? new RoadRun(track, job, karts!) : new SoloRun(track, job, karts!);
    run.play();
    const file = path.join(outFolder, job.name);
    writeFileSync(`${file}.names.txt`, run.trace.names.join("\n") + "\n");
    writeFileSync(`${file}.script`, run.script.join("\n") + "\n");
    writeFileSync(`${file}.js.bin`, run.trace.bytes());
    console.log(`RESULT ${JSON.stringify({ name: job.name, mode: job.mode, track: job.track, ticks: run.trace.rows.length, values: run.trace.names.length,
      loadMs: Math.round(loaded - begun), runMs: Math.round(performance.now() - loaded), coverage: run.coverage() })}`);
    track.map.renderScene?.dispose(); track.map.skydome?.dispose(); track.map.environment?.dispose?.();
  } catch (error) {
    failed++;
    console.log(`FAILED ${JSON.stringify({ name: job.name, mode: job.mode, track: job.track, error: String((error as Error)?.stack ?? error).slice(0, 1500) })}`);
  }
}
process.exit(failed ? 1 : 0);
