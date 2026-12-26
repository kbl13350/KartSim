// Exports what a kart shows while it is driven:  ?list=common,karts-<from>-<to>,booster-<type>,…
//   common            waves around the kart, crash, shock wave, charger, road dust, slipstream, the pictures of trails and drifting
//   booster-<type>    one booster's flames in every kind and engine grade that a kart with it has
//   skid-<item>       the picture of the tyre marks an item leaves
//   coat-<number>     the picture that a coating mirrors in a kart
//   tuning            what tells before the start that a kart is tuned: the chips beside it and the banner's ground
//   extras            what the garage puts on a kart: the colours of tail lamps, the types of flames, coatings, the items with tyre marks
//   roads-<track>     where its roads raise dust or water or let a kart slip
//   karts-<from>-<to> which of these each kart has and where (rows of the garage's list)
import { findTrackChoice } from "@game/resources/track-duplicates.ts";
import { DataTexture, PerspectiveCamera, Scene } from "three";
import { J5, T, YW, c5, p2, x1, y9 } from "@game/generated/formats.js";
import { HI as coatedParts } from "@game/generated/library.js";
import { JI, Me0 as coatings, ReadyCamera, chargerEffectOps, h6, kartResources, pe0 as garageLooks, vehicleAssetOps, yk as mayBeCoated } from "@game/generated/vehicle.js";
import { PRACTICE_SCENE_IDS } from "@game/resources/practice-scene.ts";
import { selectSkidTexture } from "@game/vehicle/drift-effect.ts";
import { projectTailLampDefinition, parseTailLampColor } from "@game/vehicle/tail-lamp-effect.ts";
import { DEFAULT_ROAD_DUST_SPEED_KMH } from "@game/vehicle/road-dust-effect.ts";
import { parseMotionBlurColor } from "@game/vehicle/motion-blur-effect.ts";
import { exportEach, kartView, loadStage } from "./load.js";
import { Pack } from "./pack.js";
import { SceneWriter } from "./scene.js";

const SKID = 27, FINE = { step: 1000 / 60, longest: 12000 }, f32 = Math.fround;
const WAVES = "effect/boosterWave/", DUST = ["desertdust", "valleydust", "water", "waterspark", "citywaterspark"];
const PICTURES = { trail: "effect/tailLamp/tailLamp0.png", drift: "effect/drift/drift.png", driftSlip: "effect/drift/drift2.png", spinSlip: "effect/drift/drift007.png",
  driftAlternative: "effect/drift/drift3.png", spinAlternative: "effect/drift/drift005.png", crash1: "effect/crash/crash1.png", crash2: "effect/crash/crash2.png",
  zetAir: "effect/zetAir/zetAir.png", blur1: "effect/boosterBlur/blurMask.png", blur2: "effect/boosterBlur/blurMask2.png" };

let stage;

