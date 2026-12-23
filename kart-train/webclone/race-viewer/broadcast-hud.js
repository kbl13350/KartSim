// Broadcast-style AI telemetry HUD for KartSim 3D replays:
// Bottom-left 5-color keycap matrix + calm combo badge, bottom-right dual-track
// rolling mechanism & key piano-roll timeline + 4-zone slip gauge, plus post-finish summary card.
import { buildKeyTrack, holdAt } from './key-track.mjs';
import { buildMechanicTrack, mechanicFlags, motionOf } from './mechanic-track.mjs';
import {
  KEY_BITS,
  activeTechniqueBadgeAt,
  boostCountAt,
  buildFinishSummary,
  buildTechniqueFeed,
  buildTechniqueTrack,
  classifySlipAngle,
  comboStreakAt,
  computeSlotStats,
  fixedStatusBadgeAt,
  isMiniBoostKeyActive,
  isSuperStartKeyActive,
  keyVisualLevelsAt,
  kpsCurveAt,
  pressCountAt,
  quantizedKpsAt,
  quickPullAlphaAt,
  summarizeTechniques,
  techniqueFeedAt,
  upGoldStateAt,
  wallHitCountAt,
} from './broadcast-hud-logic.mjs';
import { drawDualTimelineTracks, drawKpsWave } from './broadcast-hud-canvas.js';

const $ = id => document.getElementById(id);
const STORAGE_KEY = 'kart.race.broadcastHud';

const setText = (element, text) => {
  if (element && element.textContent !== text) element.textContent = text;
};

export class BroadcastHud {
  constructor({ race, raceSource, embedded, racerName, onChange, forceVisible, customTitle }) {
    this.race = race;
    this.raceSource = raceSource;
    this.embedded = embedded;
    this.racerName = racerName;
    this.onChange = onChange ?? (() => {});
    this.customTitle = typeof customTitle === 'string' && customTitle.trim() ? customTitle.trim() : '';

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
    this.lastMask = -1;
    this.lastMiniKey = null;
    this.lastFinishedKey = null;
    this.lastUiBucket = -1;
    this.lastTimelineBucket = -1;
    this.lastSnapshot = null;

    if (typeof forceVisible === 'boolean') {
      this.visible = forceVisible;
    } else {
      try {
        this.visible = localStorage.getItem(STORAGE_KEY) === '1';
      } catch {
        this.visible = false;
      }
    }

    this.elements = {
      root: $('broadcast-hud'),
      toggle: $('broadcast-toggle'),
      keysRate: $('bc-keys-rate'),
      keysChips: $('bc-keys-chips'),
      keysCount: $('bc-keys-count'),
      kpsValue: $('bc-kps-value'),
      kpsWave: $('bc-kps-wave'),
      capUpSub: $('bc-cap-up-sub'),
      quickPullBridge: $('bc-quickpull-bridge'),
      feed: $('bc-feed'),
      combo: $('bc-combo'),
      techBadge: $('bc-tech-badge'),
      timelineCanvas: $('bc-timeline-canvas'),
      slipReadout: $('bc-slip-readout'),
      slipNeedle: $('bc-slip-needle'),
      finishCard: $('bc-finish'),
      finishBadge: $('bc-finish-badge'),
      finishTime: $('bc-finish-time'),
      finishSplits: $('bc-finish-splits'),
      finishMetrics: $('bc-finish-metrics'),
      finishTech: $('bc-finish-tech'),
      finishSub: $('bc-finish-sub'),
    };
    this.lastChipsKey = '';
    this.lastTechId = '';
    this.lastFeedKey = '';
    this.lastComboKey = '';

    this.timelineCtx = this.elements.timelineCanvas?.getContext('2d', { alpha: true }) ?? null;
    this.kpsWaveCtx = this.elements.kpsWave?.getContext('2d', { alpha: true }) ?? null;

    this.caps = new Map();
    if (this.elements.root) {
      for (const el of this.elements.root.querySelectorAll('.bc-cap[data-key]')) {
        this.caps.set(el.dataset.key, el);
      }
    }

    if (this.elements.toggle) {
      this.elements.toggle.disabled = false;
      this.elements.toggle.addEventListener('click', () => this.setVisible(!this.visible));
    }

    this.applyVisibility();
  }

