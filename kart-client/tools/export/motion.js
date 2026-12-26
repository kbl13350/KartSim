// What moves on a track: the game's key controllers, sampled over one period each. Times count from the scene clock's
// start, which the race sets 464 ms before its own (START_OBSTACLE_PHASE_MS).
import { Matrix4, Quaternion, Vector3 } from "three";
import { applyTrackPrs, createPrsRuntime } from "@game/resources/track-prs-animation.ts";

export const START = 1000;
const LONGEST = 120000, FRAME = 1000 / 30, KEYS_ONLY = [Infinity, 6000];
// `fine` below, for models that are only seen for a moment: {step: ms between samples, longest: ms that a loop may take}.

const divisor = (a, b) => b ? divisor(b, a % b) : a;

/** The keys' times of one channel; a value that jumps does so just after its key. */
const marks = (type, times) => type === 3 ? times.flatMap(time => [time - 1, time, time + 1]) : times;

/**
 * One curve's timing for controllers with these key ranges [start, stop, marks] (unsigned words, also of loops that begin
 * before 0): {periodMs, delayMs, loop, marks: when in the period they have keys}, or nothing if they stand still.
 */
function timing(base, spans, fine) {
  // Channels written for the same loop often differ by a millisecond; the shortest stands for them.
  const lengths = [], longest = fine?.longest ?? LONGEST, rate = base.frequency || 1;
  for (const length of spans.map(([start, stop]) => stop - start >>> 0).filter(length => length > 0).sort((a, b) => a - b))
    if (!lengths.length || length - lengths.at(-1) > (fine ? 0 : 2)) lengths.push(length);
  if (!lengths.length || base.cycleMode > 2) return undefined;
  // A last key of hours or weeks (a broken number in the files) never comes: only what happens before it is taken along.
  if (base.cycleMode !== 1 && lengths.at(-1) > 36e5) {
    const marks = spans.flatMap(span => span[2].map(time => time / rate - 2 * base.phase)).filter(time => time < 36e5);
    return { periodMs: Math.max(100, ...marks), delayMs: base.phase, loop: false, marks };
  }
  if (base.cycleMode === 2)
    return { periodMs: Math.min(fine ? LONGEST : Infinity, Math.ceil(Math.max(...spans.map(span => span[1])) / rate)), delayMs: base.phase, loop: false,
      marks: spans.flatMap(span => span[2].map(time => time / rate - 2 * base.phase)) };
  const twice = base.cycleMode === 1 ? 2 : 1, together = lengths.reduce((a, b) => a * b / divisor(a, b)) * twice;
  // Loops that never meet again within two minutes start over with the longest.
  const last = lengths.at(-1) * twice, all = lengths.length === 1 || together <= longest ? together : fine ? last * Math.max(1, Math.floor(longest / last)) : last;
  const periodMs = fine ? Math.min(all, LONGEST) : all, met = [];
  for (const [start, stop, times] of spans) {
    const length = (stop - start >>> 0) * twice;
    for (const time of length ? times : []) for (const at of twice === 2 ? [time - start | 0, start - time | 0] : [time - start | 0])
      for (let now = ((at / rate - 2 * base.phase) % length + length) % length; now < periodMs; now += length) met.push(now);
  }
  return { periodMs, delayMs: base.phase, loop: true, marks: met };
}

const column = (m, at) => new Vector3().fromArray(m, at);

/** A matrix between two others, as Motion.cs has it: beyond 2 degrees the turn goes round and only the rest straight. */
export function between(a, b, part) {
  const out = a.map((value, i) => value * (1 - part) + b[i] * part);
  if (![0, 4, 8].some(at => column(a, at).angleTo(column(b, at)) > Math.PI / 90)) return out;
  const [turn, next] = [a, b].map(m => {
    const z = column(m, 8).normalize(), y = column(m, 4), x = new Vector3().crossVectors(y, z).normalize();
    return new Quaternion().setFromRotationMatrix(new Matrix4().makeBasis(x, y.crossVectors(z, x), z));
  });
  const rests = [[a, turn], [b, next]].map(([m, q]) => [0, 4, 8].map(at => column(m, at).applyQuaternion(q.clone().invert())));
  turn.slerp(next, part);
  [0, 4, 8].forEach((at, i) => rests[0][i].lerp(rests[1][i], part).applyQuaternion(turn).toArray(out, at));
  return out;
}

/** What is small next to a node: some are pressed to a millionth and hold a mesh of a thousand kilometres, whose turn is seen all the same. */
const sizeOf = values => {
  let size = 0;
  for (let at = 0; at < values.length && size < 1; at += at % 16 === 8 ? 8 : 4) size = Math.max(size, column(values, at).length());
  return Math.min(1, size);
};

