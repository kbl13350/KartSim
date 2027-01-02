// Writes everything the native engine needs about one race into a scene file, by running the JS engine's own
// loaders: the track's collision surface and its cell grid, the route sections, the kart's parameters after the
// speed tier and garage build, and the trainer's view of the track. The native engine parses no game resource.
//
// It is bundled next to env-server.ts in the client build copy and takes the scene file followed by the very
// arguments env-server takes:
//   node native-dump.mjs <out.kns> <track.1s> <param.xml> <numEnvs> <seed> <mode> [repeat] [maxSteps] ...
// Keep the argument list in step with bench/env-server.ts; the reader is kart-native/src/scene.cpp.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { KartEnv } from "./kartenv";
import { buildTrackInfo } from "./kartrl";
import { loadRailRegistry } from "./rail-config";
import { KsvReference } from "./ksv-reference";
import { routeSurfaceKind } from "./src/world/route-tag.ts";
import { START_OBSTACLE_PHASE_MS } from "./src/timeattack/lifecycle.ts";
import { admitMovingObstacle } from "./src/resources/moving-obstacle.ts";
import { isTrackPrs } from "./src/resources/track-prs-animation.ts";
import { itemRaceVehicleSpec } from "./src/physics/item-race-tuning.ts";
import { bundledVehicleSpecCatalog } from "./src/physics/bundled";
import { applyKartBuild } from "./kart-build";

export const SCENE_VERSION = 2;

class Writer {
  private readonly chunks: Buffer[] = [];
  tag(name: string): void { if (name.length !== 4) throw new Error(`bad tag ${name}`); this.chunks.push(Buffer.from(name, "latin1")); }
  i32(value: number): void {
    if (!Number.isInteger(value) || value < -2147483648 || value > 2147483647) throw new Error(`not an int32: ${value}`);
    const b = Buffer.alloc(4); b.writeInt32LE(value, 0); this.chunks.push(b);
  }
  bool(value: unknown): void { this.i32(value ? 1 : 0); }
  f64(value: number): void {
    if (typeof value !== "number") throw new Error(`not a number: ${String(value)}`);
    const b = Buffer.alloc(8); b.writeDoubleLE(value, 0); this.chunks.push(b);
  }
  f64s(values: ArrayLike<number>): void {
    const b = Buffer.alloc(8 * values.length);
    for (let i = 0; i < values.length; i++) {
      const value = values[i]!;
      if (typeof value !== "number") throw new Error(`not a number at ${i}: ${String(value)}`);
      b.writeDoubleLE(value, 8 * i);
    }
    this.chunks.push(b);
  }
  i32s(values: ArrayLike<number>): void { for (let i = 0; i < values.length; i++) this.i32(values[i]!); }
  /** UTF-16 code units, the way JavaScript indexes a string. */
  str(text: string): void {
    this.i32(text.length);
    const b = Buffer.alloc(2 * text.length);
    for (let i = 0; i < text.length; i++) b.writeUInt16LE(text.charCodeAt(i), 2 * i);
    this.chunks.push(b);
  }
  vec(v: { x: number; y: number; z: number }): void { this.f64s([v.x, v.y, v.z]); }
  raw(bytes: Buffer): void { this.chunks.push(bytes); }
  bytes(): Buffer { return Buffer.concat(this.chunks); }
}

// Positions in env-server's own argument list (bench/env-server.ts).
const out = process.argv[2], args = process.argv.slice(3);
const track = args[0], param = args[1], mode = args[4], lapsArg = args[8], kartArg = args[13], equalBranchesArg = args[17],
  shortcutWallsArg = args[27], raceBoosterArg = args[28], raceSpeedArg = args[29], raceVersionArg = args[30],
  ksvReferenceArg = args[31], virtualWallsArg = args[34], kartBuildArg = args[35];
if (!out || !track) throw new Error("usage: native-dump.mjs <out.kns> <track.1s> <param.xml> <numEnvs> <seed> <mode> ...");

