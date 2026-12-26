// What needs no controller: the roll's vectors, and random questions to passives, rules and the hazard field with the web's answers.
import { readFileSync } from "node:fs";
import vectors from "@web/item/item-roll-vectors.json";
import { FakeItemConnection, FakePresenter, pose, SERVER_OFFSET_MS, testItemCatalog } from "@real/item-race-test-support";
import { createItemHazardField } from "@web/item/item-hazards";
import { ITEM_RULES } from "@web/item/item-catalog";
import * as passives from "@web/item/item-passives";
import { ItemRaceController } from "@web/item/item-race-controller";
import * as rules from "@web/item/item-race-rules";
import { parseItemServerEvent } from "@web/multiplayer/server-events";
import { createItemDriver } from "@web/driving/item-test-fixtures";

type Any = any;
const web = testItemCatalog();
/** The catalogue of the controller tests, in the form of Content/items/catalog.json. */
export const catalog = { items: web.items.map((item: Any) => ({ idx: item.idx, name: item.name, folder: item.folder, base: item.base, title: item.title, description: "",
  behaviour: item.behaviour, states: [...item.states.values()].map(({ name, lifeMs, size, auxFx }: Any) => ({ name, life: lifeMs, size, auxFx })) })), cube: [], passives: {}, animals: {} };

let seed = 1;
const random = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
const between = (a: number, b: number) => Math.fround(a + (b - a) * random());
const one = <T>(from: readonly T[]) => from[Math.floor(random() * from.length)]!;
const point = (size: number) => ({ x: between(-size, size), y: between(-size / 8, size / 8), z: between(-size, size) });
const direction = () => { const at = point(1), length = Math.hypot(at.x, at.y, at.z) || 1; return { x: at.x / length, y: at.y / length, z: at.z / length }; };
const many = <T>(count: number, make: (index: number) => T) => Array.from({ length: count }, (_, index) => make(index));

