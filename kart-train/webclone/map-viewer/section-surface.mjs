// Display geometry only. Never alter collision triangles or the read-only 2D partition.
import { sectionGateLayout } from './section-route.mjs';
import { connectedSurfacePatches } from './section-contact.mjs';
import { WALL_BAND, createWallProjector, clipWallSegment } from './section-walls.mjs';
import { findInterruptedCandidates } from './section-alternates.mjs';
const EPS = 1e-7;
const vec = p => Array.isArray(p) ? p : [p.x, p.y, p.z];
const dot = (a, b) => a.reduce((sum, value, k) => sum + value * b[k], 0);
const minus = (a, b) => a.map((v, k) => v - b[k]);
const centroid = points => [0, 1, 2].map(k => points.reduce((sum, p) => sum + p[k], 0) / points.length);

export function surfaceArea(polygon) {
  let area = 0;
  const a=polygon[0];
  for (let i = 1; i + 1 < polygon.length; i++) {
    const b=polygon[i],c=polygon[i+1];
    const ux=b[0]-a[0],uy=b[1]-a[1],uz=b[2]-a[2],vx=c[0]-a[0],vy=c[1]-a[1],vz=c[2]-a[2];
    area += Math.hypot(uy*vz-uz*vy,uz*vx-ux*vz,ux*vy-uy*vx)/2;
  }
  return area;
}

// A plane [nx, ny, nz, d] retains dot(n, point) >= d, interpolating on the source face.
export function clipSurfacePolygon(polygon, plane, minArea = EPS) {
  const result = [];
  for (let i = 0; i < polygon.length; i++) {
    const a = polygon[i], b = polygon[(i + 1) % polygon.length];
    const da = plane[0]*a[0]+plane[1]*a[1]+plane[2]*a[2]-plane[3];
    const db = plane[0]*b[0]+plane[1]*b[1]+plane[2]*b[2]-plane[3];
    if (da >= -EPS) result.push(a);
    if ((da < -EPS && db > EPS) || (da > EPS && db < -EPS)) {
      const t = da / (da - db);
      result.push(a.map((v, k) => v + (b[k] - v) * t));
    }
  }
  return result.length >= 3 && surfaceArea(result) > minArea ? result : [];
}

function intersect(polygon, planes, minArea = EPS) {
  for (const plane of planes) {
    polygon = clipSurfacePolygon(polygon, plane, minArea);
    if (!polygon.length) break;
  }
  return polygon;
}

// Partition the exterior of a convex cell. Used to union overlapping route corridors
// without drawing a face twice (which would create darker selection bands).
function subtractCell(polygon, planes, minArea = EPS) {
  if (!intersect(polygon, planes, minArea).length) return [polygon];
  const outside = [];
  for (const plane of planes) {
    const part = clipSurfacePolygon(polygon, plane.map(v => -v), minArea);
    if (part.length) outside.push(part);
    polygon = clipSurfacePolygon(polygon, plane, minArea);
    if (!polygon.length) break;
  }
  return outside;
}

function gatePlane(gate, sign) {
  return [...gate.normal.map(n => n * sign), dot(gate.normal, centroid(gate.points)) * sign];
}

function gateContactWidth(polygon, gate) {
  const band = gatePlane(gate, 1), opposite = gatePlane(gate, -1);
  band[3] -= .05;
  opposite[3] -= .05;
  const bounds = [0, 1, 2].flatMap(k => {
    const n = [0, 0, 0]; n[k] = 1;
    return [[...n, Math.min(...gate.points.map(p => p[k])) - .05],
      [...n.map(v => -v), -Math.max(...gate.points.map(p => p[k])) - .05]];
  });
  const contact = intersect(polygon, [band, opposite, ...bounds]);
  return Math.max(0, ...contact.flatMap(a => contact.map(b => Math.hypot(a[0] - b[0], a[2] - b[2]))));
}

