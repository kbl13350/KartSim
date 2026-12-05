// JSON-serializable diagnostics; findings are evidence limits, not certification.
export function createDiagnosticReport() {
  const records = new Map();
  const add = ({ code, severity = 'warning', message, sections = [], stage = 'surface' }) => {
    const key = JSON.stringify([code, severity, message, stage]);
    if (!records.has(key)) records.set(key, { code, severity, stage, message, sections: new Set() });
    for (const id of sections) records.get(key).sections.add(id);
  };
  const snapshot = () => [...records.values()].map(r => ({ ...r, sections: [...r.sections] }));
  return { add, snapshot };
}

export function auditSectionSurface(report, segment, layout, surface, reachable) {
  const add = (code, severity, message) => report.add({ code, severity, message, sections: [segment.id] });
  if (layout.sampleBreak) add('REMOTE_SAMPLE_JUMP', 'skip', '隔离远离两端检查门的长距离采样突跳；完整原始数据仍可查看。');
  if (!layout.entries.length || !layout.exits.length)
    add('INCOMPLETE_GATE_BOUNDARY', 'skip', '缺少入口或出口边界，保留原始路线但不猜测路面区间。');
  if (!layout.finishTail && [...layout.entries, ...layout.exits].some(g => g.remote))
    add('REMOTE_GATE_UNCLASSIFIED', 'warning', '检查门与本地采样高度分离；未将拓扑相邻认定为连续可驾驶路面。');
  if (!reachable) add('UNREACHABLE_SECTION', 'skip', '保留原始不可达节点，不分配可驾驶路面。');
  else if (surface.skipped) add(surface.skipped, 'skip', '本段路面估算已跳过；保留原生场景和路线数据。');
  else if (!surface.points.length) add('SURFACE_EMPTY', 'warning', '未围出可确认的局部路面；不将其解释为没有道路。');
  if (surface.alternateIslands) add('ALTERNATE_SURFACE_CANDIDATE', 'warning', '独立碰撞面或断续面组对应有限进出口；仅显示候选旁路，通行和分段归属未确认。');
  if (surface.candidateRoutes?.length) add('INTERRUPTED_ALTERNATE_CANDIDATE', 'warning', '发现由多个真实碰撞面组组成的断续旁路候选；虚线仅表示断口关系，未验证跳跃，不生成实体路面或原生拓扑边。');
  if (surface.candidateSearchSkipped) add(surface.candidateSearchSkipped, 'skip', '断续旁路候选搜索超出预算；保留原确认覆盖与连续候选。');
  if (surface.envelopeSearchSkipped) add(surface.envelopeSearchSkipped, 'warning',
    surface.envelopeSearchSkipped === 'SURFACE_ENVELOPE_AMBIGUOUS'
      ? '连通路面触及局部搜索边界；弯道或分支不自动向邻路扩张，保留原估算，边界外不代表不可走。'
      : '连通路面仍触及局部搜索边界或扩张超出预算；保留上次成功覆盖，不将边界外解释为不可走。');
  if (surface.guideExtended) add('SURFACE_GUIDE_EXTENDED', 'warning', '原始采样较短，显示估算延伸到出口；未改变原始采样或段长。');
  if (surface.endpointCapped) add('POST_FINISH_REMOTE_LINK', 'info', '终点后的远端拓扑衔接不作为连续路面，使用本地采样末端裁切。');
  if (layout.entries.length > 1 || layout.exits.length > 1)
    add('BRANCH_SURFACE_ESTIMATE', 'warning', '分流/汇流路面使用检查门区域并集估算，前后继仍保留真实拓扑。');
}

export function auditNativeRuntime(report, runtime) {
  report.add({ code: 'ESTIMATED_SURFACE_OWNERSHIP', severity: 'info', stage: 'runtime',
    message: '几何高亮为估算；成功加载不等于该地图全部通过验证，不模拟车辆跳跃、机关或落点。' });
  if (runtime.movingRoadTriangles?.length || runtime.deferredRoadTriangles?.length)
    report.add({ code: 'DYNAMIC_ROAD_NOT_SIMULATED', stage: 'runtime',
      message: `动态/延后路面 ${runtime.movingRoadTriangles?.length ?? 0}/${runtime.deferredRoadTriangles?.length ?? 0} 面；固定动画时刻下的静态估算可能不完整。` });
  for (const [name, items] of [['roadIssues', runtime.roadIssues], ['runtimeIssues', runtime.runtimeIssues]]) {
    if (items?.length) report.add({ code: 'NATIVE_RUNTIME_ISSUES', stage: 'runtime',
      message: `原生加载器 ${name} 报告 ${items.length} 项：${items.slice(0, 3).map(i => i.reason || i.message || '未说明原因').join('；')}` });
  }
}
