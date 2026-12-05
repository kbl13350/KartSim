import test from 'node:test';
import assert from 'node:assert/strict';
import { buildSectionSurface } from './section-surface.mjs';
import { createRampJumpAnalyzer } from './section-jumps.mjs';
const vec=([x,y,z])=>({x,y,z});
function triangle(a,b,c) {
  const u=b.map((v,k)=>v-a[k]),v=c.map((n,k)=>n-a[k]);
  const n=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]];
  return {a:vec(a),b:vec(b),c:vec(c),normal:vec(n.map(v=>v/Math.hypot(...n)))};
}
function rectangle(x0,x1,z0,z1,y0,y1=y0) {
  return [triangle([x0,y0,z0],[x0,y1,z1],[x1,y1,z1]),triangle([x0,y0,z0],[x1,y1,z1],[x1,y0,z0])];
}
function fixture() {
  const gate=z=>({gate:{normal:[0,0,1],triangles3d:[[-6,-1,z],[-6,15,z],[6,15,z],[-6,-1,z],[6,15,z],[6,-1,z]]}});
  const segments=[[-20,0],[0,10],[10,60],[60,100]].map(([a,b],i)=>({id:`N${i}`,sectionIds:[i],
    frames3d:[[0,0,a],[0,0,b]],entryGates:[gate(a)],exitGates:[gate(b)],
    predecessors:i?[`N${i-1}`]:[],successors:i<3?[`N${i+1}`]:[]}));
  const triangles=[...rectangle(-6,6,-20,100,0),...rectangle(-3,3,-5,5,0,4)];
  const surfaces=new Map(segments.map(s=>[s.id,buildSectionSurface(s,triangles)]));
  return {segments,triangles,surfaces};
}

test('detect a ramp with its approach in the prior section and a real landing two sections downstream',()=>{
  const data=fixture(),before=JSON.stringify([...data.surfaces]),native=JSON.stringify(data.segments);
  const analyzer=createRampJumpAnalyzer(data),r=analyzer.analyze(data.segments[1]);
  assert.equal(r.skipped,null);assert.equal(r.routes.length,1);
  const jump=r.routes[0];assert.equal(jump.targetSegment,'N3');assert.deepEqual(jump.viaSections,['N2']);
  assert.deepEqual(jump.rampTriangles,[2,3]);assert.equal(jump.from[1],4);assert.equal(jump.to[1],0);
  assert.ok(jump.assumedHorizontalSpeed>=20&&jump.assumedHorizontalSpeed<=70);
  assert.ok(jump.path.some(p=>p[1]>4));
  assert.ok(r.patches.every(p=>[0,1,2,3].includes(p.triangleIndex)));
  assert.equal(JSON.stringify([...data.surfaces]),before);assert.equal(JSON.stringify(data.segments),native);
  assert.strictEqual(analyzer.analyze(data.segments[1]),r,'Cache per section, rather than recompute on display toggles');
  analyzer.clear();assert.notStrictEqual(analyzer.analyze(data.segments[1]),r);
});

test('reject a path blocked by actual collision walls, independently of the display wall switch',()=>{
  const data=fixture();
  const walls=[triangle([-10,-10,30],[10,30,30],[-10,30,30]),triangle([-10,-10,30],[10,-10,30],[10,30,30])];
  const r=createRampJumpAnalyzer({...data,collisionTriangles:[...data.triangles,...walls]}).analyze(data.segments[1]);
  assert.equal(r.routes.length,0);assert.equal(r.skipped,null);
});

test('do not infer flights from flat roads, inaccessible ramps, wrong-way ramps or missing landings',()=>{
  for(const mode of ['flat','unreachable','backwards','no-target','finish']) {
    const data=fixture();
    if(mode==='flat')data.triangles=data.triangles.slice(0,2);
    if(mode==='unreachable')for(const t of data.triangles.slice(2))for(const k of ['a','b','c'])t[k].y+=10;
    if(mode==='backwards')data.triangles.splice(2,2,...rectangle(-3,3,-5,5,4,0));
    if(mode==='no-target')data.surfaces.delete('N3');
    if(mode==='finish')data.segments[3].entryGates[0].gate.final=true;
    const r=createRampJumpAnalyzer(data).analyze(data.segments[1]);
    assert.equal(r.routes.length,0,mode);
  }
});

test('budgets and speed assumptions fail explicitly without changing confirmed surfaces',()=>{
  const data=fixture(),before=JSON.stringify([...data.surfaces]);
  for(const options of [{maxTrajectories:0},{maxCollisionTests:0},{maxLocalPatches:0},{maxLandingClips:0}]) {
    const r=createRampJumpAnalyzer(data,options).analyze(data.segments[1]);
    assert.match(r.skipped,/BUDGET/);assert.deepEqual(r.routes,[]);
  }
  const rejected=createRampJumpAnalyzer(data,{minSpeed:1,maxSpeed:2}).analyze(data.segments[1]);
  assert.deepEqual(rejected.routes,[]);assert.equal(rejected.skipped,null);
  assert.equal(JSON.stringify([...data.surfaces]),before);
});
