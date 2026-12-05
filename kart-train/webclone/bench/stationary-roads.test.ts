import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import test, { after } from "node:test";
import { inflateSync } from "node:zlib";
import { spawnSync } from "node:child_process";
import { RhoReader } from "./src/codecs/rho";
import * as formats from "./src/generated/formats.js";
import { extractTrackRoute } from "./src/resources/track-model-admission.ts";
import { admitStationaryRoads, stationaryRoadIssue } from "./stationary-roads";
import { KartEnv } from "./kartenv";
import { RlEnv, buildTrackInfo } from "./kartrl";
import { createRuntimeReference } from "../map-viewer/section-runtime.mjs";

const [resourceRoot, output] = process.argv.slice(2);
if (!resourceRoot || !output) throw new Error("Expected RESOURCE_ROOT OUTPUT_DIRECTORY");
const F: any = formats;
const mirror = path.join(resourceRoot, "webclone/site");
const index = JSON.parse(inflateSync(readFileSync(path.join(mirror, "__p3553/archive-index"))).toString("utf8"));
const entry = index.rho.find((e: any) => e.name.toLowerCase() === "track_mine_r02.rho");
assert.ok(entry, "mine_R02 archive missing");
const archive = readFileSync(path.join(mirror, "p3553", entry.name));
const buffer = (start = 0, end = archive.length) => {
  const bytes = archive.subarray(start, end);
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length);
};
const bytes = new Uint8Array(await new RhoReader({ name: entry.name, size: archive.length,
  arrayBuffer: async () => buffer(), slice: (start: number, end: number) => ({ arrayBuffer: async () => buffer(start, end) }) } as any, entry).read("track.1s"));
const track = path.join(output, "mine_R02-track.1s");
writeFileSync(track, bytes);
const rawRoad = extractTrackRoute(F.y9(bytes), "time-attack", {});
const config = { track, trackId: "mine_R02", param: "", laps: 3 };
const report: any = { profile: "stationary-v1", kind: "stationary-tagged-road", assertions: [] };
const makeEnv = () => new KartEnv(config);
after(() => writeFileSync(path.join(output, "stationary-road-report.json"), JSON.stringify(report, null, 2)));

test("admission rejects animated ancestors and unknown descriptors without mutating resources", () => {
  const source = rawRoad.deferredRoadTriangles[0]!;
  assert.equal(stationaryRoadIssue(source.roadDescriptor, source.origin.mesh), undefined);
  for (const slot of [0, 1, 2]) {
    const triangle = structuredClone(source);
    let parent = triangle.origin.mesh;
    while (parent.parent) parent = parent.parent;
    parent.node.slotOccurrences[slot] = { value: { kind: slot === 1 ? "prs" : "unknown" } };
    assert.match(stationaryRoadIssue(triangle.roadDescriptor, triangle.origin.mesh)!, /controller/);
  }
  const animated = structuredClone(source);
  animated.origin.mesh.node.slotOccurrences[1] = { value: { kind: "prs" } };
  const unknown = structuredClone(source);
  unknown.roadDescriptor.road.attributes.push({ name: "unproven", value: "true" });
  const withEffect = structuredClone(source);
  withEffect.roadDescriptor.road.attributes.push({ name: "surface", value: "DF0.5" });
  const triangles = [source, animated, unknown, withEffect];
  const candidate = { ...rawRoad, deferredRoadTriangles: triangles,
    roadIssues: triangles.map(t => ({ descriptor: t.roadDescriptor, mesh: t.origin.mesh, reason: "original issue" })) };
  const result = admitStationaryRoads(candidate);
  assert.equal(result.road.collisionTriangles.length - rawRoad.collisionTriangles.length, 2);
  assert.deepEqual(result.road.deferredRoadTriangles, [animated, unknown]);
  assert.equal(result.road.roadIssues.length, 2);
  assert.equal(result.rejected.length, 2);
  assert.ok(result.rejected.some(row => /controller/.test(row.reason)));
  assert.equal(result.rejected.reduce((sum, row) => sum+row.triangles, 0), 2);
  assert.equal(candidate.deferredRoadTriangles.length, 4);
  assert.ok(source.roadDescriptor.road.attributes.some(a => a.name === "movable"));
  assert.ok(result.road.collisionTriangles.at(-1)!.roadDescriptor.road.attributes.some(a => a.name === "surface" && a.value === "DF0.5"));
  report.assertions.push("full ancestry controller checks", "unknown fields remain blocked", "surface effects and source data preserved");
});

