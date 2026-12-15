// RL view of KartEnv. Everything here is map-independent: the observation is the car state,
// the next few route gates in the car frame and a boundary lidar; the reward is progress
// between the track's own gates. No human reference line is used.
import { KartEnv, type Keys } from "./kartenv";
import { decodeAction, encodeAction, steerObservation } from "./action-space";
import { applyFinishDriftDistanceGuard, buildFinishContext, finishContext, FINISH_OBS_DIM, OBS_V2_DIM } from "./finish-context";
import { ExceedRewardTracker } from "./exceed-reward";
import { rayGridFor, type RayGrid } from "./ray-grid";
import { shortestBranchForks, type BranchFork } from "./route-shortcuts";
import type { KsvReference, KsvStart } from "./ksv-reference";
import { advanceReverseGuard } from "./reverse-guard";
import { FAILURE_SECONDS, KMH_PER_SECOND_LOST, RESCUE_SECONDS, type WeakSpots } from "./weak-spots";
import { RaceTelemetry } from "./race-telemetry";
export { N_ACTIONS } from "./action-space";

interface Vec { x: number; y: number; z: number }
interface Gate { c: Vec; n: Vec }

export const N_GATES = 5;
const RAY_DEG = [-90, -60, -40, -25, -12, 0, 12, 25, 40, 60, 90];
const RAY_COS = RAY_DEG.map(d => Math.cos(d * Math.PI / 180));
const RAY_SIN = RAY_DEG.map(d => Math.sin(d * Math.PI / 180));
const RAY_RANGE = RAY_DEG.map(d => Math.abs(d) >= 60 ? 30 : 80);
const RAY_STEPS = [2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 8, 8, 8];
const CAR_DIM = 33;
export const OBS_DIM = CAR_DIM + N_GATES * 5 + RAY_DEG.length * 2;
// steer(none,left,right,both) x accel(none,forward,back) x drift x booster x exceed = 96.

export const OUTCOME = { running: 0, finished: 1, fell: 2, stuck: 3, noProgress: 4, truncated: 5 } as const;

const REWARD_PER_M = 0.05, WALL_PENALTY_M = 0.4, FALL_PENALTY = 5, STALL_PENALTY = 3;
// A fall that the game rescues is free today, so diving into a pit costs
// nothing as long as the rescue puts the kart back on the road.  Charge it,
// and end the episode once a kart keeps falling at the same place.
const RESCUE_PENALTY_M = 2.5, RESCUE_LIMIT = 3;
// Reversing a little is how a stuck kart recovers; reversing far is not.
const REVERSE_LIMIT_M = 40;
// Time limits are physics ticks (16 ms) so they mean the same game time at any decision rhythm.
// 300 ticks = 4.8 s without a metre of new progress ends the episode.
const STALL_TICKS = 300, FALL_PROBE_M = 30;
// A kart that grinds along a wall can keep resetting the "no new best" timer
// while gaining a few centimetres, so check real progress over a longer window.
const CREEP_TICKS = 600, CREEP_MIN_M = 20;
// A jump can leave every road surface outside the 30 m probe briefly.
// 120 ticks = 1.92 s: enough for a jump,
// without making a genuinely falling episode hold up evaluation for seconds.
const MISSING_GROUND_GRACE_TICKS = 120;
// Wall penalties were tuned per 32 ms decision; they are charged per 2 ticks of contact at any rhythm.
const PENALTY_TICKS = 2;

/** Decisions that cover `ticks` physics ticks when each decision holds its keys for `repeat` ticks. */
export function decisionsFor(ticks: number, repeat: number): number {
  return Math.ceil(ticks / Math.max(1, repeat));
}

export interface TrackInfo {
  finish?: ReturnType<typeof buildFinishContext>;
  gateIn: Gate[]; gateOut: Gate[]; next: number[]; chord: number[]; lapLength: number;
  /** Cumulative chord distance at the start of each main-loop section; branch sections stay NaN. */
  sectionDistance?: number[];
  /** One full main-loop length in the same section lengths route.distance uses. */
  lapDistance?: number;
  starts: { section: number; position: Vec; forward: Vec }[];
  /** Temporary map-specific preview of the known R02 jump, kept in an existing observation slot. */
  jumpHint?: number[];
  branchProgress?: { metres: number[]; exits: number[][] };
  /** Native forks and the outgoing branch with the shortest remaining route to the finish. */
  shortcutForks?: BranchFork[];
  /** Starts on a fork or its immediate precursor, used for mixed shortcut practice. */
  shortcutStarts?: { section: number; position: Vec; forward: Vec }[];
}

// Give a parallel route the same total progress as the primary route between
// fork and merge. Keep the physical gates and observation lookahead unchanged.
export function equalizeBranchProgress(exits: number[][], chord: number[], loop: number[]): NonNullable<TrackInfo["branchProgress"]> {
  const main = new Set(loop), used = new Set<number>(), metres = chord.slice();
  const unsupported = () => { throw new Error("Equal branch progress requires disjoint alternatives that join the main loop"); };
  let branches = 0;
  for (const fork of loop) {
    for (const first of exits[fork].slice(1)) {
      const alternate: number[] = [];
      let merge = first;
      while (!main.has(merge)) {
        if (used.has(merge) || exits[merge]?.length !== 1) unsupported();
        used.add(merge);
        alternate.push(merge);
        merge = exits[merge][0];
      }
      let mainLength = 0, s = exits[fork][0], n = 0;
      while (s !== merge && s !== fork && n++ < loop.length) {
        mainLength += chord[s];
        s = exits[s][0];
      }
      const alternateLength = alternate.reduce((total, i) => total + chord[i], 0);
      if (s !== merge || merge === fork || !(mainLength > 0 && alternateLength > 0)) unsupported();
      for (const i of alternate) metres[i] = chord[i] * mainLength / alternateLength;
      branches++;
    }
  }
  if (branches === 0) unsupported();
  return { metres, exits };
}

const dot = (a: Vec, b: Vec) => a.x * b.x + a.y * b.y + a.z * b.z;

function floorY(surface: any, x: number, yTop: number, z: number, depth: number): number {
  const f = surface.queryBest({ x, y: yTop, z }, { x: 0, y: -depth, z: 0 }, false);
  return f <= 1 ? yTop - depth * f : NaN;
}

