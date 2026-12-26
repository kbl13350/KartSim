// What trace-track.ts and trace-multi.ts (over the newest web client) share: the numbers of a trace row, a track with
// the web's real scene, a kart as the web's race builds it, and the groups of columns TRACE.md calls kart, track and race.
import { readFileSync } from "node:fs";
import { PerspectiveCamera } from "three";
import { bundledVehicleSpecCatalog } from "@head/physics/bundled.ts";
import { vehiclePhysicsParameters } from "@head/driving/physics-parameters.ts";
import { createItemHazardField } from "@head/item/item-hazards.ts";
import { loadHazardTraps } from "@head/item/hazard-traps.ts";
import { loadHeadTrack, type TrackRules } from "./head-track";

const headWorld: any = await import("@head/generated/world.js");
const headVehicle: any = await import("@head/generated/vehicle.js");
const headDriving: any = await import("@head/generated/driving.js");
const headLibrary: any = await import("@head/generated/library.js");

export const f32 = Math.fround;
export type Point = { x: number; y: number; z: number };

const cell = new Float64Array(1), words = new Uint32Array(cell.buffer), whole = new BigUint64Array(cell.buffer);
export const hex = (value: number): string => { cell[0] = value; return whole[0]!.toString(16); };
export const hex3 = (p: Point): string => `${hex(p.x)} ${hex(p.y)} ${hex(p.z)}`;

/** The Digest of src/obstacles.h: over the bits of float64s, every NaN as one. */
export class Digest {
  a = 2166136261; b = 0x9e3779b9;
  mix(value: number): void {
    let lo: number, hi: number;
    if (value !== value) { lo = 0; hi = 0x7ff80000; } else { cell[0] = value; lo = words[0]!; hi = words[1]!; }
    this.a = Math.imul(this.a ^ lo, 16777619); this.a = Math.imul(this.a ^ hi, 16777619);
    this.b = Math.imul(this.b ^ hi, 2246822519); this.b = Math.imul(this.b ^ lo, 3266489917);
  }
  point(p: Point): void { this.mix(p.x); this.mix(p.y); this.mix(p.z); }
  text(value: string): void { this.mix(value.length); for (let i = 0; i < value.length; i++) this.mix(value.charCodeAt(i)); }
}

export interface Rows {
  put(name: string, value: number | boolean): void;
}
/** The rows of one trace: the names come from the first. */
export class Trace implements Rows {
  readonly names: string[] = []; readonly rows: Float64Array[] = [];
  private row: number[] = [];
  put(name: string, value: number | boolean): void { if (!this.rows.length) this.names.push(name); this.row.push(Number(value)); }
  end(): Float64Array {
    if (this.row.length !== (this.names.length || this.row.length)) throw new Error(`a row of ${this.row.length} values, not ${this.names.length}`);
    const values = Float64Array.from(this.row); this.rows.push(values); this.row = []; return values;
  }
  /** Without what was put since the last end(). */
  drop(): void { this.row = []; }
  bytes(): Buffer { return Buffer.concat(this.rows.map(row => Buffer.from(row.buffer))); }
}
export const putPoint = (rows: Rows, name: string, p: Point): void => { rows.put(`${name}.x`, p.x); rows.put(`${name}.y`, p.y); rows.put(`${name}.z`, p.z); };
export const putDigest = (rows: Rows, name: string, digest: Digest): void => { rows.put(`${name}A`, digest.a >>> 0); rows.put(`${name}B`, digest.b >>> 0); };
const putList = (rows: Rows, name: string, values: ArrayLike<number | boolean>): void => { for (let i = 0; i < values.length; i++) rows.put(`${name}[${i}]`, values[i]!); };

/** A descriptor's two texts, as DESC has them. */
const attribute = (descriptor: any, name: string): string =>
  descriptor?.road?.attributes.find((entry: any) => entry.name === name)?.value ?? "";
export const mixDescriptor = (digest: Digest, descriptor: any): void => { digest.text(attribute(descriptor, "surface")); digest.text(attribute(descriptor, "rail")); };

