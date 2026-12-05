// Put the drive of one ghost file (.ksv) into the envelope of another:  node ksv-graft.mjs DRIVE HOST OUT [TRACK_ID] [--keep-time]
// The stamps and the time come from DRIVE; everything else is HOST's: title, region, recorder, date, player and kart.
// For showing a race driven elsewhere to the game, filed the way the game filed HOST (a recording the game made itself).
// --keep-time leaves HOST's time in the header (to find out whether the game compares it with its own records).
// A drive from the web client's recorder gets the driver animation the game files (see withGameStatus in ksv.ts).
// The writer recalculates the name hash and the record checksum, so it first has to give HOST back byte for byte.
import { readFileSync, writeFileSync } from "node:fs";
import { ksvCompression } from "./src/codecs/ksv-compression";
import { decodeKrData, decodeKsvBody, decodeKsvFile, encodeKsvBody, encodeKsvFile } from "./src/game/ghost/ksv-codec";
import { ghostZCeiling } from "./src/timeattack/ranked-race";
import { withGameStatus } from "./ksv";

const words = process.argv.slice(2);
const keepTime = words.includes("--keep-time");
const [driveFile, hostFile, out, track] = words.filter((word) => word !== "--keep-time");
if (!driveFile || !hostFile || !out) { console.error("usage: node ksv-graft.mjs DRIVE HOST OUT [TRACK_ID] [--keep-time]"); process.exit(2); }
const ceiling = ghostZCeiling(track ?? "");
const body = decodeKrData(readFileSync(hostFile).subarray(4), ksvCompression);
const host = decodeKsvBody(body, ceiling);
const faithful = Buffer.from(encodeKsvBody(host, ceiling)).equals(Buffer.from(body));
const drive = decodeKsvFile(readFileSync(driveFile), ceiling, ksvCompression);
if (drive.trackName.toLowerCase() !== host.trackName.toLowerCase()) {
  console.log(`RESULT error=the files are of different tracks: ${drive.trackName} and ${host.trackName}`);
  process.exit(1);
}
const timeMs = keepTime ? host.bestTimeMs : drive.bestTimeMs;
const bare = drive.records.every((record) => record.stamps.every((stamp) => (stamp.status & (15 << 3 | 4096)) === 0));
const records = bare ? drive.records.map((record) => ({ ...record, stamps: withGameStatus(record.stamps as never[]) })) : drive.records;
if (faithful) writeFileSync(out, encodeKsvFile({ ...host, bestTimeMs: timeMs, records: records as never }, ceiling, ksvCompression));

const written = faithful ? decodeKsvFile(readFileSync(out), ceiling, ksvCompression) : undefined;
// Checked against DRIVE itself: every stamp where and when it was, and status differing in the animation bits at most.
const plain = (stamp: { status: number }) => JSON.stringify({ ...stamp, status: stamp.status & ~(15 << 3 | 4096) });
const same = written !== undefined && written.bestTimeMs === timeMs && written.records.length === drive.records.length
  && written.records.every((record, r) => record.stamps.length === drive.records[r]!.stamps.length
    && record.stamps.every((stamp, i) => plain(stamp) === plain(drive.records[r]!.stamps[i]!)));
console.log(`RESULT ${faithful ? out : "nothing written"}: writer gives HOST back byte for byte: ${faithful}`
  + (written ? `; time=${(written.bestTimeMs / 1000).toFixed(3)} s kart=${(written.players[0]?.equipment as any)?.kart} `
    + `stamps=${written.records[0]?.stamps.length} driver animation ${bare ? "added" : "as in DRIVE"}; drive kept: ${same}` : ""));
process.exit(same ? 0 : 1);
