import assert from "node:assert/strict";
import test from "node:test";
import { queryTrackRay, type TrackCollisionHost } from "./collision-routing";
import { MovingTrackSurface } from "./moving-track-surface";
import { ObstacleSurface, type ObstacleTriangle } from "./obstacle-surface";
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
