// Lightweight GPU asset & vehicle template exporter for KartSim GPU RL.
// Bundled via build-research.mjs against webclone/KartSim-src/client without
// modifying any files inside KartSim-src/client:
//   node build-research.mjs <CLIENT> dump_init.ts <CACHE_BIN>/dump_init.mjs
//   node <CACHE_BIN>/dump_init.mjs <config.json>
import { closeSync, existsSync, fstatSync, mkdirSync, openSync, readFileSync, readSync, writeFileSync } from "node:fs";
import path from "node:path";
import { inflateSync } from "node:zlib";
import * as formats from "./src/generated/formats.js";
import * as driving from "./src/generated/driving.js";
import { RhoReader } from "./src/codecs/rho";
import { Rho5Reader } from "./src/codecs/rho5";
import { extractTrackRoute, itemGameOnly } from "./src/resources/track-model-admission.ts";
import { isMovableRoad, movingRoadIssue } from "./src/resources/track-road-descriptor";
import { createTrackWorld } from "./src/world/create-track-world.ts";
import { installWorldOverrides } from "./src/world/install.ts";
import { CURRENT_PHYSICS_VERSION, type PhysicsVersion } from "./src/world/physics-version.ts";
import { StaticTrackSurface } from "./src/world/static-track-surface.ts";
import { bundledVehicleSpecCatalog } from "./src/physics/bundled";
import { vehiclePhysicsParameters } from "./src/driving/physics-parameters";
import { speedLevelStartForces } from "./src/physics/body-param";
import { KartEnv, blockingRuntimeIssues, speedTypeSpec, unsupportedRouteSurfaces } from "../kartenv";
import { kartProfile } from "../kart-profile";
import { applyKartBuild } from "../kart-build";
import { buildTrackInfo } from "../kartrl";
import { shortestBranchForks } from "../route-shortcuts";
import { loadRailRegistry, type RailRegistry } from "../rail-config";
import { admitStationaryRoads } from "../stationary-roads";
import { applyVirtualWalls } from "../virtual-walls.mjs";

const F: any = formats, D: any = driving;
class DumpTrackWorld {}
installWorldOverrides(DumpTrackWorld);

function shortcutBarrierTriangles(road: any): any[] {
  const sample = road.collisionTriangles.find((triangle: any) =>
    Math.abs(triangle.normal.y) > 0.65) ?? road.collisionTriangles[0];
  const point = (p: any) => ({ x: Number(p.x), y: Number(p.y), z: Number(p.z) });
  const barriers: any[] = [];
  for (const fork of shortestBranchForks(road.sections, road.firstSection)) {
    for (const edge of road.sections[fork.section].outgoing) {
      if (edge.section === fork.preferred) continue;
      const gate = edge.gate, normal = gate.normal;
      const length = Math.hypot(normal.x, normal.y, normal.z) || 1;
      const unit = { x: normal.x / length, y: normal.y / length, z: normal.z / length };
      for (const direction of [-1, 1]) {
        const offset = direction * 0.8;
        for (const triangle of gate.triangles ?? []) {
          if (!Array.isArray(triangle) || triangle.length < 3) continue;
          barriers.push({
            a: { ...point(triangle[0]), x: point(triangle[0]).x + unit.x * offset,
              y: point(triangle[0]).y + unit.y * offset, z: point(triangle[0]).z + unit.z * offset },
            b: { ...point(triangle[1]), x: point(triangle[1]).x + unit.x * offset,
              y: point(triangle[1]).y + unit.y * offset, z: point(triangle[1]).z + unit.z * offset },
            c: { ...point(triangle[2]), x: point(triangle[2]).x + unit.x * offset,
              y: point(triangle[2]).y + unit.y * offset, z: point(triangle[2]).z + unit.z * offset },
            normal: { x: unit.x * direction, y: unit.y * direction, z: unit.z * direction },
            roadDescriptor: sample?.roadDescriptor,
            auxiliaryDirection: { x: 0, y: 1, z: 0 },
          });
        }
      }
    }
  }
  return barriers;
}

