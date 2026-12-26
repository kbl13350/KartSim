// Stands in for item-race-test-support.ts in the web's controller tests: the same fakes, but everything that goes into
// the controller and everything it does is written down, for Replay.cs to play to the C# port.
import * as real from "@real/item-race-test-support";
import { animalBoosterIcon, PASSIVE_SLOTS } from "@web/item/item-passives";
import { running } from "./shim";

export * from "@real/item-race-test-support";
export const traces: Trace[] = [];
interface Step { call: string; args?: unknown; world: unknown; out: unknown[]; state?: unknown }
interface Trace { test: string; options: unknown; steps: Step[]; close(): void }
type Any = any;

const plain = (value: Any): Any => value === undefined ? undefined : JSON.parse(JSON.stringify(value,
  (_, v) => typeof v === "number" && !Number.isFinite(v) ? String(v) : v));
/** What a map holds; its order means nothing. */
const sorted = (rows: Any[]) => rows.sort((a, b) => String(a[0] ?? a) < String(b[0] ?? b) ? -1 : 1);
const turn = () => new Promise(resolve => setImmediate(resolve));
/** The replies are handed over one by one here, so settling takes real turns of the event loop. */
export async function settle(): Promise<void> { for (let i = 0; i < 12; i++) await turn(); }
export async function finish(): Promise<void> { await settle(); for (const trace of traces) trace.close(); }