export function random(seed: number): () => number {
  let state = Math.imul(seed, 2654435761) >>> 0;
  return () => {
    state = (state + 0x6D2B79F5) >>> 0;
    let t = state; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export interface RoutePoint { section: number; index: number; position: Point; forward: Point; up: Point }
export function routeFrames(sections: readonly any[]): RoutePoint[] {
  return sections.flatMap((section, number) => section.frames.map((frame: any, index: number) => ({ section: number, index, ...frame })));
}

// ---- a track

export interface WebTrack {
  id: string; map: any; world: any; camera: any; model: any;
  /** The web's trap owner of the track, if it has one. */
  traps: any;
  /** Positions without a kart: the owner's field exists only in a race. */
  trapField: any;
  hits: { events: number; lastEvent: number; effect: number; effectAt: number };
  render(now: number): void;
  /** Before a frame is drawn: turns the camera where collision turns to it; the script lines that say so. */
  turn(now: number): string[];
}

/** The tracks of the scenes' blocks FACE and FACO. */
const TURNING = new Set(["tomb_I11", "camelot_R02", "camelot_I03", "camelot_S03", "camelot_S07", "korea_I04"]);

/** A freshly loaded track: latches, matrices and the obstacles' poses belong to one race only. */
export async function openWebTrack(library: any, id: string, mode = "time-attack", bare = true, lentCamera = false, itemGame = false, rules: TrackRules = {}): Promise<WebTrack> {
  const { map, model } = await loadHeadTrack(library, id, { mode, drawn: true, bare, lentCamera, itemGame, rules });
  const world = new headWorld._L(map.data, map.scene, map.renderScene, map.skydome);
  const traps = await quietly(() => loadHazardTraps(library, map, undefined, {} as any)) as any;
  // Nothing on the kart's way follows the camera; it stands still, but where collision turns to it.
  const camera = new PerspectiveCamera(60, 16 / 9, 0.1, 100000);
  const track: WebTrack = { id, map, world, camera, model, traps,
    trapField: traps ? createItemHazardField(traps.source, traps.worldMatrix) : undefined,
    hits: { events: 0, lastEvent: -1, effect: -1, effectAt: 0 },
    render: now => world.updateRender(now, camera, 1280, 720),
    turn: now => {
      if (!TURNING.has(id)) return [];
      camera.rotation.set(now * 0.0007 % 6, now * 0.0011 % 6, 0); camera.updateMatrixWorld(true);
      // Right, up and back in the axes of the model.
      const at = camera.matrixWorld.elements, axis = (i: number): string => hex3({ x: at[i]!, y: -at[i + 2]!, z: at[i + 1]! });
      return [`O ${axis(0)} ${axis(4)} ${axis(8)}`];
    } };
  world.data.eventRuntimes?.forEach((event: any, index: number) => {
    const overlap = event.firstOverlap.bind(event);
    event.firstOverlap = (box: unknown, now: number) => {
      const hit = overlap(box, now);
      if (hit) {
        track.hits.events++; track.hits.lastEvent = index;
        if (hit.effect) { track.hits.effect = index; track.hits.effectAt = Math.trunc(now) >>> 0; }
      }
      return hit;
    };
  });
  return track;
}

/** The traps' pictures need a browser; the web itself goes on without them, with a warning. */
async function quietly<T>(run: () => Promise<T>): Promise<T> {
  const warn = console.warn; console.warn = () => {};
  try { return await run(); } finally { console.warn = warn; }
}

// ---- a kart

export interface KartParts { itemId: number; profile: any; physicsParams: any; collisionShape: any }
let profiles: any;
/** As vehicle/load-vehicle-asset.ts makes them; the resource's values are bench/kart-profiles.ts's. */
export function kartParts(folder: string, itemId: number, speed: number, version = "国服"): KartParts {
  profiles ??= JSON.parse(readFileSync(`${folder}/kart-profiles.json`, "utf8")).profiles;
  const profile = profiles[itemId];
  if (!profile) throw new Error(`no profile of kart ${itemId}`);
  const { spec }: any = bundledVehicleSpecCatalog().createVehicleParameters({ itemId, systemKey: profile.systemKey }, speed, profile.body, version as any);
  return { itemId, profile, collisionShape: { ...profile.box },
    physicsParams: vehiclePhysicsParameters(headVehicle.h6(spec, version, speed, profile.body), { ...profile.visual }, profile.engineGrade) };
}
export const newVehicle = (parts: KartParts, team: boolean, speed: number): any =>
  new headDriving.AL(parts.physicsParams, parts.collisionShape, team, speed === 4);

/** The kart model's animation without a model, but with its clips' lengths. */
export function kartAnimation(profile: any): any {
  const animation = new headLibrary.vh([], { nodes: new Map() });
  animation.clips = [0, 1, 2, 3, 4, 5, 6].map(state => state in profile.clipMs
    ? { maximum: profile.clipMs[state], span: profile.clipMs[state], sequence: { channels: [] }, channels: [] } : undefined);
  if ([0, 1, 2, 3].every(state => animation.clips[state])) { animation.enter(0, 0, 0); animation.update(0, false, 0); }
  return animation;
}

// ---- the groups of columns

const triangle = (digest: Digest, t: any): void => { digest.point(t.a); digest.point(t.b); digest.point(t.c); };
export const number = (value: unknown): number => typeof value === "number" ? value : -1;

export function traceTrack(rows: Rows, track: WebTrack, field: any = track.trapField): void {
  const { world } = track, moving = new Digest(), obstacles = new Digest(), traps = new Digest(), active = new Digest();
  for (const t of world.movingSurface?.triangles ?? []) { triangle(moving, t); moving.point(t.normal); moving.point(t.surfaceVelocity); }
  rows.put("moving.count", world.movingSurface?.triangles.length ?? 0); putDigest(rows, "moving.hash", moving);
  rows.put("moving.lastUpdateMs", world.movingSurface?.lastUpdateMs ?? 0);
  let count = 0;
  for (const animator of world.data.obstacleAnimators ?? [])
    for (const t of animator.updateSnapshot()) { triangle(obstacles, t); obstacles.point(t.normal); obstacles.point(t.motion); obstacles.mix(t.velFactor); count++; }
  rows.put("obstacles.count", count); putDigest(rows, "obstacles.hash", obstacles);
  rows.put("obstacles.active", world.obstacleSurface?.triangles.length ?? 0);
  for (const entry of field?.entries ?? []) { traps.point(entry.position); if (field.attached) { traps.mix(Number(entry.inside)); traps.mix(Number(entry.triggered)); traps.mix(entry.triggeredAt); } }
  rows.put("traps.count", field?.entries.length ?? 0); putDigest(rows, "traps.hash", traps);
  const events: any[] = world.data.eventRuntimes ?? [];
  for (const event of world.activeEventRuntimes) active.mix(events.indexOf(event));
  rows.put("events.active", world.activeEventRuntimes.length); putDigest(rows, "events.activeHash", active);
  events.forEach((event, index) => {
    const name = `event[${index}]`, { state, animator } = event, shape = new Digest(), effects: number[] = event.effectTimesMs;
    rows.put(`${name}.armed`, state.armed); rows.put(`${name}.anchor`, number(state.rearmAnchor)); rows.put(`${name}.residue`, number(state.unresolvedResidueSince));
    rows.put(`${name}.updated`, animator.lastUpdateMs); putPoint(rows, name, animator.center); rows.put(`${name}.radius`, animator.radius);
    for (const t of animator.triangles) triangle(shape, t);
    putDigest(rows, `${name}.hash`, shape);
    rows.put(`${name}.effect`, effects.at(-1) ?? -1); rows.put(`${name}.effects`, effects.length);
  });
}

export function traceKart(rows: Rows, vehicle: any, route: any, animation: any, input: any): void {
  const rt = vehicle.runtime, { body, state, wheels } = vehicle;
  for (const name of ["position", "linearVelocity", "angularVelocity", "right", "forward", "up"]) putPoint(rows, name, body[name]);
  if (rt.numbers.length !== 90 || rt.flags.length !== 34) throw new Error("the runtime has another layout");
  putList(rows, "numbers", rt.numbers); putList(rows, "flags", Array.from(rt.flags as Uint8Array, flag => flag !== 0));
  for (const name of ["gravity", "specialNormal", "visualScaleA", "eventScalePrimary", "eventScaleTarget", "eventScaleStart"]) putPoint(rows, name, rt[name]);
  rows.put("speedSlots.length", rt.speedSlots.length);
  for (let i = 0; i < 3; i++) { rows.put(`speedSlots[${i}]`, rt.speedSlots[i] ?? -9); rows.put(`speedSlotDisabled[${i}]`, !!rt.speedSlotDisabled[i]); }
  putList(rows, "compression", wheels.compression); putList(rows, "compressionDelta", wheels.compressionDelta);
  putList(rows, "wheelHit", wheels.hit); rows.put("grounded", wheels.grounded); putPoint(rows, "averageNormal", wheels.averageNormal);
  rows.put("obstacleRayHit", wheels.obstacleRayHit);
  for (const name of ["boostGauge", "nitro", "boostTime", "drifting", "driftDirection", "driftTime", "forwardSpeed", "lateralSpeed",
    "yawRate", "steering", "slipAngle", "heading", "trackProgress"]) rows.put(`state.${name}`, state[name]);
  putPoint(rows, "state.visualScale", state.visualScale);
  putPoint(rows, "scratch.force", vehicle.scratch.force); putPoint(rows, "scratch.torque", vehicle.scratch.torque);
  putPoint(rows, "stagedExternalForce", rt.stagedExternalForce); putPoint(rows, "stagedExternalTorque", rt.stagedExternalTorque);
  rows.put("teamGaugeQueue.length", rt.teamGaugeQueue.length); rows.put("teamGaugeQueue[0]", rt.teamGaugeQueue[0] ?? 0);
  rows.put("automaticResetInteractionActive", rt.automaticResetInteractionActive);
  rows.put("clock.lastMs", vehicle.clock.lastMs ?? 0); rows.put("clock.rhythmTick", vehicle.networkCollisionScheduled);
  for (const name of ["section", "lap", "localDistance", "completedDistance", "distance"]) rows.put(`route.${name}`, route[name]);
  rows.put("animation.state", animation.state);
  for (const name of ["forward", "reverse", "steer", "rawSteer", "steeringInverted", "rawDriftHeld", "derivedDriftHeld", "actionMarkerWord"]) rows.put(`input.${name}`, input[name]);
}

export interface RaceState {
  vehicle: any; warp: any; coordinator: any; resetState: { phase: number; startMs: number }; lowSpeedAt: number; lapTiming: any;
  teleports: number; resets: number; traps: { hits: number; last: number };
}
export function traceRace(rows: Rows, race: RaceState, track: WebTrack, brief = false): void {
  const { vehicle, warp } = race, { wheels } = vehicle, surface = new Digest(), effects = vehicle.itemEffects;
  putPoint(rows, "wheels.surfaceVelocity", wheels.surfaceVelocity);
  if (wheels.roadDescriptor) mixDescriptor(surface, wheels.roadDescriptor); else surface.a = surface.b = 0;
  putDigest(rows, "wheels.surfaceHash", surface);
  rows.put("warp.phase", warp.phase); rows.put("warp.startMs", warp.startMs); rows.put("warp.fovFactor", warp.fairyFovFactorValue);
  rows.put("warp.cameraResetPending", warp.fairyCameraResetPending); rows.put("warp.finishNotified", warp.warpFinishNotified);
  rows.put("warp.pendingLanding", !!race.coordinator?.pendingWarpNextRailLanding); rows.put("teleports", race.teleports);
  if (!brief) {
    rows.put("resetState.phase", race.resetState.phase); rows.put("resetState.startMs", race.resetState.startMs);
    rows.put("lowSpeedResetStartedAtMs", race.lowSpeedAt); rows.put("resets", race.resets);
    rows.put("lapTiming.timedLap", race.lapTiming.timedLap); rows.put("lapTiming.bestLapMs", race.lapTiming.bestLapMs); rows.put("lapTiming.lapStartedAtMs", race.lapTiming.lapStartedAtMs);
  }
  rows.put("events.hits", track.hits.events); rows.put("events.last", track.hits.lastEvent);
  rows.put("events.effect", track.hits.effect); rows.put("events.effectAtMs", track.hits.effectAt);
  rows.put("traps.hits", race.traps.hits); rows.put("traps.last", race.traps.last);
  if (brief) return;
  rows.put("fx.clockMs", effects?.clockMs ?? 0); rows.put("fx.escapeShieldEndMs", effects?.escapeShieldEndMs ?? 0);
  rows.put("fx.driveScale", effects?.appliedDriveScale ?? 1); rows.put("fx.dragScale", effects?.appliedDragScale ?? 1);
  rows.put("fx.immune", !!effects?.immune); rows.put("fx.holdsBody", !!effects?.holdsBody);
  for (const kind of ["trap", "knockback"] as const)
    rows.put(`fx.${kind}.left`, effects?.effects.get(kind) ? Math.max(1, Math.ceil(effects.remainingMs(kind))) : 0);
}

/** Tells of every ray that ends on a moving road and of the moving road a box stands in. */
export function watchRoads(world: any, ray: (triangle: any) => void, box: (triangle: any) => void): void {
  const moving = world.movingSurface;
  if (!moving) return;
  const rays = world.rayQuery.bind(world), boxes = moving.queryObb.bind(moving);
  world.rayQuery = (from: unknown, move: unknown, walls: boolean) => {
    const hit = rays(from, move, walls);
    if (hit === moving.hit) ray(moving.bestTriangle);
    return hit;
  };
  moving.queryObb = (of: unknown) => {
    const found = boxes(of);
    if (found) box(moving.triangles.find((triangle: any) => moving.triangleObbQuery(triangle, of)));
    return found;
  };
}

/** Counts the traps that really caught the kart: `apply` may refuse one. */
export function countTraps(track: WebTrack, counter: { hits: number; last: number }): void {
  const traps = track.traps;
  if (!traps) return;
  const trigger = Object.getPrototypeOf(traps).trigger;
  traps.trigger = (hit: any) => {
    const effects = traps.attached?.physics.itemEffects;
    if (!effects) return trigger.call(traps, hit);
    let caught = false;
    effects.apply = (...given: unknown[]) => caught = Object.getPrototypeOf(effects).apply.apply(effects, given);
    try { trigger.call(traps, hit); } finally { delete effects.apply; }
    if (caught) { counter.hits++; counter.last = track.traps.field.entries.findIndex((entry: any) => entry.descriptor.id === hit.id); }
  };
}
