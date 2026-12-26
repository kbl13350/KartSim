// What the garage page and the window 我的物品 are made of, taken with the web client's own code: ?part=art gives the pictures, places and
// words of the garage's pages, ?part=karts&from=0&to=400 what is known of these karts, ?part=plates the number plates, ?part=moves how some
// things rise and sink on their cards, ?part=cards how characters move there and where the cameras stand,
// ?part=faces&list=1-20.21 the faces of these characters that only this movement shows.
import * as garage from "@game/generated/GarageXView-DSeU5AUN.js";
import { LinearSRGBColorSpace, Vector3, WebGLRenderer } from "three";
import { CR, buttonStates, f4, plainPlate, plateOf } from "@game/generated/formats.js";
import { loadGame, loadRider, loadStage } from "./load.js";
import { layTrees, plain, post, spell } from "./trees.js";
import { C8, FI } from "@game/generated/library.js";
import { characterAssetOps, pk } from "@game/generated/vehicle.js";
import { characterArchive } from "@game/resources/character-archive.ts";
import { cardOf } from "@game/generated/ui.js";
import { loadBmlShared } from "@game/ui/bml-canvas.ts";
import { attribute, loadBml, mapTree, nodeName, prepare, withAttributes } from "@game/ui/bml-kit.ts";
import { exceedChoiceDefinition } from "@game/ui/garage-exceed-dialog.ts";
import { loadGarageSkillLayout, skillSelectionDefinition } from "@game/ui/garage-skill-dialog.ts";
import { windowData } from "@game/season/original.ts";
import { loadStuffInfo } from "@game/account/stuff-items.ts";
import { Pack } from "./pack.js";
import { motionClip } from "./skin.js";

const attributes = node => Object.fromEntries((node.attributes ?? []).map(entry => [entry.name, entry.value]));

async function art(library) {
  const about = {}, sent = new Set();
  const send = async (prefix, urls) => { for (const [name, url] of urls) { const key = `${prefix}-${name.replace(/[^\w@-]/g, letter => `~${letter.codePointAt(0).toString(16)}`)}`; if (sent.has(key)) continue; sent.add(key); await post(`picture/${key}`, await (await fetch(url)).blob()); } };
  const parts = await garage.loadGarageAssets(library, 1600);
  about.parts = { rects: plain(parts.rects), nodes: Object.fromEntries([...parts.nodes].map(([name, node]) => [name, attributes(node)])), strings: plain(parts.strings), list: parts.parts, cosmetics: parts.cosmetics, coatings: parts.coatings, models: plain(parts.partModels), scrollbar: parts.partScrollbar, cards: plain(parts.partCardLayouts), kartCard: parts.kartCardLayout };
  about.names = parts.parts.map(part => garage.partName(part, parts.strings, parts.parts));
  await send("garage", parts.imageUrls);
  for (const mode of ["kartune", "tuning"]) {
    const assets = await garage.loadTuningAssets(library, mode, 1600);
    about[mode] = { rects: plain(assets.rects), nodes: Object.fromEntries([...assets.nodes].map(([name, node]) => [name, attributes(node)])), strings: plain(assets.strings), actionFrames: plain(assets.actionFrames), windowFrames: plain(assets.windowFrames), qualityColors: plain(assets.qualityColors),
      enchant: assets.enchantDescriptions && [...assets.enchantDescriptions.values()], exceedTypes: assets.exceedTypes && [...assets.exceedTypes.values()],
      exceedUnable: assets.exceedTypeChange && [...assets.exceedTypeChange.unableTargets], fontLineScale: assets.fontLineScale };
    await send(mode, assets.urls);
  }
  about.skills = garage.xunSkills; about.abilities = garage.factoryAbilities; about.groups = garage.factoryGroups;
  await post("art", JSON.stringify(about, (key, value) => value instanceof Map ? plain(value) : value instanceof Set ? [...value] : value));
}

