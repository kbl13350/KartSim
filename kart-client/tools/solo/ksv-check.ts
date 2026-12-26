// Holds what the native client reads out of .ksv files and writes into them (-dev-ksv) against the web client's own codec and playback:
//   node ksv-check.mjs <folder>        after: bundle-head.mjs … "generated/timeattack.js:FD,RD,ID,P_"
import { existsSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { decodeKsvFile } from "@head/game/ghost/ksv-codec.ts";
import { ksvCompression } from "@head/codecs/ksv-compression.ts";
import { ghostEquipmentFromKsv } from "@head/timeattack/ghost-equipment.ts";

// The module of the playback also makes pages: for them everything of a browser is there and does nothing.
const nothing: any = new Proxy(function () {}, { get: (_, key) => key === Symbol.toPrimitive ? () => 0 : key === "then" ? undefined : nothing, set: () => true, apply: () => nothing, construct: () => nothing });
for (const name of ["document", "window", "HTMLElement", "Image", "localStorage", "location", "ResizeObserver", "customElements"]) if (!(name in globalThis)) (globalThis as any)[name] = nothing;
const play: any = await import("@head/generated/timeattack.js"), world: any = await import("@head/generated/world.js");
const folder = process.argv[2]!;
let files = 0, refused = 0, stamps = 0, poses = 0, wrong = 0, far = 0, turned = 0;
const same = (name: string, a: unknown, b: unknown) => { if (JSON.stringify(a) !== JSON.stringify(b)) { wrong++; if (wrong < 20) console.log(name, JSON.stringify(a)?.slice(0, 200), JSON.stringify(b)?.slice(0, 200)); } };
for (const name of readdirSync(folder).filter(one => one.endsWith(".ksv"))) {
  const file = path.join(folder, name);
  const read = (from: string): any => { const bytes = new Uint8Array(readFileSync(from)); let first; for (const ceiling of [1500, 3000]) try { return decodeKsvFile(bytes, ceiling, ksvCompression); } catch (error) { first ??= error; } throw first; };
  if (!existsSync(file + ".json")) { let good = true; try { read(file); } catch { good = false; } if (good) { wrong++; console.log(name, "cannot be read by the native client"); } else refused++; continue; }
  const its = JSON.parse(readFileSync(file + ".json", "utf8")), web = read(file), again = read(file + ".again");
  files++;
  for (const [key, mine] of Object.entries({ headerVersion: "version", bestTimeMs: "bestMs", trackName: "track", recorderName: "recorder", description: "description", recordTitle: "title", isOfficial: "official", contestType: "contest", recordingDateDays: "days", recordingDateTime: "time" })) same(name + " " + key, web[key], its.run[mine]);
  same(name + " speed", web.speed ?? 7, its.run.speed);
  web.players.forEach((player: any, at: number) => {
    const one = its.run.players[at], worn = ghostEquipmentFromKsv(player.equipment, player.playerName) as any, mine = (slot: number) => one.worn[slot] ?? 0, no = (value: number) => Math.max(0, value ?? 0);
    same(name + " player", [player.playerName, player.clubName, worn.character, worn.kart, worn.kartPaint, worn.characterColor, no(worn.plate), no(worn.goggle), no(worn.balloon), no(worn.headBand), no(worn.handGearL), worn.plateText, worn.startSlot],
      [one.name, one.club, one.character, one.kart, one.paint, one.dye, mine(4), mine(8), mine(9), mine(11), mine(16), one.plateText, one.startSlot]);
    const back = ghostEquipmentFromKsv(again.players[at].equipment, again.players[at].playerName) as any;
    for (const key of Object.keys(worn)) if (worn[key] !== undefined && typeof worn[key] === "number") same(name + " again " + key, no(worn[key]), no(back[key])); else if (worn[key] !== undefined) same(name + " again " + key, worn[key], back[key]);
  });
  web.records.forEach((record: any, at: number) => {
    stamps += record.stamps.length;
    same(name + " stamps", record.stamps, its.run.records[at].map((one: any) => ({ time: one.time, x: one.x, y: one.y, z: one.z, w: one.w, qx: one.qx, qy: one.qy, qz: one.qz, status: one.status })));
    same(name + " again stamps", record.stamps, again.records[at].stamps);
    its.poses[at].forEach((mine: number[], i: number) => {
      const sample = play.FD(record, i * its.step), pose = world.LL(sample, world.kL());
      poses++;
      const p = [pose.position, pose.forward, pose.up].flatMap(v => [v.x, v.y, v.z]);
      far = Math.max(far, Math.hypot(p[0]! - mine[0]!, p[1]! - mine[1]!, p[2]! - mine[2]!));
      for (let k = 3; k < 9; k++) turned = Math.max(turned, Math.abs(p[k]! - mine[k]!));
      same(name + " state " + i, [play.RD(sample.status), play.ID(sample.status), (sample.status & 128) !== 0 ? 1 : 0, play.P_(sample.status) ? 1 : 0], mine.slice(9));
    });
  });
}
console.log(`${files} files (${refused} that neither can read), ${stamps} stamps, ${poses} poses, ${wrong} wrong; farthest ${far.toFixed(5)} m, most turned ${turned.toFixed(5)}`);
process.exitCode = wrong || !files ? 1 : 0;
