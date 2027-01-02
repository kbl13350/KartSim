// Read-only copy of StaticTrackSurface.queryBest for the observation lidar: the same cells, the same
// float32 steps of rayTriangleFraction and the same minimum, so every fraction matches bit for bit.
// It keeps the cells in a dense array and the triangles in typed arrays instead of a Map, a Set and
// a fresh object per triangle test. It never touches the surface, so physics queries are unaffected.
import type { PhysicsVersion } from "./src/world/physics-version";

interface Vec { x: number; y: number; z: number }

const f32 = Math.fround;
// Products and each sum are rounded, in original client axis order (x,-z,y) or legacy KartSim order.
const dot = (legacy: boolean, x: number, y: number, z: number) => legacy
  ? f32(f32(f32(x) + f32(y)) + f32(z)) : f32(f32(f32(x) + f32(z)) + f32(y));
const CELL_FACTOR = 67108864;
const PARALLEL_EPSILON = f32(0.0001);
const FLOOR_NORMAL_Y = 0.6499999761581421;
/** Same margin as StaticTrackSurface.queryBest: cover float32 rounding of the crossing. */
const HEIGHT_EPSILON = 0.01;
const cellCoordinate = (value: number) => Math.trunc(f32(value * f32(0.25)));

export class RayGrid {
  private readonly tri: Float64Array;
  private readonly triMinY: Float64Array;
  private readonly triMaxY: Float64Array;
  private readonly stamp: Uint32Array;
  private readonly start: Int32Array;
  private readonly items: Int32Array;
  private readonly floorStart: Int32Array;
  private readonly floorItems: Int32Array;
  private readonly cellMinY: Float64Array;
  private readonly cellMaxY: Float64Array;
  private readonly x0: number; private readonly y0: number;
  private readonly width: number; private readonly height: number;
  private mark = 0;

  constructor(surface: { triangles: readonly any[]; cells: Map<number, number[]> }, private readonly physicsVersion: PhysicsVersion = 2) {
    const triangles = surface.triangles, n = triangles.length;
    this.tri = new Float64Array(n * 9);
    this.triMinY = new Float64Array(n);
    this.triMaxY = new Float64Array(n);
    const wall = new Uint8Array(n);
    this.stamp = new Uint32Array(n);
    triangles.forEach((t, i) => {
      const o = i * 9;
      this.tri[o] = t.a.x; this.tri[o + 1] = t.a.y; this.tri[o + 2] = t.a.z;
      this.tri[o + 3] = f32(t.b.x - t.a.x); this.tri[o + 4] = f32(t.b.y - t.a.y); this.tri[o + 5] = f32(t.b.z - t.a.z);
      this.tri[o + 6] = f32(t.c.x - t.a.x); this.tri[o + 7] = f32(t.c.y - t.a.y); this.tri[o + 8] = f32(t.c.z - t.a.z);
      wall[i] = Math.abs(t.normal.y) < FLOOR_NORMAL_Y ? 1 : 0;
      this.triMinY[i] = Math.min(t.a.y, t.b.y, t.c.y);
      this.triMaxY[i] = Math.max(t.a.y, t.b.y, t.c.y);
    });
    const cells: [number, number, number[]][] = [];
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, total = 0;
    for (const [key, occupants] of surface.cells) {
      const x = Math.round(key / CELL_FACTOR), y = key - x * CELL_FACTOR;
      if (x * CELL_FACTOR + y !== key) throw new Error(`RayGrid cannot decode cell key ${key}`);
      cells.push([x, y, occupants]);
      x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
      total += occupants.length;
    }
    this.x0 = x0; this.y0 = y0; this.width = x1 - x0 + 1; this.height = y1 - y0 + 1;
    const count = new Int32Array(this.width * this.height + 1);
    for (const [x, y, occupants] of cells) count[(y - y0) * this.width + (x - x0) + 1] = occupants.length;
    for (let i = 1; i < count.length; i++) count[i]! += count[i - 1]!;
    this.start = count;
    this.items = new Int32Array(total);
    for (const [x, y, occupants] of cells) this.items.set(occupants, count[(y - y0) * this.width + (x - x0)]!);
    this.floorStart = new Int32Array(count.length);
    for (let cell = 0; cell + 1 < count.length; cell++) {
      let floors = 0;
      for (let item = count[cell]!; item < count[cell + 1]!; item++) {
        if (!wall[this.items[item]!]) floors++;
      }
      this.floorStart[cell + 1] = this.floorStart[cell]! + floors;
    }
    this.floorItems = new Int32Array(this.floorStart[this.floorStart.length - 1]!);
    for (let cell = 0; cell + 1 < count.length; cell++) {
      let floor = this.floorStart[cell]!;
      for (let item = count[cell]!; item < count[cell + 1]!; item++) {
        const index = this.items[item]!;
        if (!wall[index]) this.floorItems[floor++] = index;
      }
    }
    this.cellMinY = new Float64Array(this.width * this.height);
    this.cellMaxY = new Float64Array(this.width * this.height);
    for (const [x, y, occupants] of cells) {
      let minY = Infinity, maxY = -Infinity;
      for (const index of occupants) {
        minY = Math.min(minY, this.triMinY[index]!);
        maxY = Math.max(maxY, this.triMaxY[index]!);
      }
      const cell = (y - y0) * this.width + (x - x0);
      this.cellMinY[cell] = minY;
      this.cellMaxY[cell] = maxY;
    }
  }

