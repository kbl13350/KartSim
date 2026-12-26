// Exports what an item race shows and plays besides its track:  ?list=fx,sounds,targets,box-<theme>,…
//   fx            every item's models, how they are staged (the web client's own plan), how hits move karts
//   sounds        the original ogg files, others as wav
//   box-<theme>   the item box of a track theme
import { c5, y9 } from "@game/generated/formats.js";
import { decodeItemBml } from "@game/item/item-catalog.ts";
import { resolveItemCubeModel } from "@game/item/item-cube-source.ts";
import { ITEM_COMMON_TEXTURE_SOURCE } from "@game/item/item-cubes.ts";
import { ITEM_FX_TUNING, buildItemFxPlan } from "@game/item/item-fx-plan.ts";
import { carriedBalloon, convertUnmappedColorKeys } from "@game/item/item-fx-assets.ts";
import { kartMotionTrack } from "@game/item/item-kart-motion.ts";
import { exportEach, loadItems, loadStage } from "./load.js";
import { START, nodeMotion } from "./motion.js";
import { Pack } from "./pack.js";
import { SceneWriter } from "./scene.js";
import { packedSound } from "./sound.js";

const FINE = { step: 1000 / 60, longest: 12000 };
/** Sounds the race controller asks for by their names. */
const NAMED = ["aiming", "inrange", "ontarget", "misfire", "입력성공", "입력실패"], CHANGE = "sound_/fx/etc/slot_changer.flac";

let shared;
async function open(game) {
  const { library } = game, { catalog, missing } = await loadItems(game), stage = await loadStage(game);
  const file = path => {
    const found = library.exactCanonicalCandidates(path);
    if (found.length !== 1) throw Error(`${found.length} files ${path}`);
    return found[0].bytes();
  };
  const plan = buildItemFxPlan(catalog, { balloon: decodeItemBml(await file("item/balloon/item.bml")) });
  const eaten = catalog.cube.states.get("Eaten");
  return { library, catalog, missing, stage, file, plan, textures: new Map(),
    eatenModel: `item/${catalog.cube.folder}/${eaten.fired}.1s`, eatenSound: `sound_/fx/item/${catalog.cube.folder}/${eaten.firedFx}.ogg` };
}

/** Puts models into a pack, one after the other; `ranges` says which of its objects, nodes and curves are whose. */
function models({ library, stage, file, textures }) {
  const pack = new Pack(), writer = new SceneWriter(pack, stage.binding.request(stage.environment), { keepBlended: true, fine: FINE, size: 0 }), ranges = [], known = new Map();
  const add = async ({ path, derive, key = path, placed = false }) => {
    if (known.has(key)) return known.get(key);
    const decoded = y9(await file(path));
    convertUnmappedColorKeys(decoded.root);
    const scene = await c5(derive ? carriedBalloon(decoded) : decoded, library, path, { id: "item" }, { environment: stage.environment, stageBinding: stage.binding,
      advanceEnvironment: false, textureCache: textures, advertisementSources: [ITEM_COMMON_TEXTURE_SOURCE] });
    const at = [writer.objects.length, writer.nodes.length, writer.curves.length], before = new Set(pack.warnings);
    writer.collect(scene);
    for (const warning of [...pack.warnings]) if (!before.has(warning)) { pack.warnings.delete(warning); pack.warnings.add(`${key}: ${warning}`); }
    writer.finish();
    ranges.push({ key, scene: writer.scenes.length - 1, placed, objects: at[0], nodes: at[1], curves: at[2],
      objectCount: writer.objects.length - at[0], nodeCount: writer.nodes.length - at[1], curveCount: writer.curves.length - at[2] });
    known.set(key, ranges.length);
    return ranges.length;
  };
  const body = document => pack.body({ ...document, models: ranges, objects: writer.objects, scenes: writer.scenes, sceneNodes: writer.nodes, curves: writer.curves });
  return { pack, add, body };
}

/** What the lessons of 驾照考试 and the story's obstacles have to be shot at (license/license-item-targets.ts), by the names their steps give. */
const TARGETS = { ...Object.fromEntries(["target", "target2", "iron", "arrow"].map(name => [name, `stage_/riderSchoolItem/${name}.1s`])),
  ...Object.fromEntries(["target_panda", "target_gate", "targetOrgel", "targetBlock1", "targetBlock2"].map(name => [name, `item/${name}/${name.startsWith("targetBlock") ? "targetBlock" : name}.1s`])) };

