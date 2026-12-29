// The JS engine's side of the multiplayer parity check: runs a whole race of several karts with the web client's OWN
// code (ActiveRaceCoordinator, updateRaceSession, LocalRaceController, RemoteFleet with its motion packets, the item
// effects) and writes, for every kart, what came into its physics (a script) and every value after every tick (a trace).
// tests/multi/trace_multi.cpp runs the script through the plugin's C interface and writes the same trace;
// tests/multi/compare.py names the first value that differs. tests/multi/run.py does all of it.
//   node trace-multi.mjs <scenario.json> <out folder>
// Only these parts are not the web's: the driver, the service (start, team gauge, finish), the network's delay, the
// clock of the moving obstacles (see src/multi.cpp schedule) and the drawing, of which the kart animation remains.
// Bundled by tests/multi/run.py, which also makes four constants of generated/world.js and a class of library.js visible.
// tests/tracks/run.py bundles it over the newest web client; head-env.ts then stands for kartenv.ts and does the rest.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { KartEnv } from "./kartenv";
import { loadRailRegistry } from "./rail-config";
import { START_OBSTACLE_PHASE_MS } from "./src/timeattack/lifecycle.ts";
import { NormalRaceCoordinator } from "./src/vehicle/normal-race-coordinator.ts";
import { DrivingInputAccumulator, DrivingAction as A } from "./src/input/driving-input.ts";
import { AutoForwardAssist } from "./src/input/auto-forward.ts";
import { ActiveRaceCoordinator } from "./src/multiplayer/active-race-coordinator.ts";
import { LocalRaceController } from "./src/multiplayer/local-race-controller.ts";
import { presentRaceSession, updateRaceSession } from "./src/multiplayer/race-session-update.ts";
import { captureOutgoingMotion } from "./src/multiplayer/outgoing-race-motion.ts";
import { GameMotionDecoder, GameMotionEncoder } from "./src/multiplayer/payload.ts";
import { itemRaceVehicleSpec } from "./src/physics/item-race-tuning.ts";
import { bundledVehicleSpecCatalog } from "./src/physics/bundled";
import { VehicleItemEffects, ITEM_EFFECT_KINDS } from "./src/driving/item-effects.ts";

const root: any = globalThis;
root.document ??= { createElement: () => ({ relList: { supports: () => true }, style: {}, getContext: () => null }), addEventListener() {} };
root.window ??= root;
const world: any = await import("./src/generated/world.js");
const library: any = await import("./src/generated/library.js");

interface Player { kart: number; team?: 1 | 2; slot?: number; style?: string; clockOffset?: number; petId?: number; hazards?: boolean }
/** The room's game. Without one: "ordinary", or "item" with `items`. Only over the newest web client. */
type Kind = "grip" | "shadow" | "giant" | "roadblock" | "brawl" | "brave" | "flagIndi" | "flagTeam" | "deathmatch" | "city";
interface Scenario {
  kind?: Kind; /** ms after GO at which the service ends the race. */ endAfter?: number;
  /** A deathmatch: the height of a fall below the lowest start, and how often the service takes a racer out without one. */
  fallBelow?: number; downEvery?: number;
  name: string; track: string; laps: number; ticks: number; seed: number; players: Player[];
  items?: boolean; team?: boolean; speed?: number; adjustCollision?: boolean; latency?: [number, number]; loss?: number;
  /** ms after the first tick at which the race starts. */
  startAfter?: number; startPresses?: boolean;
  /** How item effects come: "each" one after the other, "mixed" at random and overlapping. */
  effects?: "each" | "mixed"; resetEvery?: number; crushEvery?: number; /** Longer pauses between random effects. */ calm?: number; cancelEvery?: number; finishWindow?: number;
}
const scenario: Scenario = JSON.parse(readFileSync(process.argv[2]!, "utf8"));
const outFolder = process.argv[3]!;
mkdirSync(outFolder, { recursive: true });
const kind = scenario.kind, flag = kind === "flagIndi" || kind === "flagTeam";
const items = !!scenario.items, team = !!scenario.team, speed = scenario.speed ?? 7;

