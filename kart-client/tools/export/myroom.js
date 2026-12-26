// The player's room (小屋), taken with the web client's own code: ?part=windows its menu and windows, ?part=tables what they list, with the
// signs of careers and emblems, ?part=rooms&list=0,1 where riders and karts stand in these rooms and what stops them, ?part=walk the strides.
import { Box3, Raycaster, Vector3 } from "three";
import { CR, W1, sn, y9 } from "@game/generated/formats.js";
import { FI } from "@game/generated/library.js";
import { pk } from "@game/generated/vehicle.js";
import { characterArchive } from "@game/resources/character-archive.ts";
import { loadBmlShared } from "@game/ui/bml-canvas.ts";
import { mapTree, nodeName, withAttributes } from "@game/ui/bml-kit.ts";
import { windowData } from "@game/season/original.ts";
import { loadMyRoomCatalog } from "@game/ui/my-room-catalog.ts";
import { findMyRoomSceneAssets, myRoomCollider, myRoomSceneAnchors, myRoomSceneFrame } from "@game/ui/my-room-scene.ts";
import { loadCareerTable, loadEmblemTable } from "@game/myroom/myroom-data.ts";
import { myRoomBgmPath } from "@game/myroom/my-room-bgm.ts";
import { loadMyRoomBgmSources } from "@game/myroom/my-room-music.ts";
import { loadGame } from "./load.js";
import { Pack } from "./pack.js";
import { motionClip } from "./skin.js";
import { layTrees, plain, post } from "./trees.js";

