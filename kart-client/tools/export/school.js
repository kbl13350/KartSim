// What 驾照考试, 故事模式 and 挑战赛 need, taken with the web client's own code: ?part=lessons gives the lessons' words, pictures, targets
// and recordings, ?part=chapters all chapters with their steps and missions, ?part=chapter&name= one chapter's map, scenes and recordings,
// ?part=cast&list= the figures of its scenes, ?part=lines the racing lines of the drivers, ?part=windows the original's windows.
import { y9 } from "@game/generated/formats.js";
import { F9, U1 } from "@game/generated/library.js";
import { licenseDummies } from "@game/license/license-item-targets.ts";
import { findTrackChoice } from "@game/resources/track-duplicates.ts";
import { readMainMenuStrings } from "@game/ui/main-menu-view.ts";
import { attribute, mapTree, node, nodeName, resolveStrings, withAttributes } from "@game/ui/bml-kit.ts";
import { storyChapterCardPaths } from "@game/story/story-card-art.ts";
import { storyScenePages } from "@game/story/story-data.ts";
import { SCENE_ROOT, STORY_ROOT, StoryResources } from "@game/story/story-resources.ts";
import { storyLayoutRect, storyMissionImage } from "@game/ui/story-windows.ts";
import { storyPrizeText } from "@game/story/story-prize-text.ts";
import panels from "@game/story/story-panels.json";
import { loadGame } from "./load.js";
import { writeTrees } from "./trees.js";

const post = (where, body) => fetch(`/out/${where}`, { method: "POST", body });
const query = new URLSearchParams(location.search);
const SCHOOL = "stage_/mainMenu/riderSchool", READY = "stage_/riderSchoolReady", CARD = "dialog2_/licenseCard", MENU = ["stage_/common", "zeta_/cn/stage/mainMenu", "zeta_/cn_stage/mainMenu", "zeta_cn_stage_/mainMenu"];

/** One of the original's files under a name of its own; what is not there is told. */
function sender(library, missing) {
  return async (name, roots, file, extension = ".png") => {
    let found;
    try { found = U1(library, roots, file, extension); } catch { missing.push(`${file}${extension}`); return false; }
    await post(`file/${name}`, await found.bytes());
    return true;
  };
}

async function lessons(library) {
  const missing = [], send = sender(library, missing), table = JSON.parse(query.get("table"));
  const words = readMainMenuStrings(await F9(library, READY, "stage_stringBag")), card = readMainMenuStrings(await F9(library, CARD, "licenseCard_stringBag")), menu = readMainMenuStrings(await F9(library, "stage_/mainMenu", "stage_stringBag"));
  const base = new DOMParser().parseFromString(new TextDecoder().decode(await library.canonicalCandidates("etc_/baseStringBag.xml")[0].bytes()), "application/xml");
  const texts = {};
  for (const { step, icon, rival, picture } of table) {
    for (const side of [1, 2]) { texts[`${step}_${side}`] = words.get(`step${step}_${side}`) ?? ""; await send(`${step}_${side}.jpg`, [`${READY}/${String(step).padStart(2, "0")}`], `0${side}`, ".jpg"); }
    if (icon) for (const state of [1, 2, 3, 4]) await send(`${icon}_${state}.png`, [SCHOOL], `${icon}_${state}`);
    if (rival) await send(`${rival}.ksv`, ["etc_/riderSchool/outRun"], rival, ".ksv");
  }
  for (const [key, text] of card) if (!/[\uac00-\ud7a3]/.test(text)) texts[key] = text;
  texts.licenseProInfo2 = menu.get("licenseProInfo2");
  texts.riderSchoolGetRewardMsg = base.querySelector('k[n="riderSchoolGetRewardMsg"] > m[c="cn"]')?.getAttribute("v");
  await send("emblem.png", ["etc_/emblem"], `${query.get("emblem")}_73`);
  for (const level of [1, 2, 3, 4, 5, 6]) await send(`card${level}.png`, [CARD], `bg_Level${level}@zz`);
  const dummies = [], tracks = await library.timeAttackTrackCatalog();
  for (const id of query.get("tracks").split(",")) {
    const path = findTrackChoice(tracks, id)?.path ?? library.mapAssets().find(file => file.virtualPath.toLowerCase() === `track_/${id}/track.1s`.toLowerCase())?.virtualPath;
    if (!path) { missing.push(id); continue; }
    const targets = licenseDummies(y9(await library.get(path).bytes()).root.trackObjects);
    if (targets.length) dummies.push({ track: id, targets: targets.map(({ name, position, basis }) => ({ name, place: [...position, ...basis.flat()] })) });
  }
  await post("lessons", JSON.stringify({ texts, dummies, missing }));
}

