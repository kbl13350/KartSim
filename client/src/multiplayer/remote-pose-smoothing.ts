/**
 * Not in the release: smooths the drawn pose of a remote kart.
 *
 * The release (and `RemoteMotionPredictor`, which matches it) re-anchors a
 * remote kart on every 64 ms motion packet: the kart jumps to the packet's
 * position and the prediction restarts from there. Every prediction error —
 * a turn or drift between packets, a clock offset between the two clients,
 * one-way latency jitter — therefore shows as a jump at each packet, and the
 * jump grows with speed (≈ speed × timing error), which players see as other
 * karts flickering back and forth at high speed.
 *
 * The smoother keeps the collision prediction untouched. At a re-anchor it
 * measures the offset between where the kart was drawn (advanced by its
 * velocity) and the new prediction, then bleeds that offset out over the next
 * ~100–300 ms so the drawn kart glides onto the prediction instead of jumping.
 * Race packets themselves tell us whether the kart warped. A prediction
 * racing on past a wall can be far from the next prediction after a bounce,
 * even when the two sampled positions are only centimetres apart.
 */
import { matrixFromQuaternion, quaternionFromMatrix,
  type Quaternion } from "../driving/orientation-math";
import type { RailMatrix } from "../driving/rail-frame";
import { REMOTE_EXTRAPOLATION_LIMIT_MS } from "./remote-motion";

type Vector = [number, number, number];

export interface RawRemotePose {
  position: Vector;
  rotation: RailMatrix;
  velocity: Vector;
}

export interface SmoothedRemotePose {
  position: Vector;
  rotation: RailMatrix;
}

interface RaceSample {
  position: Vector;
  linearVelocity: Vector;
  resetStartedAt?: number;
}

/**
 * Metres, on top of what the kart can drive between two packets: a larger
 * correction is a teleport (reset, warp) and is not blended.
 */
export const SNAP_DISTANCE = 8;
/** After a longer silence the kart may be anywhere: gliding there would only sweep it through the scenery. */
export const MAX_PREDICTED_MS = 1_000;
// Keep a moving picture through a two-second outage. The integral of the
// quadratic decay adds at most 800 ms of horizontal travel, never physics.
const COAST_MS = 2400;
const COAST_END_MS = REMOTE_EXTRAPOLATION_LIMIT_MS + COAST_MS;
/** Radians: a larger rotation correction is shown at once. */
export const SNAP_ANGLE = Math.PI / 2;
/** The offset bleeds out over the packet gap, within these bounds (ms). */
export const MIN_BLEND_MS = 100;
export const MAX_BLEND_MS = 300;
/** Metres per second: a large offset takes longer than the packet gap, up to MAX_BLEND_MS. */
export const BLEND_SPEED = 40;
/** After a longer outage, allow extra time instead of rushing across the track in 300 ms. */
const MAX_BLEND_SPEED = 60;

const IDENTITY: Quaternion = { w: 1, x: 0, y: 0, z: 0 };

const add = (left: Vector, right: Vector): Vector =>
  [left[0] + right[0], left[1] + right[1], left[2] + right[2]];
const sub = (left: Vector, right: Vector): Vector =>
  [left[0] - right[0], left[1] - right[1], left[2] - right[2]];
const scale = (vector: Vector, factor: number): Vector =>
  [vector[0] * factor, vector[1] * factor, vector[2] * factor];
const length = (vector: Vector): number => Math.hypot(vector[0], vector[1], vector[2]);
const dot = (a: Vector, b: Vector): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

function coast(pose: RawRemotePose, ageMs: number): RawRemotePose {
  // Wire coordinates have z up. Neither gravity nor spin runs past the horizon.
  // Integrate (1-u)^2 from the frozen pose, independent of display frame rate.
  const left = Math.max(0, (COAST_END_MS - ageMs) / COAST_MS);
  const seconds = COAST_MS / 3000 * (1 - left ** 3);
  const [vx, vy] = pose.velocity;
  return {
    position: [pose.position[0] + vx * seconds, pose.position[1] + vy * seconds, pose.position[2]],
    rotation: pose.rotation,
    velocity: [vx * left * left, vy * left * left, 0],
  };
}

