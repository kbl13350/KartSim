import test from 'node:test';
import assert from 'node:assert/strict';
import { createRuntimeReference } from './section-runtime.mjs';
import { validateReference } from './section-data.mjs';

function fixture() {
  const p = (x, y, z) => ({ x, y, z });
  const edge = section => ({ section, gate: { name: 'end', final: false, normal: p(0, 0, 1),
    triangles: [[p(0, 0, 0), p(4, 0, 0), p(4, 5, 0)], [p(0, 0, 0), p(4, 5, 0), p(0, 5, 0)]] } });
  const section = (index, outgoing, incoming) => ({ length: 8, frames: [
    { position: p(2, 0, index * 8) }, { position: p(2, 0, index * 8 + 8) }],
  outgoing: outgoing.map(edge), incoming: incoming.map(edge) });
  return { trackId: 'arbitrary_variant', firstSection: 1, xmas: true,
    sections: [section(0, [1], [2]), section(1, [2, 3], [0]), section(2, [0], [1, 3]),
      section(3, [2], [1]), section(4, [], [3])],
    collisionTriangles: [{ a: p(0, 0, 0), b: p(4, 0, 0), c: p(4, 0, 8), normal: p(0, 1, 0) },
      { a: p(0, 0, 0), b: p(0, 4, 0), c: p(0, 4, 8), normal: p(1, 0, 0) }] };
}

test('runtime snapshot uses actual first section, BFS branches and independent native gates', () => {
  const runtime = fixture();
  const reference = createRuntimeReference(runtime, { modelPath: 'actual/track_xmas.1s', sha256: 'model-hash' });
  assert.deepEqual(reference.segments.map(s => s.sectionIds[0]), [1, 2, 3, 0, 4]);
  assert.equal(reference.startSegment, 'arbitrary_variant:S001');
  assert.deepEqual(reference.segments[0].successors, ['arbitrary_variant:S002', 'arbitrary_variant:S003']);
  assert.deepEqual(reference.segments[1].predecessors, ['arbitrary_variant:S001', 'arbitrary_variant:S003']);
  assert.deepEqual(reference.segments[4].predecessors, [], 'derive navigable predecessors from actual outgoing edges');
  assert.equal(reference.segments[4].entryGates.length, 1, 'retain stale original incoming gates for auditing');
  assert.deepEqual(reference.audit.unreachableSections, ['arbitrary_variant:S005']);
  assert.equal(reference.edges.length, 5);
  assert.equal(reference.edges.some(e => e.gate.final), false, 'gate name end does not imply final');
  assert.deepEqual(reference.provenance, { source: 'runtime', variant: 'xmas', modelPath: 'actual/track_xmas.1s', sha256: 'model-hash' });
  assert.equal(reference.surfacePartition.method, 'runtime-gate-clipped');
  assert.equal(reference.surfacePartition.exactOwnership, false);
  assert.equal(validateReference(reference, runtime).length, 1);
  runtime.sections[1].frames[0].position.y += 8;
  assert.throws(() => validateReference(reference, runtime), /三维采样/);
});

test('runtime extraction fails on missing start, samples and dangling edges', () => {
  for (const mutate of [
    r => { r.firstSection = 100; }, r => { r.sections[1].frames = []; },
    r => { r.sections[1].outgoing[0].section = 100; },
    r => { r.sections[4].outgoing = [{ ...r.sections[1].outgoing[0], section: 100 }]; },
    r => { r.sections[1].frames[0].position.x = Infinity; },
    r => { r.sections[1].outgoing[0].gate.normal = { x: 0, y: 0, z: 0 }; },
  ]) {
    const runtime = fixture();
    mutate(runtime);
    assert.throws(() => createRuntimeReference(runtime, {}));
  }
});