export function buildTrackInfo(env: KartEnv, equalBranches = false): TrackInfo {
  const sections: any[] = env.road.sections, surface = env.world.surface;
  const cache = new Map<any, Gate>();
  const gate = (g: any): Gate => {
    let known = cache.get(g);
    if (known) return known;
    const pts: Vec[] = [...g.triangles[0], ...g.triangles[1]];
    const xs = pts.map(p => p.x), ys = pts.map(p => p.y), zs = pts.map(p => p.z);
    const x = (Math.min(...xs) + Math.max(...xs)) / 2, z = (Math.min(...zs) + Math.max(...zs)) / 2;
    const low = Math.min(...ys);
    const road = floorY(surface, x, low + 12, z, 30);
    const len = Math.hypot(g.normal.x, g.normal.y, g.normal.z) || 1;
    known = { c: { x, y: Number.isNaN(road) ? low : road, z }, n: { x: g.normal.x / len, y: g.normal.y / len, z: g.normal.z / len } };
    cache.set(g, known);
    return known;
  };
  const gateIn = sections.map(s => gate(s.incoming[0].gate));
  // A branch's terminal sections have no outgoing edge. They are off the main loop
  // (the lap closes without them), so give them a self-referential no-op gate/next:
  // chord becomes 0 and they contribute nothing, instead of crashing on [0].gate.
  const gateOut = sections.map(s => gate((s.outgoing[0] ?? s.incoming[0]).gate));
  const next = sections.map((s, i) => (s.outgoing[0]?.section ?? i) as number);
  const chord = sections.map((_, i) => Math.hypot(gateOut[i].c.x - gateIn[i].c.x, gateOut[i].c.y - gateIn[i].c.y, gateOut[i].c.z - gateIn[i].c.z));
  let lapLength = 0;
  const loop: number[] = [];
  for (let s = env.road.firstSection, guard = 0; guard <= sections.length; guard++) {
    loop.push(s); lapLength += chord[s]; s = next[s];
    if (s === env.road.firstSection) break;
  }
  const sectionDistance = new Array<number>(sections.length).fill(NaN);
  let cumulative = 0;
  for (const s of loop) { sectionDistance[s] = cumulative; cumulative += sections[s]!.length; }
  // Branch sections are off the main loop, but the engine's section table still
  // carries a distance for the ones it walks (and the KSV projection uses the
  // same axis).  Give the rest one from their upstream section so practice
  // episodes keep a usable route progress on a shortcut too.
  sections.forEach((s, i) => { if (Number.isNaN(sectionDistance[i]!) && Number.isFinite(s.distance)) sectionDistance[i] = s.distance; });
  for (let pass = 0; pass <= sections.length; pass++) {
    let grew = false;
    sections.forEach((s, i) => {
      const base = sectionDistance[i]!;
      if (Number.isFinite(base)) {
        for (const edge of s.outgoing ?? []) {
          const t = edge.section as number;
          if (Number.isNaN(sectionDistance[t]!)) { sectionDistance[t] = base + s.length; grew = true; }
        }
      }
      // A dead-end stub has no outgoing edge; take the furthest upstream value.
      if (Number.isNaN(sectionDistance[i]!)) {
        let best = NaN;
        for (const edge of s.incoming ?? []) {
          const from = edge.section as number, d = sectionDistance[from]!;
          if (!Number.isFinite(d)) continue;
          const at = d + sections[from]!.length;
          best = Number.isNaN(best) ? at : Math.min(best, at);
        }
        if (!Number.isNaN(best)) { sectionDistance[i] = best; grew = true; }
      }
    });
    if (!grew) break;
  }
  const starts: TrackInfo["starts"] = [];
  for (const s of loop) {
    const g = gateIn[s], h = Math.hypot(g.n.x, g.n.z);
    if (h < 0.5) continue;
    const forward = { x: g.n.x / h, y: 0, z: g.n.z / h };
    const x = g.c.x + forward.x * 4, z = g.c.z + forward.z * 4;
    const y = floorY(surface, x, g.c.y + 4, z, 10);
    const ahead = floorY(surface, x + forward.x * 10, g.c.y + 5, z + forward.z * 10, 12);
    if (Number.isNaN(y) || Number.isNaN(ahead)) continue;
    starts.push({ section: s, position: { x, y, z }, forward });
  }
  const info: TrackInfo = { gateIn, gateOut, next, chord, lapLength, sectionDistance, lapDistance: cumulative, starts,
    finish: buildFinishContext(sections, env.road.firstSection) };
  info.shortcutForks = shortestBranchForks(sections, env.road.firstSection);
  const shortcutSections = new Set<number>();
  for (const fork of info.shortcutForks) {
    shortcutSections.add(fork.section);
    sections.forEach((section, index) => {
      if (section.outgoing.some((edge: { section: number }) => edge.section === fork.section))
        shortcutSections.add(index);
    });
  }
  info.shortcutStarts = starts.filter(start => shortcutSections.has(start.section));
  const headings = loop.map(i => Math.atan2(gateOut[i]!.c.z - gateIn[i]!.c.z,
    gateOut[i]!.c.x - gateIn[i]!.c.x));
  let lastTurn = -1;
  for (let i = 0; i < loop.length; i++) {
    const previous = headings[(i + loop.length - 1) % loop.length]!;
    const delta = Math.abs(Math.atan2(Math.sin(headings[i]! - previous), Math.cos(headings[i]! - previous)));
    if (delta > 0.12) lastTurn = i;
  }
  if (lastTurn >= 0) {
    const guard = new Set<number>();
    for (let i = lastTurn + 1; i < loop.length; i++) guard.add(loop[i]!);
    info.finishDriftGuard = guard;
  }
  if (env.trackId.toLowerCase() === "northeu_r02") {
    // The DJ strip is in section 35; expose an early cue one section before it.
    info.jumpHint = sections.map((_, i) => i === 34 ? 0.5 : i === 35 ? 1 : 0);
  }
  if (equalBranches) {
    const exits = sections.map(s => s.outgoing.map((e: { section: number }) => e.section));
    info.branchProgress = equalizeBranchProgress(exits, chord, loop);
  }
  return info;
}

/** The engine's id for an ordinary booster in a speed slot (driving/booster-state.ts). */
const BOOSTER_SLOT = 6;

export interface RlOptions {
  /** Practice starts face opposite the route so holding reverse moves along the route. */
  reverseStart?: boolean;
  finishAware?: boolean;
  finishDriftGuard?: boolean;
  repeat: number; maxSteps: number; officialProb: number; rng: () => number;
  /** Metres of progress credited for filling the drift gauge once (0 = progress is the only reward). */
  gaugeReward?: number;
  /** Metres of progress credited when a mini-boost starts (0 = off). */
  miniBoostReward?: number;
  /** Metres of progress per km/h of exceed speed gain above the minimum threshold (0 = off). */
  lowSpeedExceedReward?: number;
  /** Metres of progress taken off for every decision that touches a wall (0.4 when not given). */
  wallPenalty?: number;
  /** Practice starts begin in mid-race conditions (moving, some gauge, up to two boosters in stock) instead of at rest. */
  flyingStart?: boolean;
  /** When set, practice starts use only this section (instead of a random one). Official starts are unaffected. */
  startSection?: number;
  /** Extra wall cost applied only when a collision touches one of these route sections. */
  localWallPenalty?: number;
  localSectionStart?: number;
  localSectionEnd?: number;
  /**
   * Metres of progress taken off for every km/h of speed lost in a decision that touches a wall (0 or absent = off).
   * wallPenalty charges per touching decision, and a head-on hit at 260 km/h touches for one decision only, so it cost
   * no more than brushing a wall. This one charges a hit by how hard it is; brushing a wall costs next to nothing.
   */
  wallSpeedPenalty?: number;
  /** Metres of progress credited once when a fork takes its shortest remaining branch (0 = off). */
  shortcutReward?: number;
  /** Metres of progress charged once when a fork takes any other branch (0 = off). */
  shortcutPenalty?: number;
  /** Share of practice resets that start on a shortcut fork or its precursor (0 = off). */
  shortcutPractice?: number;
  /** A real KSV run used as a pace and racing-line target (off when absent). */
  ksvReference?: KsvReference;
  /** Extra metres per metre gained against the reference at the same race time (0 = off). */
  ksvTimeReward?: number;
  /** Extra metres per metre driven near the reference line (0 = off). */
  ksvRouteReward?: number;
  /** Metres charged per metre of 3D path excess (ds3D - dPotential); negative excess (inner apex) earns a bonus (0 = off). */
  arcWastePenalty?: number;
  /** Scale for penalizing drift slip while nitro inventory is saturated (dynamic 2/3 maxSlots) or inefficient drag-drift > 0.45s (0 = off). */
  driftOverflowPenalty?: number;
  /** Scale for penalizing staying in physicsState=0 while holding >=1 nitro above 130 km/h (0 = off). */
  nitroIdlePenalty?: number;
  /** Metres-per-second pace opportunity cost charged per elapsed second to incentivize pure time minimization (0 = off). */
  timePenalty?: number;
  /** V17.0 extended 176-dim observation (default false -> legacy 160-dim). */
  obsV2?: boolean;
  /** V17.0 newest-first observation history stack length (default 1; V17 = 4). */
  histFrames?: number;
  /**
   * Share of practice resets that begin in a moment of the reference run: on its line, heading its way, at its
   * speed (0 or absent = off). The reward is unchanged; the policy simply gets to drive from where the reference was.
   */
  ksvStartProb?: number;
  /**
   * Share of practice resets that start shortly before the sections where this driver has been losing the most
   * time (0 or absent = off). The reward is unchanged; the trouble spots simply get driven more often.
   */
  weakStartProb?: number;
  /** The loss record weakStartProb draws from; one per env process, shared by its races. */
  weakSpots?: WeakSpots;
}

