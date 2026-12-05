// Print what a ghost file (.ksv) holds:  node ksv-info.mjs FILE [TRACK_ID] [STAMPS_JSON]
// With STAMPS_JSON, every stamp of the first record is also written to that file.
import { readFileSync, writeFileSync } from "node:fs";
import { ksvCompression } from "./src/codecs/ksv-compression";
import { decodeKsvFile } from "./src/game/ghost/ksv-codec";
import { ghostZCeiling } from "./src/timeattack/ranked-race";

const [file, track, stampsJson] = process.argv.slice(2);
if (!file) { console.error("usage: node ksv-info.mjs FILE [TRACK_ID]"); process.exit(2); }
const ghost = decodeKsvFile(readFileSync(file), ghostZCeiling(track ?? ""), ksvCompression);
const record: any = ghost.records[0] ?? {};
const list: any[] = Object.values(record).find(Array.isArray) as any[] ?? [];
console.log(`RESULT track=${ghost.trackName} time=${(ghost.bestTimeMs / 1000).toFixed(3)} s player=${JSON.stringify(ghost.players[0]?.playerName)} `
  + `version=${ghost.headerVersion}/${ghost.recordVersion} speed=${ghost.speed} records=${ghost.records.length} `
  + `recordKeys=${Object.keys(record).join(",")} stamps=${list.length}`);
const { players, records, opaqueBlob, ...header } = ghost;
console.log(`header ${JSON.stringify(header)}`);
console.log(`equipment ${JSON.stringify(players[0]?.equipment)}`);
for (const index of [0, 1, 2, list.length - 2, list.length - 1]) if (list[index]) console.log(`stamp ${index}: ${JSON.stringify(list[index])}`);
// The kart waits on the grid until START, so where it first leaves the grid tells how much countdown the file holds.
// The grid is the second stamp: the first one is whatever pose the recording was begun with.
const grid = list[1] ?? list[0];
const moved = list.findIndex((stamp, index) => index > 1 && Math.abs(stamp.x - grid.x) + Math.abs(stamp.y - grid.y) > 1);
console.log(`start: the kart first moves at stamp ${moved}` + (moved < 0 ? "" : `, ${(list[moved].time / 10).toFixed(1)} s into the file`)
  + `; the last stamp is at ${((list[list.length - 1]?.time ?? 0) / 10).toFixed(1)} s`);
if (stampsJson) writeFileSync(stampsJson, JSON.stringify(list));