const physicsArg = args[39] ?? "2";
if (physicsArg !== "1" && physicsArg !== "2") throw new Error("physicsVersion must be 1 or 2");
const evalMode = mode === "eval", finishAware = true;
const railConfig = await loadRailRegistry(track);
const trackId = track.replace(/^.*[\\/]/, "").replace(/-track\.1s$/i, "");
const shared = new KartEnv({ track, trackId, physicsVersion: physicsArg === "1" ? 1 : 2,
  param: param!, laps: evalMode || finishAware ? Number(lapsArg ?? 2) : 1_000_000,
  kartItemId: Number(kartArg ?? 0), kartBuild: kartBuildArg || undefined, shortcutWalls: shortcutWallsArg === "1" && mode !== "eval",
  booster: raceBoosterArg === "1", speedGrade: Number(raceSpeedArg ?? 7), version: raceVersionArg || "国服",
  allowRouteSurfaces: (process.env.KART_EXPERIMENTAL_ROUTE_SURFACES ?? "").split(",").filter(Boolean), railConfig,
  virtualWalls: virtualWallsArg || undefined });
const ksvReference = ksvReferenceArg ? new KsvReference(JSON.parse(readFileSync(ksvReferenceArg, "utf8"))) : undefined;
if (ksvReference && ksvReference.track.toLowerCase() !== trackId.toLowerCase())
  throw new Error(`KSV reference is for ${ksvReference.track}, not ${trackId}`);
const equalBranches = equalBranchesArg === "1";
if (equalBranches && !/(?:^|[\\/])village_I02-track\.1s$/i.test(track))
  throw new Error("Equal branch progress is currently enabled only for village_I02");
const info = buildTrackInfo(shared, equalBranches);

const env: any = shared, world: any = shared.world, surface: any = world.surface;
const reasons: string[] = [];
const obstacleCount = shared.obstacles?.count ?? 0;
if (world.movingSurface) reasons.push("moving road");
if (shared.tickMs !== 16) reasons.push(`tick length ${shared.tickMs} ms`);

let w = new Writer();
w.tag("KNS1"); w.i32(SCENE_VERSION);

// ---- the race
w.tag("META");
w.str(trackId); w.f64(shared.laps); w.f64(shared.tickMs); w.bool(shared.booster); w.f64(shared.speedGrade);
w.f64(shared.kartItemId); w.f64(START_OBSTACLE_PHASE_MS);

// ---- the kart, as a freshly built vehicle carries it
const vehicle: any = env.newVehicle();
w.tag("VEHI");
const tuning = Object.entries(vehicle.tuning as Record<string, unknown>)
  .filter(([, value]) => typeof value === "number" || typeof value === "boolean");
w.i32(tuning.length);
for (const [name, value] of tuning) { w.str(name); w.f64(typeof value === "boolean" ? (value ? 1 : 0) : value as number); }
w.f64(vehicle.collisionShape.rawHalfWidth); w.f64(vehicle.collisionShape.rawHalfLength);
w.f64(vehicle.collisionShape.scaleX); w.f64(vehicle.collisionShape.scaleY); w.f64(vehicle.collisionShape.rawHeight);
w.bool(vehicle.teamBooster); w.bool(vehicle.teamBoosterDirect);
if (vehicle.itemMode || vehicle.giant || vehicle.lteMotion || vehicle.speedRaceMode || vehicle.externalTeamGauge || vehicle.checkClientFramerate)
  reasons.push("a race mode the native engine has no code for");

w.tag("VISU");
w.f64(env.visual.autoChargeLowSpeed); w.bool(env.visual.isTransformAutoCharge); w.f64(env.visual.transformTime);
const clips = Object.entries(shared.profile.clipMs as Record<string, number>);
w.i32(clips.length);
for (const [state, ms] of clips) { w.i32(Number(state)); w.f64(ms); }

