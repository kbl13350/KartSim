// Pure telemetry, slip-angle classification, zone naming, and tactical commentary logic
// for the broadcast HUD. Keeps all DOM and rendering concerns out of this module.
import { INPUT_KEYS, S } from '../race/race-format.mjs';

export const KEY_BITS = Object.freeze(
  Object.fromEntries(INPUT_KEYS.map((key, bit) => [key, 1 << bit])),
);

export const DEFAULT_HYSTERESIS_SECONDS = 0.35;

const VILLAGE_ZONES = Object.freeze([
  { until: 0.10, name: '起步 / 1号弯' },
  { until: 0.21, name: '大左C弯' },
  { until: 0.31, name: '大右C弯' },
  { until: 0.42, name: '连续上坡弯' },
  { until: 0.51, name: '高架入口弯' },
  { until: 0.64, name: '高架高速直道' },
  { until: 0.74, name: '高架出弯' },
  { until: 0.84, name: '后段右C弯' },
  { until: 0.92, name: '发卡弯 HP45' },
  { until: 1.01, name: '终点冲刺弯' },
]);

const VILLAGE_LAP_LENGTH_FALLBACK = 3711;
const EDGE_EPSILON = 1e-6;

const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

/** Number of sorted items with `item[field] <= limit` in O(log N). */
function countAtOrBefore(items, limit, field = 'start') {
  if (!Array.isArray(items) || items.length === 0) return 0;
  let low = 0;
  let high = items.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (items[mid][field] <= limit) low = mid + 1;
    else high = mid;
  }
  return low;
}

/**
 * O(log N) exact cumulative count of key-down edge transitions up to `elapsed`.
 * Uses the per-key disjoint hold intervals produced by `buildKeyTrack`.
 */
export function pressCountAt(track, elapsed) {
  if (!track?.available || !Number.isFinite(elapsed) || elapsed < 0) return 0;
  const limit = elapsed + EDGE_EPSILON;
  if (track.lanes && typeof track.lanes === 'object') {
    let total = 0;
    for (const key of INPUT_KEYS) {
      total += countAtOrBefore(track.lanes[key], limit, 'start');
    }
    return total;
  }
  return 0;
}

/**
 * O(log N) cumulative count of real nitro boost activations up to `elapsed`.
 * Priority:
 *  1. `techniqueTrack.events.realNitro` (strictly `boosterState === 3 || 4`, including
 *     seamless chained consumptions detected via `nativeHud` nitro slot drops).
 *  2. `keyTrack.lanes.boost` when `techniqueTrack` is absent.
 *  3. `mechanicTrack.lanes.boost` (excluding start-boost) as final fallback.
 */
export function boostCountAt(mechanicTrack, elapsed, keyTrack, techniqueTrack = null) {
  if (!Number.isFinite(elapsed) || elapsed < 0) return 0;
  const limit = elapsed + EDGE_EPSILON;
  const realNitro = techniqueTrack?.events?.realNitro;
  if (Array.isArray(realNitro)) {
    return countAtOrBefore(realNitro, limit, 'time');
  }
  if (keyTrack?.available && Array.isArray(keyTrack.lanes?.boost) && keyTrack.lanes.boost.length > 0) {
    return countAtOrBefore(keyTrack.lanes.boost, limit, 'start');
  }
  const boostLanes = mechanicTrack?.lanes?.boost;
  if (!Array.isArray(boostLanes) || boostLanes.length === 0) return 0;
  let count = countAtOrBefore(boostLanes, limit, 'start');
  if (count > 0 && Array.isArray(mechanicTrack?.events)) {
    const startEvent = mechanicTrack.events.find(event => event.kind === 'start' && event.time <= 1.5);
    if (startEvent && Math.abs(boostLanes[0].start - startEvent.time) <= 0.12 && boostLanes[0].start <= limit) {
      count = Math.max(0, count - 1);
    }
  }
  return count;
}

/** O(log N) cumulative count of wall-hit events up to `elapsed` from a sorted wall-event list. */
export function wallHitCountAt(wallEvents, elapsed) {
  if (!Array.isArray(wallEvents) || wallEvents.length === 0 || !Number.isFinite(elapsed) || elapsed < 0) {
    return 0;
  }
  return countAtOrBefore(wallEvents, elapsed + EDGE_EPSILON, 'time');
}

/**
 * Classify body slip angle into the 4 broadcast zones plus ready/finished states:
 *   - finished           -> 0.0° · 冲线完赛 (emerald, ratio 0)
 *   - elapsed <= 0       -> 0.0° · 发车待命 (sky, ratio 0)
 *   - < 20°              -> 纯抓地 (sky, 0..28%)
 *   - 20° .. < 50°       -> 过弯过渡 (amber, 28..66%)
 *   - 50° .. < 57°       -> 黄金拖漂 (emerald, 66..78%)
 *   - >= 57°             -> 大角控滑 (rose, 78..100%)
 */
export function classifySlipAngle(slipDeg, elapsed = 1, finished = false) {
  if (finished) {
    return { zone: 'finished', color: 'emerald', label: '冲线完赛', deg: 0, ratio: 0 };
  }
  if (!Number.isFinite(elapsed) || elapsed <= 0) {
    return { zone: 'ready', color: 'sky', label: '发车待命', deg: 0, ratio: 0 };
  }
  const deg = Math.abs(Number(slipDeg) || 0);
  if (deg < 20) {
    return { zone: 'grip', color: 'sky', label: '纯抓地', deg, ratio: clamp((deg / 20) * 0.28, 0, 0.28) };
  }
  if (deg < 50) {
    return {
      zone: 'transition',
      color: 'amber',
      label: '过弯过渡',
      deg,
      ratio: clamp(0.28 + ((deg - 20) / 30) * 0.38, 0.28, 0.66),
    };
  }
  if (deg < 57) {
    return {
      zone: 'golden',
      color: 'emerald',
      label: '黄金拖漂',
      deg,
      ratio: clamp(0.66 + ((deg - 50) / 7) * 0.12, 0.66, 0.78),
    };
  }
  return {
    zone: 'overslip',
    color: 'rose',
    label: '大角控滑',
    deg,
    ratio: clamp(0.78 + Math.min(1, (deg - 57) / 33) * 0.22, 0.78, 1),
  };
}

/** Whether the ↑ keycap should switch to the vivid gold "小喷!" highlight state. */
export function isMiniBoostKeyActive(mask, flags, { elapsed = 1, finished = false, partial = false } = {}) {
  if (finished || partial || !Number.isFinite(elapsed) || elapsed <= 0) return false;
  if (!flags?.mini) return false;
  const upHeld = (mask & KEY_BITS.up) !== 0;
  return upHeld || mask === 0;
}

/** Bottom-left amber/gold key-action caption. */
export function describeKeyAction(
  mask = 0,
  flags = {},
  { elapsed = 1, finished = false, partial = false, wallHits = 0, progressM = 0 } = {},
) {
  if (finished) return `冲线完成 · ${Math.max(0, Math.round(wallHits))} 撞击`;
  if (partial) return `半程回放结束 · ${Math.max(0, Math.round(progressM))}m`;
  if (!Number.isFinite(elapsed) || elapsed <= 0) return '等待发车信号';

  const up = (mask & KEY_BITS.up) !== 0;
  const left = (mask & KEY_BITS.left) !== 0;
  const right = (mask & KEY_BITS.right) !== 0;
  const drift = (mask & KEY_BITS.drift) !== 0;
  const boost = (mask & KEY_BITS.boost) !== 0;
  const exceed = (mask & KEY_BITS.exceed) !== 0;

  if (boost) return '释放氮气 · 全速推进';
  if (isMiniBoostKeyActive(mask, flags, { elapsed, finished, partial })) {
    return '松 ↑ 瞬按 · 触发小喷';
  }
  if (exceed || (mask === 0 && flags?.exceed)) return '触发 EX 高能瞬时加速';
  if (drift && left && right) return 'Shift + ←→ 双键切弯控漂';
  if (drift && right) return 'Shift + → 右向切弯起漂';
  if (drift && left) return 'Shift + ← 左向切弯起漂';
  if (flags?.drift && !drift) return '松 Shift 反打维持拖漂';
  if ((flags?.mini || flags?.dual) && up) return '松 ↑ 瞬按 · 触发小喷';
  if (left && right) return '← + → 双键快拉控角';
  if (left) return '← 精准贴内微调';
  if (right) return '→ 精准贴内微调';
  if (up) return '全油门直行推进';
  return '滑行控速过渡';
}

/**
 * Landmark zone label for `village_R01` (all 10 verified landmarks) and clean
 * `L{lap} · {km} ({pct}%)` progression for any of the other 380 tracks.
 */
export function zoneLabelAt(trackId, lap, distance, totalDist, laps) {
  const safeLap = Math.max(1, Math.round(Number(lap) || 1));
  const dist = Math.max(0, Number(distance) || 0);
  const total = Math.max(0, Number(totalDist) || 0);

  if (trackId === 'village_R01') {
    let lapLen;
    if (Number.isFinite(laps) && laps >= 1 && total > 0) {
      lapLen = total / laps;
    } else if (safeLap > 1 && total > 0) {
      lapLen = total / Math.max(2, safeLap);
    } else if (total > 5000) {
      lapLen = total / 2;
    } else if (total > 0) {
      lapLen = total;
    } else {
      lapLen = VILLAGE_LAP_LENGTH_FALLBACK;
    }
    const lapDist = Math.max(0, dist - (safeLap - 1) * lapLen);
    const frac = clamp(lapDist / Math.max(1, lapLen), 0, 0.9999);
    const landmark = (VILLAGE_ZONES.find(zone => frac < zone.until) ?? VILLAGE_ZONES[VILLAGE_ZONES.length - 1]).name;
    return `L${safeLap} · ${landmark}`;
  }

  const kmText = `${(dist / 1000).toFixed(2)}km`;
  if (total > 0) {
    const pct = clamp(Math.round((dist / total) * 100), 0, 100);
    return `L${safeLap} · ${kmText} (${pct}%)`;
  }
  return `L${safeLap} · ${kmText}`;
}

/** Format clock time as M:SS.mmm (compact broadcast style, e.g. 1:35.363). */
export function formatBroadcastClock(seconds) {
  const ms = Math.max(0, Math.round((Number(seconds) || 0) * 1000));
  const minutes = Math.floor(ms / 60000);
  const secs = Math.floor(ms / 1000) % 60;
  const millis = ms % 1000;
  return `${minutes}:${String(secs).padStart(2, '0')}.${String(millis).padStart(3, '0')}`;
}

function buildFinishDetail({ totalDecisions = 0, hz = 60, lapSplits = [], wallHits = 0 }) {
  const parts = [];
  if (totalDecisions > 0) {
    parts.push(`全程 ${Math.round(totalDecisions).toLocaleString('en-US')} 拍 ${hz}Hz 实机控制`);
  } else {
    parts.push(`${hz}Hz 物理回放完赛`);
  }
  if (Array.isArray(lapSplits) && lapSplits.length > 0) {
    const splits = lapSplits.map((sec, idx) => `L${idx + 1} ${sec.toFixed(2)}s`).join(' + ');
    parts.push(`${splits}，${wallHits === 0 ? '零失误冲线。' : `${wallHits} 次碰撞完赛。`}`);
  } else {
    parts.push(wallHits === 0 ? '全程零碰撞稳定冲线。' : `全程 ${wallHits} 次撞击完成比赛。`);
  }
  return parts.join('，');
}

