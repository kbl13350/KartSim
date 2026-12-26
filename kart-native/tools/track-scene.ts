// The scene file (.kns) of a track, taken from the newest web client's own track loader (vehicle/load-track-map.ts), so that
// a track has exactly the road, course, start, obstacles, moving roads, events, warps and traps the web races it with.
// What the format cannot say exactly is refused. The program is dump-track.ts, the reader src/scene.cpp.
import { createHash } from "node:crypto";
import { Group, Matrix4 } from "three";
import { validatePrs, isTrackPrs } from "@head/resources/track-prs-animation.ts";
import { routeSurfaceKind } from "@head/world/route-tag.ts";
import { DEFAULT_ROAD_DUST_SPEED_KMH } from "@head/vehicle/road-dust-effect.ts";
import { carriedHazards } from "@head/item/hazard-scenery-items.ts";
import { createItemHazardSource } from "@head/item/item-hazards.ts";
import { ItemIdx } from "@head/item/item-catalog.ts";
import { itemCatalogFor } from "@head/item/item-race-map.ts";
import { loadHeadTrack, type HeadTrack } from "./head-track";

const SCENE_VERSION = 2;

/** One growing buffer: the largest track has a million triangles. */
class Writer {
  private view = new DataView(new ArrayBuffer(1 << 20));
  private at = 0;
  private place(size: number): number {
    const at = this.at;
    if (at + size > this.view.byteLength) {
      const wider = new Uint8Array(Math.max(at + size, 2 * this.view.byteLength));
      wider.set(new Uint8Array(this.view.buffer, 0, at));
      this.view = new DataView(wider.buffer);
    }
    this.at += size;
    return at;
  }
  get size(): number { return this.at; }
  tag(name: string): void { if (name.length !== 4) throw new Error(`bad tag ${name}`); this.raw(Buffer.from(name, "latin1")); }
  i32(value: number): void {
    if (!Number.isInteger(value) || value < -2147483648 || value > 2147483647) throw new Error(`not an int32: ${value}`);
    const at = this.place(4); this.view.setInt32(at, value, true);
  }
  bool(value: unknown): void { this.i32(value ? 1 : 0); }
  f64(value: number): void {
    if (typeof value !== "number") throw new Error(`not a number: ${String(value)}`);
    const at = this.place(8); this.view.setFloat64(at, value, true);
  }
  f64s(values: ArrayLike<number>): void { for (let i = 0; i < values.length; i++) this.f64(values[i]!); }
  i32s(values: ArrayLike<number>): void { for (let i = 0; i < values.length; i++) this.i32(values[i]!); }
  /** UTF-16 code units, the way JavaScript indexes a string. */
  str(text: string): void {
    this.i32(text.length);
    const at = this.place(2 * text.length);
    for (let i = 0; i < text.length; i++) this.view.setUint16(at + 2 * i, text.charCodeAt(i), true);
  }
  vec(v: { x: number; y: number; z: number }): void { this.f64(v.x); this.f64(v.y); this.f64(v.z); }
  raw(bytes: Uint8Array): void { const at = this.place(bytes.length); new Uint8Array(this.view.buffer).set(bytes, at); }
  bytes(): Uint8Array { return new Uint8Array(this.view.buffer, 0, this.at); }
}

// ---------------------------------------------------------------- nodes that carry something

interface Pose { position: ArrayLike<number>; scale: ArrayLike<number>; basis: ArrayLike<number>[] }
interface TreeNode { node: any; parent: number; pose: Pose; prs?: any }