function createEnvAllowingNativeMovingRoads(
  baseOpts: {
    track: string; trackId: string; param: string; laps: number; tickMs: number; physicsVersion: PhysicsVersion;
    kartItemId: number; kartBuild?: string; shortcutWalls: boolean; booster: boolean;
    speedGrade: number; version: string; allowRouteSurfaces: string[];
    railConfig: RailRegistry; virtualWalls?: string;
  },
): KartEnv {
  const parsed: any = F.y9(new Uint8Array(readFileSync(baseOpts.track)));
  const rawRoad: any = extractTrackRoute(parsed, "time-attack", {});
  const admission = admitStationaryRoads(rawRoad);
  const road: any = admission.road;
  if (baseOpts.virtualWalls) {
    const document = JSON.parse(readFileSync(baseOpts.virtualWalls, "utf8"));
    applyVirtualWalls(road, document, { track: baseOpts.trackId || document?.track });
  }
  if (baseOpts.shortcutWalls) road.collisionTriangles = [...road.collisionTriangles, ...shortcutBarrierTriangles(road)];
  const runtimeIssues = blockingRuntimeIssues(parsed, road.runtimeIssues);
  const unconsumedDeferredRoads = road.deferredRoadTriangles.filter((triangle: any) =>
    !(isMovableRoad(triangle.roadDescriptor)
      && !movingRoadIssue(triangle.roadDescriptor, triangle.origin.mesh)));
  const unconsumedRoadIssues = road.roadIssues.filter((issue: any) =>
    !(isMovableRoad(issue.descriptor)
      && !movingRoadIssue(issue.descriptor, issue.mesh)));
  if (unconsumedDeferredRoads.length || unconsumedRoadIssues.length || runtimeIssues.length) {
    throw new Error(`track needs consumers this harness does not wire: deferred=${unconsumedDeferredRoads.length} roadIssues=${unconsumedRoadIssues.length} runtimeIssues=${runtimeIssues.length}`
      + (admission.rejected.length ? `; ${admission.rejected[0]!.mesh}: ${admission.rejected[0]!.reason}` : ""));
  }
  const unsupported = unsupportedRouteSurfaces(road.sections, new Set(baseOpts.allowRouteSurfaces));
  if (unsupported.length) {
    throw new Error(`track has special route surfaces (${unsupported.join(", ")}); not wired in this harness`);
  }
  const obstacleObjects = (parsed.root?.trackObjects ?? [])
    .filter((object: any) => object.kind === "ToMovableObject" && !itemGameOnly(object));
  const group = () => ({ name: "", matrixAutoUpdate: false, matrixWorldNeedsUpdate: false, add() { return undefined; } });
  const world = createTrackWorld(DumpTrackWorld as any, {
    resourceVersion: "p3553", trackId: "headless", sections: road.sections,
    firstSection: road.firstSection, lastSection: road.lastSection,
    roadIssues: [], deferredRoadTriangles: [], runtimeIssues: [],
    collisionTriangles: road.collisionTriangles, start: road.start, lapTarget: baseOpts.laps,
    railConfig: baseOpts.railConfig, railCaptureDistance: 4,
  } as any, group(), undefined, undefined, undefined, {
    makeGroup: group, p3553ObbQuery: D.Oo, legacyObbQuery: D.Oo,
    isRailDescriptor: (descriptor: unknown) => !!F.Ri(descriptor),
    movingDescriptorIssue: F.Fl,
    makeStaticSurface: (triangles: any, query: any) => new StaticTrackSurface(triangles, query, {
      p3553ObbQuery: D.Oo, p3553ObbBounds: D.di0, roadDescriptorIssue: F.Vm,
    }),
    makeMovingSurface: () => { throw new Error("moving road not wired"); },
    makeObstacleSurface: () => { throw new Error("obstacle not wired"); },
  } as any);
  world.physicsVersion = baseOpts.physicsVersion;
  const profile = kartProfile(baseOpts.kartItemId);
  const identity = { itemId: baseOpts.kartItemId, systemKey: profile.systemKey };
  const spec = bundledVehicleSpecCatalog().createVehicleParameters(
    identity, baseOpts.speedGrade, profile.body, baseOpts.version as any);
  const visual = { ...profile.visual };
  const tuned = applyKartBuild(spec.spec as any, profile.engineGrade, baseOpts.kartBuild, baseOpts.speedGrade, baseOpts.kartItemId);
  const vehicleArgs = [
    vehiclePhysicsParameters(speedLevelStartForces(speedTypeSpec(tuned as any, baseOpts.version, baseOpts.speedGrade) as any,
      profile.body, baseOpts.version as any, baseOpts.speedGrade) as any,
      visual, profile.engineGrade),
    { ...profile.box },
  ];
  const share: any = {
    dualBoost: "auto",
    kartItemId: baseOpts.kartItemId,
    tickMs: baseOpts.tickMs,
    physicsVersion: baseOpts.physicsVersion,
    stationaryRoads: true,
    allowedRouteSurfaces: new Set(baseOpts.allowRouteSurfaces),
    stationaryRoadAdmission: admission.admitted,
    world, road, vehicleArgs, visual, profile, obstacleObjects,
    booster: baseOpts.booster,
    speedGrade: baseOpts.speedGrade,
    speedVersion: baseOpts.version,
    preStartTicks: 0,
  };
  return new KartEnv({ ...baseOpts, share });
}

