/** A compact reference run exported by webclone/rl/ksv_reference.py. */

export const KSV_REFERENCE_FORMAT = "kart-ksv-reference-v1";

export interface KsvReferenceData {
  format: string;
  track: string;
  source?: string;
  timeMs: number;
  firstMoveMs?: number;
  finishProgress: number;
  finishSpeed: number;
  stampCount?: number;
  /** [race time in ms, route progress in metres], one entry per 100 ms. */
  samples: number[][];
  /** [route progress, x, z] every couple of metres. */
  line: number[][];
  /**
   * Clean moments of the run a practice episode can begin in:
   * [route progress, x, height, z, forward x, forward z, speed m/s, section, lap].
   * Absent in references made before practice starts existed.
   */
  starts?: number[][];
}

/** One moment of the reference run: where the kart was, which way it went and how fast. */
export interface KsvStart {
  progress: number; x: number; y: number; z: number;
  fx: number; fz: number; speed: number; section: number; lap: number;
}

function finite(value: unknown, name: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) throw new Error(`KSV reference ${name} is not a number`);
  return value;
}

export class KsvReference {
  readonly track: string;
  readonly timeMs: number;
  readonly finishProgress: number;
  readonly finishSpeed: number;
  private readonly times: Float64Array;
  private readonly progress: Float64Array;
  private readonly lineProgress: Float64Array;
  private readonly lineX: Float64Array;
  private readonly lineZ: Float64Array;
  /** Moments a practice episode can begin in (empty for an older reference). */
  readonly starts: KsvStart[] = [];
  /** Progress spans where the line jumps or freezes: a shortcut join, not drivable road. */
  private readonly gapSpans: [number, number][] = [];

  constructor(data: KsvReferenceData) {
    if (!data || data.format !== KSV_REFERENCE_FORMAT) throw new Error("KSV reference has an unknown format");
    if (typeof data.track !== "string" || !data.track) throw new Error("KSV reference has no track");
    if (!Array.isArray(data.samples) || data.samples.length < 2) throw new Error("KSV reference has no time samples");
    if (!Array.isArray(data.line) || data.line.length < 2) throw new Error("KSV reference has no route line");
    this.track = data.track;
    this.timeMs = finite(data.timeMs, "timeMs");
    this.finishProgress = finite(data.finishProgress, "finishProgress");
    this.finishSpeed = finite(data.finishSpeed, "finishSpeed");
    if (this.timeMs <= 0 || this.finishProgress <= 0 || this.finishSpeed < 0)
      throw new Error("KSV reference values are out of range");

    this.times = new Float64Array(data.samples.length);
    this.progress = new Float64Array(data.samples.length);
    for (let i = 0; i < data.samples.length; i++) {
      const row = data.samples[i]!;
      if (!Array.isArray(row) || row.length < 2) throw new Error(`KSV reference sample ${i} is invalid`);
      this.times[i] = finite(row[0], `sample ${i} time`);
      this.progress[i] = Math.max(0, finite(row[1], `sample ${i} progress`));
      if (i && this.times[i]! < this.times[i - 1]!)
        throw new Error("KSV reference times are not sorted");
    }
    if (this.progress[0]! !== 0) throw new Error("KSV reference must start at progress 0");

    this.lineProgress = new Float64Array(data.line.length);
    this.lineX = new Float64Array(data.line.length);
    this.lineZ = new Float64Array(data.line.length);
    for (let i = 0; i < data.line.length; i++) {
      const row = data.line[i]!;
      if (!Array.isArray(row) || row.length < 3) throw new Error(`KSV reference line point ${i} is invalid`);
      this.lineProgress[i] = finite(row[0], `line ${i} progress`);
      this.lineX[i] = finite(row[1], `line ${i} x`);
      this.lineZ[i] = finite(row[2], `line ${i} z`);
    }
    for (const [i, row] of (Array.isArray(data.starts) ? data.starts : []).entries()) {
      if (!Array.isArray(row) || row.length < 9) throw new Error(`KSV reference start ${i} is invalid`);
      const [progress, x, y, z, fx, fz, speed, section, lap] = row.map((value, k) => finite(value, `start ${i} field ${k}`));
      const length = Math.hypot(fx!, fz!);
      if (!(length > 0.5) || !(speed! > 0) || !Number.isInteger(section) || section! < 0 || !Number.isInteger(lap) || lap! < 1)
        throw new Error(`KSV reference start ${i} is out of range`);
      this.starts.push({ progress: progress!, x: x!, y: y!, z: z!, fx: fx! / length, fz: fz! / length,
        speed: speed!, section: section!, lap: lap! });
    }
    // The route progress jumps when a shortcut rejoins the main loop, so the
    // stored line jumps tens of metres between two points two metres apart.
    // Those segments are not road; following them would drive into the gap.
    // The jump is usually surrounded by a stretch where the recorded position
    // stays on one point while progress keeps counting (the shortcut is being
    // credited).  Those frozen stretches are just as undrivable as the jump,
    // so the span grows until the line moves like real road again.  A line
    // sampled every two metres of progress moves about two metres per point;
    // a quarter of that is a parked reference, not a slow corner.
    const spans: [number, number][] = [];
    for (let i = 0; i + 1 < this.lineProgress.length; i++) {
      if (Math.hypot(this.lineX[i + 1]! - this.lineX[i]!, this.lineZ[i + 1]! - this.lineZ[i]!) > 8) {
        let start = i, end = i + 1;
        while (start > 0 &&
               Math.hypot(this.lineX[start]! - this.lineX[start - 1]!, this.lineZ[start]! - this.lineZ[start - 1]!) < 0.5) {
          start--;
        }
        while (end + 1 < this.lineProgress.length &&
               Math.hypot(this.lineX[end + 1]! - this.lineX[end]!, this.lineZ[end + 1]! - this.lineZ[end]!) < 0.5) {
          end++;
        }
        spans.push([this.lineProgress[start]! - 10, this.lineProgress[end]! + 10]);
      }
    }
    // A jump out of a frozen stretch starts its own span ten metres earlier;
    // merge them so the skip range has no one-metre hole at the seam.
    spans.sort((a, b) => a[0] - b[0]);
    for (const span of spans) {
      const last = this.gapSpans[this.gapSpans.length - 1];
      if (last && span[0] <= last[1]) last[1] = Math.max(last[1], span[1]);
      else this.gapSpans.push(span);
    }
  }

