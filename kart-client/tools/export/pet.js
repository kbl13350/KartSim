// Exports ordinary and flying pets:  ?list=pet-<item id>,flyingPet-<item id>,…,petFx,petDriving
// A pet has two models: the one that waits beside the driver with its eight movements, and the one that flies behind the
// kart. petFx holds the puffs in which one goes and the other comes, and the glow over the heads of the grown ones.
// petDriving holds what each of them adds to the numbers its driver's kart drives with.
import { W1, j0 as attribute, y9 } from "@game/generated/formats.js";
import { x4 as PetAsset } from "@game/generated/library.js";
import { JI as createVehicleParameters, kartResources } from "@game/generated/vehicle.js";
import { S4 as PetPresentation } from "@game/generated/world.js";
import { hasPcVehicleParameters } from "@game/physics/pc-vehicle-parameters.ts";
import { loadGroundPet } from "@game/world/ground-pet.ts";
import { loadFlyingPetEffect } from "@game/world/flying-pet-media.ts";
import { exportEach, loadStage } from "./load.js";
import { Pack } from "./pack.js";
import { SceneWriter } from "./scene.js";
import { motionClip, skeleton, toonPart } from "./skin.js";

const UNIT = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], HEAD = 5, [BLACK, WHITE] = [0xff000000, 0xffffffff];
let stage;

/** The two puffs run once (setControllerCycleMode(2) in flying-pet-presentation.ts), whatever their files say. */
function once(value, seen = new Set()) {
  if (!value || typeof value !== "object" || ArrayBuffer.isView(value) || seen.has(value)) return;
  seen.add(value);
  if (typeof value.cycleMode === "number") value.cycleMode = 2;
  for (const inner of value instanceof Map ? value.values() : Object.values(value)) once(inner, seen);
}

async function effects({ library }) {
  const pack = new Pack(), writer = new SceneWriter(pack, stage.binding.request(stage.environment), { keepBlended: true, size: 0 }), models = [];
  for (const key of ["firedFx", "aliveFx", "effect"]) {
    const scene = await loadFlyingPetEffect(library, key, stage.environment, stage.binding, { directory: "flyingPet_/common", buildScene: W1,
      parseScene: bytes => { const parsed = y9(bytes); if (key !== "effect") once(parsed); return parsed; } });
    const [objects, nodes, curves] = [writer.objects.length, writer.nodes.length, writer.curves.length];
    writer.collect(scene);
    writer.finish();
    models.push({ key, scene: writer.scenes.length - 1, objects, nodes, curves, objectCount: writer.objects.length - objects,
      nodeCount: writer.nodes.length - nodes, curveCount: writer.curves.length - curves, lengthMs: 0 });
  }
  return pack.body({ kind: "wear", id: "petFx", wear: { slot: 52, models }, objects: writer.objects, scenes: writer.scenes, sceneNodes: writer.nodes, curves: writer.curves });
}

/**
 * $20 and W20 of the web's library.js: a pet's numbers are added to the kart's, only the two forces of the start are worked
 * out anew, by a factor of the kart's. Without one (TW variants) the pet's force is added there too.
 */
async function driving({ library }) {
  const garage = await library.timeAttackGarageCatalog(), pets = [], karts = [];
  for (const row of garage.equipment.filter(item => item.kind === "flyingPet")) pets.push({ id: row.itemId, ...(await PetAsset.load(library, row.internalId)).stats });
  for (const row of garage.karts) {
    if (!row.itemId && row.systemKey !== "practiceKart") continue;
    try {
      const body = (await kartResources(library, row.path, row.systemKey)).parameter.value;
      const { spec } = createVehicleParameters({ itemId: row.itemId, systemKey: row.systemKey }, 7, row.itemId ? undefined : body);
      const [startItem, startSpeed] = ["Item", "Speed"].map(kind => {
        const factor = Number(attribute(body.body, `StartForwardAccelFactor${kind}`) ?? 0);
        if (!Number.isFinite(factor)) throw Error(`kart ${row.itemId}: factor ${factor}`);
        return Number(Math.fround(factor).toPrecision(7));
      });
      karts.push({ id: row.itemId, startItem, startSpeed, added: hasPcVehicleParameters(spec) });
    } catch (error) { karts.push({ id: row.itemId, error: String(error).slice(0, 200) }); }
  }
  const lost = karts.filter(row => row.error);
  return new Pack().body({ kind: "wear", id: "petDriving", wear: { slot: 52, models: [] }, petDriving: { pets, karts: karts.filter(row => !row.error) }, lost });
}

