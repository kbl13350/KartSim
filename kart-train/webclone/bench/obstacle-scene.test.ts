// world_R06's only blocker was mo_dummy05: an invisible rotating collider the page runs.
// This pins the headless scene to the same geometry so the map stays trainable.
import assert from "node:assert/strict";
import { closeSync, fstatSync, mkdirSync, openSync, readFileSync, readSync, writeFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { inflateSync } from "node:zlib";
import { RhoReader } from "./src/codecs/rho";
import { KartEnv } from "./kartenv";
import { loadRailRegistryFromSite } from "./rail-config";
import { RayGrid } from "./ray-grid";
import { START_OBSTACLE_PHASE_MS } from "./src/timeattack/lifecycle";

const resourceRoot = process.argv[2] ?? process.env.KART_RESOURCE_ROOT;
if (!resourceRoot) throw new Error("Expected RESOURCE_ROOT");
const site = path.join(resourceRoot, "webclone/site");
const output = path.join(resourceRoot, ".cache/obstacle-scene");
mkdirSync(output, { recursive: true });
const index = JSON.parse(inflateSync(readFileSync(path.join(site, "__p3553/archive-index"))).toString("utf8"));
const entries = (index.rho as any[]).filter(entry => /^track_.+_.+\.rho$/i.test(entry.name));
const railConfig = await loadRailRegistryFromSite(site);

async function extract(trackId: string): Promise<string> {
  const entry = entries.find(item => item.name.replace(/^track_|\.rho$/gi, "").toLowerCase() === trackId.toLowerCase());
  assert.ok(entry, `${trackId} archive missing`);
  const file = path.join(site, "p3553", entry.name);
  const read = (start: number, end: number) => {
    const descriptor = openSync(file, "r");
    try {
      const bytes = new Uint8Array(end - start);
      readSync(descriptor, bytes, 0, bytes.length, start);
      return bytes.buffer;
    } finally { closeSync(descriptor); }
  };
  const descriptor = openSync(file, "r"), size = fstatSync(descriptor).size;
  closeSync(descriptor);
  const source = { name: entry.name, size, arrayBuffer: async () => read(0, size),
    slice: (start = 0, end = size) => ({ arrayBuffer: async () => read(start, end) }) };
  const bytes = new Uint8Array(await new RhoReader(source as any, entry).read("track.1s"));
  const track = path.join(output, `${trackId}-track.1s`);
  writeFileSync(track, bytes);
  return track;
}

function centreOf(triangles: readonly any[]) {
  let x = 0, y = 0, z = 0;
  for (const triangle of triangles) {
    x += (triangle.a.x + triangle.b.x + triangle.c.x) / 3;
    y += (triangle.a.y + triangle.b.y + triangle.c.y) / 3;
    z += (triangle.a.z + triangle.b.z + triangle.c.z) / 3;
  }
  return { x: x / triangles.length, y: y / triangles.length, z: z / triangles.length };
}

test("world_R06 runs its invisible rotating collider and collides near it", async () => {
  const track = await extract("world_R06");
  const env = new KartEnv({ track, trackId: "world_R06", param: "", laps: 3, railConfig });
  const obstacles = env.obstacles;
  assert.ok(obstacles, "obstacle manager missing");
  assert.equal(obstacles.count, 1);

  obstacles.reset(10_000);
  const run = (timeMs: number, position: any) => obstacles.run(env.world, timeMs, () => {
    env.world.updateObstacles(timeMs, position);
    env.world.registerObstaclePair(position);
    env.world.commitObstacleSnapshot();
  });
  run(10_000, { x: 0, y: 0, z: 0 });
  const first = obstacles.snapshot();
  assert.equal(first.length, 12);
  const centre = centreOf(first);
  run(10_500, centre);
  assert.deepEqual(obstacles.snapshot().map(({ a, b, c }) => ({ a, b, c })),
    first.map(({ a, b, c }) => ({ a, b, c })));
  run(11_000, centre);
  const second = obstacles.snapshot();
  assert.equal(second.length, 12);
  assert.ok(second.some((triangle, index) =>
    Math.abs(triangle.a.x - first[index]!.a.x) + Math.abs(triangle.a.z - first[index]!.a.z) > 1e-6),
    "rotating collider did not move between frames");

  const near = env.world.obstacleSurface;
  assert.ok(near, "no obstacle surface next to the kart");
  assert.equal(near.triangles.length, 12);
  const hits = env.world.queryObstacleObb({ center: centre, axes: [
    { x: 1, y: 0, z: 0 }, { x: 0, y: 1, z: 0 }, { x: 0, y: 0, z: 1 }], halfExtents: [3, 3, 3] });
  assert.ok(hits.length > 0, "kart-sized box at the obstacle centre hit nothing");

  obstacles.reset(10_000);
  run(10_000, { x: 0, y: 0, z: 0 });
  run(10_500, centre);
  run(11_000, centre);
  assert.deepEqual(obstacles.snapshot(), second, "reset must clear pose and velocity history");
});

test("coordinator collides with the committed snapshot before publishing the next one", async () => {
  const track = await extract("world_R06");
  const env = new KartEnv({ track, trackId: "world_R06", param: "", laps: 3, railConfig });
  const obstacles = env.obstacles!;
  const reset = obstacles.reset.bind(obstacles);
  let sceneAnchor = NaN;
  obstacles.reset = timeMs => { sceneAnchor = timeMs; reset(timeMs); };
  env.reset();
  assert.equal(sceneAnchor, env.startAt + env.tickMs - START_OBSTACLE_PHASE_MS);
  const centre = centreOf(obstacles.snapshot());
  const other = new KartEnv({ track: "", param: "", laps: 3, share: env });
  other.reset();
  let before: any;
  obstacles.run(env.world, env.now, () => { before = env.world.obstacleSurface; });
  for (let tick = 0; tick < 8; tick++) {
    const now = env.now + (tick + 1) * 16;
    obstacles.run(env.world, now, () => {
      assert.equal(env.world.obstacleSurface, before);
      env.world.updateObstacles(now, centre);
      env.world.registerObstaclePair(centre);
      env.world.commitObstacleSnapshot();
    });
    const ownSurface = env.world.obstacleSurface;
    before = ownSurface;
    other.step({});
    obstacles.run(env.world, now, () => {
      assert.equal(env.world.obstacleSurface, ownSurface, "shared races must restore their own committed surface");
    });
  }
});

test("world_R06 observation rays match the original surface bit for bit", async () => {
  const track = await extract("world_R06");
  const env = new KartEnv({ track, trackId: "world_R06", param: "", laps: 3, railConfig });
  const surface = env.world.surface;
  const grid = new RayGrid(surface);
  let seed = 0x12345678;
  const random = () => {
    seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5;
    return (seed >>> 0) / 4294967296;
  };
  for (let sample = 0; sample < 20000; sample++) {
    const shape = surface.triangles[Math.floor(random() * surface.triangles.length)];
    const origin = { x: Math.fround(shape.a.x + random() * 8 - 4),
      y: Math.fround(shape.a.y + random() * 20 - 5), z: Math.fround(shape.a.z + random() * 8 - 4) };
    const movement = { x: Math.fround(random() * 20 - 10),
      y: Math.fround(random() * 40 - 30), z: Math.fround(random() * 20 - 10) };
    for (const walls of [false, true]) {
      assert.ok(Object.is(grid.queryBest(origin, movement, walls), surface.queryBest(origin, movement, walls)),
        `ray ${sample}, walls=${walls}`);
    }
  }
  (grid as any).mark = 0xfffffffe;
  const origin = { x: 0, y: 1, z: 0 }, movement = { x: 0, y: -7, z: 0 };
  assert.equal(grid.queryBest(origin, movement, false), surface.queryBest(origin, movement, false));
});
