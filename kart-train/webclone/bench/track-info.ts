// What the game's own track table says about a track of the local p3553 mirror (name, laps, game type), and whether
// the plain headless harness can load it (static roads only: no moving roads, obstacles, events, rails or warps)
// and it is a plain speed or item track (the page runs other game types as extra speed tracks; unchecked here).
// Run from webclone/KartSim-src/client:
//   node esbuild-bench.mjs track-info.ts track-info.mjs
//   node track-info.mjs TRACK_ID [OUT.json]     one track; exit code 1 when it cannot be trained on as it is
//   node track-info.mjs --list OUT.json         every track of the mirror, for a map list
import { closeSync, fstatSync, openSync, readFileSync, readSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { inflateSync } from "node:zlib";
import { attribute, decodeBinaryXml } from "./src/codecs/binary-xml";
import { RhoReader } from "./src/codecs/rho";
import { Rho5Reader } from "./src/codecs/rho5";
import * as formats from "./src/generated/formats.js";
import { extractTrackRoute } from "./src/resources/track-model-admission.ts";
import { blockingRuntimeIssues, hasUnsupportedRouteSurface } from "./kartenv";
import { admitStationaryRoads } from "./stationary-roads";
import { routeSurfaceKind } from "./src/world/route-tag.ts";
import { loadRailRegistryFromSite } from "./rail-config";

// This runs from webclone/KartSim-src/client (train.prepare copies and bundles it there); the mirror is webclone/site.
const MIRROR = (process.env.KART_RESOURCE_ROOT
  ? `${path.resolve(process.env.KART_RESOURCE_ROOT, "webclone/site")}/`
  : fileURLToPath(new URL("../../site/", import.meta.url))).replace(/\\/g, "/");
const railRegistry = await loadRailRegistryFromSite(MIRROR.replace(/[/\\]$/, ""));
const index = JSON.parse(inflateSync(readFileSync(`${MIRROR}__p3553/archive-index`)).toString("utf8"));
const containers = index.rho as any[];
const packs = (index.rho5 ?? []) as any[];

function fileSource(name: string) {
  const path = `${MIRROR}p3553/${name}`;
  const read = (start: number, end: number): ArrayBuffer => {
    const descriptor = openSync(path, "r");
    try {
      const bytes = new Uint8Array(end - start);
      readSync(descriptor, bytes, 0, bytes.length, start);
      return bytes.buffer;
    } finally {
      closeSync(descriptor);
    }
  };
  const descriptor = openSync(path, "r");
  const size = fstatSync(descriptor).size;
  closeSync(descriptor);
  return {
    name, size,
    arrayBuffer: async () => read(0, size),
    slice: (start = 0, end = size) => ({ arrayBuffer: async () => read(start, end) }),
  };
}

const rhoReaders = new Map<string, RhoReader>();
const rho5Readers = new Map<string, Rho5Reader>();

function readerFor(entry: any): RhoReader | Rho5Reader {
  if (entry.kind !== "rho5") {
    const archive = entry.archive ?? entry;
    let reader = rhoReaders.get(archive.name);
    if (!reader) {
      reader = new RhoReader(fileSource(archive.name) as any, archive);
      rhoReaders.set(archive.name, reader);
    }
    return reader;
  }
  const archive = entry.archive ?? entry;
  let reader = rho5Readers.get(archive.name);
  if (!reader) {
    const parts = [...archive.parts].sort((a, b) => a.id - b.id).map((part: any) => fileSource(part.name));
    reader = new Rho5Reader(archive, parts as any);
    rho5Readers.set(archive.name, reader);
  }
  return reader;
}

async function read(entry: any, path: string): Promise<Uint8Array> {
  return new Uint8Array(await readerFor(entry).read(path));
}

// Rho containers hold one track each; DataPack3 (rho5) holds tracks under track_/<id>/track.1s.
const trackEntries: any[] = [];
for (const entry of containers) {
  if (!/^track_.+_.+\.rho$/i.test(entry.name)) continue;
  const trackId = entry.name.replace(/^track_|\.rho$/gi, "");
  if (entry.files.some((file: any) => file.path === "track.1s")) {
    trackEntries.push({ kind: "rho", name: entry.name, archive: entry, trackId });
  }
  if (entry.files.some((file: any) => file.path === "track_rvs.1s")) {
    trackEntries.push({ kind: "rho", name: entry.name, archive: entry, trackId: `${trackId}_rvs` });
  }
}
for (const pack of packs) {
  const folders = new Map<string, { path: string; files: Set<string> }>();
  for (const file of pack.files) {
    const match = /^(track_\/([^/]+))\/(track(?:_rvs)?\.1s)$/i.exec(file.path);
    if (!match) continue;
    const id = match[2];
    const found = folders.get(id) ?? { path: match[1], files: new Set<string>() };
    found.files.add(match[3].toLowerCase());
    folders.set(id, found);
  }
  for (const [trackId, folder] of folders) {
    for (const [file, suffix] of [["track.1s", ""], ["track_rvs.1s", "_rvs"]] as const) {
      if (folder.files.has(file)) {
        trackEntries.push({ kind: "rho5", name: pack.name, archive: pack, trackId: `${trackId}${suffix}`, folder: folder.path });
      }
    }
  }
}

// The table the game picks laps from (track_common: track@zz.bml) and its Chinese titles (trackLocale@cn.bml),
// read the way the client does (src/resources/track-catalog.ts).
const common = containers.find(r => r.name.toLowerCase() === "track_common.rho");
if (!common) { console.log("RESULT error=the mirror has no track_common.rho"); process.exit(1); }
const titles = new Map<string, string>();
for (const node of decodeBinaryXml(await read(common, "trackLocale@cn.bml")).children) {
  const id = attribute(node, "id"), name = attribute(node, "name")?.trim();
  if (id && name) titles.set(id, name);
}
const table = decodeBinaryXml(await read(common, "track@zz.bml")).children.filter(node => node.name === "track").map(node => {
  const laps = Number(attribute(node, "laps")), difficulty = Number(attribute(node, "difficulty"));
  return {
    id: attribute(node, "id") ?? "", folder: attribute(node, "folder"), gameType: attribute(node, "gameType"),
    laps: Number.isInteger(laps) && laps > 0 ? laps : undefined, difficulty: Number.isInteger(difficulty) ? difficulty : undefined,
  };
});
const same = (a: string | undefined, b: string) => (a ?? "").toLowerCase() === b.toLowerCase();
const listed = (key: string) => table.find(row => same(row.id, key)) ?? table.find(row => same(row.folder, key));

async function describe(entry: any) {
  const track = entry.trackId;
  const reverse = /_rvs$/i.test(track);
  const sourceTrack = reverse ? track.replace(/_rvs$/i, "") : track;
  const row = listed(sourceTrack);
  const baseName = titles.get(row?.id ?? "") ?? "";
  const info: any = { track, name: reverse && baseName ? `${baseName} 反向` : baseName, gameType: row?.gameType ?? "", laps: row?.laps ?? 0,
    difficulty: row?.difficulty ?? 0, blockers: [] as string[] };
  try {
    const sourcePath = entry.kind === "rho5"
      ? `${entry.folder}/${reverse ? "track_rvs.1s" : "track.1s"}`
      : reverse ? "track_rvs.1s" : "track.1s";
    const parsed: any = (formats as any).y9(await read(entry, sourcePath));
    const admission = admitStationaryRoads(extractTrackRoute(parsed, "time-attack", { forceReverse: reverse }));
    const road: any = admission.road;
    info.roadAdmission = { version: "stationary-v1", admitted: admission.admitted, rejected: admission.rejected,
      deferredTriangles: road.deferredRoadTriangles.length, descriptorIssues: road.roadIssues.length };
    if (road.deferredRoadTriangles.length) info.blockers.push("moving-road");
    if (road.roadIssues.length) info.blockers.push("road-descriptor");
    const runtimeIssues = blockingRuntimeIssues(parsed, road.runtimeIssues);
    if (runtimeIssues.length) info.blockers.push(`runtime-object:${String(runtimeIssues[0]).slice(0, 40)}`);
    if (hasUnsupportedRouteSurface(road.sections)) info.blockers.push("special-surface");
    info.surfaceKinds = road.sections.reduce((counts: Record<string, number>, section: any) => {
      if (section.surface) {
        const kind = routeSurfaceKind(section.surface);
        counts[kind] = (counts[kind] ?? 0) + 1;
      }
      return counts;
    }, {});
    info.railTriangles = road.collisionTriangles.filter((triangle: any) =>
      !!(formats as any).Ri(triangle.roadDescriptor)).length;
    if (info.railTriangles && !railRegistry) info.blockers.push("rail-config");
    info.sections = road.sections.length;
    const first = road.firstSection, last = road.lastSection;
    const loopClosed = first !== undefined && last !== undefined
      && road.sections[first]?.incoming?.some((edge: any) => edge.section === last)
      && road.sections[last]?.outgoing?.some((edge: any) => edge.section === first);
    info.routeAudit = { lapSections: road.sections.length, loopClosed: !!loopClosed,
      terminalBranches: road.sections.reduce((count: number, section: any) =>
        count + Math.max(0, (section.outgoing?.length ?? 0) - 1), 0), badEdges: 0 };
  } catch (error) {
    info.blockers.push(`load-error:${String((error as Error).message ?? error).slice(0, 60)}`);
  }
  // the page lists other game types (boss, flag, big track) as extra tracks and runs them as speed tracks
  // (src/resources/extra-tracks.ts resourceTrackMetadata); nobody checked this harness against that, so they stay out
  if (info.gameType && info.gameType !== "speed" && info.gameType !== "item") info.blockers.push(`game-mode:${info.gameType}`);
  if (!info.laps) info.blockers.push("no-lap-count-in-the-track-table");
  info.trainable = info.blockers.length === 0;
  return info;
}

const [first, second, third] = process.argv.slice(2);
if (first === "--recheck-roads") {
  if (!second || !third) throw new Error("Expected --recheck-roads INPUT_CATALOG OUTPUT_CATALOG");
  const rows = JSON.parse(readFileSync(second, "utf8"));
  if (!Array.isArray(rows)) throw new Error("Map catalog must be an array");
  let checked = 0;
  for (let i = 0; i < rows.length; i++) {
    const original = rows[i];
    if (!original.blockers.some((b: string) =>
      b === "moving-road" || b === "road-descriptor" || b === "special-surface")) continue;
    const entry = trackEntries.find(entry => same(entry.trackId, original.track));
    if (!entry) throw new Error(`Cannot recheck missing track ${original.track}`);
    const current = await describe(entry);
    if (current.blockers.some((b: string) => b.startsWith("load-error:")))
      throw new Error(`Cannot recheck ${original.track}: ${current.blockers.join(",")}`);
    const blockers = [...new Set<string>([
      ...original.blockers.filter((b: string) =>
        b !== "moving-road" && b !== "road-descriptor" && b !== "special-surface"),
      ...current.blockers,
    ])];
    // Keep what the admission relaxed, so the picker can still warn about the
    // surface the map was originally blocked on (moving roads, rails ...).
    const relaxed = original.blockers.filter((b: string) => !current.blockers.includes(b));
    rows[i] = { ...original, blockers, trainable: blockers.length === 0, roadAdmission: current.roadAdmission,
      railTriangles: current.railTriangles ?? 0, surfaceKinds: current.surfaceKinds ?? {},
      ...(relaxed.length ? { relaxedBlockers: [...new Set([...(original.relaxedBlockers ?? []), ...relaxed])] } : {}) };
    checked++;
  }
  writeFileSync(third, JSON.stringify(rows));
  console.log(`RESULT rechecked=${checked} tracks=${rows.length} trainable=${rows.filter((row: any) => row.trainable).length} -> ${third}`);
} else if (first === "--recheck-obstacles") {
  if (!second || !third) throw new Error("Expected --recheck-obstacles INPUT_CATALOG OUTPUT_CATALOG");
  const rows = JSON.parse(readFileSync(second, "utf8"));
  if (!Array.isArray(rows)) throw new Error("Map catalog must be an array");
  let checked = 0;
  for (let i = 0; i < rows.length; i++) {
    const original = rows[i];
    if (!original.blockers.some((b: string) => b.includes("moving obstacles the page runs"))) continue;
    const entry = trackEntries.find(entry => same(entry.trackId, original.track));
    if (!entry) throw new Error(`Cannot recheck missing track ${original.track}`);
    const current = await describe(entry);
    if (current.blockers.some((b: string) => b.startsWith("load-error:")))
      throw new Error(`Cannot recheck ${original.track}: ${current.blockers.join(",")}`);
    const relaxed = original.blockers.filter((b: string) => b.includes("moving obstacles the page runs"));
    const blockers = [...new Set<string>([
      ...original.blockers.filter((b: string) => !relaxed.includes(b)),
      ...current.blockers,
    ])];
    // The picker still flags that the map runs obstacles the headless harness now simulates.
    rows[i] = { ...original, blockers, trainable: blockers.length === 0,
      railTriangles: current.railTriangles ?? 0, surfaceKinds: current.surfaceKinds ?? {},
      ...(relaxed.length ? { relaxedBlockers: [...new Set([...(original.relaxedBlockers ?? []), ...relaxed])] } : {}) };
    checked++;
  }
  writeFileSync(third, JSON.stringify(rows));
  console.log(`RESULT rechecked=${checked} tracks=${rows.length} trainable=${rows.filter((row: any) => row.trainable).length} -> ${third}`);
} else if (first === "--recheck-visual") {
  if (!second || !third) throw new Error("Expected --recheck-visual INPUT_CATALOG OUTPUT_CATALOG");
  const rows = JSON.parse(readFileSync(second, "utf8"));
  if (!Array.isArray(rows)) throw new Error("Map catalog must be an array");
  let checked = 0;
  for (let i = 0; i < rows.length; i++) {
    const original = rows[i];
    if (!original.blockers.some((b: string) => b.startsWith("runtime-object:"))) continue;
    const entry = trackEntries.find(entry => same(entry.trackId, original.track));
    if (!entry) throw new Error(`Cannot recheck missing track ${original.track}`);
    const current = await describe(entry);
    if (current.blockers.some((b: string) => b.startsWith("load-error:")))
      throw new Error(`Cannot recheck ${original.track}: ${current.blockers.join(",")}`);
    // Only the runtime blockers that this rule change removed may go; anything still found stays.
    const relaxed = original.blockers.filter((b: string) =>
      b.startsWith("runtime-object:") && !current.blockers.includes(b));
    const blockers = [...new Set<string>([
      ...original.blockers.filter((b: string) => !relaxed.includes(b)),
      ...current.blockers,
    ])];
    // The picker still says the map carries visual-only scene props the harness renders nothing for.
    if (relaxed.length) relaxed.push("runtime-object:visual-only movables");
    // Rows this rule does not change stay byte-for-byte, so the catalog audit keeps its other fields.
    if (blockers.join("\n") !== original.blockers.join("\n"))
      rows[i] = { ...original, blockers, trainable: blockers.length === 0,
        ...(relaxed.length ? { relaxedBlockers: [...new Set([...(original.relaxedBlockers ?? []), ...relaxed])] } : {}) };
    checked++;
  }
  writeFileSync(third, JSON.stringify(rows));
  console.log(`RESULT rechecked=${checked} tracks=${rows.length} trainable=${rows.filter((row: any) => row.trainable).length} -> ${third}`);
} else if (first === "--list") {
  const rows = [];
  for (const entry of trackEntries) rows.push(await describe(entry));
  writeFileSync(second ?? "track-list.json", JSON.stringify(rows));
  console.log(`RESULT tracks=${rows.length} trainable=${rows.filter(row => row.trainable).length} -> ${second ?? "track-list.json"}`);
} else {
  const reverse = /_rvs$/i.test(first ?? "");
  const sourceTrack = reverse ? first.replace(/_rvs$/i, "") : first;
  const entry = trackEntries.find(item => same(item.trackId, first));
  if (!first || !entry || !same(entry.trackId.replace(/_rvs$/i, ""), sourceTrack)) {
    console.log(`RESULT error=the mirror has no track ${first}`); process.exit(1);
  }
  const info = await describe(entry);
  if (second) writeFileSync(second, JSON.stringify(info));
  console.log(`RESULT track=${info.track} name=${JSON.stringify(info.name)} type=${info.gameType || "?"} laps=${info.laps || "?"} `
    + `trainable=${info.trainable}` + (info.trainable ? ` sections=${info.sections}` : ` blockers=${info.blockers.join(",")}`));
  process.exit(info.trainable ? 0 : 1);
}
