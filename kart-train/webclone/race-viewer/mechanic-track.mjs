import { S } from '../race/race-format.mjs';

/** Timeline lanes. A lane is a horizontal strip of active intervals. */
export const MECHANIC_LANES = Object.freeze([
  { key: 'drift', label: '漂移', color: '#7fc8ff' },
  { key: 'miniOpportunity', label: '可小喷', color: '#ffd166', derived: true, opportunity: true },
  { key: 'mini', label: '小喷中', color: '#ffb02e' },
  { key: 'boost', label: '氮气', color: '#ff9f43' },
  { key: 'dualReady', label: '可双喷', color: '#c792ea', opportunity: true },
  { key: 'dual', label: '双喷中', color: '#b46ae9' },
  { key: 'exceed', label: '超越', color: '#ff6b6b' },
  { key: 'draftCharge', label: '尾流蓄力', color: '#4dd0b1' },
  { key: 'draftBurst', label: '尾流爆发', color: '#ffcf5a' },
]);

const BOOST_STATES = new Set([1, 3, 4, 13, 14, 18]);
const MINI_STATE = 2;
const DUAL_STATE = 10;
const MINI_WINDOW_SECONDS = 0.5;

const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const dot = (left, right) => left.x * right.x + left.y * right.y + left.z * right.z;

function flag(row, name) {
  const value = Number(row[S[name]]);
  return Number.isFinite(value) && value !== 0;
}

/** All timeline-relevant flags for one 48-column replay row. */
export function mechanicFlags(row) {
  const boosterState = Number(row[S.boosterState]) || 0;
  const dualState = Number(row[S.dualBoosterState]) || 0;
  const dualMode = Number(row[S.dualMode]) || 0;
  const draftBurst = flag(row, 'draftBurst');
  return {
    drift: flag(row, 'drifting'),
    mini: boosterState === MINI_STATE,
    boost: BOOST_STATES.has(boosterState),
    dualReady: dualMode === 1 || (dualState >= 6 && dualState <= 8),
    dual: boosterState === DUAL_STATE,
    exceed: flag(row, 'instantAccelerationActive'),
    draftCharge: flag(row, 'draftCharging'),
    draft: flag(row, 'draftCharging') || draftBurst,
    draftBurst,
    wall: flag(row, 'wall'),
    start: boosterState === 1,
  };
}

/**
 * Build the selected racer's mechanic timeline once. Frames are sampled at
 * 16/32 ms in current recordings; a gap of a single sample is still a
 * meaningful mini-boost or wall touch, so intervals keep their exact edges.
 */
