// The windows of the season (跑跑通行证, 繁荣兑换所, 合成, 签到任务, 在线有礼, 天降财神, 回归任务, 像素娃娃机) and 任务, laid out with the web client's own code, and the scenes that play in them.
import { loadBmlShared } from "@game/ui/bml-canvas.ts";
import { clone, loadBml, loadStrings, mapTree, node, nodeName, prepare, resolveStrings, withAttributes } from "@game/ui/bml-kit.ts";
import { m4 } from "@game/generated/formats.js";
import { named, windowData } from "@game/season/original.ts";
import { PlayPanels } from "@game/season/play-panel.ts";
import { names as tiers, pixelWindows } from "@game/season/pixel.ts";
import { loadGame } from "./load.js";
import { layTrees, plain, post, spell } from "./trees.js";

const pass = "stage_/kartPass/", passes = "zeta_/cn/content/kartPass", exchange = "stage_/boomhillExchange", back = "dialog/returnUserEvent/", attend = "dialog/missionAttend/missionAttend", gave = "dialog/missionAttendReward/";
const common = "stage_/common", quests = "dialog2_/questInfo2KartPass", said = (key, ...at) => [key, at, "dialog_stringBag"];
// By page as its code names them (the windows and folders of season/*.ts); behind a name the size of the place that a page puts it into.
const PAGES = [
  [[pass.slice(0, -1), passes, `${passes}/kartPassShop`], {
    passMain: pass + "stage_window@zz", passBoard: pass + "stage_type0", passClose: ["stage_/common/defaultCloseButton", [1360, 760]], passBuy: said("dialog/kartPassBuy/mq_dialog@zz"), passUp: said("dialog/kartPassLevelUp/mq_dialog@zz"),
    passReward: said("dialog/kartPassReward/rewardWindow"), passList: said("dialog/kartPassReward/rewardListWindow"), passRow: said("dialog/kartPassReward/rewardSlot", 619, 32), passConfirm: said("dialog/seasonPassConfirm/mq_dialog@zz"),
    ...Object.fromEntries([0, 3, 5].flatMap(type => [[`passSlot${type}`, `${pass}slotCard${type}`], [`passLast${type}`, `${pass}lastSlotCard${type}`]])) }],
  [[exchange, "stage_/mqShop"], { exchange: exchange + "/stage_window@zz", exchangeCard: exchange + "/shopCardBoomhillKoin@zz", exchangeBuy: "dialog2_/boomhillExchangeItem/boomhillExchangeItem@zz" }],
  [["dialog/mix", "gui_/windowTemplate"], { mix: "dialog/mix/mq_dialog@zz", mixTab: ["dialog/mix/mixGroupBtn", [246, 52]], mixSlot: ["gui_/windowTemplate/mixEntityCard", [188, 168]], mixCost: ["gui_/windowTemplate/mixRequireItemCard", [104, 106]] }],
  [[], { online: "dialog/addTime/mq_dialog@zz" }],
  [["dialog/jackpotNoticeDialog"], { jackpot: "dialog/jackpotNoticeDialog/jackpotNoticeDialog@zz", jackpotPrize: "dialog/jackpotRewardDialog/jackpotRewardDialog@zz" }],
  [[], { attend: attend + "@zz", attendRewards: gave + "missionAttendReward@zz", attendRow: gave + "labelTemplate" }],
  [[], { back: back + "returnUserEvent@zz", backMissions: [back + "returnUserMission", [1240, 570]], backCard: [back + "returnUserMissionCard", [328, 100]], backSlot: [back + "returnUserMissionRewardSlot", [60, 60]], backExtra: [back + "returnUserMissionAddMissionRewardSlot", [160, 70]],
    backSelect: back + "returnUserMissionRewardSelect", backPick: [back + "returnUserMissionRewardSelectSlot", [90, 90]], promise: [back + "promiseEvent", [1296, 743]], promisePreview: back + "promiseEventRewardPopup", promise8: [back + "promiseRewardSlot8", [203, 534]],
    promise15: [back + "promiseRewardSlot15", [203, 264]], promise20: [back + "promiseRewardSlot20", [203, 174]], promiseBonus: [back + "promiseRewardSlot_special", [184, 156]] }],
  [[], Object.fromEntries(Object.entries(pixelWindows).map(([name, key]) => ["pixel" + name[0].toUpperCase() + name.slice(1), ["crane", "score"].includes(name) ? [key, [1400, 900]] : name.startsWith("block") ? [key, [1080, 69]] : key]))],
];
const series = (name, tail = "") => [1, 2, 3, 4].map(state => `${name}${state}${tail}`);
const MORE = {
  passMain: [...Array.from({ length: 31 }, (_, level) => `kartPass_main_levelNum_${level}`), "스페셜패스배너", "kartPass_common_levelGuage"], passBuy: ["kartPass_shop_infoMain1_1@cn", "kartPass_shop_infoBannerLong1_1@cn"],
  passRow: ["kartPass_popup_rewardAllSlot", ...[0, 3, 5].map(type => `kartpassPopup_listTag_${type}@zz`)], attend: series("button_"), mix: series("mix_img_slotBG_"),
  online: ["완료", "활성", "일반"].map(state => `playtime_itemslot_normal_${state}`), exchange: [3, 4, 5, 6].map(shop => `img_exchangeCoin_${shop}`),
  pixelStage: ["블록캐치bg_fever", "선물기계", "선물기계_fever", "rail", "게임시작@zz", "피버타임@zz", ...[1, 2, 3].map(pose => `공장장_0${pose}`)], pixelCrane: ["크레인줄"], pixelScore: ["남은시간_02"],
  quests: ["Base", "Clear", "Normal"].flatMap(look => [1, 2].map(state => `quest_btn_slot${look}_${state}@zz`)).concat("img_pointImposible", ...["", "_비활성"].flatMap(state => [`img_questGageBG${state}`, `img_questGageOn${state}`])),
};

