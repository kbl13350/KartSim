// Keep reference estimates separate from the game's authoritative route/mesh.
export function validateReference(reference, runtime) {
  if (typeof reference.track !== 'string' || !reference.track || reference.track !== runtime.trackId)
    throw new Error('地图与参考数据不匹配。');
  if (reference.segments.length !== runtime.sections.length)
    throw new Error(`分段数据与游戏 section 数量不一致：导出 ${reference.segments.length}，游戏 ${runtime.sections.length}，请更新参考数据。`);
  const close = (a, b) => a.length === b.length && a.every((v, i) =>
    Number.isFinite(v) && Number.isFinite(b[i]) && Math.abs(v - b[i]) <= 0.025);
  const vec = p => [p.x, p.y, p.z];
  const seen = new Set();
  const sortedTargets = edges => edges.map(e => e.section).sort((a, b) => a - b).join(',');
  for (const segment of reference.segments) {
    if (segment.sectionIds.length !== 1 || seen.has(segment.sectionIds[0]))
      throw new Error('分段与原始 section 不是一一映射。');
    const index = segment.sectionIds[0];
    seen.add(index);
    const source = runtime.sections[index];
    if (!source || source.frames.length !== segment.frames3d.length ||
        source.frames.some((frame, i) => !close(vec(frame.position), segment.frames3d[i])))
      throw new Error(`${segment.id} 的三维采样与游戏不一致。`);
    for (const [side, exported] of [['outgoing', 'exitGates'], ['incoming', 'entryGates']]) {
      if (sortedTargets(source[side]) !== sortedTargets(segment[exported]))
        throw new Error(`${segment.id} 的 gate 拓扑与游戏不一致。`);
      const remaining = [...segment[exported]];
      for (const edge of source[side]) {
        const points = edge.gate.triangles.flat().map(vec);
        const match = remaining.findIndex(({ section, gate }) => section === edge.section &&
          gate.triangles3d.length === points.length && points.every((p, i) => close(p, gate.triangles3d[i])) &&
          close(vec(edge.gate.normal), gate.normal) && !!edge.gate.final === !!gate.final && edge.gate.name === gate.name);
        if (match < 0)
          throw new Error(`${segment.id} 的三维 gate 与游戏不一致。`);
        remaining.splice(match, 1);
      }
    }
  }
  const triangles = runtime.collisionTriangles.filter(t => Math.abs(t.normal.y) > 0.5);
  const patches = reference.surfacePartition.patches;
  const segmentIds = new Set(reference.segments.map(s => s.id));
  if (triangles.length !== patches.length) throw new Error('碰撞三角形数量与参考数据不一致。');
  patches.forEach((patch, i) => {
    const points = [triangles[i].a, triangles[i].b, triangles[i].c].map(vec);
    if (patch.triangleIndex !== i || patch.vertices3d.length !== 3 ||
        points.some((p, j) => !close(p, patch.vertices3d[j])) ||
        (patch.segmentId !== null && !segmentIds.has(patch.segmentId)))
      throw new Error(`碰撞三角形 ${i} 与参考数据不一致。`);
  });
  return triangles;
}

export function segmentLabel(id) { return id.split(':').at(-1); }

export function sectionBounds(segment, patches, triangles) {
  const points = segment.frames3d.map(p => [...p]);
  patches.forEach((patch, i) => {
    if (patch.segmentId === segment.id)
      points.push(...[triangles[i].a, triangles[i].b, triangles[i].c].map(p => [p.x, p.y, p.z]));
  });
  for (const edge of [...segment.entryGates, ...segment.exitGates])
    points.push(...edge.gate.triangles3d);
  if (!points.length) throw new Error(`${segment.id} 没有可聚焦的几何。`);
  return { min: [0, 1, 2].map(k => Math.min(...points.map(p => p[k]))),
    max: [0, 1, 2].map(k => Math.max(...points.map(p => p[k]))) };
}