interface DumpConfig {
  trackId: string;
  trackFile: string;
  extractTrackOut?: string;
  mirrorDir?: string;
  param: string;
  laps: number;
  tickMs?: number;
  physicsVersion?: PhysicsVersion;
  kartItemId: number;
  kartBuild?: string;
  booster?: boolean;
  speedGrade?: number;
  version?: string;
  equalBranches?: boolean;
  shortcutWalls?: boolean;
  virtualWalls?: string;
  allowRouteSurfaces?: string[];
  allowNativeMovingRoads?: boolean;
  outInit?: string;
  outMeta?: string;
  outTris?: string;
  outCells?: string;
}

async function extractTrackIfMissing(trackId: string, mirrorDir: string, outPath: string): Promise<void> {
  const mirror = mirrorDir.replace(/\\/g, "/").replace(/\/?$/, "/");
  const index = JSON.parse(inflateSync(readFileSync(`${mirror}__p3553/archive-index`)).toString("utf8"));
  const reverse = /_rvs$/i.test(trackId);
  const sourceTrackId = reverse ? trackId.replace(/_rvs$/i, "") : trackId;
  const trackFile = reverse ? "track_rvs.1s" : "track.1s";
  const entry = (index.rho as any[]).find(r => r.name.toLowerCase() === `track_${sourceTrackId}.rho`.toLowerCase());
  mkdirSync(path.dirname(outPath), { recursive: true });
  if (entry) {
    if (!entry.files.some((f: any) => f.path === trackFile)) {
      throw new Error(`Track container ${entry.name} has no ${trackFile}`);
    }
    const buf = readFileSync(`${mirror}p3553/${entry.name}`);
    const source = {
      name: entry.name, size: buf.length,
      arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength) as ArrayBuffer,
      slice: (start = 0, end = buf.length) => ({
        arrayBuffer: async () => {
          const s = buf.subarray(start, end);
          return s.buffer.slice(s.byteOffset, s.byteOffset + s.byteLength) as ArrayBuffer;
        },
      }),
    };
    const data = new Uint8Array(await new RhoReader(source as any, entry).read(trackFile));
    writeFileSync(outPath, data);
    return;
  }
  const rho5Entry = (index.rho5 ?? []).find((pack: any) =>
    pack.files.some((f: any) => f.path.toLowerCase() === `track_/${sourceTrackId}/${trackFile}`.toLowerCase()));
  if (!rho5Entry) {
    throw new Error(`No container track_${trackId}.rho or rho5 track found for ${trackId}`);
  }
  const trackPath = `track_/${sourceTrackId}/${trackFile}`;
  const fileSource = (name: string) => {
    const full = `${mirror}p3553/${name}`;
    const descriptor = openSync(full, "r");
    const size = fstatSync(descriptor).size;
    closeSync(descriptor);
    const read = (start: number, end: number): ArrayBuffer => {
      const handle = openSync(full, "r");
      try {
        const bytes = new Uint8Array(end - start);
        readSync(handle, bytes, 0, bytes.length, start);
        return bytes.buffer;
      } finally {
        closeSync(handle);
      }
    };
    return {
      name, size,
      arrayBuffer: async () => read(0, size),
      slice: (start = 0, end = size) => ({ arrayBuffer: async () => read(start, end) }),
    };
  };
  const parts = [...rho5Entry.parts].sort((a: any, b: any) => a.id - b.id).map((part: any) => fileSource(part.name));
  const data = new Uint8Array(await new Rho5Reader(rho5Entry, parts as any).read(trackPath));
  writeFileSync(outPath, data);
}

