import assert from "node:assert/strict";
import test from "node:test";
import { Vector3 } from "three";
import { ItemIdx, type ItemCatalog } from "../item/item-catalog";
import type { ItemCubeField } from "../item/item-cubes";
import { testItemCatalog } from "../item/item-race-test-support";
import { threeToClient } from "../item/item-race-rules";
import { LicenseItemAuthority, type LicenseItemTarget } from "../license/license-item-authority";
import type { LicenseTarget } from "../license/license-item-targets";
import { StoryAiRace, storyAiGridOffset, type StoryAi } from "./story-ai";

const path = () => [new Vector3(0, 0, 0), new Vector3(0, 0, 100000)];
// The compact unit-test catalog has items but no scene cube; AI pickup only
// asks the Stay state for its trigger size.
function catalog(): ItemCatalog {
  return { ...testItemCatalog(), cube: { states: new Map([["Stay", { name: "Stay", lifeMs: 0, attributes: { size: 2 } }]]) } } as unknown as ItemCatalog;
}

function config(name: string, extra: Partial<StoryAi> = {}): StoryAi {
  return { character: 1, kart: 23, kartPaint: 1, characterColor: 1, playerName: name,
    speed: 30, accel: 30, startTick: 0, level: 2, items: [ItemIdx.rocket], mode: "item",
    freeItems: true, ...extra };
}

function racer(cfg: StoryAi, lane = 0): StoryAiRace {
  const r = new StoryAiRace(cfg, path(), 3, lane);
  const state = r as unknown as { distances: number[]; finishIndex: number };
  state.distances = [0, 100000];
  state.finishIndex = 1;
  return r;
}

function field(...racers: StoryAiRace[]): StoryAiRace {
  const main = racers[0]!;
  (main as unknown as { racers: StoryAiRace[] }).racers = racers;
  return main;
}

interface AttackCall { item: number; from: string; eta: number; extra: Record<string, unknown> }
const authority = (calls: AttackCall[]) => ({
  options: { playerId: "player" },
  attack(item: number, from: string, eta: number, extra: Record<string, unknown> = {}) {
    calls.push({ item, from, eta, extra });
  },
}) as unknown as LicenseItemAuthority<LicenseTarget>;

// A row of boxes, one per start-grid lane. Each is just outside the 2 m
// pickup radius at the start, then swept through on the first advance
// (sweptThrough treats a start already inside as a prior hit).
const boxes = [0, 1, 2, 3, 4].map(lane => ({ id: lane + 1,
  position: { x: storyAiGridOffset(lane), y: 0, z: 2.05 } }));
function boxesForGrid(): ItemCubeField & { eaten: Set<number>; consumed: Array<{ id: number; at?: { x: number; y: number; z: number } }> } {
  const eaten = new Set<number>();
  const consumed: Array<{ id: number; at?: { x: number; y: number; z: number } }> = [];
  const field = {
    cubes: boxes,
    position: (id: number) => boxes.find(box => box.id === id)?.position,
    available: (id: number) => boxes.some(box => box.id === id) && !eaten.has(id),
    consume: (id: number, _now: number, follow: () => { x: number; y: number; z: number }) => {
      if (!field.available(id)) return false;
      eaten.add(id); consumed.push({ id, at: follow() });
      return true;
    },
  };
  return Object.assign(field, { eaten, consumed }) as unknown as ItemCubeField & {
    eaten: Set<number>; consumed: Array<{ id: number; at?: { x: number; y: number; z: number } }> };
}

const playerAtStart = { x: 0, y: 0, z: 0 };

test("multi-AI story item races give no free items and never fire without collecting a box", () => {
  const items = catalog();
  const group = field(racer(config("main", { items: [ItemIdx.shield] }), 0),
    racer(config("a", { items: [ItemIdx.shield] }), 1),
    racer(config("b", { items: [ItemIdx.shield] }), 2),
    racer(config("c", { items: [ItemIdx.shield] }), 3),
    racer(config("d", { items: [ItemIdx.shield] }), 4));
  const calls: AttackCall[] = [];
  for (const t of [100, 1700, 2400, 4000, 7300, 10000]) {
    group.update(t, t, playerAtStart, -1000, items, undefined, authority(calls));
  }
  assert.deepEqual(calls, [], "no box was touched, so no AI may use an item");
  for (const r of (group as unknown as { racers: StoryAiRace[] }).racers)
    assert.equal((r as unknown as { held?: number }).held, undefined);
});

test("multi-AI racers keep distinct grid lanes instead of overlapping on shared KAP starts", () => {
  const items = catalog();
  // Even on exactly the same recorded line the five rivals must stay 2 m
  // apart laterally, matching the renderer's seeded ghost start grid.
  const names = ["main", "one", "two", "three", "four"];
  const racers = names.map((name, lane) => racer(config(name), lane));
  const expected = [0, -2, 2, -4, 4];
  assert.deepEqual(names.map((_, lane) => storyAiGridOffset(lane)), expected);
  assert.equal(storyAiGridOffset(5), -6, "the player takes the next free grid slot");
  assert.deepEqual(racers.map(r => r.target.pose.position.x), expected);
  const group = field(...racers);
  const calls: AttackCall[] = [];
  group.update(100, 100, playerAtStart, -1000, items, undefined, authority(calls));
  assert.deepEqual(racers.map(r => r.target.pose.position.x), expected);
  for (const r of racers) assert.ok(r.target.pose.position.z > 0, "the karts moved forward");
  for (let a = 0; a < racers.length; a++) for (let b = a + 1; b < racers.length; b++)
    assert.ok(Math.abs(racers[a]!.target.pose.position.x - racers[b]!.target.pose.position.x) >= 2);
  // The AI's own water-bomb landing follows its shifted lane as well.
  const thrower = racer(config("thrower"), 1);
  const landing = (thrower as unknown as { bombLanding(): { x: number; y: number; z: number } }).bombLanding();
  assert.equal(landing.x, -2);
  assert.ok(Math.abs(landing.z - 211) < 0.01);
});

