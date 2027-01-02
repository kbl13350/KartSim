import { Vector3 } from "three";
import { ksvCompression } from "../codecs/ksv-compression";
import { bodyBasisMatrix, quaternionFromMatrix } from "../driving/orientation-math";
import { decodeKrData } from "../game/ghost/ksv-codec";
import { ItemIdx, ITEM_RULES, type ItemBehaviour, type ItemCatalog } from "../item/item-catalog";
import type { ItemCubeField } from "../item/item-cubes";
import { drivenPose } from "../item/item-kart-motion";
import type { ItemRacePresenter } from "../item/item-race-presenter-contract";
import { chooseAimTarget, decideHit, distance, sweptThrough, threeToClient,
  type HitDecision, type Vec3 } from "../item/item-race-rules";
import type { LicenseItemAuthority } from "../license/license-item-authority";
import type { LicenseTarget } from "../license/license-item-targets";
import type { LicenseMissionSpec } from "../license/license-mission";
import { constrainRemotePose, type RemoteGroundTrack } from "../multiplayer/remote-pose-grounding";
import { circuitIndices } from "../world/route";
import { requireRouteState, resetRouteState, updateRoute, type RouteWorldHost } from "../world/route-state";
import type { StoryNode } from "./story-data";
import { storySpeakerText } from "./story-dialogue-text";
import type { StoryGhostSource } from "./story-race";
import type { StoryLibrary } from "./story-resources";

export interface StoryAi {
  character: number;
  kart: number;
  kartPaint: number;
  characterColor: number;
  playerName: string;
  speed: number;
  accel: number;
  startTick: number;
  level: number;
  items: number[];
  opponents?: StoryAi[];
  freeItems?: boolean;
  uniform?: number;
  headBand?: number;
  handGearL?: number;
  goggle?: number;
  battle?: {team: 1 | 2; useGap: number; useProb: number; specialStart: number;
    saGap: number; saProb: number; specials: number[]};
  balloon?: number;
  /** Shared item settings, explicit per-rider equipment and movement. */
  mode?: "speed" | "item";
}

/**
 * Lateral start-grid offset for a racer, matching the renderer's ghost grid:
 * slots alternate right/left of the road in 2 m steps (0, -2, +2, -4, +4 …).
 * Story AI paths are racing lines recorded through the same centre point, so
 * without their grid slot every rival would overlap at lights-out.
 */
export function storyAiGridOffset(lane: number): number {
  const cell = (lane & 1) !== 0 ? -((lane >> 1) + 1) : lane >> 1;
  return Math.fround(Math.fround(cell) * Math.fround(2));
}

const allowedItems = new Map<string, number>([
  ["Rocket", ItemIdx.rocket], ["WaterBomb", ItemIdx.waterBomb], ["Booster", ItemIdx.booster],
  ["WaterFly", ItemIdx.waterFly], ["Shield", ItemIdx.shield], ["Shild", ItemIdx.shield],
  ["Magnet", ItemIdx.magnet], ["Ufo", ItemIdx.ufo], ["Angel", ItemIdx.angel],
]);

/** Some early tables spell Shield as Shild. Speed grids have no item pool. */
export function readStoryAi(race: StoryNode, content?: StoryNode): StoryAi | undefined {
  const attr = (node: StoryNode, key: string) => node.attributes.find(a => a.name === key)?.value;
  const mode = attr(race, "gameType");
  if (!content || mode !== "item" && mode !== "speed") return;
  const level = Number(attr(content, "aiItemLevel") ?? 0);
  const items: number[] = [];
  for (const name of (attr(content, "item") ?? "").split(";").filter(Boolean)) {
    const idx = allowedItems.get(name);
    if (!idx) return;
    items.push(idx);
  }
  if ((mode === "item" && !items.length) || !Number.isInteger(level) || level < 0 || level > 4) return;
  const racers: StoryAi[] = [];
  for (const rider of content.children.filter(child => child.name === "AiKart")) {
    const number = (key: string) => Number(attr(rider, key) ?? 0);
    const speed = number("speed"), accel = number("accel"), kart = number("kartId"), character = number("characterId");
    const startTick = number("startTick");
    if (![speed, accel, kart, character].every(n => Number.isFinite(n) && n > 0) || !Number.isFinite(startTick)) return;
    racers.push({ speed, accel, kart, character, items, mode, startTick, level,
      freeItems: mode === "item" && attr(content, "isAiItemFree") !== "false",
      kartPaint: number("colorId"), characterColor: number("dyeId"),
      uniform: number("uniformId"), balloon: number("balloonId"),
      playerName: storySpeakerText(attr(rider, "characterName") || "车手 " + (racers.length + 1)) });
  }
  if (!racers.length || racers.length > 7) return;
  return {...racers[0]!, opponents: racers.slice(1)};
}

