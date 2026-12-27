import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { inflateSync } from "node:zlib";

import { attribute, decodeBinaryXml, type BinaryXmlNode } from "../codecs/binary-xml";
import { CLIENT_UPDATE_CONTAINERS } from "../codecs/client-update";
import { RhoReader } from "../codecs/rho";
import type { RhoArchiveIndex } from "./archive-index";
import { XYY_TRACK_TITLES } from "./xyy-tracks";
import { trackDisplayTitle } from "./track-names";
import {
  itemRandomTrackGroups, itemTrackCatalog, mapAssets, mapCatalog, timeAttackRandomTrackGroups,
  timeAttackRandomTrackNames, timeAttackTrackCatalog, timeAttackTrackCatalogAll, trackLocaleRules, trackMetadata,
  trackMetadataCatalog, trackTitles, type RandomTrackGroup, type TrackChoice, type TrackLibrary,
  type TrackLocaleRules, type TrackResource,
} from "./track-catalog";

const project = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const release = readFileSync(path.resolve(project, "../recovered/formatted/index.js"), "utf8");

function between(start: string, end: string): string {
  const from = release.indexOf(start);
  const to = release.indexOf(end, from + start.length);
  assert.ok(from >= 0 && to > from, `release segment ${start}`);
  return release.slice(from, to);
}

// Evaluate the original release class and its track helpers. Binary XML decoding
// and attribute access are held equal so this compares catalog behavior itself.
const source = [
  between("class Sw {", "\nconst BZ = "),
  between("const BZ = ", "\nasync function NZ("),
  between("function O3(", "\nfunction nQ("),
  between("function Ge(", "\nfunction iQ("),
  "return Sw;",
].join("\n");
const ReleaseLibrary = new Function("s2", "T", source)(decodeBinaryXml, attribute) as new (input: {
  files: TrackResource[];
  archives: unknown[];
  errors: unknown[];
  warnings: unknown[];
  region: string;
  manifestAvailable: boolean;
  manifestMountPaths: Set<string>;
  archiveIndexes: { rho: unknown[]; rho5: unknown[] };
}) => TrackLibrary;

class AuthoredLibrary extends ReleaseLibrary {
  mapAssets() { return mapAssets(this); }
  mapCatalog() { return mapCatalog(this); }
  trackMetadataCatalog() { return trackMetadataCatalog(this); }
  trackTitles() { return trackTitles(this); }
  trackMetadata(id: string) { return trackMetadata(this, id); }
  timeAttackTrackCatalog() { return timeAttackTrackCatalog(this); }
  timeAttackRandomTrackGroups() { return timeAttackRandomTrackGroups(this); }
  timeAttackRandomTrackNames() { return timeAttackRandomTrackNames(this); }
}

function encode(node: BinaryXmlNode): Uint8Array {
  const pieces: Buffer[] = [];
  const integer = (value: number) => {
    const bytes = Buffer.alloc(4);
    bytes.writeUInt32LE(value);
    pieces.push(bytes);
  };
  const string = (value: string) => {
    integer(value.length);
    pieces.push(Buffer.from(value, "utf16le"));
  };
  const write = (value: BinaryXmlNode) => {
    string(value.name);
    string(value.text);
    integer(value.attributes.length);
    for (const item of value.attributes) {
      string(item.name);
      string(item.value);
    }
    integer(value.children.length);
    value.children.forEach(write);
  };
  write(node);
  return new Uint8Array(Buffer.concat(pieces));
}

function node(name: string, attributes: Record<string, string> = {}, children: BinaryXmlNode[] = []): BinaryXmlNode {
  return { name, text: "", attributes: Object.entries(attributes).map(([key, value]) => ({ name: key, value })), children };
}

function file(virtualPath: string, bytes: Uint8Array = new Uint8Array(), canonicalPath = virtualPath): TrackResource {
  const name = virtualPath.split("/").at(-1)!;
  return {
    name,
    extension: name.split(".").at(-1)!.toLowerCase(),
    virtualPath,
    canonicalPath,
    sourceName: virtualPath.split("/")[0] + ".rho",
    bytes: async () => bytes,
  };
}

