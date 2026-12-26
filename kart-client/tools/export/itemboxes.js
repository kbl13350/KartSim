// Photographs the item boxes and traps of tracks as the web client's item races draw them, for DevItems.cs to do the same:
//   ?list=<id>,…&times=<ms>,…   The first box is taken at &taken=<ms>.
import { Group, LinearSRGBColorSpace, PerspectiveCamera, Scene, Vector3, WebGLRenderer } from "three";
import { c5, f4 as renderWorld, ie as mark, jm as order, updateMaterialEntry, y9 } from "@game/generated/formats.js";
import { _L, kv as applyTrackFog } from "@game/generated/world.js";
import { loadItemCubeField } from "@game/item/item-cubes.ts";
import { createItemHazardField } from "@game/item/item-hazards.ts";
import { itemCatalogFor } from "@game/item/item-race-map.ts";
import { loadItemRacePresenter } from "@game/item/item-race-presenter.ts";
import { uniqueOriginalCoinAsset } from "@game/vehicle/track-coin-source.ts";
import { loadGame, loadItems } from "./load.js";

const START = 4000, FRAME = 16, WIDTH = 960, HEIGHT = 540, query = new URLSearchParams(location.search);
const times = query.get("times").split(",").map(Number), taken = Number(query.get("taken"));
const post = (name, body) => fetch(`/out/${name}`, { method: "POST", body });
const V = p => new Vector3(p.x, p.y, p.z), UP = new Vector3(0, 1, 0);
const ops = { originalAsset: (archive, path) => uniqueOriginalCoinAsset(archive, path), decodeModel: bytes => y9(bytes), loadModel: (...given) => c5(...given),
  createObject: () => new Group(), decodeAudio() {}, routeAudio() {}, setGain() {} };

/** Eight metres before a thing on the way there. */
function seat(data, place) {
  let near = Infinity, ahead;
  for (const { frames } of data.sections.values?.() ?? data.sections) for (let i = 1; i < frames.length; i++) {
    const at = V(frames[i].position), away = at.distanceTo(place), step = at.clone().sub(V(frames[i - 1].position));
    if (away < near && step.length() > 0.01) [near, ahead] = [away, step.normalize()];
  }
  ahead.y = 0; ahead.normalize();
  const position = place.clone().addScaledVector(ahead, -8).addScaledVector(UP, 2.5);
  return { position: position.toArray(), forward: place.clone().sub(position).normalize().toArray(), up: UP.toArray() };
}

