// Merge any number of KSV recordings of the same track into one multi-player
// race KSV, and adapt the result to the existing kart-race viewer. Each input
// may carry one to eight racers.
//
//   node ksv-merge.mjs --input a.ksv --input b.ksv --input c.ksv --ksv out.ksv
//     --race out.json --summary out.json [--laps 2] [--track-name "..."]
//     [--kart-name "..."] [--player "..."] [--player "..."]
//
// Every input record is rebased independently so its first moving stamp lands
// at 7.0 s, exactly where the client starts replaying a ghost. Racers are
// assigned consecutive output start slots. The output is re-encoded with the
// release codec, so the name hash and record checksum are recalculated.
import { readFileSync, writeFileSync } from "node:fs";
import { basename } from "node:path";
import { ksvCompression } from "./src/codecs/ksv-compression";
import { decodeKsvFile, encodeKsvFile, type KsvEquipment, type KsvPlayer, type KsvRecording } from "./src/game/ghost/ksv-codec";
import { ghostZCeiling } from "./src/timeattack/ranked-race";
import { COLUMNS, FORMAT, VERSION, readRace, trackAssetPath } from "./race-format.mjs";

type Stamp = { time: number; x: number; y: number; z: number; w: number; qx: number; qy: number; qz: number; status: number };
type Vec = { x: number; y: number; z: number };
type Quat = { w: number; x: number; y: number; z: number };
type Pose = { position: Vec; right: Vec; forward: Vec; up: Vec };

const COUNTDOWN_STAMPS = 70; // 7.0 s; the client's ghost replay starts here
const FINISH_GRACE_STAMPS = 2; // how far a declared finish may lie past the last recorded stamp
const MOVE_EPSILON = 1; // wire x/y are 0.1 m; one unit is one decimetre
const MAX_INPUT_PLAYERS = 8;
const MAX_MERGED_PLAYERS = 256; // startSlot is a one-byte KSV field

export interface MergeOptions {
  laps?: number;
  trackName?: string;
  kartName?: string;
  /** Training kart itemId; legacy evolution records carry the look file's kart instead. */
  kart?: number;
  playerOverrides?: readonly string[];
  /** Legacy aliases for the first two input files. */
  player1?: string;
  player2?: string;
}

export interface InputFile {
  name: string;
  bytes: Uint8Array;
}

export interface MergeResult {
  merged: Uint8Array;
  race: Record<string, unknown>;
  summary: Record<string, unknown>;
}

function fail(message: string): never {
  throw new Error(message);
}

function kartTitle(itemId: number): string {
  return itemId === 0 ? "练习用卡丁车 V1" : `车型 ${itemId}`;
}

function decode(bytes: Uint8Array): KsvRecording {
  let failure: unknown;
  for (const ceiling of [1500, 3000]) {
    try {
      return decodeKsvFile(bytes, ceiling, ksvCompression);
    } catch (error) {
      failure = failure ?? error;
    }
  }
  throw failure instanceof Error ? failure : new Error("KSV 无法读取。");
}

function inputPlayerNames(recording: KsvRecording, override: string | undefined, label: string): string[] {
  const fallback = label.replace(/\.ksv$/i, "");
  return recording.players.map((player, index) => {
    const raw = (index === 0 && override ? override : player.playerName || "").trim() ||
      (recording.players.length === 1 ? fallback : `${fallback} 车手 ${index + 1}`);
    return raw.slice(0, 64);
  });
}

function uniqueNames(names: readonly string[]): string[] {
  const counts = new Map<string, number>();
  return names.map(name => {
    const count = (counts.get(name) ?? 0) + 1;
    counts.set(name, count);
    return count === 1 ? name : `${name} (${count})`.slice(0, 64);
  });
}

function cloneEquipment(equipment: KsvEquipment, startSlot: number): KsvEquipment {
  return { ...equipment, startSlot };
}

function clonePlayer(player: KsvPlayer, name: string, startSlot: number): KsvPlayer {
  return { ...player, playerName: name, equipment: cloneEquipment(player.equipment, startSlot) };
}

