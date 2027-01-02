import assert from "node:assert/strict";
import test from "node:test";
import { StaticTrackSurface } from "./src/world/static-track-surface";
import { rayTriangleFraction } from "./src/world/obstacle-surface";
import { RayGrid, rayGridFor } from "./ray-grid";
import {
  orientedBoxBounds, triangleIntersectsOrientedBox,
} from "./src/driving/collision-geometry";

// Coil tracks stack several roads inside one 4 m XZ cell. The surface now skips cells and
// triangles whose height band the query cannot reach, so every query must still match the
// original cell walk exactly.
const normal = (x: number, y: number, z: number) => {
  const length = Math.hypot(x, y, z);
  return { x: x / length, y: y / length, z: z / length };
};
let owner = 0;
const triangle = (ax: number, ay: number, az: number,
  bx: number, by: number, bz: number, cx: number, cy: number, cz: number) => ({
  a: { x: ax, y: ay, z: az }, b: { x: bx, y: by, z: bz }, c: { x: cx, y: cy, z: cz },
  // The grid's SAT assumes the stored winding; normal.y < 0 tells it to flip, as real data does.
  normal: normal(
    (by - ay) * (cz - az) - (bz - az) * (cy - ay),
    (bz - az) * (cx - ax) - (bx - ax) * (cz - az),
    (bx - ax) * (cy - ay) - (by - ay) * (cx - ax),
  ),
  roadDescriptor: { owner: String(owner++) },
  auxiliaryDirection: { x: 1, y: 0, z: 0 },
});

// Two 8 m decks four metres apart (a spring's stacked layers) plus a wall through both. The
// deck sits at negative Z because the released cell key rounds negative projected Y towards
// zero, so a positive-Z test block would exercise that historical quirk instead of the grid.
const triangles = [
  triangle(0, 0, 0, 8, 0, 0, 8, 0, 8),
  triangle(0, 0, 0, 8, 0, 8, 0, 0, 8),
  triangle(0, 4, 0, 8, 4, 0, 8, 4, 8),
  triangle(0, 4, 0, 8, 4, 8, 0, 4, 8),
  triangle(4, 0, 4, 4, 4, 4, 4, 4, 6),
  triangle(4, 0, 4, 4, 4, 6, 4, 0, 6),
].map(shape => ({
  ...shape,
  a: { ...shape.a, z: shape.a.z - 20 },
  b: { ...shape.b, z: shape.b.z - 20 },
  c: { ...shape.c, z: shape.c.z - 20 },
}));
const dependencies = {
  p3553ObbQuery: triangleIntersectsOrientedBox,
  p3553ObbBounds: orientedBoxBounds,
  roadDescriptorIssue: () => undefined,
};
const surface = new StaticTrackSurface(triangles as never,
  triangleIntersectsOrientedBox as never, dependencies as never);

const CELL_FACTOR = 67108864;
const cellCoordinate = (value: number) => Math.trunc(Math.fround(value * Math.fround(0.25)));

/** The pre-optimization queryBest: every occupant of every touched cell, no height pruning. */
function referenceBest(origin: any, movement: any, includeWalls: boolean): number {
  const endX = Math.fround(origin.x + movement.x);
  const endZ = Math.fround(origin.z + movement.z);
  const minX = cellCoordinate(Math.min(origin.x, endX));
  const maxX = cellCoordinate(Math.max(origin.x, endX));
  const minY = cellCoordinate(-Math.max(origin.z, endZ));
  const maxY = cellCoordinate(-Math.min(origin.z, endZ));
  const candidates = new Set<number>();
  for (let y = minY; y <= maxY; y += 1) {
    for (let x = minX; x <= maxX; x += 1) {
      const occupants = (surface as any).cells.get(x * CELL_FACTOR + y) as number[] | undefined;
      if (occupants) for (const index of occupants) candidates.add(index);
    }
  }
  let best = Number.POSITIVE_INFINITY;
  for (const index of candidates) {
    const candidate = (surface as any).triangles[index];
    if (!includeWalls && Math.abs(candidate.normal.y) < 0.6499999761581421) continue;
    const fraction = rayTriangleFraction(candidate, origin, movement, 2, true);
    if (fraction === undefined || fraction > best) continue;
    best = fraction;
  }
  return best;
}

