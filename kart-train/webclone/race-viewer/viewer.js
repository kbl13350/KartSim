import { Box3, CanvasTexture, Group, LinearFilter, Mesh, MeshBasicMaterial,
  OrthographicCamera, PerspectiveCamera, PlaneGeometry, RingGeometry, Scene,
  SRGBColorSpace, Vector3, WebGLRenderer, Matrix4, Frustum, Sphere } from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Sw, Tr, U1 } from '@game/generated/library.js';
import { ha, e4, yo, jm, f5, Hn, Ol } from '@game/generated/formats.js';
import { ul } from '@game/generated/vehicle.js';
import { _L } from '@game/generated/world.js';
import { installWorldOverrides } from '@game/world/install.ts';
import { loadLegacyResourceBundle } from '@game/resources/legacy-adapter.ts';
import { START_OBSTACLE_PHASE_MS } from '@game/timeattack/lifecycle.ts';
import { loadRaceKarts, updateNativeKart, renderNativeKart } from './native-kart.js';
import { FULL_DETAIL_KARTS, kartDetail, renderPixelRatio } from './detail-policy.mjs';
import { RaceExtras } from './kart-extras.js';
import { RaceAudio } from './race-audio.js';
import { ReplaySource } from './replay-source.mjs';
import { FrameMetrics } from './frame-metrics.mjs';
import { resolveTrackAsset } from './track-asset.mjs';
import { DEFAULT_CAMERA_MODE, restoreSpectatorCamera } from './camera-mode.mjs';
import { MECHANIC_LANES, boosterLabel, buildMechanicTrack, mechanicFlags, miniWindowAt,
  motionOf, nextEvent, segmentAt } from './mechanic-track.mjs';
import { KeyHud } from './key-hud.js';
import { BroadcastHud } from './broadcast-hud.js';
import { BroadcastHudCanvas, createHudCardCanvases, updateHudCardCanvases } from './broadcast-hud-canvas.js';
import { selectWebCodecsConfigs } from './broadcast-hud-logic.mjs';
import { NativeRaceHud } from './native-hud.js';
import { renderOfflineRaceAudio } from './offline-audio.js';
import { S } from '../race/race-format.mjs';

const $ = id => document.getElementById(id);
const urlParams = new URLSearchParams(location.search);
const profiling = urlParams.has('profile');
const embedded = urlParams.get('embed') === '1';
const renderMode = urlParams.get('render') === '1';
const renderBackend = urlParams.get('mode') ?? '';
const paramBoostBlur = urlParams.get('boostBlur');
const boostBlurEnabled = paramBoostBlur === null ? !renderMode : paramBoostBlur === '1';
const paramCamera = urlParams.get('camera');
const paramBroadcast = urlParams.get('broadcast');
const paramTitle = urlParams.get('title') ?? '';
const VALID_CAMERA_MODES = new Set(['follow', 'play', 'leader', 'pack', 'overview', 'free']);
document.body.classList.toggle('embed-mode', embedded);
document.body.classList.toggle('render-mode', renderMode);
const frameMetrics = profiling ? new FrameMetrics($('render-stats')) : undefined;
const COLORS = ['#a9e785', '#7bbaf4', '#f4ae78', '#d3a0ef', '#80d5c9', '#ed92a8', '#d9cb7b', '#b2c5d3',
  '#ff7b6e', '#79c0ff', '#ffd166', '#c792ea', '#4dd0b1', '#ff9f43', '#b0ff6a', '#e0aaff'];
let replay, map, world, renderer, camera, controls, scenery, overlay, vehicles, driveCamera;
let elapsed = -3, playing = !renderMode, selected = 0, speed = 1;
let mode = VALID_CAMERA_MODES.has(paramCamera) ? paramCamera : (renderMode ? 'play' : DEFAULT_CAMERA_MODE);
let previousNow, lastRenderElapsed;
let width = 0, height = 0, rendered = 0, cameraSnap = true, uiClock = -1, renderError;
let rows = [], current = [], totalSeconds, trackBounds;
let redraw = true, viewportSize = { width: 1, height: 1 }, forcedRenderSize = null;
let nativeCars, raceAudio, extras, nativeHud, loadedLibrary, loadedBaseTrackId;
let raceSource, meta, participants;
let soundWanted = embedded && !renderMode;
let mechanicVisible = true, mechanicTrack, mechanicSlot = -1;
let mechanicPreviousRow, mechanicPreviousTime;
let mechanicClock = -1, mechanicWatched = 0, mechanicCatchup;
let mechanicPulse = '', mechanicPulseUntil = 0;
let mechanicChipElements = new Map();
let mechanicElements;
let keyHud, broadcastHud;
let resolveRenderReady, rejectRenderReady;
const renderReadyPromise = new Promise((resolve, reject) => {
  resolveRenderReady = resolve;
  rejectRenderReady = reject;
});
window.__kartRenderController = {
  ready: renderReadyPromise,
  async renderAt() { throw Error('Renderer is still initializing'); },
  async exportWebCodecs() { throw Error('Renderer is still initializing'); },
  async exportAudio() { throw Error('Renderer is still initializing'); },
};
const racerName = slot => participants[slot]?.name ?? `车手 ${slot + 1}`;
const presentationTime = () => meta.presentationOffsetMs + Math.max(0, elapsed) * 1000;
const hudPresentationTime = () => Math.max(0, meta.presentationOffsetMs + elapsed * 1000);
const replayHasFinished = () => Boolean(replay?.standings?.some(row => Number.isFinite(row.raceMs)));
const defaultHoldTailSec = () => (replayHasFinished() ? 4.0 : 1.5);
let cleanView = false, nativeFullscreen = false;
const namePosition = new Vector3(), nameRay = new Vector3(), carPosition = new Vector3();
let highlightIndex = -1;
const cameraPosition = new Vector3(), cameraTarget = new Vector3(), rotation = new Matrix4();
const basisRight = new Vector3(), basisUp = new Vector3(), basisForward = new Vector3();
const carFrustum = new Frustum(), viewProjection = new Matrix4(), carSphere = new Sphere(new Vector3(), 8);
const progress = (title, detail = '') => { $('load-title').textContent = title; $('load-detail').textContent = detail; };
const formatTime = seconds => {
  const ms = Math.max(0, Math.round(seconds * 1000));
  return `${String(Math.floor(ms / 60000)).padStart(2, '0')}:${String(Math.floor(ms / 1000) % 60).padStart(2, '0')}.${String(ms % 1000).padStart(3, '0')}`;
};

function kart(slot) {
  const root = new Group();
  const material = color => new MeshBasicMaterial({ color });
  const ring = new Mesh(new RingGeometry(1.65, 1.82, 40), material(COLORS[slot]));
  ring.rotation.x = -Math.PI / 2; ring.position.y = .12; ring.visible = slot === selected; root.add(ring);
  const label = document.createElement('span'); label.className = 'racer-name';
  label.textContent = racerName(slot); label.dataset.slot = slot; label.hidden = true;
  $('racer-names').append(label);
  root.userData = { ring, label };
  return root;
}

function updateNames() {
  const scale = Math.max(.8, Math.min(1.3, height / 900));
  vehicles.forEach((car, slot) => {
    const row = current[slot], label = car.userData.label;
    // Anchor above the rider in world space, then draw sharp outlined text in screen space.
    namePosition.set(row[S.x] + row[S.upX] * 2.7, row[S.y] + row[S.upY] * 2.7, row[S.z] + row[S.upZ] * 2.7);
    nameRay.subVectors(namePosition, camera.position);
    const distance = nameRay.length();
    namePosition.project(camera);
    label.hidden = namePosition.z < -1 || namePosition.z > 1 ||
      Math.abs(namePosition.x) > 1.05 || Math.abs(namePosition.y) > 1.05 || (mode !== 'overview' && distance > 220);
    // Cull first; querying a far-away car can otherwise walk the entire track's spatial grid.
    if (!label.hidden && mode !== 'overview')
      label.hidden = world.surface.queryBest(camera.position, nameRay, true) < .98;
    if (label.hidden) return;
    const size = 18 * scale * Math.max(.75, Math.min(1, 35 / Math.max(1, distance)));
    const fontSize = `${Math.round(size * 10) / 10}px`, zIndex = String(Math.max(0, 10000 - Math.round(distance)));
    if (label.style.fontSize !== fontSize) label.style.fontSize = fontSize;
    label.style.transform = `translate(${(namePosition.x + 1) * width / 2}px,${(1 - namePosition.y) * height / 2}px) translate(-50%,-100%)`;
    if (label.style.zIndex !== zIndex) label.style.zIndex = zIndex;
  });
}

function setCleanView(enabled) {
  redraw = true;
  cleanView = enabled;
  document.body.classList.toggle('game-fullscreen', enabled);
  $('fullscreen').setAttribute('aria-pressed', String(enabled));
  $('fullscreen').textContent = enabled ? '退出全屏' : '游戏全屏';
  $('race-stage').focus({ preventScroll: true });
}

async function toggleFullscreen() {
  const stage = $('race-stage');
  if (cleanView) {
    try { if (document.fullscreenElement === stage) await document.exitFullscreen(); }
    catch { /* Escape may already have exited the browser's fullscreen. */ }
    setCleanView(false);
    return;
  }
  setCleanView(true);
  // Embedded browsers may forbid native fullscreen; the same clean view still fills the tab.
  try { await stage.requestFullscreen?.(); } catch { /* Keep the tab-sized game view. */ }
}

function finished(slot) { return raceSource.finished(slot, elapsed); }

function ranking() {
  const finishTimes = raceSource.finishTimes;
  return current.map((data, slot) => ({ slot, distance: elapsed < 0 ? -slot : data[S.distance], finished: finished(slot), ms: finishTimes.get(slot) }))
    .sort((a, b) => a.finished && b.finished ? a.ms - b.ms || a.slot - b.slot
      : a.finished ? -1 : b.finished ? 1 : b.distance - a.distance || a.slot - b.slot);
}

function watchedSlot() { return mode === 'leader' ? ranking()[0].slot : selected; }

