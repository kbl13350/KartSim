// Save a race from the headless engine as a ghost file (.ksv) that the web client imports and plays back
// (ghost menu > "????(.ksv)"). The recorder and the file codec are the client's own. The four small
// conversions below are copied from its bundled code, which only loads inside a browser:
// generated/world.js PL (bodyQuaternion), generated/timeattack.js GD (statusFlags), Ih0 (interpolatePose), xD (encodeStamp).
import { da, O6 } from "./src/generated/formats.js";
import { ksvCompression } from "./src/codecs/ksv-compression";
import { decodeKsvFile } from "./src/game/ghost/ksv-codec";
import { captureGhostRuntime } from "./src/timeattack/ghost-capture";
import { ghostEquipmentFromKsv, type GhostRecordEquipment } from "./src/timeattack/ghost-equipment";
import { GhostPoseRecorder } from "./src/timeattack/ghost-runtime";
import { encodeRunReplay, ghostZCeiling } from "./src/timeattack/ranked-race";

const f = Math.fround;
interface Vec { x: number; y: number; z: number }
interface Pose { timeMs: number; x: number; y: number; z: number; w: number; qx: number; qy: number; qz: number; status: number;
  [key: string]: unknown }

function bodyQuaternion({ right, forward, up }: { right: Vec; forward: Vec; up: Vec }) {
  const m: number[][] = [[right.x, f(-forward.x), up.x], [f(-right.z), forward.z, f(-up.z)], [right.y, f(-forward.y), up.y]];
  const diagonal = [m[0]![0]!, m[1]![1]!, m[2]![2]!], trace = f(f(diagonal[0]! + diagonal[1]!) + diagonal[2]!);
  if (trace > 0) {
    const root = f(Math.sqrt(f(trace + f(1)))), scale = f(f(0.5) / root);
    return { w: f(root * f(0.5)), x: f(f(m[2]![1]! - m[1]![2]!) * scale), y: f(f(m[0]![2]! - m[2]![0]!) * scale),
      z: f(f(m[1]![0]! - m[0]![1]!) * scale) };
  }
  let d = 0;
  if (diagonal[1]! > diagonal[d]!) d = 1;
  if (diagonal[2]! > diagonal[d]!) d = 2;
  const e = (d + 1) % 3, p = (e + 1) % 3;
  const root = f(Math.sqrt(f(f(f(diagonal[d]! - diagonal[e]!) - diagonal[p]!) + f(1)))), scale = f(f(0.5) / root);
  const xyz = [0, 0, 0];
  xyz[d] = f(root * f(0.5));
  xyz[e] = f(f(m[e]![d]! + m[d]![e]!) * scale);
  xyz[p] = f(f(m[p]![d]! + m[d]![p]!) * scale);
  return { w: f(f(m[p]![e]! - m[e]![p]!) * scale), x: xyz[0]!, y: xyz[1]!, z: xyz[2]! };
}

const CAMERA_CODE: Record<number, number> = { 1: 7, 2: 3, 3: 1, 4: 2, 5: 1, 6: 1, 7: 1, 8: 1, 13: 5, 14: 6, 18: 4 };
function statusFlags(stateCode: number, drifting: boolean, action8: number): number {
  return ((CAMERA_CODE[stateCode] ?? 0) & 7) | (drifting ? 128 : 0) | (stateCode === 10 ? 8192 : 0) | (action8 ? 32768 : 0);
}

function interpolatePose(a: Pose, b: Pose, t: number): Pose {
  const flip = da({ w: b.w, x: b.qx, y: b.qy, z: b.qz }, { w: a.w, x: a.qx, y: a.qy, z: a.qz }) < 0;
  const q = O6({ w: flip ? -a.w : a.w, x: flip ? -a.qx : a.qx, y: flip ? -a.qy : a.qy, z: flip ? -a.qz : a.qz },
    { w: b.w, x: b.qx, y: b.qy, z: b.qz }, t);
  const mix = (from: number, to: number) => f(f(f(to - from) * t) + from);
  return { timeMs: b.timeMs, x: mix(a.x, b.x), y: mix(a.y, b.y), z: mix(a.z, b.z), w: q.w, qx: q.x, qy: q.y, qz: q.z, status: b.status };
}

