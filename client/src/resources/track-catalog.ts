import { extraTrackChoices, resourceTracks, resourceTrackMetadata, type ExtraTrackCategory } from "./extra-tracks";
import { trackMetadataOverride } from "./track-overrides";
import { attribute, decodeBinaryXml, type BinaryXmlNode } from "../codecs/binary-xml";
import { customItemTrackChoices, customMapMetadata, customTrackChoices } from "../mapeditor/custom-tracks";
import { MANUAL_ITEM_TRACKS } from "./manual-tracks";
import { XYY_TRACK_TITLES } from "./xyy-tracks";
import { trackDisplayTitle } from "./track-names";
import { taiwanTrack, taiwanTrackMetadata, TAIWAN_ITEM_TRACK_IDS } from "./taiwan-tracks";
import { deduplicateTrackChoices } from "./track-duplicates";
import { DEATHMATCH_TRACK_IDS, isDeathmatchTrack } from "../multiplayer/lobby-deathmatch-mode";

/** A virtual file mounted from a Rho/Rho5 archive or a loose Data file. */
export interface TrackResource {
  readonly name: string;
  readonly extension: string;
  readonly virtualPath: string;
  readonly canonicalPath?: string;
  readonly sourceName: string;
  bytes(): Promise<Uint8Array>;
}

export interface TrackMetadata {
  resourceCategory?: ExtraTrackCategory;
  id: string;
  gameType?: string;
  laps?: number;
  difficulty?: number;
  showLapUi?: boolean;
  folder?: string;
  theme?: string;
  texTheme?: string;
  bgmTheme?: string;
  bgmFile?: string;
  choosable?: boolean;
  blocked?: boolean;
  cnTitle?: string;
  speedPool: boolean;
  crazy?: boolean;
  /** track_crz is a sibling model with its own laps and difficulty. */
  crazyVariant?: { laps?: number; difficulty?: number };
  isOnlyItemTrack?: boolean;
  isOnlyRoadBlockTrack?: boolean;
  isOnlyTraining?: boolean;
  /** Road collision extent in client units (the release grid is 2000). */
  roadExtent?: number;
}

export interface TrackChoice {
  duplicateAliases?: readonly TrackChoice[];
  resourceCategory?: ExtraTrackCategory;
  id: string;
  path: string;
  title: string;
  theme: string;
  gameType: "item" | "speed";
  difficulty: number;
  reverse?: boolean;
}

export interface RandomTrackGroup {
  id: string;
  gameType: "item" | "speed";
  randomType: string;
  level?: number;
  displayTrackIds: string[];
  selectionGameTypes: ("item" | "speed")[];
  trackIds: string[];
  cardToken: string;
}

/** The small part of the legacy resource library that the track business uses. */
export interface TrackLibrary {
  files: TrackResource[];
  trackTitlePromise?: Promise<Map<string, { title: string; trackId: string }>>;
  trackMetadataPromise?: Promise<TrackMetadata[]>;
  mapAssets(): TrackResource[];
  trackTitles(): Promise<Map<string, { title: string; trackId: string }>>;
  trackMetadataCatalog(): Promise<TrackMetadata[]>;
  timeAttackTrackCatalog(): Promise<TrackChoice[]>;
  findSibling(path: string, names: string[]): TrackResource | undefined;
}

const THEMES = [
  "steam", "forest", "desert", "village", "ice", "tomb", "mine", "northeu",
  "factory", "pirate", "fairy", "moonhill", "gold", "china", "castle", "nymph",
  "mechanic", "xyy", "wkc", "brodi", "park", "beach", "transFormer",
  "jurassic", "world", "nemo", "sword", "god", "abyss", "camelot",
  "olympos", "korea", "mabi", "maple", "fengshen", "panda",
] as const;

function folderName(path: string): string {
  const segments = path.split("/").filter(Boolean);
  return segments.length > 1
    ? segments[segments.length - 2]!
    : segments[0]?.replace(/\.[^.]+$/, "") || "Unknown";
}

