// The panel's clickable course map. Use the same route and safe practice starts as training,
// including branches: section ids are engine indices, not the order of bends around a lap.
// Bundle/run from KartSim-src/client: node track-sections.mjs TRACK_ID TRACK.1s PARAM.xml
import { KartEnv } from "./kartenv";
import { buildTrackInfo } from "./kartrl";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { loadRailRegistryFromSite } from "./rail-config";

const [trackId, track, param] = process.argv.slice(2);
if (!trackId || !track || !param) throw new Error("Expected TRACK_ID TRACK.1s PARAM.xml");
const mirror = (process.env.KART_RESOURCE_ROOT
  ? path.resolve(process.env.KART_RESOURCE_ROOT, "webclone/site")
  : fileURLToPath(new URL("../../site/", import.meta.url))).replace(/\\/g, "/");
const railConfig = await loadRailRegistryFromSite(mirror);
const env = new KartEnv({ track, trackId, param, laps: 1, railConfig });
const info = buildTrackInfo(env);
const round = (n: number) => Math.round(n * 100) / 100;
const point = (p: { x: number; z: number }) => [round(p.x), round(p.z)];
const distances = new Map<number, number>();
let distance = 0, section = env.road.firstSection;
while (!distances.has(section)) {
  distances.set(section, distance);
  distance += env.road.sections[section].length;
  section = info.next[section];
}
const starts = new Map(info.starts.map(start => [start.section, start]));
const sections = env.road.sections.map((s: any, id: number) => {
  const points = [info.gateIn[id].c, ...s.frames.map((f: any) => f.position), info.gateOut[id].c]
    .map(point).filter((p: number[], i: number, all: number[][]) =>
      i === 0 || Math.hypot(p[0] - all[i - 1][0], p[1] - all[i - 1][1]) > 0.05);
  if (points.length === 1) points.push(points[0]);
  return { id, points, next: s.outgoing.map((edge: any) => edge.section),
    distance: distances.has(id) ? round(distances.get(id)!) : null,
    length: round(s.length), start: starts.has(id) ? point(starts.get(id)!.position) : null };
});
console.log(JSON.stringify({ track: trackId, sections, lapLength: round(distance),
  first: env.road.firstSection, official: { point: point(env.road.start.position),
    forward: point(env.road.start.forward) } }));
