// What the quests of 卡丁城 show, taken with the web client's own code for tools/city.py: ?part=windows the talk and the mission card of
// 故事模式 as the city uses them, ?part=cast the people, their backgrounds, the pictures of the missions and the two sounds of a result,
// ?part=signs the result of a mission (covers) and its clock (a panel) on 1600 x 900, and the marks over heads and on the maps.
import { T as attribute, d5 as panels, p2 as decode, s2 as readBml } from "@game/generated/formats.js";
import { U1 as resource } from "@game/generated/library.js";
import { paintMark } from "@game/city/city-quest-markers.ts";
import quests from "@game/city/city-quests.json";
import { ActionSceneView, loadActionScene } from "@game/story/mission-result-action.ts";
import { SCENE_ROOT, StoryResources } from "@game/story/story-resources.ts";
import { loadBmlShared } from "@game/ui/bml-canvas.ts";
import { mapTree, nodeName, withAttributes } from "@game/ui/bml-kit.ts";
import { windowData } from "@game/season/original.ts";
import { loadGame } from "./load.js";
import { cover, describe, failed, picture, pixels, post } from "./art.js";
import { layTrees, plain } from "./trees.js";

const people = Object.values(quests.npcs), MISSIONS = { delivery: "mq_배달@zz", passenger: "mq_멀티@zz", collect: "mq_주행거리@zz", search: "mq_추격@zz" };
// The mission's place holds no picture of its own; the drivers' and the card's are painted by the client.
const WINDOWS = { scene: SCENE_ROOT + "/stage_window@zz", ready: "stage_/scenarioReady/mq_window@zz" };
// How long city-quests.ts leaves out at the beginning, holds the last picture and where it stands.
const SKIP = 1900, FRAMING = { centre: true, scale: 1.8, nudge: { x: 50, y: 26 } };

async function windows(library) {
  const shared = await loadBmlShared(library, "KartSim Exported", []), trees = {};
  for (const [name, key] of Object.entries(WINDOWS)) {
    const data = await windowData(library, key, "stage_stringBag");
    trees[name] = { ...data, strings: new Map([...shared.strings, ...data.strings]), folders: [data.folder, "stage_/common", "gui_/windowTemplate"],
      root: mapTree(data.root, node => nodeName(node) === "missionImage" || nodeName(node) === "trackTheme" ? withAttributes(node, { texture: undefined }) : undefined) };
  }
  const { trees: out, frames } = await layTrees(library, shared, trees, {}, ["CaptionDialog", "TextButton", "YellowTalkBalloon"], true);
  await post("windows", JSON.stringify({ trees: out, frames: plain(frames), words: {} }));
}

async function cast(library) {
  const emotions = await new StoryResources(library).loadEmotions(), roots = [SCENE_ROOT, `${SCENE_ROOT}/bg`];
  const bytes = async (folders, name, extension) => (await resource(library, folders, name, extension)).bytes();
  for (const id of new Set(people.map(one => one.sprite))) {
    const looks = emotions.get(id);
    await post(`file/figure-${id}.png`, await bytes(roots, (looks?.get("normal") ?? looks?.get("stop1"))[0], ".png"));
  }
  for (const ground of new Set(people.map(one => one.background))) for (const half of [1, 2]) {
    let body;
    try { body = await bytes(roots, `${ground}_${half}`, ".jpg"); } catch { try { body = await bytes(roots, `${ground}_${half}`, ".png"); } catch { console.log(`no ${ground}_${half}`); continue; } }
    await post(`file/ground-${ground}_${half}.jpg`, body);
  }
  for (const [type, picture] of Object.entries(MISSIONS)) await post(`file/mission-${type}.png`, await bytes(["stage_/scenarioReady"], picture, ".png"));
  for (const sign of ["missionSuccess", "missionFail"]) await post(`file/${sign}.ogg`, await bytes(["sound_/fx/etc"], `${sign}@zz`, ".ogg"));
}

async function signs(library) {
  const out = { failed, covers: [], panels: {} }, view = new ActionSceneView(), textures = new Map();
  for (const [name, file] of [["city-success", "missionSuccess"], ["city-fail", "missionFail"]]) {
    const clip = await loadActionScene(library, `stage_/common/action/${file}@zz.1s`, textures);
    clip.model.scene.reset(1000);
    out.covers.push(await cover(name, [clip.model.scene.object], (renderer, ms) => view.draw(renderer, clip, 1000 + SKIP + ms, FRAMING), clip.durationMs - SKIP));
  }
  const window = readBml(await resource(library, ["stage_/speedIndiGame"], "missionTimer", ".bml").bytes()), pictures = new Map();
  const visit = async node => {
    const texture = attribute(node, "texture");
    if (texture && !pictures.has(texture)) pictures.set(texture, await decode(await resource(library, ["zeta_/cn/stage/common", "stage_/common", "stage_/speedIndiGame"], texture).bytes()));
    for (const child of node.children) await visit(child);
  };
  await visit(window);
  out.panels.timer = await describe(panels(window, pictures), pictures, "panel/");
  // Twice as large as the letter on each side, its foot at seven tenths of the height.
  for (const [name, mark] of [["offer", "!"], ["target", "?"], ["stop", "★"]]) {
    const image = new OffscreenCanvas(256, 256);
    paintMark(image.getContext("2d"), mark, 128, 179.2, 128);
    await picture(`mark/${name}`, pixels({ image, width: 256, height: 256 }));
  }
  await post("signs", JSON.stringify(out));
}

try {
  const { library } = await loadGame();
  await ({ windows, cast, signs })[new URLSearchParams(location.search).get("part")](library);
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