function multiply(left: Quaternion, right: Quaternion): Quaternion {
  return {
    w: left.w * right.w - left.x * right.x - left.y * right.y - left.z * right.z,
    x: left.w * right.x + left.x * right.w + left.y * right.z - left.z * right.y,
    y: left.w * right.y - left.x * right.z + left.y * right.w + left.z * right.x,
    z: left.w * right.z + left.x * right.y - left.y * right.x + left.z * right.w,
  };
}

const conjugate = (q: Quaternion): Quaternion => ({ w: q.w, x: -q.x, y: -q.y, z: -q.z });

function normalize(q: Quaternion): Quaternion {
  const norm = Math.hypot(q.w, q.x, q.y, q.z);
  if (!(norm > 0) || !Number.isFinite(norm)) return { ...IDENTITY };
  const sign = q.w < 0 ? -1 / norm : 1 / norm;
  return { w: q.w * sign, x: q.x * sign, y: q.y * sign, z: q.z * sign };
}

/** The rotation angle (radians, 0..π) of a normalized quaternion with w ≥ 0. */
function rotationAngle(q: Quaternion): number {
  return 2 * Math.acos(Math.min(1, Math.max(-1, q.w)));
}

/** The same axis with the angle scaled by `fraction` (0..1). */
function scaleRotation(q: Quaternion, fraction: number): Quaternion {
  const angle = rotationAngle(q);
  const sinHalf = Math.sin(angle / 2);
  if (angle < 1e-6 || sinHalf < 1e-9) return { ...IDENTITY };
  const half = (angle * fraction) / 2;
  const factor = Math.sin(half) / sinHalf;
  return { w: Math.cos(half), x: q.x * factor, y: q.y * factor, z: q.z * factor };
}

export class RemotePoseSmoother {
  private offset: Vector = [0, 0, 0];
  private twist: Quaternion = { ...IDENTITY };
  private remainingMs = 0;
  private lastTick?: number;
  private lastReanchorTick?: number;
  private lastSampleTick?: number;
  private lastSample?: RaceSample;
  private last?: { displayed: SmoothedRemotePose; velocity: Vector };
  /** The pose to draw after the latest `observe`; undefined before any pose. */
  displayed?: SmoothedRemotePose;

  /** Whether a correction is still being blended out. */
  get blending(): boolean { return this.remainingMs > 0; }

