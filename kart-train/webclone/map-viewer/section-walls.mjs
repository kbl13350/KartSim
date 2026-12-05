// Static collision barriers only. Include sloped faces and low overhead faces:
// filtering only near-vertical normals leaves a path under overlapping banks.
// Rendered meshes are never evidence. Source geometry is never modified.
export const WALL_BAND = Object.freeze({ minHeight: .05, maxHeight: .7, halfWidth: .04 });
const vec = p => Array.isArray(p) ? [...p] : [p.x, p.y, p.z];
const bounds = points => ({ min: [0, 1, 2].map(k => Math.min(...points.map(p => p[k]))),
  max: [0, 1, 2].map(k => Math.max(...points.map(p => p[k]))) });

export function createWallIndex(triangles) {
  const walls = [], buckets = new Map(), oversized = [], tileSize=32;
  triangles.forEach((triangle, collisionIndex) => {
    if (!Number.isFinite(triangle.normal?.y)) return;
    if (triangle.roadDescriptor?.road?.attributes?.some(a => a.name === 'surface' && a.value === '리셋')) return;
    if (![triangle.a, triangle.b, triangle.c].every(Boolean)) return;
    const points = [triangle.a, triangle.b, triangle.c].map(vec);
    if (!points.flat().every(Number.isFinite)) return;
    const box = bounds(points);
    const names = [];
    for (let mesh = triangle.origin?.mesh; mesh; mesh = mesh.parent) if (mesh.node?.name) names.push(mesh.node.name);
    walls.push({ collisionIndex, points, ...box, source: names });
  });
  for (const wall of walls) {
    const x0=Math.floor(wall.min[0]/tileSize),x1=Math.floor(wall.max[0]/tileSize);
    const z0=Math.floor(wall.min[2]/tileSize),z1=Math.floor(wall.max[2]/tileSize);
    if (![x0,x1,z0,z1].every(Number.isSafeInteger)||(x1-x0+1)*(z1-z0+1)>256) { oversized.push(wall); continue; }
    for (let x=x0;x<=x1;x++) for (let z=z0;z<=z1;z++) {
      const key=`${x},${z}`;
      if (!buckets.has(key)) buckets.set(key,[]);
      buckets.get(key).push(wall);
    }
  }
  return {
    count: walls.length,
    query(min, max) {
      const x0=Math.floor(min[0]/tileSize),x1=Math.floor(max[0]/tileSize);
      const z0=Math.floor(min[2]/tileSize),z1=Math.floor(max[2]/tileSize);
      const candidates=new Set(oversized);
      if (![x0,x1,z0,z1].every(Number.isSafeInteger)||(x1-x0+1)*(z1-z0+1)>4096)
        for (const wall of walls) candidates.add(wall);
      else for (let x=x0;x<=x1;x++) for (let z=z0;z<=z1;z++)
        for (const wall of buckets.get(`${x},${z}`) ?? []) candidates.add(wall);
      // Preserve source ordering so clipping remains deterministic.
      return [...candidates].filter(w => w.min[0]<=max[0]&&w.max[0]>=min[0]&&
        w.min[1]<=max[1]&&w.max[1]>=min[1]&&w.min[2]<=max[2]&&w.max[2]>=min[2])
        .sort((a,b)=>a.collisionIndex-b.collisionIndex);
    },
    snapshot() { return structuredClone(walls); },
  };
}

// Display only obstacle edges next to retained road, not every distant wall
// that happened to cut the much larger original estimate. Geometry is unchanged.
export function clipWallSegment(endpoints, polygon, margin=.12) {
  const [a,b]=endpoints,origin=polygon[0];
  const area=polygon.reduce((sum,p,i)=>{
    const q=polygon[(i+1)%polygon.length];
    return sum+(p[0]-origin[0])*(q[2]-origin[2])-(q[0]-origin[0])*(p[2]-origin[2]);
  },0);
  if (Math.abs(area)<1e-10) return null;
  let low=0,high=1;
  for (let i=0;i<polygon.length;i++) {
    const p=polygon[i],q=polygon[(i+1)%polygon.length],dx=q[0]-p[0],dz=q[2]-p[2],length=Math.hypot(dx,dz);
    if (length<1e-9) continue;
    const nx=-dz/length*Math.sign(area),nz=dx/length*Math.sign(area);
    const da=nx*(a[0]-p[0])+nz*(a[2]-p[2])+margin,db=nx*(b[0]-p[0])+nz*(b[2]-p[2])+margin;
    if (da<0&&db<0) return null;
    if (da<0) low=Math.max(low,da/(da-db));
    if (db<0) high=Math.min(high,da/(da-db));
    if (low>high) return null;
  }
  const result=[low,high].map(t=>a.map((v,k)=>v+(b[k]-v)*t));
  return Math.hypot(result[0][0]-result[1][0],result[0][2]-result[1][2])>.05?result:null;
}