// ---- what only a multiplayer race needs of this kart (generated/vehicle.js loadRosterEntry). A reader takes the names
// it knows; a scene without this block, or without a name, has the plain values (src/scene.cpp). kart-remotes.json is
// written by tools/kart-remotes.ts and lies next to this bundle like kart-profiles.json; without it an opponent with
// this kart has the box and mass the kart itself drives with.
{
  const profile = shared.profile, grade = Number(shared.speedGrade);
  const spec: any = applyKartBuild(bundledVehicleSpecCatalog().createVehicleParameters(
    { itemId: shared.kartItemId, systemKey: profile.systemKey }, grade, profile.body, (shared as any).speedVersion).spec as any,
    profile.engineGrade, kartBuildArg || undefined, grade, shared.kartItemId);
  const fields: [string, number][] = [
    ["antiCollideBalance", spec.antiCollideBalance], ["chargeAntiCollideBalance", spec.chargeAntiCollideBalance],
    ["itemBoosterFactor", itemRaceVehicleSpec(spec, { kind: "item" }, profile.body, undefined).boostAccelFactorOnlyItem],
  ];
  const file = new URL("./kart-remotes.json", import.meta.url);
  const remote = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")).karts[String(shared.kartItemId)] : undefined;
  if (remote) {
    const mass = remote.mass[String(grade)];
    if (mass === undefined) throw new Error(`kart-remotes.json has no mass for speed level ${grade}`);
    fields.push(["remoteMass", mass], ["remoteHalfWidth", remote.halfWidth], ["remoteHalfLength", remote.halfLength]);
  } else console.error(`kart ${shared.kartItemId} is not in kart-remotes.json: as an opponent it gets its own driving box`);
  w.tag("MULT"); w.i32(fields.length);
  for (const [name, value] of fields) { w.str(name); w.f64(value); }
}

// ---- collision surface
const descriptors = new Map<unknown, number>();
const attribute = (descriptor: any, name: string): string | undefined =>
  descriptor.road.attributes.find((entry: any) => entry.name === name)?.value;
for (const triangle of surface.triangles) {
  const descriptor = triangle.roadDescriptor;
  if (descriptor === undefined || descriptors.has(descriptor)) continue;
  if (!descriptor.road) { reasons.push("a road descriptor without a road node"); continue; }
  descriptors.set(descriptor, descriptors.size);
}
w.tag("DESC"); w.i32(descriptors.size);
for (const descriptor of descriptors.keys()) {
  const surfaceTag = attribute(descriptor, "surface"), rail = attribute(descriptor, "rail");
  w.bool(surfaceTag !== undefined); w.str(surfaceTag ?? "");
  w.bool(rail !== undefined); w.str(rail ?? "");
}
w.tag("TRIS"); w.i32(surface.triangles.length);
for (const t of surface.triangles) {
  w.vec(t.a); w.vec(t.b); w.vec(t.c); w.vec(t.normal); w.vec(t.auxiliaryDirection);
  w.i32(t.roadDescriptor === undefined ? -1 : descriptors.get(t.roadDescriptor) ?? -1);
  w.f64s([t.minX, t.maxX, t.minZ, t.maxZ, t.minY, t.maxY]);
}
const CELL_FACTOR = 67108864;
w.tag("CELL"); w.i32(surface.cells.size);
for (const [key, occupants] of surface.cells as Map<number, number[]>) {
  const x = Math.round(key / CELL_FACTOR), y = key - x * CELL_FACTOR;
  if (x * CELL_FACTOR + y !== key) throw new Error(`cannot decode cell key ${key}`);
  const height = surface.cellHeight.get(key);
  w.i32(x); w.i32(y); w.f64(height.min); w.f64(height.max); w.i32(occupants.length); w.i32s(occupants);
}