/** 任务 as quest-screen.ts puts it together: three lists of rows and the places of the rewards. */
async function questWindow(library) {
  const strings = await loadStrings(library, quests, "questInfo2KartPass_stringBag"), roots = [quests, "dialog2_/questInfo2", common];
  const [dialog, row, reward] = await Promise.all(["questInfo2KartPass@zz", "QuestUX2ndButton@zz", "QuestUX2ndReward"].map(async name => resolveStrings(await loadBml(library, quests, name), strings)));
  const wide = 390, high = 30, gap = 2, lists = { pass: ["kartPassDailyList", 3], normal: ["normalQuestList", 7], club: ["clubQuestList", 3] };
  const parts = row.children.map(child => child.name === "ImageButton" ? withAttributes(child, { windowRect: undefined, leftTopWH: `0 0 ${wide} ${high}` })
    : nodeName(child) === "clearIcon" ? withAttributes(child, { texture: "quest_img_slotClear@cn" }) : nodeName(child) === "title" ? withAttributes(child, { adjust: "60 -1", windowSize: `${wide - 60} ${high}` }) : child);
  const list = (group, entry, most) => ({ ...entry, children: entry.children.map(child => {
    if (nodeName(child) === "infoBtn") return mapTree(child, inner => ["infoBtn", "guidePanel"].includes(nodeName(inner)) ? withAttributes(inner, { name: `${nodeName(inner)}_${group}`, visible: "true" }) : undefined);
    if (child.name !== "GridSelectorEx") return child;
    return { ...withAttributes(child, { name: `questList_${group}`, adjust: "2 32", windowSize: `${wide} ${most * (high + gap)}` }), name: "Container",
      children: Array.from({ length: most }, (_, i) => node("Window", { name: `${group}Row${i}`, leftTopWH: `0 ${i * (high + gap)} ${wide} ${high}` }, parts.map(clone))) };
  }) });
  const root = mapTree(dialog, entry => {
    for (const [group, [name, most]] of Object.entries(lists)) if (nodeName(entry) === name) return list(group, entry, most);
    if (entry.name === "GridSelectorEx" && nodeName(entry) === "rewardList") return { ...withAttributes(entry, { windowSize: "490 130" }), name: "Container",
      children: Array.from({ length: 4 }, (_, i) => node("Window", { name: `reward${i}`, leftTopWH: `${i % 2 * 245} ${Math.floor(i / 2) * 68} 237 60` }, reward.children.map(clone))) };
  });
  return { root: prepare(library, root, roots), strings, folders: [...roots, "gui_/windowTemplate"] };
}

