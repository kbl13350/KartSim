import test from 'node:test';
import assert from 'node:assert/strict';
import { createWallIndex, wallBarrierCell, clipWallSegment } from './section-walls.mjs';
import { constrainSurfaceByWalls, surfaceArea } from './section-surface.mjs';

const vec = ([x,y,z]) => ({ x,y,z });
const triangle = (a,b,c, extra = {}) => ({ a: vec(a), b: vec(b), c: vec(c), normal: vec([1,0,0]), ...extra });
function wall(x, from = -1, to = 11, bottom = -1, top = 3) {
  const a = [x,bottom,from], b = [x,top,from], c = [x,top,to], d = [x,bottom,to];
  return [triangle(a,b,c), triangle(a,c,d)];
}
const rectangle = (y = () => 0) => [[0,y(0),0],[0,y(10),10],[10,y(10),10],[10,y(0),0]];
function surface(polygons = [rectangle()]) {
  return { patches: polygons.map((vertices3d, triangleIndex) => ({ triangleIndex, vertices3d })),
    points: polygons.flatMap(p => p.slice(1,-1).flatMap((_,i) => [p[0],p[i+1],p[i+2]])),
    area: polygons.reduce((sum,p) => sum + surfaceArea(p), 0), sourceTriangleCount: polygons.length,
    candidatePatches: [], alternateIslands: 0, alternateSourceTriangles: [], skipped: null };
}
const section = (height = () => 0) => ({ frames3d: [[2,height(1),1],[2,height(9),9]], entryGates: [], exitGates: [] });
const near = (a,b) => assert.ok(Math.abs(a-b) < 1e-6, `${a} != ${b}`);

test('index retains finite static slopes/low faces as potential barriers and returns detached snapshots', () => {
  const valid = wall(5);
  const index = createWallIndex([...valid,
    triangle([1,0,0],[1,.2,0],[1,.2,10]),
    triangle([1,0,0],[1,2,0],[1,2,10], { normal: { y: .7 } }),
    triangle([NaN,0,0],[1,2,0],[1,2,10]),
    { normal: { y: 0 } },
    ...wall(9).map(t => ({ ...t, roadDescriptor: { road: { attributes: [{ name: 'surface', value: '리셋' }] } } }))]);
  assert.equal(index.count, 4);
  assert.equal(index.query([0,0,0],[4,1,10]).length, 2);
  assert.deepEqual(index.query([4,0,0],[6,1,10]).map(w => w.collisionIndex), [0,1]);
  const snapshot = index.snapshot(); snapshot[0].points[0][0] = 999;
  assert.equal(index.snapshot()[0].points[0][0], 5);
  valid[0].a.x = 888;
  assert.equal(index.snapshot()[0].points[0][0], 5);
});

test('an inclined collision bank blocks the hidden base floor without a near-vertical normal', () => {
  const a=[5,0,-1],b=[5,0,11],c=[7,3,11],d=[7,3,-1];
  const bank=[triangle(a,b,c,{normal:vec([-.83,.55,0])}),triangle(a,c,d,{normal:vec([-.83,.55,0])})];
  const result=constrainSurfaceByWalls(surface(),section(),createWallIndex(bank));
  assert.equal(result.wallConstraintSkipped,null);
  assert.ok(result.points.length>0&&result.points.every(p=>p[0]<5.01),
    'Do not tunnel through a shared base floor under a collision bank');
});

test('spatial wall queries match exhaustive bounds, including negative tiles and oversized faces',()=>{
  const faces=[...wall(-33,-80,100),...wall(32,-1,100),
    triangle([-2000,1,-2000],[-2000,1,2000],[2000,1,2000])];
  const index=createWallIndex(faces),all=index.snapshot();
  for (const [min,max] of [[[-34,0,-50],[-31,2,50]],[[31,0,0],[34,2,64]],
    [[-3000,0,-3000],[3000,3,3000]],[[0,10,0],[1,11,1]]]) {
    assert.deepEqual(index.query(min,max),all.filter(w=>[0,1,2].every(k=>w.min[k]<=max[k]&&w.max[k]>=min[k])));
  }
});

test('wall display edges are clipped next to retained road in either polygon winding',()=>{
  for (const polygon of [rectangle(),[...rectangle()].reverse()]) {
    const clipped=clipWallSegment([[-100,.35,5],[100,.35,5]],polygon);
    near(clipped[0][0],-.12);near(clipped[1][0],10.12);
    assert.equal(clipWallSegment([[-100,.35,-5],[100,.35,-5]],polygon),null);
  }
});

