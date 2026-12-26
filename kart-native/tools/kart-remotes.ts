// What a multiplayer race needs to know of every kart as an OPPONENT's kart: the mass and the box that the web's race
// loader computes for a participant (generated/library.js u10, called in generated/vehicle.js loadRosterEntry), which
// are not the ones the kart itself drives with (el() clamps those). dump-scene.ts puts them into a scene file's MULT.
//   node kart-remotes.mjs <the mirror's site folder> <out.json>
// Bundled with tools/bundle.mjs like the other tools. The loading is bench/kart-profiles.ts's.
import { closeSync, openSync, readFileSync, readSync, writeFileSync } from "node:fs";
import { inflateSync } from "node:zlib";
import path from "node:path";

(globalThis as any).document ??= { createElement: () => ({ relList: { supports: () => true } }) };
const { Sw, u10, xa } = await import("./src/generated/library.js") as any;
const { t3, J5, MZ } = await import("./src/generated/formats.js") as any;

const [mirror, out] = process.argv.slice(2);
if (!mirror || !out) throw new Error("usage: node kart-remotes.mjs <site folder> <out.json>");
const index = JSON.parse(inflateSync(readFileSync(path.join(mirror, "__p3553/archive-index"))).toString("utf8"),
  (_key, value) => value?.$u8 ? Uint8Array.from(Buffer.from(value.$u8, "base64")) : value);
const manifest = JSON.parse(readFileSync(path.join(mirror, "__p3553/resources"), "utf8"));
function source(name: string, size: number) {
  const read = (start: number, end: number) => {
    const bytes = new Uint8Array(end - start), fd = openSync(path.join(mirror!, "p3553", name), "r");
    try {
      for (let cursor = 0; cursor < bytes.length;) {
        const count = readSync(fd, bytes, cursor, bytes.length - cursor, start + cursor);
        if (!count) throw new Error(`${name}: incomplete read`);
        cursor += count;
      }
    } finally { closeSync(fd); }
    return bytes.buffer;
  };
  return { name, size, arrayBuffer: async () => read(0, size),
    slice: (start = 0, end = size) => ({ arrayBuffer: async () => read(start, end) }) };
}
const library = await Sw.load(manifest.files.map((file: any) => source(file.name, file.size)), undefined, index);
if (library.errors.length) throw new Error(library.errors.join("\n"));
const levels: Record<string, any> = {};
for (let speed = 0; speed < 10; speed++) {
  try { levels[speed] = (await MZ(library, speed)).value; } catch { /* the game has no such speed level */ }
}
if (!levels[7]) throw new Error("the parameters of speed level 7 are missing");
const karts: Record<string, any> = {}, errors: Record<string, string> = {};
const bounds = new Map<string, any>();
const definitions = (await library.itemTableGarageDefinitions()).filter((item: any) =>
  item.kind === "kart" && (item.itemId > 0 || item.systemKey === "practiceKart"));
for (const item of definitions) {
  const id = String(item.itemId);
  try {
    if (karts[id] || errors[id]) { delete karts[id]; throw new Error(`ambiguous kart identity ${id}`); }
    const resources = await t3(library, `kart_/${item.internalId}/model.1s`, item.systemKey);
    const model = resources.find(["model.1s"]);
    if (!model) throw new Error("model missing");
    let box = bounds.get(model.virtualPath);
    if (!box) { box = J5(xa(await model.bytes())).rootBounds; bounds.set(model.virtualPath, box); }
    const mass: Record<string, number> = {};
    let halfWidth = 0, halfLength = 0;
    for (const [speed, level] of Object.entries(levels)) {
      const remote = u10(level, resources.parameter.value, box);
      mass[speed] = remote.mass; ({ halfWidth, halfLength } = remote);
    }
    karts[id] = { halfWidth, halfLength, mass };
  } catch (error) { errors[id] = error instanceof Error ? error.message : String(error); }
}
writeFileSync(out, JSON.stringify({ version: 1, revision: manifest.revision, karts, errors }));
console.log(`RESULT ${Object.keys(karts).length} karts as opponents, speed levels ${Object.keys(levels).join(" ")}; ${Object.keys(errors).length} unavailable`);