/** The plan as lists: a model is its number from 1 on with its time and size, a sound its number from 1 on, 0 is none. */
function flatten(value, modelOf, soundOf, motionOf) {
  const walk = (entry, name) => {
    if (typeof entry === "string") return entry.startsWith("sound_/") ? soundOf(entry) : entry;
    if (!entry || typeof entry !== "object") return entry;
    if (entry.key && entry.path) return { model: modelOf(entry.key), lifeMs: entry.lifeMs, scale: entry.scale ?? 1 };
    if (name === "motions") return Object.entries(entry).map(([kind, path]) => ({ kind, motion: motionOf(path) })).filter(motion => motion.motion);
    if (name === "kart" || name === "headband") return Object.entries(entry).map(([kind, look]) => ({ kind, ...walk(look) }));
    return Object.fromEntries(Object.entries(entry).filter(([, item]) => item !== undefined).map(([key, item]) => [key, walk(item, key)]));
  };
  return walk(value);
}

async function effects(at) {
  const { plan, catalog, file, missing, eatenModel, eatenSound } = at, { pack, add, body } = models(at), numbers = new Map(), motions = [], motionNumbers = new Map();
  for (const model of plan.models) numbers.set(model.key, await add(model));
  const eaten = await add({ path: eatenModel });
  // The mines' second look, which only tracks name (item-race-presenter.ts trackHazards).
  for (const item of plan.items.values()) if (item.kind === "throw") {
    const path = `${item.set.path.slice(0, item.set.path.lastIndexOf("/") + 1)}item01_trans.1s`;
    if (catalog.has(path)) await add({ path, placed: true });
  }
  for (const path of plan.motionPaths) {
    const track = kartMotionTrack(path, y9(await file(path)));
    if (!track) continue;
    motions.push({ path, back: track.restInverse.toArray(), nodes: track.chain.map(({ prs, rest }, index) => {
      const { matrix, move } = prs ? nodeMotion(pack, prs, rest, { ...FINE, step: 8 }) : { matrix: nodeMotion(pack, { base: { cycleMode: 2, frequency: 1, phaseWord: 0 } }, rest).matrix };
      return { scene: 0, parent: index - 1, billboard: -1, matrix, move };
    }) });
    motionNumbers.set(path, motions.length);
  }
  const sounds = [...new Set([...plan.sounds, eatenSound, CHANGE])], names = [{ item: 0, stem: "slot_changer", sound: sounds.indexOf(CHANGE) + 1 }];
  for (const item of catalog.items) for (const stem of new Set([...NAMED, ...item.states.get("Aim")?.auxFx ?? []])) {
    const path = plan.sound(item.idx, stem);
    if (!path) continue;
    if (!sounds.includes(path)) sounds.push(path);
    names.push({ item: item.idx, stem, sound: sounds.indexOf(path) + 1 });
  }
  at.sounds = sounds;
  const flat = value => flatten(value, key => numbers.get(key), path => sounds.indexOf(path) + 1, path => motionNumbers.get(path));
  // The magnet's field is a model, the lockdown missile's a stage of its own.
  const items = [...plan.items.values()].map(item => { const { field, ...rest } = flat(item); return { ...rest, ...(item.kind === "magnet" ? { magnet: field } : field && { field }) }; });
  return body({ kind: "itemFx", items, shared: flat(plan.shared), motions, names, soundPaths: sounds, eaten: { model: eaten, sound: sounds.indexOf(eatenSound) + 1 }, missingItems: missing, tuning: ITEM_FX_TUNING });
}

await exportEach(async (game, name) => {
  const at = shared ??= await open(game);
  if (name === "fx") return effects(at);
  if (name === "targets") {
    const { add, body } = models(at);
    for (const [key, path] of Object.entries(TARGETS)) await add({ path, key });
    return body({ kind: "itemTargets" });
  }
  if (name === "sounds") {
    if (!at.sounds) await effects(at);
    const pack = new Pack(), sounds = [];
    for (const path of at.sounds) sounds.push(await packedSound(pack, path, await at.file(path)));
    return pack.body({ kind: "itemSounds", sounds });
  }
  const { path } = resolveItemCubeModel(path => at.catalog.has(path), "", name.slice(4)), { add, body } = models(at);
  await add({ path });
  return body({ kind: "itemBox", id: name.slice(4) });
});