test('coplanar supporting faces stay drivable, while low overhead solid faces block the underlying floor', () => {
  const face=y=>[triangle([4,y,-1],[4,y,11],[6,y,11],{normal:vec([0,1,0])}),
    triangle([4,y,-1],[6,y,11],[6,y,-1],{normal:vec([0,1,0])})];
  for (const y of [0,1,8,-1]) {
    const result=constrainSurfaceByWalls(surface(),section(),createWallIndex(face(y)));
    near(result.area,100);
  }
  const result=constrainSurfaceByWalls(surface(),section(),createWallIndex(face(.5)));
  assert.equal(result.wallConstraintSkipped,null);
  assert.ok(result.points.every(p=>p[0]<4));
});

test('the near-ground band catches staggered sloping wall seams missed by a single height slice', () => {
  const tilted=[triangle([5,0,-1],[5,0,11],[6,3,11]),triangle([5,0,-1],[6,3,11],[6,3,-1])];
  const index=createWallIndex(tilted);
  const cell=wallBarrierCell(index.snapshot()[0],rectangle());
  assert.ok(cell.planes.length>=3);
  const result=constrainSurfaceByWalls(surface(),section(),index);
  assert.equal(result.wallConstraintSkipped,null);
  assert.ok(result.points.every(p=>p[0]<5.01));
});

test('a roof inside the broad display envelope cannot seed a second disconnected floor', () => {
  const original=surface([rectangle(),rectangle(()=>2)]);
  const result=constrainSurfaceByWalls(original,section(),createWallIndex(wall(5)));
  assert.equal(result.wallConstraintSkipped,null);
  assert.ok(result.points.every(p=>p[1]===0&&p[0]<5));
});

test('a wall cuts connectivity inside one large floor triangle without changing source geometry', () => {
  const original = surface([[[0,0,0],[0,0,10],[10,0,0]]]);
  const segment = { ...section(), frames3d: [[2,0,1],[2,0,6]] };
  const walls = wall(5), before = JSON.stringify({ original, segment, walls });
  const result = constrainSurfaceByWalls(original, segment, createWallIndex(walls));
  near(result.area, 37.2992);
  assert.ok(result.points.every(p => p[0] <= 4.960001));
  assert.deepEqual([...new Set(result.patches.map(p => p.triangleIndex))], [0]);
  assert.equal(result.wallConstraintSkipped, null);
  assert.equal(result.wallFacesUsed.length, 2);
  assert.equal(JSON.stringify({ original, segment, walls }), before);
});

test('a microscopic gate seam cannot bypass a wall through a discarded small intersection', () => {
  // The seam itself exceeds the display area cutoff, but its overlap with the
  // wall's narrow numerical strip is smaller than that cutoff.
  const seam = [[0,0,0],[10,0,0],[10,0,.000001]];
  const result = constrainSurfaceByWalls(surface([rectangle(),seam]),section(),createWallIndex(wall(5)));
  assert.equal(result.wallConstraintSkipped,null);
  assert.ok(result.points.every(p=>p[0]<=4.960001),'Cut the seam instead of reconnecting both wall sides');
  assert.ok(result.area>49.59&&result.area<49.61);
});

test('local face queries do not spend the clipping budget on walls between distant floor patches', () => {
  const floors=[rectangle().map(p=>[p[0]/10,p[1],p[2]]),rectangle().map(p=>[9+p[0]/10,p[1],p[2]])];
  const segment={...section(),frames3d:[[.2,0,1],[.2,0,9]]};
  const unrelated=Array.from({length:50},(_,i)=>wall(4+i*.01)).flat();
  const result=constrainSurfaceByWalls(surface(floors),segment,createWallIndex([...wall(.6),...unrelated]),
    undefined,undefined,{maxTests:20});
  assert.equal(result.wallConstraintSkipped,null);
  assert.ok(result.points.length>0&&result.points.every(p=>p[0]<=.560001));
});

test('a finite wall still allows connectivity around its ends', () => {
  const original = surface();
  const result = constrainSurfaceByWalls(original, section(), createWallIndex(wall(5,3,7)));
  assert.ok(result.points.some(p => p[0] === 10), 'Retain the road reachable around the wall');
  assert.ok(result.area > 99 && result.area < 100, 'Only remove the thin physical wall strip');
  assert.equal(result.wallConstraintSkipped, null);
});

