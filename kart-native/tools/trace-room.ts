// The web's side of the modes "room" and "rooms" (tests/tracks/run.py): the races of trace-multi.ts against what the client of
// a room race works with. After every tick the structs it shows, sounds and reports (KcRaceState, KcState, KcTrackState,
// KcSoundState, the lap times), each value from where the web's race presenter takes it; and the keys as kc_race_keys takes them.
//   node trace-room.mjs <scenario.json> <out folder>     as trace-multi.mjs
// Script lines of its own: s = these columns follow in every row; y held = kc_race_keys, for K; q kart = kc_city_kart with the
// part of that kart, which lies beside the script; x message = in this tick the web's physics gives up the race.
// In a scenario: `changes`, the karts a city changes to, one after the other; `over`, a step (from, to) the karts take again and again.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { DrivingAction as A } from "@head/input/driving-input.ts";
import { applyPresenterWarpActions } from "@head/multiplayer/race-presenter-actions.ts";
import { GameMotionEncoder } from "@head/multiplayer/payload.ts";
import { roadSound } from "@head/resources/track-road-descriptor.ts";
import { KartEnv } from "./kartenv";
import { putShown, ShownCounts, type Heard } from "./shown-columns";
import { refusal } from "./track-plan";
import { Digest, f32, kartParts, putDigest, random, type Point } from "./web-race";

/** KcKey, in the order in which the plugin takes keys that change in one tick. The reset key comes last (kc_rescue). */
const KEYS: readonly number[] = [A.Forward, A.Reverse, A.SteerLeft, A.SteerRight, A.Drift, A.UseItemOrBooster, A.GaugeState, A.ReorderItems];
const order = ({ action }: { action: number }): number => KEYS.indexOf(action) + 1 || 99;
/** KcRaceEvent of what the lifecycle says; the others are in Racer.events. */
const EVENTS: Record<string, number> = { "prepare-countdown": 1, "count-go": 16, lap: 32, "final-lap": 64, "natural-finish": 128, "forced-finish": 256, "finish-effect": 512, raceover: 1024, "publish-result": 2048 };
const eventOf = (action: { kind: string; step?: number }): number => action.kind === "countdown" ? 1 << action.step! : EVENTS[action.kind] ?? 0;

const { players, changes = [], speed = 7, over }: { players: { slot?: number }[]; changes?: number[]; speed?: number; over?: { section: number; from: Point; to: Point } } = JSON.parse(readFileSync(process.argv[2]!, "utf8"));
type Put = (name: string, value: number | boolean) => void;
/** KcGiantVisual::kind */
const VISUALS = ["press", "reset", "scale", "stage"];

/** One racer's presenter, as far as the client has one: it takes the race's single events with every picture. */
class Presenter {
  private readonly counts = new ShownCounts(); private heard!: Heard;
  private events = 0; private hits = 0; private against = ""; private gaugeFullAt: number | undefined; private readonly lapMs: number[] = []; private changed = 0;
  /** race-presenter-actions.ts */
  private readonly warp: any;
  /** A giant race: what goes to the service, and what every giant shows. */
  private packets: number[][] = []; private visuals: number[][] = []; private giants: any[] = [];