export class RlEnv {
  readonly obs: Float32Array;
  readonly frameObsDim: number;
  readonly histFrames: number;
  readonly env: KartEnv;
  steps = 0; progress = 0; outcome = 0; raceMs = 0; speedKmh = 0;
  /** Diagnostic only: the KSV part of the last decision's reward. */
  ksvReward = 0;
  /** Diagnostic only: whether each KSV term ran in the last decision. */
  ksvPaceOn = false; ksvLineOn = false;
  /** Diagnostic only: whether this episode began in a moment of the reference run, and how many did so far. */
  ksvStarted = false; ksvStartCount = 0;
  /** Diagnostic only: whether this episode began before a weak section, and how many did so far. */
  weakStarted = false; weakStartCount = 0;
  /** 驾驶体检 of the running episode (race-telemetry.ts); never rewarded. */
  readonly telemetry = new RaceTelemetry();
  private readonly surface: any;
  private readonly rays: Pick<RayGrid, "queryBest">;
  private base = 0; private section = 0; private potential = 0; private start = 0;
  private best = 0; private bestStep = 0; private official = false; private wall = false;
  private prev = [0, 0, 0, 0, 0];
  private gauge = 0; private boosters = 0; private miniBoostActive = false; private missingGroundSteps = 0;
  private shortcutBonus = 0;
  private lastRouteDistance = 0; private lastRaceMs = 0;
  private rescuesSeen = 0; private rescues = 0;
  private bestDistance = 0; private rescueGrace = 0; private guardLap = 0;
  private creepStep = 0; private creepProgress = 0;
  /** Practice-only ghost clock: reference time and env time at the same point. */
  private ksvAnchorMs = NaN; private ksvAnchorRaceMs = NaN;
  private readonly shortcutPreferred = new Map<number, number>();
  private readonly shortcutAwarded = new Set<string>();
  /** Lifetime shortcut diagnostics; intentionally survive episode resets. */
  readonly shortcutEntries = new Map<number, number>();
  readonly shortcutChoices = new Map<number, number>();
  private exceeding = false;
  private readonly exceedReward = new ExceedRewardTracker();
  private readonly a: Vec = { x: 0, y: 0, z: 0 }; private readonly b: Vec = { x: 0, y: 0, z: 0 };
  private readonly down7: Vec = { x: 0, y: -7, z: 0 }; private readonly downFall: Vec = { x: 0, y: -FALL_PROBE_M, z: 0 };

  constructor(shared: KartEnv, readonly info: TrackInfo, readonly options: RlOptions) {
    this.frameObsDim = options.obsV2 ? OBS_V2_DIM : FINISH_OBS_DIM;
    this.histFrames = Math.max(1, Math.trunc(options.histFrames ?? 1));
    this.obs = new Float32Array(this.frameObsDim * this.histFrames);
    this.env = new KartEnv({ track: "", param: "", laps: shared.laps, share: shared });
    this.surface = shared.world.surface;
    this.rays = rayGridFor(this.surface);
    for (const fork of info.shortcutForks ?? []) this.shortcutPreferred.set(fork.section, fork.preferred);
  }

  reset(forceOfficial?: boolean): Float32Array {
    const { rng } = this.options, { starts } = this.info;
    this.official = forceOfficial ?? (starts.length === 0 || rng() < this.options.officialProb);
    this.ksvStarted = false; this.weakStarted = false;
    if (this.official) this.env.reset();
    else if (this.resetOnReference()) { this.ksvStarted = true; this.ksvStartCount++; }
    else {
      // A pinned practice section narrows the pool to that section's start (if it has one).
      // No pin: identical to before. Pin to a section without a start: same random pool (safe fallback).
      const shortcutPractice = this.options.startSection === undefined && this.options.shortcutPractice &&
        this.info.shortcutStarts?.length && rng() < this.options.shortcutPractice;
      const pool = this.options.startSection === undefined
        ? shortcutPractice ? this.info.shortcutStarts! : starts
        : starts.filter((p: any) => p.section === this.options.startSection);
      const use = pool.length ? pool : starts;
      // 弱点路段多练: no draw at all unless the option is on, so runs without it keep their random sequence.
      const weak = this.options.weakStartProb && this.options.weakSpots && this.options.startSection === undefined &&
        !shortcutPractice && rng() < this.options.weakStartProb ? this.options.weakSpots.pick(rng) : -1;
      if (weak >= 0) { this.weakStarted = true; this.weakStartCount++; }
      const s = weak >= 0 ? starts[weak]! : use[Math.floor(rng() * use.length) % use.length]!;
      const side = (rng() * 2 - 1) * 2.5, turn = (rng() * 2 - 1) * 0.15;
      const rx = s.forward.z, rz = -s.forward.x;
      let x = s.position.x + rx * side, z = s.position.z + rz * side;
      let y = floorY(this.surface, x, s.position.y + 3, z, 7);
      if (Number.isNaN(y)) { x = s.position.x; z = s.position.z; y = s.position.y; }
      const c = Math.cos(turn), sn = Math.sin(turn);
      const direction = this.options.reverseStart ? -1 : 1;
      const forward = { x: direction * (s.forward.x * c + rx * sn), y: 0, z: direction * (s.forward.z * c + rz * sn) };
      this.env.resetAt(s.section, { position: { x, y, z }, forward, up: { x: 0, y: 1, z: 0 } });
      if (this.options.finishAware) {
        // Cover all race phases, including the final lap, without fabricating a finish.
        const route = this.env.world.getRouteState(this.env.v);
        this.env.world.routeStates.set(this.env.v, { ...route, lap: 1 + Math.floor(rng() * this.env.laps) });
      }
      if (this.options.flyingStart) {
        const v = this.env.v, uf1 = rng(), uf2 = rng(), uf3 = rng();
        const speedKmh = 180 + uf1 * 115, speed = speedKmh / 3.6, velocity = v.body.linearVelocity;
        velocity.x = forward.x * speed; velocity.y = 0; velocity.z = forward.z * speed;
        v.runtime.localForwardSpeed = Math.fround(speed);
        v.runtime.bodySpeed = Math.fround(speed);
        v.runtime.cachedDisplaySpeedKmh = Math.fround(speedKmh);
        v.state.forwardSpeed = v.runtime.localForwardSpeed;
        // The gauge and the booster stock live in the runtime; state.* only mirrors them.
        v.runtime.committedGauge = Math.fround(uf2 * 0.95 * Math.max(v.tuning.driftMaxGauge, 1));
        const instCap = Math.max(0, Number(v.tuning.instAccelGaugeLength) || 0);
        if (instCap > 0) {
          const uInst = (uf1 + uf2) >= 1 ? (uf1 + uf2) - 1 : (uf1 + uf2);
          v.runtime.instantGauge = Math.fround(uInst * 0.95 * instCap);
        }
        for (let k = Math.floor(uf3 * 3); k > 0; k--) {
          const empty = v.runtime.speedSlots.indexOf(-1);
          if (empty >= 0) v.runtime.speedSlots[empty] = BOOSTER_SLOT;
        }
        v.state.boostGauge = v.mainGaugeRatio();
        v.state.nitro = v.runtime.speedSlots.filter((slot: number) => slot === BOOSTER_SLOT).length;
      }
    }
    this.section = this.env.world.getRouteState(this.env.v).section;
    this.base = 0; this.steps = 0; this.outcome = 0; this.raceMs = 0; this.wall = false; this.missingGroundSteps = 0;
    this.ksvReward = 0;
    this.shortcutBonus = 0; this.shortcutAwarded.clear();
    this.ksvAnchorMs = NaN; this.ksvAnchorRaceMs = NaN;
    this.rescuesSeen = this.env.rescues; this.rescues = 0;
    this.rescueGrace = 0;
    this.creepStep = 0; this.creepProgress = 0;
    this.prev = [0, 0, 0, 0, 0];
    this.gauge = Math.min(this.env.v.state.boostGauge, 1); this.boosters = this.env.v.state.nitro;
    this.miniBoostActive = this.env.v.runtime.physicsState === 2;
    this.exceeding = !!this.env.v.runtime.instantAccelerationActive;
    this.exceedReward.reset(this.exceeding);
    this.potential = this.start = this.best = this.local(); this.bestStep = 0; this.progress = 0;
    const route = this.env.world.getRouteState(this.env.v);
    this.lastRouteDistance = route.distance;
    this.bestDistance = route.distance;
    this.guardLap = route.lap;
    this.lastRaceMs = this.env.now - this.env.startAt;
    this.telemetry.reset();
    this.observe();
    if (this.histFrames > 1) {
      const frame0 = this.obs.subarray(0, this.frameObsDim);
      for (let h = 1; h < this.histFrames; h++) this.obs.set(frame0, h * this.frameObsDim);
    }
    return this.obs;
  }

  /** Mid-race stock for a moving start: some gauge and up to two boosters. */
  private stockForFlyingStart(): void {
    const { rng } = this.options, v = this.env.v;
    // The gauge and the booster stock live in the runtime; state.* only mirrors them.
    v.runtime.committedGauge = Math.fround(rng() * 0.95 * Math.max(v.tuning.driftMaxGauge, 1));
    for (let k = Math.floor(rng() * 3); k > 0; k--) {
      const empty = v.runtime.speedSlots.indexOf(-1);
      if (empty >= 0) v.runtime.speedSlots[empty] = BOOSTER_SLOT;
    }
    v.state.boostGauge = v.mainGaugeRatio();
    v.state.nitro = v.runtime.speedSlots.filter((slot: number) => slot === BOOSTER_SLOT).length;
  }