function clamp(value: number, low: number, high: number): number {
  const v = f(value);
  return v > high ? f(high) : v < low ? f(low) : v;
}
const int = (value: number) => Math.trunc(f(value));
function encodeStamp(pose: Pose, zCeiling: number) {
  return { time: Math.trunc((pose.timeMs >>> 0) / 100), x: int(clamp(pose.x, -3000, 3000) * 10), y: int(clamp(pose.y, -3000, 3000) * 10),
    z: int(f(clamp(pose.z, -10, zCeiling) - 590) * 50), w: int(f(pose.w) * 1e4), qx: int(f(pose.qx) * 1e4), qy: int(f(pose.qy) * 1e4),
    qz: int(f(pose.qz) * 1e4), status: pose.status & 65535 };
}

const DRIVER_BITS = 15 << 3, NITRO_END = 4096;

/**
 * The game's own recordings say more in `status` than the web client's recorder writes, and the game animates the
 * driver of a ghost from it. Read off a recording the game made (village_R01_7.ksv):
 * bits 3-6 are the driver's animation, 11 all through a boost of any kind, otherwise 1 or 2 while steering to a side;
 * bit 4096 marks the end of a nitro, from 0.6 s in until the second stage takes over.
 * The game goes by the steering keys, which a ghost does not keep, so the side is taken from where the kart turns.
 */
export function withGameStatus<T extends { time: number; w: number; qx: number; qy: number; qz: number; status: number }>(
  stamps: readonly T[]): T[] {
  const yaw = (s: T) => Math.atan2(2 * (s.w * s.qz + s.qx * s.qy), 1e8 - 2 * (s.qy * s.qy + s.qz * s.qz));
  let nitro = 0;
  return stamps.map((stamp, index) => {
    let status = stamp.status & ~(DRIVER_BITS | NITRO_END);
    nitro = (status & 7) === 1 ? nitro + 1 : 0;
    if (nitro > 6) status |= NITRO_END;
    if ((status & 7) !== 0 || (status & 8192) !== 0) status |= 11 << 3;
    else {
      const before = stamps[Math.max(index - 1, 0)]!, after = stamps[Math.min(index + 1, stamps.length - 1)]!;
      const turn = yaw(after) - yaw(before);
      const rate = Math.atan2(Math.sin(turn), Math.cos(turn)) / (Math.max(after.time - before.time, 1) / 10);
      if (Math.abs(rate) > 0.5) status |= (rate < 0 ? 2 : 1) << 3;
    }
    return { ...stamp, status };
  });
}

/**
 * How long before START the client begins a recording: it samples from the first countdown frame at
 * now - startAt + 7000 (generated/timeattack.js, nG and lf0) and plays ghosts back on the same clock.
 */
export const COUNTDOWN_MS = 7000;

export class GhostRecorder {
  private readonly recorder: GhostPoseRecorder<Pose, unknown>;
  private begun = false;

  constructor(readonly trackId: string) {
    this.recorder = new GhostPoseRecorder<Pose, unknown>(ghostZCeiling(trackId), { interpolatePose, encodeStamp });
  }

  /**
   * Feed the kart as the race goes on (every physics step or two); raceMs counts from START. The first call has to
   * come while the kart still stands on the grid: the client's files begin with the countdown, so the kart is written
   * waiting there for COUNTDOWN_MS and the race follows.
   */
  capture(vehicle: unknown, raceMs: number): void {
    const pose = (timeMs: number) =>
      captureGhostRuntime({ host: { getPhysics: () => vehicle as never } }, timeMs, { bodyQuaternion, statusFlags });
    if (!this.begun) {
      this.begun = true;
      this.recorder.begin(pose(0));
      for (let timeMs = 0; timeMs < COUNTDOWN_MS; timeMs += 100) this.recorder.update(pose(timeMs));
    }
    this.recorder.update(pose(COUNTDOWN_MS + raceMs));
  }

  /**
   * The race as a .ksv file, written the way the client exports its own ghosts. Only the looks (kart, character,
   * paint) and the speed channel are taken from `look`, any ghost file of the game.
   */
  file(look: Uint8Array, elapsedMs: number, playerName: string,
    equipmentOverride: Partial<GhostRecordEquipment> = {}): Uint8Array {
    const source = decodeKsvFile(look, ghostZCeiling(this.trackId), ksvCompression);
    const equipment = { ...ghostEquipmentFromKsv(source.players[0]!.equipment as never, playerName), ...equipmentOverride };
    const record = this.recorder.finish() as unknown as { stamps: ReturnType<typeof encodeStamp>[] };
    return encodeRunReplay({ record: { ...record, stamps: withGameStatus(record.stamps) } as never }, equipment as never, this.trackId,
      Math.round(elapsedMs), source.speed ?? 7);
  }
}
