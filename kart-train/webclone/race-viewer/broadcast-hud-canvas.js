// Canvas 2D Broadcast AI HUD renderer for high-speed WebCodecs direct export
// and shared 5+6 dual-track rolling timeline rendering for the interactive HTML HUD.
import { buildKeyTrack, holdAt } from './key-track.mjs';
import { buildMechanicTrack, mechanicFlags, motionOf } from './mechanic-track.mjs';
import { S } from '../race/race-format.mjs';
import {
  KEY_BITS,
  TIMELINE_KEY_LANES,
  TIMELINE_MECHANIC_LANES,
  TIMELINE_WINDOW,
  activeTechniqueBadgeAt,
  boostCountAt,
  buildFinishSummary,
  buildTechniqueFeed,
  buildTechniqueTrack,
  classifySlipAngle,
  comboStreakAt,
  computeSlotStats,
  fixedStatusBadgeAt,
  formatKeyComboBadge,
  isMiniBoostKeyActive,
  isQuickPullActiveAt,
  isSuperStartKeyActive,
  keyVisualLevelsAt,
  kpsCurveAt,
  pressCountAt,
  pressPulsesAt,
  quantizedKpsAt,
  quickPullAlphaAt,
  sliceTimelineEvents,
  sliceTimelineWindow,
  summarizeTechniques,
  techniqueFeedAt,
  upGoldStateAt,
  wallHitCountAt,
} from './broadcast-hud-logic.mjs';

const FONT_STACK = '"Microsoft YaHei", "PingFang SC", "Segoe UI", system-ui, sans-serif';

const SLIP_COLORS = Object.freeze({
  sky: '#38bdf8',
  amber: '#fbbf24',
  emerald: '#34d399',
  rose: '#fb7185',
});

const IDLE_KEY_STYLE = Object.freeze({
  top: [22, 33, 54, 0.90],
  bottom: [13, 21, 37, 0.92],
  lip: [2, 6, 23, 0.94],
  border: [148, 163, 184, 0.22],
  ink: [203, 213, 225, 1.0],
  subInk: [148, 163, 184, 1.0],
});

// Unified 5-color telemetry palette shared between the bottom-left keycap matrix
// and the bottom-right key piano-roll timeline (RGBA tuples for silky continuous interpolation).
const KEY_ACTIVE_PALETTE = Object.freeze({
  drift: {
    top: [181, 102, 255, 1], bottom: [147, 51, 234, 1], lip: [88, 28, 135, 1],
    border: [233, 213, 255, 1], glow: [168, 85, 247, 0.78], ring: '#c084fc',
    ink: [255, 255, 255, 1], subInk: [255, 255, 255, 0.92],
  },
  boost: {
    top: [251, 146, 60, 1], bottom: [234, 88, 12, 1], lip: [124, 45, 18, 1],
    border: [254, 215, 170, 1], glow: [249, 115, 22, 0.80], ring: '#fb923c',
    ink: [255, 255, 255, 1], subInk: [255, 255, 255, 0.92],
  },
  exceed: {
    top: [251, 113, 133, 1], bottom: [225, 29, 72, 1], lip: [136, 19, 55, 1],
    border: [254, 205, 211, 1], glow: [244, 63, 94, 0.80], ring: '#fb7185',
    ink: [255, 255, 255, 1], subInk: [255, 255, 255, 0.92],
  },
  up: {
    top: [74, 222, 128, 1], bottom: [22, 163, 74, 1], lip: [20, 83, 45, 1],
    border: [187, 247, 208, 1], glow: [74, 222, 128, 0.74], ring: '#4ade80',
    ink: [5, 46, 22, 1], subInk: [5, 46, 22, 1],
  },
  left: {
    top: [56, 189, 248, 1], bottom: [2, 132, 199, 1], lip: [12, 74, 110, 1],
    border: [186, 230, 253, 1], glow: [56, 189, 248, 0.76], ring: '#38bdf8',
    ink: [255, 255, 255, 1], subInk: [255, 255, 255, 0.92],
  },
  right: {
    top: [129, 140, 248, 1], bottom: [79, 70, 229, 1], lip: [49, 46, 129, 1],
    border: [199, 210, 254, 1], glow: [129, 140, 248, 0.78], ring: '#818cf8',
    ink: [255, 255, 255, 1], subInk: [255, 255, 255, 0.92],
  },
  down: {
    top: [56, 189, 248, 1], bottom: [2, 132, 199, 1], lip: [12, 74, 110, 1],
    border: [186, 230, 253, 1], glow: [56, 189, 248, 0.70], ring: '#38bdf8',
    ink: [255, 255, 255, 1], subInk: [255, 255, 255, 0.92],
  },
  mini: {
    top: [253, 224, 71, 1], bottom: [250, 204, 21, 1], lip: [133, 77, 14, 1],
    border: [254, 249, 195, 1], glow: [250, 204, 21, 0.88], ring: '#fde047',
    ink: [15, 23, 42, 1], subInk: [15, 23, 42, 1],
  },
});

function lerpTuple(a, b, t) {
  return [
    a[0] + (b[0] - a[0]) * t,
    a[1] + (b[1] - a[1]) * t,
    a[2] + (b[2] - a[2]) * t,
    a[3] + (b[3] - a[3]) * t,
  ];
}

function rgbaStr(c, alphaMul = 1) {
  return `rgba(${Math.round(c[0])}, ${Math.round(c[1])}, ${Math.round(c[2])}, ${(c[3] * alphaMul).toFixed(3)})`;
}

function blendActivePalette(basePal, targetPal, t) {
  if (!(t > 0.001)) return basePal;
  if (t >= 0.999) return targetPal;
  return {
    top: lerpTuple(basePal.top, targetPal.top, t),
    bottom: lerpTuple(basePal.bottom, targetPal.bottom, t),
    lip: lerpTuple(basePal.lip, targetPal.lip, t),
    border: lerpTuple(basePal.border, targetPal.border, t),
    glow: lerpTuple(basePal.glow, targetPal.glow, t),
    ring: t >= 0.5 ? targetPal.ring : basePal.ring,
    ink: lerpTuple(basePal.ink, targetPal.ink, t),
    subInk: lerpTuple(basePal.subInk, targetPal.subInk, t),
  };
}

function roundedRect(ctx, x, y, w, h, radii) {
  ctx.beginPath();
  if (typeof ctx.roundRect === 'function') {
    ctx.roundRect(x, y, w, h, radii);
  } else {
    const r = Array.isArray(radii) ? radii[0] : radii;
    const rad = Math.min(r, w / 2, h / 2);
    ctx.moveTo(x + rad, y);
    ctx.arcTo(x + w, y, x + w, y + h, rad);
    ctx.arcTo(x + w, y + h, x, y + h, rad);
    ctx.arcTo(x, y + h, x, y, rad);
    ctx.arcTo(x, y, x + w, y, rad);
    ctx.closePath();
  }
}

function drawTruncatedText(ctx, text, x, y, maxWidth) {
  if (!text) return;
  if (ctx.measureText(text).width <= maxWidth) {
    ctx.fillText(text, x, y);
    return;
  }
  let lo = 0;
  let hi = text.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (ctx.measureText(`${text.slice(0, mid)}…`).width <= maxWidth) lo = mid;
    else hi = mid - 1;
  }
  ctx.fillText(lo > 0 ? `${text.slice(0, lo)}…` : '', x, y);
}

/** Stateful frame tracker that builds complete Broadcast HUD snapshots for Canvas 2D export. */
export class BroadcastHudCanvas {
  constructor({ race, raceSource, racerName, customTitle = '' }) {
    this.race = race;
    this.raceSource = raceSource;
    this.racerName = racerName ?? (slot => `AI ${slot + 1}`);
    this.customTitle = typeof customTitle === 'string' ? customTitle.trim() : '';
    this.slot = -1;
    this.keyTrack = null;
    this.mechanicTrack = null;
    this.techniqueTrack = null;
    this.techniqueFeed = [];
    this.techniqueSummary = null;
    this.wallEvents = [];
    this.stats = null;
    this.prevRow = null;
    this.prevElapsed = NaN;
  }

  reset() {
    this.prevRow = null;
    this.prevElapsed = NaN;
  }

  setSlot(slot) {
    this.slot = slot;
    this.keyTrack = buildKeyTrack(this.race, slot);
    this.mechanicTrack = buildMechanicTrack(this.race, slot);
    this.techniqueTrack = buildTechniqueTrack(this.race, slot, this.keyTrack, this.mechanicTrack);
    this.techniqueFeed = buildTechniqueFeed(this.techniqueTrack, this.race, slot);
    this.techniqueSummary = summarizeTechniques(this.techniqueTrack);
    this.wallEvents = (this.mechanicTrack.events ?? []).filter(ev => ev.kind === 'wall');
    this.stats = computeSlotStats(this.race, slot, this.keyTrack);
    this.reset();
  }