  /**
   * Reference route progress at a race-clock time.  The clock is relative to
   * GO, matching env.now - env.startAt.  After the run finishes, the reference
   * keeps moving at its average race pace for the rest of the race.  The pace
   * never freezes, so a policy that is already faster than the KSV keeps
   * earning (or losing) reward in proportion to how much faster it is.
   */
  progressAt(ms: number): number {
    if (ms <= 0) return 0;
    if (ms >= this.timeMs) {
      const extra = (ms - this.timeMs) / 1000;
      return this.finishProgress + this.finishSpeed * extra;
    }
    let lo = 0, hi = this.times.length - 1;
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (this.times[mid]! <= ms) lo = mid;
      else hi = mid;
    }
    const t0 = this.times[lo]!, t1 = this.times[hi]!;
    const p0 = this.progress[lo]!, p1 = this.progress[hi]!;
    if (t1 <= t0) return p1;
    return p0 + (p1 - p0) * ((ms - t0) / (t1 - t0));
  }

  /** Reference position at a route progress, or null once the reference finished. */
  pointAt(progress: number): { x: number; z: number } | null {
    if (progress < 0 || progress > this.finishProgress) return null;
    let lo = 0, hi = this.lineProgress.length - 1;
    if (progress <= this.lineProgress[0]!) return { x: this.lineX[0]!, z: this.lineZ[0]! };
    if (progress >= this.lineProgress[hi]!) return { x: this.lineX[hi]!, z: this.lineZ[hi]! };
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (this.lineProgress[mid]! <= progress) lo = mid;
      else hi = mid;
    }
    const p0 = this.lineProgress[lo]!, p1 = this.lineProgress[hi]!;
    if (p1 <= p0) return { x: this.lineX[hi]!, z: this.lineZ[hi]! };
    const f = (progress - p0) / (p1 - p0);
    return { x: this.lineX[lo]! + (this.lineX[hi]! - this.lineX[lo]!) * f,
             z: this.lineZ[lo]! + (this.lineZ[hi]! - this.lineZ[lo]!) * f };
  }

  /**
   * Race time at which the reference first reached this route progress, or
   * null when the progress is past the recorded finish.  Practice episodes use
   * this to line their own clock up with the ghost passing the same point.
   */
  firstTimeAt(progress: number): number | null {
    if (progress < 0 || progress > this.finishProgress) return null;
    if (progress <= this.progress[0]!) return this.times[0]!;
    let lo = 0, hi = this.progress.length - 1;
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (this.progress[mid]! < progress) lo = mid;
      else hi = mid;
    }
    const p0 = this.progress[lo]!, p1 = this.progress[hi]!;
    const t0 = this.times[lo]!, t1 = this.times[hi]!;
    if (p1 <= p0) return t1;
    return t0 + (t1 - t0) * ((progress - p0) / (p1 - p0));
  }

  /** Lateral distance from (x, z) to the reference line at this progress. */
  distanceAt(progress: number, x: number, z: number): number {
    const point = this.pointAt(progress);
    return point ? Math.hypot(x - point.x, z - point.z) : Infinity;
  }

  /**
   * Lateral distance to the closest reference point within +/- window metres of
   * this progress.  A car that is slightly ahead of the reference is compared
   * with the line just ahead of it instead of the point behind it, so a faster
   * line through a corner is not punished for being early.
   */
  distanceNear(progress: number, x: number, z: number, window: number): number {
    for (const [lo, hi] of this.gapSpans) if (progress >= lo && progress <= hi) return Infinity;
    const lo = progress - window, hi = progress + window;
    let low = 0, high = this.lineProgress.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (this.lineProgress[mid]! < lo) low = mid + 1;
      else high = mid;
    }
    let best = Infinity, seen = false;
    for (let i = low; i < this.lineProgress.length && this.lineProgress[i]! <= hi; i++) {
      seen = true;
      best = Math.min(best, Math.hypot(x - this.lineX[i]!, z - this.lineZ[i]!));
    }
    if (Number.isFinite(best)) return best;
    // No point in the window at all: past the ends of the reference line.
    return seen ? Infinity : this.distanceAt(progress, x, z);
  }
}