const MECHANIC_CHIPS = Object.freeze([
  ['drift', '漂移'], ['miniOpportunity', '可小喷'], ['mini', '小喷中'], ['boost', '氮气'],
  ['dualReady', '可双喷'], ['dual', '双喷中'], ['exceed', '超越'], ['draftCharge', '尾流蓄力'],
  ['draftBurst', '尾流爆发'], ['wall', '撞墙'], ['catchup', '后追'], ['start', '起步'],
]);
const MECHANIC_EVENT_LABELS = Object.freeze({
  start: '起步喷', miniReady: '可小喷', mini: '小喷开始', dualReady: '可双喷',
  dual: '双喷', exceed: '超越', draftCharge: '尾流蓄力', draft: '尾流爆发', wall: '撞墙',
});
const clampPercent = value => Math.max(0, Math.min(100, value));

function resetMechanicMotion() {
  mechanicPreviousRow = undefined;
  mechanicPreviousTime = undefined;
  mechanicPulse = '';
  mechanicPulseUntil = 0;
}

function setMechanicVisible(enabled) {
  mechanicVisible = enabled;
  if (!mechanicElements) return;
  const available = !!mechanicTrack;
  mechanicElements.hud.hidden = !enabled || !available;
  mechanicElements.rail.hidden = !enabled || !available;
  mechanicElements.toggle.setAttribute('aria-pressed', String(enabled));
  mechanicElements.toggle.textContent = enabled ? '隐藏机制' : '显示机制';
  mechanicElements.toggle.title = `${enabled ? 'M 隐藏机制' : 'M 显示机制'} HUD 与时间轴`;
}

function renderMechanicRail() {
  if (!mechanicElements || !mechanicTrack) return;
  mechanicElements.rail.style.setProperty('--mechanic-lanes', String(MECHANIC_LANES.length));
  const duration = Math.max(.001, mechanicTrack.duration || totalSeconds || 1);
  const labels = document.createDocumentFragment();
  for (const lane of MECHANIC_LANES) {
    const label = document.createElement('span');
    label.textContent = lane.label;
    label.title = lane.opportunity
      ? `${lane.label}：机会/准备窗口`
      : `${lane.label}出现区间`;
    labels.append(label);
  }
  mechanicElements.labels.replaceChildren(labels);

  const lanes = document.createDocumentFragment();
  for (const lane of MECHANIC_LANES) {
    const track = document.createElement('div');
    track.className = 'mechanic-rail-track';
    track.dataset.lane = lane.key;
    track.title = `${lane.label}：${mechanicTrack.lanes[lane.key].length} 段${lane.opportunity ? '（机会窗）' : ''}`;
    for (const segment of mechanicTrack.lanes[lane.key]) {
      const band = document.createElement('i');
      band.className = `mechanic-band${lane.opportunity ? ' is-opportunity' : ''}` +
        `${segment.triggered ? ' is-spent' : ''}`;
      const left = segment.start / duration * 100, width = (segment.end - segment.start) / duration * 100;
      band.style.left = `${left}%`;
      band.style.width = `${Math.max(.14, width)}%`;
      band.style.setProperty('--band-color', lane.color);
      if (!lane.opportunity) band.style.background = lane.color;
      const state = lane.key === 'miniOpportunity'
        ? segment.triggered ? ' · 已触发' : ' · 未使用'
        : '';
      band.title = `${lane.label}${state} ${formatTime(segment.start)} – ${formatTime(segment.end)}`;
      track.append(band);
    }
    lanes.append(track);
  }
  mechanicElements.lanes.replaceChildren(lanes);

  const marks = document.createDocumentFragment();
  for (const event of mechanicTrack.events) {
    const mark = document.createElement('i');
    mark.className = 'mechanic-mark';
    mark.dataset.kind = event.kind;
    mark.style.left = `${event.time / duration * 100}%`;
    const strength = event.kind === 'wall' && Number.isFinite(event.strength)
      ? ` · 冲击 ${event.strength.toFixed(1)}` : '';
    mark.title = `${MECHANIC_EVENT_LABELS[event.kind] ?? event.kind} ${formatTime(event.time)}${strength}`;
    marks.append(mark);
  }
  mechanicElements.marks.replaceChildren(marks);
  mechanicElements.rail.title = '点击时间轴跳转 · 每行对应一种可观测机制';
}

function rebuildMechanicTrack(slot) {
  mechanicTrack = buildMechanicTrack(replay, slot);
  mechanicSlot = slot;
  resetMechanicMotion();
  renderMechanicRail();
  if (mechanicElements) {
    const ksv = meta.replay?.source === 'dual-ksv';
    mechanicElements.source.textContent = ksv ? 'KSV 状态 · 机会窗估算' : '原生状态 · 机会窗估算';
    mechanicElements.source.title = ksv
      ? 'KSV 没有双喷准备字段；可小喷机会窗按 0.5 秒规则估算'
      : '原生录像记录双喷准备；可小喷机会窗按 0.5 秒规则估算';
  }
  setMechanicVisible(mechanicVisible);
}

function latestEventWithin(events, kind, seconds, within) {
  for (let index = events.length - 1; index >= 0; index--) {
    const event = events[index];
    if (event.time > seconds) continue;
    if (seconds - event.time > within) return undefined;
    if (event.kind === kind) return event;
  }
  return undefined;
}

function latestSegmentBefore(segments, seconds) {
  for (let index = segments.length - 1; index >= 0; index--)
    if (segments[index].end <= seconds) return segments[index];
  return undefined;
}

function updateMechanicPlayhead() {
  if (!mechanicElements || !mechanicTrack || !mechanicVisible) return;
  const duration = Math.max(.001, mechanicTrack.duration || totalSeconds || 1);
  mechanicElements.playhead.style.left = `${clampPercent(elapsed / duration * 100)}%`;
}

