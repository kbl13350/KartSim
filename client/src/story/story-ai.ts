import { Vector3 } from "three";
import { ksvCompression } from "../codecs/ksv-compression";
import { bodyBasisMatrix, quaternionFromMatrix } from "../driving/orientation-math";
import { decodeKrData } from "../game/ghost/ksv-codec";
import { ItemIdx, ITEM_RULES, type ItemBehaviour, type ItemCatalog } from "../item/item-catalog";
import type { ItemCubeField } from "../item/item-cubes";
import { drivenPose } from "../item/item-kart-motion";
import type { ItemRacePresenter } from "../item/item-race-presenter-contract";
import { chooseAimTarget, decideHit, distance, sweptThrough, threeToClient, waterBombPoint,
  type HitDecision, type Vec3 } from "../item/item-race-rules";
import type { LicenseItemAuthority } from "../license/license-item-authority";
import type { LicenseTarget } from "../license/license-item-targets";
import type { LicenseMissionSpec } from "../license/license-mission";
import { constrainRemotePose, type RemoteGroundTrack } from "../multiplayer/remote-pose-grounding";
import { scale } from "../world/route";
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
}

const allowedItems = new Map<string, number>([
  ["Rocket", ItemIdx.rocket], ["WaterBomb", ItemIdx.waterBomb], ["Booster", ItemIdx.booster],
  ["WaterFly", ItemIdx.waterFly], ["Shield", ItemIdx.shield],
]);

/** Only the 1-on-1 variant where both racers have to pick up their own items. */
export function readStoryAi(race: StoryNode, content?: StoryNode): StoryAi | undefined {
  const attr = (node: StoryNode, key: string) => node.attributes.find(a => a.name === key)?.value;
  if (!content || attr(race, "gameType") !== "item" || attr(content, "isAiItemFree") !== "false") return;
  const riders = content.children.filter(child => child.name === "AiKart");
  const rider = riders[0];
  if (riders.length !== 1 || !rider) return;
  const items: number[] = [];
  for (const name of (attr(content, "item") ?? "").split(";").filter(Boolean)) {
    const idx = allowedItems.get(name);
    if (!idx) return;
    items.push(idx);
  }
  const number = (key: string) => Number(attr(rider, key) ?? 0);
  const speed = number("speed"), accel = number("accel"), kart = number("kartId"), character = number("characterId");
  const startTick = number("startTick"), level = Number(attr(content, "aiItemLevel") ?? 0);
  if (!items.length || ![speed, accel, kart, character].every(n => Number.isFinite(n) && n > 0)) return;
  if (!Number.isFinite(startTick) || !Number.isInteger(level) || level < 0 || level > 4) return;
  return { speed, accel, kart, character, items, startTick, level,
    kartPaint: number("colorId"), characterColor: number("dyeId"),
    playerName: storySpeakerText(attr(rider, "characterName") ?? "") };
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
  const path = `track_/common/aiPath/${trackId}_1.kap`;
  const resource = library.canonicalCandidates(path)[0];
  if (!resource) throw new Error(`缺少故事对手的行车路线 ${path}`);
  return new StoryAiRace(ai, decodeStoryPath(await resource.bytes()), laps);
}

/**
 * AiKart uses a live solid opponent in the same rank board and renderer as a
 * story ghost. The chapter supplies the line, speed, acceleration, equipment
 * and allowed items. The AI's reaction times and item choices are local rules.
 */
export class StoryAiRace {
  readonly target: LicenseTarget;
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
  private held?: number;
  private readonly pendingPoints: Vec3[] = [];
  private distances: number[] = [];
  private track?: RemoteGroundTrack;
  private motion?: ReturnType<NonNullable<ItemRacePresenter["kartMotion"]>>;
  private lead = 0;

  constructor(readonly config: StoryAi, private readonly path: Vector3[], readonly laps: number) {
    this.spec = { step: 0, mission: 35, rule: "item", setup: { slotCount: 2 },
      progress: { objective: false }, ai: this };
    const { playerName, character, kart, kartPaint, characterColor } = config;
    this.ghost = {
      equipment: { playerName, character, kart, kartPaint, characterColor, startSlot: 0 },
      // Only used to preload the visuals the kart can switch to at runtime.
      record: { stamps: [{ status: 0 }, { status: 1 }] }, solid: true,
    };
    const pose = this.pose();
    this.target = { id: "story-rival", role: "racer", name: playerName, alive: true,
      pose, ground: pose.position };
  }