  /**
   * Called once per frame after the predictor advanced to `nowTick`.
   * `reanchored` says the predictor restarted from a new packet this frame;
   * `passthrough` skips blending. The optional road constraint is applied
   * before remembering the displayed pose, so a corrected landing cannot
   * carry an underground offset into the next packet's blend.
   * `predictedMs` is how long the previous packet was the only news of the kart;
   * `sample` is the actual race packet before any prediction. Its age is
   * measured from the mapped simulation tick, including time in transit.
   */
  observe(raw: RawRemotePose | undefined, nowTick: number, reanchored: boolean,
    passthrough = false,
    constrain?: (pose: SmoothedRemotePose) => SmoothedRemotePose,
    predictedMs = 0, sample?: RaceSample, ageMs = 0): SmoothedRemotePose | undefined {
    if (!raw || passthrough) {
      this.reset();
      this.displayed = raw ? { position: raw.position, rotation: raw.rotation } : undefined;
      if (this.displayed && constrain) this.displayed = constrain(this.displayed);
      return this.displayed;
    }
    if (sample && ageMs > REMOTE_EXTRAPOLATION_LIMIT_MS && sample.resetStartedAt === undefined) {
      raw = coast(raw, ageMs);
    }
    const dt = this.lastTick === undefined ? 0 : Math.max(0, nowTick - this.lastTick);
    // At 15 fps every frame can contain a packet. The previous correction
    // must still advance, without spending this frame's time on the new one.
    const keep = this.remainingMs > 0 ? Math.max(0, 1 - dt / this.remainingMs) : 1;
    if (reanchored) {
      const sampleTick = nowTick - ageMs;
      if (this.last) {
        const { displayed, velocity } = this.last;
        // After a rebound the target is already behind us. Using the old
        // velocity or the previous correction pushes one more frame into the wall.
        const rebound = sample && dot(velocity, velocity) > 0 && dot(velocity, raw.velocity) <= 0 &&
          dot(velocity, sub(raw.position, displayed.position)) <= 0;
        const expected = add(displayed.position, scale(rebound ? raw.velocity : velocity, dt / 1000));
        const offset = sub(expected, raw.position);
        const twist = normalize(multiply(quaternionFromMatrix(this.last.displayed.rotation),
          conjugate(quaternionFromMatrix(raw.rotation))));
        const gap = nowTick - (this.lastReanchorTick ?? nowTick);
        const previous = this.lastSample;
        const moved = sample && previous ? length(sub(sample.position, previous.position))
          : length(sub(offset, this.offset));
        // Real racers keep driving after our picture stops. Compare the time
        // between the two samples, independent of rendering and delivery delay.
        const travelMs = sample && previous && this.lastSampleTick !== undefined
          ? Math.max(0, sampleTick - this.lastSampleTick) : Math.min(predictedMs, MAX_PREDICTED_MS);
        const reach = SNAP_DISTANCE + travelMs / 1000 *
          Math.max(length(previous?.linearVelocity ?? this.last.velocity),
            length(sample?.linearVelocity ?? raw.velocity));
        // The marker can stay on for two seconds, including resumed driving.
        const reset = sample?.resetStartedAt !== undefined &&
          (previous?.resetStartedAt !== sample.resetStartedAt || moved > SNAP_DISTANCE);
        // A paused client had no intervening pictures. Advancing the old
        // velocity for the whole pause could put it hundreds of metres ahead.
        if (dt > MAX_BLEND_MS || reset || moved > reach ||
            offset.some(value => !Number.isFinite(value))) {
          this.clearOffset();
        } else {
          this.offset = rebound ? offset : sub(offset, scale(this.offset, 1 - keep));
          // A spin can require an instant heading change without a position jump.
          this.twist = rotationAngle(twist) > SNAP_ANGLE ? IDENTITY :
            normalize(multiply(conjugate(scaleRotation(this.twist, 1 - keep)), twist));
          const distance = length(this.offset);
          this.remainingMs = Math.max(distance / MAX_BLEND_SPEED * 1000,
            Math.min(MAX_BLEND_MS, Math.max(MIN_BLEND_MS, gap, distance / BLEND_SPEED * 1000)));
        }
      }
      this.lastReanchorTick = nowTick;
      this.lastSampleTick = sampleTick;
      this.lastSample = sample;
    } else if (this.remainingMs > 0 && dt > 0) {
      this.remainingMs = Math.max(0, this.remainingMs - dt);
      if (this.remainingMs === 0 || keep === 0) this.clearOffset();
      else {
        this.offset = scale(this.offset, keep);
        this.twist = scaleRotation(this.twist, keep);
      }
    }
    this.lastTick = nowTick;
    this.displayed = this.remainingMs > 0
      ? {
        position: add(raw.position, this.offset),
        rotation: matrixFromQuaternion(normalize(multiply(this.twist,
          quaternionFromMatrix(raw.rotation)))),
      }
      : { position: raw.position, rotation: raw.rotation };
    if (constrain) {
      this.displayed = constrain(this.displayed);
      if (this.remainingMs > 0) {
        this.offset = sub(this.displayed.position, raw.position);
        this.twist = normalize(multiply(quaternionFromMatrix(this.displayed.rotation),
          conjugate(quaternionFromMatrix(raw.rotation))));
      }
    }
    this.last = { displayed: this.displayed, velocity: raw.velocity };
    return this.displayed;
  }

  private clearOffset(): void {
    this.offset = [0, 0, 0];
    this.twist = { ...IDENTITY };
    this.remainingMs = 0;
  }

  reset(): void {
    this.clearOffset();
    this.lastTick = undefined;
    this.lastReanchorTick = undefined;
    this.lastSampleTick = undefined;
    this.lastSample = undefined;
    this.last = undefined;
    this.displayed = undefined;
  }
}