function rawDecision(state) {
  const {
    elapsed = 0,
    finished = false,
    partial = false,
    mask = 0,
    flags = {},
    slipDeg = 0,
    kmh = 0,
    yawRate = 0,
    lap = 1,
    laps = 2,
    distance = 0,
    totalDist = 0,
    zoneLabel = '',
    wallHits = 0,
    progressM = distance,
    peakKmh = kmh,
    nitroCount = 0,
    nitroJustTriggered = false,
    totalDecisions = 0,
    hz = 60,
    lapSplits = [],
  } = state;

  if (finished) {
    return {
      id: 'finished',
      icon: '🏁',
      title: `冲线完赛 · ${Math.max(0, Math.round(wallHits))} 撞击`,
      detail: buildFinishDetail({ totalDecisions, hz, lapSplits, wallHits }),
      tone: 'emerald',
      critical: true,
      immediate: true,
    };
  }
  if (partial) {
    return {
      id: 'partial',
      icon: '🏁',
      title: `半程回放结束 · ${Math.max(0, Math.round(progressM))}m`,
      detail: `已推进 ${Math.max(0, Math.round(progressM))}m（极速 ${Math.round(peakKmh)} km/h · ${Math.max(0, Math.round(wallHits))} 撞击），本片段为未完赛录制回放。`,
      tone: 'amber',
      critical: true,
      immediate: true,
    };
  }
  if (!Number.isFinite(elapsed) || elapsed <= 0) {
    return {
      id: 'countdown',
      icon: '⏱',
      title: '起步信号倒计时',
      detail: '赛车与车手已就位，锁定发车瞬间准备触发完美超级起步。',
      tone: 'sky',
      critical: true,
      immediate: true,
    };
  }

  const absSlip = Math.abs(Number(slipDeg) || 0);
  const boostKey = (mask & KEY_BITS.boost) !== 0;
  const exceedKey = (mask & KEY_BITS.exceed) !== 0;
  const dualLR = (mask & KEY_BITS.left) !== 0 && (mask & KEY_BITS.right) !== 0;

  if (flags?.start) {
    return {
      id: 'start_boost',
      icon: '🚀',
      title: '超级起步瞬间爆发',
      detail: '精准卡点起跑激活起步喷，第一时间拉升初速抢占理想入弯线。',
      tone: 'amber',
      critical: false,
      immediate: true,
    };
  }
  if (flags?.exceed || exceedKey) {
    return {
      id: 'exceed',
      icon: '⚡',
      title: '高能 EX 瞬时爆发',
      detail: '把握低阻加速段触发 EX 瞬时推进，瞬间拉高极速上限撕开速度差。',
      tone: 'emerald',
      critical: false,
      immediate: true,
    };
  }
  if ((boostKey || nitroJustTriggered) && nitroCount > 0) {
    return {
      id: 'nitro_chain',
      icon: '🔥',
      title: `无缝续氮 · 第 ${Math.max(1, Math.round(nitroCount))} 瓶`,
      detail: '氮气无缝衔接续喷不留空档，直道与出弯全程锁住满额极速推力。',
      tone: 'orange',
      critical: false,
      immediate: true,
    };
  }
  if (flags?.mini || flags?.dual) {
    const dualActive = Boolean(flags?.dual);
    return {
      id: 'mini_boost',
      icon: '✨',
      title: dualActive ? '拖漂衔接双喷连携' : '出弯瞬发小喷连携',
      detail: dualActive
        ? '紧咬拖漂收尾双喷窗口，连续点喷把出弯瞬时加速度吃满。'
        : '精准捕捉出弯 0.5s 小喷窗口，毫秒级点按 ↑ 瞬间补足出弯速度。',
      tone: 'gold',
      critical: false,
      immediate: true,
    };
  }
  const inHairpin = (typeof zoneLabel === 'string' && zoneLabel.includes('发卡弯'))
    && (flags?.drift || absSlip >= 32);
  const tightHairpinSlip = flags?.drift && (absSlip >= 57 || (absSlip >= 48 && Math.abs(Number(yawRate) || 0) >= 75));
  if (inHairpin || tightHairpinSlip) {
    return {
      id: 'hairpin',
      icon: '🎯',
      title: '急弯控角极限贴内',
      detail: '面对高曲率急弯提前切入内线，反向微调稳住车尾滑角避免过滑失速。',
      tone: 'rose',
      critical: false,
      immediate: false,
    };
  }
  if (absSlip >= 50 && absSlip < 57) {
    return {
      id: 'golden_drift',
      icon: '⚡',
      title: '黄金滑角拖漂加速',
      detail: '车身稳定卡入 50–56° 黄金滑角区，兼顾高速拖漂极速与高效集气。',
      tone: 'emerald',
      critical: false,
      immediate: false,
    };
  }
  if (dualLR) {
    return {
      id: 'dual_lr',
      icon: '🎛',
      title: '双键快拉细腻控角',
      detail: '← + → 双方向高速交替拉正车头姿态，在紧贴内线的同时抑制侧滑掉速。',
      tone: 'sky',
      critical: false,
      immediate: false,
    };
  }
  if (flags?.drift || absSlip >= 25) {
    return {
      id: 'drifting',
      icon: '🌀',
      title: '贴内大弯高速集气',
      detail: '顺势切入内侧弯心保持滑移集气，压缩过弯几何弧长快速攒满氮气槽。',
      tone: 'purple',
      critical: false,
      immediate: false,
    };
  }
  const nearFinish = lap >= laps && totalDist > 0 && (distance / totalDist) >= 0.90;
  if (nearFinish) {
    return {
      id: 'final_sprint',
      icon: '🏁',
      title: '末段锁速全油门冲线',
      detail: '终点线近在咫尺，果断放弃多余补气动作，纯抓地直推极速冲线。',
      tone: 'emerald',
      critical: false,
      immediate: false,
    };
  }
  const onElevated = typeof zoneLabel === 'string' && zoneLabel.includes('高架高速直道');
  if ((kmh >= 210 && absSlip < 18) || (onElevated && absSlip < 20)) {
    return {
      id: 'straight',
      icon: '💨',
      title: onElevated ? '高架直道极速巡航' : '高速直道纯抓地巡航',
      detail: '迅速回正车身消除横向摩擦损耗，全速贴线直推并预留下一弯入弯角度。',
      tone: 'sky',
      critical: false,
      immediate: false,
    };
  }
  return {
    id: 'approach',
    icon: '🧭',
    title: '极限贴线预摆入弯',
    detail: '根据前方赛道走势实时微调车头指向与内线边距，顺畅衔接下一段过弯节奏。',
    tone: 'sky',
    critical: false,
    immediate: false,
  };
}

/**
 * Compute the tactical commentary decision with >=0.35s anti-flicker hysteresis on
 * non-critical states. Pure function: caller passes the previous returned decision.
 */
export function describeDecision(state, previous = null, hysteresisSec = DEFAULT_HYSTERESIS_SECONDS) {
  const elapsed = Number(state?.elapsed) || 0;
  const next = rawDecision(state ?? {});
  const minDwell = Math.max(0, Number(hysteresisSec) || 0);

  if (!previous || !Number.isFinite(previous.since) || elapsed < previous.since) {
    return { ...next, since: elapsed };
  }
  if (next.id === previous.id) {
    return { ...next, since: previous.since };
  }
  if (next.critical || previous.critical) {
    return { ...next, since: elapsed };
  }
  const heldFor = elapsed - previous.since;
  if (next.immediate && !previous.immediate) {
    return { ...next, since: elapsed };
  }
  if (heldFor < minDwell) {
    return { ...previous };
  }
  return { ...next, since: elapsed };
}

/**
 * Extract real per-frame AI telemetry if the replay provides it.
 * Never fabricates probabilities, value estimates, or inference latency.
 */
export function extractAiTelemetry(race, slot, frameIndex) {
  const sources = [
    race?.frames?.[frameIndex]?.aiTelemetry?.[slot],
    race?.aiTelemetry?.slots?.[slot]?.frames?.[frameIndex],
    race?.aiTelemetry?.slots?.[slot]?.[frameIndex],
    race?.metadata?.aiTelemetry?.slots?.[slot]?.[frameIndex],
  ];
  for (const entry of sources) {
    if (!entry || typeof entry !== 'object') continue;
    const hasProbs = Array.isArray(entry.probs)
      ? entry.probs.length > 0
      : Boolean(entry.probs && typeof entry.probs === 'object' && Object.keys(entry.probs).length > 0);
    const hasValue = Number.isFinite(entry.value);
    const hasLatency = Number.isFinite(entry.inferenceMs) && entry.inferenceMs >= 0;
    if (hasProbs || hasValue || hasLatency) {
      return {
        probs: hasProbs ? entry.probs : null,
        value: hasValue ? entry.value : null,
        inferenceMs: hasLatency ? entry.inferenceMs : null,
      };
    }
  }
  return null;
}

function formatRealProbs(probs) {
  if (Array.isArray(probs)) {
    const items = probs
      .filter(item => item && typeof item.label === 'string' && Number.isFinite(item.prob))
      .slice(0, 2)
      .map(item => `${item.label} ${Math.round(clamp(item.prob, 0, 1) * 100)}%`);
    return items.length ? `置信度: ${items.join(' · ')}` : null;
  }
  if (probs && typeof probs === 'object') {
    const items = Object.entries(probs)
      .filter(([, prob]) => Number.isFinite(prob))
      .slice(0, 2)
      .map(([label, prob]) => `${label} ${Math.round(clamp(prob, 0, 1) * 100)}%`);
    return items.length ? `置信度: ${items.join(' · ')}` : null;
  }
  return null;
}

/**
 * Honest footer telemetry for the bottom-right card.
 * Displays real `置信度:` / `V(s)` ONLY when `aiTelemetry` contains real model outputs;
 * otherwise displays live physics telemetry (`实测: 极速 ... km/h · 加速 ...` & `推进 ...m`).
 */
export function formatFooterTelemetry({
  aiTelemetry = null,
  finished = false,
  partial = false,
  elapsed = 0,
  finishSeconds = 0,
  kmh = 0,
  peakKmh = 0,
  accel = 0,
  boostStateLabel = '抓地',
  progressM = 0,
  nitroCount = 0,
  wallHits = 0,
  totalDecisions = 0,
  avgInferenceMs = null,
} = {}) {
  if (finished) {
    const leftParts = [];
    if (totalDecisions > 0) leftParts.push(`累计 ${Math.round(totalDecisions).toLocaleString('en-US')} 拍`);
    if (Number.isFinite(avgInferenceMs) && avgInferenceMs >= 0) {
      leftParts.push(`平均推理 ${avgInferenceMs.toFixed(2)}ms`);
    } else {
      leftParts.push(`极速 ${Math.round(peakKmh)} km/h · ${Math.max(0, Math.round(nitroCount))} 氮气`);
    }
    return {
      left: leftParts.join(' · '),
      right: formatBroadcastClock(finishSeconds > 0 ? finishSeconds : elapsed),
      rightTone: 'emerald',
    };
  }
  if (partial) {
    return {
      left: `实测 极速 ${Math.round(peakKmh)} km/h · ${Math.max(0, Math.round(wallHits))} 撞击`,
      right: `进度 ${Math.max(0, Math.round(progressM))}m`,
      rightTone: 'amber',
    };
  }

  const realProbText = aiTelemetry?.probs ? formatRealProbs(aiTelemetry.probs) : null;
  const hasRealValue = Number.isFinite(aiTelemetry?.value);
  const signedAccel = `${accel >= 0 ? '+' : ''}${(Number(accel) || 0).toFixed(1)}`;
  const stateTag = boostStateLabel && boostStateLabel !== '无' ? boostStateLabel : '抓地';
  const left = realProbText ?? `实测 ${Math.round(Math.max(0, kmh))} km/h · ${signedAccel} · ${stateTag}`;
  const right = hasRealValue
    ? `V(s) ${aiTelemetry.value >= 0 ? '+' : ''}${Math.round(aiTelemetry.value)}`
    : `进度 ${Math.max(0, Math.round(progressM))}m`;
  const rightTone = hasRealValue ? (aiTelemetry.value >= 0 ? 'emerald' : 'rose') : 'emerald';
  return { left, right, rightTone };
}

/**
 * Scan one racer's frames once to compute real lap splits, max distance, peak speed,
 * and optional real average inference latency. Never invents data.
 */
export function computeSlotStats(race, slot, keyTrack = null) {
  const tickMs = Number(race?.metadata?.tickMs) || 16;
  const ticks = Math.max(0, Number(race?.metadata?.ticks) || 0);
  const laps = Math.max(1, Number(race?.metadata?.laps) || 1);
  const repeat = keyTrack?.repeat || race?.inputs?.slots?.[slot]?.repeat || 1;
  const stepMs = tickMs * repeat;
  const hz = Number((1000 / Math.max(1, stepMs)).toFixed(1));
  const standing = race?.standings?.find(row => row.slot === slot);
  const finishMs = Number.isFinite(standing?.raceMs) ? standing.raceMs : null;
  const finishSeconds = finishMs !== null ? finishMs / 1000 : null;
  const decisionTicks = finishMs !== null ? Math.round(finishMs / tickMs) : ticks;
  const totalDecisions = repeat > 1 ? Math.floor(decisionTicks / repeat) : decisionTicks;

  let maxDistance = 0;
  let peakKmh = 0;
  let kmhSum = 0;
  let kmhCount = 0;
  let prevLap = 1;
  let lapStartSec = 0;
  const lapSplits = [];
  let inferenceSum = 0;
  let inferenceCount = 0;

  const frames = race?.frames ?? [];
  for (let i = 0; i < frames.length; i++) {
    const frame = frames[i];
    const row = frame.cars?.[slot];
    if (!row) continue;
    const sec = (Number(frame.tick) || 0) * tickMs / 1000;
    const dist = Number(row[S.distance]) || 0;
    const kmh = Number(row[S.kmh]) || 0;
    const lap = Math.max(1, Math.round(Number(row[S.lap]) || 1));
    if (dist > maxDistance) maxDistance = dist;
    if (kmh > peakKmh) peakKmh = kmh;
    if (sec > 0 && (finishSeconds === null || sec <= finishSeconds + 1e-6)) {
      kmhSum += Math.max(0, kmh);
      kmhCount++;
    }
    if (lap > prevLap && lap <= laps) {
      lapSplits.push(Math.max(0, sec - lapStartSec));
      lapStartSec = sec;
      prevLap = lap;
    }
    const telemetry = extractAiTelemetry(race, slot, i);
    if (telemetry && Number.isFinite(telemetry.inferenceMs)) {
      inferenceSum += telemetry.inferenceMs;
      inferenceCount += 1;
    }
  }

  if (finishSeconds !== null && lapSplits.length < laps && finishSeconds >= lapStartSec) {
    lapSplits.push(Math.max(0, finishSeconds - lapStartSec));
  }

  const recordedLapTimes = race?.metadata?.replay?.lapTimes;
  const exactLapSplits = slot === 0 && Array.isArray(recordedLapTimes) && recordedLapTimes.length > 0
    && recordedLapTimes.every(ms => Number.isFinite(ms) && ms > 0)
    ? recordedLapTimes.map(ms => ms / 1000)
    : lapSplits;

  const avgKmh = kmhCount > 0 ? kmhSum / kmhCount : 0;

  return {
    tickMs,
    repeat,
    stepMs,
    hz,
    laps,
    finishMs,
    finishSeconds,
    totalDecisions,
    maxDistance,
    peakKmh,
    avgKmh,
    lapSplits: exactLapSplits,
    avgInferenceMs: inferenceCount > 0 ? inferenceSum / inferenceCount : null,
  };
}

/**
 * Build post-finish summary panel data (fades in smoothly 0.5s after crossing the finish line).
 * Returns null while racing or for unfinished replays.
 */
export function buildFinishSummary(stats, {
  elapsed = 0,
  finished = false,
  wallHits = 0,
  nitroCount = 0,
  pressCount = 0,
  trackName = '',
  kartName = '',
  techniqueSummary = null,
} = {}) {
  if (!finished || !stats) return null;
  const finishSec = Number.isFinite(stats.finishSeconds) && stats.finishSeconds > 0
    ? stats.finishSeconds
    : null;
  if (finishSec === null) return null;
  const sinceFinish = (Number(elapsed) || 0) - finishSec;
  if (sinceFinish < 0.5) return null;
  const rawAlpha = Math.max(0, Math.min(1, (sinceFinish - 0.5) / 0.45));
  const alpha = Math.round(rawAlpha * 20) / 20;
  if (alpha <= 0) return null;

  const hits = Math.max(0, Math.round(Number(wallHits) || 0));
  const nitros = Math.max(0, Math.round(Number(nitroCount) || 0));
  const presses = Math.max(0, Math.round(Number(pressCount) || 0));
  const peak = Number(stats.peakKmh) || 0;
  const avg = Number(stats.avgKmh) || 0;
  const splits = Array.isArray(stats.lapSplits) ? stats.lapSplits : [];
  const splitsText = splits.length > 0
    ? splits.map((sec, idx) => `L${idx + 1} ${Number(sec).toFixed(3)}s`).join('  |  ')
    : '';
  const badgeText = hits === 0
    ? '0 撞击 · 实机物理验证'
    : `${hits} 撞击 · 实机物理验证`;
  const metricsParts = [
    `极速 ${peak.toFixed(1)} km/h`,
    avg > 0 ? `均速 ${avg.toFixed(1)} km/h` : '',
    `氮气 ${nitros} 次`,
    presses > 0 ? `累计按键 ${presses}` : '',
    `撞墙 ${hits} 次`,
  ].filter(Boolean);
  const techniquesLine = typeof techniqueSummary?.summaryLine === 'string'
    ? techniqueSummary.summaryLine
    : '';

  return {
    visible: true,
    alpha,
    timeText: formatBroadcastClock(finishSec),
    badgeText,
    splitsText,
    metricsLine: metricsParts.join(' · '),
    techniquesLine,
    subtitle: [trackName, kartName].filter(Boolean).join(' · '),
  };
}