  /**
   * Begin a practice episode in a moment of the reference run: on its line, heading its way, at its speed and on its
   * lap. Returns false (having placed nothing) when the option is off, the draw goes the other way, or the moment
   * has no road under it in this track build; the caller then makes an ordinary practice start.
   */
  private resetOnReference(): boolean {
    const share = this.options.ksvStartProb ?? 0, moments = this.options.ksvReference?.starts;
    if (!(share > 0) || !moments?.length) return false;
    const { rng } = this.options;
    if (rng() >= share) return false;
    const s: KsvStart = moments[Math.floor(rng() * moments.length) % moments.length]!;
    // A little spread around the recorded moment, so the policy learns the neighbourhood of the line, not one point.
    const side = (rng() * 2 - 1) * 0.75, turn = (rng() * 2 - 1) * 0.05, pace = 0.92 + rng() * 0.08;
    if (s.section >= this.info.gateIn.length) return false;
    const rx = s.fz, rz = -s.fx;
    let x = s.x + rx * side, z = s.z + rz * side;
    let y = floorY(this.surface, x, s.y + 3, z, 8);
    if (Number.isNaN(y)) { x = s.x; z = s.z; y = floorY(this.surface, x, s.y + 3, z, 8); }
    if (Number.isNaN(y)) return false;
    const c = Math.cos(turn), sn = Math.sin(turn);
    const forward = { x: s.fx * c + rx * sn, y: 0, z: s.fz * c + rz * sn };
    this.env.resetAt(s.section, { position: { x, y, z }, forward, up: { x: 0, y: 1, z: 0 } });
    const route = this.env.world.getRouteState(this.env.v);
    this.env.world.routeStates.set(this.env.v, { ...route, lap: Math.max(1, Math.min(this.env.laps, s.lap)) });
    const v = this.env.v, speed = s.speed * pace, velocity = v.body.linearVelocity;
    velocity.x = forward.x * speed; velocity.y = 0; velocity.z = forward.z * speed;
    this.stockForFlyingStart();
    return true;
  }

  private local(): number {
    const s = this.section, p = this.env.v.body.position, gi = this.info.gateIn[s]!, go = this.info.gateOut[s]!;
    const a = Math.max(0, (p.x - gi.c.x) * gi.n.x + (p.y - gi.c.y) * gi.n.y + (p.z - gi.c.z) * gi.n.z);
    const b = Math.max(0, (go.c.x - p.x) * go.n.x + (go.c.y - p.y) * go.n.y + (go.c.z - p.z) * go.n.z);
    return a + b > 1e-6 ? (this.info.branchProgress?.metres ?? this.info.chord)[s]! * a / (a + b) : 0;
  }

  private follow(): void {
    const route = this.env.world.getRouteState(this.env.v);
    const s = route.section;
    if (s === this.section) return;
    const from = this.section;
    const branch = this.info.branchProgress;
    if (branch) {
      if (branch.exits[this.section].includes(s)) this.base += branch.metres[this.section]!;
      else if (branch.exits[s].includes(this.section)) this.base -= branch.metres[s]!;
    } else if (this.info.next[this.section] === s) this.base += this.info.chord[this.section]!;
    else if (this.info.next[s] === this.section) this.base -= this.info.chord[s]!;
    const shortcutKey = `${route.lap}:${from}`;
    const preferred = this.shortcutPreferred.get(from);
    if (preferred !== undefined)
      this.shortcutChoices.set(from, (this.shortcutChoices.get(from) ?? 0) + 1);
    if (preferred === s) {
      this.shortcutEntries.set(from, (this.shortcutEntries.get(from) ?? 0) + 1);
    }
    if (preferred !== undefined && !this.shortcutAwarded.has(shortcutKey)) {
      this.shortcutAwarded.add(shortcutKey);
      if (preferred === s) {
        if (this.options.shortcutReward)
          this.shortcutBonus += REWARD_PER_M * this.options.shortcutReward;
      } else if (this.options.shortcutPenalty) {
        this.shortcutBonus -= REWARD_PER_M * this.options.shortcutPenalty;
      }
    }
    this.section = s;
    this.options.weakSpots?.visit(s);
  }

  /** Returns [reward, done] with done 0 = running, 1 = terminated, 2 = time-limit truncated. */
  actionFor(action: number): number {
    return this.options.finishDriftGuard !== false && this.options.finishAware === true
      ? applyFinishDriftDistanceGuard(action, this.obs, true, this.env.v.displaySpeedKmh(), this.env.v.tuning.normalBoosterTime, decodeAction, encodeAction)
      : action;
  }

