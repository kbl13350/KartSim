// A directed route diagram, independent of map names, display numbering and XZ geometry.
// Remove only DFS back-edges for ranking; retain every original edge in the diagram.
export function layoutSectionTopology(reference, roles) {
  const nodes = reference.segments.map(segment => ({
    id: segment.id, label: segment.id.split(':').at(-1),
    start: segment.id === reference.startSegment,
    reachable: roles.reachable.has(segment.sectionIds[0]),
    afterFinal: roles.afterFinal.has(segment.sectionIds[0]),
    incoming: [], outgoing: [], rank: 0, lane: 0,
  }));
  const byId = new Map(nodes.map(node => [node.id, node]));
  const bySection = new Map(reference.segments.flatMap(segment =>
    segment.sectionIds.map(index => [index, segment.id])));
  const edges = reference.edges.map((edge, index) => {
    const from = byId.get(edge.from), to = byId.get(edge.to);
    if (!from || !to) throw new Error(`拓扑连接指向未知分段：${edge.from} → ${edge.to}`);
    const segment = reference.segments.find(item => item.id === edge.from);
    const nativeEdge = segment.exitGates.find(item => bySection.get(item.section) === edge.to &&
      item.gate.name === edge.gate.name);
    if (!nativeEdge) throw new Error(`拓扑连接与原始出口不一致：${edge.from} → ${edge.to}`);
    const result = { from: from.id, to: to.id, index, back: false,
      final: edge.gate.final === true, gate: edge.gate.name,
      afterFinal: from.afterFinal && !edge.gate.final };
    from.outgoing.push(result);
    to.incoming.push(result);
    return result;
  });

  const colors = new Map();
  function visit(node) {
    colors.set(node.id, 1);
    for (const edge of node.outgoing) {
      const next = byId.get(edge.to);
      if (colors.get(next.id) === 1) edge.back = true;
      else if (!colors.has(next.id)) visit(next);
    }
    colors.set(node.id, 2);
  }
  const start = byId.get(reference.startSegment);
  if (!start) throw new Error('拓扑图缺少起点');
  visit(start);
  for (const node of nodes) if (!colors.has(node.id)) visit(node);

  const degree = new Map(nodes.map(node => [node.id, node.incoming.filter(edge => !edge.back).length]));
  const queue = nodes.filter(node => degree.get(node.id) === 0), order = [];
  for (let i = 0; i < queue.length; i++) {
    const node = queue[i];
    order.push(node);
    for (const edge of node.outgoing.filter(edge => !edge.back)) {
      const next = byId.get(edge.to);
      next.rank = Math.max(next.rank, node.rank + 1);
      degree.set(next.id, degree.get(next.id) - 1);
      if (degree.get(next.id) === 0) queue.push(next);
    }
  }
  // Average incoming lanes at a merge; preserve each branch's lane until it rejoins.
  // Process complete ranks so collision adjustments propagate to later children.
  const layers = new Map();
  for (const node of order) {
    const key = `${node.reachable}:${node.rank}`;
    if (!layers.has(key)) layers.set(key, []);
    layers.get(key).push(node);
  }
  for (const layer of [...layers.values()].sort((a, b) => a[0].rank - b[0].rank)) {
    for (const node of layer) {
      const incoming = node.incoming.filter(edge => !edge.back);
      node.lane = incoming.length ? incoming.reduce((sum, edge) => {
        const parent = byId.get(edge.from);
        const siblings = parent.outgoing.filter(item => !item.back);
        return sum + parent.lane + siblings.indexOf(edge) - (siblings.length - 1) / 2;
      }, 0) / incoming.length : 0;
    }
    layer.sort((a, b) => a.lane - b.lane);
    const center = layer.reduce((sum, node) => sum + node.lane, 0) / layer.length;
    for (let i = 1; i < layer.length; i++) layer[i].lane = Math.max(layer[i].lane, layer[i - 1].lane + 1);
    const shift = center - layer.reduce((sum, node) => sum + node.lane, 0) / layer.length;
    for (const node of layer) node.lane += shift;
  }
  const main = nodes.filter(node => node.reachable), remnants = nodes.filter(node => !node.reachable);
  const minLane = Math.min(0, ...nodes.map(node => node.lane));
  const maxLane = Math.max(0, ...nodes.map(node => node.lane));
  const width = Math.max(206, (maxLane - minLane) * 78 + 128);
  const xOffset = (width - (maxLane - minLane) * 78) / 2;
  const mainBottom = Math.max(0, ...main.map(node => node.rank)) * 44 + 62;
  const remnantTop = mainBottom + 56;
  for (const node of nodes) {
    node.x = xOffset + (node.lane - minLane) * 78;
    node.y = (node.reachable ? 32 : remnantTop + 40) + node.rank * 44;
  }
  // Back-edges use distinct outside lanes and remain selectable through their endpoints.
  let backLane = 0;
  for (const edge of edges) {
    const from = byId.get(edge.from), to = byId.get(edge.to);
    if (edge.back) {
      edge.returnX = 12 + backLane++ * 9;
      edge.path = `M ${from.x - 29} ${from.y} H ${edge.returnX} V ${to.y} H ${to.x - 33}`;
    } else {
      const turnY = to.y - 25;
      edge.path = `M ${from.x} ${from.y + 13} V ${turnY} Q ${from.x} ${turnY + 5} ${(from.x + to.x) / 2} ${turnY + 5} T ${to.x} ${to.y - 17}`;
    }
  }
  return { nodes, edges, width, remnantTop: remnants.length ? remnantTop : null,
    height: Math.max(...nodes.map(node => node.y)) + 52 };
}