  queryBest(origin: Vec, movement: Vec, includeWalls: boolean): number {
    const ox = origin.x, oy = origin.y, oz = origin.z, mx = movement.x, my = movement.y, mz = movement.z;
    const endX = f32(ox + mx), endZ = f32(oz + mz);
    const endY = f32(oy + my);
    const rayMinY = Math.min(oy, endY) - HEIGHT_EPSILON;
    const rayMaxY = Math.max(oy, endY) + HEIGHT_EPSILON;
    const minX = Math.max(cellCoordinate(Math.min(ox, endX)), this.x0) - this.x0;
    const maxX = Math.min(cellCoordinate(Math.max(ox, endX)), this.x0 + this.width - 1) - this.x0;
    const minY = Math.max(cellCoordinate(-Math.max(oz, endZ)), this.y0) - this.y0;
    const maxY = Math.min(cellCoordinate(-Math.min(oz, endZ)), this.y0 + this.height - 1) - this.y0;
    const legacy = this.physicsVersion === 1;
    const dotZ = legacy ? mz : f32(mz); // routeDot rounds Z before multiplying
    const positiveLimit = legacy ? PARALLEL_EPSILON : 0.0001;
    const tri = this.tri, stamp = this.stamp;
    const start = includeWalls ? this.start : this.floorStart;
    const items = includeWalls ? this.items : this.floorItems;
    const triMinY = this.triMinY, triMaxY = this.triMaxY;
    const cellMinY = this.cellMinY, cellMaxY = this.cellMaxY;
    if (++this.mark === 0xffffffff) { stamp.fill(0); this.mark = 1; }
    const mark = this.mark;
    let best = Number.POSITIVE_INFINITY;
    for (let y = minY; y <= maxY; y++) {
      for (let x = minX; x <= maxX; x++) {
        const cell = y * this.width + x;
        if (cellMaxY[cell]! < rayMinY || rayMaxY < cellMinY[cell]!) continue;
        for (let j = start[cell]!, end = start[cell + 1]!; j < end; j++) {
          const index = items[j]!;
          if (stamp[index] === mark) continue;
          stamp[index] = mark;
          if (triMaxY[index]! < rayMinY || rayMaxY < triMinY[index]!) continue;
          const o = index * 9;
          const abx = tri[o + 3]!, aby = tri[o + 4]!, abz = tri[o + 5]!;
          const acx = tri[o + 6]!, acy = tri[o + 7]!, acz = tri[o + 8]!;
          const px = f32(f32(my * acz) - f32(mz * acy));
          const py = f32(f32(mz * acx) - f32(mx * acz));
          const pz = f32(f32(mx * acy) - f32(my * acx));
          const det = dot(legacy, abx * px, aby * py, abz * pz);
          if (det > -PARALLEL_EPSILON && det < positiveLimit) continue;
          const inv = f32(1 / det);
          const sx = f32(ox - tri[o]!), sy = f32(oy - tri[o + 1]!), sz = f32(oz - tri[o + 2]!);
          const u = f32(dot(legacy, sx * px, sy * py, sz * pz) * inv);
          if (u < 0 || u > 1) continue;
          const cx = f32(f32(sy * abz) - f32(sz * aby));
          const cy = f32(f32(sz * abx) - f32(sx * abz));
          const cz = f32(f32(sx * aby) - f32(sy * abx));
          const v = f32(dot(legacy, mx * cx, my * cy, dotZ * cz) * inv);
          if (v < 0 || f32(u + v) > 1) continue;
          const fraction = f32(dot(legacy, acx * cx, acy * cy, acz * cz) * inv);
          if (fraction >= 0 && fraction <= 1 && !(fraction > best)) best = fraction;
        }
      }
    }
    return best;
  }
}

const grids = { 1: new WeakMap<object, RayGrid>(), 2: new WeakMap<object, RayGrid>() };

/** One grid per loaded surface and physics version, shared by every race on it. */
export function rayGridFor(surface: any, physicsVersion: PhysicsVersion = 2): RayGrid {
  const cache = grids[physicsVersion];
  let grid = cache.get(surface);
  if (!grid) { grid = new RayGrid(surface, physicsVersion); cache.set(surface, grid); }
  return grid;
}