  computeState(slot, row, elapsed, isFinished) {
    if (slot !== this.slot) this.setSlot(slot);
    const meta = this.race.metadata;
    const duration = this.raceSource.durationSeconds;
    const safeElapsed = Number.isFinite(elapsed) ? elapsed : 0;
    const clampedSec = Math.max(0, safeElapsed);
    const partial = !isFinished && duration > 0 && safeElapsed >= duration - 1e-4;
    const hold = this.keyTrack?.available ? holdAt(this.keyTrack, safeElapsed) : { mask: 0 };
    const mask = (isFinished || partial || safeElapsed < 0) ? 0 : hold.mask;
    const flags = mechanicFlags(row);
    const superStartKey = isSuperStartKeyActive(this.techniqueTrack, safeElapsed, isFinished);
    const miniKey = !superStartKey && isMiniBoostKeyActive(mask, flags, { elapsed: safeElapsed, finished: isFinished, partial });
    const upGold = (isFinished || partial || safeElapsed < 0)
      ? { level: 0, mode: null }
      : upGoldStateAt(this.mechanicTrack, this.techniqueTrack, clampedSec, isFinished, 0.10);
    const quickPullAlpha = (isFinished || partial || safeElapsed < 0)
      ? 0
      : quickPullAlphaAt(this.techniqueTrack, clampedSec, 0.10, isFinished);
    const quickPullActive = quickPullAlpha > 0.02;
    const techBadge = (isFinished || partial || safeElapsed < 0)
      ? null
      : activeTechniqueBadgeAt(this.techniqueTrack, clampedSec, 0.45, 0.10);
    const feedItems = (isFinished || partial || safeElapsed < 0)
      ? []
      : techniqueFeedAt(this.techniqueFeed, clampedSec, {
        maxItems: 3,
        ttlSec: 3.6,
        enterSec: 0.14,
        exitSec: 0.45,
        finished: isFinished,
      });
    const comboStreak = (isFinished || partial || safeElapsed < 0)
      ? { visible: false, alpha: 0, comboCount: 0, comboAlpha: 0, remainingRatio: 0, justIncrementedProgress: 0, specialtyStreaks: [] }
      : comboStreakAt(this.techniqueTrack, clampedSec, {
        comboGapSec: 2.6,
        linkGapSec: 3.2,
        nitroGapSec: 4.5,
        dualGapSec: 4.0,
        fadeOutSec: 0.35,
        popSec: 0.14,
        finished: isFinished,
      });

    const dt = Number.isFinite(this.prevElapsed) && clampedSec > this.prevElapsed && clampedSec - this.prevElapsed < 1
      ? clampedSec - this.prevElapsed
      : 0;
    const motion = motionOf(row, dt > 0 ? this.prevRow : undefined, dt);
    if (safeElapsed >= 0) {
      this.prevRow = row.slice();
      this.prevElapsed = clampedSec;
    } else {
      this.prevRow = null;
      this.prevElapsed = NaN;
    }

    const wallHits = wallHitCountAt(this.wallEvents, clampedSec);
    const nitroCount = boostCountAt(this.mechanicTrack, clampedSec, this.keyTrack, this.techniqueTrack);
    const slip = classifySlipAngle(motion.slipAngle, safeElapsed, isFinished);

    const participant = this.race.participants?.[slot];
    const kartName = participant?.kart?.name || meta.kart.name;
    const trackName = meta.track.name;

    const keysRate = isFinished
      ? `实机 ${this.stats.hz}Hz · ${this.stats.totalDecisions.toLocaleString('en-US')} 拍`
      : `${this.stats.hz}Hz · ${this.stats.stepMs}ms`;
    const keysCombo = formatKeyComboBadge(mask, {
      elapsed: safeElapsed,
      finished: isFinished,
      partial,
      miniKey,
    });
    const statusBadge = fixedStatusBadgeAt({
      techBadge,
      elapsed: safeElapsed,
      finished: isFinished,
      partial,
      hz: this.stats.hz,
    });
    const pressCount = this.keyTrack?.available && safeElapsed >= 0
      ? pressCountAt(this.keyTrack, clampedSec)
      : 0;
    const keysCount = this.keyTrack?.available
      ? `累计 ${pressCount}`
      : '无按键记录';
    const kps = (isFinished || partial || safeElapsed <= 0) ? 0 : quantizedKpsAt(this.keyTrack, clampedSec, 0.20, 1.8);
    const kpsCurve = (isFinished || partial || safeElapsed <= 0)
      ? new Array(36).fill(0)
      : kpsCurveAt(this.keyTrack, clampedSec, { samples: 36, windowSec: 2.5, tauSec: 0.14, maxKps: 16, finished: isFinished });
    const keyLevels = (isFinished || partial || safeElapsed < 0)
      ? { up: 0, down: 0, left: 0, right: 0, drift: 0, boost: 0, exceed: 0 }
      : keyVisualLevelsAt(this.keyTrack, clampedSec, 0.12);
    const pulses = (isFinished || partial || safeElapsed < 0)
      ? {}
      : pressPulsesAt(this.keyTrack, clampedSec, 0.14, 0.22);

    const finishSummary = buildFinishSummary(this.stats, {
      elapsed: safeElapsed,
      finished: isFinished,
      wallHits,
      nitroCount,
      pressCount,
      trackName,
      kartName,
      techniqueSummary: this.techniqueSummary,
    });

    const upSub = isFinished
      ? '冲线'
      : (upGold.level >= 0.25 && upGold.mode === 'superStart') || superStartKey
        ? '超起!'
        : (upGold.level >= 0.25 && upGold.mode === 'linkBoost')
          ? 'LINK!'
          : (upGold.level >= 0.25 && upGold.mode === 'mini') || miniKey
            ? '小喷!'
            : '油门';

    return {
      elapsed: safeElapsed,
      finished: isFinished,
      partial,
      mask,
      keyLevels,
      upGoldLevel: upGold.level,
      superStartKey,
      miniKey,
      quickPullAlpha,
      quickPullActive,
      techBadge,
      feedItems,
      comboStreak,
      statusBadge,
      upSub,
      keysRate,
      keysCombo,
      keysCount,
      kps,
      kpsCurve,
      pulses,
      slip,
      mechanicTrack: this.mechanicTrack,
      keyTrack: this.keyTrack,
      techniqueTrack: this.techniqueTrack,
      finishSummary,
    };
  }
}

function drawGlassCard(ctx, x, y, w, h, s) {
  const r = 14 * s;
  ctx.save();
  ctx.shadowColor = 'rgba(2, 6, 23, 0.54)';
  ctx.shadowBlur = 28 * s;
  ctx.shadowOffsetY = 10 * s;
  roundedRect(ctx, x, y, w, h, r);
  ctx.fillStyle = 'rgba(9, 15, 27, 0.78)';
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.shadowOffsetY = 0;

  ctx.lineWidth = Math.max(1, 1.1 * s);
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.22)';
  ctx.stroke();

  const specGrad = ctx.createLinearGradient(x + r, y, x + w - r, y);
  specGrad.addColorStop(0.0, 'rgba(125, 211, 252, 0.0)');
  specGrad.addColorStop(0.22, 'rgba(186, 230, 253, 0.36)');
  specGrad.addColorStop(0.5, 'rgba(248, 250, 252, 0.50)');
  specGrad.addColorStop(0.78, 'rgba(186, 230, 253, 0.36)');
  specGrad.addColorStop(1.0, 'rgba(125, 211, 252, 0.0)');
  ctx.strokeStyle = specGrad;
  ctx.lineWidth = Math.max(1, 1.15 * s);
  ctx.beginPath();
  ctx.moveTo(x + r, y + 0.8 * s);
  ctx.lineTo(x + w - r, y + 0.8 * s);
  ctx.stroke();
  ctx.restore();
}

function drawKeyboardIcon(ctx, x, y, s) {
  const w = 18 * s;
  const h = 12.5 * s;
  ctx.save();
  ctx.strokeStyle = '#7dd3fc';
  ctx.fillStyle = '#7dd3fc';
  ctx.lineWidth = Math.max(1, 1.45 * s);
  roundedRect(ctx, x, y, w, h, 2.5 * s);
  ctx.stroke();
  for (let i = 0; i < 4; i++) {
    ctx.fillRect(x + (2.8 + i * 3.3) * s, y + 3.2 * s, 2 * s, 2 * s);
  }
  ctx.fillRect(x + 4.2 * s, y + 7.6 * s, 9.6 * s, 1.9 * s);
  ctx.restore();
}

function drawTimelineIcon(ctx, x, y, s) {
  ctx.save();
  ctx.fillStyle = '#38bdf8';
  roundedRect(ctx, x, y + 1 * s, 7 * s, 2.4 * s, 1.2 * s);
  ctx.fill();
  ctx.fillStyle = '#22d3ee';
  roundedRect(ctx, x + 5 * s, y + 5.2 * s, 10 * s, 2.4 * s, 1.2 * s);
  ctx.fill();
  ctx.fillStyle = '#a855f7';
  roundedRect(ctx, x + 2 * s, y + 9.4 * s, 8.5 * s, 2.4 * s, 1.2 * s);
  ctx.fill();
  ctx.fillStyle = '#f8fafc';
  ctx.fillRect(x + 6.5 * s, y, Math.max(1, 1.3 * s), 12.6 * s);
  ctx.restore();
}

function drawKeycap(ctx, x, y, w, h, mainText, subText, levelInput, paletteKey, s, {
  pulse = 0,
  dimIdle = false,
  goldLevel = 0,
} = {}) {
  const r = 8 * s;
  const lipTotal = 3 * s;
  const faceH = h - lipTotal;
  const basePal = KEY_ACTIVE_PALETTE[paletteKey] ?? KEY_ACTIVE_PALETTE.left;
  const gold = Math.max(0, Math.min(1, Number(goldLevel) || 0));
  const pal = paletteKey === 'up' && gold > 0.001
    ? blendActivePalette(basePal, KEY_ACTIVE_PALETTE.mini, gold)
    : basePal;
  const rawLv = typeof levelInput === 'boolean' ? (levelInput ? 1 : 0) : (Number(levelInput) || 0);
  const lv = Math.max(0, Math.min(1, Math.max(rawLv, gold)));

  ctx.save();

  // Softened cooled pulse ring (max alpha 0.42 to preserve tactile pop without strobing)
  if (pulse > 0.02) {
    const expand = (1 - pulse) * 7.5 * s;
    ctx.save();
    ctx.globalAlpha = pulse * 0.42;
    ctx.strokeStyle = pal.ring;
    ctx.shadowColor = rgbaStr(pal.glow, 0.7);
    ctx.shadowBlur = 10 * s;
    ctx.lineWidth = Math.max(1, (1.0 + pulse * 1.15) * s);
    roundedRect(ctx, x - expand, y - expand, w + expand * 2, h + expand * 2, r + expand * 0.6);
    ctx.stroke();
    ctx.restore();
  }

  if (dimIdle) {
    ctx.globalAlpha = 0.42 + 0.58 * lv;
  }

  // Continuous 3D mechanical travel: sink smoothly tracks phosphor level (0px -> 2px)
  const sink = 2 * lv * s;
  const faceY = y + sink;

  // Bottom 3D bevel lip
  roundedRect(ctx, x, y + lipTotal, w, faceH, r);
  ctx.fillStyle = rgbaStr(lerpTuple(IDLE_KEY_STYLE.lip, pal.lip, lv));
  ctx.fill();

  // Face gradient + proportional soft outer glow
  if (lv > 0.02) {
    ctx.shadowColor = rgbaStr(pal.glow, lv);
    ctx.shadowBlur = 18 * lv * s;
  }
  roundedRect(ctx, x, faceY, w, faceH, r);
  const grad = ctx.createLinearGradient(x, faceY, x, faceY + faceH);
  grad.addColorStop(0, rgbaStr(lerpTuple(IDLE_KEY_STYLE.top, pal.top, lv)));
  grad.addColorStop(1, rgbaStr(lerpTuple(IDLE_KEY_STYLE.bottom, pal.bottom, lv)));
  ctx.fillStyle = grad;
  ctx.fill();
  ctx.shadowBlur = 0;

  // Border & top specular highlight
  ctx.lineWidth = Math.max(1, (1.0 + 0.3 * lv) * s);
  ctx.strokeStyle = rgbaStr(lerpTuple(IDLE_KEY_STYLE.border, pal.border, lv));
  ctx.stroke();

  ctx.strokeStyle = `rgba(255, 255, 255, ${(0.08 + 0.34 * lv).toFixed(3)})`;
  ctx.lineWidth = Math.max(1, 1.0 * s);
  ctx.beginPath();
  ctx.moveTo(x + r, faceY + (1.0 + 0.1 * lv) * s);
  ctx.lineTo(x + w - r, faceY + (1.0 + 0.1 * lv) * s);
  ctx.stroke();

  // Key labels with continuous luminance interpolation
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  const mainSize = Math.max(10, Math.round(14.5 * s));
  const subSize = Math.max(8, Math.round(10 * s));
  ctx.fillStyle = rgbaStr(lerpTuple(IDLE_KEY_STYLE.ink, pal.ink, lv));
  ctx.font = `700 ${mainSize}px ${FONT_STACK}`;
  if (subText) {
    ctx.fillText(mainText, x + w / 2, faceY + faceH * 0.37);
    ctx.fillStyle = rgbaStr(lerpTuple(IDLE_KEY_STYLE.subInk, pal.subInk, lv));
    const boldSub = (paletteKey === 'mini' || paletteKey === 'up') && lv >= 0.45;
    ctx.font = `${boldSub ? '800' : '600'} ${subSize}px ${FONT_STACK}`;
    ctx.fillText(subText, x + w / 2, faceY + faceH * 0.73);
  } else {
    ctx.fillText(mainText, x + w / 2, faceY + faceH / 2);
  }
  ctx.restore();
}

