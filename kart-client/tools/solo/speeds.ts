// What the web client's speed levels do to a kart's driving numbers (h6 of generated/vehicle.js), for tools/solo_content.py:
//   node speeds.mjs <out.json> <folder with kart-profiles.json> [check.json petDriving.json garage.json]
// The levels are written as what each adds to the numbers of the standard one. With check.json also what the web makes of
// every kart at every level, alone, with some flying pets, with what the garage can do to it and in rooms whose name asks for a level,
// for -dev-speeds of the native client.
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { bundledVehicleSpecCatalog } from "@head/physics/bundled.ts";
import { pcVehicleData } from "@head/physics/pc-vehicle-parameters.ts";
import { defaultCnSpeedType, speedBaseline } from "@head/physics/speed-baseline.ts";
import { vehiclePhysicsParameters } from "@head/driving/physics-parameters.ts";
import { taiwanVehicleVariants } from "@head/resources/taiwan-vehicle-variants.ts";

const vehicle: any = await import("@head/generated/vehicle.js"), library: any = await import("@head/generated/library.js");
const [out, karts, check, petDriving, garage] = process.argv.slice(2);
const LEVELS: Record<string, number[]> = { 国服: [7, 6, 3, 0, 1, 2], 国服复古: [0, 1, 2, 3, 4, 5], 韩服复古: [0, 1, 2, 3, 4, 5] };
const FIELDS: string[] = vehicle.c40, STANDARD: any = defaultCnSpeedType, ENDLESS = 2_000_000;
const ROOM_WORDS = ["标准", "真无限", "慢速S0", "普通S1", "快速S2", "高速S3", "慢速", "s0", "普通", "S1", "快速", "s2", "高速", "S3", "新手", "初级", "L3", "l2", "L1", "pro"];
const profiles = JSON.parse(readFileSync(path.join(karts!, "kart-profiles.json"), "utf8")).profiles;
const catalog = bundledVehicleSpecCatalog();
const rows = (of: Record<string, number>) => Object.entries(of).filter(([, by]) => by !== 0).map(([name, by]) => ({ name, by }));

const levels = [];
for (const [version, speeds] of Object.entries(LEVELS)) for (const speed of speeds) {
  if (version === "国服" && speed === 7) continue;
  const fields: any = speedBaseline(version as any, speed);
  levels.push({ version, speed, gauge: fields.driftMaxGauge === 1, endless: fields.normalBoosterTime === ENDLESS, changes: rows(Object.fromEntries(FIELDS.map(name => [name,
    name === "driftMaxGauge" && fields[name] === 1 || /BoosterTime$/.test(name) && fields[name] === ENDLESS ? 0 : fields[name] - STANDARD[name]]))),
    variants: version === "国服" ? rows(pcVehicleData().speedProfiles[String(speed)]!.additions as any) : [] });
}
// The Taiwanese variants drive with their own numbers, but at the old versions' levels with those of the kart they are of.
const specOf = (id: number, speed: number, version: string): any => {
  const { systemKey, body } = profiles[id];
  return catalog.createVehicleParameters({ itemId: id, systemKey }, speed, body, version as any).spec;
};
/** `room`: the speed of the room, whose name may ask for another level (vehicle.js 6172-6194). */
const driven = (id: number, speed: number, version: string, pet?: unknown, build: unknown = {}, room?: number): any => {
  const { body, engineGrade } = profiles[id], spec = specOf(id, speed, version);
  const made = pet ? library.LI(spec, engineGrade ?? 0, library.p5({ builds: { [`${id}:0`]: build } }, id, 0), room ?? speed,
      { body: { attributes: Object.entries(body).map(([name, value]) => ({ name, value })) } }, { stats: pet }, (value: unknown) => vehicle.h6(value, version, speed))
    : vehicle.h6(library.e6(spec, engineGrade ?? 0, build, room ?? speed), version, speed, body);
  return room === 4 ? { ...made, driftMaxGauge: library.Lo } : made;
};
/** With what only a race with others needs. */
const numbers = (id: number, speed: number, version: string, spec = driven(id, speed, version)): any =>
  ({ ...vehiclePhysicsParameters(spec, { ...profiles[id].visual }, profiles[id].engineGrade), antiCollideBalance: spec.antiCollideBalance, chargeAntiCollideBalance: spec.chargeAntiCollideBalance });
const compared = (id: number, speed: number, version: string, pet?: unknown, build?: unknown, room?: number): Record<string, number> => {
  const of = numbers(id, speed, version, driven(id, speed, version, pet, build, room));
  return Object.fromEntries(Object.entries(of).filter(([, value]) => typeof value === "number" || typeof value === "boolean").map(([name, value]) => [name, Number(value)]));
};
const variants = [];
for (const { itemId, cnItemId } of taiwanVehicleVariants) {
  if (!profiles[itemId] || !profiles[cnItemId]) continue;
  const own: any = numbers(itemId, 7, "国服"), of: any = numbers(cnItemId, 7, "国服");
  variants.push({ id: itemId, numbers: Object.keys(of).filter(name => ["number", "boolean"].includes(typeof of[name]) && of[name] !== own[name]).map(name => ({ name, by: Number(of[name]) })) });
}
writeFileSync(out!, JSON.stringify({ levels, variants }));