function random(seed: number): () => number {
  let state = Math.imul(seed, 2654435761) >>> 0;
  return () => {
    state = (state + 0x6D2B79F5) >>> 0;
    let t = state; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ---- numbers as bits
const cell = new Float64Array(1), bits = new BigUint64Array(cell.buffer);
const hex = (value: number | boolean): string => { cell[0] = Number(value); return bits[0]!.toString(16); };
const f32 = Math.fround;
let notFloat = 0;
const single = (value: number, what: string): string => {
  if (!Object.is(f32(value), value) && notFloat++ < 5) console.error(`NOTE ${what} = ${value} is no float32: the C interface rounds it`);
  return hex(value);
};

// ---- the race's fixed data
const trackId = scenario.track.replace(/^.*[\\/]/, "").replace(/-track\.1s$/i, "");
const railConfig = await loadRailRegistry(scenario.track);
const remotes = JSON.parse(readFileSync(new URL("./kart-remotes.json", import.meta.url), "utf8")).karts;
const ids = scenario.players.map((_, index) => `player-${index}`);
const slotOf = (index: number) => scenario.players[index]!.slot ?? index;
const raceId = `00000000-0000-4000-8000-${String(scenario.seed).padStart(12, "0")}`, roomId = "room-1";
const channelName = kind === "flagTeam" ? "flagTeam" : kind === "flagIndi" ? "RotationMode" : items ? (team ? "itemTeamCombine" : "itemIndiCombine") : team ? "speedTeamCombine" : "speedIndiCombine";
const itemRules = items ? { ruleset: "web-item-v1", table: team ? "team" : "indi" } : undefined;
const gameplay = kind && kind !== "city" ? { gameplay: kind } : items ? { gameplay: "item" } : {};
/** library.js vI of the game: alone, in teams. */
const GAME_TYPES: Record<Kind, [number, number]> = { grip: [48, 49], shadow: [38, 39], giant: [32, 32], roadblock: [55, 55], brawl: [101, 101], brave: [31, 31], flagIndi: [8, 8], flagTeam: [7, 7], deathmatch: [58, 58], city: [1, 3] };
const gameType = kind ? GAME_TYPES[kind][team ? 1 : 0] : items ? (team ? 7 : 8) : team ? 3 : 1;
const roster = scenario.players.map((player, index) => ({ playerId: ids[index]!, name: `p${index}`, slot: slotOf(index),
  team: team ? player.team ?? ((index % 2) + 1) : null, equipment: { itemIds: Array.from({ length: 80 }, () => 0) } }));
const race: any = { raceId, trackId, channelName, ...gameplay, roster, item: itemRules, loadedIds: ids, finishes: [],
  startSlots: Object.fromEntries(ids.map((id, index) => [id, slotOf(index)])) };
const room: any = { roomId, channelName, ...gameplay, phase: "racing", trackId, race,
  members: roster.map(entry => ({ playerId: entry.playerId, slot: entry.slot })) };

const point = (x: number, y: number, z: number) => ({ x, y, z });
if (kind === "giant") race.giant = { ruleset: "p948-giant-p3553-web-v1" };
if (kind === "roadblock") race.roadblock = { ruleset: "web-roadblock-v1", runnerId: ids[0], limitMs: 180_000, noRunnerManualReset: true };
if (kind === "brawl") race.brawl = { ruleset: "web-brawl-v1", aiIds: [] };
if (kind === "brave") race.brave = { ruleset: "web-brave-v1", forwardTeam: 1 };
const envs = scenario.players.map(player => new KartEnv({ track: scenario.track, trackId, param: "", laps: scenario.laps,
  kartItemId: player.kart, booster: team, speedGrade: speed, version: "国服", railConfig }) as any);
// A track the web itself does not load for a race of several.
try { for (const env of envs) await env.ready; } catch (error) { console.log(`REFUSED ${(error as Error).message}`); throw error; }
const life = () => ({ lifeSeq: 0, alive: true, protectedUntil: 0, respawnAt: null as number | null, kills: 0, deaths: 0 });
if (flag) {
  // Any eight places will do; the services have their own (server-go/internal/game/lobby/flag-arenas.json).
  const { start } = envs[0].world.data;
  race.flag = { ruleset: "web-flag-v1", gameType, spawns: Array.from({ length: 8 }, (_, i) => ({ position: point(f32(start.position.x + i % 4 * 3), f32(start.position.y + 0.3), f32(start.position.z + (i >> 2) * 4)),
    forward: point(Math.sin(i * 0.7), 0, Math.cos(i * 0.7)) })), goals: [point(0, 0, 0), point(9, 0, 9)], center: point(4, 0, 4), position: point(4, 0, 4),
    players: Object.fromEntries(ids.map(id => [id, { heldMs: 0, captures: 0, steals: 0 }])), holder: "", since: 0, readyAt: 0, dropAt: 0, sequence: 0, scores: [0, 0], overtime: false };
}
if (kind === "deathmatch" && scenario.fallBelow != null)
  envs[0].deathmatch.fallY = f32(Math.min(...envs[0].deathmatch.spawns.map((at: any) => at.position.y)) - scenario.fallBelow);
const chance = random(scenario.seed * 13 + 1);
if (kind === "deathmatch") race.deathmatch = { ...envs[0].deathmatch, players: Object.fromEntries(ids.map((id, index) => [id, { ...life(), spawnSlot: slotOf(index) }])) };
const participants = scenario.players.map((player, index) => {
  const env = envs[index], profile = env.profile;
  const spec: any = bundledVehicleSpecCatalog().createVehicleParameters({ itemId: player.kart, systemKey: profile.systemKey },
    speed, profile.body, "国服").spec;
  let physicsParams = env.vehicleArgs[0];
  if (items) {
    const tuned: any = itemRaceVehicleSpec(spec, { kind: "item" }, profile.body, player.petId);
    physicsParams = { ...physicsParams, boostAccelFactorOnlyItem: tuned.boostAccelFactorOnlyItem, itemBoosterTime: tuned.itemBoosterTime };
  }
  const remote = remotes[String(player.kart)];
  return { playerId: ids[index]!, slot: slotOf(index), profile: { equipment: { itemIds: {} } },
    vehicle: { physicsParams, collisionShape: { ...env.vehicleArgs[1] } },
    remoteParameters: { mass: remote.mass[String(speed)], halfWidth: remote.halfWidth, halfLength: remote.halfLength },
    collisionBalance: { ordinary: spec.antiCollideBalance, charger: spec.chargeAntiCollideBalance } };
});

// ---- the layout of a trace row
const NUMBER_COUNT = 90, FLAG_COUNT = 34;
const names: string[] = [];
let naming = true, row: number[] = [];
const put = (name: string, value: number | boolean): void => { if (naming) names.push(name); row.push(Number(value)); };
const putVec = (name: string, v: any): void => { put(`${name}.x`, v.x); put(`${name}.y`, v.y); put(`${name}.z`, v.z); };
const putList = (name: string, values: ArrayLike<number>, count = values.length): void => {
  for (let i = 0; i < count; i++) put(`${name}[${i}]`, values[i]!); };

const digestCell = new Float64Array(1), digestWords = new Uint32Array(digestCell.buffer);
class Digest {
  a = 2166136261; b = 0x9e3779b9;
  mix(value: number): void {
    let lo: number, hi: number;
    if (value !== value) { lo = 0; hi = 0x7ff80000; } else { digestCell[0] = value; lo = digestWords[0]!; hi = digestWords[1]!; }
    this.a = Math.imul(this.a ^ lo, 16777619); this.a = Math.imul(this.a ^ hi, 16777619);
    this.b = Math.imul(this.b ^ hi, 2246822519); this.b = Math.imul(this.b ^ lo, 3266489917);
  }
  put(name: string): void { put(`${name}.hashA`, this.a >>> 0); put(`${name}.hashB`, this.b >>> 0); }
}
const END_REASONS = ["", "expired", "escaped", "cleared", "replaced", "cancelled", "arrived", "target-lost"];
const DIRECTIONS = ["left", "right", "up", "down"], MODES = ["steering", "forwardBack", "all"];
const MODE_NUMBER: Record<string, number> = { steering: 0, forwardBack: 1, all: 2 };

/** One racer: the web's race objects, a driver, and the files. */
class Racer {
  readonly env: any; readonly player: Player; readonly id: string; readonly rng: () => number;
  readonly coordinator: any; readonly local: any; readonly physics: any;
  readonly acc = new DrivingInputAccumulator();
  readonly auto = new AutoForwardAssist();
  animation: any;
  /** What the race made its kart of. */
  readonly vehicle: any;
  readonly framerate = { fps: 60, sample() {} };
  readonly session: any;
  now = 0; script: string[] = []; rows: Float64Array[] = []; tickOps: string[] = [];
  motionListener: ((packet: any) => void) | undefined;
  gaugeListener: ((gauge: any) => void) | undefined;
  giantListener: ((packet: any) => void) | undefined;
  keys = new Set<number>(); batch: { action: number; down: boolean }[] = []; cancelled = false;
  opResults = 0; hits = 0; hitStrength = 0; events = 0; resets = 0; teamCharge = 0;
  lastEffectState = 0; sample: any; animated: any; finishedAt: number | undefined;
  obstacleTime = 0; coordinatorRan = false; pullTarget: { x: number; y: number; z: number } | undefined;
  startPress: number; noise = 0; noiseKeys = new Set<number>(); effectAt = 0; effectIndex = 0; driftUntil = 0; slow = 0; backUntil = 0;
  /** For the next tick: what the drawing told the physics after this one. */
  later: string[] = []; lifeSeq = 0; fightNow = 0; giantSeen = { stages: 0, presses: 0, frozen: 0 };
  hasEffects: boolean; boosts = 0; crushes = 0; readonly met = { boostInPull: 0, pullResumed: 0, cancelInPull: 0, oneHoldEscaped: 0, allHoldsEscaped: 0, escapeRefused: 0, pressRefused: 0, pressShortened: 0 }; scaled = { catchup: 0, draft: 0, charger: 0 };

  constructor(readonly index: number) {
    const player = this.player = scenario.players[index]!;
    this.id = ids[index]!;
    this.rng = random(scenario.seed * 1009 + index * 77 + 5);
    this.env = envs[index];
    const track = this.env.world, env = this.env;
    // The web takes the race down when a part of it fails; let its reason be read instead of a missing drawing.
    track.group ??= {}; track.group.removeFromParent ??= () => {}; track.group.clear ??= () => {};
    const deps = world.localRaceControllerDependencies;
    const assets: any = { roomId, raceId, channel: { name: channelName, adjustCollision: !!scenario.adjustCollision },
      checkClientFramerate: !!scenario.adjustCollision, participants, mode: team ? "team" : "individual", speed,
      gameplay: gameplay.gameplay ?? (items ? "item" : "ordinary"), drivingMode: library.vI(gameType),
      map: { data: { trackId }, scene: undefined, renderScene: undefined, skydome: undefined, admission: "multiplayer" },
      itemCatalog: { get: () => undefined }, dispose() {}, ...env.raceAssets };
    const connection: any = { roomId, raceId, playerId: this.id, motionRoundTripMs: 40, observesMotionOnServer: true, hasMotionRecipients: true,
      subscribeMotion: (listener: any) => { this.motionListener = listener; return () => {}; },
      subscribeTeamGauge: (listener: any) => { this.gaugeListener = listener; return () => {}; },
      sendMotion: (sample: any, mask?: number) => { network.motion(index, sample, mask); return true; },
      sendTeamCharge: async (value: number) => { service.charge(index, value); },
      sendItem: async () => ({}), subscribeItem: () => () => {},
      sendGiantState: async (packet: any, sequence: number) => { service.giant(index, packet, sequence); },
      subscribeGiantState: (listener: any) => { this.giantListener = listener; return () => {}; },
      sendDeathmatchContact: async () => {},
      reportFinish: async (elapsedMs: number) => { service.finish(index, elapsedMs); } };
    // The multiplayer race starts from a clean world: no obstacle surface is left from loading.
    const obstacles = env.obstacles;
    const updateObstacles = track.updateObstacles.bind(track);
    track.updateObstacles = (_time: number, position: unknown) => updateObstacles(this.obstacleTime, position);
    this.coordinator = new ActiveRaceCoordinator(assets, race, connection, () => this.now,
      error => { throw error; }, this.framerate, { ...world.activeRaceCoordinatorDependencies,
        createLocal: (a: any, r: any, id: string) => new LocalRaceController(a, r, id, { ...deps, construction: { ...deps.construction,
          makeTrack: () => track,
          makeCoordinator: (_mode: unknown, t: any, kart: any, sink: any) => {
            const made = new NormalRaceCoordinator("multiplayer", t, kart, sink,
              { isSoloMode: () => false, isMultiplayerMode: () => true });
            const run = made.run.bind(made);
            made.run = (time: number, input: unknown) => {
              this.coordinatorRan = true;
              let result: any;
              obstacles.run(t, this.obstacleTime, () => { result = run(time, input); });
              return result;
            };
            return made;
          } } }) });
    const local = this.local = this.coordinator.local, physics = this.physics = local.physics;
    this.hasEffects = items || !!player.hazards;
    if (player.hazards && !items) physics.itemEffects = new VehicleItemEffects(physics);
    local.items = { handleCommand() {} };
    local.itemRace = undefined;
    this.coordinator.itemRace = { update: () => this.applyItems() };

    // What the race hands to its physics is the C++ side's input.
    const accept = local.acceptEndTiming.bind(local);
    local.acceptEndTiming = (deadline: number | undefined, over: number | undefined, ready: boolean) => {
      this.op(`E ${hex(deadline ?? NaN)} ${hex(over ?? NaN)} ${ready ? 1 : 0}`); accept(deadline, over, ready); };
    const schedule = local.scheduleStart.bind(local);
    local.scheduleStart = (at: number) => { this.op(`S ${hex(at)}`); schedule(at);
      obstacles.reset(6000 + env.tickMs - START_OBSTACLE_PHASE_MS, at); };
    const target = physics.enqueueMultiplayerTeamTarget.bind(physics);
    physics.enqueueMultiplayerTeamTarget = (value: number) => { this.op(`G ${hex(value)}`); target(value); };
    const scales = physics.setMultiplayerDrivingScales.bind(physics);
    physics.setMultiplayerDrivingScales = (value: any) => {
      this.op(`L ${single(value.catchupDrag, "drag")} ${single(value.catchupSteering, "steering")} ${single(value.draftAcceleration, "draft")} ${single(value.chargerDuration ?? 0, "charger")}`);
      if (value.catchupDrag !== 1 || value.catchupSteering !== 1) this.scaled.catchup++;
      if (value.draftAcceleration !== 1) this.scaled.draft++;
      if ((value.chargerDuration ?? 1) !== 1) this.scaled.charger++;
      scales(value); };
    const charge = physics.consumeMultiplayerTeamCharge.bind(physics);
    physics.consumeMultiplayerTeamCharge = () => { const value = charge(); this.op("Y"); this.teamCharge = value; return value; };
    const pair = physics.applyKartPairResponse.bind(physics);
    physics.applyKartPairResponse = (linear: any, angular: any, strength: number) => {
      this.hitStrength = Math.max(this.hitStrength, strength); this.hits++; pair(linear, angular, strength); };
    for (const [id, giant] of this.coordinator.remotes.giants ?? []) {
      const slot = slotOf(ids.indexOf(id)), receive = giant.receive.bind(giant), flatten = giant.nativeFlattenMode.bind(giant);
      giant.receive = (packet: any, now: number) => { this.op(`g ${slot} ${packet.main} ${packet.extra} ${packet.status} ${hex(now)}`); receive(packet, now); };
      giant.nativeFlattenMode = (mode: number) => { this.op(`f ${slot} ${mode}`); flatten(mode); };
    }
    if (kind === "giant") {
      const update = this.coordinator.updateRoom.bind(this.coordinator);
      this.coordinator.updateRoom = (news: any) => { if (news.phase === "finished") this.op("o"); update(news); };
    }
    const fight = this.coordinator.deathmatch;
    if (fight) {
      const update = fight.updateRoom.bind(fight);
      fight.updateRoom = (news: any, phase: string) => {
        update(news, phase);
        const self = fight.self, born = self.lifeSeq > this.lifeSeq;
        this.lifeSeq = self.lifeSeq;
        this.op(`d ${self.alive ? 1 : 0} ${fight.ended ? 1 : 0} ${hex(fight.state.fallY)} ${born ? self.spawnSlot : -1}`);
      };
    }
    if (physics.itemEffects) {
      const effects = physics.itemEffects, press = effects.escapePress.bind(effects), resume = effects.resumePullState.bind(effects);
      effects.escapePress = () => { const done = press(); if (effects.active.has("trap")) this.met[done ? "pressShortened" : "pressRefused"]++; return done; };
      effects.resumePullState = () => { const before = physics.runtime.physicsState; resume(); if (physics.runtime.physicsState !== before) this.met.pullResumed++; };
      const crush = physics.itemEffects.requestCrushReset.bind(physics.itemEffects);
      physics.itemEffects.requestCrushReset = () => { this.crushes++; crush(); };
    }
    const request = local.requestReset.bind(local);
    local.requestReset = (player = true) => { const done = request(player); if (done) { this.resets++; this.events |= 4096; } return done; };
    const capture = this.coordinator.presentation.capture.bind(this.coordinator.presentation);
    this.coordinator.presentation.capture = (motion: any, lamps: any, animation: any) => {
      const presentation = capture(motion, lamps, animation);
      const suspended = local.resetSuspended || local.lifecycle.state < 2;
      this.sample = { ...captureOutgoingMotion(physics, 0, suspended, world.PL), collision: physics.networkCollisionState(),
        presentation, visualScale: { ...physics.state.visualScale } };
      return presentation; };

    this.vehicle = participants[index]!.vehicle;
    this.makeAnimation();
    this.auto.setEnabled(false);
    this.session = { active: true, disposed: false, resultVisible: false, now: 0, runtime: this.coordinator,
      host: { input: { drain: () => ({ transitions: this.batch, cancelled: this.cancelled }), cancelAll() {} },
        autoForward: this.auto, clientFramerate: { sample() {} }, touchControls: { setAutoForwardActive() {} },
        playSlotChanger: () => { this.events |= 32768; }, renderer: undefined, status() {} },
      notice: { visible: false, hide() {}, showRoadBlockReset: () => { this.events |= 65536; } },
      controls: this.acc, scene: { awardInput() {}, startBoostGaugeFull: () => { this.events |= 8192; },
        update: (_renderer: unknown, nowMs: number, actions: any[]) => this.draw(nowMs, actions), resultComplete: false },
      requestLeave() {}, fail(error: unknown) { throw error; } };
    // Whole milliseconds: with a fraction the web's sender counts 2001 ms in the last frame of a reset, which its own codec refuses.
    this.coordinator.bindClock({ offsetMs: -Math.trunc(player.clockOffset ?? 0) });
    this.coordinator.updateRoom(room);
    const presses = [-260, -101, -100, -99, -40, 0, 40, 99, 100, 101, 180];
    // When this racer presses forward (ms from GO); scenarios about the start go through all of them.
    this.startPress = scenario.startPresses ? presses[(scenario.seed * 6 + index) % presses.length]! : presses[Math.floor(this.rng() * presses.length)]!;
    env.attach?.(this);
  }

  op(line: string): void { this.tickOps.push(line); }

  /** The one of a drawn kart, from its beginning. */
  makeAnimation(): void {
    const clips = this.env.profile.clipMs as Record<string, number>, animation = this.animation = new library.vh([], { nodes: new Map() });
    animation.clips = [0, 1, 2, 3, 4, 5, 6].map(state => state in clips
      ? { maximum: clips[state], span: clips[state], sequence: { channels: [] }, channels: [] } : undefined);
    if ([0, 1, 2, 3].every(state => animation.clips[state])) { animation.enter(0, 0, 0); animation.update(0, false, 0); }
  }

  /** race-presenter-participants.ts and kart-booster-effects.ts, as far as they reach back into the physics, then the HUD. */
  draw(nowMs: number, actions: any[]): void {
    this.env.render?.(this, nowMs);
    const physics = this.physics, visual = this.env.visual, input = physics.consumeKartAnimationInput();
    let slot: unknown;
    if (input) {
      const charging = (visual.isTransformAutoCharge && input.displaySpeedKmh > visual.autoChargeLowSpeed) ||
        (input.physicsState > 2 && input.physicsState < 12);
      slot = this.animation.update(nowMs >>> 0, charging, visual.transformTime, input.dualMode, input.physicsState);
    } else slot = this.animation.updateCurrentState(nowMs);
    if (slot !== undefined) physics.setAnimationSlot(slot);
    const state = physics.audioState();
    if (state !== this.lastEffectState) {
      this.lastEffectState = state;
      if (state === 10 && physics.dualBoosterMode() === 3) { this.animation.enterDualUse(); physics.setAnimationSlot(this.animation.state); }
    }
    if (physics.consumeTeamGaugeFullAnimation()) this.events |= 16384;
    const giant = physics.giant;
    if (giant) {
      // race-presenter-hud.ts, after the race's step; the order of the start until all have told where they are.
      const far = (racer: Racer) => racer.local.raceProgress().distance;
      const rank = racers.filter(other => other !== this && (far(other) > far(this) || (far(other) === far(this) && other.index < this.index))).length;
      giant.setRank(rank); this.later.push(`b ${rank}`);
      for (const visual of giant.consumeVisuals()) { if (visual.kind === "stage") this.giantSeen.stages++; if (visual.kind === "press") this.giantSeen.presses++; }
      if (giant.frozen) this.giantSeen.frozen++;
    }
    for (const action of actions) {
      const bit = ({ "natural-finish": 128, "publish-result": 2048 } as Record<string, number>)[action.kind];
      if (bit) this.events |= bit;
      (seenActions[action.kind] ??= 0); seenActions[action.kind]!++;
    }
  }

  // ---- the driver
  press(action: number, down: boolean): void {
    if (down === this.keys.has(action)) return;
    if (down) this.keys.add(action); else this.keys.delete(action);
    this.batch.push({ action, down });
  }

  drive(clock: number, startAt: number): void {
    this.batch = []; this.cancelled = false;
    this.env.place?.(this, this.now, clock - startAt, racers.length);
    const rng = this.rng, physics = this.physics, body = physics.body, race = clock - startAt;
    if (scenario.cancelEvery && rng() < 16 / scenario.cancelEvery) { this.cancelled = true; this.keys.clear(); return; }
    const state = this.local.lifecycle.state;
    if (this.noise > 0) {
      this.noise--;
      if (rng() < 0.12) {
        const pick = [A.SteerLeft, A.SteerRight, A.Forward, A.Reverse, A.Drift, A.UseItemOrBooster, A.GaugeState, A.ReorderItems][Math.floor(rng() * 8)]!;
        this.press(pick, !this.keys.has(pick));
      }
      return;
    }
    if (rng() < (this.player.style === "wild" ? 0.006 : 0.0008)) { this.noise = 30 + Math.floor(rng() * 90); return; }
    // Both pedals: the kart stands still with a key held, until the race puts it back.
    if (this.player.style === "both" && state === 2 && race > 4000 && race % 9000 < 6000) { for (const key of [A.Forward, A.Reverse]) this.press(key, true); for (const key of [A.SteerLeft, A.SteerRight, A.Drift, A.UseItemOrBooster]) this.press(key, false); return; }
    const goal = this.aim();
    const dx = goal.x - body.position.x, dz = goal.z - body.position.z;
    // body.right points to the driver's left (the game's frame is mirrored).
    const side = -(dx * body.right.x + dz * body.right.z), ahead = dx * body.forward.x + dz * body.forward.z;
    const angle = Math.atan2(side, ahead);
    const forwardWanted = race >= this.startPress && !(this.player.style === "stop" && race > 4000 && race % 9000 < 5000);
    const speedNow = Math.hypot(body.linearVelocity.x, body.linearVelocity.z);
    // Against a wall: back off for a moment, steering the other way.
    if (state === 2 && forwardWanted && speedNow < 3) this.slow++; else if (this.backUntil < race) this.slow = 0;
    if (this.slow > 60) { this.backUntil = race + 900; this.slow = 0; }
    const back = state === 2 && race < this.backUntil;
    this.press(A.Forward, forwardWanted && !back);
    this.press(A.Reverse, back);
    this.press(A.SteerLeft, back ? angle > 0.06 : angle < -0.06);
    this.press(A.SteerRight, back ? angle < -0.06 : angle > 0.06);
    if (state === 2 && Math.abs(angle) > 0.32 && speedNow > 14 && race > this.driftUntil) this.driftUntil = race + 220 + rng() * 500;
    this.press(A.Drift, state === 2 && race < this.driftUntil && Math.abs(angle) > 0.05);
    this.press(A.UseItemOrBooster, state === 2 && (rng() < 0.03 || (this.keys.has(A.UseItemOrBooster) && rng() < 0.6)));
    this.press(A.GaugeState, state === 2 && (this.keys.has(A.GaugeState) ? rng() < 0.7 : rng() < 0.004));
    this.press(A.ReorderItems, this.keys.has(A.ReorderItems) ? rng() < 0.5 : rng() < 0.004);
    if (scenario.resetEvery && state === 2 && rng() < 16 / scenario.resetEvery) this.batch.push({ action: A.Reset, down: true }, { action: A.Reset, down: false });
  }

  aim(): { x: number; z: number } {
    const body = this.physics.body;
    const style = this.player.style ?? "race";
    if (this.env.aim) return this.env.aim;
    if (style === "ram" || style === "wild" || style === "pack") {
      // A pack follows the road and only turns on whoever is right beside or before it.
      let best: any, distance = style === "pack" ? 9 : 45;
      for (const other of racers) {
        if (other === this) continue;
        const p = other.physics.body.position, far = Math.hypot(p.x - body.position.x, p.y - body.position.y, p.z - body.position.z);
        const front = (p.x - body.position.x) * body.forward.x + (p.z - body.position.z) * body.forward.z;
        if (far < distance && front > -1) { best = p; distance = far; }
      }
      if (best) return best;
    }
    try {
      const speedNow = Math.hypot(body.linearVelocity.x, body.linearVelocity.z);
      const sample = this.env.world.sampleRoute(this.physics, 6 + speedNow * 0.55);
      if (sample.sampled) return sample.point;
    } catch { /* the route ends here */ }
    return { x: body.position.x + body.forward.x, z: body.position.z + body.forward.z };
  }

  // ---- item effects, applied where the item controller runs: after the peers and scales, before the physics
  applyItems(): void {
    const physics = this.physics, effects = physics.itemEffects, rng = this.rng;
    if (!this.hasEffects || !scenario.effects) return;
    const result = (value: unknown) => { this.opResults = (Math.imul(this.opResults, 31) + (value ? 2 : 1)) >>> 0; };
    if (effects.kinds.has("pull")) this.updatePull();
    if (items && rng() < 0.01) {
      const capacity = physics.itemSlotCapacity;
      const slots = Array.from({ length: 1 + Math.floor(rng() * capacity) }, () => rng() < 0.3 ? -1 : 1 + Math.floor(rng() * 60));
      this.op(`V ${slots.length} ${slots.join(" ")}`); physics.setItemSlots(slots); result(true);
    }
    const pulled = effects.active.has("pull"), holds = [...(effects.effects.get("hold")?.sources.keys() ?? [])] as string[];
    if (items && rng() < (pulled ? 0.03 : 0.006)) {
      const kind = Math.floor(rng() * 3), duration = rng() < 0.4 ? 200 + Math.floor(rng() * 4000) : undefined;
      this.op(`B ${kind} ${duration ?? -1}`);
      result(physics.startItemBooster((["item", "animal", "super"] as const)[kind], duration === undefined ? {} : { durationMs: duration }));
      this.boosts++;
      if (pulled) this.met.boostInPull++;
      if (rng() < 0.3) { this.op("Q"); result(physics.cancelItemBooster()); if (pulled) this.met.cancelInPull++; }
    }
    if (rng() < (holds.length > 1 ? 0.03 : 0.01)) {
      const delay = Math.floor(rng() * 700), use = rng() < 0.25 ? 0 : rng() < 0.2 || !holds.length ? 1 + Math.floor(rng() * 4) : Number(holds[Math.floor(rng() * holds.length)]);
      this.op(`J ${delay} ${use}`);
      const done = use ? effects.escapeHold(delay, use) : effects.escapeHold(delay);
      result(done);
      if (holds.length) this.met[!done ? "escapeRefused" : use && holds.length > 1 ? "oneHoldEscaped" : "allHoldsEscaped"]++;
    }
    if (rng() < 0.004) {
      const kind = Math.floor(rng() * 10), source = rng() < 0.5 ? 1 + Math.floor(rng() * 4) : 0;
      this.op(`X ${kind} ${source}`);
      result(source ? effects.end(ITEM_EFFECT_KINDS[kind]!, source) : effects.end(ITEM_EFFECT_KINDS[kind]!));
    }
    // An obstacle that presses the kart flat asks for a reset through the effects. The races meet one too rarely, so ask here.
    if (scenario.crushEvery && rng() < 16 / scenario.crushEvery) { this.op("U"); effects.requestCrushReset(); }
    // The controller takes the events every frame; here at random moments, so that the lists also grow.
    if (rng() < 0.05) { this.op("D"); effects.consumeEvents(); effects.consumeDirectionPresses(); }
    if (this.now < this.effectAt || this.local.lifecycle.state < 1) return;
    const single = scenario.effects === "each";
    // A second reversal or hold while one runs merges the two, so make that common.
    const again = !single && (holds.length || effects.active.has("reverse")) && rng() < 0.4;
    const kind = single ? this.effectIndex++ % 10 : again ? holds.length ? ITEM_EFFECT_KINDS.indexOf("hold") : 3 : Math.floor(rng() * 10);
    this.effectAt = this.now + (single ? 3200 + rng() * 800 : rng() < 0.3 ? 16 : rng() * 2600 * (scenario.calm ?? 1));
    const duration = 300 + Math.floor(rng() * (single ? 2200 : 3500));
    const given = (chance: number) => rng() < (single ? chance / 2 : chance);
    const o: any = {};
    if (given(0.5)) o.elapsedMs = Math.floor(rng() * 400);
    if (given(0.5)) o.source = 1 + Math.floor(rng() * (again ? 2 : 4));
    if (given(0.7) || kind === 3) o.mode = MODES[Math.floor(rng() * 3)];
    if (given(0.3)) o.quick = true;
    if (given(0.6)) o.afterBoost = [false, true, "extended"][Math.floor(rng() * 3)];
    if (given(0.6)) o.escapeMinimumMs = rng() < 0.3 ? false : Math.floor(rng() * 2500);
    if (given(0.4)) o.escapeImmunityMs = Math.floor(rng() * 2500);
    if (given(0.4)) o.direction = rng() < 0.5 ? 1 : -1;
    if (given(0.4)) o.turns = f32(rng() * 4);
    if (given(0.4)) o.height = f32(rng() * 5);
    if (given(0.4)) o.airMs = 200 + Math.floor(rng() * 1500);
    if (given(0.4)) o.speed = f32(rng() * 30);
    if (given(0.4)) o.acceleration = f32(10 + rng() * 40);
    if (given(0.4)) o.maximumSpeed = f32(20 + rng() * 60);
    if (kind === 7) { this.updatePull(); o.target = () => this.pullTarget; }
    const n = (value: number | undefined) => hex(value ?? NaN);
    this.op(`I ${kind} ${duration} ${o.elapsedMs ?? 0} ${o.source ?? 0} ${MODE_NUMBER[o.mode ?? "steering"]} ${o.quick ? 1 : 0} ${o.afterBoost === "extended" ? 2 : o.afterBoost === false ? 0 : 1} ${o.escapeImmunityMs ?? -1} ${o.escapeMinimumMs === false ? -2 : o.escapeMinimumMs ?? -1} ${o.direction ?? 0} ${o.airMs ?? -1} ${n(o.turns)} ${n(o.height)} ${n(o.speed)} ${n(o.acceleration)} ${n(o.maximumSpeed)}`);
    const applied = effects.apply(ITEM_EFFECT_KINDS[kind]!, duration, o);
    result(applied);
    applications[kind]![applied ? 0 : 1]++;
  }

  updatePull(): void {
    const other = racers[(this.index + 1) % racers.length]!;
    if (other === this || this.rng() < 0.002) { this.pullTarget = undefined; this.op("Z"); return; }
    const pose = this.coordinator.remotes.copyWebPose(other.id);
    this.pullTarget = pose ? { x: f32(pose.position.x), y: f32(pose.position.y), z: f32(pose.position.z) } : undefined;
    this.op(this.pullTarget ? `Z ${hex(this.pullTarget.x)} ${hex(this.pullTarget.y)} ${hex(this.pullTarget.z)}` : "Z");
  }

  // ---- one tick
  tick(clock: number, startAt: number): void {
    const offset = this.player.clockOffset ?? 0;
    this.now = clock + offset;
    this.hits = 0; this.hitStrength = 0; this.events = 0; this.coordinatorRan = false; this.sample = undefined; this.teamCharge = 0;
    if (scenario.fps) this.framerate.fps = scenario.fps; else if (scenario.adjustCollision && this.rng() < 0.02) this.framerate.fps = [60, 59, 45, 30, 29, 20, 75, 120][Math.floor(this.rng() * 8)]!;
    this.drive(clock, startAt);
    const relative = Math.trunc(this.now) - this.local.clockOriginMs;
    if (this.local.scheduled && relative >= 0) this.obstacleTime = relative;
    this.fightNow = this.coordinator.deathmatch?.serverNow ?? 0;
    const early = [...this.later, ...this.tickOps]; this.tickOps = []; this.later = [];
    updateRaceSession(this.session, { nowMs: () => this.now, lteKeyMap: undefined, states: world.localRaceControllerDependencies.runtime.states });
    presentRaceSession(this.session);
    if (!this.coordinatorRan && this.local.scheduled && relative >= 6000 + this.env.tickMs - START_OBSTACLE_PHASE_MS)
      this.env.obstacles.run(this.env.world, this.obstacleTime, () => {});
    this.write(early);
  }

  write(early: string[]): void {
    const lines = [`T ${hex(this.now)}`, ...early];
    if (scenario.adjustCollision) lines.push(`F ${hex(this.framerate.fps)}`);
    if (this.cancelled) lines.push("C");
    const driving = this.batch.filter(event => event.action !== A.Reset);
    lines.push(`K ${driving.length}${driving.map(event => ` ${event.action} ${event.down ? 1 : 0}`).join("")}`);
    if (driving.length !== this.batch.length) lines.push("R");
    // Who may be hit, by the time of the frame before (deathmatch-runtime.ts collidable); whether the own kart takes part at all is the engine's.
    const { remotes, deathmatch: fight } = this.coordinator, allowed = remotes.collisionAllowed;
    if (fight) remotes.collisionAllowed = (id: string) => fight.state.players[id].alive && Math.max(fight.self.protectedUntil, fight.state.players[id].protectedUntil) <= this.fightNow;
    remotes.forEachCollisionBody(0, (body: any, scale: number, playerId: string) => {
      const v = (value: any, name: string) => `${single(value.x, name)} ${single(value.y, name)} ${single(value.z, name)}`;
      lines.push(`P ${slotOf(ids.indexOf(playerId))} ${v(body.position, "peer position")} ${body.rotation.map((r: any) => v(r, "peer rotation")).join(" ")} ${v(body.velocity, "peer velocity")} ${v(body.angularVelocity, "peer angular velocity")} ${single(body.mass, "mass")} ${single(body.halfWidth, "half width")} ${single(body.halfLength, "half length")} ${single(body.scaleX, "scale x")} ${single(body.scaleY, "scale y")} ${single(scale, "collision scale")}`);
    });
    remotes.collisionAllowed = allowed;
    lines.push(...this.tickOps, ".");
    this.tickOps = [];
    this.script.push(...lines);
    row = [];
    this.trace();
    naming = false;
    const values = new Float64Array(row);
    this.rows.push(values);
  }

  trace(): void {
    const v = this.physics, rt = v.runtime, st = v.state, track = this.env.world, route = track.getRouteState(v), local = this.local;
    put("now", this.now);
    putVec("position", v.body.position); putVec("linearVelocity", v.body.linearVelocity); putVec("angularVelocity", v.body.angularVelocity);
    putVec("right", v.body.right); putVec("forward", v.body.forward); putVec("up", v.body.up);
    const numbers = rt.numbers as Float64Array, flags = rt.flags as Uint8Array;
    if (numbers.length !== NUMBER_COUNT || flags.length !== FLAG_COUNT) throw new Error("the runtime has another layout");
    putList("numbers", numbers); putList("flags", Array.from(flags, flag => flag ? 1 : 0));
    putVec("gravity", rt.gravity); putVec("specialNormal", rt.specialNormal); putVec("visualScaleA", rt.visualScaleA);
    putVec("eventScalePrimary", rt.eventScalePrimary); putVec("eventScaleTarget", rt.eventScaleTarget); putVec("eventScaleStart", rt.eventScaleStart);
    put("speedSlots.length", rt.speedSlots.length);
    for (let i = 0; i < 3; i++) { put(`speedSlots[${i}]`, rt.speedSlots[i] ?? -9); put(`speedSlotDisabled[${i}]`, !!rt.speedSlotDisabled[i]); }
    putList("compression", v.wheels.compression); putList("compressionDelta", v.wheels.compressionDelta);
    putList("wheelHit", v.wheels.hit.map(Number)); put("grounded", v.wheels.grounded); putVec("averageNormal", v.wheels.averageNormal);
    put("obstacleRayHit", v.wheels.obstacleRayHit);
    for (const name of ["boostGauge", "nitro", "boostTime", "drifting", "driftDirection", "driftTime", "forwardSpeed", "lateralSpeed",
      "yawRate", "steering", "slipAngle", "heading", "trackProgress"]) put(`state.${name}`, st[name]);
    putVec("state.visualScale", st.visualScale);
    putVec("scratch.force", v.scratch.force); putVec("scratch.torque", v.scratch.torque);
    putVec("stagedExternalForce", rt.stagedExternalForce); putVec("stagedExternalTorque", rt.stagedExternalTorque);
    put("teamGaugeQueue.length", rt.teamGaugeQueue.length); put("teamGaugeQueue[0]", rt.teamGaugeQueue[0] ?? 0);
    put("automaticResetInteractionActive", rt.automaticResetInteractionActive);
    put("clock.lastMs", v.clock.lastMs ?? 0); put("clock.rhythmTick", v.networkCollisionScheduled);
    put("route.section", route.section); put("route.lap", route.lap); put("route.localDistance", route.localDistance);
    put("route.completedDistance", route.completedDistance); put("route.distance", route.distance);
    const triangles = new Digest();
    let count = 0;
    for (const t of this.env.obstacles?.snapshot() ?? []) {
      for (const p of [t.a, t.b, t.c, t.normal, t.motion]) { triangles.mix(p.x); triangles.mix(p.y); triangles.mix(p.z); }
      triangles.mix(t.velFactor); count++;
    }
    put("obstacles.triangles", count); triangles.put("obstacles");
    put("animation.state", this.animation.state);

    // the race
    const life = local.lifecycle, lap = local.lapTiming;
    put("life.state", life.state); put("life.countdownStep", life.countdownStep); put("life.startAtMs", life.startAtMs);
    put("life.finishedElapsedMs", life.finishedElapsedMs ?? 0);
    put("resetState.phase", local.resetState.phase); put("resetState.startMs", local.resetState.startMs);
    put("lowSpeedResetStartedAtMs", local.lowSpeedResetStartedAtMs); put("resets", this.resets);
    put("naturallyFinished", local.naturallyFinished); put("startBoosted", local.startBoosted);
    put("elapsedMs", local.elapsedMs(this.now)); put("resetVisible", local.resetVisible(Math.trunc(this.now) >>> 0));
    put("lapTiming.timedLap", lap.timedLap); put("lapTiming.bestLapMs", lap.bestLapMs); put("lapTiming.lapStartedAtMs", lap.lapStartedAtMs);
    put("life.finishSignalAtMs", life.finishSignalAtMs); put("life.raceOverAtMs", life.raceOverAtMs); put("life.raceoverShown", life.raceoverShown);
    put("events", this.events); put("kartHitStrength", this.hitStrength); put("opResults", this.opResults);
    put("teamCharge", f32(this.teamCharge));
    const input = this.acc.snapshot();
    for (const name of ["forward", "reverse", "steer", "rawSteer", "steeringInverted", "rawDriftHeld", "derivedDriftHeld", "actionMarkerWord"] as const)
      put(`input.${name}`, input[name]);

    // the frame for the other players: floats, as the C interface gives them
    const s = this.sample, p = s?.presentation, m = p?.animation;
    const three = (name: string, values: readonly number[]) => { for (let i = 0; i < 3; i++) put(`net.${name}[${i}]`, f32(values[i]!)); };
    if (!s) throw new Error("the race made no presentation in this tick");
    three("position", s.position); putList("net.rotation", s.quaternion.map(f32)); three("velocity", s.linearVelocity);
    three("angularVelocity", s.angularVelocity); three("force", s.vector5C); three("torque", s.vector68);
    put("net.forwardSpeed", f32(p.forwardSpeed)); put("net.rawSteer", f32(p.rawSteer)); put("net.tireTransient", f32(p.tireTransient));
    put("net.collisionStrength", f32(p.collisionStrength)); put("net.boosterState", p.boosterState); put("net.visualScaleMode", p.visualScaleMode);
    put("net.landingSequence", p.landingSequence); put("net.collisionSequence", p.collisionSequence);
    put("net.frontLamp", p.frontLamp); put("net.rearLamp", p.rearLamp); put("net.motorcycle", !!p.motorcycle);
    put("net.instantAcceleration", p.instantAccelerationActive);
    put("net.collisionActive", s.collision.active); put("net.collisionScaleX", f32(s.collision.scaleX)); put("net.collisionScaleY", f32(s.collision.scaleY));
    put("net.physicsState", m.physicsState); put("net.displaySpeedKmh", f32(m.displaySpeedKmh)); put("net.dualMode", m.dualMode);
    put("net.dualBoosterState", m.dualBoosterState); put("net.dualReadyRemainingMs", f32(m.dualReadyRemainingMs)); put("net.dualTeam", m.dualTeam);
    put("net.chargerActive", m.chargerActive); put("net.motionMode", v.networkMotionMode);
    put("net.visualScale.x", f32(s.visualScale.x)); put("net.visualScale.y", f32(s.visualScale.y)); put("net.visualScale.z", f32(s.visualScale.z));
    put("net.resetStartedAt", local.resetStartedAt ?? 0);
    const progress = local.raceProgress();
    put("net.lap", progress.lap); put("net.finishElapsedMs", progress.finishElapsedMs ?? 0);

    // what the item controller and the others' shadows ask of the track (item-race-wiring.ts routePointAhead and roadAxisAhead, rayQuery)
    let ahead: any;
    try { const sample = track.sampleRoute(v, 37.5); ahead = sample?.sampled ? sample : undefined; } catch { /* the route ends here */ }
    put("ahead.found", !!ahead); for (const part of ["point", "direction", "up"]) for (const axis of ["x", "y", "z"]) put(`ahead.${part}.${axis}`, f32(ahead?.[part][axis] ?? 0));
    const from = { x: f32(v.body.position.x), y: f32(v.body.position.y + 1.5), z: f32(v.body.position.z) };
    const ray = track.rayQuery(from, { x: f32(v.body.forward.x * 12), y: -3, z: f32(v.body.forward.z * 12) }, this.rows.length % 2 === 1);
    put("ray.hit", !!ray); for (const part of ["point", "normal"]) for (const axis of ["x", "y", "z"]) put(`ray.${part}.${axis}`, f32(ray?.[part][axis] ?? 0));

    // the item effects
    const e = this.hasEffects ? v.itemEffects : undefined;
    put("fx.clockMs", e?.clockMs ?? 0); put("fx.escapeShieldEndMs", e?.escapeShieldEndMs ?? 0); put("fx.escapeBoostEndMs", e?.escapeBoostEndMs ?? 0);
    put("fx.driveScale", e?.appliedDriveScale ?? 1); put("fx.dragScale", e?.appliedDragScale ?? 1);
    put("fx.pendingImpact", e?.pendingImpact?.strength ?? 0); put("fx.crushReset", !!e?.crushResetRequested);
    put("fx.immune", !!e?.immune); put("fx.canUseItem", e ? e.canUseItem : true); put("fx.steeringInverted", !!e?.steeringInverted);
    put("fx.forwardBackSwapped", !!e?.forwardBackSwapped); put("fx.holdsBody", !!e?.holdsBody);
    put("fx.escapeShieldLeft", Math.ceil(e?.escapeShieldRemainingMs ?? 0)); put("fx.escapeBoostLeft", Math.ceil(e?.escapeBoostRemainingMs ?? 0));
    for (const kind of ITEM_EFFECT_KINDS) {
      const effect = e?.effects.get(kind), digest = new Digest();
      if (kind === "hold") put("fx.holds", effect?.sources.size ?? 0);
      put(`fx.${kind}.left`, effect ? Math.max(1, Math.ceil(e.remainingMs(kind))) : 0);
      if (effect) {
        for (const value of [effect.startMs, effect.endMs, effect.direction, effect.turns, effect.height, effect.airMs, effect.escapeImmunityMs,
          Number(effect.escaped), Number(effect.afterBoost), effect.escapeMinimumMs === false ? NaN : effect.escapeMinimumMs, effect.anchor.x, effect.anchor.y, effect.anchor.z, effect.basis.right.x, effect.basis.forward.y,
          effect.basis.up.z, effect.acceleration, effect.maximumSpeed, effect.speed ?? NaN, effect.sources.size]) digest.mix(value);
        for (const [key, source] of effect.sources) { digest.mix(key === "" ? 0 : Number(key)); digest.mix(source.endMs); digest.mix(MODE_NUMBER[source.mode]!); }
      }
      digest.put(`fx.${kind}`);
    }
    const events = new Digest(), presses = new Digest();
    for (const event of e?.events ?? []) { events.mix(ITEM_EFFECT_KINDS.indexOf(event.kind)); events.mix(event.phase === "end" ? 1 : 0); events.mix(event.atMs); events.mix(END_REASONS.indexOf(event.reason ?? "")); }
    for (const press of e?.directionPresses ?? []) { presses.mix(DIRECTIONS.indexOf(press.direction)); presses.mix(press.atMs); }
    put("fx.events", e?.events.length ?? 0); events.put("fx.events"); put("fx.presses", e?.directionPresses.length ?? 0); presses.put("fx.presses");
    this.env.traceMore?.(put, this);
    if (kind === "giant") for (const giant of [v.giant, ...ids.flatMap(id => this.coordinator.remotes.giant(id) ?? [])]) {
      const name = giant === v.giant ? "giant" : "giants", places = [giant.mainScale, giant.cameraScale, giant.visualScale()];
      put(`${name}.main`, giant.main); put(`${name}.extra`, giant.extra); put(`${name}.frozen`, giant.frozen); put(`${name}.flattened`, giant.flattened);
      places.forEach((scale, i) => { for (const axis of ["x", "y", "z"]) put(`${name}.scale${i}.${axis}`, f32(scale[axis])); });
    }
    if (kind === "deathmatch") put("fallen", this.coordinator.deathmatch.pendingFall);
  }

  /** KcRaceMode */
  mode(): number {
    return kind === "grip" ? 1 : kind === "shadow" ? 2 : kind === "giant" ? 3 : kind === "roadblock" ? (this.index ? 5 : 4) : kind === "brawl" ? 6 : kind === "brave" ? 7 : flag ? 8 : kind === "deathmatch" ? 9 : kind === "city" ? 10 : 0;
  }

  save(): void {
    const head = [`H ${slotOf(this.index)} ${items ? 1 : 0} ${team ? 1 : 0} ${speed} ${scenario.adjustCollision ? 1 : 0} ${this.hasEffects ? 1 : 0} ${items && this.player.petId ? 250 : 0} ${this.mode()}`];
    if (kind === "giant") head.push(`M ${ids.length - 1} ${ids.filter(id => id !== this.id).map(id => slotOf(ids.indexOf(id))).join(" ")}`);
    const { data } = this.env.world, starts = flag ? race.flag.spawns : kind === "deathmatch" ? data.deathmatch.starts : kind === "brave" ? [data.brave.starts[1], data.brave.starts[2]] : [];
    if (starts.length) head.unshift(`N ${starts.length} ${starts.flatMap((at: any) => [at.position, at.forward]).flatMap((p: any) => [p.x, p.y, p.z]).map(hex).join(" ")}`);
    writeFileSync(path.join(outFolder, `${this.index}.script`), [...head, ...this.script].join("\n") + "\n");
    const width = names.length, all = new Float64Array(width * this.rows.length);
    this.rows.forEach((values, index) => { if (values.length !== width) throw new Error("rows differ in length"); all.set(values, index * width); });
    writeFileSync(path.join(outFolder, `${this.index}.js.bin`), Buffer.from(all.buffer));
  }
}

// ---- the world between the players
const seenActions: Record<string, number> = {};
const applications = ITEM_EFFECT_KINDS.map(() => [0, 0] as [number, number]);
let clock = 50_000, packets = 0;
const deliveries: { at: number; to: number; run: () => void }[] = [];
const netRandom = random(scenario.seed + 99);
const [fastest, slowest] = scenario.latency ?? [15, 70];
const delay = () => fastest + netRandom() * (slowest - fastest);
const network = {
  sequence: scenario.players.map(() => 0),
  encoders: scenario.players.map((_, index) => new GameMotionEncoder({ raceId, slot: slotOf(index) })),
  decoder: new GameMotionDecoder(),
  motion(from: number, sample: any, mask = 0): void {
    const sequence = ++this.sequence[from]!;
    // The real encoding of the frame: what arrives is what the bytes hold.
    const bytes = this.encoders[from]!.encode(sample, sequence, mask);
    packets++;
    racers.forEach((racer, to) => {
      if (to === from || (mask && !(mask >> slotOf(to) & 1)) || netRandom() < (scenario.loss ?? 0.01)) return;
      deliveries.push({ at: clock + delay(), to, run: () => {
        const frame = this.decoder.decode(bytes);
        if (!frame) throw new Error("a motion frame did not survive its own encoding");
        racer.motionListener?.({ roomId, raceId, playerId: ids[from], sequence: frame.sequence, payload: frame.payload });
      } });
    });
  },
};
const service = {
  gauge: [0, 0, 0], sequence: [0, 0, 0], finishes: 0, deadline: undefined as number | undefined, over: undefined as number | undefined, resultsAt: 0,
  charge(from: number, value: number): void {
    const side = roster[from]!.team!;
    this.gauge[side]! += value * 0.35;
    const target = Math.min(1, this.gauge[side]!);
    if (target >= 1) this.gauge[side] = 0;
    this.sequence[side]!++;
    const message = { team: side, sequence: this.sequence[side], target: f32(target) };
    racers.forEach((racer, to) => deliveries.push({ at: clock + delay(), to, run: () => racer.gaugeListener?.(message) }));
  },
  /** Ordered and never lost, as over the web's socket. */
  giant(from: number, packet: any, sequence: number): void {
    racers.forEach((racer, to) => {
      if (to === from) return;
      const at = this.ordered[from * 64 + to] = Math.max(this.ordered[from * 64 + to] ?? 0, clock + delay());
      deliveries.push({ at, to, run: () => racer.giantListener?.({ type: "giant-state", roomId, raceId, playerId: ids[from], sequence, ...packet }) });
    });
  },
  ordered: {} as Record<number, number>,
  /** The service's part of a race without a finish line: its end, and in a deathmatch the lives. */
  rules(): void {
    const after = clock - startAt;
    if (kind === "deathmatch") {
      const lives = race.deathmatch.players;
      let news = false;
      racers.forEach((racer, index) => {
        const own = lives[ids[index]!];
        const down = scenario.downEvery && chance() < 16 / scenario.downEvery;
        if (own.alive && after > 0 && (down || racer.physics.body.position.y <= race.deathmatch.fallY)) { own.alive = false; own.deaths++; own.respawnAt = Math.trunc(clock) + 3000; news = true; }
        else if (!own.alive && own.respawnAt !== null && clock >= own.respawnAt) { own.alive = true; own.respawnAt = null; own.lifeSeq++; own.protectedUntil = Math.trunc(clock) + 2000; news = true; }
      });
      if (news) { race.deathmatch.eventSequence++; race.deathmatch = structuredClone(race.deathmatch); this.announce(); }
    }
    if (!scenario.endAfter || this.ended || after < scenario.endAfter) return;
    this.ended = true;
    const at = Math.trunc(clock);
    if (kind === "deathmatch") race.deathmatch = { ...race.deathmatch, outcome: { reason: "timeout", winningTeam: 0, endedAt: at } };
    if (flag) race.flag = { ...race.flag, outcome: "timeout" };
    if (kind === "roadblock") race.roadblockOutcome = { endAt: at };
    race.finishDeadline = this.deadline = at; this.over = race.raceOverAt = at + 3000; this.resultsAt = clock + 2500; room.phase = "finished";
    this.announce();
  },
  ended: false,
  finish(from: number, elapsedMs: number): void {
    racers[from]!.finishedAt = elapsedMs;
    race.finishes = [...race.finishes, { playerId: ids[from], elapsedMs }];
    this.finishes++;
    if (this.deadline === undefined) { this.deadline = Math.trunc(clock) + (scenario.finishWindow ?? 10_000); race.finishDeadline = this.deadline; }
    this.announce();
  },
  announce(): void {
    const news = structuredClone({ ...room, race: { ...race } });
    racers.forEach((racer, to) => deliveries.push({ at: clock + delay(), to, run: () => racer.coordinator.updateRoom(news) }));
  },
  tick(): void {
    if (this.deadline !== undefined && this.over === undefined && (clock >= this.deadline || this.finishes === racers.length)) {
      this.over = race.raceOverAt = Math.trunc(clock); this.resultsAt = clock + 2500; this.announce();
    }
    if (this.resultsAt && clock >= this.resultsAt) { this.resultsAt = 0; race.results = { ready: true }; this.announce(); }
  },
};

const racers = scenario.players.map((_, index) => new Racer(index));
const startAt = clock + (scenario.startAfter ?? 7000);
racers.forEach((racer, to) => deliveries.push({ at: clock + 200 + delay(), to,
  run: () => racer.coordinator.scheduleStart(startAt + (scenario.players[to]!.clockOffset ?? 0)) }));
race: for (let step = 0; step < scenario.ticks; step++) {
  clock += 16;
  service.tick();
  service.rules();
  for (let i = 0; i < racers.length; i++) {
    const racer = racers[i]!;
    racer.now = clock + (racer.player.clockOffset ?? 0);
    const due = deliveries.filter(entry => entry.to === i && entry.at <= clock).sort((a, b) => a.at - b.at);
    for (const entry of due) { deliveries.splice(deliveries.indexOf(entry), 1); entry.run(); }
    try { racer.tick(clock, startAt); } catch (error) { if (!racer.env.stop?.(error, racer.rows.length)) throw error; break race; }
    await Promise.resolve();
  }
}
racers.forEach(racer => racer.save());
writeFileSync(path.join(outFolder, "names.txt"), names.join("\n") + "\n");
const pairs = racers.map(racer => racer.rows.reduce((sum, values) => sum + (values[names.indexOf("kartHitStrength")]! > 0 ? 1 : 0), 0));
const seen = (name: string) => [...new Set(racers.flatMap(racer => racer.rows.map(values => values[names.indexOf(name)]!)))].sort((a, b) => a - b).slice(0, 24);
const share = (name: string, test: (value: number) => boolean) => racers.reduce((sum, racer) => sum + racer.rows.filter(values => test(values[names.indexOf(name)]!)).length, 0);
const both = (one: string, other: string) => racers.reduce((sum, racer) => sum + racer.rows.filter(values => values[names.indexOf(one)]! > 0 && values[names.indexOf(other)]! > 0).length, 0);
const best = (name: string) => racers.map(racer => racer.rows.at(-1)![names.indexOf(name)]);
console.log(`RESULT ${JSON.stringify({ name: scenario.name, ticks: scenario.ticks, players: racers.length, packets, pairTicks: pairs, resets: racers.map(r => r.resets),
  lap: best("route.lap"), finished: racers.map(r => r.finishedAt ?? 0), boosters: racers.map(r => r.physics.runtime.resultBoosterCount), tracks: racers.map(r => r.env.coverage?.()),
  ...(kind === "giant" ? { giants: racers.map(r => r.giantSeen) } : {}), ...(kind === "deathmatch" ? { deaths: ids.map(id => race.deathmatch.players[id].deaths) } : {}),
  startBoosted: best("startBoosted"), itemBoosts: racers.map(r => r.boosts), applied: Object.fromEntries(ITEM_EFFECT_KINDS.map((kind, i) => [kind, applications[i]])), actions: seenActions, notFloat,
  coverage: { physicsState: seen("net.physicsState"), dualMode: seen("net.dualMode"), motionMode: seen("net.motionMode"), phases: seen("life.state"),
    resetPhases: seen("resetState.phase"), dualTeam: share("net.dualTeam", v => v > 0), charger: share("net.chargerActive", v => v > 0),
    chargerHits: both("kartHitStrength", "net.chargerActive"), crushed: racers.reduce((sum, racer) => sum + racer.crushes, 0), resetHits: both("kartHitStrength", "resetState.phase"),
    drifting: share("state.drifting", v => v > 0), teamCharge: share("teamCharge", v => v > 0), airborne: share("grounded", v => v === 0),
    escapeBoost: share("fx.escapeBoostEndMs", v => v > 0), presses: share("fx.presses", v => v > 0), held: share("fx.holdsBody", v => v > 0),
    twoHolds: share("fx.holds", v => v > 1), ...Object.fromEntries(Object.keys(racers[0]!.met).map(what => [what, racers.reduce((sum, racer) => sum + racer.met[what as keyof typeof racer.met], 0)])),
    inverted: share("fx.steeringInverted", v => v > 0), swapped: share("fx.forwardBackSwapped", v => v > 0), scaled: share("eventScalePrimary.x", v => v !== racers[0]!.rows[0]![names.indexOf("eventScalePrimary.x")]),
    catchup: racers.map(racer => Number(racer.scaled.catchup)), draft: racers.map(racer => racer.scaled.draft), chargerScale: racers.map(racer => racer.scaled.charger) } })}`);