/** The KAP stores a whole race in Z-up coordinates, including repeated start positions. */
export function decodeStoryPath(bytes: Uint8Array): Vector3[] {
  const body = decodeKrData(bytes.subarray(4), ksvCompression);
  const data = new DataView(body.buffer, body.byteOffset, body.byteLength);
  if (data.byteLength < 17) throw new Error("故事 AI 路径头数据不完整。");
  const count = data.getUint32(13, true);
  if (count * 12 + 17 > data.byteLength) throw new Error("故事 AI 路径点数据不完整。");
  const points: Vector3[] = [];
  for (let i = 0; i < count; i++) {
    const offset = i * 12 + 17;
    const point = new Vector3(data.getFloat32(offset, true), data.getFloat32(offset + 8, true),
      -data.getFloat32(offset + 4, true));
    if (!Number.isFinite(point.lengthSq())) throw new Error("故事 AI 路径坐标无效。");
    if (point.lengthSq() === 0 || (points.at(-1)?.distanceTo(point) ?? Infinity) < 0.05) continue;
    points.push(point);
  }
  if (points.length < 2) throw new Error("故事 AI 缺少行车路径。");
  return points;
}

export async function createStoryAiRace(library: StoryLibrary, ai: StoryAi, trackId: string, laps: number) {
  const configs = [ai, ...(ai.opponents ?? [])];
  const racers = await Promise.all(configs.map(async (config,index) => {
    const path = (n:number) => library.canonicalCandidates("track_/common/aiPath/" + trackId + "_" + n + ".kap")[0];
    const resource = path(index + 1) ?? path(1);
    return new StoryAiRace(config, resource ? decodeStoryPath(await resource.bytes()) : [], laps, index);
  }));
  const main = racers[0]!;
  main.racers = racers;
  return main;
}

type Route = RouteWorldHost["data"] & Pick<RouteWorldHost,"sections">;

/** On tracks without KAP files, follow the same connected route as Formula.
 * Start just before the line and keep an extra frame beyond the final gate. */
export function storyCircuit(data: Route, laps: number, lane: number): Vector3[] {
  const order = circuitIndices(data.sections, data.firstSection, data.lastSection);
  const loop: Vector3[] = [];
  for (const i of order) {
    for (const frame of data.sections[i]!.frames) {
      const { position, forward } = frame;
      const offset = lane === 0 ? 0 : (lane % 2 ? 1 : -1) * Math.ceil(lane / 2) * 0.74;
      const v = new Vector3(position.x + offset * forward.z, position.y, position.z - offset * forward.x);
      if (!loop.length || loop.at(-1)!.distanceTo(v) > 0.05) loop.push(v);
    }
  }
  const first = loop[0]!;
  while (loop.length>1 && loop.at(-1)!.distanceTo(first) < 0.05) loop.pop();
  if (loop.length < 2) throw Error("故事模式缺少有效路线");
  const before = loop.at(-1)!.clone().lerp(first,Math.max(0,1-(6+lane*1.5)/loop.at(-1)!.distanceTo(first)));
  return [before,...Array.from({length:laps},()=>loop).flat(),first,loop[1]!];
}