function sameTrack(recordings: readonly KsvRecording[], labels: readonly string[]): void {
  const first = recordings[0]!;
  const a = (first.trackName ?? "").trim();
  if (!a) fail(`${labels[0]}缺少赛道编号。`);
  recordings.forEach((recording, index) => {
    if (index === 0) return;
    const b = (recording.trackName ?? "").trim();
    if (!b) fail(`${labels[index]}缺少赛道编号。`);
    if (a.toLowerCase() !== b.toLowerCase()) {
      fail(`第 ${index + 1} 份 KSV 地图不同：${a} / ${b}。只能合并同一张地图的 KSV。`);
    }
    if (first.headerVersion !== recording.headerVersion || first.recordVersion !== recording.recordVersion) {
      fail(`第 ${index + 1} 份 KSV 版本不同（v${first.headerVersion}/${first.recordVersion} 与 v${recording.headerVersion}/${recording.recordVersion}）。`);
    }
  });
}

function mergeOverride(options: MergeOptions, index: number): string | undefined {
  return options.playerOverrides?.[index] ??
    (index === 0 ? options.player1 : index === 1 ? options.player2 : undefined);
}

function playerNameOverrides(recordings: readonly KsvRecording[], files: readonly InputFile[],
  options: MergeOptions): string[][] {
  const names = recordings.map((recording, index) =>
    inputPlayerNames(recording, mergeOverride(options, index), files[index]!.name));
  const unique = uniqueNames(names.flat());
  let offset = 0;
  return names.map(group => {
    const result = unique.slice(offset, offset + group.length);
    offset += group.length;
    return result;
  });
}

function inputCounts(recordings: readonly KsvRecording[]): string {
  const counts = recordings.map(recording => recording.players.length);
  if (counts.length <= 6) return counts.join("+");
  return `${counts.slice(0, 5).join("+")}+…`;
}

function sumPlayers(recordings: readonly KsvRecording[]): number {
  return recordings.reduce((total, recording) => total + recording.players.length, 0);
}

function ensureWithinMergedLimit(count: number): void {
  if (count > MAX_MERGED_PLAYERS) {
    fail(`合并后有 ${count} 位车手，KSV 起跑位最多支持 ${MAX_MERGED_PLAYERS} 位。`);
  }
}

function validateRecording(recording: KsvRecording, label: string): void {
  const count = recording.players.length;
  if (count < 1 || count > MAX_INPUT_PLAYERS) {
    fail(`${label}有 ${count} 位车手；每份 KSV 支持 1–${MAX_INPUT_PLAYERS} 位车手。`);
  }
  if (recording.records.length !== count) {
    fail(`${label}的车手数与记录数不一致（${count} 位车手 / ${recording.records.length} 条记录）。`);
  }
  recording.records.forEach((record, index) => {
    if (record.stamps.length < 2) fail(`${label}的第 ${index + 1} 位车手没有足够的录像帧。`);
  });
}

function gridStamp(stamps: readonly Stamp[]): Stamp {
  return stamps[1] ?? stamps[0]!;
}

/** Index of the first stamp that moved away from the starting grid. */
export function movingIndex(stamps: readonly Stamp[]): number {
  if (stamps.length < 3) return -1;
  const grid = gridStamp(stamps);
  for (let index = 2; index < stamps.length; index += 1) {
    const stamp = stamps[index]!;
    if (Math.abs(stamp.x - grid.x) + Math.abs(stamp.y - grid.y) > MOVE_EPSILON ||
      Math.abs(stamp.z - grid.z) > MOVE_EPSILON * 2) return index;
  }
  return -1;
}

/**
 * Replace each record's own countdown with the same 7.0 s countdown so both
 * karts start moving at the same replay time. Every stamp from the first
 * moving one onward is preserved exactly. A racer that never leaves the grid
 * stays parked at its recorded start position for the whole replay.
 */
export function alignRecord(stamps: readonly Stamp[], label: string): Stamp[] {
  const moving = movingIndex(stamps);
  const index = moving >= 0 ? moving : 0;
  const first = stamps[index]!;
  const shift = COUNTDOWN_STAMPS - first.time;
  const grid = gridStamp(stamps);
  const output: Stamp[] = [];
  for (let time = 0; time < COUNTDOWN_STAMPS; time += 1) output.push({ ...grid, time });
  let lastTime = COUNTDOWN_STAMPS - 1;
  for (const stamp of stamps) {
    const time = stamp.time + shift;
    if (time >= COUNTDOWN_STAMPS && time > lastTime) {
      output.push({ ...stamp, time });
      lastTime = time;
    }
  }
  if (output.length < COUNTDOWN_STAMPS + 2) fail(`${label}合并后没有比赛帧。`);
  for (let index = 1; index < output.length; index += 1) {
    if (output[index]!.time <= output[index - 1]!.time) fail(`${label}的录像时间顺序无效。`);
  }
  if (output[output.length - 1]!.time > 0x7fff) fail(`${label}的录像超过 54 分钟，KSV 时间字段放不下。`);
  return output;
}

