// Synchronous eight-kart experiment, intentionally separate from the production solo trainer.
import { KartEnv, type Keys } from "./kartenv";
import { buildTrackInfo, RlEnv } from "./kartrl";
import { pairResponse, clientRotation, toClient, toWeb } from "upstream:kart-pair";
import { computeCatchupScales, SlipstreamBoost } from "./src/multiplayer/race-driving-scales.ts";

const neutralCatchup = () => ({ gap: 0, drag: 1, steering: 1 });

/** Freeze route progress before any kart advances. Finished/retired cars cannot be the leader. */
export class PackCatchup {
  readonly states = Array.from({ length: 8 }, neutralCatchup);
  readonly affectedTicks = Array(8).fill(0);
  readonly minDrag = Array(8).fill(1);
  readonly maxGap = Array(8).fill(0);

  update(envs: readonly KartEnv[], enabled: boolean): void {
    const distances = envs.map(env => env.world.getRouteState(env.v).distance);
    const peers = distances.flatMap((distance, slot) => !envs[slot].done &&
      Number.isFinite(distance) && distance >= 0 ? [{ progress: { distance } }] : []);
    envs.forEach((env, slot) => {
      const distance = distances[slot];
      const scales = !enabled || env.done ? neutralCatchup() : computeCatchupScales(distance, peers);
      const gap = !enabled || env.done || !Number.isFinite(distance) || distance < 0 ? 0
        : Math.fround(Math.max(0, Math.max(distance, ...peers.map(peer => peer.progress.distance)) - distance));
      this.states[slot] = { gap, drag: scales.drag, steering: scales.steering };
      if (scales.drag < 1) this.affectedTicks[slot]++;
      this.minDrag[slot] = Math.min(this.minDrag[slot], scales.drag);
      this.maxGap[slot] = Math.max(this.maxGap[slot], gap);
    });
  }

  clearSlot(slot: number): void { this.states[slot] = neutralCatchup(); }
}

export class PackSlipstreams {
  readonly states = Array.from({ length: 8 }, () => new SlipstreamBoost());
  readonly counts = Array(8).fill(0);
  readonly multipliers = Array(8).fill(1);
  readonly events: { slot: number; raceMs: number; multiplier: number }[] = [];
  private vehicles: any[] = [];

  /** All peers are captured before any car receives a scale or advances physics. */
  update(envs: readonly KartEnv[], raceMs: number, enabled: boolean,
    catchup: readonly { drag: number; steering: number }[] = []): void {
    const peers = envs.map((env, slot) => ({ playerId: String(slot),
      position: { ...env.v.body.position }, forward: { ...env.v.body.forward } }));
    envs.forEach((env, slot) => {
      const state = this.states[slot];
      if (!enabled || env.done || this.vehicles[slot] !== env.v) state.reset();
      this.vehicles[slot] = env.v;
      const wasActive = state.windowActive;
      const speed = Math.hypot(env.v.body.linearVelocity.x, env.v.body.linearVelocity.y,
        env.v.body.linearVelocity.z) * 3.6;
      const multiplier = !enabled || env.done ? 1 : state.update(env.now + env.tickMs,
        peers[slot].position, speed, peers.filter((_, other) => other !== slot && !envs[other].done),
        env.v.tuning.draftTick ?? 0, env.v.tuning.draftMulAccelFactor ?? 1);
      const scales = env.done ? neutralCatchup() : catchup[slot] ?? neutralCatchup();
      env.v.setMultiplayerDrivingScales({ catchupDrag: scales.drag, catchupSteering: scales.steering,
        draftAcceleration: multiplier, chargerDuration: 1 });
      this.multipliers[slot] = multiplier;
      if (!wasActive && state.windowActive) {
        this.counts[slot]++;
        this.events.push({ slot, raceMs, multiplier });
      }
    });
  }

  clearSlot(slot: number, env: KartEnv): void {
    this.states[slot].reset(); this.multipliers[slot] = 1;
    this.vehicles[slot] = env.v;
    env.v.setMultiplayerDrivingScales({ catchupDrag: 1, catchupSteering: 1,
      draftAcceleration: 1, chargerDuration: 1 });
  }
}

export interface CollisionBody {
  position: any; rotation: any; velocity: any; angularVelocity: any;
  mass: number; halfWidth: number; halfLength: number; scaleX: number; scaleY: number;
}

export function collisionBody(v: any): CollisionBody {
  const b = v.body, s = v.collisionShape, state = v.networkCollisionState();
  return { position: toClient(b.position), rotation: clientRotation(b.right, b.forward, b.up),
    velocity: toClient(b.linearVelocity), angularVelocity: toClient(b.angularVelocity),
    mass: v.tuning.mass, halfWidth: s.rawHalfWidth, halfLength: s.rawHalfLength,
    scaleX: state.scaleX, scaleY: state.scaleY };
}

