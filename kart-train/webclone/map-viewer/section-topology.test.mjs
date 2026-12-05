import test from 'node:test';
import assert from 'node:assert/strict';
import { layoutSectionTopology } from './section-topology.mjs';

function fixture(connections, start = 0, unreachable = [], final = []) {
  const reference = { startSegment: `track:${start}`, segments: connections.map((targets, index) => ({
    id: `track:${index}`, sectionIds: [index],
    exitGates: targets.map((section, n) => ({ section, gate: { name: `${index}-${n}` } })),
  })), edges: connections.flatMap((targets, from) => targets.map((to, n) => ({
    from: `track:${from}`, to: `track:${to}`, gate: { name: `${from}-${n}`, final: final.includes(from) },
  }))) };
  const roles = { reachable: new Set(connections.map((_, i) => i).filter(i => !unreachable.includes(i))),
    afterFinal: new Set(final.flatMap(i => connections[i])) };
  return { reference, roles };
}

test('a closed lap retains the real closure without inventing a terminal section', () => {
  const { reference, roles } = fixture([[1], [2], [0]]);
  const graph = layoutSectionTopology(reference, roles);
  assert.equal(graph.edges.length, 3);
  assert.deepEqual(graph.edges.filter(edge => edge.back).map(edge => [edge.from, edge.to]), [['track:2', 'track:0']]);
  assert.deepEqual(graph.nodes.map(node => node.rank), [0, 1, 2]);
  assert.equal(graph.remnantTop, null);
});

test('unequal branch lengths retain separate lanes and rejoin at the actual merge', () => {
  // The short path reaches the merge first in DFS, but it must wait for the long path's rank.
  const { reference, roles } = fixture([[1, 2], [5], [3], [4], [5], [0]]);
  const graph = layoutSectionTopology(reference, roles), node = i => graph.nodes[i];
  assert.equal(node(5).rank, 4);
  assert.equal(node(1).lane, -.5);
  assert.equal(node(2).lane, .5);
  assert.equal(node(3).lane, .5);
  assert.equal(node(4).lane, .5);
  assert.equal(node(5).lane, 0);
  assert.equal(graph.edges.filter(edge => edge.back).length, 1);
  assert.equal(graph.edges.length, 7);
});

test('unreachable components remain below the main route, with their own original edges', () => {
  const { reference, roles } = fixture([[1], [0], [], [4], []], 0, [2, 3, 4]);
  const graph = layoutSectionTopology(reference, roles);
  assert.ok(graph.remnantTop > graph.nodes[1].y);
  for (const index of [2, 3, 4]) assert.ok(graph.nodes[index].y > graph.remnantTop);
  assert.equal(graph.nodes[2].incoming.length, 0);
  assert.equal(graph.nodes[2].outgoing.length, 0);
  assert.equal(graph.nodes[3].outgoing[0].to, 'track:4');
  assert.equal(graph.edges.length, 3);
});

test('rank by the actual start and adjacency instead of display number or input ordering', () => {
  const { reference, roles } = fixture([[2], [0], [1]], 1);
  reference.segments.reverse();
  const graph = layoutSectionTopology(reference, roles);
  const byId = new Map(graph.nodes.map(node => [node.id, node]));
  assert.equal(byId.get('track:1').rank, 0);
  assert.equal(byId.get('track:0').rank, 1);
  assert.equal(byId.get('track:2').rank, 2);
  assert.deepEqual(graph.edges.filter(edge => edge.back).map(edge => edge.to), ['track:1']);
});

test('keep self loops, parallel gate edges and explicit final semantics', () => {
  const { reference, roles } = fixture([[1, 1], [1, 0]], 0, [], [0]);
  const graph = layoutSectionTopology(reference, roles);
  assert.equal(graph.edges.length, 4);
  assert.equal(graph.edges.filter(edge => edge.final).length, 2);
  assert.equal(graph.nodes[1].afterFinal, true);
  assert.ok(graph.edges.find(edge => edge.from === 'track:1' && edge.to === 'track:1').back);
  assert.ok(graph.nodes.every(node => Number.isFinite(node.x) && Number.isFinite(node.y)));
  assert.ok(graph.edges.every(edge => !/NaN|undefined/.test(edge.path)));
});

test('reject edges without matching original gates rather than drawing guessed connections', () => {
  const { reference, roles } = fixture([[1], [0]]);
  reference.edges[0].to = 'track:404';
  assert.throws(() => layoutSectionTopology(reference, roles), /未知分段/);
  reference.edges[0].to = 'track:1';
  reference.edges[0].gate.name = 'stale';
  assert.throws(() => layoutSectionTopology(reference, roles), /原始出口不一致/);
});