// ---- route
const KIND: Record<string, number> = { rail: 1, "rail-rain": 2, unclosed: 3 };
const sections: any[] = world.sections;
const edge = (e: any) => {
  for (const triangle of e.gate.triangles) for (const point of triangle.slice(0, 3)) w.vec(point);
  w.vec(e.gate.normal); w.bool(e.gate.final); w.i32(e.section);
};
w.tag("SECT"); w.i32(sections.length);
for (const section of sections) {
  w.f64(section.length); w.str(section.surface); w.i32(KIND[routeSurfaceKind(section.surface)] ?? 0);
  w.i32(section.frames.length);
  for (const frame of section.frames) { w.vec(frame.position); w.vec(frame.forward); w.vec(frame.up); }
  w.i32(section.outgoing.length); section.outgoing.forEach(edge);
  w.i32(section.incoming.length); section.incoming.forEach(edge);
}
const data = world.data;
w.tag("WRLD");
w.i32(data.firstSection); w.i32(data.lastSection);
w.bool(data.lapTarget !== undefined); w.f64(data.lapTarget ?? 0);
w.vec(data.start.position); w.vec(data.start.forward); w.vec(data.start.up);
w.bool(data.railCaptureDistance !== undefined); w.f64(data.railCaptureDistance ?? 0);
const rail = (config: any) => w.f64s([config.minVelocity, config.maxVelocity, config.accelFactor, config.resistFactor, config.gravityFactor]);
w.bool(!!data.railConfig);
w.i32(data.railConfig?.records.length ?? 0);
for (const record of data.railConfig?.records ?? []) { w.bool(typeof record.id === "string"); w.str(record.id ?? ""); rail(record); }
if (data.railConfig) rail(data.railConfig.defaultConfig);

