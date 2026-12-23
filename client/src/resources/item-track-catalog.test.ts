import assert from "node:assert/strict";
import test from "node:test";

import { TAIWAN_ITEM_TRACK_IDS, taiwanTrack } from "./taiwan-tracks";
import { MANUAL_ITEM_TRACKS, MANUAL_TRACKS } from "./manual-tracks";
import { loadMirrorLibrary } from "../item/item-test-fixtures";
import { loadRaceBgmPlaylist, type BgmArchiveLibrary } from "../timeattack/race-bgm-resources";
import { resolveTrackCardResource, type TrackPickerResourceLibrary } from "../ui/track-picker-window-assets";
import { raceStartPosition } from "../vehicle/race-start-slots";
import { add, scale, type Vec3 } from "../world/route";
import { resetRouteState, updateRoute, type RouteWorldHost } from "../world/route-state";
import { itemRandomTrackGroups, itemTrackCatalog, trackMetadata, timeAttackRandomTrackGroups,
  type TrackLibrary } from "./track-catalog";

// Use the actual mounts so the merged BML tables and the base archives are
// resolved exactly as they are in a room.
const library = await loadMirrorLibrary(["*"]) as unknown as TrackLibrary & BgmArchiveLibrary & TrackPickerResourceLibrary;
const { y9 } = await import("../generated/formats.js") as { y9(bytes: Uint8Array): {
  root: { kind: string; trackObjects: Array<{ kind: string; property?: unknown }> } } };

const items = await itemTrackCatalog(library);
const ids = new Set(items.map(track => track.id));

async function mapLoader() {
  const { ul: MapLoader } = await import("../generated/vehicle.js");
  const { ha: StageBinding } = await import("../generated/formats.js");
  return new MapLoader({
    generationValue: () => 1, isGenerationCurrent: () => true,
    requireAsset: (path: string) => library.get(path), getLibrary: () => library,
    toonStageBinding: new StageBinding(),
  });
}

test("新增墓地、熊猫赛道的圈数、选图、主题音乐和多人场景", async () => {
  const { p2: decodePng } = await import("../generated/formats.js");
  const { IP: favorite } = await import("../generated/world.js");
  const loader = await mapLoader();
  const catalog = await library.timeAttackTrackCatalog();
  const groups = await timeAttackRandomTrackGroups(library);
  assert.deepEqual(groups.find(group => group.id === "speed:new:0")?.displayTrackIds.slice(0, 4),
    ["panda_R02", "panda_I01", "tomb_R08", "tomb_I11"]);
  for (const id of ["panda_S01", "panda_S02"]) {
    assert.equal((await library.trackMetadataCatalog()).find(track => track.id === id)?.blocked, true);
    assert.equal((await trackMetadata(library, id))?.blocked, false);
    assert.equal(ids.has(id), id === "panda_S01");
  }
  for (const [id, laps, difficulty, mode, theme] of [
    ["panda_I01", 3, 2, "item", "panda"], ["panda_R02", 3, 2, "speed", "panda"],
    ["panda_S01", 1, 2, "item", "panda"], ["panda_S02", 2, 2, "speed", "panda"],
    ["tomb_I11", 3, 2, "item", "tomb"], ["tomb_R08", 1, 4, "speed", "tomb"],
    ["tomb_R06_rvs", 2, 2, "speed", "tomb"],
  ] as const) {
    const choice = catalog.find(track => track.id === id);
    assert.ok(choice, id);
    assert.deepEqual([choice.theme, choice.difficulty, choice.gameType], [theme, difficulty, mode]);
    assert.equal(favorite(choice).themeId, theme === "panda" ? 36 : 5);
    const card = await decodePng(await resolveTrackCardResource(library, choice.path).bytes());
    assert.deepEqual([card.width, card.height], [352, 206]);
    const playlist = await loadRaceBgmPlaylist(library, (await trackMetadata(library, id))!, undefined,
      async (_, bytes) => new TextDecoder().decode(bytes.subarray(0, 4)));
    assert.ok(playlist.buffers.length > 0 && playlist.buffers.every(header => header === "OggS"), id);
    if (theme === "panda") assert.deepEqual(playlist.names, ["panda_01", "panda_02", "panda_03"]);
    const map = await loader.loadMultiplayerMap(choice.path, id, mode);
    try {
      assert.equal(map.data.lapTarget, laps);
      assert.ok(map.data.sections.length > 0 && map.data.collisionTriangles.length > 0, id);
      assert.deepEqual(map.data.roadIssues, []);
      if (id.startsWith("panda_S")) {
        const labels = map.data.sections.map((section: { surface: string }) => section.surface);
        assert.deepEqual(labels.filter((label: string) => label.startsWith("checkPoint")).sort(),
          ["checkPoint1", "checkPoint2", "checkPoint3", "checkPoint4"]);
      }
      if (mode === "item") {
        assert.equal(map.itemCubeSource.theme, id === "panda_S01" ? "panda_dev" : theme);
        assert.ok(map.itemCubeSource.cubes.length > 0);
      }
    } finally {
      map.renderScene.dispose();
      map.skydome?.dispose();
      map.environment.dispose();
    }
  }
});