function updateMechanicHud(watched, data, catchup) {
  if (!mechanicElements || !data) return;
  if (mechanicSlot !== watched || !mechanicTrack) rebuildMechanicTrack(watched);
  const track = mechanicTrack, seconds = Math.max(0, elapsed);
  const previousSeconds = mechanicPreviousTime;
  const delta = mechanicPreviousTime === undefined ? 0 : Math.max(0, seconds - mechanicPreviousTime);
  const motion = motionOf(data, delta > 0 ? mechanicPreviousRow : undefined, delta);
  if (elapsed >= 0 && previousSeconds !== undefined && seconds > previousSeconds && seconds - previousSeconds < 1) {
    const crossed = [];
    for (let index = track.events.length - 1; index >= 0; index--) {
      const event = track.events[index];
      if (event.time > seconds) continue;
      if (event.time <= previousSeconds) break;
      crossed.push(event);
    }
    if (crossed.length) {
      crossed.reverse();
      mechanicPulse = crossed.slice(-2).map(event => {
        const strength = event.kind === 'wall' && Number.isFinite(event.strength)
          ? ` ${event.strength.toFixed(1)}` : '';
        return `${MECHANIC_EVENT_LABELS[event.kind] ?? event.kind}${strength}`;
      }).join(' + ');
      mechanicPulseUntil = performance.now() + 2200;
    }
  }
  if (elapsed >= 0) {
    mechanicPreviousRow = data.slice();
    mechanicPreviousTime = seconds;
  }
  const flags = mechanicFlags(data);
  const drift = segmentAt(track.lanes.drift, seconds);
  const miniOpportunity = miniWindowAt(track, seconds);
  const miniActive = segmentAt(track.lanes.mini, seconds);
  const wall = latestEventWithin(track.events, 'wall', seconds, .45);
  const start = latestEventWithin(track.events, 'start', seconds, 1.1);
  const catchupActive = !!catchup && catchup.drag < 1 && elapsed >= 0 && !finished(watched);
  const active = {
    drift: !!drift, miniOpportunity: !!miniOpportunity, mini: !!miniActive || flags.mini,
    boost: flags.boost, dualReady: flags.dualReady, dual: flags.dual,
    exceed: flags.exceed, draftCharge: flags.draftCharge, draftBurst: flags.draftBurst, wall: !!wall,
    catchup: catchupActive, start: !!start || flags.start,
  };
  for (const [kind, chip] of mechanicChipElements)
    chip.classList.toggle('is-active', !!active[kind] && elapsed >= 0);

  mechanicElements.speed.textContent = Math.max(0, Number(data[S.kmh]) || 0).toFixed(0);
  const acceleration = motion.acceleration;
  mechanicElements.accel.textContent = `${acceleration >= 0 ? '+' : ''}${acceleration.toFixed(1)}`;
  mechanicElements.accel.title = `纵向速度变化 ${acceleration.toFixed(1)} km/h/s`;
  mechanicElements.accel.classList.toggle('is-up', acceleration > 1);
  mechanicElements.accel.classList.toggle('is-down', acceleration < -1);
  mechanicElements.slip.textContent = `${motion.slipAngle >= 0 ? '+' : ''}${motion.slipAngle.toFixed(1)}°`;
  mechanicElements.slip.title = '实际行进方向与车头方向的夹角';
  mechanicElements.steer.textContent = `转 ${motion.steering >= 0 ? '+' : ''}${motion.steering.toFixed(2)}`;
  mechanicElements.steer.title = '回放中的归一化转向量，不直接等于前轮角度';
  const slipWidth = Math.min(50, Math.abs(motion.slipAngle) / 45 * 50);
  if (motion.slipAngle >= 0) {
    mechanicElements.slipFill.style.left = '50%';
    mechanicElements.slipFill.style.width = `${slipWidth}%`;
  } else {
    mechanicElements.slipFill.style.left = `${50 - slipWidth}%`;
    mechanicElements.slipFill.style.width = `${slipWidth}%`;
  }

  if (drift) {
    const duration = seconds - drift.start;
    mechanicElements.driftFill.style.width = `${Math.min(100, duration / 3 * 100)}%`;
    mechanicElements.driftValue.textContent = `${duration.toFixed(1)} 秒`;
    mechanicElements.driftFill.parentElement.title = '漂移持续时间估算；回放未记录精确集气槽数值';
  } else {
    const last = latestSegmentBefore(track.lanes.drift, seconds);
    mechanicElements.driftFill.style.width = '0%';
    mechanicElements.driftValue.textContent = last ? `上次 ${(last.end - last.start).toFixed(1)}s` : '—';
  }

  const miniOpportunityTriggered = !!miniOpportunity?.triggered &&
    Number.isFinite(miniOpportunity.trigger) && seconds >= miniOpportunity.trigger - .001;
  mechanicElements.miniOpenFill.classList.toggle('is-hit', miniOpportunityTriggered);
  if (miniOpportunity) {
    const remaining = Math.max(0, miniOpportunity.end - seconds);
    const progress = (seconds - miniOpportunity.start) / Math.max(.001, miniOpportunity.end - miniOpportunity.start);
    mechanicElements.miniOpenFill.style.width = `${clampPercent(progress * 100)}%`;
    mechanicElements.miniOpenValue.textContent = miniOpportunityTriggered
      ? '已触发' : `剩 ${remaining.toFixed(2)}s`;
    mechanicElements.miniOpenValue.title = miniOpportunityTriggered
      ? '0.5 秒可小喷机会窗已在本时刻触发；窗口按漂移结束时间估算'
      : '0.5 秒可小喷机会窗，尚可按下前进键触发；窗口按漂移结束时间估算';
  } else {
    const recentOpen = latestSegmentBefore(track.lanes.miniOpportunity, seconds);
    const recent = recentOpen && seconds - recentOpen.end <= .35 ? recentOpen : undefined;
    mechanicElements.miniOpenFill.style.width = recent ? '100%' : '0%';
    mechanicElements.miniOpenValue.textContent = recent
      ? (recent.triggered ? '已触发' : '未使用') : '—';
    mechanicElements.miniOpenValue.title = recent && !recent.triggered
      ? '上一个可小喷机会窗已结束，没有观测到小喷' : '';
  }
  mechanicElements.miniFill.classList.toggle('is-hit', !!miniActive || flags.mini);
  if (miniActive) {
    const progress = (seconds - miniActive.start) / Math.max(.001, miniActive.end - miniActive.start);
    mechanicElements.miniFill.style.width = `${clampPercent(progress * 100)}%`;
    mechanicElements.miniValue.textContent = `${Math.max(0, seconds - miniActive.start).toFixed(2)}s`;
    mechanicElements.miniValue.title = '小喷进行中；录像记录的是激活状态，游戏内松开前进键可取消';
  } else {
    const recentMini = latestEventWithin(track.events, 'mini', seconds, .35);
    mechanicElements.miniFill.style.width = recentMini ? '100%' : '0%';
    mechanicElements.miniValue.textContent = recentMini ? '刚触发' : '—';
    mechanicElements.miniValue.title = '';
  }

  const notes = [];
  if (elapsed < 0) notes.push('倒计时中 · 起跑后开始统计机制');
  else if (finished(watched)) notes.push('已完赛 · 机制状态定格');
  else {
    if (miniOpportunity) notes.push(miniOpportunityTriggered
      ? '可小喷窗口已触发（估算）' : `可小喷 · 剩 ${(miniOpportunity.end - seconds).toFixed(2)} 秒（估算）`);
    if (miniActive || flags.mini) notes.push('小喷进行中 · 松前进键可取消');
    if (drift) notes.push(`漂移中 · 侧滑 ${motion.slipAngle.toFixed(1)}°`);
    if (flags.boost) notes.push(boosterLabel(data[S.boosterState]));
    if (flags.dualReady) notes.push('双喷已准备（录像）');
    if (flags.dual) notes.push('双喷');
    if (flags.exceed) notes.push('超越加速');
    if (flags.draftBurst) notes.push('尾流爆发');
    else if (flags.draftCharge) notes.push(`尾流蓄力 ${Math.round(data[S.draftCharge] * 100)}%`);
    if (catchupActive) notes.push(`后追减阻 ${((1 - catchup.drag) * 100).toFixed(1)}% · 距领先 ${catchup.gap.toFixed(0)} m`);
    if (wall) notes.push(`撞墙${Number.isFinite(wall.strength) ? ` · 冲击 ${wall.strength.toFixed(1)}` : ''}`);
    if (!notes.length) notes.push('当前没有机制触发');
  }
  mechanicElements.note.textContent = notes.join(' · ');
  mechanicElements.note.title = notes.join(' · ');
  const pulseLive = mechanicPulse && ((!playing && elapsed < totalSeconds) || performance.now() < mechanicPulseUntil);
  const upcoming = nextEvent(track.events, seconds);
  mechanicElements.next.textContent = pulseLive ? `刚刚：${mechanicPulse}`
    : upcoming ? `下一机制：${MECHANIC_EVENT_LABELS[upcoming.kind] ?? upcoming.kind} ${formatTime(upcoming.time)}`
    : '暂无后续机制';
  mechanicElements.next.title = mechanicElements.next.textContent;
  mechanicElements.next.classList.toggle('is-pulse', !!pulseLive);
  mechanicElements.hud.hidden = !mechanicVisible;
  mechanicElements.rail.hidden = !mechanicVisible;
}

function updateSoundUi() {
  if (!raceAudio) return;
  redraw = true;
  const state = raceAudio.snapshot(), button = $('sound'), status = $('sound-status');
  button.textContent = embedded
    ? state.loading ? '声音…' : state.enabled ? '声音：开' : '声音：关'
    : state.loading ? '载入音效…' : state.enabled ? '关闭音效' : '开启音效';
  button.setAttribute('aria-pressed', String(state.enabled));
  status.textContent = state.error ? `音效未载入：${state.error}` : state.loading ? '正在读取原版声音…'
    : !state.enabled ? '仅播放当前观看车辆' : !state.ready ? '点击开启原版音效'
    : !playing ? '音效已暂停' : elapsed < 0 ? '等待起跑'
    : finished(watchedSlot()) ? '当前赛车已完赛' : `仅收听 ${racerName(watchedSlot())}`;
  for (const [key, value] of Object.entries(state)) status.dataset[key] = String(value);
}

async function requestSound() {
  if (!raceAudio || !soundWanted || raceAudio.enabled) return;
  await raceAudio.enable();
  updateSoundUi();
}

function updateUi(force = false) {
  if (force) redraw = true;
  updateMechanicPlayhead();
  // Keys change every 16 ms tick, so they follow each drawn frame rather than the 10 Hz HUD clock.
  const activeSlot = mode === 'leader' ? mechanicWatched : selected;
  keyHud?.update(activeSlot, elapsed, force);
  broadcastHud?.update(activeSlot, current[activeSlot], elapsed, finished(activeSlot), force);
  const mechanicBucket = Math.floor(Math.max(0, elapsed) * 30);
  const mechanicDue = force || mechanicClock !== mechanicBucket;
  if (mechanicDue && !force) {
    mechanicClock = mechanicBucket;
    updateMechanicHud(mechanicWatched, current[mechanicWatched], mechanicCatchup);
  }
  const bucket = Math.floor(elapsed * 10);
  if (!force && uiClock === bucket) return;
  uiClock = bucket;
  // The broadcast HUD's result card plays on past the finish; the replay clock itself ends with the race.
  $('clock').textContent = formatTime(Math.min(elapsed, totalSeconds));
  $('timeline').value = Math.max(0, elapsed);
  $('play').textContent = playing ? '暂停' : elapsed >= totalSeconds ? '再看一遍' : '播放比赛';
  $('play').setAttribute('aria-pressed', String(playing));
  $('countdown').textContent = elapsed < 0 ? Math.ceil(-elapsed) : elapsed < .8 ? 'GO' : '';
  const order = ranking(), watched = watchedSlot();
  const rank = order.findIndex(row => row.slot === watched) + 1, data = current[watched];
  const switched = watched !== mechanicWatched;
  $('camera-label').textContent = mode === 'leader' ? `跟随领跑 ${racerName(order[0].slot)}`
    : mode === 'follow' ? `跟随 ${racerName(selected)}`
    : mode === 'play' ? `游玩视角 ${racerName(selected)}` : { pack: '车群俯瞰', overview: '全赛道', free: '自由镜头' }[mode];
  $('camera-play').textContent = mode === 'play' ? '观众视角' : '游玩视角';
  $('camera-play').setAttribute('aria-pressed', String(mode === 'play'));
  $('selected-stat').textContent = `${racerName(watched)} · 第 ${rank} 名\n${Math.max(0, data[S.kmh]).toFixed(0)} km/h · ${finished(watched) ? '已完赛' : `第 ${Math.max(1, Math.min(meta.laps, data[S.lap]))} / ${meta.laps} 圈`}`;
  const catchup = raceSource.catchupAt(watched, elapsed);
  mechanicWatched = watched;
  mechanicCatchup = catchup;
  if (mechanicDue && (force || switched)) {
    mechanicClock = mechanicBucket;
    updateMechanicHud(watched, data, catchup);
  }
  if (switched) broadcastHud?.update(watched, data, elapsed, finished(watched), true);
  if (catchup && elapsed >= 0 && !finished(watched) && catchup.drag < 1)
    $('selected-stat').textContent += `\n后追减阻 ${((1 - catchup.drag) * 100).toFixed(1)}% · 距领先 ${catchup.gap.toFixed(0)} m`;
  const burst = !!data[S.draftBurst] && elapsed >= 0, charging = !!data[S.draftCharging] && elapsed >= 0;
  const cooldown = elapsed >= 0 ? data[S.draftCooldownMs] : 0;
  $('draft-label').textContent = !meta.rules.slipstream.enabled ? '尾流关闭（对照）'
    : burst ? `${racerName(watched)} 尾流爆发 · 推进力 +${Math.round((data[S.draftMultiplier] - 1) * 100)}%`
    : cooldown > 0 ? `${racerName(watched)} 尾流冷却 ${(cooldown / 1000).toFixed(1)} 秒 · 已爆发 ${data[S.draftCount]} 次`
    : charging ? `${racerName(watched)} 跟车蓄力 ${Math.round(data[S.draftCharge] * 100)}%`
    : `${racerName(watched)} 等待跟车 · 已爆发 ${data[S.draftCount]} 次`;
  $('draft-charge').value = burst ? 1 : cooldown > 0 ? cooldown / meta.rules.slipstream.cooldownMs : charging ? data[S.draftCharge] : 0;
  $('draft-charge').setAttribute('aria-label', cooldown > 0 ? '尾流冷却' : '尾流蓄力');
  $('draft-status').classList.toggle('burst', burst);
  $('draft-status').classList.toggle('cooldown', cooldown > 0);
  $('finish-count').textContent = `${order.filter(row => row.finished).length} / ${participants.length} 完赛`;
  updateSoundUi();
  for (let rankIndex = 0; rankIndex < order.length; rankIndex++) {
    const row = order[rankIndex], element = rows[row.slot];
    element.style.order = rankIndex;
    element.classList.toggle('selected', row.slot === selected);
    element.setAttribute('aria-pressed', String(row.slot === selected));
    element.querySelector('.rank').textContent = rankIndex + 1;
    element.querySelector('.result').textContent = row.finished ? formatTime(row.ms / 1000)
      : elapsed < 0 ? '准备' : current[row.slot][S.draftBurst] ? '尾流爆发'
      : current[row.slot][S.draftCooldownMs] > 0 ? `冷却 ${(current[row.slot][S.draftCooldownMs] / 1000).toFixed(1)}s`
      : current[row.slot][S.draftCharging] ? `蓄力 ${Math.round(current[row.slot][S.draftCharge] * 100)}%`
      : row.slot === order[0].slot ? '领跑' : `+${Math.max(0, order[0].distance - row.distance).toFixed(0)} m`;
    element.classList.toggle('drafting', !!current[row.slot][S.draftBurst] && !row.finished);
  }
}