export function controllerFixture(options: Any = {}): Any {
  const f = real.controllerFixture(options) as Any, controller = f.controller, effects = f.physics.itemEffects;
  const abilities: Any = {}, animals: Any = {};
  for (const worn of Object.values(options.itemIds ?? {}) as Any[]) {
    for (const [tag, slot] of Object.entries(PASSIVE_SLOTS)) {
      const row = options.passives?.attributes(tag, worn[slot]);
      if (row) (abilities[tag] ??= {})[worn[slot]] = row;
    }
    const icon = animalBoosterIcon(options.animalBoosters, worn["3"]);
    if (icon !== undefined) animals[worn["3"]] = icon;
  }
  let changerSounds = 0, open = true, asked = 0, inside = 0, pullTarget: (() => unknown) | undefined, pulledTo: unknown, pulling = false;
  let tail: Promise<unknown> = Promise.resolve();
  const trace: Trace = { test: running, steps: [], close() { if (open && trace.steps.length) trace.steps.at(-1)!.state = digest(); open = false; },
    options: { now: f.state.now, teamRace: options.teamRace ?? false, capacity: f.physics.itemSlotCapacity, raceId: options.raceId ?? "race", trackId: options.trackId ?? "",
      itemIds: options.itemIds ?? {}, changers: options.changers ?? null, scene: options.presenter !== false, abilities, animals } };
  traces.push(trace);
  const out = (...entry: unknown[]) => { if (open) trace.steps.at(-1)?.out.push(plain(entry)); };

  const world = () => {
    const { local } = controller.options, ask = (where: () => unknown) => { try { return where() ?? null; } catch { return null; } };
    const route = Object.fromEntries([70, 211].map(ahead => [ahead, ask(() => local.routePointAhead?.(ahead))])), axis = ask(() => local.routeAxisAhead?.(70));
    return plain({ body: f.physics.body, poses: Object.fromEntries(f.poses), racing: f.state.racing, suspended: f.state.suspended, now: f.state.now, route, axis,
      immune: effects.immune, canUse: effects.canUseItem, blue: effects.escapeShieldRemainingMs, clock: effects.clockMs, effects: Object.fromEntries(effects.effects),
      refuse: [...effects.refuse], events: effects.events, presses: effects.directionPresses, active: [...effects.active],
      sources: Object.fromEntries([...effects.sources].map(([kind, set]: Any) => [kind, [...set]])) });
  };
  const digest = () => plain({
    slots: controller.slots.slots, rounds: controller.slots.projected().rounds, slotCards: controller.changers.slotCards, itemCards: controller.changers.itemCards, changerSounds,
    started: controller.started, ended: controller.ended, shield: controller.shieldUntil, ufo: controller.localUfoSlowUntil, ufoFrom: controller.localUfoSlowFrom, angel: controller.angelUntil,
    shields: controller.shields.map((w: Any) => [w.playerId, w.kind, w.itemId, w.from, w.until]), swept: controller.areaSweep ? [controller.areaSweep.position, controller.areaSweep.atMs] : null,
    trapped: controller.localTrap ? [controller.localTrap.useId, controller.localTrap.hazardId ?? -1, controller.localTrap.lock ? controller.localTrap.lock.shownFrom : null] : null,
    aim: controller.aim ? [controller.aim.itemId, controller.aim.phase, controller.aim.targetId ?? null, controller.aim.targetId ? controller.aim.trackSince : null, controller.aim.lostAt ?? null] : null,
    uses: sorted([...controller.uses.keys()]),
    incoming: [...controller.incoming.values()].map((h: Any) => [h.useId, h.shot ?? -1, h.effectAt, h.warning ?? null, h.warnOnly ?? false]),
    areas: [...controller.areas.values()].map((a: Any) => [a.useId, a.activeFrom, a.activeUntil, a.radius, a.point ?? null, a.burst ?? false, a.lateCheck ?? false, a.ownerGraceUntil ?? null, !!a.wall]),
    arounds: [...controller.proximity.values()].map((p: Any) => [p.useId, p.from, p.until, p.radius, p.once, p.field ?? false]),
    bombs: [...controller.bombs.values()].map((b: Any) => [b.explodeAt, b.useId ?? null]), timed: controller.timed.map((t: Any) => t.at),
    bubbles: sorted([...controller.remoteTraps].map(([id, t]: Any) => [id, t.useId, t.untilMs, t.escapeShieldMs])), holds: sorted([...controller.remoteHolds].map(([id, t]: Any) => [id, t.playerId, t.untilMs, t.escapeMs])),
    ufos: sorted([...controller.remoteUfoSlows].map(([id, w]: Any) => [id, w.from, w.until])), pulses: sorted([...controller.remoteEmpAt]), hidden: sorted([...controller.invisible].map(([id, w]: Any) => [id, w.from, w.until])),
    locks: controller.lockWindows.map((w: Any) => [w.from, w.until, w.shownFrom ?? w.from]), clouds: controller.cloudWindows.map((w: Any) => [w.from, w.until, w.variant]),
    covers: controller.overlays.map((w: Any) => [w.kind, w.from, w.until]),
    seals: controller.talisman ? [controller.talisman.useId, controller.talisman.sequence, controller.talisman.progress, controller.talisman.untilMs] : null,
    scans: [...controller.scans].map(([id, s]: Any) => [id, s.slots, s.from, s.until]), pullTarget: pulling ? pulledTo ?? null : null,
  });
  const step = (call: string, args?: unknown) => {
    if (!open) return;
    if (trace.steps.length) trace.steps.at(-1)!.state = digest();
    // As the physics leaves it (orientation-integration.ts); the tests set any number.
    const { position } = f.physics.body;
    for (const axis of ["x", "y", "z"]) position[axis] = Math.fround(position[axis]);
    trace.steps.push({ call, args: plain(args), world: world(), out: [] });
    pulling = effects.active.has("pull");
  };
  if (options.changers) step("cards", options.changers);

  for (const name of ["handleCommand", "cube", "hazard", "update", "present", "hudState", "reset", "dispose"]) {
    const original = controller[name].bind(controller);
    controller[name] = (...args: Any[]) => {
      inside++;
      step(name, name === "present" ? [{ nowMs: args[0].nowMs, camera: args[0].camera ?? null }] : args);
      const had = controller.slotChangerPending;
      controller.slotChangerPending = false;
      const result = original(...args);
      inside--;
      if (name === "update") pulledTo = pullTarget?.();
      if (controller.slotChangerPending) changerSounds++;
      else controller.slotChangerPending = had;
      if (name === "hudState") out("hud", hud(result));
      return result;
    };
  }
  const listener = f.connection.listener;
  f.connection.listener = (event: Any) => { step("emit", event); inside++; listener(event); inside--; };
  // Two things that tests set themselves.
  const hide = controller.invisible.set.bind(controller.invisible);
  controller.invisible.set = (id: string, window: Any) => { if (!inside) step("hide", [id, window.from, window.until]); return hide(id, window); };
  let screen: unknown;
  Object.defineProperty(controller, "aimScreen", { get: () => screen, set: at => { if (!inside && at) step("aimScreen", [at.x / 1600, 1 - at.y / 900]); screen = at; } });

  /** An object whose method calls are written down before they happen; methods the test replaces later too. */
  const watched = (target: Any, watch: Record<string, (args: Any[], call: () => Any) => Any>) => new Proxy(target, {
    get: (_, key: string) => {
      const value = target[key];
      return typeof value !== "function" ? value : watch[key] ? (...args: Any[]) => watch[key]!(args, () => value.apply(target, args)) : value.bind(target);
    },
    set: (_, key: string, value) => { target[key] = value; return true; },
  });
  const o = controller.options;
  if (o.presenter) {
    const say = (name: string, shape: (args: Any[]) => unknown[]) => [name, (args: Any[], call: () => Any) => { out(name, ...shape(args)); return call(); }];
    o.presenter = watched(o.presenter, Object.fromEntries([
      say("used", ([e]) => [e.useId, e.itemId, e.userId, e.targets, e.startMs, e.etaMs, e.count ?? 1, e.point ?? null, e.extraObject ?? false, e.facing ?? null]),
      say("placed", ([e]) => [e.useId, e.itemId, e.userId, e.point, e.startMs, e.facing ?? null]),
      say("hit", ([e]) => [e.useId, e.itemId, e.shot ?? -1, e.victimId, e.userId ?? (e.useId > 0 ? "rival" : null), e.by ?? null, e.variant ?? null, e.result, e.atMs, e.position ?? null]),
      say("removed", args => args),
      say("kartEffect", ([id, kind, start, lasts, more]) => [id, kind, start, lasts, more?.target ?? null, more?.visibleToMe ?? false, more?.itemId ?? 0, more?.holdUseId ?? 0]),
      say("endKartEffect", ([id, kind, more]) => [id, kind, more?.tail ?? true, more?.holdUseId ?? 0, more?.atMs ?? null]),
      say("sound", ([item, stem, more]) => [item, stem, more?.position ?? null, more?.key ?? null, more?.loop ?? false]),
      say("stopSound", args => args), say("startItemFlash", args => args), say("update", ([frame]) => [frame.nowMs]),
    ] as Any));
  }
  const effectsSeen = watched(effects, {
    apply: ([kind, ms, more = {}], call) => {
      const done = call(), { target, ...rest } = more;
      if (kind === "pull" && done) pulledTo = (pullTarget = target)?.(), pulling = true;
      out("apply", kind, ms, rest, target?.() ?? null, done);
      return done;
    },
    end: ([kind], call) => { const done = call(); if (done) out("end", kind); pulling = effects.active.has("pull"); return done; },
    escapeHold: ([ms, useId], call) => { out("escapeHold", ms, useId); return call(); },
  });
  o.physics = new Proxy(watched(f.physics, {
    setItemSlots: ([slots], call) => { out("slots", slots); return call(); },
    startItemBooster: ([kind, more], call) => { out("boost", kind, more?.durationMs ?? null); return call(); },
    cancelItemBooster: (_, call) => { out("unboost"); return call(); },
  }), { get: (target, key) => key === "itemEffects" ? effectsSeen : target[key as never] });
  o.connection = watched(o.connection, {
    sendItem: ([action, fields = {}], call) => {
      const number = asked++;
      out("send", action, fields);
      let answer: Promise<unknown>;
      try { answer = Promise.resolve(call()); } catch (error) { answer = Promise.reject(error); }
      return new Promise((resolve, reject) => {
        const hand = (args: unknown, go: () => void) => { tail = tail.then(async () => { step("reply", args); go(); await turn(); }); };
        answer.then(value => hand({ number, value }, () => resolve(value)), error => hand({ number, error: error.message }, () => reject(error)));
      });
    },
  });
  return f;
}

