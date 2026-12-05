import {
  Box3, BufferGeometry, Color, DoubleSide, EdgesGeometry, Float32BufferAttribute,
  Group, Line, LineBasicMaterial, LineDashedMaterial, LineSegments, Matrix4, Mesh, MeshBasicMaterial,
  PerspectiveCamera, Points, PointsMaterial, Raycaster, Scene, Spherical, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Tr } from '@game/generated/library.js';
import { ha, e4, yo, jm } from '@game/generated/formats.js';
import { ul } from '@game/generated/vehicle.js';
import { _L, kv } from '@game/generated/world.js';
import { installWorldOverrides } from '@game/world/install.ts';
import { disposeTrackWorld } from '@game/world/dispose.ts';
import { sectionBounds, segmentLabel, validateReference } from './section-data.mjs';
import { buildSectionSurface, constrainSurfaceByWalls } from './section-surface.mjs';
import { analyzeRouteTopology, sectionGateLayout } from './section-route.mjs';
import { mountSectionTopology } from './section-topology.mjs';
import { createRuntimeReference } from './section-runtime.mjs';
import { resolveViewerTrack } from './section-catalog.mjs';
import { createDiagnosticReport, auditSectionSurface, auditNativeRuntime } from './section-diagnostics.mjs';
import { abortError } from './section-service.mjs';
import { createWallIndex } from './section-walls.mjs';
import { createRampJumpAnalyzer } from './section-jumps.mjs';
import { auditWallCoverage } from './section-coverage-audit.mjs';
import { processSections } from './section-work.mjs';
import { createWallEditor } from './wall-editor.mjs';