function updateCars() {
  current = raceSource.sample(Math.min(totalSeconds, elapsed), current);
  current.forEach((row, slot) => {
    const car = vehicles[slot];
    // Original simulation basis: local X right, Y up, Z forward.
    rotation.makeBasis(basisRight.set(row[S.rightX], row[S.rightY], row[S.rightZ]).normalize(),
      basisUp.set(row[S.upX], row[S.upY], row[S.upZ]).normalize(), basisForward.set(row[S.forwardX], row[S.forwardY], row[S.forwardZ]).normalize());
    car.setRotationFromMatrix(rotation); car.position.set(row[S.x], row[S.y] + .12, row[S.z]);
    car.userData.ring.visible = !cleanView && !renderMode && slot === selected;
    updateNativeKart(nativeCars[slot], row, presentationTime(), finished(slot),
      { ksvSteering: meta.replay?.source === 'dual-ksv' });
  });
}

function useOrbitCamera() {
  restoreSpectatorCamera(camera);
}

function moveCamera(dt) {
  if (mode !== 'play') useOrbitCamera();
  const far = ['overview', 'pack', 'free'].includes(mode) ? 15000 : world.cameraFar ?? 300;
  if (camera.far !== far) { camera.far = far; camera.updateProjectionMatrix(); }
  if (mode === 'free') return;
  const active = mode === 'leader' ? ranking()[0].slot : selected;
  const row = current[active], p = new Vector3(row[S.x], row[S.y], row[S.z]);
  const forward = new Vector3(row[S.forwardX], 0, row[S.forwardZ]).normalize(), right = new Vector3(row[S.rightX], 0, row[S.rightZ]).normalize();
  if (mode === 'play') {
    // The release driving camera: low, centered chase view that pulls back
    // and widens with speed, like the player's own race camera.
    const up = new Vector3(row[S.upX], row[S.upY], row[S.upZ]).normalize();
    if (cameraSnap) driveCamera.reset();
    const body = { position: p, right: new Vector3(row[S.rightX], row[S.rightY], row[S.rightZ]),
      forward: new Vector3(row[S.forwardX], row[S.forwardY], row[S.forwardZ]), up,
      linearVelocity: new Vector3(row[S.vx], row[S.vy], row[S.vz]) };
    // As the game's race camera: it looks at the kart moved by the camera shake and wave of the stretch of
    // track it is on, and reads that stretch's label for its own zoom stretches.
    const stretch = extras?.driveCamera(row, presentationTime(), body, cameraSnap);
    const frame = driveCamera.update({
      timestampMs: presentationTime(), motionMode: 0,
      body: stretch ? { ...body, position: stretch.position } : body,
      wheelContact: true, motorcycleType: false, mrContact: false, hwContact: false,
      averageWheelHitNormal: up, effectiveReverseScalar: 1,
      stateCode: row[S.boosterState], action8: !!row[S.instantAccelerationActive],
      eventScaleSecondary: { x: 1, y: 1, z: 1 }, routeSurface: stretch?.routeSurface,
    });
    frame.far = far;
    driveCamera.apply(camera, frame);
    // Keep the orbit pivot near the watched kart when switching to free camera.
    controls.target.copy(p).addScaledVector(forward, 7).add(new Vector3(0, 1.7, 0));
    cameraSnap = false;
    return;
  }
  if (mode === 'follow' || mode === 'leader') {
    cameraTarget.copy(p).addScaledVector(forward, 7).add(new Vector3(0, 1.7, 0));
    cameraPosition.copy(p).addScaledVector(forward, -13).addScaledVector(right, 4).add(new Vector3(0, 7, 0));
  } else if (mode === 'pack') {
    cameraTarget.set(0, 0, 0);
    const cars = current.filter((_, slot) => !finished(slot));
    const cluster = cars.length ? cars : [row];
    cluster.forEach(r => cameraTarget.add(new Vector3(r[0], r[1], r[2]))); cameraTarget.divideScalar(cluster.length);
    const spread = Math.max(30, ...cluster.map(r => cameraTarget.distanceTo(new Vector3(r[0], r[1], r[2]))));
    cameraPosition.copy(cameraTarget).add(new Vector3(0, Math.min(500, spread * 1.6 + 45), spread * .65 + 20));
  } else {
    trackBounds.getCenter(cameraTarget);
    const size = trackBounds.getSize(new Vector3()), distance = Math.max(size.x, size.z) * .9;
    cameraPosition.copy(cameraTarget).add(new Vector3(distance * .15, distance * 1.15, distance * .55));
  }
  const alpha = cameraSnap ? 1 : 1 - Math.exp(-dt * 7);
  camera.position.lerp(cameraPosition, alpha); controls.target.lerp(cameraTarget, alpha);
  camera.lookAt(controls.target); cameraSnap = false;
}

function renderSceneFrame(dt, animateEffects, forceUi = false, skipDomUi = false, skipDraw = false) {
  renderer.info.reset();
  updateCars();
  // A jump of the replay clock or another watched kart: the player effects start clean before the camera asks.
  extras?.begin(presentationTime(), watchedSlot());
  // A pause freezes the presentation; settle the follow camera in this draw.
  if (!animateEffects) cameraSnap = true;
  moveCamera(Math.min(.1, dt)); frameMetrics?.mark('cars');
  const watched = watchedSlot();
  if (!renderMode) raceAudio.update(watched, current[watched], elapsed, playing, finished(watched), speed);
  if (!skipDomUi) updateUi(forceUi);
  frameMetrics?.mark('uiAudio');
  const w = forcedRenderSize ? forcedRenderSize.width : Math.max(1, viewportSize.width || $('viewport').clientWidth);
  const h = forcedRenderSize ? forcedRenderSize.height : Math.max(1, viewportSize.height || $('viewport').clientHeight);
  const ratio = forcedRenderSize ? 1 : (renderMode ? Math.min(2, devicePixelRatio || 1) : renderPixelRatio(devicePixelRatio, w, h));
  if (w !== width || h !== height || ratio !== renderer.getPixelRatio()) {
    // As sharp as the game draws this size on this display (detail-policy.mjs).
    width = w; height = h; renderer.setPixelRatio(ratio); renderer.setSize(w, h, false);
    camera.aspect = w / h; camera.updateProjectionMatrix();
  }
  camera.updateMatrixWorld();
  if (!skipDomUi) updateNames();
  frameMetrics?.mark('names');
  const tick = presentationTime();
  map.stageBinding?.beginFrame?.(tick); world.updateRender(tick, camera, width, height);
  frameMetrics?.mark('world');
  carFrustum.setFromProjectionMatrix(viewProjection.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse));
  nativeCars.forEach((car, slot) => {
    carPosition.set(current[slot][S.x], current[slot][S.y], current[slot][S.z]);
    carSphere.center.copy(carPosition);
    // Up to eight karts (the game's grid) every one is drawn in full; only a larger merged field is thinned out.
    renderNativeKart(car, tick, camera, width, height, world, frameMetrics,
      kartDetail(nativeCars.length, { watched: slot === watched, visible: carFrustum.intersectsSphere(carSphere),
        distance: camera.position.distanceTo(carPosition), frame: rendered, slot }));
    // Drift marks and smoke, road dust, exhaust, crash sparks, shock wave. They age by drawn frames like in the
    // game, so a paused replay leaves them as they are.
    if (animateEffects) extras?.updateKart(slot, current[slot], tick, camera, width, height, car.view.root, car.view.root.visible);
  });
  if (animateEffects) extras?.updateWatched(watched, current[watched], tick, camera, mode === 'play');
  nativeCars.outlineBatch.flush();
  frameMetrics?.mark('native');
  if (!skipDraw) {
    renderer.autoClear = false; renderer.clear(true, true, true); renderer.setTransparentSort(jm);
    if (world.skydome) { e4(world.skydome, camera); yo(renderer, () => renderer.render(world.skydome, camera)); }
    e4(scenery, camera, false); frameMetrics?.mark('sort');
    yo(renderer, () => renderer.render(scenery, camera));
    // Match main in normal viewing (boost blur enabled in play camera); default off only in ?render=1 (overridable via ?boostBlur=1/0).
    if (boostBlurEnabled && animateEffects && mode === 'play') extras?.renderPost(renderer, tick);
    renderer.setTransparentSort(null); overlay.updateMatrixWorld(); renderer.render(overlay, camera);
  }
  if (nativeHud && (renderMode || broadcastHud?.visible)) {
    const clampedSec = Math.max(0, Math.min(totalSeconds, elapsed));
    const frameIdx = raceSource.frameIndex(clampedSec);
    const hudRow = replay.frames[frameIdx]?.nativeHud?.[watched];
    const ghostRows = participants.length > 1 ? current.filter((_, s) => s !== watched) : [];
    const currentLap = Math.max(1, Math.min(meta.laps, Math.round(Number(current[watched][S.lap]) || 1)));
    const lapTimes = watched === 0 && Array.isArray(meta.replay?.lapTimes) ? meta.replay.lapTimes : [];
    const completedLaps = lapTimes.slice(0, Math.max(0, currentLap - 1)).filter(ms => Number.isFinite(ms) && ms > 0);
    const bestLapMs = completedLaps.length > 0 ? Math.min(...completedLaps) : undefined;
    const standing = replay.standings.find(s => s.slot === watched);
    const finishSeconds = Number.isFinite(standing?.raceMs) ? standing.raceMs / 1000 : null;
    const order = ranking();
    const localRank = Math.max(1, order.findIndex(item => item.slot === watched) + 1);
    const rankInfo = {
      rank: localRank,
      riderCount: Math.max(1, participants.length),
      rows: order.map((item, idx) => ({
        participantId: item.slot === watched ? 'player' : `ghost${item.slot}`,
        slot: item.slot,
        rank: idx + 1,
        local: item.slot === watched,
        name: racerName(item.slot),
        color: undefined,
      })),
    };
    nativeHud.updateAndRender({
      renderer,
      elapsed,
      presentationMs: hudPresentationTime(),
      raceStartMs: meta.presentationOffsetMs,
      finishSeconds,
      row: current[watched],
      nativeHudRow: hudRow,
      lap: currentLap,
      totalLaps: meta.laps,
      bestLapMs,
      rankInfo,
      ghostRows,
      finished: finished(watched),
      skipDraw,
    });
  }
  if (!skipDraw) {
    renderer.autoClear = true;
    rendered++;
  }
  frameMetrics?.mark('render');
}