test("a single-rival story item race keeps the upstream free-item pacing", () => {
  const items = catalog();
  const solo = racer(config("solo", { items: [ItemIdx.shield], freeItems: true }), 0);
  const calls: AttackCall[] = [];
  for (const t of [100, 1700, 2500]) solo.update(t, t, playerAtStart, -1000, items, undefined, authority(calls));
  assert.equal(calls.length, 1);
  assert.equal(calls[0]!.item, ItemIdx.shield);
  assert.equal(calls[0]!.from, "story-rival");
  assert.deepEqual(calls[0]!.extra.targets, ["story-rival"]);
});

test("multi-AI item races collect from boxes and missiles can lock an AI ahead instead of the player", () => {
  const items = catalog();
  // The player is behind the whole pack. Under the old code every AI was
  // ahead of the player, so rockets were never fired at anyone.
  const speeds = [20, 32, 40, 48, 56];
  const names = ["main", "one", "two", "three", "four"];
  // Staircase acceleration gives each faster rival real longitudinal distance
  // from the slower ones; side-by-side karts are outside the 30° missile cone.
  const racers = speeds.map((speed, i) => racer(config(names[i]!, { speed, accel: speed, items: [ItemIdx.rocket] }), i));
  const group = field(...racers);
  for (const r of racers) (r as unknown as { draw: () => number }).draw = () => ItemIdx.rocket;
  const calls: AttackCall[] = [];
  const boxField = boxesForGrid();
  group.update(100, 100, playerAtStart, -1000, items, boxField, authority(calls));
  for (const r of racers) assert.equal((r as unknown as { held?: number }).held, ItemIdx.rocket);
  assert.deepEqual([...boxField.eaten].sort(), [1, 2, 3, 4, 5], "every eaten box is consumed for everyone");
  for (const box of boxes) assert.equal(boxField.available(box.id), false, "the consumed box disappears until it respawns");
  assert.deepEqual(boxField.consumed.map(c => c.id).sort(), [1, 2, 3, 4, 5]);
  for (const eaten of boxField.consumed) assert.deepEqual(eaten.at, racers[boxes.findIndex(b => b.id === eaten.id)]!.target.pose.position);
  assert.equal(calls.length, 0, "the pickup delay has not elapsed yet");
  group.update(900, 900, playerAtStart, -1000, items, undefined, authority(calls));
  // All racers' rank leads are refreshed by the 900ms tick; the next frame
  // uses them (the per-frame update is in place, so rank[faster] is one tick old).
  group.update(901, 901, playerAtStart, -1000, items, undefined, authority(calls));
  const rockets = calls.filter(c => c.item === ItemIdx.rocket);
  assert.ok(rockets.length > 0, "behind rivals fire at racers ahead");
  const fromSlowest = rockets.filter(c => c.from === "story-rival");
  assert.equal(fromSlowest.length, 1);
  const target = (fromSlowest[0]!.extra.targets as string[])[0]!;
  assert.match(target, /^story-rival-\d+$/, "the slowest AI locks another AI, not only the player");
  for (const shot of rockets) assert.ok(!(shot.extra.targets as string[]).includes(shot.from), "no AI targets itself");
  assert.ok(rockets.every(c => !(c.extra.targets as string[]).includes("player")));
});

test("story AI attacks settle on AI targets; magnets do not damage them", () => {
  const items = catalog();
  const make = (id: string): LicenseItemTarget => ({ id, alive: true, pose: { position: { x: 0, y: 0, z: 0 } },
    ground: { x: 0, y: 0, z: 0 } });
  const targets = [make("ai-1"), make("ai-2"), make("ai-3")];
  let now = 100;
  const resolved: string[] = [];
  const auth = new LicenseItemAuthority({
    playerId: "player", catalog: items, capacity: 2, startSlots: [], now: () => now,
    position: () => ({ x: 0, y: 0, z: 0 }), targets,
    resolveHit: target => { resolved.push(target.id); return { result: "hit" as const }; },
  });
  auth.attack(ItemIdx.rocket, "ai-0", 300, { targets: ["ai-1"] });
  auth.update(399);
  assert.deepEqual(resolved, []);
  auth.update(400);
  assert.deepEqual(resolved, ["ai-1"], "a rocket from one AI lands on another AI");
  now = 500;
  auth.attack(ItemIdx.magnet, "ai-0", 0, { targets: ["ai-2"] });
  auth.update(1000);
  assert.deepEqual(resolved, ["ai-1"], "a pulling magnet is not a damage hit");
  now = 1100;
  auth.attack(ItemIdx.waterBomb, "ai-0", 0, { targets: [], point: threeToClient({ x: 0, y: 0, z: 0 }) });
  for (let t = 1101; t <= 5000; t += 100) auth.update(t);
  assert.deepEqual(resolved.slice(1).sort(), ["ai-1", "ai-2", "ai-3"], "the blast catches every AI in its radius");
});