function finite(value: unknown, label: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) fail(`${label}不是有效数字。`);
  return value;
}

function positiveBest(recording: KsvRecording): number | undefined {
  const value = recording.bestTimeMs;
  return Number.isFinite(value) && value > 0 ? value : undefined;
}

function mergeRecording(recordings: readonly KsvRecording[], alignedStamps: readonly Stamp[][][],
  options: Required<Pick<MergeOptions, "laps">> & MergeOptions,
  names: readonly string[][]): KsvRecording {
  const best = recordings.map(positiveBest).filter((value): value is number => value !== undefined);
  const lastTime = Math.max(...alignedStamps.flat().map(stamps => stamps[stamps.length - 1]!.time));
  const bestTimeMs = best.length ? Math.min(...best) : Math.max(0, (lastTime - COUNTDOWN_STAMPS) * 100);
  const players: KsvPlayer[] = [];
  recordings.forEach((recording, group) => {
    recording.players.forEach((player, index) => {
      players.push(clonePlayer(player, names[group]![index]!, players.length));
    });
  });
  const records = alignedStamps.flat().map(stamps => ({ stamps }));
  const title = `${players.length} 人同场 · ${recordings.length} 份 KSV（${inputCounts(recordings)}）`;
  return {
    ...recordings[0]!,
    recordTitle: title.slice(0, 120),
    contestType: 3,
    bestTimeMs,
    description: recordings.length === 1 ? "由 1 份 KSV 生成的同场回放"
      : `由 ${recordings.length} 份 KSV 合并生成的多人同场回放`,
    players,
    records,
  };
}

function normalizeQuaternion(w: number, x: number, y: number, z: number): Quat {
  const length = Math.hypot(w, x, y, z) || 1;
  return { w: w / length, x: x / length, y: y / length, z: z / length };
}

/** Decode the release's wire stamp into the native simulation pose (x/y/z world). */
export function poseOf(stamp: Stamp): Pose {
  const q = normalizeQuaternion(stamp.w / 1e4, stamp.qx / 1e4, stamp.qy / 1e4, stamp.qz / 1e4);
  const xx = q.x * q.x, yy = q.y * q.y, zz = q.z * q.z;
  const xy = q.x * q.y, xz = q.x * q.z, yz = q.y * q.z;
  const wx = q.w * q.x, wy = q.w * q.y, wz = q.w * q.z;
  const m00 = 1 - 2 * (yy + zz), m01 = 2 * (xy - wz), m02 = 2 * (xz + wy);
  const m10 = 2 * (xy + wz), m11 = 1 - 2 * (xx + zz), m12 = 2 * (yz - wx);
  const m20 = 2 * (xz - wy), m21 = 2 * (yz + wx), m22 = 1 - 2 * (xx + yy);
  return {
    position: { x: stamp.x / 10, y: stamp.z / 50 + 590, z: -stamp.y / 10 },
    right: { x: m00, y: m20, z: -m10 },
    forward: { x: -m01, y: -m21, z: m11 },
    up: { x: m02, y: m22, z: -m12 },
  };
}

function positionOf(stamp: Stamp): Vec {
  return { x: stamp.x / 10, y: stamp.z / 50 + 590, z: -stamp.y / 10 };
}

function distance(a: Vec, b: Vec, planar = false): number {
  return Math.hypot(b.x - a.x, planar ? 0 : b.y - a.y, b.z - a.z);
}