/**
 * Build an ordered list of WebCodecs VideoEncoderConfig candidates (Annex-B H.264)
 * for the target resolution/fps, preferring GPU hardware acceleration first and
 * falling back to software/no-preference cleanly.
 */
export function selectWebCodecsConfigs({ width = 1920, height = 1080, fps = 60, bitrate = 18_000_000 } = {}) {
  const safeW = Math.max(2, Math.round(Number(width) || 1920) & ~1);
  const safeH = Math.max(2, Math.round(Number(height) || 1080) & ~1);
  const safeFps = Math.max(1, Math.round(Number(fps) || 60));
  const safeBitrate = Math.max(1_000_000, Math.round(Number(bitrate) || 18_000_000));
  const highLoad = safeW * safeH * safeFps > 1920 * 1080 * 60;
  const codecs = highLoad
    ? ['avc1.640033', 'avc1.64002a', 'avc1.4d0033', 'avc1.4d002a']
    : ['avc1.64002a', 'avc1.640033', 'avc1.4d002a', 'avc1.42002a'];

  const configs = [];
  for (const hardwareAcceleration of ['prefer-hardware', 'no-preference']) {
    for (const codec of codecs) {
      configs.push({
        codec,
        width: safeW,
        height: safeH,
        framerate: safeFps,
        bitrate: safeBitrate,
        latencyMode: 'realtime',
        avc: { format: 'annexb' },
        hardwareAcceleration,
      });
    }
  }
  return configs;
}

/** Encode planar Float32 audio channels into a standard 16-bit PCM RIFF/WAVE Uint8Array. */
export function encodeWavPcm16(channels, sampleRate = 48000) {
  const numChannels = Math.max(1, channels.length);
  const numFrames = channels[0]?.length ?? 0;
  const bytesPerSample = 2;
  const blockAlign = numChannels * bytesPerSample;
  const dataBytes = numFrames * blockAlign;
  const buffer = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buffer);

  const writeStr = (offset, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
  };

  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + dataBytes, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * blockAlign, true);
  view.setUint16(32, blockAlign, true);
  view.setUint16(34, 16, true);
  writeStr(36, 'data');
  view.setUint32(40, dataBytes, true);

  let offset = 44;
  for (let i = 0; i < numFrames; i++) {
    for (let ch = 0; ch < numChannels; ch++) {
      const sample = Math.max(-1, Math.min(1, channels[ch][i] || 0));
      view.setInt16(offset, sample < 0 ? Math.round(sample * 32768) : Math.round(sample * 32767), true);
      offset += 2;
    }
  }
  return new Uint8Array(buffer);
}

/**
 * Run an async loader with up to `maxRetries` exponential-backoff retries.
 * Returns `{ ok: true, value, error: null, attempts }` or `{ ok: false, value: null, error, attempts }`.
 */
export async function retryWithBackoff(fn, {
  maxRetries = 3,
  baseDelayMs = 250,
  sleep = ms => new Promise(resolve => setTimeout(resolve, ms)),
} = {}) {
  const safeRetries = Math.max(0, Math.trunc(Number(maxRetries) || 0));
  const safeBase = Math.max(1, Number(baseDelayMs) || 250);
  let lastError = null;
  for (let attempt = 1; attempt <= safeRetries + 1; attempt++) {
    try {
      const value = await fn(attempt);
      return { ok: true, value, error: null, attempts: attempt };
    } catch (err) {
      lastError = err instanceof Error ? (err.message || String(err)) : String(err);
      if (attempt <= safeRetries) {
        await sleep(safeBase * (2 ** (attempt - 1)));
      }
    }
  }
  return { ok: false, value: null, error: lastError ?? 'unknown error', attempts: safeRetries + 1 };
}

/** Shared rolling time window for the dual-track mechanism & key piano-roll timeline. */
export const TIMELINE_WINDOW = Object.freeze({
  pastSec: 1.2,
  futureSec: 2.0,
  spanSec: 3.2,
  nowRatio: 1.2 / 3.2,
});

/** Five zero-redundancy mechanism lanes (top track of bottom-right dual timeline). */
export const TIMELINE_MECHANIC_LANES = Object.freeze([
  Object.freeze({ key: 'drift', label: '漂移', color: '#38bdf8' }),
  Object.freeze({ key: 'quickPull', label: '快拉', color: '#22d3ee' }),
  Object.freeze({ key: 'mini', label: '小喷', color: '#f59e0b', opportunityKey: 'miniOpportunity', opportunityColor: '#fbbf24' }),
  Object.freeze({
    key: 'boost',
    label: '氮气',
    color: '#fb923c',
    opportunityKey: 'dualReady',
    opportunityColor: '#c084fc',
    secondaryKey: 'dual',
    secondaryColor: '#a855f7',
  }),
  Object.freeze({ key: 'exceed', label: '超越', color: '#fb7185' }),
]);

/** Six compact key piano-roll lanes (bottom track, color-matched to the keycap matrix). */
export const TIMELINE_KEY_LANES = Object.freeze([
  Object.freeze({ key: 'up', label: '↑', color: '#4ade80' }),
  Object.freeze({ key: 'left', label: '←', color: '#38bdf8' }),
  Object.freeze({ key: 'right', label: '→', color: '#818cf8' }),
  Object.freeze({ key: 'drift', label: 'Shift', color: '#a855f7' }),
  Object.freeze({ key: 'boost', label: 'Ctrl', color: '#fb923c' }),
  Object.freeze({ key: 'exceed', label: 'Space', color: '#fb7185' }),
]);

/**
 * O(log N + K) slice of sorted disjoint `{ start, end }` intervals overlapping `[winStart, winEnd]`.
 */
export function sliceTimelineWindow(segments, winStart, winEnd) {
  if (!Array.isArray(segments) || segments.length === 0 || !(winEnd > winStart)) return [];
  let low = 0;
  let high = segments.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (segments[mid].end <= winStart) low = mid + 1;
    else high = mid;
  }
  const out = [];
  for (let i = low; i < segments.length; i++) {
    const seg = segments[i];
    if (seg.start >= winEnd) break;
    out.push(seg);
  }
  return out;
}

/**
 * O(log N + K) slice of sorted `{ time, kind }` events falling inside `[winStart, winEnd]`.
 */
export function sliceTimelineEvents(events, winStart, winEnd) {
  if (!Array.isArray(events) || events.length === 0 || !(winEnd > winStart)) return [];
  let low = 0;
  let high = events.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (events[mid].time < winStart) low = mid + 1;
    else high = mid;
  }
  const out = [];
  for (let i = low; i < events.length; i++) {
    const ev = events[i];
    if (ev.time > winEnd) break;
    out.push(ev);
  }
  return out;
}

/**
 * Calm, zero-flicker live key combo readout for the bottom-left keycap card footer.
 */
export function formatKeyComboBadge(mask, {
  elapsed = 0,
  finished = false,
  partial = false,
  miniKey = false,
} = {}) {
  if (finished) return '冲线完赛';
  if (partial) return '回放结束';
  if (elapsed < 0) return '待命';
  const m = Number(mask) || 0;
  const parts = [];
  if (m & KEY_BITS.drift) parts.push('Shift');
  if (m & KEY_BITS.boost) parts.push('Ctrl');
  if (m & KEY_BITS.exceed) parts.push('Space');
  if ((m & KEY_BITS.up) || miniKey) parts.push(miniKey ? '↑·小喷' : '↑');
  if (m & KEY_BITS.down) parts.push('↓');
  const hasLeft = (m & KEY_BITS.left) !== 0;
  const hasRight = (m & KEY_BITS.right) !== 0;
  if (hasLeft && hasRight) parts.push('←→');
  else if (hasLeft) parts.push('←');
  else if (hasRight) parts.push('→');
  return parts.length > 0 ? parts.join(' + ') : '滑行';
}

const PULSE_COOLDOWN_CACHE = new WeakMap();

function cooledPulseStarts(keyTrack, key, cooldownSec) {
  const intervals = keyTrack?.lanes?.[key];
  if (!Array.isArray(intervals) || intervals.length === 0) return [];
  if (!(cooldownSec > 0)) return intervals.map(seg => seg.start);
  let perTrack = PULSE_COOLDOWN_CACHE.get(keyTrack);
  if (!perTrack) {
    perTrack = new Map();
    PULSE_COOLDOWN_CACHE.set(keyTrack, perTrack);
  }
  const cacheKey = `${key}:${cooldownSec.toFixed(4)}`;
  let starts = perTrack.get(cacheKey);
  if (!starts) {
    starts = [];
    let lastAccepted = -Infinity;
    for (let i = 0; i < intervals.length; i++) {
      const t = intervals[i].start;
      if (t - lastAccepted >= cooldownSec - EDGE_EPSILON) {
        starts.push(t);
        lastAccepted = t;
      }
    }
    perTrack.set(cacheKey, starts);
  }
  return starts;
}

function countNumbersAtOrBefore(sortedNums, limit) {
  let low = 0;
  let high = sortedNums.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (sortedNums[mid] <= limit) low = mid + 1;
    else high = mid;
  }
  return low;
}

/**
 * O(log N) deterministic keycap phosphor-afterglow visual level in `[0, 1]`:
 *   - Held at `elapsed`            -> `1.0` (0ms instant attack)
 *   - Released `dt` in `(0, decay]` -> `Math.pow(1 - dt / decay, 1.6)` (smooth decay)
 *   - Otherwise                    -> `0.0`
 */
export function intervalVisualLevelAt(intervals, elapsed, decaySec = 0.12) {
  if (!Array.isArray(intervals) || intervals.length === 0 || !Number.isFinite(elapsed) || elapsed < 0) return 0;
  const count = countAtOrBefore(intervals, elapsed + EDGE_EPSILON, 'start');
  if (count <= 0) return 0;
  const seg = intervals[count - 1];
  if (elapsed <= seg.end + EDGE_EPSILON) return 1.0;
  const dt = elapsed - seg.end;
  const decay = Math.max(0.01, Number(decaySec) || 0.12);
  if (dt > 0 && dt < decay) {
    return Math.pow(1 - dt / decay, 1.6);
  }
  return 0;
}

/**
 * O(log N) deterministic keycap visual illumination level in `[0, 1]` with instant attack
 * and smooth 120ms phosphor afterglow release decay (eliminates 0/1 hard strobing at 60fps).
 */
export function keyVisualLevelAt(keyTrack, key, elapsed, decaySec = 0.12) {
  if (!keyTrack?.available || !Number.isFinite(elapsed) || elapsed < 0) return 0;
  return intervalVisualLevelAt(keyTrack.lanes?.[key], elapsed, decaySec);
}

/** Compute `keyVisualLevelAt` for all 7 keys in O(log N). */
export function keyVisualLevelsAt(keyTrack, elapsed, decaySec = 0.12) {
  const out = {};
  for (const key of INPUT_KEYS) {
    out[key] = keyVisualLevelAt(keyTrack, key, elapsed, decaySec);
  }
  return out;
}

/**
 * Smooth `[0, 1]` gold-highlight intensity for the `↑` keycap during Super Start (`超起!`),
 * Link Boost (`LINK!`), or plain Mini Boost (`小喷!`), with ~100ms gentle fade-out.
 */
export function upGoldStateAt(mechanicTrack, techniqueTrack, elapsed, finished = false, decaySec = 0.10) {
  if (finished || !Number.isFinite(elapsed) || elapsed < 0) {
    return { level: 0, mode: null };
  }
  const superLv = intervalVisualLevelAt(techniqueTrack?.lanes?.superStart, elapsed, decaySec);
  const linkLv = intervalVisualLevelAt(techniqueTrack?.lanes?.linkBoost, elapsed, decaySec);
  const miniLv = intervalVisualLevelAt(mechanicTrack?.lanes?.mini, elapsed, decaySec);
  if (superLv >= linkLv && superLv >= miniLv && superLv > 0) {
    return { level: superLv, mode: 'superStart' };
  }
  if (linkLv > 0 && linkLv >= miniLv - 1e-6) {
    return { level: Math.max(linkLv, miniLv), mode: 'linkBoost' };
  }
  if (miniLv > 0) {
    return { level: miniLv, mode: 'mini' };
  }
  return { level: 0, mode: null };
}

/**
 * O(log N) seconds elapsed since the most recent key-down rising edge for `key` at `elapsed`.
 * Returns `Infinity` if no press has occurred at or before `elapsed`.
 */
export function sinceLastPressAt(keyTrack, key, elapsed) {
  if (!keyTrack?.available || !(elapsed >= 0)) return Infinity;
  const intervals = keyTrack.lanes?.[key];
  if (!Array.isArray(intervals) || intervals.length === 0) return Infinity;
  const count = countAtOrBefore(intervals, elapsed + EDGE_EPSILON, 'start');
  if (count <= 0) return Infinity;
  return Math.max(0, elapsed - intervals[count - 1].start);
}

/**
 * Compute normalized 0..1 rising-edge pulse intensities (`1.0` at press instant -> `0.0` after `pulseWindowSec`)
 * for all 7 keys in O(log N), with per-key `cooldownSec` (default 220ms) to suppress rapid-tap strobing.
 */
export function pressPulsesAt(keyTrack, elapsed, pulseWindowSec = 0.14, cooldownSec = 0.22) {
  const win = Math.max(0.01, Number(pulseWindowSec) || 0.14);
  const cool = Math.max(0, Number(cooldownSec) || 0);
  const out = {};
  if (!keyTrack?.available || !Number.isFinite(elapsed) || elapsed < 0) {
    for (const key of INPUT_KEYS) out[key] = 0;
    return out;
  }
  for (const key of INPUT_KEYS) {
    const starts = cooledPulseStarts(keyTrack, key, cool);
    if (starts.length === 0) {
      out[key] = 0;
      continue;
    }
    const count = countNumbersAtOrBefore(starts, elapsed + EDGE_EPSILON);
    if (count <= 0) {
      out[key] = 0;
      continue;
    }
    const dt = Math.max(0, elapsed - starts[count - 1]);
    out[key] = dt <= win ? Math.max(0, Math.min(1, 1 - dt / win)) : 0;
  }
  return out;
}

/**
 * O(log N) real-time Keys Per Second (KPS) over the trailing `(elapsed - windowSec, elapsed]` window.
 */