const room = "stage_/myRoom", expedition = "dialog/racingExpeditionDialog", crew = "dialog/racingExpeditionSelectCrewDialog", couple = "dialog2_/couple";
const WINDOWS = {
  hud: [room + "/mq_window@zz", "stage_stringBag"], admin: ["dialog/roomAdmin/mq_dialog@zz"], find: ["dialog2_/findRider/mq_dialog@zz"], password: ["dialog2_/passwordBox/passwordBox@zz"], reward: ["dialog/itemDictionaryReward/itemDictionaryReward@zz"],
  emblems: ["dialog/roomEmblem/mq_dialog@zz"], otherEmblems: ["dialog/roomEmblem/otherEmblemDialog@zz"], emblemCard: ["dialog/roomEmblem/cardTemplate"],
  career: ["dialog2_/newCareer/newCareer@zz", "newCareer_stringBag"], careerRow: ["dialog2_/newCareer/careerTemplate"], careerDone: ["dialog2_/newCareer/completeCareerTemplate"],
  dictionary: ["dialog/itemDictionary/itemDictionary@zz", "itemDictionary_stringBag"], dictionaryCard: ["dialog/itemDictionary/itemDictionaryCard"],
  expedition: [expedition + "/mq_dialog@zz", "stringBag"], mission: [expedition + "/missionButton@zz"], token: [expedition + "/mqUseRacingTokendialog@zz", "stringBag"],
  crew: [crew + "/mq_dialog@zz", "stringBag"], crewCard: [crew + "/crewButton@zz"], friendCard: [crew + "/friendButton@zz"], friends: [crew + "/mqSelectFriendDialog@zz", "stringBag"],
  coupleSelect: [couple + "/mqSelectRider@zz", "selectRider_stringBag"], coupleRequest: [couple + "/mqRequesting@zz", "requesting_stringBag"], coupleAccept: [couple + "/mqAccept@zz", "accept_stringBag"], coupleBroken: [couple + "/mqBroken@zz", "accept_stringBag"],
};
const series = name => [1, 2, 3, 4].map(state => name.replace(/(@zz)?$/, `${state}$1`)), themes = [0, 1, 2, 3, 4, 5, 6, 7].map(theme => `tag_theme_${theme}@zz`), levels = [0, 1, 2, 3, 4, 5].map(level => `tuning_mark_s_${level}`);
const MORE = {
  career: ["career_img_newICON"], careerRow: ["career_img_star_0", "career_img_star_1", ...[1, 2, 3].flatMap(state => [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(tier => `career_img_point${state}_${tier}`))],
  dictionary: [1, 2, 3, 4].flatMap(group => [1, 2, 3].flatMap(sub => series(`collect_btn_2depthMenu${group}${sub}_@zz`))),
  expedition: [...themes, ...levels, ...series("slotItem_character_"), ...series("slotItem_noReward_"), "icon_rp", "icon_lucci", "icon_rewardBox"], mission: [...themes, "mission_tag_d", "mission_tag_g@zz", "mission_tag_y", "mission_tag_b"],
  crewCard: [...themes, ...levels, ...series("slotItem_kart_"), ...series("slotItem_character_"), ...series("slotItem_noReward_")], friendCard: [...themes, ...series("slotItem_character_"), ...series("slotItem_noReward_")], token: ["useRacingToken_img_arrow"], coupleSelect: ["dropDownButton"],
};

async function windows(library) {
  const shared = await loadBmlShared(library, "KartSim Exported", []), trees = {}, files = {};
  for (const [name, [key, bag]] of Object.entries(WINDOWS)) {
    const data = await windowData(library, key, bag);
    trees[name] = { ...data, strings: new Map([...shared.strings, ...data.strings]), folders: [...new Set([data.folder, room, expedition, crew, "stage_/common", "gui_/windowTemplate"])] };
    // What the web client never draws, and lists that it fills itself.
    trees[name].root = mapTree(data.root, node => nodeName(node) === "userListButton" ? withAttributes(node, { visible: "false" }) : undefined);
  }
  const { trees: out, frames, file } = await layTrees(library, shared, trees, MORE, ["SelectBtn", "DefaultCheckButton", "ComboSelectButton", "ComboInnerDropDownButton", "MouseOverPanel", "ComboBox", "BlackEdit", "BigCaptionDialog", "CaptionDialog", "YellowTalkBalloon", "DefaultTooltipNew", "DefaultTooltip", "DefaultFocusedButton", "DefaultStaticButton", "DefaultEdit", "DefaultCombo", "TabBoxLarge",
    "DefaultVerticalScrollArea", "DefaultVerticalScrollButton", "TextButton"], true);
  const words = {};
  for (const [key, text] of shared.strings) if (/[lL]ove|Couple|errorInvalidRider|^acceptMsg$/.test(key)) words[key] = text;
  // Those that the window of the expedition has in its own way.
  for (const [key, text] of trees.expedition.strings) if (shared.strings.has(key) && shared.strings.get(key) !== text) words[key] = text;
  for (const folder of new Set(Object.values(trees).map(tree => tree.folder))) files[folder] = library.entriesUnderCanonicalPrefix(folder).map(entry => entry.name);
  await post("windows", JSON.stringify({ trees: out, frames: plain(frames), words, known: [...shared.frames.keys()], files }));
}

async function tables(library) {
  const [environments, emblems, careers, music] = await Promise.all([loadMyRoomCatalog(library), loadEmblemTable(library), loadCareerTable(library), loadMyRoomBgmSources(library)]);
  const signs = new Set(), sign = async (name, path) => { const [file] = library.canonicalCandidates(path); if (!file || signs.has(name)) return; signs.add(name); await post(`picture/${name}`, await file.bytes()); };
  for (const id of emblems.keys()) await sign(`e-${id}`, `etc_/emblem/${id}_51.png`);
  for (const { texture } of careers.values()) if (texture) for (const size of ["", "s_"]) await sign(`c-${size}${texture}`, `dialog2_/newCareer/icon/${size}${texture}.png`);
  for (const entry of library.entriesUnderCanonicalPrefix("etc_/level")) if (/^glove|\.png$/i.test(entry.name)) await sign(`g-${entry.name.replace(/\.png$/i, "")}`, `etc_/level/${entry.name}`);
  await sign("koinBox", "dialog/koin/img_koinBox.png");
  await post("tables", JSON.stringify({ emblems: [...emblems.values()], careers: [...careers.values()], choices: music.choices, usual: music.stageDefault,
    environments: environments.map(one => ({ ...one, song: myRoomBgmPath(0, one, { ...music, stageDefault: undefined }) })) }));
}

/** Where the web client's room puts everybody, and the triangles that it asks for what stands in the way. */
async function rooms(game, list) {
  const { library } = game, catalog = await loadMyRoomCatalog(library);
  if (list === "all") return post("ids", catalog.map(one => one.id).join());
  for (const id of list.split(",").map(Number)) {
    const environment = catalog.find(row => row.id === id), { track } = findMyRoomSceneAssets(library, environment), model = y9(await track.bytes());
    const scene = await W1(model, library, "MyRoom", resource => {
      const found = sn(library, track.virtualPath, undefined, resource);
      return found.status === "missing" && resource.name === "V_backs" ? sn(library, "theme_/village/texture/V_backs.dds", undefined, resource) : found;
    });
    const anchors = myRoomSceneAnchors(model), { minX, maxX, minZ, maxZ } = anchors, frame = myRoomSceneFrame(model);
    scene.object.updateMatrixWorld(true);
    const floor = point => new Raycaster(point.clone().add(new Vector3(0, 30, 0)), new Vector3(0, -1, 0)).intersectObject(scene.object, true).find(hit => hit.point.y <= point.y + 1 && hit.point.y >= point.y - 10)?.point.y ?? point.y;
    const spot = point => point ? [...point.toArray(), floor(point)] : null, ground = floor(anchors.rider);
    const walk = new Box3(new Vector3(minX - 2, ground - 1.5, minZ - 2), new Vector3(maxX + 2, ground + 2.5, maxZ + 2));
    const pack = new Pack(), solid = {};
    for (const [name, clear] of [["solid", false], ["floor", true]]) solid[name] = pack.blob(myRoomCollider(scene.object, walk, clear)?.geometry.attributes.position.array ?? new Float32Array());
    const about = { id, rider: spot(anchors.rider), parking: spot(anchors.parking), displays: anchors.displayParking.map(spot), row: [1, 2, 3, 4, 5, 6, 7].map(at => spot(anchors.backRow[at])), riders: anchors.riders.map(point => point?.toArray() ?? null),
      area: [minX, maxX, minZ, maxZ], frame: [...frame.target.toArray(), frame.distance] };
    await post(`place/${id}`, JSON.stringify(about));
    await post(`item/${id}`, new Blob(pack.body({ kind: "walk", id: `walk-${id}`, walk: solid })));
    scene.dispose();
  }
}

/** The walking movement of each character: most take the common one, some costumes have one of their own. */
async function walk(library) {
  const { characters } = await library.timeAttackGarageCatalog(), of = {}, failed = [], pack = new Pack(), clips = [], known = new Map();
  for (const one of characters) {
    try {
      const source = library.get(one.path), byName = await characterArchive(library.files, source);
      const costume = CR([...byName.keys()], await pk(library, one.internalId, one.uniform ?? "1", one.path));
      const file = byName.get((costume.motionFolder ? `${costume.motionFolder}/f11.1s` : "f11.1s").toLowerCase()) ?? library.files.find(entry => entry.sourceName.toLowerCase() === "character_common.rho" && entry.name?.toLowerCase() === "f11.1s");
      const bytes = await file.bytes(), key = [...new Uint8Array(await crypto.subtle.digest("SHA-1", bytes))].join();
      if (!known.has(key)) { known.set(key, clips.length); clips.push(motionClip(pack, `f11-${clips.length}`, FI(bytes).root.value, false)); }
      of[one.itemId] = known.get(key);
    } catch (error) { failed.push([one.itemId, String(error)]); }
  }
  await post("strides", JSON.stringify({ of, failed, clips: clips.length }));
  await post("item/walk", new Blob(pack.body({ kind: "walk", id: "walk", rider: { clips } })));
}

try {
  const query = new URLSearchParams(location.search), game = await loadGame(), part = query.get("part");
  if (part === "windows") await windows(game.library); else if (part === "tables") await tables(game.library); else if (part === "walk") await walk(game.library); else await rooms(game, query.get("list"));
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