/** Exclude ambiguous duplicate model paths before building a selectable map list. */
export function uniqueFolderAssets(files: readonly TrackResource[]): TrackResource[] {
  const byFolder = new Map<string, TrackResource[]>();
  for (const file of files) {
    const path = file.canonicalPath ?? file.virtualPath;
    const folder = path.slice(0, Math.max(0, path.lastIndexOf("/"))).toLowerCase();
    byFolder.set(folder, [...(byFolder.get(folder) ?? []), file]);
  }
  return [...byFolder.values()].filter(group => group.length === 1).map(group => group[0]!);
}

export function mapAssets(library: Pick<TrackLibrary, "files">): TrackResource[] {
  return uniqueFolderAssets(library.files.filter(file =>
    file.extension === "1s" && file.name.toLowerCase() === "track.1s"));
}

export async function mapCatalog(library: TrackLibrary): Promise<{
  path: string; name: string; internalId: string; subtitle: string; source: string;
}[]> {
  const titles = await library.trackTitles();
  return library.mapAssets().map(file => {
    const internalId = folderName(file.virtualPath).replace(/^track_/, "");
    const title = titles.get(internalId);
    return {
      path: file.virtualPath,
      name: title?.title ?? internalId,
      internalId,
      subtitle: `${title?.trackId ?? internalId} · 结构候选`,
      source: file.sourceName,
    };
  });
}

function booleanAttribute(value: string | undefined): boolean | undefined {
  if (value === undefined) return undefined;
  if (value.toLowerCase() === "true") return true;
  if (value.toLowerCase() === "false") return false;
  throw new Error(`track metadata boolean 值无效：${value}。`);
}

function localizedTitles(root: BinaryXmlNode | undefined): Map<string, string> {
  const titles = new Map<string, string>();
  root?.children.forEach(node => {
    const id = attribute(node, "id");
    const name = attribute(node, "name")?.trim();
    if (id && name) titles.set(id, name);
  });
  return titles;
}

function speedPoolIds(root: BinaryXmlNode | undefined): Set<string> {
  const ids = new Set<string>();
  root?.children.filter(node => node.name === "RandomTrackSet" &&
    attribute(node, "gameType") === "speed").forEach(set =>
    set.children.forEach(node => {
      const id = attribute(node, "id");
      if (id) ids.add(id);
    }));
  return ids;
}

function metadataFromNode(
  node: BinaryXmlNode,
  titles: Map<string, string>,
  speedPool: Set<string>,
): TrackMetadata | undefined {
  const id = attribute(node, "id");
  if (!id) return undefined;
  const rawLaps = Number(attribute(node, "laps"));
  const rawDifficulty = Number(attribute(node, "difficulty"));
  const showLapUi = attribute(node, "showLapUI");
  return {
    id,
    gameType: attribute(node, "gameType"),
    laps: Number.isInteger(rawLaps) && rawLaps > 0 ? rawLaps : undefined,
    difficulty: Number.isInteger(rawDifficulty) && rawDifficulty >= 0 ? rawDifficulty : undefined,
    showLapUi: showLapUi === undefined ? undefined : showLapUi.toLowerCase() === "true",
    folder: attribute(node, "folder"),
    theme: attribute(node, "theme"),
    texTheme: attribute(node, "texTheme"),
    bgmTheme: attribute(node, "bgmTheme"),
    bgmFile: attribute(node, "bgmFile"),
    choosable: booleanAttribute(attribute(node, "choosable")),
    blocked: booleanAttribute(attribute(node, "blocked")),
    // 喜羊羊赛道在 trackLocale@cn 里没有名字（xyy-tracks.ts）
    cnTitle: titles.get(id) ?? XYY_TRACK_TITLES[id],
    speedPool: speedPool.has(id),
    crazy: booleanAttribute(attribute(node, "crazy")),
    isOnlyItemTrack: booleanAttribute(attribute(node, "isOnlyItemTrack")),
    isOnlyRoadBlockTrack: booleanAttribute(attribute(node, "isOnlyRoadBlockTrack")),
    isOnlyTraining: booleanAttribute(attribute(node, "isOnlyTraining")),
  };
}