export async function samples(): Promise<unknown> {
  // The real tables, as tools/items.py wrote them, through the web's own reader.
  const real = JSON.parse(readFileSync(process.argv[3]!, "utf8"));
  const table = passives.createItemPassiveTable({ name: "itemtable", attributes: [], children: Object.entries(real.passives).flatMap(([name, rows]: Any) =>
    Object.entries(rows).map(([id, row]: Any) => ({ name, attributes: Object.entries({ id, ...row }).map(([key, value]) => ({ name: key, value: String(value) })), children: [] }))) } as Any);
  const holders = Object.entries(passives.PASSIVE_SLOTS), items = real.items.map((item: Any) => item.idx);
  const equipment = many(60000, index => {
    const itemIds = Object.fromEntries(holders.map(([tag, slot]) => [slot, random() < 0.8 ? Number(one(Object.keys(real.passives[tag] ?? { 0: 0 }))) : 0]));
    const worn = passives.racerPassives(table, itemIds), hazard = random() < 0.3, spent = random() < 0.3;
    const context = { raceId: `race-${index % 977}`, useId: hazard ? 0 : index + 1, hazardId: hazard ? index % 90 : undefined, victimId: one(["甲", "p-1", "rival"]), itemId: one(items) as number,
      trackId: one(["ice_I01", "village_R01", undefined]) };
    const block = passives.equipmentBlock(worn, context) as Any, cloud = passives.cloudFactors(worn);
    return { itemIds, ...context, spent, web: [block ? [block.by, block.bonus ?? false] : null, passives.partialVariant(worn, context, { balloonSpent: spent }) ?? null, passives.quickEscape(worn, context),
      cloud.opacity, cloud.duration, passives.itemBoosterBonusMs(worn)] };
  });
  const sweeps = many(20000, () => {
    const to = point(20), from = random() < 0.1 ? undefined : { x: to.x + between(-9, 9), y: to.y + between(-1, 1), z: to.z + between(-9, 9) }, elapsed = one([0, 16, 50, 100, 300, -5]), at = point(20), radius = between(0.5, 12);
    const wall = { point: at, normal: direction(), up: direction(), halfWidth: ITEM_RULES.cloudWallHalfWidthM, height: ITEM_RULES.cloudWallHeightM, depth: ITEM_RULES.cloudWallDepthM };
    wall.normal = rules.levelAxis(wall.normal, wall.up);
    const part = between(-0.2, 1.2);
    return { from, to, elapsed, at, radius, part, facing: wall.normal, up: wall.up, web: [rules.sweepOrigin(from, to, elapsed) !== undefined, rules.sweptThrough(from, to, at, radius), rules.throughWall(from, to, wall),
      from ? [rules.areaEntry(from, to, at, radius) ?? null, rules.positionAt(from, to, part)] : null, rules.roadAxis(wall.normal, wall.up)] };
  });
  const aims = many(20000, () => {
    const position = point(50), axis = direction(), up = direction(), karts = many(Math.floor(random() * 8), index => ({ playerId: `p${index}`, position: random() < 0.5 ? point(260) :
      { x: position.x + axis.x * between(1, 260) + between(-30, 30), y: position.y + axis.y * 60 + between(-9, 9), z: position.z + axis.z * between(1, 260) + between(-30, 30) } }));
    const currentId = random() < 0.6 ? "p0" : undefined;
    return { position, axis, up, karts, currentId, web: [rules.levelAxis(axis, up), rules.chooseAimTarget({ position, forward: axis }, karts, { axis, currentId })?.playerId ?? null] };
  });
  const flags = [false, true];
  const hits = [...web.items].flatMap((item: Any) => many(64, bits => {
    const [immune, shield, angel, invincible, suspended, blocked] = many(6, bit => (bits >> bit & 1) === 1) as [boolean, boolean, boolean, boolean, boolean, boolean];
    const equipment: Any = { block: blocked ? { by: one(["kart", "pet", "eat"]), bonus: one(flags) } : undefined, variant: one(["balloon", "headband", "bonus", undefined]) }, eta = one([0, 300, 900, 70000]);
    const done = rules.decideHit(item.idx, item.behaviour, { immune, shield, angel, invincible, suspended }, equipment);
    return { item: item.idx, immune, shield, angel, invincible, suspended, equipment, eta, web: [done.result === "blocked", done.by ?? null, done.variant ?? null, done.invincible ?? false,
      rules.effectStartOffsetMs(item.behaviour, eta), rules.warningOf(item.idx, item.behaviour) ?? null, rules.physicsEffect(item.behaviour.effect) !== undefined] };
  }));
  // Messages with missiles left in a slot and with several objects, of which a good part is not valid.
  const events = many(20000, () => {
    const slots = random() < 0.1 ? undefined : many(one([2, 3]), () => one([-1, 15, 15, 7])), action = one(["grant", "used", "used", "placed", "placed", "slots", "hit", "scan"]);
    const rounds: Any[] = (slots ?? [-1, -1]).map(item => random() < 0.95 ? item === 15 ? 1 + Math.floor(random() * 5) : 0 : one([0, 1, 6, 1.5, "0", null]));
    const objects = many(one([1, 2, 2, 3, 0]), index => ({ useId: random() < 0.9 ? 6 + index : one([5, 6, 0, 2.5, null]), point: random() < 0.95 ? point(50) : one([null, { x: 1, y: 2 }, { x: 2e6, y: 0, z: 0 }]) }));
    const event: Any = { type: "item", roomId: "room", raceId: "race", action, playerId: "甲", userId: "乙", useId: 5, itemId: one([15, 17, 17, 37, 113, 113]), targets: ["乙"], startAt: 1000, etaMs: 0, until: 2000, cubeId: 3, result: "hit",
      slots, slotRounds: one([undefined, rounds, rounds, random() < 0.1 ? rounds.slice(1) : rounds, random() < 0.2 ? null : rounds]), objects: one([undefined, objects, objects, random() < 0.2 ? null : objects]), point: random() < 0.9 ? point(50) : undefined };
    if (action === "slots") delete event.itemId;
    const read = parseItemServerEvent(event) as Any;
    return { event, web: [read !== undefined, read?.slotRounds ?? null, read?.objects ?? []] };
  });
  return { vectors: vectors.vectors, equipment, sweeps, aims, hits, events, drives: many(40, drive), effects: effects(), struck: many(12, struck) };
}

/** A kart driving about among moving hazards, now and then reset, held or under the blue shield. */
function drive(): unknown {
  const places = many(12, () => point(60)), radii = many(12, () => between(1, 6)), kinds = many(12, () => one([8, 17, 25, 37])), steps: Any[] = [], web: Any[] = [];
  const matrices = places.map(() => new Float64Array(16));
  const field = createItemHazardField({ cooldownMs: 3000, hazards: places.map((at, index) => ({ id: index + 1, name: "", kind: "mine", itemIdx: kinds[index], radius: radii[index],
    clientPosition: [0, 0, 0], position: at, anchor: matrices[index], onlyItemGame: true })) } as Any, (anchor: Any) => anchor);
  let kart = point(60), now = 0, free = true, contact: Any;
  field.attach({ queueKartPairObject: (object: Any) => { contact = object; }, isKartPeer: () => true } as Any, () => kart, () => free, hit => web.push([hit.id, hit.itemIdx, now]));
  let goal = one(places);
  for (let i = 0; i < 1500; i++) {
    const far = Math.hypot(goal.x - kart.x, goal.z - kart.z);
    if (far < 2 || random() < 0.02) goal = one(places);
    const elapsed = random() < 0.05 ? 300 : 33, step = 60 * elapsed / 1000;
    now += elapsed;
    kart = random() < 0.01 ? point(60) : { x: Math.fround(kart.x + (goal.x - kart.x) / (far || 1) * step), y: Math.fround(kart.y + (goal.y - kart.y) * 0.3), z: Math.fround(kart.z + (goal.z - kart.z) / (far || 1) * step) };
    if (random() < 0.03) free = !free;
    const moved = places.map((at, index) => index % 3 ? at : { x: Math.fround(at.x + 8 * Math.sin(now / 900 + index)), y: at.y, z: at.z });
    moved.forEach((at, index) => { const client = rules.threeToClient(at); matrices[index]!.set([client.x, client.y, client.z], 12); });
    field.update(now);
    steps.push({ now, kart, free, moved: moved.filter((_, index) => index % 3 === 0) });
    contact.slot13({}, now);
  }
  return { places, radii, kinds, steps, web };
}