  constructor(private readonly env: any, private readonly racer: any) {
    const { local, physics, coordinator } = racer, { remotes } = coordinator;
    this.warp = { runtime: { local }, warpHudHidden: false, warpCameraFrozen: false, drive: { reset() {} } };
    const { drive, draw, trace, save, op, tick } = racer;
    let early: string[] = [];
    racer.drive = (clock: number, startAt: number) => {
      this.events = this.hits = 0; const later = [...racer.later];
      drive.call(racer, clock, startAt); racer.batch.sort((a: any, b: any) => order(a) - order(b)); early = [...later, ...racer.tickOps];
    };
    racer.tick = (clock: number, startAt: number) => {
      try { tick.call(racer, clock, startAt); } catch (error) {
        // The tick in which the web gives up has a script, but no row. What cannot be sent is no fault of the physics: both sides end before it.
        if (refusal(error) && error !== unsent) { racer.trace = () => {}; racer.write(early); racer.rows.pop(); racer.script.push(`x ${(error as Error).message}`); }
        throw error;
      }
    };
    racer.draw = (now: number, actions: any[]) => { for (const action of actions) this.events |= eventOf(action); draw.call(racer, now, actions); this.present(); };
    racer.trace = () => { trace.call(racer); this.columns(env.put); };
    racer.save = () => { racer.script = ["s", ...this.held(racer.script)]; save.call(racer); };
    racer.op = (line: string) => op.call(racer, line === "q" ? this.change() : line);
    const bodies = remotes.forEachCollisionBody.bind(remotes), pair = physics.applyKartPairResponse, laps = local.lapTiming, timed = laps.update.bind(laps);
    remotes.forEachCollisionBody = (now: number, visit: (...given: any[]) => void) => bodies(now, (body: unknown, scale: number, id: string) => { this.against = id; visit(body, scale, id); });
    physics.applyKartPairResponse = (...given: unknown[]) => { const index = Number(this.against.slice(7)); this.hits |= 1 << (players[index]!.slot ?? index); pair(...given); };
    const { giant } = physics, startAt = () => local.clockOriginMs + local.lifecycle.startAtMs;
    if (giant) {
      const sent = giant.consumePackets.bind(giant);
      giant.consumePackets = () => { const out = sent(); this.packets.push(...out.map((packet: any) => [packet.main, packet.extra, packet.status])); return out; };
      this.giants = [giant, ...players.flatMap((_, index) => remotes.giant(`player-${index}`) ?? [])];
      this.giants.forEach((one, number) => { const shown = one.consumeVisuals.bind(one);
        one.consumeVisuals = () => { const out = shown(); this.visuals.push(...out.map((visual: any) => [number, VISUALS.indexOf(visual.kind), visual.cells ?? 0, visual.atMs - startAt()])); return out; }; });
    }
    laps.update = (now: number, lap: number) => { const from = laps.lapStartedAtMs, done = timed(now, lap); if (done) this.lapMs.push(now - from); return done; };
  }

  /** The keys of a K line as the set that is held from then on. */
  private held(script: string[]): string[] {
    let held = 0;
    return script.map(line => {
      if (line === "C") held = 0;
      if (!line.startsWith("K ")) return line;
      const [, , ...pairs] = line.split(" ").map(Number);
      for (let at = 0; at < pairs.length; at += 2) { const bit = 1 << KEYS.indexOf(pairs[at]!); held = pairs[at + 1] ? held | bit : held & ~bit; }
      return `y ${held}`;
    });
  }

  /** city-local-kart.ts loadLocalKart: another kart from the garage. */
  private change(): string {
    if (!changes.length) return "q";
    const kart = changes[this.changed++ % changes.length]!, parts = kartParts(fileURLToPath(new URL(".", import.meta.url)), kart, speed);
    this.racer.vehicle = { physicsParams: parts.physicsParams, collisionShape: parts.collisionShape };
    Object.assign(this.env, { itemId: parts.itemId, profile: parts.profile, visual: parts.profile.visual });
    return `q ${kart}`;
  }

  private present(): void {
    const { racer } = this, now = Math.trunc(racer.now) >>> 0;
    applyPresenterWarpActions(this.warp);
    if (racer.events & 16384) this.gaugeFullAt = now;
  }

