// The watched racer's recorded keys: live keycaps, the current hold in words, a scrolling fingering
// strip on the stage, and a whole-run fingering rail under the timeline. Pure lookups live in key-track.mjs.
import { KEY_LANES, buildKeyTrack, changeText, comboText, firstSegmentAfter, holdAfter, holdAt } from './key-track.mjs';

const $ = id => document.getElementById(id);
const STORAGE_KEY = 'kart.race.showKeys';
const STYLES = new Set(['current', 'compact', 'minimal']);
/** The strip shows a little of what was just pressed and more of what comes next. */
const ROLL_PAST_SECONDS = 0.8, ROLL_AHEAD_SECONDS = 2.2;
const CAP_LAYOUT = [['drift', 1, 1], ['boost', 1, 2], ['exceed', 2, 2],
  ['up', 2, 1], ['left', 1, 2], ['down', 2, 2], ['right', 3, 2]];
const MODIFIERS = new Set(['drift', 'boost', 'exceed']);
const lane = key => KEY_LANES.find(item => item.key === key);

export class KeyHud {
  constructor({ race, embedded, racerName, seek, onChange }) {
    this.race = race; this.embedded = embedded; this.racerName = racerName; this.seek = seek;
    this.onChange = onChange ?? (() => {});
    this.slot = -1; this.track = undefined;
    this.mask = -1; this.holdIndex = -2; this.clock = NaN; this.style = 'current';
    this.rollSize = { width: 0, height: 0 }; this.railSize = { width: 0, height: 0 };
    try { this.visible = localStorage.getItem(STORAGE_KEY) !== '0'; } catch { this.visible = true; }
    this.elements = {
      hud: $('key-hud'), source: $('key-hud-source'), rate: $('key-hud-rate'), live: $('key-hud-live'),
      caps: $('key-caps'), combo: $('key-hud-combo'), held: $('key-hud-held'), next: $('key-hud-next'),
      tick: $('key-hud-tick'), roll: $('key-roll'), rollLabels: $('key-roll-labels'), empty: $('key-hud-empty'),
      toggle: $('keys-toggle'), rail: $('key-rail'), railLabels: $('key-rail-labels'), railBody: $('key-rail-body'),
      railCanvas: $('key-rail-canvas'), playhead: $('key-rail-playhead'),
    };
    this.caps = new Map();
    this.buildCaps();
    for (const element of [this.elements.rollLabels, this.elements.railLabels])
      element.replaceChildren(...KEY_LANES.map(item => {
        const label = document.createElement('span');
        label.textContent = item.label;
        label.dataset.key = item.key;
        return label;
      }));
    this.elements.toggle.disabled = false;
    this.elements.toggle.addEventListener('click', () => this.setVisible(!this.visible));
    this.elements.railBody.addEventListener('click', event => {
      if (!this.track?.available) return;
      const rect = this.elements.railBody.getBoundingClientRect();
      if (rect.width > 0) this.seek(Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)) * this.track.duration);
    });
    // A hidden canvas reports no size; the observer also fires when it is shown again.
    new ResizeObserver(([entry]) => { this.rollSize = this.fit(this.elements.roll, entry); this.onChange(); })
      .observe(this.elements.roll);
    new ResizeObserver(([entry]) => {
      this.railSize = this.fit(this.elements.railCanvas, entry); this.drawRail(); this.onChange();
    }).observe(this.elements.railBody);
    void this.loadStyle();
    this.applyVisibility();
  }

  buildCaps() {
    const modifiers = document.createElement('div'), arrows = document.createElement('div');
    modifiers.className = 'key-caps-group'; arrows.className = 'key-caps-group key-caps-arrows';
    for (const [key, column, row] of CAP_LAYOUT) {
      const item = lane(key), cap = document.createElement('span');
      cap.className = 'key-cap'; cap.dataset.key = key; cap.textContent = item.label;
      cap.setAttribute('aria-label', `${item.label} ${item.action}`);
      cap.title = item.action;
      cap.style.gridColumn = String(column); cap.style.gridRow = String(row);
      cap.style.setProperty('--cap-color', item.color);
      this.caps.set(item, cap);
      (MODIFIERS.has(key) ? modifiers : arrows).append(cap);
    }
    this.elements.caps.replaceChildren(modifiers, arrows);
  }

  /** The panel's "键位指示风格" also shapes the keycaps here; the standalone viewer (served at /) has no such setting. */
  async loadStyle() {
    if (!location.pathname.startsWith('/race/')) return;
    try {
      const response = await fetch('/api/appearance', { cache: 'no-store' });
      if (response.ok) this.setStyle((await response.json())?.settings?.keyStyle);
    } catch { /* Keep the default keycaps. */ }
  }

  setStyle(value) {
    if (!STYLES.has(value)) return;
    this.style = value;
    this.elements.hud.dataset.style = value;
    this.onChange();
  }

  fit(canvas, entry) {
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    const size = { width: Math.round(entry.contentRect.width * ratio), height: Math.round(entry.contentRect.height * ratio) };
    if (canvas.width !== size.width) canvas.width = size.width;
    if (canvas.height !== size.height) canvas.height = size.height;
    return size;
  }

  setVisible(enabled) {
    this.visible = enabled;
    try { localStorage.setItem(STORAGE_KEY, enabled ? '1' : '0'); } catch { /* This session still follows the choice. */ }
    this.mask = -1; this.holdIndex = -2;
    this.applyVisibility();
    this.onChange();
  }

  applyVisibility() {
    const { hud, rail, toggle } = this.elements, available = !!this.track?.available;
    hud.hidden = !this.visible;
    rail.hidden = !this.visible || !available;
    document.body.classList.toggle('has-key-rail', this.visible && available);
    toggle.setAttribute('aria-pressed', String(this.visible));
    toggle.textContent = this.embedded ? `键位：${this.visible ? '开' : '关'}` : this.visible ? '隐藏键位' : '显示键位';
    toggle.title = `K ${this.visible ? '隐藏' : '显示'}实时按键与指法时间轴`;
  }

  setSlot(slot) {
    this.slot = slot;
    const track = this.track = buildKeyTrack(this.race, slot);
    const { source, rate, live, empty, railLabels } = this.elements;
    source.textContent = this.racerName(slot);
    live.hidden = !track.available; empty.hidden = track.available;
    if (track.available) {
      const hertz = track.repeat ? 1000 / (track.repeat * track.tickMs) : undefined;
      rate.textContent = hertz ? `决策 ${Number(hertz.toFixed(2))} Hz` : '';
      rate.title = hertz ? `每 ${track.repeat} 拍（${track.repeat * track.tickMs} 毫秒）决定一次按键` : '';
      source.dataset.provenance = '实';
      source.title = '生成回放时逐拍记录的实际按键';
      for (const label of railLabels.children) {
        const item = lane(label.dataset.key), total = track.stats[item.key];
        label.title = `${item.label} ${item.action}：按下 ${total.presses} 次，共 ${total.seconds.toFixed(1)} 秒`;
      }
    } else {
      rate.textContent = '';
      delete source.dataset.provenance;
      source.title = '';
      empty.textContent = this.race.metadata?.replay?.source === 'dual-ksv'
        ? 'KSV 录像只保存车辆的位置和状态，没有按键，所以这里显示不了指法。'
        : '这份回放生成时还没有记录按键。回到训练面板重新生成一次回放，就能看到指法。';
    }
    this.mask = -1; this.holdIndex = -2;
    this.applyVisibility();
    this.drawRail();
  }

  /** Call every drawn frame with the watched racer and the replay clock (negative during the countdown). */
  update(slot, elapsed, force = false) {
    if (slot !== this.slot) { this.setSlot(slot); force = true; }
    const track = this.track;
    if (!this.visible || !track.available) return;
    const hold = holdAt(track, elapsed);
    if (force || hold.mask !== this.mask) {
      this.mask = hold.mask;
      for (const [item, cap] of this.caps) cap.classList.toggle('is-held', (hold.mask & item.bit) !== 0);
    }
    const bucket = Math.floor(elapsed * 30);
    if (force || hold.index !== this.holdIndex || bucket !== this.clock) {
      this.holdIndex = hold.index; this.clock = bucket;
      this.describe(hold, elapsed);
    }
    this.drawRoll(elapsed);
    this.elements.playhead.style.left = `${Math.max(0, Math.min(100, elapsed / Math.max(.001, track.duration) * 100))}%`;
  }

  describe(hold, elapsed) {
    const { combo, held, next, tick } = this.elements, track = this.track;
    const set = (element, text) => { if (element.textContent !== text) element.textContent = text; };
    if (elapsed < 0) {
      let first = holdAfter(track, -1);
      if (first && !first.mask) first = holdAfter(track, first.index);
      set(combo, '倒计时'); set(held, '');
      set(next, !first ? '全程没有按键'
        : `${first.start < .005 ? '起跑时' : `起跑后 ${first.start.toFixed(2)} 秒`} · ${changeText(0, first.mask)}`);
      set(tick, `共 ${track.ticks} 拍`);
      return;
    }
    if (elapsed >= track.duration) {
      set(combo, '回放结束'); set(held, '');
      set(next, `全程换键 ${track.changes} 次`); set(tick, `共 ${track.ticks} 拍`);
      return;
    }
    const following = holdAfter(track, hold.index);
    set(combo, comboText(hold.mask));
    set(held, `${hold.mask ? '已按' : '已松开'} ${Math.max(0, elapsed - hold.start).toFixed(2)} 秒`);
    set(next, following ? `${Math.max(0, following.start - elapsed).toFixed(2)} 秒后 · ${changeText(hold.mask, following.mask)}`
      : '之后按键不再变化');
    set(tick, `第 ${Math.min(track.ticks, Math.floor(elapsed * 1000 / track.tickMs + 1e-6))} 拍`);
  }

  drawRoll(elapsed) {
    const { width, height } = this.rollSize;
    if (!width || !height) return;
    const context = this.elements.roll.getContext('2d'), track = this.track;
    const from = elapsed - ROLL_PAST_SECONDS, span = ROLL_PAST_SECONDS + ROLL_AHEAD_SECONDS;
    const now = Math.round(ROLL_PAST_SECONDS / span * width), row = height / KEY_LANES.length;
    const gap = Math.max(1, Math.round(row * .18));
    context.clearRect(0, 0, width, height);
    KEY_LANES.forEach((item, index) => {
      const top = Math.round(index * row), tall = Math.max(1, Math.round((index + 1) * row) - top - gap);
      context.globalAlpha = 1; context.fillStyle = '#ffffff0d';
      context.fillRect(0, top, width, tall);
      context.fillStyle = item.color;
      const segments = track.lanes[item.key];
      for (let i = firstSegmentAfter(segments, from); i < segments.length && segments[i].start < from + span; i++) {
        const left = Math.max(0, (segments[i].start - from) / span * width);
        const right = Math.min(width, Math.max(left + 1, (segments[i].end - from) / span * width));
        // Already pressed: dim. Still to come (and being held now): full colour.
        if (left < now) { context.globalAlpha = .34; context.fillRect(left, top, Math.min(right, now) - left, tall); }
        if (right > now) { context.globalAlpha = 1; context.fillRect(Math.max(left, now), top, right - Math.max(left, now), tall); }
      }
    });
    context.globalAlpha = 1; context.fillStyle = '#fff';
    context.fillRect(now - 1, 0, 2, height);
  }

  drawRail() {
    const { width, height } = this.railSize, track = this.track;
    if (!width || !height || !track?.available) return;
    const context = this.elements.railCanvas.getContext('2d');
    const row = height / KEY_LANES.length, duration = Math.max(.001, track.duration);
    context.clearRect(0, 0, width, height);
    KEY_LANES.forEach((item, index) => {
      const top = Math.round(index * row), tall = Math.max(1, Math.round((index + 1) * row) - top - 1);
      context.fillStyle = '#ffffff09';
      context.fillRect(0, top, width, tall);
      context.fillStyle = item.color;
      for (const segment of track.lanes[item.key]) {
        const left = segment.start / duration * width;
        context.fillRect(left, top, Math.max(1, (segment.end - segment.start) / duration * width), tall);
      }
    });
  }

  snapshot() {
    const mask = Math.max(0, this.mask);
    return { visible: this.visible, available: !!this.track?.available, slot: this.slot, style: this.style,
      mask, keys: KEY_LANES.filter(item => mask & item.bit).map(item => item.key),
      changes: this.track?.changes ?? 0, combo: this.elements.combo.textContent };
  }
}