test("default admission restores exactly four stationary faces; strict diagnostics can still reject them", () => {
  assert.throws(() => new KartEnv({ ...config, stationaryRoads: false }), /deferred=4/);
  const env = makeEnv();
  assert.equal(env.road.collisionTriangles.length, 6059);
  assert.equal(env.road.deferredRoadTriangles.length, 0);
  assert.equal(env.road.collisionStats.admittedTriangleCount, 6059);
  assert.equal(env.road.collisionStats.deferredTriangleCount, 0);
  assert.deepEqual(env.stationaryRoadAdmission, [
    { mesh: "Object43@s0", triangles: 2 }, { mesh: "RoadObj144@s1", triangles: 2 },
  ]);
  const added = env.world.surface.triangles.slice(-4);
  assert.equal(added.length, 4);
  for (const triangle of added) {
    const center = Object.fromEntries(["x", "y", "z"].map(k => [k, (triangle.a[k] + triangle.b[k] + triangle.c[k]) / 3]));
    const origin = Object.fromEntries(["x", "y", "z"].map(k => [k, center[k] + triangle.normal[k]]));
    const movement = Object.fromEntries(["x", "y", "z"].map(k => [k, -2 * triangle.normal[k]]));
    const fraction = env.world.surface.queryBest(origin, movement, true);
    assert.ok(fraction >= 0 && fraction <= 1, "restored face must participate in collision queries");
    assert.ok(!triangle.roadDescriptor.road.attributes.some((a: any) => a.name === "movable"));
  }
  const sibling = new KartEnv({ ...config, share: env });
  assert.equal(sibling.stationaryRoads, true);
  assert.equal(sibling.world, env.world);
  assert.throws(() => new KartEnv({ ...config, share: env, stationaryRoads: false }), /same stationary-road/);
  report.admitted = env.stationaryRoadAdmission;
  report.collisionTriangles = env.road.collisionTriangles.length;
  report.assertions.push("default stationary admission with strict diagnostic opt-out", "four restored ray-queryable faces", "compatible static sharing");
});

test("S016-S017 main-route samples are separate from the green side belt", () => {
  const env = makeEnv(), reference = createRuntimeReference({ ...env.road, trackId: config.trackId }, {});
  const segments = reference.segments.filter(s => ["mine_R02:S016", "mine_R02:S017"].includes(s.id));
  assert.equal(segments.length, 2);
  let probes = 0;
  for (const segment of segments) {
    const raw = segment.sectionIds[0], frames = env.road.sections[raw].frames;
    for (let i = 0; i < frames.length - 1; i++) {
      const a = frames[i].position, b = frames[i + 1].position;
      const count = Math.ceil(Math.hypot(b.x-a.x, b.y-a.y, b.z-a.z) / 2);
      for (let j = 0; j <= count; j++) {
        const t = j / count;
        const origin = { x: a.x+(b.x-a.x)*t, y: a.y+(b.y-a.y)*t+2, z: a.z+(b.z-a.z)*t };
        const hit = env.world.rayQuery(origin, { x: 0, y: -10, z: 0 }, false);
        assert.ok(hit, "centerline must have road support");
        assert.ok(!hit.roadDescriptor.road.attributes.some((a: any) => a.name === "surface"));
        assert.deepEqual(hit.surfaceVelocity, { x: 0, y: 0, z: 0 });
        probes++;
      }
    }
  }
  const raw = segments[0].sectionIds[0], frame = env.road.sections[raw].frames[0];
  const floor = structuredClone(env.world.rayQuery({ ...frame.position, y: frame.position.y+2 }, { x: 0, y: -10, z: 0 }, false));
  const floorMesh = env.world.surface.bestTriangle.origin.mesh.node.name;
  assert.equal(floorMesh, "Object05@s3");
  const pose = { ...frame, position: { ...floor.point, y: floor.point.y+0.05 } };
  env.resetAt(raw, pose);
  const start = { ...env.v.body.position };
  for (let i = 0; i < 120; i++) env.step({});
  const idleDisplacement = Math.hypot(env.v.body.position.x-start.x, env.v.body.position.z-start.z);
  assert.ok(idleDisplacement < 0.01, "S016 must not invent a conveyor push");
  env.resetAt(raw, pose);
  const replay = [];
  let grounded = 0;
  for (let i = 0; i < 300; i++) {
    const observation = env.step({ up: true });
    replay.push(observation);
    assert.ok(!observation.wall && !observation.done);
    assert.ok(!env.v.wheels.roadDescriptor.road.attributes.some((a: any) => a.name === "surface"));
    if (env.v.wheels.grounded) grounded++;
    if (observation.section === segments[1].sectionIds[0]) break;
  }
  assert.equal(replay.at(-1)!.section, segments[1].sectionIds[0], "native gate must advance S016 to S017");
  assert.equal(grounded, replay.length);
  env.resetAt(raw, pose);
  for (const expected of replay) assert.deepEqual(env.step({ up: true }), expected);
  report.local = { sections: segments.map(s => ({ id: s.id, raw: s.sectionIds[0] })), probes,
    idleDisplacement, driveTicks: replay.length, groundedTicks: grounded, exitSpeedKmh: replay.at(-1)!.kmh,
    surface: null, floorMesh, explanation: "Main-route samples only; these do not describe the green side belt. See sideBelt for the DF0.5 contact test." };
  report.assertions.push("dense S016-S017 support samples", "no invented conveyor force", "native S016-to-S017 gate progression", "exact local reset replay");
});

