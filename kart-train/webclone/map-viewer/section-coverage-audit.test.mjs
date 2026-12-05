import test from 'node:test';
import assert from 'node:assert/strict';
import {auditWallCoverage} from './section-coverage-audit.mjs';
const floor=(x0,x1,z0,z1,y=0)=>({triangleIndex:0,vertices3d:[[x0,y,z0],[x0,y,z1],[x1,y,z1],[x1,y,z0]]});
const surface=patches=>({patches,points:patches.flatMap(p=>p.vertices3d),area:patches.length*10});
test('a narrower road retaining the whole native guide passes without a physical safety claim',()=>{
  const before=surface([floor(0,100,0,20)]),after=surface([floor(0,10,0,20)]);
  const r=auditWallCoverage(before,after,[[5,0,1],[5,0,19]]);
  assert.deepEqual(r.issues,[]);assert.equal(r.afterCovered,r.samples);
});
test('sample intermediate points to detect a missing interval, not just retained endpoints',()=>{
  const before=surface([floor(0,10,0,20)]),after={...surface([floor(0,10,0,5),floor(0,10,15,20)]),area:5};
  const r=auditWallCoverage(before,after,[[5,0,1],[5,0,19]]);
  assert.deepEqual(r.issues,['WALL_GUIDE_COVERAGE_LOSS']);assert.ok(r.lost.length>0);
});
test('an overlapping roof cannot count as the lost ground support',()=>{
  const before=surface([floor(0,10,0,20)]),after=surface([floor(0,10,0,20,3)]);
  assert.ok(auditWallCoverage(before,after,[[5,0,1],[5,0,19]]).lost.length>0);
});
test('a small real ramp can replace hidden base support without accepting a flat floating roof',()=>{
  const before=surface([floor(0,10,0,10)]);
  const ramp={triangleIndex:0,vertices3d:[[0,0,0],[0,1,10],[10,1,10],[10,0,0]]};
  const result=auditWallCoverage(before,surface([ramp]),[[5,0,4],[5,0,6]]);
  assert.deepEqual(result.issues,[]);assert.equal(result.heightAdjusted.length,result.samples);
  const roof=surface([floor(0,10,0,10,.5)]);
  assert.ok(auditWallCoverage(before,roof,[[5,0,4],[5,0,6]]).lost.length>0);
});
test('report pre-existing missing guide coverage separately from newly lost coverage',()=>{
  const s=surface([floor(0,10,0,5)]),r=auditWallCoverage(s,s,[[5,0,1],[5,0,19]]);
  assert.deepEqual(r.issues,[]);assert.ok(r.beforeCovered<r.samples);assert.equal(r.beforeCovered,r.afterCovered);
});
test('invalid/increased geometry and new sources cannot pass the audit',()=>{
  const before=surface([floor(0,10,0,20)]),after=surface([{...floor(0,10,0,20),triangleIndex:9}]);after.area=50;
  assert.deepEqual(auditWallCoverage(before,after,[]).issues,['WALL_COVERAGE_INCREASED','WALL_SOURCE_CHANGED']);
  after.area=NaN;assert.ok(auditWallCoverage(before,after,[]).issues.includes('WALL_INVALID_GEOMETRY'));
});
test('audit limits report a skip instead of silently downsampling a missing interval',()=>{
  const s=surface([floor(0,10,0,20)]),r=auditWallCoverage(s,s,[[5,0,1],[5,0,19000]],{maxSamples:10});
  assert.equal(r.skipped,true);assert.deepEqual(r.issues,['WALL_AUDIT_SAMPLE_BUDGET']);assert.equal(r.samples,0);
});
