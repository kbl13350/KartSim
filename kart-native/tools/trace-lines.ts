// The web's side of the mode "lines" (tests/tracks/run.py): the line of a story driver whose chapter gives him none
// (story/story-ai.ts bindRoute), on the course of any track: along the middle for one lap and for the track's own laps, and
// beside it for the drivers of a grid. Where the web finds none it throws, and kc_rival_add has to say the same.
//   node trace-lines.mjs <site folder> <folder with kart-profiles.json> <jobs.json> <out folder> [seconds]     as trace-track.mjs
// Script: l laps lane = one driver and one row.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { StoryAiRace } from "@head/story/story-ai.ts";
import { openLibrary } from "./head-track";
import { Digest, openWebTrack, putDigest, Trace } from "./web-race";
import { refusal } from "./track-plan";
import type { Job } from "./trace-track";

const [site, , jobsPath, outFolder, seconds = "1e9"] = process.argv.slice(2);
const library = await openLibrary(site!);
mkdirSync(outFolder!, { recursive: true });
let failed = 0;
for (const [index, { name, track: id }] of (JSON.parse(readFileSync(jobsPath!, "utf8")) as Job[]).entries()) {
  const begun = performance.now();
  if (index && begun > Number(seconds) * 1000) break;
  try {
    const track = await openWebTrack(library, id, "time-attack", true), { data } = track.world, trace = new Trace(), script: string[] = [], refused: string[] = [];
    // Where one only roams the web counts 99999 laps.
    for (const laps of new Set([1, data.lapTarget < 1000 ? data.lapTarget : 2])) for (const lane of [0, 1, 2, 5]) {
      const driver: any = new StoryAiRace({ playerName: "", speed: 30, accel: 10, startTick: 0 } as any, [], laps, lane), line = new Digest(), distances = new Digest(), message = new Digest();
      let found = true;
      try { driver.bindRoute({ ...data, sections: data.sections }, track.world); } catch (error) { if (!refusal(error)) throw error; found = false; for (const byte of new TextEncoder().encode((error as Error).message)) message.mix(byte); refused.push(`${laps} laps, lane ${lane}: ${(error as Error).message}`); }
      if (found) { for (const at of driver.path) line.point(at); for (const distance of driver.distances) distances.mix(distance); }
      trace.put("laps", laps); trace.put("lane", lane); trace.put("found", found); putDigest(trace, "message", message); trace.put("points", found ? driver.path.length : 0); trace.put("finishIndex", found ? driver.finishIndex : 0);
      putDigest(trace, "line", line); putDigest(trace, "distances", distances);
      trace.end(); script.push(`l ${laps} ${lane}`);
    }
    const file = path.join(outFolder!, name);
    writeFileSync(`${file}.names.txt`, trace.names.join("\n") + "\n"); writeFileSync(`${file}.script`, script.join("\n") + "\n"); writeFileSync(`${file}.js.bin`, trace.bytes());
    console.log(`RESULT ${JSON.stringify({ name, mode: "lines", track: id, ticks: trace.rows.length, values: trace.names.length, runMs: Math.round(performance.now() - begun), coverage: { reached: {}, wanted: {}, refused } })}`);
  } catch (error) {
    failed++;
    console.log(`FAILED ${JSON.stringify({ name, mode: "lines", track: id, error: String((error as Error)?.stack ?? error).slice(0, 1500) })}`);
  }
}
process.exit(failed ? 1 : 0);