test("the green side belt uses existing DF0.5 drag, matching the trainable mine_R01 belt", async () => {
  const surfaceTag = (descriptor: any) => descriptor.road.attributes.find((a: any) => a.name === "surface")?.value;
  const belts = rawRoad.collisionTriangles.filter(t => t.origin.mesh.node.name === "Box1213@s0");
  assert.equal(belts.length, 24);
  assert.ok(belts.every(t => surfaceTag(t.roadDescriptor) === "DF0.5"));
  assert.equal((belts[0]!.roadDescriptor.texture.value as any).name, "M_machin02");
  const center = (t: any) => ({ x: (t.a.x+t.b.x+t.c.x)/3,
    y: (t.a.y+t.b.y+t.c.y)/3, z: (t.a.z+t.b.z+t.c.z)/3 });
  const triangle = belts.find(t => { const p = center(t);
    return t.normal.y > 0.99 && p.x > 1120 && p.x < 1145 && p.z > -852 && p.z < -849; });
  assert.ok(triangle, "green side-belt flat-top fixture missing");
  const point = center(triangle);
  const runs = [];
  for (const control of [false, true]) {
    const env = makeEnv();
    if (control) {
      // Counterfactual test only: change the contacted drag multiplier to 1.0.
      // Geometry, pose, initial velocity, inputs and native physics stay identical.
      const query = env.world.rayQuery.bind(env.world), descriptors = new Map();
      env.world.rayQuery = (...args: any[]) => {
        const hit = query(...args);
        if (!hit || surfaceTag(hit.roadDescriptor) !== "DF0.5") return hit;
        const original = hit.roadDescriptor;
        let projected = descriptors.get(original);
        if (!projected) {
          projected = { ...original, road: { ...original.road,
            attributes: original.road.attributes.map((a: any) => a.name === "surface" ? { ...a, value: "DF1.0" } : a) } };
          descriptors.set(original, projected);
        }
        return { ...hit, roadDescriptor: projected };
      };
    }
    const floor = structuredClone(env.world.rayQuery({ ...point, y: point.y+2 }, { x: 0, y: -5, z: 0 }, false));
    assert.equal(surfaceTag(floor.roadDescriptor), control ? "DF1.0" : "DF0.5");
    env.resetAt(16, { position: { ...floor.point, y: floor.point.y+0.05 },
      forward: { x: 1, y: 0, z: 0 }, up: { x: 0, y: 1, z: 0 } });
    Object.assign(env.v.body.linearVelocity, { x: 20, y: 0, z: 0 });
    const start = { ...env.v.body.position };
    for (let i = 0; i < 80; i++) {
      const observation = env.step({});
      assert.ok(env.v.wheels.grounded && !observation.wall && !observation.done);
      assert.equal(surfaceTag(env.v.wheels.roadDescriptor), control ? "DF1.0" : "DF0.5");
    }
    runs.push({ surface: control ? "DF1.0" : "DF0.5", distance: env.v.body.position.x-start.x,
      speedKmh: env.v.displaySpeedKmh(), groundedTicks: 80 });
  }
  assert.ok(runs[0].distance > runs[1].distance+0.5, "native DF0.5 road must retain more coasting distance");
  assert.ok(runs[0].speedKmh > runs[1].speedKmh+3, "native DF0.5 road must retain more speed");

  const entry = index.rho.find((e: any) => e.name.toLowerCase() === "track_mine_r01.rho");
  assert.ok(entry);
  const archive = readFileSync(path.join(mirror, "p3553", entry.name));
  const buffer = (start = 0, end = archive.length) => {
    const b = archive.subarray(start, end); return b.buffer.slice(b.byteOffset, b.byteOffset+b.length);
  };
  const bytes = new Uint8Array(await new RhoReader({ name: entry.name, size: archive.length,
    arrayBuffer: async () => buffer(), slice: (start: number, end: number) => ({ arrayBuffer: async () => buffer(start, end) }) } as any, entry).read("track.1s"));
  const track = path.join(output, "mine_R01-track.1s");
  writeFileSync(track, bytes);
  const other = new KartEnv({ track, trackId: "mine_R01", param: "", laps: 1 });
  assert.equal(other.stationaryRoads, true);
  assert.deepEqual(other.stationaryRoadAdmission, []);
  assert.equal(other.road.deferredRoadTriangles.length, 0);
  const comparable = other.road.collisionTriangles.filter((t: any) => t.origin.mesh.node.name === "Box483@s0");
  assert.ok(comparable.length > 0);
  assert.ok(comparable.every((t: any) => surfaceTag(t.roadDescriptor) === "DF0.5" && t.roadDescriptor.texture.value.name === "M_machin02"));
  report.sideBelt = { mesh: "Box1213@s0", texture: "M_machin02", surface: "DF0.5", point,
    comparison: { track: "mine_R01", mesh: "Box483@s0", surface: "DF0.5", defaultAdmission: true },
    coasting: { initialSpeedMps: 20, ticks: 80, seconds: 1.28, noInput: true, runs },
    scope: "Artificial local pose and initial velocity; not legal shortcut arrival, checkpoint credit or learned driving." };
  report.assertions.push("right-hand green belt mapped separately from main route", "same DF0.5 belt on default-admitted mine_R01", "native wheel drag effect versus same-geometry DF1.0 control");
});