function fixtureFiles(): TrackResource[] {
  const track = node("trackList", {}, [
    node("track", { id: "ice_peak", folder: "ice_peak", gameType: "speed", laps: "3", difficulty: "2" }),
    node("track", { id: "desert_town", folder: "desert_town", gameType: "item", laps: "2", difficulty: "1", theme: "desert" }),
    node("track", { id: "ice_hidden", gameType: "speed", laps: "3", difficulty: "3", blocked: "true" }),
    node("track", { id: "ice_training", gameType: "speed", laps: "1", difficulty: "0", isOnlyTraining: "true" }),
    node("track", { id: "ice_lapless", gameType: "speed", difficulty: "2" }),
  ]);
  const locale = node("trackLocale", {}, [
    node("track", { id: "ice_peak", name: "冰峰" }),
    node("track", { id: "desert_town", name: "沙漠镇" }),
    node("track", { id: "ice_training", name: "训练道" }),
  ]);
  const random = node("randomTrack", {}, [
    node("RandomTrackList", { randomType: "new" }, [
      node("track", { id: "ice_peak" }), node("track", { id: "desert_town" }),
      node("track", { id: "ice_peak" }), node("track", { id: "absent" }),
    ]),
    node("RandomTrackSet", { randomType: "hot1", gameType: "speed", level: "1" }, [
      node("track", { id: "ice_peak" }), node("track", { id: "desert_town" }),
    ]),
    node("RandomTrackList", { randomType: "reverse" }, [
      node("track", { id: "ice_peak_rvs" }),
    ]),
  ]);
  return [
    file("track_/common/bad/track@zz.bml", Uint8Array.of(0)),
    file("track_/common/track@zz.bml", encode(track)),
    file("track_/common/trackLocale@cn.bml", encode(locale)),
    file("track_/common/randomTrack@cn.bml", encode(random)),
    file("track_/ice_peak/track.1s"),
    file("track_/ice_peak/track_rvs.1s"),
    file("track_/desert_town/track.1s"),
    file("track_/ice_training/track.1s"),
    file("track_/unused/track.1s"),
    file("other_/duplicate/track.1s", new Uint8Array(), "track_/unused/track.1s"),
  ];
}

function library<T extends TrackLibrary>(Constructor: new (input: any) => T, files: TrackResource[]): T {
  return new Constructor({
    files, archives: [], errors: [], warnings: [], region: "cn", manifestAvailable: false,
    manifestMountPaths: new Set<string>(), archiveIndexes: { rho: [], rho5: [] },
  });
}

// Compared with the old web release, CN speed popularity cards draw the
// full listed set and speed room cards omit regionally unavailable courses.
function expectedRandomGroups(groups: RandomTrackGroup[], tracks: TrackChoice[], rules: TrackLocaleRules) {
  const eligible = new Set(tracks.filter(track => {
    const rule = track.reverse ? rules.reverse.get(track.id.slice(0, -4)) : rules.tracks.get(track.id);
    return !rule?.blocked && !rule?.isOnlyTraining && rule?.choosable !== false;
  }).map(track => track.id));
  return groups.map(group => {
    if (group.gameType !== "speed" || group.randomType === "clubSpeed") return group;
    const hot = group.randomType.startsWith("hot");
    const trackIds = (hot ? group.displayTrackIds : group.trackIds).filter(id => eligible.has(id));
    return { ...group, trackIds, selectionGameTypes: hot ? ["item", "speed"] : group.selectionGameTypes,
      displayTrackIds: group.randomType === "new" ? trackIds.slice(0, 10) : trackIds };
  });
}

test("Sw 赛道资产、目录与原始 release 一致，竞速随机卡使用国服名单", async () => {
  const files = fixtureFiles();
  const original = library(ReleaseLibrary, files) as TrackLibrary & {
    mapCatalog(): Promise<unknown>;
    trackMetadata(id: string): Promise<unknown>;
    timeAttackRandomTrackGroups(): Promise<RandomTrackGroup[]>;
    timeAttackRandomTrackNames(): Promise<unknown>;
  };
  const authored = library(AuthoredLibrary, files);
  assert.deepEqual(authored.mapAssets(), original.mapAssets());
  assert.deepEqual(await authored.mapCatalog(), await original.mapCatalog());
  assert.deepEqual(await authored.trackMetadataCatalog(), await original.trackMetadataCatalog());
  assert.deepEqual(await authored.trackTitles(), await original.trackTitles());
  assert.deepEqual(await authored.trackMetadata("ice_peak_rvs"), await original.trackMetadata("ice_peak_rvs"));
  assert.deepEqual(await authored.trackMetadata("desert_town"), await original.trackMetadata("desert_town"));
  const tracks = await timeAttackTrackCatalogAll(authored);
  assert.deepEqual(tracks.filter(track => !track.resourceCategory), await original.timeAttackTrackCatalog());
  assert.ok(tracks.some(track => track.id === "ice_peak_rvs"));
  assert.ok(tracks.some(track => track.id === "desert_town"));
  const groups = await authored.timeAttackRandomTrackGroups();
  assert.deepEqual(groups, expectedRandomGroups(await original.timeAttackRandomTrackGroups(),
    await original.timeAttackTrackCatalog(), await trackLocaleRules(authored)));
  assert.deepEqual(groups.find(group => group.id === "speed:hot1:1")?.trackIds, ["ice_peak", "desert_town"]);
  assert.ok(groups.some(group => group.id === "speed:reverse:0"));
  assert.deepEqual(await authored.timeAttackRandomTrackNames(), await original.timeAttackRandomTrackNames());
  assert.equal(authored.trackMetadataCatalog(), authored.trackMetadataCatalog());
  // Titles are resolved again for the active locale; only raw metadata is cached.
  assert.deepEqual(await authored.trackTitles(), await authored.trackTitles());
});