function figure(pack, environment, model, root, clips) {
  const nodes = [{ name: "Pet", parent: -1, bone: -1, visible: true, matrix: model.object.matrix.toArray() }], objects = [], body = pack.texture(model.draws[0].mesh.material.uniforms.baseMap.value);
  const sources = [0, 1, 2].map(at => at ? root.children[at]?.value.children?.[0]?.value : root.children[0].value).filter(Boolean);
  model.draws.forEach(({ mesh, outline }, at) => {
    const part = toonPart(pack, sources[at]), group = mesh.parent;
    nodes.push({ name: sources[at].name, parent: 0, bone: at ? HEAD : -1, visible: group.visible, matrix: at ? model.attachments[at - 1].local.toArray() : UNIT });
    if (!outline.object.visible) pack.meshes[part.mesh].edges = { at: 0, bytes: 0 };
    objects.push({ node: nodes.length - 1, face: model.faceMaterials.includes(mesh.material), material: pack.material(mesh.material, environment), ...part });
  });
  let head = -1;
  if (model.head) (function walk(object, parent) {
    const index = nodes.push({ name: object.name || "head", parent, bone: parent ? -1 : HEAD, visible: object.visible, matrix: parent ? object.matrix.toArray() : UNIT }) - 1;
    for (const child of object.children) { const own = walk(child, index); if (object === model.head && child === object.children[0]) head = own; }
    return index;
  })(model.head, 0);
  return { head, figure: { pose: 0, body, nodes, objects, bones: skeleton(model.skinSource), clips: [...clips].map(([number, clip]) => motionClip(pack, String(number), clip)),
    faces: [...model.faces].map(([face, texture]) => ({ face, texture: pack.texture(texture) })) } };
}

// Ordinary pets keep their own colours. Their equipped body is the seated
// companion, with no launch effects, paint channels or driving modifiers.
async function ordinary(options, name) {
  const { item, binding, environment } = options;
  const waiting = await loadGroundPet({ ...options, mode: "card" });
  const riding = await loadGroundPet({ ...options, mode: "race" });
  try {
    if (!waiting || !riding) throw Error(`incomplete pet models: ${item.internalId}`);
    const pack = new Pack(), light = binding.request(environment);
    return pack.body({ kind: "wear", id: name, title: item.title ?? item.internalId, wear: {
      slot: 21, models: [],
      waiting: figure(pack, light, waiting.first, waiting.modelSource.root.value, waiting.idle.clips),
      flying: figure(pack, light, riding.first, riding.modelSource.root.value, new Map([[40, riding.equipped]])),
    } });
  } finally {
    waiting?.dispose();
    riding?.dispose();
  }
}

await exportEach(async (game, name) => {
  if (name === "petDriving") return driving(game);
  const { library } = game;
  stage ??= await loadStage(game);
  if (name === "petFx") return effects(game);
  const [kind, id] = name.split("-");
  const row = (await library.timeAttackGarageCatalog()).equipment.find(item => item.kind === kind && item.itemId === Number(id));
  if (!row) throw Error(`no ${name}`);
  const options = { library, item: { ...row, tuneGroupId: 0 }, environment: stage.environment, binding: stage.binding }, warnings = [];
  if (kind === "pet") return ordinary(options, name);
  // What a race needs may be missing: such a pet is only seen at home and in the garage, as in the web client.
  let load = colors => PetPresentation.race({ ...options, colors, role: "local", grandparentScale: [1, 1, 1], random: { next: () => 0 } });
  const first = await load({ primary: BLACK, high: BLACK }).catch(error => {
    warnings.push(`no race: ${error.message}`);
    load = colors => PetPresentation.preview({ ...options, colors, animate: false });
    return load({ primary: BLACK, high: BLACK });
  });
  const painted = [await load({ primary: WHITE, high: BLACK }), await load({ primary: BLACK, high: WHITE })];
  const pictures = pet => [pet.first, pet.second].filter(Boolean).flatMap(model => [model.draws[0].mesh.material.uniforms.baseMap.value, ...model.faces.values()]);
  const ground = pictures(first), others = painted.map(pictures);
  const pack = new Pack(new Map(ground.map((texture, at) => [texture.uuid, others.map(one => one[at])]))), environment = stage.binding.request(stage.environment);
  warnings.forEach(text => pack.warnings.add(text));
  const asset = await PetAsset.load(library, row.internalId);

  const waiting = figure(pack, environment, first.first, (await asset.model()).root.value, first.idle?.clips ?? new Map([[8, first.initial]]));
  const flying = first.second && figure(pack, environment, first.second, (await asset.model(true)).root.value, new Map([[40, first.equipped]]));
  return pack.body({ kind: "wear", id: name, title: row.title ?? row.internalId, wear: { slot: 52, models: [], glows: !!row.tuneGroupId, waiting, flying } });
});