export function kpsAt(keyTrack, elapsed, windowSec = 1.8) {
  if (!keyTrack?.available || !(elapsed > 0)) return 0;
  const win = Math.max(0.1, Number(windowSec) || 1.8);
  const effectiveWin = Math.min(win, Math.max(0.25, elapsed));
  const fromSec = Math.max(0, elapsed - win);
  const nowCount = pressCountAt(keyTrack, elapsed);
  const prevCount = fromSec > 0 ? pressCountAt(keyTrack, fromSec) : 0;
  return Math.max(0, (nowCount - prevCount) / effectiveWin);
}

/**
 * Quantized KPS readout updated on discrete `stepSec` (default 0.20s) boundaries so the
 * displayed number stays calm and legible without per-frame numeric jitter.
 */
export function quantizedKpsAt(keyTrack, elapsed, stepSec = 0.20, windowSec = 1.8) {
  if (!keyTrack?.available || !Number.isFinite(elapsed) || elapsed <= 0) return 0;
  const step = Math.max(0.05, Number(stepSec) || 0.20);
  const qT = Math.floor(elapsed / step) * step;
  if (qT <= 0) return 0;
  return kpsAt(keyTrack, qT, windowSec);
}

/**
 * O(B log N) mini live KPS activity histogram across `bins` equal slices covering `[elapsed - windowSec, elapsed]`.
 * Each bin returns a normalized 0..1 activity intensity (oldest at index 0, newest at index `bins - 1`).
 */
export function kpsHistogramAt(keyTrack, elapsed, bins = 12, windowSec = 2.0) {
  const count = Math.max(1, Math.trunc(Number(bins) || 12));
  const bars = new Array(count).fill(0);
  if (!keyTrack?.available || !(elapsed > 0)) return bars;
  const win = Math.max(0.2, Number(windowSec) || 2.0);
  const step = win / count;
  const start = elapsed - win;
  let prev = start >= 0 ? pressCountAt(keyTrack, start) : 0;
  for (let i = 0; i < count; i++) {
    const edgeT = start + (i + 1) * step;
    const cur = edgeT >= 0 ? pressCountAt(keyTrack, edgeT) : 0;
    const delta = Math.max(0, cur - prev);
    prev = cur;
    bars[i] = Math.min(1, delta / 3);
  }
  return bars;
}

/**
 * Strictly causal, C^1-continuous Alpha-kernel KPS telemetry waveform over `[elapsed - windowSec, elapsed]`.
 * Uses `g(u) = (u / tau^2) * exp(-u / tau)` (`u = t - pressT > 0`, integral = 1.0 == exact instantaneous KPS),
 * so `g(0) = 0` eliminates right-edge pops and zero bin quantization eliminates frame-to-frame bar flicker.
 * Returns `samples` normalized values in `[0, 1]` ordered oldest (index 0) to newest (index `samples - 1`).
 */
export function kpsCurveAt(keyTrack, elapsed, {
  samples = 36,
  windowSec = 2.5,
  tauSec = 0.14,
  maxKps = 16,
  finished = false,
} = {}) {
  const count = Math.max(2, Math.trunc(Number(samples) || 36));
  const curve = new Array(count).fill(0);
  if (finished || !keyTrack?.available || !Number.isFinite(elapsed) || elapsed <= 0) {
    return curve;
  }
  const win = Math.max(0.2, Number(windowSec) || 2.5);
  const tau = Math.max(0.02, Number(tauSec) || 0.14);
  const scaleMax = Math.max(1, Number(maxKps) || 16);
  const support = 6 * tau;
  const minPressT = elapsed - win - support;
  const maxPressT = elapsed + EDGE_EPSILON;

  const presses = [];
  if (keyTrack.lanes && typeof keyTrack.lanes === 'object') {
    for (const key of INPUT_KEYS) {
      const intervals = keyTrack.lanes[key];
      if (!Array.isArray(intervals) || intervals.length === 0) continue;
      // Binary search first interval with start >= minPressT
      let low = 0;
      let high = intervals.length;
      while (low < high) {
        const mid = (low + high) >> 1;
        if (intervals[mid].start < minPressT) low = mid + 1;
        else high = mid;
      }
      for (let j = low; j < intervals.length; j++) {
        const t = intervals[j].start;
        if (t > maxPressT) break;
        presses.push(t);
      }
    }
  }
  if (presses.length === 0) return curve;

  const invTau = 1 / tau;
  const invTau2 = invTau * invTau;
  const maxU = support + tau;
  const step = win / (count - 1);
  const tStart = elapsed - win;

  for (let i = 0; i < count; i++) {
    const ti = tStart + i * step;
    if (ti <= 0) {
      curve[i] = 0;
      continue;
    }
    let kpsVal = 0;
    for (let j = 0; j < presses.length; j++) {
      const u = ti - presses[j];
      if (u > 0 && u < maxU) {
        kpsVal += (u * invTau2) * Math.exp(-u * invTau);
      }
    }
    curve[i] = clamp(kpsVal / scaleMax, 0, 1);
  }
  return curve;
}

const KEY_CHIP_META = Object.freeze({
  drift: Object.freeze({ label: 'Shift', color: '#c084fc', bg: 'rgba(168, 85, 247, 0.22)', border: 'rgba(192, 132, 252, 0.56)' }),
  boost: Object.freeze({ label: 'Ctrl', color: '#fdba74', bg: 'rgba(249, 115, 22, 0.22)', border: 'rgba(251, 146, 60, 0.56)' }),
  exceed: Object.freeze({ label: 'Space', color: '#fda4af', bg: 'rgba(244, 63, 94, 0.22)', border: 'rgba(251, 113, 133, 0.56)' }),
  up: Object.freeze({ label: '↑', color: '#86efac', bg: 'rgba(74, 222, 128, 0.20)', border: 'rgba(74, 222, 128, 0.52)' }),
  mini: Object.freeze({ label: '↑ 小喷', color: '#fef08a', bg: 'rgba(250, 204, 21, 0.24)', border: 'rgba(250, 204, 21, 0.64)' }),
  left: Object.freeze({ label: '←', color: '#7dd3fc', bg: 'rgba(56, 189, 248, 0.22)', border: 'rgba(56, 189, 248, 0.54)' }),
  down: Object.freeze({ label: '↓', color: '#7dd3fc', bg: 'rgba(56, 189, 248, 0.18)', border: 'rgba(56, 189, 248, 0.44)' }),
  right: Object.freeze({ label: '→', color: '#a5b4fc', bg: 'rgba(129, 140, 248, 0.24)', border: 'rgba(129, 140, 248, 0.56)' }),
  idle: Object.freeze({ label: '待命', color: '#94a3b8', bg: 'rgba(148, 163, 184, 0.12)', border: 'rgba(148, 163, 184, 0.26)' }),
  coast: Object.freeze({ label: '滑行', color: '#94a3b8', bg: 'rgba(148, 163, 184, 0.12)', border: 'rgba(148, 163, 184, 0.26)' }),
  finished: Object.freeze({ label: '冲线完赛', color: '#6ee7b7', bg: 'rgba(16, 185, 129, 0.20)', border: 'rgba(52, 211, 153, 0.52)' }),
  partial: Object.freeze({ label: '回放结束', color: '#fde68a', bg: 'rgba(251, 191, 36, 0.18)', border: 'rgba(251, 191, 36, 0.45)' }),
});

/**
 * Build color-coded micro-capsule chips representing the currently held keys.
 */
export function activeKeyChips(mask, {
  elapsed = 0,
  finished = false,
  partial = false,
  miniKey = false,
} = {}) {
  if (finished) return [{ key: 'finished', ...KEY_CHIP_META.finished }];
  if (partial) return [{ key: 'partial', ...KEY_CHIP_META.partial }];
  if (elapsed < 0) return [{ key: 'idle', ...KEY_CHIP_META.idle }];
  const m = Number(mask) || 0;
  const chips = [];
  if (m & KEY_BITS.drift) chips.push({ key: 'drift', ...KEY_CHIP_META.drift });
  if (m & KEY_BITS.boost) chips.push({ key: 'boost', ...KEY_CHIP_META.boost });
  if (m & KEY_BITS.exceed) chips.push({ key: 'exceed', ...KEY_CHIP_META.exceed });
  if (miniKey) chips.push({ key: 'mini', ...KEY_CHIP_META.mini });
  else if (m & KEY_BITS.up) chips.push({ key: 'up', ...KEY_CHIP_META.up });
  if (m & KEY_BITS.left) chips.push({ key: 'left', ...KEY_CHIP_META.left });
  if (m & KEY_BITS.down) chips.push({ key: 'down', ...KEY_CHIP_META.down });
  if (m & KEY_BITS.right) chips.push({ key: 'right', ...KEY_CHIP_META.right });
  return chips.length > 0 ? chips : [{ key: 'coast', ...KEY_CHIP_META.coast }];
}

function mergeIntervals(intervals, maxGapSec = 0) {
  if (!Array.isArray(intervals) || intervals.length === 0) return [];
  const sorted = intervals
    .filter(seg => seg && Number.isFinite(seg.start) && Number.isFinite(seg.end) && seg.end > seg.start)
    .sort((a, b) => a.start - b.start || a.end - b.end);
  if (sorted.length === 0) return [];
  const merged = [{ start: sorted[0].start, end: sorted[0].end }];
  for (let i = 1; i < sorted.length; i++) {
    const prev = merged[merged.length - 1];
    const cur = sorted[i];
    if (cur.start <= prev.end + maxGapSec + EDGE_EPSILON) {
      if (cur.end > prev.end) prev.end = cur.end;
    } else {
      merged.push({ start: cur.start, end: cur.end });
    }
  }
  return merged;
}

function intersectIntervals(aList, bList) {
  const out = [];
  let i = 0;
  let j = 0;
  while (i < aList.length && j < bList.length) {
    const a = aList[i];
    const b = bList[j];
    const start = Math.max(a.start, b.start);
    const end = Math.min(a.end, b.end);
    if (end > start + EDGE_EPSILON) out.push({ start, end });
    if (a.end < b.end) i++;
    else j++;
  }
  return out;
}

function hasIntervalAt(segments, time, padBefore = 0, padAfter = 0) {
  if (!Array.isArray(segments) || segments.length === 0 || !Number.isFinite(time)) return false;
  let low = 0;
  let high = segments.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (segments[mid].end + padAfter < time) low = mid + 1;
    else high = mid;
  }
  if (low >= segments.length) return false;
  return segments[low].start - padBefore <= time + EDGE_EPSILON;
}

/**
 * Signed horizontal chassis slip angle in degrees matching `motionOf(row).slipAngle`:
 *   `atan2(dot(v, right), |dot(v, forward)| + 1e-4) * 180 / Math.PI`
 * Verified KartSim sign law:
 *   - Right drift: `signedSlipDeg > 0`
 *   - Left drift:  `signedSlipDeg < 0`
 *   - `rawSteer > 0` steers LEFT (`←`), `rawSteer < 0` steers RIGHT (`→`)
 *   - Counter-steering to straighten the nose therefore satisfies `signedSlipDeg * rawSteer > 0`.
 */
export function signedSlipAngleDeg(row) {
  if (!row) return 0;
  const vx = Number(row[S.vx]) || 0;
  const vy = Number(row[S.vy]) || 0;
  const vz = Number(row[S.vz]) || 0;
  const fx = Number(row[S.forwardX]) || 0;
  const fy = Number(row[S.forwardY]) || 0;
  const fz = Number(row[S.forwardZ]) || 0;
  const rx = Number(row[S.rightX]) || 0;
  const ry = Number(row[S.rightY]) || 0;
  const rz = Number(row[S.rightZ]) || 0;
  const fwd = vx * fx + vy * fy + vz * fz;
  const lat = vx * rx + vy * ry + vz * rz;
  if (Math.hypot(fwd, lat) < 2) return 0;
  return Math.atan2(lat, Math.abs(fwd) + 1e-4) * (180 / Math.PI);
}

function rowSlipAngleDeg(row) {
  return Math.abs(signedSlipAngleDeg(row));
}

function frameIndexAtTime(frames, tickMs, seconds) {
  if (!Array.isArray(frames) || frames.length === 0) return -1;
  const targetTick = (seconds * 1000) / Math.max(1, tickMs);
  let low = 0;
  let high = frames.length - 1;
  while (low < high) {
    const mid = (low + high) >> 1;
    if ((Number(frames[mid].tick) || 0) < targetTick) low = mid + 1;
    else high = mid;
  }
  return low;
}

function nitroSlotCount(frame, slot) {
  const hud = frame?.nativeHud?.[slot];
  if (!Array.isArray(hud) || hud.length < 10) return null;
  const s0 = Number(hud[8]);
  const s1 = Number(hud[9]);
  return (s0 === 6 || s0 === 14 ? 1 : 0) + (s1 === 6 || s1 === 14 ? 1 : 0);
}