test("多人竞速在驾照训练图中跳过教学脚本并加载赛道", async () => {
  const loader = await mapLoader();
  const id = "village_L01_02";
  const map = await loader.loadMultiplayerMap(`track_/${id}/track.1s`, id);
  try {
    assert.equal(map.data.lapTarget, 1);
    assert.ok(map.data.sections.length > 0);
    assert.ok(!map.data.licenseEvents);
  } finally {
    map.renderScene.dispose();
    map.skydome?.dispose();
    map.environment.dispose();
  }
});

test("草原竞技场和冰河剧情图的八个发车位都在起跑线前的同层路面", async () => {
  const { _L: TrackWorld } = await import("../generated/world.js");
  const loader = await mapLoader();
  for (const id of ["forest_F01", "ice_S01"]) {
    const map = await loader.loadMultiplayerMap(`track_/${id}/track.1s`, id);
    // installWorldOverrides installs rayQuery and dispose on the generated class.
    const world = new TrackWorld(map.data, map.scene, map.renderScene, map.skydome) as unknown as RouteWorldHost & {
      rayQuery(from: Vec3, to: Vec3, walls: boolean): { point: Vec3 } | undefined;
      dispose(): void;
    };
    try {
      const { position, forward } = map.data.start;
      const right = scale({ x: forward.z, y: 0, z: -forward.x }, 1 / Math.hypot(forward.x, forward.z));
      for (let slot = 0; slot < 8; slot++) {
        const start = raceStartPosition(position, right, slot, (from, to) => {
          const ground = world.rayQuery(from, to, false);
          assert.ok(ground, `${id} slot ${slot}`);
          return ground.point;
        });
        assert.ok(Math.abs(start.y - position.y) < 0.5, `${id} slot ${slot}`);
        const kart = {};
        resetRouteState(world, kart, start);
        const state = updateRoute(world, kart, start, add(start, scale(forward, 9)));
        assert.equal(state.lap, 1, `${id} slot ${slot}`);
      }
    } finally {
      world.dispose();
      map.environment.dispose();
    }
  }
});

test("手选赛道有独立名称、选图卡与小地图，剧情和训练图不进常规随机组", async () => {
  const tracks = await library.timeAttackTrackCatalog();
  const byId = new Map(tracks.map(track => [track.id, track]));
  const groups = await timeAttackRandomTrackGroups(library);
  assert.equal(tracks.length, 803);
  assert.equal(byId.size, tracks.length);
  const titles = new Set<string>();
  for (const id of MANUAL_TRACKS) {
    const track = byId.get(id);
    assert.ok(track, id);
    assert.notEqual(track.title, id);
    assert.ok(!titles.has(track.title), id);
    titles.add(track.title);
    assert.ok(resolveTrackCardResource(library, track.path), id);
    assert.ok(library.findSibling(track.path, ["xt_minimap.png"]), id);
    assert.ok(groups.every(group => !group.trackIds.includes(id)), id);
  }
  for (const id of ["ice_B01", "factory_D01", "pirate_P01"]) assert.ok(byId.get(id)?.resourceCategory, id);
});

