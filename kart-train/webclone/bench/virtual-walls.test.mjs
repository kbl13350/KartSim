import assert from "node:assert/strict";
import {
  applyVirtualWalls, normalizeWallDocument, virtualMapBase, virtualMapId,
  wallCollisionTriangles, wallFromPoints, wallLength, wallMeshTriangles,
} from "./virtual-walls.mjs";

const wall = wallFromPoints([10, 2, -4], [10, 2, 6], { height: 1.5, thickness: 0.2, id: "w1" });
assert.equal(wallLength(wall), 10);
assert.equal(wall.height, 1.5);
assert.equal(wall.thickness, 0.2);

const triangles = wallMeshTriangles(wall);
assert.equal(triangles.length, 12);
const edges = new Map();
for (const triangle of triangles) {
  for (const [p, q] of [[triangle.a, triangle.b], [triangle.b, triangle.c], [triangle.c, triangle.a]]) {
    const key = [p.map(v => v.toFixed(5)).join(","), q.map(v => v.toFixed(5)).join(",")].sort().join("|");
    edges.set(key, (edges.get(key) ?? 0) + 1);
  }
  const ab = triangle.b.map((v, i) => v - triangle.a[i]);
  const ac = triangle.c.map((v, i) => v - triangle.a[i]);
  const normal = [
    ab[1] * ac[2] - ab[2] * ac[1],
    ab[2] * ac[0] - ab[0] * ac[2],
    ab[0] * ac[1] - ab[1] * ac[0],
  ];
  const length = Math.hypot(...normal);
  assert.ok(length > 1e-9);
  for (let i = 0; i < 3; i++) assert.ok(Math.abs(normal[i] / length - triangle.normal[i]) < 1e-12);
}
// A closed box has exactly two triangles on every edge.
assert.equal([...edges.values()].every(count => count === 2), true);

const rows = wallCollisionTriangles(wall);
assert.equal(rows.length, 12);
assert.equal(rows[0].roadDescriptor.road.text, "");
assert.deepEqual(rows[0].roadDescriptor.road.attributes, []);
assert.deepEqual(rows[0].auxiliaryDirection, { x: 0, y: 1, z: 0 });

const document = normalizeWallDocument({ track: "village_I04", name: "shortcut", walls: [wall] });
assert.equal(document.version, 1);
assert.equal(document.track, "village_I04");
assert.equal(document.walls.length, 1);
const road = { collisionTriangles: [{ a: {}, b: {}, c: {} }] };
const applied = applyVirtualWalls(road, document);
assert.equal(applied.added, 12);
assert.equal(road.collisionTriangles.length, 13);

assert.equal(virtualMapId("village_I04", "short cut"), "village_I04-vw-short-cut");
assert.match(virtualMapId("village_I04", "近道"), /^village_I04-vw-w[0-9a-z]+$/);
assert.deepEqual(virtualMapBase("village_I04-vw-short-cut"), { track: "village_I04", slug: "short-cut" });
assert.equal(virtualMapBase("village_I04"), null);
assert.throws(() => wallFromPoints([0, 0, 0], [0, 0, 0]), /太短/);
assert.throws(() => normalizeWallDocument({ track: "village_I04", walls: [{ a: [0, 0, 0], b: [1, 0, 0], height: 99 }] }), /墙高/);
assert.throws(() => normalizeWallDocument({ track: "village_I04", walls: [] }, { track: "mine_R01" }), /不是/);

console.log("PASS virtual walls: closed 12-triangle boxes, ids and document merge");