// ---- moving obstacles: what bench/obstacle-scene.ts buildObstacleManager builds for a race, laid out for the
// native engine. The JS engine's own admitMovingObstacle() says which objects are obstacles and which triangles
// collide; the node trees and the animation keys are copied the way obstacle-scene.ts and compileTrack()
// (resources/track-prs-animation.ts) read them.
interface ObstacleDump {
  velFactor: number; pressMode: number;
  /** The tree in the order updateNode() visits it: a node, then its children. */
  nodes: { node: any; parent: number }[];
  bindings: any[];
}
function collectObstacles(): ObstacleDump[] {
  const states: ObstacleDump[] = [];
  for (const object of shared.obstacleObjects as any[]) {
    if (object.kind !== "ToMovableObject") continue;
    const admission: any = admitMovingObstacle(object);
    if (admission.status !== "admit" || admission.collisionTriangleCount === 0) continue;
    const nodes: ObstacleDump["nodes"] = [];
    const walk = (node: any, parent: number) => {
      const index = nodes.length;
      nodes.push({ node, parent });
      for (const child of node.children ?? []) walk(child, index);
    };
    walk(object.object, -1);
    const animator = admission.animator;
    const pressMode = animator.pressMode === "hard-stop" ? 1 : animator.pressMode === "directional" ? 2
      : animator.pressMode === undefined ? 0 : NaN;
    if (Number.isNaN(pressMode)) throw new Error(`unknown press mode ${String(animator.pressMode)}`);
    states.push({ velFactor: animator.velFactor, pressMode, nodes, bindings: animator.bindings });
  }
  if (states.length !== obstacleCount) throw new Error(`${states.length} obstacles found, the race has ${obstacleCount}`);
  return states;
}
const view = (record: Uint8Array) => new DataView(record.buffer, record.byteOffset, record.byteLength);
const keyTime = (record: Uint8Array) => view(record).getInt32(0, true);
/** trackRange(): the first and last key time of a channel. */
function keyRange(track: any, property: any, cacheIndex: number): [number, number] {
  const records: Uint8Array[] = "records" in track ? track.records
    : (track.axes ?? track.components ?? []).flatMap((axis: any) => axis.records);
  if (records.length === 0) return [property.firstLastCache[cacheIndex] | 0, property.firstLastCache[cacheIndex + 1] | 0];
  let start = Infinity, stop = -Infinity;
  for (const record of records) { const time = keyTime(record); if (time < start) start = time; if (time > stop) stop = time; }
  return [start, stop];
}
function writeKeys(track: any, width: number): void {
  w.i32(track.type); w.i32(track.records.length);
  w.f64s(track.records.map(keyTime));
  for (const record of track.records as Uint8Array[]) {
    const data = view(record);
    for (let index = 0; index < width; index++) w.f64(data.getFloat32(4 + 4 * index, true));
  }
}
function writeVec3Channel(track: any, property: any, cacheIndex: number): void {
  w.bool(track);
  if (!track) return;
  if (!("records" in track) || ![0, 1, 3].includes(track.type) || track.records.length === 0)
    throw new Error(`Vec3 key type ${track.type} with ${track.records?.length} keys`);
  writeKeys(track, 3);
  w.f64s(keyRange(track, property, cacheIndex));
}
function writePrs(property: any): void {
  w.f64(property.base.phaseWord); w.f64(property.base.frequency); w.f64(property.base.cycleMode);
  writeVec3Channel(property.position, property, 0);
  const rotation = property.rotation;
  if (!rotation) w.i32(0);
  else if ("records" in rotation) {
    if (rotation.type !== 1 || rotation.records.length === 0) throw new Error(`rotation key type ${rotation.type}`);
    w.i32(2); writeKeys(rotation, 4);
  } else {
    const axes = rotation.axes ?? rotation.components;
    if (rotation.type !== 4 || !axes || axes.length !== 3) throw new Error(`composite rotation key type ${rotation.type}`);
    w.i32(3);
    for (const axis of axes) {
      if ((axis.type !== 0 && axis.type !== 3) || axis.records.length === 0) throw new Error(`rotation axis key type ${axis.type}`);
      w.i32(axis.type); w.i32(axis.records.length);
      const records = axis.records as Uint8Array[];
      w.f64s(records.map(keyTime));
      w.f64s(records.map(record => view(record).getFloat32(4, true)));
      w.f64s(records.map(record => axis.type === 0 ? view(record).getFloat32(8, true) : 0));
      w.f64s(records.map(record => axis.type === 0 ? view(record).getFloat32(12, true) : 0));
    }
  }
  if (rotation) w.f64s(keyRange(rotation, property, 2));
  writeVec3Channel(property.scale, property, 4);
}
function writeObstacles(states: ObstacleDump[]): void {
  w.i32(states.length);
  for (const state of states) {
    w.f64(state.velFactor); w.i32(state.pressMode);
    // buildNode(): a node is animated when its slot 1 holds a PRS property.
    const animated = state.nodes.map(({ node }) => {
      const prs = node.slotOccurrences?.[1]?.value;
      return prs && isTrackPrs(prs) ? prs : undefined;
    });
    const tracks = animated.filter(Boolean);
    w.i32(tracks.length);
    tracks.forEach(writePrs);
    w.i32(state.nodes.length);
    let track = 0;
    state.nodes.forEach(({ node, parent }, index) => {
      w.i32(parent); w.i32(animated[index] ? track++ : -1);
      // baseTransform()
      const position = Array.from((node.position ?? [0, 0, 0]) as ArrayLike<number>);
      const scale = Array.from((node.scale ?? [1, 1, 1]) as ArrayLike<number>);
      const basis = (node.transform ?? [[1, 0, 0], [0, 1, 0], [0, 0, 1]]) as ArrayLike<number>[];
      if (position.length < 3 || scale.length < 3 || basis.length < 3) throw new Error("a node transform is incomplete");
      w.f64s(position.slice(0, 3)); w.f64s(scale.slice(0, 3));
      for (let row = 0; row < 3; row++) w.f64s([basis[row]![0]!, basis[row]![1]!, basis[row]![2]!]);
    });
    w.i32(state.bindings.length);
    for (const binding of state.bindings) {
      // world.obstacleClientWorldElements: the first obstacle whose tree holds the node answers, and within a
      // tree the node's last visit is the matrix its map keeps.
      let owner = -1, index = -1;
      for (let candidate = 0; candidate < states.length && owner < 0; candidate++) {
        for (let at = states[candidate]!.nodes.length - 1; at >= 0; at--) {
          if (states[candidate]!.nodes[at]!.node === binding.node) { owner = candidate; index = at; break; }
        }
      }
      if (owner < 0) throw new Error("an obstacle triangle belongs to no node");
      w.i32(owner); w.i32(index);
      for (const point of [binding.localA, binding.localB, binding.localC]) w.f64s([point[0], point[1], point[2]]);
    }
  }
}
w.tag("OBST");
{
  // Written apart so that an obstacle this exporter cannot describe leaves a readable scene marked "use JS".
  const main = w;
  let section: Buffer;
  try {
    w = new Writer();
    writeObstacles(collectObstacles());
    section = w.bytes();
  } catch (error) {
    reasons.push(`moving obstacles the exporter cannot describe (${(error as Error).message})`);
    w = new Writer();
    w.i32(0);
    section = w.bytes();
  }
  w = main;
  w.raw(section);
}

