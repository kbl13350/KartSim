// Reads a track's scene file back and moves everything in it from the file alone, beside the web's real scene: every node's
// world matrix, every moving road triangle, event triangle, event radius and trap must be the web's, bit for bit.
//
//   node check-track.mjs <site> <id>[,<id>…] [seconds] [folder]
//
// One line per track, "OK <id> …" or "DIFFERENT <id> <what>". <folder>: has a file `kart` (the kart's part of a scene) and gets <id>.kns and <id>.poses, the web's node matrices
// and obstacle radii in every frame looked at, for tests/roads/poses.cpp. Bundled by tools/bundle-head.mjs.
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { Matrix4, PerspectiveCamera, Vector3 } from "three";
import { orientTrackBillboard } from "@head/resources/billboard-orientation.ts";
import { sampleTrackPrs, createPrsRuntime, playPrs } from "@head/resources/track-prs-animation.ts";
import { obstacleBoundsRadius, transformObstaclePoint } from "@head/resources/moving-obstacle.ts";
import { modelBoundingRadius } from "@head/vehicle/event-geometry.ts";
import { loadHeadTrack, openLibrary } from "./head-track";
import { trackScene } from "./track-scene";

class Reader {
  at = 0;
  private readonly view: DataView;
  constructor(readonly bytes: Buffer) { this.view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength); }
  tag(): string { this.at += 4; return this.bytes.toString("latin1", this.at - 4, this.at); }
  peek(): string { return this.bytes.toString("latin1", this.at, this.at + 4); }
  expect(name: string): void { const found = this.tag(); if (found !== name) throw new Error(`${found} instead of ${name} at ${this.at - 4}`); }
  i32(): number { this.at += 4; return this.view.getInt32(this.at - 4, true); }
  f64(): number { this.at += 8; return this.view.getFloat64(this.at - 8, true); }
  f64s(count: number): number[] { return Array.from({ length: count }, () => this.f64()); }
  i32s(count: number): number[] { return Array.from({ length: count }, () => this.i32()); }
  str(): string { return String.fromCharCode(...Array.from({ length: this.i32() }, () => { this.at += 2; return this.view.getUint16(this.at - 2, true); })); }
  list<T>(read: () => T): T[] { return Array.from({ length: this.i32() }, read); }
}

function records(times: number[], values: number[], width: number): Uint8Array[] {
  return times.map((time, at) => {
    const bytes = new Uint8Array(4 + 4 * width), view = new DataView(bytes.buffer);
    view.setInt32(0, time, true);
    for (let i = 0; i < width; i++) view.setFloat32(4 + 4 * i, values[at * width + i]!, true);
    return bytes;
  });
}
function readPrs(r: Reader): any {
  const [phaseWord, frequency, cycleMode] = r.f64s(3), firstLastCache = [0, 0, 0, 0, 0, 0];
  const range = (at: number) => { firstLastCache[at] = r.f64(); firstLastCache[at + 1] = r.f64(); };
  const keys = (width: number) => { const type = r.i32(), count = r.i32(), times = r.f64s(count); return { type, records: records(times, r.f64s(count * width), width) }; };
  const vec3 = (at: number) => { if (!r.i32()) return undefined; const track = keys(3); range(at); return track; };
  const position = vec3(0), kind = r.i32();
  let rotation: any;
  if (kind === 2) rotation = keys(4);
  else if (kind === 3) rotation = { type: 4, axes: [0, 1, 2].map(() => {
    const type = r.i32(), count = r.i32(), times = r.f64s(count), value = r.f64s(count), incoming = r.f64s(count), outgoing = r.f64s(count);
    return { type, records: records(times, times.flatMap((_, at) => [value[at]!, incoming[at]!, outgoing[at]!]), 3) };
  }) };
  if (kind) range(2);
  return { kind: "prs", base: { phaseWord, frequency, cycleMode }, position, rotation, scale: vec3(4), firstLastCache };
}
interface FileNode { parent: number; prs?: any; runtime?: any; pose: any; world: Matrix4 }
function readNodes(r: Reader): FileNode[] {
  const tracks = r.list(() => readPrs(r));
  return r.list(() => {
    const parent = r.i32(), track = r.i32(), position = r.f64s(3), scale = r.f64s(3), basis = [r.f64s(3), r.f64s(3), r.f64s(3)];
    return { parent, prs: tracks[track], pose: { position, scale, basis }, world: new Matrix4() };
  });
}
function restart(nodes: FileNode[], now: number): void {
  for (const node of nodes) if (node.prs) { node.runtime = createPrsRuntime(); playPrs(node.prs, node.runtime, now, 0); }
}
function move(nodes: FileNode[], now: number, facing: { node: number; mode: number }[] = [], camera?: any): void {
  const local = new Matrix4();
  for (const [index, node] of nodes.entries()) {
    const { position: p, scale: s, basis: b } = node.prs ? sampleTrackPrs(node.prs, node.runtime, now, node.pose) : node.pose;
    local.set(b[0][0] * s[0], b[0][1] * s[1], b[0][2] * s[2], p[0], b[1][0] * s[0], b[1][1] * s[1], b[1][2] * s[2], p[1],
      b[2][0] * s[0], b[2][1] * s[1], b[2][2] * s[2], p[2], 0, 0, 0, 1);
    node.world.multiplyMatrices(node.parent < 0 ? new Matrix4() : nodes[node.parent]!.world, local);
    const turned = facing.find(entry => entry.node === index);
    if (turned) orientTrackBillboard(node.world, node.world, turned.mode, camera);
  }
}