function draw(now) {
  requestAnimationFrame(draw);
  if (renderError || document.hidden) { previousNow = undefined; return; }
  try {
    const dt = previousNow === undefined ? 0 : Math.max(0, (now - previousNow) / 1000); previousNow = now;
    if (mode === 'free') controls.update();
    // Paused replay has no animated clock. Redraw only for camera/UI/size changes.
    if (!playing && !redraw) return;
    redraw = false;
    frameMetrics?.begin(now);
    // The tail after the finish belongs to the broadcast HUD's result card. Without that HUD the replay ends
    // where the race ends, as it does on main.
    const maxElapsed = totalSeconds + (broadcastHud?.visible ? defaultHoldTailSec() : 0);
    if (playing) elapsed = Math.min(maxElapsed, elapsed + dt * speed);
    if (elapsed >= maxElapsed) playing = false;
    renderSceneFrame(dt, playing, false);
    frameMetrics?.end({ elapsed, playing, rendered, width, height, far: camera.far, pixelRatio: renderer.getPixelRatio(),
      calls: renderer.info.render.calls, triangles: renderer.info.render.triangles });
  } catch (error) {
    renderError = String(error.stack || error); playing = false; raceAudio?.reset(); $('loading').hidden = false;
    progress('观战画面遇到错误', error.message); console.error(error);
  }
}

async function renderAtDeterministic(elapsedSec) {
  const maxElapsed = totalSeconds + defaultHoldTailSec();
  const target = Math.max(-3.5, Math.min(maxElapsed, Number(elapsedSec) || 0));
  const sequential = lastRenderElapsed !== undefined
    && target > lastRenderElapsed
    && (target - lastRenderElapsed) < 0.25;
  const dt = sequential ? (target - lastRenderElapsed) : 0;
  if (!sequential) {
    cameraSnap = true;
    resetPresentation();
  }
  elapsed = target;
  lastRenderElapsed = target;
  renderSceneFrame(dt, sequential, true, false);
  await new Promise(resolve => requestAnimationFrame(() => resolve()));
}