/**
 * AiKart uses a live solid opponent in the same rank board and renderer as a
 * story ghost. The chapter supplies the line, speed, acceleration, equipment
 * and allowed items. The AI's reaction times and item choices are local rules.
 */
export class StoryAiRace {
  racers: StoryAiRace[] = [this];
  readonly target: LicenseTarget;
  private slowUntil = 0;
  private angelUntil = 0;
  readonly spec: LicenseMissionSpec;
  readonly ghost: StoryGhostSource;
  private segment = 0;
  private offset = 0;
  private velocity = 0;
  private elapsed = 0;
  private finishMs = Infinity;
  private finishIndex = 0;
  private stoppedUntil = 0;
  private shieldUntil = 0;
  private boostUntil = 0;
  private immuneUntil = 0;
  private lastPickup = -Infinity;
  private useAt = 0;
  private nextSpecial = Infinity;
  private specials = 0;
  private held?: number;
  private readonly pendingPoints: Vec3[] = [];
  private distances: number[] = [];
  private track?: RemoteGroundTrack;
  private motion?: ReturnType<NonNullable<ItemRacePresenter["kartMotion"]>>;
  private lead = 0;

  constructor(readonly config: StoryAi, private path: Vector3[], readonly laps: number, private readonly lane = 0) {
    if (!path.length) this.path = [new Vector3(), new Vector3(0,0,1)];
    this.spec = { step: 0, mission: 35, rule: config.mode === "speed" ? "finish" : "item", setup: { slotCount: 2 },
      progress: { objective: false }, ai: this };
    const { playerName, character, kart, kartPaint, characterColor } = config;
    this.ghost = {
      equipment: { playerName, character, kart, kartPaint, characterColor, startSlot: lane, uniform: config.uniform, riderUniform: config.uniform,
        balloon: config.balloon, goggle: config.goggle, headBand: config.headBand, handGearL: config.handGearL },
      // Only used to preload the visuals the kart can switch to at runtime.
      record: { stamps: [{ status: 0 }, { status: 1 }] }, solid: true,
    };
    const pose = this.pose();
    this.target = { id: lane ? "story-rival-" + lane : "story-rival", role: "racer", name: playerName, alive: true,
      pose, ground: pose.position };
  }

  /** Run the line through the same gates as the player. A KAP continues past the goal. */
  bindRoute(data: RouteWorldHost["data"] & Pick<RouteWorldHost, "sections">, track: RemoteGroundTrack): void {
    for (const racer of this.racers) {
      racer.track = track;
      if (racer.path.length > 2 && racer.tryRoute(data)) continue;
      racer.path = storyCircuit(data,racer.laps,racer.lane);
      if (racer.tryRoute(data)) continue;
      racer.path = storyCircuit(data,racer.laps,0);
      if (!racer.tryRoute(data)) throw Error("故事 AI 行车路线未通过指定圈数的终点。");
    }
    this.reset();
  }

  private tryRoute(data: Route): boolean {
    const world: RouteWorldHost = { data, sections: data.sections, routeStates: new WeakMap() };
    resetRouteState(world, this, this.path[0]!);
    let state = requireRouteState(world, this);
    this.distances = [state.distance];
    for (let i = 1; i < this.path.length; i++) {
      const before = state;
      const start = this.path[i - 1]!;
      state = updateRoute(world, this, start, this.path[i]!);
      this.distances.push(state.distance);
      if (state.lap > this.laps) {
        // A sample can be several metres beyond the line. Locate the gate
        // on this last segment so close finishes use the actual crossing.
        let low = start, high = this.path[i]!;
        for (let n = 0; n < 12; n++) {
          const midpoint = low.clone().lerp(high, 0.5);
          world.routeStates.set(this, before);
          if (updateRoute(world, this, start, midpoint).lap > this.laps) high = midpoint;
          else low = midpoint;
        }
        this.path[i] = high;
        this.distances[i] = state.completedDistance;
        this.finishIndex = i;
        return true;
      }
    }
    return false;
  }