  setVisible(enabled) {
    this.visible = Boolean(enabled);
    try {
      localStorage.setItem(STORAGE_KEY, this.visible ? '1' : '0');
    } catch { /* Keep session state even if storage is unavailable. */ }
    this.applyVisibility();
    this.onChange();
  }

  applyVisibility() {
    const { root, toggle } = this.elements;
    if (root) root.hidden = !this.visible;
    document.body.classList.toggle('broadcast-hud-on', this.visible);
    if (toggle) {
      toggle.setAttribute('aria-pressed', String(this.visible));
      toggle.textContent = this.embedded
        ? `播报：${this.visible ? '开' : '关'}`
        : '播报 HUD';
      toggle.title = `B ${this.visible ? '关闭播报 HUD（恢复调试 HUD）' : '开启播报 HUD'}`;
    }
  }

  reset() {
    this.prevRow = null;
    this.prevElapsed = NaN;
    this.lastMask = -1;
    this.lastMiniKey = null;
    this.lastFinishedKey = null;
    this.lastUiBucket = -1;
    this.lastTimelineBucket = -1;
  }

  setSlot(slot) {
    this.slot = slot;
    this.keyTrack = buildKeyTrack(this.race, slot);
    this.mechanicTrack = buildMechanicTrack(this.race, slot);
    this.techniqueTrack = buildTechniqueTrack(this.race, slot, this.keyTrack, this.mechanicTrack);
    this.techniqueFeed = buildTechniqueFeed(this.techniqueTrack, this.race, slot);
    this.techniqueSummary = summarizeTechniques(this.techniqueTrack);
    this.wallEvents = (this.mechanicTrack.events ?? []).filter(event => event.kind === 'wall');
    this.stats = computeSlotStats(this.race, slot, this.keyTrack);
    this.reset();
  }

