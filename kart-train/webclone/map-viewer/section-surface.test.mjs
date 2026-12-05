import test from 'node:test';
import assert from 'node:assert/strict';
import { buildSectionSurface, surfaceArea } from './section-surface.mjs';

const vec = ([x, y, z]) => ({ x, y, z });
function triangle(a, b, c) {
  const u = b.map((v, k) => v - a[k]), v = c.map((n, k) => n - a[k]);
  const n = [u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]];
  return { a: vec(a), b: vec(b), c: vec(c), normal: vec(n.map(value => value / Math.hypot(...n))) };
}
function gate(points, normal) {
  return { gate: { normal, triangles3d: [points[0], points[1], points[2], points[0], points[2], points[3]] } };
}
function straightSection(from, to) {
  const end = z => gate([[-1, -1, z], [31, -1, z], [31, 12, z], [-1, 12, z]], [0, 0, 1]);
  return { frames3d: [[15, 0, from], [15, 0, to]], entryGates: [end(from)], exitGates: [end(to)] };
}
function straightRoad(y = 0, underside = false) {
  const a = [0, y, 0], b = [0, y, 10], c = [30, y, 10], d = [30, y, 0];
  return underside ? [triangle(a, c, b), triangle(a, d, c)] : [triangle(a, b, c), triangle(a, c, d)];
}
const close = (a, b, message) => assert.ok(Math.abs(a - b) < 1e-6, message ?? `${a} != ${b}`);

test('a 1.58 m section clips a visible full-width strip out of larger source faces', () => {
  const triangles = straightRoad(), before = JSON.stringify(triangles);
  const result = buildSectionSurface(straightSection(3, 4.58), triangles);
  assert.equal(result.sourceTriangleCount, 2);
  close(result.area, 30 * 1.58);
  close(Math.min(...result.points.map(p => p[0])), 0);
  close(Math.max(...result.points.map(p => p[0])), 30);
  assert.ok(result.points.every(p => p[2] >= 3 - 1e-7 && p[2] <= 4.58 + 1e-7 && p[1] === 0));
  assert.equal(JSON.stringify(triangles), before, 'Clipping must not mutate the physical collision mesh');
});

test('adjacent intervals share a gate without stealing or duplicating each other’s surface', () => {
  const triangles = straightRoad();
  const a = buildSectionSurface(straightSection(3, 4.58), triangles);
  const b = buildSectionSurface(straightSection(4.58, 8), triangles);
  close(a.area + b.area, 30 * 5);
  close(Math.max(...a.points.map(p => p[2])), Math.min(...b.points.map(p => p[2])));
});

test('a curved interval includes every road face with no gaps or double-painted corridor joins', () => {
  const point = (radius, angle) => [radius * Math.cos(angle), 0, radius * Math.sin(angle)];
  const triangles = [];
  for (let i = 0; i < 8; i++) {
    const a = i * Math.PI / 16, b = (i + 1) * Math.PI / 16;
    triangles.push(triangle(point(20, a), point(20, b), point(40, b)),
      triangle(point(20, a), point(40, b), point(40, a)));
  }
  const segment = { frames3d: Array.from({ length: 5 }, (_, i) => point(30, i * Math.PI / 8)),
    entryGates: [gate([[20, -1, 0], [40, -1, 0], [40, 12, 0], [20, 12, 0]], [0, 0, 1])],
    exitGates: [gate([[0, -1, 20], [0, -1, 40], [0, 12, 40], [0, 12, 20]], [-1, 0, 0])] };
  const result = buildSectionSurface(segment, triangles);
  assert.equal(result.sourceTriangleCount, 16);
  const expected = 8 * 0.5 * (40 ** 2 - 20 ** 2) * Math.sin(Math.PI / 16);
  close(result.area, expected);
  for (let i = 0; i < triangles.length; i++) {
    const source = triangles[i];
    const expectedArea = surfaceArea([source.a, source.b, source.c].map(p => [p.x, p.y, p.z]));
    const actual = result.patches.filter(p => p.triangleIndex === i).reduce((area, p) => area + surfaceArea(p.vertices3d), 0);
    close(actual, expectedArea, `Source face ${i} must be fully covered exactly once`);
  }
});