/** What the web client does not show: words that only hold a place (bml-canvas.ts). */
const told = root => mapTree(root, entry => {
  const text = entry.attributes.find(one => one.name === "text")?.value;
  return text && !/^#sb\([^)]+\)$/.test(text) && /[가-힣]|^\[?\w+\]?$|^0\(-\)$|^\s*$/.test(text) && !/^\d+$/.test(text) ? withAttributes(entry, { text: undefined }) : undefined;
});

/**
 * A scene of the original as pictures side by side, each with an empty pixel around it. It is drawn by the web client's own code on black and on white, which tells
 * how much of the ground it covers; light that is only added covers as much as it shines.
 */
async function film(library, name, folder, panel, [width, height], length, step, most = 4096) {
  let changed = false, now = 1e6;
  const clock = performance.now.bind(performance), panels = new PlayPanels(library, () => { changed = true; }), rect = { x: 0, y: 0, width, height };
  const on = colour => { const g = new OffscreenCanvas(width, height).getContext("2d", { willReadFrequently: true }); g.colour = colour; return g; }, grounds = [on("black"), on("white")];
  const draw = () => { panels.begin(); return grounds.map(g => { g.fillStyle = g.colour; g.fillRect(0, 0, width, height); panels.show(g, folder, panel, rect); return g.getImageData(0, 0, width, height).data; }); };
  performance.now = () => now;
  draw();
  for (let i = 0; i < 200 && !changed; i++) await new Promise(done => setTimeout(done, 100));
  if (!changed) throw Error(`${name} did not load`);
  await new Promise(done => setTimeout(done, 500));
  panels.begin(); panels.begin();
  const frames = [];
  let [left, top, right, bottom] = [width, height, 0, 0];
  for (let ms = 0; ms < length; ms += step, now += step) {
    const [dark, light] = draw(), one = new ImageData(width, height);
    for (let i = 0; i < dark.length; i += 4) {
      const cover = Math.max(255 - (light[i + 1] - dark[i + 1]), dark[i], dark[i + 1], dark[i + 2]);
      if (cover < 2) continue;
      for (let c = 0; c < 3; c++) one.data[i + c] = Math.min(255, dark[i + c] * 255 / cover);
      one.data[i + 3] = cover;
      const x = i / 4 % width, y = Math.floor(i / 4 / width);
      if (cover > 4) [left, top, right, bottom] = [Math.min(left, x), Math.min(top, y), Math.max(right, x + 1), Math.max(bottom, y + 1)];
    }
    frames.push(one);
  }
  performance.now = clock;
  panels.dispose();
  const wide = right - left, high = bottom - top;
  if (wide <= 0) throw Error(`${name} shows nothing`);
  let scale = 1, columns, cell;
  for (;; scale *= 0.95) {
    cell = [Math.floor(wide * scale), Math.floor(high * scale)]; columns = Math.floor(most / (cell[0] + 2));
    if (columns && Math.ceil(frames.length / columns) * (cell[1] + 2) <= most) break;
  }
  const sheet = new OffscreenCanvas(Math.min(columns, frames.length) * (cell[0] + 2), Math.ceil(frames.length / columns) * (cell[1] + 2)), g = sheet.getContext("2d"), one = new OffscreenCanvas(width, height), h = one.getContext("2d");
  g.imageSmoothingQuality = "high";
  frames.forEach((frame, i) => { h.putImageData(frame, 0, 0); g.drawImage(one, left, top, wide, high, i % columns * (cell[0] + 2) + 1, Math.floor(i / columns) * (cell[1] + 2) + 1, ...cell); });
  await post(`picture/film-${name}`, await sheet.convertToBlob({ type: "image/png" }));
  return { at: [left, top, wide, high], step, frames: frames.length, columns: Math.min(columns, frames.length), cell };
}