const TECHNIQUE_BADGE_DEFS = Object.freeze([
  Object.freeze({ id: 'superStart', label: '🚀 超级起步', shortLabel: '🚀 超起', feedLabel: '🚀 超级起步', color: '#fde047', bg: 'rgba(250, 204, 21, 0.22)', border: 'rgba(250, 204, 21, 0.62)' }),
  Object.freeze({ id: 'airLandingBoost', label: '🛫 飞跃落地喷', shortLabel: '🛫 落地喷', feedLabel: '🛫 飞跃落地喷', color: '#38bdf8', bg: 'rgba(14, 165, 233, 0.24)', border: 'rgba(125, 211, 252, 0.68)' }),
  Object.freeze({ id: 'exOverboost', label: '💥 超越叠喷', shortLabel: '💥 叠喷', feedLabel: '💥 超越叠喷', color: '#fde047', bg: 'rgba(244, 63, 94, 0.26)', border: 'rgba(253, 224, 71, 0.78)' }),
  Object.freeze({ id: 'brakeDrift', label: '🛑 停滞漂移', shortLabel: '🛑 停滞', feedLabel: '🛑 停滞漂移', color: '#fb7185', bg: 'rgba(244, 63, 94, 0.22)', border: 'rgba(253, 164, 175, 0.62)' }),
  Object.freeze({ id: 'quickPull', label: '⚡ 快拉双键', shortLabel: '⚡ 快拉', feedLabel: '⚡ 快拉', color: '#22d3ee', bg: 'rgba(34, 211, 238, 0.20)', border: 'rgba(34, 211, 238, 0.58)' }),
  Object.freeze({ id: 'doubleFlick', label: '🌪 双甩', shortLabel: '🌪 双甩', feedLabel: '🌪 双甩', color: '#f472b6', bg: 'rgba(244, 114, 182, 0.22)', border: 'rgba(249, 168, 212, 0.62)' }),
  Object.freeze({ id: 'driftCut', label: '✂️ 断位拉车', shortLabel: '✂️ 断位', feedLabel: '✂️ 断位拉车', color: '#a78bfa', bg: 'rgba(139, 92, 246, 0.22)', border: 'rgba(196, 181, 253, 0.62)' }),
  Object.freeze({ id: 'linkBoost', label: '⚡ Link 喷', shortLabel: '⚡ Link', feedLabel: '⚡ Link 喷', color: '#fde047', bg: 'rgba(250, 204, 21, 0.24)', border: 'rgba(254, 240, 138, 0.72)' }),
  Object.freeze({ id: 'exceed', label: '🚀 超越 EX', shortLabel: '🚀 EX', feedLabel: '🚀 超越 EX', color: '#fb7185', bg: 'rgba(251, 113, 133, 0.22)', border: 'rgba(251, 113, 133, 0.58)' }),
  Object.freeze({ id: 'chainMini', label: '✨ 单漂连喷', shortLabel: '✨ 连喷', feedLabel: '✨ 单漂连喷', color: '#fde047', bg: 'rgba(250, 204, 21, 0.22)', border: 'rgba(250, 204, 21, 0.60)' }),
  Object.freeze({ id: 'dualBoost', label: '🔥 瞬发双喷', shortLabel: '🔥 双喷', feedLabel: '🔥 瞬发双喷', color: '#c084fc', bg: 'rgba(168, 85, 247, 0.22)', border: 'rgba(192, 132, 252, 0.58)' }),
  Object.freeze({ id: 'goldenDrift', label: '✨ 黄金拖漂', shortLabel: '✨ 拖漂', feedLabel: '✨ 黄金拖漂', color: '#34d399', bg: 'rgba(16, 185, 129, 0.20)', border: 'rgba(52, 211, 153, 0.56)' }),
  Object.freeze({ id: 'seamlessNitro', label: '💨 无缝续氮', shortLabel: '💨 续氮', feedLabel: '💨 无缝续氮', color: '#fb923c', bg: 'rgba(249, 115, 22, 0.20)', border: 'rgba(251, 146, 60, 0.56)' }),
  Object.freeze({ id: 'tapDrift', label: '🎯 点漂微调', shortLabel: '🎯 点漂', feedLabel: '🎯 点漂微调', color: '#38bdf8', bg: 'rgba(56, 189, 248, 0.18)', border: 'rgba(125, 211, 252, 0.52)' }),
  Object.freeze({ id: 'wallRub', label: '🧱 轻蹭骗气', shortLabel: '🧱 轻蹭', feedLabel: '🧱 轻蹭骗气', color: '#38bdf8', bg: 'rgba(56, 189, 248, 0.20)', border: 'rgba(56, 189, 248, 0.56)' }),
]);

/**
 * Deterministic pre-pass recognizer for 9 advanced KartRider / KartSim techniques
 * built from 8ms key-edge intervals (`keyTrack`) and 48-col replay telemetry (`race`, `mechanicTrack`).
 */