export function buildMechanicTrack(race, slot) {
  const frames = race.frames ?? [];
  const tickMs = Number(race.metadata?.tickMs) || 16;
  const duration = Math.max(0, (Number(race.metadata?.ticks) || 0) * tickMs / 1000);
  const lanes = Object.fromEntries(MECHANIC_LANES.map(lane => [lane.key, []]));
  let events = [];
  const open = {};
  let previous;

  const close = (key, start, end) => {
    if (end - start >= 0.008) lanes[key].push({ start, end });
  };

  for (const frame of frames) {
    const row = frame.cars?.[slot];
    if (!row) continue;
    const time = Math.max(0, Number(frame.tick) || 0) * tickMs / 1000;
    const flags = mechanicFlags(row);
    for (const lane of MECHANIC_LANES) {
      if (lane.derived) continue;
      if (flags[lane.key] && open[lane.key] === undefined) open[lane.key] = time;
      else if (!flags[lane.key] && open[lane.key] !== undefined) {
        close(lane.key, open[lane.key], time);
        open[lane.key] = undefined;
      }
    }
    if (previous) {
      if (flags.start && !previous.start) events.push({ kind: 'start', time });
      if (flags.mini && !previous.mini) events.push({ kind: 'mini', time });
      if (flags.dualReady && !previous.dualReady) events.push({ kind: 'dualReady', time });
      if (flags.dual && !previous.dual) events.push({ kind: 'dual', time });
      if (flags.exceed && !previous.exceed) events.push({ kind: 'exceed', time });
      if (flags.draftCharge && !previous.draftCharge) events.push({ kind: 'draftCharge', time });
      if (flags.draftBurst && !previous.draftBurst) events.push({ kind: 'draft', time });
      if (flags.wall && !previous.wall) events.push({
        kind: 'wall', time, strength: Math.max(0, Number(row[S.collisionStrength]) || 0),
      });
    }
    previous = flags;
  }
  for (const lane of MECHANIC_LANES) {
    if (lane.derived) continue;
    if (open[lane.key] !== undefined) {
      close(lane.key, open[lane.key], duration);
      open[lane.key] = undefined;
    }
  }

  // The explicit event stream is richer than row.wall for AI recordings, and
  // is the only wall source for merged KSV files.
  for (const event of race.events ?? []) {
    if (event.slot !== slot || !Number.isFinite(event.timeMs)) continue;
    if (event.type === 'collision') {
      events.push({ kind: 'wall', time: event.timeMs / 1000, strength: event.strength });
    } else if (event.type === 'slipstream-burst') {
      events.push({ kind: 'draft', time: event.timeMs / 1000 });
    }
  }
  events.sort((left, right) => left.time - right.time || left.kind.localeCompare(right.kind));
  const duplicateWindow = {
    wall: .35, draft: .25, draftCharge: .12, mini: .08, miniReady: .08,
    dualReady: .08, dual: .08, exceed: .08, start: .08,
  };
  const lastEventTime = new Map();
  events = events.filter(event => {
    const last = lastEventTime.get(event.kind);
    if (last !== undefined && event.time - last <= (duplicateWindow[event.kind] ?? .08)) return false;
    lastEventTime.set(event.kind, event.time);
    return true;
  });

  // The replay stores drifting but not the internal 0.5 s mini-boost window.
  // Approximate the opportunity from each drift tail. If an actual mini-boost
  // starts inside it, the opportunity ends at the trigger because the game
  // clears driftLifecycleB50 immediately. The HUD labels this as estimated.
  const miniOpportunities = [];
  const miniStarts = lanes.mini.map(segment => segment.start);
  for (const segment of lanes.drift) {
    const start = segment.end;
    const windowEnd = Math.min(duration, start + MINI_WINDOW_SECONDS);
    if (windowEnd <= start) continue;
    if (lanes.mini.some(active => active.start < start - 0.02 && active.end > start + 0.02)) continue;
    const trigger = miniStarts.find(time => time >= start - 0.08 && time <= windowEnd + 0.08);
    if (trigger !== undefined) {
      miniOpportunities.push({
        start: trigger <= start + 0.08 ? Math.max(0, trigger - MINI_WINDOW_SECONDS) : start,
        end: Math.min(windowEnd, Math.max(start, trigger)),
        triggered: true,
        trigger,
      });
    } else {
      miniOpportunities.push({ start, end: windowEnd, triggered: false, trigger: null });
    }
  }
  // A mini boost can begin while the drifting flag is still in its decay
  // phase. Keep those events visible even when no drift tail was sampled.
  for (const event of events) {
    if (event.kind !== 'mini' || miniOpportunities.some(window =>
      event.time >= window.start - 0.05 && event.time <= window.end + 0.05)) continue;
    const start = Math.max(0, event.time - MINI_WINDOW_SECONDS);
    if (lanes.mini.some(active => active.start < event.time - 0.02 && active.end > start + 0.02)) continue;
    miniOpportunities.push({
      start,
      end: event.time,
      triggered: true,
      trigger: event.time,
    });
  }
  miniOpportunities.sort((left, right) => left.start - right.start);
  const merged = [];
  for (const window of miniOpportunities) {
    const previous = merged[merged.length - 1];
    if (previous && window.start <= previous.end + 0.008) {
      previous.end = Math.max(previous.end, window.end);
      previous.triggered ||= window.triggered;
      previous.trigger = window.trigger ?? previous.trigger;
    } else {
      merged.push({ ...window });
    }
  }
  lanes.miniOpportunity = merged.map(window => ({
    start: window.start,
    end: window.end,
    triggered: window.triggered,
  }));
  for (const window of merged) events.push({ kind: 'miniReady', time: window.start });
  events.sort((left, right) => left.time - right.time || left.kind.localeCompare(right.kind));
  return { duration, lanes, events, miniOpportunities: merged };
}

