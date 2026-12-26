// What trace-multi.ts takes from the trainer's client copy (kartenv.ts, rail-config.ts, one constant of lifecycle.ts), for
// its bundle over the newest web client (bundle-head.mjs): a race's track with its own scene, moving roads, obstacles,
// events, warps and traps. Every player has a track of his own, as in the web. Beside it stands what a race on such a
// track adds to trace-multi.ts: the scene's clock and frame, the traps and the warp for the race's assets, the tour that
// brings a kart to the places (script line A) and the columns `track` and `race` of TRACE.md.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { openLibrary } from "./head-track";
import { countTraps, f32, hex, hex3, kartParts, openWebTrack, random, traceRace, traceTrack, watchRoads, type KartParts, type WebTrack } from "./web-race";
import { refusal, Tour, TrackPlan } from "./track-plan";
import { HeadCity } from "./head-city";

/** Here the obstacles run on the race's clock; trace-multi.ts then has nothing to schedule. */
export const START_OBSTACLE_PHASE_MS = 0;

let library: any, trackId = "", made = 0;
/** `itemMap`: the track as an item room loads it, with its boxes and hazards; the web refuses that for most tracks. */
const { lentCamera, itemMap, kind, players }: { lentCamera?: boolean; itemMap?: boolean; kind?: string; players: { slot?: number }[] } = JSON.parse(readFileSync(process.argv[2]!, "utf8"));
/** The first thing trace-multi.ts asks for. KART_HEAD_SITE: a built site of the newest web client. */
export async function loadRailRegistry(track: string): Promise<undefined> {
  library = await openLibrary(process.env.KART_HEAD_SITE!); trackId = track; return undefined;
}

/** The state a deathmatch begins with, from the services' own table of the arenas. */
function arena(id: string): any {
  const table = JSON.parse(readFileSync(process.env.KART_ARENAS!, "utf8")).tracks.find((one: any) => one.id === id);
  const nobody = (spawnSlot: number) => ({ lifeSeq: 0, alive: true, spawnSlot, protectedUntil: 0, respawnAt: null, kills: 0, deaths: 0 });
  return { ruleset: "web-deathmatch-v1", gameType: 58, originalCreateSpeed: 1, targetScore: 20, timeLimitMs: 180000, respawnMs: 3000, protectionMs: 2000, attributionMs: 5000,
    contactDistance: 5.5, fallY: table.fallY, spawns: table.spawns, scores: { 1: 0, 2: 0 }, eventSequence: 0, players: { a: nobody(0), b: nobody(1) } };
}

export class KartEnv {
  readonly tickMs = 16; readonly profile: any; readonly visual: any; readonly vehicleArgs: any[]; readonly ready: Promise<void>;
  readonly itemId: number; world: any; raceAssets: any;
  private track!: WebTrack; private readonly number = made++; private tour: Tour | undefined; private city: HeadCity | undefined;
  private anchor: number | undefined; private lastMoving: any; private lastTouched: any; private teleports = 0; private readonly traps = { hits: 0, last: -1 };
  private readonly seen = { onMoving: 0, movingFast: 0, warpPhases: new Set<number>(), trapped: 0 };

  constructor(options: { kartItemId: number; speedGrade: number }) {
    const parts: KartParts = kartParts(fileURLToPath(new URL(".", import.meta.url)), options.kartItemId, options.speedGrade);
    this.itemId = parts.itemId; this.profile = parts.profile; this.visual = parts.profile.visual; this.vehicleArgs = [parts.physicsParams, parts.collisionShape];
    this.ready = this.load();
  }

  /** What `race.deathmatch` begins with. */
  deathmatch: any;

  private async load(): Promise<void> {
    const slot = players[this.number]?.slot ?? this.number;
    const rules = kind === "brave" ? { brave: { ruleset: "web-brave-v1", forwardTeam: 1, localTeam: slot < 4 ? 1 : 2 } }
      : kind === "deathmatch" ? { deathmatch: this.deathmatch = arena(trackId) } : undefined;
    const track = this.track = await openWebTrack(library, trackId, "speed-individual", true, lentCamera, itemMap, rules), world = this.world = track.world;
    countTraps(track, this.traps);
    this.raceAssets = { hazardTraps: track.traps, map: { data: track.map.data, scene: track.map.scene, renderScene: track.map.renderScene, skydome: track.map.skydome,
      admission: track.map.admission, warpNextCamera: track.map.warpNextCamera && (() => {}) } };
    // The obstacles go by the clock of the frame, not by trace-multi.ts's own.
    const roads = world.updateMovingRoads.bind(world), obstacles = world.updateObstacles.bind(world);
    let frame = 0;
    world.updateMovingRoads = (now: number) => { frame = now; roads(now); };
    world.updateObstacles = (_time: number, position: unknown) => obstacles(frame, position);
    watchRoads(world, triangle => { this.lastMoving = triangle; }, triangle => { this.lastTouched = triangle; });
  }

  /** The scene shows 7000 ms at GO, and the first moment of its animations until the start is known. */
  private shown(now: number): number { return this.anchor === undefined ? 0 : Math.max(now, this.anchor); }

