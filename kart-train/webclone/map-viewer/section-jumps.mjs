// Optional geometric hypotheses, independent of track names. This is a point
// projectile under explicit assumptions, NOT the game's vehicle/boost physics.
import { connectedSurfacePatches } from './section-contact.mjs';
import { clipSurfacePolygon } from './section-surface.mjs';
import { sectionGateLayout } from './section-route.mjs';
const vec = p => Array.isArray(p) ? p : [p.x,p.y,p.z];
const sub = (a,b) => a.map((v,k)=>v-b[k]);
const dot = (a,b) => a.reduce((s,v,k)=>s+v*b[k],0);
const cross = (a,b) => [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const box = points => ({ min:[0,1,2].map(k=>Math.min(...points.map(p=>p[k]))),
  max:[0,1,2].map(k=>Math.max(...points.map(p=>p[k]))) });
const overlaps = (a,b,pad=0) => [0,1,2].every(k=>a.min[k]<=b.max[k]+pad&&a.max[k]>=b.min[k]-pad);
const trigger = t => t.roadDescriptor?.road?.attributes?.some(a=>a.name==='surface'&&a.value==='리셋');
const intersect = (polygon,planes) => planes.reduce((p,plane)=>p.length?clipSurfacePolygon(p,plane):p,polygon);

function rayHit(a,b,triangle) {
  const direction=sub(b,a), edge1=sub(triangle[1],triangle[0]),edge2=sub(triangle[2],triangle[0]);
  const h=cross(direction,edge2), det=dot(edge1,h);
  if (Math.abs(det)<1e-9) return null;
  const s=sub(a,triangle[0]),u=dot(s,h)/det;
  if(u< -1e-7||u>1+1e-7)return null;
  const q=cross(s,edge1),v=dot(direction,q)/det;
  if(v< -1e-7||u+v>1+1e-7)return null;
  const t=dot(edge2,q)/det;
  return t>=0&&t<=1?t:null;
}

function heightAt(p,polygon) {
  for(let i=1;i+1<polygon.length;i++) {
    const a=polygon[0],b=polygon[i],c=polygon[i+1];
    const det=(b[2]-c[2])*(a[0]-c[0])+(c[0]-b[0])*(a[2]-c[2]);
    if(Math.abs(det)<1e-9)continue;
    const u=((b[2]-c[2])*(p[0]-c[0])+(c[0]-b[0])*(p[2]-c[2]))/det;
    const v=((c[2]-a[2])*(p[0]-c[0])+(a[0]-c[0])*(p[2]-c[2]))/det;
    if(u>=-1e-6&&v>=-1e-6&&u+v<=1+1e-6)return u*a[1]+v*b[1]+(1-u-v)*c[1];
  }
  return null;
}

export function createRampJumpAnalyzer({ segments,triangles,surfaces,collisionTriangles=triangles },
  { gravity=9.8,minSpeed=20,maxSpeed=70,maxDistance=160,maxDepth=3,
    maxTrajectories=128,maxCollisionTests=400000,maxLocalPatches=2000,maxLandingClips=40000 }={}) {
  const byId=new Map(segments.map(s=>[s.id,s])),cache=new Map();
  const slopes=[];
  triangles.forEach((t,triangleIndex)=>{
    if(trigger(t)||!t.normal||t.normal.y<.7)return;
    const points=[t.a,t.b,t.c].map(vec),n=vec(t.normal),grade=Math.hypot(n[0],n[2])/n[1];
    if(grade<.12||grade>.8)return;
    slopes.push({triangleIndex,vertices3d:points,grade,forward:[-n[0]/n[1]/grade,0,-n[2]/n[1]/grade],...box(points)});
  });
  const obstacles=collisionTriangles.filter(t=>!trigger(t)).map(t=>{
    const points=[t.a,t.b,t.c].map(vec);return {points,...box(points)};
  });
  const empty = skipped => ({routes:[],patches:[],skipped:skipped??null});
  function analyze(segment) {
    if(cache.has(segment.id))return cache.get(segment.id);
    const result=search(segment);cache.set(segment.id,result);return result;
  }
  function search(segment) {
    const current=surfaces.get(segment.id),layout=sectionGateLayout(segment);
    if(!current?.points.length||current.skipped||current.endpointCapped||layout.sampleBreak||
      [...layout.entries,...layout.exits].some(g=>g.remote||g.edge.gate.final))return empty();
    const within = point => layout.entries.some(g=>dot(g.normal,sub(point,g.points[0]))>=-.1)&&
      layout.exits.some(g=>dot(g.normal,sub(point,g.points[0]))<=.1);
    const bounds=box(current.points);
    const local=slopes.filter(p=>overlaps(p,bounds,25));
    if(local.length>128)return empty('JUMP_RAMP_BUDGET');
    const groups=connectedSurfacePatches(local,new Set());
    if(groups.skipped)return empty(groups.skipped);
    const approach=[segment,...segment.predecessors.map(id=>byId.get(id)).filter(Boolean)]
      .flatMap(s=>surfaces.get(s.id)?.patches??[]);
    const downstream=[],visited=new Set([segment.id]);let pending=[{s:segment,path:[]}];
    for(let depth=1;depth<=maxDepth;depth++) {
      const next=[];
      for(const {s,path} of pending)for(const id of s.successors) {
        const to=byId.get(id);if(!to||visited.has(id))continue;
        visited.add(id);
        if(to.entryGates.some(e=>e.gate.final)||surfaces.get(id)?.endpointCapped)continue;
        const item={s:to,path:[...path,id]};next.push(item);
        if(visited.size>128)return empty('JUMP_GRAPH_BUDGET');
        if(depth>=2)downstream.push(item);
      }
      pending=next;
    }
    const routes=[],patches=[];let trajectories=0,collisionTests=0,landingClips=0;
    for(const ramp of groups.islands) {
      const forward=ramp[0].forward,side=[-forward[2],0,forward[0]],grade=ramp[0].grade;
      if(ramp.some(p=>dot(p.forward,forward)<.995||Math.abs(p.grade-grade)>.025))continue;
      const points=ramp.flatMap(p=>p.vertices3d),progress=points.map(p=>dot(p,forward));
      const high=Math.max(...progress),low=Math.min(...progress),tip=points.filter((p,i)=>progress[i]>high-.05);
      if(high-low<5||grade*(high-low)<1||tip.length<2)continue;
      const width=Math.max(...tip.map(p=>dot(p,side)))-Math.min(...tip.map(p=>dot(p,side)));
      if(width<3)continue;
      const lateral=(Math.max(...tip.map(p=>dot(p,side)))+Math.min(...tip.map(p=>dot(p,side))))/2;
      const from=[forward[0]*high+side[0]*lateral,tip.reduce((s,p)=>s+p[1],0)/tip.length,
        forward[2]*high+side[2]*lateral];
      if(!within(from))continue;
      const rampBounds=box(points),nearby=approach.filter(p=>overlaps(box(p.vertices3d),rampBounds,.2));
      if(nearby.length>maxLocalPatches)return empty('JUMP_APPROACH_BUDGET');
      const connected=connectedSurfacePatches([...nearby,...ramp],new Set(nearby.map((_,i)=>i)));
      if(connected.skipped)return empty(connected.skipped);
      if(!ramp.every(p=>connected.patches.includes(p)))continue;
      for(const target of downstream) {
        const surface=surfaces.get(target.s.id);if(!surface?.points.length||surface.skipped)continue;
        const targets=surface.patches.filter(p=>overlaps(box(p.vertices3d),{
          min:[from[0]-maxDistance,from[1]-30,from[2]-maxDistance],
          max:[from[0]+maxDistance,from[1]+30,from[2]+maxDistance]}));
        if(targets.length>maxLocalPatches)return empty('JUMP_LANDING_BUDGET');
        const landings=[];
        for(const patch of targets) {
          const strip=intersect(patch.vertices3d,[[...side,lateral-.001],[...side.map(v=>-v),-lateral-.001]]);
          if(!strip.length)continue;
          const distances=strip.map(p=>dot(sub(p,from),forward));
          const lo=Math.max(6,Math.min(...distances)),hi=Math.min(maxDistance,Math.max(...distances));
          for(let distance=lo+Math.min(3,(hi-lo)/2);distance<hi;distance+=5) {
            const to=[from[0]+forward[0]*distance,0,from[2]+forward[2]*distance];
            to[1]=heightAt(to,patch.vertices3d);if(to[1]===null)continue;
            const denominator=2*(grade*distance-(to[1]-from[1]));if(denominator<=0)continue;
            const speed=Math.sqrt(gravity*distance*distance/denominator);
            // Require descent onto a broad, real road landing, not a roof edge.
            if(speed<minSpeed||speed>maxSpeed||grade-gravity*distance/(speed*speed)>=-.05)continue;
            const crossSection=[];
            for(const p of targets) {
              if(++landingClips>maxLandingClips)return empty('JUMP_LANDING_BUDGET');
              crossSection.push(...intersect(p.vertices3d,[[...forward,high+distance-.1],
                [...forward.map(v=>-v),-high-distance-.1]]).filter(p=>Math.abs(p[1]-to[1])<.2));
            }
            if(!crossSection.length||Math.max(...crossSection.map(p=>dot(p,side)))-Math.min(...crossSection.map(p=>dot(p,side)))<3)continue;
            landings.push({to,distance,speed,patch});
          }
        }
        landings.sort((a,b)=>a.distance-b.distance);
        for(const landing of landings) {
          if(++trajectories>maxTrajectories)return empty('JUMP_TRAJECTORY_BUDGET');
          const {to,distance,speed}=landing,count=Math.ceil(distance/1.5);
          const path=Array.from({length:count+1},(_,i)=>{
            const d=distance*i/count;return [from[0]+forward[0]*d,
              from[1]+grade*d-gravity*d*d/(2*speed*speed),from[2]+forward[2]*d];
          });
          const pathBounds=box(path),nearbyObstacles=obstacles.filter(o=>overlaps(o,pathBounds,.5));
          let blocked=false;
          // Three point traces reject visible collisions across a narrow lane;
          // they do not represent a full car body or prove playable reachability.
          for(const offset of [-.4,0,.4]) {
            for(let i=1;i<path.length&&!blocked;i++) {
              const a=path[i-1].map((v,k)=>v+side[k]*offset),b=path[i].map((v,k)=>v+side[k]*offset);
              const span=box([a,b]);
              for(const o of nearbyObstacles) {
                if(++collisionTests>maxCollisionTests)return empty('JUMP_COLLISION_BUDGET');
                if(!overlaps(o,span,.001))continue;
                const t=rayHit(a,b,o.points);
                if(t!==null&&(i-1+t)*distance/count>.1&&(i-1+t)*distance/count<distance-.25){blocked=true;break;}
              }
            }
            if(blocked)break;
          }
          if(blocked)continue;
          const landingPatches=targets.map(p=>({...p,vertices3d:intersect(p.vertices3d,[
            [...forward,high+distance-3],[...forward.map(v=>-v),-high-distance-3],
            [...side,lateral-3],[...side.map(v=>-v),-lateral-3]])})).filter(p=>p.vertices3d.length);
          routes.push({kind:'ramp-jump',fromSegment:segment.id,targetSegment:target.s.id,
            viaSections:target.path.slice(0,-1),from,to,horizontalDistance:distance,heightDelta:to[1]-from[1],
            assumedHorizontalSpeed:speed,assumedGravity:gravity,launchGrade:grade,path,
            rampTriangles:ramp.map(p=>p.triangleIndex),landingTriangles:[...new Set(landingPatches.map(p=>p.triangleIndex))]});
          patches.push(...ramp.map(({triangleIndex,vertices3d})=>({triangleIndex,vertices3d})),...landingPatches);
          break;
        }
      }
    }
    return {routes,patches,skipped:null};
  }
  return {analyze,clear:()=>cache.clear()};
}