export function buildTechniqueTrack(race, slot, keyTrack = null, mechanicTrack = null) {
  const frames = race?.frames ?? [];
  const tickMs = Number(race?.metadata?.tickMs) || 16;
  const driftLanes = mechanicTrack?.lanes?.drift ?? [];
  const miniLanes = mechanicTrack?.lanes?.mini ?? [];
  const dualLanes = mechanicTrack?.lanes?.dual ?? [];
  const exceedLanes = mechanicTrack?.lanes?.exceed ?? [];
  const mechEvents = mechanicTrack?.events ?? [];

  // 1. Strict Physics Quick Pull (`quickPull`):
  //    Must satisfy ALL 4 physics criteria simultaneously:
  //    (a) In drift or residual horizontal slip |signedSlipDeg| >= 15°;
  //    (b) True `left && right` overlap interval (original key held while opposite key pressed);
  //    (c) Engine-active counter-steer during overlap (`|rawSteer| > 0.05` && `signedSlipDeg * rawSteer > 0`);
  //    (d) Real physical slip convergence within 0.35s (`|signedSlipDeg|` drops >= 6° or exits drift cleanly).
  const rawQuickPull = [];
  if (keyTrack?.available && frames.length > 0) {
    const leftLanes = keyTrack.lanes?.left ?? [];
    const rightLanes = keyTrack.lanes?.right ?? [];
    const overlaps = intersectIntervals(leftLanes, rightLanes);
    for (const ov of overlaps) {
      const startIdx = Math.max(0, frameIndexAtTime(frames, tickMs, ov.start) - 1);
      let csStart = null;
      let csEnd = null;
      let peakAbsSlip = 0;

      // Scan frames covering the overlap [ov.start, ov.end] for engine-active counter-steer
      for (let idx = startIdx; idx < frames.length; idx++) {
        const t = Math.max(0, Number(frames[idx].tick) || 0) * tickMs / 1000;
        if (t < ov.start - 0.016) continue;
        if (t > ov.end + 0.016) break;
        const row = frames[idx].cars?.[slot];
        if (!row) continue;
        const sSlip = signedSlipAngleDeg(row);
        const absSlip = Math.abs(sSlip);
        const drifting = Number(row[S.drifting]) !== 0;
        const rs = Number(row[S.rawSteer]) || 0;
        // Verified sign law: counter-steer satisfies sSlip * rawSteer > 0
        if ((drifting || absSlip >= 15) && absSlip >= 15 && Math.abs(rs) > 0.05 && (sSlip * rs) > 0) {
          if (csStart === null) csStart = Math.max(ov.start, t);
          csEnd = Math.min(ov.end, t + tickMs / 1000);
          if (absSlip > peakAbsSlip) peakAbsSlip = absSlip;
        }
      }

      if (csStart === null || peakAbsSlip < 15) continue;

      // Verify real physical convergence within 0.35s after counter-steer starts
      let minAbsAfter = peakAbsSlip;
      let exitedDriftCleanly = false;
      const csStartIdx = Math.max(0, frameIndexAtTime(frames, tickMs, csStart));
      for (let idx = csStartIdx; idx < frames.length; idx++) {
        const t = Math.max(0, Number(frames[idx].tick) || 0) * tickMs / 1000;
        if (t < csStart) continue;
        if (t > csEnd + 0.35 + EDGE_EPSILON) break;
        const row = frames[idx].cars?.[slot];
        if (!row) continue;
        const absSlip = Math.abs(signedSlipAngleDeg(row));
        if (absSlip < minAbsAfter) minAbsAfter = absSlip;
        if (t >= csStart + 0.016 && Number(row[S.drifting]) === 0 && absSlip < 5) {
          exitedDriftCleanly = true;
        }
      }

      if ((peakAbsSlip - minAbsAfter) >= 6 || exitedDriftCleanly) {
        rawQuickPull.push({ start: csStart, end: Math.max(csEnd, csStart + 0.048) });
      }
    }
  }
  const quickPull = mergeIntervals(rawQuickPull, 0.15);

  // 2. Double Flick (`doubleFlick`):
  //    Two consecutive Shift rising edges 0.08s..0.55s apart in the SAME turn direction
  //    (LEFT = +1, RIGHT = -1, excluding opposite-direction S-turns), speed >= 100 km/h,
  //    2nd press during drift or <=0.15s after drift end, and peak |signedSlipDeg| >= 25°.
  const rawDoubleFlick = [];
  if (keyTrack?.available && frames.length > 0) {
    const shiftBursts = mergeIntervals(keyTrack.lanes?.drift ?? [], 0.04);
    const leftLanes = keyTrack.lanes?.left ?? [];
    const rightLanes = keyTrack.lanes?.right ?? [];
    // Consistent turn-side convention: LEFT = +1, RIGHT = -1
    const turnDirAt = t => {
      const idx = frameIndexAtTime(frames, tickMs, t);
      const row = idx >= 0 ? frames[idx]?.cars?.[slot] : null;
      if (row) {
        const sSlip = signedSlipAngleDeg(row);
        if (Math.abs(sSlip) >= 10) return sSlip < 0 ? 1 : -1;
        const rs = Number(row[S.rawSteer]) || 0;
        if (Math.abs(rs) > 0.1) return rs > 0 ? 1 : -1;
      }
      const heldL = hasIntervalAt(leftLanes, t, 0.02, 0.02);
      const heldR = hasIntervalAt(rightLanes, t, 0.02, 0.02);
      if (heldL && !heldR) return 1;
      if (heldR && !heldL) return -1;
      return 0;
    };

    for (let i = 1; i < shiftBursts.length; i++) {
      const s1 = shiftBursts[i - 1];
      const s2 = shiftBursts[i];
      const dt = s2.start - s1.start;
      if (dt < 0.08 - EDGE_EPSILON || dt > 0.55 + EDGE_EPSILON) continue;
      const idx2 = frameIndexAtTime(frames, tickMs, s2.start);
      const row2 = idx2 >= 0 ? frames[idx2]?.cars?.[slot] : null;
      if (!row2) continue;
      const kmh2 = Math.max(0, Number(row2[S.kmh]) || 0);
      if (kmh2 < 100) continue;
      const inDrift2 = Number(row2[S.drifting]) !== 0 || hasIntervalAt(driftLanes, s2.start, 0, 0.15);
      if (!inDrift2) continue;
      const dir1 = turnDirAt(s1.start);
      const dir2 = turnDirAt(s2.start);
      if (dir1 === 0 || dir2 === 0 || dir1 !== dir2) continue;

      let peakSlip = 0;
      const scanStart = Math.max(0, frameIndexAtTime(frames, tickMs, s1.start));
      for (let idx = scanStart; idx < frames.length; idx++) {
        const t = Math.max(0, Number(frames[idx].tick) || 0) * tickMs / 1000;
        if (t > s2.start + 0.35 + EDGE_EPSILON) break;
        const r = frames[idx].cars?.[slot];
        if (!r) continue;
        const absSlip = Math.abs(signedSlipAngleDeg(r));
        if (absSlip > peakSlip) peakSlip = absSlip;
      }
      if (peakSlip < 25) continue;

      rawDoubleFlick.push({
        start: s1.start,
        end: Math.max(s2.end, s1.start + 0.18),
      });
    }
  }
  const doubleFlick = mergeIntervals(rawDoubleFlick, 0.10);

  // 3. Golden Drag Drift: drifting == 1, kmh >= 180, horizontal slip in 50°–57°, duration >= 0.16s
  const rawGolden = [];
  let goldStart = null;
  let goldEnd = null;
  for (let i = 0; i < frames.length; i++) {
    const frame = frames[i];
    const row = frame.cars?.[slot];
    if (!row) continue;
    const t = Math.max(0, Number(frame.tick) || 0) * tickMs / 1000;
    const drifting = Number(row[S.drifting]) !== 0;
    const kmh = Math.max(0, Number(row[S.kmh]) || 0);
    const slipDeg = drifting ? rowSlipAngleDeg(row) : 0;
    const isGolden = drifting && kmh >= 180 && slipDeg >= 50 && slipDeg <= 57;
    if (isGolden) {
      if (goldStart === null) goldStart = t;
      goldEnd = t + tickMs / 1000;
    } else if (goldStart !== null) {
      rawGolden.push({ start: goldStart, end: goldEnd });
      goldStart = null;
      goldEnd = null;
    }
  }
  if (goldStart !== null) rawGolden.push({ start: goldStart, end: goldEnd });
  const goldenDrift = mergeIntervals(rawGolden, 0.06).filter(seg => (seg.end - seg.start) >= 0.16);

  // 4. Mini Boost & Chain Mini Boost:
  //    2+ consecutive mini boosts with gap <= 0.70s AND no intervening new drift ending between them.
  const hasNewDriftBetween = (prevMini, curMini) => driftLanes.some(
    d => d.end > prevMini.end - 0.02 && d.end <= curMini.start + 0.05 && d.start >= prevMini.start - 0.15,
  );
  const chainMiniRaw = [];
  let chainMiniClusters = 0;
  let inCluster = false;
  for (let i = 1; i < miniLanes.length; i++) {
    const prev = miniLanes[i - 1];
    const cur = miniLanes[i];
    if (cur.start - prev.end <= 0.70 + EDGE_EPSILON && !hasNewDriftBetween(prev, cur)) {
      if (!inCluster) {
        chainMiniClusters++;
        inCluster = true;
      }
      chainMiniRaw.push({ start: prev.start, end: prev.end }, { start: cur.start, end: cur.end });
    } else {
      inCluster = false;
    }
  }
  const chainMini = mergeIntervals(chainMiniRaw, 0.02);

  // 5. Dual Boost (reuse mechanicTrack.lanes.dual)
  const dualBoost = dualLanes.map(seg => ({ start: seg.start, end: seg.end }));

  // 5b. Link Boost (`linkBoost`): strictly zero-gap boosterState transition from Dual Boost (10)
  //     or Real Nitro (3|4) directly into Mini Boost (2) — excludes plain 0->2 mini boosts!
  const linkBoost = [];
  const linkBoostEvents = [];
  const frameStepSec = frames.length >= 2
    ? Math.max(tickMs / 1000, ((Number(frames[1].tick) || 0) - (Number(frames[0].tick) || 0)) * tickMs / 1000)
    : tickMs / 1000;
  let linkOpen = null;
  let prevFrameBs = 0;
  for (let i = 0; i < frames.length; i++) {
    const frame = frames[i];
    const row = frame.cars?.[slot];
    if (!row) continue;
    const t = Math.max(0, Number(frame.tick) || 0) * tickMs / 1000;
    const bs = Number(row[S.boosterState]) || 0;
    if (bs === 2) {
      if (prevFrameBs !== 2) {
        if (prevFrameBs === 10 || prevFrameBs === 3 || prevFrameBs === 4) {
          linkOpen = { start: t, end: t + frameStepSec, fromState: prevFrameBs };
          linkBoostEvents.push({ time: t, fromState: prevFrameBs });
        } else {
          linkOpen = null;
        }
      } else if (linkOpen) {
        linkOpen.end = t + frameStepSec;
      }
    } else if (linkOpen) {
      linkOpen.end = t;
      linkBoost.push(linkOpen);
      linkOpen = null;
    }
    prevFrameBs = bs;
  }
  if (linkOpen) linkBoost.push(linkOpen);

  // 6. Real Nitro (strictly boosterState === 3 || 4, excluding start boost 1 and speed pads 13/14/18)
  //    & Seamless Nitro Chaining:
  //    - Consecutive nitro cycles (bs === 3|4, seamlessly extended while bs === 10 dual boost continues
  //      the same bottle) with gap <= 0.15s to the next bs === 3|4 ignition, OR
  //    - `nativeHud` nitro slot count dropping while boosterState === 3|4 stays continuously active.
  const realNitroLanes = [];
  const realNitroEvents = [];
  const nitroCycles = [];
  const rawSeamlessTimes = [];
  let nitroOpenStart = null;
  let nitroLastT = null;
  let cycleOpen = null;
  let prevWasNitro = false;
  let prevSlotCount = null;

  for (let i = 0; i < frames.length; i++) {
    const frame = frames[i];
    const row = frame.cars?.[slot];
    if (!row) continue;
    const t = Math.max(0, Number(frame.tick) || 0) * tickMs / 1000;
    const bs = Number(row[S.boosterState]) || 0;
    const isRealNitro = bs === 3 || bs === 4;
    const curSlots = nitroSlotCount(frame, slot);

    if (isRealNitro) {
      if (!prevWasNitro) {
        nitroOpenStart = t;
        realNitroEvents.push({ time: t });
        if (cycleOpen && cycleOpen.hasDual) {
          // Direct bs=10 -> bs=3|4 seamless transition with 0ms gap
          cycleOpen.end = t;
          nitroCycles.push(cycleOpen);
          cycleOpen = { start: t, end: t + frameStepSec, hasDual: false };
        } else if (!cycleOpen) {
          cycleOpen = { start: t, end: t + frameStepSec, hasDual: false };
        }
      } else if (prevSlotCount !== null && curSlots !== null && curSlots < prevSlotCount) {
        // Real nitro bottle consumed mid-boost without dropping out of boosterState 3|4
        realNitroEvents.push({ time: t });
        rawSeamlessTimes.push(t);
      }
      nitroLastT = t + frameStepSec;
      if (cycleOpen) cycleOpen.end = t + frameStepSec;
    } else {
      if (prevWasNitro && nitroOpenStart !== null) {
        realNitroLanes.push({ start: nitroOpenStart, end: t });
        nitroOpenStart = null;
      }
      if (bs === 10 && cycleOpen) {
        cycleOpen.hasDual = true;
        cycleOpen.end = t + frameStepSec;
      } else if (cycleOpen) {
        cycleOpen.end = t;
        nitroCycles.push(cycleOpen);
        cycleOpen = null;
      }
    }

    prevWasNitro = isRealNitro;
    if (curSlots !== null) prevSlotCount = curSlots;
  }
  if (prevWasNitro && nitroOpenStart !== null) {
    realNitroLanes.push({ start: nitroOpenStart, end: Math.max(nitroOpenStart + frameStepSec, nitroLastT ?? nitroOpenStart + frameStepSec) });
  }
  if (cycleOpen) nitroCycles.push(cycleOpen);

  for (let i = 1; i < nitroCycles.length; i++) {
    const prev = nitroCycles[i - 1];
    const cur = nitroCycles[i];
    const gap = cur.start - prev.end;
    if (gap >= -EDGE_EPSILON && gap <= 0.15 + EDGE_EPSILON) {
      rawSeamlessTimes.push(cur.start);
    }
  }
  rawSeamlessTimes.sort((a, b) => a - b);
  const seamlessNitroEvents = [];
  for (const t of rawSeamlessTimes) {
    if (seamlessNitroEvents.length === 0 || t - seamlessNitroEvents[seamlessNitroEvents.length - 1].time > 0.30) {
      seamlessNitroEvents.push({ time: t });
    }
  }
  const seamlessNitro = seamlessNitroEvents.map(ev => ({ start: ev.time, end: ev.time + 0.35 }));

  // 7. Super Start: exact [start, end] span of boosterState === 1 in frames (never hardcoded 0..1.2s)
  let superStartStart = null;
  let superStartEnd = null;
  for (let i = 0; i < frames.length; i++) {
    const t = Math.max(0, Number(frames[i].tick) || 0) * tickMs / 1000;
    if (t > 2.5 && superStartStart === null) break;
    const isStart = Number(frames[i].cars?.[slot]?.[S.boosterState]) === 1;
    if (isStart) {
      if (superStartStart === null) superStartStart = t;
      superStartEnd = t + frameStepSec;
    } else if (superStartStart !== null) {
      superStartEnd = t;
      break;
    }
  }
  const superStart = [];
  if (superStartStart !== null && superStartEnd !== null && superStartEnd > superStartStart) {
    superStart.push({ start: superStartStart, end: superStartEnd });
  } else {
    const startEv = mechEvents.find(ev => ev.kind === 'start' && ev.time >= 0 && ev.time <= 1.5);
    if (startEv) {
      superStart.push({ start: startEv.time, end: startEv.time + 0.8 });
    }
  }

  // 8. Exceed Burst & EX Overboost (`exOverboost`: EX overlapping/adjacent <=0.12s to nitro 3|4 or dual 10 AND peak >=305 km/h)
  const overlapsAnyInterval = (seg, list, pad = 0) => list.some(
    other => other.start - pad <= seg.end + EDGE_EPSILON && other.end + pad >= seg.start - EDGE_EPSILON,
  );
  const nitroSlotGainInWindow = (startT, endT) => {
    if (frames.length === 0) return false;
    const i0 = Math.max(0, frameIndexAtTime(frames, tickMs, Math.max(0, startT - 0.04)));
    let prevSlots = null;
    for (let idx = i0; idx < frames.length; idx++) {
      const t = Math.max(0, Number(frames[idx].tick) || 0) * tickMs / 1000;
      if (t > endT + EDGE_EPSILON) break;
      const curSlots = nitroSlotCount(frames[idx], slot);
      if (curSlots === null) continue;
      if (prevSlots !== null && curSlots > prevSlots && t >= startT - EDGE_EPSILON) {
        return true;
      }
      prevSlots = curSlots;
    }
    return false;
  };

  const exceed = [];
  const exOverboost = [];
  for (const seg of exceedLanes) {
    let peakKmh = 0;
    const i0 = Math.max(0, frameIndexAtTime(frames, tickMs, seg.start));
    for (let idx = i0; idx < frames.length; idx++) {
      const t = Math.max(0, Number(frames[idx].tick) || 0) * tickMs / 1000;
      if (t > seg.end + EDGE_EPSILON) break;
      const kmh = Math.max(0, Number(frames[idx].cars?.[slot]?.[S.kmh]) || 0);
      if (kmh > peakKmh) peakKmh = kmh;
    }
    const nearBoost = overlapsAnyInterval(seg, realNitroLanes, 0.12) || overlapsAnyInterval(seg, dualBoost, 0.12);
    const isOverboost = nearBoost && peakKmh >= 305;
    exceed.push({ start: seg.start, end: seg.end, peakKmh: Math.round(peakKmh), overboost: isOverboost });
    if (isOverboost) {
      exOverboost.push({ start: seg.start, end: seg.end, peakKmh: Math.round(peakKmh) });
    }
  }

  // 9. Wall Rub: tight impact window maxKmh([t-0.04, t]) - minKmh([t, t+0.048]), strictly 0 < loss <= 5.0
  const wallRubEvents = [];
  const wallEvents = mechEvents.filter(ev => ev.kind === 'wall');
  for (const ev of wallEvents) {
    let maxBefore = -Infinity;
    let minAfter = Infinity;
    const scanFrom = Math.max(0, frameIndexAtTime(frames, tickMs, Math.max(0, ev.time - 0.06)));
    for (let idx = scanFrom; idx < frames.length; idx++) {
      const t = Math.max(0, Number(frames[idx].tick) || 0) * tickMs / 1000;
      if (t < ev.time - 0.04 - EDGE_EPSILON) continue;
      if (t > ev.time + 0.048 + EDGE_EPSILON) break;
      const kmh = Math.max(0, Number(frames[idx].cars?.[slot]?.[S.kmh]) || 0);
      if (t <= ev.time + EDGE_EPSILON && kmh > maxBefore) maxBefore = kmh;
      if (t >= ev.time - EDGE_EPSILON && kmh < minAfter) minAfter = kmh;
    }
    if (Number.isFinite(maxBefore) && Number.isFinite(minAfter)) {
      const lossKmh = maxBefore - minAfter;
      if (lossKmh > 0 && lossKmh <= 5.0) {
        wallRubEvents.push({ time: ev.time, lossKmh: Number(lossKmh.toFixed(1)) });
      }
    }
  }
  const wallRub = wallRubEvents.map(ev => ({ start: ev.time, end: ev.time + 0.35 }));

  // 10. Tap Drift (`tapDrift`): short real drift <= 0.22s, peak horizontal |slip| < 32°, kmh >= 100,
  //     strictly non-overlapping with goldenDrift / doubleFlick / quickPull.
  const tapDrift = [];
  for (const seg of driftLanes) {
    const dur = seg.end - seg.start;
    if (dur <= 0 || dur > 0.22 + EDGE_EPSILON) continue;
    if (overlapsAnyInterval(seg, goldenDrift, 0.02)
      || overlapsAnyInterval(seg, doubleFlick, 0.02)
      || overlapsAnyInterval(seg, quickPull, 0.02)) {
      continue;
    }
    let peakSlip = 0;
    let maxKmh = 0;
    const i0 = Math.max(0, frameIndexAtTime(frames, tickMs, seg.start));
    for (let idx = i0; idx < frames.length; idx++) {
      const t = Math.max(0, Number(frames[idx].tick) || 0) * tickMs / 1000;
      if (t > seg.end + EDGE_EPSILON) break;
      const r = frames[idx].cars?.[slot];
      if (!r) continue;
      const absSlip = Math.abs(signedSlipAngleDeg(r));
      const kmh = Math.max(0, Number(r[S.kmh]) || 0);
      if (absSlip > peakSlip) peakSlip = absSlip;
      if (kmh > maxKmh) maxKmh = kmh;
    }
    if (maxKmh >= 100 && peakSlip < 32) {
      const charged = nitroSlotGainInWindow(seg.start, seg.end + 0.15);
      tapDrift.push({ start: seg.start, end: seg.end, charged });
    }
  }

  // 11. Drift Cut (`driftCut`): short Shift tap (<=0.16s) during or <=0.10s before counter-steer
  //     (sSlip * rawSteer > 0) while drifting (|slip| >= 18°, kmh >= 110), non-overlapping with
  //     quickPull / doubleFlick, causing drift exit or >=15° slip drop within <=0.28s.
  const rawDriftCut = [];
  if (keyTrack?.available && frames.length > 0) {
    const shifts = keyTrack.lanes?.drift ?? [];
    for (const sh of shifts) {
      const shDur = sh.end - sh.start;
      if (shDur <= 0 || shDur > 0.16 + EDGE_EPSILON) continue;
      if (overlapsAnyInterval(sh, quickPull, 0.05) || overlapsAnyInterval(sh, doubleFlick, 0.05)) continue;

      const idx0 = Math.max(0, frameIndexAtTime(frames, tickMs, sh.start));
      const row0 = frames[idx0]?.cars?.[slot];
      if (!row0) continue;
      const kmh0 = Math.max(0, Number(row0[S.kmh]) || 0);
      const slip0 = signedSlipAngleDeg(row0);
      const absSlip0 = Math.abs(slip0);
      const drifting0 = Number(row0[S.drifting]) !== 0;
      if (kmh0 < 110 || (!drifting0 && absSlip0 < 18) || absSlip0 < 18) continue;

      // Require engine-active counter-steer (sSlip * rawSteer > 0) during [sh.start - 0.02, sh.start + 0.10]
      let hasCounterSteer = false;
      let minAbsAfter = absSlip0;
      let exitedDrift = false;
      const scanFrom = Math.max(0, frameIndexAtTime(frames, tickMs, Math.max(0, sh.start - 0.02)));
      for (let idx = scanFrom; idx < frames.length; idx++) {
        const t = Math.max(0, Number(frames[idx].tick) || 0) * tickMs / 1000;
        if (t > sh.start + 0.28 + EDGE_EPSILON) break;
        const r = frames[idx].cars?.[slot];
        if (!r) continue;
        const sSlip = signedSlipAngleDeg(r);
        const absSlip = Math.abs(sSlip);
        const rs = Number(r[S.rawSteer]) || 0;
        if (t >= sh.start - 0.02 - EDGE_EPSILON && t <= sh.start + 0.10 + EDGE_EPSILON) {
          if (Math.abs(rs) > 0.05 && (sSlip * rs) > 0) hasCounterSteer = true;
        }
        if (t >= sh.start + 0.016) {
          if (absSlip < minAbsAfter) minAbsAfter = absSlip;
          if (Number(r[S.drifting]) === 0) exitedDrift = true;
        }
      }
      if (!hasCounterSteer) continue;
      if (exitedDrift || (absSlip0 - minAbsAfter) >= 15) {
        const charged = nitroSlotGainInWindow(sh.start, sh.start + 0.30);
        rawDriftCut.push({ start: sh.start, end: Math.max(sh.end, sh.start + 0.16), charged });
      }
    }
  }
  const driftCut = [];
  for (const item of rawDriftCut) {
    const prev = driftCut[driftCut.length - 1];
    if (prev && item.start - prev.start <= 0.35 + EDGE_EPSILON) {
      prev.end = Math.max(prev.end, item.end);
      prev.charged = prev.charged || item.charged;
    } else {
      driftCut.push({ ...item });
    }
  }

  // 12. Brake Drift (`brakeDrift`): holding ↓ (>=0.032s) during real drift (drifting==1, |slip|>=15°, kmh>=80)
  const rawBrakeDrift = [];
  if (keyTrack?.available && frames.length > 0) {
    for (const dn of keyTrack.lanes?.down ?? []) {
      if (dn.end - dn.start < 0.032 - EDGE_EPSILON) continue;
      const i0 = Math.max(0, frameIndexAtTime(frames, tickMs, dn.start));
      let valid = false;
      for (let idx = i0; idx < frames.length; idx++) {
        const t = Math.max(0, Number(frames[idx].tick) || 0) * tickMs / 1000;
        if (t > dn.end + EDGE_EPSILON) break;
        const r = frames[idx].cars?.[slot];
        if (!r) continue;
        if (Number(r[S.drifting]) !== 0 && Math.abs(signedSlipAngleDeg(r)) >= 15 && (Number(r[S.kmh]) || 0) >= 80) {
          valid = true;
          break;
        }
      }
      if (valid) rawBrakeDrift.push({ start: dn.start, end: dn.end });
    }
  }
  const brakeDrift = mergeIntervals(rawBrakeDrift, 0.15);

  // 13. Air Landing Boost (`airLandingBoost`): continuous airborne >=0.25s (all 4 wheels off ground
  //     after having been grounded) followed by touchdown and a new boost trigger (2|3|4|10) within <=0.25s.
  const airLandingBoost = [];
  const airLandingEvents = [];
  const isRowGrounded = r => (
    (Number(r[S.wheel0]) || 0) > 1e-4
    || (Number(r[S.wheel1]) || 0) > 1e-4
    || (Number(r[S.wheel2]) || 0) > 1e-4
    || (Number(r[S.wheel3]) || 0) > 1e-4
  );
  let seenGrounded = false;
  let airStartT = null;
  for (let i = 0; i < frames.length; i++) {
    const r = frames[i].cars?.[slot];
    if (!r) continue;
    const t = Math.max(0, Number(frames[i].tick) || 0) * tickMs / 1000;
    const grounded = isRowGrounded(r);
    if (grounded) {
      if (seenGrounded && airStartT !== null) {
        const airDur = t - airStartT;
        if (airDur >= 0.25 - EDGE_EPSILON) {
          let prevBs = i > 0 ? (Number(frames[i - 1].cars?.[slot]?.[S.boosterState]) || 0) : 0;
          for (let j = i; j < frames.length; j++) {
            const tj = Math.max(0, Number(frames[j].tick) || 0) * tickMs / 1000;
            if (tj > t + 0.25 + EDGE_EPSILON) break;
            const bs = Number(frames[j].cars?.[slot]?.[S.boosterState]) || 0;
            if (bs !== prevBs && (bs === 2 || bs === 3 || bs === 4 || bs === 10)) {
              airLandingBoost.push({ start: tj, end: tj + 0.45, airSec: Number(airDur.toFixed(2)) });
              airLandingEvents.push({ time: tj, airSec: Number(airDur.toFixed(2)) });
              break;
            }
            prevBs = bs;
          }
        }
      }
      seenGrounded = true;
      airStartT = null;
    } else if (seenGrounded && airStartT === null) {
      airStartT = t;
    }
  }

  return {
    lanes: {
      quickPull,
      doubleFlick,
      goldenDrift,
      chainMini,
      linkBoost,
      dualBoost,
      realNitro: realNitroLanes,
      seamlessNitro,
      superStart,
      exceed,
      exOverboost,
      tapDrift,
      driftCut,
      brakeDrift,
      airLandingBoost,
      wallRub,
    },
    events: {
      linkBoost: linkBoostEvents,
      realNitro: realNitroEvents,
      seamlessNitro: seamlessNitroEvents,
      exOverboost: exOverboost.map(seg => ({ time: seg.start, peakKmh: seg.peakKmh })),
      airLandingBoost: airLandingEvents,
      wallRub: wallRubEvents,
    },
    counts: {
      quickPull: quickPull.length,
      doubleFlick: doubleFlick.length,
      goldenDrift: goldenDrift.length,
      miniBoost: miniLanes.length,
      plainMini: Math.max(0, miniLanes.length - linkBoost.length),
      linkBoost: linkBoost.length,
      chainMini: chainMiniClusters,
      dualBoost: dualBoost.length,
      realNitro: realNitroEvents.length,
      seamlessNitro: seamlessNitroEvents.length,
      superStart: superStart.length,
      exceed: exceed.length,
      exOverboost: exOverboost.length,
      tapDrift: tapDrift.length,
      driftCut: driftCut.length,
      brakeDrift: brakeDrift.length,
      airLandingBoost: airLandingBoost.length,
      wallRub: wallRubEvents.length,
    },
  };
}