export function createSectionViewer({ root, signal, emit = () => {} }) {
const document = root.ownerDocument ?? root, window = document.defaultView;
const $ = id => root.querySelector(`#${id}`);
const cleanups = [];
let stopped = false, disposed = false, frameHandle = null, resizeObserver, debug;
function listen(target, type, listener, options) {
  target.addEventListener(type, listener, options);
  cleanups.push(() => target.removeEventListener(type, listener, options));
}
function assertActive() { if (stopped || signal?.aborted) throw abortError(); }
function stop() {
  stopped = true;
  if (frameHandle !== null) window.cancelAnimationFrame(frameHandle);
  frameHandle = null;
}
if (signal) listen(signal, 'abort', stop, { once: true });
let TRACK;
const TICK = 10000; // Freeze scenery animation while inspecting a segment.
const CAMERA_TRANSITION_MS = 650;
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
const PALETTE = ['#36b6b5', '#5293d8', '#ab83cf', '#de8a76', '#c5ad4f', '#73aa68'];
let reference, map, world, renderer, camera, controls, scene, overlay;
let triangles = [], selected, selectedBounds, view = 'overview', renderNeeded = true;
let renderedFrames = 0, lastDrawCalls = 0, lastGameTriangles = 0;
let renderedWidth = 0, renderedHeight = 0;
let sliceCeiling = Infinity;
let selectionMesh, candidateMesh, selectedSurface, routeTopology, selectedGateLayout, topologyView;
let cameraTransition;
let viewerCatalog, loadingStage = 'catalog';
let wallIndex, wallPromise, wallReady = false, wallUpdating = false, wallEditor;
let jumpAnalyzer, selectedJumps = { routes: [], patches: [], skipped: null };
const diagnostics = createDiagnosticReport();
const report = () => ({ track: TRACK, stage: loadingStage, modelPath: map?.path,
  provenance: reference?.provenance ? structuredClone(reference.provenance) : null, issues: diagnostics.snapshot() });
const surfaceCache = new Map();
const pickMeshes = new Map();
const wallSurfaceCache = new Map(), wallPickMeshes = new Map();
const wallsActive = () => wallReady && $('walls').checked;
const sliceUniforms = {
  viewerSliceEnabled: { value: false },
  viewerSliceCeiling: { value: 0 },
  viewerInverseViewProjection: { value: new Matrix4() },
  viewerDrawingSize: { value: new Vector2() },
};
const meshes = new Map(), buttons = new Map(), segmentIndex = new Map();
const markers = new Group();
const raycaster = new Raycaster();
const pointer = new Vector2();
const viewport = $('viewport');

function progress(title, detail = '') {
  assertActive();
  $('load-title').textContent = title;
  $('load-detail').textContent = detail;
  emit('progress', { stage: loadingStage, title, detail });
}

function renderDiagnostics() {
  const issues = diagnostics.snapshot();
  $('diagnostics-summary').textContent = `加载诊断 · ${viewerCatalog?.tracks.length ?? 0} 个可选地图 · ` +
    `${issues.filter(i => i.severity === 'warning').length} 类提示 · ${issues.filter(i => i.severity === 'skip').length} 类跳过` +
    (issues.some(i => i.severity === 'fatal') ? ' · 载入错误' : '');
  const list = $('diagnostics-list');
  list.replaceChildren();
  for (const issue of issues) {
    const item = document.createElement('li');
    const label = { fatal: '错误', skip: '跳过', warning: '提示', info: '说明' }[issue.severity];
    const text = document.createElement('span');
    text.textContent = `${label} [${issue.code}] ${issue.message}`;
    item.append(text);
    for (const id of issue.sections.slice(0, 12)) {
      const button = document.createElement('button');
      button.type = 'button'; button.textContent = segmentLabel(id);
      button.disabled = !buttons.has(id) || !selectionMesh;
      button.addEventListener('click', () => selectSegment(id, true, 'diagnostic'));
      item.append(button);
    }
    if (issue.sections.length > 12) item.append(` 等 ${issue.sections.length} 段（完整列表见只读报告）`);
    list.append(item);
  }
  emit('diagnostics', { stage: loadingStage, issues });
}

function isVisible(object) {
  for (let o = object; o; o = o.parent) if (!o.visible) return false;
  return true;
}

function isSliceActive() {
  return view === 'section' && $('slice').checked &&
    !(selectedGateLayout?.finishTail && $('remote-gates').checked);
}

function geometryFor(points) {
  const geometry = new BufferGeometry();
  geometry.setAttribute('position', new Float32BufferAttribute(points.flat(), 3));
  geometry.computeBoundingSphere();
  return geometry;
}

function enableHeightSlice(material) {
  // The game uses custom shaders, so Three's built-in clipping chunks are absent.
  // Reconstruct world height from depth; this affects only this viewer's GPU draws.
  const original = material.onBeforeCompile;
  const cacheKey = material.customProgramCacheKey();
  material.onBeforeCompile = function(shader, renderer) {
    original.call(this, shader, renderer);
    Object.assign(shader.uniforms, sliceUniforms);
    // RawShaderMaterial may declare its default precision later in the source.
    // Our prepended uniforms must therefore specify their own float precision.
    shader.fragmentShader = `uniform bool viewerSliceEnabled;
      uniform highp float viewerSliceCeiling;
      uniform highp mat4 viewerInverseViewProjection;
      uniform highp vec2 viewerDrawingSize;\n` + shader.fragmentShader.replace(
      /void\s+main\s*\(\s*(?:void)?\s*\)\s*\{/,
      `void main() {
        if (viewerSliceEnabled) {
          vec4 viewerWorld = viewerInverseViewProjection * vec4(
            gl_FragCoord.xy / viewerDrawingSize * 2.0 - 1.0, gl_FragCoord.z * 2.0 - 1.0, 1.0);
          if (viewerWorld.y / viewerWorld.w > viewerSliceCeiling) discard;
        }`,
    );
  };
  material.customProgramCacheKey = () => `${cacheKey}:viewer-height-slice-v2`;
  material.needsUpdate = true;
}

async function buildRoadOverlay() {
  const groups = new Map();
  const livePartition = reference.surfacePartition.method === 'runtime-gate-clipped';
  // Both data sources use the same generic local-surface estimator for selection.
  await processSections(reference.segments, segment => {
    const reachable = routeTopology.reachable.has(segment.sectionIds[0]);
    const context = { afterFinal: routeTopology.afterFinal.has(segment.sectionIds[0]) };
    const layout = sectionGateLayout(segment, map.data.sections[segment.sectionIds[0]], context);
    let surface = { patches: [], points: [], sourceTriangleCount: 0, area: 0, guideExtended: false, endpointCapped: false };
    if (reachable) {
      try { surface = buildSectionSurface(segment, triangles, map.data.sections[segment.sectionIds[0]], context); }
      catch (error) {
        surface.skipped = 'SURFACE_ESTIMATION_FAILED';
        diagnostics.add({ code: surface.skipped, severity: 'skip', message: String(error.message), sections: [segment.id] });
      }
    }
    if (surface.points.length > 100000 || (surface.candidatePatches?.length ?? 0) > 10000)
      surface = { patches: [], points: [], sourceTriangleCount: 0, area: 0,
        guideExtended: false, endpointCapped: false, skipped: 'SURFACE_VERTEX_BUDGET' };
    auditSectionSurface(diagnostics, segment, layout, surface, reachable);
    surfaceCache.set(segment.id, surface);
    if (livePartition) groups.set(segment.id, surface.points);
  }, { assertActive, maxBatch: 8, onProgress: (done, total) =>
    progress('正在估算分段路面', `${done} / ${total} · 不确定部分将列入加载诊断`) });
  reference.surfacePartition.patches.forEach((patch, index) => {
    const id = patch.segmentId ?? null;
    if (!groups.has(id)) groups.set(id, []);
    const t = triangles[index];
    // Use live full-precision collision vertices; JSON supplies only estimated ownership.
    groups.get(id).push(...[t.a, t.b, t.c].map(p => [p.x, p.y, p.z]));
  });
  for (const [id, points] of groups) {
    const material = new MeshBasicMaterial({
      color: id ? PALETTE[segmentIndex.get(id) % PALETTE.length] : '#94a8aa',
      side: DoubleSide, transparent: true, opacity: 0.25, depthWrite: false,
      polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3,
    });
    enableHeightSlice(material);
    const mesh = new Mesh(geometryFor(points), material);
    mesh.userData.segmentId = id;
    mesh.renderOrder = id ? 2 : 1;
    meshes.set(id, mesh);
    overlay.add(mesh);
  }
  const selectionMaterial = new MeshBasicMaterial({
    color: '#ffb638', side: DoubleSide, transparent: true, opacity: 0.78, depthWrite: false,
    polygonOffset: true, polygonOffsetFactor: -5, polygonOffsetUnits: -5,
  });
  enableHeightSlice(selectionMaterial);
  for (const segment of reference.segments) {
    const surface = surfaceCache.get(segment.id);
    const pickMesh = new Mesh(geometryFor(surface.points), selectionMaterial);
    pickMesh.userData.segmentId = segment.id;
    pickMeshes.set(segment.id, pickMesh);
  }
  selectionMesh = new Mesh(pickMeshes.get(reference.startSegment).geometry, selectionMaterial);
  selectionMesh.renderOrder = 4;
  overlay.add(selectionMesh);
  const candidateMaterial = new MeshBasicMaterial({ color: '#df7900', wireframe: true,
    transparent: true, opacity: .88, depthTest: false, depthWrite: false });
  enableHeightSlice(candidateMaterial);
  candidateMesh = new Mesh(geometryFor([]), candidateMaterial);
  candidateMesh.renderOrder = 5;
  overlay.add(candidateMesh);
  overlay.add(markers);
  if ($('walls').checked) await prepareWallSurfaces();
}

async function prepareWallSurfaces() {
  if (wallReady) return;
  if (wallPromise) return wallPromise;
  wallUpdating = true;
  wallPromise = (async () => {
    wallIndex ??= createWallIndex(map.data.collisionTriangles);
    await processSections(reference.segments, segment => {
      const original = surfaceCache.get(segment.id);
      let surface;
      try {
        surface = constrainSurfaceByWalls(original, segment, wallIndex, map.data.sections[segment.sectionIds[0]],
          { afterFinal: routeTopology.afterFinal.has(segment.sectionIds[0]) });
      } catch (error) {
        surface = { ...original, wallConstraintSkipped: 'WALL_ESTIMATE_FAILED' };
        diagnostics.add({ code: surface.wallConstraintSkipped, severity: 'skip', stage: 'walls',
          message: error.message, sections: [segment.id] });
      }
      if (surface.wallConstraintSkipped) diagnostics.add({ code: surface.wallConstraintSkipped,
        severity: 'skip', stage: 'walls', sections: [segment.id],
        message: '本段墙体约束跳过，保留原覆盖；不将计算失败解释为没有可走道路。' });
      if (surface.wallNarrowConnections) diagnostics.add({ code: 'WALL_NARROW_CONNECTION',
        severity: 'warning', stage: 'walls', sections: [segment.id],
        message: '存在仅靠窄面片连接的区域：墙体模式以 0.25 m 面片支撑阈值保留细条边缘但不经其扩散；窄连接通行未确认，阈值不是车辆净宽。' });
      if (!surface.wallConstraintSkipped) {
        const layout=sectionGateLayout(segment,map.data.sections[segment.sectionIds[0]],
          {afterFinal:routeTopology.afterFinal.has(segment.sectionIds[0])});
        surface.wallCoverageAudit=auditWallCoverage(original,surface,layout.frames);
        for (const code of surface.wallCoverageAudit.issues) diagnostics.add({code,
          severity:code==='WALL_AUDIT_SAMPLE_BUDGET'?'skip':'warning',stage:'walls',sections:[segment.id],
          message:code==='WALL_GUIDE_COVERAGE_LOSS'
            ? `墙体约束后有 ${surface.wallCoverageAudit.lost.length} 个原导引线采样失去路面支撑；需要复核，未自动越过障碍补面。`
            : '墙体覆盖自检发现异常或超过采样预算；本段需要复核，不据此认定可通行。'});
      }
      wallSurfaceCache.set(segment.id, surface);
      const geometry = surface.points === original.points || surface.wallConstraintSkipped
        ? pickMeshes.get(segment.id).geometry : geometryFor(surface.points);
      const mesh = new Mesh(geometry, pickMeshes.get(segment.id).material);
      mesh.userData.segmentId = segment.id;
      wallPickMeshes.set(segment.id, mesh);
    }, { assertActive, onProgress: (done, total) =>
      progress('正在计算墙体约束（试验）', `${done} / ${total} · 原始覆盖保留，可关闭开关恢复`) });
    assertActive(); wallReady = true;
  })().catch(error => {
    // A failed/aborted batch must not retain a rejected promise or partial GPU
    // geometry. The original cache and shared selection material stay owned by
    // the scene; a later explicit enable can retry from that original cache.
    for (const [id, mesh] of wallPickMeshes) {
      if (mesh.geometry !== pickMeshes.get(id)?.geometry) mesh.geometry.dispose();
    }
    wallPickMeshes.clear(); wallSurfaceCache.clear(); wallPromise = null;
    throw error;
  }).finally(() => { wallUpdating = false; });
  return wallPromise;
}

async function changeWallMode() {
  try {
    if ($('walls').checked && !wallReady) {
      $('loading').hidden = false; $('loading').classList.remove('waiting', 'error');
      $('choose-map').hidden = true;
      await prepareWallSurfaces();
    }
    assertActive();
    if (selected) selectSegment(selected.id, false);
    $('loading').hidden = true;
    renderDiagnostics();
  } catch (error) {
    if (stopped || signal?.aborted) return;
    $('walls').checked = false;
    diagnostics.add({ code: 'WALL_ESTIMATE_FAILED', severity: 'skip', stage: 'walls', message: error.message });
    if (selected) selectSegment(selected.id, false);
    $('loading').hidden = true; renderDiagnostics();
  }
}

function clearMarkers() {
  for (const object of [...markers.children]) {
    markers.remove(object);
    object.geometry?.dispose();
    object.material?.dispose();
  }
}

function gateMarker(gate, color, remote = false) {
  const geometry = geometryFor(gate.triangles3d);
  const mesh = new Mesh(geometry, new MeshBasicMaterial({
    color, opacity: 0.17, transparent: true, side: DoubleSide, depthWrite: false,
  }));
  mesh.renderOrder = 5;
  mesh.userData.gate = true;
  mesh.userData.remoteGate = remote;
  markers.add(mesh);
  const edges = new LineSegments(new EdgesGeometry(geometry), new LineBasicMaterial({
    color, transparent: true, opacity: 0.95, depthTest: true, depthWrite: false,
  }));
  edges.userData.gate = true;
  edges.userData.remoteGate = remote;
  edges.renderOrder = 6;
  markers.add(edges);
}

function updateAppearance() {
  if (!world) return;
  world.group.visible = $('scenery').checked;
  for (const [id, mesh] of meshes) {
    mesh.material.opacity = !$('scenery').checked ? 0.92 : $('colors').checked ? (id ? 0.25 : 0.06) : 0;
    mesh.visible = mesh.material.opacity > 0;
  }
  for (const marker of markers.children)
    marker.visible = !marker.userData.gate || ($('gates').checked &&
      (!marker.userData.remoteGate || $('remote-gates').checked));
  renderNeeded = true;
}

function selectSegment(id, focus = true, source = 'api') {
  if (stopped) return false;
  const next = reference.segments.find(s => s.id === id);
  if (!next) return false;
  const previousId = selected?.id ?? null;
  selected = next;
  selectedSurface = (wallsActive() ? wallSurfaceCache : surfaceCache).get(id);
  const reachable = routeTopology.reachable.has(selected.sectionIds[0]);
  selectedGateLayout = sectionGateLayout(selected, map.data.sections[selected.sectionIds[0]],
    { afterFinal: routeTopology.afterFinal.has(selected.sectionIds[0]) });
  selectedJumps = { routes: [], patches: [], skipped: null };
  if ($('jumps').checked) {
    try {
      jumpAnalyzer ??= createRampJumpAnalyzer({ segments: reference.segments, triangles,
        surfaces: surfaceCache, collisionTriangles: map.data.collisionTriangles });
      selectedJumps = jumpAnalyzer.analyze(selected);
    } catch (error) {
      selectedJumps = { routes: [], patches: [], skipped: 'JUMP_ANALYSIS_FAILED', error: String(error.message) };
    }
    if (selectedJumps.skipped || selectedJumps.routes.length) {
      diagnostics.add({ code: selectedJumps.skipped ?? 'CROSS_SECTION_JUMP_CANDIDATE',
        severity: selectedJumps.skipped ? 'skip' : 'warning', stage: 'jumps', sections: [id],
        message: selectedJumps.skipped ? `跨段飞跃搜索跳过，保留原覆盖。${selectedJumps.error ?? ''}` :
          '真实坡道与下游路面满足简化点弹道候选；有限点轨迹未碰到静态碰撞面，未验证车辆、速度、检查门通过或游戏物理。' });
      renderDiagnostics();
    }
  }
  selectionMesh.geometry = (wallsActive() ? wallPickMeshes : pickMeshes).get(id).geometry;
  selectionMesh.visible = selectedSurface.points.length > 0;
  const candidatePoints = [];
  for (const patch of [...(selectedSurface.candidatePatches ?? []), ...selectedJumps.patches]) {
    const p = patch.vertices3d;
    for (let i = 1; i + 1 < p.length; i++) candidatePoints.push(p[0], p[i], p[i + 1]);
  }
  candidateMesh.geometry.dispose();
  candidateMesh.geometry = geometryFor(candidatePoints);
  candidateMesh.visible = $('side-surfaces').checked && candidatePoints.length > 0;
  const displayFrames = $('raw-samples').checked ? selectedGateLayout.nativeFrames : selectedGateLayout.frames;
  // Keep focus/height tied to the clipped driving surface, excluding road undersides.
  const includeGate = (_, i) => !selectedGateLayout.finishTail ||
    !selectedGateLayout.exits[i].remote || $('remote-gates').checked;
  selectedBounds = sectionBounds({ ...selected, frames3d: displayFrames,
    exitGates: selected.exitGates.filter(includeGate) }, [], []);
  const visibleSurface = candidateMesh.visible ? [...selectedSurface.points, ...candidatePoints,
    ...selectedJumps.routes.flatMap(r => r.path)] : selectedSurface.points;
  for (const p of visibleSurface) for (let k = 0; k < 3; k++) {
    selectedBounds.min[k] = Math.min(selectedBounds.min[k], p[k]);
    selectedBounds.max[k] = Math.max(selectedBounds.max[k], p[k]);
  }
  const surfaceHeights = visibleSurface.map(p => p[1]);
  const measuredHeights = surfaceHeights.length ? surfaceHeights : displayFrames.map(p => p[1]);
  sliceCeiling = Math.max(...measuredHeights) + 2.5;
  for (const [key, button] of buttons) button.setAttribute('aria-current', String(key === id));
  buttons.get(id)?.scrollIntoView({ block: 'nearest' });
  topologyView.select(id);
  $('selected-id').textContent = segmentLabel(id);
  $('engine-id').textContent = String(selected.sectionIds[0]);
  $('length').textContent = `${selected.length.toFixed(1)} m`;
  $('height-label').textContent = surfaceHeights.length ? candidateMesh.visible ? '路面 / 候选高度范围' : '路面高度范围' : '中心线采样高度';
  $('height').textContent = `${Math.min(...measuredHeights).toFixed(1)} – ${Math.max(...measuredHeights).toFixed(1)} m`;
  $('triangles').textContent = String(selectedSurface.sourceTriangleCount);
  $('selection-note').hidden = selectedSurface.sourceTriangleCount > 0 &&
    !selectedSurface.guideExtended && !selectedSurface.endpointCapped && !selectedSurface.alternateIslands;
  $('selection-note').textContent = selectedSurface.skipped
    ? `本段路面估算已跳过（${selectedSurface.skipped}）；原因见“加载诊断”，可查看原生场景与路线。`
    : selectedSurface.candidateRoutes?.length
    ? `发现 ${selectedSurface.alternateIslands} 组候选旁路，其中 ${selectedSurface.candidateRoutes.length} 组包含断口` +
      `（最大约 ${Math.max(...selectedSurface.candidateRoutes.flatMap(r => r.gaps.map(g => g.horizontalDistance))).toFixed(1)} m）。` +
      '橙色网格为真实碰撞面，虚线仅标出断口关系；跳跃可达性未确认，不添加虚构路面或拓扑边。'
    : selectedSurface.alternateIslands
    ? `发现 ${selectedSurface.alternateIslands} 组独立碰撞面跨过本段进出口，橙色网格为候选旁路；尚未确认跳跃可达性或唯一分段归属，不添加虚构拓扑边。`
    : selectedSurface.sourceTriangleCount === 0
    ? !reachable ? '原始路线图中的不可达残留节点；保留采样与检查门，不分配可驾驶路面。'
      : '当前进出口与局部路线没有围出可确认的路面，已显示真实中心线与进出口。'
    : selectedSurface.endpointCapped
    ? '终点后路面按入口与原始采样末端裁切估算；远端拓扑门不参与本地高亮，未生成跨层连接。'
    : '原始中心线采样未延伸到出口；黄色高亮按进出口和现有路面补全估算，段长仍保留原始采样值。';
  const sampleBreak = selectedGateLayout.sampleBreak;
  $('sample-note').hidden = !sampleBreak;
  $('sample-note').textContent = sampleBreak
    ? `REMOTE_SAMPLE_JUMP：第 ${sampleBreak.index + 1} 个原始采样突跳 ${sampleBreak.distance.toFixed(1)} m，远离本段两端检查门；默认跳过此后 ${sampleBreak.omitted} 个点的连线与聚焦。原始段长未改，可勾选查看完整采样。` : '';
  $('raw-samples-control').hidden = !sampleBreak;
  $('side-surfaces-control').hidden = !selectedSurface.alternateIslands && !selectedJumps.routes.length;
  const jumpNote = $('jump-note');
  jumpNote.replaceChildren();
  jumpNote.hidden = !$('jumps').checked;
  if ($('jumps').checked) {
    jumpNote.append(selectedJumps.skipped ? `跨段飞跃搜索已跳过 [${selectedJumps.skipped}]。` :
      selectedJumps.routes.length ? '跨段飞跃候选：橙色标出真实坡道和落点，虚线为简化弹道；未验证车辆物理或检查门通过。' :
      '本段未找到满足当前坡道、落点和静态碰撞条件的跨段飞跃候选；不代表没有近路。');
    for (const route of selectedJumps.routes) {
      const button = document.createElement('button');
      button.type = 'button'; button.dataset.jumpTarget = route.targetSegment;
      button.textContent = `落点 ${segmentLabel(route.targetSegment)} · ${route.horizontalDistance.toFixed(1)} m`;
      button.title = `仅计算假设：重力 ${route.assumedGravity} m/s²，沿坡切线起跳，水平速度约 ${(route.assumedHorizontalSpeed*3.6).toFixed(0)} km/h，无推进/空气阻力；未运行游戏车辆。`;
      button.addEventListener('click', () => selectSegment(route.targetSegment, true, 'jump-candidate'));
      jumpNote.append(' ',button);
    }
  }
  const index = selected.sectionIds[0];
  const finishIn = selectedGateLayout.entries.find(e => e.edge.gate.final);
  const finishOut = selectedGateLayout.exits.find(e => e.edge.gate.final);
  const afterFinal = routeTopology.afterFinal.has(index);
  const branched = selected.entryGates.length > 1 || selected.exitGates.length > 1;
  $('route-role').textContent = !reachable ? '不可达残留节点' : finishIn ? '末圈终点后区段' : afterFinal ? '终点后 / 起跑前衔接段'
    : branched ? '分流 / 汇流区段'
    : finishOut ? '终点前区段' : '比赛路线段';
  $('route-note').hidden = !finishIn && !finishOut && !afterFinal && !branched;
  $('route-note').textContent = selectedGateLayout.finishTail
    ? `${finishIn ? `入口 ${finishIn.edge.gate.name} 带 final=true，是末圈终点。` : '本段位于显式 final 终点之后。'}远端出口 ${selectedGateLayout.exits[0].edge.gate.name} 的高度与本段相隔 ${selectedGateLayout.exits[0].heightGap.toFixed(1)} m，属于原始路线拓扑衔接。`
    : finishIn ? `入口 ${finishIn.edge.gate.name} 带 final=true；末圈正向通过时触发完赛。`
    : finishOut ? `出口 ${finishOut.edge.gate.name} 带 final=true；末圈正向通过时触发完赛。`
    : branched ? '此处包含多个原始检查门；高亮按可选门区域并集与本段采样估算，前后继可分别选择。'
    : '原始图保留终点后至起点前的衔接区段；拓扑相邻不保证实际路面连续。';
  $('remote-control').hidden = !selectedGateLayout.finishTail;
  // Remote topology inspection needs both height levels visible. Keep the user's
  // slice preference for normal section inspection, and restore it on return.
  $('slice').disabled = selectedGateLayout.finishTail && $('remote-gates').checked;
  $('entry-key').textContent = finishIn ? `入口 ${finishIn.edge.gate.name} · 终点` : '入口 gate';
  $('exit-key').textContent = selectedGateLayout.finishTail ? `远端 ${selectedGateLayout.exits[0].edge.gate.name} · 拓扑出口` :
    finishOut ? `出口 ${finishOut.edge.gate.name} · 终点` : '出口 gate';
  $('connections').textContent = `${selected.predecessors.map(segmentLabel).join(', ')} → ${segmentLabel(id)} → ${selected.successors.map(segmentLabel).join(', ')}`;
  $('previous').disabled = !selected.predecessors.length;
  $('next').disabled = !selected.successors.length;
  const branches = $('branch-choices');
  branches.replaceChildren();
  branches.hidden = !branched;
  for (const [label, targets] of [['前驱', selected.predecessors], ['后继', selected.successors]]) {
    if (targets.length < 2) continue;
    for (const target of targets) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = `${label} ${segmentLabel(target)}`;
      button.addEventListener('click', () => selectSegment(target, true, 'navigation'));
      branches.append(button);
    }
  }
  clearMarkers();
  if (candidateMesh.visible) for (const route of selectedSurface.candidateRoutes ?? []) for (const gap of route.gaps) {
    const line = new Line(geometryFor([gap.from,gap.to]),new LineDashedMaterial({ color:'#e39318',
      dashSize:1.5,gapSize:1,depthTest:false,transparent:true,opacity:.95,depthWrite:false }));
    line.computeLineDistances(); line.renderOrder=7; line.userData.candidateGap=true;
    markers.add(line);
  }
  if (candidateMesh.visible) for (const route of selectedJumps.routes) {
    const line = new Line(geometryFor(route.path), new LineDashedMaterial({ color: '#f48716',
      dashSize: 2, gapSize: 1, depthTest: false, transparent: true, opacity: 1, depthWrite: false }));
    line.computeLineDistances(); line.renderOrder = 8; line.userData.jumpCandidate = true;
    markers.add(line);
    for (const [size,color,order] of [[12,'#ffffff',9],[8,'#f48716',10]]) {
      const ends = new Points(geometryFor([route.from,route.to]), new PointsMaterial({ color,
        size, sizeAttenuation: false, depthTest: false, depthWrite: false }));
      ends.renderOrder = order; markers.add(ends);
    }
  }
  $('wall-note').hidden = !wallsActive();
  if (wallsActive()) {
    const before = surfaceCache.get(id).area, removed = Math.max(0, before-selectedSurface.area);
    $('wall-note').textContent = selectedSurface.wallConstraintSkipped
      ? `墙体约束已跳过 [${selectedSurface.wallConstraintSkipped}]，显示原估算。`
      : `墙体约束试验：${before.toFixed(1)} → ${selectedSurface.area.toFixed(1)} m²，减少 ${removed.toFixed(1)} m²` +
        `（${before ? (removed/before*100).toFixed(1) : '0.0'}%）。紫线为离地 0.05–0.70 m 碰撞障碍带的投影边界（含倾斜面）；非车宽安全区，橙色候选判定保持原样。`;
    if (!selectedSurface.wallConstraintSkipped && selectedSurface.wallSupportWidth) {
      $('wall-note').textContent += ` 连通面片支撑阈值 ${selectedSurface.wallSupportWidth.toFixed(2)} m：细条只作边缘，不作中转。` +
        (selectedSurface.wallNarrowConnections ? '存在未确认的窄连接。' : '');
    }
    const audit=selectedSurface.wallCoverageAudit;
    if (audit?.lost.length) $('wall-note').textContent+=` 警告：${audit.lost.length}/${audit.samples} 个导引线采样失去支撑，需复核。`;
    if (audit?.heightAdjusted.length) $('wall-note').textContent+=' 局部导引线下的重叠底面已移除，支撑转到真实小坡面（高差不超过 0.70 m）。';
    if (selectedSurface.wallSegments?.length) {
      const lines = new LineSegments(geometryFor(selectedSurface.wallSegments.flat()),
        new LineBasicMaterial({ color: '#9344b8', transparent: true, opacity: .9, depthTest: false, depthWrite: false }));
      lines.renderOrder = 7; markers.add(lines);
    }
  }
  if (displayFrames.length > 1) {
    const line = new Line(geometryFor(displayFrames.map(p => [p[0], p[1] + 0.15, p[2]])),
      new LineBasicMaterial({ color: '#ffce5c', depthTest: false, transparent: true, opacity: 0.95 }));
    line.renderOrder = 7;
    markers.add(line);
  }
  for (const edge of selected.entryGates) gateMarker(edge.gate, '#00d8f1');
  selected.exitGates.forEach((edge, i) => gateMarker(edge.gate, '#ff69b4',
    selectedGateLayout.finishTail && selectedGateLayout.exits[i].remote));
  updateAppearance();
  if (focus) focusSelected();
  else {
    cancelCameraTransition();
    if (view === 'section') $('view-name').textContent = `${segmentLabel(selected.id)} · 当前视角`;
  }
  if (previousId !== id) emit('sectionchange', { sectionId: id, previousId, source });
  return true;
}

function cancelCameraTransition() {
  if (!cameraTransition) return;
  controls.maxDistance = Math.max(cameraTransition.maxDistance, camera.position.distanceTo(controls.target));
  cameraTransition = null;
  renderNeeded = true;
}

function advanceCameraTransition(now) {
  if (!cameraTransition) return;
  const motion = cameraTransition;
  const t = reducedMotion.matches ? 1 : Math.min(1, Math.max(0, (now - motion.start) / CAMERA_TRANSITION_MS));
  motion.progress = t;
  const ease = t * t * (3 - 2 * t); // Zero velocity at both ends.
  controls.target.lerpVectors(motion.fromTarget, motion.toTarget, ease);
  motion.offset.setFromSpherical(motion.spherical.set(
    motion.from.radius + (motion.to.radius - motion.from.radius) * ease,
    motion.from.phi + (motion.to.phi - motion.from.phi) * ease,
    motion.from.theta + motion.turn * ease,
  ));
  camera.position.copy(controls.target).add(motion.offset);
  if (t === 1) {
    controls.maxDistance = motion.maxDistance;
    cameraTransition = null;
  }
  renderNeeded = true;
}

function fitBounds(bounds, direction, animate = true) {
  const box = new Box3(new Vector3(...bounds.min), new Vector3(...bounds.max));
  const center = box.getCenter(new Vector3());
  const radius = Math.max(16, box.getSize(new Vector3()).length() / 2);
  const fov = camera.fov * Math.PI / 180;
  const horizontalFov = 2 * Math.atan(Math.tan(fov / 2) * camera.aspect);
  const distance = radius / Math.sin(Math.min(fov, horizontalFov) / 2) * 1.12;
  // Clear OrbitControls' residual pan/rotation without changing the visible pose.
  // Otherwise its damping would keep pushing the camera during the scripted flight.
  const position = camera.position.clone(), target = controls.target.clone();
  controls.enableDamping = false;
  controls.update();
  camera.position.copy(position);
  controls.target.copy(target);
  const offset = direction.normalize().multiplyScalar(distance);
  const from = new Spherical().setFromVector3(position.clone().sub(target));
  const to = new Spherical().setFromVector3(offset);
  const maxDistance = Math.max(6000, distance * 3);
  controls.minDistance = 3;
  // Keep a distant overview in range until the transition finishes zooming in.
  controls.maxDistance = Math.max(maxDistance, from.radius);
  if (animate && !reducedMotion.matches && from.radius > 0) {
    cameraTransition = { start: performance.now(), progress: 0, fromTarget: target,
      toTarget: center, from, to, maxDistance, offset: new Vector3(), spherical: new Spherical(),
      // Orbit along the short arc; avoid a full spin at the -π / +π boundary.
      turn: Math.atan2(Math.sin(to.theta - from.theta), Math.cos(to.theta - from.theta)) };
  } else {
    cameraTransition = null;
    controls.target.copy(center);
    camera.position.copy(center).add(offset);
    controls.maxDistance = maxDistance;
  }
  controls.update();
  controls.enableDamping = true;
  renderNeeded = true;
}

function overview(animate = true) {
  const bounds = new Box3();
  // Frame the route, not the distant auxiliary collision scenery/sea planes.
  for (const segment of reference.segments) {
    const layout = sectionGateLayout(segment, map.data.sections[segment.sectionIds[0]],
      { afterFinal: routeTopology.afterFinal.has(segment.sectionIds[0]) });
    for (const p of layout.frames) bounds.expandByPoint(new Vector3(...p));
    for (const edge of segment.exitGates)
      for (const p of edge.gate.triangles3d) bounds.expandByPoint(new Vector3(...p));
  }
  fitBounds({ min: bounds.min.toArray(), max: bounds.max.toArray() }, new Vector3(1.05, 0.9, 1.25), animate);
  view = 'overview';
  $('view-name').textContent = `全图视角 · ${TRACK}`;
}

function focusSelected() {
  if (!selected) return;
  // Look along the segment, from behind and to the side, while fitting its road/gates.
  const frames = $('raw-samples').checked ? selectedGateLayout.nativeFrames : selectedGateLayout.frames;
  const forward = new Vector3(...frames.at(-1)).sub(new Vector3(...frames[0]));
  forward.y = 0;
  if (forward.lengthSq() < 1) forward.set(0, 0, -1);
  forward.normalize();
  const side = new Vector3(-forward.z, 0, forward.x);
  const direction = forward.multiplyScalar(-0.9).addScaledVector(side, 0.7).add(new Vector3(0, 1, 0));
  fitBounds(selectedBounds, direction);
  view = 'section';
  $('view-name').textContent = `${segmentLabel(selected.id)} · 分段视角`;
}

function renderList() {
  const fragment = document.createDocumentFragment();
  reference.segments.forEach((segment, index) => {
    segmentIndex.set(segment.id, index);
    const button = document.createElement('button');
    button.className = 'section-row';
    button.type = 'button';
    button.style.setProperty('--section-color', PALETTE[index % PALETTE.length]);
    button.dataset.segment = segment.id;
    if (!routeTopology.reachable.has(segment.sectionIds[0])) {
      button.classList.add('unreachable');
      button.title = '原始图中从起点不可达的残留节点，仅供检查';
    }
    const swatch = document.createElement('span');
    swatch.className = 'swatch';
    const name = document.createElement('span');
    name.className = 'section-name';
    name.textContent = segmentLabel(segment.id);
    const length = document.createElement('small');
    length.textContent = `${segment.length.toFixed(0)} m`;
    button.append(swatch, name, length);
    button.addEventListener('click', () => selectSegment(segment.id, true, 'list'));
    fragment.append(button);
    buttons.set(segment.id, button);
  });
  $('sections').append(fragment);
  $('count').textContent = `${reference.segments.length} 段`;
  listen($('search'), 'input', () => {
    const query = $('search').value.trim().toUpperCase();
    for (const [id, button] of buttons) button.hidden = !id.toUpperCase().includes(query);
  });
}

function wireControls() {
  listen($('walls'), 'change', changeWallMode);
  listen($('jumps'), 'change', () => selectSegment(selected.id, false));
  for (const id of ['colors', 'scenery', 'slice', 'gates']) listen($(id), 'change', updateAppearance);
  listen($('remote-gates'), 'change', () => selectSegment(selected.id));
  listen($('raw-samples'), 'change', () => selectSegment(selected.id));
  listen($('side-surfaces'), 'change', () => selectSegment(selected.id));
  listen($('overview'), 'click', () => overview());
  listen($('focus'), 'click', focusSelected);
  listen($('previous'), 'click', () => selectSegment(selected.predecessors[0], true, 'navigation'));
  listen($('next'), 'click', () => selectSegment(selected.successors[0], true, 'navigation'));
  listen(window, 'keydown', event => {
    if ($('mapPickerDialog')?.open || (root !== document && !root.contains(document.activeElement))) return;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) || event.ctrlKey || event.metaKey || event.altKey) return;
    if (wallEditor?.keyDown(event)) { event.preventDefault(); return; }
    if (event.key.toLowerCase() === 'f') focusSelected();
    if (event.key === 'ArrowLeft' && selected.predecessors.length) { event.preventDefault(); selectSegment(selected.predecessors[0], true, 'keyboard'); }
    if (event.key === 'ArrowRight' && selected.successors.length) { event.preventDefault(); selectSegment(selected.successors[0], true, 'keyboard'); }
  });
  listen($('wallEdit'), 'change', () => wallEditor?.setEnabled($('wallEdit').checked));
  let down;
  listen(renderer.domElement, 'pointerdown', event => {
    down = { x: event.clientX, y: event.clientY, button: event.button };
    wallEditor?.pointerDown(event);
  });
  listen(renderer.domElement, 'pointermove', event => { wallEditor?.pointerMove(event); });
  listen(renderer.domElement, 'pointerup', event => {
    if (wallEditor?.pointerUp(event)) return;
    if (!down || down.button !== 0 || Math.hypot(event.clientX - down.x, event.clientY - down.y) > 5) return;
    const rect = renderer.domElement.getBoundingClientRect();
    pointer.set((event.clientX - rect.left) / rect.width * 2 - 1, -(event.clientY - rect.top) / rect.height * 2 + 1);
    raycaster.setFromCamera(pointer, camera);
    // Hit-test the same gate-clipped driving surfaces used for selection, even
    // when background colors are off. A tiny S003 strip must not pick S004.
    const inSlice = hit => !isSliceActive() || hit.point.y <= sliceCeiling;
    const hits = raycaster.intersectObjects([...(wallsActive() ? wallPickMeshes : pickMeshes).values()], false).filter(inSlice);
    if (!hits.length) return;
    const hit = hits[0];
    if ($('scenery').checked) {
      const occluder = raycaster.intersectObject(world.group, true).find(item => isVisible(item.object) && inSlice(item));
      if (occluder && occluder.distance < hit.distance - 0.4) return;
    }
    if (hit.object.userData.segmentId) {
      emit('roadclick', { sectionId: hit.object.userData.segmentId, point: hit.point.toArray() });
      selectSegment(hit.object.userData.segmentId, false, 'road');
    }
  });
}