// The windows that the web client draws out of the original's own descriptions: every control with its place, pictures, words and
// colours, as BmlCanvas lays them out. The frames of all controls come with them.
async function windows(library) {
  const gui = "gui_/windowTemplate", scrap = "stage_/disassemble", change = "dialog/partsChangeDialog", rows = ["normal", "rare", "legend", "unique"];
  const wanted = {
    scrap: [scrap + "/stage_1600"], card: [gui + "/disassembleItemCard"], card12: [gui + "/disassembleItemCard12"], result: [gui + "/disassembleResultCard"], result12: [gui + "/disassembleResultCard12"],
    exchange: [change + "/partsChangeDialog@zz"], quantity: [change + "/partsPieceExchangeDialog@zz", "partsChangeDialog_stringBag"], things: ["dialog/garageDialog/myGarageDialog@zz"], thing: [gui + "/garageCard@cn"],
  };
  const shared = await loadBmlShared(library, "KartSim Exported", []), trees = {}, missing = [];
  for (const [name, [key, bag]] of Object.entries(wanted)) { const data = await windowData(library, key, bag); trees[name] = { ...data, strings: new Map([...shared.strings, ...data.strings]), folders: [data.folder, scrap, gui, change, "stage_/garageX", "stuff2_/parts", "stage_/common"] }; }
  // As in season/garage.ts: no exchange for X karts, the four rows one below the other.
  trees.exchange.root = mapTree(trees.exchange.root, node => {
    const name = nodeName(node), row = rows.findIndex(one => name.startsWith(one + "Template_"));
    if (name === "exchangePartsPiece_X") return withAttributes(node, { visible: "false" });
    if (name === "partsChangeDlgFrame") return withAttributes(node, { windowSize: "1050 800" });
    if (name === "partsChangeGrayBgFrame") return withAttributes(node, { windowSize: "1020 746" });
    if (row >= 0) return withAttributes(node, { adjust: "0 " + row * 170 });
  });
  const skill = "dialog2_/kart12SkillTuning", exceed = "dialog2_/exceedTypeChange";
  trees.skill = { root: prepare(library, skillSelectionDefinition(await loadGarageSkillLayout(library), () => 1), [skill, "stage_/common"]), folder: skill, strings: shared.strings, folders: [skill, "stage_/common"] };
  const close = async node => node.name === "CaptionWindow" && attribute(node, "setCloseButton") ? C8(library, node, exceed) : { ...node, children: await Promise.all(node.children.map(close)) };
  trees.exceed = { root: prepare(library, await close(exceedChoiceDefinition({ current: 2, choices: [2, 3, 4, 5] })), [exceed, skill, "stage_/common"]), folder: exceed, strings: shared.strings, folders: [exceed, skill, "stage_/common"] };

  const gacha = "dialog/gachaDialog", box = await loadBml(library, gacha, "mqHukubukuro@zz");
  const closed = async node => node.name === "CaptionWindow" ? C8(library, node, gacha) : { ...node, children: await Promise.all(node.children.map(closed)) };
  const boxed = [gacha, "gui_/monocoque", "stage_/common"];
  trees.box = { root: prepare(library, await closed(box), boxed), folder: gacha, strings: shared.strings, folders: boxed };

  const { trees: out, frames, file } = await layTrees(library, shared, trees, {
    scrap: ["check_1", "check_2", "check_4", ...[1, 2, 3, 4].map(grade => `disassemble_img_itemGrade${grade}@zz`), ...[1, 2, 3, 4, 5].map(grade => `unique${grade}_x`), "partsPiece_1", "partsPiece_2"], skill: [1, 2, 3].map(slot => `tuning_slotNum_0${slot}`) },
    ["BigCaptionDialog", "CaptionDialog", "TabBoxLarge", "NoFrame", "DefaultTooltipNew", "DefaultTooltip", "GreenBorderLinePanel", "TextButton", "DefaultVerticalScrollArea", "DefaultVerticalScrollButton"]);
  // What the window 我的物品 draws itself: its tabs and cards, and the words of its notices.
  const styles = {}, [config, states] = await Promise.all(["config", "frame"].map(name => loadBml(library, "gui_/monocoque", name)));
  for (const [name, folder, file] of [["tab", "dialog/garageDialog", "tabTemplate"], ["subTab", "dialog/garageDialog", "subTabTemplate"]]) styles[name] = buttonStates(await loadBml(library, folder, file), config, states);
  for (const name of ["ok", "cancel"]) { const all = [], visit = node => { if (nodeName(node) === name && node.name === "TextButton") all.push(node); node.children.forEach(visit); }; visit(trees.things.root); styles[name] = buttonStates(all[0], config, states); }
  for (const { states: all } of Object.values(styles)) for (const { frame } of all) if (frame.texture) await file(`frame-${frame.texture}`, `gui_/monocoque/${frame.texture}.png`);
  for (const [name, path] of [...Array.from({ length: 7 }, (_, at) => [`quality${at + 1}`, `${gui}/unique${at + 1}@zz.png`]), ["selectedCard", `${gui}/카트슬롯_선택2.png`], ["information", "stage_/common/대화상자정보.png"], ["warning", "stage_/common/대화상자경고.png"], ["level", `${gui}/turning_enhancedBG.png`],
    ...[1, 2, 3, 4, 5].map(level => [`level${level}`, `${gui}/tuning_mark_s_${level}.png`])]) if (library.canonicalCandidates(path).length) await file(name, path); else missing.push(path);
  for (const state of [1, 2, 3, 4]) { const [found] = library.files.filter(one => one.virtualPath.endsWith(`/tuninglevel_btnStart_${state}.png`)); await file(`tuninglevel_btnStart_${state}`, found.virtualPath); }
  await post("windows", JSON.stringify({ trees: out, frames: plain(frames), styles, missing }));
}