/** Calls `read` at every key and at least every `step` ms; the last time is the moment before the loop starts over. */
function frames(time, read, step = FRAME, most = 3600) {
  const last = time.periodMs - (time.loop ? 1 : 0), times = [], values = [];
  const jumps = step === Infinity;
  let keys = [...new Set([0, ...time.marks.map(Math.round).filter(mark => mark > 0 && mark < last), last])].sort((a, b) => a - b);
  if (step !== Infinity) step = Math.max(1, Math.min(step, last / 11));
  if (keys.length + last / step > most) { keys = [0, last]; step = Math.max(step === Infinity ? 0 : step, last / most); }
  keys.forEach((key, at) => {
    times.push(key);
    const room = keys[at + 1] - key, parts = Math.ceil(room / step - 0.1);
    for (let part = 1; part < parts; part++) times.push(key + Math.round(room * part / parts));
  });
  const all = times.map(at => Array.from(read(START + time.delayMs + at)));
  // What turns fast does not turn evenly, and from key to key many ease in and out: more of it, until what is between is as in the original.
  const width = all[0].length, size = width === 16 && sizeOf(all.flat()), misses = (at, now, real) => {
    const part = (now - times[at]) / (times[at + 1] - times[at]);
    return width === 16 ? between(all[at], all[at + 1], part).some((value, i) => i < 11 && Math.abs(value - real[i]) > 3e-4 * Math.max(size, column(real, i & 12).length()))
      : real.some((value, i) => Math.abs(all[at][i] * (1 - part) + all[at + 1][i] * part - value) > 0.004);
  };
  for (let at = 0; !jumps && (width === 16 || width <= 4) && at < times.length - 1 && times.length < most;) {
    const from = times[at], room = times[at + 1] - from, middle = from + Math.round(room / 2), sample = now => Array.from(read(START + time.delayMs + now));
    const real = room > 1 && sample(middle);
    if (real && (misses(at, middle, real) || width < 16 && room > 3 && misses(at, from + Math.round(room / 4), sample(from + Math.round(room / 4))))) {
      times.splice(at + 1, 0, middle); all.splice(at + 1, 0, real);
    } else at++;
  }
  return { times, values: all.flat() };
}

/** The same for what takes minutes, without the frames that nobody would miss. */
function thinned(time, read) {
  const { times, values } = frames(time, read, 50, Infinity), width = values.length / times.length, size = width === 16 ? sizeOf(values) : 1, kept = [0];
  const fits = (from, to) => {
    for (let at = from + 1; at < to; at++) {
      const part = (times[at] - times[from]) / (times[to] - times[from]);
      for (let i = 0; i < width; i++) if (Math.abs(values[from * width + i] * (1 - part) + values[to * width + i] * part - values[at * width + i]) > (width === 16 && i > 11 ? 0.01 : 0.002 * size)) return false;
    }
    return true;
  };
  for (let to = 2; to < times.length; to++) if (to - kept.at(-1) > 64 || !fits(kept.at(-1), to)) kept.push(to - 1);
  if (times.length > 1) kept.push(times.length - 1);
  return { times: kept.map(at => times[at]), values: kept.flatMap(at => values.slice(at * width, (at + 1) * width)) };
}

const same = (values, width, size = 1) => values.every((value, at) => Math.abs(value - values[at % width]) <= 1e-5 * size);

function curve(pack, time, read, width, step, settings, trim) {
  let { periodMs } = time, { times, values } = time.periodMs > LONGEST ? thinned(time, read) : frames(time, read, ...(settings ?? []));
  if (trim && !time.loop) {
    // Many stand still long before their last key: kept only as long as they move.
    const wide = values.length / times.length, end = values.slice(-wide);
    let moves = times.length - 1;
    while (moves > 0 && end.every((value, at) => Math.abs(value - values[(moves - 1) * wide + at]) < 1e-5)) moves--;
    periodMs = times[moves]; times = times.slice(0, moves + 1); values = values.slice(0, (moves + 1) * wide);
  }
  if (same(values, width ?? values.length / times.length, width === 16 ? sizeOf(values) : 1)) return undefined;
  return { periodMs, delayMs: time.delayMs, loop: time.loop, step, frames: times.length, times: pack.blob(new Float32Array(times)), values: pack.blob(new Float32Array(values)) };
}

/** How long its keys take: a model that is to last for a given time (the charger) runs each curve faster or slower. */
const spanned = (curve, start, stop) => curve && { ...curve, spanMs: stop - start };

// What begins before 0 counts as very late there, so that such a loop shows its last value until 0.
const keysOf = ({ keys, keyType }) => keys.length > 1 ? [keys[0].time, keys.at(-1).time, marks(keyType, [...keys.map(key => key.time), ...keys[0].time >>> 31 ? [0] : []])] : [0, 0, []];
/** The same of a place's, turn's or size's track. */
const marksOf = track => (track.records ? [track] : track.axes ?? track.components)
  .flatMap(({ type, records }) => marks(type, records.map(record => new DataView(record.buffer, record.byteOffset).getInt32(0, true))));