function hud(state: Any): unknown {
  const cards = (value: Any) => value === "infinite" ? -1 : value;
  return { slots: state.slots, rounds: state.slotRounds ?? null, slotIcons: state.slotIcons?.map((icon: Any) => icon ?? null) ?? null, lock: state.lock?.remainingMs ?? null, bomb: state.timeBomb?.remainingMs ?? null,
    cards: [cards(state.changers.slot), cards(state.changers.item), state.changers.slotUsable, state.changers.itemUsable], reorder: state.reorderProgress ?? null,
    aim: state.aim ? [state.aim.phase, state.aim.x, state.aim.y, state.aim.progress ?? 0] : null, warning: state.warning ?? null,
    cloud: state.cloud ? [state.cloud.opacity, state.cloud.variant ?? 0] : null, overlay: state.overlay ? [state.overlay.kind, state.overlay.untilMs, state.overlay.opacity] : null,
    abuse: state.abuseUntil ?? null, flash: state.startItemFlash ?? null, lucci: state.lucci ? [state.lucci.amount, state.lucci.atMs] : null, tutorial: state.tutorial ?? null,
    talisman: state.talisman ? [state.talisman.keys, state.talisman.done, state.talisman.failedAtMs ?? null] : null, card: state.infoCard?.itemIdx ?? null,
    notices: state.notices.map((n: Any) => [n.kind === "good", n.itemIdx, n.text, n.at]),
    log: state.log.map((l: Any) => [l.attacker, l.victim, l.itemIdx, { solo: 0, red: 1, blue: 2 }[l.team as "solo"], l.failed, l.at]),
    scan: (state.scan ?? []).map((s: Any) => [s.playerId, s.slots]) };
}