/** What the physics makes of an effect that began between two frames: whether the kart takes it, what is left of it, in which frame it ends. */
function effects(): unknown {
  const driver = createItemDriver() as Any, owner = driver.vehicle.itemEffects;
  driver.run(3000);
  const lasting: [string, number][] = [["spin", 2000], ["trap", 2000], ["launch", 1500], ["reverse", 3000], ["slow", 3000], ["shrink", 2000], ["barrier", 500], ["knockback", 500], ["hold", 500]];
  return many(135, index => {
    const [kind, lasts] = lasting[index % lasting.length]!, gone = Math.floor(random() * 60) + one([0, 0.5, 0.4999, 0.9999, random(), random()]), elapsedMs = random() < 0.3 ? lasts - gone / 30 : gone;
    const options = { elapsedMs, ...(kind === "trap" ? { escapeImmunityMs: 0 } : {}), ...(kind === "hold" ? { source: 7 } : {}) };
    owner.consumeEvents();
    const done = owner.apply(kind, lasts, options), left = owner.remainingMs(kind);
    let frames = 0;
    for (; owner.active.has(kind); frames++) driver.run(16);
    const end = owner.consumeEvents().find((event: Any) => event.phase === "end")?.reason ?? null;
    driver.run(496);
    return { kind, lasts, options, web: [done, left, frames, end] };
  });
}

/** A race on the real physics, which stands one frame behind it: hits of all kinds, some of them in one frame, and all that the scene is told of the own kart's effects. */
function struck(): unknown {
  const driver = createItemDriver() as Any, connection = new FakeItemConnection(), presenter = new FakePresenter(), still = { ...pose({ x: 0, y: 0, z: 0 }), linearVelocity: { x: 0, y: 0, z: 0 } };
  driver.run(3000);
  driver.vehicle.itemEffects.consumeEvents();
  connection.reply = () => new Promise(() => {});
  let now = 6000 + random(), uses = 0;
  const controller = new ItemRaceController({ playerId: "self", roster: ["self", "rival"].map(playerId => ({ playerId, name: playerId, team: null })), teamRace: false, raceId: "race", catalog: web, connection, presenter,
    physics: new Proxy(driver.vehicle, { get: (kart, key) => key === "body" ? still : typeof kart[key] === "function" ? kart[key].bind(kart) : kart[key] }), local: { racing: () => true, suspended: () => false },
    remotes: { pose: () => undefined, racing: () => true }, toLocalMs: (ms: number) => ms - SERVER_OFFSET_MS, now: () => now } as Any);
  const striking = [...web.items].filter((item: Any) => rules.physicsEffect(item.behaviour.effect) !== undefined && item.behaviour.effect !== "pull").map((item: Any) => item.idx), told: Any[] = [];
  const frames = many(4000, () => {
    now += 16;
    const news = many(random() < 0.02 ? one([1, 1, 2, 3]) : 0, () => ({ action: "used", playerId: "rival", useId: ++uses, itemId: one(striking), targets: ["self"], startAt: Math.max(0, Math.floor(now) + one([0, 0, -9, -40, -400])) + SERVER_OFFSET_MS, etaMs: 0, point: { x: 0, y: 0, z: 0 } }));
    for (const event of news) connection.emit(event);
    controller.update(now);
    driver.run(16);
    for (const [name, id, kind, ...more] of presenter.calls.splice(0) as Any[]) if (id === "self" && name === "kartEffect")
      told.push([now, name, id, kind, more[0], more[1], more[2]?.target ?? null, more[2]?.visibleToMe ?? false, more[2]?.itemId ?? 0, more[2]?.holdUseId ?? 0]);
    else if (id === "self" && name === "endKartEffect") told.push([now, name, id, kind, more[0]?.tail ?? true, more[0]?.holdUseId ?? 0, more[0]?.atMs ?? null]);
    return { now, news };
  });
  return { frames, web: told };
}
