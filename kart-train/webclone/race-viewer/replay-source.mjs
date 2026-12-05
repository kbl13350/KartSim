import { readRace, CONTINUOUS } from '../race/race-format.mjs';

/** Playback owns seeking/interpolation; the renderer only consumes a sampled state. */
export class ReplaySource {
  constructor(input) {
    this.race = readRace(input);
    this.durationSeconds = this.race.metadata.ticks * this.race.metadata.tickMs / 1000;
    this.finishTimes = new Map(this.race.standings.map(row => [row.slot, row.raceMs]));
    this.hasCollisionEvents = this.race.metadata.audio?.collisionEvents === true ||
      this.race.events.some(event => event.type === 'collision');
    this.collisions = this.race.participants.map(({ slot }) => this.race.events.filter(event =>
      event.type === 'collision' && event.slot === slot).sort((a, b) => a.timeMs - b.timeMs));
  }

  static async load(url = '/api/race', fetcher = fetch) {
    const response = await fetcher(url);
    if (!response.ok) throw Error(`读取比赛失败：HTTP ${response.status}`);
    return new ReplaySource(await response.json());
  }

  frameIndex(seconds) {
    const { frames, metadata } = this.race;
    const tick = Math.max(0, Math.min(metadata.ticks, seconds * 1000 / metadata.tickMs));
    // Explicit ticks support irregular sampling and a final frame on an odd physics tick.
    let lo = 0, hi = frames.length - 1;
    while (lo < hi) {
      const middle = Math.ceil((lo + hi) / 2);
      if (frames[middle].tick <= tick) lo = middle; else hi = middle - 1;
    }
    return lo;
  }

  sample(seconds, target = []) {
    const { frames, metadata } = this.race, lo = this.frameIndex(seconds);
    const tick = Math.max(0, Math.min(metadata.ticks, seconds * 1000 / metadata.tickMs));
    const from = frames[lo], to = frames[Math.min(lo + 1, frames.length - 1)];
    const mix = to.tick === from.tick ? 0 : (tick - from.tick) / (to.tick - from.tick);
    target.length = from.cars.length;
    for (let slot = 0; slot < from.cars.length; slot++) {
      const row = from.cars[slot], next = to.cars[slot], output = target[slot] ?? (target[slot] = []);
      output.length = row.length;
      for (let index = 0; index < row.length; index++) output[index] = CONTINUOUS.has(index)
        ? row[index] + (next[index] - row[index]) * mix : row[index];
    }
    return target;
  }

  catchupAt(slot, seconds) { return this.race.frames[this.frameIndex(seconds)].catchup?.[slot]; }

  finished(slot, seconds) {
    const ms = this.finishTimes.get(slot);
    return ms !== null && ms !== undefined && seconds * 1000 >= ms;
  }

  /** Half-open interval prevents repeats and preserves impacts between visual/render frames. */
  collisionsBetween(slot, afterSeconds, throughSeconds) {
    if (!this.hasCollisionEvents) return undefined; // Old recordings use the state-column fallback.
    const events = this.collisions[slot] ?? [], afterMs = afterSeconds * 1000, throughMs = throughSeconds * 1000;
    let lo = 0, hi = events.length;
    while (lo < hi) {
      const middle = Math.floor((lo + hi) / 2);
      if (events[middle].timeMs <= afterMs) lo = middle + 1; else hi = middle;
    }
    const found = [];
    for (; lo < events.length && events[lo].timeMs <= throughMs; lo++) found.push(events[lo]);
    return found;
  }
}