  step(action: number): [number, number] {
    action = this.actionFor(action);
    const [steer, rawAccel, drift, boost, rawExceed] = decodeAction(action);
    const v8ZeroDrop = !this.options.reverseStart;
    const rtPre = this.env.v.runtime;
    const psPre = rtPre.physicsState ?? 0;
    const hasNitroPre = (this.obs[12] ?? 0) >= 0.49;
    const hasTwoNitro = (this.obs[12] ?? 0) >= 0.99;
    const gaugePre = this.obs[11] ?? 0;
    const remNorm = this.obs[13] ?? 0;
    const driftingPre = (this.obs[7] ?? 0) > 0.5;
    const absSlip = Math.abs(this.obs[10] ?? 0);
    const spdKmh = this.env.v.displaySpeedKmh();
    const obsStartWin = (this.obs[26] ?? 0) > 0.5;
    const canStartRetap = obsStartWin && (psPre === 0 || psPre === 1);
    const canCwCancel =
      (psPre !== 3 && psPre !== 4 && psPre !== 10) ||
      remNorm <= 0.065 ||
      (remNorm <= 0.16 && hasNitroPre) ||
      (!driftingPre && absSlip <= 0.78 && remNorm <= 0.72 && (hasTwoNitro || (hasNitroPre && gaugePre >= 0.45))) ||
      (remNorm <= 0.42 && hasTwoNitro && gaugePre >= 0.65) ||
      ((this.obs[80] ?? 0) > 0.5 && (this.obs[81] ?? 1) < 0.26 && hasNitroPre && remNorm <= 0.45);
    const straightEnoughForMini = !driftingPre || absSlip <= 0.88;
    const notBlockingNitro = !(boost === 1 && hasNitroPre && psPre === 0);
    const canRLink = psPre === 2 && (rtPre.driftLifecycleB44 ?? 0) <= 0.08 && (rtPre.driftLifecycleB50 ?? 0) > 0;
    const canWcTail = psPre === 2 && (rtPre.driftLifecycleB44 ?? 0) <= 0.14 && boost === 1 && hasNitroPre;
    const canPulse =
      canStartRetap ||
      ((rtPre.driftLifecycleB50 ?? 0) > 0 && canCwCancel && straightEnoughForMini && notBlockingNitro) ||
      canRLink ||
      canWcTail;
    const accel = v8ZeroDrop && (rawAccel === 2 || (rawAccel === 0 && !canPulse)) ? 1 : rawAccel;
    const canExceed = !v8ZeroDrop ||
      (spdKmh < 200.0 && absSlip <= 1.02) ||
      (absSlip <= 1.02 && (psPre === 2 || psPre === 3 || psPre === 4 || psPre === 10)) ||
      (this.obs[80]! > 0.5 && this.obs[81]! < 0.18);
    const exceed = rawExceed === 1 && canExceed ? 1 : 0;
    const keys: Keys = {
      left: steer === 1 || steer === 3,
      right: steer === 2 || steer === 3,
      up: v8ZeroDrop ? true : accel === 1,
      down: v8ZeroDrop ? false : accel === 2,
      drift: drift === 1,
      boost: boost === 1,
      exceed: exceed === 1,
      upPulse: v8ZeroDrop && accel === 0,
    };
    const sectionBefore = this.section;
    const p0 = this.env.v.body.position;
    const bx = p0.x, by = p0.y, bz = p0.z;
    const ps0 = this.env.v.runtime.physicsState ?? 0;
    const b50_0 = this.env.v.runtime.driftLifecycleB50 ?? 0;
    const prevAcc0 = this.prev[1]!;
    const drifting0 = !!this.env.v.state.drifting;
    if (v8ZeroDrop) {
      // V15.0 Gated 0ms BOOST_RETAP & EXCEED_RETAP via KartEnv.applyKeys (matches live-driver.ts 0-ULP)
      const heldObj = (this.env as any).held as Record<string, boolean> | undefined;
      if (heldObj) {
        if (keys.boost && heldObj.boost && !this.env.v.itemMode) {
          const inStartWinNow = Math.abs((rtPre.raceMotionLocked ? this.env.now + this.env.tickMs : this.env.now) - this.env.startAt) <= 100;
          const psAfterUp = (keys.upPulse && heldObj.up)
            ? (b50_0 > 0 && !(this.env.v.speedRaceMode?.kind === "grip")
                ? 2
                : ((psPre >= 13 && psPre <= 16) ? psPre : (inStartWinNow ? 1 : 0)))
            : psPre;
          const s0 = rtPre.speedSlots?.[0] ?? -1;
          const d0 = !!rtPre.speedSlotDisabled?.[0];
          const isTeam = s0 === 14 && !!this.env.v.teamBooster;
          const slotReadyBs = (psAfterUp === 0 || psAfterUp === 18) && !d0 && (s0 === BOOSTER_SLOT || isTeam);
          const dualArmBs = !!this.env.v.tuning.dualBoosterEnabled && !this.env.v.dualBoostAuto &&
            (psAfterUp === 3 || psAfterUp === 4) && rtPre.dualBoosterState === 8;
          if (slotReadyBs || dualArmBs) keys.boostPulse = true;
        }
        if (
          keys.exceed &&
          heldObj.exceed &&
          !rtPre.instantAccelerationActive &&
          !rtPre.raceMotionLocked &&
          (this.env.v.tuning.instAccelGaugeLength ?? 0) > 0 &&
          (rtPre.instantGauge ?? 0) >= (this.env.v.tuning.instAccelGaugeMinUsable ?? 0)
        ) {
          keys.exceedPulse = true;
        }
      }
    }
    let wall = false, ended = "", nitroGrants = 0;
    for (let i = 0; i < this.options.repeat; i++) {
      if (i > 0) { keys.upPulse = false; keys.boostPulse = false; keys.exceedPulse = false; }
      const nBefore = this.env.v.state.nitro;
      const usedBefore = this.env.v.runtime.resultBoosterCount >>> 0;
      const rescuesBefore = this.env.rescues;
      const o = this.env.step(keys);
      if (this.env.rescues === rescuesBefore && !this.env.v.itemMode) {
        const spent = ((this.env.v.runtime.resultBoosterCount >>> 0) - usedBefore) >>> 0;
        nitroGrants += Math.max(0, (this.env.v.state.nitro - nBefore) + spent);
      }
      wall ||= o.wall;
      this.follow();
      if (o.done) { ended = o.done; this.raceMs = o.raceMs; break; }
    }
    this.steps++;
    this.wall = wall;
    this.prev = [steerObservation(steer, this.prev[0]!), accel === 1 ? 1 : accel === 2 ? -1 : 0, drift, boost, exceed];
    const potential = this.base + this.local();
    let rescued = 0;
    if (this.env.rescues > this.rescuesSeen) {
      rescued = this.env.rescues - this.rescuesSeen;
      this.rescuesSeen = this.env.rescues;
      this.rescues += rescued;
    }
    const route = this.env.world.getRouteState(this.env.v);
    const routeDistance = route.distance;
    // Practice starts warp onto a section after resetRouteState, so their
    // route.distance is still measured from the start line, not the current
    // section.  Use the main-loop cumulative distance for the KSV line there.
    let routeProgress = routeDistance;
    if (!this.official && this.info.sectionDistance) {
      const base = this.info.sectionDistance[this.section];
      routeProgress = Number.isFinite(base)
        ? base! + route.localDistance + Math.max(0, route.lap - 1) * (this.info.lapDistance ?? this.info.lapLength)
        : NaN;
    }
    const raceMs = this.env.now - this.env.startAt;
    const localStart = this.options.localSectionStart ?? -1, localEnd = this.options.localSectionEnd ?? -1;
    const localWall = wall && localStart >= 0 && localEnd >= localStart &&
      ((sectionBefore >= localStart && sectionBefore <= localEnd) ||
       (this.section >= localStart && this.section <= localEnd));
    const tickScale = 16 / this.env.tickMs;
    const tickSec = this.env.tickMs / 1000;
    const curSpdAfter = this.env.v.displaySpeedKmh();
    const spdDropAfter = Math.max(0, this.speedKmh - curSpdAfter);
    const rtAfter = this.env.v.runtime;
    const chgCapAfter = this.env.v.tuning.chargerSystemBoosterUseCount >>> 0;
    const isChargerRub = wall && chgCapAfter > 0 && !!rtAfter.chargerEnabled && !!rtAfter.chargerActive && spdDropAfter < 9.5 && curSpdAfter > 185.0;
    const isLightGraze = wall && !isChargerRub && spdDropAfter < 6.0 && curSpdAfter > 195.0;
    const rubScale = isChargerRub ? 0.10 : isLightGraze ? 0.25 : 1.0;
    const wallPenalty = ((this.options.wallPenalty ?? WALL_PENALTY_M) +
      (localWall ? (this.options.localWallPenalty ?? 0) : 0)) * (this.options.repeat * tickSec / 0.032) * rubScale;
    let reward = REWARD_PER_M * (potential - this.potential) - (wall ? REWARD_PER_M * wallPenalty : 0);
    const dtSec = this.options.repeat * tickSec;
    if (this.options.timePenalty) {
      reward -= REWARD_PER_M * this.options.timePenalty * dtSec;
    }
    if (!rescued && this.options.arcWastePenalty) {
      const p1 = this.env.v.body.position;
      const ds3D = Math.hypot(p1.x - bx, p1.y - by, p1.z - bz);
      const dPot = potential - this.potential;
      if (Math.abs(dPot) < dtSec * 120) {
        const clampM = 1.5 * this.options.repeat * (tickSec / 0.016);
        const arcExcess = Math.max(-clampM, Math.min(clampM, ds3D - dPot));
        // V10.3 Inner-Curb & Apex Line: 3.2x penalty on S18-22 (S20-21 curb), S08-12, S38-59!
        const inKeyCornerArc = (this.section >= 18 && this.section <= 22) || (this.section >= 8 && this.section <= 12) || (this.section >= 38 && this.section <= 59);
        const arcMul = arcExcess > 0 ? (inKeyCornerArc ? 3.2 : 2.2) : 1.0;
        reward -= REWARD_PER_M * this.options.arcWastePenalty * arcMul * arcExcess;
      }
    }
    if (this.options.driftOverflowPenalty && this.env.v.state.drifting) {
      const st = this.env.v.state, rt = this.env.v.runtime;
      const maxSlots = Math.max(1, rt.speedSlots?.length ?? 2);
      const activeKuaila = Math.abs(this.prev[0] ?? 0) > 1.5 && rt.driftGaugeElapsed <= 0.28;
      const overStockDual = (ps0 === 10 && st.nitro >= maxSlots && st.boostGauge >= 0.55) ? 0.9 : 0;
      const saturated = (st.nitro >= maxSlots && st.boostGauge >= 0.85) ? 1 : 0;
      const dragWaste = (!activeKuaila && rt.driftGaugeElapsed > 0.24 && Math.abs(st.slipAngle) < 0.85) ? 0.95 : 0;
      const isStraightSec = (this.obs.length >= 160 && Math.abs(this.obs[153] ?? 1) < 0.085) ||
        this.section === 32 || this.section === 33 || this.section === 1 || this.section === 2;
      const straightDrag = (isStraightSec && !activeKuaila && rt.driftGaugeElapsed > 0.185)
        ? Math.min(3.2, 1.2 + 4.5 * (rt.driftGaugeElapsed - 0.185))
        : 0;
      const penFactor = Math.max(saturated, overStockDual, dragWaste, straightDrag);
      if (penFactor > 0) reward -= REWARD_PER_M * this.options.driftOverflowPenalty * 16.0 * dtSec * penFactor;
    }
    if (this.options.nitroIdlePenalty) {
      const spdNow = curSpdAfter, rtNow = this.env.v.runtime;
      const psNow = rtNow.physicsState ?? 0;
      const nitNow = this.env.v.state.nitro;
      if (psNow === 0 && nitNow >= 1 && spdNow > 130) {
        reward -= REWARD_PER_M * this.options.nitroIdlePenalty * 18.0 * dtSec;
      }
      const b44Now = rtNow.driftLifecycleB44 ?? 0;
      const exActive = !!rtNow.instantAccelerationActive;
      const driftingNow = !!this.env.v.state.drifting;
      // Penalize no-Shift L+R dual-steer 0.43 deg grip-lock (eliminates 11.5s useless dual-steer & S52/S55 wall hits)
      if (Math.abs(this.prev[0] ?? 0) > 1.5 && (this.prev[2] ?? 0) < 0.5 && !driftingNow) {
        reward -= REWARD_PER_M * 3.2 * dtSec;
      }
      const slipAbsNow = Math.abs(this.env.v.state.slipAngle ?? 0);
      const spdScale = Math.min(1.35, Math.max(0, spdNow / 270));
      const effectiveMini = psNow === 2 && slipAbsNow <= 1.08;
      if (effectiveMini) {
        const exMul = exActive ? 1.55 : 1.0;
        reward += REWARD_PER_M * 7.5 * exMul * spdScale * dtSec;
      }
      if (psNow === 10 && ps0 !== 10) reward += REWARD_PER_M * 2.5;
      if (psNow === 10) reward += REWARD_PER_M * 6.5 * spdScale * dtSec;
      // Reward Exceed in >290 km/h resonance (S25-26 334.6), <202 km/h 2.58x Double-Exceed (S47), and pre-uphill S15!
      if (exActive && slipAbsNow <= 1.02) {
        if (spdNow > 290) reward += REWARD_PER_M * 0.45 * (spdNow - 290) * dtSec;
        else if (spdNow > 150 && spdNow < 202) reward += REWARD_PER_M * 5.5 * dtSec;
        if (this.obs.length >= 160 && (this.obs[150] ?? 0) > 0.35 && (this.obs[149] ?? 0) < 0.25) {
          reward += REWARD_PER_M * 4.5 * dtSec;
        }
      }
      const validWcCancel = ps0 === 2 && (psNow === 3 || psNow === 4) && b44Now <= 0.14;
      if (validWcCancel) reward += REWARD_PER_M * 2.0;
      if (effectiveMini && ps0 === 0 && b50_0 > 0) {
        reward += REWARD_PER_M * 0.8;
      }
      if (!this.options.reverseStart) {
        // V8/V15: accel === 0 is a 0ms UP_RETAP pulse. Exempt valid t<=12 96ms start-boost retaps!
        const validStartRetap = obsStartWin && (ps0 === 0 || ps0 === 1);
        if (accel === 0 && b50_0 <= 0 && !validWcCancel && !validStartRetap) {
          if (ps0 === 2 || ps0 === 3 || ps0 === 4 || ps0 === 10) {
            reward -= REWARD_PER_M * this.options.nitroIdlePenalty * 4.5;
          } else if (spdNow > 40) {
            reward -= REWARD_PER_M * this.options.nitroIdlePenalty * 0.45;
          }
        }
      }
    }
    if (rescued) {
      reward -= REWARD_PER_M * RESCUE_PENALTY_M * rescued;
      // The rescue teleports the kart back to the section start; that jump is
      // the game's, not reversing, so it must not trip the reverse guard.
      this.best = potential; this.bestStep = this.steps;
      this.bestDistance = routeDistance;
      this.rescueGrace = 3;
      this.creepStep = this.steps;
    }
    // A new lap resets route.distance, which is not reversing; a rescue in the
    // same decision gets its grace even when that rescue crosses the lap line.
    const guard = advanceReverseGuard({ bestDistance: this.bestDistance,
      rescueGrace: this.rescueGrace, guardLap: this.guardLap },
    routeDistance, route.lap, rescued, REVERSE_LIMIT_M);
    this.bestDistance = guard.bestDistance; this.rescueGrace = guard.rescueGrace;
    this.guardLap = guard.guardLap;
    const reversed = guard.reversed;
    // this.speedKmh is still the speed before this decision (observe() below refreshes it).
    const speedBeforeKmh = this.speedKmh;
    const lostKmh = wall ? spdDropAfter : 0;
    if (wall && this.options.wallSpeedPenalty) {
      reward -= REWARD_PER_M * this.options.wallSpeedPenalty * rubScale * spdDropAfter;
    }
    const weakSpots = this.options.weakSpots;
    if (weakSpots) {
      if (lostKmh > 0) weakSpots.lose(this.section, lostKmh / KMH_PER_SECOND_LOST);
      if (rescued) weakSpots.lose(sectionBefore, RESCUE_SECONDS * rescued);
    }
    if (this.options.ksvReference) {
      this.ksvReward = 0;
      this.ksvPaceOn = false; this.ksvLineOn = false;
      // One decision can cover at most repeat * 16 ms at 432 km/h.  A larger
      // route jump is a reset/teleport, not driving, and must not print reward.
      const cap = dtSec * 120;
      const aiDelta = Math.max(-cap, Math.min(cap, routeDistance - this.lastRouteDistance));
      if (this.options.ksvTimeReward && !this.official && Number.isNaN(this.ksvAnchorMs)) {
        // Practice resets put the kart at a standstill somewhere on the lap, so
        // there is no race clock to compare.  Once it is rolling, line the
        // ghost clock up with the moment the reference passed this spot; from
        // there the pace comparison is fair for the rest of the episode.
        const speed = this.env.v.displaySpeedKmh();
        if (aiDelta > 0 && speed >= 50 && routeProgress >= 0 &&
            routeProgress <= this.options.ksvReference.finishProgress) {
          const at = this.options.ksvReference.firstTimeAt(routeProgress);
          this.ksvAnchorMs = at ?? Infinity;
          this.ksvAnchorRaceMs = raceMs;
        }
      }
      if (this.options.ksvTimeReward && (this.official || Number.isFinite(this.ksvAnchorMs))) {
        const ref = this.options.ksvReference;
        const rawDelta = this.official
          ? ref.progressAt(raceMs) - ref.progressAt(this.lastRaceMs)
          : ref.progressAt(this.ksvAnchorMs + raceMs - this.ksvAnchorRaceMs) -
            ref.progressAt(this.ksvAnchorMs + this.lastRaceMs - this.ksvAnchorRaceMs);
        // A shortcut join jumps the reference hundreds of metres in one sample;
        // an unclamped jump would swamp the whole batch with one huge negative.
        const refDelta = Math.max(-cap, Math.min(cap, rawDelta));
        const extra = REWARD_PER_M * this.options.ksvTimeReward * (aiDelta - refDelta);
        reward += extra;
        this.ksvReward += extra;
        this.ksvPaceOn = true;
      }
      if (this.options.ksvRouteReward && aiDelta > 0 && routeProgress >= 0 &&
          routeProgress <= this.options.ksvReference.finishProgress) {
        const p = this.env.v.body.position;
        // Compare with the line within ten metres of this progress: the kart
        // may be a little ahead or behind the reference in the same corner.
        const distance = this.options.ksvReference.distanceNear(routeProgress, p.x, p.z, 10);
        if (Number.isFinite(distance)) {
          // Signed line score: +1 on the line, 0 about 4.7 m away, -1 far off.
          // A one-sided bonus made ignoring the line free, so the policy kept
          // its own faster-but-wide line.
          const linearTail = 0.08 * Math.max(0, Math.min(25, distance - 3.5));
          const closeness = 2 * Math.exp(-(distance * distance) / (2 * 4 * 4)) - 1 - linearTail;
          const curbCornerMul = ((this.section >= 18 && this.section <= 22) || (this.section >= 8 && this.section <= 12) ||
            (this.section >= 38 && this.section <= 42) || (this.section >= 52 && this.section <= 58)) ? 1.85 : 1.0;
          const extra = REWARD_PER_M * this.options.ksvRouteReward * curbCornerMul * aiDelta * closeness;
          reward += extra;
          this.ksvReward += extra;
          this.ksvLineOn = true;
        }
      }
    } else {
      this.ksvReward = 0;
      this.ksvPaceOn = false; this.ksvLineOn = false;
    }
    if (this.options.gaugeReward) {
      // Count actual nitro slot insertions (`placed`), fixing same-decision spend+refill kuaila (matches k_obs_rl.py 0-ULP).
      const st = this.env.v.state, gauge = Math.min(st.boostGauge, 1), boosters = st.nitro;
      const granted = rescued === 0 ? nitroGrants : 0;
      reward += REWARD_PER_M * this.options.gaugeReward * (gauge - this.gauge + granted);
      this.gauge = gauge; this.boosters = boosters;
    }
    const miniBoostActive = this.env.v.runtime.physicsState === 2;
    if (this.options.miniBoostReward && miniBoostActive && !this.miniBoostActive)
      reward += REWARD_PER_M * this.options.miniBoostReward;
    this.miniBoostActive = miniBoostActive;
    const exceeding = !!this.env.v.runtime.instantAccelerationActive;
    reward += REWARD_PER_M * this.exceedReward.update(exceeding, this.speedKmh,
      this.env.v.displaySpeedKmh(), this.options.repeat, this.options.lowSpeedExceedReward ?? 0, tickSec);
    this.exceeding = exceeding;
    reward += this.shortcutBonus;
    this.shortcutBonus = 0;
    this.potential = potential;
    this.lastRouteDistance = routeDistance;
    this.lastRaceMs = raceMs;
    this.progress = potential - this.start;
    if (rescued) this.creepProgress = this.progress;
    const creepWindow = decisionsFor(CREEP_TICKS * tickScale, this.options.repeat);
    const creeped = this.steps - this.creepStep >= creepWindow &&
      this.progress - this.creepProgress < CREEP_MIN_M;
    if (this.steps - this.creepStep >= creepWindow) {
      this.creepStep = this.steps; this.creepProgress = this.progress;
    }
    if (potential > this.best + 1) { this.best = potential; this.bestStep = this.steps; }
    if (this.histFrames > 1) {
      this.obs.copyWithin(this.frameObsDim, 0, this.frameObsDim * (this.histFrames - 1));
    }
    const below = this.observe();
    this.missingGroundSteps = below <= 1 ? 0 : this.missingGroundSteps + 1;
    let done = 0;
    if (ended === "finished") {
      if (this.options.nitroIdlePenalty && this.env.v.state.nitro >= 1) {
        reward -= REWARD_PER_M * 16.0 * this.env.v.state.nitro;
      }
      this.outcome = OUTCOME.finished;
      done = 1;
    }
    else if (ended === "fell" || this.missingGroundSteps > decisionsFor(MISSING_GROUND_GRACE_TICKS * tickScale, this.options.repeat)) {
      this.outcome = OUTCOME.fell; reward -= FALL_PENALTY; done = 1;
    }
    else if (rescued && this.rescues >= RESCUE_LIMIT) {
      // Three rescues means the kart is looping into the same hole; end the
      // episode instead of spending twenty seconds rescuing it again.
      this.outcome = OUTCOME.fell; reward -= FALL_PENALTY; done = 1;
    }
    else if (reversed) {
      this.outcome = OUTCOME.stuck; reward -= STALL_PENALTY; done = 1;
    }
    else if (ended === "stuck") { this.outcome = OUTCOME.stuck; reward -= STALL_PENALTY; done = 1; }
    else if (this.steps - this.bestStep > decisionsFor(STALL_TICKS * tickScale, this.options.repeat)) {
      this.outcome = OUTCOME.noProgress; reward -= STALL_PENALTY; done = 1;
    }
    else if (creeped) {
      // Grinding a wall at walking pace is not driving; stop the episode so a
      // diagnostic replay shows the stall instead of five minutes of it.
      this.outcome = OUTCOME.noProgress; reward -= STALL_PENALTY; done = 1;
    }
    else if (this.steps >= (this.options.finishAware && this.official
      ? Math.max(this.options.maxSteps, Math.trunc(300 / dtSec))
      : this.options.maxSteps)) { this.outcome = OUTCOME.truncated; done = 2; }
    if (done === 1 && this.outcome !== OUTCOME.finished) weakSpots?.lose(this.section, FAILURE_SECONDS);
    const vehicle = this.env.v;
    this.telemetry.update({ ticks: this.options.repeat, physicsState: vehicle.runtime.physicsState,
      speedBeforeKmh, speedKmh: this.speedKmh, wall, drifting: !!vehicle.state.drifting,
      boosters: vehicle.state.nitro, boosterCapacity: vehicle.runtime.speedSlots.length,
      boostTimeS: vehicle.state.boostTime, progressM: this.progress,
      raceMs: ended === "finished" ? this.raceMs : raceMs, official: this.official });
    return [reward, done];
  }