/** Read the regional title and random lists once, then parse the first valid track table. */
export function trackMetadataCatalog(library: TrackLibrary): Promise<TrackMetadata[]> {
  return library.trackMetadataPromise ??= (async () => {
    const isCommon = (file: TrackResource) =>
      /track_?\/common\//i.test(file.virtualPath) || /track_common/i.test(file.sourceName);
    const tables = library.files.filter(file => /^track@zz\.bml$/i.test(file.name) && isCommon(file));
    const locale = library.files.find(file => file.name.toLowerCase() === "tracklocale@cn.bml" && isCommon(file));
    const random = library.files.find(file => file.name.toLowerCase() === "randomtrack@cn.bml" && isCommon(file));
    const localeRoot = locale ? decodeBinaryXml(await locale.bytes()) : undefined;
    const randomRoot = random ? decodeBinaryXml(await random.bytes()) : undefined;
    const titles = localizedTitles(localeRoot);
    const pool = speedPoolIds(randomRoot);
    for (const table of tables) {
      try {
        const rows = decodeBinaryXml(await table.bytes()).children;
        const crazy = new Map(rows.filter(node => node.name === "track_crz")
          .map(node => [attribute(node, "refId"), node]));
        return rows.filter(node => node.name === "track")
          .flatMap(node => {
            const metadata = metadataFromNode(node, titles, pool);
            if (!metadata) return [];
            const variant = crazy.get(metadata.id);
            if (variant) metadata.crazyVariant = {
              difficulty: Number(attribute(variant, "difficulty")) || metadata.difficulty,
              laps: Number(attribute(variant, "laps")) || metadata.laps,
            };
            return [metadata];
          });
      } catch { /* The release tries the next regional table. */ }
    }
    return [];
  })();
}

export async function trackTitles(library: TrackLibrary): Promise<Map<string, { title: string; trackId: string }>> {
  // Only metadata is cached: display titles follow the currently selected language.
  const titles = new Map<string, { title: string; trackId: string }>();
  for (const track of await library.trackMetadataCatalog()) {
    const title = { title: trackDisplayTitle(track.id, track.cnTitle ?? track.id), trackId: track.id };
    titles.set(track.id, title);
    titles.set(track.folder ?? track.id, title);
  }
  for (const resource of resourceTracks(library)) {
    const imported = taiwanTrack(resource.id);
    if (imported && (!titles.has(imported.folder) || imported.modelFile === "track.1s"))
      titles.set(imported.folder, { title: imported.title, trackId: imported.id });
  }
  return titles;
}

export async function trackMetadata(library: TrackLibrary, id: string): Promise<TrackMetadata | undefined> {
  // 地图工坊的自制地图不在赛道表里
  const custom = customMapMetadata(id);
  if (custom) return custom;
  const override = trackMetadataOverride(id);
  if (override) return override;
  const imported = taiwanTrackMetadata(id);
  if (imported) {
    const resource = resourceTracks(library).find(track => track.id.toLowerCase() === id.toLowerCase());
    if (resource) return resourceTrackMetadata(resource, imported);
  }
  const tracks = await library.trackMetadataCatalog();
  const find = (key: string) => tracks.find(track => track.id === key) ??
    tracks.find(track => track.folder === key);
  const source = find(id) ?? find(id.replace(/_rvs$/i, ""));
  if (source && selectable(source) && source.cnTitle &&
      ["item", "speed"].includes(source.gameType ?? "speed")) return source;
  const resource = resourceTracks(library).find(track => track.id.toLowerCase() === id.toLowerCase());
  return resource ? resourceTrackMetadata(resource, source ??
    tracks.find(track => (track.folder ?? track.id).toLowerCase() === resource.folder.toLowerCase())) : source;
}

function selectable(track: TrackMetadata): boolean {
  return track.choosable !== false && track.blocked !== true &&
    track.crazy !== true && track.isOnlyItemTrack !== true &&
    track.isOnlyRoadBlockTrack !== true && track.laps !== undefined;
}

function trackTheme(track: TrackMetadata): string | undefined {
  return track.theme ?? THEMES.find(theme => track.id.startsWith(theme));
}

/**
 * Resolve accepted metadata to exact model assets, followed by the reverse
 * siblings `reverseAllowed` keeps.
 */