function stampAt(stamps: readonly Stamp[], time: number): Stamp {
  if (time <= stamps[0]!.time) return stamps[0]!;
  if (time >= stamps[stamps.length - 1]!.time) return stamps[stamps.length - 1]!;
  let low = 0, high = stamps.length - 1;
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    if (stamps[middle]!.time <= time) low = middle; else high = middle;
  }
  const from = stamps[low]!, to = stamps[high]!;
  const mix = to.time === from.time ? 0 : (time - from.time) / (to.time - from.time);
  const lerp = (a: number, b: number) => a + (b - a) * mix;
  let w = lerp(from.w, to.w), qx = lerp(from.qx, to.qx), qy = lerp(from.qy, to.qy), qz = lerp(from.qz, to.qz);
  const dot = from.w * to.w + from.qx * to.qx + from.qy * to.qy + from.qz * to.qz;
  if (dot < 0) { w = -w; qx = -qx; qy = -qy; qz = -qz; }
  const length = Math.hypot(w, qx, qy, qz) || 1;
  return {
    time,
    x: lerp(from.x, to.x),
    y: lerp(from.y, to.y),
    z: lerp(from.z, to.z),
    w: w / length * 1e4,
    qx: qx / length * 1e4,
    qy: qy / length * 1e4,
    qz: qz / length * 1e4,
    status: mix < 0.5 ? from.status : to.status,
  };
}

function positionAt(stamps: readonly Stamp[], time: number): Vec {
  return positionOf(stampAt(stamps, time));
}

function wrapAngle(value: number): number {
  while (value > Math.PI) value -= Math.PI * 2;
  while (value < -Math.PI) value += Math.PI * 2;
  return value;
}

function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(high, value));
}

function boosterState(status: number): number {
  const nitroEnd = (status & 4096) !== 0;
  if ((status & 8192) !== 0 && !nitroEnd) return 10;
  switch (status & 7) {
    case 1: return 3;
    case 2: return 4;
    case 3: return 2;
    case 4: return 18;
    case 5: return 13;
    case 6: return 14;
    case 7: return 1;
    default: return 0;
  }
}

function dualBoosterState(status: number): number {
  const nitroEnd = (status & 4096) !== 0, startBoost = (status & 8192) !== 0;
  return nitroEnd === startBoost ? 0 : nitroEnd ? 1 : 3;
}

function cumulativeDistances(stamps: readonly Stamp[]): number[] {
  const result = [0];
  for (let index = 1; index < stamps.length; index += 1) {
    result.push(result[index - 1]! + distance(positionOf(stamps[index - 1]!), positionOf(stamps[index]!), true));
  }
  return result;
}

function distanceAt(stamps: readonly Stamp[], distances: readonly number[], time: number): number {
  if (time <= stamps[0]!.time) return 0;
  if (time >= stamps[stamps.length - 1]!.time) return distances[distances.length - 1]!;
  let low = 0, high = stamps.length - 1;
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    if (stamps[middle]!.time <= time) low = middle; else high = middle;
  }
  const mix = (time - stamps[low]!.time) / Math.max(1, stamps[high]!.time - stamps[low]!.time);
  return distances[low]! + (distances[high]! - distances[low]!) * mix;
}

function motionAt(stamps: readonly Stamp[], time: number): { velocity: Vec; speedKmh: number; steering: number } {
  if (time <= COUNTDOWN_STAMPS) return { velocity: { x: 0, y: 0, z: 0 }, speedKmh: 0, steering: 0 };
  const before = positionAt(stamps, time - 2), after = positionAt(stamps, time + 2);
  const seconds = 0.4;
  const velocity = { x: (after.x - before.x) / seconds, y: (after.y - before.y) / seconds, z: (after.z - before.z) / seconds };
  const poseBefore = poseOf(stampAt(stamps, time - 2)), poseAfter = poseOf(stampAt(stamps, time + 2));
  const yawBefore = Math.atan2(poseBefore.forward.x, poseBefore.forward.z);
  const yawAfter = Math.atan2(poseAfter.forward.x, poseAfter.forward.z);
  const steering = clamp(-wrapAngle(yawAfter - yawBefore) / seconds * 0.45, -1, 1);
  return { velocity, speedKmh: Math.hypot(velocity.x, velocity.y, velocity.z) * 3.6, steering };
}

