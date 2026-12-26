// The windows of the 等级赛 (multiplayer/tier-windows.ts) as the web client lays them out, and the pictures of its grades.
import { loadGame } from "./load.js";
import { writeTrees } from "./trees.js";
import { ItemIcons } from "@game/menus/item-icons.ts";
import rotation from "@game/multiplayer/rotation.json";

const post = (where, body) => fetch(`/out/${where}`, { method: "POST", body });
const GRADES = ["주니어", "시니어", "아마추어", "프로", "마스터"].flatMap(name => [1, 2, 3, 4, 5].map(step => `${name}등급_0${step}`));

try {
  const { library } = await loadGame(), ranks = "dialog2_/tierMatchingTopRank", ready = "stage_/mqTierMatchingReady";
  const folders = ["stage_/mainMenu", "zeta_/cn/stage/mainMenu", "dialog2_/selectTrackEx", ready, "stage_/mqReady", "stage_/gameReady", ranks, "stage_/common"];
  const mode = "stage_/common/rotationMode";
  await post("windows", JSON.stringify(await writeTrees(library, {
    rotation: { key: "dialog/rotationModeInfo/mq_dialog@zz", folders: [mode, `${mode}/guide`, "dialog/rotationModeInfo", "stage_/common"],
      more: [...rotation.modes.filter(one => one.channel === "RotationMode").map(one => `modeThumb_${one.guide}`), ...[0, 1, 2, 3, 4, 5, 6].map(day => `icon_${day}`)] },
    ranks: { key: `${ranks}/tierMatchingTopRank@zz`, folders, more: [1, 2, 3].map(place => `grade_popup_top100_grade${place}`) },
    rewards: { key: "dialog2_/tierMatchingRewardInfo/tierMatchingRewardInfo@zz", folders },
    result: { key: "dialog2_/tierMatchingResultReward/tierMatchingResultReward@zz", folders },
    track: { key: "dialog2_/selectTrackEx/tierMatchingTrackThumbCard@zz", folders, more: [...GRADES, "큰리버스트랙", "레전드등급", "등급없음_cn@zz", ...[0, 1, 2, 3, 4, 5].map(grade => `grade_${grade}`)] },
  }, "t-")));
  const marks = [];
  for (const file of library.files) {
    const [, name] = file.virtualPath.match(/etc_\/clubMark\/(?:clubFrame\/)?(club(?:Mark|Frame)_\d+_s)\.png$/) ?? [];
    if (name && !marks.includes(name)) { marks.push(name); await post(`picture/t-${name}`, await library.canonicalCandidates(file.virtualPath)[0].bytes()); }
  }
  const state = ["up", "over", "down", "off"];
  for (let i = 0; i < 4; i++) for (const [name, path] of [["ui-room-mode", `stage_/mqReady/rotationMode/btn_mode_${i + 1}@cn`], ["death", `zeta_/cn/stage/mainMenu/btn_deathMatch_0${i + 1}`]])
    await post(`picture/${name}-${state[i]}`, await library.canonicalCandidates(`${path}.png`)[0].bytes());
  const icons = new ItemIcons(library, undefined, () => {});  // the rewards that are not sold, ?goods=56:3,…
  for (const [category, itemId] of new URLSearchParams(location.search).get("goods").split(",").map(key => key.split(":").map(Number))) {
    let icon;
    for (let i = 0; i < 100 && !(icon = icons.icon({ category, itemId })); i++) await new Promise(done => setTimeout(done, 200));
    if (icon) await post(`picture/t-goods_${category}_${itemId}`, await new Promise(done => icon.image.toBlob(done, "image/png")));
    else console.warn("no picture", category, itemId);
  }
  for (const [id, currency] of [[0, "lucci"], [1, "rp"]]) {
    let icon;
    for (let i = 0; i < 100 && !(icon = icons.icon({ category: 0, itemId: 0, currency })); i++) await new Promise(done => setTimeout(done, 100));
    const canvas = new OffscreenCanvas(icon.width, icon.height);
    canvas.getContext("2d").drawImage(icon.image, 0, 0);
    await post(`picture/t-goods_0_${id}`, await canvas.convertToBlob());
  }
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
