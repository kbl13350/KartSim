import { isXmasTrack, XMAS_BGM_THEME } from "../resources/xmas-theme";

/** Canonical archive discovery for the P3528 TimeAttack music playlist. */
export const RACE_BGM_THEMES = [
  "steam", "forest", "desert", "village", "ice", "tomb", "mine",
  "northeu", "factory", "pirate", "fairy", "moonhill", "gold",
  "china", "castle", "nymph", "mechanic", "xyy", "wkc", "brodi",
  "park", "beach", "transFormer", "jurassic", "world", "nemo",
  "sword", "god", "abyss", "camelot", "olympos", "korea",
  "mabi", "maple", "fengshen", "panda",
] as const;

export const GARAGE_MUSIC_PATHS = ["sound_/bgm/main/shop.ogg"] as const;

export interface BgmResource {
  name: string;
  extension: string;
  sourceName?: string;
  sourceOrdinal?: number;
  containerId?: unknown;
  absenceAuthoritative?: boolean;
  bytes(): Promise<Uint8Array>;
}

export interface BgmArchiveLibrary {
  manifestAvailable: boolean;
  archives: Array<{ mountPath: string; name?: string }>;
  hasManifestMount(path: string): boolean;
  entriesUnderCanonicalPrefix(path: string): BgmResource[];
  exactCanonicalCandidates(path: string): BgmResource[];
}

export interface BgmTrackMetadata {
  id: string;
  folder?: string;
  texTheme?: string;
  bgmTheme?: string;
  theme?: string;
}

export function canonicalBgmPath(path: string): string {
  return path.replaceAll("\\", "/").replace(/^\/+|\/+$/g, "").toLowerCase();
}

export function selectRaceBgmTheme(track: BgmTrackMetadata): string {
  const folder = track.folder || track.id;
  const folderTheme = RACE_BGM_THEMES.find(theme => folder.startsWith(theme));
  const textureTheme = track.texTheme?.split("|").find(theme =>
    RACE_BGM_THEMES.includes(theme as typeof RACE_BGM_THEMES[number]));
  const theme = track.bgmTheme || track.theme || folderTheme || textureTheme;
  if (!theme)
    throw new Error(`${track.id} 无法形成 P3528 TimeAttack BGM theme。`);
  return theme;
}

export function raceBgmArchiveTracks(library: BgmArchiveLibrary,
  theme: string): BgmResource[] {
  const mountPath = `sound_/bgm/${theme}`;
  if (!library.manifestAvailable)
    throw new Error("P3528 TimeAttack BGM 需要 aaa.pk canonical mounts。");
  // The supplemental archive contains full canonical paths and is absent from aaa.pk.
  const supplemental = !library.hasManifestMount(mountPath);
  if (supplemental && theme !== "panda") return [];
  const archives = library.archives.filter(archive => supplemental
    ? archive.name === "sound_bgm_panda.rho" && archive.mountPath === ""
    : canonicalBgmPath(archive.mountPath) === canonicalBgmPath(mountPath));
  if (supplemental && archives.length === 0) return [];
  if (archives.length !== 1)
    throw new Error(`${mountPath} selected archive 数量 ${archives.length}。`);
  const entries = library.entriesUnderCanonicalPrefix(mountPath);
  const containers = new Set(entries.map(entry => entry.containerId));
  if (entries.length > 0 && (containers.size !== 1 ||
      containers.has(undefined) ||
      !entries.every(entry => entry.absenceAuthoritative &&
        (!supplemental || entry.sourceName === archives[0]!.name)))) {
    throw new Error(`${mountPath} 的 P3528 archive provenance 不唯一。`);
  }
  return entries.filter(entry => entry.extension === "ogg")
    .sort((left, right) => (left.sourceOrdinal ?? -1) -
      (right.sourceOrdinal ?? -1));
}

export async function decodeBgmResource(resource: BgmResource,
  context: unknown, decode: (context: unknown,
    bytes: Uint8Array) => Promise<unknown>): Promise<unknown> {
  return decode(context, await resource.bytes());
}

export async function loadRaceBgmPlaylist(library: BgmArchiveLibrary,
  track: BgmTrackMetadata, context: unknown,
  decode: (context: unknown, bytes: Uint8Array) => Promise<unknown>):
  Promise<{ buffers: unknown[]; names: string[] }> {
  const theme = selectRaceBgmTheme(track);
  // 冰河圣诞版 races to sound_/bgm/xmas (xmas-theme.ts).
  const xmas = isXmasTrack(track.id)
    ? raceBgmArchiveTracks(library, XMAS_BGM_THEME) : [];
  const resources = xmas.length > 0 ? xmas : [theme, `${theme}2`].flatMap(name =>
    raceBgmArchiveTracks(library, name));
  if (!resources.length)
    throw new Error(`${track.id} 的 P3528 TimeAttack BGM 候选为空。`);
  return {
    buffers: await Promise.all(resources.map(resource =>
      decodeBgmResource(resource, context, decode))),
    names: resources.map(resource => resource.name.replace(/\.ogg$/i, "")),
  };
}

export function requiredBgmResource(library: BgmArchiveLibrary,
  path: string): BgmResource {
  const candidates = library.exactCanonicalCandidates(path);
  if (candidates.length !== 1)
    throw new Error(`${path} source 数量 ${candidates.length}。`);
  return candidates[0]!;
}

export function garageBgmResource(library: BgmArchiveLibrary,
  fallback: BgmResource): BgmResource {
  for (const path of GARAGE_MUSIC_PATHS) {
    const candidates = library.exactCanonicalCandidates(path);
    if (candidates.length > 1)
      throw new Error(`${path} source 数量 ${candidates.length}。`);
    if (candidates.length === 1) return candidates[0]!;
  }
  return fallback;
}