/** Everything the lists, the maps' steps and the ready window say; what a race needs is in the chapter's own part. */
async function chapters(library) {
  const story = new StoryResources(library), missing = [], send = sender(library, missing), rows = [], tracks = await library.timeAttackTrackCatalog();
  const sent = new Set(), once = async (name, roots, file) => { if (!sent.has(name)) { sent.add(name); await send(name, roots, file); } };
  for (const chapter of await story.loadChapters()) {
    const paths = storyChapterCardPaths(library, chapter.name);
    for (const [index, path] of paths.entries()) await post(`file/card-${chapter.name}-${paths.length > 1 ? index : 0}.png`, await library.canonicalCandidates(path)[0].bytes());
    await send(`sub-${chapter.name}.png`, [`${STORY_ROOT}/select/sub`], chapter.name);
    let steps;
    try { steps = await story.loadSteps(chapter.name); } catch { rows.push({ ...chapter, steps: null }); continue; }
    const written = [];
    for (const step of steps) {
      const row = { ...step, prize: storyPrizeText(panels[`${chapter.id}.${step.id}`]?.reward || step.prize || "", text => text) };
      if (step.mode !== "multi") {
        try { row.mission = await story.loadMission(chapter.name, step); } catch (error) { missing.push(`${chapter.name} ${step.id}: ${error.message}`); }
        if (row.mission) row.mission.track = findTrackChoice(tracks, row.mission.track)?.id ?? row.mission.track;
      }
      row.picture = storyMissionImage(row.mission ?? { kind: "Multi", timeLimitMs: 0 }).replace("@zz", "");
      const { emblem, category, itemId, currency, goal } = panels[`${chapter.id}.${step.id}`] ?? {};
      Object.assign(row, { emblem, category, itemId, currency, goal });
      if (emblem) await once(`emblem-${emblem}.png`, ["etc_/emblem"], `${emblem}_51`);
      if (step.stepTitleId) await once(`step-${step.stepTitleId}.png`, ["stage_/common/scenario"], `step_${step.stepTitleId}@zz`);
      await once(`${row.picture}.png`, ["stage_/scenarioReady"], `${row.picture}@zz`);
      written.push(row);
    }
    rows.push({ ...chapter, steps: written });
  }
  await post("chapters", JSON.stringify({ chapters: rows, missing }));
}

const MAP = { x: 0, y: 0, width: 764, height: 506 }, START = { width: 76, height: 76 };

/** The map as openStoryMap lays it out, the pages of every scene, and the recordings. */
async function chapter(library, name) {
  const story = new StoryResources(library), missing = [], send = sender(library, missing), steps = await story.loadSteps(name), map = await story.loadMap(name), root = `${STORY_ROOT}/${name}`;
  const ground = storyLayoutRect(map, MAP), local = { x: 0, y: 0, width: ground.width, height: ground.height }, places = {}, pieces = [];
  const four = rect => [rect.x, rect.y, rect.width, rect.height];
  let start, dao = false, tip = false, series = "";
  const visit = async (entry, within) => {
    const key = nodeName(entry), step = /^step_(\d+)$/.exec(key), image = attribute(entry, "image") ?? attribute(entry, "texture");
    if (step) { places[step[1]] = four(storyLayoutRect(entry, local)); series ||= attribute(entry, "autoLoadImage") ?? attribute(entry, "autoLoadImageBoard") ?? ""; }
    if (key === "start") start = four(storyLayoutRect(entry, local, START));
    dao ||= key === "dao"; tip ||= key === "toolTip" && within;
    if (/^map\d*$/.test(key) && image) {
      const file = U1(library, [root], image), bytes = await file.bytes(), bitmap = await createImageBitmap(new Blob([bytes])), size = { width: bitmap.width, height: bitmap.height };
      const uv = attribute(entry, "uvRect")?.trim().split(/\s+/).map(Number);
      await post(`file/map-${pieces.length}.png`, bytes);
      pieces.push({ at: four(storyLayoutRect(entry, local, size)), uv: uv?.length === 4 ? uv : [0, 0, size.width, size.height] });
    }
    for (const child of entry.children) await visit(child, within || key === "static");
  };
  await visit(map, false);
  const scenes = {}, emotions = await story.loadEmotions(), figures = {}, grounds = new Set();
  for (const step of steps) for (const scene of [step.visualScene, step.extraScene]) if (scene && !scenes[scene]) {
    try { scenes[scene] = storyScenePages(await story.loadScene(name, scene)); } catch { scenes[scene] = []; continue; }
    for (const page of scenes[scene]) {
      if (page.background) grounds.add(page.background);
      for (const one of page.characters) {
        const looks = emotions.get(one.id);
        one.picture = (looks?.get(one.emotion) ?? looks?.get("normal") ?? looks?.get("stop1"))?.[0] ?? "";
        if (one.picture) (figures[one.id] ??= new Set()).add(one.picture);
      }
    }
  }
  const roots = [SCENE_ROOT, `${SCENE_ROOT}/bg`], has = (file, extension) => { try { U1(library, roots, file, extension); return true; } catch { return false; } };
  for (const picture of grounds) for (const half of [1, 2]) await send(`ground-${picture}_${half}.jpg`, roots, `${picture}_${half}`, has(`${picture}_${half}`, ".jpg") ? ".jpg" : ".png");
  const recordings = new Set();
  for (const step of steps) if (step.mode !== "multi") {
    const mission = await story.loadMission(name, step).catch(() => undefined);
    if (mission?.rival) { recordings.add(step.id); await post(`file/run-${step.id}.ksv`, await story.loadGhost(name, step, mission.rival.ksv)); }
  }
  await post("chapter", JSON.stringify({ ground: four(ground), pieces, places, start, dao, tip, series, scenes, figures: Object.fromEntries(Object.entries(figures).map(([id, names]) => [id, [...names]])), missing }));
}

