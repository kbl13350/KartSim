// Dump the collision scene the Python GPU tick queries.  Run through
// build-research.mjs next to the generated client sources:
//   node build-research.mjs ../KartSim-src/client dump_scene.ts out.mjs
//   node out.mjs village_I04 tris.json cells.json [virtual-walls.json]
//
// Triangle row: [ax, ay, az, bx, by, bz, cx, cy, cz, normal.y,
//                surface, rail]
// The last two columns are the raw `surface` / `rail` road attributes, or
// null.  Older 9/10-column dumps stay loadable.
import { writeFileSync } from "node:fs";
import { loadRailRegistry } from "./rail-config";
import { KartEnv } from "./kartenv";

const trackId = process.argv[2] ?? "village_I04";
const trisOut = process.argv[3] ?? "tris.json";
const cellsOut = process.argv[4] ?? "cells.json";
const virtualWalls = process.argv[5];
const track = `${trackId}-track.1s`;
const railConfig = await loadRailRegistry(track);
const env = new KartEnv({ track, trackId, param: "practiceV1-param.xml", laps: 1,
  kartItemId: 1636, speedGrade: 7, version: "国服", railConfig,
  virtualWalls: virtualWalls || undefined });
const surface: any = env.world.surface;

function attribute(triangle: any, name: string): string | null {
  const list = triangle?.roadDescriptor?.road?.attributes;
  if (!Array.isArray(list)) return null;
  const found = list.find((entry: any) => entry.name === name);
  return typeof found?.value === "string" ? found.value : null;
}

const counts = new Map<string, number>();
const triangles = surface.triangles.map((t: any) => {
  const kind = attribute(t, "surface");
  counts.set(kind ?? "<none>", (counts.get(kind ?? "<none>") ?? 0) + 1);
  return [t.a.x, t.a.y, t.a.z, t.b.x, t.b.y, t.b.z, t.c.x, t.c.y, t.c.z,
    t.normal.y, kind, attribute(t, "rail")];
});
const cells = [...surface.cells.entries()].map(([key, occupants]: [number, number[]]) =>
  [key, occupants]);

writeFileSync(trisOut, JSON.stringify({ trackId, triangles }));
writeFileSync(cellsOut, JSON.stringify({ trackId, cells }));
console.log(trackId, "triangles", triangles.length, "cells", cells.length);
if (virtualWalls) console.log("virtual walls", virtualWalls);
for (const [name, count] of [...counts].sort((a, b) => b[1] - a[1]))
  console.log(`  surface ${name}: ${count}`);