function rowOf(record: readonly Stamp[], time: number, lap: number, distanceM: number, offset: Vec, fade: number): number[] {
  const stamp = stampAt(record, time);
  const pose = poseOf(stamp);
  const stats = motionAt(record, time);
  const values: Record<string, number> = {
    x: pose.position.x + offset.x * fade,
    y: pose.position.y + offset.y * fade,
    z: pose.position.z + offset.z * fade,
    rightX: pose.right.x, rightY: pose.right.y, rightZ: pose.right.z,
    upX: pose.up.x, upY: pose.up.y, upZ: pose.up.z,
    forwardX: pose.forward.x, forwardY: pose.forward.y, forwardZ: pose.forward.z,
    kmh: stats.speedKmh, distance: distanceM, lap,
    wall: 0, boost: boosterState(stamp.status) ? 1 : 0,
    vx: stats.velocity.x, vy: stats.velocity.y, vz: stats.velocity.z,
    steering: stats.steering, motorcyclePresentation: 0,
    wheel0: 0, wheel1: 0, wheel2: 0, wheel3: 0,
    rawSteer: stats.steering, tireTransient: 0,
    boosterState: boosterState(stamp.status),
    forwardSpeed: stats.speedKmh,
    instantAccelerationActive: (stamp.status & 32768) !== 0 ? 1 : 0,
    landingSequence: 0, collisionSequence: 0, collisionStrength: 0,
    visualScaleMode: 0, dualMode: 0,
    scaleX: 1, scaleY: 1, scaleZ: 1,
    draftCharging: 0, draftCharge: 0, draftBurst: 0, draftMultiplier: 1,
    draftCount: 0, draftCooldownMs: 0,
    drifting: (stamp.status & 128) !== 0 ? 1 : 0,
    dualBoosterState: dualBoosterState(stamp.status),
    landingShockStrength: 0,
  };
  return COLUMNS.map(column => finite(values[column] ?? 0, column));
}

interface RaceRacer {
  player: KsvPlayer;
  name: string;
  label: string;
  group: number;
  record: Stamp[];
  distances: number[];
  total: number;
  bestTimeMs?: number;
}

function timeAtDistance(stamps: readonly Stamp[], distances: readonly number[], target: number): number | undefined {
  if (target <= 0) return stamps[0]?.time;
  if (distances[distances.length - 1]! < target) return undefined;
  let low = 0, high = distances.length - 1;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (distances[middle]! >= target) high = middle;
    else low = middle + 1;
  }
  return stamps[low]?.time;
}

interface FinishPlan {
  raceMs: number | null;
  outcome: "finished" | "timeout";
  distance: number;
  target: number;
}

function finishPlans(racers: readonly RaceRacer[], durationMs: number): Map<number, FinishPlan> {
  const plans = new Map<number, FinishPlan>();
  const byGroup = new Map<number, number[]>();
  racers.forEach((racer, slot) => {
    const members = byGroup.get(racer.group) ?? [];
    members.push(slot);
    byGroup.set(racer.group, members);
  });
  for (const members of byGroup.values()) {
    const declared = racers[members[0]!]!.bestTimeMs;
    const best = Number.isFinite(declared) && declared! > 0 ? Math.min(durationMs, declared!) : durationMs;
    let target = 0;
    let winner = members[0]!;
    if (Number.isFinite(declared) && declared! > 0) {
      const tick = COUNTDOWN_STAMPS + best / 100;
      let farthest = -1;
      for (const slot of members) {
        const racer = racers[slot]!;
        const covered = distanceAt(racer.record, racer.distances, tick);
        if (covered > farthest) {
          farthest = covered;
          winner = slot;
        }
      }
      target = Math.max(0, farthest);
    } else {
      let farthest = -1;
      for (const slot of members) {
        const racer = racers[slot]!;
        if (racer.total > farthest) {
          farthest = racer.total;
          winner = slot;
        }
      }
      target = Math.max(0, farthest);
    }
    for (const slot of members) {
      const racer = racers[slot]!;
      if (slot === winner) {
        plans.set(slot, { raceMs: Math.min(durationMs, best), outcome: "finished",
          distance: racer.total, target });
        continue;
      }
      const crossing = timeAtDistance(racer.record, racer.distances, target);
      if (crossing === undefined) {
        plans.set(slot, { raceMs: null, outcome: "timeout", distance: racer.total, target });
      } else {
        const raceMs = clamp(Math.max(best, (crossing - COUNTDOWN_STAMPS) * 100), 0, durationMs);
        plans.set(slot, { raceMs, outcome: "finished", distance: racer.total, target });
      }
    }
  }
  return plans;
}

