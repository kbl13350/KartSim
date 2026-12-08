// Where a driver loses the most time on a track, learned while it practises: speed lost to walls, falls,
// rescues and episodes that ended stuck, kept per route section. Practice starts can then be drawn more
// often just before those sections ("弱点路段多练"). Nothing here touches the reward.

/** A hard hit of this many km/h costs about one second on the clock (measured on village_R01: 135 km/h lost ≈ 1.2 s). */
export const KMH_PER_SECOND_LOST = 110;
/** Seconds charged to the section where an episode ended by falling, getting stuck or not moving on. */
export const FAILURE_SECONDS = 3;
/** Seconds charged to the section the game had to rescue the kart from. */
export const RESCUE_SECONDS = 2;

// A start this far before a weak section arrives there at speed; nearer than FROM it would start inside the trouble.
const WINDOW_FROM_M = 60, WINDOW_TO_M = 360;
// Loss per visit of a section is smoothed with this many imaginary clean visits, so one early crash does not rule.
const PRIOR_VISITS = 4;
// Both sums are halved every this many visits: the driver changes, so old trouble fades.
const HALVE_EVERY_VISITS = 4096;
// The start weights are rebuilt every this many picks.
const REFRESH_EVERY_PICKS = 32;
// Every start keeps this share of the average weight, so no part of the track is forgotten.
const FLOOR_SHARE = 0.15;

export class WeakSpots {
  private readonly loss: Float64Array;
  private readonly visits: Float64Array;
  /** For each start: the sections its kart reaches WINDOW_FROM_M..WINDOW_TO_M further on. */
  private readonly windows: number[][];
  private readonly cumulative: Float64Array;
  private total = 0; private picks = 0; private sinceHalved = 0;

  constructor(sections: number, starts: readonly { section: number }[], next: readonly number[],
    chord: readonly number[]) {
    this.loss = new Float64Array(sections);
    this.visits = new Float64Array(sections);
    this.cumulative = new Float64Array(starts.length);
    this.windows = starts.map(start => {
      const ahead: number[] = [];
      let section = start.section, distance = 0;
      for (let guard = 0; guard <= sections && distance < WINDOW_TO_M; guard++) {
        if (distance >= WINDOW_FROM_M) ahead.push(section);
        distance += Math.max(chord[section] ?? 0, 1);
        const following = next[section];
        if (following === undefined || following === section) break;
        section = following;
      }
      return ahead;
    });
  }

  /** The kart entered `section`. */
  visit(section: number): void {
    if (!(section >= 0 && section < this.visits.length)) return;
    this.visits[section]! += 1;
    if (++this.sinceHalved >= HALVE_EVERY_VISITS) {
      this.sinceHalved = 0;
      for (let i = 0; i < this.loss.length; i++) { this.loss[i]! *= 0.5; this.visits[i]! *= 0.5; }
    }
  }

  /** About `seconds` of race time were thrown away in `section`. */
  lose(section: number, seconds: number): void {
    if (!(section >= 0 && section < this.loss.length) || !(seconds > 0)) return;
    this.loss[section]! += seconds;
  }

  /** Seconds lost per visit of a section. */
  score(section: number): number {
    return this.loss[section]! / (this.visits[section]! + PRIOR_VISITS);
  }

  private refresh(): void {
    let sum = 0;
    const raw = this.windows.map(window => {
      let weight = 0;
      for (const section of window) weight += this.score(section);
      sum += weight;
      return weight;
    });
    const floor = raw.length ? FLOOR_SHARE * sum / raw.length : 0;
    let running = 0;
    raw.forEach((weight, index) => { running += weight + floor; this.cumulative[index] = running; });
    this.total = sum > 1e-9 ? running : 0;
  }

  /** Index of the start to practise from, or -1 while there is nothing to go by (the caller then picks evenly). */
  pick(rng: () => number): number {
    if (this.picks++ % REFRESH_EVERY_PICKS === 0) this.refresh();
    if (!(this.total > 0)) return -1;
    const target = rng() * this.total;
    let low = 0, high = this.cumulative.length - 1;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (this.cumulative[middle]! > target) high = middle; else low = middle + 1;
    }
    return low;
  }

  /** The worst sections as "section:seconds lost per visit", for the log. */
  summary(top = 5): string {
    const ranked = Array.from(this.loss, (_, section) => [section, this.score(section)] as const)
      .filter(entry => entry[1] > 0.005).sort((a, b) => b[1] - a[1]).slice(0, top);
    return ranked.map(([section, score]) => `${section}:${score.toFixed(2)}`).join(",");
  }
}