// Project the part of a real collision triangle inside a near-ground vertical
// band relative to the local supporting plane. A single horizontal slice can
// miss inclined lower faces and seams at different heights. Coplanar road faces,
// geometry below the road and overhead bridges above the band do not block it.
// The band is an explicit heuristic, not vehicle clearance or jump physics.
export function wallBarrierCell(wall, polygon,
  { minHeight = WALL_BAND.minHeight, maxHeight = WALL_BAND.maxHeight, halfWidth = WALL_BAND.halfWidth } = {}) {
  return createWallProjector(polygon,{minHeight,maxHeight,halfWidth})?.project(wall) ?? null;
}

// Compute the supporting plane once per floor patch, and let callers share
// exact-plane projections. Never round cache keys: tiny gate seams matter.
export function createWallProjector(polygon,
  { minHeight = WALL_BAND.minHeight, maxHeight = WALL_BAND.maxHeight, halfWidth = WALL_BAND.halfWidth } = {}) {
  const a = polygon[0];
  let normal;
  for (let i = 1; i + 1 < polygon.length; i++) {
    const u = polygon[i].map((n, k) => n - a[k]), v = polygon[i + 1].map((n, k) => n - a[k]);
    const n = [u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]];
    if (Math.abs(n[1]) > 1e-8) { normal = n; break; }
  }
  if (!normal) return null;
  const slopeX=-normal[0]/normal[1],slopeZ=-normal[2]/normal[1],intercept=a[1]-slopeX*a[0]-slopeZ*a[2];
  const roadHeight = p => slopeX*p[0]+slopeZ*p[2]+intercept;
  return { key:[slopeX,slopeZ,intercept,minHeight,maxHeight,halfWidth].join(','), project(wall) {
  const gaps=wall.points.map(p=>p[1]-roadHeight(p));
  if (Math.max(...gaps)<minHeight||Math.min(...gaps)>maxHeight) return null;
  let hits = wall.points;
  for (const [level, sign] of [[minHeight,1],[maxHeight,-1]]) {
    const clipped = [];
    for (let i = 0; i < hits.length; i++) {
      const p = hits[i], q = hits[(i+1)%hits.length];
      const d = sign*(p[1]-roadHeight(p)-level), e = sign*(q[1]-roadHeight(q)-level);
      if (d >= 0) clipped.push(p);
      if (d*e < 0) { const t = d/(d-e); clipped.push(p.map((v,k) => v+(q[k]-v)*t)); }
    }
    hits = clipped;
    if (hits.length < 2) return null;
  }
  if (hits.length < 2) return null;
  let pair, length = 0;
  for (const p of hits) for (const q of hits) {
    const distance = Math.hypot(q[0]-p[0], q[2]-p[2]);
    if (distance > length) { length = distance; pair = [p,q]; }
  }
  if (length < 1e-5) return null;
  const [p,q] = pair, along = [(q[0]-p[0])/length, 0, (q[2]-p[2])/length];
  const side = [-along[2], 0, along[0]], dot = (n,p) => n[0]*p[0]+n[2]*p[2];
  // Compute projected signed area relative to a local origin for stability.
  const twiceArea = hits.reduce((sum,p,i) => {
    const q = hits[(i+1)%hits.length];
    return sum+(p[0]-hits[0][0])*(q[2]-hits[0][2])-(q[0]-hits[0][0])*(p[2]-hits[0][2]);
  },0);
  // A vertical face projects to a segment; an inclined face projects to a
  // convex footprint. Keep its finite ends, including genuine openings.
  const planes = Math.abs(twiceArea) < 1e-8 ? [
    [...along, dot(along,p)-halfWidth], [...along.map(v => -v), -dot(along,q)-halfWidth],
    [...side, dot(side,p)-halfWidth], [...side.map(v => -v), -dot(side,p)-halfWidth],
  ] : hits.flatMap((p,i) => {
    const q = hits[(i+1)%hits.length], dx = q[0]-p[0], dz = q[2]-p[2], length = Math.hypot(dx,dz);
    if (length < 1e-8) return [];
    const inward = [-dz/length*Math.sign(twiceArea),0,dx/length*Math.sign(twiceArea)];
    return [[...inward,dot(inward,p)-halfWidth]];
  });
  return { collisionIndex: wall.collisionIndex, endpoints: pair, planes,
    segments: Math.abs(twiceArea) < 1e-8 ? [pair] : hits.map((p,i) => [p,hits[(i+1)%hits.length]]) };
  } };
}