  reset(): void {
    for (const racer of this.racers) racer.resetKart();
  }
  private resetKart(): void {
    this.slowUntil = this.angelUntil = 0;
    this.segment = this.offset = this.velocity = this.lead = 0;
    // startTick is the rival's head start in milliseconds (zero for both Panda duels).
    this.elapsed = -this.config.startTick;
    this.stoppedUntil = this.elapsed;
    this.shieldUntil = this.boostUntil = this.immuneUntil = 0;
    this.finishMs = Infinity;
    this.lastPickup = this.config.battle ? this.lane * 430 - 1200 : -Infinity;
    this.nextSpecial = this.config.battle?.specialStart ?? Infinity;
    this.specials = 0;
    this.held = undefined;
    this.motion = undefined;
    this.pendingPoints.length = 0;
    this.target.alive = true;
    this.target.pose = this.pose();
    this.target.ground = this.target.pose.position;
  }

  finishTimes(elapsedMs: number): number[] {
    return this.racers.map(r => r.finishMs <= elapsedMs ? Math.round(r.finishMs) : 0);
  }
  won(elapsedMs: number): boolean {
    if (elapsedMs <= 0) return false;
    if (this.config.battle) {
      const first = this.finishTimes(elapsedMs).reduce((best, ms, i) => ms && ms < best.time
        ? {time: ms, team: this.racers[i]!.config.battle!.team} : best, {time: Math.round(elapsedMs), team: 1});
      return first.team === 1;
    }
    return this.racers.every(r => elapsedMs < r.finishMs);
  }

  /** Move a point on the centre path sideways into this racer's grid lane. */
  private lanePoint(point: Vector3, tangent: Vector3): Vector3 {
    const offset = storyAiGridOffset(this.lane);
    const length = Math.hypot(tangent.x, tangent.z);
    if (!offset || length < 1e-6) return point;
    return point.add(new Vector3(tangent.z / length, 0, -tangent.x / length).multiplyScalar(offset));
  }

  /** The story opponent follows its recorded racing line, including bends and hills. */
  private bombLanding(): Vec3 {
    let remaining = this.offset + ITEM_RULES.waterBombForwardDistance;
    for (let i = this.segment; i < this.finishIndex; i++) {
      const from = this.path[i]!, to = this.path[i + 1]!;
      const length = from.distanceTo(to);
      if (length > 0 && remaining <= length) {
        const landing = from.clone().lerp(to, remaining / length);
        return this.lanePoint(landing, to.clone().sub(from));
      }
      remaining -= length;
    }
    const end = this.path[this.finishIndex]!;
    const before = this.path[Math.max(0, this.finishIndex - 1)]!;
    return this.lanePoint(end.clone(), end.clone().sub(before));
  }

  private pose() {
    const p = this.path;
    const i = this.segment;
    const start = p[i]!, next = p[i + 1] ?? start;
    const t = this.offset / (start.distanceTo(next) || 1);
    const position = start.clone().lerp(next, t);
    const incoming = next.clone().sub(p[Math.max(0, i - 1)]!).normalize();
    const outgoing = p[Math.min(i + 2, p.length - 1)]!.clone().sub(start).normalize();
    const forward = incoming.lerp(outgoing, t).normalize();
    const right = new Vector3(forward.z, 0, -forward.x).normalize();
    const up = forward.clone().cross(right);
    // Keep the racer in its own start-grid lane for the whole race. The KAP
    // starts overlap through the first corners, and different lines converge
    // again later; the persistent lateral slot keeps every kart distinct and
    // makes rendering, item targets and hit positions agree on one pose.
    const lane = storyAiGridOffset(this.lane);
    if (lane) position.addScaledVector(right, lane);
    return { position, forward, right, up };
  }