async function resolveTrackCatalog(library: TrackLibrary,
  accept: (metadata: TrackMetadata) => "item" | "speed" | undefined,
  reverseAllowed: (metadata: TrackMetadata) => boolean): Promise<TrackChoice[]> {
  const models = new Map(library.mapAssets().map(file => [
    folderName(file.virtualPath).replace(/^track_/, "").toLowerCase(), file,
  ]));
  const normal: TrackChoice[] = [];
  const reversed: TrackChoice[] = [];
  for (const metadata of await library.trackMetadataCatalog()) {
    const gameType = accept(metadata);
    if (!gameType) continue;
    const model = models.get((metadata.folder ?? metadata.id).toLowerCase());
    const theme = trackTheme(metadata);
    if (!model || !theme || !metadata.cnTitle || metadata.difficulty === undefined) continue;
    normal.push({
      id: metadata.id,
      path: model.virtualPath,
      title: trackDisplayTitle(metadata.id, metadata.cnTitle),
      theme,
      gameType,
      difficulty: metadata.difficulty,
    });
    const reverse = reverseAllowed(metadata)
      ? library.findSibling(model.virtualPath, ["track_rvs.1s"]) : undefined;
    if (reverse) reversed.push({
      id: `${metadata.id}_rvs`,
      path: reverse.virtualPath,
      title: trackDisplayTitle(`${metadata.id}_rvs`, `[反]${metadata.cnTitle}`),
      theme,
      gameType,
      difficulty: metadata.difficulty,
      reverse: true,
    });
  }
  return [...normal, ...reversed];
}

/**
 * Resolve metadata to exact model assets, including reverse track siblings,
 * then the mounted 地图工坊 maps (custom-tracks.ts).
 */
export async function timeAttackTrackCatalogAll(library: TrackLibrary): Promise<TrackChoice[]> {
  const release = await resolveTrackCatalog(library, metadata => {
    const gameType = metadata.gameType ?? "speed";
    return (gameType === "item" || gameType === "speed") && selectable(metadata)
      ? gameType : undefined;
  }, () => true);
  release.push(...extraTrackChoices(library, await library.trackMetadataCatalog(), release));
  const custom = customTrackChoices().filter(choice =>
    library.findSibling(choice.path, ["track.1s"]) !== undefined);
  return custom.length ? [...release, ...custom] : release;
}

/** The picker hides reviewed aliases; IDs and assets remain in the complete catalog. */
export async function timeAttackTrackCatalog(library: TrackLibrary): Promise<TrackChoice[]> {
  return deduplicateTrackChoices(await timeAttackTrackCatalogAll(library));
}

/**
 * The five original arena maps have gameType="death" and no lap requirement.
 * Only the picker adapter calls them "speed"; their resource metadata remains
 * unchanged, and they never enter ordinary speed or item room catalogues.
 */
export async function deathmatchTrackCatalog(library: TrackLibrary): Promise<TrackChoice[]> {
  const tracks = await resolveTrackCatalog(library,
    metadata => metadata.gameType === "death" && isDeathmatchTrack(metadata.id) ? "speed" : undefined,
    () => false);
  return DEATHMATCH_TRACK_IDS.flatMap(id => {
    const track = tracks.find(candidate => candidate.id === id);
    return track ? [track] : [];
  });
}

/** Regional availability from trackLocale@cn for item rooms and random draws. */
export interface TrackLocaleRule {
  blocked?: boolean;
  choosable?: boolean;
  /** The practice track (城镇 自由练习场) is marked here, not in track@zz. */
  isOnlyTraining?: boolean;
  /** Item cube theme folder that replaces the track's own theme. */
  customItemCube?: string;
}

export interface TrackLocaleRules {
  /** `<track id>` rows. */
  tracks: ReadonlyMap<string, TrackLocaleRule>;
  /** `<track_rvs refId>` rows: the reverse tracks this region offers. */
  reverse: ReadonlyMap<string, TrackLocaleRule>;
}

const trackLocaleRuleCache = new WeakMap<object, Promise<TrackLocaleRules>>();

function lenientBoolean(value: string | undefined): boolean | undefined {
  const normalized = value?.trim().toLowerCase();
  return normalized === "true" ? true : normalized === "false" ? false : undefined;
}