function renderFrame(now) {
  if (stopped) return;
  frameHandle = window.requestAnimationFrame(renderFrame);
  advanceCameraTransition(now);
  const moved = controls.update();
  if (!renderNeeded && !moved) return;
  renderNeeded = false;
  const width = Math.max(1, viewport.clientWidth), height = Math.max(1, viewport.clientHeight);
  if (width !== renderedWidth || height !== renderedHeight) {
    // Resizing clears a WebGL canvas. Keep resize and redraw in the same frame,
    // including when changing section details makes the viewport taller/shorter.
    renderer.setSize(width, height, false);
    renderedWidth = width;
    renderedHeight = height;
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  }
  camera.updateMatrixWorld();
  sliceUniforms.viewerInverseViewProjection.value.copy(camera.projectionMatrix)
    .multiply(camera.matrixWorldInverse).invert();
  renderer.getDrawingBufferSize(sliceUniforms.viewerDrawingSize.value);
  sliceUniforms.viewerSliceEnabled.value = isSliceActive();
  sliceUniforms.viewerSliceCeiling.value = sliceCeiling;
  map.stageBinding?.beginFrame?.(TICK);
  world.updateRender(TICK, camera, width, height);
  renderer.info.reset();
  renderer.autoClear = false;
  renderer.clear(true, true, true);
  renderer.setTransparentSort(jm);
  if ($('scenery').checked) {
    if (world.skydome) { e4(world.skydome, camera); yo(renderer, () => renderer.render(world.skydome, camera)); }
    e4(scene, camera, false);
    yo(renderer, () => renderer.render(scene, camera));
  }
  lastGameTriangles = renderer.info.render.triangles;
  // A separate pass avoids feeding debug geometry to the game's native sort-key builder.
  renderer.setTransparentSort(null);
  renderer.render(overlay, camera);
  renderer.autoClear = true;
  lastDrawCalls = renderer.info.render.calls;
  renderedFrames++;
  $('metrics').textContent = `${reference.segments.length} sections · ${triangles.length.toLocaleString()} road tris · ${lastDrawCalls} draws`;
}