test('reject undersides, other floors, distant scenery and disconnected nearby beams', () => {
  const road = straightRoad();
  const beam = [triangle([-1, -0.8, 3], [-1, -0.8, 6], [1, -0.8, 6]),
    triangle([-1, -0.8, 3], [1, -0.8, 6], [1, -0.8, 3])];
  const distant = straightRoad().map(t => ({ ...t,
    a: { ...t.a, x: t.a.x + 100 }, b: { ...t.b, x: t.b.x + 100 }, c: { ...t.c, x: t.c.x + 100 } }));
  const result = buildSectionSurface(straightSection(3, 4.58),
    [...road, ...straightRoad(-2, true), ...straightRoad(16), ...beam, ...distant]);
  assert.deepEqual([...new Set(result.patches.map(p => p.triangleIndex))].sort(), [0, 1]);
  close(result.area, 47.4);
});

test('use full-precision runtime gates and frames when provided', () => {
  const segment = straightSection(3, 4.58);
  const runtime = { frames: [[15, 0, 3.005], [15, 0, 4.585]].map(p => ({ position: vec(p) })) };
  for (const [side, edges] of [['incoming', segment.entryGates], ['outgoing', segment.exitGates]])
    runtime[side] = edges.map(({ gate }) => ({ gate: { normal: vec(gate.normal), triangles:
      [gate.triangles3d.slice(0, 3), gate.triangles3d.slice(3)].map(t => t.map(p => vec([p[0], p[1], p[2] + 0.005]))) } }));
  const result = buildSectionSurface(segment, straightRoad(), runtime);
  close(Math.min(...result.points.map(p => p[2])), 3.005);
  close(Math.max(...result.points.map(p => p[2])), 4.585);
});

test('extend a truncated level surface guide to its exit without changing native samples', () => {
  const segment = straightSection(3, 80);
  segment.frames3d = [[15, 0, 3], [15, 0, 5]];
  const triangles = straightRoad().map(t => ({ ...t,
    a: { ...t.a, z: t.a.z * 10 }, b: { ...t.b, z: t.b.z * 10 }, c: { ...t.c, z: t.c.z * 10 } }));
  const before = JSON.stringify(segment);
  const result = buildSectionSurface(segment, triangles);
  assert.equal(result.guideExtended, true);
  close(result.area, 30 * 77);
  close(Math.max(...result.points.map(p => p[2])), 80);
  assert.equal(JSON.stringify(segment), before);
});

test('do not extend a surface guide across floors or backwards', () => {
  for (const [from, to, exitHeight] of [[3, 80, 20], [3, -80, 0]]) {
    const segment = straightSection(from, to);
    segment.frames3d = [[15, 0, 3], [15, 0, 5]];
    segment.exitGates[0].gate.triangles3d = segment.exitGates[0].gate.triangles3d.map(p => [p[0], p[1] + exitHeight, p[2]]);
    assert.equal(buildSectionSurface(segment, straightRoad()).guideExtended, false);
  }
});

test('a finish run-off uses its local samples rather than a remote pre-start gate', () => {
  const segment = straightSection(3, 8);
  segment.entryGates[0].gate.final = true;
  // The unrelated exit plane would discard the entire local road.
  segment.exitGates[0].gate.triangles3d = segment.exitGates[0].gate.triangles3d
    .map(p => [p[0], p[1] + 160, p[2] - 100]);
  const before = JSON.stringify(segment);
  const result = buildSectionSurface(segment, [...straightRoad(), ...straightRoad(160)]);
  assert.equal(result.endpointCapped, true);
  assert.equal(result.guideExtended, false);
  close(result.area, 30 * 5);
  assert.ok(result.points.every(p => p[1] === 0 && p[2] >= 3 - 1e-7 && p[2] <= 8 + 1e-7));
  assert.equal(JSON.stringify(segment), before, 'Preserve the real remote gate and native route data');
  // Missing final metadata must fail conservatively rather than hide an unknown edge.
  segment.entryGates[0].gate.final = false;
  const ordinary = buildSectionSurface(segment, straightRoad());
  assert.equal(ordinary.endpointCapped, false);
  assert.equal(ordinary.area, 0);
  // A later run-off section has a plain entry; graph context still proves it
  // follows an explicit finish. Keep the same local cap, without a map-name rule.
  const laterRunOff = buildSectionSurface(segment, [...straightRoad(), ...straightRoad(160)],
    undefined, { afterFinal: true });
  assert.equal(laterRunOff.endpointCapped, true);
  close(laterRunOff.area, 30 * 5);
  assert.ok(laterRunOff.points.every(p => p[1] === 0 && p[2] <= 8 + 1e-7));
});

