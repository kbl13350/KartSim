import test from 'node:test';
import assert from 'node:assert/strict';
import { analyzeRouteTopology, sectionGateLayout, sectionDisplaySamples } from './section-route.mjs';

const edge = (section, final = false) => ({ section, gate: { name: `gate-${section}`, final } });

test('identify the finish and stop post-finish traversal at the actual first section', () => {
  // No track/section names or array ordering assumptions; cover both branch tails.
  const sections = [
    { outgoing: [edge(1, true)] }, { outgoing: [edge(2), edge(3)] },
    { outgoing: [edge(4)] }, { outgoing: [edge(4)] },
    { outgoing: [edge(0)] },
  ];
  const result = analyzeRouteTopology(sections, 4);
  assert.deepEqual(result.finalEdges, [{ from: 0, to: 1, name: 'gate-1' }]);
  assert.deepEqual([...result.afterFinal].sort(), [1, 2, 3]);
  assert.ok(!result.afterFinal.has(0) && !result.afterFinal.has(4));
});

test('an ordinary lap has no inferred finish run-off or teleport', () => {
  const result = analyzeRouteTopology([
    { outgoing: [edge(1)] }, { outgoing: [edge(0)] },
  ], 0);
  assert.equal(result.finalEdges.length, 0);
  assert.equal(result.afterFinal.size, 0);
});

test('finish on the start gate does not label an entire closed lap as post-finish', () => {
  const result = analyzeRouteTopology([
    { outgoing: [edge(1)] }, { outgoing: [edge(0, true)] },
  ], 0);
  assert.equal(result.afterFinal.size, 0);
});

test('height mismatch alone never asserts a finish tail or teleport', () => {
  const gate = y => ({ gate: { normal: [0, 0, 1], final: false,
    triangles3d: [[-2, y, 0], [2, y, 0], [2, y + 10, 0],
      [-2, y, 0], [2, y + 10, 0], [-2, y + 10, 0]] } });
  const segment = { frames3d: [[0, 1, 0], [0, 1, 20]],
    entryGates: [gate(0)], exitGates: [gate(160)] };
  let result = sectionGateLayout(segment);
  assert.equal(result.exits[0].remote, true);
  assert.equal(result.exits[0].heightGap, 159);
  assert.equal(result.finishTail, false);
  segment.entryGates[0].gate.final = true;
  result = sectionGateLayout(segment);
  assert.equal(result.finishTail, true);
});

test('keep disconnected terminal remnants out of the reachable racing graph', () => {
  const result = analyzeRouteTopology([
    { outgoing: [edge(1), edge(2)] }, { outgoing: [edge(3)] },
    { outgoing: [edge(3)] }, { outgoing: [edge(0)] },
    { outgoing: [] }, { outgoing: [edge(4)] },
  ], 0);
  assert.deepEqual([...result.reachable].sort(), [0, 1, 2, 3]);
});

test('a remote link several sections after the final uses proven graph context', () => {
  const sections = [
    { outgoing: [edge(1, true)] }, { outgoing: [edge(2)] },
    { outgoing: [edge(3)] }, { outgoing: [edge(0)] },
  ];
  const roles = analyzeRouteTopology(sections, 0);
  const gate = y => ({ gate: { normal: [0, 0, 1], final: false,
    triangles3d: [[-2, y, 0], [2, y, 0], [2, y + 10, 0],
      [-2, y, 0], [2, y + 10, 0], [-2, y + 10, 0]] } });
  const segment = { frames3d: [[0, 1, 0], [0, 1, 20]],
    entryGates: [gate(0)], exitGates: [gate(160)] };
  assert.equal(sectionGateLayout(segment).finishTail, false);
  assert.equal(sectionGateLayout(segment, undefined, { afterFinal: roles.afterFinal.has(2) }).finishTail, true);
  assert.equal(sectionGateLayout(segment, undefined, { afterFinal: roles.afterFinal.has(0) }).finishTail, false);
  const branched = { ...segment, exitGates: [gate(160), gate(0)] };
  assert.equal(sectionGateLayout(branched, undefined, { afterFinal: true }).finishTail, false);
  const remoteEntry = { ...segment, entryGates: [gate(160)] };
  assert.equal(sectionGateLayout(remoteEntry, undefined, { afterFinal: true }).finishTail, false);
});

test('quarantine a far sample tail while preserving native data and reporting its first jump', () => {
  const portal = x => ({ points: [[x, -1, -10], [x, 15, 10]] });
  const frames = [[0, 0, 0], [15, 0, 0], [30, 0, 0], [510, 0, -354], [600, -100, -80]];
  const before = JSON.stringify(frames);
  const result = sectionDisplaySamples(frames, [portal(0)], [portal(40)]);
  assert.deepEqual(result.frames, frames.slice(0, 3));
  assert.equal(result.sampleBreak.code, 'REMOTE_SAMPLE_JUMP');
  assert.equal(result.sampleBreak.omitted, 2);
  assert.ok(result.sampleBreak.distance > 590);
  assert.equal(JSON.stringify(frames), before);
});

test('keep real sparse long straights, dense distant hairpins and unknown branches intact', () => {
  const portal = x => ({ points: [[x, -1, -10], [x, 15, 10]] });
  const straight = [[0, 0, 0], [500, 0, 0], [1000, 0, 0]];
  assert.equal(sectionDisplaySamples(straight, [portal(0)], [portal(1000)]).sampleBreak, null);
  const loop = Array.from({ length: 101 }, (_, i) => [i * 10, 0, Math.sin(i / 100 * Math.PI) * 500]);
  assert.equal(sectionDisplaySamples(loop, [portal(0)], [portal(40)]).sampleBreak, null);
  assert.equal(sectionDisplaySamples(straight, [portal(0)], [portal(40), portal(50)]).sampleBreak, null);
});