  update(slot, row, elapsed, isFinished, force = false) {
    if (slot !== this.slot) {
      this.setSlot(slot);
      force = true;
    }
    if (!this.visible || !this.elements.root || !row) return;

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
    const upGoldActive = upGold.level >= 0.25 || superStartKey || miniKey;
    const quickPullAlpha = (isFinished || partial || safeElapsed < 0)
      ? 0
      : quickPullAlphaAt(this.techniqueTrack, clampedSec, 0.10, isFinished);
    const techBadge = (isFinished || partial || safeElapsed < 0)
      ? null
      : activeTechniqueBadgeAt(this.techniqueTrack, clampedSec, 0.45, 0.10);
    const keyLevels = (isFinished || partial || safeElapsed < 0)
      ? { up: 0, down: 0, left: 0, right: 0, drift: 0, boost: 0, exceed: 0 }
      : keyVisualLevelsAt(this.keyTrack, clampedSec, 0.12);

    // Continuous 60Hz keycap phosphor-afterglow updates (0ms attack + 120ms smooth decay)
    const tlBucket = Math.round(safeElapsed * 60);
    if (force || tlBucket !== this.lastTimelineBucket) {
      this.lastTimelineBucket = tlBucket;
      for (const [key, cap] of this.caps) {
        const rawLv = Number(keyLevels[key]) || 0;
        const lv = key === 'up' ? Math.max(rawLv, upGold.level) : rawLv;
        cap.classList.toggle('is-active', lv >= 0.08);
        cap.style.setProperty('--lv', lv.toFixed(3));
        cap.style.transform = lv > 0.01 ? `translateY(${(2 * lv).toFixed(2)}px)` : '';
        if (key === 'up') {
          cap.classList.toggle('is-mini', upGoldActive);
        }
      }
      if (this.elements.capUpSub) {
        setText(
          this.elements.capUpSub,
          isFinished
            ? '冲线'
            : (upGold.level >= 0.25 && upGold.mode === 'superStart') || superStartKey
              ? '超起!'
              : (upGold.level >= 0.25 && upGold.mode === 'linkBoost')
                ? 'LINK!'
                : (upGold.level >= 0.25 && upGold.mode === 'mini') || miniKey
                  ? '小喷!'
                  : '油门',
        );
      }
      if (this.elements.quickPullBridge) {
        const showBridge = quickPullAlpha > 0.02;
        this.elements.quickPullBridge.hidden = !showBridge;
        if (showBridge) this.elements.quickPullBridge.style.opacity = quickPullAlpha.toFixed(3);
      }
      const feedItems = (isFinished || partial || safeElapsed < 0)
        ? []
        : techniqueFeedAt(this.techniqueFeed, clampedSec, {
          maxItems: 3,
          ttlSec: 3.6,
          enterSec: 0.14,
          exitSec: 0.45,
          finished: isFinished,
        });
      this.renderTechniqueFeed(feedItems);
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
      this.renderComboStreak(comboStreak);
      const kpsCurve = (isFinished || partial || safeElapsed <= 0)
        ? new Array(36).fill(0)
        : kpsCurveAt(this.keyTrack, clampedSec, { samples: 36, windowSec: 2.5, tauSec: 0.14, maxKps: 16, finished: isFinished });
      this.renderKpsWaveCanvas(kpsCurve);
      this.renderTimelineCanvas(safeElapsed);
    }

    const bucket = Math.floor(safeElapsed * 30);
    if (!force && bucket === this.lastUiBucket) return;
    this.lastUiBucket = bucket;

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
    const pressCount = this.keyTrack?.available && safeElapsed >= 0 ? pressCountAt(this.keyTrack, clampedSec) : 0;
    const kps = (isFinished || partial || safeElapsed <= 0) ? 0 : quantizedKpsAt(this.keyTrack, clampedSec, 0.20, 1.8);
    const slip = classifySlipAngle(motion.slipAngle, safeElapsed, isFinished);
    const statusBadge = fixedStatusBadgeAt({
      techBadge,
      elapsed: safeElapsed,
      finished: isFinished,
      partial,
      hz: this.stats.hz,
    });

    const participant = this.race.participants?.[this.slot];
    const finishSummary = buildFinishSummary(this.stats, {
      elapsed: safeElapsed,
      finished: isFinished,
      wallHits,
      nitroCount,
      pressCount,
      trackName: meta.track.name,
      kartName: participant?.kart?.name || meta.kart.name,
      techniqueSummary: this.techniqueSummary,
    });
    this.renderFinishCard(finishSummary);
    this.renderKeyCard({ isFinished, pressCount, kps, statusBadge });
    this.renderTechHeaderBadge(techBadge, isFinished || partial);
    this.renderSlipGauge(slip);

    this.lastSnapshot = {
      visible: this.visible,
      slot,
      mask,
      miniKey,
      slipZone: slip.zone,
      nitroCount,
      wallHits,
      pressCount,
    };
  }

  renderKpsWaveCanvas(curve) {
    const canvas = this.elements.kpsWave;
    const ctx = this.kpsWaveCtx;
    if (!canvas || !ctx) return;
    const cssW = Math.max(1, Math.round(canvas.clientWidth));
    const cssH = Math.max(1, Math.round(canvas.clientHeight));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const targetW = Math.round(cssW * dpr);
    const targetH = Math.round(cssH * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);
    const s = Math.max(0.7, Math.min(1.2, cssW / 136));
    drawKpsWave(ctx, curve, 0, 0, cssW, cssH, s);
  }

  renderTimelineCanvas(elapsed) {
    const canvas = this.elements.timelineCanvas;
    const ctx = this.timelineCtx;
    if (!canvas || !ctx) return;
    const cssW = Math.max(1, Math.round(canvas.clientWidth));
    const cssH = Math.max(1, Math.round(canvas.clientHeight));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const targetW = Math.round(cssW * dpr);
    const targetH = Math.round(cssH * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);
    const s = Math.max(0.68, Math.min(1.15, cssW / 478));
    drawDualTimelineTracks(ctx, {
      elapsed,
      mechanicTrack: this.mechanicTrack,
      keyTrack: this.keyTrack,
      techniqueTrack: this.techniqueTrack,
      x: 0,
      y: 0,
      w: cssW,
      h: cssH,
      s,
    });
  }

