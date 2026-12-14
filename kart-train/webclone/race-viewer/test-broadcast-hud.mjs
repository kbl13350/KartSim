import assert from 'node:assert/strict';
import { COLUMNS, INPUT_KEYS, S, keyMask } from '../race/race-format.mjs';
import { buildKeyTrack } from './key-track.mjs';
import { buildMechanicTrack } from './mechanic-track.mjs';
import {
  TIMELINE_KEY_LANES,
  TIMELINE_MECHANIC_LANES,
  activeKeyChips,
  activeTechniqueBadgeAt,
  boostCountAt,
  buildFinishSummary,
  buildTechniqueFeed,
  buildTechniqueTrack,
  classifySlipAngle,
  comboStreakAt,
  computeSlotStats,
  describeDecision,
  describeKeyAction,
  encodeWavPcm16,
  extractAiTelemetry,
  fixedStatusBadgeAt,
  formatBroadcastClock,
  formatFooterTelemetry,
  formatKeyComboBadge,
  isMiniBoostKeyActive,
  isQuickPullActiveAt,
  isSuperStartKeyActive,
  keyVisualLevelAt,
  keyVisualLevelsAt,
  kpsAt,
  kpsCurveAt,
  kpsHistogramAt,
  pressCountAt,
  pressPulsesAt,
  quantizedKpsAt,
  quickPullAlphaAt,
  retryWithBackoff,
  selectWebCodecsConfigs,
  signedSlipAngleDeg,
  sinceLastPressAt,
  sliceTimelineEvents,
  sliceTimelineWindow,
  summarizeTechniques,
  techniqueFeedAt,
  upGoldStateAt,
  wallHitCountAt,
  zoneLabelAt,
} from './broadcast-hud-logic.mjs';
import {
  computeHudCardLayouts,
  createHudCardCanvases,
  drawBroadcastHudCanvas,
  drawDualTimelineTracks,
  updateHudCardCanvases,
} from './broadcast-hud-canvas.js';

const mask = (...keys) => keyMask(Object.fromEntries(keys.map(key => [key, true])));
const close = (actual, expected, msg) => assert.ok(Math.abs(actual - expected) < 1e-6, msg ?? `${actual} ≈ ${expected}`);

// 1. pressCountAt: O(log N) exact cumulative key-down edge transitions
{
  const race = {
    metadata: { tickMs: 100, ticks: 20 },
    inputs: {
      keys: [...INPUT_KEYS],
      slots: [{
        repeat: 1,
        changes: [
          [0, mask('up')],                      // +1 (up) => 1
          [4, mask('up', 'left', 'drift')],     // +2 (left, drift) => 3
          [8, mask('up', 'right')],             // +1 (right) => 4
          [12, 0],                              // +0 (all released) => 4
          [15, mask('boost', 'up')],            // +2 (boost, up) => 6
          [20, 0],
        ],
      }],
    },
  };
  const track = buildKeyTrack(race, 0);
  assert.equal(pressCountAt(track, -1), 0);
  assert.equal(pressCountAt(track, 0), 1);
  assert.equal(pressCountAt(track, 0.39), 1);
  assert.equal(pressCountAt(track, 0.4), 3);
  assert.equal(pressCountAt(track, 0.8), 4);
  assert.equal(pressCountAt(track, 1.2), 4);
  assert.equal(pressCountAt(track, 1.49), 4);
  assert.equal(pressCountAt(track, 1.5), 6);
  assert.equal(pressCountAt(track, 10), 6);
  const sumStats = Object.values(track.stats).reduce((acc, item) => acc + item.presses, 0);
  assert.equal(pressCountAt(track, track.duration), sumStats);

  // Unavailable track returns 0 cleanly
  const missing = buildKeyTrack({ metadata: { tickMs: 16, ticks: 100 } }, 0);
  assert.equal(pressCountAt(missing, 0.5), 0);
}

// 2. boostCountAt: seamless chained Ctrl nitro counting + mechanicTrack fallback
{
  const keyTrack = buildKeyTrack({
    metadata: { tickMs: 100, ticks: 50 },
    inputs: {
      keys: [...INPUT_KEYS],
      slots: [{
        changes: [
          [0, mask('up')],
          [5, mask('up', 'boost')],
          [6, mask('up')],
          [15, mask('up', 'boost')],
          [16, mask('up')],
          [30, mask('up', 'boost')],
          [31, mask('up')],
        ],
      }],
    },
  }, 0);
  const fakeMechanic = {
    lanes: { boost: [{ start: 0, end: 0.8 }, { start: 0.5, end: 4.0 }] },
    events: [{ kind: 'start', time: 0 }],
  };
  assert.equal(boostCountAt(fakeMechanic, -0.5, keyTrack), 0);
  assert.equal(boostCountAt(fakeMechanic, 0.4, keyTrack), 0);
  assert.equal(boostCountAt(fakeMechanic, 0.5, keyTrack), 1);
  assert.equal(boostCountAt(fakeMechanic, 1.5, keyTrack), 2);
  assert.equal(boostCountAt(fakeMechanic, 3.0, keyTrack), 3);

  // Fallback without keyTrack excludes start-boost segment at t=0
  assert.equal(boostCountAt(fakeMechanic, 0.2), 0);
  assert.equal(boostCountAt(fakeMechanic, 0.6), 1);
}

// 3. classifySlipAngle: exact 4 zones + ready + finished
{
  assert.deepEqual(classifySlipAngle(15, 0, false), { zone: 'ready', color: 'sky', label: '发车待命', deg: 0, ratio: 0 });
  assert.deepEqual(classifySlipAngle(54, -2, false), { zone: 'ready', color: 'sky', label: '发车待命', deg: 0, ratio: 0 });
  assert.deepEqual(classifySlipAngle(32, 95, true), { zone: 'finished', color: 'emerald', label: '冲线完赛', deg: 0, ratio: 0 });

  const grip = classifySlipAngle(-15, 5, false);
  assert.equal(grip.zone, 'grip');
  assert.equal(grip.color, 'sky');
  assert.equal(grip.label, '纯抓地');
  close(grip.ratio, (15 / 20) * 0.28);

  const trans = classifySlipAngle(35, 10, false);
  assert.equal(trans.zone, 'transition');
  assert.equal(trans.color, 'amber');
  assert.equal(trans.label, '过弯过渡');
  assert.ok(trans.ratio >= 0.28 && trans.ratio < 0.66);

  const golden = classifySlipAngle(54.8, 20, false);
  assert.equal(golden.zone, 'golden');
  assert.equal(golden.color, 'emerald');
  assert.equal(golden.label, '黄金拖漂');
  assert.ok(golden.ratio >= 0.66 && golden.ratio < 0.78);

  const over = classifySlipAngle(62, 25, false);
  assert.equal(over.zone, 'overslip');
  assert.equal(over.color, 'rose');
  assert.equal(over.label, '大角控滑');
  assert.ok(over.ratio >= 0.78 && over.ratio <= 1);
}

// 4. Gold 小喷! keycap state & describeKeyAction
{
  assert.equal(isMiniBoostKeyActive(mask('up'), { mini: true }, { elapsed: 12 }), true);
  assert.equal(isMiniBoostKeyActive(mask('up'), { mini: false }, { elapsed: 12 }), false);
  assert.equal(isMiniBoostKeyActive(mask('up'), { mini: true }, { elapsed: 12, finished: true }), false);

  assert.equal(describeKeyAction(0, {}, { elapsed: -1 }), '等待发车信号');
  assert.equal(describeKeyAction(0, {}, { elapsed: 95, finished: true, wallHits: 0 }), '冲线完成 · 0 撞击');
  assert.equal(describeKeyAction(0, {}, { elapsed: 40, partial: true, progressM: 4120.4 }), '半程回放结束 · 4120m');
  assert.equal(describeKeyAction(mask('up', 'boost'), {}, { elapsed: 10 }), '释放氮气 · 全速推进');
  assert.equal(describeKeyAction(mask('up'), { mini: true }, { elapsed: 12 }), '松 ↑ 瞬按 · 触发小喷');
  assert.equal(describeKeyAction(mask('up', 'exceed'), {}, { elapsed: 15 }), '触发 EX 高能瞬时加速');
  assert.equal(describeKeyAction(mask('up', 'drift', 'left', 'right'), {}, { elapsed: 15 }), 'Shift + ←→ 双键切弯控漂');
  assert.equal(describeKeyAction(mask('up', 'drift', 'right'), {}, { elapsed: 15 }), 'Shift + → 右向切弯起漂');
  assert.equal(describeKeyAction(mask('up', 'drift', 'left'), {}, { elapsed: 15 }), 'Shift + ← 左向切弯起漂');
  assert.equal(describeKeyAction(mask('up', 'left'), { drift: true }, { elapsed: 15 }), '松 Shift 反打维持拖漂');
  assert.equal(describeKeyAction(mask('up', 'left', 'right'), {}, { elapsed: 15 }), '← + → 双键快拉控角');
  assert.equal(describeKeyAction(mask('up', 'left'), {}, { elapsed: 15 }), '← 精准贴内微调');
  assert.equal(describeKeyAction(mask('up', 'right'), {}, { elapsed: 15 }), '→ 精准贴内微调');
  assert.equal(describeKeyAction(mask('up'), {}, { elapsed: 15 }), '全油门直行推进');
  assert.equal(describeKeyAction(0, {}, { elapsed: 15 }), '滑行控速过渡');
}

