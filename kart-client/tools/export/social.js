// The windows of 奖励箱, 车手信息, 聊天, 好友 and 俱乐部, laid out with the web client's own code, the signs of the clubs and the faces of the chat.
import { loadBmlShared } from "@game/ui/bml-canvas.ts";
import { loadBml, prepare } from "@game/ui/bml-kit.ts";
import { m4 } from "@game/generated/formats.js";
import { windowData } from "@game/season/original.ts";
import { loadMessengerEmoticons } from "@game/ui/messenger-art.ts";
import { loadGame } from "./load.js";
import { layTrees, plain, post } from "./trees.js";

const talk = "stage_/messengerSystem", global = "stage_/globalChatSystem", rider = "dialog2_/userInfo", club = name => `stage_/club${name}`, waiting = "dialog/clubWaitingCrew", crew = "dialog/clubCrewModify";
const talks = [talk, global, "stage_/common"], clubs = name => [club(name), "stage_/common", club("Main")];
const WINDOWS = {
  rewardBox: ["stage_/rewardBox/mq_window@zz", "stage_stringBag"], rewardCard: ["stage_/rewardBox/rewardBoxCard@zz", "stage_stringBag"],
  rider: [rider + "/userInfo@zz", "userInfo_stringBag"], chat: [global + "/GCFrameInnerClient@zz", "stringBag", [global, talk, "stage_/common"]],
  messenger: [talk + "/messenger@zz", "stringBag", talks], friend: [talk + "/friendTemplate", "stringBag", talks], mail: [talk + "/receiveSendTemplate", "stringBag", talks], setting: [talk + "/settingTemplate", "stringBag", talks],
  chatRoom: [talk + "/chatRoomTemplate", "stringBag", talks], invite: [talk + "/chatInviteTemplate", "stringBag", talks], addFriend: ["dialog/addFriend/mq_dialog@zz", "addFriend_stringBag"],
  clubMain: [club("Main") + "/stage_1600", "stage_stringBag", clubs("Main")], clubMember: [club("Main") + "/labelTemplate_1600", "stage_stringBag", clubs("Main")], clubList: [club("List") + "/stage_1600", "stage_stringBag", clubs("List")],
  clubRow: [club("List") + "/clubInfoTemplate_1600", "stage_stringBag", clubs("List")], clubCreate: [club("Create") + "/stage_1600", "stage_stringBag", clubs("Create")], clubHouse: [club("House") + "/stage_1600", "stage_stringBag", clubs("House")],
  clubWaiting: [waiting + "/clubWaitingCrew@zz", "clubWaitingCrew_stringBag", [waiting, "stage_/common"]], clubWaitingRow: [waiting + "/labelTemplate", "clubWaitingCrew_stringBag", [waiting, "stage_/common"]], clubCrew: [crew + "/clubCrewModify@zz", "clubCrewModify_stringBag", [crew, "stage_/common"]],
};
// The two dialogs that the web client's club-screen.ts puts together itself.
const made = (name, attributes, children = []) => ({ name, attributes: Object.entries(attributes).map(([name, value]) => ({ name, value })), children });
const window = (caption, size, shade, children) => made("Panel", { windowRect: "fullscreen", color: `${shade} 0 0 0`, alphaBlend: "true" }, [made("CaptionWindow", { leftTopWH: size, frame: "CaptionDialog", align: "center", caption, setCloseButton: "cancel" }, children)]);
const push = (name, leftTopWH, text, more = {}) => made("TextButton", { name, leftTopWH, text, textRender: "bold16", ...more });
const OWN = {
  clubPrompt: window("俱乐部", "0 0 520 230", 160, [made("Edit", { name: "edit", leftTopWH: "24 30 472 34", frame: "DefaultEdit", textRender: "bold16" }), made("Label", { name: "info", leftTopWH: "24 76 472 40", textRender: "bold14", textColor: "255 72 106 163" }),
    made("Window", { leftTopWH: "0 0 470 1", frame: "HSection", align: "hcenter;bottom", adjust: "0 63" }), push("ok", "0 0 132 40", "确定", { align: "hcenter;bottom", adjust: "-72 12" }), push("cancel", "0 0 132 40", "取消", { align: "hcenter;bottom", adjust: "72 12" })]),
  clubMarks: window("俱乐部徽章变更", "0 0 900 640", 200, [made("Window", { name: "markGrid", leftTopWH: "20 20 600 500" }), made("Window", { name: "preview", leftTopWH: "660 40 200 200" }), push("frameNext", "690 260 140 40", "切换标志框"), made("Label", { name: "info", leftTopWH: "640 320 240 120" }),
    push("prevPage", "20 530 140 36", "上一页"), made("Label", { name: "page", leftTopWH: "240 530 140 36", textAlign: "center", textRender: "bold16", textColor: "255 42 55 80" }), push("nextPage", "480 530 140 36", "下一页"), push("ok", "640 560 110 40", "变更"), push("cancel", "760 560 110 40", "取消")]),
};
const series = name => [1, 2, 3, 4].map(state => `${name}${state}`);
const MORE = {
  rewardCard: ["common_icon_lucci", "common_icon_koin", "common_icon_cash"], clubMain: series("kick_"), setting: [1, 2, 3, 4, 5].map(state => `list_check_0${state}`), invite: ["msg_tab_message_popup_selected1"],
  messenger: ["msg_tab_message_bg", "msg_tab_friends_bg", "msg_condition_online", "msg_condition_offline", "msg_condition_ingame", "msg_condition_away", "msg_icon_friend_0", "msg_icon_friend_1", "msg_icon_friend_2", "msg_list_new_1", "msg_list_new_2", "emoticonPopup_bg"],
};