  /** Interface of the solo race playback. Input time includes the countdown. */
  sample(timeMs: number) {
    const pose = this.motion ? drivenPose(this.target.pose, this.motion) : this.target.pose;
    const { x, y, z } = threeToClient(pose.position);
    const rotation = bodyBasisMatrix(pose);
    const q = quaternionFromMatrix(rotation);
    // Interpolating between KAP points on a banked turn can put the kart's
    // wheels below the road. Preserve jumps and the hit model's own motion.
    const position: [number, number, number] = [x, y, z];
    const grounded = this.track && !this.motion
      ? constrainRemotePose(this.track, { position, rotation }, { position, quaternion: [q.w, q.x, q.y, q.z] })
      : undefined;
    return { x, y, z: grounded?.position[2] ?? z, timeMs,
      quaternion: grounded && grounded.rotation !== rotation ? quaternionFromMatrix(grounded.rotation) : q,
      status: this.elapsed >= 0 && this.elapsed < this.boostUntil ? 1 : 0 };
  }

  visitRouteStamps(_from: number, _to: number, visit: (point: Vec3) => void): void {
    for (const point of this.pendingPoints) visit(threeToClient(point));
    this.pendingPoints.length = 0;
  }

  get ahead(): boolean { return this.lead > 0; }
  get opponentFinished(): boolean { return !this.config.battle && this.racers.some(r => !r.target.alive); }
  aheadTarget(first = false): LicenseTarget | undefined {
    const racers = this.racers.filter(r=>r.target.alive && r.ahead && r.config.battle?.team !== 1).sort((a,b)=>a.lead-b.lead);
    return racers.at(first ? -1 : 0)?.target;
  }

  draw(): number {
    const items = this.config.items;
    return items[Math.floor(Math.random() * items.length)]!;
  }

  /** Missiles and water bubbles halt the rival, followed by normal acceleration. */
  hit(item: number, behaviour: ItemBehaviour): HitDecision {
    const decision = decideHit(item, behaviour, { immune: this.elapsed < this.immuneUntil,
      shield: this.elapsed < this.shieldUntil, angel: this.elapsed < this.angelUntil, suspended: false });
    if (decision.by === "shield") this.shieldUntil = 0;
    if (decision.result === "hit" && behaviour.effect === "slow") {
      this.slowUntil = this.elapsed + behaviour.effectMs;
    } else if (decision.result === "hit") {
      this.velocity = 0;
      this.stoppedUntil = this.elapsed + behaviour.effectMs;
      if (behaviour.effect === "trap") this.immuneUntil = this.stoppedUntil + (behaviour.escapeShieldMs ?? 0);
    }
    return decision;
  }

  private advance(ms: number): void {
    const dt = ms / 1000;
    const speed = this.config.speed * (this.elapsed < this.boostUntil ? 1.35 : 1) * (this.elapsed < this.slowUntil ? .4 : 1);
    const accelerating = Math.min(dt, Math.max(0, (speed - this.velocity) / this.config.accel));
    const next = Math.min(speed, this.velocity + this.config.accel * accelerating);
    this.offset += (this.velocity + next) / 2 * accelerating + next * (dt - accelerating);
    this.velocity = next;
    while (this.segment < this.finishIndex) {
      const length = this.path[this.segment]!.distanceTo(this.path[this.segment + 1]!);
      if (this.offset < length) break;
      this.offset -= length;
      this.segment++;
      this.pendingPoints.push(this.path[this.segment]!);
    }
    if (this.segment >= this.finishIndex) {
      this.finishMs = this.elapsed - this.offset * 1000 / next;
      this.offset = 0;
      this.target.alive = false;
    }
    this.target.pose = this.pose();
    this.target.ground = this.target.pose.position;
  }