test("Sw 对无效布尔赛道表与缺失随机表保持 release 回退行为", async () => {
  const invalid = file("track_/common/track@zz.bml", encode(node("trackList", {}, [
    node("track", { id: "ice_peak", laps: "3", blocked: "maybe" }),
  ])));
  const files = [invalid, file("track_/ice_peak/track.1s")];
  const original = library(ReleaseLibrary, files);
  const authored = library(AuthoredLibrary, files);
  assert.deepEqual(await authored.trackMetadataCatalog(), await original.trackMetadataCatalog());
  assert.deepEqual(await authored.timeAttackRandomTrackGroups(), []);
});

test("真实 p3553 赛道档案索引及 BML 与原始 release 生成相同赛道目录", async () => {
  const rawIndex = JSON.parse(inflateSync(readFileSync(path.resolve(project,
    "../mirror/__p3553/archive-index"))).toString("utf8")) as { rho: RhoArchiveIndex[] };
  const common = rawIndex.rho.find(archive => archive.name === "track_common.rho");
  assert.ok(common);
  const archiveBytes = readFileSync(path.resolve(project, "../mirror/p3553/track_common.rho"));
  const arrayBuffer = (bytes: Uint8Array): ArrayBuffer => Uint8Array.from(bytes).buffer as ArrayBuffer;
  const commonReader = new RhoReader({
    name: common.name,
    size: archiveBytes.length,
    arrayBuffer: async () => arrayBuffer(archiveBytes),
    slice: (start = 0, end = archiveBytes.length) => ({
      arrayBuffer: async () => arrayBuffer(archiveBytes.subarray(start, end)),
    }),
  }, common);

  const files: TrackResource[] = [];
  for (const archive of rawIndex.rho) {
    // This release comparison remains about the original CN resources. The
    // imported model/path/title contract is covered by taiwan-tracks.test.ts.
    if (/^track_tw_/i.test(archive.name) || CLIENT_UPDATE_CONTAINERS.includes(archive.name)) continue;
    const mount = archive.name.replace(/\.rho$/i, "");
    for (const raw of archive.files as { path: string; name: string; extension: string }[]) {
      if (!/^(?:track(?:_rvs)?\.1s|track@zz\.bml|trackLocale@cn\.bml|randomTrack@cn\.bml)$/i.test(raw.name)) continue;
      const virtualPath = `${mount}/${raw.path}`;
      files.push({
        name: raw.name,
        extension: raw.extension,
        virtualPath,
        canonicalPath: virtualPath,
        sourceName: archive.name,
        bytes: () => archive.name === common.name
          ? commonReader.read(raw.path)
          : Promise.reject(new Error(`Unexpected model decode: ${virtualPath}`)),
      });
    }
  }
  const original = library(ReleaseLibrary, files) as TrackLibrary & {
    mapCatalog(): Promise<unknown>;
    timeAttackRandomTrackGroups(): Promise<RandomTrackGroup[]>;
    timeAttackRandomTrackNames(): Promise<unknown>;
  };
  const authored = library(AuthoredLibrary, files);
  const originalMetadata = await original.trackMetadataCatalog();
  const authoredMetadata = await authored.trackMetadataCatalog();
  // 喜羊羊三张图（xyy-tracks.ts）：原版没有名字也没有模型，release 把它们
  // 滤掉；重建后多了名字和这三条赛道，其余逐项相同
  const restored = (id: string) => id.replace(/_rvs$/i, "") in XYY_TRACK_TITLES;
  const crazy = authoredMetadata.filter(track => track.crazyVariant);
  assert.equal(crazy.length, 9);
  for (const t of crazy)
    assert.deepEqual(t.crazyVariant, { laps: t.id === "world_I03" ? 2 : 3, difficulty: 2 });
  assert.deepEqual(authoredMetadata.map(({ crazyVariant: _, ...track }) =>
    restored(track.id) ? { ...track, cnTitle: undefined } : track), originalMetadata);
  const originalTracks = await original.timeAttackTrackCatalog();
  const authoredTracks = await timeAttackTrackCatalogAll(authored);
  assert.deepEqual(authoredTracks.filter(track => !restored(track.id) && !track.resourceCategory), originalTracks);
  assert.deepEqual(authoredTracks.filter(track => restored(track.id)).map(track => [track.id, track.title, track.theme, track.gameType]), [
    ["xyy_I01", "喜羊羊 青青草原", "xyy", "item"], ["xyy_R01", "喜羊羊 狼堡", "xyy", "speed"], ["xyy_R02", "喜羊羊 羊村", "xyy", "speed"],
  ]);
  assert.equal(authoredMetadata.length, 391);
  assert.equal(originalTracks.length, 262);
  // Only table-backed aliases get a localized title; raw structural assets
  // (for example mine_S02) keep their IDs even when a translation exists.
  const metadataIds = new Set(originalMetadata.map(track => track.id));
  assert.deepEqual((await authored.mapCatalog()).map(map => restored(map.internalId) ? { ...map, name: map.internalId } : map),
    ((await original.mapCatalog()) as Array<{ name: string; internalId: string; subtitle: string }>).map(map => {
      const id = map.subtitle.split(" · ")[0]!;
      return { ...map, name: metadataIds.has(id) && !restored(id) ? trackDisplayTitle(id, map.name) : map.name };
    }));
  // 随机组按目录抽图：重建的三张也进「全部」等组
  const withoutRestored = (groups: RandomTrackGroup[]) => groups.map(group => ({ ...group,
    displayTrackIds: group.displayTrackIds.filter(id => !restored(id)), trackIds: group.trackIds.filter(id => !restored(id)) }));
  const authoredGroups = await authored.timeAttackRandomTrackGroups();
  assert.deepEqual(withoutRestored(authoredGroups), expectedRandomGroups(await original.timeAttackRandomTrackGroups(),
    originalTracks, await trackLocaleRules(authored)));
  assert.ok(authoredGroups.some(group => group.trackIds.includes("xyy_R02")));
  const names = new Map(await authored.timeAttackRandomTrackNames());
  assert.equal(names.get("xyy_R02"), "喜羊羊 羊村");
  for (const id of names.keys()) if (restored(id)) names.set(id, id.endsWith("_rvs") ? `[反]${id.slice(0, -4)}` : id);
  const originalNames = await original.timeAttackRandomTrackNames() as Map<string, string>;
  const titleAliases = await original.trackTitles();
  const expectedNames = new Map([...originalNames].map(([id, title]) => {
    const reverse = id.endsWith("_rvs"), base = reverse ? id.slice(0, -4) : id;
    const sourceId = titleAliases.get(base)?.trackId ?? base;
    const fallback = reverse ? `[反]${trackDisplayTitle(sourceId, title.slice(3))}` : title;
    return [id, restored(sourceId) ? title : trackDisplayTitle(`${sourceId}${reverse ? "_rvs" : ""}`, fallback)];
  }));
  assert.deepEqual(names, expectedNames);
  assert.ok(authoredTracks.some(track => track.id === "forest_I01" && track.title === "森林 木桶"));
  assert.ok(authoredTracks.some(track => track.id.endsWith("_rvs") && track.reverse === true));
});

