// Writes the scene files (.kns) of tracks as the newest web client races them (track-scene.ts). dump-scene.ts, over the trainer's
// copy of the web client, stays for the karts and the training.
//
//   node dump-track.mjs <site> <out folder> <kart part, or - > <id>[,<id>…] [models]
//
// <site>: a built web client's folder with p3553/ and __p3553/. <kart part>: a file with the bytes that
// kart-client/tools/physics_scene.py split() finds between a scene's two track parts. Without it the two parts stand
// side by side, which is enough for a track's pack; `head=` in the result is the length of the first. One line per
// track, "RESULT <id> …" or "FAILED <id> <reason>": what the format cannot say exactly is refused. `models`: writes the
// decrypted track models too, as <id>-track.1s, for dump-scene.ts. `<id>@brave`: the course of the team that drives a brave
// race the other way round.
// Bundled by tools/bundle-head.mjs.
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { loadHeadTrack, openLibrary } from "./head-track";
import { trackScene } from "./track-scene";

const [site, folder, kartPart, ids, models] = process.argv.slice(2);
if (!site || !folder || !kartPart || !ids) throw new Error("usage: dump-track.mjs <site> <out folder> <kart part, or -> <id>[,<id>…] [models]");
const kart = kartPart === "-" ? Buffer.alloc(0) : readFileSync(kartPart), library = await openLibrary(site);
for (const id of ids.split(",")) {
  try {
    const other = id.endsWith("@brave"), track = await loadHeadTrack(library, id.replace("@brave", ""), other
      ? { mode: "speed-individual", rules: { brave: { ruleset: "web-brave-v1", forwardTeam: 1, localTeam: 2 } } } : {}), { bytes, report } = await trackScene(library, id, track, kart);
    writeFileSync(path.join(folder, `${id}.kns`), bytes);
    if (models) writeFileSync(path.join(folder, `${id}-track.1s`), track.bytes);
    console.log(`RESULT ${id} bytes=${bytes.length} ${report}`);
  } catch (error) { console.log(`FAILED ${id} ${String((error as Error)?.message ?? error).replace(/\s+/g, " ")}`); }
}