// 5. describeDecision: all key states + >=0.35s anti-flicker hysteresis + backward seek
{
  const cd = describeDecision({ elapsed: -2 });
  assert.equal(cd.id, 'countdown');

  const start = describeDecision({ elapsed: 0.3, flags: { start: true } }, cd);
  assert.equal(start.id, 'start_boost');

  const approach = describeDecision({ elapsed: 5.0, kmh: 180, slipDeg: 5 }, null);
  assert.equal(approach.id, 'approach');

  // Non-critical flicker within <0.35s holds previous state
  const held1 = describeDecision({ elapsed: 5.15, flags: { drift: true }, slipDeg: 35 }, approach);
  assert.equal(held1.id, 'approach');
  const held2 = describeDecision({ elapsed: 5.34, flags: { drift: true }, slipDeg: 35 }, held1);
  assert.equal(held2.id, 'approach');

  // After >=0.35s, transitions cleanly
  const drifted = describeDecision({ elapsed: 5.36, flags: { drift: true }, slipDeg: 35 }, held2);
  assert.equal(drifted.id, 'drifting');

  // Immediate tactical event (nitro chain) interrupts non-critical state right away
  const nitro = describeDecision({
    elapsed: 5.40, mask: mask('up', 'boost'), nitroCount: 12, nitroJustTriggered: true,
  }, drifted);
  assert.equal(nitro.id, 'nitro_chain');
  assert.ok(nitro.title.includes('第 12 瓶'));

  // Brief Ctrl release holds nitro banner for 0.35s so viewer can read it
  const nitroHeld = describeDecision({ elapsed: 5.50, mask: mask('up'), kmh: 280, slipDeg: 4 }, nitro);
  assert.equal(nitroHeld.id, 'nitro_chain');

  // Mini boost & EX & hairpin & golden drift & dual-LR & final sprint & finish & partial
  const mini = describeDecision({ elapsed: 6.0, flags: { mini: true } }, null);
  assert.equal(mini.id, 'mini_boost');
  assert.equal(mini.tone, 'gold');

  const ex = describeDecision({ elapsed: 7.0, flags: { exceed: true } }, null);
  assert.equal(ex.id, 'exceed');

  const hairpin = describeDecision({ elapsed: 8.0, flags: { drift: true }, slipDeg: 61, zoneLabel: 'L1 · 发卡弯 HP45' }, null);
  assert.equal(hairpin.id, 'hairpin');
  assert.equal(hairpin.tone, 'rose');

  const golden = describeDecision({ elapsed: 9.0, flags: { drift: true }, slipDeg: 53.5 }, null);
  assert.equal(golden.id, 'golden_drift');

  const dualLR = describeDecision({ elapsed: 10.0, mask: mask('up', 'left', 'right'), slipDeg: 10 }, null);
  assert.equal(dualLR.id, 'dual_lr');

  const sprint = describeDecision({ elapsed: 90.0, lap: 2, laps: 2, distance: 7100, totalDist: 7400, kmh: 270, slipDeg: 2 }, null);
  assert.equal(sprint.id, 'final_sprint');

  const fin = describeDecision({ elapsed: 95.36, finished: true, wallHits: 0, lapSplits: [48.41, 46.95], totalDecisions: 5720, hz: 60 }, approach);
  assert.equal(fin.id, 'finished');
  assert.ok(fin.title.includes('0 撞击'));

  const partial = describeDecision({ elapsed: 40, partial: true, progressM: 2890, peakKmh: 286, wallHits: 2 }, approach);
  assert.equal(partial.id, 'partial');
  assert.ok(partial.title.includes('2890m'));

  // Backward seek resets cleanly
  const rewound = describeDecision({ elapsed: 2.0, kmh: 240, slipDeg: 3 }, nitro);
  assert.equal(rewound.id, 'straight');
}

// 6. zoneLabelAt: village_R01 landmarks + generic tracks (mine_R05, etc.)
{
  const seen = new Set();
  for (let pct = 0; pct <= 99; pct += 4) {
    const label = zoneLabelAt('village_R01', 1, (pct / 100) * 3711, 7422, 2);
    assert.ok(label.startsWith('L1 · '));
    seen.add(label.slice(5));
  }
  for (const expected of ['起步 / 1号弯', '大左C弯', '大右C弯', '连续上坡弯', '高架入口弯', '高架高速直道', '高架出弯', '后段右C弯', '发卡弯 HP45', '终点冲刺弯']) {
    assert.ok(seen.has(expected), `village_R01 should include ${expected}`);
  }
  assert.equal(zoneLabelAt('village_R01', 2, 7300, 7422, 2), 'L2 · 终点冲刺弯');
  assert.equal(zoneLabelAt('mine_R05', 1, 1250, 5000, 2), 'L1 · 1.25km (25%)');
  assert.equal(zoneLabelAt('mine_R05', 2, 4736, 9472, 2), 'L2 · 4.74km (50%)');
}

// 7. Honest footer telemetry: never fabricates probs or V(s)
{
  const honest = formatFooterTelemetry({
    aiTelemetry: null, kmh: 282, peakKmh: 294, accel: 12.4, boostStateLabel: '氮气', progressM: 1842,
  });
  assert.ok(!honest.left.includes('置信度'));
  assert.ok(!honest.right.includes('V(s)'));
  assert.ok(honest.left.includes('282 km/h'));
  assert.ok(honest.left.includes('氮气'));
  assert.equal(honest.right, '进度 1842m');

  const withRealModel = formatFooterTelemetry({
    aiTelemetry: { probs: { '左转': 0.98, '松漂': 0.99 }, value: 27, inferenceMs: 0.3 },
    kmh: 282, peakKmh: 294, accel: 4, progressM: 1842,
  });
  assert.equal(withRealModel.left, '置信度: 左转 98% · 松漂 99%');
  assert.equal(withRealModel.right, 'V(s) +27');

  const raceWithTelemetry = {
    frames: [{ aiTelemetry: [{ probs: [{ label: '直行', prob: 0.91 }], value: -12, inferenceMs: 0.28 }] }],
  };
  const extracted = extractAiTelemetry(raceWithTelemetry, 0, 0);
  assert.equal(extracted.value, -12);
  assert.equal(extracted.inferenceMs, 0.28);
  assert.equal(extractAiTelemetry({ frames: [{}] }, 0, 0), null);
}

