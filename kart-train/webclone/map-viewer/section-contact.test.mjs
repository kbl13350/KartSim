import test from 'node:test';
import assert from 'node:assert/strict';
import { connectedSurfacePatches } from './section-contact.mjs';

const rectangle = (x0, x1, z0, z1, y = 0) => ({ vertices3d:
  [[x0, y, z0], [x0, y, z1], [x1, y, z1], [x1, y, z0]] });

test('follow overlapping road strips and T junctions without shared vertices', () => {
  const patches = [rectangle(0, 10, 0, 3), rectangle(3, 6, 2, 12, .08),
    rectangle(5, 14, 6, 9, .08), rectangle(7, 9, -1, 14, 12), rectangle(0, 1, 0, 3, -.8)];
  assert.deepEqual(connectedSurfacePatches(patches, new Set([0])).patches, patches.slice(0, 3));
});

test('connect crossing strips whose intersection contains no original vertex', () => {
  const patches = [rectangle(0, 10, 4, 6), rectangle(4, 6, 0, 10)];
  assert.deepEqual(connectedSurfacePatches(patches, new Set([0])).patches, patches);
});

test('crossing roads on different floors remain separate local islands', () => {
  const patches = [rectangle(0, 10, 4, 6), rectangle(4, 6, 0, 10, 2)];
  const result = connectedSurfacePatches(patches, new Set([0]));
  assert.deepEqual(result.patches, [patches[0]]);
  assert.deepEqual(result.islands, [[patches[1]]]);
});

test('a long thin clipping sliver cannot bridge an actual wall gap', () => {
  // A gate almost parallel to a source triangle leaves a ~0.02 mm sliver.
  // Expanded half-planes falsely contain the neighbouring polygon's vertices
  // beyond the sharp tip, even though every bounded edge is over 7 cm away.
  const sliver = { vertices3d: [[0,0,0],[.06468,0,-11.91761],[.06466,0,-11.91762]] };
  const outside = { vertices3d: [[4.22871,0,-11.34932],[1.03555,0,-18.44339],
    [.06721,0,-12.23288],[.10044,0,-11.99301]] };
  for (const vertices of [sliver.vertices3d, [...sliver.vertices3d].reverse()]) {
    const seed = { vertices3d: vertices };
    const result = connectedSurfacePatches([seed,outside],new Set([0]));
    assert.deepEqual(result.patches,[seed]);
    assert.deepEqual(result.islands,[[outside]]);
  }
});

test('bounded edge distance preserves small seams and rejects diagonal corner gaps', () => {
  const road = rectangle(0,10,0,10);
  const seam = rectangle(10.02,12,2,8);
  const corner = rectangle(10.02,12,10.02,12);
  assert.deepEqual(connectedSurfacePatches([road,seam],new Set([0])).patches,[road,seam]);
  assert.deepEqual(connectedSurfacePatches([road,corner],new Set([0])).patches,[road]);
});

test('stop explicitly when a dense local collision graph exceeds its budget', () => {
  const result = connectedSurfacePatches(Array.from({ length: 8 }, () => rectangle(0, 10, 0, 10)), new Set([0]), 4);
  assert.equal(result.skipped, 'SURFACE_CONTACT_BUDGET');
  assert.deepEqual(result.patches, []);
});

test('distant Z/height fragments sharing an X span do not consume the narrow-phase budget', () => {
  const patches=Array.from({length:100},(_,i)=>rectangle(0,100,i*20,i*20+5));
  const result=connectedSurfacePatches(patches,new Set([0]),1);
  assert.equal(result.skipped,null);
  assert.equal(result.testedPairs,0);
  assert.deepEqual(result.patches,[patches[0]]);
});

test('optional finite contact rejects point junctions and millimetre-wide bridges without changing default connectivity', () => {
  const road=rectangle(0,10,0,10),bridge=rectangle(10,30,0,.002),outside=rectangle(30,40,0,10);
  const patches=[road,bridge,outside];
  assert.deepEqual(connectedSurfacePatches(patches,new Set([0])).patches,patches);
  assert.deepEqual(connectedSurfacePatches(patches,new Set([0]),250000,{minContactSpan:.05}).patches,[road]);
  const corner=rectangle(10,20,10,20);
  assert.deepEqual(connectedSurfacePatches([road,corner],new Set([0]),250000,{minContactSpan:.05}).patches,[road]);
});

test('finite contact retains wide shared edges, small seams, overlaps and crossing strips', () => {
  const road=rectangle(0,10,0,10);
  for(const neighbour of [rectangle(10,20,2,8),rectangle(10.02,20,2,8),rectangle(8,20,2,8,.1)]) {
    assert.deepEqual(connectedSurfacePatches([road,neighbour],new Set([0]),250000,{minContactSpan:.05}).patches,[road,neighbour]);
  }
  const crossing=[rectangle(0,10,4,6),rectangle(4,6,0,10)];
  assert.deepEqual(connectedSurfacePatches(crossing,new Set([0]),250000,{minContactSpan:.05}).patches,crossing);
});

test('thin fragments are retained as leaves but cannot relay reachability between broad floors', () => {
  const road=rectangle(0,10,0,10),cap=rectangle(8,32,9.9,10),outside=rectangle(30,40,0,10);
  const patches=[road,cap,outside],before=JSON.stringify(patches);
  assert.deepEqual(connectedSurfacePatches(patches,new Set([0]),250000,{minContactSpan:.05}).patches,patches);
  const result=connectedSurfacePatches(patches,new Set([0]),250000,{minContactSpan:.05,minPatchWidth:.25});
  assert.deepEqual(result.patches,[road,cap]);
  assert.deepEqual(result.islands,[[outside]]);
  assert.ok(result.narrowConnections>0);
  assert.equal(JSON.stringify(patches),before);
});

test('a chain of thin leaves cannot flood onwards, while a broad alternate connection remains valid', () => {
  const road=rectangle(0,10,0,10),cap1=rectangle(8,20,9.9,10),cap2=rectangle(20,32,9.9,10),outside=rectangle(30,40,0,10);
  const options={minContactSpan:.05,minPatchWidth:.25};
  assert.deepEqual(connectedSurfacePatches([road,cap1,cap2,outside],new Set([0]),250000,options).patches,[road,cap1]);
  const link=rectangle(8,32,2,8),patches=[road,cap1,cap2,outside,link];
  assert.deepEqual(connectedSurfacePatches(patches,new Set([0]),250000,options).patches,patches);
});