/** Electric-cyan glowing bridge between ← and → keycaps with smooth fade alpha. */
function drawQuickPullBridge(ctx, leftEdgeX, rightEdgeX, centerY, s, alpha = 1) {
  const a = Math.max(0, Math.min(1, Number(alpha) || 0));
  if (a <= 0.02) return;
  const midX = (leftEdgeX + rightEdgeX) / 2;
  ctx.save();
  ctx.globalAlpha = a;
  // Electric-cyan glowing connector line across the dimmed ↓ key midline
  ctx.shadowColor = `rgba(34, 211, 238, ${(0.90 * a).toFixed(3)})`;
  ctx.shadowBlur = 12 * s;
  const lineGrad = ctx.createLinearGradient(leftEdgeX, centerY, rightEdgeX, centerY);
  lineGrad.addColorStop(0.0, '#38bdf8');
  lineGrad.addColorStop(0.5, '#22d3ee');
  lineGrad.addColorStop(1.0, '#818cf8');
  ctx.strokeStyle = lineGrad;
  ctx.lineWidth = Math.max(1.8, 2.6 * s);
  ctx.beginPath();
  ctx.moveTo(leftEdgeX, centerY);
  ctx.lineTo(rightEdgeX, centerY);
  ctx.stroke();

  // Endpoint connector nodes
  ctx.fillStyle = '#a5f3fc';
  for (const px of [leftEdgeX, rightEdgeX]) {
    ctx.beginPath();
    ctx.arc(px, centerY, 2.4 * s, 0, Math.PI * 2);
    ctx.fill();
  }

  // Center floating mini-pill `快拉`
  const pillW = 34 * s;
  const pillH = 16.5 * s;
  roundedRect(ctx, midX - pillW / 2, centerY - pillH / 2, pillW, pillH, pillH / 2);
  ctx.fillStyle = 'rgba(8, 38, 54, 0.96)';
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.lineWidth = Math.max(1, 1.2 * s);
  ctx.strokeStyle = '#22d3ee';
  ctx.stroke();

  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.font = `800 ${Math.max(8.5, Math.round(10 * s))}px ${FONT_STACK}`;
  ctx.fillStyle = '#67e8f9';
  ctx.fillText('快拉', midX, centerY + 0.4 * s);
  ctx.restore();
}

function kpsReadoutColor(kps) {
  const v = Math.max(0, Number(kps) || 0);
  const slate = [100, 116, 139, 1];
  const ice = [125, 211, 252, 1];
  const emerald = [52, 211, 153, 1];
  const gold = [251, 191, 36, 1];
  if (v <= 0.1) return rgbaStr(slate);
  if (v < 3) return rgbaStr(lerpTuple(slate, ice, Math.min(1, v / 3)));
  if (v < 10) return rgbaStr(lerpTuple(ice, emerald, (v - 3) / 7));
  return rgbaStr(lerpTuple(emerald, gold, Math.min(1, (v - 10) / 8)));
}

/**
 * Draw the continuous C^1-smooth neon KPS telemetry oscilloscope area waveform inside a
 * dark frosted recessed trough (zero discrete bars, zero threshold color switches).
 */
export function drawKpsWave(ctx, curve, x, y, w, h, s = 1) {
  if (!ctx || !(w > 8) || !(h > 6)) return;
  const pts = Array.isArray(curve) && curve.length >= 2 ? curve : new Array(36).fill(0);
  const n = pts.length;
  const r = 4 * s;

  ctx.save();
  // Dark glass recessed trough + hairline border
  roundedRect(ctx, x, y, w, h, r);
  ctx.fillStyle = 'rgba(15, 23, 42, 0.56)';
  ctx.fill();
  ctx.lineWidth = Math.max(0.8, 0.85 * s);
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.14)';
  ctx.stroke();

  // Clip waveform fill & glow cleanly inside trough rounded corners
  ctx.save();
  roundedRect(ctx, x, y, w, h, r);
  ctx.clip();

  // Subtle horizontal reference midline
  const midY = y + h * 0.5;
  ctx.fillStyle = 'rgba(148, 163, 184, 0.12)';
  ctx.fillRect(x, midY, w, Math.max(0.8, 0.8 * s));

  const padL = 2 * s;
  const padR = 4.5 * s;
  const padTop = 2.6 * s;
  const padBot = 1.6 * s;
  const innerW = Math.max(4, w - padL - padR);
  const innerH = Math.max(3, h - padTop - padBot);
  const baseY = y + h - padBot;

  const xs = new Array(n);
  const ys = new Array(n);
  let maxVal = 0;
  for (let i = 0; i < n; i++) {
    const val = Math.max(0, Math.min(1, Number(pts[i]) || 0));
    if (val > maxVal) maxVal = val;
    xs[i] = x + padL + (i / (n - 1)) * innerW;
    ys[i] = baseY - val * innerH;
  }

  const traceSmoothCurve = () => {
    ctx.beginPath();
    ctx.moveTo(xs[0], ys[0]);
    for (let i = 1; i < n - 1; i++) {
      const mx = (xs[i] + xs[i + 1]) * 0.5;
      const my = (ys[i] + ys[i + 1]) * 0.5;
      ctx.quadraticCurveTo(xs[i], ys[i], mx, my);
    }
    ctx.lineTo(xs[n - 1], ys[n - 1]);
  };

  if (maxVal > 0.005) {
    // Closed smooth vertical area gradient (sky -> emerald -> transparent bottom)
    traceSmoothCurve();
    ctx.lineTo(xs[n - 1], y + h);
    ctx.lineTo(xs[0], y + h);
    ctx.closePath();
    const fillGrad = ctx.createLinearGradient(x, y + padTop, x, y + h);
    fillGrad.addColorStop(0.0, 'rgba(56, 189, 248, 0.42)');
    fillGrad.addColorStop(0.55, 'rgba(52, 211, 153, 0.22)');
    fillGrad.addColorStop(1.0, 'rgba(56, 189, 248, 0.02)');
    ctx.fillStyle = fillGrad;
    ctx.fill();

    // Unified horizontal stroke gradient (soft fading cyan tail -> emerald -> bright ice-blue head)
    traceSmoothCurve();
    const strokeGrad = ctx.createLinearGradient(x, y, x + w, y);
    strokeGrad.addColorStop(0.0, 'rgba(56, 189, 248, 0.35)');
    strokeGrad.addColorStop(0.55, '#34d399');
    strokeGrad.addColorStop(1.0, '#7dd3fc');
    ctx.strokeStyle = strokeGrad;
    ctx.lineWidth = Math.max(1.2, 1.6 * s);
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.shadowColor = 'rgba(56, 189, 248, 0.52)';
    ctx.shadowBlur = 4 * s;
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Bright leading-edge telemetry dot at the current (rightmost) sample
    ctx.beginPath();
    ctx.arc(xs[n - 1], ys[n - 1], Math.max(1.6, 2.2 * s), 0, Math.PI * 2);
    ctx.fillStyle = '#e0f2fe';
    ctx.shadowColor = '#7dd3fc';
    ctx.shadowBlur = 6 * s;
    ctx.fill();
  } else {
    // Calm idle baseline trace
    ctx.beginPath();
    ctx.moveTo(xs[0], baseY);
    ctx.lineTo(xs[n - 1], baseY);
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.22)';
    ctx.lineWidth = Math.max(1, 1.1 * s);
    ctx.stroke();
  }

  ctx.restore();
  ctx.restore();
}

