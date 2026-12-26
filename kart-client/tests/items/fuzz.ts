// Random races for both controllers: every item, by everyone, on everyone; late, refused and double answers; resets, blue shields,
// equipment out of the real tables, frames of any length. Half of the items are of the few whose rules lean on earlier uses.
import { readFileSync } from "node:fs";
import { createItemPassiveTable, PASSIVE_SLOTS } from "@web/item/item-passives";
import { controllerFixture, settle } from "./recorder";
import test from "./shim";

type Any = any;
const real = JSON.parse(readFileSync(process.argv[3]!, "utf8")), races = Number(process.argv[4] ?? 10), first = Number(process.argv[5] ?? 1);
const ITEMS: number[] = real.items.map((item: Any) => item.idx), ALL = ["self", "mate", "rival", "other"], HAZARDS = [8, 17, 25, 37],
  // The launcher of five, rows of mines and barricades, holds and locks, UFO and EMP, shields, bubbles with rules of their own, magnets.
  OFTEN = [15, 15, 17, 37, 113, 113, 104, 110, 111, 137, 137, 3, 12, 10, 21, 36, 24, 27, 47, 119, 120, 9, 19, 5, 103];

for (let number = first; number < first + races; number++) test(`random race ${number}`, async () => {
  let seed = number * 7919;
  const random = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
  const chance = (p: number) => random() < p, one = <T>(from: readonly T[]) => from[Math.floor(random() * from.length)]!;
  const between = (a: number, b: number) => Math.fround(a + (b - a) * random()), whole = (a: number, b: number) => Math.floor(between(a, b));
  const worn = () => Object.fromEntries(Object.entries(PASSIVE_SLOTS).map(([tag, slot]) => [slot, chance(0.5) ? Number(one(Object.keys(real.passives[tag] ?? { 0: 0 }))) : 0]));
  const passives = createItemPassiveTable({ name: "itemtable", attributes: [], children: Object.entries(real.passives).flatMap(([name, rows]: Any) =>
    Object.entries(rows).map(([id, row]: Any) => ({ name, attributes: Object.entries({ id, ...row }).map(([key, value]) => ({ name: key, value: String(value) })), children: [] }))) } as Any);
  const capacity = one([2, 3]);
  const f = controllerFixture({ teamRace: chance(0.5), capacity, raceId: `race-${number}`, trackId: one(["ice_I01", "village_R01"]), passives, itemIds: Object.fromEntries(ALL.map(id => [id, worn()])),
    presenter: true, ...(chance(0.5) ? { changers: { slot: one([-1, 0, 2, 5]), item: one([-1, 0, 2, 5]), itemArmed: true } } : {}) });
  const { controller, state, poses, connection } = f, effects = f.physics.itemEffects, body = f.physics.body;
  let now = 0, uses = 0, heading = 0;
  const server = () => now + 1000, client = (at: Any) => ({ x: at.x + random() / 1000, y: -at.z + random() / 1000, z: at.y });   // threeToClient; what the service tells is no float
  const item = () => one(chance(0.5) ? OFTEN : ITEMS);
  let slots: number[] = Array(capacity).fill(-1), rounds: number[] = Array(capacity).fill(0), changers = { slot: 3, item: 3, itemArmed: true };
  const known: Any[] = [], due: { at: number; go: () => void }[] = [];
  let later: { at: number; go: () => void }[] = [];
  const near = () => ({ x: Math.fround(body.position.x + body.forward.x * between(-10, 70) + between(-9, 9)), y: body.position.y, z: Math.fround(body.position.z + body.forward.z * between(-10, 70) + between(-9, 9)) });
  const use = (playerId: string, itemId: number, more: Any = {}) => {
    const event = { action: "used", playerId, useId: ++uses, itemId, targets: [], startAt: Math.max(0, server() + whole(-300, 100)), etaMs: chance(0.7) ? whole(0, 2500) : 0, ...(chance(0.1) ? { count: 2 } : {}), ...more };
    known.push(event);
    if (event.point && chance(0.9)) Object.assign(event, row(event, itemId === 17 ? 2 : itemId === 37 ? 1 : 0));
    return event;
  };

  /** The other things of one use, each with a number of its own, by which it is hit later. */
  const row = (event: Any, count: number) => count ? { objects: Array.from({ length: count }, () => {
    const object = { useId: ++uses, point: client(near()) };
    known.push({ ...event, useId: object.useId });
    return object;
  }) } : {};
  const place = (event: Any) => ({ ...event, ...(event.itemId === 113 && chance(0.9) ? row(event, 2) : {}) });
  const fill = (index: number, itemId: number) => { slots[index] = itemId; rounds[index] = itemId === 15 ? 5 : 0; };

  connection.reply = ({ action, fields }: Any) => {
    const answer = (() => {
      if (chance(0.12)) return new Error(one(["ITEM_LOCKED", "ITEM_NOT_HELD", "Request timeout", "INVALID_USE", "RATE_LIMITED"]));
      const said = { type: "item", slots: undefined as Any, changers: undefined as Any };
      const now_ = () => ({ slots: [...slots], ...(chance(0.8) ? { slotRounds: [...rounds] } : {}), ...(chance(0.8) ? { changers: { ...changers } } : {}) });
      switch (action) {
        case "cube": {
          const free = slots.indexOf(-1);
          if (free < 0 || chance(0.05)) return { type: "item", action: "grant", cubeId: fields.cubeId, itemId: null, reason: one(["full", "abusing"]), ...now_() };
          fill(free, item());
          changers = { ...changers, itemArmed: true };
          return { type: "item", action: "grant", cubeId: fields.cubeId, itemId: slots[free], ...now_() };
        }
        case "use":
          if (slots[0] !== fields.itemId) return new Error("ITEM_NOT_HELD");
          if (rounds[0]! > 1) rounds[0]!--;
          else [slots, rounds] = [[...slots.slice(1), -1], [...rounds.slice(1), 0]];
          return { type: "item", ...use("self", fields.itemId, { startAt: server(), targets: fields.targetId ? [fields.targetId] : ALL.filter(() => chance(0.4)), ...(fields.point ? { point: fields.point } : {}) }), ...now_() };
        case "swap": slots = [slots[1]!, slots[0]!, ...slots.slice(2)]; rounds = [rounds[1]!, rounds[0]!, ...rounds.slice(2)]; if (changers.slot > 0) changers = { ...changers, slot: changers.slot - 1 }; return { type: "item", action: "slots", ...now_() };
        case "change": fill(0, item()); changers = { slot: changers.slot, item: Math.max(0, changers.item - 1), itemArmed: false }; return { type: "item", action: "slots", ...now_() };
        case "hit": return { type: "item", action: "hit", playerId: "self", userId: fields.useId ? "rival" : null, ...fields, ...(chance(0.4) ? { removed: true } : {}) };
        case "place": return { type: "item", ...place({ action: "placed", playerId: "self", useId: fields.useId, itemId: known.find(use => use.useId === fields.useId).itemId, point: fields.point }) };
        case "slots": return { type: "item", action: "slots", ...now_() };
        default: return { type: "item", action: "escaped", playerId: "self", ...fields };
      }
    })();
    const at = Math.max(due.at(-1)?.at ?? 0, now + (chance(0.2) ? 0 : whole(20, 400)));
    return new Promise((resolve, reject) => due.push({ at, go: () => answer instanceof Error ? reject(answer) : resolve(answer) }));
  };

  // The kart's physics: what was applied starts, runs out or is escaped from.
  let seen = 0;
  const physics = () => {
    const clock = effects.clockMs = now - 16;   // where the last frame left it
    for (const { kind, durationMs, options } of effects.applied.slice(seen)) {
      const running = effects.effects.get(kind);
      if (running && ["reverse", "slow", "shrink", "hold"].includes(kind)) { running.endMs = Math.max(running.endMs, clock + durationMs); continue; }
      if (running) effects.events.push({ kind, phase: "end", atMs: clock, reason: "replaced" });
      effects.effects.set(kind, { startMs: clock - Math.trunc(Number(options.elapsedMs ?? 0)), endMs: clock - Math.trunc(Number(options.elapsedMs ?? 0)) + durationMs });
      effects.events.push({ kind, phase: "start", atMs: clock });
    }
    seen = effects.applied.length;
    for (const [kind, { endMs }] of [...effects.effects]) {
      const escaped = ["trap", "reverse", "hold"].includes(kind) && chance(0.03);
      if (effects.active.has(kind) && clock < endMs && !escaped) continue;
      const reason = !effects.active.has(kind) ? "cleared" : escaped ? "escaped" : kind === "pull" ? "arrived" : "expired";
      effects.effects.delete(kind); effects.active.delete(kind); effects.sources.delete(kind);
      effects.events.push({ kind, phase: "end", atMs: clock, reason });
      if (kind === "trap") effects.escapeShieldRemainingMs = one([0, 1000, 2000]);
    }
    effects.escapeShieldRemainingMs = Math.max(0, effects.escapeShieldRemainingMs - 60);
    effects.immune = effects.escapeShieldRemainingMs > 0 || effects.effects.has("trap");
    effects.canUseItem = !["trap", "launch", "hold"].some(kind => effects.effects.has(kind));
    effects.refuse.clear();
    if (chance(0.1)) effects.refuse.add(one(["spin", "launch", "barrier", "trap", "pull", "slow"]));
    if (chance(0.3)) effects.directionPresses.push({ direction: (chance(0.8) && controller.talisman?.sequence[controller.talisman.progress]) || one(["left", "right", "up", "down"]), atMs: now });
  };

  let down = false;
  for (let tick = 0; tick < 420; tick++) {
    now += chance(0.03) ? whole(300, 900) : whole(20, 110);
    if (due.length && due[0]!.at <= now) {   // answers come between the frames
      state.now = now;
      while (due.length && due[0]!.at <= now) due.shift()!.go();
      await settle();
    }
    heading += between(-0.2, 0.2);
    const forward = { x: Math.fround(Math.sin(heading)), y: 0, z: Math.fround(Math.cos(heading)) }, across = { x: forward.z, y: 0, z: -forward.x }, jump = chance(0.01);
    Object.assign(body.forward, forward);
    Object.assign(body.linearVelocity, { x: forward.x * 40, y: 0, z: forward.z * 40 });
    Object.assign(body.position, { x: Math.fround(body.position.x + (jump ? 150 : forward.x * 2.5)), y: 0, z: Math.fround(body.position.z + forward.z * 2.5) });
    for (const id of ALL.slice(1)) {
      if (chance(0.01)) { poses.delete(id); continue; }
      if (!poses.has(id) && !chance(0.1)) continue;
      const before = poses.get(id)?.position ?? near();
      poses.set(id, { position: { x: Math.fround(before.x + forward.x * 2.5 + between(-0.5, 0.5)), y: 0, z: Math.fround(before.z + forward.z * 2.5 + between(-0.5, 0.5)) }, forward: { ...forward }, right: { x: 1, y: 0, z: 0 }, up: { x: 0, y: 1, z: 0 } });
    }
    state.now = now;
    state.racing = tick > 5 && tick < 390;
    if (chance(0.02)) state.suspended = !state.suspended;
    else if (state.suspended && chance(0.2)) state.suspended = false;
    state.route = near();
    controller.options.local.routeAxisAhead = chance(0.8) ? () => across : () => undefined;
    physics();

    // the service
    const player = one(ALL.slice(1)), before = one(known.length ? known.slice(-12) : [undefined]);
    if (chance(0.09)) {
      const itemId = item();
      connection.emit(use(player, itemId, { targets: ALL.filter(id => id !== player && chance(0.5)), ...(chance(0.5) ? { point: client(near()) } : {}) }));
    }
    // One kart held twice, and let out of a talisman; a UFO that an EMP blows away, whose news come before or after that.
    const after = (wait: number, event: Any) => later.push({ at: now + wait, go: () => connection.emit(event) }), victim = one(ALL.slice(1).filter(id => id !== player));
    if (chance(0.015)) for (const itemId of [137, one([111, 104, 137])]) {
      const held = use(player, itemId, { targets: ALL.filter(id => id !== player), startAt: server(), etaMs: whole(100, 700), count: undefined });
      connection.emit(held);
      after(whole(800, 2300), { action: "hit", playerId: victim, useId: held.useId, itemId, userId: player, result: "hit" });
      if (itemId === 137) after(whole(1500, 4500), { action: "escaped", playerId: victim, useId: held.useId, itemId });
    }
    if (chance(0.015)) {
      const ufo = use("rival", 3, { targets: ["self", "mate"], startAt: server(), etaMs: whole(100, 700), count: undefined });
      connection.emit(ufo);
      connection.emit(use("other", 12, { targets: ["self", "mate"], startAt: server() + whole(300, 1800) }));
      after(whole(500, 2500), { action: "hit", playerId: "mate", useId: ufo.useId, itemId: 3, userId: "rival", result: "hit" });
    }
    for (const news of later.filter(news => news.at <= now)) news.go();
    later = later.filter(news => news.at > now);
    if (before && chance(0.05)) connection.emit(place({ action: "placed", playerId: before.playerId, useId: before.useId, itemId: before.itemId, point: client(near()) }));
    if (before && chance(0.08)) {
      const blocked = chance(0.3);
      connection.emit({ action: "hit", playerId: one(ALL.slice(1)), useId: before.useId, itemId: before.itemId, userId: before.playerId, result: blocked ? "blocked" : "hit",
        ...(blocked ? { by: one(["shield", "angel", "emp", "escape", "kart", "pet", "eat"]) } : chance(0.3) ? { variant: one(["small", "headband", "bonus", "quick", "balloon"]) } : {}),
        ...(chance(0.2) ? { shot: one([0, 1]) } : {}), ...(chance(0.2) ? { removed: true } : {}) });
    }
    if (chance(0.02)) connection.emit({ action: "hit", playerId: one(ALL.slice(1)), useId: 0, hazardId: whole(1, 30), itemId: one(HAZARDS), userId: null, result: "hit" });
    if (before && chance(0.04)) connection.emit({ action: "escaped", playerId: one(ALL.slice(1)), useId: before.useId, itemId: before.itemId });
    if (chance(0.01)) connection.emit({ action: "escaped", playerId: one(ALL.slice(1)), useId: 0, hazardId: whole(1, 30), itemId: 37 });
    if (chance(0.01)) connection.emit({ action: "scan", playerId: player, slots: [one(ITEMS), -1], until: server() + 8000 });
    if (chance(0.01)) connection.emit({ action: "lucci", playerId: "self", amount: whole(1, 200), reason: one(["itemCube", "ufo", "mine"]) });
    if (chance(0.02)) { const free = slots.indexOf(-1), itemId = item(); if (free >= 0) { fill(free, itemId); connection.emit({ action: "slots", slots: [...slots], slotRounds: [...rounds], reason: one(["gain", "start"]), itemId }); } }

    if (chance(0.01)) { slots = slots.map(() => one([5, 103])); rounds = slots.map(() => 0); connection.emit({ action: "slots", slots: [...slots], slotRounds: [...rounds], reason: "gain", itemId: slots[0] }); }   // one magnet after the other

    // the player
    if (chance(0.12)) controller.cube(whole(1, 90));
    if (chance(0.02) && !effects.immune && !state.suspended) controller.hazard({ id: whole(1, 30), itemIdx: one(HAZARDS), ...(chance(0.7) ? { position: near() } : {}) });
    if (!down && chance(0.25)) controller.handleCommand({ kind: "use", phase: "press" }, now), down = true;
    else if (down && chance(0.12)) controller.handleCommand({ kind: "use", phase: chance(0.1) ? "cancel" : "release" }, now), down = false;
    if (chance(0.03)) controller.handleCommand({ kind: "swap" }, now);
    if (chance(0.03)) controller.handleCommand({ kind: "change" }, now);
    controller.update(now);
    if (chance(0.3)) controller.hudState(now);
  }
});