function snap(value: any, depth = 0): any {
  if (typeof value === "number" || typeof value === "boolean" || typeof value === "string") return value;
  if (value === null || value === undefined) return value === null ? null : undefined;
  if (ArrayBuffer.isView(value) && !(value instanceof DataView)) {
    const arr = value as unknown as ArrayLike<number>;
    const out: Record<string, number> = {};
    for (let i = 0; i < arr.length; i++) out[String(i)] = Number(arr[i]);
    return out;
  }
  if (Array.isArray(value)) return depth > 5 ? null : value.map(x => snap(x, depth + 1));
  if (typeof value === "object") {
    const keys = Object.keys(value);
    const vectorLike = keys.length <= 4 && keys.every(key => key === "x" || key === "y" || key === "z" || key === "w");
    if (vectorLike && typeof value.x === "number" && typeof value.y === "number" && typeof value.z === "number") {
      const v: any = { x: value.x, y: value.y, z: value.z };
      if (typeof value.w === "number") v.w = value.w;
      return v;
    }
    if (depth > 4) return null;
    const res: any = {};
    for (const key of keys) {
      const s = snap(value[key], depth + 1);
      if (s !== undefined) res[key] = s;
    }
    return res;
  }
  return undefined;
}

function roadAttrs(roadDescriptor: any): Record<string, string> | null {
  const list = roadDescriptor?.road?.attributes;
  if (!Array.isArray(list)) return null;
  const out: Record<string, string> = {};
  for (const a of list) {
    if ((a.name === "surface" || a.name === "rail") && typeof a.value === "string") {
      out[a.name] = a.value;
    }
  }
  return Object.keys(out).length ? out : null;
}

function attribute(triangle: any, name: string): string | null {
  const list = triangle?.roadDescriptor?.road?.attributes;
  if (!Array.isArray(list)) return null;
  const found = list.find((entry: any) => entry.name === name);
  return typeof found?.value === "string" ? found.value : null;
}