  renderTechniqueFeed(items) {
    const el = this.elements.feed;
    if (!el) return;
    if (!Array.isArray(items) || items.length === 0) {
      if (this.lastFeedKey !== '') {
        this.lastFeedKey = '';
        el.replaceChildren();
      }
      return;
    }
    const key = items.map(it => `${it.id}@${Math.round(it.time * 100)}:${Math.round(it.opacity * 25)}:${Math.round((it.slideOffsetPx || 0) * 2)}`).join('|');
    if (key === this.lastFeedKey) return;
    this.lastFeedKey = key;
    const frag = document.createDocumentFragment();
    for (const item of items) {
      const row = document.createElement('div');
      row.className = item.isNewest ? 'bc-feed-item is-newest' : 'bc-feed-item';
      row.style.opacity = Number(item.opacity || 0).toFixed(3);
      row.style.setProperty('--accent', item.color || '#38bdf8');
      if (item.isNewest && item.border) row.style.borderColor = item.border;
      if (item.slideOffsetPx > 0.2) {
        row.style.transform = `translateY(${item.slideOffsetPx.toFixed(1)}px)`;
      }
      const label = document.createElement('span');
      label.className = 'bc-feed-label';
      label.textContent = item.label || '';
      row.append(label);
      if (item.meta) {
        const meta = document.createElement('span');
        meta.className = 'bc-feed-meta';
        meta.textContent = item.meta;
        if (item.isNewest && item.color) meta.style.color = item.color;
        row.append(meta);
      }
      frag.append(row);
    }
    el.replaceChildren(frag);
  }

  renderComboStreak(streak) {
    const el = this.elements.combo;
    if (!el) return;
    if (!streak?.visible || !(streak.alpha > 0.02)) {
      if (this.lastComboKey !== '') {
        this.lastComboKey = '';
        el.hidden = true;
      }
      return;
    }
    const streaks = Array.isArray(streak.specialtyStreaks) ? streak.specialtyStreaks.slice(0, 2) : [];
    const key = `${streak.comboCount}:${Math.round((streak.alpha || 0) * 25)}:${Math.round((streak.remainingRatio || 0) * 40)}:${Math.round((streak.justIncrementedProgress || 0) * 20)}:${streaks.map(s => `${s.id}x${s.count}`).join(',')}`;
    if (key === this.lastComboKey) return;
    this.lastComboKey = key;

    el.hidden = false;
    el.style.opacity = Number(streak.alpha || 0).toFixed(3);
    const frag = document.createDocumentFragment();
    if ((streak.comboCount || 0) >= 2) {
      const top = document.createElement('div');
      top.className = 'bc-combo-top';
      const labelBox = document.createElement('div');
      labelBox.className = 'bc-combo-eyebrow';
      labelBox.innerHTML = '<strong>COMBO</strong><span>连击</span>';
      const num = document.createElement('div');
      num.className = 'bc-combo-num';
      num.textContent = `×${Math.round(streak.comboCount)}`;
      const pop = Math.max(0, Math.min(1, Number(streak.justIncrementedProgress) || 0));
      if (pop > 0.01) {
        num.style.transform = `scale(${(1 + 0.08 * Math.pow(pop, 1.5)).toFixed(3)})`;
      }
      top.append(labelBox, num);
      frag.append(top);

      const bar = document.createElement('div');
      bar.className = 'bc-combo-bar';
      const fill = document.createElement('i');
      fill.style.width = `${(Math.max(0, Math.min(1, Number(streak.remainingRatio) || 0)) * 100).toFixed(1)}%`;
      bar.append(fill);
      frag.append(bar);
    }
    if (streaks.length > 0) {
      const row = document.createElement('div');
      row.className = 'bc-combo-streaks';
      for (const st of streaks) {
        const pill = document.createElement('span');
        pill.className = 'bc-combo-pill';
        pill.textContent = st.label;
        pill.style.color = st.color;
        pill.style.background = st.bg;
        pill.style.borderColor = st.border;
        pill.style.opacity = Number(st.alpha || 1).toFixed(3);
        row.append(pill);
      }
      frag.append(row);
    }
    el.replaceChildren(frag);
  }

