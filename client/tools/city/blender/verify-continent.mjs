// Probe the shipped RHO with the game's parser and static collision surface.
// node --import ./src/physics/node-raw-test-hook.mjs --import tsx tools/city/blender/verify-continent.mjs
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { loadResourceLibrary, uniqueBytes } from '../../economy-export/resource-library.mjs';
import { cityWaterLevel } from '../../../src/city/city-water.ts';
import { designToWorld, worldToDesign } from '../../../src/city/city-coordinates.ts';

const root=fileURLToPath(new URL('../../../',import.meta.url));
const design=JSON.parse(readFileSync(path.join(root,'src/city/city-map.json')));
const {library,formats}=await loadResourceLibrary(path.dirname(root));
const {AL}=await import('../../../src/generated/driving.js');
const {_L}=await import('../../../src/generated/world.js');
const {T2}=await import('../../../src/generated/vendor.js');
const {bundledVehicleSpecCatalog}=await import('../../../src/physics/bundled.ts');
const {vehiclePhysicsParameters}=await import('../../../src/driving/physics-parameters.ts');
const extent=design.meta.extent;
const roadExtent=Math.max(extent[1][0]-extent[0][0],extent[1][1]-extent[0][1])+1;
const admitted=formats.YW(formats.y9(await uniqueBytes(library,'track_kartcity/track.1s')),'time-attack',{roadExtent});
const started=performance.now();
const track=new _L({...admitted,resourceVersion:'p3553',trackId:'kartcity'},new T2());
const surface=track.surface;
const buildMs=Math.round(performance.now()-started);
const failures=[],stats={designVersion:design.meta.version,roads:design.roads.length,triangles:admitted.collisionTriangles.length,gridCells:surface.cells.size,buildMs,roadProbes:0,gradeProbes:0,clearanceProbes:0,shoulderProbes:0,structureSamples:0,spawnProbes:0,maxRoadHeightError:0,maxOpenShoulderStep:0,maxLongitudinalGrade:0};
const gradeLimits={expressway:.13,avenue:.20,street:.20,trail:.20};
function probe(x,z,hint){
  const origin=designToWorld(x,hint+1.2,z),movement={x:0,y:-2000,z:0};
  const fraction=surface.queryBest(origin,movement,false);
  if(!Number.isFinite(fraction))return undefined;
  const hit=surface.buildHit(origin,movement,fraction);
  return {height:hit.point.y,normal:{...hit.normal}};
}
function sweep(a,b,lift=.7){
  const origin=designToWorld(a[0],a[2]+lift,a[1]);
  const movement={x:b[0]-a[0],y:b[2]-a[2],z:b[1]-a[1]};
  const fraction=surface.queryBest(origin,movement,true);
  stats.clearanceProbes++;
  if(!Number.isFinite(fraction))return undefined;
  const hit=surface.buildHit(origin,movement,fraction);
  return {point:{...hit.point},normal:{...hit.normal},fraction};
}
for(const road of design.roads){
  const count=road.closed?road.points.length:road.points.length-1;
  for(let i=0;i<count;i++){
    const p=road.points[i],q=road.points[(i+1)%road.points.length];
    const hit=probe(p[0],p[1],p[2]);stats.roadProbes++;
    const error=hit?Math.abs(hit.height-p[2]):Infinity;
    stats.maxRoadHeightError=Math.max(stats.maxRoadHeightError,error);
    if(error>.65)failures.push({kind:'road-height',road:road.id,index:i,error});
    const dx=q[0]-p[0],dz=q[1]-p[1],len=Math.hypot(dx,dz)||1;
    const sampleCount=Math.max(1,Math.ceil(len/3));
    // Check the real triangle slope between design samples. Endpoint heights
    // alone miss sharp heightfield crests and cuts inside a road segment.
    for(let sample=0;sample<sampleCount;sample++){
      const t=(sample+.5)/sampleCount;
      const x=p[0]+dx*t,z=p[1]+dz*t,y=p[2]+(q[2]-p[2])*t;
      const ground=probe(x,z,y);
      stats.gradeProbes++;
      if(!ground){failures.push({kind:'missing-road-interior',road:road.id,index:i,fraction:t});continue;}
      const grade=Math.abs((ground.normal.x*dx+ground.normal.z*dz)/(ground.normal.y*len));
      stats.maxLongitudinalGrade=Math.max(stats.maxLongitudinalGrade,grade);
      if(grade>gradeLimits[road.type]+.0001)
        failures.push({kind:'collision-road-grade',road:road.id,index:i,fraction:t,grade,limit:gradeLimits[road.type]});
    }
    // Forward rays along the centre and both traffic lanes detect tree trunks,
    // foundations and street furniture that low downward probes cannot see.
    for(const offset of [-road.width/4,0,road.width/4]){
      let previous;
      for(let sample=0;sample<=sampleCount;sample++){
        const t=sample/sampleCount;
        const x=p[0]+dx*t-dz/len*offset,z=p[1]+dz*t+dx/len*offset;
        const ground=probe(x,z,p[2]+(q[2]-p[2])*t);
        if(!ground){failures.push({kind:'missing-lane',road:road.id,index:i,fraction:t,offset});break;}
        const current=[x,z,ground.height];
        if(previous){
          const obstruction=sweep(previous,current);
          if(obstruction)failures.push({kind:'blocked-lane',road:road.id,index:i,offset,...obstruction});
        }
        previous=current;
      }
    }
    if(road.bridgeIndices.includes(i)||road.tunnelIndices.includes(i)){stats.structureSamples++;continue;}
    for(const side of [-1,1]){
      let previous;
      // Cross the pavement, four-metre shoulder and two metres of terrain.
      // Beyond that clear strip, trees and other world obstacles are expected.
      for(let d=road.width/2-2;d<=road.width/2+6;d+=.5){
        const x=p[0]-side*dz/len*d,z=p[1]+side*dx/len*d;
        if(cityWaterLevel(design.world,x,z)!==undefined)break;
        const edge=probe(x,z,p[2]+5);stats.shoulderProbes++;
        if(!edge){failures.push({kind:'missing-shoulder',road:road.id,index:i,x,z});break;}
        if(previous){
          const step=Math.abs(edge.height-previous.height);
          stats.maxOpenShoulderStep=Math.max(stats.maxOpenShoulderStep,step);
          if(step>.35)
            failures.push({kind:'shoulder-step',road:road.id,index:i,x,z,step});
        }
        previous=edge;
      }
    }
  }
}
for(const poi of design.pois.filter(p=>p.kind==='spawn')){
 const hit=probe(...poi.at,poi.y);stats.spawnProbes++;
 if(!hit||Math.abs(hit.height-poi.y)>.7)failures.push({kind:'spawn',id:poi.id,expected:poi.y,actual:hit?.height});
}
const report={...stats,failures};
// Accelerate an actual AL kart out across both shoulders of every highway.
// This catches solid walls, bad face winding and recovery triggers that a
// downward ray alone cannot prove absent.
const tuning=vehiclePhysicsParameters(bundledVehicleSpecCatalog().lookup(373,7).spec,
  {autoChargeLowSpeed:100,driftGaugeReset:true,wheelPosition:.85},5);