/** The active interval containing `seconds`, or undefined. */
export function segmentAt(segments, seconds) {
  if (!Array.isArray(segments) || !Number.isFinite(seconds)) return undefined;
  let low = 0, high = segments.length - 1;
  while (low <= high) {
    const middle = (low + high) >> 1;
    const segment = segments[middle];
    if (seconds < segment.start) high = middle - 1;
    else if (seconds > segment.end) low = middle + 1;
    else return segment;
  }
  return undefined;
}

/** The next event of a kind at or after `seconds`. */
export function nextEvent(events, seconds, kind) {
  for (const event of events ?? []) {
    if ((kind === undefined || event.kind === kind) && event.time >= seconds) return event;
  }
  return undefined;
}

function vector(row, x, y, z) {
  return { x: Number(row[S[x]]) || 0, y: Number(row[S[y]]) || 0, z: Number(row[S[z]]) || 0 };
}

function wrapRadians(value) {
  while (value > Math.PI) value -= Math.PI * 2;
  while (value < -Math.PI) value += Math.PI * 2;
  return value;
}

/**
 * Derive quantities the player feels but the replay does not store directly.
 * Speeds are in the kart's local frame, so the slip angle is the angle between
 * the nose and the actual travel direction.
 */
export function motionOf(row, previous, seconds) {
  if (!row) return { forwardSpeed: 0, lateralSpeed: 0, slipAngle: 0, yawRate: 0,
    acceleration: 0, steering: 0 };
  const forward = vector(row, 'forwardX', 'forwardY', 'forwardZ');
  const right = vector(row, 'rightX', 'rightY', 'rightZ');
  const velocity = vector(row, 'vx', 'vy', 'vz');
  const forwardSpeed = dot(velocity, forward);
  const lateralSpeed = dot(velocity, right);
  const slipAngle = Math.atan2(lateralSpeed, Math.abs(forwardSpeed) + 1e-4) * 180 / Math.PI;
  const steeringValue = Number(row[S.rawSteer]);
  const steering = clamp(Number.isFinite(steeringValue) ? steeringValue : Number(row[S.steering]) || 0, -1, 1);
  if (!previous || !(seconds > 1e-6)) return { forwardSpeed, lateralSpeed, slipAngle,
    yawRate: 0, acceleration: 0, steering };

  const previousForward = vector(previous, 'forwardX', 'forwardY', 'forwardZ');
  const heading = Math.atan2(forward.x, forward.z);
  const previousHeading = Math.atan2(previousForward.x, previousForward.z);
  const yawRate = wrapRadians(heading - previousHeading) / seconds * 180 / Math.PI;
  const acceleration = ((Number(row[S.kmh]) || 0) - (Number(previous[S.kmh]) || 0)) / seconds;
  return { forwardSpeed, lateralSpeed, slipAngle, yawRate, acceleration, steering };
}

/** The current "can still mini-boost" opportunity, if inside the estimated window. */
export function miniWindowAt(track, seconds) {
  return track?.miniOpportunities?.find(window => seconds >= window.start && seconds <= window.end);
}

/** Human-readable boost state for the HUD and timeline tooltips. */
export function boosterLabel(state) {
  switch (Number(state) || 0) {
    case 1: return '起步喷';
    case 2: return '小喷';
    case 3: return '氮气';
    case 4: return '组队氮气';
    case 10: return '双喷';
    case 13: return '加速带';
    case 14: return '跳台';
    case 18: return '游玩喷';
    default: return '无';
  }
}