/** Puts effect scenes into a pack; `ranges` says which of its objects, nodes and curves are whose. */
function models({ library }, stage) {
  const pack = new Pack(), writer = new SceneWriter(pack, stage.binding.request(stage.environment), { keepBlended: true, fine: FINE, size: 0 }), ranges = [], textures = new Map();
  /** `prepare` changes the loaded scene; `bias` moves all its parts in the drawing order; `centred`: its root's own place and size do not count. */
  const add = async (key, path, identity, { scale = 1, convert = false, prepare, bias, centred } = {}) => {
    const files = library.exactCanonicalCandidates(path);
    if (files.length !== 1) throw Error(`${files.length} files ${path}`);
    const decoded = y9(await files[0].bytes()), root = decoded.root.kind === "track" ? decoded.root.scene : decoded.root;
    if (centred) Object.assign(root, { position: [0, 0, 0], scale: [1, 1, 1] });
    if (scale !== 1) root.scale = root.scale.map(value => f32(value * f32(scale)));
    const options = { environment: stage.environment, stageBinding: stage.binding, advanceEnvironment: false, textureCache: textures };
    if (!convert) options.convertClientCoordinates = false;
    const scene = await c5(decoded, library, files[0].virtualPath, identity, options);
    prepare?.(scene.object);
    const at = [writer.objects.length, writer.nodes.length, writer.curves.length], before = new Set(pack.warnings);
    writer.collect(scene);
    for (const warning of [...pack.warnings]) if (!before.has(warning)) { pack.warnings.delete(warning); pack.warnings.add(`${key}: ${warning}`); }
    writer.finish();
    if (bias !== undefined) for (const object of writer.objects.slice(at[0])) object.bias = bias;
    ranges.push({ key, scene: writer.scenes.length - 1, objects: at[0], nodes: at[1], curves: at[2],
      objectCount: writer.objects.length - at[0], nodeCount: writer.nodes.length - at[1], curveCount: writer.curves.length - at[2] });
  };
  const body = document => pack.body({ ...document, models: ranges, objects: writer.objects, scenes: writer.scenes, sceneNodes: writer.nodes, curves: writer.curves });
  return { pack, add, body, has: path => library.exactCanonicalCandidates(path).length === 1 };
}

async function common(game) {
  const { library } = game, { pack, add, body } = models(game, stage), pictures = [];
  for (const file of library.entriesUnderCanonicalPrefix(WAVES)) if (file.virtualPath.endsWith(".1s")) {
    const wave = file.virtualPath.slice(file.virtualPath.lastIndexOf("/") + 1, -3);
    await add(`wave/${wave}`, `${WAVES}${wave}.1s`, { id: `effect:boosterWave:${wave}` });
  }
  await add("magnet", "item/magnet/item01.1s", { id: "item" });
  await add("shockWave", "effect/shockWave/effect.1s", { id: "effect:shockWave" }, { convert: true });
  await add("crash", "effect/crash/crash.1s", { id: "effect:crash" }, { convert: true });
  const onKart = { bias: -1000, prepare: object => { chargerEffectOps.prepareTexture(object); chargerEffectOps.configureMaterials(object); } };
  await add("charger", "effect/charger/카트바디차저발동.1s", { id: "effect:charger" }, onKart);
  for (const name of DUST) await add(`dust/${name}`, `effect/dust/${name}.1s`, { id: `effect:dust:${name}` }, onKart);
  await add("draft", "effect/draft/effect.1s", { id: "effect:draft" });
  await add("draftBurst", "effect/draft/slipstream_EF.1s", { id: "effect:draft-burst" });
  for (const [name, path] of Object.entries(PICTURES)) {
    const files = library.exactCanonicalCandidates(path);
    if (files.length !== 1) throw Error(`${files.length} files ${path}`);
    pictures.push({ name, texture: await picture(pack, name, files[0]) });
  }
  pictures.push({ name: "skid", texture: await picture(pack, "skid", selectSkidTexture(library)) });
  return body({ kind: "driving", pictures, readyCamera: await readyCamera(library, pack) });
}

/** A texture of the web client's own effects, as its loaders make them (p2 decodes the png). */
async function picture(pack, name, file) {
  const { pixels, width, height } = await p2(await file.bytes()), linear = ["trail", "blur1", "blur2"].includes(name), clamp = name.startsWith("blur");
  const texture = new DataTexture(pixels, width, height);
  Object.assign(texture, { name, flipY: false, minFilter: linear ? 1006 : 1003, magFilter: linear ? 1006 : 1003, wrapS: clamp ? 1001 : 1000, wrapT: clamp ? 1001 : 1000 });
  return pack.texture(texture);
}

const skidPicture = async (library, item) => selectSkidTexture(library, (await library.timeAttackDecorationItem(SKID, item)).internalId);

async function skid({ library }, item) {
  const pack = new Pack(), file = await skidPicture(library, item);
  return pack.body({ kind: "skid", id: String(item), pictures: [{ name: "skid", texture: await picture(pack, "skid", file) }] });
}

