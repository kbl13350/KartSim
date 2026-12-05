// Geometry-only hypotheses for interrupted alternatives. A dashed gap is NOT a
// physical connection, a new native gate edge, or a successful jump simulation.
const dot = (n,p) => n.reduce((sum,v,k) => sum+v*p[k],0);
const interval = (points,n) => {
  const values=points.map(p=>dot(n,p)); return [Math.min(...values),Math.max(...values)];
};
const center = gate => [0,1,2].map(k => gate.points.reduce((sum,p)=>sum+p[k],0)/gate.points.length);

// Keep this search bounded separately from confirmed-surface connectivity. It
// can be skipped without losing either the original road or continuous options.
export function findInterruptedCandidates(islands, entries, exits, { clip, portalWidth,
  maxIslands=128, maxPatches=6000, maxPairs=16000, maxGatePairs=16,
  maxGap=35, maxRise=2, maxDrop=12, minWidth=3 } = {}) {
  const empty = { routes:[], skipped:null };
  if (islands.length<2) return empty;
  if (islands.length>maxIslands || islands.reduce((sum,p)=>sum+p.length,0)>maxPatches || entries.length*exits.length>maxGatePairs)
    return { ...empty, skipped:'ALTERNATE_GAP_BUDGET' };
  const routes=[], keys=new Set(); let pairs=0;
  for (const [entryIndex,entry] of entries.entries()) for (const [exitIndex,exit] of exits.entries()) {
    const a=center(entry), b=center(exit), dx=b[0]-a[0], dz=b[2]-a[2], length=Math.hypot(dx,dz);
    if (length<minWidth*2) continue;
    const forward=[dx/length,0,dz/length], side=[-forward[2],0,forward[0]];
    // Only compare facing ends in a near-straight portal interval. A U-turn or
    // crossing curve needs another model, not an invented long-range jump edge.
    if ([entry,exit].some(g=>{
      const horizontal=Math.hypot(g.normal[0],g.normal[2]);
      return horizontal<1e-6 || dot(forward,g.normal)/horizontal<.9;
    })) continue;
    const nodes=[];
    islands.forEach((patches,island) => {
      const points=patches.flatMap(p=>p.vertices3d), [low,high]=interval(points,forward);
      if (high-low<minWidth) return;
      const terminals = [
        patches.map(p=>clip(p.vertices3d,[...forward.map(v=>-v),-low-1])).filter(p=>p.length),
        patches.map(p=>clip(p.vertices3d,[...forward,high-1])).filter(p=>p.length),
      ];
      const widths=terminals.map(polys=>interval(polys.flat(),side));
      // Thin rails and isolated pole tops must not become a route merely because
      // their bounding boxes lie between the same gates.
      if (widths.some(([lo,hi])=>hi-lo<minWidth)) return;
      nodes.push({ island,low,high,terminals,widths,
        entry:patches.some(p=>portalWidth(p.vertices3d,entry)>=minWidth),
        exit:patches.some(p=>portalWidth(p.vertices3d,exit)>=minWidth) });
    });
    nodes.sort((a,b)=>a.low-b.low);
    // Locate the dashed relation's endpoints ON real source polygon boundaries,
    // at a common lateral coordinate, rather than filling the missing road.
    const endpoint = (node,end,lateral) => {
      const hits=[];
      for (const polygon of node.terminals[end]) for (let k=0;k<polygon.length;k++) {
        const p=polygon[k], q=polygon[(k+1)%polygon.length], dp=dot(side,p)-lateral, dq=dot(side,q)-lateral;
        if (Math.abs(dp)<1e-7) hits.push(p);
        if (dp*dq<0) { const t=dp/(dp-dq); hits.push(p.map((v,j)=>v+(q[j]-v)*t)); }
      }
      hits.sort((a,b)=>(end?-1:1)*(dot(forward,a)-dot(forward,b)));
      return hits[0];
    };
    const edges=nodes.map(()=>[]);
    for (let i=0;i<nodes.length;i++) for (let j=i+1;j<nodes.length;j++) {
      if (++pairs>maxPairs) return { ...empty, skipped:'ALTERNATE_GAP_BUDGET' };
      const from=nodes[i],to=nodes[j], progressGap=to.low-from.high;
      if (progressGap<=.025 || progressGap>maxGap) continue;
      const lateralLow=Math.max(from.widths[1][0],to.widths[0][0]), lateralHigh=Math.min(from.widths[1][1],to.widths[0][1]);
      if (lateralHigh-lateralLow<minWidth) continue;
      const lateral=(lateralLow+lateralHigh)/2, p=endpoint(from,1,lateral), q=endpoint(to,0,lateral);
      if (!p || !q) continue;
      const horizontalDistance=Math.hypot(q[0]-p[0],q[2]-p[2]), heightDelta=q[1]-p[1];
      if (horizontalDistance>maxGap || heightDelta>maxRise || heightDelta< -maxDrop) continue;
      edges[i].push({ to:j, gap:{ from:p,to:q,horizontalDistance,heightDelta,
        fromTriangles:[...new Set(islands[from.island].map(p=>p.triangleIndex))],
        toTriangles:[...new Set(islands[to.island].map(p=>p.triangleIndex))] } });
    }
    // Pick the least-discontinuous complete hypothesis from each real entry
    // component. Only publish complete entry-to-exit chains; dead ends stay out.
    for (let start=0;start<nodes.length;start++) {
      if (!nodes[start].entry || nodes[start].exit) continue;
      const best=nodes.map(()=>null); best[start]={ cost:0,path:[start],gaps:[] };
      for (let i=start;i<nodes.length;i++) {
        if (!best[i]) continue;
        for (const edge of edges[i]) {
          const cost=best[i].cost+maxGap+edge.gap.horizontalDistance;
          if (!best[edge.to] || cost<best[edge.to].cost)
            best[edge.to]={ cost,path:[...best[i].path,edge.to],gaps:[...best[i].gaps,edge.gap] };
        }
      }
      const complete=best.filter((p,i)=>p?.gaps.length && nodes[i].exit).sort((a,b)=>a.cost-b.cost)[0];
      if (!complete) continue;
      const islandIndices=complete.path.map(i=>nodes[i].island), key=islandIndices.join(',');
      if (keys.has(key)) continue;
      keys.add(key);
      routes.push({ kind:'interrupted',entryGateIndex:entryIndex,exitGateIndex:exitIndex,islandIndices,
        sourceTriangles:[...new Set(islandIndices.flatMap(i=>islands[i].map(p=>p.triangleIndex)))],gaps:complete.gaps });
    }
  }
  return { routes,skipped:null };
}