function snapVehicle(v: any, anim?: any, lastPhysicsState = 0): any {
  const w = v.wheels;
  const r = v.runtime;
  const numbers: Record<string, number> = {};
  for (let i = 0; i < r.numbers.length; i++) numbers[String(i)] = Number(r.numbers[i]);
  const flags: Record<string, number> = {};
  for (let i = 0; i < r.flags.length; i++) flags[String(i)] = Number(r.flags[i]);
  return {
    body: {
      position: { x: v.body.position.x, y: v.body.position.y, z: v.body.position.z },
      linearVelocity: { x: v.body.linearVelocity.x, y: v.body.linearVelocity.y, z: v.body.linearVelocity.z },
      angularVelocity: { x: v.body.angularVelocity.x, y: v.body.angularVelocity.y, z: v.body.angularVelocity.z },
      right: { x: v.body.right.x, y: v.body.right.y, z: v.body.right.z },
      forward: { x: v.body.forward.x, y: v.body.forward.y, z: v.body.forward.z },
      up: { x: v.body.up.x, y: v.body.up.y, z: v.body.up.z },
    },
    wheels: {
      hit: [...w.hit].map(Boolean),
      normals: w.normals.map((n: any) => ({ x: n.x, y: n.y, z: n.z })),
      compression: [...w.compression].map(Number),
      compressionDelta: [...w.compressionDelta].map(Number),
      averageNormal: { x: w.averageNormal.x, y: w.averageNormal.y, z: w.averageNormal.z },
      surfaceVelocity: { x: w.surfaceVelocity.x, y: w.surfaceVelocity.y, z: w.surfaceVelocity.z },
      auxiliaryDirection: { x: w.auxiliaryDirection.x, y: w.auxiliaryDirection.y, z: w.auxiliaryDirection.z },
      grounded: !!w.grounded,
      obstacleRayHit: !!w.obstacleRayHit,
      roadAttrs: roadAttrs(w.roadDescriptor),
      rail: !!w.railContactDescriptor,
    },
    runtime: {
      numbers,
      flags,
      gravity: { x: r.gravity.x, y: r.gravity.y, z: r.gravity.z },
      specialNormal: { x: r.specialNormal.x, y: r.specialNormal.y, z: r.specialNormal.z },
      stagedExternalForce: { x: r.stagedExternalForce.x, y: r.stagedExternalForce.y, z: r.stagedExternalForce.z },
      stagedExternalTorque: { x: r.stagedExternalTorque.x, y: r.stagedExternalTorque.y, z: r.stagedExternalTorque.z },
      integrationExtraForce: { x: r.integrationExtraForce.x, y: r.integrationExtraForce.y, z: r.integrationExtraForce.z },
      visualScaleA: { x: r.visualScaleA.x, y: r.visualScaleA.y, z: r.visualScaleA.z },
      eventScalePrimary: { x: r.eventScalePrimary.x, y: r.eventScalePrimary.y, z: r.eventScalePrimary.z },
      eventScaleSecondary: { x: r.eventScaleSecondary.x, y: r.eventScaleSecondary.y, z: r.eventScaleSecondary.z },
      eventScaleTarget: { x: r.eventScaleTarget.x, y: r.eventScaleTarget.y, z: r.eventScaleTarget.z },
      eventScaleStart: { x: r.eventScaleStart.x, y: r.eventScaleStart.y, z: r.eventScaleStart.z },
      suspensionSpring: r.suspensionSpring ?? null,
      suspensionPositiveDamping: r.suspensionPositiveDamping ?? null,
      suspensionNegativeDamping: r.suspensionNegativeDamping ?? null,
      tachometerNormalBoosterDuration: r.tachometerNormalBoosterDuration ?? null,
      visualScaleTransitionAnchorMs: r.visualScaleTransitionAnchorMs ?? null,
      automaticResetInteractionActive: !!r.automaticResetInteractionActive,
      speedSlots: [...r.speedSlots].map(Number),
      speedSlotDisabled: [...r.speedSlotDisabled].map(Boolean),
      teamGaugeQueue: [...r.teamGaugeQueue].map(Number),
    },
    state: snap(v.state),
    animation: anim
      ? { state: Number(anim.state ?? 0), enteredAt: Number(anim.enteredAt ?? 0), override: Number(anim.override ?? 0) }
      : { state: 0, enteredAt: 0, override: 0 },
    lastPhysicsState: Number(lastPhysicsState ?? 0),
  };
}

const configPath = process.argv[2];
if (!configPath) throw new Error("Expected dump_init config JSON path as argv[2]");
const cfg: DumpConfig = JSON.parse(readFileSync(configPath, "utf8"));