function drawKeyCard(ctx, state, x, y, w, h, s) {
  drawGlassCard(ctx, x, y, w, h, s);
  const padX = 16 * s;
  const padY = 13 * s;

  // Header
  const headY = y + padY + 7.5 * s;
  drawKeyboardIcon(ctx, x + padX, headY - 6.2 * s, s);
  ctx.save();
  ctx.textBaseline = 'middle';
  ctx.textAlign = 'left';
  ctx.font = `700 ${Math.max(11, Math.round(14 * s))}px ${FONT_STACK}`;
  ctx.fillStyle = '#e0f2fe';
  ctx.fillText('AI 实时按键', x + padX + 24 * s, headY);

  ctx.textAlign = 'right';
  ctx.font = `500 ${Math.max(9.5, Math.round(11.5 * s))}px ${FONT_STACK}`;
  ctx.fillStyle = '#94a3b8';
  ctx.fillText(state.keysRate || '', x + w - padX, headY);

  // 3D Mechanical Keycap Matrix (instant attack + 120ms phosphor afterglow + cooled pulse rings)
  const gridX = x + padX;
  const gridY = y + padY + 23 * s;
  const gridW = w - padX * 2;
  const gridGap = 12 * s;
  const modW = (gridW - gridGap) * 0.54;
  const arrW = gridW - gridGap - modW;
  const keyGap = 8 * s;
  const capH = 53 * s;
  const mask = state.mask || 0;
  const levels = state.keyLevels || null;
  const keyLv = key => (levels && Number.isFinite(levels[key]) ? levels[key] : ((mask & KEY_BITS[key]) !== 0 ? 1 : 0));
  const pulses = state.pulses || {};

  drawKeycap(ctx, gridX, gridY, modW, capH, 'Shift', '漂移', keyLv('drift'), 'drift', s, {
    pulse: pulses.drift || 0,
  });
  const halfModW = (modW - keyGap) / 2;
  drawKeycap(ctx, gridX, gridY + capH + keyGap, halfModW, capH, 'Ctrl', '氮气', keyLv('boost'), 'boost', s, {
    pulse: pulses.boost || 0,
  });
  drawKeycap(ctx, gridX + halfModW + keyGap, gridY + capH + keyGap, halfModW, capH, 'Space', 'EX', keyLv('exceed'), 'exceed', s, {
    pulse: pulses.exceed || 0,
  });

  const arrX = gridX + modW + gridGap;
  const arrowW = (arrW - keyGap * 2) / 3;
  const upGoldLv = Number.isFinite(state.upGoldLevel)
    ? state.upGoldLevel
    : ((state.superStartKey || state.miniKey) ? 1 : 0);
  drawKeycap(ctx, arrX + arrowW + keyGap, gridY, arrowW, capH, '↑', state.upSub, keyLv('up'), 'up', s, {
    pulse: pulses.up || 0,
    goldLevel: upGoldLv,
  });
  const botRowY = gridY + capH + keyGap;
  drawKeycap(ctx, arrX, botRowY, arrowW, capH, '←', '', keyLv('left'), 'left', s, {
    pulse: pulses.left || 0,
  });
  drawKeycap(ctx, arrX + arrowW + keyGap, botRowY, arrowW, capH, '↓', '', keyLv('down'), 'down', s, {
    pulse: pulses.down || 0,
    dimIdle: true,
  });
  drawKeycap(ctx, arrX + (arrowW + keyGap) * 2, botRowY, arrowW, capH, '→', '', keyLv('right'), 'right', s, {
    pulse: pulses.right || 0,
  });

  // Electric-cyan Quick-Pull bridge across ↓ key with smooth fade-in/out alpha
  const qpAlpha = Number.isFinite(state.quickPullAlpha)
    ? state.quickPullAlpha
    : (state.quickPullActive ? 1 : 0);
  if (qpAlpha > 0.02) {
    drawQuickPullBridge(
      ctx,
      arrX + arrowW - 2 * s,
      arrX + (arrowW + keyGap) * 2 + 2 * s,
      botRowY + (capH - 3 * s) / 2,
      s,
      qpAlpha,
    );
  }

  // Divider above 2-row hand-speed telemetry strip
  const divY = y + h - 68 * s;
  ctx.fillStyle = 'rgba(148, 163, 184, 0.16)';
  ctx.fillRect(x + padX, divY, w - padX * 2, Math.max(1, 0.9 * s));

  // Row 1: Fixed left-aligned calm status / technique badge (zero horizontal jumping!) + cumulative count (right)
  const row1Y = y + h - 48 * s;
  const countSize = Math.max(9.5, Math.round(12 * s));
  ctx.font = `600 ${countSize}px ${FONT_STACK}`;
  ctx.textAlign = 'right';
  ctx.fillStyle = '#94a3b8';
  const countText = state.keysCount || '';
  const countW = ctx.measureText(countText).width;
  ctx.fillText(countText, x + w - padX, row1Y);

  const badge = state.statusBadge ?? fixedStatusBadgeAt({
    techBadge: state.techBadge,
    elapsed: state.elapsed,
    finished: state.finished,
    partial: state.partial,
    hz: 125,
  });
  const maxBadgeW = Math.max(80 * s, w - padX * 2 - countW - 10 * s);
  const badgeH = 21 * s;
  const drawStatusPill = (pill, alpha) => {
    if (!pill || alpha <= 0.02) return;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.font = `${pill.isTech ? '800' : '700'} ${Math.max(9.5, Math.round(11.2 * s))}px ${FONT_STACK}`;
    const labelW = ctx.measureText(pill.label).width;
    const pillW = Math.min(maxBadgeW, labelW + 16 * s);
    roundedRect(ctx, x + padX, row1Y - badgeH / 2, pillW, badgeH, badgeH / 2);
    ctx.fillStyle = pill.bg;
    ctx.fill();
    ctx.lineWidth = Math.max(1, 1.0 * s);
    ctx.strokeStyle = pill.border;
    ctx.stroke();
    ctx.textAlign = 'left';
    ctx.fillStyle = pill.color;
    drawTruncatedText(ctx, pill.label, x + padX + 8 * s, row1Y + 0.4 * s, pillW - 16 * s);
    ctx.restore();
  };
  if (badge.isTech && badge.alpha < 0.99 && badge.steady) {
    drawStatusPill(badge.steady, 1 - badge.alpha);
  }
  drawStatusPill(badge, badge.alpha ?? 1);

  // Row 2: Live quantized KPS readout (left) + smooth C^1 neon telemetry waveform area chart (right)
  const row2Y = y + h - 20 * s;
  const kps = Number(state.kps) || 0;
  const kpsLabel = 'KPS';
  const kpsValText = `${kps.toFixed(1)} 键/秒`;
  ctx.textAlign = 'left';
  ctx.font = `700 ${Math.max(9, Math.round(10.5 * s))}px ${FONT_STACK}`;
  ctx.fillStyle = '#64748b';
  ctx.fillText(kpsLabel, x + padX, row2Y + 0.5 * s);
  const labelW = ctx.measureText(kpsLabel).width;

  ctx.font = `700 ${Math.max(10, Math.round(12.5 * s))}px ${FONT_STACK}`;
  ctx.fillStyle = kpsReadoutColor(kps);
  ctx.fillText(kpsValText, x + padX + labelW + 7 * s, row2Y);

  const specW = 136 * s;
  const specH = 18 * s;
  const specX = x + w - padX - specW;
  const specY = row2Y - specH / 2;
  drawKpsWave(ctx, state.kpsCurve, specX, specY, specW, specH, s);

  ctx.restore();
}

/**
 * Draw the shared 5+6 dual-track rolling timeline:
 * - Top 5 zero-redundancy mechanism lanes:
 *   `漂移` (sky + emerald `goldenDrift` + magenta `doubleFlick`),
 *   `快拉` (electric cyan),
 *   `小喷` (translucent amber `miniOpportunity` + solid gold `mini` + luminous gold `chainMini`),
 *   `氮气` (bright orange `3|4` nitro + translucent light-purple `dualReady` + neon purple `10` dual + gold `seamlessNitro` ticks),
 *   `超越` (rose EX)
 * - Bottom 6 key piano-roll lanes (`↑ / ← / → / Shift / Ctrl / Space`)
 * Sharing one continuous `[elapsed - 1.2s, elapsed + 2.0s]` window and glowing white NOW playhead.
 */