// The names of all things in the order of the lists, and what the counted things are and look like.
async function things(library) {
  const { characters, equipment, karts } = await library.timeAttackGarageCatalog(), lists = {}, stuff = {}, icons = [];
  for (const one of characters) (lists[1] ??= []).push([one.itemId, one.title]);
  for (const one of karts) (lists[3] ??= []).push([one.itemId, one.title]);
  for (const one of equipment) (lists[one.category] ??= []).push([one.itemId, one.title]);
  for (const [key, one] of await loadStuffInfo(library)) {
    const icon = one.icon && library.canonicalCandidates(one.icon)[0];
    stuff[key] = one.name;
    if (icon) { icons.push(key); await post(`picture/s-${key.replace(":", "-")}`, await icon.bytes()); }
  }
  await post("things", JSON.stringify({ kinds: [...new Set(equipment.map(one => `${one.category}:${one.kind}`))], order: [...new Set(equipment.map(one => one.category))], lists, stuff, icons }));
}

// The pages of the window that explains the factory.
async function tutorial(library) {
  const plant = await loadBml(library, "dialog/tutorial/plant", "tutorial@cn"), words = await loadBml(library, "dialog/tutorial", "tutorial_stringBag");
  const about = { pages: plant.children.map(attributes), words: words.children.map(node => [attributes(node), node.children.map(attributes)]), templates: {} };
  for (const { template, image } of about.pages) {
    const node = await loadBml(library, "dialog/tutorial", `template${template}`);
    about.templates[template] = [attributes(node), ...node.children.map(attributes)];
    await post(`picture/w-tutorial-${spell(image)}`, await library.canonicalCandidates(`dialog/tutorial/plant/${image}.png`)[0].bytes());
  }
  const all = [], visit = (node, deep) => { all.push([deep, node.name, attributes(node)]); node.children.forEach(child => visit(child, deep + 1)); };
  visit(await loadBml(library, "dialog/tutorial", "tutorial"), 0);
  await post("tutorial", JSON.stringify({ ...about, all }));
}