export function toRace(first: KsvRecording, racers: readonly RaceRacer[],
  options: Required<Pick<MergeOptions, "laps">> & MergeOptions,
  labels: readonly string[], bestTimeMs: number): Record<string, unknown> {
  const records = racers.map(racer => racer.record);
  const starts = records.map(record => poseOf(record[0]!).position);
  const offsets = records.map(() => ({ x: 0, y: 0, z: 0 }));
  const recorded = Math.max(...records.map(record => record[record.length - 1]!.time)) - COUNTDOWN_STAMPS;
  if (recorded < 1) fail("合并后的比赛没有可播放时间。");
  // A recording ends on its last 100 ms stamp, a stamp or two before the finish time it declares. The race lasts
  // until the slowest declared finish, so every racer shows its own time and not the moment its stamps ran out
  // (which made close records tie, and a single record finish early). Karts hold their last pose meanwhile.
  // A declared time further past the stamps than that does not describe this recording and stays clipped.
  const declared = Math.max(0, ...racers.map(racer =>
    Number.isFinite(racer.bestTimeMs) && racer.bestTimeMs! > 0 ? Math.ceil(racer.bestTimeMs! / 100) : 0));
  const duration = Math.max(recorded, Math.min(declared, recorded + FINISH_GRACE_STAMPS));
  const ticks = Math.min(0x7fffffff, Math.floor(duration));
  const durationMs = duration * 100;
  const plans = finishPlans(racers, durationMs);
  const lapMeters = racers.map((racer, slot) => {
    const target = plans.get(slot)?.target ?? racer.total;
    return target > 0 ? target / options.laps : racer.total / options.laps;
  });
  const frames: Array<{ tick: number; cars: number[][] }> = [];
  for (let tick = 0; tick <= ticks; tick += 1) {
    const cars = records.map((record, index) => {
      const distanceM = distanceAt(record, racers[index]!.distances, tick + COUNTDOWN_STAMPS);
      const lap = Math.max(1, Math.min(options.laps, lapMeters[index]! > 0
        ? 1 + Math.floor(distanceM / lapMeters[index]!) : 1));
      const fade = clamp(1 - tick / 15, 0, 1);
      return rowOf(record, tick + COUNTDOWN_STAMPS, lap, distanceM, offsets[index]!, fade);
    });
    frames.push({ tick, cars });
  }
  const standings = racers.map((racer, slot) => {
    const plan = plans.get(slot)!;
    return { slot, rank: 0, outcome: plan.outcome, raceMs: plan.raceMs,
      distance: plan.distance, lap: plan.outcome === "finished" ? options.laps : 1 };
  }).sort((a, b) => a.raceMs === null && b.raceMs === null ? b.distance - a.distance || a.slot - b.slot
    : a.raceMs === null ? 1 : b.raceMs === null ? -1 : a.raceMs - b.raceMs || a.slot - b.slot)
    .map((row, index) => ({ ...row, rank: index + 1 }));
  const participants = racers.map((racer, slot) => ({
    slot,
    id: `ksv-${slot + 1}`,
    name: racer.name,
    kart: { id: racer.player.equipment.kart,
      name: options.kartName ?? kartTitle(racer.player.equipment.kart) },
    character: { id: racer.player.equipment.character },
    model: { source: racer.label, sha256: "" },
  }));
  const trackId = first.trackName;
  const draft = { enabled: false, chargeMs: 2500, cooldownMs: 3000, durationMs: 0, accelerationMultiplier: 1 };
  const firstRacer = racers[0]!;
  const race = {
    format: FORMAT,
    version: VERSION,
    metadata: {
      track: { id: trackId, name: options.trackName ?? trackId, asset: trackAssetPath(trackId) },
      laps: options.laps,
      tickMs: 100,
      ticks,
      presentationOffsetMs: 10480,
      audio: { collisionEvents: false },
      kart: { id: firstRacer.player.equipment.kart,
        name: options.kartName ?? kartTitle(firstRacer.player.equipment.kart), chargeBoostBySpeed: 350 },
      rules: { collisions: false, collisionBalance: "neutral", slipstream: draft, catchup: false, chargerCatchup: false },
      replay: { source: "dual-ksv", inputs: labels,
        participantCount: racers.length, mergedBestTimeMs: bestTimeMs },
    },
    participants,
    state: { columns: [...COLUMNS] },
    frames,
    standings,
    events: [],
    provenance: { source: "ksv-merge", inputs: labels,
      startPositions: starts, participantCount: racers.length },
    statistics: { contacts: 0, wallSeconds: 0 },
    experimental: true,
    opponentObservations: false,
    training: false,
  };
  readRace(race);
  return race;
}

