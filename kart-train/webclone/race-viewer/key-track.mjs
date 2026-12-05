import { INPUT_KEYS } from '../race/race-format.mjs';

/** Display order, labels (the game's default bindings, as on the live driving page) and lane colours. */
export const KEY_LANES = Object.freeze([
  { key: 'up', label: '↑', action: '前进', color: '#9be58f' },
  { key: 'down', label: '↓', action: '刹车', color: '#ff8f8f' },
  { key: 'left', label: '←', action: '左转', color: '#7fc8ff' },
  { key: 'right', label: '→', action: '右转', color: '#a9b8ff' },
  { key: 'drift', label: 'Shift', action: '漂移', color: '#ffd166' },
  { key: 'boost', label: 'Ctrl', action: '加速器', color: '#ff9f43' },
  { key: 'exceed', label: 'Space', action: '超越', color: '#c792ea' },
].map(lane => Object.freeze({ ...lane, bit: 1 << INPUT_KEYS.indexOf(lane.key) })));

/**
 * One racer's recorded keys, ready for the HUD: the hold list (`starts[i]` is the first physics tick of
 * hold i, `masks[i]` its keys), per-key intervals in seconds, and per-key totals. A recording without
 * `inputs` (KSV imports, replays made before key capture) yields `available: false`.
 */
export function buildKeyTrack(race, slot) {
  const tickMs = Number(race?.metadata?.tickMs) || 16;
  const ticks = Math.max(0, Number(race?.metadata?.ticks) || 0);
  const duration = ticks * tickMs / 1000;
  const lanes = Object.fromEntries(KEY_LANES.map(lane => [lane.key, []]));
  const stats = Object.fromEntries(KEY_LANES.map(lane => [lane.key, { presses: 0, seconds: 0 }]));
  const record = race?.inputs?.slots?.[slot];
  const starts = [0], masks = [0];
  if (!record || !Array.isArray(record.changes))
    return { available: false, tickMs, ticks, duration, repeat: undefined, starts, masks, lanes, stats, changes: 0 };

  for (const [tick, mask] of record.changes) {
    if (tick >= ticks) break; // A closing entry at the final tick holds nothing.
    if (mask === masks[masks.length - 1]) continue;
    if (tick === starts[starts.length - 1]) masks[masks.length - 1] = mask;
    else { starts.push(tick); masks.push(mask); }
  }
  for (const lane of KEY_LANES) {
    let open;
    for (let index = 0; index <= starts.length; index++) {
      const held = index < starts.length && (masks[index] & lane.bit) !== 0;
      const time = (index < starts.length ? starts[index] : ticks) * tickMs / 1000;
      if (held && open === undefined) open = time;
      else if (!held && open !== undefined) {
        lanes[lane.key].push({ start: open, end: time });
        stats[lane.key].presses++;
        stats[lane.key].seconds += time - open;
        open = undefined;
      }
    }
  }
  return { available: true, tickMs, ticks, duration, repeat: record.repeat, starts, masks, lanes, stats,
    changes: starts.length - 1 };
}

const IDLE = Object.freeze({ mask: 0, index: -1, start: 0, end: 0 });

/**
 * The hold in effect at a replay time. `index` is -1 before the start; at or after the end of the
 * recording the last hold is reported with no keys, because the race is over.
 */
export function holdAt(track, seconds) {
  if (!track?.available || !(seconds >= 0)) return IDLE;
  const last = track.starts.length - 1;
  if (seconds >= track.duration) return { mask: 0, index: last, start: track.duration, end: track.duration };
  // 0.016 * 1000 / 16 is not exactly 1 in floating point; the epsilon keeps tick edges stable.
  const tick = Math.floor(seconds * 1000 / track.tickMs + 1e-6);
  let low = 0, high = last;
  while (low < high) {
    const middle = (low + high + 1) >> 1;
    if (track.starts[middle] <= tick) low = middle; else high = middle - 1;
  }
  return { mask: track.masks[low], index: low, start: track.starts[low] * track.tickMs / 1000,
    end: (low < last ? track.starts[low + 1] : track.ticks) * track.tickMs / 1000 };
}

/** The hold that follows hold `index` (-1 = before the start), or undefined after the last one. */
export function holdAfter(track, index) {
  const next = index + 1;
  if (!track?.available || next < 0 || next >= track.starts.length) return undefined;
  return { mask: track.masks[next], index: next, start: track.starts[next] * track.tickMs / 1000 };
}

/** "前进 + 左转 + 漂移" for a key mask. */
export function comboText(mask, empty = '不按键') {
  const held = KEY_LANES.filter(lane => mask & lane.bit).map(lane => lane.action);
  return held.length ? held.join(' + ') : empty;
}

/** What the fingers do between two holds: "按 → Shift · 松 ←". */
export function changeText(from, to) {
  const labels = bits => KEY_LANES.filter(lane => bits & lane.bit).map(lane => lane.label).join(' ');
  const pressed = labels(to & ~from), released = labels(from & ~to);
  return [pressed && `按 ${pressed}`, released && `松 ${released}`].filter(Boolean).join(' · ') || '按键不变';
}

/** Index of the first interval that ends after `seconds` (intervals are sorted and disjoint). */
export function firstSegmentAfter(segments, seconds) {
  let low = 0, high = segments.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (segments[middle].end <= seconds) low = middle + 1; else high = middle;
  }
  return low;
}