/**
 * Deterministic O(log N) query for the highest-priority active advanced technique at `elapsed`
 * with a minimum `dwellSec` (default 0.45s) hold plus smooth fade-in / `fadeSec` fade-out `alpha`.
 */
export function activeTechniqueBadgeAt(techniqueTrack, elapsed, dwellSec = 0.45, fadeSec = 0.10) {
  if (!techniqueTrack?.lanes || !Number.isFinite(elapsed) || elapsed < 0) return null;
  const minDwell = Math.max(0, Number(dwellSec) || 0.45);
  const fade = Math.max(0, Number(fadeSec) || 0);
  let fadingFallback = null;

  const badgeWithSegMeta = (def, seg, alpha) => {
    let label = def.label;
    if (def.id === 'exOverboost' && Number.isFinite(seg?.peakKmh) && seg.peakKmh > 0) {
      label = `💥 超越叠喷 ${Math.round(seg.peakKmh)}`;
    } else if (def.id === 'tapDrift' && seg?.charged) {
      label = '🎯 点漂补气';
    } else if (def.id === 'driftCut' && seg?.charged) {
      label = '✂️ 断漂补气';
    }
    return { ...def, label, alpha };
  };

  for (const def of TECHNIQUE_BADGE_DEFS) {
    const segs = techniqueTrack.lanes[def.id];
    if (!Array.isArray(segs) || segs.length === 0) continue;
    let low = 0;
    let high = segs.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (segs[mid].start <= elapsed + EDGE_EPSILON) low = mid + 1;
      else high = mid;
    }
    if (low > 0) {
      const seg = segs[low - 1];
      const holdUntil = Math.max(seg.end, seg.start + minDwell);
      if (elapsed <= holdUntil + EDGE_EPSILON) {
        const dtIn = Math.max(0, elapsed - seg.start);
        const alpha = fade > 0 ? clamp(0.35 + 0.65 * (dtIn / Math.min(0.06, fade)), 0, 1) : 1;
        return badgeWithSegMeta(def, seg, alpha);
      }
      if (fade > 0 && !fadingFallback && elapsed <= holdUntil + fade + EDGE_EPSILON) {
        const dtOut = elapsed - holdUntil;
        const alpha = Math.pow(clamp(1 - dtOut / fade, 0, 1), 1.4);
        if (alpha > 0.02) {
          fadingFallback = badgeWithSegMeta(def, seg, alpha);
        }
      }
    }
  }
  return fadingFallback;
}

/**
 * Calm, fixed-position bottom-left status badge descriptor (eliminates jumping dynamic key chips).
 */
export function fixedStatusBadgeAt({
  techBadge = null,
  elapsed = 0,
  finished = false,
  partial = false,
  hz = 125,
} = {}) {
  const steady = {
    id: 'steady',
    label: `${Math.round(Number(hz) || 125)}Hz 稳态驾驶`,
    color: '#94a3b8',
    bg: 'rgba(148, 163, 184, 0.11)',
    border: 'rgba(148, 163, 184, 0.26)',
    alpha: 1,
    isTech: false,
  };
  if (finished) {
    return {
      id: 'finished',
      label: '🏁 冲线完赛',
      color: '#6ee7b7',
      bg: 'rgba(16, 185, 129, 0.20)',
      border: 'rgba(52, 211, 153, 0.50)',
      alpha: 1,
      isTech: false,
      steady,
    };
  }
  if (partial) {
    return {
      id: 'partial',
      label: '🏁 回放结束',
      color: '#fde68a',
      bg: 'rgba(251, 191, 36, 0.18)',
      border: 'rgba(251, 191, 36, 0.45)',
      alpha: 1,
      isTech: false,
      steady,
    };
  }
  if (!Number.isFinite(elapsed) || elapsed < 0) {
    return {
      id: 'ready',
      label: '⏱ 等待发车',
      color: '#94a3b8',
      bg: 'rgba(148, 163, 184, 0.12)',
      border: 'rgba(148, 163, 184, 0.28)',
      alpha: 1,
      isTech: false,
      steady,
    };
  }
  if (techBadge && (techBadge.alpha ?? 1) > 0.02) {
    return {
      id: techBadge.id,
      label: techBadge.label,
      color: techBadge.color,
      bg: techBadge.bg,
      border: techBadge.border,
      alpha: clamp(Number(techBadge.alpha ?? 1), 0, 1),
      isTech: true,
      steady,
    };
  }
  return { ...steady, steady };
}

/** Whether the ↑ keycap should flash radiant gold `超起!` for super-start launch. */
export function isSuperStartKeyActive(techniqueTrack, elapsed, finished = false) {
  if (finished || !Number.isFinite(elapsed) || elapsed < 0) return false;
  return hasIntervalAt(techniqueTrack?.lanes?.superStart, elapsed, 0, 0.04);
}

/**
 * Deterministic O(log N) smooth opacity in `[0, 1]` for the `← 快拉 →` connector bridge
 * (50ms smooth fade-in, steady 1.0 during quickPull, `fadeSec` smooth fade-out).
 */
export function quickPullAlphaAt(techniqueTrack, elapsed, fadeSec = 0.10, finished = false) {
  if (finished || !Number.isFinite(elapsed) || elapsed < 0) return 0;
  const segs = techniqueTrack?.lanes?.quickPull;
  if (!Array.isArray(segs) || segs.length === 0) return 0;
  const count = countAtOrBefore(segs, elapsed + EDGE_EPSILON, 'start');
  if (count <= 0) return 0;
  const seg = segs[count - 1];
  const fade = Math.max(0.01, Number(fadeSec) || 0.10);
  if (elapsed <= seg.end + EDGE_EPSILON) {
    const attack = Math.min(0.05, fade * 0.5);
    const dtIn = Math.max(0, elapsed - seg.start);
    return attack > 0 ? clamp(0.25 + 0.75 * (dtIn / attack), 0, 1) : 1;
  }
  const dtOut = elapsed - seg.end;
  if (dtOut > 0 && dtOut < fade) {
    return Math.pow(1 - dtOut / fade, 1.4);
  }
  return 0;
}

/** Whether Quick-Pull / Dual-LR bridge should light up between ← and → keycaps (strict physics only). */
export function isQuickPullActiveAt(techniqueTrack, _mask, elapsed, finished = false) {
  return quickPullAlphaAt(techniqueTrack, elapsed, 0.04, finished) > 0;
}

/** Summarize real full-race advanced technique counts (strictly non-zero items only). */
export function summarizeTechniques(techniqueTrack) {
  const c = techniqueTrack?.counts ?? {
    quickPull: 0, doubleFlick: 0, goldenDrift: 0, miniBoost: 0, plainMini: 0,
    linkBoost: 0, chainMini: 0, dualBoost: 0, seamlessNitro: 0, superStart: 0,
    exceed: 0, exOverboost: 0, tapDrift: 0, driftCut: 0, brakeDrift: 0,
    airLandingBoost: 0, wallRub: 0,
  };
  const miniDualTotal = (c.miniBoost || 0) + (c.dualBoost || 0);
  const parts = [];
  if (c.goldenDrift > 0) parts.push(`黄金拖漂 ${c.goldenDrift} 次`);
  if (c.quickPull > 0) parts.push(`快拉 ${c.quickPull} 次`);
  if (c.doubleFlick > 0) parts.push(`双甩 ${c.doubleFlick} 次`);
  if (c.driftCut > 0) parts.push(`断位 ${c.driftCut} 次`);
  if (c.tapDrift > 0) parts.push(`点漂 ${c.tapDrift} 次`);
  if (c.linkBoost > 0) {
    if (c.dualBoost > 0) parts.push(`双喷 ${c.dualBoost} 次`);
    parts.push(`Link 喷 ${c.linkBoost} 次`);
  } else if (c.dualBoost > 0 && c.miniBoost > 0) {
    parts.push(`小喷/双喷 ${c.miniBoost}/${c.dualBoost} 次`);
  } else if (miniDualTotal > 0) {
    parts.push(`${c.dualBoost > 0 ? '双喷' : '小喷'} ${miniDualTotal} 次`);
  }
  if (c.chainMini > 0) parts.push(`连喷 ${c.chainMini} 次`);
  if (c.seamlessNitro > 0) parts.push(`无缝续氮 ${c.seamlessNitro} 次`);
  if (c.exOverboost > 0 && c.exceed > c.exOverboost) {
    parts.push(`超越 EX ${c.exceed} 次(叠喷 ${c.exOverboost})`);
  } else if (c.exOverboost > 0) {
    parts.push(`超越叠喷 ${c.exOverboost} 次`);
  } else if (c.exceed > 0) {
    parts.push(`超越 EX ${c.exceed} 次`);
  }
  if (c.airLandingBoost > 0) parts.push(`落地喷 ${c.airLandingBoost} 次`);
  if (c.brakeDrift > 0) parts.push(`停滞漂移 ${c.brakeDrift} 次`);
  if (c.wallRub > 0) parts.push(`轻蹭骗气 ${c.wallRub} 次`);
  return {
    ...c,
    summaryLine: parts.join(' · '),
  };
}

const FEED_STEP_OPACITIES = Object.freeze([1.0, 0.62, 0.32]);

/**
 * Build a deterministic, time-sorted high-value combo technique notification feed from
 * `techniqueTrack` (excludes raw key presses and plain single mini-boosts).
 * Deduplicates same-type triggers within `dedupSec` (default 0.55s), upgrades `exceed`
 * overlapping nitro/dual >=305 km/h into `exOverboost` without duplication, and tracks
 * combo multipliers (`⚡ Link ×2 / ×3` <= 3.2s, `💨 续氮 ×2 / ×3` <= 4.5s).
 */
