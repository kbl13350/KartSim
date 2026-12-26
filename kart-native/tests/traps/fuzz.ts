// A kart that flies about between traps on moving carriers, with frames of 1 to 200 ms and jumps: more than a race reaches
// (tests/tracks), above all a trap crossed between two frames. The web client's own field (item/item-hazards.ts) says
// what happens; fuzz.cpp replays the file.   node fuzz.mjs <out.bin> [rounds] [seed]
// Bundled by tools/bundle-head.mjs. Numbers are float64: traps, cooldown, radii; then per step: a new start, now, kart (3),
// may trigger, at a new start the carriers' places (3 each, the scene's axes), what the field says of each trap (inside,
// triggered, at), and the places after the step.
import { writeFileSync } from "node:fs";
import { createItemHazardField } from "@head/item/item-hazards.ts";

const [file, rounds = "200", seed = "1"] = process.argv.slice(2), out: number[] = [];
let state = Number(seed);
const random = () => { state = (state + 0x6d2b79f5) | 0; let t = Math.imul(state ^ state >>> 15, 1 | state); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
const TRAPS = 4, radii = Array.from({ length: TRAPS }, () => Math.fround(1 + random() * 4)), cooldownMs = 1000;
out.push(TRAPS, cooldownMs, ...radii);
let steps = 0, fired = 0, crossed = 0;
for (let round = 0; round < Number(rounds); round++) {
  const places = radii.map(() => [random() * 40 - 20, random() * 40 - 20, random() * 6]);
  const matrix = (anchor: unknown) => { const m = new Array(16).fill(0), [x, y, z] = places[anchor as number]!; m[12] = x; m[13] = y; m[14] = z; return m; };
  const client = (at: number[]) => ({ x: at[0]!, y: at[2]!, z: -at[1]! });
  const field: any = createItemHazardField({ cooldownMs, hazards: radii.map((radius, id) => ({ id, radius, anchor: id, position: client(places[id]!) })) as any }, matrix as any);
  let kart = { x: 0, y: 1, z: 0 }, may = true, contact: any;
  // Around 2^32 as well, where the clock begins again.
  let now = round % 3 === 0 ? 4294967296 - 20000 : 1000 + Math.floor(random() * 1e6), first = 1;
  const way = { x: 0, y: 0, z: 0 };
  field.attach({ queueKartPairObject(object: unknown) { contact = object; }, isKartPeer: () => true } as any, () => kart, () => may, () => { fired++; });
  for (let step = 0; step < 600; step++, steps++) {
    const elapsed = 1 + Math.floor(random() * (random() < 0.2 ? 200 : 32));
    if (random() < 0.05) { const goal = client(places[Math.floor(random() * TRAPS)]!), speed = 5 + random() * 110, length = Math.hypot(goal.x - kart.x, goal.y - kart.y, goal.z - kart.z) || 1;
      way.x = (goal.x - kart.x) / length * speed; way.y = (goal.y - kart.y) / length * speed; way.z = (goal.z - kart.z) / length * speed; }
    now = (now + elapsed) % 4294967296;
    kart = random() < 0.01 ? { x: random() * 40 - 20, y: random() * 6, z: random() * 40 - 20 }
      : { x: Math.fround(kart.x + way.x * elapsed / 1000), y: Math.fround(kart.y + way.y * elapsed / 1000), z: Math.fround(kart.z + way.z * elapsed / 1000) };
    if (Math.hypot(kart.x, kart.z) > 60) kart = { x: 0, y: 1, z: 0 };
    if (random() < 0.02) may = !may;
    out.push(first, now, kart.x, kart.y, kart.z, may ? 1 : 0, ...first ? places.flat() : []);
    const before = field.entries.map((entry: any) => entry.triggeredAt);
    contact.slot13(undefined, now);
    crossed += field.entries.filter((entry: any, i: number) => entry.triggeredAt !== before[i] && !entry.inside).length;
    for (const entry of field.entries) out.push(entry.inside ? 1 : 0, entry.triggered ? 1 : 0, entry.triggeredAt);
    for (const place of places) { place[0]! += random() * 0.2 - 0.1; place[1]! += random() * 0.2 - 0.1; }
    out.push(...places.flat()); field.update(now); first = 0;
  }
}
writeFileSync(file!, Buffer.from(new Float64Array(out).buffer));
console.log(`${steps} steps, ${fired} traps sprung, ${crossed} of them crossed between two frames`);