// ---- the trainer's view (bench/kartrl.ts buildTrackInfo)
const n = sections.length;
const start = (s: any) => { w.i32(s.section); w.vec(s.position); w.vec(s.forward); };
w.tag("INFO"); w.i32(n);
for (const gate of info.gateIn) { w.vec(gate.c); w.vec(gate.n); }
for (const gate of info.gateOut) { w.vec(gate.c); w.vec(gate.n); }
w.i32s(info.next); w.f64s(info.chord); w.f64(info.lapLength);
w.bool(info.sectionDistance); if (info.sectionDistance) w.f64s(info.sectionDistance);
w.bool(info.lapDistance !== undefined); w.f64(info.lapDistance ?? 0);
w.i32(info.starts.length); info.starts.forEach(start);
w.f64s(info.finish!.regular); w.f64s(info.finish!.final); w.i32(info.finish!.first);
w.i32(info.shortcutForks?.length ?? 0);
for (const fork of info.shortcutForks ?? []) { w.i32(fork.section); w.i32(fork.preferred); }
w.i32(info.shortcutStarts?.length ?? 0); (info.shortcutStarts ?? []).forEach(start);
w.bool(info.jumpHint); if (info.jumpHint) w.f64s(info.jumpHint);
w.bool(info.branchProgress);
if (info.branchProgress) {
  w.f64s(info.branchProgress.metres);
  for (const exits of info.branchProgress.exits) { w.i32(exits.length); w.i32s(exits); }
}

// ---- KSV reference, after its own constructor
const ksv: any = ksvReference;
w.tag("KSVR"); w.bool(ksv);
if (ksv) {
  w.str(ksv.track); w.f64(ksv.timeMs); w.f64(ksv.finishProgress); w.f64(ksv.finishSpeed);
  w.i32(ksv.times.length); w.f64s(ksv.times); w.f64s(ksv.progress);
  w.i32(ksv.lineProgress.length); w.f64s(ksv.lineProgress); w.f64s(ksv.lineX); w.f64s(ksv.lineZ);
  w.i32(ksv.starts.length);
  for (const s of ksv.starts) w.f64s([s.progress, s.x, s.y, s.z, s.fx, s.fz, s.speed, s.section, s.lap]);
  w.i32(ksv.gapSpans.length);
  for (const [lo, hi] of ksv.gapSpans) { w.f64(lo); w.f64(hi); }
}

w.tag("SUPP"); w.bool(reasons.length === 0); w.str(reasons.join("; "));
w.tag("END!");
writeFileSync(out, w.bytes());
// What the road itself does on this track: the families of its surface tags and whether it has rails.
const families = new Set<string>();
let railDescriptors = 0;
for (const descriptor of descriptors.keys()) {
  const tag = attribute(descriptor, "surface");
  if (tag) families.add(/^(BH|MZ|BS|JM|DJ|DF|MR|HW)/.test(tag) ? tag.slice(0, 2) : tag);
  if (attribute(descriptor, "rail")) railDescriptors++;
}
console.log(`RESULT scene=${out} track=${trackId} triangles=${surface.triangles.length} cells=${surface.cells.size} sections=${n}`
  + ` kart=${shared.kartItemId} obstacles=${obstacleCount} roadSurfaces=${[...families].sort().join(",") || "none"} railDescriptors=${railDescriptors}`
  + ` routeSurfaces=${[...new Set(sections.map(section => section.surface).filter(Boolean))].join("|") || "none"}`
  + ` native=${reasons.length ? `no (${reasons.join("; ")})` : "yes"}`);