async function boot(library) {
  assertActive();
  installWorldOverrides(_L);
  loadingStage = 'catalog';
  for (const issue of viewerCatalog.issues) diagnostics.add({ ...issue, stage: 'catalog' });
  diagnostics.add({ code: 'CATALOG_SCOPE', severity: 'info', stage: 'catalog',
    message: '仅列出当前挂载资源中原生目录允许选择的竞速/道具地图；其他游戏模式、缺失模型及元数据未闭合的资源不猜测加载。' });
  renderDiagnostics();
  const choice = resolveViewerTrack(viewerCatalog, TRACK);
  TRACK = choice.id;
  const response = await fetch(`api/sections?track=${encodeURIComponent(TRACK)}`, { signal });
  if (!response.ok) throw new Error(`读取分段数据失败：HTTP ${response.status}`);
  reference = await response.json();
  assertActive();
  loadingStage = 'model';
  progress(`正在装配 ${TRACK}`, '使用游戏原始模型、贴图及渲染流程…');
  const source = {
    importer: new Tr(), toonStageBinding: new ha(), getLibrary: () => library,
    generationValue: () => 1, isGenerationCurrent: () => !stopped && !signal?.aborted,
    requireAsset: path => { const file = library.get(path); if (!file) throw new Error(`缺少资源 ${path}`); return file; },
  };
  map = await new ul(source).loadAssetMap(choice.path, TRACK);
  assertActive();
  loadingStage = 'route';
  if (reference.source === 'runtime') {
    if (reference.track !== TRACK) throw new Error('地图与运行时数据请求不匹配。');
    const digest = await crypto.subtle.digest('SHA-256', await source.requireAsset(map.path).bytes());
    assertActive();
    reference = createRuntimeReference(map.data, { modelPath: map.path,
      sha256: [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('') });
  }
  triangles = validateReference(reference, map.data);
  auditNativeRuntime(diagnostics, map.data);
  // Tall layered courses benefit from a local height slice; this is user-toggleable.
  let routeLow = Infinity, routeHigh = -Infinity;
  for (const segment of reference.segments) for (const p of segment.frames3d) {
    routeLow = Math.min(routeLow, p[1]); routeHigh = Math.max(routeHigh, p[1]);
  }
  $('slice').checked = routeHigh - routeLow > 100;
  const runtimeSource = reference.provenance.source === 'runtime';
  $('model-source').textContent = ` · ${map.data.xmas ? '圣诞版' : '默认版'} · ${runtimeSource ? '运行时分段' : '校验 2D 导出'}`;
  $('model-source').title = `实际模型：${map.path}\n${runtimeSource ? '模型' : '分段导出'} SHA-256：${reference.provenance.sha256}`;
  routeTopology = analyzeRouteTopology(map.data.sections, map.data.firstSection);
  loadingStage = 'render';
  world = new _L(map.data, map.scene, map.renderScene, map.skydome);
  scene = new Scene();
  scene.add(world.group);
  const materials = new Set();
  world.group.traverse(object => {
    if (object.material)
      for (const material of Array.isArray(object.material) ? object.material : [object.material]) materials.add(material);
  });
  for (const material of materials) enableHeightSlice(material);
  // Extend inspection distance so a full-map view is not clipped by driving fog.
  kv(scene, { fog: world.fog, cameraFar: 12000 });
  overlay = new Scene();
  renderer = new WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.outputColorSpace = SRGBColorSpace;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
  renderer.setClearColor(new Color('#b6d2e2'));
  renderer.info.autoReset = false;
  viewport.prepend(renderer.domElement);
  camera = new PerspectiveCamera(48, 1, 0.2, 12000);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.12;
  controls.maxPolarAngle = Math.PI * 0.97;
  controls.addEventListener('change', () => { renderNeeded = true; });
  // A drag, pinch or wheel gesture takes control immediately, at the current pose.
  controls.addEventListener('start', cancelCameraTransition);
  const resize = () => {
    const width = Math.max(1, viewport.clientWidth), height = Math.max(1, viewport.clientHeight);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderNeeded = true;
  };
  resizeObserver = new window.ResizeObserver(resize);
  resizeObserver.observe(viewport);
  resize();
  renderList();
  topologyView = { select() {}, locate() {} };
  try {
    if (reference.segments.length > 1500 || reference.edges.length > 6000) throw new Error('拓扑图超过 1500 节点 / 6000 条边的显示预算。');
    topologyView = mountSectionTopology($('topology-scroll'), $('topology-summary'), reference,
      routeTopology, id => selectSegment(id, true, 'topology'));
  } catch (error) {
    diagnostics.add({ code: 'TOPOLOGY_DISPLAY_SKIPPED', severity: 'skip', stage: 'topology', message: error.message });
    $('topology-summary').textContent = '拓扑图已跳过，仍可使用分段列表。';
  }
  $('topology-locate').disabled = false;
  listen($('topology-locate'), 'click', () => topologyView.locate());
  loadingStage = 'surface';
  await buildRoadOverlay();
  assertActive();
  wallEditor = createWallEditor({ root, camera, renderer, overlay, pickMeshes,
    requestRender: () => { renderNeeded = true; }, fallbackHeight: () => controls.target.y,
    onGizmoDrag: active => { controls.enabled = !active; }, notify: () => {} });
  wallEditor.reset(TRACK);
  wallEditor.setEnabled($('wallEdit').checked);
  wireControls();
  for (const id of ['overview', 'focus']) $(id).disabled = false;
  selectSegment(reference.startSegment, false, 'initial');
  overview(false);
  loadingStage = 'ready';
  renderDiagnostics();
  world.resetRender(TICK, camera, viewport.clientWidth, viewport.clientHeight);
  $('loading').hidden = true;
  // Compact diagnostics for the smoke test; no control over the game/vehicle state.
  debug = {
    snapshot: ({ includeWalls = false, includeCollision = false } = {}) => ({ ...structuredClone(reference),
      ...(includeWalls ? { collisionWalls: (wallIndex ??= createWallIndex(map.data.collisionTriangles)).snapshot() } : {}),
      ...(includeCollision ? { collisionTriangles: map.data.collisionTriangles.map(t => ({
        a: [t.a.x,t.a.y,t.a.z], b: [t.b.x,t.b.y,t.b.z], c: [t.c.x,t.c.y,t.c.z],
        normal: [t.normal.x,t.normal.y,t.normal.z],
        reset: Boolean(t.roadDescriptor?.road?.attributes?.some(a => a.name === 'surface' && a.value === '리셋')),
      })) } : {}) }),
    catalog: () => structuredClone(viewerCatalog),
    report,
    collisionSource: index => {
      const triangle = triangles[index];
      if (!triangle) return null;
      const names = [];
      for (let mesh = triangle.origin?.mesh; mesh; mesh = mesh.parent) names.push(mesh.node.name);
      return { mesh: names, road: structuredClone(triangle.roadDescriptor?.road ?? null) };
    },
    state: () => ({ ready: true, track: TRACK, selected: selected.id, view,
      sectionCount: reference.segments.length, roadTriangles: triangles.length,
      wallConstraintsEnabled: wallsActive(), wallConstraintsReady: wallReady, wallConstraintsComputing: wallUpdating,
      staticWallTriangles: wallIndex?.count ?? 0,
      selectedBeforeWallArea: surfaceCache.get(selected.id).area,
      selectedWallRemovedArea: selectedSurface.wallRemovedArea ?? 0,
      selectedWallFaces: selectedSurface.wallFacesUsed ?? [],
      selectedWallSkipped: selectedSurface.wallConstraintSkipped ?? null,
      selectedWallSupportWidth: selectedSurface.wallSupportWidth ?? 0,
      selectedWallNarrowConnections: selectedSurface.wallNarrowConnections ?? 0,
      selectedWallHeightBand: selectedSurface.wallHeightBand ?? null,
      selectedWallCoverageAudit: selectedSurface.wallCoverageAudit ? structuredClone(selectedSurface.wallCoverageAudit) : null,
      estimatedOwnership: !reference.surfacePartition.exactOwnership,
      selectedTriangleCount: Number($('triangles').textContent),
      selectedFragmentCount: selectedSurface.points.length / 3, selectedSurfaceArea: selectedSurface.area,
      selectedGuideExtended: selectedSurface.guideExtended,
      selectedSampleBreak: selectedGateLayout.sampleBreak,
      selectedDisplayedFrameCount: $('raw-samples').checked ? selectedGateLayout.nativeFrames.length : selectedGateLayout.frames.length,
      selectedAlternateIslands: selectedSurface.alternateIslands ?? 0,
      selectedAlternateTriangles: selectedSurface.alternateSourceTriangles ?? [],
      selectedCandidateRoutes: structuredClone(selectedSurface.candidateRoutes ?? []),
      selectedCandidateSearchSkipped: selectedSurface.candidateSearchSkipped ?? null,
      selectedEnvelopeExpansions: selectedSurface.envelopeExpansions ?? 0,
      selectedEnvelopeSearchSkipped: selectedSurface.envelopeSearchSkipped ?? null,
      jumpAnalysisEnabled: $('jumps').checked,
      selectedJumpRoutes: structuredClone(selectedJumps.routes),
      selectedJumpSkipped: selectedJumps.skipped,
      selectedVisibleJumpArcs: markers.children.filter(o => o.userData.jumpCandidate && o.visible).length,
      selectedVisibleCandidateGaps: markers.children.filter(o => o.userData.candidateGap && o.visible).length,
      selectedCandidatesVisible: candidateMesh.visible,
      selectedSurfaceSkipped: selectedSurface.skipped ?? null,
      selectedEndpointCapped: selectedSurface.endpointCapped,
      selectedAfterFinal: routeTopology.afterFinal.has(selected.sectionIds[0]),
      selectedReachable: routeTopology.reachable.has(selected.sectionIds[0]),
      reachableSectionCount: routeTopology.reachable.size,
      selectedEntryCount: selected.entryGates.length, selectedExitCount: selected.exitGates.length,
      selectedRouteRole: $('route-role').textContent,
      selectedRemoteGateCount: selectedGateLayout.exits.filter(e => e.remote).length,
      selectedVisibleRemoteGates: markers.children.filter(o => o.userData.remoteGate && o.visible).length / 2,
      finalEdges: routeTopology.finalEdges, lapTarget: map.data.lapTarget,
      selectedSourceTriangles: [...new Set(selectedSurface.patches.map(p => p.triangleIndex))],
      selectedSurfaceBounds: selectedSurface.points.length ? {
        min: [0, 1, 2].map(k => Math.min(...selectedSurface.points.map(p => p[k]))),
        max: [0, 1, 2].map(k => Math.max(...selectedSurface.points.map(p => p[k]))),
      } : null,
      selectedFrameCount: selected.frames3d.length, selectedMarkerCount: markers.children.length,
      nativeGameTriangles: lastGameTriangles, drawCalls: lastDrawCalls, renderedFrames,
      selectedBounds, camera: camera.position.toArray(), target: controls.target.toArray(),
      cameraTransitionActive: Boolean(cameraTransition),
      cameraTransitionProgress: cameraTransition?.progress ?? 1,
      cameraFov: camera.fov, cameraAspect: camera.aspect,
      sliceActive: isSliceActive(), sliceCeiling,
      modelPath: map.path, topologyEdgeCount: reference.edges.length,
      provenance: reference.provenance }),
  };
  frameHandle = window.requestAnimationFrame(renderFrame);
}

function dispose() {
  if (disposed) return;
  disposed = true; stop();
  const errors = [], release = action => { try { action(); } catch (error) { errors.push(error.message); } };
  for (const cleanup of cleanups.splice(0).reverse()) release(cleanup);
  release(() => resizeObserver?.disconnect());
  release(() => controls?.dispose());
  release(() => topologyView?.dispose());
  release(() => wallEditor?.dispose());
  const geometries = new Set(), materials = new Set();
  const collect = object => {
    if (object.geometry) geometries.add(object.geometry);
    for (const material of Array.isArray(object.material) ? object.material : [object.material])
      if (material) materials.add(material);
  };
  overlay?.traverse(collect);
  for (const mesh of pickMeshes.values()) collect(mesh);
  for (const mesh of wallPickMeshes.values()) collect(mesh);
  for (const geometry of geometries) release(() => geometry.dispose());
  for (const material of materials) release(() => material.dispose());
  if (world) release(() => world.dispose());
  else if (map?.scene) release(() => disposeTrackWorld({ group: map.scene,
    renderScene: map.renderScene, skydomeScene: map.skydome }, object => object instanceof Mesh,
    object => object?.isTexture === true));
  release(() => map?.environment?.dispose());
  release(() => renderer?.renderLists.dispose());
  release(() => renderer?.dispose());
  release(() => renderer?.forceContextLoss());
  renderer?.domElement.remove();
  for (const cache of [surfaceCache, pickMeshes, wallSurfaceCache, wallPickMeshes, meshes, buttons, segmentIndex]) cache.clear();
  jumpAnalyzer?.clear(); jumpAnalyzer = null; selectedJumps = { routes: [], patches: [], skipped: null };
  overlay?.clear(); scene?.clear(); markers.clear();
  reference = map = world = renderer = camera = controls = scene = overlay = null;
  selectionMesh = candidateMesh = selectedSurface = routeTopology = selectedGateLayout = topologyView = null;
  selected = selectedBounds = cameraTransition = debug = resizeObserver = null;
  triangles = []; wallIndex = wallPromise = null; wallEditor = null;
  for (const id of ['sections', 'topology-scroll', 'branch-choices', 'diagnostics-list']) $(id).replaceChildren();
  for (const id of ['overview', 'focus', 'previous', 'next', 'topology-locate']) $(id).disabled = true;
  for (const id of ['selection-note', 'sample-note', 'wall-note', 'jump-note', 'raw-samples-control', 'side-surfaces-control', 'route-note', 'remote-control', 'branch-choices']) $(id).hidden = true;
  $('jump-note').replaceChildren();
  for (const id of ['engine-id', 'length', 'height', 'triangles', 'count']) $(id).textContent = '—';
  for (const id of ['remote-gates', 'raw-samples']) $(id).checked = false;
  $('slice').disabled = false;
  $('search').value = ''; $('connections').textContent = ''; $('model-source').textContent = '';
  $('selected-id').textContent = '尚未选择'; $('route-role').textContent = '当前分段';
  $('view-name').textContent = '等待选择地图'; $('metrics').textContent = '等待载入';
  $('topology-summary').textContent = '选图后显示连接';
  $('diagnostics-summary').textContent = '尚未加载地图'; $('diagnostics').open = false;
  $('loading').hidden = false; $('loading').classList.remove('error'); $('loading').classList.add('waiting');
  $('load-title').textContent = '请选择要查看的赛道'; $('load-detail').textContent = '选择地图后加载场景。';
  $('choose-map').hidden = false; $('choose-map').textContent = '选择赛道';
  if (errors.length) emit('cleanupwarning', { messages: errors });
}

return {
  async load({ library, catalog, track }) {
    assertActive(); TRACK = track; viewerCatalog = catalog;
    $('loading').hidden = false;
    $('loading').classList.remove('waiting', 'error');
    $('choose-map').hidden = true;
    try { await boot(library); }
    catch (error) {
      if (stopped || signal?.aborted) throw abortError();
      diagnostics.add({ code: `LOAD_${loadingStage.toUpperCase()}_FAILED`, severity: 'fatal', stage: loadingStage, message: error.message });
      renderDiagnostics(); throw error;
    }
  },
  dispose, report,
  state: () => debug && !stopped ? debug.state() : { ready: false, track: TRACK, stage: loadingStage },
  snapshot: options => debug && !stopped ? debug.snapshot(options) : null,
  collisionSource: index => debug && !stopped ? debug.collisionSource(index) : null,
  selectSection: (id, { focus = true } = {}) => debug && !stopped ? selectSegment(id, focus, 'api') : false,
  overview: ({ animate = true } = {}) => { if (debug && !stopped) overview(animate); },
  focus: () => { if (debug && !stopped) focusSelected(); },
};
}