async function coat({ library }, number) {
  const pack = new Pack(), [file] = library.exactCanonicalCandidates(`effect/envMap/env${number}.png`);
  return pack.body({ kind: "coat", id: String(number), pictures: [{ name: "coat", texture: await picture(pack, "coat", file) }] });
}

async function tuning(game) {
  const { pack, add, body } = models(game, stage), file = game.library.files.find(({ sourceName, virtualPath }) => sourceName.toLowerCase() === "gui_windowtemplate.rho" && /(^|\/)ingame_tuningTextBg\.png$/i.test(virtualPath));
  for (const [key, name] of [["factory", "enchant"], ["xun", "강화5단계"]]) await add(key, `effect/enchant/${name}.1s`, { id: "effect:enchant" }, { centred: true });
  return body({ kind: "driving", pictures: [{ name: "banner", texture: await picture(pack, "banner", file) }] });
}

async function extras({ library }) {
  const looks = await garageLooks(library), rgb = ({ color }) => { const { r, g, b } = parseTailLampColor(color); return [r, g, b]; };
  const lamps = ["classic", "xun"].map(family => looks.filter(look => look.slot === "tailLamp" && look.family === family).map(look => ({ id: look.id, color: rgb(look) })));
  if (JSON.stringify(lamps[0]) !== JSON.stringify(lamps[1])) throw Error("the lamps of the two kinds of karts are not the same");
  const flames = looks.filter(look => look.slot === "boosterEffect" && library.exactCanonicalCandidates(`effect/booster/${look.effect}/booster.1s`).length).map(({ id, effect }) => ({ id, type: effect }));
  const skids = [];
  // Three have no picture (27 to 29, bank notes): with them the web client loads no race.
  for (const { itemId } of (await library.timeAttackGarageCatalog()).equipment.filter(item => item.category === SKID))
    await skidPicture(library, itemId).then(() => skids.push(itemId), () => {});
  const coats = (await coatings(library)).filter(coat => !coat.unavailableReason).map(({ id, family, textureIndex }) => ({ id, xun: family === "xun", picture: textureIndex }));
  return JSON.stringify({ lamps: lamps[0], flames, skids, coats });
}

/** The camera's flight to the kart before a start, for a kart at 0 that looks along z: every 16 ms its place, what it looks along and its up. */
function readyCamera({ files }, pack) {
  const file = files.find(entry => entry.sourceName.toLowerCase() === "stage_common.rho" && entry.name.toLowerCase() === "readycamera.1s");
  return file.bytes().then(bytes => {
    const ready = new ReadyCamera(y9(bytes)), { fieldOfViewDegrees: degrees, nearClip: near, farClip: far } = ready.path.at(-1).source.camera, camera = new PerspectiveCamera(), values = [];
    const axis = (x, y, z) => ({ x, y, z }), kart = { position: axis(0, 0, 0), right: axis(1, 0, 0), up: axis(0, 1, 0), forward: axis(0, 0, 1) };
    ready.start();
    for (let ms = 0; ms <= 4000; ms += 16) {
      ready.apply(camera, 1000 + ms, kart);
      const { elements } = camera.matrixWorld;
      values.push(...elements.slice(12, 15), ...elements.slice(8, 11).map(value => -value), ...elements.slice(4, 7));
    }
    return { degrees, near, far, values: pack.blob(new Float32Array(values)) };
  });
}

const FAMILIES = ["booster", "boosterFlare"], KINDS = ["booster", "boosterTeam", "boosterPlay"];
// Karts below the seventh grade have no dual boosters, those of the eighth and ninth their own looks of them.
const DUAL = { boosterDualIdle: ["boosterDualIdle_S", "boosterDualIdle"], boosterDual: ["boosterDual_S", "boosterDual"], boosterDualIdleTeam: ["boosterDualIdle_T"], boosterDualTeam: ["boosterDual_T"] };

