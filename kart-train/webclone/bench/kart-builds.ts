// What the garage lets each kart change, and the options it offers, for the panel's 改装 editor.
// Read from the same spec catalog and library tables the env server applies (kart-build.ts), so the page never
// offers a part, skill or cube function the game would refuse. Run next to the client after kart-profiles.ts:
//   node kart-builds.mjs [kart-profiles.json] [kart-builds.json]
import { readFileSync, writeFileSync } from "node:fs";
import { bundledVehicleSpecCatalog } from "./src/physics/bundled";
import { Jl as xunPartValue, Nf0 as xunSkills, T20 as classicParts, i7 as cubeAbilities, p20 as cubeAllowed,
  zx as slotLocked } from "./src/generated/library.js";
import { PART_SLOTS, partFamily, progressionKind } from "./kart-build";

const input = process.argv[2] ?? "kart-profiles.json", output = process.argv[3] ?? "kart-builds.json";
const profiles = JSON.parse(readFileSync(input, "utf8")).profiles as Record<string, any>;
const catalog = bundledVehicleSpecCatalog();
const karts: Record<string, unknown> = {};
let unavailable = 0;
for (const [id, profile] of Object.entries(profiles)) {
  if (profile.itemId === 0) continue;  // the practice kart takes no parts, strengthening or cube
  try {
    const spec: any = catalog.createVehicleParameters({ itemId: profile.itemId, systemKey: profile.systemKey }, 7).spec;
    const grade = profile.engineGrade, family = partFamily(spec, grade);
    const row: Record<string, unknown> = {};
    // 1–9 代 parts are inventory items; kart-build.ts does not carry them, so they are not offered.
    if (family && family !== "legacy") {
      row.parts = family;
      const locks = PART_SLOTS.map(slot => slotLocked(spec, slot) ? 1 : 0);
      if (locks.some(Boolean)) row.locks = locks;
    }
    if (family === "xun") {
      row.defaults = [spec.defaultEngineType, spec.defaultHandleType, spec.defaultWheelType, spec.defaultBoosterType];
      row.exceed = spec.defaultExceedType;
    }
    const progression = progressionKind(grade);
    if (progression) row.progression = progression;
    if (grade === 9 || cubeAllowed(grade)) row.cube = 1;
    if (Object.keys(row).length) karts[id] = row;
  } catch { unavailable++; }
}
const parts = Object.fromEntries((["x", "v1"] as const).map(family => [family, Object.fromEntries(PART_SLOTS.map(slot =>
  [slot, classicParts(family, slot).map((part: any) => [part.value, part.grade])]))]));
writeFileSync(output, JSON.stringify({
  version: 1, karts,
  tables: {
    slots: PART_SLOTS, parts,
    xunParts: Array.from({ length: 30 }, (_, index) => xunPartValue(index + 1)),
    cube: cubeAbilities.map((row: any) => ({ id: row.id, function: Math.floor(row.id / 100), level: row.level,
      label: row.label, field: row.field, delta: row.delta })),
    skills: xunSkills.map((row: any) => ({ id: row.id, label: row.label, field: row.field, values: row.values })),
  },
}));
console.log(`RESULT kart builds: ${Object.keys(karts).length} karts can be modified; ${unavailable} without a catalog row`);