/** The pre-optimization queryObb candidate walk. */
function referenceOverlaps(box: any) {
  const bounds = [0, 0, 0, 0, 0, 0];
  orientedBoxBounds(box, bounds);
  const minX = cellCoordinate(bounds[0]!);
  const maxX = cellCoordinate(bounds[3]!);
  const minY = cellCoordinate(bounds[1]!);
  const maxY = cellCoordinate(bounds[4]!);
  const seen = new Set<number>();
  const found: string[] = [];
  for (let y = minY; y <= maxY; y += 1) {
    for (let x = minX; x <= maxX; x += 1) {
      const occupants = (surface as any).cells.get(x * CELL_FACTOR + y) as number[] | undefined;
      if (!occupants) continue;
      for (const index of occupants) {
        if (seen.has(index)) continue;
        const candidate = (surface as any).triangles[index];
        const maxYOf = Math.max(candidate.a.y, candidate.b.y, candidate.c.y);
        const minYOf = Math.min(candidate.a.y, candidate.b.y, candidate.c.y);
        if (maxYOf < bounds[2]! || bounds[5]! < minYOf) continue;
        seen.add(index);
        if (triangleIntersectsOrientedBox(candidate, box)) {
          found.push((candidate.roadDescriptor as { owner: string }).owner);
        }
      }
    }
  }
  return found.sort();
}

let seed = 0x2545f491;
const random = () => {
  seed = (seed + 0x6d2b79f5) >>> 0;
  let value = seed;
  value = Math.imul(value ^ (value >>> 15), value | 1);
  value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
  return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
};
const between = (low: number, high: number) => low + random() * (high - low);

test("height-culled ray queries equal the original cell walk", () => {
  const grid = new RayGrid(surface);
  for (let sample = 0; sample < 20000; sample++) {
    const origin = { x: between(-2, 10), y: between(-3, 7), z: between(-22, -10) };
    const movement = random() < 0.9 ?
      { x: between(-0.2, 0.2), y: -between(0.1, 12), z: between(-0.2, 0.2) } :
      { x: between(-4, 4), y: between(-4, 4), z: between(-4, 4) };
    const includeWalls = random() < 0.5;
    const expected = referenceBest(origin, movement, includeWalls);
    assert.equal(grid.queryBest(origin, movement, includeWalls), expected,
      `RayGrid sample ${sample}`);
    assert.equal(surface.queryBest(origin, movement, includeWalls), expected,
      `sample ${sample} origin ${JSON.stringify(origin)} movement ${JSON.stringify(movement)}`);
  }
});

test("a downward ray stops on the upper deck, not the one below it", () => {
  const fraction = surface.queryBest({ x: 2, y: 6, z: -19 }, { x: 0, y: -6, z: 0 }, false);
  assert.equal(fraction, 0.3333333432674408);
  assert.equal((surface as any).bestTriangle.a.y, 4);
});

test("#27: the observation grid and the optimized static surface both match the client", () => {
  const point = (x: number, y: number, z: number) => ({ x: Math.fround(x), y: Math.fround(y), z: Math.fround(z) });
  const make = (shape: ReturnType<typeof triangle>) => new StaticTrackSurface([shape] as never,
    triangleIntersectsOrientedBox as never, dependencies as never);
  // village_R01, triangle 1716. These are the float32 results of the original and legacy axis orders.
  const slope = make(triangle(...[320.05035, 26.849836, -1116.332, 320.03, 26.849836, -1086.332,
    400.0489, 46.84984, -1116.2775].map(Math.fround) as Parameters<typeof triangle>));
  const origin = point(328.1436, 29.667374, -1108.2222);
  const movement = point(-0.095013484, -0.98609227, 0.13636135);
  const flat = make(triangle(0, 0, 0, 0, 0, 1, 1, 0, 0));
  for (const version of [undefined, 1, 2, 1, undefined] as const) {
    const expected = new Float32Array(Uint32Array.of(version === 1 ? 0x3f52e633 : 0x3f52e631).buffer)[0];
    assert.equal(slope.queryBest(origin, movement, false, version), expected);
    assert.equal(rayGridFor(slope, version).queryBest(origin, movement, false), expected);
    for (const d of [Math.fround(0.0001), Math.fround(-0.0001)]) {
      const a = point(0.25, d / 2, 0.25), b = point(0, -d, 0);
      const fraction = version !== 1 && d > 0 ? Infinity : 0.5;
      assert.equal(flat.queryBest(a, b, true, version), fraction);
      assert.equal(rayGridFor(flat, version).queryBest(a, b, true), fraction);
    }
  }
});

test("height-culled OBB queries equal the original cell walk", () => {
  for (let sample = 0; sample < 4000; sample++) {
    const box = {
      center: { x: between(-2, 10), y: between(-3, 7), z: between(-22, -10) },
      axes: [{ x: 1, y: 0, z: 0 }, { x: 0, y: 1, z: 0 }, { x: 0, y: 0, z: 1 }],
      halfExtents: [between(0.2, 2.5), between(0.2, 2.5), between(0.2, 2.5)],
    };
    const actual = surface.queryObb(box as never)
      .map(hit => (hit.roadDescriptor as { owner: string }).owner)
      .sort();
    assert.deepEqual(actual, referenceOverlaps(box),
      `sample ${sample} center ${JSON.stringify(box.center)}`);
  }
});