let trackPath = cfg.trackFile;
if (!existsSync(trackPath)) {
  if (!cfg.extractTrackOut || !cfg.mirrorDir) {
    throw new Error(`Track file missing and no mirrorDir/extractTrackOut supplied: ${trackPath}`);
  }
  if (!existsSync(cfg.extractTrackOut)) {
    await extractTrackIfMissing(cfg.trackId, cfg.mirrorDir, cfg.extractTrackOut);
  }
  trackPath = cfg.extractTrackOut;
}

if (cfg.equalBranches && cfg.trackId.toLowerCase() !== "village_i02") {
  throw new Error("Equal branch progress is currently enabled only for village_I02");
}

const railConfig = await loadRailRegistry(trackPath);
const baseEnvOpts = {
  track: trackPath,
  trackId: cfg.trackId,
  param: cfg.param,
  laps: cfg.laps,
  tickMs: cfg.tickMs ?? 16,
  physicsVersion: cfg.physicsVersion === undefined ? CURRENT_PHYSICS_VERSION : cfg.physicsVersion,
  kartItemId: cfg.kartItemId,
  kartBuild: cfg.kartBuild || undefined,
  shortcutWalls: !!cfg.shortcutWalls,
  booster: !!cfg.booster,
  speedGrade: cfg.speedGrade ?? 7,
  version: cfg.version || "国服",
  allowRouteSurfaces: cfg.allowRouteSurfaces ?? [],
  railConfig,
  virtualWalls: cfg.virtualWalls || undefined,
};
const env = cfg.allowNativeMovingRoads === true
  ? createEnvAllowingNativeMovingRoads(baseEnvOpts)
  : new KartEnv(baseEnvOpts);

const info = buildTrackInfo(env, !!cfg.equalBranches);

if (cfg.outInit) {
  const freshV = (env as any).newVehicle();
  const freshSnap = snapVehicle(freshV);
  env.reset();
  const settledV = env.v;
  const settledSnap = snapVehicle(settledV, (env as any).animation, (env as any).lastPhysicsState);
  const route = env.world.getRouteState(settledV);
  const cs = settledV.collisionShape;
  const initDoc = {
    format: "kart-gpu-init-v1",
    trackId: cfg.trackId,
    tickMs: env.tickMs,
    physicsVersion: env.physicsVersion,
    kartItemId: env.kartItemId,
    kartBuild: cfg.kartBuild || "",
    speedGrade: env.speedGrade,
    speedVersion: env.speedVersion,
    laps: env.laps,
    itemMode: !!settledV.itemMode,
    teamBooster: !!settledV.teamBooster,
    teamBoosterDirect: !!settledV.teamBoosterDirect,
    externalTeamGauge: !!settledV.externalTeamGauge,
    dualBoostAuto: !!settledV.dualBoostAuto,
    dualBoostAutoArm: !!settledV.dualBoostAutoArm,
    speedRaceMode: snap(settledV.speedRaceMode ?? null),
    tuning: snap(settledV.tuning),
    collisionShape: {
      rawHalfWidth: Number(cs.rawHalfWidth),
      rawHalfLength: Number(cs.rawHalfLength),
      scaleX: Number(cs.scaleX),
      scaleY: Number(cs.scaleY),
      rawHeight: Number(cs.rawHeight),
    },
    visual: snap((env as any).visual ?? null),
    profile: snap(env.profile ?? null),
    freshVehicle: freshSnap,
    officialReset: {
      snap: settledSnap,
      route: {
        section: Number(route.section),
        lap: Number(route.lap),
        localDistance: Number(route.localDistance),
        completedDistance: Number(route.completedDistance),
        distance: Number(route.distance),
      },
      now: Number(env.now),
      startAt: Number(env.startAt),
      preStartTicks: Number(env.preStartTicks),
      lastLap: Number((env as any).lastLap ?? route.lap),
      rescues: Number(env.rescues ?? 0),
    },
    frames: [],
    substeps: [
      {
        i: 0,
        seconds: 0.0020000000949949026,
        now: Number(env.now),
        input: snap(env.acc.snapshot()),
        before: settledSnap,
        after: settledSnap,
        queries: [],
      },
    ],
  };
  mkdirSync(path.dirname(cfg.outInit), { recursive: true });
  writeFileSync(cfg.outInit, JSON.stringify(initDoc));
}