// The turning parts and the booster effects on their cards, as pictures of one round each.
async function films(game, more) {
  const { library } = game, stage = await loadStage(game), renderer = new WebGLRenderer({ alpha: true, antialias: true, preserveDrawingBuffer: true }), about = {};
  renderer.outputColorSpace = LinearSRGBColorSpace; renderer.setClearColor(0, 0); renderer.autoClear = false;
  const parts = await garage.loadGarageAssets(library, 1600);
  const wanted = [...new Set(Object.values(plain(parts.partModels)))].map(path => [path, [[180, 103], [50, 50], [78, 76]]]);
  for (const effect of parts.cosmetics) if (effect.previewModel) wanted.push([effect.previewModel, [[136, 100]]]);
  if (more) {
    const tuning = await garage.loadTuningAssets(library, "tuning", 1600), scene = node => attribute(node, "scene");
    const slot = parts.nodes.get("/equipedParts_12/tuneEnginePatch/item/partsLvMaxEffect1s"), states = ["enableTune", "enableReset"].map(name => tuning.nodes.get(name));
    const point = (await garage.loadTuningAssets(library, "kartune", 1600)).nodes.get("tuningPoint1s");  // plays once, so it has more pictures
    wanted.splice(0, Infinity, ...states.map((node, at) => [`stage_/tuning/${scene(node)}.1s`, [[110, 110]], node, `cube${at}`]), [`stage_/common/${scene(slot)}.1s`, [[78, 76]], slot, "best"], [`stage_/kartune/${scene(point)}.1s`, [[100, 40]], point, "point", 1000 / 30]);
    await tutorial(library);
  }
  const names = new Map();
  for (const [path, sizes, panel, title, step = 80] of wanted) {
    if (names.has(path)) continue;
    const name = title ?? `film${names.size}`;
    names.set(path, name);
    try {
      const model = await garage.loadPartModelScene(library, { path, panel }, stage.environment, stage.binding), ms = model.durationMs || 1000, frames = Math.min(48, Math.max(1, Math.round(ms / step)));
      about[path] = { name, ms, frames, sizes };
      for (const [width, height] of sizes) {
        const columns = Math.min(frames, 8), sheet = new OffscreenCanvas(columns * width, Math.ceil(frames / columns) * height), context = sheet.getContext("2d");
        renderer.setSize(width, height, false);
        for (let frame = 0; frame < frames; frame++) {
          model.seek(frame * ms / frames);
          for (let again = 0; again < (frame ? 1 : 3); again++) { model.update(width, height); renderer.clear(true, true, true); f4(renderer, model.scene, model.camera); if (!frame) await new Promise(done => setTimeout(done, 60)); }
          context.drawImage(renderer.domElement, frame % columns * width, Math.floor(frame / columns) * height);
        }
        await post(`picture/w-${name}-${width}`, await sheet.convertToBlob({ type: "image/png" }));
      }
      model.dispose();
    } catch (error) { about[path] = { error: String(error) }; }
  }
  await post(more ? "more" : "films", JSON.stringify(about));
}

// How paints, plates, tyre marks and dyes rise and sink on their cards: their height in a place 222 by 153, at 40 moments of one round.
// Each kind moves alike; what else is worn stands still there.
async function moves(game) {
  const { library } = game, stage = await loadStage(game), { equipment } = await library.timeAttackGarageCatalog(), heights = {}, ms = 10000 / 3, count = 40;
  let clock = 1000;
  performance.now = () => clock;
  for (const category of [2, 4, 27, 70]) {
    clock = 1000;
    const card = await cardOf(library, equipment.find(item => item.category === category), stage.environment, stage.binding);
    let mesh;
    card.scene.traverse(one => { if (one.isMesh) mesh ??= one; });
    mesh.geometry.computeBoundingBox();
    const { min, max } = mesh.geometry.boundingBox;
    // Of what faces the camera.
    const height = () => {
      card.update(222, 153); card.scene.updateMatrixWorld(true);
      const corners = [0, 1, 2, 3, 4, 5, 6, 7].map(at => new Vector3(at & 1 ? min.x : max.x, at & 2 ? min.y : max.y, at & 4 ? min.z : max.z).applyMatrix4(mesh.matrixWorld).project(card.camera));
      return corners.sort((a, b) => a.z - b.z)[0].y * -153 / 2;
    };
    const rest = height();
    heights[category] = Array.from({ length: count }, (_, step) => { clock = 1000 + ms * step / count; return +(height() - rest).toFixed(1); });
    card.dispose();
  }
  await post("moves", JSON.stringify({ ms, heights }));
}