  renderTechHeaderBadge(techBadge, hidden) {
    const el = this.elements.techBadge;
    if (!el) return;
    const alpha = (!hidden && techBadge) ? Number(techBadge.alpha ?? 1) : 0;
    const nextId = alpha > 0.02 ? techBadge.id : '';
    if (!nextId) {
      if (this.lastTechId !== '') {
        this.lastTechId = '';
        el.hidden = true;
      }
      return;
    }
    if (nextId !== this.lastTechId) {
      this.lastTechId = nextId;
      el.hidden = false;
      el.textContent = techBadge.label;
      el.style.color = techBadge.color;
      el.style.background = techBadge.bg;
      el.style.borderColor = techBadge.border;
    }
    el.style.opacity = alpha.toFixed(3);
  }

  renderFinishCard(summary) {
    const { finishCard, finishBadge, finishTime, finishSplits, finishMetrics, finishTech, finishSub } = this.elements;
    if (!finishCard) return;
    if (!summary || !summary.visible) {
      finishCard.hidden = true;
      return;
    }
    finishCard.hidden = false;
    finishCard.style.opacity = String(summary.alpha);
    setText(finishBadge, summary.badgeText);
    setText(finishTime, summary.timeText);
    setText(finishSplits, summary.splitsText);
    if (finishSplits) finishSplits.hidden = !summary.splitsText;
    setText(finishMetrics, summary.metricsLine);
    if (finishTech) {
      setText(finishTech, summary.techniquesLine || '');
      finishTech.hidden = !summary.techniquesLine;
    }
    setText(finishSub, summary.subtitle);
  }

  renderKeyCard({ isFinished, pressCount, kps, statusBadge }) {
    const { keysRate, keysChips, keysCount, kpsValue } = this.elements;
    if (isFinished) {
      setText(keysRate, `实机 ${this.stats.hz}Hz · ${this.stats.totalDecisions.toLocaleString('en-US')} 拍`);
    } else {
      setText(keysRate, `${this.stats.hz}Hz · ${this.stats.stepMs}ms`);
    }

    if (keysChips && statusBadge) {
      const badgeKey = `${statusBadge.id}|${statusBadge.label}`;
      if (badgeKey !== this.lastChipsKey) {
        this.lastChipsKey = badgeKey;
        const span = document.createElement('span');
        span.className = 'bc-chip bc-status-badge';
        span.textContent = statusBadge.label;
        span.style.color = statusBadge.color;
        span.style.background = statusBadge.bg;
        span.style.borderColor = statusBadge.border;
        keysChips.replaceChildren(span);
      }
      const child = keysChips.firstElementChild;
      if (child) {
        child.style.opacity = String(Number(statusBadge.alpha ?? 1).toFixed(3));
      }
    }

    if (this.keyTrack?.available) {
      setText(keysCount, `累计 ${pressCount}`);
    } else {
      setText(keysCount, '无按键记录');
    }

    if (kpsValue) {
      setText(kpsValue, `${kps.toFixed(1)} 键/秒`);
      kpsValue.style.color = kps <= 0.1
        ? '#64748b'
        : kps < 3
          ? '#7dd3fc'
          : kps < 10
            ? '#34d399'
            : '#fbbf24';
    }
  }

  renderSlipGauge(slip) {
    const { slipReadout, slipNeedle } = this.elements;
    if (slipReadout) {
      slipReadout.dataset.color = slip.color;
      setText(slipReadout, `${slip.deg.toFixed(1)}° · ${slip.label}`);
    }
    if (slipNeedle) {
      slipNeedle.style.left = `${(slip.ratio * 100).toFixed(2)}%`;
    }
  }

  snapshot() {
    return this.lastSnapshot ?? { visible: this.visible, slot: this.slot };
  }
}