/** Read all bodies first; compute every response before mutating any kart. */
export function resolvePackCollisions(envs: readonly KartEnv[], enabled = true,
  onImpact?: (slot: number, strength: number) => void): number {
  if (!enabled) return 0;
  const bodies = envs.map(env => !env.done && env.v.networkCollisionState().active ? collisionBody(env.v) : undefined);
  const pending: { slot: number; kart: any; response: any }[] = [];
  let contacts = 0;
  for (let i = 0; i < envs.length; i++) for (let j = i + 1; j < envs.length; j++) {
    if (!bodies[i] || !bodies[j]) continue;
    // Neutral balance/cadence: no network latency or channel-specific collision multiplier.
    const first = pairResponse(bodies[i], bodies[j], 1);
    const second = pairResponse(bodies[j], bodies[i], 1);
    if (first || second) contacts++;
    if (first) pending.push({ slot: i, kart: envs[i].v, response: first });
    if (second) pending.push({ slot: j, kart: envs[j].v, response: second });
  }
  for (const { slot, kart, response } of pending) {
    kart.applyKartPairResponse(toWeb(response.linear), toWeb(response.angular), response.strength);
    if (response.strength > 0) onImpact?.(slot, response.strength);
  }
  return contacts;
}

export class RaceProbe {
  readonly envs: KartEnv[];
  ticks = 0;
  contacts = 0;
  readonly kartImpacts: { slot: number; strength: number }[] = [];
  readonly draft = new PackSlipstreams();
  readonly catchup = new PackCatchup();
  constructor(readonly shared: KartEnv, readonly collisions = true, readonly slipstream = false,
    readonly catchupEnabled = true, count = 8) {
    if (!Number.isInteger(count) || count < 1 || count > 8) throw Error("A race needs 1–8 karts");
    this.envs = Array.from({ length: count }, () => new KartEnv({ track: "", param: "", laps: shared.laps, share: shared }));
    this.envs.forEach((env, slot) => env.reset(undefined, slot));
  }

  step(keys: readonly Keys[]): void {
    if (keys.length !== this.envs.length)
      throw Error(`A shared race needs exactly ${this.envs.length} simultaneous inputs`);
    this.kartImpacts.length = 0;
    this.catchup.update(this.envs, this.catchupEnabled);
    this.draft.update(this.envs, (this.ticks + 1) * this.shared.tickMs, this.slipstream, this.catchup.states);
    for (let i = 0; i < this.envs.length; i++) {
      const vehicle = this.envs[i].v;
      this.envs[i].step(keys[i]);
      // KartEnv replaces the vehicle on a checkpoint reset. Clear its trail/active window too.
      if (this.envs[i].done || this.envs[i].v !== vehicle) {
        this.draft.clearSlot(i, this.envs[i]);
        this.catchup.clearSlot(i);
      }
    }
    this.contacts += resolvePackCollisions(this.envs, this.collisions,
      (slot, strength) => this.kartImpacts.push({ slot, strength }));
    this.ticks++;
    for (const env of this.envs) {
      const b = env.v.body;
      if (![b.position.x, b.position.y, b.position.z, b.linearVelocity.x, b.linearVelocity.y,
        b.linearVelocity.z, b.angularVelocity.x, b.angularVelocity.y, b.angularVelocity.z].every(Number.isFinite))
        throw Error(`Non-finite kart state at tick ${this.ticks}`);
    }
  }
}

/**
 * One kart driven through the trainer's own RlEnv: same observation, action
 * decoding and stall/reverse/creep termination as a timed evaluation.  The
 * eight-kart RaceProbe above stays a separate experiment.
 */
export class FaithfulSolo {
  readonly rl: RlEnv;
  /** The action the last step() really drove with (after the finish drift guard and the Link guard). */
  action = 0;

  constructor(readonly shared: KartEnv, repeat: number, finishDriftGuard: boolean,
    finishAware = true, equalBranches = false, noLink = false) {
    this.rl = new RlEnv(shared, buildTrackInfo(shared, equalBranches), {
      repeat,
      maxSteps: Math.trunc(300 / (repeat * 0.016)),
      officialProb: 1,
      rng: () => 0.5,
      finishAware,
      finishDriftGuard,
      noLink,
    });
    this.rl.reset(true);
  }

  get env(): KartEnv { return this.rl.env; }
  get ticks(): number { return Math.round((this.env.now - this.env.startAt) / this.env.tickMs); }
  get outcome(): number { return this.rl.outcome; }
  get raceMs(): number { return this.rl.raceMs; }
  get done(): boolean { return this.outcome !== 0; }

  /** Advance one decision; true when the trainer's evaluator would end the race. */
  step(action: number): boolean {
    // RlEnv.step() applies the guards; keep what it really drove with for the replay's key record.
    const [, done] = this.rl.step(action);
    this.action = this.rl.lastAction;
    return done !== 0;
  }
}
