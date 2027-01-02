import { writeFileSync } from "node:fs";
import { loadRailRegistry } from "./rail-config";
import { KartEnv } from "./kartenv";
import { buildTrackInfo, RlEnv } from "./kartrl";
import { encodeAction } from "./action-space";

const trackId = process.argv[2] ?? "village_I04";
const out = process.argv[3] ?? "trace.json";
const decisions = Number(process.argv[4] ?? 100);
const profile = process.argv[5] ?? "cruise";
const seed = Number(process.argv[6] ?? 1);
const track = `${trackId}-track.1s`;
const railConfig = await loadRailRegistry(track);
const shared = new KartEnv({ track, trackId, param: "practiceV1-param.xml", laps: 1, kartItemId: 1636, speedGrade: 7, version: "国服", railConfig });
const info = buildTrackInfo(shared);
const env = new RlEnv(shared, info, { repeat: 2, maxSteps: 100000, officialProb: 0, rng: () => 0.5, finishAware: true, finishDriftGuard: false });
env.reset();

const seq = [0, 1, 2, 1, 0, 0, 0, 1, 2, 2, 1, 0];
let randomState = seed >>> 0;
function random(): number {
  randomState = (randomState + 0x6d2b79f5) >>> 0;
  let v = randomState;
  v = Math.imul(v ^ (v >>> 15), v | 1);
  v ^= v + Math.imul(v ^ (v >>> 7), v | 61);
  return ((v ^ (v >>> 14)) >>> 0) / 4294967296;
}
const actions: number[] = [];
if (profile !== "lap") for (let i = 0; i < decisions; i++) {
  let action: number;
  if (profile === "fuzz") {
    const steer = random() < 0.62 ? 0 : 1 + Math.floor(random() * 3);
    const accel = random() < 0.86 ? 1 : random() < 0.75 ? 0 : 2;
    action = encodeAction([steer, accel, random() < 0.08 ? 1 : 0,
      random() < 0.02 ? 1 : 0, random() < 0.01 ? 1 : 0]);
  } else if (profile === "harsh") {
    const steer = i % 11 < 4 ? 1 : i % 11 < 8 ? 2 : 0;
    const accel = i % 23 < 3 ? 2 : 1;
    const drift = i % 5 < 3 ? 1 : 0;
    const boost = i % 37 < 4 ? 1 : 0;
    action = encodeAction([steer, accel, drift, boost, 0]);
  } else {
    const phase = Math.floor(i / 20) % 4;
    const steer = seq[i % seq.length]! % 3;
    action = encodeAction([steer, 1, phase === 2 && (i % 7 < 3) ? 1 : 0, 0, 0]);
  }
  actions.push(action);
}

// A lap profile steers at the gate-centre polyline: enough to keep a trace
// alive for a whole lap without a learned policy.
const loopSections: number[] = [];
for (let s = shared.road.firstSection, guard = 0; guard <= info.next.length; guard++) {
  loopSections.push(s);
  s = info.next[s]!;
  if (s === shared.road.firstSection) break;
}
const routePoints: { x: number; y: number; z: number }[] = [];
for (const s of loopSections) {
  for (const frame of (shared.road.sections[s]?.frames ?? [])) routePoints.push(frame.position);
}
let routeAt = 0;
const ROUTE = routePoints.length;
const routePoint = (index: number) => routePoints[((index % ROUTE) + ROUTE) % ROUTE]!;
{
  const body = (env.env as any).v.body;
  let bestDistance = Infinity;
  for (let i = 0; i < routePoints.length; i++) {
    const p = routePoints[i]!;
    const dx = p.x - body.position.x, dz = p.z - body.position.z;
    const distance = dx * dx + dz * dz;
    if (distance < bestDistance) { bestDistance = distance; routeAt = i; }
  }
}
function lapAction(): number {
  const body = (env.env as any).v.body;
  let best = routeAt, bestDistance = Infinity;
  for (let i = routeAt; i <= routeAt + 96; i++) {
    const p = routePoint(i);
    const dx = p.x - body.position.x, dz = p.z - body.position.z;
    const distance = dx * dx + dz * dz;
    if (distance < bestDistance) { bestDistance = distance; best = i; }
  }
  routeAt = best % ROUTE;
  const speed = Math.hypot(body.linearVelocity.x, body.linearVelocity.z);
  const lookahead = 12 + speed * 0.9;
  let target = routePoint(routeAt);
  let travelled = 0;
  let previous = target;
  for (let step = 1; step < 600; step++) {
    const index = (routeAt + step) % routePoints.length;
    const point = routePoint(index);
    travelled += Math.hypot(point.x - previous.x, point.z - previous.z);
    target = point;
    previous = point;
    if (travelled >= lookahead) break;
  }
  const dx = target.x - body.position.x, dz = target.z - body.position.z;
  const side = body.right.x * dx + body.right.z * dz;
  const distance = Math.max(1e-6, Math.hypot(dx, dz));
  const angle = Math.asin(Math.max(-1, Math.min(1, side / distance)));
  let steer = angle > 0.05 ? 1 : angle < -0.05 ? 2 : 0;
  let accel = 1;
  if (Math.abs(angle) > 0.12 && speed > 15) accel = 2;
  else if (Math.abs(angle) > 0.05 && speed > 22) accel = 0;
  else if (speed > 28) accel = 0;
  return encodeAction([steer, accel, 0, 0, 0]);
}