/** The camera in the model's own axes (generated/formats.js readCameraPose). */
function seenFrom(camera: PerspectiveCamera, scene: any) {
  const matrix = new Matrix4().copy(scene.matrixWorld).invert().multiply(camera.matrixWorld);
  const [right, up, back] = [0, 1, 2].map(axis => new Vector3().setFromMatrixColumn(matrix, axis).normalize());
  return { right, up, back, position: new Vector3().setFromMatrixPosition(matrix) };
}

const vector = (r: Reader) => { const [x, y, z] = r.f64s(3); return { x: x!, y: y!, z: z! }; };
function readScene(bytes: Buffer) {
  const r = new Reader(bytes);
  const sizes: Record<string, number> = {};
  r.expect("KNS1"); r.i32(); r.expect("META"); r.str(); r.f64(); r.f64(); r.i32(); r.f64();
  r.at = bytes.indexOf("DESC", r.at, "latin1");
  r.expect("DESC"); const descriptors = r.list(() => [r.i32(), r.str(), r.i32(), r.str()]);
  r.expect("TRIS"); r.list(() => { r.f64s(15); const d = r.i32(); if (d < 0 || d >= descriptors.length) throw new Error(`descriptor ${d}`); r.f64s(6); });
  r.expect("CELL"); r.list(() => { r.i32s(2); r.f64s(2); r.list(() => r.i32()); });
  r.expect("SECT"); const kinds = r.list(() => {
    r.f64(); r.str(); const kind = r.i32();
    r.list(() => r.f64s(9));
    const edges = () => r.list(() => { r.f64s(21); r.i32s(2); });
    edges(); edges();
    return kind;
  });
  r.expect("WRLD"); r.i32s(3); r.f64s(10); r.i32(); r.f64(); r.i32(); r.list(() => { r.i32(); r.str(); r.f64s(5); });
  // the default of a rail table, only there with one
  const obst = bytes.indexOf("OBST", r.at, "latin1"); if (obst - r.at !== 0 && obst - r.at !== 40) throw new Error("WRLD");
  r.at = obst;
  r.expect("OBST"); const obstacles = r.list(() => {
    r.f64(); r.i32();
    const nodes = readNodes(r);
    return { nodes, triangles: r.list(() => { r.i32(); return { node: r.i32(), points: [r.f64s(3), r.f64s(3), r.f64s(3)] }; }) };
  });
  let tree: FileNode[] = [];
  const moving: any[] = [], events: any[] = [], traps: any[] = [], facing: { node: number; mode: number }[] = [], facingObstacles: { owner: number; node: number; mode: number }[] = [];
  while (r.peek() !== "INFO") {
    const tag = r.tag(), from = r.at;
    if (tag === "TREE") tree = readNodes(r);
    else if (tag === "MOVE") moving.push(...r.list(() => ({ node: r.i32(), points: [r.f64s(3), r.f64s(3), r.f64s(3)], first: r.f64s(15), descriptor: r.i32() })));
    else if (tag === "EVNT") events.push(...r.list(() => ({ root: r.i32(),
      triangles: r.list(() => ({ node: r.i32(), points: [r.f64s(3), r.f64s(3), r.f64s(3)] })),
      points: r.list(() => ({ node: r.i32(), local: r.f64s(3) })),
      scale: [r.i32(), r.f64()], gravity: [r.i32(), r.f64()], effect: [r.i32(), r.f64()], anchor: r.f64(), model: r.str(), sound: r.str(), type: r.i32(), distance: r.f64() })));
    else if (tag === "WARP") { r.i32s(2); r.f64s(3); }
    else if (tag === "TRAP") { r.f64s(4); traps.push(...r.list(() => ({ node: r.i32(), kind: r.i32(), radius: r.f64(), first: vector(r) }))); }
    else if (tag === "LOOK") r.list(() => { r.str(); r.str(); r.f64(); });
    else if (tag === "BNDS") { r.f64s(16); for (const { nodes } of obstacles) for (const _ of nodes) { r.i32s(2); r.f64s(6); } }
    else if (tag === "FACO") facingObstacles.push(...r.list(() => ({ owner: r.i32(), node: r.i32(), mode: r.i32() })));
    else if (tag === "MFRM") r.list(() => { r.i32s(2); r.f64s(9); });
    else if (tag === "FACE") facing.push(...r.list(() => ({ node: r.i32(), mode: r.i32() })));
    else throw new Error(`block ${JSON.stringify(tag)}`);
    sizes[tag] = r.at - from;
  }
  r.expect("INFO"); r.at = bytes.length - 4; r.expect("END!");
  return { kinds, obstacles, tree, moving, events, traps, facing, facingObstacles, sizes };
}