// 8. computeSlotStats & wallHitCountAt & formatBroadcastClock
{
  const mkRow = (kmh, distance, lap) => {
    const row = new Array(COLUMNS.length).fill(0);
    row[S.kmh] = kmh;
    row[S.distance] = distance;
    row[S.lap] = lap;
    return row;
  };
  const syntheticRace = {
    metadata: { tickMs: 16, ticks: 5000, laps: 2 },
    frames: [
      { tick: 0, cars: [mkRow(0, 0, 1)] },
      { tick: 2500, cars: [mkRow(275, 3700, 1)] },
      { tick: 2600, cars: [mkRow(288, 3800, 2)] },
      { tick: 5000, cars: [mkRow(260, 7422, 2)] },
    ],
    standings: [{ slot: 0, rank: 1, outcome: 'finished', raceMs: 80000 }],
    events: [{ type: 'collision', kind: 'wall', slot: 0, timeMs: 12000, strength: 8 }],
  };
  const stats = computeSlotStats(syntheticRace, 0);
  assert.equal(stats.peakKmh, 288);
  assert.equal(stats.maxDistance, 7422);
  assert.equal(stats.lapSplits.length, 2);
  close(stats.lapSplits[0], 41.6);
  close(stats.lapSplits[1], 38.4);

  const mech = buildMechanicTrack(syntheticRace, 0);
  const walls = mech.events.filter(e => e.kind === 'wall');
  assert.equal(wallHitCountAt(walls, 10), 0);
  assert.equal(wallHitCountAt(walls, 12.1), 1);

  assert.equal(formatBroadcastClock(95.363), '1:35.363');
  assert.equal(formatBroadcastClock(0), '0:00.000');
}

// 9. selectWebCodecsConfigs, encodeWavPcm16 & drawBroadcastHudCanvas
{
  const cfgs1080 = selectWebCodecsConfigs({ width: 1920, height: 1080, fps: 60, bitrate: 18_000_000 });
  assert.ok(cfgs1080.length >= 6);
  assert.equal(cfgs1080[0].codec, 'avc1.64002a');
  assert.equal(cfgs1080[0].hardwareAcceleration, 'prefer-hardware');
  assert.equal(cfgs1080[0].latencyMode, 'realtime');
  assert.deepEqual(cfgs1080[0].avc, { format: 'annexb' });
  assert.ok(cfgs1080.some(c => c.hardwareAcceleration === 'no-preference'));

  const cfgs4k = selectWebCodecsConfigs({ width: 3840, height: 2160, fps: 60 });
  assert.equal(cfgs4k[0].codec, 'avc1.640033');

  // WAV PCM16 encoding header & sample check
  const wav = encodeWavPcm16([new Float32Array([0, 0.5, -1.0, 1.0]), new Float32Array([0, -0.5, 1.0, -1.0])], 48000);
  assert.equal(wav.byteLength, 44 + 4 * 2 * 2);
  const view = new DataView(wav.buffer, wav.byteOffset, wav.byteLength);
  assert.equal(String.fromCharCode(...wav.slice(0, 4)), 'RIFF');
  assert.equal(String.fromCharCode(...wav.slice(8, 12)), 'WAVE');
  assert.equal(view.getUint16(22, true), 2);
  assert.equal(view.getUint32(24, true), 48000);
  assert.equal(view.getUint16(34, true), 16);
  assert.equal(view.getInt16(44, true), 0);
  assert.equal(view.getInt16(44 + 4, true), Math.round(0.5 * 32767));
  assert.equal(view.getInt16(44 + 8, true), -32768);

  // Canvas 2D Broadcast HUD drawing smoke test (5-color keycap card + dual-track rolling timeline + slip gauge)
  const drawnText = [];
  const mockGrad = { addColorStop() {} };
  const mockCtx = {
    save() {}, restore() {}, beginPath() {}, closePath() {}, moveTo() {}, lineTo() {},
    quadraticCurveTo() {}, clip() {}, arcTo() {}, arc() {}, roundRect() {}, fill() {}, stroke() {}, fillRect() {},
    createLinearGradient() { return mockGrad; },
    measureText(str) { return { width: String(str).length * 8 }; },
    fillText(str) { drawnText.push(String(str)); },
  };
  const mockMechTrack = {
    lanes: {
      drift: [{ start: 11.8, end: 13.0 }],
      miniOpportunity: [{ start: 13.0, end: 13.5 }],
      mini: [{ start: 12.4, end: 12.9 }],
      boost: [{ start: 11.0, end: 14.0 }],
      dual: [],
      exceed: [],
    },
    events: [{ kind: 'mini', time: 12.4 }],
  };
  const mockKeyTrack = {
    lanes: {
      up: [{ start: 10.0, end: 15.0 }],
      left: [{ start: 12.0, end: 12.8 }],
      right: [{ start: 12.8, end: 13.6 }],
      drift: [{ start: 11.8, end: 12.2 }],
      boost: [{ start: 11.0, end: 11.1 }],
      exceed: [],
    },
  };
  drawBroadcastHudCanvas(mockCtx, {
    elapsed: 12.5, finished: false, partial: false,
    mask: mask('up', 'left'), miniKey: true, upSub: '小喷!',
    keysRate: '125Hz · 8ms', keysCombo: '↑·小喷 + ←', keysCount: '累计按键 128',
    slip: { deg: 53.2, label: '黄金拖漂', color: 'emerald', ratio: 0.72 },
    mechanicTrack: mockMechTrack,
    keyTrack: mockKeyTrack,
  }, 1920, 1080);
  assert.ok(drawnText.includes('AI 实时按键'));
  assert.ok(drawnText.includes('小喷!'));
  assert.ok(drawnText.includes('机制 · 指法时间轴'));
  assert.ok(drawnText.includes('车身滑角'));
  assert.ok(drawnText.some(t => t.includes('黄金拖漂')));
  assert.ok(drawnText.includes('漂移') && drawnText.includes('氮气') && drawnText.includes('Shift'));

  // Shared dual-track timeline standalone smoke test
  const tlText = [];
  drawDualTimelineTracks({ ...mockCtx, fillText(str) { tlText.push(String(str)); } }, {
    elapsed: 12.5, mechanicTrack: mockMechTrack, keyTrack: mockKeyTrack, x: 0, y: 0, w: 478, h: 158, s: 1,
  });
  assert.equal(TIMELINE_MECHANIC_LANES.length, 5);
  assert.equal(TIMELINE_KEY_LANES.length, 6);
  assert.deepEqual(TIMELINE_MECHANIC_LANES.map(l => l.label), ['漂移', '快拉', '小喷', '氮气', '超越']);
  assert.ok(tlText.includes('快拉') && tlText.includes('氮气') && tlText.includes('Space'));

  // O(log N) timeline window & event slicing + calm combo badge formatting
  const segs = [{ start: 1, end: 2 }, { start: 4, end: 6 }, { start: 7, end: 9 }, { start: 12, end: 14 }];
  assert.deepEqual(sliceTimelineWindow(segs, 5, 8), [{ start: 4, end: 6 }, { start: 7, end: 9 }]);
  assert.deepEqual(sliceTimelineWindow(segs, 9.5, 11.5), []);
  const evs = [{ kind: 'mini', time: 2 }, { kind: 'wall', time: 5.5 }, { kind: 'exceed', time: 9 }];
  assert.deepEqual(sliceTimelineEvents(evs, 4, 8), [{ kind: 'wall', time: 5.5 }]);
  assert.equal(formatKeyComboBadge(0, { elapsed: -2.0 }), '待命');
  assert.equal(formatKeyComboBadge(0, { elapsed: 5.0 }), '滑行');
  assert.equal(formatKeyComboBadge(mask('drift', 'up', 'left', 'right'), { elapsed: 5.0 }), 'Shift + ↑ + ←→');
  assert.equal(formatKeyComboBadge(mask('up', 'right'), { elapsed: 5.0, miniKey: true }), '↑·小喷 + →');
  assert.equal(formatKeyComboBadge(0, { elapsed: 94.0, finished: true }), '冲线完赛');

  // Dirty-check & strict equal-height layout test for zero-copy WebGL HUD overlay textures
  const layouts = computeHudCardLayouts(1920, 1080);
  assert.equal(layouts.banner, undefined);
  assert.equal(layouts.speed, undefined);
  assert.equal(layouts.keys.h, layouts.decision.h);
  assert.equal(layouts.keys.y, layouts.decision.y);
  assert.ok(layouts.keys.w < 540 && layouts.decision.w < 590);
  assert.ok(layouts.decision.x - (layouts.keys.x + layouts.keys.w) >= 820);
  const makeMockCanvas = (w, h) => ({
    width: w, height: h,
    getContext: () => ({
      clearRect() {}, save() {}, restore() {}, translate() {}, beginPath() {}, closePath() {},
      moveTo() {}, lineTo() {}, quadraticCurveTo() {}, clip() {}, arcTo() {}, arc() {}, roundRect() {}, fill() {}, stroke() {}, fillRect() {},
      createLinearGradient() { return mockGrad; },
      measureText(str) { return { width: String(str).length * 8 }; },
      fillText() {},
    }),
  });
  const bundle = createHudCardCanvases(1920, 1080, makeMockCanvas);
  const baseState = {
    elapsed: 15.0, finished: false, partial: false,
    mask: mask('up', 'left'), miniKey: false, upSub: '油门',
    keysRate: '125Hz · 8ms', keysCombo: '↑ + ←', keysCount: '累计按键 150',
    slip: { deg: 52.0, label: '黄金拖漂', color: 'emerald', ratio: 0.7 },
    mechanicTrack: mockMechTrack,
    keyTrack: mockKeyTrack,
  };
  const d1 = updateHudCardCanvases(bundle, baseState);
  assert.deepEqual(d1, { keys: true, decision: true, feed: false, finish: false });
  // Identical next frame: zero redraws / zero texture uploads!
  const d2 = updateHudCardCanvases(bundle, baseState);
  assert.deepEqual(d2, { keys: false, decision: false, feed: false, finish: false });
  // Only key mask changes: ONLY keys card redraws!
  const d3 = updateHudCardCanvases(bundle, { ...baseState, mask: mask('up', 'right'), keysCombo: '↑ + →', keysCount: '累计按键 151' });
  assert.deepEqual(d3, { keys: true, decision: false, feed: false, finish: false });
  // Time/slip advances: ONLY timeline/decision card redraws!
  const d4 = updateHudCardCanvases(bundle, {
    ...baseState,
    elapsed: 15.017,
    mask: mask('up', 'right'),
    keysCombo: '↑ + →',
    keysCount: '累计按键 151',
    slip: { deg: 54.5, label: '黄金拖漂', color: 'emerald', ratio: 0.73 },
  });
  assert.deepEqual(d4, { keys: false, decision: true, feed: false, finish: false });
  // Floating 2-column feed+combo strip sits >=10px cleanly above keys card and aligns flush with 468px keys width
  assert.ok((layouts.feed.y + layouts.feed.h - layouts.feedPad) <= (layouts.keys.y + layouts.pad - 9));
  assert.ok((layouts.feed.y + layouts.feedPad) > 680);
  assert.equal(layouts.feedCardW, layouts.keysCardW);
  assert.equal(layouts.feedLeftW + layouts.feedColGap + layouts.comboPanelW, layouts.keysCardW);

  // Post-finish summary card fades in 0.5s after crossing finish line
  const finStats = { finishSeconds: 93.376, peakKmh: 314.3, avgKmh: 271.8, lapSplits: [47.424, 45.952] };
  assert.equal(buildFinishSummary(finStats, { elapsed: 93.5, finished: true }), null);
  const finFade = buildFinishSummary(finStats, {
    elapsed: 94.05, finished: true, wallHits: 0, nitroCount: 29, pressCount: 551,
    trackName: '城镇高速公路', kartName: '光明骑士 迅',
  });
  assert.ok(finFade && finFade.visible && finFade.alpha > 0 && finFade.alpha < 1);
  const finFull = buildFinishSummary(finStats, {
    elapsed: 94.9, finished: true, wallHits: 0, nitroCount: 29, pressCount: 551,
    trackName: '城镇高速公路', kartName: '光明骑士 迅',
  });
  assert.equal(finFull.alpha, 1);
  assert.equal(finFull.timeText, '1:33.376');
  assert.ok(finFull.splitsText.includes('L1 47.424s') && finFull.splitsText.includes('L2 45.952s'));
  assert.ok(finFull.metricsLine.includes('314.3') && finFull.metricsLine.includes('271.8') && finFull.metricsLine.includes('551'));
  const d5 = updateHudCardCanvases(bundle, {
    ...baseState,
    elapsed: 15.017,
    mask: mask('up', 'right'),
    keysCombo: '↑ + →',
    keysCount: '累计按键 151',
    slip: { deg: 54.5, label: '黄金拖漂', color: 'emerald', ratio: 0.73 },
    finishSummary: finFull,
  });
  assert.deepEqual(d5, { keys: false, decision: false, feed: false, finish: true });
}