test('a genuine opening between two walls connects the road on both sides', () => {
  const result = constrainSurfaceByWalls(surface(), section(), createWallIndex([...wall(5,-1,4), ...wall(5,6,11)]));
  assert.ok(result.points.some(p => p[0] === 10));
  assert.ok(result.area > 99 && result.area < 100);
  assert.equal(result.wallConstraintSkipped, null);
});

test('a millimetre-wide gate remnant around a real wall end does not flood an adjacent road', () => {
  const floor=(a,b,z0,z1)=>[[a,0,z0],[a,0,z1],[b,0,z1],[b,0,z0]];
  const original=surface([floor(0,4,0,10),floor(4,6,9.999,10),floor(6,10,0,10)]);
  const result=constrainSurfaceByWalls(original,section(),createWallIndex(wall(4,-1,9.8)));
  assert.equal(result.wallConstraintSkipped,null);
  assert.ok(result.points.length>0&&result.points.every(p=>p[0]<=6),'The attached thin edge can remain visible');
  assert.ok(!result.patches.some(p=>p.triangleIndex===2));
});

test('walls under this road or hanging above the near-ground slice do not block it', () => {
  for (const [bottom,top] of [[-5,-1],[1,5]]) {
    const original = surface();
    const index = createWallIndex(wall(5,-1,11,bottom,top));
    assert.equal(wallBarrierCell(index.snapshot()[0], original.patches[0].vertices3d), null);
    const result = constrainSurfaceByWalls(original, section(), index);
    near(result.area, original.area);
    assert.deepEqual(result.wallFacesUsed, []);
  }
});

test('the wall slice follows the local sloped road plane', () => {
  const height = z => z * .5;
  const original = surface([rectangle(height)]);
  const result = constrainSurfaceByWalls(original, section(height), createWallIndex(wall(5,-1,11,-1,8)));
  assert.ok(result.points.every(p => Math.abs(p[1]-height(p[2])) < 1e-7), 'Clipped vertices remain on their actual floor');
  assert.ok(result.points.every(p => p[0] <= 4.960001));
  near(result.area, 49.6 * Math.sqrt(1.25));
  assert.equal(result.wallConstraintSkipped, null);
});

test('ground walls never remove a separate elevated road in the same XZ footprint', () => {
  const original = surface([rectangle(() => 8)]);
  const result = constrainSurfaceByWalls(original, section(() => 8), createWallIndex(wall(5)));
  near(result.area, 100);
  assert.deepEqual(result.wallFacesUsed, []);
});

test('budget exhaustion reports a skip and returns all of the original estimate', () => {
  const original = surface(), index = createWallIndex(wall(5));
  for (const [options,code] of [[{ maxTests: 0 },'WALL_CLIP_BUDGET'], [{ maxFragments: 0 },'WALL_FRAGMENT_BUDGET']]) {
    const result = constrainSurfaceByWalls(original, section(), index, undefined, undefined, options);
    assert.equal(result.wallConstraintSkipped, code);
    assert.equal(result.patches, original.patches);
    near(result.area, original.area);
    assert.equal(result.wallRemovedArea, 0);
  }
});

test('an unresolved route seed falls back explicitly instead of reporting no drivable road', () => {
  const original = surface(), segment = { ...section(), frames3d: [[-5,0,1],[-5,0,9]] };
  const result = constrainSurfaceByWalls(original, segment, createWallIndex(wall(5)));
  assert.equal(result.wallConstraintSkipped, 'WALL_SEED_UNRESOLVED');
  assert.equal(result.patches, original.patches);
  near(result.area, original.area);
});

test('wall refinement can only remove original confirmed coverage and preserves candidate classification', () => {
  const original = surface();
  original.candidatePatches = [{ triangleIndex: 777, vertices3d: rectangle(() => 10) }];
  original.alternateIslands = 1; original.alternateSourceTriangles = [777];
  const result = constrainSurfaceByWalls(original, section(), createWallIndex(wall(5)));
  assert.ok(result.area < original.area);
  assert.equal(result.candidatePatches, original.candidatePatches);
  assert.equal(result.alternateIslands, 1);
  assert.deepEqual(result.alternateSourceTriangles, [777]);
  assert.ok(result.patches.every(p => p.triangleIndex === 0));
});