  updateSpeed(elapsedMs: number): void {
    for (const r of this.racers) {
      if (!r.target.alive || !r.finishIndex) continue;
      const dt=elapsedMs-r.elapsed;
      r.elapsed=elapsedMs;
      if(dt>0)r.advance(dt);
    }
  }
  update(elapsedMs: number, now: number, player: Vec3, playerDistance: number, catalog: ItemCatalog,
    cubes: ItemCubeField | undefined, authority: LicenseItemAuthority<LicenseTarget>, presenter?: ItemRacePresenter): void {
    for (const racer of this.racers)
      racer.tick(elapsedMs, now, player, playerDistance, catalog, cubes, authority, presenter, this);
    if (this.config.battle) for (const r of this.racers)
      r.teamItems(this, elapsedMs, player, catalog, authority);
  }
  private tick(elapsedMs: number, now: number, player: Vec3, playerDistance: number, catalog: ItemCatalog,
    cubes: ItemCubeField | undefined, authority: LicenseItemAuthority<LicenseTarget>, presenter?: ItemRacePresenter,
    group: StoryAiRace = this): void {
    if (!this.target.alive || this.finishIndex === 0) return;
    this.motion = presenter?.kartMotion?.(this.target.id, now);
    const dt = elapsedMs - Math.max(this.elapsed, this.stoppedUntil);
    this.elapsed = elapsedMs;
    const previous = this.target.ground;
    if (dt > 0) this.advance(dt);
    if (!this.target.alive) return;
    const fromDistance = this.distances[this.segment]!;
    const toDistance = this.distances[this.segment + 1]!;
    const t = this.offset / this.path[this.segment]!.distanceTo(this.path[this.segment + 1]!);
    this.lead = fromDistance + (toDistance - fromDistance) * t - playerDistance;
    if (dt <= 0 || !this.config.items.length || this.config.battle) return;
    const radius = catalog.cube.states.get("Stay")?.size ?? 2;
    // A single rival keeps the release's free-item pacing. A multi-rival item
    // race is a free-for-all: every AI must collect its item from the track
    // boxes, like the player, instead of receiving free items from the start.
    // Boxes are shared world objects: a successful pickup consumes one (hides
    // it, plays the eaten effect/sound) and it returns on the normal timer.
    const melee = group.racers.length > 1;
    const free = !melee && this.config.freeItems && elapsedMs > 1600 && elapsedMs-this.lastPickup>8500-this.config.level*600;
    let picked = false;
    if (!free && cubes && (melee || !this.config.freeItems) && elapsedMs - this.lastPickup > 500) {
      for (const cube of cubes.cubes) {
        if (!cubes.available(cube.id)) continue;
        if (!sweptThrough(previous, this.target.ground, cubes.position(cube.id) ?? cube.position, radius)) continue;
        if (!cubes.consume(cube.id, now, () => this.target.pose.position)) continue;
        picked = true;
        break;
      }
    }
    if (free || picked) {
      this.lastPickup = elapsedMs;
      this.held = this.draw();
      this.useAt = elapsedMs + 1200 - 200 * this.config.level;
    }
    if (this.held === undefined || elapsedMs < this.useAt) return;
    const item = this.held;
    const behaviour = catalog.get(item)!.behaviour;
    const from = this.target.id;
    const point = this.target.pose.position;
    // In a multi-rival item race the field is a free-for-all. Rank every other
    // living racer (the player is the zero point of `lead`) and only consider
    // those ahead of this AI. A single rival sees exactly the same list as
    // before: just the player, and only while the rival is behind.
    const rivals = group.racers.filter(r => r !== this && r.target.alive)
      .map(r => ({ id: r.target.id, lead: r.lead, point: r.target.pose.position as Vec3 }));
    rivals.push({ id: authority.options.playerId, lead: 0, point: player });
    const ahead = rivals.filter(r => r.lead > this.lead).sort((a, b) => a.lead - b.lead);
    if (item === ItemIdx.magnet) {
      const target = ahead[0];
      if (!target || distance(point, target.point) > 180) return;
      this.boostUntil = elapsedMs + behaviour.effectMs;
      authority.attack(item, from, 0, { targets: [target.id] });
    } else if (item === ItemIdx.booster || item === ItemIdx.shield || item === ItemIdx.angel) {
      if (item === ItemIdx.booster) this.boostUntil = elapsedMs + behaviour.effectMs;
      else if (item === ItemIdx.angel) this.angelUntil = elapsedMs + behaviour.effectMs;
      else this.shieldUntil = elapsedMs + behaviour.effectMs;
      authority.attack(item, from, 0, { targets: [from] });
    } else if (item === ItemIdx.waterBomb) {
      const target = ahead[0];
      if (!target || target.lead - this.lead > ITEM_RULES.waterBombForwardDistance) return;
      const landing = this.bombLanding();
      authority.attack(item, from, 0, { targets: [], point: threeToClient(landing) });
    } else {
      let target = ahead.at(item === ItemIdx.ufo ? -1 : 0);
      if (item === ItemIdx.rocket) {
        // Missiles still require an opponent inside the AI's forward aim cone;
        // any rival ahead can be that opponent, not only the human player.
        const aimed = chooseAimTarget(this.target.pose, ahead.map(r => ({ playerId: r.id, position: r.point })));
        target = aimed ? ahead.find(r => r.id === aimed.playerId) : undefined;
      }
      if (!target) return;
      const gap = distance(point, target.point);
      const speed = behaviour.speed;
      const etaMs = speed ? Math.min(behaviour.maxEtaMs!, Math.max(300, Math.round(gap * 1000 / speed))) : 0;
      authority.attack(item, from, etaMs, { targets: [target.id] });
    }
    this.held = undefined;
  }