// The movement of each character on its card (f08): most take the common one. And the camera before each kind of worn thing: its place, what
// it looks at and its angle in a place 222 by 153.
async function cards(game) {
  const { library } = game, stage = await loadStage(game), { characters, equipment } = await library.timeAttackGarageCatalog(), of = {}, failed = [], pack = new Pack(), clips = [], known = new Map(), cameras = {};
  for (const one of characters) {
    try {
      const byName = await characterArchive(library.files, library.get(one.path)), costume = CR([...byName.keys()], await pk(library, one.internalId, one.uniform ?? "1", one.path));
      const file = byName.get((costume.motionFolder ? `${costume.motionFolder}/f08.1s` : "f08.1s").toLowerCase()) ?? library.files.find(entry => entry.sourceName.toLowerCase() === "character_common.rho" && entry.name?.toLowerCase() === "f08.1s");
      const bytes = await file.bytes(), key = [...new Uint8Array(await crypto.subtle.digest("SHA-1", bytes))].join();
      if (!known.has(key)) { known.set(key, clips.length); clips.push(motionClip(pack, `f08-${clips.length}`, FI(bytes).root.value, false)); }
      of[one.itemId] = known.get(key);
    } catch (error) { failed.push([one.itemId, String(error)]); }
  }
  for (const kind of new Set(equipment.map(item => item.kind))) {
    try {
      const card = await cardOf(library, equipment.find(item => item.kind === kind), stage.environment, stage.binding), { camera } = card;
      card.update(222, 153); camera.updateMatrixWorld(true);
      cameras[kind] = [camera.position.toArray(), camera.getWorldDirection(new Vector3()).toArray(), camera.fov, camera.near, camera.far];
      card.dispose();
    } catch (error) { failed.push([kind, String(error)]); }
  }
  const paints = Object.fromEntries((await library.timeAttackGarageCatalog()).karts.map(kart => [kart.itemId || kart.systemKey, kart.orgColorId]));
  await post("cards", JSON.stringify({ of, failed, cameras, paints, skidMarks: equipment.filter(item => item.kind === "skidMark").map(item => item.itemId) }));
  await post("item/cards", new Blob(pack.body({ kind: "cards", id: "cards", rider: { clips } })));
}

async function faces(game, list) {
  const stage = await loadStage(game), all = [], paints = new Map(), failed = [];
  characterAssetOps.standardMotionNames = [...characterAssetOps.standardMotionNames, "f08"];
  for (const [id, wanted] of list.split(",").map(one => one.split("-"))) {
    try {
      const rider = await loadRider(game, stage, Number(id), 0);
      for (const [texture, both] of rider.paints) paints.set(texture, both);
      for (const face of wanted.split(".").map(Number)) if (rider.ground.faces.has(face)) all.push([Number(id), face, rider.ground.faces.get(face)]); else failed.push([id, face]);
    } catch (error) { failed.push([id, String(error)]); }
  }
  const pack = new Pack(paints);
  await post("item/faces", new Blob(pack.body({ kind: "cards", id: "faces", faces: all.map(([character, face, texture]) => ({ character, face, texture: pack.texture(texture) })) })));
  await post("failed/faces", JSON.stringify(failed));
}