function surfaceGuide(frames, entries, exits) {
  // Same conservative tail estimate as the read-only 2D surface_guide: native
  // samples can end long before a real, level exit (village_R01 S027/S034/S037).
  // This guide only bounds display geometry; never change native route samples.
  if (frames.length < 2 || entries.length !== 1 || exits.length !== 1) return frames;
  const tail = frames.at(-1), first = frames[0], points = exits[0].points;
  const center = [0, 2].map(k => (Math.min(...points.map(p => p[k])) + Math.max(...points.map(p => p[k]))) / 2);
  const gap = Math.hypot(center[0] - tail[0], center[1] - tail[2]);
  const sampledLength = frames.slice(1).reduce((length, p, i) => length + Math.hypot(...minus(p, frames[i])), 0);
  if (gap < 12 || gap <= sampledLength) return frames;
  const entranceOffset = first[1] - Math.min(...entries[0].points.map(p => p[1]));
  if (Math.abs(Math.min(...points.map(p => p[1])) + entranceOffset - tail[1]) > 2) return frames;
  const dx = tail[0] - first[0], dz = tail[2] - first[2], length = Math.hypot(dx, dz);
  if (length < .1 || (dx * (center[0] - tail[0]) + dz * (center[1] - tail[2])) / (length * gap) < .85)
    return frames;
  return [...frames, [center[0], tail[1], center[1]]];
}

function corridorCells(frames, radius, heightRadius = 4) {
  const cells = [];
  for (let i = 1; i < frames.length; i++) {
    const a = frames[i - 1], b = frames[i];
    const length = Math.hypot(b[0] - a[0], b[2] - a[2]);
    if (length < 1e-4) continue; // Native frames repeat at joins.
    const forward = [(b[0] - a[0]) / length, 0, (b[2] - a[2]) / length];
    const side = [-forward[2], 0, forward[0]];
    const grade = (b[1] - a[1]) / length;
    const height = [-grade * forward[0], 1, -grade * forward[2]];
    // A conservative local envelope admits banked/curved road edges. Actual mesh
    // boundaries and gates determine the highlight, not whole-face owner guesses.
    cells.push([
      [...forward, dot(forward, a) - radius],
      [...forward.map(n => -n), -dot(forward, b) - radius],
      [...side, dot(side, a) - radius],
      [...side.map(n => -n), -dot(side, a) - radius],
      [...height, dot(height, a) - heightRadius],
      [...height.map(n => -n), -dot(height, a) - heightRadius],
    ]);
  }
  return cells;
}