try {
  const { library } = await loadGame(), shared = await loadBmlShared(library, "KartSim Exported", []), trees = {};
  const [frames, config] = await Promise.all(["frame", "config"].map(name => loadBml(library, "gui_/monocoque", name)));
  // On every page of the clubs the words of 我的俱乐部 go before the page's own.
  const words = (await windowData(library, ...WINDOWS.clubMain)).strings;
  for (const [name, [key, bag, folders]] of Object.entries(WINDOWS)) {
    const data = await windowData(library, key, bag), roots = [...new Set([...(folders ?? [data.folder, "stage_/common", "stage_/mqShop"]), "gui_/windowTemplate"])];
    // The pages of the clubs take the original's descriptions as they are, those of the friends without their buttons' usual frames.
    const root = name.startsWith("club") ? prepare(library, await loadBml(library, data.folder, key.split("/").at(-1)), roots) : data.root;
    trees[name] = { root, strings: new Map([...shared.strings, ...data.strings, ...(folders?.includes(club("Main")) ? words : [])]), folders: roots, push: folders === talks ? undefined : node => m4(node, config, frames) };
  }
  for (const [name, root] of Object.entries(OWN)) trees[name] = { root: prepare(library, root, ["stage_/common", club("House"), "gui_/windowTemplate"]), strings: shared.strings, folders: ["stage_/common", club("House"), "gui_/windowTemplate"], push: node => m4(node, config, frames) };
  const { trees: out, frames: used } = await layTrees(library, shared, trees, MORE, ["DefaultCheckButton", "MixVerticalScrollButton", "MixVerticalScrollArea", "DefaultTooltipNew", "AlertLabel", "DropBoxBg", "CaptionDialog", "DefaultEdit", "DefaultFocusedButton", "DefaultStaticButton", "TextButton", "HSection", "DefaultVerticalScrollArea", "DefaultVerticalScrollButton", "DefaultTooltip"], true);
  await post("windows", JSON.stringify({ trees: out, frames: plain(used) }));
  // Rewards that have a picture of their own (menus/item-icons.ts).
  for (const path of ["stage_/common/RP.png", "stage_/treasureHunt/newgacha_goodsicon_1.png", "stage_/treasureHunt/newgacha_goodsicon_2.png"])
    await post(`picture/w-${path.split("/").at(-1).slice(0, -4)}`, await library.canonicalCandidates(path)[0].bytes());
  const signs = library.entriesUnderCanonicalPrefix("etc_/clubMark").filter(entry => /\.png$/i.test(entry.name));
  for (const entry of signs) await post(`picture/k-${entry.name.replace(/\.png$/i, "").replace("clubFrame", "frame").replace("clubMark", "mark")}`, await entry.bytes());
  const faces = await loadMessengerEmoticons(library);
  await post("picture/faces", await (await fetch(faces.url)).blob());
  await post("faces", JSON.stringify({ cell: faces.cell, width: faces.width, height: faces.height, list: faces.list }));
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