/** `wraps`: an alpha, which is seen as the lowest byte of 255 times its value: just above 1 (curves swing over their keys) nothing is seen. */
export function keyCurve(pack, controller, fine, wraps) {
  const span = keysOf(controller), [from, to] = span, time = timing(controller, [span], fine), reset = () => controller.reset(START);
  reset();
  if (wraps && fine && time?.periodMs <= fine.longest) {
    const over = at => Math.trunc(controller.update(START + time.delayMs + at) * 255) >> 8;
    for (let at = 1, before = over(0); at < time.periodMs; at++) { const now = over(at); if (now !== before) time.marks.push(at - 1, at); before = now; }
    reset();
  }
  return time && spanned(curve(pack, time, now => [controller.update(now)], 1, controller.keyType === 3, controller.keyType === 3 ? KEYS_ONLY : fine && [fine.step], fine), controller.authoredStart ?? from, controller.authoredStop ?? to);
}

export function colorCurve(pack, controllers, read, fine) {
  const time = timing(controllers[0], controllers.map(keysOf), fine);
  return time && curve(pack, time, read, 4, controllers[0].keyType === 3, controllers[0].keyType === 3 ? KEYS_ONLY : fine && [fine.step], fine);
}

export function morphCurve(pack, controller, read) {
  const time = timing(controller.weights[0], controller.weights.map(keysOf));
  controller.reset(START);
  return time && curve(pack, time, now => { controller.update(now); return read(); }, undefined, false, [50, 160]);
}

const compose = (matrix, { position: p, basis: b, scale: s }) => matrix.set(
  b[0][0] * s[0], b[0][1] * s[1], b[0][2] * s[2], p[0], b[1][0] * s[0], b[1][1] * s[1], b[1][2] * s[2], p[1],
  b[2][0] * s[0], b[2][1] * s[1], b[2][2] * s[2], p[2], 0, 0, 0, 1);
const blank = () => ({ position: [0, 0, 0], basis: [[1, 0, 0], [0, 1, 0], [0, 0, 1]], scale: [1, 1, 1] });

/**
 * A node's own matrix: where it stands at the start, and its curve if it moves. Where place, turn and size have loops of
 * their own length, each gets its own node; `above` are those over the last one.
 */
export function nodeMotion(pack, property, fallback, fine) {
  const base = { cycleMode: property.base.cycleMode, frequency: property.base.frequency, phase: property.base.phaseWord };
  const fresh = () => Object.assign(createPrsRuntime(), { anchor: START }), names = ["position", "rotation", "scale"], field = { position: "position", rotation: "basis", scale: "scale" };
  const part = (channels, spans) => {
    const runtime = fresh(), out = blank(), matrix = new Matrix4();
    const at = now => {
      const { position, basis, scale } = applyTrackPrs(out, property, runtime, now, fallback), all = { position, basis, scale }, own = blank();
      for (const channel of channels) own[field[channel]] = all[field[channel]];
      return compose(matrix, own).elements;
    };
    const start = [...at(START)], time = timing(base, spans, fine);
    const [from, to] = spans[0] ?? [0, 0];
    return { matrix: start, move: time && spanned(curve(pack, time, at, 16, false, [Math.min(fine?.step ?? FRAME, time.periodMs / 24)], fine), from, to) };
  };
  const spans = {}, length = channel => spans[channel] ? spans[channel][1] - spans[channel][0] >>> 0 : 0;
  for (const channel of names) {
    if (!property[channel]) continue;
    const alone = fresh(), only = { ...property, position: undefined, rotation: undefined, scale: undefined, [channel]: property[channel] }, out = blank();
    const at = now => applyTrackPrs(out, only, alone, now, fallback)[field[channel]].flat(), first = [...at(START)], span = [alone.rangeStart, alone.rangeStop, marksOf(property[channel])];
    const time = timing(base, [span]);
    if (fine || time && !same([...first, ...frames(time, at).values], first.length, channel === "scale" ? Math.min(1, Math.max(...first.map(Math.abs))) : 1)) spans[channel] = span;
  }
  const lengths = new Set(names.map(length).filter(Boolean));
  if (fine || base.cycleMode !== 0 || lengths.size < 2) return part(names, ['scale', 'rotation', 'position'].map(channel => spans[channel]).filter(Boolean));
  const groups = [];
  for (const channel of names) {
    const last = groups.at(-1);
    if (last && (!length(channel) || !last.length || last.length === length(channel))) { last.channels.push(channel); last.length ||= length(channel); }
    else groups.push({ channels: [channel], length: length(channel) });
  }
  const parts = groups.map(({ channels }) => part(channels, channels.filter(length).map(channel => spans[channel])));
  return { ...parts.pop(), above: parts };
}
