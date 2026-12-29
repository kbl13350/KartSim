// Loads the game's resource library, tracks, karts and riders with the web client's own code.
import { findTrackChoice } from "@game/resources/track-duplicates.ts";
import { PerspectiveCamera, Raycaster, Vector3 } from "three";
import { Sw, Tr } from "@game/generated/library.js";
import { W1, ha, rn, sn, y9, wK } from "@game/generated/formats.js";
import { characterAssetOps, ul } from "@game/generated/vehicle.js";
import { loadCharacterAsset } from "@game/vehicle/load-character-asset.ts";
import { _L, Vg } from "@game/generated/world.js";
import { installWorldOverrides } from "@game/world/install.ts";
import { ITEM_REGISTRY } from "@game/item/item-catalog.ts";
import { itemCatalogFor } from "@game/item/item-race-map.ts";
import { loadLegacyResourceBundle } from "@game/resources/legacy-adapter.ts";
import { defaultMyRoomProfile } from "@game/ui/local-profile.ts";
import { loadMyRoomCatalog } from "@game/ui/my-room-catalog.ts";
import { findMyRoomSceneAssets, myRoomSceneAnchors, myRoomShowcaseCenter, myRoomShowcasePose } from "@game/ui/my-room-scene.ts";

export async function loadGame() {
  installWorldOverrides(_L);
  const bundle = await loadLegacyResourceBundle("p3553", () => {});
  const library = await Sw.load(bundle.sources, undefined, bundle.archiveIndexes);
  const builder = new ul({ importer: new Tr(), toonStageBinding: new ha(), getLibrary: () => library,
    generationValue: () => 1, isGenerationCurrent: () => true,
    requireAsset: path => { const file = library.get(path); if (!file) throw Error(`missing resource ${path}`); return file; } });
  return { library, builder };
}

/** Runs `work` for every item of ?list=a,b,c and posts what became of it; one failure does not stop the others. */
export async function exportEach(work) {
  try {
    const query = new URLSearchParams(location.search), game = await loadGame();
    for (const item of query.get("list").split(",")) {
      let body, where = "item";
      try { body = await work(game, item, query); }
      catch (error) { where = "failed"; body = String(error?.stack ?? error); }
      if (Array.isArray(body)) {
        // The city is half a gigabyte: more than Chrome keeps in blobs, so it goes in pieces of plain bytes.
        const parts = body, piece = new Uint8Array(1 << 25);
        let filled = 0;
        for (let part of parts)
          while (part.length) {
            const some = part.subarray(0, piece.length - filled);
            piece.set(some, filled); filled += some.length; part = part.subarray(some.length);
            if (filled === piece.length) { await fetch(`/out/piece/${item}`, { method: "POST", body: piece }); filled = 0; }
          }
        body = piece.subarray(0, filled);
      }
      await fetch(`/out/${where}/${item}`, { method: "POST", body });
    }
    await fetch("/out/done", { method: "POST", body: "" });
  } catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
}

/** A room behind the lobby as a track without a road, with the places of its camera, the rider and the kart: "room" a new player's, "room<id>" another. */
async function loadRoom({ library }, id) {
  const catalog = await loadMyRoomCatalog(library), wanted = Number(id.slice(4)) || defaultMyRoomProfile().environmentId;
  const environment = catalog.find(row => row.id === wanted) ?? catalog.find(row => row.isDefault);
  const { track, skydome } = findMyRoomSceneAssets(library, environment);
  const load = async (file, name, options) => {
    const model = y9(await file.bytes());
    return [model, await W1(model, library, name, resource => {
      const found = sn(library, file.virtualPath, undefined, resource);
      return found.status === "missing" && resource.name === "V_backs" ? sn(library, "theme_/village/texture/V_backs.dds", undefined, resource) : found;
    }, options)];
  };
  const [model, scene] = await load(track, "MyRoom"), [, sky] = await load(skydome, "MyRoomSky", { cameraCentered: true, scale: 0.01 });
  delete scene.settings.fog;  // the web client's room has none, whatever its model says
  const pose = myRoomShowcasePose(), scale = environment.scaleUpOnKart ?? 1, kart = pose.kart.clone();
  kart.x *= scale;
  const center = myRoomShowcaseCenter(myRoomSceneAnchors(model), pose.ahead), rider = center.clone().addScaledVector(kart, -0.5);
  const target = center.clone().add(pose.target), away = pose.distance * (1 + (scale - 1) * 0.6);
  // Rider and kart stand on the floor below their places.
  scene.object.updateMatrixWorld(true);
  const floor = point => new Raycaster(point.clone().add(new Vector3(0, 30, 0)), new Vector3(0, -1, 0)).intersectObject(scene.object, true)
    .find(hit => hit.point.y <= point.y + 1 && hit.point.y >= point.y - 10)?.point.y ?? point.y;
  const parked = rider.clone().add(kart);
  if (id === "room") await fetch("/out/others", { method: "POST", body: catalog.filter(row => row !== environment).map(row => `room${row.id}`).join() });
  const place = { id: environment.id, standard: environment.isDefault, title: environment.title, camera: [target.x, target.y + Math.sin(pose.pitch) * away, target.z + Math.cos(pose.pitch) * away], target: target.toArray(),
    rider: rider.setY(floor(rider)).toArray(), riderYaw: pose.riderYaw, kart: parked.setY(floor(parked)).toArray(), kartYaw: pose.kartYaw, kartScale: scale };
  await fetch(`/out/place/${id}`, { method: "POST", body: JSON.stringify(place) });
  return { title: environment.title, stageBinding: new ha(), environment: await rn.load(library), renderScene: scene, skydome: sky,
    world: { group: scene.object, skydome: sky.object }, data: { sections: [], weather: {} }, eventProjections: [] };
}