const own = (node: any): Pose => ({ position: node.position, scale: node.scale, basis: node.transform });
/** readPoseOverrideFallback (generated/formats.js hj): what an animated root keeps of the pose of its movable object. */
function normalized(pose: Pose): Pose {
  const length = [0, 1, 2].map(axis => {
    const value = Math.hypot(pose.basis[0]![axis]!, pose.basis[1]![axis]!, pose.basis[2]![axis]!);
    return value === 0 ? 1 : value;
  });
  return { position: pose.position, basis: Array.from(pose.basis, row => [row[0]! / length[0]!, row[1]! / length[1]!, row[2]! / length[2]!]),
    scale: length.map((value, axis) => pose.scale[axis]! * value) };
}
/** track-scene-assembly.js buildNode: a node as the web's scene moves it. */
function treeNode(node: any, parent: number, overrides: Map<any, Pose | undefined> | undefined): TreeNode {
  const where = String(node.name || node.className).split("\0")[0];
  if (node.slotOccurrences?.[0]) throw new Error(`${where} is switched by a visibility controller`);
  const prs = node.slotOccurrences?.[1]?.value, override = overrides?.get(node);
  if (prs) {
    if (!isTrackPrs(prs)) throw new Error(`${where} has an animation of an unknown kind`);
    const issue = validatePrs(prs);
    if (issue) throw new Error(`${where}: ${issue}`);
  }
  return { node, parent, prs, pose: !override ? own(node) : prs ? normalized(override) : override };
}
const view = (record: Uint8Array) => new DataView(record.buffer, record.byteOffset, record.byteLength);
const keyTime = (record: Uint8Array) => view(record).getInt32(0, true);

class Scene {
  readonly w = new Writer();
  private readonly overrides: Map<any, Pose | undefined>;
  private readonly rootOf = new Map<any, any>();
  /** Nodes that stand in two of the scene's roots: the web knows only the last one's matrix. */
  private readonly shared = new Set<any>();
  billboards = 0;

  constructor(track: HeadTrack) {
    this.overrides = track.sceneOptions?.rootPoseOverrides ?? new Map();
    for (const root of new Set([track.model.root.scene, ...(track.sceneOptions?.additionalRoots ?? [])])) {
      const walk = (node: any) => {
        if (this.rootOf.has(node)) this.shared.add(node); else this.rootOf.set(node, root);
        node.children.forEach(walk);
      };
      walk(root);
    }
  }

  /**
   * The nodes below `root` that carry something and those above them, parents first; `whole`: every node. Collision
   * hangs on the nodes of `wanted`; those of `sized` only add to a radius, which decides how near the kart must be before
   * the web looks at the object at all. A node that turns to the camera is written in the pose it has in the model and named
   * in FACO (an obstacle's) or, under collision, in `facing`, for the block FACE.
   */
  tree(root: any, wanted: Set<any>, sized: Set<any> | "whole", into: TreeNode[], index: Map<any, number>, facing?: Set<any>): void {
    if (this.rootOf.get(root) !== root) throw new Error(`${root.name || root.className} is not a root of the web's scene`);
    const above = (nodes: Set<any>) => {
      const found = new Set<any>();
      const mark = (node: any): boolean => {
        let keep = nodes.has(node);
        for (const child of node.children) keep = mark(child) || keep;
        if (keep) found.add(node);
        return keep;
      };
      mark(root);
      return found;
    };
    const needed = above(wanted), kept = sized === "whole" ? undefined : above(new Set([...wanted, ...sized]));
    const walk = (node: any, parent: number) => {
      if (kept && !kept.has(node)) return;
      const where = node.name || node.className;
      if (this.shared.has(node)) throw new Error(`${where} stands in the scene twice`);
      // The web leaves the matrices below such a node as they are.
      if (needed.has(node) && node.nodeEnabled === 0) throw new Error(`${where} is switched off`);
      if (node.className === "ReBillboard") {
        if (needed.has(node) && !facing) throw new Error(`${where} turns to the camera`);
        facing?.add(node);
        this.billboards++;
      }
      const at = into.length;
      into.push(treeNode(node, parent, this.overrides));
      index.set(node, at);
      for (const child of node.children) walk(child, at);
    };
    walk(root, -1);
  }
  root(node: any): any {
    const root = this.rootOf.get(node);
    if (!root) throw new Error(`${node?.name || node?.className} is not in the web's scene`);
    return root;
  }