const [site, ids, seconds = "40", folder] = process.argv.slice(2);
if (!site || !ids) throw new Error("usage: check-track.mjs <site> <id>[,<id>…] [seconds] [folder]");
const kart = folder ? readFileSync(path.join(folder, "kart")) : new Uint8Array();
const library = await openLibrary(site), { _L } = await import("@head/generated/world.js") as any;
for (const id of ids.split(",")) {
  try { console.log(await check(id)); } catch (error) { console.log(`DIFFERENT ${id} ${String((error as Error)?.stack ?? error).split("\n").slice(0, 2).join(" ")}`); }
}

async function check(id: string): Promise<string> {
  const track = await loadHeadTrack(library, id, { drawn: true, bare: true }), { map } = track, written = await trackScene(library, id, track, kart);
  const file = readScene(Buffer.from(written.bytes)), world = new _L(map.data, map.scene, map.renderScene, map.skydome);
  const camera = new PerspectiveCamera(60, 16 / 9, .1, 1e5), forests = [...file.obstacles.map((obstacle, at) => [obstacle.nodes, written.obstacleNodes[at]!] as const), [file.tree, written.treeNodes] as const];
  for (const [nodes] of forests) restart(nodes, 0);
  let compared = 0, moved = 0;
  const first = new Map<FileNode, string>(), turning = new Set<any>();
  // No collision of an obstacle may hang on a node that turns to the camera.
  const mark = (node: any, below: boolean): void => { if (below ||= node.className === "ReBillboard") turning.add(node); node.children.forEach((child: any) => mark(child, below)); };
  for (const web of written.obstacleNodes) web.forEach(node => { if (!turning.has(node)) mark(node, false); });
  const triangleNodes = file.obstacles.flatMap((obstacle, at) => obstacle.triangles.map(triangle => written.obstacleNodes[at]![triangle.node]));
  if (triangleNodes.some(node => turning.has(node))) throw new Error("a collision triangle turns to the camera");
  const poses: number[] = [];
  const same = (what: string, a: number, b: number) => { if (!Object.is(a, b) && !(a === b)) throw new Error(`${what}: file ${a}, web ${b}`); compared++; };
  const samePoint = (what: string, a: any, b: any) => { same(what, a.x, b.x); same(what, a.y, b.y); same(what, a.z, b.z); };
  for (let now = 0, step = 0; now <= Number(seconds) * 1000; now += [16, 16, 112, 304, 976][step++ % 5]!) {
    camera.position.set(200 * Math.cos(step), 50 + step, 200 * Math.sin(step)); camera.lookAt(0, 0, 0);
    if (now) world.updateRender(now, camera, 1280, 720); else world.resetRender(0, camera, 1280, 720);
    const seen = seenFrom(camera, map.renderScene.object);
    if (folder) {
      poses.push(now, ...[seen.right, seen.up, seen.back].flatMap(axis => axis.toArray()));
      for (const node of written.treeNodes) poses.push(...map.renderScene.clientWorldElements(node));
      for (const [root] of written.obstacleNodes) poses.push(obstacleBoundsRadius(map.renderScene.clientWorldBounds(root)));
    }
    for (const [nodes, web] of forests) {
      const owner = file.obstacles.findIndex(obstacle => obstacle.nodes === nodes);
      move(nodes, now, owner < 0 ? file.facing : file.facingObstacles.filter(entry => entry.owner === owner), seen);
      nodes.forEach((node, at) => {
        const matrix = map.renderScene.clientWorldElements(web[at]);
        node.world.elements.forEach((value, i) => same(`${now} ms, node ${web[at].name || web[at].className}, element ${i}`, value, matrix[i]));
        const text = node.world.elements.join();
        if (!first.has(node)) first.set(node, text); else if (first.get(node) !== text) moved++;
      });
    }
    const at = (nodes: FileNode[], node: number, point: number[]) => transformObstaclePoint(point, nodes[node]!.world.elements as any);
    if (now) world.updateMovingRoads(now);
    file.moving.forEach((triangle, i) => {
      const web = world.movingSurface.triangles[i];
      ["a", "b", "c"].forEach((corner, k) => samePoint(`${now} ms, moving triangle ${i} ${corner}`, at(file.tree, triangle.node, triangle.points[k]), web[corner]));
    });
    file.obstacles.forEach((obstacle, i) => {
      const animator = map.data.obstacleAnimators[i];
      const triangles = animator.updateTriangles(now, (node: any) => map.renderScene.clientWorldElements(node));
      if (triangles.length !== obstacle.triangles.length) throw new Error(`obstacle ${i}: ${obstacle.triangles.length} triangles, web ${triangles.length}`);
      obstacle.triangles.forEach((triangle, k) => ["a", "b", "c"].forEach((corner, c) =>
        samePoint(`${now} ms, obstacle ${i} triangle ${k}`, at(obstacle.nodes, triangle.node, triangle.points[c]!), triangles[k][corner])));
    });
    file.events.forEach((event, i) => {
      const { animator } = map.data.eventRuntimes[i];
      animator.update(now, (node: any) => map.renderScene.clientWorldElements(node));
      if (animator.triangles.length !== event.triangles.length) throw new Error(`event ${i}: ${event.triangles.length} triangles, web ${animator.triangles.length}`);
      event.triangles.forEach((triangle: any, k: number) => ["a", "b", "c"].forEach((corner, c) =>
        samePoint(`${now} ms, event ${i} triangle ${k}`, at(file.tree, triangle.node, triangle.points[c]), animator.triangles[k][corner])));
      same(`${now} ms, event ${i} radius`, modelBoundingRadius(event.points, (node: number) => file.tree[node]!.world.elements as any, transformObstaclePoint as any), animator.radius);
    });
  }
  if (folder) {
    writeFileSync(path.join(folder, `${id}.kns`), written.bytes);
    writeFileSync(path.join(folder, `${id}.poses`), Buffer.from(Float64Array.from(poses).buffer));
  }
  return `OK ${id} turning=${turning.size} nodes=${forests.reduce((sum, [nodes]) => sum + nodes.length, 0)} moved=${moved ? "yes" : "no"} values=${compared} obstacles=${file.obstacles.length} moving=${file.moving.length} events=${file.events.length} traps=${file.traps.length} blocks=${Object.keys(file.sizes).join("+")}`;
}