export function buildSectionSurface(segment, triangles, runtimeSection, routeContext) {
  const { frames, entries, exits, finishTail } = sectionGateLayout(segment, runtimeSection, routeContext);
  // Terminal remnants have no traversable interval. At a split/merge, entering
  // or leaving by ANY native gate is valid; do not intersect alternative gates.
  if (!entries.length || !exits.length)
    return { patches: [], points: [], sourceTriangleCount: 0, area: 0, guideExtended: false, endpointCapped: false };
  const gates = finishTail ? entries : [...entries, ...exits];
  const radius = Math.max(...gates.map(g => Math.max(...g.points.flatMap(a => g.points.map(b =>
    Math.hypot(a[0] - b[0], a[2] - b[2])))) / 2)) + 1;
  let gateRegions;
  if (finishTail) {
    // The finish run-off has no local exit gate. Bound its display at the last
    // native sample; never fabricate an uphill connection to the pre-start gate.
    const tail = frames.at(-1);
    const before = frames.findLast(p => Math.hypot(p[0] - tail[0], p[2] - tail[2]) > EPS);
    if (!before) return { patches: [], points: [], sourceTriangleCount: 0, area: 0,
      guideExtended: false, endpointCapped: true };
    const forward = minus(tail, before);
    forward[1] = 0;
    const length = Math.hypot(...forward);
    const normal = forward.map(n => -n / length);
    gateRegions = [[gatePlane(entries[0], 1), [...normal, dot(normal, tail)]]];
  } else gateRegions = entries.flatMap(entry => exits.map(exit =>
    [gatePlane(entry, 1), gatePlane(exit, -1)]));
  const guide = finishTail ? frames : surfaceGuide(frames, entries, exits);
  const centerCells = corridorCells(guide, 0.25);
  const localPoints = [...guide, ...gates.flatMap(g => g.points)];
  const low = [0, 1, 2].map(k => Math.min(...localPoints.map(p => p[k])) - (k === 1 ? 4 : radius));
  const high = [0, 1, 2].map(k => Math.max(...localPoints.map(p => p[k])) + (k === 1 ? 4 : radius));
  const collect = () => {
    const envelope = [[1, 0, 0, low[0]], [-1, 0, 0, -high[0]],
      [0, 1, 0, low[1]], [0, -1, 0, -high[1]], [0, 0, 1, low[2]], [0, 0, -1, -high[2]]];
    // The guide seeds a contact flood, rather than restricting every road to
    // a constant-width band. Keep terminal run-off in its prior corridor.
    const regions = finishTail
      ? gateRegions.flatMap(gates => corridorCells(guide, radius).map(cell => [...gates, ...cell]))
      : gateRegions.map(gates => [...gates, ...envelope]);
    const candidates = [], seeds = new Set();
    triangles.forEach((triangle, triangleIndex) => {
      // Reject road undersides and native rail-reset trigger planes.
      if (triangle.normal.y <= 0.5) return;
      if (triangle.roadDescriptor?.road.attributes.some(a => a.name === 'surface' && a.value === '리셋')) return;
      const source = [triangle.a, triangle.b, triangle.c].map(vec);
      if ([0, 1, 2].some(k => Math.min(...source.map(p => p[k])) > high[k] ||
          Math.max(...source.map(p => p[k])) < low[k])) return;
      const previous = [];
      for (const cell of regions) {
        const clipped = intersect(source, cell);
        if (!clipped.length) continue;
        let fragments = [clipped];
        for (const prior of previous) fragments = fragments.flatMap(p => subtractCell(p, prior));
        previous.push(cell);
        for (const polygon of fragments) {
          if (surfaceArea(polygon) > EPS) {
            if (centerCells.some(cell => intersect(polygon, cell).length)) seeds.add(candidates.length);
            candidates.push({ triangleIndex, vertices3d: polygon });
          }
        }
      }
    });
    return connectedSurfacePatches(candidates, seeds);
  };
  let connected = collect(), envelopeExpansions = 0, envelopeSearchSkipped = null;
  // Gates bound route progress, not road width. A plaza can be much wider than
  // either gate. Grow only where the seeded component hits an artificial XZ
  // bound; disconnected scenery cannot trigger growth. Keep the height band,
  // finite budgets and terminal treatment unchanged.
  const touchedBounds = result => [0, 2].flatMap(k => [
    ...(result.patches.some(p => p.vertices3d.some(v => Math.abs(v[k]-low[k]) < 1e-5)) ? [[k,-1]] : []),
    ...(result.patches.some(p => p.vertices3d.some(v => Math.abs(v[k]-high[k]) < 1e-5)) ? [[k,1]] : []),
  ]);
  const chord = minus(guide.at(-1), guide[0]); chord[1] = 0;
  const chordLength = Math.hypot(...chord);
  const guideLength = guide.slice(1).reduce((n,p,i) => n + Math.hypot(p[0]-guide[i][0],p[2]-guide[i][2]),0);
  // On a bend, the unbounded gate wedge may also contain a neighbouring road.
  // Expand only a near-straight, consistently facing portal interval; unknown
  // bends/splits retain the prior estimate and explicitly report incompleteness.
  const canExpand = entries.length === 1 && exits.length === 1 && chordLength > EPS &&
    chordLength >= guideLength * .95 && [...entries,...exits].every(g =>
      dot(g.normal,chord) / (Math.hypot(g.normal[0],g.normal[2]) * chordLength) >= .95);
  if (!finishTail && !connected.skipped && !canExpand && touchedBounds(connected).length)
    envelopeSearchSkipped = 'SURFACE_ENVELOPE_AMBIGUOUS';
  if (!finishTail && !connected.skipped && canExpand) {
    for (; envelopeExpansions < 4; envelopeExpansions++) {
      const touched = touchedBounds(connected);
      if (!touched.length) break;
      const step = Math.min(256, Math.max(8, radius) * 2 ** envelopeExpansions);
      for (const [k,sign] of touched) { if (sign < 0) low[k] -= step; else high[k] += step; }
      const expanded = collect();
      if (expanded.skipped || expanded.patches.length > 10000) {
        envelopeSearchSkipped = expanded.skipped ?? 'SURFACE_ENVELOPE_BUDGET';
        break; // Preserve the last successful estimate on budget exhaustion.
      }
      connected = expanded;
    }
    if (!envelopeSearchSkipped && touchedBounds(connected).length)
      envelopeSearchSkipped = 'SURFACE_ENVELOPE_BUDGET';
  }
  // Some legitimate side roads are already separate at the entry gate and only
  // rejoin after the exit. Keep a disconnected island only when actual collision
  // polygons cross BOTH finite gates, never merely their infinite planes.
  const alternatives = finishTail ? [] : connected.islands.filter(island =>
    entries.some(gate => island.some(p => gateContactWidth(p.vertices3d, gate) >= 3)) &&
    exits.some(gate => island.some(p => gateContactWidth(p.vertices3d, gate) >= 3)));
  const interrupted = finishTail || connected.skipped ? { routes:[],skipped:null }
    : findInterruptedCandidates(connected.islands, entries, exits, { clip:clipSurfacePolygon,portalWidth:gateContactWidth });
  const candidateIslands = new Set(alternatives);
  for (const route of interrupted.routes) for (const index of route.islandIndices) candidateIslands.add(connected.islands[index]);
  const candidatePatches = [...candidateIslands].flat();
  const patches = connected.patches;
  const points = [], sources = new Set();
  let area = 0;
  for (const patch of patches) {
    sources.add(patch.triangleIndex);
    const polygon = patch.vertices3d;
    area += surfaceArea(polygon);
    for (let i = 1; i + 1 < polygon.length; i++) points.push(polygon[0], polygon[i], polygon[i + 1]);
  }
  return { patches, points, sourceTriangleCount: sources.size, area,
    guideExtended: guide !== frames, endpointCapped: finishTail,
    skipped: connected.skipped, contactPairs: connected.testedPairs,
    envelopeExpansions, envelopeSearchSkipped,
    alternateIslands: alternatives.length + interrupted.routes.length,
    candidateRoutes: interrupted.routes, candidateSearchSkipped: interrupted.skipped,
    candidatePatches,
    alternateSourceTriangles: [...new Set(candidatePatches.map(p => p.triangleIndex))] };
}