function snap(value: any, depth = 0): any {
  if (typeof value === "number" || typeof value === "boolean" || typeof value === "string") return value;
  if (value === null || value === undefined) return value === null ? null : undefined;
  if (Array.isArray(value)) return depth > 4 ? null : value.map((x) => snap(x, depth + 1));
  if (typeof value === "object") {
    const keys = Object.keys(value);
    const vectorLike = keys.length <= 4 && keys.every((key) => key === "x" || key === "y" || key === "z" || key === "w");
    if (vectorLike && typeof value.x === "number" && typeof value.y === "number" && typeof value.z === "number") {
      const v: any = { x: value.x, y: value.y, z: value.z };
      if (typeof value.w === "number") v.w = value.w;
      return v;
    }
    if (depth > 3) return null;
    const res: any = {};
    for (const key of keys) {
      const s = snap(value[key], depth + 1);
      if (s !== undefined) res[key] = s;
    }
    return res;
  }
  return undefined;
}

const vehicle: any = env.env.v;
const surface: any = shared.world.surface;
const world: any = shared.world;
const triIndex = new Map<any, number>();
surface.triangles.forEach((t: any, i: number) => triIndex.set(t, i));
let substepIndex = 0;
let pending: any[] = [];
let queries: any[] = [];
function attrs(hit: any): any {
  const list = hit?.roadDescriptor?.road?.attributes;
  if (!Array.isArray(list)) return null;
  const out: any = {};
  for (const a of list) if (a.name === "surface" || a.name === "rail") out[a.name] = a.value;
  return out;
}
const ray = world.rayQuery.bind(world);
world.rayQuery = (origin: any, movement: any, walls: any) => {
  const hit = ray(origin, movement, walls);
  queries.push({ k: "ray", o: [origin.x, origin.y, origin.z], m: [movement.x, movement.y, movement.z], w: walls ? 1 : 0,
    hit: hit ? { p: [hit.point.x, hit.point.y, hit.point.z], n: [hit.normal.x, hit.normal.y, hit.normal.z],
      sv: [hit.surfaceVelocity.x, hit.surfaceVelocity.y, hit.surfaceVelocity.z],
      aux: [hit.auxiliaryDirection.x, hit.auxiliaryDirection.y, hit.auxiliaryDirection.z],
      f: hit.fraction, a: attrs(hit), obs: hit.obstacleSource === true } : null });
  return hit;
};
const obb = surface.queryObb.bind(surface);
surface.queryObb = (box: any) => {
  const hits = obb(box);
  queries.push({ k: "obb", box: snap(box), hits: hits.map((h: any) => ({
    n: [h.normal.x, h.normal.y, h.normal.z],
    p: [h.point.x, h.point.y, h.point.z],
  })) });
  return hits;
};