async function exportWebCodecsDeterministic({
  width: exportW = 1920,
  height: exportH = 1080,
  fps = 60,
  startS = -3.2,
  maxSeconds = 0,
  bitrate = 18_000_000,
  broadcast = true,
  title = '',
  frameStart = 0,
  frameCount = 0,
  workerId = 0,
  totalFrames: totalFramesArg = 0,
} = {}) {
  if (typeof VideoEncoder !== 'function' || typeof VideoFrame !== 'function') {
    return { ok: false, fallbackReason: 'WebCodecs VideoEncoder unavailable' };
  }
  const safeW = Math.max(2, Math.round(Number(exportW) || 1920) & ~1);
  const safeH = Math.max(2, Math.round(Number(exportH) || 1080) & ~1);
  const safeFps = Math.max(1, Math.round(Number(fps) || 60));

  const candidates = selectWebCodecsConfigs({ width: safeW, height: safeH, fps: safeFps, bitrate });
  const supportedConfigs = [];
  for (const candidate of candidates) {
    try {
      const support = await VideoEncoder.isConfigSupported(candidate);
      if (support?.supported) {
        const cfg = support.config ?? candidate;
        if (!supportedConfigs.some(c => c.codec === cfg.codec && c.hardwareAcceleration === cfg.hardwareAcceleration)) {
          supportedConfigs.push(cfg);
        }
      }
    } catch { /* try next candidate */ }
  }
  if (supportedConfigs.length === 0) {
    return { ok: false, fallbackReason: 'No supported H.264 WebCodecs VideoEncoder config' };
  }
  // Keep primary prefer-hardware candidate plus one safe no-preference fallback (e.g. NVENC session limit).
  const attemptConfigs = [supportedConfigs[0]];
  const swFallback = supportedConfigs.find(c => c.hardwareAcceleration !== 'prefer-hardware');
  if (swFallback && swFallback !== supportedConfigs[0]) attemptConfigs.push(swFallback);

  const holdTailSec = defaultHoldTailSec();
  const spanSec = maxSeconds > 0 ? maxSeconds : Math.max(0.1, (totalSeconds + holdTailSec) - startS);
  const totalFrames = totalFramesArg > 0 ? Math.floor(totalFramesArg) : Math.max(1, Math.round(spanSec * safeFps));
  const rangeStart = Math.max(0, Math.min(totalFrames, Math.floor(Number(frameStart) || 0)));
  const rangeEnd = frameCount > 0 ? Math.min(totalFrames, rangeStart + Math.floor(Number(frameCount))) : totalFrames;
  const shardFrames = Math.max(0, rangeEnd - rangeStart);
  if (shardFrames <= 0) {
    return { ok: false, fallbackReason: `Empty shard [${rangeStart}, ${rangeEnd}) of ${totalFrames}` };
  }

  // Hide DOM Broadcast HUD during zero-copy WebGL HUD plane compositing.
  broadcastHud?.setVisible(false);
  forcedRenderSize = { width: safeW, height: safeH };

  // Build dirty-checked HUD card textures (keys, decision, post-finish summary) on an orthographic WebGL scene.
  let hudScene = null;
  let hudCamera = null;
  let hudBundle = null;
  const hudTextures = {};
  const hudMeshes = {};
  const hudDisposables = [];
  const hudCanvas = broadcast
    ? new BroadcastHudCanvas({ race: replay, raceSource, racerName, customTitle: title || paramTitle })
    : null;

  if (broadcast) {
    hudScene = new Scene();
    hudCamera = new OrthographicCamera(0, safeW, safeH, 0, -10, 10);
    hudCamera.position.z = 1;
    hudBundle = createHudCardCanvases(safeW, safeH);
    for (const key of ['keys', 'decision', 'feed', 'finish']) {
      const card = hudBundle.cards[key];
      const tex = new CanvasTexture(card.canvas);
      tex.colorSpace = SRGBColorSpace;
      tex.generateMipmaps = false;
      tex.minFilter = LinearFilter;
      tex.magFilter = LinearFilter;
      const geo = new PlaneGeometry(card.w, card.h);
      const mat = new MeshBasicMaterial({
        map: tex,
        transparent: true,
        depthTest: false,
        depthWrite: false,
        toneMapped: false,
      });
      const mesh = new Mesh(geo, mat);
      mesh.position.set(card.x + card.w / 2, safeH - (card.y + card.h / 2), key === 'finish' ? 0.5 : (key === 'feed' ? 0.2 : 0));
      mesh.frustumCulled = false;
      mesh.visible = key !== 'finish' && key !== 'feed';
      hudScene.add(mesh);
      hudTextures[key] = tex;
      hudMeshes[key] = mesh;
      hudDisposables.push(tex, geo, mat);
    }
  }

  const runEncodePass = async chosenConfig => {
    let pendingChunks = [];
    let pendingBytes = 0;
    let totalBytes = 0;
    let emittedChunks = 0;
    let encoderError = null;
    let uploadChain = Promise.resolve();
    let inFlightUploads = 0;

    const sendBatch = (merged, frameNum) => {
      inFlightUploads++;
      uploadChain = uploadChain.then(async () => {
        try {
          const res = await fetch(`/__render_chunk?worker=${workerId}&frame=${frameNum}&total=${shardFrames}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/octet-stream' },
            body: merged,
          });
          if (!res.ok) throw Error(`/__render_chunk HTTP ${res.status}`);
        } finally {
          inFlightUploads--;
        }
      });
    };

    const flushBatch = async (frameNum, force = false) => {
      if (pendingBytes === 0 && !force) return;
      if (pendingBytes > 0 && (force || pendingBytes >= 1024 * 1024)) {
        const merged = new Uint8Array(pendingBytes);
        let offset = 0;
        for (const part of pendingChunks) {
          merged.set(part, offset);
          offset += part.byteLength;
        }
        pendingChunks = [];
        pendingBytes = 0;
        sendBatch(merged, frameNum);
      }
      if (inFlightUploads >= 2 || force) {
        await uploadChain;
      }
    };

    const encoder = new VideoEncoder({
      output(chunk) {
        const copy = new Uint8Array(chunk.byteLength);
        chunk.copyTo(copy);
        pendingChunks.push(copy);
        pendingBytes += copy.byteLength;
        totalBytes += copy.byteLength;
        emittedChunks++;
      },
      error(err) {
        encoderError = err instanceof Error ? err : new Error(String(err));
      },
    });

    try {
      encoder.configure(chosenConfig);

      // 180-frame (3.0s) silent pre-roll for non-zero shards so chase camera boost spring,
      // drift skidmarks, exhaust flames, speed air, minimap slerp, tachometer & HUD hysteresis
      // match the preceding shard frame-for-frame with zero seam jump.
      if (rangeStart > 0) {
        const preRollFrames = Math.min(rangeStart, Math.max(6, Math.round(safeFps * 3)));
        const preStart = rangeStart - preRollFrames;
        for (let w = preStart; w < rangeStart; w++) {
          const tw = startS + w / safeFps;
          const seq = w > preStart;
          if (!seq) {
            cameraSnap = true;
            resetPresentation();
            hudCanvas?.reset();
          }
          elapsed = tw;
          const skipDraw = w < rangeStart - 4;
          renderSceneFrame(seq ? (1 / safeFps) : 0, seq, false, true, skipDraw);
          if (hudCanvas) {
            const slot = watchedSlot();
            hudCanvas.computeState(slot, current[slot], elapsed, finished(slot));
          }
        }
      }

      const startedMs = performance.now();
      const keyFrameInterval = safeFps * 2;
      const frameDurationUs = Math.round(1_000_000 / safeFps);

      for (let i = rangeStart; i < rangeEnd; i++) {
        if (encoderError) throw encoderError;
        const localIdx = i - rangeStart;
        const localDone = localIdx + 1;
        const t = startS + i / safeFps;
        const sequential = i > 0;
        const dt = sequential ? (1 / safeFps) : 0;
        if (i === 0) {
          cameraSnap = true;
          resetPresentation();
          hudCanvas?.reset();
        }
        elapsed = t;
        renderSceneFrame(dt, sequential, false, true, false);

        if (hudCanvas && hudScene && hudCamera && hudBundle) {
          const slot = watchedSlot();
          const hudState = hudCanvas.computeState(slot, current[slot], elapsed, finished(slot));
          const dirty = updateHudCardCanvases(hudBundle, hudState);
          for (const key of ['keys', 'decision', 'feed', 'finish']) {
            if (dirty[key]) hudTextures[key].needsUpdate = true;
          }
          if (hudMeshes.feed) {
            hudMeshes.feed.visible = (hudState.feedItems?.length ?? 0) > 0 || Boolean(hudState.comboStreak?.visible);
          }
          if (hudMeshes.finish) {
            hudMeshes.finish.visible = Boolean(hudState.finishSummary?.visible);
          }
          renderer.autoClear = false;
          renderer.clearDepth();
          renderer.render(hudScene, hudCamera);
          renderer.autoClear = true;
        }

        // Zero-copy GPU-resident VideoFrame directly from the WebGL canvas.
        const timestampUs = Math.round(localIdx * 1_000_000 / safeFps);
        const videoFrame = new VideoFrame(renderer.domElement, { timestamp: timestampUs, duration: frameDurationUs });
        encoder.encode(videoFrame, { keyFrame: localIdx === 0 || (localIdx % keyFrameInterval) === 0 });
        videoFrame.close();

        while (encoder.encodeQueueSize > 8) {
          if (encoderError) throw encoderError;
          await new Promise(resolve => setTimeout(resolve, 2));
        }
        if (localDone % 60 === 0 || pendingBytes >= 1024 * 1024) {
          await new Promise(resolve => setTimeout(resolve, 0));
          await flushBatch(localDone, localDone % 60 === 0);
        }
      }

      await encoder.flush();
      if (encoderError) throw encoderError;
      await flushBatch(shardFrames, true);
      await uploadChain;

      const wallSeconds = Number(((performance.now() - startedMs) / 1000).toFixed(2));
      const avgFps = Number((shardFrames / Math.max(0.01, wallSeconds)).toFixed(2));
      const summary = {
        ok: true,
        mode: 'webcodecs',
        workerId,
        codec: chosenConfig.codec,
        hardwareAcceleration: chosenConfig.hardwareAcceleration ?? 'no-preference',
        frames: shardFrames,
        totalFrames,
        frameStart: rangeStart,
        frameEnd: rangeEnd,
        bytes: totalBytes,
        width: safeW,
        height: safeH,
        fps: safeFps,
        trackId: meta.track.id,
        duration: totalSeconds,
        wallSeconds,
        avgFps,
      };

      const doneRes = await fetch(`/__render_done?worker=${workerId}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(summary),
      });
      if (!doneRes.ok) throw Error(`/__render_done HTTP ${doneRes.status}`);
      return summary;
    } catch (err) {
      err.emittedChunks = emittedChunks;
      throw err;
    } finally {
      try { if (encoder.state !== 'closed') encoder.close(); } catch { /* ignore */ }
    }
  };

  try {
    for (let attempt = 0; attempt < attemptConfigs.length; attempt++) {
      const cfg = attemptConfigs[attempt];
      try {
        return await runEncodePass(cfg);
      } catch (err) {
        const canRetrySoftware = attempt + 1 < attemptConfigs.length
          && cfg.hardwareAcceleration === 'prefer-hardware'
          && (err?.emittedChunks ?? 0) === 0;
        if (canRetrySoftware) {
          console.warn(`[webcodecs#${workerId}] hardware session unavailable (${err?.message ?? err}), retrying with no-preference`);
          continue;
        }
        return { ok: false, fallbackReason: `WebCodecs encode failed: ${err?.message ?? err}` };
      }
    }
    return { ok: false, fallbackReason: 'No WebCodecs config succeeded' };
  } finally {
    forcedRenderSize = null;
    for (const item of hudDisposables) {
      try { item.dispose?.(); } catch { /* ignore */ }
    }
  }
}

async function exportAudioDeterministic({ startS = -3.2, maxSeconds = 0, slot } = {}) {
  const holdTailSec = defaultHoldTailSec();
  const spanSec = maxSeconds > 0 ? maxSeconds : Math.max(0.1, (totalSeconds + holdTailSec) - startS);
  const targetSlot = Number.isInteger(slot) && slot >= 0 && slot < participants.length ? slot : watchedSlot();
  const startedMs = performance.now();
  const result = await renderOfflineRaceAudio({
    library: loadedLibrary,
    audioConfig: {
      ...nativeCars[targetSlot].audioConfig,
      trackId: loadedBaseTrackId,
      presentationOffsetMs: meta.presentationOffsetMs,
    },
    chargeBoostBySpeed: meta.kart.chargeBoostBySpeed,
    raceSource,
    slot: targetSlot,
    startS,
    spanSec,
    trackMeta: { id: loadedBaseTrackId, folder: loadedBaseTrackId },
  });

  const res = await fetch('/__render_audio', {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: result.wavBytes,
  });
  if (!res.ok) throw Error(`/__render_audio HTTP ${res.status}`);

  return {
    ok: true,
    durationSec: Number(result.durationSec.toFixed(3)),
    sampleRate: result.sampleRate,
    bytes: result.wavBytes.byteLength,
    bgmLoaded: result.bgmLoaded,
    bgmTrack: result.bgmTrack,
    bgmError: result.bgmError ?? null,
    bgmAttempts: result.bgmAttempts ?? 1,
    bgmRmsDb: result.bgmRmsDb ?? null,
    sfxRmsDb: result.sfxRmsDb ?? null,
    mixRmsDb: result.mixRmsDb ?? null,
    counts: result.counts,
    wallSeconds: Number(((performance.now() - startedMs) / 1000).toFixed(2)),
  };
}

function choose(slot) {
  if (slot < 0 || slot >= participants.length) return;
  raceAudio?.reset();
  selected = slot;
  if (mode !== 'play') mode = 'follow';
  $('camera').value = mode; cameraSnap = true; updateUi(true);
}

function resetPresentation() {
  raceAudio?.reset();
  resetMechanicMotion();
  broadcastHud?.reset();
  nativeHud?.reset();
  nativeCars.forEach(car => { car.previousTime = undefined; });
}

function seekTo(seconds) {
  elapsed = Math.max(0, Math.min(totalSeconds, Number(seconds) || 0));
  cameraSnap = true;
  resetPresentation();
  updateCars();
  updateUi(true);
}

function wireMechanics() {
  mechanicElements = {
    hud: $('mechanic-hud'), rail: $('mechanic-rail'), toggle: $('mechanic-toggle'),
    source: $('mechanic-source'), chips: $('mechanic-chips'), labels: $('mechanic-rail-labels'),
    lanes: $('mechanic-rail-lanes'), body: $('mechanic-rail-body'), marks: $('mechanic-marks'),
    playhead: $('mechanic-playhead'), speed: $('mechanic-speed'), accel: $('mechanic-accel'),
    slip: $('mechanic-slip'), steer: $('mechanic-steer'), slipFill: $('mechanic-slip-fill'),
    driftFill: $('mechanic-drift-fill'), driftValue: $('mechanic-drift-value'),
    miniOpenFill: $('mechanic-mini-open-fill'), miniOpenValue: $('mechanic-mini-open-value'),
    miniFill: $('mechanic-mini-fill'), miniValue: $('mechanic-mini-value'), note: $('mechanic-note'),
    next: $('mechanic-next'),
  };
  mechanicChipElements = new Map();
  const chips = document.createDocumentFragment();
  for (const [kind, label] of MECHANIC_CHIPS) {
    const chip = document.createElement('span');
    chip.className = 'mechanic-chip';
    chip.dataset.kind = kind;
    chip.textContent = label;
    chips.append(chip);
    mechanicChipElements.set(kind, chip);
  }
  mechanicElements.chips.replaceChildren(chips);
  mechanicElements.toggle.disabled = false;
  mechanicElements.toggle.addEventListener('click', () => {
    setMechanicVisible(!mechanicVisible);
    updateMechanicPlayhead();
  });
  $('mechanic-hide').addEventListener('click', () => {
    setMechanicVisible(false);
    updateMechanicPlayhead();
  });
  mechanicElements.body.addEventListener('click', event => {
    if (!mechanicTrack) return;
    const rect = mechanicElements.body.getBoundingClientRect();
    if (rect.width <= 0) return;
    const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    seekTo(ratio * Math.min(mechanicTrack.duration || totalSeconds, totalSeconds));
  });
  setMechanicVisible(true);
}

function wire() {
  $('leaderboard').style.display = 'flex'; $('leaderboard').style.flexDirection = 'column';
  rows = participants.map((participant, slot) => {
    const color = COLORS[slot];
    const button = document.createElement('button'); button.className = 'racer';
    button.innerHTML = `<span class="rank">${slot + 1}</span><span class="swatch" style="background:${color}"></span><span class="name"></span><span class="result">准备</span>`;
    button.querySelector('.name').textContent = participant.name;
    button.addEventListener('click', () => choose(slot)); $('leaderboard').append(button); return button;
  });
  $('play').disabled = false; $('restart').disabled = false; $('timeline').disabled = false;
  $('sound').disabled = false;
  $('fullscreen').disabled = false;
  $('camera-play').disabled = false;
  $('camera').value = mode;
  wireMechanics();
  keyHud = new KeyHud({ race: replay, embedded, racerName, seek: seekTo, onChange: () => { redraw = true; } });
  const forceBroadcast = paramBroadcast === '1' ? true : paramBroadcast === '0' ? false : renderMode ? true : undefined;
  broadcastHud = new BroadcastHud({
    race: replay,
    raceSource,
    embedded,
    racerName,
    forceVisible: forceBroadcast,
    customTitle: paramTitle,
    onChange: () => { redraw = true; updateUi(true); },
  });
  const togglePlayCamera = () => {
    raceAudio.reset(); mode = mode === 'play' ? 'follow' : 'play';
    $('camera').value = mode; cameraSnap = true; updateUi(true);
  };
  $('camera-play').addEventListener('click', togglePlayCamera);
  $('fullscreen').addEventListener('click', () => { void toggleFullscreen(); });
  $('viewport').addEventListener('dblclick', () => { void toggleFullscreen(); });
  document.addEventListener('fullscreenchange', () => {
    if (document.fullscreenElement === $('race-stage')) { nativeFullscreen = true; setCleanView(true); }
    else if (nativeFullscreen) { nativeFullscreen = false; setCleanView(false); }
  });
  $('sound').addEventListener('click', () => {
    if (raceAudio.enabled) { soundWanted = false; raceAudio.disable(); }
    else { soundWanted = true; void requestSound(); }
  });
  $('volume').addEventListener('input', () => raceAudio.setVolume(Number($('volume').value) / 100));
  const highlights = replay.events.filter(event => event.type === 'slipstream-burst');
  $('draft-highlight').disabled = highlights.length === 0;
  if (embedded) {
    const retrySound = () => {
      if (!soundWanted) return;
      if (!raceAudio.enabled) void requestSound();
      else if (raceAudio.context?.state !== 'running') void raceAudio.context.resume().catch(() => {});
    };
    document.addEventListener('pointerdown', retrySound, { passive: true });
    document.addEventListener('keydown', retrySound);
    void requestSound();
  }
  const solo = participants.length === 1;
  document.body.classList.toggle('solo-render', renderMode && solo);
  if (solo) {
    $('draft-highlight').hidden = true;
    $('draft-status').hidden = true;
    for (const value of ['leader', 'pack']) $('camera').querySelector(`option[value="${value}"]`)?.remove();
    const stageNote = document.querySelector('.stage-note');
    if (stageNote) stageNote.textContent = '鼠标拖动环绕 · 滚轮拉近 · 空格暂停 · B 播报 HUD · K 键位 · F 全屏 · Esc 返回';
  } else {
    const stageNote = document.querySelector('.stage-note');
    const switchCars = participants.length > 9 ? '数字 1–9 或 [ / ] 换车' : `数字 1–${participants.length} 换车`;
    if (stageNote) stageNote.textContent = `鼠标拖动环绕 · 滚轮拉近 · 空格暂停 · ${switchCars} · B 播报 HUD · K 键位 · F 全屏 · Esc 返回`;
  }
  $('draft-highlight').addEventListener('click', () => {
    highlightIndex = (highlightIndex + 1) % highlights.length;
    const event = highlights[highlightIndex];
    elapsed = Math.max(0, event.timeMs / 1000 - (meta.rules.slipstream.chargeMs + 300) / 1000); playing = true;
    speed = .5; $('speed').value = '0.5';
    resetPresentation(); choose(event.slot); updateCars(); updateUi(true);
  });
  $('timeline').max = totalSeconds; $('duration').textContent = `全程 ${formatTime(totalSeconds)}`;
  $('play').addEventListener('click', () => { if (elapsed >= totalSeconds) { elapsed = -3; cameraSnap = true; resetPresentation(); } playing = !playing; if (!playing) raceAudio.reset(); updateUi(true); });
  $('restart').addEventListener('click', () => { elapsed = -3; playing = true; cameraSnap = true; resetPresentation(); updateUi(true); });
  $('speed').addEventListener('change', () => { speed = Number($('speed').value); });
  $('camera').addEventListener('change', () => {
    raceAudio.reset(); mode = $('camera').value;
    if (mode !== 'play') useOrbitCamera();
    cameraSnap = true; updateUi(true);
  });
  $('timeline').addEventListener('input', () => seekTo($('timeline').value));
  const freeCamera = () => {
    useOrbitCamera(); mode = 'free'; $('camera').value = mode; updateUi(true);
  };
  let pointerStart;
  renderer.domElement.addEventListener('pointerdown', event => { pointerStart = [event.clientX, event.clientY]; });
  renderer.domElement.addEventListener('pointermove', event => {
    if (pointerStart && Math.hypot(event.clientX - pointerStart[0], event.clientY - pointerStart[1]) > 4) freeCamera();
  });
  renderer.domElement.addEventListener('pointerup', () => { pointerStart = undefined; });
  renderer.domElement.addEventListener('pointercancel', () => { pointerStart = undefined; });
  renderer.domElement.addEventListener('wheel', freeCamera, { passive: true });
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && cleanView) { void toggleFullscreen(); return; }
    if (event.code === 'KeyF' && !['INPUT', 'SELECT', 'TEXTAREA'].includes(event.target.tagName)) {
      event.preventDefault(); if (!event.repeat) void toggleFullscreen(); return;
    }
    if (event.code === 'KeyP' && !['INPUT', 'SELECT', 'TEXTAREA'].includes(event.target.tagName)) {
      event.preventDefault(); if (!event.repeat) togglePlayCamera(); return;
    }
    if (event.code === 'KeyB' && !['INPUT', 'SELECT', 'TEXTAREA'].includes(event.target.tagName)) {
      event.preventDefault(); if (!event.repeat) broadcastHud?.setVisible(!broadcastHud.visible); return;
    }
    if (event.code === 'KeyK' && !['INPUT', 'SELECT', 'TEXTAREA'].includes(event.target.tagName)) {
      event.preventDefault(); if (!event.repeat) keyHud.setVisible(!keyHud.visible); return;
    }
    if (event.code === 'KeyM' && !['INPUT', 'SELECT', 'TEXTAREA'].includes(event.target.tagName)) {
      event.preventDefault(); if (!event.repeat) {
        setMechanicVisible(!mechanicVisible); updateMechanicPlayhead();
      }
      return;
    }
    if (['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON'].includes(event.target.tagName)) return;
    if (event.code === 'Space') { event.preventDefault(); $('play').click(); }
    if (/^[1-9]$/.test(event.key) && Number(event.key) <= participants.length) choose(Number(event.key) - 1);
    if (event.code === 'BracketLeft') choose((selected - 1 + participants.length) % participants.length);
    if (event.code === 'BracketRight') choose((selected + 1) % participants.length);
  });
  document.addEventListener('visibilitychange', () => { previousNow = undefined; redraw = true; if (document.hidden) raceAudio.reset(); });
  window.addEventListener('pagehide', () => { raceAudio.disable(); void raceAudio.context?.close(); });
  const finishCount = replay.standings.filter(row => row.raceMs !== null).length;
  const unfinished = replay.standings.find(row => row.raceMs === null);
  const farthest = unfinished && Number.isFinite(unfinished.distance) ? ` · 未完赛 · 最远 ${Math.round(unfinished.distance)} 米` : "";
  const mergedKsv = meta.replay?.source === 'dual-ksv';
  const ksvInputs = Math.max(0, Number(meta.replay?.inputs?.length) || 0);
  const ksvLabel = ksvInputs === 1 ? 'KSV 回放' : 'KSV 合成回放';
  $('race-summary').textContent = solo
    ? `${mergedKsv ? ksvLabel : '单车计时回放'} · ${finishCount}/1 完赛${farthest} · 16 ms 物理步长 · 原版赛车与特效`
    : `${mergedKsv ? ksvLabel : '真实比赛回放'} · ${finishCount}/${participants.length} 完赛 · 尾流${meta.rules.slipstream.enabled ? '开启' : '关闭'} · 落后补偿${meta.rules.catchup ? '开启' : '关闭'} · 全场爆发 ${highlights.length} 次 · 原版赛车与特效`;
}