export function buildTechniqueFeed(techniqueTrack, race = null, slot = 0, dedupSec = 0.55) {
  if (!techniqueTrack?.lanes) return [];
  const frames = race?.frames ?? [];
  const tickMs = Number(race?.metadata?.tickMs) || 16;
  const dedup = Math.max(0, Number(dedupSec) || 0.55);

  const sampleRowAt = t => {
    if (frames.length === 0) return null;
    const idx = frameIndexAtTime(frames, tickMs, t);
    return idx >= 0 ? (frames[idx]?.cars?.[slot] ?? null) : null;
  };

  const samplePeakSlip = (startT, endT) => {
    if (frames.length === 0) return 0;
    const scanEnd = Math.min(endT, startT + 0.30);
    let peak = 0;
    const idx0 = Math.max(0, frameIndexAtTime(frames, tickMs, startT));
    for (let i = idx0; i < frames.length; i++) {
      const t = Math.max(0, Number(frames[i].tick) || 0) * tickMs / 1000;
      if (t > scanEnd + EDGE_EPSILON) break;
      const row = frames[i].cars?.[slot];
      if (!row) continue;
      const s = Math.abs(signedSlipAngleDeg(row));
      if (s > peak) peak = s;
    }
    return peak;
  };

  const raw = [];
  const defById = Object.fromEntries(TECHNIQUE_BADGE_DEFS.map((d, idx) => [d.id, { def: d, order: idx }]));

  const pushEntry = (id, time, meta, labelOverride = null) => {
    const entry = defById[id];
    if (!entry || !Number.isFinite(time) || time < 0) return;
    const { def, order } = entry;
    raw.push({
      id,
      time,
      order,
      label: labelOverride || def.feedLabel || def.label,
      color: def.color,
      bg: def.bg,
      border: def.border,
      meta: meta || '',
    });
  };

  const kmhMetaAt = t => {
    const row = sampleRowAt(t);
    const kmh = row ? Math.round(Math.max(0, Number(row[S.kmh]) || 0)) : 0;
    return kmh > 0 ? `${kmh} km/h` : '';
  };

  for (const seg of techniqueTrack.lanes.superStart ?? []) {
    pushEntry('superStart', seg.start, kmhMetaAt(Math.min(seg.end, seg.start + 0.35)));
  }
  for (const seg of techniqueTrack.lanes.airLandingBoost ?? []) {
    const airMeta = Number.isFinite(seg.airSec) && seg.airSec > 0
      ? `${seg.airSec.toFixed(2)}s 滞空`
      : kmhMetaAt(seg.start);
    pushEntry('airLandingBoost', seg.start, airMeta);
  }
  for (const seg of techniqueTrack.lanes.brakeDrift ?? []) {
    pushEntry('brakeDrift', seg.start, kmhMetaAt(seg.start));
  }
  for (const seg of techniqueTrack.lanes.doubleFlick ?? []) {
    pushEntry('doubleFlick', seg.start, kmhMetaAt(seg.start));
  }
  for (const seg of techniqueTrack.lanes.driftCut ?? []) {
    pushEntry('driftCut', seg.start, kmhMetaAt(seg.start), seg.charged ? '✂️ 断漂补气' : '✂️ 断位拉车');
  }
  for (const seg of techniqueTrack.lanes.goldenDrift ?? []) {
    const peakSlip = samplePeakSlip(seg.start, seg.end);
    const meta = peakSlip >= 45 ? `${peakSlip.toFixed(1)}°` : kmhMetaAt(seg.start);
    pushEntry('goldenDrift', seg.start, meta);
  }
  for (const seg of techniqueTrack.lanes.quickPull ?? []) {
    pushEntry('quickPull', seg.start, kmhMetaAt(seg.start));
  }
  for (const seg of techniqueTrack.lanes.tapDrift ?? []) {
    pushEntry('tapDrift', seg.start, kmhMetaAt(seg.start), seg.charged ? '🎯 点漂补气' : '🎯 点漂微调');
  }
  for (const seg of techniqueTrack.lanes.chainMini ?? []) {
    pushEntry('chainMini', seg.start, kmhMetaAt(seg.start));
  }
  for (const seg of techniqueTrack.lanes.linkBoost ?? []) {
    pushEntry('linkBoost', seg.start, kmhMetaAt(seg.start));
  }
  for (const seg of techniqueTrack.lanes.dualBoost ?? []) {
    pushEntry('dualBoost', seg.start, kmhMetaAt(seg.start));
  }
  for (const ev of techniqueTrack.events?.seamlessNitro ?? []) {
    pushEntry('seamlessNitro', ev.time, kmhMetaAt(ev.time));
  }
  // EX bursts: upgrade qualifying high-speed overboosts into `exOverboost` (never emitting both!)
  const overboostStarts = new Set((techniqueTrack.lanes.exOverboost ?? []).map(s => Math.round(s.start * 1000)));
  for (const seg of techniqueTrack.lanes.exOverboost ?? []) {
    const peak = Number.isFinite(seg.peakKmh) && seg.peakKmh > 0 ? Math.round(seg.peakKmh) : 0;
    pushEntry('exOverboost', seg.start, peak > 0 ? `${peak} km/h` : kmhMetaAt(seg.start), '💥 超越叠喷');
  }
  for (const seg of techniqueTrack.lanes.exceed ?? []) {
    if (seg.overboost || overboostStarts.has(Math.round(seg.start * 1000))) continue;
    pushEntry('exceed', seg.start, kmhMetaAt(Math.min(seg.end, seg.start + 0.12)));
  }
  for (const ev of techniqueTrack.events?.wallRub ?? []) {
    const loss = Number.isFinite(ev.lossKmh) ? `-${ev.lossKmh.toFixed(1)} km/h` : kmhMetaAt(ev.time);
    pushEntry('wallRub', ev.time, loss);
  }

  raw.sort((a, b) => a.time - b.time || a.order - b.order);

  const lastByType = new Map();
  const deduped = [];
  for (const item of raw) {
    const prevT = lastByType.get(item.id);
    if (prevT !== undefined && item.time - prevT < dedup - EDGE_EPSILON) continue;
    lastByType.set(item.id, item.time);
    deduped.push({
      id: item.id,
      time: item.time,
      label: item.label,
      color: item.color,
      bg: item.bg,
      border: item.border,
      meta: item.meta,
    });
  }
  return deduped;
}

/**
 * Deterministic O(log N) query for the visible floating combo-technique feed at `elapsed`.
 * Returns up to `maxItems` (default 3) events ordered top-to-bottom (oldest at index 0,
 * newest at the bottom closest to the keycap card) with stepped opacity (`1.0 / 0.62 / 0.32`),
 * 140ms smooth enter slide-in, and 450ms smooth exit fade-out before `ttlSec`.
 */
export function techniqueFeedAt(feedEvents, elapsed, {
  maxItems = 3,
  ttlSec = 3.6,
  enterSec = 0.14,
  exitSec = 0.45,
  finished = false,
} = {}) {
  if (finished || !Array.isArray(feedEvents) || feedEvents.length === 0 || !Number.isFinite(elapsed) || elapsed < 0) {
    return [];
  }
  const limit = Math.max(1, Math.trunc(Number(maxItems) || 3));
  const ttl = Math.max(0.2, Number(ttlSec) || 3.6);
  const enter = Math.max(0.01, Number(enterSec) || 0.14);
  const exit = Math.max(0.01, Number(exitSec) || 0.45);

  const count = countAtOrBefore(feedEvents, elapsed + EDGE_EPSILON, 'time');
  if (count <= 0) return [];

  const pickedNewestFirst = [];
  for (let i = count - 1; i >= 0 && pickedNewestFirst.length < limit; i--) {
    const ev = feedEvents[i];
    const age = elapsed - ev.time;
    if (age >= ttl) break;
    if (age < 0) continue;
    pickedNewestFirst.push({ ev, age });
  }
  if (pickedNewestFirst.length === 0) return [];

  const result = [];
  for (let rank = 0; rank < pickedNewestFirst.length; rank++) {
    const { ev, age } = pickedNewestFirst[rank];
    const baseOpacity = FEED_STEP_OPACITIES[rank] ?? 0.24;
    const enterFrac = clamp(age / enter, 0, 1);
    const enterEase = 1 - Math.pow(1 - enterFrac, 2);
    const rem = ttl - age;
    const exitAlpha = rem < exit ? clamp(rem / exit, 0, 1) : 1;
    const opacity = clamp(baseOpacity * enterEase * exitAlpha, 0, 1);
    if (opacity <= 0.01) continue;
    result.push({
      ...ev,
      age,
      opacity,
      slideOffsetPx: rank === 0 ? (1 - enterEase) * 8 : 0,
      isNewest: rank === 0,
    });
  }
  // Order top-to-bottom: oldest first, newest at the bottom closest to the keycap card
  result.reverse();
  return result;
}

const COMBO_STREAK_CACHE = new WeakMap();

const SPECIALTY_STREAK_DEFS = Object.freeze([
  Object.freeze({
    id: 'linkBoost',
    gapKey: 'linkGapSec',
    defaultGap: 3.2,
    prefix: '⚡ LINK',
    color: '#fde047',
    bg: 'rgba(250, 204, 21, 0.20)',
    border: 'rgba(254, 240, 138, 0.58)',
  }),
  Object.freeze({
    id: 'seamlessNitro',
    gapKey: 'nitroGapSec',
    defaultGap: 4.5,
    prefix: '💨 续氮',
    color: '#fb923c',
    bg: 'rgba(249, 115, 22, 0.20)',
    border: 'rgba(251, 146, 60, 0.58)',
  }),
  Object.freeze({
    id: 'dualBoost',
    gapKey: 'dualGapSec',
    defaultGap: 4.0,
    prefix: '🔥 双喷',
    color: '#c084fc',
    bg: 'rgba(168, 85, 247, 0.20)',
    border: 'rgba(192, 132, 252, 0.56)',
  }),
]);

function buildComboStreakIndex(techniqueTrack, comboGapSec, linkGapSec, nitroGapSec, dualGapSec) {
  let perTrack = COMBO_STREAK_CACHE.get(techniqueTrack);
  if (!perTrack) {
    perTrack = new Map();
    COMBO_STREAK_CACHE.set(techniqueTrack, perTrack);
  }
  const cacheKey = `${comboGapSec.toFixed(3)}|${linkGapSec.toFixed(3)}|${nitroGapSec.toFixed(3)}|${dualGapSec.toFixed(3)}`;
  let index = perTrack.get(cacheKey);
  if (index) return index;

  // 1. All high-value technique events (same set as buildTechniqueFeed, deduped same-type <=0.55s)
  const feed = buildTechniqueFeed(techniqueTrack, null, 0, 0.55);
  const comboChain = [];
  let running = 0;
  let prevTime = -Infinity;
  for (let i = 0; i < feed.length; i++) {
    const t = feed[i].time;
    running = (t - prevTime <= comboGapSec + EDGE_EPSILON) ? (running + 1) : 1;
    prevTime = t;
    comboChain.push({ time: t, count: running, id: feed[i].id });
  }

  // 2. Specialty streak chains (linkBoost, seamlessNitro, dualBoost)
  const gaps = { linkGapSec, nitroGapSec, dualGapSec };
  const specialty = {};
  for (const def of SPECIALTY_STREAK_DEFS) {
    const gap = gaps[def.gapKey] ?? def.defaultGap;
    const rawTimes = def.id === 'seamlessNitro'
      ? (techniqueTrack.events?.seamlessNitro ?? []).map(e => e.time)
      : (techniqueTrack.lanes?.[def.id] ?? []).map(s => s.start);
    const sorted = rawTimes.filter(t => Number.isFinite(t) && t >= 0).sort((a, b) => a - b);
    const chain = [];
    let cnt = 0;
    let lastT = -Infinity;
    for (let i = 0; i < sorted.length; i++) {
      const t = sorted[i];
      if (t - lastT < 0.30 - EDGE_EPSILON) continue;
      cnt = (t - lastT <= gap + EDGE_EPSILON) ? (cnt + 1) : 1;
      lastT = t;
      chain.push({ time: t, count: cnt });
    }
    specialty[def.id] = { def, gap, chain };
  }

  index = { comboChain, specialty };
  perTrack.set(cacheKey, index);
  return index;
}

/**
 * Deterministic O(log N) query for the dedicated right-column Combo & Specialty Streak counter
 * aligned flush with the right edge of the bottom-left 468px keycap card.
 */
export function comboStreakAt(techniqueTrack, elapsed, {
  comboGapSec = 2.6,
  linkGapSec = 3.2,
  nitroGapSec = 4.5,
  dualGapSec = 4.0,
  fadeOutSec = 0.35,
  popSec = 0.14,
  finished = false,
} = {}) {
  const empty = {
    visible: false,
    alpha: 0,
    comboCount: 0,
    comboAlpha: 0,
    remainingRatio: 0,
    justIncrementedProgress: 0,
    specialtyStreaks: [],
  };
  if (finished || !techniqueTrack?.lanes || !Number.isFinite(elapsed) || elapsed < 0) {
    return empty;
  }

  const cGap = Math.max(0.2, Number(comboGapSec) || 2.6);
  const lGap = Math.max(0.2, Number(linkGapSec) || 3.2);
  const nGap = Math.max(0.2, Number(nitroGapSec) || 4.5);
  const dGap = Math.max(0.2, Number(dualGapSec) || 4.0);
  const fade = Math.max(0.05, Number(fadeOutSec) || 0.35);
  const pop = Math.max(0.02, Number(popSec) || 0.14);

  const index = buildComboStreakIndex(techniqueTrack, cGap, lGap, nGap, dGap);

  let comboCount = 0;
  let comboAlpha = 0;
  let remainingRatio = 0;
  let justIncrementedProgress = 0;

  const cIdx = countAtOrBefore(index.comboChain, elapsed + EDGE_EPSILON, 'time') - 1;
  if (cIdx >= 0) {
    const ev = index.comboChain[cIdx];
    const dt = Math.max(0, elapsed - ev.time);
    if (ev.count >= 2) {
      if (dt <= cGap + EDGE_EPSILON) {
        comboCount = ev.count;
        remainingRatio = clamp(1 - dt / cGap, 0, 1);
        comboAlpha = ev.count === 2 ? clamp(0.35 + 0.65 * (dt / 0.10), 0, 1) : 1;
        justIncrementedProgress = dt <= pop ? clamp(1 - dt / pop, 0, 1) : 0;
      } else if (dt < cGap + fade) {
        comboCount = ev.count;
        remainingRatio = 0;
        comboAlpha = Math.pow(clamp(1 - (dt - cGap) / fade, 0, 1), 1.4);
      }
    }
  }

  const specialtyStreaks = [];
  for (const def of SPECIALTY_STREAK_DEFS) {
    const { gap, chain } = index.specialty[def.id];
    const sIdx = countAtOrBefore(chain, elapsed + EDGE_EPSILON, 'time') - 1;
    if (sIdx < 0) continue;
    const ev = chain[sIdx];
    if (ev.count < 2) continue;
    const dt = Math.max(0, elapsed - ev.time);
    if (dt > gap + fade) continue;
    const active = dt <= gap + EDGE_EPSILON;
    const alpha = active
      ? (ev.count === 2 ? clamp(0.35 + 0.65 * (dt / 0.10), 0, 1) : 1)
      : Math.pow(clamp(1 - (dt - gap) / fade, 0, 1), 1.4);
    if (alpha <= 0.02) continue;
    specialtyStreaks.push({
      id: def.id,
      label: `${def.prefix} ×${ev.count}`,
      count: ev.count,
      color: def.color,
      bg: def.bg,
      border: def.border,
      alpha,
      remainingRatio: active ? clamp(1 - dt / gap, 0, 1) : 0,
      lastTime: ev.time,
    });
  }
  specialtyStreaks.sort((a, b) => b.lastTime - a.lastTime);
  const topStreaks = specialtyStreaks.slice(0, 2);

  let panelAlpha = comboAlpha;
  for (const st of topStreaks) {
    if (st.alpha > panelAlpha) panelAlpha = st.alpha;
  }
  const visible = panelAlpha > 0.02;
  return {
    visible,
    alpha: visible ? panelAlpha : 0,
    comboCount: comboAlpha > 0.02 ? comboCount : 0,
    comboAlpha: comboAlpha > 0.02 ? comboAlpha : 0,
    remainingRatio,
    justIncrementedProgress,
    specialtyStreaks: topStreaks,
  };
}