export async function loadTrack(game, id) {
  if (/^room\d*$/.test(id)) return loadRoom(game, id);
  const row = findTrackChoice(await game.library.timeAttackTrackCatalog(), id);
  const map = await game.builder.loadAssetMap(row?.path ?? `track_/${id}/track.1s`, id);
  map.title = row?.title ?? row?.name ?? id;
  map.world = new _L(map.data, map.scene, map.renderScene, map.skydome);
  return map;
}

/** The light ramp all karts and riders share. */
export async function loadStage({ library }) { return { environment: await rn.load(library), binding: new ha() }; }

const equipment = worn => ({ initial: "", equipment: { kartSerial: 0, itemIds: {
  ...Object.fromEntries(Array.from({ length: 80 }, (_, index) => [index, 0])), ...worn } } });
const [BLACK, WHITE] = [0xff000000, 0xffffffff];

/**
 * Loads the same thing in black paint, then with the first and the second paint colour white. A texture is a weighted
 * sum of the two colours over a ground, so the three tell what any paint makes of it. `texturesOf` lists its textures.
 */
export async function inPaints(load, texturesOf) {
  const loaded = [];
  for (const [primary, high] of [[BLACK, BLACK], [WHITE, BLACK], [BLACK, WHITE]]) {
    globalThis.exportPalette = { primary, high };
    try { loaded.push(await load()); } finally { globalThis.exportPalette = undefined; }
  }
  const [ground, first, second] = loaded.map(texturesOf);
  if (first.length !== ground.length || second.length !== ground.length) throw Error("paint changes what is drawn");
  return { ground: loaded[0], paints: new Map(ground.map((texture, at) => [texture?.uuid, [first[at], second[at]]])) };
}

export async function loadKart({ library, builder }, stage, itemId) {
  const catalog = await library.timeAttackGarageCatalog();
  const identity = catalog.karts.find(row => itemId === 0 ? row.systemKey === "practiceKart" : row.itemId === itemId);
  if (!identity) throw Error(`no kart ${itemId}`);
  return { identity, ...await inPaints(async () => {
    const asset = await builder.loadVehicleRuntime(identity.path, identity.textureKey, identity.fixedPlateId, library,
      stage.environment, stage.binding, equipment({ 2: 1, 3: itemId }), undefined, undefined, undefined, identity.systemKey, false, true);
    return asset;
  }, asset => {
    const textures = [];
    asset.imported.object.traverse(mesh => { if (mesh.isMesh) textures.push(mesh.material.uniforms?.baseMap?.value); });
    return textures;
  }) };
}

export function kartView(asset, scene) {
  const view = new Vg(scene);
  view.setModel(asset.imported.object, asset.visual, asset.imported.animation, asset.imported.model, asset.imported.scene);
  return view;
}

/**
 * A character's model and motion clips, its scene standing still in the model's own pose, and its body and face textures.
 * What some characters lack is left out: twelve have no motion for losing on a bike, one a face; the web client cannot
 * race with those on the bikes. A `linked` one belongs to a kart that turns into it, and takes the kart's paint.
 */