test("道具赛赛道：item 类型含仅道具赛道，排除 trackLocale@cn 屏蔽、不可选与练习赛道", async () => {
  const track = node("trackList", {}, [
    node("track", { id: "ice_peak", gameType: "speed", laps: "3", difficulty: "2" }),
    node("track", { id: "village_C01", gameType: "item", laps: "3", difficulty: "3",
      isOnlyItemTrack: "true" }),
    node("track", { id: "desert_town", gameType: "item", laps: "2", difficulty: "1", theme: "desert" }),
    node("track", { id: "tomb_locked", gameType: "item", laps: "3", difficulty: "2" }),
    node("track", { id: "tomb_runner", gameType: "item", laps: "3", difficulty: "2" }),
    node("track", { id: "tomb_practice", gameType: "item", laps: "1", difficulty: "0" }),
    node("track", { id: "tomb_zz", gameType: "item", laps: "3", difficulty: "2", choosable: "false" }),
  ]);
  const locale = node("trackLocale", {}, [
    node("track", { id: "ice_peak", name: "冰峰" }),
    node("track", { id: "village_C01", name: "城镇 手指（道具）" }),
    node("track", { id: "desert_town", name: "沙漠镇" }),
    node("track", { id: "tomb_locked", name: "墓地 锁", blocked: "true" }),
    node("track", { id: "tomb_runner", name: "[奔跑车手]墓地", choosable: "false" }),
    node("track", { id: "tomb_practice", name: "墓地 练习", isOnlyTraining: "true" }),
    node("track", { id: "tomb_zz", name: "墓地 不可选" }),
    node("track_rvs", { refId: "village_C01" }),
    node("track_rvs", { refId: "tomb_locked" }),
    node("track_rvs", { refId: "ice_peak" }),
    node("track_crz", { refId: "desert_town", name: "沙漠 疯狂" }),
  ]);
  const random = node("randomTrack", {}, [
    node("RandomTrackSet", { randomType: "hot1", gameType: "item", level: "1" }, [
      node("track", { id: "tomb_locked" }), node("track", { id: "village_C01" }),
      node("track", { id: "ice_peak" }),
    ]),
    node("RandomTrackSet", { randomType: "hot1", gameType: "speed", level: "1" }, [
      node("track", { id: "ice_peak" }), node("track", { id: "village_C01" }),
    ]),
    node("RandomTrackList", { randomType: "reverse" }, [
      node("track", { id: "village_C01_rvs" }), node("track", { id: "ice_peak_rvs" }),
    ]),
  ]);
  const files = [
    file("track_/common/track@zz.bml", encode(track)),
    file("track_/common/trackLocale@cn.bml", encode(locale)),
    file("track_/common/randomTrack@cn.bml", encode(random)),
    ...["ice_peak", "village_C01", "desert_town", "tomb_locked", "tomb_runner",
      "tomb_practice", "tomb_zz"].flatMap(id => [file(`track_/${id}/track.1s`),
      file(`track_/${id}/track_rvs.1s`)]),
  ].filter(entry => entry.virtualPath !== "track_/desert_town/track_rvs.1s");
  const authored = library(AuthoredLibrary, files);
  const original = library(ReleaseLibrary, files);

  const items = await itemTrackCatalog(authored);
  assert.deepEqual(items.map(entry => [entry.id, entry.gameType, entry.title]), [
    ["village_C01", "item", "城镇 手指（道具）"],
    ["desert_town", "item", "沙漠镇"],
    // Only reverse tracks with a trackLocale@cn track_rvs row of an offered track.
    ["village_C01_rvs", "item", "[反]城镇 手指（道具）"],
  ]);
  // Time attack and speed rooms keep the release catalog: no item-only tracks,
  // no trackLocale@cn overrides and every reverse sibling.
  const timeAttack = await timeAttackTrackCatalogAll(authored);
  assert.deepEqual(timeAttack.filter(track => !track.resourceCategory), await original.timeAttackTrackCatalog());
  assert.ok(timeAttack.some(entry => entry.id === "village_C01" && entry.resourceCategory));
  assert.ok(timeAttack.some(entry => entry.id === "tomb_locked"));
  assert.ok(timeAttack.some(entry => entry.id === "tomb_runner_rvs"));

  const rules = await trackLocaleRules(authored);
  assert.equal(rules, await trackLocaleRules(authored));
  assert.deepEqual(rules.tracks.get("tomb_locked"), { blocked: true });
  assert.deepEqual(rules.tracks.get("tomb_runner"), { choosable: false });
  assert.deepEqual(rules.tracks.get("tomb_practice"), { isOnlyTraining: true });
  assert.deepEqual(rules.reverse.get("village_C01"), {});
  assert.equal(rules.reverse.has("desert_town"), false);

  const groups = await itemRandomTrackGroups(authored);
  assert.deepEqual(groups.map(group => [group.id, group.trackIds]), [
    ["item:reverse:0", ["village_C01_rvs"]],
    ["item:hot1:1", ["village_C01"]],
    ["item:all:0", ["village_C01", "desert_town"]],
  ]);
  assert.ok(groups.every(group => group.gameType === "item"));
});