async function booster(game, type) {
  const { add, body, has } = models(game, stage);
  for (const family of FAMILIES) {
    for (const kind of KINDS) if (has(`effect/${family}/${type}/${kind}.1s`))
      await add(`${family}/${kind}`, `effect/${family}/${type}/${kind}.1s`, { id: `effect:${family}:${type}`, folder: type === "dark" && kind === "boosterPlay" ? "8soon" : undefined }, { scale: 1.2 });
    for (const [kind, names] of Object.entries(DUAL)) for (const name of names) if (has(`effect/${family}/${type}/${name}.1s`))
      await add(`${family}/${name}`, `effect/${family}/${type}/${name}.1s`, { id: `effect:${family}:${type}:${kind}` }, { scale: 1.2 });
  }
  return body({ kind: "booster", id: type });
}

/** The parts of a kart that a coating covers; none if it takes no coating (Ak of the web client). */
function coated(visual, model) {
  try { mayBeCoated(visual); } catch { return []; }
  const { draws, unclassified } = coatedParts(model, visual.attachments);
  return unclassified.length ? [] : draws.filter(({ record }) => record === "coating");
}

/** What no other pack tells of a kart: from its parameters and its model, as loadVehicleAsset does. The numbers of the nodes are those of its own pack (kart.js). */
async function kart({ library, builder }, identity, waveOf, exceeds) {
  const items = { ...Object.fromEntries(Array.from({ length: 80 }, (_, index) => [index, 0])), 2: 1, 3: identity.itemId }, grade = identity.engineGrade ?? 0;
  const asset = await builder.loadVehicleRuntime(identity.path, identity.textureKey, identity.fixedPlateId, library, stage.environment, stage.binding,
    { initial: "", equipment: { kartSerial: 0, itemIds: items } }, undefined, undefined, undefined, identity.systemKey, false, false);
  const { visual, imported } = asset, own = identity.itemId === 0 ? (await kartResources(library, identity.path, identity.systemKey)).parameter.value : undefined;
  const spec = h6(JI({ itemId: identity.itemId, systemKey: identity.systemKey }, 7, own, "国服").spec, "国服", 7);
  const setup = vehicleAssetOps.makeDriftSetup(imported.model, imported.renderScene, spec.motorcycleType !== 0, spec.effectSetupSelectorByte);
  const { nodes, bySource } = imported.renderScene, view = kartView(asset, new Scene()), indexOf = new Map();
  bySource.get(J5(imported.model).children[6]?.value)?.clear();  // the rider's place
  const walk = object => { indexOf.set(object, indexOf.size); object.children.forEach(walk); };
  walk(view.modelMount.children[0]);
  const at = object => { if (!indexOf.has(object)) throw Error("a node that is not in its tree"); return indexOf.get(object); };
  const boosters = visual.boosterTypes.flatMap((type, index) => {
    const node = type && nodes.get(visual.attachments[index])?.object;
    return node ? [{ type, node: at(node) }] : [];
  });
  const lamps = projectTailLampDefinition(visual), trails = lamps.records.flatMap(({ attachmentSlot, source }) => {
    const attachment = nodes.get(visual.attachments[attachmentSlot]), long = source === "tail-lamp";
    if (!attachment) return [];
    const rigid = long ? attachment.source.children[0]?.value : undefined, object = rigid?.className === "ReToonRigid" ? bySource.get(rigid) ?? attachment.object : attachment.object;
    const { r, g, b } = parseTailLampColor(long ? lamps.tailLampColorSource : lamps.shortTrailColorSource);
    return [{ node: at(object), brief: !long, width: long ? lamps.tailLampSize : lamps.shortTrailSize, color: [r, g, b] }];
  });
  const coats = grade === 8 || grade === 9 ? coated(visual, imported.model).map(({ source, origin }) => ({ node: at(bySource.get(source).children[0]), origin: origin.map(value => Math.round(value * 1e5) / 1e5) })) : [];
  const exceed = grade < 7 || grade > 9 ? "" : exceeds.get(spec.defaultExceedType) ?? visual.exceedWaveType, blur = visual.boosterBlur ? parseMotionBlurColor(visual.boostBlurColorSource) : 0;
  return { id: identity.itemId, title: identity.title ?? identity.name ?? "", grade, boosters, trails, wave: waveOf(visual.boosterWaveType), driftWave: waveOf(visual.driftBoostEffectType),
    exceedWave: exceed && waveOf(exceed) === exceed ? exceed : "", skids: setup.sources.flatMap(({ x, y }) => [x, y]), skidWidth: setup.width,
    coats, blur: visual.boosterBlur ? [blur >>> 24, blur >> 16 & 255, blur >> 8 & 255, blur & 255] : [], boosterMs: Math.trunc(spec.normalBoosterTime), chargerMs: Math.trunc(f32(spec.chargerSystemUseTime)), nodes: indexOf.size };
}