// The number plates as they are laid into a kart's picture: first the one of a kart without any, then those of the shop.
async function plates(library) {
  const ids = (await library.timeAttackGarageCatalog()).equipment.filter(item => item.category === 4).map(item => item.itemId), columns = 16, failed = [];
  const made = [["", await plainPlate(library)]];
  for (const id of ids) try { made.push([id, await plateOf(library, id, "")]); } catch (error) { failed.push([id, String(error)]); }
  const sheet = new OffscreenCanvas(columns * 45, Math.ceil(made.length / columns) * 20), context = sheet.getContext("2d");
  made.forEach(([, { width, height, pixels }], i) => context.putImageData(new ImageData(new Uint8ClampedArray(pixels), width, height), i % columns * 45, Math.floor(i / columns) * 20));
  await post("picture/w-plates", await sheet.convertToBlob({ type: "image/png" }));
  await post("plates", JSON.stringify({ ids: made.slice(1).map(([id]) => id), failed }));
}

async function karts(library, from, to) {
  const all = (await library.timeAttackGarageCatalog()).karts, rows = [], failed = [];
  const sources = {}, { parts } = await garage.loadGarageAssets(library, 1600);
  for (const kart of all.slice(from, to)) {
    try {
      const identity = { itemId: kart.itemId, systemKey: kart.systemKey }, xun = kart.engineGrade === 9;
      const parameter = kart.itemId === 0 ? (await garage.loadSpecification(library, kart.path, kart.systemKey)).parameter.value : undefined;
      const base = garage.createPreview(identity, 7, parameter, garage.defaultVersion).spec;
      const source = await garage.loadScoreSource(library, kart.path, xun ? "xun-body" : "x-v1");
      sources[xun ? "xun" : "x-v1"] ??= { table: { kind: source.table.kind, rows: plain(source.table.rows) }, parts: source.parts, grid: source.grid && Object.fromEntries([...source.grid].map(([grade, fields]) => [grade, plain(fields)])), skills: plain(source.skills), factory: plain(source.factory) };
      const scores = garage.vehicleScores(source, base, kart.engineGrade, {}, parts);
      const radar = kart.engineGrade <= 6 ? (await garage.loadRadar(library, kart.path)).input : undefined;
      const { itemId, systemKey, title, internalId, kartType, engineGrade, uniqueLevel, vehicleRarityLevel, identityClass, defaultGrades } = kart;
      const fixed = Object.fromEntries(Object.entries(base).filter(([name]) => /^default|^partsLocks|^partsBoosterEffectLock/.test(name)));
      rows.push({ itemId, systemKey, title, internalId, kartType, engineGrade, uniqueLevel, vehicleRarityLevel, identityClass, defaultGrades, ...fixed, input: source.input, scores, radar, functions: garage.vehicleFunctions(base).map(effect => effect.nameKey), factory: garage.factoryAllowed(kart.engineGrade, kart.title) });
    } catch (error) { failed.push([kart.itemId, kart.systemKey, String(error)]); }
  }
  const weights = plain((await garage.loadRadar(library, all.find(kart => kart.engineGrade <= 6 && kart.itemId).path)).weights);
  await post("karts", JSON.stringify({ total: all.length, rows, failed, sources, weights }));
}

try {
  const query = new URLSearchParams(location.search), game = await loadGame(), { library } = game;
  if (query.get("part") === "art") await art(library); else if (query.get("part") === "windows") await windows(library); else if (query.get("part") === "things") await things(library); else if (query.get("part") === "plates") await plates(library); else if (query.get("part") === "moves") await moves(game); else if (query.get("part") === "cards") await cards(game); else if (query.get("part") === "faces") await faces(game, query.get("list")); else if (["films", "more"].includes(query.get("part"))) await films(game, query.get("part") === "more"); else await karts(library, +query.get("from"), +query.get("to"));
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