async function boot() {
  const replayId = new URLSearchParams(location.search).get('id');
  raceSource = await ReplaySource.load(replayId ? `/api/race?id=${encodeURIComponent(replayId)}` : '/api/race');
  replay = raceSource.race; meta = replay.metadata; participants = replay.participants;
  totalSeconds = raceSource.durationSeconds;
  const solo = participants.length === 1;
  const mergedKsv = meta.replay?.source === 'dual-ksv';
  const ksvInputs = Math.max(0, Number(meta.replay?.inputs?.length) || 0);
  const ksvLabel = ksvInputs === 1 ? 'KSV 回放' : 'KSV 合成回放';
  const ksvSourceText = ksvInputs === 1 ? '本回放直接读取 1 份 KSV'
    : ksvInputs > 1 ? `本回放由 ${ksvInputs} 份 KSV 合成` : '本回放由多份 KSV 合成';
  document.title = mergedKsv ? `${meta.track.name} · ${ksvInputs === 1 ? ksvLabel : `${participants.length} 人同场回放`}`
    : solo ? `${meta.track.name} · AI 单车计时` : `${meta.track.name} · AI 比赛观战`;
  $('race-title').textContent = mergedKsv ? (ksvInputs === 1 ? ksvLabel : `${participants.length} 人同场回放`)
    : solo ? 'AI 单车计时' : `${participants.length} 个 AI，同场竞速`;
  const winner = replay.standings.find(row => row.rank === 1) || replay.standings[0];
  const finishText = Number.isFinite(winner?.raceMs) ? ` · 完赛 ${formatTime(winner.raceMs / 1000)}`
    : Number.isFinite(winner?.distance) ? ` · 未完赛 · 最远 ${Math.round(winner.distance)} 米` : '';
  const kartNames = [...new Set(participants.map(row => row.kart?.name || meta.kart.name))];
  const kartText = kartNames.length === 1 ? `${participants.length} 辆 ${kartNames[0]}`
    : `${participants.length} 辆赛车（${kartNames.join(' / ')}）`;
  $('race-meta').textContent = `${meta.track.name} · ${meta.laps} 圈 · ${kartText}${finishText}`;
  const draft = meta.rules.slipstream;
  $('rules-note').textContent = mergedKsv
    ? `${ksvSourceText}（${participants.length} 位车手）。点击车手切换跟随；位置与朝向来自录像，速度、圈数和完赛时间由录制帧推算，不更新模型。`
    : solo ? '本回放只有这一辆车，单独计时，不更新模型。'
    : `点击车手切换跟随。${draft.enabled ? `尾流：跟车蓄力 ${draft.chargeMs / 1000} 秒 → 爆发 → 冷却 ${draft.cooldownMs / 1000} 秒，再重新蓄力。` : '本局关闭尾流。'}每辆车独立计时。本局使用已有 AI，不更新模型。`;
  installWorldOverrides(_L);
  const bundle = await loadLegacyResourceBundle('p3553', event => {
    if (!event.background) progress('正在读取原始游戏场景', `${event.file} · ${(event.loadedBytes / 1048576).toFixed(1)} MB`);
  });
  const library = await Sw.load(bundle.sources, undefined, bundle.archiveIndexes);
  loadedLibrary = library;
  // Same bold font resource as the native multiplayer name/rank display.
  await f5('KartSim Spectator Names', await U1(library, ['gui_/font'], 'SourceHanSansCN-Bold', '.otf').bytes());
  progress(`正在装配${meta.track.name}`, mergedKsv ? (ksvInputs === 1 ? '即将开始 KSV 回放…'
    : `即将开始 ${participants.length} 位车手的 KSV 合成回放…`)
    : solo ? '即将开始单车计时…' : `即将开始 ${participants.length} 个 AI 的同场比赛…`);
  const source = { importer: new Tr(), toonStageBinding: new ha(), getLibrary: () => library,
    generationValue: () => 1, isGenerationCurrent: () => true,
    requireAsset: path => { const file = library.get(path); if (!file) throw Error(`缺少资源 ${path}`); return file; } };
  const builder = new ul(source);
  // A virtual map is collision-only; its artwork and audio come from the base track.
  // Reverse recordings use the same folder's track_rvs.1s, never an _rvs folder.
  const trackAsset = await resolveTrackAsset(library, meta.track.id);
  const baseTrackId = trackAsset.trackId;
  loadedBaseTrackId = baseTrackId;
  map = await builder.loadAssetMap(trackAsset.path, baseTrackId);
  world = new _L(map.data, map.scene, map.renderScene, map.skydome);
  // The game anchors its animated track at START - phase; the replay clock starts at START.
  // Without this, presses and other PRS obstacles show about 464 ms late in the viewer.
  world.resetSceneClock?.(meta.presentationOffsetMs - START_OBSTACLE_PHASE_MS);
  scenery = new Scene(); scenery.matrixWorldAutoUpdate = false; scenery.add(world.group);
  nativeCars = await loadRaceKarts(builder, library, map, scenery,
    participants.map(row => ({ kartId: row.kart?.id ?? meta.kart.id, characterId: row.character?.id })),
    progress, participants.length);
  // The effects of a driven kart, for a race of up to eight (a larger merged field is thinned out instead, see
  // detail-policy.mjs). A replay still plays when they cannot be loaded.
  extras = participants.length > FULL_DETAIL_KARTS ? undefined
    : await RaceExtras.load(library, map, scenery, world, nativeCars,
      participants.map(row => row.kart?.id ?? meta.kart.id), progress, { boostBlur: boostBlurEnabled })
      .catch(error => { console.warn('回放的驾驶特效没有加载：', error); return undefined; });
  nativeHud = renderBackend === 'audio-only' ? undefined
    : await NativeRaceHud.load({
      library,
      map,
      nativeCar: nativeCars[0],
      participantCount: participants.length,
    }).catch(error => { console.warn('原生游戏 HUD 未加载：', error); return undefined; });
  raceAudio = new RaceAudio(library, { ...nativeCars[0].audioConfig,
    trackId: baseTrackId, presentationOffsetMs: meta.presentationOffsetMs }, meta.kart.chargeBoostBySpeed,
    updateSoundUi, raceSource);
  nativeCars.forEach((car, slot) => { COLORS[slot] = car.color; });
  overlay = new Scene(); vehicles = participants.map((_, slot) => kart(slot)); vehicles.forEach(car => overlay.add(car));
  trackBounds = new Box3();
  map.data.sections.forEach(section => section.frames.forEach(frame => trackBounds.expandByPoint(new Vector3(frame.position.x, frame.position.y, frame.position.z))));
  renderer = new WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: renderMode && renderBackend === 'webcodecs' });
  renderer.setPixelRatio(renderPixelRatio(devicePixelRatio, $('viewport').clientWidth, $('viewport').clientHeight));
  renderer.info.autoReset = false;
  renderer.outputColorSpace = SRGBColorSpace; renderer.setClearColor('#7fa6b7'); $('viewport').append(renderer.domElement);
  camera = new PerspectiveCamera(65, 1, .15, 15000); controls = new OrbitControls(camera, renderer.domElement);
  driveCamera = new Ol(); driveCamera.configureP3528ResolutionMode();
  controls.enableDamping = true; controls.maxDistance = 6000; controls.minDistance = 4;
  controls.addEventListener('change', () => { redraw = true; });
  const viewport = $('viewport');
  viewportSize = { width: Math.max(1, viewport.clientWidth), height: Math.max(1, viewport.clientHeight) };
  new ResizeObserver(([entry]) => {
    viewportSize = { width: Math.max(1, Math.round(entry.contentRect.width)),
      height: Math.max(1, Math.round(entry.contentRect.height)) };
    redraw = true;
  }).observe(viewport);
  progress('正在预热赛车与场景', '提前编译材质和上传贴图，减少比赛中的首次卡顿…');
  Hn(renderer, scenery);
  if (world.skydome) Hn(renderer, world.skydome);
  wire(); updateCars(); moveCamera(0); updateUi(true); $('loading').hidden = true;
  window.__raceViewer = {
    snapshot: () => ({ ready: true, elapsed, playing, selected, mode, rendered, error: renderError,
      vehicleCount: vehicles.length, track: meta.track.id, loadedModel: map.path,
      fullDetail: kartDetail(nativeCars.length, {}) === undefined, pixelRatio: renderer.getPixelRatio(),
      kartsDrawn: nativeCars.filter(car => car.view.root.visible).length,
      extras: extras?.snapshot() ?? null,
      nativeModels: nativeCars.map(car => ({ kart: car.modelPath, character: car.characterPath,
        animationState: car.asset.imported.animation.state, wheelAngle: car.view.wheelPresentation.mainAngle,
        riderVertices: car.character?.object.getObjectByName('ReCharacter:P3528Cull')?.children.length ?? 0 })),
      order: ranking().map(row => row.slot), positions: current.map(row => row.slice(0, 3)),
      nativeTriangles: renderer.info.render.triangles, totalSeconds, audio: raceAudio.snapshot(),
      nativeHud: Boolean(nativeHud),
      keys: keyHud.snapshot(), broadcast: broadcastHud.snapshot() }),
    seek: seconds => seekTo(seconds),
    // The player effects themselves, for a look at them from the console.
    extras,
  };
  window.__kartRenderController = {
    ready: renderReadyPromise,
    renderAt: renderAtDeterministic,
    exportWebCodecs: exportWebCodecsDeterministic,
    exportAudio: exportAudioDeterministic,
  };
  if (renderMode) {
    playing = false;
    redraw = false;
    if (renderBackend !== 'webcodecs' && renderBackend !== 'audio-only') {
      await renderAtDeterministic(0);
    }
    resolveRenderReady({
      duration: totalSeconds,
      finished: replayHasFinished(),
      laps: meta.laps,
      trackId: meta.track.id,
      trackName: meta.track.name,
      participants: participants.length,
    });
  } else {
    resolveRenderReady({
      duration: totalSeconds,
      finished: replayHasFinished(),
      laps: meta.laps,
      trackId: meta.track.id,
      trackName: meta.track.name,
      participants: participants.length,
    });
    requestAnimationFrame(draw);
  }
}

boot().catch(error => {
  console.error(error);
  progress('比赛观战载入失败', error.message);
  window.__raceViewerError = String(error.stack || error);
  rejectRenderReady(error);
});