  protect(team: number, item: number, behaviour: ItemBehaviour): string[] {
    const members = this.racers.filter(r => r.config.battle?.team === team && r.target.alive);
    if (item === ItemIdx.angel) {
      for (const r of members) r.angelUntil = r.elapsed + behaviour.effectMs;
    }
    return members.map(r => r.target.id);
  }

  /** Battle uses the campaign's BP row. Each driver attacks only the other team.
   * The leader can also cast its team's finite set of area skills. */
  private teamItems(group: StoryAiRace, elapsed: number, player: Vec3, catalog: ItemCatalog,
    authority: LicenseItemAuthority<LicenseTarget>) {
    const b = this.config.battle;
    if (!b || !this.target.alive || this.elapsed < this.stoppedUntil) return;
    const from = this.target.id;
    const foes = group.racers.filter(r => r.target.alive && r.config.battle?.team !== b.team)
      .map(r => ({id: r.target.id, lead: r.lead, point: r.target.pose.position}));
    if (b.team === 2) foes.push({ id: authority.options.playerId, lead: 0, point: new Vector3().copy(player) });
    if (this.specials < b.specials.length && elapsed >= this.nextSpecial) {
      this.nextSpecial = elapsed + b.saGap;
      if (Math.random() * 100 < b.saProb) {
        const special = b.specials[this.specials++]!;
        authority.attack(special, from, 900, {targets: foes.map(f => f.id)});
        return;
      }
    }
    if (elapsed - this.lastPickup < b.useGap) return;
    this.lastPickup = elapsed;
    if (Math.random() * 100 >= b.useProb) return;
    const item = this.draw();
    const behaviour = catalog.get(item)!.behaviour;
    if (item === ItemIdx.shield || item === ItemIdx.booster) {
      if (item === ItemIdx.shield) this.shieldUntil = elapsed + behaviour.effectMs;
      else this.boostUntil = elapsed + behaviour.effectMs;
      authority.attack(item, from, 0, { targets: [from] });
      return;
    }
    if (item === ItemIdx.angel) {
      const targets = group.protect(b.team, item, behaviour);
      if (b.team === 1) targets.push(authority.options.playerId);
      authority.attack(item, from, 0, {targets});
      return;
    }
    const ahead = foes.filter(f => f.lead > this.lead).sort((a, b) => a.lead - b.lead);
    const target = ahead.at(item === ItemIdx.ufo ? -1 : 0);
    if (!target) return;
    if (item === ItemIdx.waterBomb) {
      const landing = this.bombLanding();
      authority.attack(item, from, 0, {targets: [], point: threeToClient(landing)});
      return;
    }
    const gap = distance(this.target.pose.position, target.point);
    const eta = behaviour.speed ? Math.max(300, Math.min(behaviour.maxEtaMs ?? 2500, Math.round(gap * 1000 / behaviour.speed))) : 0;
    authority.attack(item, from, eta, {targets: [target.id]});
  }
}
