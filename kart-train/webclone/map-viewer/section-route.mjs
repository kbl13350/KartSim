// Route semantics and geometric diagnostics, independent of map/section names.
const vec = p => Array.isArray(p) ? p : [p.x, p.y, p.z];

export function sectionDisplaySamples(frames, entries, exits) {
  // Do not connect an unconfirmed, very long sample jump far beyond BOTH local
  // gates. Preserve the raw samples for explicit inspection and diagnostics.
  // Long real straights and distant-but-densely-sampled hairpins remain intact.
  if (entries.length !== 1 || exits.length !== 1 || frames.length < 3)
    return { frames, sampleBreak: null };
  const points = [...entries[0].points, ...exits[0].points];
  const low = [0, 2].map(k => Math.min(...points.map(p => p[k])));
  const high = [0, 2].map(k => Math.max(...points.map(p => p[k])));
  const limit = Math.max(100, 3 * Math.hypot(high[0] - low[0], high[1] - low[1]));
  for (let i = 1; i < frames.length; i++) {
    const p = frames[i], before = frames[i - 1];
    const gap = Math.hypot(...p.map((v, k) => v - before[k]));
    const outside = Math.hypot(...[0, 2].map((k, j) => Math.max(low[j] - p[k], p[k] - high[j], 0)));
    if (i > 1 && gap > limit && outside > limit)
      return { frames: frames.slice(0, i), sampleBreak: { code: 'REMOTE_SAMPLE_JUMP',
        index: i, distance: gap, omitted: frames.length - i } };
  }
  return { frames, sampleBreak: null };
}

export function sectionGateLayout(segment, runtimeSection, { afterFinal = false } = {}) {
  const nativeFrames = runtimeSection ? runtimeSection.frames.map(f => vec(f.position)) : segment.frames3d;
  const edges = input => input.map(edge => {
    const points = edge.gate.triangles3d ?? edge.gate.triangles.flat().map(vec);
    return { edge, points, normal: vec(edge.gate.normal) };
  });
  const entries = edges(runtimeSection?.incoming ?? segment.entryGates);
  const exits = edges(runtimeSection?.outgoing ?? segment.exitGates);
  const samples = sectionDisplaySamples(nativeFrames, entries, exits);
  const heights = samples.frames.map(p => p[1]);
  const low = Math.min(...heights), high = Math.max(...heights);
  for (const gate of [...entries, ...exits]) {
    const gateLow = Math.min(...gate.points.map(p => p[1]));
    const gateHigh = Math.max(...gate.points.map(p => p[1]));
    // A disjoint height interval is a diagnostic, not proof of a teleport.
    gate.remote = gateLow > high + 4 || gateHigh < low - 4;
    gate.heightGap = Math.max(0, gateLow - high, low - gateHigh);
  }
  // A finish run-off can span multiple native sections before the remote link.
  // Require an explicit final entry OR graph-proven post-final context; height
  // alone must never release boundaries on an ordinary racing/warp section.
  const finishTail = entries.length === 1 && exits.length === 1 &&
    (entries[0].edge.gate.final === true || afterFinal) && !entries[0].remote && exits[0].remote;
  return { ...samples, nativeFrames, entries, exits, finishTail };
}

export function analyzeRouteTopology(sections, firstSection) {
  const reachable = new Set(), visit = [firstSection];
  while (visit.length) {
    const index = visit.pop();
    if (reachable.has(index) || !sections[index]) continue;
    reachable.add(index);
    for (const edge of sections[index].outgoing) visit.push(edge.section);
  }
  const finalEdges = [];
  sections.forEach((section, from) => {
    for (const edge of section.outgoing)
      if (edge.gate.final) finalEdges.push({ from, to: edge.section, name: edge.gate.name });
  });
  // The graph includes the pre-start staging area and can explicitly close a
  // point-to-point race. Stop at the start rather than labeling the racing lap.
  const afterFinal = new Set(), pending = finalEdges.map(edge => edge.to);
  while (pending.length) {
    const index = pending.pop();
    if (index === firstSection || afterFinal.has(index) || !sections[index]) continue;
    afterFinal.add(index);
    for (const edge of sections[index].outgoing)
      if (!edge.gate.final) pending.push(edge.section);
  }
  return { finalEdges, afterFinal, reachable };
}