try {
  const query = new URLSearchParams(location.search), { library } = await loadGame(), shared = await loadBmlShared(library, "KartSim Exported", []);
  if (query.get("part") === "films") {
    const scene = async (window, name) => named((await windowData(library, window, window.startsWith("dialog/") ? "dialog_stringBag" : undefined)).root, name), about = {};
    const first = (tree, kind) => tree.name === kind ? tree : tree.children.map(child => first(child, kind)).find(Boolean);
    const list = {
      now: [pass, await scene(pass + "slotCard0", "now"), [198, 32], 2000, 40], ready0: [pass, await scene(pass + "slotCard0", "effect"), [220, 167], 3000, 40], ready3: [pass, await scene(pass + "slotCard3", "effect"), [220, 167], 3000, 40],
      up: ["dialog/kartPassLevelUp", await scene("dialog/kartPassLevelUp/mq_dialog@zz", "aniPanel"), [1280, 768], 6000, 60], paper: ["dialog/kartPassReward", first((await windowData(library, "dialog/kartPassReward/rewardWindow", "dialog_stringBag")).root, "Play1SPanel"), [556, 407], 6000, 60],
    };
    for (const name of (query.get("list") || Object.keys(list).join()).split(",")) {
      const [folder, panel, size, length, step] = list[name];
      about[name] = await film(library, name, folder.replace(/\/$/, ""), panel, size, Number(query.get("ms")) || length, step);
    }
    await post("films", JSON.stringify(about));
  } else {
    const [frames, config] = await Promise.all(["frame", "config"].map(name => loadBml(library, "gui_/monocoque", name))), trees = {}, own = {};
    for (const [folders, windows] of PAGES)
      for (const [name, key] of Object.entries(windows)) {
        const [path, size, bag] = typeof key === "string" ? [key, []] : key, data = await windowData(library, path, bag), root = told(data.root);
        own[name] = plain(data.strings);
        trees[name] = { root: size.length ? node("Container", { leftTopWH: `0 0 ${size.join(" ")}` }, [root]) : root, strings: new Map([...shared.strings, ...data.strings]), folders: [data.folder, ...folders, common] };
      }
    const quest = await questWindow(library);
    own.quests = plain(quest.strings);
    trees.quests = { ...quest, strings: new Map([...shared.strings, ...quest.strings]), push: one => m4(one, config, frames) };
    const { trees: out, frames: used } = await layTrees(library, shared, trees, MORE, ["DefaultTooltip", "DefaultVerticalScrollArea", "DefaultVerticalScrollButton", "MixVerticalScrollArea", "MixVerticalScrollButton"], true);
    for (const [name, strings] of Object.entries(own)) out[name].strings = Object.fromEntries(Object.entries(strings).filter(([, text]) => !/[가-힣]/.test(text)));
    const words = Object.fromEntries([...shared.strings].filter(([key]) => /^kartPass|^topGuideTxt|^season|^missionText|^quest/.test(key)));
    await post("windows", JSON.stringify({ trees: out, frames: plain(used), words, tiers }));
    for (const path of ["stage_/common/RP.png", "stage_/mqShop/common_icon_lucci.png", "stage_/mqShop/common_icon_koin.png", "stage_/mqShop/common_icon_cash.png", "stage_/treasureHunt/newgacha_goodsicon_1.png", "stage_/treasureHunt/newgacha_goodsicon_2.png"])
      await post(`picture/w-${spell(path.split("/").at(-1).slice(0, -4))}`, await library.canonicalCandidates(path)[0].bytes());
  }
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
