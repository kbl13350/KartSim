import { findTrackChoice } from "../../src/resources/track-duplicates.ts";

// Reject impossible times using the shortest branch rather than the normal
// racing line. A generous 250 m/s leaves room for launchers, cuts and boosts.
// Warp surfaces and early tracing victories can skip part of the course.
export function shortestLap({ sections, firstSection, lastSection }) {
  if (sections.some((s) => /warp|teleport/i.test(s.surface))) return 0;
  const dist = new Map([[firstSection, 0]]);
  const todo = new Set([firstSection]);
  while (todo.size > 0) {
    let at,
      best = Infinity;
    for (const index of todo)
      if (dist.get(index) < best) {
        at = index;
        best = dist.get(index);
      }
    const s = sections[at];
    if (!s || !Number.isFinite(s.length) || s.length < 0) throw Error("Invalid road section " + at);
    const distance = best + s.length;
    if (at === lastSection) return distance;
    todo.delete(at);
    for (const { section: next } of s.outgoing)
      if (distance < (dist.get(next) ?? Infinity)) {
        todo.add(next);
        dist.set(next, distance);
      }
  }
  throw Error("No way to finish the course");
}

export async function routeTime(library, formats) {
  const tracks = await library.timeAttackTrackCatalog();
  const cache = new Map();
  return async (track, laps, limit) => {
    const choice = findTrackChoice(tracks, track);
    if (!choice) throw Error("Track absent from time attack catalog " + track);
    if (!cache.has(choice.path)) {
      const file = library.get(choice.path);
      if (!file) throw Error("Missing track " + choice.path);
      const road = formats.YW(formats.y9(await file.bytes()), "speed-individual", {});
      cache.set(choice.path, shortestLap(road));
    }
    const lap = cache.get(choice.path);
    return Math.max(1000, Math.floor(Math.min(lap * laps * 4, limit > 0 ? limit / 3 : Infinity)));
  };
}