export function drawDualTimelineTracks(ctx, {
  elapsed = 0,
  mechanicTrack = null,
  keyTrack = null,
  techniqueTrack = null,
  x = 0,
  y = 0,
  w = 478,
  h = 152,
  s = 1,
}) {
  if (!ctx || !(w > 20) || !(h > 20)) return;
  const safeElapsed = Number.isFinite(elapsed) ? elapsed : 0;
  const winStart = safeElapsed - TIMELINE_WINDOW.pastSec;
  const winEnd = safeElapsed + TIMELINE_WINDOW.futureSec;
  const span = TIMELINE_WINDOW.spanSec;

  const labelW = 40 * s;
  const labelGap = 6.5 * s;
  const trackX = x + labelW + labelGap;
  const trackW = Math.max(40, w - labelW - labelGap);
  const nowX = trackX + trackW * TIMELINE_WINDOW.nowRatio;

  const mechCount = TIMELINE_MECHANIC_LANES.length; // 5
  const keyCount = TIMELINE_KEY_LANES.length;       // 6
  const totalLanes = mechCount + keyCount;          // 11
  const groupGap = 7 * s;
  const topPad = 3.5 * s;
  const availH = Math.max(26, h - topPad - groupGap);
  const laneGap = 1.6 * s;
  const laneH = Math.max(3.6, (availH - laneGap * (totalLanes - 2)) / totalLanes);
  const mechGroupH = mechCount * laneH + (mechCount - 1) * laneGap;
  const keyGroupH = keyCount * laneH + (keyCount - 1) * laneGap;

  const mechTop = y + topPad;
  const keyTop = mechTop + mechGroupH + groupGap;
  const trackBottom = keyTop + keyGroupH;

  const timeToX = t => trackX + ((t - winStart) / span) * trackW;

  ctx.save();

  roundedRect(ctx, trackX, mechTop, trackW, mechGroupH, 5 * s);
  ctx.fillStyle = 'rgba(15, 23, 42, 0.52)';
  ctx.fill();
  roundedRect(ctx, trackX, keyTop, trackW, keyGroupH, 5 * s);
  ctx.fillStyle = 'rgba(15, 23, 42, 0.52)';
  ctx.fill();

  ctx.fillStyle = 'rgba(2, 6, 23, 0.28)';
  ctx.fillRect(trackX, mechTop, nowX - trackX, mechGroupH);
  ctx.fillRect(trackX, keyTop, nowX - trackX, keyGroupH);

  // 0.5s subtle vertical time gridlines
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.10)';
  ctx.lineWidth = Math.max(1, 0.8 * s);
  const firstTick = Math.ceil(winStart * 2) / 2;
  for (let tick = firstTick; tick < winEnd; tick += 0.5) {
    const gx = timeToX(tick);
    if (gx <= trackX + 2 || gx >= trackX + trackW - 2) continue;
    ctx.beginPath();
    ctx.moveTo(gx, mechTop);
    ctx.lineTo(gx, mechTop + mechGroupH);
    ctx.moveTo(gx, keyTop);
    ctx.lineTo(gx, trackBottom);
    ctx.stroke();
  }

  const sepY = mechTop + mechGroupH + groupGap * 0.5;
  ctx.fillStyle = 'rgba(148, 163, 184, 0.16)';
  ctx.fillRect(x, sepY, w, Math.max(1, 0.85 * s));

  const labelFontSize = Math.max(8.5, Math.round(10 * s));
  const barRadius = Math.min(2.6 * s, laneH * 0.42);

  const drawSegmentBars = (segments, ly, color, {
    isOpp = false,
    borderColor = null,
    pastAlpha = 0.64,
    futureAlpha = 0.96,
    minWidthPx = Math.max(2.0, 2.2 * s),
  } = {}) => {
    const visible = sliceTimelineWindow(segments, winStart, winEnd);
    let activeAtNow = false;
    const padV = Math.max(0.45, 0.75 * s);
    const by = ly + padV;
    const bh = Math.max(2, laneH - padV * 2);

    const drawPill = (px, pw, alpha) => {
      if (pw <= 0.5) return;
      ctx.save();
      roundedRect(ctx, px, by, pw, bh, Math.min(barRadius, pw * 0.5));
      ctx.globalAlpha = alpha;
      ctx.fillStyle = color;
      ctx.fill();
      if (isOpp || borderColor) {
        ctx.globalAlpha = Math.min(1, alpha + 0.38);
        ctx.lineWidth = Math.max(0.9, 1.05 * s);
        ctx.strokeStyle = borderColor || color;
        ctx.stroke();
      }
      ctx.restore();
    };

    for (let j = 0; j < visible.length; j++) {
      const seg = visible[j];
      if (seg.start <= safeElapsed && seg.end >= safeElapsed) activeAtNow = true;
      const segStart = Math.max(winStart, seg.start);
      const segEnd = Math.min(winEnd, seg.end);
      const sx = timeToX(segStart);
      const ex = Math.max(sx + minWidthPx, timeToX(segEnd));
      if (ex <= nowX) {
        drawPill(sx, ex - sx, pastAlpha);
      } else if (sx >= nowX) {
        drawPill(sx, ex - sx, futureAlpha);
      } else {
        drawPill(sx, nowX - sx, pastAlpha);
        drawPill(nowX, ex - nowX, futureAlpha);
      }
    }
    return activeAtNow;
  };

  // Top 5 zero-redundancy mechanism lanes (combining mechanicTrack + techniqueTrack)
  const mechLaneMap = {
    ...(mechanicTrack?.lanes ?? {}),
    boost: techniqueTrack?.lanes?.realNitro ?? mechanicTrack?.lanes?.boost ?? [],
    quickPull: techniqueTrack?.lanes?.quickPull ?? [],
  };

  for (let i = 0; i < mechCount; i++) {
    const lane = TIMELINE_MECHANIC_LANES[i];
    const ly = mechTop + i * (laneH + laneGap);
    ctx.fillStyle = i % 2 === 0 ? 'rgba(148, 163, 184, 0.055)' : 'rgba(148, 163, 184, 0.02)';
    ctx.fillRect(trackX, ly, trackW, laneH);

    // Draw base bars first on merged `氮气` lane so translucent `dualReady` window outlines cleanly on top of orange nitro
    let oppActive = false;
    let activeColor = lane.color;
    let activeAtNow = false;

    if (lane.key === 'boost') {
      activeAtNow = drawSegmentBars(mechLaneMap.boost ?? [], ly, lane.color, {
        pastAlpha: 0.64,
        futureAlpha: 0.96,
      });
      if (lane.opportunityKey && mechLaneMap[lane.opportunityKey]?.length) {
        oppActive = drawSegmentBars(mechLaneMap[lane.opportunityKey], ly, lane.opportunityColor || '#c084fc', {
          isOpp: true,
          borderColor: '#d8b4fe',
          pastAlpha: 0.18,
          futureAlpha: 0.28,
        });
      }
      if (lane.secondaryKey && mechLaneMap[lane.secondaryKey]?.length) {
        const dualNow = drawSegmentBars(mechLaneMap[lane.secondaryKey], ly, lane.secondaryColor || '#a855f7', {
          pastAlpha: 0.72,
          futureAlpha: 0.98,
        });
        if (dualNow) {
          activeAtNow = true;
          activeColor = lane.secondaryColor || '#a855f7';
        }
      }
      if (!activeAtNow && oppActive) {
        activeColor = lane.opportunityColor || '#c084fc';
      }
    } else {
      if (lane.opportunityKey && mechLaneMap[lane.opportunityKey]?.length) {
        oppActive = drawSegmentBars(mechLaneMap[lane.opportunityKey], ly, lane.opportunityColor || lane.color, {
          isOpp: true,
          pastAlpha: 0.18,
          futureAlpha: 0.28,
        });
      }
      activeAtNow = drawSegmentBars(mechLaneMap[lane.key] ?? [], ly, lane.color, {
        pastAlpha: 0.64,
        futureAlpha: 0.96,
      });
      if (!activeAtNow && oppActive) {
        activeColor = lane.opportunityColor || lane.color;
      }
    }

    // Inside `漂移` lane: emerald `#34d399` for 50°–57° Golden Drag Drift + bright magenta `#f472b6` for Double Flick
    if (lane.key === 'drift') {
      if (techniqueTrack?.lanes?.goldenDrift?.length) {
        const goldenNow = drawSegmentBars(techniqueTrack.lanes.goldenDrift, ly, '#34d399', {
          pastAlpha: 0.74,
          futureAlpha: 0.98,
        });
        if (goldenNow) {
          activeAtNow = true;
          activeColor = '#34d399';
        }
      }
      if (techniqueTrack?.lanes?.doubleFlick?.length) {
        const flickNow = drawSegmentBars(techniqueTrack.lanes.doubleFlick, ly, '#f472b6', {
          borderColor: '#fbcfe8',
          pastAlpha: 0.78,
          futureAlpha: 0.98,
        });
        if (flickNow) {
          activeAtNow = true;
          activeColor = '#f472b6';
        }
      }
    }

    // Inside `小喷` lane: electric luminous gold `#fde047` + crisp 2px white seamless seam tick for Link Boost,
    // plus bright-gold highlight for chained mini-boosts
    if (lane.key === 'mini') {
      if (techniqueTrack?.lanes?.linkBoost?.length) {
        const linkNow = drawSegmentBars(techniqueTrack.lanes.linkBoost, ly, '#fde047', {
          borderColor: '#fef9c3',
          pastAlpha: 0.78,
          futureAlpha: 0.99,
        });
        if (linkNow) {
          activeAtNow = true;
          activeColor = '#fde047';
        }
        const linkEvents = sliceTimelineEvents(techniqueTrack.events?.linkBoost ?? [], winStart, winEnd);
        for (let k = 0; k < linkEvents.length; k++) {
          const sx = timeToX(linkEvents[k].time);
          ctx.save();
          ctx.shadowColor = 'rgba(253, 224, 71, 0.95)';
          ctx.shadowBlur = 5 * s;
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = Math.max(1.5, 2.0 * s);
          ctx.beginPath();
          ctx.moveTo(sx, ly + 0.5 * s);
          ctx.lineTo(sx, ly + laneH - 0.5 * s);
          ctx.stroke();
          ctx.restore();
        }
      }
      if (techniqueTrack?.lanes?.chainMini?.length) {
        const chainNow = drawSegmentBars(techniqueTrack.lanes.chainMini, ly, '#fde047', {
          borderColor: '#fef9c3',
          pastAlpha: 0.74,
          futureAlpha: 0.98,
        });
        if (chainNow) {
          activeAtNow = true;
          activeColor = '#fde047';
        }
      }
    }

    // Crisp bright gold vertical seam ticks on the `氮气` lane for Seamless Nitro Chaining
    if (lane.key === 'boost' && techniqueTrack?.events?.seamlessNitro?.length) {
      const seamEvents = sliceTimelineEvents(techniqueTrack.events.seamlessNitro, winStart, winEnd);
      for (let k = 0; k < seamEvents.length; k++) {
        const sx = timeToX(seamEvents[k].time);
        ctx.save();
        ctx.shadowColor = 'rgba(253, 224, 71, 0.95)';
        ctx.shadowBlur = 5 * s;
        ctx.strokeStyle = '#fef08a';
        ctx.lineWidth = Math.max(1.3, 2.0 * s);
        ctx.beginPath();
        ctx.moveTo(sx, ly + 0.5 * s);
        ctx.lineTo(sx, ly + laneH - 0.5 * s);
        ctx.stroke();
        ctx.restore();
      }
    }

    // Luminous gold border highlight on the `超越` lane for EX Overboost (>=305 km/h stacked with nitro/dual)
    if (lane.key === 'exceed' && techniqueTrack?.lanes?.exOverboost?.length) {
      const overNow = drawSegmentBars(techniqueTrack.lanes.exOverboost, ly, '#f43f5e', {
        borderColor: '#fde047',
        pastAlpha: 0.78,
        futureAlpha: 0.99,
      });
      if (overNow) {
        activeAtNow = true;
        activeColor = '#fde047';
      }
    }

    if (activeAtNow) {
      ctx.save();
      ctx.fillStyle = '#ffffff';
      ctx.shadowColor = activeColor;
      ctx.shadowBlur = 7 * s;
      ctx.beginPath();
      ctx.arc(nowX, ly + laneH / 2, Math.max(1.6, 2.0 * s), 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    ctx.save();
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    ctx.font = `${activeAtNow ? '700' : '500'} ${labelFontSize}px ${FONT_STACK}`;
    ctx.fillStyle = activeAtNow ? activeColor : (oppActive ? activeColor : '#8ea2bc');
    ctx.fillText(lane.label, x + labelW, ly + laneH / 2 + 0.25 * s);
    ctx.restore();
  }

  // Bottom 6 key piano-roll lanes (color-matched to left keycaps; >= 3.2px min width for 8ms Ctrl/Space pulses)
  for (let i = 0; i < keyCount; i++) {
    const lane = TIMELINE_KEY_LANES[i];
    const ly = keyTop + i * (laneH + laneGap);
    ctx.fillStyle = i % 2 === 0 ? 'rgba(148, 163, 184, 0.055)' : 'rgba(148, 163, 184, 0.02)';
    ctx.fillRect(trackX, ly, trackW, laneH);

    const pulseMinW = (lane.key === 'boost' || lane.key === 'exceed')
      ? Math.max(3.0, 3.4 * s)
      : Math.max(2.0, 2.2 * s);
    const activeAtNow = drawSegmentBars(keyTrack?.lanes?.[lane.key] ?? [], ly, lane.color, {
      pastAlpha: 0.66,
      futureAlpha: 0.98,
      minWidthPx: pulseMinW,
    });

    if (activeAtNow) {
      ctx.save();
      ctx.fillStyle = '#ffffff';
      ctx.shadowColor = lane.color;
      ctx.shadowBlur = 7 * s;
      ctx.beginPath();
      ctx.arc(nowX, ly + laneH / 2, Math.max(1.6, 2.0 * s), 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    ctx.save();
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    ctx.font = `${activeAtNow ? '700' : '500'} ${labelFontSize}px ${FONT_STACK}`;
    ctx.fillStyle = activeAtNow ? lane.color : '#8ea2bc';
    ctx.fillText(lane.label, x + labelW, ly + laneH / 2 + 0.25 * s);
    ctx.restore();
  }

  // Subtle wall-hit / trigger event hairlines on mechanism track
  const visibleEvents = sliceTimelineEvents(mechanicTrack?.events ?? [], winStart, winEnd);
  for (let i = 0; i < visibleEvents.length; i++) {
    const ev = visibleEvents[i];
    if (ev.kind !== 'wall' && ev.kind !== 'dual' && ev.kind !== 'exceed') continue;
    const ex = timeToX(ev.time);
    ctx.save();
    ctx.strokeStyle = ev.kind === 'wall'
      ? 'rgba(251, 113, 133, 0.85)'
      : ev.kind === 'exceed'
        ? 'rgba(251, 113, 133, 0.45)'
        : 'rgba(192, 132, 252, 0.45)';
    ctx.lineWidth = Math.max(1, (ev.kind === 'wall' ? 1.5 : 0.9) * s);
    ctx.beginPath();
    ctx.moveTo(ex, mechTop);
    ctx.lineTo(ex, mechTop + mechGroupH);
    ctx.stroke();
    ctx.restore();
  }

  // Unified glowing white NOW playhead line spanning all 11 lanes
  ctx.save();
  ctx.shadowColor = 'rgba(255, 255, 255, 0.92)';
  ctx.shadowBlur = 9 * s;
  ctx.strokeStyle = 'rgba(255, 255, 255, 0.94)';
  ctx.lineWidth = Math.max(1.2, 1.6 * s);
  ctx.beginPath();
  ctx.moveTo(nowX, mechTop - 1 * s);
  ctx.lineTo(nowX, trackBottom + 1 * s);
  ctx.stroke();

  ctx.fillStyle = '#f8fafc';
  ctx.beginPath();
  ctx.moveTo(nowX, mechTop + 1 * s);
  ctx.lineTo(nowX - 3.3 * s, mechTop - 3.8 * s);
  ctx.lineTo(nowX + 3.3 * s, mechTop - 3.8 * s);
  ctx.closePath();
  ctx.fill();
  ctx.restore();

  ctx.restore();
}

function drawTimelineCard(ctx, state, x, y, w, h, s) {
  drawGlassCard(ctx, x, y, w, h, s);
  const padX = 16 * s;
  const padY = 12.5 * s;

  ctx.save();
  ctx.textBaseline = 'middle';

  // Section 1: Minimal static header + calm fixed-height single-line technique badge beside scale
  const headY = y + padY + 7.5 * s;
  drawTimelineIcon(ctx, x + padX, headY - 6.3 * s, s);
  ctx.textAlign = 'left';
  ctx.font = `700 ${Math.max(11, Math.round(13.5 * s))}px ${FONT_STACK}`;
  ctx.fillStyle = '#e0f2fe';
  ctx.fillText('机制 · 指法时间轴', x + padX + 22 * s, headY);

  const metaSize = Math.max(8.5, Math.round(11 * s));
  ctx.font = `600 ${metaSize}px ${FONT_STACK}`;
  const rightStr = ' ▶ +2.0s';
  const midStr = 'NOW';
  const leftStr = '-1.2s ◀ ';
  const rightW = ctx.measureText(rightStr).width;
  const midW = ctx.measureText(midStr).width;
  const leftW = ctx.measureText(leftStr).width;
  const scaleLeftX = x + w - padX - rightW - midW - leftW;

  ctx.textAlign = 'right';
  ctx.fillStyle = '#94a3b8';
  ctx.fillText(rightStr, x + w - padX, headY);
  ctx.fillStyle = '#7dd3fc';
  ctx.fillText(midStr, x + w - padX - rightW, headY);
  ctx.fillStyle = '#94a3b8';
  ctx.fillText(leftStr, x + w - padX - rightW - midW, headY);

  if (state.techBadge && !state.finished && !state.partial && (state.techBadge.alpha ?? 1) > 0.02) {
    const badge = state.techBadge;
    ctx.save();
    ctx.globalAlpha = badge.alpha ?? 1;
    ctx.font = `800 ${Math.max(8.5, Math.round(10.5 * s))}px ${FONT_STACK}`;
    const badgeTextW = ctx.measureText(badge.label).width;
    const pillW = badgeTextW + 13 * s;
    const pillH = 18 * s;
    const pillX = scaleLeftX - 8 * s - pillW;
    if (pillX > x + padX + 132 * s) {
      roundedRect(ctx, pillX, headY - pillH / 2, pillW, pillH, pillH / 2);
      ctx.fillStyle = badge.bg;
      ctx.fill();
      ctx.lineWidth = Math.max(1, 0.95 * s);
      ctx.strokeStyle = badge.border;
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = badge.color;
      ctx.fillText(badge.label, pillX + pillW / 2, headY + 0.4 * s);
    }
    ctx.restore();
  }

  // Sections 2 & 3: 5+6 dual-track rolling timeline
  const tlY = y + padY + 19 * s;
  const slipTopY = y + h - 38 * s;
  const tlH = Math.max(60, slipTopY - tlY - 4 * s);
  drawDualTimelineTracks(ctx, {
    elapsed: state.elapsed,
    mechanicTrack: state.mechanicTrack,
    keyTrack: state.keyTrack,
    techniqueTrack: state.techniqueTrack,
    x: x + padX,
    y: tlY,
    w: w - padX * 2,
    h: tlH,
    s,
  });

  // Section 4: Compact 4-Zone Slip Angle Gauge
  ctx.fillStyle = 'rgba(148, 163, 184, 0.16)';
  ctx.fillRect(x + padX, slipTopY, w - padX * 2, Math.max(1, 0.9 * s));

  const slipHeadY = slipTopY + 12 * s;
  const slip = state.slip ?? { deg: 0, label: '发车待命', color: 'sky', ratio: 0 };
  const readoutText = `${slip.deg.toFixed(1)}° · ${slip.label}`;

  ctx.font = `700 ${Math.max(10, Math.round(12.2 * s))}px ${FONT_STACK}`;
  ctx.textAlign = 'right';
  ctx.fillStyle = SLIP_COLORS[slip.color] ?? '#38bdf8';
  ctx.fillText(readoutText, x + w - padX, slipHeadY);

  ctx.font = `500 ${Math.max(9.5, Math.round(11.2 * s))}px ${FONT_STACK}`;
  ctx.textAlign = 'left';
  ctx.fillStyle = '#94a3b8';
  ctx.fillText('车身滑角', x + padX, slipHeadY);

  const barX = x + padX;
  const barY = y + h - 15.5 * s;
  const barW = w - padX * 2;
  const barH = 7.2 * s;
  const r = barH / 2;

  const w1 = barW * 0.28;
  const w2 = barW * 0.38;
  const w3 = barW * 0.12;
  const w4 = barW - w1 - w2 - w3;

  roundedRect(ctx, barX, barY, w1, barH, [r, 0, 0, r]);
  ctx.fillStyle = '#0ea5e9';
  ctx.fill();

  const amberGrad = ctx.createLinearGradient(barX + w1, barY, barX + w1 + w2, barY);
  amberGrad.addColorStop(0, '#92400e');
  amberGrad.addColorStop(1, '#f59e0b');
  ctx.fillStyle = amberGrad;
  ctx.fillRect(barX + w1, barY, w2, barH);

  ctx.save();
  ctx.shadowColor = 'rgba(16, 185, 129, 0.55)';
  ctx.shadowBlur = 8 * s;
  ctx.fillStyle = '#10b981';
  ctx.fillRect(barX + w1 + w2, barY, w3, barH);
  ctx.restore();

  roundedRect(ctx, barX + w1 + w2 + w3, barY, w4, barH, [0, r, r, 0]);
  ctx.fillStyle = '#f43f5e';
  ctx.fill();

  const needleX = barX + Math.max(0, Math.min(1, slip.ratio || 0)) * barW;
  const needleW = 5 * s;
  const needleH = 15 * s;
  ctx.save();
  ctx.shadowColor = 'rgba(255, 255, 255, 0.95)';
  ctx.shadowBlur = 10 * s;
  roundedRect(ctx, needleX - needleW / 2, barY + barH / 2 - needleH / 2, needleW, needleH, needleW / 2);
  ctx.fillStyle = '#ffffff';
  ctx.fill();
  ctx.restore();

  ctx.restore();
}

function drawFinishSummaryCard(ctx, summary, x, y, w, h, s) {
  if (!summary || !summary.visible || !(summary.alpha > 0)) return;
  const r = 18 * s;
  ctx.save();
  ctx.globalAlpha = Math.max(0, Math.min(1, summary.alpha));

  ctx.shadowColor = 'rgba(16, 185, 129, 0.28)';
  ctx.shadowBlur = 34 * s;
  ctx.shadowOffsetY = 12 * s;
  roundedRect(ctx, x, y, w, h, r);
  const bg = ctx.createLinearGradient(x, y, x, y + h);
  bg.addColorStop(0, 'rgba(8, 28, 40, 0.88)');
  bg.addColorStop(1, 'rgba(9, 15, 27, 0.92)');
  ctx.fillStyle = bg;
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.shadowOffsetY = 0;

  ctx.lineWidth = Math.max(1.2, 1.5 * s);
  ctx.strokeStyle = 'rgba(52, 211, 153, 0.54)';
  ctx.stroke();

  const specGrad = ctx.createLinearGradient(x + r, y, x + w - r, y);
  specGrad.addColorStop(0.0, 'rgba(52, 211, 153, 0.0)');
  specGrad.addColorStop(0.5, 'rgba(167, 243, 208, 0.52)');
  specGrad.addColorStop(1.0, 'rgba(52, 211, 153, 0.0)');
  ctx.strokeStyle = specGrad;
  ctx.lineWidth = Math.max(1, 1.2 * s);
  ctx.beginPath();
  ctx.moveTo(x + r, y + 1.2 * s);
  ctx.lineTo(x + w - r, y + 1.2 * s);
  ctx.stroke();

  const cx = x + w / 2;
  ctx.textBaseline = 'middle';

  const topY = y + 30 * s;
  const eyeText = '🏁 AI 实机完赛成绩';
  const badgeText = summary.badgeText || '';
  const eyeSize = Math.max(11, Math.round(15 * s));
  const badgeSize = Math.max(10, Math.round(12.5 * s));
  ctx.font = `800 ${eyeSize}px ${FONT_STACK}`;
  const eyeW = ctx.measureText(eyeText).width;
  ctx.font = `700 ${badgeSize}px ${FONT_STACK}`;
  const badgeTextW = badgeText ? ctx.measureText(badgeText).width : 0;
  const badgePadX = 11 * s;
  const badgeW = badgeText ? badgeTextW + badgePadX * 2 : 0;
  const badgeH = 23 * s;
  const rowGap = 12 * s;
  const totalTopW = eyeW + (badgeW ? rowGap + badgeW : 0);
  const startX = cx - totalTopW / 2;

  ctx.textAlign = 'left';
  ctx.font = `800 ${eyeSize}px ${FONT_STACK}`;
  ctx.fillStyle = '#34d399';
  ctx.fillText(eyeText, startX, topY);

  if (badgeW > 0) {
    const bx = startX + eyeW + rowGap;
    const by = topY - badgeH / 2;
    roundedRect(ctx, bx, by, badgeW, badgeH, badgeH / 2);
    ctx.fillStyle = 'rgba(16, 185, 129, 0.20)';
    ctx.fill();
    ctx.lineWidth = Math.max(1, s);
    ctx.strokeStyle = 'rgba(52, 211, 153, 0.56)';
    ctx.stroke();
    ctx.textAlign = 'center';
    ctx.font = `700 ${badgeSize}px ${FONT_STACK}`;
    ctx.fillStyle = '#6ee7b7';
    ctx.fillText(badgeText, bx + badgeW / 2, topY + 0.5 * s);
  }

  const timeY = y + 82 * s;
  ctx.save();
  ctx.textAlign = 'center';
  ctx.font = `italic 900 ${Math.max(30, Math.round(56 * s))}px ${FONT_STACK}`;
  ctx.fillStyle = '#f8fafc';
  ctx.shadowColor = 'rgba(52, 211, 153, 0.55)';
  ctx.shadowBlur = 22 * s;
  ctx.fillText(summary.timeText || '', cx, timeY);
  ctx.restore();

  if (summary.splitsText) {
    ctx.textAlign = 'center';
    ctx.font = `700 ${Math.max(11, Math.round(15.5 * s))}px ${FONT_STACK}`;
    ctx.fillStyle = '#fde68a';
    drawTruncatedText(ctx, summary.splitsText, cx, y + 128 * s, w - 40 * s);
  }

  const divY = y + 148 * s;
  ctx.fillStyle = 'rgba(148, 163, 184, 0.20)';
  ctx.fillRect(x + 28 * s, divY, w - 56 * s, Math.max(1, s));

  ctx.textAlign = 'center';
  ctx.font = `600 ${Math.max(10, Math.round(13.8 * s))}px ${FONT_STACK}`;
  ctx.fillStyle = '#e2e8f0';
  drawTruncatedText(ctx, summary.metricsLine || '', cx, y + 169 * s, w - 40 * s);

  if (summary.techniquesLine) {
    const techY = y + 199 * s;
    const pillH = 24 * s;
    const pillW = w - 36 * s;
    roundedRect(ctx, cx - pillW / 2, techY - pillH / 2, pillW, pillH, 8 * s);
    ctx.fillStyle = 'rgba(34, 211, 238, 0.11)';
    ctx.fill();
    ctx.lineWidth = Math.max(1, 0.9 * s);
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.30)';
    ctx.stroke();

    const maxTechW = pillW - 18 * s;
    let techPx = Math.max(9.5, Math.round(12.2 * s));
    ctx.font = `600 ${techPx}px ${FONT_STACK}`;
    while (techPx > 9.5 && ctx.measureText(summary.techniquesLine).width > maxTechW) {
      techPx -= 0.5;
      ctx.font = `600 ${techPx}px ${FONT_STACK}`;
    }
    ctx.fillStyle = '#7dd3fc';
    drawTruncatedText(ctx, summary.techniquesLine, cx, techY + 0.4 * s, maxTechW);
  }

  if (summary.subtitle) {
    const subY = summary.techniquesLine ? (y + 228 * s) : (y + 196 * s);
    ctx.font = `500 ${Math.max(9, Math.round(11.8 * s))}px ${FONT_STACK}`;
    ctx.fillStyle = '#94a3b8';
    drawTruncatedText(ctx, summary.subtitle, cx, subY, w - 40 * s);
  }

  ctx.restore();
}

/**
 * Draw up to 3 floating combo-technique micro-capsules directly above the bottom-left keycap card
 * (zero heavy container box, left 3px bright accent bar, stepped opacity 1.0 / 0.62 / 0.32).
 */
export function drawTechniqueFeed(ctx, items, x, y, w, h, s) {
  if (!ctx || !Array.isArray(items) || items.length === 0) return;
  const pillH = 28 * s;
  const gap = 7 * s;
  const r = 8 * s;
  const bottomY = y + h;
  const count = items.length;

  ctx.save();
  ctx.textBaseline = 'middle';

  for (let i = 0; i < count; i++) {
    const item = items[i];
    const alpha = Math.max(0, Math.min(1, Number(item.opacity) || 0));
    if (alpha <= 0.01) continue;
    const distFromBottom = count - 1 - i;
    const slideY = (Number(item.slideOffsetPx) || 0) * s;
    const py = bottomY - pillH - distFromBottom * (pillH + gap) + slideY;
    if (py + pillH < y - 6 * s) continue;

    ctx.save();
    ctx.globalAlpha = alpha;

    const labelSize = Math.max(10, Math.round(12.2 * s));
    const metaSize = Math.max(9, Math.round(10.8 * s));
    ctx.font = `700 ${labelSize}px ${FONT_STACK}`;
    const labelW = ctx.measureText(item.label || '').width;
    ctx.font = `600 ${metaSize}px ${FONT_STACK}`;
    const metaW = item.meta ? ctx.measureText(item.meta).width : 0;
    const innerPad = item.meta ? 46 * s : 32 * s;
    const pillW = Math.min(w, Math.max(182 * s, labelW + metaW + innerPad));

    // Floating frosted dark micro-capsule (no heavy outer box)
    ctx.shadowColor = 'rgba(2, 6, 23, 0.38)';
    ctx.shadowBlur = 10 * s;
    ctx.shadowOffsetY = 4 * s;
    roundedRect(ctx, x, py, pillW, pillH, r);
    ctx.fillStyle = 'rgba(9, 15, 27, 0.72)';
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.shadowOffsetY = 0;

    ctx.lineWidth = Math.max(1, 0.95 * s);
    ctx.strokeStyle = item.isNewest ? (item.border || 'rgba(148, 163, 184, 0.28)') : 'rgba(148, 163, 184, 0.16)';
    ctx.stroke();

    // Left 3px bright technique color accent bar
    const barW = Math.max(2.5, 3.0 * s);
    const barH = 16 * s;
    ctx.save();
    ctx.shadowColor = item.color || '#38bdf8';
    ctx.shadowBlur = item.isNewest ? 8 * s : 4 * s;
    roundedRect(ctx, x + 5 * s, py + (pillH - barH) / 2, barW, barH, barW / 2);
    ctx.fillStyle = item.color || '#38bdf8';
    ctx.fill();
    ctx.restore();

    // Technique label (left)
    ctx.textAlign = 'left';
    ctx.font = `700 ${labelSize}px ${FONT_STACK}`;
    ctx.fillStyle = item.isNewest ? '#f8fafc' : '#e2e8f0';
    const labelX = x + 15 * s;
    const maxLabelW = Math.max(40 * s, pillW - (item.meta ? metaW + 30 * s : 24 * s));
    drawTruncatedText(ctx, item.label || '', labelX, py + pillH / 2 + 0.3 * s, maxLabelW);

    // Subtle muted speed/slip metadata (right)
    if (item.meta) {
      ctx.textAlign = 'right';
      ctx.font = `600 ${metaSize}px ${FONT_STACK}`;
      ctx.fillStyle = item.isNewest ? (item.color || '#cbd5e1') : '#94a3b8';
      ctx.fillText(item.meta, x + pillW - 11 * s, py + pillH / 2 + 0.3 * s);
    }

    ctx.restore();
  }

  ctx.restore();
}

/**
 * Draw the dedicated right-column Combo & Specialty Streak panel (`184*s` wide),
 * aligned flush with the right edge of the `468*s` bottom-left `AI 实时按键` card.
 */
export function drawComboStreakPanel(ctx, streak, x, y, w, h, s) {
  if (!ctx || !streak?.visible || !(streak.alpha > 0.02)) return;
  const streaks = Array.isArray(streak.specialtyStreaks) ? streak.specialtyStreaks.slice(0, 2) : [];
  const hasStreaks = streaks.length > 0;
  const hasCombo = (streak.comboCount || 0) >= 2 && (streak.comboAlpha || 0) > 0.02;
  if (!hasCombo && !hasStreaks) return;

  const panelH = (hasCombo && hasStreaks) ? 98 * s : (hasCombo ? 68 * s : 44 * s);
  const py = y + h - panelH;
  const r = 10 * s;

  ctx.save();
  ctx.globalAlpha = Math.max(0, Math.min(1, Number(streak.alpha) || 0));

  // Ultra-light frosted dark glass box matching the bottom-left keycap card style
  ctx.shadowColor = 'rgba(2, 6, 23, 0.42)';
  ctx.shadowBlur = 14 * s;
  ctx.shadowOffsetY = 5 * s;
  roundedRect(ctx, x, py, w, panelH, r);
  ctx.fillStyle = 'rgba(9, 15, 27, 0.72)';
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.shadowOffsetY = 0;

  ctx.lineWidth = Math.max(1, 0.95 * s);
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.20)';
  ctx.stroke();

  // Subtle 1px top ice-blue specular highlight
  const specGrad = ctx.createLinearGradient(x + r, py, x + w - r, py);
  specGrad.addColorStop(0.0, 'rgba(125, 211, 252, 0.0)');
  specGrad.addColorStop(0.5, 'rgba(186, 230, 253, 0.42)');
  specGrad.addColorStop(1.0, 'rgba(125, 211, 252, 0.0)');
  ctx.strokeStyle = specGrad;
  ctx.lineWidth = Math.max(1, 1.0 * s);
  ctx.beginPath();
  ctx.moveTo(x + r, py + 0.8 * s);
  ctx.lineTo(x + w - r, py + 0.8 * s);
  ctx.stroke();

  const padX = 12 * s;
  const innerW = w - padX * 2;
  ctx.textBaseline = 'middle';

  if (hasCombo) {
    const count = Math.max(2, Math.round(streak.comboCount));
    const pop = Math.max(0, Math.min(1, Number(streak.justIncrementedProgress) || 0));
    const scale = 1 + 0.08 * Math.pow(pop, 1.5);
    const heat = Math.max(0, Math.min(1, (count - 2) / 10));

    // Left compact eyebrow: COMBO + 连击
    const topMidY = py + (hasStreaks ? 28 * s : 27 * s);
    ctx.textAlign = 'left';
    ctx.font = `800 ${Math.max(9, Math.round(11 * s))}px ${FONT_STACK}`;
    ctx.fillStyle = '#7dd3fc';
    ctx.fillText('COMBO', x + padX, topMidY - 6 * s);
    ctx.font = `600 ${Math.max(8, Math.round(9.5 * s))}px ${FONT_STACK}`;
    ctx.fillStyle = '#94a3b8';
    ctx.fillText('连击', x + padX, topMidY + 8 * s);

    // Right-aligned big italic tabular `×N` with smooth cyan-to-gold gradient (zero threshold snap!)
    const numRightX = x + w - padX;
    const numY = topMidY + 1 * s;
    const numText = `×${count}`;
    ctx.save();
    ctx.translate(numRightX, numY);
    ctx.scale(scale, scale);
    ctx.textAlign = 'right';
    ctx.font = `italic 900 ${Math.max(20, Math.round(31 * s))}px ${FONT_STACK}`;
    const topCol = lerpTuple([125, 211, 252, 1], [254, 240, 138, 1], heat);
    const botCol = lerpTuple([52, 211, 153, 1], [251, 191, 36, 1], heat);
    const numGrad = ctx.createLinearGradient(0, -16 * s, 0, 14 * s);
    numGrad.addColorStop(0.0, rgbaStr(topCol));
    numGrad.addColorStop(1.0, rgbaStr(botCol));
    ctx.shadowColor = rgbaStr(botCol, 0.45);
    ctx.shadowBlur = 10 * s;
    ctx.fillStyle = numGrad;
    ctx.fillText(numText, 0, 0);
    ctx.restore();

    // Smooth 2.5*s countdown bar showing remaining combo link window
    const barY = py + (hasStreaks ? 55 * s : 52 * s);
    const barH = Math.max(2, 2.6 * s);
    const ratio = Math.max(0, Math.min(1, Number(streak.remainingRatio) || 0));
    roundedRect(ctx, x + padX, barY, innerW, barH, barH / 2);
    ctx.fillStyle = 'rgba(148, 163, 184, 0.14)';
    ctx.fill();
    if (ratio > 0.01) {
      const fillW = Math.max(barH, innerW * ratio);
      const barGrad = ctx.createLinearGradient(x + padX, barY, x + padX + innerW, barY);
      barGrad.addColorStop(0.0, '#38bdf8');
      barGrad.addColorStop(0.55, '#34d399');
      barGrad.addColorStop(1.0, '#fde047');
      roundedRect(ctx, x + padX, barY, fillW, barH, barH / 2);
      ctx.fillStyle = barGrad;
      ctx.fill();
    }
  }

  // Bottom specialty streak micro-pills (up to 2 active: e.g. `⚡ LINK ×2`, `💨 续氮 ×3`)
  if (hasStreaks) {
    const pillH = 22 * s;
    const pillY = py + panelH - 11 * s - pillH / 2;
    const gap = 6 * s;
    ctx.font = `800 ${Math.max(8.5, Math.round(10.5 * s))}px ${FONT_STACK}`;

    if (streaks.length === 1) {
      const st = streaks[0];
      const tw = ctx.measureText(st.label).width;
      const pw = Math.min(innerW, Math.max(92 * s, tw + 18 * s));
      const px = x + w - padX - pw;
      ctx.save();
      ctx.globalAlpha = Math.min(1, (Number(streak.alpha) || 1) * (Number(st.alpha) || 1));
      roundedRect(ctx, px, pillY - pillH / 2, pw, pillH, pillH / 2);
      ctx.fillStyle = st.bg;
      ctx.fill();
      ctx.lineWidth = Math.max(1, 0.95 * s);
      ctx.strokeStyle = st.border;
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = st.color;
      drawTruncatedText(ctx, st.label, px + pw / 2, pillY + 0.4 * s, pw - 10 * s);
      ctx.restore();
    } else {
      const eachW = (innerW - gap) / 2;
      for (let i = 0; i < 2; i++) {
        const st = streaks[i];
        const px = x + padX + i * (eachW + gap);
        ctx.save();
        ctx.globalAlpha = Math.min(1, (Number(streak.alpha) || 1) * (Number(st.alpha) || 1));
        roundedRect(ctx, px, pillY - pillH / 2, eachW, pillH, pillH / 2);
        ctx.fillStyle = st.bg;
        ctx.fill();
        ctx.lineWidth = Math.max(1, 0.95 * s);
        ctx.strokeStyle = st.border;
        ctx.stroke();
        ctx.textAlign = 'center';
        ctx.font = `800 ${Math.max(8, Math.round(9.8 * s))}px ${FONT_STACK}`;
        ctx.fillStyle = st.color;
        drawTruncatedText(ctx, st.label, px + eachW / 2, pillY + 0.4 * s, eachW - 8 * s);
        ctx.restore();
      }
    }
  }

  ctx.restore();
}

/**
 * Draw the equal-height bottom-left 3D keycap + KPS card, pixel-aligned 2-column floating
 * strip above it (`272*s` 3-row technique feed + `12*s` gap + `184*s` Combo & Streak panel = `468*s`),
 * bottom-right 5+6 dual-track rolling timeline + slip card, and post-finish summary card when visible.
 */
export function drawBroadcastHudCanvas(ctx, state, width, height) {
  if (!ctx || !state || !(width > 0) || !(height > 0)) return;
  const s = Math.min(height / 1080, width / 1920);
  const marginX = 24 * s;
  const marginBottom = 20 * s;
  const keysW = 468 * s;
  const timelineW = 510 * s;
  const cardH = 234 * s;
  const cardY = height - marginBottom - cardH;
  const leftFeedW = 272 * s;
  const colGap = 12 * s;
  const comboW = 184 * s;
  const feedH = 104 * s;
  const feedY = cardY - 10 * s - feedH;

  if (state.feedItems?.length) {
    drawTechniqueFeed(ctx, state.feedItems, marginX, feedY, leftFeedW, feedH, s);
  }
  if (state.comboStreak?.visible) {
    drawComboStreakPanel(ctx, state.comboStreak, marginX + leftFeedW + colGap, feedY, comboW, feedH, s);
  }
  drawKeyCard(ctx, state, marginX, cardY, keysW, cardH, s);
  drawTimelineCard(ctx, state, width - marginX - timelineW, cardY, timelineW, cardH, s);
  if (state.finishSummary?.visible) {
    const finW = 768 * s;
    const finH = 248 * s;
    drawFinishSummaryCard(ctx, state.finishSummary, (width - finW) / 2, 118 * s, finW, finH, s);
  }
}

/**
 * Compute pixel-aligned equal-height layout geometry for the independent HUD card canvases
 * (keys, decision/timeline, 2-column feed+combo strip, and post-finish summary — including shadow padding).
 */
export function computeHudCardLayouts(width, height) {
  const s = Math.min(height / 1080, width / 1920);
  const pad = Math.ceil(32 * s);
  const feedPad = Math.ceil(16 * s);
  const marginX = 24 * s;
  const marginBottom = 20 * s;

  const keysCardW = 468 * s;
  const timelineCardW = 510 * s;
  const cardH = 234 * s;
  const cardY = height - marginBottom - cardH;

  const keysW = Math.ceil(keysCardW + pad * 2);
  const keysH = Math.ceil(cardH + pad * 2);
  const keysX = Math.round(marginX - pad);
  const keysY = Math.round(cardY - pad);

  const feedCardW = 468 * s; // 272 (feed) + 12 (gap) + 184 (combo) === keysCardW
  const feedCardH = 104 * s;
  const feedW = Math.ceil(feedCardW + feedPad * 2);
  const feedH = Math.ceil(feedCardH + feedPad * 2);
  const feedX = Math.round(marginX - feedPad);
  const feedY = Math.round(cardY - 10 * s - feedCardH - feedPad);

  const decW = Math.ceil(timelineCardW + pad * 2);
  const decH = keysH;
  const decX = Math.round(width - marginX - timelineCardW - pad);
  const decY = keysY;

  const finishW = 768 * s;
  const finishH = 248 * s;
  const finCanvasW = Math.ceil(finishW + pad * 2);
  const finCanvasH = Math.ceil(finishH + pad * 2);
  const finX = Math.round((width - finishW) / 2 - pad);
  const finY = Math.round(118 * s - pad);

  return {
    s,
    pad,
    feedPad,
    keysCardW,
    keysCardH: cardH,
    feedCardW,
    feedCardH,
    feedLeftW: 272 * s,
    feedColGap: 12 * s,
    comboPanelW: 184 * s,
    timelineCardW,
    timelineCardH: cardH,
    finishW,
    finishH,
    keys: { key: 'keys', x: keysX, y: keysY, w: keysW, h: keysH },
    decision: { key: 'decision', x: decX, y: decY, w: decW, h: decH },
    feed: { key: 'feed', x: feedX, y: feedY, w: feedW, h: feedH },
    finish: { key: 'finish', x: finX, y: finY, w: finCanvasW, h: finCanvasH },
  };
}

/** Content fingerprints for dirty-region skipping per HUD card. */
export function hudCardFingerprints(state) {
  const slip = state.slip;
  const fin = state.finishSummary;
  const tick60 = Math.round((Number(state.elapsed) || 0) * 60);
  const levels = state.keyLevels || {};
  const lvSig = [
    levels.drift, levels.boost, levels.exceed, levels.up, levels.left, levels.down, levels.right,
  ].map(v => Math.round((Number(v) || 0) * 25)).join(',');
  const pulses = state.pulses || {};
  const pulseSig = [
    pulses.drift, pulses.boost, pulses.exceed, pulses.up, pulses.left, pulses.down, pulses.right,
  ].map(v => Math.round((Number(v) || 0) * 10)).join(',');
  const waveSig = Array.isArray(state.kpsCurve)
    ? state.kpsCurve.map(v => Math.round((Number(v) || 0) * 40)).join(',')
    : '';
  const techId = state.techBadge?.id ?? '';
  const techAlpha = Math.round((Number(state.techBadge?.alpha) || 0) * 20);
  const statusId = state.statusBadge?.id ?? techId;
  const statusAlpha = Math.round((Number(state.statusBadge?.alpha) || 0) * 20);
  const upGoldSig = Math.round((Number(state.upGoldLevel) || 0) * 20);
  const qpSig = Math.round((Number(state.quickPullAlpha) || 0) * 20);
  const feedItems = Array.isArray(state.feedItems) ? state.feedItems : [];
  const leftSig = feedItems.length === 0
    ? ''
    : feedItems.map(it => `${it.id}@${Math.round(it.time * 100)}:${Math.round(it.opacity * 25)}:${Math.round((it.slideOffsetPx || 0) * 2)}:${it.meta || ''}`).join('|');
  const cs = state.comboStreak;
  const comboSig = cs?.visible
    ? `${cs.comboCount}:${Math.round((cs.alpha || 0) * 25)}:${Math.round((cs.remainingRatio || 0) * 40)}:${Math.round((cs.justIncrementedProgress || 0) * 20)}:${(cs.specialtyStreaks || []).map(st => `${st.id}x${st.count}:${Math.round((st.alpha || 0) * 20)}`).join(',')}`
    : '';
  const feedSig = (leftSig || comboSig) ? `${leftSig}#${comboSig}` : 'empty';
  return {
    keys: `${state.mask}|${lvSig}|${upGoldSig}|${state.superStartKey ? 1 : 0}|${state.miniKey ? 1 : 0}|${qpSig}|${statusId}:${statusAlpha}|${state.upSub}|${state.keysRate}|${state.keysCount}|${(Number(state.kps) || 0).toFixed(1)}|${pulseSig}|${waveSig}|${state.finished ? 1 : 0}`,
    decision: `${tick60}|${techId}:${techAlpha}|${(slip?.deg ?? 0).toFixed(1)}|${slip?.zone}`,
    feed: feedSig,
    finish: fin?.visible
      ? `${fin.alpha.toFixed(2)}|${fin.timeText}|${fin.badgeText}|${fin.splitsText}|${fin.metricsLine}|${fin.techniquesLine}|${fin.subtitle}`
      : 'hidden',
  };
}

/**
 * Create independent HUD card canvases for zero-copy WebGL overlay compositing.
 * Pass a custom `createCanvas(w, h)` factory in headless/unit-test environments.
 */
export function createHudCardCanvases(width, height, createCanvas) {
  const layout = computeHudCardLayouts(width, height);
  const make = createCanvas ?? ((w, h) => {
    const el = document.createElement('canvas');
    el.width = w;
    el.height = h;
    return el;
  });
  const cards = {};
  for (const key of ['keys', 'decision', 'feed', 'finish']) {
    const rect = layout[key];
    const canvas = make(rect.w, rect.h);
    const ctx = canvas.getContext('2d', { alpha: true });
    const initFp = key === 'finish' ? 'hidden' : (key === 'feed' ? 'empty' : '');
    cards[key] = { ...rect, canvas, ctx, fingerprint: initFp };
  }
  return { layout, cards };
}

/**
 * Redraw ONLY cards whose content fingerprint changed since the last frame.
 * Returns `{ keys, decision, feed, finish }` booleans indicating which textures need upload.
 */
export function updateHudCardCanvases(bundle, state) {
  const { layout, cards } = bundle;
  const { s, pad, feedPad, keysCardW, keysCardH, feedLeftW, feedColGap, comboPanelW, feedCardH, timelineCardW, timelineCardH, finishW, finishH } = layout;
  const prints = hudCardFingerprints(state);
  const dirty = { keys: false, decision: false, feed: false, finish: false };

  if (prints.keys !== cards.keys.fingerprint) {
    cards.keys.fingerprint = prints.keys;
    const { ctx, w, h } = cards.keys;
    ctx.clearRect(0, 0, w, h);
    drawKeyCard(ctx, state, pad, pad, keysCardW, keysCardH, s);
    dirty.keys = true;
  }

  if (prints.decision !== cards.decision.fingerprint) {
    cards.decision.fingerprint = prints.decision;
    const { ctx, w, h } = cards.decision;
    ctx.clearRect(0, 0, w, h);
    drawTimelineCard(ctx, state, pad, pad, timelineCardW, timelineCardH, s);
    dirty.decision = true;
  }

  if (prints.feed !== cards.feed.fingerprint) {
    cards.feed.fingerprint = prints.feed;
    const { ctx, w, h } = cards.feed;
    ctx.clearRect(0, 0, w, h);
    if (state.feedItems?.length) {
      drawTechniqueFeed(ctx, state.feedItems, feedPad, feedPad, feedLeftW, feedCardH, s);
    }
    if (state.comboStreak?.visible) {
      drawComboStreakPanel(ctx, state.comboStreak, feedPad + feedLeftW + feedColGap, feedPad, comboPanelW, feedCardH, s);
    }
    dirty.feed = true;
  }

  if (prints.finish !== cards.finish.fingerprint) {
    cards.finish.fingerprint = prints.finish;
    const { ctx, w, h } = cards.finish;
    ctx.clearRect(0, 0, w, h);
    if (state.finishSummary?.visible) {
      drawFinishSummaryCard(ctx, state.finishSummary, pad, pad, finishW, finishH, s);
    }
    dirty.finish = true;
  }

  return dirty;
}