function summaryInput(name: string, recording: KsvRecording, names: readonly string[],
  stamps: readonly Stamp[][]): Record<string, unknown> {
  return {
    name,
    playerName: names[0]!,
    playerCount: recording.players.length,
    recordCount: recording.records.length,
    kart: recording.players[0]!.equipment.kart,
    character: recording.players[0]!.equipment.character,
    stamps: stamps.reduce((total, record) => total + record.length, 0),
    bestTimeMs: positiveBest(recording) ?? null,
    movingIndex: movingIndex(recording.records[0]!.stamps as Stamp[]),
    participants: names.map((playerName, index) => ({
      name: playerName,
      startSlot: recording.players[index]!.equipment.startSlot,
      kart: recording.players[index]!.equipment.kart,
      character: recording.players[index]!.equipment.character,
      stamps: stamps[index]!.length,
      movingIndex: movingIndex(recording.records[index]!.stamps as Stamp[]),
    })),
  };
}

export function mergeKsv(files: readonly InputFile[], options: MergeOptions = {}): MergeResult {
  if (files.length < 1) fail("请至少上传一份 KSV。");
  const decoded = files.map(file => decode(file.bytes));
  decoded.forEach((recording, index) => validateRecording(recording, files[index]!.name));
  const recordings = options.kart === undefined ? decoded : decoded.map(recording => ({
    ...recording,
    players: recording.players.map(player => ({
      ...player,
      equipment: { ...player.equipment, kart: options.kart! },
    })),
  }));
  sameTrack(recordings, files.map(file => file.name));
  const count = sumPlayers(recordings);
  ensureWithinMergedLimit(count);
  const laps = Math.max(1, Math.min(20, Math.trunc(options.laps ?? 2)));
  const settings = { ...options, laps };
  const inputNames = playerNameOverrides(recordings, files, options);
  const alignedStamps = recordings.map((recording, group) =>
    recording.records.map((record, index) =>
      alignRecord(record.stamps as Stamp[], inputNames[group]![index]!)));
  const mergedRecording = mergeRecording(recordings, alignedStamps, settings, inputNames);
  const first = recordings[0]!;
  const merged = encodeKsvFile(mergedRecording, ghostZCeiling(first.trackName), ksvCompression);

  // Decode the bytes we are about to give the user: the release encoder is the
  // only authority on the name hash, checksum and frame packing.
  const checked = decode(merged);
  if (checked.players.length !== count || checked.records.length !== count) {
    fail("合并后的 KSV 回读校验失败。");
  }
  if (checked.trackName.toLowerCase() !== first.trackName.toLowerCase()) fail("合并后的 KSV 赛道信息不一致。");
  const expectedStamps = alignedStamps.flat();
  if (checked.records.some((record, index) => record.stamps.length !== expectedStamps[index]!.length)) {
    fail("合并后的 KSV 帧数不一致。");
  }
  if (checked.players.some((player, index) => player.equipment.startSlot !== index)) {
    fail("合并后的 KSV 起跑位不正确。");
  }

  const racers: RaceRacer[] = [];
  recordings.forEach((recording, group) => {
    recording.records.forEach((_record, index) => {
      const stamps = alignedStamps[group]![index]!;
      const distances = cumulativeDistances(stamps);
      racers.push({
        player: recording.players[index]!, name: inputNames[group]![index]!, label: files[group]!.name,
        group, record: stamps, distances,
        total: distances[distances.length - 1]!, bestTimeMs: positiveBest(recording),
      });
    });
  });
  const labels = files.map(file => file.name);
  const race = toRace(first, racers, settings, labels, mergedRecording.bestTimeMs);
  const durationMs = (Math.max(...expectedStamps.map(stamps =>
    stamps[stamps.length - 1]!.time)) - COUNTDOWN_STAMPS) * 100;
  const summary = {
    ok: true,
    trackName: first.trackName,
    displayName: settings.trackName ?? first.trackName,
    laps,
    bestTimeMs: mergedRecording.bestTimeMs,
    durationMs,
    startSlots: Array.from({ length: count }, (_, index) => index),
    inputs: recordings.map((recording, group) =>
      summaryInput(files[group]!.name, recording, inputNames[group]!, alignedStamps[group]!)),
    output: { players: checked.players.length, records: checked.records.length,
      stamps: checked.records.map(record => record.stamps.length),
      raceTicks: (race.metadata as { ticks: number }).ticks },
  };
  return { merged, race, summary };
}