const neutral={forward:0,reverse:0,steer:0,rawSteer:0,steeringInverted:false,rawDriftHeld:false,derivedDriftHeld:false,actionMarkerWord:0};
report.drives=[];
for(const road of design.roads.filter(r=>r.type==='expressway')){
 // Three independent open sections per highway, including the closed seam's
 // surrounding quarter. Bridges/tunnels are deliberately enclosed structures.
 const candidates=road.points.map((_,i)=>i).filter(i=>i+1<road.points.length&&!road.bridgeIndices.includes(i)&&!road.tunnelIndices.includes(i));
 const indices=[...new Set([.25,.5,.75].map(t=>candidates[Math.floor((candidates.length-1)*t)]))];
 assert.ok(indices.length,`Highway ${road.id} has no open section to drive`);
 for(const index of indices){
 const p=road.points[index],q=road.points[(index+1)%road.points.length];
 const length=Math.hypot(q[0]-p[0],q[1]-p[1]);
 for(const side of [-1,1]){
  const nx=-(q[1]-p[1])/length*side,nz=(q[0]-p[0])/length*side;
  const x=p[0]+nx*(road.width/2-5),z=p[1]+nz*(road.width/2-5);
  const y=probe(x,z,p[2]+1)?.height;
  const kart=new AL(tuning,{rawHalfWidth:.9,rawHalfLength:1.5,scaleX:1,scaleY:1,rawHeight:1});
  if(!Number.isFinite(y)){failures.push({kind:'drive-start-missing',road:road.id,index,side});continue;}
  const start=designToWorld(x,y+.4,z);
  kart.reset(start.x,start.y,start.z,Math.atan2(nx,nz));track.resetRouteState(kart,kart.body.position);
  kart.update(10000,neutral,track);
  let crossed=false,reset=false,maxSpeed=0;
  for(let time=10016;time<=13000;time+=16){
   kart.update(time,{...neutral,forward:1},track);
   maxSpeed=Math.max(maxSpeed,kart.displaySpeedKmh());
   const pos=kart.body.position;
   if(kart.consumeAutomaticResetRequest()||!Object.values(pos).every(Number.isFinite)||pos.y < -6){reset=true;break;}
   const local=worldToDesign(pos.x,pos.y,pos.z);
   if((local.x-p[0])*nx+(local.z-p[1])*nz>road.width/2+8 && kart.wheels.grounded){crossed=true;break;}
  }
  report.drives.push({road:road.id,index,side,crossed,reset,maxSpeed:Math.round(maxSpeed)});
  if(!crossed||reset)failures.push({kind:'drive-off-shoulder',road:road.id,index,side,position:{...kart.body.position}});
 }
 }
}
writeFileSync(path.join(root,'build/kartcity/continent-verification.json'),JSON.stringify(report,null,2)+'\n');
console.log(JSON.stringify({...stats,drivesPassed:report.drives.filter(d=>d.crossed&&!d.reset).length,drivesTotal:report.drives.length,failures:failures.slice(0,12),failureCount:failures.length}));
assert.equal(failures.length,0,'Actual RHO collision failed; inspect build/kartcity/continent-verification.json');