test("p3553 道具赛支持手选有道具箱的剧情、训练和反向赛道", () => {
  assert.deepEqual(items.filter(track => taiwanTrack(track.id)).map(track => track.id).sort(),
    [...TAIWAN_ITEM_TRACK_IDS].sort());
  assert.equal(items.filter(track => !track.reverse).length, 219);
  assert.equal(items.filter(track => track.reverse).length, 48);
  assert.equal(ids.size, items.length);
  assert.ok(items.every(track => track.gameType === "item"));
  for (const id of ["xyy_I01", "panda_I01", "tomb_I11", "village_C01", "mine_C04", "china_C01",
    "world_C02", "nemo_C02", "forest_I01_rvs", "village_R02", "village_I02_rvs", ...MANUAL_ITEM_TRACKS])
    assert.ok(ids.has(id), id);
  for (const id of ["village_I11", "village_R01", "panda_S02"]) assert.ok(!ids.has(id), id);
});

test("p3553 道具赛随机组：人气 1-5、全部、新图、反向都只抽道具赛道", async () => {
  const groups = await itemRandomTrackGroups(library);
  assert.deepEqual(groups.map(group => group.id).sort(), [
    "item:all:0", "item:crazy:1", "item:hot1:1", "item:hot2:2", "item:hot3:3", "item:hot4:4", "item:hot5:5",
    "item:new:0", "item:reverse:0",
  ]);
  for (const group of groups) {
    assert.ok(group.trackIds.length > 0, group.id);
    assert.ok(group.trackIds.every(id => ids.has(id) && !MANUAL_ITEM_TRACKS.has(id)), group.id);
  }
  const crazy = items.filter(track => track.id.endsWith("__crz"));
  assert.equal(crazy.length, 9);
  assert.ok(crazy.every(track => track.path.endsWith("track_crz.1s") &&
    track.title.includes("疯狂") && track.difficulty === 2));
  assert.deepEqual(groups.find(group => group.id === "item:crazy:1")!.trackIds,
    ["forest_I03__crz", "village_I04__crz", "ice_I03__crz", "china_I02__crz",
      "factory_I04__crz", "desert_I03__crz", "world_I03__crz", "gold_I03__crz"]);
  assert.equal(groups.find(group => group.id === "item:all:0")!.trackIds.length, 168);
  assert.ok(groups.find(group => group.id === "item:all:0")!.trackIds.includes("korea_I05"));
  assert.ok(groups.find(group => group.id === "item:reverse:0")!.trackIds.includes("korea_I01_rvs"));
  assert.ok(groups.find(group => group.id === "item:reverse:0")!.trackIds
    .every(id => id.endsWith("_rvs")));
});

test("p3553 道具赛随机组的卡片说明只列出该组能抽到的赛道", async () => {
  const groups = await itemRandomTrackGroups(library);
  for (const group of groups) {
    const drawable = new Set(group.trackIds);
    const listed = group.displayTrackIds.filter(id => !drawable.has(id));
    assert.deepEqual(listed, [], `${group.id} lists tracks it never draws`);
  }
  // 新图随机: the first ten drawable new item tracks, not the raw mixed list
  // (which includes speed tracks such as panda_R02 and tomb_R08).
  const fresh = groups.find(group => group.id === "item:new:0")!;
  assert.deepEqual(fresh.displayTrackIds, fresh.trackIds.slice(0, 10));
  assert.deepEqual(fresh.displayTrackIds.slice(0, 2), ["panda_I01", "tomb_I11"]);
  for (const id of ["panda_R02", "tomb_R08", "tomb_R07", "tomb_R06", "mine_R07", "china_R13"])
    assert.ok(!fresh.displayTrackIds.includes(id), id);
  for (const id of ["item:hot3:3", "item:hot4:4", "item:hot5:5"]) {
    const display = groups.find(group => group.id === id)!.displayTrackIds;
    assert.ok(!display.includes("tomb_I02") && !display.includes("village_I06"), id);
  }
});

test("p3553 道具赛赛道的 track.1s 都放有道具箱", async () => {
  const empty: string[] = [];
  for (const track of items) {
    const file = library.files.find(entry => entry.virtualPath === track.path)!;
    const model = y9(await file.bytes());
    assert.equal(model.root.kind, "track", track.id);
    const cubes = model.root.trackObjects.filter(object => object.kind === "ToItemCube" ||
      (object.kind === "ToMovableObject" && JSON.stringify(object.property ?? {})
        .includes("itemCube"))).length;
    if (cubes === 0) empty.push(track.id);
  }
  assert.deepEqual(empty, []);
});