function localeRule(node: BinaryXmlNode): TrackLocaleRule {
  const blocked = lenientBoolean(attribute(node, "blocked"));
  const choosable = lenientBoolean(attribute(node, "choosable"));
  const isOnlyTraining = lenientBoolean(attribute(node, "isOnlyTraining"));
  const customItemCube = attribute(node, "customItemCube")?.trim();
  return {
    ...(blocked === undefined ? {} : { blocked }),
    ...(choosable === undefined ? {} : { choosable }),
    ...(isOnlyTraining === undefined ? {} : { isOnlyTraining }),
    ...(customItemCube ? { customItemCube } : {}),
  };
}

/** Parse the `blocked`, `choosable`, `isOnlyTraining` and `customItemCube` rows of trackLocale@cn. */
export function trackLocaleRulesFromBml(root: BinaryXmlNode): TrackLocaleRules {
  const tracks = new Map<string, TrackLocaleRule>();
  const reverse = new Map<string, TrackLocaleRule>();
  for (const node of root.children) {
    if (node.name === "track") {
      const id = attribute(node, "id");
      if (id) tracks.set(id, localeRule(node));
    } else if (node.name === "track_rvs") {
      const id = attribute(node, "refId");
      if (id) reverse.set(id, localeRule(node));
    }
  }
  return { tracks, reverse };
}

