import test from 'node:test';
import assert from 'node:assert/strict';
import { buildSectionSurface, clipSurfacePolygon } from './section-surface.mjs';
import { findInterruptedCandidates } from './section-alternates.mjs';

const vec=([x,y,z])=>({x,y,z});
function rectangle(z0,z1,y=0,x0=0,x1=10) {
  const a=[x0,y,z0],b=[x0,y,z1],c=[x1,y,z1],d=[x1,y,z0];
  return [[a,b,c],[a,c,d]].map(([a,b,c])=>({a:vec(a),b:vec(b),c:vec(c),normal:vec([0,1,0])}));
}
function segment() {
  const gate=z=>({gate:{normal:[0,0,1],triangles3d:[[-1,-1,z],[11,-1,z],[11,40,z],[-1,-1,z],[11,40,z],[-1,40,z]]}});
  return {frames3d:[[5,0,0],[5,0,100]],entryGates:[gate(0)],exitGates:[gate(100)]};
}
const base=()=>rectangle(0,100);
test('two elevated decks separated by a gap form a candidate without changing confirmed floor or filling the gap',()=>{
  const road=[...base(),...rectangle(-2,45,20),...rectangle(70,102,14)],before=JSON.stringify(road);
  const result=buildSectionSurface(segment(),road);
  assert.equal(result.area,1000);
  assert.deepEqual([...new Set(result.patches.map(p=>p.triangleIndex))],[0,1]);
  assert.equal(result.alternateIslands,1);
  assert.deepEqual(result.alternateSourceTriangles,[2,3,4,5]);
  assert.equal(result.candidateRoutes.length,1);
  const [gap]=result.candidateRoutes[0].gaps;
  assert.equal(gap.horizontalDistance,25); assert.equal(gap.heightDelta,-6);
  assert.ok(result.candidatePatches.every(p=>p.vertices3d.every(v=>v[2]<=45 || v[2]>=70)));
  assert.ok(result.candidatePatches.every(p=>p.triangleIndex>=2));
  assert.equal(JSON.stringify(road),before);
});

test('multiple interrupted components require a full finite entry-to-exit chain and omit disconnected dead ends',()=>{
  const result=buildSectionSurface(segment(),[...base(),...rectangle(-2,25,20),...rectangle(40,60,18),
    ...rectangle(80,102,16),...rectangle(30,34,28)]);
  assert.equal(result.candidateRoutes.length,1);
  assert.equal(result.candidateRoutes[0].gaps.length,2);
  assert.deepEqual(result.alternateSourceTriangles,[2,3,4,5,6,7]);
  const noLanding=buildSectionSurface(segment(),[...base(),...rectangle(-2,25,20),...rectangle(40,60,18)]);
  assert.equal(noLanding.candidateRoutes.length,0);
  assert.equal(noLanding.alternateIslands,0);
});

test('beyond-budget gaps, large upward steps and excessive drops are not silently asserted as routes',()=>{
  for (const [end,start,y] of [[40,80,14],[45,70,25],[45,70,5]]) {
    const result=buildSectionSurface(segment(),[...base(),...rectangle(-2,end,20),...rectangle(start,102,y)]);
    assert.equal(result.candidateRoutes.length,0);
    assert.equal(result.alternateIslands,0);
    assert.equal(result.area,1000);
  }
});

test('thin rails, laterally disconnected decks and islands outside the finite portals stay excluded',()=>{
  for (const decks of [
    [...rectangle(-2,45,20,0,2),...rectangle(70,102,14,0,2)],
    [...rectangle(-2,45,20,0,4),...rectangle(70,102,14,6,10)],
    [...rectangle(-2,45,20,20,30),...rectangle(70,102,14,20,30)],
  ]) {
    const result=buildSectionSurface(segment(),[...base(),...decks]);
    assert.equal(result.candidateRoutes.length,0);
    assert.equal(result.alternateIslands,0);
  }
});

test('interrupted reset trigger planes do not become deck candidates',()=>{
  const triggers=[...rectangle(-2,45,20),...rectangle(70,102,14)].map(t=>({...t,
    roadDescriptor:{road:{attributes:[{name:'surface',value:'리셋'}]}}}));
  const result=buildSectionSurface(segment(),[...base(),...triggers]);
  assert.equal(result.candidateRoutes.length,0);
  assert.equal(result.alternateIslands,0);
});

test('bounded candidate search reports a skip and leaves surface connectivity decisions to the caller',()=>{
  const islands=[0,1].map(i=>[{triangleIndex:i,vertices3d:[[0,20,0],[0,20,20],[10,20,20],[10,20,0]]}]);
  const gates=[{points:[[0,0,0],[10,0,0],[10,40,0]],normal:[0,0,1]}];
  const result=findInterruptedCandidates(islands,gates,gates,{maxIslands:1,clip:clipSurfacePolygon,portalWidth:()=>10});
  assert.deepEqual(result,{routes:[],skipped:'ALTERNATE_GAP_BUDGET'});
});

test('vertical or backwards portal normals never imply a forward interrupted route',()=>{
  const islands=[rectangle(0,45,20),rectangle(70,100,14)].map((road,i)=>road.map((t,k)=>({triangleIndex:i*2+k,
    vertices3d:[t.a,t.b,t.c].map(p=>[p.x,p.y,p.z])})));
  const portal=(z,normal)=>({points:[[0,0,z],[10,0,z],[10,40,z]],normal});
  const portalWidth=(vertices,gate)=>vertices.some(p=>Math.abs(p[2]-gate.points[0][2])<1e-6)?10:0;
  for (const normal of [[0,1,0],[0,0,-1]]) {
    const result=findInterruptedCandidates(islands,[portal(0,normal)],[portal(100,[0,0,1])],{clip:clipSurfacePolygon,portalWidth});
    assert.deepEqual(result,{routes:[],skipped:null});
  }
  assert.equal(findInterruptedCandidates(islands,[portal(0,[0,0,1])],[portal(100,[0,0,1])],
    {clip:clipSurfacePolygon,portalWidth,maxPairs:0}).skipped,'ALTERNATE_GAP_BUDGET');
});
