import assert from "node:assert/strict";
import test from "node:test";
import { MathUtils } from "three";
import { createLobbyAvatarCamera } from "../multiplayer/lobby-avatar-camera";
import { garageCategoryItems, garageDecorationItems, garageItemInUse, garageSubTabs,
  selectGarageDecoration, type GarageSelectionHost } from "./garage-selection";
import { syncGaragePreview, type GarageLivePanelAssetDependencies,
  type GarageLivePanelAssetsHost } from "./garage-live-panel-assets";
import { defaultLocalProfile } from "./local-profile";
import { ghostEquipmentProfile, ghostEquipmentFromKsv } from "../timeattack/ghost-equipment";
import { ghostKsvEquipment } from "../timeattack/ghost-ksv-export";
import { currentRaceEquipment, type RecordService } from "../timeattack/record-service";

const uniform = { kind: "uniform", category: 18, itemId: 149, title: "Mummy" };
const pet = { kind: "pet", category: 21, itemId: 1, title: "Cat" };
const flying = { kind: "flyingPet", category: 52, itemId: 1, title: "Bird" };

test("only a ground pet widens and offsets the room camera in solo and team previews", () => {
  for (const team of [null, 1, 2]) {
    const frame = (pet: boolean, link = 0) => {
      let width = 0, targetX = 0, targetY = 0;
      createLobbyAvatarCamera({
        degToRad: MathUtils.degToRad, radToDeg: MathUtils.radToDeg,
        createCamera(fov, aspect) {
          width = MathUtils.radToDeg(2 * Math.atan(Math.tan(MathUtils.degToRad(fov) / 2) * aspect));
          return { position: { set() {} }, lookAt(x, y) { targetX = x; targetY = y; } };
        },
      }, team, false, link, false, 0, pet);
      return { width, targetX, targetY };
    };
    const normal = frame(false), together = frame(true);
    assert.equal(normal.targetX, 0);
    assert.equal(together.targetX, -0.12);
    assert.ok(Math.abs(together.width / normal.width - 1.2) < 1e-6);
    assert.equal(frame(false, 116).targetY, normal.targetY + 1);
    assert.equal(frame(true, 116).targetY, together.targetY);
    assert.equal(frame(true, 116).targetX, -0.43);
  }
});

test("garage categories keep the normal pet separate and toggle the uniform without dropping the flying pet", () => {
  const host = { category: "character", subCategory: "pet",
    options: { catalog: { equipment: [uniform, pet, flying], characters: [] } },
    draftProfile: defaultLocalProfile() } as unknown as GarageSelectionHost & { decorationItems(): [] };
  assert.deepEqual(garageCategoryItems(host, {} as never), [pet]);
  host.subCategory = "flyingPet";
  assert.deepEqual(garageCategoryItems(host, {} as never), [flying]);
  host.category = "deco";
  host.subCategory = "uniform";
  assert.ok(garageSubTabs(host).some(tab => tab.value === "uniform"));
  assert.deepEqual(garageDecorationItems(host), [uniform]);
  for (const item of [uniform, pet, flying]) selectGarageDecoration(host, item);
  for (const item of [uniform, pet, flying]) assert.ok(garageItemInUse(item, host.draftProfile.equipment));
  for (const item of [pet, uniform]) {
    selectGarageDecoration(host, item);
    assert.equal(garageItemInUse(item, host.draftProfile.equipment), false);
  }
  assert.ok(garageItemInUse(flying, host.draftProfile.equipment));
});

test("garage reloads for slots 18 and 21, discards stale previews and keeps unchanged ones", async () => {
  const profile = defaultLocalProfile();
  const host = { library: {}, previewGeneration: 0, disposePreview() {}, onReady() {}, resetPreviewRotation() {} } as unknown as GarageLivePanelAssetsHost;
  let loads = 0, drops = 0;
  const dependencies = { kartKey: () => "kart", normalizedKartPath: () => "path", garageKart: () => ({}),
    loadPreview: async () => ({ token: ++loads }), disposePreview: () => { ++drops; } } as unknown as GarageLivePanelAssetDependencies;
  const sync = () => syncGaragePreview(host, { kind: "kart", itemId: 387, path: "kart" },
    { kind: "character", itemId: 2 }, { equipment: profile.equipment, garage: {} }, dependencies);
  sync();
  profile.equipment.itemIds[18] = 149;
  sync();
  profile.equipment.itemIds[21] = 1;
  sync();
  sync();
  profile.equipment.itemIds[18] = 0;
  sync();
  profile.equipment.itemIds[21] = 0;
  sync();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(loads, 5);
  assert.equal(drops, 4);
  assert.equal(host.preview?.token, 5);
});

test("local recordings retain the pet and uniform, modern KSV uses apparel and older formats keep defaults", () => {
  const profile = defaultLocalProfile();
  Object.assign(profile.equipment.itemIds, { 18: 149, 21: 1 });
  const equipment = currentRaceEquipment({ host: { getProfile: () => profile,
    getSelection: () => ({ vehicleItemId: 387, characterItemId: 2 }),
    getLocalNickname: () => "player", getPlayerSlot: () => 0 } } as unknown as RecordService)!;
  const replay = ghostEquipmentProfile(equipment as never, defaultLocalProfile);
  assert.equal(replay.equipment.itemIds[21], 1);
  const modern = ghostKsvEquipment({ ...equipment });
  assert.equal(modern.apparel, 149);
  const read = ghostEquipmentProfile(ghostEquipmentFromKsv(modern as never), defaultLocalProfile);
  assert.equal(read.equipment.itemIds[18], 149);
  const legacy = ghostEquipmentFromKsv({ character: 2, kart: 387, paint: 1, apparel: 149 });
  assert.equal(ghostEquipmentProfile(legacy, defaultLocalProfile).equipment.itemIds[18], 0);
});
