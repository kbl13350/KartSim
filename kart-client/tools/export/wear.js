// Exports what a driver wears besides the character:  ?list=<kind>-<item id>,…   with the kinds of the web client's
// decoration loader (hr in vehicle.js): goggle, headBand, handGearL, aura, balloon. One pack holds all models of an item:
// a goggle's for every shape of head, a headband's four and an aura's two or three states.
import { W1, y9 } from "@game/generated/formats.js";
import { lightOpaqueParts, sceneLength, wornFiles, wornTextures } from "@game/generated/vehicle.js";
import { exportEach, loadStage } from "./load.js";
import { Pack } from "./pack.js";
import { SceneWriter } from "./scene.js";

/** Every model brings its own copy of a picture that they share: only the first of the same is kept. */
class WornPack extends Pack {
  #pictures = new Map();
  texture(texture) {
    if (!texture) return -1;
    const { image, pixels } = Pack.pixels(texture);
    let sum = 2166136261;
    for (const value of pixels) sum = Math.imul(sum ^ value, 16777619);
    const key = [image.width, image.height, texture.wrapS, texture.wrapT, texture.magFilter, texture.minFilter, sum].join();
    if (!this.#pictures.has(key)) this.#pictures.set(key, texture);
    return super.texture(this.#pictures.get(key));
  }
}

let stage, types;

await exportEach(async (game, name) => {
  const { library } = game, [kind, id] = name.split("-"), itemId = Number(id);
  stage ??= await loadStage(game);
  types ??= [...new Set((await library.itemTableGarageDefinitions()).filter(item => item.kind === "character").map(item => item.goggleType ?? ""))].filter(Boolean).sort();
  const row = (await library.timeAttackGarageCatalog()).equipment.find(item => item.kind === kind && item.itemId === itemId);
  if (!row) throw Error(`no ${name}`);
  const item = await library.timeAttackDecorationItem(row.category, itemId);
  const files = wornFiles(library, kind, item.internalId).map((file, at) => ({ ...file, key: String(at) }));
  if (kind === "goggle")
    for (const type of types) {
      const [file] = wornFiles(library, kind, item.internalId, { goggleType: type });
      if (file.entry !== files[0].entry) files.push({ ...file, key: type });
    }
  const pack = new WornPack(), writer = new SceneWriter(pack, stage.binding.request(stage.environment), { keepBlended: true, size: 0 }), models = [];
  for (const { entry, folder, key } of files) {
    const parsed = y9(await entry.bytes());
    if (parsed.root.kind !== "node") throw Error(`${name}: its root is not a node`);
    const scene = await W1(parsed, library, name, wornTextures(library, folder),
      { environment: stage.environment, stageBinding: stage.binding, advanceEnvironment: false, convertClientCoordinates: false });
    if (kind === "aura") {
      const solid = [];
      scene.object.traverse(mesh => { if (mesh.isMesh && !mesh.material.transparent) solid.push(mesh); });
      lightOpaqueParts(scene.object);
      // It takes them out of the solid parts, but not into the web's sorting: they come before all that is seen through.
      for (const mesh of solid) mesh.userData.first = mesh.material.transparent || undefined;
    }
    const [objects, nodes, curves] = [writer.objects.length, writer.nodes.length, writer.curves.length];
    writer.collect(scene);
    writer.finish();
    models.push({ key, scene: writer.scenes.length - 1, objects, nodes, curves, objectCount: writer.objects.length - objects,
      nodeCount: writer.nodes.length - nodes, curveCount: writer.curves.length - curves, lengthMs: kind === "aura" ? sceneLength(parsed) : 0 });
  }
  if (!writer.objects.length) throw Error("nothing to be seen in it");
  const wear = { slot: row.category, models };
  if (kind === "balloon") Object.assign(wear, { place: item.balloonPos ?? [], wireLimit: item.balloonWireLengthLimit ?? 0, lift: item.balloonFloatingForce ?? 0, drag: item.balloonViscousDrag ?? 0 });
  return pack.body({ kind: "wear", id: name, title: row.title ?? item.internalId, wear, objects: writer.objects, scenes: writer.scenes, sceneNodes: writer.nodes, curves: writer.curves });
});