async function cast(library) {
  const missing = [], send = sender(library, missing);
  for (const name of query.get("list").split("|")) await send(`${name}.png`, [SCENE_ROOT, `${SCENE_ROOT}/bg`], name);
  await post("cast", JSON.stringify({ missing }));
}

/** The files as they are: Ksv.cs reads them. */
async function lines(library) {
  for (const track of (await library.timeAttackTrackCatalog()).map(row => row.id)) {
    const found = [1, 2, 3, 4, 5, 6, 7].map(n => library.canonicalCandidates(`track_/common/aiPath/${track}_${n}.kap`)[0]);
    if (!found.some(Boolean)) continue;
    for (const [index, file] of found.entries()) if (file) await post(`file/${track}|${index}`, await file.bytes());
    await post(`track/${track}`, "");
  }
  await post("lines", "{}");
}

/** Of a tree only the controls with these names, with those they stand in and all that is in them. */
const kept = (...names) => root => {
  const walk = one => names.includes(nodeName(one)) ? { ...one, children: [] } : (children => children.length ? { ...one, children } : undefined)(one.children.map(walk).filter(Boolean));
  return walk(root);
};
async function windows(library) {
  // Pictures of different folders have the same name, so each tree has its own.
  const apart = async (wanted, frames = []) => {
    const all = { trees: {}, frames: {}, missing: [] };
    for (const [id, one] of Object.entries(wanted)) {
      const made = await writeTrees(library, { [id]: one }, id + "+", frames);
      for (const part of ["trees", "frames"]) Object.assign(all[part], made[part]);
      all.missing.push(...made.missing);
      frames = [];
    }
    return all;
  };
  const stories = ["stage_/common", STORY_ROOT + "/common"];
  const close = node("ImageButton", { name: "goBackButton", windowRect: "0 0 20 20", align: "right,top", adjust: "-4 -28", autoLoadImage: "kick_", alphaBlend: "true" });
  const strings = readMainMenuStrings(await F9(library, "stage_/mainMenu", "stage_stringBag"));
  const menu = await apart({
    menu: { key: "stage_/mainMenu/mq_window@zz", bag: "stage_stringBag", folders: [SCHOOL, ...MENU], change: kept("riderSchool_Level1", "riderSchool_Level2", "riderSchool_Level3", "riderSchool_Level4", "riderSchool_Level5", "riderSchool_Level6", "clearLevel1", "clearLevel2",
      "clearLevel3", "clearLevel4", "clearLevel5", "clearLevel6", "rightTitleName", "scenario_bnt_list", "scenario_grid", "scenario_bnt_listBar"),
      more: ["클리어라벨", "scenario_new_01", "scenario_new_05", "scenario_select_chapter_btn_01", "scenario_select_chapter_btn_lock", "img_clearIcon"] },
  });
  // The licence's page stands where the title of the right side does.
  const holder = one => one.parts?.some(part => part.name === "rightTitleName") ? one : one.parts?.map(holder).find(Boolean), [x, y] = holder(menu.trees.menu).at;
  const onPage = root => node("Container", { leftTopWH: `${x} ${y} 776 634` }, [resolveStrings(root, strings)]);
  const data = await apart({
    page: { key: SCHOOL + "/riderSchoolPage@zz", folders: ["stage_/mainMenu", ...MENU], change: onPage },
    card: { key: SCHOOL + "/riderSchoolStepCard", folders: ["stage_/mainMenu", ...MENU] },
    pro1: { key: SCHOOL + "/riderSchoolPro1", folders: ["stage_/mainMenu", ...MENU], change: onPage },
    pro2: { key: SCHOOL + "/riderSchoolPro2", folders: ["stage_/mainMenu", ...MENU], change: onPage },
    lesson: { key: READY + "/mq_window@zz", bag: "stage_stringBag", folders: ["stage_/common", SCHOOL], change: root => mapTree(root, one => nodeName(one) === "챌린지준비" ? { ...one, children: [...one.children, close] } : undefined) },
    licence: { key: CARD + "/licenseCard@zz", bag: "licenseCard_stringBag", folders: ["stage_/common"], change: root => mapTree(root, one => {
      if (nodeName(one) !== "capWnd") return undefined;
      const rect = attribute(one, "windowRect").trim().split(/\s+/).map(Number);
      return withAttributes(one, { windowRect: [rect[0], rect[1], rect[2], rect[3] + 62].join(" ") });
    }) },
    map: { key: "stage_/scenarioSelect/stage_window@zz", bag: "stage_stringBag", folders: ["stage_/scenarioSelect", ...stories], more: ["startPoint", "chapter_button_1", "chapter_button_2", "chapter_button_3", "chapter_button_4", "button_clear", "dao02"] },
    ready: { key: "stage_/scenarioReady/mq_window@zz", bag: "stage_stringBag", folders: ["stage_/common", "stage_/mqShop"], more: ["멀티트랙@zz", "RP", "common_icon_lucci"] },
    scene: { key: "stage_/scene/stage_window@zz", bag: "stage_stringBag", folders: ["stage_/common"] },
  }, ["CaptionDialog", "BigCaptionDialog", "TextButton", "RiderSchoolButton", "DefaultVerticalScrollArea", "DefaultVerticalScrollButton", "DefaultTooltip", "DefaultTooltipNew"]);
  // 挑战赛 (season/battle-window.ts): its room, the names on a driver's card there, and the choice of the team with the pictures of all teams.
  const teams = query.get("teams").split("|"), place = "stage_/battleReady", dialog = "dialog/selectCampaign", waiting = [place, "stage_/mqReady", "stage_/gameReady", dialog, "stage_/common"];
  const battle = await apart({
    battle: { key: place + "/stage_window@zz", folders: waiting, more: teams.flatMap(name => [`${name}Vs@zz`, `itemPreset_${name}@zz`, `${name}@zz`]) },
    rider: { key: "stage_/mqReady/riderCard@zz", folders: waiting, change: root => node("Container", { leftTopWH: "0 0 251 313" }, [root]), more: ["blue", "red"].flatMap(side => [`ridercard_${side}_2`, `ridercard_${side}_Cover`]) },
    teams: { key: dialog + "/selectCampaign@zz", folders: waiting, more: [1, 2, 3].flatMap(state => [`btn_teamselect_${state}`, ...teams.map(name => `${name}Thumb${state}@zz`)]).concat("btn_teamselect_selected", "selected") },
  });
  for (const one of [menu, battle]) for (const what of ["trees", "frames"]) Object.assign(data[what], one[what]);
  // A team without a picture of its cards or of the pressed sign gets another one.
  data.missing.push(...battle.missing.filter(name => !/^battle: (?:itemPreset_)?\w+@zz$/.test(name) || /Vs@zz$/.test(name)).filter(name => !/Thumb[23]@zz$/.test(name)));
  data.missing.push(...menu.missing);
  await post("windows", JSON.stringify(data));
}

try {
  const { library } = await loadGame(), part = query.get("part");
  await ({ lessons, chapters, chapter: () => chapter(library, query.get("name")), cast, lines, windows })[part](library);
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
