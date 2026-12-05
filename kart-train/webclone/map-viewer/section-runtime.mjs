// Build a viewer snapshot from the model that the native loader actually resolved.
// No dependency on a base-model export, map name, or hand-authored section geometry.
export function createRuntimeReference(runtime, provenance) {
  const { sections, firstSection, trackId } = runtime;
  if (!sections.length || !sections[firstSection]) throw new Error('运行时路线缺少有效起点。');
  const order = [], seen = new Set(), queue = [firstSection];
  for (let i = 0; i < queue.length; i++) {
    const index = queue[i];
    if (!sections[index]) throw new Error(`路线连接越界：${index}`);
    if (seen.has(index)) continue;
    seen.add(index);
    order.push(index);
    for (const edge of sections[index].outgoing) queue.push(edge.section);
  }
  const reachableCount = order.length;
  sections.forEach((_, index) => { if (!seen.has(index)) order.push(index); });
  const ids = new Map(order.map((index, i) => [index, `${trackId}:S${String(i + 1).padStart(3, '0')}`]));
  const vec = p => {
    const values = [p?.x, p?.y, p?.z];
    if (!values.every(Number.isFinite)) throw new Error('NONFINITE_ROUTE_GEOMETRY：原生路线或碰撞顶点包含无效坐标。');
    return values;
  };
  const exportEdge = edge => {
    if (!ids.has(edge.section)) throw new Error(`路线连接越界：${edge.section}`);
    if (!edge.gate?.triangles?.length || Math.hypot(...vec(edge.gate.normal)) < .001)
      throw new Error('INVALID_GATE_GEOMETRY：原生检查门缺少有效平面或三角形。');
    return { section: edge.section, gate: { name: edge.gate.name, final: !!edge.gate.final,
      normal: vec(edge.gate.normal), triangles3d: edge.gate.triangles.flat().map(vec) } };
  };
  const predecessors = new Map(order.map(index => [index, []]));
  for (const index of order) for (const edge of sections[index].outgoing) {
    if (!predecessors.has(edge.section)) throw new Error(`路线连接越界：${edge.section}`);
    predecessors.get(edge.section).push(ids.get(index));
  }
  const segments = order.map(index => {
    const section = sections[index];
    if (!section.frames.length) throw new Error(`${ids.get(index)} 缺少原始路线采样。`);
    return { id: ids.get(index), sectionIds: [index], length: section.length,
      frames3d: section.frames.map(frame => vec(frame.position)),
      entryGates: section.incoming.map(exportEdge), exitGates: section.outgoing.map(exportEdge),
      predecessors: [...new Set(predecessors.get(index))],
      successors: [...new Set(section.outgoing.map(edge => ids.get(edge.section)))] };
  });
  return { track: trackId, startSegment: ids.get(firstSection), segments,
    edges: segments.flatMap(segment => segment.exitGates.map(edge => ({
      from: segment.id, to: ids.get(edge.section), gate: edge.gate }))),
    surfacePartition: { exactOwnership: false, method: 'runtime-gate-clipped',
      patches: runtime.collisionTriangles.filter(t => Math.abs(t.normal.y) > 0.5).map((t, i) => ({
        triangleIndex: i, segmentId: null, vertices3d: [t.a, t.b, t.c].map(vec) })) },
    audit: { unreachableSections: order.slice(reachableCount).map(index => ids.get(index)) },
    provenance: { ...provenance, source: 'runtime', variant: runtime.xmas ? 'xmas' : 'default' } };
}