/** Something the garage can make of a kart, always the same for the same `seed`. */
function buildOf(id: number, seed: number, parts: any[]) {
  let at = (id * 4 + seed) * 2654435761 >>> 0;
  const upTo = (most: number) => (at = (Math.imul(at, 1664525) + 1013904223) >>> 0, Math.floor(at / 4294967296 * (most + 1)));
  const grade: number = profiles[id].engineGrade ?? -1, family = grade > 6 ? ["x", "v1", "xun"][grade - 7] : "legacy", locks: number[] = specOf(id, 7, "国服").partsLocks;
  const build: any = {};
  if (id === 0 || grade < 0) return build;
  for (const [slot, lock] of Object.entries({ engine: 0, handle: 2, wheel: 1, booster: 3 })) {
    const fit = parts.filter(part => part.family === family && part.slot === slot);
    if (!locks[lock] && fit.length && upTo(3)) { const { name, ...part } = fit[upTo(fit.length - 1)]; build[slot] = part; }
  }
  const level = upTo(5);
  let left = grade === 9 ? level * (level + 1) / 2 : [0, 2, 5, 10, 20, 35][level]!;
  const spend = (most: number) => { const points = upTo(Math.min(most, left)); left -= points; return points; };
  if (grade === 9) {
    const ids = [1, 2, 3, 4, 5, 6, 7, 8, 9].sort(() => upTo(1) - 0.5).slice(0, 3);
    build.progression = { kind: "xun", level, skills: ids.map(id => ({ id, points: spend(5) })) };
    if (upTo(1)) build.exceedType = 1 + upTo(9);
  } else {
    if (grade < 7) build.progression = { kind: "classic", level, points: [0, 1, 2, 3].map(() => spend(10)) };
    if (grade > 0 && upTo(1)) build.factory = { active: upTo(3) > 0, abilities: [1, 2, 3, 4, 5, 6, 7, 8, 9].sort(() => upTo(1) - 0.5).slice(0, 3).map(group => group * 100 + 1 + upTo(2)) };
  }
  return build;
}

if (check) {
  // One pet of each sort that differs; the whole numbers of a level are those that are not the standard ones.
  const sorts = new Map(JSON.parse(readFileSync(petDriving!, "utf8")).pets.map(({ id, ...stats }: any) => [JSON.stringify(stats), { id, ...stats }]));
  const parts = JSON.parse(readFileSync(garage!, "utf8")).parts, builds: Record<string, unknown[]> = {};
  const all: Record<string, Record<string, unknown>> = {}, ids = Object.keys(profiles), pets = [...sorts.values()] as any[];
  ids.forEach((id, at) => {
    const standard = compared(Number(id), 7, "国服"), own: Record<string, unknown> = all[id] = { "国服 7 0 0": standard };
    builds[id] = [{}];
    const write = (version: string, speed: number, pet?: any, build?: unknown, room?: number) => {
      const of = compared(Number(id), speed, version, pet, build, room);
      own[`${version} ${speed} ${pet?.id ?? 0} ${build ? builds[id]!.push(build) - 1 : 0}${room ? " " + room : ""}`] = Object.fromEntries(Object.entries(of).filter(([name, value]) => value !== standard[name]));
    };
    for (const [version, speeds] of Object.entries({ ...LEVELS, 国服: [...LEVELS.国服!, 4] })) speeds.forEach((speed, place) => {
      if (version !== "国服" || speed !== 7) write(version, speed);
      write(version, speed, pets[(at + place) % pets.length]);
    });
    // What the garage can do: at the standard level, at another one, and there with a pet.
    const ways = Object.entries({ ...LEVELS, 国服: [...LEVELS.国服!, 4] }).flatMap(([version, speeds]) => speeds.map(speed => [version, speed] as const));
    const [version, speed] = ways[at % ways.length]!;
    write("国服", 7, undefined, buildOf(Number(id), 0, parts));
    write(version, speed, undefined, buildOf(Number(id), 1, parts));
    write(version, speed, pets[at % pets.length], buildOf(Number(id), 2, parts));
    // And in rooms of the two speeds.
    ways.forEach(([version, speed], place) => write(version, speed, (at + place) % 2 ? pets[(at + place) % pets.length] : undefined, buildOf(Number(id), 3 + place, parts), ((at >> 1) + place) % 2 ? 4 : 7));
  });
  // What rooms ask for with their names.
  const words = ["", "房间", ...ROOM_WORDS, ...ROOM_WORDS.map(word => `韩服${word}`), ...ROOM_WORDS.map((word, at) => `${word}${ROOM_WORDS[(at + 5) % ROOM_WORDS.length]}`), "韩服", "韩服复古", "国服复古", "无限", "BOSS1号房", "Profi", "比赛 L1", "PRO標準", "真 无限"];
  const rooms = words.flatMap(name => [4, 7].map(speed => ({ name, speed, asks: library.RI({ name, speed, gameplay: "ordinary" }) })));
  writeFileSync(check, JSON.stringify({ karts: all, builds, rooms }));
}
console.log(`${levels.length} levels, ${variants.length} variants${check ? `, ${Object.keys(profiles).length} karts` : ""}`);