/** `uniform`: the clothes of a driver of the story, by their item (timeattack/ghost-asset-loading.ts). */
export async function loadRider({ library, builder }, stage, itemId, animationType, linked = false, uniform = 0, extraMotions = []) {
  const row = linked ? await library.timeAttackLinkedCharacterItem(itemId) : (await library.timeAttackGarageCatalog()).characters.find(item => item.itemId === itemId);
  if (!row) throw Error(`no character ${itemId}`);
  const clothes = uniform ? (await library.itemTableGarageDefinitions()).find(one => one.kind === "uniform" && one.itemId === uniform) : undefined, missing = new Set();
  if (uniform && !clothes) throw Error(`no uniform ${uniform}`);
  const item = linked ? row : { ...await library.timeAttackCharacterItem(row.itemId, row.path), ...clothes && { uniform: clothes.internalId } };
  const camera = new PerspectiveCamera(60, 1, 0.1, 100);
  camera.position.set(0, 1, 6); camera.updateMatrixWorld(true);
  async function load() {
    const rider = { faces: new Map() };
    const ops = { ...characterAssetOps,
      standardMotionNames: [...characterAssetOps.standardMotionNames, ...extraMotions],
      specialMotionNames: characterAssetOps.specialMotionNames.filter(name => !missing.has(name)),
      linkedMotionNames: [...characterAssetOps.linkedMotionNames, "f40"].filter(name => !missing.has(name)),  // f40: in the shop's preview
      specialController: motions => motions, standardController: motions => motions, linkedController: motions => motions,
      faceTextureSources: (files, identity, faces) => new Map(faces.flatMap(face => {
        try { return [...characterAssetOps.faceTextureSources(files, identity, [face])]; }
        catch (error) { missing.add(`face ${face}`); return []; }
      })),
      createScene: async (model, body, faces, motions, ...rest) => {
        const first = motions.get(linked ? "f08" : animationType ? "f10" : "f40").root.value;
        rider.model = model; rider.motions = motions;
        rider.firstFace = first.map[0];
        let face = rider.firstFace;
        const skinned = node => node.className === "ReToonSkinned" ? node : node.children.map(child => skinned(child.value)).find(Boolean);
        const pose = skinned(model.root.value).geometry.value.bones.map(bone => bone.localBind);
        const scene = await characterAssetOps.createScene(model, body, faces, { face: () => face, update: () => pose, reset() {} }, ...rest);
        // The places as the model has them: the first picture hangs some on their bones.
        rider.places = new Map(); scene.object.traverse(object => rider.places.set(object, object.matrix.toArray()));
        rider.show = name => { face = name; scene.update(1000, camera, 64, 64); };
        return scene;
      } };
    rider.scene = (await loadCharacterAsset(builder, row.path, item, false, animationType, true, stage.environment, stage.binding, linked ? "always" : undefined,
      equipment({ 1: itemId, 2: 1, 70: 1 }), new wK(), false, ops)).scene;
    const under = (mesh, name) => { for (let at = mesh; at; at = at.parent) if (at.name === name) return true; return false; };
    const shown = { face: [], other: [] };
    rider.scene.object.traverse(mesh => { if (mesh.isMesh && mesh.material.uniforms?.toonEnv) shown[under(mesh, "face") ? "face" : "other"].push(mesh.material.uniforms.baseMap); });
    rider.textures = [...shown.face, ...shown.other].map(map => map.value);
    for (const number of new Set([...rider.motions.values()].flatMap(motion => motion.root.value.map))) {
      rider.show(number);
      // One without a picture shows the body's.
      if (shown.face.length && shown.face[0].value !== shown.other[0].value) rider.faces.set(number, shown.face[0].value);
    }
    // Where the web client cannot go on at all, the usual face stays.
    for (const name of missing) if (name.startsWith("face ") && rider.faces.has(rider.firstFace)) rider.faces.set(Number(name.slice(5)), rider.faces.get(rider.firstFace));
    rider.show(rider.firstFace);
    rider.textures.push(...rider.faces.values());
    return rider;
  }
  for (;;) {
    try { return { row, missing, ...await inPaints(load, rider => rider.textures) }; }
    catch (error) {
      const name = /character_common\.rho\/(f\d+)\.1s/.exec(error.message)?.[1];
      if (!name || missing.has(name) || !["f22", "f23"].includes(name)) throw error;
      missing.add(name);
    }
  }
}

/** The items' definitions, without those whose files are not among the resources; `missing` names them. */
export async function loadItems({ library }) {
  const missing = [];
  for (let at = ITEM_REGISTRY.length; at--;)
    if (ITEM_REGISTRY[at].definition && !library.exactCanonicalCandidates(`item/${ITEM_REGISTRY[at].folder}/item.bml`).length)
      missing.push(...ITEM_REGISTRY.splice(at, 1).map(item => item.name));
  return { catalog: await itemCatalogFor(library), missing };
}