if (cfg.outMeta) {
  const vec = (p: any) => [p.x, p.y, p.z];
  const gate = (g: any) => ({
    triangles: g.triangles.map((tri: any[]) => tri.map(vec)),
    normal: vec(g.normal),
    final: !!g.final,
    name: g.name ?? "",
  });
  const sections = env.world.sections.map((section: any) => ({
    length: section.length,
    surface: section.surface ?? "",
    frames: section.frames.map((frame: any) => ({
      position: vec(frame.position),
      forward: vec(frame.forward),
      up: vec(frame.up),
    })),
    outgoing: section.outgoing.map((edge: any) => ({ section: edge.section, gate: gate(edge.gate) })),
    incoming: section.incoming.map((edge: any) => ({ section: edge.section, gate: gate(edge.gate) })),
  }));
  const plainGate = (g: any) => ({ c: vec(g.c), n: vec(g.n) });
  const start = env.world.getStart();
  const metaDoc = {
    trackId: cfg.trackId,
    firstSection: env.road.firstSection,
    lastSection: env.road.lastSection,
    lapTarget: env.laps ?? 1,
    equalBranches: !!cfg.equalBranches,
    roadStart: {
      position: vec(start.position),
      forward: vec(start.forward),
      up: vec(start.up),
    },
    sections,
    info: {
      gateIn: info.gateIn.map(plainGate),
      gateOut: info.gateOut.map(plainGate),
      next: info.next,
      chord: info.chord,
      lapLength: info.lapLength,
      sectionDistance: info.sectionDistance ?? null,
      lapDistance: info.lapDistance ?? null,
      starts: info.starts.map((s: any) => ({ section: s.section, position: vec(s.position), forward: vec(s.forward) })),
      shortcutForks: (info.shortcutForks ?? []).map((f: any) => ({ section: f.section, preferred: f.preferred })),
      shortcutStarts: (info.shortcutStarts ?? []).map((s: any) => ({
        section: s.section,
        position: vec(s.position),
        forward: vec(s.forward),
      })),
      jumpHint: info.jumpHint ?? null,
      finish: info.finish ? { regular: info.finish.regular, final: info.finish.final, first: info.finish.first } : null,
      branchProgress: info.branchProgress
        ? { metres: info.branchProgress.metres, exits: info.branchProgress.exits }
        : null,
      finishDriftGuard: info.finishDriftGuard ? [...info.finishDriftGuard] : null,
    },
  };
  mkdirSync(path.dirname(cfg.outMeta), { recursive: true });
  writeFileSync(cfg.outMeta, JSON.stringify(metaDoc));
}

if (cfg.outTris || cfg.outCells) {
  const surface: any = env.world.surface;
  if (cfg.outTris) {
    const triangles = surface.triangles.map((t: any) => [
      t.a.x, t.a.y, t.a.z,
      t.b.x, t.b.y, t.b.z,
      t.c.x, t.c.y, t.c.z,
      t.normal.y,
      attribute(t, "surface"),
      attribute(t, "rail"),
      Number(t.auxiliaryDirection?.x ?? 0),
      Number(t.auxiliaryDirection?.y ?? 1),
      Number(t.auxiliaryDirection?.z ?? 0),
    ]);
    mkdirSync(path.dirname(cfg.outTris), { recursive: true });
    writeFileSync(cfg.outTris, JSON.stringify({ trackId: cfg.trackId, triangles }));
  }
  if (cfg.outCells) {
    const cells = [...surface.cells.entries()].map(([key, occupants]: [number, number[]]) => [key, occupants]);
    mkdirSync(path.dirname(cfg.outCells), { recursive: true });
    writeFileSync(cfg.outCells, JSON.stringify({ trackId: cfg.trackId, cells }));
  }
}