  /** The animations, then the nodes: the same records in OBST and TREE. */
  writeNodes(nodes: TreeNode[]): void {
    const { w } = this, animated = nodes.filter(entry => entry.prs);
    w.i32(animated.length);
    animated.forEach(entry => this.writePrs(entry.prs));
    w.i32(nodes.length);
    let track = 0;
    for (const { parent, pose, prs } of nodes) {
      w.i32(parent); w.i32(prs ? track++ : -1);
      w.f64s([pose.position[0]!, pose.position[1]!, pose.position[2]!]); w.f64s([pose.scale[0]!, pose.scale[1]!, pose.scale[2]!]);
      for (let row = 0; row < 3; row++) w.f64s([pose.basis[row]![0]!, pose.basis[row]![1]!, pose.basis[row]![2]!]);
    }
  }
  // The keys the way resources/track-prs-animation.ts compileTrack() reads them.
  private keyRange(track: any, property: any, cacheIndex: number): void {
    const records: Uint8Array[] = "records" in track ? track.records : (track.axes ?? track.components).flatMap((axis: any) => axis.records);
    if (records.length === 0) { this.w.f64s([property.firstLastCache[cacheIndex] | 0, property.firstLastCache[cacheIndex + 1] | 0]); return; }
    let start = Infinity, stop = -Infinity;
    for (const record of records) { const time = keyTime(record); if (time < start) start = time; if (time > stop) stop = time; }
    this.w.f64s([start, stop]);
  }
  private keys(track: any, width: number): void {
    const { w } = this;
    w.i32(track.type); w.i32(track.records.length);
    w.f64s(track.records.map(keyTime));
    w.f64s(track.records.flatMap((record: Uint8Array) => Array.from({ length: width }, (_, index) => view(record).getFloat32(4 + 4 * index, true))));
  }
  private vec3Channel(track: any, property: any, cacheIndex: number): void {
    this.w.bool(track);
    if (!track) return;
    this.keys(track, 3);
    this.keyRange(track, property, cacheIndex);
  }
  private writePrs(property: any): void {
    const { w } = this, { phaseWord, frequency, cycleMode } = property.base, rotation = property.rotation;
    if (![0, 1, 2].includes(cycleMode)) throw new Error(`animation cycle mode ${cycleMode}`);
    w.f64s([phaseWord, frequency, cycleMode]);
    this.vec3Channel(property.position, property, 0);
    if (!rotation) w.i32(0);
    else if ("records" in rotation) { w.i32(2); this.keys(rotation, 4); }
    else {
      w.i32(3);
      for (const axis of rotation.axes ?? rotation.components) {
        const records = axis.records as Uint8Array[], part = (at: number) => records.map(record => at === 4 || axis.type === 0 ? view(record).getFloat32(at, true) : 0);
        w.i32(axis.type); w.i32(records.length);
        w.f64s(records.map(keyTime)); w.f64s(part(4)); w.f64s(part(8)); w.f64s(part(12));
      }
    }
    if (rotation) this.keyRange(rotation, property, 2);
    this.vec3Channel(property.scale, property, 4);
  }
}

// ---------------------------------------------------------------- a track

/** The web turns frames of a licence course that look back up the road round, but for time attack alone (license/license-course.ts): those a race with others has otherwise. */
async function raceFrames(library: any, id: string, solo: any): Promise<{ section: number; at: number; frame: any }[]> {
  const { data } = (await loadHeadTrack(library, id, { mode: "speed-individual" })).map;
  const text = (route: any) => JSON.stringify([route.start, route.firstSection, route.lastSection, route.sections.map((section: any) =>
    [section.length, section.surface, section.frames.length, section.outgoing.map((edge: any) => [edge.section, edge.gate.final]), section.incoming.map((edge: any) => [edge.section, edge.gate.final])])]);
  if (text(data) !== text(solo)) throw new Error("the course of a race with others differs in more than its frames");
  return data.sections.flatMap((other: any, section: number) => other.frames.flatMap((frame: any, at: number) =>
    JSON.stringify(frame) === JSON.stringify(solo.sections[section].frames[at]) ? [] : [{ section, at, frame }]));
}

const attribute = (descriptor: any, name: string): string | undefined =>
  descriptor.road.attributes.find((entry: any) => entry.name === name)?.value;
const KIND: Record<string, number> = { rail: 1, "rail-rain": 2, warpnext: 4 };
const CELL_FACTOR = 67108864;