  /** Run the line through the same gates as the player. A KAP continues past the goal. */
  bindRoute(data: RouteWorldHost["data"] & Pick<RouteWorldHost, "sections">, track: RemoteGroundTrack): void {
    this.track = track;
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
        return;
      }
    }
    throw new Error("故事 AI 行车路线未通过指定圈数的终点。");
  }

  reset(): void {
    this.segment = this.offset = this.velocity = this.lead = 0;
    // startTick is the rival's head start in seconds (zero for both Panda duels).
    this.elapsed = -this.config.startTick * 1000;
    this.stoppedUntil = this.elapsed;
    this.shieldUntil = this.boostUntil = this.immuneUntil = 0;
    this.finishMs = Infinity;
    this.lastPickup = -Infinity;
    this.held = undefined;
    this.motion = undefined;
    this.pendingPoints.length = 0;
    this.target.alive = true;
    this.target.pose = this.pose();
    this.target.ground = this.target.pose.position;
  }

  won(elapsedMs: number): boolean { return elapsedMs > 0 && elapsedMs < this.finishMs; }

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

  draw(): number {
    const items = this.config.items;
    return items[Math.floor(Math.random() * items.length)]!;
  }

  /** Missiles and water bubbles halt the rival, followed by normal acceleration. */
  hit(item: number, behaviour: ItemBehaviour): HitDecision {
    const decision = decideHit(item, behaviour, { immune: this.elapsed < this.immuneUntil,
      shield: this.elapsed < this.shieldUntil, angel: false, suspended: false });
    if (decision.by === "shield") this.shieldUntil = 0;
    if (decision.result === "hit") {
      this.velocity = 0;
      this.stoppedUntil = this.elapsed + behaviour.effectMs;
      if (behaviour.effect === "trap") this.immuneUntil = this.stoppedUntil + (behaviour.escapeShieldMs ?? 0);
    }
    return decision;
  }

  private advance(ms: number): void {
    const dt = ms / 1000;
    const speed = this.config.speed * (this.elapsed < this.boostUntil ? 1.35 : 1);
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

  update(elapsedMs: number, now: number, player: Vec3, playerDistance: number, catalog: ItemCatalog,
    cubes: ItemCubeField | undefined, authority: LicenseItemAuthority<LicenseTarget>, presenter?: ItemRacePresenter): void {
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
    if (dt <= 0) return;
    const radius = catalog.cube.states.get("Stay")?.size ?? 2;
    // Each racer has its own boxes, as in multiplayer. Only take one per row.
    if (cubes && elapsedMs - this.lastPickup > 500 && cubes.cubes.some(c =>
      sweptThrough(previous, this.target.ground, cubes.position(c.id) ?? c.position, radius))) {
      this.lastPickup = elapsedMs;
      this.held = this.draw();
      this.useAt = elapsedMs + 1200 - 200 * this.config.level;
    }
    if (this.held === undefined || elapsedMs < this.useAt) return;
    const item = this.held;
    const behaviour = catalog.get(item)!.behaviour;
    const from = this.target.id;
    const point = this.target.pose.position;
    const gap = distance(player, point);
    const speed = behaviour.speed;
    const etaMs = speed ? Math.min(behaviour.maxEtaMs!, Math.max(300, Math.round(gap * 1000 / speed))) : 0;
    if (item === ItemIdx.booster || item === ItemIdx.shield) {
      if (item === ItemIdx.booster) this.boostUntil = elapsedMs + behaviour.effectMs;
      else this.shieldUntil = elapsedMs + behaviour.effectMs;
      authority.attack(item, from, 0, { targets: [from] });
    } else if (item === ItemIdx.waterBomb) {
      if (this.lead >= 0 || this.lead < -100) return;
      const velocity = scale(this.target.pose.forward, this.velocity);
      const landing = waterBombPoint(this.target.pose, velocity, behaviour, ITEM_RULES.waterBombLeadMs);
      authority.attack(item, from, 0, { targets: [], point: threeToClient(landing) });
    } else {
      if (this.lead >= 0 || (item === ItemIdx.rocket &&
        !chooseAimTarget(this.target.pose, [{ playerId: authority.options.playerId, position: player }]))) return;
      authority.attack(item, from, etaMs);
    }
    this.held = undefined;
  }
}
