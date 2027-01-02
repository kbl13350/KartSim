import assert from "node:assert/strict";
import test from "node:test";
import { queryTrackRay, type TrackCollisionHost } from "./collision-routing";
import { MovingTrackSurface } from "./moving-track-surface";
import { ObstacleSurface, rayTriangleFraction, type ObstacleTriangle } from "./obstacle-surface";
import { StaticTrackSurface } from "./static-track-surface";

const point = (x: number, y: number, z: number) => ({ x: Math.fround(x), y: Math.fround(y), z: Math.fround(z) });
const word = (v: number) => new Uint32Array(Float32Array.of(v).buffer)[0];
const noObb = () => false;
const deps = { p3553ObbQuery: noObb, p3553ObbBounds() {}, roadDescriptorIssue: () => undefined };

function worlds(triangle: ObstacleTriangle): TrackCollisionHost<{ fraction: number; point: { y: number } }>[] {
  const road = { ...triangle, roadDescriptor: {}, auxiliaryDirection: point(0, 1, 0) };
  const surface = new StaticTrackSurface([road], noObb, deps);
  const empty = { queryBest: () => Infinity, buildHit: () => { throw Error("miss"); }, queryObb: () => [] };
  const node = { vertexData: { positions: [road.a, road.b, road.c].map(p => [p.x, -p.z, p.y]) } };
  const movingSurface = new MovingTrackSurface([{ ...road, origin: { mesh: { node }, localIndices: [0, 1, 2] } }],
    () => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], noObb, deps);
  const obstacleSurface = new ObstacleSurface([triangle], noObb, false);
  return [{ surface }, { surface: empty, movingSurface }, { surface: empty, obstacleSurface }];
}

test("#27 village_R01 triangle 1716 matches the CN client on all three surfaces and preserves V1", () => {
  const origin = point(328.1436, 29.667374, -1108.2222);
  const movement = point(-0.095013484, -0.98609227, 0.13636135);
  for (const world of worlds({
    a: point(320.05035, 26.849836, -1116.332), b: point(320.03, 26.849836, -1086.332),
    c: point(400.0489, 46.84984, -1116.2775), normal: point(-0.2425397, 0.9701415, -0.000164565),
  })) {
    // Interleave worlds that share a surface. Selecting an old replay must not affect other racers.
    for (const physicsVersion of [undefined, 1, 2, 1, undefined] as const) {
      const hit = queryTrackRay({ ...world, physicsVersion }, origin, movement, false);
      assert.ok(hit);
      assert.equal(word(hit.fraction), physicsVersion === 1 ? 0x3f52e633 : 0x3f52e631);
      assert.equal(word(hit.point.y), physicsVersion === 1 ? 0x41e6d70d : 0x41e6d70e);
    }
  }
});

test("only V2 static roads reject a positive determinant equal to float32(0.0001)", () => {
  const surfaces = worlds({
    a: point(0, 0, 0), b: point(0, 0, 1), c: point(1, 0, 0), normal: point(0, 1, 0),
  });
  for (const [index, world] of surfaces.entries()) {
    for (const physicsVersion of [1, 2] as const) {
      for (const d of [Math.fround(0.0001), Math.fround(-0.0001)]) {
        const hit = queryTrackRay({ ...world, physicsVersion }, point(0.25, d / 2, 0.25), point(0, -d, 0), true);
        assert.equal(hit?.fraction, index === 0 && physicsVersion === 2 && d > 0 ? undefined : 0.5);
      }
    }
  }
});

// The village_R01 ray distinguishes only the final dot product. Each of these
// rays isolates one of the other three. V2 words were checked on all CN branches.
test("native rounding of the determinant and both barycentric tests, including edge hits", () => {
  const a = point(0, 0, 0), normal = point(0, 1, 0);
  const cases = [
    { name: "det", b: point(-8, 7, -7), c: point(11, 14, 13),
      origin: point(-1.7, 7.5, -0.7), movement: point(0.9, -1, 0.9), legacy: 0.5, native: 0x3efffffe },
    { name: "u", b: point(5, -4, -6), c: point(-4, -11, -2),
      origin: point(-0.95, -2.15, -1.1), movement: point(-0.1, -1.2, 1.2), legacy: undefined, native: 0x3effffff },
    { name: "v", b: point(2, 1, 8), c: point(-10, 11, 14),
      origin: point(0.6, 0.375, 4.25), movement: point(1.3, 0.5, 1.5), legacy: undefined, native: 0x3effffff },
  ];
  for (const { name, b, c, origin, movement, legacy, native } of cases) {
    const triangle = { a, b, c, normal };
    assert.equal(rayTriangleFraction(triangle, origin, movement, 1), legacy, name);
    const hit = rayTriangleFraction(triangle, origin, movement);
    assert.ok(hit !== undefined, name);
    assert.equal(word(hit), native, name);
  }
});
