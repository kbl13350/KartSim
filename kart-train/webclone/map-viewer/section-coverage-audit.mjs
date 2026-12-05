// Independent coverage checks, not proof of drivability. In particular, losing
// native guide samples is a review signal; do not silently widen through walls.
function supports(point, polygon, xyTolerance, heightTolerance, rampHeight = 0) {
  const a=polygon[0];
  let normal;
  for (let i=1;i+1<polygon.length;i++) {
    const b=polygon[i].map((v,k)=>v-a[k]), c=polygon[i+1].map((v,k)=>v-a[k]);
    const n=[b[1]*c[2]-b[2]*c[1],b[2]*c[0]-b[0]*c[2],b[0]*c[1]-b[1]*c[0]];
    if (Math.abs(n[1])>1e-10) { normal=n; break; }
  }
  if (!normal) return false;
  const y=a[1]-(normal[0]*(point[0]-a[0])+normal[2]*(point[2]-a[2]))/normal[1];
  if (Math.abs(point[1]-y)>heightTolerance) {
    // Native guide heights may run through the flat base beneath a small real
    // ramp. Accept a bounded transfer onto that ramp, never a flat floating roof.
    if (!rampHeight||Math.abs(point[1]-y)>rampHeight||Math.hypot(normal[0],normal[2])/Math.abs(normal[1])<.02||
        !polygon.some(p=>Math.abs(p[1]-point[1])<=heightTolerance)) return false;
  }
  let inside=false;
  for (let i=0;i<polygon.length;i++) {
    const a=polygon[i],b=polygon[(i+1)%polygon.length];
    const dx=b[0]-a[0],dz=b[2]-a[2],length2=dx*dx+dz*dz;
    const t=length2?Math.max(0,Math.min(1,((point[0]-a[0])*dx+(point[2]-a[2])*dz)/length2)):0;
    if (Math.hypot(point[0]-a[0]-t*dx,point[2]-a[2]-t*dz)<=xyTolerance) return true;
    if ((a[2]>point[2])!==(b[2]>point[2])&&point[0]<a[0]+(point[2]-a[2])*dx/dz) inside=!inside;
  }
  return inside;
}

export function auditWallCoverage(before,after,frames,
  { sampleStep=2,maxSamples=2048,xyTolerance=.3,heightTolerance=.35,rampHeight=.7 }={}) {
  const issues=[];
  if (!Number.isFinite(after.area)||after.area<0||after.points.some(p=>!p.every(Number.isFinite)))
    issues.push('WALL_INVALID_GEOMETRY');
  if (after.area>before.area+1e-5) issues.push('WALL_COVERAGE_INCREASED');
  const sources=new Set(before.patches.map(p=>p.triangleIndex));
  if (after.patches.some(p=>!sources.has(p.triangleIndex))) issues.push('WALL_SOURCE_CHANGED');
  const lengths=frames.slice(1).map((p,i)=>Math.hypot(...p.map((v,k)=>v-frames[i][k])));
  if (lengths.some(l=>!Number.isFinite(l))||!Number.isFinite(sampleStep)||sampleStep<=0)
    return {issues:[...issues,'WALL_AUDIT_INVALID_SAMPLES'],samples:0,beforeCovered:0,afterCovered:0,lost:[],heightAdjusted:[],skipped:true};
  const needed=lengths.reduce((n,l)=>n+Math.max(1,Math.ceil(l/sampleStep)),frames.length?1:0);
  if (needed>maxSamples)
    return {issues:[...issues,'WALL_AUDIT_SAMPLE_BUDGET'],samples:0,beforeCovered:0,afterCovered:0,lost:[],heightAdjusted:[],skipped:true};
  const points=frames.length?[frames[0]]:[];
  lengths.forEach((length,i)=>{
    const n=Math.max(1,Math.ceil(length/sampleStep));
    for (let j=1;j<=n;j++) points.push(frames[i].map((v,k)=>v+(frames[i+1][k]-v)*j/n));
  });
  let beforeCovered=0,afterCovered=0;
  const lost=[],heightAdjusted=[];
  for (const point of points) {
    const was=before.patches.some(p=>supports(point,p.vertices3d,xyTolerance,heightTolerance));
    const now=after.patches.some(p=>supports(point,p.vertices3d,xyTolerance,heightTolerance));
    const ramp=!now&&after.patches.some(p=>supports(point,p.vertices3d,xyTolerance,heightTolerance,rampHeight));
    beforeCovered+=Number(was);afterCovered+=Number(now||ramp);
    if (was&&ramp) heightAdjusted.push(point);
    if (was&&!now&&!ramp) lost.push(point);
  }
  if (lost.length) issues.push('WALL_GUIDE_COVERAGE_LOSS');
  return {issues,samples:points.length,beforeCovered,afterCovered,lost,heightAdjusted,skipped:false};
}
