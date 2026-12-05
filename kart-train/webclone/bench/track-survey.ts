// What each track of the local p3553 mirror has that the plain headless harness leaves out (track-info.ts: static
// roads only), in the page's own terms: route surface tags by kind (src/world/route-tag.ts), moving road triangles,
// road issues, runtime objects (the ones the page cannot run and the obstacles it can). rl/greymaps.py runs this and groups the maps the training environment cannot load
// by what is in the way (docs/灰色地图-要做的准备.md). Read-only. From webclone/KartSim-src/client:
//   node esbuild-bench.mjs track-survey.ts track-survey.mjs
//   node track-survey.mjs OUT.json
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { inflateSync } from "node:zlib";
import { RhoReader } from "./src/codecs/rho";
import * as formats from "./src/generated/formats.js";
import { extractTrackRoute } from "./src/resources/track-model-admission.ts";
import { routeSurfaceKind } from "./src/world/route-tag";
import { pageMovingObstacles } from "./kartenv";

// This runs from webclone/KartSim-src/client (rl/greymaps.py copies and bundles it there); the mirror is webclone/site.
const MIRROR = (process.env.KART_RESOURCE_ROOT
  ? `${path.resolve(process.env.KART_RESOURCE_ROOT, "webclone/site")}/`
  : fileURLToPath(new URL("../../site/", import.meta.url))).replace(/\\/g, "/");
const index = JSON.parse(inflateSync(readFileSync(`${MIRROR}__p3553/archive-index`)).toString("utf8"));
const containers = index.rho as any[];

async function read(entry: any, path: string): Promise<Uint8Array> {
  const buf = readFileSync(`${MIRROR}p3553/${entry.name}`);
  const source = {
    name: entry.name, size: buf.length,
    arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength) as ArrayBuffer,
    slice: (start = 0, end = buf.length) => ({
      arrayBuffer: async () => { const s = buf.subarray(start, end); return s.buffer.slice(s.byteOffset, s.byteOffset + s.byteLength) as ArrayBuffer; },
    }),
  };
  return new Uint8Array(await new RhoReader(source as any, entry).read(path));
}

const count = (list: string[]) => {
  const out: Record<string, number> = {};
  for (const key of list) out[key] = (out[key] ?? 0) + 1;
  return out;
};

const rows: any[] = [];
for (const entry of containers) {
  if (!/^track_.+_.+\.rho$/i.test(entry.name) || !entry.files.some((f: any) => f.path === "track.1s")) continue;
  const row: any = { track: entry.name.replace(/^track_|\.rho$/gi, "") };
  try {
    const parsed: any = (formats as any).y9(await read(entry, "track.1s"));
    const road: any = extractTrackRoute(parsed, "time-attack", {});
    // moving obstacles the page runs in time attack: not an issue for the page, absent from the harness
    row.obstacles = pageMovingObstacles(parsed);
    const tags: string[] = road.sections.map((section: any) => section.surface).filter((tag: any) => tag).map(String);
    row.surfaceTags = count(tags);
    row.surfaceKinds = count(tags.map(routeSurfaceKind));
    row.movingTriangles = road.deferredRoadTriangles.length;
    row.roadIssues = count(road.roadIssues.map((issue: any) => String(issue.reason ?? issue)));
    // "KIND:TYPE:known-type-not-admitted": the page has a runtime for this type of object but did not admit this one;
    // "…:no-consumer": the page has nothing that runs it (track-model-admission.ts trackRuntimeIssues)
    row.runtime = count(road.runtimeIssues.map((text: string) => {
      const type = /object type=(\S+)/.exec(text)?.[1]?.replace(/\0/g, "");
      const state = text.includes("M5 runtime") ? "known-type-not-admitted" : "no-consumer";
      return type ? `${text.split(" ")[0]}:${type}:${state}` : `${text.split(" ")[0]}:${state}`;
    }));
  } catch (error) {
    row.error = String((error as Error).message ?? error).slice(0, 80);
  }
  rows.push(row);
}
writeFileSync(process.argv[2] ?? "track-survey.json", JSON.stringify(rows));
console.log(`RESULT tracks=${rows.length} -> ${process.argv[2] ?? "track-survey.json"}`);