/** `kart`: the kart's part of the scene, or nothing. The nodes are the web's own, in the file's order. */
export async function trackScene(library: any, id: string, track: HeadTrack, kart: Uint8Array):
  Promise<{ bytes: Uint8Array; report: string; obstacleNodes: any[][]; treeNodes: any[] }> {
  const { map } = track, data = map.data;
  const { _L } = await import("@head/generated/world.js") as any;
  // The web's own world: it refuses what it cannot drive on and builds the grid.
  const world = new _L(data, new Group(), map.renderScene), surface = world.surface, sections: any[] = world.sections;
  const scene = new Scene(track), { w } = scene;
  w.tag("KNS1"); w.i32(SCENE_VERSION);
  w.tag("META");
  // The last two values of META, the kart's item id and the obstacles' phase, belong to the kart's part.
  w.str(id); w.f64(data.lapTarget); w.f64(16); w.bool(false); w.f64(7);
  const headBytes = w.size;
  w.raw(kart);

  const moving: any[] = data.movingRoadTriangles, descriptors = new Map<any, number>();
  for (const triangle of [...surface.triangles, ...moving])
    if (!descriptors.has(triangle.roadDescriptor)) descriptors.set(triangle.roadDescriptor, descriptors.size);
  w.tag("DESC"); w.i32(descriptors.size);
  for (const descriptor of descriptors.keys())
    for (const value of [attribute(descriptor, "surface"), attribute(descriptor, "rail")]) { w.bool(value !== undefined); w.str(value ?? ""); }
  w.tag("TRIS"); w.i32(surface.triangles.length);
  const heights: [number, number][] = [];
  for (const t of surface.triangles) {
    let low = t.a.y, high = t.a.y;
    for (const { y } of [t.b, t.c]) { if (y < low) low = y; if (y > high) high = y; }
    heights.push([low, high]);
    for (const v of [t.a, t.b, t.c, t.normal, t.auxiliaryDirection]) w.vec(v);
    w.i32(descriptors.get(t.roadDescriptor)!);
    w.f64s([t.minX, t.maxX, t.minZ, t.maxZ, low, high]);
  }
  w.tag("CELL"); w.i32(surface.cells.size);
  for (const [key, occupants] of surface.cells as Map<number, number[]>) {
    const x = Math.round(key / CELL_FACTOR), y = key - x * CELL_FACTOR;
    if (x * CELL_FACTOR + y !== key) throw new Error(`cannot decode cell key ${key}`);
    let low = Infinity, high = -Infinity;
    for (const index of occupants) { const [a, b] = heights[index]!; if (a < low) low = a; if (b > high) high = b; }
    w.i32(x); w.i32(y); w.f64s([low, high]); w.i32(occupants.length); w.i32s(occupants);
  }

  // ---- route
  const labels = new Map<string, number>();
  const edge = (e: any) => {
    for (const triangle of e.gate.triangles) for (const point of triangle.slice(0, 3)) w.vec(point);
    w.vec(e.gate.normal); w.bool(e.gate.final); w.i32(e.section);
  };
  w.tag("SECT"); w.i32(sections.length);
  for (const section of sections) {
    const kind = routeSurfaceKind(section.surface);
    if (kind === "unclosed") throw new Error(`route label ${section.surface}`);
    if (section.surface) labels.set(section.surface, (labels.get(section.surface) ?? 0) + 1);
    w.f64(section.length); w.str(section.surface); w.i32(KIND[kind] ?? 0);
    w.i32(section.frames.length);
    for (const frame of section.frames) { w.vec(frame.position); w.vec(frame.forward); w.vec(frame.up); }
    w.i32(section.outgoing.length); section.outgoing.forEach(edge);
    w.i32(section.incoming.length); section.incoming.forEach(edge);
  }
  w.tag("WRLD");
  w.i32(data.firstSection); w.i32(data.lastSection);
  w.bool(true); w.f64(data.lapTarget);
  w.vec(data.start.position); w.vec(data.start.forward); w.vec(data.start.up);
  w.bool(data.railCaptureDistance !== undefined); w.f64(data.railCaptureDistance ?? 0);
  const rail = (config: any) => w.f64s([config.minVelocity, config.maxVelocity, config.accelFactor, config.resistFactor, config.gravityFactor]);
  w.bool(data.railConfig); w.i32(data.railConfig?.records.length ?? 0);
  for (const record of data.railConfig?.records ?? []) { w.bool(typeof record.id === "string"); w.str(record.id ?? ""); rail(record); }
  if (data.railConfig) rail(data.railConfig.defaultConfig);

  // ---- obstacles, each with its whole tree. One without a triangle still takes one of the eight places of a tick.
  const animators: any[] = data.obstacleAnimators;
  const trees = animators.map(animator => {
    const nodes: TreeNode[] = [], index = new Map<any, number>();
    scene.tree(animator.renderRoot, new Set(animator.bindings.map((binding: any) => binding.node)), "whole", nodes, index);
    return { nodes, index };
  });
  w.tag("OBST"); w.i32(animators.length);
  animators.forEach((animator, at) => {
    const press = ["", "hard-stop", "directional"].indexOf(animator.pressMode ?? "");
    if (press < 0) throw new Error(`press mode ${animator.pressMode}`);
    w.f64(animator.velFactor); w.i32(press);
    scene.writeNodes(trees[at]!.nodes);
    w.i32(animator.bindings.length);
    for (const binding of animator.bindings) {
      w.i32(at); w.i32(trees[at]!.index.get(binding.node)!);
      for (const point of [binding.localA, binding.localB, binding.localC]) w.f64s([point[0], point[1], point[2]]);
    }
  });

  // ---- everything else that moves: one forest
  const events = (data.eventRuntimes as any[]).map(runtime => ({ runtime, projection: runtime.projection, animator: runtime.animator }));
  const traps = await trapSource(library, map);
  const wanted = new Map<any, { collision: Set<any>; sized: Set<any> }>(), want = (node: any, kind: "collision" | "sized" = "collision") => {
    const root = scene.root(node);
    if (!wanted.has(root)) wanted.set(root, { collision: new Set(), sized: new Set() });
    wanted.get(root)![kind].add(node);
  };
  for (const triangle of moving) want(triangle.origin.mesh.node);
  for (const { projection, animator } of events) {
    want(projection.renderRoot);
    for (const { node } of animator.bindings) want(node);
    for (const { node } of animator.modelPoints) want(node, "sized");
  }
  for (const hazard of traps?.source.hazards ?? []) want(hazard.anchor);
  const nodes: TreeNode[] = [], index = new Map<any, number>(), facing = new Set<any>();
  for (const [root, { collision, sized }] of wanted) scene.tree(root, collision, sized, nodes, index, facing);
  if (nodes.length) { w.tag("TREE"); scene.writeNodes(nodes); }
  if (moving.length) {
    w.tag("MOVE"); w.i32(moving.length);
    for (const triangle of moving) {
      const { mesh, localIndices } = triangle.origin;
      w.i32(index.get(mesh.node)!);
      for (const corner of localIndices) w.f64s(mesh.node.vertexData.positions[corner].slice(0, 3));
      for (const v of [triangle.a, triangle.b, triangle.c, triangle.normal, triangle.auxiliaryDirection]) w.vec(v);
      w.i32(descriptors.get(triangle.roadDescriptor)!);
    }
  }
  if (events.length) {
    w.tag("EVNT"); w.i32(events.length);
    for (const { projection, animator } of events) {
      w.i32(index.get(projection.renderRoot)!);
      w.i32(animator.bindings.length);
      for (const { node, localA, localB, localC } of animator.bindings) {
        w.i32(index.get(node)!);
        for (const point of [localA, localB, localC]) w.f64s([point[0], point[1], point[2]]);
      }
      w.i32(animator.modelPoints.length);
      for (const { node, local } of animator.modelPoints) { w.i32(index.get(node)!); w.f64s([local[0], local[1], local[2]]); }
      const { scalePercent, gravity, effect, rearmAnchorInitial } = projection;
      w.bool(scalePercent !== undefined); w.f64(scalePercent ?? 0);
      w.bool(gravity !== undefined); w.f64(gravity ?? 0);
      w.bool(effect); w.f64(effect?.tickMs ?? 0);
      w.f64(rearmAnchorInitial === "uninitialized-target-heap" ? -1 : rearmAnchorInitial);
      w.str(effect?.model ?? ""); w.str(effect?.soundName ?? ""); w.i32(effect?.soundType ?? -1); w.f64(effect?.distance ?? -1);
    }
  }
  const { warp } = data, warps = sections.filter(section => section.surface === "warpnext").length;
  if (warp || warps) {
    w.tag("WARP");
    w.bool(warp?.inType === "fairy"); w.bool(warp?.outType === "fairy"); w.f64(warp?.outTime ?? NaN);
    w.f64(warp ? Number(!!warp.outFovAdjust) : NaN); w.f64(warp?.outFovBase ?? NaN);
  }
  if (traps) {
    w.tag("TRAP");
    w.f64s([traps.source.cooldownMs, traps.trapMs, traps.escapeImmunityMs, traps.knockbackMs]);
    w.i32(traps.source.hazards.length);
    for (const hazard of traps.source.hazards) {
      w.i32(index.get(hazard.anchor)!); w.i32(["waterMine", "forceZone"].indexOf(hazard.kind)); w.f64(hazard.radius); w.vec(hazard.position);
    }
  }
  w.tag("LOOK"); w.i32(descriptors.size);
  for (const descriptor of descriptors.keys()) {
    // roadDustEffectName (vehicle/road-dust-effect.ts)
    const dust = attribute(descriptor, "dust"), velocity = Number.parseFloat(attribute(descriptor, "dustVel") ?? "");
    w.str(attribute(descriptor, "sound") ?? ""); w.str(dust && /^\w+$/.test(dust) ? dust : "");
    w.f64(Number.isFinite(velocity) ? velocity : DEFAULT_ROAD_DUST_SPEED_KMH);
  }
  if (animators.length) {
    // An obstacle's radius is that of the scene's culling box of its root (world/obstacle-lifecycle.ts, generated/formats.js Gp).
    const turn = new Group();
    turn.rotation.x = -Math.PI / 2;
    turn.updateMatrix();
    w.tag("BNDS"); w.f64s(new Matrix4().multiplyMatrices(new Matrix4(), turn.matrix).elements);
    for (const { nodes } of trees) for (const { node } of nodes) {
      if (![0, 1, 2, 3].includes(node.cullingTraversalMode)) throw new Error(`culling mode ${node.cullingTraversalMode}`);
      w.i32(node.cullingTraversalMode); w.bool(node.nodeEnabled !== 0);
      w.f64s([...node.bounds0.min.slice(0, 3), ...node.bounds0.max.slice(0, 3)]);
    }
  }
  const turned = trees.flatMap(({ nodes }, owner) => nodes.flatMap(({ node }, at) => node.className === "ReBillboard" ? [[owner, at, node]] : [])) as [number, number, any][];
  if (turned.length) {
    w.tag("FACO"); w.i32(turned.length);
    for (const [owner, at, node] of turned) {
      if (node.orientationMode !== 4) throw new Error(`${node.name} turns to the camera in mode ${node.orientationMode}`);
      w.i32(owner); w.i32(at); w.i32(node.orientationMode);
    }
  }
  if (facing.size) {
    w.tag("FACE"); w.i32(facing.size);
    for (const node of facing) {
      if (node.orientationMode !== 4) throw new Error(`${node.name} turns to the camera in mode ${node.orientationMode}`);
      w.i32(index.get(node)!); w.i32(node.orientationMode);
    }
  }
  const frames = map.licenseModel ? await raceFrames(library, id, data) : [];
  if (frames.length) {
    w.tag("MFRM"); w.i32(frames.length);
    for (const { section, at, frame } of frames) { w.i32(section); w.i32(at); w.vec(frame.position); w.vec(frame.forward); w.vec(frame.up); }
  }
  const lapLength = writeInfo(w, surface, sections, data.firstSection);
  w.tag("KSVR"); w.bool(false);
  w.tag("SUPP"); w.bool(true); w.str("");
  w.tag("END!");
  const report = [`head=${headBytes}`, `model=${createHash("sha256").update(track.bytes).digest("hex")}`, `path=${JSON.stringify(map.path)}`, `triangles=${surface.triangles.length}`,
    `cells=${surface.cells.size}`, `sections=${sections.length}`, `laps=${data.lapTarget}`, `lap=${lapLength.toFixed(1)}`, `obstacles=${animators.length}`,
    `moving=${moving.length}`, `events=${events.length}`, `warps=${warps}${warp ? `/${warp.inType ?? "-"}` : ""}`, `traps=${traps?.source.hazards.length ?? 0}`,
    `rail=${data.railCaptureDistance ?? "none"}`, `nodes=${nodes.length}`, `billboards=${scene.billboards}`, `facing=${facing.size}`, `raceFrames=${frames.length}`, `labels=${JSON.stringify([...labels.keys()].join("|"))}`].join(" ");
  return { bytes: w.bytes(), report, obstacleNodes: trees.map(tree => tree.nodes.map(entry => entry.node)), treeNodes: nodes.map(entry => entry.node) };
}