// 10. retryWithBackoff for resilient offline BGM loading under concurrent worker contention
{
  const delays1 = [];
  const resOk = await retryWithBackoff(async () => 'facelift_01', {
    maxRetries: 3,
    baseDelayMs: 250,
    sleep: async ms => { delays1.push(ms); },
  });
  assert.deepEqual(resOk, { ok: true, value: 'facelift_01', error: null, attempts: 1 });
  assert.deepEqual(delays1, []);

  let calls = 0;
  const delays2 = [];
  const resRetry = await retryWithBackoff(async () => {
    calls++;
    if (calls < 3) throw new Error(`transient fetch error #${calls}`);
    return 'facelift_01';
  }, {
    maxRetries: 3,
    baseDelayMs: 250,
    sleep: async ms => { delays2.push(ms); },
  });
  assert.deepEqual(resRetry, { ok: true, value: 'facelift_01', error: null, attempts: 3 });
  assert.deepEqual(delays2, [250, 500]);

  const delays3 = [];
  const resFail = await retryWithBackoff(async attempt => {
    throw new Error(`HTTP 503 attempt ${attempt}`);
  }, {
    maxRetries: 3,
    baseDelayMs: 200,
    sleep: async ms => { delays3.push(ms); },
  });
  assert.deepEqual(resFail, { ok: false, value: null, error: 'HTTP 503 attempt 4', attempts: 4 });
  assert.deepEqual(delays3, [200, 400, 800]);
}

// 11. sinceLastPressAt, pressPulsesAt, kpsAt, kpsHistogramAt & activeKeyChips
{
  const kt = {
    available: true,
    lanes: {
      up: [{ start: 0.0, end: 5.0 }],
      down: [],
      left: [{ start: 1.0, end: 1.4 }, { start: 2.0, end: 2.5 }],
      right: [{ start: 1.5, end: 1.9 }],
      drift: [{ start: 2.0, end: 2.3 }],
      boost: [{ start: 2.05, end: 2.2 }],
      exceed: [],
    },
  };
  assert.equal(sinceLastPressAt(kt, 'boost', 2.0), Infinity);
  close(sinceLastPressAt(kt, 'boost', 2.05), 0);
  close(sinceLastPressAt(kt, 'boost', 2.12), 0.07);
  const pulses = pressPulsesAt(kt, 2.12, 0.14);
  close(pulses.boost, 0.5);
  assert.ok(pulses.drift > 0.1 && pulses.drift < 0.2);
  assert.equal(pulses.right, 0);

  // Between (0.62, 2.12] (window=1.5s): presses at 1.0 (left), 1.5 (right), 2.0 (left), 2.0 (drift), 2.05 (boost) = 5 / 1.5 = 3.333...
  assert.equal(kpsAt(kt, -0.5, 1.5), 0);
  close(kpsAt(kt, 2.12, 1.5), 5 / 1.5);

  const hist = kpsHistogramAt(kt, 2.12, 12, 1.8);
  assert.equal(hist.length, 12);
  assert.ok(hist[11] > 0.9); // 3 presses in latest 0.15s bin (2.0, 2.0, 2.05) -> 1.0

  const chips = activeKeyChips(mask('drift', 'up', 'left', 'right'), { elapsed: 2.1 });
  assert.deepEqual(chips.map(c => c.label), ['Shift', '↑', '←', '→']);
  assert.equal(activeKeyChips(0, { elapsed: -1 }).at(0).label, '待命');
  assert.equal(activeKeyChips(mask('up'), { elapsed: 2.1, miniKey: true }).at(0).label, '↑ 小喷');
  assert.equal(activeKeyChips(0, { elapsed: 94, finished: true }).at(0).label, '冲线完赛');
}