/** The trackLocale@cn rules of a library, read once. */
export function trackLocaleRules(library: Pick<TrackLibrary, "files">): Promise<TrackLocaleRules> {
  let rules = trackLocaleRuleCache.get(library);
  if (!rules) {
    rules = (async () => {
      const locale = library.files.find(file =>
        file.name.toLowerCase() === "tracklocale@cn.bml" &&
        (/track_?\/common\//i.test(file.virtualPath) || /track_common/i.test(file.sourceName)));
      return locale ? trackLocaleRulesFromBml(decodeBinaryXml(await locale.bytes()))
        : { tracks: new Map(), reverse: new Map() };
    })();
    trackLocaleRuleCache.set(library, rules);
  }
  return rules;
}

function available(rule: TrackLocaleRule | undefined): boolean {
  return rule?.blocked !== true && rule?.choosable !== false && rule?.isOnlyTraining !== true;
}

/**
 * Whether an item room may race on a track: `gameType="item"` (the five
 * `isOnlyItemTrack` tracks included), not blocked or unchoosable in track@zz
 * or trackLocale@cn, and not a crazy, roadblock-only or training track. On
 * p3553 every track this keeps has item cubes in its track.1s; the only
 * cube-less item track with a model is the training track village_I11.
 */
export function itemTrackSelectable(metadata: TrackMetadata, rule?: TrackLocaleRule): boolean {
  return metadata.gameType === "item" && metadata.laps !== undefined &&
    metadata.choosable !== false && metadata.blocked !== true && metadata.crazy !== true &&
    metadata.isOnlyRoadBlockTrack !== true && metadata.isOnlyTraining !== true &&
    available(rule);
}

/**
 * Tracks of 道具赛 rooms (ITEM_MODE.md 2). A reverse track needs its
 * trackLocale@cn `track_rvs` row, which lists the region's reverse tracks.
 */
async function standardItemTracks(library: TrackLibrary): Promise<TrackChoice[]> {
  const rules = await trackLocaleRules(library);
  const release = await resolveTrackCatalog(library,
    metadata => itemTrackSelectable(metadata, rules.tracks.get(metadata.id)) ? "item" : undefined,
    metadata => rules.reverse.has(metadata.id) && available(rules.reverse.get(metadata.id)));
  // CN locale rows omit Korea titles/reverse availability and its original
  // folders are unmounted. Use the verified TW choices with their exact paths.
  release.push(...extraTrackChoices(library, await library.trackMetadataCatalog(), release)
    .filter(track => (TAIWAN_ITEM_TRACK_IDS.has(track.id) || isCrazyTrack(track.id)) && track.gameType === "item"));
  return release;
}

export async function itemTrackCatalog(library: TrackLibrary): Promise<TrackChoice[]> {
  const release = await standardItemTracks(library);
  // The exact CN models below also have item cubes. Keep them out of the
  // regional random pool, alongside manually selected workshop maps.
  release.push(...extraTrackChoices(library, await library.trackMetadataCatalog(), release)
    .filter(track => MANUAL_ITEM_TRACKS.has(track.id))
    .map(track => ({ ...track, gameType: "item" as const })));
  // 地图工坊：已发布、带道具箱的地图（server-go/MAPS.md）
  const custom = customItemTrackChoices().filter(choice =>
    library.findSibling(choice.path, ["track.1s"]) !== undefined);
  return custom.length ? [...release, ...custom] : release;
}

// Preserve IDs used by saved KSVs and by the settlement catalogue.
export const isCrazyTrack = (id: string) => id.endsWith("__crz") && !taiwanTrack(id);

const SPECIAL_RANDOM_TYPES = new Set(["hot1", "hot2", "hot3", "hot4", "hot5", "crazy", "clubSpeed"]);
const NEW_TRACK_DISPLAY_LIMIT = 10;

function randomCardToken(type: string, level: number | undefined): string | undefined {
  if (type === "all") return "allRandom_TimeAttack@zz";
  if (type === "speedAll") return "speedAllRandom_TimeAttack@zz";
  if (type === "new" || type === "reverse" || type === "crazy") return `${type}Random_TimeAttack@zz`;
  if (type === "clubSpeed") return "leagueRandom_TimeAttack@zz";
  if (/^hot[1-5]$/.test(type) && level !== undefined) return `${type}Random_TimeAttack@zz`;
  return undefined;
}

/** Preserve card ordering and the release's separate display/selection lists. */
export function randomTrackGroupsFromBml(
  root: BinaryXmlNode,
  tracks: readonly TrackChoice[],
): RandomTrackGroup[] {
  const groups: RandomTrackGroup[] = [];
  const byId = new Map(tracks.map(track => [track.id, track]));
  const add = (
    gameType: "item" | "speed",
    randomType: string,
    level: number | undefined,
    requestedIds: string[],
    selectionGameTypes: ("item" | "speed")[] = [gameType],
    explicitToken?: string,
  ) => {
    const uniqueIds = [...new Set(requestedIds)];
    const displayTrackIds = randomType === "new"
      ? uniqueIds.slice(0, NEW_TRACK_DISPLAY_LIMIT) : uniqueIds;
    const trackIds = uniqueIds.filter(id => {
      const track = byId.get(id);
      return track !== undefined && selectionGameTypes.includes(track.gameType);
    });
    if (trackIds.length === 0) return;
    const cardToken = explicitToken ?? randomCardToken(randomType, level);
    if (!cardToken) return;
    const id = `${gameType}:${randomType}:${level ?? 0}`;
    if (!groups.some(group => group.id === id)) groups.push({
      id, gameType, randomType, level, displayTrackIds,
      selectionGameTypes, trackIds, cardToken,
    });
  };

  for (const list of root.children.filter(node => node.name === "RandomTrackList")) {
    const type = attribute(list, "randomType");
    if (type !== "new" && type !== "reverse") continue;
    const ids = list.children.flatMap(node => {
      const id = attribute(node, "id");
      return id ? [id] : [];
    });
    for (const gameType of ["item", "speed"] as const)
      add(gameType, type, undefined, ids, ["item", "speed"]);
  }
  for (const set of root.children.filter(node => node.name === "RandomTrackSet")) {
    const gameType = attribute(set, "gameType");
    const type = attribute(set, "randomType");
    if ((gameType !== "item" && gameType !== "speed") || !type ||
        !SPECIAL_RANDOM_TYPES.has(type)) continue;
    const rawLevel = Number(attribute(set, "level"));
    const level = Number.isInteger(rawLevel) && rawLevel > 0 ? rawLevel : undefined;
    const ids = set.children.flatMap(node => {
      const id = attribute(node, "id");
      return id ? [id] : [];
    });
    // gameType on a popularity set describes the room. The CN speed hot1
    // list explicitly includes six item courses playable in speed races.
    const mixed = gameType === "speed" && type.startsWith("hot");
    add(gameType, type, level, type === "crazy"
      ? ids.map(id => byId.has(id) ? id : id.replace(/_crz$/, "__crz")) : ids,
      mixed ? ["item", "speed"] : [gameType]);
  }

  const normal = tracks.filter(track => !track.reverse && !isCrazyTrack(track.id)).map(track => track.id);
  add("item", "all", undefined, normal, ["item"], "allRandom_TimeAttack@zz");
  add("speed", "all", undefined, normal, ["item", "speed"], "allRandom_TimeAttack@zz");
  add("speed", "speedAll", undefined,
    tracks.filter(track => !track.reverse && track.gameType === "speed").map(track => track.id),
    ["speed"], "speedAllRandom_TimeAttack@zz");
  const reverse = tracks.filter(track => track.reverse).map(track => track.id);
  add("item", "reverse", undefined, reverse);
  add("speed", "reverse", undefined, reverse);
  return groups;
}

export async function timeAttackRandomTrackGroups(library: TrackLibrary): Promise<RandomTrackGroup[]> {
  const random = library.files.find(file =>
    file.name.toLowerCase() === "randomtrack@cn.bml" &&
    (/track_?\/common\//i.test(file.virtualPath) || /track_common/i.test(file.sourceName)));
  if (!random) return [];
  const root = decodeBinaryXml(await random.bytes());
  const tracks = (await timeAttackTrackCatalogAll(library)).filter(track => !track.resourceCategory);
  const rules = await trackLocaleRules(library);
  const open = (id: string) => available(id.endsWith("_rvs")
    ? rules.reverse.get(id.slice(0, -4)) : rules.tracks.get(id));
  // Keep the full catalog available for manual picks and replays. Only
  // offer regional race tracks on speed cards, including the computed pools.
  return randomTrackGroupsFromBml(root, tracks).flatMap(group => {
    if (group.gameType !== "speed" || group.randomType === "clubSpeed") return [group];
    const trackIds = group.trackIds.filter(open);
    return trackIds.length ? [drawableDisplay({ ...group, trackIds })] : [];
  });
}

/** Random cards of 道具赛 rooms: the item groups drawn from the item track catalog. */
export async function itemRandomTrackGroups(library: TrackLibrary): Promise<RandomTrackGroup[]> {
  const random = library.files.find(file =>
    file.name.toLowerCase() === "randomtrack@cn.bml" &&
    (/track_?\/common\//i.test(file.virtualPath) || /track_common/i.test(file.sourceName)));
  if (!random) return [];
  const root = decodeBinaryXml(await random.bytes());
  // 自制地图不进随机池：游戏节点只从官方道具赛道里抽。
  const catalog = await standardItemTracks(library);
  const importedReverse = catalog.filter(track => track.reverse &&
    TAIWAN_ITEM_TRACK_IDS.has(track.id)).map(track => track.id);
  return randomTrackGroupsFromBml(root, catalog)
    .filter(group => group.gameType === "item" && group.trackIds.length > 0)
    .map(group => group.randomType === "reverse" ? { ...group,
      trackIds: [...new Set([...group.trackIds, ...importedReverse])],
      displayTrackIds: [...new Set([...group.displayTrackIds, ...importedReverse])],
    } : group)
    .map(drawableDisplay);
}

/**
 * Cards list only tracks their group can draw. 新图 previews the first ten
 * drawable tracks, while a race can draw any track from the full new list.
 */
function drawableDisplay(group: RandomTrackGroup): RandomTrackGroup {
  const drawable = new Set(group.trackIds);
  const displayTrackIds = group.randomType === "new"
    ? group.trackIds.slice(0, NEW_TRACK_DISPLAY_LIMIT)
    : group.displayTrackIds.filter(id => drawable.has(id));
  return { ...group, displayTrackIds };
}

export async function timeAttackRandomTrackNames(library: TrackLibrary): Promise<Map<string, string>> {
  const names = new Map<string, string>();
  for (const track of await library.trackMetadataCatalog()) {
    const title = trackDisplayTitle(track.id, track.cnTitle ?? track.id);
    for (const id of [track.id, track.folder].filter((value): value is string => !!value)) {
      names.set(id, title);
      names.set(`${id}_rvs`, trackDisplayTitle(`${track.id}_rvs`, `[反]${title}`));
    }
  }
  return names;
}