test('split and merge gates form a union without double-painting their shared road', () => {
  const triangles = straightRoad();
  const split = straightSection(3, 8);
  split.exitGates.push(straightSection(3, 6).exitGates[0]);
  const splitSurface = buildSectionSurface(split, triangles);
  close(splitSurface.area, 30 * 5, 'Either exit must be valid, rather than the intersection of both');
  const merge = straightSection(3, 8);
  merge.entryGates.push(straightSection(2, 8).entryGates[0]);
  const mergeSurface = buildSectionSurface(merge, triangles);
  close(mergeSurface.area, 30 * 6, 'Either incoming path must be valid');
  assert.equal(splitSurface.endpointCapped, false);
  assert.equal(mergeSurface.guideExtended, false);
});

test('include an unlabelled side strip through geometric contact rather than exact vertex equality', () => {
  const rectangle = (x0, x1, z0, z1, y) => [triangle([x0,y,z0], [x0,y,z1], [x1,y,z1]),
    triangle([x0,y,z0], [x1,y,z1], [x1,y,z0])];
  const segment = straightSection(0, 10);
  segment.frames3d = [[15, 0, 0], [15, 0, 10]];
  const road = rectangle(10, 20, 0, 10, 0);
  const sideRoad = rectangle(19, 32, 2, 8, .08);
  const result = buildSectionSurface(segment, [...road, ...sideRoad]);
  assert.equal(result.sourceTriangleCount, 4);
  close(Math.max(...result.points.map(p => p[0])), 32);
});

test('a disconnected route across both finite gates is a candidate, never confirmed yellow road', () => {
  const road = straightRoad();
  const alternate = straightRoad(7);
  const result = buildSectionSurface(straightSection(3, 8), [...road, ...alternate]);
  assert.equal(result.sourceTriangleCount, 2);
  close(result.area, 150);
  assert.equal(result.alternateIslands, 1);
  assert.deepEqual(result.alternateSourceTriangles, [2, 3]);
  assert.ok(result.candidatePatches.every(p => p.vertices3d.every(v => v[1] === 7)));
  const outsideGate = straightRoad(7).map(t => ({ ...t,
    a: { ...t.a, x: t.a.x + 40 }, b: { ...t.b, x: t.b.x + 40 }, c: { ...t.c, x: t.c.x + 40 } }));
  assert.equal(buildSectionSurface(straightSection(3, 8), [...road, ...outsideGate]).alternateIslands, 0);
});

test('exclude native rail-reset trigger planes from selected and candidate road estimates', () => {
  const trigger = straightRoad(7).map(t => ({ ...t, roadDescriptor: { road: {
    attributes: [{ name: 'surface', value: '리셋' }] } } }));
  const result = buildSectionSurface(straightSection(3, 8), [...straightRoad(), ...trigger]);
  close(result.area, 150);
  assert.equal(result.alternateIslands, 0);
});

test('expand a seeded plaza beyond narrow gate widths without admitting disconnected scenery', () => {
  const segment = straightSection(0, 100);
  segment.frames3d = [[15,0,0],[15,0,100]];
  const square = (x0,x1) => [triangle([x0,0,0],[x0,0,100],[x1,0,100]),
    triangle([x0,0,0],[x1,0,100],[x1,0,0])];
  const result = buildSectionSurface(segment, [...square(-80,110), ...square(120,140)]);
  close(result.area,19000);
  assert.ok(result.envelopeExpansions >= 2);
  assert.equal(result.envelopeSearchSkipped,null);
  assert.deepEqual([...new Set(result.patches.map(p=>p.triangleIndex))],[0,1]);
  close(Math.min(...result.points.map(p=>p[0])),-80);
  close(Math.max(...result.points.map(p=>p[0])),110);
});

test('report an unbounded connected surface instead of silently treating the search edge as road boundary', () => {
  const segment = straightSection(0,10);
  const huge = [triangle([-10000,0,0],[-10000,0,10],[10000,0,10]),
    triangle([-10000,0,0],[10000,0,10],[10000,0,0])];
  const result = buildSectionSurface(segment,huge);
  assert.equal(result.envelopeSearchSkipped,'SURFACE_ENVELOPE_BUDGET');
  assert.ok(result.area > 0 && result.area < 200000);
});

test('retain the previous local estimate on a bent route rather than flood a neighbouring road', () => {
  const segment = straightSection(0,10);
  segment.frames3d = [[15,0,0],[25,0,5],[15,0,10]];
  const floor = [triangle([-100,0,0],[-100,0,10],[100,0,10]),
    triangle([-100,0,0],[100,0,10],[100,0,0])];
  const result = buildSectionSurface(segment,floor);
  assert.equal(result.envelopeExpansions,0);
  assert.equal(result.envelopeSearchSkipped,'SURFACE_ENVELOPE_AMBIGUOUS');
  close(result.area,660);
});