// 12. Physics-audited 9-technique recognizer (`signedSlipAngleDeg`, `buildTechniqueTrack`, `activeTechniqueBadgeAt`, `summarizeTechniques`)
{
  const mkFrame = (tick, {
    kmh = 280,
    drifting = 0,
    slipDeg = 0,
    rawSteer = 0,
    boosterState = 0,
    slots = [-1, -1],
  } = {}) => {
    const row = new Array(COLUMNS.length).fill(0);
    const speedMps = kmh / 3.6;
    const rad = slipDeg * Math.PI / 180;
    // Standard right-handed basis: forward=(0,0,1), right=(1,0,0) -> dot(v, right)=sin(rad)*v => slipAngle = slipDeg
    row[S.rightX] = 1; row[S.rightY] = 0; row[S.rightZ] = 0;
    row[S.forwardX] = 0; row[S.forwardY] = 0; row[S.forwardZ] = 1;
    row[S.vx] = Math.sin(rad) * speedMps;
    row[S.vy] = 0;
    row[S.vz] = Math.cos(rad) * speedMps;
    row[S.kmh] = kmh;
    row[S.drifting] = drifting;
    row[S.rawSteer] = rawSteer;
    row[S.boosterState] = boosterState;
    const hud = new Array(17).fill(0);
    hud[8] = slots[0];
    hud[9] = slots[1];
    return { tick, cars: [row], nativeHud: [hud] };
  };

  // Verify signedSlipAngleDeg matches KartSim horizontal formula and sign law
  assert.ok(Math.abs(signedSlipAngleDeg(mkFrame(0, { slipDeg: 45 }).cars[0]) - 45) < 1e-3, 'right drift positive');
  assert.ok(Math.abs(signedSlipAngleDeg(mkFrame(0, { slipDeg: -45 }).cars[0]) + 45) < 1e-3, 'left drift negative');

  const frames = [];
  // 0..11s at 16ms ticks (every 2 ticks = 32ms)
  for (let tick = 0; tick <= 688; tick += 2) {
    const t = tick * 0.016;
    const isStart = t >= 0.05 && t <= 0.65;
    // Right drift with valid quickPull counter-steer at t=2.0..2.4s:
    // slip = +44° -> drops linearly to +24° under rawSteer = +1 (LEFT counter-steer: sSlip * rawSteer > 0!)
    const inQpValid = t >= 2.0 && t <= 2.45;
    // Straight-line dual-LR at t=1.2..1.5 (slip=0, must be REJECTED)
    // Opposite-sign steer (deepening drift, rawSteer=-1 with slip=+40) at t=9.0..9.3 (must be REJECTED)
    // Zero rawSteer (dual-key cancellation) at t=9.5..9.8 (must be REJECTED)
    const inDeepen = t >= 9.0 && t <= 9.35;
    const inZeroSteer = t >= 9.5 && t <= 9.85;
    // Golden drift: 3.0..3.45 (0.45s >= 0.16s, kmh=260 >= 180, slip=+53.5°) -> VALID
    // Brief golden pass-through: 7.5..7.58 (0.08s < 0.16s) -> REJECTED
    // Low-speed golden: 7.7..7.95 (kmh=150 < 180) -> REJECTED
    const isGoldValid = t >= 3.0 && t <= 3.45;
    const isGoldBrief = t >= 7.5 && t <= 7.58;
    const isGoldSlow = t >= 7.7 && t <= 7.95;
    // Double flick right turn at 5.0..5.6s (peak slip=+36° >= 25°, same side right)
    const inDoubleFlick = t >= 5.0 && t <= 5.6;

    let drifting = 0;
    let slipDeg = 0;
    let rawSteer = 0;
    let kmh = 260;

    if (inQpValid) {
      drifting = 1;
      const frac = Math.min(1, (t - 2.0) / 0.35);
      slipDeg = 44 - 20 * frac; // converges 44° -> 24° (20° drop >= 6°)
      rawSteer = (t >= 2.05 && t <= 2.30) ? 1.0 : -1.0; // counter-steer LEFT (+1) during overlap
    } else if (isGoldValid) {
      drifting = 1;
      slipDeg = 53.5;
      rawSteer = -1.0;
    } else if (inDoubleFlick) {
      drifting = 1;
      slipDeg = 36;
      rawSteer = -1.0;
    } else if (isGoldBrief) {
      drifting = 1;
      slipDeg = 53.0;
    } else if (isGoldSlow) {
      drifting = 1;
      slipDeg = 53.0;
      kmh = 150;
    } else if (inDeepen) {
      drifting = 1;
      slipDeg = 40;
      rawSteer = -1.0; // same side as right drift -> sSlip * rawSteer < 0 -> NOT counter-steer
    } else if (inZeroSteer) {
      drifting = 1;
      slipDeg = 40;
      rawSteer = 0; // cancelled dual keys -> NOT counter-steer
    }

    // Wall hit at t=8.0s with 3 km/h drop over [7.96, 8.048] -> wallRub
    if (t >= 8.0 && t <= 8.06) kmh = 257;

    // Real nitro (bs=3): [4.0..5.5] with nativeHud slot count drop at t=4.8 (2 -> 1 => seamless!),
    // then next real nitro [5.6..7.0] (gap 0.10s <= 0.15s => seamless!),
    // plus speed pad (bs=13) at [8.5..8.9] which MUST NOT count as real nitro!
    let boosterState = 0;
    if (isStart) boosterState = 1;
    else if (t >= 4.0 && t <= 5.5) boosterState = 3;
    else if (t >= 5.6 && t <= 7.0) boosterState = 3;
    else if (t >= 8.5 && t <= 8.9) boosterState = 13;

    const slots = t < 4.8 ? [6, 6] : (t < 5.6 ? [6, -1] : [-1, -1]);
    frames.push(mkFrame(tick, { kmh, drifting, slipDeg, rawSteer, boosterState, slots }));
  }

  const synRace = { metadata: { tickMs: 16, ticks: 688, laps: 1 }, frames };
  const synKeyTrack = {
    available: true,
    lanes: {
      up: [{ start: 0, end: 11 }],
      down: [],
      left: [
        { start: 1.2, end: 1.5 }, // straight-line overlap (must reject)
        { start: 2.05, end: 2.30 }, // valid counter-steer overlap
        { start: 9.05, end: 9.25 }, // deepening overlap (must reject)
        { start: 9.55, end: 9.75 }, // rawSteer==0 overlap (must reject)
      ],
      right: [
        { start: 1.25, end: 1.45 },
        { start: 2.0, end: 2.35 },
        { start: 9.0, end: 9.30 },
        { start: 9.5, end: 9.80 },
      ],
      drift: [
        { start: 3.0, end: 3.45 },
        { start: 5.02, end: 5.14 }, // doubleFlick 1st Shift
        { start: 5.26, end: 5.42 }, // doubleFlick 2nd Shift (dt=0.24s in [0.08, 0.55], same right side, peakSlip=36 >= 25)
      ],
      boost: [{ start: 4.0, end: 4.01 }, { start: 4.8, end: 4.81 }, { start: 5.6, end: 5.61 }],
      exceed: [{ start: 6.5, end: 6.51 }],
    },
  };
  const synMechTrack = {
    lanes: {
      drift: [{ start: 2.0, end: 2.45 }, { start: 3.0, end: 3.45 }, { start: 5.0, end: 5.6 }],
      miniOpportunity: [],
      // 3.5..3.8 & 4.0..4.3 have NO drift in between -> 1 chainMini cluster;
      // 4.5..4.7 & 5.65..5.95 have drift [5.0..5.6] in between -> NOT chainMini!
      mini: [
        { start: 3.5, end: 3.8 },
        { start: 4.0, end: 4.3 },
        { start: 5.65, end: 5.95 },
      ],
      boost: [{ start: 0.05, end: 0.65 }, { start: 4.0, end: 5.5 }, { start: 5.6, end: 7.0 }, { start: 8.5, end: 8.9 }],
      dual: [{ start: 6.0, end: 6.4 }],
      exceed: [{ start: 6.5, end: 7.2 }],
    },
    events: [
      { kind: 'start', time: 0.05 },
      { kind: 'wall', time: 8.0, strength: 2.0 },
    ],
  };

  const tech = buildTechniqueTrack(synRace, 0, synKeyTrack, synMechTrack);
  assert.equal(tech.counts.superStart, 1);
  assert.ok(tech.lanes.superStart[0].end < 0.8, 'superStart uses exact bs===1 end, not hardcoded 1.2s');
  assert.equal(tech.counts.quickPull, 1, 'ONLY valid physics counter-steer quickPull passes');
  assert.equal(tech.counts.doubleFlick, 1, 'same-side double Shift with peak slip >= 25° detected');
  assert.equal(tech.counts.goldenDrift, 1, 'rejects brief <0.16s and low-speed <180 km/h golden drift');
  assert.equal(tech.counts.miniBoost, 3);
  assert.equal(tech.counts.chainMini, 1, 'chained mini ignores pair separated by intervening drift');
  assert.equal(tech.counts.dualBoost, 1);
  assert.equal(tech.counts.realNitro, 3, 'counts 2 segments + 1 nativeHud mid-boost slot drop, excludes speed pad bs=13');
  assert.equal(tech.counts.seamlessNitro, 2, 'nativeHud mid-boost slot drop at 4.8s + 0.10s gap at 5.6s');
  assert.equal(tech.counts.exceed, 1);
  assert.equal(tech.counts.wallRub, 1);

  // boostCountAt uses realNitro when techniqueTrack is provided (excluding start boost & speed pads)
  assert.equal(boostCountAt(synMechTrack, 1.0, synKeyTrack, tech), 0);
  assert.equal(boostCountAt(synMechTrack, 4.5, synKeyTrack, tech), 1);
  assert.equal(boostCountAt(synMechTrack, 5.0, synKeyTrack, tech), 2);
  assert.equal(boostCountAt(synMechTrack, 9.0, synKeyTrack, tech), 3);

  // Zero wall events -> strictly 0 wallRub
  const techClean = buildTechniqueTrack(synRace, 0, synKeyTrack, { ...synMechTrack, events: [{ kind: 'start', time: 0.05 }] });
  assert.equal(techClean.counts.wallRub, 0);

  // Strict quickPull key bridge: NO dualHeld bypass on straight line!
  assert.equal(isQuickPullActiveAt(tech, mask('left', 'right'), 1.35, false), false);
  assert.equal(isQuickPullActiveAt(tech, mask('left', 'right'), 2.15, false), true);

  // Super-start key follows exact bs===1 window
  assert.equal(isSuperStartKeyActive(tech, 0.4, false), true);
  assert.equal(isSuperStartKeyActive(tech, 0.9, false), false);

  // Priority & >=0.35s minimum dwell verification
  assert.equal(activeTechniqueBadgeAt(tech, 0.3)?.id, 'superStart');
  assert.equal(activeTechniqueBadgeAt(tech, 2.2)?.id, 'quickPull');
  assert.equal(activeTechniqueBadgeAt(tech, 3.2)?.id, 'goldenDrift');
  assert.equal(activeTechniqueBadgeAt(tech, 5.2)?.id, 'doubleFlick');
  assert.equal(activeTechniqueBadgeAt(tech, 6.2)?.id, 'dualBoost');
  assert.equal(activeTechniqueBadgeAt(tech, 6.8)?.id, 'exceed');
  assert.equal(activeTechniqueBadgeAt(tech, 8.1)?.id, 'wallRub');

  const summary = summarizeTechniques(tech);
  assert.ok(summary.summaryLine.includes('黄金拖漂 1 次'));
  assert.ok(summary.summaryLine.includes('快拉 1 次'));
  assert.ok(summary.summaryLine.includes('双甩 1 次'));
  assert.ok(summary.summaryLine.includes('无缝续氮 2 次'));
  assert.ok(summary.summaryLine.includes('超越 EX 1 次'));

  // Finish summary integrates real technique summary line
  const finWithTech = buildFinishSummary(
    { finishSeconds: 93.376, peakKmh: 314.3, avgKmh: 271.8, lapSplits: [47.424, 45.952] },
    { elapsed: 94.9, finished: true, wallHits: 0, nitroCount: 29, pressCount: 551, techniqueSummary: summary },
  );
  assert.ok(finWithTech.techniquesLine.includes('黄金拖漂 1 次') && finWithTech.techniquesLine.includes('双甩 1 次'));

  // 13. Anti-flicker smoothing (#849): keyVisualLevelAt monotonic decay, 220ms pulse cooldown, quantized KPS, quickPullAlphaAt & fixedStatusBadgeAt
  const rapidKt = {
    available: true,
    lanes: {
      up: [{ start: 0, end: 5.0 }],
      down: [],
      left: [{ start: 1.0, end: 1.1 }],
      right: [],
      drift: [],
      // Rapid 16ms Ctrl taps: 2.000, 2.016, 2.032, 2.048, 2.250
      boost: [
        { start: 2.000, end: 2.008 },
        { start: 2.016, end: 2.024 },
        { start: 2.032, end: 2.040 },
        { start: 2.048, end: 2.056 },
        { start: 2.250, end: 2.258 },
      ],
      exceed: [],
    },
  };
  // Instant 1.0 attack while held, strictly monotonic smooth 120ms decay after release
  assert.equal(keyVisualLevelAt(rapidKt, 'left', 0.95, 0.12), 0);
  assert.equal(keyVisualLevelAt(rapidKt, 'left', 1.05, 0.12), 1.0);
  const lv1 = keyVisualLevelAt(rapidKt, 'left', 1.13, 0.12);
  const lv2 = keyVisualLevelAt(rapidKt, 'left', 1.16, 0.12);
  const lv3 = keyVisualLevelAt(rapidKt, 'left', 1.20, 0.12);
  assert.ok(lv1 < 1.0 && lv1 > lv2 && lv2 > lv3 && lv3 > 0);
  assert.equal(keyVisualLevelAt(rapidKt, 'left', 1.23, 0.12), 0);
  assert.equal(keyVisualLevelsAt(rapidKt, 1.05, 0.12).left, 1.0);

  // 220ms pulse cooldown suppresses rapid-tap strobing at 2.016/2.032/2.048, re-arms at 2.250!
  assert.equal(pressPulsesAt(rapidKt, 2.000, 0.14, 0.22).boost, 1.0);
  // At 2.048s (48ms after 2.000), pulse is decaying from 2.000 (~0.657), NOT re-triggered to 1.0!
  const pMid = pressPulsesAt(rapidKt, 2.048, 0.14, 0.22).boost;
  assert.ok(pMid > 0.60 && pMid < 0.70, `expected cooled pulse ~0.657, got ${pMid}`);
  // At 2.160s (>140ms after 2.000), suppressed 2.048 tap does NOT produce a pulse!
  assert.equal(pressPulsesAt(rapidKt, 2.160, 0.14, 0.22).boost, 0);
  // At 2.250s (250ms >= 220ms cooldown), next pulse fires cleanly!
  assert.equal(pressPulsesAt(rapidKt, 2.250, 0.14, 0.22).boost, 1.0);

  // Quantized KPS holds steady inside each 0.20s bucket and updates cleanly at 0.20s boundaries
  const q1 = quantizedKpsAt(rapidKt, 2.05, 0.20, 1.8);
  const q2 = quantizedKpsAt(rapidKt, 2.19, 0.20, 1.8);
  const q3 = quantizedKpsAt(rapidKt, 2.21, 0.20, 1.8);
  assert.equal(q1, q2);
  assert.ok(q3 > q2);

  // Smooth quickPullAlphaAt & upGoldStateAt & fixedStatusBadgeAt
  assert.equal(quickPullAlphaAt(tech, 1.5, 0.10, false), 0);
  assert.ok(quickPullAlphaAt(tech, 2.15, 0.10, false) > 0.9);
  const qpFade = quickPullAlphaAt(tech, tech.lanes.quickPull[0].end + 0.05, 0.10, false);
  assert.ok(qpFade > 0.1 && qpFade < 0.8);
  assert.equal(upGoldStateAt(synMechTrack, tech, 0.4, false, 0.10).mode, 'superStart');
  assert.ok(upGoldStateAt(synMechTrack, tech, tech.lanes.superStart[0].end + 0.05, false, 0.10).level > 0.1);
  assert.equal(fixedStatusBadgeAt({ techBadge: null, elapsed: 5.0, hz: 125 }).label, '125Hz 稳态驾驶');
  assert.equal(fixedStatusBadgeAt({ techBadge: null, elapsed: -1.0, hz: 125 }).label, '⏱ 等待发车');
  assert.equal(fixedStatusBadgeAt({ techBadge: null, elapsed: 95, finished: true, hz: 125 }).label, '🏁 冲线完赛');

  // 14. Floating 3-Row Combo Technique Notification Feed (#850): dedup + stepped opacity + enter/exit
  const rawFeedTech = {
    lanes: {
      superStart: [{ start: 0.02, end: 0.65 }],
      quickPull: [{ start: 2.05, end: 2.25 }, { start: 2.35, end: 2.50 }], // 0.30s < 0.55s -> deduped to 1!
      doubleFlick: [{ start: 3.10, end: 3.30 }],
      goldenDrift: [{ start: 3.40, end: 3.90 }],
      chainMini: [],
      dualBoost: [{ start: 4.20, end: 4.80 }],
      exceed: [{ start: 4.60, end: 5.20 }],
    },
    events: {
      seamlessNitro: [{ time: 4.80 }],
      wallRub: [],
    },
  };
  const feed = buildTechniqueFeed(rawFeedTech, synRace, 0, 0.55);
  assert.equal(feed.filter(e => e.id === 'quickPull').length, 1, 'same-type quickPull within 0.55s deduped');
  assert.equal(feed.filter(e => e.id === 'miniBoost').length, 0, 'plain single miniBoost excluded from combo feed');
  assert.ok(feed.find(e => e.id === 'goldenDrift')?.meta.includes('°'), 'goldenDrift carries slip angle meta');
  assert.ok(feed.find(e => e.id === 'dualBoost')?.meta.includes('km/h'), 'dualBoost carries km/h meta');

  // At t=5.0s: latest 3 are dualBoost (4.20), exceed (4.60), seamlessNitro (4.80) -> stepped opacities 0.32 / 0.62 / 1.0!
  const vis3 = techniqueFeedAt(feed, 5.0, { maxItems: 3, ttlSec: 3.6, enterSec: 0.14, exitSec: 0.45 });
  assert.equal(vis3.length, 3);
  assert.deepEqual(vis3.map(e => e.id), ['dualBoost', 'exceed', 'seamlessNitro']);
  close(vis3[0].opacity, 0.32);
  close(vis3[1].opacity, 0.62);
  close(vis3[2].opacity, 1.0);
  assert.equal(vis3[2].isNewest, true);
  assert.equal(vis3[2].slideOffsetPx, 0);

  // Enter ramp (4.84s = 40ms after 4.80s): newest glides smoothly in with slideOffsetPx > 0 and opacity < 1
  const visEnter = techniqueFeedAt(feed, 4.84, { maxItems: 3, ttlSec: 3.6, enterSec: 0.14, exitSec: 0.45 });
  assert.ok(visEnter[2].slideOffsetPx > 1 && visEnter[2].slideOffsetPx < 8);
  assert.ok(visEnter[2].opacity > 0.2 && visEnter[2].opacity < 0.9);

  // Exit fade-out before ttlSec (4.80 + 3.40 = 8.20s, 0.20s remaining < 0.45s exitSec)
  const visExit = techniqueFeedAt(feed, 8.20, { maxItems: 3, ttlSec: 3.6, enterSec: 0.14, exitSec: 0.45 });
  assert.equal(visExit.length, 1);
  assert.ok(visExit[0].opacity > 0.3 && visExit[0].opacity < 0.6);
  // After TTL expires or when finished -> empty!
  assert.deepEqual(techniqueFeedAt(feed, 9.0, { maxItems: 3, ttlSec: 3.6 }), []);
  assert.deepEqual(techniqueFeedAt(feed, 5.0, { maxItems: 3, ttlSec: 3.6, finished: true }), []);

  // 15. Link Boost (`linkBoost`) strict physics state-machine transitions: 10->2 & 3->2 hit, 0->2 rejected
  {
    const lbFrames = [];
    for (let tick = 0; tick <= 400; tick += 2) {
      const t = tick * 0.016;
      let bs = 0;
      if (t >= 0.50 && t < 0.80) bs = 2;       // 0->2 plain mini (MUST NOT be linkBoost)
      else if (t >= 1.50 && t < 2.20) bs = 10; // dual boost
      else if (t >= 2.20 && t < 2.60) bs = 2;  // 10->2 Link Boost #1!
      else if (t >= 3.50 && t < 4.20) bs = 3;  // nitro
      else if (t >= 4.20 && t < 4.60) bs = 2;  // 3->2 Link Boost #2!
      lbFrames.push(mkFrame(tick, { kmh: 295, boosterState: bs }));
    }
    const lbRace = { metadata: { tickMs: 16, ticks: 400, laps: 1 }, frames: lbFrames };
    const lbMech = buildMechanicTrack(lbRace, 0);
    const lbTech = buildTechniqueTrack(lbRace, 0, null, lbMech);
    assert.equal(lbTech.counts.miniBoost, 3);
    assert.equal(lbTech.counts.linkBoost, 2, 'only 10->2 and 3->2 count as Link Boost');
    assert.equal(lbTech.counts.plainMini, 1, '0->2 remains plain mini');
    assert.equal(lbTech.lanes.linkBoost[0].fromState, 10);
    assert.equal(lbTech.lanes.linkBoost[1].fromState, 3);
    assert.equal(upGoldStateAt(lbMech, lbTech, 0.65, false, 0.10).mode, 'mini');
    assert.equal(upGoldStateAt(lbMech, lbTech, 2.35, false, 0.10).mode, 'linkBoost');
    assert.equal(upGoldStateAt(lbMech, lbTech, 4.35, false, 0.10).mode, 'linkBoost');
    assert.equal(activeTechniqueBadgeAt(lbTech, 2.35)?.id, 'linkBoost');
    assert.ok(summarizeTechniques(lbTech).summaryLine.includes('Link 喷 2 次'));
    const lbFeed = buildTechniqueFeed(lbTech, lbRace, 0);
    const lbFeedAt = techniqueFeedAt(lbFeed, 2.40);
    assert.deepEqual(lbFeedAt.map(e => e.id), ['dualBoost', 'linkBoost']);
  }

  // 16. Strictly causal C^1 Alpha-kernel KPS oscilloscope waveform (`kpsCurveAt`)
  {
    // Dense burst of rapid presses around t=2.0..2.5s
    const waveKt = {
      available: true,
      lanes: {
        up: [{ start: 0, end: 5.0 }],
        down: [],
        left: [{ start: 2.00, end: 2.08 }, { start: 2.15, end: 2.22 }, { start: 2.30, end: 2.38 }],
        right: [{ start: 2.08, end: 2.14 }, { start: 2.24, end: 2.30 }],
        drift: [{ start: 2.02, end: 2.25 }],
        boost: [{ start: 2.05, end: 2.06 }, { start: 2.12, end: 2.13 }, { start: 2.20, end: 2.21 }],
        exceed: [{ start: 2.35, end: 2.36 }],
      },
    };
    const zeroAtStart = kpsCurveAt(waveKt, 0);
    assert.equal(zeroAtStart.length, 36);
    assert.ok(zeroAtStart.every(v => v === 0));
    assert.ok(kpsCurveAt(waveKt, 2.4, { finished: true }).every(v => v === 0));

    // Causal right-edge smoothness: press at t=2.35 has g(0) = 0 (no future leakage, no right-edge pop!)
    const before = kpsCurveAt(waveKt, 2.349);
    const exact = kpsCurveAt(waveKt, 2.350);
    assert.ok(Math.abs(exact[35] - before[35]) < 0.02, 'zero right-edge pop at exact press instant');

    // Frame-to-frame (16.67ms) max pointwise delta across the entire 36-sample waveform < 0.12
    const dtFrame = 1 / 60;
    let maxStepDelta = 0;
    for (let t = 1.90; t <= 2.70; t += dtFrame) {
      const cA = kpsCurveAt(waveKt, t, { samples: 36, windowSec: 2.5, tauSec: 0.14, maxKps: 16 });
      const cB = kpsCurveAt(waveKt, t + dtFrame, { samples: 36, windowSec: 2.5, tauSec: 0.14, maxKps: 16 });
      for (let i = 0; i < 36; i++) {
        const diff = Math.abs(cB[i] - cA[i]);
        if (diff > maxStepDelta) maxStepDelta = diff;
      }
    }
    assert.ok(maxStepDelta < 0.12, `expected C^1 smooth max 16.67ms delta < 0.12, got ${maxStepDelta}`);
    assert.ok(maxStepDelta > 0.005, 'waveform actively animates during dense keypress burst');
  }

  // 17. Pro 6 techniques (#857): tapDrift, driftCut, exOverboost, combo multipliers (×2/×3), brakeDrift, airLandingBoost
  {
    const proFrames = [];
    for (let tick = 0; tick <= 600; tick += 2) {
      const t = tick * 0.016;
      const row = new Array(COLUMNS.length).fill(0);
      row[S.rightX] = 1; row[S.forwardZ] = 1;
      // Grounded everywhere except airborne jump at t=7.0..7.45 (0.45s >= 0.25s), lands at 7.45, nitro at 7.50!
      const airborne = t >= 7.0 && t < 7.45;
      row[S.wheel0] = airborne ? 0 : 0.12;
      row[S.wheel1] = airborne ? 0 : 0.12;

      let kmh = 260;
      let drifting = 0;
      let slipDeg = 0;
      let rawSteer = 0;
      let bs = 0;
      let exActive = 0;
      let slots = [-1, -1];

      // (a) Tap drift at t=1.0..1.16 (0.16s <= 0.22s, slip=20° < 32°, kmh=220, charges nitro slot at 1.18!)
      if (t >= 1.0 && t <= 1.16) {
        drifting = 1; slipDeg = 20; kmh = 220;
      }
      if (t >= 1.18) slots = [6, -1];

      // (b) Drift cut at t=2.0..2.4: drifting right (+30°), Shift cut at 2.15 + counter-steer rawSteer=+1 -> exits drift at 2.28!
      if (t >= 2.0 && t <= 2.26) {
        drifting = 1;
        slipDeg = t < 2.15 ? 30 : Math.max(8, 30 - (t - 2.15) * 180);
        rawSteer = t >= 2.15 ? 1.0 : -1.0;
        kmh = 230;
      }

      // (c) EX Overboost at t=3.2..3.8 overlapping nitro (3.0..4.0) with peak 314 km/h >= 305!
      if (t >= 3.0 && t <= 4.0) bs = 3;
      if (t >= 3.2 && t <= 3.8) { exActive = 1; kmh = 314; }

      // (d) Brake drift at t=5.0..5.4: drifting (+25°), holding ↓ (5.05..5.25), kmh=180
      if (t >= 5.0 && t <= 5.4) { drifting = 1; slipDeg = 25; kmh = 180; }

      // (e) Air landing boost: lands at 7.45 -> nitro ignites at 7.50 (+50ms <= 250ms)!
      if (t >= 7.50 && t <= 8.20) bs = 3;

      const rad = slipDeg * Math.PI / 180;
      const mps = kmh / 3.6;
      row[S.vx] = Math.sin(rad) * mps;
      row[S.vz] = Math.cos(rad) * mps;
      row[S.kmh] = kmh;
      row[S.drifting] = drifting;
      row[S.rawSteer] = rawSteer;
      row[S.boosterState] = bs;
      row[S.instantAccelerationActive] = exActive;
      const hud = new Array(17).fill(0);
      hud[8] = slots[0]; hud[9] = slots[1];
      proFrames.push({ tick, cars: [row], nativeHud: [hud] });
    }
    const proRace = { metadata: { tickMs: 16, ticks: 600, laps: 1 }, frames: proFrames };
    const proKt = {
      available: true,
      lanes: {
        up: [{ start: 0, end: 9.6 }],
        down: [{ start: 5.05, end: 5.25 }], // brakeDrift!
        left: [{ start: 2.15, end: 2.28 }],
        right: [{ start: 2.00, end: 2.14 }], // no overlap -> NOT quickPull
        drift: [{ start: 1.00, end: 1.12 }, { start: 2.15, end: 2.23 }], // 2.15..2.23 (0.08s <= 0.16s) -> driftCut!
        boost: [{ start: 3.00, end: 3.01 }, { start: 7.50, end: 7.51 }],
        exceed: [{ start: 3.20, end: 3.21 }],
      },
    };
    const proMech = buildMechanicTrack(proRace, 0);
    const proTech = buildTechniqueTrack(proRace, 0, proKt, proMech);

    assert.equal(proTech.counts.tapDrift, 1, 'short <0.22s low-slip drift recognized as tapDrift');
    assert.equal(proTech.lanes.tapDrift[0].charged, true, 'tapDrift detects nativeHud +1 nitro charge');
    assert.equal(proTech.counts.driftCut, 1, 'Shift cut during counter-steer recognized as driftCut');
    assert.equal(proTech.counts.exOverboost, 1, 'EX stacked with nitro >=305 km/h upgraded to exOverboost');
    assert.equal(proTech.lanes.exOverboost[0].peakKmh, 314);
    assert.equal(proTech.counts.brakeDrift, 1, 'holding down >=32ms in drift recognized as brakeDrift');
    assert.equal(proTech.counts.airLandingBoost, 1, '0.45s airborne -> landing +50ms nitro recognized as airLandingBoost');

    // Feed upgrades EX into `💥 超越叠喷` + `314 km/h` without emitting duplicate `exceed`!
    const proFeed = buildTechniqueFeed(proTech, proRace, 0);
    assert.equal(proFeed.filter(e => e.id === 'exOverboost').length, 1);
    assert.equal(proFeed.filter(e => e.id === 'exceed').length, 0, 'upgraded overboost must not duplicate plain exceed');
    assert.equal(proFeed.find(e => e.id === 'exOverboost').label, '💥 超越叠喷');
    assert.equal(proFeed.find(e => e.id === 'exOverboost').meta, '314 km/h');
    assert.equal(proFeed.find(e => e.id === 'tapDrift').label, '🎯 点漂补气');
    assert.equal(proFeed.find(e => e.id === 'brakeDrift').label, '🛑 停滞漂移');
    assert.equal(proFeed.find(e => e.id === 'airLandingBoost').label, '🛫 飞跃落地喷');

    // Dedicated right-column Combo & Specialty Streak (`comboStreakAt`) while left-column feed stays clean
    const chainTech = {
      lanes: {
        linkBoost: [{ start: 1.0, end: 1.5 }, { start: 3.0, end: 3.5 }, { start: 5.0, end: 5.5 }], // 2.0s gaps <= 3.2s -> ×1, ×2, ×3!
        dualBoost: [{ start: 4.0, end: 4.8 }],
      },
      events: {
        seamlessNitro: [{ time: 10.0 }, { time: 13.0 }, { time: 16.0 }], // 3.0s gaps <= 4.5s -> ×1, ×2, ×3!
      },
    };
    const chainFeed = buildTechniqueFeed(chainTech, null, 0);
    // Left column keeps clean technique labels without ×2/×3 clutter
    assert.ok(chainFeed.filter(e => e.id === 'linkBoost').every(e => e.label === '⚡ Link 喷'));
    assert.ok(chainFeed.filter(e => e.id === 'seamlessNitro').every(e => e.label === '💨 无缝续氮'));

    // Single trigger -> comboCount < 2 -> panel hidden
    assert.equal(comboStreakAt(chainTech, 1.2).visible, false);
    // At t=5.04s: 1.0->3.0->4.0->5.0 all <=2.6s apart -> comboCount=4, pop active, LINK ×3 active!
    const cs1 = comboStreakAt(chainTech, 5.04);
    assert.equal(cs1.visible, true);
    assert.equal(cs1.comboCount, 4);
    assert.ok(cs1.remainingRatio > 0.95);
    assert.ok(cs1.justIncrementedProgress > 0.65 && cs1.justIncrementedProgress <= 1);
    assert.equal(cs1.specialtyStreaks[0].label, '⚡ LINK ×3');

    // Graceful fade-out after comboGapSec (5.0 + 2.6 + 0.15 = 7.75s)
    const csFade = comboStreakAt(chainTech, 7.75);
    assert.ok(csFade.comboAlpha > 0.1 && csFade.comboAlpha < 0.8);
    assert.equal(csFade.remainingRatio, 0);

    // At t=16.2s: 3rd consecutive seamlessNitro -> 💨 续氮 ×3 specialty streak active (even when general comboGap=2.6s broke!)
    const csNitro = comboStreakAt(chainTech, 16.2);
    assert.equal(csNitro.visible, true);
    assert.equal(csNitro.specialtyStreaks[0].label, '💨 续氮 ×3');
    // Hidden cleanly on finish or pre-start
    assert.equal(comboStreakAt(chainTech, 5.04, { finished: true }).visible, false);
    assert.equal(comboStreakAt(chainTech, -1.0).visible, false);
  }
}

console.log('PASS broadcast HUD logic');