// Refine an existing display estimate; walls can only remove coverage, never
// promote an unconfirmed island or modify source collision/route geometry.
export function constrainSurfaceByWalls(surface, segment, wallIndex, runtimeSection, routeContext,
  { maxTests = 100000, maxFragments = 12000 } = {}) {
  const beforeArea = surface.area, wallSegments = new Map(), used = new Set();
  const unchanged = { ...surface, beforeWallArea: beforeArea, wallRemovedArea: 0,
    wallFacesUsed: [], wallSegments: [], wallConstraintSkipped: null };
  if (!surface.patches.length || surface.skipped) return unchanged;
  const low = [0,1,2].map(k => Math.min(...surface.points.map(p => p[k])) - .08);
  const high = [0,1,2].map(k => Math.max(...surface.points.map(p => p[k])) + (k === 1 ? WALL_BAND.maxHeight+.08 : .08));
  const walls = wallIndex.query(low, high);
  if (!walls.length) return unchanged;
  const { frames, entries, exits, finishTail } = sectionGateLayout(segment, runtimeSection, routeContext);
  const guide = finishTail ? frames : surfaceGuide(frames, entries, exits);
  // The broad display search tolerates banking/stacked geometry. Its entire
  // ±4 m height band must not seed isolated roofs or props in wall mode.
  const seedCells = corridorCells(guide, .25, .35), candidates = [], seeds = new Set();
  const projectionCache = new Map();
  let tests = 0;
  for (const patch of surface.patches) {
    let fragments = [patch.vertices3d];
    const projector = createWallProjector(patch.vertices3d);
    if (!projector) continue;
    let cells = projectionCache.get(projector.key);
    if (!cells) { cells = new Map(); projectionCache.set(projector.key,cells); }
    // A large section envelope can include hundreds of distant walls. Only
    // nearby walls can intersect this face; keep numerical strip padding and
    // the near-ground slice's height margin when doing the broad-phase query.
    const patchLow = [0,1,2].map(k => Math.min(...patch.vertices3d.map(p => p[k])) - .08);
    const patchHigh = [0,1,2].map(k => Math.max(...patch.vertices3d.map(p => p[k])) + (k === 1 ? WALL_BAND.maxHeight+.08 : .08));
    const localWalls = wallIndex.query(patchLow,patchHigh);
    for (const wall of localWalls) {
      if (++tests > maxTests) return { ...unchanged, wallConstraintSkipped: 'WALL_CLIP_BUDGET' };
      // The wall slice depends on this road's actual sloped plane, not a global
      // XZ projection. All fragments of one source face retain that plane.
      if (!cells.has(wall.collisionIndex)) cells.set(wall.collisionIndex,projector.project(wall));
      const cell = cells.get(wall.collisionIndex);
      if (!cell) continue;
      let touched = false;
      const next = [];
      for (const fragment of fragments) {
        if (++tests > maxTests) return { ...unchanged, wallConstraintSkipped: 'WALL_CLIP_BUDGET' };
        // Do not use the display-area cutoff to decide whether a wall cuts a
        // seam. A micrometre-wide gate sliver can have a tiny wall intersection
        // yet still reconnect two large floor regions if left uncut.
        const outside = subtractCell(fragment,cell.planes,1e-12);
        if (outside.length!==1||outside[0]!==fragment) touched=true;
        next.push(...outside);
      }
      fragments = next;
      if (fragments.length + candidates.length > maxFragments)
        return { ...unchanged, wallConstraintSkipped: 'WALL_FRAGMENT_BUDGET' };
      if (touched) {
        used.add(wall.collisionIndex);
        for (const endpoints of cell.segments) {
          const key = `${wall.collisionIndex}:${endpoints.flat().map(n => n.toFixed(3)).join(',')}`;
          if (!wallSegments.has(key)) wallSegments.set(key,{endpoints,sources:new Set()});
          wallSegments.get(key).sources.add(patch.triangleIndex);
        }
      }
      if (!fragments.length) break;
    }
    for (const polygon of fragments) {
      if (seedCells.some(cell => intersect(polygon, cell).length)) seeds.add(candidates.length);
      candidates.push({ ...patch, vertices3d: polygon });
    }
  }
  if (!used.size) return unchanged;
  // In wall mode a point contact or thin wall-cap/gate remnant must not become
  // a transit route to a neighbouring floor. Retain attached narrow fragments
  // as leaves. This declared support heuristic is NOT a car clearance test.
  const supportWidth = .25;
  const connected = connectedSurfacePatches(candidates, seeds, 250000,
    { minContactSpan: .05, minPatchWidth: supportWidth });
  if (connected.skipped) return { ...unchanged, wallConstraintSkipped: connected.skipped };
  if (!connected.patches.length && surface.patches.length)
    return { ...unchanged, wallConstraintSkipped: 'WALL_SEED_UNRESOLVED' };
  const patches = connected.patches, points = [], sources = new Set();
  let area = 0;
  for (const patch of patches) {
    sources.add(patch.triangleIndex); area += surfaceArea(patch.vertices3d);
    for (let i = 1; i + 1 < patch.vertices3d.length; i++) points.push(patch.vertices3d[0], patch.vertices3d[i], patch.vertices3d[i+1]);
  }
  const bySource=new Map(),visibleSegments=new Map();
  for (const patch of patches) {
    if (!bySource.has(patch.triangleIndex)) bySource.set(patch.triangleIndex,[]);
    bySource.get(patch.triangleIndex).push(patch);
  }
  for (const {endpoints,sources} of wallSegments.values()) for (const source of sources)
    for (const patch of bySource.get(source) ?? []) {
      const clipped=clipWallSegment(endpoints,patch.vertices3d);
      if (clipped) visibleSegments.set(clipped.flat().map(n=>n.toFixed(3)).join(','),clipped);
    }
  return { ...surface, patches, points, area, sourceTriangleCount: sources.size,
    beforeWallArea: beforeArea, wallRemovedArea: Math.max(0, beforeArea-area),
    wallFacesUsed: [...used], wallSegments: [...visibleSegments.values()], wallConstraintSkipped: null,
    wallSupportWidth: supportWidth, wallNarrowConnections: connected.narrowConnections,
    wallHeightBand: [WALL_BAND.minHeight,WALL_BAND.maxHeight] };
}