const proto = Object.getPrototypeOf(vehicle);
const originalStep = proto.stepSubstep;
const frames: any[] = [];
const seenFrameKeys = new Set<string>();
class TraceReset extends Error {}
const snapAll = function (this: any) {
  return {
    body: snap(this.body),
    wheels: (() => {
      const s: any = snap(this.wheels) ?? {};
      s.roadAttrs = attrs({ roadDescriptor: this.wheels.roadDescriptor });
      s.rail = !!this.wheels.railContactDescriptor;
      return s;
    })(),
    runtime: snap(this.runtime),
    state: snap(this.state),
  };
};
const originalJump = proto.applyJumpSurfaceTuning;
proto.applyJumpSurfaceTuning = function (this: any) {
  if (substepIndex > 0) {
    const key = `start:${substepIndex}`;
    if (seenFrameKeys.has(key)) throw new TraceReset("duplicate frame start");
    seenFrameKeys.add(key);
    frames.push({ kind: "start", i: substepIndex, now: this.clock.lastMs, snap: snapAll.call(this) });
  }
  return originalJump.call(this);
};
const originalSync = proto.syncPresentationFields;
proto.syncPresentationFields = function (this: any) {
  const result = originalSync.call(this);
  if (substepIndex > 0) {
    const key = `end:${substepIndex}`;
    if (seenFrameKeys.has(key)) throw new TraceReset("duplicate frame end");
    seenFrameKeys.add(key);
    frames.push({ kind: "end", i: substepIndex, now: this.clock.lastMs, snap: snapAll.call(this) });
  }
  return result;
};
proto.stepSubstep = function (this: any, seconds: number, input: any, track2: any) {
  const index = substepIndex++;
  const wheelSnap = () => {
    const s: any = snap(this.wheels) ?? {};
    s.roadAttrs = attrs({ roadDescriptor: this.wheels.roadDescriptor });
    s.rail = !!this.wheels.railContactDescriptor;
    return s;
  };
  const before = {
    body: snap(this.body),
    wheels: wheelSnap(),
    runtime: snap(this.runtime),
    state: snap(this.state),
  };
  queries = [];
  const result = originalStep.call(this, seconds, input, track2);
  const after = {
    body: snap(this.body),
    wheels: wheelSnap(),
    runtime: snap(this.runtime),
    state: snap(this.state),
  };
  pending.push({
    i: index, seconds, now: this.clock.lastMs,
    input: snap(input),
    before, after, queries,
  });
  return result;
};

const tickStart = pending.length;
let ended = 0;
let used = 0;
for (let i = 0; i < decisions; i++) {
  used++;
  const action = profile === "lap" ? lapAction() : actions[i]!;
  if (profile === "lap") actions.push(action);
  let done = 0;
  try {
    [, done] = env.step(action);
  } catch (error) {
    if (error instanceof TraceReset) { ended = 2; break; }
    throw error;
  }
  if (done) { ended = done; break; }
}
proto.stepSubstep = originalStep;
proto.applyJumpSurfaceTuning = originalJump;
proto.syncPresentationFields = originalSync;

const tuning = snap(vehicle.tuning);
const vehicleArgs = shared["vehicleArgs"];
writeFileSync(out, JSON.stringify({
  trackId, physicsVersion: shared.physicsVersion, decisions, actions, tuning,
  race: { used, ended, outcome: env.outcome, progress: env.progress,
    steps: env.steps, raceMs: env.raceMs },
  profile: snap(shared.profile ?? null),
  visual: snap(shared["visual"] ?? null),
  collisionShape: snap(vehicle.collisionShape),
  itemMode: !!vehicle.itemMode,
  frames,
  substeps: pending,
}, null, 0));
console.log("substeps", pending.length, "queries", pending.reduce((n, s) => n + s.queries.length, 0));
console.log("frames", frames.length);
console.log("first", JSON.stringify(pending[0].before.body.position), "last", JSON.stringify(pending[pending.length - 1].after.body.position));
console.log("tuning keys", Object.keys(tuning ?? {}).length);