test("normal train and eval accept proven stationary roads without experimental flags", () => {
  for (const mode of ["train", "eval"]) {
    const result = spawnSync(process.execPath, [path.join(output, "env-server.mjs"), track, "unused", "2", "7", mode, "2", "1000", "1", "3"],
      { cwd: output, windowsHide: true, timeout: 30000, input: Buffer.from([0x52, 0x53, 1, 1, 0x51]),
        env: { ...process.env, KART_EXPERIMENTAL_OBSTACLES: "", KART_EXPERIMENTAL_STATIONARY_ROADS: "", KART_KSV: "" } });
    assert.equal(result.status, 0, result.stderr.toString());
    assert.equal(result.stdout.subarray(0, 4).toString(), "KRL1");
    assert.equal(result.stdout.readInt32LE(4), 2);
    assert.equal(result.stdout.readInt32LE(8), 82);
    assert.equal(result.stdout.length, 20+2*82*4+2*(2*82+6)*4);
    for (let i = 20; i < result.stdout.length; i += 4) assert.ok(Number.isFinite(result.stdout.readFloatLE(i)));
  }
  report.assertions.push("normal train/eval two-environment reset and step protocol without experiment flags");
});

test("default RL episodes keep finite observations and independent resets", () => {
  const shared = makeEnv(), info = buildTrackInfo(shared);
  assert.ok(info.starts.some(start => start.section === 15));
  const envs = Array.from({ length: 2 }, () => new RlEnv(shared, info,
    { repeat: 2, maxSteps: 128, officialProb: 0, startSection: 15, rng: () => 0.5, finishAware: true }));
  envs.forEach(e => e.reset());
  const sibling = envs[1].env.obs(false);
  for (let i = 0; i < 80; i++) envs[0].step(1);
  envs[0].reset();
  assert.deepEqual(envs[1].env.obs(false), sibling);
  let episodes = 0;
  for (let i = 0; i < 192; i++) for (const env of envs) {
    const [reward, done] = env.step(i % 96);
    assert.ok(Number.isFinite(reward));
    assert.equal(env.obs.length, 82);
    assert.ok(env.obs.every(Number.isFinite));
    if (done) { episodes++; env.reset(); }
  }
  assert.ok(episodes > 0);
  report.decisions = 80+192*envs.length;
  report.episodes = episodes;
  report.assertions.push("finite 82-dimensional RL observations and rewards", "independent vehicle resets");
});