  /** Fills this.obs; returns the floor-probe fraction under the car (Infinity = nothing below). */
  private observe(): number {
    const o = this.obs, env = this.env, v = env.v, st = v.state, body = v.body, p: Vec = body.position;
    let fx = body.forward.x, fz = body.forward.z, h = Math.hypot(fx, fz) || 1; fx /= h; fz /= h;
    let rx = body.right.x, rz = body.right.z; h = Math.hypot(rx, rz) || 1; rx /= h; rz /= h;
    this.a.x = p.x; this.a.y = p.y + 1; this.a.z = p.z;
    const below = this.rays.queryBest(this.a, this.downFall, false);
    const ground = below <= 1 ? p.y + 1 - FALL_PROBE_M * below : p.y;
    this.speedKmh = v.displaySpeedKmh();
    let i = 0;
    o[i++] = st.forwardSpeed / 60; o[i++] = st.lateralSpeed / 20; o[i++] = body.linearVelocity.y / 20;
    o[i++] = Math.max(-2, Math.min(2, st.yawRate / 3)); o[i++] = body.forward.y * 2; o[i++] = body.right.y * 2;
    o[i++] = st.steering * 5; o[i++] = st.drifting ? 1 : 0; o[i++] = st.driftDirection;
    o[i++] = Math.min(st.driftTime, 2) / 2; o[i++] = Math.max(-1.5, Math.min(1.5, st.slipAngle));
    o[i++] = Math.min(st.boostGauge, 1.5); o[i++] = st.nitro / 2; o[i++] = Math.min(st.boostTime, 3) / 3;
    const phase = v.runtime.physicsState, exceedCapacity = v.tuning.instAccelGaugeLength;
    o[i++] = phase === 1 ? 1 : 0; o[i++] = this.wall ? 1 : 0;
    // drift boost, booster, dual booster; transformed karts push harder while boosting
    o[i++] = phase === 2 ? 1 : 0; o[i++] = phase === 3 || phase === 4 ? 1 : 0; o[i++] = phase === 10 ? 1 : 0;
    o[i++] = [2, 4, 5, 6].includes(v.runtime.animationSlot) ? 1 : 0;
    o[i++] = exceedCapacity > 0 ? v.runtime.instantGauge / exceedCapacity : 0;
    o[i++] = v.runtime.instantAccelerationActive ? 1 : 0;
    const chargerCapacity = v.tuning.chargerSystemBoosterUseCount >>> 0;
    const chargerEnabled = !!v.runtime.chargerEnabled && chargerCapacity > 0;
    o[i++] = chargerEnabled ? 1 : 0;
    o[i++] = chargerEnabled ? Math.min(1, (v.runtime.chargerPendingUses >>> 0) / chargerCapacity) : 0;
    o[i++] = chargerEnabled && v.runtime.chargerActive ? 1 : 0;
    const chargerDuration = Math.max(1, Number(v.tuning.chargerSystemUseTime) || 0);
    const chargerRemaining = chargerEnabled && v.runtime.chargerActive
      ? Math.max(0, Math.min(1, (Number(v.runtime.chargerExpiryMs) - Number(v.runtime.currentUpdateMs)) / chargerDuration)) : 0;
    o[i++] = chargerRemaining;
    o[i++] = this.official && env.now - env.startAt < 100 ? 1 : 0;
    o[i++] = this.prev[0]!; o[i++] = this.prev[1]!; o[i++] = this.prev[2]!; o[i++] = this.prev[3]!;
    o[i++] = this.prev[4]!;
    const airborne = Math.min(1, Math.max(0, (p.y - ground) / 5));
    o[i++] = Math.max(airborne, this.info.jumpHint?.[this.section] ?? 0);
    let sGate = this.section;
    let nx0 = 0, nz0 = 1, x2 = p.x, y2 = p.y, z2 = p.z, nx3 = 0, nz3 = 1;
    for (let g = 0; g < N_GATES; g++, sGate = this.info.next[sGate]!) {
      const gate = this.info.gateOut[sGate]!, dx = gate.c.x - p.x, dz = gate.c.z - p.z;
      if (g === 0) { nx0 = gate.n.x; nz0 = gate.n.z; }
      else if (g === 2) { x2 = gate.c.x; y2 = gate.c.y; z2 = gate.c.z; }
      else if (g === 3) { nx3 = gate.n.x; nz3 = gate.n.z; }
      o[i++] = Math.max(-4, Math.min(4, (dx * fx + dz * fz) / 100));
      o[i++] = Math.max(-4, Math.min(4, (dx * rx + dz * rz) / 100));
      o[i++] = Math.max(-2, Math.min(2, (gate.c.y - p.y) / 30));
      o[i++] = gate.n.x * fx + gate.n.z * fz; o[i++] = gate.n.x * rx + gate.n.z * rz;
    }
    const rays = RAY_DEG.length, a = this.a, b = this.b, surface = this.rays;
    for (let k = 0; k < rays; k++) {
      const dx = fx * RAY_COS[k]! + rx * RAY_SIN[k]!, dz = fz * RAY_COS[k]! + rz * RAY_SIN[k]!, range = RAY_RANGE[k]!;
      let x = p.x, z = p.z, y = ground, dist = 0, hit = range, drop = 0;
      for (const step of RAY_STEPS) {
        if (dist >= range) break;
        const nx = x + dx * step, nz = z + dz * step;
        a.x = nx; a.y = y + 3; a.z = nz;
        const f = surface.queryBest(a, this.down7, false);
        if (!(f <= 1)) {
          // Road ends inside this step: a wall in between counts as a wall, otherwise locate the edge.
          a.x = x; a.y = y + 0.6; a.z = z; b.x = nx - x; b.y = 0; b.z = nz - z;
          const w = surface.queryBest(a, b, true);
          if (w <= 1) { hit = dist + step * w; break; }
          let lo = 0, hiEdge = 1;
          for (let r = 0; r < 3; r++) {
            const mid = (lo + hiEdge) / 2;
            a.x = x + dx * step * mid; a.y = y + 3; a.z = z + dz * step * mid;
            if (surface.queryBest(a, this.down7, false) <= 1) lo = mid; else hiEdge = mid;
          }
          hit = dist + step * lo; drop = 1; break;
        }
        const ny = y + 3 - 7 * f;
        a.x = x; a.y = y + 0.6; a.z = z; b.x = nx - x; b.y = ny - y; b.z = nz - z;
        const w = surface.queryBest(a, b, true);
        if (w <= 1) { hit = dist + step * w; break; }
        x = nx; z = nz; y = ny; dist += step;
      }
      o[i + k] = Math.min(hit, range) / 80; o[i + rays + k] = drop;
    }
    const routeNow = env.world.getRouteState(v);
    const fin = this.info.finish!;
    const [last, metres] = finishContext(fin, routeNow, env.laps);
    o[80] = last; o[81] = metres / 1000;
    if (o.length >= 160) {
      let x5 = x2, y5 = y2, z5 = z2, nx6 = nx3, nz6 = nz3, x9 = x2, y9 = y2, z9 = z2, nx9 = nx3, nz9 = nz3;
      for (let gi = 0; gi < 5; gi++, sGate = this.info.next[sGate]!) {
        const gate = this.info.gateOut[sGate]!, dx = gate.c.x - p.x, dz = gate.c.z - p.z;
        if (gi === 0) { x5 = gate.c.x; y5 = gate.c.y; z5 = gate.c.z; }
        else if (gi === 1) { nx6 = gate.n.x; nz6 = gate.n.z; }
        else if (gi === 4) { x9 = gate.c.x; y9 = gate.c.y; z9 = gate.c.z; nx9 = gate.n.x; nz9 = gate.n.z; }
        const off = 82 + gi * 5;
        o[off] = Math.max(-4, Math.min(4, (dx * fx + dz * fz) / 100));
        o[off + 1] = Math.max(-4, Math.min(4, (dx * rx + dz * rz) / 100));
        o[off + 2] = Math.max(-2.5, Math.min(2.5, (gate.c.y - p.y) / 40));
        o[off + 3] = gate.n.x * fx + gate.n.z * fz;
        o[off + 4] = gate.n.x * rx + gate.n.z * rz;
      }
      const FAR_HOPS = [2, 3, 4, 5, 6, 8];
      let x19 = x9, y19 = y9, z19 = z9, nx19 = nx9, nz19 = nz9;
      for (let fi = 0; fi < 6; fi++) {
        for (let hIdx = 0; hIdx < FAR_HOPS[fi]!; hIdx++) sGate = this.info.next[sGate]!;
        const gate = this.info.gateOut[sGate]!, dx = gate.c.x - p.x, dz = gate.c.z - p.z;
        if (fi === 2) { x19 = gate.c.x; y19 = gate.c.y; z19 = gate.c.z; nx19 = gate.n.x; nz19 = gate.n.z; }
        const off = 107 + fi * 5;
        o[off] = Math.max(-3, Math.min(3, (dx * fx + dz * fz) / 350));
        o[off + 1] = Math.max(-3, Math.min(3, (dx * rx + dz * rz) / 350));
        o[off + 2] = Math.max(-2.5, Math.min(2.5, (gate.c.y - p.y) / 60));
        o[off + 3] = gate.n.x * fx + gate.n.z * fz;
        o[off + 4] = gate.n.x * rx + gate.n.z * rz;
      }
      const regFirst = fin.regular[fin.first]!;
      const regCur = fin.regular[routeNow.section]! - routeNow.localDistance;
      const gpsOk = Number.isFinite(regFirst) && regFirst > 1 && Number.isFinite(regCur) &&
        Math.abs(regFirst) < 1e20 && Math.abs(regCur) < 1e20;
      const lapFrac = gpsOk ? (1 - Math.max(0, Math.min(regFirst, regCur)) / regFirst) : 0;
      const theta = 6.283185307179586 * lapFrac;
      const HARMONICS = [1, 2, 4, 8, 12, 16];
      for (let hi = 0; hi < 6; hi++) {
        const ang = HARMONICS[hi]! * theta;
        o[137 + hi * 2] = Math.sin(ang);
        o[138 + hi * 2] = Math.cos(ang);
      }
      const grade = (xa: number, ya: number, za: number, xb: number, yb: number, zb: number, minD: number) =>
        Math.max(-1, Math.min(1, (yb - ya) / Math.max(minD, Math.hypot(xb - xa, zb - za)))) * 3;
      const turn = (nxa: number, nza: number, nxb: number, nzb: number) =>
        Math.atan2(nxb * nza - nzb * nxa, nxb * nxa + nzb * nza + 1e-12) / 3.141592653589793;
      o[149] = grade(p.x, p.y, p.z, x2, y2, z2, 10);
      o[150] = grade(x2, y2, z2, x5, y5, z5, 10);
      o[151] = grade(x5, y5, z5, x9, y9, z9, 10);
      o[152] = grade(x9, y9, z9, x19, y19, z19, 20);
      const t03 = turn(nx0, nz0, nx3, nz3), t36 = turn(nx3, nz3, nx6, nz6),
        t69 = turn(nx6, nz6, nx9, nz9), t919 = turn(nx9, nz9, nx19, nz19);
      o[153] = t03; o[154] = t36; o[155] = t69; o[156] = t919;
      o[157] = lapFrac;
      o[158] = Math.min(3, st.nitro + Math.min(Math.max(st.boostGauge, 0), 1)) / 3;
      o[159] = Math.min(2, Math.abs(t03) + Math.abs(t36) + Math.abs(t69)) / 2;
    }
    if (this.frameObsDim >= OBS_V2_DIM) {
      const rt = v.runtime;
      const b44 = Number(rt.driftLifecycleB44) || 0;
      const b50 = Number(rt.driftLifecycleB50) || 0;
      const dualSt = Number(rt.dualBoosterState) || 0;
      const dualRem = Number(rt.dualReadyRemainingMs) || 0;
      const s0 = rt.speedSlots?.[0] ?? -1;
      const d0 = !!rt.speedSlotDisabled?.[0];
      const slot0Ready = !v.itemMode && !d0 && (s0 === BOOSTER_SLOT || (s0 === 14 && !!v.teamBooster));
      const drElap = Number(rt.driftGaugeElapsed) || 0;
      const gcapV2 = Math.max(Number(v.tuning.driftMaxGauge) || 0, 1);
      const pendV2 = Number(rt.pendingGauge) || 0;
      const drDec = Number(rt.driftDecay) || 0;
      const actDr = !!rt.activeDrift;
      const exReady = !rt.instantAccelerationActive && exceedCapacity > 0 &&
        (Number(rt.instantGauge) || 0) >= (Number(v.tuning.instAccelGaugeMinUsable) || 0);
      const spdKmhV2 = Number(rt.cachedDisplaySpeedKmh) || 0;
      o[160] = Math.min(1, Math.max(0, b44));
      o[161] = Math.min(1, Math.max(0, b50));
      o[162] = b50 > 0 ? 1 : 0;
      o[163] = Math.min(1, Math.max(0, dualSt / 10));
      o[164] = dualSt === 8 ? 1 : 0;
      o[165] = dualSt === 6 ? 1 : 0;
      o[166] = Math.min(1, Math.max(0, dualRem / 1000));
      o[167] = d0 ? 1 : 0;
      o[168] = slot0Ready ? 1 : 0;
      o[169] = Math.min(1, Math.max(0, (Number(rt.stateRemainingMs) || 0) / 500));
      o[170] = Math.min(1, Math.max(0, drElap));
      o[171] = Math.min(1, Math.max(0, pendV2 / gcapV2));
      o[172] = Math.min(1, Math.max(0, drDec));
      o[173] = actDr ? 1 : 0;
      o[174] = exReady ? 1 : 0;
      o[175] = Math.min(1.5, Math.max(0, spdKmhV2 / 300));
    }
    return below;
  }
}
