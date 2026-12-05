// Authoritative rail.bml registry from track_common.rho, for the headless harness.
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { inflateSync } from "node:zlib";
import { attribute, decodeBinaryXml } from "./src/codecs/binary-xml";
import { RhoReader } from "./src/codecs/rho";
import type { RailConfig } from "./src/world/route-state";

export interface RailRegistry {
  records: RailConfig[];
  defaultConfig: RailConfig;
}

const KMH = Math.fround(3.6);
const DEFAULT_RAIL: RailConfig = {
  minVelocity: Math.fround(Math.fround(50) / KMH),
  maxVelocity: Math.fround(Math.fround(300) / KMH),
  accelFactor: 1,
  resistFactor: 1,
  gravityFactor: 0.5,
};

function findSite(track: string): string | undefined {
  const candidates: string[] = [];
  if (process.env.KART_RESOURCE_ROOT)
    candidates.push(path.join(process.env.KART_RESOURCE_ROOT, "webclone/site"));
  let folder = path.dirname(path.resolve(track));
  for (let depth = 0; depth < 6; depth++) {
    candidates.push(path.join(folder, "site"), path.join(folder, "webclone/site"));
    const parent = path.dirname(folder);
    if (parent === folder) break;
    folder = parent;
  }
  return candidates.find(candidate =>
    existsSync(path.join(candidate, "__p3553/archive-index")));
}

const cache = new Map<string, RailRegistry>();

/** Read the one authoritative rail.bml from a mirror; undefined when it has none. */
export async function loadRailRegistryFromSite(site: string): Promise<RailRegistry | undefined> {
  const cached = cache.get(site);
  if (cached) return cached;
  const index = JSON.parse(inflateSync(
    readFileSync(path.join(site, "__p3553/archive-index"))).toString("utf8"));
  const entry = index.rho.find((row: any) => row.name.toLowerCase() === "track_common.rho");
  if (!entry) return undefined;
  const file = path.join(site, "p3553", entry.name);
  const buf = readFileSync(file);
  const source = {
    name: entry.name, size: buf.length,
    arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength),
    slice: (start = 0, end = buf.length) => {
      const bytes = buf.subarray(start, end);
      return { arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) };
    },
  };
  const bytes = new Uint8Array(await new RhoReader(source as any, entry).read("rail.bml"));
  const root = decodeBinaryXml(bytes);
  if (root.name !== "railList")
    throw new Error("rail.bml 根节点不是目标 railList 布局");
  const records = root.children.filter(node => node.name === "rail").map(node => ({
    id: attribute(node, "id") ?? "",
    minVelocity: Math.fround(Number(attribute(node, "minVelocity") ?? 50) / KMH),
    maxVelocity: Math.fround(Number(attribute(node, "maxVelocity") ?? 300) / KMH),
    accelFactor: Math.fround(Number(attribute(node, "accelFactor") ?? 1)),
    resistFactor: Math.fround(Number(attribute(node, "resistFactor") ?? 1)),
    gravityFactor: Math.fround(Number(attribute(node, "gravityFactor") ?? 0.5)),
  }));
  const registry = { records, defaultConfig: { ...DEFAULT_RAIL } };
  cache.set(site, registry);
  return registry;
}

export async function loadRailRegistry(track: string): Promise<RailRegistry | undefined> {
  const site = findSite(track);
  return site ? loadRailRegistryFromSite(site) : undefined;
}