  private columns(put: Put): void {
    const { env, racer, counts, warp } = this, { physics, local } = racer, { track, traps } = env, { lifecycle: life, resetState: reset, warpNext, lapTiming: laps } = local;
    const now = Math.trunc(racer.now) >>> 0, rows = { put }, { landingMotionTrigger, landingShockAudioStrength } = physics.driveCameraRuntime(), { vx, vy, vz } = physics.state, road = physics.wheels.roadDescriptor;
    // Only now, after the columns of trace-multi.ts, which see them too.
    this.heard = { crash: physics.consumeCollisionAudioStrength(), scrape: physics.consumeSteeringCollisionAudioGain(), landed: landingMotionTrigger, landing: landingShockAudioStrength, road: road ? roadSound(road) : undefined, speed: Math.hypot(vx, vy, vz) };
    counts.motions(physics.runtime); counts.crash += Number(physics.consumeCrashEffectRequest()); counts.effects += physics.consumeTrackEventEffectRequests().length;
    counts.full += Number(!!(racer.events & 8192)); counts.kept += Number(physics.consumeTimeAttackTachometerGaugePreserve()); counts.boosters += Number(physics.consumeTimeAttackTachometerNormalBooster() !== undefined);
    counts.teleports = env.teleports; counts.resets = racer.resets;
    const events = this.events | racer.events, startAt = local.clockOriginMs + life.startAtMs, over = life.state >= 3, elapsed = local.elapsedMs(racer.now), raceMs = !local.scheduled ? 0 : over ? elapsed : Math.trunc(racer.now) - startAt;
    putShown(rows, { vehicle: physics, track, counts, heard: this.heard, warpNext, warpAgeMs: now - warpNext.startMs, reset, traps, animation: racer.animation, now, raceMs, finished: local.naturallyFinished,
      finishMs: local.naturallyFinished ? life.finishedElapsedMs : 0, events, racing: life.state === 2, warpHudHidden: warp.warpHudHidden });
    const race: Put = (name, value) => put(`race.${name}`, value), progress = local.raceProgress(), visible = local.resetVisible(now), resetAge = reset.phase ? reset.startMs ? now - reset.startMs : 0 : -1, gauges = physics.timeAttackTachometerGauges(), locked = physics.timeAttackSpeedSlotWindowStartMs();
    put("shown.track.resetVisible", visible);
    race("phase", life.state); race("countdownStep", life.countdownStep); race("events", events); race("raceMs", raceMs); race("finished", local.naturallyFinished); race("finishMs", over ? elapsed : 0);
    race("lap", progress.lap); race("laps", env.world.data.lapTarget); race("distance", f32(progress.distance)); race("resetPhase", reset.phase); race("resetVisible", visible); race("suspended", reset.phase !== 0);
    race("startBoosted", local.startBoosted); race("boosterCount", physics.timeAttackResultCounts().boosterCount); race("bestLapMs", laps.bestLapMs); race("lapStartMs", laps.timedLap ? laps.lapStartedAtMs - life.startAtMs : 0);
    race("teamGauge", f32(gauges.teamRatio)); race("teamSlotsLeftMs", locked < 0 ? 0 : Math.max(0, locked + 1000 - now)); race("teamGaugeFullAgeMs", this.gaugeFullAt === undefined ? -1 : now - this.gaugeFullAt); race("resetAgeMs", resetAge);
    race("kartHits", this.hits); race("kartHitStrength", f32(racer.hitStrength)); race("distance64", progress.distance);
    const times = new Digest(); for (const ms of this.lapMs) times.mix(ms);
    race("lapTimes", this.lapMs.length); putDigest(rows, "race.lapTimes", times);
    for (const giant of this.giants) giant.consumeVisuals();
    for (const [name, list] of [["packets", this.packets], ["visuals", this.visuals]] as const) {
      const all = new Digest(); for (const one of [...list].sort((a, b) => name === "visuals" ? a[0]! - b[0]! : 0)) for (const value of one) all.mix(value);
      race(name, list.length); putDigest(rows, `race.${name}`, all);
    }
    this.packets = []; this.visuals = [];
  }
}

let unsent: unknown;
const { encode } = GameMotionEncoder.prototype;
GameMotionEncoder.prototype.encode = function(...given) { try { return encode.apply(this, given); } catch (error) { unsent = error; throw error; } };

/** In the place of a Tour: nothing but the one step, a little differently every time. */
class Over {
  readonly failed = []; readonly waiting = []; readonly numbers = () => ({}); readonly check = (): void => {};
  private readonly chance = random(97); private at = 0;
  next(now: number): unknown {
    if (now < this.at) return undefined;
    this.at = now + 160;
    const { section, from, to } = over!, { chance } = this, away = (metres: number) => (chance() - 0.5) * metres, way = { x: to.x - from.x + away(0.3), z: to.z - from.z + away(0.3) }, length = Math.hypot(way.x, way.z), speed = 20 + chance() * 50;
    const forward = { x: f32(way.x / length), y: 0, z: f32(way.z / length) }, back = chance() * 3;
    return { section, position: { x: f32(from.x + away(0.6) - forward.x * back), y: f32(from.y), z: f32(from.z + away(0.6) - forward.z * back) }, forward, up: { x: 0, y: 1, z: 0 }, velocity: { x: f32(forward.x * speed), y: 0, z: f32(forward.z * speed) }, lap: 1, completed: 0 };
  }
}

const own = KartEnv.prototype as any, { attach, traceMore } = own;
own.attach = function(racer: any): void { attach.call(this, racer); if (over) this.tour = new Over(); new Presenter(this, racer); };
own.traceMore = function(put: Put, racer: any): void { this.put = put; traceMore.call(this, put, racer); };
await import("./trace-multi");