try {
  const game = await loadGame(), { library, builder } = game;
  await loadItems(game);
  const rows = await library.timeAttackTrackCatalog(), catalog = await itemCatalogFor(library);
  const canvas = document.createElement("canvas"), renderer = new WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  renderer.outputColorSpace = LinearSRGBColorSpace;
  renderer.setDrawingBufferSize(WIDTH, HEIGHT, 1);
  for (const id of query.get("list").split(",")) try {
    const row = rows.find(item => item.id === id), map = await builder.loadMultiplayerMap(row.path, id, "item");
    const scene = new Scene(), track = new _L(map.data, map.scene, map.renderScene, map.skydome);
    scene.matrixWorldAutoUpdate = scene.matrixAutoUpdate = scene.matrixWorldNeedsUpdate = false;
    scene.add(track.group);
    applyTrackFog(scene, track);
    const world = node => map.renderScene.clientWorldElements(node);
    const cubes = await loadItemCubeField(library, map.itemCubeSource, map.environment, map.stageBinding, undefined, world, ops);
    const presenter = await loadItemRacePresenter(library, catalog, map.environment, map.stageBinding, undefined, ops);
    const hazards = createItemHazardField(map.itemHazardSource, world);
    await presenter.trackHazards(map.itemHazardSource.hazards, one => hazards.position(one));
    scene.add(cubes.object, presenter.object);
    const camera = new PerspectiveCamera(59.84044, WIDTH / HEIGHT, 1.5, track.cameraFar ?? 300);
    const aim = view => {
      camera.position.fromArray(view.position); camera.up.fromArray(view.up);
      camera.lookAt(new Vector3().fromArray(view.position).add(new Vector3().fromArray(view.forward)));
      camera.updateMatrixWorld(true);
    };
    aim(seat(map.data, V(map.data.start.position)));
    track.resetRender(START, camera, WIDTH, HEIGHT);
    const own = cubes.cubes[0]?.position ?? { x: 0, y: 1e5, z: 0 }, contacts = [];
    cubes.attach({ queueKartPairObject: one => contacts.push(one), isKartPeer: () => true }, () => own, () => true, () => {});
    // One of each: boxes that stand and that move, and every trap.
    const views = [], seen = new Set(), first = (key, make) => { if (!seen.has(key)) { seen.add(key); make(); } };
    for (const cube of cubes.cubes) first(cube.anchor ? "moving" : "still", () => views.push({ box: cube.id, place: () => V(cubes.position(cube.id)) }));
    for (const hazard of map.itemHazardSource.hazards) first(`${hazard.kind} ${hazard.model ?? ""} ${!!hazard.anchor}`, () => views.push({ hazard: hazard.id, place: () => V(hazards.position(hazard.id)) }));
    const played = [map.renderScene, map.skydome].filter(Boolean), shots = [], notes = [];
    for (let now = 0; now <= times.at(-1); now += FRAME) {
      for (const one of played) {
        one.update(START + now, camera, WIDTH, HEIGHT);
        for (const entry of one.materialEntries ?? []) if (entry.needsUpdate) updateMaterialEntry(entry, START + now);
        for (const morph of one.morphControllers ?? []) morph.update(START + now);
      }
      hazards.update(START + now);
      cubes.update(START + now, camera, WIDTH, HEIGHT);
      presenter.update({ nowMs: START + now, camera, width: WIDTH, height: HEIGHT, localPlayerId: "A", pose: () => undefined });
      for (const contact of contacts) { if (now === taken) contact.slot13({}, START + now); contact.slot12(START + now); }
      if (!times.includes(now)) continue;
      for (const [index, view] of views.entries()) {
        const from = seat(map.data, view.place());
        aim(from);
        track.updateRender(START + now, camera, WIDTH, HEIGHT);
        cubes.update(START + now, camera, WIDTH, HEIGHT);
        presenter.update({ nowMs: START + now, camera, width: WIDTH, height: HEIGHT, localPlayerId: "A", pose: () => undefined });
        const draw = () => {
          renderer.autoClear = true; renderer.setClearColor(0, 1); renderer.clear(true, true, false); renderer.autoClear = false;
          if (track.skydome) renderWorld(renderer, track.skydome, camera);
          renderWorld(renderer, scene, camera);
        };
        try { draw(); }
        catch (error) {
          if (!/render record marker/.test(error.message)) throw error;
          notes[0] = error.message;
          for (const root of [track.skydome, scene]) root?.traverse(mesh => {
            if (mesh.isMesh) try { order({ object: mesh }, { object: mesh }); } catch { mark(mesh, 0, false); }
          });
          draw();
        }
        const picture = new OffscreenCanvas(WIDTH, HEIGHT);
        picture.getContext("2d", { alpha: false }).drawImage(canvas, 0, 0);  // the page shows it without its alpha too
        const blob = await picture.convertToBlob({ type: "image/png" });
        shots.push({ name: `${id}-${index}-${String(now).padStart(5, "0")}`, at: now, box: view.box ?? -1, hazard: view.hazard ?? -1, ...from });
        await post(`picture/${shots.at(-1).name}`, blob);
      }
    }
    await post(`track/${id}`, JSON.stringify({ id, taken, boxes: cubes.count, hazards: map.itemHazardSource.hazards.length, notes, shots }));
    cubes.dispose(); presenter.dispose(); track.dispose?.(); map.environment?.dispose?.();
  } catch (error) { await post(`failed/${id}`, String(error?.stack ?? error)); }
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