async function karts(game, from, to) {
  const { library } = game, rows = [], problems = {}, list = (await library.timeAttackGarageCatalog()).karts.slice(from, to)
    .filter(row => row.itemId || row.systemKey === "practiceKart"), exceeds = new Map();
  const waveOf = wanted => wanted && library.exactCanonicalCandidates(`${WAVES}${wanted}.1s`).length === 1 ? wanted : "effect";
  for (const entry of x1(await library.exactCanonicalCandidates("zeta_/cn/engine/exceedTypeChange.xml")[0].bytes()).root.children.find(child => child.name === "exceedTypeList").children)
    if (entry.name === "exceedType") exceeds.set(Number(T(entry, "id")), T(entry, "exceedWaveType"));
  exceeds.delete(0);
  for (const identity of list) try { rows.push(await kart(game, identity, waveOf, exceeds)); } catch (error) { problems[identity.itemId] = String(error?.stack ?? error).slice(0, 600); }
  return JSON.stringify({ rows, problems });
}

/** The triangles of a track's roads that raise something behind the wheels or let them slip: nine numbers each, for `kinds` one after the other. */
async function roads({ library }, id) {
  const row = findTrackChoice(await library.timeAttackTrackCatalog(), id), model = y9(await library.get(row?.path ?? `track_/${id}/track.1s`).bytes());
  const road = YW(model, "time-attack", { roadExtent: 1e6, ...PRACTICE_SCENE_IDS.has(id) && { practiceScene: id } }), kinds = new Map();
  for (const { a, b, c, roadDescriptor } of [...road.collisionTriangles, ...road.deferredRoadTriangles]) {
    const value = name => roadDescriptor.road.attributes.find(attribute => attribute.name === name)?.value, dust = value("dust"), slip = value("surface") === "slip";
    if (!dust && !slip) continue;
    const speed = Number.parseFloat(value("dustVel") ?? ""), key = `${dust}|${speed}|${slip}`;
    if (!kinds.has(key)) kinds.set(key, { dust: dust ?? "", speed: Number.isFinite(speed) ? speed : DEFAULT_ROAD_DUST_SPEED_KMH, slip, corners: [] });
    kinds.get(key).corners.push(...[a, b, c].flatMap(({ x, y, z }) => [x, y, z]));
  }
  return JSON.stringify({ id, kinds: [...kinds.values()] });
}

await exportEach(async (game, name) => {
  stage ??= await loadStage(game);
  const [, kind, rest] = /^([a-z]+)-?(.*)$/.exec(name);
  if (kind === "common") return common(game);
  if (kind === "booster") return booster(game, decodeURIComponent(rest));
  if (kind === "roads") return roads(game, rest);
  if (kind === "skid") return skid(game, Number(rest));
  if (kind === "coat") return coat(game, Number(rest));
  if (kind === "tuning") return tuning(game);
  if (kind === "extras") return extras(game);
  return karts(game, ...rest.split("-").map(Number));
});