  readonly obstacles = {
    run: (_track: unknown, _time: number, run: () => void) => run(),
    reset: (_phase: number, startAt: number) => { this.anchor = Math.trunc(startAt) - 7000; this.world.resetRender(this.anchor, this.track.camera, 1280, 720); },
    snapshot: () => (this.world.data.obstacleAnimators ?? []).flatMap((animator: any) => animator.updateSnapshot()),
  };

  attach(racer: any): void {
    const apply = racer.local.applyWarpActions.bind(racer.local);
    racer.local.applyWarpActions = (actions: any[]) => { for (const action of actions) if (action.kind === "teleport") this.teleports++; apply(actions); };
    // An item race has no traps of the track.
    if (racer.physics.itemMode) this.track.traps = this.track.trapField = undefined;
    if (this.track.traps && racer.physics.itemEffects) racer.hasEffects = true;
    this.world.resetRender(0, this.track.camera, 1280, 720);
    if (kind === "city") this.city = new HeadCity(racer, racer.index * 31 + 7);
  }

  /** race-presenter-participants.ts: the track, then the traps, before the karts. */
  render(racer: any, now: number): void {
    const { traps } = this.track, { physics, local } = racer;
    for (const line of this.track.turn(now)) racer.op(line);
    this.track.render(this.shown(now));
    if (traps && racer.physics.itemEffects && !physics.itemMode) { traps.present(now, this.track.camera, 1280, 720, physics.body, []); racer.op("W"); }
    if (physics.wheels.grounded && this.lastMoving) { this.seen.onMoving++; const v = physics.wheels.surfaceVelocity; if (v.x || v.y || v.z) this.seen.movingFast++; }
    this.seen.warpPhases.add(local.warpNext.phase); if (physics.itemEffects?.effects.get("trap")) this.seen.trapped++;
    this.tour?.check(now);
  }

  /** Before a tick: the kart may be put before the next place of its share. */
  place(racer: any, now: number, race: number, players: number): void {
    const { physics, local } = racer, { world, track } = this;
    this.lastMoving = this.lastTouched = undefined;
    this.city?.drive(local.lifecycle.state === 2);
    // On an arena there is no course to be put on.
    if (kind) return;
    if (race < 4000 || local.lifecycle.state !== 2 || local.resetState.phase || local.warpNext.phase || physics.itemEffects?.holdsBody) return;
    if (!this.tour) {
      const plan = new TrackPlan(track, random(racer.index * 31 + 7), 8, 12);
      // Everybody goes to some of the places, and together they go to all.
      const places = plan.targets.filter((_, index) => index % players === racer.index);
      // Where one only roams there is no finish: the web's own packets refuse a lap 99999.
      if (world.data.lapTarget < 1000) places.push({ kind: "finish", index: 0 });
      this.tour = new Tour(track, plan, places, {
        events: () => [track.hits.events, track.hits.lastEvent], traps: () => [this.traps.hits, this.traps.last], teleports: () => this.teleports,
        resets: () => racer.resets, finished: () => local.lifecycle.state >= 3, section: () => world.getRouteState(physics).section, rides: () => physics.wheels.grounded ? this.lastMoving : undefined, touches: () => this.lastTouched });
    }
    const at = this.tour.next(now);
    if (!at) return;
    racer.op(`A ${at.section} ${hex3(at.position)} ${hex3(at.forward)} ${hex3(at.up)} ${hex3(at.velocity)} ${at.lap} ${hex(at.completed)}`);
    world.warpRouteToSection(physics, at.section);
    world.routeStates.set(physics, { ...world.getRouteState(physics), lap: at.lap, completedDistance: f32(at.completed), distance: f32(at.completed) });
    physics.completeCheckpointPose({ position: at.position, forward: at.forward, up: at.up }, true);
    physics.restoreResetInteraction();
    physics.body.linearVelocity = { ...at.velocity };
    local.coordinator.synchronizePositionAnchor();
  }

  /** Where the driver looks instead of along the route. */
  get aim(): { x: number; z: number } | undefined { return this.city?.aim ?? this.tour?.aimAt; }

  traceMore(put: (name: string, value: number | boolean) => void, racer: any): void {
    const { local } = racer, rows = { put };
    traceTrack(rows, this.track, this.track.traps?.field);
    traceRace(rows, { vehicle: racer.physics, warp: local.warpNext, coordinator: local.coordinator, resetState: local.resetState, lowSpeedAt: local.lowSpeedResetStartedAtMs,
      lapTiming: local.lapTiming, teleports: this.teleports, resets: racer.resets, traps: this.traps }, this.track, true);
    this.city?.trace(put);
  }

  /** Where the web's own code gives up its race stops with a message; the ticks before it still count. */
  stop(error: Error, ticks: number): boolean { this.stopped = `tick ${ticks}: ${error.message}`; return refusal(error) && ticks >= 500; }
  private stopped: string | undefined;

  coverage(): unknown {
    const { seen, tour } = this;
    return { kart: this.itemId, number: this.number, stopped: this.stopped, reached: tour?.numbers() ?? {}, city: this.city?.seen, failed: tour?.failed ?? [], left: tour?.waiting.length ?? -1,
      eventHits: this.track.hits.events, teleports: this.teleports, trapHits: this.traps.hits, trapped: seen.trapped, onMoving: seen.onMoving, movingWithVelocity: seen.movingFast, warpPhases: [...seen.warpPhases] };
  }
}
