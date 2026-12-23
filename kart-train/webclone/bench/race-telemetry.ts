// 驾驶体检: what a race looked like, in numbers a person can compare between two models. Counted by the
// environment while a timed race runs; nothing here is rewarded. Keep TELEMETRY_FIELDS and
// webclone/rl/train.py TELEMETRY_FIELDS in the same order (test_telemetry.py compares them).

export const TELEMETRY_FIELDS = [
  "boost_pct",   // share of the race spent in a booster (加速器 / 变形加速), percent
  "dual_pct",    // share of the race spent in the dual booster (状态 10), percent
  "wall_kmh",    // km/h lost in wall contacts, summed over the race
  "slow_s",      // seconds driven below 60% of this race's own median speed, after the first 5 s
  "path_ratio",  // distance actually driven / distance along the route's gates (smaller = a shorter line; below 1 is normal)
  "start_s",     // seconds from START to the first 200 m of the route (-1 when the race did not start there)
  "start_boost", // 1 when the start booster (起步加速) fired
  "drifts",      // number of drifts
  "drift_s",     // mean length of a drift in seconds
  "full_s",      // seconds with every booster slot full: gauge collected then is thrown away
  "cut_s",       // seconds of booster given up by ending one early (letting go of 前进)
  "top_kmh",     // highest speed
  "avg_kmh",     // mean speed
  "links",       // Link starts: drifts begun with 前进 held down while the 小喷 of the drift before was still waiting (no-link.ts)
] as const;

export interface TelemetrySample {
  /** Physics ticks (16 ms) this decision covered. */
  ticks: number;
  physicsState: number;
  /** Speed when the decision began and when it ended. */
  speedBeforeKmh: number; speedKmh: number;
  wall: boolean; drifting: boolean;
  boosters: number; boosterCapacity: number;
  /** Seconds the running booster still had when the decision ended. */
  boostTimeS: number;
  /** Metres along the route since the episode began, and race time. */
  progressM: number; raceMs: number;
  official: boolean;
  /** The decision began a drift that is a Link start (no-link.ts). */
  linked?: boolean;
}

const TICK_S = 0.016, SPEED_BIN_KMH = 4, SPEED_BINS = 160;
const START_M = 200, SETTLED_MS = 5000;
const boosting = (state: number) => state === 3 || state === 4 || state === 10;

export class RaceTelemetry {
  private ticks = 0; private boostTicks = 0; private dualTicks = 0; private fullTicks = 0;
  private wallKmh = 0; private distance = 0; private speedSum = 0; private top = 0;
  private startS = -1; private startBoost = 0;
  private drifts = 0; private driftTicks = 0; private wasDrifting = false;
  private cutS = 0; private lastState = 0; private lastBoostTimeS = 0;
  private progress = 0; private links = 0;
  private readonly speeds = new Float64Array(SPEED_BINS);

  reset(): void {
    this.ticks = this.boostTicks = this.dualTicks = this.fullTicks = 0;
    this.wallKmh = this.distance = this.speedSum = this.top = 0;
    this.startS = -1; this.startBoost = 0;
    this.drifts = this.driftTicks = 0; this.wasDrifting = false;
    this.cutS = 0; this.lastState = 0; this.lastBoostTimeS = 0;
    this.progress = 0; this.links = 0;
    this.speeds.fill(0);
  }

  update(sample: TelemetrySample): void {
    const { ticks, physicsState: state } = sample, seconds = ticks * TICK_S;
    this.ticks += ticks;
    if (boosting(state)) this.boostTicks += ticks;
    if (state === 10) this.dualTicks += ticks;
    if (sample.boosterCapacity > 0 && sample.boosters >= sample.boosterCapacity) this.fullTicks += ticks;
    if (sample.wall) this.wallKmh += Math.max(0, sample.speedBeforeKmh - sample.speedKmh);
    // Mean of the two ends of the decision: close enough to the path length at 16–64 ms per decision.
    const speed = Math.max(0, (sample.speedBeforeKmh + sample.speedKmh) / 2);
    this.distance += speed / 3.6 * seconds;
    this.speedSum += speed * ticks;
    this.top = Math.max(this.top, sample.speedKmh);
    if (sample.raceMs > SETTLED_MS)
      this.speeds[Math.min(SPEED_BINS - 1, Math.floor(sample.speedKmh / SPEED_BIN_KMH))]! += ticks;
    if (sample.official) {
      if (state === 1) this.startBoost = 1;
      if (this.startS < 0 && sample.progressM >= START_M) this.startS = sample.raceMs / 1000;
    }
    if (sample.drifting) {
      this.driftTicks += ticks;
      if (!this.wasDrifting) this.drifts++;
    }
    this.wasDrifting = sample.drifting;
    // A booster that stops with time left was cut short; one decision of slack covers its natural end.
    if (boosting(this.lastState) && !boosting(state) && this.lastBoostTimeS > seconds * 1.5)
      this.cutS += this.lastBoostTimeS - seconds;
    this.lastState = state; this.lastBoostTimeS = sample.boostTimeS;
    this.progress = sample.progressM;
    if (sample.linked) this.links++;
  }

  /** Values in the order of TELEMETRY_FIELDS. */
  values(): number[] {
    const ticks = Math.max(1, this.ticks);
    let settled = 0;
    for (const count of this.speeds) settled += count;
    let median = 0;
    for (let bin = 0, seen = 0; bin < SPEED_BINS; bin++) {
      seen += this.speeds[bin]!;
      if (seen * 2 >= settled) { median = (bin + 0.5) * SPEED_BIN_KMH; break; }
    }
    let slow = 0;
    for (let bin = 0; bin < SPEED_BINS && (bin + 1) * SPEED_BIN_KMH <= median * 0.6; bin++) slow += this.speeds[bin]!;
    return [
      100 * this.boostTicks / ticks,
      100 * this.dualTicks / ticks,
      this.wallKmh,
      slow * TICK_S,
      this.progress > 1 ? this.distance / this.progress : 0,
      this.startS,
      this.startBoost,
      this.drifts,
      this.drifts ? this.driftTicks * TICK_S / this.drifts : 0,
      this.fullTicks * TICK_S,
      this.cutS,
      this.top,
      this.speedSum / ticks,
      this.links,
    ];
  }
}