export function inspectKsv(file: InputFile): Record<string, unknown> {
  const recording = decode(file.bytes);
  validateRecording(recording, file.name);
  const stamps = recording.records.map(record => record.stamps as Stamp[]);
  return {
    ok: true,
    name: file.name,
    trackName: recording.trackName,
    playerName: recording.players[0]!.playerName,
    playerCount: recording.players.length,
    recordCount: recording.records.length,
    kart: recording.players[0]!.equipment.kart,
    character: recording.players[0]!.equipment.character,
    bestTimeMs: positiveBest(recording) ?? null,
    stamps: stamps.reduce((total, record) => total + record.length, 0),
    movingIndex: movingIndex(stamps[0]!),
    lastTime: stamps[0]![stamps[0]!.length - 1]?.time ?? 0,
    participants: recording.players.map((player, index) => ({
      name: player.playerName,
      startSlot: player.equipment.startSlot,
      kart: player.equipment.kart,
      character: player.equipment.character,
      stamps: stamps[index]!.length,
      movingIndex: movingIndex(stamps[index]!),
      lastTime: stamps[index]![stamps[index]!.length - 1]?.time ?? 0,
    })),
  };
}

interface ParsedArgs {
  values: Record<string, string>;
  inputs: string[];
  labels: string[];
  players: string[];
}

function parseArgs(argv: string[]): ParsedArgs {
  const result: ParsedArgs = { values: {}, inputs: [], labels: [], players: [] };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index]!;
    if (!arg.startsWith("--")) fail(`无法识别参数 ${arg}`);
    const key = arg.slice(2);
    const value = argv[index + 1];
    if (!value || value.startsWith("--")) fail(`参数 --${key} 缺少值`);
    if (key === "input") result.inputs.push(value);
    else if (key === "label") result.labels.push(value);
    else if (key === "player") result.players.push(value);
    else result.values[key] = value;
    index += 1;
  }
  return result;
}

function main(): void {
  const args = parseArgs(process.argv.slice(2));
  const inspect = args.values.inspect;
  if (inspect) {
    console.log(JSON.stringify(inspectKsv({ name: args.values["inspect-label"] ?? inspect,
      bytes: readFileSync(inspect) })));
    return;
  }
  let paths = args.inputs;
  let labels = args.labels;
  if (!paths.length && args.values.first && args.values.second) {
    paths = [args.values.first, args.values.second];
    labels = [
      args.values["first-label"] ?? basename(paths[0]!),
      args.values["second-label"] ?? basename(paths[1]!),
    ];
  }
  if (!paths.length) fail("请至少传入一份 KSV（--input）。");
  if (!labels.length) labels = paths.map(path => basename(path));
  if (labels.length !== paths.length) fail("--label 的数量必须与 --input 一致。");
  for (const key of ["ksv", "race", "summary"]) {
    if (!args.values[key]) fail(`缺少 --${key}`);
  }
  const laps = args.values.laps === undefined ? 2 : Number(args.values.laps);
  if (!Number.isInteger(laps) || laps < 1 || laps > 20) fail("--laps 必须是 1–20 的整数。");
  const kart = args.values.kart === undefined ? undefined : Number(args.values.kart);
  if (kart !== undefined && (!Number.isInteger(kart) || kart < 0)) fail("--kart 必须是 0 或正整数。");
  const result = mergeKsv(paths.map((path, index) => ({
    name: labels[index]!, bytes: readFileSync(path),
  })), {
    laps, trackName: args.values["track-name"], kartName: args.values["kart-name"], kart,
    playerOverrides: args.players.length ? args.players : undefined,
    player1: args.values.player1, player2: args.values.player2,
  });
  writeFileSync(args.values.ksv!, result.merged);
  writeFileSync(args.values.race!, JSON.stringify(result.race));
  writeFileSync(args.values.summary!, JSON.stringify(result.summary));
  console.log(JSON.stringify(result.summary));
}

if (process.argv[1]?.endsWith("ksv-merge.mjs")) {
  try {
    main();
  } catch (error) {
    console.error(error instanceof Error ? error.message : String(error));
    process.exit(1);
  }
}