/** loadHazardTraps (item/hazard-traps.ts) without its presenter. */
async function trapSource(library: any, map: any) {
  const objects = map.hazardSceneryObjects ?? [];
  const anchors = new Set(carriedHazards(objects).filter(hazard => hazard.kind === "waterMine" || hazard.kind === "forceZone").map(hazard => hazard.anchor));
  const trackObjects = objects.filter((object: any) => anchors.has(object.object));
  if (!trackObjects.length) return undefined;
  const catalog = await itemCatalogFor(library), source = createItemHazardSource({ root: { kind: "track", trackObjects } } as any, catalog);
  if (!source.hazards.length) return undefined;
  const mine = catalog.get(ItemIdx.waterMine)?.behaviour, spring = catalog.get(ItemIdx.forceZone)?.behaviour;
  for (const hazard of source.hazards)
    if (!(hazard.kind === "waterMine" ? mine : hazard.kind === "forceZone" ? spring : undefined)?.effectMs) throw new Error(`the trap ${hazard.kind} has no duration`);
  return { source, trapMs: mine?.effectMs ?? 0, escapeImmunityMs: mine?.escapeShieldMs ?? 0, knockbackMs: spring?.effectMs ?? 0 };
}

/**
 * The block the trainer's program needs of a track, here only with the gates, the main loop and the length of a lap,
 * measured as bench/kartrl.ts buildTrackInfo does. A track to train on is written by dump-scene.ts.
 */