const SVG = 'http://www.w3.org/2000/svg';
let nextMount = 0;
function svgElement(document, tag, attributes = {}, text) {
  const item = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attributes)) item.setAttribute(key, String(value));
  if (text !== undefined) item.textContent = text;
  return item;
}

export function mountSectionTopology(container, summary, reference, roles, onSelect) {
  const element = (tag, attributes, text) => svgElement(container.ownerDocument, tag, attributes, text);
  const arrowId = `topology-arrow-${++nextMount}`;
  const graph = layoutSectionTopology(reference, roles);
  const svg = element('svg', { class: 'topology-svg', width: graph.width, height: graph.height,
    viewBox: `0 0 ${graph.width} ${graph.height}`, role: 'group', 'aria-label': `${reference.track} 分段连接图` });
  const defs = element('defs');
  const marker = element('marker', { id: arrowId, viewBox: '0 0 8 8', refX: 7, refY: 4,
    markerWidth: 5, markerHeight: 5, orient: 'auto-start-reverse' });
  marker.append(element('path', { d: 'M 0 0 L 8 4 L 0 8 Z', fill: 'context-stroke' }));
  defs.append(marker);
  svg.append(defs);
  const edgeElements = new Map(), nodeElements = new Map();
  const byId = new Map(graph.nodes.map(node => [node.id, node]));
  for (const edge of graph.edges) {
    const group = element('g', { class: `topology-edge${edge.back ? ' back' : ''}${edge.final ? ' finish' : ''}${edge.afterFinal ? ' after-final' : ''}`,
      'data-from': edge.from, 'data-to': edge.to, 'data-final': edge.final, 'data-back': edge.back });
    group.append(element('title', {}, `${byId.get(edge.from).label} → ${byId.get(edge.to).label}${edge.gate ? ` · ${edge.gate}` : ''}${edge.final ? ' · 终点 final=true' : ''}${edge.afterFinal ? ' · 终点后拓扑衔接，不代表路面连续' : ''}`));
    group.append(element('path', { d: edge.path, 'marker-end': `url(#${arrowId})` }));
    const from = byId.get(edge.from), to = byId.get(edge.to);
    if (edge.final) group.append(element('text', { x: from.x + 10, y: (from.y + to.y) / 2 + 3 }, '终点'));
    if (edge.back) group.append(element('text', { x: edge.returnX + 5, y: from.y + 29 }, `↶ 回到 ${to.label}`));
    svg.append(group);
    edgeElements.set(edge.index, group);
  }
  if (graph.remnantTop !== null) {
    svg.append(element('line', { class: 'topology-separator', x1: 12, x2: graph.width - 12,
      y1: graph.remnantTop - 10, y2: graph.remnantTop - 10 }));
    svg.append(element('text', { class: 'topology-remnant-label', x: 16, y: graph.remnantTop + 9 }, '不可达残留 · 与起点不连通'));
  }
  for (const node of graph.nodes) {
    const role = !node.reachable ? '不可达残留' : node.start ? '起点' : node.afterFinal ? '终点后'
      : node.outgoing.length > 1 ? '分流' : node.incoming.length > 1 ? '汇流' : '路线段';
    const group = element('g', { class: `topology-node${!node.reachable ? ' unreachable' : ''}${node.afterFinal ? ' after-final' : ''}`,
      transform: `translate(${node.x},${node.y})`, role: 'button', tabindex: 0,
      'aria-label': `${node.label} · ${role} · ${node.incoming.length} 入 / ${node.outgoing.length} 出`,
      'aria-current': false, 'data-node': node.id });
    group.append(element('title', {}, `${node.label} · ${role}\n前驱：${node.incoming.map(edge => byId.get(edge.from).label).join('、') || '无'}\n后继：${node.outgoing.map(edge => byId.get(edge.to).label).join('、') || '无'}`));
    group.append(element('rect', { x: -29, y: -13, width: 58, height: 26, rx: 6 }));
    group.append(element('text', { 'text-anchor': 'middle', y: 4 }, node.label));
    if (node.start) group.append(element('text', { class: 'topology-badge', x: 37, y: 4 }, '起点'));
    group.addEventListener('click', () => onSelect(node.id));
    group.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onSelect(node.id); }
    });
    svg.append(group);
    nodeElements.set(node.id, group);
  }
  container.replaceChildren(svg);
  let selected;
  function locate() {
    const node = byId.get(selected);
    if (!node) return;
    container.scrollTop = Math.max(0, node.y - container.clientHeight / 2);
    container.scrollLeft = Math.max(0, node.x - container.clientWidth / 2);
  }
  return {
    locate,
    dispose() { svg.remove(); nodeElements.clear(); edgeElements.clear(); },
    select(id) {
      selected = id;
      for (const [key, item] of nodeElements) item.setAttribute('aria-current', String(key === id));
      for (const edge of graph.edges) edgeElements.get(edge.index).classList.toggle('connected', edge.from === id || edge.to === id);
      const node = byId.get(id);
      const role = !node.reachable ? '不可达残留' : node.afterFinal ? '终点后' : node.start ? '起点'
        : node.outgoing.length > 1 ? '分流' : node.incoming.length > 1 ? '汇流' : '路线段';
      summary.textContent = `${node.label} · ${role} · ${node.incoming.length} 入 / ${node.outgoing.length} 出`;
      locate();
    },
  };
}
