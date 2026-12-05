// Local collision-surface connectivity. Model meshes need not share vertices:
// T junctions and overlapping road strips are common at unlabelled shortcuts.
const XY_EPS = 0.025;
const HEIGHT_EPS = 0.2;
const cross2 = (a, b) => a[0] * b[1] - a[1] * b[0];
const xz = p => [p[0], p[2]];
const sub = (a, b) => a.map((v, i) => v - b[i]);

function describe(patch) {
  const points = patch.vertices3d, a = points[0];
  let plane;
  for (let i = 1; i + 1 < points.length; i++) {
    const u = sub(points[i], a), v = sub(points[i + 1], a);
    const ny = u[2] * v[0] - u[0] * v[2];
    if (Math.abs(ny) < 1e-9) continue;
    const nx = u[1] * v[2] - u[2] * v[1];
    const nz = u[0] * v[1] - u[1] * v[0];
    plane = [-nx / ny, -nz / ny, a[1] + (nx * a[0] + nz * a[2]) / ny];
    break;
  }
  return { points: points.map(xz), plane,
    min: [0, 1, 2].map(k => Math.min(...points.map(p => p[k]))),
    max: [0, 1, 2].map(k => Math.max(...points.map(p => p[k]))) };
}

function inside(p, polygon) {
  let contained = false;
  for (let i = 0; i < polygon.length; i++) {
    const a = polygon[i], b = polygon[(i + 1) % polygon.length];
    const edge = sub(b, a), delta = sub(p, a), length2 = edge[0] ** 2 + edge[1] ** 2;
    const t = length2 ? Math.max(0, Math.min(1, (delta[0] * edge[0] + delta[1] * edge[1]) / length2)) : 0;
    // Measure tolerance against finite edges, not expanded half-planes. At a
    // clipping sliver's sharp tip those half-planes can extend far past a wall.
    if ((delta[0] - t * edge[0]) ** 2 + (delta[1] - t * edge[1]) ** 2 <= XY_EPS ** 2) return true;
    if ((a[1] > p[1]) !== (b[1] > p[1]) &&
        p[0] < a[0] + (p[1] - a[1]) * edge[0] / edge[1]) contained = !contained;
  }
  return contained;
}

function polygonWidth(points) {
  // For these convex clipped faces the minimum projection span occurs at an
  // edge normal. Area/longest-edge alone is not a width test for quadrilaterals.
  let width = Infinity;
  for (let i = 0; i < points.length; i++) {
    const a = points[i], edge = sub(points[(i+1)%points.length],a), length = Math.hypot(...edge);
    if (length < 1e-9) continue;
    const projection = points.map(p => cross2(edge,sub(p,a))/length);
    width = Math.min(width,Math.max(...projection)-Math.min(...projection));
  }
  return Number.isFinite(width) ? width : 0;
}

function contact(a, b, minContactSpan = 0) {
  if (!a.plane || !b.plane) return false;
  if ([0, 2].some(k => a.min[k] > b.max[k] + XY_EPS || b.min[k] > a.max[k] + XY_EPS) ||
      a.min[1] > b.max[1] + HEIGHT_EPS || b.min[1] > a.max[1] + HEIGHT_EPS) return false;
  const sameHeight = p => Math.abs((a.plane[0] - b.plane[0]) * p[0] +
    (a.plane[1] - b.plane[1]) * p[1] + a.plane[2] - b.plane[2]) <= HEIGHT_EPS;
  const witnesses = [];
  const enoughContact = p => {
    if (!sameHeight(p)) return false;
    if (minContactSpan <= 0) return true;
    if (witnesses.some(q => Math.hypot(p[0]-q[0],p[1]-q[1]) >= minContactSpan)) return true;
    witnesses.push(p);
    return false;
  };
  for (const p of a.points) if (inside(p, b.points) && enoughContact(p)) return true;
  for (const p of b.points) if (inside(p, a.points) && enoughContact(p)) return true;
  // Crossing strips can overlap without either polygon containing a vertex.
  for (let i = 0; i < a.points.length; i++) for (let j = 0; j < b.points.length; j++) {
    const p = a.points[i], q = b.points[j];
    const r = sub(a.points[(i + 1) % a.points.length], p);
    const s = sub(b.points[(j + 1) % b.points.length], q);
    const d = cross2(r, s);
    if (Math.abs(d) < 1e-10) continue;
    const t = cross2(sub(q, p), s) / d, u = cross2(sub(q, p), r) / d;
    if (t >= 0 && t <= 1 && u >= 0 && u <= 1 && enoughContact([p[0] + t * r[0], p[1] + t * r[1]])) return true;
  }
  return false;
}

export function connectedSurfacePatches(patches, seedIndices, maxPairs = 250000,
  { minContactSpan = 0, minPatchWidth = 0 } = {}) {
  const shapes = patches.map(describe), parents = patches.map((_, i) => i);
  const supported = shapes.map(shape => minPatchWidth <= 0 || polygonWidth(shape.points) >= minPatchWidth);
  const fringeEdges = [];
  const root = i => {
    while (parents[i] !== i) { parents[i] = parents[parents[i]]; i = parents[i]; }
    return i;
  };
  const order = shapes.map((_, i) => i).sort((a, b) => shapes[a].min[0] - shapes[b].min[0]);
  let pairs = 0;
  for (let a = 0; a < order.length; a++) for (let b = a + 1; b < order.length; b++) {
    const i = order[a], j = order[b];
    if (shapes[j].min[0] > shapes[i].max[0] + XY_EPS) break;
    // Count actual narrow-phase candidates, not every X-overlapping fragment.
    // Long diagonal roads can have thousands of disjoint wall-cut pieces in
    // the same X span. Reject their Z/height bounds before spending the budget.
    if (shapes[i].min[2] > shapes[j].max[2] + XY_EPS || shapes[j].min[2] > shapes[i].max[2] + XY_EPS ||
        shapes[i].min[1] > shapes[j].max[1] + HEIGHT_EPS || shapes[j].min[1] > shapes[i].max[1] + HEIGHT_EPS) continue;
    if (++pairs > maxPairs) return { patches: [], islands: [], skipped: 'SURFACE_CONTACT_BUDGET', testedPairs: pairs };
    if (root(i) !== root(j) && contact(shapes[i], shapes[j], minContactSpan)) {
      if (supported[i] && supported[j]) parents[root(i)] = root(j);
      else fringeEdges.push([i,j]);
    }
  }
  const seeds = new Set([...seedIndices].map(root));
  const kept = new Set(patches.flatMap((_,i) => seeds.has(root(i)) ? [i] : []));
  // Narrow fragments remain visible when attached directly to a seeded broad
  // face, but never act as transit nodes. Do not recursively grow these leaves:
  // a chain of thin caps/seams is still insufficient support for a route.
  for (const [i,j] of fringeEdges) {
    if (supported[i] && seeds.has(root(i))) kept.add(j);
    if (supported[j] && seeds.has(root(j))) kept.add(i);
  }
  const narrowConnections = new Set();
  for (const [i,j] of fringeEdges) if (kept.has(i) !== kept.has(j)) {
    if (!supported[i]) narrowConnections.add(i);
    if (!supported[j]) narrowConnections.add(j);
  }
  const islands = new Map();
  patches.forEach((patch, i) => {
    const component = root(i);
    if (kept.has(i)) return;
    if (!islands.has(component)) islands.set(component, []);
    islands.get(component).push(patch);
  });
  return { patches: patches.filter((_, i) => kept.has(i)), islands: [...islands.values()],
    skipped: null, testedPairs: pairs, narrowConnections: narrowConnections.size };
}
