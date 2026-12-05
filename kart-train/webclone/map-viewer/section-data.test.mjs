import test from 'node:test';
import assert from 'node:assert/strict';
import { validateReference, sectionBounds } from './section-data.mjs';

function fixture() {
  const p = (x, y, z) => ({ x, y, z });
  const vertices = [[0, 2, 0], [4, 2, 0], [4, 2, 8]];
  const gatePoints = [[0, 1, 0], [4, 1, 0], [4, 5, 0], [0, 1, 0], [4, 5, 0], [0, 5, 0]];
  const edge = { section: 0, gate: { name: 'entry', final: false, normal: p(0, 0, 1),
    triangles: [gatePoints.slice(0, 3).map(v => p(...v)), gatePoints.slice(3).map(v => p(...v))] } };
  const exportedEdge = { section: 0, gate: { name: 'entry', final: false, normal: [0, 0, 1], triangles3d: gatePoints } };
  const runtime = { trackId: 'beach_R04', sections: [{ frames: [{ position: p(2, 3, 0) }, { position: p(2, 3, 8) }],
    incoming: [edge], outgoing: [edge] }],
    collisionTriangles: [{ a: p(...vertices[0]), b: p(...vertices[1]), c: p(...vertices[2]), normal: p(0, 1, 0) }] };
  const reference = { track: 'beach_R04', segments: [{ id: 'beach_R04:S001', sectionIds: [0],
    frames3d: [[2, 3, 0], [2, 3, 8]], entryGates: [exportedEdge], exitGates: [exportedEdge] }],
    surfacePartition: { exactOwnership: false, patches: [{ triangleIndex: 0, segmentId: 'beach_R04:S001', vertices3d: vertices }] } };
  return { reference, runtime };
}

test('validate live geometry, graph and gates, allowing export rounding', () => {
  const { reference, runtime } = fixture();
  runtime.sections[0].frames[0].position.y += 0.004;
  runtime.collisionTriangles[0].a.x += 0.004;
  assert.equal(validateReference(reference, runtime).length, 1);
});
test('reject a stale map even when section/triangle counts match', () => {
  const { reference, runtime } = fixture();
  runtime.collisionTriangles[0].a.y += 5;
  assert.throws(() => validateReference(reference, runtime), /碰撞三角形/);
});
test('reject a different model variant with explicit section counts', () => {
  const { reference, runtime } = fixture();
  runtime.sections.push(runtime.sections[0]);
  assert.throws(() => validateReference(reference, runtime), /导出 1，游戏 2/);
});
test('validate map identity generically and reject cross-map references', () => {
  for (const track of ['village_R01', 'mine_R01', 'ice_I01', 'future_map']) {
    const { reference, runtime } = fixture();
    reference.track = runtime.trackId = track;
    reference.segments[0].id = reference.surfacePartition.patches[0].segmentId = `${track}:S001`;
    assert.equal(validateReference(reference, runtime).length, 1);
    runtime.trackId = 'beach_R04';
    assert.throws(() => validateReference(reference, runtime), /地图与参考数据不匹配/);
  }
});
test('reject stale frames, gates, finish flags, normals, names and edge targets', () => {
  for (const mutate of [
    data => { data.runtime.sections[0].frames[0].position.y += 8; },
    data => { data.runtime.sections[0].outgoing[0].gate.triangles[0][0].x += 4; },
    data => { data.runtime.sections[0].outgoing[0].gate.final = true; },
    data => { data.runtime.sections[0].outgoing[0].gate.normal.z = -1; },
    data => { data.runtime.sections[0].outgoing[0].gate.name = 'wrong'; },
    data => { data.reference.segments[0].exitGates = [{ section: 2, gate: {} }]; },
  ]) {
    const data = fixture();
    mutate(data);
    assert.throws(() => validateReference(data.reference, data.runtime));
  }
});
test('reject unknown owners and preserve unassigned triangles', () => {
  const { reference, runtime } = fixture();
  reference.surfacePartition.patches[0].segmentId = 'beach_R04:S999';
  assert.throws(() => validateReference(reference, runtime), /碰撞三角形/);
  reference.surfacePartition.patches[0].segmentId = null;
  assert.equal(validateReference(reference, runtime).length, 1);
});
test('focus includes live surface extents and finite gate heights', () => {
  const { reference, runtime } = fixture();
  const triangles = validateReference(reference, runtime);
  assert.deepEqual(sectionBounds(reference.segments[0], reference.surfacePartition.patches, triangles),
    { min: [0, 1, 0], max: [4, 5, 8] });
});

test('parallel gates to the same section match independently without weakening validation', () => {
  const { reference, runtime } = fixture();
  const live = structuredClone(runtime.sections[0].outgoing[0]);
  const exported = structuredClone(reference.segments[0].exitGates[0]);
  live.gate.name = exported.gate.name = 'parallel';
  live.gate.triangles.forEach(t => t.forEach(p => { p.z += 2; }));
  exported.gate.triangles3d.forEach(p => { p[2] += 2; });
  runtime.sections[0].outgoing.push(live);
  reference.segments[0].exitGates.unshift(exported);
  assert.equal(validateReference(reference, runtime).length, 1);
  reference.segments[0].exitGates[0].gate.triangles3d[0][2] += 4;
  assert.throws(() => validateReference(reference, runtime), /三维 gate/);
});
