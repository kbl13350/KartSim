// The MULT block of dump-scene.ts for many karts at once, without a track: what a kart part (physicsKart of a content pack)
// made before that block existed lacks at its end. client/tools/add_multiplayer.py appends it.
//   node kart-mult.mjs <out.json> <speed level,...> <kart id> ...      writes { "<kart>": { "<speed>": "<base64>" } }
// Bundled with tools/bundle.mjs; kart-profiles.json, kart-builds.json and kart-remotes.json lie next to the bundle.
import { readFileSync, writeFileSync } from "node:fs";
import { applyKartBuild } from "./kart-build";
import { kartProfile } from "./kart-profile";
import { bundledVehicleSpecCatalog } from "./src/physics/bundled";
import { itemRaceVehicleSpec } from "./src/physics/item-race-tuning.ts";

const [out, speeds, ...karts] = process.argv.slice(2);
if (!out || !speeds || !karts.length) throw new Error("usage: node kart-mult.mjs <out.json> <speed level,...> <kart id> ...");
const remotes = JSON.parse(readFileSync(new URL("./kart-remotes.json", import.meta.url), "utf8")).karts;
const result: Record<string, Record<string, string>> = {}, missing: string[] = [];
for (const kart of karts) {
  try {
    const profile: any = kartProfile(Number(kart)), remote = remotes[kart];
    if (!remote) throw new Error("not in kart-remotes.json");
    result[kart] = {};
    for (const speed of speeds.split(",")) {
      const grade = Number(speed);
      const spec: any = applyKartBuild(bundledVehicleSpecCatalog().createVehicleParameters(
        { itemId: Number(kart), systemKey: profile.systemKey }, grade, profile.body, "国服").spec as any,
        profile.engineGrade, undefined, grade, Number(kart));
      const fields: [string, number][] = [
        ["antiCollideBalance", spec.antiCollideBalance], ["chargeAntiCollideBalance", spec.chargeAntiCollideBalance],
        ["itemBoosterFactor", itemRaceVehicleSpec(spec, { kind: "item" }, profile.body, undefined).boostAccelFactorOnlyItem],
        ["remoteMass", remote.mass[speed]], ["remoteHalfWidth", remote.halfWidth], ["remoteHalfLength", remote.halfLength],
      ];
      const parts = [Buffer.from("MULT"), int32(fields.length)];
      for (const [name, value] of fields) {
        if (typeof value !== "number") throw new Error(`${name} is ${value} at speed level ${speed}`);
        const text = Buffer.from(name, "utf16le"), number = Buffer.alloc(8);
        number.writeDoubleLE(value);
        parts.push(int32(name.length), text, number);
      }
      result[kart]![speed] = Buffer.concat(parts).toString("base64");
    }
  } catch (error) { delete result[kart]; missing.push(`${kart}: ${(error as Error).message}`); }
}
function int32(value: number): Buffer { const bytes = Buffer.alloc(4); bytes.writeInt32LE(value); return bytes; }
writeFileSync(out, JSON.stringify(result));
console.log(`RESULT ${Object.keys(result).length} karts${missing.length ? `, ${missing.length} without: ${missing.slice(0, 5).join("; ")}` : ""}`);