function writeInfo(w: Writer, surface: any, sections: any[], firstSection: number): number {
  const known = new Map<any, any>();
  const gate = (g: any) => {
    let found = known.get(g);
    if (found) return found;
    const points = [...g.triangles[0], ...g.triangles[1]], of = (axis: string) => points.map(point => point[axis]);
    const x = (Math.min(...of("x")) + Math.max(...of("x"))) / 2, z = (Math.min(...of("z")) + Math.max(...of("z"))) / 2, low = Math.min(...of("y"));
    const fraction = surface.queryBest({ x, y: low + 12, z }, { x: 0, y: -30, z: 0 }, false);
    const length = Math.hypot(g.normal.x, g.normal.y, g.normal.z) || 1;
    found = { c: { x, y: fraction <= 1 ? low + 12 - 30 * fraction : low, z }, n: { x: g.normal.x / length, y: g.normal.y / length, z: g.normal.z / length } };
    known.set(g, found);
    return found;
  };
  // On some reversed tracks no gate leads into the section of a branch that ends blind the other way round.
  const gateIn = sections.map(section => gate((section.incoming[0] ?? section.outgoing[0]).gate));
  const gateOut = sections.map(section => gate((section.outgoing[0] ?? section.incoming[0]).gate));
  const next = sections.map((section, at) => section.outgoing[0]?.section ?? at);
  const chord = sections.map((_, at) => Math.hypot(gateOut[at].c.x - gateIn[at].c.x, gateOut[at].c.y - gateIn[at].c.y, gateOut[at].c.z - gateIn[at].c.z));
  let lapLength = 0;
  for (let at = firstSection, count = 0; count <= sections.length; count++) { lapLength += chord[at]!; at = next[at]; if (at === firstSection) break; }
  w.tag("INFO"); w.i32(sections.length);
  for (const { c, n } of [...gateIn, ...gateOut]) { w.vec(c); w.vec(n); }
  w.i32s(next); w.f64s(chord); w.f64(lapLength);
  w.bool(false); w.bool(false); w.f64(0);           // distances of the sections
  w.i32(0);                                         // places to start practising
  w.f64s(chord.map(() => 0)); w.f64s(chord.map(() => 0)); w.i32(firstSection);
  w.i32(0); w.i32(0); w.bool(false); w.bool(false); // forks, their starts, the jump hint, the branches
  return lapLength;
}
